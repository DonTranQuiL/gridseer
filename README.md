# GridSeer – power outage forecaster for Home Assistant

<div align="center">

[![Latest Release](https://img.shields.io/github/v/release/DonTranQuiL/gridseer?style=for-the-badge&color=007ec6)](https://github.com/DonTranQuiL/gridseer/releases)
[![License](https://img.shields.io/github/license/DonTranQuiL/gridseer?style=for-the-badge&color=007ec6)](https://github.com/DonTranQuiL/gridseer/blob/main/LICENSE)
[![Home Assistant CI](https://img.shields.io/github/actions/workflow/status/DonTranQuiL/gridseer/hass-ci.yml?label=Home%20Assistant%20CI&style=for-the-badge)](https://github.com/DonTranQuiL/gridseer/actions/workflows/hass-ci.yml)
[![Code Checks](https://img.shields.io/github/actions/workflow/status/DonTranQuiL/gridseer/codechecker.yml?style=for-the-badge&label=CODE%20CHECKS&color=5dbb0f)](https://github.com/DonTranQuiL/gridseer/actions)
[![Tests](https://img.shields.io/github/actions/workflow/status/DonTranQuiL/gridseer/tests.yml?style=for-the-badge&label=TESTS&color=5dbb0f)](https://github.com/DonTranQuiL/gridseer/actions)
[![HACS Validation](https://img.shields.io/github/actions/workflow/status/DonTranQuiL/gridseer/hacs.yaml?style=for-the-badge&label=HACS%20VALIDATION&color=5dbb0f)](https://github.com/DonTranQuiL/gridseer/actions)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/DonTranQuiL/gridseer/codeql.yml?style=for-the-badge&label=CodeQL)](https://github.com/DonTranQuiL/gridseer/actions/workflows/codeql.yml)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-5dbb0f?style=for-the-badge)](https://github.com/pre-commit/pre-commit)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-000000?style=for-the-badge)](https://github.com/astral-sh/ruff)
[![HACS Custom](https://img.shields.io/badge/HACS-CUSTOM-ff6e27?style=for-the-badge)](https://hacs.xyz/)
[![Home Assistant Version](https://img.shields.io/badge/Home%20Assistant-2025.1%2B-007ec6?style=for-the-badge)](https://www.home-assistant.io/)
[![Maintainer](https://img.shields.io/badge/maintainer-%40DonTranQuiL-007ec6?style=for-the-badge)](https://github.com/DonTranQuiL)
[![Donate](https://img.shields.io/badge/buy%20me%20a%20coffee-donate-ffdd00?style=for-the-badge)](https://ko-fi.com/DonTranQuiL)
[![Liberapay patrons](https://img.shields.io/liberapay/patrons/Malosaaa.svg?logo=liberapay&style=for-the-badge)](https://liberapay.com/Malosaaa/donate)
[![Liberapay goal](https://img.shields.io/liberapay/goal/Malosaaa.svg?logo=liberapay&style=for-the-badge)](https://liberapay.com/Malosaaa/donate)
<a href="https://liberapay.com/Malosaaa/donate"><img alt="Donate using Liberapay" src="https://liberapay.com/assets/widgets/donate.svg"></a>
[![Community Forum](https://img.shields.io/badge/community-forum-007ec6?style=for-the-badge)](https://github.com/DonTranQuiL/gridseer/issues)
[![Discord](https://img.shields.io/badge/Discord-join%20community-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.gg/qaHPTTKHae)

</div>


**GridSeer** forecasts the chance of a power outage at your home for the next **2 hours, 24 hours and 72 hours**. It combines what your own P1 smart meter sees (voltage dips, swells, phase imbalance, short failures) with regional outage reports, P2000 emergency calls, KNMI weather warnings, a 72-hour weather forecast and the state of the Dutch and European grid. Everything shows up in one animated dashboard card that installs itself.

> **Netherlands only.** GridSeer uses Dutch postcodes, the Enexis outage page, P2000, KNMI, NED and TenneT. Outside the Netherlands (or outside the Enexis area) only part of the model has data.

> **It is a forecast, not a guarantee.** The model is a hand-tuned probability model built on Dutch grid reliability figures. Use it for alerts and preparation (for example charging a home battery), not for safety-critical decisions.

![GridSeer card (demo data)](docs/images/gridseer-card.png)

*The screenshot uses the card's built-in demo data with an example location.*

## Features

* ✅ **Three horizons**: 2-hour nowcast, 24-hour forecast and 72-hour outlook, plus an hourly 72-hour risk curve.
* ✅ **Five data layers**: your P1 meter, regional outages (Enexis), emergency calls (P2000), weather (Open-Meteo and KNMI) and national grid stress (TenneT, ENTSO-E, NED, 50 Hz frequency).
* ✅ **Explains itself**: a risk tier, the dominant risk driver, the contribution of each layer and the active compound risks (for example storm gusts on saturated soil).
* ✅ **Instant precursor alert**: a binary sensor that turns on when your meter and nearby events point to an imminent outage.
* ✅ **Learns how good it is**: when you connect a UPS or the P1 failure counters, real outages are detected and a Brier score tracks how well the forecast is calibrated. The history survives restarts.
* ✅ **Works without API keys**: Open-Meteo, Enexis, P2000 and the 50 Hz fallback are free. Optional keys add more data and raise the confidence score.
* ✅ **Bundled dashboard card**: loads automatically, no manual resource needed.
* ✅ **Light on your database**: entities only write a new state when a headline value changes (or every 5 minutes), and the big forecast and diagnostics attributes are kept out of the recorder.
* ✅ **English and Dutch** translations.

## Installation

### Method 1: HACS (recommended)

The easiest way is to **search for it in HACS**: open HACS, search for **GridSeer**, open it and select **Download**. Then restart Home Assistant.

### Fallback: add it as a custom repository

If GridSeer does not show up in the search yet, add it as a custom repository:

1. Make sure you have [HACS](https://hacs.xyz/) installed.
2. Go to HACS, click the three-dots menu in the top right and select **Custom repositories**.
3. In the "Repository" field, paste this URL: `https://github.com/DonTranQuiL/gridseer`
4. For "Category", select **Integration** and click **Add**.
5. Open **GridSeer** in HACS and click **Download**.
6. Restart Home Assistant.

### Method 2: Manual installation

1. Copy the `custom_components/grid_outage_predictor` folder from this repository (or unzip `grid_outage_predictor.zip` from the [latest release](https://github.com/DonTranQuiL/gridseer/releases/latest)) into your Home Assistant `config/custom_components/` folder.
2. Restart Home Assistant.

## Configuration

1. Go to **Settings > Devices & services** and click **+ Add integration**.
2. Search for **GridSeer** and select it.
3. **Step 1 – P1 smart meter**: pick your P1 voltage sensor for phase 1 (required). The other phases, sag and swell counters, power failure counters, grid frequency, Blitzortung lightning sensors and a UPS status entity are optional but make the forecast more precise.
4. **Step 2 – Location**: your 4-digit postcode, your municipality (used for the P2000 feed), optional neighbouring municipalities, your grid congestion level from the [Netbeheer Nederland capacity map](https://capaciteitskaart.netbeheernederland.nl/) and your coordinates (taken from Home Assistant by default).
5. **Step 3 – Data sources**: optional API keys and the free feeds you want to use.

Everything can be changed later with **Configure** on the integration, including the P1 sensors and the location.

**UPS status:** a status sensor counts as "on battery" when it reports `OB`, `ONBATT`, `on battery` or `discharging` (NUT and apcupsd both work). A binary sensor counts as on battery when it is `on`.

## Data sources

| Source | What it adds | Key needed |
| --- | --- | --- |
| Your P1 smart meter | Voltage, dips, swells, imbalance, failures | No (local) |
| [Open-Meteo](https://open-meteo.com/) | 72 h wind gusts, rain, snow, temperature, CAPE, soil moisture | No (free for non-commercial use) |
| [Enexis](https://www.enexis.nl/storingen-en-onderhoud) | Active outages and planned maintenance near your postcode | No |
| [Sirenes.app](https://sirenes.app/) P2000 | Emergency calls about power, cables and storm damage | No |
| Swissgrid / netzfrequenz.info | European 50 Hz grid frequency (fallback) | No |
| [TenneT](https://developer.tennet.eu/) | Dutch balancing reserve activation | Optional (free) |
| [ENTSO-E](https://transparency.entsoe.eu/) | Dutch load forecast and power plant outages | Optional (free) |
| [NED](https://ned.nl/) | Solar and wind production and ramps | Optional (free) |
| [KNMI Data Platform](https://developer.dataplatform.knmi.nl/) | Official weather warnings for your exact location | Optional (free) |
| [Gridradar](https://gridradar.net/) | High-resolution 50 Hz frequency | Optional |

The Enexis data comes from their public outage page. If Enexis changes that page, GridSeer logs a warning and ignores the Enexis layer until it is updated.

## Entities

All entities sit under one **GridSeer** device.

| Entity | Description |
| --- | --- |
| Outage probability (2h nowcast) | Chance of an outage in the next 2 hours (%) |
| Outage probability (24h forecast) | Chance in the next 24 hours, with an hourly curve |
| Outage probability (72h outlook) | Chance in the next 72 hours, with an hourly curve |
| Outage risk tier | nominal, elevated, high or critical |
| Dominant risk driver | What pushes the risk up right now |
| Model data confidence | How many data sources are live (%) |
| Local P1 grid stability index | 100 = rock solid, lower = unstable voltage |
| Forecast calibration Brier score | Lower is better (needs a UPS or P1 failure counters) |
| Imminent outage precursor | Turns on when an outage looks imminent |
| Enexis scheduled maintenance | On when Enexis plans work in your postcode |

![GridSeer entities and activity in Home Assistant](docs/images/sensors-activity.png)

*GridSeer entities and activity in Home Assistant*

GridSeer also fires a `grid_outage_predictor_ground_truth_outage` event when a real outage is detected.

## Dashboard card

The **GridSeer Card** is bundled and registered automatically. Edit a dashboard, click **Add card** and search for **GridSeer**. It finds your GridSeer entities on its own.

```yaml
type: custom:grid-outage-predictor-card
```

Optional settings: `title`, `postcode` (only needed with more than one GridSeer entry), `p1_voltage_entity` (shows your live voltage in the waveform) and `show_demo_controls: true` (adds storm and fault demo buttons).

## Example automations

See [examples/grid_outage_alerts.yaml](examples/grid_outage_alerts.yaml) for tiered phone alerts, an instant precursor alert and a home battery pre-charge trigger.

## Security & Privacy

- **Automated security scanning:** Continuously scanned on every commit, pull request, and weekly schedule with [GitHub CodeQL](https://github.com/DonTranQuiL/gridseer/actions/workflows/codeql.yml) and **Dependabot** vulnerability alerts.
- **No telemetry or tracking:** This integration does not collect analytics or phone home — it only communicates with its configured data source and your local Home Assistant instance.
- **Responsible disclosure:** Private vulnerability reporting is enabled. See [SECURITY.md](https://github.com/DonTranQuiL/gridseer/security/policy) to report a security issue privately.

## Support

Questions and bug reports go to [GitHub issues](https://github.com/DonTranQuiL/gridseer/issues).

## License

[MIT](LICENSE)
