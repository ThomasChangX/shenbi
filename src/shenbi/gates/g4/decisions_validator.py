"""G4 checker for decisions.json schema validation (Layer A).

Schema version, required keys, and P2.5 rationale rules now live in
:class:`DecisionsDoc` (Task 5). This checker handles file I/O (skip non-JSON,
invalid-JSON, not-object) and delegates structural validation to the model,
mapping its ``ValidationError`` to ``G4.dec.{type}`` micro-failures via the
generic adapter.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from collections.abc import Callable

from pydantic import ValidationError

from shenbi.contracts.schemas.adapt import pydantic_err_to_gate_failures
from shenbi.contracts.schemas.decisions import DecisionsDoc
from shenbi.gates.shared import (
    CHAPTER_NUM_RE,
    fail,
    finding,
    parse_decisions_payload,
    passed,
    resolve_input_path,
)
from shenbi.status import GateStatus


def _check_adjacent_budget(project_dir: Path, chapter: int) -> list[str]:
    """Check if adjacent chapter decision budgets are identical.

    Identical budgets across adjacent chapters suggest copy-paste without
    per-chapter recalculation. This is a WARN-level check.

    Args:
        project_dir: Root directory of the novel project.
        chapter: Current chapter number.

    Returns:
        List of issue strings (WARN level, not HARD).
    """
    if chapter <= 1:
        return []

    prev_path = project_dir / "chapters" / f"chapter-{chapter - 1}-decisions.json"
    curr_path = project_dir / "chapters" / f"chapter-{chapter}-decisions.json"

    if not prev_path.exists() or not curr_path.exists():
        return []

    try:
        prev_data = json.loads(prev_path.read_text(encoding="utf-8"))
        curr_data = json.loads(curr_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []

    prev_budget = prev_data.get("budget", {})
    curr_budget = curr_data.get("budget", {})

    if prev_budget and curr_budget and prev_budget == curr_budget:
        return [f"G4.dec.budget_unchanged: chapters {chapter - 1}-{chapter}"]

    return []


def _extract_chapter_number(filepath: str) -> int | None:
    """Extract chapter number from a decisions file path like 'chapter-6-decisions.json'."""
    m = CHAPTER_NUM_RE.search(Path(filepath).name)  # basename 域+group 原文（零填充/嵌套）
    return int(m.group(1)) if m and f"chapter-{m.group(1)}-decisions.json" in filepath else None


def g4_decisions(
    fps: list[str],
    rd: str | None = None,
    project_dir: str | None = None,  # threaded by 15a, consumed by 15b
    repo_root: str | None = None,  # threaded by 15a, consumed by 15b
) -> str:
    """Validate decisions.json against shenbi-decisions-v1 schema + P2.5 rules.

    Only processes *.json files — non-JSON files (e.g., the main .md artifact
    passed by composite checkers) are silently skipped. Only files ending in
    ``-decisions.json`` are DecisionsDoc material; everything else (including
    non-decisions .json) routes to the structural checker instead.
    """
    c: list[dict[str, Any]] = []
    mf: list[str] = []

    for fp in fps or []:
        p = resolve_input_path(fp, rd)
        if not p.exists():
            mf.append(f"G4.dec.not_found:{fp}")
            continue

        # CRITICAL: only *-decisions.json sidecars are DecisionsDoc material.
        # Non-decisions .json (e.g. genre-config.json) and .md artifacts are
        # routed to the structural checker by the composite partition instead.
        if not fp.endswith("-decisions.json"):
            continue

        # Parse policy shared with G2 (spec #30 T3/T6, T104): concat detection
        # + strict loads + raw_decode first-object recovery — the same file
        # cannot pass one gate and fail the other on syntax grounds. Recovery
        # is diagnostic only; the recovered object still goes through
        # DecisionsDoc validation below (never a silent pass).
        data, parse_failures = parse_decisions_payload(p.read_text(encoding="utf-8"), fp, "G4.dec")
        if parse_failures:
            mf.extend(finding(f["id"], file=fp, detail=f["r"]) for f in parse_failures)
            continue

        # Schema version, required keys, and P2.5 rationale (DecisionsDoc).
        try:
            DecisionsDoc.model_validate(data)
            c.append({"id": "G4.dec", "file": fp, "s": GateStatus.PASS})
        except ValidationError as e:
            # pydantic_err_to_gate_failures already produces "G4.dec.<type>" IDs
            # (prefix is passed as "G4.dec"). Use its output directly — do NOT
            # re-split/re-prefix the id, which double-prefixes to "G4.dec.dec.<type>".
            mf.extend(
                finding(f["id"], file=fp, detail=f["r"])
                for f in pydantic_err_to_gate_failures(e, fp, "G4.dec")
            )

    if not fps:
        c.append({"id": "G4.dec", "s": GateStatus.SKIP, "r": "no files"})

    # Adjacent-chapter budget comparison (WARN-level check).
    # Only runs when project_dir is available (not in raw CLI mode).
    if project_dir:
        pd = Path(project_dir)
        seen_chapters: set[int] = set()
        for fp in fps or []:
            ch = _extract_chapter_number(fp)
            if ch is not None and ch not in seen_chapters:
                seen_chapters.add(ch)
                budget_issues = _check_adjacent_budget(pd, ch)
                for issue in budget_issues:
                    c.append({"id": "G4.dec.budget", "file": fp, "s": GateStatus.WARN, "r": issue})

    if mf:
        return fail("G4-decisions", c, "scoring", mf)
    return passed("G4-decisions", c)


# Type alias for G4 checker functions:
# (file_paths, round_dir, project_dir, repo_root) -> JSON result string.
# Required for basedpyright to accept the checker dict values in generic.py.
G4CheckerFn = Callable[[list[str], str | None, str | None, str | None], str]


def make_composite_checker(
    existing_checker: G4CheckerFn,
    decisions_checker: G4CheckerFn,
    decisions_match: Callable[[str], bool] | None = None,
) -> G4CheckerFn:
    """Create a composite G4 checker that runs both existing + decisions validation.

    Returns FAIL if either checker fails; aggregates all checks and must_fix items.
    Both checkers always run (even if the first fails) to collect all failures.

    *decisions_match* overrides which files route to the decisions checker
    (default: ``fp.endswith("-decisions.json")``). Used by chapter-revision,
    whose dedicated checker owns the stricter ``*revision-decisions.json``
    semantics — those sidecars route to the existing slot instead.
    """

    def composite(
        fps: list[str],
        rd: str | None = None,
        project_dir: str | None = None,
        repo_root: str | None = None,
    ) -> str:
        # Partition by filename: *-decisions.json → decisions checker;
        # everything else (incl. non-decisions .json like genre-config.json)
        # → existing/structural checker (spec 13 R4a'). Note: "other"
        # (non-.md/.json) files previously went to BOTH checkers; under this
        # partition they go only to the structural checker — audited
        # per-consumer, no composite passes bare "other" files today.
        is_decisions = decisions_match or (lambda fp: fp.endswith("-decisions.json"))
        decisions_files = [fp for fp in fps if is_decisions(fp)]
        other_files = [fp for fp in fps if not is_decisions(fp)]

        existing_result = existing_checker(other_files, rd, project_dir, repo_root)
        decisions_result = decisions_checker(decisions_files, rd, project_dir, repo_root)

        # Parse both results and aggregate.
        # CRITICAL: fail() emits key "must_fix" (not "failures") — see ``fail`` in gates/shared.py.
        existing_data: dict[str, Any] = {}
        decisions_data: dict[str, Any] = {}
        try:
            existing_data = json.loads(existing_result)
        except (json.JSONDecodeError, TypeError):
            existing_data = {"status": GateStatus.FAIL, "checks": [], "must_fix": ["unparseable"]}
        try:
            decisions_data = json.loads(decisions_result)
        except (json.JSONDecodeError, TypeError):
            decisions_data = {"status": GateStatus.FAIL, "checks": [], "must_fix": ["unparseable"]}

        combined_checks = existing_data.get("checks", []) + decisions_data.get("checks", [])
        combined_must_fix = existing_data.get("must_fix", []) + decisions_data.get("must_fix", [])

        if combined_must_fix:
            return fail(
                f"G4-composite-{existing_checker.__name__}",
                combined_checks,
                "scoring",
                combined_must_fix,
            )
        return passed(f"G4-composite-{existing_checker.__name__}", combined_checks)

    return composite
