"""Structural pins for DispatchContext, the API exit accumulator, and
single-source attempt accounting (spec #94 T4).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from shenbi.contracts.enums import FailureClass
from shenbi.contracts.paths import PathContext
from shenbi.pipeline import dispatch_helper as dh
from tests.unit.pipeline.test_dispatch_outcome_baseline import EXITS, run_exit_scenario


def _read_ledger(project_dir: Path) -> list[dict[str, Any]]:
    path = project_dir / "cost" / "token-ledger.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _strip_timestamp(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in row.items() if k != "timestamp"} for row in rows]


def _usage(prompt_tokens: int, completion_tokens: int) -> SimpleNamespace:
    return SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )


class TestDispatchContext:
    def test_defaults(self) -> None:
        ctx = dh.DispatchContext()

        assert ctx.uses_staging is False
        assert ctx.shared_context is None
        assert ctx.state is None
        assert ctx.path_context is None
        assert ctx.outputs_override is None

    def test_dispatch_skill_hands_same_context_to_both_routes(self, monkeypatch, tmp_path):
        ctx = dh.DispatchContext(uses_staging=True, state=object())
        seen: list[tuple[str, Any]] = []

        def fake_api(skill, project_dir, prompt, ctx=None):
            seen.append(("api", ctx))
            return dh.DispatchResult(True, 0, "", "")

        monkeypatch.setattr(dh, "dispatch_via_api", fake_api)
        monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
        dh.dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world", ctx=ctx)
        assert seen == [("api", ctx)]

        seen.clear()
        monkeypatch.delenv("SHENBI_LLM_API_KEY", raising=False)
        monkeypatch.setattr(dh, "_find_ide_cli", lambda: ["codex", "exec"])

        def fake_ide(skill, project_dir, prompt, ctx=None):
            seen.append(("ide", ctx))
            return dh.DispatchResult(True, 0, "", "")

        monkeypatch.setattr(dh, "_dispatch_via_ide", fake_ide)
        dh.dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world", ctx=ctx)
        assert seen == [("ide", ctx)]

    def test_path_context_from_ctx_reaches_the_prompt(self, monkeypatch, tmp_path):
        captured: dict[str, Any] = {}

        def fake_api(skill, project_dir, prompt, ctx=None):
            captured["prompt"] = prompt
            captured["ctx"] = ctx
            return dh.DispatchResult(True, 0, "", "")

        monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
        monkeypatch.setattr(dh, "dispatch_via_api", fake_api)
        path_ctx = PathContext(chapter=100, volume=5)
        ctx = dh.DispatchContext(path_context=path_ctx)
        dh.dispatch_skill("shenbi-worldbuilding", tmp_path, "Execute closure.", ctx=ctx)

        assert "[path-context] chapter=100 volume=5" in captured["prompt"]
        assert captured["ctx"] is ctx

    def test_dispatch_via_api_reads_context_fields(self, monkeypatch, tmp_path):
        captured: dict[str, Any] = {}

        def fake_build(skill, project_dir, prompt, chapter, **kwargs):
            captured.update(kwargs)
            raise RuntimeError("stop after prompt build")

        monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
        monkeypatch.setattr(dh, "build_skill_prompt", fake_build)
        shared = object()
        ctx = dh.DispatchContext(
            uses_staging=True,
            shared_context=shared,
            path_context=PathContext(chapter=2),
            outputs_override=["outline/x.md"],
        )

        result = dh.dispatch_via_api("shenbi-worldbuilding", tmp_path, "draft chapter 1", ctx=ctx)

        assert not result.success
        assert captured["uses_staging"] is True
        assert captured["shared_context"] is shared
        assert captured["path_context"] == PathContext(chapter=2)
        assert captured["outputs_override"] == ["outline/x.md"]

    def test_dispatch_via_ide_reads_context_fields(self, monkeypatch, tmp_path):
        captured: dict[str, Any] = {}

        def fake_build(skill, project_dir, prompt, chapter, **kwargs):
            captured.update(kwargs)
            raise RuntimeError("stop after prompt build")

        monkeypatch.setattr(dh, "build_skill_prompt", fake_build)
        shared = object()
        ctx = dh.DispatchContext(
            uses_staging=True, shared_context=shared, outputs_override=["out.md"]
        )

        result = dh._dispatch_via_ide("skill-x", tmp_path, "写第 3 章 chapter-003.md", ctx=ctx)

        assert not result.success
        assert captured["uses_staging"] is True
        assert captured["shared_context"] is shared
        assert captured["outputs_override"] == ["out.md"]


class TestDispatchOutcomeExits:
    def test_four_exits_use_one_record_method(self, monkeypatch, tmp_path):
        calls: list[tuple[int, dict[str, Any]]] = []
        real_record = dh._DispatchOutcome.record

        def spy(self, **kwargs):
            calls.append((self.attempt, dict(kwargs)))
            return real_record(self, **kwargs)

        monkeypatch.setattr(dh._DispatchOutcome, "record", spy)
        for exit_name in EXITS:
            project_dir = tmp_path / exit_name
            project_dir.mkdir()
            with monkeypatch.context() as m:
                run_exit_scenario(exit_name, project_dir, m)

        assert [call[0] for call in calls] == [1, 1, 1, 1]
        assert [call[1]["success"] for call in calls] == [True, False, False, False]
        assert [call[1]["finish_reason"] for call in calls] == [
            "stop",
            None,
            None,
            "content_filter",
        ]
        assert [call[1]["estimated"] for call in calls] == [False, True, True, False]
        assert [call[1].get("failure_class") for call in calls] == [
            None,
            FailureClass.TRANSIENT,
            FailureClass.TRANSIENT,
            FailureClass.DETERMINISTIC_CONTENT,
        ]

    def test_record_writes_archive_before_trace(self, monkeypatch, tmp_path):
        project_dir = tmp_path / "success"
        project_dir.mkdir()
        observed: list[tuple[int, Any]] = []
        real_emit = dh._emit_dispatch_trace

        def wrapped_emit(*args, **kwargs):
            archives = sorted((project_dir / "observability" / "dispatches").glob("*.json"))
            observed.append((len(archives), kwargs.get("archive_path")))
            return real_emit(*args, **kwargs)

        monkeypatch.setattr(dh, "_emit_dispatch_trace", wrapped_emit)
        with monkeypatch.context() as m:
            result = run_exit_scenario("success", project_dir, m)

        assert result.success
        assert observed == [
            (1, "observability/dispatches/00001-shenbi-chapter-drafting-ch001-a1.json")
        ]


class TestAttemptAccountingSingleSource:
    def test_prior_and_intermediate_rows_shared_helper(self, tmp_path):
        prompt_text = "系统提示 " * 50 + "\n\n" + "user prompt " * 50
        acc = {"attempts": 4, "prior": [_usage(10, 1), _usage(20, 2)], "usage": None}

        dh._record_prior_and_intermediate_attempts("skill-x", 1, acc, prompt_text, tmp_path)

        rows = _strip_timestamp(_read_ledger(tmp_path))
        assert [
            (row["attempt"], row["estimated"], row["prompt_tokens"], row["completion_tokens"])
            for row in rows
        ] == [
            (1, False, 10, 1),
            (2, False, 20, 2),
            (3, True, rows[2]["prompt_tokens"], 0),
        ]
        assert rows[2]["prompt_tokens"] > 0

    def test_failure_and_success_faces_share_the_accounting(self, monkeypatch, tmp_path):
        calls: list[tuple[Any, ...]] = []
        real_helper = dh._record_prior_and_intermediate_attempts

        def spy(*args, **kwargs):
            calls.append(args)
            return real_helper(*args, **kwargs)

        monkeypatch.setattr(dh, "_record_prior_and_intermediate_attempts", spy)
        usage1 = _usage(10, 1)
        usage3 = _usage(30, 3)

        fail_dir = tmp_path / "fail"
        fail_dir.mkdir()
        fail_acc = {"attempts": 3, "prior": [usage1], "usage": usage3}
        dh._account_failed_attempt("skill-x", 1, fail_acc, "sys", "user", fail_dir)

        ok_dir = tmp_path / "ok"
        ok_dir.mkdir()
        monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
        monkeypatch.setenv("SHENBI_LLM_MODEL", "deepseek-v4-flash")
        monkeypatch.setattr(
            dh,
            "build_skill_prompt",
            lambda *a, **k: ("sys", "user", ["chapters/chapter-1.md"], [], {}),
        )

        def fake_call(client, model, messages, **kwargs):
            acc = kwargs["usage_acc"]
            acc["attempts"] = 3
            acc["prior"] = [usage1]
            acc["usage"] = usage3
            return ("### FILE: chapters/chapter-1.md\nbody\n", None, usage3, "stop")

        with patch("openai.OpenAI"):
            monkeypatch.setattr(dh, "_call_llm_streaming_with_retry", fake_call)
            result = dh.dispatch_via_api("skill-x", ok_dir, "Chapter 1 draft")

        assert result.success, result.stderr
        assert len(calls) == 2
        fail_rows = _strip_timestamp(_read_ledger(fail_dir))
        ok_rows = _strip_timestamp(_read_ledger(ok_dir))
        assert fail_rows == ok_rows
        assert [
            (row["attempt"], row["estimated"], row["prompt_tokens"], row["completion_tokens"])
            for row in ok_rows
        ] == [
            (1, False, 10, 1),
            (2, True, ok_rows[1]["prompt_tokens"], 0),
            (3, False, 30, 3),
        ]
