"""52차 보고서: 저장된 본 실행(51·52차)과 원본에서 비교표를 만든다 → docs/52-money-flow/report.md 와 comparison.xlsx(둘 다 생성물).

실행: PYTHONPATH=. python tools/heroes52/report.py --data <저장 폴더> [--samples 1000] [--workers 4] [--out <md>] [--xlsx <결과 엑셀>]
- 저장된 표본이 있으면 다시 쓰고 없으면 실행한다(run_all과 같은 묶음). 시각·분위·수지는 화면과 같은 저장 문서에서, 재화 흐름과 정책 판정은 화면과 같은 flowplan.view에서 옮긴다.
- 어느 조건이 낫다고 고르지 않는다. 손으로 고치지 않는다.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim import journey as J  # noqa: E402
from growthsim import tempo_run as TR  # noqa: E402
from growthsim.econ import shown  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.xlsx import SheetSpec, saved_stamp, write_book  # noqa: E402
from tools.heroes51 import report as R51  # noqa: E402
from tools.heroes51 import run_all as RA  # noqa: E402
from tools.heroes52 import official52 as Q  # noqa: E402
from tools.heroes52 import run_all as RB  # noqa: E402

DIR = ROOT / "docs" / "52-money-flow"
OUT, BOOK = DIR / "report.md", DIR / "comparison.xlsx"
CO = R51.CO
g, q, avg, table, STATUS = R51.g, R51.q, R51.avg, R51.table, R51.STATUS
W13, W15, ALL13 = R51.W13, R51.W15, R51.ALL13
NEXT, KNIGHT = "시드 별궁 첫 완수", "기사단 첫 완수"
GOALS = {"a": [W13, W15, ALL13], "b": [W13, W15, KNIGHT], "c": ["와드네 장비 여섯 부위", KNIGHT, "여섯 부위 모두 초급", "여섯 부위 모두 중급"]}
BASE = {"a": "N01", "b": "M01", "c": "L01"}
ROUTE = {"a": "경로 A(90레벨에서 시작)", "b": "경로 B(영웅의 길을 마친 120레벨)", "c": "경로 C(영웅의 도약 시즌3을 받는 120레벨)"}


class Runs(R51.Runs):
    """52차 여섯 묶음과, 견줄 51차 두 묶음. 51차 보고서의 표 함수를 그대로 쓰려고 같은 모양을 지킨다."""

    def __init__(self, app, samples, say=print):
        self.t, self.n, self.r48, self.r50 = app.tempo, samples, None, None
        RA.GROUPS = {**RA.GROUPS, **RB.GROUPS}
        self.ids = OrderedDict((k, RA.run(app, k, samples, say)) for k in [*RB.GROUPS, "a_plan", "b_all51"])


RA.GROUPS = {**RA.GROUPS, "b_all51": RA.GROUPS["b_all"]}                                     # 52차 묶음과 이름이 겹치는 51차 경로 B


def head_table(x):
    mine = list(RB.GROUPS)
    cells = {(x.meta(k)["source"]["id"], *c) for k in mine for c in x.meta(k)["cells"]}
    m, n = x.meta("a_all"), x.n
    out = table(["항목", "값"], [
        *[[f"{ROUTE[r]} 원본", f"{x.meta(f'{r}_all')['source']['name']} · `{x.meta(f'{r}_all')['source']['sha'][:16]}` · 관측 {x.meta(f'{r}_all')['days']}일"] for r in "abc"],
        ["엔진 · 집계 판", f"{m['engine']} · {m['calc']}"], ["표본", f"조건 × 하루 접속마다 {n:,}명(전역 표본 번호 {m['sample_ids'][0]}~{m['sample_ids'][1]}, 시드 {m['seed']})"],
        ["칸", f"{len(cells)}칸, 모두 {len(cells) * n:,}명"],
        ["기술 중단 · 수지 불일치", f"{sum(sum(x.meta(k)['errors'].values()) for k in mine)}명 · {sum(x.res(k, c, h)['summary']['bad'] for k in mine for c, h, _o in x.meta(k)['cells'])}건"]])
    return out + table(["묶음", "실행 번호", "보는 것"], [[k, f"`{x.ids[k]}`", RB.GROUPS[k][3]] for k in mine], 3)


def same_as_51(x):
    """51차 기준안과 52차 기준안의 표본을 거래 한 줄씩 견준다: 몇 명이 완전히 같고, 다르면 무엇이 다른가."""
    rows = []
    for new, k, old in (("a_all", "N01", "a_plan"), ("b_all", "M01", "b_all51")):
        a, b = {r["idx"]: r for r in R51.raws(x, old, k)[1]}, {r["idx"]: r for r in R51.raws(x, new, k)[1]}
        same = sum(a[i]["tx"] == b[i]["tx"] and a[i]["acts"] == b[i]["acts"] for i in b)
        wins = Counter(sum(1 for z in r["acts"] if z[3] and z[2] == "knight") for r in b.values())
        rows.append([ROUTE[new[0]], k, f"{same:,} / {len(b):,}", " · ".join(f"{n}회 {c:,}명" for n, c in sorted(wins.items()))])
    return table(["경로", "조건", "전투와 거래가 모두 같은 표본", "기사단 완수 횟수(52차)"], rows, 2)


def distrib(x, r, conds):
    """챕터가 끝난 시각: 조건마다 평균 · P50 · P90 · P95와 경과일."""
    rows, nm = [], {c["key"]: c["name"] for c in x.meta(f"{r}_all")["conds"]}
    for k in conds:
        for c in x.res(f"{r}_all", k)["summary"]["chapters"]:
            t, d = c["time"]["play"], c["time"]["day"]
            rows.append([f"{k} {nm[k]}", c["name"], g(c["plan"]), avg(t), q(t, "p50"), q(t, "p90"), q(t, "p95"), R51.days_of(d)])
    return table(["조건", "챕터", "계획 분", "평균", "P50", "P90", "P95", "경과일 평균 / P50 / P90"], rows, 2)


def by_time(x):
    rows = []
    for r in "abc":
        nm, grp = {c["key"]: c["name"] for c in x.meta(f"{r}_time")["conds"]}, f"{r}_time"
        for k in nm:
            for h in x.meta(grp)["cohorts"]:
                have = x.rows(grp, k, h["key"])
                rows.append([ROUTE[r].split("(")[0], f"{k} {nm[k]}", h["name"], *["<br>".join(f"{gn}: {have[gn]['time']['play']['achieved']:,}명 · {R51.at(have[gn]['time']['play'], have[gn]['time']['day'], 'p50')} / "
                             f"{R51.at(have[gn]['time']['play'], have[gn]['time']['day'], 'p90')}" for gn in GOALS[r])]])
    return table(["경로", "조건", "하루 접속", "목표: 달성 · P50 / P90"], rows, 3)


def policy_table(v):
    return table(["묶음", "정책", "정한 범위", "원본의 값", "판정", "성격", "근거"],
                 [[p["group"], p["text"], p["want"], p["said"] + (f"<br>({p['aim_said']})" if p["aim_said"] else ""), p["verdict_name"], p["nature_name"], p.get("basis") or "-"] for p in v["policies"]], 7)


def flow_table(v, top=14):
    """성장에 드는 재화: 필요한 양 · 한 번 받는 양 · 한 주 최대 · 채우는 날 · 나오는 곳 · 쓰는 곳."""
    rows, days = [], lambda d: "반복 공급 없음" if d is None else "받는 것으로 충분" if not d else f"{g(d, 1)}일"      # noqa: E731
    for z in [z for z in v["items"] if z["need"]][:top]:
        src = [f"{s['group']} " + " · ".join([f"주 {g(s['week'], 1)}"] * bool(s["week"]) + [f"한 번 {g(s['once'], 1)}"] * bool(s["once"])) for s in z["sources"][:4]]
        src += [f"{c['name']}(교환)" + (f" 주 {g(c['week'], 1)}" if c["week"] else "") for c in sorted(z["from"], key=lambda c: -c["week"])[:2]]
        use = [f"{s['name']} {g(s['qty'], 1)}" for s in sorted(z["sinks"], key=lambda s: -s["qty"])[:4]] + [f"{c['name']}(교환)" for c in z["to"][:2]]
        rows.append([z["name"], g(z["need"], 1), g(z["once"] + z["via"]["once"], 1), g(z["reach"] + z["via"]["reach"], 1), days(z["days"]),
                     g(z["aim"], 1) if z["aim"] else "-", days(z["aim_days"]) if z["aim"] else "-", "<br>".join(src) or "-", "<br>".join(use) or "-"])
    return table(["재화", "필요한 양", "한 번 받는 양", "하루 120분 안에서 한 주 최대", "채우는 날", "관측 목표까지 필요한 양", "관측 목표까지 채우는 날", "나오는 곳(많은 순)", "드는 곳(많은 순)"], rows)


HIGH, FREE, BOUND = "고급 강화의 비약", "골드", "골드(캐릭터 귀속)"
WEEKS = (2, 3, 4, 6)


def surplus(x, flow):
    """남는 골드와, 모자란 비약을 산다면 한 개 값이 얼마 이하여야 하는가. (표 두 개, 자료)

    저장된 거래만 쓴다: 115레벨 장비를 받은 날부터 끝난 날까지 일반 골드와 고급 비약이 한 주에 얼마나 들어왔는지 잰 뒤
    T주 안에 채우는 값 = 일반 골드 한 주 × T ÷ (필요한 비약 − 받은 비약 − 한 주 유입 × T).
    """
    left, buy, data = [], [], []
    for r, k in (("a", "N01"), ("b", "M01"), ("c", "L01")):
        pack, recs = R51.raws(x, f"{r}_all", k)
        cur = {v["name"]: c for c, v in pack["currencies"].items()}
        F_, B_, H_ = cur[FREE], cur[BOUND], cur[HIGH]
        need = next(z for z in flow[r]["items"] if z["name"] == HIGH)
        inn, out, bal, grow = Counter(), Counter(), Counter(), 0.0
        gold = high = weeks = 0.0
        recs = list(recs)
        for rec in recs:
            at, t0 = R51.S.clock(rec), 0.0
            if r == "a":                                              # 115레벨 달성 보상을 받은 때
                t0 = next(t for t, o, src, c, *_ in rec["tx"] if not o and src == "lv115_gift")
            for t, o, src, c, v, *_ in rec["tx"]:
                if c in (F_, B_):
                    (out if o else inn)[c] += v
                    if o and src in pack["investments"]:
                        grow += v
                if not o and t > t0 and c == F_:
                    gold += v
                elif not o and t > t0 and c == H_:
                    high += v
            end = max(t for t, *_ in rec["tx"])
            weeks += (at(end)[1] - at(t0)[1] + 1) / 7
        for c in (F_, B_):
            inn[c] += (pack.get("start_stock") or {}).get(c, 0) * len(recs)
            bal[c] = inn[c] - out[c]
        n, total = x.n, sum(inn.values())
        left.append([f"{ROUTE[r].split('(')[0]} · {k}", g(total / n), g(grow / n), f"{g(100 * grow / total, 1)}%", g(bal[B_] / n), g(bal[F_] / n)])
        if r == "c":                                                  # 받는 것으로 충분한 경로
            continue
        gw, hw = gold / weeks, high / weeks
        for upto, q in (("관측 목표: 무기 +15, 방어구 다섯 부위 +13", need["aim"]), ("여섯 부위 모두 +15", need["need"])):
            lack = q - need["once"]
            cell = [None if lack <= hw * w else gw * w / (lack - hw * w) for w in WEEKS]
            buy.append([f"{ROUTE[r].split('(')[0]} · {k}", upto, g(q, 1), g(need["once"], 1), g(hw, 1), g(gw), *["사지 않아도 됨" if p is None else g(p) for p in cell]])
            data += [[ROUTE[r], k, upto, w, q, need["once"], hw, gw, p] for w, p in zip(WEEKS, cell)]
    return (table(["경로 · 조건", "처음 가진 것과 받은 골드(귀속 + 일반)", "성장에 쓴 골드", "쓴 비율", "남은 귀속 골드", "남은 일반 골드"], left),
            table(["경로 · 조건", "어디까지", "필요한 비약", "한 번 받는 비약", "한 주에 들어온 비약", "한 주에 들어온 일반 골드", *[f"{w}주 안에 채우려면" for w in WEEKS]], buy, 2), data)


AIDS = [("쓰지 않음(기준안)", 0), ("게브네의 강화석(+3%p, 공식 G64)", 3), ("+게브네의 강화석(+6%p, 이용자 글 H4820)", 6),       # 근거표 aid_add · aid_plus · aid_spur
        ("+게브네의 강화석과 강화 촉진제(+16%p, 촉진제 +10%p는 공식 P1114)", 16)]
STONE = "뉴에라의 강화석"


def tries(chance, up=0):
    """성공할 때까지의 기대 시도 횟수: 처음 확률, 연속 실패 뒤의 확률, 확정까지 차례로 더한다. up = 재료가 더하는 %p."""
    left, n = 1.0, 0.0
    for p in [chance["rate"], *(chance.get("after_fail") or [])]:
        n += left
        left *= 1 - min(1.0, p + up / 100)
    assert left < 1e-9, "확정 강화가 없는 단계"
    return n


def aids(x):
    """강화 확률을 더하는 재료를 매번 넣으면 115레벨 여섯 부위(+12 → +15)의 기대 소비가 얼마나 주는가."""
    pack = R51.raws(x, "a_all", "N01")[0]
    high = next(c for c, v in pack["currencies"].items() if v["name"] == HIGH)
    st = [(v["cost"][high], v["chance"]) for k, v in pack["investments"].items() if "115_t@" in k and high in v["cost"]]
    base = sum(q * tries(c) for q, c in st)
    out = [[nm, up, sum(tries(c, up) for _q, c in st), sum(q * tries(c, up) for q, c in st)] for nm, up in AIDS]
    return table(["매번 넣는 재료", "강화 시도(기대)", "고급 강화의 비약(기대)", "덜 드는 비율"], [[nm, g(t, 1), g(q, 1), f"{g(100 * (1 - q / base), 1)}%"] for nm, _u, t, q in out]), out


def boost_price():
    """강화 촉진제 하나를 두 인장 상점만으로 만들 때: 부위, 봉인된 힘, 계승 원석, 여정의 인장, 상자 한도로 걸리는 주, 용사의 인장, 파편 한도로 걸리는 주."""
    hero = sum(p * math.ceil(Q.BOOST_SHARD / n) for p, n, _c in Q.HERO_SHARD.values())
    wait = max(math.ceil(Q.BOOST_SHARD / n) / c for _p, n, c in Q.HERO_SHARD.values())
    return [[part, power, sum(gems.values()), power * Q.POWER_BOX[0] + sum(n * Q.GEM.get(z, 6) for z, n in gems.items()), power / Q.POWER_BOX[1], hero, wait] for part, power, gems in Q.BOOST]


def boosts(x):
    """강화 촉진제를 두 인장 상점만으로 만든다면: 하나에 드는 인장과, 115레벨 장비를 받은 뒤 한 주에 들어온 여정의 인장으로 만들 수 있는 수."""
    week = []
    for r, k in (("a", "N01"), ("b", "M01")):
        pack, recs = R51.raws(x, f"{r}_all", k)
        seal, got, weeks = next(c for c, v in pack["currencies"].items() if v["name"] == "여정의 인장"), 0, 0.0
        for rec in recs:
            at = R51.S.clock(rec)
            t0 = next(t for t, o, src, *_ in rec["tx"] if not o and src == "lv115_gift") if r == "a" else 0.0
            got += sum(v for t, o, _s, c, v, *_ in rec["tx"] if not o and c == seal and t > t0)
            weeks += (at(max(t for t, *_ in rec["tx"]))[1] - at(t0)[1] + 1) / 7
        week.append(got / weeks)
    out = [[*z, *[w / z[3] for w in week]] for z in boost_price()]
    return table(["촉진제", "오르나의 봉인된 힘", "계승 원석", "여정의 인장", "상자 한도로 걸리는 주", "용사의 인장(파편 100개씩)", "파편 한도로 걸리는 주", "경로 A 인장으로 한 주에", "경로 B 인장으로 한 주에"],
                 [[z[0], *[g(v) for v in z[1:4]], g(z[4], 1), g(z[5]), g(z[6], 1), f"{g(z[7], 2)}개", f"{g(z[8], 2)}개"] for z in out]), out, week


def gebne(x):
    """조건 U8에서 게브네가 실제로 오간 양(표본 전체의 1인 평균). 만든 수·넣은 시도·쓴 재화를 저장된 거래와 성장 기록에서 센다."""
    out = []
    for r, k in (("a", "N01"), ("a", "U8"), ("b", "M01"), ("b", "U8")):
        pack, recs = R51.raws(x, f"{r}_all", k)
        nm, inv = {c: v["name"] for c, v in pack["currencies"].items()}, pack["investments"]
        rated = {i for i, v in inv.items() if v.get("chance") and v["chance"]["rate"] < 1}
        c, n = Counter(), 0
        for rec in recs:
            n += 1
            for g_ in rec["glog"]:
                if g_[4] in rated and g_[3] in ("ok", "fail"):
                    c["시도"] += 1
                c["넣음"] += g_[3] == "alt"
            for _t, o, src, cur, q_, *_ in rec["tx"]:
                made = src == "gebne_make" or src.startswith("sealed_")
                c["제작"] += q_ if not o and src == "gebne_make" else 0
                c["골드"] += q_ if o and made and nm[cur] in (FREE, BOUND) else 0
                c["강화석"] += q_ if o and made and nm[cur] == STONE else 0
                c["봉인된 힘"] += q_ if o and src.startswith("sealed_") and nm[cur] not in (FREE, BOUND) else 0
                c["비약"] += q_ if o and src in inv and nm[cur] == HIGH else 0
                c["귀속"] += (-q_ if o else q_) if nm[cur] == BOUND else 0
            c["귀속"] += next((v for i, v in rec["open"].items() if nm[i] == BOUND), 0)
        name = next(z["name"] for z in x.meta(f"{r}_all")["conds"] if z["key"] == k)
        out.append([f"{ROUTE[r].split('(')[0]} · {k} {name}", *[c[z] / n for z in ("시도", "제작", "넣음", "봉인된 힘", "강화석", "골드", "비약", "귀속")]])
    return table(["경로 · 조건", "확률 강화 시도", "만든 게브네", "넣은 시도", "분해한 봉인된 힘", "제작에 쓴 강화석", "제작·분해에 쓴 골드", "강화에 쓴 고급 비약", "끝에 남은 귀속 골드"],
                 [[z[0], *[g(v, 1) for v in z[1:6]], g(z[6]), g(z[7], 1), g(z[8])] for z in out]), out


USERS = [   # 이용자 글이 적은 상태(수치는 글쓴이의 말이고, 표본은 한 명씩이다)
    ("한 달쯤 한 새 이용자(2025-11-28, 귀속 골드가 생기기 전)", "https://www.inven.co.kr/board/heroes/2029/222053", "115레벨 무기 +15 · 반지 두 개 +18 · 120레벨 수호부 구매 · 골드 2,700만 남음"),
    ("새 캐릭터를 와드네 둘째 전투 입장까지 맞춘 견적(2025-11-01)", "https://www.inven.co.kr/board/heroes/2029/222019", "+13 보급 오르나에서 시작해 1주 플레이 · 약 3.2억 골드(거래소 구매 포함)"),
]
MONTH = 30


def pace(x):
    """이용자 글의 상태와 같은 때의 모델: 30일째가 끝났을 때 무기 +15를 이룬 비율과 들고 있는 골드(귀속 + 일반).
    목표를 모두 이뤄 그 전에 끝난 표본은 30일째의 골드가 없으므로 골드 분위수에서 빼고 따로 센다."""
    out = []
    for r, k in (("a", "N01"), ("a", "U2"), ("a", "U1")):
        pack, recs = R51.raws(x, f"{r}_all", k)
        gold = {c for c, v in pack["currencies"].items() if v["name"] in (FREE, BOUND)}
        goal = next(i for i, v in pack["investments"].items() if v.get("name") == "115레벨 무기 +15")
        done, left, n, over = 0, [], 0, []
        for rec in recs:
            pos, n = rec["rules"]["ses_pos"], n + 1
            if len(pos) < MONTH:
                over.append(len(pos))
            tx, gl = pos[MONTH] if len(pos) > MONTH else (len(rec["tx"]), len(rec["glog"]))   # 31일째 접속이 시작하는 줄
            done += any(e[3] == "ok" and e[4] == goal for e in rec["glog"][:gl])
            if len(pos) >= MONTH:
                left.append(sum(v for c, v in rec["open"].items() if c in gold) + sum(-v if o else v for _t, o, _s, c, v, *_ in rec["tx"][:tx] if c in gold))
        left.sort()
        at = lambda p: g(left[max(0, -(-len(left) * p // 100) - 1)]) if left else "-"           # noqa: E731
        nm = {c["key"]: c["name"] for c in x.meta(f"{r}_all")["conds"]}
        out.append([f"{k} {nm[k]}", f"{done:,} / {n:,}", f"{len(over):,}명" + (f"({'~'.join(str(d) for d in sorted({min(over), max(over)}))}일째)" if over else ""), at(10), at(50), at(90)])
    return table(["조건", f"{MONTH}일째까지 무기 +15", "그 전에 목표를 다 이뤄 끝난 표본", f"{MONTH}일째 골드 P10", "P50", "P90"], out), table(["이용자 글", "적힌 상태"], [[f"[{a}]({u})", t] for a, u, t in USERS], 2)


def evidence(x):
    """세 원본의 근거표를 합친 것: 상태마다 어디까지 확인했는가 · 확인하지 못한 것."""
    by = OrderedDict((r, {e["key"]: e for e in x.res(f"{r}_all", BASE[r])["evidence"]}) for r in "abc")
    keys = OrderedDict.fromkeys(k for d in by.values() for k in d)
    cnt, gap, rows = {s: Counter() for s in STATUS}, [], []
    for k in keys:
        es = [by[r].get(k) for r in by]
        one = next(e for e in es if e)
        cnt[one["status"]][min((e["stage"] for e in es if e), key=R51.STAGES.index)] += 1
        rows.append((one, es))
        if one["status"] == "UNVERIFIED":
            gap.append([one["name"], one["why"], one.get("impact") or "-"])
    body = [[v, sum(cnt[s].values()), *[cnt[s][z] for z in R51.STAGES]] for s, v in STATUS.items()]
    body.append(["합계", *[sum(b[i] for b in body) for i in range(1, len(R51.STAGES) + 2)]])
    return rows, table(["근거 상태", "규칙 수", "세 기준안의 기록으로 발동 확인", "꺼 둔 규칙(기준안에서는 발동 없음)", "시험으로만 확인", "실행에 쓰지 않음(사실·빈칸만 적음)"], body), table(["확인하지 못한 것", "까닭과 필요한 자료", "영향"], gap, 3)


def render(x, flow):
    md = ["# 52차 재화 흐름과 이용자 사례: 본 실행 보고서", "",
          "이 문서는 `tools/heroes52/report.py`가 저장된 실행 결과와 원본에서 만든 생성물이다(손으로 고치지 않는다). 모두 시뮬레이션 결과이며 실제 이용자의 기록이 아니다. "
          "시간은 따로 적지 않으면 전투를 하고 있던 누적 플레이 분이고, 경과일은 시작한 날이 1일째다. 분위수는 시작한 표본 전체를 분모로 세고, 그만큼 이루지 못했으면 「미도달」이다. "
          "어느 조건이 낫다고 고르지 않는다. " + R51.DAYS, "", "## 실행 조건", ""] + head_table(x)
    md += ["## 51차 기준안과 같은가", "", "52차는 출정 횟수를 규칙으로 넣고 기사단 전투를 하루 1회로 고쳤다. 같은 시드의 표본을 거래 한 줄씩 견줬다.", ""] + same_as_51(x)
    data = []
    for r in "abc":
        k0, all_ = BASE[r], f"{r}_all"
        md += [f"## {ROUTE[r]}: 챕터가 끝난 시각", "", "평균은 전원이 이뤘으면 전체 평균, 아니면 달성자 평균과 인원이다.", ""] + distrib(x, r, [k0, "U6"])
        md += ["### 한 가지씩 켠 효과", "", f"U1~U5는 이용자 글에서 읽은 행동을 기준안에 하나씩 더한 것이고, U6은 그 경로에 있는 이용자 사례를 모두 켠 것이다. U7은 이용자 글이 아니라 공식 공지가 예고한 규칙 변경이고, U8은 공식 제작식으로 게브네의 강화석을 만들어 강화마다 넣는 것이다. 둘 다 U6에는 들어 있지 않다(강화 방식은 하나만 켤 수 있고 U6은 쿠폰을 쓴다). V로 시작하는 조건은 경로 C에서 임무를 하는 순서를 바꾼 것이고, 경로 C의 U6은 V2의 순서를 따른다. 평균 차이는 같은 표본 번호끼리 뺀 값(이 조건 − 견준 조건)이다. "
               "거래가 처음 갈라진 뒤에는 난수를 쓰는 순서가 달라져 같은 강화 운이라고 볼 수 없다.", ""]
        t, d = one_change(x, r)
        data += d
        md += t + ["### 같은 비교를 경과일로", "", "칸은 평균 / P50 / P90(일).", ""] + R51.day_table(x, all_, GOALS[r])
        md += [f"### 성장 순서표: {k0}", "", f"{J.RULE}.", ""] + R51.steps_table(x, all_, k0) + ["### 성장 순서표: U6", ""] + R51.steps_table(x, all_, "U6")
    md += ["## 하루 접속 시간", "", "칸은 플레이 분(경과일)이다.", ""] + by_time(x)
    for r in "abc":
        v = flow[r]
        md += [f"## 재화 흐름과 정책: {ROUTE[r]}", "", "원본 표로 셈한 값이다(시뮬레이션 결과가 아니다). 「한 주 최대」는 그 재화만 보고 하루 120분을 쓸 때의 기대 수량이고, 「채우는 날」은 필요한 양에서 한 번 받는 양을 뺀 나머지를 그 속도로 채우는 날이다. 한 번 받는 보상(임무·달성)은 이미 받은 것으로 셈하므로, 그 보상을 언제 받는지는 실행 결과의 시각에서 본다. "
               "들어가는 재화가 겹치는 상자·상점은 모두 이쪽에 썼다고 봤으므로 재화끼리 더하지 않는다. 화면은 「원본 > 재화 흐름」.", ""] + flow_table(v)
        md += ["### 콘텐츠별 재화 정책과 판정", "", " · ".join(f"{v['verdicts'][k]} {n}" for k, n in v["count"].items()) + ". 정책은 엑셀 「재화정책」 시트에서 고친다.", ""] + policy_table(v)
    items = ["고급 강화의 비약", "뉴에라의 강화석", "골드(캐릭터 귀속)", "골드", "여정의 인장", "길드 출정 허가증"]
    md += ["## 실제로 오간 재화(시뮬레이션, 하루 120분, 1인 평균)", ""]
    for r, ks in (("a", ("N01", "U1", "U6", "U8")), ("b", ("M01", "U6", "U8")), ("c", ("L01", "U6"))):
        nm = {c["key"]: c["name"] for c in x.meta(f"{r}_all")["conds"]}
        for k in ks:
            md += [f"### {ROUTE[r]} · {k} {nm[k]}", ""] + R51.money(x, f"{r}_all", k, items)
    left, buy, price = surplus(x, flow)
    md += ["## 남는 골드와 모자란 비약", "", "경로 A와 B에서 골드는 정책의 아래쪽 기준보다 빨리 모이고, 고급 강화의 비약은 여섯 부위를 모두 +15까지 올리려면 관측 기간 안에 모이지 않는다(관측 목표까지만 세면 모인다. 앞 표의 「관측 목표까지 채우는 날」). 저장된 거래에서 1인 평균을 셌다.", ""] + left
    md += ["실제 이용자는 모자란 비약을 거래소에서 산다(근거표 elixir_buy). 이 원본에는 구매가 없고 시세도 받지 못했다. 그래서 값을 지어내지 않고, **한 개가 얼마 이하면** 그 기간 안에 표의 단계까지 올릴 비약을 모두 댈 수 있는지만 거꾸로 셌다"
           "(115레벨 장비를 받은 날부터, 들어오는 일반 골드를 모두 비약에 쓸 때). 실제 시세가 이보다 비싸면 그 기간에는 못 채운다.", ""] + buy
    use, use_rows = gebne(x)
    md += ["### 남는 귀속 골드로 게브네의 강화석을 만든다면(조건 U8)", "", "액세서리 봉인된 힘을 분해해 신비의 힘: 파편을 얻고, NPC에게 귀속 골드 70만과 뉴에라의 강화석 10개를 내고 만든다(공식 P1114·P1181). "
           "강화하기 직전에 그 시도의 원래 비용을 남기고 만들 수 있을 때만 넣고, 만들 수 없으면 기다리지 않는다. 세 번(+15는 다섯 번) 실패해 확정된 시도에는 넣지 않는다. 아이템 분해 전문기술 100이 있는 이용자만 해당한다. 1인 평균이다.", ""] + use
    aid, aid_rows = aids(x)
    md += ["### 강화 확률을 더하는 재료를 매번 쓴다면(셈)", "", "115레벨 여섯 부위를 +12에서 +15까지 올리는 기대 소비가 얼마나 주는지 공식 확률과 연속 실패 보너스에 더해 셌다. 시뮬레이션에는 게브네(+3%p)만 넣었다(조건 U8). "
           "+게브네의 +6%p는 이용자 글뿐이고, 강화 촉진제는 확률과 제작식이 공식이지만 재료가 전투에서 몇 개 나오는지 자료가 없어 실행에 넣지 않았다(근거표 aid_plus · aid_spur · aid_boost).", ""] + aid
    lift, lift_rows, seal_week = boosts(x)
    md += [f"촉진제를 두 인장 상점에서만 재료를 사서 만들면 하나에 인장이 이만큼 든다. 전투에서 나온 봉인된 힘과 계승 원석을 쓰면 그만큼 덜 든다. 한 주에 들어온 여정의 인장은 경로 A {g(seal_week[0], 1)}개, 경로 B {g(seal_week[1], 1)}개다(115레벨 장비를 받은 날부터).", ""] + lift
    mine, said = pace(x)
    md += ["## 이용자 글과 맞춰 보기", "", "이용자 글에서 때와 상태가 함께 적힌 것만 골랐다. 한 명씩의 말이고 접속 시간도 적혀 있지 않아 검증이 아니라 크기 견주기다.", ""] + said
    md += [f"경로 A에서 하루 120분씩 {MONTH}일을 보냈을 때다. 골드는 귀속과 일반을 더한 잔고이고, 그 전에 목표를 다 이뤄 실행이 끝난 표본은 골드에서 뺐다.", ""] + mine
    inv = [(r.upper(), k, title, R51.invested(x, f"{r}_all", k)) for r, k, title in (("a", "U1", "쿠폰을 씀"), ("a", "U6", "이용자 사례를 모두 켬"), ("c", "L01", "도약 임무를 따라감"))]
    md += ["## 실제로 일어난 투자(하루 120분, 표본 전체)", "", "저장된 거래와 성장 기록에서 직접 셌다. 첫 시도가 빠른 순서다. 추가피해가 같은 때 여럿 올랐으면 최소값을 넘긴 하나에만 센다.", ""]
    for r, k, title, rows in inv:
        md += [f"### 경로 {r} · {k} {title}", ""] + R51.invest_table(rows)
    ev, cnt, gap = evidence(x)
    md += ["## 규칙 근거", "", "세 원본의 근거표를 합쳤다. 줄마다의 출처는 `comparison.xlsx`의 「규칙근거」에 있다.", ""] + cnt + ["### 확인하지 못한 것", ""] + gap
    md += ["## 실제로 플레이해 볼 구간", "", "길게 멈추거나 재료를 남기는 자리만 고른다. 재미를 판정하지 않는다.", ""]
    for r in "abc":
        seen = set()
        for c in x.res(f"{r}_all", BASE[r])["candidates"]:
            if c["key"] not in seen:
                seen.add(c["key"])
                md.append(f"- {ROUTE[r].split('(')[0]} · {c['name']}({c['kind_name']}): 무투자 P50 {g(c['p50'])}분, P90 {g(c['p90'])}분, 시작 {g(c['at'])}분 무렵. {c['ask']}")
    return "\n".join(md).rstrip() + "\n", data, ev, inv, price, (aid_rows, use_rows, lift_rows)


def one_change(x, r):
    """기준안(부모안이 적혀 있으면 부모안)과의 차이."""
    grp, m = f"{r}_all", x.meta(f"{r}_all")
    rows, data, keys = [], [], {c["key"] for c in m["conds"]}
    for c in m["conds"]:
        ref = None if c["key"] == BASE[r] else c.get("parent") if c.get("parent") in keys else BASE[r]
        cell, line = x.cell(grp, c["key"]), [c["key"], c["name"], ref or "-"]
        have = {z["name"]: z for z in cell["summary"]["steps"]["rows"]}
        for nm in GOALS[r]:
            z = have[nm]
            t = z["time"]["play"]
            d = R51.paired(R51.times(x.cell(grp, ref), nm), R51.times(cell, nm)) if ref else None
            line += [f"{t['achieved']:,} · {q(t, 'p50')} / {q(t, 'p90')} / {q(t, 'p95')}", "-" if d is None or d["mean"] is None else f"{R51.sg(d['mean'])} ({d['n']:,})"]
            data.append((grp, c["key"], c["name"], ref, nm, z, d))
        rows.append(line)
    head = ["조건", "내용", "견준 조건"]
    for nm in GOALS[r]:
        head += [f"{nm}: 달성 · P50 / P90 / P95", "평균 차이(둘 다 이룬 표본)"]
    return table(head, rows, 3), data


def book(x, data, ev, inv, flow, price, aid):
    """비교 결과 엑셀. 숫자 칸은 숫자로, 미도달·없음은 글자로 적는다."""
    v = lambda t, k: "미도달" if t[k] is None else round(t[k], 1)                               # noqa: E731
    DAY = ["경과일 평균(달성자)", "경과일 P50", "경과일 P90"]
    dd = lambda r: [None if r["time"]["day"]["mean"] is None else round(r["time"]["day"]["mean"], 2), v(r["time"]["day"], "p50"), v(r["time"]["day"], "p90")]    # noqa: E731
    out, mine = [], list(RB.GROUPS)

    def sheet(name, title, note, head, rows, widths):
        out.append(SheetSpec(name, [[(title, "title")], [(note, "note")], [], [(h, "header") for h in head]] + rows, widths=widths, freeze=(5, 0)))
    rows = []
    for grp, key, name, ref, goal, r, d in data:
        t = r["time"]["play"]
        rows.append([ROUTE[grp[0]], key, name, ref, goal, r["plan"], r["n"], t["achieved"], r["by_plan"], None if t["mean"] is None else round(t["mean"], 1), v(t, "p50"), v(t, "p90"), v(t, "p95"),
                     None if d is None or d["mean"] is None else round(d["mean"], 1), None if d is None else d["n"], None if d is None else d["fast"], None if d is None else d["slow"], *dd(r)])
    sheet("조건비교", "이용자 사례를 하나씩 켠 효과(하루 120분)", "평균 차이 = 같은 표본 번호끼리 (이 조건 − 견준 조건)의 평균. 음수면 빨라진 것. 거래가 처음 갈라진 뒤에는 같은 운이 아니다",
          ["경로", "조건", "내용", "견준 조건", "목표", "목표 분", "표본", "달성", "기한 내 달성", "달성자 평균", "P50", "P90", "P95", "평균 차이", "둘 다 이룬 표본", "빨라짐", "늦어짐", *DAY], rows, {0: 34, 1: 7, 2: 38, 4: 32})
    rows = []
    for grp in mine:
        m = x.meta(grp)
        for c, h, _o in m["cells"]:
            for r in x.rows(grp, c, h).values():
                t, s, k = r["time"]["play"], r["since"], r["gap"]
                rows.append([ROUTE[grp[0]], c, h, r["no"], r["name"], r["cond"], r["plan"], r["n"], round(r["by_plan"] / r["n"], 4), t["achieved"], None if t["mean"] is None else round(t["mean"], 1),
                             v(t, "p50"), v(t, "p90"), v(t, "p95"), r["miss"], s["p50"], s["p90"], k["p50"], k["p90"], k["max"], R51.reason(r) if r["stalled"] else None, *dd(r)])
    sheet("성장순서표", "모든 조건 × 하루 접속의 성장 순서표", "직전 목표 뒤 시간은 표본별로 뺀 값의 분위. 분위수끼리 빼지 않았다",
          ["경로", "조건", "하루 접속", "순서", "성장 목표", "성장 조건", "목표 분", "표본", "기한 내 달성률", "달성", "달성자 평균", "P50", "P90", "P95", "미달", "직전 뒤 P50", "직전 뒤 P90", "무투자 P50", "무투자 P90", "무투자 최대", "멈춘 까닭", *DAY],
          rows, {0: 34, 1: 7, 2: 12, 4: 34, 5: 30, 20: 34})
    rows, use = [], []
    for r, f in flow.items():
        for z in f["items"]:
            rows.append([ROUTE[r], z["name"], round(z["need"], 2) or None, round(z["once"] + z["via"]["once"], 2), round(z["week"] + z["via"]["week"], 2), round(z["reach"] + z["via"]["reach"], 2),
                         None if not z["need"] else "반복 공급 없음" if z["days"] is None else round(z["days"], 1), round(z["aim"], 2) or None, None if not z["aim"] else "반복 공급 없음" if z["aim_days"] is None else round(z["aim_days"], 1), "쓰는 곳 없음" if z["use"] == "none" else "한 곳" if z["use"] == "alone" else "여러 곳",
                         " / ".join(f"{s['group']}({', '.join(s['names'])})" for s in z["sources"]), " / ".join(c["name"] for c in z["from"]), z["note"]])
            for s in z["sources"]:
                use.append([ROUTE[r], z["name"], "나오는 곳", s["group"], round(s["once"], 2) or None, round(s["week"], 2) or None, None, ", ".join(s["names"])])
            for s in z["sinks"]:
                use.append([ROUTE[r], z["name"], "드는 곳", s["name"], None, None, round(s["qty"], 2), "성장(기대 시도 횟수를 곱함)"])
            for c in z["from"]:
                if c["week"] or c["once"]:
                    use.append([ROUTE[r], z["name"], "나오는 곳", c["name"], round(c["once"], 2) or None, round(c["week"], 2) or None, None, f"교환·상자(재료를 모두 여기에 쓸 때, 한 번에 {g(c['qty'], 2)}개)"])
            for s in z["to"]:
                use.append([ROUTE[r], z["name"], "드는 곳", s["name"], None, None, s["qty"], "시도 한 번에 드는 양" if s["key"] == "tries" else "입장 한 번에 드는 양" if s["key"] == "permit" else "교환 한 번에 드는 양"])
    sheet("재화흐름", "재화마다 필요한 양과 나오는 양(원본 표로 셈한 최대치, 하루 120분)", "시뮬레이션 결과가 아니다. 단위가 다른 재화는 더하지 않는다. 상자·상점은 들어가는 재화를 모두 이쪽에 썼을 때",
          ["경로", "재화", "필요한 양", "한 번 받는 양", "횟수를 다 채운 한 주", "접속 시간 안 한 주", "채우는 날", "관측 목표까지 필요한 양", "관측 목표까지 채우는 날", "쓰임", "나오는 곳", "교환으로 얻는 곳", "상한"], rows, {0: 34, 1: 30, 10: 60, 11: 40, 12: 34})
    sheet("생산소비처", "재화 하나의 나오는 곳과 드는 곳", "한 줄 = 재화 하나 × 묶음 하나", ["경로", "재화", "구분", "묶음·성장", "한 번", "한 주", "드는 양", "내용"], use, {0: 34, 1: 30, 3: 34, 7: 70})
    rows = [[ROUTE[r], p["group"], p["key"], p["text"], p["check_name"], p["want"], p["said"], p["aim_said"] or None, p["verdict_name"], " / ".join(p["item_names"]), " / ".join(p["names"]), p["nature_name"], p.get("basis")] for r, f in flow.items() for p in f["policies"]]
    sheet("재화정책", "콘텐츠별 재화 정책과 원본 값의 판정", "정책은 원본 엑셀의 「재화정책」 시트에서 고친다", ["경로", "묶음", "키", "정책", "보는 것", "정한 범위", "원본의 값", "관측 목표까지만 세면", "판정", "재화", "콘텐츠", "성격", "근거"], rows,
          {0: 34, 1: 18, 3: 60, 4: 24, 6: 40, 7: 30, 9: 34, 10: 50, 12: 60})
    sheet("비약구매값", "고급 강화의 비약을 산다면 한 개 값이 얼마 이하여야 하는가", "일반 골드 한 주 × 기간 ÷ (필요한 비약 − 한 번 받는 비약 − 한 주에 들어온 비약 × 기간). 실제 시세가 아니다(거래소 시세는 받지 못했다)",
          ["경로", "조건", "어디까지", "기간(주)", "필요한 비약", "한 번 받는 비약", "한 주에 들어온 비약", "한 주에 들어온 일반 골드", "한 개 값의 상한(골드)"], [[*z[:4], *[None if q_ is None else round(q_, 2) for q_ in z[4:]]] for z in price], {0: 34, 2: 38, 7: 24, 8: 24})
    sheet("강화보조재", "강화할 때마다 확률을 더하는 재료를 넣는다면(115레벨 여섯 부위, +12 → +15)", "공식 확률과 연속 실패 보너스에 %p를 더해 셈한 기대값이고 시뮬레이션 결과가 아니다(근거표 aid_add · aid_plus)",
          ["매번 넣는 재료", "더하는 확률(%p)", "강화 시도(기대)", "고급 강화의 비약(기대)"], [[n_, u_, round(t_, 2), round(q_, 2)] for n_, u_, t_, q_ in aid[0]], {0: 60, 1: 16, 2: 18, 3: 24})
    sheet("촉진제값", "강화 촉진제(+10%p) 하나를 두 인장 상점만으로 만들 때 드는 인장", "제작식 P1114, 여정의 인장 상점 P1254, 용사의 인장 상점 G100 · P1241. 실행에는 넣지 않은 셈이다(근거표 aid_boost)",
          ["촉진제", "오르나의 봉인된 힘", "계승 원석", "여정의 인장", "상자 한도로 걸리는 주", "용사의 인장(파편 100개씩)", "파편 한도로 걸리는 주", "경로 A 인장으로 한 주에(개)", "경로 B 인장으로 한 주에(개)"], [[z[0], *[round(v, 3) for v in z[1:]]] for z in aid[2]], {0: 26, **{i: 20 for i in range(1, 9)}})
    sheet("게브네제작", "조건 U8: 남는 귀속 골드와 봉인된 힘으로 만든 게브네의 강화석(1인 평균)", "저장된 거래와 성장 기록에서 직접 셌다. 시도 직전에 만들 수 있을 때만 넣는다",
          ["경로 · 조건", "확률 강화 시도", "만든 게브네", "넣은 시도", "분해한 봉인된 힘", "제작에 쓴 뉴에라의 강화석", "제작·분해에 쓴 골드", "강화에 쓴 고급 비약", "끝에 남은 귀속 골드"], [[z[0], *[round(v, 2) for v in z[1:]]] for z in aid[1]], {0: 60, **{i: 20 for i in range(1, 9)}})
    rows = [[r, k, title, z["name"], z["n"], round(z["play"], 1), z["day"], round(z["tries"], 2), z["ok"], c, round(n, 1), " · ".join(f"{a} {b}명" for a, b in z["open"]) if not i else None]
            for r, k, title, vs in inv for z in vs for i, (c, n) in enumerate(z["cost"])]
    sheet("실제투자", "표본 전체에서 실제로 치른 투자(첫 시도 순서, 하루 120분)", "저장된 거래에서 직접 셌다. 한 줄 = 투자 하나 × 쓴 품목 하나",
          ["경로", "조건", "내용", "투자", "시도한 사람", "첫 시도 P50 분", "첫 시도 P50 일", "평균 횟수", "성공한 사람", "쓴 품목", "1인 평균(전체 표본)", "연 전투"], rows, {2: 24, 3: 36, 9: 28, 10: 18, 11: 60})
    rows = [[o["key"], o["name"], o.get("route"), o.get("patch"), o.get("valid"), o.get("title"), o.get("value"), o.get("unit"), STATUS[o["status"]], o.get("why"), o.get("run_key"), o.get("test"),
             *[(e or {}).get("fired") for e in es], *[(e or {}).get("stage") for e in es], o.get("impact"), o.get("url")] for o, es in ev]
    sheet("규칙근거", "규칙마다 근거와 실제 발동", "발동 칸은 세 기준안(N01·M01·L01) 실행의 거래·판정 기록 줄 수다. 빈칸이면 그 경로에 없거나 거래로 세지 않는 규칙이다",
          ["키", "규칙", "경로", "문서", "유효 기간", "표·문단", "근거값", "단위", "상태", "사유·필요한 것", "실행 키", "시험", "발동(A)", "발동(B)", "발동(C)", "단계(A)", "단계(B)", "단계(C)", "영향 범위", "출처"], rows,
          {0: 16, 1: 50, 4: 22, 5: 30, 9: 60, 10: 34, 11: 34, 18: 30, 19: 50})
    rows = [[ROUTE[grp[0]], c["key"], c["name"], c["desc"], ch["desc"], str(shown(ch, "before"))[:300], str(shown(ch, "after"))[:300], ch["cell"]]
            for grp in ("a_all", "b_all", "c_all") for c in x.meta(grp)["conds"] for ch in (c["changes"] or [{"desc": "-", "before": "", "after": "", "cell": c.get("cell")}])]
    sheet("조건이력", "조건마다 기준안과 바뀐 칸", "원본 엑셀의 칸 주소까지 적는다", ["경로", "조건", "이름", "설명", "바뀐 항목", "전", "후", "원본 칸"], rows, {0: 34, 2: 38, 3: 60, 4: 44, 5: 30, 6: 30, 7: 20})
    rows = [["전체 실행", "PYTHONPATH=. python tools/heroes52/run_all.py --data webdata --samples 1000 --workers 4"], ["독립 검산", "PYTHONPATH=. python tools/heroes52/audit.py --data webdata --samples 1000"],
            ["보고서", "PYTHONPATH=. python tools/heroes52/report.py --data webdata"]]
    for r in "abc":
        for c in x.meta(f"{r}_all")["conds"]:
            for z in x.cell(f"{r}_all", c["key"])["timeline"]:
                rows.append([f"{r.upper()} {c['key']} {z['name']}", "PYTHONPATH=. " + R51.repro(x, f"{r}_all", c["key"], z["idx"])])
    sheet("재현명령", "전체와 표본 한 명을 다시 실행하는 명령", "저장소 폴더에서 실행한다", ["대상", "명령"], rows, {0: 40, 1: 110})
    return write_book(out, title="52차 재화 흐름 비교 결과", created=saved_stamp(x.meta("c_time")["finished"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, help="표본·결과를 저장할 폴더(커밋하지 않는다)")
    ap.add_argument("--samples", type=int, default=TR.MAIN)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--xlsx", default=str(BOOK))
    ap.add_argument("--flow", help="재화 흐름을 JSON으로도 적을 파일(그림 만들 때 쓴다)")
    a = ap.parse_args(argv)
    if a.samples != TR.MAIN and (a.out == str(OUT) or a.xlsx == str(BOOK)):
        ap.error("표본 수를 줄인 실행은 --out과 --xlsx로 다른 파일에 씁니다")
    app = App(Path(a.data), workers=a.workers)
    app.tempo.workers = max(1, a.workers)
    x, flow = Runs(app, a.samples), OrderedDict((r, app.econ.flow(RB.GROUPS[f"{r}_all"][0])) for r in "abc")
    text, *parts = render(x, flow)
    for p, b in ((a.out, text.encode("utf-8")), (a.xlsx, book(x, *parts[:3], flow, *parts[3:]))):
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        Path(p).write_bytes(b)
        print("→", p, len(b))
    if a.flow:
        Path(a.flow).write_text(json.dumps(flow, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
