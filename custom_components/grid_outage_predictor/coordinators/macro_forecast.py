"""Layer 3 & Layer 4 Coordinator: Open-Meteo 72h, NED Renewables, ENTSO-E."""
from __future__ import annotations

import asyncio
import io
import logging
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from ..const import (
    CONF_ENABLE_OPEN_METEO,
    CONF_ENTSOE_TOKEN,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_NED_API_KEY,
    ENTSOE_AREA_NL,
    SCAN_INTERVAL_MACRO_FORECAST,
    URL_ENTSOE_API,
    URL_NED_UTILIZATIONS,
    URL_OPEN_METEO_FORECAST,
    USER_AGENT,
)
from ..models import HourlyWeatherPoint, MacroForecastTelemetry

_LOGGER = logging.getLogger(__name__)


def parse_entsoe_load_xml(raw_bytes: bytes) -> float | None:
    """Parse ENTSO-E A65 load forecast XML (handles zipped responses & sparse positions)."""
    xml_blobs: list[bytes] = []
    if raw_bytes.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for name in zf.namelist():
                    if name.endswith(".xml"):
                        xml_blobs.append(zf.read(name))
        except zipfile.BadZipFile:
            return None
    else:
        xml_blobs.append(raw_bytes)

    peak_mw: float | None = None
    for blob in xml_blobs:
        try:
            root = ET.fromstring(blob)
        except ET.ParseError:
            continue
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "quantity" and elem.text:
                try:
                    val = float(elem.text)
                    peak_mw = val if peak_mw is None else max(peak_mw, val)
                except ValueError:
                    pass
    return peak_mw


def parse_entsoe_unavailability_xml(raw_bytes: bytes) -> tuple[int, float]:
    """Parse ENTSO-E A78/A80 unavailability documents (handles ZIP bundles)."""
    xml_blobs: list[bytes] = []
    if raw_bytes.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for name in zf.namelist():
                    if name.endswith(".xml"):
                        xml_blobs.append(zf.read(name))
        except zipfile.BadZipFile:
            return 0, 0.0
    else:
        xml_blobs.append(raw_bytes)

    count = 0
    total_mw = 0.0
    for blob in xml_blobs:
        try:
            root = ET.fromstring(blob)
        except ET.ParseError:
            continue
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "TimeSeries":
                count += 1
                nominal = 0.0
                available = 0.0
                for sub in elem.iter():
                    stag = sub.tag.split("}")[-1]
                    if stag == "production_RegisteredResource.pSRType.powerSystemResources.nominalP" and sub.text:
                        try:
                            nominal = float(sub.text)
                        except ValueError:
                            pass
                    elif stag == "quantity" and sub.text:
                        try:
                            available = float(sub.text)
                        except ValueError:
                            pass
                if nominal > available:
                    total_mw += nominal - available
    return count, round(total_mw, 1)


def extract_ned_members(body: Any) -> list[dict[str, Any]]:
    """Extract utilization rows from NED JSON-LD or plain JSON responses."""
    if isinstance(body, list):
        return [x for x in body if isinstance(x, dict)]
    if isinstance(body, dict):
        for key in ("hydra:member", "member", "data"):
            val = body.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


class MacroForecastCoordinator(DataUpdateCoordinator[MacroForecastTelemetry]):
    """Polls Open-Meteo (72h weather + 72h past rain), NED, and ENTSO-E."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Grid Outage Macro Forecast",
            update_interval=SCAN_INTERVAL_MACRO_FORECAST,
        )
        self._cfg = config
        self._session = async_get_clientsession(hass)
        self._last_entsoe_good: tuple[float | None, int, float] | None = None

    async def _fetch_open_meteo(
        self, now: datetime
    ) -> tuple[bool, float, float, list[HourlyWeatherPoint], str]:
        if not self._cfg.get(CONF_ENABLE_OPEN_METEO, True):
            return False, 0.0, 0.25, [], "disabled"

        lat = float(self._cfg.get(CONF_LATITUDE, self.hass.config.latitude))
        lon = float(self._cfg.get(CONF_LONGITUDE, self.hass.config.longitude))
        params = {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "hourly": (
                "temperature_2m,precipitation,snowfall,wind_speed_10m,"
                "wind_gusts_10m,soil_moisture_0_to_7cm,cape,shortwave_radiation"
            ),
            "past_days": "3",
            "forecast_days": "4",
            "timezone": "UTC",
        }
        try:
            async with self._session.get(
                URL_OPEN_METEO_FORECAST,
                params=params,
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=18),
            ) as resp:
                if resp.status != 200:
                    return False, 0.0, 0.25, [], f"HTTP {resp.status}"
                data = await resp.json()
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("Open-Meteo error: %s", err)
            return False, 0.0, 0.25, [], f"error: {err}"

        hourly = data.get("hourly") or {}
        times = hourly.get("time") or []
        if not times:
            return False, 0.0, 0.25, [], "empty hourly array"

        def _get(arr_key: str, idx: int, default: float = 0.0) -> float:
            arr = hourly.get(arr_key) or []
            if idx < len(arr) and arr[idx] is not None:
                return float(arr[idx])
            return default

        points: list[HourlyWeatherPoint] = []
        antecedent_rain = 0.0
        current_soil = 0.25
        past_cutoff = now - timedelta(hours=72)

        for idx, t_str in enumerate(times):
            try:
                dt = datetime.fromisoformat(t_str).replace(tzinfo=UTC)
            except ValueError:
                continue

            precip = _get("precipitation", idx)
            soil = _get("soil_moisture_0_to_7cm", idx, 0.25)

            if past_cutoff <= dt <= now:
                antecedent_rain += precip
                current_soil = soil

            if dt >= now - timedelta(hours=1):
                points.append(
                    HourlyWeatherPoint(
                        time=dt,
                        wind_gusts_kmh=_get("wind_gusts_10m", idx),
                        wind_speed_kmh=_get("wind_speed_10m", idx),
                        precipitation_mm=precip,
                        snowfall_cm=_get("snowfall", idx),
                        temperature_c=_get("temperature_2m", idx, 12.0),
                        soil_moisture=soil,
                        cape_jkg=_get("cape", idx),
                        shortwave_radiation_wm2=_get("shortwave_radiation", idx),
                    )
                )

        return True, round(antecedent_rain, 1), round(current_soil, 3), points, f"ok ({len(points)}h)"

    async def _fetch_ned(self, now: datetime) -> tuple[bool, float, float, float, float, str]:
        """Fetch Nationaal Energie Dashboard solar & wind utilizations + forecast ramps.

        NOTE: NED API requires granularitytimezone=1 (CET/Europe/Amsterdam);
        value 0 returns empty collections per official ned.nl API documentation.
        """
        api_key = (self._cfg.get(CONF_NED_API_KEY) or "").strip()
        if not api_key:
            return False, 0.0, 0.0, 0.0, 0.0, "no API key configured"

        if api_key.lower().startswith("bearer "):
            api_key = api_key[7:].strip()

        headers = {
            "X-AUTH-TOKEN": api_key,
            "Accept": "application/ld+json",
            "User-Agent": USER_AGENT,
        }
        start_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")
        end_str = (now + timedelta(days=2)).strftime("%Y-%m-%d")
        last_status = "unknown"

        async def _query_type(energy_type: int, classification: int) -> tuple[list[dict[str, Any]], str]:
            params = {
                "point": "0",  # Netherlands total
                "type": str(energy_type),
                "granularity": "5",  # Hourly
                "granularitytimezone": "1",  # MUST be 1 per NED API spec (0 returns empty)
                "classification": str(classification),  # 1=forecast, 2=current
                "activity": "1",  # Providing
                "validfrom[after]": start_str,
                "validfrom[strictly_before]": end_str,
            }
            async with self._session.get(
                URL_NED_UTILIZATIONS,
                params=params,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    body_txt = (await resp.text())[:120].strip()
                    return [], f"HTTP {resp.status}: {body_txt}"
                body = await resp.json()
                return extract_ned_members(body), "HTTP 200"

        try:
            (solar_cur, s_st), (wind_cur, w_st), (solar_fc, f_st) = await asyncio.gather(
                _query_type(2, 2),  # Solar current
                _query_type(1, 2),  # Wind onshore current
                _query_type(2, 1),  # Solar forecast
            )
            last_status = f"solar={s_st}({len(solar_cur)}), wind={w_st}({len(wind_cur)}), fc={f_st}({len(solar_fc)})"
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.warning("NED API error: %s", err)
            return False, 0.0, 0.0, 0.0, 0.0, f"error: {err}"

        if not solar_cur and not wind_cur and not solar_fc:
            _LOGGER.warning("NED API returned no rows (%s)", last_status)
            return False, 0.0, 0.0, 0.0, 0.0, f"empty ({last_status})"

        solar_pct = float(solar_cur[-1].get("percentage") or 0.0) * 100.0 if solar_cur else 0.0
        wind_pct = float(wind_cur[-1].get("percentage") or 0.0) * 100.0 if wind_cur else 0.0

        fc_pcts = [float(x.get("percentage") or 0.0) * 100.0 for x in solar_fc[:24]]
        max_solar_24h = max(fc_pcts) if fc_pcts else solar_pct
        max_ramp = 0.0
        for i in range(1, len(fc_pcts)):
            max_ramp = max(max_ramp, abs(fc_pcts[i] - fc_pcts[i - 1]))

        return (
            True,
            round(solar_pct, 1),
            round(wind_pct, 1),
            round(max_solar_24h, 1),
            round(max_ramp, 1),
            f"ok (solar={solar_pct:.1f}%, wind={wind_pct:.1f}%)",
        )

    async def _fetch_entsoe(self, now: datetime) -> tuple[bool, float | None, int, float, str]:
        """Fetch ENTSO-E NL day-ahead load (A65) and generation unavailability (A80)."""
        token = (self._cfg.get(CONF_ENTSOE_TOKEN) or "").strip()
        if not token:
            return False, None, 0, 0.0, "no token configured"

        p_start = now.strftime("%Y%m%d%H00")
        p_end = (now + timedelta(hours=24)).strftime("%Y%m%d%H00")

        load_params = {
            "securityToken": token,
            "documentType": "A65",
            "processType": "A01",
            "outBiddingZone_Domain": ENTSOE_AREA_NL,
            "periodStart": p_start,
            "periodEnd": p_end,
        }
        unavail_params = {
            "securityToken": token,
            "documentType": "A80",
            "biddingZone_Domain": ENTSOE_AREA_NL,
            "periodStart": p_start,
            "periodEnd": p_end,
        }

        peak_load: float | None = None
        unavail_cnt = 0
        unavail_mw = 0.0
        ok = False
        diag = "no data"

        try:
            async with self._session.get(
                URL_ENTSOE_API, params=load_params, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                diag = f"A65 HTTP {resp.status}"
                if resp.status == 200:
                    peak_load = await self.hass.async_add_executor_job(
                        parse_entsoe_load_xml, await resp.read()
                    )
                    if peak_load is not None:
                        ok = True

            async with self._session.get(
                URL_ENTSOE_API, params=unavail_params, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status == 200:
                    unavail_cnt, unavail_mw = await self.hass.async_add_executor_job(
                        parse_entsoe_unavailability_xml, await resp.read()
                    )
                    ok = True
        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.debug("ENTSO-E fetch error: %s", err)
            diag = f"error: {err}"

        if ok:
            self._last_entsoe_good = (peak_load, unavail_cnt, unavail_mw)
            return True, peak_load, unavail_cnt, unavail_mw, f"ok (peak={peak_load} MW)"

        if self._last_entsoe_good is not None:
            return False, *self._last_entsoe_good, f"stale fallback ({diag})"
        return False, None, 0, 0.0, diag

    async def _async_update_data(self) -> MacroForecastTelemetry:
        now = datetime.now(UTC)
        om_res, ned_res, entsoe_res = await asyncio.gather(
            self._fetch_open_meteo(now),
            self._fetch_ned(now),
            self._fetch_entsoe(now),
        )
        om_ok, rain_72h, soil_now, hourly_pts, om_diag = om_res
        ned_ok, solar_pct, wind_pct, max_solar_24h, max_ramp, ned_diag = ned_res
        entsoe_ok, peak_load, unavail_cnt, unavail_mw, entsoe_diag = entsoe_res

        load_ratio = (peak_load / 18500.0) if peak_load else 0.65

        return MacroForecastTelemetry(
            timestamp=now,
            open_meteo_available=om_ok,
            antecedent_rain_72h_mm=rain_72h,
            current_soil_moisture=soil_now,
            hourly_weather=hourly_pts,
            ned_available=ned_ok,
            ned_solar_utilization_pct=solar_pct,
            ned_wind_utilization_pct=wind_pct,
            ned_max_solar_24h_pct=max_solar_24h,
            ned_max_ramp_pct_per_h=max_ramp,
            entsoe_available=entsoe_ok,
            entsoe_peak_load_mw=peak_load,
            entsoe_load_ratio=round(load_ratio, 3),
            entsoe_active_unavailability_count=unavail_cnt,
            entsoe_unavailable_mw=unavail_mw,
            diagnostics={
                "open_meteo_weather": om_diag,
                "ned_renewables": ned_diag,
                "entsoe_transmission": entsoe_diag,
            },
        )
