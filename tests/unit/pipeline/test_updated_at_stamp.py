"""Spec #94 T5: the frontmatter ``updated_at`` stamp stays second-precision and ``Z``-suffixed."""

from __future__ import annotations

import re
from pathlib import Path

from shenbi.pipeline.dispatch_helper import write_parsed_outputs

#: ``YYYY-MM-DDTHH:MM:SSZ``: no fractional seconds, no ``+00:00`` offset.
_STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

_OLD_STAMP = "2026-10-06T13:51:59Z"

_VOLUME_MAP = f"""---
total_chapters: 118
updated_at: "{_OLD_STAMP}"
---

# 分卷地图

## 第一卷：哑脉藏火（第 1-23 章）

**Objective**: 卷一目标。
"""


def test_outline_increment_write_stamps_updated_at_second_precision_utc_z(
    tmp_path: Path,
) -> None:
    """The real write path replaces ``updated_at`` with a second-precision ``Z`` stamp."""
    (tmp_path / "outline").mkdir()
    (tmp_path / "outline" / "volume_map.md").write_text(_VOLUME_MAP, encoding="utf-8")

    write_parsed_outputs(
        response=(
            "### FILE: outline/volume_map.md\n"
            "## 第一卷：哑脉藏火·修订（第 1-23 章）\n\n**Objective**: 卷一修订目标。\n"
        ),
        output_paths=["outline/volume_map.md"],
        project_dir=tmp_path,
        skill="shenbi-volume-outlining",
    )

    merged = (tmp_path / "outline" / "volume_map.md").read_text(encoding="utf-8")
    updated_lines = [line for line in merged.splitlines() if line.startswith("updated_at:")]
    assert len(updated_lines) == 1
    stamp = updated_lines[0].split(":", 1)[1].strip().strip('"')
    assert stamp != _OLD_STAMP, "updated_at was not touched"
    assert _STAMP_RE.fullmatch(stamp), updated_lines[0]
