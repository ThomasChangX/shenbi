"""spec #31 T3 (F113 residual): scored_by provenance 三值 (file/interactive/subagent)."""

from __future__ import annotations

import pytest

from shenbi.contracts.enums import ALL_ENUMS, ScoredBy


def test_scored_by_in_all_enums() -> None:
    assert ALL_ENUMS["ScoredBy"] == ScoredBy


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"subagent": True}, "subagent"),
        ({"interactive": True}, "interactive"),
        ({}, "file"),
        ({"subagent": True, "interactive": True}, "subagent"),
    ],
)
def test_scored_by_three_values(flags: dict[str, bool], expected: str) -> None:
    from shenbi.scoring import _resolve_scored_by

    assert _resolve_scored_by(**flags) == expected
