"""The I1/I2/I3 composite is false colour; no CLI may stamp it as true colour."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERN = re.compile(r"True Colou?r\s*\(I1")


def test_no_true_color_label_on_i1_i2_i3_composite():
    offenders = []
    for sub in ("postprocessing", "scripts", "lambdas"):
        for path in (ROOT / sub).rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            for n, line in enumerate(text.splitlines(), 1):
                if PATTERN.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{n}")
    assert not offenders, offenders
