"""표본 한 명 다시 실행: 원본 엑셀의 한 조건을 표본 번호 하나로 돌려 투자 순서를 시각 순으로 보인다(본 실행과 같은 시드·같은 기록).

실행: PYTHONPATH=. python tools/heroes51/sample.py heroes_kr_route_a_51.xlsx N01 53 [--cohort base_120] [--seed 4801] [--item 여정의 인장]
- --item을 주면 그 품목의 거래를 한 줄씩(받은 곳·쓴 곳·잔고) 보인다.
"""
from __future__ import annotations

import argparse
import sys
from bisect import bisect_right
from collections import Counter, OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim import econ as E  # noqa: E402
from growthsim import tempo_run as TR  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from growthsim import workbook as WB  # noqa: E402

KIND = {"gate": "입장이 막힘", "enter": "입장이 열림", "ok": "성장 성공", "fail": "성장 실패"}
EPS = 1e-4


def run(name, cond, idx, cohort="base_120", seed=4801, order="gear_first"):
    data = (W.WB_DIR / Path(name).name).read_bytes()
    res, combat = W.compile_source(data), W.combat_for(W.read_info(data))
    c = next(c for c in E.list_conditions(res["economy"]) if c["key"] == cond)
    pack, _r, errs, _t = E.build(WB.source_tables(data, combat), combat, c, E.run_config(res["economy"]))
    if errs:
        raise SystemExit(errs)
    r = TR.simulate(pack, cohort, order, seed, idx, 1)[0]
    if r.get("error"):
        raise SystemExit(r["error"])
    return pack, r


def clock(r):
    """접속 분 → (누적 플레이 분, 경과일). 끝난 전투의 분만 더한다.
    접속 끝과 다음 접속 시작은 분이 같다. 원장 줄 번호(tx)나 성장 기록 번호(gl)를 주면 접속마다 적힌 시작 위치로 가르고,
    그 위치가 없는 원본이면 그 순간 끝난 전투의 날로 본다."""
    ends, days, ses, tot = [], [], r["ses"], [0]
    for a in r["acts"]:
        ends.append(a[0] + a[1]), days.append(a[5]), tot.append(tot[-1] + a[1])
    pos = (r.get("rules") or {}).get("ses_pos") or []
    starts = [p[0] for p in pos], [p[1] for p in pos]

    def at(t, tx=None, gl=None):
        i = bisect_right(ends, t + EPS)
        if pos and (tx is not None or gl is not None):
            day = max(1, bisect_right(starts[0] if tx is not None else starts[1], tx if tx is not None else gl))
        elif i and ends[i - 1] >= t - EPS:
            day = days[i - 1]
        else:
            day = max(1, bisect_right(ses, t + EPS))
        return tot[i], day
    return at


def src_name(pack, s):
    """거래 출처 키 → 원본의 이름. 레이드처럼 한 콘텐츠의 여러 지급은 콘텐츠 이름으로 묶는다."""
    if E.run_name(pack, s):                                        # 52차: 횟수를 다 쓴 전투에 허가증을 내고 들어간 것
        return E.run_name(pack, s)
    if s in pack["reward_rules"]:
        return pack["contents"][pack["reward_rules"][s]["content"]]["name"]
    for part in ("claims", "conversions", "investments"):
        if s in (pack.get(part) or {}):
            return pack[part][s].get("name") or s
    return s


def story(pack, r):
    """막힌 전투 → 치른 장비 투자 → 열린 전투 → 첫 완수를 시각 순서로. [(경과일, 플레이 분, 일어난 일, 대상, 쓴 양·능력치, 직후 재고)]"""
    nm, at = {c: v["name"] for c, v in pack["currencies"].items()}, clock(r)
    stat = {k: v.get("name") or k for k, v in pack["stats"].items()}
    bal, cost = Counter(r["open"]), OrderedDict()
    for t, o, src, cur, v, *_ in r["tx"]:                             # 투자마다 쓴 양의 합과 마지막 결제 직후 재고
        bal[cur] += -v if o else v
        if o and src in pack["investments"]:
            x = cost.setdefault((t, src), OrderedDict()).setdefault(cur, [0, 0])
            x[0], x[1] = x[0] + v, bal[cur]
    ev, shut, tries = [], set(), OrderedDict()
    for a in r["acts"]:
        if a[3] and pack["contents"].get(a[2], {}).get("entry") and r["first"].get(a[2]) == a[0] + a[1]:
            ev.append((a[0] + a[1], 0, a[5], "첫 완수", pack["contents"][a[2]]["name"], "", ""))
    states = OrderedDict()
    for j, (_n, t, _a, kind, key, x, *_) in enumerate((*g, None) for g in r["glog"]):
        day = at(t, gl=j)[1]
        if kind in ("gate", "enter"):
            if kind == "gate":
                shut.add(key)
            elif key not in shut:
                continue                                              # 막힌 적 없는 입장은 첫 완수 줄로 충분하다
            text = " · ".join(f"{stat.get(k, k)} {v:,.0f}" for k, v in (x or {}).items()) + (" 부족" if kind == "gate" else "")
            states.setdefault((t, 3 if kind == "gate" else 2, day, KIND[kind], text), []).append(pack["contents"][key]["name"])
        elif kind in ("ok", "fail") and (t, key) in cost and pack["investments"][key].get("requires"):
            tries.setdefault((t, day, key), Counter())[kind] += 1
    for (t, rank, day, kind, text), xs in states.items():
        ev.append((t, rank, day, kind, " · ".join(xs), text, ""))
    for (t, day, key), c in tries.items():
        d = cost[(t, key)]
        what = f"{sum(c.values())}회 시도, {'성공' if c['ok'] else '모두 실패'}"
        ev.append((t, 1, day, what, pack["investments"][key]["name"], " · ".join(f"{nm[k]} {v[0]:,}" for k, v in d.items()),
                   " · ".join(f"{nm[k]} {v[1]:,}" for k, v in d.items() if not nm[k].startswith("골드"))))
    ev.sort(key=lambda e: (e[0], e[1]))
    return [(day, round(at(t)[0], 1), *rest) for t, _r, day, *rest in ev]


def trail(pack, r, name):
    """품목 하나의 거래 한 줄씩."""
    c, at = next(k for k, v in pack["currencies"].items() if v["name"] == name), clock(r)
    bal, out = r["open"].get(c, 0), []
    for n, (t, o, src, cur, v, *_) in enumerate(r["tx"]):
        if cur == c:
            bal += -v if o else v
            play, day = at(t, tx=n)
            out.append((day, round(play, 1), "쓴 양" if o else "받은 양", v, src_name(pack, src), bal))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source"), ap.add_argument("cond"), ap.add_argument("idx", type=int)
    ap.add_argument("--cohort", default="base_120"), ap.add_argument("--seed", type=int, default=4801), ap.add_argument("--item")
    a = ap.parse_args(argv)
    pack, r = run(a.source, a.cond, a.idx, a.cohort, a.seed)
    print(f"{a.source} {a.cond} {a.cohort} 시드 {a.seed} 표본 {a.idx} · 끝 {r['end']['actual']:g}분 {r['end']['days']:g}일 ({r['end']['reason']})")
    if a.item:
        print("경과일 | 플레이 분 | 구분 | 양 | 출처 | 잔고", *(" | ".join(map(str, x)) for x in trail(pack, r, a.item)), sep="\n")
    else:
        print("경과일 | 플레이 분 | 일어난 일 | 대상 | 쓴 양·능력치 | 직후 재고", *(" | ".join(map(str, x)) for x in story(pack, r)), sep="\n")


if __name__ == "__main__":
    main()
