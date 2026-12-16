"""Sensor platform for Grid Outage Predictor."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import FusionRiskCoordinator, GridOutageRuntimeData
from .const import DOMAIN, INTEGRATION_VERSION, NAME
from .models import RiskAssessment

UNRECORDED_ATTRIBUTES = {
    "hourly_forecast",
    "layer_contributions_log_odds",
    "active_interactions",
    "active_sources",
    "stale_sources",
    "source_diagnostics",
    "outage_details",
    "live_telemetry",
}


@dataclass(frozen=True, kw_only=True)
class GridOutageSensorDescription(SensorEntityDescription):
    """Describe a Grid Outage Predictor sensor."""

    value_fn: Callable[[RiskAssessment], Any]
    attr_fn: Callable[[RiskAssessment], dict[str, Any]] | None = None


SENSORS: tuple[GridOutageSensorDescription, ...] = (
    GridOutageSensorDescription(
        key="probability_2h",
        translation_key="probability_2h",
        icon="mdi:transmission-tower-off",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: r.probability_2h,
        attr_fn=lambda r: {
            "risk_tier": r.risk_tier,
            "dominant_driver": r.dominant_driver,
            "data_confidence_pct": r.data_confidence_pct,
            "layer_contributions_log_odds": r.layer_contributions_2h,
            "active_interactions": r.active_interactions,
            "active_sources": r.active_sources,
            "stale_sources": r.stale_sources,
            "source_diagnostics": r.source_diagnostics,
            "outage_details": r.outage_details,
            "live_telemetry": r.live_telemetry,
        },
    ),
    GridOutageSensorDescription(
        key="probability_24h",
        translation_key="probability_24h",
        icon="mdi:weather-lightning-rainy",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: r.probability_24h,
        attr_fn=lambda r: {
            "hourly_forecast": r.hourly_forecast_24h,
            "data_confidence_pct": r.data_confidence_pct,
        },
    ),
    GridOutageSensorDescription(
        key="probability_72h",
        translation_key="probability_72h",
        icon="mdi:calendar-alert",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: r.probability_72h,
        attr_fn=lambda r: {
            "hourly_forecast": r.hourly_forecast_72h,
        },
    ),
    GridOutageSensorDescription(
        key="risk_tier",
        translation_key="risk_tier",
        icon="mdi:shield-alert",
        value_fn=lambda r: r.risk_tier,
        attr_fn=lambda r: {
            "probability_2h": r.probability_2h,
            "probability_24h": r.probability_24h,
            "dominant_driver": r.dominant_driver,
        },
    ),
    GridOutageSensorDescription(
        key="dominant_driver",
        translation_key="dominant_driver",
        icon="mdi:flash-alert",
        value_fn=lambda r: r.dominant_driver,
        attr_fn=lambda r: {
            "active_interactions": r.active_interactions,
            "layer_contributions_log_odds": r.layer_contributions_2h,
        },
    ),
    GridOutageSensorDescription(
        key="data_confidence",
        translation_key="data_confidence",
        icon="mdi:database-check",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: r.data_confidence_pct,
        attr_fn=lambda r: {
            "active_sources": r.active_sources,
            "stale_sources": r.stale_sources,
            "source_diagnostics": r.source_diagnostics,
        },
    ),
    GridOutageSensorDescription(
        key="p1_stability_index",
        translation_key="p1_stability_index",
        icon="mdi:sine-wave",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: r.p1_stability_index,
    ),
    GridOutageSensorDescription(
        key="model_brier_score",
        translation_key="model_brier_score",
        icon="mdi:chart-bell-curve-cumulative",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: r.brier_score,
        attr_fn=lambda r: {
            "evaluated_2h_windows": r.brier_samples,
            "interpretation": "Lower is better (0.000 = perfect calibration)",
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: GridOutageRuntimeData = entry.runtime_data
    async_add_entities(
        GridOutageSensor(runtime.fusion, entry, desc) for desc in SENSORS
    )


class GridOutageSensor(CoordinatorEntity[FusionRiskCoordinator], SensorEntity):
    """Representation of a Grid Outage Predictor sensor."""

    entity_description: GridOutageSensorDescription
    _attr_has_entity_name = True
    # Large, fast-changing diagnostics stay out of the recorder database
    _unrecorded_attributes = frozenset(UNRECORDED_ATTRIBUTES)

    def __init__(
        self,
        coordinator: FusionRiskCoordinator,
        entry: ConfigEntry,
        description: GridOutageSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="DonTranQuiL",
            model=f"{NAME} 5-layer outage risk engine",
            sw_version=INTEGRATION_VERSION,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.coordinator.data is None or self.entity_description.attr_fn is None:
            return None
        return self.entity_description.attr_fn(self.coordinator.data)
