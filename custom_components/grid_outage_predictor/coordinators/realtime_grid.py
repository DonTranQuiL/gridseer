"""Layer 3 (Real-Time) & Layer 5 Coordinator: TenneT, 50Hz Frequency, P2000 Sirenes."""
from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import partial
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from ..const import (
    CONF_ENABLE_NETZFREQUENZ_FALLBACK,
    CONF_ENABLE_P2000,
    CONF_GRIDRADAR_TOKEN,
    CONF_MUNICIPALITY,
    CONF_NEIGHBOR_MUNICIPALITIES,
    CONF_TENNET_API_KEY,
    NOMINAL_FREQUENCY,
    SCAN_INTERVAL_REALTIME_GRID,
    URL_GRIDRADAR_QUERY,
    URL_NETZFREQUENZ_ACT,
    URL_SIRENES_RSS_NATIONAL,
    URL_SIRENES_RSS_TEMPLATE,
    URL_SWISSGRID_CURRENT,
    URL_TENNET_BALANCE_DELTA,
    URL_TENNET_BALANCE_DELTA_STD,
    USER_AGENT,
)
from ..models import P2000Incident, RealtimeGridTelemetry

_LOGGER = logging.getLogger(__name__)

# Dutch P2000 keyword tiers for power infrastructure & severe storm precursors
P2000_KEYWORDS: dict[int, tuple[str, ...]] = {
    1: (
        "transformator",
        "trafohuis",
        "stroomstoring",
        "hoogspanning",
        "middenspanning",
        "kabelbrand",
        "onderstation",
        "elektriciteitshuis",
    ),
    2: (
        "kabelschade",
        "graafschade",
        "stroomkabel",
        "kortsluiting",
        "aggregaat",
        "elektriciteit",
        "stroomuitval",
    ),
    3: (
        "stormschade",
        "boom op",
        "omgewaaide",
        "wateroverlast",
        "blikseminslag",
        "bliksem",
    ),
}


def classify_p2000_title(title: str) -> tuple[int | None, list[str]]:
    """Classify a P2000 headline into electrical/storm severity tier 1..3."""
    low = title.lower()
    for tier in (1, 2, 3):
        hits = [kw for kw in P2000_KEYWORDS[tier] if kw in low]
        if hits:
            return tier, hits
    return None, []


def parse_sirenes_rss(
    xml_text: str,
    municipality: str,
    is_home: bool,
    now: datetime,
    max_age_minutes: float = 90.0,
    filter_municipalities: list[tuple[str, bool]] | None = None,
) -> list[P2000Incident]:
    """Parse Sirenes.app RSS XML and extract recent grid-relevant dispatches.

    When parsing the national feed (`filter_municipalities` provided), only
    items mentioning one of the target municipalities are kept.
    """
    incidents: list[P2000Incident] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return incidents

    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        desc = (item.findtext("description") or "").strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        full_text = f"{title} {desc}"
        low_text = full_text.lower()

        matched_muni = municipality
        matched_home = is_home
        if filter_municipalities is not None:
            found = False
            for m_slug, m_home in filter_municipalities:
                m_plain = m_slug.replace("-", " ")
                if re.search(rf"\b{re.escape(m_plain)}\b", low_text) or m_slug in low_text:
                    matched_muni = m_slug
                    matched_home = m_home
                    found = True
                    break
            if not found:
                continue

        tier, hits = classify_p2000_title(full_text)
        if tier is None:
            continue

        age_min = 30.0
        if pub_raw:
            try:
                pub_dt = parsedate_to_datetime(pub_raw)
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=UTC)
                age_min = max(0.0, (now - pub_dt).total_seconds() / 60.0)
            except (TypeError, ValueError):
                pass

        if age_min <= max_age_minutes:
            incidents.append(
                P2000Incident(
                    title=title,
                    municipality=matched_muni,
                    is_home_municipality=matched_home,
                    severity_tier=tier,
                    matched_keywords=hits,
                    age_minutes=round(age_min, 1),
                )
            )
    return incidents


def extract_tennet_points(payload: Any) -> list[dict[str, Any]]:
    """Recursively locate the list of TenneT balance-delta point dicts."""
    if isinstance(payload, list):
        if payload and isinstance(payload[0], dict) and any(
            k in payload[0] for k in ("power_afrr_in", "afrr_in", "sequence", "timeInterval_start", "mid_price")
        ):
            return payload
        for item in payload:
            pts = extract_tennet_points(item)
            if pts:
                return pts
        return []

    if isinstance(payload, dict):
        for key in ("Points", "points", "data"):
            val = payload.get(key)
            if isinstance(val, list) and val and isinstance(val[0], dict):
                return val
        for key in ("Response", "response", "TimeSeries", "timeSeries", "Period", "period"):
            if key in payload:
                pts = extract_tennet_points(payload[key])
                if pts:
                    return pts
    return []


def _first_float(d: dict[str, Any], keys: tuple[str, ...], default: float = 0.0) -> float:
    for k in keys:
        val = d.get(k)
        if val is not None and val != "":
            try:
                return float(val)
            except (ValueError, TypeError):
                pass
    return default


def extract_gridradar_frequency(data: Any) -> float | None:
    """Extract the latest valid 50 Hz datapoint from a Gridradar JSON response."""
    if isinstance(data, list):
        for series in data:
            if not isinstance(series, dict):
                continue
            dps = series.get("datapoints") or []
            for dp in reversed(dps):
                if isinstance(dp, (list, tuple)) and dp and dp[0] is not None:
                    try:
                        val = float(dp[0])
                        if 47.0 < val < 53.0:
                            return val
                    except (ValueError, TypeError):
                        pass
    return None


def extract_swissgrid_frequency(data: Any) -> float | None:
    """Recursively find live European 50 Hz frequency in Swissgrid current-data JSON."""
    if isinstance(data, dict):
        for k, v in data.items():
            if "freq" in str(k).lower():
                if isinstance(v, (int, float)) and 47.0 < float(v) < 53.0:
                    return float(v)
                if isinstance(v, str):
                    try:
                        fv = float(v.replace(",", "."))
                        if 47.0 < fv < 53.0:
                            return fv
                    except ValueError:
                        pass
            res = extract_swissgrid_frequency(v)
            if res is not None:
                return res
    elif isinstance(data, list):
        for item in data:
            res = extract_swissgrid_frequency(item)
            if res is not None:
                return res
    return None


class RealtimeGridCoordinator(DataUpdateCoordinator[RealtimeGridTelemetry]):
    """Polls TenneT Balance Delta, 50Hz grid frequency, and P2000 municipal RSS feeds."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Grid Outage Real-Time Grid & P2000",
            update_interval=SCAN_INTERVAL_REALTIME_GRID,
        )
        self._cfg = config
        self._session = async_get_clientsession(hass)
        self._tennet_backoff_until: datetime | None = None
        self._last_freq_sample: tuple[datetime, float] | None = None

    async def _fetch_tennet(self, now: datetime) -> tuple[bool, float, float, float | None, str]:
        api_key = (self._cfg.get(CONF_TENNET_API_KEY) or "").strip()
        if not api_key:
            return False, 0.0, 0.0, None, "no API key configured"
        if api_key.lower().startswith("bearer "):
            api_key = api_key[7:].strip()
        if self._tennet_backoff_until and now < self._tennet_backoff_until:
            return False, 0.0, 0.0, None, "rate-limit 429 backoff active"

        headers = {
            "apikey": api_key,
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        endpoints = [
            ("balance-delta-high-res", URL_TENNET_BALANCE_DELTA),
            ("balance-delta", URL_TENNET_BALANCE_DELTA_STD),
        ]
        errors: list[str] = []

        for label, url in endpoints:
            try:
                async with self._session.get(
                    url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)
                ) as resp:
                    if resp.status == 429:
                        retry_after = int(resp.headers.get("Retry-After", "300"))
                        self._tennet_backoff_until = now + timedelta(seconds=max(120, retry_after))
                        _LOGGER.warning("TenneT API 429 rate limit hit; backing off %ss", retry_after)
                        return False, 0.0, 0.0, None, f"{label}: HTTP 429 (backoff {retry_after}s)"
                    if resp.status != 200:
                        snippet = (await resp.text())[:120].strip()
                        errors.append(f"{label}=HTTP {resp.status} ({snippet})")
                        continue
                    payload = await resp.json()
            except (TimeoutError, aiohttp.ClientError, ValueError) as err:
                errors.append(f"{label}={err}")
                continue

            points = extract_tennet_points(payload)
            if not points:
                errors.append(f"{label}=HTTP 200 but 0 points parsed")
                continue

            latest = points[-1]
            afrr_in = _first_float(latest, ("power_afrr_in", "afrr_in"))
            afrr_out = _first_float(latest, ("power_afrr_out", "afrr_out"))
            mfrr_in = _first_float(latest, ("power_mfrrda_in", "incident_reserve_up", "mfrrda_in"))
            mfrr_out = _first_float(latest, ("power_mfrrda_out", "incident_reserve_down", "mfrrda_out"))
            price_raw = latest.get("max_upw_regulation_price") or latest.get("mid_price") or latest.get("max_price")
            try:
                price = float(price_raw) if price_raw is not None else None
            except (ValueError, TypeError):
                price = None

            return True, (afrr_in - afrr_out), (mfrr_in - mfrr_out), price, f"ok ({label}, {len(points)} pts)"

        diag = "; ".join(errors) or "request failed"
        _LOGGER.warning("TenneT fetch failed: %s", diag)
        return False, 0.0, 0.0, None, diag

    async def _fetch_frequency(self, now: datetime) -> tuple[bool, str | None, float, float, str]:
        """Fetch 50Hz continental grid frequency via Gridradar (Bearer header) or free fallbacks."""
        token = (self._cfg.get(CONF_GRIDRADAR_TOKEN) or "").strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()

        freq: float | None = None
        source: str | None = None
        errors: list[str] = []

        if token:
            # Official Gridradar POST JSON with 1m aggregation; token only in the header
            try:
                headers = {
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "User-Agent": USER_AGENT,
                }
                body = {
                    "metric": "frequency-ucte-median-1s",
                    "aggr": "1m",
                    "format": "json",
                    "ts": "rfc3339",
                }
                async with self._session.post(
                    URL_GRIDRADAR_QUERY,
                    json=body,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=12),
                ) as resp:
                    if resp.status == 200:
                        freq = extract_gridradar_frequency(await resp.json())
                        if freq is not None:
                            source = "gridradar"
                        else:
                            errors.append("gridradar POST=HTTP 200 empty datapoints")
                    else:
                        snippet = (await resp.text())[:100].strip()
                        errors.append(f"gridradar POST=HTTP {resp.status} ({snippet})")
            except (TimeoutError, aiohttp.ClientError, ValueError) as err:
                errors.append(f"gridradar POST={err}")


        # Free fallback 1: Swissgrid public continental 50 Hz current-data endpoint
        if freq is None and self._cfg.get(CONF_ENABLE_NETZFREQUENZ_FALLBACK, True):
            try:
                async with self._session.get(
                    URL_SWISSGRID_CURRENT,
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if resp.status == 200:
                        freq = extract_swissgrid_frequency(await resp.json())
                        if freq is not None:
                            source = "swissgrid"
                        else:
                            errors.append("swissgrid=no frequency field")
                    else:
                        errors.append(f"swissgrid=HTTP {resp.status}")
            except (TimeoutError, aiohttp.ClientError, ValueError) as err:
                errors.append(f"swissgrid={err}")

        # Free fallback 2: Legacy netzfrequenz.info endpoint
        if freq is None and self._cfg.get(CONF_ENABLE_NETZFREQUENZ_FALLBACK, True):
            try:
                async with self._session.get(
                    URL_NETZFREQUENZ_ACT,
                    headers={"User-Agent": USER_AGENT},
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if resp.status == 200:
                        val = float(await resp.json())
                        if 49.2 < val < 50.8:
                            freq = val
                            source = "netzfrequenz.info"
                    else:
                        errors.append(f"netzfrequenz=HTTP {resp.status}")
            except (TimeoutError, aiohttp.ClientError, ValueError) as err:
                errors.append(f"netzfrequenz={err}")

        if freq is None:
            diag = "; ".join(errors) or "no token and fallbacks failed"
            _LOGGER.warning("50Hz grid frequency fetch failed: %s", diag)
            return False, None, NOMINAL_FREQUENCY, 0.0, diag

        rocof = 0.0
        if self._last_freq_sample is not None:
            dt_s = (now - self._last_freq_sample[0]).total_seconds()
            if 10.0 <= dt_s <= 600.0:
                rocof = ((freq - self._last_freq_sample[1]) * 1000.0) / dt_s
        self._last_freq_sample = (now, freq)
        return True, source, round(freq, 4), round(rocof, 3), f"ok ({source}: {freq:.4f} Hz)"

    async def _fetch_p2000(self, now: datetime) -> tuple[bool, list[P2000Incident], str]:
        if not self._cfg.get(CONF_ENABLE_P2000, True):
            return False, [], "disabled"

        home_muni = (self._cfg.get(CONF_MUNICIPALITY) or "").strip().lower().replace(" ", "-")
        neighbors_raw = self._cfg.get(CONF_NEIGHBOR_MUNICIPALITIES) or ""
        neighbors = [
            m.strip().lower().replace(" ", "-")
            for m in neighbors_raw.split(",")
            if m.strip()
        ][:4]

        targets: list[tuple[str, bool]] = []
        if home_muni:
            targets.append((home_muni, True))
        for n in neighbors:
            if n != home_muni:
                targets.append((n, False))

        if not targets:
            return False, [], "no municipality configured"

        incidents: list[P2000Incident] = []
        any_ok = False
        errors: list[str] = []
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
        }

        # Try municipal RSS feeds (.xml suffix first, then slug path)
        for muni, is_home in targets:
            muni_ok = False
            for candidate_url in (
                f"{URL_SIRENES_RSS_TEMPLATE.format(municipality=muni)}.xml",
                URL_SIRENES_RSS_TEMPLATE.format(municipality=muni),
            ):
                try:
                    async with self._session.get(
                        candidate_url, headers=headers, timeout=aiohttp.ClientTimeout(total=12)
                    ) as resp:
                        if resp.status == 200:
                            xml_text = await resp.text()
                            if "<rss" in xml_text.lower() or "<feed" in xml_text.lower():
                                any_ok = True
                                muni_ok = True
                                incidents.extend(
                                    await self.hass.async_add_executor_job(
                                        parse_sirenes_rss, xml_text, muni, is_home, now
                                    )
                                )
                                break
                            errors.append(f"{muni}=non-XML 200")
                        else:
                            errors.append(f"{candidate_url.split('/')[-1]}=HTTP {resp.status}")
                except (TimeoutError, aiohttp.ClientError) as err:
                    errors.append(f"{muni}={err}")
            if not muni_ok:
                continue

        # Automatic fallback to Sirenes national RSS feed filtered by user's municipalities
        if not any_ok:
            try:
                async with self._session.get(
                    URL_SIRENES_RSS_NATIONAL, headers=headers, timeout=aiohttp.ClientTimeout(total=12)
                ) as resp:
                    if resp.status == 200:
                        xml_text = await resp.text()
                        if "<rss" in xml_text.lower() or "<feed" in xml_text.lower():
                            any_ok = True
                            incidents.extend(
                                await self.hass.async_add_executor_job(
                                    partial(
                                        parse_sirenes_rss,
                                        xml_text,
                                        home_muni,
                                        True,
                                        now,
                                        filter_municipalities=targets,
                                    )
                                )
                            )
                            return True, incidents, f"ok (national rss.xml fallback, {len(incidents)} matches)"
                    else:
                        errors.append(f"rss.xml=HTTP {resp.status}")
            except (TimeoutError, aiohttp.ClientError) as err:
                errors.append(f"rss.xml={err}")

        if any_ok:
            return True, incidents, f"ok (municipal feeds, {len(incidents)} relevant incidents)"

        diag = "; ".join(errors[:4]) or "all Sirenes RSS endpoints failed"
        _LOGGER.warning("Sirenes P2000 RSS failed: %s", diag)
        return False, [], diag

    async def _async_update_data(self) -> RealtimeGridTelemetry:
        now = datetime.now(UTC)
        tennet_res, freq_res, p2000_res = await asyncio.gather(
            self._fetch_tennet(now),
            self._fetch_frequency(now),
            self._fetch_p2000(now),
        )

        tennet_ok, afrr_mw, mfrr_mw, price, tennet_diag = tennet_res
        freq_ok, freq_src, freq_hz, rocof, freq_diag = freq_res
        p2000_ok, incidents, p2000_diag = p2000_res

        return RealtimeGridTelemetry(
            timestamp=now,
            tennet_available=tennet_ok,
            tennet_afrr_mw=round(afrr_mw, 1),
            tennet_mfrrda_mw=round(mfrr_mw, 1),
            tennet_imbalance_price=price,
            frequency_available=freq_ok,
            frequency_source=freq_src,
            grid_frequency_hz=freq_hz,
            frequency_deviation_hz=round(abs(freq_hz - NOMINAL_FREQUENCY), 4),
            rocof_mhz_per_s=rocof,
            p2000_available=p2000_ok,
            p2000_incidents=incidents,
            diagnostics={
                "tennet_imbalance": tennet_diag,
                "grid_frequency_50hz": freq_diag,
                "p2000_emergency": p2000_diag,
            },
        )
