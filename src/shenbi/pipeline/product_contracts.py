"""Product-contract checks for pipeline output artifacts (z11 SDD #20 R3).

Pure, read-only, idempotent: returns a list of violation descriptions.
Wired into chapter completion (chapter_loop._complete_chapter) FAIL-CLOSED;
the fix bodies for F640/F302 live in specs #27/#36 — this module only detects.
"""

import json
from pathlib import Path

from structlog import get_logger

log = get_logger(__name__)

_SCORER_SHELL_KEYS = {"current_scorer_agent", "scoring_history"}


def _ledger_has_content(ledger: Path) -> bool:
    """Whether the token ledger holds a non-whitespace character.

    The test is the old ``read_text().strip()`` one, but the file is read one
    character at a time and abandoned at the first non-whitespace character:
    however long a filled ledger is, this costs one character — the token
    summary that follows this check still parses the whole ledger. Only an
    empty or all-whitespace ledger is read to its end.

    Decode boundary: text is decoded one buffered block at a time
    (``io.DEFAULT_BUFFER_SIZE`` bytes per read), and the whole block is
    decoded before its first character is returned. An invalid byte in a
    block that gets read raises as it did from ``read_text`` — even one after
    the first non-whitespace character. An invalid byte beyond the block that
    holds the first non-whitespace character is never read here and does not
    raise from this function; the whole-ledger parse that follows still
    raises on it.
    """
    with ledger.open("r", encoding="utf-8") as handle:
        while char := handle.read(1):
            if not char.isspace():
                return True
    return False


def check_product_contracts(project_dir: Path) -> list[str]:
    """Detect product-contract violations (z11 F1309/F1313).

    - progress.json that carries only scorer fields = scorer-only shell (F1309)
    - missing/empty cost/token-ledger.jsonl (F1313); only checked once the
      project actually writes progress.json (bookkeeping started).
    """
    violations: list[str] = []
    progress = project_dir / "progress.json"
    if progress.exists():
        try:
            data = json.loads(progress.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            violations.append("progress.json: unreadable or invalid JSON")
        else:
            if isinstance(data, dict) and set(data.keys()) <= _SCORER_SHELL_KEYS:
                violations.append("progress.json: scorer-only shell, no progress fields (F1309)")
        ledger = project_dir / "cost" / "token-ledger.jsonl"
        try:
            ledger_empty = not _ledger_has_content(ledger)
        except OSError:
            ledger_empty = True
        if ledger_empty:
            violations.append("cost/token-ledger.jsonl missing or empty (F1313)")
    if violations:
        log.warning(
            "product_contract_violations", project_dir=str(project_dir), violations=violations
        )
    return violations
