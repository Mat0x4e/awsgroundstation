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

    destripe()   # per-detector histogram matching (destripe_additive = old)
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
    # The SDR "Reflectance" of the M-bands is ALREADY the sun-normalised reflectance
    # factor: measured on contact #10 (decisions.md section 3), thick cold cloud
    # (M15 BT < 235 K) keeps a median M5 of 0.59-0.76 from SZA 60 to 90 deg, where a
    # rho*cos(sza) quantity would fall by x5. Dividing by cos(sza) double-corrects
    # and saturated 76 % of the pixels. No solar-zenith gain is applied. Pixels
    # past TRUE_COLOR_SZA_MAX_DEG (terminator: signal below the noise) are dropped.
    TRUE_COLOR_SZA_MAX_DEG: float = 85.0
    # FIXED stretch (identical for every granule and pass, never a percentile): the
    # piecewise-linear "crefl_scaling" true-colour enhancement of satpy / Polar2Grid
    # (satpy etc/enhancements/generic.yaml), knots in 8-bit units
    # 0, 25, 55, 100, 255 -> 0, 90, 140, 175, 255. Steep for dark ocean/land, soft
    # knee above rho ~0.39 so cloud and snow stay bright but keep texture.
    TRUE_COLOR_STRETCH_IN: tuple = (0.0, 25 / 255, 55 / 255, 100 / 255, 1.0)
    TRUE_COLOR_STRETCH_OUT: tuple = (0.0, 90 / 255, 140 / 255, 175 / 255, 1.0)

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

    def destripe_additive(
        self, band: np.ma.MaskedArray, n_detectors: int | None = None
    ) -> np.ma.MaskedArray:
        """OLD method (kept as the measurement baseline): additive per-detector bias.

        Subtracts one scalar per detector (median of the detector-minus-all
        column-median difference). It is level-blind: on dark sea the stripe is
        multiplicative / level dependent, so a single additive bias estimated
        mostly on land and cloud does not remove it (see
        .agents/tasks/viirs-true-colour/destripe-numbers.md).
        Original description follows.

        Correct inter-detector striping by subtracting column-wise medians.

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
        n_det = n_detectors or self.VIIRS_DETECTORS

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

    # Quantile grid for the per-detector histogram match, and the minimum
    # number of valid pixels a detector needs for its own correction.
    DESTRIPE_QUANTILES: np.ndarray = np.linspace(0.0, 100.0, 201)
    DESTRIPE_MIN_PIXELS: int = 1000
    DESTRIPE_COLUMN_BLOCKS: int = 16

    def destripe(
        self, band: np.ma.MaskedArray, n_detectors: int | None = None
    ) -> np.ma.MaskedArray:
        """Remove inter-detector striping by per-detector histogram matching.

        Lines are assigned to detectors cyclically (32 for I-bands, 16 for
        M-bands: pass ``n_detectors``). Every detector sees statistically the
        same scene (its rows are interleaved with all the others over the whole
        image), so the distribution of reflectances seen by one detector must
        equal the distribution over all rows. Each detector's quantile function
        is mapped onto the all-rows quantile function with a piecewise-linear
        transfer curve (outside the sampled range the end offset is kept). That
        corrects offset AND gain AND any level dependent response, in
        particular on dark sea where an additive bias (``destripe_additive``)
        leaves the stripe in place.

        Masked pixels are ignored when estimating the curves and keep their
        mask. A detector with fewer than ``DESTRIPE_MIN_PIXELS`` valid pixels is
        left unchanged. Result clipped to ``[0, 1]``.
        """
        if isinstance(band, np.ma.MaskedArray):
            original_mask = np.ma.getmaskarray(band).copy()
            data = band.data.astype(np.float32).copy()
        else:
            original_mask = np.zeros(band.shape, dtype=bool)
            data = np.asarray(band, dtype=np.float32).copy()

        n_det = n_detectors or self.VIIRS_DETECTORS
        # Exact zeros are "no signal" (raw count 0), not dark sea: on contact
        # #10 I1 the share of valid zeros ranges 0.5 % - 15 % per detector
        # (the same pixels are masked on some detectors and 0 on others), so
        # they must neither drive the transfer curves nor be remapped.
        valid = ~original_mask & np.isfinite(data) & (data > 0.0)
        if not valid.any():
            return np.ma.masked_array(np.clip(data, 0.0, 1.0), mask=original_mask)

        qs = self.DESTRIPE_QUANTILES
        out = data.copy()
        n_cols = data.shape[1]
        # Column blocks: detectors do NOT sample the same scan angles (the
        # bow-tie deletion masks far more edge pixels on the first/last lines
        # of a scan: contact #10 I1 valid pixels per detector range 0.57-1.7 M),
        # so each detector is only compared with the other detectors over the
        # SAME columns.
        n_blocks = max(1, min(self.DESTRIPE_COLUMN_BLOCKS, n_cols // 200))
        edges = np.linspace(0, n_cols, n_blocks + 1).astype(int)
        for c0, c1 in zip(edges[:-1], edges[1:]):
            if c1 <= c0:
                continue
            blk = data[:, c0:c1]
            blk_valid = valid[:, c0:c1]
            if not blk_valid.any():
                continue
            ref_q = np.percentile(blk[blk_valid], qs)
            for detector in range(n_det):
                rows = np.arange(detector, data.shape[0], n_det)
                if rows.size == 0:
                    continue
                sub = blk[rows, :]
                sub_valid = blk_valid[rows, :]
                if int(sub_valid.sum()) < self.DESTRIPE_MIN_PIXELS:
                    continue
                det_q = np.percentile(sub[sub_valid], qs)
                # np.interp needs strictly increasing x: collapse tied quantiles
                # (SDR reflectances are quantised) to their mean target value.
                xs, inv = np.unique(det_q, return_inverse=True)
                ys = np.bincount(inv, weights=ref_q) / np.bincount(inv)
                mapped = np.interp(sub, xs, ys)
                mapped = np.where(sub < xs[0], sub + (ys[0] - xs[0]), mapped)
                mapped = np.where(sub > xs[-1], sub + (ys[-1] - xs[-1]), mapped)
                mapped = np.where(sub_valid, mapped, sub)  # zeros/masked untouched
                out[rows, c0:c1] = mapped.astype(np.float32)
        clipped = np.clip(out, 0.0, 1.0).astype(np.float32)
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

        Per pixel: the SDR reflectance (already sun-normalised, no cos(sza)
        division) goes through the FIXED piecewise-linear stretch
        ``TRUE_COLOR_STRETCH_*``, so two granules (or two passes) with the same reflectance get the same colour. No Rayleigh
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

        channels = [
            np.interp(
                np.clip(b, 0.0, 1.0),
                self.TRUE_COLOR_STRETCH_IN,
                self.TRUE_COLOR_STRETCH_OUT,
            ).astype(np.float32)
            for b in bands
        ]

        rgb = np.stack(channels, axis=-1).astype(np.float32)
        rgb[unusable] = np.nan
        return rgb
