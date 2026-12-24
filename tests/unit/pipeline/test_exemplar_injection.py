"""Spec #95 T5: exemplar chapter injection (prev passed chapter, META-stripped)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from shenbi.pipeline.chapter_loop import (
    _append_feedback_injections,
    _strip_meta_from_exemplar,
)
from shenbi.pipeline.state import PipelineState


def _state() -> PipelineState:
    return PipelineState()


def test_meta_block_stripped() -> None:
    text = "```META\nchapter_role: 推进/转折\n```\n# 第8章\n\n正文。"
    out = _strip_meta_from_exemplar(text)
    assert "META" not in out and "推进/转折" not in out
    assert "# 第8章" in out and "正文。" in out


def test_no_meta_passthrough() -> None:
    assert _strip_meta_from_exemplar("# 第8章\n正文。") == "# 第8章\n正文。"


def test_prev_passed_chapter_injected_for_drafting(tmp_path: Path) -> None:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-8.md").write_text(
        "```META\nchapter_role: 高潮\n```\n\n# 第8章\n\n上一通过章正文。",
        encoding="utf-8",
    )
    out = _append_feedback_injections(
        "基础 prompt", _state(), 9, "shenbi-chapter-drafting", tmp_path
    )
    assert "EXEMPLAR CHAPTER" in out
    assert "<exemplar_chapter>" in out
    assert "上一通过章正文。" in out
    assert "chapter_role" not in out  # META 剥离（R1 再教学面）


#: 生产形的章文件：YAML frontmatter、首尾两个 META 块（各包一节自检）、三行 H1。
PRODUCTION_FORM_CHAPTER = (
    "---\nprovenance: real-output\nsource: novel-x/chapters/chapter-8.md\n---\n"
    "<!--META-BEGIN-->\n## PRE_WRITE_CHECK\n\n- 本章核心任务: 上一章的任务\n<!--META-END-->\n"
    "\n# Chapter 8:\n\n# 第8章\n# 夜行\n\n上一通过章正文。\n"
    "\n<!--META-BEGIN-->\n## POST_WRITE_SELF_CHECK\n\n- [ ] 转折词密度: 0\n<!--META-END-->\n"
)


def _exemplar_text(prompt: str) -> str:
    return prompt.split("<exemplar_chapter>\n", 1)[1].split("\n</exemplar_chapter>", 1)[0]


def test_production_form_stripped_to_narrative_body() -> None:
    assert _strip_meta_from_exemplar(PRODUCTION_FORM_CHAPTER) == "# 夜行\n\n上一通过章正文。"


def test_orphan_meta_marker_line_stripped() -> None:
    # 裸 PRE 节 + 孤立的 META-END 行（真实章里出现过）：成对 META 块的正则够不着它
    text = "## PRE_WRITE_CHECK\n\n- x\n<!--META-END-->\n\n# 第8章\n# 夜行\n\n正文。"
    assert _strip_meta_from_exemplar(text) == "# 夜行\n\n正文。"


def test_injected_exemplar_is_narrative_body_only(tmp_path: Path) -> None:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-8.md").write_text(PRODUCTION_FORM_CHAPTER, encoding="utf-8")
    out = _append_feedback_injections(
        "基础 prompt", _state(), 9, "shenbi-chapter-drafting", tmp_path
    )
    exemplar = _exemplar_text(out)
    assert "META" not in exemplar
    assert "PRE_WRITE_CHECK" not in exemplar and "POST_WRITE_SELF_CHECK" not in exemplar
    assert not exemplar.startswith("---") and "provenance: real-output" not in exemplar
    assert len(re.findall(r"^# ", exemplar, re.M)) <= 1  # H1 标题行至多一条
    assert "上一通过章正文。" in exemplar  # 正文保留


#: 带场景标记和非 META 围栏的章：两处标记行、一处信件围栏、生产形 META 块、
#: YAML frontmatter、两行 H1。
SCENE_MARKED_CHAPTER = (
    "---\nprovenance: real-output\n---\n"
    "<!--META-BEGIN-->\n## PRE_WRITE_CHECK\n\n- 本章核心任务: 上一章的任务\n<!--META-END-->\n"
    "\n# Chapter 8:\n\n# 夜行\n"
    "\n<!--SCENE-->\n上一章第一场景。\n"
    "\n```letter\n致那罕：\n账已清。\n```\n"
    "\n<!--SCENE-->\n上一章第二场景。\n"
    "\n<!--META-BEGIN-->\n## POST_WRITE_SELF_CHECK\n\n- [ ] 转折词密度: 0\n<!--META-END-->\n"
)


def test_scene_markers_and_other_fenced_blocks_stay_in_place() -> None:
    out = _strip_meta_from_exemplar(SCENE_MARKED_CHAPTER)
    kept = [ln for ln in out.split("\n") if ln.strip()]
    assert kept.count("<!--SCENE-->") == 2  # 标记行都还在
    fence = kept.index("```letter")
    assert kept[fence : fence + 4] == ["```letter", "致那罕：", "账已清。", "```"]  # 那处围栏还在
    first_marker = kept.index("<!--SCENE-->")
    assert first_marker < fence < kept.index("<!--SCENE-->", fence + 1)  # 相对位置不变
    assert "META" not in out and "provenance: real-output" not in out
    assert sum(ln.startswith("# ") for ln in kept) <= 1  # H1 标题行至多一条


@pytest.mark.parametrize("closing", ["```\n", ""])
def test_h1_inside_kept_fence_is_not_a_title(closing: str) -> None:
    # 两行 H1 之后的围栏里有一行 `# 不是标题`：它不是标题，也不被抹；围栏没闭合时一样
    text = (
        "# Chapter 8:\n\n# 夜行\n\n上一章正文。\n"
        f"\n```markdown\n# 不是标题\n围栏里的示例\n{closing}"
    )
    out = _strip_meta_from_exemplar(text)
    before_fence, _, fence = out.partition("```markdown")
    assert [ln for ln in before_fence.split("\n") if ln.startswith("# ")] == ["# 夜行"]
    assert fence.rstrip("\n") == "\n# 不是标题\n围栏里的示例" + ("\n```" if closing else "")
    assert out.startswith("# 夜行\n")


def test_first_chapter_skips_injection(tmp_path: Path) -> None:
    out = _append_feedback_injections(
        "基础 prompt", _state(), 1, "shenbi-chapter-drafting", tmp_path
    )
    assert "EXEMPLAR CHAPTER" not in out


def test_non_drafting_skill_skips(tmp_path: Path) -> None:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-8.md").write_text("# 第8章\n正文。", encoding="utf-8")
    out = _append_feedback_injections("基础 prompt", _state(), 9, "shenbi-state-settling", tmp_path)
    assert "EXEMPLAR CHAPTER" not in out
