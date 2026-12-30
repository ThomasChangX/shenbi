from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from tools import generate_autocheck_docs as gad
from tools.generate_autocheck_docs import BANNER, ENDER, inject_block, render_autocheck


def test_render_includes_thresholds() -> None:
    from shenbi.contracts.skills._scoring_base import ScoreReport

    md = render_autocheck(ScoreReport)
    assert BANNER in md
    assert ENDER in md
    assert "PASS_THRESHOLD" in md
    assert "90" in md


def test_render_includes_computed_fields() -> None:
    from shenbi.contracts.skills._scoring_base import ScoreReport

    md = render_autocheck(ScoreReport)
    assert "passed" in md


def test_render_includes_formula() -> None:
    from shenbi.contracts.skills._scoring_base import ScoreReport

    md = render_autocheck(ScoreReport)
    assert "ROUTE_C_SOFT_WEIGHT" in md or "AGGREGATION_FORMULA" in md


def test_inject_creates_block(tmp_path: Path) -> None:
    from shenbi.contracts.skills._scoring_base import ScoreReport

    f = tmp_path / "SKILL.md"
    f.write_text("---\nname: x\n---\n# Title\n", encoding="utf-8")
    block = render_autocheck(ScoreReport)
    assert inject_block(f, block) is True
    content = f.read_text(encoding="utf-8")
    assert BANNER in content
    assert ENDER in content


def test_inject_idempotent(tmp_path: Path) -> None:
    """Second inject with the same block -> no change."""
    from shenbi.contracts.skills._scoring_base import ScoreReport

    f = tmp_path / "SKILL.md"
    f.write_text("---\nname: x\n---\n# Title\n", encoding="utf-8")
    block = render_autocheck(ScoreReport)
    inject_block(f, block)
    assert inject_block(f, block) is False


def test_tampered_block_overwritten_on_regen(tmp_path: Path) -> None:
    """Manual edit inside the sentinel block -> regeneration overwrites it."""
    from shenbi.contracts.skills._scoring_base import ScoreReport

    f = tmp_path / "SKILL.md"
    f.write_text("---\nname: x\n---\n# Title\n", encoding="utf-8")
    block = render_autocheck(ScoreReport)
    inject_block(f, block)

    # Tamper: inject manual text inside the block
    content = f.read_text(encoding="utf-8")
    tampered = content.replace("PASS_THRESHOLD", "HACKED_THRESHOLD")
    f.write_text(tampered, encoding="utf-8")

    # Regenerate -- must detect change and overwrite
    assert inject_block(f, block) is True
    final = f.read_text(encoding="utf-8")
    assert "HACKED" not in final
    assert "PASS_THRESHOLD" in final


# ---------------------------------------------------------------------------
# --check: render and compare only
# ---------------------------------------------------------------------------


def _cli(entry: Callable[..., int], *argv: str) -> int:
    """Run a CLI entry point with an explicit argv."""
    return entry(list(argv))


def _forbid_write(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("--check wrote a file")


def _one_skill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the generator at a single tmp SKILL.md, rendered from ScoreReport."""
    from shenbi.contracts.skills._scoring_base import ScoreReport

    skills = tmp_path / "skills"
    skill_md = skills / "shenbi-x" / "SKILL.md"
    skill_md.parent.mkdir(parents=True)
    skill_md.write_text("---\nname: x\n---\n# Title\n", encoding="utf-8")
    monkeypatch.setattr("shenbi.gates.shared.SKILLS", skills)
    monkeypatch.setattr("shenbi.contracts.registry.REGISTRY", {"shenbi-x": ScoreReport})
    return skill_md


def test_check_stale_skill_is_named_and_left_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    skill_md = _one_skill(tmp_path, monkeypatch)
    original = skill_md.read_text(encoding="utf-8")  # no auto-check block yet
    monkeypatch.setattr(Path, "write_text", _forbid_write)

    assert _cli(gad.main, "--check") == 1

    assert str(skill_md) in capsys.readouterr().out
    assert skill_md.read_text(encoding="utf-8") == original


def test_check_names_the_tampered_block_and_does_not_repair_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    skill_md = _one_skill(tmp_path, monkeypatch)
    assert _cli(gad.main) == 0  # generate, then tamper inside the sentinel block
    tampered = skill_md.read_text(encoding="utf-8").replace("PASS_THRESHOLD", "HACKED_THRESHOLD")
    assert "HACKED_THRESHOLD" in tampered
    skill_md.write_text(tampered, encoding="utf-8")
    monkeypatch.setattr(Path, "write_text", _forbid_write)

    assert _cli(gad.main, "--check") == 1

    assert str(skill_md) in capsys.readouterr().out
    assert skill_md.read_text(encoding="utf-8") == tampered


def test_check_current_block_exits_0_without_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    skill_md = _one_skill(tmp_path, monkeypatch)
    assert _cli(gad.main) == 0
    current = skill_md.read_text(encoding="utf-8")
    mtime = skill_md.stat().st_mtime_ns
    monkeypatch.setattr(Path, "write_text", _forbid_write)

    assert _cli(gad.main, "--check") == 0

    assert "out of date" not in capsys.readouterr().out
    assert skill_md.read_text(encoding="utf-8") == current
    assert skill_md.stat().st_mtime_ns == mtime


def test_without_check_still_writes_the_stale_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill_md = _one_skill(tmp_path, monkeypatch)
    assert BANNER not in skill_md.read_text(encoding="utf-8")

    assert _cli(gad.main) == 0

    assert BANNER in skill_md.read_text(encoding="utf-8")
