#!/usr/bin/env python3
"""Scrape the public DKSK vehicle registry table into a CSV file.

The registry at https://dksk.org.mk/vehicles/ paginates 50 rows per page.
This script discovers the last page, downloads every page with a polite delay,
extracts the four table columns, and writes a UTF-8 CSV with an extra
``source_page`` column for traceability.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://dksk.org.mk/vehicles/"
USER_AGENT = "ServiceVehicleRegistry/1.0 (+https://dksk.org.mk/vehicles/)"
FIELDS = ["institution", "make", "year", "plate", "source_page"]
SCRIPT_DIR = Path(__file__).resolve().parent
APP_DIR = SCRIPT_DIR.parent
SOURCE_DIR = APP_DIR / "source-data"
DEFAULT_OUTPUT = SOURCE_DIR / "dksk-vehicles.csv"


def fetch_page(
    session: requests.Session,
    url: str,
    page: int,
    timeout: float,
    attempts: int = 4,
) -> requests.Response:
    """Fetch one page, retrying transient failures with backoff."""
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(url, params={"page": page}, timeout=timeout)
            response.raise_for_status()
            return response
        except requests.RequestException as error:
            if attempt == attempts:
                raise
            wait = 2 ** (attempt - 1)
            print(
                f"Page {page} failed ({error}); retrying in {wait}s",
                file=sys.stderr,
            )
            time.sleep(wait)

    raise RuntimeError("unreachable")


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def parse_last_page(html: str) -> int:
    """Return the highest page number linked from the pager."""
    soup = BeautifulSoup(html, "html.parser")
    pages: list[int] = []
    for link in soup.select("nav.pager a[href]"):
        match = re.search(r"[?&]page=(\d+)", link.get("href", ""))
        if match:
            pages.append(int(match.group(1)))
    return max(pages, default=1)


def parse_total_records(html: str) -> int | None:
    """Read the total record count from the page summary, when available."""
    soup = BeautifulSoup(html, "html.parser")
    meta = soup.select_one("p.meta")
    if not meta:
        return None
    match = re.search(r"вкупно\s+([\d.]+)", meta.get_text(" ", strip=True))
    if not match:
        return None
    return int(match.group(1).replace(".", ""))


def parse_rows(html: str, page: int) -> list[dict[str, str]]:
    """Extract the table rows from one results page."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if not table:
        raise ValueError(f"Page {page} does not contain a results table")

    tbody = table.find("tbody") or table
    rows: list[dict[str, str]] = []
    for tr in tbody.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) < 4:
            continue
        values = [clean_text(cell.get_text(" ", strip=True)) for cell in cells[:4]]
        row = dict(zip(FIELDS[:4], values))
        row["source_page"] = str(page)
        rows.append(row)
    return rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect the DKSK vehicle registry table into a CSV file.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help=f"CSV output path (default: {DEFAULT_OUTPUT.name})",
    )
    parser.add_argument(
        "--base-url",
        default=BASE_URL,
        help=f"Registry URL (default: {BASE_URL})",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="Seconds to wait between page requests (default: 0.5)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Request timeout in seconds (default: 30)",
    )
    parser.add_argument(
        "--start-page",
        type=int,
        default=1,
        help="First page to fetch (default: 1)",
    )
    parser.add_argument(
        "--end-page",
        type=int,
        default=None,
        help="Last page to fetch (default: discover the last page)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.start_page < 1:
        raise SystemExit("--start-page must be at least 1")
    if args.end_page is not None and args.end_page < args.start_page:
        raise SystemExit("--end-page must not be smaller than --start-page")
    if args.delay < 0:
        raise SystemExit("--delay must not be negative")

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept-Language": "mk,en;q=0.8",
        }
    )

    first = fetch_page(
        session, args.base_url, args.start_page, args.timeout
    )
    first_rows = parse_rows(first.text, args.start_page)
    discovered_last = parse_last_page(first.text)
    total_expected = parse_total_records(first.text)
    if total_expected and first_rows:
        discovered_last = max(
            discovered_last,
            (total_expected + len(first_rows) - 1) // len(first_rows),
        )
    last_page = min(discovered_last, args.end_page) if args.end_page else discovered_last

    output = Path(args.output)
    partial = output.with_name(output.name + ".part")
    collected = 0

    print(
        f"Scraping pages {args.start_page}-{last_page} "
        f"({total_expected or 'unknown'} records expected)",
        file=sys.stderr,
    )

    with partial.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()

        for page in range(args.start_page, last_page + 1):
            if page == args.start_page:
                rows = first_rows
            else:
                time.sleep(args.delay)
                response = fetch_page(session, args.base_url, page, args.timeout)
                rows = parse_rows(response.text, page)
            writer.writerows(rows)
            handle.flush()
            collected += len(rows)
            print(
                f"Page {page}/{last_page}: {len(rows)} rows "
                f"(total {collected})",
                file=sys.stderr,
            )

    os.replace(partial, output)

    full_run = args.start_page == 1 and (
        args.end_page is None or args.end_page >= discovered_last
    )
    if full_run and total_expected is not None and collected != total_expected:
        print(
            f"Warning: expected {total_expected} rows but collected {collected}",
            file=sys.stderr,
        )

    print(f"Wrote {collected} rows to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
