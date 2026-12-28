"""Guard test: the opt-drift / VIIRS alarms must notify on recovery (ok_actions).
Reads the Terraform sources (no AWS call, no terraform binary). Without an
ok_actions entry a cleared alarm stays silent and operators never learn it recovered.
"""
import re
from pathlib import Path

import pytest

MODULES = Path(__file__).resolve().parents[1] / "infra" / "modules"

# (module, resource name, alarm_name suffix after var.project_name)
ALARMS = [
    ("viirs_visualization", "products_written_zero", "-viirs-products-written-zero"),
    ("viirs_visualization", "render_failed", "-viirs-render-failed"),
    ("sdr_pipeline", "opt_drift", "-aggregation-opt-drift"),
    ("sync_pipeline", "opt_drift", "-sync-receiver-opt-drift"),
]


def _read(module: str) -> str:
    text = (MODULES / module / "monitoring.tf").read_text(encoding="utf-8")
    return "\n".join(ln for ln in text.splitlines() if not re.match(r"\s*(#|//)", ln))


def _match_braces(text: str, open_idx: int) -> str:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i]
    raise AssertionError("unbalanced braces")


def _alarm(module: str, rname: str) -> str:
    text = _read(module)
    m = re.search(rf'resource\s+"aws_cloudwatch_metric_alarm"\s+"{rname}"\s*\{{', text)
    assert m, f"alarm {rname} not found in {module}/monitoring.tf"
    body = _match_braces(text, m.end() - 1)
    assert body.strip(), f"empty body for {module}.{rname}"
    return body


def _list_attr(body: str, attr: str) -> list[str]:
    m = re.search(rf"^\s*{attr}\s*=\s*\[([^\]]*)\]", body, re.M)
    assert m, f"{attr} missing"
    return [x.strip() for x in m.group(1).split(",") if x.strip()]


def test_scan_finds_all_four_alarms():
    bodies = [_alarm(m, r) for m, r, _ in ALARMS]
    assert len(bodies) == 4 and all(bodies)


@pytest.mark.parametrize("module,rname,suffix", ALARMS)
def test_alarm_has_ok_actions_same_topic_as_alarm_actions(module, rname, suffix):
    body = _alarm(module, rname)
    assert suffix in body, f"{rname}: alarm_name does not end with {suffix}"
    alarm_actions = _list_attr(body, "alarm_actions")
    ok_actions = _list_attr(body, "ok_actions")
    assert alarm_actions, f"{rname}: alarm_actions empty"
    assert ok_actions, f"{rname}: ok_actions empty"
    topic = alarm_actions[0]
    assert "sns_topic_arn" in topic
    assert topic in ok_actions, f"{rname}: ok_actions {ok_actions} lacks {topic}"
