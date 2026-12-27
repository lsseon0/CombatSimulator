"""40차 E: 성장 목표 묶음 → 필요한 투자(선행·장착·변형 조건 포함) → 품목별 부족량 → 공급처 배분.

검산 전용 고정 경로(roadmap.CHECK)에 의존하지 않는다. 어떤 회차·단계·목표 묶음이든 같은 식으로 계산한다.

부족량(품목별) = max(0, 미지불 선행·본 투자 비용 + 목표 예비량 − 사용 가능 기초 재고 − 마감 전 확정 순공급)
- 「하나 이상」(OR) 조건은 경로별로 따로 계산하고, AND는 합친다. 같은 선행은 한 번만 센다(공유 지갑 이중 사용 방지).
- 보유품(설계도) 조건은 비용이 아니라 자격이다. 소모하지 않는다(막힘으로만 보인다).
- 예비량은 묶음×구간×품목에 한 번만 더한다. 서로 다른 양수 예비량이 있으면 오류다(0·빈칸 = 추가 지정 없음).
- 회수할 기존 지급은 확정 공급에서 한 번만 뺀다.
- 배분: 고정량 → 비중 정수 배분(내림 후 소수 잔여 큰 순, 동률은 공급처 키 순, 상한에 닿으면 재배분).
  역할에 「택일」이 있으면 병행하지 않고 공급처마다 혼자 감당할 수 있는지 본다. 기존 파일(역할에 택일 없음)은 병행으로 읽는다.
  미배정 + 배정 = 원래 부족량.
"""
from __future__ import annotations

import math
from collections import Counter
from itertools import product

from . import roadmap as RM

MAX_ALTS = 32


# ---------------------------------------------------------------- 목표 → 필요한 투자
def _teachers(pack, action):
    return sorted(k for k, v in pack["investments"].items() if action in (v.get("teaches") or []))


def _cond_alts(pack, c, notes):
    """조건 하나 → 투자 집합 대안들(OR). 투자가 필요 없는 조건은 [[]]."""
    t = c.get("type")
    if t == "invested":
        return [[c["investment"]]]
    if t == "mod_equipped":
        return [[c["investment"]]]
    if t == "equipped_action":
        ts = _teachers(pack, c["action"])
        if not ts:
            notes.append(f"{c['action']}: 기본 액션(배울 투자 없음)")
            return [[]]
        return [[k] for k in ts]
    if t == "any":
        alts = []
        for o in c.get("of", []):
            alts += _cond_alts(pack, o, notes)
        return alts or [[]]
    if t == "all":
        return _and_alts(pack, c.get("all", []), notes)
    notes.append(f"투자로 바꿀 수 없는 조건: {t}")
    return [[]]


def _and_alts(pack, conds, notes):
    alts = [[]]
    for c in conds:
        sub = _cond_alts(pack, c, notes)
        alts = [a + [x for x in s if x not in a] for a in alts for s in sub][:MAX_ALTS]
    return alts


def goal_targets(pack, gid):
    """목표 하나에 필요한 투자 대안들. 필요 성장 열이 비어 있으면 조건(장착 액션·변형 장착·투자)에서 찾는다."""
    g = pack["goals"].get(gid)
    if g is None:
        return {"goal": gid, "error": f"없는 목표입니다: {gid}", "alts": [], "source": None, "notes": []}
    notes = []
    req = list(g.get("required_investments") or [])
    tgt = g.get("target") or {}
    alts = [req] if req else [[]]
    source = "required" if req else None
    if tgt.get("type") == "conditions" or tgt.get("all") or tgt.get("any"):
        conds = list(tgt.get("all") or [])
        if tgt.get("any"):
            conds.append({"type": "any", "of": tgt["any"]})
        calt = _and_alts(pack, conds, notes)
        alts = [a + [x for x in c if x not in a] for a in alts for c in calt][:MAX_ALTS]
        source = "required+conditions" if req else "conditions"
    if source is None:
        notes.append("필요 성장도 조건도 없어 투자 대상을 정할 수 없습니다")
    return {"goal": gid, "name": g.get("name"), "need": g.get("need") or "required", "alts": alts,
            "source": source, "notes": notes}


def bundle_targets(pack, bundle):
    """「G80+G80X」 → 목표별 대안의 곱(AND). 반환 (대안 목록, 목표 정보, 오류)."""
    parts = [p.strip() for p in str(bundle or "").split("+") if p.strip()]
    infos = [goal_targets(pack, p) for p in parts]
    errs = [i["error"] for i in infos if i.get("error")]
    if not parts:
        errs.append("목표 묶음이 비어 있습니다")
    combos = [[]]
    for i in infos:
        if i.get("error"):
            continue
        combos = [a + [x for x in s if x not in a] for a in combos for s in i["alts"]][:MAX_ALTS]
    uniq = []
    for c in combos:
        if c not in uniq:
            uniq.append(c)
    return uniq, infos, errs


# ---------------------------------------------------------------- 배분계획 행 검증
def alloc_rows(road, bundle, segment, pack):
    """배분계획에서 이 묶음·구간의 행을 고르고 검증한다. 반환 (행, 오류, 품목별 예비량, 품목별 회수량)."""
    rows, errs = [], []
    reserve, reclaim = {}, Counter()
    for r in (road or {}).get("alloc") or []:
        if str(r.get("bundle")) != str(bundle) or str(r.get("segment")) != str(segment):
            continue
        cell = r.get("_ref")
        it, sup = r.get("item"), r.get("supplier")
        bad = False
        for k in ("weight", "fixed", "reserve", "reclaim"):
            v = r.get(k)
            if v is not None and (not isinstance(v, (int, float)) or v < 0):
                errs.append({"cell": cell, "message": f"{k} 값은 0 이상의 수여야 합니다: {v}"})
                bad = True
        if it not in pack.get("currencies", {}) and it not in pack.get("items", {}):
            errs.append({"cell": cell, "message": f"없는 품목입니다: {it}"})
            bad = True
        if sup not in pack["contents"]:
            errs.append({"cell": cell, "message": f"없는 공급처입니다: {sup}"})
            bad = True
        if bad:
            continue
        rv = r.get("reserve") or 0
        if rv > 0:
            if reserve.get(it, rv) != rv:
                errs.append({"cell": cell, "message": f"{it} 예비량이 행마다 다릅니다({reserve[it]} · {rv}). 한 값만 쓰세요"})
            else:
                reserve[it] = rv
        reclaim[it] += r.get("reclaim") or 0
        rows.append(r)
    return rows, errs, reserve, dict(reclaim)


# ---------------------------------------------------------------- 공급처 한 곳의 지급 조건
def supplier_terms(pack, sup, item, claimed_first=(), pc=None):
    per, first, rules = 0, 0, {}
    for rid, r in pack["reward_rules"].items():
        if r.get("content") != sup:
            continue
        q = (r.get("grant") or {}).get(item)
        if not q:
            continue
        if r.get("when") in ("first_success", "first_clear", "first"):
            first += q
            rules["first"] = rid
        elif r.get("when") in ("success", "clear", None):
            per += q
            rules["repeat"] = rid
    c = pack["contents"][sup]
    mins = c.get("minutes") or {}
    m_ok = mins.get("success") if isinstance(mins, dict) else mins
    plans = []
    if pc is not None:
        from . import reward_policy as RP
        for k in ("repeat", "first"):
            if k in rules:
                plans += [dict(p, rule=rules[k]) for p in RP.row_plans(pc, rules[k], item)]
    return {"supplier": sup, "name": c.get("name"), "kind": c.get("kind"), "per_success": per, "first_bonus": first,
            "first_eligible": sup not in set(claimed_first), "minutes": m_ok, "rules": rules, "plans": plans}


def _cap(term, remaining_minutes):
    if remaining_minutes is None or not term["minutes"]:
        return None
    runs = int(remaining_minutes // term["minutes"])
    return term["per_success"] * runs + (term["first_bonus"] if term["first_eligible"] and runs > 0 else 0)


def _allocate_item(item, short, rows, terms, remaining):
    either = any("택일" in str(r.get("role") or "") for r in rows)
    fixed = Counter()
    weights = {}
    for r in rows:
        if r.get("fixed"):
            fixed[r["supplier"]] += int(r["fixed"])
        if r.get("weight"):
            weights[r["supplier"]] = weights.get(r["supplier"], 0) + r["weight"]
    caps = {s: _cap(terms[s], remaining) for s in terms}
    caps = {s: c for s, c in caps.items() if c is not None}
    fixed_total = sum(fixed.values())
    out = {"item": item, "shortage": short, "mode": "택일" if either else "병행", "fixed": dict(fixed),
           "weights": weights, "caps": caps}
    if either:
        rest = max(0, short - fixed_total)
        opts = []
        for s in sorted(weights or terms):
            cap = caps.get(s)
            opts.append({"supplier": s, "need": rest, "cap": cap, "ok": cap is None or cap >= rest})
        out.update(assigned={**dict(fixed)}, unassigned=rest if not any(o["ok"] for o in opts) else 0,
                   either=opts, note="택일: 공급처 하나가 남은 양을 모두 감당해야 합니다")
        if any(o["ok"] for o in opts):
            out["assigned"] = dict(fixed)
            out["either_pick"] = next(o["supplier"] for o in opts if o["ok"])
            out["assigned"][out["either_pick"]] = out["assigned"].get(out["either_pick"], 0) + rest
        return out
    if fixed_total > short:
        out["warning"] = f"고정량 합({fixed_total})이 부족량({short})보다 큽니다"
    fx = dict(fixed)
    if fixed_total > short:                       # 고정량이 넘치면 키 순으로 부족량까지만
        left, fx = short, {}
        for s in sorted(fixed):
            fx[s] = min(fixed[s], left)
            left -= fx[s]
    # 고정량도 상한을 넘을 수 없다
    over = 0
    for s, q in list(fx.items()):
        if s in caps and q > caps[s]:
            over += q - caps[s]
            fx[s] = caps[s]
    assigned, rest = RM.allocate(short - over if short - over >= 0 else 0, fx, weights, caps)
    if not weights:
        rest = max(0, short - sum(assigned.values()))
    rest = short - sum(assigned.values())
    out.update(assigned={k: v for k, v in assigned.items() if v}, unassigned=rest)
    assert sum(out["assigned"].values()) + out["unassigned"] == short
    return out


# ---------------------------------------------------------------- 전체
def plan(pack, road, bundle, segment, balance, done=(), held=(), supply=None, claimed_first=(),
         remaining_minutes=None, pc=None, basis="path", usage=None):
    """한 묶음·구간의 역산·배분. balance: 품목→수량(사용 가능 기초 재고), done: 이미 한 투자, held: 보유품."""
    combos, infos, errs = bundle_targets(pack, bundle)
    rows, aerrs, reserve, reclaim = alloc_rows(road, bundle, segment, pack)
    errs = [{"cell": None, "message": e} for e in errs] + aerrs
    bal = {k: v for k, v in balance.items() if not str(k).startswith("_")}
    bal["_items"] = list(held)
    net = Counter(supply or {})
    for it, q in reclaim.items():
        net[it] -= q
    paths = []
    for targets in combos:
        for d in RM.deficit(pack, bal, targets, done=done, end_stock=reserve, supply=dict(net)):
            kinds = Counter()
            for b in d["blockers"]:
                t = b["condition"].get("type")
                kinds[{"item": "보유품 자격", "milestone": "사건 잠김", "gear": "장비 필요",
                       "cleared": "콘텐츠 미완료"}.get(t, "기타 조건")] += 1
            allocs = []
            for it, short in sorted(d["shortage"].items()):
                if short <= 0:
                    continue
                its = [r for r in rows if r["item"] == it]
                sups = sorted({r["supplier"] for r in its})
                terms = {s: supplier_terms(pack, s, it, claimed_first, pc) for s in sups}
                if not its:
                    allocs.append({"item": it, "shortage": short, "assigned": {}, "unassigned": short,
                                   "mode": None, "note": "배분계획에 이 품목의 공급처가 없습니다", "suppliers": []})
                    continue
                a = _allocate_item(it, short, its, terms, remaining_minutes)
                sup_rows = []
                for s in sups:
                    t = terms[s]
                    q = a["assigned"].get(s, 0)
                    n = RM.successes_needed(q, t["per_success"], t["first_bonus"], t["first_eligible"])
                    out_of_policy = None
                    for p in t["plans"]:
                        if p["rule"] == t["rules"].get("repeat") and p.get("max") is not None and t["per_success"] > p["max"]:
                            out_of_policy = f"회당 {t['per_success']} > 정책 {p['key']} 상한 {p['max']}"
                    warn = []
                    if q > 0 and n is None:
                        warn.append("이 공급처로는 배정량을 채울 수 없습니다(회당 지급 0·첫 보상 소진)")
                    if usage is not None and q > 0 and not usage.get(s):
                        warn.append("표본에서 이용 0회(실제로 쓰이지 않는 공급처)")
                    sup_rows.append({**t, "assigned": q, "successes": n, "warnings": warn,
                                     "observed_uses": None if usage is None else usage.get(s, 0),
                                     "min_minutes": (n * t["minutes"]) if (n is not None and t["minutes"]) else None,
                                     "cap": a["caps"].get(s), "out_of_policy": out_of_policy})
                a["suppliers"] = sup_rows
                allocs.append(a)
            # 한 활동이 여러 품목을 주면 시간은 한 번만 센다
            per_sup = {}
            for a in allocs:
                for s in a.get("suppliers", []):
                    if s.get("successes") is not None:
                        per_sup[s["supplier"]] = max(per_sup.get(s["supplier"], 0), s["successes"])
            minutes = sum(n * (pack["contents"][s].get("minutes") or {}).get("success", 0) for s, n in per_sup.items())
            paths.append({"targets": targets, "path": d["path"], "need": d["need"], "have": d["have"],
                          "reserve": dict(reserve), "supply": dict(net), "shortage": d["shortage"],
                          "blockers": d["blockers"], "blocker_kinds": dict(kinds), "alloc": allocs,
                          "successes_by_supplier": per_sup, "min_minutes": minutes})
    return {"bundle": bundle, "segment": segment, "basis": basis, "goals": infos, "errors": errs,
            "alloc_rows": len(rows), "paths": paths,
            "formula": "부족량 = max(0, 미지불 선행·본 투자 비용 + 예비량 − 기초 재고 − 마감 전 확정 순공급(회수 차감))"}


# ---------------------------------------------------------------- 실제 표본 재고(기록에서)
def state_at(rec, t):
    """표본 기록에서 시각 t(전역 분)까지의 재고·투자·보유품."""
    bal = Counter()
    for a, c, q in rec.get("lin", []):
        if a <= t + 1e-9:
            bal[c] += q
    for a, c, q in rec.get("lout", []):
        if a <= t + 1e-9:
            bal[c] -= q
    done = [k for k, a in (rec.get("inv") or {}).items() if a is not None and a <= t + 1e-9]
    held = [k for k, v in (rec.get("hold") or {}).items() if v and v[0] <= t + 1e-9]
    first = {c for c, a in (rec.get("first") or {}).items() if a is not None and a <= t + 1e-9}
    return dict(bal), done, held, first


def stage_time(road, segment, rec):
    """구간 시작 = 같은 회차의 바로 앞 단계 목표 분(없으면 회차 시작). 회차 내 분 → 전역 분."""
    stages = (road or {}).get("stages") or []
    st = next((s for s in stages if s.get("key") == segment), None)
    if st is None:
        return None, None
    cyc = st.get("cycle") or 1
    prev = [s for s in stages if (s.get("cycle") or 1) == cyc and (s.get("order") or 0) < (st.get("order") or 0)
            and s.get("minutes") is not None]
    prev.sort(key=lambda s: s.get("order") or 0)
    rel = prev[-1]["minutes"] if prev else 0          # 바로 앞 단계(역행이 있어도 최대값으로 바꾸지 않는다)
    start = (rec.get("starts") or {}).get(str(cyc))
    if start is None:
        return None, rel
    return start + rel, rel


def bundle_deadline(pack, bundle):
    """묶음 목표들의 가장 이른 회차 내 마감(분). 회차 분·플레이 분 단위만(사건 마감은 None)."""
    ds = []
    for p in str(bundle or "").split("+"):
        g = pack["goals"].get(p.strip()) or {}
        d = g.get("deadline") or {}
        if d.get("unit") in ("cycle_minutes", "play_minutes") and d.get("value") is not None:
            ds.append(d["value"])
    return min(ds) if ds else None


def _pct(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, math.ceil(q * len(s)) - 1)]


def sample_plan(pack, road, bundle, segment, sel, supply=None, remaining=None, pc=None):
    """실제 표본 재고: 표본마다 구간 시작 시각의 재고·투자·보유품으로 부족량을 계산해 분포로 보인다.
    배분 제안은 표본 중앙 재고(품목별 중앙값, 절반 이상이 한 투자·보유품)로 한 번 계산한다."""
    dl = bundle_deadline(pack, bundle)
    per_item, n, skipped, shorts = {}, 0, 0, []
    bals, dones, helds, firsts, uses = [], Counter(), Counter(), Counter(), Counter()
    rel = None
    for _k, rec in sel:
        t, rel = stage_time(road, segment, rec)
        if t is None:
            skipped += 1                        # 그 회차에 들어가지 않은 표본
            continue
        bal, done, held, first = state_at(rec, t)
        n += 1
        bals.append(bal)
        dones.update(done)
        helds.update(held)
        firsts.update(first)
        for c, a in (rec.get("att") or {}).items():
            uses[c] += a
        rem = remaining if remaining is not None else (None if dl is None else max(0, dl - rel))
        r = plan(pack, road, bundle, segment, bal, done, held, supply, first, rem, pc, "sample")
        best = min(r["paths"], key=lambda p: (sum(p["shortage"].values()), p["path"])) if r["paths"] else {"shortage": {}}
        shorts.append(best["shortage"])
    # 필요가 없는 표본(이미 투자함)도 부족 0으로 분모에 넣는다
    for it in sorted({k for d in shorts for k in d}):
        per_item[it] = [d.get(it, 0) for d in shorts]
    dist = {it: {"n": len(xs), "short_n": sum(1 for x in xs if x > 0), "p50": _pct(xs, 0.5), "p90": _pct(xs, 0.9),
                 "mean": round(sum(xs) / len(xs), 2) if xs else None} for it, xs in sorted(per_item.items())}
    med = {}
    for it in {k for b in bals for k in b}:
        med[it] = _pct([b.get(it, 0) for b in bals], 0.5)
    half = n / 2
    done_m = [k for k, c in dones.items() if c > half]
    held_m = [k for k, c in helds.items() if c > half]
    first_m = [k for k, c in firsts.items() if c > half]
    usage = {c: round(a / n, 2) for c, a in uses.items()} if n else {}
    rem = remaining if remaining is not None else (None if dl is None or rel is None else max(0, dl - rel))
    rep = plan(pack, road, bundle, segment, {k: v for k, v in med.items() if v}, done_m, held_m, supply, first_m,
               rem, pc, "samples-median", usage=usage)
    return {**rep, "samples": n, "not_entered": skipped, "stage_rel_minutes": rel, "remaining_minutes": rem,
            "distribution": dist, "median_balance": {k: v for k, v in sorted(med.items()) if v},
            "basis_note": "분포 = 표본마다 계산한 부족량(최소 부족 경로). 배분 제안 = 표본 중앙 재고 기준 한 번 계산"}


# ---------------------------------------------------------------- 로드맵 품질 진단(40차 I)
_NAME_MIN = __import__("re").compile(r"(\d+)\s*분")


def roadmap_quality(pack, road, recs=None):
    """단계마다 역할·계획 시간·마감·관측 시간을 따로 두고, 빈 단계·같은 회차 시간 역행·이름과 계획 시간 충돌을 드러낸다.
    값을 채우거나 순서를 바꾸지 않는다(진단만)."""
    stages = sorted((road or {}).get("stages") or [], key=lambda s: ((s.get("cycle") or 1), s.get("order") or 0))
    goals_by = {}
    for gid, g in pack.get("goals", {}).items():
        goals_by.setdefault(g.get("roadmap_stage"), []).append(gid)
    rows, prev = [], {}
    for s in stages:
        k, cyc, m = s["key"], s.get("cycle") or 1, s.get("minutes")
        gl = goals_by.get(k, [])
        ev = s.get("event")
        role = "목표 점검" if gl else "기준 사건" if ev else "관찰 전용" if m is not None else "미정"
        issues = []
        if m is None and not ev and not gl:
            issues.append({"code": "empty", "text": "시간·기준 사건·목표가 모두 비어 있습니다(근거나 연결을 보강하세요)"})
        if m is not None and cyc in prev and m < prev[cyc][1]:
            issues.append({"code": "regress", "text": f"같은 회차 앞 단계 {prev[cyc][0]}({prev[cyc][1]}분)보다 이른 {m}분입니다",
                           "prev": prev[cyc][0], "prev_minutes": prev[cyc][1]})
        nums = [int(x) for x in _NAME_MIN.findall(str(s.get("name") or ""))]
        if m is not None and nums and any(n != m for n in nums):
            issues.append({"code": "name_conflict", "text": f"이름의 {nums[0]}분과 계획 시간 {m}분이 다릅니다", "name_minutes": nums})
        dls = []
        for gid in gl:
            d = pack["goals"][gid].get("deadline") or {}
            dls.append({"goal": gid, "value": d.get("value"), "unit": d.get("unit")})
        obs = None
        if recs is not None and gl:
            ts = []
            for _k, r in recs:
                for gid in gl:
                    x = r["goals"].get(gid) or {}
                    if x.get("asg", True) and x.get("t") is not None:
                        st0 = (r.get("starts") or {}).get(str(cyc))
                        if st0 is not None:
                            ts.append(x["t"] - st0)
            ts.sort()
            obs = {"n": len(ts), "p50": ts[(len(ts) + 1) // 2 - 1] if ts else None}
        rows.append({"key": k, "name": s.get("name"), "cycle": cyc, "role": role, "planned_minutes": m, "event": ev,
                     "goals": gl, "deadlines": dls, "observed": obs, "issues": issues, "cell": s.get("_ref")})
        if m is not None:
            prev[cyc] = (k, m)
    cnt = lambda code: sum(1 for r in rows if any(i["code"] == code for i in r["issues"]))
    return {"stages": rows, "total": len(rows), "linked": sum(1 for r in rows if r["goals"]), "empty": cnt("empty"),
            "regress": cnt("regress"), "name_conflict": cnt("name_conflict"),
            "note": "계획 시간(엑셀)·마감(성장목표)·관측(표본 최초 달성, 회차 분)을 따로 보인다. 자동으로 채우거나 정렬하지 않는다"}
