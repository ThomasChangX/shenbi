from __future__ import annotations

from shenbi.contracts.ownership import (
    FileChange,
    check_write_ownership,
    get_ownership,
)


def test_genre_config_has_thirteen_write_keys() -> None:
    own = get_ownership("shenbi-genre-config", "genre-config.json")
    assert own is not None
    assert own.level == "field"
    assert own.write_keys == {
        "approval",
        "audit_dimensions",
        "chapter_types",
        "chapter_word",
        "custom_rules",
        "domain_lexicon",  # 06: optional domain lexicon block
        "fatigue_words",
        "pacing",
        "primary_platform",  # spec #72: optional platform key
        "market_params",  # spec #73: optional market-parameter block
        "trope_inventory",
        "updated",
        "version",
    }


def test_genre_field_level_allows_declared_key() -> None:
    ch = FileChange(relpath="genre-config.json", status="modified", changed_top_keys=("version",))
    assert check_write_ownership("shenbi-genre-config", ch) == []


def test_genre_field_level_rejects_undeclared_key() -> None:
    ch = FileChange(relpath="genre-config.json", status="modified", changed_top_keys=("title",))
    v = check_write_ownership("shenbi-genre-config", ch)
    assert any("title" in i for i in v)


def test_state_settling_record_field_rejects_new_record() -> None:
    """The surviving record_field row rejects creation — contrast to the
    row-less lifecycle fallthrough above (spec #59 T3).
    """
    ch = FileChange(
        relpath="truth/pending_hooks.md",
        status="modified",
        new_record_ids=("hook-new",),
    )
    v = check_write_ownership("shenbi-state-settling", ch)
    assert any("新增" in i for i in v)


def test_pending_hooks_rows_follow_skill_contracts() -> None:
    """pending_hooks 两条 record_field 行 write_keys 与技能契约对齐（评审 F4）。

    resolve 行含 last_reinforced：resolve SKILL.md 详情增量条款明文
    「lifecycle_state / last_reinforced 单独成 bullet 即可」，模板示范两 bullet
    同发；settling 行钉住既有矩阵口径（last_reinforced/subtlety/证据/notes）。
    """
    resolve = get_ownership("shenbi-foreshadowing-resolve", "truth/pending_hooks.md")
    settling = get_ownership("shenbi-state-settling", "truth/pending_hooks.md")
    assert resolve is not None
    assert settling is not None
    assert resolve.write_keys == {"state", "last_reinforced", "证据", "notes"}
    assert settling.write_keys == {"last_reinforced", "subtlety", "证据", "notes"}


def test_lifecycle_has_no_ownership_row_falls_to_file_level() -> None:
    """Spec #59 T3 (plan r2 I1): lifecycle creates AND updates records every
    chapter, which no single FileOwnership level expresses — no row means the
    file-level declared-writes check in write_audit governs (ownership.py:110).
    """
    from shenbi.contracts.ownership import get_ownership

    assert get_ownership("shenbi-foreshadowing-lifecycle", "truth/pending_hooks.md") is None
    ch = FileChange(
        relpath="truth/pending_hooks.md",
        status="modified",
        modified_record_keys=(("hook-ch1-001", frozenset({"state"})),),
        new_record_ids=("hook-new",),
    )
    assert check_write_ownership("shenbi-foreshadowing-lifecycle", ch) == []


def test_no_ownership_entry_returns_empty() -> None:
    """无 OWNERSHIP 条目 → 由 write_audit 做 file-level 声明写入检查。"""
    ch = FileChange(relpath="chapters/chapter-5.md", status="added")
    assert check_write_ownership("shenbi-chapter-drafting", ch) == []
