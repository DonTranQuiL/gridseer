"""GridSeer (Grid Outage Predictor) integration entry point."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CONGESTION_TIER,
    DOMAIN,
    FUSION_HEARTBEAT,
    PLATFORMS,
    STORAGE_VERSION,
)
from .coordinators.local_p1 import LocalP1Coordinator
from .coordinators.macro_forecast import MacroForecastCoordinator
from .coordinators.realtime_grid import RealtimeGridCoordinator
from .coordinators.regional_dso import RegionalDsoCoordinator
from .frontend import JSModuleRegistration
from .models import RiskAssessment
from .risk_engine import GridOutageRiskEngine

_LOGGER = logging.getLogger(__name__)

BRIER_SAVE_DELAY = 300  # seconds


@dataclass
class GridOutageRuntimeData:
    """Runtime container stored on ConfigEntry.runtime_data."""

    local_p1: LocalP1Coordinator
    realtime_grid: RealtimeGridCoordinator
    regional_dso: RegionalDsoCoordinator
    macro_forecast: MacroForecastCoordinator
    fusion: FusionRiskCoordinator


def assessment_fingerprint(r: RiskAssessment) -> tuple[Any, ...]:
    """Values whose change is worth a state write (keeps recorder churn low)."""
    return (
        round(r.probability_2h, 1),
        round(r.probability_24h, 1),
        round(r.probability_72h, 1),
        r.risk_tier,
        r.dominant_driver,
        r.imminent_precursor,
        r.scheduled_maintenance_active,
        round(r.data_confidence_pct),
        round(r.p1_stability_index),
        None if r.brier_score is None else round(r.brier_score, 4),
        tuple(r.active_interactions),
    )


class FusionRiskCoordinator(DataUpdateCoordinator[RiskAssessment]):
    """Event-driven fusion coordinator recomputing probabilities whenever a layer updates.

    The engine recalculates on every layer update, but entities are only told to
    write state when a headline value changes or the heartbeat interval has passed.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        config: dict[str, Any],
        local_p1: LocalP1Coordinator,
        realtime_grid: RealtimeGridCoordinator,
        regional_dso: RegionalDsoCoordinator,
        macro_forecast: MacroForecastCoordinator,
        tz: tzinfo | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="GridSeer fusion risk engine",
            update_interval=None,  # Push-driven by sub-coordinators
        )
        self._local_p1 = local_p1
        self._realtime_grid = realtime_grid
        self._regional_dso = regional_dso
        self._macro_forecast = macro_forecast
        self._engine = GridOutageRiskEngine(
            congestion_tier=str(config.get(CONF_CONGESTION_TIER, "normal")),
            tz=tz,
        )
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.brier"
        )
        self._unsubs: list[Any] = []
        self._last_fingerprint: tuple[Any, ...] | None = None
        self._last_push: datetime | None = None

    async def async_load_history(self) -> None:
        """Restore the Brier calibration history saved before the last restart."""
        data = await self._store.async_load()
        self._engine.brier_tracker.load_dict(data)

    @callback
    def _brier_data(self) -> dict[str, Any]:
        return self._engine.brier_tracker.to_dict()

    async def async_save_history(self) -> None:
        await self._store.async_save(self._brier_data())

    def attach_sub_coordinators(self) -> None:
        """Subscribe to all four sub-coordinators for instant recalculation."""
        for coord in (
            self._local_p1,
            self._realtime_grid,
            self._regional_dso,
            self._macro_forecast,
        ):
            self._unsubs.append(coord.async_add_listener(self._handle_sub_update))

    def detach_sub_coordinators(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    @callback
    def _handle_sub_update(self) -> None:
        assessment = self.recalculate()
        tracker = self._engine.brier_tracker
        if tracker.dirty:
            tracker.dirty = False
            self._store.async_delay_save(self._brier_data, BRIER_SAVE_DELAY)

        now = assessment.timestamp
        fingerprint = assessment_fingerprint(assessment)
        if (
            fingerprint != self._last_fingerprint
            or self._last_push is None
            or now - self._last_push >= FUSION_HEARTBEAT
        ):
            self.push(assessment)
        else:
            # Keep the latest numbers available without writing entity state.
            self.data = assessment

    @callback
    def push(self, assessment: RiskAssessment) -> None:
        self._last_fingerprint = assessment_fingerprint(assessment)
        self._last_push = assessment.timestamp
        self.async_set_updated_data(assessment)

    def recalculate(self) -> RiskAssessment:
        return self._engine.calculate(
            now=datetime.now(UTC),
            p1=self._local_p1.data,
            rt=self._realtime_grid.data,
            dso=self._regional_dso.data,
            macro=self._macro_forecast.data,
        )


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Register the embedded Lovelace card once Home Assistant is running."""
    registration = JSModuleRegistration(hass)
    if hass.state is CoreState.running:
        await registration.async_register()
        return

    async def _on_ha_started(_event: Event) -> None:
        await registration.async_register()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_ha_started)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up integration-level frontend static serving & auto-registration."""
    await _async_register_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GridSeer from a config entry."""
    await _async_register_frontend(hass)
    config = {**entry.data, **entry.options}

    local_p1 = LocalP1Coordinator(hass, config)
    realtime_grid = RealtimeGridCoordinator(hass, config)
    regional_dso = RegionalDsoCoordinator(hass, config)
    macro_forecast = MacroForecastCoordinator(hass, config)

    # Mandatory Layer 1 must succeed on startup; external layers degrade gracefully
    await local_p1.async_config_entry_first_refresh()
    await realtime_grid.async_refresh()
    await regional_dso.async_refresh()
    await macro_forecast.async_refresh()

    # Resolve the local time zone in the executor so tz data is never read on the event loop
    tz = await dt_util.async_get_time_zone(hass.config.time_zone) or dt_util.get_default_time_zone()

    fusion = FusionRiskCoordinator(
        hass, entry, config, local_p1, realtime_grid, regional_dso, macro_forecast, tz=tz
    )
    await fusion.async_load_history()
    fusion.push(fusion.recalculate())
    fusion.attach_sub_coordinators()

    entry.runtime_data = GridOutageRuntimeData(
        local_p1=local_p1,
        realtime_grid=realtime_grid,
        regional_dso=regional_dso,
        macro_forecast=macro_forecast,
        fusion=fusion,
    )

    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    runtime: GridOutageRuntimeData = entry.runtime_data
    runtime.fusion.detach_sub_coordinators()
    await runtime.fusion.async_save_history()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
