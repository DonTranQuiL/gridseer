"""Layer 2 & Layer 4 Coordinator: Enexis Outages/Maintenance & KNMI Polygon Warnings."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from ..const import (
    CONF_ENABLE_ENEXIS_SCRAPE,
    CONF_KNMI_API_KEY,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_POSTCODE,
    SCAN_INTERVAL_REGIONAL_DSO,
    URL_ENEXIS_OUTAGES,
    URL_KNMI_WARNINGS_FILES,
    USER_AGENT,
)
from ..models import EnexisOutageItem, KnmiWarningItem, RegionalDsoTelemetry

_LOGGER = logging.getLogger(__name__)

ENEXIS_CONTEXT_CHARS = 140

PROB_RANGE_MIDPOINTS = {
    "10-30": 0.20,
    "30-60": 0.45,
    "60-90": 0.75,
    "90-100": 0.95,
}


def point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Pure-Python ray-casting point-in-polygon check for a GeoJSON ring [lon, lat]."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        intersects = ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def point_in_geojson_geometry(lon: float, lat: float, geometry: dict[str, Any] | None) -> bool:
    """Check if (lon, lat) lies inside a GeoJSON Polygon or MultiPolygon."""
    if not geometry or not isinstance(geometry, dict):
        return False
    gtype = geometry.get("type")
    coords = geometry.get("coordinates") or []

    if gtype == "Polygon" and coords:
        if not point_in_ring(lon, lat, coords[0]):
            return False
        # Exclude interior holes
        return not any(point_in_ring(lon, lat, hole) for hole in coords[1:])

    if gtype == "MultiPolygon" and coords:
        for poly in coords:
            if (
                poly
                and point_in_ring(lon, lat, poly[0])
                and not any(point_in_ring(lon, lat, hole) for hole in poly[1:])
            ):
                return True
    return False


def estimate_nl_postcode_distance_km(home_pc4: str, other_pc4: str) -> float:
    """Estimate proximity in km between two Dutch 4-digit postcodes."""
    h = re.sub(r"\D", "", home_pc4)[:4]
    o = re.sub(r"\D", "", other_pc4)[:4]
    if len(h) != 4 or len(o) != 4:
        return 50.0
    if h == o:
        return 0.5
    if h[:3] == o[:3]:
        return 3.0
    if h[:2] == o[:2]:
        return 11.0
    return 40.0


def parse_knmi_warnings_snapshot(
    snapshot: dict[str, Any],
    lat: float,
    lon: float,
) -> list[KnmiWarningItem]:
    """Filter KNMI public weather warnings for operational active polygons overlapping (lat, lon)."""
    results: list[KnmiWarningItem] = []
    warnings = snapshot.get("warnings") or []
    for wset in warnings:
        op_status = str(wset.get("operational_status") or "").lower()
        if op_status not in ("operational", "actual", ""):
            continue
        if str(wset.get("status") or "").lower() != "active":
            continue

        phenomenon = str(wset.get("phenomenon") or "unknown")
        for part in wset.get("parts") or []:
            if str(part.get("status") or "active").lower() != "active":
                continue
            area = part.get("area")
            if area and not point_in_geojson_geometry(lon, lat, area):
                continue

            color = str(part.get("color") or "yellow").lower()
            prob_str = str(part.get("probability_percentage_range") or "60-90")
            prob_mid = PROB_RANGE_MIDPOINTS.get(prob_str, 0.65)

            onset = _parse_iso(part.get("onset") or wset.get("onset"))
            expires = _parse_iso(part.get("expires") or wset.get("expires"))
            desc_obj = part.get("area_description") or part.get("area description") or {}
            desc = desc_obj.get("en") or desc_obj.get("nl") or "" if isinstance(desc_obj, dict) else str(desc_obj)

            results.append(
                KnmiWarningItem(
                    phenomenon=phenomenon,
                    color=color,
                    probability_midpoint=prob_mid,
                    onset=onset,
                    expires=expires,
                    area_description=desc,
                )
            )
    return results


def _parse_iso(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError:
        return None


def parse_enexis_html(html: str, home_postcode: str) -> tuple[list[EnexisOutageItem], bool]:
    """Extract regional electrical outage/maintenance postcodes near the user's postcode."""
    home_pc4 = re.sub(r"\D", "", home_postcode)[:4]
    if len(home_pc4) != 4:
        return [], False

    items: list[EnexisOutageItem] = []
    planned_local = False
    seen: set[tuple[str, bool]] = set()

    # Scan for structured blocks mentioning electricity outages/maintenance and Dutch postcodes
    # Matches 4-digit postcodes in the same regional 2-digit zone as the user
    zone_prefix = home_pc4[:2]
    # A postcode (optionally with letters), never part of a longer number (prices, ids, years)
    pattern = re.compile(rf"(?<![\d.,]){zone_prefix}\d{{2}}(?:\s?[A-Za-z]{{2}})?(?![\d.,])")

    for match in pattern.finditer(html):
        pc4 = match.group(0)[:4]
        start = max(0, match.start() - ENEXIS_CONTEXT_CHARS)
        end = min(len(html), match.end() + ENEXIS_CONTEXT_CHARS)
        context = html[start:end].lower()

        # Ignore gas/water-only incidents unless electricity is also mentioned
        if ("gas" in context or "water" in context) and not any(
            tok in context for tok in ("stroom", "elektriciteit")
        ):
            continue

        is_outage_ctx = any(
            tok in context
            for tok in ("stroomstoring", "stroomonderbreking", "storing", "werkzaamheden", "onderhoud")
        )
        if not is_outage_ctx:
            continue

        is_planned = any(tok in context for tok in ("gepland", "werkzaamheden", "onderhoud"))
        key = (pc4, is_planned)
        if key in seen:
            continue
        seen.add(key)

        dist = estimate_nl_postcode_distance_km(home_pc4, pc4)
        if is_planned and pc4 == home_pc4:
            planned_local = True

        items.append(
            EnexisOutageItem(
                postcode_prefix=pc4,
                estimated_distance_km=dist,
                is_planned=is_planned,
                summary="Planned maintenance" if is_planned else "Active Enexis outage",
            )
        )

    return items, planned_local


class RegionalDsoCoordinator(DataUpdateCoordinator[RegionalDsoTelemetry]):
    """Polls Enexis regional outage map and KNMI official weather warning polygons."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Grid Outage Regional DSO & KNMI",
            update_interval=SCAN_INTERVAL_REGIONAL_DSO,
        )
        self._cfg = config
        self._session = async_get_clientsession(hass)

    async def _fetch_enexis(self) -> tuple[bool, list[EnexisOutageItem], bool, str]:
        if not self._cfg.get(CONF_ENABLE_ENEXIS_SCRAPE, True):
            return False, [], False, "disabled"
        postcode = str(self._cfg.get(CONF_POSTCODE) or "")
        if not postcode:
            return False, [], False, "no postcode configured"

        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json",
            "Accept-Language": "nl-NL,nl;q=0.9",
        }
        try:
            async with self._session.get(
                URL_ENEXIS_OUTAGES,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=18),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning("Enexis scrape HTTP %s", resp.status)
                    return False, [], False, f"HTTP {resp.status}"
                html = await resp.text()
        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.warning("Enexis scrape error: %s", err)
            return False, [], False, f"error: {err}"

        if "storing" not in html.lower():
            _LOGGER.warning(
                "Enexis outage page loaded but contains no outage markers; the page layout "
                "may have changed, so Enexis data is ignored until this is fixed"
            )
            return False, [], False, "page layout changed (no outage markers)"

        items, planned_local = await self.hass.async_add_executor_job(
            parse_enexis_html, html, postcode
        )
        active_cnt = sum(1 for i in items if not i.is_planned)
        planned_cnt = sum(1 for i in items if i.is_planned)
        return True, items, planned_local, f"ok ({active_cnt} active, {planned_cnt} planned near {postcode})"

    async def _fetch_knmi(self) -> tuple[bool, list[KnmiWarningItem], str]:
        api_key = (self._cfg.get(CONF_KNMI_API_KEY) or "").strip()
        if not api_key:
            return False, [], "no API key configured"
        if api_key.lower().startswith("bearer "):
            api_key = api_key[7:].strip()

        lat = float(self._cfg.get(CONF_LATITUDE, self.hass.config.latitude))
        lon = float(self._cfg.get(CONF_LONGITUDE, self.hass.config.longitude))
        headers = {"Authorization": api_key, "User-Agent": USER_AGENT}

        try:
            async with self._session.get(
                URL_KNMI_WARNINGS_FILES,
                params={"maxKeys": "1", "sorting": "desc", "orderBy": "lastModified"},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning("KNMI files list HTTP %s", resp.status)
                    return False, [], f"files list HTTP {resp.status}"
                files_data = await resp.json()

            files = files_data.get("files") or []
            if not files:
                return True, [], "ok (0 warning snapshots)"
            filename = files[0]["filename"]

            url_ep = f"{URL_KNMI_WARNINGS_FILES}/{filename}/url"
            async with self._session.get(
                url_ep, headers=headers, timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning("KNMI download URL HTTP %s", resp.status)
                    return False, [], f"url endpoint HTTP {resp.status}"
                dl_url = (await resp.json()).get("temporaryDownloadUrl")
                if not dl_url:
                    return False, [], "missing temporaryDownloadUrl"

            async with self._session.get(
                dl_url, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status != 200:
                    return False, [], f"snapshot HTTP {resp.status}"
                snapshot = await resp.json()

            warnings = await self.hass.async_add_executor_job(
                parse_knmi_warnings_snapshot, snapshot, lat, lon
            )
            return True, warnings, f"ok ({len(warnings)} active warnings at location)"
        except (TimeoutError, aiohttp.ClientError, ValueError, KeyError) as err:
            _LOGGER.warning("KNMI fetch error: %s", err)
            return False, [], f"error: {err}"

    async def _async_update_data(self) -> RegionalDsoTelemetry:
        now = datetime.now(UTC)
        enexis_res, knmi_res = await asyncio.gather(
            self._fetch_enexis(),
            self._fetch_knmi(),
        )
        enexis_ok, outages, planned_local, enexis_diag = enexis_res
        knmi_ok, warnings, knmi_diag = knmi_res

        active_dists = [o.estimated_distance_km for o in outages if not o.is_planned]
        nearest = min(active_dists) if active_dists else None

        return RegionalDsoTelemetry(
            timestamp=now,
            enexis_available=enexis_ok,
            enexis_active_outages=outages,
            enexis_planned_maintenance_local=planned_local,
            enexis_nearest_active_km=nearest,
            knmi_available=knmi_ok,
            knmi_warnings=warnings,
            diagnostics={
                "enexis_dso": enexis_diag,
                "knmi_warnings": knmi_diag,
            },
        )
