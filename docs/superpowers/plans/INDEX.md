# Plan 执行索引

> **最后更新**：2026-12-04（spec #120 完结归档 PR #421——T2 最小核 4 task（prereg r3/analyze.py r3/盲评执行包/模拟工件；`just check` 6876 passed）；前次 2026-12-03（spec #127 完结归档 PR #413——转折谓词单源单 infra task（双同源表达式＋缓存 wc 传导＋散文副本清偿；`just check` 全绿）；前次 2026-12-03（spec #127 plan 创建——转折谓词单源单 infra task（双同源表达式＋缓存 wc 传导＋散文副本清偿）；前次 2026-12-02（spec #126 完结归档 PR #405——章节完成检查点槽守卫单 task（T1 `_complete_chapter` 槽守卫保留同轮待决 ESCALATION＋终审 F1 staged truth 提交随迁；TDD 主用例 HEAD 红→绿，`just check` 6842 passed）；前次 2026-12-01（spec #125 完结归档 PR #403——重派队列单检查点槽两 task：T1 执行器批语义（顺延／失败后整批停／因果序消费端归一／槽守卫；公开 seam 27 例＋子进程 driver 5 例＋槽守卫 2 例，HEAD 必红 31）／T2 `pipeline status` 露出待决文案与队列＋`RedispatchDeferredReason` 词表登记；前次 2026-11-29（spec #121 完结归档 PR #394——实弹续跑解堵批七 task：T3 钩子面本章证据行豁免／T1 结算预算「不扩大弃面则保留本章声明审计」＋00301 回放／T2 升检查点 helper＋AST 守卫＋批准面两条告警＋整链回归；前次 2026-11-22（spec #119 完结归档 PR #376））
> **活跃 plan 数**：0 | **已归档**：154（见 `archive/`——最近归档：[2026-11-22-spec120-measurement-validity-repairs.md](archive/2026-11-22-spec120-measurement-validity-repairs.md)，PR #421：T2 最小核（prereg r3/analyze.py r3/盲评执行包/模拟工件 4 task；`just check` 6876 passed）；前一枚：[2026-12-03-spec127-transition-predicate-single-source.md](archive/2026-12-03-spec127-transition-predicate-single-source.md)，PR #413：转折谓词单源单 infra task（双同源表达式/缓存 wc 传导/散文副本清偿；`just check` 全绿）；前一枚：[2026-12-01-spec126-chapter-complete-checkpoint-overwrite.md](archive/2026-12-01-spec126-chapter-complete-checkpoint-overwrite.md)，PR #405：章节完成检查点槽守卫单 task（T1 保留同轮待决 ESCALATION＋终审 F1 staged truth 提交随迁；`just check` 6842 passed）；前一枚：[2026-11-29-spec125-redispatch-queue-single-checkpoint-slot.md](archive/2026-11-29-spec125-redispatch-queue-single-checkpoint-slot.md)，PR #403：重派队列单检查点槽两 task 全链（T1 执行器批语义：一次排空至多一个事件，HEAD 必红 31／变异 10/10；T2 status 两键＋`RedispatchDeferredReason` 词表登记）；[2026-11-24-spec121-resume-unblock-batch.md](archive/2026-11-24-spec121-resume-unblock-batch.md)，PR #394：实弹续跑解堵批七 task 全链（T3 钩子面本章证据行豁免，00301 重放 `content_dropped:3行`→过门／T1 结算预算「不扩大弃面则保留本章声明审计」／T2 升检查点 helper＋AST 守卫＋批准面两条告警）；[2026-11-21-spec119-post118-calibration-cleanup.md](archive/2026-11-21-spec119-post118-calibration-cleanup.md)，PR #376：post118 标定收尾两 task（T1 uniqueness 纯形池过滤+谓词单源 FAIL 32→0／T2 review 预算派生+措辞清偿）；[2026-11-15-spec110-judge-reliability-harness.md](archive/2026-11-15-spec110-judge-reliability-harness.md)，PR #374：评审信度 harness 六 task 全链（trend confidence 扩展/扫描层/统计核心/报告组装+recipe/两处接线）+C3 评级双口径裁定+证据锚逐字复现；前一枚：[2026-11-20-spec118-gate-calibration-landing.md](archive/2026-11-20-spec118-gate-calibration-landing.md)，PR #370：门标定落地批全链（七门裁定执行+死门修复+升格锚义务清偿）；前一枚：[2026-11-01-spec93-threshold-authority.md](archive/2026-11-01-spec93-threshold-authority.md)，PR #365：阈值权威化八 task 全链；前一枚：[2026-11-15-spec109-audit-bundle-coverage.md](archive/2026-11-15-spec109-audit-bundle-coverage.md)，PR #361：follower 审计饿死全链修复+基准脚本仲裁器；前一枚：[2026-11-15-spec106-resonance-floor-liveness.md](archive/2026-11-15-spec106-resonance-floor-liveness.md)，PR #356：动态 floor+孤岛接活+数据卫生三件；前一枚：[2026-11-15-spec91-state-concurrency-discipline.md](archive/2026-11-15-spec91-state-concurrency-discipline.md)，PR #343：名册单源+lint 收缩+decisions 换源+allowlist JSON）；最近归档：[2026-11-15-spec92-test-ci-hygiene.md](archive/2026-11-15-spec92-test-ci-hygiene.md)，PR #346：_tool_hashes 整删+拆双职改名+load_deps/REPO_ROOT 单源+标记退役+just 子配方+沉积清除

Plan 文件在 spec 进入实施阶段后才创建。PR #39（Token-efficiency 总纲 P0+P1）已交付并归档。

---

## 活跃 Plan



## 待执行的 spec → plan 映射

活跃 spec 的执行队列、优先级、依赖关系见 [`specs/INDEX.md`](../specs/INDEX.md)。每个 spec 的「对应 plan」字段标记了 plan 是否已创建：

- `❌ 未写` → 该 spec 进入实施阶段时再创建 plan（避免过早规划）
- `✅ ready` → plan 已创建并位于本目录（执行 spec 时此页面会同步登记）

- **spec #83 三面一致性之网**（`2026-10-31`，PR #271）— POST 引句两臂门/修订联动+stale 三站点/打摆计数+分族路由/follower 完成语义/计数三支路/余额双面锚+束级升格/来历锚/canon 回灌 lint/声口 token 族+口径清偿；§10 九支路 shadow 全闭环

## 归档说明

已完成的 plan 在 `archive/` 中按日期排序，保留作历史记录（数量与对应 PR 区间随归档持续增长，以页头计数为准）。按系列：

- **P-1 基础卫生**（`2026-06-14` a/b/c/d，PR #3）— pyproject/uv/lint、pytest+CI+pre-commit、structlog+异常+ADR、重构清理
- **P-1.E 地基补完**（`2026-06-15` 01–07，PR #4）— src 布局、PR-fraud 填实、工具链、测试、CI 供应链、企业化、文档配置
- **测试与门体系**（`2026-06-11` gate-system / test-framework、`2026-06-13` integrity、`2026-06-16` coverage，PR #1/#2）— G0–G7、三层测试、完整性加固、90%/80% 覆盖率
- **契约单一信源**（`2026-06-21`、`2026-06-29` pillar 1–6，PR #6/#8）— contracts 骨架、门派生、CJK、trace、所有权、属性测试、文档 lint
- **质量门**（`2026-06-22`、`2026-06-28` wave 1–4，PR #7）— 正向门、分层系统 helper/memory/scoring/loop
- **文档重设计**（`2026-07-01`，PR #10）
- **Novel Pipeline**（`2026-07-02` wave 1–5 + root-cause + coverage-matrix、`2026-07-06` phase1-defect，PR #11/#13/#14）
- **性能与上下文交接**（`2026-07-07` perf-redesign、clean-context-handoff，PR #16/#17）
- **一致性基础设施**（`2026-07-08`，PR #17）
- **CI 优化**（`2026-07-09`，PR #18）
- **P0 阻塞修复**（`2026-07-16`，PR #19）
- **07-19 一致性与韧性集群**（`2026-07-19-01` ~ `-19`，19 个 plan，PR #19）

最近归档项：
- **2026-11-14 spec89-gates-internal-repair**（PR #337）——CheckContext 拆分+五窄助手+章号单源+shared 出鞘+G0.12 真实现
- **2026-11-14 spec88-gate-finding-contract**（PR #334）——finding() 发射器+AST lint+三族改写+check_id 单源+精确匹配+id inventory

- `2026-11-12-spec87-god-file-decomposition.md`（SDD #87 完结：PR #331 · 2026-11-13——god 文件拆分与正名：五体制出鞘/ExtractSpec 注册表/BuiltPrompt NamedTuple/26 名 roster/正名+基线冻结）
- `2026-10-30-spec82-retention-engine-net.md`（SDD #82 完结：PR #263 · 2026-10-31——T0 快照/序列门×4/钩龄/母题触点/留存锚参数化/shadow 纪律；运行侧验收=卷一重生成窗口）

- `2026-09-18-spec40-master-closure.md`（SDD #40 收官 pass：ledger 回写补齐 44 行 + spec #67 登记 + 总纲归档）
- `2026-09-17-c26-shell-injection-fix.md`（SDD #64 C26 shell/just 包装层注入，PR #220）
- `2026-09-13-c25-ci-just-sync.md`（SDD #63 C25 CI/just 双向同步漂移，PR #217）
- `2026-09-07-c37-dead-code-enforcement.md`（SDD #51 C37 死代码清理与零接线执法，PR #179 + review 修复 #180）
- `2026-09-07-spec54-c16-fixture-authenticity.md`（SDD #54 C16 fixture 真实性与 G0.9 执法，PR #174）
- `2026-09-04-spec42-c28-perf-antipatterns.md`（SDD #42 C28 性能反模式，PR #153 + flake 修复 #154）
- `2026-08-31-spec34-status-vocab.md`（SDD #34 状态词表单源，PR #129）
- `2026-08-31-spec31-g3-independence.md`（SDD #31 G3 独立性 C5，PR #122）
- `2026-09-07-c33-retry-taxonomy.md`（SDD #47 C33 重试/失败分类统一，PR #164）
- `2026-08-31-spec30-decisions-chain.md`（SDD #30 decisions 链 C4，PR #120）
- `2026-08-30-snapshot-wiring-removal.md`（SDD #26 快照子系统路径 3 移除，PR #105）
- `2026-08-30-truth-write-path.md`（SDD #21 truth 写路径，PR #88）
- `2026-08-30-z11-output-contracts.md`（SDD #20 z11 产物契约，PR #82 + #83/#84/#85）
- `2026-08-30-security-injection.md`（SDD #22 安全与提示注入修订版，PR #90 修订 + #91 交付）

- `2026-07-19-19-end-to-end-validation-protocol-plan.md`（4 阶段端到端验证，PR #19）
- `2026-07-19-17-pipeline-infrastructure-and-resilience-plan.md`（崩溃恢复 + tenacity 重试 + JSON mode，PR #19）
- `2026-07-16-p0-blocking-fixes.md`（4 个 P0 死路径/stub 修复，PR #19）
- `2026-07-09-ci-optimization.md`（CI 16.6min → 8min，PR #18）
- `2026-07-08-contract-consistency-infrastructure.md`（RoundPaths + 契约一致性，PR #17）
- `2026-07-07-clean-context-handoff.md`（decisions-sidecar + 字段级 reads，PR #16/#17）

> 技术细节查各 archive plan 正文，不在此复述。
