"""G6: round integrity gate.

Gate validation logic (originally extracted from tests/validate-gate.py in PR-19).
"""

from shenbi.status import GateStatus


import json
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from shenbi.contracts.schemas.deps import load_deps as deps_load
from shenbi.gates.g6_checks import check_continuity, check_pacing, check_style_consistency
from shenbi.pipeline.truth_index import read_character_card
from shenbi.text.cjk import find_terms
from shenbi.gates.shared import (
    CHAPTER_WORD_FLOOR,
    FIXTURES,
    PROJECT,
    TESTS,
    chapter_no,
    clip_with_disclosure,
    fail,
    jload,
    passed,
    sampled_checks_summary,
)


def gate_G6(
    pipeline_name: str | None = None, round_dir: str | None = None, project_dir: str | None = None
) -> str:
    """G6: T3 Pipeline check."""
    c: list[dict[str, Any]] = []
    mf: list[Any] = []
    try:
        deps = deps_load(TESTS / "tiers" / "deps.json")
    except (OSError, ValidationError):
        return fail("G6", [], "scoring", ["G6.0:deps.json unreadable or malformed"])
    # NOTE (spec #92 T2a): PipelineDeps.min_chapter_ratio schema default is 0.0;
    # all 3 real entries carry explicit values (0.5/1.0/1.0) — a future
    # hand-added entry omitting the key would silently get 0.0 (gate passes
    # anything); preserving the historical missing-pipeline default of 0.5.
    pipe_data = deps.t3_pipelines.get(pipeline_name) if pipeline_name else None
    min_ratio = pipe_data.min_chapter_ratio if pipe_data else 0.5
    pd = Path(project_dir) if project_dir else PROJECT

    # G6.1: chapter count >= ceil(expected * min_ratio)
    # D26: producer (seed_parser) writes target_word_count; unify on it as
    # authoritative, falling back to the legacy target_words key so existing
    # projects/fixtures still compute expected chapter counts. Mirrors the
    # tolerance already in g4/worldbuilding.py.
    nj = pd / "novel.json"
    if nj.exists():
        _nj = jload(str(nj))
        target_words = _nj.get("target_word_count") or _nj.get("target_words", 100000)
    else:
        target_words = 100000
    gc = pd / "genre-config.json"
    default_w = (
        jload(str(gc)).get("chapter_word", {}).get("default", CHAPTER_WORD_FLOOR)
        if gc.exists()
        else CHAPTER_WORD_FLOOR
    )
    expected = -(-target_words // default_w)
    min_chapters = int(-(-(expected * min_ratio) // 1))
    chapters: list[Path] = []
    nums: list[int] = []
    ch_dir = pd / "chapters"
    if ch_dir.exists():
        from shenbi.pipeline.chapter_loop import (
            chapter_sort_key,
        )  # lazy: avoid heavy import at gates top level

        # spec #72 R4-I6: pre-revision backups are NOT chapters (glob hits
        # chapter-N-pre-rev.md → G6.1 count inflation + G6.2 duplicate ids).
        # Precedent form: triggers._style_profile_is_stale /
        # dispatch_helper._check_content_size_guard.
        chapters = sorted(
            (f for f in ch_dir.glob("chapter-*.md") if not f.name.endswith("-pre-rev.md")),
            key=chapter_sort_key,
        )
        if len(chapters) < min_chapters:
            mf.append(f"G6.1:{len(chapters)}<{min_chapters}(ceil({expected}*{min_ratio}))")
        else:
            c.append({"id": "G6.1", "s": GateStatus.PASS, "chapters": len(chapters)})
        # G6.2: no gaps
        for ch in chapters:
            n = chapter_no(ch.name)
            if n is not None:
                nums.append(n)
        if nums and sorted(nums) != list(range(min(nums), max(nums) + 1)):
            mf.append("G6.2:chapter_gaps")
        else:
            c.append({"id": "G6.2", "s": GateStatus.PASS})
        # G6.3: each chapter passes G4 chapter-drafting
        for ch in chapters:
            try:
                from shenbi.gates.g4 import gate_G4

                g4r = json.loads(
                    gate_G4(
                        "shenbi-chapter-drafting",
                        "generative",
                        [str(ch)],
                        str(pd),
                        project_dir=str(pd),
                        repo_root=str(PROJECT),
                    )
                )
                if g4r.get("status") == "FAIL":
                    mf.append(f"G6.3:{ch.name}")
            except Exception as e:
                mf.append(f"G6.3:{ch.name}:exception={e}")
        if not any(x.startswith("G6.3:") for x in mf):
            c.append({"id": "G6.3", "s": GateStatus.PASS})
    else:
        mf.append("G6.1:no_chapters_dir")

    # G6.4 + G6.5: continuity and pacing checks (extracted to g6_checks.py)
    g64_checks, g64_mf = check_continuity(chapters)
    c.extend(g64_checks)
    mf.extend(g64_mf)

    g65_checks, g65_mf = check_pacing(chapters)
    c.extend(g65_checks)
    mf.extend(g65_mf)

    # G6.7: foreshadowing lifecycle (pending_hooks.md)
    hooks_path = pd / "truth" / "pending_hooks.md"
    if hooks_path.exists():
        # Single table-aware parser (SDD #21 R2): the production file is a
        # Chinese markdown table format; the old ``## hooks``/``- id:``
        # block parser never matched it and produced one fake "??" hook from
        # the whole file body (F450). Fields the tables cannot supply are
        # None — they are counted/logged explicitly as unknown, never folded
        # into unresolved with fabricated defaults.
        from shenbi.pipeline.truth_readers import read_pending_hooks

        hook_records = read_pending_hooks(pd)
        total_hooks = len(hook_records)
        unresolved = 0
        unknown_state = 0
        exceeded: list[str] = []
        planted_chapters: list[int] = []
        for rec in hook_records:
            hid = str(rec["id"])
            state = rec.get("state")
            if state is None:
                unknown_state += 1
            elif state.upper() != "RESOLVED":
                unresolved += 1
            maxd = rec.get("max_distance")
            planted = rec.get("plant_chapter")
            if isinstance(maxd, int) and isinstance(planted, int):
                max_ch = max(nums) if nums else planted
                if max_ch - planted > maxd:
                    exceeded.append(f"{hid}:planted={planted}:max_ch={max_ch}:maxd={maxd}")
            if isinstance(planted, int):
                planted_chapters.append(planted)
        if unknown_state:
            mf.append(f"G6.7:unknown_state:{unknown_state}")
        if exceeded:
            mf.extend([f"G6.7:max_distance_exceeded:{x}" for x in exceeded])
        # Hook density
        density: float | None = None
        if chapters:
            density = total_hooks / max(len(chapters), 1)
            if density > 3:
                mf.append(f"G6.7:high_hook_density:{density:.1f}/chapter")
            elif density < 0.3:
                mf.append(f"G6.7:low_hook_density:{density:.1f}/chapter")
        # Unresolved at end. Status must reflect this sub-check's own mf
        # entries — a PASS summary alongside must_fix is a lie (F4A2).
        g67_status = (
            GateStatus.WARN if any(str(m).startswith("G6.7:") for m in mf) else GateStatus.PASS
        )
        if unresolved > 0:
            c.append(
                {
                    "id": "G6.7",
                    "s": g67_status,
                    "total_hooks": total_hooks,
                    "unresolved": unresolved,
                    "exceeded": len(exceeded),
                    "density": round(density, 2) if density is not None else None,
                }
            )
        else:
            c.append(
                {"id": "G6.7", "s": g67_status, "total_hooks": total_hooks, "all_resolved": True}
            )
    else:
        c.append(
            {
                "id": "G6.7",
                "s": GateStatus.SKIP,
                "r": "need truth/pending_hooks.md for foreshadowing check",
            }
        )

    # G6.8: character voice consistency (voice_profile + catchphrase check)
    char_dir6 = pd / "characters"
    if char_dir6.exists() and chapters:
        char_voice: dict[str, dict[str, Any]] = {}  # name -> voice_data
        for cf in char_dir6.rglob("*.md"):
            card = read_character_card(pd, cf)
            # characters/ also holds files that are not character cards, such as
            # a relationship map: a file whose frontmatter declares no name is
            # not counted as a character.
            if card is None or "name" not in card.frontmatter:
                continue
            cname = card.name
            has_vp = "voice_profile" in card.frontmatter
            cps: list[str] = []
            if has_vp:
                ct = cf.read_text(encoding="utf-8")
                # Extract catchphrases — bounded at the NEXT top-level
                # field, not EOF (F4A4: quotes from later sections leaked
                # into the catchphrase list).
                vp_start = ct.find("voice_profile:")
                if vp_start >= 0:
                    rest = ct[vp_start:]
                    after_line = rest[rest.index("\n") + 1 :] if "\n" in rest else ""
                    next_field = re.search(r"^[A-Za-z_][\w]*:", after_line, re.MULTILINE)
                    cp_section = (
                        ct[vp_start : len(ct) - len(after_line) + next_field.start()]
                        if next_field
                        else ct[vp_start:]
                    )
                    cps = re.findall(r'"([^"]{2,30})"', cp_section)
            char_voice[cname] = {
                "has_voice_profile": has_vp,
                "catchphrases": cps,
                "file": cf.name,
            }
        # Ghost detection: character appears in chapters but no voice_profile
        g68_sampled = False  # C29 R2 (F459): disclose G6.8's 5000-char clips
        g68_chapters_sample = chapters[:15]  # C29 R2b: intentional count-sampling
        for ch in g68_chapters_sample:
            ct, _s = clip_with_disclosure(ch.read_text(encoding="utf-8"), 5000)
            g68_sampled = g68_sampled or _s
            for cname, vdata in char_voice.items():
                if not vdata["has_voice_profile"] and cname in ct and len(cname) >= 2:
                    mf.append(f"G6.8:ghost_voice:{cname}:in_{ch.name}:no_voice_profile")
        # Catchphrase matching
        for cname, vdata in char_voice.items():
            if vdata["catchphrases"] and vdata["has_voice_profile"]:
                found_any = False
                cp_all = vdata["catchphrases"]
                cp_sample = cp_all[:3]  # C29 R2b: findings cap, top-3 catchphrases
                for cp in cp_sample:
                    for ch in g68_chapters_sample:
                        _ct, _s = clip_with_disclosure(ch.read_text(encoding="utf-8"), 5000)
                        g68_sampled = g68_sampled or _s
                        if cp in _ct:
                            found_any = True
                            break
                    if found_any:
                        break
                if not found_any:
                    c.append(
                        {
                            "id": "G6.8",
                            "s": GateStatus.WARN,
                            "r": f"{cname}:catchphrases_not_found_in_chapters",
                        }
                    )
        c.append(
            {
                "id": "G6.8",
                "s": GateStatus.PASS,
                "chars_with_voice": sum(1 for v in char_voice.values() if v["has_voice_profile"]),
                "chars_total": len(char_voice),
                **({"input_sampled": True} if g68_sampled else {}),
                **(
                    {"files_sampled": f"{len(g68_chapters_sample)}/{len(chapters)}"}
                    if len(chapters) > len(g68_chapters_sample)
                    else {}
                ),
                **(
                    {
                        "findings_capped": ", ".join(
                            f"{cname}:3/{len(v['catchphrases'])}"
                            for cname, v in char_voice.items()
                            if len(v["catchphrases"]) > 3
                        )
                    }
                    if any(len(v["catchphrases"]) > 3 for v in char_voice.values())
                    else {}
                ),
            }
        )
    else:
        c.append(
            {
                "id": "G6.8",
                "s": GateStatus.SKIP,
                "r": "need characters/ and chapters/ for voice check",
            }
        )

    # G6.9: world rule compliance — scan numerical constraints and check chapters
    rules_path = pd / "world" / "rules.md"
    if rules_path.exists() and chapters:
        rules_text = rules_path.read_text(encoding="utf-8")
        # Extract numerical constraints: "不超过N人", "至少N个", "≥N", "≤N", "N天内", "N章内"
        constraints: list[dict[str, Any]] = []
        num_const_pat = re.compile(
            r"(?:不超过|不超|最多|至多|至少|不少于|≥|≤|\>|\<|等于)\s*(\d+)\s*(?:个|种|人|章|次|处|条|名|位|倍|%|万|千|百|天|日|小时|分钟|年|月)?",
            re.MULTILINE,
        )
        for m in num_const_pat.finditer(rules_text):
            val = int(m.group(1))
            # get surrounding context for keyword
            ctx_start = max(0, m.start() - 40)
            ctx = rules_text[ctx_start : m.end() + 40].replace("\n", " ")
            # Determine constraint type from full match text
            op_full = m.group(0)
            is_upper_bound = any(x in op_full for x in ["不超过", "不超", "最多", "至多", "≤"])
            is_lower_bound = any(x in op_full for x in ["至少", "不少于", "≥"])
            constraints.append(
                {"val": val, "ctx": ctx[:80], "upper": is_upper_bound, "lower": is_lower_bound}
            )
        # Scan chapters for violations of simple numerical constraints
        # Pre-read chapter contents for performance (avoid re-reading per constraint)
        ch_contents: list[Any] = []
        g69_sampled = False  # C29 R2 (F459): disclose G6.9's 3000-char clips
        for ch in chapters:
            try:
                _ct, _s = clip_with_disclosure(ch.read_text(encoding="utf-8"), 3000)
                g69_sampled = g69_sampled or _s
                ch_contents.append((ch.name, _ct))
            except Exception:
                ch_contents.append((ch.name, ""))
        g69_constraints_sample = constraints[:10]  # C29 R2b: intentional count-sampling
        for const in g69_constraints_sample:
            val = const["val"]
            ctx = const["ctx"]
            if "人" in ctx or "个" in ctx:
                # Look for related scenes in chapters with higher counts
                key_words = (
                    re.findall(r"[一-鿿]{2,}", ctx.split(str(val))[0]) if str(val) in ctx else []
                )
                for kw in key_words[:3]:
                    for ch_name, ct in ch_contents:
                        # Find numeric patterns near the keyword
                        for nm in re.finditer(
                            rf"{re.escape(kw)}\D{{0,20}}(\d+)\s*(?:人|个|名)", ct
                        ):
                            found_val = int(nm.group(1))
                            if const["upper"] and found_val > val:
                                mf.append(f"G6.9:limit_exceeded:{kw}:{found_val}>{val}:{ch_name}")
                            elif const["lower"] and found_val < val:
                                mf.append(f"G6.9:below_minimum:{kw}:{found_val}<{val}:{ch_name}")
        g69_status = (
            GateStatus.WARN if any(str(m).startswith("G6.9:") for m in mf) else GateStatus.PASS
        )
        c.append(
            {
                "id": "G6.9",
                "s": g69_status,
                "constraints_extracted": len(constraints),
                **({"input_sampled": True} if g69_sampled else {}),
                **(
                    {"findings_capped": f"{len(g69_constraints_sample)}/{len(constraints)}"}
                    if len(constraints) > len(g69_constraints_sample)
                    else {}
                ),
            }
        )
    else:
        c.append(
            {
                "id": "G6.9",
                "s": GateStatus.SKIP,
                "r": "need world/rules.md and chapters/ for world rule compliance",
            }
        )

    # G6.10: style consistency (extracted to g6_checks.py)
    # D16: the producer (shenbi-style-learning) writes style/style_profile.md,
    # not config/style_profile.md. The old path never existed → G6.10 always
    # SKIPped (dead code). Use the canonical path (truth-files.yaml concept).
    style_path = pd / "style" / "style_profile.md"
    g610_checks, g610_mf = check_style_consistency(style_path, chapters)
    c.extend(g610_checks)
    mf.extend(g610_mf)

    # G6.11: volume boundary adherence — read volume_map.md, verify chapter coverage
    vm_path = pd / "outline" / "volume_map.md"
    if vm_path.exists():
        vm_text = vm_path.read_text(encoding="utf-8")
        # Extract volume-chapter mappings: "第一卷", "第X卷", "Volume N", chapter ranges
        volumes: list[dict[str, Any]] = []
        vol_pat = re.compile(r"(?:第\s*(\d+|[一二三四五六七八九十百千]+)\s*卷|Volume\s+(\d+))")
        # Simpler: find "第X章" to "第Y章" or "Chapter X-Y" patterns
        range_pat = re.compile(r"(?:chapters?|第)\s*(\d+)\s*[-—\-到至]\s*(\d+)")
        for m in vol_pat.finditer(vm_text):
            vnum = m.group(1) or m.group(2)
            # Find the nearest chapter range after this volume header
            rem = vm_text[m.end() : m.end() + 300]
            rm = range_pat.search(rem)
            if rm:
                start_ch = int(rm.group(1))
                end_ch = int(rm.group(2))
                volumes.append({"vol": vnum, "start": start_ch, "end": end_ch})
        # Deduplicate volumes by name (keep first occurrence)
        seen_vols = set()
        deduped: list[dict[str, Any]] = []
        for vol in volumes:
            if vol["vol"] not in seen_vols:
                seen_vols.add(vol["vol"])
                deduped.append(vol)
        volumes = deduped
        if volumes and chapters:
            # Verify chapters exist for each volume
            for vol in volumes:
                vol_start = int(vol["start"])
                vol_end = int(vol["end"])
                ch_in_vol = [
                    ch
                    for ch in chapters
                    if (cn := chapter_no(ch.name)) is not None and vol_start <= cn <= vol_end
                ]
                if not ch_in_vol:
                    mf.append(f"G6.11:no_chapters:vol{vol['vol']}:range={vol_start}-{vol_end}")
                # Check volume-ending hook: last chapter should have >=1 tangible hook (except final volume)
                is_final = vol == volumes[-1]
                if not is_final and ch_in_vol:

                    def _ch_num(c: Path) -> int:
                        return chapter_no(c.name) or 0

                    last_ch = sorted(ch_in_vol, key=_ch_num)[-1]
                    last_ct = last_ch.read_text(encoding="utf-8")
                    hook_markers = ["伏笔", "暗示", "悬念", "未解", "待续", "将", "预告", "铺垫"]
                    if not any(h in last_ct[-1000:] for h in hook_markers):
                        mf.append(f"G6.11:no_ending_hook:vol{vol['vol']}:ch={last_ch.name}")
            c.append(
                {
                    "id": "G6.11",
                    "s": GateStatus.PASS,
                    "volumes": len(volumes),
                    "chapters_total": len(chapters),
                }
            )
        elif volumes:
            c.append(
                {
                    "id": "G6.11",
                    "s": GateStatus.PASS,
                    "volumes": len(volumes),
                    "note": "no chapters/ to verify",
                }
            )
        else:
            c.append(
                {
                    "id": "G6.11",
                    "s": GateStatus.SKIP,
                    "r": "no volume ranges found in volume_map.md",
                }
            )
    else:
        c.append(
            {
                "id": "G6.11",
                "s": GateStatus.SKIP,
                "r": "need outline/volume_map.md for volume boundary check",
            }
        )

    # G6.6: ghost character detection
    cm_path = pd / "truth" / "character_matrix.md"
    if cm_path.exists() and chapters:
        dead_chars = set()
        for line in cm_path.read_text(encoding="utf-8").split("\n"):
            dead_m = re.match(r"\|\s*(\S+?)\s*\|.*死亡", line)
            if dead_m:
                dead_chars.add(dead_m.group(1))
        ghosts_found: list[str] = []
        for ch in chapters:
            content = ch.read_text(encoding="utf-8")
            for dc in dead_chars:
                if dc in content:
                    ghosts_found.append(f"{dc}:{ch.name}")
        if ghosts_found:
            mf.extend([f"G6.6:{g}" for g in ghosts_found])
        else:
            c.append({"id": "G6.6", "s": GateStatus.PASS})
    else:
        c.append(
            {
                "id": "G6.6",
                "s": GateStatus.SKIP,
                "r": "need character_matrix.md and chapters/ for ghost check",
            }
        )

    # G6.12: sensitive word scan (standalone token detection to avoid substring false positives)
    sw_path = FIXTURES / "sensitive_words.txt"
    if sw_path.exists() and chapters:
        sensitive = [
            l.strip()
            for l in sw_path.read_text(encoding="utf-8").split("\n")
            if l.strip() and not l.startswith("#")
        ]
        sw_found: list[str] = []
        for ch in chapters:
            content = ch.read_text(encoding="utf-8")
            # cjk.find_terms: exact substring match. For CJK every char position
            # is a valid boundary, fixing the \w-anchored regex that missed words
            # embedded mid-sentence (spec pillar 3 / G6.12).
            hits = find_terms(content, sensitive)
            # Dedupe per (term, chapter): find_terms returns one hit per
            # occurrence, but the gate must emit at most one G6.12 entry per
            # term per chapter (pre-refactor regex behavior) so a repeated
            # sensitive word cannot blow up the must_fix output.
            seen_in_ch: set[str] = set()
            for hit in hits:
                if hit.term not in seen_in_ch:
                    seen_in_ch.add(hit.term)
                    sw_found.append(f"{hit.term}:{ch.name}")
        if sw_found:
            mf.extend([f"G6.12:{s}" for s in sw_found])
        else:
            c.append({"id": "G6.12", "s": GateStatus.PASS})
    else:
        c.append(
            {
                "id": "G6.12",
                "s": GateStatus.SKIP,
                "note": "sensitive_words.txt missing — non-blocking skip",
            }
        )

    extra: dict[str, Any] = {}
    summary = sampled_checks_summary(c)
    if summary:
        extra["sampling_disclosed"] = summary
    if mf:
        return fail("G6", c, "scoring", mf, extra or None)
    return passed("G6", c, extra or None)
