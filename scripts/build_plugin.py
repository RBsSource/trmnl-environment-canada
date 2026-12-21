#!/usr/bin/env python3
"""Build the TRMNL Environment Canada Weather plugin from live ECCC GeoMet data.

Generates:
  - src/settings.yml (all 844 active ECCC stations grouped by province/territory)
  - dist/trmnl-environment-canada.zip (flat archive ready for TRMNL import)
"""

from __future__ import annotations

import collections
import json
import pathlib
import sys
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
DIST_DIR = ROOT / "dist"
ZIP_PATH = DIST_DIR / "trmnl-environment-canada.zip"

ECCC_STATIONS_URL = (
    "https://api.weather.gc.ca/collections/citypageweather-realtime/items"
    "?f=json&skipGeometry=true&limit=1000&properties=identifier,name.en,name.fr"
)

PROVINCE_NAMES: dict[str, str] = {
    "ab": "Alberta",
    "bc": "British Columbia",
    "mb": "Manitoba",
    "nb": "New Brunswick",
    "nl": "Newfoundland and Labrador",
    "ns": "Nova Scotia",
    "nt": "Northwest Territories",
    "nu": "Nunavut",
    "on": "Ontario",
    "pe": "Prince Edward Island",
    "qc": "Quebec",
    "sk": "Saskatchewan",
    "yt": "Yukon",
}

PROVINCE_DEFAULTS: dict[str, str] = {
    "ab": "ab-50",   # Edmonton
    "bc": "bc-74",   # Vancouver
    "mb": "mb-38",   # Winnipeg
    "nb": "nb-29",   # Fredericton
    "nl": "nl-24",   # St. John's
    "ns": "ns-19",   # Halifax
    "nt": "nt-24",   # Yellowknife
    "nu": "nu-21",   # Iqaluit
    "on": "on-143",  # Toronto
    "pe": "pe-5",    # Charlottetown
    "qc": "qc-147",  # Montréal
    "sk": "sk-32",   # Regina
    "yt": "yt-16",   # Whitehorse
}

RECIPE_OVERVIEW = (
    "Display official Canadian weather conditions, multi-day forecasts, and active severe weather alerts "
    "directly from Environment and Climate Change Canada (ECCC) via the MSC GeoMet OGC API (api.weather.gc.ca). "
    "This plugin requires zero external servers, zero API keys, and zero middleware: TRMNL polls ECCC directly "
    "using a single-language dotted property projection that reduces each response from roughly 35 KB to under "
    "8 KB. Choose English or French first, then select any province or territory to reveal only the communities "
    "in that region—covering all 844 active Environment Canada forecast locations from Vancouver Island to St. "
    "John's and the Arctic territories. Responsive Full, Half Horizontal, Half Vertical, and Quadrant layouts "
    "scale cleanly across standard TRMNL and TRMNL (X) e-paper screens. Unofficial community plugin; contains "
    "information licensed under the Open Government Licence — Canada and is not affiliated with or endorsed by "
    "the Government of Canada."
)

# Keep properties minimal & single-language so every live response stays well under 10 KB.
ECCC_PROPERTIES = [
    "name.{{ lang }}",
    "region.{{ lang }}",
    "currentConditions.temperature.value.{{ lang }}",
    "currentConditions.condition.{{ lang }}",
    "currentConditions.iconCode.value",
    "currentConditions.relativeHumidity.value.{{ lang }}",
    "currentConditions.wind.speed.value.{{ lang }}",
    "currentConditions.wind.gust.value.{{ lang }}",
    "currentConditions.wind.direction.value.{{ lang }}",
    "currentConditions.windChill.value.{{ lang }}",
    "currentConditions.pressure.value.{{ lang }}",
    "currentConditions.pressure.tendency.{{ lang }}",
    "currentConditions.timestamp.{{ lang }}",
    "riseSet.sunrise.{{ lang }}",
    "riseSet.sunset.{{ lang }}",
    "warnings.description.{{ lang }}",
    "warnings.type.{{ lang }}",
    "forecastGroup.forecasts.period.textForecastName.{{ lang }}",
    "forecastGroup.forecasts.abbreviatedForecast.textSummary.{{ lang }}",
    "forecastGroup.forecasts.abbreviatedForecast.icon.value",
    "forecastGroup.forecasts.temperatures.temperature.value.{{ lang }}",
    "forecastGroup.forecasts.temperatures.temperature.class.{{ lang }}",
    "forecastGroup.forecasts.textSummary.{{ lang }}",
]


def yaml_quote(value: str) -> str:
    """Safely double-quote a YAML scalar string."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def fetch_stations() -> dict[str, list[tuple[str, str]]]:
    req = urllib.request.Request(
        ECCC_STATIONS_URL,
        headers={"User-Agent": "trmnl-environment-canada-builder/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    by_prov: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for feature in payload.get("features", []):
        cid = feature["id"]
        prov = cid.split("-", 1)[0].lower()
        if prov not in PROVINCE_NAMES:
            continue
        props = feature.get("properties", {})
        name_en = (props.get("name") or {}).get("en", "").strip()
        name_fr = (props.get("name") or {}).get("fr", "").strip()
        # Keep labels readable and free of colons for YAML mapping safety.
        if name_fr and name_fr != name_en:
            label = f"{name_en} / {name_fr}"
        else:
            label = name_en or name_fr or cid
        label = label.replace(":", " -")
        by_prov[prov].append((label, cid))

    for prov in by_prov:
        by_prov[prov].sort(key=lambda item: item[0].casefold())

    return dict(sorted(by_prov.items()))


def build_polling_url(provs: list[str]) -> str:
    # Single-line whitespace-stripped Liquid so TRMNL splits polling_url into exactly one URL.
    case_parts = [f"{{%- assign cid = city_ab -%}}", "{%- case province -%}"]
    for p in provs:
        case_parts.append(f"{{%- when '{p}' -%}}{{%- assign cid = city_{p} -%}}")
    case_parts.append("{%- endcase -%}")
    props_str = ",".join(ECCC_PROPERTIES)
    return (
        "".join(case_parts)
        + "https://api.weather.gc.ca/collections/citypageweather-realtime/items"
        + f"?f=json&skipGeometry=true&identifier={{{{ cid }}}}&properties={props_str}"
    )


def build_settings_yaml(by_prov: dict[str, list[tuple[str, str]]]) -> str:
    provs = list(by_prov.keys())
    polling_url = build_polling_url(provs)

    lines: list[str] = [
        "---",
        "strategy: polling",
        "no_screen_padding: 'no'",
        "dark_mode: 'no'",
        "static_data: ''",
        "polling_verb: get",
        "framework_version: latest",
        f"polling_url: {yaml_quote(polling_url)}",
        "polling_headers: ''",
        "name: Environment Canada Weather",
        "description: Official ECCC forecasts & alerts",
        f"recipe_overview: {yaml_quote(RECIPE_OVERVIEW)}",
        "refresh_interval: 60",
        "custom_fields:",
        "- keyname: bio",
        "  name: About This Plugin",
        "  field_type: author_bio",
        f"  description: {yaml_quote('Unofficial community plugin displaying Canadian weather observations, multi-day forecasts, and active alerts directly from Environment and Climate Change Canada (api.weather.gc.ca). Contains information licensed under the Open Government Licence - Canada and is not affiliated with or endorsed by the Government of Canada. Supports all 844 ECCC communities in English and French with zero external servers.')}",
        "  category: environment,nature",
        "  github_url: https://github.com/RBsSource/trmnl-environment-canada",
        "  email_address: robert.burwood@mac.com",
        "- keyname: lang",
        "  field_type: select",
        "  name: Language / Langue",
        "  description: Choose display and API forecast language (also shrinks payload size).",
        "  default: en",
        "  options:",
        "  - English: en",
        "  - Français: fr",
        "- keyname: province",
        "  field_type: select",
        "  name: Province / Territory",
        "  description: Select a province or territory to show its city dropdown.",
        "  default: ab",
        "  options:",
    ]

    for p in provs:
        # Quote province code so YAML 1.1 (Psych) never parses "on" (Ontario) as boolean true.
        lines.append(f"  - {yaml_quote(PROVINCE_NAMES[p])}: {yaml_quote(p)}")

    lines.append("  conditional_validation:")
    for p in provs:
        lines.append(f"  - when: {yaml_quote(p)}")
        lines.append("    hidden:")
        for other in provs:
            if other != p:
                lines.append(f"    - city_{other}")

    for p in provs:
        items = by_prov[p]
        valid_ids = {cid for _, cid in items}
        default_id = PROVINCE_DEFAULTS.get(p, "")
        if default_id not in valid_ids:
            default_id = items[0][1]
        # Also quote default & station id so YAML 1.1 parsers always keep them as strings.
        lines.extend([
            f"- keyname: city_{p}",
            "  field_type: select",
            f"  name: City ({PROVINCE_NAMES[p]})",
            f"  description: Choose an Environment Canada forecast location in {PROVINCE_NAMES[p]}.",
            "  optional: true",
            f"  default: {yaml_quote(default_id)}",
            "  options:",
        ])
        for label, cid in items:
            lines.append(f"  - {yaml_quote(label)}: {yaml_quote(cid)}")

    lines.extend([
        "- keyname: show_alerts",
        "  field_type: boolean",
        "  name: Show Weather Alerts Banner",
        "  description: Highlight active ECCC warnings, watches, and weather statements.",
        "  default: true",
        "  optional: true",
    ])

    return "\n".join(lines) + "\n"


def build_zip_archive() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    expected_files = [
        "settings.yml",
        "shared.liquid",
        "full.liquid",
        "half_horizontal.liquid",
        "half_vertical.liquid",
        "quadrant.liquid",
    ]
    # Unlink first so macOS APFS updates the file's creation (Birth) timestamp alongside Modified.
    ZIP_PATH.unlink(missing_ok=True)
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in expected_files:
            file_path = SRC_DIR / name
            if not file_path.exists():
                raise FileNotFoundError(f"Missing required plugin file: {file_path}")
            zf.write(file_path, arcname=name)


def main() -> int:
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Fetching ECCC stations from {ECCC_STATIONS_URL} ...")
    by_prov = fetch_stations()
    total = sum(len(v) for v in by_prov.values())
    print(f"Fetched {total} stations across {len(by_prov)} provinces/territories.")

    settings_yaml = build_settings_yaml(by_prov)
    settings_path = SRC_DIR / "settings.yml"
    settings_path.write_text(settings_yaml, encoding="utf-8")
    print(f"Wrote {settings_path} ({settings_path.stat().st_size} bytes).")

    build_zip_archive()
    print(f"Wrote {ZIP_PATH} ({ZIP_PATH.stat().st_size} bytes).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
