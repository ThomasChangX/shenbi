"""Spec #75 registry seeding: characters/ -> truth/name_registry.md bootstrap.

Deterministic one-shot volume-level initial value; per-chapter rolling
updates belong to state-settling.
CLI: python -m shenbi.pipeline.registry_seeding <project_dir>
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from shenbi.cli_utils import echo
from shenbi.safe_write import safe_write
from shenbi.text.voice_lexicon import load_domain_lexicon


def seed_name_registry(project_dir: Path) -> Path:
    """Seed the volume-level name_registry initial value from project data.

    Rows come from the protagonist card (explicit ``登记名:`` field and a
    ``代词白名单:``/``代词:`` field, else 性别 男/女 → 他/她) and
    ``genre-config.json -> domain_lexicon.reserved_names`` (禁用名). With
    neither available the table is written header-only (no hardcoded novel
    vocabulary). An existing registry is never overwritten — rolling updates
    belong to state-settling.
    """
    rows: list[tuple[str, str, str]] = []
    proto = project_dir / "characters" / "protagonist.md"
    if proto.is_file():
        text = proto.read_text(encoding="utf-8")
        m = re.search(r"^\s*登记名[：:]\s*(\S{1,4})", text, re.MULTILINE)
        if m:
            rows.append(("登记名", m.group(1), "全卷一致（#74 项 4）"))
        pm = re.search(r"^\s*(?:代词白名单|代词)[：:]\s*(\S+)", text, re.MULTILINE)
        if pm:
            rows.append(("代词白名单", pm.group(1), "叙述代词"))
        else:
            gm = re.search(r"^\s*性别[：:]\s*(男|女)", text, re.MULTILINE)
            if gm:
                rows.append(("代词白名单", "他" if gm.group(1) == "男" else "她", "叙述代词"))
    for name in load_domain_lexicon(project_dir).reserved_names:
        if name:
            rows.append(("禁用名", name, "domain_lexicon.reserved_names"))
    lines = [
        "# 主角称谓字典（name_registry）",
        "",
        "| 类别 | 名 | 备注 |",
        "|---|---|---|",
    ]
    lines.extend(f"| {cat} | {name} | {note} |" for cat, name, note in rows)
    target = project_dir / "truth" / "name_registry.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        echo("name_registry 已存在——跳过（卷层 overwrite 归 settling）", err=True)
        return target
    safe_write(target, "\n".join(lines).encode("utf-8"))
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed spec-#75 truth registries.")
    parser.add_argument("project_dir", type=Path)
    args = parser.parse_args(argv)
    target = seed_name_registry(args.project_dir)
    echo(f"seeded: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
