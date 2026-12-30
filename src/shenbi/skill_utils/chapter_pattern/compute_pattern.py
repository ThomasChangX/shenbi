#!/usr/bin/env python3
"""compute_pattern.py — Deterministic pattern analytics for shenbi-chapter-pattern.

Takes a JSON list of chapter pattern classifications (from LLM judgment) and
computes entropy, distribution coverage, consecutive runs, and monotony.
All computation is deterministic.

Usage:
  echo '[{"num":1,"pattern":"引入"},...]' | python3 compute_pattern.py
  python3 compute_pattern.py patterns.json
"""

import json
import math

import sys

from shenbi.logging import get_logger

log = get_logger(__name__)
from typing import Any
from collections import Counter, defaultdict
from pathlib import Path


PATTERNS = [
    "引入",
    "升级",
    "转折",
    "揭示",
    "决战",
    "沉淀",
    "日常",
    "训练",
    "探索",
    "阴谋",
    "逃亡",
    "回忆",
    "总结",
]

MAX_CONSECUTIVE = {
    "决战": 2,
    "转折": 2,
    "升级": 4,
    "日常": 3,
    "训练": 3,
}
DEFAULT_MAX_CONSECUTIVE = 3

DISTRIBUTION_MIN = {5: 3, 10: 5, 20: 8, 30: 10}

#: Trailing chapter window for consecutive-run alerts so an early run stops
#: warning forever once enough newer chapters have accumulated.
CONSECUTIVE_WINDOW = 20

#: Thresholds on the normalized entropy scale [0.0, 1.0] (see
#: compute_normalized_entropy). These apply only to normalized values, never
#: to the raw Shannon entropy from compute_entropy. Entries are checked in
#: order with a strict greater-than comparison.
ENTROPY_THRESHOLDS = [
    (0.8, "优秀", "模式分布高度多样"),
    (0.6, "健康", "分布合理"),
    (0.4, "轻度单调", "开始出现模式集中"),
    (0.2, "中度单调", "模式明显集中"),
    (0.0, "严重单调", "几乎单一模式"),
]

#: Thresholds on the raw Shannon entropy scale documented by the
#: shenbi-chapter-pattern skill contract (the 「熵评级阈值」 table). These
#: apply to the raw ``H`` returned by compute_entropy and are what the Helper
#: Precompute block reports for its ``entropy`` key; they are not
#: interchangeable with ENTROPY_THRESHOLDS. Entries are checked in order with
#: a strict greater-than comparison.
RAW_ENTROPY_THRESHOLDS = [
    (2.5, "优秀", "模式分布高度多样"),
    (2.0, "健康", "分布合理"),
    (1.5, "轻度单调", "开始出现模式集中"),
    (1.0, "中度单调", "模式明显集中"),
    (0.0, "严重单调", "几乎单一模式"),
]


def compute_consecutive(patterns: list[str], window: int | None = None) -> dict[str, int]:
    """Compute longest consecutive runs per pattern and overall.

    ``window`` restricts the analysis to the trailing ``window`` labels; by
    default the whole history is inspected.
    """
    if window is not None and window > 0:
        patterns = patterns[-window:]
    runs = defaultdict(list)
    current_pattern = None
    current_len = 0
    for p in patterns:
        if p == current_pattern:
            current_len += 1
        else:
            if current_pattern:
                runs[current_pattern].append(current_len)
            current_pattern = p
            current_len = 1
    if current_pattern:
        runs[current_pattern].append(current_len)
    result: dict[str, int] = {}
    # F667: report every pattern present in the input, not just vocab entries —
    # out-of-vocab labels (e.g. 未分类) must not silently vanish.
    for pattern in sorted(set(patterns)):
        if runs[pattern]:  # falsy labels never enter the run loop
            result[pattern] = max(runs[pattern])
    return result


def compute_entropy(patterns: list[str]) -> tuple[float, list[dict[str, Any]]]:
    """Compute Shannon entropy H = -Σ(p_i × log₂(p_i)).

    F647 (spec #32): the sum runs over ALL labels present in the input (the
    Counter as a whole) so the numerator and the denominator ``n`` stay
    consistent — out-of-vocab labels previously dropped out of the sum and
    systematically deflated the entropy. Vocab entries absent from the input
    are still emitted as zero rows to keep the output grid stable.
    """
    n = len(patterns)
    if n == 0:
        return 0.0, []
    counter = Counter(patterns)
    terms: list[dict[str, Any]] = []
    entropy = 0.0
    for pattern, count in counter.items():
        p = count / n
        term = -p * math.log2(p)
        terms.append(
            {
                "pattern": pattern,
                "count": count,
                "frequency": round(p, 4),
                "p_log2p": round(term, 4),
            }
        )
        entropy += term
    for pattern in PATTERNS:
        if pattern not in counter:
            terms.append({"pattern": pattern, "count": 0, "frequency": 0, "p_log2p": 0})
    terms.sort(key=lambda x: x["count"], reverse=True)
    return round(entropy, 4), terms


def compute_normalized_entropy(
    patterns: list[str], vocab_size: int | None = None
) -> tuple[float, list[dict[str, Any]]]:
    """Compute Shannon entropy normalized to the [0.0, 1.0] scale.

    Divides raw entropy by ``log2(min(w, vocab_size))`` where ``w`` is the
    number of observations. ``vocab_size`` defaults to the union of the
    pattern vocabulary and any out-of-vocabulary labels present in the input;
    the ratio is clamped to [0.0, 1.0] so an OOV label such as ``未分类``
    cannot exceed the scale. A non-positive denominator returns 0.0.
    """
    raw_entropy, terms = compute_entropy(patterns)
    n = len(patterns)
    if vocab_size is None:
        vocab_size = len(set(PATTERNS) | set(patterns))
    if n == 0 or vocab_size <= 0:
        return 0.0, terms
    denom = math.log2(min(n, vocab_size))
    if denom <= 0:
        return 0.0, terms
    normalized = max(0.0, min(1.0, raw_entropy / denom))
    return round(normalized, 4), terms


def classify_entropy(h: float) -> tuple[str, str]:
    """Classify a normalized entropy value in [0.0, 1.0]."""
    for threshold, label, desc in ENTROPY_THRESHOLDS:
        if h > threshold:
            return label, desc
    return "严重单调", "几乎单一模式"


def classify_raw_entropy(h: float) -> tuple[str, str]:
    """Classify a raw Shannon entropy value (contract's raw-scale table)."""
    for threshold, label, desc in RAW_ENTROPY_THRESHOLDS:
        if h > threshold:
            return label, desc
    return "严重单调", "几乎单一模式"


def check_distribution(patterns: list[str], recent_n: int) -> dict[str, Any] | None:
    """Check if recent-N distribution meets minimum pattern coverage."""
    if len(patterns) < recent_n:
        return None
    recent = patterns[-recent_n:]
    unique = len(set(recent))
    required: int = DISTRIBUTION_MIN.get(recent_n) or (recent_n // 2)
    return {
        "window": recent_n,
        "unique_patterns": unique,
        "required": required,
        "pass": unique >= required,
    }


def check_consecutive_warnings(consecutive: dict[str, int]) -> list[dict[str, Any]]:
    """Check consecutive runs against thresholds."""
    warnings: list[dict[str, Any]] = []
    for pattern, max_run in consecutive.items():
        threshold = MAX_CONSECUTIVE.get(pattern, DEFAULT_MAX_CONSECUTIVE)
        if max_run > threshold:
            warnings.append(
                {"pattern": pattern, "max_run": max_run, "threshold": threshold, "level": "high"}
            )
        elif max_run == threshold:
            warnings.append(
                {"pattern": pattern, "max_run": max_run, "threshold": threshold, "level": "med"}
            )
    return warnings


def compute_transition_matrix(patterns: list[str]) -> list[dict[str, Any]]:
    """Build pattern transition matrix."""
    matrix: defaultdict[str, defaultdict[str, int]] = defaultdict(lambda: defaultdict(int))
    for i in range(len(patterns) - 1):
        matrix[patterns[i]][patterns[i + 1]] += 1
    rows: list[dict[str, Any]] = []
    # F667: superset of vocab + input patterns so out-of-vocab labels keep
    # their transition rows while the vocab grid stays stable.
    all_patterns = sorted(set(PATTERNS) | set(patterns))
    for p1 in all_patterns:
        row: dict[str, Any] = {"from": p1, "to": {}}
        for p2 in all_patterns:
            inner = matrix.get(p1)
            count = inner.get(p2, 0) if inner else 0
            row["to"][p2] = count
        rows.append(row)
    return rows


def extract_patterns(chapters: list[Any]) -> list[str]:
    """Extract per-chapter pattern labels, skipping non-dict entries (F621, spec #38)."""
    patterns: list[str] = []
    for c in chapters:
        if not isinstance(c, dict):
            log.warning("chapter_entry_not_dict", entry=repr(c)[:80])
            continue
        patterns.append(str(c.get("pattern", c.get("主模式", "未分类"))))
    return patterns


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] == "-":
        data = json.load(sys.stdin)
    else:
        data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if isinstance(data, list):
        chapters = data
    else:
        chapters = data.get("chapters", data.get("data", []))
    patterns = extract_patterns(chapters)
    n = len(patterns)
    # Compute all analytics
    consecutive = compute_consecutive(patterns, window=CONSECUTIVE_WINDOW)
    entropy_vals: dict[int | str, Any] = {}
    entropy_terms = {}
    for w in [5, 10, 20, 30]:
        if n >= w:
            h, terms = compute_normalized_entropy(patterns[-w:])
            raw_h, _ = compute_entropy(patterns[-w:])
            label, desc = classify_entropy(h)
            entropy_vals[f"window_{w}"] = {
                "chapters": f"{chapters[-w].get('num', '?')}-{chapters[-1].get('num', '?')}"
                if chapters
                else "?",
                "entropy": h,
                "raw_entropy": raw_h,
                "rating": label,
                "description": desc,
            }
            entropy_terms[f"window_{w}"] = terms
    distribution: dict[int | str, Any] = {}
    for w in [5, 10, 20, 30]:
        if n >= w:
            distribution[f"window_{w}"] = check_distribution(patterns, w)
    consecutive_warnings = check_consecutive_warnings(consecutive)
    pattern_counts = Counter(patterns)
    result = {
        "sample": {"chapters": n},
        "pattern_distribution": [
            {
                "pattern": p,
                "count": pattern_counts.get(p, 0),
                "ratio": round(pattern_counts.get(p, 0) / n, 3) if n > 0 else 0,
            }
            for p in PATTERNS
        ],
        "max_consecutive": [{"pattern": p, "max_run": consecutive[p]} for p in consecutive],
        "consecutive_warnings": consecutive_warnings,
        "entropy": entropy_vals,
        "entropy_terms": entropy_terms,
        "distribution_coverage": distribution,
        "transition_matrix": compute_transition_matrix(patterns),
    }
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
