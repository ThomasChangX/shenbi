#!/usr/bin/env python3
"""compute_stats.py — Deterministic style statistics for shenbi-style-learning.

Reads chapter files and outputs JSON statistics. Zero LLM, zero randomness.
Usage: python3 compute_stats.py <chapter_dir_or_files...> [--output stats.json]
"""

import json
import math
import re
import sys

import structlog
from collections import Counter
from pathlib import Path
from shenbi.gates.shared import (  # 单源别名（z11 F1301 扩展，spec #71）
    META_BLOCK_RE,
    QUOTE_PAIR as QUOTE_PAIR,  # noqa: PLC0414  # explicit re-export（basedpyright 契约），保既有 import 方
    count_similes,
    strip_narrative_body,
)
from shenbi.safe_write import safe_write
from shenbi.text.cjk import segment_sentences as segment_sentences  # noqa: PLC0414  # explicit re-export（保 test_compute_stats 面）
from shenbi.text.cjk import (
    TTR_EXCLUDED_CHARS,
    count_punctuation as cjk_count_punctuation,
    dialogue_char_ratio,
)
from typing import Any

SENT_ENDS = re.compile(r"[。！？；\n]")
CONNECTIVES = {
    "时间": ["然后", "接着", "之后", "忽然", "突然", "此时", "随后", "立刻", "马上"],
    "转折": ["但是", "然而", "不过", "可是", "却", "但", "只是", "偏偏"],
    "因果": ["因为", "所以", "因此", "既然", "于是", "从而", "因而"],
    "顺序": ["首先", "其次", "最后", "终于", "接着", "然后", "接下来"],
    "让步": ["虽然", "尽管", "固然", "即便", "哪怕"],
    "条件": ["如果", "只要", "只有", "除非", "否则"],
}
AI_MARKERS = [
    "似乎",
    "仿佛",
    "不由得",
    "缓缓地",
    "微微",
    "不禁",
    "淡淡的",
    "嘴角微扬",
    "瞳孔微缩",
    "不是…而是",
]
#: Bounded matcher for the AI-style 不是…而是 construction; the public output
#: key stays the literal placeholder "不是…而是".
_NOT_BUT_RE = re.compile(r"不是[^。！？\n]{1,30}而是")
#: Minimum sentence length for the exact-equal-length parallelism rule.
PARALLELISM_MIN_SENTENCE_LEN = 8
TRANSITION_WORDS = ["然而", "不过", "此时", "突然", "终于", "于是", "与此同时", "与此同时"]


def segment_paragraphs(text: str) -> list[dict[str, Any]]:
    """Segment text into paragraphs by double-newline (blank line) boundaries."""
    raw = re.split(r"\n\s*\n", text)
    paragraphs: list[dict[str, Any]] = []
    for p in raw:
        p = p.strip()
        if not p:
            continue
        char_count = len(p.replace("\n", "").replace(" ", ""))
        sent_count = len([s for s in SENT_ENDS.finditer(p)])
        if char_count > 0:
            paragraphs.append({"text": p, "chars": char_count, "sentences": max(sent_count, 1)})
    return paragraphs


def _linear_percentile(values: list[int], p: float) -> float:
    """Linear-interpolation percentile (rank = (n - 1) * p)."""
    n = len(values)
    if n == 1:
        return float(values[0])
    rank = (n - 1) * p
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(values[lo])
    return float(values[lo] + (rank - lo) * (values[hi] - values[lo]))


def compute_percentiles(values: list[int]) -> dict[str, float]:
    """Compute P25, P50, P75, P95 with linear interpolation.

    Linear interpolation keeps P25 <= P50 <= P75 <= P95 for every n >= 2 and
    makes P50 the same value as the median.
    """
    if not values:
        return {"P25": 0.0, "P50": 0.0, "P75": 0.0, "P95": 0.0}
    ordered = sorted(values)
    return {
        "P25": round(_linear_percentile(ordered, 0.25), 4),
        "P50": round(_linear_percentile(ordered, 0.50), 4),
        "P75": round(_linear_percentile(ordered, 0.75), 4),
        "P95": round(_linear_percentile(ordered, 0.95), 4),
    }


def compute_sentence_stats(sentences: list[tuple[str, int]]) -> dict[str, Any]:
    """Compute sentence length statistics."""
    if not sentences:
        return {}
    lengths = sorted([s[1] for s in sentences])
    n = len(lengths)
    mean = sum(lengths) / n
    variance = sum((x - mean) ** 2 for x in lengths) / n
    std = variance**0.5
    cv = std / mean if mean > 0 else 0
    percentiles = compute_percentiles(lengths)
    median = percentiles["P50"]
    hist = {"1-10": 0, "11-20": 0, "21-30": 0, "31-50": 0, "51-80": 0, "81+": 0}
    for l in lengths:
        if l <= 10:
            hist["1-10"] += 1
        elif l <= 20:
            hist["11-20"] += 1
        elif l <= 30:
            hist["21-30"] += 1
        elif l <= 50:
            hist["31-50"] += 1
        elif l <= 80:
            hist["51-80"] += 1
        else:
            hist["81+"] += 1
    ge35 = sum(1 for l in lengths if l >= 35)
    return {
        "count": n,
        "mean": round(mean, 1),
        "median": median,
        "std": round(std, 1),
        "cv": round(cv, 3),
        **percentiles,
        "histogram": hist,
        "ge35_ratio": round(ge35 / n, 4),
    }


def compute_paragraph_stats(paragraphs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute paragraph length statistics."""
    if not paragraphs:
        return {}
    sent_lens = sorted([p["sentences"] for p in paragraphs])
    char_lens = sorted([p["chars"] for p in paragraphs])
    n = len(paragraphs)
    sent_mean = sum(sent_lens) / n
    char_mean = sum(char_lens) / n
    sent_variance = sum((x - sent_mean) ** 2 for x in sent_lens) / n
    char_variance = sum((x - char_mean) ** 2 for x in char_lens) / n
    return {
        "count": n,
        "sentences_per_paragraph": {
            "mean": round(sent_mean, 1),
            "std": round(sent_variance**0.5, 1),
        },
        "chars_per_paragraph": {
            "mean": round(char_mean, 1),
            "std": round(char_variance**0.5, 1),
        },
    }


def compute_ttr(text: str) -> dict[str, Any]:
    """Compute Type-Token Ratio at character level for Chinese text."""
    chars = [c for c in text if c.strip() and c not in TTR_EXCLUDED_CHARS]
    if not chars:
        return {
            "global_ttr": 0,
            "content_ttr": 0,
            "sliding_ttr_mean": 0,
            "sliding_ttr_std": 0,
            "total_chars": 0,
        }
    unique = len(set(chars))
    total = len(chars)
    global_ttr = round(unique / total, 4) if total > 0 else 0
    window = 1000
    step = 500
    window_ttrs: list[float] = []
    for start in range(0, total - window + 1, step):
        w_chars = chars[start : start + window]
        w_unique = len(set(w_chars))
        w_ttr = w_unique / window if window > 0 else 0
        window_ttrs.append(round(w_ttr, 4))
    if window_ttrs:
        mean_ttr = sum(window_ttrs) / len(window_ttrs)
        var_ttr = sum((x - mean_ttr) ** 2 for x in window_ttrs) / len(window_ttrs)
        sliding = {"mean": round(mean_ttr, 4), "std": round(var_ttr**0.5, 4)}
    else:
        sliding = {"mean": global_ttr, "std": 0}
    function_chars = set(
        "的了是就在也和着地得过都会可以能没被把让对从到向与而因所以然则之其以此或但若虽非更很太只个些还又要去来说"
    )
    content_chars = [c for c in chars if c not in function_chars]
    content_ttr = round(len(set(content_chars)) / len(content_chars), 4) if content_chars else 0
    return {
        "global_ttr": global_ttr,
        "content_ttr": content_ttr,
        "sliding_ttr_mean": sliding["mean"],
        "sliding_ttr_std": sliding["std"],
        "total_chars": total,
    }


def compute_ngrams(
    text: str, n: int = 2, min_count: int = 5, max_results: int = 30
) -> list[tuple[str, int]]:
    """Extract character-level n-grams from Chinese text."""
    cleaned = [c for c in text if c.strip()]
    ngrams: Counter[str] = Counter()
    for i in range(len(cleaned) - n + 1):
        gram = "".join(cleaned[i : i + n])
        ngrams[gram] += 1
    results = [(gram, count) for gram, count in ngrams.items() if count >= min_count]
    results.sort(key=lambda x: -x[1])
    return results[:max_results]


def compute_punctuation(text: str) -> dict[str, dict[str, float]]:
    """Compute punctuation density per 1000 characters.

    F609: counting source is shenbi.text.cjk.count_punctuation (single source).
    Bucket semantics inherited from cjk: 感叹号 includes half-width !, 破折号/
    省略号 count whole tokens (no double counting), 引号 counts PAIRS (spec #32).
    Output contract unchanged: {name: {count, per_1000}}.
    """
    total_chars = len(text.replace("\n", "").replace(" ", ""))
    if total_chars == 0:
        return {}
    densities: dict[str, dict[str, float]] = {}
    for name, count in cjk_count_punctuation(text).items():
        per_1k = round(count * 1000 / total_chars, 1)
        densities[name] = {"count": count, "per_1000": per_1k}
    return densities


def compute_connectives(text: str) -> dict[str, dict[str, dict[str, float]]]:
    """Compute connective density per 1000 characters."""
    total_chars = len(text.replace("\n", "").replace(" ", ""))
    if total_chars == 0:
        return {}
    results: dict[str, dict[str, dict[str, float]]] = {}
    for category, words in CONNECTIVES.items():
        cat_results: dict[str, dict[str, float]] = {}
        for word in words:
            count = text.count(word)
            if count > 0:
                per_1k = round(count * 1000 / total_chars, 1)
                cat_results[word] = {"count": count, "per_1000": per_1k}
        if cat_results:
            results[category] = cat_results
    return results


def detect_rhetoric(text: str) -> dict[str, int]:
    """Rule-based detection of rhetorical patterns."""
    results: dict[str, int] = {}
    sentences = segment_sentences(text)
    # F656: compare full sentence lengths — [:20] truncation made any three
    # long sentences read as "parallel".
    sent_lens = [s[1] for s in sentences]
    parallelism_count = 0
    for i in range(len(sent_lens) - 2):
        la, lb, lc = sent_lens[i], sent_lens[i + 1], sent_lens[i + 2]
        if la >= PARALLELISM_MIN_SENTENCE_LEN and la == lb == lc:
            parallelism_count += 1
    results["排比"] = parallelism_count
    shewen = len(re.findall(r"(为何|为什么|怎么|怎样|如何)[^？]{0,15}？", text))
    results["设问"] = shewen
    fanwen = len(re.findall(r"(难道|岂|怎能|怎会|莫非)[^？]{0,15}？", text))
    results["反问"] = fanwen
    # F652: longest-first with position-interval consumption — a repeated
    # phrase counts once; shorter n-grams whose occurrences fall inside an
    # already-counted longer phrase's intervals are skipped.
    repetition = 0
    consumed: list[tuple[int, int]] = []

    def uncovered(positions: list[int]) -> list[int]:
        return [p for p in positions if not any(start <= p < end for start, end in consumed)]

    for phrase_len in (5, 4, 3):
        phrases: dict[str, list[int]] = {}
        for i in range(len(text) - phrase_len + 1):
            phrases.setdefault(text[i : i + phrase_len], []).append(i)
        for positions in phrases.values():
            remaining = uncovered(positions)
            if len(remaining) < 3:
                continue
            if not any(remaining[j + 1] - remaining[j] < 100 for j in range(len(remaining) - 1)):
                continue
            repetition += 1
            # extend margins by phrase_len-1 on both sides so junction n-grams
            # spanning repeat boundaries (same or shorter tier) are shielded too
            margin = phrase_len - 1
            consumed.extend((p - margin, p + phrase_len + margin) for p in remaining)
    results["反复"] = repetition
    return results


def count_ai_markers(text: str) -> dict[str, int]:
    """Count AI-typical markers."""
    results: dict[str, int] = {}
    for marker in AI_MARKERS:
        if marker == "不是…而是":
            count = len(_NOT_BUT_RE.findall(text))
        else:
            count = text.count(marker)
        if count > 0:
            results[marker] = count
    return results


def count_transition_words(text: str) -> dict[str, Any]:
    """Count transition words and compare against chapter word count."""
    total_chars = len(text.replace("\n", "").replace(" ", ""))
    results: dict[str, int] = {}
    for word in TRANSITION_WORDS:
        count = text.count(word)
        if count > 0:
            results[word] = count
    total = sum(results.values())
    density_per_3000 = round(total * 3000 / total_chars, 1) if total_chars > 0 else 0
    return {
        "words": results,
        "total_transitions": total,
        "density_per_3000_chars": density_per_3000,
    }


def read_chapters(paths: list[str]) -> dict[str, str]:
    """Read all chapter files from paths (files or directories)."""
    log = structlog.get_logger(__name__)
    texts: dict[str, str] = {}
    for p in paths:
        pp = Path(p)
        if pp.is_dir():
            for md_file in sorted(pp.glob("*.md")):
                try:
                    texts[md_file.name] = md_file.read_text(encoding="utf-8")
                except Exception as e:  # noqa: BLE001 (C13 allowlist: intentional broad catch, structured handling per spec #39 T5)
                    # F610 (spec #39 T4): unreadable chapter disclosed, not skipped silently.
                    log.warning("chapter_read_failed", path=str(md_file), error=repr(e))
        elif pp.is_file():
            try:
                texts[pp.name] = pp.read_text(encoding="utf-8")
            except Exception as e:  # noqa: BLE001 (C13 allowlist: intentional broad catch, structured handling per spec #39 T5)
                log.warning("chapter_read_failed", path=str(pp), error=repr(e))
    return texts


def compute_all_stats(texts: dict[str, str]) -> dict[str, Any]:
    """Run all statistical analyses on the given texts."""
    combined_raw = "\n\n".join(texts.values())
    # F634: META blocks are bookkeeping, not prose — strip before any stat.
    # spec #71: the simile block consumes the RAW combined text (count_similes
    # strips PRE/POST bare-H2 sections + META wrappers + quotes internally);
    # per_chapter strips with strip_narrative_body for the same reason —
    # real fixtures are mostly bare-H2 form and self-check lines must not
    # pollute §10's per-chapter surge data base.
    combined = META_BLOCK_RE.sub("", combined_raw)
    per_chapter: dict[str, dict[str, Any]] = {}
    for fname, raw in texts.items():
        ch = strip_narrative_body(raw)
        ch_sents = segment_sentences(ch)
        lens = [c for _, c in ch_sents]
        ch_total = len(ch.replace("\n", "").replace(" ", ""))
        per_chapter[fname] = {
            "total_chars": ch_total,
            "mean_sentence_len": round(sum(lens) / len(lens), 1) if lens else 0.0,
            "ttr": compute_ttr(ch)["global_ttr"],
            "dialogue_ratio": round(dialogue_char_ratio(ch), 4),
            "ge35_ratio": (round(sum(1 for l in lens if l >= 35) / len(lens), 4) if lens else 0.0),
        }
    total_chars = len(combined.replace("\n", "").replace(" ", ""))
    sentences = segment_sentences(combined)
    paragraphs = segment_paragraphs(combined)
    return {
        "sample": {
            "file_count": len(texts),
            "files": sorted(texts.keys()),
            "total_chars": total_chars,
        },
        "sentence_length": compute_sentence_stats(sentences),
        "paragraph_length": compute_paragraph_stats(paragraphs),
        "ttr": compute_ttr(combined),
        "bigrams": [
            {"gram": g, "count": c}
            for g, c in compute_ngrams(combined, n=2, min_count=50, max_results=20)
        ],
        "trigrams": [
            {"gram": g, "count": c}
            for g, c in compute_ngrams(combined, n=3, min_count=20, max_results=20)
        ],
        "4grams": [
            {"gram": g, "count": c}
            for g, c in compute_ngrams(combined, n=4, min_count=10, max_results=20)
        ],
        "punctuation": compute_punctuation(combined),
        "connectives": compute_connectives(combined),
        "rhetoric": detect_rhetoric(combined),
        "ai_markers": count_ai_markers(combined),
        "transition_density": count_transition_words(combined),
        "simile": count_similes(combined_raw),
        "per_chapter": per_chapter,
    }


def main() -> None:
    if len(sys.argv) < 2:
        sys.stdout.write(
            "Usage: compute_stats.py <chapter_dir_or_files...> [--output stats.json]\n"
        )
        sys.stdout.write("  Outputs JSON to stdout if no --output specified.\n")
        sys.exit(1)
    args = sys.argv[1:]
    output_path = None
    if "--output" in args:
        idx = args.index("--output")
        output_path = args[idx + 1]
        args = args[:idx] + args[idx + 2 :]
    paths = args
    if not paths:
        sys.stderr.write("Error: no input files specified\n")
        sys.exit(1)
    texts = read_chapters(paths)
    if not texts:
        sys.stderr.write("Error: no readable files found\n")
        sys.exit(1)
    stats = compute_all_stats(texts)
    result = json.dumps(stats, indent=2, ensure_ascii=False)
    if output_path:
        safe_write(Path(output_path), result)
        sys.stdout.write(f"Stats written to {output_path}\n")
    else:
        sys.stdout.write(result + "\n")


if __name__ == "__main__":
    main()
