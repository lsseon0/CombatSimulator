"""52차 독립 검산: 저장된 표본 기록(거래·전투·성장 순번)만 읽어 화면·보고서와 다른 코드로 다시 센다.

실행: PYTHONPATH=. python tools/heroes52/audit.py --data <저장 폴더> [--samples 1000] [--group a_all ...] [--workers 4] [--out <json>]
- 51차 검산(잔고·강화 비용·주간 상자·입장·목표 시각)을 그대로 돌리고, 52차에 더한 규칙을 센다:
  출정 횟수와 허가증(지급이 끝나는 날), 미션의 요구 횟수(1월 7일 앞뒤), 완수 골드와 귀속 비율, 결사대 주 2회, 인장 하루 15개, 코어 부스트 하루 10회, 쿠폰 평생 18장, 와드네 승급 비용·차례, 도약 임무 한 번씩.
- 횟수·금액·비율·재료는 공식 표에서 이 파일에 따로 옮겨 적은 숫자다(원본을 만든 코드의 상수를 다시 쓰지 않는다). 원본 엑셀을 고친 결과에는 맞지 않는다.
- 하나라도 어긋나면 어긋난 표본 번호를 적고 비정상 종료한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.heroes51 import audit as A51  # noqa: E402
from tools.heroes52.run_all import GROUPS  # noqa: E402

DAY1 = {*(f"raid110_{i}" for i in range(1, 6)), *(f"raid115_{i}" for i in range(1, 5)), "redmoon", "redmoon_2", "redmoon_3", "redmoon_4", *(f"wadne_{i}" for i in range(1, 5)), "knight"}
WEEK1 = {"special"}
NO_PERMIT = {"knight", "special"}
LAST = dt.date(2027, 1, 7)                                     # N10977: 이날 점검에서 허가증 지급이 없어지고 미션 횟수가 준다
# 수령 → (세는 전투, 기간, 지금 횟수, 예고된 횟수(P1267), 예고된 횟수로 세기 시작하는 날)
MISSION = {"mission_day_ardri": ("raid110", "day", 2, 2, LAST), "mission_day_orna": ("raid115", "day", 2, 2, LAST), "mission_week_redmoon": ("redmoon", "week", 5, 4, LAST),
           "mission_week_ardri": ("raid110", "week", 10, 7, LAST), "mission_week_orna": ("raid115", "week", 10, 7, LAST), "mission_month_orna": ("raid115", "month", 30, 20, LAST),
           "week_raid_orna": ("raid115", "last week", 10, 7, LAST + dt.timedelta(days=7))}
# 완수 골드(P1259·P1244)와 귀속 비율(P1259: 코어 안 씀, 씀)
GOLD = {"raid110": (97_100, 85, 70), "raid115": (131_700, 65, 50), "wadne": (143_500, 40, 20), "redmoon": (28_800, 75, 75), "niflheim": (22_100, 75, 75),
        "squad": (220_000, 75, 75), "knight": (211_200, 75, 75), "special": (73_300, 40, 40)}
PER_WEEK = {"squad": 2}                                        # 결사대: 들어갈 수는 있지만 보상은 전투마다 주 2회
PER_DAY = {"niflheim": 3}
# G159 와드네 장비 승급: 무기 초급·중급, 방어구 한 부위 초급·중급
UP_W = {2: {"골드": 1_000_000, "와드네 승급석: 무기": 1, "스렝의 정수": 1, "와드네의 파편: 무기": 1, "예리한 와드네의 결정": 10, "프리미엄 강화의 룬 (120레벨)": 2, "자르딘 강철": 15},
        3: {"골드": 1_500_000, "와드네 승급석: 무기": 2, "스피노스의 정수": 2, "와드네의 파편: 무기": 2, "예리한 와드네의 결정": 10, "가벼운 와드네의 결정": 10,
            "프리미엄 강화의 룬 (120레벨)": 2, "고급 강화의 비약": 10, "자르딘 강철": 33}}
ARMOR = {"head": ("머리 방어구", "스렝의 정수", "단단한"), "legs": ("다리 방어구", "스피노스의 정수", "매끈한"), "chest": ("가슴 방어구", "고르바스의 정수", "견고한"),
         "hands": ("손 방어구", "모르간트의 정수", "굳건한"), "feet": ("발 방어구", "모르간트의 정수", "굳건한")}
ADDL120 = {"weapon": (3750, 3850, 3950), "armor": (750, 780, 810)}                    # 일반 · 초급 · 중급
NEED120 = {"wadne_1": 7150, "wadne_2": 7250, "wadne_3": 7350, "wadne_4": 7450, "knight": 7150, "special": 7550}
PARTS = A51.PARTS
# 조건 U8: 게브네 1개 = 70만 골드 + 강화석 10 + 신비의 힘: 파편 3(P1181), 봉인된 힘 분해 1만 골드(H4892) → 파편(P1114)
GEBNE, MAKE, FEE = "게브네의 강화석", {"골드": 700_000, "뉴에라의 강화석": 10, "신비의 힘: 파편": 3}, 10_000
SHARDS = {"밀레드의 봉인된 힘": 4, "에메트의 봉인된 힘": 40, "야르니르의 봉인된 힘": 40, "브레스의 달빛 봉인된 힘": 40, "브레스의 그림자 봉인된 힘": 40}


def up_cost(part, st):
    if part == "weapon":
        return UP_W[st]
    stone, ess, cr = ARMOR[part]
    base = {"골드": 500_000, f"와드네 승급석: {stone}": 1, ess: 1, f"와드네의 파편: {stone}": 1, f"{cr} 와드네의 결정": 5, "프리미엄 방어구 강화의 룬 (120레벨)": 1, "자르딘 강철": 5}
    return base if st == 2 else {**base, "골드": 750_000, "자르딘 강철": 11, "고급 강화의 비약": 5}


def goals(route):
    g = A51.goals(None)
    g["기사단 첫 완수"] = ("win", ["knight"])
    if route == "c":
        g.update({"와드네 무기 보유": ("up", ["w120_weapon@1"]), "초급 와드네 무기": ("up", ["w120_weapon@2"]), "중급 와드네 무기": ("up", ["w120_weapon@3"]),
                  "와드네 장비 여섯 부위": ("up", [f"w120_{p}@1" for p in PARTS]), "여섯 부위 모두 초급": ("up", [f"w120_{p}@2" for p in PARTS]),
                  "여섯 부위 모두 중급": ("up", [f"w120_{p}@3" for p in PARTS]), "115레벨 반지 1 +18": ("up", ["acc_ring1@18"])})
    return g


def family(c):
    return next((k for k in GOLD if c.startswith(k)), None)


def sample(r, m):
    bad, out, n = A51.sample(r, m)
    bad = [b for b in bad if b != "하루 한도 초과"]                  # 51차의 「하루 1회」는 허가증이 없던 때의 규칙이라 아래 6번이 대신 센다
    name, core = m["name"], m["core"]
    start = m["start"] + dt.timedelta(minutes=1200)
    ses = r["ses"]
    dayof = lambda t, s: (start + dt.timedelta(days=s - 1, minutes=t - ses[s - 1]) - dt.timedelta(hours=9)).date()        # noqa: E731
    weekof = lambda d: d - dt.timedelta(days=(d.weekday() - 3) % 7)                                                    # noqa: E731
    who = {}                                                   # 접속 분 → 그때 끝난 전투
    wins, fam = Counter(), Counter()
    for t0, d, c, ok, _s, s in r["acts"]:
        if ok:
            day = dayof(t0 + d, s)
            wins[(c, weekof(day) if c in WEEK1 else day)] += 1
            fam[c] += 1
            who[round(t0 + d, 6)] = (c, day)
    # 6. 출정 횟수: 기간에 한 번. 더 이긴 만큼 그 전투의 이름으로 허가증을 냈다
    paid = Counter(t[2][4:] for t in r["tx"] if t[1] and t[2].startswith("run:") for _ in range(t[4]))
    over = Counter()
    for (c, _p), k in wins.items():
        if c in DAY1 | WEEK1 and k > 1:
            over[c] += k - 1
    if over != paid:
        bad.append(f"출정 횟수 {dict(over)} ≠ 허가증 {dict(paid)}")
    if any(c in NO_PERMIT for c in over):
        bad.append("허가증을 쓸 수 없는 전투를 더 이김")
    if any(name[t[3]] != "길드 출정 허가증" for t in r["tx"] if t[2].startswith("run:")):
        bad.append("허가증이 아닌 것으로 입장")
    n["허가증 사용"] += sum(paid.values())
    # 7. 완수 골드: 이긴 횟수 × 공식 금액, 귀속분은 비율만큼(소수점 내림)
    gold, bound, per, seals, cores = Counter(), Counter(), Counter(), Counter(), Counter()
    for t, o, src, cur, q, *_ in r["tx"]:
        if o or not src.startswith("R/") or src.count("/") < 2:
            continue
        _r, c, kind = src.split("/", 2)
        if kind == "gold":
            gold[c] += q
            if name[cur] != "골드":
                bound[c] += q
        elif name[cur] == "여정의 인장" and kind == "seal":
            hit = who.get(round(t, 6))
            if hit is None or hit[0] != c:
                bad.append(f"인장을 준 전투가 없음 {c} {t}")
                break
            seals[hit[1]] += q
        elif kind == "elixir_core":
            hit = who.get(round(t, 6))
            cores[hit[1] if hit else None] += 1
    for (c, p), k in wins.items():
        f = family(c)
        if f in PER_WEEK:
            per[(c, weekof(p))] += k
        elif f in PER_DAY:
            per[(c, p)] += min(k, PER_DAY[f])
        elif f:
            per[(c, p)] += k
    pays = Counter()
    for (c, _p), k in per.items():
        pays[c] += min(k, PER_WEEK.get(family(c), k))
    for c in set(pays) | set(gold):
        amount, b0, b1 = GOLD[family(c)]
        if gold[c] != amount * pays[c]:
            bad.append(f"완수 골드 {c} {gold[c]} ≠ {amount} × {pays[c]}")
        elif abs(bound[c] - amount * pays[c] * (b1 if core else b0) / 100) > pays[c] + 1e-6:
            bad.append(f"귀속 비율 {c} {bound[c] / gold[c]:.3f}")
        n["완수 골드"] += pays[c]
    # 8. 하루 상한: 전투 인장 15개, 코어 부스트 10회. 쿠폰은 캐릭터당 18장
    if seals and max(seals.values()) > 15:
        bad.append(f"하루 인장 {max(seals.values())}")
    if None in cores or cores and max(cores.values()) > 10:
        bad.append(f"하루 코어 {cores}")
    if cores and not core:
        bad.append("코어를 끈 조건에서 코어 보상")
    n["코어 비약"] += sum(cores.values())
    coup = sum(t[4] for t in r["tx"] if not t[1] and t[2] == "seal_coupon")
    if coup > 18:
        bad.append(f"쿠폰 {coup}장")
    n["쿠폰"] += coup
    # 8-1. 날짜가 있는 규칙: 허가증은 하루 3장, 1월 7일 전까지만. 미션은 그날의 요구 횟수를 그 기간에 채운 뒤에만, 기간마다 한 번
    begin = [z[1] for z in r["rules"]["ses_pos"]]                # 접속마다 시작할 때의 성장 기록 줄 수
    month = lambda d: d.replace(day=1)                                                         # noqa: E731
    size = {"day": lambda d: d, "week": weekof, "month": month}
    given, once = Counter(), Counter()
    for j, g in enumerate(r["glog"]):
        if g[3] != "claim":
            continue
        s = bisect_right(begin, j)
        day = (start + dt.timedelta(days=s - 1) - dt.timedelta(hours=9)).date()
        if g[4] == "permit_guild":
            given[day] += 1
        base = g[4].removesuffix("_next")
        if base not in MISSION:
            continue
        fam_, per_, now, later, turn = MISSION[base]
        need = later if m["late"] and day >= turn else now
        last = per_ == "last week"
        of = size["week" if last else per_]
        want = of(day) - dt.timedelta(days=7) if last else of(day)
        won = sum(1 for t0, d, c, ok, _s, z in r["acts"] if ok and c.startswith(fam_) and z <= s and t0 + d <= g[1] + 1e-6 and of(dayof(t0 + d, z)) == want)
        once[(base, of(day))] += 1
        n["미션 수령"] += 1
        if won < need or g[4] != base and not (m["late"] and day >= turn):
            bad.append(f"미션 {g[4]} {day} {won} < {need}")
    if once and max(once.values()) > 1:
        bad.append("한 기간에 미션 보상을 두 번 받음")
    if given and (not m["permit"] or max(given) >= LAST or max(given.values()) > 1):
        bad.append(f"허가증 지급 {len(given)}일, 마지막 {max(given)}")
    if sum(t[4] for t in r["tx"] if not t[1] and t[2] == "permit_guild") != 3 * len(given):
        bad.append("허가증 장수")
    n["허가증 받은 날"] += len(given)
    # 8-2. 게브네의 강화석: 만든 수 = 넣은 수 = 「보조재를 넣음」 기록 수, 재료는 제작식의 배수, 파편은 분해한 봉인된 힘의 몫만큼. 이 조건이 아니면 한 줄도 없다
    whole, broken, used, laid = Counter(), Counter(), Counter(), Counter()
    for _t, o, src, cur, q, *_ in r["tx"]:
        nm = "골드" if name[cur].startswith("골드") else name[cur]
        if src == "gebne_make":
            whole[(o, nm)] += q
        elif src.startswith("sealed_"):
            broken[(o, nm)] += q
        elif o and nm == GEBNE:
            used[src] += q
    made = whole[(0, GEBNE)]
    for g in r["glog"]:
        if g[3] == "alt" and m["gebne"]:
            laid[g[4]] += 1
    tries = Counter(g[4] for g in r["glog"] if g[3] in ("ok", "fail"))
    if not m["gebne"] and (whole or broken or used):
        bad.append("게브네를 켜지 않은 조건에서 제작·분해")
    if used != laid or sum(used.values()) != made or any(n_ > tries[k] for k, n_ in used.items()):
        bad.append(f"게브네 제작 {made} · 넣음 {dict(used)} · 기록 {dict(laid)}")
    lost = Counter()
    for g in r["glog"]:                                              # 공식 표: +13은 3번, +14는 4번, +15는 5번 연속 실패하면 다음이 확정
        if g[3] == "alt" and m["gebne"] and lost[g[4]] >= int(g[4].partition("@")[2]) - 10:
            bad.append(f"확정된 시도에 게브네 {g[4]}")
        if g[3] in ("ok", "fail"):
            lost[g[4]] = 0 if g[3] == "ok" else lost[g[4]] + 1
    if {k: v for (o, k), v in whole.items() if o} != {k: v * made for k, v in MAKE.items() if made}:
        bad.append(f"게브네 재료 {dict(whole)}")
    seals_ = {k: v for (o, k), v in broken.items() if o and k != "골드"}
    if broken[(1, "골드")] != FEE * sum(seals_.values()) or broken[(0, "신비의 힘: 파편")] != sum(SHARDS[k] * v for k, v in seals_.items()):
        bad.append(f"봉인된 힘 분해 {dict(broken)}")
    n["게브네"] += made
    # 9. 와드네 승급: 표의 재료 그대로, 앞 단계 뒤에만. 도약 보상은 한 번씩
    if m["route"] == "c":
        spent, done = defaultdict(Counter), {}
        for _t, o, src, cur, q, *_ in r["tx"]:
            if o and src.startswith("w120_"):
                spent[src]["골드" if name[cur].startswith("골드") else name[cur]] += q
        for j, g in enumerate(r["glog"]):
            if g[3] == "ok" and g[4].startswith("w120_"):
                if g[4] in done:
                    bad.append(f"두 번 올림 {g[4]}")
                done[g[4]] = j
        for k, j in done.items():
            part, _, st = k[5:].partition("@")
            if int(st) > 1:
                n["와드네 승급"] += 1
                if dict(spent[k]) != up_cost(part, int(st)):
                    bad.append(f"승급 비용 {k} {dict(spent[k])}")
                if done.get(f"w120_{part}@{int(st) - 1}", 10 ** 9) > j:
                    bad.append(f"승급 차례 {k}")
        cl = Counter(g[4] for g in r["glog"] if g[3] == "claim" and g[4].startswith("leap"))
        rw = Counter((t[0], t[2], t[3]) for t in r["tx"] if not t[1] and "/leap" in t[2])
        one = Counter(k[1:] for k in rw)
        n["도약 보상"] += sum(cl.values()) + len(one)
        if cl and max(cl.values()) > 1 or one and max(one.values()) > 1:
            bad.append("도약 보상을 두 번 받음")
        # 10. 입장: 부위마다 높은 레벨을 입었을 때의 추가피해(보급 115 +12 또는 와드네)가 공식 최소값 이상
        ev = sorted([(t0, 1, c) for t0, _d, c, ok, *_ in r["acts"] if ok and c in NEED120] + [(g[1], 0, g[4]) for g in r["glog"] if g[3] == "ok" and g[4].startswith("w120_")], key=lambda x: x[:2])
        have, seen = {p: 0 for p in PARTS}, set()
        for _t, k, x in ev:
            if k == 0:
                part, _, st = x[5:].partition("@")
                have[part] = max(have[part], int(st))
            elif x not in seen:
                seen.add(x)
                mine = sum(ADDL120["weapon" if p == "weapon" else "armor"][s - 1] if s else m["plain"]["weapon" if p == "weapon" else "armor"] for p, s in have.items())
                n["와드네 첫 입장"] += 1
                if mine < NEED120[x]:
                    bad.append(f"입장 {x} {mine} < {NEED120[x]}")
    return bad, out, n


def shard(a):
    path, metas, n = a
    recs = json.load(gzip.open(path, "rt", encoding="utf-8"))["recs"][:n]
    return [(r["idx"],) + sample(r, metas) if not r.get("error") else (r["idx"], ["기술 중단"], {}, Counter()) for r in recs]


def main(argv=None):
    from growthsim import tempo_run as TR
    from growthsim.web.app import App
    from tools.heroes51 import official51 as O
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
            meta, route = t._meta(rid), src.split("_")[-2]
            for k in keys:
                pack = t._pack(meta, k)
                pol, clock = pack["policies"], pack["calendar"]["clock"]
                m = {"name": {c: v["name"] for c, v in pack["currencies"].items()}, "free": str(pol.get("alt_plan") or "").endswith("_direct"), "clock": True, "route": route,
                     "start": dt.datetime.fromisoformat(clock["start_date"]), "gate": route != "c", "core": k in ("U2", "U6"), "permit": k in ("U3", "U6"), "late": k == "U7", "gebne": k == "U8", "goals": goals(route),
                     "plain": {p: O.ADDL[(p, 115)][12] for p in ("weapon", "armor")}}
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
                    same, names = 0, []
                    for s in summ["steps"]["rows"]:
                        if s["name"] not in m["goals"]:
                            continue
                        names.append(s["name"])
                        xs = sorted(x[2][s["name"]] for x in rows if x[2].get(s["name"]) is not None)
                        q = {p: A51.rank(xs, math.ceil(a.samples * v / 100)) for p, v in (("p50", 50), ("p90", 90), ("p95", 95))}
                        mine = {"achieved": len(xs), "by_plan": sum(1 for x in xs if x <= s["plan"] + 1e-6), "mean": round(sum(xs) / len(xs), 1) if xs else None, **q}
                        tm = s["time"]["play"]
                        theirs = {"achieved": tm["achieved"], "by_plan": s["by_plan"], "mean": None if tm["mean"] is None else round(tm["mean"], 1), **{p: tm[p] for p in q}}
                        ok = all(mine[z] is None and theirs[z] is None or mine[z] is not None and theirs[z] is not None and abs(mine[z] - theirs[z]) < 0.11 for z in mine)
                        same += ok
                        if not ok:
                            errs.append((-1, [f"{s['name']}: 재계산 {mine} ≠ 화면 {theirs}"]))
                    if not same:
                        errs.append((-1, ["견준 목표가 없다"]))
                    fail += len(errs)
                    doc.append({"group": g, "source": src, "cond": k, "cohort": co, "samples": len(rows), "goals_same": same, "checked": dict(cnt), "bad": errs[:10], "bad_n": len(errs)})
                    print(f"{g} {k} {co}: {len(rows)}명 · 목표 {same}개 일치 · {dict(cnt)} · 어긋남 {len(errs)}", *[str(e)[:260] for e in errs[:3]], flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("모두 일치" if not fail else f"어긋남 {fail}건", "·", len(doc), "칸 ·", sum(d["samples"] for d in doc), "표본")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
