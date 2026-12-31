"""Spec #75 cross-chapter invariants: six hard checks across chapter seams.

Data path (dual-source, decoupled from the settling step's timing):
primary = memo declaration lines (planning batch product, on disk at the
split step) + deterministic derivation from the PREVIOUS chapter's prose;
the truth registry tables are a cross-check layer, never the sole truth at
check time. Pure validation: no side effects, idempotent.

Detection vocabulary is DATA-DERIVED first (name_registry rows, card
frontmatter, prop_registry keys) with a documented bootstrap fallback that
holds until spec #74 lands the real registries — framework code never
carries one novel's proper nouns as its only source.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shenbi.gates.shared import chapter_no, chapter_no_raw
from shenbi.logging import get_logger
from shenbi.pipeline.truth_index import is_character_card, read_character_card
from shenbi.status import GateStatus

log = get_logger(__name__)

# ---------- context / bootstrap vocabulary ----------

#: 06 号票：单一小说词表已清空——中性默认空集，数据改由 name_registry /
#: 角色卡 / genre-config domain_lexicon 提供（registry 或卡/配置在场即生效）。
_BOOTSTRAP_WHITELIST: tuple[str, ...] = ()
_BOOTSTRAP_RESERVED: tuple[str, ...] = ()
#: 机构扫描种子（中性默认空集；prose 侧词表 = 卡机构字段 ∪ domain_lexicon.known_orgs）。
_BOOTSTRAP_ORGS: tuple[str, ...] = ()


@dataclass
class CrossChapterContext:
    """Inputs the checks consult; registry layers are optional (WARN)."""

    project_dir: Path | None = None
    name_whitelist: tuple[str, ...] = _BOOTSTRAP_WHITELIST  # registry 在场时覆盖
    registry_dir: Path | None = None  # truth/ 三表所在；缺席 → 交叉校验 WARN
    # spec #80 T5 XC 吸收：props facts 非 None 且非空时，不变量 4 的 prose
    # 扫描（含 memo hop 检查子段）整体让位给 G4.cd（F16）——不留双 oracle
    # 并行；facts 缺席/空时本检查照旧全 severity 运行（无 facts 回退层）。
    props_facts: dict[str, str] | None = None
    # spec #80 F15: identity fact（narration_name/from_ch/aliases 平视图）；
    # 缺席/空 ⇒ 本检查 WARN skip（非 FAIL）。
    identity_fact: Mapping[str, object] | None = None


def load_name_registry(registry_dir: Path | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """name_registry → (whitelist, reserved)。

    Rows follow the seeded layout ``| 类别 | 名 | 备注 |``; 登记名/代词白名单
    rows feed the whitelist, 禁用名 rows feed the reserved-name scan. Absent
    or unparseable registry → neutral empty pair (caller-visible WARN covers
    the degradation).
    """
    whitelist = list(_BOOTSTRAP_WHITELIST)
    reserved = list(_BOOTSTRAP_RESERVED)
    path = registry_dir / "name_registry.md" if registry_dir else None
    if not path or not path.is_file():
        return tuple(whitelist), tuple(reserved)
    for ln in path.read_text(encoding="utf-8").split("\n"):
        m = re.match(r"\|\s*(登记名|代词白名单|禁用名)\s*\|\s*([^|]+)\|", ln)
        if not m:
            continue
        # cells may carry alternates («临, 阿临») — split on comma/、
        names = [n.strip() for n in re.split(r"[,，、]", m.group(2)) if n.strip()]
        for name in names:
            if m.group(1) == "禁用名":
                reserved.append(name)
            else:
                whitelist.append(name)
    return tuple(whitelist), tuple(reserved)


# ---------- memo declaration lines (planning 场景预算块同区) ----------

_DECL_LINE_RES = {
    "时间锚": re.compile(r"^-\s*时间锚[：:]\s*(\[回拨\])?\s*(.+?)\s*$", re.MULTILINE),
    "余额": re.compile(r"^-\s*余额[：:]\s*(.+?)\s*$", re.MULTILINE),
    # 混称 = declared intentional mix (mixed narration chapters are legal
    # when declared — an undeclarable mixed chapter would be a gate dead end)
    "POV": re.compile(r"^-\s*POV[：:]\s*(我|他|她|混称)\s*$", re.MULTILINE),
}


def load_memo_declarations(memo_path: Path) -> dict[str, str]:
    """Declaration lines from a planning memo (时间锚/余额/POV).

    Missing file or pre-#72 memo (no scene-budget block) → {} — the caller
    treats that as the legacy-WARN path; prose-derived anchors still run.
    """
    if not memo_path.is_file():
        return {}
    text = memo_path.read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for key, rx in _DECL_LINE_RES.items():
        m = rx.search(text)
        if m:
            out[key] = (
                m.group(2)
                if key == "时间锚" and m.group(1) is None
                else (("[回拨]" + m.group(2)) if key == "时间锚" else m.group(1))
            )
    return out


# ---------- skeleton entry ----------


def prev_chapter_path(chapter_path: Path) -> Path | None:
    """章 N 前章恒为 N-1（双章批语义：leader 前章=批外，follower=leader）。"""
    n = chapter_no(chapter_path.name)
    if n is None:
        return None
    if n <= 1:
        return None
    prev = chapter_path.parent / f"chapter-{n - 1}.md"
    return prev if prev.is_file() else None


# ---------- invariant 6: asset continuity (memo balance declaration line) ----------

_CN_NUM_VALS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _event_decl_re(units: Sequence[str] | None = None) -> re.Pattern[str]:
    from shenbi.text.voice_lexicon import currency_amount_pattern

    # 结构化声明走 loose 分守卫（评审 F3）——「支出|十五分|买盐」等分位
    # 金额可读；散文同形词拦截只在 strict_prose=True 的散文扫描档生效。
    return re.compile(
        r"^-\s*事件[：:]\s*(收入|支出)\|\s*(?P<amount>"
        + currency_amount_pattern(units, strict_prose=False)
        + r")\|\s*(.+?)\s*$",
        re.MULTILINE,
    )


def _balance_decl_re(units: Sequence[str] | None = None) -> re.Pattern[str]:
    from shenbi.text.voice_lexicon import currency_amount_pattern

    return re.compile(
        r"^-\s*余额[：:]\s*(?P<amount>"
        + currency_amount_pattern(units, strict_prose=False)
        + r")\s*$",
        re.MULTILINE,
    )


def cn_amount(tok: str) -> int | None:
    """中文金额 → int（一百九十二/十二/300）；不可解析 None。"""
    if tok.isdigit():
        return int(tok)
    total, num = 0, 0
    for ch in tok:
        if ch in _CN_NUM_VALS:
            num = _CN_NUM_VALS[ch]
        elif ch == "十":
            total += (num or 1) * 10
            num = 0
        elif ch == "百":
            total += (num or 1) * 100
            num = 0
        elif ch == "千":
            total += (num or 1) * 1000
            num = 0
    return total + num if (total or num) else None


def _fmt_amount(v: float) -> str:
    """跳变报文数值：整值裸印（192），小数去尾零（0.85/-84.15）。"""
    return f"{v:g}"


# ---------- invariant 4/5: prop chain + card attributes ----------

_PROP_DECL_RE = re.compile(r"^-\s*物象[：:]\s*(.+?)\s*\|\s*(.+?)\s*$", re.MULTILINE)


def load_known_props(registry_path: Path | None) -> dict[str, str]:
    """prop_registry 已知实体 → 当前 owner（缺席 → 空 dict，WARN 交叉层）。

    Entity keys come from the table's first column — any entity the registry
    knows, no hardcoded novel vocabulary.
    """
    if not registry_path or not registry_path.is_file():
        return {}
    out: dict[str, str] = {}
    for ln in registry_path.read_text(encoding="utf-8").split("\n"):
        m = re.match(r"\|\s*([^|\s][^|]*?)\s*\|\s*([^|]+)\|", ln)
        if not m or m.group(1).startswith(("实体", "---")):
            continue
        out[m.group(1)] = m.group(2).strip()
    return out


def load_known_orgs(card_dir: Path | None, project_dir: Path | None = None) -> set[str]:
    """Prose-side org scan vocabulary: card 机构 fields ∪ domain_lexicon.known_orgs.

    No hardcoded org vocabulary remains (empty neutral default). Cards are
    read through ``truth_index.read_character_card``: a card that cannot be
    read is skipped with a warning that names it relative to *project_dir*,
    or to *card_dir* when no project directory is given.
    """
    orgs = set(_BOOTSTRAP_ORGS)
    if card_dir and card_dir.is_dir():
        for f in sorted(card_dir.glob("*.md")):
            if not is_character_card(f):
                continue
            character = read_character_card(project_dir or card_dir, f)
            if character is None:
                continue
            m = re.search(r"^\s*机构[：:]\s*(\S+)", character.text, re.MULTILINE)
            if m:
                orgs.add(m.group(1))
    if project_dir is not None:
        from shenbi.text.voice_lexicon import load_domain_lexicon

        orgs.update(o for o in load_domain_lexicon(project_dir).known_orgs if o)
    return orgs


def load_card_attributes(
    card_dir: Path | None, project_dir: Path | None = None
) -> dict[str, dict[str, str]]:
    """characters/major/*.md → 正文用名 → 卡属性（性别代词/机构）。

    Keyed by the addressable name ``truth_index.read_character_card``
    resolves: the ``name:`` frontmatter (the prose name; a blank name falls
    back to the file stem), with a trailing parenthetical note dropped. A card
    that cannot be read is skipped with a warning that names it relative to
    *project_dir*, or to *card_dir* when no project directory is given. 性别 prefers
    an explicit 性别 field, else 他/她 density over the card prose; 机构 from
    an explicit 机构 field, else the first known-org mention in the card.
    """
    if not card_dir or not card_dir.is_dir():
        return {}
    known_orgs = load_known_orgs(card_dir, project_dir)
    org_re = re.compile("|".join(re.escape(o) for o in sorted(known_orgs))) if known_orgs else None
    out: dict[str, dict[str, str]] = {}
    for f in sorted(card_dir.glob("*.md")):
        if not is_character_card(f):
            continue
        character = read_character_card(project_dir or card_dir, f)
        if character is None:
            continue
        text = character.text
        prose = "\n".join(
            ln for ln in text.split("\n") if not ln.startswith(("---", "name:", "role:", "source:"))
        )
        card: dict[str, str] = {}
        gender_m = re.search(r"^\s*性别[：:]\s*(男|女)", text, re.MULTILINE)
        if gender_m:
            card["性别代词"] = "他" if gender_m.group(1) == "男" else "她"
        else:
            card["性别代词"] = (
                "他" if len(re.findall(r"他", prose)) > len(re.findall(r"她", prose)) else "她"
            )
        org_m = re.search(r"^\s*机构[：:]\s*(\S+)", text, re.MULTILINE)
        if org_m:
            card["机构"] = org_m.group(1)
        else:
            m = org_re.search(text) if org_re else None
            card["机构"] = m.group(0) if m else ""
        res_m = re.search(r"^\s*住所[：:]\s*(\S+)", text, re.MULTILINE)
        card["住所"] = res_m.group(1) if res_m else ""
        out[character.name] = card
    return out


# ---------- invariant 1: POV mode (prose-derived) ----------

_THIRD_PERSON = re.compile(r"他|她")


def derive_pov_mode(text: str) -> str:
    """Deterministic POV derivation: first-person vs third-person density."""
    body = "\n".join(
        ln for ln in text.split("\n") if not ln.startswith("#") and not ln.startswith("<!--")
    )
    # F7 (regen v3): narration voice only — dialogue spans belong to the
    # speaker, not the narrator; a 我-heavy side character's quoted lines
    # must not flip a third-person chapter to mixed.
    body = re.sub(r"[「『][^」』]*[」』]", "", body)
    first = len(re.findall(r"我", body))
    third = len(_THIRD_PERSON.findall(body))
    if first + third == 0:
        return "unknown"
    return "我" if first > third * 2 else ("他" if third > first * 2 else "mixed")


# ---------- invariant 2: protagonist naming (reserved-name binding + hijack) ----------

# 内汲动词绑定形态（ch4:88「灯在心里过了一遍」实证）
_INNER_VERBS = ("在心里", "暗自", "心里过了一遍", "心想", "暗想", "寻思")

# 复合词边界（语言学常量，非某部小说词汇）：单字保留名嵌进复合词时不是
# 人名指称——「灯芯/灯花/灯笼」是器物、「点灯/掌灯」是动宾。前瞻/后顾集合
# 覆盖常见复合形态；句中无可独立成词的裸名出现时该句不参与绑定计分。
_COMPOUND_NEXT = "芯花笼盏油丝罩塔杆火光焰苗台捻座"
_COMPOUND_PREV = "点吹挑熄提掌街宫路桌吊酒精赏张"
# 人物动作动词（语言学常量）：名作主语且句含其中之一 → 在场人物行为，
# 区别于器物谓语（«灯灭了» 的 灭/亮/闪 是灯自己的物理）。
_PERSON_VERBS = (
    "洗",
    "接",
    "问",
    "答",
    "说",
    "回头",
    "走",
    "站",
    "坐",
    "拿",
    "把",
    "看",
    "听",
    "笑",
    "拧",
    "压",
    "摞",
    "缝",
    "纳",
    "扫",
    "擦",
    "端",
    "递",
)


def _standalone_count(sent: str, name: str) -> int:
    n = 0
    for m in re.finditer(re.escape(name), sent):
        after = sent[m.end() : m.end() + 1]
        before = sent[max(0, m.start() - 1) : m.start()]
        if (after and after in _COMPOUND_NEXT) or (before and before in _COMPOUND_PREV):
            continue
        n += 1
    return n


def _sentence_spans(text: str) -> list[str]:
    parts = re.split(r"[。！？\n]", text)
    return [s for s in (p.strip() for p in parts) if s]


def protagonist_binding_hits(text: str, name: str, whitelist: tuple[str, ...]) -> list[str]:
    """Three-signal binding: 主语位 / 内汲动词绑定 / 同句代词共指 (any two).

    Signal discipline (final-review tuning against the real corpus): 主语位
    counts only at TRUE sentence starts (clause-initial after ，/； is a
    compound-sentence continuation — «册子丢了，灯还亮着» is a lamp, not a
    name); 代词共指 must sit in the SAME sentence as the name (adjacent-
    sentence co-reference misbinds side characters acting near the POV
    protagonist); compound-embedded occurrences (灯芯/点灯) never score.
    """
    if name in whitelist:
        return []
    hits: list[str] = []
    esc = re.escape(name)
    for sent in _sentence_spans(text):
        if name not in sent or _standalone_count(sent, name) == 0:
            continue
        signals = 0
        if re.search(rf"^{esc}", sent):
            signals += 1  # 句首主语位
        if any(re.search(rf"{esc}[^，。！？；]{{0,8}}{re.escape(v)}", sent) for v in _INNER_VERBS):
            signals += (
                1  # 内汲动词绑定（名先于动词、同小句——«他在心里记了灯的位置» 的灯是宾语不计）
            )
        if re.search(rf"{esc}[^。！？]{{0,20}}他|他[^。！？]{{0,8}}{esc}", sent):
            signals += 1  # 同句代词共指
        # round-2/3 review: «灯灭了，他坐下» 弱信号对不定名；«他在心里记了
        # 灯的位置» 的灯是内汲动词的宾语。主角误名伤的实证形态恒为
        # 名+内汲动词同小句（«灯在心里记了一笔»）；绑定成立以此为准。
        if not any(
            re.search(rf"{esc}[^，。！？；]{{0,8}}{re.escape(v)}", sent) for v in _INNER_VERBS
        ):
            continue
        if signals >= 2:
            hits.append(f"「{name}」主角指称绑定（信号 {signals}/3）: {sent[:24]}")
    return hits


def reserved_name_hijack_hits(text: str, reserved: tuple[str, ...]) -> list[str]:
    """Wound 2b (ch7): a reserved name used as a PRESENT character's name.

    The ch7 form: a walk-on (井台女) carries the heroine's reserved name —
    dialogue vocative («「灯，水凉…」») or ≥2 paragraphs where the bare name
    opens a sentence while 她 refers to it in the same paragraph. Compound
    uses (灯芯/灯花) score nothing via _standalone_count.
    """
    hits: list[str] = []
    for name in reserved:
        esc = re.escape(name)
        if re.search(rf"「\s*{esc}\s*[,，]", text):
            hits.append(f"禁用名「{name}」被用作在场角色名（对话呼格；修复者: planning）")
            continue
        bound = 0
        for para in text.split("\n\n"):
            for sent in _sentence_spans(para):
                if re.search(rf"^{esc}", sent) and _standalone_count(sent, name) > 0:
                    # round-2/3 review: «灯灭了。她挪椅子» 与 «灯灭了，她没动»
                    # 都不是在场人物名——器物谓语句（含逗号后接她）不算。
                    # 名句须含人物动作动词；段内 她 共指作确认。
                    _person = any(v in sent for v in _PERSON_VERBS)
                    if _person and "她" in para:
                        bound += 1
                    break
        if bound >= 2:
            hits.append(
                f"禁用名「{name}」被用作在场角色名（她共指段 {bound} 处；修复者: planning）"
            )
    return hits


_CN_NUMS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}


def _cn_day(tok: str) -> int | None:
    """初十/十五/廿三/二十九/三十 → 日数；不可解析 None。

    Final-review fix: the twenty-forms (二十九 etc.) previously fell through
    every branch and callers matched only the leading digit — every 二十X
    date parsed as day 2.
    """
    tok = tok.replace("初", "").replace("廿", "二十")
    if tok == "十":
        return 10
    if tok == "二十":
        return 20
    if tok == "三十":
        return 30
    if len(tok) == 1 and tok in _CN_NUMS:
        return _CN_NUMS[tok]
    if len(tok) == 2 and tok[0] == "十" and tok[1] in _CN_NUMS:
        return 10 + _CN_NUMS[tok[1]]
    if len(tok) == 2 and tok[1] == "十" and tok[0] in _CN_NUMS:
        return _CN_NUMS[tok[0]] * 10
    if len(tok) == 3 and tok[:2] == "二十" and tok[2] in _CN_NUMS:
        return 20 + _CN_NUMS[tok[2]]
    return None


# day 后负向前瞻排除量词（十二天/二十步类误命中）与续位数字（防回溯把
# 「二十九天」截成「二十」——数字字符入类后任何截断形态都被否决）；
# 「月名+日」或裸「初X/日」形态。日组覆盖 初X / 十X / 二十X / 三十[X] /
# 廿X / 单字（final-review fix：二十X 形态此前无分支可配）
_DAY_GROUP = (
    r"(初[一二三四五六七八九十]|三十[一二]?|(?:[一二]?十)[一二三四五六七八九]?|"
    r"廿[一二三四五六七八九]?|[一二三四五六七八九])"
)
#: 量词/单位前瞻表——数字后跟这些字是数量（一百一十石/十七文/十两/三十升），
#: 不是日期。缺「石」曾把 ch10「一百一十石」伪锚成 (11,10)，令 ch11 真锚
#: 十一月初三 被误判回拨（regen v3 XC 误报）；「月」防「十一月」的「十一」
#: 被当裸日（日名从不后接月字，日+月相邻必是月名，regen v3 ch13 误报）。
#: 「分厘毫」＝利率/钱分单位（2026-10-30 ch33 实弹：「一月三分」＝月息三分
#: 被裸单字日形态误判 (1,3)——分从不用作日字位）。
#: 「根」＝算筹/柴棍计数单位（束5 ch44 实弹 2026-11-06：「第二十三根/二十四根」
#: 算筹计数被裸日形态误锚 (2,23)/(2,24)——把 ch44 末锚推到未来，令 ch45 真锚
#: 二月初六 误判回拨；日字位从不后接根）。
_UNIT_LOOKAHEAD = (
    r"(?![天步年遍次章人条枚文块日历谱卷一二三四五六七八九十廿两倍斤页行个里米丈月"
    r"钱石斗升合匹串锭亩岁张座间家户口车船头碗盏桶格号」』支枝发粒颗趟回旗帐桩件分厘毫根])"
)
_MONTHDAY_RE = re.compile(
    r"(?:(\d{1,2})月|([正腊冬]+月|十一月|十二月|一月|二月|三月|四月|五月|六月|七月|八月|九月|十月))"
    + _DAY_GROUP
    + _UNIT_LOOKAHEAD
)
# 无月锚：两字日形态（初X/十X/廿X）——单字裸数字过宽禁用。
# 负回顾断言：数字中段不开局（「榆字三十七」不得吃出「十七」、「书字六十一」
# 不得吃出「十一」——regen v3 ch14 假锚 (11,17)/(11,11) 第三案）。
# 束4 ch42 实弹（2026-11-05）：裸「十X/廿X」形后随**顿断标点**（，、；。）
# 是名册/账目计数位（「船工十二，厨上二」「加护卫二十三；」），不是日期
# ——计数被日锚继承月后伪成 (2,12)/(2,23)，把前章末锚推到未来，令后章
# 真锚误判回拨（ch43 二月初五 伪回拨案的根因位）。初X 形不受此限
# （「初」为日位专名，从无计数用法）；「二十三那天」类后续非标点形亦
# 保留（真日期引用不带月名时的合法裸日位）。
_BARE_DAY_INITIAL_RE = re.compile(
    r"(?<![一二三四五六七八九十百千万零两])" r"(初[一二三四五六七八九十])" + _UNIT_LOOKAHEAD
)
_BARE_DAY_RE = re.compile(
    r"(?<![一二三四五六七八九十百千万零两])"
    r"(三十[一二]?|(?:[一二]?十)[一二三四五六七八九]?|"
    r"廿[一二三四五六七八九]?)" + _UNIT_LOOKAHEAD + r"(?![，、；。])"
)
_BARE_DAY_ANY_RE = (_BARE_DAY_INITIAL_RE, _BARE_DAY_RE)
# 阿拉伯形态（G6.4 退役后唯一的 arabic 日期防线）：12月7日
_ARABIC_MD_RE = re.compile(r"(\d{1,2})月(\d{1,2})[日号]")


_MONTH_ALIAS = {
    "正月": 1,
    "腊月": 12,
    "冬月": 11,
    "十一月": 11,
    "十二月": 12,
    "一月": 1,
    "二月": 2,
    "三月": 3,
    "四月": 4,
    "五月": 5,
    "六月": 6,
    "七月": 7,
    "八月": 8,
    "九月": 9,
    "十月": 10,
}


def normalize_anchor(text: str, default_month: int | None) -> tuple[int, int] | None:
    """正文/声明中的中文锚 → (month, day)；无月继承 default_month。"""
    ar = _ARABIC_MD_RE.search(text)
    if ar:
        return (int(ar.group(1)), int(ar.group(2)))
    m = _MONTHDAY_RE.search(text)
    if m:
        if m.group(1):
            month: int | None = int(m.group(1))
        else:
            month = _MONTH_ALIAS.get(m.group(2), default_month)
        day = _cn_day(m.group(3))
        if month is not None and day is not None:
            return (month, day)
    b = _BARE_DAY_INITIAL_RE.search(text) or _BARE_DAY_RE.search(text)
    if b and default_month is not None:
        day = _cn_day(b.group(1))
        if day is not None:
            return (default_month, day)
    return None


def chapter_last_anchor(text: str, default_month: int | None = None) -> tuple[int, int] | None:
    """前章末锚（顺序扫描取最末锚；裸日前向继承已见显式月）。

    Round-2 review fix: the backward carry skipped the usual narrative form
    «腊月初五…到了初十» (bare day AFTER the explicit month statement) —
    returning the earlier explicit anchor masked real rollbacks. A forward
    pass with month state is the correct semantics; default_month seeds the
    state only when the text names no month at all.
    """
    carry: int | None = default_month
    last: tuple[int, int] | None = None
    for chunk in text.split("\n"):
        m = _MONTHDAY_RE.search(chunk)
        if m:
            month = int(m.group(1)) if m.group(1) else _MONTH_ALIAS.get(m.group(2), carry)
            if month is not None:
                carry = month  # month state advances on EVERY explicit mention
                day = _cn_day(m.group(3))
                if day is not None:
                    last = (month, day)
                continue
        b = _BARE_DAY_INITIAL_RE.search(chunk) or _BARE_DAY_RE.search(chunk)
        if b and carry is not None:
            day = _cn_day(b.group(1))
            if day is not None:
                last = (carry, day)
    return last


def chapter_all_anchors(text: str, default_month: int | None = None) -> list[tuple[int, int]]:
    """本章全部可解析锚（wound 形态：任一叙事锚早于前章末锚即回拨——
    引用/书本日期与叙事日期同集合比较，回忆句属回拨须标记，设计内）。
    """
    out = []
    for chunk in text.split("\n"):
        a = normalize_anchor(chunk, default_month)
        if a:
            out.append(a)
    return out


def _prop_chain_steps(memo_text: str) -> dict[str, list[tuple[str, str]]]:
    """Memo `- 物象:` lines → prop → ordered hand-off hops.

    A declaration value is `A→B` (single hop) or `A→B→C` (multi-hop);
    a bare name (`红纸包|我`) is a re-affirm, carrying no hop. Multiple
    lines for one prop chain in declaration order (round-4 fix — the old
    dict() collapsed same-prop lines and then failed the surviving one).
    """
    out: dict[str, list[tuple[str, str]]] = {}
    for prop, val in _PROP_DECL_RE.findall(memo_text):
        hops = [h.strip() for h in val.split("→") if h.strip()]
        out.setdefault(prop, []).extend((hops[i], hops[i + 1]) for i in range(len(hops) - 1))
    return out


def _current_owner(owner_cell: str) -> str:
    """Owner cell → current owner: chain cells take the last hop, stripped
    of parenthetical annotations («小满→我(ch1)» → 我).
    """
    tail = owner_cell.rsplit("→", maxsplit=1)[-1]
    return re.sub(r"[(（].*?[)）]", "", tail).strip()


def _expected_prop_owner(
    registry_owner: str,
    prop: str,
    prior_steps: dict[int, dict[str, list[tuple[str, str]]]],
) -> tuple[str, int | None]:
    """Expected hand-off origin: registry current owner advanced through
    prior on-disk memo hops (chapter < N). The bundle follower's check runs
    before the leader settles, so the leader's declared hop must already
    advance the expectation (round-4 fix). Round-5: takes the pre-parsed
    prior-memo map (each memo parsed once per check, not once per prop) and
    returns the advancing chapter for failure-message attribution.
    """
    expected = _current_owner(registry_owner)
    advanced_by: int | None = None
    for m in sorted(prior_steps):
        for _origin, _new in prior_steps[m].get(prop, []):
            if _origin in expected or expected in _origin:
                expected = _new
                advanced_by = m
    return expected, advanced_by


_DIALOGUE_RE = re.compile(r"[「『][^」』]*[」』]")


def strip_dialogue(text: str) -> str:
    """Remove 「」/『』 dialogue spans (spec #80 F15 narration-scan basis)."""
    return _DIALOGUE_RE.sub("", text)


def check_narration_name(
    text: str,
    identity: Mapping[str, object],
    memo_text: str,
    *,
    chapter: int | None = None,
) -> list[str]:
    """F15 — narration-name regression scan (spec #80 §4).

    Strips dialogue, then flags any alias appearing in narration.
    ``[旧名回溯]`` memo marker exempts the chapter (flashback, simplified
    whole-chapter form in P1). ``chapter < from_ch`` = pre-rename window:
    the old name is the then-current narration name (legal rename path,
    rev2 M5). ``chapter=None`` disables the boundary check (alias flags).
    """
    aliases_raw = identity.get("aliases")
    aliases = [str(a) for a in aliases_raw] if isinstance(aliases_raw, list) else []
    if not aliases:
        return []
    if "[旧名回溯]" in memo_text:
        return []
    from_ch_raw = identity.get("from_ch")
    from_ch = from_ch_raw if isinstance(from_ch_raw, int) else 1
    if chapter is not None and chapter < from_ch:
        return []
    narration = strip_dialogue(text)
    issues: list[str] = []
    for alias in aliases:
        if alias in narration:
            issues.append(
                f"XC.narration_name:叙述段出现别名「{alias}」"
                f"（当前叙事名「{identity.get('narration_name', '?')}」"
                f"自 ch{from_ch} 生效；闪回请用备忘 [旧名回溯] 声明）"
                "——修复者: drafting"
            )
    return issues


def check_cross_chapter(
    chapter_path: Path,
    prev_path: Path | None,
    memo_path: Path | None,
    ctx: CrossChapterContext,
    cur_text: str | None = None,
) -> list[tuple[str, str]]:
    """Run the six invariants; returns ``(check_id, detail)`` tuples (empty = clean).

    spec #88 T1c: ids are bare family members (``pov_break`` …); the g4
    wrapper composes ``G4.XC.<id>:<file>:<detail>`` must_fix strings.


    First chapter (prev_path None): skip the seam-dependent items entirely.
    """
    issues: list[tuple[str, str]] = []
    if cur_text is None:
        cur_text = chapter_path.read_text(encoding="utf-8")
    memo_text = memo_path.read_text(encoding="utf-8") if memo_path and memo_path.is_file() else ""
    whitelist, reserved = load_name_registry(ctx.registry_dir)
    whitelist = whitelist if ctx.registry_dir else ctx.name_whitelist
    from shenbi.text.voice_lexicon import (
        currency_amount_canonical,
        currency_amount_canonical_with_level,
        load_domain_lexicon,
    )

    _currency_units = load_domain_lexicon(ctx.project_dir).currency_units

    # ── 不变量 5: 卡属性一致（卡 vs 正文——不依赖前章，首章亦跑）──
    # 派生数据面：卡 name: frontmatter = 正文用名（无硬编码人名字典）；
    # 机构词表 = bootstrap ∪ 卡机构字段（load_known_orgs）。
    cards = load_card_attributes(
        ctx.project_dir / "characters" / "major" if ctx.project_dir else None, ctx.project_dir
    )
    # round-2 review: hoisted once (was re-globbed per card); the three
    # sub-checks are independent of each other — none gates the others.
    all_orgs = load_known_orgs(
        ctx.project_dir / "characters" / "major" if ctx.project_dir else None, ctx.project_dir
    )
    org_drift_flagged: set[tuple[str, str]] = set()
    for name, card in cards.items():
        if name not in cur_text:
            continue
        # 段内共现：名字所在段落内「她」作主语起句 ≥1（跨句代词回指）
        para_hits = 0
        for para in cur_text.split("\n\n"):
            if name in para:
                para_hits += len(re.findall(r"(?:^|[。！？])\s*她", para))
        if card["性别代词"] == "他" and para_hits >= 1:
            issues.append(
                (
                    "pronoun_mismatch",
                    f"角色「{name}」正文用「她」而卡为男性代词（修复者: 卡修/settling）",
                )
            )
        # 同表其它已知机构在正文成主导（卡机构被边缘化）→ 机构漂移；
        # 跨卡去重（多卡同漂移只报一次）
        if card["机构"]:
            for other in sorted(all_orgs - {card["机构"]}):
                drift_key = (card["机构"], other)
                if (
                    drift_key not in org_drift_flagged
                    and cur_text.count(other) >= 2
                    and cur_text.count(other) > cur_text.count(card["机构"])
                ):
                    org_drift_flagged.add(drift_key)
                    issues.append(
                        (
                            "org_drift",
                            f"卡机构「{card['机构']}」与正文主导机构「{other}」不一致（修复者: 卡修）",
                        )
                    )
        # 住所轨迹（#75 不变量 5 第三面；卡字段缺席 → 不检）
        if card["住所"]:
            for para in cur_text.split("\n\n"):
                if name not in para:
                    continue
                for rm in re.finditer(r"(?:住|搬|迁)[到进在]了?([^\s。，,「」]{2,8})", para):
                    loc = rm.group(1)
                    if loc not in card["住所"] and card["住所"] not in loc:
                        issues.append(
                            (
                                "residence_drift",
                                f"角色「{name}」正文住所「{loc}」与卡（{card['住所']}）不一致（修复者: 卡修）",
                            )
                        )

    # ── 不变量 2: 主角称谓（禁用名绑定 + 撞名——不依赖前章，首章亦跑）──
    # 扫描集 = name_registry 禁用名（缺席 bootstrap）：白名单外名绑定到主角
    # 内汲信号 = 主角被误名；禁用名被用作在场角色名 = 撞名（ch7 井台女）。
    for name in reserved:
        hits = protagonist_binding_hits(cur_text, name, whitelist)
        if hits:
            issues.append(
                ("title_violation", "称谓违例（修复者: planning+drafting）: " + "; ".join(hits[:2]))
            )
    issues.extend(
        ("reserved_name_hijack", h) for h in reserved_name_hijack_hits(cur_text, reserved)
    )

    # ── spec #80 F15 叙事名（剥对白叙述段别名扫描；首章亦跑）──
    if ctx.identity_fact:
        _ch_num_f15 = chapter_no(chapter_path.name)
        issues.extend(
            # spec #88 T1c 嵌套升格：内层家族前缀剥除、id 升格、detail 干净
            (
                "narration_name",
                i.removeprefix("XC.narration_name:"),
            )
            for i in check_narration_name(
                cur_text, ctx.identity_fact, memo_text, chapter=_ch_num_f15
            )
        )

    # ── 不变量 4: 物象 owner 链（正文唯一真值；经手事件还原；首章亦跑）──
    # Round-2 fix: spec 或-rule——plain 提及（无经手）视 owner 未变，合法；
    # 只有转移语境要求 memo `- 物象:` 声明行。Round-3 fix: 转移标记限定成说
    # 形态（还字副词族不入）。Round-4 fix: 期望起点 = registry 当前 owner
    # 经由**已落盘的前章备忘**逐步推进——双章批 follower 在 leader 收束前
    # 检查，registry 尚未滚入 leader 的经手，若不推进则 follower 的真声明
    # 会被误杀（确定性重派死循环）。旧格式备忘（无场景预算块）整族豁免。
    if ctx.props_facts:
        # spec #80 T5: facts oracle present — invariant 4's prose scan (and
        # its memo-hop cross-check) is absorbed by G4.cd check_prop_handoffs.
        known_props: dict[str, str] = {}
    else:
        known_props = load_known_props(
            ctx.registry_dir / "prop_registry.md" if ctx.registry_dir else None
        )
    _memo_is_new_format = re.search(r"#{2,4}\s*场景预算", memo_text) is not None
    _ch_num = chapter_no(chapter_path.name)
    _cur_steps = _prop_chain_steps(memo_text)  # parsed once (round-5 perf)
    _prior_steps_map: dict[int, dict[str, list[tuple[str, str]]]] = {}
    if ctx.props_facts:
        pass  # absorbed: known_props empty below — skip the prior-memo IO
    elif ctx.project_dir and _ch_num and _ch_num > 1:
        for _k in range(1, _ch_num):
            _pk = ctx.project_dir / "plans" / f"chapter-{_k}-plan.md"
            if _pk.is_file():
                _prior_steps_map[_k] = _prop_chain_steps(_pk.read_text(encoding="utf-8"))
    for prop in known_props:
        if prop not in cur_text:
            continue
        steps = _cur_steps.get(prop, [])
        if not _memo_is_new_format:
            continue  # legacy memo: declaration cross-check exempt (G4.cp WARNs)
        if steps:
            # round-3/4: declaration is not free text — each hop's origin
            # must match the EXPECTED owner (registry current owner advanced
            # through prior on-disk memo hops; same-memo hops chain).
            expected, _adv_ch = _expected_prop_owner(known_props[prop], prop, _prior_steps_map)
            for _origin, _new in steps:
                if _origin and _origin not in expected and expected not in _origin:
                    _adv = f"，经 ch{_adv_ch} 备忘推进" if _adv_ch else ""
                    issues.append(
                        (
                            "prop_chain_origin",
                            f"物象「{prop}」声明经手起点「{_origin}」与期望 owner"
                            f"（{expected}{_adv}；registry {known_props[prop]}）不符"
                            "——正文为唯一真值源，核实后修正声明或 registry（修复者: settling）",
                        )
                    )
                    break
                expected = _new
            continue
        # round-3/4/5 review: bare 还 is the adverb "still" — only
        # DISAMBIGUATED compound markers count as hand-offs. The metaphor
        # reject is the ABSTRACT-NOUN suffix family (气感力望意神训戒胆魂暖慰
        # within ≤3 chars after the marker: «给了她底气/安全感/温暖/勇气»),
        # NOT measure/quantity words — those sit over the recipient position
        # and ate real hand-offs («给了张三»/«递给支书»/«塞给他个暖炉»).
        # «送了命» rejected via 命; 暖 excludes the 暖炉 compound (suffix char
        # colliding with a prop-initial char). 换了 stays OUT (replacement vs trade
        # indistinguishable — documented residual FN, see planning SKILL).
        esc_prop = re.escape(prop)
        # spec #80 T4/T5: single shared verb table (plan R2-I5 anti-drift)
        from shenbi.gates.shared import TRANSFER_VERBS

        _markers = "|".join(map(re.escape, sorted(TRANSFER_VERBS)))
        _markers = rf"(?:{_markers})"
        _not_meta = r"(?![^。！？，,；]{0,4}[气感力望意神训戒胆魂暖慰命](?![炉]))"
        transfer_ctx = re.search(
            rf"{esc_prop}[^。！？，,；]{{0,4}}{_markers}{_not_meta}"
            rf"|{_markers}{_not_meta}[^。！？，,；]{{0,4}}{esc_prop}"
            rf"|(?:还|递|塞|交|送)(?:他|她|我|你|它)[^。！？，,；]{{0,3}}{esc_prop}",
            cur_text,
        )
        if transfer_ctx:
            issues.append(
                (
                    "prop_undeclared",
                    f"物象「{prop}」经手语境出现但无经手声明"
                    f"（registry owner: {known_props[prop]}；修复者: settling）",
                )
            )

    if prev_path is None:
        return issues  # 首章：前章依赖项（POV/时间锚/资产）跳过

    prev_text = prev_path.read_text(encoding="utf-8")

    # ── 不变量 1: POV 人称一致（正文推导；变更须 memo 声明；混称可声明）──
    cur_pov = derive_pov_mode(cur_text)
    prev_pov = derive_pov_mode(prev_text)
    decls = load_memo_declarations(memo_path) if memo_path else {}
    declared = decls.get("POV")
    if cur_pov != prev_pov and cur_pov != "unknown" and prev_pov != "unknown":
        declared_matches = declared == cur_pov or (declared == "混称" and cur_pov == "mixed")
        if not declared_matches:
            issues.append(
                (
                    "pov_break",
                    f"POV 人称断裂: 前章 {prev_pov} → 本章 {cur_pov} 且无 POV 变更声明"
                    "（修复者: planning+drafting）",
                )
            )

    # ── 不变量 3: 时间锚单调（正文派生恒跑；[回拨] 声明豁免全章）──
    # 本章任一叙事锚早于前章末锚即回拨（无月锚继承本章最早月上下文）。
    # 跨年 wrap：腊月(N)末 → 正月(N+1 年 1 月)是前进不是回拨。
    cur_anchors = chapter_all_anchors(cur_text)
    month_hint = cur_anchors[0][0] if cur_anchors else None
    prev_anchor = chapter_last_anchor(prev_text, month_hint)
    if prev_anchor and cur_anchors:
        declared_anchor = decls.get("时间锚", "")
        flashback = declared_anchor.startswith("[回拨]")
        back = min(cur_anchors)
        year_wrap = prev_anchor[0] == 12 and back[0] == 1
        if back < prev_anchor and not flashback and not year_wrap:
            issues.append(
                (
                    "timeline_rollback",
                    f"时间锚回拨: 前章末 {prev_anchor} → 本章最早锚 {back} 无 [回拨] 声明"
                    "（修复者: planning+drafting）",
                )
            )

    # ── 不变量 6: 资产连续性（memo 余额声明行主源；≥10 单位跳变须事件对账）──
    _bal_re = _balance_decl_re(_currency_units)
    _evt_re = _event_decl_re(_currency_units)
    cur_bal = _bal_re.search(memo_text)
    # prev 余额双源：prev memo（plans/ 下）优先，正文余额行回退
    prev_bal = None
    if ctx.project_dir:
        _pn_n = chapter_no(prev_path.name)
        if _pn_n is not None:
            _pm = ctx.project_dir / "plans" / f"chapter-{_pn_n}-plan.md"
            if _pm.is_file():
                prev_bal = _bal_re.search(_pm.read_text(encoding="utf-8"))
    if prev_bal is None:
        prev_bal = _bal_re.search(prev_text)
    if cur_bal and prev_bal:
        # 量纲统一（评审 I2/F1）：复合金额合并值落在尾单位量纲（八角五分 →
        # 85 分标）而单单位保面值（九角 → 9 角标），两种标不能直接相减——
        # 十进制层级（元/圆/块、角/毛、分、厘、毫）折算到元后比较，非十进制
        # 单位（文/两/灵石…）保面值并按单位标比较；标不同视为不可比（跳过）。
        # 跳变阈值随参与比较的最粗量纲折算（评审 F2）：取两侧最粗十进制单位
        # 层级的较小者，阈值=该量纲 10 个面值单位折算到元（元标 10 元、角标
        # 1 元、分标 0.1 元…）；非十进制保持 10 个面值单位。
        cur_canon = currency_amount_canonical_with_level(cur_bal.group("amount"), _currency_units)
        prev_canon = currency_amount_canonical_with_level(prev_bal.group("amount"), _currency_units)
        if cur_canon is not None and prev_canon is not None and cur_canon[0] == prev_canon[0]:
            if cur_canon[2] is not None and prev_canon[2] is not None:
                base_level = min(cur_canon[2], prev_canon[2])
                jump_threshold = round(10.0 * (10**-base_level), 6)
            else:
                jump_threshold = 10
            delta = cur_canon[1] - prev_canon[1]
            if abs(delta) >= jump_threshold:
                events = _evt_re.findall(memo_text)
                if not events:
                    issues.append(
                        (
                            "balance_jump",
                            f"余额跳变 {_fmt_amount(prev_canon[1])}→{_fmt_amount(cur_canon[1])}"
                            f"（Δ{_fmt_amount(delta)}）无事件声明（修复者: settling）",
                        )
                    )
                else:
                    # 对账：声明事件净额须覆盖跳变（容差 max(跳变阈值, 20%)——
                    # 散文允许未声明的小额流动）；方向相反或量级悬殊 = 假声明。
                    # 事件逐条折算到同一标，标不同的（混合量纲）不计入净额。
                    net: float = 0.0
                    for kind, amt, _src in events:
                        ev_canon = currency_amount_canonical(amt, _currency_units)
                        if ev_canon is not None and ev_canon[0] == cur_canon[0]:
                            net += ev_canon[1] if kind == "收入" else -ev_canon[1]
                    if abs(delta - net) > max(jump_threshold, abs(delta) * 0.2):
                        issues.append(
                            (
                                "balance_jump",
                                f"余额跳变 {_fmt_amount(prev_canon[1])}→{_fmt_amount(cur_canon[1])}"
                                f"（Δ{_fmt_amount(delta)}）与事件净额 {_fmt_amount(net)} 对账不符"
                                "（修复者: settling）",
                            )
                        )
    return issues


def g4_cross_chapter(
    fps: list[str],
    rd: str | None = None,
    project_dir: str | None = None,
    repo_root: str | None = None,
) -> str:
    """G4 checker entry (signature aligned with the existing checker family)."""
    from shenbi.gates.shared import degrade, fail, load_facts_oracle, passed, resolve_input_path

    c: list[dict[str, Any]] = []
    mf: list[str] = []
    # #75: the registry tables are a cross-check layer, never the sole
    # truth — absence degrades to the prose-derived primary source, but the
    # degradation must be visible (WARN check, not silence).
    if project_dir:
        truth_dir = Path(project_dir) / "truth"
        for _rel in ("name_registry.md", "timeline.md", "prop_registry.md"):
            if not (truth_dir / _rel).is_file():
                log.warning("xc_registry_absent", table=_rel)
                c.append(
                    {
                        "id": "XC.registry",
                        "file": f"truth/{_rel}",
                        "s": GateStatus.WARN,
                        "r": (
                            "registry absent — cross-check layer degraded (prose-derived"
                            " primary still runs; name_registry seedable via"
                            " python -m shenbi.pipeline.registry_seeding, timeline/"
                            "prop_registry grow via settling increments)"
                        ),
                    }
                )
    # spec #80 F15: identity oracle（空种子≡缺席——R4-M2）
    _identity: dict[str, object] | None = None
    if project_dir:
        from shenbi.facts.enums import FactsDim

        _id_loaded = load_facts_oracle(project_dir, FactsDim.IDENTITY)
        if _id_loaded is not None:
            _fact = _id_loaded.identity()
            if _fact is not None:
                _identity = {
                    "narration_name": _fact.narration_name,
                    "from_ch": _fact.from_ch,
                    "aliases": list(_fact.aliases),
                }
        if _identity is None:
            c.append(
                {
                    "id": "XC.narration_name",
                    "file": "-",
                    "s": GateStatus.WARN,
                    "r": degrade(
                        "no_facts", "identity facts absent/empty", "F15 narration scan skipped"
                    ),
                }
            )

    # spec #80 T5: props facts oracle（空种子==缺席——R4-M2）；全分支审查：单次
    # 加载置循环外（原每章重读 props.json N 次），ctx 与 fp 无关一并前置
    _pf: dict[str, str] | None = None
    if project_dir:
        from shenbi.facts.enums import FactsDim

        _pf_loaded = load_facts_oracle(project_dir, FactsDim.PROPS)
        if _pf_loaded is not None:
            _pf = {k: v.owner for k, v in _pf_loaded.props().items()}
    ctx = CrossChapterContext(
        project_dir=Path(project_dir) if project_dir else None,
        registry_dir=(Path(project_dir) / "truth") if project_dir else None,
        props_facts=_pf,
        identity_fact=_identity,
    )

    for fp in fps or []:
        ch_path = Path(fp)
        if not ch_path.is_absolute() and rd:
            ch_path = Path(resolve_input_path(fp, rd))
        # spec #80 F15 快照豁免（rev2 M1）：pre-rev/snapshot = 修复前正史
        if "*pre-rev*" in fp or "pre-rev" in ch_path.name or "snapshot" in ch_path.name:
            continue
        if not ch_path.is_file():
            mf.append(f"G4.XC.not_found:{fp}")
            continue
        prev = prev_chapter_path(ch_path)
        ch_raw = chapter_no_raw(ch_path.name)
        ch_n = int(ch_raw) if ch_raw is not None else None
        memo = None
        if project_dir and ch_raw is not None:
            memo = Path(project_dir) / "plans" / f"chapter-{ch_raw}-plan.md"
        # 编号断档：N>1 而前章缺席 → 时间锚/POV 基线丢失，降级须可见
        if prev is None and ch_n is not None and ch_n > 1:
            log.warning("xc_prev_missing", chapter=ch_n)
            c.append(
                {
                    "id": "XC.prev_missing",
                    "file": fp,
                    "s": GateStatus.WARN,
                    "r": f"chapter-{ch_n - 1}.md absent — seam checks (POV/timeline) skipped for this chapter",
                }
            )
        _body = ch_path.read_text(encoding="utf-8")
        issues = check_cross_chapter(ch_path, prev, memo, ctx, cur_text=_body)
        # 相对锚：月名在场而全章无可解析锚 → 单调比较被静默跳过，须可见
        _month_named = re.search(r"(?:正|腊|冬|十一|十二|[一二三四五六七八九十\d]{1,2})月", _body)
        if _month_named and not chapter_all_anchors(_body):
            log.warning("xc_relative_anchor", file=fp)
            c.append(
                {
                    "id": "XC.relative_anchor",
                    "file": fp,
                    "s": GateStatus.WARN,
                    "r": "month names present but no absolute anchor parsed — relative-only timeline, monotonicity comparison skipped",
                }
            )
        if issues:
            mf.extend(f"G4.XC.{cid}:{ch_path.name}:{det}" for cid, det in issues)
        else:
            c.append({"id": "XC.clean", "file": fp, "s": GateStatus.PASS})
    if mf:
        return fail(
            "G4-cross-chapter",
            [{"id": "XC", "s": GateStatus.FAIL, "r": m} for m in mf],
            "chapter_split",
            mf,
        )
    return passed("G4-cross-chapter", c)
