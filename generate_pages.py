#!/usr/bin/env python3
"""Generate static route pages and sitemap.xml for GitHub Pages.

The app is client-rendered, but every indexable path needs a real HTML file so
GitHub Pages returns HTTP 200 instead of the 404 fallback. GitHub Pages serves
``foo.html`` at ``/foo`` with a direct 200 response, so routes are emitted as
flat ``.html`` files rather than ``foo/index.html`` directories (directories
would 301-redirect to a trailing slash and no longer match the canonical URL).

Each generated file is a copy of index.html with route-specific title,
description, canonical and Open Graph metadata.

Run from this directory whenever index.html, app.js, styles.css or data.csv
changes:

    python3 generate_pages.py
"""

from __future__ import annotations

import csv
import html
import re
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent
SITE = "https://sluzbeni-vozila.gocemitevski.com"
INDEX = ROOT / "index.html"
DATA = ROOT / "data.csv"
SITEMAP = ROOT / "sitemap.xml"
FALLBACK = ROOT / "404.html"
JS_SAFE = "!'()*-._~"
# Files are written as flat ``.html`` routes so GitHub Pages serves them at the
# extensionless path with HTTP 200 instead of a trailing-slash redirect.
MAIN_PAGES = {
    "/institutions": (
        "Институции",
        "Список на институции со број на службени возила, записи и овластени корисници.",
    ),
    "/vehicles": (
        "Возила",
        "Список на сите регистрирани службени возила со институција, година, корисници и податоци за трошоци.",
    ),
    "/brands": (
        "Марки",
        "Најчести марки по институција и вкупно во регистарот на службени возила.",
    ),
    "/quality": (
        "За податоците",
        "Преглед на квалитетот на податоците: записи без регистрација, празни полиња и конфликтни ознаки.",
    ),
}
# These directories only ever hold generated pages; remove them on each run so
# renamed institutions or removed plates do not leave stale routes behind.
GENERATED_DIRS = ("institution", "car")
# Leftover directories from the earlier ``foo/index.html`` layout.
LEGACY_DIRS = ("institutions", "vehicles", "brands", "quality")
# Retired main-route names. Add a name here when removing it from MAIN_PAGES so
# its old .html file is deleted on the next run.
RETIRED_ROOT_PAGES = ()
LAST_MOD_SOURCES = (INDEX, ROOT / "app.js", ROOT / "styles.css", DATA, ROOT / "source-stats.json", ROOT / "generate_pages.py")


def route_url(path: str) -> str:
    return SITE + path


def rewrite(
    template: str,
    *,
    title: str,
    description: str,
    path: str,
    robots: str = "index,follow,max-image-preview:large",
) -> str:
    title_escaped = html.escape(title)
    description_escaped = html.escape(description, quote=True)
    url = route_url(path)

    # Use callables, not replacement strings: a title or description containing
    # a backslash must not be interpreted as a regex backreference.
    out = re.sub(r"<title>.*?</title>", lambda _: f"<title>{title_escaped}</title>", template, count=1, flags=re.S)
    out = re.sub(
        r'<meta name="description" content="[^"]*">',
        lambda _: f'<meta name="description" content="{description_escaped}">',
        out,
        count=1,
    )
    out = re.sub(
        r'<meta name="robots" content="[^"]*">',
        lambda _: f'<meta name="robots" content="{robots}">',
        out,
        count=1,
    )
    out = re.sub(
        r'<link rel="canonical" id="canonical-link" href="[^"]*">',
        lambda _: f'<link rel="canonical" id="canonical-link" href="{url}">',
        out,
        count=1,
    )
    for prop in ("og:title", "twitter:title"):
        out = re.sub(
            rf'<meta (?:property|name)="{re.escape(prop)}" content="[^"]*">',
            lambda m: m.group(0).replace(
                re.search(r'content="[^"]*"', m.group(0)).group(0),
                f'content="{html.escape(title, quote=True)}"',
            ),
            out,
            count=1,
        )
    for prop in ("og:description", "twitter:description"):
        out = re.sub(
            rf'<meta (?:property|name)="{re.escape(prop)}" content="[^"]*">',
            lambda m: m.group(0).replace(
                re.search(r'content="[^"]*"', m.group(0)).group(0),
                f'content="{description_escaped}"',
            ),
            out,
            count=1,
        )
    out = re.sub(
        r'<meta property="og:url" content="[^"]*">',
        lambda _: f'<meta property="og:url" content="{url}">',
        out,
        count=1,
    )
    return out


def write_page(route_path: str, content: str) -> None:
    """Write ``/vehicles`` to ``vehicles.html`` so GitHub Pages serves it at /vehicles."""
    target = ROOT / (route_path.lstrip("/") + ".html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def institution_slug(name: str) -> str:
    """Deterministic short path segment shared with app.js."""
    value = 2166136261
    for byte in name.encode("utf-8"):
        value ^= byte
        value = (value * 16777619) & 0xFFFFFFFF
    return f"{value:08x}"


def clean_generated() -> None:
    """Remove only files this script owns, never hand-authored HTML."""
    root_pages = [route.lstrip("/") for route in MAIN_PAGES] + list(RETIRED_ROOT_PAGES)
    for name in root_pages:
        (ROOT / f"{name}.html").unlink(missing_ok=True)
    for name in (*GENERATED_DIRS, *LEGACY_DIRS):
        shutil.rmtree(ROOT / name, ignore_errors=True)


def last_modified() -> str:
    stamps = [path.stat().st_mtime for path in LAST_MOD_SOURCES if path.exists()]
    return date.fromtimestamp(max(stamps)).isoformat() if stamps else date.today().isoformat()


def main() -> None:
    template = INDEX.read_text(encoding="utf-8")
    rows = list(csv.DictReader(DATA.open(encoding="utf-8-sig", newline="")))

    clean_generated()

    routes: list[tuple[str, str]] = [("/", "1.0")]

    for path, (title, description) in MAIN_PAGES.items():
        full_title = f"{title} - Регистар на службени возила на РС Македонија"
        write_page(path, rewrite(template, title=full_title, description=description, path=path))
        routes.append((path, "0.8"))

    institutions = sorted({row["subject"] for row in rows if row.get("subject")})
    for name in institutions:
        path = f"/institution/{institution_slug(name)}"
        full_title = f"Институција: {name} - Регистар на службени возила на РС Македонија"
        description = f"Службени возила и овластени корисници во {name}."
        write_page(path, rewrite(template, title=full_title, description=description, path=path))
        routes.append((path, "0.6"))

    plates = sorted({row["plate"] for row in rows if row.get("plate") and row["plate"] != "сите возила"})
    for plate in plates:
        if any(sep in plate for sep in ("/", "\\")):
            raise ValueError(f"Unsafe plate for a filename: {plate!r}")
        # GitHub Pages decodes the request path before looking up a file, so the
        # on-disk name must be the plain plate. The canonical/sitemap URL uses
        # the percent-encoded form.
        path = f"/car/{quote(plate, safe=JS_SAFE)}"
        full_title = f"Профил на возило {plate} - Регистар на службени возила на РС Македонија"
        description = (
            f"Профил на службено возило {plate}: институција, марка, "
            "користење, лимити и овластени корисници."
        )
        write_page(f"/car/{plate}", rewrite(template, title=full_title, description=description, path=path))
        routes.append((path, "0.5"))

    fallback = rewrite(
        template,
        title="Страницата не е пронајдена - Регистар на службени возила на РС Македонија",
        description="Страницата не е пронајдена во регистарот на службени возила.",
        path="/",
        robots="noindex,follow",
    )
    FALLBACK.write_text(fallback, encoding="utf-8")

    modified = last_modified()
    entries = "\n".join(
        f"""  <url>
    <loc>{xml_escape(route_url(path))}</loc>
    <lastmod>{modified}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>{priority}</priority>
  </url>"""
        for path, priority in routes
    )
    SITEMAP.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{entries}
</urlset>
""",
        encoding="utf-8",
    )

    print(f"Generated {len(routes)} sitemap URLs, {len(institutions)} institutions and {len(plates)} vehicles.")


if __name__ == "__main__":
    main()
