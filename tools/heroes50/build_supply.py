"""50차 「보급 장비 경로」 첫 회차 원본을 만든다(48차 생성기의 표만 바꾼다. 47·48차 파일은 고치지 않는다).

출력
- packs/workbook/heroes_kr_supply_50.xlsx        : 레벨을 올릴 때마다 공식 보급 장비(+12)를 받는 첫 회차
- packs/workbook/combat_heroes_kr_supply_50.json : 전투 기반(재생 모드)

콘텐츠·입장 한도·공식 보상은 48차 원본과 같고, 다른 점은 다음과 같다.
- 90·95·100·105·110레벨은 무기·방어구·액세서리, 115레벨은 무기·방어구를 +12로 받는다(G49·P1144·P1181).
- 스스로 키우는 것은 주력 액션, 115레벨 액세서리 제작(P1097)·강화(G70), 115레벨 무기·방어구 +13~+15(G68)다.
- 48차가 「보급 장비를 받지 않는 경우」를 실행하려고 붙인 강화 재료 공급(가정)은 넣지 않는다.
- 앞 순서의 성장에 쓸 재료를 남기고, 남을 때만 뒤 순서에 투자한다(가정 invest_reserve).
계획 시각·허용 범위·성장 기준은 결과를 보기 전에 정한 기획 입력이고, 결과에 맞춰 고치지 않는다.
실행: PYTHONPATH=. python tools/heroes50/build_supply.py
"""
from __future__ import annotations

import sys
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.heroes48 import build_first as F48  # noqa: E402
from tools.heroes48 import official as OF  # noqa: E402

XP, WB = F48.XP, F48.WB
G49 = "G49(2025-12-18 기준)"
START_STAGE = 12                          # 보급 무기·방어구의 강화 단계(공식 G49·P1181)
# 보급 액세서리의 강화 단계: 부위 넷(귀걸이·허리띠·반지 2) 가운데 가장 낮은 값을 대표 1개로 쓴다. 90·105레벨은 단계를 적은 공지를 찾지 못했다
SUPPLY_ACC = {100: (15, "P971"), 110: (12, "P1114")}

# ---------------------------------------------------------------- 챕터. 48차에 같은 사건이 있으면 그 계획 시각을 그대로 쓴다
CHAPTERS = [
    ("CH1", 1, "출발", "첫 출정과 장비 점검", "90", 120, 60, 180, "첫 출정 전투 · 지역 전투 · 액션 1랭크",
     "보급 장비를 입고 바로 전투에 들어간다. 첫 유효 투자는 AP를 쓰는 액션 강화다", "하루 120분 기준 1일차 안(48차 1구간과 같은 값)"),
    ("CH2", 1, "출발", "100레벨까지", "90~100", 480, 360, 600, "지역 전투 · 결사대 · 액션 강화",
     "장비는 95·100레벨에 새로 받는다. 성장은 레벨과 액션에서 온다", "하루 120분 기준 4일차(48차 2구간과 같은 값)"),
    ("CH3", 2, "보급 교체", "105레벨 도달", "100~105", 840, 660, 1020, "결사대 · 미혹의 탑 · 액션 강화",
     "105레벨 보급 장비로 갈아입는다", "하루 120분 기준 7일차(48차 3구간과 같은 값)"),
    ("CH4", 2, "보급 교체", "110레벨·아르드리 진입", "105~110", 1200, 960, 1500, "결사대 · 지역 전투 · 장비 점검 전투",
     "110레벨 보급 장비로 레이드에 들어간다", "하루 120분 기준 10일차(48차 5구간과 같은 값)"),
    ("CH5", 3, "아르드리", "115레벨·오르나 진입", "110~115", 1680, 1380, 2160, "아르드리 레이드 5종 · 붉은 달의 기운",
     "115레벨 장비를 만들고 강화할 재료를 모으기 시작한다", "하루 120분 기준 14일차(48차 7구간과 같은 값)"),
    ("CH6", 4, "오르나", "오르나 무기 +13", "115", 1920, 1620, 2520, "오르나 레이드 4종 · 115 액세서리 제작 · 무기 강화",
     "보급 장비 위에 처음으로 스스로 더하는 강화", "하루 120분 기준 16일차(48차에서 115레벨 무기를 얻는 시각과 같은 값)"),
    ("CH7", 4, "오르나", "오르나 무기 +15와 마지막 전투", "115", 3360, 2880, 4200, "아르드리·오르나 레이드 · 주간 레이드 보상",
     "공식 가이드 미션의 「+15강 오르나 무기」를 첫 회차의 끝으로 둔다",
     "하루 120분 기준 28일차. +12→+15의 기대 소비 약 73개(고급 강화의 비약, 공식 비용·확률)와 주 20개(주간 레이드 보상)에서 어림한 값"),
]
# (키, 이름, 분, 챕터, 입장 조건, 첫 성공 보상): 경험치·골드는 48차와 같고, 48차가 다음 제작에 보태려고 준 재료는 뺐다
STORY = [
    ("s1", "이야기 전투 1: 첫 출정", 10, "CH1", [], [(XP, OF.XP_STORY), ("골드", 50000)]),
    ("s2", "이야기 전투 2: 장비 점검", 10, "CH1", [("cleared", "s1", None), ("gear", "w90", None)], [(XP, OF.XP_STORY), ("골드", 50000)]),
    ("s3", "이야기 전투 3: 결사대 길목", 10, "CH3", [("cleared", "s2", None), ("level", None, 100), ("gear", "w100", None)],
     [(XP, OF.XP_STORY), ("골드", 100000)]),
    ("s4", "이야기 전투 4: 새 무기 시험", 10, "CH4", [("cleared", "s3", None), ("level", None, 105), ("gear", "w105", None)],
     [(XP, OF.XP_STORY), ("골드", 100000)]),
    ("s5", "이야기 전투 5: 아르드리 진입", 12, "CH4", [("cleared", "s4", None), ("level", None, 110), ("gear", "w110", None)],
     [(XP, OF.XP_STORY), ("골드", 150000)]),
    ("s6", "이야기 전투 6: 오르나 진입", 12, "CH5", [("cleared", "s5", None), ("level", None, 115), ("gear", "w115", None)], [("골드", 200000)]),
    ("s7", "이야기 전투 7: 첫 회차 마지막 전투", 15, "CH7", [("cleared", "s6", None), ("invested", "weapon115_t@15", None)], [("골드", 200000)]),
]
EVENTS = [
    ("E1", "장비 점검 전투 승리", [("cleared", "s2", None)]),
    ("E2", "100레벨 도달", [("level", None, 100)]),
    ("E3", "105레벨 도달·결사대 길목 돌파", [("level", None, 105), ("cleared", "s3", None)]),
    ("E4", "110레벨 도달·아르드리 진입", [("level", None, 110), ("cleared", "s5", None)]),
    ("E5", "115레벨 도달·오르나 진입", [("level", None, 115), ("cleared", "s6", None)]),
    ("E6", "115레벨 무기 +13", [("invested", "weapon115_t@13", None)]),
    ("E7", "첫 회차 마지막 전투 승리", [("cleared", "s7", None)]),
]
STAGE_OF = dict(F48.STAGE_OF, squad_4="CH4", redmoon="CH5")
STAGE_OF.update({f"raid110_{i}": "CH5" for i in range(1, 6)})
STAGE_OF.update({f"raid115_{i}": "CH6" for i in range(1, 5)})

GEAR = OrderedDict()
for _f, _slot, _nm in (("w", "weapon", "무기"), ("a", "armor", "방어구"), ("c", "accessory", "액세서리")):
    for _t, _lv in enumerate((90, 95, 100, 105, 110, 115), 1):
        GEAR[f"{_f}{_lv}"] = {"name": f"{_lv}레벨 {'대표' if _f == 'c' and _lv == 115 else '보급'} {_nm}", "slot": _slot, "ilvl": _lv, "tier": _t}
CRAFT = [("craft_c115", "c115", None, 115, "s6", OF.RECIPE["craft_c115"][2])]
BOX = "장비 지원품 상자(무기·방어구·액세서리, 무기·방어구 +12)"
SUPPLY = {lv: ([f"{f}{lv}" for f in "wac"], f"{BOX} 1개 공식 P1144 · 구성 {G49}. 받은 자리에서 바로 입는다고 봄(가정 supply_gear)") for lv in (95, 100, 105, 110)}
SUPPLY[115] = (["w115", "a115"], f"장비 지원품 상자(+12 오르나 무기·방어구, 액세서리는 지급되지 않음) 1개 공식 P1181 · 구성 {G49}. "
                                 "받은 자리에서 바로 입는다고 봄(가정 supply_gear)")

ORDER = ["action", "craft_c115", "weapon115", "armor115", "acc115"]
STOPS = {"weapon115_t": 15, "armor115_t": 13, "acc115_t": 10}
CRITERIA = [
    ("K11", "CH1", "주력 액션 1랭크", "action", "action_t", 1, True, None, "장비를 받는 경로에서 첫 투자가 되는 것은 액션이다"),
    ("K21", "CH2", "100레벨", None, "level", 100, True, None, "챕터 종료 사건과 같은 레벨"),
    ("K22", "CH2", "주력 액션 2랭크", "action", "action_t", 2, False, None, "일찍 AP를 쓴 경우의 선택 투자"),
    ("K31", "CH3", "105레벨", None, "level", 105, True, "105 준비", "105레벨 보급 장비를 받는 레벨"),
    ("K32", "CH3", "주력 액션 2랭크", "action", "action_t", 2, True, "105 준비", "48차 3구간의 액션 기준과 같은 값"),
    ("K41", "CH4", "110레벨", None, "level", 110, True, None, "아르드리 레이드 공식 입장 레벨"),
    ("K42", "CH4", "주력 액션 3랭크", "action", "action_t", 3, False, None, "105레벨에 배울 수 있는 랭크의 바로 앞"),
    ("K51", "CH5", "115레벨", None, "level", 115, True, None, "오르나 레이드와 115레벨 보급 장비"),
    ("K52", "CH5", "주력 액션 4랭크", "action", "action_t", 4, False, None, "후반 AP 사용처(48차 8구간의 선택 기준과 같은 값)"),
    ("K61", "CH6", "115레벨 무기 +13", "equipment", "weapon115_t", 13, True, None, "보급 장비 위의 첫 강화"),
    ("K62", "CH6", "115레벨 액세서리 보유", "equipment", "craft_c115_t", 1, False, None, "보급으로 주지 않는 유일한 부위"),
    ("K71", "CH7", "115레벨 무기 +15", "equipment", "weapon115_t", 15, True, None, "공식 가이드 미션 「+15강 오르나 무기」(P1181)"),
    ("K72", "CH7", "115레벨 방어구 +13", "equipment", "armor115_t", 13, False, None, "무기와 같은 비약을 나눠 쓰는 선택 투자"),
    ("K73", "CH7", "115레벨 액세서리 +3", "equipment", "acc115_t", 3, False, None, "마무리 선택 투자(48차와 같은 값)"),
]
# 비교안: 기준안 진단(필수 목표 미달의 원인은 전부 고급 강화의 비약 공급 부족)에서 골라 숫자 하나씩만 바꾼다.
# 이 재료의 공급 가운데 공식 값이 아닌 숫자는 레이드 전리품 확률 두 개뿐이다(목록에 이름만 있음). 바꾼 값은 가정값 표의 「높음」이다
COMPARE = [
    ("S01", "비약 확률만 변경: 오르나 레이드 20% → 40%",
     "115레벨 레이드 4종의 고급 강화의 비약 확률(가정 elixir_raid115)만 「높음」으로 바꾼다. 다른 지급·비용·행동·한도는 그대로",
     [("가정값", "elixir_raid115", None, None, "높음")]),
    ("S02", "비약 확률만 변경: 아르드리 레이드 10% → 20%",
     "110레벨 레이드 5종의 고급 강화의 비약 확률(가정 elixir_raid110)만 「높음」으로 바꾼다. 다른 지급·비용·행동·한도는 그대로",
     [("가정값", "elixir_raid110", None, None, "높음")]),
]
# 넣지 않는 가정 공급: 공식 획득처를 찾지 못한 채 90~110레벨 장비를 강화하려고 47·48차가 붙인 것
DROP = ("stone100_squad", "stone100_field", "elixir_field", "newera_squad", "newera_outpost", "min_outpost", "xp_outpost", "clear_per_day_outpost")

_N = F48.NOTE_ONLY
NOTE_ONLY = OrderedDict([
    ("levels_xp", _N["levels_xp"]),
    ("supply_gear", dict(what="보급 장비를 쓰는 방식", low="-", base="받은 자리에서 바로 입는다 · 교체될 장비는 강화하지 않는다 · 옛 장비는 재료로 쓰지 않는다", high="-", unit="규칙",
                         why="언제 무엇을 주는지는 공식(G49·P1144·P1181)이고, 받은 뒤 어떻게 쓰는지는 플레이어 선택이라 규칙을 정했다. 초보자 가이드(G149)는 보급 장비를 입고 "
                             "레벨을 올리라고 안내한다. 부위 하나를 대표 1벌로 셈하고 인챈트·능력치는 계산하지 않는다",
                         scope="엑셀 「별도수령」 표의 start_gear·lv_gift 행")),
    ("supply_acc", dict(what="보급 액세서리의 강화 단계", low="-", base="강화 대상으로 쓰지 않음", high="-", unit="규칙",
                        why="공지로 확인한 것은 95레벨 +18~+20·100레벨 +15~+16(P971), 110레벨 +12~+13(P1114)이고 90·105레벨은 찾지 못했다. "
                            "레벨마다 새로 받으므로 강화하지 않는다고 봐서 결과에는 쓰이지 않는다", scope="실행에 들어가지 않음")),
    ("invest_reserve", dict(what="고급 강화의 비약을 쓰는 순서", low="-", base="115 액세서리 제작 → 무기 → 방어구 → 액세서리 강화. 앞 순서에 쓸 재료를 남기고 남을 때만 뒤 순서에 쓴다",
                            high="-", unit="규칙", why="무기는 한 번에 8~10개, 액세서리는 1개씩 써서 바로바로 쓰면 무기 강화를 시작하지 못한다. 48차 원본은 바로 쓰는 방식이라 이 점이 다르다",
                            scope="엑셀 「투자정책」 표의 투자 시점")),
    ("no_extra_supply", dict(what="48차에 있던 강화 재료 가정 공급", low="-", base="넣지 않음", high="-", unit="규칙",
                             why="결사대·니플헤임의 낙원의 강화석·강화의 비약, 결사대의 뉴에라의 강화석, 뉴에라 전초전은 공식 획득처를 찾지 못한 채 90~110레벨 장비를 강화하려고 붙인 것이다. "
                                 "이 경로는 그 장비를 강화하지 않아 필요 없다", scope="실행에 들어가지 않음")),
    ("seal_use", _N["seal_use"]), ("select_use", _N["select_use"]),
    ("left_out", dict(_N["left_out"], base="플레이 가이드 미션 · 월간 미션 · 메인 스토리 · 파르홀른 원정단 · 영웅의 길",
                      why=_N["left_out"]["why"] + ". 「영웅의 길」(G168)은 다른 성장 경로라 넣지 않았다")),
    ("repeat_xp", dict(_N["repeat_xp"], base="니플헤임·인장·전문기술 전투는 계속 받음")),
    ("story_gate", dict(_N["story_gate"], base="「조건」 표의 s2~s7(그 레벨의 보급 무기, 마지막은 무기 +15)")),
    ("choice_rule", _N["choice_rule"]),
    ("fail_bonus", dict(_N["fail_bonus"], base="보급 무기·방어구가 대상이라고 봄",
                        why="연속으로 실패할수록 확률이 오르고 정해진 횟수 뒤에는 반드시 성공하는 것은 공식(G66)이나, 「조합 소재가 모두 레어 등급」인 장비에만 적용된다. "
                            "상자로 받은 보급 장비가 여기에 드는지는 원문에 없다. 대상이 아니면 +12→+15에 드는 고급 강화의 비약의 기대값이 약 73개에서 약 93개로 는다. "
                            "보너스는 퍼센트포인트로 더한다고 읽었다")),
    ("stop_rule", dict(_N["stop_rule"], base="115 무기 +15 · 115 방어구 +13 · 115 액세서리 +10",
                       why="무기 +15는 마지막 전투의 입장 조건, 방어구 +13은 보급 장비 위의 첫 단계, 액세서리 +10은 48차와 같은 값")),
])


class Supply(F48.First):
    """48차 생성기에서 장비를 얻는 방법과 그에 따른 구간·기준만 바꾼다."""

    TITLE = "마영전 KR 90~115 첫 회차(보급 장비 경로, 50차 가설)"
    KEY, VERSION = "heroes_kr_supply_50", "50.0"
    OUT, COMBAT = WB / "heroes_kr_supply_50.xlsx", WB / "combat_heroes_kr_supply_50.json"
    STAMP = datetime(2026, 12, 25, tzinfo=timezone.utc)
    CHAPTERS, STORY, EVENTS, STAGE_OF = CHAPTERS, STORY, EVENTS, STAGE_OF
    GEAR, CRAFT, ORDER, STOPS, CRITERIA, NOTE_ONLY = GEAR, CRAFT, ORDER, STOPS, CRITERIA, NOTE_ONLY
    SUPPLY, DROP, OUTPOST, SET = SUPPLY, DROP, False, "보급 장비 50"
    START = ("90레벨 장비 지원품(시작 장비, 공식)", f"{BOX} 1개 공식 P1144 · 구성 {G49}. 직접 투자로 세지 않는다")
    TIMING = ("reserve", "앞 순서의 성장에 쓸 재료를 남기고, 남을 때만 뒤 순서에 투자(가정 invest_reserve). 행동 목표 단계까지만")
    DAYS, OBS = 60, (480, 840, 1200, 1680, 1920, 3360, 7200)
    COMPARE = COMPARE
    PLAN_NOTE = "48차와 같은 공식 자료·가정(보급 장비를 받지 않는 경우를 위한 강화 재료 공급은 뺌)"
    REASON = "50차: 48차 원본에서 장비를 얻는 방법을 공식 보급 장비로 바꾸고 목표·재료 공급 가정·투자 순서를 그에 맞춘 별도 원본"
    NOTICE = ("「보급 장비 경로 가설」: 마비노기 영웅전 KR 공개 자료(기준일 2026-12-24)로, 레벨을 올릴 때마다 공식 +12 보급 장비를 받으며 90레벨에서 115레벨까지 간 뒤 "
              "오르나 무기를 +15로 만드는 데까지를 한 회차로 놓았다. 실제 상용 게임의 회차 정의가 아니다. 공식 값과 기획 가정을 행마다 구분한다. 전투 미모델(재생 모드)")

    def build_first_growth(self):
        super().build_first_growth()
        T, gear = self.T, {f"{f}{lv}_t": lv for f in ("weapon", "armor") for lv in F48.E47.GEAR_LEVELS}
        begin = dict({k: START_STAGE for k in gear}, **{f"acc{lv}_t": st for lv, (st, _d) in SUPPLY_ACC.items()})
        for t in T["growth_targets"]:
            if t["key"] in begin:
                t["start"] = begin[t["key"]]
                t["swap"] = "다음 레벨 보급 장비를 받으면 갈아입는다(강화 단계는 이어지지 않음, 가정)" if t["key"][-5:-2] != "115" else "이 원본의 마지막 장비"
        # 받은 단계(+1~+12)는 비용도 성장 순간도 아니다: 단계 행과 비용을 두지 않는다
        T["growth_stages"] = [r for r in T["growth_stages"] if r["stage"] > begin.get(r["target"], 0)]
        T["costs"] = [c for c in T["costs"] if c["stage"] > begin.get(c["growth"], 0)]
        for s in T["growth_systems"]:
            if s["key"] in ("weapon115", "armor115"):
                s["desc"] += f". 보급 장비가 +{START_STAGE}라 +{START_STAGE + 1}부터다"
        for lv in (90, 105):
            self.excl("성장", f"{lv}레벨 보급 액세서리의 강화 단계", "needs_input", "단계를 적은 공지를 찾지 못함", "보급 액세서리 강화 단계")


def main():
    return F48.main(Supply)


if __name__ == "__main__":
    main()
