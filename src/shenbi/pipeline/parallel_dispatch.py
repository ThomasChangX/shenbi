"""Parallel review dispatch with rate limiting and retry.

Dispatches multiple reviews in parallel via ThreadPoolExecutor, limited by
a threading.Semaphore to MAX_CONCURRENT_REVIEWS (4). Each review has
exponential backoff retry (up to MAX_RETRIES) with random jitter.
"""

from __future__ import annotations

import re as _re

import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from contextlib import nullcontext
from threading import Semaphore
from typing import TYPE_CHECKING, Any
from collections.abc import Callable

from shenbi.logging import get_logger
from shenbi.pipeline.audit_layer import read_audit_report
from shenbi.pipeline.dispatch_helper import DispatchContext, DispatchResult, dispatch_skill

if TYPE_CHECKING:
    from shenbi.contracts.paths import PathContext
from shenbi.pipeline.write_safety import WriteSafety, classify_skill_write_safety

log = get_logger(__name__)

#: Maximum concurrent review dispatches (API rate limit).
MAX_CONCURRENT_REVIEWS = 4

#: Maximum retry attempts for a failed dispatch.
MAX_RETRIES = 2

#: Base for exponential backoff calculation (seconds).
RETRY_BACKOFF_BASE = 2.0

#: Random jitter range for backoff (seconds, uniform [0, jitter]).
#: Spec §5.3/§2.8: jitter must be same-magnitude as RETRY_BACKOFF_BASE
#: to decorrelate parallel workers (old 1.0 was half the base → near-lockstep).
RETRY_JITTER = 2.0


@dataclass
class ReviewTask:
    """A single review dispatch task.

    Attributes:
        skill: The review skill name (e.g. 'shenbi-review-anti-ai').
        project_dir: Project root directory.
        prompt: The review prompt to dispatch.
        output_path: Primary expected output file path (for tracking).
        output_paths: ALL expected output files, contract-derived. Grouped
            skills write several per-dimension reports (fixcheck ch2: the
            convention single path was a phantom no skill ever writes).
            ``all_output_paths()`` is the accessor every consumer uses.
        shared_context: Optional SharedAuditContext with pre-extracted fields
            (world_rules, character_list, style_profile, pending_hooks) shared
            across all audit calls for a single chapter.
    """

    skill: str
    project_dir: Path
    prompt: str
    output_path: str
    output_paths: list[str] | None = None
    shared_context: Any = None
    #: C33 R4 (F363, spec #47): attempts used (1 = first try). Set by
    #: dispatch_with_retry; aggregated into retry_budget_consumed at wave
    #: completion by the main thread (_charge_wave_retries in chapter_loop).
    attempts: int = 0

    def all_output_paths(self) -> list[str]:
        """Every expected output path (primary + contract extras)."""
        return self.output_paths if self.output_paths else [self.output_path]


def task_path_context(task: ReviewTask) -> PathContext | None:
    """Leader-chapter carrier for review dispatches (regen v3 F8).

    Bundle review prompts say "chapters 3,4" — extract_chapter's singular
    regex derives None and the API route genesis-skips every contract audit
    path. The task's output_path always carries the leader chapter.
    """
    import re as _re

    from shenbi.contracts.paths import PathContext

    m = _re.search(r"chapter-(\d+)", task.output_path or "")
    return PathContext(chapter=int(m.group(1))) if m else None


def dispatch_with_retry(
    task: ReviewTask,
    semaphore: Semaphore | None = None,
    state: Any = None,
) -> DispatchResult:
    """Dispatch a single review with retry on failure.

    Uses exponential backoff with random jitter between retry attempts.
    Catches all exceptions and returns a failed DispatchResult rather than
    crashing the batch.

    Args:
        task: The review task to dispatch.
        semaphore: Semaphore for rate limiting concurrent dispatches;
            None (spec #91 T5) disables rate limiting — serial callers use it.
        state: Optional PipelineState (spec #81 §2 rev4) — threaded to
            dispatch_skill so wave dispatches carry loop_id/feedback_ref;
            review-group is the largest failure family, wave DISPATCH
            without loop_id would recreate the B-1 blind spot there.

    Returns:
        DispatchResult indicating success or failure.
    """
    for attempt in range(MAX_RETRIES + 1):
        task.attempts = attempt + 1
        result: DispatchResult | None = None
        try:
            with nullcontext() if semaphore is None else semaphore:
                log.info(
                    "parallel_dispatch_attempt",
                    skill=task.skill,
                    attempt=attempt + 1,
                    max_retries=MAX_RETRIES,
                )
                result = dispatch_skill(
                    skill=task.skill,
                    project_dir=task.project_dir,
                    prompt=task.prompt,
                    ctx=DispatchContext(
                        shared_context=task.shared_context,
                        path_context=task_path_context(task),
                        state=state,
                    ),
                )
                if result.success:
                    log.info(
                        "parallel_dispatch_success",
                        skill=task.skill,
                        attempt=attempt + 1,
                    )
                    return result
                log.warning(
                    "parallel_dispatch_failed_attempt",
                    skill=task.skill,
                    attempt=attempt + 1,
                    returncode=result.returncode,
                    stderr=result.stderr[:200],
                )
                # C33 R1 classification point ④ (F533, spec #47): deterministic
                # failures (rc=2 write-audit GATE_FAIL etc.) are not retried —
                # retrying a deterministic outcome burns full-price dispatches.
                from shenbi.contracts.enums import FailureClass
                from shenbi.pipeline.dispatch_helper import classify_dispatch_failure

                if (
                    classify_dispatch_failure(returncode=result.returncode, stderr=result.stderr)
                    is not FailureClass.TRANSIENT
                ):
                    log.warning(
                        "parallel_dispatch_deterministic_no_retry",
                        skill=task.skill,
                        returncode=result.returncode,
                    )
                    return result
        except Exception as exc:
            # Canary #16 + probe recurrence '派发前死亡无栈迹': error=str(exc)
            # alone left the death undiagnosable — persist the full stack.
            import traceback as _tb

            stack = _tb.format_exc()
            log.error(
                "parallel_dispatch_exception",
                skill=task.skill,
                attempt=attempt + 1,
                error=str(exc),
                stack=stack[-2000:],
            )
            try:
                from datetime import UTC, datetime

                from shenbi.safe_write import safe_write

                diag = task.project_dir / "diagnostics"
                diag.mkdir(parents=True, exist_ok=True)
                ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
                safe_write(
                    diag / f"worker-death-{task.skill}-{ts}.md",
                    f"<!-- worker exception: {exc} -->\n\n```\n{stack}\n```\n".encode(),
                    allowed_roots=(task.project_dir,),
                )
            except OSError:
                log.error("worker_death_dump_failed", skill=task.skill)
            if attempt >= MAX_RETRIES:
                return DispatchResult(False, -1, "", f"All retries exhausted: {exc}")

        # Backoff before retry (skip after last attempt)
        if attempt < MAX_RETRIES:
            # #18-5 (probe23 ch2): the loop re-sent the IDENTICAL prompt, so
            # the shape guard's pointed teaching stderr never reached the
            # model and all three attempts emitted the same whole-file
            # scaffold (~107k completion tokens, review-summary increment
            # lost). The dispatch layer already designs result.stderr as
            # retry feedback (build_retry_feedback / str(IncrementShapeError))
            # — deliver it into the next attempt's prompt.
            if result is not None and result.stderr and result.stderr[:2000] not in task.prompt:
                task.prompt = (
                    f"{task.prompt}\n\n## CORRECTIVE FEEDBACK (prior attempt rejected, "
                    f"output not landed)\n```\n{result.stderr[:2000]}\n```\n"
                    f"修正上述被拒原因后再输出；不要重复被拒形式。"
                )
            delay = RETRY_BACKOFF_BASE**attempt + random.uniform(0, RETRY_JITTER)
            log.debug(
                "parallel_dispatch_backoff",
                skill=task.skill,
                delay=delay,
                attempt=attempt + 1,
            )
            time.sleep(delay)

    # All retries exhausted with failures (non-exception path)
    return DispatchResult(False, -1, "", f"All {MAX_RETRIES} retries exhausted")


def assert_parallelizable(tasks: list[ReviewTask]) -> None:
    """Verify every task's skill is safe to run concurrently (spec §3.4).

    Raises ValueError listing any task whose skill is not READ_ONLY_AUDIT.
    Called before threads are spawned so a write-shared skill can never
    reach the concurrent path.
    """
    unsafe = [
        f"{t.skill}={classify_skill_write_safety(t.skill).value}"
        for t in tasks
        if classify_skill_write_safety(t.skill) != WriteSafety.READ_ONLY_AUDIT
    ]
    if unsafe:
        raise ValueError(
            "refusing to parallelize non-read-only skills (WRITE_SHARED/"
            f"WRITE_ISOLATED must run serially per spec §3.4): {unsafe}"
        )


def dispatch_reviews_parallel(
    tasks: list[ReviewTask],
    on_task_complete: Callable[[int, DispatchResult], None] | None = None,
    state: Any = None,
) -> list[DispatchResult]:
    """Dispatch multiple reviews in parallel with rate limiting.

    Uses ThreadPoolExecutor for parallelism and a Semaphore to limit
    concurrent API calls to MAX_CONCURRENT_REVIEWS.

    Args:
        tasks: List of ReviewTask objects to dispatch.
        on_task_complete: C30 F377 midpoint save point — invoked from the
            collecting loop as each task finishes, with ``(task_index,
            result)``. Contract: called ONLY for successful results (failed
            tasks are not called back); called from the single collecting
            thread; a raising callback is logged and does not abort the wave.
        state: Optional PipelineState (spec #81 §2 rev4) — threaded through
            to every wave dispatch so review-group DISPATCH events carry
            loop_id/feedback_ref.

    Returns:
        List of DispatchResult objects, one per task (order preserved).
    """
    if not tasks:
        return []
    assert_parallelizable(tasks)  # spec §3.4 — never parallelize write-capable skills

    semaphore = Semaphore(MAX_CONCURRENT_REVIEWS)
    results: dict[int, DispatchResult] = {}

    with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
        future_to_idx = {
            executor.submit(dispatch_with_retry, task, semaphore, state): idx
            for idx, task in enumerate(tasks)
        }
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            try:
                results[idx] = future.result()
            except Exception as exc:
                log.error(
                    "parallel_dispatch_future_error",
                    index=idx,
                    error=str(exc),
                )
                results[idx] = DispatchResult(False, -1, "", str(exc))
            if on_task_complete is not None and results[idx].success:
                try:
                    on_task_complete(idx, results[idx])
                except Exception as cb_exc:
                    log.error(
                        "parallel_wave_callback_failed",
                        index=idx,
                        error=str(cb_exc),
                    )

    return [results[i] for i in range(len(tasks))]


def build_consolidator_sensors() -> tuple[_re.Pattern[str], _re.Pattern[str]]:
    """BLOCKING/CRITICAL sensors for the consolidator (single source).

    audit-S8 I-3: the differential baseline keys off THIS builder, so any
    change to the production sensing is caught by
    ``tests/unit/pipeline/test_severity_swap_differential.py`` (the earlier
    version hand-copied the regex in the generator and pinned nothing).
    """
    from shenbi.contracts.severity import (
        NEGATION_PAYLOAD_TAIL,
        QUOTED_VALUE_TAIL,
        ROUTING_BLOCKING_BRACKET_WORDS,
        ROUTING_CRITICAL_BRACKET_WORDS,
        SEV_ENUM_TAIL,
    )

    blocking_re = _re.compile(
        rf"(?-i:\*\*BLOCKING\*\*)|(?:severity|严重度)\*{{0,2}}\W{{0,6}}BLOCKING\b"
        rf"{SEV_ENUM_TAIL}{QUOTED_VALUE_TAIL}"
        rf"|^\s*-\s*\[(?:{'|'.join(ROUTING_BLOCKING_BRACKET_WORDS)})\]{NEGATION_PAYLOAD_TAIL}",
        _re.IGNORECASE | _re.M,
    )
    critical_re = _re.compile(
        rf"(?-i:\*\*CRITICAL\*\*)|(?:severity|严重度)\*{{0,2}}\W{{0,6}}CRITICAL\b"
        rf"{SEV_ENUM_TAIL}{QUOTED_VALUE_TAIL}"
        rf"|^\s*-\s*\[(?:{'|'.join(ROUTING_CRITICAL_BRACKET_WORDS)})\]{NEGATION_PAYLOAD_TAIL}",
        _re.IGNORECASE | _re.M,
    )
    return blocking_re, critical_re


def consolidate_review_results(
    results: list[DispatchResult],
    chapter: int,
    skills: list[str] | None = None,
    project_dir: Any = None,
    cascade_skipped: list[str] | None = None,
    invalid_reports: list[str] | None = None,
    dispatched_skills: list[str] | None = None,
) -> str:
    """Aggregate review results into a consolidated summary.

    Scans all review outputs for BLOCKING and CRITICAL markers and produces
    a markdown summary with issue counts and details.

    Args:
        results: List of DispatchResult from dispatched reviews.
        chapter: Chapter number being reviewed.
        skills: The wave's roster of skill names. Report files on disk are
            attributed to the skill whose short name is in the file name
            (replaces the anonymous "Review #N" labels); when
            *dispatched_skills* is not given, results are labelled by it too.
        project_dir: Project root — when given, the audits/chapter-N-*.md
            FILES are scanned for severity markers (the actual artifacts;
            stdout is routinely empty). A file that cannot be read as text
            is skipped and named in the summary: its content is unknown, so
            it is neither passed nor failed, and it withholds the clean
            summary sentence like an invalid product does.
        cascade_skipped: Skills skipped by the N-streak cascade this chapter
            (disclosed in the summary).
        invalid_reports: Report files judged invalid (input gap — spec #109
            T4b). Any failure or invalid product forbids the clean-summary
            sentence; the disclosure line names the files explicitly.
        dispatched_skills: Skill names aligned with *results*, one per result
            in order — the skills the wave actually dispatched. A wave
            re-entered with some products complete dispatches fewer tasks
            than its roster lists, so the roster cannot label its results.

    Returns:
        Markdown-formatted consolidation summary.
    """
    skills = skills if skills is not None else []
    labels = dispatched_skills if dispatched_skills is not None else skills
    blocking_lines: list[str] = []
    critical_lines: list[str] = []
    unreadable: list[str] = []

    def _label(i: int) -> str:
        return labels[i] if i < len(labels) else f"Review #{i + 1}"

    for i, result in enumerate(results):
        if not result.success:
            continue
        for line in result.stdout.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            upper = stripped.upper()
            if upper.startswith("BLOCKING"):
                blocking_lines.append(f"- {_label(i)}: {stripped}")
            elif upper.startswith("CRITICAL"):
                critical_lines.append(f"- {_label(i)}: {stripped}")

    # The review artifacts are the audits/chapter-N-*.md FILES — result
    # stdout is routinely empty, and canary's 漏并 7/13 + the probe's
    # vacuous zero-findings both traced to scanning stdout only. Scan the
    # files with the severity regexes (same semantics as the router).
    if project_dir is not None:
        from pathlib import Path as _Path

        audit_dir = _Path(project_dir) / "audits"
        # Fixcheck ch1 (2026-09-29) / probe6 / F-5 / #18-1 语义注记全文见
        # build_consolidator_sensors（audit-S8 I-3：正则构造已上提为模块级
        # builder——差分基线钉的就是这个生产构造）。
        blocking_re, critical_re = build_consolidator_sensors()
        for audit_file in sorted(audit_dir.glob(f"chapter-{chapter}-*.md")):
            content = read_audit_report(audit_file)
            if content is None:
                # Nothing re-dispatches over the file: the warning named it,
                # and the summary names it again, so the reviews are not
                # passed over a report nobody could scan.
                unreadable.append(audit_file.name)
                continue
            hit = None
            if blocking_re.search(content):
                hit = "BLOCKING"
            elif critical_re.search(content):
                hit = "CRITICAL"
            if hit:
                lines_ = content.splitlines()
                idx = next(
                    (j for j, l in enumerate(lines_) if l.strip() and hit in l.upper()),
                    None,
                )
                line = lines_[idx].strip() if idx is not None else audit_file.name
                # finding prose: first non-empty line after the marker that is
                # not itself a severity marker or a heading
                for l in lines_[(idx + 1) if idx is not None else 0 :]:
                    t = l.strip()
                    if t and not t.startswith(("#", "```")) and hit not in t.upper():
                        line = f"{line} — {t}"
                        break
                owner = audit_file.name
                for sk in skills:
                    short = sk.replace("shenbi-review-", "")
                    if short and short in audit_file.name:
                        owner = sk
                        break
                entry = f"- {owner} ({audit_file.name}): {line}"
                (blocking_lines if hit == "BLOCKING" else critical_lines).append(entry)

    failed_count = sum(1 for r in results if not r.success)
    success_count = sum(1 for r in results if r.success)
    invalid_reports = invalid_reports or []

    parts = [
        f"# Chapter {chapter} — Consolidated Review Results",
        "",
        f"- **Reviews executed**: {len(results)}",
        f"- **Successful**: {success_count}",
        f"- **Failed**: {failed_count}",
        f"- **BLOCKING Issues**: {len(blocking_lines)}",
        f"- **CRITICAL Issues**: {len(critical_lines)}",
    ]
    if cascade_skipped:
        parts.append(
            f"- **cascade-skipped** (N-streak heuristic, re-verified every few chapters): "
            f"{', '.join(cascade_skipped)}"
        )
    if invalid_reports:
        # spec #109 T4b: an invalid product is an input gap — it counts as
        # neither pass nor fail and forbids the clean-summary sentence.
        names = ", ".join(Path(p).name for p in invalid_reports)
        parts.append(
            f"- **输入缺口（invalid 产物）**: {len(invalid_reports)} 份（{names}）"
            "——不计通过、不构成净结论，按输入缺口重派"
        )
    if unreadable:
        # The same rule as over an invalid product: an input gap forbids the
        # clean-summary sentence. Unlike an invalid product, no skill owes
        # this file a re-dispatch, so the line promises none.
        parts.append(
            f"- **读不出的报告（unreadable）**: {len(unreadable)} 份（{', '.join(unreadable)}）"
            "——未扫描，不计通过、不构成净结论"
        )
    parts += [
        "",
    ]

    if blocking_lines:
        parts.append("## BLOCKING Issues")
        parts.extend(blocking_lines)
        parts.append("")

    if critical_lines:
        parts.append("## CRITICAL Issues")
        parts.extend(critical_lines)
        parts.append("")

    if (
        not blocking_lines
        and not critical_lines
        and failed_count == 0
        and not invalid_reports
        and not unreadable
    ):
        parts.append("No BLOCKING or CRITICAL issues found across all reviews.")
        parts.append("")

    return "\n".join(parts)
