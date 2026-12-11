"""
pytest guard: Terraform argument values must be ASCII-only.

Validates that all `description`, `name`, and tag VALUE strings in *.tf files
contain only ASCII characters (ord < 128). Non-ASCII characters (em-dash, en-dash,
smart quotes, etc.) cause terraform apply to fail even though validate passes.

Pattern: collect non-ASCII chars with line:column and character names for actionable
error messages.

Non-ASCII characters inside line comments (# or //) and /* */ block comments are
allowed and not flagged as violations.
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


def test_terraform_ascii_all_infra_files():
    """
    Strict guard: ALL infra/**/*.tf files (excluding .terraform/) must have
    ASCII-only argument values.
    """
    all_violations = {}

    # Check infra/**/*.tf recursively
    infra_dir = Path("infra")
    if infra_dir.exists():
        for tf_file in infra_dir.glob("**/*.tf"):
            # Skip .terraform directories
            if ".terraform" in str(tf_file):
                continue
            violations = _find_non_ascii_violations(tf_file)
            if violations:
                all_violations[str(tf_file)] = violations

    # Report
    if all_violations:
        msg_lines = ["ASCII-only violations in infra/ Terraform files:"]
        for file_path, violations in sorted(all_violations.items()):
            msg_lines.append(f"\n{file_path}:")
            for line_no, col, char_name in violations:
                msg_lines.append(f"  line {line_no}, column {col}: {char_name}")
        pytest.fail("\n".join(msg_lines))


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
