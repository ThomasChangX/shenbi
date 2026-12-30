"""Spec #121 T2 lint: staging-bearing checkpoint sites must raise through the helper (red-green)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.lint_staging_checkpoint_sites import (
    HELPER_FILE,
    NON_STAGING_TYPES,
    REPO_ROOT,
    STAGING_TYPES,
    enum_partition_problems,
    scan,
    scan_file,
)

HELPER_SRC = (
    "def _raise_staging_checkpoint(state, step, chapter, project_dir, *, checkpoint_type=None):\n"
    "    cp_type = checkpoint_type if checkpoint_type is not None else step.checkpoint\n"
    "    set_checkpoint(state, cp_type, chapter=chapter)\n"
    "    _mark_staged_for_checkpoint(project_dir, step, chapter)\n"
)
MARK_LINE = "    _mark_staged_for_checkpoint(project_dir, step, chapter)\n"


def test_clean_tree_zero_violations() -> None:
    assert scan() == []


def test_enum_partition_is_complete() -> None:
    assert enum_partition_problems() == []


def test_helper_lives_in_chapter_loop() -> None:
    assert HELPER_FILE.read_text(encoding="utf-8").count("def _raise_staging_checkpoint(") == 1


def test_partition_covers_every_checkpoint_type() -> None:
    from shenbi.pipeline.state import CheckpointType

    assert {m.name for m in CheckpointType} == NON_STAGING_TYPES | STAGING_TYPES
    assert not NON_STAGING_TYPES & STAGING_TYPES


@pytest.mark.parametrize(
    "src",
    [
        "set_checkpoint(state, CheckpointType.STATE_SETTLE, chapter=1)\n",
        "set_checkpoint(state, CheckpointType.CHAPTER_MEMO, chapter=1)\n",
        "set_checkpoint(state, step.checkpoint, chapter=chapter)\n",
        "set_checkpoint(state, CheckpointType.SOME_NEW_MEMBER, chapter=1)\n",
        "machine.set_checkpoint(state, CheckpointType.STATE_SETTLE, chapter=1)\n",
        "set_checkpoint(state, checkpoint_type=CheckpointType.STATE_SETTLE, chapter=1)\n",
        "set_checkpoint(state)\n",
    ],
)
def test_red_staging_or_unknown_type_outside_helper(src: str) -> None:
    out = scan_file(src, "x.py")
    assert len(out) == 1, out
    assert "set_checkpoint" in out[0] and "_raise_staging_checkpoint" in out[0]


@pytest.mark.parametrize("member", sorted(NON_STAGING_TYPES))
def test_green_non_staging_types(member: str) -> None:
    assert scan_file(f"set_checkpoint(state, CheckpointType.{member}, chapter=1)\n", "x.py") == []


def test_green_inside_helper_with_direct_statements() -> None:
    src = HELPER_SRC + "\n\ndef outside():\n    _raise_staging_checkpoint(s, st, 1, p)\n"
    assert scan_file(src, "x.py", helper_module=True) == []


def test_red_helper_whose_mark_is_conditional() -> None:
    src = HELPER_SRC.replace(MARK_LINE, "    if mark:\n" + "    " + MARK_LINE)
    out = scan_file(src, "x.py", helper_module=True)
    assert any("set_checkpoint" in v for v in out), out


def test_red_helper_defined_outside_chapter_loop() -> None:
    out = scan_file(HELPER_SRC, "x.py")
    assert any("must live only" in v for v in out), out


def test_red_alias_import() -> None:
    out = scan_file("from shenbi.pipeline.machine import set_checkpoint as sc\n", "x.py")
    assert any("alias import" in v for v in out), out


def test_red_helper_with_two_raises() -> None:
    src = HELPER_SRC.replace(
        MARK_LINE, MARK_LINE + "    set_checkpoint(state, cp_type, chapter=chapter)\n"
    )
    out = scan_file(src, "x.py", helper_module=True)
    assert any("exactly one" in v for v in out), out


def test_real_source_mutation_is_caught_on_the_mutated_line() -> None:
    cli_py = REPO_ROOT / "src/shenbi/orchestration/checkpoint_flow.py"
    text = cli_py.read_text(encoding="utf-8")
    needle = "_raise_staging_checkpoint("
    first = text.index(needle)
    mutated = text[:first] + "set_checkpoint(" + text[first + len(needle) :]
    out = scan_file(mutated, str(cli_py))
    assert len(out) == 1, out
    assert f":{text[:first].count(chr(10)) + 1}:" in out[0], out


def test_lint_is_wired_into_justfile() -> None:
    justfile = (REPO_ROOT / "justfile").read_text(encoding="utf-8")
    assert "lint_staging_checkpoint_sites.py" in justfile


@pytest.mark.parametrize(
    "src",
    [
        "sc = set_checkpoint\n",  # alias
        "import functools\nraise_later = functools.partial(set_checkpoint, s, t)\n",
        "register_callback(set_checkpoint)\n",  # callback argument
        "callee = machine.set_checkpoint\n",  # attribute read
    ],
)
def test_red_set_checkpoint_referenced_as_a_value(src: str) -> None:
    out = scan_file(src, "x.py")
    assert len(out) == 1, out
    assert "referenced as a value" in out[0]


def test_green_plain_import_and_direct_call() -> None:
    src = (
        "from shenbi.pipeline.machine import set_checkpoint\n"
        "set_checkpoint(state, CheckpointType.NONE)\n"
    )
    assert scan_file(src, "x.py") == []


def test_scan_raises_on_a_missing_root_instead_of_passing_empty() -> None:
    with pytest.raises(FileNotFoundError):
        scan([Path("/nonexistent-root-for-lint-test")])
