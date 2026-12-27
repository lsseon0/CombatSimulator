"""41차 시험 공용 준비물. 기대값은 여기서 계산하지 않는다(손계산 값은 각 시험에 상수로 둔다)."""
import copy
import json
from pathlib import Path

from growthsim import wbrun
from growthsim.workbook import compile_rows, source_tables

ROOT = Path(__file__).resolve().parent.parent
ECON = ROOT / "packs" / "workbook" / "last_light_economy_41.xlsx"
EXP39 = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


def econ_source():
    data = ECON.read_bytes()
    res = wbrun.compile_source(data)
    combat = wbrun.combat_for(res["info"])
    return data, res, combat, source_tables(data, combat)


def hand_tables(minutes=60, stages=((1, 20, 15), (2, 40, 15), (3, 60, 15)), tick_min=10, tick_qty=10,
                cycles=1, linger=0, carry_item=None, carry_growth=None):
    """손계산 경제: 시작 골드 0, 콘텐츠 하나(10분 성공마다 골드 +10), 성장 대상 하나(단계별 시각·골드 비용).
    전투 기반은 캐릭터 한 명·장착 묶음 없음으로 줄인다(경제만 본다). 반환 (표, 전투 기반)."""
    data, res, combat, T0 = econ_source()
    c = copy.deepcopy(combat)
    a = c["actors"]["guard_sword"]
    a["unlock"] = []
    c["actors"] = {"guard_sword": a}
    c["actions"] = {k: v for k, v in c["actions"].items() if v.get("actor") == "guard_sword"}
    c["builds"] = {}
    c["party"] = {"active_slots": 1, "companion_slots": 0, "companion_requires": [], "companion_weight": 0}
    T = {k: [] for k in T0}
    for k in ("info", "items", "regions", "cohorts", "levels", "gear"):
        T[k] = copy.deepcopy(T0.get(k) or [])
    prof = copy.deepcopy(T0["profiles"][0])
    prof.update({k: 1.0 for k in prof if k.startswith("rate:")})
    T["profiles"] = [prof]
    base = T0["contents"][0]
    T["contents"] = [{"key": "tick", "order": 1, "name": "채집", "kind": base["kind"], "region": base.get("region"),
                      "success_min": tick_min, "fail_min": tick_min, "profile": prof["key"]}]
    T["rewards"] = [{"rule": "R/tick", "order": 1, "source": "content", "source_key": "tick", "event": "success",
                     "item": "hanner", "qty": tick_qty}]
    T["growth_systems"] = [{"key": "buy", "order": 1, "name": "구매", "cls": "other", "scope": "account", "enabled": True,
                            "inv_order": 1, "carry": "keep", "effects_on": False}]
    T["growth_targets"] = [{"key": "slot", "order": 1, "system": "buy", "name": "구매 슬롯", "start": 0,
                            "max": len(stages)}]
    T["growth_stages"] = [{"target": "slot", "stage": s, "minutes": m} for s, m, _q in stages]
    T["costs"] = [{"growth": "slot", "stage": s, "item": "hanner", "qty": q} for s, _m, q in stages]
    T["conditions"] = [{"owner": "campaign", "owner_key": "campaign", "field": "complete_when", "seq": 1,
                        "type": "cleared", "ref": "tick"}]
    keep = {"reward_plans", "policies.choice", "policies.investment_timing", "policies.defaults", "investment_priority.names",
            "profiles.novice", "profiles.expert", "levels"}
    T["settings"] = [copy.deepcopy(r) for r in T0["settings"] if r["field"] in keep]
    for r in T["settings"]:
        if r["field"] == "policies.defaults":
            r["value"] = dict(r["value"], actor_plan="solo", evaluation_actor="guard_sword", max_cycles=cycles,
                              auto_next_cycle=cycles > 1, cycle_linger_minutes=linger)
    T["settings"] += [{"field": "campaign", "value": {"max_cycles": cycles}},
                      {"field": "policies.actor_plans", "value": {"solo": {"1": {"control": "guard_sword", "companions": [],
                                                                                  "builds": {}}}}},
                      {"field": "policies.simulation_minutes", "value": minutes}]
    if carry_item:
        for r in T["items"]:
            if r.get("key") == "hanner":
                r["carry"] = carry_item
    if carry_growth:
        T["growth_systems"][0]["carry"] = carry_growth
    for r in T["cohorts"]:
        r["session"] = 600
    return T, c


def hand_pack(**kw):
    T, c = hand_tables(**kw)
    r = compile_rows(T, c)
    if r["pack"] is None:
        raise AssertionError([e["message"] for e in r["errors"]][:5])
    return r["pack"]
