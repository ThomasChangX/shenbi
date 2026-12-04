#!/usr/bin/env python3
"""第八轮单快照成本／速度取证（只读）。按会话血缘分组，不重复记账；输出 round8-cost.json 供材料生成直接取数。"""
from __future__ import annotations

import collections
import datetime
import json
import pathlib
import re
import sqlite3
import zoneinfo

MAIN = "sess_968dbcc7-35e3-4d76-a5f7-395d7b87e36c"
ADIR = pathlib.Path("/Users/xiaotiac/.zcode/cli/agents") / MAIN
db = sqlite3.connect("file:/Users/xiaotiac/.zcode/cli/db/db.sqlite?mode=ro", uri=True, timeout=30)
db.row_factory = sqlite3.Row
snap = datetime.datetime.now()
SNAP = snap.isoformat(timespec="seconds")
T0 = int(datetime.datetime(2026, 12, 4, 2, 27).timestamp() * 1000)
T02 = int(datetime.datetime(2026, 12, 4, 2).timestamp() * 1000)
OUT: dict = {"snapshot": SNAP}


def ts(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).isoformat(timespec="seconds") if ms else None


agent_meta = {}
for d in sorted(ADIR.glob("agent_*")):
    p = d / "metadata.json"
    if p.exists():
        agent_meta["sess_subagent_" + d.name] = json.loads(p.read_text())

# 无界面主会话：标题即 prompt 原文（「这是一个…」）；外加两次 /sdd-next 冷启动（目录 /tmp/sdd_cold*）
headless = db.execute(
    "select id, parent_id, directory, time_created, title from session where time_created >= ? and id != ? "
    "and parent_id is null and task_type = 'interactive' and (title like '这是一个%' or directory like '/tmp/sdd_cold%') "
    "order by time_created",
    (T0, MAIN),
).fetchall()
head_main = {r["id"] for r in headless}
cold = {r["id"] for r in headless if (r["directory"] or "").startswith("/tmp/sdd_cold")}
head_sub: set[str] = set()
for hm in head_main:
    for d in sorted((pathlib.Path("/Users/xiaotiac/.zcode/cli/agents") / hm).glob("agent_*")):
        head_sub.add("sess_subagent_" + d.name)
own = {MAIN} | head_main | head_sub | set(agent_meta)


def grp(sid):
    if sid == MAIN:
        return "父会话"
    if sid in agent_meta:
        return "会话子 agent"
    if sid in cold:
        return "冷启动"
    if sid in head_main:
        return "无界面主会话"
    if sid in head_sub:
        return "无界面子 agent"
    return None


rows = db.execute(
    "select session_id, model_id, count(*) n, sum(input_tokens) i, sum(output_tokens) o, sum(cache_read_input_tokens) c, "
    "sum(computed_total_tokens) t, sum(duration_ms) d, min(started_at) s, max(completed_at) e from model_usage "
    "where started_at > ? group by session_id, model_id",
    (T02,),
).fetchall()
agg: dict[tuple[str, str], dict] = {}
for r in rows:
    g = grp(r["session_id"])
    if g is None:
        continue
    a = agg.setdefault((g, r["model_id"]), dict(n=0, i=0, o=0, c=0, t=0, d=0, s=None, e=None))
    for f in ("n", "i", "o", "c", "t", "d"):
        a[f] += r[f] or 0
    a["s"] = min(a["s"] or r["s"], r["s"])
    a["e"] = max(a["e"] or r["e"], r["e"])
gtot: dict[str, dict] = collections.OrderedDict()
for (g, m), a in sorted(agg.items()):
    gt = gtot.setdefault(g, dict(n=0, i=0, o=0, c=0, t=0, d=0, sessions=0, models=collections.Counter()))
    for f in ("n", "i", "o", "c", "t", "d"):
        gt[f] += a[f]
    gt["models"][m] += a["t"]
cnt = {"父会话": 1, "会话子 agent": len(agent_meta), "无界面主会话": len(head_main - cold), "无界面子 agent": len(head_sub), "冷启动": len(cold)}
tot = dict(n=0, i=0, o=0, c=0, t=0, d=0)
for g, a in gtot.items():
    a["sessions"] = cnt[g]
    for f in tot:
        tot[f] += a[f]
OUT["groups"] = {g: {**a, "models": dict(a["models"])} for g, a in gtot.items()}
OUT["total"] = tot
ds = sum(a["t"] for (g, m), a in agg.items() if m == "deepseek-v4-flash")
OUT["deepseek_total"] = ds

# ---- 金额 ----
TZ = zoneinfo.ZoneInfo("Asia/Shanghai")
PRICE = {"peak": (0.006, 0.30, 1.20), "off": (0.003, 0.15, 0.60)}


def band(ms):
    dt = datetime.datetime.fromtimestamp(ms / 1000, TZ)
    return "peak" if dt.weekday() < 5 and (9 <= dt.hour < 12 or 14 <= dt.hour < 18) else "off"


money = {"peak": 0.0, "off": 0.0}
money_item = {"hit": 0.0, "miss": 0.0, "out": 0.0}
hit = miss = out = 0
per_group_money = collections.Counter()
per_round_money = collections.Counter()
seat_money = collections.Counter()
for r in db.execute(
    "select session_id, input_tokens i, output_tokens o, cache_read_input_tokens c, started_at s from model_usage "
    "where model_id='deepseek-v4-flash' and started_at > ?",
    (T02,),
):
    g = grp(r["session_id"])
    if g is None:
        continue
    ph, pm, po = PRICE[band(r["s"])]
    c = r["c"] or 0
    cost = (c * ph + (r["i"] - c) * pm + r["o"] * po) / 1e6
    money[band(r["s"])] += cost
    hit += c; miss += r["i"] - c; out += r["o"]
    money_item["hit"] += c * ph / 1e6; money_item["miss"] += (r["i"] - c) * pm / 1e6; money_item["out"] += r["o"] * po / 1e6
    per_group_money[g] += cost
    seat_money[r["session_id"]] += cost
OUT["money"] = {"peak": money["peak"], "off": money["off"], "total": money["peak"] + money["off"], "hit": hit, "miss": miss, "out": out, "by_group": dict(per_group_money), "usd": money_item}
OUT["seat_money"] = dict(seat_money)

# ---- 逐席 ----
seats = []
for sid, m in sorted(agent_meta.items(), key=lambda kv: kv[1].get("createdAt", "")):
    ms = (m.get("profileSnapshot") or {}).get("modelSelection") or {}
    u = db.execute(
        "select count(*) n, sum(computed_total_tokens) t, sum(cache_read_input_tokens) c, sum(input_tokens) i, sum(output_tokens) o, "
        "sum(duration_ms) d, min(started_at) s, max(completed_at) e from model_usage where session_id=?",
        (sid,),
    ).fetchone()
    if not u["n"]:
        continue
    seats.append(dict(created=m.get("createdAt", ""), desc=m.get("description") or "", model=ms.get("modelId") or "(继承)",
                      status=m.get("status"), n=u["n"], t=u["t"], new_in=(u["i"] or 0) - (u["c"] or 0), out=u["o"] or 0,
                      wall_s=((u["e"] or 0) - (u["s"] or 0)) / 1000, tools=m.get("totalTokens")))
OUT["seats"] = seats


def cat(dsc: str) -> str:
    k = re.sub(r"^Independent scoring (round (\d+)).*", r"评分 第\2轮", dsc)
    k = re.sub(r"^Independent scoring \((DeepSeek|GLM) (seat|architect)\)$", "评分 第2轮", k)
    k = re.sub(r"^(Panel-1 analysis).*", r"\1（第一轮分析）", k)
    k = re.sub(r"^(R6 real-app).*", "第六轮真实应用探针", k)
    k = re.sub(r"^(Real-app|Post-restart).*", "smoke／加载证明", k)
    k = re.sub(r"^(Map|Agent-definition|Measure|Compress).*", "早期测量子 agent（5 个）", k)
    k = re.sub(r"^R8 .*", "第八轮探针", k)
    return k


rc = collections.OrderedDict()
for s in seats:
    a = rc.setdefault(cat(s["desc"]), dict(seats=0, n=0, t=0, new_in=0, out=0, wall=0.0))
    a["seats"] += 1; a["n"] += s["n"]; a["t"] += s["t"]; a["new_in"] += s["new_in"]; a["out"] += s["out"]; a["wall"] += s["wall_s"]
OUT["rounds"] = rc
cold_rows = []
for cid in sorted(cold):
    s = db.execute("select directory, title from session where id=?", (cid,)).fetchone()
    u = db.execute("select count(*) n, sum(computed_total_tokens) t, sum(input_tokens) i, sum(cache_read_input_tokens) c, sum(output_tokens) o, min(started_at) s0, max(completed_at) e0 from model_usage where session_id=?", (cid,)).fetchone()
    cold_rows.append(dict(dir=s["directory"], title=s["title"], n=u["n"], t=u["t"], new_in=(u["i"] or 0) - (u["c"] or 0), out=u["o"] or 0, s=ts(u["s0"])[11:19], e=ts(u["e0"])[11:19]))
OUT["cold"] = cold_rows
sc = [k for k in rc if k.startswith("评分")]
OUT["scoring_total"] = sum(rc[k]["t"] for k in sc)
OUT["scoring_keys"] = sc

# ---- 非本次血缘的会话（按用量时间圈，不按会话创建时间）----
non = {}
for r in db.execute(
    "select m.session_id sid, s.title, s.directory, count(*) n, sum(m.computed_total_tokens) t, min(m.started_at) s, max(m.completed_at) e, "
    "group_concat(distinct m.model_id) mm from model_usage m join session s on s.id=m.session_id where m.started_at > ? group by m.session_id",
    (T02,),
):
    if r["sid"] in own:
        continue
    non[r["sid"]] = dict(title=r["title"], dir=r["directory"], n=r["n"], t=r["t"], s=ts(r["s"])[11:19], e=ts(r["e"])[11:19], mm=r["mm"])
# 子会话并入其父会话（parent_id 非空）
parents = {sid: db.execute("select parent_id from session where id=?", (sid,)).fetchone()["parent_id"] for sid in non}
merged: dict[str, dict] = {}
for sid, v in non.items():
    top = sid
    while parents.get(top) in non:
        top = parents[top]
    a = merged.setdefault(top, dict(title=v["title"], dir=v["dir"], sessions=0, n=0, t=0, s=v["s"], e=v["e"], mm=set()))
    a["sessions"] += 1; a["n"] += v["n"]; a["t"] += v["t"]; a["s"] = min(a["s"], v["s"]); a["e"] = max(a["e"], v["e"]); a["mm"] |= set(v["mm"].split(","))
OUT["non_lineage"] = sorted((dict(title=a["title"], dir=a["dir"], sessions=a["sessions"], n=a["n"], t=a["t"], s=a["s"], e=a["e"], mm=sorted(a["mm"])) for a in merged.values()), key=lambda a: a["s"])

# ---- 速度 ----
p = db.execute("select count(*) n, sum(duration_ms) d, min(started_at) s, max(completed_at) e from model_usage where session_id=?", (MAIN,)).fetchone()
tool_s = (db.execute("select sum(duration_ms) d, count(*) n from tool_usage where session_id=?", (MAIN,)).fetchone()) or {}
tool_by_status = {r["status"]: (r["n"], (r["d"] or 0) / 1000) for r in db.execute("select status, count(*) n, sum(duration_ms) d from tool_usage where session_id=? group by status", (MAIN,))}
sub_wall = sum(s["wall_s"] for s in seats)
head_wall = 0.0
for hm in head_main:
    d = db.execute("select min(started_at) s, max(completed_at) e from model_usage where session_id=?", (hm,)).fetchone()
    if d["s"] and d["e"]:
        head_wall += (d["e"] - d["s"]) / 1000
rows2 = db.execute("select started_at s, completed_at e, duration_ms d, model_id m from model_usage where session_id=? order by started_at", (MAIN,)).fetchall()
gaps = []
prev = None
for r in rows2:
    if prev and r["s"] and (r["s"] - prev) / 1000 > 1200:
        gaps.append((prev, r["s"]))
    prev = r["e"] or r["s"]
busy = sum(r["d"] or 0 for r in rows2) / 1000
wall = ((p["e"] or 0) - (p["s"] or 0)) / 1000
buckets: dict[int, dict] = {}
for r in rows2:
    if not r["e"]:
        continue
    b = buckets.setdefault(r["s"] // 3600000, {"n": 0, "model": 0.0, "iv": [], "models": set()})
    b["n"] += 1; b["model"] += (r["d"] or 0) / 1000; b["iv"].append((r["s"], r["e"])); b["models"].add(r["m"])
bl = []
for h in sorted(buckets):
    b = buckets[h]
    iv = sorted(b["iv"]); union = 0; cs = ce = None
    for s, e in iv:
        if ce is None or s > ce:
            if ce is not None:
                union += ce - cs
            cs, ce = s, e
        else:
            ce = max(ce, e)
    union += ce - cs
    span = (max(e for _, e in iv) - iv[0][0]) / 1000
    bl.append(dict(hour=ts(h * 3600000)[11:13], n=b["n"], model=b["model"], span=span, idle=span - union / 1000, models=sorted(b["models"])))
OUT["speed"] = dict(wall=wall, busy=busy, tool_s=(tool_s["d"] or 0) / 1000, tool_n=tool_s["n"], tool_by_status=tool_by_status, sub_wall=sub_wall, head_wall=head_wall,
                    gaps=[(ts(a)[11:19], ts(b)[11:19], (b - a) / 1000) for a, b in gaps], buckets=bl, req=p["n"],
                    buckets_span_sum=sum(x["span"] for x in bl), buckets_idle_sum=sum(x["idle"] for x in bl))
sp = OUT["speed"]
sp["gap_sum"] = sum(g[2] for g in sp["gaps"])
sp["boundary_wait"] = sp["wall"] - sp["gap_sum"] - sp["buckets_span_sum"]
sp["work_upper"] = sp["busy"] + sp["tool_s"] + sp["sub_wall"] + sp["head_wall"]
pathlib.Path("/tmp/sdd_panel/round8-cost.json").write_text(json.dumps(OUT, ensure_ascii=False, indent=1), encoding="utf-8")
print("snapshot", SNAP)
for g, a in OUT["groups"].items():
    print(f"{g:10} sessions={a['sessions']:3} req={a['n']:4} tok={a['t']:>11,} new_in={a['i']-a['c']:>10,} cache={a['c']:>11,} models={ {k[:10]: v for k, v in a['models'].items()} }")
print("total", {k: v for k, v in tot.items()}, "deepseek", ds)
print("money", OUT["money"])
for k, a in rc.items():
    print(f"  {k:22} seats={a['seats']:2} req={a['n']:4} tok={a['t']:>10,} new_in={a['new_in']:>9,} out={a['out']:>8,} wall={a['wall']/60:6.1f}m")
print("scoring total", OUT["scoring_total"])
print("cold", cold_rows)
print("non-lineage:"); [print("  ", x) for x in OUT["non_lineage"]]
print("speed", {k: (round(v, 1) if isinstance(v, float) else v) for k, v in sp.items() if k not in ("buckets", "gaps")})
for x in bl:
    print("  ", x["hour"], x["n"], round(x["model"], 1), round(x["span"], 1), round(x["idle"], 1), x["models"])
print("gaps", sp["gaps"])
