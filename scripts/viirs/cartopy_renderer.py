"""Cartopy-based renderer for VIIRS visualization pipeline.

Renders georeferenced PNG images with cartographic overlays (coastlines,
borders, lakes, lat/lon grid, POI labels) for both the SatDump composite
path and the NASA SDR path.
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")  # non-interactive backend — must be set before pyplot import

import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import matplotlib.ticker as mticker
import numpy as np
import warnings
from pathlib import Path

import cartopy.crs as ccrs
import cartopy.feature as cfeature
from cartopy.mpl.gridliner import LONGITUDE_FORMATTER, LATITUDE_FORMATTER
import cartopy.io.shapereader as shpreader

from .models import BoundingBox, CBORMetadata, NASAMetadata
from .scan_geometry import orient_for_display


# ---------------------------------------------------------------------------
# Static POI list — global coverage (lat, lon, name)
# Includes European cities, Caribbean/Central America, Pacific islands
# ---------------------------------------------------------------------------
_POI_LIST: list[tuple[float, float, str]] = [
    # ── Europe ──
    (48.8566, 2.3522, "Paris"),
    (51.5074, -0.1278, "London"),
    (52.5200, 13.4050, "Berlin"),
    (40.4168, -3.7038, "Madrid"),
    (41.9028, 12.4964, "Rome"),
    (52.3676, 4.9041, "Amsterdam"),
    (50.8503, 4.3517, "Brussels"),
    (59.9139, 10.7522, "Oslo"),
    (59.3293, 18.0686, "Stockholm"),
    (64.1355, -21.8954, "Reykjavik"),
    (60.1699, 24.9384, "Helsinki"),
    (55.6761, 12.5683, "Copenhagen"),
    (47.3769, 8.5417, "Zurich"),
    (48.2082, 16.3738, "Vienna"),
    (50.0755, 14.4378, "Prague"),
    (47.4979, 19.0402, "Budapest"),
    (52.2297, 21.0122, "Warsaw"),
    (37.9838, 23.7275, "Athens"),
    (38.7223, -9.1393, "Lisbon"),
    (41.3851, 2.1734, "Barcelona"),
    (53.3498, -6.2603, "Dublin"),
    # ── Caribbean — countries & islands ──
    (21.5, -79.9, "Cuba"),
    (18.9, -72.3, "Haïti"),
    (18.7, -69.9, "Rép. Dominicaine"),
    (18.2, -66.5, "Porto Rico"),
    (18.1, -77.3, "Jamaïque"),
    (13.1, -59.6, "Barbade"),
    (14.6, -61.0, "Martinique"),
    (16.0, -61.7, "Guadeloupe"),
    (10.5, -61.3, "Trinidad"),
    (12.1, -68.9, "Curaçao"),
    (17.3, -62.7, "St-Kitts"),
    # ── Central America ──
    (14.6, -90.5, "Guatemala"),
    (13.7, -89.2, "El Salvador"),
    (14.1, -87.2, "Honduras"),
    (12.1, -86.3, "Nicaragua"),
    (9.9, -84.1, "Costa Rica"),
    (9.0, -79.5, "Panamá"),
    (20.5, -87.4, "Yucatán"),
    (19.4, -99.1, "México"),
    # ── South America (north) ──
    (10.5, -66.9, "Venezuela"),
    (4.7, -74.1, "Colombia"),
    (6.8, -58.2, "Guyana"),
    # ── USA (south) ──
    (25.8, -80.2, "Miami"),
    (30.3, -81.7, "Jacksonville"),
    (29.8, -90.0, "New Orleans"),
    (29.4, -98.5, "San Antonio"),
    (25.9, -97.5, "Brownsville"),
    # ── Pacific ──
    (21.3, -157.8, "Honolulu"),
    (20.9, -156.4, "Maui"),
    (19.7, -155.1, "Hawaiʻi"),
    (37.8, -122.4, "San Francisco"),
    (34.1, -118.2, "Los Angeles"),
]


class CartopyRenderer:
    """Renders georeferenced PNG with cartographic overlays via Cartopy.

    Supports two rendering paths:
    - render_satdump: SatDump PNG composites (PlateCarree projection)
    - render_nasa: NASA SDR data with per-pixel lat/lon via pcolormesh
    """

    # -----------------------------------------------------------------------
    # Constants
    # -----------------------------------------------------------------------
    DPI: int = 300
    COASTLINE_RESOLUTION: str = "10m"
    COASTLINE_COLOR: str = "white"
    COASTLINE_WIDTH: float = 0.8
    BORDER_COLOR: str = "yellow"
    BORDER_WIDTH: float = 0.6
    BORDER_STYLE: str = "--"
    LAKE_ALPHA: float = 0.2
    GRID_ALPHA: float = 0.6
    GRID_COLOR: str = "white"
    GRID_STYLE: str = "--"
    POI_BG_ALPHA: float = 0.45
    MARGIN_DEG: float = 1.5

    # (span_threshold_degrees, grid_step_degrees)
    GRID_STEPS: list[tuple[int, int]] = [(40, 10), (20, 5), (0, 2)]

    THERMAL_CMAP: str = "RdYlBu_r"
    THERMAL_COLORBAR_LABEL: str = "Valeur normalisée SatDump"
    NASA_THERMAL_RANGE: tuple[int, int] = (210, 305)  # Kelvin

    # Composite type keywords used to identify thermal imagery
    _THERMAL_KEYWORDS: tuple[str, ...] = ("thermal", "ir", "infrared")

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _auto_grid_step(self, bbox: BoundingBox) -> float:
        """Return grid step in degrees based on the largest bbox span."""
        span = max(bbox.span_lat(), bbox.span_lon())
        for threshold, step in self.GRID_STEPS:
            if span > threshold:
                return float(step)
        return 2.0

    def _add_overlays(self, ax, bbox: BoundingBox) -> None:
        """Add coastlines, country borders, lakes, and a lat/lon grid."""
        # Coastlines
        ax.add_feature(
            cfeature.NaturalEarthFeature(
                "physical", "coastline", self.COASTLINE_RESOLUTION
            ),
            edgecolor=self.COASTLINE_COLOR,
            linewidth=self.COASTLINE_WIDTH,
            facecolor="none",
            zorder=10,
        )

        # Country borders — dashed yellow
        ax.add_feature(
            cfeature.NaturalEarthFeature(
                "cultural", "admin_0_boundary_lines_land", self.COASTLINE_RESOLUTION
            ),
            edgecolor=self.BORDER_COLOR,
            linewidth=self.BORDER_WIDTH,
            linestyle=self.BORDER_STYLE,
            facecolor="none",
            zorder=11,
        )

        # Lakes — semi-transparent
        ax.add_feature(
            cfeature.NaturalEarthFeature(
                "physical", "lakes", self.COASTLINE_RESOLUTION
            ),
            facecolor=cfeature.COLORS["water"],
            alpha=self.LAKE_ALPHA,
            edgecolor="none",
            zorder=9,
        )

        # Lat/lon grid
        step = self._auto_grid_step(bbox)
        mbbox = bbox.with_margin(self.MARGIN_DEG)

        try:
            gl = ax.gridlines(
                crs=ccrs.PlateCarree(),
                draw_labels=True,
                linewidth=0.5,
                color=self.GRID_COLOR,
                alpha=self.GRID_ALPHA,
                linestyle=self.GRID_STYLE,
                zorder=12,
            )
            # Build tick locations within bbox + margin
            lon_ticks = np.arange(
                _round_to(mbbox.lon_min, step), mbbox.lon_max + step, step
            )
            lat_ticks = np.arange(
                _round_to(mbbox.lat_min, step), mbbox.lat_max + step, step
            )
            gl.xlocator = mticker.FixedLocator(lon_ticks.tolist())
            gl.ylocator = mticker.FixedLocator(lat_ticks.tolist())
            gl.xformatter = LONGITUDE_FORMATTER
            gl.yformatter = LATITUDE_FORMATTER
            gl.xlabel_style = {"size": 6, "color": self.GRID_COLOR}
            gl.ylabel_style = {"size": 6, "color": self.GRID_COLOR}
            gl.top_labels = False
            gl.right_labels = False
        except Exception:
            # Gridlines are non-critical — continue silently if they fail
            pass

    def _add_poi_labels(self, ax, bbox: BoundingBox) -> None:
        """Annotate visible POI with white text on a semi-transparent black background."""
        mbbox = bbox.with_margin(self.MARGIN_DEG)
        for lat, lon, name in _POI_LIST:
            if (
                mbbox.lat_min <= lat <= mbbox.lat_max
                and mbbox.lon_min <= lon <= mbbox.lon_max
            ):
                ax.text(
                    lon,
                    lat,
                    name,
                    transform=ccrs.PlateCarree(),
                    fontsize=5,
                    color="white",
                    ha="left",
                    va="bottom",
                    zorder=20,
                    bbox=dict(
                        boxstyle="round,pad=0.2",
                        facecolor="black",
                        alpha=self.POI_BG_ALPHA,
                        edgecolor="none",
                    ),
                )

    # -----------------------------------------------------------------------
    # Pixel-space helpers
    # -----------------------------------------------------------------------

    def _geo_to_pixel(
        self,
        lat: float,
        lon: float,
        bbox: BoundingBox,
        img_width: int,
        img_height: int,
    ) -> tuple[float, float]:
        """Map geographic (lat, lon) → image pixel (x, y).

        Linear mapping:
          lon → x pixel column (left = lon_min, right = lon_max)
          lat → y pixel row   (bottom = lat_min = row 0 in 'lower' origin)

        The figure uses ``origin='lower'`` so row 0 is the bottom of the
        displayed image — no y-flip is needed here; the flip is already
        handled before imshow.
        """
        x = (lon - bbox.lon_min) / (bbox.lon_max - bbox.lon_min) * img_width
        y = (lat - bbox.lat_min) / (bbox.lat_max - bbox.lat_min) * img_height
        return x, y

    def _draw_shapefile_lines(
        self,
        ax,
        shapefile_path: str,
        bbox: BoundingBox,
        img_width: int,
        img_height: int,
        color: str,
        linewidth: float,
        linestyle: str = "-",
        zorder: int = 5,
    ) -> None:
        """Draw Natural Earth line geometries projected to pixel coordinates."""
        try:
            reader = shpreader.Reader(shapefile_path)
        except Exception:
            return

        for geom in reader.geometries():
            lines = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
            for line in lines:
                try:
                    coords = list(line.coords)
                except Exception:
                    continue
                if len(coords) < 2:
                    continue
                pixels = [
                    self._geo_to_pixel(lat, lon, bbox, img_width, img_height)
                    for lon, lat in coords
                ]
                xs = [p[0] for p in pixels]
                ys = [p[1] for p in pixels]
                ax.plot(
                    xs,
                    ys,
                    color=color,
                    linewidth=linewidth,
                    linestyle=linestyle,
                    zorder=zorder,
                    solid_capstyle="round",
                    solid_joinstyle="round",
                )

    # -----------------------------------------------------------------------
    # Public rendering methods
    # -----------------------------------------------------------------------

    def render_satdump(
        self,
        data: np.ndarray,
        bbox: BoundingBox,
        composite_type: str,
        metadata: CBORMetadata,
        output_path: Path,
        north_up: bool = False,
    ) -> Path:
        """Render a SatDump composite by overlaying map features onto the
        native-resolution image in pixel space.

        Approach: instead of placing the image into Cartopy's coordinate
        system (which stretches/distorts it), the image is displayed at its
        native pixel dimensions and coastlines/borders/grid/POIs are drawn
        by converting geographic coordinates → pixel coordinates via a
        simple linear mapping over the swath bounding box.

        Parameters
        ----------
        data:
            Float32 array — (H, W) for thermal, (H, W, 3) for colour.
        bbox:
            Swath geographic extent (WGS84 degrees) — used for the
            geo → pixel mapping.
        composite_type:
            Human-readable name, e.g. "True Color", "Thermal IR".
        metadata:
            CBORMetadata instance for timestamp and satellite name.
        output_path:
            Destination PNG file path.
        north_up:
            True when *data* has already been placed geographically by
            ``scan_geometry.resample_to_equirect``, and so must not be
            flipped across track the way a raw swath is.

        Returns
        -------
        Path
            The written output file path.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        is_thermal = any(kw in composite_type.lower() for kw in self._THERMAL_KEYWORDS)

        # ── 1. Prepare image data ──────────────────────────────────────────
        if is_thermal:
            band = data[:, :, 0] if data.ndim == 3 else data
            display_data = orient_for_display(band, north_up)
        else:
            if data.ndim == 2:
                rgb = np.stack([data, data, data], axis=-1)
            else:
                rgb = data
            rgb = np.clip(rgb, 0.0, 1.0)
            display_data = orient_for_display(rgb, north_up)

        H, W = display_data.shape[:2]

        # ── 2. Figure at native pixel dimensions ──────────────────────────
        fig = plt.figure(figsize=(W / self.DPI, H / self.DPI), dpi=self.DPI)
        # Fill the figure entirely — no matplotlib margins
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W)
        ax.set_ylim(0, H)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_facecolor("black")
        fig.patch.set_facecolor("black")

        # ── 3. Display image at native resolution ─────────────────────────
        if is_thermal:
            im = ax.imshow(
                display_data,
                extent=[0, W, 0, H],
                origin="lower",
                cmap=self.THERMAL_CMAP,
                vmin=0.0,
                vmax=1.0,
                interpolation="bilinear",
                zorder=1,
                aspect="auto",
            )
        else:
            ax.imshow(
                display_data,
                extent=[0, W, 0, H],
                origin="lower",
                interpolation="bilinear",
                zorder=2,
                aspect="auto",
            )

        # ── 4. Coastlines (white) ─────────────────────────────────────────
        coastline_shp = shpreader.natural_earth(
            resolution=self.COASTLINE_RESOLUTION,
            category="physical",
            name="coastline",
        )
        self._draw_shapefile_lines(
            ax,
            coastline_shp,
            bbox,
            W,
            H,
            color=self.COASTLINE_COLOR,
            linewidth=self.COASTLINE_WIDTH,
            zorder=10,
        )

        # ── 5. Country borders (yellow dashed) ────────────────────────────
        borders_shp = shpreader.natural_earth(
            resolution=self.COASTLINE_RESOLUTION,
            category="cultural",
            name="admin_0_boundary_lines_land",
        )
        self._draw_shapefile_lines(
            ax,
            borders_shp,
            bbox,
            W,
            H,
            color=self.BORDER_COLOR,
            linewidth=self.BORDER_WIDTH,
            linestyle=self.BORDER_STYLE,
            zorder=11,
        )

        # ── 6. Lat/lon grid ───────────────────────────────────────────────
        step = self._auto_grid_step(bbox)
        lon_ticks = np.arange(
            _round_to(bbox.lon_min, step), bbox.lon_max + step, step
        )
        lat_ticks = np.arange(
            _round_to(bbox.lat_min, step), bbox.lat_max + step, step
        )

        for lon in lon_ticks:
            if bbox.lon_min <= lon <= bbox.lon_max:
                x, _ = self._geo_to_pixel(bbox.lat_min, lon, bbox, W, H)
                ax.axvline(
                    x=x,
                    color=self.GRID_COLOR,
                    linewidth=0.4,
                    alpha=self.GRID_ALPHA,
                    linestyle=self.GRID_STYLE,
                    zorder=12,
                )
                ax.text(
                    x,
                    H * 0.02,
                    f"{abs(lon):.0f}°{'E' if lon >= 0 else 'W'}",
                    color=self.GRID_COLOR,
                    fontsize=5,
                    ha="center",
                    va="bottom",
                    zorder=13,
                )

        for lat in lat_ticks:
            if bbox.lat_min <= lat <= bbox.lat_max:
                _, y = self._geo_to_pixel(lat, bbox.lon_min, bbox, W, H)
                ax.axhline(
                    y=y,
                    color=self.GRID_COLOR,
                    linewidth=0.4,
                    alpha=self.GRID_ALPHA,
                    linestyle=self.GRID_STYLE,
                    zorder=12,
                )
                ax.text(
                    W * 0.01,
                    y,
                    f"{abs(lat):.0f}°{'N' if lat >= 0 else 'S'}",
                    color=self.GRID_COLOR,
                    fontsize=5,
                    ha="left",
                    va="center",
                    zorder=13,
                )

        # ── 7. POI labels ─────────────────────────────────────────────────
        for poi_lat, poi_lon, name in _POI_LIST:
            if (
                bbox.lat_min <= poi_lat <= bbox.lat_max
                and bbox.lon_min <= poi_lon <= bbox.lon_max
            ):
                px, py = self._geo_to_pixel(poi_lat, poi_lon, bbox, W, H)
                ax.text(
                    px,
                    py,
                    name,
                    fontsize=5,
                    color="white",
                    ha="left",
                    va="bottom",
                    zorder=20,
                    bbox=dict(
                        boxstyle="round,pad=0.2",
                        facecolor="black",
                        alpha=self.POI_BG_ALPHA,
                        edgecolor="none",
                    ),
                )

        # ── 8. Title as text annotation at top of image ───────────────────
        datetime_str = _format_cbor_datetime(metadata)
        satellite = metadata.satellite or "NOAA-20"
        title_line1 = f"{composite_type} — {datetime_str} — {satellite}"
        title_line2 = "Calibration communautaire SatDump — non certifiée NOAA"
        ax.text(
            W / 2,
            H - H * 0.01,
            f"{title_line1}\n{title_line2}",
            fontsize=6,
            color="white",
            ha="center",
            va="top",
            zorder=25,
            bbox=dict(
                boxstyle="round,pad=0.3",
                facecolor="black",
                alpha=0.6,
                edgecolor="none",
            ),
        )

        # ── 9. Save at native resolution ──────────────────────────────────
        fig.savefig(output_path, dpi=self.DPI, pad_inches=0)
        plt.close(fig)

        return output_path

    def render_nasa(
        self,
        data: np.ndarray,
        lat: np.ndarray,
        lon: np.ndarray,
        mode: str,
        metadata: NASAMetadata,
        output_path: Path,
    ) -> Path:
        """Render NASA SDR data with per-pixel lat/lon using pcolormesh.

        Parameters
        ----------
        data:
            Float32 array — (H, W) for thermal (Kelvin), (H, W, 3) for RGB.
        lat:
            Per-pixel latitude array (H, W), float32.
        lon:
            Per-pixel longitude array (H, W), float32.
        mode:
            Rendering mode, e.g. "True Color", "Thermal".
        metadata:
            NASAMetadata instance for title construction.
        output_path:
            Destination PNG file path.

        Returns
        -------
        Path
            The written output file path.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Derive bbox from lat/lon arrays
        valid_lat = lat[np.isfinite(lat)]
        valid_lon = lon[np.isfinite(lon)]
        if valid_lat.size == 0 or valid_lon.size == 0:
            raise ValueError("render_nasa: lat/lon arrays contain no finite values")

        bbox = BoundingBox(
            lat_min=float(valid_lat.min()),
            lat_max=float(valid_lat.max()),
            lon_min=float(valid_lon.min()),
            lon_max=float(valid_lon.max()),
        )
        mbbox = bbox.with_margin(self.MARGIN_DEG)
        _, center_lon = bbox.center()

        projection = ccrs.PlateCarree(central_longitude=center_lon)
        data_crs = ccrs.PlateCarree()

        fig = plt.figure(figsize=(10, 8), dpi=self.DPI)
        ax = fig.add_subplot(1, 1, 1, projection=projection)
        ax.set_extent(
            [mbbox.lon_min, mbbox.lon_max, mbbox.lat_min, mbbox.lat_max],
            crs=data_crs,
        )
        ax.set_facecolor("black")

        is_thermal = any(kw in mode.lower() for kw in self._THERMAL_KEYWORDS)

        # Missing granules leave real time gaps inside the concatenated swath
        # (contact #10: 557 km). Draw each contiguous run separately so no
        # cell is stretched across a hole.
        segments = _split_along_track(lat, lon)

        if is_thermal:
            band = data[:, :, 0] if data.ndim == 3 else data
            # Guard against non-finite lat/lon coordinates (Bug #2 fix).
            # pcolormesh forbids NaN/inf in coordinate arrays; mask them so
            # pcolormesh skips non-finite cells instead of raising ValueError.
            lat, lon, band = _sanitise_thermal_coords(lat, lon, band)
            vmin_k, vmax_k = self.NASA_THERMAL_RANGE
            pcm = None
            for r0, r1 in segments:
                if r1 - r0 < 2:
                    continue
                seg_pcm = ax.pcolormesh(
                    lon[r0:r1],
                    lat[r0:r1],
                    band[r0:r1],
                    transform=data_crs,
                    cmap=self.THERMAL_CMAP,
                    vmin=vmin_k,
                    vmax=vmax_k,
                    shading="auto",
                    zorder=1,
                )
                if pcm is None:
                    pcm = seg_pcm
            if pcm is None:
                raise ValueError("render_nasa: no along-track segment has 2+ rows")
            # Primary colorbar in Kelvin
            cbar = fig.colorbar(pcm, ax=ax, fraction=0.03, pad=0.04, shrink=0.8)
            cbar.set_label("Température de brillance (K)", fontsize=7, color="white")
            cbar.ax.yaxis.set_tick_params(color="white", labelsize=6)
            plt.setp(cbar.ax.yaxis.get_ticklabels(), color="white")

            # Secondary axis in °C
            ax2 = cbar.ax.twinx()
            ax2.set_ylim(vmin_k - 273.15, vmax_k - 273.15)
            ax2.yaxis.set_tick_params(color="white", labelsize=6)
            ax2.set_ylabel("°C", fontsize=7, color="white")
            plt.setp(ax2.yaxis.get_ticklabels(), color="white")
        else:
            # RGB True Color. imshow(extent=bbox) ignores per-pixel geolocation
            # (it maps the array linearly into an axis-aligned rectangle, so a
            # curved swath is drawn as a box). Instead, resample every pixel to
            # its own lat/lon cell on a regular grid (bounded memory), leave
            # empty cells transparent, and draw that grid.
            if data.ndim == 3:
                rgb = np.ma.filled(data, np.nan)
            else:
                rgb = np.stack([np.ma.filled(data, np.nan)] * 3, axis=-1)
            grid = _resample_rgb_to_latlon_grid(rgb, lat, lon, segments)
            if grid is None:
                raise ValueError("render_nasa: no valid true-colour pixel to draw")
            rgba, extent = grid
            ax.imshow(
                rgba,
                origin="lower",
                extent=extent,
                transform=data_crs,
                interpolation="nearest",
                zorder=1,
            )

        self._add_overlays(ax, bbox)
        self._add_poi_labels(ax, bbox)

        # Title
        datetime_str = metadata.datetime_utc or "unknown"
        orbit = metadata.orbit_number
        granule = metadata.granule_id
        title = f"{mode} — {datetime_str} — Orbit {orbit} — {granule}"
        ax.set_title(title, fontsize=7, color="white", pad=4)

        fig.patch.set_facecolor("black")
        fig.tight_layout(pad=0.5)
        fig.savefig(output_path, dpi=self.DPI, bbox_inches="tight", facecolor="black")
        plt.close(fig)

        return output_path


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _round_to(value: float, step: float) -> float:
    """Round *value* down to the nearest multiple of *step*."""
    return np.floor(value / step) * step


_EARTH_RADIUS_KM = 6371.0
# A step between consecutive rows is a data gap when it exceeds this many
# times the median row spacing (contact #10: 557 km hole vs 0.74 km rows).
_GAP_FACTOR = 5.0


def _split_along_track(
    lat: np.ndarray,
    lon: np.ndarray,
    gap_factor: float = _GAP_FACTOR,
) -> list[tuple[int, int]]:
    """Split a concatenated swath into row ranges separated by time gaps.

    Granules are concatenated along axis 0 even when granules are missing
    between them. Drawing the result as one mesh stretches the two edge rows
    across the hole (contact #10: ~280 km each way). This returns
    ``[(start, stop), ...]`` row ranges (stop exclusive) such that no range
    contains a step larger than ``gap_factor`` x the median row spacing.
    Always returns at least one range covering all rows.
    """
    n_rows, n_cols = lat.shape[0], lat.shape[1]
    whole = [(0, n_rows)]
    if n_rows < 3:
        return whole

    c = n_cols // 2
    sl = slice(max(c - 2, 0), c + 3)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)  # all-NaN rows
        clat = np.nanmean(np.asarray(lat, dtype=np.float64)[:, sl], axis=1)
        clon = np.nanmean(np.asarray(lon, dtype=np.float64)[:, sl], axis=1)
    rows = np.flatnonzero(np.isfinite(clat) & np.isfinite(clon))
    if rows.size < 3:
        return whole

    la = np.radians(clat[rows])
    lo = np.radians(clon[rows])
    dla = np.diff(la)
    dlo = np.diff(lo)
    h = np.sin(dla / 2) ** 2 + np.cos(la[:-1]) * np.cos(la[1:]) * np.sin(dlo / 2) ** 2
    dist = 2 * _EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))
    per_row = dist / np.diff(rows)  # km per row, also across NaN rows
    median = float(np.median(per_row))
    if median <= 0:
        return whole

    cuts = rows[1:][per_row > gap_factor * median]
    if cuts.size == 0:
        return whole
    bounds = [0, *[int(x) for x in cuts], n_rows]
    return [(a, b) for a, b in zip(bounds[:-1], bounds[1:]) if b > a]


# True-colour resampling bounds (render job limit is 16 GiB; the I-band swath
# of a 3-granule contact is ~29 M pixels). Grid: <= 16 M cells (192 MB of
# float32 sums + 64 MB counts + 64 MB uint8 RGBA); pixels are binned in chunks.
TC_MAX_GRID_CELLS = 16_000_000
# Never go finer than the source: ~0.9 km lat x ~0.45 km lon at 60N holds
# >= 1 I-band pixel (0.375 km) per cell, so the swath interior has no holes.
TC_MIN_RES_DEG = 0.008
TC_CHUNK_PIXELS = 4_000_000
# An empty cell is filled when at least this many of its 8 neighbours hold data
# (closes isolated holes at the swath edge, never bridges a gap).
TC_FILL_MIN_NEIGHBOURS = 5


def _valid_rgb_pixels(
    rgb: np.ndarray, la: np.ndarray, lo: np.ndarray
) -> np.ndarray:
    """Pixels drawn only if lat, lon AND all of R, G, B are finite."""
    return np.isfinite(la) & np.isfinite(lo) & np.isfinite(rgb).all(axis=-1)


def _resample_rgb_to_latlon_grid(
    rgb: np.ndarray,
    lat: np.ndarray,
    lon: np.ndarray,
    segments: list[tuple[int, int]],
) -> tuple[np.ndarray, list[float]] | None:
    """Bin an (H, W, 3) swath into a regular lat/lon RGBA grid.

    Every pixel is placed at its own (lat, lon) cell and cells are averaged, so
    a curved swath keeps its shape and a time gap between runs stays empty.
    Pixels with a non-finite coordinate or any non-finite channel are
    transparent. Returns ``(rgba_uint8 (ny, nx, 4), [lon0, lon1, lat0, lat1])``
    with row 0 = southernmost (use ``origin="lower"``), or None if nothing is
    valid. Memory is bounded by TC_MAX_GRID_CELLS and TC_CHUNK_PIXELS.
    """
    n_cols = lat.shape[1]
    step = max(1, TC_CHUNK_PIXELS // max(n_cols, 1))
    chunks = [
        (a, min(a + step, r1)) for r0, r1 in segments for a in range(r0, r1, step)
    ]

    # Pass 1: extent of the valid pixels.
    lat_min = lon_min = np.inf
    lat_max = lon_max = -np.inf
    for a, b in chunks:
        ok = _valid_rgb_pixels(rgb[a:b], lat[a:b], lon[a:b])
        if not ok.any():
            continue
        la, lo = lat[a:b][ok], lon[a:b][ok]
        lat_min, lat_max = min(lat_min, float(la.min())), max(lat_max, float(la.max()))
        lon_min, lon_max = min(lon_min, float(lo.min())), max(lon_max, float(lo.max()))
    if not np.isfinite(lat_min):
        return None

    res = max(TC_MIN_RES_DEG, (max(lon_max - lon_min, lat_max - lat_min)) / 4000.0)
    nx = int(np.floor((lon_max - lon_min) / res)) + 1
    ny = int(np.floor((lat_max - lat_min) / res)) + 1
    if nx * ny > TC_MAX_GRID_CELLS:
        res *= float(np.sqrt(nx * ny / TC_MAX_GRID_CELLS))
        nx = int(np.floor((lon_max - lon_min) / res)) + 1
        ny = int(np.floor((lat_max - lat_min) / res)) + 1

    # Pass 2: accumulate sums and counts per cell.
    n_cells = nx * ny
    sums = np.zeros((3, n_cells), dtype=np.float32)
    count = np.zeros(n_cells, dtype=np.int32)
    for a, b in chunks:
        px = rgb[a:b]
        ok = _valid_rgb_pixels(px, lat[a:b], lon[a:b])
        if not ok.any():
            continue
        ix = np.clip(((lon[a:b][ok] - lon_min) / res).astype(np.int64), 0, nx - 1)
        iy = np.clip(((lat[a:b][ok] - lat_min) / res).astype(np.int64), 0, ny - 1)
        idx = iy * nx + ix
        count += np.bincount(idx, minlength=n_cells).astype(np.int32)
        vals = np.clip(px[ok], 0.0, 1.0)
        for c in range(3):
            sums[c] += np.bincount(idx, weights=vals[:, c], minlength=n_cells)
        del ix, iy, idx, vals

    filled = count > 0
    sums = sums.reshape(3, ny, nx)
    count = count.reshape(ny, nx)
    filled = filled.reshape(ny, nx)
    mean = np.zeros((3, ny, nx), dtype=np.float32)
    np.divide(sums, np.maximum(count, 1), out=mean, where=filled[None])
    del sums

    # Close isolated holes: empty cell with enough populated neighbours.
    nb_n = np.zeros((ny, nx), dtype=np.uint8)
    nb_sum = np.zeros((3, ny, nx), dtype=np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            ys = slice(max(dy, 0), ny + min(dy, 0))
            yd = slice(max(-dy, 0), ny + min(-dy, 0))
            xs = slice(max(dx, 0), nx + min(dx, 0))
            xd = slice(max(-dx, 0), nx + min(-dx, 0))
            nb_n[yd, xd] += filled[ys, xs]
            nb_sum[:, yd, xd] += np.where(filled[ys, xs], mean[:, ys, xs], 0.0)
    holes = (~filled) & (nb_n >= TC_FILL_MIN_NEIGHBOURS)
    mean[:, holes] = nb_sum[:, holes] / nb_n[holes]
    filled = filled | holes
    del nb_sum, nb_n

    rgba = np.zeros((ny, nx, 4), dtype=np.uint8)
    for c in range(3):
        rgba[..., c] = np.where(filled, np.round(mean[c] * 255.0), 0).astype(np.uint8)
    rgba[..., 3] = np.where(filled, 255, 0).astype(np.uint8)
    extent = [lon_min, lon_min + nx * res, lat_min, lat_min + ny * res]
    return rgba, extent


def _sanitise_thermal_coords(
    lat: np.ndarray,
    lon: np.ndarray,
    band: np.ndarray,
) -> tuple[np.ma.MaskedArray, np.ma.MaskedArray, np.ma.MaskedArray]:
    """Mask non-finite values in pcolormesh coordinate arrays (Bug #2 fix).

    pcolormesh forbids non-finite (NaN/inf) values in its x/y coordinate
    arrays and raises ValueError on any such input.  The visualize_nasa
    orchestrator fills masked geo pixels with np.nan before calling
    render_nasa, so the thermal branch must sanitise coordinates before
    passing them to pcolormesh.

    A combined finite mask is built from lat AND lon; cells that are
    non-finite in either coordinate are masked in all three arrays so
    pcolormesh skips them cleanly.

    Parameters
    ----------
    lat, lon:
        Per-pixel latitude/longitude float32 arrays (H, W), possibly
        containing NaN or inf at masked/edge pixels.
    band:
        Per-pixel brightness temperature float32 array (H, W).

    Returns
    -------
    tuple of three np.ma.MaskedArray
        (lat, lon, band) with non-finite positions masked.
    """
    finite = np.isfinite(lat) & np.isfinite(lon)
    invalid = ~finite
    return (
        np.ma.masked_where(invalid, lat),
        np.ma.masked_where(invalid, lon),
        np.ma.masked_where(invalid, band),
    )


def _format_cbor_datetime(metadata: CBORMetadata) -> str:
    """Return a human-readable UTC datetime string from CBORMetadata."""
    if metadata.timestamp is not None:
        try:
            return metadata.timestamp.strftime("%Y-%m-%dT%H:%M:%SZ")
        except AttributeError:
            pass
    return "unknown"
