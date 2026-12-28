"""Unit tests for the 5-Layer Bayesian Risk Engine and parsers."""
import sys
import types
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))

# Minimal stubs so tests run locally without a full Home Assistant installation
def _stub_module(name, attrs=None):
    mod = types.ModuleType(name)
    mod.__path__ = []
    if attrs:
        for k, v in attrs.items():
            setattr(mod, k, v)
    sys.modules[name] = mod
    return mod

class _DummyCoord:
    def __class_getitem__(cls, item): return cls
    def __init__(self, *a, **kw): pass

_stub_module("aiohttp", {"ClientError": Exception, "ClientTimeout": lambda **kw: None})
_stub_module("homeassistant")
_stub_module("homeassistant.core", {"HomeAssistant": object, "CoreState": types.SimpleNamespace(running="RUNNING"), "Event": object, "callback": lambda fn: fn})
_stub_module("homeassistant.const", {"EVENT_HOMEASSISTANT_STARTED": "homeassistant_started"})
_stub_module("homeassistant.config_entries", {"ConfigEntry": object})
_stub_module("homeassistant.components")
_extra_js_calls = []
_stub_module("homeassistant.components.frontend", {"add_extra_js_url": lambda hass, url: _extra_js_calls.append(url)})
class _StaticPathConfig:
    def __init__(self, url_path, path, cache_headers=True):
        self.url_path = url_path
        self.path = path
        self.cache_headers = cache_headers
_stub_module("homeassistant.components.http", {"StaticPathConfig": _StaticPathConfig})
_stub_module("homeassistant.helpers")
_stub_module("homeassistant.helpers.typing", {"ConfigType": dict})
_stub_module("homeassistant.helpers.aiohttp_client", {"async_get_clientsession": lambda hass: None})
_stub_module("homeassistant.helpers.update_coordinator", {"DataUpdateCoordinator": _DummyCoord})
_stub_module("homeassistant.helpers.storage", {"Store": _DummyCoord})
_stub_module("homeassistant.util")
_stub_module("homeassistant.util.dt", {"async_get_time_zone": None, "get_default_time_zone": None})

from grid_outage_predictor.const import INTEGRATION_VERSION
from grid_outage_predictor.coordinators.local_p1 import ups_state_on_battery
from grid_outage_predictor.coordinators.macro_forecast import parse_entsoe_load_xml
from grid_outage_predictor.coordinators.realtime_grid import parse_sirenes_rss
from grid_outage_predictor.coordinators.regional_dso import (
    parse_enexis_html,
    parse_knmi_warnings_snapshot,
    point_in_geojson_geometry,
)
from grid_outage_predictor.models import (
    EnexisOutageItem,
    HourlyWeatherPoint,
    KnmiWarningItem,
    LocalP1Telemetry,
    MacroForecastTelemetry,
    P2000Incident,
    RealtimeGridTelemetry,
    RegionalDsoTelemetry,
)
from grid_outage_predictor.risk_engine import BrierTracker, GridOutageRiskEngine


class TestGridOutagePredictor(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
        self.engine = GridOutageRiskEngine(congestion_tier="congested")

    def _weather_series(self, gust=25.0, temp=8.0, cape=0.0, soil=0.25, rad=0.0):
        return [
            HourlyWeatherPoint(
                time=self.now + timedelta(hours=h),
                wind_gusts_kmh=gust,
                wind_speed_kmh=gust * 0.6,
                precipitation_mm=0.0,
                snowfall_cm=0.0,
                temperature_c=temp,
                soil_moisture=soil,
                cape_jkg=cape,
                shortwave_radiation_wm2=rad,
            )
            for h in range(72)
        ]

    def test_calm_day_low_probability(self):
        p1 = LocalP1Telemetry(timestamp=self.now, voltages={"L1": 231.0, "L2": 230.5, "L3": 231.2},
                              max_voltage_deviation_v=1.2, max_voltage_v=231.2, min_voltage_v=230.5,
                              phase_imbalance_v=0.7, voltage_std_15m=0.3, p1_healthy=True)
        rt = RealtimeGridTelemetry(timestamp=self.now, tennet_available=True, frequency_available=True, p2000_available=True)
        dso = RegionalDsoTelemetry(timestamp=self.now, enexis_available=True, knmi_available=True)
        macro = MacroForecastTelemetry(timestamp=self.now, open_meteo_available=True, ned_available=True,
                                       entsoe_available=True, hourly_weather=self._weather_series())

        res = self.engine.calculate(self.now, p1, rt, dso, macro)
        print(f"\n[Calm Day] 2h={res.probability_2h}% | 24h={res.probability_24h}% | 72h={res.probability_72h}% | tier={res.risk_tier} | conf={res.data_confidence_pct}%")
        self.assertLess(res.probability_2h, 2.0)
        self.assertEqual(res.risk_tier, "nominal")
        self.assertFalse(res.imminent_precursor)
        self.assertEqual(res.data_confidence_pct, 100.0)

    def test_summer_solar_overvoltage_interaction(self):
        summer_noon = datetime(2026, 7, 15, 13, 0, tzinfo=UTC)
        p1 = LocalP1Telemetry(timestamp=summer_noon, voltages={"L1": 251.2, "L2": 248.5, "L3": 249.0},
                              max_voltage_deviation_v=21.2, max_voltage_v=251.2, min_voltage_v=248.5,
                              phase_imbalance_v=2.7, voltage_std_15m=2.1, swells_delta_15m=2, p1_healthy=True)
        rt = RealtimeGridTelemetry(timestamp=summer_noon, tennet_available=True, tennet_afrr_mw=-520.0,
                                   frequency_available=True, grid_frequency_hz=50.09, frequency_deviation_hz=0.09)
        dso = RegionalDsoTelemetry(timestamp=summer_noon, enexis_available=True)
        macro = MacroForecastTelemetry(timestamp=summer_noon, open_meteo_available=True, ned_available=True,
                                       ned_solar_utilization_pct=84.0, ned_max_solar_24h_pct=86.0,
                                       ned_max_ramp_pct_per_h=26.0,
                                       hourly_weather=[
                                           HourlyWeatherPoint(summer_noon + timedelta(hours=h), 18.0, 10.0, 0.0, 0.0, 34.0, 0.15, 200.0, 820.0)
                                           for h in range(72)
                                       ])
        res = self.engine.calculate(summer_noon, p1, rt, dso, macro)
        print(f"\n[Summer Solar Overvoltage] 2h={res.probability_2h}% | 24h={res.probability_24h}% | tier={res.risk_tier} | interactions={res.active_interactions}")
        self.assertGreater(res.probability_2h, 25.0)
        self.assertTrue(any("Local Overvoltage Risk" in i for i in res.active_interactions))

    def test_autumn_storm_with_saturated_soil_and_knmi_orange(self):
        p1 = LocalP1Telemetry(timestamp=self.now, voltages={"L1": 223.0, "L2": 225.0, "L3": 224.0},
                              max_voltage_deviation_v=7.0, max_voltage_v=225.0, min_voltage_v=223.0,
                              phase_imbalance_v=2.0, voltage_std_15m=1.4, sags_delta_15m=1, p1_healthy=True)
        rt = RealtimeGridTelemetry(timestamp=self.now, tennet_available=True, tennet_afrr_mw=450.0,
                                   frequency_available=True, grid_frequency_hz=49.94, frequency_deviation_hz=0.06,
                                   p2000_available=True, p2000_incidents=[
                                       P2000Incident("Stormschade boom op weg", "zwolle", True, 3, ["stormschade"], 15.0)
                                   ])
        dso = RegionalDsoTelemetry(timestamp=self.now, enexis_available=True, knmi_available=True,
                                   knmi_warnings=[KnmiWarningItem("wind", "orange", 0.75,
                                                                  self.now - timedelta(hours=1),
                                                                  self.now + timedelta(hours=6))])
        macro = MacroForecastTelemetry(timestamp=self.now, open_meteo_available=True, antecedent_rain_72h_mm=52.0,
                                       current_soil_moisture=0.45,
                                       hourly_weather=self._weather_series(gust=96.0, soil=0.45))

        res = self.engine.calculate(self.now, p1, rt, dso, macro)
        print(f"\n[Autumn Storm] 2h={res.probability_2h}% | 24h={res.probability_24h}% | tier={res.risk_tier} | driver={res.dominant_driver}")
        self.assertGreater(res.probability_2h, 35.0)
        self.assertIn(res.risk_tier, ("high", "critical"))
        self.assertTrue(any("Uprooting/Debris" in i for i in res.active_interactions))

    def test_cascading_feeder_fault_critical_precursor(self):
        p1 = LocalP1Telemetry(timestamp=self.now, voltages={"L1": 208.5, "L2": 228.0, "L3": 229.0},
                              max_voltage_deviation_v=21.5, max_voltage_v=229.0, min_voltage_v=208.5,
                              phase_imbalance_v=20.5, voltage_std_15m=5.8, sags_delta_15m=3, p1_healthy=True)
        rt = RealtimeGridTelemetry(timestamp=self.now, p2000_available=True, p2000_incidents=[
            P2000Incident("Brand transformatorhuisje Zwolle", "zwolle", True, 1, ["transformator"], 6.0)
        ])
        dso = RegionalDsoTelemetry(timestamp=self.now, enexis_available=True, enexis_active_outages=[
            EnexisOutageItem("8012", 3.0, False, "Active Enexis outage")
        ])
        macro = MacroForecastTelemetry(timestamp=self.now, open_meteo_available=True,
                                       hourly_weather=self._weather_series())

        res = self.engine.calculate(self.now, p1, rt, dso, macro)
        print(f"\n[Cascading Feeder Fault] 2h={res.probability_2h}% | tier={res.risk_tier} | precursor={res.imminent_precursor} | p1_stability={res.p1_stability_index}%")
        self.assertGreater(res.probability_2h, 75.0)
        self.assertEqual(res.risk_tier, "critical")
        self.assertTrue(res.imminent_precursor)
        self.assertTrue(any("Cascading Feeder Risk" in i for i in res.active_interactions))

    def test_geojson_point_in_polygon_and_knmi_filter(self):
        poly = {
            "type": "Polygon",
            "coordinates": [[[5.8, 52.3], [6.4, 52.3], [6.4, 52.7], [5.8, 52.7], [5.8, 52.3]]]
        }
        self.assertTrue(point_in_geojson_geometry(6.09, 52.51, poly))
        self.assertFalse(point_in_geojson_geometry(4.90, 52.37, poly))

        snapshot = {
            "warnings": [
                {
                    "operational_status": "test",
                    "status": "active",
                    "phenomenon": "wind",
                    "parts": [{"status": "active", "color": "red", "area": poly}],
                },
                {
                    "operational_status": "operational",
                    "status": "active",
                    "phenomenon": "wind",
                    "parts": [{"status": "active", "color": "orange", "probability_percentage_range": "60-90", "area": poly}],
                },
            ]
        }
        parsed = parse_knmi_warnings_snapshot(snapshot, 52.51, 6.09)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].color, "orange")
        self.assertAlmostEqual(parsed[0].probability_midpoint, 0.75)

    def test_p2000_rss_and_enexis_and_entsoe_parsers(self):
        rss = """<?xml version="1.0"?><rss><channel>
            <item><title>P 1 BLB-01 Brand transformator Zwolle</title><pubDate>Sun, 13 Dec 2026 17:45:00 +0000</pubDate></item>
            <item><title>A1 Ambulance controle</title><pubDate>Sun, 13 Dec 2026 17:50:00 +0000</pubDate></item>
        </channel></rss>"""
        incs = parse_sirenes_rss(rss, "zwolle", True, self.now)
        self.assertEqual(len(incs), 1)
        self.assertEqual(incs[0].severity_tier, 1)

        html = '<div>Actuele stroomstoring postcode 8012 (500 klanten)</div><div>Geplande werkzaamheden stroom 8011</div>'
        outages, planned_local = parse_enexis_html(html, "8011")
        self.assertTrue(planned_local)
        self.assertEqual(len(outages), 2)

        entsoe_xml = b'<GL_MarketDocument xmlns="urn:iec62325.351:tc57wg16:451-6:generationloaddocument:3:0"><TimeSeries><Period><Point><position>1</position><quantity>15200</quantity></Point><Point><position>2</position><quantity>16450</quantity></Point></Period></TimeSeries></GL_MarketDocument>'
        self.assertEqual(parse_entsoe_load_xml(entsoe_xml), 16450.0)

    def test_brier_score_calibration_tracking(self):
        p1 = LocalP1Telemetry(timestamp=self.now, voltages={"L1": 230.0}, p1_healthy=True)
        self.engine.calculate(self.now, p1, None, None, None)
        # Advance 2 hours + 5 min with no outage -> low Brier score near 0
        later = self.now + timedelta(hours=2, minutes=5)
        res = self.engine.calculate(later, p1, None, None, None)
        self.assertEqual(res.brier_samples, 1)
        self.assertIsNotNone(res.brier_score)
        self.assertLess(res.brier_score, 0.01)



    def test_ups_status_whole_tokens(self):
        on = ["OB", "OB LB", "ONBATT", "On Battery", "discharging", "OB DISCHRG"]
        off = ["OL", "OL CHRG", "problem", "Online", "ONLINE", "boost", "", None]
        for s in on:
            self.assertTrue(ups_state_on_battery("sensor.ups_status", s), s)
        for s in off:
            self.assertFalse(ups_state_on_battery("sensor.ups_status", s), s)
        self.assertTrue(ups_state_on_battery("binary_sensor.ups_on_battery", "on"))
        self.assertFalse(ups_state_on_battery("binary_sensor.ups_on_battery", "off"))

    def test_prior_uses_local_time(self):
        engine = GridOutageRiskEngine(congestion_tier="normal", tz=ZoneInfo("Europe/Amsterdam"))
        # 16:30 UTC in December is 17:30 in Amsterdam -> inside the 17-20h winter evening peak
        evening = engine._dynamic_prior_log_odds(datetime(2026, 12, 14, 16, 30, tzinfo=UTC))
        # 03:30 UTC is 04:30 local -> night discount
        night = engine._dynamic_prior_log_odds(datetime(2026, 12, 14, 3, 30, tzinfo=UTC))
        utc_engine = GridOutageRiskEngine(congestion_tier="normal", tz=ZoneInfo("UTC"))
        evening_utc = utc_engine._dynamic_prior_log_odds(datetime(2026, 12, 14, 16, 30, tzinfo=UTC))
        self.assertGreater(evening, evening_utc)
        self.assertLess(night, evening)

    def test_outage_counted_once_and_brier_persists(self):
        p1 = LocalP1Telemetry(timestamp=self.now, voltages={"L1": 230.0}, p1_healthy=True,
                              ground_truth_outage_detected=True)
        # The same P1 sample reaching the engine three times counts once
        for _ in range(3):
            self.engine.calculate(self.now, p1, None, None, None)
        self.assertEqual(len(self.engine.brier_tracker._outage_timestamps), 1)
        # A new signal within 30 minutes is merged into the same outage
        p1b = LocalP1Telemetry(timestamp=self.now + timedelta(minutes=5), voltages={"L1": 230.0},
                               p1_healthy=True, ground_truth_outage_detected=True)
        self.engine.calculate(p1b.timestamp, p1b, None, None, None)
        self.assertEqual(len(self.engine.brier_tracker._outage_timestamps), 1)
        # Round-trip through to_dict/load_dict (what the HA Store saves)
        restored = BrierTracker()
        restored.load_dict(self.engine.brier_tracker.to_dict())
        self.assertEqual(restored.to_dict(), self.engine.brier_tracker.to_dict())
        restored.load_dict({"pending": "garbage"})  # never raises

    def test_manifest_version_is_used(self):
        import json
        manifest = json.loads((ROOT / "custom_components" / "grid_outage_predictor" / "manifest.json").read_text())
        self.assertEqual(INTEGRATION_VERSION, manifest["version"])
        self.assertEqual(manifest["codeowners"], ["@malosaaa"])

    def test_v101_parsers_tennet_gridradar_ned_p2000_national(self):
        from grid_outage_predictor.coordinators.macro_forecast import extract_ned_members
        from grid_outage_predictor.coordinators.realtime_grid import (
            extract_gridradar_frequency,
            extract_swissgrid_frequency,
            extract_tennet_points,
            parse_sirenes_rss,
        )

        # TenneT nested list Period format
        tennet_payload = {"Response": {"TimeSeries": [{"Period": [{"Points": [{"power_afrr_in": 120, "power_afrr_out": 20}]}]}]}}
        pts = extract_tennet_points(tennet_payload)
        self.assertEqual(len(pts), 1)
        self.assertEqual(pts[0]["power_afrr_in"], 120)

        # Gridradar response parser
        gr_payload = [{"target": "ucte", "datapoints": [[49.985, "2026-12-13T13:00:00Z"], [50.012, "2026-12-13T13:01:00Z"]]}]
        self.assertAlmostEqual(extract_gridradar_frequency(gr_payload), 50.012)

        # Swissgrid fallback parser
        sg_payload = {"data": {"frequency": "50.008"}}
        self.assertAlmostEqual(extract_swissgrid_frequency(sg_payload), 50.008)

        # NED JSON-LD member extraction
        ned_payload = {"hydra:member": [{"percentage": 0.42}]}
        self.assertEqual(len(extract_ned_members(ned_payload)), 1)

        # National Sirenes RSS filtered by municipality list
        rss = """<?xml version="1.0"?><rss><channel>
            <item><title>P 1 Brand transformator Zwolle</title><pubDate>Sun, 13 Dec 2026 17:45:00 +0000</pubDate></item>
            <item><title>P 1 Brand transformator Groningen</title><pubDate>Sun, 13 Dec 2026 17:46:00 +0000</pubDate></item>
        </channel></rss>"""
        incs = parse_sirenes_rss(
            rss, "zwolle", True, self.now,
            filter_municipalities=[("zwolle", True), ("kampen", False)],
        )
        self.assertEqual(len(incs), 1)
        self.assertEqual(incs[0].municipality, "zwolle")



    def test_v102_outage_details_and_live_telemetry(self):
        p1 = LocalP1Telemetry(timestamp=self.now, voltages={"L1": 224.0}, max_voltage_deviation_v=6.0,
                              max_voltage_v=224.0, min_voltage_v=224.0, sags_delta_15m=1, p1_healthy=True)
        rt = RealtimeGridTelemetry(timestamp=self.now, tennet_available=True, tennet_afrr_mw=180.0,
                                   tennet_mfrrda_mw=50.0, frequency_available=True, frequency_source="gridradar",
                                   grid_frequency_hz=49.991, frequency_deviation_hz=0.009, rocof_mhz_per_s=-1.2,
                                   p2000_available=True,
                                   p2000_incidents=[P2000Incident("Brand trafohuis Zwolle", "zwolle", True, 1, ["trafohuis"], 5.0)],
                                   diagnostics={"tennet_imbalance": "ok", "grid_frequency_50hz": "ok", "p2000_emergency": "ok"})
        dso = RegionalDsoTelemetry(timestamp=self.now, enexis_available=True,
                                   enexis_active_outages=[EnexisOutageItem("8011", 0.5, True, "Planned maintenance")],
                                   enexis_planned_maintenance_local=True,
                                   knmi_available=True,
                                   knmi_warnings=[KnmiWarningItem("wind", "yellow", 0.75, self.now, self.now + timedelta(hours=4), "Overijssel")],
                                   diagnostics={"enexis_dso": "ok (0 active, 1 planned)", "knmi_warnings": "ok (1 active)"})
        macro = MacroForecastTelemetry(timestamp=self.now, open_meteo_available=True, antecedent_rain_72h_mm=12.5,
                                       current_soil_moisture=0.31, hourly_weather=self._weather_series(gust=45.0),
                                       ned_available=True, ned_solar_utilization_pct=35.0, ned_wind_utilization_pct=60.0,
                                       diagnostics={"open_meteo_weather": "ok", "ned_renewables": "ok", "entsoe_transmission": "no token"})

        res = self.engine.calculate(self.now, p1, rt, dso, macro)
        self.assertEqual(len(res.outage_details["enexis_outages"]), 1)
        self.assertEqual(len(res.outage_details["knmi_warnings"]), 1)
        self.assertEqual(len(res.outage_details["p2000_incidents"]), 1)
        self.assertEqual(res.live_telemetry["p1_voltages"]["L1"], 224.0)
        self.assertAlmostEqual(res.live_telemetry["grid_frequency_hz"], 49.991)
        self.assertEqual(res.live_telemetry["tennet_afrr_mw"], 180.0)
        self.assertIn("enexis_dso", res.source_diagnostics)
        self.assertIn("knmi_warnings", res.source_diagnostics)



    def test_v103_frontend_auto_registration_storage_and_yaml(self):
        import asyncio

        from grid_outage_predictor.frontend import FRONTEND_DIR, JSModuleRegistration

        # Verify card file exists inside frontend/
        self.assertTrue((FRONTEND_DIR / "grid-outage-predictor-card.js").is_file())

        class _FakeResources:
            def __init__(self, initial):
                self.loaded = False
                self._items = list(initial)
                self.created = []
                self.updated = []
                self.deleted = []
            async def async_load(self):
                self.loaded = True
            def async_items(self):
                return self._items
            async def async_create_item(self, item):
                self.created.append(item)
                self._items.append({"id": "new_1", **item})
            async def async_update_item(self, item_id, item):
                self.updated.append((item_id, item))
            async def async_delete_item(self, item_id):
                self.deleted.append(item_id)

        class _FakeHttp:
            def __init__(self):
                self.paths = []
            async def async_register_static_paths(self, configs):
                self.paths.extend(configs)

        # Case 1: HA 2026.2+ Storage Mode (resource_mode) — fresh install
        res1 = _FakeResources([])
        hass1 = types.SimpleNamespace(
            data={"lovelace": types.SimpleNamespace(resource_mode="storage", resources=res1)},
            http=_FakeHttp(),
        )
        asyncio.run(JSModuleRegistration(hass1).async_register())
        self.assertEqual(len(hass1.http.paths), 1)
        self.assertEqual(hass1.http.paths[0].url_path, "/grid_outage_predictor")
        self.assertEqual(len(res1.created), 1)
        self.assertEqual(res1.created[0]["url"], "/grid_outage_predictor/grid-outage-predictor-card.js?v=" + INTEGRATION_VERSION)

        # Case 2: Upgrade from older ?v=1.0.2 + duplicate cleanup
        res2 = _FakeResources([
            {"id": "old_1", "url": "/grid_outage_predictor/grid-outage-predictor-card.js?v=1.0.2"},
            {"id": "dup_2", "url": "/grid_outage_predictor/grid-outage-predictor-card.js?v=1.0.1"},
        ])
        hass2 = types.SimpleNamespace(
            data={"lovelace": types.SimpleNamespace(resource_mode="storage", resources=res2)},
            http=_FakeHttp(),
        )
        asyncio.run(JSModuleRegistration(hass2).async_register())
        self.assertEqual(len(res2.updated), 1)
        self.assertEqual(res2.updated[0][0], "old_1")
        self.assertEqual(res2.updated[0][1]["url"], "/grid_outage_predictor/grid-outage-predictor-card.js?v=" + INTEGRATION_VERSION)
        self.assertEqual(res2.deleted, ["dup_2"])

        # Case 3: YAML mode fallback calls add_extra_js_url
        _extra_js_calls.clear()
        hass3 = types.SimpleNamespace(
            data={"lovelace": types.SimpleNamespace(resource_mode="yaml", resources=None)},
            http=_FakeHttp(),
        )
        asyncio.run(JSModuleRegistration(hass3).async_register())
        self.assertEqual(_extra_js_calls, ["/grid_outage_predictor/grid-outage-predictor-card.js?v=" + INTEGRATION_VERSION])


    def test_engine_uses_passed_tzinfo_and_never_loads_zoneinfo(self):
        import inspect

        from grid_outage_predictor import risk_engine

        src = inspect.getsource(risk_engine)
        self.assertNotIn("ZoneInfo(", src)
        self.assertNotIn("import zoneinfo", src)
        ams = ZoneInfo("Europe/Amsterdam")
        engine = GridOutageRiskEngine(congestion_tier="normal", tz=ams)
        self.assertIs(engine._tz, ams)
        # Without a tzinfo the engine falls back to UTC instead of reading tz data
        self.assertIs(GridOutageRiskEngine()._tz, UTC)

    def test_setup_resolves_time_zone_off_the_event_loop(self):
        setup_src = (ROOT / "custom_components" / "grid_outage_predictor" / "__init__.py").read_text()
        self.assertIn("await dt_util.async_get_time_zone(hass.config.time_zone)", setup_src)
        self.assertIn("dt_util.get_default_time_zone()", setup_src)
        self.assertNotIn("time_zone=hass.config.time_zone", setup_src)

    def test_feed_parsers_run_in_executor(self):
        import ast

        base = ROOT / "custom_components" / "grid_outage_predictor" / "coordinators"
        expected = {
            "macro_forecast.py": {"parse_entsoe_load_xml", "parse_entsoe_unavailability_xml"},
            "realtime_grid.py": {"parse_sirenes_rss"},
            "regional_dso.py": {"parse_enexis_html", "parse_knmi_warnings_snapshot"},
        }

        def called_name(node):
            f = node.func
            if isinstance(f, ast.Name):
                return f.id
            if isinstance(f, ast.Call) and isinstance(f.func, ast.Name) and f.func.id == "partial" and f.args:
                return f.args[0].id if isinstance(f.args[0], ast.Name) else None
            return None

        for fname, parsers in expected.items():
            tree = ast.parse((base / fname).read_text())
            direct, via_executor = set(), set()
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if isinstance(node.func, ast.Attribute) and node.func.attr == "async_add_executor_job" and node.args:
                    arg = node.args[0]
                    name = called_name(arg) if isinstance(arg, ast.Call) else (
                        arg.id if isinstance(arg, ast.Name) else None
                    )
                    if name in parsers:
                        via_executor.add(name)
                elif isinstance(node.func, ast.Name) and node.func.id in parsers:
                    direct.add(node.func.id)
            self.assertEqual(via_executor, parsers, fname)
            self.assertEqual(direct, set(), f"{fname}: parser called directly on the event loop")

    def test_card_escapes_p1_sag_and_swell_counters(self):
        card = (
            ROOT / "custom_components" / "grid_outage_predictor" / "frontend" / "grid-outage-predictor-card.js"
        ).read_text()
        self.assertIn('lt.p1_sags_15m !== undefined ? fmtNum(lt.p1_sags_15m, 0) : "\u2014"', card)
        self.assertIn('lt.p1_swells_15m !== undefined ? fmtNum(lt.p1_swells_15m, 0) : "\u2014"', card)
        self.assertNotIn("? lt.p1_sags_15m :", card)
        self.assertNotIn("? lt.p1_swells_15m :", card)


if __name__ == "__main__":
    unittest.main(verbosity=2)
