"""Spec #121 T3: hooks-face own-chapter evidence exemption (ch49 stall root cause).

fixtures/spec121/ holds real dispatch artifacts copied byte-for-byte (G0.9);
blobs are content-addressed (<sha256>.txt) and listed in SHA256SUMS:

- 00301 (ch49 post-revision re-dispatch): the response blob plus the live
  truth/pending_hooks.md raw read snapshot the gate compared against
- 00255/00254 (ch47 first dispatch) and 00291/00290 (ch49 first dispatch):
  the staged pending_hooks snapshot, the live snapshot the lifecycle step
  read, and the settle response (source of the decisions sidecar)

Every gate call goes through the public entry g4_state_settling().
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

FIX = Path(__file__).resolve().parents[3] / "fixtures" / "spec121"
_SHA_NAME = re.compile(r"^[0-9a-f]{64}\.txt$")


def _manifest() -> dict[str, Any]:
    return json.loads((FIX / "manifest.json").read_text(encoding="utf-8"))


def _blob(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def _response_files(blob_name: str) -> dict[str, str]:
    """Path -> content for every file of an archived settle response."""
    payload = json.loads(_blob(blob_name))
    return {f["path"]: f["content"] for f in payload["files"]}


def _redispatch_world(project: Path, *, chapter: int | None = 49) -> Path:
    """Materialize the 00301 scene: live pending_hooks + production-merged staging.

    chapter=None leaves the sidecar unwritten (the gate then exempts nothing).
    """
    src = _manifest()["sources"]["redispatch_00301"]
    files = _response_files(str(src["response_blob"]))
    hooks_inc = next(c for p, c in files.items() if p.endswith("truth/pending_hooks.md"))
    sidecar = next(c for p, c in files.items() if p.endswith("state-settling-decisions.json"))
    (project / "truth").mkdir(parents=True, exist_ok=True)
    (project / "truth" / "pending_hooks.md").write_text(
        _blob(str(src["live_pending_hooks"])), encoding="utf-8"
    )
    from shenbi.pipeline.dispatch_helper import route_append_dedup_write

    route_append_dedup_write(
        project, "staging/truth/pending_hooks.md", hooks_inc, key_field="hook_id"
    )
    if chapter is not None:
        payload = json.loads(sidecar)
        payload["chapter"] = chapter
        (project / "staging" / "truth" / "state-settling-decisions.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    return project


def _first_dispatch_world(project: Path, entry: dict[str, Any]) -> Path:
    """Materialize a first-dispatch scene straight from its read snapshots."""
    (project / "truth").mkdir(parents=True, exist_ok=True)
    (project / "staging" / "truth").mkdir(parents=True, exist_ok=True)
    (project / "truth" / "pending_hooks.md").write_text(
        _blob(str(entry["live_pending_hooks"])), encoding="utf-8"
    )
    (project / "staging" / "truth" / "pending_hooks.md").write_text(
        _blob(str(entry["staged_pending_hooks"])), encoding="utf-8"
    )
    (project / "staging" / "truth" / "state-settling-decisions.json").write_text(
        _blob(str(entry["sidecar"])), encoding="utf-8"
    )
    return project


def _gate(project: Path, *, thread_project_dir: bool = True) -> dict[str, Any]:
    """Run the settle gate on the staged hooks file via the public entry.

    thread_project_dir=True is the production call shape (the gate is given
    the project dir, so bundle members resolve); False exercises the gate
    without bundle context.
    """
    from shenbi.gates.g4.state_settling import g4_state_settling

    out = json.loads(
        g4_state_settling(
            ["staging/truth/pending_hooks.md"],
            rd=str(project),
            project_dir=str(project) if thread_project_dir else None,
        )
    )
    out.pop("timestamp", None)
    return json.loads(json.dumps(out, ensure_ascii=False).replace(str(project), "<PROJECT>"))


def _content_drops(out: dict[str, Any]) -> list[str]:
    return [m for m in out.get("must_fix", []) if "hooks_structure" in m and "content_dropped" in m]


def test_blobs_are_content_addressed() -> None:
    blobs = [p for p in FIX.iterdir() if _SHA_NAME.match(p.name)]
    assert len(blobs) == 8, "fixture regression: expected 8 content-addressed blobs"
    for p in blobs:
        assert hashlib.sha256(p.read_bytes()).hexdigest() == p.name[:64], p.name


def test_sums_list_every_fixture_file() -> None:
    lines = [ln for ln in (FIX / "SHA256SUMS").read_text(encoding="utf-8").splitlines() if ln]
    listed = {ln.split("  ", 1)[1] for ln in lines}
    # files only: the 00301-reads/ subdir (Task 3) carries its own manifest hashes
    on_disk = {p.name for p in FIX.iterdir() if p.is_file() and p.name != "SHA256SUMS"}
    assert listed == on_disk
    for ln in lines:
        digest, name = ln.split("  ", 1)
        assert hashlib.sha256((FIX / name).read_bytes()).hexdigest() == digest, name


@pytest.mark.parametrize("golden", ["golden-00255.json", "golden-00291.json"])
def test_first_dispatch_hooks_gate_output_unchanged(tmp_path: Path, golden: str) -> None:
    """Pinned on the unmodified gate: a first dispatch has no own-chapter tagged
    line in live, so the exemption must leave its verdict byte-identical.
    """
    entry = next(e for e in _manifest()["sources"]["first_dispatch"] if e["golden"] == golden)
    out = _gate(_first_dispatch_world(tmp_path, entry))
    assert out == json.loads((FIX / golden).read_text(encoding="utf-8"))
