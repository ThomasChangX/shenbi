"""Spec #94 T5: line-reference lint keeps ``src/shenbi/`` free of ``file.py:N`` anchors."""

from __future__ import annotations

import io
from collections.abc import Mapping
from contextlib import redirect_stderr
from pathlib import Path

import pytest

import tools.lint_line_refs as lint
from tools.lint_line_refs import EXEMPTIONS, REASON_MIN_LEN, line_refs, lint_dir

SRC = lint.DEFAULT_ROOT
REASON = "kept on purpose: the target has no stable symbol yet"


def _tree(tmp_path: Path, text: str, rel: str = "pkg/mod.py") -> Path:
    """Write *text* as the only file of a lint root; return the root."""
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return tmp_path


def _lint(root: Path, exemptions: Mapping[tuple[str, int], str] | None = None) -> list[str]:
    """Lint a scratch tree. The real EXEMPTIONS never carry over to it."""
    return lint_dir(root, {} if exemptions is None else exemptions)


# --- Detection: every documented form is flagged ---


def test_single_line_reference_is_flagged(tmp_path: Path) -> None:
    problems = _lint(_tree(tmp_path, "# see shared.py:113\n"))
    assert len(problems) == 1
    assert "shared.py:113" in problems[0]


def test_line_range_is_flagged(tmp_path: Path) -> None:
    problems = _lint(_tree(tmp_path, "# g3.py:144-162\n"))
    assert len(problems) == 1
    assert "g3.py:144-162" in problems[0]


def test_chained_lines_are_one_reference(tmp_path: Path) -> None:
    problems = _lint(_tree(tmp_path, "# revision_router.py:90/:102/:120\n"))
    assert len(problems) == 1
    assert "revision_router.py:90/:102/:120" in problems[0]


def test_path_prefixed_reference_is_flagged(tmp_path: Path) -> None:
    problems = _lint(_tree(tmp_path, "# tools/gate_power_replay.py:110\n"))
    assert len(problems) == 1
    assert "tools/gate_power_replay.py:110" in problems[0]


def test_two_references_on_one_line_are_one_violation(tmp_path: Path) -> None:
    problems = _lint(_tree(tmp_path, "# a.py:1 and b.py:2\n"))
    assert len(problems) == 1
    assert "a.py:1" in problems[0]
    assert "b.py:2" in problems[0]


def test_docstring_reference_is_flagged(tmp_path: Path) -> None:
    problems = _lint(_tree(tmp_path, '"""Doc.\n\nSee c.py:3.\n"""\n'))
    assert len(problems) == 1
    assert "pkg/mod.py:3" in problems[0]


def test_subdirectory_file_is_reported_relative_to_root(tmp_path: Path) -> None:
    problems = _lint(_tree(tmp_path, "# ok\n# d.py:4\n", rel="pkg/sub/mod.py"))
    assert len(problems) == 1
    assert problems[0].startswith("pkg/sub/mod.py:2:")


def test_symbol_reference_passes(tmp_path: Path) -> None:
    assert _lint(_tree(tmp_path, "# see gate_G3 in gates/g3.py\n")) == []


def test_bare_line_number_passes(tmp_path: Path) -> None:
    assert _lint(_tree(tmp_path, "# module docstring :1-2\n")) == []


def test_non_py_file_is_not_scanned(tmp_path: Path) -> None:
    assert _lint(_tree(tmp_path, "a.py:3\n", rel="notes.md")) == []


def test_line_refs_returns_matches_in_order() -> None:
    assert line_refs("x.py:1 b.py:2-3 c.py:4/:5") == ["x.py:1", "b.py:2-3", "c.py:4/:5"]


def test_missing_root_raises_instead_of_passing_vacuously(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        lint_dir(tmp_path / "absent")


# --- Exemptions: explicit, reasoned, and loud when stale ---


def test_exempted_line_passes(tmp_path: Path) -> None:
    root = _tree(tmp_path, "# shared.py:113\n")
    assert _lint(root, {("pkg/mod.py", 1): REASON}) == []


def test_exemption_covers_only_its_line(tmp_path: Path) -> None:
    root = _tree(tmp_path, "# a.py:1\n# b.py:2\n")
    problems = _lint(root, {("pkg/mod.py", 1): REASON})
    assert len(problems) == 1
    assert "b.py:2" in problems[0]


def test_stale_exemption_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path, "# no reference here\n")
    problems = _lint(root, {("pkg/mod.py", 1): REASON})
    assert len(problems) == 1
    assert "stale exemption" in problems[0]


def test_exemption_needs_a_reason(tmp_path: Path) -> None:
    root = _tree(tmp_path, "# a.py:1\n")
    problems = _lint(root, {("pkg/mod.py", 1): "too short"})
    assert len(problems) == 1
    assert "lacks a reason" in problems[0]


# --- Exit-code contract of main() ---


def test_main_exits_0_on_the_real_tree() -> None:
    err = io.StringIO()
    with redirect_stderr(err):
        code = lint.main()
    assert code == 0, err.getvalue()


def test_main_exits_1_and_names_the_line_on_a_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lint, "DEFAULT_ROOT", _tree(tmp_path, "# a.py:1\n"))
    monkeypatch.setattr(lint, "EXEMPTIONS", {})
    err = io.StringIO()
    with redirect_stderr(err):
        code = lint.main()
    assert code == 1
    assert "pkg/mod.py:1: line-number reference 'a.py:1'" in err.getvalue()


def test_main_exits_2_on_a_missing_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lint, "DEFAULT_ROOT", tmp_path / "absent")
    err = io.StringIO()
    with redirect_stderr(err):
        code = lint.main()
    assert code == 2
    assert "cannot scan" in err.getvalue()


def test_main_exits_2_on_an_undecodable_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "src"
    root.mkdir()
    (root / "bad.py").write_bytes(b"# \xff\xfe\n")
    monkeypatch.setattr(lint, "DEFAULT_ROOT", root)
    monkeypatch.setattr(lint, "EXEMPTIONS", {})
    err = io.StringIO()
    with redirect_stderr(err):
        code = lint.main()
    assert code == 2
    assert "cannot scan" in err.getvalue()


# --- The real tree ---


def test_lint_passes_on_real_src() -> None:
    """``src/shenbi/`` carries no line-number reference outside EXEMPTIONS."""
    assert lint_dir(SRC) == [], (
        "A comment or docstring under src/shenbi/ points at code by line number. "
        "Name the function or class instead, or add a reasoned entry to "
        "EXEMPTIONS in tools/lint_line_refs.py."
    )


def test_every_exemption_still_points_at_a_real_reference() -> None:
    for rel, lineno in EXEMPTIONS:
        lines = (SRC / rel).read_text(encoding="utf-8").splitlines()
        assert line_refs(lines[lineno - 1]), f"stale exemption {rel}:{lineno}"


def test_every_exemption_carries_a_reason() -> None:
    for key, reason in EXEMPTIONS.items():
        assert len(reason.strip()) >= REASON_MIN_LEN, f"reason too short: {key}"
