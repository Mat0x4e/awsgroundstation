"""Guard tests -- inline CodeBuild buildspecs must be valid YAML with string commands.

Background: CodeBuild build eab0f60b of groundstation-noaa20-p2g-docker-build failed with
YAML_FILE_ERROR "Expected Commands[0] to be of string type: found subkeys instead at line 5".
An unquoted inline command containing ": " was parsed by YAML as a mapping.  terraform
validate cannot see this, so every inline `buildspec = <<-EOT ... EOT` heredoc under
infra/modules is parsed here and every phases.*.commands entry must be a string.
"""
import pathlib
import re
import textwrap

import pytest
import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_MODULES = _REPO_ROOT / "infra" / "modules"

# `buildspec = <<-EOT` (or <<EOT) ... closing tag alone on a line.
_HEREDOC = re.compile(
    r"^[ \t]*buildspec[ \t]*=[ \t]*<<-?(?P<tag>\w+)[ \t]*\r?\n(?P<body>.*?)^[ \t]*(?P=tag)[ \t]*$",
    re.MULTILINE | re.DOTALL,
)


def _collect():
    found = []
    for tf in sorted(_MODULES.rglob("*.tf")):
        text = tf.read_text(encoding="utf-8")
        for i, m in enumerate(_HEREDOC.finditer(text)):
            body = textwrap.dedent(m.group("body"))
            # Terraform escapes: $${x} -> ${x}; ${var} interpolations are plain scalars here.
            body = body.replace("$${", "${")
            found.append((f"{tf.relative_to(_REPO_ROOT).as_posix()}#{i}", body))
    return found


_SPECS = _collect()


def test_scan_finds_polar2grid_buildspec():
    ids = [i for i, _ in _SPECS]
    assert _SPECS, "no inline buildspec heredoc found under infra/modules"
    assert any(i.startswith("infra/modules/polar2grid_trial/codebuild.tf") for i in ids), ids


@pytest.mark.parametrize("spec_id,body", _SPECS, ids=[i for i, _ in _SPECS])
def test_inline_buildspec_commands_are_strings(spec_id, body):
    doc = yaml.safe_load(body)
    assert isinstance(doc, dict), f"{spec_id}: buildspec is not a YAML mapping"
    phases = doc.get("phases")
    assert isinstance(phases, dict) and phases, f"{spec_id}: no phases"
    for phase, content in phases.items():
        for n, cmd in enumerate((content or {}).get("commands", [])):
            assert isinstance(cmd, str), (
                f"{spec_id}: phases.{phase}.commands[{n}] is {type(cmd).__name__}, "
                f"not str (unquoted ': ' in the command?): {cmd!r}"
            )
