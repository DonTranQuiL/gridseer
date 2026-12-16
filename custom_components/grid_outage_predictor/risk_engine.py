"""Bayesian Log-Odds Hazard Engine for Multi-Horizon Power Outage Prediction.

Calibrated against Dutch underground LV/MV network reliability (Netbeheer Nederland
SAIFI ~0.3-0.6 interruptions/year -> baseline 2h hazard ~0.02%) with correlated
evidence discounting between numerical weather models (Open-Meteo) and official
warnings (KNMI) to avoid double-counting.
"""
from __future__ import annotations

import math
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .const import (
    CONGESTION_TIERS,
    RISK_TIER_CRITICAL,
    RISK_TIER_ELEVATED,
    RISK_TIER_HIGH,
    RISK_TIER_NOMINAL,
    VOLTAGE_LOWER_LIMIT,
    VOLTAGE_UPPER_LIMIT,
)
from .models import (
    HourlyWeatherPoint,
    LocalP1Telemetry,
    MacroForecastTelemetry,
    RealtimeGridTelemetry,
    RegionalDsoTelemetry,
    RiskAssessment,
)


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def _sigmoid(x: float, midpoint: float, steepness: float) -> float:
    z = steepness * (x - midpoint)
    if z > 40:
        return 1.0
    if z < -40:
        return 0.0
    return 1.0 / (1.0 + math.exp(-z))


def _logit(p: float) -> float:
    p = _clamp(p, 1e-6, 1.0 - 1e-6)
    return math.log(p / (1.0 - p))


def _inv_logit(log_odds: float) -> float:
    if log_odds > 30:
        return 1.0
    if log_odds < -30:
        return 0.0
    return 1.0 / (1.0 + math.exp(-log_odds))


OUTAGE_DEDUP_WINDOW = timedelta(minutes=30)


class BrierTracker:
    """Rolling Brier Score evaluator for empirical forecast calibration."""

    def __init__(self, max_samples: int = 500) -> None:
        self._pending: deque[tuple[datetime, float]] = deque(maxlen=200)
        self._scores: deque[float] = deque(maxlen=max_samples)
        self._outage_timestamps: deque[datetime] = deque(maxlen=100)
        self.dirty = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize the tracker so it survives restarts (stored via HA Store)."""
        return {
            "pending": [[ts.isoformat(), p] for ts, p in self._pending],
            "scores": list(self._scores),
            "outages": [ts.isoformat() for ts in self._outage_timestamps],
        }

    def load_dict(self, data: dict[str, Any] | None) -> None:
        """Restore a tracker previously serialized with to_dict()."""
        if not isinstance(data, dict):
            return
        try:
            self._pending.extend(
                (datetime.fromisoformat(ts), float(p)) for ts, p in data.get("pending", [])
            )
            self._scores.extend(float(s) for s in data.get("scores", []))
            self._outage_timestamps.extend(
                datetime.fromisoformat(ts) for ts in data.get("outages", [])
            )
        except (TypeError, ValueError):
            self._pending.clear()
            self._scores.clear()
            self._outage_timestamps.clear()

    def record_prediction(self, ts: datetime, prob_2h_pct: float) -> None:
        """Store a 2-hour prediction to be scored once its 2h window closes."""
        if self._pending and (ts - self._pending[-1][0]).total_seconds() < 900:
            return
        self._pending.append((ts, _clamp(prob_2h_pct / 100.0)))
        self.dirty = True

    def record_outage(self, ts: datetime) -> bool:
        """Record a verified local outage event once (repeat signals within 30 min are merged)."""
        if self._outage_timestamps and (ts - self._outage_timestamps[-1]) < OUTAGE_DEDUP_WINDOW:
            return False
        self._outage_timestamps.append(ts)
        self.dirty = True
        return True

    def evaluate(self, now: datetime) -> tuple[float | None, int]:
        """Score any pending predictions whose 2-hour horizon has elapsed."""
        while self._pending and (now - self._pending[0][0]) >= timedelta(hours=2):
            pred_time, pred_prob = self._pending.popleft()
            window_end = pred_time + timedelta(hours=2)
            occurred = any(
                pred_time <= outage_ts <= window_end
                for outage_ts in self._outage_timestamps
            )
            y = 1.0 if occurred else 0.0
            self._scores.append((pred_prob - y) ** 2)
            self.dirty = True

        if not self._scores:
            return None, 0
        return round(sum(self._scores) / len(self._scores), 5), len(self._scores)


class GridOutageRiskEngine:
    """5-Layer Bayesian Log-Odds Probabilistic Risk Engine."""

    # Empirically calibrated Dutch underground LV/MV baseline 2-hour hazard
    # (~0.02% baseline -> ~0.5% per 72h on a calm day; rises to ~0.05% during congested peaks)
    BASE_PROB_2H = 0.00020

    # Layer log-odds weights (calibrated so single stressors elevate realistically,
    # while compound multi-layer anomalies push cleanly into High/Critical tiers)
    W_LOCAL_P1 = 4.20
    W_DSO_PROXIMITY = 3.80
    W_P2000 = 2.95
    W_WEATHER_WIND = 3.60
    W_WEATHER_CONVECTIVE = 3.40
    W_WEATHER_THERMAL = 2.30
    W_KNMI_WARNING = 3.50
    W_MACRO_GRID = 2.60

    # Compound interaction cross-multipliers
    W_INT_P1_X_NEARBY = 3.40
    W_INT_WIND_X_SOIL = 2.35
    W_INT_SOLAR_X_CONGESTION_X_OVERVOLT = 2.75
    W_INT_THERMAL_X_MACRO = 2.15
    W_INT_LIGHTNING_X_P1 = 2.85

    def __init__(self, congestion_tier: str = "normal", time_zone: str | None = None) -> None:
        self.congestion_multiplier = CONGESTION_TIERS.get(congestion_tier, 1.0)
        self.congestion_score = _clamp((self.congestion_multiplier - 1.0) / 1.5)
        self.brier_tracker = BrierTracker()
        self._last_ground_truth_ts: datetime | None = None
        try:
            self._tz = ZoneInfo(time_zone or "Europe/Amsterdam")
        except (ZoneInfoNotFoundError, ValueError):
            self._tz = ZoneInfo("Europe/Amsterdam")

    def _dynamic_prior_log_odds(self, dt: datetime) -> float:
        """Calculate dynamic structural prior L0 adjusted by congestion, local hour, and season."""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt = dt.astimezone(self._tz)  # time-of-day windows are local (NL) hours
        hour = dt.hour
        month = dt.month
        weekday = dt.weekday()

        diurnal = 1.0
        if 17 <= hour <= 20:
            diurnal = 1.35 if month in (11, 12, 1, 2) else 1.15
        elif 11 <= hour <= 15 and month in (4, 5, 6, 7, 8, 9):
            diurnal = 1.25  # Peak residential solar export window
        elif weekday < 5 and 8 <= hour <= 16:
            diurnal = 1.20  # Utility excavation / cable-strike hours
        elif 1 <= hour <= 5:
            diurnal = 0.70

        p0 = _clamp(
            self.BASE_PROB_2H * self.congestion_multiplier * diurnal,
            0.00005,
            0.02,
        )
        return _logit(p0)

    def _score_local_p1(self, p1: LocalP1Telemetry | None) -> tuple[float, float, float]:
        """Return (stress_score [0..1], overvoltage_stress [0..1], stability_index [0..100])."""
        if not p1 or not p1.p1_healthy:
            return 0.0, 0.0, 100.0

        # 1. Absolute deviation from nominal 230V (NEN-EN 50160 limit +/-23V)
        dev_score = _sigmoid(p1.max_voltage_deviation_v, midpoint=15.0, steepness=0.35)

        # Hard excursion penalty approaching/breaching 207V or 253V
        limit_breach = 0.0
        if p1.min_voltage_v <= VOLTAGE_LOWER_LIMIT + 3.0:
            limit_breach = max(
                limit_breach, _clamp((VOLTAGE_LOWER_LIMIT + 4.5 - p1.min_voltage_v) / 7.5)
            )
        if p1.max_voltage_v >= VOLTAGE_UPPER_LIMIT - 3.0:
            limit_breach = max(
                limit_breach, _clamp((p1.max_voltage_v - (VOLTAGE_UPPER_LIMIT - 4.5)) / 7.5)
            )

        overvolt_score = _sigmoid(p1.max_voltage_v, midpoint=247.5, steepness=0.65)

        # 2. 15-minute voltage volatility (standard deviation)
        vol_score = _sigmoid(p1.voltage_std_15m, midpoint=3.2, steepness=1.1)

        # 3. 3-phase imbalance (neutral / single-phase MV fault precursor)
        imbalance_score = _sigmoid(p1.phase_imbalance_v, midpoint=9.0, steepness=0.45)

        # 4. Acute sag/swell/short-fail bursts over last 15 min
        burst_raw = (
            p1.sags_delta_15m * 0.40
            + p1.swells_delta_15m * 0.28
            + p1.power_fail_any_delta_15m * 0.75
            + p1.power_fail_long_delta_15m * 1.0
        )
        burst_score = 1.0 - math.exp(-burst_raw)

        # 5. Local P1 frequency anomaly
        freq_score = 0.0
        if p1.p1_frequency_hz is not None:
            freq_score = _sigmoid(abs(p1.p1_frequency_hz - 50.0), midpoint=0.09, steepness=35.0)

        combined = _clamp(
            max(
                burst_score,
                limit_breach,
                0.42 * dev_score + 0.25 * vol_score + 0.20 * imbalance_score + 0.13 * freq_score,
            )
            + 0.18 * min(dev_score, burst_score)
        )

        stability_index = round((1.0 - combined) * 100.0, 1)
        return combined, overvolt_score, stability_index

    def _score_lightning(self, p1: LocalP1Telemetry | None, cape: float = 0.0) -> float:
        """Combine real-time Blitzortung strike proximity with convective CAPE."""
        blitz_score = 0.0
        if p1 and p1.lightning_distance_km is not None and p1.lightning_count > 0:
            proximity = math.exp(-max(0.0, p1.lightning_distance_km) / 11.0)
            density = 1.0 - math.exp(-p1.lightning_count / 12.0)
            approach_boost = 1.25 if p1.lightning_approaching else 1.0
            blitz_score = _clamp(proximity * (0.45 + 0.55 * density) * approach_boost)

        cape_score = _sigmoid(cape, midpoint=950.0, steepness=0.0035)
        return _clamp(max(blitz_score, 0.55 * cape_score + 0.45 * blitz_score))

    def _score_weather_point(
        self,
        wp: HourlyWeatherPoint | None,
        antecedent_rain_72h_mm: float,
    ) -> tuple[float, float, float, float]:
        """Return (h_wind, h_soil, h_convective_cape, h_thermal)."""
        if wp is None:
            return 0.0, 0.0, 0.0, 0.0

        h_wind = _sigmoid(wp.wind_gusts_kmh, midpoint=82.0, steepness=0.115)

        rain_sat = _sigmoid(antecedent_rain_72h_mm, midpoint=38.0, steepness=0.09)
        moist_sat = _sigmoid(wp.soil_moisture, midpoint=0.38, steepness=18.0)
        h_soil = _clamp(0.55 * rain_sat + 0.45 * moist_sat)

        h_cape = _sigmoid(wp.cape_jkg, midpoint=1050.0, steepness=0.0035)
        heavy_rain = _sigmoid(wp.precipitation_mm, midpoint=12.0, steepness=0.35)
        h_conv = _clamp(max(h_cape, 0.7 * heavy_rain))

        heat_stress = _sigmoid(wp.temperature_c, midpoint=35.0, steepness=0.45)
        cold_stress = _sigmoid(-wp.temperature_c, midpoint=7.5, steepness=0.45)
        snow_stress = _sigmoid(wp.snowfall_cm, midpoint=3.5, steepness=0.75)
        h_thermal = _clamp(max(heat_stress, cold_stress, snow_stress))

        return h_wind, h_soil, h_conv, h_thermal

    def _score_knmi(self, dso: RegionalDsoTelemetry | None, target_time: datetime) -> float:
        """Score active KNMI polygon warnings overlapping the target time window."""
        if not dso or not dso.knmi_available or not dso.knmi_warnings:
            return 0.0

        color_map = {"yellow": 0.40, "orange": 0.78, "red": 1.00}
        phenom_weight = {
            "wind": 1.0,
            "windstoten": 1.0,
            "thunderstorm": 0.95,
            "onweersbuien": 0.95,
            "rain": 0.70,
            "zware regen": 0.70,
            "snow": 0.75,
            "sneeuw": 0.75,
            "road_ice": 0.55,
            "gladheid": 0.55,
            "high_temperature": 0.60,
            "hitte": 0.60,
            "low_temperature": 0.65,
            "kou": 0.65,
        }

        best = 0.0
        for w in dso.knmi_warnings:
            if w.onset and target_time < w.onset - timedelta(hours=1):
                continue
            if w.expires and target_time > w.expires:
                continue
            c_val = color_map.get(w.color.lower(), 0.25)
            p_val = phenom_weight.get(w.phenomenon.lower(), 0.50)
            score = _clamp(c_val * p_val * (0.45 + 0.55 * w.probability_midpoint))
            best = max(best, score)
        return best

    @staticmethod
    def _fuse_correlated_weather(c_physical_weather: float, c_knmi: float) -> float:
        """Fuse numerical weather stress and KNMI official warnings without double-counting."""
        return max(c_physical_weather, c_knmi) + 0.35 * min(c_physical_weather, c_knmi)

    def _score_dso_proximity(self, dso: RegionalDsoTelemetry | None) -> tuple[float, bool]:
        """Return (active_outage_proximity_stress [0..1], local_planned_maintenance)."""
        if not dso or not dso.enexis_available:
            return 0.0, False

        stress = 0.0
        for item in dso.enexis_active_outages:
            if item.is_planned:
                continue
            decay = math.exp(-max(0.0, item.estimated_distance_km) / 4.5)
            stress = max(stress, _clamp(decay))

        active_count = sum(1 for i in dso.enexis_active_outages if not i.is_planned)
        if active_count >= 2:
            stress = _clamp(stress + 0.12 * min(active_count - 1, 3))

        return stress, dso.enexis_planned_maintenance_local

    def _score_p2000(self, rt: RealtimeGridTelemetry | None) -> float:
        """Score time-decayed emergency P2000 electrical/storm dispatches."""
        if not rt or not rt.p2000_available or not rt.p2000_incidents:
            return 0.0

        tier_weights = {1: 0.90, 2: 0.65, 3: 0.35}
        cumulative = 0.0
        for inc in rt.p2000_incidents:
            w = tier_weights.get(inc.severity_tier, 0.25)
            loc_mult = 1.0 if inc.is_home_municipality else 0.45
            time_decay = math.exp(-max(0.0, inc.age_minutes) / 35.0)
            cumulative += w * loc_mult * time_decay

        return _clamp(1.0 - math.exp(-cumulative))

    def _score_macro_grid(
        self,
        rt: RealtimeGridTelemetry | None,
        macro: MacroForecastTelemetry | None,
    ) -> tuple[float, float]:
        """Return (macro_grid_stress [0..1], solar_peak_factor [0..1])."""
        scores: list[float] = []

        if rt and rt.tennet_available:
            mfrr_score = (
                _sigmoid(abs(rt.tennet_mfrrda_mw), midpoint=180.0, steepness=0.015)
                if abs(rt.tennet_mfrrda_mw) > 1.0
                else 0.0
            )
            afrr_score = _sigmoid(abs(rt.tennet_afrr_mw), midpoint=550.0, steepness=0.006)
            scores.append(_clamp(max(mfrr_score, 0.75 * afrr_score)))

        if rt and rt.frequency_available:
            f_dev = _sigmoid(rt.frequency_deviation_hz, midpoint=0.095, steepness=35.0)
            rocof = _sigmoid(abs(rt.rocof_mhz_per_s), midpoint=15.0, steepness=0.25)
            scores.append(_clamp(max(f_dev, 0.7 * rocof)))

        solar_peak = 0.0
        if macro and macro.ned_available:
            solar_peak = _sigmoid(macro.ned_solar_utilization_pct, midpoint=68.0, steepness=0.12)
            ramp_stress = _sigmoid(macro.ned_max_ramp_pct_per_h, midpoint=22.0, steepness=0.18)
            scores.append(_clamp(0.65 * ramp_stress + 0.35 * solar_peak))

        if macro and macro.entsoe_available:
            load_stress = _sigmoid(macro.entsoe_load_ratio, midpoint=0.86, steepness=14.0)
            unavail_stress = _sigmoid(macro.entsoe_unavailable_mw, midpoint=2200.0, steepness=0.0012)
            scores.append(_clamp(max(load_stress, unavail_stress)))

        if not scores:
            return 0.0, solar_peak

        scores.sort(reverse=True)
        combined = scores[0] + sum(0.20 * s for s in scores[1:])
        return _clamp(combined), solar_peak

    def _compute_confidence(
        self,
        p1: LocalP1Telemetry | None,
        rt: RealtimeGridTelemetry | None,
        dso: RegionalDsoTelemetry | None,
        macro: MacroForecastTelemetry | None,
    ) -> tuple[float, list[str], list[str]]:
        weights = {
            "p1_smart_meter": (0.28, bool(p1 and p1.p1_healthy)),
            "open_meteo_weather": (0.16, bool(macro and macro.open_meteo_available)),
            "enexis_dso": (0.14, bool(dso and dso.enexis_available)),
            "tennet_imbalance": (0.10, bool(rt and rt.tennet_available)),
            "knmi_warnings": (0.10, bool(dso and dso.knmi_available)),
            "p2000_emergency": (0.08, bool(rt and rt.p2000_available)),
            "grid_frequency_50hz": (0.06, bool(rt and rt.frequency_available)),
            "ned_renewables": (0.04, bool(macro and macro.ned_available)),
            "entsoe_transmission": (0.04, bool(macro and macro.entsoe_available)),
        }
        active = [name for name, (_, ok) in weights.items() if ok]
        stale = [name for name, (_, ok) in weights.items() if not ok]
        conf = sum(w for _, (w, ok) in weights.items() if ok) * 100.0
        return round(conf, 1), active, stale

    @staticmethod
    def _risk_tier(prob_pct: float) -> str:
        if prob_pct >= 60.0:
            return RISK_TIER_CRITICAL
        if prob_pct >= 30.0:
            return RISK_TIER_HIGH
        if prob_pct >= 10.0:
            return RISK_TIER_ELEVATED
        return RISK_TIER_NOMINAL

    def calculate(
        self,
        now: datetime,
        p1: LocalP1Telemetry | None,
        rt: RealtimeGridTelemetry | None,
        dso: RegionalDsoTelemetry | None,
        macro: MacroForecastTelemetry | None,
    ) -> RiskAssessment:
        """Compute calibrated 2h, 24h, and 72h outage probabilities."""
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        # Count each ground-truth signal once: the same P1 sample can reach the
        # engine several times when other layers refresh in between.
        if (
            p1
            and p1.ground_truth_outage_detected
            and p1.timestamp != self._last_ground_truth_ts
        ):
            self._last_ground_truth_ts = p1.timestamp
            self.brier_tracker.record_outage(p1.timestamp)

        # --- 1. Score all 5 layers for the 2-Hour Nowcast ---
        l0 = self._dynamic_prior_log_odds(now)
        h_p1, h_overvolt, p1_stability = self._score_local_p1(p1)
        h_dso, planned_maint = self._score_dso_proximity(dso)
        h_p2000 = self._score_p2000(rt)
        h_macro, solar_peak = self._score_macro_grid(rt, macro)
        h_knmi_now = self._score_knmi(dso, now)

        current_wp: HourlyWeatherPoint | None = None
        antecedent_rain = macro.antecedent_rain_72h_mm if (macro and macro.open_meteo_available) else 0.0
        if macro and macro.hourly_weather:
            current_wp = min(
                macro.hourly_weather,
                key=lambda wp: abs((wp.time - now).total_seconds()),
            )

        h_wind, h_soil, h_conv_weather, h_thermal = self._score_weather_point(
            current_wp, antecedent_rain
        )
        h_conv = max(h_conv_weather, self._score_lightning(p1, current_wp.cape_jkg if current_wp else 0.0))

        # Individual layer contributions
        c_p1 = self.W_LOCAL_P1 * h_p1
        c_dso = self.W_DSO_PROXIMITY * h_dso
        c_p2000 = self.W_P2000 * h_p2000
        c_wind = self.W_WEATHER_WIND * h_wind
        c_conv = self.W_WEATHER_CONVECTIVE * h_conv
        c_thermal = self.W_WEATHER_THERMAL * h_thermal
        c_knmi = self.W_KNMI_WARNING * h_knmi_now
        c_macro = self.W_MACRO_GRID * h_macro

        # Fuse numerical weather + KNMI official warning with correlation discounting
        c_physical_weather = max(c_wind, c_conv, c_thermal) + 0.35 * (
            c_wind + c_conv + c_thermal - max(c_wind, c_conv, c_thermal)
        )
        c_weather_fused = self._fuse_correlated_weather(c_physical_weather, c_knmi)

        # Compound interaction terms
        active_interactions: list[str] = []
        nearby_fault = max(h_dso, h_p2000)

        int_p1_near = self.W_INT_P1_X_NEARBY * (h_p1 * nearby_fault)
        if int_p1_near >= 0.35:
            active_interactions.append("Cascading Feeder Risk (P1 Instability × Nearby Fault)")

        int_wind_soil = self.W_INT_WIND_X_SOIL * (h_wind * h_soil)
        if int_wind_soil >= 0.30:
            active_interactions.append("Uprooting/Debris Risk (High Gusts × Saturated Soil)")

        int_solar_ov = self.W_INT_SOLAR_X_CONGESTION_X_OVERVOLT * (
            solar_peak * max(0.25, self.congestion_score) * h_overvolt
        )
        if int_solar_ov >= 0.25:
            active_interactions.append("Local Overvoltage Risk (Solar Peak × Feeder Congestion × >247V)")

        int_therm_macro = self.W_INT_THERMAL_X_MACRO * (h_thermal * h_macro)
        if int_therm_macro >= 0.25:
            active_interactions.append("Grid Overload Risk (Thermal Extreme × Macro Grid Stress)")

        int_light_p1 = self.W_INT_LIGHTNING_X_P1 * (h_conv * h_p1)
        if int_light_p1 >= 0.30:
            active_interactions.append("Surge/Recloser Risk (Active Lightning × P1 Transient)")

        c_interactions = (
            int_p1_near + int_wind_soil + int_solar_ov + int_therm_macro + int_light_p1
        )

        # Scheduled local maintenance raises probability floor decisively
        c_maint = 6.5 if planned_maint else 0.0
        if planned_maint:
            active_interactions.append("Scheduled Enexis Maintenance in Postcode")

        total_log_odds_2h = (
            l0
            + c_p1
            + c_dso
            + c_p2000
            + c_weather_fused
            + c_macro
            + c_interactions
            + c_maint
        )
        prob_2h = round(_inv_logit(total_log_odds_2h) * 100.0, 2)

        # --- 2. Compute Hourly Forecast Curve (0..72h) & Horizon Aggregations ---
        hourly_72h: list[dict[str, Any]] = []
        future_points = [
            wp for wp in (macro.hourly_weather if macro else [])
            if wp.time >= now - timedelta(minutes=30) and wp.time <= now + timedelta(hours=72)
        ]

        for wp in future_points:
            hours_ahead = max(0.0, (wp.time - now).total_seconds() / 3600.0)
            persist = math.exp(-hours_ahead / 2.2)

            hw, hs, hc, ht = self._score_weather_point(wp, antecedent_rain)
            h_knmi_t = self._score_knmi(dso, wp.time)
            cw_t = self.W_WEATHER_WIND * hw
            cc_t = self.W_WEATHER_CONVECTIVE * hc
            ct_t = self.W_WEATHER_THERMAL * ht
            c_phys_t = max(cw_t, cc_t, ct_t) + 0.35 * (cw_t + cc_t + ct_t - max(cw_t, cc_t, ct_t))
            c_wf_t = self._fuse_correlated_weather(c_phys_t, self.W_KNMI_WARNING * h_knmi_t)

            rad_solar = _sigmoid(wp.shortwave_radiation_wm2, midpoint=550.0, steepness=0.01)
            solar_t = max(
                rad_solar,
                (macro.ned_max_solar_24h_pct / 100.0) if (macro and hours_ahead <= 24) else 0.0,
            )

            l_hour = (
                self._dynamic_prior_log_odds(wp.time)
                + c_wf_t
                + self.W_INT_WIND_X_SOIL * (hw * hs)
                + self.W_MACRO_GRID * (h_macro * math.exp(-hours_ahead / 12.0))
                + (c_p1 + c_dso + c_p2000 + int_p1_near) * persist
                + 1.15 * (solar_t * self.congestion_score)
            )
            p_hour = round(_inv_logit(l_hour) * 100.0, 2)
            hourly_72h.append({
                "time": wp.time.isoformat(),
                "probability_pct": p_hour,
                "wind_gusts_kmh": round(wp.wind_gusts_kmh, 1),
                "cape_jkg": round(wp.cape_jkg, 0),
                "temperature_c": round(wp.temperature_c, 1),
            })

        hourly_24h = hourly_72h[:24]

        def _aggregate_horizon(points: list[dict[str, Any]], floor_prob: float) -> float:
            if not points:
                return floor_prob
            blocks = [p["probability_pct"] / 100.0 for p in points[::2]]
            survival = 1.0
            for b in blocks:
                survival *= 1.0 - (b * 0.65)
            agg = (1.0 - survival) * 100.0
            return round(max(floor_prob, min(99.5, agg)), 2)

        prob_24h = _aggregate_horizon(hourly_24h, prob_2h)
        prob_72h = _aggregate_horizon(hourly_72h, prob_24h)

        # --- 3. Explainability ---
        contributions = {
            "Local P1 Instability": round(c_p1, 3),
            "Nearby DSO Outage": round(c_dso, 3),
            "P2000 Emergency Precursor": round(c_p2000, 3),
            "Weather & KNMI Hazard": round(c_weather_fused + int_wind_soil, 3),
            "National/EU Grid Stress": round(c_macro + int_therm_macro, 3),
            "Compound Interactions": round(c_interactions, 3),
        }
        if planned_maint:
            contributions["Scheduled Enexis Maintenance"] = round(c_maint, 3)

        top_drivers = sorted(
            [(k, v) for k, v in contributions.items() if v >= 0.25],
            key=lambda x: x[1],
            reverse=True,
        )
        if not top_drivers:
            dominant_driver = "Nominal Grid Conditions"
        elif len(top_drivers) == 1:
            dominant_driver = top_drivers[0][0]
        else:
            dominant_driver = f"{top_drivers[0][0]} + {top_drivers[1][0]}"

        imminent_precursor = bool(
            (h_p1 >= 0.45 and nearby_fault >= 0.35)
            or (h_p1 >= 0.50 and h_conv >= 0.50)
            or (h_p1 >= 0.78)
            or (prob_2h >= 65.0)
        )

        self.brier_tracker.record_prediction(now, prob_2h)
        brier_score, brier_samples = self.brier_tracker.evaluate(now)

        confidence_pct, active_sources, stale_sources = self._compute_confidence(
            p1, rt, dso, macro
        )

        source_diagnostics: dict[str, str] = {}
        if p1:
            source_diagnostics["p1_smart_meter"] = (
                f"ok ({p1.voltages})" if p1.p1_healthy else "no valid voltage reading"
            )
        if rt and rt.diagnostics:
            source_diagnostics.update(rt.diagnostics)
        if dso and dso.diagnostics:
            source_diagnostics.update(dso.diagnostics)
        if macro and macro.diagnostics:
            source_diagnostics.update(macro.diagnostics)

        outage_details: dict[str, Any] = {
            "enexis_outages": [
                {
                    "postcode": o.postcode_prefix,
                    "distance_km": o.estimated_distance_km,
                    "is_planned": o.is_planned,
                    "summary": o.summary,
                    "affected_customers": o.affected_customers,
                }
                for o in (dso.enexis_active_outages if dso else [])
            ],
            "enexis_nearest_active_km": dso.enexis_nearest_active_km if dso else None,
            "knmi_warnings": [
                {
                    "phenomenon": w.phenomenon,
                    "color": w.color,
                    "probability_pct": round(w.probability_midpoint * 100),
                    "onset": w.onset.isoformat() if w.onset else None,
                    "expires": w.expires.isoformat() if w.expires else None,
                    "area": w.area_description,
                }
                for w in (dso.knmi_warnings if dso else [])
            ],
            "p2000_incidents": [
                {
                    "title": inc.title,
                    "municipality": inc.municipality,
                    "is_home": inc.is_home_municipality,
                    "severity_tier": inc.severity_tier,
                    "keywords": inc.matched_keywords,
                    "age_minutes": inc.age_minutes,
                }
                for inc in (rt.p2000_incidents if rt else [])
            ],
        }

        live_telemetry: dict[str, Any] = {
            "p1_voltages": p1.voltages if p1 else {},
            "p1_max_deviation_v": p1.max_voltage_deviation_v if p1 else 0.0,
            "p1_imbalance_v": p1.phase_imbalance_v if p1 else 0.0,
            "p1_voltage_std_15m": p1.voltage_std_15m if p1 else 0.0,
            "p1_sags_15m": p1.sags_delta_15m if p1 else 0,
            "p1_swells_15m": p1.swells_delta_15m if p1 else 0,
            "p1_fails_15m": p1.power_fail_any_delta_15m if p1 else 0,
            "p1_long_fails_15m": p1.power_fail_long_delta_15m if p1 else 0,
            "lightning_distance_km": p1.lightning_distance_km if p1 else None,
            "lightning_count": p1.lightning_count if p1 else 0,
            "lightning_approaching": p1.lightning_approaching if p1 else False,
            "grid_frequency_hz": rt.grid_frequency_hz if (rt and rt.frequency_available) else None,
            "grid_frequency_dev_hz": rt.frequency_deviation_hz if (rt and rt.frequency_available) else None,
            "grid_frequency_source": rt.frequency_source if rt else None,
            "rocof_mhz_per_s": rt.rocof_mhz_per_s if (rt and rt.frequency_available) else None,
            "tennet_afrr_mw": rt.tennet_afrr_mw if (rt and rt.tennet_available) else None,
            "tennet_mfrrda_mw": rt.tennet_mfrrda_mw if (rt and rt.tennet_available) else None,
            "tennet_imbalance_price": rt.tennet_imbalance_price if (rt and rt.tennet_available) else None,
            "ned_solar_pct": macro.ned_solar_utilization_pct if (macro and macro.ned_available) else None,
            "ned_wind_pct": macro.ned_wind_utilization_pct if (macro and macro.ned_available) else None,
            "ned_max_ramp_pct_h": macro.ned_max_ramp_pct_per_h if (macro and macro.ned_available) else None,
            "entsoe_peak_load_mw": macro.entsoe_peak_load_mw if (macro and macro.entsoe_available) else None,
            "entsoe_unavailable_mw": macro.entsoe_unavailable_mw if (macro and macro.entsoe_available) else None,
            "antecedent_rain_72h_mm": macro.antecedent_rain_72h_mm if (macro and macro.open_meteo_available) else None,
            "soil_moisture": macro.current_soil_moisture if (macro and macro.open_meteo_available) else None,
            "current_gust_kmh": round(current_wp.wind_gusts_kmh, 1) if current_wp else None,
            "current_cape_jkg": round(current_wp.cape_jkg, 0) if current_wp else None,
            "current_temp_c": round(current_wp.temperature_c, 1) if current_wp else None,
        }

        return RiskAssessment(
            timestamp=now,
            probability_2h=prob_2h,
            probability_24h=prob_24h,
            probability_72h=prob_72h,
            risk_tier=self._risk_tier(prob_2h),
            dominant_driver=dominant_driver,
            imminent_precursor=imminent_precursor,
            scheduled_maintenance_active=planned_maint,
            data_confidence_pct=confidence_pct,
            p1_stability_index=p1_stability,
            layer_contributions_2h=contributions,
            active_interactions=active_interactions,
            active_sources=active_sources,
            stale_sources=stale_sources,
            hourly_forecast_24h=hourly_24h,
            hourly_forecast_72h=hourly_72h,
            brier_score=brier_score,
            brier_samples=brier_samples,
            source_diagnostics=source_diagnostics,
            outage_details=outage_details,
            live_telemetry=live_telemetry,
        )
