"""Audit sub-orchestrator: genre circle activation + boundary circle triggers.

Spec section 6.2 — three-circle audit layer. The core circle (the four
review groups group-factual/character/craft/plan, sensitivity, and the
always-run resonance) runs as regular chapter_loop steps before this module
is invoked; chapter_loop's CORE_AUDITS and ALWAYS_RUN tables name them and
never cascade-skip them. This module covers the two dynamic circles that
follow:

* **Genre circle** (gate-driven): ``genre-config.json``'s ``audit_dimensions``
  dict selects which genre-specific review skills to run. Only activates after
  the core circle fully passes (enforced by the chapter_loop caller).
* **Boundary circle** (deterministic): fires on chapter-number milestones
  (every 24th chapter for long-span, every 6th for chapter-pattern, etc.).

BLOCKING-severity findings route into revision. The chapter-loop audit wave
runs this layer at its per-chapter close with an empty genre config (wave 2
already dispatched the genre circle, so only the boundary circle is left),
before the revision route is decided from the reports on disk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Callable, Mapping

from shenbi.config.thresholds import resolve_audit_dimensions
from shenbi.contracts.severity import ROUTING_HARD_TIER_ALIASES, ROUTING_TIERS
from shenbi.logging import get_logger
from shenbi.pipeline.dispatch_helper import DispatchContext, dispatch_skill, run_gate_g4
from shenbi.status import gate_passed

log = get_logger(__name__)

#: Sub-directory under a project where audit reports are written.
AUDIT_DIR = "audits"

#: Legacy hard-tier label from the review templates (fixcheck ch1): the
#: bracketed ``- [ERROR]`` finding line. Matched as a structured bracket
#: label only, so prose that merely mentions "ERROR" does not trip it.
#: spec #105 T1b: 词组自 contracts.severity 别名单源组合（单字标签——AST lint
#: 只防交替字面量的已知豁免口，import 证明覆盖）。
_ERROR_LABEL_RE = re.compile(r"^\s*-\s*\[(" + "|".join(ROUTING_HARD_TIER_ALIASES) + r")\]", re.M)

# ---------------------------------------------------------------------------
# Genre-circle activation matrix (spec section 6.2)
#
# Maps ``genre-config.json`` ``audit_dimensions`` keys (camelCase, matching the
# real fixture produced by shenbi-genre-config) to the review skill that
# implements that dimension. Values are full ``shenbi-*`` skill names so they
# can be dispatched directly.
#
# Core-circle dimensions are NOT here — they run as chapter_loop fixed steps.
# Per spec #59 T6 (F905) this includes the six dims formerly matrix-routed
# (sensitivity/worldRules/motivation/dialogue/texture/readerPull): post-MERGE-2
# they are covered by the always-scheduled grouped fixed steps (CHAPTER_STEPS
# 9-14), so genre configs may still set these keys, but they are filtered here
# and structurally honored via the group waves — no dispatch from this matrix.
# ---------------------------------------------------------------------------
GENRE_ACTIVATION_MATRIX: dict[str, str] = {
    "era": "shenbi-review-era",
    "fanfic": "shenbi-review-fanfic",
    "highpoint": "shenbi-review-highpoint",
}

# Core-circle keys that must not be activated by the genre circle
_CORE_CIRCLE_KEYS = frozenset(
    {
        "antiAi",
        "character",
        "pacing",
        "continuity",
        "foreshadowing",
        "memoCompliance",
        "pov",
        # spec #59: dims carried by always-scheduled grouped fixed steps
        # (CHAPTER_STEPS 9-14) — kept as valid config vocabulary, filtered here.
        "sensitivity",
        "worldRules",
        "motivation",
        "dialogue",
        "texture",
        "readerPull",
    }
)

#: Critical dims that appear in the genre activation matrix. texture left the
#: matrix with the DEPRECATED singleton exit (spec #59 T6) — its criticality is
#: structurally guaranteed by the always-on group-craft fixed step, so the set
#: self-empties (comprehension kept for future matrix-routed critical dims).
_CRITICAL_GENRE_DIMS = frozenset(d for d in ("texture",) if d in GENRE_ACTIVATION_MATRIX)


# ---------------------------------------------------------------------------
# Boundary-circle triggers (spec section 6.2)
#
# arc-payoff and spinoff are triggered by volume boundaries / user marks rather
# than chapter number, so they return False here and are activated elsewhere.
# ---------------------------------------------------------------------------
def _accumulate_pattern_input(project_dir: Path, chapter: int) -> None:
    """Spec #33 T1a-2: accumulate the skill's classification input JSON.

    Nothing raises here: an input that cannot be decoded or parsed is logged
    and skipped, and one that parses to another shape is logged and skipped
    by the accumulation. This runs in the wave's close, where a raise would
    cut the close short on every re-entry.
    """
    import json

    from shenbi.pipeline.helper_injection import (
        PATTERN_INPUT_STEM,
        accumulate_pattern_classification,
    )

    src = project_dir / "context" / f"{PATTERN_INPUT_STEM}{chapter}.json"
    if not src.exists():
        log.warning("pattern_input_missing", chapter=chapter)
        return
    try:
        payload = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("pattern_input_unparseable", chapter=chapter, error=str(exc))
        return
    accumulate_pattern_classification(project_dir, chapter, payload)


BOUNDARY_TRIGGERS: dict[str, Callable[[int], bool]] = {
    "shenbi-review-long-span": lambda ch: ch % 24 == 0,
    "shenbi-review-arc-payoff": lambda ch: False,
    "shenbi-review-spinoff": lambda ch: False,
    "shenbi-chapter-pattern": lambda ch: ch % 6 == 0,
}


@dataclass
class AuditResult:
    """Aggregated outcome of the genre + boundary audit circles."""

    blocking_found: bool = False
    critical_found: bool = False
    audit_reports: list[str] = field(default_factory=list)
    issues: list[dict[str, object]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Activation helpers
# ---------------------------------------------------------------------------
def get_active_genre_audits(genre_config: Mapping[str, object]) -> list[str]:
    """Determine which genre-circle audits to run based on genre-config.json.

    Reads the merged ``audit_dimensions`` / ``audit_dimensions`` maps via the
    shared resolver (camelCase wins). Filters out core-circle keys that are
    handled by chapter_loop fixed steps. Liveness is ``value is True`` across
    all three governance sites (write side / G0 / runtime); critical dims
    default to enabled when absent (criticality split, spec 13 R2).
    """
    audit_dims, malformed = resolve_audit_dimensions(genre_config)
    if malformed:
        return []

    def _live(dim_key: str) -> bool:
        if dim_key in _CRITICAL_GENRE_DIMS:
            return audit_dims.get(dim_key, True) is True
        return audit_dims.get(dim_key, False) is True

    return sorted(
        skill
        for dim_key, skill in GENRE_ACTIVATION_MATRIX.items()
        if dim_key not in _CORE_CIRCLE_KEYS and _live(dim_key)
    )


def get_active_boundary_audits(chapter: int) -> list[str]:
    """Determine which boundary-circle audits to run for *chapter*."""
    return [skill for skill, trigger in BOUNDARY_TRIGGERS.items() if trigger(chapter)]


# ---------------------------------------------------------------------------
# Path helper
# ---------------------------------------------------------------------------
def audit_suffix(skill: str) -> str:
    """Strip the ``shenbi-`` / ``shenbi-review-`` prefix for file naming."""
    if skill.startswith("shenbi-review-"):
        return skill[len("shenbi-review-") :]
    if skill.startswith("shenbi-"):
        return skill[len("shenbi-") :]
    return skill


def audit_relative_path(chapter: int, skill: str) -> str:
    """Project-relative path of the audit report for *skill* on *chapter*.

    Mirrors the chapter_loop convention ``audits/chapter-N-{suffix}.md``.
    """
    return f"{AUDIT_DIR}/chapter-{chapter}-{audit_suffix(skill)}.md"


def audit_report_paths(chapter: int, skill: str) -> list[str]:
    """All expected audit-report paths for *skill* on *chapter*.

    Single-dimension reviewers keep the convention path; grouped skills
    (shenbi-review-group-character writes character/dialogue/motivation/pov)
    declare their real outputs in the contract. The convention-only path for
    a group (``audits/chapter-N-group-character.md``) is a phantom no skill
    ever writes — fixcheck ch2 recorded it into audit_reports unvalidated
    while the character dimension failed with zero coverage on disk.
    """
    from shenbi.contracts.loader import ContractError, load_contract
    from shenbi.contracts.paths import resolve_chapter_path

    try:
        writes = load_contract(skill).get("writes", [])
    except ContractError:
        writes = []
    paths: list[str] = []
    for rel in writes:  # loader normalizes dict-form writes to plain paths
        resolved = resolve_chapter_path(str(rel), chapter)
        if resolved.startswith(f"{AUDIT_DIR}/"):
            paths.append(resolved)
    return paths or [audit_relative_path(chapter, skill)]


def chapter_output_paths(chapter: int, skill: str) -> list[str]:
    """Contract-declared writes of *skill* for *chapter*, minus the follower (``{N+k}``) forms.

    A dispatch for one chapter owes exactly these products: a bundle skill
    writes its follower reports only when the bundle has a follower. Falls
    back to the convention audit path when the contract declares none.
    """
    from shenbi.contracts.loader import ContractError, load_contract
    from shenbi.contracts.paths import resolve_chapter_path

    try:
        writes = load_contract(skill).get("writes", [])
    except ContractError:
        writes = []
    paths = [resolve_chapter_path(str(rel), chapter) for rel in writes if "{N+" not in str(rel)]
    return paths or [audit_relative_path(chapter, skill)]


# ---------------------------------------------------------------------------
# Report reader
# ---------------------------------------------------------------------------
def read_audit_report(path: Path) -> str | None:
    """The text of the audit report at *path*, or None when it cannot be read.

    Nothing raises. A report that cannot be read as text (gone, or cut off
    inside a multi-byte character by a crash during the write) is logged once,
    naming the file, and the caller walks on without it. The audit wave's
    close reads reports in several places — the consolidation, the blocking
    probe, the per-skill history entries, this layer's content scan — and a
    raise at any of them cut the close short: the summary was never written
    and every re-entry hit the same file.
    """
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("audit_report_unreadable", path=str(path), error=str(exc))
        return None


# ---------------------------------------------------------------------------
# Sub-orchestrator
# ---------------------------------------------------------------------------
def run_audit_layer(
    project_dir: Path | str, chapter: int, genre_config: Mapping[str, object]
) -> AuditResult:
    """Run genre + boundary audits after the core circle passes.

    For each active audit skill, dispatches it — unless the products its
    contract declares for the chapter are all on disk and valid, which is the
    judgement the audit wave's completion filter makes; then only the
    dispatch is skipped. Validates those products with G4 (recorded in the
    gate manifest), and scans the report — the declared markdown product —
    for ``BLOCKING`` / ``CRITICAL`` severity markers. A report that cannot be
    read as text is named in a warning and records no content issue.

    Returns an :class:`AuditResult` with the per-report findings.
    """
    project_dir = Path(project_dir)
    # Late import: chapter_loop imports this module, so the completion
    # judgement it owns cannot be bound at module load time.
    from shenbi.pipeline.chapter_loop import audit_products_complete

    result = AuditResult()
    active = get_active_genre_audits(genre_config) + get_active_boundary_audits(chapter)

    for skill in active:
        outputs = chapter_output_paths(chapter, skill)
        rel_path = next(
            (p for p in outputs if p.endswith(".md")), audit_relative_path(chapter, skill)
        )
        try:
            complete = audit_products_complete(project_dir, outputs)
        except (OSError, UnicodeDecodeError):
            # A product that cannot be read as text is not a valid one. The
            # skill stays owed its dispatch; the check must not raise here,
            # where a dispatch used to overwrite the damaged file.
            complete = False
        if complete:
            log.info("audit_dispatch_skipped", skill=skill, chapter=chapter)
        else:
            log.info("audit_dispatch", skill=skill, chapter=chapter)

            disp = dispatch_skill(
                skill,
                project_dir,
                f"Execute {skill} audit for chapter {chapter}.",
                ctx=DispatchContext(),
            )
            if not disp.success:
                log.error("audit_dispatch_failed", skill=skill, chapter=chapter)
                result.blocking_found = True
                result.issues.append(_issue(skill, chapter, "BLOCKING", "dispatch", rel_path))
                continue

        # Keyed by chapter: a dispatch that wrote its products and was
        # interrupted before this point is completed by a later entry.
        if skill == "shenbi-chapter-pattern":
            _accumulate_pattern_input(project_dir, chapter)

        g4 = run_gate_g4(skill, outputs, project_dir, chapter=chapter, phase="chapter_loop")
        if not gate_passed(g4):
            log.error("audit_g4_failed", skill=skill, chapter=chapter, g4=g4)
            result.blocking_found = True
            result.issues.append(_issue(skill, chapter, "BLOCKING", "g4", rel_path, detail=g4))
            continue

        audit_file = project_dir / rel_path
        result.audit_reports.append(rel_path)
        content = read_audit_report(audit_file) if audit_file.exists() else None
        if content is not None:
            # audit-S8 M-6: tier words from the single source (non-anchored
            # substring sensing is this layer's documented semantics — kept
            # as-is, but the vocabulary is no longer hand-copied).
            _blocking_tier = ROUTING_TIERS[0]
            _critical_tier = ROUTING_TIERS[1]
            if _blocking_tier in content:
                result.blocking_found = True
                result.issues.append(_issue(skill, chapter, _blocking_tier, "content", rel_path))
            if _critical_tier in content:
                result.critical_found = True
                result.issues.append(_issue(skill, chapter, _critical_tier, "content", rel_path))
            # Fixcheck ch1 (2026-09-29): the review templates' legacy hard
            # tier is the bracketed '- [ERROR]' label — drifted outputs carry
            # real hard findings that never hit the BLOCKING/CRITICAL match
            # and silently skipped revision routing (false-zero summary).
            if _ERROR_LABEL_RE.search(content):
                result.blocking_found = True
                result.issues.append(_issue(skill, chapter, "BLOCKING", "content", rel_path))

    return result


def _issue(
    skill: str,
    chapter: int,
    severity: str,
    source: str,
    file: str,
    detail: object | None = None,
) -> dict[str, object]:
    """Build a structured issue record for the revision router (W3T5)."""
    issue: dict[str, object] = {
        "skill": skill,
        "chapter": chapter,
        "severity": severity,
        "source": source,
        "file": file,
    }
    if detail is not None:
        issue["detail"] = detail
    return issue


_OFFSET_READ_RE = re.compile(r"chapter-\{N\+(\d+)\}")


def _resolved_offset_chapter(rel: str, chapter: int | None) -> int | None:
    """Chapter number an offset read (``chapter-{N+k}``) resolves to, else None.

    spec #109 C1: plain ``chapter-N`` reads stay unconditionally required
    (returning ``chapter`` for them would degrade the semantics); negative
    offsets have no declarer today and stay out of the conditional branch.
    """
    if chapter is None:
        return None
    m = _OFFSET_READ_RE.search(rel)
    return chapter + int(m.group(1)) if m else None


def missing_audit_reads(
    project_dir: Path | str,
    skill: str,
    chapter: int | None,
    *,
    bundle: list[int] | None = None,
) -> list[str]:
    """Required contract reads that do not exist for an audit dispatch (spec #105 T3).

    Semantics mirror the escalation reads tri-state probe
    (revision_router.dispatch_escalation: OPTIONAL_READS fnmatch / self writes+updates /
    glob expansion / existence). Scope (plan M1): consumed only by the audit
    dispatch pre-check; the generic ``_resolve_read_with_fallback`` path and
    the F10 legacy fail-open stay untouched.

    spec #109 a1/C1: ``chapter-{N+1}`` offset reads resolve via
    ``resolve_chapter_path`` (the naive ``str.replace`` never matched the
    brace form — the probe fell on a literal path that never exists, so every
    bundle wave would ESCALATE). Offset reads are REQUIRED only when the
    resolved chapter is inside ``bundle`` (singleton waves legally lack the
    follower: no volume_map / span end / uncovered span). Callers dispatching
    inside a bundle MUST pass ``bundle=`` — omitting it silently skips the
    offset-read probe (the single-Chapter re-dispatch path relies on this).
    """
    from fnmatch import fnmatch

    from shenbi.contracts.loader import load_contract
    from shenbi.pipeline.dispatch_helper import OPTIONAL_READS

    project = Path(project_dir)
    from shenbi.contracts.loader import ContractError

    try:
        contract = load_contract(skill)
    except ContractError:
        # audit-T5 I3: 契约装载失败非本预检职责（上游 G1 已拦）——但不静默：
        # 记 error 让「预检跳过了该技能」可观测（rubric 吞错项）。
        log.error("audit_readiness_contract_unavailable", skill=skill)
        return []
    optional_patterns = OPTIONAL_READS.get(skill, [])

    def _entry_file(entry: object) -> str:
        return str(entry.get("file", "")) if isinstance(entry, dict) else str(entry)

    def _resolve(rel: object) -> str:
        raw = _entry_file(rel) if isinstance(rel, dict) else str(rel)
        if chapter is None:
            return raw.replace("chapter-N", "N")
        from shenbi.contracts.paths import resolve_chapter_path

        return resolve_chapter_path(raw, chapter)

    # writes/updates 同样做占位符替换（audit-T5 I4：raw 模板与 resolved read
    # 直接比较永不相等——自身的产物豁免分支会整段失效）。
    produces = {_resolve(w) for w in contract.get("writes", [])} | {
        _resolve(u) for u in contract.get("updates", [])
    }
    missing: list[str] = []
    for rel in contract.get("reads", []):
        offset_ch = _resolved_offset_chapter(_entry_file(rel), chapter)
        if offset_ch is not None and (bundle is None or offset_ch not in bundle):
            continue  # spec #109 C1: offset read 在波外（singleton/卷尾）不探测
        resolved = _resolve(rel)
        probe = project / resolved
        if probe.exists():
            continue
        # 目录形读（如 benchmarks/anchors/）：dispatch 侧 _resolve_read_path 展开
        # 目录内 *.md；目录存在即放行（空目录与 resonance SKILL「为空或不存在
        # route A 降级」一致——audit-T5 M-3 注释归真）。
        if resolved in produces:
            continue
        if any(fnmatch(resolved, pat) for pat in optional_patterns):
            continue
        if "*" in resolved and any(project.glob(resolved)):
            continue
        missing.append(resolved)
    return missing
