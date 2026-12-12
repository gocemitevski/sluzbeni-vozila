#!/usr/bin/env python3
"""Add DKSK metadata columns and a conflict review to a merged CSV.

The merge itself is produced by ``merge_dksk_vehicles.py`` from the normalized
tidy CSV.  This step maps the merge report to the ``dksk_*`` fields used by the
app and generates the focused review files.  It accepts an explicit input and
output, so it can run safely on a temporary merge before replacing
``app/data.csv``.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
from collections import defaultdict
from pathlib import Path

from merge_dksk_vehicles import lookup_make

SCRIPT_DIR = Path(__file__).resolve().parent
APP_DIR = SCRIPT_DIR.parent
WORKSPACE = APP_DIR.parent
APP_CSV = APP_DIR / "data.csv"
REPORT_CSV = WORKSPACE / "dksk-merge-report.csv"
REVIEW_CSV = WORKSPACE / "dksk-conflict-review.csv"
REVIEW_MD = WORKSPACE / "dksk-conflict-review.md"

FIELDS = [
    "dksk_status",
    "dksk_make",
    "dksk_brand",
    "dksk_model",
    "dksk_year",
    "dksk_institution",
    "dksk_note",
    "dksk_similarity",
]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames or [], list(reader)


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})
    os.replace(temp, path)


def clean_dksk_year(value: str) -> str:
    match = re.search(r"\b(19\d{2}|20\d{2})\b", value or "")
    return match.group(1) if match else ""


def clean_dksk_institution(value: str) -> str:
    """Drop the leading footnote marker used in the DKSK table."""
    return re.sub(r"^\s*\*+\s*,?\s*", "", value or "").strip()


def status_label(status: str) -> str:
    return {
        "filled": "filled",
        "no_fill_needed": "matched",
        "conflict": "conflict",
        "institution_mismatch": "institution_mismatch",
        "no_plate": "no_plate",
        "plate_not_found": "plate_not_found",
        "ambiguous": "ambiguous",
        "unmapped_make": "unmapped_make",
    }.get(status, status)


def markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=APP_CSV,
        help="Merged CSV to add DKSK metadata to (default: app/data.csv)",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=REPORT_CSV,
        help="Row-level merge report (default: dksk-merge-report.csv)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output CSV (default: same as --input)",
    )
    parser.add_argument(
        "--review-csv",
        type=Path,
        default=REVIEW_CSV,
        help="Conflict review CSV (default: dksk-conflict-review.csv)",
    )
    parser.add_argument(
        "--review-md",
        type=Path,
        default=REVIEW_MD,
        help="Conflict review Markdown (default: dksk-conflict-review.md)",
    )
    args = parser.parse_args()
    output = args.output or args.input

    if not args.input.exists():
        raise SystemExit(f"Missing input CSV: {args.input}")
    if not args.report.exists():
        raise SystemExit(f"Missing merge report: {args.report}")

    app_fields, app_rows = read_csv(args.input)
    _, report_rows = read_csv(args.report)
    report_by_row = {row["source_row"]: row for row in report_rows}

    for field in FIELDS:
        if field not in app_fields:
            app_fields.append(field)

    for row in app_rows:
        report = report_by_row.get(row["source_row"], {})
        row["dksk_status"] = status_label(report.get("status", ""))
        row["dksk_make"] = report.get("dksk_make", "")
        brand, model = lookup_make(row["dksk_make"]) or ("", "")
        row["dksk_brand"] = brand
        row["dksk_model"] = model
        row["dksk_year"] = clean_dksk_year(report.get("dksk_year", ""))
        row["dksk_institution"] = clean_dksk_institution(report.get("dksk_institution", ""))
        row["dksk_note"] = report.get("reason", "")
        row["dksk_similarity"] = report.get("institution_similarity", "")

    output.parent.mkdir(parents=True, exist_ok=True)
    write_csv(output, app_fields, app_rows)

    review = [
        row
        for row in app_rows
        if row["dksk_status"] in {"conflict", "institution_mismatch"}
    ]
    review_fields = [
        "plate",
        "source_row",
        "dksk_status",
        "subject",
        "brand",
        "model",
        "year",
        "user",
        "basis",
        "dksk_make",
        "dksk_brand",
        "dksk_model",
        "dksk_year",
        "dksk_institution",
        "dksk_note",
        "dksk_similarity",
    ]
    args.review_csv.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.review_csv, review_fields, review)

    by_plate: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in review:
        by_plate[row["plate"]].append(row)

    lines = [
        "# DKSK conflict review",
        "",
        "Rows where the normalized source values were kept and a DKSK difference was flagged.",
        "",
        f"- Conflict rows: {sum(1 for row in review if row['dksk_status'] == 'conflict')}",
        f"- Institution mismatch rows: {sum(1 for row in review if row['dksk_status'] == 'institution_mismatch')}",
        f"- Distinct plates: {len(by_plate)}",
        "",
    ]

    for plate in sorted(by_plate):
        rows = by_plate[plate]
        first = rows[0]
        lines += [
            f"## {plate}",
            "",
            f"DKSK: **{first['dksk_brand']} {first['dksk_model']}** "
            f"({first['dksk_year'] or 'year not listed'}), "
            f"{first['dksk_institution'] or 'institution not listed'}.",
            "",
            markdown_table(
                ["source_row", "status", "app subject", "app brand", "app model", "app year", "app user", "app basis", "note"],
                [
                    [
                        row["source_row"],
                        row["dksk_status"],
                        row["subject"],
                        row["brand"],
                        row["model"],
                        row["year"],
                        row["user"],
                        row["basis"],
                        row["dksk_note"],
                    ]
                    for row in rows
                ],
            ),
            "",
        ]

    args.review_md.parent.mkdir(parents=True, exist_ok=True)
    args.review_md.write_text("\n".join(lines), encoding="utf-8")

    print(f"Flagged conflict rows: {sum(1 for row in review if row['dksk_status'] == 'conflict')}")
    print(f"Flagged institution mismatches: {sum(1 for row in review if row['dksk_status'] == 'institution_mismatch')}")
    print(f"Distinct conflict plates: {len(by_plate)}")
    print(f"Input: {args.input}")
    print(f"Updated: {output}")
    print(f"Review: {args.review_csv}")
    print(f"Review: {args.review_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
