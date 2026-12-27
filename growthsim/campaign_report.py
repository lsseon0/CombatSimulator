"""growth-pack/3(캠페인) 집계와 텍스트 보고.

전체 시작 코호트와 각 회차 실제 진입자를 나눠 센다. 보스 클리어율은 성장 달성률을 대신하지 않는다(보조 지표).
모든 액터·수치·회차 규칙은 팩의 가상 데이터다.
"""
from collections import Counter, defaultdict

from .campaign import ACTION_STATUSES, ACTION_STATUS_LABELS, action_status


def _dist(vals):
    vals = sorted(vals)
    if not vals:
        return {"n": 0, "p50": None, "p90": None, "mean": None}
    q = lambda p: vals[min(len(vals) - 1, int(p * (len(vals) - 1) + 0.5))]
    return {"n": len(vals), "p50": q(0.5), "p90": q(0.9), "mean": sum(vals) / len(vals)}


def _rate(k, n):
    return k / n if n else None


def _per_cycle_state(c, cycles):
    """horizontal 기록에서 회차별 조작 액터·동료(그 회차 마지막 상태)와 회차 안에서 써 본 동료."""
    ctrl = {}
    cur = c["control_start"] if "control_start" in c else None
    sw = sorted(c["horizontal"]["controls"], key=lambda x: (x[0], x[1]))
    comp_last, comp_used = {}, defaultdict(set)
    for cyc, _t, comps in c["horizontal"]["companions"]:
        comp_last[cyc] = list(comps)
        comp_used[cyc].update(comps)
    prev_comp = []
    for k in cycles:
        for cyc, _t, a in sw:
            if cyc <= k:
                cur = a
        ctrl[k] = cur
        if k in comp_last:
            prev_comp = comp_last[k]
        else:
            comp_used[k].update(prev_comp)
        comp_last.setdefault(k, prev_comp)
    return ctrl, comp_last, comp_used


def aggregate_campaign(pack, results):
    n = len(results)
    if not n:
        return {"population": 0}
    camp = pack["campaign"]
    maxc = max(r["campaign"]["cycle_reached"] for r in results)
    maxc = max(maxc, camp["max_cycles"])
    cycles = list(range(1, maxc + 1))
    ms_ids = [m["id"] for m in pack["milestones"]]
    out = {"population": n, "max_cycles": camp["max_cycles"], "eval_actor": results[0]["campaign"]["eval_actor"],
           "plan": results[0]["campaign"]["plan"]}
    # 회차 진입·완료 자격 --------------------------------------------------------------------
    cyc_rows = {}
    for k in cycles:
        ent = [r for r in results if str(k) in r["campaign"]["cycles"]]
        ready = [r for r in ent if r["campaign"]["cycles"][str(k)]["ready"] is not None]
        nxt = [r for r in ent if str(k + 1) in r["campaign"]["cycles"]]
        cyc_rows[str(k)] = {
            "entrants": len(ent), "entrant_rate": len(ent) / n,
            "ready": len(ready), "ready_rate_all": len(ready) / n, "ready_rate_entrants": _rate(len(ready), len(ent)),
            "next_entrants": len(nxt), "next_rate_all": len(nxt) / n, "next_rate_ready": _rate(len(nxt), len(ready)),
            "start": _dist([r["campaign"]["cycles"][str(k)]["start"] for r in ent]),
            "to_ready": _dist([r["campaign"]["cycles"][str(k)]["ready"] - r["campaign"]["cycles"][str(k)]["start"]
                               for r in ready]),
        }
    out["cycles"] = cyc_rows
    # 이정표 P00~(회차별, 회차 시작 기준 상대 분) --------------------------------------------------
    mrows = {}
    for k in cycles:
        ent = [r for r in results if str(k) in r["campaign"]["cycles"]]
        row = {}
        for m in ms_ids:
            hit = [r["campaign"]["cycles"][str(k)]["milestones"][m] - r["campaign"]["cycles"][str(k)]["start"]
                   for r in ent if m in r["campaign"]["cycles"][str(k)]["milestones"]]
            row[m] = {"reached": len(hit), "rate_all": len(hit) / n, "rate_entrants": _rate(len(hit), len(ent)),
                      "minutes": _dist(hit)}
        mrows[str(k)] = row
    out["milestones"] = mrows
    out["milestone_names"] = {m["id"]: m["name"] for m in pack["milestones"]}
    out["milestone_regions"] = {m["id"]: m["region"] for m in pack["milestones"]}
    # 액터: 해금·조작·동료·습득 ----------------------------------------------------------------
    actors = pack["actors"]
    arow = {}
    states = []
    for r in results:
        c = r["campaign"]
        ks = [int(x) for x in c["cycles"]]
        states.append((r, _per_cycle_state(c, ks)))
    for a, ad in actors.items():
        un = [r["campaign"]["actors"][a]["unlocked"] for r in results if r["campaign"]["actors"][a]["unlocked"] is not None]
        ctrl_any = sum(1 for _r, (ctrl, _cl, _cu) in states if a in ctrl.values())
        comp_any = sum(1 for _r, (_ctrl, _cl, cu) in states if any(a in v for v in cu.values()))
        acts = [x for x, xd in pack["actions"].items() if xd["actor"] == a]
        nact = lambda r, kind: sum(1 for x in r["campaign"]["actors"][a]["learned"] if pack["actions"][x]["kind"] == kind)
        arow[a] = {"name": ad["name"], "group": ad.get("group"), "representative": ad["archetype"].get("representative"),
                   "unlock_rate": len(un) / n, "unlock_minutes": _dist(un),
                   "control_rate": ctrl_any / n, "companion_rate": comp_any / n,
                   "actives_learned_mean": sum(nact(r, "active") for r in results) / n,
                   "variants_learned_mean": sum(nact(r, "variant") for r in results) / n,
                   "weapon_tier_mean": sum(r["campaign"]["actors"][a]["weapon_tier"] for r in results) / n,
                   "actions": len(acts)}
    out["actors"] = arow
    # 회차별 조작·동료·빌드 분포(수평 경로) -----------------------------------------------------
    horiz = {}
    for k in cycles:
        ctrl, comp, build = Counter(), Counter(), Counter()
        ent = 0
        for r, (ct, cl, _cu) in states:
            if str(k) not in r["campaign"]["cycles"]:
                continue
            ent += 1
            ctrl[ct.get(k)] += 1
            comp["+".join(cl.get(k) or []) or "(없음)"] += 1
            bs = {}
            for cyc, _t, a, b in r["campaign"]["horizontal"]["builds"]:
                if cyc <= k:
                    bs[a] = b
            a = ct.get(k)
            build[bs.get(a) or "(기본)"] += 1
        horiz[str(k)] = {"entrants": ent, "control": dict(ctrl.most_common()), "companions": dict(comp.most_common()),
                         "control_build": dict(build.most_common())}
    out["horizontal_by_cycle"] = horiz
    # 선택 도전·복귀 경로(회차별 클리어율) ------------------------------------------------------
    opt = [c for c, d in pack["contents"].items() if d.get("optional") or d.get("kind") in ("endgame", "boss", "mission")
           or any(cd.get("type") == "cycle" for cd in d.get("unlock", []))]
    orow = {}
    for k in cycles:
        ent = [r for r in results if str(k) in r["campaign"]["cycles"]]
        orow[str(k)] = {c: {"rate_entrants": _rate(sum(1 for r in ent if c in r["campaign"]["cycles"][str(k)]["clears"]),
                                                  len(ent))} for c in opt}
    out["optional_clears"] = orow
    out["optional_names"] = {c: pack["contents"][c]["name"] for c in opt}
    items = {i: {"rate": sum(1 for r in results if i in r.get("records", {}).get("items", {})) / n,
                 "minutes": _dist([r["records"]["items"][i] for r in results if i in r.get("records", {}).get("items", {})])}
             for i in pack.get("items", {})}
    out["items"] = items
    out["actor_unlock_events"] = Counter()
    for r in results:
        for cyc, _t, a, why in r["campaign"]["horizontal"]["actor_unlocks"]:
            out["actor_unlock_events"][f"{a}|{cyc}"] += 1
    out["actor_unlock_events"] = {k: v / n for k, v in out["actor_unlock_events"].items()}
    # 액션 기록 ------------------------------------------------------------------------------
    keys = sorted({k for r in results for k in r["campaign"]["actions"]})
    acts = {}
    for key in keys:
        cyc, role, a, x = key.split("|")
        ev = [r for r in results if r["campaign"]["slots_eval"].get(cyc, 0) > 0]
        tot = Counter()
        st = Counter()
        for r in ev:
            cnt = r["campaign"]["actions"].get(key)
            if cnt:
                tot.update(cnt)
            st[action_status(cnt, True)] += 1
        # 기회 기록 없는 슬롯만 있었던 진입자(기존 기록 재생)는 평가 안 함으로 센다. 진입 직후 관측이 끝나 슬롯이
        # 하나도 없는 표본은 분모에서 뺀다.
        ne = sum(1 for r in results if r["campaign"]["slots_eval"].get(cyc, 0) == 0
                 and r["campaign"]["slots_noopp"].get(cyc, 0) > 0)
        if ne:
            st["not_evaluated"] += ne
        m = len(ev)
        acts[key] = {"cycle": int(cyc), "role": role, "actor": a, "action": x, "kind": pack["actions"][x]["kind"],
                     "name": pack["actions"][x]["name"], "evaluated": m,
                     "mean": {k: v / m for k, v in tot.items()} if m else {},
                     "status": {s: st[s] for s in ACTION_STATUSES if st.get(s)},   # 0인 상태는 생략
                     "success_rate_when_used": _rate(tot["success"], tot["used"])}
    out["actions"] = acts
    out["action_status_labels"] = ACTION_STATUS_LABELS
    eff = Counter()
    for r in results:
        eff.update(r["campaign"]["effects"])
    out["effects_mean"] = {k: v / n for k, v in sorted(eff.items())}
    out["slots"] = {str(k): {"evaluated_mean": sum(r["campaign"]["slots_eval"].get(str(k), 0) for r in results) / n,
                             "no_opportunity_record_mean": sum(r["campaign"]["slots_noopp"].get(str(k), 0)
                                                               for r in results) / n} for k in cycles}
    # 재화 장부(회차별, 진입자 평균) -----------------------------------------------------------
    cur = {}
    for k in cycles:
        ent = [r["campaign"]["currency_by_cycle"][str(k)] for r in results if str(k) in r["campaign"]["currency_by_cycle"]]
        m = len(ent)
        row = {}
        avg = lambda key, c: (sum(e.get(key, {}).get(c, 0) for e in ent) / m) if m else None
        for c in pack["currencies"]:
            # 기초 + 유입 - 지출 + 환전 유입 - 환전 유출 = 회차 말. 회차 종료 보상은 그 회차 유입, 환전은 생산과 따로.
            row[c] = {"opening": avg("opening", c), "inflow": avg("inflow", c), "spend": avg("spend", c),
                      "exchange_in": avg("exchange_in", c), "exchange_out": avg("exchange_out", c),
                      "end": avg("end", c)}
        cur[str(k)] = {"entrants": m, "currencies": row,
                       "balanced_rate": (sum(1 for e in ent if e.get("balanced", True)) / m) if m else None}
    out["currency_by_cycle"] = cur
    ov, ex = Counter(), Counter()
    for r in results:
        ov.update(r["campaign"]["overflow"])
        ex.update(r["campaign"]["exchanged"])
    # 고정 활동 재생에서 후보와 맞지 않은 슬롯(회차·사유별 1인 평균, 겪은 표본 비율)
    mm = Counter()
    hit = 0
    for r in results:
        mc = r["campaign"].get("mismatch_by_cycle") or {}
        hit += 1 if mc else 0
        mm.update(mc)
    out["mismatch_by_cycle"] = {k: v / n for k, v in sorted(mm.items())}
    out["mismatch_runs_rate"] = hit / n
    out["overflow_mean"] = {k: v / n for k, v in sorted(ov.items())}
    out["exchanged_mean"] = {k: v / n for k, v in sorted(ex.items())}
    return _round(out)


def _round(x, nd=4):
    """저장 크기를 줄이려고 평균·비율을 소수 4자리로 반올림한다(판정에는 원값을 쓰지 않는 보고용 집계)."""
    if isinstance(x, float):
        return round(x, nd)
    if isinstance(x, dict):
        return {k: _round(v, nd) for k, v in x.items()}
    if isinstance(x, list):
        return [_round(v, nd) for v in x]
    return x


# ---------------------------------------------------------------- 텍스트 보고

def _pct(x):
    return "-" if x is None else f"{x * 100:.1f}%"


def _m(d):
    return "-" if not d or d.get("p50") is None else f"{d['p50']:.0f}분"


def format_campaign(pack, agg, actor_filter=None):
    """캠페인 집계 텍스트(회차·이정표·액터·액션·수평 경로·재화 장부를 따로)."""
    if not agg or not agg.get("population"):
        return ""
    o = [f"  [회차] 전체 시작 {agg['population']}명. 진입률은 전체 시작자 기준, 완료 자격률은 그 회차 진입자 기준(가상 규칙)"]
    for k, c in agg["cycles"].items():
        o.append(f"    {k}회차: 진입 {c['entrants']} ({_pct(c['entrant_rate'])}) · 완료 자격 {c['ready']} "
                 f"(진입자 {_pct(c['ready_rate_entrants'])}) · 다음 회차 실제 진입 {c['next_entrants']} "
                 f"({_pct(c['next_rate_all'])}) · 시작 P50 {_m(c['start'])} · 완료까지 P50 {_m(c['to_ready'])}")
    o.append("  [이정표] 회차별 도달률(전체/진입자)·회차 시작 기준 P50")
    names = agg["milestone_names"]
    for k, row in agg["milestones"].items():
        if not agg["cycles"][k]["entrants"]:
            continue
        o.append(f"    {k}회차: " + " · ".join(f"{m} {_pct(v['rate_all'])}/{_pct(v['rate_entrants'])} {_m(v['minutes'])}"
                                             for m, v in row.items()))
    o.append("    (" + ", ".join(f"{m} {n}" for m, n in names.items()) + ")")
    o.append("  [액터] 해금률·해금 P50·조작/동료 사용률·습득(액티브/변형) 평균")
    for a, r in agg["actors"].items():
        o.append(f"    {r['name']:<6} {r['representative']:<12} 해금 {_pct(r['unlock_rate'])} {_m(r['unlock_minutes'])} · "
                 f"조작 {_pct(r['control_rate'])} · 동료 {_pct(r['companion_rate'])} · 액티브 {r['actives_learned_mean']:.2f} · "
                 f"변형 {r['variants_learned_mean']:.2f} · 무기 티어 {r['weapon_tier_mean']:.2f}")
    o.append("  [수평 경로] 회차별 조작·동료·조작 빌드(진입자 수)")
    for k, h in agg["horizontal_by_cycle"].items():
        if h["entrants"]:
            o.append(f"    {k}회차: 조작 {h['control']} · 동료 {h['companions']} · 빌드 {h['control_build']}")
    o.append("    선택·복귀 콘텐츠 회차별 클리어율(진입자): " + "; ".join(
        f"{k}회차 " + ", ".join(f"{agg['optional_names'][c]} {_pct(v['rate_entrants'])}" for c, v in row.items())
        for k, row in agg["optional_clears"].items() if agg["cycles"][k]["entrants"]))
    o.append("  [액션 사용] 회차·역할별, 평가 표본 1인 평균(기회/사용/성공) · 상태 분포(사용/미사용/미장착/미습득/기회 없음/평가 안 함)")
    for key, r in agg["actions"].items():
        if actor_filter and r["actor"] not in actor_filter:
            continue
        mn = r["mean"]
        st = r["status"]
        o.append(f"    {r['cycle']}회차 {'조작' if r['role'] == 'player' else '동료'} {r['name']:<14}({r['kind']}) "
                 f"기회 {mn.get('opp', 0):.1f} 사용 {mn.get('used', 0):.1f} 성공 {mn.get('success', 0):.1f} · "
                 + "/".join(str(st.get(k, 0)) for k in ("used", "unused", "not_equipped", "not_learned", "no_opportunity",
                                                         "not_evaluated")))
    o.append("  [재화 장부] 회차별 진입자 평균 기초 +유입 -지출 (환전 +들어옴/-나감) = 회차 말. 회차 종료 보상은 그 회차 유입")
    for k, row in agg["currency_by_cycle"].items():
        if not row["entrants"]:
            continue
        cs = []
        for c, v in row["currencies"].items():
            if not any(v.get(x) for x in ("opening", "inflow", "spend", "exchange_in", "exchange_out", "end")):
                continue
            ex = (f" (환전 +{v.get('exchange_in') or 0:.1f}/-{v.get('exchange_out') or 0:.1f})"
                  if v.get("exchange_in") or v.get("exchange_out") else "")
            cs.append(f"{pack['currencies'][c]['name']} {v.get('opening') or 0:.1f} +{v['inflow']:.1f}/-{v['spend']:.1f}{ex}"
                      f"={v['end']:.1f}")
        bal = row.get("balanced_rate")
        o.append(f"    {k}회차({row['entrants']}명): " + ", ".join(cs)
                 + ("" if bal in (None, 1) else f" · 장부 불일치 표본 {_pct(1 - bal)}"))
    if agg.get("mismatch_by_cycle"):
        o.append(f"  [고정 활동 불일치] 후보에서 맞지 않아 보상·성공·기회를 건너뛴 슬롯(1인 평균), 겪은 표본 "
                 f"{_pct(agg['mismatch_runs_rate'])}: " + ", ".join(f"{k.replace('|', '회차 ')} {v:.1f}"
                                                               for k, v in agg["mismatch_by_cycle"].items()))
    if agg["overflow_mean"]:
        o.append("    재고 상한 초과로 버린 양(1인 평균): " + ", ".join(f"{k} {v:.1f}" for k, v in agg["overflow_mean"].items()))
    if agg["exchanged_mean"]:
        o.append("    회차 전환 환전(1인 평균): " + ", ".join(f"{k} {v:.1f}" for k, v in agg["exchanged_mean"].items()))
    return "\n".join(o)


def _w(s):
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in s)


def _p(s, w):
    return s + " " * max(1, w - _w(s))


def campaign_compare_lines(out, mode, rows, W, lab):
    """비교 보고서의 캠페인 블록: 회차 목표의 진입자 기준 달성률, 회차 진입, 대표 액션 사용, 재화 장부."""
    L = []
    first = rows.get(f"{out['baseline']}|{out['cohorts'][0]}") or next(iter(rows.values()))
    goals = [g for g in out["goals"] if "cycle" in first["goals"].get(g, {})]
    if goals:
        L.append("[회차 목표: 전체 시작자 기준 / 그 회차 실제 진입자 기준 달성률 (진입자 수)]")
        L.append(_p("후보", W) + _p("코호트", 12) + "".join(_p(g, 26) for g in goals))
        for k in out["keys"]:
            for co in out["cohorts"]:
                a = rows[f"{k}|{co}"]
                cells = ""
                for g in goals:
                    ga = a["goals"].get(g)
                    if ga is None:                     # 미도입 참조에는 신규 목표가 없다
                        cells += _p("해당 없음", 26)
                        continue
                    cells += _p(f"{_pct(ga['achievement_rate'])} / {_pct(ga.get('achievement_rate_entrants'))} "
                                f"({ga.get('entrants', '-')})", 26)
                L.append(_p(lab(k), W) + _p(out["cohort_labels"][co], 12) + cells)
        L.append("")
    bgoals = [g for g in goals if "build_ready" in first["goals"][g]]
    for g in bgoals:
        L.append(f"[{g} 빌드: 빌드 준비(투자·습득) / 실용 빌드(준비 + 장비·필수 액션·허용 변형 실제 장착), 진입자 기준 · "
                 "준비했으나 미장착 · 달성 뒤 장착 해제 · 필수 액션 실제 사용(기회 기록 표본)]")
        for k in out["keys"]:
            for co in out["cohorts"]:
                ga = rows[f"{k}|{co}"]["goals"].get(g)
                if ga is None:
                    L.append(_p(lab(k), W) + _p(out["cohort_labels"][co], 12) + "해당 없음(미도입 참조)")
                    continue
                ent = ga.get("entrants") or 0
                L.append(_p(lab(k), W) + _p(out["cohort_labels"][co], 12)
                         + f"준비 {_pct(ga.get('build_ready_rate_entrants'))} / 실용 "
                         f"{_pct(ga['achieved'] / ent if ent else None)} · 미장착 {ga['ready_not_equipped']} · "
                         f"해제 {ga['unequipped_after']} · 사용 {_pct(ga.get('used_rate'))}({ga['used_evaluated']})")
        L.append("")
    camp = {key: r["campaign"] for key, r in rows.items() if r.get("campaign")}
    if not camp:
        return L
    any_c = next(iter(camp.values()))
    cyc = list(any_c["cycles"])
    L.append("[회차 진입: 전체 시작자 중 그 회차에 실제 진입한 비율 · 완료 자격(진입자 기준)]")
    L.append(_p("후보", W) + _p("코호트", 12) + "".join(_p(f"{c}회차", 18) for c in cyc))
    for k in out["keys"]:
        for co in out["cohorts"]:
            c = camp[f"{k}|{co}"]
            L.append(_p(lab(k), W) + _p(out["cohort_labels"][co], 12) + "".join(
                _p(f"{_pct(c['cycles'][x]['entrant_rate'])}/{_pct(c['cycles'][x]['ready_rate_entrants'])}", 18) for x in cyc))
    L.append("")
    # 평가 액터의 대표 액션·변형 사용(회차별, 조작 역할)
    ev = any_c["eval_actor"]
    keys = sorted({key for c in camp.values() for key, r in c["actions"].items()
                   if r["actor"] == ev and r["role"] == "player" and r["kind"] in ("signature", "variant")},
                  key=lambda s: (int(s.split("|")[0]), s))
    if keys:
        L.append(f"[액션 사용: 평가 액터({ev}) 대표 액션·변형, 조작 역할 1인 평균 사용(성공) · 실제 사용 표본 비율]")
        L.append(_p("후보", W) + _p("코호트", 12) + "".join(_p(f"{k.split('|')[0]}회 {any_name(camp, k)}", 24) for k in keys))
        for k in out["keys"]:
            for co in out["cohorts"]:
                c = camp[f"{k}|{co}"]
                cells = ""
                for key in keys:
                    r = c["actions"].get(key)
                    if not r or not r["evaluated"]:
                        cells += _p("-", 24)
                        continue
                    used = r["status"].get("used", 0) / r["evaluated"]
                    cells += _p(f"{r['mean'].get('used', 0):.1f}({r['mean'].get('success', 0):.1f}) {_pct(used)}", 24)
                L.append(_p(lab(k), W) + _p(out["cohort_labels"][co], 12) + cells)
        L.append("")
    focus = out["spec"].get("focus_currencies") or []
    if focus:
        L.append("[재화 장부: 회차별 진입자 평균 기초→회차 말 잔액(그 회차 유입). 회차 종료 보상은 그 회차, 환전은 유입과 따로]")
        for cur in focus:
            L.append(f"  {out['currency_names'].get(cur, cur)}")
            for k in out["keys"]:
                for co in out["cohorts"]:
                    c = camp[f"{k}|{co}"]
                    cells = []
                    for x in cyc:
                        row = c["currency_by_cycle"][x]
                        v = row["currencies"].get(cur) if row["entrants"] else None
                        cells.append("-" if not v else f"{v.get('opening') or 0:.0f}→{v['end']:.1f}(+{v['inflow']:.1f})")
                    over = sum(v for kk, v in c["overflow_mean"].items() if kk.endswith("|" + cur))
                    exch = sum(v for kk, v in c["exchanged_mean"].items() if f"|{cur}|" in kk or kk.endswith("|" + cur))
                    extra = (f" · 상한 초과 {over:.1f}" if over else "") + (f" · 환전 {exch:.1f}" if exch else "")
                    L.append("    " + _p(lab(k), W) + _p(out["cohort_labels"][co], 12) + " | ".join(cells) + extra)
        L.append("")
    return L


def any_name(camp, key):
    for c in camp.values():
        if key in c["actions"]:
            return c["actions"][key]["name"].split(":")[0]
    return key
