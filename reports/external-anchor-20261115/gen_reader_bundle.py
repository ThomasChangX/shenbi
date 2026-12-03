"""Regenerate rater bundle + root item replacements (spec #120 T2)."""

# ruff: noqa

from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import unicodedata
from pathlib import Path

from shenbi.gates.shared import strip_narrative_body

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NOVEL = ROOT / "novel-xinghuo-vol1" / "chapters"
H1 = re.compile(r"^#\s*第\d+章\s*$", re.MULTILINE)
TEMPLATE_Q = ["q1_continue", "q2_emotion", "q3_memory", "q4_immersion", "q5_recommend"]
REPLACED = {12: 21, 16: 15}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def reader_copy(ch: int) -> str:
    body = strip_narrative_body((NOVEL / f"chapter-{ch}.md").read_text(encoding="utf-8"))
    return H1.sub("", body).strip() + "\n"


def main() -> int:
    key = {
        r["item_id"]: int(r["chapter"])
        for r in csv.DictReader((HERE / "key.csv").open(encoding="utf-8"))
    }
    with (HERE / "key.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "chapter"])
        for item, ch in sorted(key.items()):
            w.writerow([item, REPLACED.get(ch, ch)])
    key = {
        r["item_id"]: int(r["chapter"])
        for r in csv.DictReader((HERE / "key.csv").open(encoding="utf-8"))
    }
    for item, ch in sorted(key.items()):
        (HERE / "chapters" / f"{item}.md").write_text(reader_copy(ch), encoding="utf-8")
    order = sorted(key, key=lambda item: key[item])
    rater1, rater2 = order, list(reversed(order))
    bundle = HERE / "rater-bundle"
    (bundle / "chapters").mkdir(parents=True, exist_ok=True)
    manifest = {}
    for item in order:
        text = reader_copy(key[item])
        (bundle / "chapters" / f"{item}.md").write_text(text, encoding="utf-8")
        manifest[f"{item}.md"] = hashlib.sha256(normalize(text).encode()).hexdigest()
    for rater, seq in (("rater1", rater1), ("rater2", rater2)):
        with (bundle / f"order-{rater}.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["position", "item_id"])
            w.writerows((pos, item) for pos, item in enumerate(seq, 1))
        with (bundle / f"ratings-{rater}-template.csv").open(
            "w", newline="", encoding="utf-8"
        ) as fh:
            w = csv.writer(fh)
            w.writerow(["item_id", *TEMPLATE_Q, "notes"])
            w.writerows([item, *([""] * len(TEMPLATE_Q)), ""] for item in seq)
    (bundle / "RATER_README.md").write_text(
        "# 盲评包（rater-bundle）\n\n"
        "1. 只读 `chapters/` 的 12 个样本，按 `order-raterN.csv` 顺序。\n"
        "2. 不打开 key.csv（不在本目录）；不读 resonance 报告/trend/prereg 判据表。\n"
        "3. 每章 5 项 1-7 分，填 `ratings-raterN-template.csv` → 另存 `ratings-raterN.csv`。\n"
        "4. PRE/POST/META 已剥离；样本无章号。\n",
        encoding="utf-8",
    )
    commit = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    source = {}
    for item in order:
        old = subprocess.run(
            ["git", "show", f"7a3bcace:reports/external-anchor-20261115/chapters/{item}.md"],
            capture_output=True,
            text=True,
        ).stdout
        source[f"{item}.md"] = hashlib.sha256(normalize(old).encode()).hexdigest()
    (HERE / "items-sha256.json").write_text(
        json.dumps(
            {
                "generator_commit": commit,
                "source_commit": "7a3bcace",
                "source_item_sha": source,
                "items": manifest,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (HERE / "roles.csv").write_text(
        "rater_id,role\nrater1,main_rater\nrater2,main_rater\n", encoding="utf-8"
    )
    print(f"bundle: {len(manifest)} copies; orders: rater1 asc / rater2 desc")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
