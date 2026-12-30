"""Characterization pins for the four API-route exits (spec #94 T4).

Baseline files under ``tests/baselines/dispatch-outcomes/`` were recorded
from the code before the exit accumulator with the scenarios in this module.
Each exit's raw ``trace.jsonl`` and archive record must match byte-for-byte
except ``ts``, ``seq`` and ``signature``. The signature is re-derived from
the normalized event chain instead of compared by raw value.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from shenbi.pipeline import dispatch_helper as dh
from shenbi.trace.event import GENESIS_PREV, TraceEvent, canonical_payload, sign

BASELINE_DIR = Path(__file__).resolve().parents[2] / "baselines" / "dispatch-outcomes"
SKILL = "shenbi-chapter-drafting"
PROMPT = "Chapter 1 draft"
OUT = "chapters/chapter-1.md"
EXITS = ("success", "failure", "timeout", "content_filter")
TS_PLACEHOLDER = "1970-01-01T00:00:00Z"


def _content_chunk(content: str, finish_reason: str | None = None) -> SimpleNamespace:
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


def run_exit_scenario(
    exit_name: str, project_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> dh.DispatchResult:
    """Drive one API-route exit against fakes and leave its real artifacts on disk."""
    from shenbi.trace.writer import TraceWriter

    monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
    monkeypatch.setenv("SHENBI_LLM_MODEL", "deepseek-v4-flash")
    monkeypatch.delenv("SHENBI_ARCHIVE_DISPATCH", raising=False)
    monkeypatch.setattr(dh, "build_skill_prompt", lambda *a, **k: ("sys", "user", [OUT], [], {}))
    TraceWriter(project_dir).append(actor="test", actor_role="SYSTEM", action="INIT", target="t")

    if exit_name == "success":
        stream = [
            _content_chunk(f"### FILE: {OUT}\nbody\n", "stop"),
            _usage_chunk(100, 50),
        ]
        with patch("openai.OpenAI") as mock_openai:
            mock_openai.return_value.chat.completions.create.return_value = stream
            return dh.dispatch_via_api(SKILL, project_dir, PROMPT)

    if exit_name == "content_filter":
        stream = [
            _content_chunk("filtered...", "content_filter"),
            _usage_chunk(40, 10),
        ]
        with patch("openai.OpenAI") as mock_openai:
            mock_openai.return_value.chat.completions.create.return_value = stream
            return dh.dispatch_via_api(SKILL, project_dir, PROMPT)

    exc: BaseException = (
        httpx.TimeoutException("timed out") if exit_name == "timeout" else RuntimeError("boom")
    )

    def _raise(*_args: object, **_kwargs: object) -> None:
        raise exc

    with patch("openai.OpenAI"):
        monkeypatch.setattr(dh, "_call_llm_streaming_with_retry", _raise)
        return dh.dispatch_via_api(SKILL, project_dir, PROMPT)


def _replace_field(raw: str, field: str, replacement: str) -> str:
    pattern = re.compile(r'("' + re.escape(field) + r'"\s*:\s*)("(?:[^"\\]|\\.)*"|-?\d+)')
    updated, count = pattern.subn(lambda m: m.group(1) + replacement, raw, count=1)
    assert count == 1, f"field {field!r} not found in {raw!r}"
    return updated


def _verify_raw_chain(raw_text: str) -> None:
    previous = GENESIS_PREV
    for line in raw_text.splitlines():
        event = json.loads(line)
        model = TraceEvent(**event)
        expected = sign(previous, canonical_payload(model), model.schema_version)
        assert event["signature"] == expected
        previous = expected


def _normalize_trace_text(raw_text: str) -> str:
    normalized_lines: list[str] = []
    previous = GENESIS_PREV
    for index, line in enumerate(raw_text.splitlines(), start=1):
        normalized = _replace_field(line, "ts", json.dumps(TS_PLACEHOLDER))
        normalized = _replace_field(normalized, "seq", str(index))
        event = json.loads(normalized)
        event.pop("signature", None)
        model = TraceEvent(**event)
        previous = sign(previous, canonical_payload(model), model.schema_version)
        normalized = _replace_field(normalized, "signature", json.dumps(previous))
        normalized_lines.append(normalized)
    suffix = "\n" if raw_text.endswith("\n") else ""
    return "\n".join(normalized_lines) + suffix


def _normalize_archive_text(raw_text: str) -> str:
    normalized = _replace_field(raw_text, "ts", json.dumps(TS_PLACEHOLDER))
    normalized = _replace_field(normalized, "seq", "1")
    if '"signature"' in normalized:
        normalized = _replace_field(normalized, "signature", '""')
    return normalized


def _artifacts(project_dir: Path) -> tuple[str, str]:
    trace_text = (project_dir / "trace.jsonl").read_text(encoding="utf-8")
    archives = sorted((project_dir / "observability" / "dispatches").glob("*.json"))
    assert len(archives) == 1, f"expected exactly 1 archive, got {archives}"
    return trace_text, archives[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("exit_name", EXITS)
def test_exit_artifacts_match_recorded_baseline(
    exit_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = BASELINE_DIR / exit_name
    project_dir = tmp_path / exit_name
    project_dir.mkdir()

    run_exit_scenario(exit_name, project_dir, monkeypatch)
    actual_trace, actual_archive = _artifacts(project_dir)
    expected_trace = (baseline / "trace.jsonl").read_text(encoding="utf-8")
    # The committed JSON file ends with a newline; the raw archive record does not.
    expected_archive = (baseline / "archive.json").read_text(encoding="utf-8").rstrip("\n")

    _verify_raw_chain(actual_trace)
    _verify_raw_chain(expected_trace)
    assert _normalize_trace_text(actual_trace) == _normalize_trace_text(expected_trace)
    assert _normalize_archive_text(actual_archive) == _normalize_archive_text(expected_archive)
