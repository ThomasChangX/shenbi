"""``shenbi-dispatch`` picks its backend from PATH on its own.

The command is a standalone entry point. With the codex CLI on PATH it runs
the codex adapter; without it the command hard-rejects, naming the same two
ways out ``dispatch_skill`` reports when it has no backend (see
``docs/framework/dispatcher.md``). ``detect_mode`` is probed against a real
PATH holding a fake ``codex`` shim; the adapter is stubbed at the
``dispatch_codex`` boundary and the gates at ``run_g1`` / ``run_g2``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from shenbi.dispatcher import cli as dcli
from shenbi.dispatcher import executor
from shenbi.exceptions import DispatcherError

CODEX_PATCH = "shenbi.dispatcher.modes.codex.dispatch_codex"
SKILL = "shenbi-worldbuilding"
PROMPT = "probe prompt"


def _put_on_path(monkeypatch: pytest.MonkeyPatch, bin_dir: Path) -> None:
    monkeypatch.setenv("PATH", str(bin_dir))


def _set_argv(monkeypatch: pytest.MonkeyPatch, round_dir: Path) -> None:
    monkeypatch.setattr(
        sys, "argv", ["shenbi-dispatch", SKILL, "generative", str(round_dir), PROMPT]
    )


def test_codex_on_path_runs_the_codex_adapter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    round_dir = tmp_path / "round-001"
    round_dir.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "codex").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (bin_dir / "codex").chmod(0o755)
    _put_on_path(monkeypatch, bin_dir)
    _set_argv(monkeypatch, round_dir)
    calls: list[tuple[str, str, Path, str]] = []

    # same parameter list as the real dispatch_codex
    def fake_codex(
        skill: str,
        test_type: str,
        rd: Path,
        prompt: str,
        agent_id: str,
        output_files: list[str] | None,
        dual: bool = False,
    ) -> int:
        calls.append((skill, test_type, rd, prompt))
        return 0

    monkeypatch.setattr(CODEX_PATCH, fake_codex)
    monkeypatch.setattr(executor, "run_g1", lambda *a, **k: {"status": "PASS"})
    monkeypatch.setattr(executor, "run_g2", lambda *a, **k: {"status": "PASS"})

    rc = dcli.main()

    assert rc == 0
    assert [(skill, test_type, rd) for skill, test_type, rd, _ in calls] == [
        (SKILL, "generative", round_dir)
    ]
    assert calls[0][3].startswith(PROMPT)


def test_without_codex_the_command_hard_rejects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    round_dir = tmp_path / "round-001"
    round_dir.mkdir()
    _put_on_path(monkeypatch, tmp_path / "empty-bin")
    _set_argv(monkeypatch, round_dir)
    monkeypatch.setattr(executor, "run_g1", lambda *a, **k: {"status": "PASS"})

    with pytest.raises(DispatcherError, match="internal mode has no LLM backend") as exc:
        dcli.main()

    message = str(exc.value)
    assert "codex CLI" in message  # way out 1: install the CLI
    assert "pipeline API entrypoint" in message  # way out 2: the pipeline API route
    # the write audit still ran around the rejected dispatch
    assert (round_dir / "write-audit.jsonl").exists()


def test_detect_mode_sees_codex_without_asking_the_test_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The session-wide guard hides ``codex`` / ``zcode`` from ``dispatch_skill`` only.

    ``detect_mode`` is this command's own PATH probe and must keep seeing a
    ``codex`` on PATH without the test requesting permission; a guard placed
    on ``shutil.which`` itself would fail here.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "codex").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (bin_dir / "codex").chmod(0o755)
    _put_on_path(monkeypatch, bin_dir)

    assert executor.detect_mode() == "codex"
