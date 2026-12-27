"""검증 시나리오 D: 같은 시드·같은 표본 번호로 C · A · K3 · A-액션을 자동 플레이로 다시 실행하고 검토 기준으로 비교한다.

실행:  python -m growthsim.review_scenario --json results/last_light_review_d.json --pairs results/last_light_review_d_pairs.csv
기본 게임 데이터(packs/last_light.json)는 바꾸지 않는다. 후보는 packs/overlays/last_light/*.json 오버레이다.
결과 숫자를 기대값에 맞추지 않는다. 표본별 원기록(records)은 저장하지 않고 요약과 짝 비교만 남긴다.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import time
from pathlib import Path

from . import review as rv
from .growth_batch import pack_sha256
from .growth_compare import ROOT, build_packs, load_spec, run_compare
from .meta import git_info

SPEC = ROOT / "packs" / "compare" / "last_light_review.json"
CRITERIA = ROOT / "packs" / "review" / "last_light.json"


def _crit(cid):
    return next(c for c in json.loads(CRITERIA.read_text(encoding="utf-8"))["criteria"] if c["id"] == cid)


def _metrics(res):
    return {m["key"]: {k: m.get(k) for k in ("value", "lo", "hi", "n", "achieved", "verdict", "verdict_label", "causes",
                                            "short_currencies", "buckets", "times", "p10", "p90", "same")}
            for m in res["metrics"]}


def summarize(recs, pack, crit, goals_cell, actors):
    out = {"criteria": _metrics(rv.evaluate(crit, recs, pack))}
    out["by_character"] = {}
    for a in actors:
        c = copy.deepcopy(crit)
        c.setdefault("population", {})["characters"] = [a]
        out["by_character"][a] = _metrics(rv.evaluate(c, recs, pack))
    w = rv.wallet(recs, pack, 150, crit=rv.validate(crit, pack), event="mastered")
    al = next(r for r in w["rows"] if r["currency"] == "alloy_chip")
    out["alloy_150"] = {k: al[k] for k in ("earned", "spent", "balance", "zero", "short")} | {"observed": w["observed"]}
    # 회차 2 진입 시점의 합금 이월량(다음 회차 영향)
    w2 = rv.wallet(recs, pack, 0, clock="cycle_minutes", cycle=2)
    a2 = next(r for r in w2["rows"] if r["currency"] == "alloy_chip")
    out["alloy_cycle2_entry"] = {"opening": a2["opening"], "observed": w2["observed"]}
    groups = (pack.get("policies") or {}).get("groups") or {}
    out["actions"] = {}
    for g in groups.values():
        a = g.get("evaluation_actor")
        mods = [i for i in g.get("priority_first") or [] if ((pack["investments"][i].get("mod") or {}).get("kind") == "variant")]
        alts = set(mods)
        for i in mods:
            grp = pack["investments"][i]["mod"].get("group")
            alts |= {x for x, inv in pack["investments"].items() if (inv.get("mod") or {}).get("group") == grp}
        goal = next((pack["goals"][x] for x in g.get("goals") or [] if x in pack["goals"]), None)
        dl = goal["deadline"]["value"] if goal else None
        clock = goal["deadline"]["unit"] if goal and goal["deadline"]["unit"] in ("play_minutes", "cycle_minutes") else "play_minutes"
        f = rv.action_funnel(recs, pack, a, sorted(alts), dl, clock, goal.get("cycle") if goal else None)
        out["actions"][a] = {k: f[k] for k in ("assigned", "stages", "post", "success_rate_assigned",
                                               "success_rate_opportunity", "equipped_by_mod", "time_p50")}
    out["goals"] = {g: {"achievement_rate": v["achievement_rate"], "achieved": v["achieved"], "population": v["population"]}
                    for g, v in goals_cell.items()}
    return out


def pairs(recs_by, pack_by, crit):
    """같은 시드·표본 번호의 사람별 첫 장비 제작·숙련 시각(후보별)."""
    rows = []
    keys = list(recs_by)
    ev = {k: rv._Eval(rv.validate(crit, pack_by[k]), [rv.Rec(r, pack_by[k]) for r in recs_by[k]], pack_by[k]) for k in keys}
    n = len(recs_by[keys[0]])
    for i in range(n):
        base = recs_by[keys[0]][i]
        row = {"seed": base["seed"], "run": base["run"], "main": base["main"]}
        for k in keys:
            R = ev[k].R[i]
            for e in ("crafted", "mastered"):
                t = ev[k].ev_time(R, e, 0.0)
                row[f"{k}_{e}"] = None if t is None else round(t, 1)
            a = row[f"{k}_crafted"]
            b = row[f"{k}_mastered"]
            row[f"{k}_gap"] = None if a is None or b is None else round(b - a, 1)
        rows.append(row)
    return rows


def run(runs=100, seeds=(4101, 4102, 4103), cohort="novice_25", cands=("C", "A", "K3", "A_ACT"), workers=4):
    spec = copy.deepcopy(load_spec(SPEC))
    spec["candidates"] = {k: spec["candidates"][k] for k in cands}
    spec["baseline"] = cands[0]
    t0 = time.time()
    out, *_ = run_compare(spec, runs=runs, seeds=list(seeds), cohorts=[cohort], modes=["linked"], workers=workers, records=True)
    secs = time.time() - t0
    packs = {k: v[1] for k, v in build_packs(spec).items()}
    crit = _crit("ex_first_gear")
    actors = sorted({r["main"] for r in out["records"]["linked"][f"{cands[0]}|{cohort}"]})
    res = {"format": "review-scenario/1", "label": "검증 D: C · A · K3 · A-액션(자동 플레이 재실행)",
           "notice": "가상 데이터. 같은 시드·같은 표본 번호(짝수 = 린, 홀수 = 로안)로 짝지어 비교. 기본 게임 데이터는 바꾸지 않음.",
           "mode": "자동 플레이 재실행", "cohort": cohort, "seeds": list(seeds), "runs_per_seed": runs,
           "settings": spec["settings"], "criteria": {"id": crit["id"], "revision": crit.get("revision"), "label": crit["label"]},
           "engine": git_info(), "seconds": round(secs, 1),
           "candidates": {k: {"label": spec["candidates"][k]["label"], "overlays": spec["candidates"][k].get("overlays", []),
                              "pack_sha256": pack_sha256(packs[k])} for k in cands},
           "results": {}}
    recs_by = {}
    for k in cands:
        recs = out["records"]["linked"][f"{k}|{cohort}"]
        recs_by[k] = recs
        res["results"][k] = summarize(recs, packs[k], crit, out["results"]["linked"][f"{k}|{cohort}"]["goals"], actors)
    return res, pairs(recs_by, packs, crit)


def main(argv=None):
    ap = argparse.ArgumentParser(description="검증 시나리오 D(C · A · K3 · A-액션)")
    ap.add_argument("--runs", type=int, default=100)
    ap.add_argument("--seeds", type=int, nargs="+", default=[4101, 4102, 4103])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--json", default="results/last_light_review_d.json")
    ap.add_argument("--pairs", default="results/last_light_review_d_pairs.csv")
    a = ap.parse_args(argv)
    res, rows = run(a.runs, a.seeds, workers=a.workers)
    Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(a.pairs, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for k, r in res["results"].items():
        m = r["criteria"]
        print(f"{k:6} 제작 {m['craft']['value']:.1%} 숙련 {m['mastery']['value']:.1%} 간격 {m['pace']['value']}분 "
              f"동시 {m['same']['value']:.1%} 합금 부족 {r['alloy_150']['short']}명")
    print(f"{res['seconds']}초")


if __name__ == "__main__":
    main()
