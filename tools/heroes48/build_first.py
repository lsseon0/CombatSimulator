"""마영전 KR 「첫 회차 전체(가설)」 원본(48차)을 47차 생성기를 이어받아 만든다.

출력
- packs/workbook/heroes_kr_first_48.xlsx        : 앱 실행용 엑셀 원본. 90레벨 시작 → 115레벨 첫 주력 장비 완성까지 한 번에 이어서 실행
- packs/workbook/combat_heroes_kr_first_48.json : 전투 기반(재생 모드, 장비 부위 3개)

원칙(48차 지시)
- 47차 원본(heroes_kr_econ_47.xlsx)과 공식 자료는 그대로 둔다. 47차의 콘텐츠·지급·비용·변환을 그대로 이어받고 빈 구간만 채운다.
- 새로 채운 값은 모두 「기획 가정」이다(근거·낮음/기준/높음). 공개 수치라고 부르지 않는다.
- 챕터의 시작·종료는 실제 사건(이야기 전투 성공·레벨 도달·장비 제작)으로만 판정한다. 예상 시각에 레벨을 올리지 않는다.
- 평가 기준(성장목표 표) · 실제 입장 제한(조건 표) · 플레이어 행동 목표(성장대상 「행동 목표 단계」)를 따로 둔다.
- 기준 시간·성장치·허용선은 실행 전에 정한 기획 입력이다. 실행 결과를 보고 맞추지 않는다.

실행: PYTHONPATH=. python tools/heroes48/build_first.py
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import sys
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim.workbook import compile_book, write_source  # noqa: E402
from tools.heroes47 import build_econ as E47  # noqa: E402

WB = ROOT / "packs" / "workbook"
OUT = WB / "heroes_kr_first_48.xlsx"
COMBAT = WB / "combat_heroes_kr_first_48.json"
STAMP = datetime(2026, 12, 24, tzinfo=timezone.utc)
TITLE = "마영전 KR 90~115 첫 회차 전체(48차 가설)"
XP = "진행 경험치(가정)"

# ---------------------------------------------------------------- 레벨(공식 경험치 미공개 → 전부 가정)
# 한 레벨에 필요한 진행 경험치. 지역 전투 1회 100 기준으로 90대 3회분, 100대 7회분, 105대 8회분, 110대 9회분
LEVEL_STEP = ((90, 100, 300), (100, 105, 700), (105, 110, 800), (110, 115, 900))
LEVEL_BASE = 90


def levels():
    out, acc = [], 0
    for lo, hi, need in LEVEL_STEP:
        for lv in range(lo + 1, hi + 1):
            acc += need
            out.append((lv, acc))
    return out


# ---------------------------------------------------------------- 챕터(진행 구간). 계획 시각·허용 범위는 기획 입력
# (키, ACT, ACT 이름, 이름, 레벨 표시, 계획 누적 분, 허용 시작, 허용 끝, 주요 활동, 설계 의도, 계획 근거)
CHAPTERS = [
    ("CH1", 1, "출발", "첫 출정과 첫 강화", "90", 120, 60, 180, "첫 출정 전투 · 지역 전투 · 90레벨 무기 +3",
     "첫 유효 투자: 받은 재료로 무기를 강화하면 다음 이야기 전투가 열린다", "하루 120분 기준 1일차 안"),
    ("CH2", 1, "출발", "장비냐 액션이냐", "90~100", 480, 360, 600, "지역 전투 · 결사대 · 인장 전투 · 미혹의 탑",
     "골드는 무기·방어구·액세서리가, AP는 액션과 액세서리가 나눠 쓴다. 무엇을 먼저 키울지 고른다", "하루 120분 기준 4일차"),
    ("CH3", 2, "결사대", "100레벨 결사대", "100~105", 840, 660, 1020, "결사대 4종 · 뉴에라 전초전 · 액션 강화",
     "105레벨 장비 재료(뉴에라)를 모으기 시작한다", "하루 120분 기준 7일차"),
    ("CH4", 3, "첫 교체", "105레벨 무기로 교체", "105", 960, 780, 1200, "105 무기 제작 · 장비 시험 전투",
     "90레벨 무기를 재료로 써서 105레벨 무기를 만든다. 강화 단계는 이어지지 않는다", "하루 120분 기준 8일차"),
    ("CH5", 3, "첫 교체", "뉴에라 재료 경쟁", "105~110", 1200, 960, 1500, "105 무기 강화 · 105 방어구·액세서리 제작",
     "뉴에라의 광석·가죽을 제작과 액세서리 강화가 함께 쓴다(중반 재료 경쟁)", "하루 120분 기준 10일차"),
    ("CH6", 4, "아르드리", "110레벨 레이드와 상위 무기", "110", 1440, 1200, 1800, "아르드리 레이드 5종 · 110 무기 제작",
     "레이드 전리품으로 상위 무기를 만든다", "하루 120분 기준 12일차"),
    ("CH7", 4, "아르드리", "강화석과 비약 나누기", "110~115", 1680, 1380, 2160, "아르드리 레이드 · 110 무기·방어구·액세서리",
     "뉴에라의 강화석과 강화의 비약을 세 부위가 나눠 쓴다", "하루 120분 기준 14일차(47차 로드맵 가정과 같음)"),
    ("CH8", 5, "오르나", "115레벨 첫 주력 무기", "115", 1920, 1620, 2520, "오르나 레이드 4종 · 115 무기 제작",
     "마지막 상위 교체", "하루 120분 기준 16일차"),
    ("CH9", 5, "오르나", "첫 주력 장비 완성", "115", 2160, 1800, 2880, "115 무기·방어구 강화 · 마지막 이야기 전투",
     "첫 회차 마무리. 첫 주력 장비(무기 +5·방어구 +3)로 마지막 전투를 이기면 끝난다", "하루 120분 기준 18일차"),
]

# ---------------------------------------------------------------- 이야기 전투(신규 콘텐츠, 전부 가정)
# (키, 이름, 분, 챕터, 입장 조건, 첫 성공 보상)
STORY = [
    ("s1", "이야기 전투 1: 첫 출정", 10, "CH1", [], [(XP, 300), ("골드", 50000), ("낙원의 강화석", 4)]),
    ("s2", "이야기 전투 2: 장비 점검", 10, "CH1", [("cleared", "s1", None), ("invested", "weapon90_t@3", None)],
     [(XP, 300), ("골드", 50000), ("봉인의 힘: 파편", 3), ("여명의 광석", 3)]),
    ("s3", "이야기 전투 3: 결사대 길목", 10, "CH3", [("cleared", "s2", None), ("level", None, 100)],
     [(XP, 400), ("골드", 100000), ("뉴에라의 광석", 5)]),
    ("s4", "이야기 전투 4: 새 무기 시험", 10, "CH4", [("cleared", "s3", None), ("level", None, 105), ("gear", "w105", None)],
     [(XP, 500), ("골드", 100000), ("뉴에라의 강화석", 4)]),
    ("s5", "이야기 전투 5: 아르드리 진입", 12, "CH5",
     [("cleared", "s4", None), ("level", None, 110), ("invested", "weapon105_t@3", None), ("gear", "a105", None)],
     [(XP, 500), ("골드", 150000), ("뉴에라의 가죽", 4)]),
    ("s6", "이야기 전투 6: 오르나 진입", 12, "CH7", [("cleared", "s5", None), ("level", None, 115), ("gear", "w110", None)],
     [("골드", 200000), ("뉴에라의 강화석", 6)]),
    ("s7", "이야기 전투 7: 첫 회차 마지막 전투", 15, "CH9",
     # 첫 회차의 끝 = 첫 주력 장비 완성. 완성의 정의(무기 +5·방어구 +3)를 입장 조건으로 둔다
     [("cleared", "s6", None), ("invested", "weapon115_t@5", None), ("invested", "armor115_t@3", None)], [("골드", 200000)]),
]
# 사건(챕터 종료). 앞 사건을 조건에 넣어 순서대로만 일어난다
EVENTS = [
    ("E1", "장비 점검 전투 승리", [("cleared", "s2", None)]),
    ("E2", "100레벨 도달", [("level", None, 100)]),
    ("E3", "105레벨 도달·결사대 길목 돌파", [("level", None, 105), ("cleared", "s3", None)]),
    ("E4", "새 무기 시험 승리", [("cleared", "s4", None)]),
    ("E5", "110레벨 도달·아르드리 진입", [("level", None, 110), ("cleared", "s5", None)]),
    ("E6", "110레벨 무기 제작", [("invested", "craft_w110_t@1", None)]),
    ("E7", "115레벨 도달·오르나 진입", [("level", None, 115), ("cleared", "s6", None)]),
    ("E8", "115레벨 무기 제작", [("invested", "craft_w115_t@1", None)]),
    ("E9", "첫 회차 마지막 전투 승리", [("cleared", "s7", None)]),
]
# 47차 콘텐츠의 해금(공식 최소·권장 레벨, G91·G94·G154). 이야기 전투 조건은 가정
UNLOCK = {"squad_3": [("level", None, 100)], "squad_4": [("level", None, 105)]}
UNLOCK.update({f"raid110_{i}": [("level", None, 110), ("cleared", "s5", None)] for i in range(1, 6)})
UNLOCK.update({f"raid115_{i}": [("level", None, 115), ("cleared", "s6", None)] for i in range(1, 5)})
STAGE_OF = {"squad_1": "CH2", "squad_2": "CH2", "squad_3": "CH3", "squad_4": "CH5", "outpost": "CH3", "tower5": "CH1",
            "tower20": "CH2", "seal_battle": "CH2", "prof_ore": "CH2", "redmoon": "CH1", "niflheim": "CH1",
            "daily_mission": "CH1", "weekly_mission": "CH2"}
STAGE_OF.update({f"raid110_{i}": "CH6" for i in range(1, 6)})
STAGE_OF.update({f"raid115_{i}": "CH8" for i in range(1, 5)})

# ---------------------------------------------------------------- 장비(대표 1벌) · 제작(교체). 재료 이름은 공식 전리품 목록
GEAR = OrderedDict()
for _f, _slot, _nm in (("w", "weapon", "무기"), ("a", "armor", "방어구"), ("c", "accessory", "액세서리")):
    for _t, _lv in enumerate((90, 105, 110, 115), 1):
        GEAR[f"{_f}{_lv}"] = {"name": f"{_lv}레벨 대표 {_nm}", "slot": _slot, "ilvl": _lv, "tier": _t}
CRAFT = [      # (키, 만드는 장비, 쓰는 장비, 레벨, 먼저 이길 전투, 재료)
    ("craft_w105", "w105", "w90", 105, "s3", [("골드", 300000), ("뉴에라의 광석", 20), ("뉴에라의 가죽", 4)]),
    ("craft_a105", "a105", "a90", 105, "s3", [("골드", 250000), ("뉴에라의 가죽", 6), ("뉴에라의 광석", 10)]),
    ("craft_c105", "c105", "c90", 105, "s3", [("골드", 200000), ("뉴에라의 옷감", 4), ("뉴에라의 광석", 6)]),
    ("craft_w110", "w110", "w105", 110, "s5", [("골드", 500000), ("아르드리의 봉인된 힘: 무기", 3), ("예리한", 2)]),
    ("craft_a110", "a110", "a105", 110, "s5", [("골드", 400000), ("아르드리의 봉인된 힘: 가슴 방어구", 3), ("오롯한", 2)]),
    ("craft_c110", "c110", "c105", 110, "s5", [("골드", 300000), ("밀레드의 봉인된 힘", 3)]),
    ("craft_w115", "w115", "w110", 115, "s6", [("골드", 800000), ("오르나의 봉인된 힘: 무기", 4), ("자르딘 강철", 4)]),
    ("craft_a115", "a115", "a110", 115, "s6", [("골드", 600000), ("오르나의 봉인된 힘: 가슴 방어구", 4), ("자르딘 강철", 4)]),
    ("craft_c115", "c115", "c110", 115, "s6", [("골드", 400000), ("브레스의 달빛", 4)]),
]
# 레이드 전리품 가운데 제작에 쓰는 품목: 완수 1회 고정 1개(확률 미공개 → 임의 확률을 만들지 않고 고정)
LOOT = [("raid110_1", "아르드리의 봉인된 힘: 무기"), ("raid110_1", "예리한"),
        ("raid110_2", "아르드리의 봉인된 힘: 가슴 방어구"), ("raid110_2", "오롯한"), ("raid110_3", "밀레드의 봉인된 힘"),
        ("raid115_1", "오르나의 봉인된 힘: 무기"), ("raid115_2", "오르나의 봉인된 힘: 가슴 방어구"),
        ("raid115_4", "브레스의 달빛")]
STEEL = [f"raid110_{i}" for i in range(1, 6)] + [f"raid115_{i}" for i in range(1, 5)]

# 주력 액션 강화(가정): 단계 = 랭크, 비용 AP
ACTION = [(1, 500, ("cleared", "s1", None)), (2, 800, ("level", None, 95)), (3, 1200, ("level", None, 100)),
          (4, 1600, ("level", None, 105)), (5, 2000, ("level", None, 110))]

# 투자 순서와 행동 목표 단계(플레이 규칙, 평가 기준과 무관). 교체 전 장비는 +5까지만(+6부터 실패하면 처음부터)
ORDER = ["weapon90", "action", "armor90", "acc90", "craft_w105", "weapon105", "craft_a105", "armor105", "craft_c105", "acc105",
         "craft_w110", "weapon110", "craft_a110", "armor110", "craft_c110", "acc110", "craft_w115", "weapon115",
         "craft_a115", "armor115", "craft_c115", "acc115"]
STOPS = {"weapon90_t": 5, "armor90_t": 5, "acc90_t": 5, "weapon105_t": 5, "armor105_t": 5, "acc105_t": 5, "weapon110_t": 5,
         "armor110_t": 5, "acc110_t": 7, "weapon115_t": 7, "armor115_t": 7, "acc115_t": 10}

# ---------------------------------------------------------------- 성장 기준(평가 입력). 행동 규칙으로 복사하지 않는다
# (키, 챕터, 이름, 축, 측정 대상, 기준, 필수, 묶음, 근거)
RATE, P90_ADD, P95_ADD = 0.9, 120, 240
CRITERIA = [
    ("K11", "CH1", "90레벨 무기 +3", "equipment", "weapon90_t", 3, True, None, "다음 이야기 전투의 입장 단계와 같은 값"),
    ("K21", "CH2", "90레벨 무기 +5", "equipment", "weapon90_t", 5, True, "90 주력", "실패해도 처음으로 돌아가지 않는 마지막 단계"),
    ("K22", "CH2", "90레벨 액세서리 +3", "equipment", "acc90_t", 3, True, "90 주력", "무기와 다른 재료(파편·AP)를 쓰는 두 번째 성장"),
    ("K23", "CH2", "90레벨 방어구 +3", "equipment", "armor90_t", 3, False, None, "무기와 같은 강화석을 나눠 쓰는 선택 투자"),
    ("K31", "CH3", "90레벨 방어구 +5", "equipment", "armor90_t", 5, True, "100 준비", "교체 전 방어구 마무리"),
    ("K32", "CH3", "주력 액션 2랭크", "action", "action_t", 2, True, "100 준비", "AP를 액션에 쓰는 첫 번째 필수 지점"),
    ("K33", "CH3", "90레벨 액세서리 +5", "equipment", "acc90_t", 5, False, None, "액션과 AP를 나눠 쓰는 선택 투자"),
    ("K41", "CH4", "105레벨 무기 보유", "equipment", "craft_w105_t", 1, True, None, "첫 상위 교체"),
    ("K51", "CH5", "105레벨 무기 +5", "equipment", "weapon105_t", 5, True, "105 주력", "뉴에라의 강화석 첫 사용처"),
    ("K52", "CH5", "105레벨 방어구 보유", "equipment", "craft_a105_t", 1, True, "105 주력", "가죽을 무기 제작과 나눠 쓴다"),
    ("K53", "CH5", "105레벨 액세서리 +3", "equipment", "acc105_t", 3, False, None, "광석을 제작과 나눠 쓰는 선택 투자"),
    ("K61", "CH6", "110레벨 무기 보유", "equipment", "craft_w110_t", 1, True, None, "레이드 전리품 교체"),
    ("K62", "CH6", "110레벨 방어구 보유", "equipment", "craft_a110_t", 1, False, None, "같은 날 다른 레이드에서 얻는 선택 교체"),
    ("K71", "CH7", "110레벨 무기 +5", "equipment", "weapon110_t", 5, True, "110 주력", "강화석·비약을 세 부위가 나눠 쓴다"),
    ("K72", "CH7", "110레벨 방어구 보유", "equipment", "craft_a110_t", 1, True, "110 주력", "방어구 교체 완료"),
    ("K73", "CH7", "110레벨 액세서리 +3", "equipment", "acc110_t", 3, False, None, "비약을 무기와 나눠 쓰는 선택 투자"),
    ("K81", "CH8", "115레벨 무기 보유", "equipment", "craft_w115_t", 1, True, None, "첫 주력 무기"),
    ("K82", "CH8", "주력 액션 4랭크", "action", "action_t", 4, False, None, "후반 AP 사용처"),
    ("K91", "CH9", "115레벨 무기 +5", "equipment", "weapon115_t", 5, True, "첫 주력 장비", "첫 주력 장비 완성 기준"),
    ("K92", "CH9", "115레벨 방어구 +3", "equipment", "armor115_t", 3, True, "첫 주력 장비", "첫 주력 장비 완성 기준"),
    ("K93", "CH9", "115레벨 액세서리 +3", "equipment", "acc115_t", 3, False, None, "마무리 선택 투자"),
]

# ---------------------------------------------------------------- 새 가정(47차 가정에 더한다)
NEW = OrderedDict([
    ("xp_field", dict(what="붉은 달의 기운·니플헤임 전투 1회 진행 경험치", low=70, base=100, high=140, unit="점",
                      why="공식 경험치 미공개. 짧은 지역 전투 1회 = 100점으로 놓은 기준 단위(다른 값은 모두 이 값에 견준 소요 분 비례)")),
    ("xp_short", dict(what="인장·전문기술 전투 1회 진행 경험치", low=30, base=50, high=80, unit="점",
                      why="재화가 목적인 전투라 지역 전투의 절반")),
    ("xp_squad", dict(what="결사대 1회 진행 경험치", low=200, base=300, high=400, unit="점",
                      why="25분 콘텐츠. 분당 값이 지역 전투보다 조금 높은 주간 콘텐츠")),
    ("xp_raid", dict(what="레이드 1회 진행 경험치", low=150, base=250, high=350, unit="점",
                     why="12~15분 콘텐츠. 하루 1회만 보상을 받는다")),
    ("xp_outpost", dict(what="뉴에라 전초전 1회 진행 경험치", low=70, base=100, high=140, unit="점", why="지역 전투와 같은 값")),
    ("min_outpost", dict(what="뉴에라 전초전 1회 소요 분", low=5, base=8, high=12, unit="분", why="짧은 전투(47차 min_short와 같은 값)")),
    ("clear_per_day_outpost", dict(what="뉴에라 전초전 하루 완수 보상 횟수", low=1, base=2, high=3, unit="회/일",
                                   why="신규 공급처. 지역 전투(하루 3회)보다 적게 둔다")),
    ("newera_outpost", dict(what="뉴에라 전초전 1회 뉴에라의 강화석", low=1, base=2, high=3, unit="개",
                            why="90~115 공식 획득처 미공개. 105레벨 장비 +0→+1의 공식 비용(2개, G68)을 전투 1회분으로 봄")),
    ("newera_squad", dict(what="100·105레벨 결사대 1회 뉴에라의 강화석", low=3, base=5, high=8, unit="개",
                          why="47차 stone100_squad(결사대 낙원의 강화석 5개)와 같은 규모")),
    ("newera_raid110", dict(what="110레벨 레이드 1회 뉴에라의 강화석", low=0, base=1, high=2, unit="개",
                            why="하루 5종을 돌 수 있어 1회 수량을 작게 둔다")),
    ("newera_raid115", dict(what="115레벨 레이드 1회 뉴에라의 강화석", low=1, base=2, high=3, unit="개",
                            why="115레벨 장비 +0→+1의 공식 비용(2개, G68)을 1회분으로 봄")),
    ("loot_craft", dict(what="제작용 레이드 전리품 1회 수량(봉인된 힘·계승석 조각)", low=1, base=1, high=2, unit="개",
                        why="공식 목록(G94·G154)에 이름만 있고 수량·확률이 없다. 확률을 지어내지 않고 완수 1회 고정 1개로 둔다")),
    ("loot_steel", dict(what="110·115레벨 레이드 1회 자르딘 강철", low=0, base=1, high=2, unit="개",
                        why="공식 목록(G94·G154)에 이름만 있다. 완수 1회 고정 1개로 둔다")),
])
NOTE_ONLY = OrderedDict([
    ("levels_xp", dict(what="레벨별 필요 진행 경험치", low="-", base="90대 300 · 100대 700 · 105대 800 · 110대 900(한 레벨)", high="-",
                       unit="점", why="공식 레벨 경험치 미공개(master_levels 전부 미확인). 진행 조건을 두기 위한 가정",
                       scope="엑셀 「레벨」 표에서 직접 편집")),
    ("story_gate", dict(what="이야기 전투 입장 조건(레벨·장비 단계)", low="-", base="「조건」 표의 s2·s4·s5·s6·s7", high="-", unit="규칙",
                        why="성장이 다음 구간을 여는 구조를 확인하기 위한 가정", scope="엑셀 「조건」 표에서 직접 편집")),
    ("gear_swap", dict(what="장비 교체 때 강화 단계", low="-", base="승계하지 않음(새 장비 +0)", high="-", unit="규칙",
                       why="공식 승계 규칙 미수집. 교체로 사라지는 성장을 그대로 보이는 쪽을 기준으로 둔다",
                       scope="엑셀 「성장단계」 표의 재료로 쓰는 장비·「성장대상」 표의 강화하는 장비")),
    ("stop_rule", dict(what="플레이어 행동 목표 단계", low="-", base="교체 전 장비 +5(110 액세서리 +7) · 115 무기·방어구 +7 · 115 액세서리 +10",
                       high="-", unit="규칙", why="무기·방어구 +6부터 실패하면 처음으로 돌아가 교체 전 장비에는 하지 않는다고 봄",
                       scope="엑셀 「성장대상」 표의 행동 목표 단계")),
])


def _round(x, step):
    return max(step, int(round(x / step)) * step)


def derived():
    """이야기 전투 보상·제작 비용·액션 비용 가정(한 칸 = 가정 하나). 낮음·높음은 기준의 0.5배·1.5배."""
    out = OrderedDict()
    nm = {s[0]: s[1] for s in STORY}
    for sk, _n, minutes, _c, _g, rw in STORY:
        for i, (item, q) in enumerate(rw, 1):
            st = 1 if q < 100 else 50 if q < 10000 else 10000
            out[f"{sk}_r{i}"] = dict(what=f"{nm[sk]} 첫 성공 {item}", low=_round(q * 0.5, st), base=q, high=_round(q * 1.5, st),
                                     unit="점" if item == XP else "개", why="신규 이야기 전투의 첫 성공 보상. 다음 투자를 시작할 재료 일부만 준다")
    for ck, mk, use, lv, _s, mats in CRAFT:
        for i, (item, q) in enumerate(mats, 1):
            st = 10000 if q >= 10000 else 1
            out[f"{ck}_c{i}"] = dict(what=f"{GEAR[mk]['name']} 제작 {item}", low=_round(q * 0.5, st), base=q, high=_round(q * 1.5, st),
                                     unit="개", why=f"공식 제작 재료 미공개. {lv}레벨 장비 +4~+7 강화 비용 합과 비슷한 규모로 둔 가정")
    for st, q, _c in ACTION:
        out[f"action_c{st}"] = dict(what=f"주력 액션 강화 {st}랭크 AP", low=_round(q * 0.5, 50), base=q, high=_round(q * 1.5, 50), unit="AP",
                                    why="공식 랭크 비용 미수집. 액세서리 강화·인챈트 복원과 AP를 나눠 쓰는 성장 축을 넣기 위한 가정")
    return out


@contextlib.contextmanager
def assumptions48():
    """47차 생성기의 가정 표를 48차 표로 잠시 바꿔 쓴다(47차 모듈은 그대로 돌려놓는다)."""
    keep = E47.ASSUMPTIONS, E47.A
    merged = OrderedDict((k, dict(v)) for k, v in keep[0].items() if k != "roadmap_days")
    merged.update((k, dict(v)) for k, v in NEW.items())
    merged.update(derived())
    merged.update((k, dict(v)) for k, v in NOTE_ONLY.items())
    E47.ASSUMPTIONS, E47.A = merged, {k: v["base"] for k, v in merged.items()}
    try:
        yield merged
    finally:
        E47.ASSUMPTIONS, E47.A = keep


def combat_base():
    c = E47.combat_base()
    c["source"] = {"pack": "heroes_kr_first_48", "version": "48.0.0"}
    c["slots"] = {"weapon": {"name": "무기"}, "armor": {"name": "방어구"}, "accessory": {"name": "액세서리"}}
    c["provenance"]["unsupported"] = ["전투 미모델(콘텐츠 성공률 1 고정). 장비·액션 성장은 다음 전투의 입장 조건으로만 진행에 쓰인다",
                                      "인챈트 실패 미모델(복원은 조건으로만 켠다)", "90레벨 이전 구간 자료 없음"]
    return c


class First(E47.Builder):
    """47차 경제(콘텐츠·지급·비용·변환)를 그대로 만들고, 첫 회차 연속 진행에 빈 곳만 더한다."""

    def cond(self, owner, key, field, conds, start=1):
        for i, (t, ref, val) in enumerate(conds, start):
            row = {"owner": owner, "owner_key": key, "field": field, "seq": i, "type": t}
            if ref is not None:
                row["ref"] = ref
            if val is not None:
                row["value"] = val
            self.T["conditions"].append(row)

    def add_reward(self, rule, src, event, item, key, basis, extra=None, limit_key=None):
        self.reward(rule, src, event, item, E47.A[key], basis, extra=extra)
        self.link(key, "지급 수량", rule, self.it(item))
        if limit_key:
            self.limited(limit_key, rule)

    # ---- 콘텐츠
    def build_first_contents(self):
        T, A = self.T, E47.A
        self.it(XP, basis="48차 가정: 공식 레벨 경험치 미공개 → 진행 조건용 누적 지표")
        for sk, nm, minutes, ch, gate, rw in STORY:
            T["contents"].append({"key": sk, "order": len(T["contents"]) + 1, "name": f"{nm}(가정)", "kind": "story",
                                  "region": "kr", "act": next(c[1] for c in CHAPTERS if c[0] == ch), "stage": ch,
                                  "success_min": minutes, "fail_min": minutes, "profile": "replay", "cycle_reset": False,
                                  "purpose": "다음 구간을 여는 진행 전투(1회)",
                                  "reward_role": "[assumed] 48차 신규 콘텐츠. 이름·소요 분·입장 조건·보상 모두 기획 가정"})
            self.cond("contents", sk, "unlock", gate)
            for i, (item, _q) in enumerate(rw, 1):
                self.add_reward(f"R/{sk}/{i}", sk, "first_success", item, f"{sk}_r{i}", f"가정 {sk}_r{i}: 첫 성공 1회 보상")
        self.content("outpost", "뉴에라 전초전(가정)", "field", "min_outpost", "assumed",
                     "48차 신규 공급처. 이름·분·횟수·보상 모두 기획 가정", "뉴에라의 강화석을 매일 얻는 짧은 전투")
        self.cond("contents", "outpost", "unlock", [("level", None, 100)])
        self.add_reward("R/outpost/stone", "outpost", "success", "뉴에라의 강화석", "newera_outpost",
                        "가정 newera_outpost: 공식 획득처 미공개 · 하루 횟수는 가정 clear_per_day_outpost",
                        {"limit": {"count": A["clear_per_day_outpost"], "period": "day"}}, "clear_per_day_outpost")
        for ck, conds in UNLOCK.items():
            self.cond("contents", ck, "unlock", conds)
        for c in T["contents"]:
            c["stage"] = STAGE_OF.get(c["key"], c.get("stage"))
            if c["stage"]:
                c["act"] = next(x[1] for x in CHAPTERS if x[0] == c["stage"])
        # 진행 경험치: 전투를 이길 때마다(재화의 하루·주간 완수 한도와 무관 — 한도 뒤 반복 전투는 경험치만 준다)
        for key, srcs in (("xp_field", ["redmoon", "niflheim"]), ("xp_short", ["seal_battle", "prof_ore"]),
                          ("xp_squad", [f"squad_{i}" for i in range(1, 5)]), ("xp_raid", STEEL), ("xp_outpost", ["outpost"])):
            for s in srcs:
                self.add_reward(f"R/{s}/xp", s, "success", XP, key, f"가정 {key}: 공식 경험치 미공개. 재화 완수 한도와 무관하게 지급")
        lim = {"day": {"limit": {"count": A["clear_per_day_raid"], "period": "day"}},
               "week": {"limit": {"count": A["clear_per_week_squad"], "period": "week"}}}
        for s in ("squad_3", "squad_4"):
            self.add_reward(f"R/{s}/newera", s, "success", "뉴에라의 강화석", "newera_squad",
                            "가정 newera_squad: 공식 획득처 미공개 · 완수 한도는 가정 clear_per_week_squad", lim["week"], "clear_per_week_squad")
        for s in STEEL:
            k = "newera_raid110" if s.startswith("raid110") else "newera_raid115"
            self.add_reward(f"R/{s}/newera", s, "success", "뉴에라의 강화석", k,
                            f"가정 {k}: 공식 획득처 미공개 · 완수 한도는 가정 clear_per_day_raid", lim["day"], "clear_per_day_raid")
            self.add_reward(f"R/{s}/steel", s, "success", "자르딘 강철", "loot_steel",
                            "공식 전리품 목록(G94·G154)에 이름만 있음 · 수량은 가정 loot_steel · 확률을 지어내지 않고 고정", lim["day"],
                            "clear_per_day_raid")
        for s, item in LOOT:
            self.add_reward(f"R/{s}/{hashlib.sha1(item.encode()).hexdigest()[:6]}", s, "success", item, "loot_craft",
                            "공식 전리품 목록(G94·G154)에 이름만 있음 · 수량은 가정 loot_craft · 확률을 지어내지 않고 고정", lim["day"],
                            "clear_per_day_raid")

    # ---- 성장: 47차 공식 강화 + 제작(교체) + 액션
    def build_first_growth(self):
        T = self.T
        T["gear"] = [{"key": k, "order": i, "name": g["name"], "slot": g["slot"], "ilvl": g["ilvl"], "tier": g["tier"]}
                     for i, (k, g) in enumerate(GEAR.items(), 1)]
        T["claims"] = [{"key": "start_gear", "order": 1, "name": "시작 장비 3개(무료 보급)", "limit": "account_once",
                        "extra": {"gear": ["w90", "a90", "c90"],
                                  "basis": "가정: 90레벨 캐릭터의 시작 장비(+0). 공개 자료 없음. 직접 투자로 세지 않는다"}}]
        order = {k: i for i, k in enumerate(ORDER, 1)}
        for s in T["growth_systems"]:
            s["enabled"] = s["key"] in order
            s["inv_order"] = order.get(s["key"], 100 + s["order"])
        gear_of = {"weapon": "w", "armor": "a", "acc": "c"}
        for t in T["growth_targets"]:
            t["unit"] = "단계"
            for f, g in gear_of.items():
                lv = t["key"][len(f):-2]
                if t["key"].startswith(f) and lv.isdigit() and f"{g}{lv}" in GEAR:
                    t["gear"] = f"{g}{lv}"
                    t["stop"] = STOPS.get(t["key"])
                    t["swap"] = "상위 장비를 만들 때 재료로 쓰면 이 강화 단계도 사라진다(승계 없음, 가정)"

        def system(key, nm, cls, desc):
            T["growth_systems"].append({"key": key, "order": len(T["growth_systems"]) + 1, "name": nm, "cls": cls,
                                        "scope": "character", "enabled": True, "inv_order": order[key], "carry": "keep",
                                        "effects_on": False, "desc": desc})
        system("action", "주력 액션 강화(가정)", "skill", "48차 가정. AP를 액세서리 강화와 나눠 쓰는 성장 축. 전투 미모델이라 효과는 랭크로만 본다")
        T["growth_targets"].append({"key": "action_t", "order": len(T["growth_targets"]) + 1, "system": "action",
                                    "name": "주력 액션", "slot": "주력 액션", "start": 0, "max": len(ACTION), "equip": "상시 적용",
                                    "swap": "장비를 바꿔도 유지", "unit": "랭크"})
        for st, q, gate in ACTION:
            T["growth_stages"].append({"target": "action_t", "stage": st, "order": st, "label": f"{st}랭크", "minutes": 0,
                                       "status": "assumed", "note": f"가정 action_c{st}", "apply": "배운 즉시 적용"})
            T["costs"].append({"growth": "action_t", "stage": st, "order": 100 * st, "item": self.it("AP"), "qty": q})
            self.link(f"action_c{st}", "단계 비용", "action_t", self.it("AP"), stage=st)
            self.cond("growth_stages", f"action_t@{st}", "requires", [gate])
        for ck, mk, use, lv, story, mats in CRAFT:
            g = GEAR[mk]
            system(ck, f"{g['name']} 제작", "other", f"48차 가정. {GEAR[use]['name']}를 재료로 써서 교체한다")
            T["growth_targets"].append({"key": f"{ck}_t", "order": len(T["growth_targets"]) + 1, "system": ck,
                                        "name": f"{g['name']}", "slot": g["slot"], "start": 0, "max": 1, "equip": "만들면 바로 장착",
                                        "swap": f"{GEAR[use]['name']}와 그 강화 단계가 사라진다(가정)", "unit": "보유"})
            T["growth_stages"].append({"target": f"{ck}_t", "stage": 1, "order": 1, "label": "제작", "minutes": 0, "status": "assumed",
                                       "makes_gear": mk, "consumes_gear": use, "note": f"가정 {ck}_c1~c{len(mats)}",
                                       "apply": "제작 즉시 장착"})
            for i, (item, q) in enumerate(mats, 1):
                T["costs"].append({"growth": f"{ck}_t", "stage": 1, "order": 100 + i, "item": self.it(item), "qty": q})
                self.link(f"{ck}_c{i}", "단계 비용", f"{ck}_t", self.it(item), stage=1)
            self.cond("growth_stages", f"{ck}_t@1", "requires", [("level", None, lv), ("cleared", story, None)])

    # ---- 로드맵(챕터)·사건·기준
    def build_roadmap(self):
        T = self.T
        T["regions"] = [{"key": "kr", "order": 1, "name": "마영전 KR"}]
        T["profiles"] = [{"key": "replay", "order": 1, "name": "재생(성공 고정)", "interrupt": 0, "rate:replay": 1, "opp:incoming": 0}]
        T["cohorts"] = [{"key": k, "order": i, "label": lab, "profile": "replay", "session": m}
                        for i, (k, lab, m) in enumerate((("light_60", "가벼운 이용(하루 60분)", 60), ("base_120", "보통 이용(하루 120분)", 120),
                                                         ("heavy_240", "많이 이용(하루 240분)", 240)), 1)]
        T["levels"] = [{"level": lv, "xp": xp} for lv, xp in levels()]
        for i, (ch, act, an, nm, lv, plan, a, b, acts, intent, basis) in enumerate(CHAPTERS, 1):
            T["roadmap"].append({"key": ch, "order": i, "cycle": 1, "level": lv, "name": nm, "act": act, "region": "kr",
                                 "minutes": plan, "act_name": an, "enter": EVENTS[i - 2][0] if i > 1 else None, "exit": EVENTS[i - 1][0],
                                 "plan_end": plan, "win_from": a, "win_to": b, "activities": acts, "intent": intent,
                                 "plan_basis": f"기획 입력(가정): {basis}", "choice": "실험 조건으로 비교",
                                 "observe": "목표 시각의 성장 수준과 실제 챕터 종료 시각"})
        for i, (k, nm, conds) in enumerate(EVENTS, 1):
            T["milestones"].append({"key": k, "order": i, "name": nm, "region": "kr"})
            self.cond("milestones", k, "when", ([("milestone", EVENTS[i - 2][0], None)] if i > 1 else []) + conds)
        self.cond("campaign", "campaign", "complete_when", [("milestone", EVENTS[-1][0], None)])
        plan = {c[0]: c[5] for c in CHAPTERS}
        for i, (k, ch, nm, axis, m, v, need, bundle, basis) in enumerate(CRITERIA, 1):
            T["goals"].append({"key": k, "order": i, "stage": ch, "label": k, "name": nm, "scope": "character", "actor": "mercenary",
                               "axis": axis, "need": "required" if need else "optional", "population": "all", "target_kind": "conditions",
                               "target_rate": RATE if need else None, "deadline_unit": "play_minutes", "deadline": plan[ch], "min": v,
                               "purpose": "평가 기준(플레이어 행동에 쓰지 않음)", "measure": m, "op": "ge",
                               "unit": "보유" if m.startswith("craft") else "랭크" if m == "action_t" else "단계", "bundle": bundle,
                               "p90_max": plan[ch] + P90_ADD if need else None, "p95_max": plan[ch] + P95_ADD if need else None,
                               "basis": f"기획 입력: {basis}"})
        T["play_goals"] = []         # 플레이어 행동 목표는 이야기 진행·투자 순서·행동 목표 단계로만 정한다(평가 기준을 복사하지 않음)
        T["obs_times"] = [{"minutes": m, "label": f"{m // 120}일(120분 기준)"} for m in (480, 840, 1200, 1680, 2160, 5400)]
        T["invest_policies"] = [{"key": "existing", "order": 1, "name": "열린 성장을 순서대로 바로 투자", "farming": "include_new",
                                 "timing": "immediate", "desc": "결제할 수 있으면 투자 순서대로 바로 투자. 행동 목표 단계까지만"}]

    def build_items(self):
        super().build_items()
        xp = self.it(XP)
        for r in self.T["items"]:
            if r["key"] == xp:
                r.update(cls="progress", unit="점", origin=None, role="레벨 진행 조건용 누적 지표(가정)", spendable=False)

    def build_assumptions(self):
        super().build_assumptions()
        for r in self.T["assumptions"]:
            n = NOTE_ONLY.get(r["key"])
            if n:
                r["scope"], r["editable"] = n["scope"], False

    def build_experiments(self):
        T = self.T
        conds = [("F00", "기준안", "현재 지급표와 성장 비용 그대로", [])]
        conds += [(k, nm, desc, [(var, tgt, self.it(item) if item else None, st, val) for var, tgt, item, st, val in vs])
                  for k, nm, desc, vs in COMPARE]
        for i, (k, nm, desc, vs) in enumerate(conds, 1):
            T["experiments"].append({"key": k, "order": i, "set": "첫 회차 48", "name": nm, "desc": desc, "growth": "source"})
            for j, (var, tgt, item, st, val) in enumerate(vs, 1):
                T["exp_vars"].append({"exp": k, "seq": j, "var": var, "target": tgt, "item": item, "stage": st, "value": val})

    def build_info(self, combat):
        super().build_info(combat)
        T = self.T
        new = {"title": TITLE, "version": "48.0", "combat_base": "packs/workbook/" + COMBAT.name, "parent_version": "47.0",
               "reason": "48차 첫 회차 성장 템포 검증", "policy_id": "heroes_kr_first_48",
               "notice": "「첫 회차 가설」: 마비노기 영웅전 KR 공개 자료(기준일 2026-12-20)가 있는 90레벨부터 115레벨 첫 주력 장비 완성까지를 "
                         "한 회차로 놓았다. 실제 상용 게임의 회차 정의가 아니다. 공식 값과 기획 가정을 행마다 구분한다. 전투 미모델(재생 모드)"}
        for r in T["info"]:
            r["value"] = new.get(r["field"], r["value"])
        for r in T["settings"]:
            v = r["value"]
            if r["field"] == "campaign":
                v.update(note="첫 회차 하나(90레벨 시작 → 마지막 이야기 전투). 끝나면 집계를 멈춘다", growth_progress=True)
            elif r["field"] == "reward_plans":
                r["value"] = {"A": {"name": "공식 + 가정", "note": "47차 공식 자료·가정 + 48차 신규 구간 가정"}}
            elif r["field"] == "policies.choice":
                v["next_need"] = True        # 첫 투자 재료를 오늘 더 못 모으면 순서대로 다음 투자의 재료를 모은다(없으면 접속 종료)
            elif r["field"] == "policies.defaults":
                v["auto_next_cycle"] = True
            elif r["field"] == "econ.run":
                r["value"] = {"minutes": 5400, "days": 45, "samples": 20, "seed": 4801, "cohorts": ["base_120"],
                              "orders": ["gear_first"], "bins": 45, "main": {"samples": 1000, "cohorts": ["light_60", "base_120", "heavy_240"],
                                                                                "conds": ["F00"] + [c[0] for c in COMPARE]}}
        T["settings"].append({"field": "levels", "value": {"currency": self.it(XP), "name": "레벨", "base": LEVEL_BASE}})


# 비교안: 기준안 1,000명(보통 이용) 진단에서 나온 원인 후보에서 골랐다. 조건마다 숫자 하나만 바꾼다.
# 진단: 105레벨 무기를 목표 960분까지 못 가진 75명 모두 뉴에라의 광석이 부족했고, 71명은 같은 광석을 105레벨 방어구 제작에 먼저 썼다.
# 뉴에라의 광석은 그 뒤 105·110레벨 액세서리 강화가 막힌 1순위 재료이기도 하다. 두 값 모두 공개되지 않은 기획 가정(s3_r3, craft_a105_c3)이다.
COMPARE = [
    ("F01", "광석 지급만 변경: 이야기 전투 3의 뉴에라의 광석 5 → 10",
     "핵심 재료 지급 한 곳만 바꾼다. 105레벨 무기 제작 직전 구간의 첫 성공 보상. 성장 비용·행동·한도는 그대로",
     [("지급 수량", "R/s3/3", "뉴에라의 광석", None, "10")]),
    ("F02", "경쟁 비용만 변경: 105레벨 방어구 제작의 뉴에라의 광석 10 → 5",
     "105레벨 무기와 같은 광석을 쓰는 방어구 제작 비용 한 곳만 바꾼다. 지급·다른 비용·행동은 그대로",
     [("단계 비용", "craft_a105_t", "뉴에라의 광석", 1, "5")]),
]


def build():
    with assumptions48():
        b = First()
        week = b.build_contents()
        b.build_first_contents()
        b.build_conversions(week)
        b.build_growth()
        b.build_first_growth()
        b.build_stock()
        b.build_roadmap()
        b.build_loot()
        b.build_items()
        b.build_assumptions()
        b.build_experiments()
        combat = combat_base()
        b.build_info(combat)
        b.assumptions = copy.deepcopy(E47.ASSUMPTIONS)
    return b, combat


def workbook():
    """(엑셀 바이트, 전투 기반 바이트, Builder, 팩). 파일은 쓰지 않는다."""
    b, combat = build()
    raw = (json.dumps(combat, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode()
    sha = hashlib.sha256(raw).hexdigest()
    for r in b.T["info"]:
        if r["field"] == "combat_sha":
            r["value"] = sha
    combat = dict(json.loads(raw), _sha=sha)
    first = write_source(b.T, combat, None, title=TITLE, created=STAMP)
    res = compile_book(first, combat)
    if res["pack"] is None:
        for e in res["errors"][:40]:
            print("오류:", e.get("sheet"), e.get("cell"), e.get("key"), e["message"])
        raise SystemExit(1)
    out = write_source(b.T, combat, res["pack"], title=TITLE, created=STAMP)
    return out, raw, b, compile_book(out, combat)


def main():
    out, raw, b, res = workbook()
    COMBAT.write_bytes(raw)
    OUT.write_bytes(out)
    p = res["pack"]
    print(f"{OUT.name}: 챕터 {len(res['tempo']['chapters'])}, 기준 {len(res['tempo']['criteria'])}, 콘텐츠 {len(p['contents'])}, "
          f"투자 {len(p['investments'])}, 품목 {len(b.T['items'])}, 조건 {len(b.T['experiments'])}, 가정 {len(b.T['assumptions'])}")
    return b, p


if __name__ == "__main__":
    main()
