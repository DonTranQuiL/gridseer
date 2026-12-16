"""Binary sensor platform for instant Home Assistant alerting."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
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
class GridOutageBinaryDescription(BinarySensorEntityDescription):
    is_on_fn: Callable[[RiskAssessment], bool]
    attr_fn: Callable[[RiskAssessment], dict[str, Any]] | None = None


BINARY_SENSORS: tuple[GridOutageBinaryDescription, ...] = (
    GridOutageBinaryDescription(
        key="imminent_precursor",
        translation_key="imminent_precursor",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:alert-octagon",
        is_on_fn=lambda r: r.imminent_precursor,
        attr_fn=lambda r: {
            "probability_2h": r.probability_2h,
            "dominant_driver": r.dominant_driver,
            "active_interactions": r.active_interactions,
            "p1_stability_index": r.p1_stability_index,
        },
    ),
    GridOutageBinaryDescription(
        key="scheduled_maintenance",
        translation_key="scheduled_maintenance",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:wrench-clock",
        is_on_fn=lambda r: r.scheduled_maintenance_active,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: GridOutageRuntimeData = entry.runtime_data
    async_add_entities(
        GridOutageBinarySensor(runtime.fusion, entry, desc) for desc in BINARY_SENSORS
    )


class GridOutageBinarySensor(CoordinatorEntity[FusionRiskCoordinator], BinarySensorEntity):
    """Binary alert entity for Grid Outage Predictor."""

    entity_description: GridOutageBinaryDescription
    _attr_has_entity_name = True
    # Large, fast-changing diagnostics stay out of the recorder database
    _unrecorded_attributes = frozenset(UNRECORDED_ATTRIBUTES)

    def __init__(
        self,
        coordinator: FusionRiskCoordinator,
        entry: ConfigEntry,
        description: GridOutageBinaryDescription,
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
    def is_on(self) -> bool:
        if self.coordinator.data is None:
            return False
        return self.entity_description.is_on_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.coordinator.data is None or self.entity_description.attr_fn is None:
            return None
        return self.entity_description.attr_fn(self.coordinator.data)
