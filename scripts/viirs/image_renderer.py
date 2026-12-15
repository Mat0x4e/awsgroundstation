"""VIIRS image renderer for the NASA processing path.

Applies contrast stretching, gamma correction, destriping, and false-colour
assembly to calibrated VIIRS reflectance bands.  Used downstream of
:class:`~scripts.viirs.sdr_reader.SDRReader` to produce display-ready RGB
imagery from I-band SDR granules.

Processing pipeline per band::

    SDRReader.read_reflectance()
        → contrast_stretch()   # clip [p2, p98], scale to [0, 1]
        → gamma_correct()      # pixel^γ  (γ = 0.5)
        → assemble_false_color() # stack I1/I2/I3 → (H, W, 3) RGB

Destriping is an optional pre-processing step that corrects the systematic
scan-line offset introduced by VIIRS's 16-detector array before the contrast
stretch is applied::

    destripe()   # subtract per-detector column-wise median
        → contrast_stretch()
        → gamma_correct()
"""

from __future__ import annotations

import warnings

import numpy as np


class ImageRenderer:
    """Applies contrast stretch, gamma correction, and destriping for NASA path.

    All methods accept and return ``numpy`` arrays.  Masked arrays are handled
    in :meth:`contrast_stretch` and :meth:`assemble_false_color`; the remaining
    methods operate on plain ``ndarray`` values produced after stretching.

    Constants
    ---------
    GAMMA : float
        Default gamma exponent for :meth:`gamma_correct` (γ = 0.5).
    PERCENTILE_LOW : int
        Lower percentile for contrast stretching (p2).
    PERCENTILE_HIGH : int
        Upper percentile for contrast stretching (p98).
    VIIRS_DETECTORS : int
        Number of detectors in the VIIRS focal plane array (16).
    """

    GAMMA: float = 0.5
    PERCENTILE_LOW: int = 2
    PERCENTILE_HIGH: int = 98
    VIIRS_DETECTORS: int = 32  # I-bands (I1-I3): 32 detectors per scan; M-bands have 16

    # --- true colour (M5/M4/M3) -------------------------------------------------
    # SDR "Reflectance" is NOT normalised for the sun: it is rho*cos(sza). We
    # divide by cos(sza), but never by less than cos(TRUE_COLOR_SZA_CLAMP_DEG)
    # (x5.76 max: more would only amplify noise) and drop pixels past
    # TRUE_COLOR_SZA_MAX_DEG (terminator: the signal is below the noise).
    TRUE_COLOR_SZA_CLAMP_DEG: float = 80.0
    TRUE_COLOR_SZA_MAX_DEG: float = 85.0
    # FIXED stretch (identical for every granule and pass, never a percentile):
    # linear reflectance [LOW, HIGH] -> [0, 1], then display gamma 1/2.2 (the
    # sRGB-like encoding that makes linear reflectance look natural on a screen).
    TRUE_COLOR_REFL_LOW: float = 0.0
    TRUE_COLOR_REFL_HIGH: float = 1.0
    TRUE_COLOR_GAMMA: float = 1.0 / 2.2

    # ------------------------------------------------------------------ #
    # Public interface                                                      #
    # ------------------------------------------------------------------ #

    def contrast_stretch(self, band: np.ma.MaskedArray) -> np.ndarray:
        """Clip to [p2, p98] percentile range, then scale to [0, 1].

        Masked (fill) pixels are excluded from percentile computation so that
        invalid-data sentinels do not skew the stretch range.  After scaling,
        the result is a plain ``ndarray`` — the mask is consumed here and
        clipped-zero values are used in place of masked pixels (they will be
        gamma-compressed to 0, which renders as black).

        Parameters
        ----------
        band:
            Calibrated reflectance as a masked array of shape ``(H, W)``.
            Masked pixels (fill values) are ignored in percentile statistics.

        Returns
        -------
        np.ndarray
            Float32 array of shape ``(H, W)`` with values in ``[0, 1]``.
        """
        # Compute percentiles from valid (unmasked) data only.
        valid_data = band.compressed()  # 1-D array of unmasked values

        if valid_data.size == 0:
            # Entire band is masked — return zeros.
            return np.zeros(band.shape, dtype=np.float32)

        p_low = float(np.percentile(valid_data, self.PERCENTILE_LOW))
        p_high = float(np.percentile(valid_data, self.PERCENTILE_HIGH))

        # Retrieve underlying data (fill pixels become 0 after clipping).
        raw = np.ma.filled(band, fill_value=0.0).astype(np.float32)

        # Clip to [p_low, p_high] and scale to [0, 1].
        if p_high == p_low:
            # Degenerate case: flat band — avoid division by zero.
            return np.zeros(band.shape, dtype=np.float32)

        stretched = (raw - p_low) / (p_high - p_low)
        return np.clip(stretched, 0.0, 1.0).astype(np.float32)

    def gamma_correct(self, band: np.ndarray, gamma: float = GAMMA) -> np.ndarray:
        """Apply gamma correction: ``output = input ^ gamma``.

        Assumes input values are in ``[0, 1]``.  Raising to a fractional
        exponent (default γ = 0.5, i.e. square root) brightens mid-tones and
        makes dim surface features visible.

        Parameters
        ----------
        band:
            Float32 array in ``[0, 1]``, shape ``(H, W)``.
        gamma:
            Exponent applied element-wise.  Defaults to :attr:`GAMMA` (0.5).

        Returns
        -------
        np.ndarray
            Float32 array of the same shape as *band*, values in ``[0, 1]``.
        """
        # np.power handles the [0, 1] domain safely; negative values would
        # produce NaN for fractional exponents, but contrast_stretch guarantees
        # the input is non-negative.
        return np.power(band.astype(np.float32), gamma, dtype=np.float32)

    def destripe(self, band: np.ma.MaskedArray) -> np.ma.MaskedArray:
        """Correct inter-detector striping by subtracting column-wise medians.

        VIIRS images lines sequentially using 32 detectors (I-bands) arranged in an
        along-scan array.  Lines are assigned to detectors cyclically: line 0
        -> detector 0, line 1 -> detector 1, ..., line 31 -> detector 31, line 32
        -> detector 0 again, etc.  Each detector has a slightly different
        radiometric response, producing horizontal stripes every 16 lines.

        This method removes the systematic offset for each detector by
        computing the **column-wise median** across all rows belonging to that
        detector and subtracting it from those rows.  The correction is applied
        independently per column so that real along-track gradients (land/sea
        transitions, cloud edges) are preserved.

        Masked pixels are excluded from the median computation (Bug #3 fix):
        np.ma.median is used so that fill/invalid pixels do not corrupt the
        per-detector column medians.  For fully-masked columns the median is
        undefined; a neutral correction of 0.0 is applied (fill=0.0).  The
        input mask is restored on the output so downstream callers can
        distinguish valid from invalid pixels.

        The result is clipped to ``[0, 1]`` to prevent negative artefacts from
        over-correction.  This is appropriate for both raw reflectance (which
        is approximately [0,1] for VIIRS I-bands) and for contrast-stretched
        data.

        Parameters
        ----------
        band:
            Masked array of shape ``(H, W)`` -- either raw reflectance
            (before contrast_stretch) or a stretched plain ndarray wrapped in
            a masked array.  Plain ndarrays are also accepted (treated as
            fully unmasked).

        Returns
        -------
        np.ma.MaskedArray
            Destriped masked array of the same shape, clipped to ``[0, 1]``,
            with the original mask preserved.
        """
        # Extract mask and data; always work on a float32 copy
        if isinstance(band, np.ma.MaskedArray):
            original_mask = np.ma.getmaskarray(band).copy()
            data = band.data.astype(np.float32).copy()
        else:
            original_mask = np.zeros(band.shape, dtype=bool)
            data = np.asarray(band, dtype=np.float32).copy()

        n_rows = data.shape[0]
        n_det = self.VIIRS_DETECTORS

        # Masked pixels -> NaN so the medians ignore them.
        work = np.where(original_mask, np.nan, data)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=RuntimeWarning)  # all-NaN
            all_median = np.nanmedian(work, axis=0)  # per column, all rows

            for detector in range(n_det):
                row_indices = np.arange(detector, n_rows, n_det)
                if row_indices.size == 0:
                    continue
                det_median = np.nanmedian(work[row_indices, :], axis=0)
                # Bias of this detector RELATIVE to the other detectors, as one
                # robust scalar (median over columns): per-column estimates
                # carry scene noise larger than the stripe itself. Columns with
                # no valid data give NaN and are ignored (neutral correction).
                diff = det_median - all_median
                diff = diff[np.isfinite(diff)]
                bias = float(np.median(diff)) if diff.size else 0.0
                data[row_indices, :] -= np.float32(bias)

        clipped = np.clip(data, 0.0, 1.0).astype(np.float32)
        return np.ma.masked_array(clipped, mask=original_mask)

    def assemble_false_color(
        self,
        i1: np.ma.MaskedArray,
        i2: np.ma.MaskedArray,
        i3: np.ma.MaskedArray,
    ) -> np.ndarray:
        """Assemble a false-colour RGB image from VIIRS I1, I2, and I3 bands (not a true colour).

        Each band is independently contrast-stretched and gamma-corrected
        before being stacked into the RGB array.  The channel assignment
        follows the VIIRS I1/I2/I3 false-colour convention:

        * **Red**   → I1 (0.64 µm, visible red)
        * **Green** → I2 (0.86 µm, near-infrared, substituted for green)
        * **Blue**  → I3 (1.61 µm, shortwave infrared, substituted for blue)

        Parameters
        ----------
        i1:
            Calibrated reflectance for band I1 (red channel), shape ``(H, W)``.
        i2:
            Calibrated reflectance for band I2 (green channel), shape ``(H, W)``.
        i3:
            Calibrated reflectance for band I3 (blue channel), shape ``(H, W)``.

        Returns
        -------
        np.ndarray
            Float32 RGB array of shape ``(H, W, 3)`` with values in ``[0, 1]``.
        """
        # A pixel is usable only if R, G and B are ALL valid. Per-band masks
        # differ (contact #10: any-band-masked 32.9 % vs all-bands-masked
        # 30.0 % of granule 0), and zero-filling each band on its own turned
        # the pixels valid in only one or two bands into saturated single-
        # colour pixels (colour seams). Apply the union mask to every band
        # BEFORE the stretch so the percentiles use the same pixels too, and
        # mark unusable pixels NaN so the renderer draws them transparent.
        combined = (
            np.ma.getmaskarray(i1) | np.ma.getmaskarray(i2) | np.ma.getmaskarray(i3)
        )
        bands = [
            np.ma.masked_array(np.ma.getdata(b), mask=combined) for b in (i1, i2, i3)
        ]
        red, green, blue = (
            self.gamma_correct(self.contrast_stretch(b)) for b in bands
        )

        # Stack along the last axis to form (H, W, 3).
        rgb = np.stack([red, green, blue], axis=-1).astype(np.float32)
        rgb[combined] = np.nan
        return rgb

    def assemble_true_color(
        self,
        m5: np.ma.MaskedArray,
        m4: np.ma.MaskedArray,
        m3: np.ma.MaskedArray,
        sza_deg: np.ndarray,
    ) -> np.ndarray:
        """Assemble a true-colour RGB from the VIIRS M-bands (750 m).

        * **Red**   -> M5 (0.672 um)
        * **Green** -> M4 (0.555 um)
        * **Blue**  -> M3 (0.488 um)

        Per pixel: reflectance / cos(sza) (see ``TRUE_COLOR_SZA_*``), then the
        FIXED stretch ``TRUE_COLOR_REFL_*`` + gamma, so two granules (or two
        passes) with the same reflectance get the same colour. No Rayleigh
        correction (documented in .agents/tasks/viirs-true-colour/decisions.md).

        A pixel is usable only if M5, M4, M3 AND the solar zenith angle are all
        valid and sza <= ``TRUE_COLOR_SZA_MAX_DEG``; unusable pixels are NaN in
        all three channels (the renderer draws them transparent).

        Returns
        -------
        np.ndarray
            Float32 ``(H, W, 3)`` in ``[0, 1]``, NaN where unusable.
        """
        sza = np.ma.asarray(sza_deg)
        if sza.shape != np.ma.shape(m5) or not (
            np.ma.shape(m5) == np.ma.shape(m4) == np.ma.shape(m3)
        ):
            raise ValueError(
                f"true colour: M5/M4/M3/SZA shapes differ: "
                f"{np.ma.shape(m5)} {np.ma.shape(m4)} {np.ma.shape(m3)} {sza.shape}"
            )
        sza_vals = np.ma.getdata(sza).astype(np.float32)
        bands = [np.ma.getdata(b).astype(np.float32) for b in (m5, m4, m3)]
        unusable = (
            np.ma.getmaskarray(m5) | np.ma.getmaskarray(m4) | np.ma.getmaskarray(m3)
            | np.ma.getmaskarray(sza)
            | ~np.isfinite(sza_vals)
            | (sza_vals > self.TRUE_COLOR_SZA_MAX_DEG)
        )
        for b in bands:
            unusable |= ~np.isfinite(b)

        cos_sza = np.cos(
            np.deg2rad(np.minimum(sza_vals, self.TRUE_COLOR_SZA_CLAMP_DEG))
        ).astype(np.float32)
        span = self.TRUE_COLOR_REFL_HIGH - self.TRUE_COLOR_REFL_LOW
        channels = []
        for b in bands:
            lin = (b / cos_sza - self.TRUE_COLOR_REFL_LOW) / span
            lin = np.clip(lin, 0.0, 1.0)
            channels.append(np.power(lin, self.TRUE_COLOR_GAMMA, dtype=np.float32))

        rgb = np.stack(channels, axis=-1).astype(np.float32)
        rgb[unusable] = np.nan
        return rgb
