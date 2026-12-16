"""39차 엑셀 원본(기준판·검산판·확장판) 처음 만들기.

한 번 쓰는 저작 도구다. 만든 뒤에는 packs/workbook/*.xlsx가 유일한 편집 원본이고, 앱은 엑셀만 읽는다.
- 기준판: packs/last_light.json 1.2.0 + 정책 시드를 그대로 이관(경제 수치 동일). 정산 규칙만 fixed_point를 설정 표에 적는다.
- 검산판 B~D: 기준판 + 폐갱 구조 1개(rescue_variant). A는 기준판 그대로.
- 확장판: 기존 43개 + 부록 A의 53개(지시서 표를 그대로 파싱) + 품목 8 + 성장 48 + 로드맵 96행 + 목표.
  로드맵 목표 분은 확장판을 성공 고정(모든 성공률 1)으로 자동 진행한 기준 실행에서 각 단계의 기준 사건이 일어난 회차 내 분이다.

실행: python tools/build_expansion39.py   (결과: packs/workbook/)
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from growthsim import roadmap as RM  # noqa: E402
from growthsim.pack import load_pack, validate_pack, variant_settings  # noqa: E402
from growthsim.workbook import combat_base_of, combat_with_meta, compile_book, export_workbook  # noqa: E402

STAMP = datetime(2026, 12, 1, tzinfo=timezone.utc)  # 재생성해도 같은 바이트(저작 시각 고정)
OUT = ROOT / "packs" / "workbook"
SPEC = ROOT / "docs" / "39-excel-roadmap" / "CLAUDE-39.md"
COMBAT_FILE = "combat_last_light_39.json"
COMBAT_FILE_X = "combat_last_light_ex39.json"

KIND = {"스토리": "story", "필드 탐색": "field", "반복 미션": "mission", "보스": "boss", "선택 도전": "optional",
        "엔드게임": "endgame"}
FAIL_RATIO = {"story": 0.6, "field": 0.55, "mission": 0.55, "boss": 0.6, "optional": 0.5, "endgame": 0.6}
PURPOSE = {"story": "다음 지역·시스템을 열고 최소 성장을 보장", "field": "지역 재료를 반복해서 모으는 탐색",
           "mission": "특정 부족분을 메우는 반복 의뢰", "boss": "질적 전환과 첫 처치 보상",
           "optional": "플레이 방식 확장과 추가 보상", "endgame": "후속 회차의 장기 투자 재료"}

NEW_MATERIALS = OrderedDict([
    ("tide_knot", {"name": "물결 매듭", "kind": "material", "origin": "r1",
                   "role": "나루 구조대·나루 엄호 지시·1지역 캐릭터 연계·2회차 장기 성장이 나눠 쓰는 1지역 재료"}),
    ("press_plate", {"name": "압축 강판", "kind": "material", "origin": "r2",
                     "role": "선별 공방·선별장 교대 지시·2지역 캐릭터 연계·3회차 장기 성장이 나눠 쓰는 2지역 재료"}),
    ("ice_resin", {"name": "빙결 수지", "kind": "material", "origin": "r3",
                   "role": "해빙 작업대·수문 해빙 지시·3지역 캐릭터 연계·4회차 장기 성장이 나눠 쓰는 3지역 재료"}),
    ("lamp_wick", {"name": "등불 심지", "kind": "material", "origin": "r4",
                   "role": "등대 정비소·등대 신호 지시·4지역 캐릭터 연계·5회차 장기 성장이 나눠 쓰는 4지역 재료"}),
])
NEW_HOLDINGS = OrderedDict([
    ("ferry_pass", {"name": "도선 허가증", "scope": "account", "role": "안개 수로 활동과 나루 구조대의 자격(소비하지 않음)"}),
    ("roll_plan", {"name": "압연 도면", "scope": "account", "role": "가열로 재점화와 선별 공방의 자격(소비하지 않음)"}),
    ("thaw_log", {"name": "해빙 기록", "scope": "account", "role": "수몰 기록실·얼음 종지기·해빙실과 해빙 작업대의 자격"}),
    ("lighthouse_key", {"name": "등대 열쇠", "scope": "account", "role": "등대 내부 활동과 등대 정비소의 자격(소비하지 않음)"}),
])

# 기존 43개 활동의 ACT(기획 편성). 지역별 3 ACT.
ACT_OF = {
    "s00_prologue": 1, "s01_training": 1, "x26_r1_jetty": 1, "f_explore": 1, "x26_r1_drybank": 1, "x26_r1_bell": 1,
    "s02_camp": 2, "x26_r1_footbridge": 2, "x26_r1_hound": 2, "f_return": 3, "x26_r1_ebb": 3,
    "s03_companion": 4, "f_ore": 4, "x26_r2_chain": 4, "x26_r2_guard": 4,
    "s04_supply": 5, "x26_r2_sieve": 5, "x26_r2_hammer": 5, "x26_r2_redoubt": 5, "b_region": 5,
    "m_special": 6, "x26_r2_wagon": 6,
    "s05_variant": 7, "f_frost": 7, "x26_r3_shunt": 7, "x26_r3_echo": 7,
    "s06_upper": 8, "x26_r3_glass": 8, "x26_r3_ringer": 8,
    "s07_deep": 9, "x26_r3_pursuit": 9, "x26_r3_brazier": 9,
    "s08_final": 10, "x26_r4_beacon": 10, "x26_r4_reeds": 10,
    "o_select": 11, "o_long": 11, "x26_r4_pillar": 11,
    "s09_epilogue": 12, "e_abyss": 12, "x26_r4_warden": 12, "x26_r4_mirror": 12, "x26_r4_lantern": 12,
}

# 캐릭터별 신규 연계(연계 준비 1 + 선택 분기 2). 바탕 액션은 그 캐릭터의 첫 습득 액티브(첫 계열 투자로 배운다).
# 분기마다 발동 조건(trigger)·효과(effect)·허용 구간·장착 중 효과가 서로 다르다.
COMBOS = {
    "guard_sword": ("r1", "도발 뒤 버티기 준비", 2,
                    ("도발 뒤 역습", "followup", "incoming", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
                    ("도발 뒤 숨 고르기", "restore", "cast", "1", None, {"minutes": -1, "region": "r1"})),
    "flash_sword": ("r1", "잔상 연계 준비", 3,
                    ("잔상 추격", "followup", "opening", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
                    ("잔상 회수", "restore", "incoming", "2", None, {"stat": "survival", "line": "combo2", "value": 1})),
    "heavy": ("r1", "지면 강타 연계 준비", 2,
              ("강타 뒤 충전 회수", "restore", "charge", "1", None, {"stat": "attack", "line": "combo2", "value": 1}),
              ("강타 뒤 동료 엄호", "guard_ally", "ally_incoming", "timing_retry", "ally_present",
               {"stat": "survival", "line": "combo2", "value": 1})),
    "lancer": ("r2", "장대 도약 연계 준비", 2,
               ("도약 뒤 꿰뚫기", "followup", "opening", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
               ("도약 뒤 거리 회복", "restore", "cast", "1", None, {"minutes": -1, "region": "r2"})),
    "twin": ("r2", "교차 막기 연계 준비", 3,
             ("막기 뒤 난무", "followup", "stagger", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
             ("막기 뒤 동료 엄호", "guard_ally", "ally_incoming", "timing_retry", "ally_present",
              {"stat": "survival", "line": "combo2", "value": 1})),
    "warder": ("r2", "방벽 연계 준비", 4,
               ("방벽 반사", "followup", "incoming", None, None, {"stat": "survival", "line": "combo2", "value": 1}),
               ("방벽 흡수", "restore", "zone", "2", None, {"minutes": -1, "region": "r2"})),
    "marksman": ("r3", "후퇴 사격 연계 준비", 3,
                 ("후퇴 뒤 저격", "followup", "mark", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
                 ("후퇴 엄호 사격", "guard_ally", "ally_incoming", "timing_retry", "ally_present",
                  {"minutes": -1, "region": "r3"})),
    "suppressor": ("r3", "버티기 연계 준비", 2,
                   ("버틴 뒤 밀어내기", "followup", "opening", None, None,
                    {"stat": "attack", "line": "combo2", "value": 1}),
                   ("버티며 숨 고르기", "restore", "stagger", "1", None,
                    {"stat": "survival", "line": "combo2", "value": 1})),
    "pulse": ("r3", "첫 파동 연계 준비", 3,
              ("파동 뒤 맥동탄", "followup", "opening", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
              ("파동 뒤 위상 회수", "restore", "cast", "2", None, {"minutes": -1, "region": "r3"})),
    "tempo": ("r4", "첫 박자 연계 준비", 2,
              ("박자 뒤 강박", "followup", "stagger", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
              ("박자 뒤 쉼표", "restore", "combo", "1", None, {"stat": "survival", "line": "combo2", "value": 1})),
    "bastion": ("r4", "첫 거점 연계 준비", 4,
                ("거점 뒤 일제 사격", "followup", "zone", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
                ("거점 뒤 동료 엄호", "guard_ally", "ally_incoming", "timing_retry", "ally_present",
                 {"minutes": -1, "region": "r4"})),
    "echo": ("r4", "첫 메아리 연계 준비", 3,
             ("메아리 뒤 공명", "followup", "combo", None, None, {"stat": "attack", "line": "combo2", "value": 1}),
             ("메아리 뒤 정적 회복", "restore", "cast", "2", None, {"stat": "survival", "line": "combo2", "value": 1})),
}
REGION_MAT = {"r1": "tide_knot", "r2": "press_plate", "r3": "ice_resin", "r4": "lamp_wick"}
REGION_MS = {"r1": "P02", "r2": "P04", "r3": "P07", "r4": "P09"}
COMBO_CYCLE = {"marksman": 2}           # 리오는 2회차 조작 캐릭터: 연계 준비를 2회차부터 연다

FACILITIES = [
    ("camp39_ferry", "나루 구조대", "r1", "P02", "ferry_pass", {"tide_knot": 3, "hanner": 4}, "exp39_006", "grip_leather"),
    ("camp39_press", "선별 공방", "r2", "P04", "roll_plan", {"press_plate": 3, "ore": 2, "hanner": 5}, "exp39_018",
     "alloy_chip"),
    ("camp39_thaw", "해빙 작업대", "r3", "P07", "thaw_log", {"ice_resin": 3, "frostcore": 1, "hanner": 6}, "exp39_033",
     "frostcore"),
    ("camp39_lamp", "등대 정비소", "r4", "P09", "lighthouse_key", {"lamp_wick": 4, "abyss": 1, "hanner": 8}, "exp39_046",
     "abyss"),
]
ALLY_ORDERS = [
    ("ally39_ferry", "나루 엄호 지시", "r1", "P03", {"tide_knot": 3, "ap": 1}, -2),
    ("ally39_press", "선별장 교대 지시", "r2", "P04", {"press_plate": 3, "ap": 2}, -2),
    ("ally39_thaw", "수문 해빙 지시", "r3", "P07", {"ice_resin": 3, "ap": 2}, -2),
    ("ally39_lamp", "등대 신호 지시", "r4", "P09", {"lamp_wick": 3, "ap": 2}, -3),
]

def rescue_variant(pack, success_min, first_ap, fail_min=4, profile_from="x26_r2_chain"):
    """검산판 B~D: 폐갱 구조 한 개만 넣는다(전투 프로필은 광차 끌어올리기, P05 해금, 지급 교체). 저작 도구 전용."""
    q = copy.deepcopy(pack)
    ch = q["contents"][profile_from]
    c = OrderedDict(copy.deepcopy(ch))
    c.update(name="폐갱 구조", kind="mission", region="r2", minutes={"success": success_min, "fail": fail_min},
             unlock=[{"type": "milestone", "milestone": "P05"}], profile=profile_from)
    c.pop("design", None)
    q["contents"]["z39_rescue"] = c
    q["reward_rules"]["R/z39_rescue/repeat"] = {"content": "z39_rescue", "when": "success", "grant": {"ore": 2}}
    q["reward_rules"]["R/z39_rescue/first"] = {"content": "z39_rescue", "when": "first_success",
                                               "grant": {"ap": first_ap}}
    for pr in q["profiles"].values():
        pr["success"]["z39_rescue"] = pr["success"][profile_from]
    return q

LONG_TERM = [
    ("long39_c2", "물길 숙련", 2, "P02", {"trial_mark": 2, "tide_knot": 4}, ("survival", 1)),
    ("long39_c3", "압연 단련", 3, "P04", {"trial_mark": 3, "press_plate": 4}, ("attack", 1)),
    ("long39_c4", "해빙 결속", 4, "P07", {"trial_mark": 4, "ice_resin": 5}, ("survival", 1)),
    ("long39_c5", "등대 맹세", 5, "P09", {"trial_mark": 5, "lamp_wick": 6}, ("attack", 1)),
]


def parse_appendix():
    rows = []
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        if not re.match(r"^(exp39_\d{3}|z39_rescue) \|", line):
            continue
        f = [x.strip() for x in line.split("|")]
        rows.append(dict(key=f[0], region=f[1], act=int(f[2]), min_cycle=int(f[3]), kind=KIND[f[4]], name=f[5],
                         entry=f[6], success=int(f[7]), each=f[8], first=f[9], cyc=f[10], role=f[11]))
    assert len(rows) == 53, len(rows)
    return rows


def grants(text, name2key):
    out = OrderedDict()
    if text == "-":
        return out
    for part in text.split(","):
        m = re.match(r"^(.+?)\s+(\d+)$", part.strip())
        out[name2key[m.group(1)]] = int(m.group(2))
    return out


def ensure_rule(P, rid, content, when, g, holdings):
    if not g:
        return
    r = OrderedDict([("content", content), ("when", when), ("grant", {})])
    for k, q in g.items():
        if k in holdings:
            r.setdefault("items", []).append(k)
        else:
            r["grant"][k] = q
    P["reward_rules"][rid] = r


def first_learn(P, a):
    for iid, inv in P["investments"].items():
        if inv.get("actor") == a and inv.get("teaches") and any(
                c.get("type") == "invested" and c.get("investment") == "node_excl_1" for c in inv["requires"]):
            return iid, inv["teaches"][0]
    raise KeyError(a)


def build_expansion(base):
    P = copy.deepcopy(base)
    P["pack"].update(id="last_light_ex39", version="39.0.0", title="마지막 등대 확장판 · 네 지역 열두 ACT",
                     data_notice="가상 액션 RPG의 경제 검토용 데이터입니다(39차 확장판 제안 규격, 공식 수치 아님).")
    P["pack"]["parent"] = {"id": base["pack"]["id"], "version": base["pack"]["version"]}
    P["stats"]["attack"]["lines"]["combo2"] = "연계 분기(장착 중)"
    P["stats"]["attack"]["lines"]["long_term"] = "장기 성장"
    P["stats"]["survival"]["lines"]["combo2"] = "연계 분기(장착 중)"
    P["stats"]["survival"]["lines"]["long_term"] = "장기 성장"
    P["currencies"].update(copy.deepcopy(NEW_MATERIALS))
    P["items"].update(copy.deepcopy(NEW_HOLDINGS))
    name2key = {v["name"]: k for k, v in {**P["currencies"], **P["items"]}.items()}
    rname = {v["name"]: k for k, v in P["regions"].items()}
    holdings = set(P["items"])
    for k, c in P["contents"].items():
        c["act"] = ACT_OF[k]
    # 39차 빌드 검증에서 찾은 기준판 결함(기준판은 동결, 확장판에서만 수정): 템포의 박자(beat)는 시작 0·재생 0이고
    # 얻는 액션이 없어 강박(1)·박자 막기(2)·마무리(3)가 영원히 발동하지 않았다. 대표 액션 박자 베기가 성공할 때 1 쌓는다.
    P["actions"]["tempo.beat"]["gain"] = {"beat": 1}
    # 신규 53개
    by_rk = defaultdict(list)
    for k, c in base["contents"].items():
        by_rk[(c["region"], c["kind"])].append(k)
    rot = defaultdict(int)
    for row in parse_appendix():
        k, reg = row["key"], rname[row["region"]]
        if k == "z39_rescue":
            prof = "x26_r2_chain"
        else:
            cands = by_rk.get((reg, row["kind"])) or [x for x in base["contents"] if base["contents"][x]["kind"] == row["kind"]]
            prof = cands[rot[(reg, row["kind"])] % len(cands)]
            rot[(reg, row["kind"])] += 1
        src = base["contents"][prof]
        unlock = [{"type": "cycle", "min": row["min_cycle"]}]
        for part in row["entry"].split("+"):
            part = part.strip()
            unlock.append({"type": "milestone", "milestone": part} if re.match(r"^P\d\d$", part)
                          else {"type": "item", "item": name2key[part]})
        fail = 4 if k == "z39_rescue" else max(2, math.ceil(row["success"] * FAIL_RATIO[row["kind"]]))
        c = OrderedDict([("name", row["name"]), ("kind", row["kind"]), ("region", reg),
                         ("minutes", {"success": row["success"], "fail": fail}), ("unlock", unlock),
                         ("cycle_reset", True)])
        if row["kind"] != "story":
            c["optional"] = True
        c["opportunities"] = copy.deepcopy(src.get("opportunities") or {})
        c["interrupt"] = src.get("interrupt", 0)
        if src.get("pattern"):
            c["pattern"] = src["pattern"]
        c.update(act=row["act"], purpose=f"{PURPOSE[row['kind']]}: {row['name']}", reward_role=row["role"],
                 profile=prof)
        P["contents"][k] = c
        for pn, pr in P["profiles"].items():
            pr["success"][k] = pr["success"][prof]
        each = grants(row["each"], name2key)
        if k == "z39_rescue":
            each, first = OrderedDict(ore=2), OrderedDict(ap=2)
        else:
            first = grants(row["first"], name2key)
        ensure_rule(P, f"R/{k}/repeat", k, "success", each, holdings)
        ensure_rule(P, f"R/{k}/first", k, "first_success", first, holdings)
        ensure_rule(P, f"R/{k}/cycle", k, "cycle_first_success", grants(row["cyc"], name2key), holdings)
    # 대체 공급처: 같은 주 품목을 매 성공으로 주는 다른 활동
    succ_items = defaultdict(list)
    for rid, r in P["reward_rules"].items():
        if r["when"] == "success":
            for it in r.get("grant", {}):
                succ_items[it].append(r["content"])
    for k, c in P["contents"].items():
        if k in base["contents"]:
            continue
        r = P["reward_rules"].get(f"R/{k}/repeat")
        main = next(iter((r or {}).get("grant") or {}), None)
        if main:
            alt = [x for x in succ_items[main] if x != k][:2]
            c["alt_source"] = ", ".join(alt) if alt else "없음(단독 공급)"
    add_growth(P)
    add_policies(P)
    add_goals_placeholder(P)
    return P


def add_growth(P):
    invs = P["investments"]
    new = []
    for a, (reg, fname, window, va, vb) in COMBOS.items():
        learn_iid, action = first_learn(P, a)
        mat = REGION_MAT[reg]
        grp = f"{action}.mod2"
        base_k = f"{a}.combo2.base"
        cyc = COMBO_CYCLE.get(a, 1)
        invs[base_k] = OrderedDict([
            ("name", fname), ("scope", "character"), ("actor", a),
            ("requires", [{"type": "cycle", "min": cyc}, {"type": "milestone", "milestone": REGION_MS[reg]},
                          {"type": "invested", "investment": learn_iid}]),
            ("cost", {mat: 2, "ap": 1}), ("effects", []),
            ("mod", OrderedDict([("action", action), ("kind", "foundation"), ("effect", "set_marker"),
                                 ("trigger", "action_success"), ("window", window), ("resource", None),
                                 ("param", str(window)), ("condition", action)])),
            ("axis", "action"), ("effect_text", f"{P['actions'][action]['name']} 성공 뒤 {window}번의 전투 기회 동안 분기를 이을 수 있다"),
            ("metric", "표지 생성·만료·환급 수")])
        new.append(base_k)
        for tag, (vname, eff, trig, param, cond, eqe), cost in (
                ("a", va, {"ap": 2, mat: 2}), ("b", vb, {mat: 3, "hanner": 3})):
            k = f"{a}.combo2.{tag}"
            md = OrderedDict([("action", action), ("kind", "variant"), ("effect", eff), ("trigger", trig),
                              ("window", window), ("resource", None), ("param", param), ("condition", cond),
                              ("group", grp)])
            eq = "공격 +1(장착 중)" if eqe.get("stat") == "attack" else (
                "생존 +1(장착 중)" if eqe.get("stat") == "survival" else f"{eqe.get('region')} 활동 성공 시간 {eqe['minutes']}분(조작 중)")
            invs[k] = OrderedDict([
                ("name", vname), ("scope", "character"), ("actor", a),
                ("requires", [{"type": "cycle", "min": cyc}, {"type": "invested", "investment": base_k}]),
                ("cost", cost), ("effects", []), ("mod", md), ("equip_effects", [eqe]), ("axis", "action"),
                ("effect_text", f"{P['opportunity_types'][trig]['name']} 때 {({'followup': '후속 일격', 'restore': '전투 자원 회복', 'guard_ally': '동료 입력 재시도'})[eff]} · {eq}"),
                ("metric", "장착·발동 기회·실제 발동, 장착 중 효과로 바뀐 성공률·시간")])
            new.append(k)
    for k, name, reg, ms, hold, cost, content, item in FACILITIES:
        invs[k] = OrderedDict([
            ("name", name), ("scope", "account"),
            ("requires", [{"type": "cycle", "min": 1}, {"type": "milestone", "milestone": ms},
                          {"type": "item", "item": hold}]),
            ("cost", cost), ("effects", []), ("slot", "camp"),
            ("grants_on", [{"method": "activity_success", "contents": [content], "region": reg,
                            "grant": {item: 1}, "limit": "cycle_first_while_owned"}]),
            ("axis", "camp"),
            ("effect_text", f"투자 뒤 회차마다 {P['contents'][content]['name']} 첫 성공에 {P['currencies'][item]['name']} 1 추가(소급 없음)"),
            ("metric", f"{P['currencies'][item]['name']} 추가 수령량과 첫 투자 시각")])
        new.append(k)
    for k, name, reg, ms, cost, mins in ALLY_ORDERS:
        invs[k] = OrderedDict([
            ("name", name), ("scope", "account"),
            ("requires", [{"type": "cycle", "min": 1}, {"type": "milestone", "milestone": ms},
                          {"type": "companion_assigned"}]),
            ("cost", cost), ("effects", []), ("slot", "ally_drill"),
            ("equip_effects", [{"minutes": mins, "region": reg}]), ("axis", "companion"),
            ("effect_text", f"동료가 {P['regions'][reg]['name']} 활동을 거들어 성공 시간 {mins}분. 지시는 하나만 장착(나중 것으로 교체, 비용 환급 없음)"),
            ("metric", "장착 기간, 지역 활동 성공 시간 합계 차이")])
        new.append(k)
    for k, name, cyc, ms, cost, (stat, val) in LONG_TERM:
        invs[k] = OrderedDict([
            ("name", name), ("scope", "account"),
            ("requires", [{"type": "cycle", "min": cyc}, {"type": "milestone", "milestone": ms}]),
            ("cost", cost), ("effects", [{"stat": stat, "line": "long_term", "value": val}]), ("axis", "long"),
            ("effect_text", f"{cyc}회차부터 여는 계정 장기 성장: {'공격' if stat == 'attack' else '생존'} +{val}(전 캐릭터 성공률)"),
            ("metric", "도전 증표 잔고와 다음 회차 성공률")])
        new.append(k)
    pr = P["policies"]["investment_priority"]
    combos = [k for k in new if ".combo2." in k]
    others = [k for k in new if ".combo2." not in k]
    camp = [k for k in others if k.startswith("camp39_")]
    ally = [k for k in others if k.startswith("ally39_")]
    lng = [k for k in others if k.startswith("long39_")]
    # balanced: 지역 설비를 기존 설비 다음, 연계는 기존 연계 다음, 동료 지시·장기 성장은 끝
    pr["balanced"] = _insert_after(pr["balanced"], "camp26_cache", camp) + combos + ally + lng
    pr["weapon_first"] = pr["weapon_first"] + camp + lng + ally + combos
    pr["action_first"] = _insert_after(pr["action_first"], _last_mod(pr["action_first"]), combos) + ally + camp + lng
    for name, lst in pr.items():
        assert sorted(lst) == sorted(invs), name


def _insert_after(lst, key, items):
    i = lst.index(key) + 1 if key in lst else len(lst)
    return lst[:i] + list(items) + lst[i:]


def _last_mod(lst):
    return [k for k in lst if ".mod." in k][-1]


def add_policies(P):
    pol = P["policies"]
    ap = pol["actor_plans"]

    def plan(src, cyc, mods):
        q = copy.deepcopy(ap[src])
        q[cyc]["mods"] = mods
        return q
    ap["exp_guard_b"] = plan("exp_guard", "1", {"guard_sword.bash.mod": "guard_sword.mod.b"})
    ap["exp_heavy_b"] = plan("exp_heavy", "1", {"heavy.swing.mod": "heavy.mod.b"})
    ap["exp_rin_taunt"] = plan("exp_guard", "1", {"guard_sword.taunt.mod2": "guard_sword.combo2.a"})
    ap["exp_lancer"] = plan("guard_main", "1", {"lancer.vault.mod2": "lancer.combo2.a"})
    ap["exp_rio"] = plan("guard_main", "2", {"marksman.retreat.mod2": "marksman.combo2.a"})
    g = pol.setdefault("groups", {})
    g["guard_protect"] = {"name": "린 · 동료 보호", "actor_plan": "exp_guard_b", "evaluation_actor": "guard_sword",
                          "priority_first": ["guard_sword.mod.base", "guard_sword.mod.b"], "goals": ["X1"]}
    g["heavy_stagger"] = {"name": "로안 · 경직 후 강타", "actor_plan": "exp_heavy_b", "evaluation_actor": "heavy",
                          "priority_first": ["heavy.mod.base", "heavy.mod.b"], "goals": ["X3B"]}
    g["rin_taunt"] = {"name": "린 · 도발 뒤 역습", "actor_plan": "exp_rin_taunt", "evaluation_actor": "guard_sword",
                      "priority_first": ["guard_sword.combo2.base", "guard_sword.combo2.a"], "goals": ["XC1"]}
    g["lancer_vault"] = {"name": "하란 · 도약 뒤 꿰뚫기(동료)", "actor_plan": "exp_lancer", "evaluation_actor": "lancer",
                         "priority_first": ["lancer.combo2.base", "lancer.combo2.a"], "goals": ["XL1"]}
    g["rio_retreat"] = {"name": "리오 · 후퇴 뒤 저격(2회차)", "actor_plan": "exp_rio", "evaluation_actor": "marksman",
                        "priority_first": ["marksman.combo2.base", "marksman.combo2.a"], "goals": ["XR2"]}
    pol["defaults"]["settle"] = "fixed_point"
    pol["gear_first_investments"] = ["t1_craft", "t1_mastery"]


def add_goals_placeholder(P):
    x3 = copy.deepcopy(P["goals"]["X3"])
    x3.update(name="로안의 경직 후 강타 장착", group="heavy_stagger", required_investments=["heavy.mod.base", "heavy.mod.b"])
    x3["target"]["all"][1] = {"type": "mod_equipped", "investment": "heavy.mod.b"}
    P["goals"]["X3B"] = x3
    for gid, grp, actor, inv, cyc, name in (
            ("XC1", "rin_taunt", "guard_sword", "guard_sword.combo2.a", 1, "린의 도발 뒤 역습 장착"),
            ("XL1", "lancer_vault", "lancer", "lancer.combo2.a", 1, "하란의 도약 뒤 꿰뚫기 장착(동료)"),
            ("XR2", "rio_retreat", "marksman", "marksman.combo2.a", 2, "리오의 후퇴 뒤 저격 장착")):
        base_inv = inv.replace(".a", ".base")
        P["goals"][gid] = OrderedDict([
            ("stage", gid), ("name", name), ("population", "all"), ("scope", "character"), ("cycle", cyc),
            ("actor", actor), ("group", grp), ("required_investments", [base_inv, inv]),
            ("target", {"type": "conditions", "min": 1, "all": [{"type": "mod_equipped", "investment": inv}]}),
            ("deadline", {"unit": "cycle_minutes", "value": 300}), ("basis", "virtual"), ("purpose", name),
            ("axis", "action"), ("need", "optional"),
            ("design_target", {"min": 0.5, "basis": "entrants", "note": "39차 선택 성장 가설"})])


# ---------------------------------------------------------------- 기준 실행·로드맵
def reference_run(P):
    """성공 고정(모든 성공률 1) 자동 진행: 로드맵 목표 분의 기준. 초보·50분(관측 2000분이라 5회차까지 본다)."""
    from growthsim.growth import GrowthSim
    Q = copy.deepcopy(P)
    Q["combat"]["max_rate"] = 1.0
    for pr in Q["profiles"].values():
        for k in pr["success"]:
            pr["success"][k] = 1.0
    groups = list(Q["policies"].get("groups") or {}) or [None]
    sims = []
    for i in range(len(groups)):          # 사전 배정 그룹마다 1명(표본 번호로 그룹이 정해진다)
        sim = GrowthSim(Q, "novice_50", variant_settings(Q, settle="fixed_point"), seed=4100, run_index=i, record=True)
        sim.run()
        sims.append(sim)
    return sims


def anchor_times(sim):
    """(회차, 사건) → 회차 내 분. 사건: ms:P05, inv:t1_craft, clear:s04_supply."""
    out = {}
    starts = sim.cycle_starts
    for cyc, d in sim.ms.items():
        for m, t in d.items():
            out[(cyc, "ms:" + m)] = t - starts[cyc]
    cyc_of = sorted(starts.items())

    def cyc_at(t):
        return max(k for k, st in cyc_of if st <= t + 1e-9)
    first_inv = {}
    for a, tr in sim.track.items():
        for iid, d in tr.items():
            t = d.get("invested")
            t = t[0] if isinstance(t, tuple) else t
            if t is not None and (iid not in first_inv or t < first_inv[iid]):
                first_inv[iid] = t
    for iid, t in first_inv.items():
        cyc = cyc_at(t)
        out[(cyc, "inv:" + iid)] = t - starts[cyc]
    t = 0.0
    for entry in sim.log:
        c, ok, _s, m = entry[:4]
        t += m
        cyc = max(k for k, st in cyc_of if st <= t - m + 1e-9)
        if ok:
            out.setdefault((cyc, "clear:" + c), t - starts[cyc])
    return out


# 1회차 48행: ACT당 4단계. (이름, 기준 사건, 의도, 관찰 이유, 달라지는 선택)
C1 = {
    1: [("상륙과 첫 조작", "clear:s00_prologue", "이동·가드·방패 강타를 처음 쓴다", "첫 기술점이 들어오는 시각", "없음(필수 진행)"),
        ("경비대 훈련 완료", "ms:P01", "훈련으로 기초 체력을 산다", "P01과 기초 체력 투자 사이 간격", "방어 훈련을 먼저 할지"),
        ("부두와 조난 신호", "clear:x26_r1_jetty", "짧은 반복 의뢰로 골드·기술점 보충", "조난 신호 회수 첫 성공 기술점", "부두 복구 vs 조난 신호"),
        ("강변 순찰 첫 재료", "clear:f_explore", "방수 가죽을 처음 모은다", "가죽 재고와 다음 비용", "갈대밭 추적 재방문 여부")],
    2: [("야영지 개방", "ms:P02", "야영지와 연계 준비가 열린다", "P02 직후 가죽·골드 잔고", "연계 준비 vs 설비"),
        ("반격·방어 분기", "inv:guard_sword.taunt.learn", "도발을 배우고 반격과 동료 보호 중 고를 준비", "도발 습득 시각", "기술점을 도발에 쓸지"),
        ("나루 보스와 매듭", "clear:exp39_009", "갈퀴발을 잡고 방어 기술과 설비의 비용 경쟁을 본다", "갈퀴발 첫 처치 시각", "매듭을 구조대 vs 엄호 지시"),
        ("나루 정리", "clear:x26_r1_footbridge", "널다리 수문장으로 1지역 마무리", "1지역 활동 분 합계", "2지역 이동 시점")],
    3: [("도선 허가", "clear:exp39_002", "빈 배의 주인에게서 도선 허가증을 얻는다", "허가증 획득 시각", "안개 수로 활동을 지금 열지"),
        ("나루 구조대 투자", "inv:camp39_ferry", "구조대를 세워 회차마다 가죽 1 추가", "구조대 투자 시각과 첫 추가 수령", "구조대 vs 나루 엄호 지시"),
        ("야간 도선", "clear:exp39_007", "골드 부족을 수로 의뢰로 보완", "야간 도선 첫 성공", "도선 반복 vs 2지역 이동"),
        ("1지역 정산", "clear:s03_companion", "길잡이를 구해 다음 지역으로 넘어간다", "1지역 재고(가죽·매듭)", "남은 매듭 사용처")],
    4: [("동료 합류", "ms:P03", "동료가 합류해 동료 지시가 열린다", "P03 시각", "동료 지시를 먼저 살지"),
        ("광맥 정찰", "clear:f_ore", "철광석을 처음 모은다", "철광석 첫 수령", "광맥 정찰 vs 선로 복구"),
        ("광차와 운반로", "clear:exp39_014", "막힌 운반로로 첫 제작 재료를 보완", "운반로 첫 성공 철광석", "광차 끌어올리기 반복 여부"),
        ("교대 훈련", "clear:x26_r2_guard", "동료 교대 조작을 익힌다", "교대 훈련 이용률", "선택 훈련 생략 여부")],
    5: [("보급로 개통", "ms:P04", "보급 수령과 함께 합금 선별이 같은 시각에 열린다", "P04와 합금 선별 해금 시각(61분 수정)", "합금 선별 vs 초소장"),
        ("압연 도면", "clear:exp39_015", "압연공의 부탁으로 공방 기능을 연다", "도면 획득 시각", "공방을 바로 지을지"),
        ("초소장 격파", "clear:b_region", "첫 설계도·합금을 얻는 질적 전환", "초소장 첫 처치 합금(B2 범위 초과 표시)", "장비 우선 vs 반격 우선"),
        ("선별 공방 투자", "inv:camp39_press", "강판으로 공방을 지어 회차마다 합금 1", "공방 투자 시각", "강판을 공방 vs 교대 지시")],
    6: [("첫 설계도", "ms:P05", "설계도 확보 후 제작·반격 선택이 겹친다", "P05 시각과 철광석 재고", "폐갱 구조 이용 여부"),
        ("경비대 장비 제작", "inv:t1_craft", "첫 장비를 만든다", "제작 시각", "반격을 먼저 살지"),
        ("80분 중간 점검", "inv:t1_mastery", "장비 숙련 +2를 80분 전후에 끝낸다(기존 G0 150분과 별도)", "숙련 시각과 반격 장착 시각", "반격 포함 시 기술점 부족"),
        ("광차 호송", "clear:x26_r2_wagon", "2지역 마무리와 서리 장비 재료 준비", "2지역 잔고(철광석·강판)", "3지역 이동 시점")],
    7: [("기술 전수", "clear:s05_variant", "변형 교본으로 기술 변형을 배운다", "교본 획득 시각", "변형 종류 선택"),
        ("얼어붙은 급수로", "clear:exp39_027", "서리 장비 준비 재료를 받는다", "서리 결정 첫 수령", "급수로 vs 설원 추적"),
        ("수문 방어", "clear:x26_r3_shunt", "반복 미션으로 서리 결정 보충", "수문 방어 반복 횟수", "배관 교체와 비교"),
        ("첫 변형 장착", "inv:guard_sword.counter.learn", "가드 반격 변형을 배워 장착한다", "변형 장착 시각", "반격 vs 엄호 자세")],
    8: [("수문장 결투", "clear:s06_upper", "상급 장비 준비 단계로 넘어간다", "수문장 첫 처치", "상급 장비 재료 경로"),
        ("해빙 기록", "clear:exp39_028", "기록관에게서 해빙 기록을 받는다", "해빙 기록 획득", "수몰 기록실을 열지"),
        ("서리 장비 제작", "inv:t2_craft", "서리 장비를 만든다", "서리 장비 제작 시각(C안 철광석 영향)", "합금을 장비 vs 변형"),
        ("수문 보스", "clear:exp39_035", "잠복자를 잡아 서리 결정을 대량 확보", "고위험 공급 경로의 이용률", "보스 반복 여부")],
    9: [("심화 훈련", "clear:s07_deep", "심화 교본으로 3단계 기술", "심화 교본 시각", "기술점 분배"),
        ("서리 장비 숙련", "inv:t2_mastery", "서리 장비 숙련", "숙련 시각", "해빙 작업대 vs 숙련"),
        ("해빙 작업대", "inv:camp39_thaw", "작업대로 회차마다 서리 결정 1", "작업대 투자 시각", "수지를 작업대 vs 해빙 지시"),
        ("3지역 정산", "ms:P08", "P08 도달과 수문 마무리", "P08 시각과 서리 재고", "4지역 이동 시점")],
    10: [("등대 아래 신호", "clear:exp39_041", "등대 열쇠를 얻어 내부를 연다", "열쇠 획득 시각", "등대 내부 vs 외곽 수색"),
         ("등대 불 밝히기", "clear:s08_final", "최종 장비 전 마지막 스토리", "P09 시각", "최종 투자 순서"),
         ("난파선 수색", "clear:x26_r4_reeds", "등대 유리를 처음 모은다", "등대 유리 첫 수령", "깨진 렌즈 수색과 비교"),
         ("등불 심지", "clear:exp39_043", "야영지 설비 재료를 모은다", "심지 재고", "정비소 vs 신호 지시")],
    11: [("꺼진 등불의 이름", "clear:exp39_042", "장기 설비를 소개한다", "심지 2 첫 수령", "정비소를 바로 지을지"),
         ("등대 정비소", "inv:camp39_lamp", "정비소로 회차마다 등대 유리 1", "정비소 투자 시각", "유리를 정비소 vs 수호복"),
         ("봉인 탑 도전", "clear:o_select", "선택 도전으로 증표를 모은다", "봉인 탑 이용률", "증표를 장기 성장에 남길지"),
         ("등대지기의 그림자", "clear:exp39_049", "마무리 투자 분기", "보스 첫 처치 증표", "남은 기술점 사용처")],
    12: [("해안 문지기", "ms:P10", "P10 도달과 최종 보스 접근", "P10 시각", "문지기 도전 시점"),
         ("다음 항해 준비", "clear:s09_epilogue", "1회차 마무리", "에필로그 시각", "남길 재고"),
         ("1회차 완주", "ms:P11", "P11 완주(C1A)", "P11 시각과 이월 재고", "2회차 조작 캐릭터"),
         ("1회차 종료 점검", "ms:P11", "지나온 투자와 속도를 확인(신규 해금 없음)", "필수 목표 달성·선택 지연 요약", "2회차 투자 계획")],
}
CYCLE_THEME = {
    2: ("리오의 장비 이월과 기술 재투자", "이월한 설계도·장비로 리오가 다시 투자"),
    3: ("동료 연계와 다른 지역 복귀", "동료 조합과 지역 복귀 보너스"),
    4: ("야영지 장기 설비와 도전 증표 경쟁", "증표를 장기 성장과 설비 중 어디에 쓸지"),
    5: ("남는 재고·장기 소모처·기존 경로 잠식", "남는 재고가 다음 성장을 무력화하는지"),
}


def merged_anchor_times(sims):
    """여러 기준 실행의 (회차, 사건) 회차 내 분 중앙값. 관측한 표본만."""
    acc = defaultdict(list)
    for sim in sims:
        for k, t in anchor_times(sim).items():
            acc[k].append(t)
    out = {}
    for k, ts in acc.items():
        ts = sorted(ts)
        n = len(ts)
        out[k] = ts[n // 2] if n % 2 else (ts[n // 2 - 1] + ts[n // 2]) / 2
    return out


def build_roadmap(P, sims):
    at = merged_anchor_times(sims)
    stages, ref_missing = [], []
    rname = {k: v["name"] for k, v in P["regions"].items()}
    order = 0
    for act in range(1, 13):
        reg = f"r{(act - 1) // 3 + 1}"
        for j, (name, anchor, intent, observe, choice) in enumerate(C1[act]):
            order += 1
            t = at.get((1, anchor))
            if t is None:
                ref_missing.append((1, anchor))
            stages.append(OrderedDict([
                ("key", f"L{order:02d}"), ("order", order), ("cycle", 1), ("level", f"1-{act:02d}{'abcd'[j]}"),
                ("name", name), ("act", act), ("region", reg), ("minutes", None if t is None else round(t)),
                ("event", anchor[3:] if anchor.startswith("ms:") else None), ("intent", intent),
                ("observe", observe + f" · 기준 사건 {anchor}"), ("choice", choice)]))
    for cyc in range(2, 6):
        theme, ask = CYCLE_THEME[cyc]
        for act in range(1, 13):
            order += 1
            reg = f"r{(act - 1) // 3 + 1}"
            new_here = [k for k, c in P["contents"].items() if c.get("act") == act and _min_cycle(c) == cyc]
            lt = next((x for x in LONG_TERM if x[2] == cyc and REGION_MS[reg] == x[3]), None)
            if new_here:
                anchor = "clear:" + new_here[0]
                name = f"{cyc}회차 · " + " / ".join(P["contents"][k]["name"] for k in new_here[:2])
                intent = f"{theme}: {cyc}회차 전용 활동 {len(new_here)}개를 연다"
            elif lt:
                anchor = "inv:" + lt[0]
                name = f"{cyc}회차 · 장기 성장 {lt[1]}"
                intent = f"{theme}: 장기 성장 {lt[1]}(도전 증표+{P['currencies'][REGION_MAT[reg]]['name']})"
            else:
                ms = _act_ms(act)
                anchor = "ms:" + ms
                name = f"{cyc}회차 · {rname[reg]} 재방문 점검(ACT {act})"
                intent = f"{theme}: 신규 해금 없음. 지나온 투자와 재방문 속도를 확인"
            t = at.get((cyc, anchor))
            if t is None:
                ref_missing.append((cyc, anchor))
            stages.append(OrderedDict([
                ("key", f"N{cyc}-{act:02d}"), ("order", order), ("cycle", cyc), ("level", f"{cyc}-{act:02d}"),
                ("name", name), ("act", act), ("region", reg), ("minutes", None if t is None else round(t)),
                ("event", anchor[3:] if anchor.startswith("ms:") else None), ("intent", intent),
                ("observe", f"{ask} · 기준 사건 {anchor}"), ("choice", ask)]))
    return stages, ref_missing


def _min_cycle(c):
    return max([u["min"] for u in c["unlock"] if u["type"] == "cycle"] or [1])


def _act_ms(act):
    return {1: "P01", 2: "P02", 3: "P02", 4: "P03", 5: "P04", 6: "P05", 7: "P06", 8: "P07", 9: "P08", 10: "P09",
            11: "P09", 12: "P10"}[act]


def assign_stages(P, stages):
    """콘텐츠의 소개 단계: 최소 회차가 1이면 그 ACT의 1회차 4단계 중 해금 시각이 가장 가까운 단계, 아니면 그 회차의 ACT 행."""
    by = defaultdict(list)
    for s in stages:
        by[(s["cycle"], s["act"])].append(s)
    for k, c in P["contents"].items():
        mc = _min_cycle(c)
        rows = by.get((1 if mc == 1 else mc, c["act"])) or by[(1, c["act"])]
        c["stage"] = rows[0]["key"] if mc > 1 else _closest(rows, c)


def _closest(rows, c):
    # 이름 순서가 아니라 단계의 기준 사건에 그 콘텐츠가 들어 있으면 그 단계, 없으면 ACT 첫 단계
    for s in rows:
        if s["observe"].endswith(":" + c.get("_key", "")):
            return s["key"]
    return rows[0]["key"]


def assign_goal_groups(P):
    """캐릭터 목표의 대상 = 그 캐릭터를 그 회차에 직접 조작하는 그룹(구조로 정한다. 결과로 정하지 않는다).
    목표에 actor가 없으면 그룹의 평가 캐릭터가 대상 캐릭터다. 모든 그룹이 대상이면 groups를 두지 않는다."""
    groups = P["policies"].get("groups") or {}
    plans = P["policies"].get("actor_plans") or {}
    for gid, g in P["goals"].items():
        if g.get("scope") != "character" or g.get("group"):
            continue
        cyc = str(g.get("cycle") or 1)
        hit = []
        for name, gd in groups.items():
            plan = plans.get(gd.get("actor_plan")) or {}
            ctl = (plan.get(cyc) or plan.get("default") or {}).get("control")
            if ctl == (g.get("actor") or gd.get("evaluation_actor")):
                hit.append(name)
        if hit and len(hit) < len(groups):
            g["groups"] = hit


def build_goals(P, stages):
    """로드맵 단계별 목표. 마감은 단계 기준 분 × 1.25(5분 단위 올림) = 필수 경로 시간 + 여유. G0 150분은 그대로."""
    st = {s["key"]: s for s in stages}

    def dl(key):
        m = st[key]["minutes"]
        return None if m is None else int(math.ceil(m * 1.25 / 5) * 5)

    G = P["goals"]
    G["G0"]["roadmap_stage"], G["G0"]["axis"], G["G0"]["need"] = "L23", "equipment", "required"
    G["G0"]["design_target"] = {"min": 0.9, "basis": "entrants", "note": "39차 권장 검토선(가설): 1회차 150분 G0 90% 이상"}
    P["policies"]["review_lines"] = {"required_goal": "G0", "required_rate": 0.9, "choice_goal": "G80X",
                                     "choice_delay_p90": 15, "next_goal": "R08", "next_worsen_p50": 10,
                                     "note": "첫 시안의 권장 검토선(가상 설계 가설). 시트에서 바꿀 수 있다"}

    def inv_goal(gid, stage, name, inv, need, axis, scope="account", actor=None, cycle=1, deadline=None, rate=None):
        g = OrderedDict([("stage", gid), ("name", name), ("population", "all"), ("scope", scope)])
        if actor:
            g["actor"] = actor
        g.update(cycle=cycle, required_investments=[inv] if need == "required" else [],
                 target={"type": "conditions", "all": [{"type": "invested", "investment": inv}], "min": 1},
                 deadline={"unit": "cycle_minutes", "value": deadline or dl(stage)}, basis="virtual",
                 purpose=name, roadmap_stage=stage, axis=axis, need=need)
        if rate:
            g["design_target"] = {"min": rate, "basis": "entrants", "note": "39차 기획 목표값(가설)"}
        G[gid] = g

    inv_goal("R01", "L02", "기초 체력 투자", "node_common_1", "required", "training", rate=0.95)
    inv_goal("R02", "L06", "도발 습득", "guard_sword.taunt.learn", "required", "action", "character", "guard_sword",
             rate=0.9)
    inv_goal("R03", "L10", "나루 구조대 설치", "camp39_ferry", "optional", "camp")
    inv_goal("R05", "L20", "선별 공방 설치", "camp39_press", "optional", "camp")
    G["G80"] = OrderedDict([("stage", "G80"), ("name", "80분 중간 점검 · 경비대 장비 숙련 공격 +2"),
                            ("population", "all"), ("scope", "character"), ("cycle", 1),
                            ("required_investments", ["t1_craft", "t1_mastery"]),
                            ("target", {"stat": "attack", "lines": ["weapon"], "min": 2}),
                            ("deadline", {"unit": "cycle_minutes", "value": 80}), ("basis", "requested_spec"),
                            ("purpose", "기획 점검(기존 G0 150분과 별도)"), ("roadmap_stage", "L23"),
                            ("axis", "equipment"), ("need", "required"),
                            ("design_target", {"min": 0.6, "basis": "entrants", "note": "80분 점검 가설"})])
    G["G80X"] = OrderedDict([("stage", "G80X"), ("name", "80분 선택 · 방패 강타 후 반격 장착"), ("population", "all"),
                             ("scope", "character"), ("actor", "guard_sword"), ("cycle", 1), ("required_investments", []),
                             ("target", {"type": "conditions", "min": 1, "all": [
                                 {"type": "equipped_action", "action": "guard_sword.bash"},
                                 {"type": "mod_equipped", "investment": "guard_sword.mod.a"}]}),
                             ("deadline", {"unit": "cycle_minutes", "value": 80}), ("basis", "requested_spec"),
                             ("purpose", "선택 성장: 미달을 필수 실패로 세지 않는다"), ("roadmap_stage", "L23"),
                             ("axis", "action"), ("need", "optional")])
    inv_goal("R07", "L28", "가드 반격 변형 습득", "guard_sword.counter.learn", "required", "action", "character",
             "guard_sword", rate=0.8)
    inv_goal("R08", "L31", "서리 장비 제작", "t2_craft", "required", "equipment", "character", "guard_sword", rate=0.8)
    inv_goal("R09", "L34", "서리 장비 숙련", "t2_mastery", "required", "equipment", "character", "guard_sword",
             rate=0.75)
    inv_goal("R09B", "L35", "해빙 작업대 설치", "camp39_thaw", "optional", "camp")
    inv_goal("R11", "L42", "등대 정비소 설치", "camp39_lamp", "optional", "camp")
    for k, name, cyc, ms, cost, _e in LONG_TERM:
        key = next((s["key"] for s in stages if s["cycle"] == cyc and s["observe"].endswith("inv:" + k)), None) or \
            next(s["key"] for s in stages if s["cycle"] == cyc)
        inv_goal("LT" + str(cyc), key, f"{cyc}회차 장기 성장 · {name}", k, "optional", "long", cycle=cyc,
                 deadline=300)
    for gid, stage in (("C1A", "L47"), ("C1B", "L47"), ("C2", "N2-01"), ("C3", "N3-09"), ("C4", "N4-12"),
                       ("C5", "N5-12"), ("X1", "L06"), ("X3", "L14"), ("X3B", "L14")):
        G[gid]["roadmap_stage"] = stage
        G[gid].setdefault("need", "optional" if gid.startswith("X") else "required")


def classify_base(P, policy):
    """기존 지급 145행 중 계획(정책)에 묶이지 않은 행의 분류 초안. 규칙 기반 초안이며 담당자 검토 대상."""
    bound = set()
    for pl in policy.get("plans", []):
        for cid, rid in (pl.get("bindings") or {}).items():
            bound.add((rid, pl.get("focus")))
    meta = defaultdict(dict)
    for rid, r in P["reward_rules"].items():
        kind = P["contents"][r["content"]]["kind"]
        for cur in list(r.get("grant", {})) + list(r.get("items", [])):
            if (rid, cur) in bound:
                continue
            if cur in P.get("items", {}):
                m = ("own_rule", "보유품 최초 지급: 해금 자격이라 수량 범위가 아니라 보유 여부로 관리(초안)")
            elif P["currencies"][cur].get("kind") == "progress":
                m = ("support", "누적 지표: 레벨 곡선·보급 실적 기준으로 따로 관리. 보조 지급 허용(초안)")
            elif P["currencies"][cur].get("kind") == "material" and r["when"] == "success" and kind in (
                    "field", "mission"):
                m = ("support", "지역 재료 반복 공급: 유형 목적(반복 공급)과 일치. 보조 지급 허용(초안)")
            else:
                m = ("own_rule", f"{kind} · {r['when']} · {cur}: 유형 정책에 해당 범위가 없음. 독립 기준 필요(초안)")
            meta[rid][cur] = {"classify": m[0], "basis": m[1]}
    return meta


def expansion_policy(P, policy, base_rules):
    """신규 지급 행을 유형·지역·품목·시점 묶음의 계획(N1~)에 묶는다. 범위 = 묶음의 최소~최대 수량(시작 가설)."""
    pol = copy.deepcopy(policy)
    pol["policy_id"] = "last_light_ex39_content"
    pol["version"] = 1
    pol["status"] = "draft"
    pol["pack_id"], pol["pack_version"] = P["pack"]["id"], P["pack"]["version"]
    groups = OrderedDict()
    for rid, r in P["reward_rules"].items():
        if rid in base_rules:
            continue
        c = P["contents"][r["content"]]
        for cur, q in r.get("grant", {}).items():
            groups.setdefault((c["kind"], c["region"], cur, r["when"]), []).append((r["content"], rid, q))
    # 폐갱 구조 두 행은 지시서 4.4의 N1·N2로 먼저 둔다
    first = [g for g in groups if any(cid == "z39_rescue" for cid, _r, _q in groups[g])]
    order = first + [g for g in groups if g not in first]
    meta = defaultdict(dict)
    n = 0
    for key in order:
        kind, reg, cur, when = key
        rows = groups[key]
        n += 1
        pid = f"N{n}"
        qs = [q for _c, _r, q in rows]
        lo, hi = min(qs), max(qs)
        if key[0] == "mission" and cur == "ap" and when == "first_success" and any(c == "z39_rescue" for c, _r, _q in rows):
            lo, hi = 1, 2
        pol["plans"].append({"id": pid, "kind": kind, "region": reg, "goal": f"{P['regions'][reg]['name']} {P['currencies'][cur]['name']} 공급",
                             "focus": cur, "when": when, "min": lo, "max": hi,
                             "note": "39차 확장판 신규 편성 초안(부록 A 수량을 시작 가설로)",
                             "ids": [c for c, _r, _q in rows], "bindings": {c: r for c, r, _q in rows}})
        for c, r, _q in rows:
            meta[r][cur] = {"classify": "plan", "policy": pid}
    for rid, r in P["reward_rules"].items():
        if rid in base_rules:
            continue
        for it in r.get("items", []):
            meta[rid][it] = {"classify": "own_rule", "basis": "신규 보유품: 자격 해금(소비하지 않음). 계정 첫 성공 1회"}
    return pol, meta


def combat_bytes(pack):
    c = combat_with_meta(combat_base_of(pack), pack)
    return (json.dumps(c, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    base = load_pack(str(ROOT / "packs" / "last_light.json"))
    policy = json.loads((ROOT / "packs" / "policy" / "last_light_content.json").read_text(encoding="utf-8"))
    cbytes = combat_bytes(base)
    (OUT / COMBAT_FILE).write_bytes(cbytes)
    cref = {"path": f"packs/workbook/{COMBAT_FILE}", "sha": sha(cbytes)}
    # 기준판(경제 수치 동결 + 정산 규칙만 fixed_point)
    B = copy.deepcopy(base)
    B["policies"]["defaults"]["settle"] = "fixed_point"
    bmeta = classify_base(B, policy)
    for k, c in B["contents"].items():
        c["act"] = ACT_OF[k]
    road_b = {"stages": [], "reward_meta": bmeta}
    files = {}
    files["last_light_base_39.xlsx"] = export_workbook(B, policy, road_b, combat_ref=cref, created=STAMP,
                                                       info={"reason": ("기준판 동결 이관(1.2.0) · 정산 규칙만 fixed_point", "변경 이유")})
    for tag, succ, ap in (("B", 8, 2), ("C", 7, 2), ("D", 7, 1)):
        V = rescue_variant(B, succ, ap)
        V["contents"]["z39_rescue"].update(act=6)
        vm = copy.deepcopy(bmeta)
        vm["R/z39_rescue/repeat"] = {"ore": {"classify": "plan", "basis": "N1 철광석 2(지시서 4.4)"}}
        vm["R/z39_rescue/first"] = {"ap": {"classify": "plan", "basis": f"N2 기술점 1~2 중 {ap}"}}
        files[f"last_light_check_{tag}.xlsx"] = export_workbook(
            V, policy, {"stages": [], "reward_meta": vm}, combat_ref=cref, created=STAMP,
            info={"reason": (f"검산판 {tag}: 폐갱 구조 성공 {succ}분·실패 4분·매 성공 철광석 2·계정 첫 성공 기술점 {ap}",
                             "변경 이유"), "parent_version": ("last_light_base_39.xlsx", "부모 버전")})
    # 확장판
    X = build_expansion(B)
    validate_pack(X)
    sim = reference_run(X)
    stages, missing = build_roadmap(X, sim)
    for k in X["contents"]:
        X["contents"][k]["_key"] = k
    assign_stages(X, stages)
    for k in X["contents"]:
        X["contents"][k].pop("_key", None)
    build_goals(X, stages)
    assign_goal_groups(X)
    validate_pack(X)
    pol_x, meta_x = expansion_policy(X, policy, set(base["reward_rules"]))
    meta_all = copy.deepcopy(bmeta)
    for rid, d in meta_x.items():
        meta_all.setdefault(rid, {}).update(d)
    road_x = {"stages": stages, "reward_meta": meta_all,
              "alloc": [{"bundle": "G80+G80X", "segment": "L23", "item": "ore", "supplier": "z39_rescue",
                         "role": "부족분 반복 공급", "weight": 1, "fixed": None, "reserve": 0,
                         "note": "73분 반격 포함 부족 철광석 2(지시서 2.1)"},
                        {"bundle": "G80+G80X", "segment": "L23", "item": "ore", "supplier": "f_ore",
                         "role": "기존 공급", "weight": 2, "fixed": None, "reserve": 0, "note": "대체 경로 비교"},
                        {"bundle": "G80+G80X", "segment": "L23", "item": "ap", "supplier": "z39_rescue",
                         "role": "선택 보너스", "weight": None, "fixed": 2, "reserve": 0, "note": "계정 첫 성공"}],
              "exceptions": [{"key": "EX-B2", "target": "R/b_region/first|alloy_chip", "base_version": "1.2.0",
                              "before": "2", "after": "2", "reason": "B2(0~1) 범위 초과를 기준선에 남김. 출발 합금이 바뀌므로 별도 비교 전 유지",
                              "reviewer": None, "expires": None, "recheck": "B2 별도 비교 후"}]}
    xbytes = combat_bytes(X)
    (OUT / COMBAT_FILE_X).write_bytes(xbytes)
    files["last_light_expansion_39.xlsx"] = export_workbook(
        X, pol_x, road_x, created=STAMP, combat_ref={"path": f"packs/workbook/{COMBAT_FILE_X}", "sha": sha(xbytes)},
        info={"reason": ("확장판 첫 실행본: 기존 43 + 신규 53, 품목 24, 성장 161, 로드맵 96", "변경 이유"),
              "parent_version": ("last_light_base_39.xlsx", "부모 버전")})
    for name, data in files.items():
        (OUT / name).write_bytes(data)
        res = compile_book(data, json.loads(xbytes if "expansion" in name else cbytes))
        errs = [e for e in res["errors"] if e.get("severity", "error") == "error"]
        print(f"{name}: {len(data):,} B · 오류 {len(errs)} · 경고 {len(res['warnings'])} · {res.get('summary')}")
        for e in errs[:10]:
            print("   ", e)
    print("기준 실행에 없던 기준 사건:", missing)
    return files


if __name__ == "__main__":
    main()
