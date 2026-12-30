from __future__ import annotations

import statistics

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from shenbi.skill_utils.style_learning.compute_stats import (
    compute_percentiles,
    compute_sentence_stats,
)

sorted_pos_ints = st.lists(st.integers(min_value=1, max_value=999), min_size=1, max_size=60).map(
    sorted
)


@given(sorted_pos_ints)
@settings(max_examples=200, deadline=None)
def test_p50_matches_linear_interpolated_median(vs: list[int]) -> None:
    """P50 uses linear interpolation, so it equals statistics.median for any n."""
    pct = compute_percentiles(vs)
    assert pct["P50"] == pytest.approx(statistics.median(vs))


@given(sorted_pos_ints)
@settings(max_examples=200, deadline=None)
def test_p50_equals_sentence_stats_median_and_numeric_type(vs: list[int]) -> None:
    """compute_percentiles P50 and compute_sentence_stats median agree in value and type."""
    pct = compute_percentiles(vs)
    sentences = [("", x) for x in vs]
    stats = compute_sentence_stats(sentences)
    assert stats["P50"] == stats["median"] == pct["P50"]
    assert isinstance(stats["P50"], float)
    assert isinstance(stats["median"], float)


@given(sorted_pos_ints.filter(lambda xs: len(xs) >= 2))
@settings(max_examples=200, deadline=None)
def test_percentiles_monotonic_for_n_ge_2(vs: list[int]) -> None:
    """Linear interpolation keeps P25 <= P50 <= P75 <= P95 for every n >= 2."""
    pct = compute_percentiles(vs)
    assert pct["P25"] <= pct["P50"] <= pct["P75"] <= pct["P95"]


@given(sorted_pos_ints)
@settings(max_examples=100, deadline=None)
def test_percentiles_within_range(vs: list[int]) -> None:
    """Every percentile stays inside the observed [min, max] range."""
    pct = compute_percentiles(vs)
    lo, hi = vs[0], vs[-1]
    for key in ("P25", "P50", "P75", "P95"):
        assert lo <= pct[key] <= hi, key


def test_percentiles_two_values_are_monotonic() -> None:
    """Regression (ticket 05): the old nearest-rank code produced P25=10, P50=20, P75=10."""
    pct = compute_percentiles([10, 20])
    assert pct == {"P25": 12.5, "P50": 15.0, "P75": 17.5, "P95": 19.5}
    sentences = [("", 10), ("", 20)]
    stats = compute_sentence_stats(sentences)
    assert stats["median"] == stats["P50"] == 15.0


def test_percentiles_empty_returns_zeros() -> None:
    assert compute_percentiles([]) == {"P25": 0, "P50": 0, "P75": 0, "P95": 0}
