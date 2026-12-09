"""packs/vdf_campaign.json 생성기(growth-pack/3). 모든 액터·액션·수치·회차 규칙은 가상이다.

python3 tools/gen_vdf_campaign.py  → packs/vdf_campaign.json
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V = "virtual"
R = "requested_spec"


def cond(t, **k):
    return {"type": t, **k}


def cleared(c):
    return cond("cleared", content=c)


def ms(m):
    return cond("milestone", milestone=m)


# ---------------------------------------------------------------- 액터와 액션(가상)
# (id, 이름, 그룹, 원형 설명, 자원, 대표 액션, 변형 2, 액티브 4)
# 대표 액션: (id 접미, 이름, 발동 기회, 결과 태그, 범주, 효과)
# 변형: (id 접미, 이름, 범주, 효과, 비용) — 대표 액션 결과 태그가 있을 때만(선행 조건) 이어지는 후속 행동
# 액티브: (id 접미, 이름, 발동 기회, 범주, 효과, 재사용 대기, 비용, 취소 가능)
ACTORS = [
    ("guard_sword", "엄호검", "start", "가드 후 반격", {"stance": (3, 1, 0.5)},
     ("guard", "가드", "incoming", "guard_success", "defense", "block"),
     [("counter", "반격 변형: 가드 반격", "counter", "counter_hit", {"stance": 1}),
      ("protect", "보호 변형: 엄호 자세", "defense", "follow_guard", {})],
     [("bash", "방패 강타", "opening", "combo", "damage", 1, {}, False),
      ("taunt", "도발", "stagger", "resource", "aggro", 2, {}, False),
      ("rally", "결속", "combo", "resource", "buff", 2, {"stance": 2}, False),
      ("bulwark", "성벽", "cast", "defense", "interrupt", 3, {}, True)]),
    ("flash_sword", "섬격검", "start", "회피 후 추격", {"momentum": (3, 1, 0.5)},
     ("dodge", "회피", "incoming", "dodge_success", "evade", "evade"),
     [("pursue", "추격 변형: 회피 추격", "counter", "chase_hit", {"momentum": 1}),
      ("reposition", "재배치 변형: 거리 벌리기", "evade", "reposition", {})],
     [("quick", "속참", "opening", "combo", "damage", 0, {}, False),
      ("afterimage", "잔상", "combo", "combo", "damage", 2, {"momentum": 1}, False),
      ("dash_cut", "돌진 베기", "stagger", "combo", "damage", 1, {}, False),
      ("blink", "순보", "cast", "evade", "interrupt", 3, {}, True)]),
    ("heavy", "중격병", "start", "충전 강타", {"charge": (4, 0, 1.0)},
     ("charge_strike", "충전 강타", "charge", "charged", "combo", "heavy_hit"),
     [("shockwave", "충격파 변형", "combo", "area_hit", {"charge": 1}),
      ("armor_break", "갑옷 파쇄 변형", "combo", "break", {"charge": 2})],
     [("swing", "휘두르기", "opening", "combo", "damage", 0, {}, False),
      ("slam", "지면 강타", "stagger", "combo", "damage", 2, {"charge": 1}, False),
      ("war_cry", "함성", "combo", "resource", "buff", 3, {}, False),
      ("iron_skin", "강철 피부", "incoming", "defense", "block", 3, {}, False)]),
    ("lancer", "장창가", "explore", "거리 조절", {"reach": (3, 1, 0.5)},
     ("spacing", "간격 잡기", "opening", "spaced", "evade", "spacing"),
     [("lunge", "돌입 변형", "combo", "lunge_hit", {"reach": 1}),
      ("sweep", "쓸기 변형", "combo", "area_hit", {"reach": 1})],
     [("thrust", "찌르기", "stagger", "combo", "damage", 0, {}, False),
      ("vault", "장대 도약", "incoming", "evade", "evade", 2, {}, False),
      ("pin", "꿰기", "cast", "counter", "interrupt", 3, {}, True),
      ("whirl", "회전창", "combo", "combo", "area_hit", 2, {"reach": 2}, False)]),
    ("twin", "쌍날객", "explore", "자세 전환", {"flow": (4, 1, 0.5)},
     ("swap", "자세 전환", "combo", "swapped", "resource", "stance_swap"),
     [("flurry", "난무 변형", "combo", "flurry_hit", {"flow": 1}),
      ("parry_stance", "받아넘기기 변형", "counter", "parry", {})],
     [("twin_cut", "쌍참", "opening", "combo", "damage", 0, {}, False),
      ("cross_guard", "교차 막기", "incoming", "defense", "block", 2, {}, False),
      ("rend", "찢기", "stagger", "combo", "damage", 1, {"flow": 1}, False),
      ("shadow", "그림자 걸음", "cast", "evade", "interrupt", 3, {}, True)]),
    ("warder", "결계술사", "explore", "결계 회수·반격", {"ward": (3, 1, 0.5)},
     ("ward", "결계", "incoming", "warded", "defense", "ward"),
     [("recall_burst", "회수 폭발 변형", "counter", "ward_burst", {"ward": 1}),
      ("ward_chain", "결계 연결 변형", "defense", "ally_cover", {})],
     [("seal", "봉인", "cast", "counter", "interrupt", 2, {}, True),
      ("barrier", "방벽", "opening", "defense", "shield", 2, {}, False),
      ("pulse_ward", "결계 파동", "combo", "combo", "area_hit", 2, {"ward": 1}, False),
      ("sanctuary", "성역", "zone", "defense", "zone_hold", 3, {"ward": 2}, False)]),
    ("marksman", "표식 사수", "craft", "집중·표식 전이", {"focus": (4, 1, 0.5)},
     ("mark", "표식", "mark", "marked", "resource", "mark"),
     [("transfer", "표식 전이 변형", "combo", "mark_transfer", {"focus": 1}),
      ("focus_shot", "집중 사격 변형", "combo", "focus_hit", {"focus": 2})],
     [("aimed", "조준 사격", "opening", "combo", "damage", 0, {}, False),
      ("retreat", "후퇴 사격", "incoming", "evade", "evade", 2, {}, False),
      ("pin_shot", "고정 사격", "stagger", "combo", "damage", 1, {"focus": 1}, False),
      ("volley", "일제 사격", "combo", "combo", "area_hit", 3, {"focus": 2}, False)]),
    ("suppressor", "제압가", "craft", "경직 후 제압", {"grip": (3, 0, 0.5)},
     ("suppress", "제압", "stagger", "pinned", "combo", "pin"),
     [("crush", "분쇄 변형", "combo", "crush", {"grip": 1}),
      ("hold", "구속 변형", "defense", "hold", {})],
     [("shove", "밀치기", "opening", "combo", "damage", 0, {}, False),
      ("brace", "버티기", "incoming", "defense", "block", 2, {}, False),
      ("grapple", "붙잡기", "cast", "counter", "interrupt", 3, {}, True),
      ("quake", "진동", "combo", "combo", "area_hit", 3, {"grip": 2}, False)]),
    ("pulse", "맥동술사", "craft", "시전 중단 대응", {"pulse": (3, 1, 0.5)},
     ("disrupt", "맥동 차단", "cast", "disrupted", "counter", "interrupt"),
     [("echo_pulse", "잔향 변형", "combo", "pulse_hit", {"pulse": 1}),
      ("shield_pulse", "보호막 변형", "defense", "ally_cover", {})],
     [("bolt", "맥동탄", "opening", "combo", "damage", 0, {}, False),
      ("phase", "위상 회피", "incoming", "evade", "evade", 2, {}, False),
      ("surge", "과충전", "combo", "resource", "buff", 3, {"pulse": 1}, False),
      ("field", "맥동장", "zone", "defense", "zone_hold", 3, {"pulse": 2}, False)]),
    ("tempo", "박자검", "craft", "연타 자원 축적·소비", {"beat": (5, 0, 0.0)},
     ("beat", "박자 베기", "combo", "on_beat", "resource", "beat_hit"),
     [("finisher", "마무리 변형", "combo", "finisher", {"beat": 3}),
      ("tempo_guard", "박자 막기 변형", "defense", "follow_guard", {"beat": 2})],
     [("tap", "가벼운 베기", "opening", "combo", "damage", 0, {}, False),
      ("syncopate", "엇박 회피", "incoming", "evade", "evade", 2, {}, False),
      ("accent", "강박", "stagger", "combo", "damage", 1, {"beat": 1}, False),
      ("rest", "쉼표", "cast", "counter", "interrupt", 3, {}, True)]),
    ("bastion", "진지병", "repeat", "거점 설치·이전", {"post": (3, 1, 0.3)},
     ("entrench", "거점 설치", "zone", "entrenched", "defense", "zone_hold"),
     [("relocate", "거점 이전 변형", "evade", "relocate", {"post": 1}),
      ("fortify", "요새화 변형", "defense", "fortify", {"post": 1})],
     [("volley_post", "거점 사격", "opening", "combo", "damage", 0, {}, False),
      ("wall", "방벽 세우기", "incoming", "defense", "block", 2, {}, False),
      ("mine", "지뢰", "stagger", "combo", "damage", 2, {"post": 1}, False),
      ("signal", "신호탄", "cast", "counter", "interrupt", 3, {}, True)]),
    ("echo", "메아리검", "repeat", "직전 연계 재연·교체", {"echo": (3, 0, 0.5)},
     ("echo", "메아리", "combo", "echoed", "combo", "echo_hit"),
     [("replay", "재연 변형", "combo", "replay_combo", {"echo": 1}),
      ("swap_combo", "연계 교체 변형", "resource", "swap_combo", {"echo": 1})],
     [("ring", "울림 베기", "opening", "combo", "damage", 0, {}, False),
      ("fade", "흐림", "incoming", "evade", "evade", 2, {}, False),
      ("resound", "공명", "stagger", "combo", "damage", 1, {"echo": 1}, False),
      ("hush", "정적", "cast", "counter", "interrupt", 3, {}, True)]),
]

# 액터 해금(계정 권한). 시작 선택 액터 하나는 시작부터, 나머지는 진행 이정표·아이템으로.
UNLOCK = {
    "guard_sword": [cleared("s01_training")], "flash_sword": [cleared("s01_training")], "heavy": [cleared("s01_training")],
    "lancer": [ms("P02")], "twin": [ms("P03")], "warder": [ms("P04")],
    "marksman": [ms("P05")], "tempo": [ms("P06")], "suppressor": [ms("P07")], "pulse": [ms("P08")],
    "bastion": [ms("P09")],
    "echo": [cond("any", of=[cond("item", item="echo_sigil"), cond("item", item="return_sigil")])],
}
GROUP = {"start": "시작 선택", "explore": "탐색·동료·보급", "craft": "제작·상위 도전", "repeat": "반복·선택 도전"}


def equip(aids, variant):
    """실용 빌드 장착 요건: 무기 T1 이상, 핵심 액티브 둘(액티브 슬롯 수만큼), 그 빌드의 변형 하나."""
    return {"gear": {"weapon": {"min_tier": 1}}, "actives": [aids[1], aids[0]], "variants": [variant]}


def build_actions():
    actions, actors, builds = {}, {}, {}
    for (a, name, grp, rep, res, sig, variants, actives) in ACTORS:
        actors[a] = {"name": name, "group": grp, "archetype": {"style": GROUP[grp], "representative": rep},
                     "resources": {r: {"max": m, "start": s0, "regen": rg} for r, (m, s0, rg) in res.items()},
                     "basis": V}
        if grp == "start":
            actors[a]["start_choice"] = True
        actors[a]["unlock"] = UNLOCK[a]
        sid = f"{a}.{sig[0]}"
        actions[sid] = {"name": sig[1], "actor": a, "kind": "signature", "initial": True, "trigger": sig[2],
                        "produces": [sig[3]], "category": sig[4], "effect": sig[5], "basis": V}
        vids = []
        for (vs, vn, cat, eff, cost) in variants:
            vid = f"{a}.{vs}"
            vids.append(vid)
            actions[vid] = {"name": vn, "actor": a, "kind": "variant", "of": sid, "trigger": sig[2],
                            "requires": sig[3], "category": cat, "effect": eff, "cost": cost, "basis": V}
        aids = []
        for i, (xs, xn, trig, cat, eff, cdn, cost, canc) in enumerate(actives):
            xid = f"{a}.{xs}"
            aids.append(xid)
            actions[xid] = {"name": xn, "actor": a, "kind": "active", "trigger": trig, "category": cat, "effect": eff,
                            "cooldown": cdn, "cost": cost, "basis": V}
            if canc:
                actions[xid]["cancelable"] = True
            if i == 0:
                actions[xid]["initial"] = True
        practical = [cond("invested", investment="t1_mastery"), cond("learned_count", kind="active", min=3),
                     cond("learned_count", kind="variant", min=1)]
        builds[f"{a}.b1"] = {"name": f"{name} 기본(변형 {variants[0][1].split(' ')[0]})", "actor": a, "default": True,
                             "actives": [aids[1], aids[0], aids[2], aids[3]], "variants": vids,
                             "practical": practical, "equip": equip(aids, vids[0])}
        # 대안 빌드: 액티브는 기본과 같고 대표 액션 변형만 바꾼다(같은 장비·같은 기회에서 변형 차이만 비교)
        builds[f"{a}.b2"] = {"name": f"{name} 대안(변형 {variants[1][1].split(' ')[0]})", "actor": a,
                             "actives": [aids[1], aids[0], aids[2], aids[3]], "variants": list(reversed(vids)),
                             "practical": practical, "equip": equip(aids, vids[1])}
    return actors, actions, builds


def investments(actions):
    inv = {
        "node_common_1": {"name": "공용 노드 1", "scope": "account", "requires": [], "cost": {"ap": 1},
                          "effects": [{"stat": "survival", "line": "common_node", "value": 1}]},
        "node_common_2": {"name": "공용 노드 2", "scope": "account", "requires": [cond("invested", investment="node_common_1")],
                          "cost": {"ap": 2}, "effects": [{"stat": "survival", "line": "common_node", "value": 1}]},
        "node_common_3": {"name": "공용 노드 3", "scope": "account", "requires": [cond("invested", investment="node_common_2")],
                          "cost": {"ap": 3, "cycle_seal": 2}, "effects": [{"stat": "survival", "line": "common_node", "value": 1}]},
        "node_excl_1": {"name": "전용 노드 1", "scope": "character", "requires": [cond("invested", investment="node_common_1")],
                        "cost": {"ap": 1}, "effects": [{"stat": "attack", "line": "exclusive_node", "value": 1}]},
        "node_excl_2": {"name": "전용 노드 2", "scope": "character", "requires": [cond("invested", investment="node_excl_1")],
                        "cost": {"ap": 2}, "effects": [{"stat": "attack", "line": "exclusive_node", "value": 1}]},
        "t1_craft": {"name": "T1 무기 제작", "scope": "character", "requires": [cond("item", item="bp_t1")],
                     "cost": {"ore": 7, "hanner": 5}, "effects": [], "makes_gear": "t1_weapon", "basis": R},
        "t1_mastery": {"name": "T1 숙련", "scope": "character",
                       "requires": [cond("invested", investment="t1_craft"), cond("gear", gear="t1_weapon")],
                       "cost": {"emblem": 3, "hanner": 2},
                       "effects": [{"stat": "attack", "line": "weapon", "value": 2, "gear": "t1_weapon"}], "basis": R},
        "t2_craft": {"name": "T2 무기 제작", "scope": "character",
                     "requires": [cond("item", item="bp_t2"), cond("invested", investment="t1_mastery")],
                     "cost": {"ore": 5, "hanner": 5}, "effects": [], "makes_gear": "t2_weapon", "basis": R},
        "t2_mastery": {"name": "T2 숙련", "scope": "character",
                       "requires": [cond("invested", investment="t2_craft"), cond("gear", gear="t2_weapon")],
                       "cost": {"frostcore": 3, "hanner": 3},
                       "effects": [{"stat": "attack", "line": "weapon", "value": 4, "gear": "t2_weapon"}], "basis": R},
        "statgear_1": {"name": "스탯 장비 I", "scope": "character", "requires": [], "cost": {"ore": 3, "hanner": 6},
                       "effects": [], "makes_gear": "statgear_1"},
        "statgear_2": {"name": "스탯 장비 II", "scope": "character",
                       "requires": [cond("invested", investment="statgear_1"), cond("item", item="bp_t2")],
                       "cost": {"abyss": 4, "hanner": 8}, "effects": [], "makes_gear": "statgear_2"},
        "t2_refine": {"name": "T2 정련", "scope": "character", "requires": [cond("invested", investment="t2_mastery")],
                      "cost": {"abyss": 5, "cycle_seal": 2},
                      "effects": [{"stat": "attack", "line": "weapon", "value": 1, "gear": "t2_weapon"}]},
    }
    learn = []
    for a, *_ in ACTORS:
        mine = [x for x, xd in actions.items() if xd["actor"] == a]
        acts = [x for x in mine if actions[x]["kind"] == "active" and not actions[x].get("initial")]
        vars_ = [x for x in mine if actions[x]["kind"] == "variant"]
        reqs = [[cond("invested", investment="node_excl_1")],
                [cond("invested", investment=f"{acts[0]}.learn"), cond("invested", investment="node_excl_2")],
                [cond("invested", investment=f"{acts[1]}.learn"), cond("item", item="deep_manual")]]
        costs = [{"ap": 1, "char_mat": 2}, {"ap": 2, "char_mat": 3}, {"ap": 3, "char_mat": 4}]
        for x, rq, cs in zip(acts, reqs, costs):
            inv[f"{x}.learn"] = {"name": f"{actions[x]['name']} 습득", "scope": "character", "actor": a, "requires": rq,
                                 "cost": cs, "effects": [], "teaches": [x]}
            learn.append(f"{x}.learn")
        for i, x in enumerate(vars_):
            rq = [cond("item", item="variant_manual")] + ([cond("invested", investment=f"{vars_[0]}.learn")] if i else [])
            inv[f"{x}.learn"] = {"name": f"{actions[x]['name']} 습득", "scope": "character", "actor": a, "requires": rq,
                                 "cost": {"ap": 1 + i, "char_mat": 2 + i}, "effects": [], "teaches": [x]}
            learn.append(f"{x}.learn")
    return inv, learn


def contents():
    O = lambda **k: k
    c = {
        "s00_prologue": ("story", "r1", "프롤로그: 출발", [], (6, 4), O(incoming=2, opening=1, combo=1, ally_opening=0)),
        "s01_training": ("story", "r1", "첫 훈련", [cleared("s00_prologue")], (8, 5), O(incoming=3, opening=2, combo=1, charge=1, mark=1)),
        "f_explore": ("field", "r1", "탐색: 외곽 들판", [cleared("s01_training")], (8, 5), O(incoming=3, opening=2, combo=1.5, charge=1, mark=1, stagger=1, zone=0.5, ally_incoming=1, ally_opening=1)),
        "s02_camp": ("story", "r1", "야영지 개척", [cleared("s01_training"), cond("level", min=2)], (10, 6), O(incoming=3, opening=2, combo=1, stagger=1, zone=1)),
        "s03_companion": ("story", "r2", "동료 합류", [cleared("s02_camp")], (10, 6), O(incoming=3, opening=2, combo=1.5, stagger=1, ally_incoming=1, ally_opening=1)),
        "f_ore": ("field", "r2", "광맥 정찰", [cleared("s02_camp")], (7, 4), O(incoming=2, opening=2, combo=1, charge=1, mark=1, ally_opening=1)),
        "s04_supply": ("story", "r2", "지역 보급로", [cleared("s03_companion"), cond("level", min=3)], (12, 7), O(incoming=4, opening=2, combo=1.5, cast=1, stagger=1, ally_incoming=1, ally_opening=1)),
        "b_region": ("boss", "r2", "지역 보스: 초소 대장", [cleared("s04_supply")], (12, 8), O(incoming=5, opening=3, combo=2, cast=1, stagger=2, charge=1, mark=1, ally_incoming=2, ally_opening=1)),
        "m_special": ("mission", "r2", "특수 임무: 보급로 탈환", [cleared("s04_supply"), cond("level", min=4)], (12, 8), O(incoming=4, opening=2, combo=2, cast=1, zone=1, mark=1, ally_incoming=1, ally_opening=1)),
        "s05_variant": ("story", "r3", "변형 수련", [ms("P05"), cond("level", min=5)], (12, 7), O(incoming=4, opening=2, combo=2, stagger=1, charge=1, ally_incoming=1, ally_opening=1)),
        "f_frost": ("field", "r3", "상위 지역: 설원 추격", [cleared("s05_variant")], (13, 8), O(incoming=4, opening=3, combo=2, cast=1, stagger=1, charge=1, mark=1, zone=0.5, ally_incoming=1.5, ally_opening=1)),
        "s06_upper": ("story", "r3", "상위 장비: 설원 결투", [cleared("s05_variant"), cond("level", min=6)], (15, 9), O(incoming=5, opening=3, combo=2, cast=1.5, stagger=1.5, charge=1, mark=1, ally_incoming=2, ally_opening=1)),
        "s07_deep": ("story", "r3", "심화 훈련", [cleared("s06_upper"), cond("level", min=7)], (14, 8), O(incoming=4, opening=3, combo=2.5, cast=1.5, stagger=1.5, charge=1, mark=1, zone=1, ally_incoming=1.5, ally_opening=1.5)),
        "s08_final": ("story", "r4", "결전", [cleared("s07_deep"), cond("level", min=8)], (18, 11), O(incoming=6, opening=3, combo=3, cast=2, stagger=2, charge=1, mark=1, zone=1, ally_incoming=2, ally_opening=2)),
        "e_abyss": ("endgame", "r4", "반복 엔드게임: 심연 시련", [cleared("s08_final")], (15, 10), O(incoming=5, opening=3, combo=3, cast=1.5, stagger=2, charge=1, mark=1, zone=1, ally_incoming=2, ally_opening=2)),
        "o_select": ("optional", "r4", "선택 임무: 봉인 탑", [ms("P09")], (14, 9), O(incoming=5, opening=3, combo=2, cast=2, stagger=1.5, zone=1.5, ally_incoming=2, ally_opening=1)),
        "o_long": ("optional", "r4", "장기 도전: 망각의 회랑", [ms("P09"), cond("level", min=9)], (20, 13), O(incoming=7, opening=4, combo=3, cast=2, stagger=2, charge=1, mark=1, zone=1.5, ally_incoming=2.5, ally_opening=2)),
        "s09_epilogue": ("story", "r4", "회차 정리: 다음 여정", [cleared("s08_final")], (8, 5), O(incoming=2, opening=2, combo=1)),
        "f_return": ("field", "r1", "지역 복귀: 옛 야영지", [cond("cycle", min=2), cleared("s02_camp")], (9, 6), O(incoming=3, opening=2, combo=1.5, stagger=1, zone=1, ally_incoming=1, ally_opening=1)),
    }
    out = {}
    for cid, (kind, reg, name, unlock, (ms_, mf), opp) in c.items():
        out[cid] = {"name": name, "kind": kind, "region": reg, "minutes": {"success": ms_, "fail": mf},
                    "unlock": unlock, "opportunities": {k: v for k, v in opp.items() if v},
                    "interrupt": 0.25 if kind in ("boss", "optional") or cid == "s08_final" else 0.1}
        if kind in ("story", "optional"):
            out[cid]["cycle_reset"] = True
        if kind == "optional":
            out[cid]["optional"] = True
    return out


SUCCESS = {  # 초보, 숙련(가상). 장비 효과는 combat.stat_bonus_per_point로 더해진다.
    "s00_prologue": (0.95, 0.99), "s01_training": (0.9, 0.98), "f_explore": (0.8, 0.93), "s02_camp": (0.75, 0.9),
    "s03_companion": (0.7, 0.88), "f_ore": (0.8, 0.95), "s04_supply": (0.6, 0.82), "b_region": (0.5, 0.75),
    "m_special": (0.55, 0.8), "s05_variant": (0.5, 0.75), "f_frost": (0.5, 0.72), "s06_upper": (0.4, 0.65),
    "s07_deep": (0.4, 0.65), "s08_final": (0.3, 0.55), "e_abyss": (0.45, 0.7), "o_select": (0.4, 0.62),
    "o_long": (0.25, 0.48), "s09_epilogue": (0.95, 0.99), "f_return": (0.8, 0.93),
}


def rules():
    r = {}

    def add(rid, content, when, grant=None, items=None, **k):
        r[rid] = {"content": content, "when": when, **({"grant": grant} if grant else {}),
                  **({"items": items} if items else {}), **k}
    rep = {
        "s00_prologue": {"xp": 10}, "s01_training": {"xp": 14, "hanner": 2}, "f_explore": {"xp": 16, "ore": 2, "hanner": 3, "credit": 1},
        "s02_camp": {"xp": 18, "hanner": 3}, "s03_companion": {"xp": 18, "char_mat": 1}, "f_ore": {"xp": 12, "ore": 4, "hanner": 2, "credit": 1},
        "s04_supply": {"xp": 20, "hanner": 3, "credit": 1}, "b_region": {"xp": 24, "ore": 1, "hanner": 3, "emblem": 1, "char_mat": 1, "credit": 1},
        "m_special": {"xp": 22, "hanner": 4, "emblem": 1, "char_mat": 1, "credit": 2},
        "s05_variant": {"xp": 24, "char_mat": 1}, "f_frost": {"xp": 26, "frostcore": 1, "hanner": 3, "char_mat": 1},
        "s06_upper": {"xp": 30, "frostcore": 1, "hanner": 4}, "s07_deep": {"xp": 30, "char_mat": 2, "hanner": 3},
        "s08_final": {"xp": 36, "frostcore": 1, "hanner": 5}, "e_abyss": {"xp": 30, "abyss": 2, "hanner": 5, "char_mat": 1},
        "o_select": {"xp": 28, "abyss": 2, "char_mat": 2, "trial_mark": 1}, "o_long": {"xp": 40, "abyss": 3, "char_mat": 2, "trial_mark": 2},
        "s09_epilogue": {"xp": 8}, "f_return": {"xp": 16, "ore": 3, "hanner": 3, "char_mat": 1},
    }
    for c, g in rep.items():
        add(f"R/{c}/repeat", c, "success", g)
    # 계정 최초 보상(계정 1회, 다음 회차에 다시 주지 않음)
    add("R/s00_prologue/first", "s00_prologue", "first_success", {"ap": 1})
    add("R/s01_training/first", "s01_training", "first_success", {"ap": 1})
    add("R/s02_camp/first", "s02_camp", "first_success", {"ap": 1, "ore": 2})
    add("R/s03_companion/first", "s03_companion", "first_success", {"char_mat": 2})
    add("R/b_region/first", "b_region", "first_success", {"ap": 1}, ["bp_t1"])
    add("R/m_special/first", "m_special", "first_success", {"char_mat": 2}, ["bp_t1"])
    add("R/s05_variant/first", "s05_variant", "first_success", {"ap": 1}, ["variant_manual"])
    add("R/s06_upper/first", "s06_upper", "first_success", {"ap": 2}, ["bp_t2"])
    add("R/s07_deep/first", "s07_deep", "first_success", {"ap": 1, "char_mat": 2}, ["deep_manual"])
    add("R/s08_final/first", "s08_final", "first_success", {"ap": 2})
    add("R/o_long/first", "o_long", "first_success", {"ap": 2}, ["echo_sigil"])
    add("R/f_return/first", "f_return", "first_success", {"char_mat": 2}, ["return_sigil"])
    # 회차 한정 보상: 계정·회차 ID마다 한 번(1회차 포함)
    for c, g in {"s04_supply": {"cycle_seal": 1}, "s06_upper": {"cycle_seal": 1, "ap": 1},
                 "s08_final": {"cycle_seal": 2, "ap": 1, "char_mat": 2}, "s09_epilogue": {"cycle_seal": 1, "hanner": 6},
                 "o_select": {"cycle_seal": 1, "char_mat": 2}}.items():
        add(f"R/{c}/cycle", c, "cycle_first_success", g, basis=V)
    return r


def claims():
    out = {}
    for L in range(2, 11):
        out[f"C/level_{L}"] = {"name": f"여정 레벨 {L}", "limit": "account_once", "requires": [cond("level", min=L)],
                               "grant": {"ap": 1}}
    for i, (n, g) in enumerate([(3, {"hanner": 4, "char_mat": 1}), (6, {"ore": 4, "ap": 1}), (10, {"char_mat": 2, "hanner": 6})], 1):
        out[f"C/supply_{i}"] = {"name": f"지역 보급 {i}단계(크레딧 {n})", "limit": "account_once",
                                "requires": [cond("earned", currency="credit", min=n)], "grant": g, "basis": R}
    out["C/cycle_supply"] = {"name": "회차 보급 상자(회차마다 1회)", "limit": "cycle",
                             "requires": [ms("P04")], "grant": {"hanner": 5, "ore": 3}, "basis": V}
    return out


MILESTONES = [
    ("P00", "출발", "r1", []),
    ("P01", "첫 훈련", "r1", [cleared("s01_training")]),
    ("P02", "탐색·야영지", "r1", [cleared("s02_camp")]),
    ("P03", "동료 배정", "r2", [cleared("s03_companion")]),
    ("P04", "지역 보급", "r2", [cleared("s04_supply"), cond("claimed", claim="C/supply_1")]),
    ("P05", "첫 제작(설계도 확보)", "r2", [ms("P04"), cond("item", item="bp_t1")]),
    ("P06", "액션 변형", "r3", [cleared("s05_variant")]),
    ("P07", "상위 장비(T2 설계도)", "r3", [cleared("s06_upper")]),
    ("P08", "심화 액티브", "r3", [cleared("s07_deep")]),
    ("P09", "결전 이후 반복", "r4", [cleared("s08_final")]),
    ("P10", "선택·장기 도전", "r4", [cond("any", of=[cleared("o_select"), cleared("o_long")])]),
    ("P11", "회차 전환", "r4", [cleared("s09_epilogue")]),
]


def plans():
    base = {
        "1": {"control": "guard_sword", "companions": ["lancer"], "builds": {"guard_sword": "guard_sword.b1"},
              "note": "1회차: 시작 액터로 성장축 개방과 완주"},
        "2": {"control": "marksman", "companions": ["guard_sword"], "builds": {"marksman": "marksman.b1"},
              "note": "2회차: 다른 액터(표식 사수)의 첫 실용 빌드"},
        "3": {"control": "guard_sword", "companions": ["marksman"], "builds": {"guard_sword": "guard_sword.b1"},
              "note": "3회차: 같은 장비로 액션·동료 조합"},
        "default": {"control": "guard_sword", "companions": ["marksman"], "note": "4회차 이후: 선택 도전과 재화 누적"},
    }
    protect = json.loads(json.dumps(base))
    protect["3"]["builds"] = {"guard_sword": "guard_sword.b2"}
    protect["default"]["builds"] = {"guard_sword": "guard_sword.b2"}
    protect["3"]["note"] = "3회차부터 엄호검 보호 변형 우선(같은 장비)"
    swap = json.loads(json.dumps(base))
    swap["3"]["companions"] = ["twin"]
    swap["default"]["companions"] = ["twin"]
    swap["3"]["note"] = "3회차부터 동료를 쌍날객으로"
    return {"guard_main": base, "guard_protect": protect, "companion_twin": swap}


def main():
    actors, actions, builds = build_actions()
    inv, learn = investments(actions)
    core = ["node_common_1", "t1_craft", "t1_mastery", "node_excl_1"]
    tail = ["t2_craft", "t2_mastery", "node_common_2", "node_excl_2", "statgear_1", "statgear_2", "t2_refine",
            "node_common_3"]
    def stage(k):                                   # 액터별 습득 단계: 액티브 2→3→4, 변형 1→2
        return [x for x in learn if actions[x[:-6]]["kind"] == k]
    acts_by_stage = [[x for i, x in enumerate(stage("active")) if i % 3 == n] for n in range(3)]
    vars_by_stage = [[x for i, x in enumerate(stage("variant")) if i % 2 == n] for n in range(2)]
    t2 = ["t2_craft", "t2_mastery"]
    rest = ["node_common_2", "statgear_1", "statgear_2", "t2_refine", "node_common_3"]
    balanced = (core + acts_by_stage[0] + vars_by_stage[0] + ["node_excl_2"] + acts_by_stage[1] + t2
                + acts_by_stage[2] + vars_by_stage[1] + rest)
    weapon_first = core + t2 + ["node_excl_2"] + acts_by_stage[0] + acts_by_stage[1] + acts_by_stage[2] \
        + vars_by_stage[0] + vars_by_stage[1] + rest
    action_first = core + ["node_excl_2"] + sum(acts_by_stage, []) + sum(vars_by_stage, []) + t2 + rest
    goals = {
        "G0": {"stage": "G0", "name": "T1 숙련: 무기 공격 +2(주 액터)", "population": "all", "scope": "character",
               "required_investments": ["t1_craft", "t1_mastery"], "target": {"stat": "attack", "lines": ["weapon"], "min": 2},
               "deadline": {"unit": "play_minutes", "value": 150}, "basis": R, "purpose": "장비 성장"},
        "C1A": {"stage": "C1", "name": "1회차 완주(P11 도달)", "population": "all", "scope": "account", "cycle": 1,
                "required_investments": [], "target": {"type": "milestone", "milestone": "P11", "min": 1},
                "deadline": {"unit": "cycle_minutes", "value": 420}, "basis": V, "purpose": "1회차: 완주"},
        "C1B": {"stage": "C1", "name": "1회차 성장축 개방(무기 T1 숙련·변형 습득·동료 배정)", "population": "all",
                "scope": "character", "cycle": 1, "required_investments": ["t1_craft", "t1_mastery"],
                "target": {"type": "conditions", "all": [cond("learned_count", kind="variant", min=1),
                                                         cond("companion_assigned")], "min": 1},
                "deadline": {"unit": "cycle_minutes", "value": 420}, "basis": V, "purpose": "1회차: 성장축 개방"},
        "C2": {"stage": "C2", "name": "2회차 표식 사수 첫 실용 빌드", "population": "all", "scope": "character", "cycle": 2,
               "actor": "marksman", "required_investments": ["t1_craft", "t1_mastery"],
               "target": {"type": "build", "build": "marksman.b1", "min": 1},
               "deadline": {"unit": "cycle_minutes", "value": 300}, "basis": V, "purpose": "2회차: 다른 액터의 첫 실용 빌드"},
        "C3": {"stage": "C3", "name": "3회차 주 액터 액션축 완성(액티브 4·변형 2·T2 숙련)", "population": "all",
               "scope": "character", "cycle": 3, "required_investments": ["t2_craft", "t2_mastery"],
               "target": {"type": "conditions", "all": [cond("learned_count", kind="active", min=4),
                                                        cond("learned_count", kind="variant", min=2)], "min": 1},
               "deadline": {"unit": "cycle_minutes", "value": 300}, "basis": V, "purpose": "3회차: 같은 장비에서 액션·동료 조합"},
        "C4": {"stage": "C4", "name": "4회차 선택·장기 도전(P10)", "population": "all", "scope": "account", "cycle": 4,
               "required_investments": [], "target": {"type": "milestone", "milestone": "P10", "min": 1},
               "deadline": {"unit": "cycle_minutes", "value": 300}, "basis": V, "purpose": "4회차 이후: 선택 도전·재화 누적"},
        "C5": {"stage": "C5", "name": "5회차 완주(P11)", "population": "all", "scope": "account", "cycle": 5,
               "required_investments": [], "target": {"type": "milestone", "milestone": "P11", "min": 1},
               "deadline": {"unit": "cycle_minutes", "value": 300}, "basis": V, "purpose": "5회차: 같은 규칙·데이터로 실행"},
    }
    pack = {
        "pack": {"id": "vdf_campaign", "version": "1.0.0", "schema": "growth-pack/3",
                 "title": "디파잉 페이트 스타일 캠페인: 액션·수평 성장·다회차(가상 액터 12명, 이정표 P00~P11)",
                 "data_notice": "디파잉 페이트의 구조를 참고한 가상 팩입니다. 액터 12명·액션·이정표·다회차(NG+) 규칙과 "
                                "모든 수치는 가상이며 원작 공식 사양이 아닙니다."},
        "provenance": {
            "legend": {"official_rule": "공식 자료로 확인한 구조 규칙(수치 아님)", "requested_spec": "요청 사양으로 정한 구조·수치(가상)",
                       "virtual": "가상 수치·가정"},
            "official_rules": [
                {"id": "journey_shared", "rule": "여정 레벨은 모든 캐릭터가 공유한다", "source": "2026-04 공식 AMA (docs/01)"},
                {"id": "abilities_split", "rule": "어빌리티는 공용과 캐릭터 전용으로 나뉜다", "source": "2025 알파 성장 가이드 (docs/01)"},
                {"id": "blueprint_or", "rule": "설계도는 보스 처치 또는 특수 임무로 얻고 계정 단위, 제작은 캐릭터별",
                 "source": "2025 알파 성장 가이드 (docs/01)"},
                {"id": "companion_shared", "rule": "동료는 플레이 캐릭터와 같은 성장 항목을 쓰고 역할을 바꿔도 진행이 남는다",
                 "source": "동료 공식 공지 (docs/01)"}],
            "requested_structure": [
                "플레이어블 액터 12명(가상 이름·대표 행동), 원형과 성장 상태 분리, 조작자·동료 동시 배정 금지",
                "액터마다 대표 액션 1, 액티브 4(초기 1·해금 3), 대표 액션 변형 2. 액티브 2개 장착, 변형은 하나만",
                "액션: 발동 기회 → 선행 조건 → 자원·재사용 대기 → 효과 → 실패·취소",
                "네 구간(지역·화면 분류) 안의 진행 이정표 P00~P11",
                "캠페인 회차(NG+): 계정 여정·액터·기술·노드·설계도·장비·재고 유지, 스토리·회차 한정 보상 자격만 초기화",
                "T1 제작 광석 7·Hanner 5, 숙련 휘장 3·Hanner 2 → +2, T2 교체 후 +4(1차 사양 재사용)"],
            "unsupported": ["실시간 전투(프레임·히트박스·적 AI)", "액션의 피해량이 전투 성공률을 바꾸는 효과",
                            "보스 재도전 대기", "탐색 상자·소모 회복품", "외형 커스터마이징", "멀티 플레이"]},
        "currencies": {
            "xp": {"name": "여정 XP", "spendable": False, "role": "여정 레벨(계정)"},
            "ap": {"name": "AP", "role": "공용·전용 노드, 액티브·변형 습득"},
            "ore": {"name": "광석", "role": "무기 제작·스탯 장비"}, "hanner": {"name": "Hanner", "role": "공용 재화"},
            "emblem": {"name": "휘장", "role": "T1 숙련"}, "frostcore": {"name": "서리핵", "role": "T2 숙련"},
            "char_mat": {"name": "전용 재료", "role": "액티브·변형 습득(모든 액터가 공유하는 계정 재고)"},
            "credit": {"name": "보급 크레딧", "spendable": False, "role": "지역 보급 단계(3·6·10)"},
            "abyss": {"name": "심연 조각", "role": "반복 엔드게임"},
            "trial_mark": {"name": "도전 증표", "role": "선택·장기 도전 누적(4회차 이후 재화 누적 비교)"},
            "cycle_seal": {"name": "회차 인장", "role": "회차 한정 보상: 공용 노드 3·T2 정련"}},
        "items": {"bp_t1": {"name": "T1 설계도", "scope": "account"}, "bp_t2": {"name": "T2 설계도", "scope": "account"},
                  "variant_manual": {"name": "변형 교본", "scope": "account"}, "deep_manual": {"name": "심화 교본", "scope": "account"},
                  "echo_sigil": {"name": "회랑의 인장(장기 도전)", "scope": "account"},
                  "return_sigil": {"name": "옛 야영지의 인장(2회차 복귀)", "scope": "account"}},
        "stats": {"attack": {"name": "공격", "lines": {"weapon": "무기", "exclusive_node": "전용 노드"}},
                  "survival": {"name": "생존", "lines": {"common_node": "공용 노드", "stat_gear": "스탯 장비"}}},
        "levels": {"name": "여정 레벨", "currency": "xp", "thresholds": [30, 80, 150, 240, 350, 480, 630, 800, 1000],
                   "basis": V},
        "slots": {"weapon": {"name": "무기"}, "stat_gear": {"name": "스탯 장비"}},
        "gear": {"t1_weapon": {"name": "T1 무기", "slot": "weapon", "ilvl": 10, "tier": 1,
                               "effects": [{"stat": "attack", "line": "weapon", "value": 0}], "basis": R},
                 "t2_weapon": {"name": "T2 무기", "slot": "weapon", "ilvl": 20, "tier": 2,
                               "effects": [{"stat": "attack", "line": "weapon", "value": 0}], "basis": R},
                 "statgear_1": {"name": "스탯 장비 I", "slot": "stat_gear", "ilvl": 10, "tier": 1,
                                "effects": [{"stat": "survival", "line": "stat_gear", "value": 2}], "basis": V},
                 "statgear_2": {"name": "스탯 장비 II", "slot": "stat_gear", "ilvl": 20, "tier": 2,
                                "effects": [{"stat": "survival", "line": "stat_gear", "value": 4}], "basis": V}},
        "calendar": {"sessions_per_day": 1, "days_per_week": 7},
        "regions": {"r1": {"name": "구역 1: 입문"}, "r2": {"name": "구역 2: 지역 제작"},
                    "r3": {"name": "구역 3: 상위 장비"}, "r4": {"name": "구역 4: 반복 엔드게임"}},
        "milestones": [{"id": i, "name": n, "region": r, "when": w} for i, n, r, w in MILESTONES],
        "opportunity_types": {
            "incoming": {"name": "적 공격", "side": "player"}, "opening": {"name": "빈틈", "side": "player"},
            "combo": {"name": "연계 구간", "side": "player"}, "stagger": {"name": "적 경직", "side": "player"},
            "cast": {"name": "적 시전", "side": "player"}, "charge": {"name": "충전 기회", "side": "player"},
            "mark": {"name": "표식 기회", "side": "player"}, "zone": {"name": "거점 위치", "side": "player"},
            "ally_incoming": {"name": "동료 쪽 적 공격", "side": "ally", "as": "incoming"},
            "ally_opening": {"name": "동료 쪽 빈틈", "side": "ally", "as": "opening"}},
        "actors": actors, "actions": actions, "builds": builds,
        "party": {"active_slots": 2, "companion_slots": 1, "companion_requires": [cond("any", of=[ms("P03"), cond("cycle", min=2)])], "companion_weight": 0.5,
                  "note": "동료 장비 공격·생존 합의 절반을 전투 성공률 보정에 더한다(가상)"},
        "campaign": {"max_cycles": 5, "complete_when": [ms("P11")],
                     "carry": "계정 여정·액터 해금·습득 액션·노드·설계도·장비·재고 유지",
                     "reset": "회차 초기화 콘텐츠(cycle_reset)의 클리어·해금, 이정표, 회차 한정 보상(cycle_first_success·limit=cycle) 자격",
                     "inventory_caps": {"hanner": 60, "ore": 40, "char_mat": 30},
                     "exchange": [{"from": "hanner", "to": "char_mat", "rate": 10, "keep": 20}],
                     "note": "재고 상한·환전은 비교 옵션(기본 끔). 수치 가상"},
        "contents": contents(),
        "reward_rules": rules(),
        "reward_plans": {"A": {"name": "기본 지급", "note": "가상"}},
        "claims": claims(),
        "investments": inv,
        "goals": goals,
        "profiles": {"novice": {"name": "초보", "timing": 0.55, "success": {c: v[0] for c, v in SUCCESS.items()}},
                     "expert": {"name": "숙련", "timing": 0.8, "success": {c: v[1] for c, v in SUCCESS.items()}}},
        "cohorts": {"novice_25": {"profile": "novice", "session_minutes": 25, "label": "초보·25분"},
                    "expert_25": {"profile": "expert", "session_minutes": 25, "label": "숙련·25분"},
                    "novice_50": {"profile": "novice", "session_minutes": 50, "label": "초보·50분"},
                    "expert_50": {"profile": "expert", "session_minutes": 50, "label": "숙련·50분"}},
        "combat": {"stat_bonus_per_point": 0.012, "min_rate": 0.05, "max_rate": 0.97,
                   "note": "장비·노드의 공격+생존 1점당 성공률 +1.2%p(가상). 액션 습득은 성공률을 바꾸지 않는다"},
        "observation": {"max_sessions": 40, "min_minutes": 2000, "note": "관측 40세션(25분 코호트 1000분·50분 코호트 2000분) 또는 5회차 완주까지(가상)"},
        "policies": {
            "choice": {"type": "goal_directed", "item_weight": 1000, "story_min_rate": 0.35},
            "investment_priority": {"balanced": balanced, "weapon_first": weapon_first, "action_first": action_first},
            "investment_timing": {"immediate": "우선순위대로 즉시", "reserve": "상위 항목 비용 보호", "hold": "투자 안 함(검증용)"},
            "actor_plans": plans(),
            "defaults": {"plan": "A", "priority": "balanced", "timing": "immediate", "claims": True,
                         "options": {"limits": False, "inventory_cap": False, "exchange": False},
                         "actor_plan": "guard_main", "evaluation_actor": "guard_sword", "max_cycles": 5,
                         "auto_next_cycle": True, "cycle_linger_minutes": 240}},
    }
    out = ROOT / "packs" / "vdf_campaign.json"
    out.write_text(json.dumps(pack, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(out, len(actors), "actors", len(actions), "actions", len(inv), "investments")


if __name__ == "__main__":
    main()
