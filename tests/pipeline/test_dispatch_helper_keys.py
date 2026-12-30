"""Tests for input-key form in build_skill_prompt (spec §3.4 + C1 regression guard)."""

from pathlib import Path

from shenbi.pipeline.audit_context_cache import SharedAuditContext
from shenbi.pipeline.dispatch_helper import _input_key


def test_input_key_uses_relative_path():
    """Keys must be project-relative, not basename (spec §3.4 collision bug)."""
    project = Path("/proj")
    key = _input_key(Path("/proj/truth/pending_hooks.md"), project)
    assert key == "truth/pending_hooks.md"


def test_input_key_distinguishes_same_basename_different_dirs():
    """Two files with the same basename in different dirs get distinct keys (the bug)."""
    project = Path("/proj")
    a = _input_key(Path("/proj/dir_a/hooks.md"), project)
    b = _input_key(Path("/proj/dir_b/hooks.md"), project)
    assert a != b
    assert a == "dir_a/hooks.md"
    assert b == "dir_b/hooks.md"


#: One review skill per canonical path — each declares that file under reads,
#: which is what lets its slice be injected. C28 R1 (F312) canonical paths —
#: the old truth/world_rules.md and truth/style_profile.md entries were phantoms.
DECLARING_SKILL = {
    "world/rules.md": "shenbi-review-continuity",
    "truth/character_matrix.md": "shenbi-review-pov",
    "style/style_profile.md": "shenbi-review-resonance",
    "truth/pending_hooks.md": "shenbi-review-foreshadowing",
}


def test_injection_block_pins_canonical_keys(tmp_path):
    """SharedAuditContext injection drives build_skill_prompt with the canonical keys.

    Regression guard for spec §6.1 C1 + C28 R1 (F312): an injected key must
    match the disk-read key form AND the canonical path, and only the slice the
    skill's contract declares is injected. A phantom key, a key drift or an
    undeclared injection in _INJECT_FROM_CACHE fails here.
    """
    from shenbi.pipeline.dispatch_helper import build_skill_prompt

    ctx = SharedAuditContext(
        world_rules="W", character_list="C", style_profile="S", pending_hooks="H"
    )
    seen = set()
    for key, skill in DECLARING_SKILL.items():
        _, user_prompt, _, manifest, _ = build_skill_prompt(
            skill=skill,
            project_dir=tmp_path,
            prompt="audit chapter 3",
            chapter=3,
            shared_context=ctx,
        )
        assert [e["path"] for e in manifest if e.get("source") == "cache"] == [key], key
        assert key in user_prompt, f"injection key drifted/missing: {key}"
        seen.add(key)
    assert seen == set(DECLARING_SKILL)
