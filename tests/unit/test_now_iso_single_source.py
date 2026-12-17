"""Spec #94 T5: one ``now_iso`` definition, taken by phase_runner, machine and triggers."""

from __future__ import annotations

import ast
from datetime import datetime, timedelta
from pathlib import Path

from shenbi import phase_runner, safe_write
from shenbi.pipeline import machine, triggers

SRC = Path(__file__).resolve().parents[2] / "src" / "shenbi"


def _defining_modules(name: str) -> list[str]:
    """Files under src/shenbi/ that define a function called *name*."""
    found: list[str] = []
    for py in sorted(SRC.rglob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        if any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
            for node in ast.walk(tree)
        ):
            found.append(py.relative_to(SRC).as_posix())
    return found


def test_now_iso_is_defined_once_in_src() -> None:
    assert _defining_modules("now_iso") + _defining_modules("_now_iso") == ["safe_write.py"]


def test_phase_runner_takes_the_shared_now_iso() -> None:
    assert phase_runner.now_iso is safe_write.now_iso  # pyright: ignore[reportPrivateImportUsage]


def test_pipeline_state_machine_takes_the_shared_now_iso() -> None:
    assert machine.now_iso is safe_write.now_iso  # pyright: ignore[reportPrivateImportUsage]


def test_pipeline_triggers_takes_the_shared_now_iso() -> None:
    assert triggers.now_iso is safe_write.now_iso  # pyright: ignore[reportPrivateImportUsage]


def test_now_iso_is_an_aware_utc_iso_8601_stamp() -> None:
    stamp = safe_write.now_iso()
    assert stamp.endswith("+00:00")
    assert datetime.fromisoformat(stamp).utcoffset() == timedelta(0)
