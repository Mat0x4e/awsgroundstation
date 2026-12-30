# Planned Contacts — NOAA-20 (JPSS-1)

> ## ⚠️ Program horizon — JPSS Direct Broadcast end-of-life
>
> On **2026-10-01** NOAA issued a 30-day notice (via the CSPP `cspp_registrants` list) that
> **Suomi-NPP (S-NPP, NORAD 37849)** data delivery — including **HRD Direct Broadcast** —
> ceases permanently at **2026-11-02 13:00 UTC**. S-NPP is NOAA-20's predecessor.
>
> **This project flies NOAA-20 (JPSS-1, NORAD 43013), which is _not_ affected by the S-NPP
> cessation.** But it is a direct precedent: S-NPP (launched 2011) is being retired, NOAA-20
> (launched 2017) is next-oldest in the JPSS series, and a NOAA-20 cessation notice would
> arrive on the **same list, in the same format**. "HRD Direct Broadcast disabled" is the exact
> capability this entire pipeline consumes.
>
> **Consequence for this contact log:** NOAA-20's HRD DB sunset date, once known, is a **hard
> horizon** on the useful life of the whole async DigIF pipeline — every contact below is only
> plannable while NOAA-20 HRD DB remains live. The date is **not yet recorded** (see
> [`ARCHITECTURE_REFINEMENT.md`](ARCHITECTURE_REFINEMENT.md) → Vendor Notifications Inbox for the
> action to find it via JPSS program / NOAA OSPO). The `cspp_registrants` list is now a
> mission-critical monitoring channel, not optional vendor noise.

## Contact #1

| Property | Value |
|----------|-------|
| **Contact ID** | `c14d25d6-d69c-4d9f-a255-85908ab17c13` |
| **Status** | ✅ COMPLETED |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Hawaii 1 (`us-west-2`) |
| **Max Elevation** | 60.83° |
| **Pre-pass Start** | 2026-06-19 11:52:41 UTC (13:52 CEST) |
| **Visibility Start** | 2026-06-19 11:54:41 UTC (13:54 CEST) |
| **Visibility End** | 2026-06-19 12:04:01 UTC (14:04 CEST) |
| **Post-pass End** | 2026-06-19 12:06:01 UTC (14:06 CEST) |
| **Duration** | ~10 min |
| **Mission Profile** | `arn:aws:groundstation:eu-central-1:471112743408:mission-profile/2655b0f6-8196-44d3-bbc0-3782b1942d34` |
| **Dataflow** | antenna-downlink (Hawaii 1) → s3-recording (eu-central-1) |
| **Data Format** | VITA-49 DigIF (raw digitized RF, .pcap) |
| **S3 Destination** | `s3://aws-groundstation-demo-reception-471112743408/year=2026/month=06/day=19/satellite=33f035e1-73f7-47a5-9df8-fbc48636dca8/` |
| **Expected File** | `c14d25d6-d69c-4d9f-a255-85908ab17c13_*.pcap` |
| **Expected Size** | ~2 GB (10 min × 15 Mbps HRD) |
| **Actual Size** | **~40.9 GB** (19 files × ~2.18 GB — raw DigIF at 30 MHz BW) |
| **Files Delivered** | 19 .pcap files (30-second chunks) |
| **Estimated Cost** | ~$100 (on-demand narrowband X-band) |
| **Scheduled By** | Lambda `groundstation-noaa20-demo-contact-scheduler` |
| **Scheduled At** | 2026-06-19 ~11:30 UTC |

### Notifications

- Email → `mathieu.bonnet@soprasterianext.com` on:
  - Contact state change (COMPLETED / FAILED) ✅ confirmed
  - .pcap file arrival in S3 ✅ confirmed

### Next Steps

- [x] Confirm SNS email subscriptions (2 confirmation emails)
- [x] Wait for contact execution (~13:54 CEST)
- [x] Verify .pcap file in S3 after ~14:06 CEST — **19 files, ~40.9 GB total**
- [x] Process one chunk with SatDump (CodeBuild) — **VIIRS + ATMS imagery produced!**
- [x] Download and inspect VIIRS images — **Thermal IR over Pacific, ~37°N 150°W**
- [x] Process remaining 18 chunks — **SDR pipeline deployed and triggered 2026-06-25**
- [x] Create spec for automated DigIF → imagery pipeline — **`noaa20-cadu-to-tiff` spec implemented**

### Imagery Coordinates (chunk_001)

| Property | Value |
|----------|-------|
| Location | Open Pacific Ocean, ~1500 km NNW of Hawaii |
| Nadir track | 35.4°N–37.0°N, 149.8°W–150.3°W |
| Swath coverage | ~136°W → 164°W |
| Acquisition | 2026-06-19 11:54:35–11:55:04 UTC |
| Pass type | Nighttime (local ~01:55 HST) — thermal/IR only |
| Bands produced | I4, I5, M8–M16, DNB, ATMS 1–22 |

### SDR Pipeline Execution

| Property | Value |
|----------|-------|
| Execution name | `c14d25d6-d69c-4d9f-a255-85908ab17c13-run2` |
| Started | 2026-06-25 ~16:40 CEST |
| State machine | `groundstation-noaa20-sdr-pipeline` |
| Parallel chunks | 19 |

---

## Contact #2

| Property | Value |
|----------|-------|
| **Contact ID** | `7903eb3f-8126-4e3c-bb3d-74eef49f79b3` |
| **Status** | ✅ COMPLETED |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Ohio 1 (`us-east-2`) — *corrected 2026-07-24; this table previously said "Hawaii 1", a copy-paste from contact #1. The delivered swath spans 91.8°W–64.4°W (Hudson Bay → Great Lakes → Florida → Cuba), which a Hawaii antenna cannot receive.* |
| **Visibility Start** | 2026-06-23 18:20:55 UTC (20:20 CEST — ~13:00 local solar time at the sub-satellite point) |
| **Visibility End** | 2026-06-23 18:43:32 UTC (20:43 CEST) |
| **Duration** | ~13 min |
| **Mission Profile** | `arn:aws:groundstation:eu-central-1:471112743408:mission-profile/2655b0f6-8196-44d3-bbc0-3782b1942d34` |
| **Dataflow** | antenna-downlink (Ohio 1) → s3-recording (eu-central-1) |
| **Data Format** | VITA-49 DigIF (raw digitized RF, .pcap) |
| **S3 Destination** | `s3://aws-groundstation-demo-reception-471112743408/year=2026/month=06/day=23/satellite=33f035e1-73f7-47a5-9df8-fbc48636dca8/` |
| **Expected File** | `7903eb3f-8126-4e3c-bb3d-74eef49f79b3_*.pcap` |
| **Actual Size** | **~58.7 GB** (27 files × ~2.18 GB — raw DigIF at 30 MHz BW) |
| **Files Delivered** | 27 .pcap files (30-second chunks) |
| **Estimated Cost** | ~$130 (on-demand narrowband X-band, longer pass) |

### SDR Pipeline Execution

| Property | Value |
|----------|-------|
| Execution name | `7903eb3f-8126-4e3c-bb3d-74eef49f79b3` |
| Started | 2026-06-25 ~16:40 CEST |
| State machine | `groundstation-noaa20-sdr-pipeline` |
| Parallel chunks | 27 |

### VIIRS visualisation — re-rendered 2026-09-02

Originally rendered 2026-06-26 by stretching the composite across an estimated
bounding box: a full-width rectangle, `unknown` for the acquisition time, no
sidecar, and coastlines drawn where the imagery was not. Re-rendered through
the per-pixel path in `products/2026/06/23/7903eb3f-.../`:

| | Original (2026-06-26) | Re-rendered (2026-09-02) |
|---|---|---|
| Acquisition time | `unknown` | `2026-06-23T18:30:45Z` |
| Extent | full-width rectangle | lat 13.95–19.09, lon −92.04 to −63.94 |
| Land/sea agreement | not measurable (uncorrelated) | 82.9%, MCC +0.370 |
| Residual rigid offset | 100–300 km | ~0.2° (≈22 km) south |

The originals are kept at
`products-archive/2026-06-26-bbox-era/2026/06/23/7903eb3f-.../`, and one is
kept locally as an exhibit under
`output/contact-02_ohio-1_2026-06-23/products-2026-06-bbox-era/`.

MCC is lower here than contact #5's 0.783 without implying worse geolocation:
this scene is 20% land against 30%, its features are small islands where a
given error costs more correlation, and Caribbean cloud removes much of the
sample. The residual is visible in the render — Jamaica's land sits just south
of its outline.

---

## Contact #3

| Property | Value |
|----------|-------|
| **Contact ID** | `1ae80d1d-7c28-41c0-a032-1ee3e3e9f70b` |
| **Status** | ✅ COMPLETED |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Oregon 1 (`us-west-2`) |
| **Max Elevation** | 89.19° (nearly overhead) |
| **Visibility Start** | 2026-06-30 09:58:05 UTC (11:58 CEST) |
| **Visibility End** | 2026-06-30 10:10:22 UTC (12:10 CEST) |
| **Duration** | ~12 min |
| **Actual Size** | **~54 GB** (25 files × ~2.18 GB) |
| **Files Delivered** | 25 .pcap files |
| **Estimated Cost** | ~$120 (on-demand narrowband X-band) |
| **Scheduled By** | Contact scheduler (unintended — cron re-enabled by terraform apply) |

### SDR Pipeline Execution

| Property | Value |
|----------|-------|
| Execution name | `1ae80d1d-run3` |
| Status | SatDump composites uploaded ✅ — RT-STPS succeeded ✅ — CSPP SDR blocked (missing J01 starter LUTs) |
| RT-STPS output | 5 RDR files: VIIRS (328 MB), CrIS (216 MB), ATMS (3.3 MB), 2×OMPS |
| RT-STPS fix | `batch.sh config/jpss1.xml combined.cadu` + `PnEncoded=false` + PN node removed |
| Composites in S3 | `contacts/2026/06/30/1ae80d1d-.../satdump/chunk_0/VIIRS/` |
| RDR in S3 | `contacts/2026/06/30/1ae80d1d-.../chunks/chunk_0/rdr/` |
| Pass coverage | ~68°N, descending over North Pacific → Bering Sea / Alaska |
| Composites | True Color, Thermal IR, Day Microphysics, 13 others |

### VIIRS Visualization

| Property | Value |
|----------|-------|
| Status | Rendered at native resolution (3200×272 px) |
| Known limitation | Overlay alignment imprecise (~100-300 km) **as rendered at the time** — the swath was stretched across a TLE-estimated bounding box. Superseded 2026-09-01 by per-pixel geolocation ([SATDUMP.md](SATDUMP.md)); re-rendering this contact would fix it |
| Products in S3 | `products/2026/06/30/1ae80d1d-.../viirs_satdump_true_color_*.png` |

---

## Contact #4

| Property | Value |
|----------|-------|
| **Contact ID** | `69c8c149-3b63-4d6e-887e-541c2bce917f` |
| **Status** | ✅ COMPLETED |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Stockholm 1 (`eu-north-1`) |
| **Max Elevation** | 86.24° |
| **Visibility Start** | 2026-06-30 11:20:06 UTC (13:20 CEST) |
| **Visibility End** | 2026-06-30 11:28:29 UTC (13:28 CEST) |
| **Duration** | ~8 min |
| **Actual Size** | **~34 GB** (17 files × ~2.18 GB) |
| **Files Delivered** | 17 .pcap files |
| **Estimated Cost** | ~$80 (on-demand narrowband X-band) |
| **Scheduled By** | Contact scheduler (unintended — cron re-enabled by terraform apply) |

### SDR Pipeline Execution

| Property | Value |
|----------|-------|
| Execution name | `69c8c149-run3` |
| Status | SatDump composites uploaded ✅ — RT-STPS failed (exit 254) |
| Composites in S3 | `contacts/2026/06/30/69c8c149-.../satdump/chunk_0/VIIRS/` |
| Pass coverage | Scandinavia (descending pass) |

---

## Contact #5 — Mediterranean

Planned target rather than an opportunistic pass. Selection rationale, coverage analysis
and the constraints behind it: [MEDITERRANEAN_PASS.md](MEDITERRANEAN_PASS.md).

| Property | Value |
|----------|-------|
| **Contact ID** | `ba2c5446-280f-4985-8ad8-dced8ae8b616` |
| **Status** | ✅ FLOWN 2026-08-31 — `COMPLETED` at the planned 51.23° |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Stockholm 1 (`eu-north-1`) — the only onboarded antenna that reaches the Mediterranean |
| **Max Elevation** | 51.23° |
| **Pre-pass Start** | 2026-08-31 11:57:49 UTC (13:57 CEST) |
| **Visibility Start** | 2026-08-31 11:59:49 UTC (13:59 CEST) |
| **Visibility End** | 2026-08-31 12:10:20 UTC (14:10 CEST) |
| **Post-pass End** | 2026-08-31 12:12:20 UTC (14:12 CEST) |
| **Duration** | 10m31s |
| **Mission Profile** | `arn:aws:groundstation:eu-central-1:471112743408:mission-profile/2655b0f6-8196-44d3-bbc0-3782b1942d34` |
| **Dataflow** | antenna-downlink (Stockholm 1, `eu-north-1`) → s3-recording (`eu-central-1`) |
| **Data Format** | VITA-49 DigIF (raw digitized RF, .pcap) |
| **S3 Destination** | `s3://aws-groundstation-demo-reception-471112743408/year=2026/month=08/day=31/satellite=33f035e1-73f7-47a5-9df8-fbc48636dca8/` |
| **Received** | 22 × `.pcap`, **43.1 GiB**, gapless 30 s cadence (first +28 s after AOS, last +19 s after LOS) |
| **Estimated Cost** | ~$110 (on-demand narrowband X-band) |
| **Scheduled By** | Manual `reserve-contact` (scheduler cron remains DISABLED) |
| **Selected With** | [scripts/plan_pass.py](../scripts/plan_pass.py) |


### Outcome — reception clean, target not calibrated

| Stage | Result |
|---|---|
| Reception | 22 chunks, 43.1 GiB, no dropout |
| SatDump | 22 × `npp_hrd.cadu` (53.6 MiB each) |
| RT-STPS | 5 RDRs — VIIRS 639.5 MiB, CrIS 184.5, ROTCS 30.7, ATMS 2.9, RONPS 2.7 |
| CSPP | 8 science granules in → **GEO for 4, calibrated SDR for 1** (35 files, 2.7 GiB) |

**The calibrated granule does not cover the Mediterranean.** It spans 12:06:35–12:07:59 UTC,
6m46s after AOS, over Scandinavia; the earliest product of any kind starts 12:02:20. The
basin is scanned in the **first 10–115 s** of this contact, and those granules failed inside
CSPP with `SDR_PREREQ_ABSENT VIIRS-SCIENCE-RDR` / `PRO_CROSSGRAN_FAIL` — the science RDR was
too incomplete to calibrate.

That is the predicted failure mode, not a surprise: the basin sits at the southern edge of
Stockholm's reach and is scanned at 11.6–17.4° elevation at maximum slant range. The pass was
still the right pick — it was the only offer of 32 putting the basin in the 375 m core swath.
Retry booked as contact #6.

This contact was also used for three pipeline rehearsals on 2026-09-01; products from those
runs accumulate alongside the originals (RDR/SDR filenames embed a creation timestamp).
Pre-rehearsal copies: `s3://groundstation-noaa20-sdr-output-471112743408/rehearsal-backup/2026-09-01/ba2c5446/`.

Rehearsal 3 (13:16–14:13 CEST) is the first fully green run: **22/22 chunk builds**, then
aggregation to 5 RDRs and 35 SDR/GEO files, reproducing the science outcome above exactly.
Most of the 57 min was CodeBuild queue time — the account's concurrent-build limit, not the
Map's `MaxConcurrency`, is what paces the fan-out.

### The basin is in the imagery — via SatDump, not CSPP

No calibrated SDR covers the Mediterranean, but `satdump/chunk_0/VIIRS/` composites plainly
show **Italy, the Adriatic and Corsica/Sardinia**. SatDump decodes CADU straight to
composites and tolerates the incomplete science RDR that CSPP rejects, so the two paths
disagree about what survived the pass. Chunk order is time order, and `chunk_0` is the first
30 s after AOS — the southernmost, Mediterranean end of the swath.

Rendered products are in `products/2026/08/31/ba2c5446-.../` — True Color, Thermal IR and
Day Microphysics, each PNG + GeoTIFF + JSON. They exist only from 2026-09-01: the
visualisation stage had never once succeeded, and the state machine's catch-to-success hid
it (see [ARCHITECTURE.md](ARCHITECTURE.md)).

**Georeferencing on the SatDump path is better but still not quotable.** `product.cbor`
carries no timestamp, so bbox resolution fell back to midnight on the contact date and the
sidecar claimed lon 29.5–52.1°E (the Caspian) for a scene that is obviously the central
Mediterranean. The acquisition time is available — `satdump/chunk_N/dataset.json` records it,
11:59:57 UTC for `chunk_0`, eight seconds after AOS — and the orchestrator now passes it as
`--contact-time`, along with `--pass-duration-seconds` measured from the gap to `chunk_1`
(29 s on this contact). Re-rendered 2026-09-01 17:25:

| | Before | After |
|---|---|---|
| `datetime_utc` | `2026-08-31T00:00:00Z` | `2026-08-31T11:59:57Z` |
| Bounding box | lat 28.7–52.6, lon 29.5–52.1 (Caspian) | lat 29.5–53.2, lon 3.4–26.0 (Europe) |

The swath geometry was then corrected too (same day): the cross-track extension is now a
ground arc rather than a flat tangent — 1,494 km against 1,222 km for VIIRS, matching the
documented ~3,000 km swath — and it is split between latitude and longitude by the ground
track's bearing instead of being added to both, with longitude scaled by cos(lat). For this
contact the footprint goes from 23.7° × 22.6° (2,632 × 1,866 km) to 8.5° × 35.2°
(941 × 2,930 km), against a true footprint of about 3,000 km cross-track by 200 km
along-track. Both the ephemeris and TLE sources share the corrected helper.

### Expected Coverage

Ascending daytime pass, ~13:20 local solar time. Sub-track 40.3°N 15.2°E (Gulf of
Taranto) → 75.2°N 15.6°W (Arctic).

| Basin | Off nadir | After AOS | Swath | Sun elev | Glint |
|-------|-----------|-----------|-------|----------|-------|
| Balearic Sea | 1013 km | +35 s | edge | 58.9° | 74.5° |
| Gulf of Lion | 734 km | +75 s | core | 55.7° | 68.9° |
| Ligurian Sea | 428 km | +75 s | core | 54.2° | 57.8° |
| North Adriatic | 52 km | +75 s | core | 52.3° | 40.2° |
| South Adriatic | 222 km | +15 s | core | 53.6° | 28.3° |
| *Naples* | *63 km* | *+10 s* | *core* | — | *37.2°* |

Not covered: the Tyrrhenian and the Strait of Sicily are scanned before AOS — the
sub-track is already at 40.3°N when the link opens. The eastern basin (Aegean, Crete,
Levantine) is unreachable from Stockholm at any time.

The basin is scanned in the opening ~2 minutes at 11–17° link elevation, i.e. at
maximum slant range. Partial granules there are expected and inherent to the geometry,
not a pipeline regression.

> **Correction, 2026-12-21: the early-granule loss on this contact was a pipeline bug, not geometry.**
> The aggregation concatenated the numbered chunk directories with a plain `sort`
> (`chunk_1, chunk_10, chunk_2, ...`), so the CADU stream reached RT-STPS out of order. The RDR held
> 12 entries for 8 unique granule IDs (4 duplicated) and CSPP failed on the duplicates
> (`SDR_PREREQ_ABSENT`). Fixed by `sort -V` (PR #46, merge `48895a3`). Reprocessed 2026-12-21
> (aggregation job `19eb7eb9`), measured: RDR 8 entries / 8 unique / 0 duplicated; GEO granules 4 of 8
> -> 8 of 8; calibrated granules 1 of 8 -> 8 of 8; the opening granule J01004688495703 is calibrated.
> Mediterranean box (lat 30-45.5 N, lon -5.5 to 36 E): 4,295 of 10,292 0.25-degree cells (41.8 %)
> covered by calibrated granules, was 26 (0.3 %). The southern basin (south of 40 N east of 6 E) is
> still outside the swath, as predicted. Evidence: `.agents/tasks/sortv/pass5.md`.
> Two different mechanisms lose an opening granule; see "Opening-granule loss: two mechanisms" at the end of this file.

### Next Steps

- [ ] Check cloud forecast for the western/central Med on 2026-08-30
- [ ] Confirm `contactStatus` reaches `SCHEDULED`
- [ ] Verify .pcap arrival after 14:12 CEST
- [x] Run SDR pipeline with the working CSPP recipe ([DEPLOYMENT.md](DEPLOYMENT.md)) — **done 2026-09-01**, rehearsal 3, 22/22 chunks
- [x] Produce composites — **done 2026-09-01**, 3 products after fixing the visualisation orchestrator
- [x] Confirm the `--contact-time` geolocation fix on a rebuilt image — **done 2026-09-01**, bbox moved from the Caspian to Europe
- [x] Fix the cross-track extension in `_from_tle` — **done 2026-09-01**, spherical arc + bearing split
- [x] Re-render contact #5 and check the overlay — **done 2026-09-01**. First attempt looked right and was not: the renderer mirrored the geolocated grid across track (`np.fliplr`, correct for a raw swath, wrong once pixels are placed geographically) while the overlay stayed correct, so the map was right and the ground under it was reversed. Scoring the *delivered* PNG rather than the pre-render grid is what caught it — 50.8%, i.e. chance. Fixed in `cf2dacf`
- [x] True georeferencing from `product.cbor` — **done 2026-09-01**. Pixels are now placed by the ephemeris and scan model and resampled onto a north-up grid, instead of being stretched across a bounding box. Land/sea agreement against known coastlines went from ~50% (chance) to **88%**; the sub-satellite track matches an independent SGP4 propagation to **0.8 km**. See [ARCHITECTURE.md](ARCHITECTURE.md) and `scripts/viirs/scan_geometry.py`
- [ ] Re-run SatDump over contact #5's 22 chunks on an image built with projection enabled, so the composites are georeferenced by SatDump itself rather than by the fallback
- [x] Fix `SVOM15`/`GMODO`/`GIGTO` constants in `scripts/viirs/` before the NASA path — **done 2026-08-27**, verified against contact #3's real `GMTCO`/`GITCO`
- [ ] True-colour composite + I-band (375 m) look at the Adriatic/Naples area

---

## Cancelled Contacts

| Contact ID | Date | Ground Station | Reason |
|-----------|------|----------------|--------|
| `9ffe7769` | 2026-06-25 01:21 UTC | Stockholm 1 | Cancelled manually |
| `bd82c917` | 2026-06-25 11:13 UTC | Stockholm 1 | Cancelled manually |

---

## SDR Pipeline Infrastructure

Deployed 2026-06-25 via Terraform (`enable_sdr_pipeline = true`).

> **Updated 2026-10-22.** Runtime compute migrated from CodeBuild to AWS Batch. The shared
> `groundstation-noaa20-sdr-pipeline` CodeBuild project (fan-out + async aggregation) was
> **retired** (task 8); fan-out now runs on Batch Spot and aggregation on a Batch on-demand
> CE. The table below is kept for history.

| Resource | Value |
|----------|-------|
| State Machine | `arn:aws:states:eu-central-1:471112743408:stateMachine:groundstation-noaa20-sdr-pipeline` |
| Runtime compute (current) | AWS Batch: `...-fanout-queue` (Spot, `...-chunk`), `...-agg-queue` (on-demand, `...-aggregation` + `...-render`) |
| CodeBuild Project (retired) | `groundstation-noaa20-sdr-pipeline` — destroyed in the Batch cutover (task 8) |
| ECR Repository | `471112743408.dkr.ecr.eu-central-1.amazonaws.com/groundstation-noaa20-sdr-pipeline` (+ dedicated `...-viirs-visualization` for render) |
| Docker Image | `latest` / `v7` (SatDump 1.2.2 + RT-STPS 7.0+P1 + CSPP SDR 4.1.1) |
| Output Bucket | `groundstation-noaa20-sdr-output-471112743408` |
| EventBridge Rule | `groundstation-noaa20-contact-completed-sdr` (per-contact; `...-pcap-uploaded` superseded, DISABLED) |
| Region | `eu-central-1` |

### Pipeline Processing Chain

```
.pcap (VITA-49 DigIF) → I/Q Extraction (.cs8) → SatDump npp_hrd (.cadu)
→ RT-STPS 7.0 (RDR HDF5) → CSPP SDR 4.1.1 (SDR + GEO HDF5 Level 1)
```

### Software Versions (in Docker image)

| Tool | Version | Role |
|------|---------|------|
| SatDump | 1.2.2 | Baseband → CADU (QPSK demod + Viterbi + RS) |
| RT-STPS | 7.0 + Patch 1 | CADU → RDR (CCSDS → HDF5 Level 0) |
| CSPP SDR | 4.1.1 | RDR → SDR + GEO (calibrated HDF5 Level 1) |
| Python | 3.x | I/Q extraction, geolocation, manifest, metrics |

---

## Contact #6 — Mediterranean retry

Second attempt at the objective contact #5 missed. Chosen on the metric that actually
failed: link elevation **while the basin is scanned**.

| Property | Value |
|----------|-------|
| **Contact ID** | `8fb38af8-080a-445a-bf10-50d14f4ba85e` |
| **Status** | ✅ FLOWN 2026-09-06 — reception clean; 1 granule calibrated, not over the basin (same as #5) |
| **Ground Station** | Stockholm 1 (`eu-north-1`) |
| **Max Elevation** | 61.27° (AWS) — planner computed 56.9°, a 4.4° spread worth watching |
| **Visibility** | 2026-09-06 11:47:16 → 11:57:59 UTC (10m43s) |
| **Pre/post pass** | 11:45:16 → 11:59:59 UTC |
| **Basins** | 6 imaged, 5 in the 375 m core swath |
| **Link over basin** | Gulf of Lion and Ligurian at **19.5°**, N. Adriatic **18.8°** (293 km off nadir) — against 11.6–17.4° on contact #5 |
| **Best glint** | 39.3° — clean true-colour side of the glint conflict |
| **Estimated Cost** | ~$110 |

**Residual risk:** every offered Stockholm pass scans the basin in the first 5–115 s after
AOS — structural, since the Mediterranean sits at the southern edge of reach. On contact #5
nothing before ~AOS+2.5 min survived calibration. Higher elevation improves the link budget
but does not move the basin out of that window.

### Outcome — recorded 2026-11-12 from S3

Reception clean, and the same structural outcome as contact #5: the basin did not calibrate.
S3 figures read from the live account (`471112743408`, `eu-central-1`) 2026-11-12; local
products/composites in `output/contact-06_stockholm-1_2026-09-06/` (`chunk_0` only).

| Stage | Result |
|---|---|
| Reception | 22 × `.pcap`, **47.1 GB** (`year=2026/month=09/day=06/`) — a touch larger than #5's 43.1 GB |
| SatDump | 22 chunks, 9,130 objects, 4.3 GB — full fan-out decoded |
| RT-STPS | 5 RDRs — VIIRS 675.6 MiB, ROTCS 31.9, RONPS 2.9, + 2 others (910.8 MiB total) |
| CSPP | 35 SDR/GEO files, 2.9 GiB → **GEO for 4 granules, calibrated SDR for 1** |
| Visualisation | ✅ 3 SatDump products (True Color, Thermal IR, Day Microphysics) PNG + GeoTIFF + JSON, rendered 12:47 UTC (~60 min after AOS) |

**The calibrated granule misses the Mediterranean — exactly as on #5.** Reading the granule
filenames (times UTC on 2026-09-06, AOS at 11:47:16):

| Product | Granule windows |
|---|---|
| GITCO / GMTCO (geolocated) | 11:49:47–11:51:10 · 11:52:37–11:54:01 · 11:54:02–11:55:27 · 11:55:28–11:56:51 |
| SVI05 / calibrated I-band (**only one**) | **11:54:02–11:55:27** — AOS+6m46s |

The earliest geolocated granule starts at **AOS+2m31s**; the single calibrated I-band granule
is at **AOS+6m46s**, over Scandinavia along the ascending track, not the basin. The basin is
scanned in the opening ~2 minutes — before any granule survived calibration, the same failure
window `MEDITERRANEAN_PASS.md` §3 predicted. The higher link elevation (61.27° max, basin at
18.8–19.5° vs #5's 11.6–17.4°) improved reception but **did not** move the basin out of the
opening-granule window, as the residual-risk note warned.

> **Correction, 2026-12-21: that reading was wrong.** The loss came from the chunk-order bug (plain
> `sort` of the numbered chunk directories, see the correction under contact #5), not from the
> geometry. After the `sort -V` fix (PR #46, merge `48895a3`) the reprocess (aggregation job
> `39267bf1`) measured: RDR 12 entries / 8 unique / 4 duplicated -> 8 / 8 / 0; GEO granules 4 of 8 ->
> 8 of 8; calibrated granules 1 of 8 -> 8 of 8; no CSPP `(ERROR)` lines (was Geo and Cal controller
> failures, including 3 segfaults, rc -11). The opening granule J01004693672180 (was duplicated, 41.4 % /
> 88.3 % missing) is calibrated at 29.8 % missing. Mediterranean box: 4,279 of 10,292 cells covered by
> the first two calibrated granules (was 67 cells, 0.7 %); the southern basin stays outside the swath.
> Evidence: `.agents/tasks/sortv/pass6.md`.

**The basin is in the SatDump imagery, not in CSPP** — same split as #5. `chunk_0`
(acquisition `2026-09-06T11:47:25Z`, 9 s after AOS) renders the southern Tyrrhenian and the
Ionian side of Italy in clear daytime conditions — what #5 missed. The three sidecars agree
on lat ≈36.1–43.0°, lon ≈1.1–36.3°E, the bounding rectangle of one 30 s strip laid WSW→ENE;
it over-covers (the 36°E corner is the Black Sea coast). The coastline overlay sits on the
land edges by eye; land/sea agreement (MCC) was **not** measured.

**Verdict on the retry.** The pass improved the link budget as intended and produced clean
SatDump imagery of the target, but the calibrated-science objective failed the same way as #5:
no calibrated or terrain-corrected product covers the Mediterranean. The limit is the
geometry — the basin at the southern edge of Stockholm's reach is always in the first
granule — not the link margin, and not a pipeline regression.

Still to do:

- [ ] Measure land/sea agreement on the True Color product, as done for contacts #2 and #5
- [ ] Pull a later chunk (Gulf of Lion / Ligurian / N. Adriatic) if the area is wanted locally


---

## Contact #7 — Oregon granule-yield pass

First pass flown against the **refined pipeline** (post Well-Architected refinement,
applied 2026-10-13 — see [`ARCHITECTURE_REFINEMENT.md`](ARCHITECTURE_REFINEMENT.md)). Chosen
to **maximise granule yield** (longest, highest-elevation window) rather than to image a
target — the goal is a clean, high-volume end-to-end validation of the refined pipeline on
warm (STANDARD) data.

| Property | Value |
|----------|-------|
| **Contact ID** | `dcef1518-c454-401f-bdcd-dc2e73fe89a5` |
| **Status** | ✅ FLOWN 2026-10-17 (reserved 2026-10-13) — `verify_pass.py` OVERALL PASS, see Outcome below |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Oregon 1 (`us-west-2`) |
| **Max Elevation** | 83.06° (near-overhead — highest of all 99 offered windows) |
| **Pre-pass Start** | 2026-10-17 20:41:12 UTC |
| **Visibility Start** | 2026-10-17 20:43:12 UTC |
| **Visibility End** | 2026-10-17 20:55:14 UTC |
| **Post-pass End** | 2026-10-17 20:57:14 UTC |
| **Duration** | 12m02s (722s) — **~8.5 granules est** (longest window offered) |
| **Local solar time** | ~13:43 (daytime pass — true-colour usable, not just thermal) |
| **Mission Profile** | async DigIF (`32a1fdbb-99f1-413d-8905-436c5fccb382`) — refined SDR pipeline auto-triggers on COMPLETED |
| **Data Format** | VITA-49 DigIF (raw digitized RF, .pcap) |
| **Estimated Cost** | ~$110–130 (on-demand narrowband X-band) |
| **Scheduled By** | Manual `reserve-contact` (scheduler cron remains DISABLED) |
| **Selected From** | real AWS offer set (99 AVAILABLE windows across 5 stations), ranked by duration × elevation |

### Why this pass

Ranked #1 for granule yield of 99 real offered windows: tied-longest window (722s) with the
highest max elevation (83.06°). Granule count scales with contiguous high-SNR downlink
duration, and a near-overhead pass maximises both the visibility window and the link budget —
best conditions for complete granules across all instruments (VIIRS, ATMS, CrIS, OMPS×2). An
Ohio 10-19 window was marginally longer (802s / ~9.4 granules, 78.9°) but flies 2 days later;
Oregon was chosen for the earlier end-to-end validation.

### Outcome — FLOWN 2026-10-17, pipeline success ✅

Verified via `python scripts/verify_pass.py dcef1518-... --date 2026/10/17` → **OVERALL: PASS**.
Report saved to `output/contact-07_oregon-1_2026-10-17/verify_pass_report.{txt,json}`.

| Check | Result |
|---|---|
| Contact | COMPLETED; async pipeline auto-triggered on warm STANDARD data (no restore needed) |
| SDR execution | SUCCEEDED, 39m51s |
| Chunk metrics (REL-3) | ✅ `ChunksSucceeded=50, ChunksFailed=0` — every chunk processed (this is the original **CodeBuild** live run; the later Batch Stage-1 replay of the same contact produced 25/25 chunks — a different run, see below) |
| Products in S3 (truth) | ✅ **9/9** — True Color, Thermal IR, Day Microphysics × PNG+GeoTIFF+JSON |
| CADU / science | ✅ 415 SatDump objects + **38 SDR/GEO files** — CSPP (calibrated) branch succeeded on warm data |
| Alarms | ✅ all three OK (chunks-all-failed, products-written-zero, visualization-failed) |
| PERF-1 LUT cache | cold on this run → `sdr_luts.sh` fallback used (weekly refresh had not yet populated `lut-cache/`); expected, next run should hit the fast path |

**First clean end-to-end validation of the refined pipeline on a real pass.** High granule yield
as intended (50 chunks, full SDR product set).

### Two bugs the live run exposed (both fixed 2026-10-19)

The refined pipeline worked, but verifying this real pass surfaced two defects that plan-only
gates could not have caught — documented here as the continuous-learning record:

1. **`ProductsWritten` metric measured at the wrong moment.** The viirs orchestrator Lambda
   counted the `products/` prefix immediately after `start_build()` (dispatch), but the
   CodeBuild render writes the products minutes later — so the metric always published `0`.
   Fix: emission moved into the visualization buildspec's `post_build` phase (after
   `aws s3 sync`), plus a `cloudwatch:PutMetricData` grant on the CodeBuild service role.
   This contact's *original CodeBuild* metric is a permanent `0` (metrics can't be
   backfilled) — hence the WARN, not FAIL, in its report. (The later 2026-10-22 Batch
   re-render DID emit it: `ProductsWritten=11` satdump / `14` nasa — see below.) See
   `.kiro/skills/terraform-aws/SKILL.md` (was `aws-knowledge.md`) → "Metrics That Measure Build Output...".

2. **`verify_pass.py` used a fixed 6h metric lookback** → false FAIL when verifying a pass
   >6h after it ran. Fix: the metric window is now derived from the SFN execution times.
   Also: the tool now honours "S3 is truth, metric is corroboration" — a pass with products
   in S3 but a stale/zero metric is PASS (WARN on the metric), while zero products in S3
   stays a hard FAIL (the ba2c5446 guard).

### Re-rendered on AWS Batch — 2026-10-22 (clean-compute-pipeline validation)

Contact-7's warm data is the baseline for the CodeBuild -> AWS Batch migration (ADR-002 /
the `clean-compute-pipeline` spec). The pipeline stages were validated on it in two waves:

| Stage | Compute | Result |
|---|---|---|
| Stage 1 — chunk fan-out | AWS Batch on EC2 Spot | **25/25 chunks**, ~19 concurrent (Batch replay of the same contact; the original CodeBuild live run above reported 50 chunks — a different run/segmentation, not a discrepancy to reconcile) |
| Stage 2 — aggregation (async, `RTSTPS=on`) | AWS Batch on-demand | full run SUCCEEDED (~21 min) |
| Stage 3 — render, **satdump** branch | AWS Batch render job (dedicated viirs image), dispatched via the Lambda (`RENDER_COMPUTE=batch`) | SUCCEEDED, `ProductsWritten=11` |
| Stage 3 — render, **nasa** branch | AWS Batch render job (direct submit) | SUCCEEDED, `ProductsWritten=14` |

Verified by completion evidence (ProductsWritten emitted post-upload, `render_entrypoint.sh
complete`, fresh `products/2026/10/17/dcef1518-.../` timestamps), not just exit code. Full
record in [`CLEAN_COMPUTE_PIPELINE_HANDOFF.md`](CLEAN_COMPUTE_PIPELINE_HANDOFF.md).

---

## Contact #8 — first SYNC (demod/decode) contact: packet-format experiment

First contact on the synchronous path. Its purpose is the packet-format gate
([`SYNC_PIPELINE.md`](SYNC_PIPELINE.md), "Packet-format validation gate"): capture what the antenna
actually sends over UDP and check it against the parser. Expect RT-STPS frame sync to fail on this
first try; the raw capture in S3 is the deliverable. Flown through the shared aggregation chain
(`CADU_PREFIX=cadu`, `PN_ENCODED=true`) introduced 2026-11-20.

| Property | Value |
|----------|-------|
| **Contact ID** | `c5e93aa1-4c0e-42b6-b7bf-20669d7ef53d` |
| **Status** | ❌ FAILED (2026-11-22 11:23:59 UTC) - no data received |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Stockholm 1 (`eu-north-1`) |
| **Mission Profile** | **sync** demod/decode (`2e719f99-35f5-4720-b974-ba177036c1ee`) |
| **Pre-pass Start** | 2026-11-22 10:54:34 UTC (receiver_arm PREPASS, T-600 s) |
| **Visibility** | 2026-11-22 11:04:34 → 11:15:33 UTC (10m59s) |
| **Post-pass End** | 2026-11-22 11:17:33 UTC |
| **Max Elevation** | 74.01° (AWS) |
| **Local solar time** | ~12:20 (daytime) |
| **Data Format** | `UncodedFramesEgress` over UDP :55888 (VITA-49 Extension, layout unverified) |
| **Estimated Cost** | ~$110-130 (on-demand narrowband, $10/min at Stockholm 1) |
| **Billed** | **$0** - checked 2026-12-16: Cost Explorer has no AWS Ground Station charge for November 2026 (contacts #8 and #9 both ended FAILED); Sep $110, Oct $130, Dec $120 (#10) are billed. Not documented by AWS: observed practice |
| **Scheduled By** | Manual `reserve-contact`, user go-ahead 2026-11-20 (scheduler cron remains DISABLED) |
| **Selected From** | sync offer set 2026-11-20 (125 windows, 5 stations): earliest daytime Stockholm window ≥ 70° |

Readiness:
- ✅ 2026-11-20: wiring test of the shared aggregation job exactly as the sync state machine runs it
  (`CADU_PREFIX=cadu`, `PN_ENCODED=true`, sync output bucket, assets from the SDR bucket), on a copy
  of contact #7's SatDump frames: script fetch, assets, IAM, pristine RT-STPS config all OK; RT-STPS
  0 RDR, as expected for already-derandomized frames (the same frames give 5 RDR with
  `PN_ENCODED=false`: the PN switch reaches RT-STPS).
- ✅ 2026-11-20: async regression on contact #7 with the shared chain: 5 RDR, 6 SDR/GEO.
- ✅ 2026-11-20: receiver `/opt/scripts` install + dry arm/finish via SSM (run with operator
  credentials, not as the receiver_arm Lambda - see outcome).

Outcome (diagnosed 2026-11-23): **FAILED, no data received.** Two independent configuration
faults, each fatal on its own; neither was exercised by the dry run:

1. **Dataflow endpoint group role has no EC2 permissions.** Contact `errorMessage`: "Your Dataflow
   Endpoint Group's role is missing the necessary permissions to create Elastic Network
   Interfaces". The DFEG reuses `groundstation-noaa20-demo-groundstation-role`, whose only policy
   is the async S3 delivery (`s3:PutObject`, KMS). AWS's example role policy for a dataflow
   endpoint needs `ec2:CreateNetworkInterface`, `DeleteNetworkInterface`,
   `CreateNetworkInterfacePermission`, `DeleteNetworkInterfacePermission`, `DescribeSubnets`,
   `DescribeVpcs`, `DescribeSecurityGroups`
   ([doc](https://docs.aws.amazon.com/ground-station/latest/ug/how-it-works.dataflow-endpoint-group.html)).
   Ground Station creates that ENI only at contact time, so no dry run can catch it.
2. **The receiver never started.** The receiver_arm Lambda called `StartInstances` at 10:54:38,
   10:59:45 and 11:05:56 UTC. Each time the instance went `pending` and fell back to `stopped`
   with `Client.InvalidKMSKey`: the root volume is encrypted with the pipeline CMK
   (`70451aac-...`), and the Lambda role has no KMS permissions (`kms:CreateGrant` etc.) to start
   an instance with a CMK-encrypted volume. Operator starts worked because the admin role has
   KMS access. Each Lambda attempt also waited ~4 min on a state that had already failed.

No Step Functions execution ran (no LOS handoff). The contact is probably billed as flown (not
verified on the bill).

### Pre-contact dry run gaps (2026-11-20)

The dry run run on 2026-11-20 used operator credentials for the SSM arm/finish commands
rather than the real `receiver_arm` Lambda. That substitution hid both fatal faults.

| Deviation | Validated? | Result |
|-----------|-----------|--------|
| SSM arm/finish run as operator (admin), not as `receiver_arm` Lambda | Not validated -- same operator start that always worked | Fatal: Lambda had no KMS permissions; operator role did. Instance never reached running. |
| DFEG ENI creation (Ground Station managed, contact time only) | Cannot be validated offline | Fatal: Ground Station role had no EC2 permissions. Contact failed before AOS. |
| No real UDP stream | Known risk (REL-5) | No data -- also due to the above failures. |
| Fake contact ID | None needed (passthrough string) | n/a |

**Third fault (found during dry-run preparation, after the contact):** the receiver security
group used the Ground Station agent pattern (ingress from the Ground Station prefix list, no UDP
egress). A dataflow endpoint ENI in our subnet needs self-referencing UDP ingress and egress on
the shared SG instead *(superseded 2026-12-17: two-SG pattern, spec `d8-sg-role-split`)*. Found by reading the doc "VPC configuration with a dataflow endpoint"
(https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.vpc-configuration.html). It
would have blocked frame delivery even with the two IAM fixes. Fixed by commit `cae5ccf` on
`fix/sync-contact8-failures`; validated in the dry run by the network canary (SYNC_DRY_RUN.md
Step 1b).

Both fatal deviations are fixed in branch `fix/sync-contact8-failures` (IAM policies updated and
verified by `simulate-principal-policy` / `simulate-custom-policy`). The corrected dry run
plan -- using the real Lambda and state machine, not operator credentials -- is in
[`docs/SYNC_DRY_RUN.md`](SYNC_DRY_RUN.md).

**EventBridge FAILED event fixture:** Contact #8's FAILED event at 2026-11-22 11:23:59 UTC is
recorded in `tests/fixtures/contact8_failed_event.json` and used by task 12.2 to validate the
EventBridge `contact_failed` rule pattern matching.

---

## Contact #9 — first SYNC contact, retry of #8 (packet-format experiment)

Retry of contact #8 after the three configuration faults were fixed (branch
`fix/sync-contact8-failures`, PR #10) and the live-faithful dry run passed on 2026-11-23
([`SYNC_DRY_RUN.md`](SYNC_DRY_RUN.md) "Run log"). Same purpose as #8: capture what the
antenna sends over UDP; `raw/raw_capture.bin` in S3 is the deliverable.

| Property | Value |
|----------|-------|
| **Contact ID** | `ccc4fe43-eb79-4ac3-9ebe-80d44330908a` |
| **Status** | ❌ FAILED (2026-11-26) - DTLS handshake never answered, no frames delivered |
| **Satellite** | NOAA-20 (NORAD 43013) |
| **Ground Station** | Stockholm 1 (`eu-north-1`) |
| **Mission Profile** | **sync** demod/decode (`2e719f99-35f5-4720-b974-ba177036c1ee`) |
| **Pre-pass Start** | 2026-11-26 11:18:46 UTC (receiver_arm PREPASS) |
| **Visibility** | 2026-11-26 11:28:46 → 11:40:38 UTC (11m52s) |
| **Post-pass End** | 2026-11-26 11:42:38 UTC |
| **Max Elevation** | 80.42° (AWS) |
| **Estimated Cost** | ~$120-130 (on-demand narrowband, $10/min at Stockholm 1) |
| **Billed** | **$0** - checked 2026-12-16 in Cost Explorer (no AWS Ground Station charge for November 2026; FAILED, see contact #8) |
| **Tags** | `Purpose=first-sync-contact-retry`, `Experiment=packet-format`, `Retry-Of=c5e93aa1` |

Known risks accepted before booking (not validatable offline, see `SYNC_DRY_RUN.md`): real
VITA-49 Extension packet layout, Ground Station-side ENI creation, eu-north-1 -> eu-central-1
transport, CSPP + visualization on sync data. The network canary stays deployed so the
network check can be repeated just before PREPASS.

Outcome (diagnosed 2026-11-26 14:30 UTC): **FAILED, no frames delivered.** Contact and
dataflow `errorMessage` are both empty. The three contact #8 fixes all worked live:

- Ground Station created its ENI in our subnet at 11:13:47 UTC (CloudTrail
  `CreateNetworkInterface`, `invokedBy=groundstation.amazonaws.com`, 172.31.25.167): DFEG role
  fix OK.
- receiver_arm Lambda started the instance from stopped at 11:18:50, SSM Online at 11:19:35,
  listener armed: KMS fix and stale-state fix OK.
- The listener received 946 packets from 11:26:47 UTC to LOS (~1 per second): security group
  fix OK, end-to-end UDP path OK.

Root cause: every packet is a **DTLS 1.2 ClientHello** (`16 fe ff ... 01`, `client_version`
`fe fd`, empty cookie, ECDHE AES256-GCM/SHA384 cipher
suites), resent about once per second, ~127 bytes each (`raw_capture.bin` 120293 bytes,
`frames_extracted=0`; receiver NetworkIn ~1 KB/s, no data stream). AWS documents that dataflow
endpoint streams are DTLS-encrypted with self-signed certificates and that the receiver runs the
AWS-supplied **dataflow endpoint application** ("DDX" / Data Defender), shipped in private AMIs
shared after onboarding
([EC2 setup](https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.ec2-configuration.html),
[encryption in transit](https://docs.aws.amazon.com/ground-station/latest/ug/security.encryption-during-transit.html)).
These AMIs ARE shared with this account (owner 575398917104,
`groundstation-al2023-ddx2.6.2-ami-*`, latest 2026-11-23). Our receiver runs a plain ECS AL2023
AMI with a raw UDP socket, so the handshake was never answered and Ground Station never sent
frames. The design assumption "Ground Station sends plain VITA-49 UDP to the endpoint" was wrong
for the dataflow endpoint pattern; no dry run could see it because the canary sends plain UDP.

Evidence saved: `contacts/2026/11/26/ccc4fe43-eb79-4ac3-9ebe-80d44330908a/raw/raw_capture.bin`
(sha256 `62705a9f...`) and `logs/sync_receiver_listen.log` in the sync bucket. No state machine
ran (contact FAILED, the COMPLETED rule did not fire); the receiver was stopped manually at
14:30 UTC after the evidence was saved.

---

## Dry run DR-1 - DDX receiver, before the next sync contact (spec sync-receiver-ddx tasks 13-15)

No contact booked. Live-faithful dry run of the rebuilt receiver (rule: `.kiro/steering/delegation-and-safety.md`
"Dry runs: as close to live conditions as possible"; design section 9). Recorded BEFORE the run (task 13.1).

### Deviation table (design 9.1, updated with the cutover results)

| # | Deviation from a live contact | How it is validated otherwise | Residual |
|---|-------------------------------|-------------------------------|----------|
| 1 | No Ground Station peer: the DTLS handshake is only probed by replaying contact #9's real ClientHello | Canary `dtls_replay` of the real 143-byte datagram from the receiver subnet and security group; expected answer HelloVerifyRequest or ServerHello; negative control to a closed port expects `no_reply` | Full handshake and Ground Station client behaviour after the server hello NOT validated |
| 2 | No DDX WAN framing/packing inside DTLS | None available (a plain DTLS client cannot speak DDX framing) | DDX forwarding and the bytes it emits NOT validated (accepted risk, stated before booking) |
| 3 | Payload is synthetic VITA-49 injected at the loopback listener port, not emitted by DDX | `sync_receiver_inject.py` flag variants (7-word, shorter, trailer, context, truncated); raw tee kept | Real layout and packet-type mix NOT validated (U1) |
| 4 | PREPASS and COMPLETED arrive as direct invocation / `StartExecution`, not from EventBridge | Input shapes from the rules' input transformers; deployed patterns tested with `test-event-pattern` on 2026-12-11; EventBridge to Lambda path worked live on #9 | None material |
| 5 | FAILED path started by hand with `outcome = failed` | FAILED event recorded live on contact #8 (2026-11-22 11:23:59 UTC) is the fixture; the deployed `contact-failed-sync` rule matched it (and not COMPLETED) on 2026-12-11 | None material (gap G4 closed) |
| 6 | Contact id `dryrun-NNNN`, not a UUID | Same regex and code path; one cold start uses a UUID-shaped id | None |
| 7 | No real rate (tens of Mbit/s for about 12 min) | Optional rate-limited injection (step 5b): `UdpRcvbufErrors` and disk | Real burstiness |
| 8 | Ground Station-created ENI and the eu-north-1 to eu-central-1 transport not exercised | Proven on #9 (ENI created, 946 ClientHellos arrived); the canary uses the same subnet and security group | None new |
| 9 | Start state, principals, roles, Lambda, SSM, KMS, security group, subnet | Identical to live: `stopped` start, real `receiver_arm` Lambda and role, real instance profile | None |
| 10 | Cutover deviations: none open. Findings F1-F3 (DDX REST shape, EIP association on replacement, eth1 default route) were fixed and verified at cutover (tasks 12.4-12.6) | 12.6 evidence: health C1-C4, C6, C7 pass; C5 needs a contact tag | None |

### Preflight (task 13.2)

- [x] Deviations listed above with their validation, committed before the first dry-run action.
- [x] Receiver instance `stopped` (checked 2026-12-11).
- [x] AWS SSO session fresh (checked before the run).
- [x] The real `receiver_arm` Lambda, the real state machine, the real roles and instance profile are used; no operator credentials substituted for a principal under test. Operator credentials are used only to start the run (invoke, start-execution) and to read evidence, as an operator would.
- [x] `main` matches AWS (`terraform plan`: No changes, 2026-12-11).

### Results per row (task 15.2, run 2026-12-11; run log in [`SYNC_DRY_RUN.md`](SYNC_DRY_RUN.md))

| # | Result | Residual after the run |
|---|--------|------------------------|
| 1 | Canary `dtls_replay`: `pass`, HelloVerifyRequest (48 B, handshake type 3) from `172.31.23.74:55888` in 5.2 ms, attempt 1 (repeated at 14.7: 6.2 ms). Closed port 55999: `no_reply` | Unchanged: full handshake and Ground Station client behaviour not validated |
| 2 | Not testable; DDX `streamStatuses` now in the evidence so the first contact will show `wanProtocol`, `wanPackets*` and `dataPacketsReceived` | Unchanged (accepted) |
| 3 | All 5 flag variants: `segment.json` counters equal the injector's expectation (10 050 packets, 6 030 frames, 2 010 context, 2 010 truncated) | Unchanged (U1) |
| 4 | Shapes accepted by `receiver_arm` and the state machine; the inbox shows every expected SNS mail | None material |
| 5 | FAILED path: evidence + raw + cadu in S3, SNS mail received, no Batch job, instance stopped | None material |
| 6 | UUID-shaped id `78017f77-...` armed, captured and finished like `dryrun-NNNN` | None |
| 7 | 5b: 1.4 MB at 50 Mbit/s in 0.225 s, `UdpRcvbufErrors` 0, rcvbuf 32 MiB | Real 12-minute rate not validated |
| 8 | Not exercised (as planned) | None new |
| 9 | Every start from `stopped` through the real `receiver_arm`; time-to-ready 88.5-88.8 s (one 32.1 s) vs 600 s pre-pass | None |
| 10 | New findings F4 (journals), F6 (aggregation logs), F7 (finish log) fixed (commits `fc4afa2`, `e3cc751`, `5c929d0`, plus 14.7 `1f04132`), applied 2026-12-11 (3 in-place changes, re-plan No changes) and verified on a boot (`dryrun-0008`). F5 (AMI startup unit) recorded; F8 (chrony) closed: synced to Amazon Time Sync | None open |

**Residual risks acknowledged by the project owner before booking (R10.8), 2026-12-11:** rows 1-3 and 7.

---

## Contact #10 - first sync contact on the DDX receiver

| Property | Value |
|----------|-------|
| **Contact ID** | `16b87802-bf7a-45b3-8624-e5fc7e69516d` |
| **Status** | COMPLETED - **first sync contact to deliver data** (reserved 2026-12-12 with the owner's go-ahead; pre-checks: `main` 1e4f91b = AWS, plan No changes, receiver `stopped`, no other contact scheduled) |
| **Pre-pass / post-pass** | 11:00:44 / 11:23:45 UTC (PREPASS -> `receiver_arm` at ~11:00:44, 10 min before AOS) |
| **Ground Station** | Stockholm 1 |
| **Visibility** | 2026-12-13 11:10:44 - 11:21:45 UTC (12:10 - 12:21 CET), ~11 min |
| **Max elevation** | 80.0 deg |
| **Mission profile** | sync demod/decode `arn:aws:groundstation:eu-central-1:471112743408:mission-profile/2e719f99-35f5-4720-b974-ba177036c1ee` |
| **Receiver** | `i-01c2d0e58332a7217`, `ami-0da9217abb117f5a1` (DDX 2.6.2), `c6i.xlarge`, dataflow IP `172.31.23.74:55888` |
| **Estimated cost** | ~11 min x $10/min narrowband = ~$110 |
| **Billed** | $120.00 - Cost Explorer `EUN1-Stockholm1-Contact-Narrowband-Minute`, 12 min (11m01s rounded up to the minute), 2026-12-13 |
| **Fallback** | 2026-12-18 11:16:57 - 11:27:59 UTC, 86.4 deg |

**Readiness (before reserving).** DR-1 passed with fixes F4/F6/F7 applied and verified
(`dryrun-0008`); `main` to match AWS once PR `dryrun/dr-1` merges (the applied changes are on that
branch). Residual risks acknowledged 2026-12-11 (DR-1 rows 1-3, 7): full DTLS handshake with the
real Ground Station client, DDX framing inside DTLS, real payload layout and packet mix, real rate.

**Deviations from live conditions:** none - this is the live contact. What it validates for the
first time is exactly the DR-1 residual list above.

**Watch during the pass.** PREPASS -> `receiver_arm` time-to-ready (expect ~89 s); alarms
`sync-ddx-ready-failure`, `sync-listener-ready-failure`, `sync-receiver-ready-failure` must stay
OK (the corporate mail client files SNS mails under Promotions: watch the folder, or rely on a
second channel if added). After the pass: evidence `ddx-streamStatuses.json` (`wanProtocol`,
`wanPacketsReceived`, `dataPacketsReceived`), `segment.json` counters, then products under
`products/<date>/<contact>/` with a non-zero `ProductsWritten` after upload.

### Result (verified by evidence, 2026-12-14)

| Stage | Evidence | Result |
|-------|----------|--------|
| Ground Station | `describe-contact`: `COMPLETED`, no error | PASS |
| DDX (DTLS session) | evidence `ddx-streamStatuses.json`: `wanProtocol = IRP`, `wanPacketsReceived` 946 101, errored/lost/dropped/reordered 0, `wanRtt` 5 ms; `overviewStatus` wanQuality/ddQuality 99, `totalLost` 0 | PASS - DR-1 residual rows 1 and 2 (handshake, DDX framing) now validated |
| Listener | `segment.json`: 1 219 512 packets = 1 219 512 frames (1 024 B each, 1.25 GB), drops 0, padded 0, `contact_source = tag`, opened 11:10:39, closed 11:27:47; `UdpRcvbufErrors` 0 | PASS |
| Real payload layout (U1) | `header_stats`: every packet `type=3, C=1, T=0, TSI=1, TSF=2` (extension data packet), no context packets | Known now: residual row 3 validated |
| Real rate (row 7) | full ~11-min pass with 0 receive-buffer errors and 0 drops | PASS |
| Upload order | evidence 11:27:49, raw 11:27:49, cadu 11:27:52 (all 1.2 GiB) | PASS |
| Aggregation (shared chain) | RT-STPS: 5 RDR (RVIRS 501 MiB, RCRIS, RATMS, RONPS, ROTCS); CSPP: 75 SDR/GEO files, 3 VIIRS granules (t1116106, t1119003, t1120261); logs now also in CloudWatch (F6 fix) | PASS |
| Visualization (1st) | render Batch job `7c62976d-...` killed, exit 137 (OOM at 16 GiB) during the GeoTIFF export of the "true colour" (really the I1/I2/I3 false colour, now `false_color`) after the PNG was written; nothing uploaded. Execution still shows SUCCEEDED (`StartVisualization` only dispatches) | FAIL - finding F9 |
| Visualization (re-run 2026-12-14, `ENABLE_GEOTIFF=false`) | job `7d5109aa-...` exit 0, "2 succeeded, 0 failed"; `products/2026/12/13/16b87802-.../` "true colour" (I1/I2/I3 = false colour; real M5/M4/M3 true colour rendered locally 2026-12-15, see viirs-true-colour render-report) + thermal PNG and JSON (4 files, 13:20:53 UTC); log "ProductsWritten metric published: count=4" | PASS (PNG only) |

**Observations and findings.**
- **F9 (render OOM).** GeoTIFF export of a wide high-latitude swath (lat 53.8-81.6, lon -36.6 to 65.0)
  exceeds 16 GiB and the kill loses the already-written PNG. Fix in progress on `fix/render-geotiff-oom`
  (render image rebuild needed).
- **Imagery quality.** Geolocation of the thermal composite is **NOT verified** (correction
  2026-12-14: an earlier version of this entry said it was correctly geolocated; that was inferred
  from the coastline overlay, which the renderer draws independently of the data and therefore
  proves nothing). The data shows no land/sea or cloud edge that can be matched to a coastline, and
  the granule blocks are offset from each other with straight-edged steps (around 10 W-0 and near
  Oslo), which points to a geolocation or mosaicking fault (precedent: contact #5, where the renderer
  mirrored the geolocated grid). To verify against the GEO lat/lon arrays, the predicted ground track
  and an independent reference image.
  **Verified 2026-12-14 (read-only investigation):** the GEO data IS correctly geolocated - GEO nadir
  column within 2.0 km of the onboard `SCPosition` ephemeris and 1.5 km of SGP4 with a fresh TLE;
  coarse agreement with the NASA GIBS VIIRS I5 daily mosaic. The blocks, stripes and steps are
  renderer/reader faults: (a) only fill code 65535 is masked, so 65533 (bow-tie deletion, 12.9 % of
  each M15 granule) and 65534 (missing scans) render as ~381 K; (b) granules are concatenated across a
  real 85 s / 557 km gap and `pcolormesh(shading="auto")` stretches the edge rows into it; (c) granule
  metadata is read from the HDF5 root instead of `/Data_Products/<product>/<product>_Gran_0`.
  **Coverage:** the RDR holds all 8 granules from 11:10:30; CSPP SIGKILLed the geo controllers of 5 of
  them (`-p 4` on the 16 GiB aggregation container; OOM likely, not confirmed), so the loss is NOT the
  contact #5/#6 mechanism (chunk-order bug, fixed by `sort -V`) and is recoverable from `rdr/`. The true-colour composite is not
  usable: mid-December, most of the swath north of ~67 N is in polar night, and it renders as
  rectangular granule blocks with striping and a saturated band. Both carry fill-value blocks (dark red
  in thermal), visible granule seams, and the title metadata reads `unknown / Orbit 0` (the CSPP SDRs
  lack `N_Granule_ID`). To be addressed in the render, separately from F9.
- **Granule coverage.** The VIIRS RDR spans 11:10:28-11:21:50 but CSPP produced granules only from
  11:16:10; the opening part of the pass was dropped again. Cause here: the CSPP geo controllers were
  SIGKILLed at `-p 4` (see Coverage above), not the #5/#6 chunk-order bug (this is a sync contact; OOM likely, not confirmed). The last granule's I/M band files are near-empty (32 KB).
- **Counter mismatch.** DDX `dataPacketsReceived` 937 576 vs listener 1 219 512 packets with no drops:
  the meaning of the DDX counter is not established.
- Products land in the sync bucket (`groundstation-noaa20-sync-output-471112743408`), not the async SDR bucket.

---

## Dry run DR-2 - SG and DFEG role split (spec d8-sg-role-split, tasks 5-9)

No contact booked. Live-faithful dry run of the D8 change (rule: `.kiro/steering/delegation-and-safety.md`
"Dry runs: as close to live conditions as possible"; design section 8).

> **Procedure deviation (recorded 2026-12-16).** Task 5.1 requires this deviation table to be
> committed BEFORE the first run action. It was written AFTER the Step A part of the run (canary replay,
> cold start, FAILED path and policy simulation). The table below is the design 8.2 table unchanged; none
> of its rows was altered by the results. A second deviation: the Step A cold start used the contact id
> `dryrun-d8a-0001` instead of the spec's `dryrun-D8-A1` (same code path; row 6). For Step B the table
> exists before the run, as required.

### Deviation table (design 8.2)

| # | Deviation from a live contact | How it is validated otherwise | Residual |
|---|-------------------------------|-------------------------------|----------|
| 1 | Ground Station's assumption of the new role (trust conditions `aws:SourceAccount`, `aws:SourceArn`) and the X-ENI creation cannot be triggered before a contact (CloudTrail: role use only at contact time) | Trust policy equal to the AWS example form; `iam get-role`; `simulate-principal-policy` of the seven actions (permissions only; trust and condition keys are not evaluated by it); CloudTrail precedent of earlier sync contacts gives the exact calls and request shape (`subnetId`, `groupSet`, no tags) the policy was written against | **Real.** Evaluation of the trust conditions and of the scoped ARNs at contact time. Failure mode: contact `FAILED` before AOS with no X-ENI (earlier FAILED sync contacts were not billed [practice]; AWS does not state it). Handled by the evidence path and the rollback R7 |
| 2 | The canary is a Lambda Hyperplane ENI, not the X-ENI | Same subnet, same SG (endpoint SG) as the X-ENI will wear, same destination and port; CloudTrail shows the X-ENI's `groupSet` is the DFEG's SG list | The X-ENI's own placement is row 1; no other residual |
| 3 | No real long flow: tracking behaviour over minutes with the reverse pair and the 30 s idle timeout is not exercised | Reverse pair kept (D-2); under the old self rules the same bidirectional semantics carried a full pass (1.2 M packets, 0 drops) [practice] | Low. Same semantics, narrower peers |
| 4 | No real Ground Station DTLS client in DR-2 (canary replays the recorded ClientHello) | The real handshake and DDX framing were validated live; this change alters only which sources may reach UDP 55888 | None new, except row 1 |
| 5 | PREPASS and the state machine are started by direct invocation, not EventBridge | As DR-1 row 4 (event shape derived from the rule transformers; rules matched with `test-event-pattern`) | None new |
| 6 | Contact id `dryrun-...` | Same code path as DR-1 | None |
| 7 | Step C removes the ENI statements from the role the async path uses; no async contact is exercised | `simulate-principal-policy`: S3 `PutObject` on the reception bucket and KMS actions remain `allowed` | Low. The next async contact is the live proof |
| 8 | Start state, principals, roles, Lambda, SSM, KMS, subnet, instance | Identical to live: `stopped` start, real `receiver_arm`, real roles | None |

### Preflight record (task 5.2, reconstructed 2026-12-28)

This checklist was not written down before the Step A run (task 5.2 was left open). It is reconstructed from
the run record below and is labelled as such; nothing here is backdated.

| Preflight item | What the record shows |
|---|---|
| Deviations listed with their validation | The table above (written after the Step A run, see the procedure note at the top of this entry) |
| Receiver `stopped` at the start | Every cold start began from `stopped`: `dryrun-d8a-0001`, `dryrun-D8-A2` (script printed "start state: stopped"), `dryrun-D8-B1`, `dryrun-D8-C1` |
| Credentials fresh | All runs used the `AWSAdminAccess-471112743408` profile; the first 7.3 attempt aborted on an expired token before any AWS call, then ran after a new login |
| Real principals and triggers | Real `receiver_arm` Lambda, real network canary, real state machine started with `outcome = failed`; operator credentials only invoked them and read the evidence |
| No contact reserved during changes | Freeze checks: 0 contacts on every profile before Step B (task 8.1, and again just before the apply) and Step C (task 13.1); the Step A check (task 6.1) is not separately recorded |

### Step A (tasks 6-7), 2026-12-16

- **Agreement (6.1):** the owner answered "apply" to the Step A plan summary (5 add, 2 change, 0 destroy).
- **Apply (6.2-6.3):** saved plan applied, plan file deleted; re-plan = No changes. New endpoint SG
  `sg-0e2a34995c3538b13` (UDP 55888 in and out to the instance SG `sg-0700b5a896be51fd0` only); the
  instance SG gained the UDP 55888 pair (self rules and 443 egress kept until Step C); role
  `groundstation-noaa20-demo-groundstation-dfeg-role` created, unused until Step B; canary Lambda on the
  endpoint SG. DFEG, mission profile, instance and ENIs untouched.

| Task | Check | Evidence | Result |
|------|-------|----------|--------|
| 7.1 | Canary `dtls_replay` from the endpoint SG | 48-byte HelloVerifyRequest from `172.31.23.74:55888` in 4.9 ms; closed port 55999 -> `no_reply` | PASS |
| 7.2 | Real `receiver_arm` cold start from `stopped` (`dryrun-d8a-0001`) | time to ready 88.8 s (DR-1: 88.6 s), health OK | PASS |
| 7.3 | FAILED path, `dryrun-D8-A2` (real `receiver_arm` 88.7 s; 5 `seven_word` datagrams injected over SSM; real state machine, `outcome = failed`) | Execution SUCCEEDED via `FinishReceiver` -> `StopReceiver` -> `RouteByOutcome` -> `NotifyEvidence` -> `FailedContactHandled`; S3 `contacts/2026/12/16/dryrun-D8-A2/`: `evidence/evidence.tar.gz` 22:32:44, `raw/raw_capture.bin` 780 B 22:32:44, `cadu/combined.cadu` 640 B 22:32:45, `logs/sync_receiver_finish.log` (sizes match the injector's expected 780 / 640 B); SNS publish returned a MessageId (mailbox receipt not checked); 0 Batch jobs on `groundstation-noaa20-agg-queue` since the start; instance `stopped` | PASS |
| 7.4 | `simulate-principal-policy` on the new role (18 cases) | The 7 actions `allowed` in scope (ENI create on `network-interface/*`, the receiver subnet `subnet-06696708fc235f51e` and the endpoint SG; ENI permission create/delete; ENI delete; 3 Describe in eu-central-1). `implicitDeny`: ENI create on another subnet and on the instance SG, ENI delete and Describe in us-east-1, `ec2:RunInstances`, `ec2:ModifyNetworkInterfaceAttribute`, `s3:GetObject`/`s3:PutObject` on the reception bucket, `kms:Decrypt`. Trust policy read back: `groundstation.amazonaws.com`, `aws:SourceAccount` 471112743408, `aws:SourceArn` like `arn:aws:groundstation:eu-central-1:471112743408:dataflow-endpoint-group/*`. The simulator evaluates permissions only, not the trust conditions (row 1) | PASS (permissions); trust = row 1 |

### Step B (task 8), 2026-12-17

- **Freeze check (8.1, re-run just before the apply):** 0 contacts in SCHEDULED, SCHEDULING, PREPASS,
  PASS, POSTPASS on any profile from now-1 h to now+6.9 days; one DFEG; receiver `stopped`.
- **Plan (8.3):** 1 to add, 0 to change, 1 to destroy: the DFEG replaced on `endpoint_details`
  (role `groundstation-role` -> `groundstation-dfeg-role`, SG `sg-0700b5a896be51fd0` ->
  `sg-0e2a34995c3538b13`); subnet, endpoint name, address, MTU and tags unchanged. No output change
  (the DFEG ARN is a module output only). Checkov: 17 failures, none on a D8 resource (pre-existing,
  follow-up). Guard tests 745 passed, 3 skipped; the two Step B tests fail on the Step A code.
- **Agreement (8.4):** the owner answered "Apply step B plan" to the plan summary.
- **Apply (8.5):** saved plan applied; old group `da5e60d9-...` destroyed in 1m04s, new group
  `54bc20f0-c9ad-4a07-9d08-e7e87add97f1` created in 51s (gap about 2 min, no contact reserved). Plan
  file deleted. Re-plan on the branch: No changes.

| Task | Check | Evidence | Result |
|------|-------|----------|--------|
| 8.6 | New DFEG read back | `get-dataflow-endpoint-group`: `HEALTHY`, role `groundstation-noaa20-demo-groundstation-dfeg-role`, SG `sg-0e2a34995c3538b13`, subnet `subnet-06696708fc235f51e`, endpoint `groundstation-noaa20-demo-sync-endpoint` `172.31.23.74:55888`, MTU 1500, pre/post 120/120 (not set in code; service default matches the old group) | PASS |
| 8.6 | Exactly one group | `list-dataflow-endpoint-groups` = `54bc20f0-...` only | PASS |
| 8.6 | Mission profile unchanged | `get-mission-profile` sync: same edge (demod/decode `UncodedFramesEgress` -> dataflow-endpoint config `fa7724f4-...`), min duration 300 s | PASS |
| 8.6 | Offers for the sync profile | `gs_list_sync_contacts.ps1`: AVAILABLE offers on Cape Town 1 (16), Hawaii 1 (17), Ohio 1 (24), Oregon 1 (34), Stockholm 1 (40); Ireland 1 and Singapore 1 none (not onboarded) | PASS |
| 8.6 | Cold start `dryrun-D8-B1` | real `receiver_arm` from `stopped`: time to ready 88.6 s | PASS |
| 8.6 | Canary replay | port 55888: `pass`, 48-byte HelloVerifyRequest (type 3) from `172.31.23.74:55888` in 7.3 ms; port 55999: `no_reply` | PASS |
| 8.6 | End state | receiver stopped by the operator after the replay, `stopped` | PASS |

Contacts may be reserved again (by the owner). Residual row 1 still applies: the trust conditions and
the X-ENI creation under the new role are only exercised at the first contact (watch CloudTrail at
PREPASS, about 14 minutes before AOS).

**Residuals acknowledged (9.2), 2026-12-17:** the owner answered "I've read. Let's book." to the
statement of residual row 1, its failure mode (contact FAILED before AOS, billing not guaranteed) and
the rollback (one reviewed apply back to the old role and SG).

---

## Contact #11 - first sync contact after D8 Step B (night pass)

| Property | Value |
|----------|-------|
| **Contact ID** | `b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3` |
| **Ground station** | Stockholm 1 |
| **Mission profile** | sync (demod/decode) `2e719f99-35f5-4720-b974-ba177036c1ee` |
| **AOS / LOS (UTC)** | 2026-12-18 01:23:32 / 01:36:02 (12 min 30 s, billed 13 min, about $130 narrowband) |
| **Pre-pass / post-pass (UTC)** | 01:13:32 / 01:38:02 |
| **Max elevation** | 87.04 deg |
| **Reserved** | 2026-12-17 by the orchestrator on the owner's instruction ("Book B"), tag `Purpose=d8-first-contact-night`; read back `SCHEDULED` |
| **Purposes** | (1) first live use of the dedicated DFEG role and endpoint SG (DR-2 residual row 1; gate for D8 Step C); (2) night data for a side-by-side Polar2Grid trial of the night products (Night Microphysics, night fog), run outside the pipeline |

**Watch points (spec task 12.1):** CloudTrail `CreateNetworkInterface` and
`CreateNetworkInterfacePermission` by `AWSGroundStationSession` under
`groundstation-noaa20-demo-groundstation-dfeg-role`, `groupSet` = `sg-0e2a34995c3538b13`, expected
about 14 minutes before AOS (about 01:09 UTC); X-ENI in `describe-network-interfaces`;
`describe-contact` `COMPLETED`; `ddx-streamStatuses.json` and `segment.json` in the evidence; frames in
S3; `DeleteNetworkInterface` after the post-pass. `AccessDenied` or no X-ENI = R7.3 (no Step C;
rollback proposal).

**Imagery expectation:** a night pass, so the reflective bands (true colour, I1/I2/I3 false colour)
will be dark or empty; the thermal composite and the DNB are the meaningful products.

### Result (verified by evidence, 2026-12-18)

| Stage | Evidence | Result |
|-------|----------|--------|
| Ground Station | `describe-contact`: `COMPLETED`, no error | PASS |
| **D8: X-ENI under the new role** | CloudTrail 01:08:43 UTC (about 14.8 min before AOS): `CreateNetworkInterface` by `groundstation-noaa20-demo-groundstation-dfeg-role`, `groupSet` = `sg-0e2a34995c3538b13`, subnet `subnet-06696708fc235f51e`, ENI `eni-0c29ae917e8948dd0`, no error; `CreateNetworkInterfacePermission` same time, same role, no error; `DeleteNetworkInterface` of the same ENI 01:41:54 UTC by the same role | **PASS - DR-2 residual row 1 validated live (trust conditions and scoped ARNs accepted)** |
| DDX (DTLS session) | `ddx-streamStatuses.json`: `wanProtocol = IRP`, errored/dropped/reordered/duplicated/lost 0, `wanRtt` 5 ms | PASS |
| Listener | `segment.json`: 1 382 478 packets = 1 382 478 frames (1.42 GB), drops 0, padded 0, `contact_source = tag`, opened 01:23:27, closed 01:42:04 | PASS |
| Upload | evidence, raw (1.45 GB) and cadu (1.42 GB) at 01:42 UTC | PASS |
| Aggregation (shared chain) | RT-STPS: RVIRS 266 MB, RCRIS, RATMS; CSPP: 234 SDR/GEO files; `sdr_status.json`: 10 granules, 9 ok, 1 failed (`partial`). The failed granule `J01004782289378` is the first of the pass: `ProSdrViirsGeoController` "CMN GEO set up ephemeris and attitude failure" (not an OOM kill) | PARTIAL |
| State machine | `AggregationDegraded` guard -> execution FAILED by design ("partial products uploaded and rendered, see SNS"), after `MarkGranulesLost` and `StartVisualization` | Expected behaviour of the guard |
| Visualization | `products/2026/12/18/b02cfe5a-.../`: thermal PNG (2.9 MB), GeoTIFF (400 MB), JSON, 02:16 UTC; orbit 47056, lat 33.0-82.7, lon -33.6 to 74.0; no reflective composite (night pass) | PASS (thermal) |
| Receiver end state | `stopped` | PASS |

**Observations.**
- The opening-granule loss here is the sync mechanism, not the async one of #5/#6: a geolocation set-up
  failure on ephemeris/attitude for the first granule (diary gap 72.2 s). See "Opening-granule loss: two
  mechanisms" at the end of this file.
- `ProductsWritten`: 3 at 02:16 UTC, after the upload (rechecked 2026-12-18). The first query returned
  nothing because it used `--dimensions Name=ContactId,Value=<id>`: the render job had published the
  metric with the malformed dimensions `Name=ContactId` and `Value=<id>` (see "Metric dimension fix,
  2026-12-22" at the end of this file). Querying `Name=Name,Value=ContactId Name=Value,Value=<id>`
  returns the datapoints; the 2026-12-18 daily sum is 28 (several render runs that day). So the metric was never missing.
- The published thermal GeoTIFF was re-rendered 2026-12-18 10:57 UTC with the swath-footprint mask (the
  first render held about 20 % interpolated cells outside the swath); `ProductsWritten` 3 again.
- D8 gate for Step C (task 12.1): **met.** Step C needs its own plan, agreement and apply (second PR).

### DR-2 Step C (task 13), 2026-12-18

- **Gate (12.1):** met by contact #11 (X-ENI created and deleted by the new role in the endpoint SG).
- **Freeze check (13.1, all profiles, just before the apply):** 0 contacts in SCHEDULED/SCHEDULING/PREPASS/PASS/POSTPASS from now-1 h to now+6.9 days.
- **Plan (13.2):** targeted on `module.sync_pipeline[0].aws_security_group.receiver` and
  `module.security.aws_iam_role_policy.groundstation` (this branch does not contain the Polar2Grid
  trial module applied from `feat/p2g-side-by-side`; an untargeted plan would propose destroying it).
  0 to add, 2 to change, 0 to destroy: the two `self = true` UDP 55888 rules removed; statements
  `DataflowEndpointEni` and `DataflowEndpointDescribe` removed; S3 and KMS statements unchanged.
- **Agreement (13.3):** the owner answered "Apply Step C plan."
- **Apply:** 0 added, 2 changed, 0 destroyed; plan file deleted; targeted re-plan No changes.

| Check | Evidence | Result |
|-------|----------|--------|
| Shared role (async S3 recording) | `simulate-principal-policy` on `groundstation-noaa20-demo-groundstation-role`: `s3:PutObject` and `s3:GetBucketLocation` on the reception bucket, `kms:GenerateDataKey` and `kms:Decrypt` on the pipeline key `allowed`; `ec2:CreateNetworkInterface`, `CreateNetworkInterfacePermission`, `DeleteNetworkInterface`, `DescribeSubnets` `implicitDeny` (8/8) | PASS |
| Instance SG `sg-0700b5a896be51fd0` | ingress UDP 55888 from `sg-0e2a34995c3538b13`; egress UDP 55888 to `sg-0e2a34995c3538b13`, TCP 443 to 0.0.0.0/0; no self rule | PASS |
| Endpoint SG `sg-0e2a34995c3538b13` | ingress and egress UDP 55888 with `sg-0700b5a896be51fd0` only | PASS |
| Cold start `dryrun-D8-C1` | real `receiver_arm` from `stopped`: 88.8 s | PASS |
| Canary replay | 55888: `pass`, 48-byte HelloVerifyRequest from `172.31.23.74:55888`, 6.6 ms; 55999: `no_reply` | PASS |
| End state | receiver `stopped` | PASS |

Residual: the async path (S3 recording under the shared role) is proven only by simulation until the
next async contact (deviation row 7).

---

## Opening-granule loss: two mechanisms

The first granule of a pass has been lost in two unrelated ways. They differ in path, cause, evidence and
fix. Do not merge them.

### Async path (contacts #5, #6, #7): chunk-order bug, fixed

- **Cause (measured):** the aggregation concatenated numbered chunk directories with a plain `sort`
  (`chunk_1, chunk_10, chunk_2, ...`). The stream reached RT-STPS out of order, the RDR carried
  duplicated granule IDs, and CSPP failed on them (`SDR_PREREQ_ABSENT`, Geo and Cal controller failures,
  segfaults rc -11 and SIGKILL rc -9).
- **Fix:** `sort -V` (PR #46, merge `48895a3`). Reprocessed 2026-12-21, same method on all three:

| Contact | RDR entries / unique / duplicated, before | after | GEO granules, before -> after | Calibrated granules, before -> after |
|---|---|---|---|---|
| #5 `ba2c5446` | 12 / 8 / 4 | 8 / 8 / 0 | 4 of 8 -> 8 of 8 | 1 of 8 -> 8 of 8 |
| #6 `8fb38af8` | 12 / 8 / 4 | 8 / 8 / 0 | 4 of 8 -> 8 of 8 | 1 of 8 -> 8 of 8 |
| #7 `dcef1518` | 13 / 9 / 3 | 9 / 9 / 0 | 2 of 9 -> 9 of 9 | 0 of 9 (latest generation) -> 9 of 9 |

  `sdr_status.json` after: `complete`, 0 failed on all three. Recovery exceeded the expected one (#7: 3 of
  9 expected, 9 of 9 obtained): the SIGKILL/SIGSEGV losses came from the same duplicates. Evidence:
  `.agents/tasks/sortv/pass5.md`, `pass6.md`, `pass7.md`.
- The old claim that this loss was inherent to imaging the Mediterranean from Stockholm is wrong. Geometry
  only limits the southern basin (south of 40 N east of 6 E stays outside the swath).

### Sync path (DDX receiver, contact #11 `b02cfe5a`, and async `1ae80d1d`): diary gap, open

`[practice]` (undocumented by AWS; measured on our passes, internal rule inferred from logs, not from source).

- **Symptom:** the first granule fails in `ProSdrViirsGeoController` after about 3 s with `CMN GEO set up
  ephemeris and attitude failure`. 0 of 26 products for that granule; the other granules are fine.
- **Mechanism:** the link opens late in the first granule, so the spacecraft diary (APIDs 0/8/11, on-board
  ephemeris and attitude) starts well after the granule start (72.2 s on #11, 73.9 s on `1ae80d1d`). A diary
  gap above `Stage1GapLength = 30 s` (J01 `PRO_CMN_GEO_CFG`) sends the granule to Stage 2, the SGP4 fill. In
  the debug re-run the controller log shows `detectAndFillGaps: Stage 2 - ERROR calculating the predicted
  ephemeris data` on the first predicted point (5 s into the 120 s geo window, before any diary data).
  Gaps of 5.7 s and 10.0 s processed fine.
- **Not:** RT-STPS routing, granulation, stale TLE or polar-wander files, or OOM.
- **Why Stage 2 fails on a leading gap** is not proven `[unverified]` (compiled binary).
- Evidence: `.agents/tasks/opening-granule/report.md` and `debug-report.md` (one-granule debug job
  `fe684e97`).
- Loss is partly inherent (70.8 s of the granule never received) and partly fixable (the 14 s received).
- The async #5/#6 failures are not this mechanism: their diary gaps were 16.8 s and 16.0 s, below 30 s.

## Metric dimension fix, 2026-12-22

`put-metric-data --dimensions "Name=X,Value=Y"` stored two dimensions (`Name`=X and `Value`=Y) instead
of X=Y. Affected: `ProductsWritten` and `VisualizationFailed` from the render job (namespace
`SDRPipeline`, `ContactId`), and `OptDriftDetected` from the two SSM drift documents (`InstanceId`).
Fix: PR #48, merge `5a38636`. Alarm design and the full table: [`OPERATOR_RUNBOOK.md`](OPERATOR_RUNBOOK.md)
("Alarm inventory").

**Where the old datapoints are.** Datapoints published before the fix sit under the malformed
dimensions, not under `ContactId`. Query them with `--dimensions Name=Name,Value=ContactId
Name=Value,Value=<id>`. Checked with `get-metric-statistics` on 2026-12-22 (daily `Sum`):

| Contact | Datapoints under `Name=ContactId` / `Value=<id>` |
|---------|---------------------------------------------------|
| #5 `ba2c5446` | 18 on 2026-12-21 (reprocessing, PR #46) |
| #6 `8fb38af8` | 18 on 2026-12-21 (reprocessing) |
| #7 `dcef1518` | 25 on 2026-10-22 and 15 on 2026-10-23 (Batch re-renders), 18 on 2026-12-21 (reprocessing) |
| #10 `16b87802` | 2026-12-14 to 2026-12-18: 16, 6, 9, 4, 9 (render runs; the daily sums mix several runs) |
| #11 `b02cfe5a` | 28 on 2026-12-18 (daily sum of the render runs of that day) |

Contacts #8 and #9 and the early contacts have no `ProductsWritten` series in the account. A query
with `Name=ContactId,Value=<id>` returns nothing for any of these contacts: that is the query form,
not a missing metric. Datapoints under the correct `ContactId` dimension start with the 2026-12-22 test.

**Record, 2026-12-22 (applied after the owner agreed to the plan: 1 add, 4 change, 0 destroy).**
- Alarms: `groundstation-noaa20-viirs-products-written-zero` is now a Metrics Insights `MIN` over
  `SCHEMA(SDRPipeline, ContactId)`, period 3600. New alarm `groundstation-noaa20-viirs-render-failed`
  (`MAX` of `VisualizationFailed`). The two SSM documents `groundstation-noaa20-opt-drift-check` and
  `-sync-opt-drift-check` now publish `InstanceId=$INSTANCE_ID`; the `viirs_orchestrator` Lambda was updated. Re-plan: No changes.
- Render image rebuilt from `main` `5a38636`: CodeBuild `f766e67e-6e41-477f-b2f1-1d8336ac2305`, ECR
  `groundstation-noaa20-viirs-visualization` pushed 2026-12-22 12:50:20 UTC. Polar2Grid image build
  `fa009f2e-4843-4a17-a1b4-d81cd3a86e79` pushed 12:51:03 UTC.
- Data-path test, about 12:52 to 12:58 UTC, under the test ContactId `alarmtest-202612221252`:
  `ProductsWritten=3`, `VisualizationFailed=0`, and `OptDriftDetected=0` for both instance ids. The
  alarms' own queries and dimensions returned the datapoints. All four alarms stayed `OK`.
- Live firing test, 2026-12-22 14:08:55Z, contact id `alarmtest-live-202612221408` (`ProductsWritten=0`,
  `VisualizationFailed=1`): `viirs-products-written-zero` went OK to ALARM at 14:10:12Z, `viirs-render-failed` at
  14:10:19Z, SNS action executed for both. PASSED. The two `OptDriftDetected` alarms were not fired live (period
  86400 s); data path verified only. No OK actions exist, so the alarms returned to OK silently: `viirs-products-written-zero` at 17:09:12Z and
  `viirs-render-failed` at 17:09:19Z (about 3 h after they fired, read from `describe-alarm-history` on 2026-12-23;
  an earlier note here said about an hour, which was an expectation, not a measurement). Recovery at period
  3600 was about 3 h -- this is the **old behaviour before the period change**.
- Not covered by design: a render that dies before it publishes (missing data is not a breach), and
  detection delay of up to about 60 minutes on the two render alarms.

## Alarm hardening, 2026-12-29

Applied from branch `chore/alarm-ok-actions` (plan 0 add / 6 change / 0 destroy; re-plan: No changes):
- OK actions added to 4 alarms: `viirs-products-written-zero`, `viirs-render-failed`,
  `aggregation-opt-drift`, `sync-receiver-opt-drift`.
- Both hourly alarms (`viirs-products-written-zero`, `viirs-render-failed`): period 3600 -> 300, same
  Metrics Insights query.
- Both SSM drift-check documents: IMDSv2 token added, empty-value guard (`exit 1` if `INSTANCE_ID` or
  `REGION` empty), `InstanceId=$INSTANCE_ID` (was broken: empty string since 2026-12-11).

**Live firing test 2, 2026-12-29** (contact id `alarmtest-live2-202612291521`):
- Zero #1 at 15:21:53Z: `viirs-products-written-zero` ALARM at 15:22:33Z (40 s), `viirs-render-failed` ALARM
  at 15:23:01Z (68 s). SNS action executed on both.
- Zero #2 at 15:31:25Z (T0+10 min, while both alarms still in ALARM): no new notification (second event
  inside the red window; alarms act on state transitions, not repeats).
- Recovery to OK: OK actions executed at 15:47:01Z (`products-written-zero`) and 15:47:33Z
  (`render-failed`) -- about 25 min after zero #1 and about 16 min after zero #2 reset the evaluation
  window. OK emails received.
- Zero #3 published hours later (after full recovery): both alarms went to ALARM again in about 1 min,
  SNS action executed; self-recovered about 25 min later with OK emails.

**Drift check (sync receiver), 2026-12-29** (cold start `dryrun-alarms-drift1`, ~15:23Z):
- State Manager association ran by itself at 15:24:28Z. Command `fb209ef4-03a7-4432-b173-0b8ac2625046`
  status `Success`, output "Receiver scripts, units and saved stream intact -- no drift".
  `OptDriftDetected` datapoint 0.0 at 15:24Z, `sync-receiver-opt-drift` alarm OK.
- First successful run. The previous six runs (2026-12-11 to 2026-12-18) all Failed: the SSM document
  called IMDS without an IMDSv2 token, so `INSTANCE_ID` and `REGION` were empty, and the CloudWatch
  endpoint was invalid. Association showed `Success` with an empty `ResourceCountByStatus`; no metric was
  ever published; no alarm fired. See `.kiro/steering/aws-knowledge.md` ("SSM Documents on Instances
  With IMDSv2 Required").
- Not yet proven: the aggregation instance's drift check (instance was not started for this test; no
  command invocation history). Prove at its next cold start or by an explicit start.