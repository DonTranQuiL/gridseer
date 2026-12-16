"""Layer 1 Coordinator: Mandatory Local P1 Smart Meter & Local Sensor Telemetry."""
from __future__ import annotations

import logging
import math
import re
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from ..const import (
    CONF_BLITZORTUNG_COUNTER,
    CONF_BLITZORTUNG_DISTANCE,
    CONF_P1_FREQUENCY,
    CONF_P1_POWER_FAIL_ANY,
    CONF_P1_POWER_FAIL_LONG,
    CONF_P1_SAGS_L1,
    CONF_P1_SAGS_L2,
    CONF_P1_SAGS_L3,
    CONF_P1_SWELLS_L1,
    CONF_P1_SWELLS_L2,
    CONF_P1_SWELLS_L3,
    CONF_P1_VOLTAGE_L1,
    CONF_P1_VOLTAGE_L2,
    CONF_P1_VOLTAGE_L3,
    CONF_UPS_STATUS_ENTITY,
    EVENT_GROUND_TRUTH_OUTAGE,
    NOMINAL_VOLTAGE,
    SCAN_INTERVAL_LOCAL_P1,
    UPS_ON_BATTERY_PHRASES,
    UPS_ON_BATTERY_TOKENS,
)
from ..models import LocalP1Telemetry

_LOGGER = logging.getLogger(__name__)


def ups_state_on_battery(entity_id: str, state: str | None) -> bool:
    """Return True when a UPS status means "running on battery".

    Matches whole status tokens (NUT "OB", apcupsd "ONBATT", "discharging")
    instead of substrings, so values like "problem" or "OL CHRG" never match.
    A binary_sensor counts as on battery when it is "on".
    """
    if not state:
        return False
    low = state.strip().lower()
    if entity_id.startswith("binary_sensor."):
        return low == "on"
    if any(phrase in low for phrase in UPS_ON_BATTERY_PHRASES):
        return True
    tokens = {tok for tok in re.split(r"[\s,;/|]+", low) if tok}
    return bool(tokens & UPS_ON_BATTERY_TOKENS)


def _read_float(hass: HomeAssistant, entity_id: str | None) -> float | None:
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state in ("unknown", "unavailable", "none", ""):
        return None
    try:
        return float(state.state)
    except (ValueError, TypeError):
        return None


class LocalP1Coordinator(DataUpdateCoordinator[LocalP1Telemetry]):
    """Zero-latency local telemetry coordinator reading P1 & Blitzortung from HA state machine."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Grid Outage Local P1 Telemetry",
            update_interval=SCAN_INTERVAL_LOCAL_P1,
        )
        self._cfg = config
        self._voltage_history: deque[tuple[datetime, float]] = deque(maxlen=120)
        self._counter_history: deque[tuple[datetime, dict[str, int]]] = deque(maxlen=120)
        self._lightning_history: deque[tuple[datetime, float]] = deque(maxlen=20)
        self._last_ups_on_battery = False

    def _sum_counters(self, keys: list[str]) -> int:
        total = 0
        for key in keys:
            val = _read_float(self.hass, self._cfg.get(key))
            if val is not None and val >= 0:
                total += round(val)
        return total

    def _counter_delta_15m(self, now: datetime, counter_name: str, current_val: int) -> int:
        cutoff = now - timedelta(minutes=15)
        baseline = current_val
        for ts, snap in self._counter_history:
            if ts >= cutoff:
                baseline = snap.get(counter_name, current_val)
                break
        return max(0, current_val - baseline)

    async def _async_update_data(self) -> LocalP1Telemetry:
        now = datetime.now(timezone.utc)

        voltages: dict[str, float] = {}
        for phase, key in (
            ("L1", CONF_P1_VOLTAGE_L1),
            ("L2", CONF_P1_VOLTAGE_L2),
            ("L3", CONF_P1_VOLTAGE_L3),
        ):
            val = _read_float(self.hass, self._cfg.get(key))
            if val is not None and 50.0 < val < 320.0:
                voltages[phase] = val

        p1_healthy = len(voltages) > 0
        if p1_healthy:
            v_vals = list(voltages.values())
            max_v = max(v_vals)
            min_v = min(v_vals)
            max_dev = max(abs(v - NOMINAL_VOLTAGE) for v in v_vals)
            imbalance = (max_v - min_v) if len(v_vals) >= 2 else 0.0
            # Track worst-case phase voltage in rolling 15m volatility window
            worst_v = max(v_vals, key=lambda v: abs(v - NOMINAL_VOLTAGE))
            self._voltage_history.append((now, worst_v))
        else:
            max_v = min_v = NOMINAL_VOLTAGE
            max_dev = imbalance = 0.0

        # Compute 15-minute voltage standard deviation
        cutoff_15m = now - timedelta(minutes=15)
        recent_v = [v for ts, v in self._voltage_history if ts >= cutoff_15m]
        if len(recent_v) >= 4:
            mean_v = sum(recent_v) / len(recent_v)
            var_v = sum((v - mean_v) ** 2 for v in recent_v) / len(recent_v)
            voltage_std_15m = math.sqrt(var_v)
        else:
            voltage_std_15m = 0.0

        # Read cumulative P1 event counters
        sags_total = self._sum_counters([CONF_P1_SAGS_L1, CONF_P1_SAGS_L2, CONF_P1_SAGS_L3])
        swells_total = self._sum_counters([CONF_P1_SWELLS_L1, CONF_P1_SWELLS_L2, CONF_P1_SWELLS_L3])
        fail_any_total = self._sum_counters([CONF_P1_POWER_FAIL_ANY])
        fail_long_total = self._sum_counters([CONF_P1_POWER_FAIL_LONG])

        prev_snap = self._counter_history[-1][1] if self._counter_history else None
        self._counter_history.append((
            now,
            {
                "sags": sags_total,
                "swells": swells_total,
                "fail_any": fail_any_total,
                "fail_long": fail_long_total,
            },
        ))

        sags_15m = self._counter_delta_15m(now, "sags", sags_total)
        swells_15m = self._counter_delta_15m(now, "swells", swells_total)
        fail_any_15m = self._counter_delta_15m(now, "fail_any", fail_any_total)
        fail_long_15m = self._counter_delta_15m(now, "fail_long", fail_long_total)

        p1_freq = _read_float(self.hass, self._cfg.get(CONF_P1_FREQUENCY))

        # Blitzortung local lightning integration
        light_dist = _read_float(self.hass, self._cfg.get(CONF_BLITZORTUNG_DISTANCE))
        light_cnt_raw = _read_float(self.hass, self._cfg.get(CONF_BLITZORTUNG_COUNTER))
        light_cnt = int(light_cnt_raw) if light_cnt_raw is not None else 0
        approaching = False
        if light_dist is not None and light_cnt > 0:
            self._lightning_history.append((now, light_dist))
            if len(self._lightning_history) >= 3:
                oldest_dist = self._lightning_history[0][1]
                approaching = (oldest_dist - light_dist) >= 3.0

        # UPS battery state check for automatic ground-truth outage detection
        ups_on_battery = False
        ups_entity = self._cfg.get(CONF_UPS_STATUS_ENTITY)
        if ups_entity:
            ups_state = self.hass.states.get(ups_entity)
            if ups_state is not None:
                ups_on_battery = ups_state_on_battery(ups_entity, ups_state.state)

        # Ground-truth outage trigger (power failure counter increment or UPS transition)
        gt_detected = False
        if prev_snap is not None and (
            fail_long_total > prev_snap["fail_long"] or fail_any_total > prev_snap["fail_any"]
        ):
            gt_detected = True
        if ups_on_battery and not self._last_ups_on_battery:
            gt_detected = True
        self._last_ups_on_battery = ups_on_battery

        if gt_detected:
            self.hass.bus.async_fire(
                EVENT_GROUND_TRUTH_OUTAGE,
                {
                    "timestamp": now.isoformat(),
                    "ups_on_battery": ups_on_battery,
                    "fail_any_15m": fail_any_15m,
                    "fail_long_15m": fail_long_15m,
                },
            )

        return LocalP1Telemetry(
            timestamp=now,
            voltages=voltages,
            max_voltage_deviation_v=round(max_dev, 2),
            max_voltage_v=round(max_v, 2),
            min_voltage_v=round(min_v, 2),
            phase_imbalance_v=round(imbalance, 2),
            voltage_std_15m=round(voltage_std_15m, 3),
            sags_delta_15m=sags_15m,
            swells_delta_15m=swells_15m,
            power_fail_any_delta_15m=fail_any_15m,
            power_fail_long_delta_15m=fail_long_15m,
            p1_frequency_hz=p1_freq,
            lightning_distance_km=light_dist,
            lightning_count=light_cnt,
            lightning_approaching=approaching,
            ups_on_battery=ups_on_battery,
            p1_healthy=p1_healthy,
            ground_truth_outage_detected=gt_detected,
        )
