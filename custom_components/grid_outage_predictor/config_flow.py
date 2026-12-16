"""Config and options flow for GridSeer (P1 meter, location, external APIs)."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_BLITZORTUNG_COUNTER,
    CONF_BLITZORTUNG_DISTANCE,
    CONF_CONGESTION_TIER,
    CONF_ENABLE_ENEXIS_SCRAPE,
    CONF_ENABLE_NETZFREQUENZ_FALLBACK,
    CONF_ENABLE_OPEN_METEO,
    CONF_ENABLE_P2000,
    CONF_ENTSOE_TOKEN,
    CONF_GRIDRADAR_TOKEN,
    CONF_KNMI_API_KEY,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_MUNICIPALITY,
    CONF_NED_API_KEY,
    CONF_NEIGHBOR_MUNICIPALITIES,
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
    CONF_POSTCODE,
    CONF_TENNET_API_KEY,
    CONF_UPS_STATUS_ENTITY,
    DOMAIN,
    NAME,
)

SENSOR_SELECTOR = selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
ANY_ENTITY_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain=["sensor", "binary_sensor"])
)
SECRET_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
CONGESTION_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=["normal", "limited", "congested", "severe"],
        mode=selector.SelectSelectorMode.DROPDOWN,
        translation_key="congestion_tier",
    )
)

OPTIONAL_SENSOR_KEYS = (
    CONF_P1_VOLTAGE_L2,
    CONF_P1_VOLTAGE_L3,
    CONF_P1_SAGS_L1,
    CONF_P1_SAGS_L2,
    CONF_P1_SAGS_L3,
    CONF_P1_SWELLS_L1,
    CONF_P1_SWELLS_L2,
    CONF_P1_SWELLS_L3,
    CONF_P1_POWER_FAIL_ANY,
    CONF_P1_POWER_FAIL_LONG,
    CONF_P1_FREQUENCY,
    CONF_BLITZORTUNG_DISTANCE,
    CONF_BLITZORTUNG_COUNTER,
)
API_KEYS = (
    CONF_TENNET_API_KEY,
    CONF_ENTSOE_TOKEN,
    CONF_NED_API_KEY,
    CONF_KNMI_API_KEY,
    CONF_GRIDRADAR_TOKEN,
)
FEED_TOGGLES = (
    CONF_ENABLE_OPEN_METEO,
    CONF_ENABLE_ENEXIS_SCRAPE,
    CONF_ENABLE_P2000,
    CONF_ENABLE_NETZFREQUENZ_FALLBACK,
)


def _suggest(cur: dict[str, Any], key: str) -> dict[str, Any]:
    value = cur.get(key)
    return {"suggested_value": value} if value not in (None, "") else {}


def _p1_schema(cur: dict[str, Any]) -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Required(CONF_P1_VOLTAGE_L1, description=_suggest(cur, CONF_P1_VOLTAGE_L1)): SENSOR_SELECTOR
    }
    for key in OPTIONAL_SENSOR_KEYS:
        fields[vol.Optional(key, description=_suggest(cur, key))] = SENSOR_SELECTOR
    fields[vol.Optional(CONF_UPS_STATUS_ENTITY, description=_suggest(cur, CONF_UPS_STATUS_ENTITY))] = (
        ANY_ENTITY_SELECTOR
    )
    return vol.Schema(fields)


def _location_schema(hass: HomeAssistant, cur: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_POSTCODE, description=_suggest(cur, CONF_POSTCODE)): str,
            vol.Optional(CONF_MUNICIPALITY, description=_suggest(cur, CONF_MUNICIPALITY)): str,
            vol.Optional(
                CONF_NEIGHBOR_MUNICIPALITIES,
                description=_suggest(cur, CONF_NEIGHBOR_MUNICIPALITIES),
            ): str,
            vol.Required(
                CONF_CONGESTION_TIER, default=cur.get(CONF_CONGESTION_TIER, "normal")
            ): CONGESTION_SELECTOR,
            vol.Required(
                CONF_LATITUDE, default=cur.get(CONF_LATITUDE, hass.config.latitude)
            ): vol.Coerce(float),
            vol.Required(
                CONF_LONGITUDE, default=cur.get(CONF_LONGITUDE, hass.config.longitude)
            ): vol.Coerce(float),
        }
    )


def _apis_schema(cur: dict[str, Any]) -> vol.Schema:
    fields: dict[Any, Any] = {}
    for key in API_KEYS:
        fields[vol.Optional(key, description=_suggest(cur, key))] = SECRET_SELECTOR
    for key in FEED_TOGGLES:
        fields[vol.Required(key, default=cur.get(key, True))] = bool
    return vol.Schema(fields)


def _validate_p1(hass: HomeAssistant, user_input: dict[str, Any]) -> dict[str, str]:
    v_l1 = user_input.get(CONF_P1_VOLTAGE_L1)
    if not v_l1 or hass.states.get(v_l1) is None:
        return {CONF_P1_VOLTAGE_L1: "p1_entity_required"}
    return {}


def _clean_location(user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    pc = re.sub(r"\D", "", str(user_input.get(CONF_POSTCODE, "")))
    if len(pc) < 4:
        return user_input, {CONF_POSTCODE: "invalid_postcode"}
    cleaned = dict(user_input)
    cleaned[CONF_POSTCODE] = pc[:4]
    cleaned.setdefault(CONF_MUNICIPALITY, "")
    cleaned.setdefault(CONF_NEIGHBOR_MUNICIPALITIES, "")
    return cleaned, {}


def _fill_blanks(user_input: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """Store cleared optional fields as "" so they override older values."""
    filled = dict(user_input)
    for key in keys:
        filled.setdefault(key, "")
    return filled


class GridOutagePredictorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Three-step config flow: P1 meter, location, external APIs."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Step 1: local P1 smart meter and optional local sensors."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_p1(self.hass, user_input)
            if not errors:
                self._data.update(_fill_blanks(user_input, (*OPTIONAL_SENSOR_KEYS, CONF_UPS_STATUS_ENTITY)))
                return await self.async_step_location()
        return self.async_show_form(
            step_id="user", data_schema=_p1_schema(user_input or {}), errors=errors
        )

    async def async_step_location(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Step 2: postcode, municipality and congestion baseline."""
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned, errors = _clean_location(user_input)
            if not errors:
                self._data.update(cleaned)
                return await self.async_step_apis()
        return self.async_show_form(
            step_id="location",
            data_schema=_location_schema(self.hass, user_input or {}),
            errors=errors,
        )

    async def async_step_apis(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Step 3: optional API keys and free feeds."""
        if user_input is not None:
            self._data.update(_fill_blanks(user_input, API_KEYS))
            pc = self._data.get(CONF_POSTCODE, "NL")
            await self.async_set_unique_id(f"{DOMAIN}_{pc}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=f"{NAME} {pc}", data=self._data)
        return self.async_show_form(step_id="apis", data_schema=_apis_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return GridOutageOptionsFlow()


class GridOutageOptionsFlow(config_entries.OptionsFlow):
    """Change P1 entities, location, API keys and feeds without re-adding."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}

    @property
    def _current(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options, **self._options}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_p1(self.hass, user_input)
            if not errors:
                self._options.update(_fill_blanks(user_input, (*OPTIONAL_SENSOR_KEYS, CONF_UPS_STATUS_ENTITY)))
                return await self.async_step_location()
        return self.async_show_form(
            step_id="init", data_schema=_p1_schema(user_input or self._current), errors=errors
        )

    async def async_step_location(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned, errors = _clean_location(user_input)
            if not errors:
                self._options.update(cleaned)
                return await self.async_step_apis()
        return self.async_show_form(
            step_id="location",
            data_schema=_location_schema(self.hass, user_input or self._current),
            errors=errors,
        )

    async def async_step_apis(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            self._options.update(_fill_blanks(user_input, API_KEYS))
            return self.async_create_entry(title="", data=self._options)
        return self.async_show_form(step_id="apis", data_schema=_apis_schema(self._current))
