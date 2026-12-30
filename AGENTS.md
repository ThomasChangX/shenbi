## Repository Guidelines

### Project Structure

```
shenbi/
├── src/shenbi/             # Framework runtime code
│   ├── pipeline/           # Pipeline engine: dispatch_helper, chapter_loop, truth_io, read_extractors, cli
│   ├── gates/              # G0-G7 gate enforcement (g4/ holds per-skill checkers)
│   ├── dispatcher/         # Dispatcher CLI and execution modes
│   ├── contracts/          # Skill contract loader/registry/ownership
│   ├── records/ trace/ cost/ audit/ config/ text/ skill_utils/  # Supporting modules
│   ├── exceptions.py       # Typed exception hierarchy
│   ├── logging.py          # structlog configuration
│   ├── scoring.py          # Rubric-based 0-100 scorer
│   └── phase_runner.py     # T2 phase state machine (T3 pipelines use the one under pipeline/: state.py, machine.py, transitions.py)
├── tests/                  # Test code only (unit, integration, property, benchmark)
│   ├── fixtures/           # Real skill outputs (no mocks)
│   └── baselines/          # Differential testing baselines
├── skills/                 # functional (shenbi-*) + meta skills (using-shenbi, shenbi-writing-skills); authoritative count via tools/lint_registry_reconcile.py
├── docs/                   # Documentation, ADRs, specs, plans
├── .github/workflows/      # CI: ci, security, docs, codeql, release
├── pyproject.toml          # PEP 621 + tool config
├── uv.lock                 # Locked deps with hashes
├── justfile                # Task runner (just check, just test, etc.)
├── executor_config.toml    # Per-skill temperature/max_tokens (API dispatch)
├── AGENTS.md              # Agent entry point
└── command-to-give.md      # Execution protocol
```

### Key Commands

Use entry points (not `python3 tests/X.py`):

- `just check` — Run all CI checks locally
- `just test` — Fast suite (all `not last` tests, no coverage; order pinned)
- `just audit-lint` — Audit-run artifact lint: ledger rows, count reconciliation, cross-round carryover (spec #49)
- `just pool-lint <dir>` — Pool + thread two-table reconciliation: pending_hooks overview rows vs detail sections, thread_map 线索总览表 vs 线索详情 (`--repair` re-derives stale rows)
- `just pool-archive <dir> --resolved-through <ch>` — Pool evidence rolling archival: RESOLVED sections past the window move to `truth/pending_hooks_archive.md`
- `just ledger-archive <dir> --resolved-through <ch>` — Both evidence ledgers (pool + thread_map) rolling archival in one command (B 批)
- `just resonance-backfill <dir> [--chapters a-b|c,d]` — Re-dispatch review-resonance for pending trend rows (spec #106 T3, 维护命令)
- `just volume-budget <dir> [--apply]` — Volume budget guardrails: re-budget pending / per-volume ±3 drift / 保量 floor; `--apply` performs deterministic total_chapters + skeleton writeback (C 批)
- `just release-split <dir> [--platform fanqie|qidian]` — 发布切分层：已收束章节 → 平台档位发布更（`publish/<platform>/`，spec #70）
- `just outline-drift <dir> [--volume N]` — 卷纲↔truth canon drift 对账：物象清单/来历短语/承诺件/欠账四面对账，finding 交人工裁定（只报不写，spec #83 T3）
- `just gate-power <dir>` — 门禁判别力离线回放（spec #116，报告落 reports/）
- `shenbi-validate G0 <seed>` — Gate 0: environment check
- `shenbi-validate G2 <files> <type>` — Gate 2: output validation
- `shenbi-validate G4 <skill> <files>` — Gate 4: skill-specific structural check
- `shenbi-score score <rubric> <scores.json> --test-type generative` — Score output
- `shenbi-phase start <phase> --round-dir <dir>` — Phase state machine
- `shenbi-dispatch <skill> <test_type> <round_dir> <prompt>` — Sub-agent dispatch
- `pipeline override-resonance <dir> <chapter> --overall N [--dims 情感落地=a,…] [--note …]` — Mark a resonance trend row human_overridden (spec #106 T3)

Or via `just`:
- `just gate G0 outline-example.md`
- `just dispatch shenbi-worldbuilding generative /tmp/round "prompt"`
- `just pipeline-init <seed>` — Initialize novel pipeline from seed
- `just pipeline-status <dir>` — Check pipeline status
- `just pipeline-review <dir> <decision>` — Submit checkpoint review
- `just pipeline-resume <dir>` — Resume pipeline execution

Install: `uv sync --group dev` (PEP 735 dependency groups, not extras).

### Skill Authoring

Every skill is `skills/<name>/SKILL.md` with YAML frontmatter:
- `name`: lowercase-kebab
- `description`: ONLY when-to-use trigger conditions, ≤500 chars. Never describes what the skill does.

Critical skills include DOT flowcharts for authoritative process definition and anti-rationalization tables. Use "your human partner" for the author, "truth files" for project state, "chapter memo" for the 8-section planning doc.

**Contract-upgrade discipline**: a batch that adds required memo/artifact fields enforced by a hard gate is a breaking change for resumable runs — it must ship in the same batch with either a backfill/migration tool for in-flight project artifacts (see `tools/plan_craft_backfill.py` for the pattern) or an explicit "no existing artifacts affected" statement in the commit message. When the second such field lands, introduce `plan_format` versioning instead of a third bespoke tool.

### Decisions-Sidecar Artifacts

Skills that produce natural-language or ephemeral outputs also produce a
`*-decisions.json` sidecar artifact (Layer A). This carries structured
decision summaries (selections, adjustments, budget) that downstream skills
read as lightweight references.

Key rules:
- `kind: ephemeral` skills migrate to `kind: artifact` with decisions.json in writes
- Schema: `shenbi-decisions-v1` (see `docs/framework/decisions-schema.md`)
- P2.5 rationale rule: rationale FORBIDDEN on routine+low-severity, REQUIRED on manual_override + medium/high-severity + adjustments
- G2 validates decisions.json per file under `file_type="decisions"`: `.json` sidecars take the G2.dec branch (word count skipped); the `.md` main artifact falls through to chapter checks (spec #30 T1) — snapshot backups (`*snapshot*`) are exempt
- G4 validates schema + P2.5 rules; pipeline G4 file lists include contract-declared decisions sidecars (spec #30 T2)
- G2 and G4 share one decisions-JSON parse policy (`parse_decisions_payload`: concat detection + raw_decode recovery; recovered objects still schema-validated)
- Producer declarations are reconciled across three sources (SKILL writes / truth-files.yaml / schema doc) by `tools/lint_decisions_sources.py` (runs in `just check`)
- Downstream skills declare decisions.json in their `reads:`

### Field-Level Reads

Skills can declare which fields of a truth file they consume via dict-form
reads (Layer B):

```yaml
contract:
  reads:
    - file: truth/current_state.md
      fields: [系统演化阶段, 参数当前位置, 进行中的情节线]
```

The dispatcher filters file content to only declared fields before the LLM
sees it (LangChain "filtered portions" strategy). If a declared field is
missing from the file, the escape hatch returns the full file + logs WARN.

### Testing

Three-tier framework: **T1** per-skill (generative/bug-hunt/clean), **T2** phase chains, **T3** end-to-end pipelines. All scored 0–100 via `shenbi-score score` with `--test-type` dimension filtering.

Thresholds: **≥94** for tier advancement, **≥90** for individual test pass, **100** as convergence target. Gates G0–G7 enforce quality at every stage—no gate can be skipped. Scoring MUST use an independent subagent (G3.4); dispatcher-scored results are invalid.

Fixtures under `tests/fixtures/` are exclusively real skill outputs or upstream-generated copies (G0.9 prohibits hand-crafted mocks). All test scenario inputs must reference `tests/fixtures/` paths. Structural unit-test cases (adversarial paragraph layouts, ledger states) may construct inputs inline or via tmp_path — G0.9 forbids fixtures impersonating real skill outputs, not constructed structural inputs.

### Commit Conventions

[Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `test:`, `docs:`, `chore:`.
```
feat: add phase-runner.py state machine for T2/T3 execution
fix: resolve G6 marker filename mismatch
test: add integration tests for gate markers and G7 audit
docs: add T2/T3 protocol to command-to-give.md
chore: add round output patterns to .gitignore
```

### Python Conventions

Framework code under `src/shenbi/` uses Python 3.11+, `pathlib.Path` for file I/O, `json` for structured output. Gate functions return `passed()`/`fail()` helpers. Keep gate checkers idempotent—every function is a pure validation with no side effects on output files. Sole exemption: G1.4's idempotent `.bak` backup write (adjudicated in docs/framework/gates.md, spec #48). No `print()` in framework code (enforced by ruff T20, zero exemptions in `src/shenbi/`); user-facing text goes through `shenbi.cli_utils.echo` (`err=True` for stderr), machine-readable CLI stdout through `shenbi.cli_utils.emit_json` or direct `sys.stdout.write`; use structlog for logging.

### PR Review Protocol

When processing PR review comments and CI failures, follow these rules in order:

1. **Validate locally before pushing.** Run `just check` (single source of truth — the old hand-chained equivalent command omitted the lint face and the `-m "last"` second pytest phase, so it was never equivalent). Do not push until all checks pass locally.

2. **Collect all failures before fixing.** Pull ALL CodeQL comments, ALL Copilot comments, and ALL CI failure annotations at once. Produce a complete inventory before writing any code. Never fix one error, push, and repeat.

3. **Reply AND resolve every review thread after fixing.** Fixing code ≠ closing a review comment. After every fix is pushed: (a) reply individually to each thread via `gh api repos/{owner}/{repo}/pulls/{pr}/comments/{id}/replies -f body="..."`, (b) **resolve the conversation** via GraphQL (there is no REST endpoint): `gh api graphql -f query='mutation { resolveReviewThread(input: {threadId: "PRRT_..."}) { thread { isResolved } } }'` — get thread IDs via `gh api graphql -f query='{ repository(owner:"...",name:"...") { pullRequest(number:N) { reviewThreads(first:20) { nodes { id isResolved path } } } } }'`. (c) Confirm zero unresolved threads before reporting completion. Replying without resolving leaves the PR visually blocked.

4. **Fix blocking infrastructure before feature work.** If the pre-push hook itself is broken (blocking ALL pushes, not just yours), fix it first — don't `--no-verify` around it. Example: `tools/pre-push-check.sh` had `--cov-fail-under=85` on the second pytest invocation (should be `--no-cov`), which overwrote `coverage.xml` with 17% and blocked every push.

<!-- agent-ops:begin -->
## Agent ops

领票、写报告、读任何记录之前，先读 `docs/agents/ops-flow.md`；拿不准一个动作会不会被拒时，也读它。

票外发现写进报告的那一节，不进发现账、不写处置记录；一轮的票收齐后由和实现者不同血统的只读席位评估长期影响和修理的利弊，评估通过（对系统长期有帮助、好处比代价大）的，协调者可以开票并准入（同一次提交写决策记录，`evidence` 引维护者 2026-12-18 的原话，注明代理操作、可推翻）；没通过的留在那一节。涉及提交闸自己的文件、准入规矩或流程页本身的，仍要维护者点名。完成定义以 `docs/agents/ops-flow.md` 开头那一节为准，优先于技能里的说法。
<!-- agent-ops:end -->

## Agent skills

### Issue tracker

Issues live as local Markdown files under `.scratch/<feature-slug>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical triage roles use the skill's default label strings. See `docs/agents/triage-labels.md`.

### Domain docs

single-context: `GLOSSARY.md` at the repo root plus `docs/adr/`. See `docs/agents/domain.md`.
