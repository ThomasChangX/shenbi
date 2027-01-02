"""Checkpoint orchestration flow for the novel pipeline.

Holds the re-dispatch queue, orchestration to a checkpoint, staging commits,
redo rollbacks, truth-integrity verification, and review-decision handling
invoked by the ``shenbi.pipeline.cli`` command shells.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, assert_never

from shenbi.contracts.enums import RedispatchDeferredReason
from shenbi.logging import get_logger
from shenbi.pipeline.chapter_loop import ChapterStep, chapter_sort_key
from shenbi.pipeline.dispatch_helper import run_gate_g4
from shenbi.pipeline.filelock_utils import ReadLock, RunLock
from shenbi.pipeline.machine import (
    _load_state_locked,  # pyright: ignore[reportPrivateUsage]
    _save_state_locked,  # pyright: ignore[reportPrivateUsage]
    clear_checkpoint,
    is_at_checkpoint,
    load_state,
    set_checkpoint,
)
from shenbi.pipeline.seed_parser import parse_seed
from shenbi.pipeline.state import (
    AUDIT_WAVE_SOURCE,
    CheckpointData,
    CheckpointType,
    ClosureState,
    GenesisState,
    PipelinePhase,
    PipelineState,
    ReviewDecision,
)
from shenbi.safe_write import safe_write
from shenbi.status import CommandStatus, GateStatus, gate_passed

log = get_logger(__name__)


@dataclass(frozen=True)
class CommandResult:
    """One command body's outcome: the JSON payload to emit and its exit code."""

    payload: dict[str, Any]
    exit_code: int = 0


# Orchestration loop: phase dispatch, trigger checks, closure transition
#: Truth files that are derived from other truth files and need re-sync
#: when the source file is modified by a reviewer (spec \u00a79.2).
#: Maps checkpoint type to list of (skill, prompt_suffix) tuples.
DERIVED_TRUTH_MAP: dict[str, list[tuple[str, str]]] = {
    CheckpointType.CHAPTER_MEMO.value: [
        ("shenbi-pacing-design", "Re-sync pacing design after chapter-plan modify"),
    ],
    CheckpointType.STATE_SETTLE.value: [
        ("shenbi-relationship-map", "Re-sync relationship map after truth modify"),
        ("shenbi-foreshadowing-resolve", "Re-solve foreshadowing after truth modify"),
    ],
    # PER_CHAPTER reject-redo queues a revision re-dispatch (spec #6 F340):
    # rolling the whole chapter back would re-fire prev-chapter volume-boundary
    # fan-out and strand chapter_states; a targeted revision with feedback is
    # the "redo the chapter review" semantics. Also applies to MODIFY (a human
    # edit to the review artifact should propagate the same way).
    CheckpointType.PER_CHAPTER.value: [
        ("shenbi-chapter-revision", "Revise rejected chapter with feedback"),
        # Fixcheck P2 (2026-09-29): without a settle re-run after the
        # revision, truth files keep the PRE-revision draft's settlement
        # forever (ch1/ch2 truth rode placeholders while revised chapters
        # advanced). Order matters: revision lands first, settle then reads
        # the revised chapters/chapter-N.md.
        # batch #15 #41 (probe20 adjudication #004D): the revision shifts
        # chapter lines ~10-20 — the re-settle MUST re-anchor every
        # 证据/evidence line reference to the POST-revision chapter text,
        # not reuse the pre-revision citations riding in staging.
        (
            "shenbi-state-settling",
            "Re-settle truth files after the revised chapter — every evidence/证据 "
            "line reference (chapter-N.md Lnn) must be re-located against the "
            "POST-revision chapter text; never reuse pre-revision line numbers",
        ),
    ],
}


#: #53 (probe21 adjudication #009): a REJECT/MODIFY of an OLDER chapter's
#: chapter-scoped checkpoint must never rewind the chapter-loop step cursor —
#: the stale ch1 STATE_SETTLE reject set ``step_index=7`` while the loop sat
#: at ch2, sending the un-drafted chapter into settle→audit→revision (ghost
#: chain, fabricated truth). The redo belongs to the checkpoint's OWN chapter
#: and rides the re-dispatch queue — the same vehicle the audit-routed
#: re-settlement uses — re-raising the checkpoint for that chapter.
REDO_RE_DISPATCH: dict[str, tuple[str, str]] = {
    CheckpointType.STATE_SETTLE.value: (
        "shenbi-state-settling",
        "Re-settle truth files for this chapter incorporating the review "
        "feedback; re-locate every evidence/证据 line reference against the "
        "current chapter text",
    ),
    CheckpointType.CHAPTER_MEMO.value: (
        "shenbi-chapter-planning",
        "Re-plan this chapter incorporating the review feedback",
    ),
}


def chapter_mismatch(state: PipelineState, cp: CheckpointData) -> bool:
    """True when a chapter-scoped checkpoint is reviewed after the loop's
    cursor has moved past its chapter (probe21: ch1 settle reviewed at ch2).
    """
    return (
        state.phase == PipelinePhase.CHAPTER_LOOP
        and cp.chapter is not None
        and cp.chapter != state.chapter_loop.current_chapter
    )


def defer_redo_to_re_dispatch_queue(
    state: PipelineState, cp: CheckpointData, feedback: str | None = None
) -> None:
    """Queue the checkpoint's OWN-chapter redo instead of rewinding the
    step cursor (#53). The entry is chapter-tagged, so the executor's
    dispatch prompt and the re-raised checkpoint both target the
    checkpoint's chapter, never the chapter the loop currently sits on.
    """
    skill, _suffix = REDO_RE_DISPATCH[cp.type.value]
    already = any(
        d.get("skill") == skill and d.get("chapter") == cp.chapter
        for d in state.pending_re_dispatches
    )
    if not already:
        state.pending_re_dispatches.append(
            {
                "skill": skill,
                "checkpoint_type": cp.type.value,
                "chapter": cp.chapter,
                "feedback": feedback,
            }
        )
    log.warning(
        "chapter_redo_deferred_to_re_dispatch",
        checkpoint=cp.type.value,
        checkpoint_chapter=cp.chapter,
        current_chapter=state.chapter_loop.current_chapter,
        skill=skill,
    )


def queue_re_dispatches(
    state: PipelineState, cp: CheckpointData, feedback: str | None = None
) -> None:
    """Queue re-dispatches for derived truth files after a modify decision.

    After ``modify``, skills that produce derived truth from the modified files
    must be re-dispatched so derived files reflect the human edit.
    """
    entries = DERIVED_TRUTH_MAP.get(cp.type.value, [])
    for skill, _ in entries:
        # Avoid duplicate entries for the same skill.
        already = any(
            d.get("skill") == skill and d.get("chapter") == cp.chapter
            for d in state.pending_re_dispatches
        )
        if not already:
            state.pending_re_dispatches.append(
                {
                    "skill": skill,
                    "checkpoint_type": cp.type.value,
                    "chapter": cp.chapter,
                    "feedback": feedback,
                }
            )
            log.info("re_dispatch_queued", skill=skill, checkpoint=cp.type.value)


#: Re-dispatch retry cap (probe session 2026-09-29): a failed entry used to
#: stay in pending_re_dispatches forever and re-fired on EVERY resume — one
#: length-truncated chapter-revision burned 73 LLM calls / 2.3M tokens
#: (24.7% of probe cost). After this many attempts the entry is dropped with
#: an error log (the checkpoint trail keeps the feedback for human action).
RE_DISPATCH_RETRY_CAP = 3


#: #51 (probe21 adjudication #009): re-dispatch targets whose input is the
#: chapter DRAFT — they fabricate derived truth when the draft is absent, so
#: the executor prechecks existence and refuses to dispatch.
DRAFT_CONSUMING_RE_DISPATCH_SKILLS = frozenset(
    {"shenbi-state-settling", "shenbi-foreshadowing-lifecycle", "shenbi-chapter-revision"}
)


def redispatch_step(skill: str) -> ChapterStep:
    """The CHAPTER_STEPS entry a re-dispatch re-runs (for the staging-checkpoint helper)."""
    from shenbi.pipeline.chapter_loop import CHAPTER_STEPS

    return next(s for s in CHAPTER_STEPS if s.skill == skill)


def re_dispatch_g4_must_fix(project_dir: Path, skill: str, chapter: int | None) -> list[str] | None:
    """#51: structural-gate re-run for a successful re-dispatch.

    Returns the must_fix list on G4 failure, ``None`` when the output passed
    (or the skill has no chapter-loop structural profile / no files to check —
    the in-loop G4 owns those paths). The re-dispatch path used to re-raise
    review checkpoints over UNVALIDATED staging; the ghost chain's fabricated
    ch2 truth never met a structural gate.
    """
    from shenbi.pipeline.chapter_loop import (
        resolve_g4_files,
        CHAPTER_STEPS,
    )

    step = next((s for s in CHAPTER_STEPS if s.skill == skill), None)
    if step is None:
        return None
    g4_files = resolve_g4_files(project_dir, step, chapter or 0)
    if not g4_files:
        return None
    g4 = run_gate_g4(skill, g4_files, project_dir, chapter=chapter, phase="chapter_loop")
    if gate_passed(g4):
        return None
    # spec #82 T3: fourth consumption point — history-dependent shadow FAILs
    # (cold-streak class) deterministically recur here after checkpoint
    # re-dispatch; undemoted they burn RE_DISPATCH_RETRY_CAP then drop the
    # redo silently. Demote before returning the must_fix list.
    # spec #82 T3 (audit-T3/I1+I2): route through the shared demotion
    # implementation — WARN observability + manifest re-record included.
    from shenbi.pipeline.chapter_loop import _shadow_route_g4  # pyright: ignore[reportPrivateUsage]

    from shenbi.pipeline.state import PipelineState

    if chapter is None:
        # No manifest record exists for a chapter-less rerun (run_gate_g4
        # skips recording when chapter is None) — pure demotion, no
        # phantom PASS re-record at ch0.
        from shenbi.gates.g4.shadow import demote_must_fix, emit_shadow_warn_trace

        _dem, _rem = demote_must_fix(project_dir, list(g4.get("must_fix", [])))
        for _dw in _dem:
            emit_shadow_warn_trace(project_dir, 0, _dw)
        if _dem and not _rem:
            return None
        return _rem
    routed, remaining = _shadow_route_g4(
        PipelineState(),
        project_dir,
        g4,
        chapter=chapter,
        skill=skill,
        rk=f"ch{chapter}-",
    )
    if gate_passed(routed):
        return None  # all demoted → treat as passed for the redo decision
    return remaining if remaining is not None else list(g4.get("must_fix", []))


#: spec #125: the two queue skills whose success raises a checkpoint (chapter-tagged).
RE_DISPATCH_RAISER_SKILLS = frozenset({"shenbi-state-settling", "shenbi-chapter-planning"})
#: Queue-entry annotation written when rule 1 (a raise ahead) / rule 2 (a failure ahead) holds it back.
DEFERRED_BY_RAISE: RedispatchDeferredReason = "checkpoint_raised"
DEFERRED_BY_FAILURE: RedispatchDeferredReason = "prior_failure"


def re_dispatch_tag(entry: dict[str, Any]) -> str:
    """``<skill>@ch<chapter>`` — the queue-entry tag used in logs and ESCALATION context."""
    return f"{entry.get('skill')}@ch{entry.get('chapter')}"


def re_dispatch_group(entry: dict[str, Any]) -> tuple[str | None, int | None]:
    """(checkpoint_type, chapter): entries queued by ONE review decision form a causal group."""
    return (entry.get("checkpoint_type"), entry.get("chapter"))


def is_re_dispatch_raiser(entry: dict[str, Any]) -> bool:
    """A queue entry whose success raises a checkpoint (chapter-tagged settle / planning redo)."""
    return entry.get("skill") in RE_DISPATCH_RAISER_SKILLS and entry.get("chapter") is not None


def re_dispatch_table_index(entry: dict[str, Any]) -> int:
    """Rule 3 sort key: the skill's position in ``DERIVED_TRUTH_MAP[checkpoint_type]``; -1 when unlisted."""
    table = DERIVED_TRUTH_MAP.get(entry.get("checkpoint_type") or "", [])
    return next((i for i, (s, _p) in enumerate(table) if s == entry.get("skill")), -1)


def normalize_re_dispatch_order(queue: list[dict[str, Any]]) -> list[str]:
    """Rule 3 (consumer side): stable-sort each causal group by declaration order, in place.

    Only permutes inside the slots a group already occupies (no cross-group moves). Entries the
    table does not list — the ``REDO_RE_DISPATCH`` redo that PRODUCES what the group's other
    entries re-derive — sort first. Returns the reordered groups as ``"<checkpoint_type>@ch<n>"``.
    """
    slots: dict[tuple[str | None, int | None], list[int]] = {}
    for i, entry in enumerate(queue):
        slots.setdefault(re_dispatch_group(entry), []).append(i)
    reordered: list[str] = []
    for key, idxs in slots.items():
        if len(idxs) < 2:
            continue
        ordered = sorted((queue[i] for i in idxs), key=re_dispatch_table_index)
        if [id(e) for e in ordered] != [id(queue[i]) for i in idxs]:
            for i, entry in zip(idxs, ordered, strict=True):
                queue[i] = entry
            reordered.append(f"{key[0]}@ch{key[1]}")
    return reordered


def execute_pending_re_dispatches(state: PipelineState, project_dir: Path) -> bool:
    """Drain the re-dispatch queue — at most one "event" per drain (spec #125).

    Returns True when the caller must re-persist: something was executed, or a
    pending checkpoint held the queue (rule 4). An "event" is a checkpoint raise
    or a failure; once one happens the rest of the batch is deferred with a
    ``deferred_reason`` and keeps its queue position. Rules (spec #125 T1):
    1 stop after a raise; 2 stop after a failure / drop; 3 causal groups are
    normalised by ``DERIVED_TRUTH_MAP`` declaration order at this, the only
    consumer; 4 a pending checkpoint holds the queue — checked AFTER the
    empty-queue early return (never before: a pending checkpoint with an empty
    queue is the loop top's normal state); 5 per entry: unknown type first,
    then the deferral checks, then the existing logic. Failed entries accumulate
    an ``attempts`` count and are DROPPED (error log) after
    :data:`RE_DISPATCH_RETRY_CAP` tries — an infinite silent retry loop is how a
    single truncated revision became a 73-call money pit (probe session, Stage 2
    friction).
    """
    if not state.pending_re_dispatches:
        return False
    if is_at_checkpoint(state):  # rule 4
        log.warning(
            "re_dispatch_deferred_by_checkpoint",
            checkpoint=state.pending_checkpoint.type.value,
            entries=[re_dispatch_tag(e) for e in state.pending_re_dispatches],
        )
        return True
    reordered = normalize_re_dispatch_order(state.pending_re_dispatches)  # rule 3
    if reordered:
        log.info("re_dispatch_causal_reordered", groups=reordered)

    from shenbi.pipeline.dispatch_helper import DispatchContext, dispatch_skill

    remaining: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    raised = False
    failed = False
    for entry in state.pending_re_dispatches:
        skill = entry.get("skill", "")
        ch = entry.get("chapter")
        # Skip entries for checkpoint types no longer in DERIVED_TRUTH_MAP
        # (stale state from a previous pipeline version).
        prompt_suffix_lookup = DERIVED_TRUTH_MAP.get(entry.get("checkpoint_type", ""), [])
        redo_entry = REDO_RE_DISPATCH.get(entry.get("checkpoint_type", ""))
        if not prompt_suffix_lookup and redo_entry is None:
            log.warning(
                "re_dispatch_unknown_type",
                checkpoint_type=entry.get("checkpoint_type", ""),
                skill=skill,
            )
            continue
        if raised:  # rule 1: one raise per drain, the rest keeps its turn
            entry["deferred_reason"] = DEFERRED_BY_RAISE
            deferred.append(entry)
            continue
        if failed:  # rule 2: nothing runs behind a failure in the same batch
            entry["deferred_reason"] = DEFERRED_BY_FAILURE
            deferred.append(entry)
            continue
        entry.pop("deferred_reason", None)  # executed this round: the deferral is spent
        prompt_suffix = ""
        for s, p in prompt_suffix_lookup:
            if s == skill:
                prompt_suffix = p
                break
        if not prompt_suffix and redo_entry is not None and redo_entry[0] == skill:
            # #53 mismatch-deferred redo entries carry their own instruction
            # (their skill is not a DERIVED_TRUTH_MAP propagation member).
            prompt_suffix = redo_entry[1]
        prompt = prompt_suffix
        if ch:
            prompt = f"[Chapter {ch}] {prompt_suffix}"
        fb = entry.get("feedback")
        if fb:  # conditional: MODIFY-queued entries have no feedback (never render None)
            prompt += f"\n\nHuman review feedback (incorporate these changes): {fb}"

        # Staging-gated skills (state-settling writes truth through
        # staging/) must re-dispatch through their gated write path too —
        # a live-direct write would bypass the STATE_SETTLE review.
        from shenbi.pipeline.chapter_loop import CHAPTER_STEPS  # pyright: ignore[reportPrivateUsage]

        uses_staging = any(s.skill == skill and s.uses_staging for s in CHAPTER_STEPS)

        # #51 ghost-chain guard: never dispatch a draft-consuming writer for
        # a chapter whose chapters/chapter-N.md does not exist — the dispatch
        # would fabricate derived truth from nothing (probe21: a settle
        # re-run on the un-drafted ch2 poisoned every later truth file).
        if skill in DRAFT_CONSUMING_RE_DISPATCH_SKILLS and ch is not None:
            draft = project_dir / "chapters" / f"chapter-{ch}.md"
            if not draft.exists():
                log.error("re_dispatch_draft_missing", skill=skill, chapter=ch, expected=str(draft))
                entry["blocked_reason"] = (
                    f"{skill}@ch{ch}: chapters/chapter-{ch}.md 不存在——"
                    "禁止对未起草章节重派（幽灵链防护 #51），需人工回卷游标后重试"
                )
                dropped.append(entry)
                failed = True
                continue

        # spec #83 §10 行 4 站点②：cli 重派队列 settle entry 派发前 stale 检查——
        # 修订后重派 settle 的主战场（PASS-with-warnings 流程下 stale 保持 True）。
        # hard 路由镜像本函数 G4 失败 entry 分支（attempts++ + feedback + 保持排队）。
        if skill == "shenbi-state-settling" and ch is not None:
            from shenbi.pipeline.chapter_loop import _pre_settle_guard  # pyright: ignore[reportPrivateUsage]

            _st_demoted, _st_hard = _pre_settle_guard(state, project_dir, ch)
            if _st_hard:
                log.error(
                    "re_dispatch_settle_stale_rejected",
                    chapter=ch,
                    items=_st_hard[:2],
                )
                entry["attempts"] = int(entry.get("attempts", 0)) + 1
                _old_fb = entry.get("feedback")
                _st_msg = _st_hard[0] if _st_hard else ""
                # audit-T5 M4：镜像 G4 失败分支的追加保留语义——人审反馈不因过期拒收丢失
                entry["feedback"] = (
                    (f"{_old_fb}\n{_st_msg}" if _old_fb else _st_msg)
                    if (_old_fb or _st_msg)
                    else entry.get("feedback")
                )
                if entry["attempts"] >= RE_DISPATCH_RETRY_CAP:
                    log.error(
                        "re_dispatch_dropped", skill=skill, chapter=ch, attempts=entry["attempts"]
                    )
                    dropped.append(entry)
                else:
                    remaining.append(entry)
                failed = True
                continue

        result = dispatch_skill(
            skill, project_dir, prompt, ctx=DispatchContext(uses_staging=uses_staging)
        )
        if result.success:
            g4_must_fix = re_dispatch_g4_must_fix(project_dir, skill, ch)
            if g4_must_fix is not None:
                # #51: failed structural gate consumes an attempt with the
                # must-fix wired forward — never re-raise a review checkpoint
                # over unvalidated staging.
                entry["attempts"] = int(entry.get("attempts", 0)) + 1
                g4_note = f"上次重派输出未过 G4 结构门：{g4_must_fix}"
                prev_fb = entry.get("feedback")
                entry["feedback"] = f"{prev_fb}\n\n{g4_note}" if prev_fb else g4_note
                log.error(
                    "re_dispatch_g4_failed",
                    skill=skill,
                    chapter=ch,
                    attempts=entry["attempts"],
                    must_fix=str(g4_must_fix)[:300],
                )
                if entry["attempts"] >= RE_DISPATCH_RETRY_CAP:
                    dropped.append(entry)
                else:
                    remaining.append(entry)
                failed = True
                continue
            log.info("re_dispatch_ok", skill=skill)
            if skill == "shenbi-state-settling" and ch is not None:
                # The re-settled increments ride staging — re-raise the
                # settle checkpoint so the human reviews them (approve
                # commits; the orchestrate loop returns on the checkpoint).
                # spec #121 T2: raise through the helper so the staged
                # products are marked and survive the exit cleanup.
                from shenbi.pipeline.chapter_loop import _raise_staging_checkpoint  # pyright: ignore[reportPrivateUsage]

                _raise_staging_checkpoint(
                    state,
                    redispatch_step(skill),
                    ch,
                    project_dir,
                    checkpoint_type=CheckpointType.STATE_SETTLE,
                    context=(
                        f"Re-settlement after chapter {ch} revision — review "
                        "the staged truth increments before the chapter closes"
                    ),
                )
                raised = True
            elif skill == "shenbi-chapter-planning" and ch is not None:
                # #53 mismatch-deferred memo redo: the re-planned memo rides
                # staging — without re-raising CHAPTER_MEMO it would be
                # orphaned with no commit gate.
                from shenbi.pipeline.chapter_loop import _raise_staging_checkpoint  # pyright: ignore[reportPrivateUsage]

                _raise_staging_checkpoint(
                    state,
                    redispatch_step(skill),
                    ch,
                    project_dir,
                    context=(
                        f"Re-planned chapter {ch} after a review redo — review "
                        "the staged chapter plan before the chapter resumes"
                    ),
                )
                raised = True
        else:
            entry["attempts"] = int(entry.get("attempts", 0)) + 1
            # #45 (probe20): attempt-N stderr rides into the entry's feedback
            # so attempt N+1's prompt carries corrective signal — the queue
            # path used to retry byte-identically (15270/15270 tokens, 3
            # deterministic rejections). #30 wired the chapter_loop dispatch
            # sites only; this is the family fix.
            stderr_note = f"上次派发失败（输出未落盘）：{result.stderr[:2000]}"
            prev_fb = entry.get("feedback")
            entry["feedback"] = f"{prev_fb}\n\n{stderr_note}" if prev_fb else stderr_note
            if entry["attempts"] >= RE_DISPATCH_RETRY_CAP:
                log.error(
                    "re_dispatch_retry_cap_exceeded",
                    skill=skill,
                    chapter=ch,
                    attempts=entry["attempts"],
                    last_error=result.stderr[:200],
                )
                dropped.append(entry)  # checkpoint trail keeps the feedback
                failed = True
                continue
            log.warning("re_dispatch_failed", skill=skill, stderr=result.stderr[:200])
            remaining.append(entry)
            failed = True

    # spec #125 rule 1: the queue keeps its order (equivalent to remaining + deferred
    # under rules 1-2 — at most one failing entry per drain, always ahead of the deferred ones).
    keep = {id(e) for e in remaining} | {id(e) for e in deferred}
    state.pending_re_dispatches = [e for e in state.pending_re_dispatches if id(e) in keep]
    if deferred:
        log.info(
            "re_dispatch_deferred",
            entries=[f"{re_dispatch_tag(e)}[{e['deferred_reason']}]" for e in deferred],
        )
    if remaining or dropped:
        # #46 (probe20): a queue that cannot drain BLOCKS chapter advancement
        # by raising a human checkpoint — the orchestrate loop used to roll
        # into the next chapter while failures rode along (ch2 planned on
        # empty templates). A raise and a failure never share a batch (spec
        # #125 rules 1-2: the first event stops the batch), so this ESCALATION
        # never overwrites a checkpoint raised in the same drain.
        stuck = [
            f"{e.get('skill')}@ch{e.get('chapter')}(attempts={e.get('attempts')})"
            for e in [*remaining, *dropped]
        ]
        reasons = [
            str(e.get("blocked_reason")) for e in [*remaining, *dropped] if e.get("blocked_reason")
        ]
        context = (
            "重派队列未能排空——仍失败或已达重试上限："
            + "、".join(stuck)
            + "。最近失败原因已并入各条目反馈；approve 后将带反馈重试，"
            "持续失败需人工裁决。"
        )
        if reasons:
            context += " 阻断原因：" + "；".join(reasons)
        if deferred:
            # spec #125: name EVERY held entry — the raisers will get their review,
            # the rest simply runs; without this the human cannot see them waiting.
            held = [re_dispatch_tag(e) for e in deferred if is_re_dispatch_raiser(e)]
            others = [re_dispatch_tag(e) for e in deferred if not is_re_dispatch_raiser(e)]
            parts: list[str] = []
            if held:
                parts.append(
                    "已顺延的升检查点条目 " + "、".join(held) + " 将在队列排空后各自提请人审"
                )
            if others:
                parts.append("已顺延条目 " + "、".join(others) + " 将在队列排空后执行")
            context += ("" if context.endswith("。") else "。") + " " + "；".join(parts) + "。"
        set_checkpoint(
            state,
            CheckpointType.ESCALATION,
            chapter=dropped[0].get("chapter") if dropped else remaining[0].get("chapter"),
            context=context,
        )
    return True


def read_total_chapters(project_dir: Path) -> int:
    """Delegate to _shared.read_total_chapters (single source, spec #6 R2/R3)."""
    from shenbi.pipeline._shared import read_total_chapters

    return read_total_chapters(project_dir)


def update_total_chapters(project_dir: Path) -> int:
    """Delegate to _shared.update_total_chapters (single source, spec #6 R2)."""
    from shenbi.pipeline._shared import update_total_chapters

    return update_total_chapters(project_dir)


def _closed_bundle_chapters(project_dir: Path, last: int) -> list[int]:
    """Chapters, lowest first, of the drafting bundle that ends at *last*.

    ``bundle_chapters`` only answers forward from a leader, so replay the
    cursor walk the chapter loop itself performs, from the volume's first
    chapter.
    """
    from shenbi.pipeline._shared import VOLUME_MAP_PATH, parse_volume_spans
    from shenbi.pipeline.chapter_loop import bundle_chapters

    volume_map = project_dir / VOLUME_MAP_PATH
    spans = (
        parse_volume_spans(volume_map.read_text(encoding="utf-8")) if volume_map.is_file() else []
    )
    span = next((s for s in spans if s.start <= last <= s.end), None)
    if span is None:
        return [last]
    leader = span.start
    members = bundle_chapters(project_dir, leader)
    while last not in members:
        leader += len(members)
        members = bundle_chapters(project_dir, leader)
    return [chapter for chapter in members if chapter <= last]


def _run_closed_bundle_triggers(state: PipelineState, project_dir: Path, total: int) -> bool:
    """Run the trigger pass over the bundle that just closed; True = return.

    The cursor sits on the next bundle's leader. Every chapter of the closed
    bundle gets its own check, lowest first: after an odd-length volume the
    leaders are even chapters, and a check of ``current_chapter - 1`` alone
    never saw the 12/36-multiples that land on them.

    A fan-out that passed without raising a checkpoint is marked in
    ``trigger_steps_done`` (:func:`~shenbi.pipeline.triggers.fanout_done_key`),
    so re-entering the pass after a later member failed does not dispatch it
    again. Marks outside the closed bundle are stale and dropped.
    """
    from shenbi.pipeline.transitions import transition_chapter_to_closure
    from shenbi.pipeline.triggers import (
        check_triggers,
        fanout_done_key,
        is_fanout_done_key,
        run_triggered_skills,
    )

    chapters = _closed_bundle_chapters(project_dir, state.chapter_loop.current_chapter - 1)
    closed = {fanout_done_key(chapter) for chapter in chapters}
    state.trigger_steps_done = [
        entry
        for entry in state.trigger_steps_done
        if not is_fanout_done_key(entry) or entry in closed
    ]

    for prev_ch in chapters:
        if fanout_done_key(prev_ch) in state.trigger_steps_done:
            continue
        result = check_triggers(state, prev_ch, total)
        closing = result.book_closure
        result.book_closure = False
        if result.any_triggered():
            if not run_triggered_skills(state, project_dir, prev_ch, result):
                log.warning(
                    "triggered_skill_failed_before_closure"
                    if closing
                    else "triggered_skill_failed",
                    chapter=prev_ch,
                )
                suffix = " before book closure" if closing else ""
                set_checkpoint(
                    state,
                    CheckpointType.ESCALATION,
                    chapter=prev_ch,
                    context=f"Triggered skill failed for chapter {prev_ch}{suffix}",
                )
                _save_state_locked(project_dir, state)
                return True
            if is_at_checkpoint(state):
                state.chapter_loop.step_index = 1  # C1: prevent re-fire
                _save_state_locked(project_dir, state)
                return True
            if not closing:
                state.trigger_steps_done.append(fanout_done_key(prev_ch))
        if closing:
            transition_chapter_to_closure(state)
            return False
    return False


def orchestrate_to_checkpoint(state: PipelineState, project_dir: Path) -> None:
    """Run pipeline steps until a checkpoint is reached or the pipeline completes.

    Assumes the caller already holds the RunLock (single-writer mutual
    exclusion for the whole run) and will persist *state* through the
    state-lock wrappers. Dispatches to genesis / chapter-loop / closure step
    runners, and handles trigger execution + closure transition at the start
    of each new chapter.
    """
    # F304 (spec #6): RetryExhaustedError converts to an ESCALATION checkpoint
    # instead of escaping — the caller's save_state then persists the budget
    # trail (a top-level escape would skip save_state and the exhaustion
    # storm repeats one full cycle after crash-resume).
    from shenbi.exceptions import RetryExhaustedError
    from shenbi.pipeline.chapter_loop import DriftEscalationError

    try:
        from shenbi.pipeline.chapter_loop import (
            _cleanup_residual_staging,  # pyright: ignore[reportPrivateUsage]
            _has_pending_staging_step,  # pyright: ignore[reportPrivateUsage]
            run_chapter_step,
        )
        from shenbi.pipeline.closure import run_closure_step
        from shenbi.pipeline.genesis import run_genesis_step
        from shenbi.pipeline.transitions import transition_closure_to_completed

        # Clean residual staging at pipeline resume to prevent stale file accumulation.
        _cleanup_residual_staging(project_dir, has_pending_staging=_has_pending_staging_step(state))

        while True:
            # Execute any pending re-dispatches queued by modify decisions (G4).
            # A pending checkpoint holds the queue (spec #125 rule 4 slot
            # guard): True → save → the is_at_checkpoint return below.
            if execute_pending_re_dispatches(state, project_dir):
                _save_state_locked(project_dir, state)
                if is_at_checkpoint(state):
                    return  # settle re-raise or #46 queue-drain escalation

            phase = state.phase

            if phase in (PipelinePhase.COMPLETED, PipelinePhase.FAILED):
                return

            if phase == PipelinePhase.GENESIS:
                if run_genesis_step(state, project_dir):
                    return
                # Save state after each genesis step so progress survives
                # process interruption (timeout, crash, etc.).
                _save_state_locked(project_dir, state)

            elif phase == PipelinePhase.CHAPTER_LOOP:
                cl = state.chapter_loop
                if cl.step_index == 0 and cl.current_chapter > 1:
                    total = read_total_chapters(project_dir)
                    if total <= 0:
                        # Mid-book heal (spec #6 R2): in-flight projects past
                        # genesis never re-run the step-6 hook — recompute before
                        # the guard or the self-lock persists (56-chapter case).
                        from shenbi.pipeline._shared import update_total_chapters

                        total = update_total_chapters(project_dir)
                    if total > 0 and _run_closed_bundle_triggers(state, project_dir, total):
                        return
                    if state.phase != PipelinePhase.CHAPTER_LOOP:
                        continue

                if run_chapter_step(state, project_dir):
                    return
                # Save state after each chapter step so progress survives
                # process interruption (timeout, crash, etc.).
                _save_state_locked(project_dir, state)

            elif phase == PipelinePhase.CLOSURE:
                # Closure runner returns True on any successful step (not just
                # checkpoints), unlike genesis/chapter_loop which return False
                # when a step merely advances. So we must inspect state to decide
                # whether to stop.
                if run_closure_step(state, project_dir):
                    if is_at_checkpoint(state):
                        return  # book-closure checkpoint raised
                    if state.closure == ClosureState.COMPLETED:
                        transition_closure_to_completed(state)
                        return  # step 10 done, pipeline complete
                    # Step advanced without checkpoint: save state and continue.
                    _save_state_locked(project_dir, state)
                else:
                    # Closure step failed. The closure runner has no internal
                    # retry logic, so raise an escalation checkpoint for human
                    # intervention rather than spinning on the same failing step.
                    # Dispatch escalation-review first, then set checkpoint.
                    from shenbi.pipeline.revision_router import dispatch_escalation

                    dispatch_escalation(
                        project_dir,
                        None,  # closure has no chapter context
                        context=f"Closure step {state.closure_step + 1} failed",
                    )
                    set_checkpoint(
                        state,
                        CheckpointType.ESCALATION,
                        context=f"Closure step {state.closure_step + 1} failed",
                    )
                    return

            else:
                # spec #97 T3: mypy 2.4 exhaustiveness — the three PipelinePhase
                # values are fully covered above; a future fourth value must
                # fail loud here instead of silently returning.
                assert_never(phase)

    except RetryExhaustedError as exc:
        log.error("retry_budget_exhausted_escalation", error=str(exc))
        # Carry the chapter so a later REJECT can reset this step's budget
        # (chapter-less ESCALATION would make reset_retry_budget a no-op —
        # the exact re-exhaustion trap it exists to prevent).
        esc_chapter = (
            state.chapter_loop.current_chapter
            if state.phase == PipelinePhase.CHAPTER_LOOP
            else None
        )
        failed_skills = list(exc.context.get("failed_skills") or [])
        if not failed_skills and esc_chapter is not None:
            # Fallback for a RetryExhaustedError raised without the skill in
            # hand: the audit whose durable budget overflowed is the one that
            # spent more than the ceiling for this chapter.
            from shenbi.pipeline.chapter_loop import CHAPTER_STEPS

            audit_skills = {s.skill for s in CHAPTER_STEPS if s.is_audit}
            prefix = f"ch{esc_chapter}-"
            failed_skills = sorted(
                key[len(prefix) :]
                for key, consumed in state.chapter_loop.retry_budget_consumed.items()
                if key.startswith(prefix)
                and key[len(prefix) :] in audit_skills
                and consumed > state.config.max_audit_retries
            )
        set_checkpoint(
            state,
            CheckpointType.ESCALATION,
            chapter=esc_chapter,
            context=f"Retry budget exhausted: {exc}",
            failed_skills=failed_skills,
        )
    except DriftEscalationError as exc:
        # R4 (F620): ESCALATE must persist as a resumable ESCALATION checkpoint
        # (mirrors RetryExhaustedError) — otherwise every resume re-raises at
        # the same step in a crash loop instead of pausing for human review.
        log.error("drift_escalate_checkpoint", error=str(exc))
        esc_chapter = (
            state.chapter_loop.current_chapter
            if state.phase == PipelinePhase.CHAPTER_LOOP
            else None
        )
        set_checkpoint(
            state,
            CheckpointType.ESCALATION,
            chapter=esc_chapter,
            context=f"Linguistic drift ESCALATE: {exc}",
        )


def orchestration_result_payload(state: PipelineState) -> dict[str, Any]:
    """The final JSON status payload emitted after the orchestration loop exits."""
    if is_at_checkpoint(state):
        return {
            "status": CommandStatus.BLOCKED,
            "checkpoint": state.pending_checkpoint.type.value,
            "artifact": state.pending_checkpoint.artifact,
        }
    return {"status": CommandStatus.OK, "phase": state.phase.value}


def checkpoint_staging_targets(project_dir: Path, cp: CheckpointData) -> list[str]:
    """Staging targets a checkpoint OWNS — both approve (commit) and reject
    (scoped discard, #39) act on this map. spec #95 T6b keeps the CHAPTER_MEMO
    face symmetric: the follower loop below mirrors the commit branch — the
    two decisions must list the same chapter set.
    """
    from shenbi.pipeline.chapter_loop import staged_decisions_targets

    if cp.type == CheckpointType.CHAPTER_MEMO:
        chapter = cp.chapter or 1
        targets = [f"plans/chapter-{chapter}-plan.md"]
        # audit-T5 C1: contract-declared sidecar joins the same batch.
        targets += staged_decisions_targets(project_dir, "shenbi-chapter-planning", chapter)
        # spec #95 T6b (R8 real gap = checkpoint ownership symmetry): reject mirrors commit follower
        # 循环——#72 已把 follower plan 纳入 approve/commit 面，reject 只清 leader
        # 会让 follower staged 计划在 reject 后残留不一致。
        from shenbi.pipeline.chapter_loop import bundle_chapters

        for n in bundle_chapters(project_dir, chapter)[1:]:
            targets.append(f"plans/chapter-{n}-plan.md")
            targets += staged_decisions_targets(project_dir, "shenbi-chapter-planning", n)
    elif cp.type in (CheckpointType.STATE_SETTLE, CheckpointType.PER_CHAPTER):
        # I3: glob all staged truth files rather than hardcoding one.
        from shenbi.pipeline.checkpoint import STAGING_DIR

        staging_truth = project_dir / STAGING_DIR / "truth"
        if staging_truth.is_dir():
            targets = [f"truth/{p.name}" for p in sorted(staging_truth.glob("*.md"))]
        else:
            targets = []
        targets += staged_decisions_targets(project_dir, "shenbi-state-settling", cp.chapter)
    else:
        return []
    return targets


def reject_staging_scoped(project_dir: Path, cp: CheckpointData) -> None:
    """#39: discard the checkpoint's OWN staged products on reject.

    Other checkpoints' staging (e.g. settle increments during an
    escalation reject) survives — see :func:`checkpoint_staging_targets`.
    """
    from shenbi.pipeline.checkpoint import discard_staging_targets

    targets = checkpoint_staging_targets(project_dir, cp)
    if not targets:
        log.info("reject_staging_scope_none", checkpoint=cp.type.value)
        return
    discard_staging_targets(project_dir, targets, reason=f"reject:{cp.type.value}")


def commit_staging_for_checkpoint(
    project_dir: Path, cp: CheckpointData, *, commit_pending_truth: bool = False
) -> None:
    """Commit staging files for checkpoint-gated skills (spec section 2.7).

    CHAPTER_MEMO and STATE_SETTLE checkpoints own their staging files
    directly; PER_CHAPTER must also commit any truth staging still pending —
    a state-settling redo after a rejected STATE_SETTLE checkpoint does not
    re-raise the settle checkpoint, so its staged truth rides until the
    per-chapter review. Unconditionally clearing without committing (probe
    session 2026-09-28) destroyed chapter 1's increments on its per-chapter
    approve. Each target is committed individually so a missing file for one
    type does not block the other. The staging directory is cleared
    afterwards.

    spec #126 F1: when the per-chapter checkpoint was deferred in favour of a
    retained ESCALATION (chapter completed, cursor moved past ``cp.chapter``),
    that ESCALATION approve is the only commit point left for the same
    pending truth staging — the caller signals it with
    ``commit_pending_truth=True``. With no staged truth the call stays a
    no-op and staging is NOT cleared (a mid-chapter escalation owns nothing).
    """
    from shenbi.pipeline.checkpoint import commit_staging
    from shenbi.pipeline.chapter_loop import staged_decisions_targets

    if cp.type == CheckpointType.CHAPTER_MEMO:
        chapter = cp.chapter or 1
        targets = [f"plans/chapter-{chapter}-plan.md"]
        # audit-T5 C1: contract-declared sidecar joins the same commit batch,
        # otherwise clear_staging below silently destroys it.
        targets += staged_decisions_targets(project_dir, "shenbi-chapter-planning", chapter)
        # spec #72: dual-memo bundle — follower memo + sidecar join the batch.
        from shenbi.pipeline.chapter_loop import bundle_chapters

        for n in bundle_chapters(project_dir, chapter)[1:]:
            targets.append(f"plans/chapter-{n}-plan.md")
            targets += staged_decisions_targets(project_dir, "shenbi-chapter-planning", n)
    elif cp.type in (CheckpointType.STATE_SETTLE, CheckpointType.PER_CHAPTER):
        # I3: glob all staged truth files rather than hardcoding one.
        from shenbi.pipeline.checkpoint import STAGING_DIR

        staging_truth = project_dir / STAGING_DIR / "truth"
        if staging_truth.is_dir():
            targets = [f"truth/{p.name}" for p in sorted(staging_truth.glob("*.md"))]
            if not targets and cp.type == CheckpointType.PER_CHAPTER:
                # #39 observability: a per-chapter approve normally commits
                # staged truth; finding none after a settle ran is the smoke
                # of a silent-loss wipe.
                log.warning("per_chapter_no_staged_truth", chapter=cp.chapter)
        else:
            targets = []
            if cp.type == CheckpointType.PER_CHAPTER:
                log.warning("per_chapter_no_staged_truth", chapter=cp.chapter)
        if not targets and cp.type == CheckpointType.STATE_SETTLE:
            # spec #121 T2: the same smoke on the settle approve — the loss
            # this batch fixes (unmarked redo products wiped by an exit
            # cleanup) used to commit an empty set with no signal.
            log.warning("state_settle_no_staged_truth", chapter=cp.chapter)
        # spec #80 T8 settle 双写：facts_ops 在写循环之前应用——拒收 ⇒
        # FactsOpRejectedError 上抛，approve 失败（零写入、staging 保留，
        # 人工 reject 后重派修正 sidecar ops）。单次调用跨 sidecar 两阶段
        # （audit-T8 C2）。
        from shenbi.facts.settle_ops import apply_sidecar_ops
        from shenbi.pipeline.checkpoint import STAGING_DIR

        settle_sidecars = staged_decisions_targets(project_dir, "shenbi-state-settling", cp.chapter)
        targets += settle_sidecars
        apply_sidecar_ops(
            project_dir, *(project_dir / STAGING_DIR / rel for rel in settle_sidecars)
        )
    elif cp.type == CheckpointType.ESCALATION and commit_pending_truth:
        # spec #126 F1: the retained ESCALATION of a COMPLETED chapter is the
        # only commit point left for a settle redo's staged truth (the
        # per-chapter review it used to ride to is deferred). Commit exactly
        # like PER_CHAPTER; with no staged truth keep the old no-op including
        # NOT clearing staging (mid-chapter escalations own nothing).
        from shenbi.pipeline.checkpoint import STAGING_DIR

        staging_truth = project_dir / STAGING_DIR / "truth"
        targets = (
            [f"truth/{p.name}" for p in sorted(staging_truth.glob("*.md"))]
            if staging_truth.is_dir()
            else []
        )
        if not targets:
            return
        from shenbi.facts.settle_ops import apply_sidecar_ops
        from shenbi.pipeline.chapter_loop import staged_decisions_targets

        settle_sidecars = staged_decisions_targets(project_dir, "shenbi-state-settling", cp.chapter)
        targets += settle_sidecars
        apply_sidecar_ops(
            project_dir, *(project_dir / STAGING_DIR / rel for rel in settle_sidecars)
        )
        log.info("escalation_committed_staged_truth", chapter=cp.chapter, files=len(targets))
    else:
        return

    for target in targets:
        try:
            commit_staging(project_dir, [target])
        except FileNotFoundError:
            # Expected: file may have been cleared since the checkpoint was
            # raised — but stay observable (C30 audit-T1 M3): a checkpointed
            # survivor wiped elsewhere surfaces here as a silent loss.
            log.warning("staging_commit_target_missing", target=target, checkpoint=cp.type.value)

    # spec #121 T2: marked products owned by no pending checkpoint (a
    # multi-entry re-dispatch batch lets the later checkpoint overwrite the
    # earlier one — spec #125) used to vanish silently with this clear. The
    # file-exists clause matters: commit_staging raises on a missing target
    # before its own unmark runs, so a stale mark alone is not an orphan.
    from shenbi.pipeline.checkpoint import STAGING_DIR, staging_checkpointed_targets

    orphans = sorted(
        t
        for t in staging_checkpointed_targets(project_dir).difference(targets)
        if (project_dir / STAGING_DIR / t).is_file()
    )
    if orphans:
        log.error(
            "staging_marked_orphans_cleared",
            checkpoint=cp.type.value,
            chapter=cp.chapter,
            orphans=orphans,
        )

    # Clear staging dir regardless (remove any remaining staged files).
    from shenbi.pipeline.checkpoint import clear_staging

    clear_staging(project_dir)


def init_project(
    seed_file: str,
    project_dir_arg: str | None,
    *,
    target_chapters: int | None = None,
    auto: bool = False,
) -> CommandResult:
    """Initialize a new novel project from a seed file.

    Parses the seed, writes ``novel.json`` / ``genre-config.json`` /
    ``genesis-context/*.md``, and bootstraps ``pipeline-state.json`` with the
    genesis phase already in-progress.  If the project directory already
    contains an incomplete pipeline state the command succeeds with status
    ``exists`` so the caller can simply ``resume`` rather than picking a new
    directory name.
    """
    # T2: structural validation BEFORE any lock/scaffold — an AI-tool-edited
    # outline that dropped/renamed sections fails fast with the full problem
    # list instead of silently degrading genesis context.
    from shenbi.pipeline.seed_parser import validate_seed

    seed_errors = validate_seed(seed_file)
    if seed_errors:
        return CommandResult(
            {
                "status": CommandStatus.ERROR,
                "message": "seed 结构校验未过（AI 改写 outline 后请先 just seed-validate）",
                "errors": seed_errors,
            },
            1,
        )

    project_dir = (
        Path(project_dir_arg)
        if project_dir_arg
        else Path.cwd() / f"novel-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}"
    )
    state_file = project_dir / "pipeline-state.json"

    # spec #37 F327/T606: check + seed writes + save inside ONE RunLock
    # critical section — the old check(ReadLock)->write(unlocked)->save(WL)
    # split let two concurrent inits both pass the existence check. Since the
    # hold-scope narrowing (ticket shenbi/shenbi-core-optimization/11) the
    # single-writer mutual exclusion is the RunLock; the state reads/writes
    # take the short state-file locks via the machine wrappers.
    try:
        with RunLock(project_dir):
            if state_file.exists():
                try:
                    existing = _load_state_locked(project_dir)
                except TimeoutError:
                    # Busy, not corruption: a state-lock timeout under the run
                    # lock must reach the outer handler (which surfaces the
                    # lockfile that timed out), not the "unreadable" answer.
                    raise
                except Exception:
                    return CommandResult(
                        {
                            "status": CommandStatus.ERROR,
                            "message": "pipeline-state.json exists but is unreadable",
                        },
                        1,
                    )
                if existing.phase in (PipelinePhase.COMPLETED, PipelinePhase.FAILED):
                    return CommandResult(
                        {
                            "status": CommandStatus.ERROR,
                            "message": f"project already in terminal phase: {existing.phase.value}",
                        },
                        1,
                    )
                return CommandResult(
                    {
                        "status": CommandStatus.EXISTS,
                        "project_dir": str(project_dir),
                        "phase": existing.phase.value,
                        "message": "project already initialized — use 'pipeline resume' to continue",
                    },
                    0,
                )

            project_dir.mkdir(parents=True, exist_ok=True)

            # Scaffold the core truth dirs upfront: `verify_truth_integrity`
            # requires them to exist on EVERY resume — including the first one,
            # before any genesis step has lazily created them via its writers.
            # Without this, init→resume deadlocks on the F325 fail-fast wiring.
            for core_dir in ("truth", "characters", "outline", "world"):
                (project_dir / core_dir).mkdir(exist_ok=True)

            # Spec #80 T2: seed empty facts files (props/counters/identity) so the
            # invariant gates have their WARN-visible bootstrap surface from init
            # (write-if-absent, idempotent — same discipline as seed_style_directives).
            from shenbi.facts.store import seed_empty as seed_facts_empty

            seed_facts_empty(project_dir)

            # 07 号票: seed identity facts from character cards (idempotent,
            # missing-entity fill only) right after the empty seeding. Cards
            # are normally absent at init time (genesis/import write them
            # later), so this is a no-op here in the ordinary flow — the
            # exception is a target dir that already carries character cards
            # without a pipeline-state.json (init only early-returns on an
            # existing state file), where seeding really fills those entities
            # (harmless, idempotent — review round2 D). Kept for the ticket's
            # literal "call after seed_empty" contract and that exception
            # form. The production entry is resume_pipeline, which re-runs it
            # on every resume once the cards exist (review r-20270102-08 M1).
            from shenbi.exceptions import TruthFileParseError
            from shenbi.facts.store import seed_identity_from_cards

            try:
                seed_identity_from_cards(project_dir)
            except (OSError, ValueError, TruthFileParseError) as exc:
                # 评审第 2 轮 C：与 resume 同一捕获口径——目标目录带着残留/
                # 手工放入的损坏 facts 文件进来时（D 条例外形态可达），结构化
                # 报错而非裸 traceback
                return CommandResult(
                    {
                        "status": CommandStatus.ERROR,
                        "message": "facts seeding failed: facts file corrupt or unreadable",
                        "detail": str(exc),
                    },
                    1,
                )

            # Session31 Q1: seed the universal style TARGET so the channel is never a
            # blank-page problem (write-if-absent; never clobbers a user edit).
            from shenbi.pipeline.style_seed import seed_style_directives

            seed_style_directives(project_dir)

            seed_data = parse_seed(seed_file)

            # T3: CLI override wins over the seed-declared 目标章节数.
            if target_chapters:
                seed_data.novel_json["target_total_chapters"] = int(target_chapters)

            # Write novel.json (seed metadata; total_chapters set later by volume-outlining).
            novel_json_path = project_dir / "novel.json"
            safe_write(
                novel_json_path,
                json.dumps(seed_data.novel_json, indent=2, ensure_ascii=False),
            )

            # Write genre-config.json when the seed supplied narrative parameters.
            if seed_data.genre_config:
                genre_config = {"version": "1.0", **seed_data.genre_config}
                safe_write(
                    project_dir / "genre-config.json",
                    json.dumps(genre_config, indent=2, ensure_ascii=False),
                )

            # Persist each genesis-context section as its own prompt fragment. Since
            # spec #69 these are consumed: the five genesis skills declare the
            # fragment paths in their contract reads (worldbuilding /
            # character-design / story-architecture / faction-builder /
            # volume-outlining) — see the genesis-context globs entry in
            # truth-files.yaml.
            ctx_dir = project_dir / "genesis-context"
            for key, value in seed_data.genesis_context.items():
                if value:
                    safe_write(ctx_dir / f"{key}.md", value)

            # Genesis starts in-progress per spec section 3.1.
            state = PipelineState.default(project_dir=str(project_dir))
            state.genesis.state = GenesisState.IN_PROGRESS

            # --auto flag: reduce checkpoints for automated / Codex-driven runs so
            # fewer human (or simulated-human) approvals are needed per chapter.
            if auto:
                state.config.per_chapter_review_enabled = False
                state.config.chapter_memo_review_required = False
                state.config.state_settle_review_required = False
                # _complete_chapter() reads the chapter-loop copy; keep both in sync.
                state.chapter_loop.per_chapter_review_enabled = False
                log.info("auto_mode_enabled", project_dir=str(project_dir))

            _save_state_locked(project_dir, state)  # inner state WriteLock under the RunLock

            log.info("project_initialized", project_dir=str(project_dir))
            return CommandResult(
                {
                    "status": CommandStatus.OK,
                    "project_dir": str(project_dir),
                    "novel_json": str(novel_json_path),
                    "total_chapters": seed_data.novel_json.get("total_chapters", "unknown"),
                },
                0,
            )
    except TimeoutError as exc:
        return run_lock_busy(exc)


_READ_LOCK_TIMEOUT_MESSAGE = (
    "pipeline is busy — another process holds the pipeline-state lock, "
    "so the read timed out; retry shortly"
)

_RUN_LOCK_BUSY_MESSAGE = "pipeline is busy — another process holds the run lock, retry shortly"


def run_lock_busy(exc: TimeoutError) -> CommandResult:
    """The long-write commands' answer when the run lock stays taken past its timeout.

    The ``except TimeoutError`` handlers cover the whole ``with RunLock(...)``
    block, so they also catch the SHORT inner state-lock critical sections
    (the machine wrappers). Append the raised detail — it names the lockfile
    that actually timed out — so a state-lock timeout is not reported as a
    run-lock one (review r-20270102-04 M1). ``pipeline.cli`` reuses this for
    backfill-context, whose generator surfaces the timeout as an exception
    rather than a CommandResult (review r-20270102-04 I1).
    """
    detail = str(exc) or "run lock acquisition timed out"
    return CommandResult(
        {"status": CommandStatus.BLOCKED, "message": f"{_RUN_LOCK_BUSY_MESSAGE} ({detail})"},
        1,
    )


def _read_lock_timeout() -> CommandResult:
    """The read commands' answer when the state lock stays taken past its timeout."""
    return CommandResult(
        {"status": CommandStatus.ERROR, "message": _READ_LOCK_TIMEOUT_MESSAGE},
        1,
    )


def read_status(project_dir: Path) -> CommandResult:
    """Query current pipeline state as a JSON payload."""
    try:
        with ReadLock(project_dir):
            state = load_state(project_dir)
    except FileNotFoundError:
        return CommandResult(
            {
                "status": CommandStatus.ERROR,
                "message": f"pipeline-state.json not found in {project_dir}",
            },
            1,
        )
    except TimeoutError:
        return _read_lock_timeout()

    cp = state.pending_checkpoint
    return CommandResult(
        {
            "phase": state.phase.value,
            "current_chapter": state.chapter_loop.current_chapter,
            "current_step": state.chapter_loop.current_step,
            "pending_checkpoint": cp.type.value if cp.type != CheckpointType.NONE else None,
            "checkpoint_chapter": cp.chapter,
            "checkpoint_artifact": cp.artifact,
            "checkpoint_context": cp.context if cp.type != CheckpointType.NONE else None,
            "pending_re_dispatches": [
                {
                    "skill": e.get("skill"),
                    "chapter": e.get("chapter"),
                    "attempts": e.get("attempts"),
                    "deferred_reason": e.get("deferred_reason"),
                }
                for e in state.pending_re_dispatches
            ],
        }
    )


def reset_retry_budget(state: PipelineState, cp: CheckpointData) -> None:
    """REJECT-redo: reset the producing step's retry counters (spec #6 F340) —
    otherwise an ESCALATION redo re-exhausts immediately (clear_checkpoint
    clears retry_counts on ESCALATION resolution but NOT retry_budget_consumed).
    """
    ch = cp.chapter
    # chapter-less ESCALATION ("ch") clears ALL chapter-scoped budgets
    prefix = f"ch{ch}-" if ch is not None else "ch"
    state.chapter_loop.retry_counts = {
        k: v for k, v in state.chapter_loop.retry_counts.items() if not k.startswith(prefix)
    }
    state.chapter_loop.retry_budget_consumed = {
        k: v
        for k, v in state.chapter_loop.retry_budget_consumed.items()
        if not k.startswith(prefix)
    }
    state.genesis.retry_counts.clear()
    state.closure_retry_counts.clear()
    # C33 R3 (T508, spec #47): idempotent mirror of clear_checkpoint's new
    # per-chapter audit counter reset (clear_checkpoint is authoritative).
    for k in (
        [str(cp.chapter)] if cp.chapter is not None else list(state.chapter_loop.chapter_states)
    ):
        cs = state.chapter_loop.chapter_states.get(k)
        if cs is not None:
            cs.audit_retry_count = 0
            cs.revision_count = 0


def rollback_genesis_step(state: PipelineState) -> None:
    """GENESIS_COMPLETE redo: cursor back one step AND un-mark that step's skill.

    A stale skills_done entry makes the re-dispatch's G3.4 scorer evidence
    collide with its own generator route (fixcheck escalation 2026-09-29:
    step-17 re-run recorded scorer == generator, deterministic 3/3 fail).
    """
    from shenbi.pipeline.genesis import GENESIS_STEPS

    idx = state.genesis.current_step - 1
    if 0 <= idx < len(GENESIS_STEPS):
        skill = GENESIS_STEPS[idx].skill
        if skill in state.genesis.skills_done:
            state.genesis.skills_done.remove(skill)
    state.genesis.current_step = max(0, state.genesis.current_step - 1)


def rollback_genesis_to_steps(
    state: PipelineState, step_nums: list[int], feedback: str | None = None
) -> None:
    """Scoped genesis rollback (probe8): rewind the cursor to the earliest
    listed step, drop ONLY those skills from ``skills_done`` — un-listed
    done steps are skipped on resume, not regenerated — and route the
    reviewer feedback into each redo target's corrective-feedback slot so
    the re-dispatch is not blind.

    #48 (probe21): the slot also carries a machine-extracted STRUCTURE
    BINDING of the redo target's current on-disk baseline — a feedback-bound
    regen shuffled every unbound layer (anchors, rule numbering) and needed
    four review rounds to converge. The snapshot is stored on
    ``frozen_bindings`` for the genesis-complete drift report (#49).
    """
    from shenbi.pipeline.genesis import (
        BINDING_FREEZE_HEADER,
        GENESIS_STEPS,
        extract_structure_bindings,
    )

    nums = set(step_nums)
    target_idx = min(nums) - 1
    project_dir = Path(state.project_dir) if state.project_dir else None
    for step in GENESIS_STEPS[target_idx:]:
        if step.step_num in nums:
            if step.skill in state.genesis.skills_done:
                state.genesis.skills_done.remove(step.skill)
            if step.skill in state.genesis.frozen_bindings:
                # Drift guard (probe22 adjudication #002): the on-disk baseline
                # of a CONTESTED redo step is the drifted output — re-extracting
                # would crown it the new freeze. First freeze wins; the
                # corrective block re-injects the ORIGINAL snapshot.
                log.info("genesis_binding_freeze_retained", skill=step.skill)
                binding_block = (
                    f"{BINDING_FREEZE_HEADER}\n{state.genesis.frozen_bindings[step.skill]}"
                )
                state.genesis.retry_feedback[step.skill] = (
                    f"{feedback}\n\n{binding_block}" if feedback else binding_block
                )
                continue
            binding = extract_structure_bindings(project_dir, step.skill) if project_dir else ""
            if binding:
                state.genesis.frozen_bindings[step.skill] = binding
                binding_block = f"{BINDING_FREEZE_HEADER}\n{binding}"
                state.genesis.retry_feedback[step.skill] = (
                    f"{feedback}\n\n{binding_block}" if feedback else binding_block
                )
            elif feedback:
                state.genesis.retry_feedback[step.skill] = feedback
        # Unlisted frozen skills are UNCONTESTED: the reviewer's redo list
        # ruling leaves their current output standing, so keeping the freeze
        # would re-report the (now accepted) drift at the next
        # genesis-complete raise.
        elif step.skill in state.genesis.frozen_bindings:
            state.genesis.frozen_bindings.pop(step.skill, None)
            log.info("genesis_binding_freeze_consumed_uncontested", skill=step.skill)
    state.genesis.current_step = target_idx


def rewind_or_defer_chapter_redo(
    state: PipelineState, cp: CheckpointData, feedback: str | None = None
) -> None:
    """Shared MODIFY/REJECT redo for chapter-scoped checkpoints.

    Same-chapter reviews rewind the step cursor to the producing step; a
    chapter mismatch defers the redo to the re-dispatch queue so the cursor
    stays on the chapter the loop currently sits on (#53).
    """
    from shenbi.pipeline.chapter_loop import CHAPTER_STEPS

    if cp.type == CheckpointType.CHAPTER_MEMO:
        if chapter_mismatch(state, cp):
            defer_redo_to_re_dispatch_queue(state, cp, feedback)
        else:
            state.chapter_loop.step_index = 1
    elif cp.type == CheckpointType.STATE_SETTLE:
        if chapter_mismatch(state, cp):
            defer_redo_to_re_dispatch_queue(state, cp, feedback)
        else:
            # spec #72: settling moved to table index 8 after the scene-split
            # insertion — resolve dynamically so future inserts can't rot it.
            state.chapter_loop.step_index = next(
                i for i, s in enumerate(CHAPTER_STEPS) if s.skill == "shenbi-state-settling"
            )


def volume_boundary_redo_refusal(state: PipelineState, cp: CheckpointData) -> str | None:
    """Why a REJECT of *cp* cannot redo what raised it; ``None`` when it can.

    A volume-boundary checkpoint is raised by the trigger block for the chapter
    that just closed, after the cursor has moved on to the next bundle's
    leader — on every production review the checkpoint's chapter is one behind
    the cursor. The step-0 rewind is positional (it re-enters the trigger pass
    at the CURRENT chapter top), which :func:`chapter_mismatch` guards against
    fanning out the wrong chapter (#53 family). This command has no
    chapter-anchored rerun, so at a mismatch the redo is a human rewind: the
    REJECT must come back as a failure with the checkpoint still pending, not
    clear it and let the loop roll on. Logs ``volume_boundary_redo_refused``
    whenever it returns a reason.
    """
    if cp.type != CheckpointType.VOLUME_BOUNDARY or not chapter_mismatch(state, cp):
        return None
    current = state.chapter_loop.current_chapter
    reason = (
        f"卷界检查点的拒绝需要人工回退重做：检查点属于第 {cp.chapter} 章，游标已在第 "
        f"{current} 章。第 0 步的重跑按位置走，只会在游标所在章的章顶重放触发扇出；"
        "本次没有重做，检查点保持待审。"
    )
    log.error(
        "volume_boundary_redo_refused",
        checkpoint_chapter=cp.chapter,
        current_chapter=current,
        reason=reason,
    )
    return reason


def apply_reject_redo(
    state: PipelineState,
    cp: CheckpointData,
    feedback: str | None = None,
    redo_steps: list[int] | None = None,
) -> str | None:
    """REJECT = redo the step that raised the checkpoint (spec #6 F340).

    Full CheckpointType coverage; BOOK_CLOSURE keeps its existing transition.
    Returns the reason the redo could not be applied (the checkpoint is then
    the human's to rewind; see :func:`volume_boundary_redo_refusal`), or
    ``None`` when it was applied.
    """
    if cp.type in (CheckpointType.CHAPTER_MEMO, CheckpointType.STATE_SETTLE):
        rewind_or_defer_chapter_redo(state, cp, feedback)
    elif cp.type == CheckpointType.GENESIS_COMPLETE:
        if redo_steps:
            rollback_genesis_to_steps(state, redo_steps, feedback)
        else:
            rollback_genesis_step(state)
        state.genesis.retry_counts.clear()
    elif cp.type == CheckpointType.VOLUME_BOUNDARY:
        refusal = volume_boundary_redo_refusal(state, cp)
        if refusal is not None:
            return refusal
        state.chapter_loop.step_index = 0  # next() re-runs the trigger fan-out
    elif cp.type == CheckpointType.PER_CHAPTER:
        # Redo the chapter REVISION (not the whole chapter — see the
        # DERIVED_TRUTH_MAP note) with the reject feedback attached.
        queue_re_dispatches(state, cp, feedback=feedback)
    elif cp.type == CheckpointType.ESCALATION:
        reset_retry_budget(state, cp)  # failing step re-runs with a fresh budget
        if cp.source == AUDIT_WAVE_SOURCE and cp.failed_skills and cp.chapter is not None:
            # spec #12: a reject of the audit wave's escalation re-arms the
            # corrective redo even without new feedback — spent is cleared and
            # the audit goes explicitly back to owed, so the next wave entry
            # re-dispatches it once carrying the corrective feedback already
            # in its retry-feedback key (clearing only to None would make the
            # completion filter judge the still-failing products complete and
            # idle the round away).
            from shenbi.pipeline.chapter_loop import _mark_g4_redispatch  # pyright: ignore[reportPrivateUsage]

            for failed_skill in cp.failed_skills:
                _mark_g4_redispatch(state, cp.chapter, failed_skill, "owed")
    # BOOK_CLOSURE: handled by the existing transition below.
    return None


def verify_truth_integrity(state: PipelineState, project_dir: Path) -> list[str]:
    """Lightweight truth-integrity check on resume (spec \u00a73.4).

    Checks that essential truth files and directories still exist for the
    current pipeline phase. Returns a list of missing critical paths. If
    a truth file is missing, the pipeline can fail fast here rather than
    on the first resumed step's G1 gate.
    """
    missing: list[str] = []

    # Core directories that must exist after genesis.
    core_dirs = ["truth", "characters", "outline", "world"]
    for d in core_dirs:
        p = project_dir / d
        if not p.is_dir():
            missing.append(str(p.relative_to(project_dir)))

    # If genesis completed, verify key genesis outputs.
    if state.phase in (PipelinePhase.CHAPTER_LOOP, PipelinePhase.CLOSURE, PipelinePhase.COMPLETED):
        genesis_outputs = [
            "world/story_bible.md",
            "genre-config.json",
            "characters/protagonist.md",
            "outline/story_frame.md",
            "outline/volume_map.md",
            "outline/rhythm_principles.md",
            "outline/thread_map.md",
            "truth/pending_hooks.md",
            "world/power_system.md",
            "world/locations.md",
            "characters/relationships.md",
            "truth/book_spine.md",
            "truth/author_intent.md",
            "style/style_profile.md",
            "world/factions.md",  # genesis step-5 output (F354)
            "foundation/review_report.md",  # genesis step-17 output (F354)
        ]
        for rel_path in genesis_outputs:
            if not (project_dir / rel_path).exists():
                missing.append(rel_path)

    # If chapter loop is active, verify the previous chapter's plan exists.
    # The CURRENT chapter's plan is created during its own step 2, so its
    # absence is normal — checking it flagged every chapter (F398).
    if state.phase == PipelinePhase.CHAPTER_LOOP:
        ch = state.chapter_loop.current_chapter
        if ch > 1:
            prev_plan = project_dir / "plans" / f"chapter-{ch - 1}-plan.md"
            if not prev_plan.exists():
                missing.append(f"plans/chapter-{ch - 1}-plan.md")

    if missing:
        log.warning("truth_integrity_check_failed", missing=missing)
    else:
        log.info("truth_integrity_check_passed")

    return missing


def review_checkpoint(
    project_dir: Path,
    decision_raw: str,
    feedback_path: str | None = None,
    redo_steps_raw: str | None = None,
) -> CommandResult:
    """Apply a review decision to the pending checkpoint.

    Clears the checkpoint, records the decision in ``checkpoint_history``, and
    optionally attaches reviewer feedback. Errors when no checkpoint is pending.
    A REJECT whose redo this command cannot apply errors the same way and leaves
    the checkpoint pending (``volume_boundary_redo_refusal``).
    """
    try:
        with RunLock(project_dir):
            state = _load_state_locked(project_dir)

            if not is_at_checkpoint(state):
                return CommandResult(
                    {"status": CommandStatus.ERROR, "message": "no pending checkpoint to review"},
                    1,
                )

            decision = ReviewDecision(decision_raw)
            cp = state.pending_checkpoint

            # Validate inputs BEFORE any staging side effects (F390).
            feedback: str | None = None
            if feedback_path:
                fb_path = Path(feedback_path)
                if not fb_path.is_file():
                    log.error("feedback_file_not_found", path=str(fb_path))
                    return CommandResult(
                        {
                            "status": CommandStatus.ERROR,
                            "message": f"feedback file not found: {feedback_path}",
                        },
                        1,
                    )
                feedback = fb_path.read_text(encoding="utf-8")

            # probe8 deadlock: scoped genesis-complete rejects need an explicit
            # redo-step list (adjudications already enumerate it). Validated
            # BEFORE any staging side effects, same F390 discipline.
            redo_steps: list[int] = []
            if redo_steps_raw:
                if decision != ReviewDecision.REJECT or cp.type != CheckpointType.GENESIS_COMPLETE:
                    return CommandResult(
                        {
                            "status": CommandStatus.ERROR,
                            "message": "--redo-steps is only valid for a genesis-complete reject",
                        },
                        1,
                    )
                from shenbi.pipeline.genesis import GENESIS_STEPS

                try:
                    redo_steps = sorted(
                        {int(tok) for tok in redo_steps_raw.split(",") if tok.strip()}
                    )
                except ValueError:
                    redo_steps = []
                if not redo_steps or any(n < 1 or n > len(GENESIS_STEPS) for n in redo_steps):
                    return CommandResult(
                        {
                            "status": CommandStatus.ERROR,
                            "message": (
                                f"--redo-steps must be comma-separated ints in "
                                f"1..{len(GENESIS_STEPS)}"
                            ),
                        },
                        1,
                    )

            # A redo this command cannot apply is screened BEFORE the staging
            # side effects below (same F390 discipline as the checks above):
            # nothing is discarded, cleared or persisted, so the checkpoint is
            # exactly where a later process finds it.
            refusal = (
                volume_boundary_redo_refusal(state, cp)
                if decision == ReviewDecision.REJECT
                else None
            )
            if refusal is not None:
                return CommandResult(
                    {
                        "status": CommandStatus.ERROR,
                        "message": refusal,
                        "checkpoint": cp.type.value,
                        "checkpoint_chapter": cp.chapter,
                        "current_chapter": state.chapter_loop.current_chapter,
                    },
                    1,
                )

            # Staging handling (spec section 2.7): approve commits staging
            # files to their final paths; reject clears staging. C30 F323:
            # MODIFY = human edits are the baseline — the old staged LLM
            # output is explicitly discarded (same audited predicate as
            # reject), NOT committed and then overwritten by re-dispatch.
            if decision == ReviewDecision.APPROVE:
                from shenbi.exceptions import FactsOpRejectedError

                try:
                    commit_staging_for_checkpoint(
                        project_dir,
                        cp,
                        commit_pending_truth=(
                            cp.type == CheckpointType.ESCALATION and chapter_mismatch(state, cp)
                        ),
                    )
                except FactsOpRejectedError as exc:
                    # spec #80 T8：零写入、staging 保留——检查点未消费，
                    # 人工 reject 后重派修正 sidecar ops。
                    return CommandResult(
                        {
                            "status": CommandStatus.ERROR,
                            "message": (
                                f"settle 双写 facts_ops 拒收：{exc}"
                                "——commit 未发生；reject 本检查点后重派"
                                "修正 decisions sidecar 的 facts_ops"
                            ),
                        },
                        1,
                    )
            elif decision == ReviewDecision.MODIFY:
                # Contract (C30 audit-T1 I2): human edits must land on the
                # COMMITTED artifact path or travel via modify_feedback —
                # edits made only to the staged copy are discarded with it.
                from shenbi.pipeline.checkpoint import discard_staging

                discard_staging(project_dir, reason="modify_baseline_human_edit")
            elif decision == ReviewDecision.REJECT:
                # #39 (probe20): a reject discards ONLY the products its own
                # checkpoint type owns (the same target set approve commits,
                # mirrored in reject_staging_scoped). Checkpoint types that
                # own no staging (escalation, genesis-*, volume-boundary,
                # book-closure) clear NOTHING — the old unconditional
                # clear_staging destroyed the reviewed settle increments on
                # an escalation reject and every later writer merged against
                # shell bases.
                reject_staging_scoped(project_dir, cp)

            if decision == ReviewDecision.REJECT:
                apply_reject_redo(
                    state, cp, feedback=feedback, redo_steps=redo_steps
                )  # acts on the cp snapshot
            clear_checkpoint(state, decision)

            # Genesis-phase escalation: route feedback into the step's
            # corrective-feedback slot. Genesis re-dispatch reads
            # genesis.retry_feedback (genesis.py), NOT chapter_loop's
            # modify_feedback — without this, reviewer feedback on a genesis
            # escalation is a dead wire (canary escalation, 2026-09-28).
            if (
                feedback
                and cp.type == CheckpointType.ESCALATION
                and state.phase == PipelinePhase.GENESIS
            ):
                from shenbi.pipeline.genesis import GENESIS_STEPS

                idx = state.genesis.current_step
                if 0 <= idx < len(GENESIS_STEPS):
                    state.genesis.retry_feedback[GENESIS_STEPS[idx].skill] = feedback

            # GAP-a (fixcheck ch1, 17:17 evidence): the routing above is
            # genesis-gated, so a chapter-phase ESCALATION reject's feedback
            # never reached any re-dispatch prompt (a 1385-char repair
            # instruction was silently dropped while the 17:22-17:33 retries
            # ran blind). Route it into the failing step's corrective slot —
            # step_index still points at the un-completed step, and the redo
            # dispatch injects the slot via _append_feedback_injections.
            if (
                feedback
                and cp.type == CheckpointType.ESCALATION
                and state.phase == PipelinePhase.CHAPTER_LOOP
                and cp.chapter is not None
            ):
                from shenbi.pipeline.chapter_loop import CHAPTER_STEPS

                # Phase3 dead-route fix (adjudication 191 observation): a
                # TRIGGERED-skill failure raises ESCALATION while the loop
                # sits at next-chapter step_index=0 — CHAPTER_STEPS[0] is the
                # deterministic pipeline-volume-align, which never consumes
                # retry_feedback. When last_trigger_failure matches this
                # checkpoint's chapter, the feedback belongs to THAT skill;
                # run_triggered_skills injects it into the re-dispatch.
                trig = state.last_trigger_failure or {}
                if trig.get("chapter") == cp.chapter and trig.get("skill"):
                    from shenbi.pipeline.chapter_loop import accumulate_retry_feedback
                    from shenbi.pipeline.triggers import trigger_feedback_key

                    feedback_key = trigger_feedback_key(
                        cp.chapter, trig["skill"], trig.get("mode") or ""
                    )
                    # enrich=False：人审自由文本逐字透传（G4 模板头会污染裁决
                    # 语义）；族仍入累积史——后续机器败轮以防回退令持存人审约束
                    state.set_retry_feedback(
                        feedback_key,
                        (accumulate_retry_feedback(state, feedback_key, [feedback], enrich=False)),
                    )
                elif cp.failed_skills:
                    from shenbi.pipeline.chapter_loop import (
                        _mark_g4_redispatch,  # pyright: ignore[reportPrivateUsage]
                        accumulate_retry_feedback,
                    )
                    from shenbi.pipeline.state import retry_key

                    # An audit-wave escalation knows which audits failed; the
                    # cursor still points at the wave's first step, so routing
                    # by step_index would hand the feedback to the wrong skill
                    # (and a later dispatch of the failed audit would run
                    # blind). Write it to every failed audit's own key. A
                    # reject is a redo: the audit is redispatched with that
                    # feedback instead of being held out for the chapter.
                    for failed_skill in cp.failed_skills:
                        feedback_key = retry_key(cp.chapter, failed_skill)
                        state.set_retry_feedback(
                            feedback_key,
                            accumulate_retry_feedback(
                                state, feedback_key, [feedback], enrich=False
                            ),
                        )
                        if decision == ReviewDecision.REJECT:
                            _mark_g4_redispatch(state, cp.chapter, failed_skill, "owed")
                else:
                    idx = state.chapter_loop.step_index
                    if 0 <= idx < len(CHAPTER_STEPS):
                        skill = CHAPTER_STEPS[idx].skill
                        # 束5 发现（2026-11-06 裁决 #13）：pipeline- 步源的
                        # escalation（scene-split 熔断），step_index 指向
                        # pipeline- 步——pipeline- 步从不消费 retry_feedback，
                        # 反馈会写进死键、reject 重派（目标是映射的 LLM 步）
                        # 拿不到人审约束。按熔断重派映射落目标技能键（与
                        # chapter_loop scene-split 熔断写点同键）。
                        from shenbi.pipeline.chapter_loop import (
                            ESCALATION_PIPELINE_TARGET,
                            accumulate_retry_feedback,
                        )

                        skill = ESCALATION_PIPELINE_TARGET.get(skill, skill)
                        state.set_retry_feedback(
                            f"ch{cp.chapter}-{skill}",
                            (
                                accumulate_retry_feedback(
                                    state, f"ch{cp.chapter}-{skill}", [feedback], enrich=False
                                )
                            ),
                        )

            # spec #12: the audit wave's escalation resolves three ways, and
            # its structured source + failed audits are what the disposition
            # branches on. A serial step's escalation (source None) never
            # enters this block — its disposition is unchanged.
            if (
                cp.type == CheckpointType.ESCALATION
                and cp.source == AUDIT_WAVE_SOURCE
                and cp.chapter is not None
                and cp.failed_skills
            ):
                from shenbi.pipeline.chapter_loop import _mark_g4_redispatch  # pyright: ignore[reportPrivateUsage]

                if decision == ReviewDecision.APPROVE:
                    # The human took the failing report as it stands: the
                    # audit moves to the accepted phase — the next wave entry
                    # discloses the accepted FAIL, dispatches nothing and
                    # moves the cursor past the wave instead of escalating
                    # the same verdict again.
                    from shenbi.gates.gate_manifest import record_gate_result

                    for failed_skill in cp.failed_skills:
                        _mark_g4_redispatch(state, cp.chapter, failed_skill, "accepted")
                        record_gate_result(
                            project_dir,
                            "chapter_loop",
                            cp.chapter,
                            failed_skill,
                            "G4",
                            {
                                "status": GateStatus.FAIL,
                                "accepted": True,
                                "note": "G4 FAIL 已由人接受",
                            },
                        )
                elif decision == ReviewDecision.MODIFY:
                    # The human edited the reports: mark the audits edited —
                    # the next wave entry judges the report as the human wrote
                    # it, from scratch, and the completion filter dispatches
                    # nothing over it meanwhile, so the manual edit reaches
                    # that judgement no matter what the product judge thinks
                    # of it (spec #12; a bare clear let a re-dispatch replace
                    # an edit the gate never saw).
                    for failed_skill in cp.failed_skills:
                        _mark_g4_redispatch(state, cp.chapter, failed_skill, "edited")

            # G4: On modify, queue re-dispatches for derived truth files
            # (spec section 9.2: truth-sync propagation after human edit).
            if decision == ReviewDecision.MODIFY:
                # Roll back step cursor so resume re-dispatches the skill.
                # #53: at a chapter mismatch the rewind is DEFERRED to the
                # re-dispatch queue (same guard as apply_reject_redo) — the
                # cursor belongs to the chapter the loop sits on.
                rewind_or_defer_chapter_redo(state, cp, feedback)
                if cp.type == CheckpointType.GENESIS_COMPLETE:
                    rollback_genesis_step(state)

                # Store feedback for the next dispatch
                if feedback:
                    state.chapter_loop.modify_feedback = feedback

                queue_re_dispatches(state, cp)

            # I4: Rejecting a book-closure checkpoint transitions back to
            # chapter loop so the human can revise and re-close.
            if decision == ReviewDecision.REJECT and cp.type == CheckpointType.BOOK_CLOSURE:
                from shenbi.pipeline.transitions import (
                    transition_closure_to_chapter_loop,
                )

                transition_closure_to_chapter_loop(state)

            if feedback:
                state.checkpoint_history[-1]["feedback"] = feedback

            _save_state_locked(project_dir, state)
    except FileNotFoundError:
        return CommandResult({"status": CommandStatus.ERROR, "message": "project not found"}, 1)
    except TimeoutError as exc:
        return run_lock_busy(exc)

    log.info(
        "checkpoint_reviewed",
        decision=decision.value,
        checkpoint=state.checkpoint_history[-1]["type"],
    )
    return CommandResult(
        {
            "status": CommandStatus.OK,
            "decision": decision.value,
            "checkpoint_type": state.checkpoint_history[-1]["type"],
        },
        0,
    )


def run_to_checkpoint(project_dir: Path) -> CommandResult:
    """Execute toward the next checkpoint (loop-until-checkpoint).

    Holds the RunLock (single-writer mutual exclusion for the whole run) while
    loading state through the state-lock wrapper and running the orchestration
    loop (genesis / chapter-loop / closure) until a checkpoint is reached or
    the pipeline completes, then persists state and returns the result
    payload. When a checkpoint is already pending, returns ``blocked`` without
    running.
    """
    try:
        with RunLock(project_dir):
            state = _load_state_locked(project_dir)
            if is_at_checkpoint(state):
                return CommandResult(
                    {
                        "status": CommandStatus.BLOCKED,
                        "message": "pending checkpoint requires review",
                        "checkpoint": state.pending_checkpoint.type.value,
                    },
                    1,
                )

            orchestrate_to_checkpoint(state, project_dir)
            _save_state_locked(project_dir, state)
    except FileNotFoundError:
        return CommandResult({"status": CommandStatus.ERROR, "message": "project not found"}, 1)
    except TimeoutError as exc:
        return run_lock_busy(exc)

    return CommandResult(orchestration_result_payload(state))


def resume_pipeline(project_dir: Path) -> CommandResult:
    """Resume after a checkpoint review.

    Handles phase transitions triggered by the last checkpoint decision:
    approve genesis-complete enters the chapter loop, approve book-closure
    completes the pipeline. Then delegates to the orchestration loop.
    """
    try:
        with RunLock(project_dir):
            state = _load_state_locked(project_dir)

            # Self-heal orphaned counters from disk (spec §3.4):
            # retry_budget_consumed, revision_count.
            from shenbi.pipeline.state_heal import heal_state_counters

            heal_state_counters(state, project_dir)

            # Persist healed values immediately so crash-resume sees them.
            _save_state_locked(project_dir, state)

            # Heal emergency shutdown state (spec §3.4): if the pipeline was
            # interrupted by a crash/SIGTERM, the current_step will be marked
            # "EMERGENCY_SHUTDOWN_AT_{skill}". Restore the correct step name
            # from CHAPTER_STEPS so the loop can resume cleanly.
            cl = state.chapter_loop
            if cl.current_step and cl.current_step.startswith("EMERGENCY_SHUTDOWN"):
                from shenbi.pipeline.chapter_loop import CHAPTER_STEPS

                log.warning(
                    "resuming_from_emergency_shutdown",
                    chapter=cl.current_chapter,
                    step=cl.current_step,
                )
                if cl.step_index < len(CHAPTER_STEPS):
                    cl.current_step = CHAPTER_STEPS[cl.step_index].skill
                else:
                    cl.current_step = ""
                _save_state_locked(project_dir, state)

            # Truth-integrity check (spec §3.4): verify truth files exist
            # before resuming, so missing files surface immediately rather than
            # on the first step dispatch. C37 F325 wiring: the returned
            # missing-list was previously ignored — fail fast on it.
            _integrity_missing = verify_truth_integrity(state, project_dir)
            if _integrity_missing:
                log.error("resume_truth_integrity_failed", missing=_integrity_missing)
                return CommandResult(
                    {
                        "status": CommandStatus.ERROR,
                        "message": "truth integrity check failed on resume",
                        "missing": _integrity_missing,
                    },
                    1,
                )

            # 07 号票修复轮（评审 r-20270102-08 M1）：identity 播种的生产入口。
            # init 内的播种通常 no-op（characters/ 通常刚建好为空，角色卡由
            # genesis/import 在 init 之后写出；例外是目标目录已有角色卡而无
            # pipeline-state.json——评审第 2 轮 D）——每次 resume（含
            # genesis→章节循环的过渡轮）在这里幂等补播：缺席实体补齐，
            # settle/backfill/旧版播种产物永不覆盖。
            from shenbi.exceptions import TruthFileParseError
            from shenbi.facts.store import seed_identity_from_cards

            try:
                seed_identity_from_cards(project_dir)
            except (OSError, ValueError, TruthFileParseError) as exc:
                # 损坏/不可读（非法 JSON、非 UTF-8、读不动）的 facts 文件按
                # resume 既有口径结构化报错（与上面不可读 pipeline-state.json
                # 同形），不让 traceback 裸奔。评审第 2 轮 C：捕获面放宽到与
                # G4 读 facts 同一口径（(OSError, ValueError)——覆盖
                # UnicodeDecodeError 与 OSError）；TruthFileParseError 是
                # ShenbiError 族，与两者无继承交集，须单列。
                return CommandResult(
                    {
                        "status": CommandStatus.ERROR,
                        "message": "facts seeding on resume failed: facts file corrupt or unreadable",
                        "detail": str(exc),
                    },
                    1,
                )

            # Detect stale/missing progress.json (no rebuild — spec #37 F630 ruling b).
            from shenbi.pipeline.chapter_loop import _auto_rebuild_progress_if_stale  # pyright: ignore[reportPrivateUsage]

            _auto_rebuild_progress_if_stale(project_dir)

            # C30 R2 (F371): clamp a runaway cursor to the committed-product
            # anchor BEFORE any transition logic keys off it, and migrate
            # old-generation steps_done names (F797).
            from shenbi.pipeline.chapter_loop import (
                _clamp_resume_cursor,  # pyright: ignore[reportPrivateUsage]
                migrate_steps_done,
            )

            cl_state = state.chapter_loop
            before = (cl_state.current_chapter, cl_state.step_index, cl_state.current_step)
            _clamp_resume_cursor(cl_state, project_dir)
            state_dirty = (
                cl_state.current_chapter,
                cl_state.step_index,
                cl_state.current_step,
            ) != before
            for ch_key, cs in list(cl_state.chapter_states.items()):
                migrated, changed = migrate_steps_done(cs.steps_done)
                if changed:
                    log.warning("steps_done_migrated", chapter=ch_key)
                    cs.steps_done = migrated
                    state_dirty = True

            if state.checkpoint_history:
                # C30 F371: consume the transition event instead of guessing
                # from history[-1] — the newest UNCONSUMED approve entry is
                # the one this resume acts on; older ones are already handled.
                # Entries written by pre-C30 versions carry no "consumed"
                # field and are treated as already handled (default True):
                # a one-way, WARN-noted discard — replaying them would
                # double-dispatch snapshot-manage.
                legacy_approves = [
                    e
                    for e in state.checkpoint_history
                    if e.get("decision") == "approve" and "consumed" not in e
                ]
                if legacy_approves:
                    log.warning(
                        "legacy_checkpoint_events_discarded",
                        count=len(legacy_approves),
                    )
                pending_event = next(
                    (
                        e
                        for e in reversed(state.checkpoint_history)
                        if e.get("decision") == "approve" and not e.get("consumed", True)
                    ),
                    None,
                )
                last = pending_event
                if last is not None:
                    last["consumed"] = True
                    state_dirty = True
                if last is not None and last.get("decision") == "approve":
                    cp_type = last.get("type")
                    if cp_type == CheckpointType.GENESIS_COMPLETE.value:
                        from shenbi.pipeline.transitions import (
                            transition_genesis_to_chapter_loop,
                        )

                        transition_genesis_to_chapter_loop(state)
                    elif cp_type == CheckpointType.VOLUME_BOUNDARY.value:
                        # C1: dispatch the deferred volume-boundary snapshot
                        # that was held pending checkpoint clearance (spec
                        # section 6.4: [CHECKPOINT] -> snapshot-manage).
                        from shenbi.pipeline.dispatch_helper import (
                            DispatchContext,
                            dispatch_skill,
                        )

                        # Update total_chapters from the revised volume map
                        # (volume-boundary expansion may change the chapter count).
                        update_total_chapters(project_dir)

                        snap_ch = last.get("chapter")
                        snap_result = dispatch_skill(
                            "shenbi-snapshot-manage",
                            project_dir,
                            f"Volume-boundary snapshot after chapter {snap_ch}.",
                            ctx=DispatchContext(),
                        )
                        if not snap_result.success:
                            log.error(
                                "volume_boundary_snapshot_failed",
                                chapter=snap_ch,
                                rc=snap_result.returncode,
                            )
                            # Keep the event unconsumed so the next resume
                            # retries the snapshot (final-review I2: consuming
                            # here would permanently drop a failed dispatch).
                            last["consumed"] = False
                            state_dirty = False
                        # If this boundary was also the book-closure point,
                        # transition to closure (the step_index guard prevents
                        # the trigger block from re-firing on re-entry).
                        total = read_total_chapters(project_dir)
                        if total > 0 and snap_ch and snap_ch >= total:
                            from shenbi.pipeline.transitions import (
                                transition_chapter_to_closure,
                            )

                            transition_chapter_to_closure(state)
                    # Book-closure approval does NOT complete the pipeline here.
                    # The closure runner paused before step 10 (snapshot-manage);
                    # the checkpoint was already cleared by ``review``, so falling
                    # through to orchestrate_to_checkpoint runs step 10. The
                    # runner then sets closure=COMPLETED and the orchestrator
                    # calls transition_closure_to_completed (spec section 8).

            # Persist clamp/migration/consumption BEFORE the BLOCKED early
            # return, or every resume re-replays them (audit-T2 I3).
            if state_dirty:
                _save_state_locked(project_dir, state)

            if is_at_checkpoint(state):
                return CommandResult(
                    {
                        "status": CommandStatus.BLOCKED,
                        "message": "pending checkpoint requires review",
                        "checkpoint": state.pending_checkpoint.type.value,
                    },
                    1,
                )

            orchestrate_to_checkpoint(state, project_dir)
            _save_state_locked(project_dir, state)
    except FileNotFoundError:
        return CommandResult({"status": CommandStatus.ERROR, "message": "project not found"}, 1)
    except TimeoutError as exc:
        return run_lock_busy(exc)

    return CommandResult(orchestration_result_payload(state))


def list_chapters(project_dir: Path) -> CommandResult:
    """Show per-chapter progress overview as a JSON payload."""
    try:
        with ReadLock(project_dir):
            state = load_state(project_dir)
    except FileNotFoundError:
        return CommandResult({"status": CommandStatus.ERROR, "message": "project not found"}, 1)
    except TimeoutError:
        return _read_lock_timeout()

    chapters = [
        {
            "chapter": int(ch_num_str),
            "status": ch_state.status,
            "resonance_score": ch_state.resonance_score,
            "revision_count": ch_state.revision_count,
        }
        for ch_num_str, ch_state in sorted(
            state.chapter_loop.chapter_states.items(), key=lambda kv: chapter_sort_key(kv[0])
        )
    ]

    return CommandResult(
        {
            "current_chapter": state.chapter_loop.current_chapter,
            "chapters": chapters,
        }
    )


def override_resonance(
    project_dir: str,
    chapter: int,
    overall: int,
    *,
    dims: dict[str, int],
    note: str | None,
) -> str:
    """Spec #106 T3c: mark a chapter's resonance trend row human_overridden."""
    from shenbi.pipeline.resonance_policy import apply_resonance_override

    return apply_resonance_override(project_dir, chapter, overall, dims=dims, note=note)


def backfill_context(project_path: Path, chapter_range: range) -> Iterator[tuple[str, bool]]:
    """Re-run deterministic context assembly for a chapter range.

    These are deterministic Python functions and can be re-executed safely to
    close coverage gaps for already-generated chapters. Uses the real
    assemble_context(project_dir, plan_path) / write_context_file signatures
    (spec §3.1 backfill; curated layer removed by spec #67).
    """
    from shenbi.pipeline.context_assemble import assemble_context, write_context_file

    # spec #37 T605: backfill previously ran entirely outside L1 — concurrent
    # pipeline commands could interleave with per-file context rewrites.
    # Since the hold-scope narrowing (ticket shenbi/shenbi-core-optimization/11)
    # the mutual exclusion is the RunLock; backfill touches no pipeline-state
    # writes, so no state-file lock is taken at all.
    with RunLock(project_path):
        for ch in chapter_range:
            try:
                plan_path = f"plans/chapter-{ch}-plan.md"
                pkg = assemble_context(project_path, plan_path)
                write_context_file(project_path, ch, pkg)  # safe_write inside
                yield f"  Backfilled context for chapter {ch}", False
            except Exception as e:
                yield f"  FAILED chapter {ch}: {e}", True
