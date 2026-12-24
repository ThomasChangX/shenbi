"""AC2 recompute script (spec #34 T903): revision-decisions severity vocab rate.

Replaces the throwaway /tmp/t9x collector from the 2026-08-15 audit. Scans
``novel-output/**/*revision-decisions*.json`` severity values against the
registered RevisionSeverity domain; legacy production values are counted as
in-vocab via the read-side normalization map (docs/framework/status-vocab.md
消费侧容错映射). Exit 1 iff any severity value is out of vocab after mapping.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import get_args

from shenbi.contracts.enums import RevisionSeverity
from shenbi.contracts.severity import LEGACY_SEVERITY_MAP
from shenbi.gates.shared import iter_json_docs

REPO_ROOT = Path(__file__).resolve().parents[1]

# Single source of truth in shenbi.contracts.severity.
LEGACY_SEVERITY: dict[str, str] = LEGACY_SEVERITY_MAP

LEGAL = set(get_args(RevisionSeverity))

_SEVERITY_RE = re.compile(r'"severity":\s*"([^"]+)"')


def _iter_json_docs(text: str) -> list[object]:
    """Delegate to the shared raw_decode walker in shenbi.gates.shared."""
    return iter_json_docs(text)


def collect_severities(tree: Path) -> list[str]:
    """Collect every severity value under tree's revision-decisions files."""
    values: list[str] = []
    files = [tree] if tree.is_file() else list(tree.rglob("*revision-decisions*.json"))
    for fp in files:
        try:
            text = fp.read_text(encoding="utf-8")
        except OSError:
            continue
        docs = _iter_json_docs(text)
        if docs:
            for doc in docs:
                if isinstance(doc, dict):
                    values.extend(_walk_severities(doc))
        else:
            # Strict parse failed outright (production files with trailing
            # commas) — regex-side collection, same as the T9 audit.
            values.extend(_SEVERITY_RE.findall(text))
    return values


def _walk_severities(node: object) -> list[str]:
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "severity" and isinstance(v, str):
                out.append(v)
            else:
                out.extend(_walk_severities(v))
    elif isinstance(node, list):
        for item in node:
            out.extend(_walk_severities(item))
    return out


def main(argv: list[str] | None = None) -> int:
    """Print the out-of-vocab severity rate.

    Exit codes: 1 iff any value escapes vocab; 2 on explicit missing tree;
    0 with a stderr skip note when the default tree is absent (spec #63 T1504).
    """
    argv = argv if argv is not None else sys.argv[1:]
    default_tree = REPO_ROOT / "novel-output"
    fallback_fixtures = REPO_ROOT / "tests" / "fixtures" / "revision-decisions"
    explicit_tree = Path(argv[0]) if argv else None
    tree = explicit_tree if explicit_tree is not None else default_tree
    if not tree.exists():
        if explicit_tree is None and fallback_fixtures.exists():
            tree = fallback_fixtures
        elif explicit_tree is None:
            print(f"severity-vocab: tree {tree} absent - nothing to scan (skip)", file=sys.stderr)
            return 0
        else:
            print(f"error: tree does not exist: {tree}", file=sys.stderr)
            return 2
    values = collect_severities(tree)
    out_of_vocab = [
        v for v in values if v not in LEGAL and LEGACY_SEVERITY.get(v.lower(), v) not in LEGAL
    ]
    rate = (len(out_of_vocab) / len(values) * 100) if values else 0.0
    print(f"severity entries: {len(values)}, out-of-vocab: {len(out_of_vocab)} ({rate:.1f}%)")
    if out_of_vocab:
        for v in sorted(set(out_of_vocab)):
            print(f"  out-of-vocab value: {v!r}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
