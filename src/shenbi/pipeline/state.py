"""Typed state vocabulary and dataclasses for the novel pipeline state machine.

Spec: docs/superpowers/specs/archive/2026-07-01-novel-pipeline-design.md Section 3.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from shenbi.config.thresholds import DEFAULT_THRESHOLDS


class PipelinePhase(StrEnum):
    GENESIS = "genesis"
    CHAPTER_LOOP = "chapter-loop"
    CLOSURE = "closure"
    COMPLETED = "completed"
    FAILED = "failed"


class GenesisState(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in-progress"
    CHECKPOINT_PENDING = "checkpoint-pending"
    COMPLETED = "completed"


class ClosureState(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in-progress"
    CHECKPOINT_PENDING = "checkpoint-pending"
    COMPLETED = "completed"


class CheckpointType(StrEnum):
    NONE = "none"
    GENESIS_COMPLETE = "genesis-complete"
    CHAPTER_MEMO = "chapter-memo"
    STATE_SETTLE = "state-settle"
    ESCALATION = "escalation"
    PER_CHAPTER = "per-chapter"
    VOLUME_BOUNDARY = "volume-boundary"
    BOOK_CLOSURE = "book-closure"


class ReviewDecision(StrEnum):
    APPROVE = "approve"
    MODIFY = "modify"
    REJECT = "reject"


@dataclass
class PipelineConfig:
    genesis_review_required: bool = True
    chapter_memo_review_required: bool = True
    state_settle_review_required: bool = True
    per_chapter_review_enabled: bool = True
    volume_boundary_review_required: bool = True
    max_revision_retries: int = 3
    max_audit_retries: int = 3
    context_budget_override: int | None = None
    style_learning_interval: int = 12
    genre_config_update_on_drift: bool = True
    #: Resonance global floor (spec §6.3). Imported from the single source of
    #: truth in ``shenbi.config.thresholds`` so config / skills / gates can
    #: never drift apart again (root cause of E11).
    resonance_global_floor: int = DEFAULT_THRESHOLDS.resonance_global_floor
    #: spec #31 T2b: opt-in dual independent scoring per dispatch. Default
    #: OFF — the AGENTS.md independence minimum (dispatcher never scores) is
    #: already met by the subagent route; dual scoring doubles paid dispatches.
    dual_scorer: bool = False
    #: spec #106: dynamic resonance floor policy. ``None`` = defaults
    #: (mode=shadow + QualityThresholds values) — routing behavior identical
    #: to pre-#106 for existing projects (contract-upgrade via explicit key).
    resonance_policy: dict[str, Any] | None = None


#: What raised an ESCALATION checkpoint (spec #12): the audit wave's G4 loop
#: stamps this on ``CheckpointData.source`` so the disposition can branch —
#: approve accepts the failing report, reject re-arms the corrective
#: re-dispatch, modify re-judges the edited report. Every other raiser — a
#: serial step's failure, a trigger, the shutdown path — leaves it None and
#: keeps its disposition unchanged.
AUDIT_WAVE_SOURCE = "audit_wave"


@dataclass
class CheckpointData:
    type: CheckpointType = CheckpointType.NONE
    chapter: int | None = None
    artifact: str | None = None
    context: str | None = None
    options: list[str] = field(default_factory=list)
    created_at: str | None = None
    #: Skills whose failures raised this checkpoint. An audit-wave escalation
    #: carries every failed audit here so reject feedback routes to their
    #: retry-feedback keys rather than the cursor's first step.
    failed_skills: list[str] = field(default_factory=list)
    #: Structured raiser (spec #12): ``AUDIT_WAVE_SOURCE`` when the audit
    #: wave's G4 loop escalated a core audit's failed corrective re-dispatch,
    #: None for every other raiser — the serial step's ESCALATION disposition
    #: is unchanged.
    source: str | None = None


@dataclass
class GenesisStateData:
    state: GenesisState = GenesisState.PENDING
    current_step: int = 0
    skills_done: list[str] = field(default_factory=list)
    retry_counts: dict[str, int] = field(default_factory=dict)
    retry_feedback: dict[str, str] = field(default_factory=dict)
    #: #48/#49: per-skill structure-binding snapshots (headings, table
    #: headers, first-column key values) taken at scoped-redo rollback. The
    #: genesis-complete raise diffs them against the regenerated files and
    #: puts the drift report in the checkpoint context, then consumes them.
    frozen_bindings: dict[str, str] = field(default_factory=dict)


class ChapterStatus(StrEnum):
    """Per-chapter lifecycle status (spec #34 T907).

    Serialized values keep the existing wire format (``in-progress`` with a
    hyphen). ``from_dict`` normalizes the legacy ``completed`` form; writers
    must use members only.
    """

    PENDING = "pending"
    IN_PROGRESS = "in-progress"
    COMPLETE = "complete"
    SETTLING_FAILED = "settling_failed"


_LEGACY_CHAPTER_STATUS: dict[str, ChapterStatus] = {"completed": ChapterStatus.COMPLETE}


def _normalize_chapter_status(chapter_key: str, raw: object) -> ChapterStatus:
    """Spec #34 T907: load-side status normalization.

    Legacy ``completed`` maps to canonical ``complete`` with a WARN; unknown
    values raise a structured error instead of free-riding as a str.
    """
    from shenbi.logging import get_logger

    value = str(raw)
    legacy = _LEGACY_CHAPTER_STATUS.get(value)
    if legacy is not None:
        get_logger(__name__).warning(
            "legacy_chapter_status_normalized", chapter=chapter_key, from_=value, to=legacy.value
        )
        return legacy
    try:
        return ChapterStatus(value)
    except ValueError as exc:
        raise ValueError(
            f"chapter_states[{chapter_key}].status invalid: {value!r} "
            f"(legal: {[s.value for s in ChapterStatus]})"
        ) from exc


@dataclass
class ChapterState:
    steps_done: list[str] = field(default_factory=list)
    status: ChapterStatus = ChapterStatus.PENDING
    resonance_score: int | None = None
    audit_results: dict[str, Any] = field(default_factory=dict)
    revision_count: int = 0
    audit_retry_count: int = 0  # tracks audit BLOCKING revision attempts
    # spec #82 T0: completion-time declared-label snapshot. Sequence gates
    # read this frozen copy, never the mutable plan file — post-gate plan
    # rewrites by _REDO_RE_DISPATCH must not rewrite gate history.
    declared: dict[str, Any] = field(default_factory=dict)
    # spec #83 T2: revision completed -> True; two clear points (spec §11:
    # settle ingestion success + revalidation-green re-sync). NOT a
    # ChapterStatus enum value — chapter lifecycle and declaration freshness
    # are orthogonal (a chapter may be complete AND stale).
    declarations_stale: bool = False


def retry_key(chapter: int, skill: str) -> str:
    """Chapter-scoped retry-map key so retries from different chapters don't collide.

    Public single source (spec #81 §2): chapter_loop's retry maps AND the
    dispatch archive's loop_id snapshot must derive the identical key.
    Genesis dispatches key on ch1 (chapter None → 1) — the genesis family
    shares one key slot by design.
    """
    return f"ch{chapter}-{skill}"


@dataclass
class SoftFailTracker:
    """Tracks SOFT G4 failures with a sliding window to prevent stale escalations."""

    check_id: str
    occurrences: list[int] = field(default_factory=list)
    window_size: int = 5
    escalation_threshold: int = 3

    def record(self, chapter: int) -> bool:
        """Record a soft failure occurrence and return True if escalation threshold met."""
        self.occurrences.append(chapter)
        self.occurrences = [ch for ch in self.occurrences if chapter - ch <= self.window_size]
        return len(self.occurrences) >= self.escalation_threshold

    def to_dict(self) -> dict[str, Any]:
        """Serialize tracker state for persistence."""
        return {
            "check_id": self.check_id,
            "occurrences": self.occurrences,
            "window_size": self.window_size,
            "escalation_threshold": self.escalation_threshold,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SoftFailTracker:
        """Deserialize tracker state from persistence."""
        return cls(
            check_id=data["check_id"],
            occurrences=data.get("occurrences", []),
            window_size=data.get("window_size", 5),
            escalation_threshold=data.get("escalation_threshold", 3),
        )


@dataclass
class ChapterLoopStateData:
    current_chapter: int = 0
    current_step: str = ""
    step_index: int = 0
    chapter_states: dict[str, ChapterState] = field(default_factory=dict)
    per_chapter_review_enabled: bool = True
    retry_counts: dict[str, int] = field(default_factory=dict)
    # Durable retry budget (spec §3.1): NOT cleared by _reset_retries, so
    # crash-resume can enforce max_audit_retries. Contrast retry_counts above,
    # which is intentionally cleared on step success.
    retry_budget_consumed: dict[str, int] = field(default_factory=dict)
    # spec #83 T4: per-retry_key 打摆连击计数器（口径a——reason.kind 不分族）。
    # Durable 纪律对齐 retry_budget_consumed（NOT cleared by _reset_retries）；
    # 复位=仅章推进（_complete_chapter bundle 循环）——升级/熔断/成功重派均
    # 不复位（跨熔断持久连击正是打摆病理本体，ch25 两轮熔断间 14 连实证）。
    streak_monitor_rewinds: dict[str, int] = field(default_factory=dict)
    modify_feedback: str | None = None
    retry_feedback: dict[str, str] = field(default_factory=dict)
    # 束4（2026-11-05）裁决 #10/#11 实证：重派反馈只带上一轮失败项 → 模型
    # 逐轮丢持振荡（修一漏一）。失败族累积历史（retry_key → {族id: 最新报文}），
    # 与 retry_feedback 同键同生命周期（写入经 accumulate_retry_feedback 合并、
    # 门 PASS/步成功/章闭清扫处同清——清理入口 _clear_retry_feedback）。
    retry_failure_history: dict[str, dict[str, str]] = field(default_factory=dict)
    soft_fail_trackers: dict[str, SoftFailTracker] = field(default_factory=dict)
    # Observability: per-skill wall-clock timing (list of elapsed seconds per call).
    # Populated by run_chapter_step; summarized by _print_timing_summary at chapter
    # completion. Key is the skill name (e.g. "shenbi-chapter-drafting").
    step_timings: dict[str, list[float]] = field(default_factory=dict)


@dataclass
class PipelineState:
    version: int = 1
    project_dir: str = ""
    phase: PipelinePhase = PipelinePhase.GENESIS
    genesis: GenesisStateData = field(default_factory=GenesisStateData)
    chapter_loop: ChapterLoopStateData = field(default_factory=ChapterLoopStateData)
    closure: ClosureState = ClosureState.PENDING
    pending_checkpoint: CheckpointData = field(default_factory=CheckpointData)
    checkpoint_history: list[dict[str, Any]] = field(default_factory=list)
    closure_step: int = 0  # tracks closure progress (persisted)
    closure_skills_done: list[str] = field(default_factory=list)  # closure skill history
    closure_retry_counts: dict[str, int] = field(default_factory=dict)  # closure per-skill retries
    pending_re_dispatches: list[dict[str, Any]] = field(default_factory=list)
    config: PipelineConfig = field(default_factory=PipelineConfig)
    last_trigger_failure: dict[str, Any] | None = None  # set by run_triggered_skills on failure
    # Trigger fan-out progress, two kinds of entry, both keyed by chapter:
    # "<chapter>:<skill>[:<mode>]" is a step that already PASSED in this
    # fan-out (a mode owns its own entry) — a mid-fanout failure re-entering
    # run_triggered_skills skips it instead of re-dispatching (L2 waste), and
    # the chapter's entries are dropped once its fan-out completes.
    # "<chapter>:@fanout-done" (triggers.fanout_done_key) is a fan-out that
    # passed without raising a checkpoint, so re-entering the bundle pass
    # does not dispatch that chapter again; orchestration.checkpoint_flow
    # writes it and drops the marks of chapters outside the closed bundle.
    trigger_steps_done: list[str] = field(default_factory=list)
    # Instance-level lock guarding concurrent mutations to mutable fields
    # (steps_done append, audit_results/retry_counts dict update). MUST be an
    # instance attribute (spec §3.3): a class-level lock would serialize
    # across unrelated PipelineState objects. Excluded from to_dict via the
    # explicit field list there (not a data field).
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add_step_done(self, chapter: int, step: str) -> None:
        """Thread-safe append to chapter_states[chapter].steps_done (idempotent).

        Replaces the non-thread-safe _record_step_done() in chapter_loop.py.
        After this lands, remove the old _record_step_done and update all call sites.
        """
        key = str(chapter)
        with self._lock:
            cs = self.chapter_loop.chapter_states.get(key)
            if cs is None:
                cs = ChapterState()
                self.chapter_loop.chapter_states[key] = cs
            if step not in cs.steps_done:
                cs.steps_done.append(step)

    def add_audit_result(self, chapter: int, result_key: str, value: Any) -> None:
        """Thread-safe update to chapter_states[chapter].audit_results."""
        key = str(chapter)
        with self._lock:
            cs = self.chapter_loop.chapter_states.get(key)
            if cs is None:
                cs = ChapterState()
                self.chapter_loop.chapter_states[key] = cs
            cs.audit_results[result_key] = value

    def increment_retry(self, chapter: int, skill: str) -> int:
        """Thread-safe increment of retry_counts; returns the new count."""
        rk = retry_key(chapter, skill)
        with self._lock:
            count = self.chapter_loop.retry_counts.get(rk, 0) + 1
            self.chapter_loop.retry_counts[rk] = count
            return count

    def reset_retry(self, chapter: int, skill: str) -> None:
        """Thread-safe clear of retry_counts[chN-skill]."""
        rk = retry_key(chapter, skill)
        with self._lock:
            self.chapter_loop.retry_counts.pop(rk, None)

    def charge_retry_budget(self, chapter: int, skill: str, retries: int) -> None:
        """Thread-safe idempotent charge of retry_budget_consumed (C33 R4, spec #47).

        Idempotent max(current, retries) semantics: crash-resume replay of a
        wave aggregation cannot double-count.
        """
        rk = retry_key(chapter, skill)
        with self._lock:
            current = self.chapter_loop.retry_budget_consumed.get(rk, 0)
            self.chapter_loop.retry_budget_consumed[rk] = max(current, retries)

    def increment_retry_budget(self, chapter: int, skill: str) -> int:
        """Thread-safe serial +=1 of retry_budget_consumed (spec #91 T4).

        NOT charge_retry_budget: charge is idempotent max() for wave
        aggregation replay; serial paths need monotonic increments that
        never lose counts. Returns the new consumed value.
        """
        rk = retry_key(chapter, skill)
        with self._lock:
            consumed = self.chapter_loop.retry_budget_consumed.get(rk, 0) + 1
            self.chapter_loop.retry_budget_consumed[rk] = consumed
            return consumed

    def set_retry_feedback(self, key: str, feedback: str) -> None:
        """Locked write of retry_feedback[key] (spec #91 T4; key = 'chN-skill')."""
        with self._lock:
            self.chapter_loop.retry_feedback[key] = feedback

    def pop_retry_feedback(self, key: str) -> str | None:
        """Locked pop of retry_feedback[key]."""
        with self._lock:
            return self.chapter_loop.retry_feedback.pop(key, None)

    def get_retry_feedback(self, key: str) -> str | None:
        """Locked read of retry_feedback[key]."""
        with self._lock:
            return self.chapter_loop.retry_feedback.get(key)

    def clear_retry_feedback_prefix(self, prefix: str) -> None:
        """Locked bulk pop of every retry_feedback key starting with prefix."""
        with self._lock:
            for stale in [k for k in self.chapter_loop.retry_feedback if k.startswith(prefix)]:
                self.chapter_loop.retry_feedback.pop(stale)

    @classmethod
    def default(cls, project_dir: str) -> PipelineState:
        return cls(project_dir=project_dir)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "project_dir": self.project_dir,
            "phase": self.phase.value,
            "genesis": {
                "state": self.genesis.state.value,
                "current_step": self.genesis.current_step,
                "skills_done": self.genesis.skills_done,
                "retry_counts": self.genesis.retry_counts,
                "retry_feedback": self.genesis.retry_feedback,
                "frozen_bindings": self.genesis.frozen_bindings,
            },
            "chapter_loop": {
                "current_chapter": self.chapter_loop.current_chapter,
                "current_step": self.chapter_loop.current_step,
                "step_index": self.chapter_loop.step_index,
                "chapter_states": {
                    k: {
                        "steps_done": v.steps_done,
                        "status": v.status,
                        "resonance_score": v.resonance_score,
                        "audit_results": v.audit_results,
                        "revision_count": v.revision_count,
                        "audit_retry_count": v.audit_retry_count,
                        "declared": v.declared,
                        "declarations_stale": v.declarations_stale,
                    }
                    for k, v in self.chapter_loop.chapter_states.items()
                },
                "per_chapter_review_enabled": self.chapter_loop.per_chapter_review_enabled,
                "retry_counts": self.chapter_loop.retry_counts,
                "retry_budget_consumed": self.chapter_loop.retry_budget_consumed,
                "streak_monitor_rewinds": self.chapter_loop.streak_monitor_rewinds,
                "modify_feedback": self.chapter_loop.modify_feedback,
                "retry_feedback": self.chapter_loop.retry_feedback,
                "retry_failure_history": self.chapter_loop.retry_failure_history,
                "soft_fail_trackers": {
                    k: v.to_dict() for k, v in self.chapter_loop.soft_fail_trackers.items()
                },
            },
            "closure": self.closure.value,
            "pending_checkpoint": {
                "type": self.pending_checkpoint.type.value,
                "chapter": self.pending_checkpoint.chapter,
                "artifact": self.pending_checkpoint.artifact,
                "context": self.pending_checkpoint.context,
                "options": self.pending_checkpoint.options,
                "created_at": self.pending_checkpoint.created_at,
                "failed_skills": self.pending_checkpoint.failed_skills,
                "source": self.pending_checkpoint.source,
            },
            "checkpoint_history": self.checkpoint_history,
            "closure_step": self.closure_step,
            "closure_skills_done": self.closure_skills_done,
            "closure_retry_counts": self.closure_retry_counts,
            "pending_re_dispatches": self.pending_re_dispatches,
            "last_trigger_failure": self.last_trigger_failure,
            "trigger_steps_done": self.trigger_steps_done,
            "config": {
                "genesis_review_required": self.config.genesis_review_required,
                "chapter_memo_review_required": self.config.chapter_memo_review_required,
                "state_settle_review_required": self.config.state_settle_review_required,
                "per_chapter_review_enabled": self.config.per_chapter_review_enabled,
                "volume_boundary_review_required": self.config.volume_boundary_review_required,
                "max_revision_retries": self.config.max_revision_retries,
                "max_audit_retries": self.config.max_audit_retries,
                "context_budget_override": self.config.context_budget_override,
                "style_learning_interval": self.config.style_learning_interval,
                "genre_config_update_on_drift": self.config.genre_config_update_on_drift,
                "resonance_global_floor": self.config.resonance_global_floor,
                "dual_scorer": self.config.dual_scorer,
                "resonance_policy": self.config.resonance_policy,
            },
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PipelineState:
        gen_data = data.get("genesis", {})
        cl_data = data.get("chapter_loop", {})
        cp_data = data.get("pending_checkpoint", {})
        cfg_data = data.get("config", {})

        chapter_states: dict[str, ChapterState] = {}
        for k, v in cl_data.get("chapter_states", {}).items():
            chapter_states[k] = ChapterState(
                steps_done=v.get("steps_done", []),
                status=_normalize_chapter_status(k, v.get("status", "pending")),
                resonance_score=v.get("resonance_score"),
                audit_results=v.get("audit_results", {}),
                revision_count=v.get("revision_count", 0),
                audit_retry_count=v.get("audit_retry_count", 0),
                declared=v.get("declared", {}),
                declarations_stale=bool(v.get("declarations_stale", False)),
            )

        soft_fail_trackers: dict[str, Any] = {}
        for k, v in cl_data.get("soft_fail_trackers", {}).items():
            soft_fail_trackers[k] = SoftFailTracker.from_dict(v)

        return cls(
            version=data.get("version", 1),
            project_dir=data.get("project_dir", ""),
            phase=PipelinePhase(data.get("phase", "genesis")),
            genesis=GenesisStateData(
                state=GenesisState(gen_data.get("state", "pending")),
                current_step=gen_data.get("current_step", 0),
                skills_done=gen_data.get("skills_done", []),
                retry_counts=gen_data.get("retry_counts", {}),
                retry_feedback=gen_data.get("retry_feedback", {}),
                frozen_bindings=gen_data.get("frozen_bindings", {}),
            ),
            chapter_loop=ChapterLoopStateData(
                current_chapter=cl_data.get("current_chapter", 0),
                current_step=cl_data.get("current_step", ""),
                step_index=cl_data.get("step_index", 0),
                chapter_states=chapter_states,
                per_chapter_review_enabled=cl_data.get("per_chapter_review_enabled", True),
                retry_counts=cl_data.get("retry_counts", {}),
                retry_budget_consumed=cl_data.get("retry_budget_consumed", {}),
                streak_monitor_rewinds=cl_data.get("streak_monitor_rewinds", {}),
                modify_feedback=cl_data.get("modify_feedback"),
                retry_feedback=cl_data.get("retry_feedback", {}),
                retry_failure_history=cl_data.get("retry_failure_history", {}),
                soft_fail_trackers=soft_fail_trackers,
            ),
            closure=ClosureState(data.get("closure", "pending")),
            pending_checkpoint=CheckpointData(
                type=CheckpointType(cp_data.get("type", "none")),
                chapter=cp_data.get("chapter"),
                artifact=cp_data.get("artifact"),
                context=cp_data.get("context"),
                options=cp_data.get("options", []),
                created_at=cp_data.get("created_at"),
                failed_skills=list(cp_data.get("failed_skills", [])),
                source=cp_data.get("source"),
            ),
            pending_re_dispatches=data.get("pending_re_dispatches", []),
            checkpoint_history=data.get("checkpoint_history", []),
            closure_step=data.get("closure_step", 0),
            closure_skills_done=data.get("closure_skills_done", []),
            closure_retry_counts=data.get("closure_retry_counts", {}),
            last_trigger_failure=data.get("last_trigger_failure"),
            trigger_steps_done=data.get("trigger_steps_done", []),
            config=PipelineConfig(
                **{k: v for k, v in cfg_data.items() if k in PipelineConfig.__dataclass_fields__}
            ),
        )

    @classmethod
    def from_json(cls, json_str: str) -> PipelineState:
        """Deserialize from JSON string, with error handling for corrupt state."""
        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as _e:
            from shenbi.logging import get_logger as _get_log

            _get_log(__name__).error("state_json_decode_error", error=str(_e))
            raise
        return cls.from_dict(data)


# ---------------------------------------------------------------------------
# 10d: Pipeline-state compaction
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# State machine healing: current_step corruption (Task 17-13)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Single-writer merge helpers (Task 6 of Plan 18)
# ---------------------------------------------------------------------------


def merge_step_result(state: PipelineState, result: Any) -> None:
    """Merge a worker thread's result into PipelineState on the main thread.

    Single-writer (actor-model) pattern: only the main thread mutates state.
    Worker threads never touch PipelineState directly -- they return result
    objects. No lock required -- this runs only on the main thread.

    Args:
        state: The PipelineState to merge into.
        result: A DispatchResult or similar from a worker thread.
    """
    if getattr(result, "result", None):
        _apply_step_outputs(state, result.result)


def _apply_step_outputs(state: PipelineState, outputs: dict[str, Any]) -> None:
    """Apply step outputs to PipelineState on the main thread.

    Implementation depends on the result schema; e.g. update chapter_states,
    retry_feedback, etc. No lock required -- this runs only on the main thread.

    Args:
        state: The PipelineState to update.
        outputs: Dict of output fields from a worker thread result.
    """
    # Currently DispatchResult does not carry a structured result dict,
    # so this is a no-op. Future result types may pass structured data.
