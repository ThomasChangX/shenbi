"""spec #92 T4: pre-push hook is a constructive subset of just check faces.

Asserts: (1) hook invokes the just sub-recipes (not hand-copied tool lines),
(2) no copy of the retired --cov-fail-under flag anywhere in the hook,
(3) the documented exception faces appear in the hook and are absent from
justfile, (4) both entry points run the generated-artifact hooks in --check
mode only, with the same commands.
"""

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
HOOK = (REPO / "tools" / "pre-push-check.sh").read_text(encoding="utf-8")
JUST = (REPO / "justfile").read_text(encoding="utf-8")
PRE_COMMIT = (REPO / ".pre-commit-config.yaml").read_text(encoding="utf-8")

CODEGEN_CHECK_COMMANDS = (
    "uv run shenbi-sync-contracts --check",
    "uv run python tools/generate_autocheck_docs.py --check",
)


def test_hook_calls_just_recipes() -> None:
    for recipe in ("lint", "type", "test-ci"):
        assert re.search(rf"^\s*just {recipe}\s*$", HOOK, re.M), f"hook missing call: just {recipe}"


def test_hook_has_no_copied_threshold_flag() -> None:
    assert "--cov-fail-under" not in HOOK


def test_hook_has_no_hand_copied_tool_lines() -> None:
    """Constructive subset means the just recipes own the command lines —
    hand-copied lint/mypy/pytest invocations in the hook are the anti-pattern
    this task deletes (flag-set difference empty, spec §2.4).
    """
    assert not re.search(
        r"uv run (python tools/lint_|python tools/check_|mypy|basedpyright|pytest)", HOOK
    )


def test_exception_faces_are_hook_only() -> None:
    # "mkdocs build --strict" (not bare "mkdocs" — justfile's docs: serve
    # recipe legitimately contains that word)
    for face in ("pip-audit", "mkdocs build --strict", "dead code check"):
        assert face in HOOK
        assert face not in JUST, f"{face} leaked into justfile"
    # pip-audit/mkdocs/dead-code are hook(+CI security.yml)-only by design (spec exception table)


def test_justfile_has_sub_recipes() -> None:
    for recipe in ("^lint:", "^type:", "^test-ci:"):
        assert re.search(recipe, JUST, re.M), f"justfile missing recipe {recipe!r}"


def test_pre_push_codegen_hooks_run_check_mode_only() -> None:
    assert "git diff --exit-code" not in HOOK
    for command in CODEGEN_CHECK_COMMANDS:
        assert command in HOOK
    assert "uv run shenbi-sync-contracts >/dev/null" not in HOOK
    assert "uv run python tools/generate_autocheck_docs.py >/dev/null" not in HOOK


def test_precommit_codegen_hooks_run_check_mode_only() -> None:
    config = yaml.safe_load(PRE_COMMIT)
    local = next(repo for repo in config["repos"] if repo["repo"] == "local")
    hooks = {hook["id"]: hook for hook in local["hooks"]}

    assert hooks["contract-sync-idempotency"]["entry"] == CODEGEN_CHECK_COMMANDS[0]
    assert hooks["autocheck-docs-idempotency"]["entry"] == CODEGEN_CHECK_COMMANDS[1]
    assert "git diff --exit-code" not in PRE_COMMIT
