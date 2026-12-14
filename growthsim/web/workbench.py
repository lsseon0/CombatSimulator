"""브라우저 작업대 보조 계산: 연결 관계·검증 문제, 지급 정책표(웹 열), 비교 CSV, 재화 장부 보기, 재현 묶음.

엔진 계산을 다시 하지 않는다. 팩 정의와 엔진이 낸 집계(growth_compare 결과)를 다른 모양으로 보일 뿐이다.
"""
from __future__ import annotations

import csv
import io

from ..growth_table import policy_rows
from ..pack import describe

# ------------------------------------------------------------------ 연결 관계·검증 문제


def _grants(rule):
    gs = [rule.get("grant", {})] + rule.get("sequence", []) + [rule.get("then", {})]
    out = {}
    for g in gs:
        for c, n in g.items():
            out[c] = max(out.get(c, 0), n)
    return out


def _cond_refs(conds, out, path):
    """조건 목록 안의 참조(콘텐츠·이정표·투자·재화·액션)를 (종류, ID, 경로)로 모은다."""
    for i, c in enumerate(conds or []):
        p = f"{path}[{i}]"
        t = c.get("type")
        if t == "any":
            _cond_refs(c.get("of"), out, f"{p}.of")
            continue
        for key, kind in (("content", "content"), ("milestone", "milestone"), ("investment", "investment"),
                          ("currency", "currency"), ("action", "action"), ("item", "item"), ("actor", "actor")):
            if key in c:
                out.append((kind, c[key], p))


def links(pack):
    """엔티티별 공급처·사용처·참조. 브라우저의 「연결」 표시와 검증 문제 목록이 쓴다."""
    cur = {c: {"suppliers": [], "consumers": [], "conditions": []} for c in pack["currencies"]}
    contents = {c: {"rules": [], "unlocks": [], "used_by": []} for c in pack["contents"]}
    invs = {i: {"goals": [], "unlocks": [], "requires": [], "priority": []} for i in pack["investments"]}
    actions = {x: {"taught_by": [], "builds": [], "goals": []} for x in pack.get("actions", {})}
    goals = {}
    for rid, r in pack["reward_rules"].items():
        for c, n in _grants(r).items():
            if c in cur:
                cur[c]["suppliers"].append({"kind": "reward_rule", "id": rid, "content": r["content"], "amount": n,
                                            "when": r["when"], "path": f"reward_rules.{rid}"})
        if r["content"] in contents:
            contents[r["content"]]["rules"].append(rid)
    for cid, c in pack.get("claims", {}).items():
        for k, n in c.get("grant", {}).items():
            if k in cur:
                cur[k]["suppliers"].append({"kind": "claim", "id": cid, "amount": n, "path": f"claims.{cid}"})
    for e in (pack.get("campaign") or {}).get("exchange", []):
        if e.get("to") in cur:
            cur[e["to"]]["suppliers"].append({"kind": "exchange", "id": f"{e['from']}→{e['to']}", "amount": 1,
                                              "path": "campaign.exchange", "note": "환전(비교 옵션)"})
        if e.get("from") in cur:
            cur[e["from"]]["consumers"].append({"kind": "exchange", "id": f"{e['from']}→{e['to']}",
                                                "amount": e.get("rate"), "path": "campaign.exchange"})
    for iid, inv in pack["investments"].items():
        for c, n in inv.get("cost", {}).items():
            if c in cur and n:
                cur[c]["consumers"].append({"kind": "investment", "id": iid, "amount": n, "path": f"investments.{iid}.cost.{c}"})
        b = (inv.get("chance") or {}).get("boost")
        if b and b.get("currency") in cur:
            cur[b["currency"]]["consumers"].append({"kind": "boost", "id": iid, "amount": 1,
                                                     "path": f"investments.{iid}.chance.boost"})
        refs = []
        _cond_refs(inv.get("requires"), refs, f"investments.{iid}.requires")
        for kind, x, p in refs:
            if kind == "investment" and x in invs:
                invs[x]["unlocks"].append(iid)
                invs[iid]["requires"].append(x)
            elif kind == "content" and x in contents:
                contents[x]["used_by"].append({"kind": "investment", "id": iid, "path": p})
            elif kind == "currency" and x in cur:
                cur[x]["conditions"].append({"kind": "investment", "id": iid, "path": p})
        for x in inv.get("teaches", []):
            if x in actions:
                actions[x]["taught_by"].append(iid)
    for k, lst in pack["policies"].get("investment_priority", {}).items():
        for pos, iid in enumerate(lst):
            if iid in invs:
                invs[iid]["priority"].append({"list": k, "position": pos + 1, "of": len(lst)})
    for cid, c in pack["contents"].items():
        refs = []
        _cond_refs(c.get("unlock"), refs, f"contents.{cid}.unlock")
        for kind, x, p in refs:
            if kind == "content" and x in contents:
                contents[x]["unlocks"].append(cid)
    for bid, bd in (pack.get("builds") or {}).items():
        for x in bd.get("actives", []) + bd.get("variants", []):
            if x in actions:
                actions[x]["builds"].append(bid)
    for gid, g in pack["goals"].items():
        chain, todo = [], list(g["required_investments"])
        while todo:
            x = todo.pop()
            if x in chain or x not in pack["investments"]:
                continue
            chain.append(x)
            todo += [c["investment"] for c in pack["investments"][x].get("requires", []) if c.get("type") == "invested"]
        for x in g["required_investments"]:
            if x in invs:
                invs[x]["goals"].append(gid)
        refs = []
        _cond_refs((g["target"].get("all") if g["target"].get("type") == "conditions" else []), refs,
                   f"goals.{gid}.target.all")
        for kind, x, _p in refs:
            if kind == "action" and x in actions:
                actions[x]["goals"].append(gid)
        costs = {}
        for x in chain:
            for c, n in pack["investments"][x].get("cost", {}).items():
                costs[c] = costs.get(c, 0) + n
        goals[gid] = {"chain": chain, "cost": costs,
                      "suppliers": {c: [s["id"] for s in cur[c]["suppliers"]] for c in costs if c in cur}}
    return {"currencies": cur, "contents": contents, "investments": invs, "actions": actions, "goals": goals}


def issues(pack, ln=None):
    """엔진 검증을 통과한 팩의 설계 경고: 사용처 없는 재화, 지급 규칙 없는 선택 콘텐츠, 어떤 목표에도 닿지 않는 신규 투자."""
    ln = ln or links(pack)
    out = []
    for c, d in ln["currencies"].items():
        spendable = pack["currencies"][c].get("spendable", True)
        if spendable and not d["consumers"] and not d["conditions"]:
            out.append({"level": "warning", "code": "no_consumer", "message": f"재화 {c}({pack['currencies'][c]['name']}): 사용처 없음"
                        " (이 재화를 비용·조건으로 쓰는 투자가 없습니다)", "paths": [f"currencies.{c}"]})
        if not d["suppliers"]:
            out.append({"level": "warning", "code": "no_supplier", "message": f"재화 {c}({pack['currencies'][c]['name']}): 지급처 없음",
                        "paths": [f"currencies.{c}"]})
    for cid, d in ln["contents"].items():
        if pack["contents"][cid].get("optional") and not d["rules"]:
            out.append({"level": "warning", "code": "no_reward", "message": f"선택 콘텐츠 {cid}: 지급 규칙 없음",
                        "paths": [f"contents.{cid}"]})
        for prof, pd in pack["profiles"].items():
            if cid not in pd.get("success", {}):
                out.append({"level": "warning", "code": "no_profile",
                            "message": f"콘텐츠 {cid}: 프로필 {prof}의 성공률이 없습니다(엔진 기본값 사용)",
                            "paths": [f"profiles.{prof}.success"]})
    return out


# ------------------------------------------------------------------ 지급 정책표(웹 열)

NA = "해당 없음"                                   # 이 행에 적용 대상이 없는 값(없음·0과 구분)
WB_COLUMNS = [("purpose", "목적"), ("currency", "재화 ID"), ("currency_name", "재화"), ("source", "지급처"),
              ("source_id", "지급 규칙·수령 ID"), ("trigger", "발동 조건"), ("amount", "회당 수량"),
              ("scope", "지급 범위"), ("binding", "귀속"), ("reset", "리셋"), ("cap", "상한"),
              ("goals", "관련 목표"), ("sinks", "사용처(투자 ID 비용)"), ("change", "기준 대비 변경")]


def policy_table(pack, base=None):
    """growth_table.policy_rows에 목적·발동 조건·지급 범위·귀속·리셋·상한·관련 목표를 붙인다(팩 정의에서 읽음)."""
    rows = policy_rows(pack, base)
    ln = links(pack)
    caps = (pack.get("campaign") or {}).get("inventory_caps") or {}
    cap_on = bool((pack["policies"]["defaults"].get("options") or {}).get("inventory_cap"))
    is_camp = bool(pack.get("campaign"))
    out = []
    for r in rows:
        cur = r["currency"]
        rule = pack["reward_rules"].get(r["source_id"])
        claim = pack.get("claims", {}).get(r["source_id"])
        content = pack["contents"].get(rule["content"]) if rule else None
        gl = [f"{g}({pack['goals'][g]['name']})" for g, d in ln["goals"].items() if cur in d["cost"]]
        purpose = pack["currencies"].get(cur, {}).get("role") or r["role"]
        if rule:
            scope = {"success": "성공마다", "first_success": "계정 최초 성공 1회", "success_count_after": "조건 뒤 n번째 성공 1회",
                     "cycle_first_success": "회차마다 첫 성공 1회"}.get(rule["when"], rule["when"])
            lim = rule.get("limit")
            if lim:
                scope += f" · 상한 {lim.get('count')}회/{lim.get('period', lim.get('scope', ''))}"
            reset = ("회차 초기화 콘텐츠(클리어·해금 리셋)" if content and content.get("cycle_reset") else "리셋 없음(다회차 유지)") \
                if is_camp else "리셋 없음"
            if rule["when"] == "cycle_first_success":
                reset = "회차마다 다시 받음"
        elif claim:
            scope = "회차마다 1회" if claim.get("limit") == "cycle" else "계정 1회"
            reset = "회차마다 다시 받음" if claim.get("limit") == "cycle" else "리셋 없음"
        else:
            scope, reset = NA, NA                    # 지급처가 없는 행(사용처만 있는 재화 등)
        cap = NA                                     # 아이템: 재고 상한이 적용되지 않음
        if cur in caps:
            cap = f"재고 {caps[cur]}" + ("" if cap_on else " (비교 옵션, 기본 끔)")
        elif cur in pack["currencies"]:
            cap = "없음"
        is_item = cur in pack.get("items", {})
        sinks = r["sinks"]
        if not sinks:
            cd = pack["currencies"].get(cur)
            sinks = (f"{NA}(누적 기록·지출 불가)" if cd is not None and cd.get("spendable") is False
                     else "사용처 없음" if cd is not None else "조건으로만 씀(소모 안 함)" if is_item else NA)
        binding = ("계정 보유(중복 지급 안 함)" if is_item else "계정 공유 재고(모든 액터)" if is_camp else "계정")
        out.append({**r, "purpose": purpose, "trigger": f"{r['kind']}: {r['condition']}" if r["kind"] != "-" else NA,
                    "scope": scope, "binding": binding if (rule or claim) else NA,
                    "reset": reset, "cap": cap, "goals": "; ".join(gl) or "없음", "sinks": sinks})
    return out


def to_csv(rows, columns):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([lab for _k, lab in columns])
    for r in rows:
        w.writerow(["" if r.get(k) is None else r.get(k) for k, _l in columns])
    return "﻿" + buf.getvalue()                       # 엑셀 한글 표시용 BOM


# ------------------------------------------------------------------ 재화 장부(기대·실제 유입)

def ledger(pack, agg, cohort):
    """재화별: 성공당 지급, 분당 기대 유입(코호트 성공률·성공/실패 시간), 실제 실행 유입, 사용처 지출, 기초·기말."""
    prof = pack["profiles"][pack["cohorts"][cohort]["profile"]]
    cs_all = agg["currency_stats"]
    out = {}
    for cur, cs in cs_all.items():
        if cur not in pack["currencies"]:
            continue
        srcs = []
        for rid, r in pack["reward_rules"].items():
            per = _grants(r).get(cur)
            if not per:
                continue
            ct = pack["contents"][r["content"]]
            p = prof.get("success", {}).get(r["content"])
            ms, mf = ct["minutes"]["success"], ct["minutes"]["fail"]
            exp = (p * per / (p * ms + (1 - p) * mf)) if (p is not None and r["when"] == "success") else None
            st = agg["contents"].get(r["content"], {})
            att, suc = st.get("attempts_mean", 0), st.get("success_mean", 0)
            minutes = suc * ms + (att - suc) * mf
            got = cs["sources"].get(rid, 0)
            srcs.append({"id": rid, "content": r["content"], "content_name": ct["name"], "when": r["when"],
                         "per_success": per, "p_success": p, "minutes": {"success": ms, "fail": mf},
                         "expected_per_minute": exp, "actual_mean": got, "attempts_mean": att, "success_mean": suc,
                         "content_minutes_mean": minutes, "actual_per_minute": (got / minutes) if minutes else None})
        other = {k: v for k, v in cs["sources"].items() if k not in pack["reward_rules"]}
        sinks = [{"id": k, "name": pack["investments"].get(k, {}).get("name", "환전" if k == "@exchange" else k),
                  "cost": pack["investments"].get(k, {}).get("cost", {}).get(cur), "spend_mean": v}
                 for k, v in cs["sinks"].items()]
        out[cur] = {"name": pack["currencies"][cur]["name"], "opening": cs["opening"], "inflow": cs["inflow"],
                    "spend": cs["spend"], "end": cs["end"], "sources": srcs, "other_sources": other, "sinks": sinks,
                    "short_by_goal": cs["short_by_goal"],
                    "reconcile_mean": cs["opening"]["mean"] + cs["inflow"]["mean"] - cs["spend"]["mean"] - cs["end"]["mean"]}
    camp = agg.get("campaign") or {}
    return {"currencies": out, "by_cycle": camp.get("currency_by_cycle"), "overflow": camp.get("overflow_mean"),
            "exchanged": camp.get("exchanged_mean"), "concentration": agg["concentration"]}


# ------------------------------------------------------------------ 비교 CSV

CMP_COLUMNS = [("kind", "구분"), ("mode", "모드"), ("candidate", "후보"), ("label", "후보 이름"), ("cohort", "코호트"),
               ("item", "항목"), ("item_name", "항목 이름"), ("value", "값"), ("value2", "값2"), ("note", "비고")]


def _pct(x):
    return "" if x is None else f"{x * 100:.1f}%"


def compare_rows(doc):
    """핵심 비교 수치: 목표별 달성률(전체 시작·진입자), 기준·참조 대비 차이, 재화 부족률·기말 분위, 시간 집중, 판정."""
    rows = []
    ref_goals = set()
    for key, agg in doc["results"].get("linked", doc["results"].get("fixed_activity", {})).items():
        if key.startswith("@reference|"):
            ref_goals = set(agg["goals"])
    for mode, cells in doc["results"].items():
        for key, agg in cells.items():
            k, co = key.split("|")
            lab = doc["labels"].get(k, k)
            dl = doc["deltas"].get(f"{mode}|{key}", {})
            if k == "@reference":
                for gid in doc["goals"]:
                    if gid not in agg["goals"]:
                        rows.append({"kind": "목표", "mode": mode, "candidate": k, "label": lab, "cohort": co, "item": gid,
                                     "item_name": doc["goal_labels"].get(gid, gid), "value": "해당 없음",
                                     "value2": "해당 없음", "note": "미도입 참조에는 이 목표가 없다(신규 기능 지표)"})
            for gid, g in agg["goals"].items():
                vr = dl.get(gid, {}).get("vs_reference")
                vr_txt = _pct(vr) if vr is not None else ("해당 없음" if gid not in ref_goals and "@reference" in doc["keys"]
                                                          else "")
                rows.append({"kind": "목표", "mode": mode, "candidate": k, "label": lab, "cohort": co, "item": gid,
                             "item_name": g["name"], "value": _pct(g["achievement_rate"]),
                             "value2": _pct(g.get("achievement_rate_entrants")),
                             "note": (f"진입자 {g.get('entrants')}명; " if "entrants" in g else "") +
                                     f"관측 중단 {g['status'].get('censored', 0)}; 기준 대비 {_pct(dl.get(gid, {}).get('vs_baseline'))}"
                                     f"; 미도입 참조 대비 {vr_txt or '-'}"})
            for cur, cs in agg["currency_stats"].items():
                if not (cs["inflow"]["mean"] or cs["spend"]["mean"]):
                    continue
                short = "; ".join(f"{gid} {_pct(s['rate'])}" for gid, s in cs["short_by_goal"].items() if s["count"])
                rows.append({"kind": "재화", "mode": mode, "candidate": k, "label": lab, "cohort": co, "item": cur,
                             "item_name": doc["currency_names"].get(cur, cur),
                             "value": f"기말 P10/P50/P90 {cs['end']['p10']}/{cs['end']['p50']}/{cs['end']['p90']}",
                             "value2": f"유입 평균 {cs['inflow']['mean']:.2f} · 지출 평균 {cs['spend']['mean']:.2f}",
                             "note": f"목표 기한 부족률: {short or '없음'}"})
            c = agg["concentration"]
            rows.append({"kind": "시간 집중", "mode": mode, "candidate": k, "label": lab, "cohort": co, "item": c["top"],
                         "item_name": doc["content_names"].get(c["top"], c["top"]), "value": _pct(c["top_share"]),
                         "value2": "; ".join(f"{x} {_pct(v)}" for x, v in c.get("focus", {}).items()), "note": "최다 시간 콘텐츠 비중"})
    acc = doc.get("acceptance") or {}
    for k, v in (acc.get("candidates") or {}).items():
        miss = "; ".join(f"{x['rule']}/{x['cohort']} {x.get('value')}" for x in v["fails"][:6])
        rows.append({"kind": "판정", "mode": ",".join(acc.get("modes", [])), "candidate": k, "label": doc["labels"].get(k, k),
                     "cohort": "", "item": v["verdict"], "item_name": {"pass": "통과", "fail": "불통과", "hold": "보류"}[v["verdict"]],
                     "value": f"{v['evaluated']}/{v['required']}", "value2": "", "note": miss})
    return rows


# ------------------------------------------------------------------ 엔티티 정의(후보에만 있는 것 포함)

def entity(pack, kind, eid):
    coll = {"goal": "goals", "currency": "currencies", "content": "contents", "investment": "investments",
            "action": "actions", "reward_rule": "reward_rules"}.get(kind)
    if not coll or eid not in (pack.get(coll) or {}):
        return None
    d = pack[coll][eid]
    ln = links(pack)
    rel = {"goals": ln["goals"].get(eid), "currencies": ln["currencies"].get(eid), "contents": ln["contents"].get(eid),
           "investments": ln["investments"].get(eid), "actions": ln["actions"].get(eid)}.get(coll)
    desc = None
    if kind == "content":
        desc = [describe(c, pack) for c in d.get("unlock", [])]
    elif kind == "investment":
        desc = [describe(c, pack) for c in d.get("requires", [])]
    elif kind == "goal" and d["target"].get("type") == "conditions":
        desc = [describe(c, pack) for c in d["target"]["all"]]
    return {"kind": kind, "id": eid, "definition": d, "links": rel, "conditions": desc}
