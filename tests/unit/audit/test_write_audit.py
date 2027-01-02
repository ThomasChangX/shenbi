from __future__ import annotations

import json
from pathlib import Path

import pytest

from shenbi.audit.snapshot import snapshot_tree
from shenbi.audit.write_audit import audit_writes


def _hook_md(state: str = "PLANTED") -> str:
    return (
        "## 活跃伏笔\n\n"
        "| Hook ID | 类型 | 状态 |\n|---|---|---|\n| h1 | GENUINE | " + state + " |\n\n"
        f"## hooks\n\n- id: h1\n  state: {state}\n  type: GENUINE\n"
    )


def test_genre_skill_allowed_key_change(tmp_path: Path) -> None:
    cfg = tmp_path / "genre-config.json"
    cfg.write_text(json.dumps({"version": "1.0", "approval": {}}), encoding="utf-8")
    pre = snapshot_tree(tmp_path, ["genre-config.json"])
    cfg.write_text(json.dumps({"version": "2.0", "approval": {}}), encoding="utf-8")
    post = snapshot_tree(tmp_path, ["genre-config.json"])
    res = audit_writes("shenbi-genre-config", pre, post)
    assert res.violations == ()


def test_genre_skill_blocked_undeclared_key(tmp_path: Path) -> None:
    cfg = tmp_path / "genre-config.json"
    cfg.write_text(json.dumps({"version": "1.0"}), encoding="utf-8")
    pre = snapshot_tree(tmp_path, ["genre-config.json"])
    cfg.write_text(json.dumps({"version": "1.0", "title": "x"}), encoding="utf-8")
    post = snapshot_tree(tmp_path, ["genre-config.json"])
    res = audit_writes("shenbi-genre-config", pre, post)
    assert any("title" in v for v in res.violations)


def test_lifecycle_skill_allowed_state_change_file_level(tmp_path: Path) -> None:
    md = tmp_path / "truth" / "pending_hooks.md"
    md.parent.mkdir(parents=True)
    md.write_text(_hook_md("PLANTED"), encoding="utf-8")
    pre = snapshot_tree(tmp_path, ["truth/pending_hooks.md"])
    md.write_text(_hook_md("RELEVANT"), encoding="utf-8")
    post = snapshot_tree(tmp_path, ["truth/pending_hooks.md"])
    res = audit_writes("shenbi-foreshadowing-lifecycle", pre, post)
    assert res.violations == ()
    assert res.drift == ()


def test_state_settling_blocked_undeclared_field_change(tmp_path: Path) -> None:
    """Row semantics survive via the state-settling row: changing a field
    outside its write_keys is a violation (spec #59 T3 migration).
    """
    md = tmp_path / "truth" / "pending_hooks.md"
    md.parent.mkdir(parents=True)
    md.write_text(_hook_md("PLANTED"), encoding="utf-8")
    pre = snapshot_tree(tmp_path, ["truth/pending_hooks.md"])
    md.write_text(
        _hook_md("PLANTED").replace(
            "- id: h1\n  state: PLANTED", "- id: h1\n  state: PLANTED\n  depth: 0.9"
        ),
        encoding="utf-8",
    )
    post = snapshot_tree(tmp_path, ["truth/pending_hooks.md"])
    res = audit_writes("shenbi-state-settling", pre, post)
    assert any("depth" in v for v in res.violations)


def test_cross_section_drift_detected(tmp_path: Path) -> None:
    """Drift 检出能力本身不变，归属以实际写入为界（F516/C32 R4）。

    旧版本用 pre==pre（零写入）断言 drift 被归属——那正是 F516 的生产 bug
    （既有 drift 误归属零改动技能 → rc=2 级联）。现改为：pre 一致、post
    （本次 dispatch 写入）带 YAML/表不一致 → drift 检出并归属本次。
    """
    md = tmp_path / "truth" / "pending_hooks.md"
    md.parent.mkdir(parents=True)
    md.write_text(_hook_md("PLANTED"), encoding="utf-8")  # 一致内容
    pre = snapshot_tree(tmp_path, ["truth/pending_hooks.md"])
    # YAML state=PLANTED 但表行写 RESOLVED → 本次写入引入 drift
    md.write_text(
        _hook_md("PLANTED").replace("| h1 | GENUINE | PLANTED |", "| h1 | GENUINE | RESOLVED |"),
        encoding="utf-8",
    )
    post = snapshot_tree(tmp_path, ["truth/pending_hooks.md"])
    res = audit_writes("shenbi-foreshadowing-lifecycle", pre, post)
    assert any("state" in d and "h1" in d for d in res.drift)


def test_undeclared_file_write_blocked(tmp_path: Path) -> None:
    """文件不在 OWNERSHIP 且不匹配声明写入 → 越权（file-level）。"""
    rogue = tmp_path / "truth" / "rogue.md"
    rogue.parent.mkdir(parents=True)
    rogue.write_text("x", encoding="utf-8")
    pre: dict[str, str | None] = {}
    post: dict[str, str | None] = {"truth/rogue.md": "x"}
    res = audit_writes("shenbi-chapter-drafting", pre, post)
    assert any("未声明写入" in v for v in res.violations)


@pytest.mark.c13_regression
def test_declared_patterns_derive_failure_warns(monkeypatch, tmp_path: Path) -> None:
    """F507: derive_output_files failure must WARN, not silently return []."""
    import shenbi.audit._shared as shared
    from structlog.testing import capture_logs

    from shenbi.audit.write_audit import _declared_patterns

    def _boom(*args: object, **kwargs: object) -> list[str]:
        raise RuntimeError("derive exploded")

    monkeypatch.setattr(shared, "derive_output_files", _boom)
    with capture_logs() as logs:
        result = _declared_patterns("shenbi-any", None, None)
    assert result == []
    assert any(
        e.get("event") == "derive_outputs_failed" and "derive exploded" in str(e.get("error"))
        for e in logs
        if e.get("log_level") == "warning"
    )


# --- 票 shenbi-core-optimization/13：生产 ## 详情 格式记录级写审计 ---

_CH118 = Path("tests/fixtures/snapshots/chapter-118/truth/pending_hooks.md")


def _ch118_text() -> str:
    return _CH118.read_text(encoding="utf-8")


def _flip_lifecycle_state(text: str, old: str, new: str) -> str:
    """把 MH01 详情小节的 lifecycle_state 改掉，并同步派生镜像（总览 MH04 除外）。"""
    flipped = text.replace(
        "- lifecycle_state: RESOLVED\n- plant_chapter: 4",
        f"- lifecycle_state: {new}\n- plant_chapter: 4",
        1,
    )
    assert flipped != text, "详情 lifecycle_state 替换未命中"
    # sync_pool_overview_rows 的合并层会同步派生镜像：总览 MH01 行同步。
    flipped = flipped.replace(
        "| MH01（灵印与「后来者」） | RESOLVED | 4 |",
        f"| MH01（灵印与「后来者」） | {new} | 4 |",
        1,
    )
    assert flipped != text, "总览镜像行替换未命中"
    return flipped


def _flip_last_reinforced(text: str) -> str:
    flipped = text.replace(
        "- last_reinforced: 第 118 章\n- 证据:", "- last_reinforced: 第 117 章\n- 证据:", 1
    )
    assert flipped != text, "last_reinforced 替换未命中"
    return flipped


def test_resolve_may_change_lifecycle_state_in_detail_format() -> None:
    """shenbi-foreshadowing-resolve 改 lifecycle_state（归一键 state）→ 零违例。"""
    text = _ch118_text()
    post = _flip_lifecycle_state(text, "RESOLVED", "TRIGGERED")
    res = audit_writes(
        "shenbi-foreshadowing-resolve",
        {"truth/pending_hooks.md": text},
        {"truth/pending_hooks.md": post},
    )
    assert res.violations == ()
    assert res.drift == ()


def test_resolve_may_change_last_reinforced_in_detail_format() -> None:
    """修复轮评审 F4：resolve 只改 last_reinforced（不发 lifecycle_state）→ 零违例。

    resolve SKILL.md 详情增量条款明文「lifecycle_state / last_reinforced 单独成
    bullet 即可」，模板示范两 bullet 同发；write_keys 缺位会把合法 bullet 判成
    越权（派发降级 rc=2 write-audit GATE_FAIL，确定性零重试）。
    """
    text = _ch118_text()
    post = _flip_last_reinforced(text)
    res = audit_writes(
        "shenbi-foreshadowing-resolve",
        {"truth/pending_hooks.md": text},
        {"truth/pending_hooks.md": post},
    )
    assert res.violations == ()
    assert res.drift == ()


def test_state_settling_cannot_change_lifecycle_state_in_detail_format() -> None:
    """shenbi-state-settling 改 lifecycle_state → 报 state 越权。"""
    text = _ch118_text()
    post = _flip_lifecycle_state(text, "RESOLVED", "TRIGGERED")
    res = audit_writes(
        "shenbi-state-settling",
        {"truth/pending_hooks.md": text},
        {"truth/pending_hooks.md": post},
    )
    assert any("state" in v and "越权" in v for v in res.violations)


def test_state_settling_may_change_last_reinforced_in_detail_format() -> None:
    """shenbi-state-settling 改 last_reinforced → 零违例。"""
    text = _ch118_text()
    post = _flip_last_reinforced(text)
    res = audit_writes(
        "shenbi-state-settling",
        {"truth/pending_hooks.md": text},
        {"truth/pending_hooks.md": post},
    )
    assert res.violations == ()
    assert res.drift == ()


def _restate_evidence_bullet(text: str) -> str:
    """给 MH01 重述 证据 全史并追加本章条目（合并契约的合法增补形态）。"""
    flipped = text.replace(
        "- 证据: 第115章 defer：",
        "- 证据: 第119章 settle：重述全史后追加本章条目。第115章 defer：",
        1,
    )
    assert flipped != text, "证据 bullet 替换未命中"
    return flipped


def _restate_notes_bullet(text: str) -> str:
    """给 MH01 重述 notes 全史并追加本章条目。"""
    flipped = text.replace(
        "- notes: 全书主脉钩；",
        "- notes: 第119章 settle：重述全史后追加本章条目。全书主脉钩；",
        1,
    )
    assert flipped != text, "notes bullet 替换未命中"
    return flipped


def test_state_settling_may_restate_evidence_and_notes_in_detail_format() -> None:
    """修复轮评审 F1：settling 同改 last_reinforced + 证据/notes 累积 bullet → 零违例。

    两技能契约明文允许增补累积字段（settling SKILL.md「累积型字段（证据/notes）
    更新时必须重述完整历史」）；详情小节全字段进记录键后，累积字段必须落在
    write_keys 内，否则合法写入被判越权（评审探针：改 证据 报 rc=2 GATE_FAIL）。
    """
    text = _ch118_text()
    post = _restate_evidence_bullet(_restate_notes_bullet(_flip_last_reinforced(text)))
    res = audit_writes(
        "shenbi-state-settling",
        {"truth/pending_hooks.md": text},
        {"truth/pending_hooks.md": post},
    )
    assert res.violations == ()
    assert res.drift == ()


def test_resolve_may_restate_evidence_bullet_in_detail_format() -> None:
    """修复轮评审 F1：resolve 同改 lifecycle_state + 证据 累积 bullet → 零违例。"""
    text = _ch118_text()
    post = _restate_evidence_bullet(_flip_lifecycle_state(text, "RESOLVED", "TRIGGERED"))
    res = audit_writes(
        "shenbi-foreshadowing-resolve",
        {"truth/pending_hooks.md": text},
        {"truth/pending_hooks.md": post},
    )
    assert res.violations == ()
    assert res.drift == ()
