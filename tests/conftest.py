"""Pytest global fixtures and configuration."""

import os
import sys
from pathlib import Path
from typing import Any

# Third test-environment guard, same shape as the two below: the suite must
# never reach huggingface.co. Every un-stubbed truth_embed construction asks
# SentenceTransformer("bge-large-zh") for HF Hub metadata — on a machine
# where the hub is unreachable or silently drops packets those requests
# retry with escalating timeouts, cross the pytest-timeout ceiling and kill
# their xdist worker (2027-01-01 root cause of the "just check hangs at
# truth_embed.get_shared_model"). Latch both offline switches BEFORE any
# shenbi / huggingface_hub / transformers import: the Hub reads them exactly
# once, at import. Tests that exercise the online route on purpose request
# ``hf_online_permitted`` (below); runtime downloads stay opt-in via
# SHENBI_EMBED_ALLOW_DOWNLOAD (truth_embed.get_shared_model).
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

import pytest
import structlog
from hypothesis import settings

from tests.support import xdist_scheduler_fix

settings.register_profile("ci", max_examples=1000, deadline=None)
settings.register_profile("dev", max_examples=100, deadline=200)
settings.register_profile("debug", max_examples=10, deadline=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))

# Test-environment guard: the suite must never reach a real LLM. ``just``
# exports SHENBI_LLM_API_KEY from .env (justfile ``set dotenv-load``), which
# routes dispatch_skill() to the live API — one unpatched test billed real
# tokens, ran 70-140s, crossed the pytest-timeout limit and killed its xdist
# worker (2026-11-24 root cause of the "xdist probabilistic hang"). Strip the
# key before any shenbi module import so the test env matches CI; tests that
# exercise the API route set it explicitly via monkeypatch.setenv.
os.environ.pop("SHENBI_LLM_API_KEY", None)

# Session-start default: route ALL framework logs to stderr. structlog's
# library-default state is PrintLogger -> stdout with logger caching, so a
# module-level lazy proxy that first fires before any configure_logging()
# call writes to stdout — until the first configure_logging() call, which
# under a random order may never happen before the asserting test. That
# pollutes capsys-based stdout JSON assertions order-sensitively under
# pytest-randomly (observed as the test_phase_runner.TestCmdPostSkill
# test_blocks_when_g4_fails flake; configuring here routes every proxy to
# the stderr factory from session start).
from shenbi.logging import configure_logging  # noqa: E402

configure_logging()

# Second test-environment guard, same shape: the suite must never spawn an
# IDE agent CLI. With the key stripped, dispatch_skill() falls through to
# _find_ide_cli(), which looks for ``codex`` then ``zcode`` on PATH — on a
# machine that has either installed, an unpatched dispatch started the real
# process (2026-12-25: four ``zcode exec`` launches in one pre-fix run; CI
# has neither command, so only local runs diverged). Hide both from that one
# lookup for the whole session; a test that exercises the IDE route on purpose
# requests ``ide_cli_permitted`` and stubs ``shutil.which`` as before. Only
# this lookup is covered: the standalone ``shenbi-dispatch`` command probes
# PATH itself (dispatcher.executor.detect_mode) and is left alone.
from shenbi.pipeline import dispatch_helper  # noqa: E402

_find_ide_cli = dispatch_helper._find_ide_cli
_IDE_CLI_VISIBLE = False


def _session_find_ide_cli() -> list[str] | None:
    """Stand-in for ``dispatch_helper._find_ide_cli``: ``None`` unless permitted."""
    if not _IDE_CLI_VISIBLE:
        return None
    return _find_ide_cli()


dispatch_helper._find_ide_cli = _session_find_ide_cli


@pytest.fixture
def ide_cli_permitted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let ``_find_ide_cli`` see ``codex`` / ``zcode`` on PATH for this test only.

    Request it from a test that tests the IDE route's own lookup or the route
    choice between "IDE CLI available" and "no backend"; it restores the
    session-wide hide on teardown.
    """
    monkeypatch.setattr(sys.modules[__name__], "_IDE_CLI_VISIBLE", True)


@pytest.fixture
def hf_online_permitted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let a test reach huggingface.co for this test only.

    Same shape as ``ide_cli_permitted``: the session starts Hub-offline (the
    third guard above latches ``HF_HUB_OFFLINE`` / ``TRANSFORMERS_OFFLINE``
    before any Hub import), and a test that exercises the online route on
    purpose requests this fixture to flip both env vars back — including the
    already-imported Hub constant, which is read from the environment only
    once at import time. Teardown restores the offline guard.
    """
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    try:
        from huggingface_hub import constants as hf_constants

        monkeypatch.setattr(hf_constants, "HF_HUB_OFFLINE", False)
    except ImportError:  # pragma: no cover - optional dependency not installed
        pass


def pytest_configure(config: pytest.Config) -> None:
    """Carry pytest-xdist's crash-replacement fixes into every distributed run.

    A worker dying under ``--dist loadscope`` deadlocked the session (see
    tests/support/xdist_scheduler_fix.py). Loading the backport here means no
    xdist entry point — a just recipe, the pre-push hook or a direct
    ``pytest -n`` call — depends on being remembered.
    """
    if config.pluginmanager.hasplugin("xdist"):
        # Registered for its session hook (the stall watchdog); configure is
        # not replayed for a plugin registered this late, so install here.
        config.pluginmanager.register(xdist_scheduler_fix, "xdist_scheduler_fix")
        xdist_scheduler_fix.install()


@pytest.fixture(autouse=True)
def _isolate_structlog_config() -> Any:
    """Snapshot and restore global structlog config around every test.

    shenbi.logging.configure_logging() (called by gates/cli.py and
    dispatcher/cli.py main(), and directly by some tests) mutates the global
    structlog config: it rebinds the PrintLogger to the current sys.stderr
    with cache_logger_on_first_use=True. If a test triggers this and pytest
    later closes that capture stream, any subsequent log.* call in another
    test raises ``ValueError: I/O operation on closed file`` (observed as
    flaky compute_score weight_mismatch failures under xdist). Restoring the
    config at teardown ensures no test can leak a stale/closed logger.
    """
    original_config = structlog.get_config()
    yield
    structlog.configure(**original_config)


@pytest.fixture
def tmp_project_dir(tmp_path: Path) -> Path:
    """Temporary project directory for test isolation."""
    project = tmp_path / "project"
    project.mkdir()
    return project


@pytest.fixture
def sample_worldbuilding_output(tmp_project_dir: Path) -> Path:
    """Minimal worldbuilding output for testing downstream skills."""
    base = tmp_project_dir
    (base / "novel.json").write_text(
        '{"title": "Test", "genre": ["test"], "language": "zh", "target_word_count": 100000}'
    )
    (base / "world").mkdir()
    (base / "world" / "story_bible.md").write_text("# Bible\n## A\nx\n## B\nx\n## C\nx\n## D\nx\n")
    return base


def seed_genesis_outputs(project_dir) -> None:
    """Create the genesis-output file set _verify_truth_integrity requires.

    C37 F325 wiring: resume fails fast on missing genesis outputs, so tests
    that drive cmd_resume past the integrity check must seed this set.
    """
    import json as _json
    from pathlib import Path as _Path

    base = _Path(project_dir)
    for d in ("truth", "characters", "outline", "world", "style", "plans", "context", "foundation"):
        (base / d).mkdir(parents=True, exist_ok=True)
    files = {
        "world/story_bible.md": "# Bible\n",
        "genre-config.json": _json.dumps({}),
        "characters/protagonist.md": "# Hero\n",
        "outline/story_frame.md": "# Frame\n",
        "outline/volume_map.md": "# Volumes\n",
        "outline/rhythm_principles.md": "# Rhythm\n",
        "outline/thread_map.md": "# Threads\n",
        "truth/pending_hooks.md": "# Hooks\n",
        "world/power_system.md": "# Power\n",
        "world/locations.md": "# Places\n",
        "characters/relationships.md": "# Relationships\n",
        "truth/book_spine.md": "# Spine\n",
        "truth/author_intent.md": "# Intent\n",
        "style/style_profile.md": "# Style\n",
        "world/factions.md": "# Factions\n",
        "foundation/review_report.md": "# Review\n",
    }
    for rel, content in files.items():
        (base / rel).write_text(content, encoding="utf-8")
