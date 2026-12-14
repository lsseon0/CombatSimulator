"""재화 시계열: 엔진의 실제 거래 기록(ledger_in / ledger_out)에서 시간 구간별 잔고·유입·지출을 집계한다.

- 가로축 두 가지: 누적 플레이 분(abs)과, 회차를 고르면 그 회차 진입 후 경과 분(cyc).
- 구간 k = (k·step, (k+1)·step]. 잔고는 구간 끝 시점(관측이 그 안에서 끝났으면 관측 끝) 값.
- 관측 인원(nobs): 그 구간 끝 시각까지 관측한 표본 수(재화 관리표의 「그 시각까지 플레이한 사람」과 같은 분모).
  0이면 「관측 종료」.
- 거래 인원(txn): 그 구간에 이 재화의 유입·지출이 있었던 표본 수. 관측 중인데 0이면 「거래 없음」(잔고는 유효).
- 팩에 없는 재화는 시계열에 아예 없다(화면에서 「해당 없음」).

작업 프로세스마다 누적기(accumulate)를 만들고 합친다(merge). 표본별 시계열을 메모리에 쌓지 않는다.
누적기는 dict·list·int만 써서 프로세스 사이로 넘길 수 있다. 결과 문서에는 finalize()의 요약만 남긴다.
"""
from __future__ import annotations

import math
from collections import Counter

STEP = 5                # 누적 플레이 분 구간(5분: 150·175분 같은 기한이 구간 끝과 맞는다)
CYC_STEP = 5            # 회차 진입 후 경과 분 구간
CYC_HORIZON = 600       # 회차별 축 길이(분)
SCHEMA = 3              # 3: 구간 끝까지 관측한 사람만 셈(관리표와 같은 분모). 2: 5분 구간 + 누적 획득·소비. 1은 20분 구간뿐


EXCHANGE_SRC = "@exchange"


def ledger_rows(sim):
    """엔진이 실제로 처리한 순서의 원장 행 [(분, 종류, 재화, 수량, 출처·사용처, 회차 ID)].
    종류: in(활동·수령 지급) · xin(환전 유입) · out(성장 비용) · xout(환전 유출). 회차 ID는 엔진이 그 행을 만들 때의
    회차다(같은 시각에 회차가 바뀌어도 시각으로 추정하지 않는다). 검토 기록과 지도 시계열이 모두 이 함수를 쓴다."""
    if hasattr(sim, "_tag_ledger"):
        sim._tag_ledger()
        cin, cout = sim.ledger_cyc_in, sim.ledger_cyc_out
    else:
        cin = [1] * len(sim.ledger_in)
        cout = [1] * len(sim.ledger_out)
    ins = [(t, "xin" if src == EXCHANGE_SRC else "in", cur, q, src, cy)
           for (t, _s, src, cur, q), cy in zip(sim.ledger_in, cin)]
    outs = [(t, "xout" if iid == EXCHANGE_SRC else "out", cur, q, iid, cy)
            for (t, _s, iid, cur, q), cy in zip(sim.ledger_out, cout)]
    seq = getattr(sim, "_lseq", None)
    if seq is not None and len(seq) == len(ins) + len(outs):
        it = {0: iter(ins), 1: iter(outs)}
        return [next(it[k]) for k in seq], True
    # 처리 순서를 모르는 예전 엔진: 같은 시각은 지급 → 소비
    return sorted(ins + outs, key=lambda x: (x[0], x[1] in ("out", "xout"))), False


def balance_path(sim, cur):
    """거래 하나마다의 잔고 변화: [(분, 출처/사용처, 증감, 잔고)…]. 같은 시각이면 유입 → 지출 순(엔진 처리 순서)."""
    ev = [(t, 0, i, src, q) for i, (t, _s, src, c, q) in enumerate(sim.ledger_in) if c == cur]
    ev += [(t, 1, i, iid, -q) for i, (t, _s, iid, c, q) in enumerate(sim.ledger_out) if c == cur]
    ev.sort()
    bal = sim.opening.get(cur, 0)
    out = []
    for t, _k, _i, who, d in ev:
        bal += d
        out.append((t, who, d, bal))
    return out


def _empty_cur(nb):
    return {"bal": [dict() for _ in range(nb)], "in": [0] * nb, "out": [0] * nb, "nobs": [0] * nb, "txn": [0] * nb,
            "cin": [0] * nb, "cout": [0] * nb, "src": {}, "snk": {}, "starts": 0, "src_tail": {}, "snk_tail": {}}


def _add_axis(acc_cur, events, opening, origin, step, nb, end, cycle=None):
    """한 표본·한 재화·한 축(origin 기준)의 구간 값을 누적기에 더한다. events = [(분, ±수량, 출처, 회차 ID)] 처리 순서.
    회차 축(cycle)이면 그 회차보다 앞선 회차 ID의 거래를 기초 잔고로 넘긴다(같은 시각의 회차 전환도 ID로 가른다)."""
    bal = opening
    j = 0
    n = len(events)
    cin = cout = 0                                       # 이 사람의 축 원점 이후 누적 획득·소비
    while cycle is not None and j < n and (events[j][3] or 1) < cycle:
        bal += events[j][1]
        j += 1
    acc_cur["starts"] = acc_cur.get("starts", 0) + 1
    for k in range(nb):
        hi = origin + (k + 1) * step
        if hi > end + 1e-6:                              # 구간 끝까지 관측하지 못했다: 이 구간부터는 세지 않는다
            break                                        # (재화 관리표와 같은 분모: 그 시각까지 플레이한 사람만)
        had = False
        while j < n and events[j][0] <= hi:
            t, d, who, _cy = events[j]
            bal += d
            if d > 0:
                acc_cur["in"][k] += d
                acc_cur["src"].setdefault(who, Counter())[k] += d
                cin += d
            else:
                acc_cur["out"][k] -= d
                acc_cur["snk"].setdefault(who, Counter())[k] -= d
                cout -= d
            had = True
            j += 1
        acc_cur["nobs"][k] += 1
        acc_cur["cin"][k] += cin
        acc_cur["cout"][k] += cout
        if had:
            acc_cur["txn"][k] += 1
        b = acc_cur["bal"][k]
        b[bal] = b.get(bal, 0) + 1
    # 끝까지 관측하지 못한 마지막 구간의 거래: 시점 값에는 넣지 않고(분모가 다름) 관측 전체 합계에만 넣는다
    while j < n and events[j][0] <= min(end, origin + nb * step) + 1e-6:
        _t, d, who, _cy = events[j]
        key = "src_tail" if d > 0 else "snk_tail"
        acc_cur.setdefault(key, {})
        acc_cur[key][who] = acc_cur[key].get(who, 0) + abs(d)
        j += 1


def new_acc(horizon, step=STEP):
    return {"schema": SCHEMA, "step": step, "nb": max(1, math.ceil(horizon / step)), "horizon": horizon, "n": 0,
            "end": Counter(), "abs": {}, "cyc_step": CYC_STEP, "cyc_nb": math.ceil(CYC_HORIZON / CYC_STEP), "cyc": {}}


def add_run(acc, sim):
    """표본 하나(실행이 끝난 sim)를 누적기에 더한다."""
    end = sim.play
    acc["n"] += 1
    acc["end"][int(end // acc["step"])] += 1
    per = {}
    rows, _ordered = ledger_rows(sim)
    for t, k, cur, q, who, cy in rows:
        per.setdefault(cur, []).append((t, q if k in ("in", "xin") else -q, who, cy))
    curs = set(sim.pack["currencies"])
    for cur in curs:
        ev = per.get(cur, [])
        op = sim.opening.get(cur, 0)
        a = acc["abs"].setdefault(cur, _empty_cur(acc["nb"]))
        _add_axis(a, ev, op, 0.0, acc["step"], acc["nb"], max(end, 1e-9))
        starts = getattr(sim, "cycle_starts", None) or {}
        for c, s in starts.items():
            if s is None or s > end:
                continue
            cy = acc["cyc"].setdefault(str(c), {"entrants": Counter(), "cur": {}})
            cy["entrants"][cur] += 1
            ca = cy["cur"].setdefault(cur, _empty_cur(acc["cyc_nb"]))
            _add_axis(ca, ev, op, float(s), acc["cyc_step"], acc["cyc_nb"], end, cycle=int(c))


def _merge_cur(a, b):
    for key in ("cin", "cout"):
        a.setdefault(key, [0] * len(a["in"]))
    for k in range(len(a["in"])):
        a["cin"][k] += b.get("cin", [0] * len(a["in"]))[k]
        a["cout"][k] += b.get("cout", [0] * len(a["in"]))[k]
        a["in"][k] += b["in"][k]
        a["out"][k] += b["out"][k]
        a["nobs"][k] += b["nobs"][k]
        a["txn"][k] += b["txn"][k]
        for v, c in b["bal"][k].items():
            a["bal"][k][v] = a["bal"][k].get(v, 0) + c
    for key in ("src", "snk"):
        for who, cnt in b[key].items():
            a[key].setdefault(who, Counter()).update(cnt)
    a["starts"] = a.get("starts", 0) + b.get("starts", 0)
    for key in ("src_tail", "snk_tail"):
        for who, v in (b.get(key) or {}).items():
            a.setdefault(key, {})[who] = a.setdefault(key, {}).get(who, 0) + v


def merge(accs):
    accs = [a for a in accs if a]
    if not accs:
        return None
    out = accs[0]
    for b in accs[1:]:
        out["n"] += b["n"]
        out["end"].update(b["end"])
        for cur, bc in b["abs"].items():
            if cur in out["abs"]:
                _merge_cur(out["abs"][cur], bc)
            else:
                out["abs"][cur] = bc
        for c, bcy in b["cyc"].items():
            cy = out["cyc"].setdefault(c, {"entrants": Counter(), "cur": {}})
            cy["entrants"].update(bcy["entrants"])
            for cur, bc in bcy["cur"].items():
                if cur in cy["cur"]:
                    _merge_cur(cy["cur"][cur], bc)
                else:
                    cy["cur"][cur] = bc
    return out


def _pct(counter, q, n):
    """정수 잔고 분포에서 하위 q 분위수(가장 가까운 순위)."""
    if not n:
        return None
    rank = max(1, math.ceil(q * n))
    seen = 0
    for v in sorted(counter):
        seen += counter[v]
        if seen >= rank:
            return v
    return None


def _final_cur(a):
    nb = len(a["in"])
    last = max((k for k in range(nb) if a["nobs"][k]), default=-1) + 1
    out = {"nobs": a["nobs"][:last], "txn": a["txn"][:last], "p10": [], "p50": [], "p90": [], "mean": [],
           "in": [], "out": [], "cum_in": [], "cum_out": []}
    for k in range(last):
        n = a["nobs"][k]
        out["p10"].append(_pct(a["bal"][k], 0.10, n))
        out["p50"].append(_pct(a["bal"][k], 0.50, n))
        out["p90"].append(_pct(a["bal"][k], 0.90, n))
        out["mean"].append(round(sum(v * c for v, c in a["bal"][k].items()) / n, 4) if n else None)
        out["in"].append(round(a["in"][k] / n, 4) if n else None)          # 관측 중인 1인 평균
        out["out"].append(round(a["out"][k] / n, 4) if n else None)
        # 구간 끝 시점에 관측 중인 사람 각자의 누적 획득·소비 평균(구간 평균을 이어 더하지 않는다)
        out["cum_in"].append(round(a.get("cin", [0] * nb)[k] / n, 4) if n else None)
        out["cum_out"].append(round(a.get("cout", [0] * nb)[k] / n, 4) if n else None)
    out["src"] = {w: {str(k): round(v / a["nobs"][k], 4) for k, v in sorted(c.items()) if k < last and a["nobs"][k]}
                  for w, c in a["src"].items()}
    out["snk"] = {w: {str(k): round(v / a["nobs"][k], 4) for k, v in sorted(c.items()) if k < last and a["nobs"][k]}
                  for w, c in a["snk"].items()}
    # 관측 전체 합계(시작자 1인 평균): 마지막 미완료 구간의 거래까지 포함해 원장 합계와 맞는다
    den = max(1, a.get("starts") or (a["nobs"][0] if a["nobs"] else 0))
    tot = {}
    for key in ("src", "snk"):
        t = {w: sum(c.values()) for w, c in a[key].items()}
        for w, v in (a.get(key + "_tail") or {}).items():
            t[w] = t.get(w, 0) + v
        tot[key] = {w: round(v / den, 4) for w, v in t.items()}
    out["src_total"], out["snk_total"] = tot["src"], tot["snk"]
    out["active"] = bool(sum(a["in"]) or sum(a["out"]))
    out["held"] = _held(a)
    return out


def _held(a):
    """관측 중 누군가 이 재화를 갖고 있던 구간이 있는가(거래가 없어도 이월 재고가 있으면 남긴다)."""
    return any(v for b in a["bal"] for v in b if v)


def finalize(acc):
    """결과 문서에 남기는 요약. 표본 수 n, 관측 끝 분포(end: 구간 → 인원), 축별 재화 시계열."""
    if not acc:
        return None
    res = {"schema": SCHEMA, "n": acc["n"], "step": acc["step"], "horizon": acc["horizon"],
           "end": {str(k): v for k, v in sorted(acc["end"].items())},
           # 거래도 보유도 한 번 없는 재화만 뺀다(이월 재고만 있는 회차도 남긴다. 화면: 거래 없음 · 재고 있음 구분)
           "abs": {cur: _final_cur(a) for cur, a in acc["abs"].items() if sum(a["in"]) or sum(a["out"]) or _held(a)},
           "currencies": sorted(acc["abs"]),
           "cyc_step": acc["cyc_step"], "cyc": {}}
    for c, cy in sorted(acc["cyc"].items(), key=lambda x: int(x[0])):
        res["cyc"][c] = {"entrants": max(cy["entrants"].values()) if cy["entrants"] else 0,
                         "cur": {cur: _final_cur(a) for cur, a in cy["cur"].items()
                                 if sum(a["in"]) or sum(a["out"]) or _held(a)}}
    return res
