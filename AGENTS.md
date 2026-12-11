# AGENTS.md

## Repository shape

- This directory (`app/`) is the Git repository; run `git` commands here.
- Files one level up (`../`): the workbook, tidy CSV, `dksk-*.csv`, reports and Python scripts are working artifacts, **not tracked**.
- The app is a build-free static site: `index.html`, `styles.css`, `app.js`, `data.csv`, local fonts/images. No package manager, bundler, tests, lint or CI.

## Run and verify

- Serve from this directory over HTTP: `python3 serve.py 8000`, then open <http://localhost:8000>. It mimics GitHub Pages (`/vehicles` → `vehicles.html`, unknown extensionless routes → `index.html`); plain `python3 -m http.server` cannot open deep paths directly.
- Never open `index.html` via `file://`; the app fetches `data.csv` and will fail.
- There is no `npm test`/build/lint step. Verify UI changes in a browser; if axe-core is available, keep the result at **0 WCAG violations**.
- Routes are path-based (`/car/...`); legacy `#/...` URLs redirect to paths. After changing `index.html`, `app.js`, `styles.css` or `data.csv`, run `python3 generate_pages.py`. It regenerates the static route pages (`*.html`, `institution/*.html`, `car/*.html`), `404.html` and `sitemap.xml`, keeping metadata and sitemap in sync. Do not edit generated route files by hand.
- `404.html` is the fallback for unknown paths and is intentionally `noindex`; generated route files are the indexable pages. `CNAME` holds the custom domain and `.nojekyll` disables Jekyll.

## Data pipeline (`../`, untracked)

- Source workbook: `../analiza-za-sluzbeni-vozila.xlsx`. `../normalize_data.py` writes `../analiza-za-sluzbeni-vozila-tidy.csv` and the normalized workbook; install deps with `pip install -r ../requirements.txt`.
- `data.csv` is the app input: normalized source + DKSK metadata + manual date-separator fixes. Do **not** overwrite it with the tidy CSV or casually rerun the merge/flag scripts; that drops `dksk_*` metadata and date fixes.
- DKSK flow: `../scrape_dksk_vehicles.py` → `../merge_dksk_vehicles.py --apply` (fills brand/model/year) → `../flag_dksk_conflicts.py` (adds `dksk_*`). The merge/flag steps assume a pre-merge file; rerunning them on the merged CSV relabels `filled` rows as `matched` and changes reporting.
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
