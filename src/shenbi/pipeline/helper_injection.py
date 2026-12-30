"""Pre-dispatch helper precompute injection (spec #33 T1a).

Deterministic statistics helpers (compute_stats etc.) are wired so the
LLM receives precomputed values instead of recomputing them by hand —
or, on the API dispatch route, instead of receiving a dead ``python -m``
instruction it cannot execute at all.

Injection happens at the ``build_skill_prompt`` seam (same layer as
plan_skeleton / review_checklist injection). Per-skill rollback: list a
skill under the top-level ``helper_injection_disabled`` key in
executor_config.toml to fall back to the pure-prompt path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import structlog

from shenbi.pipeline.dispatch_helper import load_executor_config
from shenbi.skill_utils.chapter_pattern.compute_pattern import (
    CONSECUTIVE_WINDOW,
    check_distribution,
    classify_raw_entropy,
    compute_consecutive,
    compute_entropy,
    compute_normalized_entropy,
)
from shenbi.skill_utils.style_learning.compute_stats import compute_all_stats

log = structlog.get_logger(__name__)

#: Hard cap for the injected JSON block. The block is prepended after the
#: dispatcher's total input budget is applied, so it must guard its own size
#: (spec #33 plan: injected block is NOT covered by _INPUT_MAX_CHARS_TOTAL).
_MAX_BLOCK_CHARS = 8 * 1024

#: Upper bound on chapter files read per dispatch (cost containment, spec risk).
_MAX_CHAPTERS = 10


def _helper_injection_disabled() -> frozenset[str]:
    """Skills opted out of helper injection via executor_config.toml."""
    raw = load_executor_config().get("helper_injection_disabled", [])
    if isinstance(raw, list):
        return frozenset(str(item) for item in raw)
    log.warning("helper_injection_disabled_malformed", value=raw)
    return frozenset()


def _chapter_number(path: Path) -> int:
    match = re.search(r"chapter-(\d+)", path.name)
    return int(match.group(1)) if match else 0


def _is_pre_revision_backup(path: Path) -> bool:
    return path.name.endswith("-pre-rev.md")


def _style_stats_block(project_dir: Path) -> str | None:
    chapter_files = sorted((project_dir / "chapters").glob("chapter-*.md"), key=_chapter_number)
    chapter_files = [p for p in chapter_files if not _is_pre_revision_backup(p)]
    if not chapter_files:
        log.info("helper_injection_no_chapters", skill="shenbi-style-learning")
        return None
    window = chapter_files[-_MAX_CHAPTERS:]
    texts = {p.name: p.read_text(encoding="utf-8") for p in window}
    stats: dict[str, Any] = compute_all_stats(texts)
    block = (
        "## Helper Precompute (style stats, deterministic)\n\n"
        "```json\n" + json.dumps(stats, ensure_ascii=False, indent=2) + "\n```\n\n"
        f"以上统计已由框架预计算（compute_all_stats，窗口=最近 {len(window)} 章），"
        "直接引用，不要重算。\n\n"
    )
    if len(block) > _MAX_BLOCK_CHARS:
        # Truncating mid-JSON would leave a malformed block; skip entirely.
        log.warning(
            "helper_block_skipped_oversize",
            skill="shenbi-style-learning",
            size=len(block),
            limit=_MAX_BLOCK_CHARS,
        )
        return None
    return block


def inject_helper_precompute(skill: str, project_dir: Path, user_prompt: str) -> str:
    """Prepend a deterministic helper precompute block for ``skill``.

    Returns ``user_prompt`` unchanged when the skill has no wired helper,
    has no data, or is opted out via executor_config.toml.
    """
    if skill in _helper_injection_disabled():
        return user_prompt
    if skill == "shenbi-style-learning":
        block = _style_stats_block(project_dir)
        if block is not None:
            return block + user_prompt
    if skill == "shenbi-chapter-pattern":
        block = _pattern_history_block(project_dir)
        if block is not None:
            return block + user_prompt
    return user_prompt


# ---------------------------------------------------------------------------
# chapter-pattern structured accumulation (spec #33 T1a-2)
# ---------------------------------------------------------------------------

_PATTERN_TRUTH_FILE = "chapter_patterns.md"

#: Stem of the classification input the skill writes under ``context/``, one
#: file per dispatch chapter: ``<stem><N>.json``.
PATTERN_INPUT_STEM = "chapter-pattern-input-"


def is_classification_payload(payload: object) -> bool:
    """Whether *payload* is a classification :func:`accumulate_pattern_classification`
    can write: a non-empty list with one object per classified chapter, each
    carrying a non-blank ``pattern`` (``num`` is optional and defaults to the
    chapter).

    The payload is JSON decoded at run time, so it can be anything the skill
    wrote. This is the one shape rule for both sides: the accumulation
    refuses what it cannot turn into truth rows, and the audit wave's
    completion judge asks the same question to send a dispatch whose input
    came out in another shape back to the skill. A "list of objects" alone
    would let an empty list or an entry without a pattern through — nothing
    the accumulation can write, yet judged complete and never re-dispatched;
    a blank pattern would be written as an empty cell the pattern history
    then reads back as a pattern of its own.
    """
    if not isinstance(payload, list) or not payload:
        return False
    return all(
        isinstance(entry, dict)
        and isinstance(entry.get("pattern"), str)
        and entry["pattern"].strip()
        for entry in payload
    )


def accumulate_pattern_classification(
    project_dir: Path, chapter: int, payload: list[dict[str, Any]]
) -> None:
    """Append one chapter's pattern classification as a keyed truth row.

    Called after the shenbi-chapter-pattern dispatch (audit_layer boundary
    wave) once the skill's classification input JSON is on disk. Rows are
    ``| {N} | {pattern} |`` keyed on the chapter column; repeated runs for
    the same chapter dedup onto one row via insert_markdown_row semantics.

    A payload outside :func:`is_classification_payload` is logged and left
    alone: the dispatch's product is what is wrong, and this runs in the
    wave's close, where a raise would cut the close short on every
    re-entry. Inside it every entry carries its pattern, so every entry
    becomes a row.
    """
    from shenbi.pipeline.truth_io import write_truth_file

    if not is_classification_payload(payload):
        log.warning(
            "pattern_classification_payload_malformed",
            chapter=chapter,
            payload_type=type(payload).__name__,
        )
        return
    for entry in payload:
        num = entry.get("num", chapter)
        write_truth_file(
            project_dir,
            _PATTERN_TRUTH_FILE,
            f"| {num} | {entry['pattern']} |",
            mode="insert_markdown_row",
            key_field="chapter",
        )


def _read_pattern_history(project_dir: Path) -> list[str]:
    truth = project_dir / "truth" / _PATTERN_TRUTH_FILE
    try:
        lines = truth.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        log.warning("pattern_history_read_failed", error=str(exc))
        return []
    patterns: list[str] = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].isdigit():
            patterns.append(cells[1])
    return patterns


def _pattern_history_block(project_dir: Path) -> str | None:
    patterns = _read_pattern_history(project_dir)
    if not patterns:
        log.info("pattern_history_empty", skill="shenbi-chapter-pattern")
        return None
    consecutive = compute_consecutive(patterns, window=CONSECUTIVE_WINDOW)
    recent_patterns = patterns[-CONSECUTIVE_WINDOW:]
    entropy, entropy_detail = compute_entropy(recent_patterns)
    normalized_entropy, _ = compute_normalized_entropy(recent_patterns)
    # Rate the raw entropy with the skill contract's raw-scale table; the
    # normalized table in compute_pattern is for the CLI's unit-scale values.
    entropy_rating, entropy_rating_desc = classify_raw_entropy(entropy)
    # Keep the block small: only nonzero entropy-detail rows travel.
    nonzero_detail = [row for row in entropy_detail if row.get("count")]
    analytics: dict[str, Any] = {
        "consecutive": consecutive,
        "entropy": round(entropy, 4),
        "entropy_window": len(recent_patterns),
        "entropy_rating": entropy_rating,
        "entropy_rating_description": entropy_rating_desc,
        "entropy_rating_scale": "raw_shannon",
        "entropy_normalized": normalized_entropy,
        "entropy_detail": nonzero_detail,
        "distribution_check": check_distribution(patterns, 6),
        "window": recent_patterns,
    }
    block = (
        "## Helper Precompute (chapter pattern history, deterministic)\n\n"
        "```json\n" + json.dumps(analytics, ensure_ascii=False, indent=2) + "\n```\n\n"
        "以上历史模式分析已由框架预计算（compute_pattern 确定性半），直接引用，不要重算。"
        f"其中 consecutive、entropy（原始香农熵）、entropy 评级与 window 均取最近 {CONSECUTIVE_WINDOW} 章，"
        "entropy_rating 使用技能契约的原始香农熵阈值表（见 entropy_rating_scale）。\n\n"
    )
    if len(block) > _MAX_BLOCK_CHARS:
        log.warning(
            "helper_block_skipped_oversize",
            skill="shenbi-chapter-pattern",
            size=len(block),
            limit=_MAX_BLOCK_CHARS,
        )
        return None
    return block
