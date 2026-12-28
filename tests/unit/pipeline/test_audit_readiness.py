"""Spec #105 T3: audit-dispatch read-readiness pre-check + dispatch-integrity G4."""

from __future__ import annotations

from pathlib import Path

import pytest

from shenbi.pipeline.audit_layer import missing_audit_reads
from shenbi.pipeline.llm_output_integrity import (
    check_audit_dispatch_integrity,
    check_audit_severity_vocab,
)

_STUB_CONTRACT = {
    "reads": [
        "chapters/chapter-N.md",
        "truth/current_state.md",
        "characters/*.md",
    ],
    "writes": ["audits/chapter-N-x.md"],
    "updates": [],
}


@pytest.fixture()
def _stub_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    from shenbi.contracts import loader

    monkeypatch.setattr(loader, "load_contract", lambda skill: _STUB_CONTRACT)  # type: ignore[arg-type]
    monkeypatch.setattr("shenbi.pipeline.dispatch_helper.OPTIONAL_READS", {})


def test_missing_required_read_reported(tmp_path: Path, _stub_contract: None) -> None:
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "current_state.md").write_text("x", encoding="utf-8")
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "a.md").write_text("x", encoding="utf-8")
    missing = missing_audit_reads(tmp_path, "shenbi-review-x", 9)
    assert missing == ["chapters/chapter-9.md"]


def test_glob_read_expanded_and_self_products_exempt(tmp_path: Path, _stub_contract: None) -> None:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-9.md").write_text("x", encoding="utf-8")
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "current_state.md").write_text("x", encoding="utf-8")
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "a.md").write_text("x", encoding="utf-8")
    # chapters + truth + characters(glob 命中) 齐；audits 产物（writes）不算缺
    assert missing_audit_reads(tmp_path, "shenbi-review-x", 9) == []


def test_dispatch_integrity_signature_red(tmp_path: Path) -> None:
    f = tmp_path / "chapter-40-reader-pull.md"
    f.write_text(
        "- [BLOCKING] 派发完整性：请补齐 `chapters/chapter-40.md` 与 "
        "`plans/chapter-40-plan.md` 后重跑本维度；本报告不作通过判定。",
        encoding="utf-8",
    )
    issues = check_audit_dispatch_integrity(f)
    assert any(i.startswith("G4.av.dispatch_integrity:") for i in issues)


def test_dispatch_integrity_bare_backtick_path_red(tmp_path: Path) -> None:
    f = tmp_path / "chapter-10-character.md"
    f.write_text(
        "- [BLOCKING] 输入缺失：请补入 `chapters/chapter-10.md` 后重跑本审计",
        encoding="utf-8",
    )
    assert any(i.startswith("G4.av.dispatch_integrity:") for i in issues_of(f))


def issues_of(f: Path) -> list[str]:
    return check_audit_dispatch_integrity(f)


def test_content_finding_without_path_green(tmp_path: Path) -> None:
    f = tmp_path / "chapter-3-craft.md"
    f.write_text("- [BLOCKING] 字数不足，请补齐至 3200 字", encoding="utf-8")
    assert check_audit_dispatch_integrity(f) == []


def test_non_blocking_line_green(tmp_path: Path) -> None:
    f = tmp_path / "chapter-3-craft.md"
    f.write_text("- [MINOR] 派发完整性相关表述（非 BLOCKING 行）", encoding="utf-8")
    assert check_audit_dispatch_integrity(f) == []


def test_vocab_checker_still_green_on_these(tmp_path: Path) -> None:
    # 交差保险：dispatch-integrity 样例不触发 vocab 门（词表内词/无 severity 槽）
    f = tmp_path / "chapter-40-reader-pull.md"
    f.write_text(
        "- [BLOCKING] 派发完整性：请补齐 `chapters/chapter-40.md` 后重跑",
        encoding="utf-8",
    )
    assert check_audit_severity_vocab(f) == []


# ── Wave pre-check: zero-dispatch red tests (spec #105 T3 判据). ──────────────


def _wave_state(tmp_path: Path):
    from shenbi.pipeline.state import CheckpointType, PipelineState

    state = PipelineState.default(str(tmp_path))
    from shenbi.pipeline.chapter_loop import CHAPTER_STEPS

    # public-name only (lint_private_imports): first audit step index
    state.chapter_loop.current_chapter = 2
    state.chapter_loop.step_index = next(i for i, s in enumerate(CHAPTER_STEPS) if s.is_audit)
    return state, CheckpointType


def test_wave_precheck_blocks_dispatch_when_reads_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Empty project → every audit skill's required reads missing → zero
    dispatch, escalation names the precheck (#51 control-flow precedent).
    """
    from shenbi.pipeline import chapter_loop as cl

    def _must_not_dispatch(*a: object, **kw: object) -> None:
        raise AssertionError("dispatched an audit wave with missing required reads")

    monkeypatch.setattr(
        "shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel", _must_not_dispatch
    )
    monkeypatch.setattr(cl, "dispatch_serial_reviews", _must_not_dispatch)
    state, _ct = _wave_state(tmp_path)
    assert cl._run_audit_wave_step(state, tmp_path, 9, cl.CHAPTER_STEPS[9], 2) is True
    cp = state.pending_checkpoint
    assert cp is not None and cp.type.value == "escalation", cp.type
    assert "spec #105 T3" in (cp.context or "")


def test_wave_precheck_covers_genre_circle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Roster coverage pin (plan I-4, audit-T5 C2 rewrite): a genre-circle-only
    gap must also stop the wave — hoisting the genre roster before wave-1 is
    load-bearing. Uses a REAL genre skill (`shenbi-review-era` via
    audit_dimensions.era) and asserts escalation explicitly.
    """
    from shenbi.pipeline import chapter_loop as cl

    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-2.md").write_text("x", encoding="utf-8")
    (tmp_path / "genre-config.json").write_text(
        '{"audit_dimensions": {"era": true}}', encoding="utf-8"
    )

    from shenbi.pipeline.audit_layer import get_active_genre_audits as real_roster

    assert "shenbi-review-era" in real_roster({"audit_dimensions": {"era": True}})

    def _genre_only_gap(
        project_dir: Path | str,
        skill: str,
        chapter: int | None,
        *,
        bundle: list[int] | None = None,
    ) -> list[str]:
        if skill == "shenbi-review-era":
            return ["era-reference.md"]
        return []  # core inputs all present (stubbed)

    def _must_not_dispatch(*a: object, **kw: object) -> None:
        raise AssertionError("dispatched with a genre-circle read gap")

    monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", _genre_only_gap)
    monkeypatch.setattr(
        "shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel", _must_not_dispatch
    )
    monkeypatch.setattr(cl, "dispatch_serial_reviews", _must_not_dispatch)
    state, _ct = _wave_state(tmp_path)
    assert cl._run_audit_wave_step(state, tmp_path, 9, cl.CHAPTER_STEPS[9], 2) is True
    cp = state.pending_checkpoint
    assert cp is not None and cp.type.value == "escalation", cp.type
    assert "shenbi-review-era" in (cp.context or "")


# ── audit-T5 I4: branch coverage for produces / OPTIONAL / chapter=None / bundle ──


_SELF_CONTRACT = {
    "reads": [
        "chapters/chapter-N.md",
        "truth/resonance_trend.md",  # 自身 updates——首次派发前不存在
        "audits/chapter-N-resonance.md",  # 自身 writes
        "benchmarks/anchors/",  # OPTIONAL_READS 覆盖（resonance 同款声明）
        "arc-*.md",  # OPTIONAL glob 面
    ],
    "writes": ["audits/chapter-N-resonance.md"],
    "updates": ["truth/resonance_trend.md"],
}


def test_self_products_and_optional_branches_exempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reads that are the skill's own writes/updates must be exempt.

    Chapter-1 path: resonance's truth/audit_drift.md does not exist before its
    first dispatch; without this branch the whole wave would hard-stop.
    """
    import shenbi.pipeline.dispatch_helper as dh
    from shenbi.contracts import loader

    monkeypatch.setattr(loader, "load_contract", lambda skill: _SELF_CONTRACT)
    monkeypatch.setattr(
        dh, "OPTIONAL_READS", {"shenbi-review-x": ["benchmarks/anchors/", "arc-*.md"]}
    )
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-1.md").write_text("x", encoding="utf-8")
    assert missing_audit_reads(tmp_path, "shenbi-review-x", 1) == []


def test_chapter_none_keeps_literal_placeholder(tmp_path: Path, _stub_contract: None) -> None:
    """chapter=None mirrors the escalation tri-state substitution.

    chapter-N -> N (revision_router.py:276-278) -- the result is
    `chapters/N.md`, not `chapter-N`.
    """
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "current_state.md").write_text("x", encoding="utf-8")
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "a.md").write_text("x", encoding="utf-8")
    assert missing_audit_reads(tmp_path, "shenbi-review-x", None) == ["chapters/N.md"]


def test_bundle_chapters_checked_per_chapter(tmp_path: Path, _stub_contract: None) -> None:
    """Bundle mode checks per wave chapter: follower gaps are reported."""
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-1.md").write_text("x", encoding="utf-8")
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "current_state.md").write_text("x", encoding="utf-8")
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "a.md").write_text("x", encoding="utf-8")
    assert missing_audit_reads(tmp_path, "shenbi-review-x", 1) == []
    assert missing_audit_reads(tmp_path, "shenbi-review-x", 2) == ["chapters/chapter-2.md"]


def test_dispatch_integrity_minor_anchor_with_path_is_green(tmp_path: Path) -> None:
    """audit-T5 I1: a MINOR anchor with path+action must not invalidate (BLOCKING only)."""
    f = tmp_path / "chapter-3-x.md"
    f.write_text(
        "- [MINOR] 与 BLOCKING 条目的边界：请核对 `chapters/chapter-3.md` 后重跑\n",
        encoding="utf-8",
    )
    assert check_audit_dispatch_integrity(f) == []


def test_dispatch_integrity_unanchored_legend_is_green(tmp_path: Path) -> None:
    """audit-T5 I1: an unanchored severity legend must not invalidate."""
    f = tmp_path / "chapter-3-x.md"
    f.write_text(
        "严重度：BLOCKING/CRITICAL/MINOR；请补齐 `chapters/chapter-3.md` 后重跑\n",
        encoding="utf-8",
    )
    assert check_audit_dispatch_integrity(f) == []


def test_dispatch_integrity_compound_blocking_label_red(tmp_path: Path) -> None:
    """Compound label `[BLOCKING-流程]` (5 vol1 live hits) still invalidates."""
    f = tmp_path / "chapter-18-texture.md"
    f.write_text(
        "- [BLOCKING-流程] 正文未提供：请补发 `chapters/chapter-18.md` 后重跑\n",
        encoding="utf-8",
    )
    assert any(i.startswith("G4.av.dispatch_integrity:") for i in issues_of(f))


# ── audit-T5 M4: pwi revalidation routes (regression pins) ───────────────────


def test_pwi_routes_vocab_and_dispatch_integrity(tmp_path: Path) -> None:
    """Three G4.av.* routes hit their own checker; unknown ids pass conservatively (M2)."""
    from shenbi.gates.g4.generic import _revalidate_finding

    (tmp_path / "audits").mkdir()
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-3.md").write_text("# 第三章\n\n正文。\n", encoding="utf-8")

    vocab_file = tmp_path / "audits" / "chapter-3-x.md"
    vocab_file.write_text("严重度: 严重\n", encoding="utf-8")
    di_file = tmp_path / "audits" / "chapter-3-y.md"
    di_file.write_text(
        "- [BLOCKING] 派发完整性：请补齐 `chapters/chapter-3.md` 后重跑\n", encoding="utf-8"
    )

    rel_v = "audits/chapter-3-x.md"
    rel_d = "audits/chapter-3-y.md"
    # 各路由仍能复现各自 issue（file:line 前缀 token 匹配）
    assert _revalidate_finding(tmp_path, rel_v, "G4.av.vocab:chapter-3-x.md — L1:x") is True
    assert (
        _revalidate_finding(tmp_path, rel_d, "G4.av.dispatch_integrity:chapter-3-y.md — L1:x")
        is True
    )
    # 未识别 id：保守放行（plan Task 4 Step 7 / audit-T5 M2）
    assert _revalidate_finding(tmp_path, rel_v, "G4.av.future_rule:chapter-3-x.md — L1:x") is True
    # 已消失的 vocab finding：判 stale（不 pardoning）
    clean = tmp_path / "audits" / "chapter-3-z.md"
    clean.write_text("- [MINOR] 措辞建议\n", encoding="utf-8")
    assert (
        _revalidate_finding(tmp_path, "audits/chapter-3-z.md", "G4.av.vocab:chapter-3-z.md — L1:y")
        is False
    )


def test_dispatch_integrity_bold_anchor_red(tmp_path: Path) -> None:
    """Bold anchor branch (audit-T5 M-2): BLOCKING bold + path + action."""
    f = tmp_path / "chapter-5-x.md"
    f.write_text(
        "**BLOCKING** 派发完整性：请补齐 `chapters/chapter-5.md` 后重跑\n",
        encoding="utf-8",
    )
    assert any(i.startswith("G4.av.dispatch_integrity:") for i in issues_of(f))


def test_pwi_stale_line_ref_and_chapter_gone(tmp_path: Path) -> None:
    """audit-T5 M-1: stale_line_ref red/green plus the M-9 chapter-gone bypass.

    vocab/DI do not depend on the chapter file (they still reproduce after its
    removal); stale_line_ref does (chapter-gone = stale).
    """
    from shenbi.gates.g4.generic import _revalidate_finding

    (tmp_path / "audits").mkdir()
    audit = tmp_path / "audits" / "chapter-4-x.md"
    audit.write_text("严重度: 严重\n引文：chapters/chapter-4.md L999 超界。\n", encoding="utf-8")
    rel = "audits/chapter-4-x.md"
    finding_v = "G4.av.vocab:chapter-4-x.md — L1:x"
    finding_s = "G4.av.stale_line_ref:chapter-4-x.md — references L999"
    # 章文件缺失：vocab 仍复现（旁路正确），stale_line_ref 判 stale
    assert _revalidate_finding(tmp_path, rel, finding_v) is True
    assert _revalidate_finding(tmp_path, rel, finding_s) is False
    # 章文件在盘：stale_line_ref 复现
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-4.md").write_text("# 第四章\n\n正文。\n", encoding="utf-8")
    assert _revalidate_finding(tmp_path, rel, finding_s) is True


def test_wave_precheck_skips_skills_with_products_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """audit-S8 M-2: the precheck skips a skill the wave will not dispatch.

    The skip is the completion filter's judgement: every product the wave
    owes the skill for this bundle is on disk and valid (the full declared
    set is here, so the singleton wave's own products are). The real
    missing_audit_reads reports gaps for an empty project, so the wave must
    NOT escalate for a skill it has nothing to dispatch — serial members
    included; only the precheck is under test here.
    """
    from shenbi.pipeline import chapter_loop as cl
    from shenbi.pipeline.audit_layer import audit_report_paths

    state, _ct = _wave_state(tmp_path)
    # 让每个审计技能的产物路径全部在盘
    from shenbi.pipeline.chapter_loop import CHAPTER_STEPS
    from shenbi.pipeline.review_checklist import is_review_skill

    skills = [s.skill for s in CHAPTER_STEPS if s.is_audit and is_review_skill(s.skill)]
    for skill in skills:
        for rel in audit_report_paths(2, skill):
            f = tmp_path / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(
                "## 判定: 通过\n\n逐项核对如下：设定一致、人物动机成立、对白自然、"
                "节奏在带内、与章备忘相符，未发现需要修订的问题。\n",
                encoding="utf-8",
            )
    (tmp_path / "genre-config.json").write_text('{"audit_dimensions": {}}', encoding="utf-8")

    def _ok_results(tasks, *a: object, **kw: object) -> list[object]:
        from types import SimpleNamespace

        return [SimpleNamespace(success=False, returncode=-1, stdout="", stderr="") for _ in tasks]

    monkeypatch.setattr("shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel", _ok_results)
    monkeypatch.setattr(cl, "dispatch_serial_reviews", _ok_results)
    monkeypatch.setattr(
        "shenbi.pipeline.revision_router.dispatch_escalation", lambda *a, **kw: None
    )
    # the wave gates every core/genre report (G4); keep the gate and the
    # failed-audit retry backoff out of this precheck test.
    monkeypatch.setattr(
        "shenbi.pipeline.chapter_loop.run_gate_g4", lambda *a, **kw: {"status": "PASS"}
    )
    monkeypatch.setattr("shenbi.pipeline.chapter_loop.time.sleep", lambda *_a: None)
    # 真实 missing_audit_reads（空项目必报缺）——skip 生效才不 escalation
    cl._run_audit_wave_step(state, tmp_path, 9, cl.CHAPTER_STEPS[9], 2)
    cp = state.pending_checkpoint
    assert cp is None or cp.type.value != "escalation", cp


# ── spec #109 T1: offset reads resolve + wave-conditional requiredness (a1/C1) ──


_OFFSET_CONTRACT = {
    "reads": [
        "chapters/chapter-N.md",
        "chapters/chapter-{N+1}.md",
    ],
    "writes": [],
    "updates": [],
}


@pytest.fixture()
def _offset_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    from shenbi.contracts import loader

    monkeypatch.setattr(loader, "load_contract", lambda skill: _OFFSET_CONTRACT)  # type: ignore[arg-type]
    monkeypatch.setattr("shenbi.pipeline.dispatch_helper.OPTIONAL_READS", {})


def test_missing_audit_reads_resolves_offset_braces(tmp_path: Path, _offset_contract: None) -> None:
    """A1: literal ``chapter-{N+1}`` reads resolve to the follower chapter."""
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-25.md").write_text("正文25", encoding="utf-8")
    (tmp_path / "chapters" / "chapter-26.md").write_text("正文26", encoding="utf-8")
    # bundle 双章：follower 在波内且在盘 → 零缺失（r1 事故形态：字面花括号 probe 必缺失）
    assert missing_audit_reads(tmp_path, "shenbi-review-x", 25, bundle=[25, 26]) == []


def test_missing_audit_reads_offset_required_only_inside_bundle(
    tmp_path: Path, _offset_contract: None
) -> None:
    """C1: singleton waves (no volume_map / span end) legally omit offset reads."""
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-49.md").write_text("正文49", encoding="utf-8")
    # singleton 波：50 ∉ [49] → offset read 不探测（下一章未起草是常态）
    assert missing_audit_reads(tmp_path, "shenbi-review-x", 49, bundle=[49]) == []
    # bundle=[49,50] 且 50 缺盘 → 报缺失（follower 在波内必须真实在盘）
    assert missing_audit_reads(tmp_path, "shenbi-review-x", 49, bundle=[49, 50]) == [
        "chapters/chapter-50.md"
    ]


def test_wave_precheck_passes_bundle_to_missing_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec #109 C1/I4: the precheck call site must pass bundle=wave_chapters."""
    from shenbi.pipeline import chapter_loop as cl

    received: list[dict[str, object]] = []

    def _spy(project_dir: object, skill: str, chapter: int, *, bundle: list[int] | None = None):
        received.append({"skill": skill, "chapter": chapter, "bundle": bundle})
        return []

    monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", _spy)

    def _ok_results(tasks: list[object], *a: object, **kw: object) -> list[object]:
        from types import SimpleNamespace

        return [SimpleNamespace(success=False, returncode=-1, stdout="", stderr="") for _ in tasks]

    monkeypatch.setattr("shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel", _ok_results)
    monkeypatch.setattr(cl, "dispatch_serial_reviews", _ok_results)
    monkeypatch.setattr(
        "shenbi.pipeline.revision_router.dispatch_escalation", lambda *a, **kw: None
    )
    # the wave gates every core/genre report (G4); keep the gate and the
    # failed-audit retry backoff out of this precheck test.
    monkeypatch.setattr(
        "shenbi.pipeline.chapter_loop.run_gate_g4", lambda *a, **kw: {"status": "PASS"}
    )
    monkeypatch.setattr("shenbi.pipeline.chapter_loop.time.sleep", lambda *_a: None)
    (tmp_path / "genre-config.json").write_text('{"audit_dimensions": {}}', encoding="utf-8")
    (tmp_path / "outline").mkdir()
    (tmp_path / "outline" / "volume_map.md").write_text("## 第1卷（第 1-4 章）\n", encoding="utf-8")
    state, _ct = _wave_state(tmp_path)
    cl._run_audit_wave_step(state, tmp_path, 9, cl.CHAPTER_STEPS[9], 2)
    assert received, "precheck never called missing_audit_reads"
    assert any(r["bundle"] == [2, 3] for r in received), received[:3]
