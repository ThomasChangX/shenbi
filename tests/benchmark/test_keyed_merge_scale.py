"""Synthetic-scale growth check for the checkpoint keyed merge.

Acceptance: between N=200 and N=2000 live rows the empirical growth exponent
of the staged-priority merge is at most 1.25, and no live row triggers a
``has_markdown_row`` scan of the merged table.

The exponent is taken on an OPERATION COUNT, not wall time, so it does not
jitter on CI. One operation = one table-line parse (a
``truth_io.split_table_cells`` call) made during the merge. The per-row form
this replaces re-parsed the whole merged table for every live row, so its
count grew with N^2 (exponent 2); a merge that parses each line a constant
number of times grows with N (exponent 1). Wall-clock times are printed for
information only.

Scale pair: the staged snapshot and live both carry N rows under the same N
keys (staged wins), plus a FIXED number of live-only rows (written to live
after staging), so the appended rows add a constant and not a second growing
dimension.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

import pytest

from shenbi.pipeline import checkpoint, truth_io

pytestmark = pytest.mark.benchmark

_KEY = "章节"
_HEADER = "| 章节 | 一句话事件 | 出场角色 |\n|---|---|---|\n"
_LIVE_ONLY = 5
_SCALES = (200, 2000)
_MAX_EXPONENT = 1.25

_merge: Callable[[str, str, str], str] = checkpoint._merge_staged_rows_keyed


def _rows(first: int, count: int, text: str) -> str:
    return "".join(f"| 第{i}章 | {text}{i} | 角色{i % 7} |\n" for i in range(first, first + count))


def _scale_pair(n: int) -> tuple[str, str]:
    staged = _HEADER + _rows(1, n, "定稿")
    live = _HEADER + _rows(1, n, "旧稿") + _rows(n + 1, _LIVE_ONLY, "仅live")
    return staged, live


def _data_rows(text: str) -> list[str]:
    rows = []
    for line in text.split("\n"):
        cells = truth_io.split_table_cells(line)
        if cells is not None and not truth_io.is_separator_row(cells) and cells[0] != "章节":
            rows.append(line)
    return rows


@pytest.fixture
def line_parses(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count every table-line parse made while the fixture is active."""
    counter = {"n": 0}
    real = truth_io.split_table_cells

    def counting(line: str) -> list[str] | None:
        counter["n"] += 1
        return real(line)

    monkeypatch.setattr(truth_io, "split_table_cells", counting)
    return counter


@pytest.fixture
def full_scans(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count ``has_markdown_row`` calls: each one scans the whole merged table."""
    counter = {"n": 0}
    real = truth_io.has_markdown_row

    def counting(existing: str, new_row: str, key_name: str) -> bool:
        counter["n"] += 1
        return real(existing, new_row, key_name)

    monkeypatch.setattr(truth_io, "has_markdown_row", counting)
    return counter


def test_merge_does_not_scan_the_table_per_live_row(
    line_parses: dict[str, int], full_scans: dict[str, int]
) -> None:
    staged, live = _scale_pair(_SCALES[1])
    merged = _merge(staged, live, _KEY)

    assert full_scans["n"] == 0, "a live row must not trigger a has_markdown_row full scan"
    # Staged rows win; the live-only rows are appended; nothing of live's older text survives.
    rows = _data_rows(merged)
    assert len(rows) == _SCALES[1] + _LIVE_ONLY
    assert all("定稿" in r for r in rows[: _SCALES[1]])
    assert all("仅live" in r for r in rows[_SCALES[1] :])
    assert "旧稿" not in merged


def test_growth_exponent_between_200_and_2000_is_at_most_1_25(line_parses: dict[str, int]) -> None:
    readings = []
    for n in _SCALES:
        staged, live = _scale_pair(n)
        line_parses["n"] = 0
        started = time.perf_counter()
        _merge(staged, live, _KEY)
        elapsed = time.perf_counter() - started
        readings.append((n, line_parses["n"], elapsed))

    (n_small, ops_small, secs_small), (n_large, ops_large, secs_large) = readings
    exponent = math.log(ops_large / ops_small) / math.log(n_large / n_small)
    print(
        f"\nkeyed merge scale: N={n_small} ops={ops_small} {secs_small * 1000:.1f}ms; "
        f"N={n_large} ops={ops_large} {secs_large * 1000:.1f}ms; "
        f"exponent={exponent:.3f} (limit {_MAX_EXPONENT})"
    )
    assert exponent <= _MAX_EXPONENT
