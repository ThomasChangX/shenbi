"""C32 R3 回归(F518 P1):API/IDE 派发路由的写审计覆盖.

spec: docs/superpowers/audit-runs/2026-08-15/findings-ledger.md F518 /
zone-reports/Z5-review-r1.md -- 此前 ``dispatch_skill`` 的 API 与 IDE 两条
生产路由整体绕过 Tier B 写审计(仅 legacy CLI 子进程路由经
``dispatch_with_write_audit`` 被审计),模块 docstring 反向声称"复用而非绕过".

本文件驱动真实路由层(dispatch_skill 的 env/CLI 探测分流),monkeypatch
fake 派发函数(不触发真实 LLM);watch 面经真实契约推导(不 stub
derive_output_files--Z5-review-r1 覆盖空洞 #4 指出 stub 掩蔽路由缺陷),
fixture 用真实技能产物形状(G0.9):genre-config-example.json 顶层键恰为
OWNERSHIP 真实 9 键.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import shenbi.pipeline.dispatch_helper as dh

PROJECT = Path(__file__).resolve().parents[3]
GENRE_FIXTURE = PROJECT / "tests" / "fixtures" / "genre-config-example.json"

SKILL = "shenbi-genre-config"
#: prompt 不含章节号 → chapter=None(genre-config 契约路径无占位符,不受影响)
PROMPT = "update genre config"


def _seed_genre_config(pd: Path) -> None:
    """用真实 fixture 内容预置 genre-config.json(模拟派发前状态)."""
    (pd / "genre-config.json").write_text(
        GENRE_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8"
    )


def _fake_api_writing(mutate: Any) -> Any:
    """构造 fake dispatch_via_api:按 mutate 修改 genre-config.json 后返回成功."""

    def fake(skill: str, project_dir: Path, prompt: str, **kwargs: Any) -> dh.DispatchResult:
        cfg_path = project_dir / "genre-config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        mutate(cfg)
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        return dh.DispatchResult(True, 0, "{}", "")

    return fake


def _last_ledger_record(audit_dir: Path) -> dict[str, Any]:
    lines = (audit_dir / "write-audit.jsonl").read_text(encoding="utf-8").splitlines()
    assert lines, "write-audit.jsonl 为空"
    return json.loads(lines[-1])


# -- RED 主断言:API 路由派发后 write-audit.jsonl 有记录 --


def test_api_route_records_write_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    monkeypatch.setattr(
        dh,
        "dispatch_via_api",
        _fake_api_writing(lambda c: c.update({"approval": c.get("approval", {})})),
    )

    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT)

    assert result.success is True
    assert result.returncode == 0
    ledger = tmp_path / "write-audit.jsonl"
    assert ledger.exists(), "API 路由派发后必须留下写审计账本记录(F518)"
    rec = _last_ledger_record(tmp_path)
    assert rec["skill"] == SKILL
    assert rec["blocked"] is False
    assert "genre-config.json" in rec["checked_files"]


def _fake_api_staged_writing(
    staged_content: str,
) -> Any:
    """构造 fake dispatch_via_api:只写 staging/<declared> 后返回成功(staging 派发形态)."""

    def fake(skill: str, project_dir: Path, prompt: str, **kwargs: Any) -> dh.DispatchResult:
        staged = project_dir / "staging" / "genre-config.json"
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_text(staged_content, encoding="utf-8")
        return dh.DispatchResult(True, 0, "{}", "")

    return fake


# -- spec #29 R1:uses_staging 派发的 staged 写必须进入审计视野(归一化回声明键)--


def test_staging_write_visible_to_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Staged 声明写(staging/genre-config.json)经键归一化后以 genre-config.json
    进入账本变更面——不再 pre==post 空过(audit theater 消除).
    """
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    staged_cfg = json.loads(GENRE_FIXTURE.read_text(encoding="utf-8"))
    staged_cfg["approval"] = {}
    staged_json = json.dumps(staged_cfg, ensure_ascii=False)
    monkeypatch.setattr(dh, "dispatch_via_api", _fake_api_staged_writing(staged_json))

    # 观察缝:包装真实 audit_writes 捕获归一化后的 pre/post 快照(不 stub 审计本体)
    import shenbi.audit.write_audit as wa

    snaps: dict[str, dict[str, str | None]] = {}
    real_audit_writes = wa.audit_writes

    def capture(skill: str, pre: dict[str, str | None], post: dict[str, str | None], **kw: Any):
        snaps["pre"], snaps["post"] = pre, post
        return real_audit_writes(skill, pre, post, **kw)

    monkeypatch.setattr(wa, "audit_writes", capture)

    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT, ctx=dh.DispatchContext(uses_staging=True))

    assert result.success is True
    rec = _last_ledger_record(tmp_path)
    assert rec["blocked"] is False
    # 归一化键(无 staging/ 前缀)进入检查面,且 staged 内容真正到达审计器
    assert "genre-config.json" in rec["checked_files"]
    assert "staging/genre-config.json" not in rec["checked_files"]
    assert snaps["post"]["genre-config.json"] == staged_json
    assert snaps["pre"]["genre-config.json"] != staged_json


def test_staging_rogue_key_write_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Staged JSON 内的越权字段(rogueKey)在归一化后仍被 OWNERSHIP 审计捕获."""
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    staged_cfg = json.loads(GENRE_FIXTURE.read_text(encoding="utf-8"))
    staged_cfg["rogueKey"] = "staged 越权"
    monkeypatch.setattr(
        dh,
        "dispatch_via_api",
        _fake_api_staged_writing(json.dumps(staged_cfg, ensure_ascii=False)),
    )

    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT, ctx=dh.DispatchContext(uses_staging=True))

    assert result.success is False
    assert result.returncode == 2
    assert "rogueKey" in result.stderr
    rec = _last_ledger_record(tmp_path)
    assert rec["blocked"] is True


def test_staging_wins_over_live_on_same_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Live 与 staged 同键并存时,归一化后以 staged 内容(后写胜)参与审计——
    与 commit_staging 的 staged-胜语义一致.
    """
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    # live 文件含 rogueKey 不被审计到:live 不变(pre==post),只看 staged 面
    _seed_genre_config(tmp_path)
    staged_cfg = json.loads(GENRE_FIXTURE.read_text(encoding="utf-8"))
    staged_cfg["rogueKey"] = "staged 越权"
    monkeypatch.setattr(
        dh,
        "dispatch_via_api",
        _fake_api_staged_writing(json.dumps(staged_cfg, ensure_ascii=False)),
    )
    dh.dispatch_skill(SKILL, tmp_path, PROMPT, ctx=dh.DispatchContext(uses_staging=True))
    rec = _last_ledger_record(tmp_path)
    assert any("rogueKey" in v for v in rec["violations"])


def test_normalize_staged_snapshot_none_does_not_erase_live() -> None:
    """A missing staged file (None) must not fold over the live baseline --
    otherwise every staged write diffs as "added" and a staged file that
    dropped live rows goes unnoticed (final review I1).
    """
    snap = {"truth/x.md": "live", "staging/truth/x.md": None, "staging/rogue.md": "r"}
    out = dh._normalize_staged_snapshot(snap, {"truth/x.md"})
    assert out["truth/x.md"] == "live"  # live baseline preserved
    assert "staging/truth/x.md" not in out  # None staged key folded away
    assert out["staging/rogue.md"] == "r"  # undeclared staged path kept verbatim


def test_normalize_staged_snapshot_present_staged_overrides_live() -> None:
    snap = {"truth/x.md": "live", "staging/truth/x.md": "staged"}
    out = dh._normalize_staged_snapshot(snap, {"truth/x.md"})
    assert out == {"truth/x.md": "staged"}


# -- 越权语义与 legacy 路径一致:违规记 rc=2,不吞 --


def test_api_route_blocks_undeclared_key_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    # rogueKey 不在 genre-config 真实 12 个 OWNERSHIP write_keys 内 → 越权
    monkeypatch.setattr(
        dh, "dispatch_via_api", _fake_api_writing(lambda c: c.update({"rogueKey": "越权"}))
    )

    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT)

    assert result.success is False
    assert result.returncode == 2  # GATE_FAIL,与 dispatch_with_write_audit 语义一致
    assert "rogueKey" in result.stderr  # 违规原因不吞
    rec = _last_ledger_record(tmp_path)
    assert rec["blocked"] is True
    assert any("rogueKey" in v for v in rec["violations"])


def test_failed_api_dispatch_not_upgraded_but_audited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """派发自身失败(rc=-1)时:仍记审计账本,但 rc 不被改写为 2."""
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)

    def fake(skill: str, project_dir: Path, prompt: str, **kwargs: Any) -> dh.DispatchResult:
        cfg_path = project_dir / "genre-config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["rogueKey"] = "失败路径上的越权"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        return dh.DispatchResult(False, -1, "", "API call failed")

    monkeypatch.setattr(dh, "dispatch_via_api", fake)
    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT)

    assert result.success is False
    assert result.returncode == -1  # 失败就是失败,不覆盖
    rec = _last_ledger_record(tmp_path)
    assert rec["blocked"] is True


# -- IDE 路由:同一钩子形态(最小实现)--


def test_ide_route_records_write_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SHENBI_LLM_API_KEY", raising=False)
    monkeypatch.setattr(dh, "_find_ide_cli", lambda: ["codex", "exec"])

    def fake_ide(skill: str, project_dir: Path, prompt: str, **kwargs: Any) -> dh.DispatchResult:
        (project_dir / "genre-config.json").write_text(
            GENRE_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8"
        )
        return dh.DispatchResult(True, 0, "out", "")

    monkeypatch.setattr(dh, "_dispatch_via_ide", fake_ide)
    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT)

    assert result.success is True
    ledger = tmp_path / "write-audit.jsonl"
    assert ledger.exists(), "IDE 路由派发后必须留下写审计账本记录(F518)"
    rec = _last_ledger_record(tmp_path)
    assert rec["skill"] == SKILL
    assert rec["blocked"] is False


# -- 不崩:审计基础设施异常不得掩盖派发结果 --


def test_audit_infra_crash_preserves_dispatch_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    monkeypatch.setattr(dh, "dispatch_via_api", _fake_api_writing(lambda c: None))

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("audit infra broken")

    import shenbi.audit.write_audit as wa
    from shenbi.logging import configure_logging

    # 生产形态:structlog 绑定 stderr(PrintLoggerFactory(sys.stderr)).单测默认
    # 未 configure,structlog 走默认 stdout —— 先 configure 让本用例按生产流断言
    # (cache_logger_on_first_use=False 使其绑定 capsys 当前捕获的 sys.stderr;
    # 全局配置由 tests/conftest.py 的 _isolate_structlog_config 在 teardown 恢复).
    configure_logging()
    monkeypatch.setattr(wa, "audit_writes", boom)
    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT)

    assert result.success is True  # 审计崩溃不吞派发结果
    assert result.returncode == 0
    # fail-open 但必须 LOUD:infra 错误事件确实发声到 stderr —— caplog 捕不到
    # structlog(自定义 PrintLoggerFactory),必须 capsys.
    assert "write_audit_infra_error" in capsys.readouterr().err


# -- 放行留痕(spec #94 T5):审计基础设施崩溃后,除错误日志外还要留下机器可查的
# 「审计已跳过」记录(账本一行 + trace 一条),事后查得出这次派发没被审计 --


def _dispatch_with_crashed_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dh.DispatchResult:
    """API 路由派发一次,审计链在 audit_writes 处崩掉;返回派发结果."""
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    monkeypatch.setattr(dh, "dispatch_via_api", _fake_api_writing(lambda c: None))

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("audit infra broken")

    import shenbi.audit.write_audit as wa
    from shenbi.logging import configure_logging

    configure_logging()
    monkeypatch.setattr(wa, "audit_writes", boom)
    return dh.dispatch_skill(SKILL, tmp_path, PROMPT)


def _ledger_records(audit_dir: Path) -> list[dict[str, Any]]:
    lines = (audit_dir / "write-audit.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(ln) for ln in lines]


def _trace_actions(audit_dir: Path) -> list[dict[str, Any]]:
    lines = (audit_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(ln) for ln in lines]


def test_audit_infra_crash_leaves_machine_checkable_skip_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """放行不变,但账本和 trace 各留一条 audit_skipped 记录:事后查得出这次派发没被审计."""
    result = _dispatch_with_crashed_audit(tmp_path, monkeypatch)

    assert result.success is True  # 放行语义不变
    assert result.returncode == 0
    assert "write_audit_infra_error" in capsys.readouterr().err

    records = _ledger_records(tmp_path)
    assert len(records) == 1, "崩溃的审计不写结论行,只写跳过标记"
    skipped = records[0]
    assert skipped["audit_skipped"] is True
    assert skipped["skill"] == SKILL
    assert skipped["exc_type"] == "RuntimeError"
    assert "audit infra broken" in skipped["exc_msg"]
    assert "blocked" not in skipped  # 没有审计结论:不冒充通过,也不冒充拦截

    events = _trace_actions(tmp_path)
    assert [e["action"] for e in events] == ["AUDIT_SKIPPED"]
    assert events[0]["skill"] == SKILL


def test_normal_audit_leaves_no_skip_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """对照:审计正常跑完时账本是结论行(trace 记 AUDIT_PASS),没有任何 audit_skipped 标记."""
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    monkeypatch.setattr(dh, "dispatch_via_api", _fake_api_writing(lambda c: None))

    result = dh.dispatch_skill(SKILL, tmp_path, PROMPT)

    assert result.success is True
    records = _ledger_records(tmp_path)
    assert [rec.get("audit_skipped", False) for rec in records] == [False]
    assert records[-1]["blocked"] is False
    assert [e["action"] for e in _trace_actions(tmp_path)] == ["AUDIT_PASS"]


def test_skip_marker_write_failure_still_preserves_dispatch_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """标记自己也写不进账本时(账本路径被目录占住):仍然放行,再叫一声."""
    (tmp_path / "write-audit.jsonl").mkdir()  # append 撞上 IsADirectoryError
    result = _dispatch_with_crashed_audit(tmp_path, monkeypatch)

    assert result.success is True
    assert result.returncode == 0
    err = capsys.readouterr().err
    assert "write_audit_infra_error" in err
    assert "write_audit_skip_marker_failed" in err


# -- 账本位置:显式 round_dir 优先(与 legacy 路由 rd 推导一致)--


def test_round_dir_receives_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    _seed_genre_config(tmp_path)
    round_dir = tmp_path / "round-001"
    round_dir.mkdir()
    monkeypatch.setattr(dh, "dispatch_via_api", _fake_api_writing(lambda c: None))
    dh.dispatch_skill(SKILL, tmp_path, PROMPT, round_dir=round_dir)
    assert (round_dir / "write-audit.jsonl").exists()
