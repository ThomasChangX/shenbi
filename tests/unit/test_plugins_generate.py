"""Unit tests for plugins/generate.py happy paths."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from shenbi.plugins import generate as gen_mod
from shenbi.plugins.generate import (
    _common_header,
    gen_codex,
    load_master,
)


def test_load_master_returns_dict_with_required_fields() -> None:
    master = load_master()
    assert isinstance(master, dict)
    for field in ("name", "version", "description", "author", "skills", "platforms"):
        assert field in master, f"missing required field: {field}"


def test_common_header_returns_canonical_key_order() -> None:
    master = {
        "name": "test",
        "version": "0.1.0",
        "description": "d",
        "author": "a",
        "skills": [],
    }
    header = _common_header(master)
    assert list(header.keys()) == ["name", "version", "description", "author"]


def test_gen_codex_adds_marketplace_and_type() -> None:
    master = {
        "name": "test",
        "version": "0.1.0",
        "description": "d",
        "author": "a",
        "skills": [],
    }
    config = {"fields": {"marketplace": "mp", "type": "skill"}}
    result = gen_codex(master, config)
    assert result["marketplace"] == "mp"
    assert result["type"] == "skill"


def test_load_master_with_valid_master_fails_on_bad_data(tmp_path: Path, monkeypatch) -> None:
    """load_master raises FileNotFoundError on missing file, ValueError on invalid data.

    monkeypatch the MASTER_PATH to simulate errors.
    """
    import pytest

    from shenbi.plugins import generate as gen_mod
    from shenbi.plugins.generate import load_master

    # F715 (spec #52): monkeypatch restores on ANY exit (exception-safe),
    # unlike the old manual save/restore pair.
    monkeypatch.setattr(gen_mod, "MASTER_PATH", tmp_path / "nonexistent.json")
    with pytest.raises(FileNotFoundError):
        load_master()


# ---------------------------------------------------------------------------
# load_master validation + generate_all/main branch coverage (PR-56 fill)
# ---------------------------------------------------------------------------


def test_load_master_raises_on_non_dict_master(tmp_path: Path, monkeypatch) -> None:
    """master.json that parses to a non-object -> ValueError (expected JSON object)."""
    from shenbi.plugins import generate as gen_mod

    fake = tmp_path / "master.json"
    fake.write_text("[1, 2, 3]", encoding="utf-8")
    monkeypatch.setattr(gen_mod, "MASTER_PATH", fake)
    with pytest.raises(ValueError, match="expected JSON object"):
        gen_mod.load_master()


def test_load_master_raises_on_missing_required_fields(tmp_path: Path, monkeypatch) -> None:
    """master.json missing required fields -> ValueError listing them."""
    import json as _json

    from shenbi.plugins import generate as gen_mod

    fake = tmp_path / "master.json"
    fake.write_text(_json.dumps({"name": "x"}), encoding="utf-8")  # missing most fields
    monkeypatch.setattr(gen_mod, "MASTER_PATH", fake)
    with pytest.raises(ValueError, match="missing required fields"):
        gen_mod.load_master()


def test_generate_all_writes_all_platform_manifests(tmp_path: Path, monkeypatch) -> None:
    """generate_all writes each platform manifest under REPO_ROOT/config.output.

    Covers generate.py:103-126 (the full generation loop, json write branch)
    across the codex generator.
    """
    import json as _json

    from shenbi.plugins import generate as gen_mod

    master_data = {
        "name": "t",
        "version": "0.1.0",
        "description": "d",
        "author": "a",
        "skills": ["s1"],
        "platforms": {
            "codex-cli": {
                "format": "codex-cli",
                "output": ".codex-plugin/plugin.json",
                "fields": {"marketplace": "mp", "type": "skill"},
            },
        },
    }
    fake = tmp_path / "master.json"
    fake.write_text(_json.dumps(master_data), encoding="utf-8")
    monkeypatch.setattr(gen_mod, "MASTER_PATH", fake)
    monkeypatch.setattr(gen_mod, "REPO_ROOT", tmp_path)
    assert gen_mod.generate_all() == 0
    assert (tmp_path / ".codex-plugin" / "plugin.json").exists()


def test_generate_all_unknown_format_returns_1(tmp_path: Path, monkeypatch) -> None:
    """An unrecognized platform format -> generate_all returns 1 (covers 110-112)."""
    import json as _json

    from shenbi.plugins import generate as gen_mod

    master_data = {
        "name": "t",
        "version": "0.1.0",
        "description": "d",
        "author": "a",
        "skills": [],
        "platforms": {"weird": {"format": "no-such-format", "output": "x/y.json"}},
    }
    fake = tmp_path / "master.json"
    fake.write_text(_json.dumps(master_data), encoding="utf-8")
    monkeypatch.setattr(gen_mod, "MASTER_PATH", fake)
    monkeypatch.setattr(gen_mod, "REPO_ROOT", tmp_path)
    assert gen_mod.generate_all() == 1


def test_main_delegates_to_generate_all(monkeypatch) -> None:
    """main() returns whatever generate_all returns (covers generate.py:130)."""
    from shenbi.plugins import generate as gen_mod

    monkeypatch.setattr(gen_mod, "generate_all", lambda: 42)
    assert gen_mod.main([]) == 42


# ---------------------------------------------------------------------------
# --check: render and compare only
# ---------------------------------------------------------------------------

_MANIFEST = ".codex-plugin/plugin.json"


def _cli(entry: Callable[..., int], *argv: str) -> int:
    """Run a CLI entry point with an explicit argv."""
    return entry(list(argv))


def _forbid_write(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("--check wrote a file")


def _one_platform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the generator at a tmp master.json with one codex-cli platform."""
    master_data = {
        "name": "t",
        "version": "0.1.0",
        "description": "d",
        "author": "a",
        "skills": ["s1"],
        "platforms": {
            "codex-cli": {
                "format": "codex-cli",
                "output": _MANIFEST,
                "fields": {"marketplace": "mp", "type": "skill"},
            },
        },
    }
    fake = tmp_path / "master.json"
    fake.write_text(json.dumps(master_data), encoding="utf-8")
    monkeypatch.setattr(gen_mod, "MASTER_PATH", fake)
    monkeypatch.setattr(gen_mod, "REPO_ROOT", tmp_path)
    return tmp_path / _MANIFEST


def test_check_names_the_missing_manifest_and_does_not_create_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = _one_platform(tmp_path, monkeypatch)
    monkeypatch.setattr(gen_mod, "safe_write", _forbid_write)

    assert _cli(gen_mod.main, "--check") == 1

    assert _MANIFEST in capsys.readouterr().out
    assert not manifest.parent.exists()  # neither the manifest nor its directory


def test_check_names_the_tampered_manifest_and_does_not_repair_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = _one_platform(tmp_path, monkeypatch)
    assert gen_mod.generate_all() == 0  # generate, then tamper the manifest
    tampered = manifest.read_text(encoding="utf-8").replace('"mp"', '"hacked"')
    assert '"hacked"' in tampered
    manifest.write_text(tampered, encoding="utf-8")
    monkeypatch.setattr(gen_mod, "safe_write", _forbid_write)

    assert _cli(gen_mod.main, "--check") == 1

    assert _MANIFEST in capsys.readouterr().out
    assert manifest.read_text(encoding="utf-8") == tampered


def test_check_current_manifest_exits_0_without_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = _one_platform(tmp_path, monkeypatch)
    assert gen_mod.generate_all() == 0
    current = manifest.read_text(encoding="utf-8")
    inode = manifest.stat().st_ino
    monkeypatch.setattr(gen_mod, "safe_write", _forbid_write)

    assert _cli(gen_mod.main, "--check") == 0

    assert capsys.readouterr().out == ""
    assert manifest.read_text(encoding="utf-8") == current
    assert manifest.stat().st_ino == inode


def test_without_check_still_writes_the_missing_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = _one_platform(tmp_path, monkeypatch)
    assert not manifest.exists()

    assert _cli(gen_mod.main) == 0

    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    assert manifest_data["marketplace"] == "mp"
