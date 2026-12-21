"""IDE route zero-file failure text follows ``DispatchContext.outputs_override``.

The zero-file failure text is routed into the genesis corrective-feedback
slot, so it has to name the narrowed output set rather than every contract
path. The API route already hands ``ctx.outputs_override`` to the message
builder; these tests hold the IDE route to the same contract. Replies are
canned and ``subprocess.run`` is replaced, so no process is spawned and no
model is called.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from shenbi.pipeline import dispatch_helper as dh

#: Full contract write set the prompt builder hands to the IDE route.
CONTRACT_PATHS = [
    "outline/main.md",
    "outline/volume-01.md",
    "characters/hero.md",
    "characters/hero-decisions.json",
]
#: Genesis-style narrowing: the two contract paths the step actually requires.
OVERRIDE_PATHS = ["characters/hero.md", "characters/hero-decisions.json"]
#: Contract paths the narrowed step does not ask for.
CONTRACT_ONLY_PATHS = ["outline/main.md", "outline/volume-01.md"]

REPLY_NO_BLOCK = "抱歉，我无法完成这个任务。"
REPLY_BLOCK_OUTSIDE_CONTRACT = "### FILE: notes/scratch.md\n草稿\n"
REPLY_BLOCK_OUTSIDE_OVERRIDE = "### FILE: outline/volume-01.md\n卷一纲要\n"

_LIST_HEAD = "输出未落盘——以下声明路径没有对应的 ### FILE 块："
_NO_BLOCK_HEAD = (
    '输出未落盘——输出中没有任何 ### FILE 块（裸 JSON 或 {"files":[...]} 信封未通过解析）'
)
_TAIL = (
    "。期望格式：每个声明路径一个「### FILE: <相对路径>」块，标记独占一行、内容随其后；"
    "全部声明路径逐块输出（decisions sidecar 也须带 ### FILE: 头，其块内为纯 JSON）；禁止块外文字。"
)


def _ide_zero_file_stderr(
    monkeypatch: pytest.MonkeyPatch,
    project_dir: Path,
    reply: str,
    outputs_override: list[str] | None,
) -> str:
    """Run the IDE route on a canned reply and return its zero-file failure text."""
    monkeypatch.setattr(
        dh, "build_skill_prompt", lambda *a, **k: ("sys", "user", list(CONTRACT_PATHS), [], {})
    )
    monkeypatch.setattr(dh, "_find_ide_cli", lambda: ["fake-ide", "{dir}"])
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(["fake-ide"], 0, reply, "")
    )
    ctx = dh.DispatchContext(outputs_override=outputs_override)
    result = dh._dispatch_via_ide("skill-x", project_dir, "写第 3 章 chapter-003.md", ctx=ctx)

    assert not result.success
    return result.stderr


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(REPLY_BLOCK_OUTSIDE_CONTRACT, id="block-outside-the-contract"),
        pytest.param(REPLY_BLOCK_OUTSIDE_OVERRIDE, id="block-outside-the-override"),
    ],
)
def test_zero_files_with_override_names_only_the_override_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reply: str
) -> None:
    stderr = _ide_zero_file_stderr(monkeypatch, tmp_path, reply, OVERRIDE_PATHS)

    assert stderr.startswith(_LIST_HEAD)
    for path in OVERRIDE_PATHS:
        assert path in stderr
    for path in CONTRACT_ONLY_PATHS:
        assert path not in stderr


def test_no_block_with_override_keeps_the_no_block_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A reply without any ### FILE block names no path, override or not."""
    stderr = _ide_zero_file_stderr(monkeypatch, tmp_path, REPLY_NO_BLOCK, OVERRIDE_PATHS)

    assert stderr == _NO_BLOCK_HEAD + _TAIL


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        pytest.param(
            REPLY_BLOCK_OUTSIDE_CONTRACT,
            _LIST_HEAD + "、".join(CONTRACT_PATHS) + _TAIL,
            id="path-list",
        ),
        pytest.param(REPLY_NO_BLOCK, _NO_BLOCK_HEAD + _TAIL, id="no-block"),
    ],
)
def test_zero_files_without_override_keeps_the_contract_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reply: str, expected: str
) -> None:
    stderr = _ide_zero_file_stderr(monkeypatch, tmp_path, reply, None)

    assert stderr == expected
