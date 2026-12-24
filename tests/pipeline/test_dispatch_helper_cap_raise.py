"""Tests for finish_reason-driven cap-raise and content_filter hard-fail (spec §5.1)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from shenbi.pipeline import dispatch_helper as dh
from shenbi.pipeline.dispatch_helper import DispatchResult, dispatch_via_api

_SKILL = "shenbi-chapter-drafting"
_OUT = "chapters/chapter-1.md"
_TRUNCATED = f"### FILE: {_OUT}\n前半段……"
_COMPLETE = f"### FILE: {_OUT}\n完整正文\n"


def _chunk(content: str | None, finish_reason: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(delta=SimpleNamespace(content=content), finish_reason=finish_reason)
        ]
    )


def _usage_chunk(prompt_tokens: int, completion_tokens: int) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


def _stream(text: str, finish_reason: str) -> list[SimpleNamespace]:
    return [_chunk(text, finish_reason), _usage_chunk(100, 50)]


def _trace_events(project_dir: Path) -> list[dict[str, Any]]:
    lines = (project_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _dispatch_with_streams(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, responses: list[Any]
) -> tuple[DispatchResult, list[dict[str, Any]]]:
    """Run one API dispatch whose ``chat.completions.create`` answers with
    *responses* in order (a chunk list per call, or an exception to raise);
    return the dispatch result and the keyword arguments of every API call.
    """
    from shenbi.trace.writer import TraceWriter

    TraceWriter(tmp_path).append(actor="test", actor_role="SYSTEM", action="INIT", target="t")
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    monkeypatch.setattr(dh, "build_skill_prompt", lambda *a, **kw: ("sys", "user", [_OUT], [], {}))
    answers = iter(responses)
    api_calls: list[dict[str, Any]] = []

    def create(**kwargs: Any) -> Any:
        api_calls.append(kwargs)
        answer = next(answers)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    with patch("openai.OpenAI") as mock_openai:
        mock_openai.return_value.chat.completions.create.side_effect = create
        result = dh.dispatch_via_api(_SKILL, tmp_path, "test prompt")
    return result, api_calls


def test_cap_raise_resend_keeps_the_thinking_switch_and_counts_as_an_attempt(tmp_path, monkeypatch):
    """The resend is part of the same dispatch: the provider sees the skill's
    thinking switch again, and the trace event counts both calls.
    """
    monkeypatch.setattr(dh, "_get_skill_thinking", lambda skill: "disabled")

    result, api_calls = _dispatch_with_streams(
        tmp_path, monkeypatch, [_stream(_TRUNCATED, "length"), _stream(_COMPLETE, "stop")]
    )

    assert result.success is True
    assert len(api_calls) == 2
    assert api_calls[1]["max_tokens"] > api_calls[0]["max_tokens"]  # the cap was raised
    assert api_calls[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert api_calls[1].get("extra_body") == api_calls[0]["extra_body"]
    events = [e for e in _trace_events(tmp_path) if e["action"] == "DISPATCH"]
    assert [e["payload"]["attempt"] for e in events] == [2]


#: failure exit name → attempt number its DISPATCH trace event must carry
_FAILURE_EXITS = [
    # exits reached before the cap-raise resend
    ("length_at_ceiling", 1),
    ("empty_resend_raises", 2),
    # exits after the cap-raise resend
    ("resend_raises", 2),
    ("still_length", 2),
    ("content_filter_after_cap_raise", 2),
    ("write_failure", 2),
    ("increment_shape", 2),
    ("truth_parse", 2),
    ("no_files", 2),
]


def _drive_failure_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_name: str):
    from shenbi.exceptions import (
        DispatchWriteFailureError,
        IncrementShapeError,
        TruthFileParseError,
    )

    if exit_name == "length_at_ceiling":
        monkeypatch.setattr(dh, "_get_skill_max_tokens", lambda skill: 32768)
        monkeypatch.setattr(dh, "_MODEL_OUTPUT_CEILING", 32768)
    if exit_name == "empty_resend_raises":
        # An empty content channel with billed completion tokens triggers one resend.
        responses: list[Any] = [
            [_chunk("", "stop"), _usage_chunk(100, 12821)],
            RuntimeError("boom"),
        ]
    elif exit_name == "length_at_ceiling":
        responses = [_stream(_TRUNCATED, "length")]
    else:
        second: Any = {
            "resend_raises": RuntimeError("boom"),
            "still_length": _stream(_TRUNCATED, "length"),
            "content_filter_after_cap_raise": _stream("被过滤的内容", "content_filter"),
            "no_files": _stream("没有文件块的回复", "stop"),
        }.get(exit_name, _stream(_COMPLETE, "stop"))
        responses = [_stream(_TRUNCATED, "length"), second]

    write_errors: dict[str, Exception] = {
        "write_failure": DispatchWriteFailureError("sig"),
        "increment_shape": IncrementShapeError("whole-file scaffold in the increment"),
        "truth_parse": TruthFileParseError("frontmatter is corrupt"),
    }
    if exit_name in write_errors:
        error = write_errors[exit_name]

        def failing_write(*a: Any, **kw: Any) -> bool:
            raise error

        monkeypatch.setattr(dh, "write_parsed_outputs", failing_write)

    return _dispatch_with_streams(tmp_path, monkeypatch, responses)


@pytest.mark.parametrize(("exit_name", "attempt"), _FAILURE_EXITS)
def test_failure_exit_writes_one_dispatch_trace_event(tmp_path, monkeypatch, exit_name, attempt):
    """Every failed dispatch leaves exactly one DISPATCH event when a trace stream exists."""
    result, _ = _drive_failure_exit(tmp_path, monkeypatch, exit_name)

    assert result.success is False
    events = [e for e in _trace_events(tmp_path) if e["action"] == "DISPATCH"]
    assert len(events) == 1, f"{exit_name}: expected one DISPATCH trace event, got {len(events)}"
    assert events[0]["payload"]["success"] is False
    assert events[0]["payload"]["attempt"] == attempt


def test_length_truncation_triggers_cap_raise_resend(tmp_path, monkeypatch):
    """finish_reason='length' → raise max_tokens and resend once (not same-params)."""
    max_tokens_used: list[int] = []

    call_count = [0]

    def mock_streaming_with_retry(client, model, messages, **kwargs):
        call_count[0] += 1
        max_tokens_used.append(kwargs.get("max_tokens", 16384))
        if call_count[0] == 1:
            # First call: truncated
            return ("truncated output...", None, MagicMock(), "length")
        # Second call (cap-raised): complete
        return ("complete output", None, MagicMock(), "stop")

    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._call_llm_streaming_with_retry",
        mock_streaming_with_retry,
    )
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    # Mock build_skill_prompt to avoid file I/O
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper.build_skill_prompt",
        lambda *a, **kw: ("sys", "user", [], [], {}),
    )
    # Mock write_parsed_outputs to avoid file writes
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper.write_parsed_outputs",
        lambda *a, **kw: True,
    )
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._parse_structured_output",
        lambda text: MagicMock(files=[]),
    )

    dispatch_via_api("shenbi-chapter-drafting", tmp_path, "test prompt")

    assert call_count[0] == 2  # exactly 2 calls: original + 1 cap-raise resend
    assert max_tokens_used[1] > max_tokens_used[0]  # cap was raised


def test_content_filter_is_hard_fail(tmp_path, monkeypatch):
    """finish_reason='content_filter' → immediate DispatchResult(False), no resend."""
    call_count = [0]

    def mock_streaming_with_retry(client, model, messages, **kwargs):
        call_count[0] += 1
        return ("filtered...", None, MagicMock(), "content_filter")

    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._call_llm_streaming_with_retry",
        mock_streaming_with_retry,
    )
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper.build_skill_prompt",
        lambda *a, **kw: ("sys", "user", [], [], {}),
    )

    result: DispatchResult = dispatch_via_api("shenbi-chapter-drafting", tmp_path, "test prompt")

    assert call_count[0] == 1  # no resend
    assert result.success is False
    assert "content_filter" in result.stderr


def test_cap_raise_capped_at_model_ceiling(tmp_path, monkeypatch):
    """When cap is already at ceiling (raised_cap <= original_cap), fail-fast with NO resend."""
    call_count = [0]

    def mock_streaming_with_retry(client, model, messages, **kwargs):
        call_count[0] += 1
        return ("truncated...", None, MagicMock(), "length")

    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._call_llm_streaming_with_retry",
        mock_streaming_with_retry,
    )
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper.build_skill_prompt",
        lambda *a, **kw: ("sys", "user", [], [], {}),
    )
    # Simulate post-T3 state: drafting max_tokens = 32768
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._get_skill_max_tokens",
        lambda skill: 32768,
    )
    # Set ceiling = drafting's configured max_tokens so raised_cap (min(cap*2, ceiling*0.9))
    # = min(65536, 29491) = 29491 < 32768 = original_cap → fail-fast, NO resend.
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._MODEL_OUTPUT_CEILING",
        32768,  # == drafting's max_tokens after T3
    )

    result: DispatchResult = dispatch_via_api("shenbi-chapter-drafting", tmp_path, "test prompt")

    assert call_count[0] == 1  # fail-fast BEFORE any resend (raised_cap <= original_cap)
    assert result.success is False
    assert "ceiling" in result.stderr.lower()


def test_cap_raise_persistent_length_fail_fast(tmp_path, monkeypatch):
    """After cap-raise resend, if STILL length → fail-fast (spec §5.1: max 1 resend)."""
    call_count = [0]

    def mock_streaming_with_retry(client, model, messages, **kwargs):
        call_count[0] += 1
        # Always returns length — even after cap-raise
        return ("still truncated...", None, MagicMock(), "length")

    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._call_llm_streaming_with_retry",
        mock_streaming_with_retry,
    )
    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper.build_skill_prompt",
        lambda *a, **kw: ("sys", "user", [], [], {}),
    )
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper.write_parsed_outputs",
        lambda *a, **kw: True,
    )
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._parse_structured_output",
        lambda text: MagicMock(files=[]),
    )
    # Ceiling high enough that cap-raise DOES fire (65536 > drafting's 32768)
    monkeypatch.setattr(
        "shenbi.pipeline.dispatch_helper._MODEL_OUTPUT_CEILING",
        65536,
    )

    result: DispatchResult = dispatch_via_api("shenbi-chapter-drafting", tmp_path, "test prompt")

    assert call_count[0] == 2  # original + exactly 1 cap-raise resend (then fail-fast)
    assert result.success is False
    assert "still exceeds" in result.stderr.lower() or "persistent" in result.stderr.lower()
