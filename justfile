# Run from project root
set dotenv-load := true
set positional-arguments := true

# Recipe-authoring covenant (spec #64 C26 / F1031): recipes taking
# natural-language or flag-value parameters MUST NOT interpolate {{param}}
# into the shell line (just substitutes textually BEFORE the shell parses,
# so `;`/`$()` in the value execute). Use positional references ("$1",
# "${@:N}") — see tests/test_justfile_injection.py. `${@:N}` is bash-only,
# hence the explicit bash shell below (dash would abort: Bad substitution).
set shell := ["bash", "-cu"]

# Default: show available recipes
default:
    @just --list

# Install dependencies (dev group by default)
install group="dev":
    uv sync --group "$1"

# Run all checks (single source of truth — CI calls this; see spec #63 C25).
# The three generators run in check mode and only compare, so this recipe
# never rewrites a tracked file.
check:
    uv lock --check
    just lint
    just type
    uv run shenbi-sync-contracts --check
    uv run python tools/generate_autocheck_docs.py --check
    uv run shenbi-generate-plugins --check
    just test-ci

# Lint face: lint tools + ruff (spec #92 T4)
lint:
    uv run python tools/lint_status_strings.py
    uv run python tools/lint_invariant_coverage.py
    uv run python tools/lint_gate_power_baseline.py
    uv run python tools/lint_routing_faces.py
    uv run python tools/audit-skill-descriptions.py
    uv run python tools/lint_registry_reconcile.py --allow-missing shenbi-score-arc,shenbi-score-stratum,shenbi-score-volume
    uv run python tools/lint_bare_writes.py
    uv run python tools/lint_bare_subprocess_json.py
    uv run python tools/check_severity_vocab.py
    uv run python tools/lint_repo_consistency.py
    uv run python tools/lint_glossary_terms.py
    uv run python tools/lint_consistency_guards.py
    uv run python tools/lint_key_reconciliation.py --strict
    uv run python tools/lint_decisions_sources.py
    uv run python tools/lint_truth_format_single_source.py
    uv run python tools/lint_mustfix_emission.py
    uv run python tools/lint_chapter_num_single_source.py
    uv run python tools/lint_severity_single_source.py
    uv run python tools/lint_gate_prompt_contract.py
    uv run python tools/lint_helper_usage.py
    uv run python tools/lint_increment_teaching.py
    uv run python tools/lint_threshold_reconciliation.py --strict
    uv run python tools/lint_dead_code_allowlist.py
    uv run python tools/lint_line_refs.py
    uv run python tools/lint_private_imports.py --check
    uv run python tools/lint_audit_run.py
    uv run python tools/lint_artifact_contamination.py
    uv run python tools/lint_gate_status_comparisons.py
    uv run python tools/lint_staging_checkpoint_sites.py
    uv run python tools/count_active_specs.py
    uv run python tools/check_fixture_mirror.py
    uv run python tools/lint_no_forbid_with_computed_field.py src/shenbi/contracts
    uv run python tools/lint_no_fs_mutation.py src/shenbi
    just lint-contracts
    uv run ruff check .
    uv run ruff format --check .

# Spec #116 T1: offline gate discriminative-power replay (zero LLM, read-only)
gate-power DIR *ARGS:
    uv run python tools/gate_power_replay.py "$1" "${@:2}"

# Judge reliability offline report (spec #110) — observation plane, not a gate
judge-reliability DIR *ARGS:
    uv run python tools/judge_reliability.py "$1" "${@:2}"

# Type face (spec #92 T4)
type:
    uv run mypy src/shenbi/
    uv run basedpyright
    uv run shellcheck run_pipeline.sh tools/pre-push-check.sh tests/round-exec.sh tests/lock-calibration-hash.sh tests/test-gates.sh

# CI-shaped test face: both pytest legs + module coverage (spec #92 T4).
# Coverage threshold lives in pyproject [tool.coverage.report] fail_under (single source).
# --max-worker-restart=0: a timed-out test must fail once, visibly. It is the
# second of two guards. tests/support/xdist_scheduler_fix.py repairs pytest-xdist
# 3.8.0's crash-replacement path in the scheduler itself; this flag keeps a crash
# from starting a replacement at all in the CI-shaped run, so no scheduler bug
# can turn a timeout into a hang.
test-ci:
    uv run pytest -n auto --dist loadscope --max-worker-restart=0 -m "not last" --hypothesis-profile=ci --timeout=120 --cov=shenbi --cov-branch --cov-report=json:coverage.json --cov-report=xml:tests/coverage/coverage.xml --cov-report=term-missing
    uv run python tools/check_module_coverage.py coverage.json
    uv run pytest -p no:xdist -m "last" --no-cov --hypothesis-profile=ci --timeout=60

module-coverage:
    uv run pytest -n auto -m "not last" --cov=shenbi --cov-branch --cov-report=json:coverage.json -q
    uv run python tools/check_module_coverage.py coverage.json

# Run the fast test suite (all not-last tests; spec #92 T3 merged test/test-all;
# -p no:randomly pins order until the pytest-randomly flake root-fix spec lands).
# Default load grouping on purpose: --dist loadscope used to end in
# INTERNALERROR (KeyError on a still-collecting replacement worker, pytest-xdist
# #1425) whenever a worker died — the "束7 flake family". That path is now
# patched in tests/support/xdist_scheduler_fix.py; default load stays because
# it never needed the patch.
test *args:
    uv run pytest -n auto -m "not last" --no-cov -p no:randomly "$@"

# Run a single test file
test-file file:
    uv run pytest "$1" -v --no-cov

# Fix lint and formatting
fix:
    uv run ruff check --fix .
    uv run ruff format .

# Lint bare status strings (spec D3)
lint-status:
	uv run python tools/lint_status_strings.py

# Lint routing faces: DEPRECATED skills must not be routed anywhere (spec #59 T3)
lint-routing:
	uv run python tools/lint_routing_faces.py

# Lint audit-run artifacts: ledger rows, count reconciliation, carryover (spec #49)
audit-lint *args:
    uv run python tools/lint_audit_run.py "$@"

# Outline↔truth canon drift reconciliation: 只报不写（spec #83 T3）
outline-drift *args:
    uv run python tools/lint_outline_truth_drift.py "$@"

# Observability report (spec #81 §3): four tables + archive coverage row
observe-report *args:
    uv run python tools/observe_report.py "$@"

# Facts query face (spec #80 T3): human/CI compact views of truth/facts/*.json
facts-query *args:
    uv run shenbi-facts query "$@"

# Pool two-table reconciliation: pending_hooks overview rows vs detail sections (GO①)
pool-lint *args:
    uv run python tools/lint_truth_pool.py "$@"

# Chapter-header form assertion (spec #84 T0-14): 阿码章号恰一行/零中文数字/零英文头/章题恰一行
chapter-headers *args:
    uv run python tools/lint_chapter_headers.py "$@"

# Pool evidence rolling archival: RESOLVED sections past the window -> archive (GO②)
pool-archive *args:
    uv run python -m shenbi.pipeline.pool_archive "$@"

# Both evidence ledgers (pool + thread_map) rolling archival in one command (B 批)
ledger-archive *args:
    uv run python -m shenbi.pipeline.ledger_archive "$@"

# Volume budget guardrails: re-budget pending / ±3 drift / 保量 floor (--apply = deterministic writeback, C 批)
volume-budget *args:
    uv run python -m shenbi.pipeline.volume_budget "$@"

# Release split: settled chapters -> platform-sized publish updates (spec #70)
release-split *args:
    uv run python tools/release_split.py "$@"

# Resonance backfill: re-dispatch review-resonance for pending trend rows (spec #106 T3, 维护命令)
resonance-backfill *args:
    uv run python -m shenbi.pipeline.resonance_backfill "$@"

# Regen substrate (spec #79): quarantine old chapters + reset chapter-scoped state.
# One-shot per tag (existing tag fails closed); --dry-run prints the plan only.
regen-reset *args:
    uv run python tools/regen_reset.py "$@"

# Regen acceptance aggregator (spec #79): per-criterion PASS/FAIL/SKIP verdicts.
# Tri-state exit 0 pass / 1 fail / 2 data error.
regen-accept *args:
    uv run python tools/regen_accept.py "$@"

# Volume planning-node lint: slot deadlines / touch gaps / full-order monotonicity (spec #74)
volume-nodes dir volume:
    #!/usr/bin/env bash
    set -euo pipefail
    exec uv run python tools/lint_volume_nodes.py "$1" --volume "$2"

# Lint contract.reads fields vs truth file headings/keys (spec B.5)
lint-contract-fields:
	uv run python scripts/lint_contract_fields.py

# All contract lints: graph closure (Task 18) + field drift (B.5) + load/completeness (§5.5)
lint-contracts:
	uv run python tools/lint_contract_graph.py
	uv run python scripts/lint_contract_fields.py
	uv run python tools/lint_contracts.py
	uv run python tools/lint_contract_prose.py --fail

# Regenerate contract-derived artifacts (deps.json expected_outputs, DAG, index, body views)
generate:
	uv run shenbi-sync-contracts

# Run gates CLI (e.g., just gate G0 <seed>)
gate name *args:
    uv run shenbi-validate "$1" "${@:2}"

# Dispatch a skill
dispatch skill test_type round_dir *prompt:
    uv run shenbi-dispatch "$1" "$2" "$3" "${@:4}"

# Build docs site
docs:
    uv run mkdocs serve

# Build wheel and sdist
build:
    uv build

# Clean all build artifacts (tracked .gitkeep preserved — spec #63 F1039)
clean:
    rm -rf dist/ build/ src/shenbi.egg-info/
    mkdir -p tests/coverage && find tests/coverage -mindepth 1 ! -name .gitkeep -delete
    rm -rf site/ .cache/
    rm -rf .pytest_cache .ruff_cache .mypy_cache .basedpyright_cache

# Pre-commit run on all files
precommit:
    uv run pre-commit run --all-files

# Generate changelog from conventional commits
changelog:
    uv run git-cliff --unreleased -p CHANGELOG.md

# Initialize a novel pipeline from a seed file
pipeline-init seed project_dir="" *args:
    if [ -n "$2" ]; then uv run pipeline init "$1" --project-dir "$2" "${@:3}"; else uv run pipeline init "$1" "${@:3}"; fi

# Validate seed outline structure (run after ANY AI-tool edit of outline-example.md)
seed-validate seed="outline-example.md":
    @uv run python tools/seed_validate.py "$1"

# Regenerate the tests/fixtures outline mirror after editing the root seed
seed-sync:
    @uv run python tools/seed_sync.py

# Check pipeline status
pipeline-status project_dir:
    uv run pipeline status "$1"

# Submit a checkpoint review
# redo_steps: genesis-complete scoped reject (probe8) — comma list of genesis
# step numbers to re-dispatch, e.g. just pipeline-review <dir> reject <fb> "2,10,12,17"
pipeline-review project_dir decision feedback="" redo_steps="":
    #!/usr/bin/env bash
    args=()
    if [ -n "$3" ]; then args+=(--feedback "$3"); fi
    if [ -n "$4" ]; then args+=(--redo-steps "$4"); fi
    uv run pipeline review "$1" "$2" "${args[@]+"${args[@]}"}"

# Resume pipeline execution
pipeline-resume project_dir:
    uv run pipeline resume "$1"

# Longitudinal acceptance report: exit 0 pass / 1 fail / 2 data error (spec #68).
# Shebang form so the tool's tri-state exit code propagates (linewise may collapse 2→1).
# "$1" positional — NEVER {{dir}} interpolation (recipe covenant, spec #64 C26/F1031).
e2e-report dir:
    #!/usr/bin/env bash
    set -euo pipefail
    exec uv run python tools/report_longitudinal.py "$1"

# Canary fast loop: 3-chapter/3000-word seed through run_pipeline.sh.
# Stops at first checkpoint (exit 3) — NEVER auto-approves; resolve manually with
# `just pipeline-review <dir> <decision>` then re-run. NOT in `just check` (paid dispatch).
# Expected retry noise: seed ~1000 words/chapter < G4 floor 3000/chapter — every chapter
# walks the G4 fail→corrective-retry→auto-continue path (doubled drafting dispatch cost).
e2e-canary:
    #!/usr/bin/env bash
    set -euo pipefail
    dir="novel-canary-$(date +%Y%m%d-%H%M%S)"
    uv run pipeline init tests/fixtures/canary-3-chapter-seed.md --project-dir "$dir"
    rc=0
    ./run_pipeline.sh "$dir" || rc=$?
    echo "run_pipeline.sh exited $rc — if 3 (blocked checkpoint), run 'just pipeline-review $dir <decision>' then re-run e2e-canary"
    exit "$rc"
