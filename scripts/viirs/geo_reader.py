"""VIIRS GEO HDF5 file reader for per-pixel geolocation.

Handles opening CSPP-produced VIIRS GEO HDF5 files (GITCO for I-band,
GMTCO for M-band), extracting Latitude and Longitude datasets, and
masking invalid pixels (fill values below -900).

CSPP SDR 4.1.1 emits terrain-corrected geolocation by default, so GITCO/GMTCO
with the ``*-GEO-TC_All`` groups are the names actually produced. The ellipsoid
variants (GIGTO/GMODO, ``*-GEO_All``) are accepted as a fallback.

Verified against real CSPP output from contact #3 (2026-06-30): GMTCO reads as
(768, 3200) and GITCO as (1536, 6400) per granule.

Actual CSPP HDF5 structure::

    All_Data/
        VIIRS-IMG-GEO-TC_All/       # GITCO, terrain-corrected (preferred)
            Latitude    # float32 per-pixel latitudes
            Longitude   # float32 per-pixel longitudes
        VIIRS-MOD-GEO-TC_All/       # GMTCO, terrain-corrected (preferred)
            Latitude    # float32 per-pixel latitudes
            Longitude   # float32 per-pixel longitudes

    # fallback, ellipsoid geolocation:
    #   VIIRS-IMG-GEO_All/ (GIGTO), VIIRS-MOD-GEO_All/ (GMODO)
"""

from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np


class InvalidGEOFileError(Exception):
    """Raised when an HDF5 file does not contain the expected GEO group."""

    def __init__(self, h5_path: Path, expected_group: str, groups_found: list[str]) -> None:
        self.h5_path = h5_path
        self.expected_group = expected_group
        self.groups_found = groups_found
        groups_str = ", ".join(groups_found) if groups_found else "(no groups found)"
        super().__init__(
            f"Expected GEO group '{expected_group}' not found in '{h5_path}'. "
            f"Groups present: {groups_str}"
        )


class GEOReader:
    """Reads HDF5 geolocation files for per-pixel lat/lon.

    Supports VIIRS GEO files produced by the CSPP (Community Satellite
    Processing Package) and similar NASA-standard HDF5 products.  The
    reader locates the expected group inside ``All_Data/``, extracts
    the ``Latitude`` and ``Longitude`` datasets as float32, and masks
    any pixel whose value falls below ``INVALID_THRESHOLD`` (-900.0).

    Constants
    ---------
    IBAND_GROUPS : tuple[str, ...]
        Candidate HDF5 group names for I-band geolocation, terrain-corrected
        first: GITCO then GIGTO.
    MBAND_GROUPS : tuple[str, ...]
        Candidate HDF5 group names for M-band geolocation, terrain-corrected
        first: GMTCO then GMODO.
    INVALID_THRESHOLD : float
        Pixel values below this threshold are masked as invalid.
        NASA VIIRS GEO fill values are typically -999.3 or -999.9.
    """

    # CSPP emits terrain-corrected geo (GITCO/GMTCO, "*-GEO-TC_All") by default;
    # the ellipsoid variants (GIGTO/GMODO, "*-GEO_All") are accepted as a
    # fallback. Terrain-corrected is preferred, so it is listed first.
    IBAND_GROUPS: tuple[str, ...] = ("VIIRS-IMG-GEO-TC_All", "VIIRS-IMG-GEO_All")
    MBAND_GROUPS: tuple[str, ...] = ("VIIRS-MOD-GEO-TC_All", "VIIRS-MOD-GEO_All")
    INVALID_THRESHOLD: float = -900.0

    # ------------------------------------------------------------------ #
    # Public interface                                                      #
    # ------------------------------------------------------------------ #

    def read_iband(
        self, h5_path: Path
    ) -> tuple[np.ma.MaskedArray, np.ma.MaskedArray]:
        """Open a GITCO/GIGTO GEO HDF5 file and return I-band lat/lon arrays.

        Extracts ``Latitude`` and ``Longitude`` from the
        ``VIIRS-IMG-GEO-TC_All`` group (falling back to ``VIIRS-IMG-GEO_All``),
        casts to float32, and masks pixels whose value is less than -900.  The
        resulting arrays match the spatial dimensions of the corresponding
        I-band SDR data — (1536, 6400) for one granule.

        Parameters
        ----------
        h5_path:
            Path to the VIIRS I-band GEO HDF5 file (GITCO, or GIGTO).

        Returns
        -------
        tuple[np.ma.MaskedArray, np.ma.MaskedArray]
            ``(lat, lon)`` — float32 masked arrays of shape ``(H, W)``.
            Pixels where the raw value was below -900 are masked
            (``fill_value=np.nan``).

        Raises
        ------
        InvalidGEOFileError
            If the file contains neither the ``VIIRS-IMG-GEO-TC_All`` nor the
            ``VIIRS-IMG-GEO_All`` group under ``All_Data/``.
        """
        return self._read_latlon(h5_path, self.IBAND_GROUPS)

    def read_mband(
        self, h5_path: Path
    ) -> tuple[np.ma.MaskedArray, np.ma.MaskedArray]:
        """Open a GMTCO/GMODO GEO HDF5 file and return M-band lat/lon arrays.

        Extracts ``Latitude`` and ``Longitude`` from the
        ``VIIRS-MOD-GEO-TC_All`` group (falling back to ``VIIRS-MOD-GEO_All``),
        casts to float32, and masks pixels whose value is less than -900.  The
        resulting arrays match the spatial dimensions of the corresponding
        M-band SDR data — (768, 3200) for one granule.

        Parameters
        ----------
        h5_path:
            Path to the VIIRS M-band GEO HDF5 file (GMTCO, or GMODO).

        Returns
        -------
        tuple[np.ma.MaskedArray, np.ma.MaskedArray]
            ``(lat, lon)`` — float32 masked arrays of shape ``(H, W)``.
            Pixels where the raw value was below -900 are masked
            (``fill_value=np.nan``).

        Raises
        ------
        InvalidGEOFileError
            If the file contains neither the ``VIIRS-MOD-GEO-TC_All`` nor the
            ``VIIRS-MOD-GEO_All`` group under ``All_Data/``.
        """
        return self._read_latlon(h5_path, self.MBAND_GROUPS)

    def read_solar_zenith_mband(self, h5_path: Path) -> np.ma.MaskedArray:
        """Return the per-pixel solar zenith angle (degrees) from a GMTCO/GMODO file.

        ``SolarZenithAngle`` lives in the M-band GEO group, same shape as the
        M-band lat/lon. Fill values (< ``INVALID_THRESHOLD``) are masked. Night
        pixels are valid (angles above 90 degrees); the caller applies the cut-off.
        """
        with h5py.File(h5_path, "r") as h5file:
            group = self._find_geo_group(h5file, self.MBAND_GROUPS)
            sza = group["SolarZenithAngle"][()].astype(np.float32)
        return np.ma.masked_array(
            data=sza,
            mask=sza < self.INVALID_THRESHOLD,
            fill_value=np.nan,
            dtype=np.float32,
        )

    # ------------------------------------------------------------------ #
    # Private helpers                                                       #
    # ------------------------------------------------------------------ #

    def _find_geo_group(
        self, h5file: h5py.File, group_names: tuple[str, ...]
    ) -> h5py.Group:
        """Return the first HDF5 group matching any of *group_names* in ``All_Data/``.

        Searches recursively through the file for a group whose final path
        component equals one of *group_names* (the CSPP convention places it
        under ``All_Data/<group_name>``). Candidates are tried in order, so the
        preferred (terrain-corrected) group wins when both are present.

        Parameters
        ----------
        h5file:
            An open ``h5py.File`` object.
        group_names:
            Ordered candidate group names, e.g.
            ``("VIIRS-IMG-GEO-TC_All", "VIIRS-IMG-GEO_All")``.

        Returns
        -------
        h5py.Group
            The located GEO group.

        Raises
        ------
        InvalidGEOFileError
            If no group matching any candidate is found in the file.
        """
        found: dict[str, h5py.Group] = {}
        all_group_names: list[str] = []

        def _visitor(name: str, obj: h5py.HLObject) -> None:
            if isinstance(obj, h5py.Group):
                all_group_names.append(name)
                leaf = name.split("/")[-1]
                if leaf in group_names and leaf not in found:
                    found[leaf] = obj  # type: ignore[assignment]

        h5file.visititems(_visitor)

        # Honour candidate priority (terrain-corrected before ellipsoid).
        for candidate in group_names:
            if candidate in found:
                return found[candidate]

        raise InvalidGEOFileError(
            h5_path=Path(h5file.filename),
            expected_group=" | ".join(group_names),
            groups_found=all_group_names,
        )

    def _read_latlon(
        self, h5_path: Path, group_names: tuple[str, ...]
    ) -> tuple[np.ma.MaskedArray, np.ma.MaskedArray]:
        """Core reader: open the file, locate the GEO group, mask, return arrays.

        Parameters
        ----------
        h5_path:
            Path to the VIIRS GEO HDF5 file.
        group_names:
            Ordered candidate HDF5 group names (``IBAND_GROUPS`` or
            ``MBAND_GROUPS``).

        Returns
        -------
        tuple[np.ma.MaskedArray, np.ma.MaskedArray]
            ``(lat, lon)`` as float32 masked arrays.  Pixels below
            ``INVALID_THRESHOLD`` are masked with ``fill_value=np.nan``.
        """
        with h5py.File(h5_path, "r") as h5file:
            geo_group = self._find_geo_group(h5file, group_names)

            # Read raw arrays and cast to float32 immediately.
            lat_raw: np.ndarray = geo_group["Latitude"][()].astype(np.float32)
            lon_raw: np.ndarray = geo_group["Longitude"][()].astype(np.float32)

        # Build invalid-pixel masks: any value below the threshold is fill data.
        lat_mask = lat_raw < self.INVALID_THRESHOLD
        lon_mask = lon_raw < self.INVALID_THRESHOLD

        lat = np.ma.masked_array(
            data=lat_raw,
            mask=lat_mask,
            fill_value=np.nan,
            dtype=np.float32,
        )
        lon = np.ma.masked_array(
            data=lon_raw,
            mask=lon_mask,
            fill_value=np.nan,
            dtype=np.float32,
        )

        return lat, lon
