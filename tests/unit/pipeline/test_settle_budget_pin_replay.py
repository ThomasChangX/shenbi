"""Spec #121 T1: ch49 re-dispatch replay through the public prompt seam.

fixtures/spec121/00301-reads/ holds the fifteen raw read snapshots the 00301
dispatch saw (spec95/00189-reads format: a provenance header plus a manifest
carrying sha256_payload) and the archived final user prompt. The world is
materialized under tmp_path and re-assembled with build_skill_prompt().
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

import shenbi.pipeline.dispatch_helper as dh
from shenbi.contracts.injection import wrap_untrusted_source

FIXTURES = Path(__file__).resolve().parents[3] / "tests/fixtures/spec121/00301-reads"
MANIFEST = FIXTURES / "manifest.json"
_CLOCK_RE = re.compile(r"Current time \(UTC\): [^\n]+")


def _manifest() -> dict[str, Any]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _payload(file: str) -> str:
    raw = (FIXTURES / file).read_bytes()
    body = raw.split(b"-->\n", 1)[1] if raw.startswith(b"<!--") else raw
    return body.decode("utf-8")


def _read_entry(path: str) -> dict[str, Any]:
    return next(e for e in _manifest()["reads"] if e["path"] == path)


def _materialize(tmp_path: Path) -> tuple[Path, str]:
    """Write every read snapshot to its project path; return (project, archived prompt)."""
    for entry in _manifest()["reads"]:
        dest = tmp_path / str(entry["path"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(_payload(str(entry["file"])), encoding="utf-8")
    return tmp_path, _payload(str(_manifest()["user_prompt"]["file"]))


def _task_text(archived_prompt: str) -> str:
    start = archived_prompt.index("[Chapter 49]")
    return archived_prompt[start : archived_prompt.index("\n\n## Output Format", start)]


def _normalize_clock(prompt: str) -> str:
    return _CLOCK_RE.sub("Current time (UTC): <CLOCK>", prompt)


def _build(project: Path, task: str) -> str:
    _, user_prompt, *_ = dh.build_skill_prompt(
        "shenbi-state-settling", project, task, 49, uses_staging=True, json_mode=True
    )
    return user_prompt


def test_fixture_payloads_hash_pinned() -> None:
    m = _manifest()
    for entry in [*m["reads"], m["user_prompt"]]:  # type: ignore[list-item]
        raw = hashlib.sha256(_payload(str(entry["file"])).encode("utf-8")).hexdigest()
        assert raw == entry["sha256_payload"], entry["file"]
    assert len(m["reads"]) == 15  # type: ignore[arg-type]


def test_reassembly_baseline_is_recorded() -> None:
    """Task 3 recorded the HEAD round trip (pre-change, green); the pinned
    outcome below supersedes it. The archived prompt stays in the fixture as
    the baseline the accounting test measures against.
    """
    assert _manifest()["user_prompt"]["chars"] == 63_776  # type: ignore[index]


def test_redispatch_world_keeps_declared_audit_when_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stalled ch49 entry on real data: pin adopted — the audit is back and
    prop_registry is still the only face dropped.
    """
    project, archived = _materialize(tmp_path)
    warned: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(dh.log, "warning", lambda event, **kw: warned.append((event, kw)))
    prompt = _build(project, _task_text(archived))
    (degraded,) = [kw for ev, kw in warned if ev == "settle_budget_degraded"]
    assert degraded["pinned_faces"] == ["audits/chapter-49-foreshadowing.md"]
    assert degraded["dropped_faces"] == ["truth/prop_registry.md"]
    assert degraded["tail_dropped_chars"] == 0
    # exact accounting against the archived (HEAD) prompt: the audit's omission
    # line swapped back for the escaped audit block, the summary counting one
    # face fewer
    audit_block = wrap_untrusted_source(
        "audits/chapter-49-foreshadowing.md",
        _payload(str(_read_entry("audits/chapter-49-foreshadowing.md")["file"])),
    )
    omission = "> 【预算省略】audits/chapter-49-foreshadowing.md 已整体省略（总预算降级）——全量见项目文件本体。\n"
    summary_delta = len("2 个文件面（audits/chapter-49-foreshadowing.md, ") - len("1 个文件面（")
    assert len(_normalize_clock(prompt)) == (
        len(_normalize_clock(archived)) - len(omission) + len(audit_block) - summary_delta
    )
