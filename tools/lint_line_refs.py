#!/usr/bin/env python3
"""Line-reference lint (spec #94 T5): no ``<file>.py:<line>`` anchors under src/shenbi/.

A comment or docstring that points at code by line number rots with every edit
above the target. Point at the function or class instead. This lint fails on
each line under the lint root that carries a line-number reference and is not
on EXEMPTIONS, so the count stays at zero.

Recognized forms (a path prefix such as ``tools/`` is part of the match):

    foo.py:12             one line
    foo.py:46-47          line range
    foo.py:90/:102/:120   chained lines (each ``/:N`` reuses the file name)

Every line of a ``.py`` file is scanned, so a reference inside a string
literal is flagged too. Only ``.py`` files are scanned.

Usage: python tools/lint_line_refs.py
exit 0 = pass; exit 1 = violations; exit 2 = cannot scan.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO_ROOT / "src" / "shenbi"

LINE_REF_RE = re.compile(r"(?<![\w.-])(?:[\w.-]+/)*[\w.-]+\.py:\d+(?:-\d+)?(?:/:\d+(?:-\d+)?)*")

REASON_MIN_LEN = 20

#: (file, line) -> reason. ``file`` is the posix path relative to the lint root.
#: An entry holds only while that exact line still carries a line-number
#: reference: a stale entry fails the lint, so an edit that shifts the line
#: forces the entry to be judged again or deleted.
EXEMPTIONS: dict[tuple[str, int], str] = {
    ("gates/g3_independence.py", 3): (
        "spec #94 T5: this file was outside the editable file list of the run that "
        "introduced the lint; the line-range anchor on gate_G3 in the module docstring "
        "still needs rewriting to the function name, then delete this entry"
    ),
}


def line_refs(line: str) -> list[str]:
    """Return every line-number reference on one source line, in order."""
    return LINE_REF_RE.findall(line)


def lint_dir(root: Path, exemptions: Mapping[tuple[str, int], str] | None = None) -> list[str]:
    """Lint every ``.py`` under *root*; return one message per violation.

    File identity is the posix relative path from *root*. A *root* that is
    not a directory raises OSError: a mistyped path must not pass vacuously.
    """
    if not root.is_dir():
        raise NotADirectoryError(f"lint root is not a directory: {root}")
    allow = EXEMPTIONS if exemptions is None else exemptions
    problems: list[str] = []
    seen: set[tuple[str, int]] = set()
    for py in sorted(root.rglob("*.py")):
        rel = py.relative_to(root).as_posix()
        for lineno, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            refs = line_refs(line)
            if not refs:
                continue
            key = (rel, lineno)
            seen.add(key)
            if key not in allow:
                problems.append(
                    f"{rel}:{lineno}: line-number reference {' '.join(refs)!r} -- "
                    "name the function or class instead"
                )
    for (rel, lineno), reason in allow.items():
        if len(reason.strip()) < REASON_MIN_LEN:
            problems.append(f"{rel}:{lineno}: exemption lacks a reason")
    for rel, lineno in sorted(set(allow) - seen):
        problems.append(
            f"{rel}:{lineno}: stale exemption -- no line-number reference there; "
            "delete the entry in tools/lint_line_refs.py"
        )
    return problems


def main() -> int:
    """Lint DEFAULT_ROOT, print violations to stderr, and return the exit code."""
    try:
        problems = lint_dir(DEFAULT_ROOT)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"line-refs: cannot scan {DEFAULT_ROOT}: {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"line-refs: {problem}", file=sys.stderr)
    if problems:
        return 1
    summary = f"no line-number references under {DEFAULT_ROOT.name}; {len(EXEMPTIONS)} exemptions"
    print(f"line-refs: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
