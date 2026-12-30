"""T2 wiring tests: dispatch routes ``append_dedup`` to truth_io upsert (C3).

Audit F360/F828: contract updates declared ``mode: append_dedup`` were written
as WHOLE FILES by ``write_parsed_outputs`` — cumulative truth data (chapter
summaries, trend rows, hook rows) collapsed to the last chapter's increment on
every dispatch. These tests pin the routed behavior:

- a dispatched increment merges by key; historical rows survive;
- two chapters written in sequence leave both rows present;
- ``hook_id``-keyed rows dedup on the Hook ID column (normalized header);
- staging truth writes (state-settling) merge against the LIVE file as base
  and leave the live file untouched until the staging commit;
- a corrupt existing truth file fails loud (TruthFileParseError propagates)
  instead of being silently collapsed.

Fixture policy (G0.9): seeds copy REAL skill outputs from ``tests/fixtures/``.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
import yaml

from shenbi.exceptions import IncrementShapeError, TruthFileParseError
from shenbi.pipeline import truth_io
from shenbi.pipeline.dispatch_helper import (
    increment_units,
    route_append_dedup_write,
    write_parsed_outputs,
)
from shenbi.pipeline.truth_io import write_truth_file
from shenbi.safe_write import safe_write

FIXTURES = Path("tests/fixtures")

_DRIFT_GUIDANCE_SKILL_MD = Path("skills/shenbi-drift-guidance/SKILL.md")


def _seed_from_fixture(tmp_path: Path, rel_path: str, fixture_name: str) -> None:
    """Seed ``tmp_path/<rel_path>`` from a real fixture file (G0.9)."""
    src = FIXTURES / fixture_name
    if not src.exists():
        pytest.skip(f"fixture not available: {src}")
    dst = tmp_path / rel_path
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


class TestChapterSummariesHistoryPreserved:
    """Acceptance: one chapter of state-settling writing chapter_summaries —
    the historical chapter content must still be there after the write.
    """

    def test_new_chapter_row_appended_history_preserved(self, tmp_path: Path):
        """Real chapter_summaries fixture (ch1 settled) + dispatched ch2 row:
        ch1 content survives, ch2 row appears (old path overwrote whole file).
        """
        _seed_from_fixture(tmp_path, "truth/chapter_summaries.md", "truth-chapter_summaries.md")

        out = write_parsed_outputs(
            response=(
                "### FILE: truth/chapter_summaries.md\n"
                "| 第 2 章 | 林烽开始修炼灵能呼吸法，初次引导灵能流经经脉。 |\n"
            ),
            output_paths=["truth/chapter_summaries.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )

        assert "truth/chapter_summaries.md" in out
        result = (tmp_path / "truth" / "chapter_summaries.md").read_text(encoding="utf-8")
        # Historical chapter 1 content survives the chapter 2 write.
        assert "第1章：毕业即失业与穿越即负债" in result, "ch1 section deleted by ch2 write"
        assert "毕业即失业" in result
        # The new chapter 2 row landed.
        assert "| 第 2 章 |" in result
        assert "灵能呼吸法" in result

    def test_two_chapter_writes_both_rows_present(self, tmp_path: Path):
        """Acceptance (double-write): dispatching ch1 then ch2 rows leaves BOTH
        rows in chapter_summaries.
        """
        for chapter, summary in ((1, "穿越负债开局"), (2, "初次修炼突破")):
            out = write_parsed_outputs(
                response=(
                    f"### FILE: truth/chapter_summaries.md\n| 第 {chapter} 章 | {summary} |\n"
                ),
                output_paths=["truth/chapter_summaries.md"],
                project_dir=tmp_path,
                skill="shenbi-state-settling",
            )
            assert "truth/chapter_summaries.md" in out

        result = (tmp_path / "truth" / "chapter_summaries.md").read_text(encoding="utf-8")
        assert "| 第 1 章 | 穿越负债开局 |" in result
        assert "| 第 2 章 | 初次修炼突破 |" in result

    def test_re_dispatch_same_chapter_replaces_not_duplicates(self, tmp_path: Path):
        """Re-running the same chapter (crash-retry) replaces its row in place
        — exactly one row per chapter key.
        """
        row = "| 第 2 章 | 初版摘要 |"
        write_parsed_outputs(
            response=f"### FILE: truth/chapter_summaries.md\n{row}\n",
            output_paths=["truth/chapter_summaries.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )
        write_parsed_outputs(
            response="### FILE: truth/chapter_summaries.md\n| 第 2 章 | 修订摘要 |\n",
            output_paths=["truth/chapter_summaries.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )

        result = (tmp_path / "truth" / "chapter_summaries.md").read_text(encoding="utf-8")
        assert result.count("| 第 2 章 |") == 1
        assert "修订摘要" in result
        assert "初版摘要" not in result


class TestResonanceTrendDoubleChapter:
    """Acceptance alternative: resonance_trend double-chapter write via the
    review-resonance contract (updates append_dedup, key: chapter).
    """

    def test_two_chapter_rows_both_present(self, tmp_path: Path):
        for chapter, score in ((1, 82), (2, 87)):
            write_parsed_outputs(
                response=(
                    "### FILE: truth/resonance_trend.md\n"
                    f"| Ch{chapter} | - | - | - | - | - | {score} |\n"
                ),
                output_paths=["truth/resonance_trend.md"],
                project_dir=tmp_path,
                skill="shenbi-review-resonance",
            )

        result = (tmp_path / "truth" / "resonance_trend.md").read_text(encoding="utf-8")
        assert "| Ch1 | - | - | - | - | - | 82 |" in result
        assert "| Ch2 | - | - | - | - | - | 87 |" in result


class TestPendingHooksKeyedByHookId:
    """pending_hooks declares append_dedup key: hook_id — rows dedup on the
    Hook ID column of the real 活跃伏笔 table.
    """

    def test_new_hook_row_merges_without_dropping_existing_hooks(self, tmp_path: Path):
        _seed_from_fixture(tmp_path, "truth/pending_hooks.md", "truth-pending_hooks.md")

        write_parsed_outputs(
            response=(
                "### FILE: truth/pending_hooks.md\n"
                "| hook-ch2-001 | GENUINE | STRUCTURAL | 0.60 | RISING | 2 | plant | PLANTED |\n"
            ),
            output_paths=["truth/pending_hooks.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )

        result = (tmp_path / "truth" / "pending_hooks.md").read_text(encoding="utf-8")
        # All three existing hooks survive.
        for hook in ("hook-ch1-001", "hook-ch1-002", "hook-ch1-003"):
            assert hook in result, f"existing hook {hook} deleted by new-chapter write"
        # The new hook landed.
        assert "hook-ch2-001" in result

    def test_same_hook_id_replaced_exactly_once(self, tmp_path: Path):
        _seed_from_fixture(tmp_path, "truth/pending_hooks.md", "truth-pending_hooks.md")

        row = "| hook-ch1-001 | GENUINE | THEMATIC | 0.45 | RISING | 1 | reinforce | RELEVANT |"
        write_parsed_outputs(
            response=f"### FILE: truth/pending_hooks.md\n{row}\n",
            output_paths=["truth/pending_hooks.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )

        result = (tmp_path / "truth" / "pending_hooks.md").read_text(encoding="utf-8")
        assert result.count("hook-ch1-001") >= 1  # table row + hooks record section
        assert "RELEVANT" in result
        # The old PLANTED table row for this hook is replaced, not duplicated:
        # count pipe-delimited table rows mentioning the hook id.
        table_rows = [
            ln for ln in result.split("\n") if ln.startswith("|") and "hook-ch1-001" in ln
        ]
        assert len(table_rows) == 1
        assert "REINFORCE" in table_rows[0].upper()

    def test_multiple_new_hooks_one_dispatch_all_merge(self, tmp_path: Path):
        """A multi-row increment (two hooks planted in one chapter) merges row
        by row — the whole blob is not treated as one garbage-key row.
        """
        _seed_from_fixture(tmp_path, "truth/pending_hooks.md", "truth-pending_hooks.md")

        write_parsed_outputs(
            response=(
                "### FILE: truth/pending_hooks.md\n"
                "| hook-ch2-001 | GENUINE | STRUCTURAL | 0.60 | RISING | 2 | plant | PLANTED |\n"
                "| hook-ch2-002 | FALSE | CHARACTER | 0.30 | FLAT | 2 | plant | PLANTED |\n"
            ),
            output_paths=["truth/pending_hooks.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )

        result = (tmp_path / "truth" / "pending_hooks.md").read_text(encoding="utf-8")
        assert "hook-ch2-001" in result
        assert "hook-ch2-002" in result
        # Re-dispatch the same two rows: still one table row per hook (dedup).
        write_parsed_outputs(
            response=(
                "### FILE: truth/pending_hooks.md\n"
                "| hook-ch2-001 | GENUINE | STRUCTURAL | 0.60 | RISING | 2 | plant | PLANTED |\n"
                "| hook-ch2-002 | FALSE | CHARACTER | 0.30 | FLAT | 2 | plant | PLANTED |\n"
            ),
            output_paths=["truth/pending_hooks.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )
        result = (tmp_path / "truth" / "pending_hooks.md").read_text(encoding="utf-8")
        assert (
            len([ln for ln in result.split("\n") if ln.startswith("|") and "hook-ch2-001" in ln])
            == 1
        )


class TestStagingTruthMerge:
    """state-settling dispatches with uses_staging=True write to
    staging/truth/*.md; the staging commit later replaces the live file.
    The routed write must merge the increment against the LIVE file as base so
    the whole-file commit stays safe, while leaving the live file untouched
    until commit (review gating).
    """

    def test_staged_write_contains_live_base_plus_increment(self, tmp_path: Path):
        _seed_from_fixture(tmp_path, "truth/chapter_summaries.md", "truth-chapter_summaries.md")
        live_before = (tmp_path / "truth" / "chapter_summaries.md").read_text(encoding="utf-8")

        write_parsed_outputs(
            response=("### FILE: staging/truth/chapter_summaries.md\n| 第 2 章 | 初次修炼突破 |\n"),
            output_paths=["staging/truth/chapter_summaries.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )

        staged = tmp_path / "staging" / "truth" / "chapter_summaries.md"
        assert staged.exists(), "staged truth file not written"
        staged_text = staged.read_text(encoding="utf-8")
        # The staged snapshot carries the live base (commit will not collapse it).
        assert "第1章：毕业即失业与穿越即负债" in staged_text
        assert "| 第 2 章 | 初次修炼突破 |" in staged_text
        # The live file is untouched until the staging commit (review gating).
        assert (tmp_path / "truth" / "chapter_summaries.md").read_text(
            encoding="utf-8"
        ) == live_before


class TestFailLoudOnCorruptTruthFile:
    """TruthFileParseError must propagate (fail-loud) rather than being
    swallowed — the dispatch layer converts it into a failed DispatchResult.
    """

    def test_parse_error_propagates_from_write_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        target = tmp_path / "truth" / "pending_hooks.md"
        target.parent.mkdir(parents=True)
        target.write_text("---\nhooks:\n  - id: [broken\n", encoding="utf-8")

        def _raise(*args: object, **kwargs: object) -> None:
            raise TruthFileParseError("truth file could not be parsed", path=str(target))

        monkeypatch.setattr("shenbi.pipeline.truth_io.write_truth_file", _raise)

        with pytest.raises(TruthFileParseError):
            write_parsed_outputs(
                response=(
                    "### FILE: truth/pending_hooks.md\n"
                    "| hook-ch2-001 | GENUINE | STRUCTURAL | 0.6 | RISING | 2 | plant | PLANTED |\n"
                ),
                output_paths=["truth/pending_hooks.md"],
                project_dir=tmp_path,
                skill="shenbi-state-settling",
            )
        # Fail-loud leaves the corrupt file untouched for repair.
        assert "[broken" in target.read_text(encoding="utf-8")


class TestNonTruthAppendDedupFallback:
    """An append_dedup declaration on a non-truth path cannot route to
    truth_io — fall back to the legacy whole-file write (never crash).
    """

    def test_non_truth_path_falls_back_to_whole_write(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(
            "shenbi.contracts.load_contract",
            lambda skill: {
                "kind": "artifact",
                "reads": [],
                "writes": [],
                "updates": [],
                "read_fields": {},
                "write_semantics": {"logs/append.md": {"mode": "append_dedup", "key": "chapter"}},
            },
        )
        out = write_parsed_outputs(
            response="### FILE: logs/append.md\nrow-1\n",
            output_paths=["logs/append.md"],
            project_dir=tmp_path,
            skill="shenbi-state-settling",
        )
        # Unroutable declaration: falls back to whole-file write, still written.
        assert "logs/append.md" in out
        assert (tmp_path / "logs" / "append.md").read_text(encoding="utf-8") == "row-1"


def _documented_audit_drift_block() -> str:
    """The audit_drift authoritative block in the skill's own documented
    output format — extracted from the REAL SKILL.md example (G0.9: no
    hand-crafted mock of the skill's format).
    """
    text = _DRIFT_GUIDANCE_SKILL_MD.read_text(encoding="utf-8")
    m = re.search(
        r"### 写入 `truth/audit_drift\.md`.*?```markdown\n(.*?)\n```",
        text,
        re.DOTALL,
    )
    assert m, "audit_drift output-format example missing from drift-guidance SKILL.md"
    return m.group(1)


def _front_frontmatter(text: str) -> dict[str, object]:
    """Parse the FIRST YAML frontmatter block (frontmatter-position consumer)."""
    assert text.startswith("---"), "file lost its frontmatter position"
    return yaml.safe_load(text.split("---", 2)[1]) or {}


class TestDriftGuidanceAuditDriftWholeFileRewrite:
    """Task-5 review F1: drift-guidance is the sole MERGER / final writer of
    ``truth/audit_drift.md`` — its output is the WHOLE authoritative YAML
    frontmatter version (the 12-chapter rolling archive pruning happens inside
    that merge, per the skill's 铁律 6). The dispatch write for this target
    must therefore REPLACE the file.

    An ``append_dedup`` declaration routes the whole YAML block (non-table →
    one block unit) through the data-preserving tail-append fallback: no dedup,
    per-chapter accumulation of duplicate frontmatter blocks, and
    frontmatter-position consumers read the STALE first block while the new
    authoritative version rots at the file tail.
    """

    @staticmethod
    def _block_for_chapter(chapter: int) -> str:
        """The documented authoritative block, parameterized per chapter."""
        block = _documented_audit_drift_block()
        block = re.sub(r"(?m)^chapter: \d+$", f"chapter: {chapter}", block)
        return block.replace("连续3章无 FIRE", f"第{chapter}章观测：连续3章无 FIRE")

    def _dispatch(self, tmp_path: Path, chapter: int) -> None:
        out = write_parsed_outputs(
            response=f"### FILE: truth/audit_drift.md\n{self._block_for_chapter(chapter)}\n",
            output_paths=["truth/audit_drift.md"],
            project_dir=tmp_path,
            skill="shenbi-drift-guidance",
        )
        assert "truth/audit_drift.md" in out

    def test_new_authoritative_version_replaces_file(self, tmp_path: Path):
        """Chapter 5 settled, then chapter 6 merges a new authoritative
        version: the file IS the chapter-6 version — one frontmatter block,
        readable at the frontmatter position, no chapter-5 remnant.
        """
        self._dispatch(tmp_path, 5)
        self._dispatch(tmp_path, 6)

        result = (tmp_path / "truth" / "audit_drift.md").read_text(encoding="utf-8")
        # Exactly ONE authoritative block — no per-chapter accumulation.
        assert result.count("drift_items:") == 1, "duplicate frontmatter blocks accumulated"
        # Frontmatter-position consumers see the NEW version, not a stale one.
        assert _front_frontmatter(result)["chapter"] == 6
        # Old chapter's lines do not linger anywhere in the file.
        assert "chapter: 5" not in result
        assert "第5章观测" not in result
        # Whole-file replace: the file equals the dispatched authoritative version.
        assert result.strip() == self._block_for_chapter(6).strip()

    def test_re_dispatch_same_chapter_stays_single_block(self, tmp_path: Path):
        """Crash-retry of the same chapter rewrites the same authoritative
        version — exactly one frontmatter block, no duplicate.
        """
        self._dispatch(tmp_path, 5)
        self._dispatch(tmp_path, 5)

        result = (tmp_path / "truth" / "audit_drift.md").read_text(encoding="utf-8")
        assert result.count("drift_items:") == 1
        assert result.count("chapter: 5") == 1
        assert _front_frontmatter(result)["chapter"] == 5


class TestLiveTruthIncrementSingleReadWrite:
    """A live ``truth/`` increment makes ONE whole-table read and ONE whole-table
    write, and lands byte-identical to writing its units one by one.
    """

    _TARGET = "truth/chapter_summaries.md"
    # Full-width rows under the registered chapter_summaries header: a new
    # row then joins the keyed table's tail (ragged rows end that table early).
    _HEADER = (
        "| 章节 | 一句话事件 | 出场角色 | 推进的支线 | 新增／回收伏笔 | 结尾钩子 |\n"
        "|---|---|---|---|---|---|\n"
    )
    _FILLED = (
        "---\ntype: truth\ncategory: state\nstatus: filled\n---\n\n"
        + _HEADER
        + "| 第1章 | 初 | 甲 | 支线 | 无 | 无 |\n| 第2章 | 甲 | 乙 | 支线 | 无 | 无 |\n"
    )
    _SHELL = "---\ntype: truth\nstatus: initialized\n---\n\n# 章节摘要\n\n（待填充）\n"
    _CREATION = (
        "---\ntype: truth\n---\n\n# 章节摘要\n\n"
        + _HEADER
        + "| 第1章 | 甲 | 乙 | 支线 | 无 | 无 |\n"
    )

    @staticmethod
    def _count_target_io(monkeypatch: pytest.MonkeyPatch, target: Path) -> dict[str, int]:
        """Count whole-table reads (Path.read_text) and writes (safe_write) of *target*."""
        counts = {"read": 0, "write": 0}
        real_read = Path.read_text

        def counting_read(self: Path, *a: object, **k: object) -> str:
            if self == target:
                counts["read"] += 1
            return real_read(self, *a, **k)  # type: ignore[arg-type]

        monkeypatch.setattr(Path, "read_text", counting_read)
        real_write = safe_write

        def counting_write(path: Path, data: object, *a: object, **k: object) -> None:
            if Path(path) == target:
                counts["write"] += 1
            real_write(path, data, *a, **k)  # type: ignore[arg-type]

        monkeypatch.setattr(truth_io, "safe_write", counting_write)
        return counts

    def test_multi_unit_increment_reads_and_writes_the_table_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        target = tmp_path / self._TARGET
        target.parent.mkdir(parents=True)
        target.write_text(self._FILLED, encoding="utf-8")
        counts = self._count_target_io(monkeypatch, target)

        route_append_dedup_write(
            tmp_path,
            self._TARGET,
            "| 第2章 | 改 | 乙 | 支线 | 无 | 无 |\n"
            "| 第3章 | 乙 | 丙 | 支线 | 无 | 无 |\n"
            "| 第4章 | 丙 | 丁 | 支线 | 无 | 无 |\n",
            key_field="章节",
        )

        assert counts == {"read": 1, "write": 1}
        lines = target.read_text(encoding="utf-8").split("\n")
        assert [ln for ln in lines if ln.startswith("| 第")] == [
            "| 第1章 | 初 | 甲 | 支线 | 无 | 无 |",
            "| 第2章 | 改 | 乙 | 支线 | 无 | 无 |",
            "| 第3章 | 乙 | 丙 | 支线 | 无 | 无 |",
            "| 第4章 | 丙 | 丁 | 支线 | 无 | 无 |",
        ]

    @pytest.mark.parametrize(
        "increment",
        [
            "| 第2章 | 改 |\n| 第3章 | 乙 |\n| 第4章 | 丙 |\n",
            "| 章节 | 一句话事件 |\n|---|---|\n| 第3章 | 乙 |\n| 第4章 | 丙 |\n",
            "| 第3章 | 乙 |\r\n| 第4章 | 丙 |\r\n",
            "| 第3章 |   乙   |\n|   第4章   | 丙 |\n",
            "| 第3章 | 乙一 |\n| 第3章 | 乙二 |\n| 第3章 | 乙三 |\n",
            "| 第2章 | 改 |\n| 第3章 | 乙 |\n| 第2章 | 再改 |\n",
            "## 第5章备注\n- 一条\n| 第6章 | 己 |\n",
        ],
        ids=[
            "rows",
            "header_and_rows",
            "crlf_rows",
            "padded_cells",
            "duplicate_keys",
            "repeated_key",
            "section_block_plus_row",
        ],
    )
    def test_lands_byte_identical_to_unit_by_unit_writes(
        self, tmp_path: Path, increment: str
    ) -> None:
        step_by_step, one_go = tmp_path / "step", tmp_path / "one"
        for project in (step_by_step, one_go):
            target = project / self._TARGET
            target.parent.mkdir(parents=True)
            target.write_text(self._FILLED, encoding="utf-8")
        for unit in increment_units(increment):
            write_truth_file(
                step_by_step,
                "chapter_summaries.md",
                unit,
                mode="upsert_markdown_row",
                key_field="章节",
            )
        route_append_dedup_write(one_go, self._TARGET, increment, key_field="章节")
        assert (one_go / self._TARGET).read_bytes() == (step_by_step / self._TARGET).read_bytes()

    def test_first_write_on_a_missing_base_lands_byte_identical(self, tmp_path: Path) -> None:
        step_by_step, one_go = tmp_path / "step", tmp_path / "one"
        increment = "| 第1章 | 甲 |\n| 第2章 | 乙 |\n| 第1章 | 改 |\n"
        for unit in increment_units(increment):
            write_truth_file(
                step_by_step,
                "chapter_summaries.md",
                unit,
                mode="upsert_markdown_row",
                key_field="章节",
            )
        route_append_dedup_write(one_go, self._TARGET, increment, key_field="章节")
        assert (one_go / self._TARGET).read_bytes() == (step_by_step / self._TARGET).read_bytes()
        assert (one_go / self._TARGET).read_text(encoding="utf-8").startswith("---\n")

    def test_creation_form_on_shell_base_reads_and_writes_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        target = tmp_path / self._TARGET
        target.parent.mkdir(parents=True)
        target.write_text(self._SHELL, encoding="utf-8")
        counts = self._count_target_io(monkeypatch, target)

        route_append_dedup_write(tmp_path, self._TARGET, self._CREATION, key_field="章节")

        assert counts == {"read": 1, "write": 1}
        assert "| 第1章 | 甲 |" in target.read_text(encoding="utf-8")

    def test_scaffold_on_filled_base_is_rejected_before_any_write(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        target = tmp_path / self._TARGET
        target.parent.mkdir(parents=True)
        target.write_text(self._FILLED, encoding="utf-8")
        counts = self._count_target_io(monkeypatch, target)

        with pytest.raises(IncrementShapeError):
            route_append_dedup_write(tmp_path, self._TARGET, self._CREATION, key_field="章节")

        assert counts["write"] == 0
        assert counts["read"] == 1
        assert target.read_text(encoding="utf-8") == self._FILLED

    def test_increment_without_units_writes_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target = tmp_path / self._TARGET
        target.parent.mkdir(parents=True)
        target.write_text(self._FILLED, encoding="utf-8")
        counts = self._count_target_io(monkeypatch, target)

        route_append_dedup_write(tmp_path, self._TARGET, "\n|---|---|\n\n", key_field="章节")

        assert counts["write"] == 0
        assert target.read_text(encoding="utf-8") == self._FILLED
