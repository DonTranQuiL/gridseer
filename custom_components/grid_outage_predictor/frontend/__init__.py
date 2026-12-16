"""Automatic static path serving & Lovelace resource registration for embedded card."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from ..const import DOMAIN, JSMODULES, URL_BASE

_LOGGER = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).parent


class JSModuleRegistration:
    """Serve embedded frontend JS modules and auto-register them in Lovelace."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def async_register(self) -> None:
        """Register static HTTP path and ensure Lovelace loads the embedded card."""
        domain_data = self.hass.data.setdefault(DOMAIN, {})
        if domain_data.get("frontend_registered"):
            return

        await self._async_register_static_path()
        await self._async_register_lovelace_modules()
        domain_data["frontend_registered"] = True

    async def _async_register_static_path(self) -> None:
        """Expose custom_components/grid_outage_predictor/frontend at /grid_outage_predictor."""
        try:
            await self.hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        url_path=URL_BASE,
                        path=str(FRONTEND_DIR),
                        cache_headers=False,
                    )
                ]
            )
            _LOGGER.debug("Registered static frontend path %s -> %s", URL_BASE, FRONTEND_DIR)
        except RuntimeError as err:
            # Path may already be registered after a reload
            _LOGGER.debug("Static path %s already registered: %s", URL_BASE, err)

    async def _async_register_lovelace_modules(self) -> None:
        """Register JS modules as Lovelace resources (Storage mode) or extra JS URL (YAML mode)."""
        lovelace: Any = self.hass.data.get("lovelace")
        if lovelace is None:
            _LOGGER.debug("Lovelace not loaded; falling back to add_extra_js_url")
            self._register_extra_js_fallback()
            return

        # HA 2026.2+ renamed LovelaceData.mode -> LovelaceData.resource_mode
        if isinstance(lovelace, dict):
            mode = lovelace.get("resource_mode") or lovelace.get("mode")
            resources = lovelace.get("resources")
        else:
            mode = getattr(lovelace, "resource_mode", None) or getattr(lovelace, "mode", None)
            resources = getattr(lovelace, "resources", None)

        if mode != "storage" or resources is None:
            _LOGGER.info(
                "Lovelace mode is '%s'; loading Grid Outage Predictor card via extra JS URL "
                "(for deterministic YAML-mode load order, you may also add %s/%s as a module resource)",
                mode,
                URL_BASE,
                JSMODULES[0]["filename"],
            )
            self._register_extra_js_fallback()
            return

        if hasattr(resources, "loaded") and not resources.loaded:
            await resources.async_load()

        existing_items = list(resources.async_items())

        for module in JSMODULES:
            base_url = f"{URL_BASE}/{module['filename']}"
            versioned_url = f"{base_url}?v={module['version']}"

            matched = [
                item
                for item in existing_items
                if isinstance(item.get("url"), str) and item["url"].split("?")[0] == base_url
            ]

            if not matched:
                await resources.async_create_item(
                    {"res_type": "module", "url": versioned_url}
                )
                _LOGGER.info("Auto-registered Lovelace card resource: %s", versioned_url)
            else:
                primary = matched[0]
                if primary.get("url") != versioned_url:
                    await resources.async_update_item(
                        primary["id"],
                        {"res_type": "module", "url": versioned_url},
                    )
                    _LOGGER.info("Updated Lovelace card resource to %s", versioned_url)
                # Clean up any accidental duplicate entries for the same card
                for dup in matched[1:]:
                    await resources.async_delete_item(dup["id"])

    def _register_extra_js_fallback(self) -> None:
        for module in JSMODULES:
            url = f"{URL_BASE}/{module['filename']}?v={module['version']}"
            add_extra_js_url(self.hass, url)
