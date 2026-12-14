"""MetadataGenerator.extract_nasa_metadata reads CSPP's real attribute location.

Contact #10: the title read 'unknown - Orbit 0 - unknown' because the reader
looked at the HDF5 root, while CSPP writes N_Granule_ID, N_Beginning_Orbit_Number
and N_Beginning_Time_IET on /Data_Products/<product>/<product>_Gran_0 (as
(1, 1) arrays).
"""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import h5py
import numpy as np
import pytest

_VIIRS_DIR = Path(__file__).resolve().parent.parent / "scripts" / "viirs"

# 2026-12-13T11:16:47.661126Z expressed as IET microseconds since 1958-01-01.
IET = 2175851807661126
GRANULE = b"J01004778325724"


@pytest.fixture(scope="module")
def mg():
    pkg = types.ModuleType("_mgpkg")
    pkg.__path__ = [str(_VIIRS_DIR)]
    sys.modules["_mgpkg"] = pkg
    mod = importlib.import_module("_mgpkg.metadata_generator")
    yield mod
    for name in [n for n in sys.modules if n.startswith("_mgpkg")]:
        del sys.modules[name]


def _write_cspp_file(path: Path) -> Path:
    """Root carries none of the granule attributes, as in real CSPP output."""
    with h5py.File(path, "w") as h5:
        h5.attrs["Mission_Name"] = "NPP"
        gran = h5.create_group("Data_Products/VIIRS-I1-SDR/VIIRS-I1-SDR_Gran_0")
        gran.attrs["N_Granule_ID"] = np.array([[GRANULE]], dtype="S15")
        gran.attrs["N_Beginning_Orbit_Number"] = np.array([[46991]], dtype=np.uint64)
        gran.attrs["N_Beginning_Time_IET"] = np.array([[IET]], dtype=np.uint64)
    return path


def test_reads_granule_attrs_from_data_products_gran_0(mg, tmp_path):
    meta = mg.MetadataGenerator().extract_nasa_metadata(
        _write_cspp_file(tmp_path / "SVI01.h5")
    )
    assert meta.granule_id == "J01004778325724"
    assert meta.orbit_number == 46991
    assert meta.datetime_utc.startswith("2026-12-13T")
    assert meta.datetime_utc != "unknown"


def test_falls_back_to_root_attrs_for_older_files(mg, tmp_path):
    path = tmp_path / "old.h5"
    with h5py.File(path, "w") as h5:
        h5.attrs["N_Granule_ID"] = "NPP000000001"
        h5.attrs["N_Beginning_Orbit_Number"] = 1234
        h5.attrs["N_Beginning_Time_IET"] = IET
    meta = mg.MetadataGenerator().extract_nasa_metadata(path)
    assert meta.granule_id == "NPP000000001"
    assert meta.orbit_number == 1234
    assert meta.datetime_utc.startswith("2026-12-13T")


def test_defaults_when_attrs_nowhere(mg, tmp_path):
    path = tmp_path / "bare.h5"
    with h5py.File(path, "w") as h5:
        h5.attrs["Mission_Name"] = "NPP"
    meta = mg.MetadataGenerator().extract_nasa_metadata(path)
    assert (meta.granule_id, meta.orbit_number, meta.datetime_utc) == (
        "unknown", 0, "unknown",
    )
