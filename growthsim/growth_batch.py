"""성장 팩 배치: 연결 모드 교차 실험, 활동 기록 재생(지급표 비교), 집계.

성장 달성률 = 기한 내 필수 투자를 모두 마치고 목표 수치도 충족한 인원 / 목표에 배정된 전체 시작 인원.
보스 클리어율은 보조 지표로만 기록하고 판정에는 쓰지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import platform
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

from . import __version__
from .growth import NEG_EPS, GrowthSim, replay, stage_edges
from .meta import git_info, source_sha256
from .pack import variant_settings
from .stats import percentile

GROWTH_RESULT_SCHEMA = "growth/1"
STATUSES = ("achieved", "prereq_locked", "material_short", "withheld", "stat_short", "censored")
TIME_KEYS = ("unlock", "investable", "invested", "target_met", "achieved")


# ---------------------------------------------------------------- 실행

def run_one(pack, cohort, settings, seed, run_index):
    sim = GrowthSim(pack, cohort, settings, seed=seed, run_index=run_index).run()
    s = sim.summary()
    s["log"] = sim.log
    return s


def _chunk(args):
    pack, cohort, settings, seed, lo, hi, keep_log = args
    out = []
    for i in range(lo, hi):
        s = run_one(pack, cohort, settings, seed, i)
        if not keep_log:
            s.pop("log")
        out.append(s)
    return out


def run_cells(pack, cells, runs, workers=1, keep_log=False):
    """cells: [(키, 코호트, 설정, 시드)] → {키: [요약...]}. 결과는 워커 수와 무관하다."""
    step = max(1, min(250, runs))
    tasks, owners = [], []
    for key, cohort, settings, seed in cells:
        for lo in range(0, runs, step):
            tasks.append((pack, cohort, settings, seed, lo, min(runs, lo + step), keep_log))
            owners.append(key)
    out = defaultdict(list)
    if workers <= 1:
        parts = map(_chunk, tasks)
    else:
        ex = ProcessPoolExecutor(max_workers=workers)
        parts = ex.map(_chunk, tasks, chunksize=1)
    for key, part in zip(owners, parts):
        out[key].extend(part)
    if workers > 1:
        ex.shutdown()
    return dict(out)


# ---------------------------------------------------------------- 집계

def _dist(vals):
    vals = sorted(vals)
    return {"n": len(vals), "p50": percentile(vals, 0.5), "p90": percentile(vals, 0.9),
            "mean": (sum(vals) / len(vals)) if vals else None}


def _mean_counter(counters, n):
    tot = Counter()
    for c in counters:
        tot.update(c)
    return {k: v / n for k, v in sorted(tot.items())}


def aggregate_goal(pack, results, gid):
    g = pack["goals"][gid]
    d = g["deadline"]
    all_n = len(results)
    if g.get("group"):
        # 사전 배정 목표: 그 그룹에 배정된 표본만 분모(전체 배정 시작자). 다른 그룹 표본은 해당 없음.
        results = [r for r in results if r["goals"][gid].get("assigned", True)]
    n = len(results)
    rs = [r["goals"][gid] for r in results]
    status = Counter(x["status"] for x in rs)
    censored_reason = Counter(x["reason"] for x in rs if x["status"] == "censored")
    blocked = Counter(" + ".join(x["blocked_by"]) for x in rs if x["status"] == "prereq_locked")
    first_incomplete = Counter(x["first_incomplete"] for x in rs if x["status"] not in ("achieved",) and x["first_incomplete"])
    investable = sum(x["investable"] for x in rs)
    completed = sum(x["completed"] for x in rs)
    achieved = status["achieved"]
    times = {}
    minutes_unit = d["unit"] in ("play_minutes", "cycle_minutes")   # cycle_minutes: 회차 시작 기준 상대 분
    for k in TIME_KEYS:
        vals = [x["times"][k][0] for x in rs if x["times"][k] is not None
                and (x["times"][k][0] <= d["value"] + NEG_EPS if minutes_unit else x["times"][k][1] <= d["value"])]
        times[k] = {"rate": len(vals) / n if n else 0.0, **_dist(vals)}
    extra = {}
    if "cycle" in g:
        # 캠페인 회차 목표: 전체 시작 코호트 기준 달성률과 그 회차 실제 진입자 기준 달성률을 따로 둔다.
        ent = sum(1 for x in rs if x.get("entered"))
        extra = {"cycle": g["cycle"], "actor": rs[0].get("actor") if rs else g.get("actor"),
                 "entrants": ent, "entrant_rate": ent / n if n else 0.0,
                 "achievement_rate_entrants": achieved / ent if ent else None,
                 "purpose": g.get("purpose")}
    elif rs and "actor" in rs[0]:
        extra = {"actor": rs[0]["actor"], "purpose": g.get("purpose")}
    if rs and "build_ready" in rs[0]:
        # 빌드 목표: 빌드 준비(투자·습득)와 실용 빌드(준비 + 실제 장착)를 따로, 달성 뒤 장착 해제와
        # 기회가 기록된 표본의 필수 액션 실제 사용을 별도 지표로 둔다.
        ent = sum(1 for x in rs if x.get("entered", True))
        ready = sum(1 for x in rs if x["build_ready"])
        used_ev = [x for x in rs if x["status"] == "achieved" and x.get("used") is not None]
        extra.update({
            "build": rs[0]["build"],
            "build_ready": ready, "build_ready_rate": ready / n if n else 0.0,
            "build_ready_rate_entrants": ready / ent if ent else None,
            "practical": sum(1 for x in rs if x["practical"]),
            "ready_not_equipped": sum(1 for x in rs if x["build_ready"] and not x["practical"]),
            "equip_unmet": dict(Counter(e for x in rs if x["build_ready"] and not x["practical"]
                                        for e in x.get("equip_unmet", [])).most_common()),
            "unequipped_after": sum(1 for x in rs if x.get("unequipped_after")),
            "unequipped_after_rate": (sum(1 for x in rs if x.get("unequipped_after")) / achieved) if achieved else None,
            "used_evaluated": len(used_ev),
            "used_rate": (sum(1 for x in used_ev if x["used"]["all"]) / len(used_ev)) if used_ev else None,
            "build_ready_minutes": _dist([x["times"]["build_ready"][0] for x in rs if x["build_ready"]]),
        })
    if g.get("group"):
        extra.update({"group": g["group"], "assigned": n, "started": all_n,
                      "design_target": g.get("design_target")})
    if rs and "cause" in rs[0]:
        extra["cause"] = dict(Counter(x["cause"] for x in rs))
        extra["cause_short"] = {}
        for x in rs:
            for c, k in (x.get("cause_short") or {}).items():
                extra["cause_short"].setdefault(c, []).append(k)
        extra["cause_short"] = {c: {"n": len(v), **_dist(v)} for c, v in extra["cause_short"].items()}
        extra["cause_investment"] = dict(Counter(x["cause_investment"] for x in rs if x.get("cause_investment")))
    status_keys = STATUSES + tuple(sorted(s for s in status if s not in STATUSES))
    return {
        "goal": gid, "stage": g["stage"], "name": g["name"], "scope": g["scope"],
        "required_investments": g["required_investments"], "target": g["target"], "deadline": d,
        "population": n,
        "investable": investable, "investable_rate": investable / n if n else 0.0,
        "completed": completed, "invest_rate_among_investable": (completed / investable) if investable else None,
        "achieved": achieved, "achievement_rate": achieved / n if n else 0.0,
        "target_met_rate": sum(x["target_met"] for x in rs) / n if n else 0.0,
        "status": {s: status.get(s, 0) for s in status_keys},
        "censored_by_reason": dict(censored_reason),
        "prereq_blocked_by": dict(blocked.most_common()),
        "first_incomplete": dict(first_incomplete.most_common()),
        "times": times,
        **extra,
    }


def aggregate(pack, results, seeds_results=None):
    n = len(results)
    edges = stage_edges(pack)
    out = {"population": n, "goals": {gid: aggregate_goal(pack, results, gid) for gid in pack["goals"]}}
    out["stages"] = []
    for k, (gid, dl) in enumerate(edges):
        lo = edges[k - 1][1] if k else 0
        out["stages"].append({
            "goal": gid, "window": [lo, dl],
            "inflow": _mean_counter([r["inflow"][k] for r in results], n),
            "inflow_by_source": _mean_counter([r["inflow_by_source"][k] for r in results], n),
            "spend": _mean_counter([r["spend"][k] for r in results], n),
            "spend_by_investment": _mean_counter([r["spend_by_investment"][k] for r in results], n),
            "balance_at_deadline": _mean_counter([r["balance_at_deadline"][k] for r in results], n),
        })
    if seeds_results:
        def _rate(rr, gid):
            rr = [r for r in rr if r["goals"][gid].get("assigned", True)]
            return sum(r["goals"][gid]["achieved"] for r in rr) / len(rr) if rr else None
        out["by_seed"] = {str(s): {gid: _rate(rr, gid) for gid in pack["goals"]} for s, rr in seeds_results.items()}
        # 회차 목표: 시드별 그 회차 진입자 기준 달성률(시드 편차는 관측 중단 범위와 따로 본다)
        cyc = [gid for gid, g in pack["goals"].items() if "cycle" in g]
        if cyc:
            out["by_seed_entrants"] = {
                str(s): {gid: (sum(r["goals"][gid]["achieved"] for r in rr if r["goals"][gid].get("entered"))
                               / max(1, sum(1 for r in rr if r["goals"][gid].get("entered"))))
                         if any(r["goals"][gid].get("entered") for r in rr) else None for gid in cyc}
                for s, rr in seeds_results.items()}
    # 보조 지표: 콘텐츠 첫 성공(보스 포함). 성장 달성·보상안 판정에는 쓰지 않는다.
    aux = {}
    for c, cdef in pack["contents"].items():
        row = {"kind": cdef.get("kind"), "name": cdef["name"]}
        for gid, dl in edges:
            row[f"by_{gid}"] = sum(1 for r in results if c in r["first_clear"] and r["first_clear"][c] <= dl + NEG_EPS) / n
        row["first_clear"] = _dist([r["first_clear"][c] for r in results if c in r["first_clear"]])
        aux[c] = row
    out["auxiliary_first_clear"] = aux
    tot_min = sum(r["play"] for r in results) or 1
    out["contents"] = {c: {"attempts_mean": sum(r["contents"][c]["attempts"] for r in results) / n,
                           "success_mean": sum(r["contents"][c]["successes"] for r in results) / n,
                           "time_share": sum(r["contents"][c]["minutes"] for r in results) / tot_min,
                           # 1인 평균 소요 시간(실패 시도 포함)과 그중 실패 시간
                           "minutes_mean": sum(r["contents"][c]["minutes"] for r in results) / n,
                           "fail_minutes_mean": sum(r["contents"][c].get("fail_minutes", 0.0) for r in results) / n}
                       for c in pack["contents"]}
    out["claims"] = {cid: {"rate": sum(1 for r in results if cid in r["claims"]) / n,
                           "minutes": _dist([r["claims"][cid] for r in results if cid in r["claims"]])}
                     for cid in pack.get("claims", {})}
    out["investments"] = {}
    for iid in pack["investments"]:
        row = {}
        for k in ("prereq_met", "investable", "invested"):
            vals = [r["investments"][iid][k][0] for r in results if r["investments"][iid][k] is not None]
            row[k] = {"rate_ever": len(vals) / n, **_dist(vals)}
        out["investments"][iid] = row
    if results and "records" in results[0]:
        out["records"] = aggregate_records(pack, results)
    if results and "campaign" in results[0]:
        from .campaign_report import aggregate_campaign
        out["campaign"] = aggregate_campaign(pack, results)
    if results and "expedition" in results[0]:
        from .expedition import aggregate_expedition
        out["expedition"] = aggregate_expedition(pack, results)
    out["choice_reasons_mean"] = _mean_counter([Counter(r["choice_reasons"]) for r in results], n)
    out["observation"] = {"play": _dist([r["play"] for r in results]), "sessions": _dist([r["sessions"] for r in results]),
                          "unfinished": sum(1 for r in results if not r["finished"])}
    return out


def aggregate_records(pack, results):
    """growth-pack/2 기록: 콘텐츠 해금, 아이템·재화 첫 획득, 장비 획득·장착, 레벨, 확률 강화, 주기 상한, 수령 횟수."""
    n = len(results)

    def times(key, ids):
        out = {}
        for i in ids:
            vals = [r["records"][key][i] for r in results if i in r["records"][key]]
            out[i] = {"rate_ever": len(vals) / n if n else 0.0, **_dist(vals)}
        return out
    rec = {
        "unlocks": times("unlocks", pack["contents"]),
        "items": times("items", pack.get("items", {})),
        "first_currency": times("first_currency", pack["currencies"]),
        "gear": times("gear", pack.get("gear", {})),
        "equips": times("equips", pack.get("gear", {})),
        "levels": times("levels", sorted({k for r in results for k in r["records"]["levels"]}, key=int)),
        "capped_mean": _mean_counter([Counter(r["records"]["capped"]) for r in results], n),
        "claims_n_mean": _mean_counter([Counter(r["records"]["claims_n"]) for r in results], n),
        "switches_mean": sum(r["records"]["switches"] for r in results) / n if n else 0.0,
    }
    enh = {}
    for iid in pack["investments"]:
        rows = [r["records"]["enhance"][iid] for r in results if iid in r["records"]["enhance"]]
        if rows:
            att = sum(x["attempts"] for x in rows)
            enh[iid] = {"runs": len(rows), "attempts_mean": att / len(rows),
                        "fail_rate": sum(x["fails"] for x in rows) / att if att else 0.0,
                        "boosted_mean": sum(x.get("boosted", 0) for x in rows) / len(rows),
                        "attempts": _dist([x["attempts"] for x in rows])}
    rec["enhance"] = enh
    return rec


# ---------------------------------------------------------------- 연결 모드 교차 실험

def linked_variants(pack, inflow=None, priority=None, timing=None):
    ex = pack["experiments"]["linked"]
    inflow = inflow or list(ex["inflow"])
    priority = priority or ex["priority"]
    timing = timing or ex["timing"]
    out = []
    for f in inflow:
        fd = ex["inflow"][f]
        for p in priority:
            for t in timing:
                key = f"{f}|{p}|{t}"
                out.append((key, {"inflow": f, "inflow_label": fd.get("label", f), "priority": p, "timing": t,
                                  "settings": variant_settings(pack, plan=fd["plan"], priority=p, timing=t,
                                                               claims=fd.get("claims", True))}))
    return out


def run_linked(pack, runs=None, seeds=None, cohorts=None, workers=1, inflow=None, priority=None, timing=None):
    ex = pack["experiments"]["linked"]
    runs = runs or ex["runs"]
    seeds = seeds or ex["seeds"]
    cohorts = cohorts or ex["cohorts"]
    variants = linked_variants(pack, inflow, priority, timing)
    cells = [((vk, co, sd), co, v["settings"], sd) for vk, v in variants for co in cohorts for sd in seeds]
    raw = run_cells(pack, cells, runs, workers)
    rows = []
    for vk, v in variants:
        for co in cohorts:
            per_seed = {sd: raw[(vk, co, sd)] for sd in seeds}
            allr = [r for sd in seeds for r in per_seed[sd]]
            rows.append({"variant": vk, **{k: v[k] for k in ("inflow", "inflow_label", "priority", "timing")},
                         "settings": v["settings"], "cohort": co, "cohort_label": pack["cohorts"][co]["label"],
                         **aggregate(pack, allr, per_seed)})
    return {"mode": "linked", "runs_per_seed": runs, "seeds": seeds, "cohorts": cohorts,
            "variants": [vk for vk, _ in variants], "rows": rows}


# ---------------------------------------------------------------- 재생(지급표 비교)

def _payout(sim, edges, checkpoint):
    tot = {}
    for gid, d in edges:
        c = Counter()
        for t, _s, _src, cur, q in sim.ledger_in:
            if t <= d + NEG_EPS:
                c[cur] += q
        tot[gid] = dict(c)
    by_src = Counter()
    for _t, _s, src, cur, q in sim.ledger_in:
        by_src[f"{src}:{cur}"] += q
    marks = {}
    if checkpoint:
        cc, cur = checkpoint["content"], checkpoint["currency"]
        k, running = 0, 0
        for e in sim.events:
            for rw in e.get("rewards", []) + e.get("claims", []):
                running += rw["grant"].get(cur, 0)
            if e["type"] == "attempt" and e["content"] == cc and e["success"]:
                k += 1
                if k in checkpoint["counts"]:
                    marks[k] = running
    return tot, dict(by_src), marks


def _touches(pack, source, cur):
    """규칙·수령 정의가 이 재화를 다루는지(0개 지급도 표에 남기기 위해)."""
    d = pack["reward_rules"].get(source) or pack.get("claims", {}).get(source) or {}
    gs = [d.get("grant", {})] + d.get("sequence", []) + [d.get("then", {})]
    return any(cur in g for g in gs)


def reference_table(pack, plans=None, cohort="novice_50"):
    ex = pack["experiments"]["replay"]
    plans = plans or ex["plans"]
    log = [(a["content"], a["success"], None) for a in ex["reference_log"]]
    cur = ex.get("checkpoint", {}).get("currency", "emblem")
    sims = {p: replay(pack, log, p, claims=ex["source"].get("claims", True), cohort=cohort) for p in plans}
    rows = []
    cum = Counter()
    for i, (content, ok, _s) in enumerate(log):
        row = {"n": i + 1, "content": content, "success": ok, "plans": {}}
        for p, sim in sims.items():
            e = sim.events[i]
            got = sum(rw["grant"].get(cur, 0) for rw in e["rewards"] + e["claims"])
            cum[p] += got
            row["plans"][p] = {"gain": got, "total": cum[p],
                               "rules": [rw["id"] for rw in e["rewards"] + e["claims"] if _touches(pack, rw["id"], cur)]}
        rows.append(row)
    return {"currency": cur, "rows": rows,
            "by_source": {p: _payout(sim, stage_edges(pack), None)[1] for p, sim in sims.items()}}


def run_replay(pack, runs=None, seeds=None, cohorts=None, workers=1):
    ex = pack["experiments"]["replay"]
    lk = pack["experiments"]["linked"]
    runs = runs or lk["runs"]
    seeds = seeds or lk["seeds"]
    cohorts = cohorts or lk["cohorts"]
    src = ex["source"]
    settings = variant_settings(pack, plan=src["plan"], priority=src["priority"], timing=src["timing"],
                                claims=src.get("claims", True))
    cells = [((co, sd), co, settings, sd) for co in cohorts for sd in seeds]
    raw = run_cells(pack, cells, runs, workers, keep_log=True)
    edges = stage_edges(pack)
    cp = ex.get("checkpoint")
    out = {"mode": "replay", "source": src, "runs_per_seed": runs, "seeds": seeds, "plans": ex["plans"],
           "checkpoint": cp, "reference": reference_table(pack), "cohorts": {}}
    for co in cohorts:
        logs = [r["log"] for sd in seeds for r in raw[(co, sd)]]
        n = len(logs)
        per_plan = {}
        marks_all = {}
        for p in ex["plans"]:
            tots, srcs, marks = [], [], []
            for log in logs:
                sim = replay(pack, log, p, claims=src.get("claims", True), cohort=co)
                t, s, m = _payout(sim, edges, cp)
                tots.append(t)
                srcs.append(Counter(s))
                marks.append(m)
            marks_all[p] = marks
            per_plan[p] = {
                "totals_at_deadline": {gid: _mean_counter([Counter(t[gid]) for t in tots], n) for gid, _ in edges},
                "by_source_mean": _mean_counter(srcs, n),
                "checkpoint_mean": {k: _dist([m[k] for m in marks if k in m]) for k in (cp["counts"] if cp else [])},
            }
        base = ex["plans"][0]
        equal = {}
        if cp:
            for p in ex["plans"]:
                equal[p] = {}
                for k in cp["counts"]:
                    pairs = [(a[k], b[k]) for a, b in zip(marks_all[base], marks_all[p]) if k in a and k in b]
                    equal[p][k] = {"n": len(pairs), "equal_share": (sum(a == b for a, b in pairs) / len(pairs)) if pairs else None,
                                   "mean_diff": (sum(b - a for a, b in pairs) / len(pairs)) if pairs else None}
        out["cohorts"][co] = {"label": pack["cohorts"][co]["label"], "logs": n, "plans": per_plan,
                              "vs_base_at_checkpoint": equal}
    return out


# ---------------------------------------------------------------- 메타데이터

def pack_sha256(pack):
    return hashlib.sha256(json.dumps(pack, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build_growth_metadata(command, argv, pack, pack_path, overlays, sets, seeds):
    return {
        "result_schema_version": GROWTH_RESULT_SCHEMA,
        "command": command, "argv": list(argv), "seeds": seeds,
        "code": {"package_version": __version__, "source_sha256": source_sha256(), **git_info(),
                 "python": platform.python_version()},
        "pack": {"id": pack["pack"]["id"], "version": pack["pack"]["version"], "schema": pack["pack"]["schema"],
                 "path": str(pack_path) if pack_path else "packs/frontier_v1.json",
                 "overlays": list(overlays or []), "user_overrides": list(sets or []),
                 "sha256": pack_sha256(pack), "snapshot": pack},
        "notice": pack["pack"]["data_notice"],
        "judgement_metric": "성장 달성률(기한 내 필수 투자 + 목표 수치 충족 / 배정 전체). 보스 클리어율은 보조 지표.",
    }
