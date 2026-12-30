"""Byte parity of the checkpoint keyed merge with the per-row reference form.

``_merge_staged_rows_keyed`` used to call ``has_markdown_row`` once per live
row, each call scanning the whole merged table. It now judges each live row
against a key set collected up front. The output must stay byte-identical to
the per-row form, including the corner cases where that form's behaviour is
accidental: a staged snapshot with no (or one) table line, rows without a key
column or with empty keys, a key column that is redefined by the first rows
appended, CRLF and trailing-whitespace rows. :func:`_reference` is the old
algorithm verbatim; every case asserts ``merge == reference``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from shenbi.pipeline import checkpoint, truth_io
from shenbi.truth_format import split_frontmatter

_merge: Callable[[str, str, str], str] = checkpoint._merge_staged_rows_keyed

_FM = "---\ntype: truth\n---\n\n"


def _reference(staged_text: str, live_text: str, key_field: str) -> str:
    """The per-row form: for every live table row, scan the merged table; upsert when absent."""
    staged_fm, _ = split_frontmatter(staged_text.lstrip())
    live_fm, _ = split_frontmatter(live_text.lstrip())
    if not staged_fm and live_fm:
        staged_text = live_fm.rstrip("\n") + "\n\n" + staged_text.lstrip("\n")
    merged = staged_text
    for line in live_text.split("\n"):
        cells = truth_io.split_table_cells(line)
        if cells is None or truth_io.is_separator_row(cells):
            continue
        if not truth_io.has_markdown_row(merged, line, key_field):
            merged = truth_io.upsert_markdown_row(merged, line, key_field)
    return merged


_HEADER = "| 章节 | 一句话事件 |\n|---|---|---|\n"

_CASES = [
    pytest.param(
        _HEADER + "| 1 | 定稿甲 |\n| 2 | 定稿乙 |\n| 3 | 定稿丙 |\n",
        _HEADER + "| 1 | 旧甲 |\n| 2 | 旧乙 |\n| 3 | 旧丙 |\n| 4 | 仅live |\n",
        "章节",
        id="staged_wins_live_only_appended",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 9 | 第一条 |\n| 9 | 第二条 |\n|  9  | 第三条 |\n| 1 | 旧 |\n",
        "章节",
        id="duplicate_missing_key",
    ),
    pytest.param(
        "| 角色A | 角色B | 关系 |\n|---|---|---|\n| 阿烬 | 沉砚 | 对峙 |\n",
        "| 角色A | 角色B | 关系 |\n|---|---|---|\n| 阿烬 | 沉砚 | 敌对 |\n| 无键行 |\n| 甲 | 乙 |\n",
        "角色A,角色B",
        id="composite_key_and_rows_missing_the_key_column",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "|  | 空键一 |\n|  | 空键二 |\n|   |   |   |\n",
        "章节",
        id="empty_key_cells_append_without_dedup",
    ),
    pytest.param(
        "| 1 | 甲 |\n", _FM + "| 1 | 旧 |\n| 2 | 新 |\n", "章节", id="frontmatter_only_in_live"
    ),
    pytest.param(
        _FM + "| 1 | 甲 |\n", "| 1 | 旧 |\n| 2 | 新 |\n", "章节", id="frontmatter_only_in_staged"
    ),
    pytest.param(
        _FM + "| 1 | 甲 |\n", _FM + "| 1 | 甲 |\n| 2 | 新 |\n", "章节", id="frontmatter_in_both"
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n", _HEADER + "| 1 | 甲 |\n| 1 | 甲 |\n", "章节", id="identical_rows"
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        "| 章节 | 一句话事件 |\n|---|---|\n| 1 | 旧 |\n",
        "章节",
        id="live_reemits_header_and_separator",
    ),
    pytest.param(
        "# 矩阵\n\n正文一段。\n",
        _HEADER + "| 1 | 甲 |\n| 2 | 乙 |\n| 3 | 丙 |\n",
        "章节",
        id="staged_without_any_table_line",
    ),
    pytest.param(
        "| 章节 | 事件 |\n",
        "| x | 事件 |\n| 事件 | y |\n| a | b |\n",
        "事件",
        id="single_table_line_whose_key_column_moves_to_first",
    ),
    pytest.param(
        "| 角色 | 台词 |\n|---|---|\n| 阿烬 | 一句 |\n\n" + _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 1 | 旧 |\n| 2 | 新 |\n",
        "章节",
        id="second_table_is_the_keyed_one",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n| 2 | 乙 | 多一格 |\n",
        _HEADER + "| 3 | 丙 | 多一格 |\n| 2 | 旧 |\n",
        "章节",
        id="ragged_rows",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 1 | 旧稿 |\r\n| 5 | 新行 |\r\n",
        "章节",
        id="crlf_live_rows",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 1 |   旧稿   |\n| 6 |   新行   |\n",
        "章节",
        id="trailing_whitespace_cells",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        "# 标题\n正文\n- 列表项\n" + _HEADER + "| 7 | 新 |\n## 第8章状态增量\n- 项\n",
        "章节",
        id="live_non_table_lines_are_not_merged",
    ),
    pytest.param(_HEADER, _HEADER + "| 1 | 甲 |\n| 1 | 乙 |\n", "章节", id="header_only_staged"),
    pytest.param("", "| 1 | 甲 |\n| 1 | 乙 |\n| 章节 | x |\n", "章节", id="empty_staged"),
]


@pytest.mark.parametrize(("staged", "live", "key"), _CASES)
def test_merge_matches_the_per_row_form(staged: str, live: str, key: str) -> None:
    assert _merge(staged, live, key) == _reference(staged, live, key)


def _snapshot_examples(root: Path) -> dict[Path, bytes]:
    """Every file under ``root``, by path and content."""
    return {path: path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def _restore_examples(snapshot: dict[Path, bytes]) -> None:
    """Rewrite the snapshotted files that are gone. Nothing else is touched."""
    for path, data in snapshot.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def _examples_dir() -> Path | None:
    """The directory of ``settings.database``, or ``None`` when it is not on disk.

    That is the example database the property test below replays from before it
    generates. Where it lives is Hypothesis's call: ``HYPOTHESIS_STORAGE_DIRECTORY``
    when that is set, else a ``.hypothesis`` directory under the working
    directory. So this asks Hypothesis instead of deriving a path from this
    file: the two disagree whenever pytest runs from another directory, and a
    guard watching a directory nothing replays from puts back nothing, without
    a word.
    """
    return getattr(getattr(settings.default, "database", None), "path", None)


_EXAMPLES = _examples_dir()

#: What the database held when pytest imported this module. Collection imports
#: every module on every worker before any of them runs a test, so this predates
#: the replay on every worker; a snapshot at module setup would not. (A worker
#: replacing a crashed one imports late, and finds what the replay left.)
_AS_IMPORTED = {} if _EXAMPLES is None else _snapshot_examples(_EXAMPLES)

#: The Hypothesis profile of this session, read at import for the same reason:
#: before any test could switch it. The child pytest in the end-to-end test
#: below has to run the property test under this very profile.
_PROFILE_AT_IMPORT = settings.get_current_profile_name()


@pytest.fixture(autouse=True, scope="module")
def _keep_committed_examples() -> Iterator[None]:
    """Put the committed Hypothesis examples back once this module is done.

    The replay is why the examples are committed; the deletion that follows it
    is not: a checkout that ran the property test below ended with its 28
    tracked example files gone. At module teardown — after a failure too —
    rewrite exactly what vanished, from the snapshot taken at import. Files
    Hypothesis wrote in the meantime (a fresh counterexample) stay where it put
    them.
    """
    yield
    _restore_examples(_AS_IMPORTED)


def test_restore_puts_back_only_what_vanished(tmp_path: Path) -> None:
    """What a passing replay takes — the entry and the key directory it
    emptied — comes back byte for byte; what a failing replay writes stays,
    so a fresh counterexample still reaches the next commit.
    """
    examples = tmp_path / "examples"
    kept = examples / "primary" / "kept"
    gone = examples / "secondary" / "gone"
    for path in (kept, gone):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\x00" + path.name.encode())
    snapshot = _snapshot_examples(examples)

    gone.unlink()  # the passing replay
    gone.parent.rmdir()  # ... and the key directory it emptied
    fresh = examples / "primary" / "fresh"
    fresh.write_bytes(b"fresh counterexample")
    _restore_examples(snapshot)

    assert _snapshot_examples(examples) == snapshot | {fresh: b"fresh counterexample"}


def _entries(snapshot: dict[Path, bytes]) -> dict[Path, bytes]:
    """The examples in a snapshot: what sits under a key directory. A file
    lying loose in the database's root (the tracked ``.gitkeep``) is none.
    """
    return {path: data for path, data in snapshot.items() if path.parent != _EXAMPLES}


def _is_checkout_database(request: pytest.FixtureRequest) -> bool:
    """Whether the database Hypothesis handed this session is the one this
    repository commits, under its root: the one the property test replays the
    committed examples from. Only to tell it from a database the operator
    pointed Hypothesis at; which directory the guard watches stays
    ``_examples_dir()``'s call.
    """
    committed = request.config.rootpath / ".hypothesis" / "examples"
    return _EXAMPLES is not None and _EXAMPLES.resolve() == committed.resolve()


#: The committed example database under ``.hypothesis/examples`` (from commit
#: 534fac35): each key directory and how many example files it holds. The
#: key-index directory has two entries, the property test's primary database
#: one counterexample, and its secondary database 25 covering examples.
_COMMITTED_EXAMPLES: dict[str, int] = {
    "04e6b3400353b141": 2,
    "08d728237525ab4e": 1,
    "a3c9641130eb7cd9": 25,
}


def _example_manifest(snapshot: dict[Path, bytes]) -> dict[str, int]:
    """Key directory name -> number of example files in a snapshot."""
    counts: dict[str, int] = {}
    for path in _entries(snapshot):
        key_dir = path.parent.name
        counts[key_dir] = counts.get(key_dir, 0) + 1
    return counts


def _worker_restart_allowed(config: pytest.Config) -> bool:
    """Whether this pytest run may replace a crashed xdist worker.

    pytest-xdist 3.8.0's own rule for ``--max-worker-restart``: the given
    value when set (zero disables restarts), otherwise ``numprocesses * 4``
    when distributing, otherwise no restart. Only a replacement worker imports
    this module after another worker has already replayed the examples away.
    A worker does not keep ``numprocesses`` in its options; it is identified
    by ``workerinput``.
    """
    max_restarts = config.getoption("maxworkerrestart", default=None)
    if max_restarts is not None:
        return int(max_restarts) > 0
    return bool(config.getoption("numprocesses", default=None)) or bool(
        getattr(config, "workerinput", None)
    )


def test_the_guard_watches_the_database_hypothesis_hands_the_property_test(
    request: pytest.FixtureRequest,
) -> None:
    """One rule for where the example database is, and it is Hypothesis's; and
    when that is this checkout's own database, it held the committed examples
    at import (unless a distributed run may import late in a replacement
    worker).

    The guard asks ``settings.database`` where that is. A path derived from
    this file instead parts ways with it whenever pytest runs from another
    directory or ``HYPOTHESIS_STORAGE_DIRECTORY`` is set, and the guard then
    puts back nothing, without a word. The end-to-end test below skips a
    database that is not this checkout's and holds no examples; these two
    assertions keep a misdirected guard, or one with nothing to put back,
    from slipping through that skip.
    """
    assert _examples_dir() == _EXAMPLES
    if _is_checkout_database(request) and not _worker_restart_allowed(request.config):
        manifest = _example_manifest(_AS_IMPORTED)
        assert manifest == _COMMITTED_EXAMPLES, (
            f"{_EXAMPLES} held {manifest} when pytest imported this module, "
            f"not the committed {_COMMITTED_EXAMPLES}"
        )


#: The property test's name, for the child pytest below to select.
_PROPERTY_TEST = "test_merge_matches_the_per_row_form_on_random_tables"

#: Seconds the child pytest gets. Under every recipe that runs this module the
#: parent's own timeout is 60 s or more; the child has to fail first, as a test
#: failure rather than a killed worker.
_CHILD_TIMEOUT_S = 45.0

#: The child pytest's reporter, written next to the private database copy. It
#: has the child say so itself which profile it ran under and where its
#: database was, as the child's own pytest and Hypothesis see them, and how
#: many database files were left when the test's call phase ended: after the
#: replay consumed the entries and before the module guard restores them.
_REPORTER = '''\
import json
from pathlib import Path

from hypothesis import settings

_FILES_AT_CALL = None


def pytest_runtest_logreport(report):
    """How many database files were left when the test's call phase ended."""
    global _FILES_AT_CALL
    if report.when != "call":
        return
    database = getattr(settings.default, "database", None)
    path = getattr(database, "path", None)
    if path is not None:
        _FILES_AT_CALL = sum(1 for p in Path(path).rglob("*") if p.is_file())


def pytest_sessionfinish(session, exitstatus):
    """The child's last word: profile, database and replay consumption."""
    database = getattr(settings.default, "database", None)
    path = getattr(database, "path", None)
    Path(__file__).with_name("session.json").write_text(
        json.dumps(
            {
                "profile": settings.get_current_profile_name(),
                "profile_option": session.config.getoption("hypothesis_profile"),
                "database": None if path is None else str(path),
                "files_at_call": _FILES_AT_CALL,
            }
        ),
        encoding="utf-8",
    )
'''


@pytest.mark.parametrize(
    "by_variable", [True, False], ids=["storage_variable", "working_directory"]
)
def test_a_pytest_run_of_the_property_test_leaves_the_example_database_as_it_found_it(
    tmp_path: Path, request: pytest.FixtureRequest, by_variable: bool
) -> None:
    """End to end, seen from outside pytest: a run of the property test, under
    this session's Hypothesis profile and against the database this test points
    it at, leaves that database byte for byte as it found it.

    No test in this module can see that: the guard puts the examples back at
    module teardown, after they are done. So this runs the property test in a
    second pytest, against a private copy of the database (the live one may be
    mid-replay on another xdist worker). The child runs from outside the
    repository, and the copy sits where Hypothesis looks for its database
    there: under ``HYPOTHESIS_STORAGE_DIRECTORY`` when that is set, else under
    the working directory. The guard has to follow Hypothesis there to find
    it, and the child has to replay under the profile this session runs: a
    child that read another database would leave the copy as it found it
    without any guard at all, and a child under another profile replays with
    another budget and deadline than the run it stands in for. So the child
    reports both, and both are checked. An empty copy would prove nothing
    either; when the database is this checkout's own and held no examples,
    that is a failure only when ``--max-worker-restart=0`` forbids replacing
    a crashed worker; an unset or positive option may import this module late
    in a replacement worker, and a database the operator pointed Hypothesis
    at may be empty.
    """
    if _EXAMPLES is None:
        pytest.skip("settings.database is not kept on disk in this session")
    if not _entries(_AS_IMPORTED):
        if _is_checkout_database(request):
            max_restarts = request.config.getoption("maxworkerrestart", default=None)
            if max_restarts is not None and int(max_restarts) == 0:
                pytest.fail(
                    f"{_EXAMPLES} is this checkout's example database and held no examples when "
                    "pytest imported this module: the guard has nothing to put back"
                )
        pytest.skip(f"{_EXAMPLES} held no examples when pytest imported this module")
    home = tmp_path / ("storage" if by_variable else ".hypothesis")
    examples = home / "examples"
    seeded = {}
    for path, data in _AS_IMPORTED.items():
        target = examples / path.relative_to(_EXAMPLES)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        seeded[target] = data
    reporter = tmp_path / "example_guard_reporter.py"
    reporter.write_text(_REPORTER, encoding="utf-8")
    # The child is a session of its own: drop this process's xdist identity and
    # coverage hooks, as tests/unit/test_xdist_scheduler_fix.py does. Where it
    # keeps its database is this test's call, not the operator's: an inherited
    # HYPOTHESIS_STORAGE_DIRECTORY would pull the child off the copy above.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTEST", "COV_CORE_")) and k != "HYPOTHESIS_STORAGE_DIRECTORY"
    }
    if by_variable:
        env["HYPOTHESIS_STORAGE_DIRECTORY"] = str(home)
    # The child finds the reporter on its path; this session's PYTHONPATH, if any, stays after it.
    env["PYTHONPATH"] = str(tmp_path) + (
        os.pathsep + env["PYTHONPATH"] if "PYTHONPATH" in env else ""
    )
    # pytest's dest name for --hypothesis-profile, which this session was given.
    profile = request.config.getoption("hypothesis_profile", default=None)

    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{Path(__file__).resolve()}::{_PROPERTY_TEST}",
            "-c",
            str(request.config.inipath),
            "-p",
            "example_guard_reporter",
            "-p",
            "no:xdist",
            "-p",
            "no:randomly",
            "-p",
            "no:cacheprovider",
            "-q",
            *([f"--hypothesis-profile={profile}"] if profile else []),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=_CHILD_TIMEOUT_S,
        check=False,
    )
    session_path = tmp_path / "session.json"

    assert run.returncode == 0, run.stdout + run.stderr
    assert session_path.exists(), run.stdout + run.stderr
    session: dict[str, object] = json.loads(session_path.read_text(encoding="utf-8"))
    assert session["profile"] == _PROFILE_AT_IMPORT, session
    assert session["profile_option"] == profile, session
    assert session["database"] is not None, session
    assert Path(str(session["database"])).resolve() == examples.resolve(), session
    files_at_call = session["files_at_call"]
    assert isinstance(files_at_call, int), session
    # The child passed, so the replayed entries were not INTERESTING and the
    # replay consumed them; the call phase ends before the module guard puts
    # them back. If the property test's source drifted, no seeded entry is
    # found under the new key and nothing is consumed.
    assert files_at_call < len(seeded), session
    assert _snapshot_examples(examples) == seeded


_LINES = [
    "| 章节 | 事件 |",
    "| 事件 | 章节 |",
    "| 角色A | 角色B | 关系 |",
    "|---|---|---|",
    "| --- | --- |",
    "| --- | --- | --- |",
    "| 章节 | 事件 |",  # repeated header line
    "| 第1章 | 甲 |",
    "| 第1章 | 乙 |",
    "| 第 1 章 | 丙 |",
    "| 第2章 |",
    "| 第2章 | 丁 | 戊 |",
    "|  | 空 |",
    "|   |   |   |",
    "| 角色A | 角色B |",
    "| 阿烬 | 沉砚 | 对峙 |",
    "| 阿烬 | 沉砚 | 敌对 |",
    "| 阿烬 | 沉砚 |",
    "",
    "# 标题",
    "## 第3章状态增量",
    "正文一行",
    "- bullet: x",
    "---",
    "type: truth",
]
_texts = st.lists(st.sampled_from(_LINES), min_size=0, max_size=14).map("\n".join)
_keys = st.sampled_from(["章节", "事件", "角色A,角色B", "关系"])


@given(staged=_texts, live=_texts, key=_keys)
@settings(max_examples=400)
@pytest.mark.property
def test_merge_matches_the_per_row_form_on_random_tables(staged: str, live: str, key: str) -> None:
    assert _merge(staged, live, key) == _reference(staged, live, key)


#: A header whose separator sits below a gap of non-table lines. Markdown
#: renders no table for it, but a truth file can carry one (an LLM-authored
#: first write, a hand edit); new rows must still join the table body — below
#: the separator — and keys must still be judged by the header's column.
_GAP_CASES = [
    pytest.param(
        "| 章节 | 事件 |\n\n|---|---|\n",
        "| 第1章 | 甲 |\n| 第1章 | 乙 |\n",
        "事件",
        "| 章节 | 事件 |\n\n|---|---|\n| 第1章 | 甲 |\n| 第1章 | 乙 |\n",
        id="blank_line_between_header_and_separator",
    ),
    pytest.param(
        "| 章节 | 事件 |\n\n\n|---|---|\n",
        "| 第1章 | 甲 |\n| 第1章 | 乙 |\n",
        "事件",
        "| 章节 | 事件 |\n\n\n|---|---|\n| 第1章 | 甲 |\n| 第1章 | 乙 |\n",
        id="two_blank_lines_between_header_and_separator",
    ),
    pytest.param(
        "| 章节 | 事件 |\n（事件按章排列）\n|---|---|\n",
        "| 第1章 | 甲 |\n| 第1章 | 乙 |\n",
        "事件",
        "| 章节 | 事件 |\n（事件按章排列）\n|---|---|\n| 第1章 | 甲 |\n| 第1章 | 乙 |\n",
        id="text_line_between_header_and_separator",
    ),
    pytest.param(
        "| 章节 | 事件 |\n\n|---|---|\n| 第1章 | 定稿 |\n\n## 备注\n正文\n",
        "| 第1章 | 旧 |\n| 第2章 | 仅live |\n",
        "章节",
        "| 章节 | 事件 |\n\n|---|---|\n| 第1章 | 定稿 |\n| 第2章 | 仅live |\n\n## 备注\n正文\n",
        id="new_rows_join_the_body_below_existing_rows",
    ),
]


@pytest.mark.parametrize(("staged", "live", "key", "expected"), _GAP_CASES)
def test_new_rows_land_below_the_separator_across_a_header_gap(
    staged: str, live: str, key: str, expected: str
) -> None:
    """Both forms keep every live-only key, below the separator. Parity alone
    would not tell: it holds as well when both forms drop the row.
    """
    assert _merge(staged, live, key) == expected
    assert _reference(staged, live, key) == expected


def test_commit_staging_keeps_live_only_keys_below_the_separator(tmp_path: Path) -> None:
    """SDD #21 R3 commit half on a gapped table: the staged snapshot carries
    no row for the live-only keys, and the commit keeps each of them, in the
    table body.
    """
    live = tmp_path / "truth" / "events.md"
    live.parent.mkdir(parents=True)
    live.write_text(
        "| 章节 | 事件 |\n\n|---|---|\n| 第1章 | 甲 |\n| 第1章 | 乙 |\n", encoding="utf-8"
    )
    staged = tmp_path / "staging" / "truth" / "events.md"
    staged.parent.mkdir(parents=True)
    staged.write_text("| 章节 | 事件 |\n\n|---|---|\n", encoding="utf-8")
    (tmp_path / "staging" / ".staging-meta.json").write_text(
        json.dumps({"truth/events.md": {"update_mode": "append_dedup", "key_field": "事件"}}),
        encoding="utf-8",
    )

    checkpoint.commit_staging(tmp_path, ["truth/events.md"])

    assert live.read_text(encoding="utf-8") == (
        "| 章节 | 事件 |\n\n|---|---|\n| 第1章 | 甲 |\n| 第1章 | 乙 |\n"
    )
