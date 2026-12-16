"""Constants for the Grid Outage Predictor integration."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

DOMAIN = "grid_outage_predictor"
PLATFORMS = ["sensor", "binary_sensor"]

# Read once at import time (Home Assistant imports custom integrations in an executor).
INTEGRATION_VERSION: str = json.loads(
    (Path(__file__).parent / "manifest.json").read_text(encoding="utf-8")
).get("version", "0.0.0")

NAME = "GridSeer"
USER_AGENT = f"HomeAssistant-GridSeer/{INTEGRATION_VERSION} (+https://github.com/DonTranQuiL/gridseer)"

# --- Mandatory Layer 1: Local P1 Smart Meter Entities ---
CONF_P1_VOLTAGE_L1 = "p1_voltage_l1"
CONF_P1_VOLTAGE_L2 = "p1_voltage_l2"
CONF_P1_VOLTAGE_L3 = "p1_voltage_l3"
CONF_P1_SAGS_L1 = "p1_sags_l1"
CONF_P1_SAGS_L2 = "p1_sags_l2"
CONF_P1_SAGS_L3 = "p1_sags_l3"
CONF_P1_SWELLS_L1 = "p1_swells_l1"
CONF_P1_SWELLS_L2 = "p1_swells_l2"
CONF_P1_SWELLS_L3 = "p1_swells_l3"
CONF_P1_POWER_FAIL_ANY = "p1_power_fail_any"
CONF_P1_POWER_FAIL_LONG = "p1_power_fail_long"
CONF_P1_FREQUENCY = "p1_frequency"

# --- Optional Local Telemetry ---
CONF_BLITZORTUNG_DISTANCE = "blitzortung_distance"
CONF_BLITZORTUNG_COUNTER = "blitzortung_counter"
CONF_UPS_STATUS_ENTITY = "ups_status_entity"

# --- Layer 2 & 5: Location, DSO & Emergency Precursors ---
CONF_LATITUDE = "latitude"
CONF_LONGITUDE = "longitude"
CONF_POSTCODE = "postcode"
CONF_MUNICIPALITY = "municipality"
CONF_NEIGHBOR_MUNICIPALITIES = "neighbor_municipalities"
CONF_CONGESTION_TIER = "congestion_tier"

CONGESTION_TIERS = {
    "normal": 1.0,
    "limited": 1.35,
    "congested": 1.85,
    "severe": 2.50,
}

# --- Layer 3 & 4: External API Keys & Toggles ---
CONF_TENNET_API_KEY = "tennet_api_key"
CONF_ENTSOE_TOKEN = "entsoe_token"
CONF_NED_API_KEY = "ned_api_key"
CONF_KNMI_API_KEY = "knmi_api_key"
CONF_GRIDRADAR_TOKEN = "gridradar_token"

CONF_ENABLE_ENEXIS_SCRAPE = "enable_enexis_scrape"
CONF_ENABLE_P2000 = "enable_p2000"
CONF_ENABLE_OPEN_METEO = "enable_open_meteo"
CONF_ENABLE_NETZFREQUENZ_FALLBACK = "enable_netzfrequenz_fallback"

# --- Polling Intervals ---
SCAN_INTERVAL_LOCAL_P1 = timedelta(seconds=30)
# Fusion entities write state only on a meaningful change, or at most this often as a heartbeat
FUSION_HEARTBEAT = timedelta(minutes=5)
SCAN_INTERVAL_REALTIME_GRID = timedelta(seconds=180)
SCAN_INTERVAL_REGIONAL_DSO = timedelta(seconds=420)
SCAN_INTERVAL_MACRO_FORECAST = timedelta(seconds=1800)

# --- External Endpoints ---
URL_TENNET_BALANCE_DELTA = "https://api.tennet.eu/publications/v1/balance-delta-high-res/latest"
URL_TENNET_BALANCE_DELTA_STD = "https://api.tennet.eu/publications/v1/balance-delta"
URL_GRIDRADAR_QUERY = "https://api.gridradar.net/query"
URL_NETZFREQUENZ_ACT = "https://www.netzfrequenz.info/json/act.json"
URL_SWISSGRID_CURRENT = "https://www.swissgrid.ch/bin/services/apicache?path=/content/swissgrid/en/home/operation/grid-data/current-data"
URL_SIRENES_RSS_TEMPLATE = "https://sirenes.app/rss/{municipality}"
URL_SIRENES_RSS_NATIONAL = "https://sirenes.app/rss.xml"
URL_ENEXIS_OUTAGES = "https://www.enexis.nl/storingen-en-onderhoud"
URL_KNMI_WARNINGS_FILES = (
    "https://api.dataplatform.knmi.nl/open-data/v1/datasets/"
    "KNMI-public-weather-warnings/versions/1.0/files"
)
URL_OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
URL_NED_UTILIZATIONS = "https://api.ned.nl/v1/utilizations"
URL_ENTSOE_API = "https://web-api.tp.entsoe.eu/api"

ENTSOE_AREA_NL = "10YNL----------L"

# --- Electrical & Risk Thresholds (NEN-EN 50160) ---
NOMINAL_VOLTAGE = 230.0
VOLTAGE_LOWER_LIMIT = 207.0
VOLTAGE_UPPER_LIMIT = 253.0
NOMINAL_FREQUENCY = 50.0

RISK_TIER_NOMINAL = "nominal"
RISK_TIER_ELEVATED = "elevated"
RISK_TIER_HIGH = "high"
RISK_TIER_CRITICAL = "critical"

EVENT_GROUND_TRUTH_OUTAGE = f"{DOMAIN}_ground_truth_outage"

# UPS status tokens meaning "running on battery" (NUT: OB, apcupsd: ONBATT)
UPS_ON_BATTERY_TOKENS = frozenset({"ob", "onbatt", "onbattery", "on_battery", "discharging"})
UPS_ON_BATTERY_PHRASES = ("on battery",)

STORAGE_VERSION = 1

# --- Embedded Frontend Card Auto-Registration ---
URL_BASE = f"/{DOMAIN}"
JSMODULES = [
    {
        "name": "GridSeer Card",
        "filename": "grid-outage-predictor-card.js",
        "version": INTEGRATION_VERSION,
    },
]
