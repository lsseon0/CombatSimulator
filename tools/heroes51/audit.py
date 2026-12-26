"""51차 독립 검산: 저장된 표본 기록(거래·전투·성장 순번)만 읽어 화면·보고서와 다른 코드로 다시 센다.

실행: PYTHONPATH=. python tools/heroes51/audit.py --data <저장 폴더> [--samples 1000] [--group a_step ...] [--workers 4] [--out <json>]
- 제품 코드는 저장 파일의 위치를 찾고(tempo_run.behaviour) 견줄 결과를 읽는 데만 쓴다. 잔고·비용·한도·입장·분위수·경과 시간은 여기서 따로 센다.
- 비용·추가피해·입장 기준·기간 초기화는 공식 표(official51)의 숫자를 쓴다. 원본 엑셀을 고친 결과에는 맞지 않는다.
- 하나라도 어긋나면 어긋난 표본 번호를 적고 비정상 종료한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import sys
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.heroes51 import official51 as O  # noqa: E402
from tools.heroes51.run_all import GROUPS  # noqa: E402

PARTS = ("weapon", "head", "chest", "legs", "hands", "feet")
# G68(2026-11-12 기준) 장비 하나의 +13·+14·+15: 골드 · 비약 · 강화석. 110레벨은 강화의 비약, 115레벨은 고급 강화의 비약
COST = {110: {13: (53500, 8, 8), 14: (61500, 9, 9), 15: (70500, 10, 10)}, 115: {13: (107000, 8, 8), 14: (123000, 9, 9), 15: (141000, 10, 10)}}
ELIXIR = {110: "강화의 비약", 115: "고급 강화의 비약"}
RAID = [f"raid110_{i}" for i in range(1, 6)] + [f"raid115_{i}" for i in range(1, 5)] + ["redmoon", "redmoon_2", "redmoon_3", "redmoon_4"]


def goals(names):
    """목표 이름 → 언제 이루는가. 성장은 강화 성공, 전투는 첫 완수(콘텐츠 이름은 원본에서)."""
    g = {"115레벨 무기 +13": ("up", ["weapon115_t@13"]), "115레벨 무기 +15": ("up", ["weapon115_t@15"]), "110레벨 무기 +15": ("up", ["weapon110_t@15"]),
         "무기와 방어구 다섯 부위 모두 +13": ("up", [f"{p}115_t@13" for p in PARTS]), "무기와 방어구 다섯 부위 모두 +15": ("up", [f"{p}115_t@15" for p in PARTS])}
    g.update({f"115레벨 {nm} +13": ("up", [f"{k}115_t@13"]) for k, nm in O.PARTS})
    for nm, k in (("왕성 토파즈 홀 첫 완수", "raid110_1"), ("위대한 사역 첫 완수", "raid110_5"), ("로흘란의 바람(이루산) 첫 완수", "raid115_1"),
                  ("창조와 파괴의 성소(에메트) 첫 완수", "raid115_2"), ("시드 별궁 첫 완수", "raid115_4")):
        g[nm] = ("win", [k])
    return g


def rank(xs, q):
    """n명 가운데 올림(q·n)번째로 빠른 값. 그만큼 이루지 못했으면 None(미도달)."""
    return xs[q - 1] if q <= len(xs) else None


def sample(r, m):
    """표본 하나 → (어긋난 것 목록, {목표: 플레이 분}, 셈)."""
    bad, name, n = [], m["name"], Counter()
    ends = [(a[0] + a[1], a[1]) for a in r["acts"]]
    play = lambda t: sum(d for e, d in ends if e <= t + 1e-6)                                  # noqa: E731 - 끝난 전투의 분만 더한다(대기 제외)
    # 1. 잔고: 거래 순서대로 더하고 빼서 한 번도 음수가 아니고, 끝 재고가 기록과 같다. 귀속·일반 지갑은 원본 품목으로 따로 있다
    bal = Counter(r["open"])
    for t, out, src, cur, q, *_ in r["tx"]:
        bal[cur] += -q if out else q
        if bal[cur] < 0:
            bad.append(f"음수 잔고 {name.get(cur, cur)} {t}")
            break
    if {k: v for k, v in bal.items() if v} != {k: v for k, v in r["bal"].items() if v}:
        bad.append("끝 재고 불일치")
    # 2. 강화 비용: 시도(성공·실패) × 공식 1회 비용 = 실제로 나간 양. 골드는 두 지갑의 합
    spent = defaultdict(Counter)
    for _t, out, src, cur, q, *_ in r["tx"]:
        if out:
            spent[src]["골드" if name[cur].startswith("골드") else name[cur]] += q
    tries, free = Counter(), Counter()                           # free: 룬·쿠폰을 「재료 없이 바로 적용」으로 쓴 시도(비교안에만 있다)
    log = [g for g in r["glog"]]
    for g in log:
        if g[3] in ("ok", "fail"):
            tries[g[4]] += 1
        elif g[3] == "alt" and m["free"]:
            free[g[4]] += 1
    up = {}
    for k, c in tries.items():
        t, _, s = k.partition("@")
        fam, lv = t[:-5], t[-5:-2]
        if fam in PARTS and lv in ("110", "115"):
            gold, el, stone = COST[int(lv)][int(s)]
            pay = c - free[k]
            want = {i: q for i, q in (("골드", gold * pay), (ELIXIR[int(lv)], el * pay), ("뉴에라의 강화석", stone * pay)) if q}
            n["강화 시도"] += c
            n["룬·쿠폰 사용"] += free[k]
            if {i: q for i, q in spent[k].items() if i in ("골드", *ELIXIR.values(), "뉴에라의 강화석")} != want:
                bad.append(f"강화 비용 {k} {dict(spent[k])} ≠ {want}")
    # 3. 한도: 레이드는 전투마다 하루(09시~) 1회, 주간 보상은 한 주(목 09시~) 1회이고 지난주 오르나 10회가 있어야 한다
    start = m["start"] + dt.timedelta(minutes=1200)
    ses = r["ses"]
    when = lambda t, s: start + dt.timedelta(days=s - 1, minutes=t - ses[s - 1])               # noqa: E731
    dayof = lambda x: (x - dt.timedelta(hours=9)).date()                                       # noqa: E731
    weekof = lambda x: (dayof(x) - dt.timedelta(days=(dayof(x).weekday() - 3) % 7))            # noqa: E731 - 목요일 = 3
    day, orna = Counter(), Counter()
    for t0, d, c, win, _s, s in r["acts"]:
        if win and c in RAID:
            w = when(t0 + d, s) if m["clock"] else None
            day[(c, dayof(w) if w else s)] += 1
            if c.startswith("raid115_"):
                orna[weekof(w) if w else (s - 1) // 7] += 1
    if day and max(day.values()) > 1:
        bad.append("하루 한도 초과")
    got = [g for g in log if g[3] == "claim" and g[4] == "week_raid_orna"]
    n["주간 상자"] += len(got)
    if m["clock"]:
        weeks = []
        for g in got:
            s = max(i for i, x in enumerate(ses, 1) if x <= g[1] + 1e-6)
            weeks.append(weekof(when(g[1], s)))
        if len(set(weeks)) != len(weeks) or any(orna[w - dt.timedelta(days=7)] < 10 for w in weeks):
            bad.append("주간 레이드 보상")
    # 4. 입장: 그때 입은 장비의 강화 표 합이 공식 최소 추가피해 이상일 때만 완수가 있다
    if m["gate"]:
        ev = sorted([(g[1], 0, g) for g in log if g[3] in ("gear", "ok")] + [(a[0], 1, a) for a in r["acts"] if a[3] and a[2] in O.ENTRY], key=lambda x: (x[0], x[1]))
        have, first = {}, {}
        for t, k, x in ev:
            if k == 0:
                key = x[4]
                if x[3] == "gear":
                    for p in PARTS:
                        for lv in (110, 115):
                            if key in (f"{p}{lv}", f"w{lv}" if p == "weapon" else ""):
                                have[(p, lv)] = 12
                elif key.partition("@")[0][-5:-2] in ("110", "115") and key.partition("@")[0][:-5] in PARTS:
                    a, _, s = key.partition("@")
                    have[(a[:-5], int(a[-5:-2]))] = int(s)
            elif x[2] not in first:
                first[x[2]] = t
                wear = {p: max((lv for q, lv in have if q == p), default=None) for p in PARTS}       # 부위마다 레벨이 높은 장비를 입는다
                mine = sum(O.ADDL[("weapon" if p == "weapon" else "armor", lv)][have[(p, lv)]] for p, lv in wear.items() if lv)
                need = O.ENTRY[x[2]][0][5]
                n["첫 입장"] += 1
                if mine < need:
                    bad.append(f"입장 {x[2]} {mine} < {need}")
    # 5. 목표: 처음 이룬 접속 분 → 그때까지 끝난 전투의 분
    for g in log:
        if g[3] == "ok":
            up.setdefault(g[4], g[1])
    win = {}
    for t0, d, c, ok, *_ in r["acts"]:
        if ok:
            win.setdefault(c, t0 + d)
    out = {}
    for nm, (kind, keys) in m["goals"].items():
        ts = [(up if kind == "up" else win).get(k) for k in keys]
        out[nm] = None if any(t is None for t in ts) else round(play(max(ts)), 2)
    return bad, out, n


def shard(a):
    path, metas, n = a
    recs = json.load(gzip.open(path, "rt", encoding="utf-8"))["recs"][:n]
    return [(r["idx"],) + sample(r, metas) if not r.get("error") else (r["idx"], ["기술 중단"], {}, Counter()) for r in recs]


def main(argv=None):
    from growthsim import tempo_run as TR
    from growthsim.web.app import App
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True)
    ap.add_argument("--samples", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--group", nargs="*", default=list(GROUPS), choices=list(GROUPS))
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    t = App(Path(a.data), workers=1).tempo
    doc, fail, seen = [], 0, set()
    with Pool(a.workers) as pool:
        for g in a.group:
            src, keys, cohorts, _w = GROUPS[g]
            rid = t._inputs({"source": src, "keys": keys, "cohorts": cohorts, "samples": a.samples})["id"]
            meta = t._meta(rid)
            for k in keys:
                pack = t._pack(meta, k)
                pol, cal = pack["policies"], pack.get("calendar") or {}
                clock = (cal.get("clock") or {}) if (cal.get("clock") or {}).get("on") else None
                m = {"name": {c: v["name"] for c, v in pack["currencies"].items()}, "free": str(pol.get("alt_plan") or "").endswith("_direct"), "clock": bool(clock),
                     "start": dt.datetime.fromisoformat(clock["start_date"]) if clock else dt.datetime(2026, 12, 17),
                     "gate": bool(pol.get("entry_gate")) and any(e.get("use", True) for c in pack["contents"].values() for e in c.get("entry") or [])}
                m["goals"] = {nm: v for nm, v in goals(m["name"]).items()}
                for co in cohorts:
                    if (src, k, co) in seen:
                        continue
                    seen.add((src, k, co))
                    summ = t.result(rid, k, co)["summary"]
                    jobs = [(TR.shard_path(t.shards, TR.behaviour(pack), co, meta["orders"][0]["key"], meta["seed"], s, n), m, n) for s, n in TR.shards_of(a.samples)]
                    rows = sorted((x for part in pool.imap_unordered(shard, jobs) for x in part), key=lambda x: x[0])
                    errs = [(i, b) for i, b, _o, _n in rows if b]
                    cnt = sum((x[3] for x in rows), Counter())
                    if [x[0] for x in rows] != list(range(a.samples)):
                        errs.append((-1, ["표본 번호가 빠졌다"]))
                    same = 0
                    for s in summ["steps"]["rows"]:
                        if s["name"] not in m["goals"]:
                            continue
                        xs = sorted(x[2][s["name"]] for x in rows if x[2].get(s["name"]) is not None)
                        q = {p: rank(xs, math.ceil(a.samples * v / 100)) for p, v in (("p50", 50), ("p90", 90), ("p95", 95))}
                        mine = {"achieved": len(xs), "by_plan": sum(1 for x in xs if x <= s["plan"] + 1e-6), "mean": round(sum(xs) / len(xs), 1) if xs else None, **q}
                        tm = s["time"]["play"]
                        theirs = {"achieved": tm["achieved"], "by_plan": s["by_plan"], "mean": None if tm["mean"] is None else round(tm["mean"], 1),
                                  **{p: tm[p] for p in q}}
                        ok = all(mine[z] is None and theirs[z] is None or mine[z] is not None and theirs[z] is not None and abs(mine[z] - theirs[z]) < 0.11 for z in mine)
                        same += ok
                        if not ok:
                            errs.append((-1, [f"{s['name']}: 재계산 {mine} ≠ 화면 {theirs}"]))
                    fail += len(errs)
                    doc.append({"group": g, "source": src, "cond": k, "cohort": co, "samples": len(rows), "goals_same": same, "checked": dict(cnt), "bad": errs[:10], "bad_n": len(errs)})
                    print(f"{g} {k} {co}: {len(rows)}명 · 목표 {same}개 일치 · {dict(cnt)} · 어긋남 {len(errs)}", *[str(e)[:200] for e in errs[:3]], flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("모두 일치" if not fail else f"어긋남 {fail}건", "·", len(doc), "칸 ·", sum(d["samples"] for d in doc), "표본")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
