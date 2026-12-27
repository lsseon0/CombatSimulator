"""마영전 KR 「첫 회차 전체(가설)」 원본(48차)을 47차 생성기를 이어받아 만든다.

출력
- packs/workbook/heroes_kr_first_48.xlsx        : 앱 실행용 엑셀 원본. 90레벨 시작 → 115레벨 첫 주력 장비 완성까지 한 번에 이어서 실행
- packs/workbook/combat_heroes_kr_first_48.json : 전투 기반(재생 모드, 장비 부위 3개)

원칙(48차 지시)
- 47차 원본(heroes_kr_econ_47.xlsx)과 공식 자료는 그대로 둔다. 47차의 콘텐츠·지급·비용·변환을 그대로 이어받고 빈 구간만 채운다.
- 공식 공지로 확인한 값(tools/heroes48/official.py: 입장 레벨·완수 한도·105→115 경험치·레벨 달성 보상·여정의 인장·
  기간 미션·액세서리 제작 재료)은 공식으로 적고,
  나머지 새로 채운 값은 모두 「기획 가정」이다(근거·낮음/기준/높음). 가정을 공개 수치라고 부르지 않는다.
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
from tools.heroes48 import official as OF  # noqa: E402

WB = ROOT / "packs" / "workbook"
OUT = WB / "heroes_kr_first_48.xlsx"
COMBAT = WB / "combat_heroes_kr_first_48.json"
STAMP = datetime(2026, 12, 25, tzinfo=timezone.utc)
TITLE = "마영전 KR 90~115 첫 회차 전체(48차 가설)"
XP = "경험치"
OLD_BOX = "뉴에라 재료 선택 상자 (ID 공유 가능)"      # 47차 품목 이름. 48차 원본은 고르는 수량이 다른 두 상자(OF.SELECT_BOX)로 나눈다

# ---------------------------------------------------------------- 레벨: 105→115는 공식(P971·P1055), 90→105는 공식 표를 찾지 못해 가정
LEVEL_BASE = 90
FIELD_XP = OF.XP["redmoon"][0]          # 지역 전투 1회의 공식 경험치. 공식 값이 없는 전투의 기준 단위로 쓴다
NEED_90 = 3 * FIELD_XP                  # 90대 한 레벨 = 지역 전투 3회분(48차 가정을 그대로 두고 단위만 공식 값으로 바꿈)


def need_100(lv):
    """100대(101~105 도달) 한 레벨 가정: 공식 표가 레벨마다 같은 비율로 오르므로 105→106 값을 같은 비율로 거꾸로 이었다."""
    first, (last_lv, last, _d) = OF.LEVEL_NEED[106][0], OF.LEVEL_LAST
    ratio = (last / first) ** (1 / (last_lv - 106))
    return int(round(first / ratio ** (106 - lv), -4))


def levels():
    out, acc = [], 0
    for lv in range(LEVEL_BASE + 1, 116):
        acc += OF.LEVEL_NEED[lv][0] if lv in OF.LEVEL_NEED else need_100(lv) if lv > 100 else NEED_90
        out.append((lv, acc))
    return out


# ---------------------------------------------------------------- 챕터(진행 구간). 계획 시각·허용 범위는 기획 입력
# (키, ACT, ACT 이름, 이름, 레벨 표시, 계획 누적 분, 허용 시작, 허용 끝, 주요 활동, 설계 의도, 계획 근거)
CHAPTERS = [
    ("CH1", 1, "출발", "첫 출정과 첫 강화", "90", 120, 60, 180, "첫 출정 전투 · 지역 전투 · 90레벨 무기 +3",
     "첫 유효 투자: 받은 재료로 무기를 강화하면 다음 이야기 전투가 열린다", "하루 120분 기준 1일차 안"),
    ("CH2", 1, "출발", "장비냐 액션이냐", "90~100", 480, 360, 600, "지역 전투 · 결사대 · 인장 전투",
     "골드는 무기·방어구·액세서리가, AP는 액션과 액세서리가 나눠 쓴다. 무엇을 먼저 키울지 고른다", "하루 120분 기준 4일차"),
    ("CH3", 2, "결사대", "100레벨 결사대", "100~105", 840, 660, 1020, "결사대 · 미혹의 탑 · 뉴에라 전초전 · 액션 강화",
     "105레벨 장비 재료(뉴에라)를 모으기 시작한다", "하루 120분 기준 7일차"),
    ("CH4", 3, "첫 교체", "105레벨 무기로 교체", "105", 960, 780, 1200, "105 무기 제작 · 장비 시험 전투",
     "90레벨 무기를 재료로 써서 105레벨 무기를 만든다. 강화 단계는 이어지지 않는다", "하루 120분 기준 8일차"),
    ("CH5", 3, "첫 교체", "뉴에라 재료 경쟁", "105~110", 1200, 960, 1500, "105 무기 강화 · 105 방어구·액세서리 제작",
     "뉴에라의 광석·가죽을 제작과 액세서리 강화가 함께 쓴다(중반 재료 경쟁)", "하루 120분 기준 10일차"),
    ("CH6", 4, "아르드리", "110레벨 레이드와 상위 무기", "110", 1440, 1200, 1800, "아르드리 레이드 5종 · 붉은 달의 기운 · 110 무기 제작",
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
    ("s1", "이야기 전투 1: 첫 출정", 10, "CH1", [], [(XP, OF.XP_STORY), ("골드", 50000), ("낙원의 강화석", 4)]),
    ("s2", "이야기 전투 2: 장비 점검", 10, "CH1", [("cleared", "s1", None), ("invested", "weapon90_t@3", None)],
     [(XP, OF.XP_STORY), ("골드", 50000), ("봉인의 힘: 파편", 3), ("여명의 광석", 3)]),
    ("s3", "이야기 전투 3: 결사대 길목", 10, "CH3", [("cleared", "s2", None), ("level", None, 100)],
     [(XP, OF.XP_STORY), ("골드", 100000), ("뉴에라의 광석", 5)]),
    ("s4", "이야기 전투 4: 새 무기 시험", 10, "CH4", [("cleared", "s3", None), ("level", None, 105), ("gear", "w105", None)],
     [(XP, OF.XP_STORY), ("골드", 100000), ("뉴에라의 강화석", 4)]),
    ("s5", "이야기 전투 5: 아르드리 진입", 12, "CH5",
     [("cleared", "s4", None), ("level", None, 110), ("invested", "weapon105_t@3", None), ("gear", "a105", None)],
     [(XP, OF.XP_STORY), ("골드", 150000), ("뉴에라의 가죽", 4)]),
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
# 47차 콘텐츠의 해금(공식 최소·권장 레벨, G91·G94·G154, 붉은 달·미혹의 탑은 official.ENTRY). 이야기 전투 조건은 가정
UNLOCK = {"squad_3": [("level", None, 100)], "squad_4": [("level", None, 105)]}
UNLOCK.update({k: [("level", None, lv)] for k, (lv, _doc) in OF.ENTRY.items()})
UNLOCK.update({f"raid110_{i}": [("level", None, 110), ("cleared", "s5", None)] for i in range(1, 6)})
UNLOCK.update({f"raid115_{i}": [("level", None, 115), ("cleared", "s6", None)] for i in range(1, 5)})
STAGE_OF = {"squad_1": "CH2", "squad_2": "CH2", "squad_3": "CH3", "squad_4": "CH5", "outpost": "CH3", "tower5": "CH3",
            "tower20": "CH3", "seal_battle": "CH2", "prof_ore": "CH2", "redmoon": "CH6", "niflheim": "CH1",
            "daily_mission": "CH1"}
STAGE_OF.update({f"raid110_{i}": "CH6" for i in range(1, 6)})
STAGE_OF.update({f"raid115_{i}": "CH8" for i in range(1, 5)})

# ---------------------------------------------------------------- 장비(대표 1벌) · 제작(교체). 재료 이름은 공식 전리품 목록,
# 수량은 110·115 액세서리만 공식(official.RECIPE)이고 나머지는 가정
GEAR = OrderedDict()
for _f, _slot, _nm in (("w", "weapon", "무기"), ("a", "armor", "방어구"), ("c", "accessory", "액세서리")):
    for _t, _lv in enumerate((90, 105, 110, 115), 1):
        GEAR[f"{_f}{_lv}"] = {"name": f"{_lv}레벨 대표 {_nm}", "slot": _slot, "ilvl": _lv, "tier": _t}
CRAFT = [      # (키, 만드는 장비, 쓰는 장비, 레벨, 먼저 이길 전투, 재료)
    ("craft_w105", "w105", "w90", 105, "s3", [("골드", 300000), ("뉴에라의 광석", 20), ("뉴에라의 가죽", 4)]),
    ("craft_a105", "a105", "a90", 105, "s3", [("골드", 250000), ("뉴에라의 가죽", 6), ("뉴에라의 광석", 10)]),
    ("craft_c105", "c105", "c90", 105, "s3", [("골드", 200000), ("뉴에라의 옷감", 4), ("뉴에라의 광석", 6)]),
    ("craft_w110", "w110", "w105", 110, "s5", [("골드", 500000), ("아르드리의 봉인된 힘: 무기", 3), ("예리한 계승석 조각", 2)]),
    ("craft_a110", "a110", "a105", 110, "s5", [("골드", 400000), ("아르드리의 봉인된 힘: 가슴 방어구", 3), ("오롯한 계승석 조각", 2)]),
    ("craft_c110", "c110", "c105", 110, "s5", OF.RECIPE["craft_c110"][2]),
    ("craft_w115", "w115", "w110", 115, "s6", [("골드", 800000), ("오르나의 봉인된 힘: 무기", 4), ("자르딘 강철", 4)]),
    ("craft_a115", "a115", "a110", 115, "s6", [("골드", 600000), ("오르나의 봉인된 힘: 가슴 방어구", 4), ("자르딘 강철", 4)]),
    ("craft_c115", "c115", "c110", 115, "s6", OF.RECIPE["craft_c115"][2]),
]
# 레이드 전리품 가운데 제작에 쓰는 품목: 완수 1회 고정 1개(확률 미공개 → 임의 확률을 만들지 않고 고정)
LOOT = [("raid110_1", "아르드리의 봉인된 힘: 무기"), ("raid110_1", "예리한 계승석 조각"),
        ("raid110_2", "아르드리의 봉인된 힘: 가슴 방어구"), ("raid110_2", "오롯한 계승석 조각"), ("raid110_3", "밀레드의 봉인된 힘"),
        ("raid110_5", "매끈한 계승석 조각"), ("raid110_5", "단단한 계승석 조각"),
        ("raid115_1", "오르나의 봉인된 힘: 무기"), ("raid115_2", "오르나의 봉인된 힘: 가슴 방어구"),
        ("raid115_3", "매끈한 계승 원석"), ("raid115_3", "단단한 계승 원석"),
        ("raid115_4", "브레스의 달빛 봉인된 힘"), ("raid115_4", "매끈한 계승 원석"), ("raid115_4", "단단한 계승 원석")]
# 46차가 표 칸에서 앞 낱말만 옮긴 전리품 이름(G94 「장비 제작 재료: 계승석 조각」, G154 「장비 제작 재료: 계승 원석」)을 온전한 이름으로 읽는다
PIECE = ("예리한", "안정된", "가벼운", "오롯한", "단단한", "매끈한")
PIECE_OF = {"raid110": ("계승석 조각", "G94"), "raid115": ("계승 원석", "G154")}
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
    ("xp_niflheim", dict(what="니플헤임 전투 1회 경험치", low=OF.XP_STORY, base=FIELD_XP, high=OF.XP["squad"][0], unit="점",
                         why="공식 값을 찾지 못함. 같은 지역 전투인 붉은 달의 공식 값(1,600만, P1144)과 같게 둠. 낮음 = 메인 스토리 한 편, 높음 = 결사대 1회의 공식 값")),
    ("xp_short", dict(what="인장·전문기술 전투 1회 경험치", low=int(FIELD_XP * 0.3), base=FIELD_XP // 2, high=int(FIELD_XP * 0.8), unit="점",
                      why="재화가 목적인 전투라 지역 전투의 절반")),
    ("xp_raid", dict(what="레이드 1회 경험치", low=FIELD_XP, base=OF.XP["squad"][0], high=2 * OF.XP["squad"][0], unit="점",
                     why="공식 값을 찾지 못함(상향했다는 공지만 있음, P1055). 여럿이 하는 보스 전투인 결사대 1회의 공식 값(2,140만, P1114)과 같게 둠")),
    ("xp_outpost", dict(what="뉴에라 전초전 1회 경험치", low=OF.XP_STORY, base=FIELD_XP, high=OF.XP["squad"][0], unit="점", why="니플헤임과 같은 값")),
    ("min_outpost", dict(what="뉴에라 전초전 1회 소요 분", low=5, base=8, high=12, unit="분", why="짧은 전투(47차 min_short와 같은 값)")),
    ("clear_per_day_outpost", dict(what="뉴에라 전초전 하루 완수 보상 횟수", low=1, base=2, high=3, unit="회/일",
                                   why="신규 공급처. 니플헤임(하루 3회 가정)보다 적게 둔다")),
    ("newera_outpost", dict(what="뉴에라 전초전 1회 뉴에라의 강화석", low=1, base=2, high=3, unit="개",
                            why="110레벨 전 구간에서 전투 1회 공식 획득 수량을 찾지 못함(붉은 달 일반 난이도는 110레벨부터, P1114·P1181). "
                                "105레벨 장비 +0→+1의 공식 비용(2개, G68)을 전투 1회분으로 봄")),
    ("newera_squad", dict(what="100·105레벨 결사대 1회 뉴에라의 강화석", low=3, base=5, high=8, unit="개",
                          why="공식 결사대 보상 상자 목록(G91)에는 이 품목이 없다. 110레벨 전 강화 재료를 얼마나 주는지 확인되는 공식 획득처를 찾지 못해 공급처로 정한 기획 가정. "
                              "수량은 47차 stone100_squad(결사대 낙원의 강화석 5개)와 같은 규모")),
    ("box105_qty", dict(what="105레벨 달성 뉴에라 재료 상자의 뉴에라의 옷감·가죽·광석·강화석·오브(각각)", low=5, base=OF.SHOP_BOX_QTY, high=20, unit="개",
                        why="상자 1개 지급은 공식(P1144)이나 내용물이 공지에 없다. 인장 상점 「뉴에라 재료 상자」의 공식 내용물(다섯 품목 10개씩, P1181)을 준용")),
    ("loot_craft", dict(what="제작용 레이드 전리품 1회 수량(봉인된 힘·계승석 조각·계승 원석)", low=1, base=1, high=2, unit="개",
                        why="공식 목록(G94·G154)에 이름만 있고 수량·확률이 없다. 확률을 지어내지 않고 완수 1회 고정 1개로 둔다")),
    ("loot_steel", dict(what="110·115레벨 레이드 1회 자르딘 강철", low=0, base=1, high=2, unit="개",
                        why="공식 목록(G94·G154)에 이름만 있다. 완수 1회 고정 1개로 둔다")),
])
NOTE_ONLY = OrderedDict([
    ("levels_xp", dict(what="90→105 레벨별 필요 경험치(105→115는 공식이라 가정이 아님)", low="100대도 4,800만", base="90대 4,800만 · 100대 8,271만~8,496만(한 레벨)",
                       high="100대도 8,553만(105→106 공식 값)", unit="점",
                       why="90→105의 공식 표를 찾지 못함. 90대는 지역 전투 3회분(1회 1,600만, P1144), 100대는 공식 105→125 표(P971·P1055·P1114·P1181)가 "
                           "레벨마다 같은 비율(약 0.67%)로 오르는 것을 거꾸로 이은 값", scope="엑셀 「레벨」 표에서 직접 편집")),
    ("supply_gear", dict(what="공식 보급 장비(레벨 달성 보상의 장비 지원품 상자)", low="-", base="쓰지 않음(+0 장비로 시작해 직접 제작·강화)", high="-", unit="규칙",
                         why="공식으로는 90·95·100·105·110·115레벨에 닿을 때마다 그 레벨의 +12 장비를 무료로 준다(P1144·P1181, G49 2025-12-18 기준). "
                             "그대로 쓰면 이 원본의 제작·강화 목표가 레벨 도달과 동시에 끝나 성장 비용과 공급을 견줄 수 없어 뺐다. 실제 게임의 첫 성장 경로가 아니다",
                         scope="엑셀 「별도수령」 표의 start_gear 행")),
    ("seal_use", dict(what="여정의 인장을 쓰는 곳", low="-", base="다음 투자에 모자란 재료가 있을 때 뉴에라 재료 상자 → AP → 계승 원석 차례로 교환", high="-", unit="규칙",
                      why="인장 획득(완수 1회 1개)과 상점 가격·주간 구매 제한은 공식(P1254, 상자 내용물 P1181)이고, 어디에 쓸지는 플레이어 선택이라 규칙을 정했다. "
                          "상점의 봉인된 힘 선택 상자·강화의 룬·강화 쿠폰·인챈트·정령석과 월간 미션의 인장(24개)은 넣지 않아 공급이 공식보다 적다",
                      scope="엑셀 「변환」 표의 seal_ 행(실행 시점·순서)")),
    ("select_use", dict(what="뉴에라 재료 선택 상자에서 고르는 재료", low="-", base="뉴에라의 가죽·광석·옷감 가운데 다음 투자에 모자란 재료", high="-", unit="규칙",
                        why="받는 조건(P1114·P1115·P1181)과 고르는 수량(10개·20개, P1181)은 공식이고, 고를 수 있는 재료 목록은 공지에 없다. "
                            "강화석·오브도 고를 수 있는지 확인하지 못해 뺐다", scope="엑셀 「변환」 표의 select 행")),
    ("left_out", dict(what="공식으로 주지만 이 원본에 넣지 않은 보상", low="-", base="플레이 가이드 미션 · 월간 미션 · 메인 스토리 · 파르홀른 원정단", high="-", unit="규칙",
                      why="가이드 미션(P1181, 단계마다 귀속 골드 200만 P1259)은 조건 대부분이 길드·투쟁의 탑·인챈트·연마처럼 이 원본에 없는 콘텐츠다. "
                          "월간 미션(P1181·P1254)은 월 단위 한도를 계산하지 못한다. 메인 스토리 상자(시즌4 에피소드4~16 귀속 골드 300만씩, P1261)는 "
                          "이야기 진행을 가정 전투 7개로 대신해 뺐고, 유물 상자는 수량·확률이 없다. 그래서 골드와 뉴에라 재료의 공급이 공식보다 적다",
                      scope="실행에 들어가지 않음")),
    ("repeat_xp", dict(what="보상 횟수를 다 쓴 뒤의 반복 전투 경험치", low="-", base="니플헤임·인장·전문기술·전초전은 계속 받음", high="-", unit="규칙",
                       why="반복해서 레벨을 올릴 전투가 하나는 있어야 하루 한도 뒤에도 진행할 수 있다. 니플헤임에 출정 횟수 제한이 있다는 사실은 공식이나(P1048) "
                           "횟수를 찾지 못했다. 붉은 달·레이드·결사대는 공식 한도 뒤에 들어갈 수 없어 경험치도 주지 않는다", scope="엑셀 「지급」 표의 경험치 행(기간 한도)")),
    ("story_gate", dict(what="이야기 전투 입장 조건(레벨·장비 단계)", low="-", base="「조건」 표의 s2·s4·s5·s6·s7", high="-", unit="규칙",
                        why="성장이 다음 구간을 여는 구조를 확인하기 위한 가정", scope="엑셀 「조건」 표에서 직접 편집")),
    ("gear_swap", dict(what="장비 교체 때 강화 단계", low="-", base="승계하지 않음(새 장비 +0)", high="-", unit="규칙",
                       why="공식 승계 규칙 미수집. 교체로 사라지는 성장을 그대로 보이는 쪽을 기준으로 둔다",
                       scope="엑셀 「성장단계」 표의 재료로 쓰는 장비·「성장대상」 표의 강화하는 장비")),
    ("fail_bonus", dict(what="강화 실패 보너스와 확정 강화(+10~+14에서 강화할 때)", low="-", base="대표 무기·방어구가 대상이라고 봄", high="-", unit="규칙",
                        why="연속으로 실패할수록 확률이 오르고 정해진 횟수 뒤에는 반드시 성공하는 것은 공식(G66)이나, 조합 소재가 모두 레어 등급인 장비에만 적용된다. "
                            "이 원본의 대표 장비가 그 조건에 맞는지는 원문으로 확인하지 못했다. 보너스는 퍼센트포인트로 더한다고 읽었다",
                        scope="엑셀 「성장단계」 표의 연속 실패 뒤 성공 확률")),
    ("choice_rule", dict(what="플레이어가 다음 전투를 고르는 방법", low="-",
                         base="투자 순서에서 가장 오래 걸릴 재료를 1분에 가장 많이 줄 것으로 기대되는 전투", high="-", unit="규칙",
                         why="실제 플레이어의 선택 자료가 없어 규칙을 정했다. 확률 보상은 확률만큼, 여러 번 이겨야 받는 일일·주간 미션은 남은 횟수로 나눈 몫만큼, "
                             "상자는 안에 든 재료로 센다. 남은 시간에 채울 수 없는 미션은 세지 않는다. 다음 투자의 재료를 오늘 더 못 모으면 그다음 투자의 재료를 모으고, 그것도 없으면 접속을 마친다",
                         scope="실행 규칙(엑셀에 편집 칸 없음)")),
    ("stop_rule", dict(what="플레이어 행동 목표 단계", low="-", base="교체 전 장비 +5(110 액세서리 +7) · 115 무기·방어구 +7 · 115 액세서리 +10",
                       high="-", unit="규칙", why="무기·방어구 +6부터 실패하면 처음으로 돌아가 교체 전 장비에는 하지 않는다고 봄",
                       scope="엑셀 「성장대상」 표의 행동 목표 단계")),
])


def retext(t):
    """47차 글의 「공식 획득처 미공개」는 틀린 말이었다: 레벨 달성 보상 같은 공식 획득처가 있고, 없는 것은 전투 1회 수량이다."""
    return t.replace("90~115 공식 획득처 미공개", "전투 1회 공식 획득 수량 미확인").replace("공식 획득처 미공개", "전투 1회 공식 획득 수량 미확인")


# 46·47차가 「미공개」로 적은 것은 모은 문서에서 찾지 못했다는 뜻이다. 공개되지 않았다고 단정하지 않는 말로 바꾼다(48차 원본에서만)
NOT_FOUND = [("미션별 배정 미공개", "AP 50 캡슐을 주는 미션 이름은 찾지 못해 매일 받는다고 봄. 뉴에라 재료 선택 상자는 「별도수령」 표의 공식 미션 조건으로 옮김"),
             ("수량·확률 미공개", "목록에 수량·확률 없음"), ("공식 소요 시간 미공개", "공식 소요 시간을 찾지 못함"),
             ("몇 번 하는지는 미공개", "몇 번 하는지는 찾지 못함"), ("보유 공개 자료 없음", "보유량의 공식 자료를 찾지 못함")]


def not_found(rows):
    for r in rows:
        for k, v in r.items():
            if isinstance(v, str):
                for a, b in NOT_FOUND:
                    v = v.replace(a, b)
                r[k] = v


def _round(x, step):
    return max(step, int(round(x / step)) * step)


def derived(B):
    """이야기 전투 보상·제작 비용·액션 비용 가정(한 칸 = 가정 하나). 낮음·높음은 기준의 0.5배·1.5배."""
    out = OrderedDict()
    nm = {s[0]: s[1] for s in B.STORY}
    for sk, _n, minutes, _c, _g, rw in B.STORY:
        for i, (item, q) in enumerate(rw, 1):
            if item == XP:
                out[f"{sk}_r{i}"] = dict(what=f"{nm[sk]} 첫 성공 {item}", low=OF.XP_STORY_OLD, base=q, high=FIELD_XP, unit="점",
                                         why="신규 이야기 전투. 메인 스토리 한 편의 공식 완료 경험치(885만, P1114)와 같게 둠. 낮음 = 바꾸기 전 공식 값, 높음 = 지역 전투 1회")
                continue
            st = 1 if q < 100 else 50 if q < 10000 else 10000
            out[f"{sk}_r{i}"] = dict(what=f"{nm[sk]} 첫 성공 {item}", low=_round(q * 0.5, st), base=q, high=_round(q * 1.5, st),
                                     unit="개", why="신규 이야기 전투의 첫 성공 보상. 다음 투자를 시작할 재료 일부만 준다")
    for ck, mk, use, lv, _s, mats in B.CRAFT:
        for i, (item, q) in enumerate(() if ck in OF.RECIPE else mats, 1):
            st = 10000 if q >= 10000 else 1
            out[f"{ck}_c{i}"] = dict(what=f"{B.GEAR[mk]['name']} 제작 {item}", low=_round(q * 0.5, st), base=q, high=_round(q * 1.5, st),
                                     unit="개", why=f"제작·조합 재료의 공식 수량을 찾지 못함. {lv}레벨 장비 +4~+7 강화 비용 합과 비슷한 규모로 둔 가정")
    for st, q, _c in B.ACTION:
        out[f"action_c{st}"] = dict(what=f"주력 액션 강화 {st}랭크 AP", low=_round(q * 0.5, 50), base=q, high=_round(q * 1.5, 50), unit="AP",
                                    why="공식 랭크 비용 미수집. 액세서리 강화·인챈트 복원과 AP를 나눠 쓰는 성장 축을 넣기 위한 가정")
    return out


# 47차 가정 가운데 공식 값을 찾은 것: 가정 표에서 빼고 공식 값으로 쓴다(가정 키 → 값)
NOW_OFFICIAL = {"clear_per_day_raid": OF.RAID_PER_DAY, "clear_per_week_squad": OF.SQUAD_PER_WEEK, "newera_select_qty": min(OF.SELECT_BOX),
                "gear_soul_fail": "단계 유지"}
# 공식 전리품 목록에 없는 공급. 90~110레벨 강화 재료의 공식 획득처를 찾지 못해, 실행할 수 있게 붙인 기획 가정임을 그대로 적는다
NO_RATE = ("110레벨 전 강화 재료를 얼마나 주는지 확인되는 공식 획득처를 찾지 못해 공급처로 정한 기획 가정(파르홀른 유물 상자 P971·P1087과 "
           "스페셜 던전 P1265는 품목 이름만 있고 수량·확률이 없다).")
NO_LOOT_SQUAD = "공식 결사대 보상 상자 목록(G91)에는 이 품목이 없다. " + NO_RATE
NO_LOOT_FIELD = "공식 니플헤임 전리품 목록(P1114)에는 이 품목이 없다. " + NO_RATE
# 47차 가정 가운데 범위나 근거 글이 달라진 것
RETEXT = {
    "clear_per_day_field": dict(what="니플헤임 전투의 하루 완수 보상 횟수", why="출정 횟수 제한이 있다는 사실은 공식(P1048)이나 횟수를 찾지 못했다. 붉은 달은 공식 하루 1회(P1181)라 여기서 뺐다"),
    "stone100_squad": dict(why=NO_LOOT_SQUAD + " 수량은 90레벨 장비 +8~+9 강화 1회 비용(5개, G68) 규모"),
    "stone100_field": dict(why=NO_LOOT_FIELD + " 수량은 90레벨 장비 +0→+1 강화 1회 비용(2개, G68) 규모"),
    "elixir_field": dict(why=NO_LOOT_FIELD + " 붉은 달의 기운은 「고급 강화의 비약」을 확률로 준다는 공지만 있다(P1055, 확률·수량 없음 → 「전리품」 표의 빈칸). "
                                             "수량은 110레벨 이하 장비 +0→+1의 공식 비용(1개, G68)"),
    "elixir_basic_raid110": dict(why="전투 1회 공식 획득 수량 미확인. 110레벨 장비 +2→+3 강화 1회 비용(2개, G68) 규모"),
    "elixir_basic_raid115": dict(why="전투 1회 공식 획득 수량 미확인. 110레벨 장비 +4→+5 강화 1회 비용(3개, G68) 규모. 115레벨 장비는 고급 강화의 비약을 쓰므로(P1055) 이 품목은 110레벨 이하 장비에만 쓰인다"),
}


@contextlib.contextmanager
def assumptions48(B):
    """47차 생성기의 가정 표를 48차 표로 잠시 바꿔 쓴다(47차 모듈은 그대로 돌려놓는다)."""
    keep = E47.ASSUMPTIONS, E47.A
    merged = OrderedDict((k, dict(v, **RETEXT.get(k, {}))) for k, v in keep[0].items() if k != "roadmap_days" and k not in NOW_OFFICIAL and k not in B.DROP)
    for v in merged.values():
        v["why"] = retext(v["why"])
    merged.update((k, dict(v)) for k, v in B.NEW.items() if k not in B.DROP)
    merged.update(derived(B))
    merged.update((k, dict(v)) for k, v in B.NOTE_ONLY.items())
    E47.ASSUMPTIONS = merged
    E47.A = dict({k: v["base"] for k, v in {**keep[0], **B.NEW, **merged}.items()}, **NOW_OFFICIAL)
    try:
        yield merged
    finally:
        E47.ASSUMPTIONS, E47.A = keep


def combat_base(B):
    c = E47.combat_base()
    c["source"] = {"pack": B.KEY, "version": "48.1.0"}
    c["slots"] = {"weapon": {"name": "무기"}, "armor": {"name": "방어구"}, "accessory": {"name": "액세서리"}}
    c["provenance"]["unsupported"] = ["전투 미모델(콘텐츠 성공률 1 고정). 장비·액션 성장은 다음 전투의 입장 조건으로만 진행에 쓰인다",
                                      "인챈트 실패 미모델(복원은 조건으로만 켠다)",
                                      "90레벨 이전 구간 미구현(공식 자료는 일부 있음: docs/48-first-cycle/README.md)"]
    if hasattr(B, "combat_extra"):       # 파생 원본이 부위·능력치를 더한다(48·50차 원본에는 없다)
        B.combat_extra(c)
    return c


# 비교안: 원인 후보에서 골라 조건마다 숫자 하나만 바꾼다. 두 값 모두 공식 자료에서 찾지 못한 기획 가정(s3_r3, craft_a105_c3)이다.
# 48차 첫 판의 진단(105레벨 무기를 늦추는 것은 뉴에라의 광석이고, 같은 광석을 105레벨 방어구 제작이 먼저 쓴다)에서 정했다.
# 49차에 공식 값을 넣은 뒤에도 막히는 재료와 먼저 쓰는 곳이 같다: 105레벨이 될 때 광석이 무기 비용에 못 미쳐 방어구를 먼저 만들고,
# 무기는 여정의 인장 상점의 재료 상자를 살 수 있을 때까지 기다린다. 새 결과를 보고 안을 다시 고르지 않고 그대로 둔다.
COMPARE = [
    ("F01", "광석 지급만 변경: 이야기 전투 3의 뉴에라의 광석 5 → 10",
     "핵심 재료 지급 한 곳만 바꾼다. 105레벨 무기 제작 직전 구간의 첫 성공 보상. 성장 비용·행동·한도는 그대로",
     [("지급 수량", "R/s3/3", "뉴에라의 광석", None, "10")]),
    ("F02", "경쟁 비용만 변경: 105레벨 방어구 제작의 뉴에라의 광석 10 → 5",
     "105레벨 무기와 같은 광석을 쓰는 방어구 제작 비용 한 곳만 바꾼다. 지급·다른 비용·행동은 그대로",
     [("단계 비용", "craft_a105_t", "뉴에라의 광석", 1, "5")]),
]


class First(E47.Builder):
    """47차 경제(콘텐츠·지급·비용·변환)를 그대로 만들고, 첫 회차 연속 진행에 빈 곳만 더한다.

    아래 표는 원본의 내용이다. 같은 규칙으로 다른 경로의 원본을 만들 때는 이 표만 바꾼다(tools/heroes50)."""

    TITLE, OUT, COMBAT, STAMP, KEY, VERSION = TITLE, OUT, COMBAT, STAMP, "heroes_kr_first_48", "48.2"
    CHAPTERS, STORY, EVENTS, UNLOCK, STAGE_OF = CHAPTERS, STORY, EVENTS, UNLOCK, STAGE_OF
    GEAR, CRAFT, LOOT, STEEL, ACTION, ORDER, STOPS = GEAR, CRAFT, LOOT, STEEL, ACTION, ORDER, STOPS
    CRITERIA, NEW, NOTE_ONLY, COMPARE, SET = CRITERIA, NEW, NOTE_ONLY, COMPARE, "첫 회차 48"
    START = ("시작 장비 3개(무료 보급)", "가정 supply_gear: 직접 제작·강화하는 경로를 보려고 +0 장비로 시작한다. 공식 90레벨 장비 지원품 상자(P1144)는 "
             "+12 장비를 준다(G49). 직접 투자로 세지 않는다")
    SUPPLY = {}                       # 레벨 → 그 레벨 달성 보상으로 받는 장비 키(48차는 받지 않는다)
    DROP = ()                         # 쓸 곳이 없어 넣지 않는 가정 공급(가정 키)
    TIMING = ("immediate", "결제할 수 있으면 투자 순서대로 바로 투자. 행동 목표 단계까지만")
    OUTPOST = True                    # 48차가 새로 만든 공급처(뉴에라 전초전)와 결사대의 뉴에라의 강화석을 넣는다
    DAYS, OBS = 45, (480, 840, 1200, 1680, 2160, 5400)      # 관측 일수, 관측 시각(분)
    PLAN_NOTE = "47차 공식 자료·가정 + 48차 신규 구간 가정"
    REASON = ("49차 정정: 공식 입장 레벨·완수 한도·경험치·레벨 달성 보상·기간 미션·여정의 인장·액세서리 제작 재료 반영. "
              "50차 정정: 115레벨 장비 강화의 고급 강화의 비약·+9 이상 실패(단계 유지)·연속 실패 보너스·주간 레이드 보상 시점")
    NOTICE = ("「첫 회차 가설」: 마비노기 영웅전 KR 공개 자료(기준일 2026-12-24)로 90레벨부터 115레벨 첫 주력 장비 완성까지를 "
              "한 회차로 놓았다. 실제 상용 게임의 회차 정의가 아니다. 공식으로 무료 지급하는 +12 보급 장비는 쓰지 않고 직접 제작·강화하는 경우다. "
              "공식 값과 기획 가정을 행마다 구분한다. 전투 미모델(재생 모드)")

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.dropped = set()

    def cond(self, owner, key, field, conds, start=1):
        for i, (t, ref, val) in enumerate(conds, start):
            row = {"owner": owner, "owner_key": key, "field": field, "seq": i, "type": t}
            if ref is not None:
                row["ref"] = ref
            if val is not None:
                row["value"] = val
            self.T["conditions"].append(row)

    def link(self, key, *a, **kw):
        if key in self.DROP:
            if a[0] == "지급 수량":
                self.dropped.add(a[1])                   # 쓸 곳이 없는 가정 공급: 지급 줄도 넣지 않는다
        elif key not in NOW_OFFICIAL:                    # 공식 값이 된 한도는 「가정값」으로 바꾸는 칸이 아니다
            super().link(key, *a, **kw)

    def official_limits(self):
        """47차가 가정으로 둔 완수 한도를 공식 값으로 고친다(붉은 달·레이드·결사대)."""
        T = self.T
        raid = {c["key"]: next(d for n, d in OF.RAID_LIMIT.items() if c["name"].startswith(n)) for c in T["contents"] if c["key"].startswith("raid")}
        for r in T["rewards"]:
            s, b = r["source_key"], retext(r["basis"] or "")
            if s == "redmoon":
                r["rule_extra"] = dict(r["rule_extra"], limit={"count": OF.REDMOON_PER_DAY, "period": "day"})
                b = b.replace("가정 clear_per_day_field", f"공식 하루 {OF.REDMOON_PER_DAY}회 {OF.REDMOON_DOC}")
            b = b.replace("가정 clear_per_day_raid", f"공식 하루 {OF.RAID_PER_DAY}회 {raid.get(s)}")
            for head, doc in (("squad_", "결사대 보상 상자 목록(G91)"), ("niflheim", "니플헤임 전리품 목록(P1114)")):
                if s.startswith(head):
                    b = b.replace("전투 1회 공식 획득 수량 미확인", f"공식 {doc}에 없는 품목")
            r["basis"] = b.replace("가정 clear_per_week_squad", f"공식 주 {OF.SQUAD_PER_WEEK}회 {OF.SQUAD_DOC}")
        for c in T["contents"]:
            x = c["reward_role"]
            if c["key"] in raid:
                x = x.replace("분·완수 횟수 가정", f"분 가정 · 하루 1회 성공 제한 공식 {raid[c['key']]}")
            elif c["key"].startswith("squad_"):
                x = x.replace("분·주간 완수 횟수 가정", f"분 가정 · 주간 출정 2회 공식 {OF.SQUAD_DOC}")
            elif c["key"] == "redmoon":
                x = x.replace("분·횟수 가정", f"분 가정 · 하루 1회 공식 {OF.REDMOON_DOC}") + f" · 입장 110레벨 공식 {OF.ENTRY['redmoon'][1]}"
            elif c["key"] in ("tower5", "tower20"):
                x += f" · 입장 100레벨 공식 {OF.ENTRY['tower5'][1]}"
            c["reward_role"] = x
        self.links = [x for x in self.links if not (x["assume"] == "clear_per_day_field" and x["target"].startswith("R/redmoon/"))]

    def official_xp(self, src, xp, doc, limit):
        self.reward(f"R/{src}/xp", src, "success", XP, xp, f"공식 {doc} · 완수 한도 뒤에는 들어갈 수 없어 경험치도 없다", extra={"limit": limit})

    def missions(self):
        """기간 미션(공식): 정해진 전투를 정해진 횟수만큼 이긴 자리에서 받는다. 부여 기준(전날·지난주 이력)도 공식 그대로."""
        T = self.T
        keys = [c["key"] for c in T["contents"]]

        def of(head):
            return [k for k in keys if k.startswith(head)] if head else []
        for key, nm, per, head, count, had, had_not, item, q, doc in OF.MISSION:
            mission = {"contents": of(head), "count": count}
            prev = {k: of(h) for k, h in (("any", had), ("none", had_not)) if h}
            if prev:
                mission["prev"] = prev
            T["claims"].append({"key": key, "order": len(T["claims"]) + 1, "name": nm, "limit": "period", "site_region": "kr", "earn_on": of(head),
                                "extra": {"period": per, "mission": mission, "basis": f"공식 {doc}. 이긴 자리에서 바로 받는다고 봄"}})
            T["rewards"].append({"rule": key, "order": len(T["rewards"]) + 1, "source": "claim", "source_key": key, "event": "claim", "item": self.it(item),
                                 "qty": q, "classify": "support", "basis": f"공식 {doc}"})
        key, nm, count, doc = OF.WEEK_RAID
        off = {c["owner_key"] for c in T["conditions"] if c["owner"] == "contents" and c.get("seq") == 9999}      # 꺼 둔 콘텐츠
        T["claims"].append({"key": key, "order": len(T["claims"]) + 1, "name": nm, "limit": "period", "site_region": "kr",
                            "earn_on": [c["key"] for c in T["contents"] if c["kind"] != "story" and c["key"] not in off],
                            "extra": {"period": "week", "mission": {"contents": of(OF.ORNA), "count": count, "of": "prev"},
                                      "basis": f"공식 {doc}. 미션이 초기화된 다음 주에 첫 전투를 마치면 고른다고 봄"}})
        T["rewards"].append({"rule": key, "order": len(T["rewards"]) + 1, "source": "claim", "source_key": key, "event": "claim",
                             "item": self.week_box[0], "qty": self.week_box[1], "classify": "support", "basis": f"공식 {doc}"})

    def level_gifts(self):
        """레벨 달성 보상(공식). 장비 지원품 상자는 가정 supply_gear에 따라 넣지 않는다."""
        T = self.T
        xp = self.it(XP)
        self.missions()
        need = {}                                        # 콘텐츠 → 입장 레벨
        for c in T["conditions"]:
            if c["owner"] == "contents" and c["type"] == "level":
                need[c["owner_key"]] = c["value"]
        fights = sorted({r["source_key"] for r in T["rewards"] if r["source"] == "content" and r["item"] == xp})

        def gift(lv, name, basis):
            """레벨에 닿게 한 전투(그 레벨 전에 들어갈 수 있고 경험치를 주는 전투)를 이긴 자리에서 바로 받는다."""
            k = f"lv{lv}_gift"
            gear = self.SUPPLY.get(lv)
            extra = {"gear": gear[0], "basis": f"{basis} · {gear[1]}"} if gear else {"basis": basis}
            T["claims"].append({"key": k, "order": len(T["claims"]) + 1, "name": name, "limit": "account_once", "site_region": "kr",
                                "earn_on": [f for f in fights if need.get(f, LEVEL_BASE) < lv], "extra": extra})
            self.cond("claims", k, "requires", [("level", None, lv)])
            return k

        def line(k, item, q, basis):
            T["rewards"].append({"rule": k, "order": len(T["rewards"]) + 1, "source": "claim", "source_key": k, "event": "claim", "item": self.it(item), "qty": q,
                                 "classify": "support", "basis": basis})
        def gold(lv, k):
            if lv in OF.LEVEL_GOLD_AT:
                line(k, "골드", OF.LEVEL_GOLD, f"공식 {OF.LEVEL_GOLD_DOC} 「{lv}레벨 달성 2,000,000 캐릭터 귀속 골드」")

        def box105():
            k = gift(105, "105레벨 달성 보상(골드 공식 · 뉴에라 재료 상자 내용물 가정)",
                     f"상자 1개 지급은 공식 {OF.BOX105_DOC}, 내용물은 가정 box105_qty. 골드는 공식 {OF.LEVEL_GOLD_DOC}. "
                                                         "자르딘 강철(110레벨) 20개는 이 원본에 쓰는 곳이 없어 뺐다")
            for item in OF.SHOP_BOX_ITEMS:
                line(k, item, E47.A["box105_qty"], f"상자 1개 공식 {OF.BOX105_DOC} · 품목마다 수량은 가정 box105_qty")
                self.link("box105_qty", "지급 수량", k, self.it(item))
            gold(105, k)
        for lv, doc, rows in OF.LEVEL_GIFT:
            if lv == 110:
                box105()                                  # 레벨 차례대로 둔다
            k = gift(lv, f"{lv}레벨 달성 보상(공식)", f"공식 {doc} 레벨 달성 보상 가운데 이 원본이 쓰는 품목"
                     + ("" if self.SUPPLY else ". 장비 지원품 상자(+12 장비)는 가정 supply_gear에 따라 뺐다"))
            for item, q, raw in rows:
                line(k, item, q, f"공식 {doc} 「{raw}」")
            gold(lv, k)

    def add_reward(self, rule, src, event, item, key, basis, extra=None, limit_key=None):
        self.reward(rule, src, event, item, E47.A[key], basis, extra=extra)
        self.link(key, "지급 수량", rule, self.it(item))
        if limit_key:
            self.limited(limit_key, rule)

    # ---- 콘텐츠
    def build_first_contents(self):
        T, A = self.T, E47.A
        box = self.used.pop(OLD_BOX)                     # 47차의 「일일·주간 미션을 받으면 상자 1개」는 공식 미션 조건(OF.MISSION)으로 바꾼다
        T["rewards"] = [r for r in T["rewards"] if r["item"] != box]
        T["contents"] = [c for c in T["contents"] if c["key"] != "weekly_mission"]
        self.links = [x for x in self.links if x["target"] != "weekly_mission"]
        self.it(XP, basis="캐릭터 경험치. 105→115 필요량과 붉은 달·결사대 1회 획득량은 공식, 나머지는 가정(가정값 표)")
        self.official_limits()
        for sk, nm, minutes, ch, gate, rw in self.STORY:
            T["contents"].append({"key": sk, "order": len(T["contents"]) + 1, "name": f"{nm}(가정)", "kind": "story",
                                  "region": "kr", "act": next(c[1] for c in self.CHAPTERS if c[0] == ch), "stage": ch,
                                  "success_min": minutes, "fail_min": minutes, "profile": "replay", "cycle_reset": False,
                                  "purpose": "다음 구간을 여는 진행 전투(1회)",
                                  "reward_role": "[assumed] 48차 신규 콘텐츠. 이름·소요 분·입장 조건·보상 모두 기획 가정"})
            self.cond("contents", sk, "unlock", gate)
            for i, (item, _q) in enumerate(rw, 1):
                self.add_reward(f"R/{sk}/{i}", sk, "first_success", item, f"{sk}_r{i}", f"가정 {sk}_r{i}: 첫 성공 1회 보상")
        if self.OUTPOST:
            self.content("outpost", "뉴에라 전초전(가정)", "field", "min_outpost", "assumed",
                         "48차 신규 공급처. 이름·분·횟수·보상 모두 기획 가정", "뉴에라의 강화석을 매일 얻는 짧은 전투")
            self.cond("contents", "outpost", "unlock", [("level", None, 100)])
            self.add_reward("R/outpost/stone", "outpost", "success", "뉴에라의 강화석", "newera_outpost",
                            "가정 newera_outpost: 110레벨 전 구간의 공식 획득 수량 미확인 · 하루 횟수는 가정 clear_per_day_outpost",
                            {"limit": {"count": A["clear_per_day_outpost"], "period": "day"}}, "clear_per_day_outpost")
        for ck, conds in self.UNLOCK.items():
            self.cond("contents", ck, "unlock", conds)
        for c in T["contents"]:
            c["stage"] = self.STAGE_OF.get(c["key"], c.get("stage"))
            if c["stage"]:
                c["act"] = next(x[1] for x in self.CHAPTERS if x[0] == c["stage"])
        lim = {"day": {"limit": {"count": A["clear_per_day_raid"], "period": "day"}},
               "week": {"limit": {"count": A["clear_per_week_squad"], "period": "week"}}}
        # 경험치: 공식 완수 한도가 있는 전투(붉은 달·결사대·레이드)는 한도까지만, 나머지는 이길 때마다(가정 repeat_xp)
        self.official_xp("redmoon", *OF.XP["redmoon"], {"count": OF.REDMOON_PER_DAY, "period": "day"})
        for i in range(1, 5):
            self.official_xp(f"squad_{i}", *OF.XP["squad"], lim["week"]["limit"])
        for s in self.STEEL:
            self.add_reward(f"R/{s}/xp", s, "success", XP, "xp_raid", "가정 xp_raid: 공식 값 미확인 · 하루 1회 성공 제한은 공식", lim["day"])
        for key, srcs in (("xp_niflheim", ["niflheim"]), ("xp_short", ["seal_battle", "prof_ore"]), ("xp_outpost", ["outpost"] if self.OUTPOST else [])):
            for s in srcs:
                self.add_reward(f"R/{s}/xp", s, "success", XP, key, f"가정 {key}: 공식 값 미확인. 재화 완수 한도와 무관하게 지급(가정 repeat_xp)")
        self.it(OF.SEAL)
        for s in ["redmoon"] + self.STEEL:            # 여정의 인장(공식): 완수마다 1개. 완수 한도는 전투마다 하루 1회(공식)
            self.reward(f"R/{s}/seal", s, "success", OF.SEAL, OF.SEAL_QTY, f"공식 {OF.SEAL_DOC} 완수마다 1개", extra=lim["day"])
        for s in ("squad_3", "squad_4") if self.OUTPOST else ():
            self.add_reward(f"R/{s}/newera", s, "success", "뉴에라의 강화석", "newera_squad",
                            "가정 newera_squad: 공식 결사대 보상 상자 목록(G91)에 없는 품목 · 주 2회 공식 P1001", lim["week"])
        for s in self.STEEL:
            self.add_reward(f"R/{s}/steel", s, "success", "자르딘 강철", "loot_steel",
                            "공식 전리품 목록(G94·G154)에 이름만 있음 · 수량은 가정 loot_steel · 확률을 지어내지 않고 고정", lim["day"])
        for item in dict.fromkeys(x for _s, x in self.LOOT):
            self.it(item, basis="공식 전리품 목록 G94(계승석 조각)·G154(계승 원석, 봉인된 힘)")
        for s, item in self.LOOT:
            self.add_reward(f"R/{s}/{hashlib.sha1(item.encode()).hexdigest()[:6]}", s, "success", item, "loot_craft",
                            "공식 전리품 목록(G94·G154)에 이름만 있음 · 수량은 가정 loot_craft · 확률을 지어내지 않고 고정", lim["day"])

    def build_conversions(self, week_token):
        super().build_conversions(week_token)
        self.used.pop(OLD_BOX)
        # 47차는 오르나 완수를 품목으로 세어 여러 주에 걸쳐 모으고 그 자리에서 바꿨다. 공식은 한 주의 실적을 다음 주에 받는다(OF.WEEK_RAID)
        T = self.T
        out = next(x for x in T["conv_lines"] if x["conv"] == "orna_weekly" and x["side"] == "out")
        self.week_box = out["item"], out["qty"]
        T["conversions"] = [c for c in T["conversions"] if c["key"] != "orna_weekly"]
        T["conv_lines"] = [x for x in T["conv_lines"] if x["conv"] != "orna_weekly"]
        T["rewards"] = [x for x in T["rewards"] if x["item"] != week_token]
        self.used = OrderedDict((k, v) for k, v in self.used.items() if v != week_token)
        old = [c["key"] for c in self.T["conversions"] if c["key"].startswith("newera_select_")]
        for t, f in (("conversions", "key"), ("conv_lines", "conv")):
            self.T[t] = [r for r in self.T[t] if r[f] not in old]
        for q, box in OF.SELECT_BOX.items():
            self.it(box, basis=f"공식 기간 미션 보상 「뉴에라 재료 선택 상자」, 상자 하나에서 {q}개 선택(P1181)")
            for nm, tag in (("뉴에라의 가죽", "leather"), ("뉴에라의 광석", "ore"), ("뉴에라의 옷감", "cloth")):
                self.conv(f"select{q}_{tag}", f"뉴에라 재료 선택 상자 → {nm} {q}개", "open", "need", [(box, 1)], [(nm, q)],
                          basis=f"공식 P1181 상자 하나에서 {q}개 · 고를 수 있는 재료와 고르는 차례는 가정 select_use")
        for key, nm, price, outs, cap in OF.SEAL_SHOP:
            self.conv(key, f"여정의 인장 상점: {nm}", "exchange", "need", [(OF.SEAL, price)], outs, limit=(cap, "week"),
                      basis=f"공식 {OF.SEAL_DOC} 인장 {price}개, 주 {cap}회" + (f" · 내용물 공식 {OF.SHOP_BOX_DOC}" if key == "seal_box" else "")
                      + " · 교환 시점·차례는 가정 seal_use")

    def official_enhance(self):
        """무기·방어구 강화: 115레벨 비약(고급), +9 이상 실패(단계 유지), 연속 실패 보너스를 공식 값으로 고친다."""
        T = self.T
        low, high = self.it(OF.ELIXIR), self.it(OF.ELIXIR_HIGH)
        gear = {f"{f}{lv}_t": lv for f in ("weapon", "armor") for lv in E47.GEAR_LEVELS}
        for c in T["costs"]:
            if gear.get(c["growth"], 0) >= 115 and c["item"] == low:
                c["item"] = high
        for r in T["growth_stages"]:
            if r["target"] not in gear:
                continue
            if gear[r["target"]] >= 115:
                r["note"] += f" · 비약은 고급 강화의 비약({OF.ELIXIR_DOC})"
            if OF.SOUL in (r["note"] or ""):
                r.update(fail="keep" if r["rate"] is not None else None, status="official",
                         note=r["note"].replace(" → 가정 gear_soul_fail", f"(단계 유지, {OF.SOUL_DOC})"))
            if r["stage"] in OF.FAIL_BONUS:
                r["after_fail"] = [x if x == 1 else round(r["rate"] + x, 4) for x in OF.FAIL_BONUS[r["stage"]]]
                r["note"] += f" · 연속 실패 보너스 {OF.FAIL_BONUS_DOC}, 대상 여부는 가정 fail_bonus"

    def build_loot(self):
        super().build_loot()
        for key, item, doc in OF.LOOT_MORE:
            self.T["loot"].append({"content": key, "group": "강화 재료", "item": self.it(item), "item_name": item, "qty": None, "chance": None,
                                   "limit_count": None, "limit_period": None, "basis": f"공식 {doc} 「각 확률에 따라 획득」 목록(수량·확률 미공개)"})
        for r in self.T["loot"]:
            for head, (tail, doc) in PIECE_OF.items():
                if r["content"].startswith(head) and r["item_name"] in PIECE:
                    r["item_name"] = f"{r['item_name']} {tail}"
                    r["item"] = self.it(r["item_name"], basis=f"공식 전리품 목록 {doc}")
            if r["content"] == "raid115_4" and r["item_name"] == "브레스의 달빛":
                r["item_name"] = "브레스의 달빛 봉인된 힘"
                r["item"] = self.it(r["item_name"], basis="공식 전리품 목록 G154")
        paid = {(r["source_key"], r["item"]) for r in self.T["rewards"]}
        self.T["loot"] = [r for r in self.T["loot"] if (r["content"], r["item"]) not in paid]     # 이미 지급 줄이 있는 품목은 빈칸으로 두지 않는다

    # ---- 성장: 47차 공식 강화 + 제작(교체) + 액션
    def build_first_growth(self):
        T = self.T
        self.official_enhance()
        T["gear"] = [{"key": k, "order": i, "name": g["name"], "slot": g["slot"], "ilvl": g["ilvl"], "tier": g["tier"]}
                     for i, (k, g) in enumerate(self.GEAR.items(), 1)]
        T["claims"] = [{"key": "start_gear", "order": 1, "name": self.START[0], "limit": "account_once",
                        "extra": {"gear": ["w90", "a90", "c90"], "basis": self.START[1]}}]
        self.level_gifts()
        order = {k: i for i, k in enumerate(self.ORDER, 1)}
        for s in T["growth_systems"]:
            s["enabled"] = s["key"] in order
            s["inv_order"] = order.get(s["key"], 100 + s["order"])
        gear_of = {"weapon": "w", "armor": "a", "acc": "c"}
        for t in T["growth_targets"]:
            t["unit"] = "단계"
            for f, g in gear_of.items():
                lv = t["key"][len(f):-2]
                if t["key"].startswith(f) and lv.isdigit() and f"{g}{lv}" in self.GEAR:
                    t["gear"] = f"{g}{lv}"
                    t["stop"] = self.STOPS.get(t["key"])
                    t["swap"] = "상위 장비를 만들 때 재료로 쓰면 이 강화 단계도 사라진다(승계 없음, 가정)"

        def system(key, nm, cls, desc):
            T["growth_systems"].append({"key": key, "order": len(T["growth_systems"]) + 1, "name": nm, "cls": cls,
                                        "scope": "character", "enabled": True, "inv_order": order[key], "carry": "keep",
                                        "effects_on": False, "desc": desc})
        system("action", "주력 액션 강화(가정)", "skill", "48차 가정. AP를 액세서리 강화와 나눠 쓰는 성장 축. 전투 미모델이라 효과는 랭크로만 본다")
        T["growth_targets"].append({"key": "action_t", "order": len(T["growth_targets"]) + 1, "system": "action",
                                    "name": "주력 액션", "slot": "주력 액션", "start": 0, "max": len(self.ACTION), "equip": "상시 적용",
                                    "swap": "장비를 바꿔도 유지", "unit": "랭크"})
        for st, q, gate in self.ACTION:
            T["growth_stages"].append({"target": "action_t", "stage": st, "order": st, "label": f"{st}랭크", "minutes": 0,
                                       "status": "assumed", "note": f"가정 action_c{st}", "apply": "배운 즉시 적용"})
            T["costs"].append({"growth": "action_t", "stage": st, "order": 100 * st, "item": self.it("AP"), "qty": q})
            self.link(f"action_c{st}", "단계 비용", "action_t", self.it("AP"), stage=st)
            self.cond("growth_stages", f"action_t@{st}", "requires", [gate])
        for ck, mk, use, lv, story, mats in self.CRAFT:
            g, old = self.GEAR[mk], self.GEAR[use]["name"] if use else None
            made, doc, _m = OF.RECIPE.get(ck) or (None, None, None)
            swap = f"{old}를 재료로 써서 교체" if use else "공식 재료표에 장비가 없어 이전 액세서리를 재료로 쓰지 않는다"
            system(ck, f"{g['name']} 제작", "other", f"공식 {made} 제작 재료({doc}). {swap}{'하는 것은 가정' if use else ''}" if made else f"48차 가정. {swap}한다")
            T["growth_targets"].append({"key": f"{ck}_t", "order": len(T["growth_targets"]) + 1, "system": ck,
                                        "name": f"{g['name']}", "slot": g["slot"], "start": 0, "max": 1, "equip": "만들면 바로 장착",
                                        "swap": f"{old}와 그 강화 단계가 사라진다(가정)" if use else "이전 액세서리는 그대로 남는다", "unit": "보유"})
            T["growth_stages"].append({"target": f"{ck}_t", "stage": 1, "order": 1, "label": "제작", "minutes": 0,
                                       "status": "official" if made else "assumed", "makes_gear": mk, "consumes_gear": use,
                                       "note": f"공식 {doc} {made}" if made else f"가정 {ck}_c1~c{len(mats)}",
                                       "apply": "제작 즉시 장착"})
            for i, (item, q) in enumerate(mats, 1):
                T["costs"].append({"growth": f"{ck}_t", "stage": 1, "order": 100 + i, "item": self.it(item), "qty": q})
                if not made:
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
        for i, (ch, act, an, nm, lv, plan, a, b, acts, intent, basis) in enumerate(self.CHAPTERS, 1):
            T["roadmap"].append({"key": ch, "order": i, "cycle": 1, "level": lv, "name": nm, "act": act, "region": "kr",
                                 "minutes": plan, "act_name": an, "enter": self.EVENTS[i - 2][0] if i > 1 else None, "exit": self.EVENTS[i - 1][0],
                                 "plan_end": plan, "win_from": a, "win_to": b, "activities": acts, "intent": intent,
                                 "plan_basis": f"기획 입력(가정): {basis}", "choice": "실험 조건으로 비교",
                                 "observe": "목표 시각의 성장 수준과 실제 챕터 종료 시각"})
        for i, (k, nm, conds) in enumerate(self.EVENTS, 1):
            T["milestones"].append({"key": k, "order": i, "name": nm, "region": "kr"})
            self.cond("milestones", k, "when", ([("milestone", self.EVENTS[i - 2][0], None)] if i > 1 else []) + conds)
        self.cond("campaign", "campaign", "complete_when", [("milestone", self.EVENTS[-1][0], None)])
        plan = {c[0]: c[5] for c in self.CHAPTERS}
        for i, (k, ch, nm, axis, m, v, need, bundle, basis) in enumerate(self.CRITERIA, 1):
            T["goals"].append({"key": k, "order": i, "stage": ch, "label": k, "name": nm, "scope": "character", "actor": "mercenary",
                               "axis": axis, "need": "required" if need else "optional", "population": "all", "target_kind": "conditions",
                               "target_rate": RATE if need else None, "deadline_unit": "play_minutes", "deadline": plan[ch], "min": v,
                               "purpose": "평가 기준(플레이어 행동에 쓰지 않음)", "measure": m, "op": "ge",
                               "unit": "보유" if m.startswith("craft") else {"action_t": "랭크", "level": "레벨"}.get(m, "단계"), "bundle": bundle,
                               "p90_max": plan[ch] + P90_ADD if need else None, "p95_max": plan[ch] + P95_ADD if need else None,
                               "basis": f"기획 입력: {basis}"})
        T["play_goals"] = []         # 플레이어 행동 목표는 이야기 진행·투자 순서·행동 목표 단계로만 정한다(평가 기준을 복사하지 않음)
        T["obs_times"] = [{"minutes": m, "label": f"{m // 120}일(120분 기준)"} for m in self.OBS]
        T["invest_policies"] = [{"key": "existing", "order": 1, "name": "열린 성장을 순서대로 투자" if self.SUPPLY else "열린 성장을 순서대로 바로 투자",
                                 "farming": "include_new", "timing": self.TIMING[0], "desc": self.TIMING[1]}]

    def build_items(self):
        super().build_items()
        xp = self.it(XP)
        for r in self.T["items"]:
            if r["key"] == xp:
                r.update(cls="progress", unit="점", origin=None, role="레벨 진행용 누적 경험치", spendable=False)

    def build_assumptions(self):
        super().build_assumptions()
        for r in self.T["assumptions"]:
            n = self.NOTE_ONLY.get(r["key"])
            if n:
                r["scope"], r["editable"] = n["scope"], False

    def build_experiments(self):
        T = self.T
        conds = [("F00", "기준안", "현재 지급표와 성장 비용 그대로", [])]
        conds += [(k, nm, desc, [(var, tgt, self.it(item) if item else None, st, val) for var, tgt, item, st, val in vs])
                  for k, nm, desc, vs in self.COMPARE]
        for i, (k, nm, desc, vs) in enumerate(conds, 1):
            T["experiments"].append({"key": k, "order": i, "set": self.SET, "name": nm, "desc": desc, "growth": "source"})
            for j, (var, tgt, item, st, val) in enumerate(vs, 1):
                T["exp_vars"].append({"exp": k, "seq": j, "var": var, "target": tgt, "item": item, "stage": st, "value": val})

    def build_info(self, combat):
        super().build_info(combat)
        T = self.T
        new = {"title": self.TITLE, "version": self.VERSION, "combat_base": "packs/workbook/" + self.COMBAT.name, "parent_version": "47.0",
               "reason": self.REASON, "policy_id": self.KEY, "notice": self.NOTICE}
        for r in T["info"]:
            r["value"] = new.get(r["field"], r["value"])
        for r in T["settings"]:
            v = r["value"]
            if r["field"] == "campaign":
                v.update(note="첫 회차 하나(90레벨 시작 → 마지막 이야기 전투). 끝나면 집계를 멈춘다", growth_progress=True)
            elif r["field"] == "reward_plans":
                r["value"] = {"A": {"name": "공식 + 가정", "note": self.PLAN_NOTE}}
            elif r["field"] == "policies.choice":
                v["expected_drops"] = True   # 확률 지급은 기대량, 기간 미션은 한 번의 몫으로 견줘 갈 전투를 고른다(가정 choice_rule)
                v["next_need"] = True        # 첫 투자 재료를 오늘 더 못 모으면 순서대로 다음 투자의 재료를 모은다(없으면 접속 종료)
            elif r["field"] == "policies.defaults":
                v["auto_next_cycle"] = True
            elif r["field"] == "econ.run":
                r["value"] = {"minutes": 120 * self.DAYS, "days": self.DAYS, "samples": 20, "seed": 4801, "cohorts": ["base_120"],
                              "orders": ["gear_first"], "bins": self.DAYS, "main": {"samples": 1000, "cohorts": ["light_60", "base_120", "heavy_240"],
                                                                                "conds": ["F00"] + [c[0] for c in self.COMPARE]}}
        T["settings"].append({"field": "levels", "value": {"currency": self.it(XP), "name": "레벨", "base": LEVEL_BASE}})


def build(B=First):
    with assumptions48(B):
        b = B()
        week = b.build_contents()
        b.build_first_contents()
        b.build_conversions(week)
        b.build_growth()
        b.build_first_growth()
        b.T["rewards"] = [r for r in b.T["rewards"] if r["rule"] not in b.dropped]
        b.links = [x for x in b.links if x["target"] not in b.dropped]
        b.build_stock()
        b.build_roadmap()
        b.build_loot()
        b.build_items()
        b.build_assumptions()
        b.build_experiments()
        combat = combat_base(B)
        b.build_info(combat)
        for rows in b.T.values():
            not_found(rows)
        b.assumptions = copy.deepcopy(E47.ASSUMPTIONS)
    return b, combat


def workbook(B=First):
    """(엑셀 바이트, 전투 기반 바이트, Builder, 팩). 파일은 쓰지 않는다."""
    b, combat = build(B)
    raw = (json.dumps(combat, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode()
    sha = hashlib.sha256(raw).hexdigest()
    for r in b.T["info"]:
        if r["field"] == "combat_sha":
            r["value"] = sha
    combat = dict(json.loads(raw), _sha=sha)
    first = write_source(b.T, combat, None, title=B.TITLE, created=B.STAMP)
    res = compile_book(first, combat)
    if res["pack"] is None:
        for e in res["errors"][:40]:
            print("오류:", e.get("sheet"), e.get("cell"), e.get("key"), e["message"])
        raise SystemExit(1)
    out = write_source(b.T, combat, res["pack"], title=B.TITLE, created=B.STAMP)
    return out, raw, b, compile_book(out, combat)


def main(B=First):
    out, raw, b, res = workbook(B)
    B.COMBAT.write_bytes(raw)
    B.OUT.write_bytes(out)
    p = res["pack"]
    print(f"{B.OUT.name}: 챕터 {len(res['tempo']['chapters'])}, 기준 {len(res['tempo']['criteria'])}, 콘텐츠 {len(p['contents'])}, "
          f"투자 {len(p['investments'])}, 품목 {len(b.T['items'])}, 조건 {len(b.T['experiments'])}, 가정 {len(b.T['assumptions'])}")
    return b, p


if __name__ == "__main__":
    main()
