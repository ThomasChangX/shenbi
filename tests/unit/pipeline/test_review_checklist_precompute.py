"""Tests for review checklist deterministic precompute (spec #33 T3)."""

from __future__ import annotations

import json
import math
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from shenbi.gates.g4.chapter_drafting import (
    transition_first_fail_count,
    transition_review_budget,
)
from shenbi.gates.shared import word_count_md
from shenbi.pipeline.review_checklist import (
    generate_review_checklist,
    inject_checklist_into_prompt,
)


def _project(tmp_path: Path) -> Path:
    chapters = tmp_path / "chapters"
    chapters.mkdir(exist_ok=True)
    text = Path("tests/fixtures/chapter-2-draft.md")
    if not text.exists():
        text = next(Path("tests/fixtures").glob("chapter-*-draft.md"))
    (chapters / "chapter-2.md").write_text(text.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def test_transition_budget_uses_word_count_md_denominator(tmp_path: Path) -> None:
    _project(tmp_path)
    cl = generate_review_checklist(tmp_path, 2)
    wc = word_count_md(tmp_path / "chapters" / "chapter-2.md")
    from shenbi.gates.g4.chapter_drafting import TRANSITION_CAP_PER_1000

    expected = math.ceil(TRANSITION_CAP_PER_1000 * max(wc, 1) / 1000)
    assert cl.transition_budget == expected


def test_precompute_fields_present(tmp_path: Path) -> None:
    _project(tmp_path)
    cl = generate_review_checklist(tmp_path, 2)
    assert cl.transition_count >= 0
    assert isinstance(cl.ai_marker_hits, dict)
    assert all(v >= 1 for v in cl.ai_marker_hits.values())
    assert cl.paragraph_cv is not None and cl.paragraph_cv >= 0  # real CV, not dead
    assert cl.version == 3  # spec #127 v3 bump: cache stores word_count; counting-caliber changes
    # (word_count_md_text / strip_narrative_body chain / count_transition_words /
    # segment_paragraphs) require a version bump.


def test_cache_version_mismatch_regenerates(tmp_path: Path) -> None:
    _project(tmp_path)
    generate_review_checklist(tmp_path, 2)
    cache = tmp_path / "context" / "review-checklist-2.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    del data["version"]  # simulate old-format cache (no version field)
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # Make the cache mtime NEWER than the source so only the version gate
    # can force regeneration — the actual regression path.
    import os

    src = tmp_path / "chapters" / "chapter-2.md"
    older = src.stat().st_mtime - 100
    os.utime(src, (older, older))
    cl = generate_review_checklist(tmp_path, 2)
    assert cl.version == 3  # spec #127 v3 bump (rule: see test_precompute_fields_present)
    on_disk = json.loads(cache.read_text(encoding="utf-8"))
    assert on_disk.get("version") == 3  # cache rewritten, not loaded stale


def test_injection_json_carries_precompute(tmp_path: Path) -> None:
    _project(tmp_path)
    cl = generate_review_checklist(tmp_path, 2)
    prompt = inject_checklist_into_prompt("PROMPT", cl)
    assert "transition_count" in prompt
    assert "ai_marker_hits" in prompt
    assert "PROMPT" in prompt


def test_transition_budget_derived_from_cap_constant(tmp_path: Path) -> None:
    """Spec #119 T2: budget = ceil(CAP*max(wc,1)/1000), first-failing-count semantics.

    Derived from TRANSITION_CAP_PER_1000 single source (G4 chapter_drafting) --
    the retired absolute threshold max(5, wc//1000) lost sync with the gate's
    density cap after #118 T4. Conservative-by-one at exact-1000 boundaries:
    wc=6000 -> budget 6, tc=6 -> review ERROR while G4 PASSes (density == cap
    does not cross `>`) -- conservative direction: gate-FAIL chapters never
    slip past review.
    """
    chapters = tmp_path / "chapters"
    chapters.mkdir(exist_ok=True)

    for n, chars in [(1, 999), (2, 1000), (3, 4999), (4, 6000), (5, 9000)]:
        (chapters / f"chapter-{n}.md").write_text("字" * chars, encoding="utf-8")
    for n, budget in [(1, 1), (2, 1), (3, 5), (4, 6), (5, 9)]:
        cl = generate_review_checklist(tmp_path, n)
        assert cl.transition_budget == budget


def test_precompute_strips_meta_blocks_before_counting(tmp_path: Path) -> None:
    """Fixcheck ch2: the drafting spec MANDATES that PRE_WRITE_CHECK lists
    the banned words themselves — counting ai_marker_hits / transitions on
    raw content made every spec-compliant chapter self-report 4 hits
    (chapter-2-anti-ai ERROR'd on hits that existed only in the META
    block). The precompute must use the same chapter-body 口径 as
    word_count_md (strip_narrative_body).
    """
    chapters = tmp_path / "chapters"
    chapters.mkdir()
    (chapters / "chapter-2.md").write_text(
        "<!--META-BEGIN-->\n## PRE_WRITE_CHECK\n\n"
        "AI味重点防范: 严避禁用清单（心中暗道/不由得/不禁/眼中闪过一丝等）\n"
        "<!--META-END-->\n\n"
        "# 第二章\n\n正文两段，干净的散文。突然转折自然。\n\n第二段继续。\n",
        encoding="utf-8",
    )
    (tmp_path / "genre-config.json").write_text(
        json.dumps(
            {"fatigue_words": {"forbidden": ["心中暗道", "不由得", "不禁", "眼中闪过一丝"]}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    cl = generate_review_checklist(tmp_path, 2)

    assert cl.ai_marker_hits == {}, cl.ai_marker_hits
    # the prose's own transition word still counts
    assert cl.transition_count == 1, cl.transition_count


def test_wc_zero_budget_is_one(tmp_path: Path) -> None:
    chapters = tmp_path / "chapters"
    chapters.mkdir()
    (chapters / "chapter-1.md").write_text("---\n---\n\n", encoding="utf-8")
    cl = generate_review_checklist(tmp_path, 1)
    assert cl.transition_budget == 1
    assert transition_review_budget(0) == 1
    assert transition_first_fail_count(0) == 1


@given(st.integers(min_value=0, max_value=30000))
def test_review_budget_never_exceeds_gate_first_fail(wc: int) -> None:
    assert transition_review_budget(wc) <= transition_first_fail_count(wc)


def test_warm_cache_recomputes_budget_from_word_count(tmp_path: Path) -> None:
    _project(tmp_path)
    cold = generate_review_checklist(tmp_path, 2)
    cache = tmp_path / "context" / "review-checklist-2.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    assert data["word_count"] == word_count_md(tmp_path / "chapters" / "chapter-2.md")
    assert "transition_budget" not in data
    mtime_before = cache.stat().st_mtime
    warm = generate_review_checklist(tmp_path, 2)
    assert warm.transition_budget == cold.transition_budget
    assert cache.stat().st_mtime == mtime_before  # warm load 不重写缓存


def test_v3_cache_missing_word_count_regenerates(tmp_path: Path) -> None:
    _project(tmp_path)
    generate_review_checklist(tmp_path, 2)
    cache = tmp_path / "context" / "review-checklist-2.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    del data["word_count"]
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    import os

    src = tmp_path / "chapters" / "chapter-2.md"
    older = src.stat().st_mtime - 100
    os.utime(src, (older, older))
    cl = generate_review_checklist(tmp_path, 2)
    on_disk = json.loads(cache.read_text(encoding="utf-8"))
    assert "word_count" in on_disk
    assert "transition_budget" not in on_disk
    wc = word_count_md(src)
    assert cl.word_count == wc
    assert cl.transition_budget == transition_review_budget(wc)


def test_warm_cache_recomputes_budget_with_current_cap(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path)
    generate_review_checklist(tmp_path, 2)
    cache = tmp_path / "context" / "review-checklist-2.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    data["transition_budget"] = 999  # 污染：warm path 若直读缓存即暴露
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    import os

    src = tmp_path / "chapters" / "chapter-2.md"
    older = src.stat().st_mtime - 100
    os.utime(src, (older, older))
    import shenbi.gates.g4.chapter_drafting as cd

    monkeypatch.setattr(cd, "TRANSITION_CAP_PER_1000", 2.0)
    cl = generate_review_checklist(tmp_path, 2)
    wc = word_count_md(src)
    assert cl.transition_budget == cd.transition_review_budget(wc)
    assert cl.transition_budget != 999
