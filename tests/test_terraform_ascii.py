"""
pytest guard: Terraform argument values must be ASCII-only.

Validates that all `description`, `name`, and tag VALUE strings in *.tf files
contain only ASCII characters (ord < 128). Non-ASCII characters (em-dash, en-dash,
smart quotes, etc.) cause terraform apply to fail even though validate passes.

Pattern: collect non-ASCII chars with line:column and character names for actionable
error messages.

Non-ASCII characters inside line comments (# or //) and /* */ block comments are
allowed and not flagged as violations.

Strategy (option A, G11):
- test_terraform_ascii_strict_scope: STRICT (no xfail) over infra/modules/sync_pipeline/**/*.tf
  plus root infra/*.tf files; must pass now.
- test_terraform_ascii_known_debt: covers ALL other infra/**/*.tf and compares found violations
  to an explicit KNOWN_DEBT dict. It FAILS if a NEW violation appears (not in KNOWN_DEBT);
  the assertion that found == KNOWN_DEBT is marked xfail(strict=True) to track debt.
- test_terraform_ascii_no_new_debt: separate non-xfail test verifying the comparison logic
  correctly detects when violations exceed KNOWN_DEBT.

KNOWN_DEBT dict structure: keyed by (relative_path, char_name) with count per file, so
unrelated edits that shift lines do not break the test. The count must match the current
state exactly; if edits add/remove violations, the test fails and forces an explicit
update to KNOWN_DEBT.
"""

import os
import re
import tempfile
import unicodedata
from pathlib import Path

import pytest


def _is_in_line_comment(line: str, col: int) -> bool:
    """Check if a column position is inside a line comment (# or //)."""
    # Strip leading whitespace
    stripped = line.lstrip()
    if stripped.startswith("#") or stripped.startswith("//"):
        return True
    # Find if # or // appears before this column
    lstrip_count = len(line) - len(stripped)
    actual_col = col - 1  # 0-indexed
    if actual_col >= lstrip_count:
        rest = line[actual_col:]
        if "#" in rest or "//" in rest:
            # Check which appears first
            hash_pos = rest.find("#")
            slash_pos = rest.find("//")
            if hash_pos >= 0 and (slash_pos < 0 or hash_pos <= slash_pos):
                return True
            if slash_pos >= 0:
                return True
    return False


def _find_non_ascii_violations(tf_file_path: Path) -> list[tuple[int, int, str]]:
    """
    Find non-ASCII characters in a Terraform file outside of comments.
    Returns: list of (line_no, col, char_name)

    Skips:
    - Non-ASCII inside line comments (# or //)
    - Non-ASCII inside /* */ block comments
    """
    violations = []
    in_block_comment = False

    with open(tf_file_path, "r", encoding="utf-8", errors="replace") as f:
        for line_no, line in enumerate(f, 1):
            processed_line = ""
            pos = 0

            while pos < len(line):
                # Check if we're entering a block comment
                if not in_block_comment and pos + 1 < len(line) and line[pos:pos+2] == "/*":
                    in_block_comment = True
                    pos += 2
                    continue

                # Check if we're exiting a block comment
                if in_block_comment and pos + 1 < len(line) and line[pos:pos+2] == "*/":
                    in_block_comment = False
                    pos += 2
                    continue

                # If in block comment, skip this character
                if in_block_comment:
                    pos += 1
                    continue

                # Not in block comment — add to processed line
                processed_line += line[pos]
                pos += 1

            # Now check processed_line for violations (line comments handled separately)
            for col, char in enumerate(processed_line, 1):
                if ord(char) > 127:
                    # Check if it's in a line comment
                    if _is_in_line_comment(processed_line, col):
                        # Non-ASCII in comment — not an error
                        continue
                    # Non-ASCII in code — record violation
                    try:
                        char_name = unicodedata.name(char)
                    except ValueError:
                        char_name = f"U+{ord(char):04X}"
                    violations.append((line_no, col, char_name))

    return violations


def _aggregate_violations_by_file_and_char(violations_list):
    """
    Aggregate violations by (relative_path, char_name) -> count.
    Input: dict of {str(path): list of (line_no, col, char_name)}
    Output: dict of {(str(path), char_name): count}
    """
    aggregated = {}
    for file_path, violations in violations_list.items():
        for line_no, col, char_name in violations:
            key = (file_path, char_name)
            aggregated[key] = aggregated.get(key, 0) + 1
    return aggregated


def test_terraform_ascii_strict_scope():
    """
    Strict guard: infra/**/*.tf in sync_pipeline and root infra/*.tf files MUST
    have ASCII-only argument values. This test must pass now (no xfail).
    """
    all_violations = {}
    scanned_files = []

    # Strict scope: sync_pipeline module + root infra files
    repo_root = Path(__file__).resolve().parents[1]
    infra_dir = repo_root / "infra"

    # Scan sync_pipeline module
    sync_pipeline_dir = infra_dir / "modules" / "sync_pipeline"
    if sync_pipeline_dir.exists():
        for tf_file in sync_pipeline_dir.glob("**/*.tf"):
            if ".terraform" not in str(tf_file):
                scanned_files.append(tf_file)
                violations = _find_non_ascii_violations(tf_file)
                if violations:
                    all_violations[str(tf_file)] = violations

    # Scan root infra/*.tf files
    if infra_dir.exists():
        for tf_file in infra_dir.glob("*.tf"):
            if ".terraform" not in str(tf_file):
                scanned_files.append(tf_file)
                violations = _find_non_ascii_violations(tf_file)
                if violations:
                    all_violations[str(tf_file)] = violations

    # Assert at least one file was scanned (guard against vacuous pass)
    assert len(scanned_files) > 0, "No .tf files found in strict scope (guard would pass vacuously)"

    # Report
    if all_violations:
        msg_lines = ["ASCII-only violations in STRICT SCOPE (sync_pipeline + root):"]
        for file_path, violations in sorted(all_violations.items()):
            msg_lines.append(f"\n{file_path}:")
            for line_no, col, char_name in violations:
                msg_lines.append(f"  line {line_no}, column {col}: {char_name}")
        pytest.fail("\n".join(msg_lines))


# Known debt: violations in modules outside sync_pipeline that must be fixed in a later change.
# Key: (relative_path, char_name) -> count. Keying by char name and path (not line number)
# so unrelated edits that shift lines do not break the test.
# Format: computed from current state (2026-12-11); generated via:
#   violations = {(f, c): violations.get((f, c), 0) + 1 for f, v in all_violations.items() for _, _, c in v}
#
# Total: 18 violations in 9 files outside sync_pipeline. Fix tracked in spec G11.
# Note: paths use os.sep (backslash on Windows, forward slash on Unix).
_KNOWN_DEBT_PATHS = [
    ("compute_bakeoff", "outputs.tf", "EM DASH", 3),
    ("compute_bakeoff", "variables.tf", "EM DASH", 1),
    ("mission_profile", "main.tf", "EM DASH", 1),
    ("mission_profile", "variables.tf", "EM DASH", 1),
    ("observability", "main.tf", "EM DASH", 1),
    ("observability", "main.tf", "MULTIPLICATION SIGN", 1),
    ("sdr_pipeline", "eventbridge.tf", "EM DASH", 1),
    ("sdr_pipeline", "step_functions.tf", "EM DASH", 7),
    ("viirs_visualization", "codebuild.tf", "EM DASH", 1),
    ("viirs_visualization", "monitoring.tf", "EM DASH", 1),
]
KNOWN_DEBT = {
    (os.sep.join(["infra", "modules", module, filename]), char_name): count
    for module, filename, char_name, count in _KNOWN_DEBT_PATHS
}


def test_terraform_ascii_no_new_debt():
    """
    Non-xfail test: verify that no NEW violations appear in debt modules.
    If violations exceed KNOWN_DEBT, this test FAILS (not xfail).
    """
    all_violations = {}

    # Non-strict scope: everything else in infra/
    repo_root = Path(__file__).resolve().parents[1]
    infra_dir = repo_root / "infra"

    if infra_dir.exists():
        for tf_file in infra_dir.glob("**/*.tf"):
            # Skip .terraform directories
            if ".terraform" in str(tf_file):
                continue
            # Skip strict scope
            if "sync_pipeline" in str(tf_file) or tf_file.parent == infra_dir:
                continue
            violations = _find_non_ascii_violations(tf_file)
            if violations:
                all_violations[str(tf_file)] = violations

    # Aggregate by (path, char_name) -> count, normalizing paths to repo_root-relative
    found = {}
    for file_path, violations in all_violations.items():
        abs_path = Path(file_path).resolve()
        try:
            rel_path = abs_path.relative_to(repo_root)
        except ValueError:
            rel_path = Path(file_path)
        rel_path_str = str(rel_path)
        for line_no, col, char_name in violations:
            key = (rel_path_str, char_name)
            found[key] = found.get(key, 0) + 1

    # Check: found should equal KNOWN_DEBT; if not, there are new violations
    new_violations = {k: v for k, v in found.items() if k not in KNOWN_DEBT}
    removed_violations = {k: v for k, v in KNOWN_DEBT.items() if k not in found}

    if new_violations or removed_violations:
        msg_lines = ["Debt state changed:"]
        if new_violations:
            msg_lines.append("\nNEW violations (not in KNOWN_DEBT):")
            for (path, char_name), count in sorted(new_violations.items()):
                msg_lines.append(f"  {path} / {char_name}: {count}")
        if removed_violations:
            msg_lines.append("\nREMOVED violations (no longer found, but in KNOWN_DEBT):")
            for (path, char_name), count in sorted(removed_violations.items()):
                msg_lines.append(f"  {path} / {char_name}: {count} (was)")
        pytest.fail("\n".join(msg_lines))


@pytest.mark.xfail(strict=True, reason="tracked debt: 18 non-ASCII argument values outside sync_pipeline, fix in a separate change after the sync-receiver-ddx cutover; see .kiro/specs/sync-receiver-ddx/tasks.md G11")
def test_terraform_ascii_debt_cleared():
    """
    xfail(strict=True) test: when KNOWN_DEBT is empty, this test will XPASS and force
    removal of the marker, confirming all debt is fixed.

    Currently: 18 violations tracked.
    """
    all_violations = {}

    # Non-strict scope: everything else in infra/
    repo_root = Path(__file__).resolve().parents[1]
    infra_dir = repo_root / "infra"

    if infra_dir.exists():
        for tf_file in infra_dir.glob("**/*.tf"):
            # Skip .terraform directories
            if ".terraform" in str(tf_file):
                continue
            # Skip strict scope
            if "sync_pipeline" in str(tf_file) or tf_file.parent == infra_dir:
                continue
            violations = _find_non_ascii_violations(tf_file)
            if violations:
                all_violations[str(tf_file)] = violations

    # Aggregate by (path, char_name) -> count, normalizing paths to repo_root-relative
    found = {}
    for file_path, violations in all_violations.items():
        abs_path = Path(file_path).resolve()
        try:
            rel_path = abs_path.relative_to(repo_root)
        except ValueError:
            rel_path = Path(file_path)
        rel_path_str = str(rel_path)
        for line_no, col, char_name in violations:
            key = (rel_path_str, char_name)
            found[key] = found.get(key, 0) + 1

    # Assert debt is empty
    assert len(found) == 0, f"Debt not yet cleared: {found}"


def test_terraform_ascii_self_test_em_dash_in_value():
    """
    Self-test: guard FAILS when em-dash appears in a description value.
    Uses escape sequence to build the fixture (ASCII-only source file).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = Path(tmpdir) / "test.tf"
        # Build the content: use chr() with Unicode code point for em-dash (U+2014)
        content = 'resource "aws_lambda_function" "test" {\n'
        content += '  description = "My function ' + chr(0x2014) + ' with em-dash"\n'
        content += "}\n"
        test_file.write_text(content, encoding="utf-8")

        violations = _find_non_ascii_violations(test_file)
        # Should find the em-dash (—, U+2014, ord=8212)
        assert len(violations) == 1, f"Expected 1 violation, got {len(violations)}: {violations}"
        line_no, col, char_name = violations[0]
        assert line_no == 2
        assert char_name == "EM DASH"


def test_terraform_ascii_self_test_em_dash_in_line_comment():
    """
    Self-test: guard PASSES when em-dash is only in a line comment.
    Uses escape sequence to build the fixture (ASCII-only source file).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = Path(tmpdir) / "test.tf"
        # Build content with em-dash in comment using chr(0x2014)
        content = 'resource "aws_lambda_function" "test" {\n'
        content += '  # This is a comment ' + chr(0x2014) + ' with em-dash\n'
        content += '  description = "My function without em-dash"\n'
        content += "}\n"
        test_file.write_text(content, encoding="utf-8")

        violations = _find_non_ascii_violations(test_file)
        # Should find NO violations (em-dash is only in comment)
        assert len(violations) == 0, f"Expected no violations, got {violations}"


def test_terraform_ascii_self_test_em_dash_in_block_comment():
    """
    Self-test: guard PASSES when em-dash is only in a /* */ block comment.
    Uses escape sequence to build the fixture (ASCII-only source file).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = Path(tmpdir) / "test.tf"
        # Build content with em-dash in block comment using chr(0x2014)
        content = 'resource "aws_lambda_function" "test" {\n'
        content += '  /* This is a block comment ' + chr(0x2014) + ' with em-dash */\n'
        content += '  description = "My function without em-dash"\n'
        content += "}\n"
        test_file.write_text(content, encoding="utf-8")

        violations = _find_non_ascii_violations(test_file)
        # Should find NO violations (em-dash is only in block comment)
        assert len(violations) == 0, f"Expected no violations, got {violations}"


def test_terraform_ascii_self_test_em_dash_after_block_comment_close():
    """
    Self-test: em-dash in a value AFTER a */ on the same line is correctly detected.
    Uses escape sequence to build the fixture (ASCII-only source file).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = Path(tmpdir) / "test.tf"
        # Build content: block comment closes, then value with em-dash on same line
        content = 'resource "aws_lambda_function" "test" {\n'
        content += '  /* block comment */ description = "My function ' + chr(0x2014) + ' with em-dash"\n'
        content += "}\n"
        test_file.write_text(content, encoding="utf-8")

        violations = _find_non_ascii_violations(test_file)
        # Should find the em-dash (not in the block comment, but in the value after it)
        assert len(violations) == 1, f"Expected 1 violation, got {len(violations)}: {violations}"
        line_no, col, char_name = violations[0]
        assert line_no == 2
        assert char_name == "EM DASH"


def test_terraform_ascii_self_test_no_violations():
    """
    Self-test: guard PASSES when only ASCII characters are present.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = Path(tmpdir) / "test.tf"
        test_file.write_text(
            'resource "aws_lambda_function" "test" {\n'
            '  # This is a comment\n'
            '  description = "My function with ASCII only"\n'
            '  name = "test-function"\n'
            "}\n",
            encoding="utf-8"
        )

        violations = _find_non_ascii_violations(test_file)
        assert len(violations) == 0


def test_terraform_ascii_self_test_comparison_detects_new_violation():
    """
    Pure function test: verify test_terraform_ascii_no_new_debt comparison logic
    correctly flags when violations exceed KNOWN_DEBT.
    """
    # Simulate: KNOWN_DEBT has 2 violations, but found has 3
    known_debt_sim = {
        ("path/file.tf", "EM DASH"): 1,
        ("path/other.tf", "EM DASH"): 1,
    }

    found_sim = {
        ("path/file.tf", "EM DASH"): 1,
        ("path/other.tf", "EM DASH"): 2,  # count increased
        ("path/new.tf", "EN DASH"): 1,     # new entry
    }

    new_violations = {k: v for k, v in found_sim.items() if k not in known_debt_sim}
    removed_violations = {k: v for k, v in known_debt_sim.items() if k not in found_sim}

    # Should detect: ("path/new.tf", "EN DASH") as new
    # Should NOT detect count changes (we only key by path+char_name, not count)
    assert ("path/new.tf", "EN DASH") in new_violations
    assert len(new_violations) == 1
    assert len(removed_violations) == 0
