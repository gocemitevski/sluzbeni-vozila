#!/usr/bin/env python3
"""Build a fresh DKSK merge from the normalized tidy CSV.

The script always starts from the normalized source export
(``analiza-za-sluzbeni-vozila-tidy.csv``), not from the previously merged
``data.csv``.  That makes it safe to re-run whenever the DKSK registry
changes: old DKSK fills are not mistaken for original source values.

Rows are matched by normalized registration plate. Brand, model, and year are
filled only when:
  * the plate matches exactly after normalization,
  * the DKSK make maps to a known brand/model,
  * the DKSK institution is not clearly unrelated,
  * existing source brand/model/year values do not conflict with DKSK.

Conflicts and unmatched rows are written to dksk-merge-report.csv and
dksk-merge-report.md. Use --apply to write the merge output (default:
data.csv). Run flag_dksk_conflicts.py afterwards to add the ``dksk_*``
columns used by the app, or use refresh_dksk.py to run the full refresh.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
APP_DIR = SCRIPT_DIR.parent
WORKSPACE = APP_DIR
SOURCE_DIR = APP_DIR / "source-data"
BASE_CSV = SOURCE_DIR / "analiza-za-sluzbeni-vozila-tidy.csv"
APP_CSV = APP_DIR / "data.csv"
DKSK_CSV = SOURCE_DIR / "dksk-vehicles.csv"
REPORT_CSV = WORKSPACE / "dksk-merge-report.csv"
REPORT_MD = WORKSPACE / "dksk-merge-report.md"

CYRILLIC_TO_LATIN = str.maketrans({
    "А": "A", "Б": "B", "В": "V", "Г": "G", "Д": "D", "Ѓ": "G",
    "Е": "E", "Ж": "Z", "З": "Z", "Ѕ": "S", "И": "I", "Ј": "J",
    "К": "K", "Л": "L", "Љ": "L", "М": "M", "Н": "N", "Њ": "N",
    "О": "O", "П": "P", "Р": "R", "С": "S", "Т": "T", "Ќ": "K",
    "У": "U", "Ф": "F", "Х": "H", "Ц": "C", "Ч": "C", "Џ": "D",
    "Ш": "S",
    "а": "A", "б": "B", "в": "V", "г": "G", "д": "D", "ѓ": "G",
    "е": "E", "ж": "Z", "з": "Z", "ѕ": "S", "и": "I", "ј": "J",
    "к": "K", "л": "L", "љ": "L", "м": "M", "н": "N", "њ": "N",
    "о": "O", "п": "P", "р": "R", "с": "S", "т": "T", "ќ": "K",
    "у": "U", "ф": "F", "х": "H", "ц": "C", "ч": "C", "џ": "D",
    "ш": "S",
})

# Canonical brand/model for every make value that appears on a matched plate.
MAKE_MAP = {
    "Форд Фиеста": ("Ford", "Fiesta"),
    "PEUGEOT 208 2017": ("Peugeot", "208"),
    "FIAT PUNTO 55S": ("Fiat", "Punto 55S"),
    "CHEVROLET SPARK": ("Chevrolet", "Spark"),
    "SEAT CORDOBA": ("Seat", "Cordoba"),
    "Фиат Линеа": ("Fiat", "Linea"),
    "VOLKSWAGEN PASSAT 2.0 TDI": ("Volkswagen", "Passat 2.0 TDI"),
    "Лада Нива": ("Lada", "Niva"),
    "FIAT LINEA": ("Fiat", "Linea"),
    "Пежо 301": ("Peugeot", "301"),
    "Kia": ("Kia", ""),
    "DACIA DUSTER 2017": ("Dacia", "Duster"),
    "Fiat linea": ("Fiat", "Linea"),
    "Опел Астра": ("Opel", "Astra"),
    "Шкода Октавија": ("Škoda", "Octavia"),
    "DACIA DUSTER 2013": ("Dacia", "Duster"),
    "Фолксваген Поло": ("Volkswagen", "Polo"),
    "Волво ФМ 300 скенер": ("Volvo", "FM 300"),
    "GOLF 4 TDI": ("Volkswagen", "Golf IV TDI"),
    "FORD": ("Ford", ""),
    "Fiat doblo": ("Fiat", "Doblo"),
    "VW": ("Volkswagen", ""),
    "Лада Нива1.7": ("Lada", "Niva 1.7"),
    "Југо 45": ("Zastava", "45"),
    "Шкода Октавиа": ("Škoda", "Octavia"),
    "Шкода Фелиција": ("Škoda", "Felicia"),
    "FORD FIESTA 2006": ("Ford", "Fiesta"),
    "ФОРД МОНДЕО": ("Ford", "Mondeo"),
    "ОПЕЛ ИНСИГНИА": ("Opel", "Insignia"),
    "DACIA DUSTER 4X4 dci": ("Dacia", "Duster 4x4 dci"),
    "SKODA RAPID": ("Škoda", "Rapid"),
    "Цитроен Ксара": ("Citroen", "Xsara"),
    "Цитроен": ("Citroen", ""),
    "Мопед Benlli": ("Benelli", ""),
    "Голф 4 1.9": ("Volkswagen", "Golf IV 1.9"),
    "Audi A4": ("Audi", "A4"),
    "Peugeot 3008": ("Peugeot", "3008"),
    "Пежо 607": ("Peugeot", "607"),
    "Ауди А4": ("Audi", "A4"),
    "Пежо 206": ("Peugeot", "206"),
    "AUDI А4 2005": ("Audi", "A4"),
    "PEUGEOT 508 2017": ("Peugeot", "508"),
    "VOLKSWAGEN CADDY 2010": ("Volkswagen", "Caddy"),
    "CHEVROLET SPARK 2013": ("Chevrolet", "Spark"),
    "PEUGEOT": ("Peugeot", ""),
    "PEUGEOT 208": ("Peugeot", "208"),
    "Peugeot 206": ("Peugeot", "206"),
    "PEUGEOT 207": ("Peugeot", "207"),
    "DACIA DUSTER 2015": ("Dacia", "Duster"),
    "Skoda Superb": ("Škoda", "Superb"),
    "PEUGEOT 301": ("Peugeot", "301"),
    "SKODA OKTAVIA": ("Škoda", "Octavia"),
    "Фиат Панда 1.2": ("Fiat", "Panda 1.2"),
    "DAEWOО": ("Daewoo", ""),
    "RENAULT": ("Renault", ""),
    "FORD MONDEO": ("Ford", "Mondeo"),
    "Волцфаген ПОЛО": ("Volkswagen", "Polo"),
    "Фолцфаген ПОЛО": ("Volkswagen", "Polo"),
    "Цитроен Саксо": ("Citroen", "Saxo"),
    "Фолцфаген Пасат": ("Volkswagen", "Passat"),
    "Пежо 106": ("Peugeot", "106"),
    "YUGO 45": ("Zastava", "45"),
    "Ауди A6": ("Audi", "A6"),
    "Даеву Тико": ("Daewoo", "Tico"),
    "MAZDA TRIBUTE": ("Mazda", "Tribute"),
    "skoda Rapid": ("Škoda", "Rapid"),
    "Мерцедес БЕНЗ Е200 ЦДИ": ("Mercedes-Benz", "E200 CDI"),
    "Опел Антара": ("Opel", "Antara"),
    "Хонда ЦРВ": ("Honda", "CR-V"),
    "Хонда Цивик": ("Honda", "Civic"),
    "Голф 4 1.4": ("Volkswagen", "Golf IV 1.4"),
    "Мерцедес ренген-комбе": ("Mercedes-Benz", "X-ray van"),
    "Пежо 3008": ("Peugeot", "3008"),
    "Пежо Боксер": ("Peugeot", "Boxer"),
    "Мерцедес бенз": ("Mercedes-Benz", ""),
    "Волксваген Траспортер": ("Volkswagen", "Transporter"),
    "JEEP GRAND CHEROKEE": ("Jeep", "Grand Cherokee"),
    "Opel Astra GCC": ("Opel", "Astra GCC"),
    "BMW 520d": ("BMW", "520d"),
    "Мазда 6": ("Mazda", "6"),
    "Пежо Конфорд": ("Peugeot", "Konford"),
    "HYNDAY I 30": ("Hyundai", "i30"),
    "RENAULT MEGANE SCENIC": ("Renault", "Megane Scenic"),
    "TOJOTA YARIS": ("Toyota", "Yaris"),
    "VOLKSWAGEN PASSAT": ("Volkswagen", "Passat"),
    "Мазда 3": ("Mazda", "3"),
    "Волксваген Туран": ("Volkswagen", "Touran"),
    "Опел Комбо": ("Opel", "Combo"),
}

MAKE_MAP_CI = {key.casefold(): value for key, value in MAKE_MAP.items()}


def lookup_make(make: str):
    """Return (brand, model) for a DKSK make, allowing casing changes."""
    key = clean(make)
    return MAKE_MAP.get(key) or MAKE_MAP_CI.get(key.casefold())


# Known abbreviations where the registry uses a shorter institution name.
INSTITUTION_ALIASES = {
    "РЕК-Осломеј": "АД ЕЛЕКТРАНИ НА РЕПУБЛИКА СЕВЕРНА МАКЕДОНИЈА ВО ДРЖАВНА СОПСТВЕНОСТ (ПОДРУЖНИЦА РЕК ОСЛОМЕЈ ОСЛОМЕЈ)",
    "АД ЕСМ - ХЕС МАВРОВО": "АД ЕЛЕКТРАНИ НА РЕПУБЛИКА СЕВЕРНА МАКЕДОНИЈА ВО ДРЖАВНА СОПСТВЕНОСТ (ПОДРУЖНИЦА МАВРОВО)",
    "Дирекција за ТИРЗ": "ДИРЕКЦИЈА ЗА ТЕХНОЛОШКО ИНДУСТРИСКИ РАЗВОЈНИ ЗОНИ",
}

INSTITUTION_STOPWORDS = set(
    "НА ЗА И ОД ВО СО ДО ПО РСМ РЕПУБЛИКА СЕВЕРНА МАКЕДОНИЈА".split()
)

ROMAN_TO_ARABIC = {
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5",
    "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10",
}


def clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def normalize_plate(value: str) -> str:
    text = (value or "").upper().translate(CYRILLIC_TO_LATIN)
    return re.sub(r"[^A-Z0-9]", "", text)


def plate_tokens(value: str) -> list[str]:
    tokens = []
    for part in re.split(r"[,;/()]", value or ""):
        token = normalize_plate(part)
        if len(token) >= 5:
            tokens.append(token)
    return tokens


def strip_accents(value: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", value or "")
        if not unicodedata.combining(char)
    )


def normalize_brand(value: str) -> str:
    text = strip_accents(clean(value).lower()).replace("-", " ")
    text = re.sub(r"\s+", " ", text)
    aliases = {
        "vw": "volkswagen",
        "mercedes": "mercedes benz",
        "mercedes-benz": "mercedes benz",
        "skoda": "skoda",
        "citroen": "citroen",
    }
    return aliases.get(text, text)


def normalize_model(value: str) -> str:
    text = strip_accents(clean(value).lower())
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return " ".join(ROMAN_TO_ARABIC.get(token, token) for token in text.split())


def model_compatible(existing: str, incoming: str) -> bool:
    if not existing or not incoming:
        return True
    a, b = normalize_model(existing), normalize_model(incoming)
    if a == b or a in b or b in a:
        return True
    tokens_a, tokens_b = set(a.split()), set(b.split())
    return bool(tokens_a and tokens_b and (tokens_a <= tokens_b or tokens_b <= tokens_a))


def parse_year(value: str) -> str:
    match = re.search(r"(19\d{2}|20\d{2})", value or "")
    if not match:
        return ""
    year = int(match.group(1))
    return str(year) if 1900 <= year <= 2027 else ""


def institution_tokens(value: str) -> set[str]:
    text = strip_accents(clean(value).upper())
    text = re.sub(r"[^A-ZА-Я0-9 ]", " ", text)
    return {
        token
        for token in text.split()
        if token not in INSTITUTION_STOPWORDS and len(token) > 1
    }


def institution_similarity(app_subject: str, dksk_institution: str) -> float:
    dksk_institution = INSTITUTION_ALIASES.get(dksk_institution, dksk_institution)
    a, b = institution_tokens(app_subject), institution_tokens(dksk_institution)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def is_plate_like(plate: str) -> bool:
    normalized = normalize_plate(plate)
    return bool(normalized) and len(normalized) >= 5 and bool(re.search(r"\d", normalized))


def load_dksk(path: Path) -> dict[str, list[dict[str, str]]]:
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline="")))
    by_plate: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        for token in plate_tokens(row["plate"]):
            by_plate[token].append(row)
    return by_plate


def dksk_values(candidates: list[dict[str, str]]) -> set[tuple[str, str, str]]:
    values = set()
    for row in candidates:
        make = clean(row["make"])
        mapped = lookup_make(make)
        if mapped is None:
            raise KeyError(f"Unmapped make: {make}")
        brand, model = mapped
        values.add((brand, model, parse_year(row["year"])))
    return values


def best_candidate(subject: str, candidates: list[dict[str, str]]) -> dict[str, str]:
    """Choose the candidate whose institution best matches the app subject."""
    return max(
        candidates,
        key=lambda candidate: (
            institution_similarity(subject, clean(candidate["institution"])),
            clean(candidate["institution"]),
            clean(candidate["make"]),
            clean(candidate["year"]),
        ),
    )


def merge(app_rows: list[dict[str, str]], dksk_by_plate: dict[str, list[dict[str, str]]]):
    report = []
    stats = Counter()
    filled = []
    conflicts = []
    institution_mismatches = []
    unmapped = []

    for row in app_rows:
        source_row = row["source_row"]
        plate = clean(row["plate"])
        status = ""
        reason = ""
        fields_filled = ""
        new_brand = new_model = new_year = ""
        dksk_make = dksk_year = dksk_institution = ""
        similarity = ""

        if not is_plate_like(plate):
            stats["no_plate"] += 1
            status = "no_plate"
            reason = "No usable registration plate"
        else:
            candidates = dksk_by_plate.get(normalize_plate(plate))
            if not candidates:
                stats["plate_not_found"] += 1
                status = "plate_not_found"
                reason = "Plate not found in DKSK registry"
            else:
                best = best_candidate(row["subject"], candidates)
                ranked_candidates = [best] + [candidate for candidate in candidates if candidate is not best]
                dksk_make = clean(best["make"])
                dksk_year = clean(best["year"])
                dksk_institution = clean(best["institution"])
                similarity = f"{institution_similarity(row['subject'], dksk_institution):.2f}"

                try:
                    values = dksk_values(candidates)
                except KeyError as error:
                    stats["unmapped_make"] += 1
                    status = "unmapped_make"
                    missing = sorted({
                        clean(candidate["make"])
                        for candidate in candidates
                        if lookup_make(candidate["make"]) is None
                    })
                    reason = f"Unmapped DKSK make: {', '.join(missing)}" if missing else str(error)
                    unmapped.append((row, ranked_candidates, missing))
                    values = set()

                if values:
                    if len(values) > 1:
                        stats["ambiguous"] += 1
                        status = "ambiguous"
                        reason = "Multiple conflicting DKSK values for this plate"
                    else:
                        brand, model, year = next(iter(values))
                        reasons = []
                        if row["brand"] and normalize_brand(row["brand"]) != normalize_brand(brand):
                            reasons.append(f"brand {row['brand']} != {brand}")
                        if row["model"] and model and not model_compatible(row["model"], model):
                            reasons.append(f"model {row['model']} != {model}")
                        if row["year"] and year and clean(row["year"]) != year:
                            reasons.append(f"year {row['year']} != {year}")

                        if float(similarity) < 0.30:
                            stats["institution_mismatch"] += 1
                            status = "institution_mismatch"
                            reason = "DKSK institution is clearly unrelated"
                            institution_mismatches.append((row, ranked_candidates, similarity))
                        elif reasons:
                            stats["conflict"] += 1
                            status = "conflict"
                            reason = "; ".join(reasons)
                            conflicts.append((row, ranked_candidates, reason, similarity))
                        else:
                            changed = []
                            if not row["brand"] and brand:
                                row["brand"] = brand
                                changed.append("brand")
                            if not row["model"] and model:
                                row["model"] = model
                                changed.append("model")
                            if not row["year"] and year:
                                row["year"] = year
                                changed.append("year")

                            if changed:
                                stats["filled"] += 1
                                status = "filled"
                                fields_filled = ",".join(changed)
                                new_brand, new_model, new_year = brand, model, year
                                note = ""
                                if float(similarity) < 0.50:
                                    note = f"institution similarity {similarity}"
                                    stats["filled_institution_note"] += 1
                                filled.append((row, changed, brand, model, year, note))
                            else:
                                stats["no_fill_needed"] += 1
                                status = "no_fill_needed"
                                reason = "Existing data already complete and compatible"

        report.append({
            "source_row": source_row,
            "plate": plate,
            "status": status,
            "app_brand_before": row.get("_brand_before", ""),
            "app_model_before": row.get("_model_before", ""),
            "app_year_before": row.get("_year_before", ""),
            "dksk_make": dksk_make,
            "dksk_year": dksk_year,
            "dksk_institution": dksk_institution,
            "institution_similarity": similarity,
            "fields_filled": fields_filled,
            "new_brand": new_brand,
            "new_model": new_model,
            "new_year": new_year,
            "reason": reason,
        })

    return report, stats, filled, conflicts, institution_mismatches, unmapped


def write_report_csv(path: Path, report: list[dict[str, str]]) -> None:
    fields = [
        "source_row", "plate", "status",
        "app_brand_before", "app_model_before", "app_year_before",
        "dksk_make", "dksk_year", "dksk_institution", "institution_similarity",
        "fields_filled", "new_brand", "new_model", "new_year", "reason",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(report)


def markdown_table(rows: list[list[str]], headers: list[str]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |")
    return "\n".join(lines)


def write_report_md(
    path: Path,
    stats: Counter,
    filled: list,
    conflicts: list,
    institution_mismatches: list,
    unmapped: list,
    *,
    base_target: str,
    dksk_target: str,
    output_target: str,
    written: bool,
) -> None:
    lines = [
        "# DKSK merge report",
        "",
        f"Base: `{base_target}`",
        f"DKSK: `{dksk_target}`",
        f"Target: `{output_target}`{' (not written)' if not written else ''}",
        "",
        "## Summary",
        "",
        f"- Rows filled: {stats['filled']}",
        f"- Conflicts skipped: {stats['conflict']}",
        f"- Institution mismatches skipped: {stats['institution_mismatch']}",
        f"- Rows with no usable plate: {stats['no_plate']}",
        f"- Plates not found in DKSK: {stats['plate_not_found']}",
        f"- Matched rows with no fill needed: {stats['no_fill_needed']}",
        f"- Ambiguous plate matches: {stats['ambiguous']}",
        f"- Unmapped DKSK makes: {stats['unmapped_make']}",
        "",
        "Field counts for filled rows:",
    ]
    field_counts = Counter(field for _, fields, *_ in filled for field in fields)
    for field in ("brand", "model", "year"):
        lines.append(f"- {field}: {field_counts[field]}")
    lines.append(f"- Filled rows with institution similarity below 0.50: {stats['filled_institution_note']}")
    lines += [
        "",
        "## Conflicts",
        "",
        "These rows were not updated because the existing vehicle data conflicts with DKSK.",
        "",
    ]
    if conflicts:
        lines.append(markdown_table(
            [
                [
                    row["source_row"], row["plate"],
                    row["brand"], row["model"], row["year"],
                    clean(candidates[0]["make"]), clean(candidates[0]["year"]),
                    reason,
                ]
                for row, candidates, reason, _ in conflicts
            ],
            ["source_row", "plate", "app brand", "app model", "app year", "DKSK make", "DKSK year", "reason"],
        ))
    else:
        lines.append("None.")

    lines += [
        "",
        "## Institution mismatches",
        "",
        "These plate matches were rejected because the DKSK institution is clearly unrelated.",
        "",
    ]
    if institution_mismatches:
        lines.append(markdown_table(
            [
                [
                    row["source_row"], row["plate"], row["subject"],
                    clean(candidates[0]["institution"]),
                    clean(candidates[0]["make"]), clean(candidates[0]["year"]),
                    similarity,
                ]
                for row, candidates, similarity in institution_mismatches
            ],
            ["source_row", "plate", "app subject", "DKSK institution", "DKSK make", "DKSK year", "similarity"],
        ))
    else:
        lines.append("None.")

    lines += [
        "",
        "## Unmapped DKSK makes",
        "",
        "Add these make values to `MAKE_MAP` in `merge_dksk_vehicles.py`, then rerun the refresh.",
        "",
    ]
    if unmapped:
        lines.append(markdown_table(
            [
                [
                    row["source_row"], row["plate"], row["subject"],
                    ", ".join(makes) or clean(candidates[0]["make"]),
                ]
                for row, candidates, makes in unmapped
            ],
            ["source_row", "plate", "app subject", "DKSK make"],
        ))
    else:
        lines.append("None.")

    lines += [
        "",
        "## Notes",
        "",
        "- Rows with no usable plate include blank plates and placeholders such as `сите возила`.",
        "- Plate-not-found rows have no exact normalized match in the DKSK registry.",
        "- The full row-level audit is in `dksk-merge-report.csv`.",
        "- This report is rebuilt from the normalized tidy CSV, so a fresh DKSK export can be cross-referenced safely.",
        "- Run `flag_dksk_conflicts.py` after writing the merge to add the `dksk_*` metadata used by the app.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(WORKSPACE))
    except ValueError:
        return str(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base",
        type=Path,
        default=BASE_CSV,
        help="Normalized tidy CSV to start from (default: source-data/analiza-za-sluzbeni-vozila-tidy.csv)",
    )
    parser.add_argument(
        "--dksk",
        type=Path,
        default=DKSK_CSV,
        help="DKSK scrape CSV (default: source-data/dksk-vehicles.csv)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=APP_CSV,
        help="Merge output path (default: data.csv)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the merge output; without this option only reports are written",
    )
    parser.add_argument(
        "--report-target",
        default=None,
        help="Path label shown in the Markdown report (default: the output path)",
    )
    args = parser.parse_args()

    if not args.base.exists():
        raise SystemExit(f"Missing base CSV: {args.base}")
    if not args.dksk.exists():
        raise SystemExit(f"Missing DKSK CSV: {args.dksk}")

    with args.base.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        app_rows = list(reader)

    dksk_fields = [field for field in fieldnames if field.startswith("dksk_")]
    if dksk_fields:
        raise SystemExit(
            "The base CSV already contains DKSK metadata. "
            "Start from source-data/analiza-za-sluzbeni-vozila-tidy.csv so old DKSK "
            "values are not treated as source values."
        )

    # Keep the pre-merge values for the audit report.
    for row in app_rows:
        row["_brand_before"] = row.get("brand", "")
        row["_model_before"] = row.get("model", "")
        row["_year_before"] = row.get("year", "")

    dksk_by_plate = load_dksk(args.dksk)
    report, stats, filled, conflicts, institution_mismatches, unmapped = merge(app_rows, dksk_by_plate)

    write_report_csv(REPORT_CSV, report)
    output_label = args.report_target or display_path(args.output)
    write_report_md(
        REPORT_MD,
        stats,
        filled,
        conflicts,
        institution_mismatches,
        unmapped,
        base_target=display_path(args.base),
        dksk_target=display_path(args.dksk),
        output_target=output_label,
        written=args.apply,
    )

    if args.apply:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temp = args.output.with_name(args.output.name + ".tmp")
        with temp.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in app_rows:
                writer.writerow({field: row.get(field, "") for field in fieldnames})
        os.replace(temp, args.output)

    print(f"Base: {display_path(args.base)}")
    print(f"DKSK: {display_path(args.dksk)}")
    print(f"Output: {output_label}")
    print(f"Rows filled: {stats['filled']}")
    print(f"Conflicts skipped: {stats['conflict']}")
    print(f"Institution mismatches skipped: {stats['institution_mismatch']}")
    print(f"Plates not found: {stats['plate_not_found']}")
    print(f"No usable plate: {stats['no_plate']}")
    print(f"Report: {REPORT_CSV}")
    print(f"Report: {REPORT_MD}")
    if not args.apply:
        print("Dry run only. Re-run with --apply to write the merge output.")
    else:
        print("Next: run flag_dksk_conflicts.py to add the dksk_* metadata.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
