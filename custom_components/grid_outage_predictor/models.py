"""Typed data models for the 5-layer Grid Outage Predictor."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class LocalP1Telemetry:
    """Layer 1: Zero-latency local physical grid readings from P1 smart meter & local sensors."""

    timestamp: datetime
    voltages: dict[str, float] = field(default_factory=dict)  # L1, L2, L3
    max_voltage_deviation_v: float = 0.0
    max_voltage_v: float = 230.0
    min_voltage_v: float = 230.0
    phase_imbalance_v: float = 0.0
    voltage_std_15m: float = 0.0
    sags_delta_15m: int = 0
    swells_delta_15m: int = 0
    power_fail_any_delta_15m: int = 0
    power_fail_long_delta_15m: int = 0
    p1_frequency_hz: float | None = None
    lightning_distance_km: float | None = None
    lightning_count: int = 0
    lightning_approaching: bool = False
    ups_on_battery: bool = False
    p1_healthy: bool = False
    ground_truth_outage_detected: bool = False


@dataclass
class P2000Incident:
    """Parsed emergency dispatch relevant to power grid stability."""

    title: str
    municipality: str
    is_home_municipality: bool
    severity_tier: int  # 1 = critical electrical, 2 = infra damage, 3 = storm/flood
    matched_keywords: list[str]
    age_minutes: float


@dataclass
class RealtimeGridTelemetry:
    """Layer 3 (real-time) & Layer 5 (emergency precursors)."""

    timestamp: datetime
    # TenneT Balance Delta High Res
    tennet_available: bool = False
    tennet_afrr_mw: float = 0.0
    tennet_mfrrda_mw: float = 0.0  # Emergency / incident reserve
    tennet_imbalance_price: float | None = None
    # 50 Hz Continental Frequency
    frequency_available: bool = False
    frequency_source: str | None = None
    grid_frequency_hz: float = 50.0
    frequency_deviation_hz: float = 0.0
    rocof_mhz_per_s: float = 0.0
    # P2000 Emergency Precursors
    p2000_available: bool = False
    p2000_incidents: list[P2000Incident] = field(default_factory=list)
    p2000_stress_raw: float = 0.0
    diagnostics: dict[str, str] = field(default_factory=dict)


@dataclass
class KnmiWarningItem:
    """Active KNMI warning overlapping user coordinates."""

    phenomenon: str
    color: str  # yellow, orange, red
    probability_midpoint: float
    onset: datetime | None
    expires: datetime | None
    area_description: str = ""


@dataclass
class EnexisOutageItem:
    """Active or planned Enexis outage/maintenance item."""

    postcode_prefix: str
    estimated_distance_km: float
    is_planned: bool
    summary: str = ""
    affected_customers: int | None = None


@dataclass
class RegionalDsoTelemetry:
    """Layer 2 (Enexis DSO) & Layer 4 (KNMI official polygons)."""

    timestamp: datetime
    enexis_available: bool = False
    enexis_active_outages: list[EnexisOutageItem] = field(default_factory=list)
    enexis_planned_maintenance_local: bool = False
    enexis_nearest_active_km: float | None = None
    knmi_available: bool = False
    knmi_warnings: list[KnmiWarningItem] = field(default_factory=list)
    diagnostics: dict[str, str] = field(default_factory=dict)


@dataclass
class HourlyWeatherPoint:
    """Single hourly weather forecast point from Open-Meteo."""

    time: datetime
    wind_gusts_kmh: float
    wind_speed_kmh: float
    precipitation_mm: float
    snowfall_cm: float
    temperature_c: float
    soil_moisture: float
    cape_jkg: float
    shortwave_radiation_wm2: float


@dataclass
class MacroForecastTelemetry:
    """Layer 3 (ENTSO-E, NED) & Layer 4 (Open-Meteo 72h)."""

    timestamp: datetime
    open_meteo_available: bool = False
    antecedent_rain_72h_mm: float = 0.0
    current_soil_moisture: float = 0.25
    hourly_weather: list[HourlyWeatherPoint] = field(default_factory=list)
    # Nationaal Energie Dashboard
    ned_available: bool = False
    ned_solar_utilization_pct: float = 0.0
    ned_wind_utilization_pct: float = 0.0
    ned_max_solar_24h_pct: float = 0.0
    ned_max_ramp_pct_per_h: float = 0.0
    # ENTSO-E Transparency Platform
    entsoe_available: bool = False
    entsoe_peak_load_mw: float | None = None
    entsoe_load_ratio: float = 0.65  # Normalized against Dutch historical peak (~18500 MW)
    entsoe_active_unavailability_count: int = 0
    entsoe_unavailable_mw: float = 0.0
    diagnostics: dict[str, str] = field(default_factory=dict)


@dataclass
class RiskAssessment:
    """Computed multi-horizon probabilistic risk output."""

    timestamp: datetime
    probability_2h: float  # 0.0 - 100.0
    probability_24h: float  # 0.0 - 100.0
    probability_72h: float  # 0.0 - 100.0
    risk_tier: str
    dominant_driver: str
    imminent_precursor: bool
    scheduled_maintenance_active: bool
    data_confidence_pct: float
    p1_stability_index: float  # 0.0 - 100.0 (100 = rock solid)
    layer_contributions_2h: dict[str, float]
    active_interactions: list[str]
    active_sources: list[str]
    stale_sources: list[str]
    hourly_forecast_24h: list[dict[str, Any]]
    hourly_forecast_72h: list[dict[str, Any]]
    brier_score: float | None = None
    brier_samples: int = 0
    source_diagnostics: dict[str, str] = field(default_factory=dict)
    outage_details: dict[str, Any] = field(default_factory=dict)
    live_telemetry: dict[str, Any] = field(default_factory=dict)
