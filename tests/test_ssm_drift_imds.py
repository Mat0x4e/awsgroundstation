"""IMDSv2 token + empty-value guard in the drift SSM documents (both pipelines)."""
from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_FILES = [
    _ROOT / "infra" / "modules" / "sdr_pipeline" / "ssm_drift_check.tf",
    _ROOT / "infra" / "modules" / "sync_pipeline" / "ssm_drift_check.tf",
]


def _body(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index('resource "aws_ssm_document"')
    end = text.index('resource "aws_ssm_association"')
    # HCL source escapes quotes as \" inside the JSON strings; normalise.
    return text[start:end].replace('\\"', '"')


def _bodies():
    assert _FILES and all(p.exists() for p in _FILES)
    for p in _FILES:
        body = _body(p)
        assert body.strip(), p
        yield p, body


def test_scan_is_non_empty():
    assert len(list(_bodies())) == 2


def test_requests_imdsv2_token():
    for p, b in _bodies():
        assert re.search(
            r"curl[^\n]*-X PUT[^\n]*http://169\.254\.169\.254/latest/api/token"
            r"[^\n]*X-aws-ec2-metadata-token-ttl-seconds", b), p


def test_lookups_pass_token_header():
    for p, b in _bodies():
        for key in ("INSTANCE_ID=", "REGION="):
            line = next((l for l in b.splitlines() if key in l and "curl" in l), None)
            assert line, (p, key)
            assert "X-aws-ec2-metadata-token: $TOKEN" in line, (p, line)


def test_empty_value_guard_before_put_metric_data():
    for p, b in _bodies():
        guard = re.search(r'-z "\$INSTANCE_ID"[^\n]*-z "\$REGION"', b)
        assert guard, p
        tail = b[guard.end():]
        exit_m = re.search(r"exit [1-9]", tail)
        assert exit_m, p
        first_put = b.index("put-metric-data")
        assert guard.start() < first_put and guard.end() + exit_m.start() < first_put, p
        assert "ERROR" in tail[:exit_m.start()], p


def test_dimension_form_is_key_value():
    for p, b in _bodies():
        assert "put-metric-data" in b
        assert "InstanceId=$INSTANCE_ID" in b, p
        assert not re.search(r"Name=[^,\s]+,\s*Value=", b), p
