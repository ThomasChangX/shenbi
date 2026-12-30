"""Spec #121 T2: staging-bearing checkpoint sites must raise through the helper.

A checkpoint raised over staged products must be paired with
``_mark_staged_for_checkpoint`` — otherwise an exit cleanup (the atexit hook a
process registers when it runs a chapter's step 0) wipes the staged products
before the review approve can commit them (C30 R1, F318). spec #121 found two
re-dispatch sites in cli.py that raised without marking. This lint makes the
pairing structural: inside ``src/shenbi``, a ``set_checkpoint(...)`` call whose
checkpoint type is staging-bearing — ``CheckpointType.STATE_SETTLE`` /
``CHAPTER_MEMO``, any member outside the explicit non-staging allowlist, or a
non-literal argument — must sit inside the body of the single helper
``shenbi.pipeline.chapter_loop._raise_staging_checkpoint``. A reference to
``set_checkpoint`` as a value (an alias, a ``partial``, a callback argument, an
attribute read) is red as well: the call site it hides could never be
classified.

Fail-closed on purpose: a new CheckpointType member is red until it is
classified into NON_STAGING_TYPES, and a scan root that does not exist raises
instead of returning an empty (pass-reading) result. Out of reach and
registered in the spec #121 risk list: a direct assignment to
``state.pending_checkpoint`` and a string lookup such as
``getattr(machine, "set_checkpoint")``.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import TypeGuard

from shenbi.pipeline.state import CheckpointType

REPO_ROOT = Path(__file__).resolve().parents[1]

DOMAIN: list[Path] = [REPO_ROOT / "src/shenbi"]
CHECKPOINT_CALL = "set_checkpoint"
ENUM_NAME = "CheckpointType"
#: set_checkpoint(state, checkpoint_type, ...) — the type is the 2nd positional.
CHECKPOINT_TYPE_INDEX = 1
STAGING_TYPES = frozenset({"STATE_SETTLE", "CHAPTER_MEMO"})
NON_STAGING_TYPES = frozenset(
    {"NONE", "GENESIS_COMPLETE", "ESCALATION", "PER_CHAPTER", "VOLUME_BOUNDARY", "BOOK_CLOSURE"}
)
HELPER_MODULE = "shenbi.pipeline.chapter_loop"
HELPER_NAME = "_raise_staging_checkpoint"
HELPER_FILE = REPO_ROOT / "src/shenbi/pipeline/chapter_loop.py"
MARK_CALL = "_mark_staged_for_checkpoint"


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _checkpoint_arg(call: ast.Call) -> ast.AST | None:
    if len(call.args) > CHECKPOINT_TYPE_INDEX:
        return call.args[CHECKPOINT_TYPE_INDEX]
    for kw in call.keywords:
        if kw.arg == "checkpoint_type":
            return kw.value
    return None


def _member_name(node: ast.AST) -> str | None:
    """``CheckpointType.<MEMBER>`` attribute expression -> MEMBER, else None."""
    if not isinstance(node, ast.Attribute):
        return None
    if isinstance(node.value, ast.Name) and node.value.id == ENUM_NAME:
        return node.attr
    return None


def _is_helper_def(node: ast.AST) -> TypeGuard[ast.FunctionDef]:
    """The sanctioned helper: right name, raising and marking as direct body statements.

    A mark living under an ``if`` (a future on/off switch) disqualifies the
    helper, which turns its own raise red.
    """
    if not isinstance(node, ast.FunctionDef) or node.name != HELPER_NAME:
        return False
    direct_calls = [
        _call_name(stmt.value)
        for stmt in node.body
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
    ]
    return CHECKPOINT_CALL in direct_calls and MARK_CALL in direct_calls


def _inside_helper(node: ast.Call, helpers: list[ast.FunctionDef]) -> bool:
    return any(
        h.end_lineno is not None
        and h.lineno <= node.lineno
        and node.end_lineno is not None
        and node.end_lineno <= h.end_lineno
        for h in helpers
    )


def _is_value_reference(node: ast.AST, call_funcs: set[int]) -> TypeGuard[ast.Name | ast.Attribute]:
    """``set_checkpoint`` loaded as a value, i.e. anything but the callee of a call."""
    if isinstance(node, ast.Attribute):
        return node.attr == CHECKPOINT_CALL and id(node) not in call_funcs
    return (
        isinstance(node, ast.Name)
        and node.id == CHECKPOINT_CALL
        and isinstance(node.ctx, ast.Load)
        and id(node) not in call_funcs
    )


def _bare_call_reason(node: ast.Call) -> str | None:
    """Why this set_checkpoint call must go through the helper; None if it need not."""
    arg = _checkpoint_arg(node)
    member = _member_name(arg) if arg is not None else None
    if member is not None and member in NON_STAGING_TYPES:
        return None
    if arg is None:
        return "checkpoint type argument not found"
    if member is not None:
        return f"`{ENUM_NAME}.{member}`"
    return "non-literal checkpoint type (presumed staging-bearing)"


def _helper_shape_violations(
    found: list[ast.FunctionDef], exempted: int, path: str, helper_module: bool
) -> list[str]:
    if not helper_module:
        return []
    if len(found) != 1:
        return [f"{path}: expected exactly one `{HELPER_NAME}` definition, found {len(found)}"]
    if exempted != 1:
        return [
            f"{path}:{found[0].lineno}: helper must raise exactly one checkpoint, found {exempted}"
        ]
    return []


def scan_file(text: str, path: str, *, helper_module: bool = False) -> list[str]:
    """Return violation strings for one Python source file.

    *helper_module* marks the one file allowed to DEFINE the helper; anywhere
    else a def with the helper name is a violation (no second implementation).
    """
    violations: list[str] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [f"{path}: unparseable (reported, scan fails closed)"]
    found = [n for n in ast.walk(tree) if _is_helper_def(n)]
    helpers = found if helper_module else []
    if found and not helper_module:
        violations.append(
            f"{path}:{found[0].lineno}: helper `{HELPER_NAME}` must live only in {HELPER_MODULE}"
        )
    call_funcs = {id(call.func) for call in ast.walk(tree) if isinstance(call, ast.Call)}
    exempted = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            violations.extend(
                f"{path}:{node.lineno}: alias import of `{CHECKPOINT_CALL}` "
                "hides call sites from this lint"
                for alias in node.names
                if alias.name == CHECKPOINT_CALL and alias.asname
            )
        elif _is_value_reference(node, call_funcs):
            violations.append(
                f"{path}:{node.lineno}: `{CHECKPOINT_CALL}` referenced as a value "
                "(alias / partial / callback / attribute read) — hides the call site "
                f"from this lint; raise through {HELPER_MODULE}.{HELPER_NAME}"
            )
        elif isinstance(node, ast.Call) and _call_name(node) == CHECKPOINT_CALL:
            if _inside_helper(node, helpers):
                exempted += 1
                continue
            reason = _bare_call_reason(node)
            if reason is not None:
                violations.append(
                    f"{path}:{node.lineno}: bare `{CHECKPOINT_CALL}` for {reason} — "
                    f"raise through {HELPER_MODULE}.{HELPER_NAME}"
                )
    violations.extend(_helper_shape_violations(found, exempted, path, helper_module))
    return violations


def scan(roots: list[Path] | None = None) -> list[str]:
    """Scan ``src/shenbi`` (or the given roots) and return every violation.

    A root that does not exist raises ``FileNotFoundError``: an empty scan would
    read as a pass.
    """
    targets = roots if roots is not None else DOMAIN
    violations: list[str] = []
    for root in targets:
        if not root.exists():
            raise FileNotFoundError(f"lint root does not exist: {root}")
        files = sorted(root.rglob("*.py")) if root.is_dir() else [root]
        for py in files:
            violations.extend(
                scan_file(
                    py.read_text(encoding="utf-8"),
                    str(py),
                    helper_module=py.resolve() == HELPER_FILE,
                )
            )
    return violations


def enum_partition_problems() -> list[str]:
    """The allowlist plus the staging pair must cover CheckpointType exactly."""
    members = {m.name for m in CheckpointType}
    classified = set(NON_STAGING_TYPES | STAGING_TYPES)
    if members == classified:
        return []
    return [
        "CheckpointType partition drifted: "
        f"unclassified={sorted(members - classified)} stale={sorted(classified - members)}"
    ]


def main(argv: list[str] | None = None) -> int:
    """Print every violation; exit 1 if any found."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(list(argv) if argv is not None else None)
    violations = enum_partition_problems() + scan()
    for v in violations:
        print(v)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
