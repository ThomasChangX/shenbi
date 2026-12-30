"""Tests for audit_context_cache.py — SharedAuditContext and build_shared_audit_context."""

import shutil
import tempfile
from pathlib import Path

from shenbi.pipeline.audit_context_cache import (
    SharedAuditContext,
    build_shared_audit_context,
)
from tests.pipeline.conftest import assemble_shared_context_project

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_build_shared_context_extracts_chapter_fields():
    with tempfile.TemporaryDirectory() as tmp:
        project_dir = Path(tmp)
        chapter_dir = project_dir / "chapters"
        chapter_dir.mkdir(parents=True)
        # Real product (G0.9); production writers use unpadded chapter-N.md
        # (C28 R1 fixed the zero-padded dead key).
        shutil.copy(_FIXTURES / "chapter-8-example.md", chapter_dir / "chapter-1.md")

        ctx = build_shared_audit_context(project_dir, 1)
        assert ctx.chapter_text is not None
        assert len(ctx.chapter_text) > 100
        assert ctx.raw_files["chapters/chapter-1.md"] == ctx.chapter_text
        assert ctx.world_rules is not None or ctx.world_rules == ""  # may be missing


def test_shared_context_reduces_repeated_io():
    """Shared context should be buildable once and reusable across audit calls."""
    with tempfile.TemporaryDirectory() as tmp:
        project_dir = Path(tmp)
        chapter_dir = project_dir / "chapters"
        chapter_dir.mkdir(parents=True)
        shutil.copy(_FIXTURES / "chapter-8-example.md", chapter_dir / "chapter-1.md")

        ctx1 = build_shared_audit_context(project_dir, 1)
        ctx2 = build_shared_audit_context(project_dir, 1)
        # Same input should produce identical context
        assert ctx1.chapter_text == ctx2.chapter_text


#: SharedAuditContext slice field -> contract path of the file it was cut from.
_SLICES = {
    "world_rules": "world/rules.md",
    "character_list": "truth/character_matrix.md",
    "style_profile": "style/style_profile.md",
    "pending_hooks": "truth/pending_hooks.md",
}


def _marked_context() -> SharedAuditContext:
    """Four slices carrying distinct markers; no file on disk, no raw_files."""
    return SharedAuditContext(
        world_rules="切片标记世界规则",
        character_list="切片标记人物矩阵",
        style_profile="切片标记文风",
        pending_hooks="切片标记伏笔",
    )


def test_shared_context_fields_are_injectable(tmp_path):
    """SharedAuditContext cached fields land in the real build_skill_prompt output.

    Drives the production injection block (dispatch_helper._INJECT_FROM_CACHE)
    instead of re-implementing it: a slice appears under its canonical key
    (C28 R1 F312) when the skill's contract declares that file.
    shenbi-review-continuity declares world/rules.md and none of the other three.
    """
    from shenbi.pipeline.dispatch_helper import build_skill_prompt

    ctx = _marked_context()
    _, user_prompt, _, manifest, _ = build_skill_prompt(
        skill="shenbi-review-continuity",
        project_dir=tmp_path,
        prompt="audit chapter 3",
        chapter=3,
        shared_context=ctx,
    )
    assert [e["path"] for e in manifest if e.get("source") == "cache"] == ["world/rules.md"]
    assert "world/rules.md" in user_prompt
    assert ctx.world_rules in user_prompt
    for field in ("character_list", "style_profile", "pending_hooks"):
        assert getattr(ctx, field) not in user_prompt, field


def test_slice_reaches_a_review_skill_only_when_its_contract_declares_the_file(tmp_path):
    """Every review skill, every slice: injected iff the contract's reads names the file."""
    from shenbi.contracts import load_contract
    from shenbi.gates.shared import SKILLS
    from shenbi.pipeline.dispatch_helper import build_skill_prompt

    review_skills = sorted(
        p.name for p in SKILLS.iterdir() if p.is_dir() and p.name.startswith("shenbi-review-")
    )
    assert len(review_skills) >= 20
    ctx = _marked_context()
    marker_of = {path: getattr(ctx, field) for field, path in _SLICES.items()}
    for skill in review_skills:
        declared = set(load_contract(skill)["reads"]) & set(marker_of)
        _, user_prompt, _, manifest, _ = build_skill_prompt(
            skill=skill,
            project_dir=tmp_path,
            prompt="审计本章",
            chapter=3,
            shared_context=ctx,
        )
        injected = {
            e["path"] for e in manifest if e.get("source") == "cache" and e["path"] in marker_of
        }
        assert injected == declared, skill
        for path, marker in marker_of.items():
            assert (marker in user_prompt) == (path in declared), (skill, path)


def test_undeclared_skill_gets_no_slice_from_a_real_shared_context(tmp_path):
    """The fixture project with a real SharedAuditContext: shenbi-review-anti-ai
    declares none of the four files, so none of the four slices enters its prompt.
    """
    from shenbi.pipeline.dispatch_helper import build_skill_prompt

    assemble_shared_context_project(tmp_path)
    ctx = build_shared_audit_context(tmp_path, 3)
    _, user_prompt, _, manifest, _ = build_skill_prompt(
        skill="shenbi-review-anti-ai",
        project_dir=tmp_path,
        prompt="audit chapter 3",
        chapter=3,
        shared_context=ctx,
    )
    assert not [e for e in manifest if e.get("source") == "cache"]
    for field, path in _SLICES.items():
        slice_text = getattr(ctx, field)
        assert slice_text, f"fixture slice {path} should be non-empty"
        assert slice_text not in user_prompt, path


def test_pending_hooks_truncation_disclosed():
    """C29 R1 (F362): >3000-char pending_hooks gets cap-proof sentinel + WARN."""
    from structlog.testing import capture_logs

    with tempfile.TemporaryDirectory() as tmp:
        project_dir = Path(tmp)
        hooks_dir = project_dir / "truth"
        hooks_dir.mkdir(parents=True)
        # Real product content (G0.9) — chapter draft repeated to exceed 3000 chars
        base = (_FIXTURES / "chapter-8-example.md").read_text(encoding="utf-8")
        (hooks_dir / "pending_hooks.md").write_text(base * 3, encoding="utf-8")

        with capture_logs() as logs:
            ctx = build_shared_audit_context(project_dir, 1)

        total = len(base) * 3
        assert ctx.pending_hooks.endswith(f"[TRUNCATED 3000/{total} chars]")
        warn_events = [
            e
            for e in logs
            if e.get("log_level") == "warning" and e["event"] == "pending_hooks_truncated"
        ]
        assert len(warn_events) == 1
        # Full bytes still retained for read-suppression (C28 contract)
        assert ctx.raw_files["truth/pending_hooks.md"] == base * 3


def test_summarize_if_large_uses_new_sentinel():
    """C29 R1: world_rules/character_list truncation uses the [TRUNCATED k/n] sentinel."""
    from shenbi.pipeline.audit_context_cache import _summarize_if_large

    base = (_FIXTURES / "chapter-8-example.md").read_text(encoding="utf-8")
    out = _summarize_if_large(base * 3, max_chars=5000)
    assert out.endswith(f"[TRUNCATED 5000/{len(base) * 3} chars]")
    assert "[... truncated from" not in out


def test_bundle_audit_context_covers_follower_raw_files(tmp_path: Path) -> None:
    from shenbi.pipeline.audit_context_cache import build_bundle_audit_context

    ch = tmp_path / "chapters"
    ch.mkdir()
    (ch / "chapter-25.md").write_text("锚章正文", encoding="utf-8")
    (ch / "chapter-26.md").write_text("随章正文", encoding="utf-8")
    ctx = build_bundle_audit_context(tmp_path, [25, 26])
    assert ctx.raw_files["chapters/chapter-25.md"] == "锚章正文"
    assert ctx.raw_files["chapters/chapter-26.md"] == "随章正文"
    assert ctx.chapter_text == "锚章正文"  # anchor (=chapters[0]) carries the summary field


def test_single_chapter_wrapper_parity(tmp_path: Path) -> None:
    """build_shared_audit_context(chapter) == build_bundle_audit_context([chapter])."""
    from shenbi.pipeline.audit_context_cache import (
        build_bundle_audit_context,
        build_shared_audit_context,
    )

    ch = tmp_path / "chapters"
    ch.mkdir()
    (ch / "chapter-9.md").write_text("solo", encoding="utf-8")
    single = build_shared_audit_context(tmp_path, 9)
    bundle = build_bundle_audit_context(tmp_path, [9])
    assert single.raw_files == bundle.raw_files
    assert single.chapter_text == bundle.chapter_text


def test_wave_prompt_contains_follower_text_and_dual_checklist(tmp_path):
    """Spec #109 T2 blob-level main-defense: follower prose AND both precompute
    blocks ride the wave prompt; the reads manifest declares the follower.
    """
    from shenbi.pipeline.dispatch_helper import build_skill_prompt

    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-25.md").write_text("锚章正文开头", encoding="utf-8")
    (tmp_path / "chapters" / "chapter-26.md").write_text("随章正文独有锚串", encoding="utf-8")
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans" / "chapter-25-plan.md").write_text("# 计划 25\n", encoding="utf-8")
    (tmp_path / "plans" / "chapter-26-plan.md").write_text("# 计划 26\n", encoding="utf-8")
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "pending_hooks.md").write_text("- 无\n", encoding="utf-8")
    (tmp_path / "outline").mkdir()
    (tmp_path / "outline" / "volume_map.md").write_text(
        "## 第1卷（第 25-26 章）\n", encoding="utf-8"
    )
    (tmp_path / "genre-config.json").write_text("{}", encoding="utf-8")

    built = build_skill_prompt(
        "shenbi-review-group-craft",
        tmp_path,
        "Execute for chapters 25,26",
        25,
    )
    manifest_paths = [str(r.get("path", "")) for r in built.reads_manifest]
    assert "chapters/chapter-26.md" in manifest_paths
    assert "随章正文独有锚串" in built.user
    assert built.user.count("## 审查参考数据") == 2
