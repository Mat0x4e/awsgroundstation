"""NASA SDR visualization pipeline — main entry point for CodeBuild.

Invoked by the NASA buildspec as:

    python3 /opt/scripts/visualize_nasa.py \\
        --input-dir      /tmp/input/chunks \\
        --output-dir     /tmp/output \\
        --contact-id     <contact_id> \\
        --contact-date   <YYYY/MM/DD> \\
        --enable-geotiff true|false \\
        --enable-destripe true|false

Orchestration:
  False colour  — SDRReader (I1/I2/I3 reflectance) → GEOReader (I-band) →
                optional destripe → ImageRenderer.assemble_false_color →
                CartopyRenderer.render_nasa → MetadataGenerator.generate_nasa →
                optional GeoTIFFExporter.export_nasa
  True colour — SDRReader (M5/M4/M3 reflectance) → optional destripe (16 det) +
                GEOReader (M-band lat/lon and
                solar zenith) → ImageRenderer.assemble_true_color →
                CartopyRenderer.render_nasa → MetadataGenerator.generate_nasa →
                optional GeoTIFFExporter.export_nasa (3-band RGB)
  Thermal     — SDRReader (M15 radiance) → GEOReader (M-band) →
                BTConverter.convert → CartopyRenderer.render_nasa →
                MetadataGenerator.generate_nasa → optional GeoTIFFExporter.export_nasa

Exit codes:
  0 — success (at least one product rendered)
  1 — at least one requested product failed (False colour, True colour, Thermal)

Requirements: 12.1, 13.2, 13.3, 13.4
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# sys.path bootstrap — allows the script to run as:
#   python3 /opt/scripts/visualize_nasa.py
# without requiring PYTHONPATH to be set by the caller.
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from viirs.sdr_reader import SDRReader
from viirs.geo_reader import GEOReader
from viirs.bt_converter import BTConverter
from viirs.image_renderer import ImageRenderer
from viirs.cartopy_renderer import CartopyRenderer
from viirs.metadata_generator import MetadataGenerator
from viirs.geotiff_exporter import GeoTIFFExporter
from viirs.models import BoundingBox, NASAMetadata

# ---------------------------------------------------------------------------
# Logging — INFO to stdout so CodeBuild captures it in the build log
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# Product name / sidecar "mode" of the I1/I2/I3 composite. It is NOT a true colour
# (R=I1 0.64 um, G=I2 0.86 um NIR, B=I3 1.61 um SWIR); do not call it one.
FALSE_COLOUR_MODE = "False colour (I1/I2/I3)"

# The real true colour: R=M5 0.672 um, G=M4 0.555 um, B=M3 0.488 um (750 m), GMTCO
# geolocation, solar-zenith normalised, fixed stretch. Id `true_color`, files
# viirs_nasa_true_color_<contact>.{png,tif,json}. Must not contain "thermal"/"ir".
TRUE_COLOUR_MODE = "True colour (M5/M4/M3)"

# Detectors per scan (lines repeat with this period): destripe period.
I_BAND_DETECTORS = 32
M_BAND_DETECTORS = 16


# ---------------------------------------------------------------------------
# File-discovery helpers
# ---------------------------------------------------------------------------

def _find_hdf5_files(input_dir: Path, *prefixes: str) -> list[Path]:
    """Return all HDF5 files under *input_dir* (recursively) matching any *prefix*.

    Searches both the top-level directory and any ``chunk_XXX`` subdirectories
    that the upstream pipeline may have created. Multiple prefixes let a single
    product be matched under either of its CSPP names (e.g. terrain-corrected
    ``GITCO`` or ellipsoid ``GIGTO``).

    Parameters
    ----------
    input_dir:
        Root directory to scan.
    *prefixes:
        One or more filename prefixes to match, e.g. ``"SVM15"``, ``"SVOM15"``.

    Returns
    -------
    list[Path]
        Sorted, de-duplicated list of matching ``.h5`` file paths.
    """
    matches: set[Path] = set()
    for prefix in prefixes:
        matches.update(input_dir.rglob(f"{prefix}_*.h5"))
    return sorted(matches)


# ---------------------------------------------------------------------------
# Granule-token helpers (Bug #1 fix)
# ---------------------------------------------------------------------------

# CSPP filenames follow: <PRODUCT>_<sat>_d<YYYYMMDD>_t<HHMMSSS>_e<HHMMSSS>_...
# The granule-start token is the 't' field, e.g. t2049455.
_CSPP_TOKEN_RE = re.compile(r"_t(\d{7})_")


def _parse_granule_token(path: Path) -> str | None:
    """Extract the tHHMMSSS granule-start token from a CSPP HDF5 filename.

    Returns the 7-digit token string (e.g. '2049455') or None if the filename
    does not match the CSPP naming convention.
    """
    m = _CSPP_TOKEN_RE.search(path.name)
    return m.group(1) if m else None


def _reconcile_granule_sets(*file_lists: list[Path]) -> tuple[list[Path], ...]:
    """Return sub-lists whose granule tokens appear in ALL input lists.

    Implements the band/geo reconciliation required when the SDR discovery
    produces band granule counts that differ from geo granule counts (e.g.
    contact-7: 1 SVI granule vs 5 GITCO granules).  Only granules with a
    token present in EVERY list are returned; orphan granules are dropped and
    a warning is logged.

    Parameters
    ----------
    *file_lists:
        Two or more lists of HDF5 file paths, e.g. (i1_files, igeo_files) or
        (i1_files, i2_files, i3_files, igeo_files).

    Returns
    -------
    tuple[list[Path], ...]
        One filtered, token-sorted list per input list.
    """
    # Build token -> path maps for each list
    token_maps: list[dict[str, Path]] = []
    for flist in file_lists:
        tmap: dict[str, Path] = {}
        for f in flist:
            tok = _parse_granule_token(f)
            if tok is not None:
                tmap[tok] = f
            else:
                logger.warning("Could not parse granule token from %s -- skipping", f.name)
        token_maps.append(tmap)

    # Intersection of all token sets
    common = set(token_maps[0].keys())
    for tmap in token_maps[1:]:
        common &= set(tmap.keys())

    # Log dropped granules
    for i, tmap in enumerate(token_maps):
        dropped = set(tmap.keys()) - common
        if dropped:
            logger.warning(
                "Reconcile: dropped %d orphan granule(s) from list %d (tokens: %s)",
                len(dropped), i, ", ".join(sorted(dropped)),
            )

    # Return sorted-by-token sub-lists in the same order as the inputs
    result = []
    for tmap in token_maps:
        result.append(sorted((tmap[t] for t in common), key=lambda p: _parse_granule_token(p) or ""))
    return tuple(result)


# ---------------------------------------------------------------------------
# BoundingBox helper
# ---------------------------------------------------------------------------

def _bbox_from_geo(lat: np.ma.MaskedArray, lon: np.ma.MaskedArray) -> BoundingBox:
    """Compute tight bounding box from GEO arrays (masking invalid pixels)."""
    return BoundingBox(
        lat_min=float(lat.min()),
        lat_max=float(lat.max()),
        lon_min=float(lon.min()),
        lon_max=float(lon.max()),
    )


# ---------------------------------------------------------------------------
# Swath-width estimation
# ---------------------------------------------------------------------------

def _swath_width_km(lat: np.ma.MaskedArray, lon: np.ma.MaskedArray) -> float:
    """Estimate swath width in km from the GEO lat/lon arrays.

    Median great-circle distance between the first and last column of each
    scan row (cross-track), ~3040-3050 km for VIIRS.  Not the longitude span
    of the mosaic, which grows with the along-track extent.

    Parameters
    ----------
    lat:
        Per-pixel latitude masked array.
    lon:
        Per-pixel longitude masked array.

    Returns
    -------
    float
        Estimated swath width in kilometres.
    """
    try:
        la = np.ma.filled(lat.astype(float), np.nan)
        lo = np.ma.filled(lon.astype(float), np.nan)
        phi1, phi2 = np.deg2rad(la[:, 0]), np.deg2rad(la[:, -1])
        dlam = np.deg2rad(lo[:, -1] - lo[:, 0])
        # Haversine, sphere of mean radius 6371 km
        a = (np.sin((phi2 - phi1) / 2) ** 2
             + np.cos(phi1) * np.cos(phi2) * np.sin(dlam / 2) ** 2)
        dist = 2 * 6371.0 * np.arcsin(np.sqrt(a))
        dist = dist[np.isfinite(dist)]
        if dist.size == 0:
            return 0.0
        return round(float(np.median(dist)), 1)
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# Multi-granule concatenation
# ---------------------------------------------------------------------------

def _concat_masked(arrays: list[np.ma.MaskedArray]) -> np.ma.MaskedArray:
    """Concatenate a list of masked arrays along axis 0 (along-track)."""
    return np.ma.concatenate(arrays, axis=0)


# ---------------------------------------------------------------------------
# CLI argument parsing
# ---------------------------------------------------------------------------

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render NASA VIIRS SDR products with Cartopy overlays.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--input-dir",
        required=True,
        type=Path,
        help="Path to the directory containing NASA HDF5 SDR files.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Path to write output products (PNG, JSON, optional TIF).",
    )
    parser.add_argument(
        "--contact-id",
        required=True,
        help="Contact/pass identifier used in output filenames.",
    )
    parser.add_argument(
        "--contact-date",
        required=True,
        help="Contact date in YYYY/MM/DD format.",
    )
    parser.add_argument(
        "--enable-geotiff",
        required=True,
        choices=["true", "false"],
        help='Enable GeoTIFF export ("true" or "false").',
    )
    parser.add_argument(
        "--enable-destripe",
        required=True,
        choices=["true", "false"],
        help='Enable destriping of I-band reflectance ("true" or "false").',
    )
    parser.add_argument(
        "--failed-products-file",
        type=Path,
        default=None,
        help="If set, write the id of every product that failed in this run "
        "(false_color, true_color, thermal), one per line. render_entrypoint.sh uses it to "
        "supersede that product's stale files from an earlier run.",
    )
    return parser.parse_args(argv)


# ---------------------------------------------------------------------------
# SDR reading helpers (multi-file concat)
# ---------------------------------------------------------------------------

def _read_reflectance_concat(
    sdr_reader: SDRReader, h5_files: list[Path]
) -> np.ma.MaskedArray:
    """Read and concatenate reflectance arrays from multiple HDF5 files."""
    return _concat_masked([sdr_reader.read_reflectance(f) for f in h5_files])


def _read_radiance_concat(
    sdr_reader: SDRReader, h5_files: list[Path]
) -> np.ma.MaskedArray:
    """Read and concatenate radiance arrays from multiple HDF5 files."""
    return _concat_masked([sdr_reader.read_radiance(f) for f in h5_files])


class _FalseColourSkipped(Exception):
    """No daylight granule: False colour is skipped (not a failure)."""


class _TrueColourSkipped(Exception):
    """No daylight pixel: True colour is skipped (not a failure)."""


def _drop_night_granules(
    sdr_reader: SDRReader,
    i1_files: list[Path],
    i2_files: list[Path],
    i3_files: list[Path],
    igeo_files: list[Path],
    label: str = "False colour",
) -> tuple[list[Path], list[Path], list[Path], list[Path]]:
    """Drop granules whose reflective bands are night-only (aligned lists).

    The four lists are token-reconciled (same length, same order), so index i
    is one granule. A granule is dropped if ANY of its three band files
    (I1/I2/I3, or M5/M4/M3 for true colour) is night-only, together with its
    GEO file. *label* only names the product in the log line.
    """
    keep = []
    for idx, trio in enumerate(zip(i1_files, i2_files, i3_files)):
        if any(sdr_reader.is_night_only(f) for f in trio):
            logger.info("%s — skipping night-only granule %s", label, trio[0].name)
        else:
            keep.append(idx)
    return (
        [i1_files[i] for i in keep],
        [i2_files[i] for i in keep],
        [i3_files[i] for i in keep],
        [igeo_files[i] for i in keep],
    )


def _read_geo_iband_concat(
    geo_reader: GEOReader, h5_files: list[Path]
) -> tuple[np.ma.MaskedArray, np.ma.MaskedArray]:
    """Read and concatenate I-band GEO arrays from multiple HDF5 files."""
    lats, lons = zip(*[geo_reader.read_iband(f) for f in h5_files])
    return _concat_masked(list(lats)), _concat_masked(list(lons))


def _read_geo_mband_concat(
    geo_reader: GEOReader, h5_files: list[Path]
) -> tuple[np.ma.MaskedArray, np.ma.MaskedArray]:
    """Read and concatenate M-band GEO arrays from multiple HDF5 files."""
    lats, lons = zip(*[geo_reader.read_mband(f) for f in h5_files])
    return _concat_masked(list(lats)), _concat_masked(list(lons))


def _read_solar_zenith_concat(
    geo_reader: GEOReader, h5_files: list[Path]
) -> np.ma.MaskedArray:
    """Read and concatenate the M-band solar zenith angle from GMTCO files."""
    return _concat_masked([geo_reader.read_solar_zenith_mband(f) for f in h5_files])


def _render_true_colour(
    *,
    m3_files: list[Path],
    m4_files: list[Path],
    m5_files: list[Path],
    mgeo_files: list[Path],
    png: Path,
    tif: Path,
    sdr_reader: SDRReader,
    geo_reader: GEOReader,
    img_renderer: ImageRenderer,
    cartopy_renderer: CartopyRenderer,
    meta_gen: MetadataGenerator,
    nasa_meta: NASAMetadata,
    geotiff_exp: GeoTIFFExporter | None,
    destripe: bool = False,
) -> None:
    """Render the true-colour product (M5/M4/M3 + GMTCO). Raises on failure.

    With *destripe*, M5/M4/M3 go through ``ImageRenderer.destripe`` (per-
    detector histogram matching, 16 M-band detectors) on raw reflectance.

    Raises _TrueColourSkipped when there is no daylight (all granules
    night-only, or no pixel left under the solar-zenith cut-off): a night pass
    is not an error. Raises on any real failure (missing files, bad data).
    """
    if not m3_files or not m4_files or not m5_files:
        raise FileNotFoundError(
            f"Missing M-band files — M3:{len(m3_files)} M4:{len(m4_files)} M5:{len(m5_files)}"
        )
    if not mgeo_files:
        raise FileNotFoundError("No M-band GEO files (GMTCO, or GMODO) found")

    m5_files, m4_files, m3_files, mgeo_files = _reconcile_granule_sets(
        m5_files, m4_files, m3_files, mgeo_files
    )
    if not m5_files:
        raise FileNotFoundError("No M3/M4/M5 granule has a matching M-band GEO file")

    m5_files, m4_files, m3_files, mgeo_files = _drop_night_granules(
        sdr_reader, m5_files, m4_files, m3_files, mgeo_files, label="True colour"
    )
    if not m5_files:
        raise _TrueColourSkipped("all granules are night-only")

    logger.info("True colour — reading M5/M4/M3 reflectance (%d granules each)", len(m5_files))
    m5 = _read_reflectance_concat(sdr_reader, m5_files)
    m4 = _read_reflectance_concat(sdr_reader, m4_files)
    m3 = _read_reflectance_concat(sdr_reader, m3_files)
    if destripe:
        logger.info("True colour — applying destripe to M5/M4/M3 (%d detectors)",
                    M_BAND_DETECTORS)
        m5 = img_renderer.destripe(m5, n_detectors=M_BAND_DETECTORS)
        m4 = img_renderer.destripe(m4, n_detectors=M_BAND_DETECTORS)
        m3 = img_renderer.destripe(m3, n_detectors=M_BAND_DETECTORS)

    logger.info("True colour — reading M-band GEO + solar zenith (%d files)", len(mgeo_files))
    lat_m, lon_m = _read_geo_mband_concat(geo_reader, mgeo_files)
    sza = _read_solar_zenith_concat(geo_reader, mgeo_files)

    rgb_data = img_renderer.assemble_true_color(m5, m4, m3, sza)
    usable = np.isfinite(rgb_data).all(axis=-1)
    if not usable.any():
        raise _TrueColourSkipped(
            f"no pixel under the solar-zenith cut-off ({img_renderer.TRUE_COLOR_SZA_MAX_DEG} deg)"
        )
    logger.info("True colour — %.1f %% of pixels usable", 100.0 * float(usable.mean()))

    # Pixels that are not drawn get NaN coordinates, so the map extent, the
    # bounding box and the gap detection only cover the daylight imagery.
    lat_d = np.where(usable, lat_m.filled(np.nan), np.nan)
    lon_d = np.where(usable, lon_m.filled(np.nan), np.nan)
    bbox = BoundingBox(
        lat_min=float(np.nanmin(lat_d)), lat_max=float(np.nanmax(lat_d)),
        lon_min=float(np.nanmin(lon_d)), lon_max=float(np.nanmax(lon_d)),
    )
    logger.info(
        "True colour BBox: lat=[%.3f, %.3f] lon=[%.3f, %.3f]",
        bbox.lat_min, bbox.lat_max, bbox.lon_min, bbox.lon_max,
    )

    logger.info("True colour — rendering PNG → %s", png)
    cartopy_renderer.render_nasa(
        data=rgb_data, lat=lat_d, lon=lon_d,
        mode=TRUE_COLOUR_MODE, metadata=nasa_meta, output_path=png,
    )
    logger.info("True colour PNG written: %s", png)

    meta_dict = meta_gen.generate_nasa(
        granule_id=nasa_meta.granule_id,
        orbit_number=nasa_meta.orbit_number,
        datetime_utc=nasa_meta.datetime_utc,
        mode=TRUE_COLOUR_MODE,
        bbox=bbox,
        swath_width_km=_swath_width_km(lat_m, lon_m),
        output_png=png,
    )
    meta_dict["processing"] = {
        "bands": {"red": "M5 0.672um", "green": "M4 0.555um", "blue": "M3 0.488um"},
        "resolution_m": 750,
        "sharpening": "none",
        "destripe": "per-detector histogram matching (16 detectors)" if destripe else "none",
        "rayleigh_correction": "none",
        "solar_zenith_normalisation": "none (SDR reflectance is already sun-normalised; "
        "measured on contact 10, see decisions.md)",
        "solar_zenith_cutoff_deg": img_renderer.TRUE_COLOR_SZA_MAX_DEG,
        "stretch": "fixed piecewise-linear (satpy/Polar2Grid crefl_scaling): reflectance "
        f"{[round(v, 4) for v in img_renderer.TRUE_COLOR_STRETCH_IN]} -> "
        f"{[round(v, 4) for v in img_renderer.TRUE_COLOR_STRETCH_OUT]}",
        "stretch_source": "satpy etc/enhancements/generic.yaml crefl_scaling "
        "(0,25,55,100,255 -> 0,90,140,175,255 of 255)",
    }
    # PNG + JSON on disk before the memory-heavy GeoTIFF export (OOM safety).
    meta_gen.save(meta_dict, png)

    if geotiff_exp is not None:
        try:
            logger.info("True colour — exporting GeoTIFF → %s", tif)
            geotiff_exp.export_nasa(data=rgb_data, lat=lat_d, lon=lon_d, output_path=tif)
            logger.info("True colour TIF written: %s", tif)
            meta_dict["geotiff_file"] = tif.name
        except Exception as exc:  # noqa: BLE001 — GeoTIFF is best-effort
            logger.error("True colour GeoTIFF export failed: %s", exc, exc_info=True)

    meta_gen.save(meta_dict, png)
    logger.info("True colour JSON written: %s", png.with_suffix(".json"))


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """Run the NASA SDR visualization pipeline.

    Returns:
        0 on success (at least one product rendered).
        1 on total failure (both rendering paths failed).
    """
    args = _parse_args(argv)

    input_dir: Path = args.input_dir
    output_dir: Path = args.output_dir
    contact_id: str = args.contact_id
    geotiff_enabled: bool = args.enable_geotiff.lower() == "true"
    destripe_enabled: bool = args.enable_destripe.lower() == "true"

    logger.info(
        "NASA visualization pipeline starting — contact_id=%s date=%s geotiff=%s destripe=%s",
        contact_id,
        args.contact_date,
        geotiff_enabled,
        destripe_enabled,
    )
    logger.info("Input dir  : %s", input_dir)
    logger.info("Output dir : %s", output_dir)

    output_dir.mkdir(parents=True, exist_ok=True)

    # -----------------------------------------------------------------------
    # Step 1 — Scan input directory for HDF5 files by product prefix
    # -----------------------------------------------------------------------
    # CSPP produces SVM15 / GITCO / GMTCO (terrain-corrected); older/ellipsoid
    # names (SVOM15 / GIGTO / GMODO) are accepted too for forward-compatibility.
    i1_files = _find_hdf5_files(input_dir, "SVI01")
    i2_files = _find_hdf5_files(input_dir, "SVI02")
    i3_files = _find_hdf5_files(input_dir, "SVI03")
    m15_files = _find_hdf5_files(input_dir, "SVM15", "SVOM15")
    igeo_files = _find_hdf5_files(input_dir, "GITCO", "GIGTO")
    mgeo_files = _find_hdf5_files(input_dir, "GMTCO", "GMODO")
    m3_files = _find_hdf5_files(input_dir, "SVM03")
    m4_files = _find_hdf5_files(input_dir, "SVM04")
    m5_files = _find_hdf5_files(input_dir, "SVM05")
    mgeo_all = list(mgeo_files)  # true colour reconciles against M3/M4/M5, not M15

    logger.info(
        "HDF5 files found — I1:%d I2:%d I3:%d M3:%d M4:%d M5:%d M15:%d IGEO:%d MGEO:%d",
        len(i1_files), len(i2_files), len(i3_files),
        len(m3_files), len(m4_files), len(m5_files),
        len(m15_files), len(igeo_files), len(mgeo_files),
    )

    # -----------------------------------------------------------------------
    # Step 1b — Reconcile band and geo granule sets (Bug #1 fix)
    # Only keep granules whose tHHMMSSS token appears in BOTH the band set
    # AND the matching geo set.  Orphan geo granules (e.g. contact-7's 5 GITCO
    # vs 1 SVI granule) are dropped to prevent broadcast errors.
    # -----------------------------------------------------------------------
    if i1_files and i2_files and i3_files and igeo_files:
        i1_files, i2_files, i3_files, igeo_files = _reconcile_granule_sets(
            i1_files, i2_files, i3_files, igeo_files
        )
        logger.info(
            "After reconcile (False colour) — I1:%d I2:%d I3:%d IGEO:%d",
            len(i1_files), len(i2_files), len(i3_files), len(igeo_files),
        )

    if m15_files and mgeo_files:
        m15_files, mgeo_files = _reconcile_granule_sets(m15_files, mgeo_files)
        logger.info(
            "After reconcile (Thermal) — M15:%d MGEO:%d",
            len(m15_files), len(mgeo_files),
        )

    # -----------------------------------------------------------------------
    # Step 2 — Extract NASA metadata from the first available SDR file
    # -----------------------------------------------------------------------
    meta_gen = MetadataGenerator()
    nasa_meta: NASAMetadata = NASAMetadata()  # default fallback

    first_sdr = next(
        (f for f in (i1_files or i2_files or i3_files or m5_files or m15_files) if f),
        None,
    )
    if first_sdr:
        nasa_meta = meta_gen.extract_nasa_metadata(first_sdr)
        logger.info(
            "NASA metadata — granule=%s orbit=%s datetime=%s",
            nasa_meta.granule_id,
            nasa_meta.orbit_number,
            nasa_meta.datetime_utc,
        )
    else:
        logger.warning("No SDR files found — metadata will use defaults")

    # -----------------------------------------------------------------------
    # Shared component instances
    # -----------------------------------------------------------------------
    sdr_reader = SDRReader()
    geo_reader = GEOReader()
    bt_converter = BTConverter()
    img_renderer = ImageRenderer()
    cartopy_renderer = CartopyRenderer()
    geotiff_exp = GeoTIFFExporter() if geotiff_enabled else None

    success_count = 0
    failure_count = 0
    failed_products: list[str] = []

    # -----------------------------------------------------------------------
    # Step 3 — False colour rendering (I1 / I2 / I3 + I-band GEO)
    # -----------------------------------------------------------------------
    tc_png = output_dir / f"viirs_nasa_false_color_{contact_id}.png"
    tc_tif = output_dir / f"viirs_nasa_false_color_{contact_id}.tif"

    try:
        if not i1_files or not i2_files or not i3_files:
            raise FileNotFoundError(
                f"Missing I-band files — I1:{len(i1_files)} I2:{len(i2_files)} I3:{len(i3_files)}"
            )
        if not igeo_files:
            raise FileNotFoundError("No I-band GEO files (GITCO, or GIGTO) found")

        if len(i1_files) == len(i2_files) == len(i3_files) == len(igeo_files):
            i1_files, i2_files, i3_files, igeo_files = _drop_night_granules(
                sdr_reader, i1_files, i2_files, i3_files, igeo_files
            )
            if not i1_files:
                raise _FalseColourSkipped("all granules are night-only")

        logger.info("False colour — reading I1/I2/I3 reflectance (%d granules each)", len(i1_files))
        i1 = _read_reflectance_concat(sdr_reader, i1_files)
        i2 = _read_reflectance_concat(sdr_reader, i2_files)
        i3 = _read_reflectance_concat(sdr_reader, i3_files)

        logger.info("False colour — reading I-band GEO (%d files)", len(igeo_files))
        lat_i, lon_i = _read_geo_iband_concat(geo_reader, igeo_files)

        if destripe_enabled:
            logger.info("False colour — applying destripe to I1/I2/I3")
            # Destripe on RAW reflectance (Bug #3 fix): do NOT contrast-stretch
            # first.  The pre-stretch was zeroing masked pixels, corrupting the
            # per-detector column medians.  destripe() now handles masked arrays
            # (uses np.ma.median) and preserves the mask.  The single
            # contrast_stretch happens inside assemble_false_color.
            i1 = img_renderer.destripe(i1, n_detectors=I_BAND_DETECTORS)
            i2 = img_renderer.destripe(i2, n_detectors=I_BAND_DETECTORS)
            i3 = img_renderer.destripe(i3, n_detectors=I_BAND_DETECTORS)

        logger.info("False colour — assembling RGB")
        rgb_data = img_renderer.assemble_false_color(i1, i2, i3)

        bbox_tc = _bbox_from_geo(lat_i, lon_i)
        logger.info(
            "False colour BBox: lat=[%.3f, %.3f] lon=[%.3f, %.3f]",
            bbox_tc.lat_min, bbox_tc.lat_max, bbox_tc.lon_min, bbox_tc.lon_max,
        )

        logger.info("False colour — rendering PNG → %s", tc_png)
        cartopy_renderer.render_nasa(
            data=rgb_data,
            lat=lat_i.filled(np.nan),
            lon=lon_i.filled(np.nan),
            mode=FALSE_COLOUR_MODE,
            metadata=nasa_meta,
            output_path=tc_png,
        )
        logger.info("False colour PNG written: %s", tc_png)

        swath_km = _swath_width_km(lat_i, lon_i)
        tc_meta_dict = meta_gen.generate_nasa(
            granule_id=nasa_meta.granule_id,
            orbit_number=nasa_meta.orbit_number,
            datetime_utc=nasa_meta.datetime_utc,
            mode=FALSE_COLOUR_MODE,
            bbox=bbox_tc,
            swath_width_km=swath_km,
            output_png=tc_png,
        )

        # Save the sidecar NOW (without "geotiff_file") so PNG + JSON are on
        # disk before the memory-heavy GeoTIFF export: if that step is
        # SIGKILLed (OOM, exit 137) no Python except handler runs, and the
        # entrypoint can still upload these two files. The sidecar is saved
        # again below only if the .tif is actually written.
        meta_gen.save(tc_meta_dict, tc_png)

        # GeoTIFF is a best-effort secondary product. The "geotiff_file" key
        # is only set when the .tif was actually written. A GeoTIFF failure
        # must not fail the render: PNG + JSON remain the primary product.
        if geotiff_enabled and geotiff_exp is not None:
            try:
                logger.info("False colour — exporting GeoTIFF → %s", tc_tif)
                geotiff_exp.export_nasa(
                    data=rgb_data,
                    lat=lat_i.filled(np.nan),
                    lon=lon_i.filled(np.nan),
                    output_path=tc_tif,
                )
                logger.info("False colour TIF written: %s", tc_tif)
                tc_meta_dict["geotiff_file"] = tc_tif.name
            except Exception as exc:  # noqa: BLE001 — GeoTIFF is best-effort
                logger.error("False colour GeoTIFF export failed: %s", exc, exc_info=True)
                # Leave "geotiff_file" unset so the sidecar does not advertise
                # a file that was never written.

        meta_gen.save(tc_meta_dict, tc_png)
        logger.info("False colour JSON written: %s", tc_png.with_suffix(".json"))

        # PNG + JSON are the primary product — count success now so a later
        # (optional) GeoTIFF failure cannot discard a good render.
        success_count += 1

    except _FalseColourSkipped as skip:
        logger.info("False colour skipped: %s", skip)

    except Exception as exc:  # noqa: BLE001
        logger.error("False colour rendering failed: %s", exc, exc_info=True)
        failure_count += 1
        failed_products.append("false_color")

    # -----------------------------------------------------------------------
    # Step 3b — True colour rendering (M5 / M4 / M3 + M-band GEO + solar zenith)
    # -----------------------------------------------------------------------
    trc_png = output_dir / f"viirs_nasa_true_color_{contact_id}.png"
    trc_tif = output_dir / f"viirs_nasa_true_color_{contact_id}.tif"

    try:
        _render_true_colour(
            m3_files=m3_files, m4_files=m4_files, m5_files=m5_files,
            mgeo_files=mgeo_all, png=trc_png, tif=trc_tif,
            sdr_reader=sdr_reader, geo_reader=geo_reader,
            img_renderer=img_renderer, cartopy_renderer=cartopy_renderer,
            meta_gen=meta_gen, nasa_meta=nasa_meta,
            geotiff_exp=geotiff_exp, destripe=destripe_enabled,
        )
        success_count += 1
    except _TrueColourSkipped as skip:
        logger.info("True colour skipped: %s", skip)
    except Exception as exc:  # noqa: BLE001
        logger.error("True colour rendering failed: %s", exc, exc_info=True)
        failure_count += 1
        failed_products.append("true_color")

    # -----------------------------------------------------------------------
    # Step 4 — Thermal rendering (M15 + M-band GEO)
    # -----------------------------------------------------------------------
    th_png = output_dir / f"viirs_nasa_thermal_{contact_id}.png"
    th_tif = output_dir / f"viirs_nasa_thermal_{contact_id}.tif"

    try:
        if not m15_files:
            raise FileNotFoundError("No M15 files (SVM15, or SVOM15) found")
        if not mgeo_files:
            raise FileNotFoundError("No M-band GEO files (GMTCO, or GMODO) found")

        logger.info("Thermal — reading M15 radiance (%d granules)", len(m15_files))
        radiance = _read_radiance_concat(sdr_reader, m15_files)

        logger.info("Thermal — reading M-band GEO (%d files)", len(mgeo_files))
        lat_m, lon_m = _read_geo_mband_concat(geo_reader, mgeo_files)

        logger.info("Thermal — converting radiance → brightness temperature (M15)")
        bt_data = bt_converter.convert(radiance)

        bbox_th = _bbox_from_geo(lat_m, lon_m)
        logger.info(
            "Thermal BBox: lat=[%.3f, %.3f] lon=[%.3f, %.3f]",
            bbox_th.lat_min, bbox_th.lat_max, bbox_th.lon_min, bbox_th.lon_max,
        )

        logger.info("Thermal — rendering PNG → %s", th_png)
        cartopy_renderer.render_nasa(
            data=bt_data.filled(np.nan),
            lat=lat_m.filled(np.nan),
            lon=lon_m.filled(np.nan),
            mode="Thermal",
            metadata=nasa_meta,
            output_path=th_png,
        )
        logger.info("Thermal PNG written: %s", th_png)

        swath_km = _swath_width_km(lat_m, lon_m)
        th_meta_dict = meta_gen.generate_nasa(
            granule_id=nasa_meta.granule_id,
            orbit_number=nasa_meta.orbit_number,
            datetime_utc=nasa_meta.datetime_utc,
            mode="Thermal",
            bbox=bbox_th,
            swath_width_km=swath_km,
            output_png=th_png,
        )

        # Save the sidecar now (see False colour): PNG + JSON survive a SIGKILL
        # during the GeoTIFF export; re-saved below if the .tif is written.
        meta_gen.save(th_meta_dict, th_png)

        # GeoTIFF is a best-effort secondary product; "geotiff_file" is only
        # set when the .tif was actually written.
        if geotiff_enabled and geotiff_exp is not None:
            try:
                logger.info("Thermal — exporting GeoTIFF → %s", th_tif)
                geotiff_exp.export_nasa(
                    data=bt_data.filled(np.nan),
                    lat=lat_m.filled(np.nan),
                    lon=lon_m.filled(np.nan),
                    output_path=th_tif,
                )
                logger.info("Thermal TIF written: %s", th_tif)
                th_meta_dict["geotiff_file"] = th_tif.name
            except Exception as exc:  # noqa: BLE001 — GeoTIFF is best-effort
                logger.error("Thermal GeoTIFF export failed: %s", exc, exc_info=True)
                # Leave "geotiff_file" unset so the sidecar does not advertise
                # a file that was never written.

        meta_gen.save(th_meta_dict, th_png)
        logger.info("Thermal JSON written: %s", th_png.with_suffix(".json"))

        # PNG + JSON are the primary product — count success now so a later
        # (optional) GeoTIFF failure cannot discard a good render.
        success_count += 1

    except Exception as exc:  # noqa: BLE001
        logger.error("Thermal rendering failed: %s", exc, exc_info=True)
        failure_count += 1
        failed_products.append("thermal")

    # -----------------------------------------------------------------------
    # Summary
    # -----------------------------------------------------------------------
    logger.info(
        "Pipeline complete — %d succeeded, %d failed",
        success_count,
        failure_count,
    )

    if args.failed_products_file is not None:
        args.failed_products_file.parent.mkdir(parents=True, exist_ok=True)
        args.failed_products_file.write_text(
            "".join(f"{p}\n" for p in failed_products), encoding="utf-8"
        )

    if failure_count > 0:
        # Honest outcome: a requested product is missing, so the job fails.
        # The entrypoint still uploads the products that did succeed.
        logger.error(
            "FAILED PRODUCTS: %s (%d succeeded) - exit 1.",
            ",".join(failed_products),
            success_count,
        )
        return 1

    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    sys.exit(main())
