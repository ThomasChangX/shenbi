"""z11 R3: product-contract checks wired into chapter completion (SDD #20, F1309/F1313)."""

import json
from pathlib import Path
from typing import Any

import pytest

from shenbi.pipeline.product_contracts import check_product_contracts

FIX = Path("tests/fixtures/z11")


def _mk(tmp_path: Path, progress: dict[str, object] | None, ledger_lines: list[str] | None) -> Path:
    if progress is not None:
        (tmp_path / "progress.json").write_text(
            json.dumps(progress, ensure_ascii=False), encoding="utf-8"
        )
    if ledger_lines is not None:
        (tmp_path / "cost").mkdir()
        (tmp_path / "cost" / "token-ledger.jsonl").write_text(
            "\n".join(ledger_lines) + "\n", encoding="utf-8"
        )
    return tmp_path


def test_shell_progress_is_violation(tmp_path: Path) -> None:
    bad = json.loads(FIX.joinpath("progress-shell-bad.json").read_text(encoding="utf-8"))
    v = check_product_contracts(_mk(tmp_path, bad, ["{}"]))
    assert any("progress" in x for x in v)


def test_complete_progress_plus_ledger_passes(tmp_path: Path) -> None:
    good = json.loads(FIX.joinpath("progress-complete-good.json").read_text(encoding="utf-8"))
    assert check_product_contracts(_mk(tmp_path, good, ["{}"])) == []


def test_missing_ledger_is_violation(tmp_path: Path) -> None:
    good = json.loads(FIX.joinpath("progress-complete-good.json").read_text(encoding="utf-8"))
    v = check_product_contracts(_mk(tmp_path, good, None))
    assert any("token-ledger" in x for x in v)


def test_empty_ledger_is_violation(tmp_path: Path) -> None:
    good = json.loads(FIX.joinpath("progress-complete-good.json").read_text(encoding="utf-8"))
    v = check_product_contracts(_mk(tmp_path, good, []))
    assert any("token-ledger" in x for x in v)


def test_no_progress_file_no_violation(tmp_path: Path) -> None:
    """A project dir without progress.json (bookkeeping not started) is not checked."""
    assert check_product_contracts(_mk(tmp_path, None, None)) == []


def test_complete_chapter_raises_on_contract_violation(tmp_path: Path) -> None:
    """Wiring: _complete_chapter fail-closes on a scorer-shell project (F1309)."""
    from shenbi.exceptions import ProductContractError
    from shenbi.pipeline.chapter_loop import _complete_chapter
    from shenbi.pipeline.state import PipelineState

    (tmp_path / "progress.json").write_text(
        FIX.joinpath("progress-shell-bad.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    state = PipelineState.default(str(tmp_path))
    state.chapter_loop.current_chapter = 1
    with pytest.raises(ProductContractError):
        _complete_chapter(state, 1)


def test_unreadable_artifacts_are_violations_not_crashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #83/#84 review: OSError on progress/ledger reads fails closed as violations."""
    good = json.loads(FIX.joinpath("progress-complete-good.json").read_text(encoding="utf-8"))
    # ledger exists with content so the emptiness check reaches its read (and raises)
    _mk(tmp_path, good, ["{}"])

    real_read_text = Path.read_text

    def _raise_oserror(self: Path, *a: object, **k: object) -> str:
        if self.name in {"progress.json", "token-ledger.jsonl"}:
            raise OSError("io broken")
        return real_read_text(self, *a, **k)  # type: ignore[arg-type]

    real_open = Path.open

    def _raise_oserror_open(self: Path, *a: object, **k: object) -> Any:
        if self.name == "token-ledger.jsonl":
            raise OSError("io broken")
        return real_open(self, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", _raise_oserror)
    monkeypatch.setattr(Path, "open", _raise_oserror_open)
    v = check_product_contracts(tmp_path)
    assert any("progress.json: unreadable" in x for x in v)
    assert any("token-ledger" in x for x in v)


_ONE_IO_BLOCK = 8192


def _count_reads_of(monkeypatch: pytest.MonkeyPatch, target: Path) -> list[dict[str, int]]:
    """One entry per file object opened on *target*, holding the bytes it handed out.

    Hooked at ``io.open`` and ``builtins`` ``open`` so every read style shows
    up once: ``Path.read_text``, ``Path.open().read()`` and a bare ``open()``.
    """
    import builtins
    import io
    import os

    sessions: list[dict[str, int]] = []
    real_open = io.open

    def _as_bytes(data: object) -> int:
        if isinstance(data, str):
            return len(data.encode("utf-8"))
        if isinstance(data, bytes):
            return len(data)
        if isinstance(data, list):
            return sum(_as_bytes(item) for item in data)
        return 0

    class _Counting:
        def __init__(self, handle: Any) -> None:
            self._handle = handle
            self._session = {"bytes": 0}

        def read(self, *a: Any, **k: Any) -> Any:
            data = self._handle.read(*a, **k)
            self._session["bytes"] += _as_bytes(data)
            return data

        def __enter__(self) -> "_Counting":
            self._handle.__enter__()
            return self

        def __exit__(self, *exc: Any) -> None:
            self._handle.__exit__(*exc)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._handle, name)

    def counting_open(file: Any, *a: Any, **k: Any) -> Any:
        handle = real_open(file, *a, **k)
        if isinstance(file, (str, os.PathLike)) and Path(file) == target:
            counting = _Counting(handle)
            sessions.append(counting._session)
            return counting
        return handle

    monkeypatch.setattr(io, "open", counting_open)
    monkeypatch.setattr(builtins, "open", counting_open)
    return sessions


def test_emptiness_probe_stops_at_the_first_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1313's emptiness check must not read a filled ledger whole.

    The first line carries content and more than 1 MB follows it. The check
    is settled by the first characters: the probe reads far less than the
    file (at most one IO block) and reports no violation.
    """
    good = json.loads(FIX.joinpath("progress-complete-good.json").read_text(encoding="utf-8"))
    _mk(tmp_path, good, [])
    ledger = tmp_path / "cost" / "token-ledger.jsonl"
    ledger.write_text(
        json.dumps({"skill": "drafting", "chapter": 1}) + ("\n" + "x" * 4096) * 300 + "\n",
        encoding="utf-8",
    )
    size = ledger.stat().st_size
    assert size > 1024 * 1024
    sessions = _count_reads_of(monkeypatch, ledger)

    assert check_product_contracts(tmp_path) == []

    read = sum(s["bytes"] for s in sessions)
    assert read <= _ONE_IO_BLOCK, (read, size)
    assert read < size // 100, (read, size)


@pytest.mark.parametrize(
    "blank",
    [
        pytest.param(["", " ", "\t"], id="ascii"),
        pytest.param(["\u3000", "\xa0", "\u2028"], id="unicode"),
    ],
)
def test_whitespace_only_ledger_is_violation(tmp_path: Path, blank: list[str]) -> None:
    """A ledger of nothing but whitespace is empty to F1313, whichever whitespace.

    The test is the old ``text.strip()`` one: Unicode-only whitespace counts
    as blank too, which a byte-level probe would get wrong.
    """
    good = json.loads(FIX.joinpath("progress-complete-good.json").read_text(encoding="utf-8"))
    v = check_product_contracts(_mk(tmp_path, good, blank))
    assert any("token-ledger" in x for x in v)


def test_undecodable_ledger_still_raises(tmp_path: Path) -> None:
    """A decode error is not an OSError: it propagates, as a whole-file read did."""
    good = json.loads(FIX.joinpath("progress-complete-good.json").read_text(encoding="utf-8"))
    _mk(tmp_path, good, [])
    (tmp_path / "cost" / "token-ledger.jsonl").write_bytes(b"\xff\xfe{}\n")
    with pytest.raises(UnicodeDecodeError):
        check_product_contracts(tmp_path)
