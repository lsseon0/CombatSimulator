"""침수 등대 원정 팩 만들기: 설계 데이터(packs/expedition/data/*.csv) + 기존 캠페인(vdf_campaign) → vdf_expedition.

순서
1. 기존 캠페인 사본에 data/base-overlay.csv를 적용한다(전역 ID 치환, 원산지 교정, 현지 수령 자격). 원본 팩 파일과
   원본으로 실행한 과거 결과는 그대로 둔다(원래 버전으로 다시 열 수 있다).
2. wallet/materials/progress.csv로 모든 자원을 공용 재화·지역 재료·진행 지표로 분류한다.
3. 납품 범위(packs/expedition/scope.json)에 든 활동·개조·공용 성장·목표를 activities/growth/shared/goals.csv에서
   더한다. 나머지 행도 같은 형식이므로 범위 목록에 ID를 넣으면 같은 코드로 붙는다.
4. reward_lines.csv·cost_lines.csv는 활동표·투자표를 펼친 같은 거래다. 지급·비용으로 한 번 더 넣지 않고, 두 표가
   일치하는지만 검사한다(불일치면 거절).

모든 수치는 설계 가데이터이며 원작 수치가 아니다.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from .pack import PackError, validate_pack

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "packs" / "expedition" / "data"
SCOPE = ROOT / "packs" / "expedition" / "scope.json"
BASE = ROOT / "packs" / "vdf_campaign.json"
OUT = ROOT / "packs" / "vdf_expedition.json"

REGION_NAMES = {"r1": "물잠긴 나루", "r2": "잿빛 선별장", "r3": "서리 수문", "r4": "침수 등대"}
# 현지 수령 자격을 만드는 활동(base-overlay-notes.txt: R2 광맥 정찰 f_ore 성공 정산에서만 자격 생성)
EARN_SITE = {"r2": ["f_ore"]}
KIND_MAP = {"mission": "mission", "field": "field", "optional": "optional", "boss": "boss", "endgame": "endgame"}
FIRST_WHEN = {"account": "first_success", "cycle": "cycle_first_success"}
OPP_KEYS = ("incoming", "opening", "combo", "stagger", "cast", "charge", "mark", "zone", "ally_incoming", "ally_opening")
EFFECTS = {"set_marker", "followup", "restore", "guard_ally"}
SHARED_SLOT = {"equipment": "weapon_mod", "companion": "ally_order", "camp": "camp"}


def read_csv(name, data=DATA):
    with open(Path(data) / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def amounts(s):
    """'grip_leather:2|hanner:2' → {'grip_leather': 2, 'hanner': 2}."""
    out = {}
    for part in (s or "").split("|"):
        part = part.strip()
        if not part:
            continue
        k, _, n = part.partition(":")
        if not n.strip().lstrip("-").isdigit():
            raise PackError(f"수량 형식 오류: {part}")
        out[k.strip()] = out.get(k.strip(), 0) + int(n)
    return out


def _rename(obj, old, new):
    """사전 키와 문자열 값의 ID를 1:1로 바꾼다(설명 문장은 건드리지 않는다: 문자열 전체가 ID일 때만)."""
    if isinstance(obj, dict):
        return {(new if k == old else k): _rename(v, old, new) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_rename(x, old, new) for x in obj]
    return new if obj == old else obj


def apply_overlay(pack, data=DATA):
    """base-overlay.csv 적용. 각 행을 검사하고 적용 내역을 돌려준다(기존 수량·조건이 다르면 거절)."""
    log = []
    p = copy.deepcopy(pack)
    for row in read_csv("base-overlay.csv", data):
        op, rid, old, new = row["operation"], row["rule_id"], row["legacy_id"], row["target_id"]
        q = int(row["quantity"]) if row["quantity"] else None
        if op == "rename_id":
            if old in p["currencies"]:
                keep = {k: v for k, v in p.items() if k in ("provenance",)}
                p = _rename({k: v for k, v in p.items() if k not in keep}, old, new)
                p.update(keep)
                log.append(f"ID 치환 {old} → {new}")
            else:
                log.append(f"ID 치환 {old} → {new}: 기준 팩에 없음(확장 자료 전용)")
        elif op == "replace_grant_currency":
            r = p["reward_rules"].get(rid)
            if not r or r.get("grant", {}).get(old) != q:
                raise PackError(f"base-overlay: {rid}의 {old} {q}이(가) 기준 팩과 다릅니다")
            r["grant"] = {(new if k == old else k): v for k, v in r["grant"].items()}
            log.append(f"{rid}: {old} {q} → {new} {q} (원산지 {row['origin_region']})")
        elif op == "preserve_grant":
            c = p["claims"].get(rid)
            if not c or c.get("grant", {}).get(new) != q:
                raise PackError(f"base-overlay: {rid}의 {new} {q}이(가) 기준 팩과 다릅니다")
        elif op == "set_claim_earn_site":
            c = p["claims"].get(rid)
            if not c or c.get("grant", {}).get(new) != q:
                raise PackError(f"base-overlay: {rid}의 {new} {q}이(가) 기준 팩과 다릅니다")
            reg = row["origin_region"]
            c["site"] = {"region": reg, "earn_on": list(EARN_SITE[reg]),
                         "note": "그 회차에 현지 활동 성공 정산에서만 미수령 자격 생성, 현재 지역이 수령 지역일 때 묶음 1회 정산"}
            log.append(f"{rid}: {new} {q} 현지 수령({reg}, 자격 활동 {', '.join(EARN_SITE[reg])})")
        elif op == "preserve_global_exchange":
            ex = (p["campaign"].get("exchange") or [{}])[0]
            if ex.get("from") != old or ex.get("to") != new or ex.get("rate") != 10:
                raise PackError("base-overlay: 회차 전환 환전이 기준 팩과 다릅니다")
        else:
            raise PackError(f"base-overlay: 알 수 없는 작업 {op}")
    return p, log


def classify(p, data=DATA):
    rows = read_csv("wallet.csv", data) + read_csv("materials.csv", data) + read_csv("progress.csv", data)
    cur = {}
    for r in rows:
        old = p["currencies"].get(r["resource_id"], {})
        d = {"name": r["name"], "kind": r["resource_type"], "role": r["purpose"]}
        if r["resource_type"] == "material":
            d["origin"] = r["scope_or_origin"]
        if r["resource_type"] == "progress":
            d["spendable"] = False
        if "basis" in old:
            d["basis"] = old["basis"]
        cur[r["resource_id"]] = d
    missing = set(p["currencies"]) - set(cur)
    if missing:
        raise PackError(f"자원 분류에 없는 기준 팩 재화: {sorted(missing)}")
    p["currencies"] = cur
    for r, nm in REGION_NAMES.items():
        p["regions"][r]["name"] = nm


def _lines(rows, key):
    out = {}
    for r in rows:
        out.setdefault(r[key], Counter())
    for r in rows:
        tag = r.get("grant_scope", "cost")
        out[r[key]][(tag, r["resource_id"])] += int(r["quantity"])
    return out


def cross_check(data=DATA):
    """활동표·투자표와 상세 행(reward_lines·cost_lines)이 같은 거래인지 검사. 상세 행은 다시 정산하지 않는다."""
    errs = []
    acts = read_csv("activities.csv", data)
    rl = _lines(read_csv("reward_lines.csv", data), "activity_id")
    mats = {r["resource_id"]: r["scope_or_origin"] for r in read_csv("materials.csv", data)}
    for row in read_csv("reward_lines.csv", data):
        if row["resource_type"] == "material" and (row["material_origin"] != mats.get(row["resource_id"])
                                                    or row["source_region"] != row["material_origin"]):
            errs.append(f"reward_lines {row['activity_id']} {row['resource_id']}: 원산지 불일치")
    for a in acts:
        want = Counter()
        for k, n in amounts(a["repeat_rewards"]).items():
            want[("success", k)] += n
        for k, n in amounts(a["first_rewards"]).items():
            want[(a["first_scope"], k)] += n
        if rl.get(a["activity_id"], Counter()) != want:
            errs.append(f"reward_lines {a['activity_id']}: 활동표 {dict(want)} ≠ 상세 {dict(rl.get(a['activity_id'], {}))}")
    extra = set(rl) - {a["activity_id"] for a in acts}
    errs += [f"reward_lines {x}: 활동표에 없는 활동" for x in sorted(extra)]
    nodes = read_csv("growth.csv", data) + read_csv("shared.csv", data)
    cl = _lines(read_csv("cost_lines.csv", data), "investment_id")
    for n in nodes:
        want = Counter({("cost", k): v for k, v in amounts(n["cost"]).items()})
        if cl.get(n["node_id"], Counter()) != want:
            errs.append(f"cost_lines {n['node_id']}: 투자표 {dict(want)} ≠ 상세 {dict(cl.get(n['node_id'], {}))}")
    extra = set(cl) - {n["node_id"] for n in nodes}
    errs += [f"cost_lines {x}: 투자표에 없는 투자" for x in sorted(extra)]
    if errs:
        raise PackError("설계 데이터 상세 행 불일치:\n  " + "\n  ".join(errs))
    return {"reward_lines": sum(len(v) for v in rl.values()), "cost_lines": sum(len(v) for v in cl.values())}


def _req(min_cycle, milestone, prereq=None):
    rq = [{"type": "cycle", "min": int(min_cycle)}, {"type": "milestone", "milestone": milestone}]
    if prereq:
        rq.append({"type": "invested", "investment": prereq})
    return rq


def add_activity(p, a, patterns):
    cid = a["activity_id"]
    pat = patterns[a["pattern"]]
    p["contents"][cid] = {
        "name": a["name"], "kind": KIND_MAP[a["kind"]], "region": a["region"],
        "minutes": {"success": int(a["success_min"]), "fail": int(a["fail_min"])},
        # 해금: 최소 회차 + 현재 회차 이정표. 회차가 바뀌면 다시 잠기고 그 회차 이정표로 다시 열린다.
        "unlock": _req(a["min_cycle"], a["milestone"]), "cycle_reset": True, "optional": True,
        "opportunities": {k: int(pat[k]) for k in OPP_KEYS if int(pat[k])},
        "interrupt": float(pat["interrupt_probability"]), "pattern": a["pattern"],
        "design": {"action_focus": a["action_focus"], "role": a["design_role"]}, "basis": "virtual",
    }
    p["profiles"]["novice"]["success"][cid] = float(a["novice_p"])
    p["profiles"]["expert"]["success"][cid] = float(a["expert_p"])
    rep = amounts(a["repeat_rewards"])
    if rep:
        p["reward_rules"][f"R/{cid}/repeat"] = {"content": cid, "when": "success", "grant": rep, "basis": "virtual"}
    first = amounts(a["first_rewards"])
    if first:
        if a["first_scope"] not in FIRST_WHEN:
            raise PackError(f"{cid}: first_scope {a['first_scope']}")
        p["reward_rules"][f"R/{cid}/first"] = {"content": cid, "when": FIRST_WHEN[a["first_scope"]], "grant": first,
                                               "basis": "virtual",
                                               "note": "반복 지급과 합산. 실패는 자격을 소모하지 않는다"}


def add_mod(p, n, rule):
    iid = n["node_id"]
    if rule["effect"] not in EFFECTS:
        raise PackError(f"{iid}: 지원하지 않는 개조 효과 {rule['effect']}")
    if n["target_action_id"] not in p["actions"]:
        raise PackError(f"{iid}: 기준 팩에 없는 액션 {n['target_action_id']}")
    md = {"action": n["target_action_id"], "kind": n["kind"], "effect": rule["effect"],
          "trigger": rule["trigger_event"], "window": int(rule["window"]), "resource": rule["native_resource"],
          "param": rule["parameter"], "condition": None if rule["condition"] in ("", "—") else rule["condition"]}
    if n["equip_group"]:
        md["group"] = n["equip_group"]
    p["investments"][iid] = {
        "name": n["name"], "scope": "character", "actor": n["actor_id"],
        "requires": _req(n["min_cycle"], n["milestone"], n["prereq"] or None),
        "cost": amounts(n["cost"]), "effects": [], "mod": md,
        "design": {"trigger": n["trigger"], "effect": n["effect"]}, "basis": "virtual",
    }


def add_shared(p, n, grants):
    iid = n["node_id"]
    inv = {"name": n["name"], "scope": "account", "requires": _req(n["min_cycle"], n["milestone"], n["prereq"] or None),
           "cost": amounts(n["cost"]), "effects": [], "slot": SHARED_SLOT[n["axis"]],
           "design": {"axis": n["axis"], "effect": n["effect"], "metric": n["metric"]}, "basis": "virtual"}
    gs = []
    for g in grants.get(iid, []):
        gs.append({"method": g["grant_method"], "contents": g["required_activity_ids"].split("+"),
                   "region": g["settlement_region"] or None, "grant": {g["resource_id"]: int(g["quantity"])},
                   "limit": g["limit"]})
    if gs:
        inv["grants_on"] = gs
    p["investments"][iid] = inv


def add_goal(p, gid, scope):
    gdef = scope["goals"][gid]
    p["goals"][gid] = gdef


def build(base=None, data=DATA, scope_path=SCOPE):
    """원정 팩 dict와 빌드 기록(적용 내역)을 만든다."""
    base_path = Path(base) if base else BASE
    raw = base_path.read_bytes()
    pack = json.loads(raw)
    scope = json.loads(Path(scope_path).read_text(encoding="utf-8"))
    lines = cross_check(data)
    p, log = apply_overlay(pack, data)
    classify(p, data)
    patterns = {r["pattern_id"]: r for r in read_csv("patterns.csv", data)}
    acts = {r["activity_id"]: r for r in read_csv("activities.csv", data)}
    growth = {r["node_id"]: r for r in read_csv("growth.csv", data)}
    rules = {r["node_id"]: r for r in read_csv("mod_rules.csv", data)}
    shared = {r["node_id"]: r for r in read_csv("shared.csv", data)}
    grants = {}
    for g in read_csv("conditional_grants.csv", data):
        grants.setdefault(g["investment_id"], []).append(g)
    for a in scope["activities"]:
        add_activity(p, acts[a], patterns)
    for n in scope["growth"]:
        add_mod(p, growth[n], rules[n])
    for n in scope["shared"]:
        add_shared(p, shared[n], grants)
    for g in scope["goals"]:
        add_goal(p, g, scope)
    new_invs = scope["growth"] + scope["shared"]
    for name, lst in p["policies"]["investment_priority"].items():
        lst += [i for i in new_invs if i not in lst]
    pol = p["policies"]
    pol["actor_plans"].update(scope["actor_plans"])
    pol["groups"] = scope["groups"]
    p["pack"].update({
        "id": "vdf_expedition", "version": scope["version"],
        "title": "침수 등대 원정(1차 플레이 구간) — 디파잉 페이트 스타일 가데이터",
        "data_notice": "모든 지명·임무·재화·비용·성공률은 이 프로젝트용 창작 가데이터입니다. 원작 수치가 아닙니다.",
    })
    p["provenance"]["expedition"] = {
        "base": str(base_path.relative_to(ROOT)) if base_path.is_relative_to(ROOT) else str(base_path),
        "base_sha256": hashlib.sha256(raw).hexdigest(),
        "data": "packs/expedition/data", "scope": "packs/expedition/scope.json", "delivery": scope["delivery"],
        "overlay": log, "detail_lines_checked": lines,
        "second_delivery": scope.get("second_delivery", {}),
    }
    validate_pack(p)
    return p


def write(path=OUT, **kw):
    p = build(**kw)
    Path(path).write_text(json.dumps(p, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p


# ---------------------------------------------------------------- 집계

def _dist(vals):
    from .growth_batch import _dist as d
    return d(vals)


def aggregate_expedition(pack, results):
    """원정 집계(그룹별): 표본 수, 지역 방문·재방문·플레이 분, 자원 누적 입고 도달 시각, 개조·슬롯 발동,
    목표 달성 시각과 기존 T1 제작 시각."""
    from collections import defaultdict
    out = {"groups": {}}
    by = defaultdict(list)
    for r in results:
        by[r["expedition"]["group"]].append(r)
    regions = list(pack.get("regions") or {})
    mats = {c: d.get("origin") for c, d in pack["currencies"].items() if d.get("kind") == "material"}
    goals_of = {}
    for gid, g in pack["goals"].items():
        if g.get("group"):
            goals_of.setdefault(g["group"], []).append(gid)
    for grp, rs in by.items():
        n = len(rs)
        ex = [r["expedition"] for r in rs]
        reg = {}
        for rg in regions:
            for scope in ("1", "all"):
                v = [sum(x["regions"].get(f"{c}|{rg}", {}).get("visits", 0) for c in ("1",) if scope == "1")
                     if scope == "1" else sum(y["visits"] for k, y in x["regions"].items() if k.endswith(f"|{rg}"))
                     for x in ex]
                m = [sum(y["minutes"] for k, y in x["regions"].items() if (k == f"1|{rg}" if scope == "1" else k.endswith(f"|{rg}")))
                     for x in ex]
                reg.setdefault(rg, {})[scope] = {
                    "visits_mean": sum(v) / n, "revisits_mean": sum(max(0, a - 1) for a in v) / n,
                    "minutes_mean": sum(m) / n, "visited_rate": sum(1 for a in v if a) / n}
        earned = {}
        for c in pack["currencies"]:
            row = {}
            for k in ("1", "2", "4", "6"):
                ts = [x["earned_at"].get(c, {}).get(k) for x in ex]
                ts = [t for t in ts if t is not None]
                if ts:
                    row[k] = {"rate": len(ts) / n, **_dist(ts)}
            if row:
                earned[c] = row
        mods = defaultdict(lambda: defaultdict(float))
        for x in ex:
            for key, st in x["mods"].items():
                cyc, _a, iid = key.split("|")
                if cyc == "1":
                    for k, v in st.items():
                        mods[iid][k] += v / n
        t1 = [x["t1_craft"][0] for x in ex if x.get("t1_craft")]
        goal_times = {}
        for gid in goals_of.get(grp, []):
            ts = [r["goals"][gid]["times"]["achieved"][0] for r in rs if r["goals"][gid]["times"]["achieved"]]
            goal_times[gid] = {"rate_ever": len(ts) / n, **_dist(ts)}
        contents = {c: {"attempts_mean": sum(r["contents"][c]["attempts"] for r in rs) / n,
                        "attempted_rate": sum(1 for r in rs if r["contents"][c]["attempts"]) / n,
                        "minutes_mean": sum(r["contents"][c]["minutes"] for r in rs) / n,
                        "fail_minutes_mean": sum(r["contents"][c].get("fail_minutes", 0) for r in rs) / n}
                    for c, cd in pack["contents"].items() if cd.get("pattern")}
        out["groups"][grp] = {
            "name": (pack["policies"].get("groups") or {}).get(grp, {}).get("name", grp), "n": n,
            "goals": goals_of.get(grp, []), "regions": reg, "earned_at": earned,
            "mods": {k: dict(v) for k, v in mods.items()},
            "t1_craft": {"rate_ever": len(t1) / n, **_dist(t1)}, "goal_times": goal_times,
            "contents": contents,
        }
    out["materials"] = mats
    return out
