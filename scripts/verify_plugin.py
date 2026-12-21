#!/usr/bin/env python3
"""Verify TRMNL Environment Canada plugin against CHEF lint rules and live ECCC GeoMet API."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import urllib.request
import zipfile
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
ZIP_PATH = ROOT / "dist" / "trmnl-environment-canada.zip"

REQUIRED_FILES = [
    "settings.yml",
    "shared.liquid",
    "full.liquid",
    "half_horizontal.liquid",
    "half_vertical.liquid",
    "quadrant.liquid",
]
VIEW_FILES = ["full.liquid", "half_horizontal.liquid", "half_vertical.liquid", "quadrant.liquid"]
MAX_UPLOAD_BYTES = 100 * 1024
ALLOWED_FILTERS = {
    "abs", "append", "at_least", "at_most", "capitalize", "ceil", "compact",
    "concat", "date", "default", "divided_by", "downcase", "escape", "escape_once",
    "first", "floor", "join", "last", "lstrip", "map", "minus", "modulo",
    "newline_to_br", "plus", "prepend", "remove", "remove_first", "remove_last",
    "replace", "replace_first", "replace_last", "reverse", "round", "rstrip",
    "size", "slice", "sort", "sort_natural", "split", "strip", "strip_html",
    "strip_newlines", "sum", "times", "truncate", "truncatewords", "uniq",
    "upcase", "url_decode", "url_encode", "where",
}
FRAMEWORK_CLASSES_URL = (
    "https://raw.githubusercontent.com/usetrmnl/trmnlp/main/db/data/framework_classes.yml"
)
FORM_FIELDS_URL = (
    "https://raw.githubusercontent.com/usetrmnl/trmnlp/main/db/data/form_fields.yml"
)
CATEGORIES_URL = "https://trmnl.com/api/categories"


def load_yaml_via_psych(content: str):
    """Parse YAML using Ruby's stdlib Psych — the same parser TRMNL uses."""
    proc = subprocess.run(
        ["ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(YAML.safe_load(STDIN.read))"],
        input=content,
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(proc.stdout)


def fetch_yaml(url: str):
    with urllib.request.urlopen(url, timeout=20) as resp:
        return load_yaml_via_psych(resp.read().decode("utf-8"))


class LayoutParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, set[str]]] = []
        self.nested_layouts = 0
        self.title_bar_in_layout = 0
        self.inline_style_decls = 0
        self.classes: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls_list = set((attr_map.get("class") or "").split())
        self.classes.update(cls_list)

        style = attr_map.get("style") or ""
        if style:
            decls = [d.strip() for d in style.split(";") if d.strip() and ":" in d]
            self.inline_style_decls += len(decls)

        in_layout = any("layout" in c for _, c in self.stack)
        if "layout" in cls_list and in_layout:
            self.nested_layouts += 1
        if "title_bar" in cls_list and in_layout:
            self.title_bar_in_layout += 1

        if tag not in {"img", "br", "hr", "input", "meta", "link"}:
            self.stack.append((tag, cls_list))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.stack = self.stack[:i]
                break


def simulate_polling_url(template: str, values: dict[str, str]) -> str:
    """Evaluate the plugin's exact Liquid polling_url pattern."""
    m = re.match(r"^(.*?)(https://.*)$", template, re.DOTALL)
    if not m:
        raise ValueError("polling_url does not match expected prefix + https:// URL")
    prefix, url_part = m.group(1), m.group(2)

    prov = values["province"]
    cid = values.get(f"city_{prov}", values.get("city_ab", ""))
    if f"when '{prov}'" not in prefix or f"city_{prov}" not in prefix:
        raise ValueError(f"province '{prov}' missing from polling_url case statement")

    resolved = url_part.replace("{{ cid }}", cid).replace("{{ lang }}", values["lang"])
    if "{{" in resolved or "}}" in resolved or "{%" in resolved or "%}" in resolved:
        raise ValueError(f"unresolved Liquid left in URL: {resolved}")
    return resolved


def check_liquid_balance(name: str, text: str) -> list[str]:
    errs: list[str] = []
    tags = re.findall(r"\{%-?\s*([a-zA-Z_]+)\b", text)
    for open_tag, close_tag in [("if", "endif"), ("for", "endfor"), ("case", "endcase")]:
        opens = tags.count(open_tag)
        closes = tags.count(close_tag)
        if opens != closes:
            errs.append(f"{name}: unbalanced {open_tag}/{close_tag} ({opens} vs {closes})")
    return errs


def check_filters(name: str, text: str) -> list[str]:
    errs: list[str] = []
    for expr in re.findall(r"\{\{-?\s*(.*?)\s*-?\}\}", text, re.DOTALL):
        # Skip literal strings when finding pipe filters
        cleaned = re.sub(r"'[^']*'|\"[^\"]*\"", "", expr)
        for part in cleaned.split("|")[1:]:
            fname = part.strip().split(":", 1)[0].strip()
            if fname and fname not in ALLOWED_FILTERS:
                errs.append(f"{name}: unknown Liquid filter '{fname}'")
    return errs


def main() -> int:
    errors: list[str] = []

    print("1. Checking file sizes and existence...")
    for name in REQUIRED_FILES:
        path = SRC_DIR / name
        if not path.exists():
            errors.append(f"Missing src/{name}")
            continue
        size = path.stat().st_size
        print(f"   src/{name}: {size} bytes")
        if size > MAX_UPLOAD_BYTES:
            errors.append(f"src/{name} exceeds 100 KB ({size} bytes)")

    print("2. Loading upstream TRMNL schemas (framework_classes.yml & form_fields.yml)...")
    classes_data = fetch_yaml(FRAMEWORK_CLASSES_URL)
    latest_ver = sorted(
        classes_data.keys(),
        key=lambda v: tuple(int(x) for x in str(v).split(".")),
    )[-1]
    valid_framework_classes = set(classes_data[latest_ver])
    form_schema = fetch_yaml(FORM_FIELDS_URL)
    valid_field_types = set(form_schema["field_types"])
    required_keys = form_schema["required_keys"]
    print(f"   Latest framework classes: v{latest_ver} ({len(valid_framework_classes)} classes)")

    print("3. Validating src/settings.yml against CHEF rules...")
    settings = load_yaml_via_psych((SRC_DIR / "settings.yml").read_text(encoding="utf-8"))
    name = settings.get("name", "")
    desc = settings.get("description", "")
    overview = settings.get("recipe_overview", "")
    if not name or len(name) > 50 or name[0] != name[0].upper():
        errors.append(f"Invalid title '{name}' (len={len(name)})")
    if len(desc) > 35:
        errors.append(f"Description exceeds 35 chars: '{desc}' (len={len(desc)})")
    overview_words = len(overview.split())
    if overview_words < 100:
        errors.append(f"recipe_overview has {overview_words} words (< 100)")
    print(f"   name='{name}' ({len(name)}/50), desc='{desc}' ({len(desc)}/35), overview={overview_words} words")

    fields = settings.get("custom_fields", [])
    field_map = {f["keyname"]: f for f in fields if isinstance(f, dict) and "keyname" in f}
    total_cities = 0
    for f in fields:
        for rk in required_keys:
            if rk not in f:
                errors.append(f"custom_field missing '{rk}': {f}")
        ft = f.get("field_type")
        if ft not in valid_field_types:
            errors.append(f"Unknown field_type '{ft}' on '{f.get('keyname')}'")
        if ft == "author_bio":
            if not any(f.get(k) for k in ("email_address", "github_url", "learn_more_url")):
                errors.append("author_bio missing contact method")
            with urllib.request.urlopen(CATEGORIES_URL, timeout=20) as resp:
                approved_cats = set(json.loads(resp.read().decode("utf-8")).get("data", []))
            cat_list = [c.strip() for c in str(f.get("category", "")).split(",") if c.strip()]
            if len(cat_list) > 2:
                errors.append(f"author_bio has {len(cat_list)} categories (max 2): {cat_list}")
            bad_cats = [c for c in cat_list if c not in approved_cats]
            if bad_cats:
                errors.append(f"author_bio has non-approved categories: {bad_cats}")
            print(f"   author_bio categories verified against {CATEGORIES_URL}: {cat_list}")
        if ft == "select":
            opts = f.get("options", [])
            vals = set()
            for opt in opts:
                if isinstance(opt, str):
                    if re.match(r"^[^:]+:\s+\S", opt):
                        errors.append(f"SelectOptionsSplitLabelAndValue on '{f['keyname']}': {opt}")
                    vals.add(opt.lower())
                elif isinstance(opt, dict):
                    vals.add(str(next(iter(opt.values()))).lower())
            if vals in ({"no", "yes"}, {"false", "true"}):
                errors.append(f"YesNoSelectsAreBoolean on '{f['keyname']}'")
            if f["keyname"].startswith("city_"):
                total_cities += len(opts)
                if not f.get("optional"):
                    errors.append(f"Conditional field '{f['keyname']}' should have optional: true")

    if len([k for k in field_map if k.startswith("city_")]) != 13:
        errors.append("Expected 13 province/territory city_<prov> dropdowns")
    print(f"   Custom fields validated: {len(fields)} fields, 13 provinces, {total_cities} cities.")

    # Check every custom field (except bio) is used in polling_url or markup
    all_markup = "\n".join((SRC_DIR / n).read_text(encoding="utf-8") for n in ["shared.liquid"] + VIEW_FILES)
    searchable = settings.get("polling_url", "") + " " + all_markup
    for k in field_map:
        if k == "bio":
            continue
        if k not in searchable:
            errors.append(f"Unused custom field: '{k}'")

    print("4. Validating conditional_validation consistency...")
    prov_field = field_map["province"]
    all_city_keys = {f"city_{next(iter(o.values()))}" for o in prov_field["options"]}
    for rule in prov_field.get("conditional_validation", []):
        when = rule["when"]
        hidden = set(rule.get("hidden", []))
        expected_hidden = all_city_keys - {f"city_{when}"}
        if hidden != expected_hidden:
            errors.append(f"conditional_validation mismatch for '{when}': {hidden ^ expected_hidden}")
    print("   All 13 conditional_validation rules verified.")

    print("5. Validating Liquid templates against CHEF rules...")
    if re.search(r"\bcustom_field_values\b", all_markup):
        errors.append("Misspelled custom_field_values found in markup")
    if re.search(r"\b(view(--|__)(full|half_horizontal|half_vertical|quadrant))\b", all_markup):
        errors.append("NoSizeClasses violation in markup")

    family_pat = re.compile(r"^(?:value|label|title|description|text|content)--")
    total_inline_styles = 0
    for name in ["shared.liquid"] + VIEW_FILES:
        text = (SRC_DIR / name).read_text(encoding="utf-8")
        errors.extend(check_liquid_balance(name, text))
        errors.extend(check_filters(name, text))
        if name in VIEW_FILES:
            if len(text.strip()) < 10:
                errors.append(f"{name}: layout empty")
            # Strip Liquid tags/output preserving HTML structure
            stripped = re.sub(r"\{\{.*?\}\}", "X", text, flags=re.DOTALL)
            stripped = re.sub(r"\{%.*?%\}", "", stripped, flags=re.DOTALL)
            parser = LayoutParser()
            parser.feed(stripped)
            if parser.nested_layouts:
                errors.append(f"{name}: nested .layout detected ({parser.nested_layouts})")
            if parser.title_bar_in_layout:
                errors.append(f"{name}: .title_bar inside .layout detected")
            total_inline_styles += parser.inline_style_decls
            for cls in sorted(parser.classes):
                base = cls.split(":")[-1]
                if family_pat.match(base) and base not in valid_framework_classes:
                    errors.append(f"{name}: invalid Framework class '{cls}' (base '{base}')")
            # Check small gray text without 1bit:
            for tag_m in re.finditer(r'class="([^"]+)"', stripped):
                cset = tag_m.group(1).split()
                small = any(re.match(r"^(?:label|text|description)--x?small$", c) for c in cset)
                gray = any(re.match(r"^(?:text--gray(?:-\d+)?|label--gray)$", c) for c in cset)
                onebit = any(c.startswith("1bit:") for c in cset)
                if small and gray and not onebit:
                    errors.append(f"{name}: small gray text without 1bit: class: {tag_m.group(1)}")

    if total_inline_styles > 6:
        errors.append(f"LimitedInlineStyles exceeded: {total_inline_styles} > 6")
    print(f"   Liquid templates verified (inline style declarations: {total_inline_styles}/6).")

    print("6. Testing polling_url interpolation & live ECCC GeoMet fetches...")
    test_cases = [
        {"lang": "en", "province": "ab", "city_ab": "ab-50"},  # Edmonton EN
        {"lang": "fr", "province": "qc", "city_qc": "qc-147"}, # Montréal FR
        {"lang": "en", "province": "ns", "city_ns": "ns-43"},  # North Mountain (often has statements)
        {"lang": "en", "province": "on", "city_on": "on-143"}, # Toronto EN
        {"lang": "en", "province": "bc", "city_bc": "bc-74"},  # Vancouver EN
        {"lang": "en", "province": "pe", "city_pe": "pe-5"},   # Charlottetown EN
    ]
    polling_tpl = settings["polling_url"]
    if "\n" in polling_tpl or "\r" in polling_tpl:
        errors.append("polling_url contains newline characters")
    for tc in test_cases:
        url = simulate_polling_url(polling_tpl, tc)
        req = urllib.request.Request(url, headers={"User-Agent": "trmnl-envcan-verifier/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            status = resp.status
        data = json.loads(raw.decode("utf-8"))
        matched = data.get("numberMatched", 0)
        if status != 200 or matched != 1:
            errors.append(f"Live test {tc} failed: status={status}, matched={matched}")
            continue
        props = data["features"][0]["properties"]
        lang = tc["lang"]
        city = (props.get("name") or {}).get(lang)
        temp = (((props.get("currentConditions") or {}).get("temperature") or {}).get("value") or {}).get(lang)
        fc = (props.get("forecastGroup") or {}).get("forecasts") or []
        t_shape = None
        if fc:
            t_node = (fc[0].get("temperatures") or {}).get("temperature")
            t_shape = type(t_node).__name__
        w_node = props.get("warnings")
        print(
            f"   OK {tc['province'].upper()}/{tc['city_' + tc['province']]} ({lang}): "
            f"{city} {temp}°C | {len(raw)} bytes | forecasts={len(fc)} (temp_shape={t_shape}) | "
            f"warnings={type(w_node).__name__}"
        )
        if len(raw) > 10 * 1024:
            errors.append(f"Payload > 10 KB for {tc}: {len(raw)} bytes")

    print("7. Verifying dist zip archive...")
    with zipfile.ZipFile(ZIP_PATH, "r") as zf:
        names = zf.namelist()
        print(f"   {ZIP_PATH.name} ({ZIP_PATH.stat().st_size} bytes): {names}")
        if sorted(names) != sorted(REQUIRED_FILES):
            errors.append(f"Zip contents mismatch: {names} vs {REQUIRED_FILES}")

    if errors:
        print("\nFAILED with errors:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print("\nALL CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
