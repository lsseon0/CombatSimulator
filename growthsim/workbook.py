"""39차 엑셀 원본: 표 규격, 팩·정책 → 엑셀(이관), 엑셀 → 팩·정책(컴파일)과 셀 단위 검증.

원칙
- 엑셀이 유일한 경제 데이터 편집 원본이다. 실행용 팩 JSON은 이 파일과 전투 기반 파일(비경제: 캐릭터·액션·빌드·
  발동 기회 종류·전투 계수)에서 만들어지는 파생물이다.
- 표는 엑셀 표 이름(T_...)이나 시트 이름으로 찾고, 열은 머리글(한글 이름 또는 키)로 찾는다. 행 번호·셀 위치·
  자연어 문장·계산 열의 캐시는 의미 데이터로 읽지 않는다. 정렬·필터·숨김은 결과를 바꾸지 않는다(「순서」 열과
  키로 정렬한다).
- 빈칸은 미정, 0은 명시적 무지급이다. 입력 열의 수식은 오류다(계산 열은 무시).
- 모든 오류는 시트·셀·표·키·열·값·수정 방법과 함께 돌려준다.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections import OrderedDict, defaultdict

from . import flowplan
from .pack import CONDITION_TYPES, PackError, validate_pack
from .xlsx import SheetSpec, XlsxError, cell_ref, col_letter, read_book, write_book

FORMAT = "roadmap-workbook/1"
COMBAT_KEYS = ("stats", "slots", "opportunity_types", "actors", "actions", "builds", "party", "combat", "observation",
               "calendar", "provenance", "validation", "experiments")
CALC_VERSION = "workbook-compile/1"

# ---------------------------------------------------------------- 한글 선택지
KINDS = OrderedDict([("story", "스토리"), ("field", "필드 탐색"), ("mission", "반복 미션"), ("boss", "보스"),
                     ("optional", "선택 도전"), ("endgame", "엔드게임")])
WHENS = OrderedDict([("success", "매 성공"), ("first_success", "계정 첫 성공"), ("cycle_first_success", "회차 첫 성공"),
                     ("success_count_after", "n회 성공 후"), ("claim", "수령"),
                     ("activity_success", "투자 후 활동 성공"), ("manual_claim", "투자 후 모두 성공하면 수령")])
SOURCES = OrderedDict([("content", "활동"), ("claim", "별도 수령"), ("growth", "성장 효과")])
ITEM_CLASS = OrderedDict([("currency", "공용 재화"), ("material", "지역 재료"), ("progress", "누적 지표"),
                          ("item", "보유품")])
SCOPES = OrderedDict([("account", "계정"), ("character", "캐릭터")])
CLAIM_LIMITS = OrderedDict([("account_once", "계정 1회"), ("character_once", "캐릭터 1회"), ("period", "기간"),
                            ("cycle", "회차마다")])
GRANT_LIMITS = OrderedDict([("cycle_first_while_owned", "보유 중 회차 첫 성공"), ("cycle_once", "회차당 1회")])
AXES = OrderedDict([("equipment", "장비"), ("action", "액션"), ("skill", "스킬"), ("camp", "설비"), ("companion", "동료"),
                    ("long", "장기"), ("training", "훈련")])
NEED = OrderedDict([("required", "필수"), ("optional", "선택")])
CLASSIFY = OrderedDict([("plan", "계획 적용"), ("support", "보조 지급 허용"), ("own_rule", "독립 기준 필요"),
                        ("excluded", "의도적 제외"), ("unset", "미지정")])
EFFECT_KINDS = OrderedDict([("stat", "능력치"), ("mod", "액션 변형"), ("party", "동료"), ("equip", "장착 중 효과")])
DEADLINE_UNITS = OrderedDict([("play_minutes", "누적 분"), ("cycle_minutes", "회차 내 분"), ("sessions", "세션")])
COND_LABELS = OrderedDict([
    ("cleared", "콘텐츠 성공"), ("earned", "누적 획득"), ("balance", "보유량"), ("item", "보유품"),
    ("invested", "성장 완료"), ("level", "여정 레벨"), ("any", "하나 이상"), ("gear", "장비 보유"),
    ("item_level", "장비 레벨"), ("milestone", "사건 도달"), ("cycle", "회차 이상"), ("cycle_at_most", "회차 이하"),
    ("actor_unlocked", "캐릭터 해금"), ("learned", "액션 습득"), ("equipped_action", "액션 장착"),
    ("learned_count", "습득 수"), ("claimed", "수령함"), ("companion_assigned", "동료 배정"),
    ("mod_equipped", "변형 장착"), ("cleared_in_cycle", "이번 회차 성공"), ("play_minutes", "누적 플레이 분")])
COND_PARAMS = dict(CONDITION_TYPES)
COND_PARAMS["cycle_at_most"] = ("max",)


RUN_PERIOD = OrderedDict([("day", "하루"), ("week", "주")])


def _label_map(od):
    m = {}
    for k, v in od.items():
        m[k] = k
        m[v] = k
    return m


# ---------------------------------------------------------------- 표 규격
class Col:
    __slots__ = ("key", "label", "kind", "typ", "width", "note", "enum", "ref", "opt")

    def __init__(self, key, label, typ="str", kind="input", width=12, note="", enum=None, ref=None, opt=False):
        self.key, self.label, self.typ, self.kind, self.width, self.note = key, label, typ, kind, width, note
        self.enum, self.ref = enum, ref
        self.opt = opt                 # 48차: 값이 하나라도 있을 때만 쓰는 열(이전 판 원본의 서식·바이트를 그대로 둔다)


def C(*a, **k):
    return Col(*a, **k)


TABLES = OrderedDict()


def table(tid, sheet, title, cols, key=None, help="", opt=False):
    TABLES[tid] = {"id": tid, "sheet": sheet, "name": "T_" + tid, "title": title, "cols": cols, "key": key,
                   "help": help}
    if opt:
        TABLES[tid]["opt"] = True      # 51차: 행이 있을 때만 시트를 만든다(이전 판 원본의 시트 목록·바이트를 그대로 둔다)


# 47차: 자료 상태(공식 확인 / 가정 적용 / 일부 확인 / 추가 입력 필요 / 계산 불가 / 적용 범위 외)
DATA_STATUS = OrderedDict([("official", "공식 확인"), ("assumed", "가정 적용"), ("partial", "일부 확인"),
                           ("needs_input", "추가 입력 필요"), ("blocked", "계산 불가"), ("out_of_scope", "적용 범위 외"),
                           ("fixture", "검산 입력")])
CONV_KINDS = OrderedDict([("exchange", "교환"), ("craft", "제작"), ("dismantle", "분해"), ("open", "상자 개봉"),
                          ("sell", "판매"), ("buy", "구매")])
FAIL_RESULT = OrderedDict([("keep", "단계 유지"), ("down", "1단계 하락"), ("reset", "초기 단계로")])
CONV_TRIGGER = OrderedDict([("need", "부족할 때"), ("always", "보유하면 바로"), ("off", "사용 안 함")])
PERIODS = OrderedDict([("day", "매일"), ("week", "매주"), ("none", "기간 없음")])
CMP_OP = OrderedDict([("ge", "이상"), ("le", "이하"), ("eq", "같음")])      # 48차 평가 기준의 비교 연산
ORDER = C("order", "순서", "int", width=6, note="정렬·필터와 무관한 계산 순서(작은 수 먼저)")
EXTRA = C("extra", "기타(JSON)", "json", width=18, note="표에 열이 없는 고급 설정(비우면 없음)")

table("info", "기본정보", "기본 정보 · 파일 버전", [
    C("field", "항목", kind="key", width=22), C("value", "값", width=60), C("desc", "설명", kind="calc", width=50)],
    key="field", help="서식 버전·게임·데이터 버전·전투 기반 파일과 해시·부모 버전·담당·변경 이유")
table("roadmap", "로드맵", "성장 로드맵 · 한 행 = 기획 단계", [
    C("key", "단계 키", kind="key", width=10), ORDER, C("cycle", "회차", "int", width=6),
    C("level", "기획 레벨", width=9), C("name", "단계 이름", width=26), C("act", "ACT", "int", width=5),
    C("region", "지역", ref="regions", width=10), C("minutes", "회차 내 목표 분", "num", width=9),
    C("event", "기준 사건", ref="milestones", width=9), C("intent", "의도", width=34),
    C("observe", "관찰 이유", width=30), C("choice", "달라지는 선택", width=30),
    C("days", "예상 경과 일수", "num", width=8, note="가정(표시용). 실행에는 쓰지 않는다"),
    C("repeat", "새 반복 콘텐츠", width=30), C("systems", "신규 성장 시스템", width=30),
    C("invest", "투자 가능 단계", width=24), C("supply", "주요 공급 재화", width=36), C("sink", "주요 소비 재화", width=36),
    C("policy", "콘텐츠 보상 정책", width=30), C("memo", "성장 메모", width=30),
    # 48차 첫 회차 템포: 한 행 = 챕터(진행 구간). 시작·종료는 실제 사건으로만 판정한다
    C("act_name", "ACT 이름", width=16, opt=True),
    C("enter", "시작 이벤트", ref="milestones", width=10, opt=True, note="사건 키. 비우면 앞 챕터의 종료 이벤트(첫 행은 시작 시각 0)"),
    C("exit", "종료 이벤트", ref="milestones", width=10, opt=True, note="사건 키. 이 사건이 일어난 시각이 실제 챕터 종료"),
    C("plan_end", "계획 누적 분(챕터 종료)", "num", width=10, opt=True, note="기획 입력. 실제 진행에는 쓰지 않는다"),
    C("win_from", "허용 시간대 시작 분", "num", width=9, opt=True, note="실제 챕터 종료의 허용 범위(기획 입력)"),
    C("win_to", "허용 시간대 끝 분", "num", width=9, opt=True),
    C("activities", "주요 활동", width=34, opt=True),
    C("gate_view", "실제 해금 조건(파생)", kind="calc", width=40, opt=True),
    C("plan_basis", "계획 근거", width=34, opt=True),
    C("goals_view", "성장 목표(파생)", kind="calc", width=36), C("contents_view", "소개 콘텐츠(파생)", kind="calc", width=36)],
    key="key", help="기획 단계는 사건(P00~P11)·ACT와 분리한다. 소개 단계를 옮겨도 실제 진입 조건은 콘텐츠 표에서만 바뀐다")
table("goals", "성장목표", "성장 목표 · 목표 키 × 단계 × 대상", [
    C("key", "목표 키", kind="key", width=12), ORDER, C("stage", "로드맵 단계", ref="roadmap", width=9),
    C("label", "목표 표시명", width=8), C("name", "목표 이름", width=30), C("scope", "대상", enum=SCOPES, width=7),
    C("actor", "캐릭터", ref="actors", width=12), C("axis", "축", enum=AXES, width=6), C("need", "필수·선택", enum=NEED, width=7),
    C("cycle", "회차", "int", width=5), C("population", "모집단", width=8), C("group", "비교군 묶음", width=12),
    C("groups", "대상 그룹", "list", width=18, note="쉼표로 여러 그룹. 비우면 모든 표본이 대상"),
    C("target_kind", "목표 종류", enum=OrderedDict([("stat", "능력치"), ("conditions", "조건")]), width=8),
    C("stat", "능력치", width=8), C("lines", "계통", "list", width=12), C("min", "최소", "num", width=6),
    C("deadline_unit", "마감 단위", enum=DEADLINE_UNITS, width=9), C("deadline", "마감 값", "num", width=7),
    C("required", "필요 성장", "list", ref="growth", width=30), C("target_rate", "목표 달성률", "num", width=8),
    C("delay_max", "허용 지연(분)", "num", width=8), C("stock_min", "잔고 하한", "num", width=7),
    C("stock_max", "잔고 상한", "num", width=7), C("purpose", "목적", width=20),
    # 48차 성장 기준(평가 전용): 이 열은 플레이어 행동·재화 흐름에 쓰지 않는다. 기준 성장치 = 「최소」, 목표 누적 분 = 「마감 값」
    C("measure", "측정 대상", width=18, opt=True, note="성장대상 표의 대상 키 / 성장 표의 성장 키 / 사건 키 / level(레벨)"),
    C("unit", "측정 단위", width=8, opt=True, note="단계·보유·랭크·레벨·충족"),
    C("op", "비교 연산", enum=CMP_OP, width=7, opt=True),
    C("bundle", "목표 묶음", width=12, opt=True, note="같은 챕터의 같은 묶음은 한 표본에서 동시에 충족한 첫 시각을 잰다"),
    C("p90_max", "허용 P90 분", "num", width=8, opt=True, note="비우면 미설정(실제 P90은 그래도 계산)"),
    C("p95_max", "허용 P95 분", "num", width=8, opt=True), C("basis", "근거", width=34, opt=True), EXTRA],
    key="key", help="조건 종류 목표의 조건은 「조건」 표(대상 표=goals, 칸=target)에 한 행씩")
TABLES["play_goals"] = dict(TABLES["goals"], id="play_goals", sheet="행동목표", name="T_play_goals",
                           title="행동 목표 · 플레이어가 무엇을 향해 플레이하는가(관측 목표와 분리)",
                           help="부족분 모으기·마감 압박·회차 전환 대기는 이 표만 본다. 성장목표(관측)를 바꿔도 플레이는 바뀌지 않는다. "
                                "조건 종류 목표의 조건은 「조건」 표(대상 표=play_goals, 칸=target)")
table("items", "품목", "품목 · 재화·재료·누적 지표·보유품", [
    C("key", "품목 키", kind="key", width=14), ORDER, C("name", "이름", width=14),
    C("cls", "분류", enum=ITEM_CLASS, width=9), C("unit", "단위", width=5), C("origin", "생산 지역", ref="regions", width=10),
    C("role", "용도", width=40), C("spendable", "소비 가능", "bool", width=7), C("scope", "보유 범위", enum=SCOPES, width=7),
    C("cap", "보유 한도", "int", width=7), C("first_stage", "첫 허용 단계", ref="roadmap", width=8),
    C("carry", "이월", width=8), C("dup", "중복 처리", width=10),
    C("sources_view", "주 공급처(파생)", kind="calc", width=30), C("uses_view", "주 소비처(파생)", kind="calc", width=30), EXTRA],
    key="key")
table("regions", "지역", "지역", [C("key", "지역 키", kind="key", width=8), ORDER, C("name", "이름", width=14)], key="key")
table("milestones", "사건", "진행 사건(P00~) · 실제 사건 조건", [
    C("key", "사건 키", kind="key", width=8), ORDER, C("name", "이름", width=24), C("region", "지역", ref="regions", width=8)],
    key="key", help="도달 조건은 「조건」 표(대상 표=milestones, 칸=when)")
table("contents", "콘텐츠", "콘텐츠 · 편성", [
    C("key", "콘텐츠 키", kind="key", width=16), ORDER, C("name", "이름", width=18), C("kind", "유형", enum=KINDS, width=9),
    C("region", "지역", ref="regions", width=8), C("act", "ACT", "int", width=5),
    C("stage", "소개 단계", ref="roadmap", width=8), C("min_cycle", "최소 회차", "int", width=6),
    C("max_cycle", "최대 회차", "int", width=6), C("success_min", "성공 분", "num", width=6),
    C("fail_min", "실패 분", "num", width=6), C("profile", "전투 프로필", ref="profiles", width=16),
    C("cycle_reset", "회차 초기화", "bool", width=7), C("optional", "선택 콘텐츠", "bool", width=7),
    C("purpose", "플레이 목적", width=26), C("reward_role", "보상 역할", width=24), C("alt_source", "대체 공급처", width=18),
    C("entry_view", "진입 조건(파생)", kind="calc", width=26), EXTRA],
    key="key", help="진입 조건은 「조건」 표(대상 표=contents, 칸=unlock). 최소 회차는 여기서만 입력")
table("profiles", "전투프로필", "전투 프로필 · 새 콘텐츠는 기존 프로필을 참조하거나 새 프로필을 만든다", [
    C("key", "프로필 키", kind="key", width=16), ORDER, C("name", "이름", width=18),
    C("interrupt", "방해 확률", "num", width=7), C("pattern", "패턴", width=8)],
    key="key")
table("rewards", "지급표", "지급표 · 한 규칙·한 품목씩", [
    C("rule", "규칙 키", kind="key", width=26), ORDER, C("source", "출처 종류", enum=SOURCES, width=8),
    C("source_key", "출처 키", width=18), C("event", "지급 사건", enum=WHENS, width=14), C("n", "n회", "int", width=5),
    C("item", "품목", ref="items", width=12), C("qty", "수량", "int", width=6),
    C("contents", "자격 활동", "list", ref="contents", width=18), C("region", "수령 지역", ref="regions", width=8),
    C("limit", "한도", enum=GRANT_LIMITS, width=12), C("classify", "정책 분류", enum=CLASSIFY, width=11),
    C("policy", "적용 정책", width=8), C("exception", "예외 키", width=8), C("basis", "근거", width=28),
    C("source_view", "출처 이름(파생)", kind="calc", width=16), C("rule_extra", "규칙 기타(JSON)", "json", width=14),
    C("chance", "지급 확률", "num", width=7, note="0~1. 비우면 1(항상 지급). 성공했을 때 이 확률로 지급")],
    key=None, help="같은 규칙 키의 여러 행 = 한 규칙의 여러 품목. 보유품은 수량 1")
table("claims", "별도수령", "별도 수령 · 자격과 실제 수령을 나눈다", [
    C("key", "수령 키", kind="key", width=16), ORDER, C("name", "이름", width=28),
    C("limit", "한도", enum=CLAIM_LIMITS, width=9), C("site_region", "현지 수령 지역", ref="regions", width=9),
    C("earn_on", "자격 활동", "list", ref="contents", width=16), EXTRA],
    key="key", help="수령 조건은 「조건」 표(대상 표=claims, 칸=requires), 지급 품목은 지급표(출처 종류=별도 수령)")
table("growth", "성장", "성장 · 투자", [
    C("key", "성장 키", kind="key", width=26), ORDER, C("name", "이름", width=20), C("scope", "소유", enum=SCOPES, width=7),
    C("actor", "캐릭터", ref="actors", width=12), C("axis", "축", enum=AXES, width=6), C("slot", "슬롯", width=10),
    C("makes_gear", "만드는 장비", ref="gear", width=10), C("teaches", "배우는 액션", "list", width=22),
    C("effect_text", "효과 설명", width=34), C("metric", "관측 지표", width=24), EXTRA],
    key="key", help="조건=「조건」 표(growth/requires), 비용=「성장비용」, 능력치·액션 변형=「성장효과」")
table("costs", "성장비용", "성장 비용 · 성장 × (단계) × 품목", [
    C("growth", "성장 키", kind="key", ref="growth", width=26), ORDER, C("item", "품목", ref="items", width=12),
    C("qty", "수량", "int", width=6), C("growth_view", "성장 이름(파생)", kind="calc", width=20),
    C("stage", "단계", "int", width=6, note="성장 대상(성장대상 표)의 단계 비용이면 단계 번호. 비우면 단발 성장(성장 표)의 비용")],
    key=None, help="단발 성장은 성장 키 = 성장 표의 키. 반복 성장은 성장 키 = 성장대상 표의 대상 키 + 단계. 한 단계에 여러 품목은 여러 행")
table("effects", "성장효과", "성장 효과 · 능력치·액션 변형·동료", [
    C("growth", "성장 키", kind="key", ref="growth", width=26), ORDER,
    C("kind", "효과 종류", enum=EFFECT_KINDS, width=9), C("stat", "능력치", width=8), C("line", "계통", width=12),
    C("value", "값", "num", width=5), C("gear", "장비", ref="gear", width=10), C("action", "액션", width=20),
    C("mod_kind", "변형 구분", width=9), C("effect", "변형 효과", width=12), C("trigger", "발동", width=12),
    C("window", "허용 구간", "int", width=7), C("resource", "자원", width=8), C("param", "변수", width=12),
    C("condition", "추가 조건", width=14), C("group", "동시 장착 그룹", width=20), EXTRA], key=None)
GROWTH_CLASS = OrderedDict([("enhance", "장비 강화"), ("skill", "스킬 레벨"), ("option", "장비 옵션"), ("gem", "보석"),
                            ("other", "기타")])
CARRY = OrderedDict([("keep", "유지"), ("reset", "초기화")])
FARMING = OrderedDict([("existing", "기존 플레이 방식"), ("include_new", "신규 성장까지 고려")])
# 42차: 실험 조건의 추가 성장(신규 성장 시스템) 고정 방식. 조건 키·이름으로 분기하지 않는다
GROWTH_MODE = OrderedDict([("none", "추가 성장 없음"), ("selected", "선택한 성장만"), ("source", "원본의 활성 설정 사용")])
table("growth_systems", "성장시스템", "성장 시스템 · 투자 결과가 성장 상태로 남는 시스템(전투 기능은 시스템이 아님)", [
    C("key", "시스템 키", kind="key", width=14), ORDER, C("name", "이름", width=14),
    C("cls", "성장 분류", enum=GROWTH_CLASS, width=9), C("scope", "보유 범위", enum=SCOPES, width=8),
    C("enabled", "활성", "bool", width=5, note="N이면 이 시스템의 단계는 실행 팩에 들어가지 않는다(소비 0)"),
    C("inv_order", "투자 순서", "int", width=7, note="신규 성장끼리의 구매 순서(작은 수 먼저). 기존 성장 정산 뒤에 산다"),
    C("carry", "회차 승계", enum=CARRY, width=7, note="다음 회차 진입 때 단계 유지 또는 초기화"),
    C("effects_on", "성능 효과 적용", "bool", width=8, note="N이면 성장효과 표의 효과를 넣지 않는다(경제 영향만 관측)"),
    C("desc", "설명", width=40), EXTRA],
    key="key", help="해금 조건은 「조건」 표(대상 표=growth_systems, 칸=unlock). 경제 실험용 가설 데이터는 설명에 표시")
table("growth_targets", "성장대상", "성장 대상 · 실제로 투자하는 무기 슬롯·스킬·옵션 슬롯", [
    C("key", "대상 키", kind="key", width=18), ORDER, C("system", "성장 시스템", ref="growth_systems", width=14),
    C("name", "이름", width=18), C("actor", "소유 캐릭터", ref="actors", width=12, note="비우면 지금 조작하는 캐릭터마다 따로"),
    C("slot", "장비 부위·스킬", width=14), C("start", "초기 단계", "int", width=7), C("max", "최대 단계", "int", width=7),
    C("equip", "장착 여부", width=10), C("swap", "교체·승계 규칙", width=24),
    C("gear", "강화하는 장비", ref="gear", width=12, opt=True, note="이 장비를 갖고 있을 때만 투자(교체로 사라지면 이 대상의 단계도 끝난다)"),
    C("stop", "행동 목표 단계", "int", width=8, opt=True,
      note="플레이어가 이 단계까지만 투자(플레이 규칙). 평가 기준(성장목표)과 따로 둔다. 비우면 최대 단계까지"),
    C("unit", "측정 단위", width=8, opt=True), EXTRA],
    key="key", help="한 시스템에 대상이 여러 개(스킬 50종이면 대상 50개). 대상마다 초기~최대 단계를 반복 투자")
table("growth_stages", "성장단계", "성장 단계 · 대상의 다음 단계와 투자 가능 시점", [
    C("target", "대상 키", kind="key", ref="growth_targets", width=18), C("stage", "단계", "int", width=6), ORDER,
    C("label", "단계 이름", width=10), C("minutes", "투자 가능 분", "num", width=9,
                                         note="누적 플레이 분. 이 시각이 지난 뒤 첫 정산에서 비용을 확인하고 결제"),
    C("apply", "적용 조건", width=16), C("note", "메모", width=24),
    C("free", "무료", "bool", width=5, note="Y = 비용 없이 결제하는 단계(명시적 무료). 비우면 성장비용 표의 비용이 필요"),
    C("rate", "성공 확률", "num", width=7, note="47차: 0~1. 비우면 1(항상 성공). 실패해도 비용은 쓴다"),
    C("fail", "실패 결과", enum=FAIL_RESULT, width=9, note="47차: 비우면 단계 유지. 하락·초기화는 이미 오른 단계를 되돌린다"),
    C("status", "자료 상태", enum=DATA_STATUS, width=10),
    C("makes_gear", "만드는 장비", ref="gear", width=12, opt=True, note="투자에 성공하면 이 장비를 갖는다(제작·교체)"),
    C("consumes_gear", "재료로 쓰는 장비", ref="gear", width=12, opt=True, note="보유해야 투자할 수 있고 성공하면 사라진다"),
    C("after_fail", "연속 실패 뒤 성공 확률", "list", width=16, opt=True,
      note="1번·2번·3번… 연속 실패한 뒤의 성공 확률(0~1, 쉼표). 더 실패하면 마지막 값. 성공하면 처음 확률로 돌아간다. 예: 0.37, 0.4, 1")],
    key=None, help="비용은 「성장비용」(성장 키=대상 키, 단계), 효과는 「성장효과」(성장 키=대상 키@단계), 추가 조건은 「조건」(growth_stages, 대상 키@단계, requires)")
table("conditions", "조건", "조건 · 문장을 다시 파싱하지 않는 구조화 조건", [
    C("owner", "대상 표", width=10), C("owner_key", "대상 키", width=24), C("field", "칸", width=9),
    C("seq", "순번", "int", width=5), C("parent", "상위 순번", "int", width=6),
    C("type", "조건 종류", enum=COND_LABELS, width=12), C("ref", "참조", width=22), C("value", "값", "num", width=6),
    C("view", "설명(파생)", kind="calc", width=30)], key=None,
    help="같은 칸의 행은 모두 충족(AND). 「하나 이상」 행 아래(상위 순번)의 행은 그중 하나(OR)")
table("gear", "장비", "장비", [
    C("key", "장비 키", kind="key", width=12), ORDER, C("name", "이름", width=14), C("slot", "부위", width=9),
    C("ilvl", "아이템 레벨", "int", width=7), C("tier", "티어", "int", width=5), C("stat", "능력치", width=8),
    C("line", "계통", width=9), C("value", "값", "num", width=5), EXTRA], key="key")
table("levels", "레벨", "여정 레벨 · 누적 경험치", [
    C("level", "레벨", "int", kind="key", width=6), C("xp", "누적 경험치", "int", width=10)], key="level")
table("cohorts", "플레이조건", "플레이 조건 · 비교군", [
    C("key", "비교군 키", kind="key", width=12), ORDER, C("label", "이름", width=12),
    C("profile", "숙련도", width=8), C("session", "세션 분", "num", width=7)], key="key")
table("settings", "설정", "엔진 설정(고급) · JSON 값", [
    C("field", "설정 키", kind="key", width=30), C("value", "값(JSON)", "json", width=70), C("desc", "설명", kind="calc", width=30)],
    key="field")
table("pol_types", "유형정책", "유형 정책 · 유형의 목표와 역할", [
    C("key", "유형", kind="key", enum=KINDS, width=9), C("name", "이름", width=10), C("goal", "목표", width=34),
    C("guide", "지급 방침", width=40), C("avoid", "금지·주의", width=34), C("metric", "지표", width=24),
    C("target", "목표값", width=24)], key="key")
table("pol_stages", "정책단계", "정책 단계(지역)", [
    C("key", "단계 키", kind="key", width=8), C("name", "이름", width=10), C("region", "지역 이름", width=12),
    C("goal", "목표", width=40)], key="key")
table("pol_plans", "정책계획", "정책 계획 · 권장·허용 수량", [
    C("key", "계획 키", kind="key", width=8), ORDER, C("kind", "유형", enum=KINDS, width=9),
    C("region", "단계", width=6), C("goal", "목표", width=26), C("focus", "품목", ref="items", width=10),
    C("when", "지급 시점", enum=WHENS, width=12), C("min", "최소", "num", width=5), C("max", "최대", "num", width=5),
    C("forbid", "금지", "bool", width=5), C("note", "근거", width=30), C("ids", "대상 콘텐츠", "list", ref="contents", width=26),
    C("bindings", "연결 규칙", width=30), EXTRA], key="key")
table("alloc", "배분계획", "배분 계획 · 목표 묶음 × 구간 × 품목 × 공급처", [
    C("bundle", "목표 묶음", width=10), C("segment", "구간(단계)", ref="roadmap", width=8),
    C("item", "품목", ref="items", width=10), C("supplier", "공급처", ref="contents", width=16),
    C("role", "역할", width=12), C("weight", "비중", "num", width=6), C("fixed", "고정 수량", "int", width=7),
    C("reserve", "예비량", "int", width=6), C("reclaim", "회수할 기존 지급", "int", width=8), C("note", "메모", width=24)],
    key=None)
table("exceptions", "예외변경", "예외·변경 기록", [
    C("key", "변경 키", kind="key", width=10), C("target", "대상 행", width=24), C("base_version", "기준 버전", width=9),
    C("before", "전", width=8), C("after", "후", width=8), C("reason", "허용 사유", width=30), C("reviewer", "검토자", width=8),
    C("expires", "만료일", width=10), C("recheck", "재검토 조건", width=20)], key="key")


table("invest_policies", "투자정책", "투자 정책 · 성장 구매와 파밍 방식", [
    C("key", "정책 키", kind="key", width=14), ORDER, C("name", "이름", width=20),
    C("farming", "신규 성장 파밍", enum=FARMING, width=14,
      note="기존 플레이 방식 = 신규 성장 비용을 모으려고 따로 파밍하지 않음"),
    C("systems", "신규 성장 순서", "list", ref="growth_systems", width=30, note="비우면 성장시스템 표의 투자 순서"),
    C("timing", "투자 시점", enum=OrderedDict([("immediate", "즉시"), ("reserve", "상위 비용 보호")]), width=10),
    C("desc", "설명", width=40)], key="key")
table("experiments", "실험조건", "실험 조건 · 한 행 = 한 경우(기준 원본에서 독립 파생)", [
    C("key", "조건 키", kind="key", width=12), ORDER, C("set", "실험 묶음", width=14), C("name", "이름", width=28),
    C("prod", "생산 조건", width=20), C("cons", "소비 조건", width=24), C("desc", "설명", width=30),
    C("growth", "추가 성장", enum=GROWTH_MODE, width=14,
      note="추가 성장 없음 / 선택한 성장만 / 원본의 활성 설정 사용. 비우면 원본의 활성 설정(41차 파일 호환)"),
    C("systems", "선택 성장", "list", ref="growth_systems", width=30, note="「선택한 성장만」일 때 켤 성장 시스템 키"),
    C("parent", "부모 조건", width=12, opt=True, note="견주는 바탕 조건의 키. 두 조건의 변수 차이가 이 조건이 바꾼 것이다")],
    key="key", help="변수는 「실험변수」 표(조건 키별 여러 행). 웹에서 조합 생성도 할 수 있다")
table("exp_vars", "실험변수", "실험 변수 · 조건 키 × 변수", [
    C("exp", "조건 키", kind="key", ref="experiments", width=12), C("seq", "순번", "int", width=5),
    C("var", "변수", width=16), C("target", "대상", width=20), C("item", "품목", width=12),
    C("stage", "단계", "int", width=6), C("value", "값", width=24)], key=None)
table("obs_times", "관측시간", "관측 시간 · 결과를 읽는 누적 플레이 분", [
    C("minutes", "누적 분", "num", kind="key", width=8), C("label", "이름", width=14)], key="minutes")

table("start_stock", "초기보유", "초기 보유 재고 · 시각 0의 기초 잔고(생산으로 세지 않는다)", [
    C("item", "품목", kind="key", ref="items", width=16), C("qty", "수량", "int", width=9),
    C("status", "자료 상태", enum=DATA_STATUS, width=10), C("basis", "근거", width=40)],
    key="item", help="콘텐츠 지급이 아니라 시작 상태다. 결과의 「초기 보유량」으로 따로 보인다")
table("conversions", "교환제작", "교환·제작·분해·상자 개봉 · 반복 가능한 변환(한 행 = 한 변환)", [
    C("key", "변환 키", kind="key", width=22), ORDER, C("name", "이름", width=30),
    C("kind", "종류", enum=CONV_KINDS, width=8), C("trigger", "실행 시점", enum=CONV_TRIGGER, width=9,
                                                note="부족할 때 = 성장 비용이 모자랄 때만 / 보유하면 바로 = 상자 개봉처럼 즉시"),
    C("limit_count", "한도 횟수", "int", width=7), C("limit_period", "한도 기간", enum=PERIODS, width=8),
    C("rolls", "뽑기 횟수", "int", width=7, note="확률 결과를 한 번 실행에 몇 번 뽑는지(비우면 1)"),
    C("status", "자료 상태", enum=DATA_STATUS, width=10), C("basis", "근거", width=36), EXTRA],
    key="key", help="입력·출력·확률 결과는 「교환제작줄」 표. 출처가 바뀌어도 거래는 원장에 교환 유입·지출로 남는다")
table("conv_lines", "교환제작줄", "교환·제작 줄 · 변환 × 입력/출력/확률 결과", [
    C("conv", "변환 키", kind="key", ref="conversions", width=22), C("side", "구분", enum=OrderedDict(
        [("in", "입력"), ("out", "출력"), ("draw", "확률 결과")]), width=8),
    C("item", "품목", ref="items", width=16), C("qty", "수량", "int", width=8),
    C("chance", "확률", "num", width=7, note="확률 결과 줄만: 0~1. 한 번 뽑을 때 결과 하나"),
    C("basis", "근거", width=30)], key=None)


# 51차: 전투 입장 능력치 · 룬·쿠폰 같은 대체 지급 · 규칙마다의 근거
EVIDENCE = OrderedDict([("OFFICIAL", "공식 공지·가이드"), ("MANUAL_QA", "직접 확인"), ("COMMUNITY", "커뮤니티 글"),
                        ("ASSUMPTION", "가정"), ("UNVERIFIED", "미확인")])
table("entry", "입장능력치", "입장 능력치 · 전투 × 능력치(최소값)", [
    C("content", "콘텐츠", kind="key", ref="contents", width=16), ORDER, C("stat", "능력치", width=10),
    C("min", "최소값", "num", width=10, note="장비 강화 등 지금 장착 상태의 합과 견준다. 기간 효과·상태 효과는 넣지 않는다"),
    C("use", "입장 판정에 씀", "bool", width=10, note="N = 최소값은 공식이지만 내 능력치를 셀 자료가 없어 표시만 한다"),
    C("status", "근거 상태", enum=EVIDENCE, width=12), C("basis", "근거", width=50)], key=None, opt=True,
    help="입장하려는 순간마다 다시 센다. 모자라면 들어갈 수 없고 보상도 없다")
table("alt_pay", "대체지급", "대체 지급 · 룬·쿠폰으로 강화 비용이나 확률을 바꾸는 방식", [
    C("plan", "방식 키", kind="key", width=16), ORDER, C("name", "방식 이름", width=30),
    C("growth", "성장 키", ref="growth", width=22, note="성장대상 표의 대상 키"), C("stage", "단계", "int", width=6, note="이 단계로 올릴 때 쓴다"),
    C("item", "품목", ref="items", width=16, note="룬·쿠폰"), C("qty", "수량", "int", width=6),
    C("cost", "원래 비용도 냄", "bool", width=10, note="Y = 원래 강화 비용 1회분을 함께 낸다"),
    C("rate", "성공 확률", "num", width=8), C("status", "근거 상태", enum=EVIDENCE, width=12), C("basis", "근거", width=50)], key=None, opt=True,
    help="설정 policies.alt_plan에 적은 방식 하나만 쓴다(none = 쓰지 않음). 구매는 교환제작 표에서 한다")
table("aid", "강화보조재", "강화 보조재 · 시도마다 함께 넣어 성공 확률을 더하는 품목", [
    C("plan", "방식 키", kind="key", width=16), ORDER, C("name", "방식 이름", width=30),
    C("growth", "성장 키", ref="growth", width=22, note="성장대상 표의 대상 키"), C("stage", "단계", "int", width=6, note="이 단계로 올릴 때 쓴다"),
    C("item", "품목", ref="items", width=16), C("qty", "수량", "int", width=6, note="시도 한 번에 넣는 수"),
    C("add", "더하는 확률", "num", width=10, note="지금 확률(실패 보너스 포함)에 더한다. 0.03 = 3%p, 합은 100%까지"),
    C("fails", "실패 횟수부터", "int", width=8, note="연속으로 이만큼 실패한 뒤의 시도부터 넣는다. 비우면 첫 시도부터"),
    C("rank", "재료 순위", "int", width=8, note="같은 단계에 여러 재료를 적었을 때 큰 수를 먼저 쓴다. 한 시도에는 한 종류만 넣는다. 비우면 1"),
    C("drop_item", "대체 품목", ref="items", width=16, note="이 재료를 넣으면 원래 비용에서 빼는 품목. 비우면 원래 비용에 더해 넣는다"),
    C("drop_qty", "대체 수량", "int", width=8, note="원래 비용에서 빼는 수"),
    C("short", "부족할 때", enum=OrderedDict([("base", "그냥 시도"), ("lower", "낮은 순위 재료"), ("wait", "구할 때까지 대기")]), width=14, note="비우면 그냥 시도"),
    C("cap", "현재 강화 상한", "int", width=8, note="지금 강화 수치가 이보다 높으면 쓸 수 없다. 14 = 현재 +14(목표 +15)까지"),
    C("status", "근거 상태", enum=EVIDENCE, width=12), C("basis", "근거", width=50)], key=None, opt=True,
    help="설정 policies.alt_plan에 적은 방식 하나만 쓴다. 시도 직전에 남는 재료로 만들 수 있을 때 넣는다. 없을 때의 행동은 「부족할 때」 칸이 정한다(비우면 기다리지 않고 그냥 시도). 이미 100%인 시도에는 넣지 않는다")
table("runs", "출정횟수", "출정 횟수 · 전투마다 기간당 이길 수 있는 횟수와 허가증", [
    C("content", "콘텐츠", kind="key", ref="contents", width=16), ORDER, C("count", "성공 횟수", "int", width=8, note="기간마다 허가증 없이 이길 수 있는 횟수(공식 문구 「전투 성공 제한」)"),
    C("period", "기간", enum=RUN_PERIOD, width=8), C("permit", "허가증 품목", ref="items", width=18, note="횟수를 넘겨 이길 때 1개를 낸다. 비우면 더 들어갈 수 없다"),
    C("status", "근거 상태", enum=EVIDENCE, width=12), C("basis", "근거", width=50)], key=None, opt=True,
    help="표에 없는 전투는 횟수 제한이 없다. 보상 한도(지급표)와 따로 센다")
table("evidence", "근거표", "규칙 근거 · 한 행 = 규칙 하나", [
    C("key", "규칙 키", kind="key", width=16), ORDER, C("name", "규칙", width=40), C("route", "적용 경로", width=12),
    C("patch", "패치", width=12), C("valid", "유효 기간", width=24), C("url", "출처 URL", width=46), C("title", "표·문단 제목", width=36),
    C("value", "근거값", width=34), C("unit", "단위", width=8), C("status", "근거 상태", enum=EVIDENCE, width=12),
    C("why", "빈칸·가정의 사유", width=50), C("run_key", "실행 키", width=34),
    C("fires", "발동 집계 키", "list", width=30, note="결과의 규칙 발동 수를 셀 거래 출처·상태 전이. 끝의 *는 앞부분이 같은 모든 키. 비우면 세지 않는다(시험으로 확인)"),
    C("test", "시험", width=44), C("impact", "영향 범위", width=40)], key="key", opt=True,
    help="미확인 값은 빈칸으로 두고 사유를 적는다. 0원·100%·무조건 통과로 바꾸지 않는다")


# 52차: 콘텐츠별 재화 정책. 문장과 허용 범위를 적어 두면 원본의 지급·비용으로 지키는지 판정한다(실행 값은 바꾸지 않는다)
POLICY_NATURE = OrderedDict([("FACT", "공식 문구·수치"), ("READ", "공식 수치에서 읽은 규칙"), ("PLAN", "기획 기준(가정)"), ("GAP", "자료 없음(모델에서 뺌)")])
table("flow_policy", "재화정책", "콘텐츠별 재화 정책 · 한 행 = 콘텐츠 묶음 × 재화 규칙 하나", [
    C("key", "정책 키", kind="key", width=16), ORDER, C("group", "콘텐츠 묶음", width=20), C("contents", "대상 콘텐츠", "list", ref="contents", width=26, note="비우면 재화 전체"),
    C("items", "재화", "list", ref="items", width=26, note="여러 개면 하나씩 판정한다. 비우면 횟수만 본다"), C("role", "역할", enum=flowplan.ROLES, width=10),
    C("text", "정책", width=54), C("check", "판정 기준", enum=flowplan.CHECKS, width=22), C("lo", "최소", "num", width=9), C("hi", "최대", "num", width=9),
    C("nature", "정책의 성격", enum=POLICY_NATURE, width=20), C("basis", "근거", width=50)], key="key", opt=True,
    help="허용 범위는 결과를 보기 전에 적는다. 어긋나면 화면에 그대로 보이고 지급·비용은 자동으로 고치지 않는다")


# 공식 값이 없는 칸의 실험 가정. 「적용값」을 적으면 「가정적용위치」가 가리키는 칸이 모두 바뀌고, 비우면 기준값이다
ASSUME_CALC = OrderedDict([("value", "값 그대로"), ("cap_div", "상한 ÷ 값(내림, 최소 1)"), ("item", "품목 이름")])
table("assumptions", "가정값", "실험 가정값 · 공식 값이 아닌 칸(적용값을 비우면 기준값으로 되돌아간다)", [
    C("key", "가정 키", kind="key", width=22), ORDER, C("name", "가정", width=46), C("unit", "단위", width=8),
    C("value", "적용값", width=14, note="바꿀 때만 적는다. 비우면 기준값"), C("base", "기준값", width=14), C("low", "낮음", width=12),
    C("high", "높음", width=12), C("why", "근거", width=60), C("scope", "적용 범위", width=36),
    C("editable", "변경 가능", "bool", width=8)],
    key="key", help="공식 값은 이 표에 없다. 웹 실험에서는 변수 「가정값」으로 같은 칸들을 바꾼다")
table("assumption_links", "가정적용위치", "가정 적용 위치 · 가정 키 × 바뀌는 칸", [
    C("assume", "가정 키", kind="key", ref="assumptions", width=22), C("var", "변수", width=16), C("target", "대상", width=24),
    C("item", "품목", width=16), C("stage", "단계", "int", width=6), C("calc", "계산", enum=ASSUME_CALC, width=20),
    C("cap", "상한", "num", width=8)], key=None)
table("loot", "전리품", "전리품 · 공식 목록에는 있으나 수량·확률이 공개되지 않은 획득처", [
    C("content", "콘텐츠", kind="key", ref="contents", width=16), C("group", "공식 구분", width=26),
    C("item", "품목", width=16), C("item_name", "품목 이름", width=30),
    C("qty", "가정 수량", "int", width=8, note="수량과 확률을 모두 적으면 지급에 쓴다"),
    C("chance", "가정 확률", "num", width=8, note="0~1"),
    C("limit_count", "한도 횟수", "int", width=8, note="비우면 그 콘텐츠의 완수 보상 한도와 같다"),
    C("limit_period", "한도 기간", enum=PERIODS, width=8), C("basis", "근거", width=36)],
    key=None, help="비워 두면 지급하지 않는다(값을 지어내지 않음). 웹 실험에서는 변수 「전리품 가정」으로 적는다")


# ---------------------------------------------------------------- 오류
class WorkbookError(Exception):
    def __init__(self, errors):
        super().__init__(errors[0]["message"] if errors else "엑셀 검증 실패")
        self.errors = errors


class _Errs:
    def __init__(self):
        self.items = []

    def add(self, msg, tid=None, cell=None, key=None, col=None, value=None, fix=None, severity="error", affects=None):
        t = TABLES.get(tid) or {}
        self.items.append({"severity": severity, "message": msg, "table": t.get("title"), "table_id": tid,
                           "sheet": t.get("sheet"), "cell": cell, "key": key,
                           "column": col, "value": None if value is None else str(value)[:80],
                           "fix": fix or "엑셀 원본에서 이 칸의 값을 고친 뒤 다시 올리세요",
                           "affects": affects or []})

    def errors(self):
        return [e for e in self.items if e["severity"] == "error"]


# ---------------------------------------------------------------- 값 변환
_BOOL = {"y": True, "yes": True, "예": True, "o": True, "true": True, "1": True, "참": True,
         "n": False, "no": False, "아니오": False, "x": False, "false": False, "0": False, "거짓": False}


def _conv(col, v):
    """셀 값 → 의미 값. (값, 오류 문구 또는 None)"""
    if v is None or (isinstance(v, str) and v.strip() == ""):
        return None, None
    t = col.typ
    if t in ("int", "num"):
        if isinstance(v, bool):
            return None, "숫자여야 합니다"
        if isinstance(v, str):
            s = v.strip().replace(",", "")
            try:
                v = float(s)
            except ValueError:
                return None, "숫자여야 합니다"
        if not math.isfinite(v):
            return None, "유한한 숫자여야 합니다"
        if t == "int":
            if float(v) != int(v):
                return None, "정수여야 합니다(소수 불가)"
            return int(v), None
        return (int(v) if float(v).is_integer() else float(v)), None
    if t == "bool":
        if isinstance(v, bool):
            return v, None
        s = str(v).strip().lower()
        if s in _BOOL:
            return _BOOL[s], None
        return None, "예/아니오(Y/N)로 입력하세요"
    if t == "list":
        if isinstance(v, (int, float)):
            v = str(v)
        return [x.strip() for x in re.split(r"[,\n]", str(v)) if x.strip()], None
    if t == "json":
        if isinstance(v, (int, float, bool)):
            return v, None
        try:
            return json.loads(str(v)), None
        except ValueError as e:
            return None, f"JSON 형식 오류({e.msg})"
    s = str(v).strip() if not isinstance(v, (int, float)) else (str(int(v)) if float(v).is_integer() else str(v))
    if col.enum is not None:
        m = _label_map(col.enum)
        if s not in m:
            return None, "선택지에 없는 값입니다: " + " / ".join(col.enum.values())
        return m[s], None
    return s, None


# ---------------------------------------------------------------- 엑셀 → 표 행
def _find_table(book, tdef):
    """(시트, 머리글 행 번호, 시작 열, 끝 열) 또는 None. 엑셀 표 이름 → 시트 이름 순으로 찾는다."""
    hit = book.table(tdef["name"])
    if hit:
        sh, t = hit
        a, b = t["ref"].split(":")
        from .xlsx import split_ref
        c0, r0 = split_ref(a)
        c1, _ = split_ref(b)
        return sh, r0, c0, max(c1, sh.max_col())
    sh = book.sheets.get(tdef["sheet"])
    if sh is None:
        return None
    labels = {c.label for c in tdef["cols"]} | {c.key for c in tdef["cols"]}
    for r in range(1, 12):
        row = [sh.get(r, c) for c in range(0, sh.max_col() + 1)]
        hits = sum(1 for x in row if x is not None and str(x.value).strip() in labels)
        if hits >= max(2, sum(1 for c in tdef["cols"] if not c.opt) // 3):
            return sh, r, 0, sh.max_col()
    return None


def read_rows(book, tid, errs):
    tdef = TABLES[tid]
    found = _find_table(book, tdef)
    if found is None:
        return None
    sh, hr, c0, c1 = found
    by_label = {}
    for c in tdef["cols"]:
        by_label[c.label] = c
        by_label[c.key] = c
    cols = {}
    for ci in range(c0, c1 + 1):
        cell = sh.get(hr, ci)
        if cell is None or cell.value is None or str(cell.value).strip() == "":
            continue
        h = str(cell.value).strip()
        col = by_label.get(h) or by_label.get(re.sub(r"\s*\(.*\)$", "", h))
        if col is None:
            if not h.startswith("#"):
                errs.add(f"알 수 없는 열입니다: {h}", tid, cell.ref, col=h,
                         fix="열 이름을 원본 서식과 같게 고치거나 열 이름 앞에 #을 붙여 메모 열로 표시하세요",
                         severity="warning")
            continue
        if col.key in [x.key for x in cols.values()]:
            errs.add(f"같은 열이 두 번 있습니다: {h}", tid, cell.ref, col=h, fix="하나를 지우세요")
            continue
        cols[ci] = col
    missing = [c.label for c in tdef["cols"] if c.kind == "key" and c not in cols.values()]
    if missing:
        errs.add(f"필수 열이 없습니다: {', '.join(missing)}", tid, cell_ref(c0, hr), fix="원본 서식의 열 이름을 확인하세요")
        return []
    rows = []
    for r in range(hr + 1, sh.max_row() + 1):
        vals, refs, raw, anyv = {}, {}, {}, False
        for ci, col in cols.items():
            cell = sh.get(r, ci)
            if cell is None:
                continue
            ref = cell.ref
            if cell.formula and col.kind != "calc":
                errs.add("입력 열에 수식이 있습니다. 값으로 붙여넣기 하세요", tid, ref, col=col.label,
                         value=cell.value, fix="셀 복사 → 값으로 붙여넣기")
                continue
            if col.kind == "calc":
                continue
            v, e = _conv(col, cell.value)
            if e:
                errs.add(f"{col.label}: {e}", tid, ref, col=col.label, value=cell.value,
                         fix=col.note or "올바른 값으로 고치세요")
                anyv = True
                raw[col.key] = cell.value
                refs[col.key] = ref
                continue
            if v is not None:
                vals[col.key] = v
                refs[col.key] = ref
                anyv = True
        if anyv:
            rows.append({"v": vals, "ref": refs, "row": r, "sheet": sh.name})
    return rows


# ---------------------------------------------------------------- 조건 변환
def cond_rows(conds, owner, okey, field):
    out, seq = [], [0]

    def emit(c, parent):
        seq[0] += 1
        me = seq[0]
        t = c["type"]
        params = COND_PARAMS.get(t, ())
        ref = val = None
        for p in params:
            if p == "of":
                continue
            if p in ("min", "max"):
                val = c.get(p)
            else:
                ref = c.get(p)
        out.append({"owner": owner, "owner_key": okey, "field": field, "seq": me, "parent": parent, "type": t,
                    "ref": ref, "value": val})
        for sub in c.get("of", []) if t == "any" else []:
            emit(sub, me)

    for c in conds:
        emit(c, None)
    return out


def build_conds(rows, errs):
    """조건 행 → {(owner, key, field): [cond]}. 상위 순번으로 「하나 이상」 묶음을 만든다."""
    grp = defaultdict(list)
    for r in rows:
        v = r["v"]
        if not v.get("owner") or not v.get("owner_key") or not v.get("field"):
            errs.add("대상 표·대상 키·칸을 모두 적어야 합니다", "conditions", r["ref"].get("owner") or f"A{r['row']}",
                     fix="예: contents / z39_rescue / unlock")
            continue
        grp[(v["owner"], v["owner_key"], v["field"])].append(r)
    out = {}
    for k, rs in grp.items():
        rs.sort(key=lambda r: (r["v"].get("seq") if r["v"].get("seq") is not None else 1e9, r["row"]))
        nodes, roots = {}, []
        for i, r in enumerate(rs):
            v = r["v"]
            t = v.get("type")
            if t is None:
                errs.add("조건 종류가 비어 있습니다", "conditions", f"F{r['row']}", key="/".join(k),
                         fix="선택지에서 고르세요")
                continue
            c = {"type": t}
            for p in COND_PARAMS.get(t, ()):
                if p == "of":
                    c["of"] = []
                elif p in ("min", "max"):
                    if v.get("value") is None:
                        errs.add(f"「{COND_LABELS[t]}」 조건에 값이 필요합니다", "conditions", f"H{r['row']}",
                                 key="/".join(k), col="값", fix="최소값(수)을 입력하세요")
                    c[p] = v.get("value")
                else:
                    if v.get("ref") is None:
                        errs.add(f"「{COND_LABELS[t]}」 조건에 참조 키가 필요합니다", "conditions", f"G{r['row']}",
                                 key="/".join(k), col="참조", fix="대상 키를 입력하세요")
                    c[p] = v.get("ref")
            seq = v.get("seq", i + 1)
            nodes[seq] = c
            par = v.get("parent")
            if par is None:
                roots.append(c)
            elif par in nodes and nodes[par]["type"] == "any":
                nodes[par]["of"].append(c)
            else:
                errs.add(f"상위 순번 {par}이(가) 「하나 이상」 조건이 아닙니다", "conditions", f"E{r['row']}",
                         key="/".join(k), fix="상위 순번에는 같은 칸의 「하나 이상」 행 순번을 적으세요")
        out[k] = roots
    return out


# ---------------------------------------------------------------- 팩·정책 → 엑셀 행(이관)
def _ordered(d):
    return list(d.items())


def export_model(pack, policy=None, roadmap=None, combat_ref=None, info=None):
    """팩(+정책·로드맵) → 표별 행 목록. 이관과 예시 파일 만들기에 쓴다."""
    p = pack
    T = defaultdict(list)
    conds = []
    rnames = {k: v["name"] for k, v in p.get("regions", {}).items()}
    hdr = p["pack"]
    inf = OrderedDict([
        ("format", (FORMAT, "엑셀 원본 서식 버전")), ("game", (hdr["id"], "게임 키")), ("title", (hdr.get("title"), "게임 이름")),
        ("version", (hdr["version"], "데이터 버전(경제 규칙 버전)")), ("schema", (hdr["schema"], "실행 팩 형식")),
        ("notice", (hdr.get("data_notice"), "데이터 안내")),
        ("combat_base", ((combat_ref or {}).get("path"), "전투 기반 파일(비경제: 캐릭터·액션·빌드)")),
        ("combat_sha", ((combat_ref or {}).get("sha"), "전투 기반 파일 해시")),
        ("parent_version", (None, "부모 버전")), ("owner", (None, "담당")), ("reason", (None, "변경 이유")),
        ("active_compare", (None, "활성 비교안")),
        ("policy_id", ((policy or {}).get("policy_id"), "정책 키")),
        ("policy_version", ((policy or {}).get("version"), "정책 버전")),
        ("policy_status", ((policy or {}).get("status"), "정책 상태"))])
    for k, (v, d) in {**inf, **{k: (v, d) for k, (v, d) in (info or {}).items()}}.items():
        T["info"].append({"field": k, "value": v, "desc": d})
    for i, (k, r) in enumerate(_ordered(p.get("regions", {})), 1):
        T["regions"].append({"key": k, "order": i, "name": r["name"]})
    caps = (p.get("campaign") or {}).get("inventory_caps") or {}
    o = 0
    for k, c in p.get("currencies", {}).items():
        o += 1
        extra = {x: c[x] for x in c if x not in ("name", "kind", "role", "origin", "spendable")}
        T["items"].append({"key": k, "order": o, "name": c["name"], "cls": c.get("kind", "currency"),
                           "unit": "점" if k in ("ap",) else "개", "origin": c.get("origin"), "role": c.get("role"),
                           "spendable": c.get("spendable"), "cap": caps.get(k), "extra": extra or None})
    for k, it in p.get("items", {}).items():
        o += 1
        extra = {x: it[x] for x in it if x not in ("name", "scope", "role", "origin")}
        T["items"].append({"key": k, "order": o, "name": it["name"], "cls": "item", "unit": "개", "scope": it.get("scope"),
                           "role": it.get("role"), "origin": it.get("origin"), "extra": extra or None})
    for i, m in enumerate(p.get("milestones", []), 1):
        T["milestones"].append({"key": m["id"], "order": i, "name": m["name"], "region": m.get("region")})
        conds += cond_rows(m.get("when", []), "milestones", m["id"], "when")
    if "campaign" in p:
        conds += cond_rows(p["campaign"].get("complete_when", []), "campaign", "campaign", "complete_when")
    for i, (k, c) in enumerate(p["contents"].items(), 1):
        unlock = list(c.get("unlock", []))
        mc = None
        top_cycles = [x for x in unlock if x["type"] == "cycle"]
        if len(top_cycles) == 1:
            mc = top_cycles[0]["min"]
            unlock = [x for x in unlock if x is not top_cycles[0]]
        mx = None
        top_max = [x for x in unlock if x["type"] == "cycle_at_most"]
        if len(top_max) == 1:
            mx = top_max[0]["max"]
            unlock = [x for x in unlock if x is not top_max[0]]
        known = {"name", "kind", "region", "minutes", "unlock", "opportunities", "interrupt", "pattern", "cycle_reset",
                 "optional", "design", "act", "stage", "purpose", "reward_role", "alt_source", "profile"}
        extra = {x: c[x] for x in c if x not in known}
        design = c.get("design") or {}
        if design:
            extra["design"] = design
        T["contents"].append({
            "key": k, "order": i, "name": c["name"], "kind": c["kind"], "region": c.get("region"), "act": c.get("act"),
            "stage": c.get("stage"), "min_cycle": mc, "max_cycle": mx, "success_min": c["minutes"]["success"],
            "fail_min": c["minutes"]["fail"], "profile": c.get("profile", k), "cycle_reset": c.get("cycle_reset"),
            "optional": c.get("optional"), "purpose": c.get("purpose") or design.get("action_focus"),
            "reward_role": c.get("reward_role") or design.get("role"), "alt_source": c.get("alt_source"),
            "extra": extra or None})
        conds += cond_rows(unlock, "contents", k, "unlock")
        if c.get("profile", k) == k:
            row = {"key": k, "order": i, "name": c["name"], "interrupt": c.get("interrupt"), "pattern": c.get("pattern")}
            for ot, n in (c.get("opportunities") or {}).items():
                row["opp:" + ot] = n
            for pk, pr in p["profiles"].items():
                row["rate:" + pk] = pr["success"].get(k)
            T["profiles"].append(row)
    for pk, pr in (p.get("_extra_profiles") or {}).items():
        T["profiles"].append(pr)
    # 지급표
    o = 0
    plan_bind = {}
    for pl in (policy or {}).get("plans", []):
        for cid, rid in (pl.get("bindings") or {}).items():
            plan_bind[(rid, pl.get("focus"))] = pl["id"]
    for rid, r in p["reward_rules"].items():
        extra = {x: r[x] for x in r if x not in ("content", "when", "grant", "items", "n", "classify", "basis_text")}
        first = True
        lines = [(cur, q) for cur, q in r.get("grant", {}).items()] + [(it, 1) for it in r.get("items", [])]
        for cur, q in lines:
            o += 1
            pid = plan_bind.get((rid, cur))
            rm = ((roadmap or {}).get("reward_meta") or {}).get(rid, {}).get(cur) or {}
            T["rewards"].append({"rule": rid, "order": o, "source": "content", "source_key": r["content"],
                                 "event": r["when"], "n": r.get("n"), "item": cur, "qty": q,
                                 "classify": "plan" if pid else (rm.get("classify") or (r.get("classify") or {}).get(cur)),
                                 "policy": pid or rm.get("policy"), "exception": rm.get("exception"),
                                 "basis": rm.get("basis"), "rule_extra": (extra or None) if first else None})
            first = False
    for i, (cid, c) in enumerate(p.get("claims", {}).items(), 1):
        site = c.get("site") or {}
        extra = {x: c[x] for x in c if x not in ("name", "limit", "requires", "grant", "site")}
        if site.get("note"):
            extra["site_note"] = site["note"]
        T["claims"].append({"key": cid, "order": i, "name": c["name"], "limit": c.get("limit"),
                            "site_region": site.get("region"), "earn_on": site.get("earn_on"), "extra": extra or None})
        conds += cond_rows(c.get("requires", []), "claims", cid, "requires")
        for cur, q in c.get("grant", {}).items():
            o += 1
            T["rewards"].append({"rule": cid, "order": o, "source": "claim", "source_key": cid, "event": "claim",
                                 "item": cur, "qty": q})
    prio = p["policies"].get("investment_priority", {})
    oc = oe = 0
    for i, (iid, inv) in enumerate(p["investments"].items(), 1):
        design = inv.get("design") or {}
        known = {"name", "scope", "actor", "requires", "cost", "effects", "makes_gear", "teaches", "mod", "party",
                 "slot", "grants_on", "design", "axis", "metric", "effect_text", "equip_effects"}
        extra = {x: inv[x] for x in inv if x not in known}
        if design:
            extra["design"] = design
        row = {"key": iid, "order": i, "name": inv["name"], "scope": inv.get("scope"), "actor": inv.get("actor"),
               "axis": inv.get("axis") or design.get("axis"), "slot": inv.get("slot"), "makes_gear": inv.get("makes_gear"),
               "teaches": inv.get("teaches"), "effect_text": inv.get("effect_text") or design.get("effect"),
               "metric": inv.get("metric") or design.get("metric"), "extra": extra or None}
        for pname, lst in prio.items():
            row["prio:" + pname] = (lst.index(iid) + 1) if iid in lst else None
        T["growth"].append(row)
        conds += cond_rows(inv.get("requires", []), "growth", iid, "requires")
        for cur, q in inv.get("cost", {}).items():
            oc += 1
            T["costs"].append({"growth": iid, "order": oc, "item": cur, "qty": q})
        for e in inv.get("effects", []):
            oe += 1
            ex = {x: e[x] for x in e if x not in ("stat", "line", "value", "gear")}
            T["effects"].append({"growth": iid, "order": oe, "kind": "stat", "stat": e["stat"], "line": e.get("line"),
                                 "value": e.get("value"), "gear": e.get("gear"), "extra": ex or None})
        if inv.get("mod"):
            m = inv["mod"]
            oe += 1
            ex = {x: m[x] for x in m if x not in ("action", "kind", "effect", "trigger", "window", "resource", "param",
                                                   "condition", "group")}
            T["effects"].append({"growth": iid, "order": oe, "kind": "mod", "action": m.get("action"),
                                 "mod_kind": m.get("kind"), "effect": m.get("effect"), "trigger": m.get("trigger"),
                                 "window": m.get("window"), "resource": m.get("resource"),
                                 "param": None if m.get("param") is None else str(m.get("param")),
                                 "condition": m.get("condition"), "group": m.get("group"), "extra": ex or None,
                                 "_null": [x for x in ("condition", "group") if x in m and m[x] is None]})
        if inv.get("party") is not None:
            oe += 1
            T["effects"].append({"growth": iid, "order": oe, "kind": "party", "extra": inv["party"]})
        for e in inv.get("equip_effects") or []:
            oe += 1
            ex = {x: e[x] for x in e if x not in ("stat", "line", "value")}
            T["effects"].append({"growth": iid, "order": oe, "kind": "equip", "stat": e.get("stat"), "line": e.get("line"),
                                 "value": e.get("value"), "extra": ex or None})
        for k2, g in enumerate(inv.get("grants_on") or []):
            for cur, q in g["grant"].items():
                o += 1
                T["rewards"].append({"rule": f"G/{iid}/{k2}", "order": o, "source": "growth", "source_key": iid,
                                     "event": g["method"], "item": cur, "qty": q, "contents": g.get("contents"),
                                     "region": g.get("region"), "limit": g.get("limit")})
    for i, (gid, g) in enumerate(p.get("gear", {}).items(), 1):
        effs = g.get("effects", [])
        e0 = effs[0] if effs else {}
        extra = {x: g[x] for x in g if x not in ("name", "slot", "ilvl", "tier", "effects")}
        if len(effs) > 1:
            extra["more_effects"] = effs[1:]
        T["gear"].append({"key": gid, "order": i, "name": g["name"], "slot": g.get("slot"), "ilvl": g.get("ilvl"),
                          "tier": g.get("tier"), "stat": e0.get("stat"), "line": e0.get("line"), "value": e0.get("value"),
                          "extra": extra or None})
    lv = p.get("levels")
    if lv:
        for i, x in enumerate(lv["thresholds"], 2):
            T["levels"].append({"level": i, "xp": x})
    for i, (k, c) in enumerate(p["cohorts"].items(), 1):
        T["cohorts"].append({"key": k, "order": i, "label": c.get("label"), "profile": c["profile"],
                             "session": c["session_minutes"]})
    st = OrderedDict()
    st["campaign"] = {x: v for x, v in (p.get("campaign") or {}).items() if x not in ("complete_when", "inventory_caps")}
    st["reward_plans"] = p.get("reward_plans")
    for k, v in p["policies"].items():
        if k != "investment_priority":
            st["policies." + k] = v
    st["investment_priority.names"] = list(prio)
    for pk, pr in p["profiles"].items():
        st["profiles." + pk] = {x: v for x, v in pr.items() if x != "success"}
    if lv:
        st["levels"] = {x: v for x, v in lv.items() if x != "thresholds"}
    st["goals.order"] = None
    for k, v in st.items():
        if v is not None:
            T["settings"].append({"field": k, "value": v})
    for i, (gid, g) in enumerate(p.get("goals", {}).items(), 1):
        t = g.get("target") or {}
        known = {"stage", "name", "scope", "actor", "cycle", "population", "group", "groups", "target", "deadline",
                 "required_investments", "purpose", "design_target", "roadmap_stage", "axis", "need", "delay_max",
                 "stock_min", "stock_max"}
        extra = {x: g[x] for x in g if x not in known}
        dt = g.get("design_target") or {}
        if dt:
            extra["design_target"] = dt
        row = {"key": gid, "order": i, "stage": g.get("roadmap_stage"), "label": g.get("stage"), "name": g["name"],
               "scope": g.get("scope"), "actor": g.get("actor"), "axis": g.get("axis"), "need": g.get("need"),
               "cycle": g.get("cycle"), "population": g.get("population"), "group": g.get("group"),
               "groups": g.get("groups"),
               "deadline_unit": (g.get("deadline") or {}).get("unit"), "deadline": (g.get("deadline") or {}).get("value"),
               "required": g.get("required_investments"), "target_rate": dt.get("min"), "delay_max": g.get("delay_max"),
               "stock_min": g.get("stock_min"), "stock_max": g.get("stock_max"), "purpose": g.get("purpose")}
        if t.get("type") == "conditions":
            row.update(target_kind="conditions", min=t.get("min"))
            conds += cond_rows(t.get("all", []), "goals", gid, "target")
            tex = {x: t[x] for x in t if x not in ("type", "min", "all")}
        elif "stat" in t:
            row.update(target_kind="stat", stat=t.get("stat"), lines=t.get("lines"), min=t.get("min"))
            tex = {x: t[x] for x in t if x not in ("stat", "lines", "min")}
        else:
            tex = dict(t)
        if tex:
            extra["target_extra"] = tex
        row["extra"] = extra or None
        T["goals"].append(row)
    T["conditions"] = conds
    if policy:
        for k, t in policy.get("types", {}).items():
            T["pol_types"].append({"key": k, **{x: t.get(x) for x in ("name", "goal", "guide", "avoid", "metric",
                                                                       "target")}})
        for k, s in policy.get("stages", {}).items():
            T["pol_stages"].append({"key": k, "name": s.get("name"), "region": s.get("region"), "goal": s.get("goal")})
        for i, pl in enumerate(policy.get("plans", []), 1):
            known = {"id", "kind", "region", "goal", "focus", "when", "min", "max", "note", "ids", "bindings", "forbid"}
            extra = {x: pl[x] for x in pl if x not in known}
            T["pol_plans"].append({"key": pl["id"], "order": i, "kind": pl.get("kind"), "region": pl.get("region"),
                                   "goal": pl.get("goal"), "focus": pl.get("focus"), "when": pl.get("when"),
                                   "min": pl.get("min"), "max": pl.get("max"), "forbid": pl.get("forbid"),
                                   "note": pl.get("note"), "ids": pl.get("ids"),
                                   "bindings": "; ".join(f"{a}={b}" for a, b in (pl.get("bindings") or {}).items()),
                                   "extra": extra or None})
    for row in (roadmap or {}).get("stages", []):
        T["roadmap"].append(row)
    for row in (roadmap or {}).get("alloc", []):
        T["alloc"].append(row)
    for row in (roadmap or {}).get("exceptions", []):
        T["exceptions"].append(row)
    return T, rnames


# ---------------------------------------------------------------- 엑셀 쓰기
def _cell_text(col, v):
    if v is None:
        return None
    if col.typ == "list":
        return ", ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else v
    if col.typ == "json":
        return json.dumps(v, ensure_ascii=False)
    if col.typ == "bool":
        return "Y" if v else "N"
    if col.enum is not None and v in col.enum:
        return col.enum[v]
    return v


def _dynamic_cols(tid, combat):
    tdef = TABLES[tid]
    cols = list(tdef["cols"])
    if tid == "profiles":
        for pk, pr in (combat.get("_profiles") or {}).items():
            cols.append(C("rate:" + pk, f"{pr.get('name', pk)} 성공률", "num", width=8))
        for ot, o in (combat.get("opportunity_types") or {}).items():
            cols.append(C("opp:" + ot, f"기회:{o['name']}", "num", width=7))
    if tid == "growth":
        for pname in combat.get("_priorities") or []:
            cols.insert(len(cols) - 1, C("prio:" + pname, f"우선순위:{pname}", "int", width=8))
    return cols


def table_cols(tid, combat):
    return _dynamic_cols(tid, combat)


def write_workbook(tables, combat, title="", lists=None, created=None):
    """표별 행 → .xlsx 바이트. combat: 전투 기반(동적 열 이름용)."""
    sheets = []
    guide = [[("CombatSimulator 엑셀 원본 · " + title, "title")], [],
             [("이 파일이 유일한 밸런스 편집 원본입니다. 웹에서는 불러오기·검증·시뮬레이션·비교만 합니다.", "note")],
             [("흰 칸 = 입력, 회색 칸 = 계산(파생) 열, 노란 칸 = 키. 빈칸은 미정, 0은 명시적 무지급입니다.", "note")],
             [("행을 추가·삽입·정렬·복사·삭제해도 됩니다. 계산 순서는 「순서」 열과 키로 정해집니다.", "note")],
             [("조건은 「조건」 시트에 한 행씩 적습니다(대상 표·대상 키·칸). 문장은 계산에 쓰지 않습니다.", "note")], [],
             [("시트", "header"), ("내용", "header")]]
    shown = OrderedDict((tid, t) for tid, t in TABLES.items() if not t.get("opt") or tables.get(tid))
    for tid, tdef in shown.items():
        guide.append([tdef["sheet"], tdef["title"] + (" — " + tdef["help"] if tdef["help"] else "")])
    sheets.append(SheetSpec("안내", guide, widths={0: 14, 1: 110}))
    names = {}
    list_rows = []
    lists = lists or {}
    for i, (lname, vals) in enumerate(lists.items()):
        for j, v in enumerate(vals):
            while len(list_rows) <= j + 1:
                list_rows.append([])
            row = list_rows[j + 1]
            while len(row) < i:
                row.append(None)
            row.append(v)
        while not list_rows:
            list_rows.append([])
        r0 = list_rows[0]
        while len(r0) < i:
            r0.append(None)
        r0.append((lname, "header"))
        if vals:
            names["목록_" + lname] = f"'목록'!${col_letter(i)}$2:${col_letter(i)}${len(vals) + 1}"
    for tid, tdef in shown.items():
        cols = [c for c in _dynamic_cols(tid, combat)
                if not c.opt or any(d.get(c.key) not in (None, "", []) for d in tables.get(tid) or [])]
        rows = [[(tdef["title"], "title")], [(tdef["help"] or " ", "note")],
                [((c.note or ("계산 열" if c.kind == "calc" else "")), "note") for c in cols]]
        hdr = [(c.label, "header") for c in cols]
        rows.append(hdr)
        data = tables.get(tid, [])
        for d in data:
            row = []
            for c in cols:
                v = _cell_text(c, d.get(c.key))
                st = "calc" if c.kind == "calc" else ("key" if c.kind == "key" else "input")
                row.append((v, st))
            rows.append(row)
        hr = 4
        last = hr + max(len(data), 1)
        ref = f"A{hr}:{col_letter(len(cols) - 1)}{last}"
        if not data:
            rows.append([(None, "input") for _ in cols])
        vals = []
        for ci, c in enumerate(cols):
            lname = None
            if c.enum is not None:
                lname = c.key + "_" + tid
                lists.setdefault(lname, list(c.enum.values()))
            elif c.ref in ("regions", "items", "contents", "roadmap", "milestones", "growth", "profiles", "actors",
                           "gear"):
                lname = c.ref
            if lname and lname in lists:
                vals.append({"sqref": f"{col_letter(ci)}{hr + 1}:{col_letter(ci)}{last + 500}",
                             "formula": f"목록_{lname}"})
        sheets.append(SheetSpec(tdef["sheet"], rows, widths={i: c.width for i, c in enumerate(cols)},
                                freeze=(hr + 1, 1), validations=vals,
                                tables=[{"name": tdef["name"], "ref": ref, "columns": [c.label for c in cols]}]))
    # 목록 시트(이름 선택 목록) — 위에서 열거형 목록이 더해졌으므로 다시 만든다
    list_rows, names = [[]], {}
    for i, (lname, vals) in enumerate(lists.items()):
        list_rows[0].append((lname, "header"))
        for j, v in enumerate(vals):
            while len(list_rows) <= j + 1:
                list_rows.append([])
            row = list_rows[j + 1]
            while len(row) < i:
                row.append(None)
            row.append(v)
        if vals:
            names["목록_" + lname] = f"'목록'!${col_letter(i)}$2:${col_letter(i)}${len(vals) + 1}"
    sheets.append(SheetSpec("목록", list_rows, widths={i: 16 for i in range(len(lists))}, hidden=False))
    return write_book(sheets, defined_names=names, title=title, created=created)


# ---------------------------------------------------------------- 엑셀 → 모델
def _sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def combat_base_of(pack):
    """팩에서 비경제 전투 기반을 떼어낸다. 성공률은 콘텐츠별 전투 프로필(엑셀)로 옮겨지므로 profiles 이름·타이밍만."""
    base = {k: copy.deepcopy(pack[k]) for k in COMBAT_KEYS if k in pack}
    base["format"] = "combat-base/1"
    base["source"] = {"pack": pack["pack"]["id"], "version": pack["pack"]["version"]}
    return base


def load_rows(book, combat):
    errs = _Errs()
    T = {}
    for tid in TABLES:
        cols = _dynamic_cols(tid, combat)
        save = TABLES[tid]["cols"]
        TABLES[tid]["cols"] = cols
        try:
            T[tid] = read_rows(book, tid, errs)
        finally:
            TABLES[tid]["cols"] = save
    _apply_assumptions(T, errs)
    return T, errs


def same_value(a, b):
    """가정값 비교: 숫자면 숫자로, 아니면 글자로."""
    try:
        return float(str(a).replace(",", "")) == float(str(b).replace(",", ""))
    except ValueError:
        return str(a).strip() == str(b).strip()


def _apply_assumptions(T, errs):
    """「가정값」 표의 적용값을 가리키는 칸에 넣는다. 실험 변수 「가정값」과 같은 해석(econ.resolve)을 써서 두 경로가 갈리지 않는다."""
    rows = [r for r in T.get("assumptions") or [] if r["v"].get("value") is not None
            and not same_value(r["v"]["value"], r["v"].get("base"))]
    if not rows or errs.errors():
        return
    from .econ import resolve
    tabs = {tid: [dict(r["v"], _src=i) for i, r in enumerate(rs)] for tid, rs in T.items() if rs is not None}
    res = resolve(tabs, {"vars": [{"var": "가정값", "target": r["v"].get("key"), "value": r["v"]["value"],
                                   "_cell": f"{r['sheet']}!{r['ref'].get('value') or ''}"} for r in rows]})
    if res["errors"]:
        for e in res["errors"]:
            r = rows[e["index"]] if e.get("index") is not None else rows[0]
            errs.add(f"가정값 「{r['v'].get('name') or r['v'].get('key')}」: {e['message']}", "assumptions",
                     r["ref"].get("value"), key=r["v"].get("key"), col="적용값", value=r["v"]["value"],
                     fix="낮음·높음 사이의 값으로 고치거나, 비워서 기준값으로 되돌리세요")
        return
    for tid, rs in res["tables"].items():
        if tid not in T or T[tid] is None:
            if rs:
                T[tid] = []
            else:
                continue
        old = T[tid]
        last = max([r["row"] for r in old], default=5)
        new = []
        for d in rs:
            i = d.pop("_src", None)
            v = {k: x for k, x in d.items() if x is not None}
            if i is not None and i < len(old):
                new.append(dict(old[i], v=v))
            else:
                last += 1
                new.append({"v": v, "ref": {}, "row": last, "sheet": TABLES[tid]["sheet"]})
        T[tid] = new


def _loot_rules(T, errs):
    """수량과 확률을 모두 적은 전리품 행 → 지급 규칙(콘텐츠 완수마다 확률 지급). 비운 행은 지급하지 않는다."""
    act = [r for r in T.get("loot") or [] if r["v"].get("qty") is not None or r["v"].get("chance") is not None]
    if not act:
        return
    lim_of = {}
    for r in T.get("rewards") or []:
        lim = (r["v"].get("rule_extra") or {}).get("limit") if isinstance(r["v"].get("rule_extra"), dict) else None
        if lim and r["v"].get("event") == "success":
            lim_of.setdefault(r["v"].get("source_key"), lim)
    items = {r["v"].get("key") for r in T["items"]}
    regions = [r["v"].get("key") for r in T["regions"]]
    seen = set()
    for r in act:
        v = r["v"]
        k = (v.get("content"), v.get("item"))
        cell = r["ref"].get("qty") or r["ref"].get("chance")
        if v.get("qty") is None or v.get("chance") is None:
            errs.add(f"전리품 가정은 수량과 확률을 함께 적어야 합니다: {v.get('item_name') or v.get('item')}", "loot", cell,
                     key=str(k[0]), fix="둘 다 적거나 둘 다 비우세요")
            continue
        if v["qty"] < 1 or not 0 < v["chance"] <= 1:
            errs.add("전리품 가정: 수량은 1 이상, 확률은 0 초과 1 이하", "loot", cell, key=str(k[0]), value=v.get("qty"))
            continue
        if k in seen:
            errs.add(f"같은 콘텐츠·품목의 전리품 가정이 두 번 있습니다: {v.get('item_name') or k[1]}", "loot", cell, key=str(k[0]))
            continue
        seen.add(k)
        lim = {"count": v["limit_count"], "period": v.get("limit_period") or "day"} if v.get("limit_count") else \
            lim_of.get(k[0])
        if not lim:
            errs.add("이 콘텐츠에는 완수 보상 한도가 없어 전리품 한도 횟수가 필요합니다", "loot", cell, key=str(k[0]),
                     fix="한도 횟수·기간을 적으세요(무제한 지급 방지)")
            continue
        base = {"row": r["row"], "sheet": r["sheet"], "ref": {}}
        if k[1] not in items:
            items.add(k[1])
            T["items"].append(dict(base, v={"key": k[1], "order": 90000 + len(items), "name": v.get("item_name") or k[1],
                                            "cls": "material", "origin": regions[0] if regions else None, "unit": "개",
                                            "role": "전리품(실험 가정)", "spendable": True, "scope": "character"}))
        T["rewards"].append(dict(base, v={
            "rule": f"L/{k[0]}/{k[1]}", "order": 90000 + r["row"], "source": "content", "source_key": k[0],
            "event": "success", "item": k[1], "qty": v["qty"], "chance": v["chance"] if v["chance"] < 1 else None,
            "classify": "support", "basis": f"전리품 가정 · {v.get('basis') or ''}",
            "rule_extra": {"limit": dict(lim, per="clear")}}))


REQUIRED_TABLES = ("info", "items", "contents", "profiles", "rewards", "growth", "costs", "conditions", "cohorts",
                   "settings", "regions", "milestones")


def compile_book(data: bytes, combat: dict, strict=True):
    """엑셀 바이트 → {pack, policy, roadmap, cells, errors, warnings, summary}. 오류가 있으면 pack은 None."""
    try:
        book = read_book(data)
    except XlsxError as e:
        return {"pack": None, "errors": [{"severity": "error", "message": str(e), "table": None, "sheet": None,
                                          "cell": None, "key": None, "column": None, "value": None,
                                          "fix": "엑셀에서 「다른 이름으로 저장 → Excel 통합 문서(*.xlsx)」", "affects": []}],
                "warnings": []}
    T, errs = load_rows(book, combat)
    missing = False
    for tid in REQUIRED_TABLES:
        if T.get(tid) is None:
            missing = True
            errs.add(f"필수 표가 없습니다: {TABLES[tid]['sheet']}({TABLES[tid]['name']})", tid,
                     fix="예시 엑셀의 시트를 복사해 오세요")
    early = {"pack": None, "errors": errs.errors(), "warnings": [e for e in errs.items if e["severity"] != "error"]}
    if missing:
        return early
    # 칸 단위 오류(형식·수식)가 있어도 나머지 검사는 계속해 한 번에 모든 오류를 보인다. 오류가 있으면 실행 팩은 만들지 않는다.
    had = bool(errs.errors())
    try:
        out = _compile(T, combat, errs)
    except (KeyError, TypeError, ValueError, AttributeError):
        if not had:
            raise
        out = {"pack": None, "errors": errs.errors(), "warnings": [e for e in errs.items if e["severity"] != "error"]}
    _fill_goals(T, errs.items)
    return out


def compile_rows(tables, combat):
    """표별 입력 행(source_tables 형식) → compile_book과 같은 결과. 실험 조건은 원본 행 사본을 고쳐 이 함수로 컴파일한다
    (원본 파일은 건드리지 않는다). 셀 위치는 없으므로 오류는 표·키로만 가리킨다."""
    errs = _Errs()
    T = {}
    for tid, rows in tables.items():
        if tid not in TABLES or rows is None:
            continue
        T[tid] = [{"v": {k: v for k, v in r.items() if v is not None}, "ref": {}, "row": i + 5,
                   "sheet": TABLES[tid]["sheet"]} for i, r in enumerate(rows)]
    for tid in REQUIRED_TABLES:
        if T.get(tid) is None:
            errs.add(f"필수 표가 없습니다: {TABLES[tid]['sheet']}({TABLES[tid]['name']})", tid)
    if errs.errors():
        return {"pack": None, "errors": errs.errors(), "warnings": []}
    out = _compile(T, combat, errs)
    _fill_goals(T, errs.items)
    return out


def _fill_goals(T, items):
    """오류·경고마다 영향 목표(goals)를 붙인다. 컴파일 실패여도 엑셀 행에서 직접 따라간다.
    목표의 필요 성장 → 선행(조건 표 invested) 닫힘 → 그 성장들의 비용 품목. 오류 행이 그 품목을 주거나(지급 행·콘텐츠),
    그 성장 자체이거나(성장·비용·조건 행), 그 품목이면(품목 행) 영향 목표다."""
    def rows(tid):
        return T.get(tid) or []
    pre = {}
    for r in rows("conditions"):
        v = r["v"]
        if v.get("owner") in ("growth", "성장") and v.get("type") == "invested" and v.get("ref"):
            pre.setdefault(v.get("owner_key"), set()).add(v["ref"])
    cost = {}
    for r in rows("costs"):
        v = r["v"]
        if v.get("growth") and v.get("item"):
            cost.setdefault(v["growth"], set()).add(v["item"])
    rule_content, content_items = {}, {}
    for r in rows("rewards"):
        v = r["v"]
        if v.get("rule"):
            rule_content[v["rule"]] = v.get("source_key")
            if v.get("item"):
                content_items.setdefault(v.get("source_key"), set()).add(v["item"])
    goals = []
    for r in rows("goals"):
        v = r["v"]
        if not v.get("key"):
            continue
        need, stack = set(), list(v.get("required") or [])
        while stack:
            g = stack.pop()
            if g in need:
                continue
            need.add(g)
            stack.extend(pre.get(g, ()))
        its = set().union(*[cost.get(g, set()) for g in need]) if need else set()
        goals.append((v["key"], need, its))
    for e in items:
        if e.get("goals") is not None:
            continue
        tid, key = e.get("table_id"), e.get("key")
        growth, its = set(), set()
        if tid == "rewards":
            c = rule_content.get(key, key)
            its = set(content_items.get(c, ()))
        elif tid == "contents":
            its = set(content_items.get(key, ()))
        elif tid in ("growth", "costs"):
            growth = {key}
        elif tid == "conditions":
            growth = {key}
            its = set(content_items.get(key, ()))
        elif tid == "items":
            its = {key}
        for a in e.get("affects") or []:
            growth.add(a)
            its |= content_items.get(a, set())
        e["goals"] = [gid for gid, need, gits in goals if (growth & need) or (its & gits)]


def _keyed(T, tid, errs, keycol="key"):
    """키 열 기준 dict(순서 열 → 키 순). 중복·누락 키는 오류."""
    out, seen = OrderedDict(), {}
    rows = T.get(tid) or []
    for r in rows:
        k = r["v"].get(keycol)
        if k is None:
            errs.add("키가 비어 있습니다", tid, r["ref"].get(keycol) or f"A{r['row']}", fix="고유한 키를 입력하세요(새 행은 새 키)")
            continue
        k = str(k)
        if k in seen:
            errs.add(f"키가 중복됩니다: {k} (처음 {seen[k]})", tid, r["ref"].get(keycol), key=k,
                     fix="같은 이름이어도 키는 달라야 합니다. 한쪽 키를 바꾸세요")
            continue
        seen[k] = r["ref"].get(keycol)
        out[k] = r
    items = sorted(out.items(), key=lambda kv: (kv[1]["v"].get("order") is None, kv[1]["v"].get("order") or 0, kv[0]))
    return OrderedDict(items)


def _ref_ok(errs, tid, r, col, target, valid, label, affects=None):
    v = r["v"].get(col)
    if v is None:
        return
    vs = v if isinstance(v, list) else [v]
    for x in vs:
        if x not in valid:
            errs.add(f"{label}: 없는 키를 참조합니다 「{x}」", tid, r["ref"].get(col), key=r["v"].get("key"), col=label,
                     value=x, fix=f"{TABLES[target]['sheet'] if target in TABLES else target} 표에 있는 키로 고치세요",
                     affects=affects)


# ---------------------------------------------------------------- 41차: 다단계 성장(시스템 → 대상 → 단계 → 비용)
def stage_key(target, stage):
    """반복 성장 단계의 실행 팩 투자 키. 대상 키@단계(데이터에서 파생, 시스템별 분기 없음)."""
    return f"{target}@{int(stage)}"


def _growth_stage_rows(T, gsys, gtgt, errs):
    """(대상·단계 행 dict, 생성할 단계 키 dict). 단계 행이 없으면 시각·조건 없이 단계만 만든다."""
    rows, gen = {}, OrderedDict()
    for k, r in gtgt.items():
        v = r["v"]
        if v.get("system") not in gsys:
            errs.add(f"성장 대상의 시스템이 없습니다: {v.get('system')}", "growth_targets", r["ref"].get("system"), key=k,
                     fix="성장시스템 표의 시스템 키")
            continue
        st, mx = v.get("start") or 0, v.get("max")
        if mx is None or mx <= st:
            errs.add("최대 단계는 초기 단계보다 커야 합니다", "growth_targets", r["ref"].get("max") or r["ref"].get("key"),
                     key=k, value=mx, fix="예: 초기 0, 최대 3")
            continue
        for s in range(int(st) + 1, int(mx) + 1):
            gen[stage_key(k, s)] = (k, s)
    for r in T.get("growth_stages") or []:
        v = r["v"]
        if v.get("target") not in gtgt:
            errs.add(f"성장 단계의 대상이 없습니다: {v.get('target')}", "growth_stages", r["ref"].get("target"),
                     fix="성장대상 표의 대상 키")
            continue
        if v.get("stage") is None:
            errs.add("단계 번호가 비어 있습니다", "growth_stages", r["ref"].get("target"), key=v["target"])
            continue
        sk = stage_key(v["target"], v["stage"])
        if sk not in gen:
            errs.add(f"대상의 단계 범위 밖입니다: {sk}", "growth_stages", r["ref"].get("stage"), key=v["target"],
                     fix="성장대상 표의 초기 단계+1 ~ 최대 단계")
            continue
        if sk in rows:
            errs.add(f"같은 단계가 두 번 있습니다: {sk}", "growth_stages", r["ref"].get("stage"), key=v["target"])
            continue
        if v.get("minutes") is not None and v["minutes"] < 0:
            errs.add("투자 가능 분은 0 이상", "growth_stages", r["ref"].get("minutes"), key=v["target"])
        rows[sk] = r
    return rows, gen


def _invest_policy(T, settings, gsys, errs):
    """(적용 투자 정책 행 값, 전체 정책 dict). 설정 invest_policy가 고른 정책, 없으면 순서상 첫 정책."""
    if T.get("invest_policies") is None:
        return None, OrderedDict()
    ips = _keyed(T, "invest_policies", errs)
    for k, r in ips.items():
        _ref_ok(errs, "invest_policies", r, "systems", "growth_systems", gsys, "신규 성장 순서")
    pick = settings.get("invest_policy")
    if pick is not None and pick not in ips:
        errs.add(f"설정 invest_policy가 없는 투자 정책입니다: {pick}", "settings", None, fix="투자정책 표의 정책 키")
        pick = None
    if pick is None and ips:
        pick = next(iter(ips))
    if pick is None:
        return None, ips
    return dict(ips[pick]["v"]), ips


def _system_order(gsys, ipol):
    first = [s for s in ((ipol or {}).get("systems") or []) if s in gsys]
    rest = sorted((k for k in gsys if k not in first),
                  key=lambda k: (gsys[k]["v"].get("inv_order") is None, gsys[k]["v"].get("inv_order") or 0,
                                 list(gsys).index(k)))
    return first + rest


CLOSED = 999                      # 「콘텐츠 활성 N」이 적는 입장 조건: 이 회차부터 열림(= 이번 실행에서는 닫힘)


def _drop_off_events(conds, mils, roadmap, goals, contents, gen_keys, gtgt, gsys, errs):
    """51차: 꺼진 성장 시스템의 단계를 요구하는 사건은 이번 조건에서 일어날 수 없다 → 그 사건과, 그 사건으로 끝나는 마지막 챕터·그 사건을 재는
    기준을 뺀다(적용 범위 외). 회차 완료 조건이 뺀 사건이면 남은 마지막 챕터의 종료 사건으로 바꾼다.
    꺼진 콘텐츠의 완수를 보는 사건도 같다. 단 중간 챕터가 그 완수로 끝나면 빼지 않는다(진행이 정말로 막힌 것을 숨기지 않는다)."""
    exits = [r["v"].get("exit") for r in roadmap.values()]
    shut = {o[1] for o, cs in conds.items() if o[0] == "contents" and o[2] == "unlock" and
            any(c["type"] == "cycle" and (c.get("min") or 0) >= CLOSED for c in cs)}
    off = []
    for k in list(mils):
        cs = conds.get(("milestones", k, "when"), [])
        if any(c["type"] == "invested" and _off_system(c["investment"], gen_keys, gtgt, gsys) or
               c["type"] == "cleared" and c.get("content") in shut and k not in exits[:-1] or
               c["type"] == "milestone" and c["milestone"] in off for c in cs):
            off.append(k)
            del mils[k]
            conds.pop(("milestones", k, "when"), None)
    if not off:
        return off
    gone = [k for k, r in roadmap.items() if r["v"].get("exit") in off]
    for k in gone:
        del roadmap[k]
    for k in [k for k, r in goals.items() if r["v"].get("measure") in off or r["v"].get("stage") in gone]:
        del goals[k]
    for r in contents.values():                          # 소개 단계는 표시용 칸이다: 뺀 챕터를 가리키면 비운다
        if r["v"].get("stage") in gone:
            r["v"]["stage"] = None
    left = [r["v"]["exit"] for r in roadmap.values() if r["v"].get("exit")]
    key = ("campaign", "campaign", "complete_when")
    if left and any(c.get("milestone") in off for c in conds.get(key, [])):
        conds[key] = [c for c in conds[key] if c.get("milestone") not in off] or [{"type": "milestone", "milestone": left[-1]}]
    errs.add(f"꺼진 성장 시스템·콘텐츠를 보는 사건({', '.join(off)})과 챕터({', '.join(gone) or '없음'})를 이번 실행에서 제외(적용 범위 외)",
             "milestones", None, key=off[0], severity="warning")
    return off


def _off_system(key, gen, gtgt, gsys):
    """생성 성장 키가 꺼진 성장 시스템의 것인가."""
    if key not in gen:
        return False
    tk = gen[key][0]
    sk = (gtgt.get(tk) or {}).get("v", {}).get("system")
    return bool(sk) and (gsys.get(sk) or {}).get("v", {}).get("enabled") is False


def _gen_growth(gsys, gtgt, srows, gen, conds, costs, effects, ipol, errs):
    """활성 시스템의 대상·단계마다 투자 한 개. 순서 = 시스템(투자 정책) → 대상 → 단계. 기존 성장 뒤에 붙인다."""
    out = []
    for sk in _system_order(gsys, ipol):
        sv = gsys[sk]["v"]
        if sv.get("enabled") is False:
            continue
        unlock = conds.get(("growth_systems", sk, "unlock"), [])
        for tk, tr in gtgt.items():
            tv = tr["v"]
            if tv.get("system") != sk:
                continue
            st = int(tv.get("start") or 0)
            for key, (t2, s) in gen.items():
                if t2 != tk:
                    continue
                row = (srows.get(key) or {}).get("v") or {}
                inv = OrderedDict([("name", f"{tv.get('name') or tk} {row.get('label') or ('+' + str(s))}"),
                                   ("scope", sv.get("scope") or "character")])
                if tv.get("actor"):
                    inv["actor"] = tv["actor"]
                req = copy.deepcopy(unlock)
                if tv.get("gear"):
                    req.append({"type": "gear", "gear": tv["gear"]})
                if row.get("consumes_gear"):
                    req.append({"type": "gear", "gear": row["consumes_gear"]})
                if s > st + 1:
                    req.append({"type": "invested", "investment": stage_key(tk, s - 1)})
                if row.get("minutes"):
                    req.append({"type": "play_minutes", "min": row["minutes"]})
                req += copy.deepcopy(conds.get(("growth_stages", key, "requires"), []))
                inv["requires"] = req
                inv["cost"] = dict(costs.get(key, {}))
                # 42차: 유효한 단계마다 정의 + (비용 또는 명시적 무료). 빈 비용을 무료로 결제하지 않는다
                if key not in srows:
                    errs.add(f"단계 정의가 없습니다: {key} (대상 {tk}의 {s}단계)", "growth_stages", None, key=key,
                             fix=f"성장단계 표에 대상 키={tk}, 단계={s} 행을 추가하거나 성장대상 표의 최대 단계를 줄이세요")
                elif not inv["cost"] and not row.get("free"):
                    errs.add(f"단계 비용이 없습니다: {key} (대상 {tk}의 {s}단계). 비용 없는 단계는 무료로 결제하지 않습니다",
                             "costs", None, key=key,
                             fix=f"성장비용 표에 성장 키={tk}, 단계={s}로 품목·수량을 적거나, 정말 무료면 성장단계 표의 무료 칸에 Y")
                elif inv["cost"] and row.get("free"):
                    errs.add(f"무료로 표시한 단계에 비용이 있습니다: {key}", "growth_stages", None, key=key,
                             fix="무료 칸을 비우거나 성장비용 행을 지우세요")
                else:
                    near = [costs.get(stage_key(tk, x)) for x in (s - 1, s + 1)]
                    near = [set(c) for c in near if c]
                    want = set().union(*near) if near else set()
                    if inv["cost"] and near and all(set(inv["cost"]) < c for c in near):
                        errs.add(f"단계 비용의 일부 품목이 빠진 것 같습니다: {key} (없음: {', '.join(sorted(want - set(inv['cost'])))})",
                                 "costs", None, key=key, severity="warning",
                                 fix="앞뒤 단계와 같은 품목을 쓰는지 확인하세요(의도한 것이면 그대로 두어도 됩니다)")
                effs = []
                if sv.get("effects_on"):
                    for e in effects.get(key, []):
                        if e.get("kind") == "stat":
                            x = {"stat": e.get("stat"), "line": e.get("line"), "value": e.get("value")}
                            if e.get("gear"):
                                x["gear"] = e["gear"]      # 51차: 그 장비를 입고 있을 때만 더한다(갈아입으면 빠진다)
                            effs.append(x)
                inv["effects"] = effs
                if tv.get("slot"):
                    inv["design"] = {"slot": tv["slot"]}
                rate = row.get("rate")
                if rate is not None:
                    if not 0 < float(rate) <= 1:
                        errs.add(f"성공 확률은 0보다 크고 1 이하입니다: {key}", "growth_stages", None, key=key, value=rate,
                                 fix="예: 0.35")
                    elif float(rate) < 1:
                        inv["chance"] = {"rate": float(rate)}
                        fail = row.get("fail") or "keep"
                        if fail != "keep":
                            # 되돌릴 단계 목록(가까운 단계부터). 엔진은 키를 해석하지 않고 이 목록만 쓴다
                            inv["chance"]["fail"] = fail
                            inv["chance"]["chain"] = [stage_key(tk, x) for x in range(s - 1, st, -1)]
                if row.get("after_fail"):
                    try:
                        af = [float(x) for x in row["after_fail"]]
                    except ValueError:
                        af = []
                    if not af or not all(0 < x <= 1 for x in af) or "chance" not in inv:
                        errs.add(f"연속 실패 뒤 성공 확률은 성공 확률이 1보다 작은 단계에만 0보다 크고 1 이하로 적습니다: {key}", "growth_stages", None,
                                 key=key, value=", ".join(row["after_fail"]), fix="예: 0.37, 0.4, 1")
                    else:
                        inv["chance"]["after_fail"] = af
                for x in ("makes_gear", "consumes_gear"):
                    if row.get(x):
                        inv[x] = row[x]
                inv["category"] = sv.get("name") or sk
                inv["growth_system"] = sk
                inv["growth_target"] = tk
                inv["growth_stage"] = s
                out.append((key, inv))
    return out


# 42차: 대상 칸이 꼭 필요한 실험 변수(비우면 전체 적용으로 해석하지 않는다)
NEED_TARGET = ("콘텐츠 활성", "콘텐츠 소요 분", "지급 수량", "지급 품목", "지급 확률", "지급 사건", "지급 한도",
               "성장 시스템 활성", "단계 비용", "비용 배율", "재료 비용 배율", "재화 비용 배율", "성장 가능 시점",
               "최대 단계", "승계", "설정 변경", "지급 배율", "시작 단계", "가정값", "기간 보상 횟수", "변환 수량",
               "실패 결과", "전리품 가정", "미션 횟수", "변환 비용", "출정 횟수", "귀속 비율", "지급 활성", "지급 기간")


def _check_experiments(T, gsys, errs):
    """42차: 실험조건·실험변수 표 검증. 중복 조건 키, 없는 조건 키를 가리키는 변수, 대상이 비어야 할 수 없는 변수,
    추가 성장 「선택한 성장만」의 빈·없는 시스템 — 모두 시트·셀·고칠 예와 함께 오류(덮어쓰기·무시 금지)."""
    seen = {}
    for r in T.get("experiments") or []:
        k = r["v"].get("key")
        if k is None:
            continue
        k = str(k)
        if k in seen:
            errs.add(f"같은 조건 키가 두 번 있습니다: {k} (처음 {seen[k]})", "experiments", r["ref"].get("key"), key=k,
                     col="조건 키", value=k, fix=f"하나를 다른 키로 바꾸세요(예: {k}b). 나중 행이 앞 행을 덮어쓰지 않습니다")
            continue
        seen[k] = r["ref"].get("key") or f"{r.get('row')}행"
        mode = r["v"].get("growth")
        sel = r["v"].get("systems") or []
        if mode == "selected" and not sel:
            errs.add(f"「선택한 성장만」인데 선택 성장이 비어 있습니다: {k}", "experiments",
                     r["ref"].get("growth"), key=k, col="선택 성장",
                     fix="선택 성장 칸에 성장 시스템 키를 쉼표로 적거나(예: weapon_enh) 「추가 성장 없음」을 고르세요")
        bad = [x for x in sel if x not in gsys]
        if bad:
            errs.add(f"선택 성장에 없는 성장 시스템: {', '.join(bad)}", "experiments", r["ref"].get("systems"), key=k,
                     col="선택 성장", value=", ".join(bad), fix="성장시스템 표의 시스템 키")
        if sel and mode != "selected":
            errs.add(f"선택 성장은 「선택한 성장만」일 때만 씁니다: {k}", "experiments", r["ref"].get("systems"), key=k,
                     col="선택 성장", severity="warning", fix="추가 성장 칸을 「선택한 성장만」으로 바꾸거나 선택 성장을 비우세요")
    for r in T.get("exp_vars") or []:
        v = r["v"]
        if not v:
            continue
        exp = v.get("exp")
        if exp is not None and str(exp) not in seen:
            errs.add(f"실험조건 표에 없는 조건 키입니다: {exp}", "exp_vars", r["ref"].get("exp"), key=str(exp),
                     col="조건 키", value=exp,
                     fix=f"실험조건 표의 조건 키로 고치세요(예: {next(iter(seen), 'E01')}). 이 행은 무시되지 않고 실행을 막습니다")
        if v.get("var") in NEED_TARGET and (v.get("target") is None or str(v.get("target")).strip() == ""):
            errs.add(f"대상이 비어 있습니다: {v.get('var')} (조건 {exp})", "exp_vars",
                     r["ref"].get("target") or (f"D{r['row']}" if r.get("row") else None), key=str(exp), col="대상",
                     fix="대상 칸에 키를 적으세요(예: 비용 배율이면 new 신규 / existing 기존 / all 전체 / 시스템 키). "
                         "비워 두면 전체에 적용하지 않습니다")


def _economy_meta(T, gsys, gtgt, srows, ipol, ipols, settings=None):
    """웹·실험 엔진이 쓰는 경제 구조(실행 팩 밖). 엑셀 원본이 유일한 입력."""
    def rows(tid):
        return [dict(r["v"]) for r in (T.get(tid) or [])]
    obs = sorted({float(r["minutes"]) for r in rows("obs_times") if r.get("minutes") is not None})
    exps = OrderedDict()
    if T.get("experiments"):
        for k, r in sorted(((str(r["v"]["key"]), r) for r in T["experiments"] if r["v"].get("key") is not None),
                           key=lambda kv: (kv[1]["v"].get("order") is None, kv[1]["v"].get("order") or 0, kv[0])):
            if k in exps:
                continue                        # 42차: 중복 키는 _check_experiments가 오류로 알린다(덮어쓰지 않음)
            exps[k] = dict(r["v"], vars=[], _cell=f"{r['sheet']}!{r['ref'].get('key') or ''}")
        vrows = sorted(T.get("exp_vars") or [], key=lambda r: (r["v"].get("seq") is None, r["v"].get("seq") or 0))
        for r in vrows:
            v = r["v"]
            if v.get("exp") in exps:
                x = {c: v.get(c) for c in ("var", "target", "item", "stage", "value")}
                x["_cell"] = f"{r['sheet']}!{r['ref'].get('var') or r['ref'].get('exp') or ''}"
                x["_row"] = r.get("row")
                exps[v["exp"]]["vars"].append(x)
    return {"systems": OrderedDict((k, dict(r["v"])) for k, r in gsys.items()),
            "targets": OrderedDict((k, dict(r["v"])) for k, r in gtgt.items()),
            "stages": {k: dict(r["v"]) for k, r in srows.items()},
            "invest_policy": ipol, "invest_policies": OrderedDict((k, dict(r["v"])) for k, r in ipols.items()),
            "assumptions": rows("assumptions"), "assumption_links": rows("assumption_links"), "loot": rows("loot"),
            "experiments": exps, "obs_times": obs, "run": (settings or {}).get("econ.run"),
            "obs_labels": {f"{float(r['minutes']):g}": r.get("label") for r in rows("obs_times") if r.get("minutes") is not None}}


def _compile(T, combat, errs):
    cells = {}
    _loot_rules(T, errs)
    info = {r["v"]["field"]: r["v"].get("value") for r in T["info"] if r["v"].get("field")}
    if info.get("format") != FORMAT:
        errs.add(f"서식 버전이 다릅니다: {info.get('format')} (지원: {FORMAT})", "info", fix="예시 엑셀 서식으로 옮기세요")
    if combat.get("_sha") and info.get("combat_sha") and info["combat_sha"] != combat["_sha"]:
        errs.add("전투 기반 파일 해시가 다릅니다(다른 팩 버전)", "info", value=info.get("combat_sha"),
                 fix="같은 기준판에서 받은 엑셀인지 확인하세요")
    regions = _keyed(T, "regions", errs)
    items = _keyed(T, "items", errs)
    mils = _keyed(T, "milestones", errs)
    contents = _keyed(T, "contents", errs)
    profiles = _keyed(T, "profiles", errs)
    claims = _keyed(T, "claims", errs)
    # 52차 꺼 둔 줄(기타 JSON의 off): 원본에는 남기고 실행 팩에는 넣지 않는다. 실험 변수 「지급 활성」이 켠다
    off_claims = {k for k, r in claims.items() if (r["v"].get("extra") or {}).get("off")}
    claims = OrderedDict((k, r) for k, r in claims.items() if k not in off_claims)
    growth = _keyed(T, "growth", errs)
    gear = _keyed(T, "gear", errs)
    cohorts = _keyed(T, "cohorts", errs)
    goals = _keyed(T, "goals", errs)
    play_goals = _keyed(T, "play_goals", errs) if T.get("play_goals") is not None else None
    gsys = _keyed(T, "growth_systems", errs) if T.get("growth_systems") else OrderedDict()
    gtgt = _keyed(T, "growth_targets", errs) if T.get("growth_targets") else OrderedDict()
    gstage_rows, gen_keys = _growth_stage_rows(T, gsys, gtgt, errs)
    roadmap = _keyed(T, "roadmap", errs) if T.get("roadmap") is not None else OrderedDict()
    settings = {r["v"]["field"]: r["v"].get("value") for r in T["settings"] if r["v"].get("field")}
    conds = build_conds(T["conditions"], errs)
    off = _drop_off_events(conds, mils, roadmap, goals, contents, gen_keys, gtgt, gsys, errs)
    if off:                                              # 뺀 사건의 조건 행과, 완료 조건에서 뺀 사건을 가리키는 행은 검사하지 않는다
        T = dict(T, conditions=[r for r in T["conditions"] if not (r["v"].get("owner") == "milestones" and r["v"].get("owner_key") in off
                                                                  or r["v"].get("owner") == "campaign" and r["v"].get("ref") in off)])
    actors = set((combat.get("actors") or {}))
    actions = set((combat.get("actions") or {}))
    # 참조 검사
    for k, r in items.items():
        _ref_ok(errs, "items", r, "origin", "regions", regions, "생산 지역")
        if r["v"].get("cls") is None:
            errs.add("분류가 비어 있습니다", "items", r["ref"].get("key"), key=k, fix="공용 재화/지역 재료/누적 지표/보유품")
        cells[("item", k)] = f"{TABLES['items']['sheet']}!{r['ref'].get('key')}"
    for k, r in contents.items():
        v = r["v"]
        _ref_ok(errs, "contents", r, "region", "regions", regions, "지역")
        _ref_ok(errs, "contents", r, "profile", "profiles", profiles, "전투 프로필")
        if roadmap:
            _ref_ok(errs, "contents", r, "stage", "roadmap", roadmap, "소개 단계")
        if v.get("profile") is None:
            errs.add("전투 프로필이 비어 있습니다(성공률·발동 기회를 정할 수 없음)", "contents", r["ref"].get("key"), key=k,
                     col="전투 프로필", fix="비슷한 기존 콘텐츠의 프로필 키를 적거나 전투프로필 시트에 새 행을 만드세요")
        for c in ("success_min", "fail_min"):
            if v.get(c) is None or v.get(c) <= 0:
                errs.add(f"{'성공' if c == 'success_min' else '실패'} 분은 0보다 커야 합니다", "contents",
                         r["ref"].get(c) or r["ref"].get("key"), key=k, value=v.get(c), fix="분 단위 양수")
        if v.get("kind") is None:
            errs.add("유형이 비어 있습니다", "contents", r["ref"].get("key"), key=k, fix=" / ".join(KINDS.values()))
        if v.get("min_cycle") is not None and v.get("max_cycle") is not None and v["min_cycle"] > v["max_cycle"]:
            errs.add("최소 회차가 최대 회차보다 큽니다", "contents", r["ref"].get("min_cycle"), key=k)
        cells[("content", k)] = f"{TABLES['contents']['sheet']}!{r['ref'].get('key')}"
    for k, r in growth.items():
        _ref_ok(errs, "growth", r, "makes_gear", "gear", gear, "만드는 장비")
        if r["v"].get("actor") and r["v"]["actor"] not in actors:
            errs.add(f"없는 캐릭터입니다: {r['v']['actor']}", "growth", r["ref"].get("actor"), key=k,
                     fix="전투 기반의 캐릭터 키(guard_sword 등)")
        for a in r["v"].get("teaches") or []:
            if a not in actions:
                errs.add(f"없는 액션입니다: {a}", "growth", r["ref"].get("teaches"), key=k, fix="전투 기반의 액션 키")
        cells[("growth", k)] = f"{TABLES['growth']['sheet']}!{r['ref'].get('key')}"
    for k, r in gtgt.items():
        _ref_ok(errs, "growth_targets", r, "gear", "gear", gear, "강화하는 장비")
        s, lo, hi = r["v"].get("stop"), r["v"].get("start") or 0, r["v"].get("max")
        if s is not None and not lo <= s <= (hi if hi is not None else s):
            errs.add(f"행동 목표 단계는 초기 단계({lo})~최대 단계({hi}) 사이", "growth_targets", r["ref"].get("stop"), key=k,
                     value=s)
    for r in T.get("growth_stages") or []:
        _ref_ok(errs, "growth_stages", r, "makes_gear", "gear", gear, "만드는 장비")
        _ref_ok(errs, "growth_stages", r, "consumes_gear", "gear", gear, "재료로 쓰는 장비")
    # 조건 대상·참조 검사
    owners = {"contents": contents, "claims": claims, "growth": growth, "milestones": mils, "goals": goals,
              "campaign": {"campaign": 1}, "growth_systems": gsys, "growth_stages": gen_keys,
              "play_goals": play_goals or {}}
    inv_keys = dict.fromkeys(list(growth) + list(gen_keys))
    refsets = {"content": contents, "currency": items, "item": items, "investment": inv_keys, "milestone": mils,
               "claim": claims, "gear": gear, "actor": actors, "action": actions}
    for r in T["conditions"]:
        v = r["v"]
        if v.get("owner") and v["owner"] not in owners:
            errs.add(f"조건의 대상 표가 없습니다: {v['owner']}", "conditions", r["ref"].get("owner"),
                     fix="contents / claims / growth / milestones / goals / play_goals / growth_systems / "
                         "growth_stages / campaign")
            continue
        if v.get("owner") and v.get("owner_key") and v["owner_key"] not in owners[v["owner"]]:
            errs.add(f"조건의 대상 키가 없습니다: {v['owner_key']}", "conditions", r["ref"].get("owner_key"),
                     key=v["owner_key"], fix="해당 표에 있는 키로 고치거나 이 조건 행을 지우세요")
        t = v.get("type")
        if t and v.get("ref") is not None:
            for p in COND_PARAMS.get(t, ()):
                if p in refsets and v["ref"] not in refsets[p]:
                    aff = [v.get("owner_key")] if v.get("owner_key") else []
                    errs.add(f"조건이 없는 키를 참조합니다: {v['ref']}", "conditions", r["ref"].get("ref"),
                             key=v.get("owner_key"), value=v["ref"], affects=aff,
                             fix="참조 키를 고치세요(삭제한 콘텐츠·품목을 참조하는 조건은 함께 지우세요)")
                elif p == "kind" and v["ref"] not in ("active", "variant"):
                    errs.add("습득 수 조건의 참조는 active 또는 variant", "conditions", r["ref"].get("ref"))
        if t and v.get("value") is not None and isinstance(v["value"], (int, float)) and v["value"] < 0:
            errs.add("조건 값은 음수일 수 없습니다", "conditions", r["ref"].get("value"))
    # ---------------- 팩 조립
    pack = OrderedDict()
    pack["pack"] = {"id": info.get("game") or "workbook", "version": str(info.get("version") or "0"),
                    "schema": info.get("schema") or "growth-pack/3", "title": info.get("title") or "",
                    "data_notice": info.get("notice") or "가상 데이터"}
    cur, its, caps = OrderedDict(), OrderedDict(), {}
    for k, r in items.items():
        v = r["v"]
        ex = v.get("extra") or {}
        if v.get("cls") == "item":
            d = {"name": v.get("name") or k}
            if v.get("scope"):
                d["scope"] = v["scope"]
            for x in ("role", "origin"):
                if v.get(x) is not None:
                    d[x] = v[x]
            d.update(ex)
            its[k] = d
        else:
            d = {"name": v.get("name") or k, "kind": v.get("cls") or "currency"}
            if v.get("role") is not None:
                d["role"] = v["role"]
            if v.get("origin") is not None:
                d["origin"] = v["origin"]
            if v.get("spendable") is not None:
                d["spendable"] = v["spendable"]
            d.update(ex)
            cur[k] = d
        if v.get("cap") is not None:
            caps[k] = v["cap"]
    pack["currencies"], pack["items"] = cur, its
    for k in COMBAT_KEYS:
        if k in combat:
            pack[k] = copy.deepcopy(combat[k])
    lvl = settings.get("levels")
    if T.get("levels"):
        lrows = sorted((r for r in T["levels"] if r["v"].get("xp") is not None), key=lambda r: r["v"].get("level") or 0)
        th = [r["v"]["xp"] for r in lrows]
        base = (lvl or {}).get("base")
        if base is not None and [r["v"].get("level") for r in lrows] != list(range(base + 1, base + 1 + len(lrows))):
            errs.add(f"레벨 표는 시작 레벨({base}) 다음부터 한 줄에 한 레벨씩 이어져야 합니다", "levels", None,
                     fix=f"{base + 1}, {base + 2}, … 순서로 빠짐없이 적으세요(시작 레벨은 설정 levels의 base)")
        pack["levels"] = {**(lvl or {}), "thresholds": th}
        lv = OrderedDict([("name", pack["levels"].get("name")), ("currency", pack["levels"].get("currency")),
                          ("thresholds", th)])
        lv.update({x: y for x, y in pack["levels"].items() if x not in lv})
        pack["levels"] = lv
    pack["regions"] = OrderedDict((k, {"name": r["v"].get("name") or k}) for k, r in regions.items())
    pg = OrderedDict()
    for k, r in gear.items():
        v = r["v"]
        ex = dict(v.get("extra") or {})
        more = ex.pop("more_effects", [])
        eff = []
        if v.get("stat"):
            e = {"stat": v["stat"], "line": v.get("line"), "value": v.get("value")}
            eff.append(e)
        g = {"name": v.get("name") or k, "slot": v.get("slot"), "ilvl": v.get("ilvl"), "tier": v.get("tier"),
             "effects": eff + more}
        g.update(ex)
        pg[k] = g
    pack["gear"] = pg
    pack["milestones"] = [{"id": k, "name": r["v"].get("name") or k, "region": r["v"].get("region"),
                           "when": conds.get(("milestones", k, "when"), [])} for k, r in mils.items()]
    # 콘텐츠·전투 프로필
    pc, prof_rates = OrderedDict(), defaultdict(dict)
    prof_names = list((combat.get("_profiles") or {}))
    for k, r in contents.items():
        v = r["v"]
        pr = profiles.get(v.get("profile") or "")
        prv = pr["v"] if pr else {}
        unlock = []
        if v.get("min_cycle") is not None:
            unlock.append({"type": "cycle", "min": v["min_cycle"]})
        unlock += conds.get(("contents", k, "unlock"), [])
        if v.get("max_cycle") is not None:
            unlock.append({"type": "cycle_at_most", "max": v["max_cycle"]})
        c = OrderedDict([("name", v.get("name") or k), ("kind", v.get("kind")), ("region", v.get("region")),
                         ("minutes", {"success": v.get("success_min"), "fail": v.get("fail_min")}),
                         ("unlock", unlock)])
        opps = OrderedDict((x[4:], prv[x]) for x in sorted(prv) if x.startswith("opp:") and prv[x])
        c["opportunities"] = opps
        c["interrupt"] = prv.get("interrupt") if prv.get("interrupt") is not None else 0
        for x in ("cycle_reset", "optional"):
            if v.get(x) is not None:
                c[x] = v[x]
        if prv.get("pattern"):
            c["pattern"] = prv["pattern"]
        ex = dict(v.get("extra") or {})
        des = ex.get("design")
        for x in ("act", "stage", "purpose", "reward_role", "alt_source"):
            if v.get(x) is None:
                continue
            if des is not None and x in ("purpose", "reward_role"):
                des["action_focus" if x == "purpose" else "role"] = v[x]
            else:
                c[x] = v[x]
        if v.get("profile") != k:
            c["profile"] = v.get("profile")
        c.update(ex)
        pc[k] = c
        for pn in prof_names:
            rate = prv.get("rate:" + pn)
            if rate is None:
                errs.add(f"전투 프로필 「{v.get('profile')}」에 {pn} 성공률이 없습니다", "profiles",
                         (pr or {}).get("ref", {}).get("key"), key=v.get("profile"),
                         fix="0~1 사이 성공률을 입력하세요", affects=[k])
                rate = 0.5
            prof_rates[pn][k] = rate
    pack["contents"] = pc
    # 지급표
    rules, claim_grants, grants_on = OrderedDict(), defaultdict(OrderedDict), defaultdict(list)
    rrows = sorted(T["rewards"], key=lambda r: (r["v"].get("order") is None, r["v"].get("order") or 0,
                                                 str(r["v"].get("rule")), str(r["v"].get("item"))))
    seen_pair = {}
    for r in rrows:
        v = r["v"]
        rid, src = v.get("rule"), v.get("source")
        if rid is None or src is None or v.get("item") is None:
            errs.add("규칙 키·출처 종류·품목을 모두 적어야 합니다", "rewards", r["ref"].get("rule") or f"A{r['row']}",
                     fix="한 행 = 한 규칙의 한 품목")
            continue
        if v["item"] not in items:
            errs.add(f"없는 품목입니다: {v['item']}", "rewards", r["ref"].get("item"), key=rid, value=v["item"],
                     fix="품목 표의 키를 쓰세요")
            continue
        q = v.get("qty")
        if q is None:
            errs.add("수량이 비어 있습니다(미정). 무지급이면 0을 쓰세요", "rewards", r["ref"].get("qty") or r["ref"].get("item"),
                     key=rid, fix="0 = 명시적 무지급")
            continue
        if q < 0:
            errs.add("수량은 음수일 수 없습니다", "rewards", r["ref"].get("qty"), key=rid, value=q, fix="0 이상의 정수")
            continue
        pair = (rid, v["item"])
        if pair in seen_pair:
            errs.add(f"같은 규칙에 같은 품목이 두 번 있습니다(중복 지급): {rid} · {v['item']}", "rewards", r["ref"].get("item"),
                     key=rid, fix=f"한 행으로 합치세요(처음 {seen_pair[pair]})")
            continue
        seen_pair[pair] = r["ref"].get("item")
        cells[("reward", rid, v["item"])] = f"{TABLES['rewards']['sheet']}!{r['ref'].get('qty') or r['ref'].get('item')}"
        is_item = v["item"] in its
        if (v.get("rule_extra") or {}).get("off") or (src == "claim" and v.get("source_key") in off_claims):
            continue
        if src == "content":
            if v.get("source_key") not in contents:
                errs.add(f"출처 콘텐츠가 없습니다: {v.get('source_key')}", "rewards", r["ref"].get("source_key"), key=rid,
                         fix="콘텐츠 표에 있는 키(삭제한 콘텐츠의 지급 행은 함께 지우세요)")
                continue
            if v.get("event") not in ("success", "first_success", "cycle_first_success", "success_count_after"):
                errs.add("활동 지급 사건이 아닙니다", "rewards", r["ref"].get("event"), key=rid,
                         fix="매 성공 / 계정 첫 성공 / 회차 첫 성공 / n회 성공 후")
                continue
            rule = rules.get(rid)
            if rule is None:
                rule = OrderedDict([("content", v["source_key"]), ("when", v["event"]), ("grant", OrderedDict())])
                if v["event"] == "success_count_after":   # 팩 규격 키는 at_count(n회째 성공에 1회), 선행 조건 없음
                    rule["after"] = []
                    rule["at_count"] = v.get("n") or 1
                rule.update(v.get("rule_extra") or {})
                rules[rid] = rule
            elif rule["content"] != v["source_key"] or rule["when"] != v["event"]:
                errs.add("같은 규칙 키인데 출처나 지급 사건이 다릅니다", "rewards", r["ref"].get("event"), key=rid,
                         fix="규칙 키를 나누거나 출처·사건을 맞추세요")
                continue
            elif v.get("rule_extra"):
                rule.update(v["rule_extra"])
            if v.get("chance") is not None:
                ch = v["chance"]
                if not (0 <= ch <= 1):
                    errs.add("지급 확률은 0~1입니다", "rewards", r["ref"].get("chance"), key=rid, value=ch, fix="예: 0.5")
                elif rule.get("chance", ch) != ch:
                    errs.add("같은 규칙의 품목끼리 지급 확률이 다릅니다", "rewards", r["ref"].get("chance"), key=rid,
                             value=ch, fix="규칙을 나누거나 확률을 맞추세요")
                elif ch < 1:
                    rule["chance"] = ch
            if is_item:
                if q not in (0, 1):
                    errs.add("보유품은 수량 1(또는 0)만 줄 수 있습니다", "rewards", r["ref"].get("qty"), key=rid, value=q)
                if q:
                    rule.setdefault("items", []).append(v["item"])
            else:
                rule["grant"][v["item"]] = q
            if v.get("classify") or v.get("basis") or v.get("policy"):
                rule.setdefault("_meta", {})[v["item"]] = {"classify": v.get("classify"), "basis": v.get("basis"),
                                                           "policy": v.get("policy"), "exception": v.get("exception")}
        elif src == "claim":
            if v.get("source_key") not in claims:
                errs.add(f"수령 키가 없습니다: {v.get('source_key')}", "rewards", r["ref"].get("source_key"), key=rid)
                continue
            claim_grants[v["source_key"]][v["item"]] = q
        elif src == "growth":
            if v.get("source_key") not in growth:
                errs.add(f"성장 키가 없습니다: {v.get('source_key')}", "rewards", r["ref"].get("source_key"), key=rid)
                continue
            if v.get("event") not in ("activity_success", "manual_claim"):
                errs.add("성장 효과 지급 사건이 아닙니다", "rewards", r["ref"].get("event"), key=rid,
                         fix="투자 후 활동 성공 / 투자 후 모두 성공하면 수령")
                continue
            for c in v.get("contents") or []:
                if c not in contents:
                    errs.add(f"자격 활동이 없습니다: {c}", "rewards", r["ref"].get("contents"), key=rid)
            gl = grants_on[v["source_key"]]
            ent = next((g for g in gl if g["_rid"] == rid), None)
            if ent is None:
                ent = {"_rid": rid, "method": v["event"], "contents": v.get("contents") or [],
                       "region": v.get("region"), "grant": OrderedDict(), "limit": v.get("limit")}
                gl.append(ent)
            ent["grant"][v["item"]] = q
    # 규칙 메타(분류)는 팩 밖 provenance로
    meta = {}
    for rid, rule in rules.items():
        if "_meta" in rule:
            meta[rid] = rule.pop("_meta")
    pack["reward_rules"] = rules
    pack["reward_plans"] = settings.get("reward_plans") or {"A": {"name": "기본 지급"}}
    pcl = OrderedDict()
    for k, r in claims.items():
        v = r["v"]
        c = OrderedDict([("name", v.get("name") or k), ("limit", v.get("limit") or "account_once"),
                         ("requires", conds.get(("claims", k, "requires"), [])),
                         ("grant", dict(claim_grants.get(k, {})))])
        ex = dict(v.get("extra") or {})
        note = ex.pop("site_note", None)
        if v.get("site_region") or v.get("earn_on"):
            site = {"region": v.get("site_region"), "earn_on": v.get("earn_on") or []}
            if note:
                site["note"] = note
            ex_site = ex.pop("site", None)
            c["site"] = site
        c.update(ex)
        for key2 in ("basis",):
            if key2 in c:
                c.move_to_end(key2)
        if "site" in c:
            c.move_to_end("site")
        pcl[k] = c
    pack["claims"] = pcl
    # 성장
    costs, effects = defaultdict(OrderedDict), defaultdict(list)
    for r in sorted(T["costs"], key=lambda r: (r["v"].get("order") is None, r["v"].get("order") or 0, r["row"])):
        v = dict(r["v"])
        if v.get("stage") is not None:
            sk = f"{v.get('growth')}@{v['stage']}"
            if v.get("growth") not in gtgt:
                errs.add(f"단계 비용의 대상 키가 없습니다: {v.get('growth')}", "costs", r["ref"].get("growth"),
                         fix="성장대상 표의 대상 키(단계 열이 있으면 반복 성장 비용)")
                continue
            if sk not in gen_keys:
                errs.add(f"대상의 단계 범위 밖입니다: {sk}", "costs", r["ref"].get("stage"), key=v.get("growth"),
                         fix="성장대상 표의 초기 단계+1 ~ 최대 단계")
                continue
            v["growth"] = sk
        elif v.get("growth") not in growth:
            errs.add(f"비용의 성장 키가 없습니다: {v.get('growth')}", "costs", r["ref"].get("growth"),
                     fix="성장 표의 키(삭제한 성장의 비용 행은 함께 지우세요)")
            continue
        if v.get("item") not in items:
            errs.add(f"비용 품목이 없습니다: {v.get('item')}", "costs", r["ref"].get("item"), key=v["growth"])
            continue
        q = v.get("qty")
        if q is None or q < 0:
            errs.add("비용 수량은 0 이상의 정수여야 합니다", "costs", r["ref"].get("qty") or r["ref"].get("item"),
                     key=v["growth"], value=q)
            continue
        it = items[v["item"]]["v"]
        if it.get("cls") == "progress" or it.get("spendable") is False:
            errs.add(f"누적 지표는 소비할 수 없습니다: {v['item']}", "costs", r["ref"].get("item"), key=v["growth"],
                     fix="누적 지표는 조건(누적 획득)으로 쓰고 비용에서 빼세요")
        if it.get("cls") == "item":
            errs.add(f"보유품은 비용으로 소비하지 않습니다(자격은 조건으로): {v['item']}", "costs", r["ref"].get("item"),
                     key=v["growth"], fix="조건 표에 「보유품」 조건으로 옮기세요")
        if v["item"] in costs[v["growth"]]:
            errs.add("같은 성장에 같은 비용 품목이 두 번 있습니다", "costs", r["ref"].get("item"), key=v["growth"])
            continue
        costs[v["growth"]][v["item"]] = q
        cells[("cost", v["growth"], v["item"])] = f"{TABLES['costs']['sheet']}!{r['ref'].get('qty')}"
    for r in sorted(T.get("effects") or [], key=lambda r: (r["v"].get("order") is None, r["v"].get("order") or 0,
                                                            r["row"])):
        v = r["v"]
        if v.get("growth") not in inv_keys:
            errs.add(f"효과의 성장 키가 없습니다: {v.get('growth')}", "effects", r["ref"].get("growth"))
            continue
        effects[v["growth"]].append(v)
    prio_names = settings.get("investment_priority.names") or []
    prio = OrderedDict((pn, []) for pn in prio_names)
    pinv = OrderedDict()
    for k, r in growth.items():
        v = r["v"]
        inv = OrderedDict([("name", v.get("name") or k), ("scope", v.get("scope") or "account")])
        if v.get("actor"):
            inv["actor"] = v["actor"]
        inv["requires"] = conds.get(("growth", k, "requires"), [])
        inv["cost"] = dict(costs.get(k, {}))
        effs, mod, party, eqe = [], None, None, []
        for e in effects.get(k, []):
            if e.get("kind") == "stat":
                d = {"stat": e.get("stat"), "line": e.get("line"), "value": e.get("value")}
                if e.get("gear"):
                    d["gear"] = e["gear"]
                d.update(e.get("extra") or {})
                effs.append(d)
            elif e.get("kind") == "mod":
                mod = OrderedDict()
                for x in ("action", "kind", "effect", "trigger", "window", "resource", "param", "condition", "group"):
                    src = "mod_kind" if x == "kind" else x
                    if e.get(src) is not None or x in ("condition",):
                        mod[x] = e.get(src)
                if e.get("action") and e["action"] not in actions:
                    errs.add(f"변형의 액션이 없습니다: {e['action']}", "effects", None, key=k)
                mod.update(e.get("extra") or {})
            elif e.get("kind") == "party":
                party = e.get("extra")
            elif e.get("kind") == "equip":
                d = OrderedDict((x, e[x]) for x in ("stat", "line", "value") if e.get(x) is not None)
                d.update(e.get("extra") or {})
                eqe.append(d)
        inv["effects"] = effs
        if v.get("makes_gear"):
            inv["makes_gear"] = v["makes_gear"]
        if v.get("teaches"):
            inv["teaches"] = v["teaches"]
        if mod is not None:
            inv["mod"] = mod
        if party is not None:
            inv["party"] = party
        if v.get("slot"):
            inv["slot"] = v["slot"]
        if eqe:
            inv["equip_effects"] = eqe
        ex = dict(v.get("extra") or {})
        des = ex.get("design")
        for x, dk in (("axis", "axis"), ("effect_text", "effect"), ("metric", "metric")):
            if v.get(x) is None:
                continue
            if des is not None and (dk in des or x != "axis"):
                des[dk] = v[x]
            else:
                inv[x] = v[x]
        inv.update(ex)
        gl = grants_on.get(k)
        if gl:
            inv["grants_on"] = [{x: g[x] for x in ("method", "contents", "region", "grant", "limit")} for g in gl]
        for pn in prio_names:
            n = v.get("prio:" + pn)
            if n is not None:
                prio[pn].append((n, k))
        pinv[k] = inv
    ipol, ipols = _invest_policy(T, settings, gsys, errs)
    for k, inv in _gen_growth(gsys, gtgt, gstage_rows, gen_keys, conds, costs, effects, ipol, errs):
        pinv[k] = inv
        for pn in prio:
            prio[pn].append((float("inf"), k))
    pack["investments"] = pinv
    # 목표(관측) · 행동 목표(플레이 규칙)
    pgo, ppg = OrderedDict(), OrderedDict()
    for k, r, owner in [(k, r, "goals") for k, r in goals.items()] + \
            [(k, r, "play_goals") for k, r in (play_goals or {}).items()]:
        v = r["v"]
        ex = dict(v.get("extra") or {})
        dt = ex.pop("design_target", None)
        tex = ex.pop("target_extra", {})
        g = OrderedDict()
        g["stage"] = v.get("label") or k
        g["name"] = v.get("name") or k
        g["population"] = v.get("population") or "all"
        g["scope"] = v.get("scope") or "character"
        if v.get("cycle") is not None:
            g["cycle"] = v["cycle"]
        if v.get("actor"):
            g["actor"] = v["actor"]
        if v.get("group"):
            g["group"] = v["group"]
        if v.get("groups"):
            g["groups"] = list(v["groups"])
        g["required_investments"] = v.get("required") or []
        if v.get("measure") is not None and not conds.get((owner, k, "target")):
            auto = _measure_target(v, gtgt, growth, mils)
            if auto is None:
                continue                        # 48차: 기준 미설정(또는 처음부터 충족) — 엔진 관측 목표로 만들지 않는다(평가는 tempo)
            t = OrderedDict([("type", "conditions"), ("min", 1), ("all", auto)])
        elif v.get("target_kind") == "conditions":
            t = OrderedDict([("type", "conditions"), ("min", v.get("min") if v.get("min") is not None else 1),
                             ("all", conds.get((owner, k, "target"), []))])
        elif v.get("target_kind") == "stat":
            t = OrderedDict([("stat", v.get("stat")), ("lines", v.get("lines") or []), ("min", v.get("min"))])
        else:
            t = OrderedDict()
        t.update(tex or {})
        g["target"] = t
        if v.get("deadline") is not None:
            g["deadline"] = {"unit": v.get("deadline_unit") or "play_minutes", "value": v["deadline"]}
        if dt or v.get("target_rate") is not None:
            dt = dict(dt or {})
            if v.get("target_rate") is not None:
                dt["min"] = v["target_rate"]
            g["design_target"] = dt
        for x in ("purpose",):
            if v.get(x) is not None:
                g[x] = v[x]
        for x, y in (("stage", "roadmap_stage"), ("axis", "axis"), ("need", "need"), ("delay_max", "delay_max"),
                     ("stock_min", "stock_min"), ("stock_max", "stock_max")):
            if v.get(x) is not None:
                g[y] = v[x]
        g.update(ex)
        off = [c["investment"] for c in (g["target"].get("all") or []) + [{"investment": x} for x in g["required_investments"]]
               if isinstance(c, dict) and c.get("investment") and c["investment"] not in pinv
               and _off_system(c["investment"], gen_keys, gtgt, gsys)]
        if off:
            # 47차: 꺼진 성장 시스템(조건 「성장 시스템 활성 N」)의 단계를 보는 목표는 오류가 아니라 「적용 범위 외」
            errs.add(f"목표 {k}: 꺼진 성장 시스템의 단계({', '.join(off[:3])})를 보므로 이번 실행에서 제외(적용 범위 외)",
                     owner, None, key=k, severity="warning")
            continue
        for r2 in g["required_investments"]:
            if r2 not in inv_keys:
                errs.add(f"목표의 필요 성장이 없습니다: {r2}", owner, r["ref"].get("required"), key=k)
        if owner == "goals":
            pgo[k] = g
        else:
            ppg[k] = g
    pack["goals"] = pgo
    profs = OrderedDict()
    for pn in prof_names:
        base = dict((settings.get("profiles." + pn) or {}))
        base["success"] = prof_rates[pn]
        profs[pn] = base
    pack["profiles"] = profs
    pack["cohorts"] = OrderedDict((k, {"profile": r["v"].get("profile"), "session_minutes": r["v"].get("session"),
                                       "label": r["v"].get("label") or k}) for k, r in cohorts.items())
    pol = OrderedDict()
    for x in ("choice",):
        pol[x] = settings.get("policies." + x)
    pol["investment_priority"] = OrderedDict(
        (pn, [k for _, k in sorted([t for t in lst if t[0] != float("inf")], key=lambda t: (t[0], t[1]))] +
         [k for n, k in lst if n == float("inf")]) for pn, lst in prio.items())
    if play_goals is not None:
        pol["play_goals"] = ppg
    if ipol is not None:
        pol["growth_farming"] = ipol.get("farming") or "existing"
    stops = [key for key, (tk, s) in gen_keys.items() if key in pinv and gtgt[tk]["v"].get("stop") is not None
             and s > int(gtgt[tk]["v"]["stop"])]
    if stops:
        pol["invest_stops"] = stops          # 48차: 플레이어의 행동 목표 단계 밖(평가 기준과 무관)
    for x in ("investment_timing", "actor_plans", "defaults", "groups"):
        if settings.get("policies." + x) is not None:
            pol[x] = settings["policies." + x]
    # 50차: 투자정책 표의 「투자 시점」이 실행 규칙이다(비우면 설정 표의 기본값). 예전에는 이 칸을 읽기만 하고 쓰지 않았다
    when = (ipol or {}).get("timing")
    if when and pol.get("defaults") and pol["defaults"].get("timing") != when:
        pol["defaults"] = OrderedDict(pol["defaults"], timing=when)
    for x, val in settings.items():
        if x.startswith("policies.") and x[9:] not in pol:
            pol[x[9:]] = val
    pack["policies"] = pol
    _compile51(T, pack, settings, gen_keys, errs)
    camp = OrderedDict(settings.get("campaign") or {})
    camp_full = OrderedDict()
    for x in ("max_cycles",):
        if x in camp:
            camp_full[x] = camp[x]
    camp_full["complete_when"] = conds.get(("campaign", "campaign", "complete_when"), [])
    for x, y in camp.items():
        if x not in camp_full:
            camp_full[x] = y
    if "inventory_caps" not in camp_full:
        camp_full["inventory_caps"] = caps
    rs_items = [k for k, r in items.items() if str(r["v"].get("carry") or "").strip() in ("초기화", "reset")]
    if rs_items and "reset_stock" not in camp_full:
        camp_full["reset_stock"] = rs_items
    rs_sys = [k for k, r in gsys.items() if r["v"].get("carry") == "reset" and r["v"].get("enabled") is not False]
    if rs_sys and "reset_growth" not in camp_full:
        camp_full["reset_growth"] = rs_sys
    order_c = ["max_cycles", "complete_when", "carry", "reset", "inventory_caps", "exchange", "note"]
    pack["campaign"] = OrderedDict(sorted(camp_full.items(), key=lambda kv: order_c.index(kv[0]) if kv[0] in order_c
                                          else 99))
    # 정책(유형·단계·계획)
    policy = None
    if T.get("pol_plans") is not None and T.get("pol_types") is not None:
        ptypes = _keyed(T, "pol_types", errs)
        pstages = _keyed(T, "pol_stages", errs) if T.get("pol_stages") is not None else {}
        plans = []
        for k, r in _keyed(T, "pol_plans", errs).items():
            v = r["v"]
            b = OrderedDict()
            for part in re.split(r"[;\n]", v.get("bindings") or ""):
                if "=" in part:
                    a, c = part.split("=", 1)
                    b[a.strip()] = c.strip()
            pl = OrderedDict([("id", k), ("kind", v.get("kind")), ("region", v.get("region")), ("goal", v.get("goal")),
                              ("focus", v.get("focus")), ("when", v.get("when")), ("min", v.get("min")),
                              ("max", v.get("max")), ("note", v.get("note")), ("ids", v.get("ids") or []),
                              ("bindings", b)])
            if v.get("forbid") is not None:
                pl["forbid"] = v["forbid"]
            pl.update(v.get("extra") or {})
            plans.append(pl)
            for cid, rid in b.items():
                if rid not in rules:
                    errs.add(f"정책 계획이 없는 지급 규칙에 연결돼 있습니다: {rid}", "pol_plans", r["ref"].get("bindings"),
                             key=k, fix="지급표의 규칙 키로 고치거나 연결을 지우세요")
        policy = OrderedDict([("format", "content-policy-seed/1"), ("policy_id", info.get("policy_id") or "workbook"),
                              ("version", str(info.get("policy_version") or "0.1")),
                              ("status", info.get("policy_status") or "draft"), ("study", pack["pack"]["id"]),
                              ("pack_id", pack["pack"]["id"]), ("pack_version", pack["pack"]["version"]),
                              ("types", OrderedDict((k, {x: r["v"].get(x) for x in ("name", "goal", "guide", "avoid",
                                                                                    "metric", "target")})
                                                    for k, r in ptypes.items())),
                              ("stages", OrderedDict((k, {x: r["v"].get(x) for x in ("name", "region", "goal")})
                                                     for k, r in pstages.items())),
                              ("plans", plans)])
    tempo = _tempo_meta(roadmap, goals, gtgt, gsys, gen_keys, growth, mils, errs, actors)
    road = {"stages": [dict(r["v"], _ref=f"{TABLES['roadmap']['sheet']}!{r['ref'].get('key')}") for r in roadmap.values()],
            "alloc": [r["v"] for r in T.get("alloc") or []],
            "exceptions": [r["v"] for r in T.get("exceptions") or []], "reward_meta": meta}
    _compile47(T, pack, errs)
    # 의미 검사(원산지·누적 지표·보유품 중복·금지)
    _semantic(pack, items, contents, rules, meta, cells, errs, T)
    # 40차 D: 지급 행별 정책 판정 재료(날짜 무관). 없는 정책 계획은 깨진 참조라 실행을 막는다
    from . import reward_policy
    pcheck = reward_policy.collect(T, pack, {k: TABLES[k]["sheet"] for k in TABLES})
    for f in reward_policy.evaluate(pcheck)["findings"]:
        if f["level"] == "run":
            errs.add(f["message"], "rewards", (f["cell"] or "").split("!")[-1] or None, key=f"{f['rule']}|{f['item']}",
                     col="정책", value=str(f["message"]).split(": ", 1)[-1],
                     fix="정책계획 표에 있는 계획 키로 고치거나 칸을 비우세요")
    _check_experiments(T, gsys, errs)
    econ_meta = _economy_meta(T, gsys, gtgt, gstage_rows, ipol, ipols, settings)
    out = {"errors": errs.errors(), "warnings": [e for e in errs.items if e["severity"] != "error"],
           "cells": {"|".join(map(str, k)): v for k, v in cells.items()}, "roadmap": road, "policy": policy,
           "policy_check": pcheck, "economy": econ_meta, "tempo": tempo,
           "info": info, "calc_version": CALC_VERSION}
    if T.get("evidence"):                               # 51차: 근거표는 실행에 쓰지 않는다. 결과의 규칙 발동 수와 나란히 보이려고 넘긴다
        out["evidence"] = [dict(r["v"], status_name=EVIDENCE.get(r["v"].get("status"), r["v"].get("status")), cell=f"{TABLES['evidence']['sheet']}!{r['ref'].get('key')}") for r in T["evidence"]]
    if T.get("flow_policy"):
        out["flow_policies"] = _flow_policies(T["flow_policy"], pack, errs)
        out["errors"] = errs.errors()
    if errs.errors():
        out["pack"] = None
        return out
    try:
        validate_pack(json.loads(json.dumps(pack)))
    except PackError as e:
        out["errors"] = [{"severity": "error", "message": f"실행 팩 검증 실패: {e}", "table": None, "sheet": None,
                          "cell": None, "key": None, "column": None, "value": None,
                          "fix": "메시지의 경로(콘텐츠·성장 키)를 엑셀에서 찾아 고치세요", "affects": []}]
        out["pack"] = None
        return out
    out["pack"] = json.loads(json.dumps(pack))
    out["pack_sha"] = _sha(out["pack"])
    out["summary"] = summarize(out["pack"], road)
    return out


def _tempo_meta(roadmap, goals, gtgt, gsys, gen_keys, growth, mils, errs, actors):
    """48차 첫 회차 템포의 평가 입력: 챕터(로드맵 행의 시작·종료 이벤트)와 성장 기준(성장목표 행의 측정 대상).
    실행 팩 밖에 둔다. 플레이어 행동·재화 흐름에는 쓰지 않는다."""
    chapters, prev = [], None
    for k, r in roadmap.items():
        v = r["v"]
        if v.get("enter") is None and v.get("exit") is None and v.get("plan_end") is None:
            continue
        for col, lab in (("enter", "시작 이벤트"), ("exit", "종료 이벤트")):
            _ref_ok(errs, "roadmap", r, col, "milestones", mils, lab)
        if v.get("exit") is None:
            errs.add("챕터의 종료 이벤트가 없습니다", "roadmap", r["ref"].get("exit") or r["ref"].get("key"), key=k,
                     fix="「사건」 표의 사건 키를 적으세요(실제로 일어나는 진행 사건)")
        if v.get("win_from") is not None and v.get("win_to") is not None and v["win_from"] > v["win_to"]:
            errs.add("허용 시간대의 시작이 끝보다 늦습니다", "roadmap", r["ref"].get("win_from"), key=k, value=v["win_from"])
        chapters.append({"key": k, "order": len(chapters) + 1, "name": v.get("name") or k, "cycle": v.get("cycle") or 1,
                         "act": v.get("act"), "act_name": v.get("act_name"), "level": v.get("level"),
                         "enter": v.get("enter") or prev, "exit": v.get("exit"),
                         "enter_name": (mils.get(v.get("enter") or prev) or {}).get("v", {}).get("name"),
                         "exit_name": (mils.get(v.get("exit")) or {}).get("v", {}).get("name"),
                         "plan": v.get("plan_end"), "win_from": v.get("win_from"), "win_to": v.get("win_to"),
                         "intent": v.get("intent"), "activities": v.get("activities"), "basis": v.get("plan_basis"),
                         "row": r["row"], "cell": f"{TABLES['roadmap']['sheet']}!{r['ref'].get('plan_end') or r['ref'].get('key')}"})
        prev = v.get("exit") or prev
    keys = {c["key"] for c in chapters}
    crit = []
    for k, r in goals.items():
        v = r["v"]
        m = v.get("measure")
        if m is None:
            continue
        kind, info = _measure_of(m, gtgt, gsys, gen_keys, growth, mils)
        if kind is None:
            errs.add(f"측정 대상이 없습니다: {m}", "goals", r["ref"].get("measure"), key=k, col="측정 대상", value=m,
                     fix="성장대상 표의 대상 키, 성장 표의 성장 키, 사건 키 또는 level")
            continue
        if keys and v.get("stage") not in keys:
            errs.add(f"성장 기준의 챕터가 없습니다: {v.get('stage')}", "goals", r["ref"].get("stage") or r["ref"].get("key"),
                     key=k, value=v.get("stage"), fix="로드맵 표에서 시작·종료 이벤트가 있는 행의 단계 키")
        if v.get("actor") is not None and v["actor"] not in actors:
            errs.add(f"성장 기준의 캐릭터가 없습니다: {v['actor']}", "goals", r["ref"].get("actor") or r["ref"].get("key"), key=k,
                     col="캐릭터", value=v["actor"], fix="원본에 있는 캐릭터: " + ", ".join(sorted(actors)))
        elif v.get("actor") is None and v.get("scope") != "account" and len(actors) > 1:
            errs.add("캐릭터가 여럿인 원본의 성장 기준에는 적용 캐릭터가 있어야 합니다", "goals", r["ref"].get("key"), key=k, col="캐릭터",
                     fix="캐릭터를 적거나, 계정 전체의 성장이면 범위를 「계정」으로 바꾸세요(여러 캐릭터 값을 합치지 않습니다)")
        if v.get("deadline") is not None and (v.get("deadline_unit") or "play_minutes") != "play_minutes":
            errs.add("성장 기준의 마감 단위는 누적 플레이 분입니다", "goals", r["ref"].get("deadline_unit"), key=k)
        if v.get("target_rate") is not None and not 0 < v["target_rate"] <= 1:
            errs.add("목표 달성률은 0 초과 1 이하", "goals", r["ref"].get("target_rate"), key=k, value=v["target_rate"])
        need = v.get("need") or "optional"
        crit.append({"key": k, "order": len(crit) + 1, "name": v.get("name") or k, "chapter": v.get("stage"),
                     "scope": v.get("scope") or "character", "actor": v.get("actor"), "axis": v.get("axis"), "need": need,
                     "measure": m, "kind": kind, "unit": v.get("unit") or info.get("unit"), "op": v.get("op") or "ge",
                     "value": v.get("min"), "bundle": v.get("bundle"), "plan": v.get("deadline"),
                     "rate": v.get("target_rate"), "p90_max": v.get("p90_max"), "p95_max": v.get("p95_max"),
                     "basis": v.get("basis"), "purpose": v.get("purpose"), "target_name": info.get("name"),
                     "gear": info.get("gear"), "off": bool(info.get("off")), "row": r["row"],
                     "cell": f"{TABLES['goals']['sheet']}!{r['ref'].get('min') or r['ref'].get('key')}"})
    return {"chapters": chapters, "criteria": crit}


def _measure_of(m, gtgt, gsys, gen_keys, growth, mils):
    """측정 대상 키 → (종류, 표시 정보). 종류: target 반복 성장 단계 / once 단발 성장 / event 사건 / level 레벨."""
    if m in gtgt:
        v = gtgt[m]["v"]
        sv = (gsys.get(v.get("system")) or {}).get("v", {})
        return "target", {"name": v.get("name") or m, "unit": v.get("unit") or "단계", "gear": v.get("gear"),
                          "off": sv.get("enabled") is False}
    if m in growth:
        return "once", {"name": growth[m]["v"].get("name") or m, "unit": "보유"}
    if m in mils:
        return "event", {"name": mils[m]["v"].get("name") or m, "unit": "충족"}
    if m == "level":
        return "level", {"name": "레벨", "unit": "레벨"}
    return None, {}


def _measure_target(v, gtgt, growth, mils):
    """성장 기준 행의 엔진 관측용 조건(이상 비교). 평가는 tempo가 저장된 기록으로 한다."""
    m, n = v.get("measure"), v.get("min")
    if m in gtgt:
        lo = int(gtgt[m]["v"].get("start") or 0)
        if n is None or int(n) <= lo or int(n) > int(gtgt[m]["v"].get("max") or 0):
            return None
        return [{"type": "invested", "investment": stage_key(m, n)}]
    if m in growth:
        return [{"type": "invested", "investment": m}]
    if m in mils:
        return [{"type": "milestone", "milestone": m}]
    if m == "level" and n is not None:
        return [{"type": "level", "min": int(n)}]
    return None


def _compile47(T, pack, errs):
    """47차: 초기 보유(start_stock) · 변환(conversions) · 지급 확률 결과표(draws) 검사와 팩 반영."""
    cur = pack["currencies"]
    stock = OrderedDict()
    for r in T.get("start_stock") or []:
        v = r["v"]
        k, q = v.get("item"), v.get("qty")
        if k is None:
            continue
        if k not in cur:
            errs.add(f"초기 보유의 품목이 없습니다: {k}", "start_stock", r["ref"].get("item"), key=k, value=k,
                     fix="품목 표에 있는 재화·재료 키로 고치세요")
            continue
        if q is None or q < 0:
            errs.add(f"초기 보유 수량은 0 이상의 정수: {k}", "start_stock", r["ref"].get("qty"), key=k, value=q)
            continue
        if k in stock:
            errs.add(f"초기 보유에 같은 품목이 두 번 있습니다: {k}", "start_stock", r["ref"].get("item"), key=k)
            continue
        if q:
            stock[k] = q
    if stock:
        pack["start_stock"] = stock
    lines = {}
    for r in T.get("conv_lines") or []:
        lines.setdefault(r["v"].get("conv"), []).append(r)
    convs = OrderedDict()
    for r in sorted(T.get("conversions") or [], key=lambda r: (r["v"].get("order") or 0, r["row"])):
        v = r["v"]
        k = v.get("key")
        if k is None:
            continue
        if k in convs:
            errs.add(f"같은 변환 키가 두 번 있습니다: {k}", "conversions", r["ref"].get("key"), key=k)
            continue
        c = OrderedDict([("name", v.get("name") or k), ("kind", v.get("kind") or "exchange"),
                         ("trigger", v.get("trigger") or "need"), ("inputs", OrderedDict()), ("outputs", OrderedDict())])
        if v.get("status"):
            c["status"] = v["status"]
        if v.get("limit_count") is not None:
            if v["limit_count"] <= 0:
                errs.add(f"한도 횟수는 1 이상: {k}", "conversions", r["ref"].get("limit_count"), key=k)
            c["limit"] = {"count": v["limit_count"], "period": v.get("limit_period") or "none"}
        if v.get("rolls") is not None:
            c["rolls"] = v["rolls"]
        draws = []
        for lr in lines.get(k, []):
            lv = lr["v"]
            it, q = lv.get("item"), lv.get("qty")
            if it not in cur:
                errs.add(f"변환 줄의 품목이 없습니다: {it}", "conv_lines", lr["ref"].get("item"), key=k, value=it,
                         fix="품목 표의 재화·재료 키로 고치세요")
                continue
            if q is None or q <= 0:
                errs.add(f"변환 줄 수량은 1 이상의 정수: {k} {it}", "conv_lines", lr["ref"].get("qty"), key=k, value=q)
                continue
            side = lv.get("side") or "in"
            if side == "draw":
                ch = lv.get("chance")
                if ch is None or not 0 < ch <= 1:
                    errs.add(f"확률 결과의 확률은 0~1: {k} {it}", "conv_lines", lr["ref"].get("chance"), key=k, value=ch)
                    continue
                draws.append({"p": ch, "grant": {it: q}})
            else:
                tgt = c["inputs"] if side == "in" else c["outputs"]
                tgt[it] = tgt.get(it, 0) + q
        if draws:
            if sum(d["p"] for d in draws) > 1 + 1e-9:
                errs.add(f"확률 결과의 합이 1을 넘습니다: {k} ({sum(d['p'] for d in draws):.4f})", "conv_lines", None, key=k)
            c["draws"] = draws
        if not c["inputs"]:
            errs.add(f"변환에 입력이 없습니다: {k} (무료 무한 지급이 되지 않게)", "conversions", r["ref"].get("key"), key=k,
                     fix="교환제작줄 표에 구분=입력 행을 적으세요")
        if not c["outputs"] and not draws:
            errs.add(f"변환에 출력이 없습니다: {k}", "conversions", r["ref"].get("key"), key=k)
        c.update(v.get("extra") or {})
        convs[k] = c
    for k in lines:
        if k not in convs:
            errs.add(f"교환제작줄이 없는 변환을 가리킵니다: {k}", "conv_lines", None, key=k)
    if convs:
        pack["conversions"] = convs
    for rid, rule in pack["reward_rules"].items():
        ds = rule.get("draws")
        if not ds:
            continue
        tot = 0.0
        for d in ds:
            tot += float(d.get("p") or 0)
            for it in (d.get("grant") or {}):
                if it not in cur:
                    errs.add(f"지급 확률 결과표의 품목이 없습니다: {rid} {it}", "rewards", None, key=rid, value=it)
        if tot > 1 + 1e-9:
            errs.add(f"지급 확률 결과표의 합이 1을 넘습니다: {rid} ({tot:.4f})", "rewards", None, key=rid)


def _compile51(T, pack, settings, gen_keys, errs):
    """51차: 달력 시각·지갑(설정 표) · 입장 능력치 · 대체 지급 방식 → 실행 팩. 근거표는 실행에 쓰지 않고 키만 검사한다."""
    if settings.get("calendar.clock") is not None:
        pack["calendar"] = dict(pack.get("calendar") or {}, clock=settings["calendar.clock"])
    if settings.get("wallets") is not None:
        pack["wallets"] = settings["wallets"]
    for r in T.get("entry") or []:
        v = r["v"]
        c = pack["contents"].get(v.get("content"))
        if c is None:
            errs.add(f"입장 능력치의 콘텐츠가 없습니다: {v.get('content')}", "entry", r["ref"].get("content"), key=v.get("content"),
                     fix="콘텐츠 표에 있는 키")
            continue
        if v.get("stat") not in pack["stats"] or v.get("min") is None:
            errs.add("입장 능력치에는 있는 능력치 키와 최소값이 필요합니다", "entry", r["ref"].get("stat") or r["ref"].get("content"),
                     key=v.get("content"), value=v.get("stat"), fix=f"능력치 키: {', '.join(pack['stats'])}")
            continue
        e = {"stat": v["stat"], "min": v["min"], "use": v.get("use") is not False}
        if v.get("basis"):
            e["basis"] = v["basis"]
        c.setdefault("entry", []).append(e)
    for r in T.get("runs") or []:
        v = r["v"]
        c = pack["contents"].get(v.get("content"))
        if c is None or c.get("runs"):
            errs.add(f"출정 횟수의 콘텐츠가 없거나 두 번 적혔습니다: {v.get('content')}", "runs", r["ref"].get("content"), key=v.get("content"),
                     fix="콘텐츠 표에 있는 키를 한 줄에 하나씩")
            continue
        if not v.get("count") or v["count"] < 1:
            errs.add("성공 횟수는 1 이상의 정수여야 합니다(제한이 없으면 행을 지우세요)", "runs", r["ref"].get("count") or r["ref"].get("content"), key=v.get("content"))
            continue
        c["runs"] = {"count": v["count"], "period": v.get("period") or "day"}
        for k in ("permit", "basis"):
            if v.get(k):
                c["runs"][k] = v[k]
    plans = OrderedDict()
    for r in T.get("alt_pay") or []:
        v = r["v"]
        key = stage_key(v.get("growth"), v.get("stage"))
        if key not in gen_keys:
            errs.add(f"대체 지급의 성장 단계가 없습니다: {key}", "alt_pay", r["ref"].get("growth") or r["ref"].get("plan"), key=v.get("plan"),
                     fix="성장대상 표의 대상 키와 그 범위 안의 단계")
            continue
        rows = plans.setdefault(v.get("plan"), [])
        inv = pack["investments"].get(key)
        if inv is None:                          # 꺼진 성장 시스템의 단계(이번 조건에서는 쓰지 않는다)
            continue
        if v.get("item") not in pack["currencies"] or not v.get("qty") or v["qty"] < 0:
            errs.add("대체 지급에는 품목 표의 품목과 1 이상의 수량이 필요합니다", "alt_pay", r["ref"].get("item") or r["ref"].get("plan"),
                     key=v.get("plan"), value=v.get("item"))
            continue
        if v.get("rate") is None:
            errs.add("성공 확률이 비어 있습니다. 확인하지 못했으면 이 방식을 켜지 말고 근거표에 사유를 적으세요", "alt_pay",
                     r["ref"].get("rate") or r["ref"].get("plan"), key=v.get("plan"), fix="0 초과 1 이하")
            continue
        cost = {v["item"]: v["qty"]}
        if v.get("cost"):
            for c, n in inv["cost"].items():
                cost[c] = cost.get(c, 0) + n
        rows.append({"id": v["item"], "investment": key, "cost": cost, "rate": v["rate"]})
    for r in T.get("aid") or []:                 # 52차 보조재: 원래 비용에 품목을 더 넣고, 확률을 더한다. 53차: 대체 투입 · 실패 횟수부터 · 순위 · 부족할 때의 행동
        v = r["v"]

        def bad(msg, col, fix=None):
            errs.add(msg, "aid", r["ref"].get(col) or r["ref"].get("plan"), key=v.get("plan"), value=v.get(col), fix=fix)
        if v.get("cap") is not None and v.get("stage") is not None and v["stage"] - 1 > v["cap"]:
            bad(f"현재 +{v['stage'] - 1} 장비에는 쓸 수 없는 재료입니다(현재 +{v['cap']}까지)", "cap", "사용할 수 있는 단계만 남기세요")
            continue
        key = stage_key(v.get("growth"), v.get("stage"))
        if key not in gen_keys:
            bad(f"보조재의 성장 단계가 없습니다: {key}", "growth", "성장대상 표의 대상 키와 그 범위 안의 단계")
            continue
        rows = plans.setdefault(v.get("plan"), [])
        inv = pack["investments"].get(key)
        if inv is None:
            continue
        if "chance" not in inv:
            bad(f"실패가 없는 단계에는 보조재를 넣을 수 없습니다: {key}", "stage", "성공 확률이 있는 단계")
            continue
        if v.get("item") not in pack["currencies"] or not v.get("qty") or v["qty"] < 0:
            bad("보조재에는 품목 표의 품목과 1 이상의 수량이 필요합니다", "item")
            continue
        if not v.get("add") or not 0 < v["add"] <= 1:
            bad("더하는 확률은 0 초과 1 이하여야 합니다", "add", "3%p면 0.03")
            continue
        if any(v.get(c) is not None and v[c] < 0 for c in ("fails", "rank")):
            bad("실패 횟수와 순위는 0 이상의 정수여야 합니다", "fails")
            continue
        cost = dict(inv["cost"])
        if v.get("drop_item") or v.get("drop_qty"):
            n = v.get("drop_qty") or 0
            if not v.get("drop_item") or n < 1 or n > cost.get(v["drop_item"], 0):
                bad("대체 품목과 수량은 이 단계의 원래 비용 안에서 정해야 합니다", "drop_qty", f"원래 비용: {cost.get(v.get('drop_item'), 0)}")
                continue
            cost[v["drop_item"]] -= n
            if not cost[v["drop_item"]]:
                del cost[v["drop_item"]]
        cost[v["item"]] = cost.get(v["item"], 0) + v["qty"]
        row = {"id": v["item"], "investment": key, "cost": cost, "add": v["add"], "wait": False}
        row.update({k: x for k, x in (("fails", v.get("fails")), ("rank", v.get("rank")), ("short", v.get("short"))) if x is not None})
        if any((x.get("fails") or 0, x.get("rank") or 1) == (row.get("fails") or 0, row.get("rank") or 1) for x in rows if x["investment"] == key):
            bad(f"같은 단계에서 같은 시도에 두 재료를 함께 넣을 수 없습니다: {key}", "rank", "순위를 다르게 적으면 큰 순위를 먼저 씁니다")
            continue
        rows.append(row)
    if plans:
        pack["policies"]["alt_plans"] = plans


def _flow_policies(rows, pack, errs):
    """52차 「재화정책」 표: 판정에 필요한 칸이 비었거나 없는 콘텐츠·재화를 가리키면 그 칸을 알려 준다. 실행 팩에는 넣지 않는다."""
    out = []
    for r in rows:
        v, ref = dict(r["v"]), r["ref"]
        v["contents"], v["items"], v["check"] = list(v.get("contents") or []), list(v.get("items") or []), v.get("check") or "none"

        def bad(msg, col, fix):
            errs.add(msg, "flow_policy", ref.get(col) or ref.get("key"), key=v.get("key"), col=col, fix=fix)
        gone = [c for c in v["contents"] if c not in pack["contents"]]
        if gone:
            bad(f"재화 정책의 콘텐츠가 없습니다: {', '.join(gone)}", "contents", "콘텐츠 표에 있는 키로 고치세요")
        gone = [c for c in v["items"] if c not in pack["currencies"]]
        if gone:
            bad(f"재화 정책의 재화가 없습니다: {', '.join(gone)}", "items", "품목 표에 있는 키로 고치세요")
        if not v.get("text"):
            bad("정책 문장이 비어 있습니다", "text", "이 콘텐츠가 그 재화를 왜, 얼마나 주는지 한 문장으로 적으세요")
        if v["check"] in flowplan.NEED_ITEM and not v["items"]:
            bad("이 판정 기준에는 재화가 필요합니다", "items", "품목 키를 적거나 판정 기준을 바꾸세요")
        if v["check"] in ("runs_day", "runs_week") and not v["contents"]:
            bad("횟수를 보는 정책에는 대상 콘텐츠가 필요합니다", "contents", "콘텐츠 키를 적으세요")
        if v["check"] != "none" and v.get("lo") is None and v.get("hi") is None:
            bad("허용 범위가 비어 있습니다", "lo", "최소나 최대 가운데 하나를 적거나 판정 기준을 「문장만」으로 바꾸세요")
        if v.get("lo") is not None and v.get("hi") is not None and v["lo"] > v["hi"]:
            bad("최소가 최대보다 큽니다", "lo", "두 값을 확인하세요")
        v["nature_name"] = POLICY_NATURE.get(v.get("nature"), "-")
        v["cell"] = f"{TABLES['flow_policy']['sheet']}!{ref.get('key')}"
        out.append(v)
    return out


def _semantic(pack, items, contents, rules, meta, cells, errs, T):
    """원산지 위반, 누적 지표 소비, 보유품 중복 부여(반복 지급), 회차 조건. 다른 품목이 정상이어도 각 행에 표시."""
    ref = {}
    for r in T["rewards"]:
        ref[(r["v"].get("rule"), r["v"].get("item"))] = r["ref"].get("item")
    for rid, rule in rules.items():
        c = pack["contents"].get(rule["content"]) or {}
        for cur in list(rule.get("grant", {})) + list(rule.get("items", [])):
            it = items.get(cur)
            if not it:
                continue
            o = it["v"].get("origin")
            if o and c.get("region") and o != c.get("region") and it["v"].get("cls") == "material":
                m = (meta.get(rid) or {}).get(cur) or {}
                if m.get("classify") != "excluded" and not m.get("exception"):
                    errs.add(f"지역 위반: {it['v'].get('name')}은(는) {o} 생산 재료인데 {c.get('region')} 활동에서 지급합니다",
                             "rewards", ref.get((rid, cur)), key=rid, value=cur,
                             fix="생산 지역의 활동으로 옮기거나 예외 키와 근거를 적으세요",
                             severity="error" if (meta.get(rid) or {}).get(cur, {}).get("classify") else "warning",
                             affects=[rule["content"]])
        for it_ in rule.get("items", []):
            if rule["when"] in ("success", "success_count_after"):
                errs.add(f"보유품 중복 부여: {it_}을(를) 매 성공마다 줍니다", "rewards", ref.get((rid, it_)), key=rid,
                         fix="보유품은 계정 첫 성공 지급으로 옮기세요")
    _prereq_cycles(pack, errs, T)
    _unsupplied(pack, errs, T)


def _unsupplied(pack, errs, T):
    """비용으로 쓰는 재화·재료인데 지급처(활동·별도 수령·성장 효과)가 하나도 없으면 오류. 그 성장은 영원히 살 수 없다."""
    supplied = set()
    for r in pack["reward_rules"].values():
        supplied |= set(r.get("grant", {}))
    for c in pack.get("claims", {}).values():
        supplied |= set((c.get("grant") or {}))
    for inv in pack["investments"].values():          # 성장 효과 지급(투자 후 활동 성공·투자 후 수령)도 지급처
        for g in inv.get("grants_on") or []:
            supplied |= set(g.get("grant") or {})
    for r in pack["reward_rules"].values():           # 47차: 확률 결과표
        for d in r.get("draws") or []:
            supplied |= set(d.get("grant") or {})
    for c in (pack.get("conversions") or {}).values():  # 47차: 교환·제작·분해·개봉 출력
        supplied |= set(c.get("outputs") or {})
        for d in c.get("draws") or []:
            supplied |= set(d.get("grant") or {})
    supplied |= set(pack.get("start_stock") or {})    # 47차: 초기 보유도 공급(유한)
    users = {}
    for iid, inv in pack["investments"].items():
        for cur, q in (inv.get("cost") or {}).items():
            if q:
                users.setdefault(cur, []).append(iid)
    cell = {r["v"].get("key"): r["ref"].get("key") for r in T.get("items") or []}
    # 47차: 경제 실험 원본(전투 기반 validation.shortage=result)은 공급처 없는 품목을 실행 결과(부족)로 보인다
    as_result = ((pack.get("validation") or {}).get("shortage") == "result")
    for cur, iids in users.items():
        if cur not in supplied and cur in pack["currencies"]:
            if as_result:
                errs.add(f"사용처가 {len(iids)}곳 있는데 지급처가 없습니다: {cur} — 부족은 실행 결과로 보고(경제 실험 원본)",
                         "items", cell.get(cur), key=cur, severity="warning",
                         fix="공급처 자료를 찾으면 지급표·교환제작에 추가하세요", affects=iids[:12])
                continue
            errs.add(f"사용처가 {len(iids)}곳 있는데 지급처가 없습니다: {cur}", "items", cell.get(cur), key=cur,
                     fix="지급표에 이 품목을 주는 행을 추가하거나 성장비용에서 빼세요", affects=iids[:12])


def _cond_refs(conds):
    """조건 목록에서 선행 관계(성장 완료·콘텐츠 성공)만 뽑는다. 「하나 이상」 안쪽도 본다."""
    for c in conds or []:
        t = c.get("type")
        if t == "invested" and c.get("investment"):
            yield ("growth", c["investment"])
        elif t in ("cleared", "cleared_in_cycle") and c.get("content"):
            yield ("content", c["content"])
        elif t == "any":
            yield from _cond_refs(c.get("of") or [])


def _prereq_cycles(pack, errs, T):
    """선행 조건 순환(A가 B를 요구하고 B가 A를 요구)을 찾아 조건 행에 표시한다. 순환이 있으면 영원히 열리지 않는다."""
    graph = {}
    for k, c in pack["contents"].items():
        graph[("content", k)] = list(_cond_refs(c.get("unlock")))
    for k, inv in pack["investments"].items():
        graph[("growth", k)] = list(_cond_refs(inv.get("requires")))
    color, stack, found = {}, [], []

    def dfs(n):
        color[n] = 1
        stack.append(n)
        for m in graph.get(n, []):
            if m not in graph:
                continue
            if color.get(m) == 1:
                found.append(stack[stack.index(m):] + [m])
            elif not color.get(m):
                dfs(m)
        stack.pop()
        color[n] = 2

    for n in graph:
        if not color.get(n):
            dfs(n)
    rows = {}
    for r in T.get("conditions") or []:
        v = r["v"]
        rows.setdefault((v.get("owner"), v.get("owner_key"), v.get("ref")), r["ref"].get("ref") or r["ref"].get("owner_key"))
    owner_of = {"content": "contents", "growth": "growth"}
    seen = set()
    for cyc in found:
        key = frozenset(cyc)
        if key in seen:
            continue
        seen.add(key)
        a, b = cyc[0], cyc[1]
        cell = rows.get((owner_of[a[0]], a[1], b[1]))
        errs.add("선행 조건이 순환합니다: " + " → ".join(x[1] for x in cyc), "conditions", cell, key=a[1],
                 fix="순환하는 조건 중 하나를 지우세요(어느 쪽도 먼저 열리지 않습니다)",
                 affects=[x[1] for x in cyc])


def summarize(pack, road):
    from collections import Counter
    kinds = Counter(c["kind"] for c in pack["contents"].values())
    cls = Counter(("item" if k in pack.get("items", {}) else pack["currencies"][k].get("kind", "currency"))
                  for k in list(pack["currencies"]) + list(pack.get("items", {})))
    return {"contents": len(pack["contents"]), "kinds": dict(kinds),
            "regions": len(pack.get("regions", {})), "items": len(pack["currencies"]) + len(pack.get("items", {})),
            "item_classes": dict(cls), "growth": len(pack["investments"]),
            "cost_rows": sum(len(i.get("cost", {})) for i in pack["investments"].values()),
            "reward_rules": len(pack["reward_rules"]),
            "reward_rows": sum(len(r.get("grant", {})) + len(r.get("items", [])) for r in pack["reward_rules"].values()),
            "claims": len(pack.get("claims", {})), "goals": len(pack.get("goals", {})),
            "roadmap_stages": len(road.get("stages", [])), "actors": len(pack.get("actors", {})),
            "builds": len(pack.get("builds", {}))}


def combat_with_meta(combat, pack=None):
    """동적 열(프로필 성공률·발동 기회·우선순위 목록)을 위한 메타를 붙인다."""
    c = dict(combat)
    if pack is not None:
        c["_profiles"] = {k: {"name": v.get("name", k)} for k, v in pack["profiles"].items()}
        c["_priorities"] = list(pack["policies"].get("investment_priority", {}))
    return c


def export_workbook(pack, policy=None, roadmap=None, title=None, combat_ref=None, info=None, created=None):
    combat = combat_with_meta(combat_base_of(pack), pack)
    T, _ = export_model(pack, policy, roadmap, combat_ref=combat_ref, info=info)
    lists = OrderedDict()
    lists["regions"] = list(pack.get("regions", {}))
    lists["items"] = list(pack["currencies"]) + list(pack.get("items", {}))
    lists["contents"] = list(pack["contents"])
    lists["milestones"] = [m["id"] for m in pack.get("milestones", [])]
    lists["roadmap"] = [r["key"] for r in (roadmap or {}).get("stages", [])]
    lists["growth"] = list(pack["investments"])
    lists["profiles"] = [r["key"] for r in T["profiles"]]
    lists["actors"] = list(pack.get("actors", {}))
    lists["gear"] = list(pack.get("gear", {}))
    for k in list(lists):
        if not lists[k]:
            del lists[k]
    _fill_views(T, pack)
    return write_workbook(T, combat, title=title or pack["pack"].get("title", ""), lists=lists, created=created)


def source_tables(data, combat):
    """엑셀 원본 → 표별 입력 행(dict 목록). 계산 열은 버린다. 없는 표는 빠진다(구버전 원본)."""
    T, _ = load_rows(read_book(data), combat)
    return OrderedDict((tid, [dict(r["v"]) for r in rows]) for tid, rows in T.items() if rows is not None)


ROW_KEYS = {"rewards": "rule", "costs": "growth", "growth_stages": "target", "reward_plans": "key"}


def source_rows(data, combat, key, limit=40):
    """51차: 결과의 키(콘텐츠·지급 규칙·교환·수령·성장 단계·목표) 하나가 적힌 원본 표 행들. 화면에서 거래를 원본 칸까지 거슬러 볼 때 쓴다.
    반환 [{"sheet", "row", "table", "cells": [(열 이름, 칸 주소, 값)]}] — 값이 있는 칸만."""
    T, _ = load_rows(read_book(data), combat)
    base, _, stage = str(key).partition("@")
    out = []
    for tid, rows in T.items():
        cols = TABLES[tid]["cols"]
        kc = ROW_KEYS.get(tid) or next((c.key for c in cols if c.kind == "key"), None)
        if not rows or not kc:
            continue
        for r in rows:
            v = r["v"]
            if v.get(kc) != key and not (stage and v.get(kc) == base and (str(v.get("stage")) == stage or tid == "growth_targets")):
                continue
            ref = r["ref"].get(kc) or next(iter(r["ref"].values()), None)
            out.append({"table": tid, "sheet": TABLES[tid]["sheet"], "row": int(re.sub(r"\D", "", ref)) if ref else None,
                        "cells": [(c.label, f"{TABLES[tid]['sheet']}!{r['ref'].get(c.key)}", v[c.key]) for c in cols
                                  if v.get(c.key) not in (None, "", []) and r["ref"].get(c.key)]})
            if len(out) >= limit:
                return out
    return out


def write_source(tables, combat, pack, title="", created=None):
    """표별 입력 행 → 엑셀 원본(같은 서식). 계산 열은 컴파일한 팩으로 다시 채운다."""
    tabs = OrderedDict((tid, copy.deepcopy(tables.get(tid) or [])) for tid in TABLES)
    lists = OrderedDict()
    lists["regions"] = [r["key"] for r in tabs["regions"]]
    lists["items"] = [r["key"] for r in tabs["items"]]
    lists["contents"] = [r["key"] for r in tabs["contents"]]
    lists["milestones"] = [r["key"] for r in tabs["milestones"]]
    lists["roadmap"] = [r["key"] for r in tabs["roadmap"]]
    lists["growth"] = [r["key"] for r in tabs["growth"]]
    lists["profiles"] = [r["key"] for r in tabs["profiles"]]
    lists["actors"] = list(combat.get("actors") or {})
    lists["gear"] = [r["key"] for r in tabs["gear"]]
    for k in list(lists):
        if not lists[k]:
            del lists[k]
    if pack is not None:
        _fill_views(tabs, pack)
    return write_workbook(tabs, combat, title=title, lists=lists, created=created)


def _gate_text(pack, ev, describe):
    """챕터 종료 사건의 실제 조건을 사람이 읽는 말로(사건 조건 + 그 사건이 보는 콘텐츠의 입장 조건)."""
    m = next((x for x in pack.get("milestones") or [] if x["id"] == ev), None)
    if m is None:
        return None
    out = []
    for c in m.get("when") or []:
        out.append(describe(c, pack))
        if c.get("type") == "cleared":
            u = (pack["contents"].get(c["content"]) or {}).get("unlock") or []
            if u:
                out[-1] += " (입장: " + " · ".join(describe(x, pack) for x in u) + ")"
    return " · ".join(out)[:400]


def _fill_views(T, pack):
    """계산(파생) 열: 사람이 읽는 보기. 다시 읽을 때 무시한다."""
    from .pack import describe
    names = {**{k: v["name"] for k, v in pack["contents"].items()}, **{k: v["name"] for k, v in pack["investments"].items()},
             **{k: v["name"] for k, v in pack.get("claims", {}).items()}}
    for r in T["rewards"]:
        r["source_view"] = names.get(r.get("source_key"))
    for r in T["costs"]:
        r["growth_view"] = names.get(stage_key(r["growth"], r["stage"]) if r.get("stage") is not None
                                     else r.get("growth"))
    for r in T["conditions"]:
        try:
            c = {"type": r["type"]}
            for p in COND_PARAMS.get(r["type"], ()):
                if p in ("min", "max"):
                    c[p] = r.get("value")
                elif p != "of":
                    c[p] = r.get("ref")
            r["view"] = describe(c, pack) if r["type"] not in ("any", "cycle_at_most") else COND_LABELS[r["type"]]
        except Exception:                 # 보기 열만: 설명을 못 만들면 비운다
            r["view"] = None
    src, use = defaultdict(set), defaultdict(set)
    for rr in pack["reward_rules"].values():
        for cur in list(rr.get("grant", {})) + rr.get("items", []):
            src[cur].add(pack["contents"][rr["content"]]["name"])
    for inv in pack["investments"].values():
        for cur in inv.get("cost", {}):
            use[cur].add(inv["name"])
    for r in T["items"]:
        r["sources_view"] = ", ".join(sorted(src.get(r["key"], ())))[:200]
        r["uses_view"] = ", ".join(sorted(use.get(r["key"], ())))[:200]
    by_stage = defaultdict(list)
    for r in T["contents"]:
        if r.get("stage"):
            by_stage[r["stage"]].append(r["name"])
    gl = defaultdict(list)
    for r in T["goals"]:
        if r.get("stage"):
            gl[r["stage"]].append(r["name"])
    for r in T["roadmap"]:
        r["contents_view"] = ", ".join(by_stage.get(r["key"], []))[:200]
        r["goals_view"] = ", ".join(gl.get(r["key"], []))[:200]
        if r.get("exit"):
            r["gate_view"] = _gate_text(pack, r["exit"], describe)
