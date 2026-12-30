# Spec #127 · 转折谓词单源（transition-predicate-single-source）：同模块双同源表达式＋门↔评审对齐性质测试＋散文副本清偿

**日期**：2026-12-03｜ **系列**：测量有效性清偿批（自 #120 T1 拆出，用户裁决 B：T1 先 GO）｜ **状态**：Done (PR #413)（r1.1，2026-12-03；实现 PR #413，阶段 8 终审 C=0/I=0）｜ **优先级**：🟠 P1

**r1.1 修订（2026-12-03 · 价值门 fresh-context 驳斥：问题存活、解法有条件存活，7 项先修）**：
1. **exact-cap 测试校准**：测试内必须断言 `word_count_md(ch) == 3000`（或按计数函数反推 filler）——校准构造 `"不过"+"字"*2990+"此时"+"字"*4+"终于"` 实测 wc=3000/tc=3/密度 1.0；naive「3 转折＋3000 filler」实测 wc=3006/密度 0.998，`>`→`>=` 与 `ceil` 变异均存活（测试恒真）。
2. **gates.md 去行号**：删除 `:931` 引用（不改成新行号——本批重构会再次漂移；改为「见 `chapter_drafting.py` 的 `TRANSITION_CAP_PER_1000` 定义处」）。
3. **评审面措辞去 CAP 依赖**：「整千 wc 处比预算大 1」是 CAP=1.0 专属表述，改为「预算 ≤ 门侧首个失败计数，可能小 1（保守向），以注入值为准」。
4. **缺位主张收窄**：「无同文件对齐测试」改为「无**谓词级**对齐性质测试」——`test_review_checklist_precompute.py` 已 import 门常量并以 `ceil` oracle 钉住评审预算（常量级，非谓词级）。
5. **缓存输入口径边界**：`word_count` 是快照；**计数口径函数变更不在自动传导面**——须 bump `version`（在函数 docstring 与测试注释登记）；CAP/预算公式变更由加载重算覆盖。
6. **实施清单补两项**：删除 `review_checklist.py:60` 的 `import math`（否则 ruff F401）；`ReviewChecklist.word_count` 必须带默认值（`test_review_checklist.py` 有 **6** 处手工构造：`:103/:121/:141/:386/:387/:400`）。
7. **fixture 豁免声明**：`tests/fixtures/audits/chapter-1-anti-ai.md:16` 的 `max(5, word_count//1000)` 是 2026-10-26 真实审计输出（G0.9 禁改）——显式排除，不纳入「散文副本清偿」。

**拆分来源**：本 spec 即 #120 r1.4 的 T1（谓词级单源）全文迁移，并按第四轮价值门亲验补三项修正（fixture README 副本、gates.md 行号、草写面/评审面措辞分开）。#120 仅保留 T2/T3，见该文件「拆分与待裁定」节。

**动机证据**（自 #120 r1.4 §T1 迁移；2026-11-22 四臂盲测＋GLM 逐条亲验＋四轮价值门复核）：
- `src/shenbi/pipeline/review_checklist.py:362`（仅 import 常量 `TRANSITION_CAP_PER_1000`）＋`:391`（自算 `ceil(CAP×max(wc,1)/1000)`；「计数 ≥ 预算即 ERROR」的判定在**散文面** `skills/shenbi-review-group-craft/SKILL.md:237`，不在该代码块）vs `src/shenbi/gates/g4/chapter_drafting.py:1000-1001`（密度 `_density > CAP` FAIL）——「门 FAIL 章必不漏过评审」不变式依赖**两处独立维护的谓词表达**（门 `>` 密度 vs 评审 `≥` 计数）。
- **散文副本六处**（第四轮复核后清单）：`skills/shenbi-review-group-craft/SKILL.md:237`（评审面，接收清单注入）、`skills/shenbi-chapter-drafting/anti-ai-reference.md:22`（**草写面，不接收评审清单注入**——`REVIEW_SKILLS` 不含 `shenbi-chapter-drafting`；措辞不得写「预算由框架注入」）、`docs/framework/gates.md:61`（引 `:931` 行号已漂；该「relaxed」注记见 `_check_transitions` docstring 区，不写行号）、`docs/framework/style-directives.md:34`、`docs/framework/gate-calibration-proposals.md:64`（历史「现状」栏）、`tests/fixtures/gate-power/README.md:92`（fixture 说明），以及 `review_checklist.py:388-390` 注释。
- **缓存版本未随公式 bump**：#119 T2 改预算公式未动 `version: int = 2`；盘上活跃 26＋v2 归档 10＝36 个缓存均 v1（会被现行 v2 门重算——潜在缺陷，当前零实例）。
- 字数口径同源：门侧 `word_count_md` 与评审侧 `word_count_md_text` 同一函数族（正文 CJK 计数）——原「两次独立取 wc」主张不成立（#120 r1.1 已自认）。
- 全仓无 first-fail 函数、无门↔评审对齐性质测试、无 wc 区间性质测试（反查命令见 §5）。

**触及的不变量维度**：无（代码/文档面；不改任何叙事门判据——原「门检单源纪律面」为词面描述，非普查维度名）。

---

## 0. 根因

「单源」义务在 #119 T2 被执行为**常量级**：谓词与输入不在义务面。门侧首个失败计数＝`floor(CAP×wc/1000)+1`，评审预算＝`ceil(CAP×wc/1000)`——整千 wc 处恒差 1；这个「整千严一词」是 #119 的**有意保守向裁定**，不能被「共享单一谓词」抹平，只能被「同模块两个同源表达式＋关系测试」钉住。散文副本无机器约束，会随文档演进重新分叉，须措辞清理＋源码 pin 扩面。

## 1. 任务分解

### T1 · 谓词级单源＋门↔评审对齐性质测试（infra）
- 单源模块（落点 `src/shenbi/gates/g4/chapter_drafting.py`，与 `TRANSITION_CAP_PER_1000` 同址、最小 import 面；已验证 chapter_drafting 对 `shenbi.pipeline` 零模块级引用、无环；`gates/shared.py` 备选须连同 CAP 一起迁移，不采用）导出**两个同源表达式**：
  - `transition_first_fail_count(wc: int) -> int = floor(CAP × max(wc, 1) / 1000) + 1`——门侧首个失败计数；与现行 `_density > CAP` **逐点等价**（wc=0 护栏：tc≥1 即失败）；
  - `transition_review_budget(wc: int) -> int = ceil(CAP × max(wc, 1) / 1000)`——评审侧预算（现行行为；整千 wc 处比门首个失败计数小 1 = #119 保守向裁定）。
  - **行为零变化是硬约束**：不接受把门侧改为 `ceil` 谓词（会把 `density == CAP` 从 PASS 改 FAIL），也不接受把评审预算改为 `floor+1`（撤销整千保守向——floor+1 全区间替代案仍登记在 §3，不混入本件）。
- `review_checklist.py:391` 改为消费 `transition_review_budget(wc)`、删本地 `math.ceil` 与常量 import；`:388-390` 注释同步改指新函数；门侧 `_check_transitions` 判定改为 `tc >= transition_first_fail_count(ctx.wc)`（`_density` 仅保留用于 must_fix 报文；PASS 臂 `density` 字段字符串 `f"{tc}/{ctx.wc}"` 形态不变）。
- **缓存传导**：缓存 JSON 增 `word_count` 字段并**移除 `transition_budget`**（改为加载时派生，避免第二派生写点）；加载时用**当前函数**重算 `transition_budget`（CAP/预算公式变更自动生效，不依赖人工 bump）；`version` 2→3（schema 变更）；**v3 缓存缺 `word_count` → 视为旧格式重算（fail closed，禁止默认 0 静默算出 budget=1）**；既有断言 `version == 2` 的测试同步改 3（至多改常量面）。**边界**：`word_count` 与 `transition_count` 都是快照——**`_deterministic_precompute` 任一输入产生函数（`word_count_md_text`、`strip_narrative_body` 及其调用链 `split_frontmatter`/`strip_scene_markers`、`count_transition_words`、`segment_paragraphs`）变更不在自动传导面，须 bump `version`**（在 `_deterministic_precompute` docstring 与 `tests/unit/pipeline/test_review_checklist_precompute.py` 的 version 测试注释登记）。**实施细节**：删除 `review_checklist.py:60` 的 `import math`（否则 ruff F401）；`ReviewChecklist.word_count: int = 0` 必须带默认值（`test_review_checklist.py` 有 **6** 处手工构造：`:103/:121/:141/:386/:387/:400`）。
- 测试（复用既有文件，不新起独立性质文件）：在 `tests/unit/pipeline/test_review_checklist_precompute.py` 上扩写——保留既有 999/1000/4999/6000/9000 边界表（含 wc=6000→budget 6、tc=6 review ERROR vs gate PASS 的保守向注记）与 `version` 断言（改 3），新增 **wc=0 显式用例**（budget=1、first_fail=1——`max(wc,1)` 护栏被误删时此用例必红）与 wc∈0..30000（hypothesis）的 `transition_review_budget(wc) ≤ transition_first_fail_count(wc)` 关系断言。**test_kind=regression_guard**——现行实现已满足不等式，无红相可烧，禁止伪装 tdd_red_green。**缓存红线三例（I3）**：(a) cold 生成→warm 加载后 `transition_budget` 相等，且缓存 JSON `word_count == word_count_md(ch)`；(b) v3 缓存删 `word_count` → fail-closed 重算（不得默认 0）；(c) 手工污染缓存 `transition_budget` → warm load 用当前函数纠正（可 monkeypatch CAP 证传导）。
- 门侧 exact-cap PASS 测试（落既有 `tests/unit/gates/g4/test_transition_cap_single_source.py`，与 `test_density_caliber_recaptured` 同文件扩写）：wc=3000、tc=3（density 恰等 CAP）→ **`checks` 中 `G4.transition` 行 `s=="PASS"` 且 `must_fix` 无 `G4.transition:` 前缀**（整体 gate status 因 PRE/POST 缺失仍 FAIL——断言必须 check 级）；tc=4 → 同口径 FAIL（杀 `>`→`>=` 与 `ceil` 变异）；tc=4 臂用替换 filler 保持 wc=3000。**测试内必须断言 `word_count_md(ch) == 3000`**（校准构造：`"不过"+"字"*2990+"此时"+"字"*4+"终于"`；否则 naive「3 转折＋3000 filler」得 wc=3006/密度 0.998，测试恒真）。
- 源码面 pin 扩面（`tests/unit/gates/g4/test_transition_cap_single_source.py`）：
  - `X = 数值` 赋值副本仅允许单源模块；
  - **不引常量的字面公式**：`src/` 内 `(floor|ceil)\(` 行含 `/ ?1000`、或 `max(5,` 与 `// ?1000` 同式（白名单：单源模块与新函数；已退役注释按 **file+pattern** 白名单显式登记，不按行号）→ 判红；并加源码断言：`_check_transitions` 内出现 `transition_first_fail_count(`（防回退为密度式而测试全绿）。
- 散文/文档同步（**分面措辞，不带可漂移数值**）：
  - 评审面 `skills/shenbi-review-group-craft/SKILL.md:237`：「读注入 `transition_count`，**计数 ≥ 预算即 ERROR**；预算为评审侧首个失败计数，且 ≤ 门侧首个失败计数（可能小 1，保守向），以注入值为准，不要自行计算」；
  - 草写面 `skills/shenbi-chapter-drafting/anti-ai-reference.md:22`（**不接收注入**）：「门按 `TRANSITION_CAP_PER_1000` 密度判定；起草侧不要按绝对阈值自查（旧绝对阈口径已退役）」——不写「预算由框架注入」，**不写退役公式字面**；
  - `docs/framework/gates.md:61` 改指 `TRANSITION_CAP_PER_1000` 密度单源并**删除 `:931` 行号引用**（改为「见 `chapter_drafting.py` 的定义处」——不改成新行号）；`docs/framework/style-directives.md:34` 改密度口径；`docs/framework/gate-calibration-proposals.md:64`「现状」栏标注已退役/改指；`tests/fixtures/gate-power/README.md:92` 的 `max(5, wc//1000)` 改密度口径。
  - **fixture 豁免**：`tests/fixtures/audits/chapter-1-anti-ai.md:16` 的 `max(5, word_count//1000)` 是 2026-10-26 真实审计输出（G0.9 禁改）——显式排除，不纳入本批散文副本清偿。
- 判据：`git grep -n "TRANSITION_CAP_PER_1000" src/` 仅命中单源模块及其消费方；扩面 grep 测试绿；性质测试（含 wc=0）绿；exact-cap PASS 测试绿；缓存红线三例绿；既有 re-pin/边界表零行为变化（至多改 `version` 字面量与 `import`）；`git grep -rn "max(5," src/ docs/framework/ skills/ tests/fixtures/gate-power/README.md` 仅剩退役注记（白名单）；`just check` 全绿。
  - 已知边界：SKILL 散文不可机器执行——单源义务到「注入预算＋措辞不携带可漂移数值」为止；更强约束（散文/AST lint）另立项。

## 2. 验收
1. T1 判据全绿；
2. 行为差分＝零（性质测试含 wc=0＋exact-cap PASS 测试＋既有边界表；门/评审两侧判定逐点不变；缓存重算/缺字段传导红测）；
3. `just check` 全绿。

## 3. 风险与备选
- **floor+1 全区间替代案**（全区间精确对齐、消灭一字翻转）仍不混入——改变 #119 整千保守向裁定；如做须独立差分＋真实章回放验收；
- **散文面边界**：SKILL/参考文档的派生公式不可机器执行，只能靠措辞更新＋源码 grep 测试防副本；更强约束登记后续候选；
- **缓存 schema 变更**：version 2→3 使在飞缓存全部重算一次（36 个 v1 缓存本就会被 v2 门重算，成本一次）；缺 `word_count` 一律 fail closed 重算；
- **L3 活性基线**：`G4.transition` 在 vol1 50 章真实 firing 0.00、max 密度 0.809（`reports/2026-11-22-gate-power-vol1-post119.md:16`、`docs/framework/gate-power-baseline.md:46`）；flooded fixture 证明门可失败。本批是谓词重构非门标定，不做 CAP 重标定（#118 裁定面）；
- 与 #120 T2/T3 无依赖（同出 #120 但原子拆出；#120 不再施工 T1）。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单（假设修法全部实施，根因能否复发）**：
- ①第三处消费方再手写公式 → 源码面扩面 grep（含不引常量的 `ceil(…/1000)`/`max(5,…//1000)`）＋散文措辞改「注入值，勿自算」；散文仍可能被 LLM 重算 → 已知边界（无可执行面，登记后续 lint）；
- ②门侧绕开函数直改（`>`→`>=`）→ exact-cap PASS 测试（density==CAP 必须 PASS）；
- ③缓存公式/CAP 传导断点 → 缓存存 wc、加载重算，缺字段 fail closed；
- ④性质测试恒真（`ceil ≤ floor+1` 数学恒等）→ 降级为 regression_guard，红相由 exact-cap 与 wc=0/边界用例承担；
- ⑤散文副本漂移 → 六处副本同批清偿（评审面/草写面分开措辞）＋ fixture README 纳入；
- ⑥旧缓存带旧预算复用 → version 2→3＋缺字段重算。

**⑤ 候选机制清单（buy-before-build）**：
- `gates/shared.py` 既有 helper 位（章体口径单源，备选落点）；`tests/property/gates/test_gate_invariants.py` hypothesis 框架（备选）；`test_transition_cap_single_source.py` 既有 pin 范式（扩面）；`test_review_checklist_precompute.py` 既有边界表/公式测试（复用扩写）；`lint_threshold_reconciliation`（仅裕度对账，不覆盖谓词面——#119 已证，非替代）。**缓存备选（已评估）**：warm load 时从章节文件重算 wc（不加 schema 字段）——避免字段但引入重复读盘；选 schema 路线（version bump 零边际）。

## 5. 价值门复核记录（自 #120 r1.2-r1.4 迁移 · 2026-12-02/03）

- 缺位主张反查（仓库根目录可直接执行；「空」=无输出）：
  - `grep -rn "first_failing" src/ tests/ tools/` → 空
  - `grep -rEn "range\([^)]*30000|for wc in" tests/` → 空
  - `comm -12 <(grep -rl --include="*.py" "chapter_drafting" tests/ | sort) <(grep -rl --include="*.py" "review_checklist" tests/ | sort)` → 命中 `tests/unit/pipeline/test_review_checklist_precompute.py`（**仅常量级 oracle**：import 常量＋`ceil` 复算评审预算；**无谓词级对齐性质测试**——本件新增）；
- 散文副本：`grep -rn "max(5," src/ docs/framework/ skills/ tests/fixtures/gate-power/` → src 三处退役注记/待改注释＋`style-directives:34`＋`gate-calibration-proposals:64`＋`gates.md:61`＋`tests/fixtures/gate-power/README.md:92`；本件同批清偿。**排除** `tests/fixtures/audits/chapter-1-anti-ai.md:16`（真实审计输出，G0.9 禁改）。
- exact-cap 构造校准（协调者实算）：校准式 `"不过"+"字"*2990+"此时"+"字"*4+"终于"` → wc=3000、tc=3、密度 1.0；naive「3 转折＋3000 filler」→ wc=3006、密度 0.998——测试须断言 wc==3000，否则变异存活。
- 缓存：`find . -name "review-checklist-*.json"` = 36（活跃 26＋v2 归档 10），均 version=1。
- 逐点等价：四轮价值门期间已全枚举（wc 0..30000、tc 0..39 零反例；`density > CAP` ⇔ `tc >= floor(x)+1`）。
- 面注入边界：`REVIEW_SKILLS` 不含 `shenbi-chapter-drafting`（`review_checklist.py:22-56`）；`dispatch_helper.py:1354` 仅对 review skill 注入——草写面措辞不得声称注入。
