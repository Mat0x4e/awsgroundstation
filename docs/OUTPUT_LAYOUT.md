# Local output folder layout (`output/`)

`output/` holds local working copies of pass products and analyses. It is gitignored: S3 is the
source of truth (async: `s3://groundstation-noaa20-sdr-output-471112743408/`, sync:
`s3://groundstation-noaa20-sync-output-471112743408/`). This file is the tracked convention; the
local `output/README.md` is a copy with per-contact notes.

## Contact folder name

    contact-NN_<station-slug>_<YYYY-MM-DD>

| Part | Rule | Example |
|------|------|---------|
| `NN` | Contact number from `docs/CONTACTS.md`, two digits (three from 100) | `11` |
| `<station-slug>` | Ground station name, lowercase, spaces to `-` | `Stockholm 1` -> `stockholm-1` |
| `<YYYY-MM-DD>` | AOS date in UTC (same date as the S3 `YYYY/MM/DD` prefix) | `2026-12-18` |

Example: `output/contact-11_stockholm-1_2026-12-18/`. Folders sort by contact number. Folders that are
not a contact start with `_` (`_scratch/`).

## Inside a contact folder

| Path | Content | Source |
|------|---------|--------|
| `products/` | Current pipeline renders (PNG, GeoTIFF, JSON sidecar) | `products/<date>/<contact>/` |
| `products-<YYYY-MM-DD>-<tag>/` | A superseded render kept as an exhibit; date = render date, tag = short reason | earlier `products/` copy |
| `products-p2g/` | Polar2Grid trial outputs | `products-p2g/<date>/<contact>/` |
| `evidence/` | Sync receiver evidence bundle (`evidence.tar.gz`, extracted on demand) | `contacts/<date>/<contact>/evidence/` |
| `logs/` | Aggregation, CSPP and receiver logs, `sdr_status.json` | `contacts/<date>/<contact>/logs/` |
| `analysis/<topic>/` | Local investigations: report, figures, scripts | `.agents/tasks/<topic>/` (copied) |
| `verify_pass_report.{txt,json}` | Output of `scripts/verify_pass.py --save-report <folder>` | generated |
| `VIIRS/`, `VIIRS-DNB/`, `ATMS/`, `NASA-SDR/`, `dataset.json` | Legacy SatDump and early CSPP outputs (async contacts #1-#7) | kept as is |

Rules:
- Do not copy raw captures, CADU, RDR or SDR/GEO HDF5 locally unless an analysis needs them; they stay
  in S3. If one is needed, put it under `analysis/<topic>/` and delete it after.
- Pull with `aws s3 sync ... --exact-timestamps` (re-rendered JSON sidecars keep the same size).
- A contact only has the folders that were produced for it.
