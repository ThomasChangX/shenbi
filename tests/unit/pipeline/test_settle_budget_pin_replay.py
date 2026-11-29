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

import shenbi.pipeline.dispatch_helper as dh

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


def test_reassembly_round_trips_archived_prompt(tmp_path: Path) -> None:
    """Fidelity proof for the rebuild: on HEAD enforcement the re-assembled
    prompt is the archived one, clock line aside. Task 4 replaces this with the
    pinned outcome; the archived prompt stays as the baseline it is measured
    against.
    """
    project, archived = _materialize(tmp_path)
    assert _normalize_clock(_build(project, _task_text(archived))) == _normalize_clock(archived)
