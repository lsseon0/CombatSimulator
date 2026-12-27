"""41차 경제 실험 원본 만들기: 확장판(39) + 가설 성장 3종 + 기본 실험 14개.

한 번 쓰는 저작 도구다. 만든 뒤에는 packs/workbook/last_light_economy_41.xlsx가 편집 원본이다(앱은 엑셀만 읽는다).
- 확장판의 모든 표를 그대로 옮긴다(기존 경제 수치 동일).
- 성장목표(관측 목표)를 행동목표 표에 복사한다. 이제 플레이(부족분 모으기·마감·회차 대기)는 행동목표만 보고,
  성장목표는 관측만 한다. 둘이 같으니 기존 플레이는 그대로다.
- 가설 성장 3종(무기 강화·스킬 레벨·장비 옵션)을 성장시스템·성장대상·성장단계·성장비용 표에 데이터로 넣는다.
  공식 데이터가 아니다(경제 실험용 가설). 성능 효과는 넣지 않는다(성능 효과 적용 = N).
- 투자정책 2개, 관측시간 8개, 실험조건 14개(생산 A/B × 소비 1~7)와 실험변수.

실행: python tools/build_economy41.py   (결과: packs/workbook/last_light_economy_41.xlsx)
"""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from growthsim.workbook import compile_book, source_tables, write_source  # noqa: E402

WB = ROOT / "packs" / "workbook"
SRC = WB / "last_light_expansion_39.xlsx"
OUT = WB / "last_light_economy_41.xlsx"
STAMP = datetime(2026, 12, 19, tzinfo=timezone.utc)  # 재생성해도 같은 바이트

NOTE = "가설 데이터(경제 실험용, 공식 데이터 아님)"
STAGE_MIN = (60, 150, 240)        # 단계별 투자 가능 누적 분(엑셀에서 수정)
GOLD = (3, 5, 8)

SYSTEMS = [
    # key, 이름, 분류, 투자 순서, 해금(1차 무기 제작 후), 대상 키, 대상 이름, 부위, 초기, 최대, 단계 이름, 재료, 재료 수량, 교체 규칙
    ("weapon_enh", "무기 강화", "enhance", 1, True, "weapon", "주무기", "무기", 0, 3, ("+1", "+2", "+3"),
     "ore", (1, 2, 3), "무기를 바꿔도 강화 단계 유지"),
    ("skill_lv", "스킬 레벨", "skill", 2, False, "main_skill", "주력 스킬", "주력 스킬", 1, 4, ("Lv2", "Lv3", "Lv4"),
     "ap", (1, 2, 3), "기술 습득과 별개. 습득한 주력 스킬의 레벨"),
    ("opt_grow", "장비 옵션", "option", 3, True, "gear_option", "장비 옵션", "무기 옵션", 0, 3, ("1단", "2단", "3단"),
     "grip_leather", (1, 2, 3), "무기 제작 후 열림. 교체해도 옵션 단계 유지"),
]

OBS = [(60, "1시간"), (120, "2시간"), (150, "2시간 30분"), (180, "3시간"), (240, "4시간"), (300, "5시간"),
       (360, "6시간"), (420, "7시간")]

ALL = [s[0] for s in SYSTEMS]
# 42차: 추가 성장은 조건마다 명시해 고정한다(원본에 새 성장 시스템이 생겨도 기준 조건이 오염되지 않는다)
CONS = [
    ("C1", "기존 성장만", [], "none", []),
    ("C2", "무기 강화 추가", [], "selected", ["weapon_enh"]),
    ("C3", "스킬 성장 추가", [], "selected", ["skill_lv"]),
    ("C4", "장비 옵션 추가", [], "selected", ["opt_grow"]),
    ("C5", "세 성장 모두(무기→스킬→옵션)", [("투자 순서", None, None, None, "weapon_enh, skill_lv, opt_grow")],
     "selected", ALL),
    ("C6", "세 성장 모두(옵션→스킬→무기)", [("투자 순서", None, None, None, "opt_grow, skill_lv, weapon_enh")],
     "selected", ALL),
    ("C7", "세 성장 재료·기술점 비용 2배", [("투자 순서", None, None, None, "weapon_enh, skill_lv, opt_grow")] +
     [("비용 배율", "new", it, None, "2") for it in ("ore", "ap", "grip_leather")], "selected", ALL),
]
PROD = [("A", "광맥 정찰 철광석 4", []),
        ("B", "광맥 정찰 철광석 6", [("지급 수량", "R/f_ore/repeat", "ore", None, "6")])]


def build():
    data = SRC.read_bytes()
    combat = json.loads((WB / "combat_last_light_ex39.json").read_bytes())
    T = source_tables(data, combat)
    for r in T["info"]:
        if r.get("field") == "version":
            r["value"] = "41.0"
        if r.get("field") == "title":
            r["value"] = "마지막 등대 경제 실험판(확장판 + 가설 성장 3종)"
        if r.get("field") == "notice":
            r["value"] = (r.get("value") or "") + " · 무기 강화·스킬 레벨·장비 옵션은 " + NOTE
    # 행동 목표 = 기존 목표 복사(기존 플레이 보존). 성장목표는 관측 전용
    T["play_goals"] = copy.deepcopy(T["goals"])
    extra = [dict(c, owner="play_goals") for c in T["conditions"] if c.get("owner") == "goals"]
    T["conditions"] = T["conditions"] + extra
    T["growth_systems"], T["growth_targets"], T["growth_stages"] = [], [], []
    for i, (sk, name, cls, order, unlock, tk, tname, slot, st, mx, labels, mat, mq, swap) in enumerate(SYSTEMS, 1):
        T["growth_systems"].append({"key": sk, "order": i, "name": name, "cls": cls, "scope": "character",
                                    "enabled": True, "inv_order": order, "carry": "keep", "effects_on": False,
                                    "desc": NOTE + (". 1차 무기 제작 후 열림" if unlock else ". 시간 조건만")})
        if unlock:
            T["conditions"].append({"owner": "growth_systems", "owner_key": sk, "field": "unlock", "seq": 1,
                                    "type": "invested", "ref": "t1_craft"})
        T["growth_targets"].append({"key": tk, "order": i, "system": sk, "name": tname, "slot": slot, "start": st,
                                    "max": mx, "equip": "장착 중", "swap": swap})
        for j, s in enumerate(range(st + 1, mx + 1)):
            T["growth_stages"].append({"target": tk, "stage": s, "order": j + 1, "label": labels[j],
                                       "minutes": STAGE_MIN[j], "note": NOTE})
            T["costs"].append({"growth": tk, "stage": s, "order": 9000 + i * 10 + j, "item": "hanner", "qty": GOLD[j]})
            T["costs"].append({"growth": tk, "stage": s, "order": 9000 + i * 10 + j, "item": mat, "qty": mq[j]})
    T["invest_policies"] = [
        {"key": "existing", "order": 1, "name": "기존 플레이 방식", "farming": "existing", "timing": "immediate",
         "desc": "신규 성장 비용을 모으려고 따로 파밍하지 않는다. 기존 성장 정산 뒤 남는 재고로만 산다"},
        {"key": "include_new", "order": 2, "name": "신규 성장까지 파밍", "farming": "include_new", "timing": "immediate",
         "desc": "열린 신규 성장의 부족분도 모으러 간다(비교용)"}]
    T["obs_times"] = [{"minutes": m, "label": lab} for m, lab in OBS]
    T["experiments"], T["exp_vars"] = [], []
    n = 0
    for pk, pname, pvars in PROD:
        for ck, cname, cvars, gmode, gsys in CONS:
            n += 1
            key = f"E{n:02d}"
            T["experiments"].append({"key": key, "order": n, "set": "41차 기본 14", "name": f"{pname} · {cname}",
                                     "prod": pname, "cons": cname, "desc": f"생산 {pk} × 소비 {ck}",
                                     "growth": gmode, "systems": list(gsys) or None})
            for seq, (var, tgt, item, stage, val) in enumerate(pvars + cvars, 1):
                T["exp_vars"].append({"exp": key, "seq": seq, "var": var, "target": tgt, "item": item, "stage": stage,
                                      "value": val})
    T["settings"].append({"field": "econ.run", "value": {
        "minutes": 420, "samples": 20, "seed": 4101, "cohorts": ["novice_25", "expert_25", "novice_50", "expert_50"],
        "orders": ["gear_first", "choice_first"], "bins": 60}})
    return T, combat


def main():
    T, combat = build()
    title = "마지막 등대 경제 실험판"
    first = write_source(T, combat, None, title=title, created=STAMP)
    res = compile_book(first, combat)
    if res["pack"] is None:
        for e in res["errors"][:20]:
            print("오류:", e.get("sheet"), e.get("cell"), e["message"])
        raise SystemExit(1)
    out = write_source(T, combat, res["pack"], title=title, created=STAMP)
    OUT.write_bytes(out)
    p = compile_book(out, combat)["pack"]
    new = [k for k, v in p["investments"].items() if v.get("growth_system")]
    print(f"{OUT.relative_to(ROOT)}: 투자 {len(p['investments'])}개(신규 단계 {len(new)}개), 실험 {len(T['experiments'])}개")


if __name__ == "__main__":
    main()
