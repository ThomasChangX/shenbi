"""Tests for context assembly with Route A/B/C + dedup + CLI (wave2 task3).

Spec: docs/superpowers/specs/archive/2026-07-01-novel-pipeline-design.md §7.1-7.4.
Integrates Route A (entity index), Route B (embedding search), Route C
(fixed rule routing) with deterministic reranking and content-hash dedup.
"""

from __future__ import annotations

import builtins
import io
import os
from pathlib import Path
from typing import Any

import pytest

from shenbi.pipeline.context_assemble import (
    BUDGET_BY_ROLE,
    DEFAULT_BUDGET,
    TOKEN_FACTOR,
    ContextPackage,
    ContextSection,
    _load_volume_context,
    assemble_context,
    rerank_results,
    write_context_file,
)


@pytest.fixture
def project_with_plan(tmp_path: Path) -> Path:
    """A minimal project with a chapter plan, truth files, and a character."""
    p = tmp_path / "project"
    (p / "plans").mkdir(parents=True)
    (p / "plans" / "chapter-1-plan.md").write_text(
        "## 1. 当前任务\nchapter_role: 推进/转折\nHero finds sword.\n",
        encoding="utf-8",
    )
    (p / "truth").mkdir()
    (p / "truth" / "book_spine.md").write_text("# Spine\nCore.", encoding="utf-8")
    (p / "truth" / "audit_drift.md").write_text(
        "---\ndrift_items: []\n---\n# Drift", encoding="utf-8"
    )
    (p / "style").mkdir()
    (p / "style" / "style_profile.md").write_text("# Style\nVoice.", encoding="utf-8")
    (p / "characters").mkdir()
    (p / "characters" / "protagonist.md").write_text(
        "---\nname: Hero\n---\n# Hero\nBrave.", encoding="utf-8"
    )
    return p


class TestConstants:
    def test_budget_by_role_values(self):
        # spec #95 T1 (r1.5/r1.6): 单值键自 CHAPTER_ROLE_VALUES 派生（三档位），旧斜杠键为兼容别名
        assert BUDGET_BY_ROLE["高潮"] == 18000
        assert BUDGET_BY_ROLE["兑现"] == 18000
        assert BUDGET_BY_ROLE["推进"] == 12000
        assert BUDGET_BY_ROLE["转折"] == 12000
        assert BUDGET_BY_ROLE["过渡"] == 8000
        assert BUDGET_BY_ROLE["铺垫"] == 8000

    def test_budget_by_role_legacy_slash_aliases(self):
        # r1.6: 预算消费方读已提交 live plan——升级时点中断续跑/回工窗口携旧斜杠 plan
        # 重入 step 3，别名防静默跌回 DEFAULT（束4 后可清）
        assert BUDGET_BY_ROLE["高潮/兑现"] == 18000
        assert BUDGET_BY_ROLE["推进/转折"] == 12000
        assert BUDGET_BY_ROLE["过渡/铺垫"] == 8000

    def test_default_budget_is_progression(self):
        assert DEFAULT_BUDGET == 12000

    def test_token_factor_is_1_5(self):
        assert TOKEN_FACTOR == 1.5


class TestRerank:
    def test_sorts_by_weight_descending(self):
        entries = [
            {"source": "route-c:spine", "weight": 0.6, "text": "c content", "id": "c1"},
            {"source": "route-a:hero", "weight": 1.0, "text": "a content", "id": "a1"},
        ]
        ranked = rerank_results(entries)
        assert ranked[0]["weight"] == 1.0
        assert ranked[1]["weight"] == 0.6

    def test_content_hash_dedup(self):
        """Same text from different routes should dedup by content hash."""
        entries = [
            {"source": "route-a:hero", "weight": 1.0, "text": "same content", "id": "a1"},
            {"source": "route-c:hero", "weight": 0.6, "text": "same content", "id": "c1"},
        ]
        ranked = rerank_results(entries)
        assert len(ranked) == 1
        assert ranked[0]["weight"] == 1.0

    def test_different_text_not_deduped(self):
        entries = [
            {"source": "route-a:hero", "weight": 1.0, "text": "content A", "id": "a1"},
            {"source": "route-b:b1", "weight": 0.8, "text": "content B", "id": "b1"},
        ]
        ranked = rerank_results(entries)
        assert len(ranked) == 2

    def test_empty_entries_returns_empty(self):
        assert rerank_results([]) == []

    def test_stable_sort_keeps_insertion_order_for_equal_weights(self):
        entries = [
            {"source": "route-c:a", "weight": 0.6, "text": "a", "id": "a"},
            {"source": "route-c:b", "weight": 0.6, "text": "b", "id": "b"},
        ]
        ranked = rerank_results(entries)
        assert ranked[0]["id"] == "a"
        assert ranked[1]["id"] == "b"


class TestAssembleContext:
    def test_produces_package(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        assert pkg.chapter_role == "推进/转折"
        assert len(pkg.sections) > 0

    def test_route_a_finds_character(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        sources = [s.source for s in pkg.sections]
        assert any("route-a" in s for s in sources)

    def test_unparseable_character_card_does_not_stop_assembly(self, tmp_path: Path):
        """A card whose frontmatter is not valid YAML is skipped. The other
        cards still reach Route A and nothing is raised.
        """
        p = tmp_path / "project"
        (p / "plans").mkdir(parents=True)
        (p / "plans" / "chapter-1-plan.md").write_text(
            "chapter_role: 推进/转折\nHero finds sword.\n", encoding="utf-8"
        )
        (p / "characters").mkdir()
        (p / "characters" / "broken.md").write_text(
            "---\nname: 角: 色\n---\n# Broken", encoding="utf-8"
        )
        (p / "characters" / "protagonist.md").write_text(
            "---\nname: Hero\n---\n# Hero\nBrave.", encoding="utf-8"
        )
        pkg = assemble_context(p, "plans/chapter-1-plan.md")
        assert "route-a:Hero" in [s.source for s in pkg.sections]

    def test_route_c_loads_fixed_context(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        sources = [s.source for s in pkg.sections]
        assert any("route-c" in s for s in sources)

    def test_token_estimate_uses_1_5x(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        for s in pkg.sections:
            assert s.estimated_tokens == int(len(s.text) * 1.5)

    def test_total_tokens_within_budget(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        assert pkg.total_tokens <= 12000

    def test_high_climax_budget(self, tmp_path: Path):
        # spec #95 T1: 正向形态=单值 plan（gate 锚尾判定后）；预算档位命中派生单值键
        p = tmp_path / "project"
        (p / "plans").mkdir(parents=True)
        (p / "plans" / "chapter-1-plan.md").write_text(
            "chapter_role: 高潮\nHero fights dragon.\n", encoding="utf-8"
        )
        (p / "characters").mkdir()
        (p / "characters" / "protagonist.md").write_text(
            "---\nname: Hero\n---\n# Hero\nBrave.", encoding="utf-8"
        )
        pkg = assemble_context(p, "plans/chapter-1-plan.md")
        assert pkg.chapter_role == "高潮"
        assert pkg.total_tokens <= 18000

    def test_legacy_slash_plan_keeps_tier_budget(self, tmp_path: Path):
        # r1.6 兼容别名：旧斜杠 plan（中断续跑/回工窗口）仍命中档位预算，不跌 DEFAULT
        p = tmp_path / "project"
        (p / "plans").mkdir(parents=True)
        (p / "plans" / "chapter-1-plan.md").write_text(
            "chapter_role: 高潮/兑现\nHero fights dragon.\n", encoding="utf-8"
        )
        (p / "characters").mkdir()
        (p / "characters" / "protagonist.md").write_text(
            "---\nname: Hero\n---\n# Hero\nBrave.", encoding="utf-8"
        )
        pkg = assemble_context(p, "plans/chapter-1-plan.md")
        assert pkg.chapter_role == "高潮/兑现"
        assert BUDGET_BY_ROLE[pkg.chapter_role] == 18000  # audit-T3 M1: 档位命中实证
        assert pkg.total_tokens <= 18000

    def test_unknown_role_uses_default_budget(self, tmp_path: Path):
        p = tmp_path / "project"
        (p / "plans").mkdir(parents=True)
        (p / "plans" / "chapter-1-plan.md").write_text(
            "chapter_role: 未知角色\nSome text.\n", encoding="utf-8"
        )
        pkg = assemble_context(p, "plans/chapter-1-plan.md")
        assert pkg.chapter_role == "未知角色"
        assert pkg.total_tokens <= DEFAULT_BUDGET

    def test_missing_role_uses_default_budget(self, tmp_path: Path):
        p = tmp_path / "project"
        (p / "plans").mkdir(parents=True)
        (p / "plans" / "chapter-1-plan.md").write_text(
            "Just a plan with no role.\n", encoding="utf-8"
        )
        pkg = assemble_context(p, "plans/chapter-1-plan.md")
        assert pkg.chapter_role is None
        assert pkg.total_tokens <= DEFAULT_BUDGET

    def test_route_b_degraded_flag_when_model_unavailable(self, project_with_plan):
        from shenbi.pipeline.truth_embed import is_embed_available

        if is_embed_available():
            pytest.skip("sentence_transformers installed; degradation path not testable")
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        assert pkg.route_b_degraded is True


class TestWriteContextFile:
    def test_write_creates_file(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        out = write_context_file(project_with_plan, 1, pkg)
        assert out.exists()

    def test_write_correct_path(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        out = write_context_file(project_with_plan, 1, pkg)
        assert out == project_with_plan / "context" / "chapter-1-context.md"

    def test_write_contains_content(self, project_with_plan):
        pkg = assemble_context(project_with_plan, "plans/chapter-1-plan.md")
        out = write_context_file(project_with_plan, 1, pkg)
        content = out.read_text(encoding="utf-8")
        assert "route" in content or "Spine" in content


class TestContextPackageMarkdown:
    def test_to_markdown_has_sections(self):
        pkg = ContextPackage(
            chapter_role="推进/转折",
            sections=[
                ContextSection(source="route-c:spine", priority=0.6, text="# Spine\nCore."),
            ],
        )
        md = pkg.to_markdown()
        assert "route-c:spine" in md
        assert "# Spine\nCore." in md

    def test_empty_package_markdown(self):
        pkg = ContextPackage()
        assert pkg.to_markdown() == ""


class TestRouteBIntegration:
    def test_route_b_search_works_with_stored_embeddings(self, tmp_path: Path):
        """Route B should search against stored embeddings without error.

        Stores a known embedding, then verifies assemble_context runs cleanly.
        Whether Route B activates depends on model availability; routes A+C
        must work regardless.
        """
        import struct

        p = tmp_path / "project"
        (p / "plans").mkdir(parents=True)
        (p / "plans" / "chapter-1-plan.md").write_text(
            "chapter_role: 推进/转折\nHero finds sword.\n", encoding="utf-8"
        )
        (p / "characters").mkdir()
        (p / "characters" / "protagonist.md").write_text(
            "---\nname: Hero\n---\n# Hero\nBrave.", encoding="utf-8"
        )

        from shenbi.pipeline.truth_embed import EmbeddingStore

        store = EmbeddingStore(p / "truth-embeddings.db")
        vec = struct.pack("3f", 1.0, 0.0, 0.0)
        store.upsert(
            "chunk-sword",
            "truth/chapter_summaries.md",
            "chapter_summary",
            1,
            '["Hero"]',
            "Hero finds a magic sword in the cave.",
            vec,
        )
        store.close()

        pkg = assemble_context(p, "plans/chapter-1-plan.md")
        assert len(pkg.sections) > 0


# ---------------------------------------------------------------------------
# Volume map context injection (Plan 10, Task 1)
# ---------------------------------------------------------------------------


@pytest.fixture
def project_with_volume_map(tmp_path: Path) -> Path:
    outline_dir = tmp_path / "outline"
    outline_dir.mkdir()
    volume_map = outline_dir / "volume_map.md"
    # CN row shapes (2026-08-15, spec #6 R6): node rows `| 第N章 |`, bridge
    # tables `| # | content | kind | 第N卷 | 第A章 | status |`; volume headers
    # `## 第N卷：{name}`; Objective colon OUTSIDE bold.
    volume_map.write_text("""# Volume Map

## 第一卷：Awakening（第1-15章）
**Objective**: Introduce protagonist Lin Feng and establish the cultivation world

**章节范围**: 第1章 - 第15章

### Key Results
#### KR1: Foundation Building

### 章节节点
| Ch | Role | Content |
|----|------|---------|
| 第1章 | opening | Lin Feng awakens in a mysterious cave with no memory |
| 第2章 | progression | First encounter with cultivation elder Chen Weimin |

## 第二卷：Rising Storm（第16-35章）
**Objective**: Expand the world, introduce political factions

**章节范围**: 第16章 - 第35章

### 跨卷桥接
| # | 钩子内容 | 类型 | 带入卷 | 预期激活章 | 当前状态 |
|---|---------|------|--------|----------|---------|
| 1 | Brahmi inscription metal fragment | 物品 | 第2卷 | 第26章 | 已种植 |
| 2 | Spirit beast egg prophecy | 事件 | 第2卷 | 第28章 | 已种植 |
""")
    return tmp_path


def test_load_volume_context_returns_current_volume_info(project_with_volume_map: Path):
    result = _load_volume_context(project_with_volume_map, chapter=3)
    assert "第一卷" in result
    assert "Awakening" in result
    assert "Lin Feng" in result


def test_load_volume_context_includes_chapter_node(project_with_volume_map: Path):
    result = _load_volume_context(project_with_volume_map, chapter=1)
    assert "Lin Feng awakens" in result
    assert "opening" in result.lower()


def test_load_volume_context_returns_bridge_info_when_near_activation(
    project_with_volume_map: Path,
):
    result = _load_volume_context(project_with_volume_map, chapter=25)
    assert "Brahmi inscription" in result
    assert "第2卷 桥接" in result


def test_load_volume_context_returns_empty_for_missing_volume_map(tmp_path: Path):
    result = _load_volume_context(tmp_path, chapter=5)
    assert result == ""


def test_load_volume_context_returns_empty_for_chapter_out_of_range(project_with_volume_map: Path):
    result = _load_volume_context(project_with_volume_map, chapter=200)
    assert result == ""


def test_load_volume_context_quote_motif_line_without_objective(tmp_path: Path) -> None:
    """Spec #71 T4: explicit quote/motif line extraction.

    Built WITHOUT an Objective line: the Objective regex's wide capture
    happens to carry header rows when an Objective exists (incidental), so
    only the explicit branch can surface the line here.
    """
    from shenbi.pipeline._shared import load_volume_context

    proj = tmp_path / "proj"
    (proj / "outline").mkdir(parents=True)
    (proj / "outline" / "volume_map.md").write_text(
        "## 第一卷：测试（第1-5章）\n\n"
        "**金句、母题物象与梗位**: [金句出场点｜灯-残焰母题每卷变奏｜卷末彩蛋]\n\n"
        "### Key Results\n#### KR1: 奠基\n\n- **章节范围**: 第1章 - 第3章\n\n"
        "### 章节节点\n| Ch | Role | Content |\n|----|------|---------|\n"
        "| 第1章 | opening | 灯下初醒 |\n",
        encoding="utf-8",
    )
    ctx = load_volume_context(proj, 1)
    assert "金句、母题物象与梗位" in ctx
    assert "灯-残焰母题" in ctx


def test_load_volume_context_quote_motif_line_deduplicated(
    project_with_volume_map: Path,
) -> None:
    """Objective present: the line rides along in the Objective capture —
    the explicit branch must not append it a second time.
    """
    from shenbi.pipeline._shared import load_volume_context

    vm = project_with_volume_map / "outline" / "volume_map.md"
    vm_text = vm.read_text(encoding="utf-8")
    if "金句、母题物象与梗位" not in vm_text:
        vm.write_text(
            vm_text.replace(
                "### Key Results",
                "**金句、母题物象与梗位**: [金句出场点｜灯-残焰母题每卷变奏｜卷末彩蛋]\n\n### Key Results",
                1,
            ),
            encoding="utf-8",
        )
    ctx = load_volume_context(project_with_volume_map, 1)
    assert ctx.count("金句、母题物象与梗位") == 1


def test_load_volume_context_old_volume_map_unchanged(
    project_with_volume_map: Path,
) -> None:
    """旧卷纲（无该行）零破坏——行缺失时不追加空段。"""
    from shenbi.pipeline._shared import load_volume_context

    vm = project_with_volume_map / "outline" / "volume_map.md"
    if "金句、母题物象与梗位" in vm.read_text(encoding="utf-8"):
        pytest.skip("fixture already carries the line")
    ctx = load_volume_context(project_with_volume_map, 1)
    assert ctx  # 既有六分支输出不受影响
    assert "金句、母题物象与梗位" not in ctx


class TestIndexReuse:
    """assemble_context reuses the built Route A index while no input file changed."""

    @staticmethod
    def _project(p: Path) -> Path:
        (p / "plans").mkdir(parents=True)
        (p / "plans" / "chapter-1-plan.md").write_text(
            "chapter_role: 推进\nHero finds sword. R1 R2.\n", encoding="utf-8"
        )
        (p / "characters").mkdir()
        (p / "characters" / "protagonist.md").write_text(
            "---\nname: Hero\n---\n# Hero\n", encoding="utf-8"
        )
        (p / "truth").mkdir()
        (p / "truth" / "pending_hooks.md").write_text(
            "---\nhooks:\n  - id: H01\n    content: sword\n---\n", encoding="utf-8"
        )
        (p / "world").mkdir()
        (p / "world" / "rules.md").write_text("## R1: Magic exists\n", encoding="utf-8")
        (p / "chapters").mkdir()
        for n in (1, 2, 3):
            (p / "chapters" / f"chapter-{n}.md").write_text(
                f"# 第{n}章 · 标题{n}\n正文。\n", encoding="utf-8"
            )
        return p

    @staticmethod
    def _index_inputs(p: Path) -> list[Path]:
        return [
            p / "characters" / "protagonist.md",
            p / "truth" / "pending_hooks.md",
            p / "world" / "rules.md",
        ]

    def _count_index_reads(self, monkeypatch: pytest.MonkeyPatch, p: Path) -> dict[str, int]:
        inputs = set(self._index_inputs(p))
        reads: dict[str, int] = {i.name: 0 for i in inputs}
        real_read = Path.read_text

        def counting_read(self: Path, *a: object, **k: object) -> str:
            if self in inputs:
                reads[self.name] += 1
            return real_read(self, *a, **k)  # type: ignore[arg-type]

        monkeypatch.setattr(Path, "read_text", counting_read)
        return reads

    def test_second_assembly_does_not_reread_the_index_inputs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        p = self._project(tmp_path / "project")
        reads = self._count_index_reads(monkeypatch, p)

        first = assemble_context(p, "plans/chapter-1-plan.md")
        after_first = dict(reads)
        second = assemble_context(p, "plans/chapter-1-plan.md")

        assert reads == after_first, "unchanged inputs must not be re-read for the index"
        assert [s.source for s in second.sections] == [s.source for s in first.sections]
        assert "route-a:Hero" in [s.source for s in second.sections]

    @staticmethod
    def _count_chapter_opens(monkeypatch: pytest.MonkeyPatch, p: Path) -> dict[str, int]:
        """Count the file objects opened under ``<p>/chapters``, whatever the read style."""
        chapters = p / "chapters"
        opened: dict[str, int] = {}
        real_open = io.open

        def counting_open(file: Any, *a: Any, **k: Any) -> Any:
            if isinstance(file, (str, os.PathLike)) and Path(file).is_relative_to(chapters):
                name = Path(file).name
                opened[name] = opened.get(name, 0) + 1
            return real_open(file, *a, **k)

        monkeypatch.setattr(io, "open", counting_open)
        monkeypatch.setattr(builtins, "open", counting_open)
        return opened

    def test_second_assembly_opens_no_chapter_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The second assemble_context opens no chapter file.

        Chapter files are not index inputs, so the first call opens none
        either; the second call, served from the reused index, inherits that.
        The count is taken at ``io.open``: ``read_text`` and ``open().read()``
        both show up.
        """
        p = self._project(tmp_path / "project")
        opened = self._count_chapter_opens(monkeypatch, p)

        assemble_context(p, "plans/chapter-1-plan.md")
        after_first = dict(opened)
        assemble_context(p, "plans/chapter-1-plan.md")

        assert after_first == {}, after_first
        assert opened == after_first, opened

    def test_changed_input_file_rebuilds_the_index(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        p = self._project(tmp_path / "project")
        reads = self._count_index_reads(monkeypatch, p)
        before = assemble_context(p, "plans/chapter-1-plan.md")
        assert "route-a:R2" not in [s.source for s in before.sections]

        rules = p / "world" / "rules.md"
        rules.write_text("## R1: Magic exists\n## R2: Dragons\n", encoding="utf-8")
        st = rules.stat()
        os.utime(rules, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        after = assemble_context(p, "plans/chapter-1-plan.md")

        assert "route-a:R2" in [s.source for s in after.sections]
        assert reads["rules.md"] == 2

    def test_added_character_card_rebuilds_the_index(self, tmp_path: Path) -> None:
        p = self._project(tmp_path / "project")
        (p / "plans" / "chapter-1-plan.md").write_text(
            "chapter_role: 推进\nHero and Villain meet. R1.\n", encoding="utf-8"
        )
        before = assemble_context(p, "plans/chapter-1-plan.md")

        (p / "characters" / "antagonist.md").write_text(
            "---\nname: Villain\n---\n# Villain\n", encoding="utf-8"
        )
        after = assemble_context(p, "plans/chapter-1-plan.md")

        assert "route-a:Villain" not in [s.source for s in before.sections]
        assert "route-a:Villain" in [s.source for s in after.sections]
