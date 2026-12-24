"""T1609 (C28 R3a): bounded-prefix title reads + meta-first no-op fix.

Both extractors anchored ``re.match`` at position 0 — real chapters front-load
a ``## PRE_WRITE_CHECK`` block (H1 at ~line 10), so BOTH returned "" and the
title dedup was a silent full-chain no-op. Fixed to MULTILINE search over a
4KB prefix.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from shenbi.pipeline import chapter_loop
from shenbi.pipeline.chapter_loop import _extract_chapter_title, _load_previous_titles

_FIX = Path(__file__).resolve().parents[2] / "fixtures"


def test_meta_first_fixture_title_extracted() -> None:
    """Real fixture (H1 at ~line 10 after PRE_WRITE_CHECK block)."""
    assert _extract_chapter_title(_FIX / "chapter-7-example.md") != ""


def test_previous_titles_include_meta_first_chapters(tmp_path: Path) -> None:
    chapters = tmp_path / "chapters"
    chapters.mkdir()
    shutil.copy(_FIX / "chapter-7-example.md", chapters / "chapter-1.md")
    shutil.copy(_FIX / "chapter-8-example.md", chapters / "chapter-2.md")
    titles = _load_previous_titles(tmp_path, 3)
    # real chapters 7/8 carry distinct H1s ("Chapter 7:" / "Chapter 8:");
    # expectations are derived from the fixtures, not hardcoded prose
    assert titles == {
        _extract_chapter_title(_FIX / "chapter-7-example.md"): 1,
        _extract_chapter_title(_FIX / "chapter-8-example.md"): 2,
    }


def test_title_lookup_corpus_scale(tmp_path: Path) -> None:
    """Outcome assertion at spec N=56 scale: every variant title survives the
    dedup map (mechanism bound — bytes <= 4KB/file — is pinned by the test
    below; pinning "which read API was used" would be a weak proxy).
    """
    from tests.pipeline.helpers.c28_corpus import expand_chapter_corpus

    expand_chapter_corpus(_FIX / "multi-chapter-example", tmp_path, n=56)
    titles = _load_previous_titles(tmp_path, 56)
    assert len(titles) == 55


def test_title_lookup_reads_at_most_4kb_per_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-1 spec acceptance: title-lookup bytes <= 4096*N (was ~24KB*N).
    n=8 asserts the per-file <=4KB bound (N-scale covered by corpus test).
    """
    from tests.pipeline.helpers.c28_corpus import expand_chapter_corpus

    expand_chapter_corpus(_FIX / "multi-chapter-example", tmp_path, n=8)
    read_bytes = {"n": 0}
    real_open = Path.open

    def bounded_open(self: Path, *a: object, **k: object) -> object:
        fh = real_open(self, *a, **k)  # type: ignore[arg-type]
        if self.suffix == ".md" and self.parent.name == "chapters":
            orig_read = fh.read

            def counting_read(n: int = -1) -> bytes:
                data = orig_read(n)
                read_bytes["n"] += len(data)
                return data

            fh.read = counting_read  # type: ignore[method-assign]
        return fh

    monkeypatch.setattr(Path, "open", bounded_open)
    _load_previous_titles(tmp_path, 8)
    assert read_bytes["n"] <= 4096 * 7  # 7 previous chapters, <=4KB each


def _corpus(tmp_path: Path, n: int) -> None:
    from tests.pipeline.helpers.c28_corpus import expand_chapter_corpus

    expand_chapter_corpus(_FIX / "multi-chapter-example", tmp_path, n=n)


def test_previous_titles_reread_only_changed_chapter_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same process, unchanged files: no chapter file is reopened. A file whose
    (mtime_ns, size) changed is the only one reopened.
    """
    _corpus(tmp_path, 8)
    opens = {"n": 0}
    real_open = Path.open

    def counting_open(self: Path, *a: object, **k: object) -> object:
        mode = str(a[0]) if a else str(k.get("mode", "r"))
        if self.parent.name == "chapters" and mode == "rb":
            opens["n"] += 1
        return real_open(self, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "open", counting_open)
    first = _load_previous_titles(tmp_path, 8)
    assert opens["n"] == 7

    second = _load_previous_titles(tmp_path, 8)
    assert opens["n"] == 7  # nothing reopened
    assert second == first

    changed = tmp_path / "chapters" / "chapter-3.md"
    changed.write_text("# 第3章 改过的标题\n正文", encoding="utf-8")
    st = changed.stat()
    os.utime(changed, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    third = _load_previous_titles(tmp_path, 8)
    assert opens["n"] == 8  # only the changed file
    assert third["改过的标题"] == 3
    old_title = next(t for t, n in second.items() if n == 3)
    assert old_title not in third
    assert {n for n in third.values()} == set(range(1, 8))


def test_unreadable_chapter_is_skipped_and_its_failure_not_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _corpus(tmp_path, 6)
    blocked = tmp_path / "chapters" / "chapter-4.md"
    read_prefix = chapter_loop._read_title_prefix

    def failing_read(path: Path) -> str:
        if path == blocked:
            raise OSError("disk")
        return read_prefix(path)

    monkeypatch.setattr(chapter_loop, "_read_title_prefix", failing_read)
    titles = _load_previous_titles(tmp_path, 7)
    assert sorted(titles.values()) == [1, 2, 3, 5, 6]  # chapter 4 skipped, nothing raised

    monkeypatch.setattr(chapter_loop, "_read_title_prefix", read_prefix)
    titles = _load_previous_titles(tmp_path, 7)
    assert sorted(titles.values()) == [1, 2, 3, 4, 5, 6]  # retried: the failure was not cached
