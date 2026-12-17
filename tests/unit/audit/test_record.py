from __future__ import annotations

import json
from pathlib import Path

import pytest

from shenbi.audit._shared import AuditResult
from shenbi.audit.record import record_audit_outcome, record_audit_skipped
from shenbi.trace.writer import TraceWriter


def _res(violations: tuple[str, ...] = (), drift: tuple[str, ...] = ()) -> AuditResult:
    return AuditResult(skill="s", violations=violations, drift=drift, checked_files=("a",))


def test_pass_writes_unblocked_ledger(tmp_path: Path) -> None:
    rd = tmp_path / "round"
    rd.mkdir()
    ok = record_audit_outcome(rd, "s", _res())
    assert ok is True
    line = json.loads((rd / "write-audit.jsonl").read_text(encoding="utf-8").strip())
    assert line["blocked"] is False


def test_fail_writes_blocked_ledger(tmp_path: Path) -> None:
    rd = tmp_path / "round"
    rd.mkdir()
    ok = record_audit_outcome(rd, "s", _res(violations=("越权",)))
    assert ok is False
    lines = (rd / "write-audit.jsonl").read_text(encoding="utf-8").splitlines()
    last = json.loads(lines[-1])
    assert last["blocked"] is True
    assert last["violations"] == ["越权"]


def test_drift_also_blocks(tmp_path: Path) -> None:
    rd = tmp_path / "round"
    rd.mkdir()
    ok = record_audit_outcome(rd, "s", _res(drift=("drift: x",)))
    assert ok is False


# --- record_audit_skipped (spec #94 T5): the fail-open path leaves a findable marker ---


def _round_dir(tmp_path: Path) -> Path:
    rd = tmp_path / "round"
    rd.mkdir()
    return rd


def _rows(path: Path) -> list[dict[str, object]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_skipped_writes_ledger_row_and_trace_event(tmp_path: Path) -> None:
    rd = _round_dir(tmp_path)

    ok = record_audit_skipped(rd, "s", RuntimeError("audit infra broken"))

    assert ok is True
    rows = _rows(rd / "write-audit.jsonl")
    assert len(rows) == 1
    row = rows[0]
    assert row["audit_skipped"] is True
    assert row["skill"] == "s"
    assert row["exc_type"] == "RuntimeError"
    assert row["exc_msg"] == "audit infra broken"
    assert "timestamp" in row
    assert "blocked" not in row, "no verdict was reached: the row must not read as pass or block"
    events = _rows(rd / "trace.jsonl")
    assert [event["action"] for event in events] == ["AUDIT_SKIPPED"]
    assert events[0]["skill"] == "s"


def test_skipped_keeps_ledger_row_when_trace_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rd = _round_dir(tmp_path)

    def refuse(self: TraceWriter, **kwargs: object) -> None:
        raise OSError("trace torn")

    monkeypatch.setattr(TraceWriter, "append", refuse)
    ok = record_audit_skipped(rd, "s", ValueError("x"))

    assert ok is True
    assert _rows(rd / "write-audit.jsonl")[0]["audit_skipped"] is True


def test_skipped_keeps_trace_event_when_ledger_is_unwritable(tmp_path: Path) -> None:
    rd = _round_dir(tmp_path)
    (rd / "write-audit.jsonl").mkdir()  # the append hits IsADirectoryError

    ok = record_audit_skipped(rd, "s", ValueError("x"))

    assert ok is True
    assert [event["action"] for event in _rows(rd / "trace.jsonl")] == ["AUDIT_SKIPPED"]


def test_skipped_returns_false_without_raising_when_no_sink_writes(tmp_path: Path) -> None:
    rd = tmp_path / "round"
    rd.write_text("not a directory", encoding="utf-8")  # both sinks fail to create their files

    ok = record_audit_skipped(rd, "s", ValueError("x"))

    assert ok is False
