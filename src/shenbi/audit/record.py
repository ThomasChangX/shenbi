"""审计结果记录 seam（spec 支柱四 Tier B）。

诚实分层：自包含 write-audit.jsonl 账本（round_dir 内，append-only）始终写入，
是 Tier B 审计结果的真理之源。Tier A trace.jsonl（TraceWriter）已落地时，GATE_FAIL /
AUDIT_PASS 事件经 try-import seam 追加到 trace；trace 不可用或签名失败时回退账本 +
structlog，绝不静默丢弃审计结果。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from shenbi.audit._shared import AuditResult

from shenbi.logging import get_logger

log = get_logger(__name__)


def record_audit_outcome(round_dir: Path, skill: str, result: AuditResult) -> bool:
    """记录审计结果。返回 True=通过（无 violations/drift），False=无法 ship。

    violations 或 drift 非空 → 写 GATE_FAIL 记录并返回 False。
    """
    blocked = bool(result.violations) or bool(result.drift)
    record: dict[str, object] = {
        "skill": skill,
        "blocked": blocked,
        "violations": list(result.violations),
        "drift": list(result.drift),
        "checked_files": list(result.checked_files),
    }
    from shenbi.append_helper import append_jsonl

    ledger = Path(round_dir) / "write-audit.jsonl"
    # spec #37 F534: fsync + timestamp + directory lock via the shared
    # append helper (the old bare open("a") had none of the three).
    append_jsonl(ledger, record)
    # trace seam：Tier A（trace/）落地时生效；不在/签名失败时回退账本 + log
    try:
        from shenbi.trace.writer import TraceWriter

        # TraceWriter.append serializes itself via trace_lock (spec #37
        # F531) — wrapping another trace_lock here would self-deadlock
        # (flock is not reentrant across fds).
        TraceWriter(round_dir).append(
            actor="write-audit",
            actor_role="GATE",
            action="GATE_FAIL" if blocked else "AUDIT_PASS",
            target="write-audit",
            skill=skill,
            payload=record,
        )
    except (OSError, ValueError, TypeError):
        log.warning("audit_recorded_ledger_only", skill=skill, blocked=blocked, exc_info=True)
    if blocked:
        log.error(
            "write_audit_gate_fail",
            skill=skill,
            violations=list(result.violations),
            drift=list(result.drift),
        )
    return not blocked


def record_audit_skipped(round_dir: Path, skill: str, exc: BaseException) -> bool:
    """记录「审计已跳过」（spec #94 T5）。返回 True=标记至少落了一处，False=没落下去。

    审计基础设施自身出错时，生产包装放行这次派发（不崩），但它没有审计结论。
    除错误日志外，这里在账本留一行 ``audit_skipped`` 记录、在 trace 留一条
    ``AUDIT_SKIPPED`` 事件：事后能查出哪些派发其实没被审计。记录故意不带
    ``blocked``——没有结论，不冒充通过，也不冒充拦截。

    本函数绝不抛出（调用点在放行的 except 分支里，不能反过来吞掉派发结果）：
    账本和 trace 各自尽力写，哪处写不进去就打日志；两处都失败返回 False。
    """
    record: dict[str, object] = {
        "skill": skill,
        "audit_skipped": True,
        "exc_type": type(exc).__name__,
        "exc_msg": str(exc),
    }
    ledger = Path(round_dir) / "write-audit.jsonl"
    ledger_ok = False
    try:
        from shenbi.append_helper import append_jsonl

        append_jsonl(ledger, record)
        ledger_ok = True
    except Exception:
        log.error("write_audit_skip_marker_failed", skill=skill, sink="ledger", exc_info=True)
    trace_ok = False
    try:
        from shenbi.trace.writer import TraceWriter

        TraceWriter(Path(round_dir)).append(
            actor="write-audit",
            actor_role="GATE",
            action="AUDIT_SKIPPED",
            target="write-audit",
            skill=skill,
            payload=record,
        )
        trace_ok = True
    except Exception:
        if ledger_ok:
            log.warning("audit_recorded_ledger_only", skill=skill, blocked=None, exc_info=True)
        else:
            log.error("write_audit_skip_marker_failed", skill=skill, sink="trace", exc_info=True)
    return ledger_ok or trace_ok
