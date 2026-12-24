#!/usr/bin/env python3
r"""AST anti-drift consistency guards (ADR-0010, pstack verification-first).

Enforces:
1. No inline ``datetime.now(UTC).isoformat()`` outside ``src/shenbi/safe_write.py``.
2. No redefined CJK Unicode regex classes (``\u4e00-\u9fa5`` / ``\u4e00-\u9fff``)
   outside ``src/shenbi/text/cjk.py``.
3. No ``word_count_md`` calls in ``tools/regen_accept.py`` or
   ``tools/report_longitudinal.py`` (must use ``total_chars_md_text``).
4. No retired ``genre-config.json`` camelCase keys in ``src/shenbi/``.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_RETIRED_GENRE_KEYS = frozenset(
    {
        "auditDimensions",
        "chapterTypes",
        "customRules",
        "fatigueWords",
        "tropeInventory",
        "softRange",
        "hardRange",
        "minChaptersPerCycle",
        "maxChaptersPerCycle",
        "styleFingerprint",
        "maxConsecutive",
        "warningThreshold",
    }
)
_CJK_RANGE_RE = re.compile(r"\\u4e00-\\u9f(?:a5|ff)")
_WORD_COUNT_BANNED_TOOLS = ("tools/regen_accept.py", "tools/report_longitudinal.py")


def _scan_ast(rel: str, text: str) -> list[str]:
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError:
        return []
    issues: list[str] = []
    if rel != "src/shenbi/safe_write.py":
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "isoformat"
                and isinstance(node.func.value, ast.Call)
                and isinstance(node.func.value.func, ast.Attribute)
                and node.func.value.func.attr == "now"
            ):
                issues.append(
                    f"{rel}:{node.lineno}: inline datetime.now().isoformat() "
                    "(use shenbi.safe_write.now_iso())"
                )
    if rel.startswith("src/shenbi/"):
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value in _RETIRED_GENRE_KEYS
            ):
                issues.append(
                    f"{rel}:{node.lineno}: retired camelCase genre-config key {node.value!r}"
                )
    return issues


def scan_python_file(path: Path, root: Path = REPO_ROOT) -> list[str]:
    """Scan one Python file for consistency drift violations."""
    rel = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
    text = path.read_text(encoding="utf-8")
    issues: list[str] = []
    if rel != "src/shenbi/text/cjk.py":
        for i, line in enumerate(text.splitlines(), start=1):
            if _CJK_RANGE_RE.search(line):
                issues.append(f"{rel}:{i}: local CJK regex range (import from shenbi.text.cjk)")
    if rel in _WORD_COUNT_BANNED_TOOLS:
        for i, line in enumerate(text.splitlines(), start=1):
            if "word_count_md(" in line:
                issues.append(
                    f"{rel}:{i}: word_count_md() compared against total_chars threshold "
                    "(use total_chars_md_text)"
                )
    issues.extend(_scan_ast(rel, text))
    return issues


def main() -> int:
    """Run all AST consistency guards across ``src/shenbi`` and threshold tools."""
    issues: list[str] = []
    for py in sorted((REPO_ROOT / "src" / "shenbi").rglob("*.py")):
        issues.extend(scan_python_file(py))
    for rel in _WORD_COUNT_BANNED_TOOLS:
        p = REPO_ROOT / rel
        if p.is_file():
            issues.extend(scan_python_file(p))
    if issues:
        for iss in issues:
            print(f"FAIL: lint_consistency_guards: {iss}", file=sys.stderr)
        return 1
    print("lint_consistency_guards: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
