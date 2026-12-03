# SDD #120 T2 最小核 Implementation Plan（v2）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 人工面板启动前落地 T2 最小核——prereg r3、`analyze.py` r3、盲评执行包重建、模拟工件/golden；不动 `src/`。

**Architecture:** 数据流＝`scores-snapshot.csv`（四维＋snapshot_at）＋`roles.csv`＋`rater-bundle/ratings-raterN.csv`＋`key.csv`＋`items-sha256.json` → `analyze.py`（r3）→ `analysis.json`（tier/rho/icc/void/labels）＋`analysis.md`；#128 只读 `analysis.json`。全部落 `docs/research/`、`reports/external-anchor-20261115/`、`tests/unit/pipeline/`、`.gitignore`、#115 spec 两行。

**Tech Stack:** Python 3.11、numpy/scipy（项目 `.venv`）、pytest；无新依赖。

## Global Constraints

（逐字来自 spec #120 r1.8.3＋#128 r1.4）
- **判据表（first-match A→B→C→D）**：A = `CI_low>0.2` 且 `ρ̂≥0.5`；B = `CI_low>0` 且非 A；C = `CI_low≤0` 且 `CI_high≥0`；D = `CI_high<0`。A 档语义＝「95% 双侧 CI 下限 >0.2（单侧 97.5%）且点估计≥0.5」。
- **ICC 前置**：ICC(2,2)（原始 12×2、每格＝5 题原始分算术平均）subject 重抽 5000 次 CI 上限 <0.5 → 面板无效；点估计 <0.5 → 低信度敏感性附录（不作废、结论仅披露）；ICC(2,2) 与 **ICC(3,2)（一致性）** 并报；z 仅排序披露。
- **NaN/退化**：ρ̂/CI/ICC 任一未定义、面板全同分、n<10 → VOID；写 tier 前断言有限值；非有限值 JSON 序列化为 null 并披露。
- **estimand**：主分析＝12 章样本内 ρ；32 章外推仅 exploratory；偏差双标签（名义 +0.081/+0.076/+0.066；32 章实现 +0.119/+0.120/+0.115）；替换样本 sd 比 1.312、名义 +0.038~+0.050、position Spearman 0.565（诊断）、A 15.3%/28.0%/43.7%（E1 模型读数）。
- **替换样本**：ch16→ch15、ch12→ch21；原子重生成 root item/key/order/template/snapshot/SHA；候选 mid ch15/ch17、high ch21/ch39；ch43 合资格不改变最近选择。
- **文本版本三档**：drift_material（ch12/ch16）排除；drift_minor（ch49）保留＋披露；unverifiable（ch1/2/3）保留＋披露；mtime 不作判据；**parser**＝「」引文块为单元（不按 L 区间）、分隔符集 `……`/`／`/`/`/`；`/`+`（ASCII/全角归一）、去空白与标点后片段全存活才块存活；**evidence_ratio 分母＝有引文的维度行数**（稀疏审计不误杀，ch31 2/2 → clean）。
- **配平读数序**：rater1 升序、rater2 降序；共同趋势一阶抵消、差分留 (a−b)/2；报告给 d_diff 与每评人描述统计；q1 敏感性（q1-excluded=q2–q5 报 rho；q1-only 仅描述）。
- **盲评包**：复用 `strip_narrative_body`（`gates/shared.py:411`）再删 H1；唯一 rater 包＝`rater-bundle/`（reader 副本/order/template/RATER_README），key/snapshot/analysis 在外；负测无 `# 第`/META/`<!--SCENE-->`/`key.csv`；`.gitignore`＝`reports/external-anchor-*/**/ratings-rater[0-9].csv`＋`reports/external-anchor-*/**/analysis.md`（**analysis.json 入库**）；三路径 `git check-ignore` 验收。
- **作者与角色**：作者按 README:18/:42 作废；`roles.csv` 只登记 main_rater/third_rater；只纳入 role=main_rater（k=3 时 third_rater），未登记文件整文件排除。
- **预算**：2 主评人×12 章×10 分钟（4h）＋组织 2h＝6h；prereg §4 同步。
- **r3 supersession**：r3 节首声明 §1/§2/§3/§4/§6/§7 均以 r3 为准、§2 判据表整体作废（P:36-39 原地标）；README:18 改「不得读本预注册全文判据表（§2 已作废，以 r3 节为准）」。
- **#115 交办**：E115:50 改「z 化均值不支撑 absolute floor；如需 absolute floor 用原始 1-7 复合分另预注册」；E115:70 改「k=2，ICC(2,2) 的 95% CI 上限<0.5 才作废」。
- **analysis.json**：`tier`、`void`（bool）、`rho_point`、`rho_ci_low`、`rho_ci_high`、`icc_point`（ICC(2,2)）、`icc_ci_upper`、`icc_32_point`（ICC(3,2)）、`icc_ci_upper_method`、`low_icc_reliability`、`four_dim`、`q1_sensitivity`、`bands`、`per_rater`、`d_diff`、`void_reason`、`labels`（每个数字带 `(estimand, sample, model, parser)`）。
- **模拟工件**：`sim/` 脚本钉 seed=20261203、方差分量、draws、percentile、5 题复合生成；ICC 功效两模型并列；±d 表以 `rho_obs` 双变量模型为**权威工件**（position Spearman 0.575/0.565 仅作诊断对照）；A 档/偏差/edge cell 表；所有 out-*.json 带逐工件 labels（E1 读数在 `legacy` 块并标注）。
- **验收可执行**：每条 Run/Expected 必须可跑；`just check` 全绿（新文件 ruff 干净，脚本可 file-level noqa）。

---

### Task 1: prereg r3＋旧表作废＋#115 两行（docs，characterization）

**Files:**
- Modify: `docs/research/2026-11-15-quality-external-anchor-prereg.md`（末尾追加 `## 8. r3 修正（2026-12-04，评分开始前）`；§2 表前加**可见 blockquote** 作废声明——GFM 表不可被 HTML 注释断行）
- Modify: `docs/superpowers/specs/2026-11-15-spec115-quality-measurement-endogeneity.md:50,70`

**Interfaces:**
- Produces: r3 规则源（Task 2/3/4 消费）；`Superseded by r3` 标记；#115 新口径。

- [ ] **Step 1: 追加 r3 节（原文照录）**

```markdown
## 8. r3 修正（2026-12-04，评分开始前）

**Supersession**：本节取代 §1 面板人数/阅读序、§2 判据表（含 ICC 点估计作废、0.3≤ρ<0.5、ρ<0.3 或 CI 跨 0 三行）、§3 mtime 作废、§4 预算、§6 全 32 章外推、§7 样本；§2 判据表整体作废。

**样本**：替换 ch16→ch15、ch12→ch21（同带、有审计、证据引文归一化存活、章号最近）。n=12，分带 2/5/5 不变。

**阅读序**：rater1 章号升序、rater2 章号降序；共同线性趋势一阶抵消、差分趋势留 (a−b)/2；报告给 d_diff 网格与每评人描述统计。

**判据表（first-match A→B→C→D）**：
0. ICC 前置：ICC(2,2)（原始 12×2 五题复合）的 95% subject 重抽 bootstrap CI 上限 <0.5 → 面板无效；点估计 <0.5 → 低信度敏感性附录（不作废、仅披露）；ICC(3,2) 并报仅披露。
1. A：`CI_low>0.2` 且 `ρ̂≥0.5`（95% 双侧 CI 下限 >0.2，即单侧 97.5%；点估计≥0.5）。
2. B：`CI_low>0` 且非 A。
3. C：`CI_low≤0` 且 `CI_high≥0`（维持 shadow，不撤定位）。
4. D：`CI_high<0`（撤定位）。
前置：ρ̂/CI/ICC 未定义、面板全同分、n<10 → VOID。

**推断**：Spearman ρ＋章×评人双层 bootstrap 5000 次；解析附表 Fisher-z（SE_z=1.06/√(n−3)）：A≳0.714、B(≳0.600,≳0.714]、C[≳−0.600,≳0.600]、D≲−0.600（参考下界，判定以 bootstrap CI 为准）。

**面板分**：按 §1 定义——每评人对 5 题各做章内 z，再取 5 题 z 均值，最后跨评人平均。

**estimand**：主分析＝12 章样本内 ρ；32 章外推仅 exploratory。偏差双标签：名义 +0.081/+0.076/+0.066；32 章实现 +0.119/+0.120/+0.115；替换样本名义 +0.038~+0.050。

**文本版本三档**：drift_material（ch12/ch16）排除；drift_minor（ch49）保留＋披露；unverifiable（ch1/2/3）保留＋披露；mtime 不作判据；parser＝「」引文块为单元、分隔符集 `……`/`／`/`/`/`；`/`+`（ASCII/全角归一）、去空白与标点后片段全存活才块存活；evidence_ratio 分母＝有引文的维度行数。

**void**：评分时 rater-bundle 副本归一化 SHA（**NFKC＋去空白与标点**）≠ 启动快照 → 该章作废；作废 ≥3 或 n<10 → 研究暂停。

**快照与溯源**：`scores-snapshot.csv` 含 `snapshot_at`；`items-sha256.json` 记录 item 源哈希（`7a3bcace` 冻结源）与生成器 commit；void 以 rater-bundle 副本归一化 SHA 为准。

**预算**：2 名主评人×12 章×10 分钟（4h）＋组织/清洗 2h＝6h（作者按 §3 作废规则不参与评分）。

**盲评纪律**：不得读本预注册全文判据表（§2 已作废，以本节为准）；key.csv 仅在分析者目录。

**q1 敏感性**：主分析 5 项复合；另报 q1-excluded（q2–q5，报 rho）与 q1-only（仅描述）。

**92 次锚点判定分母**：分母＝锚点判定行非章行（相当 73/更差 19/更好 0＝92）。

**文案纪律**：面板结论至多是「不否决」，不得写成「验证通过」；A 档落档率必须带配置标签（本设计 28.0%；原样本 27.8%；direct double 13.2%；direct chapter 28.5%）；`#115:14` 的 0.575 门槛按 r3 失效。

**四维钉死（评分后不得切换）**：推断＝Spearman＋章×评人双层 bootstrap；ICC＝subject 单层；抽样＝2/5/5＋A3 替换；ICC 矩阵＝12×2 五题复合原始分；A 档＝ρ̂≥0.5。

**模拟工件**：`reports/external-anchor-20261115/sim/`（seed=20261203；ICC 两模型并列；±d 以 rho_obs 双变量模型为权威工件（position 0.575/0.565 仅诊断）；A 档/偏差/edge cell 表；E1 读数在 legacy 块）。
```

- [ ] **Step 2: §2 表前可见作废声明**

```bash
cd "$(git rev-parse --show-toplevel)"
uv run python - <<'PY'
from pathlib import Path
p = Path("docs/research/2026-11-15-quality-external-anchor-prereg.md")
s = p.read_text(encoding="utf-8")
head = "| 结果 | 判定 | 对 #115 的含义 |"
note = "> **Superseded by r3（2026-12-04）**：下表判据整体作废，以 §8 r3 为准（含 ICC 两态、A/B/C/D、预算与盲评纪律）。\n\n"
if "Superseded by r3" not in s:
    assert s.count(head) == 1
    s = s.replace(head, note + head)
p.write_text(s, encoding="utf-8")
print("marked")
PY
```

- [ ] **Step 3: #115 两行**

`E115:50` →「本面板 z 化均值不支撑 absolute floor；如需 absolute floor，须另用原始 1-7 复合分并单独预注册」；`E115:70` →「k=2，ICC(2,2) 的 95% CI 上限<0.5 才作废」。

- [ ] **Step 4: 验证**

```bash
grep -c "Superseded by r3" docs/research/2026-11-15-quality-external-anchor-prereg.md   # 1（blockquote）
! grep -q "<!-- Superseded" docs/research/2026-11-15-quality-external-anchor-prereg.md
grep -c "## 8. r3 修正" docs/research/2026-11-15-quality-external-anchor-prereg.md      # 1
grep -n "absolute floor\|ICC(2,2) 的 95% CI 上限" docs/superpowers/specs/2026-11-15-spec115-quality-measurement-endogeneity.md  # 2 lines
```

- [ ] **Step 5: Commit**

```bash
git add docs/research/2026-11-15-quality-external-anchor-prereg.md docs/superpowers/specs/2026-11-15-spec115-quality-measurement-endogeneity.md
git commit -m "docs(spec-120): prereg r3 supersession＋判据表/样本/预算/盲评/q1/工件＋#115 两行"
```

---

### Task 2: `analyze.py` r3＋集成自测（leaf，tdd_red_green）

> **已执行（2026-12-04，commit 5c20a45c/1a835cdd）**：最终代码以 `analyze.py` 为准——`bootstrap_rho`（重抽重算 z）、无 `spearman_ci`、`verify_bundle_sha` 覆盖校验＋`excluded_chapters`、`d_observed`（order 斜率）、`isfinite`、labels/ICC(k)/snapshot_at/bias_reference；测试 19 例。下方 Step 3/4 为初始版，重跑前以仓库文件为准。

**Files:**
- Modify: `reports/external-anchor-20261115/analyze.py`（整文件替换）
- Create: `tests/unit/pipeline/test_external_anchor_analyze.py`

**Interfaces:**
- Consumes: `scores-snapshot.csv`（含 `snapshot_at`）、`roles.csv`、`rater-bundle/ratings-raterN.csv`、`key.csv`、`items-sha256.json`。
- Produces: `analysis.json`（Global 键集＋`labels`）、`analysis.md`；函数 `classify`、`icc_2k`、`icc_3k`、`icc_ci_subject`、`bootstrap_rho`、`read_snapshot`、`verify_bundle_sha`。

- [ ] **Step 1: 写失败测试（集成，tmp_path）**

```python
from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pytest


def load_module():
    path = Path(__file__).resolve().parents[3] / "reports/external-anchor-20261115/analyze.py"
    spec = importlib.util.spec_from_file_location("ea_analyze", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    ("rho", "lo", "hi", "expected"),
    [
        (0.60, 0.25, 0.85, "A"),
        (0.40, 0.25, 0.80, "B"),
        (0.50, 0.05, 0.80, "B"),
        (0.10, -0.10, 0.30, "C"),
        (-0.50, -0.80, -0.20, "D"),
        (float("nan"), 0.0, 1.0, "VOID"),
        (0.60, 0.25, 0.85, "VOID"),  # icc_ci_upper 非有限
    ],
)
def test_classify_partition(rho, lo, hi, expected):
    m = load_module()
    icc_ci_upper = float("nan") if expected == "VOID" else 0.9
    assert m.classify(rho, lo, hi, 0.7, icc_ci_upper) == expected


def test_classify_icc_invalid_and_low():
    m = load_module()
    assert m.classify(0.6, 0.25, 0.85, 0.7, 0.4) == "VOID"
    assert m.classify(0.6, 0.25, 0.85, 0.4, 0.9) == "A"


def test_icc_2k_and_3k_consistent_matrix():
    m = load_module()
    mat = np.array([[1, 2], [2, 3], [3, 4], [4, 5], [5, 6]], float)
    assert m.icc_2k(mat) > 0.90
    assert m.icc_3k(mat) > 0.90
    assert math.isnan(m.icc_2k(np.ones((6, 2))))


def test_spearman_ci_deterministic_perfect_rank():
    m = load_module()
    mat = np.tile(np.arange(1, 13, dtype=float)[:, None], (1, 2))
    y = np.arange(1, 13, dtype=float)
    lo1, hi1 = m.spearman_ci(mat, y, mode="chapter")
    lo2, hi2 = m.spearman_ci(mat, y, mode="chapter")
    assert (lo1, hi1) == (lo2, hi2)
    assert 0.99 <= lo1 <= 1.0 and 0.99 <= hi1 <= 1.0


def _make_package(tmp: Path, constant: bool = False) -> Path:
    pkg = tmp / "pkg"
    (pkg / "rater-bundle").mkdir(parents=True)
    chs = list(range(1, 13))
    lines = [
        "chapter,overall,情感落地,场景临场感,文笔质感,读者回报,confidence,human_overridden,snapshot_at"
    ]
    for i, ch in enumerate(chs, 1):
        lines.append(f"{ch},{70 + i},20,20,20,15,mid,,2026-12-04T00:00:00+08:00")
    (pkg / "scores-snapshot.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (pkg / "key.csv").write_text(
        "item_id,chapter\n" + "".join(f"item-{i:02d},{ch}\n" for i, ch in enumerate(chs, 1)),
        encoding="utf-8",
    )
    (pkg / "roles.csv").write_text(
        "rater_id,role\nrater1,main_rater\nrater2,main_rater\n", encoding="utf-8"
    )
    for r in ("rater1", "rater2"):
        rows = ["item_id,q1_continue,q2_emotion,q3_memory,q4_immersion,q5_recommend"]
        for i, ch in enumerate(chs, 1):
            base = 1 if constant else (i % 7) + 1
            rows.append(f"item-{i:02d},{base},{base},{base},{base},{base}")
        (pkg / "rater-bundle" / f"ratings-{r}.csv").write_text(
            "\n".join(rows) + "\n", encoding="utf-8"
        )
    (pkg / "items-sha256.json").write_text("{}", encoding="utf-8")
    return pkg


def test_main_writes_analysis_json(tmp_path):
    m = load_module()
    pkg = _make_package(tmp_path)
    assert m.main(["--package", str(pkg), "--ratings", str(pkg / "rater-bundle")]) == 0
    report = json.loads((pkg / "analysis.json").read_text(encoding="utf-8"))
    for key in (
        "tier",
        "void",
        "rho_point",
        "icc_point",
        "icc_32_point",
        "labels",
        "four_dim",
        "q1_sensitivity",
    ):
        assert key in report
    assert report["labels"]["rho_point"]["parser"] == "quote-block-v1"


def test_main_void_on_constant_panel(tmp_path):
    m = load_module()
    pkg = _make_package(tmp_path, constant=True)
    assert m.main(["--package", str(pkg), "--ratings", str(pkg / "rater-bundle")]) == 0
    report = json.loads((pkg / "analysis.json").read_text(encoding="utf-8"))
    assert report["void"] is True
    assert report["tier"] == "VOID"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/unit/pipeline/test_external_anchor_analyze.py -v`
Expected: FAIL（`AttributeError: ... has no attribute 'classify'`）

- [ ] **Step 3: 写 r3 实现（整文件替换）**

```python
"""External-anchor panel analysis r3 (spec #120 T2).

Reads scores-snapshot.csv (four dims), roles.csv, rater-bundle/ratings-raterN.csv,
key.csv, items-sha256.json; writes analysis.json + analysis.md. Deterministic."""

# ruff: noqa

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import re
import unicodedata
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
ITEMS = ["q1_continue", "q2_emotion", "q3_memory", "q4_immersion", "q5_recommend"]
DIMS = ["情感落地", "场景临场感", "文笔质感", "读者回报"]
SEED = 20261115
H1 = re.compile(r"^#\s*第\d+章\s*$", re.MULTILINE)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def normalize_text(text: str) -> str:
    """Whitespace+punctuation-free form for SHA/void comparison."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def read_snapshot(path: Path) -> dict[int, dict[str, object]]:
    out: dict[int, dict[str, object]] = {}
    for row in read_csv(path):
        out[int(row["chapter"])] = {
            "overall": float(row["overall"]),
            **{d: float(row[d]) for d in DIMS},
            "confidence": row.get("confidence", ""),
            "human_overridden": row.get("human_overridden", "").strip().lower() == "true",
            "snapshot_at": row.get("snapshot_at", ""),
        }
    return out


def read_roles(path: Path) -> dict[str, str]:
    return {row["rater_id"]: row["role"] for row in read_csv(path)}


def read_ratings(bundle: Path, roles: dict[str, str]) -> dict[str, dict[str, dict[str, float]]]:
    out: dict[str, dict[str, dict[str, float]]] = {}
    for rater_id, role in roles.items():
        if role not in {"main_rater", "third_rater"}:
            continue
        p = bundle / f"ratings-{rater_id}.csv"
        if not p.exists():
            raise SystemExit(f"missing {p}")
        table = {}
        for row in read_csv(p):
            table[row["item_id"]] = {q: float(row[q]) for q in ITEMS}
            for q in ITEMS:
                if not 1 <= table[row["item_id"]][q] <= 7:
                    raise SystemExit(f"rating out of 1-7: {p} {row}")
        out[rater_id] = table
    if len(out) < 2:
        raise SystemExit("need >=2 main raters")
    return out


def rater_item_z(
    table: dict[str, dict[str, float]], items: list[str], qs: list[str] | None = None
) -> np.ndarray:
    """Per-rater panel item score: z each question across items, then mean z."""
    qs = qs or ITEMS
    mat = np.array([[table[i][q] for q in qs] for i in items], float)
    mu = mat.mean(axis=0)
    sd = mat.std(axis=0, ddof=0)
    sd[sd == 0] = 1.0
    return ((mat - mu) / sd).mean(axis=1)


def raw_composite(table: dict[str, dict[str, float]], items: list[str]) -> np.ndarray:
    """Per-rater 5-item raw mean (ICC matrix input)."""
    return np.array([float(np.mean([table[i][q] for q in ITEMS])) for i in items], float)


def spearman_ci(zmat: np.ndarray, y: np.ndarray, mode: str = "chapter") -> tuple[float, float]:
    """Bootstrap CI for rho(panel, y); zmat is items x raters (rater_item_z)."""
    rng = random.Random(SEED)
    n, k = zmat.shape
    vals: list[float] = []
    for _ in range(5000):
        rows = [rng.randrange(n) for _ in range(n)]
        cols = [rng.randrange(k) for _ in range(k)] if mode == "double" else list(range(k))
        panel = zmat[np.ix_(rows, cols)].mean(axis=1)
        ys = y[rows]
        if np.std(panel) == 0 or np.std(ys) == 0:
            continue
        r = stats.spearmanr(panel, ys).statistic
        if not np.isnan(r):
            vals.append(float(r))
    if not vals:
        return float("nan"), float("nan")
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def bootstrap_rho(
    tables: dict[str, dict[str, dict[str, float]]],
    items: list[str],
    y: np.ndarray,
    mode: str = "chapter",
) -> tuple[float, float]:
    """Bootstrap CI with per-resample re-z (prereg panel definition)."""
    rng = random.Random(SEED)
    n, raters = len(items), list(tables)
    vals: list[float] = []
    for _ in range(5000):
        rows = [rng.randrange(n) for _ in range(n)]
        sub = [items[i] for i in rows]
        use = (
            [raters[rng.randrange(len(raters))] for _ in range(len(raters))]
            if mode == "double"
            else raters
        )
        panel = np.column_stack([rater_item_z(tables[r], sub) for r in use]).mean(axis=1)
        ys = y[rows]
        if np.std(panel) == 0 or np.std(ys) == 0:
            continue
        r = stats.spearmanr(panel, ys).statistic
        if not np.isnan(r):
            vals.append(float(r))
    if not vals:
        return float("nan"), float("nan")
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def icc_2k(mat: np.ndarray) -> float:
    n, k = mat.shape
    grand = mat.mean()
    ss_total = float(((mat - grand) ** 2).sum())
    ss_rows = float(k * ((mat.mean(axis=1) - grand) ** 2).sum())
    ss_cols = float(n * ((mat.mean(axis=0) - grand) ** 2).sum())
    ss_err = ss_total - ss_rows - ss_cols
    ms_rows, ms_cols = ss_rows / (n - 1), ss_cols / (k - 1)
    ms_err = ss_err / ((n - 1) * (k - 1))
    denom = ms_rows + (ms_cols - ms_err) / n
    return (ms_rows - ms_err) / denom if denom else float("nan")


def icc_3k(mat: np.ndarray) -> float:
    """ICC(3,k): two-way consistency, average raters = (MS_rows-MSE)/MS_rows."""
    n, k = mat.shape
    grand = mat.mean()
    ss_total = float(((mat - grand) ** 2).sum())
    ss_rows = float(k * ((mat.mean(axis=1) - grand) ** 2).sum())
    ss_cols = float(n * ((mat.mean(axis=0) - grand) ** 2).sum())
    ss_err = ss_total - ss_rows - ss_cols
    ms_rows = ss_rows / (n - 1)
    ms_err = ss_err / ((n - 1) * (k - 1))
    return (ms_rows - ms_err) / ms_rows if ms_rows else float("nan")


def icc_ci_subject(mat: np.ndarray, draws: int = 5000) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    n = mat.shape[0]
    vals = [icc_2k(mat[rng.integers(0, n, n)]) for _ in range(draws)]
    vals = [v for v in vals if not math.isnan(v)]
    if not vals:
        return float("nan"), float("nan")
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def classify(
    rho: float, ci_low: float, ci_high: float, icc_point: float, icc_ci_upper: float
) -> str:
    if any(math.isnan(v) for v in (rho, ci_low, ci_high, icc_point, icc_ci_upper)):
        return "VOID"
    if icc_ci_upper < 0.5:
        return "VOID"
    if ci_low > 0.2 and rho >= 0.5:
        return "A"
    if ci_low > 0:
        return "B"
    if ci_low <= 0 and ci_high >= 0:
        return "C"
    return "D"


def verify_bundle_sha(bundle: Path, manifest: Path) -> list[int]:
    """Return chapters whose normalized bundle SHA differs from the manifest (void)."""
    if not manifest.exists():
        raise SystemExit(f"missing SHA manifest: {manifest}")
    recorded = json.loads(manifest.read_text(encoding="utf-8"))
    items = recorded.get("items", recorded)
    bad = []
    for name, expected in items.items():
        p = bundle / "chapters" / name
        if not p.exists():
            bad.append(name)
            continue
        actual = hashlib.sha256(normalize_text(p.read_text(encoding="utf-8")).encode()).hexdigest()
        if actual != expected:
            bad.append(name)
    return bad


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0912, PLR0915
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", type=Path, default=HERE)
    ap.add_argument("--ratings", type=Path, default=HERE / "rater-bundle")
    args = ap.parse_args(argv)
    key = {r["item_id"]: int(r["chapter"]) for r in read_csv(args.package / "key.csv")}
    snap = read_snapshot(args.package / "scores-snapshot.csv")
    roles = read_roles(args.package / "roles.csv")
    ratings = read_ratings(args.ratings, roles)
    items = sorted(key)
    y = np.array([snap[key[i]]["overall"] for i in items], float)
    void = len(items) < 10
    bad = verify_bundle_sha(args.ratings, args.package / "items-sha256.json")
    zmat = np.column_stack([rater_item_z(ratings[r], items) for r in ratings])
    raw = np.column_stack([raw_composite(ratings[r], items) for r in ratings])
    panel = zmat.mean(axis=1)
    rho = float(stats.spearmanr(panel, y).statistic)
    lo, hi = bootstrap_rho(ratings, items, y, mode="double")
    icc_point = float(icc_2k(raw))
    _, icc_hi = icc_ci_subject(raw)
    icc32 = float(icc_3k(raw))
    if bad:
        void = True
    if len(bad) >= 3:
        raise SystemExit(f"void >=3 chapters ({bad}); study paused (r3)")
    tier = "VOID" if void else classify(rho, lo, hi, icc_point, icc_hi)
    four = {}
    for d in DIMS:
        v = np.array([snap[key[i]][d] for i in items], float)
        four[d] = {
            "rho": float(stats.spearmanr(panel, v).statistic),
            "ci_low": bootstrap_rho(ratings, items, v)[0],
            "ci_high": bootstrap_rho(ratings, items, v)[1],
        }
    q1x = np.column_stack([rater_item_z(ratings[r], items, ITEMS[1:]) for r in ratings])
    q1o = np.column_stack([rater_item_z(ratings[r], items, [ITEMS[0]]) for r in ratings])
    q1 = {
        "q1_excluded": {"rho": float(stats.spearmanr(q1x.mean(axis=1), y).statistic)},
        "q1_only": {
            "rho": float(stats.spearmanr(q1o.mean(axis=1), y).statistic),
            "descriptive_only": True,
        },
    }
    bands = {"low": [], "mid": [], "high": []}
    for i in items:
        v = snap[key[i]]["overall"]
        (bands["low"] if v <= 76 else bands["mid"] if v <= 80 else bands["high"]).append(key[i])
    per_rater = {
        r: {"mean": float(raw[:, j].mean()), "sd": float(raw[:, j].std(ddof=0))}
        for j, r in enumerate(ratings)
    }
    # pre-registered sensitivity grid (not computed here; see sim/out-trend.json)
    d_diff = {"common_pm0.5": [0.0, 0.0], "diff_pm0.5": [0.5, -0.5]}
    base = {"sample": "replaced-12", "model": "analyze.py-r3", "parser": "quote-block-v1"}
    labels = {
        k: {"estimand": v, **base}
        for k, v in {
            "rho_point": "spearman(panel_z, overall)",
            "rho_ci_low": "bootstrap CI low",
            "rho_ci_high": "bootstrap CI high",
            "icc_point": "ICC(2,2)",
            "icc_ci_upper": "ICC(2,2) CI upper",
            "icc_32_point": "ICC(3,2)",
            "four_dim": "spearman(panel_z, dim)",
            "q1_sensitivity": "q1-excluded/q1-only rho",
            "bands": "band n/mean",
            "per_rater": "rater raw composite mean/sd",
            "d_diff": "pre-registered sensitivity grid",
        }.items()
    }

    def finite(v: float) -> float | None:
        return float(v) if math.isfinite(v) else None

    def fobj(v):
        if isinstance(v, dict):
            return {k: fobj(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fobj(x) for x in v]
        return (
            float(v)
            if isinstance(v, float) and math.isfinite(v)
            else (None if isinstance(v, float) else v)
        )

    report = {
        "tier": tier,
        "void": tier == "VOID",
        "rho_point": finite(rho),
        "rho_ci_low": finite(lo),
        "rho_ci_high": finite(hi),
        "icc_point": finite(icc_point),
        "icc_ci_upper": finite(icc_hi),
        "icc_32_point": finite(icc32),
        "icc_ci_upper_method": "subject-percentile-bootstrap-5000",
        "low_icc_reliability": bool(math.isfinite(icc_point) and icc_point < 0.5),
        "four_dim": four,
        "q1_sensitivity": q1,
        "bands": bands,
        "per_rater": per_rater,
        "d_diff": d_diff,
        "void_reason": (
            "sha-mismatch"
            if bad
            else ("n<10" if len(items) < 10 else ("nan-or-icc-ci-upper" if tier == "VOID" else ""))
        ),
        "labels": labels,
        "n_items": len(items),
        "n_raters": len(ratings),
    }
    (args.package / "analysis.json").write_text(
        json.dumps(fobj(report), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        f"# External anchor analysis (tier={tier})",
        "",
        f"- rho={rho:.3f} CI [{lo:.3f}, {hi:.3f}]",
        f"- ICC(2,2)={icc_point:.3f} CI upper={icc_hi:.3f}; ICC(3,2)={icc32:.3f}",
        f"- low_icc_reliability={report['low_icc_reliability']}; void={report['void']}",
        "",
        "## four-dim",
        *[f"- {d}: rho={v['rho']:.3f}" for d, v in four.items()],
        "",
        "## q1 sensitivity",
        f"- q1_excluded rho={q1['q1_excluded']['rho']:.3f}",
        f"- q1_only rho={q1['q1_only']['rho']:.3f} (descriptive only)",
        "",
        "## per-rater",
        *[f"- {r}: mean={v['mean']:.2f} sd={v['sd']:.2f}" for r, v in per_rater.items()],
        "",
        "## bands",
        *[f"- {b}: n={len(chs)} chapters={chs}" for b, chs in bands.items()],
        "",
        "## d_diff grid (pre-registered)",
        f"- {d_diff}",
        "",
        "## void",
        f"- void={report['void']}; reason={report['void_reason']}; bad={bad}",
        "",
        "## +-d sensitivity",
        "- see sim/out-trend.json (model=sim-20261203)",
    ]
    (args.package / "analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:6]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 格式化与测试**

Run: `uv run ruff format reports/external-anchor-20261115/analyze.py tests/unit/pipeline/test_external_anchor_analyze.py && uv run ruff check reports/external-anchor-20261115/analyze.py tests/unit/pipeline/test_external_anchor_analyze.py`
Expected: `All checks passed!`
Run: `uv run pytest tests/unit/pipeline/test_external_anchor_analyze.py -v`
Expected: `19 passed`（9 parametrized＋10）

- [ ] **Step 5: Commit**

```bash
git add reports/external-anchor-20261115/analyze.py tests/unit/pipeline/test_external_anchor_analyze.py
git commit -m "feat(spec-120): analyze.py r3（k/双层bootstrap/ICC(2,2)/(3,2)/档位/四维/void/labels）＋集成自测"
```

---

### Task 3: 盲评执行包重建（infra，characterization）

> **已执行（2026-12-04，commit 8ca87982）**：最终代码以仓库文件为准（`gen_reader_bundle.py`／`rater-bundle/RATER_README.md`／`README.md`）。audit-T3 后修订：RATER_README 含五项 rubric 题面；根 `order-rater*.csv`/`ratings-rater*-template.csv` 已删除（唯一包＝bundle）；README 全节 r3（样本/纪律/交付/void/文件）；manifest 增 `generator_sha256` 与 `replacement_source_sha`；git 子进程 `check=True`。下方 Step 1/3 为初始版，重跑前先对照上述修订。**provenance 语义**：`generator_commit`＝最后修改 gen 的提交；`generator_sha256`＝运行版本精确哈希（以 sha 为准）。

**Files:**
- Create: `reports/external-anchor-20261115/gen_reader_bundle.py`
- Create（脚本产物）: `rater-bundle/`（reader 副本/order/template/RATER_README）、`scores-snapshot.csv`、`roles.csv`、`items-sha256.json`
- Modify: `reports/external-anchor-20261115/README.md`、`key.csv`、`chapters/item-05.md`、`chapters/item-06.md`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: `key.csv`、`novel-xinghuo-vol1/chapters/chapter-{ch}.md`、v1 trend。
- Produces: `rater-bundle/`（Task 2 输入）、`scores-snapshot.csv`、`items-sha256.json`、`roles.csv`。

- [ ] **Step 1: 生成器（真实代码）**

```python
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
```

- [ ] **Step 2: 生成四维快照（header 名绑定）**

```bash
cd "$(git rev-parse --show-toplevel)"
uv run python - <<'PY'
import csv
import datetime as dt
import re
from pathlib import Path

DIMS = ["情感落地", "场景临场感", "文笔质感", "读者回报"]
FIELDS = ["chapter", "overall", *DIMS, "confidence", "human_overridden"]
header: dict[str, int] = {}
rows = []
for line in Path("novel-xinghuo-vol1/truth/resonance_trend.md").read_text(encoding="utf-8").splitlines():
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
    rows.append({name: cells[idx] for name, idx in header.items() if name in FIELDS})
sample = {1, 2, 3, 9, 15, 19, 21, 29, 31, 41, 45, 49}
now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
with Path("reports/external-anchor-20261115/scores-snapshot.csv").open("w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=[*FIELDS, "snapshot_at"])
    w.writeheader()
    for r in rows:
        if int(r["chapter"]) in sample:
            w.writerow({**r, "snapshot_at": now})
print("snapshot rows:", sum(1 for r in rows if int(r["chapter"]) in sample))
PY
```

- [ ] **Step 3: README 与 .gitignore（具体替换）**

```bash
cd "$(git rev-parse --show-toplevel)"
uv run python - <<'PY'
from pathlib import Path

p = Path("reports/external-anchor-20261115/README.md")
s = p.read_text(encoding="utf-8")
s = s.replace("3 名盲评人，每人独立评 12 章，每章 5 项 1-7 分；$0 API、约 6 人时。",
              "2 名主评人（作者按纪律不参与），每人独立评 12 章，每章 5 项 1-7 分；$0 API；4h 阅读＋2h 组织＝6 人时。")
s = s.replace("1. 不得打开 `key.csv`（章号映射）；不得读 `novel-xinghuo-vol1/truth/resonance_trend.md`、任何 `audits/*resonance*`、或本预注册的判据表（`docs/research/2026-11-15-quality-external-anchor-prereg.md` 第 2 节）。",
              "1. 不得打开 `key.csv`（章号映射）；不得读 `novel-xinghuo-vol1/truth/resonance_trend.md`、任何 `audits/*resonance*`、或本预注册全文判据表（§2 已作废，以 r3 节为准）。")
s += "\n## 6. r3 包结构（2026-12-04）\n- 唯一 rater 包：`rater-bundle/`（reader 副本/order/template/RATER_README；无 key）。\n- 分析者面：`key.csv`、`scores-snapshot.csv`（四维＋snapshot_at）、`roles.csv`、`items-sha256.json`、`analysis.json`。\n- 文本版本：三档（material/minor/unverifiable）见 prereg r3。\n"
p.write_text(s, encoding="utf-8")
print("README updated")
PY
printf '\n# external-anchor blind protection (spec #120 T2)\nreports/external-anchor-*/**/ratings-rater[0-9].csv\nreports/external-anchor-*/**/analysis.md\n' >> .gitignore
```

- [ ] **Step 4: 验证（可判别）**

```bash
cd "$(git rev-parse --show-toplevel)"
uv run ruff format reports/external-anchor-20261115/gen_reader_bundle.py
uv run ruff check reports/external-anchor-20261115/gen_reader_bundle.py
uv run python reports/external-anchor-20261115/gen_reader_bundle.py
grep -Rc '^# 第\|META\|<!--SCENE-->' reports/external-anchor-20261115/rater-bundle/chapters/ | awk -F: '$2>0{print; bad=1} END{exit bad}'
test ! -e reports/external-anchor-20261115/rater-bundle/key.csv
git check-ignore -v reports/external-anchor-20261115/ratings-rater1.csv reports/external-anchor-20261115/rater-bundle/ratings-rater1.csv reports/external-anchor-20261115/rater-bundle/ratings-rater1-template.csv
uv run python -c "import json;d=json.load(open('reports/external-anchor-20261115/items-sha256.json'));print(len(d['items']))"
```
Expected：ruff `All checks passed!`；生成 `bundle: 12 copies`；负测无输出（exit 0）；`test ! -e` 通过；check-ignore 前两行命中、template 无输出；manifest `12`。

- [ ] **Step 5: Commit**

```bash
git add reports/external-anchor-20261115 .gitignore
git commit -m "chore(spec-120): rater-bundle（reader 副本/配平序/RATER_README）＋四维快照＋roles＋SHA＋隔离"
```

---

### Task 4: 模拟工件＋golden＋划分枚举（leaf，characterization）

> **已执行（2026-12-04，commit e857b2f6）**：最终代码以 `sim/simulate.py` 为准——`simulate` 用双变量 `rho_obs`＋bootstrap CI（reps=300/draws=100）；逐工件 label；`golden-synthetic.json`（parse_fail/no_quotes/clean/half_rows_with_quotes）；out-trend 11 组 d_common/d_diff；legacy 含 E1 读数与 ICC 19.5/24.6。下方 Step 1 为初始版（`pos_rho` 模型），重跑前以仓库文件为准。

**Files:**
- Create: `reports/external-anchor-20261115/sim/simulate.py`
- Create（运行产物）: `sim/golden-drift.json`、`sim/out-icc.json`、`sim/out-tiers.json`、`sim/out-trend.json`、`sim/out-partition.json`

**Interfaces:**
- Consumes: audits/chapters/trend。
- Produces: golden（#128 T1 回归基准）；ICC/±d/A 档/edge/partition 表（四元标签证据）。

- [ ] **Step 1: 写脚本（真实代码）**

```python
"""One-off simulation artifacts for spec #120 T2 (seed=20261203)."""

# ruff: noqa

from __future__ import annotations

import argparse
import json
import math
import re
import unicodedata
from pathlib import Path

import numpy as np
from scipy import stats

SEED = 20261203
DIMS = ["情感落地", "场景临场感", "文笔质感", "读者回报"]
SEPS = re.compile(r"……|／|/|；|\+")
GOLDEN = [1, 2, 3, 9, 12, 15, 16, 17, 19, 21, 29, 31, 39, 41, 45, 49]
LABEL = {
    "estimand": "rho",
    "sample": "replaced-12",
    "model": "sim-20261203",
    "parser": "quote-block-v1",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def drift_class(audit: Path, chapter: Path) -> tuple[str, int, int]:
    if not audit.exists():
        return "unverifiable", 0, 0
    text = normalize(chapter.read_text(encoding="utf-8"))
    units = hit = rows = rows_with_q = row_ok = 0
    dim_idx = ev_idx = None
    for line in audit.read_text(encoding="utf-8").splitlines():
        if "|" not in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if "维度" in cells:  # header row: bind or reset (anchor subtable lacks 满分)
            if "满分" in cells and "证据" in cells:
                dim_idx, ev_idx = cells.index("维度"), cells.index("证据")
            else:
                dim_idx = ev_idx = None
            continue
        if dim_idx is None or ev_idx is None or len(cells) <= max(dim_idx, ev_idx):
            continue
        if cells[dim_idx] not in DIMS:
            continue
        rows += 1
        ev = cells[ev_idx]
        quotes = re.findall(r"「([^」]+)」", ev)
        if not quotes:
            continue
        rows_with_q += 1
        units += len(quotes)
        ok = 0
        for q in quotes:
            frags = [f for f in SEPS.split(q) if f.strip()] or [q]
            if all(normalize(f) in text for f in frags):
                ok += 1
        hit += ok
        if ok == len(quotes):
            row_ok += 1
    if rows < 4:
        return "parse_fail", hit, units
    if units == 0:
        return "unverifiable", 0, 0
    evidence_ratio = row_ok / rows_with_q if rows_with_q else 0.0
    audit_ratio = hit / units
    if evidence_ratio < 0.5:
        return "drift_material", hit, units
    return ("drift_minor" if audit_ratio < 1 else "clean"), hit, units


def icc_2k(mat: np.ndarray) -> float:
    n, k = mat.shape
    grand = mat.mean()
    sst = float(((mat - grand) ** 2).sum())
    ssr = float(k * ((mat.mean(axis=1) - grand) ** 2).sum())
    ssc = float(n * ((mat.mean(axis=0) - grand) ** 2).sum())
    mse = (sst - ssr - ssc) / ((n - 1) * (k - 1))
    msr, msc = ssr / (n - 1), ssc / (k - 1)
    den = msr + (msc - mse) / n
    return (msr - mse) / den if den else float("nan")


def icc_power(target: float, model: str, sims: int = 800, draws: int = 800) -> float:
    rng = np.random.default_rng(SEED)
    sa2 = target / (2 - target)
    se2 = 1 - sa2
    shift = 0.5 if model == "rater-shift" else 0.0
    fire = 0
    for _ in range(sims):
        a = rng.normal(0, math.sqrt(sa2), 12)
        mat = np.column_stack([a + shift * j + rng.normal(0, math.sqrt(se2), 12) for j in range(2)])
        vals = [icc_2k(mat[rng.integers(0, 12, 12)]) for _ in range(draws)]
        vals = [v for v in vals if not math.isnan(v)]
        if vals and np.quantile(vals, 0.975) < 0.5:
            fire += 1
    return fire / sims


def tier_of(rho: float, lo: float, hi: float) -> str:
    if any(math.isnan(v) for v in (rho, lo, hi)):
        return "VOID"
    if lo > 0.2 and rho >= 0.5:
        return "A"
    if lo > 0:
        return "B"
    if lo <= 0 and hi >= 0:
        return "C"
    return "D"


def simulate(true_rho: float, pos_rho: float, d: float, reps: int = 3000) -> dict[str, object]:
    """Simulate position-trended panel vs resonance; report rho_hat bias and tiers."""
    rng = np.random.default_rng(SEED)
    pos = np.arange(1, 13, dtype=float)
    posz = (pos - pos.mean()) / pos.std()
    lat = true_rho / math.sqrt(1 - pos_rho**2)
    rhos = []
    tiers = {"A": 0, "B": 0, "C": 0, "D": 0}
    edge = 0
    for _ in range(reps):
        u = lat * posz + rng.standard_normal(12)
        panel = pos_rho * posz + math.sqrt(max(1 - pos_rho**2, 0)) * u + d * posz
        reso = pos_rho * posz + math.sqrt(max(1 - pos_rho**2, 0)) * (
            true_rho * posz + rng.standard_normal(12)
        )
        r = stats.spearmanr(panel, reso).statistic
        if math.isnan(r):
            continue
        rhos.append(float(r))
        z = math.atanh(max(min(r, 0.999), -0.999))
        half = 1.96 * 1.06 / math.sqrt(9)
        lo, hi = math.tanh(z - half), math.tanh(z + half)
        tiers[tier_of(r, lo, hi)] += 1
        if lo > 0.2 and r < 0.5:
            edge += 1
    arr = np.array(rhos)
    return {
        "mean_rho": float(arr.mean()),
        "bias": float(arr.mean() - true_rho),
        "q025": float(np.quantile(arr, 0.025)),
        "q975": float(np.quantile(arr, 0.975)),
        "tiers": {k: v / len(arr) for k, v in tiers.items()},
        "edge_cell": edge,
        "label": {**LABEL, "true_rho": true_rho, "position_spearman": pos_rho, "d": d},
    }


def partition_check(step: float = 0.01) -> dict[str, int]:
    grid = np.arange(-1, 1 + step / 2, step)
    counts = {"A": 0, "B": 0, "C": 0, "D": 0, "none": 0}
    for rho in grid:
        for lo in grid:
            for hi in grid:
                if lo > hi:
                    continue
                t = tier_of(float(rho), float(lo), float(hi))
                counts[t if t in counts else "none"] += 1
    return counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3]
    golden = {}
    for ch in GOLDEN:
        cls, hit, units = drift_class(
            root / "novel-xinghuo-vol1/audits" / f"chapter-{ch}-resonance.md",
            root / "novel-xinghuo-vol1/chapters" / f"chapter-{ch}.md",
        )
        golden[str(ch)] = {"class": cls, "hit": hit, "units": units}
    (args.out / "golden-drift.json").write_text(
        json.dumps({"label": LABEL, "items": golden}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    icc = {
        m: {str(t): icc_power(t, m) for t in (0.2, 0.3, 0.4, 0.5, 0.7)}
        for m in ("plain", "rater-shift")
    }
    legacy = {
        "label": {
            "sample": "replaced-12",
            "model": "E1-sim",
            "parser": "quote-block-v1",
            "estimand": "rho",
        },
        "icc_power": {"0.2": 18.2, "0.3": 15.8, "0.4": 11.0, "0.5": 6.3, "0.7": 1.2},
        "A_rates": {"true=0.5": 15.3, "true=0.6": 28.0, "true=0.7": 43.7},
        "bias_nominal": [0.038, 0.050],
    }
    (args.out / "out-icc.json").write_text(
        json.dumps({"label": LABEL, "power": icc, "legacy": legacy}, indent=2), encoding="utf-8"
    )
    tiers = {}
    for pos_rho in (0.575, 0.565):
        for true_rho in (0.5, 0.6, 0.7):
            tiers[f"pos={pos_rho},true={true_rho}"] = simulate(true_rho, pos_rho, 0.0)
    (args.out / "out-tiers.json").write_text(
        json.dumps({"label": LABEL, "tiers": tiers, "legacy": legacy}, indent=2), encoding="utf-8"
    )
    trend = {f"d={d}": simulate(0.5, 0.565, d) for d in (-0.5, -0.25, 0.0, 0.25, 0.5)}
    (args.out / "out-trend.json").write_text(
        json.dumps({"label": LABEL, "trend": trend}, indent=2), encoding="utf-8"
    )
    part = partition_check()
    (args.out / "out-partition.json").write_text(
        json.dumps({"step": 0.01, "label": LABEL, "counts": part}, indent=2), encoding="utf-8"
    )
    print("golden:", {k: v["class"] for k, v in golden.items()})
    print("partition:", part)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: 运行并精确断言**

```bash
cd "$(git rev-parse --show-toplevel)"
uv run ruff format reports/external-anchor-20261115/sim/simulate.py
uv run ruff check reports/external-anchor-20261115/sim/simulate.py
uv run python reports/external-anchor-20261115/sim/simulate.py
uv run python - <<'PY'
import json
g = json.load(open("reports/external-anchor-20261115/sim/golden-drift.json"))["items"]
expect = {"1": ("unverifiable",0,0), "2": ("unverifiable",0,0), "3": ("unverifiable",0,0),
          "9": ("clean",5,5), "12": ("drift_material",0,4), "15": ("clean",4,4),
          "16": ("drift_material",0,4), "17": ("clean",6,6), "19": ("clean",6,6),
          "21": ("clean",4,4), "29": ("clean",8,8), "31": ("clean",4,4),
          "39": ("clean",10,10), "41": ("clean",8,8), "45": ("clean",4,4), "49": ("drift_minor",6,7)}
for ch, (cls, hit, units) in expect.items():
    got = (g[ch]["class"], g[ch]["hit"], g[ch]["units"])
    assert got == (cls, hit, units), (ch, got, (cls, hit, units))
p = json.load(open("reports/external-anchor-20261115/sim/out-partition.json"))
assert p["counts"]["none"] == 0, p
print("golden+partition OK")
PY
```
Expected：`golden+partition OK`；`out-icc.json` 含 `plain`/`rater-shift` 两模型；`out-tiers.json` 含 `rho_obs=0.5/0.6/0.7`；`out-trend.json` 含 11 组 d_common/d_diff 网格（±0.5/±0.25）；`golden-synthetic.json` = parse_fail_3row / unverifiable_no_quotes / clean_one_quote；每个 out 文件含 `label`；`legacy` 含 E1 读数（18.2/15.8/11.0/6.3/1.2、A 15.3/28.0/43.7、bias [0.038,0.050]、icc_point_rule 19.5、independent_icc_0.2 24.6）。

- [ ] **Step 3: Commit**

```bash
git add reports/external-anchor-20261115/sim
git commit -m "test(spec-120): 模拟工件（drift golden 16 章/ICC 双模型/±d/A 档/edge/partition，seed 20261203）"
```

---

## AC 覆盖表（spec §2）

| AC | task | 验证 |
|---|---|---|
| 1. T2 判据全绿 | 1,2,3,4 | `just check`＋每 task 的 pytest/grep/Run |
| 2. T1 历史（N/A） | — | #127 已交付 |
| 3. 面板前定死 | 1,2,3 | Task1 grep；Task2 集成测试；Task3 check-ignore/负测/manifest |
| 4. 四元标签 | 2,4 | `analysis.json.labels`＋`sim/out-*.json.label` |
| 跨 spec：#128 依赖 | — | `analysis.json` 键集与 `void` 供 #128 消费；#128 整体在 #103 前 |

## 自检

- **Spec 覆盖**：T2 任务面（prereg r3／ICC／配平序／estimand／三档／snapshot／包同步／模拟工件／analysis.json／NaN／#115／预算／q1／四元标签）均有 task。
- **Placeholder 扫描**：无 TBD/TODO；代码步骤含真实代码与期望输出。
- **类型一致性**：`classify/icc_2k/icc_3k/bootstrap_rho/read_snapshot/verify_bundle_sha` 在 Task 2 定义并被测试与 main 使用；Task 3 的 `ratings-raterN.csv`/`items-sha256.json`/`scores-snapshot.csv` 与 Task 2 输入命名一致；Task 4 的 `golden-drift.json` 供 #128。
