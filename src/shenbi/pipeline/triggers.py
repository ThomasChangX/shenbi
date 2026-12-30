"""Complete deterministic trigger system. Spec sections 6.4-6.6.

Determines which periodic/conditional skills fire after each chapter
completes, and provides ordered execution for each trigger category.

Trigger categories (spec section 6.4)::

    if N % 12 == 0:
        -> memory-distill L2 (arc distillation)
        -> score-arc (arc scoring, G3)
        -> style-learning (periodic update)

    if N % 36 == 0:
        -> memory-distill L4 (stratum distillation) -- FIRST  [I14]
        -> score-stratum (stratum scoring, G3)       -- SECOND [I14]

    if is_volume_boundary(N):
        -> foreshadowing-resolve
        -> volume-consolidation L3
        -> review-arc-payoff
        -> score-volume (G3)
        -> memory-distill L5 (book spine rolling review)
        -> style-learning (volume-level update)
        -> drift-guidance volume-level
        -> volume boundary expansion (section 6.5)
        -> [CHECKPOINT: volume-boundary]
        -> snapshot-manage (volume-boundary full snapshot)

    if N == total_chapters:
        -> book_closure (transition to Phase 3)

Write-order constraint [I14]: when ch%36 and volume_boundary both fire,
memory-distill L4 writes data fields first, then score-stratum writes
diagnostic fields. This is enforced by the ordered step list produced by
:func:`get_trigger_steps`.

Genre-config runtime update (section 6.6): when the same drift warning
has been propagated >= :data:`DRIFT_THRESHOLD` times and
``config.genre_config_update_on_drift`` is True, the trigger fires.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shenbi.logging import get_logger

from shenbi.config.config_coherence import rollback_genre_config
from shenbi.pipeline.dispatch_helper import DispatchContext, dispatch_skill, run_gate_g4
from shenbi.pipeline.machine import set_checkpoint
from shenbi.pipeline.state import CheckpointType, PipelineState, retry_key
from shenbi.safe_write import now_iso
from shenbi.status import gate_passed

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Intervals (spec section 6.4)
# ---------------------------------------------------------------------------

#: Arc-cycle interval: memory-distill L2 + score-arc + style-learning.
STYLE_INTERVAL = 12

#: Stratum-cycle interval: memory-distill L4 + score-stratum.
STRATUM_INTERVAL = 36

#: Genre-config drift threshold (section 6.6): same warning propagated
#: this many times triggers a genre-config update.
DRIFT_THRESHOLD = 3

#: Path to the audit drift log (relative to project_dir, section 6.7).
AUDIT_DRIFT_PATH = "truth/audit_drift.md"

# Re-imported from _shared: read_volume_boundaries (used internally by
# is_volume_boundary). Volume-map parsing domain was extracted to _shared to
# break the Cluster 1 cycle (context_assemble -> triggers back-edge).
from shenbi.pipeline._shared import read_volume_boundaries


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _style_profile_is_stale(project_dir: Path) -> bool:
    """True if style_profile.md is still bootstrap mode with >=3 chapters done.

    Used by check_triggers() for self-heal: when the periodic/volume trigger
    did not fire (or fired but failed to persist), and the profile is still in
    bootstrap mode, force r.style_learning = True on the next check so the
    profile gets refreshed.
    """
    # Count completed chapters on disk
    chapters_dir = project_dir / "chapters"
    if not chapters_dir.exists():
        return False
    # F374 (spec #27 T5): exclude pre-revision backups
    # (_create_pre_revision_backup writes chapter-{N}-pre-rev.md) — they
    # inflate the count and falsely trip the stale/self-heal path.
    chapter_count = len(
        [f for f in chapters_dir.glob("chapter-*.md") if not f.name.endswith("-pre-rev.md")]
    )
    if chapter_count < 3:
        return False

    profile = project_dir / "style" / "style_profile.md"
    if not profile.exists():
        return True  # No profile at all despite >=3 chapters

    text = profile.read_text(encoding="utf-8")
    # Bootstrap markers (match either YAML frontmatter or prose form)
    is_bootstrap = (
        "confidence: low" in text
        or "Generation mode: Seed" in text
        or "generation_mode: seed_fingerprint" in text
    )
    sample_count_match = re.search(r"[Ss]ample.{0,20}count.{0,5}(\d+)", text)
    sample_count = int(sample_count_match.group(1)) if sample_count_match else 0
    return is_bootstrap and sample_count == 0


# ---------------------------------------------------------------------------
# Trigger result
# ---------------------------------------------------------------------------


@dataclass
class TriggerResult:
    """Which triggers fire for a given chapter (spec section 6.4-6.6).

    All fields default to False; :func:`check_triggers` sets them.
    """

    l2_distill: bool = False
    l4_distill: bool = False
    volume_boundary: bool = False
    style_learning: bool = False
    book_closure: bool = False
    score_arc: bool = False
    score_stratum: bool = False
    score_volume: bool = False
    genre_config_update: bool = False

    def any_triggered(self) -> bool:
        """True if any trigger flag is set."""
        return any(
            getattr(self, f)
            for f in (
                "l2_distill",
                "l4_distill",
                "volume_boundary",
                "style_learning",
                "book_closure",
                "score_arc",
                "score_stratum",
                "score_volume",
                "genre_config_update",
            )
        )


@dataclass
class TriggerStep:
    """One triggered skill execution (spec section 6.4-6.5).

    Attributes:
        skill: Full ``shenbi-*`` skill name.
        mode: Dispatch hint (e.g. ``"L2"``, ``"L4"``, ``"L5"``, ``"expand"``).
        output_path: Expected output relative to project_dir (for G4).
        requires_g3: Whether to run G3 (scoring independence) after dispatch.
        category: Which trigger category this step belongs to. Used by the
            volume-boundary logic to raise a checkpoint at the end.
    """

    skill: str
    mode: str = ""
    output_path: str = ""
    requires_g3: bool = False
    category: str = ""


# ---------------------------------------------------------------------------
# Ordered trigger step table
#
# Each entry maps a TriggerResult flag to the skills that should execute when
# that flag is True. The list is pre-ordered to satisfy [I14] and the spec's
# section ordering (arc-cycle before stratum-cycle before volume-boundary).
# ---------------------------------------------------------------------------

TRIGGER_STEPS: list[TriggerStep] = [
    # Arc-cycle (ch%12) -- L2 distill before score-arc.
    TriggerStep(
        skill="shenbi-memory-distill",
        mode="L2",
        output_path="truth/arcs/arc-N.md",
        category="l2_distill",
    ),
    TriggerStep(
        skill="shenbi-score-arc",
        output_path="audits/arc-N-score.md",
        requires_g3=True,
        category="score_arc",
    ),
    # Stratum-cycle (ch%36) -- L4 distill BEFORE score-stratum [I14].
    TriggerStep(
        skill="shenbi-memory-distill",
        mode="L4",
        output_path="truth/book_strata.md",
        category="l4_distill",
    ),
    TriggerStep(
        skill="shenbi-score-stratum",
        output_path="audits/stratum-N-score.md",
        requires_g3=True,
        category="score_stratum",
    ),
    # Style-learning (periodic, ch%12 or volume boundary).
    TriggerStep(
        skill="shenbi-style-learning",
        output_path="style/style_profile.md",
        category="style_learning",
    ),
    # Volume-boundary skills (section 6.4 volume block + 6.5 expansion).
    # phase3 esc#3: the step's product is the audits report (the truth-side
    # hook updates ride as increments alongside); pointing G4 at the report
    # matches the score/payoff siblings' convention.
    TriggerStep(
        skill="shenbi-foreshadowing-resolve",
        output_path="audits/volume-N-foreshadowing.md",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-volume-consolidation",
        mode="L3",
        output_path="truth/volume_summaries.md",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-review-arc-payoff",
        output_path="audits/volume-N-payoff.md",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-score-volume",
        output_path="audits/volume-N-score.md",
        requires_g3=True,
        category="score_volume",
    ),
    TriggerStep(
        skill="shenbi-memory-distill",
        mode="L5",
        output_path="truth/book_spine.md",
        category="volume_boundary",
    ),
    # Style-learning within the volume block (spec section 6.4 position 6:
    # score-volume -> memory-distill L5 -> style-learning -> drift-guidance).
    TriggerStep(
        skill="shenbi-style-learning",
        output_path="style/style_profile.md",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-drift-guidance",
        mode="volume",
        output_path="truth/drift_guidance.md",
        category="volume_boundary",
    ),
    # Volume-boundary expansion (section 6.5: progressive creation).
    TriggerStep(
        skill="shenbi-character-design",
        mode="expand",
        output_path="characters/",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-faction-builder",
        output_path="world/factions.md",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-location-builder",
        output_path="world/locations.md",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-relationship-map",
        output_path="characters/relationships.md",
        category="volume_boundary",
    ),
    TriggerStep(
        skill="shenbi-plot-thread-weaver",
        output_path="outline/thread_map.md",
        category="volume_boundary",
    ),
    # Genre-config runtime update (section 6.6).
    TriggerStep(
        skill="shenbi-genre-config",
        output_path="genre-config.json",
        category="genre_config_update",
    ),
]


# ---------------------------------------------------------------------------
# Volume-boundary detection
# ---------------------------------------------------------------------------


def is_volume_boundary(chapter: int, project_dir: Path | str) -> bool:
    """True if *chapter* is the last chapter of any volume."""
    return chapter in read_volume_boundaries(project_dir)


# ---------------------------------------------------------------------------
# Genre-config drift detection (section 6.6)
# ---------------------------------------------------------------------------

# F375/F643 (spec #27 T5): the drift writer's real format is
# ``- [{kind}] {dim}: {detail}`` (skill_utils/drift_detection/compute_drift.py
# _append_audit) with kind ∈ DriftKind — the old ``warning:`` prose pattern
# matched zero production lines. Two capture groups: kind and dim. The stable
# repeat-identity is kind+dim — the writer's detail embeds chapter-specific
# text, so counting full strings could never reach the threshold.
_DRIFT_KINDS = "monotonic_decline|below_mean_2sigma|volume_decline"
_WARNING_RE = re.compile(
    rf"^\s*-\s*\[({_DRIFT_KINDS})\]\s*([^:\uff1a]+)[:\uff1a]",
    re.IGNORECASE | re.MULTILINE,
)


def count_drift_alerts(project_dir: Path | str) -> int:
    """Count drift-finding entries in ``truth/audit_drift.md`` (real writer)."""
    if not project_dir:
        return 0
    drift_file = Path(project_dir) / AUDIT_DRIFT_PATH
    if not drift_file.exists():
        return 0
    return len(_WARNING_RE.findall(drift_file.read_text(encoding="utf-8")))


def check_genre_config_drift(project_dir: Path | str) -> bool:
    """True if the same drift warning has propagated >= :data:`DRIFT_THRESHOLD` times.

    Reads ``truth/audit_drift.md`` (section 6.7 rolling window) and counts
    repeated warning strings. Returns False if the file is missing or no
    warning reaches the threshold.
    """
    if not project_dir:
        raise ValueError("check_genre_config_drift: project_dir is required")
    project_dir = Path(project_dir)
    drift_file = project_dir / AUDIT_DRIFT_PATH
    if not drift_file.exists():
        return False

    text = drift_file.read_text(encoding="utf-8")
    warnings: list[str] = []
    for m in _WARNING_RE.finditer(text):
        warnings.append(f"{m.group(1)}:{m.group(2).strip()}")

    if not warnings:
        return False

    counts = Counter(warnings)
    return any(c >= DRIFT_THRESHOLD for c in counts.values())


# ---------------------------------------------------------------------------
# Total chapters recompute (A1)
# ---------------------------------------------------------------------------


def _update_total_chapters(state: PipelineState) -> None:
    """Delegate to _shared.update_total_chapters (single source, spec #6 R2)."""
    from shenbi.pipeline._shared import update_total_chapters

    update_total_chapters(Path(state.project_dir))


# ---------------------------------------------------------------------------
# Public API: check_triggers
# ---------------------------------------------------------------------------


def _emotion_injection_active(project_dir: Path | str, chapter: int) -> bool:
    """Spec #78: >=3 adjacent cold chapters (emotion-band family) in window."""
    try:
        from shenbi.text.recall_weight import cold_run

        return cold_run(Path(project_dir), chapter, lookback=5) >= 3
    except Exception:  # noqa: BLE001 (trigger-side best effort — never block)
        return False


def check_triggers(state: PipelineState, chapter: int, total_chapters: int) -> TriggerResult:
    """Determine which triggers fire after *chapter* (spec section 6.4-6.6).

    Pure detection function: returns a :class:`TriggerResult` with all
    applicable flags set. Does not dispatch any skills.

    Args:
        state: Current pipeline state (project_dir used for volume-map reading).
        chapter: 1-based chapter number just completed.
        total_chapters: From ``novel.json.total_chapters`` (dynamic, section 4.2).
    """
    r = TriggerResult()

    project_dir = Path(state.project_dir)

    # Arc-cycle (ch%12).
    if chapter > 0 and chapter % STYLE_INTERVAL == 0:
        r.l2_distill = True
        r.score_arc = True
        r.style_learning = True

    # Stratum-cycle (ch%36) -- [I14]: L4 before score-stratum in execution.
    if chapter > 0 and chapter % STRATUM_INTERVAL == 0:
        r.l4_distill = True
        r.score_stratum = True

    # Volume boundary (from volume_map.md).
    if chapter > 0:
        if is_volume_boundary(chapter, project_dir):
            r.volume_boundary = True
            r.score_volume = True
            r.style_learning = True

    # Genre-config drift (section 6.6) — spec #78 cross-family suppression:
    # when the emotion-band family's escalation injection is active in this
    # window (>=3 adjacent cold chapters), the config-tuning trigger yields
    # (改向优先——injected escalation nodes carry the corrective load).
    if state.config.genre_config_update_on_drift:
        if check_genre_config_drift(project_dir) and not _emotion_injection_active(
            project_dir, chapter
        ):
            r.genre_config_update = True

    # Book closure (last chapter or beyond).
    if chapter >= total_chapters:
        r.book_closure = True

    # Self-heal: if style profile is still bootstrap with >=3 chapters done,
    # force the style_learning trigger even when the periodic/volume condition
    # did not fire. This recovers from cases where the trigger ran but failed
    # to persist (handled by run_triggered_skills failure visibility below).
    if not r.style_learning and _style_profile_is_stale(project_dir):
        log.warning("style_learning_self_heal_triggered", chapter=chapter)
        r.style_learning = True

    return r


# Execution order helper
# ---------------------------------------------------------------------------


def get_trigger_steps(result: TriggerResult) -> list[TriggerStep]:
    """Return the ordered list of skills to execute for *result*.

    Filters :data:`TRIGGER_STEPS` by the flags set in *result*, preserving
    the pre-defined order. This enforces [I14] (memory-distill L4 before
    score-stratum) and the spec's section ordering.

    ``shenbi-style-learning`` has two table entries: a periodic one
    (``category="style_learning"``, for the ch%12 arc-cycle) and a
    volume-boundary one (``category="volume_boundary"``, positioned after
    memory-distill L5 and before drift-guidance per spec section 6.4). When a
    volume boundary fires, the periodic entry is suppressed so style-learning
    runs exactly once, at the volume-block position.
    """
    active_flags = {
        f
        for f in (
            "l2_distill",
            "l4_distill",
            "volume_boundary",
            "style_learning",
            "score_arc",
            "score_stratum",
            "score_volume",
            "genre_config_update",
        )
        if getattr(result, f)
    }
    # Volume boundary: style-learning is handled by the volume_boundary entry
    # at the correct block position; drop the standalone periodic entry so the
    # skill fires once (spec section 6.4).
    if result.volume_boundary:
        active_flags.discard("style_learning")
    return [step for step in TRIGGER_STEPS if step.category in active_flags]


# Step identity in persisted state
# ---------------------------------------------------------------------------

#: Suffix of the ``trigger_steps_done`` entry that marks a whole fan-out as
#: passed; a passed step is recorded as ``"<chapter>:<skill>[:<mode>]"``.
FANOUT_DONE_SUFFIX = ":@fanout-done"


def fanout_done_key(chapter: int) -> str:
    """``trigger_steps_done`` entry: the trigger fan-out of *chapter* passed."""
    return f"{chapter}{FANOUT_DONE_SUFFIX}"


def is_fanout_done_key(entry: str) -> bool:
    """True when *entry* is a whole-fan-out mark (see :func:`fanout_done_key`)."""
    return entry.endswith(FANOUT_DONE_SUFFIX)


def trigger_feedback_key(chapter: int, skill: str, mode: str = "") -> str:
    """``retry_feedback`` slot of one triggered step; a mode owns its own slot."""
    return f"ch{chapter}-{skill}:{mode}" if mode else retry_key(chapter, skill)


def _step_keys(chapter: int, step: TriggerStep) -> tuple[str, str]:
    """(progress entry, feedback slot) of *step* at *chapter*."""
    done = f"{chapter}:{step.skill}" + (f":{step.mode}" if step.mode else "")
    return done, trigger_feedback_key(chapter, step.skill, step.mode)


# Gate result helper
# ---------------------------------------------------------------------------


# Execution
# ---------------------------------------------------------------------------


def _read_genre_config_rationale(project_dir: Path) -> str:
    """Merged manual_override rationale from the (G4-validated) decisions sidecar."""
    sidecar = project_dir / "genre-config-decisions.json"
    if not sidecar.exists():
        return ""
    try:
        data: Any = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    parts = [
        s.get("rationale") or ""
        for s in data.get("selections", [])
        if isinstance(s, dict) and s.get("basis") == "manual_override"
    ]
    return " ".join(p.strip() for p in parts if p.strip())


def run_triggered_skills(
    state: PipelineState,
    project_dir: Path | str,
    chapter: int,
    result: TriggerResult,
) -> bool:
    """Execute all triggered skills in spec-defined order.

    Dispatches each triggered skill, runs G4 (and G3 for scoring skills),
    and on success advances. Returns True if a checkpoint was raised
    (volume boundary), False otherwise. Stops on first dispatch/gate
    failure; the caller can retry.

    Return semantics (I1 fix): True means all triggered skills completed
    successfully (checkpoint may or may not have been raised -- check
    ``is_at_checkpoint``). False means at least one skill failed, or no
    triggers were active. The caller must check the return value to avoid
    silently swallowing failures.

    For a volume boundary the snapshot-manage dispatch is NOT performed here:
    it is deferred to the caller, which runs it only after the human reviews
    and clears the checkpoint (spec section 6.4: [CHECKPOINT] -> snapshot).
    Use :func:`volume_snapshot_pending` to detect that a snapshot is owed.

    Mutates ``state`` in place; the caller persists it.
    """
    if not project_dir:
        raise ValueError("run_triggered_skills: project_dir is required")
    project_dir = Path(project_dir)
    steps = get_trigger_steps(result)

    if not steps:
        return False

    log.info(
        "triggered_skills_start",
        chapter=chapter,
        step_count=len(steps),
        flags=[f for f in dir(result) if not f.startswith("_") and getattr(result, f)],
    )

    # Cross-route context carrier (spec #6 R4b): per-family N semantics shared
    # by the dispatch prompt, the G4 path check, and the subprocess resolvers.
    from shenbi.contracts.paths import (
        build_trigger_context,
        format_path_context,
        resolve_contract_path,
    )

    boundaries = read_volume_boundaries(project_dir)
    ctx = build_trigger_context(chapter, boundaries)
    ctx_line = format_path_context(ctx)

    # A progress entry or feedback slot written before modes owned a slot
    # names the skill alone. A fan-out then only ever ran a skill's first step
    # (the entry blocked the later ones), so such a legacy key belongs to the
    # first step of its skill in this fan-out.
    seen_skills: set[str] = set()
    for step in steps:
        # Phase3 fan-out resume memory (adjudication 191): steps that already
        # passed in this fan-out are skipped on re-entry — a mid-fanout
        # failure used to re-dispatch every earlier step (L2 waste). Queued
        # reviewer feedback overrides the memory: feedback on a step means
        # the human wants it redone.
        done_key, feedback_key = _step_keys(chapter, step)
        first_of_skill = step.skill not in seen_skills
        seen_skills.add(step.skill)
        legacy_done = f"{chapter}:{step.skill}"
        legacy_feedback = retry_key(chapter, step.skill)
        step_done = done_key in state.trigger_steps_done or (
            first_of_skill and legacy_done in state.trigger_steps_done
        )
        prior_feedback = state.get_retry_feedback(feedback_key)
        if prior_feedback is None and first_of_skill:
            prior_feedback = state.get_retry_feedback(legacy_feedback)
        if step_done and not prior_feedback:
            log.info(
                "trigger_step_skipped_done",
                chapter=chapter,
                skill=step.skill,
                mode=step.mode,
            )
            continue
        is_gc_update = step.category == "genre_config_update"
        gc_snapshot: str | None = None
        if is_gc_update:
            gc_path = project_dir / "genre-config.json"
            gc_snapshot = gc_path.read_text(encoding="utf-8") if gc_path.exists() else None
        mode_hint = f" Mode: {step.mode}." if step.mode else ""
        prompt = (
            f"Execute {step.skill} for chapter {chapter}.{mode_hint} Project dir: {project_dir}"
        )
        if ctx_line:
            # Machine-generated prefix; the executing LLM sees it as an echo of
            # the Files-to-create list (spec #6 R4b visibility ruling).
            prompt = f"{prompt}\n{ctx_line}"
        if prior_feedback:
            # Reviewer/escalation feedback routed for THIS skill must reach
            # the re-dispatch prompt (the GAP-a fix lands it in
            # chapter_loop.retry_feedback; without injection here the
            # re-run was blind — phase3 esc#5 evidence).
            prompt = (
                f"{prompt}\n\nPrior attempt corrective feedback "
                f"(incorporate these changes):\n```\n{prior_feedback}\n```"
            )

        disp = dispatch_skill(step.skill, project_dir, prompt, ctx=DispatchContext())
        if not disp.success:
            log.error(
                "trigger_dispatch_failed",
                chapter=chapter,
                skill=step.skill,
                mode=step.mode,
            )
            if hasattr(disp, "stderr") and disp.stderr:
                log.error("trigger_stderr", skill=step.skill, stderr_preview=disp.stderr[:2000])
            if hasattr(disp, "returncode"):
                log.error("trigger_rc", skill=step.skill, rc=disp.returncode)
            # Record the failure in state for post-mortem analysis.
            # Previously the False return could be silently ignored by callers.
            state.last_trigger_failure = {
                "chapter": chapter,
                "skill": step.skill,
                "mode": getattr(step, "mode", None),
                "stage": "dispatch",
                "timestamp": now_iso(),
            }
            if is_gc_update:
                rollback_genre_config(project_dir, gc_snapshot)
            return False

        g4_file = resolve_contract_path(step.output_path, chapter, ctx) if step.output_path else ""
        g4_files = [g4_file] if g4_file else []
        if is_gc_update:
            # Fixed literal name: no N tokens to resolve (declared deviation --
            # equivalent to the resolve_contract_path treatment for this name).
            g4_files.append("genre-config-decisions.json")
        g4 = run_gate_g4(step.skill, g4_files, project_dir)
        if not gate_passed(g4, accept_skip=True):
            log.error(
                "trigger_g4_failed",
                chapter=chapter,
                skill=step.skill,
                g4=g4,
            )
            state.last_trigger_failure = {
                "chapter": chapter,
                "skill": step.skill,
                "mode": getattr(step, "mode", None),
                "stage": "g4",
                "timestamp": now_iso(),
            }
            if is_gc_update:
                rollback_genre_config(project_dir, gc_snapshot)
            return False

        if is_gc_update:
            from shenbi.config.config_coherence import ConfigError, govern_genre_config_change

            gc_path = project_dir / "genre-config.json"
            try:
                old_raw: Any = (
                    json.loads(gc_snapshot) if gc_snapshot and gc_snapshot.strip() else {}
                )
                new_raw: Any = (
                    json.loads(gc_path.read_text(encoding="utf-8")) if gc_path.exists() else {}
                )
            except (json.JSONDecodeError, OSError):
                # Malformed pre-dispatch snapshot: cannot compute a diff — treat
                # as governance rejection so the rollback invariant still holds.
                log.error("genre_config_snapshot_unparseable", chapter=chapter)
                state.last_trigger_failure = {
                    "chapter": chapter,
                    "skill": step.skill,
                    "mode": getattr(step, "mode", None),
                    "stage": "governance",
                    "timestamp": now_iso(),
                }
                rollback_genre_config(project_dir, gc_snapshot)
                return False
            if not isinstance(old_raw, dict):
                old_raw = {}
            if not isinstance(new_raw, dict):
                new_raw = {}
            old_cfg: dict[str, Any] = old_raw
            new_cfg: dict[str, Any] = new_raw
            rationale = _read_genre_config_rationale(project_dir)
            try:
                govern_genre_config_change(project_dir, old_cfg, new_cfg, rationale)
            except ConfigError as exc:
                log.error("genre_config_governance_rejected", error=str(exc), chapter=chapter)
                state.last_trigger_failure = {
                    "chapter": chapter,
                    "skill": step.skill,
                    "mode": getattr(step, "mode", None),
                    "stage": "governance",
                    "timestamp": now_iso(),
                }
                rollback_genre_config(project_dir, gc_snapshot)
                return False

        if step.requires_g3:
            from shenbi.pipeline.dispatch_helper import run_gate_g3

            g3 = run_gate_g3(step.skill, project_dir)
            if not gate_passed(g3, accept_skip=True):
                log.error(
                    "trigger_g3_failed",
                    chapter=chapter,
                    skill=step.skill,
                )
                # F353 (spec #27): record the G3 failure for post-mortem —
                # stage vocab lives in enums (single source).
                state.last_trigger_failure = {
                    "chapter": chapter,
                    "skill": step.skill,
                    "mode": getattr(step, "mode", None),
                    "stage": "g3",  # TriggerFailureStage vocab (enums.py)
                    "timestamp": now_iso(),
                }
                return False

        if not step_done:
            state.trigger_steps_done.append(done_key)
        if prior_feedback:
            # Feedback consumed by a passing re-dispatch — a later re-entry
            # must not re-inject stale instructions.
            state.pop_retry_feedback(feedback_key)
            if first_of_skill:
                state.pop_retry_feedback(legacy_feedback)
        log.info(
            "trigger_step_done",
            chapter=chapter,
            skill=step.skill,
            mode=step.mode,
        )

    # Fan-out complete: this chapter's progress memory is obsolete (a fresh
    # trigger run at a later boundary re-arms from scratch).
    state.trigger_steps_done = [
        e for e in state.trigger_steps_done if not e.startswith(f"{chapter}:")
    ]

    # After volume boundary expansion: recompute total_chapters from volume_map
    if result.volume_boundary:
        _update_total_chapters(state)

    # Volume-boundary: raise checkpoint. The snapshot-manage dispatch is
    # deferred to the caller so it runs AFTER the checkpoint is cleared (spec
    # section 6.4: [CHECKPOINT: volume-boundary] -> snapshot-manage). The
    # pending VOLUME_BOUNDARY checkpoint is the signal that a snapshot is owed;
    # see :func:`volume_snapshot_pending`.
    if result.volume_boundary:
        set_checkpoint(
            state,
            CheckpointType.VOLUME_BOUNDARY,
            chapter=chapter,
            artifact="truth/book_spine.md",
            context=(
                f"Volume boundary at chapter {chapter}. Review volume scores, "
                f"expansion, and drift before proceeding. The volume snapshot "
                f"(snapshot-manage) runs after this checkpoint is cleared."
            ),
        )
        return True

    return True


def volume_snapshot_pending(state: PipelineState) -> bool:
    """True when a volume-boundary snapshot awaits checkpoint clearance.

    The caller dispatches ``shenbi-snapshot-manage`` only after the human
    reviews and clears the volume-boundary checkpoint (spec section 6.4,
    Important #2). Until then the snapshot must not run. This helper lets the
    orchestrator (chapter loop / phase transition) detect that a snapshot is
    owed and perform it post-approval.
    """
    return state.pending_checkpoint.type == CheckpointType.VOLUME_BOUNDARY
