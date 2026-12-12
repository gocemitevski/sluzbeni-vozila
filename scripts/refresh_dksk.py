#!/usr/bin/env python3
"""Refresh data.csv from the normalized workbook and the DKSK registry.

This is the safe, repeatable wrapper around the data pipeline:

1. optionally refresh the DKSK scrape and/or rerun workbook normalization,
2. rebuild the merge from the normalized tidy CSV (never from the old merged
   data.csv),
3. add the DKSK metadata and conflict review,
4. validate the generated rows, compare them with the current app data, and
   only then replace data.csv.

Typical use after DKSK publishes new data:

    python3 refresh_dksk.py --scrape --apply

If the source workbook also changed:

    python3 refresh_dksk.py --normalize --scrape --apply

Run without --apply for a dry run; reports are still regenerated, but
data.csv is left untouched.
"""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
APP_DIR = SCRIPT_DIR.parent
WORKSPACE = APP_DIR
SOURCE_DIR = APP_DIR / "source-data"
BASE_CSV = SOURCE_DIR / "analiza-za-sluzbeni-vozila-tidy.csv"
DKSK_CSV = SOURCE_DIR / "dksk-vehicles.csv"
APP_CSV = APP_DIR / "data.csv"
MERGE_REPORT = WORKSPACE / "dksk-merge-report.csv"
REVIEW_CSV = WORKSPACE / "dksk-conflict-review.csv"
REVIEW_MD = WORKSPACE / "dksk-conflict-review.md"

DKSK_FIELDS = [
    "dksk_status",
    "dksk_make",
    "dksk_brand",
    "dksk_model",
    "dksk_year",
    "dksk_institution",
    "dksk_note",
    "dksk_similarity",
]


def display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(WORKSPACE))
    except ValueError:
        return str(path)


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames or [], list(reader)


def run(command: list[str]) -> None:
    print("+", " ".join(command), file=sys.stderr)
    subprocess.run(command, cwd=WORKSPACE, check=True)


def status_counts(rows: list[dict[str, str]]) -> Counter:
    return Counter(row.get("dksk_status") or "(missing)" for row in rows)


def compare_rows(
    old_rows: list[dict[str, str]],
    new_rows: list[dict[str, str]],
    fields: list[str],
) -> tuple[int, int, Counter, Counter]:
    old_by_row = {row.get("source_row", ""): row for row in old_rows}
    changed_rows = set()
    changed_fields: Counter = Counter()
    transitions: Counter = Counter()

    for row in new_rows:
        source_row = row.get("source_row", "")
        previous = old_by_row.get(source_row)
        if previous is None:
            changed_rows.add(source_row)
            continue

        row_changed = False
        for field in fields:
            old_value = previous.get(field, "")
            new_value = row.get(field, "")
            if old_value != new_value:
                changed_fields[field] += 1
                row_changed = True
        old_status = previous.get("dksk_status", "")
        new_status = row.get("dksk_status", "")
        if old_status != new_status:
            transitions[(old_status or "(empty)", new_status or "(empty)")] += 1
        if row_changed:
            changed_rows.add(source_row)

    removed = len(set(old_by_row) - {row.get("source_row", "") for row in new_rows})
    changed_cells = sum(changed_fields.values())
    if removed:
        changed_cells += removed
    return len(changed_rows), changed_cells, changed_fields, transitions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scrape",
        action="store_true",
        help="Refresh source-data/dksk-vehicles.csv from dksk.org.mk before merging",
    )
    parser.add_argument(
        "--normalize",
        action="store_true",
        help="Rebuild the tidy CSV from analiza-za-sluzbeni-vozila.xlsx first",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Replace data.csv after validation; otherwise dry run",
    )
    parser.add_argument(
        "--base",
        type=Path,
        default=BASE_CSV,
        help="Normalized tidy CSV (default: source-data/analiza-za-sluzbeni-vozila-tidy.csv)",
    )
    parser.add_argument(
        "--dksk",
        type=Path,
        default=DKSK_CSV,
        help="DKSK scrape CSV (default: source-data/dksk-vehicles.csv)",
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=APP_CSV,
        help="Final app data CSV (default: data.csv)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="Delay between DKSK scrape requests (default: 0.5)",
    )
    parser.add_argument(
        "--generate-pages",
        action="store_true",
        help="Run app/generate_pages.py after applying the new data",
    )
    args = parser.parse_args()
    args.base = args.base.expanduser().resolve()
    args.dksk = args.dksk.expanduser().resolve()
    args.target = args.target.expanduser().resolve()

    if args.normalize and args.base != BASE_CSV:
        raise SystemExit(
            "--normalize writes source-data/analiza-za-sluzbeni-vozila-tidy.csv; "
            "use the default --base or run normalize_data.py separately."
        )
    if args.generate_pages and args.target.resolve() != APP_CSV.resolve():
        raise SystemExit("--generate-pages only works with the default data.csv target.")

    if args.scrape:
        run([
            sys.executable,
            str(SCRIPT_DIR / "scrape_dksk_vehicles.py"),
            "--output", str(args.dksk),
            "--delay", str(args.delay),
        ])
    if args.normalize:
        run([sys.executable, str(SCRIPT_DIR / "normalize_data.py")])

    if not args.base.exists():
        raise SystemExit(f"Missing normalized base CSV: {args.base}")
    if not args.dksk.exists():
        raise SystemExit(f"Missing DKSK CSV: {args.dksk}")
    _, dksk_rows = read_csv(args.dksk)
    if not dksk_rows:
        raise SystemExit(f"DKSK CSV is empty: {args.dksk}")

    base_fields, base_rows = read_csv(args.base)
    old_fields, old_rows = read_csv(args.target) if args.target.exists() else ([], [])

    args.target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".dksk-refresh-", dir=args.target.parent) as temp_dir:
        merged = Path(temp_dir) / "data.csv"

        run([
            sys.executable,
            str(SCRIPT_DIR / "merge_dksk_vehicles.py"),
            "--base", str(args.base),
            "--dksk", str(args.dksk),
            "--output", str(merged),
            "--apply",
            "--report-target", display_path(args.target),
        ])
        run([
            sys.executable,
            str(SCRIPT_DIR / "flag_dksk_conflicts.py"),
            "--input", str(merged),
            "--output", str(merged),
            "--report", str(MERGE_REPORT),
            "--review-csv", str(REVIEW_CSV),
            "--review-md", str(REVIEW_MD),
        ])

        new_fields, new_rows = read_csv(merged)
        if len(new_rows) != len(base_rows):
            raise SystemExit(
                f"Refusing to apply: generated {len(new_rows)} rows, "
                f"base has {len(base_rows)}."
            )
        if [row.get("source_row") for row in new_rows] != [
            row.get("source_row") for row in base_rows
        ]:
            raise SystemExit("Refusing to apply: generated rows do not follow the base order.")

        missing = [field for field in base_fields + DKSK_FIELDS if field not in new_fields]
        if missing:
            raise SystemExit(f"Refusing to apply: generated CSV is missing {', '.join(missing)}.")
        empty_status = sum(1 for row in new_rows if not row.get("dksk_status"))
        if empty_status:
            raise SystemExit(
                f"Refusing to apply: {empty_status} rows did not get a DKSK status."
            )

        print(f"Rows: {len(new_rows)}")
        print(f"Fields: {len(new_fields)}")
        print("DKSK statuses:")
        for status, count in sorted(status_counts(new_rows).items()):
            print(f"  {status}: {count}")

        if old_rows:
            common_fields = [field for field in new_fields if field in old_fields]
            changed_rows, changed_cells, changed_fields, transitions = compare_rows(
                old_rows, new_rows, common_fields
            )
            print(f"Changed vs current {display_path(args.target)}:")
            print(f"  rows: {changed_rows}")
            print(f"  cells: {changed_cells}")
            if changed_fields:
                print("  by field: " + ", ".join(
                    f"{field}={count}" for field, count in changed_fields.most_common()
                ))
            if transitions:
                print("  status transitions:")
                for (old_status, new_status), count in sorted(transitions.items()):
                    print(f"    {old_status} -> {new_status}: {count}")

        if args.apply:
            os.replace(merged, args.target)
            print(f"Updated: {display_path(args.target)}")
        else:
            print(f"Dry run: {display_path(args.target)} was not replaced. Re-run with --apply.")

    if args.apply and args.generate_pages:
        run([sys.executable, str(APP_DIR / "generate_pages.py")])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
