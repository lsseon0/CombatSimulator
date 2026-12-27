"""플레이어 성향별 비교: 같은 팩·코호트·시드·표본 번호로 성향(또는 부족분 규칙)만 바꿔 실행하고 성장·재화 지표를 모은다.

실력·접속 시간·캐릭터(표본 번호로 정해지는 사전 배정 그룹)·시드는 모든 조건에서 같다. 성향은 구매 순서·보호할 비용·
활동 선택 방식만 바꾼다(packs/player_styles.json). 보상·비용·확률은 바꾸지 않는다.

지표(조건 × 코호트 셀마다)
- 시간별 생산·실제 소비·보유(재화 시계열: timeseries 모듈)
- 재화별 첫 부족 시각(선행 조건을 갖춘 부족분 대상 항목의 비용이 모자란 첫 시각)
- 성장 항목별 구매율(목표 기한 안 / 관측 전체)
- 목표 달성률·달성 시간(분위수)과 미달 사유(지각·선행 조건·재료/재화 부족·관측 중단·미진입). 보스 도달률로 대신하지 않는다.
- 재화 부족으로 늦어진 성장 항목(선행 조건 충족 → 비용 충족까지 걸린 시간)
- 쓰이지 않은 재화·한 번도 하지 않은 활동
- 기술 습득 뒤 실제 사용(습득한 액션 중 사용 기록이 있는 비율)과 목표 연계 장착 후 활동 3번 안의 후속 행동 성공
- 회차별 기말 재고와 상한 초과(과잉 공급)
- 활동 선택 이유와 구매 보류 사유(추적)
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict

from . import categories, resources
from . import timeseries as ts
from .growth import GrowthSim
from .growth_batch import pack_sha256
from .pack import player_styles, variant_settings

FORMAT = "player-styles/1"


def _q(vals, q):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    k = min(len(vals) - 1, max(0, int(round(q * (len(vals) - 1)))))
    return round(vals[k], 1)


def _t(x):
    return x[0] if isinstance(x, (list, tuple)) else x


def run_cell(args):
    """한 조건·한 코호트·한 시드의 표본 묶음. 프로세스 사이로 넘길 수 있는 요약만 돌려준다."""
    pack, cohort, settings, seed, lo, hi, horizon = args
    acc = ts.new_acc(horizon)
    out = []
    for i in range(lo, hi):
        sim = GrowthSim(pack, cohort, settings, seed=seed, run_index=i, horizon_minutes=horizon).run()
        s = sim.summary()
        ts.add_run(acc, sim)
        camp = s.get("campaign") or {}
        out.append({
            "goals": {g: {k: r.get(k) for k in ("achieved", "status", "cause", "cause_investment", "cause_short",
                                                  "assigned", "entered", "times")} for g, r in s["goals"].items()},
            "investments": s["investments"], "items": (s.get("records") or {}).get("items", {}),
            "contents": {c: v["attempts"] for c, v in s["contents"].items()},
            "currency": {k: s["currency"][k] for k in ("inflow", "spend", "end") if k in s["currency"]}
            if isinstance(s["currency"], dict) else {},
            "first_short": s.get("first_short", {}), "holds": s.get("holds", {}),
            "reasons": s["choice_reasons"],
            "learned": {a: v["learned"] for a, v in (camp.get("actors") or {}).items()},
            "actions": camp.get("actions", {}),
            "by_cycle": {c: {"end": v.get("end", {}), "overflow": v.get("overflow", {})}
                         for c, v in (camp.get("currency_by_cycle") or {}).items()},
            "cycle_reached": camp.get("cycle_reached"),
            "post_equip": ((s.get("expedition") or {}).get("post_equip") or {}),
        })
    if out:
        out[0]["_ts"] = acc
    return out


def _pmap(fn, tasks, workers):
    if workers <= 1:
        return [fn(t) for t in tasks]
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, tasks, chunksize=1))


def aggregate(pack, runs, focus_goal, deadline):
    n = len(runs)
    inv = pack["investments"]
    out = {"n": n}
    # 목표
    goals = {}
    for gid, gd in pack["goals"].items():
        rs = [r["goals"][gid] for r in runs if r["goals"][gid].get("assigned", True) is not False]
        pop = len(rs)
        ach = [r for r in rs if r["achieved"]]
        times = [_t((r.get("times") or {}).get("achieved")) for r in ach]
        late = [r for r in rs if not r["achieved"] and _t((r.get("times") or {}).get("achieved")) is not None]
        goals[gid] = {"name": gd.get("name"), "deadline": gd["deadline"], "population": pop, "achieved": len(ach),
                      "rate": round(len(ach) / pop, 4) if pop else None,
                      "t_p25": _q(times, 0.25), "t_p50": _q(times, 0.5), "t_p75": _q(times, 0.75),
                      "late": len(late), "causes": dict(Counter(r.get("cause") or r.get("status") for r in rs if not r["achieved"]))}
    out["goals"] = goals
    # 목표 단계별(필수 성장과 그 아이템 선행 조건)을 기한 안에 마친 인원
    g = pack["goals"].get(focus_goal)
    if g:
        steps = []
        req = g["required_investments"]
        items = []
        for i in req:
            for c in inv[i].get("requires") or []:
                if c.get("type") == "item" and c["item"] not in items:
                    items.append(c["item"])
        for it in items:
            steps.append({"step": f"item:{it}", "label": f"{(pack.get('items') or {}).get(it, {}).get('name', it)} 보유",
                          "count": sum(1 for r in runs if (r["items"].get(it) is not None and r["items"][it] <= deadline))})
        for i in req:
            steps.append({"step": f"invest:{i}", "label": inv[i].get("name", i),
                          "count": sum(1 for r in runs if _t((r["investments"].get(i) or {}).get("invested")) is not None
                                       and _t(r["investments"][i]["invested"]) <= deadline)})
        out["focus_steps"] = {"goal": focus_goal, "deadline": deadline, "steps": steps}
    # 성장 항목별 구매율·부족으로 늦어진 시간
    purchase, delayed = {}, {}
    for iid in inv:
        got = [_t((r["investments"].get(iid) or {}).get("invested")) for r in runs]
        within = sum(1 for t in got if t is not None and t <= deadline)
        ever = sum(1 for t in got if t is not None)
        if ever:
            purchase[iid] = {"within": within, "ever": ever}
        ds = []
        for r in runs:
            tr = r["investments"].get(iid) or {}
            pm, iv = _t(tr.get("prereq_met")), _t(tr.get("investable"))
            if pm is not None and iv is not None and iv - pm > 1e-9:
                ds.append(iv - pm)
            elif pm is not None and iv is None and _t(tr.get("invested")) is None:
                ds.append(None)                     # 선행 조건은 갖췄지만 관측 끝까지 비용 부족
        if ds:
            known = [d for d in ds if d is not None]
            delayed[iid] = {"runs": len(ds), "never_affordable": sum(1 for d in ds if d is None),
                            "delay_p50": _q(known, 0.5), "delay_mean": round(statistics.mean(known), 1) if known else None}
    out["purchase"] = purchase
    out["delayed"] = dict(sorted(delayed.items(), key=lambda kv: -kv[1]["runs"]))
    out["purchase_by_group"] = dict(Counter(categories.use_group(i, inv[i]) for i, v in purchase.items() for _ in range(v["within"])))
    # 재화: 첫 부족 시각, 생산·소비 합계, 안 쓰인 재화
    curs = pack["currencies"]
    fs = {}
    for c in curs:
        ts_ = [r["first_short"].get(c) for r in runs if r["first_short"].get(c) is not None]
        if ts_:
            fs[c] = {"runs": len(ts_), "t_p50": _q(ts_, 0.5), "t_p25": _q(ts_, 0.25)}
    out["first_short"] = fs
    totals = {}
    for c in curs:
        inflow = [r["currency"].get("inflow", {}).get(c, 0) for r in runs]
        spend = [r["currency"].get("spend", {}).get(c, 0) for r in runs]
        end = [r["currency"].get("end", {}).get(c, 0) for r in runs]
        totals[c] = {"inflow": round(statistics.mean(inflow), 2) if inflow else 0,
                     "spend": round(statistics.mean(spend), 2) if spend else 0,
                     "end": round(statistics.mean(end), 2) if end else 0,
                     "kind": resources.kind_of(pack, c)}
    out["currency_totals"] = totals
    out["unused_currencies"] = [c for c, v in totals.items() if v["kind"] != "progress" and v["inflow"] > 0 and v["spend"] == 0]
    contents = {c: sum(1 for r in runs if r["contents"].get(c, 0) > 0) for c in pack["contents"]}
    out["content_runs"] = contents
    out["unused_contents"] = [c for c, k in contents.items() if k == 0]
    # 기술: 습득 뒤 사용
    learned_n, used_n = Counter(), Counter()
    for r in runs:
        used = set()
        for key, v in r["actions"].items():
            _cy, _role, a, x = key.split("|", 3)
            if v.get("used", 0) > 0:
                used.add((a, x))
        for a, xs in r["learned"].items():
            for x in xs:
                if pack["actions"].get(x, {}).get("initial"):
                    continue
                learned_n[(a, x)] += 1
                if (a, x) in used:
                    used_n[(a, x)] += 1
    out["skills"] = {"learned_runs": sum(learned_n.values()), "used_runs": sum(used_n.values()),
                     "by_action": {f"{a}|{x}": {"learned": learned_n[(a, x)], "used": used_n[(a, x)]}
                                   for (a, x) in sorted(learned_n, key=lambda k: -learned_n[k])}}
    pe = defaultdict(lambda: Counter())
    for r in runs:
        for key, obs in r["post_equip"].items():
            c = pe[key]
            c["equipped"] += 1
            if len(obs) >= 3:
                c["observed3"] += 1
            if any(o[0] > 0 for o in obs[:3]):
                c["opportunity"] += 1
            if any(o[1] > 0 for o in obs[:3]):
                c["success"] += 1
    out["post_equip"] = {k: dict(v) for k, v in pe.items()}
    # 회차별 재고(진입자 평균)와 상한 초과
    cyc = defaultdict(lambda: {"entrants": 0, "end": Counter(), "overflow": Counter()})
    for r in runs:
        for c, v in r["by_cycle"].items():
            cyc[c]["entrants"] += 1
            cyc[c]["end"].update(v["end"])
            cyc[c]["overflow"].update(v["overflow"])
    out["cycles"] = {c: {"entrants": v["entrants"], "end_mean": {k: round(x / v["entrants"], 2) for k, x in v["end"].items()},
                         "overflow_mean": {k: round(x / v["entrants"], 2) for k, x in v["overflow"].items()}}
                     for c, v in sorted(cyc.items(), key=lambda kv: int(kv[0]))}
    # 선택 이유·보류 사유
    reasons = Counter()
    for r in runs:
        reasons.update(r["reasons"])
    tot = sum(reasons.values()) or 1
    out["choice_reasons"] = {k: round(v / tot, 4) for k, v in reasons.most_common()}
    holds = Counter()
    for r in runs:
        for iid, d in r["holds"].items():
            for why in {w.split(":")[0] for w in d}:
                holds[(iid, why)] += 1
    out["holds"] = [{"investment": i, "name": inv[i].get("name", i), "reason": w, "runs": k}
                    for (i, w), k in holds.most_common(25)]
    return out


def _slim_series(series, curs, until):
    if not series:
        return None
    step = series["step"]
    nb = max(1, until // step)
    out = {"step": step, "n": series["n"], "cur": {}}
    for c in curs:
        a = series["abs"].get(c)
        if not a:
            continue
        out["cur"][c] = {k: a[k][:nb] for k in ("in", "out", "mean", "p50", "nobs")}
    return out


def run_styles(pack, styles=None, cohorts=None, seeds=(3101, 3102, 3103), runs=40, needs_rule="reachable",
               workers=1, focus_goal="G0", series_until=600, label=None, conditions=None):
    """성향 × 코호트 비교. conditions를 주면 성향 대신 [(키, 라벨, 팩, 설정 덮어쓰기)]로 비교한다(정책 수정 전후 등)."""
    defs = player_styles(pack)
    styles = list(styles or defs)
    cohorts = list(cohorts or pack["cohorts"])
    deadline = pack["goals"][focus_goal]["deadline"]["value"] if focus_goal in pack["goals"] else 150
    horizon = max(series_until, pack["observation"].get("min_minutes") or 0)
    conds = conditions or [(s, defs[s]["label"], pack, {"style": s, "needs_rule": needs_rule}) for s in styles]
    step = max(1, min(40, runs))
    tasks, owners = [], []
    for key, _lab, pk, over in conds:
        st = variant_settings(pk, style=over.get("style"), needs_rule=over.get("needs_rule"))
        for co in cohorts:
            for sd in seeds:
                for lo in range(0, runs, step):
                    tasks.append((pk, co, st, sd, lo, min(runs, lo + step), horizon))
                    owners.append((key, co))
    raw = defaultdict(list)
    for own, part in zip(owners, _pmap(run_cell, tasks, workers)):
        raw[own].extend(part)
    spend_curs = [c for c in pack["currencies"] if resources.kind_of(pack, c) != "progress"]
    cells = {}
    for key, lab, pk, over in conds:
        for co in cohorts:
            rs = raw[(key, co)]
            series = ts.finalize(ts.merge([r.pop("_ts") for r in rs if "_ts" in r]))
            agg = aggregate(pk, rs, focus_goal, deadline)
            agg["series"] = _slim_series(series, spend_curs, series_until)
            cells.setdefault(key, {})[co] = agg
    return {
        "format": FORMAT, "label": label or f"{pack['pack'].get('title', pack['pack']['id'])} · 플레이어 성향 비교",
        "pack": {"id": pack["pack"]["id"], "version": pack["pack"]["version"], "title": pack["pack"].get("title"),
                 "sha256": pack_sha256(pack), "data_notice": pack["pack"].get("data_notice")},
        "conditions": {"cohorts": cohorts, "cohort_labels": {c: pack["cohorts"][c].get("label", c) for c in cohorts},
                       "seeds": list(seeds), "runs_per_seed": runs, "needs_rule": needs_rule, "focus_goal": focus_goal,
                       "deadline": deadline, "series_until": series_until,
                       "note": "실력·접속 시간·캐릭터(표본 번호 짝수 = 첫 그룹, 홀수 = 둘째 그룹)·시드를 고정하고 조건만 바꿨다."},
        "keys": [k for k, *_ in conds],
        "labels": {k: lab for k, lab, *_ in conds},
        "help": {k: (defs.get(over.get("style") or "standard") or {}).get("help") for k, _l, _p, over in conds},
        "currency_names": {c: v.get("name", c) for c, v in pack["currencies"].items()},
        "currency_kinds": {c: resources.kind_of(pack, c) for c in pack["currencies"]},
        "investment_names": {i: v.get("name", i) for i, v in pack["investments"].items()},
        "action_names": {a: (v or {}).get("name", a) for a, v in (pack.get("actions") or {}).items()},
        "investment_groups": {i: categories.use_group(i, v) for i, v in pack["investments"].items()},
        "content_names": {c: v.get("name", c) for c, v in pack["contents"].items()},
        "cells": cells,
    }


def format_players(res):
    """텍스트 요약: 조건 × 코호트별 핵심 목표 달성(분모 포함)·중앙 시각·미달 사유와 첫 부족 재화."""
    c = res["conditions"]
    g = c["focus_goal"]
    lines = [res["label"], f"팩 {res['pack']['id']} {res['pack']['version']} · 코호트 {', '.join(c['cohorts'])} · "
             f"시드 {c['seeds']} × {c['runs_per_seed']}명 · 핵심 목표 {g}(기한 {c['deadline']}분)", ""]
    head = f"{'조건':<34}" + "".join(f"{co:>22}" for co in c["cohorts"])
    lines.append(head)
    for k in res["keys"]:
        row = f"{res['labels'][k][:32]:<34}"
        for co in c["cohorts"]:
            gg = res["cells"][k][co]["goals"].get(g, {})
            row += f"{gg.get('achieved', 0):>6}/{gg.get('population', 0):<4} p50 {gg.get('t_p50') or '-':>6}"
        lines.append(row)
    lines.append("")
    lines.append("미달 사유(첫 코호트): " + "; ".join(
        f"{res['labels'][k][:16]} {res['cells'][k][c['cohorts'][0]]['goals'].get(g, {}).get('causes')}" for k in res["keys"]))
    return "\n".join(lines)
