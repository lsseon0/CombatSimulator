"""51차 보고서: 저장된 본 실행(48·50·51차)에서 비교표를 만든다 → docs/51-growth-economy/report.md 와 comparison.xlsx(둘 다 생성물).

실행: PYTHONPATH=. python tools/heroes51/report.py --data <저장 폴더> [--samples 1000] [--workers 4] [--out <md>] [--xlsx <결과 엑셀>]
- 저장된 표본이 있으면 다시 쓰고 없으면 실행한다(run_all과 같은 묶음). 값은 화면과 같은 저장 문서에서만 옮긴다.
- 원본이 다른 결과끼리는 목표와 규칙이 달라 어느 쪽이 낫다고 고르지 않는다. 손으로 고치지 않는다.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim import journey as J  # noqa: E402
from growthsim import tempo as T  # noqa: E402
from growthsim import tempo_run as TR  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.xlsx import SheetSpec, saved_stamp, write_book  # noqa: E402
from tools.heroes48 import report as R48  # noqa: E402
from tools.heroes50 import report as R50  # noqa: E402
from tools.heroes51 import official51 as O  # noqa: E402
from tools.heroes51 import run_all as RA  # noqa: E402
from tools.heroes51 import sample as S  # noqa: E402

DIR = ROOT / "docs" / "51-growth-economy"
OUT, BOOK = DIR / "report.md", DIR / "comparison.xlsx"
CO = "base_120"
g, sg = R48.g, R48.sg
STATUS = OrderedDict([("OFFICIAL", "공식"), ("COMMUNITY", "커뮤니티"), ("ASSUMPTION", "가정"), ("UNVERIFIED", "미확인")])
W13, W15, ALL13 = "115레벨 무기 +13", "115레벨 무기 +15", "무기와 방어구 다섯 부위 모두 +13"


DAYS = ("플레이 분은 전투를 한 시간만 센다. 들어갈 수 없는 전투가 있거나 하루에 돌 전투가 적으면 하루에 쌓이는 분이 줄어, 같은 날에 닿아도 분이 작게 나온다. "
        "그래서 분이 줄었다고 빨라졌다고 읽지 말고 경과일(시작한 날이 1일째)을 함께 본다.")


def q(t, k):
    """분위 시각. 전체의 그 비율만큼 이루지 못했으면 「미도달」."""
    return "미도달" if t[k] is None else g(t[k])


def at(p, d, k):
    """플레이 분과 경과일을 한 칸에."""
    return "미도달" if p[k] is None else f"{g(p[k])}분({g(d[k])}일)"


def avg(t):
    """평균. 전원이 이뤘을 때만 전체 평균이고, 아니면 달성자 평균과 인원."""
    return "-" if t["mean"] is None else g(t["mean"]) if t["full"] else f"{g(t['mean'])} ({t['achieved']:,}명)"


class Runs:
    """묶음별 실행 번호와 저장 문서."""

    def __init__(self, app, samples, say=print):
        self.t, self.n = app.tempo, samples
        self.r48 = R48.main_run(app, samples=samples if samples != TR.MAIN else None, say=say)
        self.r50 = R48.main_run(app, samples=samples if samples != TR.MAIN else None, src=R50.SRC, say=say)
        self.ids = OrderedDict((k, RA.run(app, k, samples, say)) for k in RA.GROUPS)

    def res(self, group, cond, cohort=CO, ref=None):
        return self.t.result({"48": self.r48, "50": self.r50}.get(group) or self.ids[group], cond, cohort, ref=ref)

    def rows(self, group, cond, cohort=CO):
        rows = self.res(group, cond, cohort)["summary"]["steps"]["rows"]
        twice = {r["name"] for r in rows if sum(o["name"] == r["name"] for o in rows) > 1}      # 같은 성장을 두 기한으로 재는 기준
        return OrderedDict((f"{r['name']}(기한 {g(r['plan'])}분)" if r["name"] in twice else r["name"], r) for r in rows)

    def cell(self, group, cond, cohort=CO):
        rid = {"48": self.r48, "50": self.r50}.get(group) or self.ids[group]
        return self.t._cell(self.t._meta(rid), cond, cohort, None)[1]

    def meta(self, group):
        return self.t._meta({"48": self.r48, "50": self.r50}.get(group) or self.ids[group])


def times(cell, name):
    """표본 번호 순서의 첫 달성 플레이 분(미달 None)."""
    i = next(r["i"] for r in cell["summary"]["steps"]["rows"] if r["name"] == name)
    return [None if r.get("tech") or r["cr"][i]["first"] is None else r["cr"][i]["first"][0] for r in sorted(cell["rows"], key=lambda r: r["i"])]


def all13(cell):
    """무기와 다섯 부위가 모두 +13이 된 첫 시각. 한꺼번에 재는 기준이 없는 원본은 여섯 기준의 가장 늦은 시각."""
    if ALL13 in {r["name"] for r in cell["summary"]["steps"]["rows"]}:
        return times(cell, ALL13)
    each = zip(*[times(cell, nm) for nm in [W13] + [f"115레벨 {n} +13" for _k, n in O.PARTS]])
    return [None if None in v else max(v) for v in each]


def dist(xs, n):
    """n명 가운데 이룬 값들 → 평균·분위(미달은 가장 늦은 쪽)."""
    ys = sorted(x for x in xs if x is not None)
    at = lambda p: ys[T.rank(p, n) - 1] if T.rank(p, n) <= len(ys) else None                    # noqa: E731
    return {"n": n, "achieved": len(ys), "full": len(ys) == n, "mean": sum(ys) / len(ys) if ys else None, "p50": at(0.5), "p90": at(0.9), "p95": at(0.95)}


def paired(a, b):
    """같은 표본 번호끼리의 차이(b − a). 둘 다 이룬 표본만."""
    d = [y - x for x, y in zip(a, b) if x is not None and y is not None]
    return {"n": len(d), "mean": sum(d) / len(d) if d else None, "fast": sum(x < -1e-6 for x in d), "slow": sum(x > 1e-6 for x in d)}


def table(head, rows, right=1):
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" if i < right else "---:" for i in range(len(head))) + "|"]
    return out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows] + [""]


def reason(r):
    s = sum(n for _k, n in r["rep"]) or 1
    return " · ".join(f"{J.REASONS[k][0] if k in J.REASONS else '진단 없음'} {n / s * 100:.0f}%" for k, n in sorted(r["rep"], key=lambda x: -x[1])[:2])


def day_table(x, group, goals):
    """조건마다 목표에 닿은 날(시작한 날이 1일째): 플레이 분이 아니라 달력으로 본 빠르기."""
    rows = []
    for c in x.meta(group)["conds"]:
        have = x.rows(group, c["key"])
        rows.append([c["key"], c["name"], *[days_of(have[nm]["time"]["day"]) if nm in have else "-" for nm in goals]])
    return table(["조건", "내용", *goals], rows, 2)


def head_table(x):
    m, a, b = x.meta("a_plan"), x.meta("a_plan"), x.meta("b_all")
    cells = sum(len(x.meta(k)["cells"]) for k in x.ids)
    uniq = len({(x.meta(k)["source"]["id"], *c) for k in x.ids for c in x.meta(k)["cells"]})
    out = table(["항목", "값"], [
        ["경로 A 원본", f"{a['source']['name']} · `{a['source']['sha']}`"], ["경로 B 원본", f"{b['source']['name']} · `{b['source']['sha']}`"],
        ["엔진 · 집계 판", f"{m['engine']} · {m['calc']}"], ["표본", f"조건 × 유형마다 {m['samples']:,}명(전역 표본 번호 {m['sample_ids'][0]}~{m['sample_ids'][1]}, 시드 {m['seed']})"],
        ["칸", f"{uniq}칸, 모두 {uniq * m['samples']:,}명(묶음끼리 겹친 {cells - uniq}칸은 한 번만 셈)"], ["관측", f"경로 A {m['days']}일 · 경로 B {b['days']}일"],
        ["기술 중단 · 수지 불일치", f"{sum(sum(x.meta(k)['errors'].values()) for k in x.ids)}명 · {sum(x.res(k, c, h)['summary']['bad'] for k in x.ids for c, h, _o in x.meta(k)['cells'])}건"],
        ["비교군", f"48차 `{x.meta('48')['source']['sha'][:12]}` · 50차 `{x.meta('50')['source']['sha'][:12]}`(커밋된 원본 그대로, 같은 시드)"]])
    return out + table(["묶음", "실행 번호", "보는 것"], [[k, f"`{v}`", RA.GROUPS[k][3]] for k, v in x.ids.items()], 3)


def compare_versions(x):
    """같은 이름의 목표를 48·50·51차에서 나란히."""
    a, b, c = x.rows("48", x.meta("48")["conds"][0]["key"]), x.rows("50", x.meta("50")["conds"][0]["key"]), x.rows("a_plan", "N01")
    rows, data = [], []
    for nm, r in c.items():
        line = [nm, g(r["plan"])]
        for v in (a.get(nm), b.get(nm), r):
            line.append("없음" if v is None else f"{avg(v['time']['play'])} / {q(v['time']['play'], 'p50')} / {q(v['time']['play'], 'p90')} / {q(v['time']['play'], 'p95')}")
        o = b.get(nm)
        line += ["-" if o is None else f"{o['by_plan']:,}명 → {r['by_plan']:,}명"]
        rows.append(line)
        data.append((nm, r["plan"], a.get(nm), o, r))
    return table(["목표", "목표 분", "48차", "50차", "51차 경로 A(통합안)", "기한 내 50차 → 51차"], rows), data


def chapters(x, group, cond):
    """챕터를 끝낸 시각과 챕터 하나의 길이(표본별 값의 분위)."""
    rows = []
    for c in x.res(group, cond)["summary"]["chapters"]:
        t, l = c["time"]["play"], c["length"]
        rows.append([c["name"], g(c["plan"]), avg(t), q(t, "p50"), q(t, "p90"), q(t, "p95"), avg(l), q(l, "p50"), q(l, "p90"), q(l, "p95")])
    return table(["챕터", "계획 분", "끝난 시각 평균", "P50", "P90", "P95", "챕터 길이 평균", "P50", "P90", "P95"], rows)


def days_of(t):
    """경과일: 평균 / P50 / P90. 평균은 전원이 이뤘으면 전체 평균, 아니면 달성자 평균과 인원."""
    who = "" if t["full"] else f" ({t['achieved']:,}명)"
    return "-" if t["mean"] is None else f"{g(t['mean'], 1)}{who} / {q(t, 'p50')} / {q(t, 'p90')}"


def chapter_change(x):
    """같은 이름의 챕터가 끝난 시각: 50차 기준안 → 51차 경로 A 통합안."""
    old = {c["name"]: c["time"] for c in x.res("50", x.meta("50")["conds"][0]["key"])["summary"]["chapters"]}
    rows = []
    for c in x.res("a_plan", "N01")["summary"]["chapters"]:
        o = old.get(c["name"])
        if o is None:
            continue
        a, b = o["play"], c["time"]["play"]
        rows.append([c["name"], g(c["plan"]), *[f"{(avg if k == 'mean' else lambda t, k=k: q(t, k))(a)} → {(avg if k == 'mean' else lambda t, k=k: q(t, k))(b)}"
                                                + (f" ({sg(b[k] - a[k])})" if a[k] is not None and b[k] is not None else "") for k in ("mean", "p50", "p90", "p95")], days_of(o["day"]), days_of(c["time"]["day"])])
    return table(["챕터", "계획 분", "평균", "P50", "P90", "P95", "50차 경과일 평균 / P50 / P90", "51차 경과일 평균 / P50 / P90"], rows)


def stalls(x):
    """같은 목표 앞의 가장 긴 무투자 구간과 까닭: 50차 기준안 · 51차 경로 A."""
    old, new = x.rows("50", x.meta("50")["conds"][0]["key"]), x.rows("a_plan", "N01")
    rows = []
    for nm in (W13, W15, ALL13):
        for lab, r in (("50차", old.get(nm)), ("51차", new.get(nm))):
            if r is None:
                continue
            k, s = r["gap"], sum(n for _k, n in r["rep"]) or 1
            rows.append([nm, lab, g(k["mean"]), g(k["p50"]), g(k["p90"]), g(k["max"]), f"{r['stalled']:,}",
                         " · ".join(f"{J.REASONS[c][0] if c in J.REASONS else '진단 없음'} {n:,}명({n / s * 100:.0f}%)" for c, n in sorted(r["rep"], key=lambda v: -v[1]))])
    return table(["목표", "차수", "무투자 평균", "P50", "P90", "최대", "멈춘 사람", "대표 까닭"], rows, 2)


def pace(x, cells, elixir="고급 강화의 비약", since=9, until=14):
    """무기 +13의 재료가 들어온 속도: until일째까지 받은 양, 하루에 실제로 싸운 분, 그때까지 돈 재료 전투와 레이드."""
    rows = []
    for grp, k in cells:
        pack, recs = raws(x, grp, k)
        goal = next(i for i, d in pack["investments"].items() if d["name"] == W13 and i.endswith("@13"))
        cur = next(c for c, v in pack["currencies"].items() if v["name"] == elixir)
        name = next(c["name"] for c in x.meta(grp)["conds"] if c["key"] == k)
        got = mins = farm = raid = day = 0
        for r in recs:
            at, (t, j) = S.clock(r), done_at(r, goal)
            day += at(t, gl=j)[1]
            got += sum(v for n, (tt, o, _s, c, v, *_) in enumerate(r["tx"]) if c == cur and not o and at(tt, tx=n)[1] <= until)
            for a in r["acts"]:
                mins += a[1] if since <= a[5] <= until else 0
                if a[3] and a[0] + a[1] <= t + 1e-6:
                    farm += pack["contents"][a[2]]["name"] == "니플헤임 전투"
                    raid += a[2].startswith("raid")
        rows.append([k, name, g(day / x.n, 2), g(got / x.n, 1), g(mins / x.n / (until - since + 1), 1), g(farm / x.n, 1), g(raid / x.n, 1)])
    return table(["조건", "내용", "+13까지 경과일 평균", f"{until}일째까지 받은 {elixir}", f"{since}~{until}일째 하루에 싸운 분", "+13까지 니플헤임 전투", "+13까지 레이드"], rows, 2)


def steps_table(x, group, cond):
    rows = []
    for nm, r in x.rows(group, cond).items():
        t, s, k = r["time"]["play"], r["since"], r["gap"]
        rows.append([r["no"], nm, g(r["plan"]), f"{r['by_plan'] / r['n'] * 100:.1f}%", avg(t), q(t, "p50"), q(t, "p90"), q(t, "p95"), r["miss"],
                     f"{g(s['p50'])} / {g(s['p90'])}" if s["n"] else "-", f"{g(k['p50'])} / {g(k['p90'])}", reason(r) if r["stalled"] else "-"])
    return table(["순서", "성장 목표", "목표 분", "기한 내", "평균", "P50", "P90", "P95", "미달", "직전 목표 뒤 P50 / P90", "가장 긴 무투자 P50 / P90", "멈춘 까닭"], rows, 2)


def one_change(x, group, goals, keep=None):
    """조건마다 부모안과의 차이: 달성 인원, 분위, 같은 표본끼리의 평균 차이."""
    m, rows, data = x.meta(group), [], []
    for c in m["conds"]:
        if keep and c["key"] not in keep:
            continue
        ref, line = c.get("parent"), [c["key"], c["name"], c.get("parent") or "-"]
        cell = x.cell(group, c["key"])
        have = {r["name"]: r for r in cell["summary"]["steps"]["rows"]}
        for nm in goals:
            r = have.get(nm)
            if r is None:
                line += ["-", "-"]
                continue
            t = r["time"]["play"]
            d = None
            if ref in {k["key"] for k in m["conds"]}:
                rc = x.cell(group, ref)
                if nm in {r["name"] for r in rc["summary"]["steps"]["rows"]}:
                    d = paired(times(rc, nm), times(cell, nm))
            line += [f"{t['achieved']:,} · {q(t, 'p50')} / {q(t, 'p90')} / {q(t, 'p95')}", "-" if d is None or d["mean"] is None else f"{sg(d['mean'])} ({d['n']:,})"]
            data.append((group, c["key"], c["name"], ref, nm, r, d))
        rows.append(line)
    head = ["조건", "내용", "부모안"]
    for nm in goals:
        head += [f"{nm}: 달성 · P50 / P90 / P95", "부모안과 평균 차이(둘 다 이룬 표본)"]
    return table(head, rows, 3), data


def ledger_all(x, group, cond):
    """저장된 표본에서 거래를 직접 더한 1인 평균: {품목: ({받은 곳: 양}, {쓴 곳: 양}, 기말)}."""
    pack, recs = raws(x, group, cond)
    acc = OrderedDict((c, [{}, {}, 0]) for c in pack["currencies"])
    for r in recs:
        for _t, o, src, cur, v, *_ in r["tx"]:
            d = acc[cur][o]
            d[src] = d.get(src, 0) + v
        for c, v in r["bal"].items():
            acc[c][2] += v
    return pack, {c: (*({s: v / x.n for s, v in d.items()} for d in (a, b)), e / x.n) for c, (a, b, e) in acc.items() if a or b}


def invested(x, group, cond):
    """저장된 표본 전체에서 실제로 치른 투자를 첫 시도 순서로: 시도한 사람 · 첫 시도 · 시도 수 · 성공 · 쓴 양 · 그 투자가 연 전투."""
    pack, recs = raws(x, group, cond)
    nm, acc = {c: v["name"] for c, v in pack["currencies"].items()}, {}
    for r in recs:
        at, mine, enter, won = S.clock(r), {}, [], {}
        for _t, o, src, cur, v, *_ in r["tx"]:
            if o and src in pack["investments"]:
                d = acc.setdefault(src, {"play": [], "day": [], "n": 0, "ok": 0, "cost": {}, "open": {}})
                d["cost"][cur] = d["cost"].get(cur, 0) + v
        for j, g_ in enumerate(r["glog"]):
            t, kind, key = g_[1], g_[3], g_[4]
            if kind == "enter":
                enter.append((key, g_[5] or {}, list(won.get(t, []))))              # 이 입장보다 먼저 적힌 같은 때의 성공
            elif kind in ("ok", "fail") and key in acc:
                m = mine.setdefault(key, [t, 0, 0, j])
                m[1], m[2] = m[1] + 1, m[2] + (kind == "ok")
                if kind == "ok":
                    won.setdefault(t, []).append(key)
        for key, (t, n, ok, j) in mine.items():
            d, (p, day) = acc[key], at(t, gl=j)
            d["play"].append(p), d["day"].append(day)
            d["n"], d["ok"] = d["n"] + n, d["ok"] + ok
        for c, have, up in enter:                                      # 같은 때 성공한 투자를 차례로 더해, 최소값을 처음 넘긴 투자 하나에만 센다
            gate = next((e for e in pack["contents"][c]["entry"] if e.get("use") and e["stat"] in have), None)
            up = [(k, sum(e["value"] for e in pack["investments"][k]["effects"] if e["stat"] == gate["stat"])) for k in up] if gate else []
            v = have[gate["stat"]] - sum(a for _k, a in up) if gate else 0
            for k, a in up:
                if v < gate["min"] <= v + a:
                    acc[k]["open"][c] = acc[k]["open"].get(c, 0) + 1
                v += a
    out = []
    for key, d in acc.items():
        if d["play"]:
            p, day = T._dist(d["play"]), T._dist(d["day"])
            out.append({"name": pack["investments"][key]["name"], "n": len(d["play"]), "play": p["p50"], "mean": p["mean"], "day": day["p50"], "tries": d["n"] / len(d["play"]), "ok": d["ok"],
                        "cost": [(nm[c], v / x.n) for c, v in d["cost"].items()], "open": sorted(((pack["contents"][c]["name"], n) for c, n in d["open"].items()), key=lambda v: -v[1])})
    return sorted(out, key=lambda r: (r["play"], r["mean"], r["name"]))


def invest_table(rows):
    return table(["투자", "시도한 사람", "첫 시도 P50", "시도한 사람의 평균 횟수", "성공한 사람", "쓴 양(전체 표본 1인 평균)", "이 투자로 최소 능력치를 넘겨 열린 전투"],
                 [[r["name"], f"{r['n']:,}", f"{g(r['play'])}분 · {g(r['day'])}일", g(r["tries"], 2), f"{r['ok']:,}", "<br>".join(f"{c} {g(v, 1)}" for c, v in r["cost"]),
                   "<br>".join(f"{c} {n:,}명" for c, n in r["open"]) or "-"] for r in rows])


def raws(x, group, cond, co=CO):
    """(실행 팩, 저장된 표본 기록들)."""
    m = x.meta(group)
    pack = x.t._pack(m, cond)
    key = TR.behaviour(pack)
    return pack, (r for s, k in TR.shards_of(x.n) for r in TR.load(x.t.shards, key, co, m["orders"][0]["key"], m["seed"], s, k))


def done_at(r, goal):
    """그 단계를 처음 성공한 (접속 분, 성장 기록 번호). 없으면 None."""
    return next(((e[1], j) for j, e in enumerate(r["glog"]) if e[3] == "ok" and e[4] == goal), None)


def opener(r, goal, cost):
    """목표 단계의 성공 결제와, 그 결제를 가능하게 한 마지막 재료 유입: (결제 시각, 유입 시각, 품목, 출처, 앞 시도 시각). 없으면 None."""
    pays = [n for n, t in enumerate(r["tx"]) if t[1] and t[2] == goal and t[3] in cost]
    if not pays or done_at(r, goal) is None:
        return None
    t1 = r["tx"][pays[-1]][0]
    lo = min(n for n in pays if r["tx"][n][0] == t1)                                            # 마지막 결제 시각의 첫 시도
    bal, need = dict(r["open"]), dict(cost)
    for _t, o, _s, c, v, *_ in r["tx"][:lo]:
        bal[c] = bal.get(c, 0) + (-v if o else v)
    n = next((n for n in range(lo - 1, -1, -1) if not r["tx"][n][1] and r["tx"][n][3] in need and bal[r["tx"][n][3]] - sum(
        v[4] for v in r["tx"][n:lo] if not v[1] and v[3] == r["tx"][n][3]) < need[r["tx"][n][3]]), None)
    before = [r["tx"][k][0] for k in pays if r["tx"][k][0] < t1]
    return None if n is None else (t1, r["tx"][n][0], r["tx"][n][3], r["tx"][n][2], before[-1] if before else None)


def boundary(x, cells):
    """무기 +15 계획 시각의 바로 앞뒤: 몇 명이 계획 뒤 하루 안으로 밀렸고, 무엇을 기다렸고, 다음 접속까지 얼마나 비었는가."""
    rows = []
    for grp, k in cells:
        name = next(c["name"] for c in x.meta(grp)["conds"] if c["key"] == k)
        plan = next(r["plan"] for r in x.rows(grp, k).values() if r["name"] == W15)
        pack, recs = raws(x, grp, k)
        goal = next(i for i, d in pack["investments"].items() if d["name"] == W15 and i.endswith("@15"))
        cost = {c: v for c, v in pack["investments"][goal]["cost"].items()}
        two = pack.get("wallets") or {}
        if two.get("on") and two["free"] in cost:                                               # 골드는 두 지갑을 함께 쓴다: 부족한 적이 없어 재료만 본다
            cost.pop(two["free"])
        by, late, far, src, wait, off = 0, 0, 0, {}, [], []
        for r in recs:
            done, at = done_at(r, goal), S.clock(r)
            if done is None:
                continue
            p, day = at(done[0], gl=done[1])
            if p <= plan + 1e-6:
                by += 1
                continue
            if p > plan + 120 + 1e-6:
                continue
            late += 1
            far += day > max((a[5] for a in r["acts"] if at(a[0] + a[1])[0] <= plan + 1e-6), default=1)          # 계획 시각까지 마친 마지막 전투의 날
            o = opener(r, goal, cost)
            if o is None:
                continue
            nm = f"{pack['currencies'][o[2]]['name']} ← {S.src_name(pack, o[3])}"
            src[nm] = src.get(nm, 0) + 1
            if o[4] is not None:
                wait.append(at(o[1])[0] - at(o[4])[0])
            if day > 1:                                                                        # 앞 접속이 끝난 실제 시각 → 이 접속을 시작한 실제 시각
                end = max(a[0] + a[1] for a in r["acts"] if a[5] == day - 1)
                off.append(1440 - (end - r["ses"][day - 2]))
        top = sorted(src.items(), key=lambda v: -v[1])[:2]
        rows.append([k, name, f"{by:,}", f"{late:,}", f"{far:,}", "<br>".join(f"{a} {b:,}명" for a, b in top) or "-",
                     g(T._dist(wait)["p50"]) if wait else "-", g(T._dist(off)["p50"] / 60, 1) if off else "-"])
    return table(["조건", "내용", "계획까지", "계획 뒤 120분 안", "그중 날짜가 바뀐 뒤", "마지막에 채워진 재료 ← 받은 곳(많은 순 둘)", "앞 시도 뒤 그 재료까지 다른 전투를 한 분 P50", "앞 접속 끝 → 이번 접속(시간) P50"], rows, 2)


def first_box(x, cells, box="고급 강화의 비약 10개 묶음"):
    """주간 오르나 보상 상자를 처음 받은 날: 시작 요일에 따라 10회를 채우는 주가 달라지고, 한 번을 못 채우면 한 주가 밀린다."""
    rows = []
    for grp, k, co in cells:
        name = next(c["name"] for c in x.meta(grp)["conds"] if c["key"] == k)
        pack, recs = raws(x, grp, k, co)
        cur = next(c for c, v in pack["currencies"].items() if v["name"].startswith(box))
        goal = next(i for i, d in pack["investments"].items() if d["name"] == W13 and i.endswith("@13"))
        seen = {}
        for r in recs:
            at = S.clock(r)
            day = next((at(t[0], tx=n)[1] for n, t in enumerate(r["tx"]) if t[3] == cur and not t[1] and t[2] == "week_raid_orna"), None)
            done = done_at(r, goal)
            d = seen.setdefault(day, [0, 0, []])
            d[0] += 1
            d[1] += bool(day and done and at(done[0], gl=done[1])[1] < day)
            d[2].append(sum(1 for a in r["acts"] if a[3] and a[2].startswith("raid115_") and a[5] < (day or 10 ** 9) - 7))
        for n, day in enumerate(sorted(seen, key=lambda v: v or 10 ** 9)):
            c, had, wins = seen[day]
            rows.append([k if not n else "", f"{name} · {next(h['name'] for h in x.meta(grp)['cohorts'] if h['key'] == co)}" if not n else "", f"{day}일째" if day else "받지 못함", f"{c:,}", f"{had:,}", f"{sorted(wins)[(len(wins) - 1) // 2]:,}"])
    return table(["조건", "내용", "처음 받은 날", "사람", "그 전에 무기 +13을 만든 사람", "받기 한 주 전까지 쌓은 오르나 완수 P50"], rows, 2)


def money(x, group, cond, items):
    pack, led = ledger_all(x, group, cond)
    ids = {v["name"]: c for c, v in pack["currencies"].items()}
    rows = []
    for nm in items:
        c = ids.get(nm)
        if c not in led:
            continue
        a, b, e = led[c]
        two = []
        for d in (a, b):
            t = {}
            for s, v in d.items():
                t[S.src_name(pack, s)] = t.get(S.src_name(pack, s), 0) + v
            top = sorted(t.items(), key=lambda kv: -kv[1])
            two.append((sum(t.values()), "<br>".join(f"{k} {g(v, 1)}" for k, v in top[:6]) + (f"<br>그 밖 {len(top) - 6}곳 {g(sum(v for _k, v in top[6:]), 1)}" if len(top) > 6 else "")))
        rows.append([nm, g(two[0][0], 1), two[0][1] or "-", g(two[1][0], 1), two[1][1] or "-", g(e, 1)])
    return table(["품목", "받은 양", "받은 곳", "쓴 양", "쓴 곳", "끝 재고"], rows)


def person(x, group, cond, idx):
    """저장된 표본 한 명의 투자 순서(sample.py와 같은 표)."""
    m = x.meta(group)
    pack, s = x.t._pack(m, cond), idx // TR.SHARD * TR.SHARD
    r = next(r for r in TR.load(x.t.shards, TR.behaviour(pack), CO, m["orders"][0]["key"], m["seed"], s, min(TR.SHARD, x.n - s)) if r["idx"] == idx)
    return table(["경과일", "플레이 분", "일어난 일", "대상", "쓴 양 · 능력치", "그 직후 재고"], [[f"{d}일", g(p), *rest] for d, p, *rest in S.story(pack, r)], 6)


def gates_table(x, group, cond):
    rows = []
    for d in x.res(group, cond)["summary"]["steps"]["gates"]:
        rows.append([d["name"], " · ".join(f"{n['stat']} {n['min']:,}" for n in d["need"]), f"{d['blocked']:,}", g(d["short"]), f"{d['opened']:,}", g(d["open"]["p50"]),
                     g(d["wait"]["p50"]) if d["wait"]["n"] else "-"])
    return table(["전투", "최소 능력치", "막힌 사람", "처음 부족(P50)", "열린 사람", "열린 때 P50(분)", "막혀 있던 시간 P50(분)"], rows, 2)


STAGES = ("발동 확인", "이 실행에서는 발동 없음", "시험으로 확인", "실행에 쓰지 않음")


def evidence(x):
    """두 원본의 근거표를 합친 것(경로 B에만 있는 규칙도 센다): 상태마다 어디까지 확인했는가 · 미확인 목록."""
    a = {e["key"]: e for e in x.res("a_plan", "N01")["evidence"]}
    b = {e["key"]: e for e in x.res("b_all", "M01")["evidence"]}
    rows, gap, cnt = [], [], {s: Counter() for s in STATUS}
    for k in {**a, **b}:
        e, f = a.get(k) or {}, b.get(k) or {}
        rows.append((e, f))
        one = e or f
        cnt[one["status"]][min((v["stage"] for v in (e, f) if v), key=STAGES.index)] += 1
        if one["status"] == "UNVERIFIED":
            gap.append([one["name"], one["why"], one.get("impact") or "-"])
    body = [[v, sum(cnt[s].values()), *[cnt[s][g] for g in STAGES]] for s, v in STATUS.items()]
    body.append(["합계", *[sum(r[i] for r in body) for i in range(1, len(STAGES) + 2)]])
    return rows, table(["근거 상태", "규칙 수", "본 실행 기록으로 발동 확인", "꺼 둔 규칙(이 두 실행에서는 발동 없음)", "시험으로만 확인", "실행에 쓰지 않음(사실·빈칸만 적음)"], body), table(["확인하지 못한 것", "왜 못 했고 무엇이 필요한가", "영향을 받는 결과"], gap, 3)


def render(x):
    A, B = "a_plan", "b_all"
    md = ["# 51차 성장 경제: 본 실행 보고서", "",
          "이 문서는 `tools/heroes51/report.py`가 저장된 실행 결과에서 만든 생성물이다(손으로 고치지 않는다). 모두 시뮬레이션 결과이며 실제 이용자의 기록이 아니다. "
          "시간 단위는 따로 적지 않으면 전투를 하고 있던 누적 플레이 분이다. 분위수는 시작한 표본 전체를 분모로 세고, 그만큼 이루지 못했으면 「미도달」이다. 특정 안을 승자로 고르지 않는다.", "",
          "## 실행 조건", ""] + head_table(x)
    t, versions = compare_versions(x)
    md += ["## 같은 목표를 48·50·51차에서 나란히(하루 120분)", "", "칸은 평균 / P50 / P90 / P95. 평균은 전원이 이뤘으면 전체 평균, 아니면 달성자 평균과 인원이다. "
           "「없음」은 그 차수가 재지 않은 목표다.", ""] + t
    md += ["## 챕터가 끝난 시각의 변화: 50차 기준안 → 51차 경로 A 통합안(하루 120분)", "",
           "두 원본은 부위 수·입장 조건·재화 규칙이 달라 어느 쪽이 낫다는 뜻이 아니다. 마지막 챕터 「방어구 다섯 부위 +13」은 50차에 없어 뺐다. 단위는 누적 플레이 분이다. "
           + DAYS, ""] + chapter_change(x)
    md += ["### 목표 앞에서 투자 없이 보낸 가장 긴 시간", "", f"표본마다 그 목표에 닿기 전(못 닿았으면 관측 끝까지) 투자가 한 번도 없던 가장 긴 구간이다(분). {J.RULE}.", ""] + stalls(x)
    md += ["### 무기 +13의 재료가 들어온 속도", "", "저장된 거래에서 직접 센 1인 평균이다. 9일째는 115레벨 보급 장비를 받는 날이고, 14일째는 두 번째 주간 보상을 받기 바로 전날이다. "
           "하루에 싸운 분이 120보다 작으면 들어갈 수 있는 전투를 다 돌고 접속 시간이 남은 것이다.", ""] + \
        pace(x, [("a_step", "F00"), ("a_step", "A05"), ("a_step", "A06"), (A, "P01"), (A, "N01"), (A, "Q03"), (A, "Q04")])
    md += ["## 챕터별 시각: 경로 A 통합안(하루 120분)", ""] + chapters(x, A, "N01") + ["비교군인 50차 기준안의 챕터별 시각:", ""] + chapters(x, "50", x.meta("50")["conds"][0]["key"])
    md += ["## 성장 순서표: 경로 A 통합안(하루 120분)", "", f"직전 목표 뒤 시간은 표본마다 따로 뺀 값의 분위다. {J.RULE}.", ""] + steps_table(x, A, "N01")
    md += ["## 챕터별 시각: 경로 B 영웅의 길 완료 뒤(하루 120분)", ""] + chapters(x, B, "M01") + ["### 성장 순서표", ""] + steps_table(x, B, "M01")
    # 보급 수령 뒤 같은 목표까지
    ca, cb = x.cell(A, "N01"), x.cell(B, "M01")
    base = times(ca, "115레벨")
    rows = []
    for nm in (W13, "시드 별궁 첫 완수", W15, ALL13):
        of = all13 if nm == ALL13 else lambda cell, nm=nm: times(cell, nm)
        d = dist([None if v is None or s is None else v - s for v, s in zip(of(ca), base)], x.n)
        rows.append([nm, *[f"{avg(v)} / {q(v, 'p50')} / {q(v, 'p90')} / {q(v, 'p95')}" for v in (d, dist(of(cb), x.n))]])
    md += ["## 115레벨 보급 장비를 받은 뒤 같은 목표까지", "", "경로 A는 115레벨 보급 장비를 받은 시각부터, 경로 B는 시작(120레벨, 같은 +12 장비 보유)부터 잰다. "
           "시작 재료·레벨이 달라 어느 경로가 빠르다고 견주는 값이 아니다. 칸은 평균 / P50 / P90 / P95.", ""] + table(["목표", "경로 A", "경로 B"], rows)
    md += ["## 한 가지씩만 바꾼 효과(50차 기준안 F00에서 출발)", "",
           "아래 비교표들의 평균 차이는 같은 표본 번호끼리 뺀 값(이 조건 − 부모안)이고 음수면 빨라진 것이다. 시드가 같아도 거래가 처음 갈라진 뒤에는 난수를 쓰는 순서가 달라져 같은 강화 운이 아니다. "
           "차이가 0에 가까운 값은 운이 갈린 결과일 수 있다. 원본에 바꾼 칸은 `comparison.xlsx`의 「조건이력」에 있다.", ""]
    t, d1 = one_change(x, "a_step", [W13, W15, ALL13])
    md += t + ["### 같은 비교를 경과일로", "", DAYS + " 칸은 평균 / P50 / P90(일).", ""] + day_table(x, "a_step", [W13, W15, ALL13]) + ["## 투자 순서 · 인장 용도 · 가정 확인(경로 A)", ""]
    t, d2 = one_change(x, A, [W13, "시드 별궁 첫 완수", W15, ALL13])
    md += t + ["### 같은 비교를 경과일로", ""] + day_table(x, A, [W13, "시드 별궁 첫 완수", W15, ALL13]) + ["## 투자 순서 · 가정 확인(경로 B)", ""]
    t, d3 = one_change(x, B, [W13, "시드 별궁 첫 완수", W15, "기사단 첫 완수"])
    md += t + ["### 같은 비교를 경과일로", ""] + day_table(x, B, [W13, "시드 별궁 첫 완수", W15, "기사단 첫 완수"]) + ["## 시작 요일(경로 A 통합안)", ""]
    t, d4 = one_change(x, "a_day", [W13, W15])
    md += t + ["### 같은 비교를 경과일로", ""] + day_table(x, "a_day", [W13, W15]) + ["### 계획 3,360분 바로 앞과 뒤", "", f"{W15}을 계획 시각까지 만든 사람과, 계획 뒤 하루(120분) 안에 만든 사람이다. 날짜가 바뀌며 한꺼번에 들어오는 주간 보상을 기다린 경우를 가려낸다. "
               "플레이 분에는 접속하지 않은 시간이 들어가지 않아, 마지막 칸에 실제로 비어 있던 시간을 따로 적는다.", ""] + \
        boundary(x, [("a_step", "F00"), ("a_step", "A03"), (A, "N01"), (A, "P02")] + [("a_day", f"D{i}") for i in range(1, 7)])
    md += ["### 첫 주간 오르나 보상을 받은 날", "", "시작한 요일마다 그 주에 오르나를 10회 이길 수 있는 날 수가 다르다. 10회에 한 번이라도 모자라면 상자(고급 강화의 비약 20개)가 한 주 뒤로 밀린다.", ""] + \
        first_box(x, [(A, "N01", CO)] + [("a_day", f"D{i}", CO) for i in range(1, 7)] + [("a_time", k, "heavy_240") for k in ("F00", "N01")])
    md += ["## 하루 접속 시간", ""]
    rows = []
    for grp, keys in (("a_time", ("F00", "N01")), ("b_time", ("M01", "M02", "M03"))):
        nm = {c["key"]: c["name"] for c in x.meta(grp)["conds"]}
        for k in keys:
            for h in x.meta(grp)["cohorts"]:
                r = x.rows(grp, k, h["key"])
                line = [f"{'A' if grp[0] == 'a' else 'B'} {k} {nm[k]}", h["name"]]
                for gn in (W13, W15, ALL13):
                    if gn not in r:
                        line.append("-")
                        continue
                    p, d = r[gn]["time"]["play"], r[gn]["time"]["day"]
                    line.append(f"{p['achieved']:,}명 · {at(p, d, 'p50')} / {at(p, d, 'p90')}")
                rows.append(line)
    md += table(["조건", "하루 접속", f"{W13} P50 / P90", f"{W15} P50 / P90", f"{ALL13} P50 / P90"], rows, 2)
    md += ["## 입장 능력치로 막힌 전투", "", "### 경로 A 통합안", ""] + gates_table(x, A, "N01") + ["### 경로 B 무기 우선", ""] + gates_table(x, B, "M01")
    items = ["고급 강화의 비약", "강화의 비약", "뉴에라의 강화석", "골드(캐릭터 귀속)", "골드", "여정의 인장", "용사의 인장", "AP"]
    md += ["## 재화 수지(하루 120분, 관측 끝 또는 첫 회차 끝까지, 1인 평균)", "", "### 경로 A 통합안", ""] + money(x, A, "N01", items) + ["### 경로 B 무기 우선", ""] + money(x, B, "M01", items)
    inv = [("A", "N01", "통합안", invested(x, A, "N01")), ("B", "M01", "무기 우선", invested(x, B, "M01")), ("B", "M03", "입장 부족치 우선", invested(x, B, "M03"))]
    md += ["## 실제로 일어난 투자(하루 120분, 표본 전체)", "", "저장된 거래와 성장 기록에서 직접 셌다. 첫 시도가 빠른 순서다. 마지막 칸은 그 투자의 성공으로 추가피해가 최소값을 처음 넘겨 바로 그때 열린 전투다. "
           "같은 때 여러 투자가 성공했으면 차례로 더해 최소값을 넘긴 하나에만 세고, 보급 장비를 받은 것만으로 열린 전투는 세지 않는다.", ""] + [t for r, _k, title, rows in inv for t in [f"### 경로 {r} {title}", ""] + invest_table(rows)]
    # 교환을 처음 살 수 있던 때
    rows = []
    for grp, k in ((A, "N01"), (B, "M01")):
        for s in x.res(grp, k)["summary"]["steps"]["shop"]:
            if s["cur_name"] == "여정의 인장":
                rows.append(["A" if grp == A else "B", s["name"], s["price"], f"{s['n']:,}", f"{g(s['play']['p50'])}분 · {g(s['day']['p50'])}일"])
    md += ["### 여정의 인장으로 처음 살 수 있게 된 때", "", "살 수 있었다는 뜻이고 기준안이 실제로 샀다는 뜻이 아니다.", ""] + table(["경로", "품목", "인장", "살 수 있던 사람", "처음 살 수 있던 때 P50"], rows, 2)
    # 표본 한 명
    for grp, k, title in ((A, "N01", "경로 A 통합안"), (B, "M01", "경로 B 무기 우선"), (B, "M03", "경로 B 입장 부족치 우선")):
        idx = x.cell(grp, k)["timeline"][0]["idx"]
        md += [f"## 한 사람의 투자 순서: {title}, 중앙(P50) 표본 {idx}번", "", "재현: `" + repro(x, grp, k, idx) + "`", ""] + person(x, grp, k, idx)
    ev, cnt, gap = evidence(x)
    md += ["## 규칙 근거", "", "발동은 경로 A 통합안과 경로 B 무기 우선 실행에서 그 규칙의 거래·판정이 실제로 일어난 것이다. 줄마다의 출처와 발동한 기록 줄 수는 `comparison.xlsx`의 「규칙근거」에 있다.", ""] + cnt + \
          ["### 확인하지 못한 것", ""] + gap
    md += ["## 실제로 플레이해 볼 구간", "", "길게 멈추거나 재료를 남기는 자리만 고른다. 재미를 판정하지 않는다.", ""]
    for grp, k in ((A, "N01"), (B, "M01")):
        seen = set()
        for c in x.res(grp, k)["candidates"]:
            if c["key"] not in seen:
                seen.add(c["key"])
                md.append(f"- 경로 {'A' if grp == A else 'B'} · {c['name']}({c['kind_name']}): 무투자 P50 {g(c['p50'])}분, P90 {g(c['p90'])}분, 시작 {g(c['at'])}분 무렵. {c['ask']}")
    return "\n".join(md).rstrip() + "\n", versions, d1 + d2 + d3 + d4, ev, inv


def repro(x, grp, cond, idx):
    m = x.meta(grp)
    return f"python tools/heroes51/sample.py {Path(m['source']['name']).name} {cond} {idx}"


def book(x, versions, data, ev, inv):
    """비교 결과 엑셀. 숫자 칸은 숫자로, 미도달·없음은 글자로 적는다."""
    H = "header"
    v = lambda t, k: "미도달" if t[k] is None else round(t[k], 1)                               # noqa: E731
    DAY = ["경과일 평균(달성자)", "경과일 P50", "경과일 P90"]
    dd = lambda r: [None if r["time"]["day"]["mean"] is None else round(r["time"]["day"]["mean"], 2), v(r["time"]["day"], "p50"), v(r["time"]["day"], "p90")]    # noqa: E731
    out = []

    def sheet(name, title, note, head, rows, widths):
        out.append(SheetSpec(name, [[(title, "title")], [(note, "note")], [], [(h, H) for h in head]] + rows, widths=widths, freeze=(5, 0)))
    rows = []
    for nm, plan, a, b, c in versions:
        for lab, r in (("48차", a), ("50차", b), ("51차 경로 A", c)):
            if r is not None:
                t = r["time"]["play"]
                rows.append([nm, plan, lab, r["n"], t["achieved"], r["by_plan"], None if t["mean"] is None else round(t["mean"], 1), "전체" if t["full"] else "달성자만", v(t, "p50"), v(t, "p90"), v(t, "p95"), *dd(r)])
    sheet("차수비교", "같은 목표를 48·50·51차에서 나란히(하루 120분, 같은 시드·표본 번호)", "단위: 누적 플레이 분. 원본의 규칙과 목표가 달라 우열을 뜻하지 않는다",
          ["목표", "목표 분", "차수", "표본", "달성", "기한 내 달성", "평균", "평균의 대상", "P50", "P90", "P95", *DAY], rows, {0: 34, 2: 16, 7: 14})
    rows = []
    for grp, key, name, ref, goal, r, d in data:
        t = r["time"]["play"]
        rows.append([grp, key, name, ref, goal, r["plan"], r["n"], t["achieved"], r["by_plan"], None if t["mean"] is None else round(t["mean"], 1), v(t, "p50"), v(t, "p90"), v(t, "p95"),
                     None if d is None or d["mean"] is None else round(d["mean"], 1), None if d is None else d["n"], None if d is None else d["fast"], None if d is None else d["slow"], *dd(r)])
    sheet("조건비교", "조건마다 부모안과 견주기(하루 120분)", "평균 차이 = 같은 표본 번호끼리 (이 조건 − 부모안)의 평균. 음수면 빨라진 것. 거래가 처음 갈라진 뒤에는 같은 운이 아니다",
          ["묶음", "조건", "내용", "부모안", "목표", "목표 분", "표본", "달성", "기한 내 달성", "달성자 평균", "P50", "P90", "P95", "평균 차이", "둘 다 이룬 표본", "빨라짐", "늦어짐", *DAY], rows, {0: 10, 1: 8, 2: 44, 3: 8, 4: 34})
    rows = []
    for grp in x.ids:
        m = x.meta(grp)
        for c, h, _o in m["cells"]:
            for r in x.rows(grp, c, h).values():
                t, s, k = r["time"]["play"], r["since"], r["gap"]
                rows.append([m["source"]["name"], c, h, r["no"], r["name"], r["cond"], r["plan"], r["n"], round(r["by_plan"] / r["n"], 4), t["achieved"], None if t["mean"] is None else round(t["mean"], 1),
                             v(t, "p50"), v(t, "p90"), v(t, "p95"), r["miss"], s["p50"], s["p90"], k["p50"], k["p90"], k["max"], reason(r) if r["stalled"] else None, *dd(r)])
    sheet("성장순서표", "모든 조건 × 하루 접속의 성장 순서표", "직전 목표 뒤 시간은 표본별로 뺀 값의 분위. 분위수끼리 빼지 않았다",
          ["원본", "조건", "하루 접속", "순서", "성장 목표", "성장 조건", "목표 분", "표본", "기한 내 달성률", "달성", "달성자 평균", "P50", "P90", "P95", "미달", "직전 뒤 P50", "직전 뒤 P90", "무투자 P50", "무투자 P90", "무투자 최대", "멈춘 까닭", *DAY],
          rows, {0: 30, 1: 7, 2: 12, 4: 34, 5: 30, 20: 34})
    rows = [[r, k, title, v["name"], v["n"], round(v["play"], 1), v["day"], round(v["tries"], 2), v["ok"], c, round(q_, 1), " · ".join(f"{a} {b}명" for a, b in v["open"]) if not i else None]
            for r, k, title, vs in inv for v in vs for i, (c, q_) in enumerate(v["cost"])]
    sheet("실제투자", "표본 전체에서 실제로 치른 투자(첫 시도 순서, 하루 120분)", "저장된 거래에서 직접 셌다. 한 줄 = 투자 하나 × 쓴 품목 하나. 마지막 칸은 그 투자로 최소 능력치를 넘겨 바로 열린 전투",
          ["경로", "조건", "내용", "투자", "시도한 사람", "첫 시도 P50 분", "첫 시도 P50 일", "평균 횟수", "성공한 사람", "쓴 품목", "1인 평균(전체 표본)", "연 전투"], rows, {2: 20, 3: 30, 9: 24, 10: 18, 11: 60})
    rows = [[v["key"], v["name"], v.get("route"), v.get("patch"), v.get("valid"), v.get("title"), v.get("value"), v.get("unit"), STATUS[v["status"]], v.get("why"), v.get("run_key"), v.get("test"),
             e.get("fired"), f.get("fired"), e.get("stage"), f.get("stage"), v.get("impact"), v.get("url")] for v, e, f in ((e or f, e, f) for e, f in ev)]
    sheet("규칙근거", "규칙마다 근거와 실제 발동", "발동 칸은 거래·판정 기록의 줄 수다(여러 품목이 오간 교환 한 번은 여러 줄). 빈칸이면 거래로 세지 않는 규칙이다(시험으로만 확인)",
          ["키", "규칙", "경로", "문서", "유효 기간", "표·문단", "근거값", "단위", "상태", "사유·필요한 것", "실행 키", "시험", "발동(A 통합안)", "발동(B 무기 우선)", "단계(A)", "단계(B)", "영향 범위", "출처"], rows,
          {0: 16, 1: 50, 4: 22, 5: 30, 9: 50, 10: 34, 11: 34, 16: 30, 17: 50})
    rows = [[grp, m["source"]["name"], c["key"], c["name"], c.get("parent"), c["desc"], ch["desc"], str(ch["before"])[:300], str(ch["after"])[:300], ch["cell"]]
            for grp in x.ids for m in [x.meta(grp)] for c in m["conds"] for ch in (c["changes"] or [{"desc": "-", "before": "", "after": "", "cell": c.get("cell")}])]
    sheet("조건이력", "조건마다 부모안과 바뀐 칸", "원본 엑셀의 칸 주소까지 적는다", ["묶음", "원본", "조건", "이름", "부모안", "설명", "바뀐 항목", "전", "후", "원본 칸"], rows, {1: 30, 3: 40, 5: 60, 6: 40, 7: 30, 8: 30, 9: 20})
    rows = [["전체 실행", "PYTHONPATH=. python tools/heroes51/run_all.py --data webdata --samples 1000 --workers 4"], ["독립 검산", "PYTHONPATH=. python tools/heroes51/audit.py --data webdata --samples 1000"],
            ["보고서", "PYTHONPATH=. python tools/heroes51/report.py --data webdata"]]
    for grp in ("a_plan", "b_all"):
        for c in x.meta(grp)["conds"]:
            for z in x.cell(grp, c["key"])["timeline"]:
                rows.append([f"{'A' if grp == 'a_plan' else 'B'} {c['key']} {z['name']}", "PYTHONPATH=. " + repro(x, grp, c["key"], z["idx"])])
    sheet("재현명령", "전체와 표본 한 명을 다시 실행하는 명령", "저장소 폴더에서 실행한다", ["대상", "명령"], rows, {0: 40, 1: 110})
    return write_book(out, title="51차 성장 경제 비교 결과", created=saved_stamp(x.meta("b_time")["finished"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, help="표본·결과를 저장할 폴더(커밋하지 않는다)")
    ap.add_argument("--samples", type=int, default=TR.MAIN)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--xlsx", default=str(BOOK))
    a = ap.parse_args(argv)
    if a.samples != TR.MAIN and (a.out == str(OUT) or a.xlsx == str(BOOK)):
        ap.error("표본 수를 줄인 실행은 --out과 --xlsx로 다른 파일에 씁니다")
    app = App(Path(a.data), workers=a.workers)
    app.tempo.workers = max(1, a.workers)
    x = Runs(app, a.samples)
    text, *parts = render(x)
    for p, b in ((a.out, text.encode("utf-8")), (a.xlsx, book(x, *parts))):
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        Path(p).write_bytes(b)
        print("→", p, len(b))


if __name__ == "__main__":
    main()
