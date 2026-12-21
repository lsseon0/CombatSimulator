"""마영전 KR 90~115 실행용 엑셀 원본(packs/workbook/heroes_kr_90_115.xlsx)과 전투 기반(재생 모드)을 만든다.

- 보상·비용·교환비는 공식 DB(data/heroes_kr/seeds → SQLite)에서 그대로 읽는다. 엑셀의 근거 칸에 문서·표·행을 적는다.
- 앱 엔진은 확률 성공을 다루지 않으므로 성공 확률 100%인 강화 단계만 성장 단계로 넣는다(그 밖의 단계는
  growthsim/heroes_kr/ledger.py 확률 원장으로 검산). 전투는 모델링하지 않는다(재생 모드: 성공률 1, 방해 0).
- 콘텐츠 소요 분·시작 보유는 공식값이 아니다: 「SCENARIO 가정」「FIXTURE 입력」으로 표시하고 엑셀에서 바꾼다.
- 기존 가상 팩(마지막 등대)과 섞지 않는다. 별도 파일·별도 전투 기반.

실행: PYTHONPATH=. python tools/heroes46/build_pack.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim.heroes_kr import db as HDB  # noqa: E402
from growthsim.workbook import compile_book, write_source  # noqa: E402

WB = ROOT / "packs" / "workbook"
OUT = WB / "heroes_kr_90_115.xlsx"
COMBAT = WB / "combat_heroes_kr_46.json"
STAMP = datetime(2026, 12, 20, tzinfo=timezone.utc)
ASSUME = "SCENARIO 가정(공식값 아님, 엑셀에서 수정)"
FIXTURE = "FIXTURE 입력(지시서 검산 시작 보유, 공식값 아님)"

# 앱에 넣는 액세서리 강화 대상(레벨). 단계는 DB에서 성공 확률 100%인 연속 단계만.
ACC_LEVELS = (90, 100, 105, 110, 115)
# 앱 엔진은 결제 가능한 성장을 모두 산다. 한 캐릭터가 같은 부위 액세서리 여러 개를 동시에 강화하는 것처럼 보이지 않게,
# 실행 팩의 성장 대상은 검산 시나리오가 장착한 장비(FIXTURE: 100레벨)와 R07의 115레벨로 한정한다.
# 나머지 레벨의 전체 비용·확률은 DB와 품질 엑셀에 그대로 있다.
EQUIPPED = (100, 115)
# 콘텐츠 1회 소요 분(가정)
MINUTES = {"start": 1, "tower5": 10, "orna": 15}


def combat_base():
    return {
        "format": "combat-base/1",
        "source": {"pack": "heroes_kr_46", "version": "46.0.0"},
        "stats": {"attack": {"name": "공격", "lines": {"none": "미모델"}},
                  "survival": {"name": "생존", "lines": {"none": "미모델"}}},
        "slots": {"weapon": {"name": "무기"}},
        "opportunity_types": {"incoming": {"name": "미모델", "side": "player"}},
        "actors": {"mercenary": {"name": "용병(전투 미모델)", "group": "start",
                                 "archetype": {"style": "재생 모드", "representative": "전투 미모델"},
                                 "resources": {}, "basis": "replay_placeholder", "start_choice": True, "unlock": []}},
        "actions": {"mercenary.none": {"name": "전투 미모델", "actor": "mercenary", "kind": "signature", "initial": True,
                                       "trigger": "incoming", "produces": [], "category": "attack", "effect": "none",
                                       "basis": "replay_placeholder"}},
        "builds": {"mercenary.b0": {"name": "전투 미모델", "actor": "mercenary", "default": True, "actives": [],
                                    "variants": [], "practical": [], "equip": {}}},
        "party": {"active_slots": 1, "companion_slots": 0, "companion_requires": [], "companion_weight": 0,
                  "note": "전투 미모델(재생 모드)"},
        "combat": {"stat_bonus_per_point": 0, "min_rate": 1.0, "max_rate": 1.0,
                   "note": "마영전 전투는 모델링하지 않는다. 콘텐츠 성공률 1(재생 모드)"},
        "observation": {"max_sessions": 10, "min_minutes": 60, "note": "재생 모드 관측(가정)"},
        "calendar": {"sessions_per_day": 1, "days_per_week": 7},
        "provenance": {"legend": {"official": "마영전 공식 공개 자료(문서·표·행 근거)",
                                  "scenario": "실험 가정(공식값 아님)", "fixture": "검산용 고정 입력",
                                  "replay_placeholder": "엔진 구조용 자리표시(전투 미모델)"},
                       "official_rules": [], "requested_structure": ["마영전 KR 라이브 90~115, 기준일 2026-12-20 KST"],
                       "unsupported": ["확률 강화 단계·확률 상자·전리품 수량은 앱 엔진에 넣지 않음(원장 검산기 사용)",
                                       "레벨별 필요 경험치 미공개 → 레벨 진행 미모델"]},
        "_profiles": {"replay": {"name": "재생(성공 고정)"}},
        "_priorities": ["official_order"],
    }


EXCLUDED = []


def q1(conn, sql, *a):
    r = conn.execute(sql, a).fetchall()
    if len(r) != 1:
        raise SystemExit(f"DB 조회 결과 {len(r)}건: {sql} {a}")
    return r[0]


def build():
    conn = HDB.connect()
    HDB.install(conn)
    rev = HDB.load_revision(conn)["rev_id"]
    name = dict(conn.execute("SELECT item_id, name FROM master_items WHERE rev_id=?", (rev,)).fetchall())
    used = {}

    def it(nm):
        iid = next(k for k, v in name.items() if v == nm)
        used[nm] = iid
        return iid

    combat = combat_base()
    T = {k: [] for k in ("info", "roadmap", "goals", "play_goals", "items", "regions", "milestones", "contents",
                         "profiles", "rewards", "claims", "growth", "costs", "effects", "growth_systems",
                         "growth_targets", "growth_stages", "conditions", "gear", "levels", "cohorts", "settings",
                         "pol_types", "pol_stages", "pol_plans", "alloc", "exceptions", "invest_policies",
                         "experiments", "exp_vars", "obs_times")}
    T["regions"] = [{"key": "kr", "order": 1, "name": "콜헨 · 전투 출정"}]
    T["profiles"] = [{"key": "replay", "order": 1, "name": "재생(성공 고정)", "interrupt": 0, "rate:replay": 1,
                      "opp:incoming": 0}]
    # 앱 실행기의 비교군 키(novice_25·expert_25·novice_50·expert_50)를 그대로 쓰되 전투 가정은 넣지 않는다:
    # 네 비교군 모두 재생 프로필(성공 고정·중단 0)이고 다른 것은 세션 길이뿐이다.
    T["cohorts"] = [{"key": k, "order": i, "label": f"재생·{m}분({k})", "profile": "replay", "session": m}
                    for i, (k, m) in enumerate((("novice_25", 25), ("expert_25", 25), ("novice_50", 50),
                                                ("expert_50", 50)), 1)]
    T["milestones"] = [{"key": "M0", "order": 1, "name": "시작 보유 확인", "region": "kr"},
                       {"key": "M1", "order": 2, "name": "미혹의 탑 보통 5층 완료", "region": "kr"}]
    T["conditions"] += [
        {"owner": "milestones", "owner_key": "M0", "field": "when", "seq": 1, "type": "cleared", "ref": "start"},
        {"owner": "milestones", "owner_key": "M1", "field": "when", "seq": 1, "type": "cleared", "ref": "tower5"},
        {"owner": "campaign", "owner_key": "campaign", "field": "complete_when", "seq": 1, "type": "cleared",
         "ref": "tower5"}]

    # ---------------- 콘텐츠·지급(공식 보상, 시간은 가정)
    def content(key, nm, kind, minutes, basis, purpose):
        T["contents"].append({"key": key, "order": len(T["contents"]) + 1, "name": nm, "kind": kind, "region": "kr",
                              "act": 1, "success_min": minutes, "fail_min": minutes, "profile": "replay",
                              "cycle_reset": False, "purpose": purpose, "reward_role": basis})

    def reward(rule, src_key, event, item, qty, basis, n=None, src="content"):
        T["rewards"].append({"rule": rule, "order": len(T["rewards"]) + 1, "source": src, "source_key": src_key,
                             "event": event, "n": n, "item": it(item), "qty": qty, "classify": "support",
                             "basis": basis})

    content("start", "시작 보유(검산 시나리오)", "story", MINUTES["start"], FIXTURE, "지시서 예시 1의 시작 보유")
    for nm, q in (("골드", 60000), ("AP", 30), ("강화의 비약", 3), ("여명의 광석", 3), ("용사의 인장", 5)):
        reward("R/start", "start", "first_success", nm, q, FIXTURE)
    # 미혹의 탑 보통 5층: 용사의 인장 15(G136 표1 행1). 보통 모드 전용
    t5 = q1(conn, "SELECT l.qty, r.source_id, r.doc_table, r.doc_row FROM reward_rules r JOIN reward_lines l "
                  "USING(rev_id, rule_id) WHERE r.rev_id=? AND r.rule_id='tower:5'", rev)
    content("tower5", "미혹의 탑 보통 5층", "story", MINUTES["tower5"], f"보상 공식 {t5[1]} 표{t5[2]} 행{t5[3]} · 분 {ASSUME}",
            "용사의 인장 획득(보통 모드 전용, 도전 모드는 지급 없음)")
    reward("R/tower5", "tower5", "first_success", "용사의 인장", t5[0], f"공식 {t5[1]} 표{t5[2]} 행{t5[3]}")
    # 오르나 레이드 주간 미션(10회 완료 → 고급 강화의 비약 10개 묶음 상자 2개, G158)
    wr = q1(conn, "SELECT r.rule_id, l.qty, i.name, r.doc_row FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
                  "JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id "
                  "WHERE r.rev_id=? AND r.kind='weekly_raid_choice' AND r.subject='오르나 레이드 전투 10회 완료'", rev)
    content("orna", "오르나 레이드 전투(주간 미션 집계)", "boss", MINUTES["orna"],
            f"주간 보상 공식 G158 표1 행{wr[3]} · 회당 전리품 수량·확률 미공개 · 분 {ASSUME}",
            "주간 레이드 미션 7종 중 1종 선택(이 팩은 오르나 10회 보상을 선택한 경우)")
    reward("R/orna_weekly", "orna", "success_count_after", wr[2], wr[1], f"공식 G158 표1 행{wr[3]}(주 1회 선택)", n=10)
    # 오르나 레이드 완수 골드(P1259 표30 현행값). 레이드는 캐릭터 귀속 골드 대상이 아니다(P1259 표29 머리말)
    og = q1(conn, "SELECT l.qty, r.source_id, r.doc_table, r.doc_row FROM reward_rules r JOIN reward_lines l "
                  "USING(rev_id, rule_id) WHERE r.rev_id=? AND r.kind='battle_gold' AND r.status='OFFICIAL' "
                  "AND r.subject='오르나 레이드'", rev)
    reward("R/orna_gold", "orna", "success", "골드", og[0], f"공식 {og[1]} 표{og[2]} 행{og[3]}(완수 골드, 현행)")

    # 앱 엔진은 n회째 성공 보상을 미리 내다보지 않는다. 목표에 필요한 활동이 없을 때는 활동 순서상 첫 활동을 반복하므로,
    # 남는 시간에 오르나를 반복하도록 오르나를 맨 앞 순서로 둔다(수치·보상은 바꾸지 않는다).
    for c in T["contents"]:
        c["order"] = 0 if c["key"] == "orna" else c["order"]
    T["contents"].sort(key=lambda c: c["order"])

    # ---------------- 교환(투자 후 즉시 수령): 용사의 인장 20 → 봉인의 힘: 파편 15 (G100), 상자 개봉
    sh = q1(conn, "SELECT s.price, s.qty_per_purchase, s.limit_qty, s.limit_period, s.doc_row FROM master_seals_shops s "
                  "JOIN master_items i ON i.rev_id=s.rev_id AND i.item_id=s.item_id WHERE s.rev_id=? "
                  "AND s.shop='용사의 인장 교환상점' AND i.name='봉인의 힘: 파편' AND s.status='OFFICIAL'", rev)
    gk = "x_shop_shard_1"
    T["growth"].append({"key": gk, "order": 1, "name": "용사의 인장 교환: 봉인의 힘: 파편", "scope": "character",
                        "axis": "equipment", "effect_text": f"공식 G100 표1 행{sh[4]}: 인장 {sh[0]} → 파편 {sh[1]} "
                                                            f"(캐릭터당 {sh[3]} {sh[2]}회, 이 팩은 1회만)",
                        "metric": "교환", "prio:official_order": 1})
    T["costs"].append({"growth": gk, "order": 1, "item": it("용사의 인장"), "qty": sh[0]})
    T["rewards"].append({"rule": "G/" + gk, "order": len(T["rewards"]) + 1, "source": "growth", "source_key": gk,
                         "event": "manual_claim", "item": it("봉인의 힘: 파편"), "qty": sh[1], "classify": "support", "limit": "cycle_once", "region": "kr",
                         "basis": f"공식 G100 표1 행{sh[4]}"})
    box = wr[2]
    gk2 = "x_open_elixir_box"
    T["growth"].append({"key": gk2, "order": 2, "name": "고급 강화의 비약 10개 묶음 상자 개봉", "scope": "character",
                        "axis": "equipment", "effect_text": "품목명 표기 '10개 묶음'(G158) · 개봉 1회 = 1상자",
                        "metric": "개봉", "prio:official_order": 2})
    T["costs"].append({"growth": gk2, "order": 1, "item": it(box), "qty": 1})
    T["rewards"].append({"rule": "G/" + gk2, "order": len(T["rewards"]) + 1, "source": "growth", "source_key": gk2,
                         "event": "manual_claim", "item": it("고급 강화의 비약"), "qty": 10, "classify": "support", "limit": "cycle_once", "region": "kr",
                         "basis": "G158 품목명 '고급 강화의 비약 10개 묶음 상자'"})

    # ---------------- 액세서리 강화(성공 확률 100% 연속 단계만, 비용 공식 G70)
    # 팩 안에 공식 생산처(또는 검산 입력)가 있는 품목만으로 결제할 수 있는 단계만 넣는다. 나머지는 EXCLUDED에 사유와 함께.
    produced = {r["item"] for r in T["rewards"]}
    T["growth_systems"].append({"key": "acc_enh", "order": 1, "name": "액세서리 강화", "cls": "enhance",
                                "scope": "character", "enabled": True, "inv_order": 1, "carry": "keep",
                                "effects_on": False, "desc": "공식 G70 비용·N7527 확률. 확률 100% 단계만(이후 단계는 원장 검산기)"})
    for i, lv in enumerate(ACC_LEVELS, 1):
        if lv not in EQUIPPED:
            EXCLUDED.append({"target": f"{lv}레벨 액세서리", "stage": "전체",
                             "reason": "실행 팩 장착 대상 아님(FIXTURE 장착 100레벨) · 비용·확률은 DB·품질 엑셀에 수록"})
            continue
        stages = []
        for sf in range(0, 30):
            r = conn.execute("SELECT success_rate_pct FROM master_enhance_curves WHERE rev_id=? AND family='accessory' "
                             "AND band=? AND stage_from=? AND status='OFFICIAL'", (rev, f"{lv}레벨", sf)).fetchall()
            if len(r) != 1 or r[0][0] != "100":
                break
            costs = conn.execute("SELECT i.name, l.qty FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND "
                                 "i.item_id=l.item_id WHERE l.rev_id=? AND l.action_id=? AND l.status='OFFICIAL' "
                                 "ORDER BY l.doc_col", (rev, f"acc:{lv}:{sf}")).fetchall()
            if not costs:
                break
            missing = [nm for nm, _ in costs if (used.get(nm) or next((k for k, v in name.items() if v == nm), None))
                       not in produced]
            if missing:
                EXCLUDED.append({"target": f"{lv}레벨 액세서리", "stage": f"+{sf}→+{sf + 1}",
                                 "reason": "공식 생산처 없음: " + ", ".join(missing)})
                break
            stages.append((sf + 1, costs))
        if not stages:
            continue
        tk = f"acc{lv}"
        T["growth_targets"].append({"key": tk, "order": i, "system": "acc_enh", "name": f"{lv}레벨 액세서리",
                                    "slot": "액세서리", "start": 0, "max": len(stages), "equip": "장착 중",
                                    "swap": "실패 시 단계 유지(G70). 이 팩은 확률 100% 단계만"})
        for j, (st, costs) in enumerate(stages, 1):
            T["growth_stages"].append({"target": tk, "stage": st, "order": j, "label": f"+{st}", "minutes": 0,
                                       "note": f"공식 G70 {lv}레벨 +{st - 1}→+{st} · 성공 100%(N7527)"})
            for k, (nm, q) in enumerate(costs):
                T["costs"].append({"growth": tk, "stage": st, "order": 100 * i + k, "item": it(nm), "qty": q})
    # ---------------- 품목
    origin = {"용사의 인장": "미혹의 탑 보통 5층(G136) · 일일 제한 전투(회당 수량 미공개)",
              "봉인의 힘: 파편": "용사의 인장 교환상점(G100)", "고급 강화의 비약": "10개 묶음 상자 개봉(G158)"}
    for k, (nm, iid) in enumerate(sorted(used.items(), key=lambda x: x[1]), 1):
        cls = "currency" if nm in ("골드", "AP") else "material"
        T["items"].append({"key": iid, "order": k, "name": nm, "cls": cls, "unit": "개",
                           "origin": None if cls == "currency" else "kr", "role": origin.get(nm, "공식 DB 품목"), "spendable": True, "scope": "character"})
    # ---------------- 목표·기본정보·설정
    T["goals"] = [{"key": "G1", "order": 1, "label": "G1", "name": "100레벨 액세서리 +3", "scope": "character",
                   "axis": "equipment", "need": "required", "population": "all", "target_kind": "conditions",
                   "purpose": "예시 1 경로(인장 15+기본 5 → 파편 15 → 100레벨 +0→+3)",
                   "deadline_unit": "play_minutes", "deadline": 120},
                  {"key": "G2", "order": 2, "label": "G2", "name": "115레벨 액세서리 +1", "scope": "character",
                   "axis": "equipment", "need": "optional", "population": "all", "target_kind": "conditions",
                   "purpose": "고급 강화의 비약 생산(오르나 주간 보상) → 115레벨 강화",
                   "deadline_unit": "play_minutes", "deadline": 120},
                  {"key": "G3", "order": 3, "label": "G3", "name": "오르나 10회 보상 상자 개봉", "scope": "character",
                   "axis": "equipment", "need": "optional", "population": "all", "target_kind": "conditions",
                   "purpose": "예시 3 경로(오르나 10회 → 고급 강화의 비약 10개 묶음 상자 2 → 개봉)",
                   "deadline_unit": "play_minutes", "deadline": 240}]
    T["conditions"] += [
        {"owner": "goals", "owner_key": "G1", "field": "target", "seq": 1, "type": "invested", "ref": "acc100@3"},
        {"owner": "goals", "owner_key": "G2", "field": "target", "seq": 1, "type": "invested", "ref": "acc115@1"},
        {"owner": "goals", "owner_key": "G3", "field": "target", "seq": 1, "type": "invested", "ref": "x_open_elixir_box"}]
    have = {f"{t['target']}@{t['stage']}" for t in T["growth_stages"]} | {g["key"] for g in T["growth"]}
    drop = {c["owner_key"] for c in T["conditions"] if c["owner"] == "goals" and c["ref"] not in have}
    for g in [g for g in T["goals"] if g["key"] in drop]:
        EXCLUDED.append({"target": f"목표 {g['key']} {g['name']}", "stage": "-", "reason": "대상 단계가 팩에 없음(위 제외 사유)"})
    T["goals"] = [g for g in T["goals"] if g["key"] not in drop]
    T["conditions"] = [c for c in T["conditions"] if not (c["owner"] == "goals" and c["owner_key"] in drop)]
    T["play_goals"] = json.loads(json.dumps(T["goals"]))
    T["conditions"] += [dict(c, owner="play_goals") for c in T["conditions"] if c["owner"] == "goals"]
    T["levels"] = []
    T["obs_times"] = [{"minutes": m, "label": f"{m}분"} for m in (15, 30, 60, 120, 240)]
    T["invest_policies"] = [{"key": "existing", "order": 1, "name": "기존 플레이 방식", "farming": "include_new",
                             "timing": "immediate", "desc": "열린 성장 비용을 모으러 간다"}]
    csha = hashlib.sha256(json.dumps(combat, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    info = [("format", "roadmap-workbook/1"), ("game", "heroes_kr"), ("title", "마영전 KR 90~115 (공식 데이터 팩)"),
            ("version", "46.0"), ("schema", "growth-pack/3"),
            ("notice", "마비노기 영웅전 KR 라이브 공개 자료(기준일 2026-12-20) 기반. 보상·비용은 공식값, 소요 분·시작 보유는 가정/검산 입력. "
                       "전투·확률 단계는 미모델(재생 모드). 원게임 완전 재현 아님"),
            ("combat_base", "packs/workbook/combat_heroes_kr_46.json"), ("combat_sha", None),
            ("parent_version", None), ("owner", None), ("reason", "46차 공식 데이터 팩 첫 판"),
            ("active_compare", None), ("policy_id", "heroes_kr_46"), ("policy_version", "1"), ("policy_status", "draft")]
    T["info"] = [{"field": f, "value": v} for f, v in info]
    T["settings"] = [
        {"field": "campaign", "value": {"max_cycles": 1, "carry": "해당 없음", "reset": "해당 없음", "exchange": [],
                                        "note": "단일 기간 재생"}},
        {"field": "reward_plans", "value": {"A": {"name": "공식 보상", "note": "마영전 공식 자료"}}},
        {"field": "policies.choice", "value": {"type": "goal_directed", "item_weight": 1000, "story_min_rate": 0}},
        {"field": "policies.investment_timing", "value": {"immediate": "즉시"}},
        {"field": "policies.actor_plans", "value": {"replay": {"default": {"control": "mercenary", "companions": [],
                                                                           "note": "전투 미모델"}}}},
        {"field": "policies.defaults", "value": {"plan": "A", "priority": "official_order", "timing": "immediate",
                                                 "claims": True, "options": {"limits": False, "inventory_cap": False,
                                                                             "exchange": False},
                                                 "actor_plan": "replay", "evaluation_actor": "mercenary",
                                                 "max_cycles": 1, "auto_next_cycle": False, "settle": "fixed_point"}},
        {"field": "policies.groups", "value": {}},
        {"field": "investment_priority.names", "value": ["official_order"]},
        {"field": "profiles.replay", "value": {"name": "재생", "timing": 1}},
        {"field": "econ.run", "value": {"minutes": 240, "samples": 1, "seed": 4601, "cohorts": ["novice_25"],
                                        "orders": ["gear_first"], "bins": 12}},
    ]
    return T, combat, conn, rev


def main():
    T, combat, conn, rev = build()
    data = json.dumps(combat, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    COMBAT.write_text(data, encoding="utf-8")
    combat_loaded = json.loads(data)
    sha = hashlib.sha256(COMBAT.read_bytes()).hexdigest()
    for r in T["info"]:
        if r["field"] == "combat_sha":
            r["value"] = sha
    combat_loaded["_sha"] = sha
    title = "마영전 KR 90~115"
    first = write_source(T, combat_loaded, None, title=title, created=STAMP)
    res = compile_book(first, combat_loaded)
    if res["pack"] is None:
        for e in res["errors"][:40]:
            print("오류:", e.get("sheet"), e.get("cell"), e.get("key"), e["message"])
        raise SystemExit(1)
    out = write_source(T, combat_loaded, res["pack"], title=title, created=STAMP)
    OUT.write_bytes(out)
    p = compile_book(out, combat_loaded)["pack"]
    for x in EXCLUDED:
        print("제외:", x["target"], x["stage"], x["reason"])
    print(f"{OUT.name}: 콘텐츠 {len(p['contents'])}, 투자 {len(p['investments'])}, 품목 {len(T['items'])}")


if __name__ == "__main__":
    main()
