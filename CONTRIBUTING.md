# Contributing to Shenbi

Thank you for your interest in contributing! This document covers setup, workflow, and standards.

## Development Environment

```bash
git clone https://github.com/ThomasChangX/shenbi.git
cd shenbi
uv sync --group dev
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
```

Requires: Python 3.11+, uv 0.5+ (PEP 735 dependency-groups), and [just](https://github.com/casey/just) (`brew install just` on macOS, `cargo install just` on other platforms, or see [the just releases](https://github.com/casey/just/releases) for prebuilt binaries).

## Daily Workflow

```bash
just check          # Run all CI checks locally (ruff, mypy, pytest)
just test           # Fast unit tests only
just fix            # Auto-fix lint + format
```

Use `just --list` to see all available commands.

## Pull Request Process

1. **Branch**: feature branches from `main`, short-lived (< 1 week).
2. **Commits**: follow [Conventional Commits](https://www.conventionalcommits.org/):
   - `feat: add X`
   - `fix: correct Y`
   - `docs: update Z`
3. **PR title**: same format as commit messages.
4. **PR template**: fill all checkboxes in `.github/PULL_REQUEST_TEMPLATE.md`.
5. **CI**: all checks must pass before merge.
6. **Squash-merge** preferred.

## Code Style

- **Linter**: ruff (configured in `pyproject.toml`).
- **Formatter**: ruff format.
- **Type checker**: mypy --strict + basedpyright --strict.
- **No `print()`** in framework code; use structlog.
- **No `ignore_errors`** in mypy overrides (target: zero overrides - the `[[tool.mypy.overrides]]` blocks currently in `pyproject.toml` are removed by Plan 1 and Plan 4).

## Code Review

A review checks every changed file against the first list and the change as a whole against the second. Cite the rule for each finding. `AGENTS.md` states the Python conventions, fixture realism (G0.9) and independent scoring (G3.4); these lists hold what it leaves unsaid.

### Every changed file

- **Signature consistency**: names, parameter types and return types match what the plan or the PR describes.
- **Status strings**: `Literal`s and enums are defined once, in `src/shenbi/contracts/enums.py`. A new status value goes there. A bare status string turns `tools/lint_status_strings.py` red.
- **Dead-wire**: every new public function, gate and validator has at least one production caller. Search for the callers; implemented but never called is a finding at Important or higher.
- **Error handling**: catch the specific exception and log it through structlog. A bare `except Exception` that swallows and degrades has, in this repo, turned an empty `declared=[]` into a false `GATE_FAIL` and silently disabled an audit.
- **Caller compatibility**: search for callers before changing a signature or contract. Existing callers keep working.
- **Generated files**: edit the `SKILL.md` contract (`reads`/`writes`/`decisions`) and regenerate. `just lint-contracts` is green and `just generate` leaves no diff in `tests/tiers/deps.json` or `docs/skills`. Regeneration reverts a hand edit.
- **Concurrency**: a write path shared by thread or process pools, or by a contract classified `WRITE_SHARED` (`src/shenbi/pipeline/write_safety.py`), goes through the existing serialization, so no update is lost.
- **Test reality**: tests exercise the real code path rather than mocks. A fixture that copies a source file stays hash-identical to it (`tools/check_fixture_mirror.py`).
- **Evidence environment**: verification runs through `just` or `uv run`, the entry points CI uses. A result from the system Python is not evidence.

### Every change

- **YAGNI and two-way dead-wire**: state stays local and imports stay acyclic; nothing grows into a God Object. Forward, each new function, gate or bridge is wired into a production caller. Backward, before building a new check, inspect the existing gate for the same invariant. One that has gone dark (a hard-coded window that expired), has zero consumers (a schema key nobody reads) or judges loosely (a permissive pattern) is a Critical finding: upgrade it first.
- **Solution minimality**: for each new mechanism, name the existing mechanism that a parameter or an upgrade could serve instead. A review that finds work to delete is doing its job. Walk the diagnosed root cause to the proposed fix and replay the paths that would relabel, re-dispatch or bypass it; list the paths tried.
- **Backwards compatibility**: CLI entry points (`shenbi-validate`, `shenbi-score`, `shenbi-dispatch`, `shenbi-phase`, `shenbi-sync-contracts`, the `pipeline` subcommands) keep their callers working. A change to the contract schema (`reads`/`writes`/`decisions`) ships with a migration path.
- **Cost**: a change adds no unnecessary dispatch, repeated context injection or output-token amplification; retries and redundant audit waves are known amplifiers. A new gate that can FAIL states its false-positive cost with one of two dispositions: a round at WARN with zero false positives before promotion to FAIL, or a cited calibration run. Without either it is a finding at Important.
- **Dependency order**: work lands in an order that respects import and contract dependencies. The producer (A writes) lands with or before the consumer (B reads).
- **Testability**: the key logic can be verified on its own. Its tier is stated (T1 per-skill, T2 phase chain, T3 end-to-end) and external dependencies arrive through fixtures.

### Measurement semantics

Only for a change that touches a metric, threshold, gate, score or statistic:

- **L1, construct**: the unit the number is measured in is the unit of the decision it feeds; a quantity measured at level A does not decide at level B. A quantile is not an absolute level. "Single source" covers the predicate and its inputs, not just a constant. A value used as ground truth has an independent check of its own.
- **L2, loop and contamination**: the selection signal differs from the evaluation signal. Watch for score, select the top, generate, and score again with the same scorer; a reference standard the pipeline manufactures itself; top-k winner's curse; revised drafts sharing a table with their originals (label leakage). L2 covers the measurement loop. Adversarial loops belong to Solution minimality.
- **L3, activation and load**: the firing rate on the real distribution (how far the threshold sits from the median or the mode; a clamp or cap at its limit that goes dark for good), and the budget and headroom the load lands on once it fires.
- **L4, discriminability**: the criterion's branches are mutually exclusive and exhaustive, and each grade is reachable for a given n (minimum detectable effect, computed rather than guessed). Falsification and confirmation are asymmetric.
- **L5, point-in-time fidelity**: the offline replay sees the information set of the online decision (walk-forward, no future rows).

These rules come from this project's SDD review rubric (v8.1), merged here when that flow was retired on 2026-12-06.

## Architecture Decisions

Significant decisions are recorded as ADRs in `docs/adr/`. Use `docs/adr/0000-template.md` as starting point. Number sequentially (next available: check `docs/adr/` for highest number).

## No-Deferral Rule

**PRs that defer work to "future sessions" are rejected.** If work is in scope, do it; if not, file a GitHub issue and link it in the PR description.

This rule exists because P-1.E (this project's foundation) was created to clean up exactly this kind of accumulated deferral.

## Testing

- **Unit tests**: `tests/unit/` — direct imports, fast.
- **Integration tests**: `tests/integration/` — cross-module, may use subprocess.
- **Property tests**: `tests/property/` — Hypothesis-based.
- **Benchmark tests**: `tests/benchmark/` - pytest-benchmark performance regression tests.

Target density: 0.10 tests/LOC (1 test per 10 framework LOC).

## Skills Are Not Pip-Installable

The Shenbi wheel contains only `src/shenbi/` (framework runtime). Skills under `skills/` are repo assets, not installable. Users needing skills should `git clone`, not `pip install`.

## Plugin Manifests

The codex platform plugin manifest (`.codex-plugin/`) is generated from a single source: `plugins/master.json`.

When adding or removing a skill:

1. Add or remove the skill directory under `skills/`.
2. Add or remove its path in `plugins/master.json` (`skills` array).
3. Run `shenbi-generate-plugins` (or `uv run shenbi-generate-plugins`).
4. Commit `plugins/master.json` plus all regenerated manifest files.

CI verifies the manifests are up to date; an ungenerated change fails the `plugin-manifest-freshness` job.

## Questions?

Open a GitHub Discussion.
