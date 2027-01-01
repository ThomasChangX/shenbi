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
    currency_amount_canonical,
    currency_amount_canonical_with_level,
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
    # 角/分等通用货币单位在缺省路径上四项读取面都能命中；
    # 十进制层级折算到元（评审 F1：0.85/10.3/0.3 元标值），非十进制保面值
    assert parse_currency_amount("八角五分") == 0.85
    assert parse_currency_amount("一角五分") == 0.15
    assert parse_currency_amount("八块五毛") == 8.5
    assert parse_currency_amount("八十五分") == 0.85
    assert parse_currency_amount("一百零三角") == 10.3
    assert parse_currency_amount("四文半") == 4.5
    assert parse_currency_amount("一百灵石", ["灵石"]) == 100
    # W2：等值两写读同一标（八角五分 == 八十五分 == 0.85，无浮点尾差）
    assert parse_currency_amount("八角五分") == parse_currency_amount("八十五分")
    fails_ok, warns_ok = check_balance_value_drift("袋底还剩八角五分。", 0.85)
    assert fails_ok == [] and warns_ok == []
    fails, _ = check_balance_value_drift("袋底还剩九角。", 0.85)
    assert any("章首首现余额 0.9" in f for f in fails), fails  # 真漂移 0.9 ≠ 0.85 元
    assert _balance_re(None).search("袋底还剩八角五分。") is not None
    assert parse_ledger_current_value("| 第 1 章 | 余额一百零三角 | 未动 |") == 10.3
    assert parse_ledger_current_value("| 第 1 章 | 余额八十五分 | 未动 |") == 0.85
    assert parse_ledger_current_value("| 第 1 章 | 余额八角五分 | 未动 |") == 0.85
    assert parse_spend_events("- 事件: 支出|三角|买丹") == [0.3]
    assert parse_spend_events("- 事件: 支出|八角五分|买丹") == [0.85]
    assert _balance_decl_re(None).search("- 余额: 一百九十二角") is not None
    assert _event_decl_re(None).search("- 事件: 支出|三角|买丹") is not None
    # F1：正文「袋底还剩十分。」(0.1 元) vs 账本「余额一角」(0.1 元)——
    # 同一笔跨量纲等值两写不报 FAIL（正文/账本/直读三方同值）
    assert parse_currency_amount("十分") == parse_currency_amount("一角") == 0.1
    ledger_jiao = parse_ledger_current_value("| 第 1 章 | 余额一角 | 未动 |")
    assert ledger_jiao == 0.1
    assert check_balance_value_drift("袋底还剩十分。", ledger_jiao) == ([], [])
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
    # 货币语境下的十分/一毫仍可读（十分 = 0.1 元，与账本 0.1 同标）
    assert _sentence_values_re(None).search("他付了十分钱。") is not None
    assert check_balance_value_drift("袋底还剩十分。", 0.1) == ([], [])


def test_liang_numeral_head_and_weight_unit_readings() -> None:
    # 「两」作数词（=2）只出现在数词 token 首位（两百文/两千五百元/两角五分）；
    # 跟在数位字之后的「两」必是货币/重量单位（三两/十两白银/二十三两银）——
    # 同一笔金额不得因后接单位字不同读出两个值
    assert parse_currency_amount("三两") == 3
    assert parse_currency_amount("三两银") == 3
    assert parse_currency_amount("三两银子") == 3
    assert parse_currency_amount("十两白银") == 10
    assert parse_currency_amount("八两碎银") == 8
    assert parse_currency_amount("二十三两银") == 23
    assert parse_currency_amount("一百两银") == 100
    assert parse_currency_amount("两百文") == 200
    assert parse_currency_amount("两千五百元") == 2500
    assert parse_currency_amount("两角五分") == 0.25  # 十进制折算到元（评审 F1）
    # 链接位的「两」仍是合法数字（八块两毛/三角两分）
    assert parse_currency_amount("八块两毛") == 8.2
    # 数位字连写不再静默覆盖前一位（两三文读不出单值）
    assert parse_currency_amount("两三文") is None


def test_liang_balance_anchor_and_ledger_consistency() -> None:
    # 正文侧与账本侧对同一笔「三两银子」读同一个值，余额锚门不再报假 FAIL
    assert check_balance_value_drift("袋底还剩三两银子。", 3) == ([], [])
    assert parse_spend_events("- 事件: 支出|三两银|买布") == [3]
    assert parse_ledger_current_value("| 第 1 章 | 余额三两银 | 未动 |") == 3
    assert parse_ledger_current_value("| 第 1 章 | 余额二十三两银 | 未动 |") == 23


def test_configured_decimal_units_share_compound_chain() -> None:
    # 配置了十进制单位（元/角/分）时与缺省路径共用同套降序复合链与合并计算
    # （值统一折算到元，评审 F1）；非十进制专名（灵石）仍单单位精确匹配
    cfg = ["元", "角", "分"]
    assert parse_currency_amount("八角五分", cfg) == 0.85
    assert parse_currency_amount("八角五分") == 0.85  # 配置路径与缺省路径同值
    m = _balance_re(cfg).search("袋底还剩八角五分。")
    assert m is not None and m.group("amount") == "八角五分"
    assert parse_ledger_current_value("| 第 1 章 | 余额八角五分 | 未动 |", cfg) == 0.85
    assert parse_spend_events("- 事件: 支出|八角五分|买丹", cfg) == [0.85]
    assert check_balance_value_drift("袋底还剩八角五分。", 0.85, currency_units=cfg) == ([], [])
    assert parse_currency_amount("一百灵石", ["灵石"]) == 100
    assert parse_currency_amount("八角五分", ["灵石"]) is None


def test_fen_homograph_guard_blocks_time_and_degree_reads() -> None:
    # 「分」守卫两档（评审 F3；第 6 轮 F1 收口）：散文扫描档拦截 N分+普通字、
    # 整族时钟分钟读法 [二三四五六七八九两]十分 与 百/千分族；直读/结构化档
    # 放行全部 N十分 合法分位金额；散文面唯一豁免出口是显式货币字跟随
    for probe in (
        "他挑了七分熟的牛排",
        "九分满意",
        "五分甜",
        "三分天真",
        "一分耕耘",
        "八分醉",
        "他心里有七分把握",
        "还剩三十分",
        "还剩二十分",
        "还剩五十分",
        "还剩两十分",
        "百分之五十",
        "万分之一",
        # 第 6 轮 F1：60-99 分族与 百/千分族在散文面一律不读成金额
        "时间还剩六十分。",
        "他考了八十分",
        "袋底还剩八十分。",
        "袋底还剩一百分。",
        "他百分百确定",
        "千分",
    ):
        assert _sentence_values_re(None).search(probe) is None, probe
    assert _balance_re(None).search("时间还剩六十分。") is None
    # 同形词不再对正确稿铸假 FAIL（余额锚门负例臂）
    assert check_balance_value_drift("时间还剩六十分。", 100) == ([], [])
    assert check_balance_value_drift("袋底还剩八十分。", 100) == ([], [])
    assert check_balance_value_drift("袋底还剩一百分。", 100) == ([], [])
    # 裸 N十分/百分 散文不命中；显式货币字跟随是唯一豁免出口
    # （九十分钱/三十分钱/一百分银）
    m90 = _balance_re(None).search("袋底还剩九十分钱。")
    assert m90 is not None and "九十分" in m90.group("amount")
    assert _sentence_values_re(None).search("袋底还剩一百分银。") is not None
    # 直读/结构化档：N十分 全族可读并折算到元（评审 F3）
    assert parse_currency_amount("十分") == 0.1
    assert parse_currency_amount("二十分") == 0.2
    assert parse_currency_amount("三十分") == 0.3
    assert parse_currency_amount("五十分") == 0.5
    assert parse_currency_amount("九十分") == 0.9
    assert parse_currency_amount("一百二十分") == 1.2
    assert parse_ledger_current_value("| 第 1 章 | 余额九十分 | 未动 |") == 0.9
    assert parse_spend_events("- 事件: 支出|十五分|买盐") == [0.15]
    # 货币正例不受守卫影响（货币跟随字是前瞻，不入匹配串）
    for probe, want in (
        ("八角五分", "八角五分"),
        ("八十五分", "八十五分"),
        ("十分钱", "十分"),
        ("袋底还剩十分。", "十分"),
        ("三十分钱", "三十分"),
        ("九十分钱", "九十分"),
        ("一百分银", "一百分"),
    ):
        m = _sentence_values_re(None).search(probe)
        assert m is not None and m.group("amount") == want, probe
    # 同形词不再对正确稿铸假 FAIL，也不再抑制 FAIL 臂
    assert check_balance_value_drift("他心里还剩七分把握。", 100) == ([], [])
    assert check_balance_value_drift("时间还剩三十分。", 100) == ([], [])
    # F3：账本读得出「余额九十分」时锚门照跑（0.9 == 0.9 零信号；散文面
    # 命中走显式货币字跟随「九十分钱」——第 6 轮 F1 收口）
    assert check_balance_value_drift("袋底还剩九十分钱。", 0.9) == ([], [])
    # 账本金额读不出（None）时整条跳过（行为面），可观测性由 debug 日志承载
    assert check_balance_value_drift("袋底还剩九十分钱。", None) == ([], [])
    fails, _ = check_balance_value_drift("袋底还剩八元，十五元的单子，七分熟的牛排。", 30)
    assert fails, "同形词不得抑制 FAIL 臂"


def test_currency_amount_canonical_scale_unification() -> None:
    # 量纲统一：十进制层级折算到元，非十进制单位保面值并携带单位标；
    # W2：round-6 归一——等值断言不再需要调用方自行 round
    canon = currency_amount_canonical("八角五分")
    assert canon is not None and canon == ("元", 0.85)
    canon9 = currency_amount_canonical("九角")
    assert canon9 is not None and canon9 == ("元", 0.9)
    canon85y = currency_amount_canonical("八十五元")
    assert canon85y is not None and canon85y == ("元", 85.0)
    canon85f = currency_amount_canonical("八十五分")
    assert canon85f is not None and canon85f == ("元", 0.85)
    canon_li_hao = currency_amount_canonical("一厘五毫")
    assert canon_li_hao is not None and canon_li_hao == ("元", 0.0015)
    # 非十进制单位保持面值
    assert currency_amount_canonical("一百九十二文") == ("文", 192.0)
    assert currency_amount_canonical("三两银") == ("两", 3.0)
    assert currency_amount_canonical("一百灵石", ["灵石"]) == ("灵石", 100.0)
    assert currency_amount_canonical("四文半") == ("文", 4.5)
    # 混合量纲与不可解析输入返回 None
    assert currency_amount_canonical("三两五钱") is None
    assert currency_amount_canonical("三百") is None


def test_currency_amount_canonical_with_level_reports_coarsest_unit() -> None:
    # 评审 F2：第三槽返回金额里出现的最粗十进制单位层级（元0/角1/分2/厘3/毫4；
    # 非十进制 None），跨章跳变阈值按 min(两侧最粗层级) 折算
    assert currency_amount_canonical_with_level("八角五分") == ("元", 0.85, 1)
    assert currency_amount_canonical_with_level("八十五元") == ("元", 85, 0)
    assert currency_amount_canonical_with_level("九角") == ("元", 0.9, 1)
    assert currency_amount_canonical_with_level("十五分") == ("元", 0.15, 2)
    assert currency_amount_canonical_with_level("一厘五毫") == ("元", 0.0015, 3)  # 最粗=厘
    assert currency_amount_canonical_with_level("一百九十二文") == ("文", 192, None)
    assert currency_amount_canonical_with_level("一百灵石", ["灵石"]) == ("灵石", 100, None)
    assert currency_amount_canonical_with_level("三两五钱") is None
    assert currency_amount_canonical_with_level("三百") is None


def _xc_issues(tmp_path: Path, prev_bal: str, cur_memo_lines: str) -> list[tuple[str, str]]:
    (tmp_path / "chapters").mkdir(parents=True)
    (tmp_path / "plans").mkdir(parents=True)
    (tmp_path / "chapters" / "chapter-1.md").write_text("他推门。腊月初一。", encoding="utf-8")
    (tmp_path / "plans" / "chapter-1-plan.md").write_text(
        "- 余额: " + prev_bal + "\n", encoding="utf-8"
    )
    (tmp_path / "chapters" / "chapter-2.md").write_text("他出门。腊月初二。", encoding="utf-8")
    memo = tmp_path / "plans" / "chapter-2-plan.md"
    memo.write_text(cur_memo_lines, encoding="utf-8")
    return list(
        check_cross_chapter(
            tmp_path / "chapters" / "chapter-2.md",
            tmp_path / "chapters" / "chapter-1.md",
            memo,
            CrossChapterContext(project_dir=tmp_path, registry_dir=tmp_path / "truth"),
        )
    )


def test_cross_chapter_compound_amounts_parsed_consistently(tmp_path: Path) -> None:
    # 量纲统一到元后再比：八角五分(0.85 元) → 九角(0.9 元) 实差 +0.05 元——不报跳变
    issues = _xc_issues(tmp_path, "八角五分", "- 余额: 九角\n")
    assert not any(cid == "balance_jump" for cid, _ in issues), issues
    # 反向：八十五元 → 八十五分 真差 -84.15 元——必报跳变
    issues2 = _xc_issues(tmp_path / "b", "八十五元", "- 余额: 八十五分\n")
    assert any(cid == "balance_jump" and "无事件声明" in det for cid, det in issues2), issues2
    # 事件对账（元量纲）：八十五元 → 十五元 + 支出|七十元 净额对上——不报
    issues3 = _xc_issues(tmp_path / "c", "八十五元", "- 余额: 十五元\n- 事件: 支出|七十元|买丹\n")
    assert not any(cid == "balance_jump" for cid, _ in issues3), issues3


def test_cross_chapter_jump_threshold_scales_with_coarsest_unit(tmp_path: Path) -> None:
    # 评审 F2：跳变阈值随参与比较的最粗量纲折算——元标 10 元、角标 1 元
    # （10 角）、分标 0.1 元（10 分）；非十进制保持 10 个面值单位
    issues4 = _xc_issues(tmp_path / "d", "八十五分", "- 余额: 十五分\n")
    assert any(cid == "balance_jump" for cid, _ in issues4), issues4  # Δ-0.7 元 ≥ 0.1
    issues5 = _xc_issues(tmp_path / "e", "五十角", "- 余额: 五角\n")
    assert any(cid == "balance_jump" for cid, _ in issues5), issues5  # Δ-4.5 元 ≥ 1.0
    issues6 = _xc_issues(tmp_path / "f", "一百文", "- 余额: 十文\n")
    assert any(cid == "balance_jump" for cid, _ in issues6), issues6  # 非十进制 Δ-90 ≥ 10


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
