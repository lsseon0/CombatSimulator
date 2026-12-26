"""비용·지급량 후보 비교: 기준 팩을 고정하고 후보 오버레이를 나란히 실행한다.

두 모드를 같은 표본(코호트·시드·run_index)으로 돌린다.
- fixed_activity(고정 활동): 기준 팩의 연결 실행에서 나온 활동 기록(콘텐츠·성공·회차·소요 분)을 모든 후보에
  그대로 적용한다. 전투와 시간은 다시 굴리지 않고, 후보의 보상·비용과 같은 투자 정책으로 실제 투자·목표를
  판정한다. 후보의 해금 상태와 맞지 않는 슬롯은 보상 없이 시간만 흐르고 건수·사유를 보고한다.
- linked(연결): 후보마다 해금·선택·투자를 새로 실행한다(같은 시드).

성장 달성률 = 기한 내 필수 투자 + 목표 수치 충족 인원 / 배정 전체. 보스 클리어율은 판정에 쓰지 않는다.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

from pathlib import Path

from . import review
from . import timeseries as ts
from .growth import GrowthSim, replay_growth
from .growth_batch import aggregate, pack_sha256
from .pack import PackError, load_pack, supply_check, variant_settings
from .stats import percentile

ROOT = Path(__file__).resolve().parent.parent
MODES = ("fixed_activity", "linked")
EXPERIMENT_TYPES = ("exogenous_supply", "linked_unlock")
SIGNATURE_KEYS = ("contents", "profiles", "cohorts", "combat", "observation")
METRICS = ("achievement_rate", "achievement_rate_entrants", "achievement_delta_vs_baseline",
           "achievement_delta_vs_reference", "time_share", "top_time_share", "end_balance_p50", "end_balance_p90", "shortage_rate", "inflow_mean", "mismatch_slots",
           "goal_gap_p50")


def resolve(p, base=None):
    p = Path(p)
    if p.is_absolute() or p.exists():
        return p
    for root in ((base,) if base else ()) + (ROOT,):
        q = Path(root) / p
        if q.exists():
            return q
    return p


# ---------------------------------------------------------------- 명세

def load_spec(path, acceptance=None):
    path = resolve(path)
    try:
        spec = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PackError(f"비교 명세 파일이 없습니다: {path}") from None
    for k in ("id", "base", "baseline", "candidates", "settings"):
        if k not in spec:
            raise PackError(f"비교 명세 {path}: {k} 항목이 없습니다")
    if spec.get("experiment_type", "exogenous_supply") not in EXPERIMENT_TYPES:
        raise PackError(f"비교 명세 experiment_type: {', '.join(EXPERIMENT_TYPES)} 중 하나여야 합니다")
    if spec["baseline"] not in spec["candidates"]:
        raise PackError(f"비교 명세 baseline: 후보 목록에 없는 키 {spec['baseline']}")
    for m in spec.get("modes", MODES):
        if m not in MODES:
            raise PackError(f"비교 명세 modes: {', '.join(MODES)} 중 하나여야 합니다")
    acc = acceptance or spec.get("acceptance")
    if isinstance(acc, str):
        ap = resolve(acc, Path(path).parent)
        try:
            acc = json.loads(Path(ap).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise PackError(f"허용 기준 파일이 없습니다: {ap}") from None
        acc["_path"] = str(ap)
    spec["acceptance"] = acc
    for i, r in enumerate((acc or {}).get("rules", [])):
        if r.get("metric") not in METRICS:
            raise PackError(f"허용 기준 rules[{i}].metric: {', '.join(METRICS)} 중 하나여야 합니다")
        if "min" not in r and "max" not in r:
            raise PackError(f"허용 기준 rules[{i}]: min 또는 max가 필요합니다")
    spec["_path"] = str(path)
    return spec


def _load(pack_path, overlays, sets, allow, patch=None):
    return load_pack(resolve(pack_path) if pack_path else None, [resolve(o) for o in overlays], sets, allow,
                     [patch] if patch else ())


def build_packs(spec, allow_unsupplied=()):
    """{키: (라벨, 팩)}. 후보 = 기준 오버레이 + 후보 오버레이·덮어쓰기. 참조는 기준 팩 + 참조 오버레이만."""
    base = spec["base"]
    allow = list(allow_unsupplied) + list(spec.get("allow_unsupplied", []))
    packs = {}
    for k, c in spec["candidates"].items():
        packs[k] = (c.get("label", k), _load(base.get("pack"), base.get("overlays", []) + c.get("overlays", []),
                                             base.get("sets", []) + c.get("sets", []), allow, c.get("patch")))
    ref = spec.get("reference")
    if ref:
        # 참조 팩 = 기준 팩(또는 참조에 고정한 팩 스냅숏) + 참조 오버레이. 후보 패치는 얹지 않는다(미도입 참조).
        packs["@reference"] = (ref.get("label", "참조"), _load(ref.get("pack") or base.get("pack"), ref.get("overlays", []),
                                                             ref.get("sets", []), allow))
    return packs


def signature(pack):
    return {k: pack[k] for k in SIGNATURE_KEYS}


def _diff_paths(a, b, prefix=""):
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b), key=str):
            if k not in a or k not in b:
                out.append(f"{prefix}{k}")
            else:
                out += _diff_paths(a[k], b[k], f"{prefix}{k}.")
        return out
    return [] if a == b else [prefix.rstrip(".")]


GOAL_LABEL_KEYS = ("name", "purpose", "diagnostics", "help", "description", "note", "design_note")


def goal_terms(g):
    """목표의 계산 조건(이름·도움말 같은 표시 문구 제외). 이것이 같아야 같은 조건 비교다."""
    return {k: v for k, v in g.items() if k not in GOAL_LABEL_KEYS}


def check_fixed(spec, packs):
    """목표·기한·코호트 고정과 활동 호환성 검사. (경고, 활동 비호환 후보)."""
    base_key = spec["baseline"]
    bp = packs[base_key][1]
    warnings, incompatible = [], {}
    for k, (_lab, p) in packs.items():
        if k == base_key:
            continue
        goals_a, goals_b = bp["goals"], p["goals"]
        for gid, g in goals_b.items():
            if gid in goals_a and goal_terms(goals_a[gid]) != goal_terms(g):
                raise PackError(f"후보 {k}: 목표 {gid}의 계산 조건이 기준과 다릅니다(목표 ID·필수 투자·대상·기한·판정 수치·"
                                f"비교 집단은 고정): {', '.join(_diff_paths(goal_terms(goals_a[gid]), goal_terms(g)))}")
            if gid in goals_a and goals_a[gid] != g:
                warnings.append(f"후보 {k}: 목표 {gid}는 이름·설명만 다릅니다({', '.join(_diff_paths(goals_a[gid], g))}). "
                                "계산 조건이 같아 같은 조건으로 비교합니다.")
        if k != "@reference" and set(goals_a) != set(goals_b):
            raise PackError(f"후보 {k}: 목표 목록이 기준과 다릅니다({sorted(goals_a)} vs {sorted(goals_b)})")
        if p["cohorts"] != bp["cohorts"]:
            raise PackError(f"후보 {k}: 코호트 정의가 기준과 다릅니다(고정 항목)")
        diff = _diff_paths(signature(bp), signature(p))
        if diff:
            incompatible[k] = diff
    # 미도입 참조(@reference)는 정의상 다른 버전이다: 활동이 달라도 거절하지 않는다. 동일 활동 재생 값은 참고용(불일치 슬롯으로 표시).
    cand_incompat = {k: v for k, v in incompatible.items() if k != "@reference"}
    if spec.get("experiment_type", "exogenous_supply") == "exogenous_supply" and cand_incompat:
        lines = [f"{k}: {', '.join(v[:6])}" for k, v in cand_incompat.items()]
        raise PackError("외생 공급 실험(exogenous_supply)인데 활동 기록과 호환되지 않는 후보가 있습니다. "
                        "해금·콘텐츠·성공률·시간을 바꾸는 후보는 experiment_type=linked_unlock으로 실행하세요:\n  "
                        + "\n  ".join(lines))
    for k, v in incompatible.items():
        if k == "@reference" and spec.get("experiment_type", "exogenous_supply") == "exogenous_supply":
            warnings.append(f"미도입 참조는 활동 정의가 기준과 달라 동일 활동 재생 값은 참고용입니다(연결 모드로 비교, 다른 항목: {', '.join(v[:6])}).")
            continue
        warnings.append(f"후보 {k}는 해금·콘텐츠 정의가 기준과 달라 고정 활동 결과는 참고용입니다(다른 항목: {', '.join(v[:6])}).")
    return warnings, incompatible


# ---------------------------------------------------------------- 실행

class Cancelled(Exception):
    """사용자가 실행을 취소했다(진행 콜백이 False를 돌려줌)."""


def _linked_chunk(args):
    key, pack, cohort, settings, seed, lo, hi, carry, horizon, keep_log, *rest = args
    want_rec = bool(rest and rest[0])
    out = []
    acc = ts.new_acc(horizon)
    for i in range(lo, hi):
        sim = GrowthSim(pack, cohort, settings, seed=seed, run_index=i, carryover=carry, horizon_minutes=horizon,
                        trace=want_rec).run()
        s = sim.summary()
        ts.add_run(acc, sim)
        if keep_log:
            s["log"] = sim.log
        if want_rec:
            s["_rec"] = review.record(sim, s)
        out.append(s)
    if out:
        out[0]["_ts"] = acc                    # 재화 시계열 누적기(묶음당 하나, 셀 집계에서 합친다)
    return out


def _fixed_chunk(args):
    key, pack, cohort, settings, logs, carry, horizon, *ident = args
    seed, lo = ident[:2] if ident else (None, 0)
    want_rec = len(ident) > 2 and ident[2]
    out = []
    acc = ts.new_acc(horizon)
    for i, (log, finished) in enumerate(logs):
        sim = replay_growth(pack, log, settings, cohort, carryover=carry, finished=finished, seed=seed, run_index=lo + i,
                            trace=want_rec)
        ts.add_run(acc, sim)
        s = sim.summary()
        if want_rec:
            s["_rec"] = review.record(sim, s)
        out.append(s)
    if out:
        out[0]["_ts"] = acc
    return out


def _pmap(fn, tasks, workers, tick=None):
    """작업 묶음을 순서대로 실행한다. tick(묶음 하나 끝)이 False를 돌려주면 Cancelled."""
    out = []
    if workers <= 1:
        for t in tasks:
            out.append(fn(t))
            if tick and tick() is False:
                raise Cancelled()
        return out
    with ProcessPoolExecutor(max_workers=workers) as ex:
        try:
            for part in ex.map(fn, tasks, chunksize=1):
                out.append(part)
                if tick and tick() is False:
                    raise Cancelled()
        except Cancelled:
            ex.shutdown(wait=False, cancel_futures=True)
            raise
    return out


def carry_for(spec, cohort, override=None):
    c = dict((spec.get("carryover") or {}).get("default", {}))
    c.update((spec.get("carryover") or {}).get("by_cohort", {}).get(cohort, {}))
    c.update(override or {})
    return c


def _own(pack, carry):
    """이월 잔고 중 이 팩에 정의된 재화만(참조 팩에는 신규 재화가 없다). 미정의 재화가 어느 팩에도 없으면 오류."""
    return {c: n for c, n in carry.items() if c in pack["currencies"]}


def run_compare(spec, runs=None, seeds=None, cohorts=None, workers=1, modes=None, carryover=None,
                allow_unsupplied=(), records=False, progress=None):
    """records: 표본별 검토 기록(review.record)을 out["records"][모드]["후보|코호트"]에 모은다(시드·표본 번호 순).
    progress(끝난 묶음, 전체 묶음): False를 돌려주면 실행을 멈추고 Cancelled를 낸다."""
    packs = build_packs(spec, allow_unsupplied)
    warn_fixed, incompatible = check_fixed(spec, packs)
    check_acceptance_inputs(spec, packs)
    base_key = spec["baseline"]
    bp = packs[base_key][1]
    runs = runs or spec.get("runs", 1000)
    seeds = seeds or spec.get("seeds", [20261208])
    cohorts = cohorts or spec.get("cohorts") or list(bp["cohorts"])
    modes = modes or spec.get("modes", list(MODES))
    horizon = max([g["deadline"]["value"] for _l, p in packs.values() for g in p["goals"].values()
                   if g["deadline"]["unit"] == "play_minutes"]
                  + [p["observation"]["min_minutes"] for _l, p in packs.values() if p["observation"].get("min_minutes")])
    for co in cohorts:
        for cur in carry_for(spec, co, carryover):
            if not any(cur in p["currencies"] for _l, p in packs.values()):
                raise PackError(f"이월 잔고: 어느 후보에도 정의되지 않은 재화 {cur}")
    st = spec["settings"]
    def cand_settings(k):
        # 후보별 정책 덮어쓰기(플레이 성향 비교: 같은 팩·같은 시드에 성향만 다르게)
        return {**st, **((spec["candidates"].get(k) or {}).get("settings") or {})}
    settings = {}
    for k, (_l, p) in packs.items():
        cs = cand_settings(k)
        settings[k] = variant_settings(p, cs.get("plan"), cs.get("priority"), cs.get("timing"), cs.get("claims"),
                                       cs.get("options"), cs.get("style"), cs.get("needs_rule"))
        if cs.get("reserve_others"):
            settings[k]["reserve_others"] = True
    step = max(1, min(250, runs))
    keys = list(packs)
    need_linked = "linked" in modes
    per_cell = len(seeds) * math.ceil(runs / step)
    total = per_cell * len(cohorts) * ((len(keys) if need_linked else 1) + (len(keys) if "fixed_activity" in modes else 0))
    done = [0]
    rec_out = {"linked": {}, "fixed_activity": {}}

    def tick():
        done[0] += 1
        return progress(done[0], total) if progress else None

    def take_recs(mode, k, co, rows):
        if records:
            rec_out[mode][f"{k}|{co}"] = [r.pop("_rec") for sd in seeds for r in rows[sd]]

    def cell_agg(k, co, per_seed):
        allr = [r for sd in seeds for r in per_seed[sd]]
        pk = packs[k][1]
        series = ts.finalize(ts.merge([r.pop("_ts") for r in allr if "_ts" in r]))
        agg = aggregate(pk, allr, per_seed)
        agg["currency_stats"] = currency_stats(pk, allr)
        agg["concentration"] = concentration(pk, allr, spec.get("focus_contents", []))
        agg["mismatch"] = mismatch_stats(allr)
        agg["status_by_goal"] = {g: agg["goals"][g]["status"] for g in agg["goals"]}
        agg["goal_gaps"] = goal_gaps(pk, allr)
        agg["timeseries"] = series
        return agg

    def run_cells(fn, tasks, owners):
        raw = defaultdict(list)
        for own, part in zip(owners, _pmap(fn, tasks, workers, tick)):
            raw[own].extend(part)
        return raw

    # 후보 하나씩 실행하고 그 후보의 코호트별 셀을 곧바로 집계한 뒤 원자료를 버린다(대량 표본 메모리 절약).
    # 기준 후보의 활동 기록만 고정 활동 재생을 위해 남긴다. 셀 결과는 한꺼번에 실행할 때와 같다.
    rows_by_mode = {"linked": {}, "fixed_activity": {}}
    base_logs = {}
    # 1) 연결 실행(기준 먼저: 활동 기록 보관)
    for k in [base_key] + [x for x in keys if x != base_key]:
        if not need_linked and k != base_key:
            continue
        for co in cohorts:
            carry = _own(packs[k][1], carry_for(spec, co, carryover))
            tasks, owners = [], []
            for sd in seeds:
                for lo in range(0, runs, step):
                    tasks.append((k, packs[k][1], co, settings[k], sd, lo, min(runs, lo + step), carry, horizon,
                                  k == base_key, records and need_linked))
                    owners.append((k, co, sd))
            raw = run_cells(_linked_chunk, tasks, owners)
            if k == base_key:
                for sd in seeds:
                    base_logs[(co, sd)] = [(r.pop("log"), r["finished"]) for r in raw[(k, co, sd)]]
            if need_linked:
                take_recs("linked", k, co, {sd: raw[(k, co, sd)] for sd in seeds})
                rows_by_mode["linked"][(k, co)] = cell_agg(k, co, {sd: raw[(k, co, sd)] for sd in seeds})
            del raw
    # 2) 고정 활동: 기준의 기록을 모든 후보에 적용
    if "fixed_activity" in modes:
        for k in keys:
            for co in cohorts:
                carry = _own(packs[k][1], carry_for(spec, co, carryover))
                tasks, owners = [], []
                for sd in seeds:
                    logs = base_logs[(co, sd)]
                    for lo in range(0, len(logs), step):
                        tasks.append((k, packs[k][1], co, settings[k], logs[lo:lo + step], carry, horizon, sd, lo,
                                      records))
                        owners.append((k, co, sd))
                raw = run_cells(_fixed_chunk, tasks, owners)
                take_recs("fixed_activity", k, co, {sd: raw[(k, co, sd)] for sd in seeds})
                rows_by_mode["fixed_activity"][(k, co)] = cell_agg(k, co, {sd: raw[(k, co, sd)] for sd in seeds})
                del raw
    del base_logs
    # 3) 집계(후보·코호트 순서 유지)
    results = {}
    for mode in ("linked", "fixed_activity"):
        if mode not in modes:
            continue
        results[mode] = {(k, co): rows_by_mode[mode][(k, co)] for k in keys for co in cohorts}
    out = {"spec": {k: v for k, v in spec.items() if not k.startswith("_")}, "spec_path": spec.get("_path"),
           "baseline": base_key, "keys": keys, "labels": {k: packs[k][0] for k in keys},
           "changes": {k: (spec["candidates"].get(k) or spec.get("reference") or {}) for k in keys},
           "runs_per_seed": runs, "seeds": seeds, "cohorts": cohorts, "modes": modes, "horizon": horizon,
           "carryover": {co: carry_for(spec, co, carryover) for co in cohorts},
           "experiment_type": spec.get("experiment_type", "exogenous_supply"),
           "incompatible": incompatible, "warnings": warn_fixed,
           "validation_warnings": {k: supply_check(packs[k][1], [settings[k]["plan"]])[1] for k in keys},
           "pack_sha256": {k: pack_sha256(packs[k][1]) for k in keys},
           "goals": list(bp["goals"]), "goal_labels": {g: bp["goals"][g]["name"] for g in bp["goals"]},
           "cohort_labels": {co: bp["cohorts"][co]["label"] for co in cohorts},
           "currency_names": {c: d["name"] for c, d in bp["currencies"].items()},
           "content_names": {c: d["name"] for _l, p in packs.values() for c, d in p["contents"].items()},
           "results": {m: {f"{k}|{co}": v for (k, co), v in rows.items()} for m, rows in results.items()}}
    if records:
        out["records"] = {m: v for m, v in rec_out.items() if v}
    out["settings"] = {k: settings[k] for k in keys}
    out["deltas"] = deltas(out)
    out["acceptance"] = evaluate_acceptance(out, spec.get("acceptance"), spec, bp)
    return out, packs


# ---------------------------------------------------------------- 집계 보조

def _q(vals):
    vals = sorted(vals)
    n = len(vals)
    return {"mean": (sum(vals) / n) if n else None, "p10": percentile(vals, 0.1), "p50": percentile(vals, 0.5),
            "p90": percentile(vals, 0.9)}


def currency_stats(pack, results):
    """재화별 기초·유입·지출·기말 분포, 부족 인원·부족량, 지급처·사용처. 재화끼리 합산하지 않는다."""
    n = len(results)
    out = {}
    for cur in pack["currencies"]:
        ct = [r["currency"] for r in results]
        # 부족은 목표(=기한)별로 따로 본다. 서로 다른 기한의 부족량을 더하지 않는다.
        by_goal = {}
        for gid, g in pack["goals"].items():
            # 분모: 그 목표의 대상(캐릭터·그룹 전용 목표는 배정된 인원). 배정되지 않은 표본은 세지 않는다.
            own = [r for r in results if r["goals"][gid].get("assigned", True)]
            amt = [r["goals"][gid]["short_by"][cur] for r in own if cur in r["goals"][gid].get("short_by", {})]
            unconf = sum(1 for r in own if cur in r["goals"][gid].get("short_by_unconfirmed", {}))
            by_goal[gid] = {"deadline": g["deadline"], "count": len(amt), "rate": len(amt) / len(own) if own else None,
                            "population": len(own), "amount": _q(amt), "censored_unconfirmed": unconf}
        short_n = sum(1 for r in results if any(cur in r["goals"][gid].get("short_by", {}) for gid in pack["goals"]))
        src, snk = Counter(), Counter()
        for c in ct:
            src.update({k.rsplit(":", 1)[0]: v for k, v in c["sources"].items() if k.endswith(f":{cur}")})
            snk.update({k.rsplit(":", 1)[0]: v for k, v in c["sinks"].items() if k.endswith(f":{cur}")})
        end_if = {gid: _q([r["currency"]["end"].get(cur, 0) for r in results if r["goals"][gid]["achieved"]])
                  for gid in pack["goals"]}
        out[cur] = {
            "opening": _q([c["opening"].get(cur, 0) for c in ct]),
            "inflow": _q([c["inflow"].get(cur, 0) for c in ct]),
            "spend": _q([c["spend"].get(cur, 0) for c in ct]),
            "end": _q([c["end"].get(cur, 0) for c in ct]),
            # 한 번이라도(어느 목표 기한에서든) 확정 부족이었던 고유 인원. 부족량은 목표별(short_by_goal)로만 본다.
            "short_unique_count": short_n, "short_unique_rate": short_n / n if n else 0.0,
            "short_by_goal": by_goal,
            "end_if_achieved": end_if,
            "sources": {k: v / n for k, v in sorted(src.items())},
            "sinks": {k: v / n for k, v in sorted(snk.items())},
        }
    return out


def goal_gaps(pack, results):
    """기한 순으로 이웃한 목표의 달성 간격(분). 둘 다 달성한 표본만."""
    order = sorted((g["deadline"]["value"], gid) for gid, g in pack["goals"].items()
                   if g["deadline"]["unit"] == "play_minutes")
    out = {}
    for (_a, ga), (_b, gb) in zip(order, order[1:]):
        vals = [r["goals"][gb]["times"]["achieved"][0] - r["goals"][ga]["times"]["achieved"][0] for r in results
                if r["goals"][ga]["achieved"] and r["goals"][gb]["achieved"]]
        out[f"{ga}->{gb}"] = {"n": len(vals), **_q(vals)}
    return out


def concentration(pack, results, focus=()):
    tot = Counter()
    for r in results:
        for c, s in r["contents"].items():
            tot[c] += s["minutes"]
    allm = sum(tot.values()) or 1
    share = {c: tot[c] / allm for c in pack["contents"]}
    top = max(share, key=share.get)
    return {"share": share, "top": top, "top_share": share[top], "hhi": sum(v * v for v in share.values()),
            "focus": {c: share.get(c, 0.0) for c in focus}}


def mismatch_stats(results):
    tot = Counter()
    for r in results:
        tot.update(r.get("mismatch", {}))
    n = len(results)
    return {"slots": sum(tot.values()), "slots_per_run": sum(tot.values()) / n if n else 0.0,
            "runs_affected": sum(1 for r in results if r.get("mismatch")), "reasons": dict(tot.most_common())}


def deltas(out):
    """기준 대비(후보), 참조 대비(목표가 있는 경우) 성장 달성률 차이."""
    d = {}
    for mode, rows in out["results"].items():
        for key, agg in rows.items():
            k, co = key.split("|")
            base = rows.get(f"{out['baseline']}|{co}")
            ref = rows.get(f"@reference|{co}")
            row = {}
            for gid, g in agg["goals"].items():
                row[gid] = {"vs_baseline": (g["achievement_rate"] - base["goals"][gid]["achievement_rate"])
                            if base and gid in base["goals"] else None,
                            "vs_reference": (g["achievement_rate"] - ref["goals"][gid]["achievement_rate"])
                            if ref and gid in ref["goals"] else None}
            d[f"{mode}|{key}"] = row
    return d


def _rate_interval(goal_agg):
    """확인된 달성 비율(하한)과 관측 중단 표본이 모두 달성했다고 볼 때의 비율(상한)."""
    n = goal_agg["population"]
    if not n:
        return None
    lo = goal_agg["achieved"] / n
    return lo, lo + goal_agg["status"].get("censored", 0) / n


def _metric(out, mode, k, co, rule):
    """규칙 지표의 가능한 범위 (하한, 상한). 측정할 수 없으면 None.

    관측 중단이 없으면 하한 = 상한. 달성률·달성률 차이는 관측 중단 표본을 불명으로 두고 범위로 낸다.
    """
    agg = out["results"][mode].get(f"{k}|{co}")
    if agg is None:
        return None
    m = rule["metric"]
    if m == "achievement_rate":
        g = agg["goals"].get(rule["goal"])
        return _rate_interval(g) if g else None
    if m == "achievement_rate_entrants":
        # 회차 목표: 그 회차 실제 진입자 분모. 진입했지만 기한 전에 관측이 끝난 표본은 범위로 둔다.
        g = agg["goals"].get(rule["goal"])
        if not g or not g.get("entrants"):
            return None
        lo = g["achieved"] / g["entrants"]
        return lo, lo + g["status"].get("censored", 0) / g["entrants"]
    if m in ("achievement_delta_vs_baseline", "achievement_delta_vs_reference"):
        other = out["baseline"] if m.endswith("baseline") else "@reference"
        oagg = out["results"][mode].get(f"{other}|{co}")
        if oagg is None:
            return None
        los, his = [], []
        for gid in rule.get("goals", [rule.get("goal")]):
            if gid not in agg["goals"] or gid not in oagg["goals"]:
                continue
            a, b = _rate_interval(agg["goals"][gid]), _rate_interval(oagg["goals"][gid])
            if a is None or b is None:
                return None
            los.append(a[0] - b[1])
            his.append(a[1] - b[0])
        return (min(los), min(his)) if los else None
    if m == "goal_gap_p50":
        v = agg["goal_gaps"].get(f"{rule['from']}->{rule['to']}", {}).get("p50")
    elif m == "time_share":
        v = agg["concentration"]["share"].get(rule["content"], 0.0)
    elif m == "top_time_share":
        v = agg["concentration"]["top_share"]
    elif m == "mismatch_slots":
        v = agg["mismatch"]["slots_per_run"]
    else:
        cs = agg["currency_stats"].get(rule.get("currency"))
        if cs is None:
            return None
        if m in ("end_balance_p50", "end_balance_p90"):
            q = m.rsplit("_", 1)[1]
            src = cs["end_if_achieved"][rule["among_achieved"]] if rule.get("among_achieved") else cs["end"]
            v = src[q]
        elif m == "shortage_rate":
            v = cs["short_by_goal"][rule["goal"]]["rate"] if rule.get("goal") else cs["short_unique_rate"]
        elif m == "inflow_mean":
            v = cs["inflow"]["mean"]
        else:
            v = None
    return None if v is None else (v, v)


def required_cohorts(spec, pack, rule):
    """규칙이 요구하는 코호트. all = 명세의 코호트 목록(없으면 팩의 모든 코호트). 실행 인자로 줄여도 요구는 그대로."""
    c = rule.get("cohorts", "all")
    return list(spec.get("cohorts") or pack["cohorts"]) if c == "all" else list(c)


def acceptance_modes(acc):
    return acc.get("modes") or [acc.get("mode", "linked")]


def check_acceptance_inputs(spec, packs):
    """허용 기준 자체의 입력 오류(없는 목표·코호트·모드·콘텐츠·재화). 실행 전에 거절한다."""
    acc = spec.get("acceptance")
    if not acc:
        return
    bp = packs[spec["baseline"]][1]
    goals = set().union(*(set(p["goals"]) for _l, p in packs.values()))
    currencies = set().union(*(set(p["currencies"]) for _l, p in packs.values()))
    contents = set().union(*(set(p["contents"]) for _l, p in packs.values()))
    for m in acceptance_modes(acc):
        if m not in MODES:
            raise PackError(f"허용 기준 modes: 알 수 없는 모드 {m} ({', '.join(MODES)})")
    if not acc.get("rules"):
        raise PackError("허용 기준 rules: 규칙이 하나도 없습니다(검사 0건은 합격이 될 수 없음)")
    for i, r in enumerate(acc["rules"]):
        path = f"허용 기준 rules[{i}]({r.get('id', '?')})"
        for co in required_cohorts(spec, bp, r):
            if co not in bp["cohorts"]:
                raise PackError(f"{path}.cohorts: 정의되지 않은 코호트 {co}")
        need = {"achievement_rate": ["goal"], "achievement_rate_entrants": ["goal"], "goal_gap_p50": ["from", "to"],
                "time_share": ["content"],
                "end_balance_p50": ["currency"], "end_balance_p90": ["currency"], "inflow_mean": ["currency"],
                "shortage_rate": ["currency"]}.get(r["metric"], [])
        for k in need:
            if k not in r:
                raise PackError(f"{path}.{k}: 지표 {r['metric']}에 필요합니다")
        for k in ("goal", "from", "to", "among_achieved"):
            if k in r and r[k] not in goals:
                raise PackError(f"{path}.{k}: 정의되지 않은 목표 {r[k]}")
        for gid in r.get("goals", []):
            if gid not in goals:
                raise PackError(f"{path}.goals: 정의되지 않은 목표 {gid}")
        if "currency" in r and r["currency"] not in currencies:
            raise PackError(f"{path}.currency: 정의되지 않은 재화 {r['currency']}")
        if "content" in r and r["content"] not in contents:
            raise PackError(f"{path}.content: 정의되지 않은 콘텐츠 {r['content']}")


def compare_document(spec, out, packs, command, argv):
    """growth compare 결과 JSON 문서(메타데이터 + 결과). CLI --json과 웹 실행이 같은 형식을 쓴다."""
    from .growth_batch import build_growth_metadata
    meta = build_growth_metadata(command, argv, packs[spec["baseline"]][1], None, [], [], out["seeds"])
    meta["spec"] = {"path": out["spec_path"], "id": spec["id"]}
    meta["packs"] = {k: {"sha256": out["pack_sha256"][k], "version": p["pack"]["version"],
                         "snapshot": p} for k, (_l, p) in packs.items()}
    return {"metadata": meta, **out}


def evaluate_acceptance(out, acc, spec=None, pack=None):
    """허용 기준 판정. 후보마다 verdict = pass / fail / hold.

    - pass: 요구한 모드 × 코호트 × 규칙을 모두 평가했고, 모든 값의 가능한 범위가 기준 안.
    - fail: 하나라도 범위 전체가 기준 밖(관측 중단 표본을 모두 달성으로 쳐도 미달 등).
    - hold(판정 유보): 실패는 없지만 검사 누락(모드·코호트 미실행), 측정 불가, 범위가 기준을 가로지름,
      또는 동일 활동 재생(fixed_activity) 값인데 그 칸에 불일치 슬롯이 있음(재생이 후보 팩과 맞지 않음).
    검사 0건은 언제나 hold. 합격 조합이 없어도 된다.
    """
    if not acc:
        return None
    spec = spec or out["spec"]
    modes = acceptance_modes(acc)
    res = {"id": acc.get("id"), "note": acc.get("note"), "modes": modes, "rules": acc.get("rules", []),
           "candidates": {}, "run_modes": out["modes"], "run_cohorts": out["cohorts"]}
    for k in out["keys"]:
        if k == "@reference":
            continue
        fails, holds, missing, checks = [], [], [], []
        for mode in modes:
            for rule in acc.get("rules", []):
                for co in required_cohorts(spec, pack, rule) if pack else (
                        out["cohorts"] if rule.get("cohorts", "all") == "all" else rule["cohorts"]):
                    base = {"rule": rule["id"], "metric": rule["metric"], "mode": mode, "cohort": co}
                    if mode not in out["results"]:
                        missing.append({**base, "why": f"모드 {mode} 미실행"})
                        continue
                    if co not in out["cohorts"]:
                        missing.append({**base, "why": f"코호트 {co} 미실행"})
                        continue
                    iv = _metric(out, mode, k, co, rule)
                    item = {**base, "value": None if iv is None else iv[0], "range": iv}
                    cell = out["results"][mode].get(f"{k}|{co}") or {}
                    mm = (cell.get("mismatch") or {}).get("slots", 0)
                    if mode == "fixed_activity" and mm and rule["metric"] != "mismatch_slots":
                        # 동일 활동 재생이 후보 팩과 어긋난 슬롯이 있으면 그 값으로 합격·불합격을 가리지 않는다
                        item.update(state="mismatch", why=f"동일 활동 재생 불일치 슬롯 {mm}개 — 연결 모드로 판정")
                        item["ok"] = False
                        holds.append(item)
                        checks.append(item)
                        continue
                    if iv is None:
                        item["state"] = "unmeasurable"
                        holds.append(item)
                    else:
                        lo, hi = iv
                        mn, mx = rule.get("min"), rule.get("max")
                        all_ok = (mn is None or lo >= mn - 1e-12) and (mx is None or hi <= mx + 1e-12)
                        all_bad = (mn is not None and hi < mn - 1e-12) or (mx is not None and lo > mx + 1e-12)
                        item["state"] = "ok" if all_ok else ("fail" if all_bad else "straddle")
                        (fails if all_bad else holds if not all_ok else []).append(item)
                    item["ok"] = item["state"] == "ok"
                    checks.append(item)
        verdict = "fail" if fails else ("hold" if (holds or missing or not checks) else "pass")
        res["candidates"][k] = {"verdict": verdict, "pass": verdict == "pass", "fails": fails, "holds": holds,
                                "missing": missing, "checks": checks, "evaluated": len(checks),
                                "required": len(checks) + len(missing)}
    res["passed"] = [k for k, v in res["candidates"].items() if v["verdict"] == "pass"]
    res["held"] = [k for k, v in res["candidates"].items() if v["verdict"] == "hold"]
    res["complete"] = all(not v["missing"] for v in res["candidates"].values())
    return res
