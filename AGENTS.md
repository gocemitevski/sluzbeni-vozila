# AGENTS.md

## Repository shape

- This repository root is the Git repository; run `git` commands here.
- Pipeline scripts and their `requirements.txt` live in `scripts/`. Source data lives in `source-data/` (original workbook, tidy CSV and DKSK snapshot); normalization also writes an ignored audit workbook there and `source-stats.json` in the repository root. Generated merge/conflict reports stay in the repository root and are **not tracked**.
- The app is a build-free static site: `index.html`, `styles.css`, `app.js`, `data.csv`, local fonts/images. No package manager, bundler, tests, lint or CI.

## Run and verify

- Serve from this directory over HTTP: `python3 serve.py 8000`, then open <http://localhost:8000>. It mimics GitHub Pages (`/vehicles` → `vehicles.html`, unknown extensionless routes → `index.html`); plain `python3 -m http.server` cannot open deep paths directly.
- Never open `index.html` via `file://`; the app fetches `data.csv` and will fail.
- There is no `npm test`/build/lint step. Verify UI changes in a browser; if axe-core is available, keep the result at **0 WCAG violations**.
- Routes are path-based (`/car/...`); legacy `#/...` URLs redirect to paths. After changing `index.html`, `app.js`, `styles.css` or `data.csv`, run `python3 generate_pages.py`. It regenerates the static route pages (`*.html`, `institution/*.html`, `car/*.html`), `404.html` and `sitemap.xml`, keeping metadata and sitemap in sync. Do not edit generated route files by hand.
- `404.html` is the fallback for unknown paths and is intentionally `noindex`; generated route files are the indexable pages. `CNAME` holds the custom domain and `.nojekyll` disables Jekyll.

## Data pipeline (`scripts/` + `source-data/`)

- Source workbook: `source-data/analiza-za-sluzbeni-vozila.xlsx`. `scripts/normalize_data.py` writes `source-data/analiza-za-sluzbeni-vozila-tidy.csv` and the normalized workbook; install deps with `pip install -r scripts/requirements.txt`. Date-separator fixes are part of normalization, so rebuilding the tidy CSV does not reintroduce the old `1/26/2015` and comma-date typos.
- `data.csv` is generated from the normalized tidy CSV plus DKSK metadata; do not hand-edit it. The safe wrapper is `scripts/refresh_dksk.py`:
  - `python3 scripts/refresh_dksk.py --scrape --apply` after DKSK publishes new data,
  - add `--normalize` when the source workbook also changed,
  - omit `--apply` for a dry run; add `--generate-pages` to run `generate_pages.py` after applying.
- Underlying flow: `scripts/scrape_dksk_vehicles.py` → `scripts/merge_dksk_vehicles.py` (rebuilds from the tidy CSV, never from the old merged `data.csv`) → `scripts/flag_dksk_conflicts.py` (adds `dksk_*`). The DKSK snapshot is `source-data/dksk-vehicles.csv`; merge/flag reports are in the repository root as `dksk-merge-report.*` and `dksk-conflict-review.*`.
- Do not run the old “patch the current `data.csv`” sequence. `scripts/merge_dksk_vehicles.py` now rejects a base that already contains `dksk_*` columns, and starting from the merged file would mislabel previous DKSK fills as source values.
- Known source inconsistencies are intentional and documented in `README.md` under „Квалитет на податоците“: 910 source rows → 887 records (23 exact duplicates), summary 464/209 vs detail 406/167, and 9 multi-identity plates. Do not “fix” counts, duplicates or conflicts without being asked.

## App conventions

- All UI copy is Macedonian; keep it that way.
- The visual language is the Macedonian plate: red field, yellow characters, blue `NMK` band, black frame. The header and favicon use the red `MK` identity mark; plate marks keep `NMK`.
- `NMK` is decorative (`aria-hidden`); accessible names and copied/shared values must contain only the plate (e.g. `SK-0742-AG`).
- Dark theme is the default; the light theme must keep working. Fonts are local PT Sans; no external CDNs.
- Production origin is `https://sluzbeni-vozila.gocemitevski.com/`; canonical, Open Graph and sitemap use it. Generated route files return HTTP 200 at extensionless paths; only unknown paths fall through to the `404.html` fallback. The institution route segment is an FNV-1a slug produced by `institutionSlug()` in `app.js` and `institution_slug()` in `generate_pages.py`; keep the two implementations identical.
- The hero photo is credited to the Municipality of Gazi Baba; do not replace it with an unlicensed image. Favicon and Open Graph image are checked-in assets generated separately, not at build time.
- Keep the existing Matomo snippet in `index.html` cookieless (`disableCookies` before `trackPageView`); do not add cookie-based tracking or change analytics without updating `README.md`.

## Reference

- `README.md` documents routes, data sources, accessibility, SEO and the detailed data-quality caveats.
