/**
 * GridSeer — Advanced Animated Control-Room Card for Home Assistant
 * Compatible with grid_outage_predictor v1.0.1+ (full Enexis/KNMI/P2000/telemetry feed unlocked on v1.0.2+)
 * Zero external dependencies — pure Web Component + Shadow DOM + Canvas 2D + SVG.
 */

const CARD_VERSION = "1.1.2";

const TIER_META = {
  nominal:  { label: "NOMINAL",  color: "#10b981", glow: "rgba(16, 185, 129, 0.35)",  bg: "rgba(16, 185, 129, 0.12)" },
  elevated: { label: "ELEVATED", color: "#f59e0b", glow: "rgba(245, 158, 11, 0.40)",  bg: "rgba(245, 158, 11, 0.14)" },
  high:     { label: "HIGH",     color: "#f97316", glow: "rgba(249, 115, 22, 0.45)",  bg: "rgba(249, 115, 22, 0.16)" },
  critical: { label: "CRITICAL", color: "#ef4444", glow: "rgba(239, 68, 68, 0.55)",   bg: "rgba(239, 68, 68, 0.18)" },
};

const SOURCE_META = [
  { key: "p1_smart_meter",      label: "Local P1 Meter",   layer: "L1", weight: 28 },
  { key: "open_meteo_weather",  label: "Open-Meteo 72h",   layer: "L4", weight: 16 },
  { key: "enexis_dso",          label: "Enexis DSO",       layer: "L2", weight: 14 },
  { key: "tennet_imbalance",    label: "TenneT Reserves",  layer: "L3", weight: 10 },
  { key: "knmi_warnings",       label: "KNMI Polygons",    layer: "L4", weight: 10 },
  { key: "p2000_emergency",     label: "Sirenes P2000",    layer: "L5", weight: 8  },
  { key: "grid_frequency_50hz", label: "50Hz Frequency",   layer: "L3", weight: 6  },
  { key: "ned_renewables",      label: "NED Renewables",   layer: "L3", weight: 4  },
  { key: "entsoe_transmission", label: "ENTSO-E Europe",   layer: "L3", weight: 4  },
];

function escHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function fmtNum(v, digits = 1, fallback = "—") {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return fallback;
  return Number(v).toFixed(digits);
}

function fmtHourLabel(isoStr, includeDay = false) {
  if (!isoStr) return "—";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  if (!includeDay) return `${hh}:${mm}`;
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  return `${days[d.getDay()]} ${hh}:${mm}`;
}

function buildDemoSnapshot(mode) {
  const now = new Date();
  const makeHourly = (peakIdx, peakProb, peakGust, peakCape, baseTemp) => {
    const arr = [];
    for (let i = 0; i < 72; i++) {
      const t = new Date(now.getTime() + i * 3600000);
      const dist = Math.abs(i - peakIdx);
      const wave = Math.exp(-(dist * dist) / (mode === "storm" ? 36 : 10));
      const secondary = i > 36 ? Math.exp(-Math.pow(i - 54, 2) / 28) * 0.45 : 0;
      const p = clamp(0.4 + peakProb * Math.max(wave, secondary), 0.1, 98);
      arr.push({
        time: t.toISOString(),
        probability_pct: Number(p.toFixed(2)),
        wind_gusts_kmh: Number((22 + peakGust * wave + (i % 3) * 1.4).toFixed(1)),
        cape_jkg: Math.round(peakCape * wave),
        temperature_c: Number((baseTemp + Math.sin(i / 4) * 2.5).toFixed(1)),
      });
    }
    return arr;
  };

  if (mode === "storm") {
    const h72 = makeHourly(3, 74.0, 78, 1150, 9.5);
    return {
      prob2h: 68.4,
      prob24h: 79.2,
      prob72h: 82.6,
      riskTier: "critical",
      dominantDriver: "Weather & KNMI Hazard + Compound Interactions",
      p1Stability: 64.2,
      confidence: 100.0,
      brierScore: "0.00412",
      brierSamples: 96,
      precursor: true,
      maintenance: false,
      contributions: {
        "Weather & KNMI Hazard": 4.92,
        "Compound Interactions": 2.48,
        "Local P1 Instability": 1.54,
        "P2000 Emergency Precursor": 1.18,
        "National/EU Grid Stress": 0.94,
        "Nearby DSO Outage": 0.65,
      },
      interactions: [
        "Uprooting/Debris Risk (High Gusts × Saturated Soil)",
        "Surge/Recloser Risk (Active Lightning × P1 Transient)",
      ],
      activeSources: SOURCE_META.map((s) => s.key),
      staleSources: [],
      diagnostics: {
        p1_smart_meter: "demo (L1: 218.4 V, 2 sags / 15m)",
        open_meteo_weather: "demo (83h, gusts 98.4 km/h, 54mm rain/72h)",
        enexis_dso: "demo (1 active outage nearby)",
        tennet_imbalance: "demo (aFRR +610 MW, mFRRda +140 MW)",
        knmi_warnings: "demo (2 active warnings at location)",
        p2000_emergency: "demo (2 storm/grid dispatches)",
        grid_frequency_50hz: "demo (gridradar: 49.9140 Hz)",
        ned_renewables: "demo (solar=4.0%, wind=91.5%)",
        entsoe_transmission: "demo (peak=16920 MW)",
      },
      hourly24: h72.slice(0, 24),
      hourly72: h72,
      outageDetails: {
        enexis_outages: [
          { postcode: "8012", distance_km: 3.0, is_planned: false, summary: "Active Enexis MV feeder outage (storm debris)", affected_customers: 420 },
        ],
        enexis_nearest_active_km: 3.0,
        knmi_warnings: [
          { phenomenon: "Windstoten", color: "orange", probability_pct: 85, onset: now.toISOString(), expires: new Date(now.getTime() + 6 * 3600000).toISOString(), area: "Overijssel" },
          { phenomenon: "Onweersbuien", color: "yellow", probability_pct: 60, onset: now.toISOString(), expires: new Date(now.getTime() + 4 * 3600000).toISOString(), area: "Overijssel" },
        ],
        p2000_incidents: [
          { title: "P 1 BLB-02 Stormschade boom op middenspanningskast Zwolle", municipality: "zwolle", is_home: true, severity_tier: 1, keywords: ["middenspanning", "stormschade"], age_minutes: 9 },
          { title: "P 2 BLB-01 Wateroverlast en omgewaaide boom Kampen", municipality: "kampen", is_home: false, severity_tier: 3, keywords: ["wateroverlast", "omgewaaide"], age_minutes: 18 },
        ],
      },
      liveTelemetry: {
        p1_voltages: { L1: 218.4 },
        p1_max_deviation_v: 11.6,
        p1_imbalance_v: 0.0,
        p1_voltage_std_15m: 2.9,
        p1_sags_15m: 2,
        p1_swells_15m: 0,
        p1_fails_15m: 0,
        p1_long_fails_15m: 0,
        grid_frequency_hz: 49.914,
        grid_frequency_dev_hz: 0.086,
        grid_frequency_source: "gridradar",
        rocof_mhz_per_s: -11.4,
        tennet_afrr_mw: 610.0,
        tennet_mfrrda_mw: 140.0,
        tennet_imbalance_price: 285.4,
        ned_solar_pct: 4.0,
        ned_wind_pct: 91.5,
        ned_max_ramp_pct_h: 28.4,
        entsoe_peak_load_mw: 16920,
        entsoe_unavailable_mw: 1840,
        antecedent_rain_72h_mm: 54.2,
        soil_moisture: 0.46,
        current_gust_kmh: 98.4,
        current_cape_jkg: 1150,
        current_temp_c: 9.5,
      },
    };
  }

  // "fault" mode — Cascading Local Feeder Fault
  const h72 = makeHourly(1, 88.5, 16, 40, 14.0);
  return {
    prob2h: 87.9,
    prob24h: 88.4,
    prob72h: 89.1,
    riskTier: "critical",
    dominantDriver: "Local P1 Instability + Nearby DSO Outage",
    p1Stability: 14.6,
    confidence: 100.0,
    brierScore: "0.00388",
    brierSamples: 96,
    precursor: true,
    maintenance: true,
    contributions: {
      "Local P1 Instability": 3.85,
      "Nearby DSO Outage": 3.41,
      "Compound Interactions": 3.12,
      "P2000 Emergency Precursor": 2.45,
      "National/EU Grid Stress": 0.42,
      "Weather & KNMI Hazard": 0.12,
    },
    interactions: [
      "Cascading Feeder Risk (P1 Instability × Nearby Fault)",
      "Scheduled Enexis Maintenance in Postcode",
    ],
    activeSources: SOURCE_META.map((s) => s.key),
    staleSources: [],
    diagnostics: {
      p1_smart_meter: "demo (L1: 208.2 V, 4 sags + 1 short fail / 15m)",
      open_meteo_weather: "demo (83h, calm)",
      enexis_dso: "demo (2 active, 1 planned near 8011)",
      tennet_imbalance: "demo (aFRR +215 MW)",
      knmi_warnings: "demo (0 active warnings)",
      p2000_emergency: "demo (1 Tier-1 electrical fire dispatch)",
      grid_frequency_50hz: "demo (gridradar: 49.9820 Hz)",
      ned_renewables: "demo (solar=42.1%, wind=24.0%)",
      entsoe_transmission: "demo (peak=14800 MW)",
    },
    hourly24: h72.slice(0, 24),
    hourly72: h72,
    outageDetails: {
      enexis_outages: [
        { postcode: "8011", distance_km: 0.5, is_planned: true, summary: "Planned Enexis substation maintenance", affected_customers: 185 },
        { postcode: "8013", distance_km: 3.0, is_planned: false, summary: "Active Enexis outage (LV/MV cable fault)", affected_customers: 890 },
      ],
      enexis_nearest_active_km: 3.0,
      knmi_warnings: [],
      p2000_incidents: [
        { title: "P 1 BLB-01 Brand transformatorhuisje / stroomstoring Zwolle", municipality: "zwolle", is_home: true, severity_tier: 1, keywords: ["transformator", "stroomstoring"], age_minutes: 4 },
      ],
    },
    liveTelemetry: {
      p1_voltages: { L1: 208.2 },
      p1_max_deviation_v: 21.8,
      p1_imbalance_v: 0.0,
      p1_voltage_std_15m: 6.1,
      p1_sags_15m: 4,
      p1_swells_15m: 0,
      p1_fails_15m: 1,
      p1_long_fails_15m: 0,
      grid_frequency_hz: 49.982,
      grid_frequency_dev_hz: 0.018,
      grid_frequency_source: "gridradar",
      rocof_mhz_per_s: -2.1,
      tennet_afrr_mw: 215.0,
      tennet_mfrrda_mw: 0.0,
      tennet_imbalance_price: 112.0,
      ned_solar_pct: 42.1,
      ned_wind_pct: 24.0,
      ned_max_ramp_pct_h: 9.2,
      entsoe_peak_load_mw: 14800,
      entsoe_unavailable_mw: 650,
      antecedent_rain_72h_mm: 8.4,
      soil_moisture: 0.24,
      current_gust_kmh: 24.0,
      current_cape_jkg: 40,
      current_temp_c: 14.0,
    },
  };
}

class GridOutagePredictorCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._activeTab = "outages";   // outages | forecast | telemetry | sources
    this._horizon = "24h";         // 24h | 72h
    this._demoMode = "live";       // live | storm | fault
    this._selectedHourIdx = null;
    this._expandedSource = null;
    this._lastFingerprint = null;
    this._domBuilt = false;
    this._rafId = null;
    this._wavePhase = 0;
    this._waveState = { stability: 96, freqDev: 0.01, color: "#10b981", tier: "nominal" };
    this._boundVisibility = () => this._handleVisibility();
  }

  static getStubConfig(hass) {
    let detectedPostcode = "";
    if (hass && hass.states) {
      for (const eid of Object.keys(hass.states)) {
        const m = eid.match(/^sensor\.grid_outage_predictor_(\d{4})_outage_probability_2h$/);
        if (m) {
          detectedPostcode = m[1];
          break;
        }
      }
    }
    return {
      title: "GridSeer",
      postcode: detectedPostcode,
      show_demo_controls: false,
    };
  }

  setConfig(config) {
    this._config = {
      title: "GridSeer",
      postcode: "",
      entity_prefix: "",
      p1_voltage_entity: "",
      show_demo_controls: false,
      ...config,
    };
    this._lastFingerprint = null;
    if (this._hass) {
      this._updateIfNeeded(true);
    }
  }

  set hass(hass) {
    this._hass = hass;
    this._updateIfNeeded(false);
  }

  getCardSize() {
    return 9;
  }

  getGridOptions() {
    return {
      columns: 12,
      rows: 9,
      min_columns: 6,
      min_rows: 6,
    };
  }

  connectedCallback() {
    document.addEventListener("visibilitychange", this._boundVisibility);
    this._startOscilloscope();
  }

  disconnectedCallback() {
    document.removeEventListener("visibilitychange", this._boundVisibility);
    this._stopOscilloscope();
  }

  _handleVisibility() {
    if (document.hidden) {
      this._stopOscilloscope();
    } else {
      this._startOscilloscope();
    }
  }

  _resolveEntities() {
    const states = (this._hass && this._hass.states) || {};
    const cfg = this._config || {};

    let prefix = (cfg.entity_prefix || "").trim();
    if (!prefix && cfg.postcode) {
      prefix = `grid_outage_predictor_${String(cfg.postcode).replace(/\D/g, "")}`;
    }

    // Preferred: look the entity up in the registry by platform + translation key,
    // so renamed entities and translated (e.g. Dutch) entity ids keep working.
    const registry = (this._hass && this._hass.entities) || {};
    const byKey = {};
    for (const [eid, ent] of Object.entries(registry)) {
      if (ent && ent.platform === "grid_outage_predictor" && ent.translation_key && states[eid]) {
        const k = eid.split(".")[0] + ":" + ent.translation_key;
        if (!byKey[k]) byKey[k] = eid;
      }
    }
    const KEY_FOR_SUFFIX = {
      outage_probability_2h: "probability_2h",
      outage_probability_24h: "probability_24h",
      outage_probability_72h: "probability_72h",
      outage_risk_tier: "risk_tier",
      dominant_risk_driver: "dominant_driver",
      model_data_confidence: "data_confidence",
      local_p1_grid_stability_index: "p1_stability_index",
      forecast_calibration_brier_score: "model_brier_score",
      imminent_outage_precursor: "imminent_precursor",
      enexis_scheduled_maintenance: "scheduled_maintenance",
    };

    const findEntity = (domain, suffix) => {
      const tk = KEY_FOR_SUFFIX[suffix];
      if (tk && byKey[domain + ":" + tk]) return byKey[domain + ":" + tk];
      if (prefix) {
        const exact = `${domain}.${prefix}_${suffix}`;
        if (states[exact]) return exact;
      }
      const exactNoPc = `${domain}.grid_outage_predictor_${suffix}`;
      if (states[exactNoPc]) return exactNoPc;
      for (const eid of Object.keys(states)) {
        if (eid.startsWith(`${domain}.`) && (eid.includes("grid_outage_predictor") || eid.includes("gridseer")) && eid.endsWith(`_${suffix}`)) {
          return eid;
        }
      }
      return null;
    };

    return {
      prob2h:       cfg.probability_2h_entity || findEntity("sensor", "outage_probability_2h") || findEntity("sensor", "outage_probability_2h_nowcast"),
      prob24h:      cfg.probability_24h_entity || findEntity("sensor", "outage_probability_24h") || findEntity("sensor", "outage_probability_24h_forecast"),
      prob72h:      cfg.probability_72h_entity || findEntity("sensor", "outage_probability_72h") || findEntity("sensor", "outage_probability_72h_outlook"),
      riskTier:     cfg.risk_tier_entity || findEntity("sensor", "outage_risk_tier"),
      driver:       cfg.dominant_driver_entity || findEntity("sensor", "dominant_risk_driver"),
      confidence:   cfg.confidence_entity || findEntity("sensor", "model_data_confidence"),
      p1Stability:  cfg.p1_stability_entity || findEntity("sensor", "local_p1_grid_stability_index"),
      brier:        cfg.brier_entity || findEntity("sensor", "forecast_calibration_brier_score"),
      precursor:    cfg.precursor_entity || findEntity("binary_sensor", "imminent_outage_precursor"),
      maintenance:  cfg.maintenance_entity || findEntity("binary_sensor", "enexis_scheduled_maintenance"),
      p1Voltage:    cfg.p1_voltage_entity || null,
    };
  }

  _extractLiveSnapshot(eids) {
    const states = (this._hass && this._hass.states) || {};
    const st = (id) => (id && states[id]) || null;

    const s2h = st(eids.prob2h);
    const s24h = st(eids.prob24h);
    const s72h = st(eids.prob72h);
    const sTier = st(eids.riskTier);
    const sDriver = st(eids.driver);
    const sConf = st(eids.confidence);
    const sP1 = st(eids.p1Stability);
    const sBrier = st(eids.brier);
    const bPrec = st(eids.precursor);
    const bMaint = st(eids.maintenance);

    const a2h = (s2h && s2h.attributes) || {};
    const a24h = (s24h && s24h.attributes) || {};
    const a72h = (s72h && s72h.attributes) || {};
    const aConf = (sConf && sConf.attributes) || {};
    const aBrier = (sBrier && sBrier.attributes) || {};

    const prob2h = s2h && !Number.isNaN(parseFloat(s2h.state)) ? parseFloat(s2h.state) : 0;
    const prob24h = s24h && !Number.isNaN(parseFloat(s24h.state)) ? parseFloat(s24h.state) : prob2h;
    const prob72h = s72h && !Number.isNaN(parseFloat(s72h.state)) ? parseFloat(s72h.state) : prob24h;
    const riskTier = ((sTier && sTier.state) || a2h.risk_tier || "nominal").toLowerCase();
    const dominantDriver = (sDriver && sDriver.state) || a2h.dominant_driver || "Nominal Grid Conditions";
    const p1Stability = sP1 && !Number.isNaN(parseFloat(sP1.state)) ? parseFloat(sP1.state) : 100;
    const confidence = sConf && !Number.isNaN(parseFloat(sConf.state)) ? parseFloat(sConf.state) : (a2h.data_confidence_pct || 0);
    const brierRaw = sBrier && sBrier.state && !["unknown", "unavailable"].includes(sBrier.state.toLowerCase()) ? sBrier.state : "Calibrating";
    const diagnostics = aConf.source_diagnostics || a2h.source_diagnostics || {};

    // Support both v1.0.2 native live_telemetry/outage_details AND v1.0.1 fallback parsing
    const hasV102Details = Boolean(a2h.outage_details || a2h.live_telemetry);
    const liveTelemetry = { ...(a2h.live_telemetry || {}) };

    // Fallback parsing from v1.0.1 source_diagnostics if live_telemetry isn't populated yet
    if (!liveTelemetry.p1_voltages && diagnostics.p1_smart_meter) {
      const m = String(diagnostics.p1_smart_meter).match(/L1['"]?\s*:\s*([0-9.]+)/);
      if (m) {
        liveTelemetry.p1_voltages = { L1: parseFloat(m[1]) };
        liveTelemetry.p1_max_deviation_v = Number(Math.abs(parseFloat(m[1]) - 230).toFixed(2));
      }
    }
    if (liveTelemetry.grid_frequency_hz === undefined && diagnostics.grid_frequency_50hz) {
      const m = String(diagnostics.grid_frequency_50hz).match(/([0-9]{2}\.[0-9]+)\s*Hz/i);
      if (m) {
        const hz = parseFloat(m[1]);
        liveTelemetry.grid_frequency_hz = hz;
        liveTelemetry.grid_frequency_dev_hz = Number(Math.abs(hz - 50.0).toFixed(4));
        liveTelemetry.grid_frequency_source = String(diagnostics.grid_frequency_50hz).includes("gridradar") ? "gridradar" : "fallback";
      }
    }
    if (liveTelemetry.ned_solar_pct === undefined && diagnostics.ned_renewables) {
      const ms = String(diagnostics.ned_renewables).match(/solar=([0-9.]+)%/i);
      const mw = String(diagnostics.ned_renewables).match(/wind=([0-9.]+)%/i);
      if (ms) liveTelemetry.ned_solar_pct = parseFloat(ms[1]);
      if (mw) liveTelemetry.ned_wind_pct = parseFloat(mw[1]);
    }
    if (liveTelemetry.current_gust_kmh === undefined && Array.isArray(a24h.hourly_forecast) && a24h.hourly_forecast.length > 0) {
      liveTelemetry.current_gust_kmh = a24h.hourly_forecast[0].wind_gusts_kmh;
      liveTelemetry.current_cape_jkg = a24h.hourly_forecast[0].cape_jkg;
      liveTelemetry.current_temp_c = a24h.hourly_forecast[0].temperature_c;
    }

    return {
      found: Boolean(s2h || sConf || sTier),
      hasV102Details,
      prob2h,
      prob24h,
      prob72h,
      riskTier: TIER_META[riskTier] ? riskTier : "nominal",
      dominantDriver,
      p1Stability,
      confidence,
      brierScore: brierRaw,
      brierSamples: aBrier.evaluated_2h_windows || 0,
      precursor: Boolean(bPrec && bPrec.state === "on"),
      maintenance: Boolean(bMaint && bMaint.state === "on"),
      contributions: a2h.layer_contributions_log_odds || {},
      interactions: a2h.active_interactions || [],
      activeSources: aConf.active_sources || a2h.active_sources || [],
      staleSources: aConf.stale_sources || a2h.stale_sources || [],
      diagnostics,
      hourly24: a24h.hourly_forecast || [],
      hourly72: a72h.hourly_forecast || a24h.hourly_forecast || [],
      outageDetails: a2h.outage_details || {
        enexis_outages: [],
        enexis_nearest_active_km: null,
        knmi_warnings: [],
        p2000_incidents: [],
      },
      liveTelemetry,
    };
  }

  _computeFingerprint(eids) {
    const states = (this._hass && this._hass.states) || {};
    const parts = [this._activeTab, this._horizon, this._demoMode, String(this._selectedHourIdx), String(this._expandedSource)];
    for (const id of Object.values(eids)) {
      if (!id || !states[id]) {
        parts.push("x");
      } else {
        parts.push(`${states[id].state}@${states[id].last_updated}`);
      }
    }
    return parts.join("|");
  }

  _updateIfNeeded(force) {
    if (!this._hass) return;
    const eids = this._resolveEntities();
    const fp = this._computeFingerprint(eids);
    if (!force && fp === this._lastFingerprint) return;
    this._lastFingerprint = fp;
    this._eids = eids;

    const snap = this._demoMode === "live"
      ? this._extractLiveSnapshot(eids)
      : { found: true, hasV102Details: true, ...buildDemoSnapshot(this._demoMode) };

    this._snapshot = snap;
    const tm = TIER_META[snap.riskTier] || TIER_META.nominal;
    this._waveState = {
      stability: snap.p1Stability,
      freqDev: snap.liveTelemetry && snap.liveTelemetry.grid_frequency_dev_hz ? snap.liveTelemetry.grid_frequency_dev_hz : 0.01,
      color: tm.color,
      tier: snap.riskTier,
    };

    this._render(snap, eids);
  }

  _fireMoreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", {
      bubbles: true,
      composed: true,
      detail: { entityId },
    }));
  }

  _ensureShell() {
    if (this._domBuilt) return;
    this._domBuilt = true;

    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          --gop-accent: #10b981;
          --gop-glow: rgba(16, 185, 129, 0.35);
          --gop-tint: rgba(16, 185, 129, 0.12);
          --gop-bg: linear-gradient(155deg, rgba(13, 18, 30, 0.96) 0%, rgba(18, 26, 42, 0.96) 55%, rgba(12, 17, 28, 0.98) 100%);
          --gop-panel: rgba(255, 255, 255, 0.04);
          --gop-panel-hover: rgba(255, 255, 255, 0.08);
          --gop-border: rgba(255, 255, 255, 0.09);
          --gop-text: #f1f5f9;
          --gop-muted: #94a3b8;
          font-family: var(--paper-font-body1_-_font-family, system-ui, -apple-system, sans-serif);
        }

        ha-card {
          position: relative;
          overflow: hidden;
          background: var(--gop-bg);
          border: 1px solid var(--gop-border);
          border-radius: var(--ha-card-border-radius, 16px);
          color: var(--gop-text);
          box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.06);
          transition: border-color 0.4s ease, box-shadow 0.4s ease;
        }

        ha-card.tier-elevated {
          border-color: rgba(245, 158, 11, 0.35);
        }
        ha-card.tier-high {
          border-color: rgba(249, 115, 22, 0.45);
          box-shadow: 0 10px 32px rgba(249, 115, 22, 0.16), inset 0 1px 0 rgba(255, 255, 255, 0.08);
        }
        ha-card.tier-critical {
          border-color: rgba(239, 68, 68, 0.65);
          animation: criticalCardPulse 2.4s ease-in-out infinite;
        }

        @keyframes criticalCardPulse {
          0%, 100% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.32), 0 12px 32px rgba(0, 0, 0, 0.45); }
          50% { box-shadow: 0 0 24px 3px rgba(239, 68, 68, 0.45), 0 12px 32px rgba(0, 0, 0, 0.45); }
        }

        /* Subtle grid matrix backdrop */
        .bg-grid {
          position: absolute;
          inset: 0;
          background-image:
            linear-gradient(rgba(255, 255, 255, 0.025) 1px, transparent 1px),
            linear-gradient(90deg, rgba(255, 255, 255, 0.025) 1px, transparent 1px);
          background-size: 28px 28px;
          mask-image: radial-gradient(circle at 20% 15%, black 10%, transparent 75%);
          pointer-events: none;
        }

        .wrap {
          position: relative;
          z-index: 1;
          padding: 16px;
          display: flex;
          flex-direction: column;
          gap: 14px;
        }

        /* Header */
        .header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          flex-wrap: wrap;
        }
        .title-group {
          display: flex;
          align-items: center;
          gap: 10px;
          min-width: 0;
        }
        .live-beacon {
          width: 10px;
          height: 10px;
          border-radius: 50%;
          background: var(--gop-accent);
          box-shadow: 0 0 10px var(--gop-accent);
          position: relative;
          flex-shrink: 0;
        }
        .live-beacon::after {
          content: "";
          position: absolute;
          inset: -4px;
          border-radius: 50%;
          border: 1.5px solid var(--gop-accent);
          animation: beaconPing 2.2s cubic-bezier(0, 0, 0.2, 1) infinite;
        }
        @keyframes beaconPing {
          0% { transform: scale(0.75); opacity: 0.9; }
          100% { transform: scale(2.1); opacity: 0; }
        }

        .title {
          font-size: 16px;
          font-weight: 700;
          letter-spacing: 0.02em;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .subtitle {
          font-size: 11px;
          color: var(--gop-muted);
          letter-spacing: 0.04em;
          text-transform: uppercase;
        }

        .demo-bar {
          display: inline-flex;
          background: rgba(0, 0, 0, 0.35);
          border: 1px solid var(--gop-border);
          border-radius: 999px;
          padding: 2px;
          gap: 2px;
        }
        .demo-btn {
          border: none;
          background: transparent;
          color: var(--gop-muted);
          font-size: 10px;
          font-weight: 700;
          letter-spacing: 0.06em;
          padding: 4px 9px;
          border-radius: 999px;
          cursor: pointer;
          transition: all 0.2s ease;
        }
        .demo-btn:hover { color: var(--gop-text); }
        .demo-btn.active {
          background: var(--gop-accent);
          color: #061018;
          box-shadow: 0 0 12px var(--gop-glow);
        }
        .demo-btn:focus-visible, button:focus-visible {
          outline: 2px solid var(--gop-accent);
          outline-offset: 2px;
        }

        /* Hero Section */
        .hero {
          display: grid;
          grid-template-columns: 168px 1fr;
          gap: 14px;
          align-items: stretch;
        }
        @media (max-width: 520px) {
          .hero { grid-template-columns: 1fr; }
        }

        .gauge-panel {
          position: relative;
          background: var(--gop-panel);
          border: 1px solid var(--gop-border);
          border-radius: 14px;
          padding: 12px;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          cursor: pointer;
          transition: transform 0.2s ease, background 0.2s ease, border-color 0.2s ease;
          color: inherit;
          text-align: center;
        }
        .gauge-panel:hover {
          background: var(--gop-panel-hover);
          border-color: var(--gop-accent);
          transform: translateY(-1px);
        }

        .gauge-svg-wrap {
          position: relative;
          width: 132px;
          height: 132px;
        }
        .radar-sweep {
          transform-origin: 66px 66px;
          animation: radarSpin 6s linear infinite;
        }
        .tier-critical .radar-sweep { animation-duration: 2.2s; }
        .tier-high .radar-sweep { animation-duration: 3.4s; }
        @keyframes radarSpin {
          from { transform: rotate(0deg); }
          to { transform: rotate(360deg); }
        }
        .gauge-arc {
          transition: stroke-dashoffset 0.8s cubic-bezier(0.22, 1, 0.36, 1), stroke 0.4s ease;
        }
        .gauge-center {
          position: absolute;
          inset: 0;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          pointer-events: none;
        }
        .gauge-pct {
          font-size: 26px;
          font-weight: 800;
          letter-spacing: -0.02em;
          line-height: 1.05;
        }
        .gauge-caption {
          font-size: 10px;
          color: var(--gop-muted);
          text-transform: uppercase;
          letter-spacing: 0.08em;
          margin-top: 2px;
        }
        .tier-badge {
          margin-top: 6px;
          font-size: 10px;
          font-weight: 800;
          letter-spacing: 0.1em;
          padding: 3px 10px;
          border-radius: 999px;
          color: var(--gop-accent);
          background: var(--gop-tint);
          border: 1px solid var(--gop-accent);
        }

        /* Right Hero Column */
        .hero-right {
          display: flex;
          flex-direction: column;
          gap: 10px;
          min-width: 0;
        }

        .osc-box {
          position: relative;
          background: rgba(5, 10, 18, 0.72);
          border: 1px solid var(--gop-border);
          border-radius: 12px;
          padding: 8px 10px 6px;
          overflow: hidden;
        }
        .osc-top {
          display: flex;
          justify-content: space-between;
          align-items: center;
          font-size: 10px;
          color: var(--gop-muted);
          text-transform: uppercase;
          letter-spacing: 0.06em;
          margin-bottom: 4px;
        }
        .osc-metrics {
          display: flex;
          gap: 8px;
          font-weight: 700;
          color: var(--gop-text);
          font-variant-numeric: tabular-nums;
        }
        .osc-metrics span {
          background: rgba(255, 255, 255, 0.06);
          padding: 1px 6px;
          border-radius: 6px;
        }
        canvas.osc-canvas {
          width: 100%;
          height: 52px;
          display: block;
        }

        .kpi-grid {
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: 8px;
        }
        .kpi-card {
          background: var(--gop-panel);
          border: 1px solid var(--gop-border);
          border-radius: 11px;
          padding: 8px 10px;
          text-align: left;
          cursor: pointer;
          color: inherit;
          transition: all 0.2s ease;
          display: flex;
          flex-direction: column;
          gap: 3px;
        }
        .kpi-card:hover {
          background: var(--gop-panel-hover);
          border-color: var(--gop-accent);
          transform: translateY(-1px);
        }
        .kpi-label {
          font-size: 10px;
          color: var(--gop-muted);
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }
        .kpi-val {
          font-size: 17px;
          font-weight: 800;
          font-variant-numeric: tabular-nums;
        }
        .kpi-bar {
          height: 3px;
          width: 100%;
          background: rgba(255, 255, 255, 0.08);
          border-radius: 99px;
          overflow: hidden;
          margin-top: 2px;
        }
        .kpi-bar-fill {
          height: 100%;
          border-radius: 99px;
          transition: width 0.7s cubic-bezier(0.22, 1, 0.36, 1);
        }

        /* Status Strip */
        .pill-strip {
          display: flex;
          flex-wrap: wrap;
          gap: 7px;
        }
        .pill-btn {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          padding: 5px 10px;
          border-radius: 999px;
          font-size: 11px;
          font-weight: 600;
          background: var(--gop-panel);
          border: 1px solid var(--gop-border);
          color: var(--gop-text);
          cursor: pointer;
          transition: all 0.2s ease;
        }
        .pill-btn:hover {
          background: var(--gop-panel-hover);
          border-color: rgba(255, 255, 255, 0.28);
        }
        .pill-btn.alert-red {
          background: rgba(239, 68, 68, 0.18);
          border-color: rgba(239, 68, 68, 0.7);
          color: #fecaca;
          animation: alertPillPulse 1.5s infinite;
        }
        .pill-btn.alert-amber {
          background: rgba(245, 158, 11, 0.18);
          border-color: rgba(245, 158, 11, 0.65);
          color: #fde68a;
        }
        @keyframes alertPillPulse {
          0%, 100% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.45); }
          50% { box-shadow: 0 0 12px 2px rgba(239, 68, 68, 0.55); }
        }
        .dot {
          width: 7px;
          height: 7px;
          border-radius: 50%;
          display: inline-block;
        }

        /* Navigation Tabs */
        .tabs {
          display: grid;
          grid-template-columns: repeat(4, 1fr);
          gap: 6px;
          background: rgba(0, 0, 0, 0.28);
          padding: 4px;
          border-radius: 12px;
          border: 1px solid var(--gop-border);
        }
        .tab-btn {
          border: none;
          background: transparent;
          color: var(--gop-muted);
          font-size: 11.5px;
          font-weight: 700;
          padding: 7px 6px;
          border-radius: 8px;
          cursor: pointer;
          transition: all 0.2s ease;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .tab-btn:hover { color: var(--gop-text); background: rgba(255, 255, 255, 0.04); }
        .tab-btn.active {
          background: var(--gop-tint);
          color: var(--gop-accent);
          box-shadow: inset 0 0 0 1px var(--gop-accent);
        }

        /* Tab Content Panel */
        .tab-body {
          animation: panelFadeIn 0.28s ease;
          display: flex;
          flex-direction: column;
          gap: 12px;
        }
        @keyframes panelFadeIn {
          from { opacity: 0; transform: translateY(4px); }
          to { opacity: 1; transform: translateY(0); }
        }

        .section-box {
          background: var(--gop-panel);
          border: 1px solid var(--gop-border);
          border-radius: 12px;
          padding: 12px;
        }
        .section-title {
          font-size: 11px;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.08em;
          color: var(--gop-muted);
          margin-bottom: 9px;
          display: flex;
          justify-content: space-between;
          align-items: center;
        }

        .driver-banner {
          display: flex;
          flex-direction: column;
          gap: 8px;
          background: linear-gradient(90deg, var(--gop-tint), rgba(255, 255, 255, 0.02));
          border-left: 3px solid var(--gop-accent);
          border-radius: 10px;
          padding: 10px 12px;
        }
        .driver-main {
          font-size: 14px;
          font-weight: 700;
        }
        .interaction-tags {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
        }
        .interaction-tag {
          font-size: 11px;
          font-weight: 600;
          padding: 3px 8px;
          border-radius: 6px;
          background: rgba(239, 68, 68, 0.16);
          border: 1px solid rgba(239, 68, 68, 0.42);
          color: #fecaca;
        }

        /* Outage & Incident Feed */
        .incident-list {
          display: flex;
          flex-direction: column;
          gap: 8px;
        }
        .incident-card {
          display: flex;
          align-items: flex-start;
          justify-content: space-between;
          gap: 10px;
          padding: 9px 11px;
          border-radius: 10px;
          background: rgba(0, 0, 0, 0.24);
          border: 1px solid var(--gop-border);
        }
        .incident-card.sev-high { border-left: 3px solid #ef4444; }
        .incident-card.sev-med  { border-left: 3px solid #f59e0b; }
        .incident-card.sev-info { border-left: 3px solid #38bdf8; }
        .incident-card.sev-ok   { border-left: 3px solid #10b981; }

        .inc-title { font-size: 12.5px; font-weight: 700; line-height: 1.3; }
        .inc-meta { font-size: 11px; color: var(--gop-muted); margin-top: 3px; }
        .inc-badge {
          font-size: 10px;
          font-weight: 800;
          letter-spacing: 0.05em;
          text-transform: uppercase;
          padding: 3px 7px;
          border-radius: 6px;
          white-space: nowrap;
          flex-shrink: 0;
        }

        /* Contribution Bars */
        .bar-row {
          display: grid;
          grid-template-columns: 155px 1fr 48px;
          gap: 10px;
          align-items: center;
          margin-bottom: 7px;
          font-size: 11.5px;
        }
        .bar-row:last-child { margin-bottom: 0; }
        .bar-track {
          height: 8px;
          background: rgba(255, 255, 255, 0.07);
          border-radius: 99px;
          overflow: hidden;
        }
        .bar-fill {
          height: 100%;
          border-radius: 99px;
          background: linear-gradient(90deg, var(--gop-accent), #38bdf8);
          position: relative;
          transition: width 0.6s cubic-bezier(0.22, 1, 0.36, 1);
        }
        .bar-fill::after {
          content: "";
          position: absolute;
          inset: 0;
          background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.38), transparent);
          animation: shimmer 2.5s infinite;
        }
        @keyframes shimmer {
          from { transform: translateX(-100%); }
          to { transform: translateX(100%); }
        }
        .bar-val {
          text-align: right;
          font-weight: 700;
          font-variant-numeric: tabular-nums;
          color: var(--gop-muted);
        }

        /* Forecast Chart */
        .chart-controls {
          display: flex;
          justify-content: space-between;
          align-items: center;
          gap: 8px;
          flex-wrap: wrap;
          margin-bottom: 10px;
        }
        .seg-group {
          display: inline-flex;
          gap: 4px;
        }
        .mini-btn {
          border: 1px solid var(--gop-border);
          background: rgba(255, 255, 255, 0.04);
          color: var(--gop-muted);
          font-size: 11px;
          font-weight: 700;
          padding: 4px 10px;
          border-radius: 8px;
          cursor: pointer;
          transition: all 0.2s ease;
        }
        .mini-btn:hover { color: var(--gop-text); border-color: rgba(255, 255, 255, 0.25); }
        .mini-btn.active {
          background: var(--gop-tint);
          color: var(--gop-accent);
          border-color: var(--gop-accent);
        }
        .chart-svg {
          width: 100%;
          height: 185px;
          display: block;
          overflow: visible;
          cursor: crosshair;
        }
        .hour-inspector {
          margin-top: 10px;
          display: grid;
          grid-template-columns: repeat(5, 1fr);
          gap: 8px;
          background: rgba(0, 0, 0, 0.28);
          border: 1px solid var(--gop-border);
          border-radius: 10px;
          padding: 9px 10px;
        }
        @media (max-width: 560px) {
          .hour-inspector { grid-template-columns: repeat(2, 1fr); }
          .bar-row { grid-template-columns: 120px 1fr 44px; }
        }
        .insp-item { display: flex; flex-direction: column; gap: 2px; }
        .insp-lbl { font-size: 10px; color: var(--gop-muted); text-transform: uppercase; }
        .insp-val { font-size: 13px; font-weight: 700; font-variant-numeric: tabular-nums; }

        /* Telemetry Matrix */
        .tel-grid {
          display: grid;
          grid-template-columns: repeat(2, 1fr);
          gap: 10px;
        }
        @media (max-width: 520px) {
          .tel-grid { grid-template-columns: 1fr; }
        }
        .tel-card {
          background: rgba(0, 0, 0, 0.24);
          border: 1px solid var(--gop-border);
          border-radius: 11px;
          padding: 10px 12px;
          display: flex;
          flex-direction: column;
          gap: 6px;
        }
        .tel-head {
          display: flex;
          justify-content: space-between;
          align-items: baseline;
        }
        .tel-name { font-size: 11px; color: var(--gop-muted); text-transform: uppercase; letter-spacing: 0.05em; }
        .tel-big { font-size: 18px; font-weight: 800; font-variant-numeric: tabular-nums; }
        .meter-track {
          position: relative;
          height: 8px;
          border-radius: 99px;
          background: linear-gradient(90deg, #ef4444 0%, #f59e0b 16%, #10b981 50%, #f59e0b 84%, #ef4444 100%);
          margin: 4px 0 2px;
        }
        .meter-needle {
          position: absolute;
          top: -3px;
          width: 4px;
          height: 14px;
          border-radius: 2px;
          background: #ffffff;
          box-shadow: 0 0 8px #ffffff;
          transform: translateX(-50%);
          transition: left 0.5s ease;
        }
        .meter-scale {
          display: flex;
          justify-content: space-between;
          font-size: 9.5px;
          color: var(--gop-muted);
          font-variant-numeric: tabular-nums;
        }
        .tel-sub {
          font-size: 11px;
          color: var(--gop-muted);
          display: flex;
          justify-content: space-between;
          gap: 8px;
          flex-wrap: wrap;
        }

        /* Sources Health Grid */
        .source-grid {
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: 8px;
        }
        @media (max-width: 560px) {
          .source-grid { grid-template-columns: repeat(2, 1fr); }
        }
        .src-card {
          background: rgba(0, 0, 0, 0.24);
          border: 1px solid var(--gop-border);
          border-radius: 10px;
          padding: 9px 10px;
          text-align: left;
          color: inherit;
          cursor: pointer;
          transition: all 0.2s ease;
          display: flex;
          flex-direction: column;
          gap: 4px;
        }
        .src-card:hover { background: var(--gop-panel-hover); border-color: rgba(255, 255, 255, 0.24); }
        .src-card.selected { border-color: var(--gop-accent); background: var(--gop-tint); }
        .src-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
        .src-name { font-size: 11.5px; font-weight: 700; }
        .src-meta { font-size: 10px; color: var(--gop-muted); }
        .led {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          flex-shrink: 0;
        }
        .led.ok { background: #10b981; box-shadow: 0 0 8px #10b981; }
        .led.stale { background: #f59e0b; box-shadow: 0 0 8px #f59e0b; }

        .diag-drawer {
          margin-top: 8px;
          padding: 10px 12px;
          border-radius: 10px;
          background: rgba(0, 0, 0, 0.42);
          border: 1px solid var(--gop-accent);
          font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
          font-size: 11px;
          color: #e2e8f0;
          word-break: break-word;
          line-height: 1.45;
        }

        .upgrade-hint {
          font-size: 11px;
          color: #93c5fd;
          background: rgba(59, 130, 246, 0.12);
          border: 1px solid rgba(59, 130, 246, 0.3);
          border-radius: 9px;
          padding: 8px 10px;
        }

        .empty-state {
          padding: 24px 16px;
          text-align: center;
          color: var(--gop-muted);
          font-size: 13px;
        }
      </style>
      <ha-card id="card-root">
        <div class="bg-grid"></div>
        <div class="wrap" id="content"></div>
      </ha-card>
    `;

    // Delegated click handler inside Shadow DOM (never duplicated)
    this.shadowRoot.addEventListener("click", (ev) => {
      const target = ev.target.closest("[data-action]");
      if (!target) return;
      const action = target.getAttribute("data-action");
      const val = target.getAttribute("data-value");

      if (action === "tab" && val) {
        this._activeTab = val;
        this._updateIfNeeded(true);
      } else if (action === "horizon" && val) {
        this._horizon = val;
        this._selectedHourIdx = null;
        this._updateIfNeeded(true);
      } else if (action === "demo" && val) {
        this._demoMode = val;
        this._selectedHourIdx = null;
        this._updateIfNeeded(true);
      } else if (action === "more-info" && val) {
        this._fireMoreInfo(val);
      } else if (action === "select-hour" && val !== null) {
        this._selectedHourIdx = Number(val);
        this._updateIfNeeded(true);
      } else if (action === "jump-peak") {
        const list = this._horizon === "72h" ? this._snapshot.hourly72 : this._snapshot.hourly24;
        if (list && list.length) {
          let bestIdx = 0;
          for (let i = 1; i < list.length; i++) {
            if ((list[i].probability_pct || 0) > (list[bestIdx].probability_pct || 0)) bestIdx = i;
          }
          this._selectedHourIdx = bestIdx;
          this._updateIfNeeded(true);
        }
      } else if (action === "select-source" && val) {
        this._expandedSource = this._expandedSource === val ? null : val;
        this._updateIfNeeded(true);
      }
    });
  }

  _startOscilloscope() {
    if (this._rafId) return;
    const draw = () => {
      this._rafId = requestAnimationFrame(draw);
      const canvas = this.shadowRoot && this.shadowRoot.getElementById("gop-osc-canvas");
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth || 280;
      const h = canvas.clientHeight || 52;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const { stability, freqDev, color, tier } = this._waveState;
      const instability = clamp((100 - stability) / 100, 0, 1);
      const speed = 0.08 + freqDev * 1.4 + instability * 0.15;
      this._wavePhase += speed;

      // Centerline reference
      ctx.strokeStyle = "rgba(255,255,255,0.08)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, h / 2);
      ctx.lineTo(w, h / 2);
      ctx.stroke();

      // Secondary ghost harmonic wave
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.22;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      const mid = h / 2;
      const amp = (h * 0.34) * (1 - instability * 0.25);
      for (let x = 0; x <= w; x += 2) {
        const norm = x / w;
        const y = mid + Math.sin(norm * Math.PI * 6 - this._wavePhase * 1.15) * (amp * 0.65);
        if (x === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();

      // Primary glowing 50Hz grid waveform (adds jitter/harmonics as P1 stability drops)
      ctx.globalAlpha = 1;
      ctx.strokeStyle = color;
      ctx.lineWidth = tier === "critical" ? 2.4 : 2.0;
      ctx.shadowColor = color;
      ctx.shadowBlur = 10;
      ctx.beginPath();
      for (let x = 0; x <= w; x += 2) {
        const norm = x / w;
        const baseWave = Math.sin(norm * Math.PI * 6 - this._wavePhase);
        const harmonic = instability * 0.55 * Math.sin(norm * Math.PI * 19 + this._wavePhase * 2.7);
        const sagDip = instability > 0.35
          ? -instability * 0.45 * Math.exp(-Math.pow((norm - ((this._wavePhase * 0.04) % 1)) * 7, 2))
          : 0;
        const y = mid + (baseWave + harmonic + sagDip) * amp;
        if (x === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
    };
    this._rafId = requestAnimationFrame(draw);
  }

  _stopOscilloscope() {
    if (this._rafId) {
      cancelAnimationFrame(this._rafId);
      this._rafId = null;
    }
  }

  _render(snap, eids) {
    this._ensureShell();
    const card = this.shadowRoot.getElementById("card-root");
    const content = this.shadowRoot.getElementById("content");
    const tm = TIER_META[snap.riskTier] || TIER_META.nominal;

    this.style.setProperty("--gop-accent", tm.color);
    this.style.setProperty("--gop-glow", tm.glow);
    this.style.setProperty("--gop-tint", tm.bg);
    card.className = `tier-${snap.riskTier}`;

    if (!snap.found) {
      content.innerHTML = `
        <div class="empty-state">
          <strong>GridSeer entities not found.</strong><br/>
          Add the GridSeer integration first, or set <code>postcode</code> (your 4-digit postcode) in the card YAML configuration.
        </div>`;
      return;
    }

    const r = 52;
    const circ = 2 * Math.PI * r;
    // Ensure tiny non-zero probabilities still display a crisp visible arc sliver
    const visualPct = snap.prob2h > 0 ? Math.max(2, Math.min(100, snap.prob2h)) : 0;
    const offset = circ * (1 - visualPct / 100);

    const lt = snap.liveTelemetry || {};
    const vL1 = lt.p1_voltages && lt.p1_voltages.L1 !== undefined ? `${fmtNum(lt.p1_voltages.L1, 1)} V` : "P1 Live";
    const hzTxt = lt.grid_frequency_hz !== null && lt.grid_frequency_hz !== undefined
      ? `${fmtNum(lt.grid_frequency_hz, 3)} Hz`
      : "50.000 Hz";

    const barColor = (p) => (p >= 60 ? "#ef4444" : p >= 30 ? "#f97316" : p >= 10 ? "#f59e0b" : "#10b981");

    const demoBar = this._config.show_demo_controls !== false ? `
      <div class="demo-bar" role="group" aria-label="Display mode">
        <button class="demo-btn ${this._demoMode === "live" ? "active" : ""}" data-action="demo" data-value="live">LIVE</button>
        <button class="demo-btn ${this._demoMode === "storm" ? "active" : ""}" data-action="demo" data-value="storm">STORM SIM</button>
        <button class="demo-btn ${this._demoMode === "fault" ? "active" : ""}" data-action="demo" data-value="fault">FAULT SIM</button>
      </div>` : "";

    let tabHtml = "";
    if (this._activeTab === "outages") {
      tabHtml = this._renderOutagesTab(snap);
    } else if (this._activeTab === "forecast") {
      tabHtml = this._renderForecastTab(snap);
    } else if (this._activeTab === "telemetry") {
      tabHtml = this._renderTelemetryTab(snap, eids);
    } else {
      tabHtml = this._renderSourcesTab(snap, eids);
    }

    const activeIncCount =
      ((snap.outageDetails && snap.outageDetails.enexis_outages && snap.outageDetails.enexis_outages.length) || 0) +
      ((snap.outageDetails && snap.outageDetails.knmi_warnings && snap.outageDetails.knmi_warnings.length) || 0) +
      ((snap.outageDetails && snap.outageDetails.p2000_incidents && snap.outageDetails.p2000_incidents.length) || 0);

    content.innerHTML = `
      <div class="header">
        <div class="title-group">
          <div class="live-beacon"></div>
          <div>
            <div class="title">${escHtml(this._config.title || "GridSeer")}</div>
            <div class="subtitle">${this._demoMode === "live" ? "5-Layer Bayesian Grid Radar" : "Simulation Preview Mode — Not Live Data"}</div>
          </div>
        </div>
        ${demoBar}
      </div>

      <div class="hero">
        <button class="gauge-panel" data-action="more-info" data-value="${escHtml(eids.prob2h || "")}" aria-label="Open 2-hour outage probability history">
          <div class="gauge-svg-wrap">
            <svg viewBox="0 0 132 132" width="132" height="132">
              <defs>
                <linearGradient id="radarGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                  <stop offset="0%" stop-color="${tm.color}" stop-opacity="0.55" />
                  <stop offset="100%" stop-color="${tm.color}" stop-opacity="0" />
                </linearGradient>
              </defs>
              <!-- Outer subtle tick ring -->
              <circle cx="66" cy="66" r="61" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="1" stroke-dasharray="2 4" />
              <!-- Rotating radar sweep -->
              <g class="radar-sweep">
                <path d="M66,66 L66,8 A58,58 0 0,1 116,37 Z" fill="url(#radarGrad)" opacity="0.45" />
                <line x1="66" y1="66" x2="66" y2="8" stroke="${tm.color}" stroke-width="1.4" opacity="0.8" />
              </g>
              <!-- Base gauge track -->
              <circle cx="66" cy="66" r="${r}" fill="none" stroke="rgba(255,255,255,0.09)" stroke-width="9" />
              <!-- Animated progress arc -->
              <circle class="gauge-arc" cx="66" cy="66" r="${r}" fill="none"
                stroke="${tm.color}" stroke-width="9" stroke-linecap="round"
                stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"
                transform="rotate(-90 66 66)"
                style="filter: drop-shadow(0 0 6px ${tm.glow});" />
            </svg>
            <div class="gauge-center">
              <div class="gauge-pct">${fmtNum(snap.prob2h, snap.prob2h < 10 ? 2 : 1)}%</div>
              <div class="gauge-caption">2h Nowcast</div>
            </div>
          </div>
          <div class="tier-badge">${tm.label}</div>
        </button>

        <div class="hero-right">
          <div class="osc-box">
            <div class="osc-top">
              <span>Live Grid Waveform</span>
              <div class="osc-metrics">
                <span>${escHtml(vL1)}</span>
                <span>${escHtml(hzTxt)}</span>
              </div>
            </div>
            <canvas id="gop-osc-canvas" class="osc-canvas"></canvas>
          </div>

          <div class="kpi-grid">
            <button class="kpi-card" data-action="more-info" data-value="${escHtml(eids.prob2h || "")}">
              <span class="kpi-label">2h Nowcast</span>
              <span class="kpi-val" style="color:${barColor(snap.prob2h)}">${fmtNum(snap.prob2h, 2)}%</span>
              <div class="kpi-bar"><div class="kpi-bar-fill" style="width:${clamp(snap.prob2h, 2, 100)}%;background:${barColor(snap.prob2h)}"></div></div>
            </button>
            <button class="kpi-card" data-action="more-info" data-value="${escHtml(eids.prob24h || "")}">
              <span class="kpi-label">24h Forecast</span>
              <span class="kpi-val" style="color:${barColor(snap.prob24h)}">${fmtNum(snap.prob24h, 2)}%</span>
              <div class="kpi-bar"><div class="kpi-bar-fill" style="width:${clamp(snap.prob24h, 2, 100)}%;background:${barColor(snap.prob24h)}"></div></div>
            </button>
            <button class="kpi-card" data-action="more-info" data-value="${escHtml(eids.prob72h || "")}">
              <span class="kpi-label">72h Outlook</span>
              <span class="kpi-val" style="color:${barColor(snap.prob72h)}">${fmtNum(snap.prob72h, 2)}%</span>
              <div class="kpi-bar"><div class="kpi-bar-fill" style="width:${clamp(snap.prob72h, 2, 100)}%;background:${barColor(snap.prob72h)}"></div></div>
            </button>
          </div>
        </div>
      </div>

      <div class="pill-strip">
        <button class="pill-btn ${snap.precursor ? "alert-red" : ""}" data-action="more-info" data-value="${escHtml(eids.precursor || "")}">
          <span class="dot" style="background:${snap.precursor ? "#ef4444" : "#10b981"}"></span>
          Precursor: ${snap.precursor ? "TRIGGERED" : "Clear"}
        </button>
        <button class="pill-btn ${snap.maintenance ? "alert-amber" : ""}" data-action="more-info" data-value="${escHtml(eids.maintenance || "")}">
          <span class="dot" style="background:${snap.maintenance ? "#f59e0b" : "#10b981"}"></span>
          Enexis Maint: ${snap.maintenance ? "SCHEDULED" : "None"}
        </button>
        <button class="pill-btn" data-action="more-info" data-value="${escHtml(eids.p1Stability || "")}">
          <span class="dot" style="background:${snap.p1Stability >= 85 ? "#10b981" : snap.p1Stability >= 60 ? "#f59e0b" : "#ef4444"}"></span>
          P1 Stability: ${fmtNum(snap.p1Stability, 1)}%
        </button>
        <button class="pill-btn" data-action="more-info" data-value="${escHtml(eids.confidence || "")}">
          <span class="dot" style="background:${snap.confidence >= 90 ? "#10b981" : "#f59e0b"}"></span>
          Confidence: ${fmtNum(snap.confidence, 0)}%
        </button>
        <button class="pill-btn" data-action="more-info" data-value="${escHtml(eids.brier || "")}">
          Brier: ${escHtml(snap.brierScore)}
        </button>
      </div>

      <div class="tabs" role="tablist">
        <button class="tab-btn ${this._activeTab === "outages" ? "active" : ""}" role="tab" data-action="tab" data-value="outages">
          Outages${activeIncCount > 0 ? ` (${activeIncCount})` : ""}
        </button>
        <button class="tab-btn ${this._activeTab === "forecast" ? "active" : ""}" role="tab" data-action="tab" data-value="forecast">
          Forecast
        </button>
        <button class="tab-btn ${this._activeTab === "telemetry" ? "active" : ""}" role="tab" data-action="tab" data-value="telemetry">
          Live Grid
        </button>
        <button class="tab-btn ${this._activeTab === "sources" ? "active" : ""}" role="tab" data-action="tab" data-value="sources">
          Sources (${snap.activeSources.length}/9)
        </button>
      </div>

      <div class="tab-body">${tabHtml}</div>
    `;
  }

  _renderOutagesTab(snap) {
    const od = snap.outageDetails || {};
    const enexisList = od.enexis_outages || [];
    const knmiList = od.knmi_warnings || [];
    const p2000List = od.p2000_incidents || [];

    const interactionsHtml = snap.interactions.length
      ? `<div class="interaction-tags">${snap.interactions.map((i) => `<span class="interaction-tag">⚡ ${escHtml(i)}</span>`).join("")}</div>`
      : `<div style="font-size:11.5px;color:var(--gop-muted);">No compound failure interactions active right now.</div>`;

    const incidentCards = [];

    for (const o of enexisList) {
      const planned = Boolean(o.is_planned);
      const cust = o.affected_customers ? ` · ~${o.affected_customers} customers` : "";
      incidentCards.push(`
        <div class="incident-card ${planned ? "sev-med" : "sev-high"}">
          <div>
            <div class="inc-title">Enexis ${planned ? "Scheduled Maintenance" : "Active Outage"} — Postcode ${escHtml(o.postcode)}</div>
            <div class="inc-meta">${escHtml(o.summary || "Regional electricity event")} · Est. ${fmtNum(o.distance_km, 1)} km away${escHtml(cust)}</div>
          </div>
          <span class="inc-badge" style="background:${planned ? "rgba(245,158,11,0.2);color:#fde68a" : "rgba(239,68,68,0.22);color:#fecaca"}">${planned ? "PLANNED" : "OUTAGE"}</span>
        </div>`);
    }

    for (const w of knmiList) {
      const col = String(w.color || "yellow").toLowerCase();
      const sevClass = col === "red" ? "sev-high" : col === "orange" ? "sev-med" : "sev-info";
      const badgeStyle = col === "red"
        ? "background:rgba(239,68,68,0.24);color:#fecaca"
        : col === "orange"
          ? "background:rgba(249,115,22,0.24);color:#fed7aa"
          : "background:rgba(250,204,21,0.2);color:#fef08a";
      const winTxt = w.onset || w.expires ? ` · ${fmtHourLabel(w.onset, true)} → ${fmtHourLabel(w.expires, true)}` : "";
      incidentCards.push(`
        <div class="incident-card ${sevClass}">
          <div>
            <div class="inc-title">KNMI Warning: ${escHtml(w.phenomenon)} (${escHtml(w.area || "Local Polygon")})</div>
            <div class="inc-meta">Probability ~${escHtml(w.probability_pct)}%${escHtml(winTxt)}</div>
          </div>
          <span class="inc-badge" style="${badgeStyle}">CODE ${escHtml(col.toUpperCase())}</span>
        </div>`);
    }

    for (const inc of p2000List) {
      const t = Number(inc.severity_tier || 3);
      const sevClass = t === 1 ? "sev-high" : t === 2 ? "sev-med" : "sev-info";
      const kws = Array.isArray(inc.keywords) ? inc.keywords.join(", ") : "";
      incidentCards.push(`
        <div class="incident-card ${sevClass}">
          <div>
            <div class="inc-title">P2000: ${escHtml(inc.title)}</div>
            <div class="inc-meta">${escHtml(inc.municipality)} (${inc.is_home ? "Home municipality" : "Neighbor"}) · ${fmtNum(inc.age_minutes, 0)} min ago${kws ? ` · [${escHtml(kws)}]` : ""}</div>
          </div>
          <span class="inc-badge" style="background:rgba(255,255,255,0.1);color:#e2e8f0">TIER ${t}</span>
        </div>`);
    }

    if (incidentCards.length === 0) {
      incidentCards.push(`
        <div class="incident-card sev-ok">
          <div>
            <div class="inc-title">No Active Regional Outages, KNMI Warnings, or P2000 Grid Dispatches</div>
            <div class="inc-meta">Enexis regional monitor, KNMI coordinate polygon filter, and Sirenes P2000 feeds report all-clear.</div>
          </div>
          <span class="inc-badge" style="background:rgba(16,185,129,0.18);color:#6ee7b7">CLEAR</span>
        </div>`);
    }

    // Contribution bars
    const entries = Object.entries(snap.contributions || {}).sort((a, b) => Number(b[1]) - Number(a[1]));
    const maxVal = Math.max(2.5, ...entries.map(([, v]) => Number(v) || 0));
    const barsHtml = entries.length
      ? entries.map(([name, val]) => {
          const num = Number(val) || 0;
          const pct = clamp((num / maxVal) * 100, num > 0 ? 4 : 0, 100);
          return `
            <div class="bar-row">
              <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escHtml(name)}">${escHtml(name)}</div>
              <div class="bar-track"><div class="bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
              <div class="bar-val">+${num.toFixed(2)}</div>
            </div>`;
        }).join("")
      : `<div style="font-size:11.5px;color:var(--gop-muted);">Waiting for first log-odds calculation cycle.</div>`;

    const upgradeHint = !snap.hasV102Details
      ? `<div class="upgrade-hint">Running on integration v1.0.1: basic outage status is active. Install <strong>v1.0.2</strong> to stream live Enexis outage lists, KNMI polygon details, P2000 headlines, and TenneT MW telemetry into this card.</div>`
      : "";

    return `
      <div class="driver-banner">
        <div class="section-title" style="margin-bottom:0;">
          <span>Dominant Risk Driver</span>
          <span style="color:var(--gop-accent);">Bayesian Log-Odds Engine</span>
        </div>
        <div class="driver-main">${escHtml(snap.dominantDriver)}</div>
        ${interactionsHtml}
      </div>

      <div class="section-box">
        <div class="section-title">
          <span>Regional Outage & Precursor Feed</span>
          <span>Enexis · KNMI · P2000</span>
        </div>
        <div class="incident-list">${incidentCards.join("")}</div>
      </div>

      <div class="section-box">
        <div class="section-title">
          <span>Layer Risk Contributions (Log-Odds)</span>
          <span>Live Weights</span>
        </div>
        ${barsHtml}
      </div>
      ${upgradeHint}
    `;
  }

  _renderForecastTab(snap) {
    const rawList = this._horizon === "72h" ? snap.hourly72 : snap.hourly24;
    if (!rawList || rawList.length === 0) {
      return `<div class="section-box"><div class="empty-state">No hourly forecast points available yet (Open-Meteo data pending).</div></div>`;
    }

    // Subsample gracefully for clickable SVG points on 72h while preserving peaks
    const list = rawList;
    let peakIdx = 0;
    let maxP = 0;
    for (let i = 0; i < list.length; i++) {
      const p = Number(list[i].probability_pct || 0);
      if (p > maxP) {
        maxP = p;
        peakIdx = i;
      }
    }
    const selIdx = (this._selectedHourIdx !== null && this._selectedHourIdx < list.length)
      ? this._selectedHourIdx
      : peakIdx;
    const sel = list[selIdx];

    // Dynamic Y scale so calm days still show wave contours clearly, while storms scale cleanly to 100%
    const yMax = maxP >= 60 ? 100 : maxP >= 30 ? 70 : maxP >= 10 ? 40 : Math.max(5, Math.ceil(maxP * 1.6));

    const W = 540;
    const H = 165;
    const padL = 34;
    const padR = 12;
    const padT = 14;
    const padB = 24;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const xOf = (i) => padL + (list.length > 1 ? (i / (list.length - 1)) * plotW : plotW / 2);
    const yOf = (p) => padT + plotH * (1 - clamp(p, 0, yMax) / yMax);

    const pts = list.map((d, i) => [xOf(i), yOf(Number(d.probability_pct || 0))]);
    const linePath = pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    const areaPath = `${linePath} L${pts[pts.length - 1][0].toFixed(1)},${(padT + plotH).toFixed(1)} L${pts[0][0].toFixed(1)},${(padT + plotH).toFixed(1)} Z`;

    const thresholds = [
      { v: 10, c: "#f59e0b", lbl: "10%" },
      { v: 30, c: "#f97316", lbl: "30%" },
      { v: 60, c: "#ef4444", lbl: "60%" },
    ].filter((t) => t.v <= yMax);

    const gridLines = [0, yMax * 0.5, yMax].map((v) => {
      const y = yOf(v);
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="rgba(255,255,255,0.08)" stroke-width="1" />
        <text x="${padL - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="#94a3b8" font-size="9.5">${v < 10 ? v.toFixed(1) : Math.round(v)}%</text>`;
    }).join("");

    const threshLines = thresholds.map((t) => {
      const y = yOf(t.v);
      return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="${t.c}" stroke-width="1" stroke-dasharray="4 4" opacity="0.55" />`;
    }).join("");

    // X-axis tick labels (5 evenly spaced)
    const tickCount = 5;
    const xTicks = [];
    for (let k = 0; k < tickCount; k++) {
      const idx = Math.min(list.length - 1, Math.round((k / (tickCount - 1)) * (list.length - 1)));
      xTicks.push(`<text x="${xOf(idx).toFixed(1)}" y="${H - 5}" text-anchor="middle" fill="#94a3b8" font-size="9.5">${escHtml(fmtHourLabel(list[idx].time, this._horizon === "72h"))}</text>`);
    }

    // Clickable invisible hit targets for every hour slot
    const slotW = Math.max(6, plotW / list.length);
    const hitTargets = list.map((d, i) => {
      const cx = xOf(i);
      return `<rect x="${(cx - slotW / 2).toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH}" fill="transparent" data-action="select-hour" data-value="${i}" style="cursor:pointer"><title>${escHtml(fmtHourLabel(d.time, true))}: ${fmtNum(d.probability_pct, 2)}% | Gusts ${fmtNum(d.wind_gusts_kmh, 0)} km/h</title></rect>`;
    }).join("");

    const selX = xOf(selIdx);
    const selY = yOf(Number(sel.probability_pct || 0));
    const tm = TIER_META[snap.riskTier] || TIER_META.nominal;

    return `
      <div class="section-box">
        <div class="chart-controls">
          <div class="seg-group">
            <button class="mini-btn ${this._horizon === "24h" ? "active" : ""}" data-action="horizon" data-value="24h">24h Curve</button>
            <button class="mini-btn ${this._horizon === "72h" ? "active" : ""}" data-action="horizon" data-value="72h">72h Outlook</button>
          </div>
          <button class="mini-btn" data-action="jump-peak">Peak: ${fmtNum(maxP, 2)}% @ ${escHtml(fmtHourLabel(list[peakIdx].time, this._horizon === "72h"))}</button>
        </div>

        <svg class="chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
          <defs>
            <linearGradient id="areaFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${tm.color}" stop-opacity="0.45" />
              <stop offset="100%" stop-color="${tm.color}" stop-opacity="0.02" />
            </linearGradient>
          </defs>
          ${gridLines}
          ${threshLines}
          <path d="${areaPath}" fill="url(#areaFill)" />
          <path d="${linePath}" fill="none" stroke="${tm.color}" stroke-width="2.4" stroke-linejoin="round" style="filter:drop-shadow(0 0 5px ${tm.glow})" />
          <line x1="${selX.toFixed(1)}" y1="${padT}" x2="${selX.toFixed(1)}" y2="${(padT + plotH).toFixed(1)}" stroke="rgba(255,255,255,0.45)" stroke-width="1" stroke-dasharray="3 3" />
          <circle cx="${selX.toFixed(1)}" cy="${selY.toFixed(1)}" r="5.5" fill="${tm.color}" stroke="#ffffff" stroke-width="2" />
          ${xTicks.join("")}
          ${hitTargets}
        </svg>

        <div class="hour-inspector">
          <div class="insp-item">
            <span class="insp-lbl">Selected Hour</span>
            <span class="insp-val">${escHtml(fmtHourLabel(sel.time, true))}</span>
          </div>
          <div class="insp-item">
            <span class="insp-lbl">Outage Risk</span>
            <span class="insp-val" style="color:${tm.color}">${fmtNum(sel.probability_pct, 2)}%</span>
          </div>
          <div class="insp-item">
            <span class="insp-lbl">Wind Gusts</span>
            <span class="insp-val">${fmtNum(sel.wind_gusts_kmh, 1)} km/h</span>
          </div>
          <div class="insp-item">
            <span class="insp-lbl">Storm CAPE</span>
            <span class="insp-val">${fmtNum(sel.cape_jkg, 0)} J/kg</span>
          </div>
          <div class="insp-item">
            <span class="insp-lbl">Temp</span>
            <span class="insp-val">${fmtNum(sel.temperature_c, 1)} °C</span>
          </div>
        </div>
        <div style="margin-top:6px;font-size:10.5px;color:var(--gop-muted);text-align:right;">Tap or click any point on the curve to inspect hourly weather &amp; risk drivers.</div>
      </div>
    `;
  }

  _renderTelemetryTab(snap, eids) {
    const lt = snap.liveTelemetry || {};
    const vL1 = lt.p1_voltages && lt.p1_voltages.L1 !== undefined ? Number(lt.p1_voltages.L1) : null;
    const vPos = vL1 !== null ? clamp(((vL1 - 207) / (253 - 207)) * 100, 0, 100) : 50;

    const hz = lt.grid_frequency_hz !== null && lt.grid_frequency_hz !== undefined ? Number(lt.grid_frequency_hz) : null;
    const hzPos = hz !== null ? clamp(((hz - 49.8) / 0.4) * 100, 0, 100) : 50;

    const p1Click = eids.p1Voltage || eids.p1Stability || "";

    return `
      <div class="tel-grid">
        <div class="tel-card" style="cursor:pointer;" data-action="more-info" data-value="${escHtml(p1Click)}">
          <div class="tel-head">
            <span class="tel-name">P1 Smart Meter Voltage</span>
            <span class="tel-big">${vL1 !== null ? `${vL1.toFixed(1)} V` : "Active"}</span>
          </div>
          <div class="meter-track"><div class="meter-needle" style="left:${vPos.toFixed(1)}%"></div></div>
          <div class="meter-scale"><span>207V Min</span><span>230V Nom</span><span>253V Max</span></div>
          <div class="tel-sub">
            <span>Dev: ±${fmtNum(lt.p1_max_deviation_v, 1)} V</span>
            <span>Sags 15m: ${lt.p1_sags_15m !== undefined ? fmtNum(lt.p1_sags_15m, 0) : "—"}</span>
            <span>Swells: ${lt.p1_swells_15m !== undefined ? fmtNum(lt.p1_swells_15m, 0) : "—"}</span>
          </div>
        </div>

        <div class="tel-card">
          <div class="tel-head">
            <span class="tel-name">Continental 50Hz Grid</span>
            <span class="tel-big">${hz !== null ? `${hz.toFixed(4)} Hz` : "—"}</span>
          </div>
          <div class="meter-track"><div class="meter-needle" style="left:${hzPos.toFixed(1)}%"></div></div>
          <div class="meter-scale"><span>49.80 Hz</span><span>50.00 Hz</span><span>50.20 Hz</span></div>
          <div class="tel-sub">
            <span>Source: ${escHtml(lt.grid_frequency_source || "—")}</span>
            <span>RoCoF: ${fmtNum(lt.rocof_mhz_per_s, 2)} mHz/s</span>
          </div>
        </div>

        <div class="tel-card">
          <div class="tel-head">
            <span class="tel-name">TenneT Balancing Reserves</span>
            <span class="tel-big">${lt.tennet_afrr_mw !== undefined && lt.tennet_afrr_mw !== null ? `${fmtNum(lt.tennet_afrr_mw, 0)} MW` : "—"}</span>
          </div>
          <div class="tel-sub">
            <span>Emergency mFRRda: <strong>${lt.tennet_mfrrda_mw !== undefined && lt.tennet_mfrrda_mw !== null ? `${fmtNum(lt.tennet_mfrrda_mw, 0)} MW` : "—"}</strong></span>
            <span>Imbalance: ${lt.tennet_imbalance_price !== undefined && lt.tennet_imbalance_price !== null ? `€${fmtNum(lt.tennet_imbalance_price, 1)}` : "—"}</span>
          </div>
        </div>

        <div class="tel-card">
          <div class="tel-head">
            <span class="tel-name">NED Renewables &amp; Soil</span>
            <span class="tel-big">${lt.ned_solar_pct !== undefined && lt.ned_solar_pct !== null ? `☀ ${fmtNum(lt.ned_solar_pct, 0)}%` : "—"}</span>
          </div>
          <div class="tel-sub">
            <span>Wind: <strong>${lt.ned_wind_pct !== undefined && lt.ned_wind_pct !== null ? `${fmtNum(lt.ned_wind_pct, 0)}%` : "—"}</strong></span>
            <span>72h Rain: ${lt.antecedent_rain_72h_mm !== undefined && lt.antecedent_rain_72h_mm !== null ? `${fmtNum(lt.antecedent_rain_72h_mm, 1)} mm` : "—"}</span>
            <span>Gusts: ${lt.current_gust_kmh !== undefined && lt.current_gust_kmh !== null ? `${fmtNum(lt.current_gust_kmh, 0)} km/h` : "—"}</span>
          </div>
        </div>
      </div>
      ${!snap.hasV102Details ? `<div class="upgrade-hint">Upgrade to <strong>v1.0.2</strong> to unlock live TenneT MW, RoCoF, 72h antecedent rain, soil moisture, and 15m P1 sag/swell counters here.</div>` : ""}
    `;
  }

  _renderSourcesTab(snap, eids) {
    const activeSet = new Set(snap.activeSources || []);
    const diags = snap.diagnostics || {};

    const cardsHtml = SOURCE_META.map((s) => {
      const ok = activeSet.has(s.key);
      const selected = this._expandedSource === s.key;
      return `
        <button class="src-card ${selected ? "selected" : ""}" data-action="select-source" data-value="${s.key}">
          <div class="src-top">
            <span class="src-name">${escHtml(s.label)}</span>
            <span class="led ${ok ? "ok" : "stale"}"></span>
          </div>
          <div class="src-meta">${s.layer} · Weight ${s.weight}% · ${ok ? "LIVE" : "STALE"}</div>
        </button>`;
    }).join("");

    let drawerHtml = `<div style="margin-top:8px;font-size:11px;color:var(--gop-muted);">Click any source tile above to inspect its live API diagnostic payload.</div>`;
    if (this._expandedSource) {
      const meta = SOURCE_META.find((s) => s.key === this._expandedSource);
      const msg = diags[this._expandedSource] || (activeSet.has(this._expandedSource) ? "Active (no detailed diagnostic string reported)" : "Stale or not configured");
      drawerHtml = `
        <div class="diag-drawer">
          <strong>${escHtml(meta ? meta.label : this._expandedSource)}</strong> (${escHtml(this._expandedSource)})<br/>
          ${escHtml(msg)}
        </div>`;
    }

    return `
      <div class="section-box">
        <div class="section-title">
          <span>5-Layer Telemetry Health Matrix</span>
          <button class="mini-btn" data-action="more-info" data-value="${escHtml(eids.confidence || "")}">Confidence ${fmtNum(snap.confidence, 1)}%</button>
        </div>
        <div class="source-grid">${cardsHtml}</div>
        ${drawerHtml}
      </div>
    `;
  }
}

if (!customElements.get("grid-outage-predictor-card")) {
  customElements.define("grid-outage-predictor-card", GridOutagePredictorCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "grid-outage-predictor-card")) {
  window.customCards.push({
    type: "grid-outage-predictor-card",
    name: "GridSeer Card",
    description: "Animated 5-layer control-room card with live 50Hz/P1 oscilloscope, clickable 24h/72h outage forecast curve, Enexis/KNMI/P2000 feed, and 9-source API diagnostics.",
    preview: true,
  });
}

console.info(`%c GRID-OUTAGE-PREDICTOR-CARD %c v${CARD_VERSION} `, "background:#10b981;color:#061018;font-weight:700;padding:2px 6px;border-radius:4px 0 0 4px;", "background:#1e293b;color:#f1f5f9;padding:2px 6px;border-radius:0 4px 4px 0;");
