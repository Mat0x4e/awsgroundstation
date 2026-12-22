"""Repo-wide guard: `aws cloudwatch put-metric-data --dimensions` must use `Key=Value`.

The CLI shorthand for put-metric-data is `ContactId=<id>`. The form
`Name=ContactId,Value=<id>` belongs to get-metric-statistics (a Dimensions
structure); with put-metric-data it silently stores two dimensions literally
named `Name` and `Value`, so alarms and dashboards keyed on ContactId never see
the data.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SKIP_DIRS = {".git", ".worktrees", ".terraform", "node_modules", "test_env", "__pycache__",
              ".venv", "venv", "tests"}
_CODE_EXT = {".sh", ".tf", ".tftpl", ".py"}
_DOC_ROOTS = (_ROOT / ".kiro" / "steering", _ROOT / ".kiro" / "skills")

_BAD = re.compile(r"Name=[^,\s\"']+,\s*Value=")
_WINDOW = 500  # chars after "put-metric-data" that belong to the same command


def _files():
    for dirpath, dirnames, filenames in os.walk(_ROOT):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix in _CODE_EXT:
                yield p
            elif p.suffix == ".md" and any(d in p.parents for d in _DOC_ROOTS):
                yield p


def _commands(text: str):
    """Yield (line_no, command_text) for each put-metric-data occurrence."""
    starts = [m.start() for m in re.finditer(r"put-metric-data", text)]
    for i, s in enumerate(starts):
        end = min(s + _WINDOW, starts[i + 1] if i + 1 < len(starts) else len(text))
        yield text.count("\n", 0, s) + 1, text[s:end]


def _scan():
    found, bad = 0, []
    for p in _files():
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line, cmd in _commands(text):
            found += 1
            if _BAD.search(cmd):
                bad.append(f"{p.relative_to(_ROOT).as_posix()}:{line}")
    return found, bad


def test_scan_actually_finds_put_metric_data_calls():
    found, _ = _scan()
    assert found >= 6, f"scan looks broken: only {found} put-metric-data occurrences"


def test_no_put_metric_data_uses_name_value_dimension_form():
    _, bad = _scan()
    assert not bad, (
        "put-metric-data with Name=...,Value=... stores dimensions named Name/Value; "
        "use ContactId=<id>. Offenders: " + ", ".join(bad)
    )


def test_bad_pattern_matches_old_form_and_not_fixed_form():
    assert _BAD.search('put-metric-data --dimensions "Name=ContactId,Value=${CONTACT_ID}"')
    assert not _BAD.search('put-metric-data --dimensions "ContactId=${CONTACT_ID}"')
