"""G4 checker for shenbi-chapter-drafting."""

from __future__ import annotations
from shenbi.truth_format import find_hook_ids  # spec #85 T5
from shenbi.status import GateStatus
from collections.abc import Mapping, Sequence
from typing import Any
import math
import re
from dataclasses import dataclass
from pathlib import Path

from shenbi.pipeline.truth_index import read_character_card
from shenbi.text.voice_lexicon import (
    DEFAULT_VOICE_DENSITY_MIN,
    DEFAULT_VOICE_PRESENCE_MIN,
    catchphrases_from_card,
    distinct_voice_signals,
    load_domain_lexicon,
)

from shenbi.gates.shared import (
    FATIGUE_BASE,
    META_BLOCK_RE,
    META_NARRATIVE,
    chapter_word_floor,
    count_similes,
    chapter_no,
    chapter_no_raw,
    count_transition_words,
    degrade,
    fail,
    is_pure_chapter,
    load_facts_oracle,
    passed,
    read_genre_config,
    resolve_input_path,
    segment_sentences,
    strip_narrative_body,
    total_chars_md_text,
    word_count_md,
    strip_scene_markers,
    split_scenes,
    parse_scene_declarations,
    scene_hook_mismatches,
    is_scene_marker_line,
)
from shenbi.logging import get_logger
from shenbi.text.cjk import dialogue_char_ratio

log = get_logger(__name__)

#: spec #118 T1 旧键 deprecate 警告的每 config 路径去重（audit-T2/M-2——
#: 50 章回放曾 50 行重复；读侧 memo 无输出副作用，门行幂等不变）。
_VDM_DEPRECATE_SEEN: set[str | None] = set()


_HOOK_LEDGER_HEADING = re.compile(
    r"^#{1,3}\s*(?:Section\s*7.*|\d+[.、]\s*Hook Ledger.*|Hook Ledger.*|.*伏笔清单.*|.*钩子台账.*)$",
    re.MULTILINE | re.IGNORECASE,
)


def _extract_hook_ledger_section(plan_text: str) -> str:
    """Return the Hook Ledger section body (heading to next same-or-higher
    heading); empty string when the plan has no such section.
    """
    m = _HOOK_LEDGER_HEADING.search(plan_text)
    if m is None:
        return ""
    rest = plan_text[m.end() :]
    nxt = re.search(r"^#{1,3}\s+\S", rest, re.MULTILINE)
    return rest[: nxt.start()] if nxt else rest


#: 币值量词族——实体的末两字若落在该族（交易名实体「灯油四文」「灯油三文」
#: 的「四文」「三文」），不构成「短称」：金额尾与正文计数散文（馍四文半）
#: 无实体指称关系，短称匹配在此类后缀上必然伪命中（2026-10-29 ch25 实弹）
_CURRENCY_SUFFIX_CHARS = "文钱两银吊贯"

#: 量词短语族——实体的末两字若为「数字+量词」（注册物「酱熟肉一块」的
#: 「一块」），不构成「短称」：量词短语与正文一切计数用法（一方薄板/
#: 两张/三枚）无实体指称关系（束4 ch43 实弹 2026-11-05：正文「一块薄板」
#: 命中注册物「酱熟肉一块」后两字致伪报）。泛称名词后缀（木板类）**不在**
#: 此列——短称「骨哨」形是设计内匹配面（ch20 L230），收窄泛称名词即废
#: 短称设计（束4 木板撞名以正文改名消撞，非门收窄）。
_COUNTER_SUFFIX_RE = re.compile(
    r"^[一二三四五六七八九十百零两半双][块张枚只条支把颗粒串匹头件幅面根片叠]$"
)


#: 材料/包装类前置字——后缀短称紧跟其后时属"另一个复合词"（油纸包 ≠ 红纸包），
#: 不算引用（束8 ch49 实弹：『旧红纸包』尾短称命中『油纸包』）。窄集，只收
#: 常见包材/材料修饰字；功能字/动词（把/从/揣…）不在此集。
_COMPOUND_PREFIX_CHARS = frozenset("油皮纸布塑胶铁木竹石泥铜银锡麻棉绸缎瓷陶蜡漆")


def entity_in_text(entity: str, text: str) -> bool:
    """Three-form entity matcher (spec #80 T5 / plan R3-M2).

    Full key / the pre-``·`` stem of a disambiguated copy key / the last
    two chars of a >=3-char key (短称「骨哨」form, ch20 L230). A currency-
    amount suffix (四文/三文 family) or a numeral-classifier suffix
    (一块/两张 family) is NOT a short form — transaction- and quantity-
    named entities would otherwise collide with money/quantity-counting
    prose (ch25 / 束4 ch43 live fire).
    """
    if entity in text:
        return True
    stem = entity.split("·", 1)[0]
    if stem != entity and stem in text:
        return True
    suffix = entity[-2:]
    if any(ch in _CURRENCY_SUFFIX_CHARS for ch in suffix):
        return False
    if _COUNTER_SUFFIX_RE.match(suffix):
        return False
    return _suffix_short_form_hit(entity, suffix, text)


def _suffix_short_form_hit(entity: str, suffix: str, text: str) -> bool:
    """Boundary-aware last-two-chars short form (「骨哨」class).

    束8 ch49 live fire: entity 「旧红纸包」's 2-char suffix 「纸包」 matched
    the compound 「油纸包」 (老陈's ink wrapping) inside a hand-off paragraph —
    a false positive. Rule: a suffix occurrence counts only when it is
    (a) at a non-CJK boundary, or (b) preceded by an earlier char of the
    entity itself (「红纸包」 for 「旧红纸包」 — a legitimate tail form).
    A suffix embedded after a foreign char (油/牛皮/…) is a different compound.
    """
    if len(entity) < 3:
        return False
    earlier = set(entity[:-2])
    for m in re.finditer(re.escape(suffix), text):
        i = m.start()
        if i == 0:
            return True
        prev = text[i - 1]
        if not ("\u4e00" <= prev <= "\u9fff"):
            return True  # ASCII/punct boundary — standalone occurrence
        if prev in earlier:
            return True  # entity's own earlier char (「红纸包」 for 「旧红纸包」)
        if prev not in _COMPOUND_PREFIX_CHARS:
            return True  # function word / verb before a standalone noun (把骨哨/了纸包)
        # else: material/packaging modifier forming a different compound (油纸包)
    return False


def _handoff_paragraphs(text: str) -> list[str]:
    return [para for para in text.split("\n\n") if para.strip()]


#: 句切分（。！？；）——、与，为句内从句边界，不切（伤口用例「从灯座下抽出
#: 骨哨、这个你揣着」须保持一句）
_SENTENCE_SPLIT_RE = re.compile(r"[。！？；]")


def check_prop_handoffs(
    text: str,
    memo_text: str,
    props: dict[str, dict[str, str]],
    known_names: set[str] | None = None,
    owner_aliases: dict[str, set[str]] | None = None,
) -> list[str]:
    """F16 G4.cd — un-declared hand-off co-occurrence scan (spec #80 §4).

    Spec trigger is a THREE-part co-occurrence: 「非 owner 人名」+ facts 实体名
    + 交接动词（spec #80 plan R3/T5 wording）——a pronoun-only self-handling
    paragraph (POV-tight narration, 2026-10-29 ch25 live fire: 他从枕下抽出
    《鉴录》) carries no person-name element and must NOT trigger; the hard
    no-source rejection lives in the F16s settle state machine (T8).
    Paragraph-wide co-occurrence (audit-T5 M4): entity and verb may sit in
    different sentences of one paragraph. A paragraph naming the current
    owner (identity aliases count — same person) is owner-mediated (legal).
    The ``·``-stem memo exemption is family-wide (audit-T5 M5): a declared
    copy acquire also exempts the main-line key — inherent to the
    three-form matcher, accepted by plan R3-M2. ``known_names`` is the
    roster against which「非 owner 人名」is judged (production wires
    owners ∪ identity names ∪ name_registry 名列; owners-only when absent
    — degradation visible, settle F16s remains the hard line).
    """
    from shenbi.gates.g4.chapter_planning import parse_prop_declarations
    from shenbi.gates.shared import TRANSFER_VERBS

    declared_stems: set[str] = {
        prop.split("·", 1)[0]
        for prop, op, _frm, _to in parse_prop_declarations(memo_text)
        if op in ("transfer", "acquire", "lose")
    }
    owners = {info.get("owner", "") for info in props.values()} - {""}
    roster = (known_names or set()) | owners
    alias_map = owner_aliases or {}
    issues: list[str] = []
    paragraphs = _handoff_paragraphs(text)
    for prop, info in props.items():
        owner = info.get("owner", "")
        stem = prop.split("·", 1)[0]
        owner_side = {owner} | alias_map.get(owner, set())
        non_owner_names = roster - owner_side
        for para in paragraphs:
            if not entity_in_text(prop, para):
                continue
            if not any(v in para for v in TRANSFER_VERBS):
                continue
            if any(n in para for n in owner_side):
                continue  # owner-mediated paragraph — legal
            if stem in declared_stems:
                continue  # declared (or copy-key family declared)
            if not any(n in para for n in non_owner_names):
                continue  # 人名要件不满足（纯代词/未入册行为人）——settle F16s 兜底
            # 句级实体+动词共现（2026-10-29 ch25 实弹二撞校准）：段落级合并把
            # 「他在私账上写下。…二十二文半还了老周」这类跨句付钱误判成交账
            # ——交接动词的宾语必须是实体本身（同句），人名要件仍为段级
            _sentence_hit = False
            for _sent in _SENTENCE_SPLIT_RE.split(para):
                if entity_in_text(prop, _sent) and any(v in _sent for v in TRANSFER_VERBS):
                    _sentence_hit = True
                    break
            if not _sentence_hit:
                continue
            issues.append(
                f"cd.prop_handoff:「{prop}」交接语境（物象+交接动词共现，"
                f"owner「{owner}」不在场）无备忘声明——正文为唯一真值源，"
                "核实后补声明或修正 facts（修复者: planning+settling）"
            )
            break  # one report per entity
    return issues


_COUNTER_DECL_RE = re.compile(
    r"^[-*]\s*计数[：:]\s*(\S+)\s+(\d+)\s*\+\s*(\d+)\s*$", re.MULTILINE
)  # spec #83 T9: N+M 全形态（r5 回放：旧 +1-only 全语料 9 条仅捕 2、+0 六章全盲）


def _re_total(word: str) -> re.Pattern[str]:
    # audit-T11 I1: 自然 prose 总数形是「N个名字」——正则须含 个；
    # 个? 可选形兼容无 个 变体（与 ordinal 工厂一致，spec rev2 M2）
    return re.compile(rf"([一二两三四五六七八九十百千\d]{{1,5}})个?{word}")


def _re_ordinal(word: str) -> re.Pattern[str]:
    return re.compile(rf"第([一二两三四五六七八九十百千\d]{{1,5}})个?{word}")


_ORDINAL_RE = re.compile(r"第([一二两三四五六七八九十百千\d]{1,5})个名字")


def parse_counter_declarations(memo_text: str) -> list[tuple[str, int, int]]:
    """Parse ``- 计数: <名> N+M`` lines (spec #80 F17 / spec #83 T9 N+M).

    Returns ``(name, base, delta)`` triples — the declared FINAL value is
    base + delta. Signatures changed from the #80 2-tuple form; both
    in-module callers (:222 collect / :621 unknown-check) updated with it.
    """
    out: list[tuple[str, int, int]] = []
    for m in _COUNTER_DECL_RE.finditer(memo_text):
        try:
            out.append((m.group(1), int(m.group(2)), int(m.group(3))))
        except ValueError:
            continue
    return out


#: 中性默认空表：题材计数锚词由 genre-config domain_lexicon.counter_anchors 注入。
_ANCHORED_COUNTERS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}


def check_counter_reconciliation(
    text: str,
    memo_text: str,
    counters: dict[str, dict[str, int]],
    *,
    fp: str = "",
    counter_anchors: Sequence[Any] | None = None,
) -> list[str]:
    """F17/#83 T9 — counter reconciliation: N+M parsing + three FAIL arms.

    Arms (r5 corpus-replay verdicts):
    ② cd.counter.plan_conflict — same counter declared with MUTUALLY
       EXCLUSIVE finals (ch28 :88 4+0 vs :100 4 +1 -> {4,5});
    ③ cd.counter.base_mismatch — each declaration's base != facts current
       value at check time (drafting reads the pre-increment present;
       replaces the #80 ``declared != facts+1`` judgment which false-red
       all six +0 chapters);
    ④ cd.counter.prose_mismatch — totals/ordinals must co-occur IN THE SAME
       SENTENCE with a registered anchor word (鉴录名数 -> 《鉴录》/鉴录) and
       the prose face is strip_narrative_body'd (POST self-row excluded);
       allowed set = {facts} ∪ declared finals.
    """
    from shenbi.gates.g4.cross_chapter import cn_amount
    from shenbi.gates.shared import strip_narrative_body

    def _amount(raw: str) -> int | None:
        # 两 (colloquial 2) is outside cn_amount's vocabulary — normalize
        return cn_amount("二" + raw[1:] if raw.startswith("两") else raw)

    # 锚词注册来自 genre-config domain_lexicon.counter_anchors（中性默认空表；
    # 未映射计数器跳 prose 面）
    _anchored_counters: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = dict(
        _ANCHORED_COUNTERS
    )
    for _rule in counter_anchors or ():
        if isinstance(_rule, Mapping):
            _name = str(_rule.get("counter", "")).strip()
            _family = tuple(str(w) for w in (_rule.get("family") or ()))
            _anchors = tuple(str(w) for w in (_rule.get("anchors") or ()))
        else:
            _name = str(getattr(_rule, "counter", "")).strip()
            _family = tuple(str(w) for w in (getattr(_rule, "family", ()) or ()))
            _anchors = tuple(str(w) for w in (getattr(_rule, "anchors", ()) or ()))
        if _name:
            _anchored_counters[_name] = (_family, _anchors)
    issues: list[str] = []
    decls: dict[str, list[tuple[int, int]]] = {}
    for name, base, delta in parse_counter_declarations(memo_text):
        decls.setdefault(name, []).append((base, delta))
    _detail_fp = f":{fp}" if fp else ""
    for name, pairs in decls.items():
        info = counters.get(name)
        if info is None:
            continue  # unknown counter — flagged at the call site (C1 wiring)
        facts_val = int(info.get("value", 0))
        finals = {b + d for b, d in pairs}
        if len(finals) > 1:
            issues.append(
                f"cd.counter.plan_conflict{_detail_fp}:「{name}」多条声明终值互斥"
                f" {{{', '.join(str(x) for x in sorted(finals))}}}——计划内部矛盾"
                "（修复者: planning 对齐口径）"
            )
        for base, _delta in pairs:
            if base != facts_val:
                issues.append(
                    f"cd.counter.base_mismatch{_detail_fp}:「{name}」声明基值 {base}"
                    f" ≠ facts 现值 {facts_val}（check 时点）——计数链断裂"
                    "（修复者: planning+settling 对齐）"
                )
        anchored = _anchored_counters.get(name)
        if not anchored:
            continue  # no word family mapped — prose faces skip (M1)
        family, anchors = anchored
        allowed = {facts_val} | finals
        body = strip_narrative_body(text)
        sentences = _SENTENCE_SPLIT_RE.split(body)
        for word in family:
            for sent in sentences:
                if not any(a in sent for a in anchors):
                    continue  # 同句锚定（r5：ch30 船单/修辞双误红由此排除）
                for m in _re_total(word).finditer(sent):
                    amount = _amount(m.group(1))
                    if amount is None or amount in allowed:
                        continue
                    issues.append(
                        f"cd.counter.prose_mismatch{_detail_fp}:「{name}」正文总数"
                        f"「{m.group(0)}」={amount} ∉ {{{', '.join(str(x) for x in sorted(allowed))}}}"
                        "——总数与计数链互斥（修复者: drafting）"
                    )
                for m in _re_ordinal(word).finditer(sent):
                    amount = _amount(m.group(1))
                    if amount is None:
                        continue
                    declared_final = max(finals) if finals else None
                    if declared_final is not None and amount != declared_final:
                        issues.append(
                            f"cd.counter.prose_mismatch{_detail_fp}:「{name}」正文序数"
                            f"「{m.group(0)}」={amount} ≠ 声明终值 {declared_final}"
                            "——序数与声明错位（修复者: drafting）"
                        )
    return issues


def check_hook_fulfillment(plan_path: Path, chapter_path: Path) -> list[str]:
    """G4.cd.hook_fulfillment: Verify plan-declared hooks appear in chapter body.

    Extracts hook IDs from plan Section 7 (Hook Ledger) and searches
    for their presence in the chapter prose.

    Args:
        plan_path: Path to the chapter plan markdown file.
        chapter_path: Path to the chapter markdown file.

    Returns:
        List of issue strings. Empty if all hooks are fulfilled or plan
        is missing/has no hooks.
    """
    if not plan_path.exists():
        return []

    plan_text = plan_path.read_text(encoding="utf-8")
    chapter_text = chapter_path.read_text(encoding="utf-8")

    # F749 (spec #39 T11): scan ONLY the Hook Ledger section (docstring's
    # declared "Section 7") — IDs elsewhere in the plan are not requirements.
    section = _extract_hook_ledger_section(plan_text)
    # spec #85 T5 (r9 收编): symmetric full-family swap — both extraction sides
    # use the same canon-normalized finder, so plan_hooks - chapter_hooks keeps
    # its semantics while the MH01 un-hyphenated form becomes visible (guard
    # strengthening) and non-hook ALL-CAPS tokens (KR-1/BR-01/AC-001) leave
    # the fulfillment domain (tightening, characterized).
    plan_hooks = set(find_hook_ids(section)) if section else set()
    chapter_hooks = set(find_hook_ids(chapter_text))

    missing = plan_hooks - chapter_hooks
    if missing:
        return [
            f"G4.cd.hook_unfulfilled: plan requires hooks {sorted(missing)}（canon 归一形，原文可能为 MH-003 形） "
            f"but none found in chapter body"
        ]
    return []


def check_chapter_title(title: str, previous_titles: dict[str, int]) -> list[str]:
    """G4.cd.title: Validate chapter title quality.

    Checks:
    - No chapter numbers in title
    - No duplicate titles
    - No day-of-week labels (WARN, not HARD)
    """
    issues = []

    # HARD FAIL: Chapter number in title
    if re.search(r"第\d+章", title):
        issues.append(
            "G4.cd.title:contains_chapter_number -- "
            "title must not include chapter number (SKILL.md「章节标题不要包含章节号」)"
        )

    # HARD FAIL: Duplicate title
    if title in previous_titles:
        issues.append(
            f"G4.cd.title:duplicate_of_ch{previous_titles[title]} -- title '{title}' already used"
        )

    # WARN: Day-of-week or date label
    day_pattern = re.compile(
        r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
        r"周[一二三四五六日])"
    )
    if day_pattern.search(title):
        issues.append(
            "G4.cd.title:day_label_instead_of_thematic_name -- "
            "prefer thematic 1-4 character name over date label"
        )

    return issues


# F415-0815 (C28 R3b): in-process (path, mtime_ns, size) fingerprint
# memoization. Production G4 runs are subprocess-per-call (cold per spawn) —
# the cache serves in-process multi-file callers (g5.5's embedded gate_G4
# loop, tests) and future in-process gate invocation. Failures are never
# cached; verdicts stay idempotent under the stat key. One slot per path:
# each rewrite replaces the entry, so the cache is bounded by the number
# of distinct files (no unbounded growth across chapter rewrites).
_FINGERPRINT_CACHE: dict[str, tuple[tuple[int, int], frozenset[int]]] = {}


def _fingerprint_of(path: Path) -> frozenset[int]:
    """Fingerprint of a chapter file, memoized per path under (mtime_ns, size)."""
    try:
        st = path.stat()
        slot = _FINGERPRINT_CACHE.get(str(path))
        if slot is not None and slot[0] == (st.st_mtime_ns, st.st_size):
            return slot[1]
        fp = frozenset(_text_fingerprint(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError) as e:
        log.warning("file_read_failed", file=str(path), error=str(e))
        return frozenset()
    _FINGERPRINT_CACHE[str(path)] = ((st.st_mtime_ns, st.st_size), fp)
    return fp


def _text_fingerprint(text: str, min_len: int = 50) -> set[int]:
    """Build a set of paragraph hashes for content overlap comparison."""
    body = re.sub(r"^---.*?---", "", text, flags=re.DOTALL)
    paragraphs = body.split(chr(10) + chr(10))
    hashes: set[int] = set()
    for p in paragraphs:
        p = p.strip()
        if not p or p.startswith("#") or p.startswith(">"):
            continue
        if "PRE_WRITE_CHECK" in p or "POST_WRITE_SELF_CHECK" in p:
            continue
        cjk = len(re.findall(r"[一-鿿]", p))
        if cjk >= min_len:
            hashes.add(hash(p))
    return hashes


def _check_protagonist_presence(
    text: str,
    protagonist_names: list[str],
    threshold: int = 3,
) -> list[str]:
    """G4.cd.protagonist_presence: verify protagonist appears >= threshold times.

    Args:
        text: Chapter prose text.
        protagonist_names: List of protagonist names/pronouns to search for.
        threshold: Minimum required occurrences.

    Returns:
        List of issue strings (empty if check passes).
    """
    total = sum(text.count(name) for name in protagonist_names)
    # spec #118 T3 裁定 B：名字（非裸代词）单独 ≥1——堵「代词撑满门」面；
    # POV 声明替代走实现取 ≥1 简单面（spec 声明）。
    pronouns = {"他", "她", "它"}
    name_roster = [n for n in protagonist_names if n not in pronouns]
    issues: list[str] = []
    if total < threshold:
        issues.append(
            f"G4.cd.protagonist_absent: protagonist appears {total} times (threshold: {threshold})"
        )
    if name_roster and not any(text.count(n) for n in name_roster):
        issues.append(
            "G4.cd.protagonist_name_absent: 名字（非代词）0 次出现——代词不可撑门（spec #118 T3）"
        )
    return issues


#: The protagonist card, relative to the project directory. Gate output names
#: it in this form.
_PROTAGONIST_CARD = "characters/protagonist.md"


def _protagonist_root(project_dir: str | None, project_root: Path, chapter_path: Path) -> Path:
    """Single resolution of the directory that holds ``characters/protagonist.md``.

    Same base as voice_density: an explicit ``project_dir`` wins. Without one,
    the chapter's project root, with a chapter under ``chapters/`` resolving to
    that directory's parent.
    """
    if project_dir:
        return Path(project_dir)
    if chapter_path.parent.name == "chapters":
        return chapter_path.parent.parent
    return project_root


def _load_protagonist_names(project_dir: str) -> list[str]:
    """Load protagonist names from character design files.

    Empty when the card is absent and also when it is there but
    ``read_character_card`` cannot read it; the caller tells the two apart by
    checking whether the file exists.
    """
    root = Path(project_dir)
    protag = root / _PROTAGONIST_CARD
    if not protag.exists():
        return []
    card = read_character_card(root, protag)
    if card is None:
        return []
    names = [card.name]
    # Always include common pronoun
    if "他" not in names:
        names.append("他")
    return names


def ending_archetype_of(text: str, ending_archetypes: Sequence[Any] | None = None) -> str | None:
    """Closing-archetype classifier (spec #82 T4, shared by the rotation
    sentinel and the audit-context ending-history producer).

    The closing window is prose-based: callers feed raw chapter files whose
    tails are META POST self-check blocks (digit-heavy word-count lines) —
    classifying the raw tail called every real chapter 数字收束 (PR #263).
    Configured ``domain_lexicon.ending_archetypes`` rules are prepended and
    checked before the genre-neutral built-ins.
    """
    tail = strip_narrative_body(text)[-220:]
    for _rule in ending_archetypes or ():
        if isinstance(_rule, Mapping):
            _name = str(_rule.get("name", "")).strip()
            _pattern = str(_rule.get("pattern", ""))
        else:
            _name = str(getattr(_rule, "name", "")).strip()
            _pattern = str(getattr(_rule, "pattern", ""))
        if not _name or not _pattern:
            continue
        try:
            if re.search(_pattern, tail):
                return _name
        except re.error:
            continue
    if len(re.findall(r"\d+", tail)) >= 2:
        return "数字收束"
    if re.search(r"呢？\s*$", tail, re.M):
        return "呢？自嘲"
    if re.search(r"他在心里.{0,12}一遍", tail):
        return "心里复述"
    if re.search(r"这一(笔|夜|章)", tail):
        return "复述起手"
    # spec #118 T6 扩表（≤4 形态，vol1 47 None 采样归纳 2026-11-20——实跑
    # 分布 未答回避 10/落笔收束 10/景物余韵 4/未答问句 4；扩后 None
    # 19/50=38%<50% 停手线（replay-T7 权威数；与离线预估 16 的差异=分支序
    # ch47/50 双匹配落笔先占＋离线景物窗过宽 ch16）。序 load-bearing：问句
    # 收尾最具体先判→回避→落笔→景物（ch47/50 同中落笔与景物两形，序换
    # 则翻面——audit-T7/⚠️-2）；逐形来源章号清单入 task-7-report）：
    if re.search(r"？\s*$", tail[-40:].rstrip()):
        return "未答问句"  # 实跑成员 ch4/10/29/36
    if re.search(r"(没答|没说破|没再问|没敢往下|悬着|没落)", tail[-100:]):
        return "未答回避"  # 实跑 10 章：ch1/7/14/15/21/22/25/38/39/48
    if re.search(r"(记下|写下|写完|落笔|搁在|合上|添了|画了|翻开|记完|抄下|抄完)", tail[-60:]):
        return "落笔收束"  # 实跑 10 章：ch3/8/18/26/27/32/45/46/47/50
    if re.search(r"(雪落|灯光|光还|灯还|影子|更鼓|天亮|月|雨)", tail[-50:]) and not re.search(
        r"[：？」]\s*$", tail[-50:]
    ):
        return "景物余韵"  # 实跑成员 ch5/19/30/44（audit-T7/M-1 修正；月/雨＋句读/对白收尾排除）
    return None


def _spec82_hook_rotation(
    content: str,
    pf_name: str,
    project_dir: str | None,
    memo_text: str | None,
    mf: list[str],
    c: list[dict[str, Any]],
) -> None:
    """Spec #82 T4: 七型钩轮换门 + 收尾多样性哨兵（读 T0 快照+章文件）.

    Rotation (FAIL): consecutive same 章尾钩型 across two chapters — the
    seed's 「轮换使用，连续两章不得同型」 (outline-example.md:1178), previously
    unenforced. Absent labels (pre-v4 chapters) skip; no history skips.
    Ending diversity (WARN): closing-archetype pattern firing three chapters
    in a row — 数字收束 first (>=2 digit runs in the closing window).
    """
    from shenbi.gates.g4.chapter_planning import declared_history

    n = chapter_no(pf_name)
    if n is None or not project_dir:
        return
    hist = declared_history(project_dir)
    _lexicon = load_domain_lexicon(project_dir)
    _ending_rules = _lexicon.ending_archetypes

    cur: str | None = None
    if memo_text is not None:
        mm = re.search(r"^章尾钩型[：:]\s*(\S+)", memo_text, re.M)
        cur = mm.group(1).strip() if mm else None
    prev = (hist.get(n - 1) or {}).get("章尾钩型")
    if cur and prev and cur == prev:
        mf.append(
            f"G4.cd.hook_type_rotation:ch{n}:{cur} 连续两章同型"
            f"（种子七型「轮换使用，连续两章不得同型」；修复者: planning——换型收束）"
        )

    archetypes: list[str | None] = []
    for k in (n - 2, n - 1):
        chp = Path(project_dir) / "chapters" / f"chapter-{k}.md"
        archetypes.append(
            ending_archetype_of(chp.read_text(encoding="utf-8"), _ending_rules)
            if chp.is_file()
            else None
        )
    cur_arch = ending_archetype_of(content, _ending_rules)
    archetypes.append(cur_arch)
    if cur_arch is not None and archetypes[0] == cur_arch and archetypes[1] == cur_arch:
        c.append(
            {
                "id": "G4.cd.ending_diversity",
                "file": pf_name,
                "s": GateStatus.WARN,
                "r": f"连续 3 章「{cur_arch}」同型收尾（收尾多样性哨兵——数字收束第一原型；修复者: drafting）",
            }
        )


# spec #71 golden-slot line predicates (compiled once at module level —
# loop-body definitions trip ruff B023; hoisted out of main by spec #89 T1).
_GOLDEN_PRE_RE = re.compile(r"^\s*-\s*本章金句位\s*[:：]\s*(.*)$", re.MULTILINE)
_GOLDEN_POST_RE = re.compile(r"^\s*-\s*\[.\]\s*金句位\s*[:：]\s*(.+)$", re.MULTILINE)
_EMPTY_VALUES = frozenset({"", "无", "N/A", "待定"})


@dataclass
class CheckContext:
    """Per-chapter inputs assembled once at loop top (spec #89 T1).

    Facts oracles are project-level (loaded once before the loop); everything
    else is per-file. The project_dir-base plan/memo is read exactly once as
    ``memo_text`` (four scattered memo re-reads collapse here). The scene-hook
    rd-or-project_root plan keeps its own resolution (F407 order) as
    ``scene_hook_plan_text`` — a DIFFERENT file when rd != project_dir; the
    two bases must not be unified (plan review C1).
    """

    fp: str
    pf: Path
    content: str
    wc: int
    chapter_no: int | None
    memo_text: str | None
    memo_v2: bool
    memo_v3: bool
    scene_hook_plan_text: str | None
    project_root: Path
    total: int
    narrative: str
    paragraphs: list[str]
    pre_block: re.Match[str] | None
    post_block: re.Match[str] | None
    props_facts: dict[str, dict[str, str]] | None
    counters_facts: dict[str, dict[str, int]] | None
    known_names: set[str] | None
    owner_aliases: dict[str, set[str]]
    project_dir: str | None
    rd: str | None


def _load_cd_oracles(
    project_dir: str | None,
) -> tuple[
    dict[str, dict[str, str]] | None,
    dict[str, dict[str, int]] | None,
    set[str] | None,
    dict[str, set[str]],
]:
    """Spec #80 T5 F16 oracle load — facts absent/empty => WARN-visible skip."""
    props_facts: dict[str, dict[str, str]] | None = None
    counters_facts: dict[str, dict[str, int]] | None = None
    known_names: set[str] | None = None
    owner_aliases: dict[str, set[str]] = {}
    if project_dir:
        from shenbi.facts.enums import FactsDim

        loaded = load_facts_oracle(project_dir, FactsDim.PROPS)
        if loaded is not None:
            props_facts = {k: {"owner": v.owner} for k, v in loaded.props().items()}
        # spec #80 T7 F17: counters oracle（空种子≡缺席，R4-M2）
        cn_loaded = load_facts_oracle(project_dir, FactsDim.COUNTERS)
        if cn_loaded is not None:
            counters_facts = {k: {"value": v.value} for k, v in cn_loaded.counters().items()}
        # F16「非 owner 人名」roster（2026-10-29 实弹校准）：owners ∪ identity
        # 叙事名+别名 ∪ name_registry 名列；主角别名同时计入 owner-side
        known_names = {info.get("owner", "") for info in (props_facts or {}).values()} - {""}
        id_loaded = load_facts_oracle(project_dir, FactsDim.IDENTITY)
        if id_loaded is not None:
            idf = id_loaded.identity()
            if idf is not None:
                known_names |= {idf.narration_name, *idf.aliases}
                owner_aliases[idf.narration_name] = set(idf.aliases)
        nr = Path(project_dir) / "truth" / "name_registry.md"
        if nr.is_file():
            for line in nr.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^\|([^|]+)\|\s*([^|]+?)\s*\|", line)
                if not m:
                    continue
                cat, name = m.group(1).strip(), m.group(2)
                if cat in ("类别", "---", ":---") or name in ("名", "---"):
                    continue
                # 控制行不是角色注册（代词白名单的「他」入 roster 后人名要件被
                # 代词恒满足；禁用名的「灯」同理）＋裸代词永不入册
                if cat in ("代词白名单", "禁用名") or name in ("他", "她", "它", "我", "你"):
                    continue
                known_names.add(name)
    return props_facts, counters_facts, known_names, owner_aliases


def _build_check_context(
    fp: str,
    pf: Path,
    rd: str | None,
    project_dir: str | None,
    props_facts: dict[str, dict[str, str]] | None,
    counters_facts: dict[str, dict[str, int]] | None,
    known_names: set[str] | None,
    owner_aliases: dict[str, set[str]],
) -> CheckContext:
    """Assemble the per-chapter context once (spec #89 T1, dependency-closed)."""
    content = pf.read_text(encoding="utf-8")
    wc = word_count_md(str(pf))
    ch_raw = chapter_no_raw(Path(fp).name)
    memo_text: str | None = None
    memo_path: Path | None = None
    if project_dir and ch_raw is not None:
        memo_path = Path(project_dir) / "plans" / f"chapter-{ch_raw}-plan.md"
        if memo_path.is_file():
            memo_text = memo_path.read_text(encoding="utf-8")
    # spec #48 C34 (F407): project_root resolution order = explicit project_dir
    # param (if it carries genre-config) > genre-config ancestor walk > pf.parent.
    candidates: list[Path] = []
    if project_dir:
        candidates.append(Path(project_dir))
    walk = pf.parent
    while walk.parent != walk and not (walk / "genre-config.json").exists():
        walk = walk.parent
    candidates.append(walk if (walk / "genre-config.json").exists() else pf.parent)
    project_root = next(
        (cdir for cdir in candidates if (cdir / "genre-config.json").exists()),
        candidates[-1],
    )
    # scene-hook plan keeps its own rd-or-project_root base (plan review C1).
    scene_hook_plan_text: str | None = None
    if ch_raw is not None and (rd or project_root):
        plan_base = Path(rd) if rd else Path(project_root)
        plan_path = plan_base / "plans" / f"chapter-{ch_raw}-plan.md"
        if plan_path.is_file():
            scene_hook_plan_text = plan_path.read_text(encoding="utf-8")
    total = total_chars_md_text(content)
    narrative = strip_narrative_body(content)
    # paragraph surface: strip HOOK ledger blocks, META blocks, scene markers
    # (canary #12 / probe #39: machine markup must not become the "last
    # paragraph" for the end-hook window).
    content_for_prose = re.sub(r"<!--HOOK-BEGIN-->.*?<!--HOOK-END-->", "", content, flags=re.DOTALL)
    content_for_prose = META_BLOCK_RE.sub("", content_for_prose)
    content_for_prose = strip_scene_markers(content_for_prose)
    paragraphs = [p.strip() for p in content_for_prose.split("\n\n") if p.strip()]
    pre_block = re.search(r"## PRE_WRITE_CHECK.*?(?=## |# |<!--META|\Z)", content, re.DOTALL)
    post_block = re.search(r"## POST_WRITE_SELF_CHECK.*?(?=## |# |<!--META|\Z)", content, re.DOTALL)
    # spec #76/#78 plan_format detection on the single memo read (v3 ⊇ v2,
    # #78; v4 ⊇ v3, spec #82) — v[2-9] gate must not let v[3-9] hit v2.
    memo_v2 = bool(
        memo_text is not None
        and re.search(r"^plan_format[：:]\s*v[2-9]\s*$", memo_text, re.MULTILINE)
    )
    memo_v3 = bool(
        memo_v2
        and memo_text is not None
        and re.search(r"^plan_format[：:]\s*v[3-9]\s*$", memo_text, re.MULTILINE)
    )
    return CheckContext(
        fp=fp,
        pf=pf,
        content=content,
        wc=wc,
        chapter_no=chapter_no(pf.name),
        memo_text=memo_text,
        memo_v2=memo_v2,
        memo_v3=memo_v3,
        scene_hook_plan_text=scene_hook_plan_text,
        project_root=project_root,
        total=total,
        narrative=narrative,
        paragraphs=paragraphs,
        pre_block=pre_block,
        post_block=post_block,
        props_facts=props_facts,
        counters_facts=counters_facts,
        known_names=known_names,
        owner_aliases=owner_aliases,
        project_dir=project_dir,
        rd=rd,
    )


def _check_prop_handoff(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #80 T5 F16 — 物象交接共现."""
    # ── spec #80 T5 F16 G4.cd — 正文无源交付拍（per-chapter）──
    if ctx.props_facts is None:
        c.append(
            {
                "id": "cd.prop_handoff",
                "file": ctx.fp,
                "s": GateStatus.WARN,
                "r": degrade("no_facts", "props facts absent/empty", "hand-off scan skipped"),
            }
        )
    else:
        # 束8 实弹（2026-11-09，ch49）：扫描面须剔除 META 块——PRE_WRITE_CHECK
        # 的任务复述行（「把…班期表逐条对勘，补出…交上去」）含物象+交接动词+
        # 人名，raw 面 4 假阳性 vs strip_narrative_body 后 0（其余内容检查同
        # 口径：#86 候选「检查器表面比真值面宽」）。正文为真值源。
        for issue in check_prop_handoffs(
            strip_narrative_body(ctx.content),
            ctx.memo_text or "",
            ctx.props_facts,
            ctx.known_names,
            ctx.owner_aliases,
        ):
            mf.append(f"G4.{issue}")


def _check_counters(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #80 T7 F17 — 计数器三方对账."""
    # ── spec #80 T7 F17 — 计数器三方对账（激活判定在调用点，R3-M1）──
    # M1（audit-T7）：计数名→prose 词族映射（未映射计数器跳过 prose 面，
    # 多计数器不串扰）；M2：鉴录名数=那罕添加名口径（R2-I4a）——ch17 全书
    # 口径靠 no_decl 跳过，backfill 范围钉 ch9-only（T13）
    if ctx.counters_facts is None:
        c.append(
            {
                "id": "cd.counter",
                "file": ctx.fp,
                "s": GateStatus.WARN,
                "r": degrade("no_facts", "counters facts absent/empty", "reconciliation skipped"),
            }
        )
    else:
        _memo_decls = parse_counter_declarations(ctx.memo_text) if ctx.memo_text else []
        if not _memo_decls:
            c.append(
                {
                    "id": "cd.counter",
                    "file": ctx.fp,
                    "s": GateStatus.WARN,
                    "r": degrade(
                        "no_decl",
                        "memo declares no counters this chapter",
                        "reconciliation not activated",
                        visible=False,
                        tail=" (legacy-memo compat, ch17-class false-red guard)",
                    ),
                }
            )
        else:
            _unknown = {n for n, _b, _d in _memo_decls} - set(ctx.counters_facts)
            for _u in sorted(_unknown):
                mf.append(
                    f"G4.cd.counter:{ctx.fp}:「{_u}」备忘声明了 facts 未种子的计数器"
                    "——先补 facts 种子（修复者: settling）"
                )
            # spec #83 T9: id-first 发射（r5.3 铁律——path-first 形态使
            # check_id() 提取失效、shadow 静默失灵）
            _lexicon = load_domain_lexicon(ctx.project_dir or ctx.project_root)
            mf.extend(
                f"G4.{issue}"
                for issue in check_counter_reconciliation(
                    ctx.content,
                    ctx.memo_text or "",
                    ctx.counters_facts,
                    fp=ctx.fp,
                    counter_anchors=_lexicon.counter_anchors,
                )
            )


def _check_balance_drift(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #83 T6 余额锚 + 来历锚."""
    # ── spec #83 T6 余额锚（§10 行 8/9，shadow 起 L-D）──
    # 取数：truth/particle_ledger.md check 时点现值（单一信源，不扫前章正文）；
    # 缺席 → WARN 可见 skip（F16/F17 facts 三律同款）。
    _ledger_path = (
        Path(ctx.project_dir) / "truth" / "particle_ledger.md" if ctx.project_dir else None
    )
    _ledger_text = (
        _ledger_path.read_text(encoding="utf-8")
        if _ledger_path and _ledger_path.is_file()
        else None
    )
    if _ledger_text is None:
        c.append(
            {
                "id": "cd.balance_value_drift",
                "file": ctx.fp,
                "s": GateStatus.WARN,
                "r": degrade("no_ledger", "particle_ledger.md absent", "balance anchor skipped"),
            }
        )
    else:
        from shenbi.gates.g4.post_declarations import (
            check_balance_value_drift,
            parse_ledger_current_value,
            parse_spend_events,
        )

        _lexicon_bal = load_domain_lexicon(ctx.project_dir or ctx.project_root)
        _bal_fails, _bal_warns = check_balance_value_drift(
            ctx.content,
            parse_ledger_current_value(_ledger_text, _lexicon_bal.currency_units),
            spend_events=parse_spend_events(ctx.memo_text or "", _lexicon_bal.currency_units),
            currency_units=_lexicon_bal.currency_units,
        )
        for _bf in _bal_fails:
            _bf_id, _bf_detail = _bf.split(":", 1)
            mf.append(f"G4.{_bf_id}:{ctx.fp}:{_bf_detail}")
        for _bw in _bal_warns:
            c.append(
                {"id": "cd.balance_value_drift", "file": ctx.fp, "s": GateStatus.WARN, "r": _bw}
            )
    # spec #83 T6 来历锚（WARN-only 人工裁决面——存量缺列跳过；与 ledger
    # 缺席无依赖，audit-T11 I1 清偿：原嵌 ledger-else 会在 particle_ledger
    # 缺席时静默不跑）
    _reg_path = Path(ctx.project_dir) / "truth" / "prop_registry.md" if ctx.project_dir else None
    if _reg_path and _reg_path.is_file():
        from shenbi.gates.g4.post_declarations import check_provenance_anchor

        for _pv in check_provenance_anchor(ctx.content, _reg_path.read_text(encoding="utf-8")):
            c.append({"id": "cd.provenance_anchor", "file": ctx.fp, "s": GateStatus.WARN, "r": _pv})


def _check_pre_block(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """PRE_WRITE_CHECK presence."""
    # PRE_WRITE_CHECK
    if "## PRE_WRITE_CHECK" not in ctx.content:
        mf.append(f"G4.pre_check:{ctx.fp}")
    else:
        c.append({"id": "G4.pre_check", "file": ctx.fp, "s": GateStatus.PASS})


def _check_post_block(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """POST_WRITE_SELF_CHECK presence + spec #83 T1 引句两臂门."""
    # POST_WRITE_SELF_CHECK
    if "## POST_WRITE_SELF_CHECK" not in ctx.content:
        mf.append(f"G4.post_check:{ctx.fp}")
    else:
        c.append({"id": "G4.post_check", "file": ctx.fp, "s": GateStatus.PASS})
        # spec #83 T1: POST 声明引句两臂门（执法两行；WARN 臂进 c 列表交评审）。
        # FAIL 项 id-first 发射（check_id() 按串首提取）；消费点走既有
        # _shadow_route_g4 路径（§10 前提满足——经 :4333/:4016/:1387 自然 demote）。
        from shenbi.gates.g4.post_declarations import check_post_quote_verbatim

        _pq_fails, _pq_warns = check_post_quote_verbatim(ctx.content)
        for _pq_f in _pq_fails:
            _pq_id, _pq_detail = _pq_f.split(":", 1)
            mf.append(f"G4.{_pq_id}:{ctx.fp}:{_pq_detail}")
        for _w in _pq_warns:
            c.append(
                {"id": "cd.post_quote_verbatim", "file": ctx.fp, "s": GateStatus.WARN, "r": _w}
            )


#: 转折词 per-1000 密度封顶（spec #118 T4 裁定 B；绝对阈 max(5, wc//1000) 退役）。
#: vol1 定标（B5——跨书重跑复核）：50 纯章形 gate-caliber 实测（word_count_md
#: 叙事体 CJK 分母＋strip_narrative_body 计数面，2026-11-20 replay-baseline 同源）
#: median=0.000/P95≈0.36/max=0.809 → 取 1.0＝max·1.24 裕度（P95 作封顶与
#: 「零新 FAIL」构造性互斥——spec r2.2 裁定记录）；flooded 负例密度 ≫1 仍 FAIL。
TRANSITION_CAP_PER_1000 = 1.0


def transition_first_fail_count(wc: int) -> int:
    """First transition-word count that fails the G4 density cap.

    Exact first-failing count for ``density > TRANSITION_CAP_PER_1000``:
    ``count > CAP * max(wc, 1) / 1000`` iff ``count >= floor(...) + 1``.
    Spec #127: single source with ``transition_review_budget``.
    """
    return math.floor(TRANSITION_CAP_PER_1000 * max(wc, 1) / 1000) + 1


def transition_review_budget(wc: int) -> int:
    """Review-side transition budget (first-failing count, #119 conservative margin).

    ``ceil(CAP * max(wc, 1) / 1000)`` — equals the gate first-fail count except
    at exact-thousand wc for CAP=1.0, where it is one smaller (spec #119 T2
    conservative-by-one adjudication). Spec #127: single source with
    ``transition_first_fail_count``.
    """
    return math.ceil(TRANSITION_CAP_PER_1000 * max(wc, 1) / 1000)


def _check_transitions(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Transition density + spec #83 T1 POST 交叉/字数精度."""
    # Transition word density ≤ 1/1000 (relaxed from 1/3000 for automated gen)
    # — 裕度裁定见 docs/framework/gates.md §散文↔门裕度 (spec #93 T2)
    # Count on the narrative body only (probe escalation #4): the raw
    # content includes the framework-mandated PRE_WRITE_CHECK checklist,
    # which itself enumerates transition words — the gate was counting
    # its own checklist (6 of 8 hits on probe chapter 1).
    tc = count_transition_words(strip_narrative_body(ctx.content))
    # spec #83 T1: POST 声明-门实测交叉（§10 行 2，shadow 起 L-D）＋字数行
    # 虚假精度 WARN（评审面非 FAIL，不入 §10）。实测口径=total_chars_md_text
    # （全字符剥后——ctx.wc 是 CJK 计数，与 POST 逐段全字符总计系统差 13-19%）。
    from shenbi.gates.g4.post_declarations import (
        check_post_transition_cross,
        check_post_wordcount_precision,
    )
    from shenbi.gates.shared import total_chars_md_text as _tcmt

    for _ptc in check_post_transition_cross(ctx.content):
        _ptc_id, _ptc_detail = _ptc.split(":", 1)
        mf.append(f"G4.{_ptc_id}:{ctx.fp}:{_ptc_detail}")
    for _wcp in check_post_wordcount_precision(ctx.content, _tcmt(ctx.content)):
        c.append(
            {"id": "cd.post_wordcount_precision", "file": ctx.fp, "s": GateStatus.WARN, "r": _wcp}
        )
    # spec #118 T4 裁定 B: per-1000 密度封顶（绝对阈 max(5, wc//1000) 退役）。
    # spec #127: 判定消费单源 first-fail 计数；_density 仅保留给 must_fix 报文。
    _density = tc / max(ctx.wc, 1) * 1000
    if tc >= transition_first_fail_count(ctx.wc):
        mf.append(f"G4.transition:{ctx.fp}:{tc}次→{_density:.2f}/千字>{TRANSITION_CAP_PER_1000}")
    else:
        c.append(
            {
                "id": "G4.transition",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "density": f"{tc}/{ctx.wc}",
            }
        )


def _fatigue_word_list(gc: dict[str, Any]) -> list[str]:
    """Fatigue word list from genre-config's contract shape (spec #93 T6).

    The skill contract writes ``fatigue_words: {forbidden: [...], caution:
    [...], replacements: {...}}`` (contracts/skills/genre_config.py;
    read_genre_config returns the raw JSON). The gate counts the
    forbidden∪caution union — the config replaces FATIGUE_BASE entirely when
    present; missing/malformed shapes fall back to FATIGUE_BASE (never crash
    the gate).
    """
    fw = gc.get("fatigue_words")
    if isinstance(fw, dict):
        words: list[str] = []
        for key in ("forbidden", "caution"):
            group = fw.get(key)
            if isinstance(group, list):
                words.extend(w for w in group if isinstance(w, str))
        if words:
            return words
        log.warning("fatigue_words_config_empty_or_malformed", keys=sorted(fw.keys()))
    return list(FATIGUE_BASE)


def _check_fatigue(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Fatigue words <= 8 (genre-config 阈). 裕度裁定见 docs/framework/gates.md §散文↔门裕度 (spec #93 T2)."""
    gc = read_genre_config(str(ctx.project_root))
    fatigue_list = _fatigue_word_list(gc)
    fatigue_hits = sum(ctx.content.count(w) for w in fatigue_list)
    if fatigue_hits > 8:
        mf.append(f"G4.fatigue:{ctx.fp}:{fatigue_hits}>8")
    else:
        c.append(
            {
                "id": "G4.fatigue",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "hits": fatigue_hits,
            }
        )


def _check_meta(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """meta-narrative phrases = 0 (body only)."""
    # Meta-narrative phrases = 0 (check body only, not PRE/POST meta sections)
    import re as _re2

    _body = ctx.content
    for tag in [
        r"## PRE_WRITE_CHECK.*?(?=## |# |<!--META|\Z)",
        r"## POST_WRITE_SELF_CHECK.*?(?=## |# |<!--META|\Z)",
    ]:
        _body = _re2.sub(tag, "", _body, flags=_re2.DOTALL)
    meta_hits = {w: _body.count(w) for w in META_NARRATIVE if w in _body}
    if meta_hits:
        mf.append(f"G4.meta:{ctx.fp}:{meta_hits}")
    else:
        c.append({"id": "G4.meta", "file": ctx.fp, "s": GateStatus.PASS})


def _check_word_count(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """total-chars floor (spec #72 口径)."""
    # Word count ≥ floor, on the TOTAL non-whitespace 口径 (probe
    # escalation #4): the memo layer plans length in total chars (~3400),
    # so a CJK-only floor demanded ≈3565 total — plan-compliant chapters
    # structurally failed (production fixture ch36/37/39/41 all 27xx-CJK).
    # Spec #72 口径统一: floor reads chapter_word.min (the 2800-4000
    # band's lower edge); default stays math-only (G0.3/G6 derivations).
    word_floor = chapter_word_floor(str(ctx.project_root))
    if ctx.total < word_floor:
        mf.append(
            f"G4.word_count:{ctx.fp}:{ctx.total}<{word_floor}（floor 来源: chapter_word_floor={word_floor}）"
        )
    else:
        c.append(
            {
                "id": "G4.word_count",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "wc": ctx.wc,
                "total": ctx.total,
                "floor": word_floor,
            }
        )


def _check_scene_count(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #72 — durable markers delimit >= 2 scenes."""
    # spec #72 G4.cd.scene_count — durable markers delimit >= 2 scenes
    scene_markers = sum(1 for ln in ctx.content.split("\n") if is_scene_marker_line(ln))
    if scene_markers < 2:
        mf.append(f"G4.cd.scene_count:{ctx.fp}:{scene_markers}<2")
    else:
        c.append(
            {
                "id": "G4.cd.scene_count",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "scenes": scene_markers,
            }
        )


def _check_scene_hook(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #72 — declared hooks land verbatim (rd 基 plan)."""
    if ctx.scene_hook_plan_text is not None:
        decls = parse_scene_declarations(ctx.scene_hook_plan_text)
        if decls:
            hook_issues = scene_hook_mismatches(decls, split_scenes(ctx.content))
            if hook_issues:
                mf.append(f"G4.cd.scene_hook_match:{ctx.fp}:{';'.join(hook_issues)}")
            else:
                c.append({"id": "G4.cd.scene_hook_match", "file": ctx.fp, "s": GateStatus.PASS})


def _check_content_uniqueness(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """F415-0815 memoized overlap vs other chapters."""
    # G4.cd.content_uniqueness: check this chapter against all other chapters
    # （rd=None 面：生产 dispatch 恒传 rd——SKIP 义务覆盖目录缺席/基数两态，
    # rd-None 不发射，audit-T8/M-2 定界注记）
    if ctx.rd:
        # spec #118 T7（裁定二 P1 修）：比对目录对齐真实布局 rd/chapters（原
        # rd/project-output/chapters 在任何真实布局缺席——phase_runner 的
        # project-output 亦无 chapters 子目录，git 考古=P-1.E PR-19 出生即
        # 死路径「从未活过」，50 章回放 0 行发射＝#116 挖出的死门）；目录
        # 缺席/基数 ≤1 显式 SKIP 行（先例 _check_protagonist SKIP 同构）。
        chapters_dir = Path(ctx.rd) / "chapters"
        if not chapters_dir.exists():
            c.append(
                {
                    "id": "G4.cd.content_uniqueness",
                    "file": ctx.fp,
                    "s": GateStatus.SKIP,
                    "r": f"比对目录缺席: {chapters_dir}（spec #118 T7 显式 SKIP）",
                }
            )
            return
        # spec #119 T1: 纯形白名单池——历史层变体（pre-rev 备份等）按形态落池外，
        # 谓词与回放测量面同引（is_pure_chapter 单源，测量面=执法面）。
        other_chapters = [p for p in chapters_dir.glob("chapter-*.md") if is_pure_chapter(p.stem)]
        if len(other_chapters) <= 1:
            c.append(
                {
                    "id": "G4.cd.content_uniqueness",
                    "file": ctx.fp,
                    "s": GateStatus.SKIP,
                    "r": f"比对基数 ≤1（{len(other_chapters)}）——无跨章比对面（spec #118 T7）",
                }
            )
            return
        this_fingerprint = _text_fingerprint(strip_scene_markers(ctx.content))
        max_overlap = 0.0
        for other in other_chapters:
            if str(other) == str(ctx.pf):
                continue
            # F415-0815 (C28 R3b): memoized per (path, mtime_ns,
            # size) — was a full re-read + re-hash of every other
            # chapter on each per-chapter invocation (O(N^2)).
            # Read failure yields an empty fingerprint (overlap 0),
            # matching the previous except-branch semantics.
            other_fp = _fingerprint_of(other)
            overlap = len(this_fingerprint & other_fp) / max(len(this_fingerprint), 1)
            max_overlap = max(max_overlap, overlap)
        if max_overlap > 0.40:
            mf.append(f"G4.cd.content_overlap:{ctx.fp}:{max_overlap:.0%}")
        else:
            c.append(
                {
                    "id": "G4.cd.content_uniqueness",
                    "file": ctx.fp,
                    "s": GateStatus.PASS,
                    "max_overlap": f"{max_overlap:.0%}",
                }
            )


def _check_scene_concreteness(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Windowed visual-scene check (escalation #13/#37)."""
    # Visual-scene check is WINDOWED (canary escalation #13): web-novel
    # prose uses 50-100 CJK paragraphs, so a single-paragraph >=100
    # measure is a granularity mismatch with the very style the SKILL
    # teaches. A window of 1-3 consecutive body paragraphs counts when
    # its combined CJK >= 100 and at least 2 paragraphs in it carry
    # visual-narrative verbs or dialogue (size-1 windows keep the legacy
    # >=1 requirement — long-paragraph styles see no regression).
    body_paragraphs: list[tuple[bool, bool, int]] = []  # (has_vn, has_di, cjk)
    for p in ctx.paragraphs:
        if p.startswith("#") or p.startswith("##") or p.startswith(">") or p.startswith("---"):
            continue
        from shenbi.text.cjk import CJK_EXT_CHAR_RE

        cjk_in_p = len(CJK_EXT_CHAR_RE.findall(p))
        has_vn = bool(re.search(r"(走|跑|推|拉|抓|坐|站|躺|倒|看|听|触|发现|看到|听到)", p))
        has_di = bool(re.search(r"[「\u201c].*?[」\u201d]", p))
        body_paragraphs.append((has_vn, has_di, cjk_in_p))
    visual_windows = 0
    # Window sizes up to 8 (probe escalation #37): extreme micro-paragraph
    # web-novel prose averages ~13 CJK/paragraph — a 3-paragraph window
    # never reaches the 100-CJK threshold, so the check structurally
    # could not fire on that style. Larger windows keep the ≥100-CJK
    # mass requirement and scale the vn/dialogue density with size.
    for size in (1, 2, 3, 5, 8):
        for i in range(len(body_paragraphs) - size + 1):
            window = body_paragraphs[i : i + size]
            if sum(w[2] for w in window) < 100:
                continue
            needed = {1: 1, 2: 2, 3: 2, 5: 3, 8: 4}[size]
            if sum(1 for w in window if w[0] or w[1]) >= needed:
                visual_windows += 1
                break  # one qualifying window per size is enough
    if visual_windows < 1:
        mf.append(f"G4.cd.no_visual_scene:{ctx.fp}")
    else:
        c.append(
            {
                "id": "G4.cd.scene_concreteness",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "visual_windows": visual_windows,
            }
        )


#: 章尾钩多字张力词（spec #118 T2 裁定 A：多字∨？∨账目行=hard 臂；单字集
#: 但却还仍瞒藏账欠谜 与账房腔母题同词表——单字-only 命中降 WARN）。
#: ticket 05 收紧：退役高频泛化词 不过/依然/等待/不知/没说（11→6 词）。
#: vol1 定标，跨书重跑复核（B5）。镜像=tools/gate_power_replay.py 的 HOOK_TENSION_RE / SINGLE_CHAR_TENSION（同形同步义务）。
HOOK_MULTI_TENSION_RE = re.compile(r"(然而|尚未|未解|没答|未完|代价)")
HOOK_SINGLE_TENSION = frozenset("但却还仍瞒藏账欠谜")


def _check_chapter_end_hook(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Windowed end-hook + spec #82 轮换 + v4 引句锚定（发射序保持内联）."""
    # G4.cd.chapter_end_hook: unresolved tension in the closing beat.
    # WINDOWED over the last 8 narrative paragraphs (probe escalation
    # #4 opened the window to 5 because tension lands a few ctx.paragraphs
    # before the final image beat; the merged-mass rewrite below needs
    # the scene check's 8-cap (escalation #37) so stylistic closers at
    # -6 stay inside). The >=30 CJK mass threshold lives on the MERGED
    # window, not per paragraph (probe13, 2026-10-02): micro-paragraph
    # closers put every tension beat below a per-paragraph floor
    # (keyword paragraph at 29, real hook at 24 CJK) while the only
    # checked paragraph was a neutral image — escalation #37 gave the
    # visual-scene check the same windowed-mass treatment for this
    # style. A window lighter than 30 CJK ctx.total stays unchecked.
    # 没答 joins the 没说/瞒/藏 concealment family (escalation #38):
    # asked-and-not-answered is unresolved tension.
    if ctx.paragraphs:
        hook_window = [
            p for p in ctx.paragraphs[-8:] if not p.startswith(("#", "##", ">", "---", "- [ ]"))
        ]
        window_text = "".join(hook_window)
        from shenbi.text.cjk import CJK_EXT_CHAR_RE

        window_cjk = len(CJK_EXT_CHAR_RE.findall(window_text))
        from shenbi.gates.g4.quote_verbatim import extract_anchor_quotes, quote_in_chapter

        _spec82_hook_rotation(ctx.content, ctx.pf.name, ctx.project_dir, ctx.memo_text, mf, c)
        # spec #82 T1: quote anchoring (v4 张力拍引句回查本章正文——
        # 与 #83 T1 verbatim 判定器共基；只验存在性，温度语义归 audit
        # 判温 blocking finding）。audit-T5/C1: 读内存 ctx.content（与循环头
        # 同源——Path(ctx.fp) 相对路径在子进程 CWD 下确定性假阳性）；
        # audit-T5/I1: v4 memo 缺『』锚定形态 → FAIL（模板义务不可静默逃逸）。
        if ctx.memo_text is not None:
            if re.search(
                r"^plan_format[：:]\s*v[4-9]\s*$", ctx.memo_text, re.M
            ):  # v4+ 义务（audit-T5/I1 复审：v[3-9] 误伤 v3 全量）:
                _anchors = extract_anchor_quotes(ctx.memo_text)
                if _anchors:
                    for _tier, _q in _anchors:
                        if not quote_in_chapter(_q, ctx.content):
                            mf.append(
                                f"G4.cd.quote_verbatim:{ctx.fp}:『{_q[:24]}…』不在本章正文"
                                f"（引句锚定——v4 张力拍引句须逐字取自章尾句原文；修复者: drafting 或 planning 同步改）"
                            )
                else:
                    mf.append(
                        f"G4.cd.quote_verbatim:{ctx.fp}:v4 备忘缺『』引句锚定形态"
                        f"（章尾张力拍行须为 [微|章|大]｜『章尾句原文引句』；修复者: planning）"
                    )
        if window_cjk >= 30:
            # spec #118 T2 裁定 A 三态：多字张力词 ∨ ？ ∨ 账目行=hard（PASS）；
            # 单字-only 命中降 WARN（单字集 但却还仍瞒藏账欠谜 与账房腔母题
            # 同词表——门此前测的是母题不是张力）；全灭 FAIL 不变。
            has_q = bool(re.search(r"[？?]", window_text))
            has_multi = bool(HOOK_MULTI_TENSION_RE.search(window_text))
            # 账目钩 (P1-3, 2026-10-23): a cold ledger closer — two
            # separate arabic digit runs in the merged window (伤亡 41
            # 人…82 户…) — is a legal hook form from the seed's 章末钩
            # 七型; the digits themselves are the unresolved tension.
            # Runs, not bare chars: one stray "3" or a lone "4173" is
            # not a ledger line (review calibration #5).
            has_ledger = len(re.findall(r"\d+", window_text)) >= 2
            has_single = any(ch in HOOK_SINGLE_TENSION for ch in window_text)
            if has_multi or has_q or has_ledger:
                c.append(
                    {
                        "id": "G4.cd.chapter_end_hook",
                        "file": ctx.fp,
                        "s": GateStatus.PASS,
                        "window_cjk": window_cjk,
                    }
                )
            elif has_single:
                c.append(
                    {
                        "id": "G4.cd.chapter_end_hook",
                        "file": ctx.fp,
                        "s": GateStatus.WARN,
                        "r": (
                            "仅单字张力词命中（多字/？/账目行臂未中）——"
                            "单字集与账房腔母题同词表，降劝谏面（spec #118 T2）"
                        ),
                        "window_cjk": window_cjk,
                    }
                )
            else:
                excerpt = window_text[:30]
                mf.append(
                    f"G4.cd.no_hook:{ctx.fp}:{window_cjk}字合并窗口未检出疑问句/张力词/账目行；"
                    f"窗口开头「{excerpt}」"
                )


def _check_protagonist(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Protagonist presence >= threshold."""
    # G4.cd.protagonist_presence: protagonist appears >= threshold times
    card_root = _protagonist_root(ctx.project_dir, ctx.project_root, ctx.pf)
    protagonist_names = _load_protagonist_names(str(card_root))
    if protagonist_names:
        protagonist_issues = _check_protagonist_presence(ctx.content, protagonist_names)
        if protagonist_issues:
            mf.extend(protagonist_issues)
        else:
            c.append({"id": "G4.cd.protagonist_presence", "file": ctx.fp, "s": GateStatus.PASS})
    elif (card_root / _PROTAGONIST_CARD).exists():
        # An empty roster with the card on disk means read_character_card
        # rejected it: fail closed instead of skipping the check.
        mf.append(
            f"G4.cd.protagonist_presence:{ctx.fp}:主角卡读不出来：{_PROTAGONIST_CARD}"
            "（不是 UTF-8，或 frontmatter 不是合法 YAML）——主角在场检查没做，先修好这张卡再跑"
        )
    else:
        c.append(
            {
                "id": "G4.cd.protagonist_presence",
                "file": ctx.fp,
                "s": GateStatus.SKIP,
                "r": "no protagonist data",
            }
        )


def _check_surge(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #71 narrative surge quota."""
    sents = segment_sentences(ctx.narrative)
    narrative_surge = sum(
        1 for sent, slen in sents if slen >= 35 and dialogue_char_ratio(sent) < 0.5
    )
    surge_quota = max(1, ctx.total // 3000)
    if narrative_surge < surge_quota:
        c.append(
            {
                "id": "G4.cd.surge",
                "file": ctx.fp,
                "s": GateStatus.WARN,
                "r": f"narrative surge sentences {narrative_surge} < quota {surge_quota}",
            }
        )
    else:
        c.append(
            {
                "id": "G4.cd.surge",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "surge": narrative_surge,
                "quota": surge_quota,
            }
        )


def _check_simile_band(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #71 simile density band（spec #118 T5 裁定 C+A 换装）.

    计量面 call-site 显式钉死 narrative 口径（strip_narrative_body）——
    audit-T6/I-1 实证：count_similes 内部经 _non_dialogue_text 已剥
    （M7 双口径 2.02=2.02 等值），此处为幂等防御性钉口径**非计量变更**：
    28→0 WARN 归零 100% 来自裁定 A（状态路由）。带外降报告行（s=PASS＋
    per_1000 载荷，不进 WARN 通道——56% WARN 使劝谏通道失聪）。带 [2,4]
    重设（裁定 B）推迟——换装前后数字逐位相同，B 可直接用现有重放评估。
    """
    simile_stats = count_similes(strip_narrative_body(ctx.content))
    per_1000 = simile_stats["per_1000"]
    if 2.0 <= per_1000 <= 4.0:
        c.append(
            {
                "id": "G4.cd.simile_band",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "per_1000": per_1000,
            }
        )
    else:
        c.append(
            {
                "id": "G4.cd.simile_band",
                "file": ctx.fp,
                "s": GateStatus.PASS,
                "r": (
                    f"simile density {per_1000}/千字 outside [2,4] (low = dry, high = pile-up; "
                    "报告行非 WARN——spec #118 T5 裁定 A；俗套喻体抽检归审计)"
                ),
                "per_1000": per_1000,
            }
        )


def _check_micro_hook_run(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #78 v3 连续微钩超限."""
    _proj78 = Path(ctx.project_dir) if ctx.project_dir else None
    if _proj78 is None:
        return
    # 连续微钩（读前章声明——spec #82 T1/I4：优先完成时快照（L-D 铁律），
    # 快照缺席章（卷一 pre-T0 历史）回退 plan memo 解析——纯读幂等）
    if ctx.chapter_no is not None:
        from shenbi.gates.g4.chapter_planning import declared_history

        _hist78 = declared_history(str(ctx.project_dir)) if _proj78 else {}
        _tiers: list[str] = []
        for _k in range(max(1, ctx.chapter_no - 3), ctx.chapter_no + 1):
            _snap78 = (_hist78.get(_k) or {}).get("张力拍档位")
            if isinstance(_snap78, str) and _snap78 in ("微", "章", "大"):
                _tiers.append(_snap78)
                continue
            _mk = _proj78 / "plans" / f"chapter-{_k}-plan.md"
            if not _mk.is_file():
                continue
            _tm = re.search(r"章尾张力拍[：:]\s*\[?(微|章|大)", _mk.read_text(encoding="utf-8"))
            if _tm:
                _tiers.append(_tm.group(1))
        _micro_cap = (
            (read_genre_config(str(ctx.project_dir)) or {})
            .get("market_params", {})
            .get("hook_grading", {})
            .get("max_consecutive_micro", 2)
        )
        _run78 = 0
        for _x in reversed(_tiers):
            if _x == "微":
                _run78 += 1
            else:
                break
        if _run78 > _micro_cap:
            mf.append(
                f"G4.cd.micro_hook_run:{ctx.fp}:{_run78}>{_micro_cap} "
                f"(v3 连续微钩超限——章/大钩轮换；修复者: planning)"
            )


def _check_payoff_density(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #78 v3 payoff 密度窗."""
    _proj78 = Path(ctx.project_dir) if ctx.project_dir else None
    if _proj78 is None:
        return
    # payoff 密度窗：window 内 v3 memo 无轴登记 payoff = WARN
    from shenbi.gates.g4.chapter_planning import build_payoff_axis_re

    _cfg78 = read_genre_config(str(ctx.project_dir)) or {}
    _pdw = _cfg78.get("market_params", {}).get("payoff_density", {})
    _win = int(_pdw.get("window", 3)) if _pdw else 3
    _axes78 = (_cfg78.get("pacing") or {}).get("payoff_axes")
    _axis_re78 = build_payoff_axis_re(_axes78)
    _has_axis = False
    if ctx.chapter_no is not None:
        for _k in range(max(1, ctx.chapter_no - _win + 1), ctx.chapter_no + 1):
            _mk = _proj78 / "plans" / f"chapter-{_k}-plan.md"
            if not _mk.is_file():
                continue
            for _line in _mk.read_text(encoding="utf-8").splitlines():
                if "payoff 拍" in _line and _axis_re78.search(_line):
                    _has_axis = True
                    break
            if _has_axis:
                break
    if not _has_axis:
        c.append(
            {
                "id": "G4.cd.payoff_density",
                "file": ctx.fp,
                "s": GateStatus.WARN,
                "r": f"v3 近{_win}章无轴登记 payoff（payoff_density 窗）",
            }
        )


def _check_voice_density(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #76 v2 声口密度（spec #118 T1 裁定 B 两级拆分）.

    hard 臂＝在场性（distinct_voice_signals ≥ presence_min，absent＝口癖/
    账房动词/自嘲反问三类全零才 FAIL——r2/I-4 钉死操作数）；密度臂＝原 ≥2
    语义降 WARN 报告行（劝谏面不拦章）。旧 config 键 min_per_chapter 只填
    密度臂（T1(a)：映射进 hard 臂会使裁定在携带旧覆盖的项目——如 vol1=2
    ——上静默不生效）；在场臂由 presence_min 治理（T1(b)：域 [1,5]，0 非法）。
    """
    _body = ctx.narrative
    _cps: list[str] = []
    _card_root = _protagonist_root(ctx.project_dir, ctx.project_root, ctx.pf)
    _pcard = _card_root / _PROTAGONIST_CARD
    if _pcard.is_file():
        # Same reader as the presence check: an unreadable card yields no
        # catchphrases instead of raising.
        _card = read_character_card(_card_root, _pcard)
        _cps = catchphrases_from_card(_card.text) if _card is not None else []
    _lexicon = load_domain_lexicon(ctx.project_dir or ctx.project_root)
    _signals = distinct_voice_signals(_body, _cps, _lexicon.voice_verbs)
    _vdm = (
        (read_genre_config(ctx.project_dir or str(ctx.pf.parent)) or {})
        .get("market_params", {})
        .get("voice_density_min", {})
    )
    _presence_min = (
        int(_vdm.get("presence_min", DEFAULT_VOICE_PRESENCE_MIN))
        if _vdm
        else DEFAULT_VOICE_PRESENCE_MIN
    )
    if _vdm and "min_per_chapter" in _vdm:
        # T1(a): 旧键只填密度/WARN 臂——映射进 hard 臂会使两级化裁定在
        # 携带旧覆盖的项目上静默不生效（vol1 genre-config 即此形）。
        _density_min = int(_vdm["min_per_chapter"])
        if ctx.project_dir not in _VDM_DEPRECATE_SEEN:  # 每 config 路径一次（audit-T2/M-2）
            _VDM_DEPRECATE_SEEN.add(ctx.project_dir)
            log.warning(
                "genre_config voice_density_min.min_per_chapter deprecated: fills density(WARN) arm only; use presence_min for the hard arm (spec #118 T1)",
                project_dir=ctx.project_dir,
                value=_density_min,
            )
    else:
        _density_min = DEFAULT_VOICE_DENSITY_MIN
    if ctx.memo_v2 and _signals < _presence_min:
        # 束6 逐字化报文保留（缺席修复指引不变——三类全零时未在场卡癖
        # 必列全部）；spec #118 起 hard 臂语义＝在场性非密度。
        _miss = [p for p in _cps if p not in _body]
        _cp_part = (
            f"未在场卡口癖（须逐字照抄、一字不可改）："
            f"{'；'.join(f'『{p}』' for p in _miss[:4])}；另可计分："
            if _miss
            else "卡口癖已全在场——补其余信号；可计分："
        )
        _verbs_hint = (
            f"声口动词任一（如『{'』『'.join(_lexicon.voice_verbs[:3])}』）"
            if _lexicon.voice_verbs
            else "声口动词（可在 genre-config domain_lexicon.voice_verbs 配置）"
        )
        mf.append(
            f"G4.cd.voice_density:{ctx.fp}:{_signals}<{_presence_min} "
            f"(v2 章——声口信号完全缺席；{_cp_part}"
            f"{_verbs_hint}"
            f"或自嘲反问收尾（『…吧？』『…呢？』句式）；修复者: drafting)"
        )
        return
    if ctx.memo_v2 and _signals < _density_min:
        c.append(
            {
                "id": "G4.cd.voice_density",
                "file": ctx.fp,
                "s": GateStatus.WARN,
                "r": f"声口密度 {_signals}<{_density_min}（劝谏面不拦章——spec #118 T1 两级拆分）",
            }
        )
        return
    c.append(
        {
            "id": "G4.cd.voice_density",
            "file": ctx.fp,
            "s": GateStatus.PASS if ctx.memo_v2 else GateStatus.WARN,
            "r": f"signals={_signals}/presence≥{_presence_min}"
            + ("" if ctx.memo_v2 else " (v1 章——dispatch 域外，WARN 口径)"),
        }
    )


def _check_golden_slot(ctx: CheckContext, c: list[dict[str, Any]], mf: list[str]) -> None:
    """Spec #71 金句位 + spec #76 三点同步."""
    golden_issues: list[str] = []
    pre_val: str | None = None
    if ctx.pre_block:
        m = _GOLDEN_PRE_RE.search(ctx.pre_block.group(0))
        if m:
            pre_val = m.group(1)
    if pre_val is None or pre_val.strip().strip("[]").strip() in _EMPTY_VALUES:
        golden_issues.append("PRE lacks non-empty 金句位 line")
    post_ok = False
    if ctx.post_block:
        if _GOLDEN_POST_RE.search(ctx.post_block.group(0)):
            post_ok = True
    if not post_ok:
        golden_issues.append("POST lacks 金句 excerpt line")
    _quote_type_ok = True
    if ctx.memo_v2:
        # 三点同步：memo 段1 金句位行 → PRE 本章金句位行 → 章尾钩行 [?] 金句位行
        _types: set[str] = set()
        if ctx.memo_text is not None:
            _mm = re.search(
                r"^金句位[：:]\s*(静|燃)｜.*$",
                ctx.memo_text,
                re.MULTILINE,
            )
            if _mm:
                _types.add(_mm.group(1))
            else:
                # spec §1(4) 三点同步——memo 点缺席即断链（v2 备忘必含类型金句位行）
                _quote_type_ok = False
        if pre_val is None or pre_val.strip() in ("", "无", "N/A", "待定"):
            _quote_type_ok = False
        else:
            _qt = re.match(r"(静|燃)｜", pre_val.strip())
            if _qt:
                _types.add(_qt.group(1))
            else:
                _quote_type_ok = False
        _post_m = _GOLDEN_POST_RE.search(ctx.post_block.group(0)) if ctx.post_block else None
        if _post_m:
            _qt2 = re.match(r"(静|燃)｜", _post_m.group(1).strip())
            if _qt2:
                _types.add(_qt2.group(1))
            else:
                _quote_type_ok = False
        if not _types or len(_types) > 1 or not _quote_type_ok:
            mf.append(
                f"G4.cd.quote_type:{ctx.fp}:v2 金句位须「静/燃｜写法｜落点」三点同型"
                f"（观测类型集={sorted(_types) or '∅'}；修复者: drafting）"
            )
    if golden_issues:
        c.append(
            {
                "id": "G4.cd.golden_slot",
                "file": ctx.fp,
                "s": GateStatus.WARN,
                "r": "; ".join(golden_issues),
            }
        )
    else:
        c.append({"id": "G4.cd.golden_slot", "file": ctx.fp, "s": GateStatus.PASS})


def g4_chapter_drafting(
    fps: list[str],
    rd: str | None = None,
    project_dir: str | None = None,  # threaded by 15a, consumed by 15b
    repo_root: str | None = None,  # threaded by 15a, consumed by 15b
) -> str:
    """Chapter-drafting: PRE/POST check blocks, transition density,
    fatigue words, meta-narrative, word count.
    """
    c: list[dict[str, Any]] = []
    mf: list[str] = []

    # spec #80 T5 F16 oracle（损坏 raise 响亮；缺席/空 ⇒ WARN 可见 skip）
    props_facts, counters_facts, known_names, owner_aliases = _load_cd_oracles(project_dir)

    for fp in fps or []:
        pf = resolve_input_path(fp, rd)
        if not pf.exists():
            mf.append(f"G4.file_not_found:{fp}")
            continue
        ctx = _build_check_context(
            fp,
            pf,
            rd,
            project_dir,
            props_facts,
            counters_facts,
            known_names,
            owner_aliases,
        )
        _check_prop_handoff(ctx, c, mf)
        _check_counters(ctx, c, mf)
        _check_balance_drift(ctx, c, mf)
        _check_pre_block(ctx, c, mf)
        _check_post_block(ctx, c, mf)
        _check_transitions(ctx, c, mf)
        _check_fatigue(ctx, c, mf)
        _check_meta(ctx, c, mf)
        _check_word_count(ctx, c, mf)
        _check_scene_count(ctx, c, mf)
        _check_scene_hook(ctx, c, mf)
        _check_content_uniqueness(ctx, c, mf)
        _check_scene_concreteness(ctx, c, mf)
        _check_chapter_end_hook(ctx, c, mf)
        _check_protagonist(ctx, c, mf)
        _check_surge(ctx, c, mf)
        _check_simile_band(ctx, c, mf)
        if ctx.memo_v3 and ctx.project_dir:
            _check_micro_hook_run(ctx, c, mf)
            _check_payoff_density(ctx, c, mf)
        _check_voice_density(ctx, c, mf)
        _check_golden_slot(ctx, c, mf)

    if mf:
        return fail("G4-chapter-drafting", c, "scoring", mf)
    return passed("G4-chapter-drafting", c)
