# ADR 0011: Facts SSOT (Incremental JSON Fact Store) and the One-Way Projector

- Status: accepted
- Date: 2027-01-02

## Context

The facts store (`src/shenbi/facts/`, spec #80 T1) covers only three dimensions
(`props` / `counters` / `identity`) and each has structural gaps observed in
production:

1. `props`: `lose` cleared the owner, after which `transfer`/`acquire`/`hold`
   all reject — a lost prop could never be recovered, and there is no
   destroyed terminal state.
2. `counters`: only `delta >= 1` monotonic increments, no bounds, no
   structured ledger, and G4 performed zero counters validation on settle
   sidecars.
3. `identity`: single protagonist entity only; init never seeded
   `identity.json` from character cards.
4. `settle_ops.py` released the per-file lock between Stage 1 (read/apply in
   memory) and Stage 2 (atomic write), leaving a lost-update window.
5. G4 detected nothing (zero FAIL) when a settle rewrote registry Markdown
   rows without declaring the corresponding `facts_ops`.

Two structural directions were weighed for the fact layer:

- **SQLite big-bang rewrite**: replace the JSON fact store with a relational
  database and migrate all written novels.
- **Incremental JSON facts SSOT + deterministic one-way projection**: keep
  and extend the typed JSON store; project the five registry Markdown tables
  from it deterministically.

The archived spec #80 (`docs/superpowers/specs/archive/2026-10-28-spec80-invariant-net.md`)
already sketched a `projection.py` contract with a read-only header note
(`> projected from facts/<dim>.json — do not edit`) and a P3 migration wave.

## Decision

1. **Incremental JSON facts SSOT, not SQLite.** The typed
   (`shenbi-facts-v1`) per-dimension JSON files remain the canonical layer.
   The SQLite big-bang rewrite is rejected: it risks every written novel for
   no determinism gain, and the dual-write defects are addressable in place.
2. **Three-stage atomic delivery** (maintainer ruling 2026-12-30, plan A):
   - Stage 1 (this ticket, `07`): repair the three existing dimensions
     (`PropStatus` state machine with `recover`/`destroy`; `CounterOp.ADJUST`
     with signed deltas, optional bounds and a structured
     `CounterLedgerEntry` ledger; multi-entity `identity` with `REGISTER` and
     idempotent `seed_identity_from_cards`), single directory lock
     (`truth/facts/.facts`) across both settle stages, G4 counters dry-run +
     `G4.ss.undeclared_row_edit`, and this ADR.
   - Stage 2 (`14`): four new dimensions (`entities` / `epistemic` /
     `spacetime` / `events_hooks`) and `ops_log` compression.
   - Stage 3 (`15`): the deterministic one-way projector, named
     **`projector.py`** (superseding spec #80's `projection.py` naming), which
     renders the five registry Markdown tables from facts with the read-only
     header `> projected from facts/<dim>.json — do not edit`; shadow-diff
     first, then per-table switchover, retiring the LLM dual-write path.
3. **No migration of any written novel.** Contract upgrades are
   backward-compatible defaults only (`PropFact.status` defaults to `held`,
   counter bounds default to unbounded, identity extra fields default empty).
   No backfill tool ships; legacy artifacts (e.g. `owner: ""` lost-prop
   residue) are interpreted compatibly at the state-machine layer instead of
   being rewritten. Only in-repo tracked fixtures may be updated.
4. **Dual-write enforcement tightens before projection exists.** Until the
   Stage 3 projector lands, facts stay canonical and the Markdown registries
   are the projection surface by convention: G4 now FAILs on registry
   data-row changes whose sidecar declares no corresponding `facts_ops`
   (`G4.ss.undeclared_row_edit`) for the `props` and `counters` dimensions —
   the dims whose rows are fully op-declarable under the settle skill's
   Stage 1 contract — with a compat-period WARN while a dimension's JSON is
   missing or empty. The `identity` dim stays at compat WARN (see
   Consequences: its rows are mostly not op-declarable in Stage 1, and the
   op-declarable 别名/旌名 rows keep their FAIL via
   `G4.ss.identity_row_match`).
5. **Vocabulary registration duty.** Every new or widened enum
   (`PropStatus`, `PropOp.RECOVER`/`DESTROY`, `CounterOp.ADJUST`,
   `IdentityOp.REGISTER`) is registered 1:1 in
   `docs/framework/status-vocab.md` (T901 machine reconciliation).

## Consequences

- Lost props can re-enter circulation (`LOST → RECOVERED → HELD`); destroyed
  props are terminal and reject all further ops — hard invariants the gates
  can rely on.
- Counter histories become auditable (`entries` carries chapter / delta /
  balance / source / note per op), which is the data source for the
  `particle_ledger.md` five-column projection in Stage 3.
- `identity.json` gains multi-entity semantics; `identity()` stays
  backward-compatible (protagonist-first, else first entry) while
  `identities()` exposes the full dictionary.
- Settle write-side and `save_facts` share one directory lock; any dimension
  rejection rolls back with zero writes.
- G4 rejection-form counter ops (illegal / out-of-bounds / corrupt) FAIL with
  the same P2.5 rationale discipline as props.
- The Stage 3 projector does not exist yet; until it lands, registry Markdown
  remains writer-maintained under the tightened declaration contract above.
- **Producer reachability is staged too (review r-20270102-08 M2).** Stage 1
  ships only the state-machine and validation surface for the four new op
  values (`recover` / `destroy` / `adjust` / `register`) and identity
  `entity_id` targeting; the settle skill's `facts_ops` emission contract
  still enumerates the legacy op set, so these branches are
  production-unreachable BY DESIGN until Stage 2/3 widen the skill contract.
  The one Stage-1 production writer is identity seeding: init's
  `seed_identity_from_cards` is normally a no-op (genesis/import write the
  cards after init; the exception — a target dir that already carries
  character cards without a pipeline-state.json, which init only excludes
  via an existing state file — gets real seeding, which is harmless and
  idempotent), so `resume_pipeline` re-runs it on every resume — that is
  the production entry point, and it never overwrites settle/backfill
  products (missing-entity fill only, protagonist card under the
  backfill-consistent `主角` key). Its read-modify-write runs wholly under
  the same `truth/facts/.facts` directory lock as the settle transaction
  (review round2 B), and corrupt/unreadable facts files surface as
  structured errors at both seed call sites (review round2 C).
- **Gate alignment for seeded identity (review round2 A).** Seeding makes
  `identity.json` non-empty from the first resume on, so the dim-level
  `undeclared_row_edit` trigger ("facts dim non-empty") no longer evidences
  an undeclared settle edit for identity — and Stage 1's identity op
  vocabulary (`rename`/`set_alias`) cannot declare
  登记/代词白名单/禁用名 rows at all (the `register` producer is staged to
  2/3), which would make a dim-level identity FAIL unsatisfiable in
  production. The dim-level FAIL therefore applies to `props`/`counters`
  only; the identity dim keeps the compat-period WARN, and op-declarable
  别名/旌名 rows keep their FAIL via `G4.ss.identity_row_match`
  (bidirectional, independent of `identity_ops` presence). Stage 2/3, when
  widening the skill contract with `register`, should revisit the identity
  dim's WARN-to-FAIL transition.
