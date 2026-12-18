"""40차 J: 병목 조정 후보를 정책 안/밖으로 나눠 400명 선별 → 2,400명 확인.

    python tools/experiments40.py --out <커밋 밖 폴더> [--workers 3] [--cache 폴더] [--max 10] [--confirm 2]

순서(지시서 40차 §4 J):
  1) 기존안(확장판)·기존 조정안(조수 매듭 1→2, N6 이탈)을 같은 조건으로 400명·2,400명 실행(후보 선정과 무관하게 완료).
  2) 기존안 400명에서 G0를 놓친 표본의 부족 품목과 그 품목의 지급처·소비처를 찾는다.
  3) 엑셀 한 칸씩 바꾼 후보를 만든다: 지급처 수량 +1(공급), 선택 성장 비용 −1(소비). 바꾼 원본을 다시 컴파일해
     지급 행 정책 판정(reward_policy)으로 「정책 안」/「정책 이탈(계획 키)」을 나눈다(비용 행은 지급 정책 대상 아님).
  4) 모든 후보 400명 선별 → 검토선 세 개를 가장 많이 충족하고 G0가 높은 정책 안·정책 이탈 후보를 각각 2,400명으로 확인.
검토선(엑셀 검토선 표): G0 150분 달성률 ≥ 90% · 선택 지연 P90 ≤ 15분 · R08 중앙값 악화 ≤ 10분.
판정값은 표본 기록(goals)에서 이 도구가 직접 센다(제품 review_lines는 교차 확인으로만 함께 적는다).
아무 안도 세 검토선을 통과하지 못하면 결론은 「채택 보류」다. 기준·정책은 바꾸지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from growthsim import reward_policy as RP  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from xledit import Book  # noqa: E402

BASE = W.WB_DIR / "last_light_expansion_39.xlsx"
ADJ = W.WB_DIR / "last_light_expansion_39_adjusted.xlsx"
FULL = {"cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101, 4102, 4103], "n": 100}
STD = {"cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101], "n": 50}


def nearest(vals, q):
    v = sorted(vals)
    if not v:
        return None
    return v[max(1, math.ceil(q * len(v))) - 1]


def lines(pack, recs):
    """검토선 세 개를 표본 기록에서 직접 센다."""
    rl = pack["policies"]["review_lines"]
    req, nxt = rl["required_goal"], rl["next_goal"]
    xs = [r["goals"][req] for _k, r in recs if r["goals"].get(req, {}).get("asg", True)
          and r["goals"][req].get("ent", True) and not r["goals"][req]["cen"]]
    ok = sum(1 for x in xs if x["ok"])
    by = {k: r for k, r in recs}
    diffs = []
    for (c, o, s, i), r in by.items():
        if o != "gear_first":
            continue
        q = by.get((c, "choice_first", s, i))
        if q is None or q.get("group") != r.get("group"):
            continue
        a, b = r["goals"].get(req), q["goals"].get(req)
        if not a or not b or not a.get("asg", True) or not b.get("asg", True) or a.get("cen") or b.get("cen"):
            continue
        if a.get("t") is not None and b.get("t") is not None:
            diffs.append(b["t"] - a["t"])
    cyc = pack["goals"][nxt].get("cycle")
    p50 = {}
    for o in ("gear_first", "choice_first"):
        ts = [(r["goals"][nxt]["tc"] if cyc else r["goals"][nxt]["t"]) for k, r in recs
              if k[1] == o and r["goals"].get(nxt, {}).get("ok")]
        p50[o] = nearest(ts, 0.5)
    worsen = None if None in p50.values() else p50["choice_first"] - p50["gear_first"]
    out = {"G0": {"ok": ok, "n": len(xs), "rate": ok / len(xs) if xs else None},
           "delay_p90": {"value": nearest(diffs, 0.9), "pairs": len(diffs)},
           "R08_worsen_p50": {"value": worsen, **p50}}
    out["pass"] = {"G0": out["G0"]["rate"] is not None and out["G0"]["rate"] >= rl["required_rate"],
                   "delay": out["delay_p90"]["value"] is not None and out["delay_p90"]["value"] <= rl["choice_delay_p90"],
                   "R08": worsen is not None and worsen <= rl["next_worsen_p50"]}
    out["passed"] = sum(out["pass"].values())
    return out


def detail(pack, recs):
    """순서·그룹별 G0, 부족 품목(미달 표본의 목표 시점 기준), 150분 재고."""
    req = pack["policies"]["review_lines"]["required_goal"]
    by = defaultdict(Counter)
    for (c, o, s, i), r in recs:
        g = r["goals"].get(req)
        if not g or not g.get("asg", True) or g.get("cen") or not g.get("ent", True):
            continue
        by[f"{r.get('group')}/{o}"]["n"] += 1
        by[f"{r.get('group')}/{o}"]["ok"] += 1 if g["ok"] else 0
    return {k: dict(v) for k, v in sorted(by.items())}


def stock_at(recs, t, items):
    out = {}
    for it in items:
        tot = 0.0
        for _k, r in recs:
            tot += sum(q for a, c, q in r["lin"] if c == it and a <= t) - sum(q for a, c, q in r["lout"] if c == it and a <= t)
        out[it] = round(tot / len(recs), 3) if recs else None
    return out


class Ctx:
    def __init__(self, cache, workers):
        self.cache, self.workers, self.runs = cache, workers, []

    def run(self, data, spec, label):
        r = W.compile_source(data)
        if r["errors"]:
            raise SystemExit(f"{label}: 원본 오류 {r['errors'][:2]}")
        job = W.Job(label, label, spec, len(W.expand_spec(spec)))
        t0 = time.time()
        W.run_job(job, r["pack"], r["pack_sha"], self.cache, self.workers)
        assert job.state == "done", job.error
        recs = W.records(self.cache, r["pack_sha"], spec)
        self.runs.append({"label": label, "samples": len(recs), "computed": job.done - job.cached, "reused": job.cached,
                          "seconds": round(time.time() - t0, 1), "pack_sha": r["pack_sha"],
                          "xlsx_sha256": hashlib.sha256(data).hexdigest()})
        print(label, len(recs), f"{time.time() - t0:.0f}s", flush=True)
        return r, recs


def short_items(pack, road, recs):
    """기존안에서 G0를 놓친 표본의 부족 품목(제품 집계의 원인 분해를 진단용으로 쓴다. 판정값 아님)."""
    agg = W.aggregate(pack, road, [(k, r) for k, r in recs if k[1] == "choice_first"])
    g = next(x for x in agg["goals"] if x["id"] == pack["policies"]["review_lines"]["required_goal"])
    return g.get("short_items") or {}, g.get("causes") or {}


def candidates(data, pack, recs, shorts, maxn):
    """엑셀 한 칸 후보. 공급: 부족 품목을 주는 지급 행 +1. 소비: 선택 성장(그룹 우선 투자)의 그 품목 비용 −1."""
    book = Book(data)
    played = Counter()
    for _k, r in recs:
        for c, n in (r.get("att") or {}).items():
            if n:
                played[c] += 1
    cands = []
    for it in list(shorts)[:3]:
        for row, v in book.rows("rewards"):
            if v.get("item") != it or v.get("source") not in ("활동", "content") or not v.get("qty"):
                continue
            src = v.get("source_key")
            if played.get(src, 0) < 0.1 * len(recs):
                continue                                  # 표본 10% 미만이 하는 곳은 공급 후보에서 뺀다
            cands.append({"kind": "공급 +1", "table": "rewards", "match": {"rule": v["rule"], "item": it},
                          "from": v["qty"], "to": v["qty"] + 1, "item": it, "where": src, "played": played.get(src, 0)})
        choice = sorted({i for g in pack["policies"]["groups"].values() for i in g.get("priority_first") or []})
        for row, v in book.rows("costs"):
            if v.get("item") == it and v.get("growth") in choice and (v.get("qty") or 0) > 1:
                cands.append({"kind": "선택 비용 −1", "table": "costs", "match": {"growth": v["growth"], "item": it},
                              "from": v["qty"], "to": v["qty"] - 1, "item": it, "where": v["growth"], "played": None})
    cands.sort(key=lambda c: (list(shorts).index(c["item"]), c["kind"], -(c["played"] or 0)))
    # 품목마다 공급 후보는 많이 하는 곳 4개까지(한 품목이 후보를 독차지하지 않게), 소비 후보는 모두
    out, per = [], Counter()
    for c in cands:
        if c["kind"].startswith("공급"):
            if per[c["item"]] >= 4:
                continue
            per[c["item"]] += 1
        out.append(c)
    return out[:maxn]


def apply(data, c):
    b = Book(data)
    b.update(c["table"], c["match"], **{"qty": c["to"]})
    b.update("info", {"field": "reason"}, value=f"40차 후보: {c['table']} {c['match']} {c['from']}→{c['to']}")
    return b.save()


def policy_of(data, rule=None, item=None):
    r = W.compile_source(data)
    ev = RP.evaluate(r.get("policy_check"), "2026-12-18")
    fs = [f for f in ev["findings"] if f["level"] in ("run", "confirm")]
    mine = [f for f in fs if rule is None or (f.get("rule") == rule and f.get("item") == item)]
    return {"unresolved": len(fs), "row": [{k: f.get(k) for k in ("code", "plan", "cell", "message")} for f in mine]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--cache")
    ap.add_argument("--max", type=int, default=10)
    ap.add_argument("--confirm", type=int, default=1, help="정책 안/밖 각각 2,400명으로 확인할 후보 수")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(W.Cache(a.cache or out / "cache"), a.workers)
    base, adj = BASE.read_bytes(), ADJ.read_bytes()
    res = {"engine": W.ENGINE, "settle": W.SETTLE, "mode": "prob", "std": STD, "full": FULL,
           "files": {"기존안": {"file": BASE.name, "sha256": hashlib.sha256(base).hexdigest()},
                     "기존 조정안": {"file": ADJ.name, "sha256": hashlib.sha256(adj).hexdigest()}}}
    # 1) 기존안·기존 조정안(후보 선정과 무관하게 완료)
    known = {}
    for name, data in (("기존안", base), ("기존 조정안", adj)):
        ent = {"policy": policy_of(data, "R/exp39_003/repeat", "tide_knot")}
        for tag, spec in (("400", STD), ("2400", FULL)):
            r, recs = ctx.run(data, spec, f"{name}-{tag}")
            ent[tag] = {"lines": lines(r["pack"], recs), "by_group_order": detail(r["pack"], recs),
                        "stock150": stock_at(recs, 150, ("ore", "hanner", "ap", "tide_knot")),
                        "review_lines_product": [{k: x.get(k) for k in ("key", "value", "verdict", "n")}
                                                 for x in W.review_lines(r["pack"], recs)]}
            if name == "기존안" and tag == "400":
                known["pack"], known["road"], known["recs"] = r["pack"], r["roadmap"], recs
        res[name] = ent
    # 2) 진단
    shorts, causes = short_items(known["pack"], known["road"], known["recs"])
    res["diagnosis"] = {"short_items_choice_first": shorts, "causes_choice_first": causes}
    # 3) 후보
    cands = candidates(base, known["pack"], known["recs"], shorts, a.max)
    for c in cands:
        data = apply(base, c)
        if c["table"] == "rewards":
            p = policy_of(data, c["match"]["rule"], c["match"]["item"])
            c["policy"] = "정책 이탈" if p["row"] else "정책 안"
            c["policy_detail"] = p
        else:
            c["policy"] = "정책 안(비용 행 · 지급 정책 대상 아님)"
            c["policy_detail"] = policy_of(data, "-", "-")
        r, recs = ctx.run(data, STD, f"후보 {c['table']} {c['where']} {c['item']} {c['from']}→{c['to']}")
        c["400"] = {"lines": lines(r["pack"], recs), "stock150": stock_at(recs, 150, ("ore", "hanner", "ap", "tide_knot"))}
        c["pack_sha"] = r["pack_sha"]
    # 4) 2,400명 확인: 정책 안·정책 이탈 각각 검토선 충족 수 → G0 순
    key = lambda c: (c["400"]["lines"]["passed"], c["400"]["lines"]["G0"]["rate"] or 0)
    chosen = []
    for grp in ("정책 안", "정책 이탈"):
        pool = sorted([c for c in cands if c["policy"].startswith(grp)], key=key, reverse=True)
        chosen += pool[:a.confirm]
    for c in chosen:
        r, recs = ctx.run(apply(base, c), FULL, f"확인 {c['where']} {c['item']} {c['from']}→{c['to']}")
        c["2400"] = {"lines": lines(r["pack"], recs), "by_group_order": detail(r["pack"], recs),
                     "stock150": stock_at(recs, 150, ("ore", "hanner", "ap", "tide_knot"))}
    res["candidates"] = cands
    passing = [c for c in chosen if c["2400"]["lines"]["passed"] == 3 and c["policy"].startswith("정책 안")]
    res["decision"] = {"result": "채택 후보 있음" if passing else "채택 보류",
                       "why": ("정책 안 후보가 2,400명에서 세 검토선을 모두 충족" if passing else
                               "정책 안 후보 중 2,400명에서 세 검토선을 모두 충족한 안이 없음(기준·정책은 바꾸지 않음)"),
                       "passing": [f"{c['table']} {c['match']} {c['from']}→{c['to']}" for c in passing]}
    res["runs"] = ctx.runs
    (out / "experiments40.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("->", out / "experiments40.json", res["decision"])


if __name__ == "__main__":
    main()
