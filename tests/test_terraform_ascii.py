"""
pytest guard: Terraform argument values must be ASCII-only.

Validates that all `description`, `name`, and tag VALUE strings in *.tf files
contain only ASCII characters (ord < 128). Non-ASCII characters (em-dash, en-dash,
smart quotes, etc.) cause terraform apply to fail even though validate passes.

Pattern: collect non-ASCII chars with line:column and character names for actionable
error messages.

Non-ASCII characters inside line comments (# or //) and /* */ block comments are
allowed and not flagged as violations.

Strategy (G11): one STRICT scan over every infra/**/*.tf (excluding .terraform and .build).
No known-debt allowance: any non-ASCII character in a value or heredoc fails the test.
"""

import re
import tempfile
import unicodedata
from pathlib import Path

import pytest


_HEREDOC_OPEN = re.compile(r"<<-?([A-Za-z_][A-Za-z0-9_]*)[ \t]*(?=\n)")


def _scan_text_for_non_ascii(text: str) -> list[tuple[int, int, str]]:
    """
    HCL-aware scan of `text`. Returns (line_no, col, char_name) for every non-ASCII
    character that is NOT inside a comment.

    State carried across lines:
    - quoted string "..." (backslash escapes; "${ ... }" / "%{ ... }" interpolations are
      code frames that may contain nested strings; "$${" / "%%{" are literal escapes)
    - heredoc (<<EOF / <<-EOF ... EOF): body is a VALUE, so non-ASCII there is a violation
    - line comments (# or //) outside strings: end the line's code
    - block comments (/* ... */) outside strings: may span lines or close mid-line
    """
    violations: list[tuple[int, int, str]] = []
    n = len(text)
    # Frame stack: ["code", brace_depth_or_None] or ["string"]
    stack: list[list] = [["code", None]]
    i = 0
    line = 1
    col = 1
    pending_heredoc = None

    def flag(ch: str, ln: int, cl: int) -> None:
        violations.append((ln, cl, unicodedata.name(ch, f"U+{ord(ch):04X}")))

    while i < n:
        ch = text[i]

        if ch == "\n":
            i += 1
            line += 1
            col = 1
            if stack[-1][0] == "string":
                stack.pop()  # quoted strings cannot span lines; recover
            if pending_heredoc is not None:
                ident = pending_heredoc
                pending_heredoc = None
                while i < n:
                    j = text.find("\n", i)
                    end = n if j < 0 else j
                    body = text[i:end]
                    if body.strip() == ident:
                        break
                    for k, c in enumerate(body, 1):
                        if ord(c) > 127:
                            flag(c, line, k)
                    i = n if j < 0 else j + 1
                    line += 1
            continue

        top = stack[-1]
        if top[0] == "string":
            if ch == "\\":
                if i + 1 < n and text[i + 1] != "\n":
                    nxt = text[i + 1]
                    if ord(nxt) > 127:
                        flag(nxt, line, col + 1)
                    i += 2
                    col += 2
                else:
                    i += 1
                    col += 1
            elif ch == '"':
                stack.pop()
                i += 1
                col += 1
            elif ch in "$%" and text[i + 1:i + 2] == ch and text[i + 2:i + 3] == "{":
                i += 2  # literal "$${" or "%%{"; the "{" is then plain string content
                col += 2
            elif ch in "$%" and text[i + 1:i + 2] == "{":
                stack.append(["code", 1])
                i += 2
                col += 2
            else:
                if ord(ch) > 127:
                    flag(ch, line, col)
                i += 1
                col += 1
            continue

        # code frame
        if text.startswith("/*", i):
            close = text.find("*/", i + 2)
            end = n if close < 0 else close + 2
            segment = text[i:end]
            nl = segment.count("\n")
            if nl:
                line += nl
                col = len(segment) - segment.rfind("\n")
            else:
                col += len(segment)
            i = end
        elif ch == "#" or text.startswith("//", i):
            j = text.find("\n", i)
            end = n if j < 0 else j
            col += end - i
            i = end
        elif ch == '"':
            stack.append(["string"])
            i += 1
            col += 1
        elif ch == "<" and text.startswith("<<", i):
            m = _HEREDOC_OPEN.match(text, i)
            if m:
                pending_heredoc = m.group(1)
                col += m.end() - i
                i = m.end()
            else:
                i += 1
                col += 1
        else:
            if top[1] is not None:
                if ch == "{":
                    top[1] += 1
                elif ch == "}":
                    top[1] -= 1
                    if top[1] == 0:
                        stack.pop()
            if ord(ch) > 127:
                flag(ch, line, col)
            i += 1
            col += 1

    return violations


def _find_non_ascii_violations(tf_file_path: Path) -> list[tuple[int, int, str]]:
    """
    Find non-ASCII characters in a Terraform file outside of comments.
    Returns: list of (line_no, col, char_name)

    Non-ASCII is allowed only inside line comments (# or //, outside strings) and
    /* */ block comments. In code, string values and heredoc bodies it is a violation.
    """
    text = Path(tf_file_path).read_text(encoding="utf-8", errors="replace")
    return _scan_text_for_non_ascii(text)


def test_terraform_ascii_strict_scope():
    """
    Strict guard: every infra/**/*.tf (excluding .terraform and .build) MUST have
    ASCII-only argument values. No known-debt allowance.
    """
    repo_root = Path(__file__).resolve().parents[1]
    infra_dir = repo_root / "infra"

    scanned_files = []
    all_violations = {}
    for tf_file in sorted(infra_dir.glob("**/*.tf")):
        rel_parts = tf_file.relative_to(infra_dir).parts
        if ".terraform" in rel_parts or ".build" in rel_parts:
            continue
        scanned_files.append(tf_file)
        violations = _find_non_ascii_violations(tf_file)
        if violations:
            all_violations[tf_file.relative_to(repo_root).as_posix()] = violations

    # Guard against a vacuous pass
    assert len(scanned_files) > 0, "No .tf files found under infra/ (guard would pass vacuously)"

    if all_violations:
        total = sum(len(v) for v in all_violations.values())
        msg_lines = [f"{total} non-ASCII violation(s) in infra/**/*.tf:"]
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


# ---------------------------------------------------------------------------
# Lexer self-tests (G11 follow-up): fixtures are built with chr() so this file
# stays ASCII-only. Each of these failed against the old '/*'-anywhere scanner.
# ---------------------------------------------------------------------------
_EM = chr(0x2014)


def _scan_fixture(content: str) -> list[tuple[int, int, str]]:
    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = Path(tmpdir) / "test.tf"
        test_file.write_text(content, encoding="utf-8")
        return _find_non_ascii_violations(test_file)


def test_terraform_ascii_self_test_block_open_inside_string_does_not_hide_later_violation():
    """(a) '/*' inside a string literal must not start a block comment."""
    content = (
        'resource "x" "y" {\n'
        '  policy = "arn:aws:s3:::bucket/*"\n'
        '  description = "Task role ' + _EM + ' only"\n'
        "}\n"
    )
    assert _scan_fixture(content) == [(3, 28, "EM DASH")]


def test_terraform_ascii_self_test_block_open_inside_hash_comment_does_not_hide_later_violation():
    """(b) '/*' inside a '#' line comment must not start a block comment."""
    content = (
        '# grants bucket/* access\n'
        'resource "x" "y" {\n'
        '  description = "Task role ' + _EM + ' only"\n'
        "}\n"
    )
    assert _scan_fixture(content) == [(3, 28, "EM DASH")]


def test_terraform_ascii_self_test_em_dash_in_heredoc_is_violation():
    """(c) heredoc bodies are values: non-ASCII inside is a violation."""
    content = (
        'resource "x" "y" {\n'
        '  policy = "arn:aws:s3:::bucket/*"\n'
        "  user_data = <<-EOT\n"
        "    echo hello " + _EM + " world\n"
        "  EOT\n"
        '  name = "ok"\n'
        "}\n"
    )
    assert _scan_fixture(content) == [(4, 16, "EM DASH")]


def test_terraform_ascii_self_test_multiline_block_comment_then_value_after_close():
    """(d) em-dash in a real 3-line /* */ comment is allowed; one after the close is not."""
    content = (
        'resource "x" "y" {\n'
        "  /* first line\n"
        "     second " + _EM + " line\n"
        "     third line */\n"
        '  policy = "arn:aws:s3:::bucket/*"\n'
        '  description = "Task ' + _EM + ' role"\n'
        "}\n"
    )
    assert _scan_fixture(content) == [(6, 23, "EM DASH")]


def test_terraform_ascii_self_test_double_slash_inside_string_is_not_a_comment():
    """(e) '//' inside a string (URL) must not start a line comment."""
    content = (
        'resource "x" "y" {\n'
        '  description = "a ' + _EM + ' see https://example.org ' + _EM + ' docs"\n'
        "}\n"
    )
    assert _scan_fixture(content) == [(2, 20, "EM DASH"), (2, 46, "EM DASH")]


def test_terraform_ascii_self_test_comment_after_string_on_same_line_is_allowed():
    """A real '#' comment after a closed string hides non-ASCII in the comment only."""
    content = 'name = "ok" # note ' + _EM + " here\n"
    assert _scan_fixture(content) == []


def test_terraform_ascii_self_test_interpolation_with_nested_string():
    """A nested string inside ${...} containing '/*' and '#' must not confuse the lexer."""
    content = (
        'arn = "${var.bucket}/${join("/*#", var.parts)}/*"\n'
        'description = "x ' + _EM + ' y"\n'
    )
    assert _scan_fixture(content) == [(2, 18, "EM DASH")]
