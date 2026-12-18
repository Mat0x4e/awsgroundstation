"""GeoTIFF export for VIIRS visualization pipeline.

Supports two export paths:
- SatDump: georeferenced composite arrays with a known BoundingBox
- NASA: swath data interpolated onto a regular lat/lon grid via scipy
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import from_bounds
from rasterio.windows import Window

from .models import BoundingBox


class GeoTIFFExporter:
    """Exports data as GeoTIFF with EPSG:4326 CRS.

    Requirements 12.1, 12.2, 12.3.
    """

    TARGET_CRS = "EPSG:4326"
    NASA_RESOLUTION_DEG = 0.0067  # ~750 m
    QUERY_BUDGET = 500_000  # max grid points evaluated per strip (memory bound)

    # Memory bounds for export_nasa (see aws-knowledge.md "GeoTIFF swath export").
    # Delaunay triangulation costs ~650-750 B per input point (measured, scipy
    # 1.13 / qhull), so the point count -- not the output grid -- is what blew a
    # 16 GiB container on a 3-granule I-band swath (~29.5 M points -> ~20 GiB).
    # 3 M points -> ~2.2 GiB triangulation. Input is thinned by a uniform 2-D
    # stride before triangulation (stride 3 on I-band data = ~1.1 km spacing).
    MAX_TRIANGULATION_POINTS = 3_000_000
    # Output grid cap. Grid rows are written in windows so the grid is never
    # held in memory, but the file itself still scales with it (3 bands x 4 B).
    # The wide polar swath is ~63 M px at 0.0067 deg; 100 M px = 1.2 GB on disk.
    MAX_GRID_PIXELS = 100_000_000

    # ------------------------------------------------------------------ #
    # Planning helpers (pure functions, unit-testable without a swath)     #
    # ------------------------------------------------------------------ #

    @classmethod
    def plan_grid(
        cls,
        lon_min: float,
        lon_max: float,
        lat_min: float,
        lat_max: float,
    ) -> tuple[float, int, int]:
        """Return ``(resolution_deg, width, height)`` for the output grid.

        Starts from NASA_RESOLUTION_DEG and coarsens uniformly when the grid
        would exceed MAX_GRID_PIXELS.
        """
        res = cls.NASA_RESOLUTION_DEG
        width = max(1, int(math.ceil((lon_max - lon_min) / res)))
        height = max(1, int(math.ceil((lat_max - lat_min) / res)))
        if width * height > cls.MAX_GRID_PIXELS:
            res *= math.sqrt(width * height / cls.MAX_GRID_PIXELS)
            # floor, so the coarsened grid is guaranteed <= MAX_GRID_PIXELS
            width = max(1, int((lon_max - lon_min) / res))
            height = max(1, int((lat_max - lat_min) / res))
        return res, width, height

    @classmethod
    def estimate_peak_bytes(cls, n_points: int, n_bands: int, width: int) -> int:
        """Rough peak memory of export_nasa: triangulation + values + one strip."""
        n_tri = min(n_points, cls.MAX_TRIANGULATION_POINTS)
        triangulation = n_tri * 750  # measured upper bound, B/point
        values = n_tri * (n_bands * 4 + 16)
        rows = max(1, cls.QUERY_BUDGET // max(width * n_bands, 1))
        strip = rows * width * n_bands * 8 * 3
        return triangulation + values + strip

    @classmethod
    def _thin_indices(cls, shape: tuple[int, ...]) -> tuple[np.ndarray, ...]:
        """Index arrays (row, col) of a uniform stride cut that fits the budget.

        The last row / column are always kept so the swath extent is preserved.
        """
        n = int(np.prod(shape))
        if len(shape) != 2 or n <= cls.MAX_TRIANGULATION_POINTS:
            return tuple(np.arange(s) for s in shape)
        # Uniform (possibly fractional) stride in both axes: keeps the result
        # close to the budget instead of overshooting by an integer-step jump,
        # and always includes first and last row/column.
        keep = math.sqrt(cls.MAX_TRIANGULATION_POINTS / n)
        return tuple(
            np.unique(
                np.round(np.linspace(0, s - 1, max(2, int(s * keep)))).astype(np.intp)
            )
            for s in shape
        )

    # Footprint mask (see aws-knowledge.md "GeoTIFF swath export"):
    # LinearNDInterpolator fills the whole convex hull of the input points, so a
    # curved polar swath grew straight-edged wedges of fabricated values beyond
    # the real swath edge (contact #11: ~13 M cells). Output cells are kept only
    # where the morphological closing of the binned input pixels covers them.
    FOOTPRINT_SPACING_PERCENTILE = 99.0
    FOOTPRINT_MAX_RADIUS = 64  # cells; bounds strip margins for degenerate input

    @classmethod
    def _footprint_radius(
        cls,
        lon2d: np.ndarray,
        lat2d: np.ndarray,
        valid2d: np.ndarray,
        dx: float,
        dy: float,
    ) -> tuple[int, int]:
        """Return ``(radius, edge)`` in grid cells.

        ``radius`` is the closing radius that bridges the gaps between kept pixels;
        ``edge`` (half the median spacing) is a final dilation that puts the
        footprint edge back where the thinned-away edge pixels were.

        Measured from the spacing of neighbouring valid pixels of the (thinned)
        swath, in output-grid cells, so it follows the thinning stride, the
        grid resolution and the lon stretching at high latitude.
        """
        gaps = []
        for axis in (0, 1):
            a = [slice(None)] * 2
            b = [slice(None)] * 2
            a[axis], b[axis] = slice(0, -1), slice(1, None)
            a, b = tuple(a), tuple(b)
            ok = valid2d[a] & valid2d[b]
            if not ok.any():
                continue
            gx = np.abs(lon2d[b][ok] - lon2d[a][ok]) / dx
            gy = np.abs(lat2d[b][ok] - lat2d[a][ok]) / dy
            gaps.append(np.maximum(gx, gy))
        if not gaps:
            return 1, 0
        allgaps = np.concatenate(gaps)
        spacing = float(np.percentile(allgaps, cls.FOOTPRINT_SPACING_PERCENTILE))
        edge = int(min(cls.FOOTPRINT_MAX_RADIUS, math.ceil(float(np.median(allgaps)) / 2.0)))
        # A cell can be s/sqrt(2) from its nearest pixel in a rotated lattice of
        # spacing s (Chebyshev), so s/2 would leave pinholes: use 0.75 s.
        radius = int(min(cls.FOOTPRINT_MAX_RADIUS, max(1, math.ceil(0.75 * spacing) + 1)))
        return radius, edge

    @staticmethod
    def _bin_footprint(
        lon: np.ndarray,
        lat: np.ndarray,
        lon_min: float,
        lat_min: float,
        dx: float,
        dy: float,
        width: int,
        height: int,
    ) -> np.ndarray:
        """uint8 (height, width) grid, 1 where at least one input pixel falls."""
        hit = np.zeros((height, width), dtype=np.uint8)
        ix = np.clip(((lon - lon_min) / dx).astype(np.intp), 0, width - 1)
        iy = np.clip(((lat - lat_min) / dy).astype(np.intp), 0, height - 1)
        hit[iy, ix] = 1
        return hit

    @staticmethod
    def _footprint_rows(
        hit: np.ndarray, r0: int, r1: int, radius: int, edge: int = 0
    ) -> np.ndarray:
        """Boolean footprint for grid rows r0:r1: closing, then ``edge`` dilation."""
        from scipy.ndimage import maximum_filter1d, minimum_filter1d

        height = hit.shape[0]
        m = 2 * radius + edge  # margin so both filters see real data at strip borders
        a, b = max(0, r0 - m), min(height, r1 + m)
        blk = hit[a:b]
        size = 2 * radius + 1
        blk = maximum_filter1d(blk, size, axis=0, mode="constant", cval=0)
        blk = maximum_filter1d(blk, size, axis=1, mode="constant", cval=0)
        blk = minimum_filter1d(blk, size, axis=0, mode="nearest")
        blk = minimum_filter1d(blk, size, axis=1, mode="nearest")
        if edge:
            blk = maximum_filter1d(blk, 2 * edge + 1, axis=0, mode="constant", cval=0)
            blk = maximum_filter1d(blk, 2 * edge + 1, axis=1, mode="constant", cval=0)
        return blk[r0 - a : r1 - a].astype(bool)

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def export_satdump(
        self,
        data: np.ndarray,
        bbox: BoundingBox,
        output_path: Path,
    ) -> Path:
        """Export a SatDump composite array as a float32 GeoTIFF.

        Parameters
        ----------
        data:
            Float32 array of shape (H, W) for single-band (Thermal IR)
            or (H, W, 3) for three-band (false-colour I1/I2/I3 / true colour).
        bbox:
            Geographic bounding box in WGS84 degrees.
        output_path:
            Destination file path (will be created or overwritten).

        Returns
        -------
        Path
            The *output_path* that was written.
        """
        output_path = Path(output_path)
        data = np.asarray(data, dtype=np.float32)

        if data.ndim == 3:
            # (H, W, 3) → rasterio wants (bands, H, W)
            height, width, _ = data.shape
            bands = np.transpose(data, (2, 0, 1))  # (3, H, W)
            count = 3
        elif data.ndim == 2:
            height, width = data.shape
            bands = data[np.newaxis, :, :]  # (1, H, W)
            count = 1
        else:
            raise ValueError(
                f"data must be 2-D (H, W) or 3-D (H, W, 3), got shape {data.shape}"
            )

        transform = from_bounds(
            west=bbox.lon_min,
            south=bbox.lat_min,
            east=bbox.lon_max,
            north=bbox.lat_max,
            width=width,
            height=height,
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(
            output_path,
            mode="w",
            driver="GTiff",
            height=height,
            width=width,
            count=count,
            dtype=rasterio.float32,
            crs=CRS.from_epsg(4326),
            transform=transform,
            nodata=float("nan"),
        ) as dst:
            dst.write(bands)

        return output_path

    def export_nasa(
        self,
        data: np.ndarray,
        lat: np.ndarray,
        lon: np.ndarray,
        output_path: Path,
    ) -> Path:
        """Interpolate swath data onto a regular grid and export as GeoTIFF.

        Supports both single-band and three-band RGB swath data:

        * Single-band (Thermal IR): *data* has shape ``(H, W)`` (or any shape
          that matches *lat*/*lon*). A 1-band float32 GeoTIFF is written.
        * Three-band (NASA false colour / true colour): *data* has shape ``(H, W, 3)`` while
          *lat*/*lon* stay ``(H, W)``. A 3-band float32 GeoTIFF is written.

        Memory is bounded: the swath is thinned to at most
        MAX_TRIANGULATION_POINTS before triangulation, the output grid is
        capped at MAX_GRID_PIXELS, and rows are written to disk strip by strip.

        Parameters
        ----------
        data:
            Float array of measured values. Either per-pixel scalars with the
            same shape as *lat*/*lon*, or an ``(H, W, 3)`` RGB cube whose first
            two axes match *lat*/*lon*.
        lat:
            Array of per-pixel latitudes, shape ``(H, W)``.
        lon:
            Array of per-pixel longitudes, shape ``(H, W)``.
        output_path:
            Destination file path.

        Returns
        -------
        Path
            The *output_path* that was written.
        """
        # LinearNDInterpolator lets us build the triangulation once and evaluate
        # the target grid in strips, bounding peak memory.
        from scipy.interpolate import LinearNDInterpolator  # heavy dep — import lazily

        output_path = Path(output_path)
        lat = np.asarray(lat)
        lon = np.asarray(lon)
        data = np.asarray(data)

        # Thin BEFORE any full-size float64 copy / ravel: the triangulation is
        # the memory hog (~700 B per point), not the arrays themselves.
        if lat.ndim == 2 and lat.shape == lon.shape and data.shape[:2] == lat.shape:
            ri, ci = self._thin_indices(lat.shape)
            sel = np.ix_(ri, ci)
            lat, lon, data = lat[sel], lon[sel], data[sel]
        else:
            n = lat.size
            if n > self.MAX_TRIANGULATION_POINTS:
                step = int(math.ceil(n / self.MAX_TRIANGULATION_POINTS))
                lat = lat.ravel()[::step]
                lon = lon.ravel()[::step]
                data = data.reshape(n, -1)[::step] if data.ndim == 3 else data.ravel()[::step]

        data = np.asarray(data, dtype=np.float32)
        lat_flat = np.asarray(lat, dtype=np.float64).ravel()
        lon_flat = np.asarray(lon, dtype=np.float64).ravel()

        # Determine band count. A 3-D array is interpreted as (H, W, bands);
        # anything else is flattened to a single per-pixel channel.
        if data.ndim == 3:
            n_bands = data.shape[2]
            values = data.reshape(-1, n_bands)
            data_finite = np.all(np.isfinite(values), axis=1)
        else:
            n_bands = 1
            values = data.ravel()[:, np.newaxis]  # (N, 1)
            data_finite = np.isfinite(values[:, 0])

        # Drop fill values / masked pixels (shared across all bands so the
        # triangulation is built once on a single consistent point set).
        valid = data_finite & np.isfinite(lat_flat) & np.isfinite(lon_flat)
        values = values[valid]
        lat_valid = lat_flat[valid]
        lon_valid = lon_flat[valid]

        lat_min, lat_max = float(lat_valid.min()), float(lat_valid.max())
        lon_min, lon_max = float(lon_valid.min()), float(lon_valid.max())

        res, width, height = self.plan_grid(lon_min, lon_max, lat_min, lat_max)
        dx = (lon_max - lon_min) / width
        dy = (lat_max - lat_min) / height
        # Pixel centres, consistent with the from_bounds transform below.
        grid_lon = lon_min + (np.arange(width) + 0.5) * dx
        grid_lat = lat_min + (np.arange(height) + 0.5) * dy

        # Footprint of the real swath on the output grid (1 B/cell, <= 100 MB).
        if lat.ndim == 2 and lat.shape == lon.shape:
            radius, edge = self._footprint_radius(
                np.asarray(lon, dtype=np.float64),
                np.asarray(lat, dtype=np.float64),
                valid.reshape(lat.shape),
                dx,
                dy,
            )
        else:
            # Flattened input: no neighbour structure, estimate from density.
            edge = 1
            radius = int(
                min(
                    self.FOOTPRINT_MAX_RADIUS,
                    max(2, math.ceil(math.sqrt(width * height / max(len(lat_valid), 1))) + 1),
                )
            )
        footprint = self._bin_footprint(
            lon_valid, lat_valid, lon_min, lat_min, dx, dy, width, height
        )
        lat_flat, lon_flat = lat_valid, lon_valid

        # Build the triangulation ONCE on the valid (lon, lat) points; all
        # channels share it.
        interp = LinearNDInterpolator(
            np.column_stack((lon_flat, lat_flat)), values
        )
        del lat_flat, lon_flat, lat_valid, lon_valid, values  # interpolator keeps its own copies

        transform = from_bounds(
            west=lon_min,
            south=lat_min,
            east=lon_max,
            north=lat_max,
            width=width,
            height=height,
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        per_row = max(width * n_bands, 1)
        rows_per_strip = max(1, min(height, self.QUERY_BUDGET // per_row))
        # Write to <name>.part and rename on success: a SIGKILL mid-export must
        # not leave a truncated .tif that would be uploaded as a product.
        part_path = output_path.with_name(output_path.name + ".part")
        with rasterio.open(
            part_path,
            mode="w",
            driver="GTiff",
            height=height,
            width=width,
            count=n_bands,
            dtype=rasterio.float32,
            crs=CRS.from_epsg(4326),
            transform=transform,
            nodata=float("nan"),
        ) as dst:
            # Evaluate row-strips (south -> north) and write each straight to
            # its window; rasterio is north-up so grid row r lands at file row
            # height-1-r. The full (bands, H, W) grid is never in memory.
            for r0 in range(0, height, rows_per_strip):
                r1 = min(r0 + rows_per_strip, height)
                gx, gy = np.meshgrid(grid_lon, grid_lat[r0:r1])
                strip = interp(gx, gy)  # (rows, width) or (rows, width, bands)
                if strip.ndim == 2:
                    strip = strip[:, :, np.newaxis]
                # Nodata (NaN) outside the real swath: the interpolator alone
                # fills the whole convex hull.
                outside = ~self._footprint_rows(footprint, r0, r1, radius, edge)
                strip = np.where(outside[:, :, np.newaxis], np.nan, strip)
                # (rows, width, bands) -> (bands, rows, width), north-up flip
                out = np.transpose(strip, (2, 0, 1))[:, ::-1, :].astype(np.float32)
                dst.write(out, window=Window(0, height - r1, width, r1 - r0))

        os.replace(part_path, output_path)
        return output_path

    # ------------------------------------------------------------------ #
    # Feature flag                                                         #
    # ------------------------------------------------------------------ #

    @staticmethod
    def is_enabled() -> bool:
        """Return True when GeoTIFF export is enabled via environment variable."""
        return os.environ.get("ENABLE_GEOTIFF", "false").lower() == "true"
