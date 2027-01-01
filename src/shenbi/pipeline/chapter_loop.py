"""Chapter loop orchestrator: per-chapter step sequence with staging, context
assembly, and G4 validation (spec section 6.1).

The chapter loop runs 16 steps per chapter (the spec's 13-step loop expanded
with individual audit-circle skills; see CHAPTER_STEPS below). Steps 2 (chapter-planning) and 7
(state-settling) write to ``staging/`` and are gated by human-review
checkpoints. Step 4 (pipeline-context-assemble) materializes the three-route
context package (section 7) before chapter-drafting consumes it.

Each dispatched step runs G4 (skill-specific structure). review-resonance
additionally runs G3 (scoring independence) because it is a
``requires_independent_agent`` skill.

dispatch/gate failures retry per spec section 11: up to
``max_revision_retries`` attempts, then an escalation checkpoint is raised.
The retry decision is delegated to
``shenbi.pipeline.error_handler.handle_dispatch_failure`` (W3T8).

Revision routing is integrated: after review-resonance the router
determines the route and chapter-revision is skipped when no
revision is needed.

The orchestrator is stateless itself: it mutates the passed-in
:class:`PipelineState` in memory and the caller persists it.
"""

from __future__ import annotations
from shenbi.safe_write import now_iso

import json
import re
import random
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal, get_args

if TYPE_CHECKING:
    from shenbi.pipeline.dispatch_helper import DispatchResult
    from shenbi.pipeline.parallel_dispatch import ReviewTask
    from shenbi.skill_utils.drift_detection.linguistic_drift import DriftResult

from shenbi.contracts.paths import PathContext, resolve_chapter_path
from shenbi.contracts.schemas.decisions import REVISION_DECISIONS_SCHEMA_VERSION
from shenbi.pipeline.review_checklist import is_review_skill  # spec #87 T4

import yaml

from shenbi.logging import get_logger
from shenbi.gates.g4.generic import GENERIC_MIN_MD_CHARS
from shenbi.gates.g4.shadow import check_id, demote_must_fix, emit_shadow_warn_trace
from shenbi.safe_write import safe_write
from shenbi.pipeline.audit_aggregate import write_audit_aggregate
from shenbi.pipeline.audit_layer import (
    GENRE_ACTIVATION_MATRIX,
    chapter_output_paths,
    read_audit_report,
    run_audit_layer,
)
from shenbi.pipeline.dispatch_helper import (
    DispatchContext,
    DispatchResult,
    dispatch_skill,
    normalize_chapter_header,
    requires_independent,
    run_gate_g3,
    run_gate_g4,
    print_token_summary,
)
from shenbi.pipeline.write_safety import WriteSafety, classify_skill_write_safety
from shenbi.pipeline.crash_recovery import (
    check_emergency_flag as _cr_check_emergency_flag,
    is_shutdown_requested,
    register_emergency_handlers,
)
from shenbi.pipeline.machine import (
    _save_state_locked,  # pyright: ignore[reportPrivateUsage]
    is_at_checkpoint,
    set_checkpoint,
)
from shenbi.contracts.severity import NEGATION_PAYLOAD_TAIL
from shenbi.pipeline.revision_router import (
    RevisionRoute,
    collect_audit_issues,
    dispatch_escalation,
    route_chapter_revision,
)
from shenbi.contracts.enums import FailureClass, RevisionMode
from shenbi.contracts.severity import (
    ROUTING_HARD_TIER_ALIASES,
    ROUTING_TIERS,
)
from shenbi.pipeline.dispatch_helper import classify_dispatch_failure
from shenbi.pipeline.state import (
    AUDIT_WAVE_SOURCE,
    ChapterLoopStateData,
    ChapterStatus,
    ChapterState,
    CheckpointType,
    PipelineState,
    SoftFailTracker,
    retry_key,
)
from shenbi.exceptions import RetryExhaustedError
from shenbi.skill_utils.escalation.check import check_escalation
from shenbi.status import GateStatus, gate_passed

log = get_logger(__name__)


@dataclass
class ChapterStep:
    """One step in the per-chapter sequence (spec section 6.1).

    Attributes:
        step_num: 1-based step number for logging.
        skill: Skill name dispatched (``shenbi-*``) or pipeline-internal
            identifier (``pipeline-*`` -- not dispatched, just advanced).
        name: Human-readable label.
        step_type: Step category: ``core`` (LLM dispatch), ``audit`` (LLM audit),
            ``context`` (context assembly), ``checkpoint`` (deterministic checkpoint).
        conditional: If True, the step is gated by ``_should_run_step`` and
            only executes when its specific condition is met.
        checkpoint: Checkpoint type raised after this step succeeds, or None.
        uses_staging: If True, the dispatched skill writes to ``staging/``
            and G4 validates the staging copy (spec section 2.7).
        calls_context_assembly: If True, run :func:`assemble_context` before
            dispatching this step (materializes ``context/chapter-N-context.md``).
        is_audit: If True, this step is part of the audit core circle.
        output_path: Expected output file relative to project dir (with N
            placeholders for chapter number). Used for G4 validation. Empty
            string means no single file (G4 validates generically).
    """

    step_num: int
    skill: str
    name: str
    step_type: str = "core"
    conditional: bool = False
    checkpoint: CheckpointType | None = None
    uses_staging: bool = False
    calls_context_assembly: bool = False
    is_audit: bool = False
    output_path: str = ""
    settles_state: bool = False  # spec #87 T4
    emits_resonance: bool = False
    is_revision: bool = False


# Restructured CHAPTER_STEPS: 15 core steps (shrunk from 20 per Plan 18 Task 5;
# snapshot step removed per spec #26 path 3 — differential snapshot
# subsystem dead-wired, rollback served by shenbi-snapshot-manage skill).
# Deprecated skills removed: foreshadowing-plant, foreshadowing-track,
#   foreshadowing-recall (context-composing remains user-routable, spec #59 T1.4).
# Merged: 3 foreshadowing skills → shenbi-foreshadowing-lifecycle (MERGE-1).
# Merged: 7 serial core-circle auditors → domain-grouped calls (MERGE-2).
# Added: 4 deterministic steps (volume-align, context-prepare, post-draft-extract,
#   linguistic-drift-check).
# Conditional steps (intent-management, drift-guidance, snapshot-manage) were
# removed with CONDITIONAL_STEPS (C37 F315: dead table, zero consumers).
# NOTE: escalation-review is NOT a CHAPTER_STEPS entry — it is dispatched
#   reactively by revision_router.dispatch_escalation (Spec 5).

#: 熔断重派映射：pipeline- 步源的 escalation，其 reject 反馈/重派目标应落
#: 映射的 LLM 步键（pipeline- 步从不消费 retry_feedback——束5 2026-11-06
#: 裁决 #13 实证：scene-split 熔断的 reject 反馈写进 ch{N}-pipeline-scene-split
#: 死键，重派的 drafting 拿不到人审全清单）。与 scene-split 熔断写点（本文件
#: _run_chapter_step）同键；cli 审查路由消费（cmd_review）。
ESCALATION_PIPELINE_TARGET: dict[str, str] = {
    "pipeline-scene-split": "shenbi-chapter-drafting",
}
CHAPTER_STEPS: list[ChapterStep] = [
    # Step 1: Volume alignment (deterministic, pre-planning)
    ChapterStep(
        1,
        "pipeline-volume-align",
        "volume-align",
        step_type="checkpoint",
    ),
    # Step 2: Chapter planning (LLM)
    # C30 T1602/F358: NO context assembly here — the plan does not exist
    # yet; assembly moved to step-3's first entry (plan-existence guarded).
    ChapterStep(
        2,
        "shenbi-chapter-planning",
        "chapter-planning",
        step_type="core",
        checkpoint=CheckpointType.CHAPTER_MEMO,
        uses_staging=True,
        output_path="plans/chapter-N-plan.md",
    ),
    # Step 3: Context prepare (deterministic context-assemble)
    ChapterStep(
        3,
        "pipeline-context-prepare",
        "context-prepare",
        step_type="context",
        calls_context_assembly=True,
        uses_staging=True,
    ),
    # Step 4: Chapter drafting (LLM, spec #72 scene-cluster bundle)
    # Bundle product = staging/chapter-{N}-bundle.md (CH/SCENE markers); the
    # split step below owns promotion to chapters/chapter-{N,N+1}.md, so this
    # step carries NO md output_path (suffix routing must not feed the bundle
    # to G4.cd) and validates its staging decisions sidecars only.
    ChapterStep(
        4,
        "shenbi-chapter-drafting",
        "chapter-drafting",
        step_type="core",
        uses_staging=True,
    ),
    # Step 5: Scene split + promotion (deterministic, spec #72)
    # Consumes the staging bundle → chapters/chapter-{N,N+1}.md (CH markers
    # stripped, SCENE markers durable) + decisions promotion + per-chapter
    # G4.cd terminal validation (manifest records BOTH chapters).
    ChapterStep(
        5,
        "pipeline-scene-split",
        "scene-split",
        step_type="checkpoint",
    ),
    # Step 6: Post-draft extract (deterministic)
    ChapterStep(
        6,
        "pipeline-post-draft-extract",
        "post-draft-extract",
        step_type="checkpoint",
    ),
    # Step 6: Linguistic drift check (deterministic)
    ChapterStep(
        7,
        "pipeline-linguistic-drift-check",
        "linguistic-drift-check",
        step_type="checkpoint",
    ),
    # Step 7: Foreshadowing lifecycle (LLM, MERGE-1 -- single call for recall+track+plant)
    ChapterStep(
        8,
        "shenbi-foreshadowing-lifecycle",
        "foreshadowing-lifecycle",
        step_type="core",
        output_path="truth/pending_hooks.md",
        uses_staging=True,
    ),
    # Step 8: State settling (LLM, runs parallel to Step 7)
    ChapterStep(
        9,
        "shenbi-state-settling",
        "state-settling",
        step_type="core",
        uses_staging=True,
        settles_state=True,
    ),
    # Step 9-14: Grouped audits (LLM, MERGE-2 -- dispatch as parallel waves
    # via the existing parallel_dispatch.py, preserving the two-wave model)
    ChapterStep(
        10,
        "shenbi-review-group-factual",
        "audit:factual",
        step_type="audit",
        is_audit=True,
    ),
    ChapterStep(
        11,
        "shenbi-review-group-character",
        "audit:character",
        step_type="audit",
        is_audit=True,
    ),
    ChapterStep(
        12,
        "shenbi-review-group-craft",
        "audit:craft",
        step_type="audit",
        is_audit=True,
    ),
    ChapterStep(
        13,
        "shenbi-review-group-plan",
        "audit:plan",
        step_type="audit",
        is_audit=True,
    ),
    ChapterStep(
        14,
        "shenbi-review-resonance",
        "review-resonance",
        step_type="audit",
        is_audit=True,
        emits_resonance=True,
    ),
    ChapterStep(
        15,
        "shenbi-review-sensitivity",
        "audit:sensitivity",
        step_type="audit",
        is_audit=True,
    ),
    # Step 15: Chapter revision (LLM, conditional on audit findings)
    ChapterStep(
        16,
        "shenbi-chapter-revision",
        "revision",
        step_type="core",
        conditional=True,
        output_path="chapters/chapter-N.md",
        is_revision=True,
    ),
]

#: #51 (probe21 adjudication #009): LLM steps that DERIVE their output from
#: the chapter draft. Their dispatch is precheck-gated on the draft existing —
#: see the ghost-chain guard in run_chapter_step.
_DRAFT_CONSUMING_SKILLS = frozenset(
    {"shenbi-foreshadowing-lifecycle", "shenbi-state-settling", "shenbi-chapter-revision"}
)

# ---------------------------------------------------------------------------
# Step-table versioning (C30 R2, F797): old-generation steps_done entries
# migrate on resume so a stale step name never silently misaligns the
# step_index semantics across table generations.
# bump rule: ANY rename/reorder of CHAPTER_STEPS bumps PIPELINE_STEPS_VERSION
# and adds a migration table entry (old -> new; merged-away names map to
# nothing and are dropped so the successor step re-runs). The version number
# is a pin anchor for the snapshot test; migration itself is content-driven
# (idempotent), so the runtime path does not read the number.
PIPELINE_STEPS_VERSION = 3

# spec #72 (generation 3): inserted pipeline-scene-split after chapter-drafting
# and renumbered successors 6-16. Pure INSERTION — no renames, so generation 3
# carries no name mappings; steps_done is name-keyed so resume is safe.

STEP_NAME_MIGRATIONS: dict[int, dict[str, str | None]] = {
    1: {
        # MERGE-1: three foreshadowing skills -> one lifecycle skill
        "shenbi-foreshadowing-plant": "shenbi-foreshadowing-lifecycle",
        "shenbi-foreshadowing-track": "shenbi-foreshadowing-lifecycle",
        "shenbi-foreshadowing-recall": "shenbi-foreshadowing-lifecycle",
        # context assembly merged into one deterministic step (spec #67)
        "pipeline-context-assemble": "pipeline-context-prepare",
        "shenbi-context-composing": "pipeline-context-prepare",
        # MERGE-2: serial auditors folded into review-group-* — no 1:1
        # successor, drop so the audit groups re-run. EXCEPT character:
        # group-character is a verbatim continuation of the old character
        # audit domain, so done-ness carries over (do NOT re-run).
        "shenbi-review-anti-ai": None,
        "shenbi-review-continuity": None,
        "shenbi-review-foreshadowing": None,
        "shenbi-review-memo-compliance": None,
        "shenbi-review-pacing": None,
        "shenbi-review-pov": None,
        "shenbi-review-character": "shenbi-review-group-character",
    },
}


def migrate_steps_done(steps: list[str]) -> tuple[list[str], bool]:
    """Migrate old-generation step names through every migration table.

    Returns ``(migrated_steps, changed)``. Idempotent: names already in the
    current generation pass through untouched.
    """
    current = {s.skill for s in CHAPTER_STEPS}
    lookup: dict[str, str | None] = {}
    for table in STEP_NAME_MIGRATIONS.values():
        lookup.update(table)
    migrated: list[str] = []
    changed = False
    for name in steps:
        if name in current:
            migrated.append(name)
            continue
        if name not in lookup:
            migrated.append(name)  # unknown name (not ours to rewrite)
            continue
        target = lookup[name]
        if target is None:
            changed = True
            continue  # merged away: drop so the successor re-runs
        if target not in migrated:
            migrated.append(target)
        changed = True
    return migrated, changed


def committed_chapter_anchor(project_dir: Path) -> int:
    """Highest chapter number with a COMMITTED chapter product (C30 R2, F371).

    Only exact ``chapter-N.md`` files count — snapshot/label copies
    (``chapter-N-emergency.md`` etc.) are not committed products.
    """
    chapters_dir = project_dir / "chapters"
    if not chapters_dir.is_dir():
        return 0
    anchor = 0
    for path in chapters_dir.iterdir():
        match = re.fullmatch(r"chapter-(\d+)\.md", path.name)
        if match:
            anchor = max(anchor, int(match.group(1)))
    return anchor


def _wave_owed_paths(task: ReviewTask, chapter: int, wave_chapters: list[int]) -> list[str]:
    """Products one dispatch of *task* owes the wave (spec #72 T9).

    A bundle skill writes its follower reports only when the bundle has a
    follower; otherwise it owes the chapter's own reports only.
    """
    if chapter + 1 in wave_chapters:
        return list(task.all_output_paths())
    return chapter_output_paths(chapter, task.skill)


def audit_products_complete(project_dir: Path, paths: list[str]) -> bool:
    """True when every audit product in *paths* is on disk and valid.

    One judgement for three consumers: the audit wave's completion filter
    (``_filter_completed_audit_tasks``, also behind the wave's read
    pre-check) and the boundary circle's re-dispatch check in
    ``audit_layer.run_audit_layer``. A product is invalid when it is no
    product at all (``_audit_product_valid``: unreadable, a report under the
    generic gate's floor, a mis-shaped JSON input); when the integrity journal
    holds a FAIL finding for it that still reproduces; or when its verdict
    line carries a starvation marker.
    """
    from shenbi.pipeline.llm_output_integrity import check_audit_starve_verdict

    files = [project_dir / p for p in paths]
    if not all(p.exists() for p in files):
        return False
    # Judged over every product before anything else, without stopping at the
    # first invalid one: each damaged product is read once and logs its own
    # warning, so one judgement names them all.
    validity = [_audit_product_valid(p) for p in files]
    if not all(validity):
        return False
    if _fail_findings_for_reports(paths, project_dir):
        return False
    return not any(check_audit_starve_verdict(p) for p in files)


def _audit_product_valid(path: Path) -> bool:
    """Whether the audit product at *path* is something its reader can read.

    The completion judge runs this over every product first. A product that
    cannot be read as text is judged here and never reaches the journal
    revalidation or the starve re-check, which both read it again. A markdown
    report under the generic gate's floor (``GENERIC_MIN_MD_CHARS``, behind
    ``G4.gen.too_short``) is no report: the gate fails it, so completion
    cannot accept it. A JSON product must be JSON; the pattern classification
    input must moreover be a classification its accumulation can write
    (``is_classification_payload``, the rule the accumulation reads under).
    """
    from shenbi.pipeline.helper_injection import PATTERN_INPUT_STEM, is_classification_payload

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("audit_product_unreadable", path=str(path), error=str(exc))
        return False
    if path.suffix == ".md" and len(text.strip()) < GENERIC_MIN_MD_CHARS:
        log.warning("audit_product_too_short", path=str(path), chars=len(text.strip()))
        return False
    if path.suffix == ".json":
        try:
            payload = json.loads(text)
        except ValueError:
            log.warning("audit_product_invalid_json", path=str(path))
            return False
        if path.name.startswith(PATTERN_INPUT_STEM) and not is_classification_payload(payload):
            log.warning("audit_product_misshapen", path=str(path))
            return False
    return True


# Where a core audit stands on the corrective re-dispatch its report owes after
# failing G4 in the audit wave: ``owed`` until that re-dispatch is judged,
# ``spent`` once it failed again and the wave escalated, ``accepted`` once a
# human approved that escalation and took the failing report as it stands
# (spec #12 — the disposition's third exit; a re-judgement discloses the
# accepted FAIL, holds nothing and moves the cursor past the wave), and
# ``edited`` once a modify handed the report back — the human's edit is judged
# where it stands, and no dispatch rides over it until that judgement. The wave
# records the phase, per chapter, under ``audit_results["g4_redispatch_<phase>"]``
# as a list of skill names (the shape ``cascade_skipped`` uses). Durable like
# the rest of the chapter state; unlike the retry counters it survives an
# escalation.
_G4Redispatch = Literal["owed", "spent", "accepted", "edited"]
_G4_REDISPATCH_PHASES: tuple[_G4Redispatch, ...] = get_args(_G4Redispatch)


def _g4_redispatch_phase(state: PipelineState, chapter: int, skill: str) -> _G4Redispatch | None:
    """A core audit's gate-corrective re-dispatch phase for *chapter*, or None.

    The one judgement of whether an audit owes a re-dispatch its products
    cannot show: the completion filter and the wave's read pre-check both ask
    here. Only ``owed`` keeps a task — the report on disk failed the gate and
    owes its corrective re-dispatch. An ``accepted`` audit is dispatched no
    more whatever its products say (its failing report was taken as it
    stands, spec #12), and an ``edited`` one is held off dispatch for the
    wave's judgement of the human's edit.
    """
    cs = state.chapter_loop.chapter_states.get(str(chapter))
    results = cs.audit_results if cs is not None else {}
    return next(
        (p for p in _G4_REDISPATCH_PHASES if skill in (results.get(f"g4_redispatch_{p}") or [])),
        None,
    )


def _mark_g4_redispatch(
    state: PipelineState, chapter: int, skill: str, phase: _G4Redispatch | None
) -> None:
    """Move the core audit to *phase*; None clears it."""
    results = _get_chapter_state(state, chapter).audit_results
    for name in _G4_REDISPATCH_PHASES:
        key = f"g4_redispatch_{name}"
        skills = [s for s in (results.get(key) or []) if s != skill]
        if name == phase:
            skills.append(skill)
        if skills:
            results[key] = skills
        else:
            results.pop(key, None)


def _filter_completed_audit_tasks(
    tasks: list[ReviewTask],
    project_dir: Path,
    wave_chapters: list[int] | None = None,
    state: PipelineState | None = None,
) -> list[ReviewTask]:
    """C30 F377 + spec #109 T5: drop audit tasks whose owed outputs all exist AND are valid.

    Owed outputs are the products the task's bundle owes (``_wave_owed_paths``).
    The full declared set carries the follower-chapter paths of a grouped
    contract, which a singleton wave never lands: judged by those, every task
    of a singleton wave went back to dispatch on each re-entry. *wave_chapters*
    defaults to the task's bundle read from the project; a task carrying no
    leader chapter cannot be judged and is kept.

    Existence alone marked starved/invalid follower products complete — the
    resume path never re-dispatched them (147/588 vol1 evidence). Validity =
    a product that is no product (unreadable, a report under the generic
    gate's floor, a mis-shaped JSON input — ``_audit_product_valid``) OR
    journal-derived FAIL findings (revalidated) OR a fresh starve-verdict
    re-check of the on-disk file (the journal may be absent/torn after a
    crash — the re-check is the deterministic bottom line).

    Given *state*, a core audit that owes its gate-corrective re-dispatch is
    kept whatever its products say: the report on disk is the one that failed
    (``_g4_redispatch_phase``). One the human accepted is dropped whatever its
    products say too — the failing report on disk was taken as it stands and
    no dispatch replaces it (spec #12); the wave's G4 loop judges it and
    discloses the accepted FAIL. One a modify marked edited is dropped as
    well: the human's edit on disk is what the next G4 judgement reads, and
    no dispatch overwrites it before that judgement.
    """
    from shenbi.pipeline.parallel_dispatch import task_path_context

    out: list[ReviewTask] = []
    for t in tasks:
        context = task_path_context(t)
        if context is None or context.chapter is None:
            out.append(t)
            continue
        chapter = context.chapter
        if state is not None:
            phase = _g4_redispatch_phase(state, chapter, t.skill)
            if phase == "owed":
                out.append(t)  # the report on disk failed the gate: one corrective re-dispatch
                continue
            if phase in ("accepted", "edited"):
                continue  # taken or edited by the human: judged where it stands, never replaced
        bundle = (
            wave_chapters if wave_chapters is not None else bundle_chapters(project_dir, chapter)
        )
        if not audit_products_complete(project_dir, _wave_owed_paths(t, chapter, bundle)):
            out.append(t)  # missing or invalid product → re-dispatch with full inputs
    return out


def _wave_dispatches_skill(
    project_dir: Path,
    skill: str,
    chapter: int,
    wave_chapters: list[int],
    state: PipelineState | None = None,
) -> bool:
    """Whether an audit wave entered at *chapter* dispatches *skill*.

    The completion filter judged by skill name. The wave builds one task per
    skill from the skill's declared report paths led by its convention path;
    the filter is asked about that task. *state* lets the filter see a core
    audit that owes its gate-corrective re-dispatch.
    """
    from shenbi.pipeline.audit_layer import audit_report_paths, audit_suffix
    from shenbi.pipeline.parallel_dispatch import ReviewTask

    task = ReviewTask(
        skill=skill,
        project_dir=project_dir,
        prompt="",
        output_path=f"audits/chapter-{chapter}-{audit_suffix(skill)}.md",
        output_paths=audit_report_paths(chapter, skill),
    )
    return bool(_filter_completed_audit_tasks([task], project_dir, wave_chapters, state))


def _record_drift_warnings(state: PipelineState, project_dir: Path, n: int) -> bool:
    """Chapter-close drift sensors: WARN rows into ``truth/audit_drift.md``, then the cold-run breaker.

    Runs once per chapter at the audit-wave close. The rows are append-only
    (structurally excluded from count_drift_alerts) and WARN-only, with one
    exception: five adjacent cold chapters raise an ESCALATION checkpoint.
    Returns True when that checkpoint was raised.
    """
    from shenbi.text.recall_weight import (
        emotion_band_warnings as _ebw,
        escalation_action as _esc,
        recall_warnings as _rw,
    )
    from shenbi.text.style_fingerprint import fingerprints as _fp

    try:
        for _row in _fp(project_dir, n):
            _append_style_warn(project_dir, _row)
    except Exception as _exc:
        log.warning("style_fingerprint_skipped", chapter=n, err=repr(_exc))
    try:
        for _row in _rw(project_dir, n) + _ebw(project_dir, n):
            _append_style_warn(project_dir, _row)
        # A checkpoint raised earlier in this close (the resonance hard gate
        # awaiting adjudication) keeps its place: the breaker does not
        # overwrite it.
        if _esc(project_dir, n) == "CHECKPOINT" and not is_at_checkpoint(state):
            set_checkpoint(
                state,
                CheckpointType.ESCALATION,
                chapter=n,
                context=(
                    f"spec #78 circuit breaker: 5 adjacent cold chapters at n {n} "
                    "(emotion-band family) — manual review required"
                ),
            )
            return True
    except Exception as _exc:
        log.warning("recall_weight_skipped", chapter=n, err=repr(_exc))
    return False


def _append_style_warn(project_dir: Path, row: str) -> None:
    """Append one style-warn row to truth/audit_drift.md.

    _append_audit precedent (compute_drift): per-path truth flock +
    locked_transact — the write itself lives in the allowlisted
    safe_write machinery, not a bare open() here.
    """
    from shenbi.pipeline.truth_io import truth_file_flock
    from shenbi.safe_write import locked_transact

    target = project_dir / "truth" / "audit_drift.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    with truth_file_flock(target):
        locked_transact(target, lambda raw: (raw or "") + f"- {row}\n")


def _wave_savepoint(
    state: PipelineState,
    project_dir: Path,
    chapter: int,
    wave_chapters: list[int] | None = None,
) -> Callable[[list[ReviewTask]], Callable[[int, DispatchResult], None]]:
    """C30 F377: return an ``on_task_complete`` closure for an audit wave.

    Persists the finished skill in ``audit_results["wave_completed"]`` and
    saves state after each completion — a crash loses at most the in-flight
    skill, not the whole wave. spec #72 T9: ``wave_chapters`` records BOTH
    bundle chapters (default: single [chapter]).
    """
    chapters = wave_chapters or [chapter]

    def _factory(tasks: list[ReviewTask]) -> Callable[[int, DispatchResult], None]:
        def _on_complete(idx: int, result: DispatchResult) -> None:
            skill = tasks[idx].skill
            # spec #72 T9: cluster savepoint — the wave covered BOTH bundle
            # chapters; a missing N+1 entry is a cascade blind spot.
            for n in chapters:
                cs = state.chapter_loop.chapter_states.get(str(n))
                done: list[str] = list(cs.audit_results.get("wave_completed") or []) if cs else []
                if skill not in done:
                    done.append(skill)
                    # List form (not joined string): crash forensics read exact
                    # membership without substring-collision ambiguity.
                    state.add_audit_result(n, "wave_completed", done)
            _save_state_locked(project_dir, state)
            log.info(
                "parallel_wave_savepoint", chapter=chapter, chapters=wave_chapters, skill=skill
            )

        return _on_complete

    return _factory


def _step_output_exists(project_dir: Path, step: ChapterStep, chapter: int) -> bool:
    """C30 F1112: verify a dispatched step's declared output exists.

    Steps without a declared output_path (audits via aggregate, parallel
    pairs) are not guarded here — their completion is tracked by their own
    post-checks. Staging steps are checked in staging/.
    """
    from shenbi.pipeline.checkpoint import STAGING_DIR

    if step.settles_state:
        truth_dir = project_dir / STAGING_DIR / "truth"
        return truth_dir.is_dir() and any(truth_dir.glob("*.md"))
    if not step.output_path:
        return True
    resolved = resolve_chapter_path(step.output_path, chapter)
    if step.uses_staging:
        resolved = f"{STAGING_DIR}/{resolved}"
    return (project_dir / resolved).exists()


def _clamp_resume_cursor(  # pyright: ignore[reportUnusedFunction] -- called from cli.py:cmd_resume (local import; pyright false positive)
    cl: ChapterLoopStateData, project_dir: Path
) -> None:
    """Clamp a runaway resume cursor to the committed-product anchor (F371).

    Fires only when the cursor is MORE than one chapter past the last
    committed product AND the current chapter has zero recorded progress —
    a mid-chapter revision interrupt (progress recorded) is legitimate and
    must not be touched.
    """
    anchor = committed_chapter_anchor(project_dir)
    if cl.current_chapter <= anchor + 1:
        return
    cs = cl.chapter_states.get(str(cl.current_chapter))
    if cs is not None and cs.steps_done:
        return
    old = cl.current_chapter
    cl.current_chapter = anchor + 1
    cl.step_index = 0
    # Keep the current_step/step_index invariant (see run_chapter_step):
    # a stale skill name from the runaway chapter would misreport the
    # resumed position in logs and crash-recovery healing.
    cl.current_step = CHAPTER_STEPS[0].skill
    log.warning(
        "resume_cursor_clamped",
        old_chapter=old,
        new_chapter=cl.current_chapter,
        committed_anchor=anchor,
    )


# NOTE: escalation-review is intentionally ABSENT -- it is dispatched
# reactively from revision_router.dispatch_escalation (Spec 5), NOT from here.

# 0-based index of the first core-circle audit step (for parallel dispatch trigger).
_FIRST_AUDIT_IDX = min(i for i, s in enumerate(CHAPTER_STEPS) if s.is_audit)

# 0-based index of the last core-circle audit step (for genre-circle trigger).
_LAST_AUDIT_IDX = max(i for i, s in enumerate(CHAPTER_STEPS) if s.is_audit)


# ---------------------------------------------------------------------------
# Audit Cascading (Spec 8 Fix 8)
# ---------------------------------------------------------------------------

# The fixed audit steps of CHAPTER_STEPS are never cascade-skipped: the four
# review groups absorbed the pre-merge core circle (continuity, character,
# world-rules, pacing, memo-compliance, ...), sensitivity is a core-circle
# dimension of its own, and resonance is the scoring input. Only
# CASCADABLE_AUDITS cascade — the genre-circle dimensions. There is no
# "confidence >90%" signal available; instead we use an N=3 chapter streak
# with zero HARD failures as the cascade trigger.

CORE_AUDITS = ["group-factual", "group-character", "group-craft", "group-plan", "sensitivity"]

ALWAYS_RUN = {"resonance"}

#: The audits whose report owes one corrective re-dispatch when it fails G4 in
#: the audit wave (short names, as ``_audit_short_name`` gives them). Every
#: other audit's gate verdict is disclosed only.
G4_REDISPATCH_AUDITS = frozenset(CORE_AUDITS) | ALWAYS_RUN

#: Only the genre-activated dimensions cascade (F341, spec #27 T5): they have
#: producers and history entries, and the table is exactly the genre
#: activation matrix. The wave asks about the fixed steps and the active genre
#: audits and nothing else, so a name here that the wave never dispatches only
#: serves to cascade-skip a stale config silently instead of warning (the
#: pre-MERGE-2 single-skill names dialogue/motivation/foreshadowing/pov/
#: anti-ai/texture/reader-pull sat here).
CASCADABLE_AUDITS = [
    "era",
    "fanfic",
    "highpoint",
]

CASCADE_STREAK_LENGTH = 3  # N=3

#: Re-verification gap (probe session 2026-09-29): a cascade skip appends no
#: new audit history, so the trailing-3-passes streak FROZE after its first
#: trigger and the audit went permanently blind (probe: four review groups +
#: sensitivity skipped from ch4 to ch15 with zero evidence left for G7).
#: After this many chapters past the streak's newest record the audit RUNS
#: once to refresh the evidence.
CASCADE_REVERIFY_GAP = 5

# spec #105 T1b: heading/bracket 词组自 contracts.severity 单源组合（FAIL 为
# GateStatus 渗漏非 severity 词表——本地字面量合法；两处词组展开后与原正则逐字符一致）。
_BLOCKING_MARKER_RE = re.compile(
    r"(?:^#{0,3}\s*##?\s*(?:" + "|".join((*ROUTING_TIERS, "FAIL")) + r")\b)"
    r"|(?:\|\s*\*\*BLOCKING\*\*)"
    # fixcheck ch1: bracketed template labels (enums form + legacy [ERROR]
    # hard tier) must count toward per-skill hard_failures — the cascade
    # streak logic and wave retry budget both consume this marker.
    # F-5 (probe22): a zero-declaration line (``- [BLOCKING] 无``) is the
    # report saying it has NO findings — end-anchored negation tail.
    r"|(?:^\s*-\s*\[(?:" + "|".join((*ROUTING_TIERS, *ROUTING_HARD_TIER_ALIASES)) + r")\]"
    rf"{NEGATION_PAYLOAD_TAIL})",
    re.M,
)


def should_skip_audit(
    skill: str,
    audit_history: list[dict[str, Any]],
    current_chapter: int | None = None,
) -> bool:
    """N-chapter-streak cascade heuristic (Spec 8 Fix 8).

    Skip `skill` only when ALL of the following hold:
      1. `skill` is in CASCADABLE_AUDITS (core audits and ALWAYS_RUN audits run).
      2. We have at least N=3 chapters of history for `skill`.
      3. Each of the trailing N=3 entries for `skill` passed with zero HARD
         failures.
      4. The streak is FRESH: when ``current_chapter`` is given, the newest
         record is no more than :data:`CASCADE_REVERIFY_GAP` chapters back —
         a stale streak (probe: frozen at ch3 forever) forces one real run.

    Args:
        skill: audit skill short-name (e.g. "era", "group-factual").
        audit_history: flat per-skill records from _get_audit_history,
            most-recent-last: {"skill": str, "chapter": int, "passed": bool,
            "hard_failures": int}.
        current_chapter: the chapter about to be audited; None skips the
            freshness check (legacy callers).

    Returns:
        True if the audit may be cascade-skipped this chapter.
    """
    # Core audits and always-run audits are never cascade-skipped.
    if skill in CORE_AUDITS or skill in ALWAYS_RUN:
        return False
    if skill not in CASCADABLE_AUDITS:
        # Unknown skill → run normally. Said out loud: a name in none of the
        # three tables is how a stale table hides a live audit (the pre-merge
        # names sat in CORE_AUDITS while the live groups were skipped).
        log.warning("audit_cascade_unknown_skill", skill=skill)
        return False

    # History is the flat per-chapter records produced by _get_audit_history
    # ({skill, chapter, passed, hard_failures}) — filter to this skill
    # (F726/spec #27 T5: the old per-chapter-map expectation never matched
    # the writer's shape, making the cascade permanently False).
    recent = [r for r in audit_history if r.get("skill") == skill][-CASCADE_STREAK_LENGTH:]
    if len(recent) < CASCADE_STREAK_LENGTH:
        return False
    recent_chapters = {r.get("chapter") for r in recent}
    if len(recent_chapters) < CASCADE_STREAK_LENGTH:
        return False  # streak must span N distinct chapters

    for result in recent:
        if not result.get("passed", False):
            return False  # Did not pass → break streak
        if result.get("hard_failures", 0) > 0:
            return False  # Any HARD failure → break streak
        if result.get("valid") is False:
            return False  # spec #109 T4b: invalid product → break streak

    # Staleness guard: skipped audits append no history, so an old streak
    # would otherwise satisfy the skip condition forever. Force a real run
    # once the newest evidence is older than the re-verification gap.
    if current_chapter is not None:
        newest = max((c for c in recent_chapters if isinstance(c, int)), default=None)
        if newest is not None and current_chapter - newest > CASCADE_REVERIFY_GAP:
            return False

    return True  # N=3 streak of zero-HARD-failure passes → cascade-skip


def chapter_sort_key(name_or_num: str | Path) -> tuple[int, str]:
    """Numeric sort key for chapter identifiers (C29 R3, F326).

    Accepts `"10"`, `"chapter-10.md"`, or a Path to one; non-numeric names
    sort stably after all numbered chapters. Note: the FIRST digit run is the
    chapter number — a hypothetical "chapter-rev2-10.md" would sort by 2 (no
    such producer exists today).
    """
    s_val = str(name_or_num)
    m = re.search(r"(\d+)", s_val)
    return (int(m.group(1)), s_val) if m else (10**9, s_val)


def _get_audit_history(state: PipelineState, current_chapter: int) -> list[dict[str, Any]]:
    """Extract audit results from previous chapters in pipeline state.

    Returns list of dicts with keys: skill, chapter, passed, hard_failures,
    issues for all audit results from chapters < current_chapter.
    The returned list is most-recent-last (sorted by chapter number).
    """
    results: list[dict[str, Any]] = []
    for ch_num, ch_state in sorted(
        state.chapter_loop.chapter_states.items(), key=lambda kv: chapter_sort_key(kv[0])
    ):
        ch_num_int = int(ch_num)
        if ch_num_int >= current_chapter:
            continue
        for audit_key, audit_result in ch_state.audit_results.items():
            if isinstance(audit_result, dict):
                results.append(
                    {
                        "skill": audit_key,
                        "chapter": ch_num_int,
                        "passed": audit_result.get("passed", False),
                        "hard_failures": audit_result.get("hard_failures", 0),
                        "issues": audit_result.get("issues", []),
                        "valid": audit_result.get("valid", True),
                    }
                )
    return results


def _audit_short_name(skill_name: str) -> str:
    """Map full skill name to short audit dimension name.

    Examples:
        "shenbi-review-anti-ai" -> "anti-ai"
        "shenbi-review-continuity" -> "continuity"
        "shenbi-review-dialogue" -> "dialogue"
    """
    return skill_name.replace("shenbi-review-", "")


# ---------------------------------------------------------------------------
# G4 Severity Classification (spec §11)
# ---------------------------------------------------------------------------


class G4Severity(StrEnum):
    """Classification of G4 validation failures."""

    HARD = "hard"
    SOFT = "soft"
    WARN = "warn"


G4_CHECK_MAP: dict[str, G4Severity] = {
    "transition": G4Severity.SOFT,
    "fatigue": G4Severity.SOFT,
    # spec #88 T3: 24 个显式 HARD 键与未匹配默认 HARD（见 _classify_g4_failures
    # 尾部）行为等价——全部删除；3 个 checks-only 键（cd.chapter_end_hook/
    # cp.golden/cp.s5_choice）的 severity 由发射点 checks[].s 自带
    # （chapter_drafting:1093、chapter_planning:909/:1000/:1007）——对
    # must_fix 分类是死键，直接删除。
}


def _classify_g4_failures(must_fix: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Partition G4 must_fix into (hard, soft, warn) by exact-id/dot-boundary matching (spec #88 T3)."""
    hard: list[str] = []
    soft: list[str] = []
    warn: list[str] = []
    for item in must_fix:
        matched = False
        cid = check_id(item)
        for key, severity in G4_CHECK_MAP.items():
            if cid == key or cid.startswith(key + "."):
                if severity == G4Severity.HARD:
                    hard.append(item)
                elif severity == G4Severity.SOFT:
                    soft.append(item)
                else:
                    warn.append(item)
                matched = True
                break
        if not matched:
            hard.append(item)  # conservative default
    return hard, soft, warn


# ---------------------------------------------------------------------------
# G4 format examples for enriched retry feedback (Task 6)
# ---------------------------------------------------------------------------


# Canonical complete legal decisions-sidecar example shared by the G4.dec
# schema-shape feedback entries (probe4/5: `missing`/`extra_forbidden`
# dominated the genre-config must_fix list but only hit the generic
# fallback line; `literal_error` listed enums without a filled-in example).
# Kept schema-valid by tests/unit/pipeline/test_g4_feedback.py
# (test_dec_example_json_is_schema_valid).
_DEC_SIDECAR_EXAMPLE = (
    "{\n"
    '  "$schema": "shenbi-decisions-v1",\n'
    '  "skill": "shenbi-genre-config",\n'
    '  "produced_at": "2026-10-01T00:00:00Z",\n'
    '  "selections": [\n'
    "    {\n"
    '      "target": "genre-config.json:fatigue_words",\n'
    '      "selected": ["禁用词3个", "慎用词5个"],\n'
    '      "basis": "arc_relevance",\n'
    '      "severity": "low",\n'
    '      "omitted": []\n'
    "    }\n"
    "  ],\n"
    '  "adjustments": [\n'
    "    {\n"
    '      "issue_id": "drift_001",\n'
    '      "severity": "medium",\n'
    '      "handling": "compensate_via_pacing",\n'
    '      "rationale": "对白密度偏离基准，经第3章节奏补偿吸收。"\n'
    "    }\n"
    "  ]\n"
    "}"
)

G4_FORMAT_EXAMPLES: dict[str, str] = {
    # spec #105 T4a（audit-T6 首批三键）：EXAMPLES 名册差集盘点见
    # spec-deviations T4（287 名册 id vs 19+3 示例键）——只补有实弹兜底行
    # 证据的族，其余 known-gap 不强补。
    "G4.cp.scene_budget": (
        "场景预算节格式（plan_format v3+ 备忘必含，列表形=真实解析契约\n"
        "``_SCENE_DECL_RE``: `^-[ ]*场景N: <字数>字｜独立型|配对型｜收束钩：…`）：\n"
        "### 场景预算与收束钩（#72 粒度契约）\n"
        "- 场景1: 1850字｜独立型｜收束钩：<一句具体的收束动作/悬念>\n"
        "- 场景2: 1850字｜独立型｜收束钩：<一句具体的收束动作/悬念>\n"
        "- 章尾钩: <章尾悬念句>\n"
        "- 时间锚: <相对表述>\n"
        "- 余额: <N文>\n"
        "- POV: <人物>\n"
        "- 事件: <类型|金额|摘要>\n"
        "- 物象: <物象名|持有链>\n"
        "注意：2-3 场景；独立型须落 [1800,2000]、配对型须落 [900,1400]，"
        "禁 1400-1800 灰带；2 场景章须两独立型（配对型至少两场景成对）；"
        "组合须可贪心打包。缺该块=FAIL（存量旧式备忘无 plan_format v3+ 声明时豁免）。"
    ),
    "G4.av.vocab": (
        "严重度锚定格式：\n"
        "- [BLOCKING] <缺陷描述>\n"
        "- [CRITICAL] <缺陷描述>\n"
        "- [MINOR] <建议>\n"
        "注意：severity 必须是 BLOCKING/CRITICAL/MINOR（大小写不限）；"
        "禁用词表外语（MAJOR/BLOCKER/严重/高）。"
    ),
    "G4.av.dispatch_integrity": (
        "派发完整性 finding 不是审计员的职责：\n"
        "输入缺失（章节/备忘文件不存在）由框架派发前预检拦截并转 escalation；"
        "审计报告中出现「请补齐 `chapters/...` 后重跑」类 BLOCKING 即判报告无效"
        "（框架 bug）。请勿在报告中表达派发/输入问题，只审计正文。"
    ),
    "G4.rr.detail_table": (
        "评分明细表格式：\n"
        "| 维度 | 得分 | 满分 | 置信度 | 证据 | 裁判理由 |\n"
        "|------|------|------|--------|------|----------|\n"
        '| 情感落地 | 25 | 30 | 高 | chapter-N.md L45-52 > "..." | ... |\n'
        "注意：六列必须完整，不可缺列。"
    ),
    "G4.rr.verdict": (
        "校准门判定必须以下列机器围栏块收尾（置于校准门判定小节末尾、"
        "报告末尾 calibration/anchors 两行之前）：\n"
        "```verdict\n"
        "判定: 通过\n"
        "共振: 86/100\n"
        "```\n"
        "（判定取值：通过 / 阻断 / 待人机复核；共振为总分 N/100。"
        "围栏外正文中的判定/分数行不会被框架采纳；"
        "证据引述使用 '> ' 前缀且禁止行首裸三反引号）"
    ),
    "G4.rr.evidence": (
        "证据列每行必须包含文件和行号引用，格式：\n"
        'chapter-N.md L45-52 > "引用原文"\n'
        "至少一行包含 Lnn 或 line nn 格式的行号引用。"
    ),
    "G4.dec.list_type": (
        "decisions sidecar 的 selections[].selected 必须是字符串数组，例如：\n"
        '"selected": ["arc1", "beat_2"]\n'
        "（禁止写成单个字符串；完整形态见 SKILL.md「decisions sidecar 必填字段」的示例 JSON）"
    ),
    "G4.word_count": (
        "章节正文字数不足。口径：正文 total 字符数（去空白、含标点，剥 META 块）；"
        "地板值 = genre-config chapter_word.min。扩写方向：在既有场景内扩"
        "感官细节、对白往返与动作过程，补足缺口（如缺口 233 字 ≈ 1-2 个段落"
        "的密度），不新增场景、不注水重复、不改情节节拍。"
    ),
    "G4.cd.no_hook": (
        "章尾张力缺失。口径：正文末 8 个叙述段（已剥 META/HOOK 块）按合并窗口判定，"
        "窗口总字数 ≥30 即检查，须至少出现一处疑问句（？/?）或张力词"
        "（但/然而/却/不过/还/仍/依然/尚未/未解/不知/等待/没说/没答/瞒/藏）——"
        "微型段落风格下张力拍常落在 <30 字的短段里，不要求单段达标。"
        "修法：不新增场景、不改节拍，把结尾拍改写出一处未解张力"
        "（悬而未答的问题／未说破的隐瞒／未合拢的裂缝），与备忘段2的章尾期待同向。"
    ),
    "G4.ss.matrix_structure": (
        "character_matrix 增量合法形态（只发本章增量，勿复现全档——历史章"
        "增量节与历史交互行由合并层保全）：\n"
        "| 陈砚 | 监工 | 被点方 ↔ 点人方 | 第 2 章 |\n"
        "## 第2章状态增量\n"
        "### 陈砚 ／ 主角\n- Current Location: 灰脊城洗矿棚丙区\n"
        "（交互行按 角色A,角色B 复合键追加，不同角色行共存不替换；增量节"
        "为一个完整 ## 块、子节随块整体提交；主角当前状态只落在本章增量"
        "节内，绝不改写或吸收历史章增量节）"
    ),
    "G4.ss.hooks_structure": (
        "pending_hooks 增量合法形态（colon bullet only，编号与标题照抄 live 原样，"
        "如 `### MH02（星火残梦与那句听不清的话）`）：\n"
        "### MH02（标题照抄 live 该钩标题）\n"
        "- last_reinforced: 第 2 章\n"
        "- 证据: 第 2 章（chapters/chapter-2.md L…）：…\n"
        "（新钩才输出完整 `###` 新区块；lifecycle_state 复合行不发——plant/"
        "resolution 段是 genesis 固定内容；type/trigger_condition/"
        "resolve_condition/depends_on 等稳定行不发；累积字段 证据/notes 重述"
        "完整历史）\n"
        "绝不输出 frontmatter／一级标题（#）／二级标题（##，含「## 总览」"
        "「## 详情」）／母钩总览表行——程序按编号原位合并 colon bullet，"
        "重发脚手架或表行会替换/毁掉 live 基座。"
    ),
    "G4.dec.missing": (
        "decisions sidecar 缺必填字段——selections 条目必填 target / selected / "
        "basis（severity / omitted 有默认值），adjustments 条目必填 issue_id / "
        "severity / handling / rationale。完整合法示例：\n" + _DEC_SIDECAR_EXAMPLE
    ),
    "G4.dec.extra_forbidden": (
        "decisions sidecar 字段闭集之外的自造键一律删除——顶层只允许 $schema / skill / "
        "chapter / produced_at / selections / adjustments / budget；selections[] 条目"
        "只允许 target / selected / basis / severity / omitted / rationale；"
        "adjustments[] 条目只允许 issue_id / severity / handling / rationale。"
        "完整合法示例：\n" + _DEC_SIDECAR_EXAMPLE
    ),
    "G4.dec.literal_error": (
        "decisions sidecar 的枚举字段禁止自造值：\n"
        "selections[].basis 仅限 adjacent_to_target_chapter / arc_relevance / "
        "volume_scope / manual_override；\n"
        "adjustments[].handling 仅限 compensate_via_pacing / explicit_callout / "
        "defer_to_next_chapter / ignore；\n"
        "severity 仅限 low / medium / high。完整合法示例（枚举字段已填真实合法值）：\n"
        + _DEC_SIDECAR_EXAMPLE
    ),
    "G4.dec.value_error": (
        "P2.5 rationale 规则（二选一）：\n"
        "routine 常规取舍 → severity 用 low，禁附 rationale；\n"
        "确需 medium/high 或 manual_override → 必附 ≤100 字 rationale，例如：\n"
        '"severity": "medium", "rationale": "跳过 arc2 因其回收章在第 3 章之后，'
        '本卷范围内无推进点。"'
    ),
    # batch #15 #42 (probe20): families the enricher never covered — an
    # audit-completeness retry ran with only the generic line while the fix
    # was a one-line verdict relabel (#43 pairing: the label must be 判定,
    # which VERDICT_MARKERS and verdict_fence's legacy patterns both adopt).
    "G4.ac.no_verdict": (
        "审计文件缺少判定标记。报告必须携带明确的判定行：\n"
        "**判定**: 通过 / 有瑕疵 / 不通过\n"
        "（标签用「判定」，不用「结果」——围栏/完整性检查按 判定/结论/verdict/"
        "通过/阻断/PASS/BLOCK 采纳；有瑕疵前先给一句可操作的修复指向）"
    ),
    "G4.ac.too_short": (
        "审计文件字节过短（疑似中途截断的存根）。重发完整审计：证据逐条"
        '带文件+行号引用（chapter-N.md L45-52 > "引用原文"），判定行收尾。'
    ),
    "G4.ac.aborted_stub": (
        "审计文件只有执行前言、没有结果。重发完整审计：逐维度证据 + 判定行"
        "（**判定**: 通过 / 有瑕疵 / 不通过）收尾。"
    ),
    "G4.rev.adjustment_N_thin_rationale": (
        "adjustments[].rationale 过薄（<20 字）。rationale 必须说清：发现了"
        "什么问题、为何这样修、修向哪个验收面，例如：\n"
        '"rationale": "第2章结尾张力拍缺未解悬置，按备忘段2期待改写为灯座'
        '刻痕被察觉而未说破，修复 G4.cd.no_hook 且不新增场景。"'
    ),
    "G4.ys.raw_year": (
        "输出含裸绝对年数。绝对年数唯一登记处 = world/story_bible.md 的"
        "「世界史时间线」表；本文件涉及年代只写锚名（照抄该表第一列）或"
        "相对表述（如「净场之后」），删除全部「X 年/年前/年来」形态。"
    ),
    "G4.ys.outline_projection": (
        "卷纲/节奏文件中的年代投影改写为锚名+相对序（如「黑脊矿难锚之后"
        "第 2 卷」），不写裸年数；确需跨卷时间跨度时引锚名差值表述。"
    ),
    "G4.rev.empty_adjustments_no_skip": (
        "adjustments 为空时，selections 必须显式记录 no-op/跳过及其依据"
        "（target + selected=[] + basis 说明为何本章无需修订）——空 adjustments "
        "而无说明 = 修订未执行。"
    ),
}


def _check_escape_hatch_drift(
    state: PipelineState, project_dir: Path | str, chapter: int | None
) -> bool:
    """Spec #81 §3: post-dispatch escape-hatch drift check (the O-3 fix).

    Three consecutive misses of the same (path, fields) key is drift, not
    an accident — surface it as an ESCALATION checkpoint for human repair.
    ZERO-CHARGE semantics: contract drift is not a dispatch failure, so no
    retry counter is touched (never routed through _handle_failure; the
    G4 precedent's pre-charge-then-budget_pre_consumed pattern is
    deliberately NOT copied). Artifacts: write-audit.jsonl + a GATE_FAIL
    trace event via record_audit_outcome's form — NEVER gate-markers/
    (G6 filename-mismatch incident class). Fail-safe on read.
    """
    try:
        from shenbi.observability.escape import escape_hatch_drift_check

        drift = escape_hatch_drift_check(Path(project_dir))
        if not drift:
            return False
        violations = tuple(f"escape_hatch_drift: {d['key']} streak={d['streak']}" for d in drift)
        try:
            from shenbi.audit import AuditResult  # spec #87 T5: public re-export
            from shenbi.audit.record import record_audit_outcome

            record_audit_outcome(
                Path(project_dir),
                "escape-hatch",
                AuditResult(
                    skill="escape-hatch",
                    violations=violations,
                    drift=(),
                    checked_files=(),
                ),
            )
        except Exception:
            log.warning("escape_hatch_drift_audit_record_failed", exc_info=True)
        set_checkpoint(
            state,
            CheckpointType.ESCALATION,
            chapter=chapter,
            context=(
                "逃逸舱字段漂移：契约 fields 与文件标题连续失配 ≥3——producer 模板漂移，"
                "需人工对齐（spec #81 §3）；漂移键：" + "; ".join(d["key"] for d in drift[:3])
            ),
        )
        log.error("escape_hatch_drift_escalated", chapter=chapter, keys=[d["key"] for d in drift])
        return True
    except Exception:
        log.warning("escape_hatch_drift_check_failed", exc_info=True)
        return False


def _emit_retry_event(
    project_dir: Path | str,
    *,
    chapter: int | None,
    skill: str,
    reason: dict[str, object],
    loop_id: int,
) -> None:
    """Spec #81 §2: structured RETRY trace event for loop-level re-dispatch.

    Replaces runner-log-only visibility for loop re-dispatches (B-1): the
    token ledger's ``attempt`` only sees API-level retries. The exists-guard
    mirrors ``_emit_dispatch_trace`` — RETRY must never CREATE a trace
    surface (TraceWriter.append auto-creates; without the guard a pre-trace
    project would silently gain one). Fail-safe: never raises into the loop.
    """
    try:
        if not (Path(project_dir) / "trace.jsonl").exists():
            return
        from shenbi.trace.writer import TraceWriter

        TraceWriter(Path(project_dir)).append(
            actor="chapter-loop",
            actor_role="SYSTEM",
            action="RETRY",
            target=f"ch{chapter if chapter is not None else 0}",
            skill=skill,
            payload={
                "chapter": chapter,
                "skill": skill,
                "reason": reason,
                "loop_id": loop_id,
            },
        )
    except Exception:
        log.warning("retry_event_emit_failed", skill=skill, exc_info=True)


_STREAK_TARGETED_MODE_THRESHOLD = 4  # 卷一战术「打摆>5 轮切手工」代码化，4 留自动裕量（spec T4）


def _record_retry(state: PipelineState, chapter: int, skill: str) -> None:
    """Spec #83 T4 口径a: every RETRY (any reason.kind) bumps the streak."""
    rk = _retry_key(chapter, skill)
    state.chapter_loop.streak_monitor_rewinds[rk] = (
        state.chapter_loop.streak_monitor_rewinds.get(rk, 0) + 1
    )


def _enrich_g4_feedback(failures: list[str]) -> str:
    """Build enriched retry feedback with format examples for each failed check.

    For each failure in ``failures``, extracts the check ID prefix and
    appends the corresponding format example from ``G4_FORMAT_EXAMPLES``.
    Failures without a known check ID receive generic retry guidance.

    Args:
        failures: List of G4 failure strings (e.g., "G4.rr.verdict:file.md:reason").

    Returns:
        A formatted feedback string suitable for inclusion in retry prompts.
    """
    lines = ["以下 G4 检查失败，请按指定格式修正：", ""]
    for f in failures:
        # Extract check ID prefix (e.g., "G4.rr.verdict" from "G4.rr.verdict:file:reason")
        check_prefix = f.split(":")[0] if ":" in f else f
        # batch #15 #42 (probe20): indexed check IDs (adjustment_7_thin_rationale,
        # sel_3_missing_basis) never matched a static key — normalize the digit
        # index to _N so the family example resolves.
        check_prefix = re.sub(r"_\d+", "_N", check_prefix)
        lines.append(f"- **{f}**")
        if check_prefix in G4_FORMAT_EXAMPLES:
            lines.append("  期望格式：")
            for fmt_line in G4_FORMAT_EXAMPLES[check_prefix].split("\n"):
                lines.append(f"  {fmt_line}")
        else:
            lines.append("  (请重新生成此检查的输出以达到标准格式)")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Cumulative retry feedback (束4 裁决 #10/#11 实证形：全约束一次成形)
# ---------------------------------------------------------------------------

#: 累积历史上限（族数）——防长熔断循环把反馈撑成无界清单；超出丢最旧族
#: （dict 序=首见序）。真实失败族数远低于此，上限只是防御性截断。
_RETRY_HISTORY_MAX_FAMILIES = 16

_ANTI_REGRESSION_HEADER = (
    "\n## 防回退令（此前轮已点名、本轮未再报的失败族）\n"
    "下列各族在你此前某轮失败中被点名、本轮检查未再报——视为已修。"
    "重发时必须保持已修状态，不得为修新项而回退：\n"
)


def _failure_family_id(must_fix_item: str) -> str:
    """Failure-family key: check id with indexed suffixes normalized to _N.

    Same normalization shape as the format-example keying in
    ``_enrich_g4_feedback`` -- sel_3_missing_basis and sel_5_missing_basis
    are one family (same check, different rows). Segment extraction uses
    split-colon, NOT ``shadow.check_id`` (whose pre-#88 ``[a-z_.]+`` class
    truncated at the first digit, collapsing indexed families away; the
    post-#88 digit-safe regex makes the split-colon choice belt-and-braces). Non-G4
    shapes (dispatch stderr / human review feedback) degrade to their first
    colon segment or the whole string: identical text rewrites, distinct
    text accumulates -- both are bounded surfaces.
    """
    fam = must_fix_item.split(":", maxsplit=1)[0]
    if fam.startswith("G4."):
        fam = fam[len("G4.") :]
    return re.sub(r"_\d+", "_N", fam)


def _failure_history_map(state: PipelineState) -> dict[str, dict[str, str]]:
    """Forward-compatible field access for the accumulation history.

    getattr face (same shape as dispatch_helper's access to
    retry_budget_consumed/retry_feedback): a SimpleNamespace test double or
    an older serialized state lacking the field gets a lazily created empty
    dict instead of an AttributeError.
    """
    h = getattr(state.chapter_loop, "retry_failure_history", None)
    if h is None:
        h = {}
        state.chapter_loop.retry_failure_history = h
    return h


def accumulate_retry_feedback(
    state: PipelineState, retry_key: str, failures: list[str], *, enrich: bool = True
) -> str:
    """Cumulative corrective feedback (live-fire proven form, 束4 ruling #10:
    the 4th dispatch passed first-try once feedback carried the full set).

    Single-round feedback carries only the previous round's failures, so the
    model oscillates (fix one, regress another: 束4 ch43 planning 3-fail /
    drafting 4-fail). This rewrites the G4 hard-fail retry_feedback write
    from full overwrite to failure-family accumulation:

    - families still failing this round: rendered via _enrich_g4_feedback
      (format examples included) when enrich=True; verbatim passthrough when
      enrich=False (human free-text review feedback -- the G4 template
      header/fallback line would pollute adjudication semantics; the cli
      review-routing sites use that form);
    - families named in EARLIER rounds but silent this round: kept in an
      anti-regression section with their latest message -- the constraint
      set persists across rounds so the model self-checks the full list;
    - same family re-failing: latest message replaces the old one (no
      stacking).

    Lifecycle mirrors retry_feedback under the same key: gate PASS / step
    success / chapter-close sweep clear both via _clear_retry_feedback.
    """
    current: dict[str, str] = {}
    for f in failures:
        current[_failure_family_id(f)] = f  # 同族多报文：后者（最新）胜
    history = _failure_history_map(state).setdefault(retry_key, {})
    carryover = {k: v for k, v in history.items() if k not in current}
    merged = _enrich_g4_feedback(failures) if enrich else "\n".join(failures)
    if carryover:
        lines = [_ANTI_REGRESSION_HEADER]
        lines.extend(f"- **{v}**" for v in carryover.values())
        merged += "\n".join(lines)
    history.update(current)
    while len(history) > _RETRY_HISTORY_MAX_FAMILIES:
        history.pop(next(iter(history)))  # 丢最旧（首见序）
    return merged


def _clear_retry_feedback(state: PipelineState, retry_key: str) -> None:
    """Clear retry_feedback together with its accumulation history."""
    state.pop_retry_feedback(retry_key)
    _failure_history_map(state).pop(retry_key, None)


_DROP_LINE_RE = re.compile(r"^  (.+)$", re.MULTILINE)
_DROP_BLOCK_HEAD_RE = re.compile(r"^content_dropped:\d+行", re.MULTILINE)


def _prioritize_unseen_drop_lines(feedback: str, prompt: str) -> str:
    """Reorder content_dropped verbatim lists: model-unseen lines first.

    Stable partition per block: lines absent from *prompt* (outside the
    truncated window the model actually saw) float above lines the model
    saw — invisible lines are the ones it reinvents (R5). Pure text op.
    """
    if "content_dropped" not in feedback:
        return feedback
    out = feedback
    for head_m in list(_DROP_BLOCK_HEAD_RE.finditer(out)):
        block_start = head_m.start()
        instr_idx = out.find("指令：", block_start)
        if instr_idx < 0:
            continue
        seg = out[block_start:instr_idx]
        lines = [(m.start(), m.group(1)) for m in _DROP_LINE_RE.finditer(seg)]
        if len(lines) < 2:
            continue
        # 阶段8 M3/r2 N1: 溢出披露行（……前缀）不参与分划且**保留在重建输出**
        # （生产者恒置尾部——重挂 seen 后恢复原位语义；删除会让模型把 ≤20 行
        # 当完整基集——R6 类静默丢行）
        data_lines = [s for s in lines if not s[1].startswith("……")]
        ellipsis_lines = [s for s in lines if s[1].startswith("……")]
        unseen = [s for s in data_lines if s[1] not in prompt]
        seen = [s for s in data_lines if s[1] in prompt]
        if unseen and seen:
            reordered = unseen + seen + ellipsis_lines
            first = lines[0][0]
            new_seg = seg[:first] + "\n".join(f"  {txt}" for _, txt in reordered) + "\n"
            out = out[:block_start] + new_seg + out[instr_idx:]
    return out


def _append_feedback_injections(
    prompt: str,
    state: PipelineState,
    chapter: int,
    skill: str,
    project_dir: Path | None = None,
) -> str:
    """One-shot MODIFY feedback + prior-attempt G4 corrective feedback.

    Shared by the serial dispatch path and the parallel post-draft prompt
    builder (fixcheck escalation ch1 2026-09-29: the parallel builder
    claimed to "mirror the serial path" but injected neither, so
    state-settling retries ran blind and restructured character_matrix 3x).

    vol1 escalation #024/#026: a G4.word_count retry additionally carries
    the PERSISTED DRAFT plus an expand-don't-rewrite directive. Without the
    base text every retry is a blind full rewrite, and with the writer's
    self-count biased 15-25% high (drafting 铁律 7) the loop either
    re-lands short (ch5: 6177→8269→7337 raw, degrading across escalations)
    or ratchets past the floor once feedback says "expand" (ch1/2/4 landed
    +9~19% gate-metric over chapter_word.default). Expansion on the exact
    measured gap converges monotonically and keeps first-attempt passes on
    target.
    """
    if state.chapter_loop.modify_feedback:
        prompt += (
            f"\n\nHuman review feedback (incorporate these changes): "
            f"{state.chapter_loop.modify_feedback}"
        )
        state.chapter_loop.modify_feedback = None
    prev_g4_feedback = state.get_retry_feedback(_retry_key(chapter, skill))
    if prev_g4_feedback:
        # spec #95 T4 (audit-T10 I1): 窗口优先排序——content_dropped verbatim 清单
        # 中模型未见过的行（不在本次 prompt 的窗口面内）浮到前列：未见行最易被
        # 凭空重造（R5 盲写面）。gate 发纯清单（纯函数），排序属注入层职责。
        prev_g4_feedback = _prioritize_unseen_drop_lines(prev_g4_feedback, prompt)
        # spec #83 T4：打摆切换——同 key 连击 ≥4 → 反馈模板切「定点扩写」模式，
        # 不再发整档约束重述（ch25 型混合族连续全档重写病理；loop_id 不作计数器）
        _streak = state.chapter_loop.streak_monitor_rewinds.get(_retry_key(chapter, skill), 0)
        if skill == "shenbi-chapter-drafting" and _streak >= _STREAK_TARGETED_MODE_THRESHOLD:
            prompt += (
                f"\n\n## TARGETED-EDIT MODE（连击 {_streak} 次打摆切换）\n"
                "前稿逐字保留，**只在反馈点名的问题处做定点修改/扩写**：\n"
                "- 每条失败项给段落锚（场景号/首句引用），只改该段；\n"
                "- 字数缺口按反馈实测值补足，不重掷全章；\n"
                "- 未被点名的段落 token 级不变。禁止整章重写、禁止场景重组。\n"
            )
        # spec #83 T4：分族路由反馈定向（路由面——前缀 token 匹配已结构化
        # issue 串；非自由文本判读，触发判定在 streak 计数器）
        from shenbi.pipeline.retry_routing import classify_retry_family, targeted_feedback_addendum

        # 累积反馈只对**活项节**分族路由——防回退节是历史约束持存面，把
        # carryover 长度族路由进「定向修复（长度族）」附录会误导当前
        # structure/content 败轮的修法（split 无头时回退整串，向后兼容）。
        _fam = classify_retry_family(prev_g4_feedback.split("## 防回退令", 1)[0])
        prompt += targeted_feedback_addendum(_fam, prev_g4_feedback)
        prompt += (
            f"\n\n## CORRECTIVE FEEDBACK (prior attempt failed G4 validation)\n"
            f"Your previous output failed the structural check:\n"
            f"```\n{prev_g4_feedback}\n```\n"
            f"Fix these issues in your new output."
        )
        # Length-family failures attach the persisted prior draft so the retry
        # EXPANDS instead of re-rolling (escalation #024/#026). The family
        # covers both faces: G4.word_count (single-chapter) and the #72
        # scene-split ids (word_band / chapter_band / scene_domain) whose
        # prior draft is the STAGING BUNDLE, not a live chapter file — the
        # bundle face regressed the injection (regen v3 F3: ch1 drafting
        # escalated 4x re-rolling a PASSING ch1 to fix a short ch2).
        _length_family = (
            "G4.word_count" in prev_g4_feedback
            or "word_band" in prev_g4_feedback
            or "chapter_band" in prev_g4_feedback
            or "scene_domain" in prev_g4_feedback
        )
        if _length_family and project_dir is not None:
            bundle_path = project_dir / "staging" / f"chapter-{chapter}-bundle.md"
            draft_path = (
                bundle_path
                if bundle_path.exists()
                else project_dir / "chapters" / f"chapter-{chapter}.md"
            )
            if draft_path.exists():
                draft = draft_path.read_text(encoding="utf-8")
                if draft.strip():
                    _bundle_note = (
                        "——本前稿为场景簇 bundle（双章一体）：反馈中未过闸的章/场景按实测缺口扩写，"
                        "已过闸部分逐字保留；"
                        if draft_path == bundle_path
                        else ""
                    )
                    prompt += (
                        f"\n\n## PREVIOUS DRAFT (your prior attempt, persisted verbatim)\n"
                        f"以这份前稿为基底**扩写**：{_bundle_note}逐字保留其全部内容与节拍，"
                        f"仅在既有场景内增加感官细节、对白往返与动作过程，把上方实测缺口补足"
                        f"（gate 口径计数见反馈行）。**禁止整章重写、禁止删减既有段落、"
                        f"禁止新增场景**——重写会重新掷字数骰子，只有在前稿之上的扩写才能收敛。\n\n"
                        f"<previous_draft>\n{draft}\n</previous_draft>"
                    )

    # spec #95 T5 (R4①): 范例章锚定——上一通过章全文常驻注入（flash 档无 few-shot
    # 时锚向「一次回复的自然长度」；+3.5k tokens 换长度稳定）。真首章（N-1 不在盘）
    # 跳过注入——无范例不造范例；注入前只留正文（audit-T2 M4：META 内斜杠形
    # chapter_role 有 R1 数据形再教学面）。
    if skill == "shenbi-chapter-drafting" and project_dir is not None:
        exemplar_path = project_dir / "chapters" / f"chapter-{chapter - 1}.md"
        if exemplar_path.is_file():
            exemplar = exemplar_path.read_text(encoding="utf-8")
            stripped = _strip_meta_from_exemplar(exemplar)
            if stripped.strip():
                prompt += (
                    f"\n\n## EXEMPLAR CHAPTER (上一通过章全文——长度与节拍的锚，不是内容素材)\n"
                    f"你的输出在**总长度、场景密度、段落呼吸**上向它对齐（数值带以 genre-config 为准）；"
                    f"不要复用其情节或句段。\n\n<exemplar_chapter>\n{stripped}\n</exemplar_chapter>"
                )
    return prompt


#: 不计入正文的节（与 ``gates.shared.strip_narrative_body`` 同一份清单）：到行首的
#: 下一个 H2、H1、META 标记或文末为止。
_META_SECTION_RE = re.compile(
    r"^## (?:PRE_WRITE_CHECK|POST_WRITE_SELF_CHECK|润色说明|改写报告|归一化报告)"
    r".*?(?=^## |^# |^<!--META|\Z)",
    re.MULTILINE | re.DOTALL,
)
#: META 形的围栏代码块：起始行以 ```META 开头，到它之后第一处收尾围栏为止；别的围栏不碰。
_META_FENCE_RE = re.compile(r"^```META[^\n]*\n.*?```", re.MULTILINE | re.DOTALL)
#: 孤立的 META 标记行（只有 END 没有 BEGIN 的章形）：成对 META 块的正则够不着它。
_ORPHAN_META_LINE_RE = re.compile(r"^<!--META-(?:BEGIN|END)-->[ \t]*\n?", re.MULTILINE)


def _strip_meta_from_exemplar(text: str) -> str:
    """Reduce an exemplar chapter to what the drafter should see.

    Strips YAML frontmatter, the non-narrative self-check and report
    sections, ``<!--META-BEGIN-->`` blocks, orphan META marker lines and
    META-form fenced blocks. Everything else keeps its place, ``<!--SCENE-->``
    marker lines and other fenced blocks included.
    """
    from shenbi.gates.shared import META_BLOCK_RE
    from shenbi.truth_format import split_frontmatter

    _, body = split_frontmatter(text)
    body = _META_FENCE_RE.sub("", body)
    body = _META_SECTION_RE.sub("", body)
    body = META_BLOCK_RE.sub("", body)
    return _keep_last_h1(_ORPHAN_META_LINE_RE.sub("", body)).strip()


def _keep_last_h1(body: str) -> str:
    """Blank every H1 title line but the last.

    The last H1 is the chapter title; the earlier ones are the chapter-number
    line the write path inserts itself, or a book title. A line inside a
    fenced code block is neither a title nor touched: a line starting with
    three backticks opens a fence, the next such line closes it, and an
    unclosed fence runs to the end.
    """
    lines = body.split("\n")
    titles: list[int] = []
    fenced = False
    for i, ln in enumerate(lines):
        if ln.startswith("```"):
            fenced = not fenced
        elif not fenced and ln.startswith("# "):
            titles.append(i)
    for i in titles[:-1]:
        lines[i] = ""  # 空行留在原位：段落边界不并
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Drift escalation exception
# ---------------------------------------------------------------------------


class DriftEscalationError(Exception):
    """Raised when linguistic drift reaches ESCALATE severity."""


def _run_linguistic_drift_check(project_dir: Path, chapter: int) -> None:
    """Run the linguistic drift check for a pipeline-internal step.

    R4 (F620): ESCALATE must pause the pipeline — DriftEscalationError
    propagates to the checkpoint logic. Any other failure stays
    non-blocking (warning only).
    """
    try:
        check_linguistic_drift(project_dir, chapter)
    except DriftEscalationError:
        raise
    except Exception:
        log.warning(
            "linguistic_drift_check_failed",
            chapter=chapter,
            exc_info=True,
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _retry_key(chapter: int, skill: str) -> str:
    """Alias of the public single source shenbi.pipeline.state.retry_key
    (spec #81 §2 dedup) — kept for this module's many internal callers.
    """
    return retry_key(chapter, skill)


def _charge_wave_retries(
    state: PipelineState,
    chapter: int,
    results: list[tuple[ReviewTask, DispatchResult]],
) -> None:
    """C33 R4 (F363, spec #47): charge wave retry consumption into the durable budget.

    Wave-aggregation design: workers never touch state (no cross-thread
    writes); the main thread charges once at wave completion. Idempotent:
    max(current, attempts - 1) so crash-resume replay cannot double-count;
    trace failure_class/attempts are the reconciliation source.
    """
    for task, _result in results:
        retries = max(0, task.attempts - 1)
        if retries == 0:
            continue
        state.charge_retry_budget(chapter, task.skill, retries)


def bundle_chapters(project_dir: Path, chapter: int) -> list[int]:
    """Bundle chapter set for the #72 scene-cluster steps.

    ``[chapter, chapter + 1]`` unless chapter+1 crosses the current volume's
    boundary (or no volume_map span covers it) — then a singleton ``[chapter]``
    so bundles never span volumes (spec 施工面 3b-①).
    """
    from shenbi.pipeline.volume_budget import parse_volume_spans

    vm = project_dir / "outline" / "volume_map.md"
    if not vm.is_file():
        return [chapter]
    spans = parse_volume_spans(vm.read_text(encoding="utf-8"))
    for span in spans:
        if span.start <= chapter <= span.end:
            if chapter + 1 <= span.end:
                return [chapter, chapter + 1]
            return [chapter]
    return [chapter]


def _run_scene_split_step(project_dir: Path, chapter: int) -> list[str]:
    """pipeline-scene-split: staging bundle → chapters + per-chapter G4.cd.

    Deterministic and idempotent (crash replay re-runs it from the staging
    bundle). Returns the violation list (empty = clean); ANY violation means
    the drafting bundle is malformed — the caller circuit-breaks back to the
    drafting step (spec 施工面 3b-④).
    """
    from shenbi.gates.shared import chapter_word_min_max
    from shenbi.pipeline.checkpoint import commit_staging
    from shenbi.pipeline.scene_splitter import SceneSplitError, split_bundle, validate_split
    from shenbi.safe_write import safe_write

    chapters = bundle_chapters(project_dir, chapter)
    bundle_path = project_dir / "staging" / f"chapter-{chapter}-bundle.md"
    if not bundle_path.is_file():
        return [f"staging 簇产物缺失: staging/chapter-{chapter}-bundle.md"]

    try:
        bundle = split_bundle(bundle_path.read_text(encoding="utf-8"))
    except SceneSplitError as exc:
        return [f"拆分失败: {exc}"]

    if [c.number for c in bundle.chapters] != chapters:
        return [
            "CH 标记章号与 bundle 章集不符: "
            f"标记 {[c.number for c in bundle.chapters]} vs 预期 {chapters}"
        ]

    mn, mx = chapter_word_min_max(project_dir)
    band = (mn if mn is not None else 2800, mx if mx is not None else 4000)

    issues: list[str] = []
    for ch in bundle.chapters:
        issues.extend(validate_split(ch, band))
    if issues:
        return issues

    # Promotion: decisions sidecars FIRST (a missing sidecar aborts before
    # any chapter file lands — no half-promoted state), then chapter files.
    decisions = [f"chapters/chapter-{n}-decisions.json" for n in chapters]
    try:
        commit_staging(project_dir, decisions)
    except FileNotFoundError as exc:
        return [f"decisions 晋升失败: {exc}"]
    for ch in bundle.chapters:
        target = project_dir / "chapters" / f"chapter-{ch.number}.md"
        # spec #84 T0-14: promotion writes through the single header
        # normalization entry — the ch40-50 on-disk defect (missing number /
        # CJK numerals) came from this path writing bundle bodies verbatim.
        body = normalize_chapter_header(ch.body, ch.number, project_dir)
        safe_write(target, body.encode("utf-8"))

    # Per-chapter terminal G4.cd + manifest records for BOTH chapters
    # (follower chapters have no drafting key by design — the split key is
    # their generation-chain evidence; spec 施工面 6 已收束谓词).
    from shenbi.gates.gate_manifest import record_gate_result

    for n in chapters:
        g4 = run_gate_g4(
            "shenbi-chapter-drafting",
            [f"chapters/chapter-{n}.md"],
            project_dir,
            chapter=n,
            phase="chapter_loop",
        )
        # Also record under the split-step skill key: release_split v2's
        # settled predicate requires a per-chapter pipeline-scene-split entry
        # (T8-F1 writer/reader contract — without it the settled window is
        # permanently empty on real pipeline output).
        record_gate_result(project_dir, "chapter_loop", n, "pipeline-scene-split", "G4", g4)
        if not gate_passed(g4):
            # spec #82 T3 (final unification): shared routing — all-demoted
            # also re-records the manifest PASS here (raw FAIL logged above;
            # latest-wins). Throwaway state: no retry key at this site.
            g4, _rem = _shadow_route_g4(
                PipelineState(),
                project_dir,
                g4,
                chapter=n,
                skill="pipeline-scene-split",
                rk=f"ch{n}-",
            )
            issues.extend(
                f"G4.cd ch{n}: {m}" for m in (_rem if _rem is not None else g4.get("must_fix", []))
            )

    # spec #75: cross-chapter invariants — G4.xc independent manifest key
    # (never shares G4 with G4.cd: record_gate_result is latest-wins per key).
    from shenbi.gates.g4.cross_chapter import g4_cross_chapter

    for n in chapters:
        xc_raw = g4_cross_chapter(
            [f"chapters/chapter-{n}.md"],
            rd=str(project_dir),
            project_dir=str(project_dir),
        )
        xc: dict[str, Any] = json.loads(xc_raw)
        record_gate_result(project_dir, "chapter_loop", n, "pipeline-scene-split", "G4.xc", xc)
        if xc.get("status") is not None and not gate_passed(xc):
            issues.extend(f"XC ch{n}: {m}" for m in xc.get("must_fix", []) if isinstance(m, str))
    return issues


_PROP_HOLD_RE = re.compile(r"^\s*[-*]\s*(\S+?)@hold\s*[：:]\s*\S+", re.M)
_PROP_COLON_RE = re.compile(r"^\s*[-*]\s*物象\s*[：:]\s*([^|｜]+)[|｜]\s*\S+", re.M)


def parse_prop_lines(plan_text: str) -> list[str]:
    """Entry lines = @hold + 物象: X|Y structured forms (spec #83 T2).

    Dedup preserves order; see the comments below for the exclusion rules.
    """
    # r4 用户裁定：入场行＝@hold＋物象: X|Y 结构化行（r5 清点 44 行）
    # @lose/@mention/@none 与 PRE 散文物象行不入场（丢失/纯提及不在场是预期态）
    # 去重保序（audit 轮 2 M9：ch28 同一实体双声明形——@hold 与物象: 并存——
    # 不去重则删尽时双发同一 FAIL）
    seen: dict[str, None] = {}
    for m in (*_PROP_HOLD_RE.finditer(plan_text), *_PROP_COLON_RE.finditer(plan_text)):
        seen.setdefault(m.group(1).strip(), None)
    return list(seen)


def check_prop_purge_on_revision(
    before_text: str, after_text: str, plan_text: str, *, chapter: int
) -> list[str]:
    """Spec #83 T2: revision prop-purge relative predicate (R3-C1 extension).

    before-has and after-lacks -> FAIL; both sides stripped to the same
    prose caliber. See comments below for the corpus-replay rationale.
    """
    # 相对谓词：entity_in_text(名, strip(修订前)) ∧ ¬entity_in_text(名, strip(修订后))
    # → FAIL——修订把物象整段删尽；两侧同口径 strip_narrative_body（raw 面下
    # PRE/POST 声明块自含物象名会使 pre 侧恒真、谓词退化单侧）。绝对在场
    # 口径在全语料证伪（28 例/14 章零删改即红）——持有物象当章正文零提及
    # 为合法叙事态，零修订现状全绿
    from shenbi.gates.g4.chapter_drafting import entity_in_text
    from shenbi.gates.shared import strip_narrative_body

    before = strip_narrative_body(before_text)
    after = strip_narrative_body(after_text)
    issues: list[str] = []
    for name in parse_prop_lines(plan_text):
        if entity_in_text(name, before) and not entity_in_text(name, after):
            issues.append(
                f"G4.rev.prop_purged:chapters/chapter-{chapter}.md:『{name}』修订前在场、"
                "修订后被删尽——物象删除须有 @lose/事件声明，不许静默蒸发"
                "（修复者: revision 补回或补声明）"
            )
    return issues


def _revalidate_revised_chapter(project_dir: Path, chapter: int) -> list[str]:
    """Post-revision revalidation (spec 施工面 9, #72 R3-C1 new wiring).

    (a) SCENE-marker line sequence diff vs the pre-rev backup — marker count/
    order changes FAIL; (b) G4.cd scene-check family (scene count + declared
    hook match) re-run on the revised prose; (c) word band recheck on the
    total_chars 口径. Empty list = clean.
    """
    from shenbi.gates.shared import (
        chapter_word_min_max,
        is_scene_marker_line,
        split_scenes,
        total_chars_md_text,
    )

    ch = project_dir / "chapters" / f"chapter-{chapter}.md"
    if not ch.is_file():
        return []
    text = ch.read_text(encoding="utf-8")
    issues: list[str] = []

    backup = project_dir / "chapters" / f"chapter-{chapter}-pre-rev.md"
    if backup.is_file():
        before = [
            ln.strip()
            for ln in backup.read_text(encoding="utf-8").split("\n")
            if is_scene_marker_line(ln)
        ]
        after = [ln.strip() for ln in text.split("\n") if is_scene_marker_line(ln)]
        if len(before) != len(after):
            issues.append(
                f"场景标记数变化: 修订前 {len(before)} → 修订后 {len(after)}（标记行不得删除/新增）"
            )

    # spec #83 T2: 物象/POST 声明引句并入复验谓词（升格既有 #72 R3-C1 复验面）——
    # 相对口径（r5 定稿）两侧同口径 strip；pre 侧取 pre-rev 备份（backup 缺席
    # 时取现 text——谓词左元两侧同文本恒不红，防误伤）。
    _plan_pr = project_dir / "plans" / f"chapter-{chapter}-plan.md"
    if _plan_pr.is_file():
        _before_text = backup.read_text(encoding="utf-8") if backup.is_file() else text
        issues.extend(
            check_prop_purge_on_revision(
                _before_text, text, _plan_pr.read_text(encoding="utf-8"), chapter=chapter
            )
        )
    # spec #83 T1: POST 引句复验走 T2 判定器执法两行（判定器串无 G4. 前缀，
    # 此处补齐进消费点 id 分流——I5b）
    from shenbi.gates.g4.post_declarations import check_post_quote_verbatim as _cpq

    issues.extend(f"G4.{_f}" for _f in _cpq(text)[0])

    scene_markers = sum(1 for ln in text.split("\n") if is_scene_marker_line(ln))
    if scene_markers < 2:
        issues.append(f"场景数 {scene_markers} < 2")

    plan = project_dir / "plans" / f"chapter-{chapter}-plan.md"
    if plan.is_file():
        from shenbi.gates.shared import parse_scene_declarations, scene_hook_mismatches

        decls = parse_scene_declarations(plan.read_text(encoding="utf-8"))
        if decls:
            mismatches = scene_hook_mismatches(decls, split_scenes(text))
            issues.extend(f"钩被改写: {m}" for m in mismatches)

    # spec #75: cross-chapter revalidation, bidirectional fanout — the
    # revised chapter N and its successor N+1 both re-check (the successor's
    # previous-chapter baseline changed). N+1 absent on disk → skip with log.
    from shenbi.gates.g4.cross_chapter import CrossChapterContext as _XCtx
    from shenbi.gates.g4.cross_chapter import check_cross_chapter as _xc_check

    for _n in (chapter, chapter + 1):
        _ch = project_dir / "chapters" / f"chapter-{_n}.md"
        if not _ch.is_file():
            if _n != chapter:
                log.info("xc_fanout_skip_missing", chapter=_n)
            continue
        _prev = project_dir / "chapters" / f"chapter-{_n - 1}.md"
        _memo = project_dir / "plans" / f"chapter-{_n}-plan.md"
        _xc_issues = _xc_check(
            _ch,
            _prev if _prev.is_file() else None,
            _memo if _memo.is_file() else None,
            _XCtx(project_dir=project_dir, registry_dir=project_dir / "truth"),
        )
        issues.extend(f"跨章复验 ch{_n}: G4.XC.{cid}:{det}" for cid, det in _xc_issues)

    # 带口径对齐 G2/G4 消费方：地板走 chapter_word_floor 回退链，
    # 天花板走 chapter_word_min_max（缺省回退并 WARN——T7 审查 I4）
    from shenbi.gates.shared import chapter_word_floor

    lo = chapter_word_floor(project_dir)
    _mn, mx = chapter_word_min_max(project_dir)
    if mx is None:
        mx = 4000
        log.warning("revision_revalidate_band_fallback", lo=lo, hi=mx)
    wc = total_chars_md_text(text)
    if not (lo <= wc <= mx):
        issues.append(f"字数带漂移: {wc} 不在 [{lo},{mx}]")
    return issues


#: Steps whose one dispatch covers the WHOLE bundle (both chapters).
_BUNDLE_DISPATCH_SKILLS = frozenset({"shenbi-chapter-planning", "shenbi-chapter-drafting"})


def _resolve_g4_path(project_dir: Path, step: ChapterStep, chapter: int) -> str:
    """Resolve the output file path for G4 validation.

    For staging steps, returns the staging-relative path so G4 validates the
    staging copy (not the final committed path). Empty string if the step has
    no single output file.
    """
    if not step.output_path:
        return ""
    resolved = resolve_chapter_path(step.output_path, chapter)
    if step.uses_staging:
        from shenbi.pipeline.checkpoint import STAGING_DIR

        return f"{STAGING_DIR}/{resolved}"
    return resolved


def resolve_g4_files(project_dir: Path, step: ChapterStep, chapter: int) -> list[str]:
    """Return list of file paths for G4 validation.

    Single-file steps return one path. State-settling returns all
    staging/truth/*.md files because it writes multiple truth outputs.
    Contract-declared decisions sidecars are APPENDED (spec #30 T2, F434) so
    G4.dec runs for dual-product skills instead of SKIP — expansion never
    short-circuits the state-settling glob. Steps with no output return [].
    """
    single = _resolve_g4_path(project_dir, step, chapter)
    files = [single] if single else []
    # spec #72 R2: bundle planning also G4-validates the FOLLOWER memo (the
    # leader's dispatch produced both; the follower iteration never re-runs
    # planning, so this is its only G4.cp face).
    if step.skill == "shenbi-chapter-planning" and step.output_path:
        for n in bundle_chapters(project_dir, chapter)[1:]:
            follower = _resolve_g4_path(project_dir, step, n)
            if follower and (project_dir / follower).exists() and follower not in files:
                files.append(follower)
    from shenbi.pipeline.checkpoint import STAGING_DIR

    # State-settling writes multiple truth files to staging/
    if step.uses_staging and step.settles_state:
        staging_truth = project_dir / STAGING_DIR / "truth"
        if staging_truth.exists():
            files.extend(
                f"{STAGING_DIR}/truth/{p.name}" for p in sorted(staging_truth.glob("*.md"))
            )

    # F434: contract-declared decisions sidecars join the G4 file list.
    # Existence-gated to avoid spurious FAILs (matches phase_runner's
    # pre-existing existence filter); composite G4 re-partitions by file
    # suffix, so appending the sidecar here cannot mis-route .md checks.
    from shenbi.contracts import ContractError, load_contract

    try:
        contract = load_contract(step.skill)
    except ContractError as e:
        log.warning("g4_decisions_contract_unavailable", skill=step.skill, error=str(e))
        contract = None
    if contract:
        for out in contract["writes"]:
            if "decisions" not in Path(out).name:
                continue
            # spec #72: bundle-dispatch steps validate BOTH chapters' sidecars
            g4_chapters = (
                bundle_chapters(project_dir, chapter)
                if step.skill in _BUNDLE_DISPATCH_SKILLS
                else [chapter]
            )
            for n in g4_chapters:
                resolved = resolve_chapter_path(out, n)
                cand = f"{STAGING_DIR}/{resolved}" if step.uses_staging else resolved
                if (project_dir / cand).exists() and cand not in files:
                    files.append(cand)

    return files


def staged_decisions_targets(project_dir: Path, skill: str, chapter: int | None) -> list[str]:
    """Contract-declared decisions sidecars that currently have a staged copy.

    audit-T5 C1 (spec #30 T2 follow-up): staging commit sites historically
    moved only *.md / hardcoded targets and then rmtree'd staging — a staged
    sidecar validated by G4.dec was silently destroyed. Commit call sites use
    this to include the sidecar in the same commit batch.
    """
    from shenbi.contracts import ContractError, load_contract
    from shenbi.pipeline.checkpoint import STAGING_DIR

    try:
        contract = load_contract(skill)
    except ContractError as e:
        log.warning("staged_sidecar_contract_unavailable", skill=skill, error=str(e))
        return []
    targets: list[str] = []
    for out in contract["writes"]:
        if "decisions" not in Path(out).name:
            continue
        resolved = resolve_chapter_path(out, chapter) if chapter is not None else out
        if (project_dir / STAGING_DIR / resolved).exists():
            targets.append(resolved)
    return targets


def apply_settle_facts_ops(
    state: PipelineState, project_dir: Path, skill: str, chapter: int | None
) -> str | None:
    """Apply sidecar ``facts_ops`` before a settle commit write loop (spec #80 T8).

    成功或无 ``facts_ops`` 键(旧 settle 兼容期 no-op)时返回 None。拒收时
    落盘指向性 retry_feedback 并返回拒收消息, facts 应用自身零写入(两阶段,
    跨维跨 sidecar), staging 保留供重试——调用方中止各自写循环并路由到
    settle 审查 checkpoint(settle 门 FAIL, attempts/escalation 既有协议)。
    全部 staged sidecar 一次性单调用(audit-T8 C2: 拒收前零写入跨 sidecar)。
    """
    from shenbi.exceptions import FactsOpRejectedError
    from shenbi.facts.settle_ops import apply_sidecar_ops
    from shenbi.pipeline.checkpoint import STAGING_DIR

    sidecars = staged_decisions_targets(project_dir, skill, chapter)
    if not sidecars:
        return None
    try:
        apply_sidecar_ops(project_dir, *(project_dir / STAGING_DIR / rel for rel in sidecars))
    except FactsOpRejectedError as exc:
        key = _retry_key(chapter if chapter is not None else 1, skill)
        state.set_retry_feedback(
            key,
            accumulate_retry_feedback(
                state,
                key,
                [
                    # ASCII 冒号分段——族键须稳定为前缀（settle 双写 facts_ops 拒收），
                    # 全角冒号会令每次 exc 细节各成一族、挤爆累积史上限（PR #291 审查）
                    f"settle 双写 facts_ops 拒收: {exc}"
                    "——重派时修正 decisions sidecar 的 facts_ops，使其与 truth/facts 现态一致"
                ],
            ),
        )
        return str(exc)
    return None


def _mark_staged_for_checkpoint(project_dir: Path, step: ChapterStep, chapter: int) -> None:
    """Mark a staging-bearing checkpoint's staged products (C30 R1, F318).

    Called where a checkpoint over ``uses_staging`` products is raised: the
    staged outputs are now pending an explicit review decision and must
    survive the emergency (atexit) staging clear. Target set mirrors
    ``_commit_staging_for_checkpoint`` (CHAPTER_MEMO: plan + sidecars;
    STATE_SETTLE: all staged truth files + sidecars) so what survives an
    emergency clear is exactly what an approve would commit.
    """
    if not step.uses_staging:
        return
    from shenbi.pipeline.checkpoint import STAGING_DIR, mark_staging_checkpointed

    targets: list[str] = []
    if step.settles_state:
        # Mirror the commit path (cli.py I3): state-settle commits glob ALL
        # staged truth files — the settling step has no single output_path
        # (and raises STATE_SETTLE out-of-band, so step.checkpoint is None).
        staging_truth = project_dir / STAGING_DIR / "truth"
        if staging_truth.is_dir():
            targets.extend(f"truth/{p.name}" for p in sorted(staging_truth.glob("*.md")))
    elif step.output_path:
        targets.append(resolve_chapter_path(step.output_path, chapter))
        # spec #72 dual-memo bundle: the follower plan joins the approve
        # commit batch (cli.py _commit_staging_for_checkpoint) — the mark
        # set must mirror it, or the emergency clear wipes the staged
        # follower memo before approve can commit it (regen v3 F6: ch4,
        # ch10 and ch12 each lost plans/chapter-{N+1}-plan.md this way).
        if step.skill == "shenbi-chapter-planning":
            for n in bundle_chapters(project_dir, chapter)[1:]:
                targets.append(f"plans/chapter-{n}-plan.md")
    targets.extend(staged_decisions_targets(project_dir, step.skill, chapter))
    staged = [t for t in targets if (project_dir / STAGING_DIR / t).exists()]
    if staged:
        mark_staging_checkpointed(project_dir, staged)


def _raise_staging_checkpoint(
    state: PipelineState,
    step: ChapterStep,
    chapter: int,
    project_dir: Path | str,
    *,
    checkpoint_type: CheckpointType | None = None,
    artifact: str | None = None,
    context: str | None = None,
) -> None:
    """Raise a checkpoint over a staging-bearing step AND mark its staged products.

    spec #121 T2: the only sanctioned way to raise STATE_SETTLE / CHAPTER_MEMO
    (or any ``step.checkpoint`` of a staging step). Pairing the raise with
    ``_mark_staged_for_checkpoint`` here makes the C30 R1 marking obligation
    structural — the two re-dispatch sites in cli.py used to raise without
    marking, so an exit cleanup wiped the redo products before the approve
    could commit them. ``tools/lint_staging_checkpoint_sites.py`` rejects
    bare ``set_checkpoint`` calls for these types.
    """
    cp_type = checkpoint_type if checkpoint_type is not None else step.checkpoint
    if cp_type is None:
        return
    set_checkpoint(state, cp_type, chapter=chapter, artifact=artifact, context=context)
    _mark_staged_for_checkpoint(Path(project_dir), step, chapter)


def _handle_failure(
    state: PipelineState,
    step: ChapterStep,
    chapter: int,
    failure: str,
    project_dir: Path | str,
    *,
    budget_pre_consumed: bool = False,
    failure_class: FailureClass | None = None,
) -> bool:
    """Record a dispatch/gate failure for a chapter step.

    Retries per spec section 11 up to ``max_revision_retries`` (default 3),
    then raises an escalation checkpoint. Returns False when the step should
    be retried on the next call (step_index unchanged) or True once an
    escalation checkpoint has been raised.

    When *budget_pre_consumed* is True, the caller has already incremented
    ``retry_budget_consumed`` (e.g. G4 hard-fail path), so this function
    skips its own increment to avoid double-counting.
    """
    key = _retry_key(chapter, step.skill)
    count = state.increment_retry(chapter, step.skill)

    # Durable budget (spec §3.1): NOT cleared by _reset_retries, so crash-resume
    # can enforce max_audit_retries even after a successful retry.
    if not budget_pre_consumed:
        consumed = state.increment_retry_budget(chapter, step.skill)
    else:
        consumed = state.chapter_loop.retry_budget_consumed.get(key, 0)
    if consumed > state.config.max_audit_retries:
        log.error(
            "retry_budget_exhausted",
            chapter=chapter,
            skill=step.skill,
            consumed=consumed,
            max=state.config.max_audit_retries,
        )
        raise RetryExhaustedError(
            f"Retry budget ({state.config.max_audit_retries}) exhausted for {key} "
            f"(consumed {consumed})"
        )

    from shenbi.pipeline.error_handler import handle_dispatch_failure

    _failed_skills = [step.skill] if step.is_audit else None

    # C33 R1/R2 (F533, spec #47): deterministic failures zero-retry — route
    # straight to escalation instead of burning retry attempts.
    _deterministic = failure_class is not None and failure_class is not FailureClass.TRANSIENT
    if _deterministic:
        log.warning(
            "deterministic_failure_no_retry",
            chapter=chapter,
            skill=step.skill,
            failure_class=failure_class.value if failure_class else None,
        )
        return _escalate_step_failure(
            state,
            step,
            chapter,
            failure,
            project_dir,
            count,
            failed_skills=_failed_skills,
        )

    if handle_dispatch_failure(state, step.skill, count):
        # C33 R2 (T510): serial-layer backoff with jitter — reuse the
        # parallel_dispatch RETRY_JITTER magnitude rule (spec §5.3/§2.8).
        # Inside the retry branch only: escalation pays no backoff sleep.
        _delay = 2.0 ** (count - 1) + random.uniform(0, 2.0)
        log.debug("serial_retry_backoff", chapter=chapter, skill=step.skill, delay=_delay)
        time.sleep(_delay)
        log.warning(
            "chapter_step_failed_retrying",
            chapter=chapter,
            step=step.step_num,
            skill=step.skill,
            failure=failure,
            attempt=count,
            limit=state.config.max_revision_retries,
        )
        return False
    # Retries exhausted: dispatch escalation-review first, then set checkpoint.
    return _escalate_step_failure(
        state,
        step,
        chapter,
        failure,
        project_dir,
        count,
        failed_skills=_failed_skills,
    )


def _escalate_step_failure(
    state: PipelineState,
    step: ChapterStep,
    chapter: int,
    failure: str,
    project_dir: Path | str,
    count: int | None = None,
    *,
    failed_skills: list[str] | None = None,
    failed_audits: list[tuple[ChapterStep, list[str]]] | None = None,
    source: str | None = None,
) -> bool:
    """Dispatch escalation-review and raise the ESCALATION checkpoint.

    Shared by the retry-exhausted path and the C33 deterministic zero-retry
    path of _handle_failure (spec #47 R2 goal 3).

    *failed_skills* names the skill(s) whose failure raised the checkpoint so
    a reject's feedback reaches their retry-feedback keys. An audit wave
    passing *failed_audits* (more than one failed audit) dispatches one
    escalation review whose context names every skill and whose details carry
    every skill's hard failures. *source* stamps the raiser — the wave passes
    ``AUDIT_WAVE_SOURCE`` (spec #12) so the disposition branches three ways;
    the serial step's raises leave it None.
    """
    from shenbi.pipeline.revision_router import dispatch_escalation

    _skills = list(failed_skills or [])
    if failed_audits and len(failed_audits) > 1:
        _counted: list[tuple[ChapterStep, int, list[str]]] = []
        for _failed_step, _hard in failed_audits:
            _counted.append(
                (_failed_step, state.increment_retry(chapter, _failed_step.skill), _hard)
            )
        _skills = [_failed_step.skill for _failed_step, _, _ in _counted]
        _review_context = "; ".join(
            f"Chapter {chapter} step {_failed_step.step_num} ({_failed_step.skill}) "
            f"failed after {_attempts} {failure} attempts"
            for _failed_step, _attempts, _ in _counted
        )
        _details = "\n\n".join(
            f"### {_failed_step.skill}\n" + "\n".join(f"- {_item}" for _item in _hard)
            for _failed_step, _, _hard in _counted
        )
        dispatch_escalation(
            project_dir,
            chapter,
            context=_review_context,
            details=_details or None,
            failing_skill=_counted[0][0].skill,
        )
        log.error(
            "chapter_step_escalation",
            chapter=chapter,
            step=_counted[0][0].step_num,
            skill=_counted[0][0].skill,
            skills=_skills,
            failure=failure,
            attempts=[_attempts for _, _attempts, _ in _counted],
            attempts_by_skill={
                _failed_step.skill: _attempts for _failed_step, _attempts, _ in _counted
            },
        )
        _checkpoint_context = (
            f"{_review_context}. See audits/escalation-{chapter}-report.md for analysis."
        )
    else:
        _count = count if count is not None else state.increment_retry(chapter, step.skill)
        dispatch_escalation(
            project_dir,
            chapter,
            context=f"Chapter {chapter} step {step.step_num} ({step.skill}) failed after {_count} {failure} attempts",
            details=state.get_retry_feedback(_retry_key(chapter, step.skill))
            or state.get_retry_feedback(f"ch{chapter}-{step.skill}"),
            failing_skill=step.skill,
        )
        log.error(
            "chapter_step_escalation",
            chapter=chapter,
            step=step.step_num,
            skill=step.skill,
            failure=failure,
            attempts=_count,
        )
        _checkpoint_context = (
            f"Chapter {chapter} step {step.step_num} ({step.skill}) "
            f"failed after {_count} {failure} attempts. "
            f"See audits/escalation-{chapter}-report.md for analysis."
        )
    set_checkpoint(
        state,
        CheckpointType.ESCALATION,
        chapter=chapter,
        artifact=f"audits/escalation-{chapter}-report.md",
        context=_checkpoint_context,
        failed_skills=_skills,
        source=source,
    )
    return True


def _reset_retries(state: PipelineState, step: ChapterStep, chapter: int) -> None:
    """Clear retry count after a successful step."""
    state.reset_retry(chapter, step.skill)
    # 累积历史同清（门 PASS 面已清——此处兜底 pipeline-内部步等不经门 PASS
    # pop 的成功路径；幂等）。
    _failure_history_map(state).pop(_retry_key(chapter, step.skill), None)


# ---------------------------------------------------------------------------
# Progress materialization from trace (Task 12: MARK_DONE events)
# ---------------------------------------------------------------------------


def _auto_rebuild_progress_if_stale(  # pyright: ignore[reportUnusedFunction] -- called from cli.py:cmd_resume (local import; pyright false positive)
    project_dir: Path,
) -> None:
    """Detect (but no longer rebuild) stale progress.json on pipeline resume.

    spec #37 F630 ruling (b): the zero-producer materialize rebuild is
    removed — it would overwrite dispatcher/G3-written keys with an
    all-pending shell. Staleness is logged for operators instead.
    """
    progress_path = project_dir / "progress.json"
    trace_dir = project_dir / "trace"

    if not trace_dir.exists():
        return

    trace_events = list(trace_dir.glob("*.jsonl"))
    if not trace_events:
        return

    if not progress_path.exists():
        # spec #37 F630 ruling (b): rebuild call sites removed — trace has
        # zero INIT/MARK_DONE producers, so materialization would rebuild an
        # all-pending shell over dispatcher/G3-written keys.
        log.warning("progress_missing_no_auto_rebuild", project_dir=str(project_dir))
        return

    # Check staleness: trace has newer events than progress.json
    trace_mtime = max(p.stat().st_mtime for p in trace_events)
    if trace_mtime > progress_path.stat().st_mtime:
        log.info("progress_stale_detected_no_rebuild")


# ---------------------------------------------------------------------------
# Observability: per-step timing (Task 11a)
# ---------------------------------------------------------------------------


def _record_step_timing(state: PipelineState, skill: str, elapsed: float) -> None:
    """Record wall-clock elapsed time for a dispatched skill.

    Appends *elapsed* (seconds) to ``state.chapter_loop.step_timings[skill]``
    so ``_print_timing_summary`` can report per-skill statistics at chapter
    completion.
    """
    timings = state.chapter_loop.step_timings
    if skill not in timings:
        timings[skill] = []
    timings[skill].append(elapsed)


def _print_timing_summary(state: PipelineState) -> None:
    """Print per-skill timing summary at end of pipeline chapter.

    Reports calls, average, min, and max elapsed seconds for each skill
    that was executed during the chapter.
    """
    timings = state.chapter_loop.step_timings
    if not timings:
        return
    log.info("timing_summary_header", chapter=state.chapter_loop.current_chapter)
    for skill in sorted(timings):
        times = timings[skill]
        if not times:
            continue
        avg = sum(times) / len(times)
        mn = min(times)
        mx = max(times)
        log.info(
            "timing_summary_row",
            skill=skill,
            calls=len(times),
            avg_seconds=round(avg, 1),
            min_seconds=round(mn, 1),
            max_seconds=round(mx, 1),
        )


# ---------------------------------------------------------------------------
# Word count stability check (Task 11b)
# ---------------------------------------------------------------------------


def _audit_routed_settle_redispatch_entry(chapter: int) -> dict[str, object]:
    """Queue entry for the post-revision settle re-dispatch.

    checkpoint_type MUST be ``CheckpointType.PER_CHAPTER.value`` — the
    queue consumer resolves DERIVED_TRUTH_MAP by the enum value
    ("per-chapter", hyphenated). probe4 ch1: a hand-typed "per_chapter"
    missed the map key and the entry was dropped as unknown_type, so the
    post-revision settle silently never ran (live truth kept pre-revision
    facts; criterion E broken at its execution half).
    """
    return {
        "skill": "shenbi-state-settling",
        "checkpoint_type": CheckpointType.PER_CHAPTER.value,
        "chapter": chapter,
        "feedback": (
            f"Re-settle after chapter {chapter}'s audit-routed "
            "revision: the live truth files still carry the "
            "PRE-revision settlement."
        ),
    }


def _check_word_count_bounds(chapter_text: str, project_dir: Path | None = None) -> list[str]:
    """Chapter word count bounds check (WARN-only observability).

    Bounds come from the project's genre-config ``chapter_word`` min/max
    (probe3 P1: this checker ran its own 4000/15000 regime while the G4
    drafting gate floored on the config default — under a 1700-default genre
    every chapter WARNed below 4000). Falls back to the legacy constants
    when the config is absent.

    Args:
        chapter_text: The full chapter prose text.
        project_dir: Project root carrying genre-config.json (optional).

    Returns:
        List of issue strings (empty if within bounds).
    """
    from shenbi.gates.shared import chapter_word_min_max, total_chars_md_text

    issues: list[str] = []
    mn, mx = chapter_word_min_max(project_dir)
    floor = mn if mn is not None else 4000
    ceiling = mx if mx is not None else 15000
    # spec #72 口径统一: total_chars (meta/marker-stripped), not CJK-only raw
    wc = total_chars_md_text(chapter_text)
    if wc < floor:
        issues.append(f"G4.word_count:below_floor -- {wc} chars (min {floor})")
    if wc > ceiling:
        issues.append(f"G4.word_count:above_ceiling -- {wc} chars (max {ceiling})")
    return issues


# ---------------------------------------------------------------------------
# 10e: World file freshness check
# ---------------------------------------------------------------------------


def _write_resonance_shadow_summary(state: PipelineState, project_dir: Path, chapter: int) -> None:
    """Spec #106 T3a: volume-boundary resonance shadow sink (would-route
    summary + trend completeness aggregate row). Fire-and-forget.
    """
    from shenbi.pipeline.triggers import is_volume_boundary

    if not is_volume_boundary(chapter, project_dir):
        return
    from shenbi.pipeline.resonance_policy import write_volume_resonance_summary

    try:
        write_volume_resonance_summary(project_dir, state, chapter)
    except (
        OSError,
        UnicodeDecodeError,
    ):  # audit-T3 M5: corrupt trend file must not break chapter close
        log.warning("resonance_shadow_summary_failed", chapter=chapter)


def _check_world_file_freshness(project_dir: Path, chapter: int) -> None:
    """Check if locations.md needs updating at volume boundaries."""
    from shenbi.pipeline.triggers import is_volume_boundary

    if not is_volume_boundary(chapter, project_dir):
        return

    locations_path = project_dir / "world" / "locations.md"
    if not locations_path.exists():
        return

    # Compare against location terms from the last 10 chapters (spec #86 T1:
    # the old SCR loop is now a single-function extraction, no disk cache).
    from shenbi.pipeline.scr_extractor import recent_location_terms

    recent_locations = recent_location_terms(project_dir, chapter)

    current_locations_text = locations_path.read_text(encoding="utf-8")
    missing = [loc for loc in recent_locations if loc not in current_locations_text]
    if missing:
        log.warning(
            "world_file_stale_locations",
            chapter=chapter,
            missing_locations=missing[:10],
        )


def _auto_settle_parallel(state: PipelineState, project_dir: Path, chapter: int) -> bool | str:
    """--auto parallel post-draft settling (F341): when state-settle review is
    not required, commit staging truth + clear staging, NO checkpoint.

    Returns True when the auto-commit ran; False when a review is required
    (caller raises the STATE_SETTLE checkpoint); a str when facts_ops
    application rejected (audit-T8 M11 — caller raises the checkpoint with
    the rejection as context; staging preserved for the settle retry).
    """
    from shenbi.pipeline.checkpoint import STAGING_DIR, clear_staging

    if state.config.state_settle_review_required:
        return False
    # spec #80 T8: facts_ops 先验——拒收在任何写之前中止（零写入、staging
    # 保留），拒收消息上抛供 checkpoint context（audit-T8 M11）。
    _rejection = apply_settle_facts_ops(state, project_dir, "shenbi-state-settling", chapter)
    if _rejection is not None:
        return _rejection
    # spec #83 §11 清除点 2（摄取点一：重派/并行路径成功摄取后）
    _get_chapter_state(state, chapter).declarations_stale = False
    staging_truth = project_dir / STAGING_DIR / "truth"
    if staging_truth.exists():
        # sidecar via the shared contract-driven helper (audit-T5 C3; final
        # review I2: one mechanism across all commit sites, no inline glob)
        staged = sorted(staging_truth.glob("*.md")) + [
            project_dir / STAGING_DIR / t
            for t in staged_decisions_targets(project_dir, "shenbi-state-settling", chapter)
        ]
        for src in staged:
            dst = project_dir / "truth" / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            safe_write(dst, src.read_bytes())
        log.info(
            "staging_auto_committed_state_settle",
            chapter=chapter,
            files=len(staged),
        )
    else:
        log.warning("staging_auto_commit_skipped_no_truth", chapter=chapter)
    clear_staging(project_dir)
    return True


#: spec #82 T0 — declared-label wordlists for the completion-time snapshot.
#: Wordlist-external values are kept raw (consumers apply the shared cold
#: predicate, which treats wordlist-external as cold) and logged WARN.
DECLARED_WORDLISTS: dict[str, frozenset[str]] = {
    "emotion_tone": frozenset({"悲", "喜", "怒", "惧", "平"}),
    "张力拍档位": frozenset({"微", "章", "大"}),
    "payoff档": frozenset({"小", "中", "大"}),
    "章尾钩型": frozenset({"悬念钩", "危机钩", "情感钩", "反转钩", "账目钩", "信物钩", "对位钩"}),
}


def _shadow_route_g4(
    state: PipelineState,
    project_dir: Path | str,
    g4: dict[str, Any],
    *,
    chapter: int,
    skill: str,
    rk: str,
) -> tuple[dict[str, Any], list[str] | None]:
    """Spec #82 T3 shadow demotion routing — the ONE implementation shared
    by every G4 consumption site (audit-T3/C1 re-land + I2/I3).

    Returns (possibly rewritten g4, post-demotion remaining must_fix or
    None when no demotion happened — caller feeds remaining to the
    classifier instead of the raw list). All-demoted → PASS-with-warnings
    rewrite + retry_feedback cleanup + manifest re-record (the raw FAIL was
    already logged by run_gate_g4; latest-wins append).
    """
    if gate_passed(g4):
        return g4, None
    demoted, remaining = demote_must_fix(Path(project_dir), g4.get("must_fix", []))
    for dw in demoted:
        log.warning("shadow_gate_demoted", chapter=chapter, skill=skill, item=dw)
        emit_shadow_warn_trace(project_dir, chapter, dw)
    if not demoted:
        return g4, None
    if not remaining:
        _clear_retry_feedback(state, rk)
        rewritten = {**g4, "status": GateStatus.PASS.value, "must_fix": []}
        from shenbi.gates.gate_manifest import record_gate_result

        record_gate_result(Path(project_dir), "chapter_loop", chapter, skill, "G4", rewritten)
        return rewritten, []
    return {**g4, "must_fix": list(remaining)}, list(remaining)


def _snapshot_declared(project_dir: Path, chapter: int) -> dict[str, Any]:
    """Completion-time declared-label snapshot (spec #82 T0) — pure read.

    Freezes the labels that passed the gate: the plan's declaration lines plus
    this chapter's volume_map node markers (轮回触点◆ etc. — T6's data base,
    produced by the outline, not the memo). Follower members snapshot through
    the same function at the leader's completion moment (#83 T5 seam).
    """
    d: dict[str, Any] = {}
    plan = project_dir / "plans" / f"chapter-{chapter}-plan.md"
    if plan.is_file():
        text = plan.read_text(encoding="utf-8")
        # 真实形态（plan 审查 C1）：`**payoff 拍**: 类型｜轴(债)｜中兑现` — 档位在「X兑现」
        for key, pat in (
            ("emotion_tone", r"^emotion_tone[：:]\s*(\S+)"),
            # 兼容裸/加粗形态（**章尾张力拍**: ch36:78 实存）；档位取 [微|章|大] 首匹配
            ("张力拍档位", r"^[-* ]*\*{0,2}章尾张力拍\*{0,2}[：:]\s*\[?(微|章|大)"),
            ("payoff档", r"\*{0,2}payoff\s*拍\*{0,2}[：:].*?(小|中|大)兑现"),
            ("章尾钩型", r"^章尾钩型[：:]\s*(\S+)"),
        ):
            m = re.search(pat, text, re.MULTILINE)
            if m:
                val = m.group(1).strip()
                d[key] = val
                if key in DECLARED_WORDLISTS and val not in DECLARED_WORDLISTS[key]:
                    log.warning(
                        "snapshot_wordlist_external",
                        chapter=chapter,
                        key=key,
                        value=val,
                    )
        d["金句位燃"] = bool(re.search(r"^金句位[：:]\s*燃", text, re.MULTILINE))
    markers: list[str] = []
    vm = project_dir / "outline" / "volume_map.md"
    if vm.is_file():
        for line in vm.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\|\s*第(\d+)章", line)
            if m and int(m.group(1)) == chapter:
                markers = re.findall(r"[一-龥A-Za-z]+◆", line)
                break
    d["节点标记集"] = markers
    return d


def _complete_chapter(state: PipelineState, chapter: int) -> bool:
    """Advance to the next chapter, optionally setting a per-chapter checkpoint.

    Returns True when a per-chapter checkpoint is set — or when a checkpoint
    raised earlier in the same orchestration round is still pending, it is
    retained as-is (the hard-gate adjudication takes precedence over the
    per-chapter review; spec #126) — False when automatic advancement is
    configured.
    """
    project_dir = Path(state.project_dir)
    # z11 R3 (F1309/F1313): fail-closed product-contract check at chapter
    # completion — a project whose bookkeeping is a scorer shell or that has
    # no token ledger is a real contract violation, not a bypass case.
    from shenbi.exceptions import ProductContractError
    from shenbi.pipeline.product_contracts import check_product_contracts

    violations = check_product_contracts(project_dir)
    if violations:
        raise ProductContractError("; ".join(violations))
    key = str(chapter)
    cs = state.chapter_loop.chapter_states.get(key)
    if cs is None:
        cs = ChapterState()
        state.chapter_loop.chapter_states[key] = cs
    cs.status = ChapterStatus.COMPLETE

    # spec #82 T0: freeze declared labels for every bundle member at
    # completion (leader + followers share one completion moment; #83 T5
    # routes its batch status write through the same per-chapter function).
    for member in bundle_chapters(project_dir, chapter):
        mkey = str(member)
        mcs = state.chapter_loop.chapter_states.setdefault(mkey, ChapterState())
        if not mcs.declared:
            mcs.declared = _snapshot_declared(project_dir, member)
        # spec #83 T5: batch status write（#82 T0 预留接口注释位）——修 18/18
        # 假 pending；status 写点原本仅 leader 一处（:2160），游标跳过 follower
        mcs.status = ChapterStatus.COMPLETE
        # spec #83 T4：打摆连击复位=仅章推进（bundle 全员各自复位；升级/熔断/
        # 成功重派不复位——跨熔断持久连击是病理本体）
        for k in [
            k for k in state.chapter_loop.streak_monitor_rewinds if k.startswith(f"ch{member}-")
        ]:
            state.chapter_loop.streak_monitor_rewinds.pop(k, None)

    # F368 residual (spec #69 T5): chapter-close sweep — a finished chapter's
    # corrective feedback must not leak into later dispatch cycles. The dash
    # terminator in _retry_key scopes the prefix (ch1- never matches ch10-).
    prefix = f"ch{chapter}-"
    state.clear_retry_feedback_prefix(prefix)
    _fh = getattr(state.chapter_loop, "retry_failure_history", None)
    if _fh:
        for stale in [k for k in _fh if k.startswith(prefix)]:
            _fh.pop(stale)

    # 10e: Check world file freshness at volume boundaries
    _check_world_file_freshness(project_dir, chapter)

    # spec #106 T3a: volume-boundary resonance shadow sink (would-route
    # summary + trend completeness aggregate -> truth/resonance_shadow.md).
    _write_resonance_shadow_summary(state, project_dir, chapter)

    # 11a: Print per-step timing summary at chapter completion
    _print_timing_summary(state)

    # Task 7 + C10 spec #36 T4 (T402/F1115): the token summary and the
    # node-level cost report share ONE parse of the whole token ledger (each
    # used to parse it here). The report itself is fail-safe.
    from shenbi.cost.ledger import TokenLedger
    from shenbi.cost.report import write_report

    token_summary = TokenLedger(project_dir).summarize()
    print_token_summary(state, summary=token_summary)
    write_report(project_dir, summary=token_summary)

    # spec #72 3b-②: bundle-atomic cursor advance — the leader's loop ran
    # planning/drafting/split for BOTH chapters; the follower must not re-run
    # them (steps_done carries no skip consumer, so the cursor jumps instead).
    state.chapter_loop.current_chapter = chapter + len(bundle_chapters(project_dir, chapter))
    state.chapter_loop.step_index = 0
    state.chapter_loop.current_step = ""

    if state.chapter_loop.per_chapter_review_enabled:
        # spec #126: a checkpoint raised earlier in this orchestration round
        # (e.g. the resonance_pending ESCALATION from _wave_close_for_n) must
        # not be overwritten by the generic per-chapter review — the human
        # would lose the hard-gate adjudication request ("章节不得静默过关").
        # Cursor already advanced above; retain the pending checkpoint and
        # report "review needed" (same contract as setting PER_CHAPTER).
        if is_at_checkpoint(state):
            log.warning(
                "per_chapter_deferred_by_checkpoint",
                chapter=chapter,
                checkpoint=state.pending_checkpoint.type.value,
            )
            return True
        set_checkpoint(
            state,
            CheckpointType.PER_CHAPTER,
            chapter=chapter,
            context=(
                f"Chapter {chapter} complete. Review before proceeding to chapter {chapter + 1}."
            ),
        )
        return True
    return False


def _find_current_volume(chapter: int, volume_boundaries: set[int]) -> int | None:
    """Return the volume index (0-based) that *chapter* belongs to.

    *volume_boundaries* is a set of last-chapter numbers per volume (from
    ``read_volume_boundaries``). Returns ``None`` when boundaries are empty or
    *chapter* lies beyond the last boundary.
    """
    if not volume_boundaries:
        return None
    sorted_boundaries = sorted(volume_boundaries)
    for idx, boundary in enumerate(sorted_boundaries):
        if chapter <= boundary:
            return idx
    return None  # chapter beyond last boundary


def _check_volume_completion(project_dir: Path, current_volume: int | None, chapter: int) -> bool:
    """Check whether the current volume's objective has been met.

    Stub: returns True (volume objective met) when *current_volume* is None;
    otherwise checks for a ``context/volume-{n}-complete.json`` marker file.
    """
    if current_volume is None:
        return True
    marker = project_dir / "context" / f"volume-{current_volume}-complete.json"
    return marker.exists()


def _check_soft_fail_escalation(state: PipelineState, project_dir: Path, chapter: int) -> None:
    """Consume soft-fail-tracker escalation and route to check_escalation.

    Spec 22 E32: the trackers detected transition/fatigue drift but the signal
    was orphaned. This wires it to the existing ``check_escalation`` consumer
    using its real signature. When any tracker has crossed its threshold AND
    ``check_escalation`` fires >=1 signal, dispatch escalation-review via the
    existing ``dispatch_escalation`` path.
    """
    from shenbi.pipeline._shared import read_volume_boundaries

    any_escalated = any(
        len(t.occurrences) >= t.escalation_threshold
        for t in state.chapter_loop.soft_fail_trackers.values()
    )
    if not any_escalated:
        return

    # Gather check_escalation inputs (real signature).
    resonance_scores: list[float] = [
        float(s) for s in _get_recent_resonance_scores(project_dir, chapter, window=5)
    ]
    sensitivity_blocking = any(
        "sensitivity" in (cid or "").lower()
        for cid, t in state.chapter_loop.soft_fail_trackers.items()
        if len(t.occurrences) >= t.escalation_threshold
    )
    # Check if volume boundary is met by reading volume_map.md
    volume_boundaries = read_volume_boundaries(project_dir)
    current_volume = _find_current_volume(chapter, volume_boundaries)
    volume_objective_met = _check_volume_completion(project_dir, current_volume, chapter)
    # regeneration_attempts: max per-step retry count currently in flight.
    regeneration_attempts = max(state.chapter_loop.retry_counts.values(), default=0)

    signals = check_escalation(
        resonance_scores=resonance_scores,
        sensitivity_blocking=sensitivity_blocking,
        volume_objective_met=volume_objective_met,
        regeneration_attempts=regeneration_attempts,
    )
    if not signals:
        log.info(
            "soft_fail_escalation_no_signals",
            chapter=chapter,
            scores=resonance_scores,
        )
        return

    log.warning(
        "soft_fail_escalation_triggered",
        chapter=chapter,
        signals=[{"trigger": s.trigger, "detail": s.detail} for s in signals],
    )
    # dispatch_escalation's real signature is (project_dir, chapter, context="").
    # It has no `reason=` / `signals=` kwargs. Write the signals to a sidecar
    # file the escalation skill can read, then dispatch with context pointing
    # to that file.
    from dataclasses import asdict

    signals_path = project_dir / "context" / f"chapter-{chapter}-escalation-signals.json"
    safe_write(
        signals_path,
        json.dumps([asdict(s) for s in signals], ensure_ascii=False, indent=2),
    )
    dispatch_escalation(
        project_dir,
        chapter,
        context=f"Soft-fail escalation triggered. Signals at: {signals_path}",
    )


def _advance(
    state: PipelineState,
    step_idx: int,
    step: ChapterStep,
    chapter: int,
    project_dir: Path | None = None,
) -> bool:
    """Bump the step cursor and set checkpoint if the step has one.

    Returns True if a checkpoint was raised or the chapter completed;
    False if the step simply advanced with no human action needed.

    Checkpoint suppression (--auto mode): when the corresponding config
    flag is False the checkpoint is silently skipped, staging files are
    auto-committed to their final paths, and the cursor advances as if
    it were a non-checkpoint step.
    """
    if project_dir is None:
        project_dir = Path(state.project_dir)

    state.chapter_loop.step_index = step_idx + 1
    # Explicitly set current_step alongside step_index (Task 17-13 root cause fix).
    # Previously current_step was left as "" here, creating a corruption window
    # between _advance and the next run_chapter_step call. On crash-resume,
    # step_index would be advanced but current_step empty, causing the pipeline
    # to lose track of which step to resume.
    next_idx = step_idx + 1
    if next_idx < len(CHAPTER_STEPS):
        state.chapter_loop.current_step = CHAPTER_STEPS[next_idx].skill
    else:
        state.chapter_loop.current_step = "chapter_complete"

    if step.checkpoint is not None:
        # Honour --auto suppression flags so automated runs aren't
        # blocked on every chapter-memo / state-settle.
        cfg = state.config
        if step.checkpoint == CheckpointType.CHAPTER_MEMO and not cfg.chapter_memo_review_required:
            # Auto mode: commit staging immediately since no human review
            from shenbi.pipeline.checkpoint import commit_staging, clear_staging

            target = resolve_chapter_path(step.output_path, chapter)
            batch = [target] + staged_decisions_targets(project_dir, step.skill, chapter)
            # spec #72: dual-memo bundle — the follower memo + sidecar join
            # the same commit batch (audit-T5 silent-destroy prevention).
            if step.skill in _BUNDLE_DISPATCH_SKILLS:
                for n in bundle_chapters(project_dir, chapter)[1:]:
                    batch.append(resolve_chapter_path(step.output_path, n))
                    batch += staged_decisions_targets(project_dir, step.skill, n)
            try:
                commit_staging(project_dir, batch)
                log.info("staging_auto_committed", chapter=chapter, target=target)
            except FileNotFoundError:
                log.warning("staging_auto_commit_skipped_no_file", chapter=chapter, target=target)
            clear_staging(project_dir)  # Fix: clean staging after auto-commit
            # Fall through to chapter-completion check (no checkpoint raised)
        elif (
            step.checkpoint == CheckpointType.STATE_SETTLE and not cfg.state_settle_review_required
        ):
            # spec #80 T8: facts_ops 先验——拒收在任何写之前中止（零写入、
            # staging 保留），改走 checkpoint 升起分支供 settle 重试。
            _rejection = apply_settle_facts_ops(state, project_dir, step.skill, chapter)
            if _rejection is None:
                # spec #83 §11 清除点 2（摄取点二：串行 settle 自动提交路径成功后）
                _get_chapter_state(state, chapter).declarations_stale = False
            if _rejection is not None:
                _raise_staging_checkpoint(
                    state,
                    step,
                    chapter,
                    project_dir,
                    artifact=(
                        resolve_chapter_path(step.output_path, chapter)
                        if step.output_path
                        else f"chapter-{chapter}/{step.name}"
                    ),
                    context=f"settle 双写 facts_ops 拒收：{_rejection}",
                )
                return True
            from shenbi.pipeline.checkpoint import STAGING_DIR, clear_staging

            staging_truth = project_dir / STAGING_DIR / "truth"
            if staging_truth.exists():
                staged = sorted(staging_truth.glob("*.md")) + [
                    project_dir / STAGING_DIR / t
                    for t in staged_decisions_targets(project_dir, step.skill, chapter)
                ]
                for src in staged:
                    dst = project_dir / "truth" / src.name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    safe_write(dst, src.read_bytes())
                log.info(
                    "staging_auto_committed_state_settle",
                    chapter=chapter,
                    files=len(staged),
                )
            else:
                log.warning("staging_auto_commit_skipped_no_truth", chapter=chapter)
            clear_staging(project_dir)  # Fix: clean staging after auto-commit
            # Fall through to chapter-completion check (no checkpoint raised)
        else:
            _raise_staging_checkpoint(
                state,
                step,
                chapter,
                project_dir,
                artifact=(
                    resolve_chapter_path(step.output_path, chapter)
                    if step.output_path
                    else f"chapter-{chapter}/{step.name}"
                ),
                context=f"Review {step.name} for chapter {chapter}",
            )
            return True

    if state.chapter_loop.step_index >= len(CHAPTER_STEPS):
        return _complete_chapter(state, chapter)
    return False


def _run_context_assembly(project_dir: Path, chapter: int) -> None:
    """Materialize the three-route context package for the chapter.

    Calls :func:`assemble_context` + :func:`write_context_file` from
    ``context_assemble``. Closing spec §3.1 Gap 1: the previous body wrapped
    everything in a try/except that only logged a warning, so a throw from
    ``write_context_file`` left NO context file on disk and the pipeline
    silently continued. This version adds a mandatory post-check that verifies
    the file exists and writes a minimal Route-C fallback if it does not.
    """
    plan_path = f"plans/chapter-{chapter}-plan.md"
    context_path = project_dir / "context" / f"chapter-{chapter}-context.md"
    # C30 T1602/F358: plan-existence guard. Without it an early assembly
    # trigger ran a doomed pass (assemble throws on the missing plan) and
    # the hard post-check below then wrote a discarded minimal fallback —
    # one wasted assembly + one wasted write per chapter.
    if not (project_dir / plan_path).exists():
        log.error("assembly_skipped_no_plan", chapter=chapter, plan=plan_path)
        return
    try:
        from shenbi.pipeline.context_assemble import (
            assemble_context,
            write_context_file,
        )

        pkg = assemble_context(project_dir, plan_path)
        out = write_context_file(project_dir, chapter, pkg)
        log.info(
            "context_assembled_for_chapter",
            chapter=chapter,
            sections=len(pkg.sections),
            total_tokens=pkg.total_tokens,
            output=str(out),
        )
    except Exception as e:
        log.warning("context_assembly_failed", chapter=chapter, error=str(e), exc_info=True)

    # HARD VERIFY (Gap 1 fix): output file must exist regardless of the try/except.
    if not context_path.exists() or context_path.stat().st_size == 0:
        log.error("context_assembly_no_output", chapter=chapter)
        _write_minimal_context_fallback(project_dir, chapter)


def _write_minimal_context_fallback(project_dir: Path, chapter: int) -> None:
    """Write a minimal Route-C-only context when full assembly failed.

    Uses :func:`safe_write` (atomic + locked) so the fallback itself cannot be
    half-written. Inlines the Route C fixed-rule retrieval to avoid importing
    the private ``_route_c`` from ``context_assemble``.
    """
    from shenbi.safe_write import safe_write

    project_dir = Path(project_dir)
    # Route C: inline fixed-rule retrieval (same as _route_c in context_assemble)
    _ROUTE_C_FILES: list[tuple[str, str]] = [
        ("truth/book_spine.md", "book_spine"),
        ("truth/audit_drift.md", "audit_drift"),
        ("style/style_profile.md", "style_profile"),
    ]
    _ROUTE_C_MAX_CHARS = 2000
    entries: list[dict[str, object]] = []
    for fname, label in _ROUTE_C_FILES:
        p = project_dir / fname
        if p.exists():
            entries.append(
                {
                    "source": f"route-c:{label}",
                    "weight": 0.6,
                    "text": p.read_text(encoding="utf-8")[:_ROUTE_C_MAX_CHARS],
                    "id": label,
                }
            )
    body = "\n\n".join(str(e.get("text", "")) for e in entries) or (
        "## Context (Minimal Fallback)\n\n"
        "Full context assembly failed; only Route C fixed rules available.\n"
    )
    out = project_dir / "context" / f"chapter-{chapter}-context.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    safe_write(out, body)


def _parse_high_anchor_count(report_path: Path) -> int:
    """Count high-confidence anchors declared in the report's anchors block."""
    import re as _re

    if not report_path.exists():
        return 0
    match = _re.search(r"anchors:\s*high=(\d+)", report_path.read_text(encoding="utf-8"))
    return int(match.group(1)) if match else 0


def parse_resonance_score(report_path: Path) -> int | None:
    """Extract resonance score from a review-resonance audit report.

    T1201 (spec #45 R1): the fence envelope (```verdict block, ``共振: N/100``)
    is the authoritative channel; forged score patterns in quoted chapter
    text cannot be adopted. Legacy pre-fence reports degrade to the last
    non-quote match of the former patterns.
    """
    from shenbi.gates.g4.verdict_fence import match_score_scoped

    if not report_path.exists():
        return None
    text = report_path.read_text(encoding="utf-8")

    score = match_score_scoped(text)
    if score is not None:
        return score

    # Legacy: YAML frontmatter resonance_score (non-quote machine block).
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            try:
                fm = yaml.safe_load(parts[1]) or {}
                score = fm.get("resonance_score")
                if isinstance(score, int):
                    return score
            except Exception:
                # YAML frontmatter parse error — score not retrievable from
                # this format, fall through with a WARN below.
                pass

    log.warning("resonance_score_unparseable", path=str(report_path))
    return None


def build_resonance_trend_row(chapter: int, overall: int) -> str:
    """Build a 9-column markdown table row for resonance_trend.md.

    Column layout is the TREND_COLUMNS contract (pipeline/_shared.py, spec
    #93 T5; prose authority: skills/shenbi-review-resonance/SKILL.md): a
    bare ``{N}`` key — NOT ``Ch{N}`` — so framework and skill writers dedup
    onto the same row (SDD #21 R1; whole-cell key comparison makes
    ``Ch55 != 55`` two rows). parse_resonance_scores reads
    cells[TREND_OVERALL_IDX]; compute_drift's parse_trend is header-name
    driven.

    Only the overall score (cs.resonance_score, an int) is available here;
    the upstream parser parse_resonance_score (this module) returns
    int|None with no per-dimension breakdown. Columns without data use "-"
    placeholders so the column count stays at 9 (confidence column mirrors
    the skill's "-" convention; the last cell is blank like the skill's).
    The caller persists this row with mode="insert_markdown_row" so a
    skill-written rich row for the same chapter is never clobbered by this
    placeholder row.
    """
    from shenbi.pipeline._shared import TREND_COLUMNS

    cells: list[str] = []
    for name in TREND_COLUMNS:
        if name == "chapter":
            cells.append(str(chapter))
        elif name == "overall":
            cells.append(str(overall))
        elif name == "human_overridden":
            cells.append("")  # blank like the skill's convention
        else:
            cells.append("-")  # placeholder: role + 4 dimensions + confidence
    return "| " + " | ".join(cells) + " |"


# ---------------------------------------------------------------------------
# Adaptive triggering (spec §6.1 steps 9, 19-20 / Phase 4.2)
# ---------------------------------------------------------------------------


def _get_recent_resonance_scores(project_dir: Path, chapter: int, window: int = 3) -> list[int]:
    """Collect resonance scores from the most recent *window* audit reports.

    Reads ``audits/chapter-N-resonance.md`` for chapters
    ``[chapter - window + 1, chapter]``. Missing or unparseable reports are
    skipped (returns whatever could be collected).
    """
    scores: list[int] = []
    for ch in range(max(1, chapter - window + 1), chapter + 1):
        report_path = project_dir / "audits" / f"chapter-{ch}-resonance.md"
        score = parse_resonance_score(report_path)
        if score is not None:
            scores.append(score)
    return scores


def any_audit_has_findings(state: PipelineState) -> bool:
    """Check if any audit reported findings needing revision.

    Scans audit files for BLOCKING or FAIL markers.
    """
    project_dir = Path(state.project_dir)
    chapter = state.chapter_loop.current_chapter

    # Scan list derives from the step table (single source): each fixed audit
    # skill's convention path plus the reports its contract declares for this
    # chapter (group-* skills write several per-dimension reports — the
    # convention single path is a phantom for them, F340/F369, spec #27 T5).
    from shenbi.pipeline.audit_layer import audit_relative_path, audit_report_paths

    fixed = [step for step in CHAPTER_STEPS if getattr(step, "is_audit", False)]
    names = {audit_relative_path(chapter, step.skill) for step in fixed}
    names |= {
        rel
        for step in fixed
        for rel in audit_report_paths(chapter, step.skill)
        if f"chapter-{chapter}-" in rel
    }
    # genre-activated audits (era/fanfic/highpoint/...) dispatch through the
    # activation matrix — include their families too
    for skill in GENRE_ACTIVATION_MATRIX.values():
        names.add(audit_relative_path(chapter, skill))
    for rel in sorted(names):
        af = project_dir / rel  # audit_relative_path already carries audits/
        if af.exists():
            text = af.read_text(encoding="utf-8")
            # F370: precise marker match, not bare substring (prose mentions
            # of FAIL/BLOCKING must not trigger) — shared vocab with the
            # per-skill cascade history counting below.
            if _BLOCKING_MARKER_RE.search(text):
                return True
    return False


def _should_run_step(state: PipelineState, step: ChapterStep) -> bool:
    """Determine if a step should run based on its conditional gates.

    Steps with ``conditional=False`` always run.
    Steps with ``conditional=True`` are gated by skill-specific conditions.

    NOTE: escalation-review is NOT gated here -- it is dispatched reactively
    by revision_router.dispatch_escalation (see Spec 5).
    """
    if not step.conditional:
        return True

    if step.is_revision:
        return any_audit_has_findings(state)

    # Other conditional steps default to running
    return True


# ---------------------------------------------------------------------------
# Revision routing helpers (spec §6.3, W3T5)
# ---------------------------------------------------------------------------

_CAP_ESCALATED_KEY = "revision_cap_escalated"
_REVISION_ROUTE_KEY = "revision_route"


def _get_chapter_state(state: PipelineState, chapter: int) -> ChapterState:
    """Return the ChapterState for *chapter*, creating it if absent."""
    key = str(chapter)
    cs = state.chapter_loop.chapter_states.get(key)
    if cs is None:
        cs = ChapterState()
        state.chapter_loop.chapter_states[key] = cs
    return cs


def _pre_settle_guard(
    state: PipelineState, project_dir: Path | str, chapter: int
) -> tuple[list[str], list[str]]:
    """Spec #83 §10 row 4 pure predicate: stale- declarations pre-settle gate.

    Returns (demoted_warn_texts, hard_items); routing belongs to the three
    call sites (parallel block / cli pending-queue / serial generic dispatch
    — each mirrors its own existing failure-routing precedent). Belt-and-
    suspenders semantics: the happy path clears stale at revalidation-green
    (same block), so the visible windows are escalation/continue flows,
    PASS-with-warnings re-settle queues, checkpoint redo, and crash resume.
    """
    if not _get_chapter_state(state, chapter).declarations_stale:
        return [], []
    items = [
        f"G4.ss.stale_declarations:chapters/chapter-{chapter}.md:"
        "修订后声明面未同步（declarations_stale）——先重跑 hook_match/补声明同步再 settle"
    ]
    demoted, hard = demote_must_fix(Path(project_dir), items)
    for dw in demoted:  # dual channel per _shadow_route_g4 :2081-2082
        log.warning("shadow_gate_demoted", chapter=chapter, skill="shenbi-state-settling", item=dw)
        emit_shadow_warn_trace(project_dir, chapter, dw)
    return demoted, hard


def _create_pre_revision_backup(project_dir: Path, chapter: int) -> None:
    """Create a backup of the chapter file before revision dispatch.

    Copies ``chapters/chapter-N.md`` to ``chapters/chapter-N-pre-rev.md``
    via safe_write (atomic + directory-locked, spec #37). If the chapter file
    does not exist, this is a no-op.

    This ensures the original prose is recoverable even if the revision
    skill incorrectly overwrites the chapter body.

    Args:
        project_dir: Root directory of the novel project.
        chapter: Chapter number.
    """
    chapter_path = project_dir / "chapters" / f"chapter-{chapter}.md"
    if not chapter_path.exists():
        log.debug("pre_rev_backup_skip", chapter=chapter, reason="chapter file does not exist")
        return

    backup_path = project_dir / "chapters" / f"chapter-{chapter}-pre-rev.md"
    # spec #37 T1 inventory: route the backup copy through safe_write (atomic
    # + directory-locked) instead of a bare shutil.copy2.
    safe_write(backup_path, chapter_path.read_bytes())
    log.info("pre_revision_backup_created", chapter=chapter, size=chapter_path.stat().st_size)


#: probe21 adjudication #009 附记: the review-resonance verdict vocabulary's
#: non-blocking-but-unresolved outcome. A pending verdict means the hard gate
#: could NOT evaluate (e.g. its inputs were absent) — never a pass.
RESONANCE_PENDING_RE = re.compile(r"resonance_pending|待人机复核")
_RESONANCE_BLOCKED_RE = re.compile(r"(?<!无)阻断")


def _resonance_report_pending(report_path: Path) -> bool:
    """Verdict-scoped pending detection: prefer the verdict fence, fall back
    to whole text.
    """
    if not report_path.exists():
        return False
    text = report_path.read_text(encoding="utf-8")
    from shenbi.gates.g4.verdict_fence import extract_fence

    fence = extract_fence(text)
    return bool(RESONANCE_PENDING_RE.search(fence if fence is not None else text))


def _resonance_report_blocked(report_path: Path) -> bool:
    """Verdict-scoped role-gate blocked detection (spec #106 T1): the skill's
    校准门 emits 阻断 when overall or a sub-floor is unmet. Fence-scoped like
    pending; prose 阻断 and the negated form 无阻断 never route.
    """
    if not report_path.exists():
        return False
    from shenbi.gates.g4.verdict_fence import extract_fence

    text = report_path.read_text(encoding="utf-8")
    fence = extract_fence(text)
    if fence is None:
        return False
    return bool(_RESONANCE_BLOCKED_RE.search(fence)) and not RESONANCE_PENDING_RE.search(fence)


def _read_integrity_journal(journal: Path) -> list[str] | None:
    """The lines of the integrity journal at *journal*, or None when it cannot be read.

    A journal that is not there is empty. One that cannot be read as text
    (cut off inside a multi-byte character by a crash during the append) is
    logged once, naming the file, and reads as holding nothing: a raise here
    reached the wave's pre-check, its completion filter and its close alike,
    and cut each short on every re-entry.
    """
    if not journal.is_file():
        return []
    try:
        return journal.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("integrity_journal_unreadable", path=str(journal), error=str(exc))
        return None


def _fail_findings_for_reports(report_paths: list[str], project_dir: Path) -> list[str]:
    """Report files carrying FAIL-class post-write findings (spec #109 T4b).

    Returns the offending project-relative report paths (deduped, input
    order). The journal is VOLUMED BY THE WRITTEN FILE'S OWN CHAPTER
    (_append_integrity_findings) — a grouped skill's follower findings live
    in ``.integrity-findings-26.jsonl`` while the first report path is 25:
    the lookup must walk EVERY report path against ITS OWN volume (C1). FAIL
    classification reuses the G4 single source (prefixes + the single WARN
    exception). Nothing raises: a journal that cannot be read holds no hit,
    and a finding over a report that cannot be read is kept.
    """
    import json as _json

    from shenbi.gates.g4.generic import _POST_WRITE_FAIL_PREFIXES  # pyright: ignore[reportPrivateUsage] — G4 FAIL 分类单源（facts/settle_ops.py 的 _write_facts_unlocked 导入先例）

    hits: list[str] = []
    # One read per journal: a grouped skill's several reports share a volume.
    journals: dict[Path, list[str] | None] = {}
    for rel in report_paths:
        m = re.search(r"chapter-(\d+)", rel)
        if m is None:
            continue
        journal = project_dir / "audits" / f".integrity-findings-{m.group(1)}.jsonl"
        if journal not in journals:
            journals[journal] = _read_integrity_journal(journal)
        lines = journals[journal]
        if lines is None:
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                entry = _json.loads(line)
            except _json.JSONDecodeError:
                continue  # torn tail (crash) — same tolerance as the G4 reader
            if str(entry.get("file", "")) != rel:
                continue
            finding = str(entry.get("finding", ""))
            if finding.startswith("G4.pi.fence_imbalance"):
                continue  # the single WARN class
            if any(finding.startswith(p) for p in _POST_WRITE_FAIL_PREFIXES):
                # audit-T5 🟡1: same read-side policy as the G4 reader — the
                # journal is append-only, so a FAIL line for a report that was
                # since rewritten clean must be revalidated away (probe2
                # escalation-1 semantics; the per-id starve_verdict route is
                # already wired in _revalidate_finding).
                from shenbi.gates.g4.generic import _revalidate_finding  # pyright: ignore[reportPrivateUsage] — G4 复验单源

                try:
                    survives = _revalidate_finding(project_dir, rel, finding)
                except (OSError, UnicodeDecodeError) as exc:
                    # The report cannot be read, so whether the finding still
                    # reproduces cannot be told — and it is not pardoned for
                    # that, as the reader keeps a class it cannot map.
                    log.warning(
                        "audit_report_unreadable", path=str(project_dir / rel), error=str(exc)
                    )
                    survives = True
                if survives:
                    if rel not in hits:
                        hits.append(rel)
                    break  # audit-T5 re-review Minor: only a SURVIVING finding
                    # ends the scan — a revalidated-away line must not hide a
                    # later surviving FAIL of a different class on the same rel
    return hits


def _wave_close_for_n(
    state: PipelineState,
    project_dir: Path,
    n: int,
    results: list[DispatchResult],
    skills: list[str],
    cascade_skipped: list[str],
    dispatched_skills: list[str] | None = None,
) -> bool:
    """Per-n audit close for the wave path (spec #109 T3).

    Returns True when the cold-run breaker raised an ESCALATION checkpoint.

    The boundary circle runs first, so its reports join everything below
    (wave 2 already dispatched the genre circle — the audit layer runs with
    an empty genre config). The close then reuses the wave's own file
    surface: per-n consolidation glob + the single-source sensors (the literal
    ``"## BLOCKING Issues"`` H2 probe over DIMENSION reports was dead —
    588 vol1 reports carry zero such H2, spec #109 f).

    *skills* is the wave's roster: on-disk reports are attributed to it by
    file name. *dispatched_skills* is aligned with *results* — the skills the
    wave actually dispatched, fewer than the roster on a re-entry — and
    labels each result's stdout lines; it defaults to *skills*.
    """
    from shenbi.pipeline.parallel_dispatch import (
        build_consolidator_sensors,
        consolidate_review_results,
    )

    run_audit_layer(project_dir, n, {})

    reports = [
        p
        for p in sorted((project_dir / "audits").glob(f"chapter-{n}-*.md"))
        if "review-summary" not in p.name
    ]
    # spec #109 T4b: invalid face computed INLINE from the journal (order-safe
    # — never derived from the per-skill entry loop that runs later). The
    # names come from the on-disk glob, so the disclosure line can only name
    # real product files (re-review N#1).
    invalid_reports = _fail_findings_for_reports([f"audits/{p.name}" for p in reports], project_dir)
    consolidated = consolidate_review_results(
        results,
        n,
        skills=skills,
        project_dir=project_dir,
        cascade_skipped=sorted(set(cascade_skipped)) or None,
        invalid_reports=invalid_reports,
        dispatched_skills=dispatched_skills,
    )
    # spec #12: a report whose G4 FAIL the human accepted rides the close's
    # summary — the acceptance is disclosed where the chapter's audits are
    # read, not only in the state's phase marker.
    _accepted = sorted(
        set(_get_chapter_state(state, n).audit_results.get("g4_redispatch_accepted") or [])
    )
    if _accepted:
        consolidated += "\n".join(
            ["", "## G4 FAIL 已由人接受", ""]
            + [f"- {skill}：该章的 G4 判定为 FAIL，已由人接受，不再重派。" for skill in _accepted]
            + [""]
        )
    safe_write(project_dir / "audits" / f"chapter-{n}-review-summary.md", consolidated)
    blocking_re, _critical_re = build_consolidator_sensors()

    def _blocking_in(p: Path) -> bool:
        # audit-T3 🟡1: an unreadable report must not crash the per-n close
        # loop (poison file → every later n skipped; resume replays into the
        # same raise). Same tolerance as the entry loop's read: a report that
        # cannot be read as text is named once and is no BLOCKING.
        text = read_audit_report(p)
        return text is not None and bool(blocking_re.search(text))

    cs = _get_chapter_state(state, n)
    cs.audit_results["blocking_found"] = ("## BLOCKING Issues" in consolidated) or any(
        _blocking_in(p) for p in reports if p.is_file()
    )
    cs.audit_results["audit_reports"] = [f"audits/{p.name}" for p in reports]

    # F304 per-n: the trend row must exist before the floor check routes.
    _parse_and_persist_resonance(state, project_dir, n, source="parallel_wave")
    route_revision_after_resonance(state, project_dir, n)
    return _record_drift_warnings(state, project_dir, n)


def _wave_audit_entry(
    task_success: bool, hard: int, report_paths: list[str], project_dir: Path
) -> dict[str, Any]:
    """The parallel wave's per-audit ``audit_results`` entry.

    probe21 #009 附记: a resonance report whose verdict is 待人机复核 is
    PENDING, not passed — the ghost ch2 recorded passed=True while the
    report itself said the hard gate could not evaluate.
    """
    entry: dict[str, Any] = {"passed": task_success and hard == 0, "hard_failures": hard}
    # spec #109 T4b: valid is the third state, orthogonal to passed — a
    # FAIL-class post-write finding on any report file means the audit ran
    # without its inputs and the product is invalid (C1: per-file journal
    # volume lookup).
    entry["valid"] = not _fail_findings_for_reports(report_paths, project_dir)
    if task_success and hard == 0:
        for rel in report_paths:
            if "resonance" in rel and _resonance_report_pending(project_dir / rel):
                entry["passed"] = False
                entry["resonance_pending"] = True
                break
    return entry


def _parse_and_persist_resonance(
    state: PipelineState, project_dir: Path, chapter: int, *, source: str
) -> None:
    """Parse the review-resonance score and persist the trend row (F304).

    Shared by the serial step-loop path (post review-resonance step) and the
    parallel audit-wave path (after consolidation; the review-resonance skill
    is WRITE_SHARED and has already dispatched serially by then, so the
    report file exists). Previously only the serial path parsed the score —
    the parallel wave routed revision with ``cs.resonance_score`` never set,
    so ``check_resonance`` fail-opened on None with no disclosure.
    """
    cs = _get_chapter_state(state, chapter)
    report_path = project_dir / resolve_chapter_path("audits/chapter-N-resonance.md", chapter)
    cs.resonance_score = parse_resonance_score(report_path)
    log.info(
        "resonance_score_parsed",
        chapter=chapter,
        score=cs.resonance_score,
        source=source,
    )
    # probe21 #009 附记: a pending verdict is an explicit unresolved state —
    # recorded, never adopted as a pass (the ghost ch2 recorded passed=True
    # while the report itself said the hard gate could not evaluate).
    if cs.resonance_score is None and _resonance_report_pending(report_path):
        cs.audit_results["resonance_pending"] = True
        log.warning("resonance_pending_recorded", chapter=chapter, report=str(report_path))

    # Persist to resonance_trend.md as a MARKDOWN TABLE ROW (not YAML).
    # Reuse the parsed overall int — do NOT re-parse.
    overall = cs.resonance_score  # int | None
    if overall is not None:
        from shenbi.pipeline.truth_io import write_truth_file

        trend_row = build_resonance_trend_row(chapter, overall)
        # insert-only (SDD #21 R1): the review-resonance skill usually
        # already wrote its rich 9-column row for this chapter during the
        # dispatch; the framework placeholder must not replace it.
        write_truth_file(
            project_dir,
            "resonance_trend.md",
            trend_row,
            mode="insert_markdown_row",
            key_field="chapter",  # dedup on first column ({N})
        )
        log.info("resonance_score_persisted", chapter=chapter, overall=overall)

        # Spec #33 T1b: post-dispatch confidence calibration. The skill's
        # self-reported confidence is recalibrated against accumulated anchor
        # hit-rate and patched into the winning trend row's confidence cell.
        from shenbi.pipeline.confidence_calibration import (
            calibrate_and_patch_trend,
            parse_reported_confidence,
        )

        high_anchors = _parse_high_anchor_count(report_path)
        reported = parse_reported_confidence(report_path)
        # Calibrate FIRST (spec v8: multi-chapter accumulated history; the
        # current chapter's own row joins the pool only afterwards).
        if reported is not None:
            calibrate_and_patch_trend(project_dir, chapter, reported, overall=overall)
        else:
            log.info("calibration_reported_missing", chapter=chapter)
        # Cross-signal ground truth (spec v8): anchor line numbers are checked
        # against the pre-revision backup vs current prose diff (±5-line
        # relocation); an unverifiable chapter writes no row.
        from shenbi.pipeline.confidence_calibration import (
            record_anchor_outcome_from_report,
        )

        record_anchor_outcome_from_report(project_dir, chapter, report_path, high_anchors)


def route_revision_after_resonance(state: PipelineState, project_dir: Path, chapter: int) -> None:
    """Collect audit issues and determine the revision route (spec §6.3).

    Called after the review-resonance step succeeds. Stores the route in the
    chapter's ``audit_results`` so that chapter-revision can decide
    whether to run or skip.
    """
    _create_pre_revision_backup(project_dir, chapter)

    issues, blocking = collect_audit_issues(project_dir, chapter)
    route = route_chapter_revision(issues, blocking)
    cs = _get_chapter_state(state, chapter)

    # spec #106: dynamic floor + decide_revision production wiring (was a
    # unit-test-only island). Shadow (default) records a durable would-route
    # event and never touches routing; armed lets it route.
    from shenbi.contracts.enums import ResonancePolicyMode
    from shenbi.pipeline.resonance_policy import (
        effective_resonance_floor,
        emit_resonance_would_route_trace,
        resonance_policy_of,
    )
    from shenbi.pipeline.revision_router import RevisionDecision, decide_revision

    pol = resonance_policy_of(state.config)
    fc = effective_resonance_floor(project_dir, chapter, state.config)
    report_path = project_dir / resolve_chapter_path("audits/chapter-N-resonance.md", chapter)
    role_blocked = _resonance_report_blocked(report_path)
    decision = decide_revision(issues, blocking, cs.resonance_score, resonance_floor=fc.floor)
    would_resonance = route == RevisionRoute.NO_REVISION and decision == RevisionDecision.REVISION
    would_role_gate = route == RevisionRoute.NO_REVISION and role_blocked
    would_route = would_resonance or would_role_gate
    reason = "role_gate" if would_role_gate else ("resonance" if would_resonance else None)
    event = {
        "floor": fc.floor,
        "score": cs.resonance_score,
        "reason": reason,
        "would_route": would_route,
        "source": fc.source,
        "window_rows": fc.window_rows,
    }
    cs.audit_results["resonance_would_route"] = event
    if would_route:
        log.info("resonance_would_route", chapter=chapter, **event)
        emit_resonance_would_route_trace(project_dir, chapter, event)
    if would_route and pol["mode"] == ResonancePolicyMode.ARMED:
        route = RevisionRoute.SPOT_FIX
        cs.audit_results["resonance_route_reason"] = reason
        log.info("resonance_route_armed", chapter=chapter, reason=reason, floor=fc.floor)

    cs.audit_results[_REVISION_ROUTE_KEY] = route.value

    # Wire revision_count (spec §3.2): increment only on an actual revision
    # route, not on NO_REVISION. Previously this was missing entirely, leaving
    # revision_count at 0 for all chapters.
    if route != RevisionRoute.NO_REVISION:
        cs.revision_count += 1
        log.info(
            "revision_count_incremented",
            chapter=chapter,
            route=route.value,
            revision_count=cs.revision_count,
        )
        # Spec #33 T1b: revision-loop cap (migrated from the deleted
        # review_resonance.routing dead model). Exceeding the cap escalates
        # instead of auto-revising forever.
        from shenbi.pipeline.revision_router import revision_cap_exceeded

        if revision_cap_exceeded(cs.revision_count):
            log.warning(
                "revision_cap_exceeded",
                chapter=chapter,
                revision_count=cs.revision_count,
            )
            escalate_now = True
            confirmed: bool | None = None
            if reason == "resonance" and not cs.audit_results.get("resonance_cap_confirmed"):
                from shenbi.pipeline.resonance_policy import resonance_cap_confirm_escalate

                confirmed = resonance_cap_confirm_escalate(project_dir, chapter, fc.floor)
                cs.audit_results["resonance_cap_confirmed"] = True  # 一次性采样守卫（防重复付费）
                if confirmed is False:
                    # 复评 ≥floor：首次 below 判为噪声——pass（不修订不升级）。
                    # 回退本次 armed 改写（route/计数），绝不写 _CAP_ESCALATED_KEY
                    # （一次性噪声 pass 不得永久压制该章后续真升级）。
                    escalate_now = False
                    cs.revision_count -= 1
                    route = RevisionRoute.NO_REVISION
                    cs.audit_results[_REVISION_ROUTE_KEY] = route.value
                    cs.audit_results.pop("resonance_route_reason", None)
                    log.info("resonance_cap_confirm_passed", chapter=chapter)
            if escalate_now and not cs.audit_results.get(_CAP_ESCALATED_KEY):
                resonance_context = (
                    f"revision cap exceeded for chapter {chapter} "
                    f"(resonance double-below confirmed; reports: "
                    f"chapter-{chapter}-resonance-first.md + chapter-{chapter}-resonance.md)"
                    if reason == "resonance" and confirmed is True
                    else f"revision cap exceeded for chapter {chapter}"
                )
                dispatch_escalation(project_dir, chapter, context=resonance_context)
                cs.audit_results[_CAP_ESCALATED_KEY] = True

    # spec #106: the old static floor segment (check_resonance vs
    # config.resonance_global_floor + resonance_below_floor WARN) was replaced
    # by the dynamic-floor wiring above — below-floor disclosure now rides the
    # resonance_would_route event; the None fail-open disclosure stays inside
    # decide_revision's check_resonance call (revision_router.py).

    log.info(
        "revision_routed",
        chapter=chapter,
        route=route.value,
        issue_count=len(issues),
        blocking=blocking,
    )

    # probe21 #009 附记: an unevaluatable hard gate must block the chapter's
    # silent completion — raise ESCALATION for adjudication AFTER the route is
    # recorded (post-approve flow stays consistent, no audit-wave re-run).
    if cs.audit_results.get("resonance_pending"):
        log.error("resonance_pending_escalated", chapter=chapter)
        set_checkpoint(
            state,
            CheckpointType.ESCALATION,
            chapter=chapter,
            context=(
                f"chapter {chapter} resonance 硬门待人机复核（resonance_pending）——"
                "评分未评估（评估输入缺失或无法解析），章节不得静默过关；"
                "请人工核查评估输入后裁决。"
            ),
        )


def _is_revision_skipped(state: PipelineState, chapter: int) -> bool:
    """True if chapter-revision should be skipped for *chapter*.

    This only applies when the revision router has already run (after
    review-resonance) and determined ``RevisionRoute.NO_REVISION``. Steps
    before review-resonance always proceed normally.
    """
    cs = state.chapter_loop.chapter_states.get(str(chapter))
    if cs is None:
        return False
    return cs.audit_results.get(_REVISION_ROUTE_KEY) == RevisionRoute.NO_REVISION.value


def _is_revision_routed(route: str | None) -> bool:
    """Check if a revision route was actually assigned.

    Returns True for any non-None route, including 'no_revision'.
    """
    return route is not None


def _revision_mode_addendum(state: PipelineState, chapter: int) -> str:
    """Prompt addendum naming the chapter's routed ``RevisionMode``.

    Empty when no valid mode is on record (never routed, or a stored value
    outside the enum): the prompt then names no mode.
    """
    cs = state.chapter_loop.chapter_states.get(str(chapter))
    route = cs.audit_results.get(_REVISION_ROUTE_KEY) if cs else None
    if route is None:
        return ""
    try:
        mode = RevisionMode(route)
    except ValueError:  # a stored value outside the enum
        return ""
    return (
        "\n\n## REVISION MODE\n"
        f"本章的修订模式（框架按审计诊断路由的结果）：`{mode.value}`。"
        "按技能「重生路由」一节里该模式的口径修订，不要自行改选模式。"
    )


def _ensure_revision_decisions_exists(
    project_dir: Path,
    chapter: int,
    state: PipelineState | None = None,
    log: Any = None,
) -> None:
    """Write a minimal revision decisions file if one does not exist.

    The file conforms to RevisionDecisionsDoc (extra="forbid"):
    $schema=shenbi-revision-decisions-v1, skill, chapter, selections,
    adjustments, produced_at. The skip decision is documented in ``selections``
    (not a ``route`` key). This ensures every
    chapter routed through revision (including no-revision) produces an
    audit-trail artifact.

    Args:
        project_dir: Root directory of the novel project.
        chapter: Chapter number.
        state: Optional pipeline state for checking revision routing.
        log: Optional logger for recording fallback writes.
    """
    rev_path = project_dir / "chapters" / f"chapter-{chapter}-revision-decisions.json"
    if rev_path.exists():
        return

    if state is not None:
        ch_state = state.chapter_loop.chapter_states.get(str(chapter))
        route = ch_state.audit_results.get(_REVISION_ROUTE_KEY) if ch_state else None
        if not _is_revision_routed(route):
            return  # Chapter was never routed through revision

    min_decisions = {
        "$schema": REVISION_DECISIONS_SCHEMA_VERSION,
        "skill": "shenbi-chapter-revision",
        "chapter": chapter,
        "selections": [
            {
                "target": "no_revision_needed",
                "selected": [],
                "basis": "arc_relevance",
                "severity": "low",
                "omitted": [],
            }
        ],
        "adjustments": [],  # empty = no changes made
        "produced_at": now_iso(),
    }
    safe_write(rev_path, json.dumps(min_decisions, ensure_ascii=False, indent=2))
    if log is not None:
        log.info("revision_decisions_fallback_written", chapter=chapter)


# ---------------------------------------------------------------------------
# Linguistic drift detection (3-tier intervention — spec §3.4, Task 5)
# ---------------------------------------------------------------------------


def check_linguistic_drift(project_dir: Path, chapter: int) -> DriftResult | None:
    """Check chapter text for linguistic drift and apply tiered intervention.

    Reads the just-written ``chapters/chapter-{chapter}.md`` (no zero-padding),
    compares its pragmatic alarm metrics (Task 3) against the established
    baseline, and applies WARN/HARD/ESCALATE intervention per spec §3.4.
    """
    from shenbi.skill_utils.drift_detection.linguistic_drift import (
        check_opening_similarity,
        compute_linguistic_metrics,
        detect_drift,
    )

    chapter_file = project_dir / "chapters" / f"chapter-{chapter}.md"
    if not chapter_file.exists():
        return None

    chapter_text = chapter_file.read_text(encoding="utf-8")

    # Load baseline (established from first 3 chapters — see Task 6 / spec §3.5).
    # R1 (F602): lazily establish the canonical baseline (style/) once chapter 4
    # is reached; chapters 1-3 ARE the baseline corpus, absence is expected.
    baseline_file = project_dir / "style" / "linguistic_baseline.json"
    if not baseline_file.exists():
        if chapter >= 4:
            from shenbi.skill_utils.drift_detection.baseline import establish_baseline

            establish_baseline(project_dir, [1, 2, 3])
        else:
            log.warning("no_linguistic_baseline", chapter=chapter)
            return None
    baseline = json.loads(baseline_file.read_text(encoding="utf-8"))

    current = compute_linguistic_metrics(chapter_text, project_dir=project_dir)
    result = detect_drift(current, baseline)

    # R3 (F612): drive intervention by severity, not is_drift — detect_drift
    # guarantees is_drift=True ⇒ severity ≥ WARN, and absolute-threshold
    # ESCALATE/HARD can coexist with is_drift=False (polluted baseline).
    if result.severity != "NONE":
        log.warning(
            "linguistic_drift_detected",
            chapter=chapter,
            severity=result.severity,
            metrics=result.metrics,
        )

        if result.severity == "ESCALATE":
            log.error("drift_escalate_pause_for_review", chapter=chapter)
            raise DriftEscalationError(
                f"Chapter {chapter}: system term density "
                f"{result.metrics.get('system_term_density', 0):.1f} per mille. "
                "Pipeline paused for human review."
            )
        if result.severity == "HARD":
            _inject_drift_correction(project_dir, chapter, result)
        elif result.severity == "WARN":
            _inject_drift_warning(project_dir, chapter, result)

    # Check opening similarity against the previous chapter
    if chapter > 1:
        prev_file = project_dir / "chapters" / f"chapter-{chapter - 1}.md"
        if prev_file.exists():
            prev_text = prev_file.read_text(encoding="utf-8")
            opening_sim = check_opening_similarity(chapter_text, prev_text)
            if opening_sim > 0.6:
                log.warning(
                    "opening_similarity_high",
                    chapter=chapter,
                    similarity=round(opening_sim, 2),
                )
                _inject_opening_variation_directive(project_dir, chapter, opening_sim)

    return result


def _inject_drift_correction(project_dir: Path, chapter: int, result: DriftResult) -> None:
    """Write a PRE_WRITE_CHECK directive for the next chapter to correct drift."""
    directive = f"""## PRE_WRITE_CHECK (AUTO-GENERATED - DRIFT DETECTED)

CRITICAL: Chapter {chapter} has system term density of {result.metrics.get("system_term_density", 0):.1f} per mille (baseline: <5).
The next chapter MUST:
1. Use natural Chinese narrative prose — NO system parameter language (冷在场, 冷值, 在场度)
2. Include at least 3 dialogue exchanges with human characters
3. Include at least 2 physical actions or sensory descriptions
4. Use varied sentence structures — no repeated sentence templates
"""
    directive_file = project_dir / "context" / f"drift-correction-{chapter + 1}.md"
    safe_write(directive_file, directive)


def _inject_drift_warning(project_dir: Path, chapter: int, result: DriftResult) -> None:
    """Write a gentle warning for the next chapter."""
    warning = f"""## PRE_WRITE_CHECK (AUTO-GENERATED - STYLE WARNING)

Note: Chapter {chapter} shows early signs of parametric language.
Please prioritize natural prose and human character dialogue in the next chapter.
"""
    warning_file = project_dir / "context" / f"drift-warning-{chapter + 1}.md"
    safe_write(warning_file, warning)


def _inject_opening_variation_directive(project_dir: Path, chapter: int, similarity: float) -> None:
    """Warn about high opening similarity."""
    directive = f"""## PRE_WRITE_CHECK (OPENING VARIATION)

The opening of Chapter {chapter} is {similarity * 100:.0f}% similar to Chapter {chapter - 1}.
Next chapter MUST use a different opening approach.
Forbidden openings: "冷知道/冷在/冷在场于" sentence patterns.
"""
    directive_file = project_dir / "context" / f"opening-variation-{chapter + 1}.md"
    safe_write(directive_file, directive)


# ---------------------------------------------------------------------------
# Context Coverage Audit (Task 6)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Volume map alignment check (WARN-level, non-blocking)
# ---------------------------------------------------------------------------


def _check_volume_map_alignment(project_dir: Path, chapter: int) -> None:
    """WARN-level check: compare volume_map chapter node terms against chapter text.

    Non-blocking: blueprint is guidance, creative deviation is allowed.
    Warns when >70% of key terms from volume_map are missing from chapter.
    """
    vm_path = project_dir / "outline" / "volume_map.md"
    chapter_path = project_dir / "chapters" / f"chapter-{chapter}.md"

    if not vm_path.exists() or not chapter_path.exists():
        return

    volume_map_text = vm_path.read_text(encoding="utf-8")

    # Extract chapter node description
    node = _extract_chapter_node_from_map(volume_map_text, chapter)
    if node is None:
        return

    # Extract key terms (nouns and proper nouns, Chinese/English)
    key_terms = _extract_key_terms(node["content"])
    if not key_terms:
        return

    chapter_text = chapter_path.read_text(encoding="utf-8")

    # Check term presence
    found_terms: list[str] = []
    missing_terms: list[str] = []
    for term in key_terms:
        if term.lower() in chapter_text.lower():
            found_terms.append(term)
        else:
            missing_terms.append(term)

    total = len(key_terms)
    match_rate = len(found_terms) / total if total > 0 else 1.0

    if match_rate < 0.3:  # >70% missing
        log.warning(
            "volume_map_alignment",
            chapter=chapter,
            match_rate=f"{match_rate:.1%}",
            found_terms=found_terms,
            missing_terms=missing_terms,
            expected=node["content"][:120],
        )


def _extract_chapter_node_from_map(volume_map_text: str, chapter: int) -> dict[str, str] | None:
    """Delegate to _shared.read_chapter_node (single source, spec #6 R6)."""
    from shenbi.pipeline._shared import read_chapter_node

    return read_chapter_node(volume_map_text, chapter)


def _extract_key_terms(text: str) -> list[str]:
    """Extract significant key terms from a description.

    Returns Chinese words (2+ chars) and English words (3+ chars),
    skipping common stop words.
    """
    stop_words = {
        "the",
        "and",
        "in",
        "of",
        "to",
        "a",
        "is",
        "for",
        "with",
        "this",
        "that",
        "from",
        "be",
    }
    terms: list[str] = []

    # English words 3+ chars
    eng_words = re.findall(r"[a-zA-Z]{3,}", text)
    for w in eng_words:
        if w.lower() not in stop_words:
            terms.append(w)

    # Chinese character sequences 2+ chars
    from shenbi.text.cjk import CJK_CHAR_CLASS

    cn_seqs = re.findall(rf"{CJK_CHAR_CLASS}{{2,}}", text)
    terms.extend(cn_seqs)

    # Filter generic terms
    filtered: list[str] = []
    for t in terms:
        if t.lower() not in {"chapter", "volume", "node", "role", "content", "character"}:
            filtered.append(t)

    return filtered


_TITLE_PREFIX_BYTES = 4096
# Residual (accepted): a chapter whose H1 starts beyond the 4KB prefix yields
# "" and is skipped by dedup — measured fixture H1 sits at byte ~1331.
# T1609 (C28 R3a): title H1 lives in the file head, but real outputs front-load
# a ``## PRE_WRITE_CHECK`` block (H1 at ~line 10). The old extractors anchored
# ``re.match`` at position 0 (MULTILINE does NOT move that anchor) — both
# returned "" for meta-first chapters and the title dedup was a silent
# full-chain no-op. Search the first 4KB instead of reading the whole file.
_H1_RE = re.compile(r"^#\s+(.+?)$", re.MULTILINE)


def _read_title_prefix(path: Path) -> str:
    """Read the first 4KB of a chapter (enough for the H1) — bounded-prefix read."""
    with path.open("rb") as f:
        return f.read(_TITLE_PREFIX_BYTES).decode("utf-8", errors="ignore")


def _extract_chapter_title(chapter_path: Path) -> str:
    """Extract title from chapter markdown file. Title is first H1 heading."""
    match = _H1_RE.search(_read_title_prefix(chapter_path))
    return match.group(1).strip() if match else ""


#: Chapter file -> ((mtime_ns, size), cleaned dedup title). One slot per file:
#: ``_load_previous_titles`` reopens a chapter only after the file changed. A
#: failed read is never cached.
_TITLE_CACHE: dict[str, tuple[tuple[int, int], str]] = {}


def _previous_chapter_title(ch_file: Path) -> str | None:
    """Cleaned dedup title of *ch_file* ("" when it has none) or None when unreadable."""
    try:
        stat = ch_file.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _TITLE_CACHE.get(str(ch_file))
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        ch_text = _read_title_prefix(ch_file)
    except (OSError, UnicodeDecodeError):
        return None
    ch_title_match = _H1_RE.search(ch_text)
    ch_title = ""
    if ch_title_match:
        # Clean chapter number prefix for dedup key
        ch_title = re.sub(r"^第\d+章[：:\s]*", "", ch_title_match.group(1).strip()).strip()
    _TITLE_CACHE[str(ch_file)] = (stamp, ch_title)
    return ch_title


def _load_previous_titles(project_dir: Path, current_chapter: int) -> dict[str, int]:
    """Load all previous chapter titles for duplicate detection.

    Reads H1 headings from chapters/chapter-{1..current_chapter-1}.md.
    Returns a dict mapping cleaned title -> chapter number. Within one
    process a chapter file is reopened only when its (mtime_ns, size)
    changed; a chapter that cannot be read is skipped and retried next time.
    """
    previous: dict[str, int] = {}
    chapters_dir = project_dir / "chapters"
    if not chapters_dir.exists():
        return previous
    for ch_file in sorted(chapters_dir.glob("chapter-*.md")):
        ch_match = re.match(r"chapter-(\d+)\.md", ch_file.name)
        if not ch_match:
            continue
        ch_num = int(ch_match.group(1))
        if ch_num >= current_chapter:
            continue
        ch_title = _previous_chapter_title(ch_file)
        if ch_title:
            previous[ch_title] = ch_num
    return previous


def _run_g4_checks(state: PipelineState, chapter: int) -> list[str]:
    """Run post-drafting G4 quality checks.

    Called after chapter-drafting step succeeds. Runs structural gate checks
    that validate chapter quality before the pipeline proceeds.

    Checks:
    - G4.cd.title: validate chapter title quality (via check_chapter_title)
    - G4.cd.hook_fulfillment: verify plan hooks are fulfilled in chapter

    Args:
        state: Pipeline state with project_dir.
        chapter: Current chapter number.

    Returns:
        List of issue strings found (empty if all checks pass).
    """
    all_issues: list[str] = []
    project_dir = Path(state.project_dir)

    chapter_path = project_dir / "chapters" / f"chapter-{chapter}.md"
    plan_path = project_dir / "plans" / f"chapter-{chapter}-plan.md"

    if not chapter_path.exists():
        return all_issues

    # --- G4.cd.title ---
    from shenbi.gates.g4.chapter_drafting import check_chapter_title

    title = _extract_chapter_title(chapter_path)
    previous_titles = _load_previous_titles(project_dir, chapter)
    title_issues = check_chapter_title(title, previous_titles)
    all_issues.extend(title_issues)

    # --- G4.cd.hook_fulfillment ---
    from shenbi.gates.g4.chapter_drafting import check_hook_fulfillment

    hook_issues = check_hook_fulfillment(plan_path, chapter_path)
    all_issues.extend(hook_issues)

    # Log all issues for observability
    for issue in all_issues:
        log.warning("g4_post_drafting_issue", chapter=chapter, issue=issue)

    return all_issues


# ---------------------------------------------------------------------------
# Resume cleanup
# ---------------------------------------------------------------------------


def _cleanup_residual_staging(  # pyright: ignore[reportUnusedFunction] -- called from cli._orchestrate_to_checkpoint (function-local import; pyright false positive)
    project_dir: Path,
    has_pending_staging: bool,
) -> None:
    """Clean residual staging directory at pipeline resume.

    If the staging directory exists and no pipeline steps are pending
    that write to staging, the directory is safe to remove. This
    prevents accumulation of stale staging files across pipeline runs.

    Args:
        project_dir: Root directory of the novel project.
        has_pending_staging: True if any pending step uses staging.
    """
    from shenbi.pipeline.checkpoint import clear_staging

    staging_dir = project_dir / "staging"
    if not staging_dir.exists():
        return

    if has_pending_staging:
        log.debug("staging_cleanup_skipped", reason="pending staging steps")
        return

    # C30 C2: products already inside a pending review decision (marked
    # checkpointed) must survive the resume-time residual cleanup too —
    # an emergency-clear survivor would otherwise be wiped by `resume`.
    clear_staging(project_dir, preserve_checkpointed=True)
    log.info("residual_staging_cleaned_at_resume", project_dir=str(project_dir))


def _has_pending_staging_step(  # pyright: ignore[reportUnusedFunction] -- called from cli._orchestrate_to_checkpoint (function-local import; pyright false positive)
    state: PipelineState,
) -> bool:
    """Check if any pending step in the current chapter uses staging."""
    step_idx = state.chapter_loop.step_index
    if step_idx >= len(CHAPTER_STEPS):
        return False
    return any(step.uses_staging for step in CHAPTER_STEPS[step_idx:])


# ---------------------------------------------------------------------------
# Parallel post-draft dispatch (Task 6 of Plan 18)
# ---------------------------------------------------------------------------


# Index of the foreshadowing-lifecycle step in CHAPTER_STEPS (C30 F357:
# derived, same method as _FIRST/_LAST_AUDIT_IDX -- a literal silently
# misaligns on the next table reorder). Triggers the lifecycle+settling pair.
_FORESHADOWING_LIFECYCLE_IDX = next(
    i for i, s in enumerate(CHAPTER_STEPS) if s.skill == "shenbi-foreshadowing-lifecycle"
)


def run_post_draft_pair(state: PipelineState) -> tuple[Any, Any]:
    """Execute foreshadowing-lifecycle then state-settling SEQUENTIALLY.

    Both steps depend on drafting completion. Their file sets are NOT
    disjoint: both contracts declare ``append_dedup`` updates to
    ``truth/pending_hooks.md`` (lifecycle's only output; one of
    state-settling's six), and both run with ``uses_staging=True`` while the
    staging merge base is always the LIVE truth file — run in parallel, the
    two staging writers race last-writer-wins on pending_hooks (first
    writer's increment lost) and the lock contention can kill a worker
    BEFORE its dispatch (canary escalation #16: settling died pre-dispatch,
    no stack, while every actual settling dispatch succeeded).

    Sequential execution is the documented minimal fix direction
    ("per-file serialization"; spec T3 input N1 in
    ``docs/superpowers/specs/2026-08-16-audit-truth-upsert-wiring-fix.md``):
    settling's staging merge base then includes lifecycle's landed
    pending_hooks increment. The formal spec keeps the parallelism-restoring
    path (fine-grained locking / chained staging merge) and the pre-dispatch
    death root cause (no stack trace was recorded). Costs ~1 min/chapter.

    Returns:
        Tuple of (lifecycle_result, settling_result) DispatchResult objects.
    """
    from shenbi.pipeline.state import merge_step_result

    project_dir = Path(state.project_dir)
    chapter = state.chapter_loop.current_chapter

    lifecycle_step = CHAPTER_STEPS[_FORESHADOWING_LIFECYCLE_IDX]
    settling_step = CHAPTER_STEPS[_FORESHADOWING_LIFECYCLE_IDX + 1]

    # Build prompts (mirrors the serial dispatch path)
    def _build_prompt(step: ChapterStep) -> str:
        prompt = f"Execute {step.skill} for chapter {chapter}. Project dir: {project_dir}"
        if step.uses_staging:
            prompt += " Write output to staging/ directory."
        return _append_feedback_injections(prompt, state, chapter, step.skill, project_dir)

    lifecycle_prompt = _build_prompt(lifecycle_step)
    settling_prompt = _build_prompt(settling_step)

    lifecycle_result = dispatch_skill(
        lifecycle_step.skill,
        project_dir,
        lifecycle_prompt,
        ctx=DispatchContext(uses_staging=lifecycle_step.uses_staging),
    )
    # spec #83 §10 行 4 站点①：并行块 settling 派发前 stale 检查（正常
    # per-chapter settle 的真实路径——:3954 分支拦截进本函数）。hard 路由=
    # 合成失败 DispatchResult（stderr 载 guard 报文——调用侧 :3961-3978 的
    # feedback 写入以 stderr 为闸）；demoted 则 WARN 继续。
    _st_demoted, _st_hard = _pre_settle_guard(state, project_dir, chapter)
    if _st_hard:
        from shenbi.pipeline.dispatch_helper import DispatchResult

        settling_result = DispatchResult(
            success=False, returncode=1, stdout="", stderr="; ".join(_st_hard)
        )
    else:
        settling_result = dispatch_skill(
            settling_step.skill,
            project_dir,
            settling_prompt,
            ctx=DispatchContext(uses_staging=settling_step.uses_staging),
        )

    # Single-writer: merge results on the main thread ONLY.
    merge_step_result(state, lifecycle_result)
    merge_step_result(state, settling_result)

    if not lifecycle_result.success:
        log.warning(
            "foreshadowing_lifecycle_failed",
            chapter=chapter,
        )

    if not settling_result.success:
        log.warning(
            "state_settling_failed",
            chapter=chapter,
        )

    return lifecycle_result, settling_result


# ---------------------------------------------------------------------------
# Audit-wave write-safety partition (C32 R4 / F532)
# ---------------------------------------------------------------------------


def _g3_parallel_wave(skills: list[str], project_dir: Path, chapter: int) -> list[dict[str, Any]]:
    """F345: run G3 (scoring independence) for requires_independent skills
    after a parallel audit wave — the serial step loop runs G3 at review-resonance,
    but the parallel wave previously bypassed it entirely.

    Fail-closed (F408): missing progress.json scores FAIL, honestly recorded.
    """
    from shenbi.pipeline.dispatch_helper import requires_independent, run_gate_g3

    g3_results: list[dict[str, Any]] = []
    for skill in skills:
        if requires_independent(skill):
            g3 = run_gate_g3(skill, project_dir, chapter=chapter, phase="chapter_loop")
            g3_results.append({"skill": skill, "g3": g3})
    return g3_results


def _partition_review_wave(
    tasks: list[ReviewTask],
) -> tuple[list[ReviewTask], list[ReviewTask]]:
    """Split review tasks into (concurrent-wave, serial) by write safety.

    Skills whose contract writes shared truth files (review-resonance updates
    truth/audit_drift.md + truth/resonance_trend.md) classify WRITE_SHARED
    and must NOT ride the concurrent wave — ``assert_parallelizable`` would
    reject the whole wave. They are dispatched serially instead and their
    results join the same consolidation.
    """
    wave = [t for t in tasks if classify_skill_write_safety(t.skill) == WriteSafety.READ_ONLY_AUDIT]
    serial = [
        t for t in tasks if classify_skill_write_safety(t.skill) != WriteSafety.READ_ONLY_AUDIT
    ]
    return wave, serial


def dispatch_serial_reviews(
    serial_tasks: list[ReviewTask], project_dir: Path, state: Any = None
) -> list[DispatchResult]:
    """Dispatch WRITE_SHARED review skills one at a time (no concurrency).

    A member whose owed products are all on disk and valid is not dispatched:
    the concurrent wave's completion filter (``_filter_completed_audit_tasks``)
    applies here too, *state* included — a member that owes its gate-corrective
    re-dispatch goes. Only dispatched members return a result, so a caller
    that pairs results with tasks hands in the filtered list.

    Reuses parallel_dispatch.dispatch_with_retry so serial members get the
    SAME failure semantics as concurrent-wave members: every exception is
    caught and wrapped into a failed DispatchResult (never allowed to crash
    run_chapter_step / the CLI driver) and failures retry with backoff,
    up to MAX_RETRIES extra attempts. Serialness comes from the loop itself
    (spec #91 T5): dispatch_with_retry's rate limiter is optional/None here —
    the historical 1-permit placeholder satisfied a mandatory parameter
    without providing any cross-call exclusion (C32 R4 follow-up resolved).
    """
    from shenbi.pipeline.parallel_dispatch import (
        dispatch_with_retry,
    )

    results: list[DispatchResult] = []
    for t in _filter_completed_audit_tasks(serial_tasks, project_dir, state=state):
        log.info(
            "serial_review_dispatch",
            skill=t.skill,
            project_dir=str(project_dir),
            reason="WRITE_SHARED contract writes — excluded from parallel wave (F532)",
        )
        results.append(dispatch_with_retry(t, state=state))
    return results


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def run_chapter_step(state: PipelineState, project_dir: Path | str) -> bool:
    """Execute the next chapter step.

    Returns True if a checkpoint was reached (chapter-memo, state-settle,
    per-chapter, or escalation) or all steps are already consumed; False if
    the step simply advanced (or will be retried) and no human action is
    needed yet. Mutates ``state`` in place; the caller persists it.
    """
    project_dir = Path(project_dir)
    step_idx = state.chapter_loop.step_index
    if step_idx >= len(CHAPTER_STEPS):
        return True  # all steps consumed

    step = CHAPTER_STEPS[step_idx]
    chapter = state.chapter_loop.current_chapter
    state.chapter_loop.current_step = step.skill
    log.info("chapter_step", chapter=chapter, step=step.step_num, skill=step.skill)

    # ── Observability: per-step timing (Task 11a) ────────────────────────
    step_start = time.monotonic()
    try:
        # ── Crash recovery: checkpoint-on-step (spec §3.4, §3.6) ────────────
        # Check for emergency shutdown flag at each step boundary (safe I/O from
        # the main thread — the signal handler only sets the atomic flag).
        _cr_check_emergency_flag(project_dir)

        # If shutdown was requested during cleanup, raise escalation checkpoint
        # so the loop stops cleanly and the caller persists state.
        if is_shutdown_requested():
            set_checkpoint(
                state,
                CheckpointType.ESCALATION,
                chapter=chapter,
                context=(
                    f"Emergency shutdown during chapter {chapter} step {step.step_num} ({step.skill})"
                ),
            )
            return True

        # ── Emergency registration (first step only) ─────────────────────────
        if step_idx == 0:
            # Register emergency handler ONCE (installs signal handlers + atexit backstop)
            register_emergency_handlers(project_dir, state)

        # ── #51 ghost-chain guard: draft-existence invariant ─────────────────
        # The draft-consuming LLM writers (foreshadowing-lifecycle, state-settling,
        # chapter-revision) derive truth from chapters/chapter-N.md — dispatching
        # them for an un-drafted chapter FABRICATES truth (probe21: a cursor bug
        # sent ch2 into settle with no chapter-2.md; the poisoned rows propagated
        # into every later file). Refuse BEFORE any dispatch: no fabrication
        # attempt, no cost, human adjudicates via the escalation.
        if step.skill in _DRAFT_CONSUMING_SKILLS:
            draft = project_dir / "chapters" / f"chapter-{chapter}.md"
            if not draft.exists():
                log.error(
                    "chapter_draft_missing_precheck",
                    chapter=chapter,
                    skill=step.skill,
                    expected=str(draft),
                )
                set_checkpoint(
                    state,
                    CheckpointType.ESCALATION,
                    chapter=chapter,
                    context=(
                        f"chapters/chapter-{chapter}.md 不存在，而步骤 {step.step_num}"
                        f"（{step.skill}）以该草稿为输入——禁止对未起草章节结算/伏笔/修订"
                        "（幽灵链防护 #51）。请人工核查章游标与起草步骤后重试。"
                    ),
                )
                return True

        # ── Parallel review dispatch (Task 7): two waves at the first audit step.
        if step_idx == _FIRST_AUDIT_IDX and step.is_audit:
            return _run_audit_wave_step(state, project_dir, step_idx, step, chapter)
        # ── Parallel post-draft dispatch (Task 6): lifecycle+settling sequential (canary #16).
        if step_idx == _FORESHADOWING_LIFECYCLE_IDX:
            return _run_post_draft_pair_step(state, project_dir, step_idx, step, chapter)

        # Context assembly (step 3): materialize package before chapter-drafting.
        # spec #72: the drafting bundle consumes BOTH chapters' context packages.
        if step.calls_context_assembly:
            _run_context_assembly_step(state, project_dir, step_idx, step, chapter)

        # Pipeline-internal steps (not dispatched): advance without dispatch/G4.
        if step.skill.startswith("pipeline-"):
            return _run_pipeline_internal_step(state, project_dir, step_idx, step, chapter)

        # context-composing replaced by deterministic assembly in step 3 (spec #67)
        if step.skill == "shenbi-context-composing":
            log.info("context_composing_replaced_by_assembly", chapter=chapter)
            state.add_step_done(chapter, step.skill)
            _reset_retries(state, step, chapter)
            return _advance(state, step_idx, step, chapter, project_dir=project_dir)

        # chapter-revision is conditional -- skip when routing decided no
        # revision is needed (spec §6.3, route set during review-resonance).
        # Scoped to the revision skill ONLY; other steps are unaffected.
        if step.is_revision and _is_revision_skipped(state, chapter):
            log.info("revision_step_skipped", chapter=chapter)
            state.add_step_done(chapter, step.skill)
            _reset_retries(state, step, chapter)
            _ensure_revision_decisions_exists(project_dir, chapter, state, log)
            return _advance(state, step_idx, step, chapter, project_dir=project_dir)

        # Conditional dispatch: gated steps only run when their condition is met.
        if not _should_run_step(state, step):
            log.info("conditional_step_skipped", chapter=chapter, skill=step.skill)
            state.add_step_done(chapter, step.skill)
            _reset_retries(state, step, chapter)
            return _advance(state, step_idx, step, chapter, project_dir=project_dir)

        return _run_serial_dispatch_step(state, project_dir, step_idx, step, chapter)
    finally:
        elapsed = time.monotonic() - step_start
        log.info(
            "step_timing",
            chapter=chapter,
            step=step.skill,
            elapsed_seconds=round(elapsed, 1),
        )
        _record_step_timing(state, step.skill, elapsed)


def _run_audit_wave_step(
    state: PipelineState, project_dir: Path, step_idx: int, step: ChapterStep, chapter: int
) -> bool:
    """Parallel review dispatch: core+genre circles in two waves (Task 7; spec #87 T3 extraction)."""
    from shenbi.pipeline.parallel_dispatch import (
        ReviewTask,
        dispatch_reviews_parallel,
    )
    from shenbi.pipeline.audit_layer import (
        audit_relative_path,
        audit_report_paths,
        audit_suffix,
        get_active_genre_audits,
    )

    # Wave 1: core reviews in parallel; WRITE_SHARED members partitioned out
    # to serial (assert_parallelizable rejects non-read-only; F532, C32 R4).
    core_skills = [s.skill for s in CHAPTER_STEPS if s.is_audit and is_review_skill(s.skill)]
    # spec #72 T9: cluster dispatch — ONE prompt per skill covers the bundle;
    # reports stay PER-CHAPTER ({N+1} brace writes cover follower paths too).
    wave_chapters = bundle_chapters(project_dir, chapter)

    # Build shared audit context ONCE per wave so auditors skip re-reading
    # the same files from disk (Task 6 Step 2 wiring). spec #109 T2: the
    # context covers EVERY bundle member — the follower's prose enters
    # raw_files under its own key (read-suppression + checklist content).
    from shenbi.pipeline.audit_context_cache import build_bundle_audit_context

    shared_ctx = build_bundle_audit_context(project_dir, wave_chapters)
    log.info(
        "shared_audit_context_built_for_wave",
        chapters=wave_chapters,
        estimated_tokens=shared_ctx.estimated_tokens,
    )

    # Load per-skill audit history for cascade filtering (Task 6 Step 3).
    audit_history = _get_audit_history(state, chapter)

    cascade_skipped: list[str] = []

    def _keep_task(task: ReviewTask) -> bool:
        skill_short = _audit_short_name(task.skill)
        if should_skip_audit(skill_short, audit_history, current_chapter=chapter):
            log.info("audit_cascade_skipped", chapter=chapter, skill=task.skill)
            cascade_skipped.append(task.skill)
            return False
        return True

    # ── spec #105 T3: audit-dispatch read-readiness pre-check ────────────────
    # #51 ghost-chain guard 控制流先例：缺失输入禁止派发 LLM 表达（派发完整
    # 性语义拆分——「输入缺失」从 LLM 的 BLOCKING 语义域整体消失）。genre 名册
    # 上提到 wave-1 派发前（plan r2-M4：只圈 core 会漏 genre 圈且不被测试捕获）；
    # bundle 模式按 wave_chapters 逐章查（follower 章输入缺失不漏检，r2-M7）。
    from shenbi.pipeline.audit_layer import missing_audit_reads

    gc_path = project_dir / "genre-config.json"
    genre_gc = json.loads(gc_path.read_text(encoding="utf-8")) if gc_path.exists() else {}
    genre_skills_precheck = get_active_genre_audits(genre_gc)
    _missing_reads: dict[str, list[str]] = {}
    for _skill in [*core_skills, *genre_skills_precheck]:
        # audit-T5 M1: cascade 跳过的技能不会派发——其缺读不拦整波。
        if should_skip_audit(_audit_short_name(_skill), audit_history, current_chapter=chapter):
            continue
        # 这一波不会派发的技能（束里该有的产物齐全且有效、也不欠 G4 矫正重派——完成过滤
        # 的同一判法），其缺读同样不拦整波；要重派的技能照旧逐章查缺读。
        if not _wave_dispatches_skill(project_dir, _skill, chapter, wave_chapters, state=state):
            continue
        _gaps = {
            gap
            for n in wave_chapters
            for gap in missing_audit_reads(project_dir, _skill, n, bundle=wave_chapters)
        }
        if _gaps:
            _missing_reads[_skill] = sorted(_gaps)
    if _missing_reads:
        log.error("audit_reads_missing_precheck", chapter=chapter, missing=_missing_reads)
        set_checkpoint(
            state,
            CheckpointType.ESCALATION,
            chapter=chapter,
            context=(
                f"审计派发前置预检（spec #105 T3）：required reads 缺失 "
                f"{_missing_reads}——禁止派发 LLM 表达输入缺失（派发完整性"
                "语义拆分）。请人工核查输入产物后重试。"
            ),
        )
        return True

    chapter_label = (
        f"{wave_chapters[0]},{wave_chapters[1]}" if len(wave_chapters) > 1 else str(chapter)
    )

    def _cluster_prompt(skill: str) -> str:
        if len(wave_chapters) > 1:
            return (
                f"Execute {skill} for chapters {chapter_label} "
                f"(ONE dispatch covering BOTH chapters; produce each "
                f"chapter's report separately). Project dir: {project_dir}"
            )
        return f"Execute {skill} for chapter {chapter}. Project dir: {project_dir}"

    def _core_prompt(skill: str) -> str:
        # A skill that carries corrective feedback for this chapter — its
        # report failed the gate — gets it through the serial dispatch path's
        # one implementation; any other keeps the prompt as built. Built here,
        # on the main thread: the injection mutates state.
        prompt = _cluster_prompt(skill)
        if state.get_retry_feedback(_retry_key(chapter, skill)):
            return _append_feedback_injections(prompt, state, chapter, skill, project_dir)
        return prompt

    core_tasks = [
        ReviewTask(
            skill=skill,
            project_dir=project_dir,
            prompt=_core_prompt(skill),
            output_path=f"audits/chapter-{chapter}-{audit_suffix(skill)}.md",
            # contract-derived writes (grouped skills produce several
            # per-dimension reports; the convention single path is a
            # phantom for them — fixcheck ch2 audit_reports evidence)
            output_paths=audit_report_paths(chapter, skill),
            shared_context=shared_ctx,
        )
        for skill in core_skills
    ]
    # Filter cascaded audits (core audits + always-run are never skipped)
    core_tasks = [t for t in core_tasks if _keep_task(t)]
    core_wave, core_serial = _partition_review_wave(core_tasks)

    core_wave = _filter_completed_audit_tasks(core_wave, project_dir, wave_chapters, state)
    # The close pairs results with these lists one by one, and the serial
    # dispatcher drops completed members itself: hand it the filtered list.
    core_serial = _filter_completed_audit_tasks(core_serial, project_dir, wave_chapters, state)
    core_results: list[DispatchResult] = []
    if core_wave:
        log.info("parallel_review_wave1_start", chapter=chapter, count=len(core_wave))
        core_results = dispatch_reviews_parallel(
            core_wave,
            on_task_complete=_wave_savepoint(state, project_dir, chapter)(core_wave),
            state=state,
        )
    else:
        log.info("parallel_review_wave1_empty", chapter=chapter)
    core_results.extend(dispatch_serial_reviews(core_serial, project_dir, state))

    # Wave 2: Genre-circle reviews (conditionally active, in parallel;
    # same WRITE_SHARED partition as wave 1) — genre roster hoisted above
    # wave-1 for the spec #105 T3 pre-check; reuse the loaded roster.
    genre_skills = genre_skills_precheck
    genre_tasks = [
        ReviewTask(
            skill=skill,
            project_dir=project_dir,
            prompt=_cluster_prompt(skill).replace("Execute ", "Execute "),
            output_path=audit_relative_path(chapter, skill),
            output_paths=audit_report_paths(chapter, skill),
            shared_context=shared_ctx,
        )
        for skill in genre_skills
    ]
    # Filter cascaded audits for genre wave too
    genre_tasks = [t for t in genre_tasks if _keep_task(t)]

    # Persist the skip list (probe session: steps_done recorded skipped
    # audits as if they ran — operators and adjudicators read a
    # "persistence gap" into what was a cascade skip).
    if cascade_skipped:
        for n in wave_chapters:
            state.add_audit_result(n, "cascade_skipped", sorted(set(cascade_skipped)))
    genre_wave, genre_serial = _partition_review_wave(genre_tasks)

    genre_wave = _filter_completed_audit_tasks(genre_wave, project_dir, wave_chapters)
    genre_serial = _filter_completed_audit_tasks(genre_serial, project_dir, wave_chapters)
    genre_results: list[DispatchResult] = []
    if genre_wave:
        log.info("parallel_review_wave2_start", chapter=chapter, count=len(genre_wave))
        genre_results = dispatch_reviews_parallel(
            genre_wave,
            on_task_complete=_wave_savepoint(state, project_dir, chapter, wave_chapters)(
                genre_wave
            ),
            state=state,
        )
    else:
        log.info("parallel_review_wave2_empty", chapter=chapter)
    genre_results.extend(dispatch_serial_reviews(genre_serial, project_dir, state))

    # Consolidate all results
    all_results = core_results + genre_results

    # A dispatch that failed (fixcheck ch2: the character group failed on
    # persistent length truncation, was marked done anyway, and resume
    # never re-dispatched it — a whole audit dimension vanished silently
    # while the chapter proceeded to checkpoint) and an invalid product each
    # hold the cursor through their own failure path below, so the step stays
    # undone and no gate verdict of this entry is read over their products.
    _failed_audit_skills = {
        task.skill
        for task, result in zip(
            core_wave + core_serial + genre_wave + genre_serial,
            core_results + genre_results,
            strict=True,
        )
        if not result.success
    }
    # spec #109 T4b (re-review M1): computed INLINE beside _failed_audit_skills
    # — the done face runs BEFORE the per-skill entry loop, so invalid
    # exclusion must not depend on entry products. Journal-derived (C1),
    # never entry-derived. UNIVERSE = the CHAPTER_STEPS audit skills (NOT the
    # filtered wave lists): _filter_completed_audit_tasks empties the wave on
    # a replay where all products exist, and cascade-skipped skills leave the
    # lists — the done loop marks the full CHAPTER_STEPS range, so the
    # exclusion set must span the same universe (audit-T5 implementation
    # deviation, adjudicated correct).
    _invalid_audit_skills = {
        step.skill
        for step in CHAPTER_STEPS
        if step.is_audit
        and _fail_findings_for_reports(audit_report_paths(chapter, step.skill), project_dir)
    }
    _undone_by_dispatch = _failed_audit_skills | _invalid_audit_skills

    # F345: G3 scoring independence for audit skills riding the parallel
    # wave / serial reviews (the step-loop G3 at review-resonance only covers the
    # serial chapter-step path). Recorded per-skill into the gate manifest.
    for rec in _g3_parallel_wave(
        [t.skill for t in core_tasks + genre_tasks], project_dir, chapter=chapter
    ):
        if not gate_passed(rec["g3"]):
            log.warning("parallel_wave_g3_failed", chapter=chapter, skill=rec["skill"])

    # G4: every core and genre report, over the files the skill owes for this
    # chapter (the wave ran no gate — only the serial step loop did).
    # chapter/phase record each verdict in the gate manifest.
    #
    # A verdict other than PASS is disclosed here and in the manifest. A FAIL
    # of a core audit's report moreover owes that audit one corrective
    # re-dispatch: the must_fix goes into the skill's retry feedback, the
    # task stays undone and the cursor stays on the wave, so the next entry
    # re-dispatches it with that feedback, charged to the step's durable
    # retry budget. A FAIL of that re-dispatch escalates instead, and the
    # audit is not dispatched again for the chapter unless a reject re-arms
    # it as a redo (the next entry then re-dispatches it once with the
    # corrective feedback) or a modify marks it edited for a fresh judgement
    # of the report as the human wrote it — judged, never dispatched over.
    # An approve accepts the failing report: the next entry discloses the
    # accepted FAIL, holds nothing, dispatches nothing and moves the cursor
    # past the wave (spec #12). A WARN on the report of that re-dispatch
    # accepts the report and settles the re-dispatch.
    _g4_held: list[tuple[ChapterStep, list[str]]] = []
    _g4_escalations: list[tuple[ChapterStep, list[str]]] = []
    for task in core_tasks + genre_tasks:
        _files = _wave_owed_paths(task, chapter, wave_chapters)
        _g4 = run_gate_g4(task.skill, _files, project_dir, chapter=chapter, phase="chapter_loop")
        _rk = _retry_key(chapter, task.skill)
        _core = _audit_short_name(task.skill) in G4_REDISPATCH_AUDITS
        _shadow_remaining: list[str] | None = None
        if _core:
            # Shadow demotion before the verdict, as the serial step loop does.
            _g4, _shadow_remaining = _shadow_route_g4(
                state, project_dir, _g4, chapter=chapter, skill=task.skill, rk=_rk
            )
            if gate_passed(_g4):
                _clear_retry_feedback(state, _rk)
                _mark_g4_redispatch(state, chapter, task.skill, None)
                continue
        if gate_passed(_g4):
            continue
        _emit = log.error if _g4.get("status") == GateStatus.FAIL else log.warning
        _emit(
            "parallel_wave_g4_failed",
            chapter=chapter,
            skill=task.skill,
            status=_g4.get("status"),
            must_fix=_g4.get("must_fix", []),
        )
        if not _core or task.skill in _undone_by_dispatch:
            # A genre audit's FAIL is disclosed only; a dispatch that failed or
            # a product the journal holds invalid is held by its own failure
            # path below — this verdict read no report of this entry.
            continue
        if _g4.get("status") != GateStatus.FAIL:
            # A WARN discloses the report and holds nothing. On the report of
            # the corrective re-dispatch it accepts that report: the re-dispatch
            # is settled, so a later entry judges the audit by its products and
            # dispatches it no more. On the report a modify handed back the
            # WARN is the edit's own verdict: settle the edit the same way.
            if _g4_redispatch_phase(state, chapter, task.skill) in ("owed", "edited"):
                _mark_g4_redispatch(state, chapter, task.skill, None)
            continue
        _must_fix = list(
            _shadow_remaining if _shadow_remaining is not None else _g4.get("must_fix", [])
        )
        _hard = _classify_g4_failures(_must_fix)[0] or ["G4.generic_failure: (no must_fix details)"]
        _step = next(s for s in CHAPTER_STEPS if s.skill == task.skill)
        if _g4_redispatch_phase(state, chapter, task.skill) == "accepted":
            # The human took this failing report as it stands by approving the
            # wave's escalation (spec #12): disclose the accepted FAIL, hold
            # nothing and re-arm nothing — the step is done and the wave's
            # close names the acceptance in its summary. The cursor moves on
            # instead of escalating the same verdict again.
            log.warning(
                "parallel_wave_g4_accepted",
                chapter=chapter,
                skill=task.skill,
                must_fix=list(_hard),
            )
            continue
        if _g4_redispatch_phase(state, chapter, task.skill) == "edited":
            # A modify handed this audit back for a judgement of the human's
            # edit (spec #12): the completion filter dispatched nothing over
            # it, so this verdict is the edit's own. Judged, the marker's job
            # is done — clear it and let the FAIL below stand as a first
            # verdict, re-arming the corrective redo over the report this
            # judgement just failed.
            _mark_g4_redispatch(state, chapter, task.skill, None)
        elif _g4_redispatch_phase(state, chapter, task.skill) is not None:
            # The corrective re-dispatch failed too — or its escalation is
            # resolved and the report on disk still fails: escalate instead
            # of re-dispatching. A reject moves the audit back to owed, so
            # the next entry re-dispatches it once with the corrective
            # feedback; a modify marks it edited for a judgement of the
            # human's edit.
            _mark_g4_redispatch(state, chapter, task.skill, "spent")
            _g4_escalations.append((_step, list(_hard)))
            continue
        state.set_retry_feedback(_rk, accumulate_retry_feedback(state, _rk, _hard))
        _mark_g4_redispatch(state, chapter, task.skill, "owed")
        _record_retry(state, chapter, task.skill)  # spec #83 T4 口径a
        _g4_held.append((_step, _hard))

    # Record review steps as done — EXCEPT those that stay undone: a failed
    # dispatch, an invalid product, a gate FAIL that owes its corrective
    # re-dispatch, or one that spent it.
    _not_done = _undone_by_dispatch | {step.skill for step, _items in _g4_held}
    for _escalated_step, _items in _g4_escalations:
        _not_done.add(_escalated_step.skill)
    for i in range(_FIRST_AUDIT_IDX, _LAST_AUDIT_IDX + 1):
        if i < len(CHAPTER_STEPS) and CHAPTER_STEPS[i].skill not in _not_done:
            state.add_step_done(chapter, CHAPTER_STEPS[i].skill)

    # Per-skill history entries (F341/F726, spec #27 T5): the cascade
    # (should_skip_audit/_get_audit_history) consumes exactly this shape.
    # hard_failures counts BLOCKING/CRITICAL markers in the audit report
    # artifact (the durable writer surface), not subprocess stdout.
    blocking_re = _BLOCKING_MARKER_RE
    # C33 R4 (F363): aggregate wave retry attempts into the durable budget
    # (single main-thread charge point for both waves + serial extensions).
    _charge_wave_retries(
        state,
        chapter,
        list(
            zip(
                core_wave + core_serial + genre_wave + genre_serial,
                core_results + genre_results,
                strict=True,
            )
        ),
    )
    cs = _get_chapter_state(state, chapter)
    for task, result in zip(
        core_wave + core_serial + genre_wave + genre_serial,
        core_results + genre_results,
        strict=True,
    ):
        short = _audit_short_name(task.skill)
        hard = 0
        for rel in task.all_output_paths():
            report = project_dir / rel
            if report.exists():
                text = read_audit_report(report)
                if text is not None:
                    hard += len(blocking_re.findall(text))
        cs.audit_results[short] = _wave_audit_entry(
            bool(result.success), hard, list(task.all_output_paths()), project_dir
        )

    # A core audit whose gate FAIL owes its corrective re-dispatch is held
    # through the serial step's failure path: the attempt is charged to the
    # step's durable retry budget, and the next entry re-dispatches it with
    # the feedback. One whose re-dispatch failed too escalates instead, the
    # review handed the feedback as its failure details.
    for _step, _hard in _g4_held:
        if _handle_failure(state, _step, chapter, "g4", project_dir):
            return True
        _emit_retry_event(
            project_dir,
            chapter=chapter,
            skill=_step.skill,
            reason={"kind": "g4_hard", "check_ids": list(_hard)},
            loop_id=state.chapter_loop.retry_budget_consumed.get(
                _retry_key(chapter, _step.skill), 0
            ),
        )
    if len(_g4_escalations) == 1:
        _escalated_step, _ = _g4_escalations[0]
        return _escalate_step_failure(
            state,
            _escalated_step,
            chapter,
            "g4",
            project_dir,
            state.increment_retry(chapter, _escalated_step.skill),
            failed_skills=[_escalated_step.skill],
            source=AUDIT_WAVE_SOURCE,
        )
    if _g4_escalations:
        return _escalate_step_failure(
            state,
            _g4_escalations[0][0],
            chapter,
            "g4",
            project_dir,
            failed_audits=_g4_escalations,
            source=AUDIT_WAVE_SOURCE,
        )

    # A core audit that failed to dispatch or left an invalid product holds
    # the cursor on the wave: no per-n close, no revision step. The
    # retry/escalation path is the serial step's. Genre-circle audits are
    # not fixed steps — a failure there stays disclosed in the consolidation.
    _blocked = next(
        (s for s in CHAPTER_STEPS if s.is_audit and s.skill in _undone_by_dispatch), None
    )
    if _blocked is not None:
        _dispatch_failed = _blocked.skill in _failed_audit_skills
        _failed_result = (
            next(
                (
                    r
                    for t, r in zip(core_wave + core_serial, core_results, strict=True)
                    if t.skill == _blocked.skill
                ),
                None,
            )
            if _dispatch_failed
            else None
        )
        return _handle_failure(
            state,
            _blocked,
            chapter,
            "dispatch" if _dispatch_failed else "g4",
            project_dir,
            failure_class=(
                classify_dispatch_failure(
                    returncode=_failed_result.returncode, stderr=_failed_result.stderr
                )
                if _failed_result is not None
                else None
            ),
        )
    if _g4_held:
        return False  # the cursor stays on the wave until the gate passes

    state.chapter_loop.step_index = _LAST_AUDIT_IDX + 1
    state.chapter_loop.current_step = ""

    # spec #109 T3: per-n close for EVERY bundle member — consolidation
    # summary, blocking detection (single-source sensors over the per-n
    # dimension reports), per-n state attribution, and revision routing
    # (see _wave_close_for_n). The cold-run breaker may raise ESCALATION per
    # n; every bundle member still gets its close, and the cursor is past
    # the wave either way.
    _close_skills = [t.skill for t in core_tasks + genre_tasks]
    # Results pair one-to-one with the dispatched lists, not with the roster
    # above: a re-entry dispatches fewer tasks than it lists.
    _dispatched_skills = [t.skill for t in core_wave + core_serial + genre_wave + genre_serial]
    _escalated = [
        _wave_close_for_n(
            state, project_dir, n, all_results, _close_skills, cascade_skipped, _dispatched_skills
        )
        for n in wave_chapters
    ]

    # Retry counters of every audit step — the block above may have charged
    # any of them, not only the entry step's.
    for _audit_step in CHAPTER_STEPS:
        if _audit_step.is_audit:
            _reset_retries(state, _audit_step, chapter)
    return _advance(
        state,
        _LAST_AUDIT_IDX,
        CHAPTER_STEPS[_LAST_AUDIT_IDX],
        chapter,
        project_dir=project_dir,
    ) or any(_escalated)


def _run_post_draft_pair_step(
    state: PipelineState, project_dir: Path, step_idx: int, step: ChapterStep, chapter: int
) -> bool:
    """Post-draft pair: lifecycle then settling, sequential single-writer (canary #16; spec #87 T3)."""
    lifecycle_step = CHAPTER_STEPS[_FORESHADOWING_LIFECYCLE_IDX]
    settling_step = CHAPTER_STEPS[_FORESHADOWING_LIFECYCLE_IDX + 1]

    lifecycle_result, settling_result = run_post_draft_pair(state)

    # State-settling failure: mark settling_failed and pause (spec §11).
    if not settling_result.success:
        from shenbi.pipeline.error_handler import handle_state_settle_failure

        if getattr(settling_result, "stderr", ""):
            # probe17 ch1 step 8 (adjudication #006): parallel-branch
            # parity with the serial dispatch-failure site — without this
            # the guard's pointed rejection message never reached the
            # retrying model and re-dispatches ran the original prompt
            # verbatim (blind-retry signature).
            state.set_retry_feedback(
                _retry_key(chapter, settling_step.skill),
                (
                    accumulate_retry_feedback(
                        state,
                        _retry_key(chapter, settling_step.skill),
                        [f"上一次派发失败（输出未落盘）：{settling_result.stderr}"],
                    )
                ),
            )
        handle_state_settle_failure(state, chapter)
        log.error(
            "chapter_state_settle_failed",
            chapter=chapter,
        )
        return True  # checkpoint raised, pause for human

    # Lifecycle failure: C33 R4 (F365 residual) — route to the failure
    # handler (retry budget + escalation) instead of silently continuing.
    if not lifecycle_result.success:
        log.error(
            "chapter_dispatch_failed",
            chapter=chapter,
            step=lifecycle_step.step_num,
            skill=lifecycle_step.skill,
        )
        if getattr(lifecycle_result, "stderr", ""):
            # probe17 ch1 step 7 (adjudication #006): same parity fix —
            # the serial site routes stderr into the corrective slot the
            # re-dispatch injects; this site dropped it, so the
            # increment-shape guard's teaching feedback was lost and all
            # three attempts emitted identical non-compliant shapes.
            state.set_retry_feedback(
                _retry_key(chapter, lifecycle_step.skill),
                (
                    accumulate_retry_feedback(
                        state,
                        _retry_key(chapter, lifecycle_step.skill),
                        [f"上一次派发失败（输出未落盘）：{lifecycle_result.stderr}"],
                    )
                ),
            )
        return _handle_failure(
            state,
            lifecycle_step,
            chapter,
            "dispatch",
            project_dir,
            failure_class=classify_dispatch_failure(
                returncode=lifecycle_result.returncode, stderr=lifecycle_result.stderr
            ),
        )

    # G4: structural validation for both steps (main thread only).
    for pstep in (lifecycle_step, settling_step):
        g4_files = resolve_g4_files(project_dir, pstep, chapter)
        g4 = run_gate_g4(pstep.skill, g4_files, project_dir, chapter=chapter, phase="chapter_loop")
        # spec #82 T3: shadow demotion routing (shared implementation).
        g4, _shadow_rem = _shadow_route_g4(
            state,
            project_dir,
            g4,
            chapter=chapter,
            skill=pstep.skill,
            rk=_retry_key(chapter, pstep.skill),
        )
        if _shadow_rem is not None:
            state.set_retry_feedback(
                _retry_key(chapter, pstep.skill),
                (
                    accumulate_retry_feedback(
                        state, _retry_key(chapter, pstep.skill), list(_shadow_rem)
                    )
                ),
            )
        if gate_passed(g4):
            # #18-4 (probe23): mirror the serial site's canary pop — a
            # PASSED retry must clear its corrective feedback, or the
            # audit-routed re-settle re-injects selections_uncovered
            # demands into a dispatch whose issues were already fixed.
            _clear_retry_feedback(state, _retry_key(chapter, pstep.skill))
        if not gate_passed(g4):
            log.warning(
                "parallel_post_draft_g4_failed",
                chapter=chapter,
                skill=pstep.skill,
            )
            # Fixcheck escalation ch1: store the must_fix for the retry
            # prompt (the serial audit-wave site does this; this site
            # previously left retry_feedback empty, so retries ran blind).
            state.set_retry_feedback(
                _retry_key(chapter, pstep.skill),
                (
                    accumulate_retry_feedback(
                        state, _retry_key(chapter, pstep.skill), list(g4.get("must_fix", []))
                    )
                ),
            )
            # C33 R4 (F365 residual): G4 failure escalates through the
            # failure handler instead of marking the step done anyway.
            # No pre-charge at this site (unlike the audit-wave G4
            # hard-fail path) → let _handle_failure charge the budget.
            return _handle_failure(state, pstep, chapter, "g4", project_dir)

    # Record both steps as done and advance past them. C30 F1112:
    # missing declared outputs downgrade — same semantics as the generic
    # success path (route to _handle_failure so the step retries and
    # escalates; final-review I1: silently advancing would complete the
    # chapter with un-updated truth).
    for pstep in (lifecycle_step, settling_step):
        if _step_output_exists(project_dir, pstep, chapter):
            state.add_step_done(chapter, pstep.skill)
            _reset_retries(state, pstep, chapter)
        else:
            log.warning(
                "step_output_missing_downgraded",
                chapter=chapter,
                step=pstep.skill,
                expected=pstep.output_path or "staging/truth/*.md",
            )
            return _handle_failure(state, pstep, chapter, "output_missing", project_dir)

    # Advance past both steps (idx 6 and 7 -> idx 8)
    next_idx = _FORESHADOWING_LIFECYCLE_IDX + 2  # 8
    state.chapter_loop.step_index = next_idx
    state.chapter_loop.current_step = (
        CHAPTER_STEPS[next_idx].skill if next_idx < len(CHAPTER_STEPS) else "chapter_complete"
    )

    if state.chapter_loop.step_index >= len(CHAPTER_STEPS):
        return _complete_chapter(state, chapter)

    # Raise state-settle checkpoint after both parallel steps complete.
    # --auto (F341, spec #6): mirror the serial branch's full auto-commit
    # body — staging commit + clear, NO checkpoint. Skipping only the
    # checkpoint would strand state-settle writes in staging/ where the
    # next resume's _cleanup_residual_staging wipes them (data-loss trap).
    _settle_outcome = _auto_settle_parallel(state, project_dir, chapter)
    if _settle_outcome is True:
        # auto committed: fall through to the chapter-completion check
        # (mirrors the serial _advance tail; the pre-existing completion
        # check above this block is normally the one that fires).
        if state.chapter_loop.step_index >= len(CHAPTER_STEPS):
            return _complete_chapter(state, chapter)
        return False
    settling_artifact = (
        resolve_chapter_path(settling_step.output_path, chapter)
        if settling_step.output_path
        else f"chapter-{chapter}/{settling_step.name}"
    )
    _ctx = (
        f"settle 双写 facts_ops 拒收：{_settle_outcome}"
        if isinstance(_settle_outcome, str)
        else f"Review {settling_step.name} for chapter {chapter}"
    )
    _raise_staging_checkpoint(
        state,
        settling_step,
        chapter,
        project_dir,
        checkpoint_type=CheckpointType.STATE_SETTLE,
        artifact=settling_artifact,
        context=_ctx,
    )
    return True


def _run_context_assembly_step(
    state: PipelineState, project_dir: Path, step_idx: int, step: ChapterStep, chapter: int
) -> None:
    """Context assembly (step 3): materialize packages; VOID pre-step — the pipeline-internal branch owns the advance (spec #72/#87)."""
    for n in bundle_chapters(project_dir, chapter):
        _run_context_assembly(project_dir, n)


def _run_pipeline_internal_step(
    state: PipelineState, project_dir: Path, step_idx: int, step: ChapterStep, chapter: int
) -> bool:
    """Pipeline-internal steps (not dispatched): advance without dispatch/G4 (spec #87 T3 extraction)."""
    # ── Linguistic drift check (non-blocking, except ESCALATE) ────────
    if step.skill == "pipeline-linguistic-drift-check":
        _run_linguistic_drift_check(project_dir, chapter)

    # ── Scene split + promotion (spec #72, deterministic) ─────────────
    if step.skill == "pipeline-scene-split":
        issues = _run_scene_split_step(project_dir, chapter)
        if not issues:
            # R4-I2 rehang (spec 3b-⑦): the four post-draft checks run
            # HERE — pipeline- steps return at this branch's tail and
            # never reach the generic success tail where they used to sit.
            for n in bundle_chapters(project_dir, chapter):
                _check_volume_map_alignment(project_dir, n)
                _run_g4_checks(state, n)
                chapter_path = project_dir / "chapters" / f"chapter-{n}.md"
                if chapter_path.exists():
                    chapter_text = chapter_path.read_text(encoding="utf-8")
                    wc_issues = _check_word_count_bounds(chapter_text, project_dir=project_dir)
                    for issue in wc_issues:
                        log.warning("word_count_bounds", chapter=n, issue=issue)
        if issues:
            log.error("scene_split_failed", chapter=chapter, issues=issues[:5])
            drafting_step = next(s for s in CHAPTER_STEPS if s.skill == "shenbi-chapter-drafting")
            # 熔断重派 drafting（标记/带违例的修复者是 LLM 产物侧）；
            # 失败归类确定性门（FailureClass.DETERMINISTIC_GATE 语义面）
            state.set_retry_feedback(
                _retry_key(chapter, drafting_step.skill),
                (
                    accumulate_retry_feedback(
                        state,
                        _retry_key(chapter, drafting_step.skill),
                        [f"pipeline-scene-split: {i}" for i in issues],
                    )
                ),
            )
            drafting_idx = next(
                i for i, s in enumerate(CHAPTER_STEPS) if s.skill == "shenbi-chapter-drafting"
            )
            # spec #81 §2: monitor-rewind RETRY (issues kept as the
            # pre-formatted strings scene_splitter produces; the numeric
            # diff-dict form is a recorded deviation, deferred).
            _record_retry(state, chapter, drafting_step.skill)  # spec #83 T4 口径a
            _emit_retry_event(
                project_dir,
                chapter=chapter,
                skill=drafting_step.skill,
                reason={"kind": "monitor_rewind", "chapter": chapter, "issues": list(issues)},
                loop_id=(consumed := state.increment_retry_budget(chapter, drafting_step.skill)),
            )
            # DURABLE budget trail (retry_budget_consumed, NOT retry_counts —
            # a successful drafting re-dispatch resets retry_counts and the
            # rewind loop would spin forever): mirror the G4 hard-fail path.
            # spec #91 T4: increment FIRST, then emit with loop_id=consumed
            # (the returned value already includes the +1).
            if consumed > state.config.max_audit_retries:
                set_checkpoint(
                    state,
                    CheckpointType.ESCALATION,
                    chapter=chapter,
                    context=(
                        f"pipeline-scene-split 熔断重派超预算（{consumed - 1} 次）: "
                        + "; ".join(issues[:3])
                    ),
                )
                return True
            state.chapter_loop.step_index = drafting_idx
            state.chapter_loop.current_step = drafting_step.skill
            return False

    state.add_step_done(chapter, step.skill)
    _reset_retries(state, step, chapter)
    return _advance(state, step_idx, step, chapter, project_dir=project_dir)


def _pre_dispatch_hooks(
    step: ChapterStep, state: PipelineState, project_dir: Path, chapter: int
) -> tuple[list[str], list[str]] | None:
    """Pre-dispatch hooks (== matching verbatim); returns settle-guard outcome, routing stays with the caller (spec #87 T3)."""
    outcome: tuple[list[str], list[str]] | None = None
    if step.is_revision:
        write_audit_aggregate(project_dir, chapter)
    if step.settles_state:
        outcome = _pre_settle_guard(state, project_dir, chapter)
    return outcome


def _on_dispatch_failure(
    step: ChapterStep, state: PipelineState, project_dir: Path, chapter: int, result: Any
) -> bool | None:
    """Failure-branch hooks, three-state: None=no arm (generic route), True=checkpoint, False=retry passthrough (spec #87 T3)."""
    if step.settles_state:
        from shenbi.pipeline.error_handler import handle_state_settle_failure

        handle_state_settle_failure(state, chapter)
        log.error(
            "chapter_state_settle_failed",
            chapter=chapter,
            step=step.step_num,
        )
        return True  # checkpoint raised, pause for human
    if step.emits_resonance:
        from shenbi.pipeline.error_handler import handle_scoring_failure

        retry, fc = handle_scoring_failure(state, result.returncode)
        if retry:  # pragma: no cover — no retry path remains; kept for API truth
            log.warning(
                "scoring_failure_retry",
                chapter=chapter,
                exit_code=result.returncode,
            )
            return False
        log.warning(
            "scoring_failure_deterministic",
            chapter=chapter,
            exit_code=result.returncode,
            failure_class=fc.value,
        )
        return _handle_failure(state, step, chapter, "scoring", project_dir, failure_class=fc)
    return None


def _on_resonance_success(
    step: ChapterStep, state: PipelineState, project_dir: Path, chapter: int
) -> None:
    """Resonance-position success tail (before the output gate); void fall-through (spec #87 T3)."""
    if step.emits_resonance:
        _parse_and_persist_resonance(state, project_dir, chapter, source="serial_step")

        route_revision_after_resonance(state, project_dir, chapter)


def _on_revision_success(
    step: ChapterStep,
    state: PipelineState,
    project_dir: Path,
    step_idx: int,
    chapter: int,
    retry_key: str,
) -> bool:
    """Revision-position success tail (after add_done/reset): decisions/stale/revalidate/redispatch; block returns are the hook return (spec #87 T3)."""
    # After chapter-revision step succeeds, ensure decisions file exists
    if step.is_revision:
        _ensure_revision_decisions_exists(project_dir, chapter, state, log)
        # spec #83 T2 写入者：修订完成→declarations_stale=True（无条件置位；
        # 清除点见下——复验绿复同步处＋settle 摄取成功后，§11 双清除点）
        _get_chapter_state(state, chapter).declarations_stale = True
        # spec #72 施工面 9: post-revision revalidation (marker diff + scene
        # checks + band) — R3-C1: the revision G4 only validates the
        # decisions JSON; prose was never re-checked before this wiring.
        rev_issues = _revalidate_revised_chapter(project_dir, chapter)
        if rev_issues:
            log.warning("revision_revalidation_failed", chapter=chapter, issues=rev_issues[:5])
            # spec #83 §10 行 3：id-first 项过 shadow demote（rev_issues 混合既有
            # 无 id 串——只对 G4. 前缀项 demote，其余保持既有路由）
            from shenbi.gates.g4.shadow import demote_must_fix, emit_shadow_warn_trace

            _id_items = [i for i in rev_issues if i.startswith("G4.")]
            _plain = [i for i in rev_issues if not i.startswith("G4.")]
            _demoted, _hard = demote_must_fix(project_dir, _id_items)
            for _dw in _demoted:
                log.warning("shadow_gate_demoted", chapter=chapter, skill=step.skill, item=_dw)
                emit_shadow_warn_trace(project_dir, chapter, _dw)
            if _plain or _hard:  # all-demoted 不得写空反馈头——shadow 契约要求
                # 复刻 retry_feedback 清理（PASS-with-warnings），非注入 vacuous 模板
                state.set_retry_feedback(
                    retry_key,
                    accumulate_retry_feedback(
                        state, retry_key, [f"修订重验: {i}" for i in (_plain + _hard)]
                    ),
                )
                return _handle_failure(state, step, chapter, "g4", project_dir)
            _clear_retry_feedback(state, retry_key)  # 全 demoted → 清理旧反馈
        else:
            # spec #83 §11 清除点 1（复验谓词全绿复同步处）：三类声明已同步——
            # 快乐路径清除（防「拒收→摄取永不发生→清除不可达」死锁的另一清除点在摄取步）
            _get_chapter_state(state, chapter).declarations_stale = False
        # Probe2 matrix-D gap: an audit-routed (step-15) revision changed the
        # chapter AFTER settle, but nothing queued a re-settlement — truth
        # files kept the PRE-revision draft's facts until a checkpoint-routed
        # revision (a27ccf4e's PER_CHAPTER DERIVED_TRUTH_MAP entries)
        # happened to fire. Queue the same settle re-dispatch here; the
        # orchestration loop-top executes it (staging-gated, re-raises
        # STATE_SETTLE) before the next chapter starts.
        if not any(
            d.get("skill") == "shenbi-state-settling" and d.get("chapter") == chapter
            for d in state.pending_re_dispatches
        ):
            state.pending_re_dispatches.append(_audit_routed_settle_redispatch_entry(chapter))
            log.info(
                "re_dispatch_queued",
                skill="shenbi-state-settling",
                checkpoint="per_chapter",
                chapter=chapter,
                reason="audit_routed_revision",
            )

    return _advance(state, step_idx, step, chapter, project_dir=project_dir)


def _run_serial_dispatch_step(
    state: PipelineState, project_dir: Path, step_idx: int, step: ChapterStep, chapter: int
) -> bool:
    """Generic serial dispatch: prompt build, hooks, dispatch, failure/success tails (spec #87 T3 extraction)."""
    # Build dispatch prompt (staging steps write to staging/).
    # spec #72: planning/drafting dispatch ONCE per bundle covering both
    # chapters (planning = two independent memos; drafting = one marked
    # cluster product) — follower chapters skip these steps via steps_done.
    bundle_set = (
        bundle_chapters(project_dir, chapter)
        if step.skill in _BUNDLE_DISPATCH_SKILLS
        else [chapter]
    )
    if len(bundle_set) > 1:
        prompt = (
            f"Execute {step.skill} for chapters {bundle_set[0]},{bundle_set[1]} "
            f"(ONE dispatch covering BOTH chapters). Project dir: {project_dir}"
        )
    else:
        prompt = f"Execute {step.skill} for chapter {chapter}. Project dir: {project_dir}"
    if step.uses_staging:
        prompt += " Write output to staging/ directory."
    if step.is_revision:
        prompt += _revision_mode_addendum(state, chapter)

    # One-shot MODIFY feedback + prior-attempt G4 corrective feedback
    # (shared with the parallel post-draft builder — see helper docstring).
    prompt = _append_feedback_injections(prompt, state, chapter, step.skill, project_dir)
    retry_key = _retry_key(chapter, step.skill)

    # Pre-dispatch hooks (spec #87 T3); guard MUST precede dispatch (audit-T5 C1).
    _pre = _pre_dispatch_hooks(step, state, project_dir, chapter)
    if _pre is not None:
        _st_demoted, _st_hard = _pre
        if _st_hard:
            state.set_retry_feedback(
                retry_key, accumulate_retry_feedback(state, retry_key, _st_hard)
            )
            return _handle_failure(state, step, chapter, "g4", project_dir)
    # Dispatch the skill. The explicit [path-context] carrier makes the
    # chapter authoritative on the API route: bundle prompts ("chapters 1,2")
    # defeat extract_chapter's singular regex, and a None chapter silently
    # genesis-skips every {N}/{N+1} write placeholder (regen v3 F1).
    result = dispatch_skill(
        step.skill,
        project_dir,
        prompt,
        ctx=DispatchContext(
            uses_staging=step.uses_staging,
            state=state,
            path_context=PathContext(chapter=chapter),
        ),
    )

    # Spec #81 §3: post-dispatch loop-phase escape-hatch drift check.
    # Note (detection latency): the parallel review-wave blocks return
    # before this serial dispatch site, so wave-accrued drift surfaces at
    # the NEXT serial dispatch — a known cost of the phase-check placement
    # (spec-pinned), not a defect.
    if _check_escape_hatch_drift(state, project_dir, chapter):
        return True  # escalation checkpoint raised, pause for human

    if not result.success:  # three-state hooks (spec #87 T3)
        _fail = _on_dispatch_failure(step, state, project_dir, chapter, result)
        if _fail is not None:
            return _fail
        log.error(
            "chapter_dispatch_failed",
            chapter=chapter,
            step=step.step_num,
            skill=step.skill,
        )
        if getattr(result, "stderr", ""):
            # probe14 #2 parity with genesis: dispatch failures (parse/
            # quarantine) retried blind — the stderr carries the missing-path
            # signature + expected ### FILE format; route it into the
            # corrective slot the re-dispatch injects.
            state.set_retry_feedback(
                retry_key,
                accumulate_retry_feedback(
                    state, retry_key, [f"上一次派发失败（输出未落盘）：{result.stderr}"]
                ),
            )
        return _handle_failure(
            state,
            step,
            chapter,
            "dispatch",
            project_dir,
            failure_class=classify_dispatch_failure(
                returncode=result.returncode, stderr=result.stderr
            ),
        )

    # G4: skill-specific structural validation (every dispatched step).
    g4_files = resolve_g4_files(project_dir, step, chapter)
    g4 = run_gate_g4(step.skill, g4_files, project_dir, chapter=chapter, phase="chapter_loop")
    # spec #82 T3: shadow demotion BEFORE classification (gates stay pure).
    # spec #82 T3 (final unification): single shared implementation.
    g4, _shadow_remaining = _shadow_route_g4(
        state, project_dir, g4, chapter=chapter, skill=step.skill, rk=retry_key
    )
    if gate_passed(g4):
        # Canary defect 'retry_feedback 永不清': stale corrective feedback
        # from a prior failure stayed injected into every later dispatch.
        _clear_retry_feedback(state, retry_key)
    if not gate_passed(g4):
        must_fix: list[str] = (
            _shadow_remaining if _shadow_remaining is not None else list(g4.get("must_fix", []))
        )
        hard_fails, soft_fails, warn_fails = _classify_g4_failures(must_fix)

        # Edge case: G4 failed but must_fix was empty or all items unmatched.
        # Treat as a single generic HARD failure (conservative default).
        if not hard_fails and not soft_fails and not warn_fails:
            hard_fails = ["G4.generic_failure: (no must_fix details)"]

        for w in warn_fails:
            log.info("chapter_g4_warn", chapter=chapter, step=step.step_num, item=w)

        for s in soft_fails:
            tracker_key = check_id(s)
            tracker = state.chapter_loop.soft_fail_trackers.get(tracker_key)
            if tracker is None:
                tracker = SoftFailTracker(check_id=tracker_key)
                state.chapter_loop.soft_fail_trackers[tracker_key] = tracker
            should_escalate = tracker.record(chapter)
            log.warning(
                "chapter_g4_soft_fail",
                chapter=chapter,
                step=step.step_num,
                item=s,
                occurrences=len(tracker.occurrences),
            )
            if should_escalate:
                log.error(
                    "chapter_g4_soft_escalated",
                    chapter=chapter,
                    check_id=tracker_key,
                    occurrences=tracker.occurrences,
                )
                # Spec 22 E32: route the orphaned escalation signal to the
                # check_escalation consumer + dispatch escalation-review.
                _check_soft_fail_escalation(state, Path(project_dir), chapter)

        if hard_fails:
            # 束4 裁决 #10/#11（2026-11-05）：整覆写→失败族累积（防回退令节
            # 持存此前轮已点名族——单轮反馈令模型逐轮丢持振荡，修一漏一）。
            state.set_retry_feedback(
                retry_key, accumulate_retry_feedback(state, retry_key, hard_fails)
            )
            # spec #81 §2: structured RETRY event (both re-dispatch branches
            # below share this emission point — per-chapter _handle_failure
            # route and the direct auto-retry route).
            _record_retry(state, chapter, step.skill)  # spec #83 T4 口径a
            _emit_retry_event(
                project_dir,
                chapter=chapter,
                skill=step.skill,
                reason={"kind": "g4_hard", "check_ids": list(hard_fails)},
                loop_id=(consumed := state.increment_retry_budget(chapter, step.skill)),
            )
            # Durable budget trail for both paths (spec §3.1).
            # spec #91 T4: increment FIRST, then emit with loop_id=consumed.
            if consumed > state.config.max_audit_retries:
                raise RetryExhaustedError(
                    f"Retry budget ({state.config.max_audit_retries}) exhausted for {retry_key} "
                    f"(consumed {consumed})"
                )
            if state.config.per_chapter_review_enabled:
                # Budget already consumed above; prevent _handle_failure from
                # double-incrementing the durable counter.
                return _handle_failure(
                    state, step, chapter, "gate", project_dir, budget_pre_consumed=True
                )
            count = state.increment_retry(chapter, step.skill)
            if count <= 1:
                log.info(
                    "chapter_g4_retry_auto_hard",
                    chapter=chapter,
                    step=step.step_num,
                    attempt=count,
                    hard_fails=hard_fails,
                )
                return False
            log.info("chapter_g4_continue_auto", chapter=chapter, step=step.step_num)
            state.reset_retry(chapter, step.skill)
        # No hard fails → fall through to advance

    # G3: scoring independence for requires_independent_agent skills.
    if requires_independent(step.skill):
        g3 = run_gate_g3(step.skill, project_dir, chapter=chapter, phase="chapter_loop")
        if not gate_passed(g3):
            log.error(
                "chapter_g3_failed",
                chapter=chapter,
                step=step.step_num,
                skill=step.skill,
            )
            return _handle_failure(state, step, chapter, "gate", project_dir)

    _on_resonance_success(step, state, project_dir, chapter)  # after-resonance tail

    # Success: record, reset retries, advance. C30 F1112: a step whose
    # declared output is missing must NOT be recorded as done — downgrade
    # (skip the done-marking) with a WARN so state never claims completion
    # without the product on disk.
    if not _step_output_exists(project_dir, step, chapter):
        # Downgrade = not done. Route through the failure path so the step
        # RETRIES and eventually escalates (audit-T4 I1: silently advancing
        # would permanently skip a productless step).
        log.warning(
            "step_output_missing_downgraded",
            chapter=chapter,
            step=step.skill,
            expected=step.output_path,
        )
        return _handle_failure(state, step, chapter, "output_missing", project_dir)
    # spec #72: bundle-dispatch steps complete for BOTH chapters atomically
    for n in bundle_set:
        state.add_step_done(n, step.skill)
    _reset_retries(state, step, chapter)

    return _on_revision_success(step, state, project_dir, step_idx, chapter, retry_key)
