"""Unit tests for the dispatcher's backend selection.

``executor.detect_mode`` is a pure probe: ``"codex"`` when the codex CLI is on
PATH, ``"internal"`` otherwise. ``executor.dispatch`` runs the codex adapter
for ``"codex"`` and hard-rejects every other mode inline. There is no
internal-mode adapter to call.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from shenbi.dispatcher import executor
from shenbi.exceptions import DispatcherError


def _no_codex_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)


def _g1_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(executor, "run_g1", lambda *a, **k: {"status": "PASS"})


def test_dispatch_without_codex_hard_rejects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No codex on PATH: G1 still runs first, then dispatch rejects. Nothing executes."""
    _no_codex_on_path(monkeypatch)
    _g1_passes(monkeypatch)

    with pytest.raises(DispatcherError, match="internal mode has no LLM backend"):
        executor.dispatch("shenbi-worldbuilding", "generative", tmp_path, "complete the task")


@pytest.mark.c13_regression
def test_no_backend_rejection_names_the_env_var_for_the_pipeline_route(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """F219: ``shenbi-dispatch`` does not read ``SHENBI_LLM_API_KEY``.

    The pipeline API route reads it. The rejection names the variable on its
    second way out, so a caller who follows it knows what the pipeline API
    entrypoint needs. The codex CLI is the other way out.
    """
    _no_codex_on_path(monkeypatch)
    _g1_passes(monkeypatch)

    with pytest.raises(DispatcherError, match="codex CLI") as exc:
        executor.dispatch("shenbi-x", "generative", tmp_path, "p")

    assert "SHENBI_LLM_API_KEY" in str(exc.value)


@pytest.mark.c13_regression
def test_codex_raw_scratch_removed_after_parse(monkeypatch, tmp_path) -> None:
    """F218: the .raw scratch file is removed once parsed (also on error)."""
    import subprocess as subprocess_mod

    import shenbi.dispatcher.modes.codex as codex_mod

    class _R:  # minimal subprocess result stub
        returncode = 0
        stderr = ""

    def _fake_run(cmd: list[str], **k: object) -> _R:
        # codex exec writes its raw output to the -o path
        Path(cmd[cmd.index("-o") + 1]).write_text('{"1": 90}', encoding="utf-8")
        return _R()

    monkeypatch.setattr(subprocess_mod, "run", _fake_run)
    out_file = tmp_path / "t1-reports" / "shenbi-x-scores.json"
    result = codex_mod._codex_exec_scores(tmp_path, "prompt", out_file, "shenbi-x")
    assert result == {"1": 90}
    assert not out_file.with_suffix(".raw").exists()


@pytest.mark.c13_regression
def test_codex_raw_scratch_removed_on_parse_error(monkeypatch, tmp_path) -> None:
    """F218: the finally-unlink also fires when JSON extraction fails."""
    import subprocess as subprocess_mod

    import shenbi.dispatcher.modes.codex as codex_mod
    from shenbi.exceptions import SubAgentProtocolError

    class _R:
        returncode = 0
        stderr = ""

    def _fake_run(cmd: list[str], **k: object) -> _R:
        Path(cmd[cmd.index("-o") + 1]).write_text("not json at all", encoding="utf-8")
        return _R()

    monkeypatch.setattr(subprocess_mod, "run", _fake_run)
    out_file = tmp_path / "t1-reports" / "shenbi-x-scores.json"
    with pytest.raises(SubAgentProtocolError):
        codex_mod._codex_exec_scores(tmp_path, "prompt", out_file, "shenbi-x")
    assert not out_file.with_suffix(".raw").exists()


@pytest.mark.c13_regression
def test_codex_raw_scratch_removed_on_rc_error(monkeypatch, tmp_path) -> None:
    """F218: rc!=0 path also cleans the .raw scratch file."""
    import subprocess as subprocess_mod

    import shenbi.dispatcher.modes.codex as codex_mod
    from shenbi.exceptions import SubAgentProtocolError

    class _R:
        returncode = 1
        stderr = "boom"

    def _fake_run(cmd: list[str], **k: object) -> _R:
        Path(cmd[cmd.index("-o") + 1]).write_text("partial", encoding="utf-8")
        return _R()

    monkeypatch.setattr(subprocess_mod, "run", _fake_run)
    out_file = tmp_path / "t1-reports" / "shenbi-x-scores.json"
    with pytest.raises(SubAgentProtocolError):
        codex_mod._codex_exec_scores(tmp_path, "prompt", out_file, "shenbi-x")
    assert not out_file.with_suffix(".raw").exists()
