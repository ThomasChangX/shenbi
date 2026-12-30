# ADR 0010: Canonical Contracts, Schemas, and Metrics

- Status: accepted
- Date: 2026-12-24

## Context

Multiple rounds of contract drift surfaced in `shenbi`:

1. `chapter-N-revision-decisions.json` conflicted across G2 (`DecisionsDoc` with `extra="forbid"`), G4 (probing top-level `severity`, `mode`, `status`), and `shenbi-chapter-revision/SKILL.md` (6 modes vs `RevisionMode`'s 5 modes).
2. `genre-config.json` mixed `camelCase`, `snake_case`, and Chinese keys inside one JSON document, forcing fallback helpers like `resolve_audit_dimensions`.
3. Chapter word counts mixed `total_chars_md_text` (non-whitespace total chars) with `word_count_md` (CJK-only) against the same thresholds, alongside four distinct CJK regex ranges.
4. Timestamps used four inconsistent formats across `src/shenbi/`.
5. Root `GLOSSARY.md` was missing despite being declared by `AGENTS.md` and `docs/agents/domain.md`.

## Decision

1. **Native Matt Pocock Glossary**: Maintain root `GLOSSARY.md` as human/agent prose with `避免：` entries. CI reads it read-only (`tools/lint_glossary_terms.py`) without generating or overwriting it.
2. **Separate Revision Decisions Schema**: Introduce `RevisionDecisionsDoc` (`$schema: shenbi-revision-decisions-v1`, `extra="forbid"`) validated consistently by both G2 and G4. Align `shenbi-chapter-revision/SKILL.md` verbatim with `RevisionMode`.
3. **Pure `snake_case` Config Schema**: Normalize `genre-config.json` (`GenreConfig`) to `snake_case` with `extra="forbid"`. Standardize `target_word_count` across schemas, tools, and skills.
4. **Single Metric & Helper Sources**:
   - Single chapter-length metric for thresholds: `total_chars_md_text`.
   - Single CJK regex constant: `shenbi.text.cjk.CJK_CHAR_RE`.
   - Single UTC timestamp helper: `shenbi.safe_write.now_iso()`.
   - Single legacy severity map: `shenbi.contracts.severity.LEGACY_SEVERITY_MAP`.
   - Single decisions payload parser: `shenbi.gates.shared.parse_decisions_payload`.
5. **Strict Typed Boundaries**: Enable `ConfigDict(extra="forbid")` on contract Pydantic models and enforce invariants via `tools/lint_consistency_guards.py` and tightened existing lints in `just check`.

## Consequences

- Test novel directories (`novel-xinghuo-vol1`, `novel-xinghuo-vol1-v2-archived`) are removed rather than migrated per maintainer approval.
- Tracked fixtures (`tests/fixtures/genre-config*.json` and revision-decisions fixtures) are migrated to canonical schemas.
- Future Matt Pocock skill upgrades remain zero-conflict because no competing `dictionary.yaml` is introduced.
