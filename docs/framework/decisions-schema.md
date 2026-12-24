# Decisions Schema v1

**Version**: `shenbi-decisions-v1`
**Status**: Active (spec archive/2026-07-07-clean-context-handoff-design.md, Layer A)

## Purpose

Decisions-sidecar artifacts (`*-decisions.json`) persist structured decision
summaries that downstream skills read as lightweight references (Anthropic
"artifact + lightweight reference" pattern). This document is the single
source of truth for the schema.

## Schema

```json
{
  "$schema": "shenbi-decisions-v1",
  "skill": "shenbi-context-composing",
  "chapter": 5,
  "produced_at": "2026-07-07T12:00:00Z",
  "selections": [
    {
      "target": "truth/chapter_summaries.md",
      "selected": ["ch1", "ch2"],
      "basis": "adjacent_to_target_chapter",
      "severity": "low",
      "omitted": []
    }
  ],
  "adjustments": [
    {
      "issue_id": "drift_003",
      "severity": "medium",
      "handling": "compensate_via_pacing",
      "rationale": "drift absorbed by plan pacing"
    }
  ],
  "budget": {
    "context_tokens_estimate": 8500,
    "limit": 12000,
    "trim_applied": "none"
  }
}
```

## Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `$schema` | string | yes | Must be `shenbi-decisions-v1` |
| `skill` | string | yes | Skill name that produced this file |
| `chapter` | int \| null | 可空 | Chapter number；非章节型 skill（如 shenbi-genre-config 配置更新）省略 |
| `produced_at` | string | yes | ISO 8601 timestamp |
| `selections` | array | yes | List of selection decisions |
| `adjustments` | array | no | Drift/conflict adjustments |
| `budget` | object | no | Context budget tracking |
| `facts_ops` | object | no | Spec #80 settle 双写（**仅 shenbi-state-settling**）：`props`/`counters`/`identity` op 数组 + `rationale`；缺省 = 旧 settle 兼容期（G4.ss WARN）。条目形态见 `src/shenbi/facts/schemas.py` 事件模型 |

## Enums

### `selections[].basis`
- `adjacent_to_target_chapter` (routine)
- `arc_relevance` (routine)
- `volume_scope` (routine)
- `manual_override` (anomaly)

### `selections[].severity`
- `low` (default — rationale forbidden)
- `medium` (rationale required)
- `high` (P2.5 escape hatch — rationale required)

### `adjustments[].handling`
- `compensate_via_pacing`
- `explicit_callout`
- `defer_to_next_chapter`
- `ignore`

### `budget.trim_applied`
- `none`
- `oldest_first`
- `lowest_relevance`
- `manual`

## P2.5 Rationale Rules

| Condition | rationale field |
|-----------|----------------|
| routine basis + severity `low` | **FORBIDDEN** |
| routine basis + severity `medium` | **REQUIRED** |
| routine basis + severity `high` | **REQUIRED** |
| `manual_override` (any severity) | **REQUIRED** |
| `adjustments[]` (any) | **REQUIRED** |
| rationale present | ≤100 chars |

## Revision Decisions Sidecar (`shenbi-revision-decisions-v1`)

`chapters/chapter-N-revision-decisions.json` uses a dedicated strict schema
(`RevisionDecisionsDoc` in `src/shenbi/contracts/schemas/decisions.py`,
`extra="forbid"`) validated identically by both G2 and G4:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `$schema` | string | yes | Must be `shenbi-revision-decisions-v1` |
| `skill` | string | yes | `shenbi-chapter-revision` |
| `chapter` | int \| null | optional | Chapter number |
| `produced_at` | string | yes | UTC ISO 8601 timestamp (`now_iso()`) |
| `severity` | `SeverityLevel` \| null | no | `low` / `medium` / `high` |
| `mode` | `RevisionMode` \| null | no | `spot-fix` / `regenerate` / `constrained-regenerate` / `reconstruction` / `no-revision` |
| `status` | `RevisionStatus` \| null | no | `preserved` / `skipped` / `delegated` / `reconstructed_from_cross_source_evidence` |
| `selections` | array | no | Selection decisions (`Selection`) |
| `adjustments` | array | no | Revision adjustments (`Adjustment`, every entry requires `rationale` 20–100 chars) |
| `budget` | object \| null | no | Context budget tracking (`Budget`) |
| `preservation_check` | object \| null | no | Structured preservation check block |
| `acceptance` | object \| null | no | Revision acceptance metadata |

## Per-Skill Differences

| Skill | selections targets | adjustments type |
|-------|-------------------|-----------------|
| `context-composing` | truth files, world/rules, chapters | drift, budget trims |
| `market-radar` | market data, trend signals | trend exceptions |
| `chapter-drafting` | plan beats, foreshadowing | pacing deviations, opening |
| `chapter-planning` | arc elements, beats | plan deviations |
| `chapter-revision` | review issues, strategies | deferred issues |
| `state-settling` | state deltas, summaries | conflicts, resolutions |
| `short-drafting` | outline elements, structure | length, tone shifts |
| `genre-config` | config knobs, thresholds | threshold overrides |
