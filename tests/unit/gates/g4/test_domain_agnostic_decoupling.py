"""06 ticket: domain_lexicon config consumers (voice, endings, counters, currency, marker, hook types, orgs)."""

from __future__ import annotations

import json
from pathlib import Path

from shenbi.gates.g4.chapter_drafting import (
    check_counter_reconciliation,
    ending_archetype_of,
    g4_chapter_drafting,
)
from shenbi.gates.g4.chapter_planning import (
    DEFAULT_HOOK_TYPES,
    build_payoff_axis_re,
    g4_chapter_planning,
)
from shenbi.gates.g4.cross_chapter import (
    CrossChapterContext,
    _balance_decl_re,
    _event_decl_re,
    check_cross_chapter,
    load_known_orgs,
    load_name_registry,
)
from shenbi.gates.g4.post_declarations import (
    _balance_re,
    _sentence_values_re,
    check_balance_value_drift,
    parse_ledger_current_value,
    parse_spend_events,
)
from shenbi.pipeline.audit_context_cache import build_shared_audit_context
from shenbi.pipeline.chapter_loop import DECLARED_WORDLISTS
from shenbi.text.voice_lexicon import (
    currency_unit_pattern,
    load_domain_lexicon,
    parse_currency_amount,
)


def _write_gc(project: Path, block: dict[str, object]) -> None:
    (project / "genre-config.json").write_text(
        json.dumps({"domain_lexicon": block}, ensure_ascii=False), encoding="utf-8"
    )


def test_load_domain_lexicon_reads_config_and_defaults_neutral(tmp_path: Path) -> None:
    assert load_domain_lexicon(tmp_path).voice_verbs == []
    _write_gc(tmp_path, {"voice_verbs": ["入账"], "currency_units": ["灵石"]})
    lex = load_domain_lexicon(tmp_path)
    assert lex.voice_verbs == ["入账"]
    assert lex.currency_units == ["灵石"]
    (tmp_path / "genre-config.json").write_text("{bad", encoding="utf-8")
    assert load_domain_lexicon(tmp_path).voice_verbs == []


def test_currency_unit_pattern_default_and_configured() -> None:
    default = currency_unit_pattern([])
    assert default
    configured = currency_unit_pattern(["灵石", "文"])
    assert "灵石" in configured and "文" in configured
    # 默认匹配 1-4 字通用中文单位
    import re

    for unit in ("元", "文", "铜钱", "银元", "金币", "角", "分", "厘", "毫", "毛", "圆", "吊"):
        assert re.search(r"^" + default + r"$", unit), unit
    assert re.search(r"^" + default + r"$", "青铜方钱")
    assert not re.search(r"^" + default + r"$", "青铜方钱五六七八")
    # 量度词 斤/斗/石 不属缺省货币单位；题材专名（如灵石）走 currency_units 配置
    for measure in ("斤", "斗", "石", "一石"):
        assert not re.search(r"^" + default + r"$", measure), measure


def test_post_declarations_accept_configured_currency_units() -> None:
    ledger = "| 第 1 章 | 余额一百灵石 | 未动 |"
    assert parse_ledger_current_value(ledger, ["灵石"]) == 100
    assert parse_spend_events("- 事件: 支出|四十灵石|买丹\n", ["灵石"]) == [40]
    # 默认通用中文单位同样可解析（未配置时）
    assert parse_spend_events("- 事件: 支出|四十元|买丹\n") == [40]
    fails, _ = check_balance_value_drift("袋底剩五十灵石。他收好。", 100, currency_units=["灵石"])
    assert fails


def test_default_currency_unit_rejects_non_unit_and_unitless_amounts() -> None:
    # 缺省单位只收货币单位字：真实余额 FAIL 不被同句计数吞掉，计数词不铸假 FAIL
    fails, _ = check_balance_value_drift("袋底还剩八文。五个人，三个箱子。", 103)
    assert any("章首首现余额 8" in f for f in fails), fails
    fails2, warns2 = check_balance_value_drift("桌上一共摆着三样东西。他把茶盏搁下。", 103)
    assert fails2 == [] and warns2 == []
    # 缺单位的「三百」不得被回溯读成 300 或 3
    assert parse_ledger_current_value("| 第 1 章 | 余额三百 | 未动 |") is None
    assert parse_spend_events("- 事件: 支出|三百|买丹") == []
    assert _balance_decl_re(None).search("- 余额: 三百") is None
    # 推导集只收带单位的取值
    assert _sentence_values_re(None).search("三步。十二年。五个人，三个箱子。") is None


def test_default_currency_unit_covers_jiao_fen_and_excludes_measure_words() -> None:
    # 角/分等通用货币单位在缺省路径上四项读取面都能命中
    assert parse_currency_amount("八角五分") == 85
    assert parse_currency_amount("一角五分") == 15
    assert parse_currency_amount("八块五毛") == 85
    assert parse_currency_amount("八十五分") == 85
    assert parse_currency_amount("一百零三角") == 103
    assert parse_currency_amount("四文半") == 4.5
    assert parse_currency_amount("一百灵石", ["灵石"]) == 100
    fails_ok, warns_ok = check_balance_value_drift("袋底还剩八角五分。", 85)
    assert fails_ok == [] and warns_ok == []
    fails, _ = check_balance_value_drift("袋底还剩八角五分。", 103)
    assert any("章首首现余额 85" in f for f in fails), fails
    assert _balance_re(None).search("袋底还剩八角五分。") is not None
    assert parse_ledger_current_value("| 第 1 章 | 余额一百零三角 | 未动 |") == 103
    assert parse_ledger_current_value("| 第 1 章 | 余额八十五分 | 未动 |") == 85
    assert parse_ledger_current_value("| 第 1 章 | 余额八角五分 | 未动 |") == 85
    assert parse_spend_events("- 事件: 支出|三角|买丹") == [3]
    assert parse_spend_events("- 事件: 支出|八角五分|买丹") == [85]
    assert _balance_decl_re(None).search("- 余额: 一百九十二角") is not None
    assert _event_decl_re(None).search("- 事件: 支出|三角|买丹") is not None
    # 斤/斗/石等量度词在缺省路径上不得读成金额
    assert _sentence_values_re(None).search("买来一斗米") is None
    assert _sentence_values_re(None).search("他扛起两百斤的麻袋") is None
    assert _sentence_values_re(None).search("一石米") is None
    assert _balance_re(None).search("还剩三石米") is None
    assert parse_ledger_current_value("| 第 1 章 | 余额三百斤 | 未动 |") is None
    assert parse_spend_events("- 事件: 支出|两斗|买米") == []
    assert _balance_decl_re(None).search("- 余额: 一百九十二石") is None
    assert _event_decl_re(None).search("- 事件: 支出|两斤|买米") is None


def test_default_currency_unit_rejects_homograph_time_and_fraction_readings() -> None:
    # 十 分/毫 等单字货币单位与同形常用词区分（十分钟/十分满意/十分之一/一毫不差）
    assert _sentence_values_re(None).search("他等了十分钟才敢开口") is None
    assert _sentence_values_re(None).search("十分满意") is None
    assert _sentence_values_re(None).search("十分清楚") is None
    assert _sentence_values_re(None).search("十分之一的股份") is None
    assert _sentence_values_re(None).search("百分之五十") is None
    assert _sentence_values_re(None).search("万分感谢") is None
    assert _sentence_values_re(None).search("一毫不差") is None
    assert _sentence_values_re(None).search("一厘不差") is None
    assert _balance_re(None).search("一共十分钟的脚程") is None
    assert check_balance_value_drift("一共十分钟的脚程，袋底还剩八文。", 8) == ([], [])
    assert check_balance_value_drift("袋底还剩八文，一共十分钟的路。", 8) == ([], [])
    # 货币语境下的十分/一毫仍可读
    assert _sentence_values_re(None).search("他付了十分钱。") is not None
    assert check_balance_value_drift("袋底还剩十分。", 10) == ([], [])


def test_cross_chapter_compound_amounts_parsed_consistently(tmp_path: Path) -> None:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "plans").mkdir()
    (tmp_path / "chapters" / "chapter-1.md").write_text("他推门。腊月初一。", encoding="utf-8")
    (tmp_path / "plans" / "chapter-1-plan.md").write_text("- 余额: 八角五分\n", encoding="utf-8")
    (tmp_path / "chapters" / "chapter-2.md").write_text("他出门。腊月初二。", encoding="utf-8")
    memo = tmp_path / "plans" / "chapter-2-plan.md"
    memo.write_text("- 余额: 九角\n", encoding="utf-8")
    issues = check_cross_chapter(
        tmp_path / "chapters" / "chapter-2.md",
        tmp_path / "chapters" / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=tmp_path, registry_dir=tmp_path / "truth"),
    )
    assert any(cid == "balance_jump" and "85→9" in det for cid, det in issues), issues
    memo.write_text("- 余额: 九角\n- 事件: 支出|七角六分|买丹\n", encoding="utf-8")
    issues2 = check_cross_chapter(
        tmp_path / "chapters" / "chapter-2.md",
        tmp_path / "chapters" / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=tmp_path, registry_dir=tmp_path / "truth"),
    )
    assert not any(cid == "balance_jump" for cid, _ in issues2), issues2


def test_cross_chapter_reads_currency_units_from_project_config(tmp_path: Path) -> None:
    _write_gc(tmp_path, {"currency_units": ["灵石"]})
    (tmp_path / "chapters").mkdir()
    (tmp_path / "plans").mkdir()
    (tmp_path / "chapters" / "chapter-1.md").write_text("他推门。腊月初一。", encoding="utf-8")
    (tmp_path / "plans" / "chapter-1-plan.md").write_text(
        "- 余额: 一百四十灵石\n", encoding="utf-8"
    )
    (tmp_path / "chapters" / "chapter-2.md").write_text("他出门。腊月初二。", encoding="utf-8")
    memo = tmp_path / "plans" / "chapter-2-plan.md"
    memo.write_text(
        "- 余额: 一百灵石\n- 事件: 支出|四十灵石|买丹\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        tmp_path / "chapters" / "chapter-2.md",
        tmp_path / "chapters" / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=tmp_path, registry_dir=tmp_path / "truth"),
    )
    assert not any(cid == "balance_jump" for cid, _ in issues), issues


def test_build_payoff_axis_re_configured_and_generic() -> None:
    configured = build_payoff_axis_re(["进度", "名声"])
    assert configured.search("类型｜轴(进度)｜中兑现")
    assert not configured.search("类型｜轴(债)｜中兑现")
    generic = build_payoff_axis_re(None)
    assert generic.search("类型｜轴(任意轴)｜小兑现")
    assert not generic.search("类型｜轴()｜小兑现")


def _plan_project(tmp_path: Path, plan_text: str, pacing: dict[str, object] | None = None) -> Path:
    (tmp_path / "plans").mkdir(parents=True, exist_ok=True)
    (tmp_path / "plans" / "chapter-1-plan.md").write_text(plan_text, encoding="utf-8")
    gc: dict[str, object] = {}
    if pacing is not None:
        gc["pacing"] = pacing
    (tmp_path / "genre-config.json").write_text(
        json.dumps(gc, ensure_ascii=False), encoding="utf-8"
    )
    return tmp_path


def _plan_mf(tmp_path: Path) -> list[str]:
    out = g4_chapter_planning(
        [str(tmp_path / "plans" / "chapter-1-plan.md")],
        rd=str(tmp_path),
        project_dir=str(tmp_path),
    )
    return json.loads(out).get("must_fix", [])


def test_planning_payoff_axes_override(tmp_path: Path) -> None:
    plan = "plan_format: v3\n**payoff 拍**: 类型｜轴(债)｜中兑现\n"
    d = _plan_project(tmp_path / "a", plan, {"payoff_axes": ["进度"]})
    assert any("payoff_axis" in m for m in _plan_mf(d))
    d2 = _plan_project(tmp_path / "b", plan, {"payoff_axes": ["债"]})
    assert not any("payoff_axis" in m for m in _plan_mf(d2))
    d3 = _plan_project(tmp_path / "c", plan)
    assert not any("payoff_axis" in m for m in _plan_mf(d3))


def test_hook_types_default_matches_chapter_loop_and_override(tmp_path: Path) -> None:
    assert set(DEFAULT_HOOK_TYPES) == set(DECLARED_WORDLISTS["章尾钩型"])
    plan = "plan_format: v4\n章尾钩型: 自定义钩\n"
    d = _plan_project(tmp_path / "a", plan)
    assert any("hook_type_wordlist" in m for m in _plan_mf(d))
    d2 = _plan_project(tmp_path / "b", plan, {"hook_types": ["自定义钩"]})
    assert not any("hook_type_wordlist" in m for m in _plan_mf(d2))
    d3 = _plan_project(tmp_path / "c", "plan_format: v4\n章尾钩型: 账目钩\n")
    assert not any("hook_type_wordlist" in m for m in _plan_mf(d3))


def test_ending_archetype_custom_rule_prepended_and_default_renamed() -> None:
    text = "他把账翻开。工钱 87 文，还剩 103 文。他把两笔都记下。\n"
    assert ending_archetype_of(text) == "数字收束"
    rules = [{"name": "自定义收束", "pattern": r"103\s*文"}]
    assert ending_archetype_of(text, rules) == "自定义收束"


def test_audit_context_cache_uses_configured_ending_archetypes(tmp_path: Path) -> None:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-1.md").write_text(
        "他把账翻开。工钱 87 文，还剩 103 文。\n", encoding="utf-8"
    )
    _write_gc(tmp_path, {"ending_archetypes": [{"name": "自定义收束", "pattern": r"103\s*文"}]})
    ctx = build_shared_audit_context(tmp_path, 1)
    assert any("自定义收束" in row for row in ctx.ending_history)


def test_counter_reconciliation_configured_anchors_only(tmp_path: Path) -> None:
    prose = "《鉴录》上五个名字排开。\n"
    memo = "- 计数: 鉴录名数 4+0\n"
    counters = {"鉴录名数": {"value": 4}}
    assert check_counter_reconciliation(prose, memo, counters) == []
    _write_gc(
        tmp_path,
        {
            "counter_anchors": [
                {"counter": "鉴录名数", "family": ["名字"], "anchors": ["《鉴录》", "鉴录"]}
            ]
        },
    )
    lex = load_domain_lexicon(tmp_path)
    issues = check_counter_reconciliation(
        prose, memo, counters, counter_anchors=lex.counter_anchors
    )
    assert any("prose_mismatch" in i for i in issues)


def test_gate_counters_wiring_reads_domain_lexicon(tmp_path: Path) -> None:
    (tmp_path / "plans").mkdir()
    (tmp_path / "chapters").mkdir()
    (tmp_path / "truth" / "facts").mkdir(parents=True)
    (tmp_path / "truth" / "facts" / "counters.json").write_text(
        json.dumps(
            {
                "$schema": "shenbi-facts-v1",
                "dim": "counters",
                "facts": {"鉴录名数": {"name": "鉴录名数", "value": 4, "history": []}},
                "ops_log": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (tmp_path / "plans" / "chapter-1-plan.md").write_text(
        "- 计数: 鉴录名数 4+0\n", encoding="utf-8"
    )
    ch = tmp_path / "chapters" / "chapter-1.md"
    ch.write_text("《鉴录》上五个名字排开。他合上册子。\n", encoding="utf-8")

    def _run() -> list[str]:
        out = g4_chapter_drafting(
            [str(ch)], rd=str(tmp_path), project_dir=str(tmp_path), repo_root=None
        )
        return json.loads(out).get("must_fix", [])

    assert not any("cd.counter.prose_mismatch" in m for m in _run())
    _write_gc(
        tmp_path,
        {
            "counter_anchors": [
                {"counter": "鉴录名数", "family": ["名字"], "anchors": ["《鉴录》", "鉴录"]}
            ]
        },
    )
    assert any("cd.counter.prose_mismatch" in m for m in _run())


def test_gate_voice_density_wiring_reads_domain_lexicon(tmp_path: Path) -> None:
    (tmp_path / "plans").mkdir()
    (tmp_path / "chapters").mkdir()
    (tmp_path / "plans" / "chapter-1-plan.md").write_text(
        "plan_format: v2\n声口要求: 短句\n", encoding="utf-8"
    )
    ch = tmp_path / "chapters" / "chapter-1.md"
    ch.write_text("他入账了。然后推门出去。\n", encoding="utf-8")

    def _mf() -> list[str]:
        out = g4_chapter_drafting(
            [str(ch)], rd=str(tmp_path), project_dir=str(tmp_path), repo_root=None
        )
        return json.loads(out).get("must_fix", [])

    assert any("G4.cd.voice_density:" in m for m in _mf())
    _write_gc(tmp_path, {"voice_verbs": ["入账"]})
    assert not any("G4.cd.voice_density:" in m for m in _mf())


def test_known_orgs_merges_card_and_domain_lexicon_no_bootstrap(tmp_path: Path) -> None:
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "a.md").write_text("---\nname: 甲\n机构: 渡鸦局\n---\n", encoding="utf-8")
    assert load_known_orgs(major, tmp_path) == {"渡鸦局"}
    _write_gc(tmp_path, {"known_orgs": ["云纹阁"]})
    assert load_known_orgs(major, tmp_path) == {"渡鸦局", "云纹阁"}
    assert load_name_registry(None) == ((), ())
