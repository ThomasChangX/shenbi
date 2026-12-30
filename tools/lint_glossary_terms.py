#!/usr/bin/env python3
"""Read-only Matt Pocock GLOSSARY.md gate (ADR-0010).

Parses ``避免：...`` / ``Avoid: ...`` lists directly from root ``GLOSSARY.md``
(NEVER generates or overwrites ``GLOSSARY.md``). Fails if banned prose synonyms
appear in ``skills/*/SKILL.md`` or ``_templates/`` outside backtick code spans.
"""  # noqa: RUF002

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GLOSSARY_PATH = REPO_ROOT / "GLOSSARY.md"

_AVOID_RE = re.compile(r"(?:避免|Avoid)[：:]\s*([^\n。；;]+)")  # noqa: RUF001
_SPLIT_RE = re.compile(r"[、，,/|]+")  # noqa: RUF001
_BACKTICK_RE = re.compile(r"`[^`]*`")
_ASCII_WORD_RE = re.compile(r"^[A-Za-z0-9_.\- ]+$")
_MIN_TERM_LEN = 2

_SKIP_TERMS = frozenset({"与纯汉字 word_count_md 混用"})


def parse_avoided_terms(glossary_text: str) -> list[str]:
    """Extract canonical avoided synonym tokens from root GLOSSARY.md."""
    terms: list[str] = []
    seen: set[str] = set()
    for line in glossary_text.splitlines():
        if line.lstrip().startswith(">"):
            continue
        for match in _AVOID_RE.finditer(line):
            raw = match.group(1).strip()
            for part in _SPLIT_RE.split(raw):
                tok = part.strip().strip("`\"'「」.\uff08\uff09() ")
                if not tok or len(tok) < _MIN_TERM_LEN or tok in _SKIP_TERMS:
                    continue
                if tok not in seen:
                    seen.add(tok)
                    terms.append(tok)
    return terms


def scan_files(files: list[Path], avoided_terms: list[str], root: Path = REPO_ROOT) -> list[str]:
    """Return violation lines for any avoided synonym found in prose."""
    violations: list[str] = []
    for fp in files:
        if not fp.is_file():
            continue
        prose = _BACKTICK_RE.sub("", fp.read_text(encoding="utf-8"))
        rel = str(fp.relative_to(root)) if fp.is_relative_to(root) else str(fp)
        for line_no, line in enumerate(prose.splitlines(), start=1):
            if "避免：" in line or "Avoid:" in line:  # noqa: RUF001
                continue
            for term in avoided_terms:
                if _ASCII_WORD_RE.match(term):
                    pat = rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])"
                    if re.search(pat, line, re.I):
                        violations.append(f"{rel}:{line_no}: avoided glossary term {term!r}")
                elif term in line:
                    violations.append(f"{rel}:{line_no}: avoided glossary term {term!r}")
    return violations


def main() -> int:
    """Check skills and templates against root GLOSSARY.md avoided terms."""
    if not GLOSSARY_PATH.is_file():
        print(f"FAIL: missing root GLOSSARY.md at {GLOSSARY_PATH}", file=sys.stderr)
        return 1
    terms = parse_avoided_terms(GLOSSARY_PATH.read_text(encoding="utf-8"))
    if not terms:
        print("FAIL: GLOSSARY.md yielded zero avoided terms", file=sys.stderr)
        return 1
    targets = sorted((REPO_ROOT / "skills").glob("*/SKILL.md"))
    targets.extend(sorted((REPO_ROOT / "_templates").rglob("*.md")))
    violations = scan_files(targets, terms)
    if violations:
        for v in violations:
            print(f"FAIL: lint_glossary_terms: {v}", file=sys.stderr)
        return 1
    print(f"lint_glossary_terms: OK ({len(terms)} terms checked across {len(targets)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
