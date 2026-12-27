"""51차 성장 경제 원본을 만든다. 50차 「보급 장비 경로」에서 파생하고, 48·50차 파일은 고치지 않는다.

출력
- packs/workbook/heroes_kr_route_a_51.xlsx : 경로 A(90레벨 시작, 레벨마다 보급 장비, 도약 이벤트 없음)
- packs/workbook/heroes_kr_route_b_51.xlsx : 경로 B(영웅의 길 시즌3을 막 마친 120레벨)
- packs/workbook/combat_heroes_kr_route_{a,b}_51.json : 전투 기반(재생 모드)

50차와 다른 점(모두 엑셀 표에 있고, 조건 F00이 전부 되돌려 50차 기준안을 그대로 다시 계산한다)
- 실제 시각 달력(시작 날짜·접속 시작 시각·매일 09시·매주 목요일 09시·매월 1일 09시)과 권리가 생긴 시각·받은 시각
- 귀속 골드와 일반 골드의 지갑, 방어구 다섯 부위와 액세서리 네 부위, 붉은 달의 기운 네 전투, 월간 미션
- 추가피해로 보는 입장 조건, 여정의 인장 상점의 룬·쿠폰·정령석·인챈트 상자, 투자 순서 세 가지
계획 시각과 성장 기준은 실행 전에 정한 기획 입력이고, 결과에 맞춰 고치지 않는다.
실행: PYTHONPATH=. python tools/heroes51/build_route.py
"""
from __future__ import annotations

import copy
import json
import sys
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.heroes47 import build_econ as E47  # noqa: E402
from tools.heroes48 import build_first as F48  # noqa: E402
from tools.heroes48 import official as OF  # noqa: E402
from tools.heroes50 import build_supply as S50  # noqa: E402
from tools.heroes51 import official51 as O  # noqa: E402

WB = F48.WB
BOUND = "골드(캐릭터 귀속)"
RUNE, COUPON = O.SHOP["seal_rune"][0], O.SHOP["seal_coupon"][0]
CLOCK = {"on": True, "start_date": O.BASE_DATE, "start_minute": 1200, "reset_minute": 540, "week_day": 3, "claim_at": "login"}
PARTS110, PARTS115 = [f"{k}110_t" for k, _n in O.PARTS], [f"{k}115_t" for k, _n in O.PARTS]
SYS115 = [f"{k}115" for k, _n in O.PARTS]              # 부위마다 시스템 하나(부위를 하나만 켠 대조 조건을 만들 수 있게)
ACC115 = [f"acc115_{k}" for k in O.CRAFT115]
ORDER = ["action", "weapon110", "parts110", "craft_c115", "weapon115", "armor115", *SYS115, "acc115", *ACC115]
ON = {"action", "weapon110", "parts110", "weapon115", *SYS115}

GEAR = OrderedDict(S50.GEAR)
for _lv, _tier in ((110, 5), (115, 6)):
    for _k, _n in O.PARTS:
        GEAR[f"{_k}{_lv}"] = {"name": f"{_lv}레벨 보급 {_n}", "slot": _k, "ilvl": _lv, "tier": _tier}
for _k, _n, _raw, _st in O.ACC110:
    GEAR[f"{_k}_110"] = {"name": f"110레벨 보급 {_n}({_raw})", "slot": _k, "ilvl": 110, "tier": 5}
for _k, (_made, _doc, _mats) in O.CRAFT115.items():
    GEAR[f"{_k}_115"] = {"name": f"115레벨 {_made}", "slot": _k, "ilvl": 115, "tier": 6}

SUPPLY = dict(S50.SUPPLY)
SUPPLY[110] = (S50.SUPPLY[110][0] + [f"{k}110" for k, _n in O.PARTS] + [f"{x[0]}_110" for x in O.ACC110],
               S50.SUPPLY[110][1] + ". 액세서리 네 부위 구성 공식 P1114")
SUPPLY[115] = (S50.SUPPLY[115][0] + SYS115, S50.SUPPLY[115][1])

CHAPTERS = S50.CHAPTERS + [
    ("CH8", 5, "전 부위", "방어구 다섯 부위 +13", "115", 6480, 5760, 7200, "아르드리·오르나·붉은 달 · 주간 레이드 보상",
     "방어구를 대표 1벌이 아니라 다섯 부위로 셌을 때 첫 회차 뒤에 남는 성장",
     "하루 120분 기준 54일차. +12→+15 무기의 기대 소비 약 73개와 다섯 부위 +13의 약 92개를 주 약 29개(주간 보상 20개와 레이드 확률분)로 나눠 115레벨(14일차)에 더한 값")]
EVENTS = S50.EVENTS + [("E8", "무기와 방어구 다섯 부위 모두 +13", [("invested", "weapon115_t@13", None)] + [("invested", f"{t}@13", None) for t in PARTS115])]
# 챕터와 따로 재는 사건: 순서를 묶지 않는다(같은 표본에서 먼저 일어난 것이 먼저다)
WATCH = [
    ("G110_1", "왕성 토파즈 홀 첫 완수", [("cleared", "raid110_1", None)]), ("G110_5", "위대한 사역 첫 완수", [("cleared", "raid110_5", None)]),
    ("G115_1", "로흘란의 바람(이루산) 첫 완수", [("cleared", "raid115_1", None)]),
    ("G115_2", "창조와 파괴의 성소(에메트) 첫 완수", [("cleared", "raid115_2", None)]), ("G115_4", "시드 별궁 첫 완수", [("cleared", "raid115_4", None)]),
    ("GRED", "붉은 달의 기운 첫 완수", [("cleared", "redmoon", None)]),
    ("GALL13", "무기와 방어구 다섯 부위 모두 +13", [("invested", "weapon115_t@13", None)] + [("invested", f"{t}@13", None) for t in PARTS115]),
]
_ENTRY_PLAN = "해금 뒤 하루(120분) 안에 첫 투자를 마치고 들어간다고 본 기획 입력"
CRITERIA = S50.CRITERIA + [
    ("K43", "CH4", "왕성 토파즈 홀 첫 완수", None, "G110_1", 1, False, None, "110레벨 도달 계획(1,200분) 뒤 하루. " + _ENTRY_PLAN, 1320),
    ("K53", "CH5", "위대한 사역 첫 완수", None, "G110_5", 1, False, None, "토파즈 홀 계획 뒤 하루. " + _ENTRY_PLAN, 1440),
    ("K54", "CH5", "붉은 달의 기운 첫 완수", None, "GRED", 1, False, None, "위대한 사역과 같은 날로 둔 기획 입력", 1440),
    ("K63", "CH6", "로흘란의 바람(이루산) 첫 완수", None, "G115_1", 1, False, None, "115레벨 도달 계획(1,680분) 뒤 하루. " + _ENTRY_PLAN, 1800),
    ("K64", "CH6", "창조와 파괴의 성소(에메트) 첫 완수", None, "G115_2", 1, False, None, "이루산과 같은 날로 둔 기획 입력", 1800),
    ("K65", "CH6", "시드 별궁 첫 완수", None, "G115_4", 1, False, None, "무기 +13 계획(1,920분)과 같은 날. 무기 +13이면 추가피해 6,250으로 들어갈 수 있다", 1920),
    ("K74", "CH7", "첫 회차 마지막 전투 완료", None, "E7", 1, False, None, "무기 +15와 마지막 전투를 따로 잰다", 3360),
    ("K81", "CH8", "무기와 방어구 다섯 부위 모두 +13", "equipment", "GALL13", 1, True, None, "챕터 종료와 같은 상태", 6480),
    *[(f"K8{i}", "CH8", f"115레벨 {n} +13", "equipment", f"{k}115_t", 13, False, None, "다섯 부위 가운데 하나", 6480) for i, (k, n) in enumerate(O.PARTS, 2)],
]

_N = S50.NOTE_ONLY
NOTE_ONLY = OrderedDict(_N)
NOTE_ONLY.update([
    ("supply_acc", dict(_N["supply_acc"], base="110 보급 액세서리 네 부위를 그대로 쓴다(강화하지 않음)", high="115 제작으로 교체(비교안)",
                        why="110레벨 네 부위의 단계는 공식(P1114: +13 귀걸이·허리띠, +12 반지 2종). 115레벨에는 액세서리를 주지 않는다. 능력치 차이를 셀 자료가 없어 유지와 교체를 비용으로만 견준다",
                        scope="엑셀 「장비」 표의 *_110·*_115, 「성장시스템」 표의 acc115_*")),
    ("invest_reserve", dict(_N["invest_reserve"], base="무기 → 방어구 다섯 부위. 앞 순서에 쓸 재료를 남기고 남을 때만 뒤 순서에 쓴다(기준안)",
                            why="무기 우선·전 부위 순차·입장 부족치 우선을 조건으로 바꿔 견준다. 50차의 「115 액세서리 제작 먼저」는 조건 F00에만 남겼다")),
    ("seal_use", dict(_N["seal_use"], base="다음 투자에 모자란 재료가 있을 때 룬·쿠폰(켠 경우) → 뉴에라 재료 상자 → AP → 계승 원석 차례로 교환",
                      why="획득과 가격·한도는 공식(P1254·P1259)이고 어디에 쓸지는 플레이어 선택이다. 룬·쿠폰을 쓰는 조건에서는 그 인장을 먼저 남겨 두고, 그동안 밀린 상자 교환을 기록한다. "
                          "오르나의 봉인된 힘 선택 상자는 내용물 목록이 공지에 없어 넣지 않았다")),
    ("left_out", dict(_N["left_out"], base="플레이 가이드 미션 · 시즌4 에피소드 상자 · 파르홀른 원정단 · 영웅의 길(경로 B는 별도 원본) · 도약 이벤트 · 배럭 · VVIP · 코어 부스트",
                      why="가이드 미션(P1181, 단계마다 귀속 골드 200만 P1259)은 조건 대부분이 이 원본에 없는 콘텐츠다. 에피소드 상자(귀속 300만, P1261)는 어느 전투에 붙일지 근거가 없다. "
                          "나머지는 지시서의 질문(이벤트 없는 첫 캐릭터) 밖이거나 수치 근거가 부족하다")),
    ("stop_rule", dict(_N["stop_rule"], base="115 무기 +15 · 115 방어구 부위마다 +13 · 110 장비 +13",
                       why="무기 +15는 마지막 전투의 입장 조건, 방어구 +13은 보급 장비 위의 첫 단계. 110 장비는 곧 갈아입으므로 막힌 전투를 여는 만큼만, +13까지만 키운다고 봄")),
    ("clock_start", dict(what="시작 날짜와 하루 접속 시각", low="-", base="2026-12-17(목) 20:00, 하루 한 번 접속", high="시작 요일 7개를 조건으로 비교", unit="규칙",
                         why="주간·월간 권리가 언제 생기는지는 공식(매주 목 09시·매월 1일 09시)이고, 언제 접속하는지는 자료가 없어 정했다", scope="엑셀 「설정」 표의 calendar.clock")),
    ("claim_time", dict(what="기간이 바뀐 뒤 보상을 받는 때", low="-", base="접속하자마자", high="첫 전투를 마친 뒤(50차 방식, 비교안)", unit="규칙",
                        why="보상 메뉴(G158)에서 받는 데 전투가 필요하다는 안내가 없다", scope="엑셀 「설정」 표의 calendar.clock.claim_at")),
    ("bound_round", dict(what="귀속 골드의 소수점과 이야기 전투 골드의 성격", low="-", base="귀속분은 내림 · 이야기 전투 골드는 전부 귀속 · 시작 골드는 일반", high="-", unit="규칙",
                         why="비율은 공식(P1259)이나 반올림 규칙이 없다. 이야기 전투는 48차의 가정 콘텐츠라, 표에 없는 전투의 완수 골드는 100% 귀속이라는 공식 규칙을 따랐다", scope="엑셀 「지급표」의 규칙 기타(bound)")),
    ("addl_sum", dict(what="입장 판정에 쓰는 내 추가피해", low="-", base="장착한 무기 1개와 방어구 5부위의 강화 표 합", high="판정하지 않음(비교안)", unit="규칙",
                      why="강화 단계별 추가피해는 공식(P971·P1055)이다. 보급 장비의 인챈트와 다른 성장이 주는 추가피해는 합계 자료가 없어 더하지 않았다. 실제로는 더 빨리 들어갈 수 있다. "
                          "나머지 다섯 능력치는 최소값만 있고 내 값을 셀 표가 없어 판정에 쓰지 않는다", scope="엑셀 「입장능력치」 표, 「성장효과」 표")),
    ("try_new", dict(what="새로 열린 전투", low="-", base="입장 능력치가 있는 전투가 처음 열리면 한 번은 들어가 본다", high="-", unit="규칙",
                     why="그 뒤에는 다음 투자에 모자란 재료를 가장 빨리 모으는 전투를 고른다. 이 규칙이 없으면 골드가 남는 이용자는 기사단처럼 골드만 주는 전투가 열려도 가지 않는다",
                     scope="엑셀 「설정」 표의 policies.try_new")),
    ("gear_path", dict(what="레벨을 올리는 이유", low="-", base="다음 보급 장비를 받으려고 올린다", high="-", unit="규칙",
                       why="50차에서는 115 액세서리 제작의 레벨 조건이 110→115레벨을 올리는 유일한 이유였다. 제작을 빼도 레벨을 올리도록 이유를 넓혔다", scope="엑셀 「설정」 표의 policies.gear_path")),
    ("equip_new", dict(what="새 장비로 갈아입는 기준", low="-", base="아이템 레벨이 높은 장비", high="-", unit="규칙",
                       why="110레벨 +15의 추가피해(무기 3,600)가 115레벨 +12(3,000)보다 크지만, 공격력·방어력 표가 없어 강화 합으로 고르면 옛 장비를 계속 입게 된다", scope="엑셀 「설정」 표의 policies.equip_rule")),
])


def var(name, tgt, val, item=None, stage=None):
    return (name, tgt, item, stage, val)


def js(x):
    return json.dumps(x, ensure_ascii=False)


# ---------------------------------------------------------------- 실험 조건. 묶음마다 켜고 끄는 변수 목록이고, 조건은 묶음의 합이다
OFF = OrderedDict([                                    # 51차 규칙을 50차 방식으로 되돌리는 묶음
    ("clock", [var("설정 변경", "calendar.clock", js(dict(CLOCK, on=False)))]),
    ("gold", [var("설정 변경", "wallets", None)]),      # 값은 품목 키를 안 뒤 채운다
    ("gate", [var("설정 변경", "policies.entry_gate", "false"), var("설정 변경", "policies.equip_rule", js("power")),
              var("성장 시스템 활성", "weapon110", "N"), var("성장 시스템 활성", "parts110", "N"), var("설정 변경", "policies.try_new", "false")]),
    ("redmoon", [var("콘텐츠 활성", k, "N") for k, _n in O.REDMOON[1:]]),
    ("parts", [var("성장 시스템 활성", k, "N") for k in SYS115] + [var("성장 시스템 활성", "armor115", "Y")]),
    ("acc", [var("성장 시스템 활성", "craft_c115", "Y"), var("성장 시스템 활성", "acc115", "Y"), var("설정 변경", "policies.gear_path", "false")]),
    ("loot", [var("지급 수량", f"R/{c}/{F48.hashlib.sha1(i.encode()).hexdigest()[:6]}", 0, item=i) for c, i in O.LOOT115]),
])
ALL_OFF = [v for vs in OFF.values() for v in vs]


def off_but(*keep, more=()):
    """F00에서 묶음 하나(또는 몇 개)만 51차 방식으로 바꾼 조건."""
    return [v for k, vs in OFF.items() if k not in keep for v in vs] + list(more)


def plan(k):
    return var("설정 변경", "policies.alt_plan", js(k))


def rule(k):
    return var("설정 변경", "policies.invest_rule", js(k))


DAY_NAMES = "월화수목금토일"


def start_day(i):
    d = datetime.fromisoformat(O.BASE_DATE).toordinal() + i
    g = datetime.fromordinal(d)
    return g.date().isoformat(), DAY_NAMES[g.weekday()]


# 테스트 서버 공지(P1267, 2026-12-23)의 요구 횟수. 정식 서버에는 아직 없어 비교안에서만 처음부터 적용된 것으로 계산한다
NEXT_COUNTS = [var("미션 횟수", k, n) for k, n in O.NEXT_COUNT.items()]
NEXT_WHY = "아르드리·오르나 주간 10→7회, 붉은 달 주간 5→4회, 오르나 월간 30→20회(공식 테스트 서버 공지 P1267). 정식 적용 전이라 비교안에만 둔다"
# 코어 부스트(G157): 두 레이드의 고급 강화의 비약 확률만 공식 배수만큼 올린다. 하루 레이드 9회는 부스트 10회 안이라 횟수 제한은 걸리지 않는다
CORE = [var("가정값", k, min(1, E47.A[k] * O.CORE_TIMES)) for k in ("elixir_raid110", "elixir_raid115")]
CORE_WHY = ("110레벨 이상 레이드에 코어 부스트를 쓴다. 주요 보상 확률 2배·하루 10회(공식 G157)이고 고급 강화의 비약은 2배 대상이다(G94·G154). "
            "기본 보상금 +50%는 지금 금액의 구성을 몰라 넣지 않았다")
ONE_PART = [v for v in OFF["parts"] if v[1] not in ("head115", "armor115")]
COMPARE = [      # (키, 묶음, 부모, 이름, 설명, 변수)
    ("A01", "한 가지씩", "F00", "룬만: 무기에 +13 룬 1개(재료를 내지 않는 가정)", "2026-10-15~11-11에만 팔던 룬(이력 비교). 효과는 미확인이라 「+12→+13 바로 적용」으로 가정", ALL_OFF + [plan("rune1_direct")]),
    ("A02", "한 가지씩", "F00", "룬만: 무기에 +13 룬 1개(재료 1회를 내는 가정)", "같은 룬을 「확정 성공, 원래 재료는 1회 낸다」로 가정", ALL_OFF + [plan("rune1_sure")]),
    ("A03", "한 가지씩", "F00", "달력만: 실제 요일과 09시 초기화", "시작 2026-12-17(목) 20시, 접속하자마자 수령, 월간 미션 포함", off_but("clock")),
    ("A04", "한 가지씩", "F00", "골드만: 귀속·일반 지갑 분리", "귀속 먼저 결제. 일반 골드만 쓰는 소비처가 이 원본에 없어 시각은 같은 것이 정상이다", off_but("gold")),
    ("A00", "대조군", "F00", "다음 보급 장비를 보고 레벨을 올림", "50차에서 110→115레벨을 올리는 이유는 115 액세서리 제작뿐이었다. 그 이유를 「115 보급 장비를 받으려고」로 넓히기만 한 조건",
     [v for v in ALL_OFF if v[1] != "policies.gear_path"]),
    ("A05", "한 가지씩", "A00", "110 액세서리 유지만: 115 제작·강화를 하지 않음", "50차가 무기보다 앞세운 115 액세서리 제작을 뺀다", off_but("acc")),
    ("A06", "한 가지씩", "F00", "붉은 달만: 네 전투를 각각 하루 1회", "50차는 네 전투를 하나로 셌다", off_but("redmoon")),
    ("A07", "대조군", "F00", "부위 나누기 대조: 머리 한 부위만 강화", "대표 방어구 1벌을 머리 한 부위로 이름만 바꾼 조건. 결과가 F00과 같아야 한다", off_but("parts", more=ONE_PART)),
    ("A08", "한 가지씩", "F00", "방어구만: 다섯 부위를 따로 강화", "대표 1벌 비용 → 다섯 부위 비용", off_but("parts")),
    ("A09", "한 가지씩", "A08", "방어구 다섯 부위 + 룬 6개(재료를 내지 않는 가정)", "무기와 다섯 부위에 룬을 하나씩 쓴다(주 6개, 인장 6개)", off_but("parts", more=[plan("rune6_direct")])),
    ("A10", "한 가지씩", "A08", "방어구 다섯 부위 + 룬 6개(재료 1회를 내는 가정)", "같은 룬을 「확정 성공, 원래 재료는 1회 낸다」로 가정", off_but("parts", more=[plan("rune6_sure")])),
    ("N01", "통합안", "F00", "통합안 · 무기 우선", "이 원본 그대로: 달력·지갑·부위·붉은 달 네 전투·입장 조건을 모두 켜고, 무기를 +15까지 먼저 키운다", []),
    ("N02", "통합안", "N01", "통합안 · 전 부위 순차", "무기와 다섯 부위를 한 단계씩 고르게 올린다(모두 +13 → 무기 +14 → +15)", [rule("by_stage")]),
    ("N03", "통합안", "N01", "통합안 · 입장 부족치 우선", "막힌 전투가 있으면 그 부족을 가장 적은 기대 시도로 메우는 투자를 먼저 한다", [rule("entry_first")]),
    ("P01", "가정 확인", "N01", "입장 조건을 보지 않음", "추가피해 판정을 끈다. 강화 표 합만 세는 가정이 결과를 얼마나 늦추는지 본다", [var("설정 변경", "policies.entry_gate", "false")]),
    ("P02", "가정 확인", "N01", "주간 보상을 첫 전투 뒤에 받음", "50차까지의 수령 방식", [var("설정 변경", "calendar.clock", js(dict(CLOCK, claim_at="battle")))]),
    ("P03", "가정 확인", "N01", "강화 쿠폰 사용(재료를 내지 않는 가정)", "효과 미확인. +13~+15 어느 단계든 바로 적용된다고 가정", [plan("coupon_direct")]),
    ("P04", "가정 확인", "N01", "강화 쿠폰 사용(재료 1회를 내는 가정)", "효과 미확인. 확정 성공이고 원래 재료는 1회 낸다고 가정", [plan("coupon_sure")]),
    ("Q01", "인장 용도", "P03", "인장으로 정령석 2개를 먼저", "인장 6개를 정령석 2개에 먼저 쓴 뒤 쿠폰을 산다. 능력치 효과는 자료가 없어 세지 않고, 다음 전투가 늦게 열리는 만큼을 본다. "
     "인장이 곧 강화 비용인 가정(쿠폰에 재료를 내지 않음) 위에서만 뜻이 있다: 재료를 내는 가정에서는 인장이 남는다",
     [plan("coupon_direct"), var("변환 실행 시점", "seal_jewel", "보유하면 바로"), var("변환 한도", "seal_jewel", "2/전체")]),
    ("Q02", "인장 용도", "P03", "인장으로 인챈트 상자 1개를 먼저", "인장 5개를 상자 1개에 먼저 쓴 뒤 쿠폰을 산다(6개 가운데 1개 남음). 효과는 세지 않는다",
     [plan("coupon_direct"), var("변환 실행 시점", "seal_enchant", "보유하면 바로"), var("변환 한도", "seal_enchant", "1/전체")]),
    ("Q03", "액세서리", "N01", "115 액세서리 네 부위를 무기·방어구 뒤에 제작", "부위마다 다른 공식 제작식. 앞 순서의 재료는 남기고 남는 것으로 만든다", [var("성장 시스템 활성", k, "Y") for k in ACC115]),
    ("Q04", "액세서리", "Q03", "115 액세서리 네 부위를 무기보다 먼저 제작", "50차의 순서를 네 부위로 넓힌 경우",
     [var("성장 시스템 활성", k, "Y") for k in ACC115] + [var("투자 순서", None, ",".join(["action", "weapon110", "parts110", *ACC115, "weapon115", *SYS115]))]),
    ("T01", "예고된 변경", "N01", "주간·월간 미션 횟수를 낮춤(테스트 서버 예고)", NEXT_WHY, NEXT_COUNTS),
    ("C1", "확장", "N01", "코어 부스트만: 레이드의 비약 확률 2배", CORE_WHY, CORE),
    *[(f"D{i}", "시작 요일", "N01", f"{start_day(i)[1]}요일 시작", f"시작 날짜만 {start_day(i)[0]}로 바꾼다",
       [var("설정 변경", "calendar.clock", js(dict(CLOCK, start_date=start_day(i)[0])))]) for i in range(1, 7)],
]


class RouteA(S50.Supply):
    """50차 생성기의 표에 51차 규칙을 더한 경로 A."""

    ROUTE = "A"
    TITLE = "마영전 KR 90~115 성장 경제(51차 경로 A: 90레벨 시작)"
    KEY, VERSION = "heroes_kr_route_a_51", "51.0"
    OUT, COMBAT = WB / "heroes_kr_route_a_51.xlsx", WB / "combat_heroes_kr_route_a_51.json"
    STAMP = datetime(2026, 12, 25, tzinfo=timezone.utc)
    CHAPTERS, EVENTS, GEAR, SUPPLY, ORDER = CHAPTERS, EVENTS, GEAR, SUPPLY, ORDER
    STOPS = {"weapon115_t": 15, "armor115_t": 13, "acc115_t": 10, "weapon110_t": 13}
    PLAN_AT = {c[0]: c[9] for c in CRITERIA if len(c) > 9}          # 자르기 전에 뽑는다
    CRITERIA = [c[:9] for c in CRITERIA]
    NOTE_ONLY, COMPARE, SET = NOTE_ONLY, COMPARE, "성장 경제 51"
    LOOT = F48.LOOT + O.LOOT115
    WATCH = WATCH
    F00 = ("F00", "50차 기준안 다시 계산", "51차 규칙을 모두 끄고 115 액세서리 제작을 앞세운다. 50차 원본의 기준안과 거래가 같아야 한다", ALL_OFF)
    MAIN = ["F00", "N01"]
    PLAN_NOTE = "50차 공식 자료·가정 + 51차 규칙(달력·지갑·부위·입장·인장 상점)"
    REASON = "51차: 50차 원본에서 파생. 방어구·액세서리 부위, 귀속 골드, 실제 요일, 입장 능력치, 인장 상점의 룬·쿠폰, 투자 순서를 더한 별도 원본"
    NOTICE = ("「성장 경제 재현 가설」: 마비노기 영웅전 KR 공개 자료(기준일 2026-12-17)로, 이벤트 없이 90레벨에서 시작한 첫 캐릭터가 보급 장비를 받으며 115레벨을 지나 "
              "오르나 무기 +15와 방어구 다섯 부위 +13을 만드는 과정이다. 실제 상용 게임의 회차 정의가 아니다. 공식 값·가정·미확인을 행마다 구분한다(「근거표」). 전투 미모델(재생 모드)")

    # ---- 콘텐츠: 붉은 달 네 전투 · 귀속 비율 · 인장 하루 상한 · 입장 능력치
    def build_first_contents(self):
        super().build_first_contents()
        T = self.T
        base = next(c for c in T["contents"] if c["key"] == "redmoon")
        base["name"] = f"붉은 달의 기운: {O.REDMOON[0][1]}"
        for key, nm in O.REDMOON[1:]:
            T["contents"].append(dict(base, key=key, order=len(T["contents"]) + 1, name=f"붉은 달의 기운: {nm}",
                                      reward_role=base["reward_role"] + " · 채광 결과표는 첫 전투와 같다고 봄(가정)"))
            for c in [c for c in T["conditions"] if c["owner"] == "contents" and c["owner_key"] == "redmoon"]:
                T["conditions"].append(dict(c, owner_key=key))
            for r in [r for r in T["rewards"] if r["source_key"] == "redmoon"]:
                T["rewards"].append(copy.deepcopy(dict(r, rule=r["rule"].replace("R/redmoon/", f"R/{key}/"), source_key=key, order=len(T["rewards"]) + 1)))
            for x in [x for x in self.links if str(x["target"]).startswith("R/redmoon/")]:
                self.links.append(dict(x, target=x["target"].replace("R/redmoon/", f"R/{key}/")))
            for x in [x for x in self.links if x["target"] == "redmoon"]:
                self.links.append(dict(x, target=key))
        gold, seal = self.it("골드"), self.it(OF.SEAL)
        self.it(BOUND, basis=f"공식 {O.BOUND_DOC} 캐릭터 귀속 골드")
        story = {c["key"] for c in T["contents"] if c["kind"] == "story"}      # 일반 전투의 완수 골드는 전부 귀속(P1259)
        for r in T["rewards"]:
            pct = 100 if r["source_key"] in story else next((p for h, p in O.BOUND if r["source_key"].startswith(h)), None)
            ex = r["rule_extra"] = dict(r["rule_extra"] or {})
            if r["item"] == gold and pct is not None:
                ex["bound"] = pct
                r["basis"] += f" · 귀속 {pct}% 공식 {O.BOUND_DOC}(코어 미사용)"
            if r["item"] == seal:
                ex["limit"] = dict(ex["limit"], cap={"group": "seal_day", "count": O.SEAL_DAY_MAX, "period": "day"})
                r["basis"] += f" · 하루 최대 {O.SEAL_DAY_MAX}개"
        T["entry"] = []
        have = {c["key"] for c in T["contents"]}
        for k, (need, doc) in ((k, v) for k, v in O.ENTRY.items() if k in have):
            for i, (st, nm) in enumerate(O.STATS.items()):
                use = st == "addl"
                T["entry"].append({"content": k, "order": len(T["entry"]) + 1, "stat": st, "min": need[i], "use": use, "status": "OFFICIAL",
                                   "basis": f"공식 {doc} 최소 입장 능력치({nm})" + ("" if use else ". 내 값을 셀 자료가 없어 판정에는 쓰지 않음")})

    def level_gifts(self):
        super().level_gifts()
        T, gold = self.T, self.it("골드")
        paid = {r["source_key"] for r in T["rewards"] if r["source"] == "claim" and r["item"] == gold}
        for c in T["claims"]:
            if c["key"] in paid:
                c["extra"] = dict(c["extra"], bound=100)      # 레벨 달성 골드는 모두 귀속(P1261)

    def missions(self):
        super().missions()
        T = self.T
        orna = [c["key"] for c in T["contents"] if c["key"].startswith(OF.ORNA)]
        n, q = O.SEAL_MONTH
        T["claims"].append({"key": "mission_month_orna", "order": len(T["claims"]) + 1, "name": f"월간 미션: 오르나 레이드 {n}회 완료", "limit": "period",
                            "site_region": "kr", "earn_on": orna,
                            "extra": {"period": "month", "mission": {"contents": orna, "count": n, "prev": {"any": orna}},
                                      "basis": "공식 P1254·P1134·P1114(이전 달 오르나 완수 이력이 있어야 부여). 실제 시각 달력을 끄면 세지 않는다"}})
        T["rewards"].append({"rule": "mission_month_orna", "order": len(T["rewards"]) + 1, "source": "claim", "source_key": "mission_month_orna", "event": "claim",
                             "item": self.it(OF.SEAL), "qty": q, "classify": "support", "basis": "공식 P1254"})
        week = next(c for c in T["claims"] if c["key"] == OF.WEEK_RAID[0])
        week["extra"] = dict(week["extra"], pick="weekly_raid", basis=week["extra"]["basis"] + ". 7종 가운데 1종만 고른다")

    # ---- 인장 상점: 정령석·인챈트 상자·룬·쿠폰을 재료 상자보다 앞세운다. 능력치 효과를 셀 수 없는 앞의 둘은 꺼 둔다(비교안에서만 켬)
    def build_conversions(self, week_token):
        super().build_conversions(week_token)
        T = self.T
        for key, (nm, price, cnt, per, a, b, doc) in O.SHOP.items():
            need = key in ("seal_rune", "seal_coupon")
            self.conv(key, f"여정의 인장 상점: {nm}", "exchange", "need" if need else "off", [(OF.SEAL, price)], [(nm, 1)], limit=(cnt, per) if cnt else None,
                      basis=f"공식 {doc} 인장 {price}개" + (f", {'평생' if per == 'none' else '주'} {cnt}개" if cnt else ", 제한 없음")
                            + (f" · 판매 {a}부터" if a else "") + (f" {b} 전까지" if b else "")
                            + ("" if need else " · 효과를 셀 자료가 없어 꺼 둠(인장 용도 비교에서만 켬)"))
            T["conversions"][-1]["extra"] = dict({"first": True}, **({"valid": [a, b]} if a or b else {}))
        first = {k: i for i, k in enumerate(O.SHOP)}
        T["conversions"].sort(key=lambda c: (0, first[c["key"]]) if c["key"] in first else (1, c["order"]))
        for i, c in enumerate(T["conversions"], 1):
            c["order"] = i

    # ---- 성장: 부위별 대상 · 추가피해 · 115 액세서리 네 부위 제작
    def build_first_growth(self):
        super().build_first_growth()
        T = self.T
        rank = {k: i for i, k in enumerate(self.ORDER, 1)}

        def system(key, nm, desc, cls="enhance"):
            T["growth_systems"].append({"key": key, "order": len(T["growth_systems"]) + 1, "name": nm, "cls": cls, "scope": "character", "enabled": True,
                                        "inv_order": rank.get(key, 99), "carry": "keep", "effects_on": True, "desc": desc})

        def part(tk, sk, nm, src, slot, gear, stop):
            """대표 방어구의 단계·비용 행을 부위 하나의 행으로 옮긴다(G68의 비용은 방어구 1개 기준)."""
            t = next(t for t in T["growth_targets"] if t["key"] == src)
            T["growth_targets"].append(dict(t, key=tk, order=len(T["growth_targets"]) + 1, system=sk, name=nm, slot=nm, gear=gear, stop=stop, equip="부위 1개"))
            for r in [r for r in T["growth_stages"] if r["target"] == src]:
                T["growth_stages"].append(dict(r, target=tk))
            for c in [c for c in T["costs"] if c["growth"] == src]:
                T["costs"].append(dict(c, growth=tk))
        system("parts110", "110레벨 방어구 다섯 부위 강화", "공식 비용·확률은 대표 방어구와 같고 부위마다 따로 낸다. 막힌 전투를 여는 만큼만 키운다(가정 stop_rule)")
        for k, n in O.PARTS:
            part(f"{k}110_t", "parts110", f"110레벨 {n}", "armor110_t", k, f"{k}110", 13)
            system(f"{k}115", f"115레벨 {n} 강화", f"공식 비용·확률은 대표 방어구와 같고 부위마다 따로 낸다. 보급 장비가 +{S50.START_STAGE}라 +{S50.START_STAGE + 1}부터다")
            part(f"{k}115_t", f"{k}115", f"115레벨 {n}", "armor115_t", k, f"{k}115", 13)
        for s in T["growth_systems"]:
            s["enabled"] = s["key"] in ON
            if s["key"] in ("weapon110", "weapon115"):
                s["effects_on"] = True
        T["effects"] = []
        for lv in (110, 115):
            for tk, fam, gear in [(f"weapon{lv}_t", "weapon", f"w{lv}")] + [(f"{k}{lv}_t", "armor", f"{k}{lv}") for k, _n in O.PARTS]:
                tab = O.ADDL[(fam, lv)]
                g = next((g for g in T["gear"] if g["key"] == gear), None)
                if g is None:                            # 경로 B에는 110레벨 장비가 없다
                    continue
                g.update(stat="addl", line="none", value=tab[S50.START_STAGE])
                for st in range(S50.START_STAGE + 1, 16):
                    T["effects"].append({"growth": f"{tk}@{st}", "order": len(T["effects"]) + 1, "kind": "stat", "stat": "addl", "line": "none",
                                         "value": tab[st] - tab[st - 1], "gear": gear})
        for k, (made, doc, mats) in O.CRAFT115.items():
            sk = f"acc115_{k}"
            system(sk, f"115레벨 {made} 제작", f"공식 제작 재료({doc}). 능력치 차이를 셀 자료가 없어 비용만 본다. 기준안은 110 보급 액세서리를 계속 쓴다", "other")
            T["growth_systems"][-1].update(enabled=False, effects_on=False)
            T["growth_targets"].append({"key": f"{sk}_t", "order": len(T["growth_targets"]) + 1, "system": sk, "name": f"115레벨 {made}", "slot": k, "start": 0, "max": 1,
                                        "equip": "만들면 바로 장착", "swap": "110 보급 액세서리는 그대로 남는다", "unit": "보유"})
            T["growth_stages"].append({"target": f"{sk}_t", "stage": 1, "order": 1, "label": "제작", "minutes": 0, "status": "official", "makes_gear": f"{k}_115",
                                       "note": f"공식 {doc} {made}", "apply": "제작 즉시 장착"})
            for i, (item, q) in enumerate(mats, 1):
                T["costs"].append({"growth": f"{sk}_t", "stage": 1, "order": 100 + i, "item": self.it(item), "qty": q})
            self.cond("growth_stages", f"{sk}_t@1", "requires", self.CRAFT_NEED)
        self.alt_pay()
        T["evidence"] = [r for r in O.rows() if self.ROUTE in (r["route"] or "A·B")]

    CRAFT_NEED = [("level", None, 115), ("cleared", "s6", None)]

    def alt_pay(self):
        """룬·쿠폰을 쓰는 방식(기본은 쓰지 않음). 직접 = 재료를 내지 않고 적용, 확정 = 원래 재료 1회와 함께 확정 성공. 둘 다 효과 미확인 가정이다."""
        T = self.T
        T["alt_pay"] = []
        why = "효과 미확인(근거표 {}). 가정: "
        for plan_, nm, targets, stages, item, cost, ev in (
                ("rune1_direct", "+13 룬 1개 · 바로 적용", ["weapon115_t"], (13,), RUNE, False, "rune13_effect"),
                ("rune1_sure", "+13 룬 1개 · 재료 1회 + 확정", ["weapon115_t"], (13,), RUNE, True, "rune13_effect"),
                ("rune6_direct", "+13 룬 6개 · 바로 적용", ["weapon115_t"] + PARTS115, (13,), RUNE, False, "rune13_effect"),
                ("rune6_sure", "+13 룬 6개 · 재료 1회 + 확정", ["weapon115_t"] + PARTS115, (13,), RUNE, True, "rune13_effect"),
                ("coupon_direct", "강화 쿠폰 · 바로 적용", ["weapon115_t"] + PARTS115, (13, 14, 15), COUPON, False, "coupon_effect"),
                ("coupon_sure", "강화 쿠폰 · 재료 1회 + 확정", ["weapon115_t"] + PARTS115, (13, 14, 15), COUPON, True, "coupon_effect")):
            for t in targets:
                for st in stages:
                    T["alt_pay"].append({"plan": plan_, "order": len(T["alt_pay"]) + 1, "name": nm, "growth": t, "stage": st, "item": self.it(item), "qty": 1,
                                         "cost": cost, "rate": 1, "status": "ASSUMPTION",
                                         "basis": why.format(ev) + ("확정 성공이고 원래 강화 재료를 1회 낸다" if cost else "재료 없이 한 단계를 바로 올린다")})

    # ---- 로드맵: 챕터와 따로 재는 사건, 기준마다 자기 계획 시각
    def build_roadmap(self):
        super().build_roadmap()
        T = self.T
        for k, nm, conds in self.WATCH:
            T["milestones"].append({"key": k, "order": len(T["milestones"]) + 1, "name": nm, "region": "kr"})
            self.cond("milestones", k, "when", conds)
        for g in T["goals"]:
            if g["key"] in self.PLAN_AT:
                at = self.PLAN_AT[g["key"]]
                g.update(deadline=at, unit="충족" if g["measure"][0] in "GE" else g["unit"])
                if g["need"] == "required":
                    g.update(p90_max=at + F48.P90_ADD, p95_max=at + F48.P95_ADD)
        T["cohorts"] = [dict(c) for c in T["cohorts"]]

    def build_items(self):
        super().build_items()
        role = {BOUND: "이 캐릭터의 상점·제작·강화 결제에 일반 골드보다 먼저 쓰인다(거래소에는 못 쓴다)", RUNE: "효과 미확인. 비교안에서만 쓴다", COUPON: "효과 미확인. 비교안에서만 쓴다",
                O.SHOP["seal_jewel"][0]: "인장 용도 비교용(능력치 효과는 세지 않음)", O.SHOP["seal_enchant"][0]: "인장 용도 비교용(능력치 효과는 세지 않음)"}
        for r in self.T["items"]:
            if r["name"] in role:
                r["role"] = role[r["name"]]
                if r["name"] == BOUND:
                    r["cls"], r["origin"] = "currency", None

    def build_experiments(self):
        T = self.T
        w = js({"on": False, "free": self.it("골드"), "bound": self.it(BOUND)})
        for i, (k, group, parent, nm, desc, vs) in enumerate([(self.F00[0], "기준", None, *self.F00[1:])] + list(self.COMPARE), 1):
            T["experiments"].append({"key": k, "order": i, "set": f"{self.SET} · {group}", "name": nm, "desc": desc, "growth": "source", "parent": parent})
            for j, (v, tgt, item, st, val) in enumerate(vs, 1):
                if tgt == "wallets" and val is None:
                    val = w
                T["exp_vars"].append({"exp": k, "seq": j, "var": v, "target": tgt, "item": self.it(item) if item else None, "stage": st, "value": val})

    def build_info(self, combat):
        super().build_info(combat)
        T = self.T
        for r in T["info"]:
            if r["field"] == "parent_version":
                r["value"] = "50.0"
        for r in T["settings"]:
            if r["field"] == "econ.run":
                r["value"]["main"]["conds"] = list(self.MAIN)
        T["settings"] += [
            {"field": "calendar.clock", "value": dict(CLOCK)},
            {"field": "wallets", "value": {"on": True, "free": self.it("골드"), "bound": self.it(BOUND)}},
            {"field": "policies.entry_gate", "value": True}, {"field": "policies.equip_rule", "value": "ilvl"},
            {"field": "policies.gear_path", "value": True}, {"field": "policies.try_new", "value": True},
            {"field": "policies.invest_rule", "value": "order"}, {"field": "policies.stage_group", "value": ["weapon115"] + SYS115},
            {"field": "policies.gate_only", "value": ["weapon110", "parts110"]}, {"field": "policies.alt_plan", "value": "none"}]

    @staticmethod
    def combat_extra(c):
        c["source"]["version"] = "51.0.0"
        for k, nm in O.STATS.items():
            c["stats"][k] = {"name": nm, "lines": {"none": "강화 표 합" if k == "addl" else "자료 미확인"}}
        for k, n in O.PARTS:
            c["slots"][k] = {"name": n}
        for k, n, _raw, _st in O.ACC110:
            c["slots"][k] = {"name": n}
        c["provenance"]["unsupported"] += ["입장 판정은 추가피해만 쓴다(다른 다섯 능력치는 내 값을 셀 공개 자료가 없음)", "도약 이벤트·배럭·VVIP·코어 부스트 미모델"]


# ---------------------------------------------------------------- 경로 B: 영웅의 길 시즌3을 막 마친 120레벨. 시각 0은 완료 직후
CHAPTERS_B = [
    ("BH1", 1, "첫 관문", "시드 별궁 첫 완수", "120", 960, 840, 1200, "아르드리·오르나 레이드 · 주간 레이드 보상 · 무기 +13",
     "+12 오르나 세트의 추가피해 6,000으로 시드 별궁(6,150)에 150이 모자란다. 첫 투자가 다음 전투를 연다",
     "하루 120분 기준 8일차. 시작 뒤 첫 목요일이 지나 주간 레이드 보상(고급 강화의 비약 20개)을 처음 받는 접속일"),
    ("BH2", 2, "주력 무기", "오르나 무기 +15", "120", 2640, 2160, 3360, "오르나 레이드 4종 · 붉은 달의 기운 · 무기 강화",
     "열린 전투의 보상을 다시 무기에 넣는다",
     "하루 120분 기준 22일차. +12→+15의 기대 소비 약 73개를 시작 5개와 주 약 29개(주간 보상 20개와 레이드 확률분)로 나눈 값"),
    ("BH3", 3, "전 부위", "방어구 다섯 부위 +13", "120", 5160, 4560, 6000, "방어구 부위별 강화", "부위를 고르게 올려 다음 관문을 준비한다",
     "하루 120분 기준 43일차. 다섯 부위 +13의 기대 소비 약 92개를 주 약 29개로 나눠 더한 값"),
    ("BH4", 4, "두 번째 관문", "기사단 첫 완수", "120", 7200, 6480, 8400, "방어구 +14 · 기사단 전투", "추가피해 7,150을 채우면 골드가 큰 기사단 전투가 열린다",
     "하루 120분 기준 60일차. 세 부위 +14의 기대 소비 약 70개를 주 약 29개로 나눠 더한 값"),
]
EVENTS_B = [("BE1", "시드 별궁 첫 완수", [("cleared", "raid115_4", None)]), ("BE2", "115레벨 무기 +15", [("invested", "weapon115_t@15", None)]),
            ("BE3", "방어구 다섯 부위 모두 +13", [("invested", f"{t}@13", None) for t in PARTS115]), ("BE4", "기사단 첫 완수", [("cleared", "knight", None)])]
CRITERIA_B = [
    ("B11", "BH1", "115레벨 무기 +13", "equipment", "weapon115_t", 13, True, None, "시드 별궁에 들어가는 가장 작은 투자", 960),
    ("B12", "BH1", "시드 별궁 첫 완수", None, "G115_4", 1, True, None, "챕터 종료와 같은 상태", 960),
    ("B21", "BH2", "115레벨 무기 +15", "equipment", "weapon115_t", 15, True, None, "공식 가이드 미션 「+15강 오르나 무기」(P1181)와 같은 상태", 2640),
    *[(f"B3{i}", "BH3", f"115레벨 {n} +13", "equipment", f"{k}115_t", 13, True, "전 부위", "다섯 부위 가운데 하나", 5160) for i, (k, n) in enumerate(O.PARTS, 1)],
    ("B41", "BH4", "기사단 첫 완수", None, "GKNIGHT", 1, True, None, "챕터 종료와 같은 상태", 7200),
]
_WATCH_B = ("G110_1", "G115_1", "G115_2", "G115_4", "GRED", "GALL13")
COMPARE_B = [
    ("M02", "선택 순서", "M01", "전 부위 순차", "무기와 다섯 부위를 한 단계씩 고르게 올린다", [rule("by_stage")]),
    ("M03", "선택 순서", "M01", "입장 부족치 우선", "막힌 전투가 있으면 그 부족을 가장 적은 기대 시도로 메우는 투자를 먼저 한다", [rule("entry_first")]),
    ("P01", "가정 확인", "M01", "입장 조건을 보지 않음", "추가피해 판정을 끈다", [var("설정 변경", "policies.entry_gate", "false")]),
    ("P03", "가정 확인", "M01", "강화 쿠폰 사용(재료를 내지 않는 가정)", "효과 미확인. +13~+15 어느 단계든 바로 적용된다고 가정", [plan("coupon_direct")]),
    ("P04", "가정 확인", "M01", "강화 쿠폰 사용(재료 1회를 내는 가정)", "효과 미확인. 확정 성공이고 원래 재료는 1회 낸다고 가정", [plan("coupon_sure")]),
    ("Q03", "액세서리", "M01", "115 액세서리 네 부위를 무기·방어구 뒤에 제작", "부위마다 다른 공식 제작식. 앞 순서의 재료는 남기고 남는 것으로 만든다", [var("성장 시스템 활성", k, "Y") for k in ACC115]),
    ("Q05", "콘텐츠", "M01", "기사단을 뺌", "두 번째 관문 뒤의 전투가 없을 때와 견준다. 마지막 구간은 평가에서 빠진다", [var("콘텐츠 활성", "knight", "N")]),
    ("Q06", "콘텐츠", "M01", "스페셜 던전을 켬", "주 1회, 최소 추가피해 7,550. 강화 표 합으로는 열리지 않는 것을 확인한다", [var("콘텐츠 활성", "special", "Y")]),
    ("T01", "예고된 변경", "M01", "주간·월간 미션 횟수를 낮춤(테스트 서버 예고)", NEXT_WHY, NEXT_COUNTS),
    ("C1", "확장", "M01", "코어 부스트만: 레이드의 비약 확률 2배", CORE_WHY, CORE),
]
_NB = NOTE_ONLY


class RouteB(RouteA):
    """영웅의 길로 바로 120레벨이 된 캐릭터. 경로 A의 레벨별 지급은 하나도 옮기지 않고 G168의 완료 보상에서 시작한다."""

    ROUTE = "B"
    TITLE = "마영전 KR 120 성장 경제(51차 경로 B: 영웅의 길 시즌3 완료 직후)"
    KEY, VERSION = "heroes_kr_route_b_51", "51.0"
    OUT, COMBAT = WB / "heroes_kr_route_b_51.xlsx", WB / "combat_heroes_kr_route_b_51.json"
    CHAPTERS, STORY, EVENTS, SUPPLY, CRAFT = CHAPTERS_B, [], EVENTS_B, {}, []
    ORDER = ["weapon115", *SYS115, *ACC115, "action"]
    GEAR = OrderedDict((k, v) for k, v in GEAR.items() if v["slot"] not in ("armor", "accessory") and (v["ilvl"] == 115 or k.endswith("_110")))
    UNLOCK = {k: [c for c in v if c[0] == "level"] for k, v in F48.UNLOCK.items()}
    STAGE_OF = dict({k: "BH1" for k in S50.STAGE_OF}, redmoon="BH2", raid115_4="BH1", knight="BH4", special="BH4", **{k: "BH2" for k, _n in O.REDMOON[1:]})
    STOPS = {"weapon115_t": 15}
    PART_STOP, CRAFT_NEED = 14, []
    CRITERIA = [c[:9] for c in CRITERIA_B]
    PLAN_AT = {c[0]: c[9] for c in CRITERIA_B}
    WATCH = [w for w in WATCH if w[0] in _WATCH_B] + [("GKNIGHT", "기사단 첫 완수", [("cleared", "knight", None)])]
    COMPARE, SET = COMPARE_B, "영웅의 길 51"
    F00 = ("M01", "무기 우선", "이 원본 그대로: 무기를 +15까지 먼저 키우고 방어구 다섯 부위로 넘어간다", [])
    MAIN = ["M01", "M02", "M03"]
    DAYS, OBS = 75, (960, 2640, 5160, 7200, 9000)
    DROP = tuple(S50.DROP) + ("start_gold", "start_ap", *(f"action_c{s[0]}" for s in F48.ACTION))
    NEW = OrderedDict(F48.NEW, min_knight=dict(what="기사단 전투 1회 소요 분", low=8, base=12, high=18, unit="분", why="12인 보스 전투(P1181). 공식 소요 시간이 없어 110레벨 레이드와 같게 둠"))
    START = ("영웅의 길 시즌3 완료 보상: +12 오르나 장비 세트, +13 110 귀걸이·허리띠, +12 110 반지 2종", "공식 G168. 직접 투자로 세지 않는다")
    PLAN_NOTE = "영웅의 길 시즌3 완료 보상(G168) + 51차 규칙"
    REASON = "51차: 경로 A와 같은 규칙으로, 영웅의 길을 마친 120레벨 캐릭터의 성장만 따로 만든 원본"
    NOTICE = ("「성장 경제 재현 가설」: 마비노기 영웅전 KR 공개 자료(기준일 2026-12-17)로, 영웅의 길 시즌3을 막 마친 120레벨 캐릭터가 완료 보상만 들고 시작해 무기 +15와 방어구를 올리고 "
              "시드 별궁과 기사단에 들어가는 과정이다. 시각 0은 완료 직후이고, 영웅의 길을 마치는 데 든 시간은 자료가 없어 넣지 않았다. 경로 A의 누적 시간과 바로 견주지 않는다. 전투 미모델(재생 모드)")
    NOTE_ONLY = OrderedDict((k, v) for k, v in _NB.items() if k not in ("levels_xp", "supply_gear", "supply_acc", "story_gate", "no_extra_supply"))
    NOTE_ONLY.update([
        ("stop_rule", dict(_NB["stop_rule"], base="115 무기 +15 · 115 방어구 부위마다 +14", why="기사단의 최소 추가피해 7,150은 무기 +15와 세 부위 +14·두 부위 +13으로 채워진다")),
        ("bound_round", dict(_NB["bound_round"], base="귀속분은 내림", why="비율은 공식(P1259)이나 반올림 규칙이 없다")),
        ("left_out", dict(_NB["left_out"], base="플레이 가이드 미션 · 파르홀른 원정단 · 도약 이벤트 · 배럭 · VVIP · 코어 부스트 · 영웅의 길을 하는 동안의 전투와 시간",
                          why="시즌1~3을 마치는 데 드는 시간과 그동안 번 골드는 자료가 없다. 시작 재고는 완료 보상표(G168)에 있는 것만 둔다(일반 골드 0)")),
        ("invest_reserve", dict(_NB["invest_reserve"], why="무기 우선·전 부위 순차·입장 부족치 우선을 조건으로 바꿔 견준다")),
    ])

    def build_first_contents(self):
        T = self.T
        k = O.KNIGHT
        self.content("knight", k["name"], "boss", "min_knight", "official·assumed", f"골드 공식 {k['gold_doc']} · 하루 {k['per_day']}회 성공·{k['level']}레벨 공식 {k['doc']} · 분 가정",
                     "두 번째 관문 뒤에 열리는 골드 전투")
        self.reward("R/knight/gold", "knight", "success", "골드", k["gold"], f"공식 {k['gold_doc']} 기사단 완수 골드", extra={"limit": {"count": k["per_day"], "period": "day"}})
        for r in T["rewards"]:
            if r["rule"] == "R/special/gold":
                r["rule_extra"] = {"limit": {"count": O.SPECIAL_WEEK, "period": "week"}}
                r["basis"] = "공식 P1259 스페셜 던전 완수 골드 · 매주 1회 성공 공식 P1181"
        self.links = [x for x in self.links if x["target"] != "R/special/gold"]
        super().build_first_contents()

    def level_gifts(self):
        self.missions()

    def build_stock(self):
        box, n = "「105레벨 달성 뉴에라 재료 상자」 1개 공식 G168, 내용물은 가정 box105_qty", E47.A["box105_qty"]
        road = OrderedDict(O.HERO_ROAD)
        for nm, q in list(road.items()) + [(BOUND, O.HERO_GOLD)]:
            both = nm in OF.SHOP_BOX_ITEMS
            self.T["start_stock"].append({"item": self.it(nm), "qty": q + (n if both else 0), "status": "assumed" if both else "official",
                                          "basis": "공식 P1261 영웅의 길 시즌3 귀속 골드(G168 표의 100만을 대신한다)" if nm == BOUND else
                                          "공식 G168 시즌3 완료 보상" + (f" {q}개 + {n}개({box})" if both else "")})
        for nm in OF.SHOP_BOX_ITEMS:
            if nm not in road:
                self.T["start_stock"].append({"item": self.it(nm), "qty": n, "status": "assumed", "basis": box})
                self.link("box105_qty", "초기 보유", self.it(nm))

    def build_first_growth(self):
        super().build_first_growth()
        T = self.T
        start = next(c for c in T["claims"] if c["key"] == "start_gear")
        start["extra"]["gear"] = ["w115"] + SYS115 + [f"{x[0]}_110" for x in O.ACC110]
        keep = set(self.ORDER) - {"action"}                # 90~110레벨 장비와 액션 강화는 이 경로에서 쓰지 않는다
        gone = {t["key"] for t in T["growth_targets"] if t["system"] not in keep}
        T["growth_systems"] = [s for s in T["growth_systems"] if s["key"] in keep]
        T["growth_targets"] = [t for t in T["growth_targets"] if t["key"] not in gone]
        T["growth_stages"] = [r for r in T["growth_stages"] if r["target"] not in gone]
        T["costs"] = [c for c in T["costs"] if c["growth"] not in gone]
        T["conditions"] = [c for c in T["conditions"] if not (c["owner"] == "growth_stages" and c["owner_key"].split("@")[0] in gone)]
        self.links = [x for x in self.links if x["target"] not in gone]
        for t in T["growth_targets"]:
            if t["key"] in PARTS115:
                t["stop"] = self.PART_STOP
        self.excl("지급", "영웅의 길 시즌3 완료 보상 가운데 넣지 않은 것", "out_of_scope", O.HERO_OUT, "이 원본에 쓰는 곳이 없음")

    def build_loot(self):
        super().build_loot()
        for nm in O.KNIGHT["loot"]:
            self.T["loot"].append({"content": "knight", "group": "기사단 전리품", "item": self.it(nm, basis=f"공식 {O.KNIGHT['doc']} 기사단 획득 목록"), "item_name": nm, "qty": None, "chance": None, "limit_count": None,
                                   "limit_period": None, "basis": f"공식 {O.KNIGHT['doc']} 「각각의 확률로 획득」 목록(수량·확률 미공개)"})

    def build_roadmap(self):
        super().build_roadmap()
        acc, rows = 0, []
        for lv, xp in O.LEVELS_120:
            acc += xp
            rows.append({"level": lv, "xp": acc})
        self.T["levels"] = rows

    def build_info(self, combat):
        super().build_info(combat)
        for r in self.T["settings"]:
            if r["field"] == "levels":
                r["value"]["base"] = 120
            elif r["field"] == "campaign":
                r["value"]["note"] = "120레벨 시작 → 기사단 첫 완수. 끝나면 집계를 멈춘다"
            elif r["field"] == "policies.gate_only":
                r["value"] = []


def main():
    for B in (RouteA, RouteB):
        F48.main(B)


if __name__ == "__main__":
    main()
