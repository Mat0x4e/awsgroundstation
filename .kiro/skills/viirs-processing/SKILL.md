---
name: viirs-processing
description: Verified VIIRS / NOAA-20 SDR processing and rendering facts from this project's contacts (CSPP SDR, the NASA render branch, scripts/viirs/**, the render Batch job). Use when working on CSPP parallelism or lost granules, uint16 fill codes in SDR files, geolocation validation (never from a coastline overlay), matplotlib pcolormesh/imshow with swath data (granule time gaps, finite coordinates, per-pixel geometry), true vs false colour labelling (M5/M4/M3 vs I1/I2/I3), destriping, SDR reflectance normalisation, swath or cloud edges that look like renderer cuts, render GeoTIFF export out-of-memory, or metrics such as ProductsWritten that count a shared prefix.
---

# VIIRS processing and rendering - protogroundstation

Project-verified learnings from the NOAA-20 contacts (mainly contact #10, 2026-12-13), in
symptom / incorrect / correct / why / rule form. Entries are moved verbatim from the former
`.kiro/steering/aws-knowledge.md` (split decided 2026-12-16).

## Ownership and cross-references

- **This skill owns the reasoning** (why a check is needed, what the numbers were).
  `.kiro/skills/validate-a-pass/SKILL.md` owns the **procedure** to verify a pass (commands, expected
  products, `scripts/verify_pass.py`, `scripts/verify_geometry.py`). The two geometry checks it names
  (GEO nadir vs `SCPosition`; M15 fill leak after masking codes >= 65528) are explained here, in
  "Geolocation" and "uint16 Fill Codes".
- **Labelling**: the product names and sidecar `mode` strings the verification skill lists follow
  "Label a Composite by Its Bands" below; if they ever disagree, this entry and the code win.
- **Image rebuilds** for render changes (`scripts/viirs/**` is baked in the image):
  `.kiro/skills/rebuild-image-from-branch/SKILL.md`. The "Render Batch job" entry below is about memory
  and the salvage upload, not the rebuild.
- **Batch/IAM/AWS plumbing** (awslogs, launch templates, Spot): `.kiro/skills/terraform-aws/SKILL.md`.
- **Ground Station reception** (DDX, dataflow endpoint): `.kiro/skills/aws-ground-station/SKILL.md`.
- Cross-cutting rules (verify by evidence, stubs must reject invalid arguments, captured fixtures):
  `.kiro/steering/aws-knowledge.md`.

---
## CSPP SDR -- Geo Controllers SIGKILLed Under Parallelism; a Green Aggregation Job Hides Lost Granules

**Symptom**: Contact #10 (2026-12-13): the aggregation Batch job ended SUCCEEDED / exit 0, but `cspp_sdr.log` shows `ProSdrViirsGeoController.exe failed ... CalledProcessError(-9, ...)` for 5 of 8 granules ("0 out of 26 products produced") and the final line `8 out of 8 granules processed, 3 successfully`. `describe-jobs` carried `reason: "OutOfMemoryError: Container killed due to memory usage"` on a SUCCEEDED job. The render then covered only 3 granules.

**Incorrect pattern (❌)**:
```bash
viirs_sdr.sh --work-dir "$WORK_DIR/sdr" -p 4 "$VIIRS_RDR" >> "$CSPP_LOG" 2>&1   # 4 concurrent controllers
# job status / exit code treated as proof the granules were produced
```

**Correct pattern (✅)**:
```bash
viirs_sdr.sh --work-dir "$WORK_DIR/sdr" -p 2 "$VIIRS_RDR" >> "$CSPP_LOG" 2>&1   # ~6 GiB margin in 16 GiB
# then parse the LAST "N out of M granules processed, K successfully" line,
# upload logs/sdr_status.json (metadata sdrstatus=complete|partial|unknown) AFTER the SDR upload,
# and emit SDRPipeline/SdrGranulesFailed (ContactId) = M-K, best effort.
```

**Why it happens**: each geo+cal controller peaks at roughly 4-5 GiB (bound from one run, not measured). Four concurrent ones exceeded the 16384 MiB container limit and the kernel OOM killer took the children (exit -9), not the entrypoint. CSPP logs "Continuing..." and exits 0, so Batch reports SUCCEEDED. Exit codes and job status say nothing about granule counts: verify by evidence (the CSPP summary, the products). The entrypoint keeps exit 0 on a partial run on purpose: partial products are uploaded and must still be rendered; the state machine then ends FAILED (AggregationDegraded) and the alarm fires. Test stubs for `aws cloudwatch put-metric-data` must reject invalid arguments.

---

## VIIRS SDR -- uint16 Fill Codes 65528-65535 Must ALL Be Masked, Not Just 65535

**Symptom**: contact #10 (2026-12-13) product PNG has dark-red blocks, stripes along the swath edges and a red rim; M15 brightness temperature reads ~381 K (saturated at vmax 305 K) on 13-20 % of every granule.
❌ INCORRECT: `fill_mask = raw == 65535` (`sdr_reader.py`), then calibrate everything else with the radiance factors.
✅ CORRECT: `fill_mask = raw >= 65528` (65528-65535 are all fill: 65533 = bow-tie deleted pixels, 65534 = missing/lost scans, 65535 = missing).
**Why**: CSPP SDR files use a block of reserved uint16 codes. 65533 hits detector rows 0, 1, 14, 15 of every 16-row scan (316,416 px = 12.9 % of each M15 granule); 65534 marks whole lost scans (178,432 px in g3). Left unmasked they are calibrated as real radiances. Measured: 100 % of the cells above 305 K were fill codes, while valid BT was a sensible 204-281 K.
**Rule**: mask the whole reserved fill range, and use a fill-leak detector in validation: the fraction of M15 pixels above 305 K should be ~0. Test with real counts, not a single 65535 pixel.

---

## Geolocation -- Never Judge It From a Coastline Overlay Drawn by the Renderer

**Symptom**: a pass was declared "correctly placed: the coastlines line up" from the product PNG, yet the image had large artifacts and the claim had no data behind it.
❌ INCORRECT: look at the renderer's own coastline/map overlay and conclude the swath is georeferenced correctly.
✅ CORRECT: validate the GEO arrays against an independent ephemeris: the GEO nadir column (columns 1599/1600 of GMTCO, middle row of each scan) versus the onboard `SCPosition` (ECEF, per scan) sub-satellite point (contact #10: 2.0 km), and versus SGP4 from a fresh TLE (1.5 km). Also check GEO has no fill, nadir latitude is monotonic along track and longitude monotonic across track.
**Why**: the overlay and the swath are both drawn by the same renderer from the same projection, so agreement proves only that the renderer is self-consistent. A mirrored or shifted swath would still sit on its own coastlines. A stale TLE is a trap too: the committed `scripts/tle/noaa20.tle` was 201 km off 103 days after epoch.
**Rule**: a coastline overlay is never evidence of geolocation. Use the nadir-vs-`SCPosition` comparison (and a coarse GIBS mosaic check for gross errors only).

---

## Matplotlib pcolormesh -- Concatenating Granules Across a Time Gap Stretches Cells Over the Gap

**Symptom**: straight-edged steps and a "vertical smear" band between two granules in the product PNG. In contact #10 the 3 granules were joined with `np.ma.concatenate(axis=0)` although granule 1 and 2 are separated by 85 s = 557 km of missing data.
❌ INCORRECT: concatenate granules along track in file order and draw one `pcolormesh(lon, lat, band, shading="auto")`.
✅ CORRECT: draw each granule with its own `pcolormesh`, or insert a masked separator row when the along-track distance between granules exceeds a few pixel spacings, or use `shading="flat"` with explicit corners and mask cells whose corners are far apart.
**Why**: with same-shape data and coordinates `shading="auto"` is "nearest": cell corners are midpoints between neighbouring pixel centres, so the two edge rows bordering the hole are stretched ~280 km each into it. The data is fine; the gap is real missing input (contiguous granules, like g2 -> g3 at 0.7 km, show no artifact).
**Rule**: before joining granules, compare the nadir distance between consecutive granule edges with the pixel spacing (0.74 km M-band); a larger value means a gap and the granules must not share a mesh.

---

## Matplotlib imshow + extent -- Misplaces a Curved Swath; Use Per-Pixel Geometry (and Union the Band Masks)

**Symptom**: the "True Color" PNG (really the I1/I2/I3 false colour, see the labelling section below) of a swath is an axis-aligned rectangle (contact #10: ~54-61N, 3-48E) while the thermal (pcolormesh) is correctly curved. Colour seams and stripes on top.
❌ INCORRECT: `ax.imshow(rgb, extent=[lon_min, lon_max, lat_min, lat_max])` for swath data. imshow maps the array linearly into the box and ignores per-pixel lat/lon, so every pixel not on the box axes is misplaced.
✅ CORRECT: place each pixel by its own lat/lon: bin to a regular lat/lon grid in bounded chunks (cell >= source pixel, <= 16 M cells), leave empty cells alpha 0 (so time gaps and swath edges stay empty), then imshow that RGBA grid (`_resample_rgb_to_latlon_grid`). A per-pixel RGB pcolormesh of ~29 M I-band cells is too heavy.
**Related causes found on contact #10**: (1) per-band masks differ (any-band-masked 32.9 % vs all-bands-masked 30.0 % of granule 0) and each band was zero-filled alone, so a pixel valid in 1-2 bands showed as a saturated colour: draw a pixel only if R, G and B are all valid (union mask, NaN, applied before the stretch); (2) `destripe` assumed 16 detectors (I-bands have 32; M-bands 16) and subtracted the whole per-column median then clipped at 0 (mean 0.437 -> 0.055, 35 % of pixels forced to 0): subtract only the detector's bias relative to the other detectors.
**Night granules**: reflective I-band files of a `100% night` granule are ~33 KB all-fill with `ReflectanceFactors` = -999.3; detect via `N_Granule_Status` / factors and skip the granule (and its GEO) before reading, not as an error.

---

## Matplotlib pcolormesh -- Needs FINITE Coordinates; Masking Them Does Not Help (Drop the Rows, Split the Mesh)
**Symptom**: `ValueError: x and y arguments to pcolormesh cannot have non-finite values or be of type numpy.ma.MaskedArray with masked values`; the thermal product failed only once all granules were present (contact #10, 8 granules).
**Measured**: GMTCO of granules 2 and 6 carry a whole fill scan at the tail (last 16 M-band rows = 1 scan, all 3200 columns < -900; GITCO: last 32 rows). The other 6 granules have no fill. Fill is whole scans, never swath-edge pixels.
❌ INCORRECT: `np.ma.masked_where(invalid, lat)` before `pcolormesh` (masked coordinate arrays are rejected too), or filling the coordinates (the mesh would stretch cells over the hole).
✅ CORRECT: drop rows with any non-finite lat/lon and draw each valid run as its own `pcolormesh` (`_split_at_invalid_rows`, on top of the time-gap split); NaN data cells are fine, NaN coordinates are not.
**Rule**: a test for this must use a Axes whose `pcolormesh` enforces the real rule (finite, unmasked coordinates); a bare MagicMock accepts anything.

---

## Metrics That Count a Prefix Count Stale Objects (and "Partial Success" Is a False Success)
**Symptom**: render job 321f3650 published `ProductsWritten count=6` for 3 new files and exited 0 although thermal failed ("1 succeeded, 1 failed ... exit 0 (partial success)").
❌ INCORRECT: `aws s3 ls <prefix> --recursive | wc -l` as the number of products written; exit 0 when only some requested products were made.
✅ CORRECT: count the files of THIS run (the local output dir that was just synced); exit non-zero when any requested product failed, AFTER uploading the ones that succeeded; move the failed product's files of earlier runs to `superseded/<UTC timestamp>/` (copy + remove, nothing lost) so they are not presented as current.
**Note**: the supersede step needs `s3:DeleteObject` on `products/*` of the bucket in use. The render job role has it on the pipeline bucket but NOT on the sync bucket (`iam.tf`, "no DeleteObject"): without it the copy succeeds and the stale file stays current (logged as ERROR).
**Rule**: a metric must be computed from what the job itself produced, never from a listing of a shared prefix; a job that did not produce every requested product must fail.

---

## Swath Edge Straightness Is Not Evidence of a Renderer Cut
Contact #10 (I1/I2/I3 false colour at the time): east edge near-vertical at ~46E, west edge curved. Measured on GITCO: column 0 (east) stays within 45.97-46.96E over 41.9-61.5N while column 6399 (west) moves 3-11 deg per granule; the renderer grid's opaque extent equals the GEO extent within one cell (<= 0.025 deg) for every granule. It is real geometry; the south edge is the first scan line of the first granule. Compare drawn extent with GEO extent per granule before suspecting the renderer (see tests/test_render_swath_edges.py).

---

## Label a Composite by Its Bands: I1/I2/I3 Is False Colour, True Colour Is M5/M4/M3
**Symptom**: the NASA-branch product `viirs_nasa_true_color_*` was shown and described as true colour, but it was built from I1 (0.64), I2 (0.86), I3 (1.61 um): vegetation red/orange, snow and cloud differ. Found while reviewing contact #10.
❌ INCORRECT: name a composite after what it is meant to look like ("True Color") without checking the bands in the code.
✅ CORRECT: name it after its bands. I1/I2/I3 -> `False colour (I1/I2/I3)`, id `false_color`. True colour -> `True colour (M5/M4/M3)` (R 0.672, G 0.555, B 0.488 um), id `true_color`, GMTCO geolocation, SZA-normalised (`reflectance / cos(min(sza, 80))`, cut-off 85 deg), fixed stretch, `rayleigh_correction: none` recorded in the sidecar. The two ids exist side by side; `verify_pass.py` classifies `viirs_nasa_*` apart from the SatDump composites.
**Why**: I1/I2/I3 is the 375 m set people grab first, but only M3/M4/M5 sit at blue/green/red wavelengths. A wrong label survives for months because the picture looks plausible.

---

## A Straight Edge in the Image Can Be a Real Cloud Edge: Check Another Band Before Blaming the Renderer
**Symptom**: a sharp straight boundary in the picture looked like a renderer cut or a geolocation fault.
❌ INCORRECT: conclude from one composite (or from a coastline overlay) that the edge is an artefact.
✅ CORRECT: look at the same place in an independent band (e.g. M15 thermal, other file set): a real frontal/cloud edge shows in both; a renderer cut appears in one product only. Then compare the drawn extent with the GEO extent per granule.
**Why**: frontal cloud bands and swath/terminator limits are geometrically straight over hundreds of km; a coastline overlay drawn by the same renderer cannot arbitrate.

---

## Destripe on Level-Matched Data: An Additive Per-Detector Bias Does Not Work on Dark Sea
**Symptom**: after "destriping" with a per-detector additive offset, stripes stayed over dark ocean and appeared elsewhere (see `.agents/tasks/viirs-true-colour/destripe-numbers.md`, `scripts/measure_striping.py`).
❌ INCORRECT: estimate one additive bias per detector (median difference) and subtract it. Detector gains differ, so the error scales with the signal: a constant offset over-corrects dark sea and under-corrects bright land/cloud.
✅ CORRECT: match each detector's distribution to the reference one (per-detector histogram matching) on level-matched data (same scene, same bands, same quantile grid); 32 detectors for I-bands, 16 for M-bands.
**Why**: striping is mostly a gain/response difference between detectors, not a pure offset; only a distribution-level mapping removes both.

---

## VIIRS M-band SDR "Reflectance" Is Already Sun-Normalised: Do Not Divide by cos(SZA)
**Symptom**: the true colour (M5/M4/M3) of contact #10 is a flat white plate north of ~48N, including clear Denmark / S Finland / Baltic coast; only the south (SZA < 70) shows ground. Measured: 76 % of usable pixels clipped at 1.0 after the SZA step (raw: 1.2 %), 67-89 % over Denmark/S Sweden, 97-100 % over S Finland.
- ❌ `rho = SDR_reflectance / cos(min(sza, 80 deg))` then a fixed linear stretch + gamma: the SDR value is already the reflectance factor, so this double-corrects (x2 at SZA 60, x5.76 at SZA 80+) and every pixel above ~0.17 raw saturates.
- ✅ Use the SDR `Reflectance` as is, drop pixels past SZA 85 deg, apply a fixed piecewise-linear stretch with a soft knee (satpy / Polar2Grid `crefl_scaling`: 0,25,55,100,255 -> 0,90,140,175,255 of 255).
- How it was found (do this before trusting a normalisation): bin raw M5 by SZA for thick cold cloud (M15 BT < 235 K). It stays 0.59-0.76 median from SZA 60 to 90 deg; a rho*cos(sza) quantity would fall by x5 over that range. Clear land (BT > 270 K) rises slowly with SZA (0.08 -> 0.22, path radiance, no Rayleigh correction), never falls.
- Measure clipped fractions per stage (raw / after normalisation / after stretch) on real data before changing a stretch.

---

## Render Batch job -- GeoTIFF Export OOM: Delaunay Cost Scales with INPUT Points, Not Output Grid; Upload Before Exiting on Failure
**Symptom**: contact #10 (2026-12-13) render job SIGKILLed (exit 137) in `visualize_nasa.py` right after "True Color PNG written" (that product was the I1/I2/I3 composite, now `false_color`) / "exporting GeoTIFF", on a 16 GiB / 8 vCPU job. The PNG step took 13 s and succeeded, but nothing reached S3 (`products/` empty, no `ProductsWritten`).
**Root cause**: `GeoTIFFExporter.export_nasa` built a `LinearNDInterpolator` (qhull Delaunay) on EVERY valid swath pixel: 3 I-band granules (6400 x 1536 each) = ~29.5 M points. Measured on scipy 1.13 (the image pin): ~650-750 B per point for the triangulation alone (0.5 M pts = 389 MiB peak, 1 M = 791 MiB, 2 M = 1.5 GiB, 4 M = 2.5 GiB), so ~19-22 GiB > 16 GiB. The strip-wise grid evaluation and the "bound memory" comment only limited the OUTPUT side (the wide polar bbox is only 15171 x 4145 = 63 M px = 755 MiB for 3 float32 bands). Separately, `render_entrypoint.sh` did `exit $RENDER_RC` before the S3 sync, so the finished PNG died with the container.
INCORRECT: triangulate all valid pixels and "bound memory" by evaluating the grid in strips; `python3 render.py || exit $rc` before uploading `/tmp/output`.
CORRECT: thin the swath to `MAX_TRIANGULATION_POINTS` (3 M, ~2 GiB) with a uniform stride BEFORE building the interpolator (keep first/last row and column so the extent is preserved); cap the output grid (`MAX_GRID_PIXELS`) and write rows straight into rasterio windows (`dst.write(strip, window=...)`) instead of holding the grid; write to `<name>.tif.part` and `os.replace` on success; save the PNG sidecar JSON BEFORE the GeoTIFF step; in the entrypoint, on a non-zero renderer exit upload what is finished (`salvage_and_exit`), then exit with the ORIGINAL code so the job still fails and `VisualizationFailed` fires.
**Why**: an OOM kill is SIGKILL: no Python `except` runs, but the parent bash survives (the log shows "37 Killed python3 ..." then the entrypoint's own exit), so the shell is the only place that can still flush `/tmp/output`. A best-effort `try/except` around the export cannot protect against a kill.
**Rule**: estimate memory from the input point count for any Delaunay / kd-tree / interpolation step (measure ~700 B/point for qhull), not from the output size; and in a container entrypoint, upload finished artefacts on the failure path before exiting. Test it: spy on the `LinearNDInterpolator` constructor with a wide high-latitude swath and assert the point count, and run the real entrypoint under bash with stub `aws`/`python3` (`tests/test_render_entrypoint.py`).
