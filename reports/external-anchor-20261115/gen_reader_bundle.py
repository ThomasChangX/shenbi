"""Regenerate rater bundle + root item replacements (spec #120 T2)."""

# ruff: noqa

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

from shenbi.gates.shared import strip_narrative_body

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NOVEL = ROOT / "novel-xinghuo-vol1" / "chapters"
H1 = re.compile(r"^#\s*第\d+章\s*$", re.MULTILINE)
TEMPLATE_Q = ["q1_continue", "q2_emotion", "q3_memory", "q4_immersion", "q5_recommend"]
REPLACED = {12: 21, 16: 15}
REPLACED_ITEMS = {"item-05": 21, "item-06": 15}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def reader_copy(ch: int) -> str:
    body = strip_narrative_body((NOVEL / f"chapter-{ch}.md").read_text(encoding="utf-8"))
    return H1.sub("", body).strip() + "\n"


def write_snapshot(refresh: bool = False) -> int:
    """Regenerate scores-snapshot.csv (four dims + snapshot_at) by header name.

    Frozen predictor: refuse to overwrite an existing snapshot unless
    ``--refresh-snapshot`` is passed (pre-panel regeneration only).
    """
    snap_path = HERE / "scores-snapshot.csv"
    if snap_path.exists() and not refresh:
        print("snapshot exists; kept frozen (use --refresh-snapshot to regenerate)")
        return -1
    dims = ["情感落地", "场景临场感", "文笔质感", "读者回报"]
    fields = ["chapter", "overall", *dims, "confidence", "human_overridden"]
    header: dict[str, int] = {}
    rows = []
    trend = ROOT / "novel-xinghuo-vol1/truth/resonance_trend.md"
    for line in trend.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not header:
            if cells[0] == "chapter":
                header = {name: i for i, name in enumerate(cells)}
            continue
        if set(cells[0]) <= {"-", ":", " "}:
            continue
        if len(cells) <= max(header.values()):
            continue
        rows.append({name: cells[idx] for name, idx in header.items() if name in fields})
    sample = {1, 2, 3, 9, 15, 19, 21, 29, 31, 41, 45, 49}
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    count = 0
    with (HERE / "scores-snapshot.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=[*fields, "snapshot_at"])
        w.writeheader()
        for r in rows:
            if int(r["chapter"]) in sample:
                w.writerow({**r, "snapshot_at": now})
                count += 1
    return count


def main() -> int:
    refresh = "--refresh-snapshot" in sys.argv
    # 1) validate + provenance first (no writes on failure)
    if not (ROOT / "novel-xinghuo-vol1/truth/resonance_trend.md").is_file():
        raise SystemExit("missing truth/resonance_trend.md; refusing to write partial bundle")
    key0 = {
        r["item_id"]: int(r["chapter"])
        for r in csv.DictReader((HERE / "key.csv").open(encoding="utf-8"))
    }
    commit = (
        subprocess.run(
            [
                "git",
                "log",
                "-1",
                "--format=%h",
                "--",
                "reports/external-anchor-20261115/gen_reader_bundle.py",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        or "uncommitted"
    )
    # generator_commit = 最后修改本文件的提交；generator_sha256 = 运行版本精确哈希（以 sha 为准）
    gen_sha = hashlib.sha256((HERE / "gen_reader_bundle.py").read_bytes()).hexdigest()
    source = {}
    replacement = {}
    for item in sorted(key0):
        old = subprocess.run(
            ["git", "show", f"7a3bcace:reports/external-anchor-20261115/chapters/{item}.md"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        source[f"{item}.md"] = hashlib.sha256(normalize(old).encode()).hexdigest()
        if item in REPLACED_ITEMS:
            live = (NOVEL / f"chapter-{REPLACED_ITEMS[item]}.md").read_text(encoding="utf-8")
            replacement[f"{item}.md"] = hashlib.sha256(normalize(live).encode()).hexdigest()
    # panel started? never regenerate the frozen panel artifacts
    started = any(
        (HERE / "rater-bundle" / f"ratings-{r}.csv").exists()
        for r in ("rater1", "rater2", "rater3")
    )
    if started:
        raise SystemExit("panel ratings present; refusing to regenerate (frozen)")
    # 2) writes
    key = {item: REPLACED.get(ch, ch) for item, ch in key0.items()}
    with (HERE / "key.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "chapter"])
        for item, ch in sorted(key.items()):
            w.writerow([item, ch])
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
        "## 纪律\n"
        "1. 只读 `chapters/` 的 12 个样本，按 `order-raterN.csv` 顺序；不要在文件名/备注写章号。\n"
        "2. 不打开 key.csv（不在本目录）；不读 resonance 报告/trend/prereg 判据表。\n"
        "3. 每章 10-15 分钟，一次读完再评分；样本无章号、无自检块。\n\n"
        "## 五项 rubric（1-7 分；1=非常低，4=中性，7=非常高）\n"
        "| q | 维度 | 问题 |\n|---|---|---|\n"
        "| q1 | 继续读意愿 | 读完这章，你想不想立刻读下一章？ |\n"
        "| q2 | 情绪冲击 | 这章有没有让你产生明确的情绪反应（揪心/爽/好笑/压抑等）？ |\n"
        "| q3 | 记忆点 | 合上页面后，你能记住至少一个具体画面/句子/动作吗？ |\n"
        "| q4 | 代入感 | 你是否感到「在场」而非在听概述？ |\n"
        "| q5 | 推荐意愿 | 你会不会把这一章推荐给同好？ |\n\n"
        "## 交付\n"
        "- 填 `ratings-raterN-template.csv`（item_id 已按阅读序预填）→ 另存 `ratings-raterN.csv`。\n",
        encoding="utf-8",
    )
    (HERE / "items-sha256.json").write_text(
        json.dumps(
            {
                "generator_commit": commit,
                "generator_sha256": gen_sha,
                "source_commit": "7a3bcace",
                "source_item_sha": source,
                "replacement_source_sha": replacement,
                "items": manifest,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (HERE / "roles.csv").write_text(
        "rater_id,role\nrater1,main_rater\nrater2,main_rater\n", encoding="utf-8"
    )
    snap = write_snapshot(refresh=refresh)
    print(
        f"bundle: {len(manifest)} copies; orders: rater1 asc / rater2 desc; snapshot: {snap} rows"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
