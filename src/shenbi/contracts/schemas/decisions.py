"""Single source of truth for decisions.json validation.
Replaces hand-rolled checks in g2.py, g4/decisions_validator.py, g4/_decisions_schema.py.
Field shapes from phase-0 investigation of tests/unit/gates/test_g4_decisions.py.
"""

from __future__ import annotations
from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, model_validator

from shenbi.contracts.enums import SeverityLevel
from shenbi.facts.schemas import CounterEvent, IdentityEvent, PropTransferEvent

DECISIONS_SCHEMA_VERSION = "shenbi-decisions-v1"
REVISION_DECISIONS_SCHEMA_VERSION = "shenbi-revision-decisions-v1"
_RATIONALE_MAX_CHARS = 100

Basis = Literal["adjacent_to_target_chapter", "arc_relevance", "volume_scope", "manual_override"]
# spec #34 F211: SeverityLevel lives in contracts.enums (imported above) — single
# source shared with RevisionSeverity; re-exported here for decisions callers.
Handling = Literal["compensate_via_pacing", "explicit_callout", "defer_to_next_chapter", "ignore"]
Trim = Literal["none", "oldest_first", "lowest_relevance", "manual"]


class Selection(BaseModel):
    model_config = {"extra": "forbid"}
    target: str
    selected: list[str]
    basis: Basis
    severity: SeverityLevel = "low"
    omitted: list[str] = []
    rationale: str | None = None

    @model_validator(mode="after")
    def _p25(self) -> Selection:
        rationale = self.rationale
        has = bool(rationale and rationale.strip())  # F404: empty/whitespace ≠ provided
        if rationale is not None and len(rationale) > _RATIONALE_MAX_CHARS:
            raise ValueError(f"rationale exceeds {_RATIONALE_MAX_CHARS} chars")
        requires = self.severity in ("medium", "high") or self.basis == "manual_override"
        routine_low = (
            self.basis in {"arc_relevance", "volume_scope", "adjacent_to_target_chapter"}
            and self.severity == "low"
        )
        if routine_low and has:
            raise ValueError("rationale FORBIDDEN for routine+low")
        if requires and not has:
            raise ValueError("rationale REQUIRED for medium/high-severity or manual_override")
        return self


class Adjustment(BaseModel):
    model_config = {"extra": "forbid"}
    issue_id: str
    severity: SeverityLevel
    handling: Handling
    rationale: str

    @model_validator(mode="after")
    def _rationale(self) -> Adjustment:
        if len(self.rationale) > _RATIONALE_MAX_CHARS:
            raise ValueError(f"rationale exceeds {_RATIONALE_MAX_CHARS} chars")
        if not self.rationale or not self.rationale.strip():
            # F458: adjustments always require a substantive rationale
            raise ValueError("rationale REQUIRED (non-empty) for adjustments")
        return self


class Budget(BaseModel):
    model_config = {"extra": "forbid"}
    context_tokens_estimate: int
    limit: int
    trim_applied: Trim


class FactsOps(BaseModel):
    """Spec #80 T8: structured facts ops riding the settle sidecar.

    Additive key (no schema bump). P2.5 rationale rule: entries whose op
    the F16s simulate would reject (illegal transitions) require a
    non-empty ``rationale`` (enforced at G4.ss — the schema layer cannot
    see facts state).
    """

    model_config = {"extra": "forbid"}
    props: list[PropTransferEvent] = []
    counters: list[CounterEvent] = []
    identity: list[IdentityEvent] = []
    rationale: str | None = None


class DecisionsDoc(BaseModel):
    model_config = {"extra": "forbid"}
    schema_: str = Field(alias="$schema")
    skill: str
    # Optional for non-chapter skills (e.g. shenbi-genre-config config updates).
    chapter: int | None = None
    selections: list[Selection] = []
    adjustments: list[Adjustment] = []
    budget: Budget | None = None
    # Spec #80: settle dual-write — structured facts ops (optional key,
    # absent = legacy settle, compat period WARN at G4.ss).
    facts_ops: FactsOps | None = None
    produced_at: str

    @model_validator(mode="after")
    def _version(self) -> DecisionsDoc:
        if self.schema_ != DECISIONS_SCHEMA_VERSION:
            raise ValueError(f"$schema must be {DECISIONS_SCHEMA_VERSION}")
        return self


class RevisionDecisionsDoc(BaseModel):
    """Canonical schema for ``chapters/chapter-N-revision-decisions.json``.

    Separates revision-specific metadata (``severity``, ``mode``, ``status``,
    ``preservation_check``, ``acceptance``) from generic ``DecisionsDoc`` so G2,
    G4, and ``shenbi-chapter-revision/SKILL.md`` share one strict contract.
    """

    model_config = {"extra": "forbid"}
    schema_: str = Field(alias="$schema")
    skill: str
    chapter: int | None = None
    produced_at: str
    severity: SeverityLevel | None = None
    mode: str | None = None
    status: str | None = None
    selections: list[Selection] = []
    adjustments: list[Adjustment] = []
    budget: Budget | None = None
    preservation_check: dict[str, Any] | None = None
    acceptance: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_revision_fields(self) -> RevisionDecisionsDoc:
        from shenbi.contracts.enums import RevisionMode, RevisionStatus

        if self.schema_ != REVISION_DECISIONS_SCHEMA_VERSION:
            raise ValueError(f"$schema must be {REVISION_DECISIONS_SCHEMA_VERSION}")
        if self.mode is not None:
            legal_modes = {m.value for m in RevisionMode}
            if self.mode not in legal_modes:
                raise ValueError(f"mode must be one of {sorted(legal_modes)}, got {self.mode!r}")
        if self.status is not None:
            legal_statuses = set(get_args(RevisionStatus))
            if self.status not in legal_statuses:
                raise ValueError(
                    f"status must be one of {sorted(legal_statuses)}, got {self.status!r}"
                )
        return self
