# Environment Canada Weather — TRMNL Plugin

Zero-server TRMNL plugin powered directly by **Environment and Climate Change Canada (ECCC)** MSC GeoMet (`api.weather.gc.ca`).

## Features

- **Zero external servers & zero API keys** — TRMNL polls `api.weather.gc.ca` directly.
- **Bilingual (`en` / `fr`)** — First setting selects English or French, shrinking the ECCC JSON payload from **~34.6 KB** to **~7.4 KB** via OGC dotted-path projection.
- **All 844 Canadian forecast stations** — Province / Territory selector (`13` regions) uses TRMNL `conditional_validation` to reveal only that region's alphabetized city dropdown (`6` to `175` cities).
- **Active Weather Alerts** — Optional toggle (`show_alerts`) highlights active ECCC warnings, watches, and statements.
- **All 4 Responsive Layouts** — `full`, `half_horizontal`, `half_vertical`, and `quadrant` built with TRMNL Framework v3 classes (`lg:` scaling for TRMNL (X)).

## Files

```text
├── .trmnlp.yml
├── scripts/
│   ├── build_plugin.py     # Fetches all 844 ECCC stations, builds src/settings.yml & dist/*.zip
│   └── verify_plugin.py    # Runs CHEF lint checks + live ECCC API tests
├── src/
│   ├── settings.yml
│   ├── shared.liquid
│   ├── full.liquid
│   ├── half_horizontal.liquid
│   ├── half_vertical.liquid
│   └── quadrant.liquid
└── dist/
    └── trmnl-environment-canada.zip
```

## Quick Start (1-Click Import into TRMNL)

1. Open [trmnl.com/dashboard](https://trmnl.com/dashboard) → **Plugins** → **Private Plugin** → **New**.
2. Click **Import Archive** and upload `dist/trmnl-environment-canada.zip`.
3. Select your **Language**, **Province / Territory**, and **City**.
4. Click **Parse** beneath the Polling URL box to preview the resolved `api.weather.gc.ca` URL, then **Save** and add the plugin to your TRMNL playlist.

## Rebuild / Refresh Station List

```bash
python3 scripts/build_plugin.py
python3 scripts/verify_plugin.py
```

## Publishing as a Public TRMNL Recipe

Before submitting on TRMNL Recipes:

1. Push this directory to a public GitHub repository and update `github_url` / `email_address` in `scripts/build_plugin.py` if desired.
2. Run `trmnlp lint` (via Docker or Ruby 4+ `gem install trmnl_preview`) to confirm zero CHEF findings.
3. Run `trmnlp serve` to visually preview all 4 layouts on standard TRMNL and TRMNL (X) dimensions.

## Attribution

Contains information licensed under the **Open Government Licence — Canada** (Environment and Climate Change Canada, Meteorological Service of Canada GeoMet API).
