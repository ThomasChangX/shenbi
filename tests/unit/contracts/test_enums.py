from __future__ import annotations

from typing import get_args

from shenbi.contracts.enums import ALL_ENUMS, ActorRole, CPZone, Severity, Verdict


def test_severity_members() -> None:
    assert set(get_args(Severity)) == {"BLOCKING", "CRITICAL", "MINOR"}


def test_severity_level_members() -> None:
    from shenbi.contracts.enums import SeverityLevel

    assert set(get_args(SeverityLevel)) == {"low", "medium", "high"}


def test_verdict_members() -> None:
    assert set(get_args(Verdict)) == {"通过", "有瑕疵", "不通过"}


def test_cpzone_members() -> None:
    assert set(get_args(CPZone)) == {"GREEN", "ORANGE", "RED"}


def test_actor_role_members() -> None:
    assert set(get_args(ActorRole)) == {"GENERATOR", "SCORER", "GATE", "SKILL", "HUMAN", "SYSTEM"}


def test_all_enums_complete() -> None:
    assert set(ALL_ENUMS.keys()) == {
        "Severity",
        "SeverityLevel",
        "Verdict",
        "CPZone",
        "ActorRole",
        "TriggerFailureStage",
        "ScoredBy",
        "ResonanceVerdict",
        "RevisionSeverity",
        "ArcPayoffVerdict",
        "BridgeStatus",
        "RuleEnforcement",
        "PlatformName",
        "FloorSource",
        "RevisionMode",
        "RevisionStatus",
        "ApprovalDecision",
        "NovelStatus",
        "WriteMode",
        "FailureClass",  # C33 (spec #47 R1): dispatch 失败分类域
        "ResonancePolicyMode",  # spec #106 T1: resonance floor lifecycle modes
        "RedispatchDeferredReason",  # spec #125: re-dispatch queue entry annotation
    }


def test_scored_by_members() -> None:
    from shenbi.contracts.enums import ScoredBy

    assert set(get_args(ScoredBy)) == {"file", "interactive", "subagent"}
