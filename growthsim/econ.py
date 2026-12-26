"""41차 경제 실험: 경우의 수(실험 조건) × 표본 일괄 실행과 거래 원장 기반 집계.

- 실험 조건 = 기준 원본(엑셀 입력 행)에서 변수만 바꾼 사본. 조건끼리 누적하지 않는다(매번 원본 사본에서 시작).
- 같은 표본 번호는 모든 조건에서 같은 플레이어 유형·조작 순서·시드를 쓴다(대응 표본).
- 결과 수치는 표본별 거래 원장(tx)만으로 계산한다. 같은 원장이면 화면·내보내기 수치가 같다.
- 목표(관측)는 실행에 필요 없다. 목표가 하나도 없어도 생산·소비·재고·성장 단계가 나온다.
표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import copy
import itertools
import json
import math
import re
import statistics
from collections import Counter, OrderedDict, defaultdict

from . import categories
from .campaign import ADJUST_SRC, EXCHANGE_SRC, EXPIRE_SRC
from .economy_rules import RUN_SRC, in_tries, term_ok
from .workbook import (CARRY, FARMING, TABLES, WHENS, compile_rows, stage_key)

# ---------------------------------------------------------------- 변수 사전(엑셀 「실험변수」의 변수 이름)
# group: 생산·소비·플레이·표본. target: 대상 칸에 쓰는 키의 종류. value: 값 칸의 형식
VARS = OrderedDict([
    ("가정값", {"group": "생산", "target": "가정 키(가정값 표)", "value": "낮음 / 기준 / 높음 또는 직접 값(가리키는 칸을 모두 바꾼다)"}),
    ("콘텐츠 활성", {"group": "생산", "target": "콘텐츠 키", "value": "Y/N"}),
    ("콘텐츠 소요 분", {"group": "생산", "target": "콘텐츠 키", "value": "분(품목 칸에 「실패」면 실패 분)"}),
    ("지급 수량", {"group": "생산", "target": "지급 규칙 키", "value": "정수(품목 칸 필수)"}),
    ("지급 품목", {"group": "생산", "target": "지급 규칙 키", "value": "새 품목 키(품목 칸 = 바꿀 품목)"}),
    ("지급 확률", {"group": "생산", "target": "지급 규칙 키", "value": "0~1"}),
    ("지급 사건", {"group": "생산", "target": "지급 규칙 키", "value": "매 성공 / 계정 첫 성공 / 회차 첫 성공"}),
    ("지급 한도", {"group": "생산", "target": "지급 규칙 키", "value": "처음 n번 성공까지만 지급(정수)"}),
    ("성장 시스템 활성", {"group": "소비", "target": "성장 시스템 키", "value": "Y/N"}),
    ("단계 비용", {"group": "소비", "target": "성장 대상 키", "value": "정수(품목·단계 칸 필수)"}),
    ("비용 배율", {"group": "소비", "target": "new 신규 / existing 기존 / all 전체 / 시스템 키", "value": "배수(품목 칸 = 그 품목만)"}),
    ("재료 비용 배율", {"group": "소비", "target": "new / existing / all / 시스템 키", "value": "배수(지역 재료 품목)"}),
    ("재화 비용 배율", {"group": "소비", "target": "new / existing / all / 시스템 키", "value": "배수(공용 재화 품목)"}),
    ("성장 가능 시점", {"group": "소비", "target": "성장 대상 키", "value": "누적 분(단계 칸 비우면 모든 단계)"}),
    ("최대 단계", {"group": "소비", "target": "성장 대상 키", "value": "정수"}),
    ("투자 순서", {"group": "소비", "target": "", "value": "시스템 키를 쉼표로(먼저 살 것부터)"}),
    ("플레이 시간", {"group": "플레이", "target": "", "value": "누적 분"}),
    ("세션 길이", {"group": "플레이", "target": "플레이어 유형 키(비우면 모두)", "value": "분"}),
    ("숙련도", {"group": "플레이", "target": "플레이어 유형 키(비우면 모두)", "value": "novice / expert"}),
    ("활동 선택 정책", {"group": "플레이", "target": "선택 정책 항목(비우면 type)", "value": "값"}),
    ("투자 정책", {"group": "플레이", "target": "", "value": "투자정책 표의 정책 키"}),
    ("파밍 정책", {"group": "플레이", "target": "", "value": "기존 플레이 방식 / 신규 성장까지 고려"}),
    ("회차 수", {"group": "플레이", "target": "", "value": "정수"}),
    ("승계", {"group": "플레이", "target": "품목 키 또는 성장 시스템 키", "value": "유지 / 초기화"}),
    ("설정 변경", {"group": "플레이", "target": "설정 키", "value": "JSON"}),
    ("플레이 일수", {"group": "플레이", "target": "", "value": "달력 일수(유형마다 하루 플레이 분 × 일수)"}),
    ("초기 보유", {"group": "생산", "target": "품목 키", "value": "시각 0 보유 수량(0 = 없음)"}),
    ("변환 실행 시점", {"group": "생산", "target": "변환 키", "value": "부족할 때 / 보유하면 바로 / 사용 안 함"}),
    ("변환 한도", {"group": "생산", "target": "변환 키", "value": "기간당 횟수(정수). 처음부터 끝까지 n번만이면 n/전체"}),
    ("확률 결과 횟수", {"group": "생산", "target": "변환 키 또는 지급 규칙 키", "value": "한 번에 뽑는 횟수(정수)"}),
    ("지급 배율", {"group": "생산", "target": "품목 키",
               "value": "배수(콘텐츠 지급 행의 그 품목 최종 수량 × 배수, 정수 반올림(0.5 올림). 확률·한도는 그대로)"}),
    ("기간 보상 횟수", {"group": "생산", "target": "지급 규칙 키", "value": "하루·주 등 정해진 기간에 보상을 받는 횟수(정수)"}),
    ("미션 횟수", {"group": "생산", "target": "수령 키", "value": "기간 미션을 마치려면 이겨야 하는 횟수(정수)"}),
    ("지급 활성", {"group": "생산", "target": "지급 규칙 키 또는 수령 키", "value": "Y/N(원본에서 꺼 둔 지급·수령을 켜거나 끈다)"}),
    ("지급 기간", {"group": "생산", "target": "수령 키", "value": "첫날~끝난 날(YYYY-MM-DD, 한쪽은 비울 수 있음. 끝난 날부터는 주지 않는다). 예: ~2027-01-07"}),
    ("출정 횟수", {"group": "생산", "target": "콘텐츠 키", "value": "기간마다 허가증 없이 이길 수 있는 횟수(정수)"}),
    ("귀속 비율", {"group": "생산", "target": "지급 규칙 키", "value": "0~100(그 규칙이 주는 골드 가운데 캐릭터 귀속으로 주는 %)"}),
    ("변환 수량", {"group": "생산", "target": "변환 키", "value": "한 번 실행해 받는 수량(정수, 품목 칸 필수)"}),
    ("변환 비용", {"group": "소비", "target": "변환 키", "value": "한 번 실행에 내는 수량(상점 가격, 1 이상의 정수, 품목 칸 필수)"}),
    ("전리품 가정", {"group": "생산", "target": "콘텐츠 키", "value": "수량@확률(예: 1@0.05, 품목 칸 필수). 공개되지 않은 전리품의 실험 가정"}),
    ("실패 결과", {"group": "소비", "target": "성장 대상 키", "value": "단계 유지 / 1단계 하락 / 초기 단계로(단계 칸 필수)"}),
    ("시작 단계", {"group": "소비", "target": "성장 대상 키",
               "value": "정수(그 단계까지 이미 도달한 상태로 시작. 그 단계 이하의 비용은 쓰지 않는다)"}),
    ("플레이어 유형", {"group": "표본", "target": "", "value": "플레이어 유형 키를 쉼표로"}),
    ("조작 순서", {"group": "표본", "target": "", "value": "gear_first / choice_first 쉼표로"}),
])
RUN_VARS = ("플레이어 유형", "조작 순서")
DEFAULT_RUN = {"minutes": 420, "samples": 20, "seed": 4101, "cohorts": ["novice_25", "expert_25", "novice_50", "expert_50"],
               "orders": ["gear_first", "choice_first"], "bins": 60}
ORDER_NAMES = {"gear_first": "장비 우선", "choice_first": "선택 우선"}
SINK_EXISTING = {"장비 제작": "기존 장비 제작", "장비 숙련·강화": "숙련", "기술 습득": "기술 습득"}
SPECIAL = {EXPIRE_SRC: "만료", EXCHANGE_SRC: "교환", ADJUST_SRC: "실험 조정"}
RUN_SINK = "허가증 입장"
MAX_CONDITIONS = 200
CALC = "econ-47b"    # 47차 8개 흐름 수지·강화 되돌림 감사. 42차 계산 규칙(종료 마감·독립 기초·소멸 분리·합산 부족량·단계 이력). 실행 키에 넣어 이전 캐시와 구분
MAX_RUNS = 20000


class EconError(ValueError):
    pass


def _yn(v):
    s = str(v).strip().upper()
    if s in ("Y", "YES", "TRUE", "1", "예", "켜기", "활성"):
        return True
    if s in ("N", "NO", "FALSE", "0", "아니오", "끄기", "비활성"):
        return False
    raise EconError(f"Y/N 값이어야 합니다: {v}")


def _num(v):
    try:
        x = float(str(v).strip())
    except ValueError:
        raise EconError(f"숫자여야 합니다: {v}") from None
    if not math.isfinite(x):
        raise EconError(f"숫자여야 합니다: {v}")
    return x


def _int(v):
    x = _num(v)
    if abs(x - round(x)) > 1e-9:
        raise EconError(f"정수여야 합니다: {v}")
    return int(round(x))


def _enum(v, enum):
    s = str(v).strip()
    if s in enum:
        return s
    for k, lab in enum.items():
        if lab == s:
            return k
    raise EconError(f"허용 값: {' / '.join(enum.values())} (받은 값: {v})")


def _list(v):
    return [x.strip() for x in str(v or "").replace(";", ",").split(",") if x.strip()]


def _mul(q, m):
    return int(math.floor(q * m + 0.5))


def _pick_policy(T):
    ips = T.get("invest_policies") or []
    pick = next((r.get("value") for r in T["settings"] if r.get("field") == "invest_policy"), None)
    rows = sorted(ips, key=lambda r: (r.get("order") is None, r.get("order") or 0, str(r.get("key"))))
    for r in rows:
        if pick is None or r.get("key") == pick:
            return r
    return None


def _setting(T, field, value):
    for r in T["settings"]:
        if r.get("field") == field:
            r["value"] = value
            return
    T["settings"].append({"field": field, "value": value})


def _get_setting(T, field):
    return next((r.get("value") for r in T["settings"] if r.get("field") == field), None)


def _cost_scope(T, scope):
    """비용 행 선택 함수: new(단계 비용) / existing(단발 성장) / all / 시스템 키 / 성장·대상 키."""
    sys_of = {r.get("key"): r.get("system") for r in T.get("growth_targets") or []}
    systems = {r.get("key") for r in T.get("growth_systems") or []}
    scope = (scope or "all").strip()
    if scope in ("new", "신규"):
        return lambda r: r.get("stage") is not None
    if scope in ("existing", "기존"):
        return lambda r: r.get("stage") is None
    if scope in ("all", "전체", ""):
        return lambda r: True
    if scope in systems:
        return lambda r: r.get("stage") is not None and sys_of.get(r.get("growth")) == scope
    return lambda r: r.get("growth") == scope


PH_SET, PH_BASE, PH_EDIT, PH_SCALE, PH_LIMIT = 0, 1, 2, 3, 4
PHASE = {"설정 변경": PH_SET,
         "성장 시스템 활성": PH_EDIT, "투자 순서": PH_EDIT, "파밍 정책": PH_EDIT, "지급 수량": PH_EDIT,
         "단계 비용": PH_EDIT, "성장 가능 시점": PH_EDIT,
         "비용 배율": PH_SCALE, "재료 비용 배율": PH_SCALE, "재화 비용 배율": PH_SCALE, "지급 배율": PH_SCALE,
         "변환 수량": PH_EDIT, "변환 비용": PH_EDIT, "실패 결과": PH_EDIT, "지급 한도": PH_LIMIT}
MULS = ("비용 배율", "재료 비용 배율", "재화 비용 배율")


def _namer(tables):
    """45차: 변수 설명을 기획자가 쓰는 이름으로(내부 키 대신). 지급 규칙 → 콘텐츠 이름 · 사건, 품목 → 품목 이름,
    성장 대상·콘텐츠·시스템 → 이름. 이름을 못 찾으면 원래 값을 그대로 둔다(대상이 바뀌지 않게 키로 판정은 계속 한다)."""
    names = {}
    region = {str(r.get("key")): r.get("name") for r in tables.get("regions") or [] if r.get("key")}
    for tid in ("contents", "items", "growth_systems", "growth_targets", "growth", "regions", "invest_policies",
                "cohorts", "claims", "conversions"):
        rows = [r for r in tables.get(tid) or [] if r.get("key") not in (None, "") and r.get("name")]
        dup = Counter(r["name"] for r in rows)
        for i, r in enumerate(rows, 1):
            nm = r.get("name")
            if dup[nm] > 1:   # 같은 이름이 둘 이상이면 지역(콘텐츠) 또는 표의 순번(그 밖)으로 구분한다
                where = region.get(str(r.get("region"))) if tid == "contents" else None
                nm = f"{nm}({where})" if where else f"{nm}({r.get('order') or i}번)"
            names.setdefault(str(r["key"]), nm)
    for r in tables.get("loot") or []:        # 품목 표에 아직 없는 전리품도 이름으로 보인다
        if r.get("item") and r.get("item_name"):
            names.setdefault(str(r["item"]), r["item_name"])
    rule = {}
    for r in tables.get("rewards") or []:
        if r.get("rule") and r["rule"] not in rule:
            src = names.get(str(r.get("source_key")), r.get("source_key"))
            rule[r["rule"]] = " · ".join(x for x in (str(src or ""), WHENS.get(r.get("event"), "")) if x)
    return lambda k: rule.get(k) or names.get(str(k), k)


# 설정 키 → 화면 이름과 값 이름(설정 변경 변수를 키·JSON 대신 말로 보인다). 표에 없는 설정은 키를 그대로 둔다
SETTING_NAMES = {
    "policies.invest_rule": ("먼저 키우는 순서", {"order": "투자 순서표대로", "by_stage": "모두 같은 단계로 맞춰 간다", "entry_first": "막힌 입장에 모자란 능력치부터"}),
    "policies.alt_plan": ("강화 비용·확률을 바꾸는 방식", {"none": "쓰지 않음"}),
    "policies.convert_rule": ("고르는 상자를 쓰는 순서", {"all": "기다리는 모든 성장의 부족을 함께 본다", "order": "투자 순서대로"}),
    "policies.claim_pages": ("보상이 열리는 차례", {}),
    "policies.quest_first": ("전투를 고르는 순서", {"True": "완수 횟수 임무가 많이 남은 전투부터", "False": "부족한 재화부터"}),
}


def setting_said(key, val, tables=None):
    """설정 하나의 (이름, 값) 문구."""
    name, vals = SETTING_NAMES.get(key, (key, {}))
    if key == "policies.alt_plan":
        got = next((r.get("name") for t in ("alt_pay", "aid") for r in (tables or {}).get(t) or [] if r.get("plan") == val and r.get("name")), None)
        return name, got or vals.get(str(val), str(val))
    if key == "policies.claim_pages":
        return name, "차례 없음" if not val else f"{len(val)}쪽을 앞에서부터(앞쪽을 끝내야 다음 쪽)"
    if isinstance(val, (dict, list)):
        return name, json.dumps(val, ensure_ascii=False)
    return name, vals.get(str(val), "없음" if val is None else str(val))


def _rule_items(tables, rule, nm):
    return "·".join(OrderedDict.fromkeys(str(nm(r["item"])) for r in tables.get("rewards") or [] if r.get("rule") == rule and r.get("item")))


def said(v, tables, nm=None):
    """실험 변수 하나를 화면에 보이는 문장으로(내부 키 대신 이름). 화면은 이 문장만 쓴다."""
    nm = nm or _namer(tables)
    name, tgt, item, val = v.get("var"), v.get("target"), v.get("item"), v.get("value")
    rows = [r for r in tables.get("rewards") or [] if r.get("rule") == tgt] if tgt else []
    own = next((r.get("name") for r in tables.get("claims") or [] if r.get("key") == tgt and r.get("name")), None)
    place = own or (str(nm(rows[0]["source_key"])) if rows else str(nm(tgt)) if tgt not in (None, "") else "")
    num = f"{_num(val):g}" if isinstance(val, (int, float)) and not isinstance(val, bool) else str("" if val is None else val)
    if name == "지급 수량":
        return f"{place} 보상 {nm(item)} → {num}"
    if name == "단계 비용":
        return f"{place} {v.get('stage')}단계 {nm(item)} 비용 → {num}"
    if name == "지급 활성":
        on = str(val).strip().upper() in ("Y", "1", "TRUE", "켬")
        return f"{place}{' ' + _rule_items(tables, tgt, nm) if rows and not own else ''} 지급 {'켬' if on else '끔'}"
    if name == "미션 횟수":
        return f"{place} → {num}회"
    if name == "귀속 비율":
        return f"{place} 보상 귀속 골드 비율 → {num}%"
    if name == "지급 기간":
        a, _, b = str(val).partition("~")
        return f"{place} 지급 기간 → " + " ".join(x for x in (f"{a.strip()}부터" if a.strip() else "", f"{b.strip()} 전까지" if b.strip() else "") if x)
    if name == "설정 변경":
        try:
            got = json.loads(str(val))
        except ValueError:
            got = val
        return " → ".join(setting_said(tgt, got, tables))
    if name == "가정값":
        a = next((x for x in tables.get("assumptions") or [] if x.get("key") == tgt), None)
        return f"가정 {a['name'] if a else tgt} → {num}"
    if name == "전리품 가정":
        return f"전리품 {place} · {nm(item)} → {num}"
    return f"{name}{' ' + place if place else ''}{' ' + str(v['stage']) + '단계' if v.get('stage') not in (None, '') else ''}{'/' + str(nm(item)) if item not in (None, '') else ''} = " + (str(nm(val)) if name == "지급 품목" else num)


def said_all(vars_, tables):
    nm = _namer(tables)
    return [said(v, tables, nm) for v in vars_ or []]


def _vdesc(v, nm=None, tables=None):
    nm = nm or (lambda k: k)
    bits = ([f"가정 「{v['_assume_name']}」"] if v.get("_assume_name") else []) + [str(v.get("var") or "")]
    for k in ("target", "item"):
        if v.get(k) not in (None, ""):
            bits.append(SETTING_NAMES[v[k]][0] if v.get("var") == "설정 변경" and v[k] in SETTING_NAMES else str(nm(v[k])))
    if v.get("var") == "지급 활성" and tables and (it := _rule_items(tables, v.get("target"), nm)):
        bits.append(it)                       # 한 전투에 지급 줄이 여럿이라 무엇을 켜는지 품목까지 적는다
    if v.get("stage") not in (None, ""):
        bits.append(f"{v['stage']}단계")
    return " · ".join(bits)


def _stage_of(v):
    s = v.get("stage")
    if s is None or str(s).strip() == "":
        return None
    return _int(s)


LEVELS = {"낮음": "low", "기준": "base", "높음": "high"}


def _assume(tables, v):
    """변수 「가정값」 하나 → 가정이 가리키는 칸들의 보통 변수 목록. 충돌·형식 검사는 보통 변수와 같은 길을 탄다."""
    key = str(v.get("target") or "").strip()
    row = next((r for r in tables.get("assumptions") or [] if r.get("key") == key), None)
    if row is None:
        raise EconError(f"없는 가정입니다: {key or '(비어 있음)'}")
    if row.get("editable") is False:
        raise EconError(f"실험 조건으로 바꾸는 칸이 연결되지 않은 가정입니다(엑셀에서 직접 편집): {row.get('name')}")
    val = str("" if v.get("value") is None else v["value"]).strip()
    if not val:
        raise EconError("값이 비어 있습니다")
    if val in LEVELS:
        val = str(row.get(LEVELS[val]))
    links = [x for x in tables.get("assumption_links") or [] if x.get("assume") == key]
    if not links:
        raise EconError(f"적용 위치가 없는 가정입니다: {row.get('name')}")
    out = []
    for x in links:
        calc, y = x.get("calc") or "value", val
        if calc == "cap_div":
            d = _num(val)
            if d < 0:
                raise EconError(f"0 이상의 수여야 합니다: {val}")
            y = str(max(1, int(float(x.get("cap") or 1) // d)) if d else 1)
        elif calc == "item":
            y = next((r["key"] for r in tables["items"] if r.get("name") == val), None)
            if y is None:
                raise EconError(f"없는 품목 이름입니다: {val}")
        out.append({"var": x.get("var"), "target": x.get("target"), "item": x.get("item"), "stage": x.get("stage"),
                    "value": y, "_cell": v.get("_cell"), "_assume": key, "_assume_name": row.get("name") or key})
    return out


def resolve(tables, cond):
    """42차: 실험 조건 하나를 원본 입력 행 사본에 적용한 결과(실행 전 확정).

    - 변수는 입력 순서와 무관하게 단계별로 적용한다: 설정 원문 → 기준 값(시간·유형·콘텐츠·확률·사건·품목·최대 단계·
      투자 정책·추가 성장) → 수정 값(수량·절대 비용·투자 순서·시점·성장 활성) → 배율·지급 한도(최종 수량에서 만든다).
    - 같은 칸을 두 번 바꾸거나 절대 비용과 배율이 같은 비용 행에 겹치면 실행 전에 막는다(충돌·모호).
    - 바뀐 칸마다 변경 전·후 값을 남긴다. 값이 그대로인 변경은 경고로 알린다.
    반환 {tables, run, errors, warnings, changes, active, growth}. 원본은 바꾸지 않는다."""
    T = copy.deepcopy(tables)
    for tid in ("growth_systems", "growth_targets", "growth_stages", "invest_policies"):
        T.setdefault(tid, [])
    nm = _namer(tables)
    run, errs, warns, changes = {}, [], [], []
    items = {r.get("key"): r for r in T["items"]}
    variables = list((cond or {}).get("vars") or [])
    orig_seq = {}

    def err(i, v, msg):
        errs.append({"index": i, "var": v.get("var"), "target": v.get("target"), "message": msg,
                     "cell": v.get("_cell"), "desc": _vdesc(v, nm)})

    def change(i, v, field, before, after):
        if v.get("_assume") and before == after:     # 가정값 = 현재 값인 칸은 바뀐 값이 아니다(전부 같으면 아래에서 한 번만 알린다)
            touched.setdefault(i, False)
            return
        changes.append({"index": i, "var": v.get("var"), "desc": _vdesc(v, nm, tables), "field": field, "before": before,
                        "after": after, "cell": v.get("_cell")})
        if v.get("var") == "설정 변경" and v.get("target") in SETTING_NAMES:
            changes[-1].update(before_name=setting_said(v["target"], before, tables)[1], after_name=setting_said(v["target"], after, tables)[1])
        if v.get("var") == "지급 품목":      # 값이 품목 키인 변수: 보이는 곳은 이름을 쓴다(키는 before/after에 그대로)
            changes[-1].update(before_name=nm(before), after_name=nm(after))
        if v.get("_assume"):
            touched[i] = True
        elif before == after:
            warns.append({"index": i, "var": v.get("var"), "desc": _vdesc(v, nm), "cell": v.get("_cell"),
                          "message": f"현재 값과 같아 바뀌지 않습니다: {_vdesc(v, nm)} = {after}",
                          "fix": "값을 바꾸거나 이 변수 행을 지우세요"})

    # ---- 1) 해석: 변수 → (필드 키들, 단계). 형식 오류는 여기서
    parsed = []
    owners = {}
    touched = {}
    todo = []
    for i, v in enumerate(variables):
        if (v.get("var") or "").strip() != "가정값":
            todo.append((i, v))
            continue
        try:
            todo += [(i, x) for x in _assume(tables, v)]
        except EconError as e:
            err(i, v, str(e))
    for i, v in todo:
        name = (v.get("var") or "").strip()
        tgt = v.get("target")
        tgt = str(tgt).strip() if tgt is not None and str(tgt).strip() != "" else None
        item = v.get("item")
        item = str(item).strip() if item is not None and str(item).strip() != "" else None
        v = dict(v, var=name, target=tgt, item=item)
        try:
            if name not in VARS:
                raise EconError(f"알 수 없는 변수입니다: {name}")
            if v.get("value") is None or str(v.get("value")).strip() == "":
                raise EconError("값이 비어 있습니다")
            from .workbook import NEED_TARGET
            if name in NEED_TARGET and tgt is None:
                raise EconError("대상이 비어 있습니다(비워 두면 전체에 적용하지 않습니다)")
            st = _stage_of(v)
            if name == "콘텐츠 소요 분":
                keys = [("content", tgt, "fail" if item in ("실패", "fail") else "success")]
            elif name == "콘텐츠 활성":
                keys = [("content", tgt, "on")]
            elif name in ("지급 수량", "지급 품목"):
                if not item:
                    raise EconError("품목 칸이 필요합니다")
                keys = [("reward", tgt, item, name)]
            elif name in ("지급 확률", "지급 사건", "지급 한도", "기간 보상 횟수"):
                keys = [("reward", tgt, name)]
            elif name in ("변환 수량", "변환 비용", "전리품 가정"):
                if not item:
                    raise EconError("품목 칸이 필요합니다")
                keys = [(name, tgt, item)]
            elif name == "실패 결과":
                if st is None:
                    raise EconError("단계 칸이 필요합니다")
                keys = [(name, tgt, st)]
            elif name == "성장 시스템 활성":
                keys = [("system", tgt)]
            elif name == "단계 비용":
                if st is None or not item:
                    raise EconError("단계·품목 칸이 필요합니다")
                keys = [("cost", tgt, st, item)]
            elif name in MULS:
                keys = [("mul", name, tgt, item)]
            elif name == "성장 가능 시점":
                keys = [("stage_min", tgt, st)]
            elif name == "최대 단계":
                keys = [("target_max", tgt)]
            elif name in ("세션 길이", "숙련도"):
                keys = [("cohort", tgt or "*", name)]
            elif name == "활동 선택 정책":
                keys = [("choice", tgt or "type")]
            elif name in ("승계", "설정 변경"):
                keys = [(name, tgt)]
            elif name in ("지급 배율", "시작 단계"):
                if tgt is None:
                    raise EconError("대상이 비어 있습니다(비워 두면 전체에 적용하지 않습니다)")
                keys = [(name, tgt)]
            elif name in ("초기 보유", "변환 실행 시점", "변환 한도", "확률 결과 횟수", "미션 횟수", "출정 횟수", "귀속 비율", "지급 활성", "지급 기간"):
                if tgt is None:
                    raise EconError("대상이 비어 있습니다(비워 두면 전체에 적용하지 않습니다)")
                keys = [(name, tgt)]
            else:
                keys = [(name,)]
        except EconError as e:
            err(i, v, str(e))
            continue
        for k in keys:
            if k in owners:
                j, w = owners[k]
                err(i, v, f"충돌: 같은 칸을 두 번 바꿉니다 — {_vdesc(v, nm)} (값 {w.get('value')} / {v.get('value')}). "
                          f"나중 값으로 덮어쓰지 않습니다. 하나만 남기세요")
                break
            owners[k] = (i, v)
        else:
            parsed.append((PHASE.get(name, PH_BASE), i, v))
    # 지급 품목(바꾸기)과 같은 규칙·품목의 지급 수량은 순서가 모호하다
    for k, (i, v) in list(owners.items()):
        if k[0] == "reward" and len(k) == 4 and k[3] == "지급 품목":
            new = str(v.get("value")).strip()
            for k2, (i2, v2) in owners.items():
                if k2[0] == "reward" and len(k2) == 4 and k2[3] == "지급 수량" and k2[1] == k[1] and k2[2] in (k[2], new):
                    err(i2, v2, f"충돌: 같은 규칙에서 품목 바꾸기({k[2]}→{new})와 수량 변경이 겹칩니다. 순서가 모호합니다")
    # 「성장 가능 시점」 전체(단계 칸 비움)와 단계 지정이 겹치면 모호
    for k, (i, v) in owners.items():
        if k[0] == "stage_min" and k[2] is None and any(k2[0] == "stage_min" and k2[1] == k[1] and k2[2] is not None
                                                         for k2 in owners):
            err(i, v, "충돌: 같은 대상의 모든 단계 시점과 특정 단계 시점을 함께 바꿉니다. 단계 칸을 채워 하나씩 적으세요")
    if errs:
        return {"tables": T, "run": run, "errors": errs, "warnings": warns, "changes": changes, "active": None,
                "growth": None}
    for tid in ("rewards",):
        for r in T[tid]:
            orig_seq.setdefault(r.get("rule"), bool((r.get("rule_extra") or {}).get("sequence")))
    parsed.sort(key=lambda x: (x[0], x[1]))

    # ---- 추가 성장(조건 단위). 조건 키·이름으로 분기하지 않는다
    mode = (cond or {}).get("growth") or "source"
    sel = _list((cond or {}).get("systems")) if not isinstance((cond or {}).get("systems"), list) \
        else [str(x).strip() for x in cond["systems"] if str(x).strip()]
    syskeys = [r.get("key") for r in T["growth_systems"]]
    if mode not in ("none", "selected", "source"):
        try:
            mode = _enum(mode, {"none": "추가 성장 없음", "selected": "선택한 성장만", "source": "원본의 활성 설정 사용"})
        except EconError as e:
            errs.append({"index": None, "var": "추가 성장", "message": str(e)})
            mode = "source"
    bad = [x for x in sel if x not in syskeys]
    if bad:
        errs.append({"index": None, "var": "추가 성장", "message": f"없는 성장 시스템: {', '.join(bad)}"})
    if mode == "selected" and not sel:
        errs.append({"index": None, "var": "추가 성장", "message": "「선택한 성장만」인데 선택한 성장이 없습니다"})
    if mode in ("none", "selected"):
        for i, v in owners.values():
            if v.get("var") == "성장 시스템 활성":
                err(i, v, "충돌: 추가 성장을 「" + ("추가 성장 없음" if mode == "none" else "선택한 성장만") +
                    "」으로 고정한 조건에서 성장 시스템 활성 변수도 씁니다. 추가 성장 칸에서 고르세요")
        for r in T["growth_systems"]:
            before = r.get("enabled") is not False
            r["enabled"] = mode == "selected" and r.get("key") in sel
    abs_rows = set()
    for ph, i, v in parsed:
        name, tgt, item, val = v["var"], v["target"], v["item"], v.get("value")
        try:
            if name == "콘텐츠 활성":
                rows = [r for r in T["contents"] if r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 콘텐츠: {tgt}")
                on = _yn(val)
                was = not any(c.get("owner") == "contents" and c.get("owner_key") == tgt and c.get("seq") == 9999
                              for c in T["conditions"])
                if not on and was:
                    T["conditions"].append({"owner": "contents", "owner_key": tgt, "field": "unlock", "seq": 9999,
                                            "type": "cycle", "value": 999})
                elif on and not was:
                    # 47차: 원본에서 꺼 둔 콘텐츠(신규 파밍 후보 등)를 켠다 — 끄기 표시 행만 지운다
                    T["conditions"] = [c for c in T["conditions"] if not (
                        c.get("owner") == "contents" and c.get("owner_key") == tgt and c.get("seq") == 9999)]
                change(i, v, "활성", "Y" if was else "N", "Y" if on else "N")
            elif name == "콘텐츠 소요 분":
                rows = [r for r in T["contents"] if r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 콘텐츠: {tgt}")
                x = _num(val)
                if x <= 0:
                    raise EconError("분은 양수")
                f = "fail_min" if item in ("실패", "fail") else "success_min"
                b = rows[0].get(f)
                rows[0][f] = x
                change(i, v, "실패 분" if f == "fail_min" else "성공 분", b, x)
            elif name in ("지급 수량", "지급 품목", "지급 확률", "지급 사건", "지급 한도"):
                rows = [r for r in T["rewards"] if r.get("rule") == tgt]
                if not rows:
                    raise EconError(f"없는 지급 규칙: {tgt}")
                if name == "지급 수량":
                    if item not in items:
                        raise EconError(f"없는 품목: {item}")
                    if orig_seq.get(tgt):
                        raise EconError("차등 지급(지급 순서) 규칙의 수량 변경은 지원하지 않습니다. 엑셀 원본에서 순서를 고치세요")
                    q = _int(val)
                    if q < 0:
                        raise EconError("수량은 0 이상")
                    hit = [r for r in rows if r.get("item") == item]
                    if hit:
                        b = hit[0].get("qty")
                        hit[0]["qty"] = q
                    else:
                        b = 0
                        nr = {k: rows[0].get(k) for k in ("rule", "order", "source", "source_key", "event", "n",
                                                          "contents", "region", "limit", "chance")}
                        nr.update(item=item, qty=q)
                        T["rewards"].append(nr)
                    change(i, v, "수량", b, q)
                elif name == "지급 품목":
                    hit = [r for r in rows if r.get("item") == item]
                    if not hit:
                        raise EconError(f"규칙 {tgt}에 품목 {item}이 없습니다")
                    nv = str(val).strip()
                    if nv not in items:
                        raise EconError(f"없는 품목: {val}")
                    hit[0]["item"] = nv
                    change(i, v, "품목", item, nv)
                elif name == "지급 확률":
                    x = _num(val)
                    if not 0 <= x <= 1:
                        raise EconError("확률은 0~1")
                    b = rows[0].get("chance")
                    for r in rows:
                        r["chance"] = x
                    change(i, v, "확률", 1.0 if b is None else b, x)
                elif name == "지급 사건":
                    e = _enum(val, WHENS)
                    b = rows[0].get("event")
                    for r in rows:
                        r["event"] = e
                    change(i, v, "사건", WHENS.get(b, b), WHENS.get(e, e))
                else:
                    n = _int(val)
                    if n < 1:
                        raise EconError("1 이상")
                    if rows[0].get("event") != "success":
                        raise EconError("지급 한도는 「매 성공」 규칙에만")
                    if orig_seq.get(tgt):
                        raise EconError("차등 지급(지급 순서) 규칙에는 지급 한도를 쓸 수 없습니다(지원하지 않는 조합)")
                    # 최종 수량(이 조건의 수량 변경 반영 뒤)으로 한도 순서를 만든다 — 입력 순서와 무관
                    g = {r["item"]: r.get("qty") or 0 for r in T["rewards"] if r.get("rule") == tgt
                         and (items.get(r["item"]) or {}).get("cls") != "item"}
                    ex = dict(rows[0].get("rule_extra") or {})
                    ex.update(sequence=[g] * n, then={})
                    rows[0]["rule_extra"] = ex
                    change(i, v, "지급 한도(성공 횟수)", "없음", n)
            elif name == "성장 시스템 활성":
                rows = [r for r in T["growth_systems"] if r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 성장 시스템: {tgt}")
                b = rows[0].get("enabled") is not False
                rows[0]["enabled"] = _yn(val)
                change(i, v, "활성", "Y" if b else "N", "Y" if rows[0]["enabled"] else "N")
            elif name == "단계 비용":
                tr = next((r for r in T["growth_targets"] if r.get("key") == tgt), None)
                if tr is None:
                    raise EconError(f"없는 성장 대상: {tgt}")
                st = _stage_of(v)
                if not (int(tr.get("start") or 0) < st <= int(tr.get("max") or 0)):
                    raise EconError(f"대상 {tgt}의 단계 범위 밖입니다: {st}")
                if item not in items:
                    raise EconError(f"없는 품목: {item}")
                q = _int(val)
                if q < 0:
                    raise EconError("수량은 0 이상")
                hit = [r for r in T["costs"] if r.get("growth") == tgt and r.get("stage") == st and r.get("item") == item]
                if hit:
                    b = hit[0].get("qty")
                    hit[0]["qty"] = q
                    abs_rows.add(id(hit[0]))
                else:
                    b = 0
                    nr = {"growth": tgt, "stage": st, "item": item, "qty": q, "order": 99999}
                    T["costs"].append(nr)
                    abs_rows.add(id(nr))
                change(i, v, f"{st}단계 {item} 비용", b, q)
            elif name in MULS:
                pass                                    # 아래에서 행마다 배율을 곱해 한 번만 반올림
            elif name == "성장 가능 시점":
                tr = next((r for r in T["growth_targets"] if r.get("key") == tgt), None)
                if tr is None:
                    raise EconError(f"없는 성장 대상: {tgt}")
                x = _num(val)
                if x < 0:
                    raise EconError("분은 0 이상")
                st = _stage_of(v)
                stages = [st] if st is not None else list(range(int(tr.get("start") or 0) + 1, int(tr.get("max") or 0) + 1))
                for s in stages:
                    hit = [r for r in T["growth_stages"] if r.get("target") == tgt and r.get("stage") == s]
                    if hit:
                        b = hit[0].get("minutes")
                        hit[0]["minutes"] = x
                    else:
                        raise EconError(f"단계 정의가 없습니다: {tgt} {s}단계(성장단계 표에 행을 먼저 추가)")
                    change(i, v, f"{s}단계 투자 가능 분", b, x)
            elif name == "최대 단계":
                tr = next((r for r in T["growth_targets"] if r.get("key") == tgt), None)
                if tr is None:
                    raise EconError(f"없는 성장 대상: {tgt}")
                mx = _int(val)
                if mx <= int(tr.get("start") or 0):
                    raise EconError("최대 단계는 초기 단계보다 커야 합니다")
                b = tr.get("max")
                tr["max"] = mx
                T["growth_stages"] = [r for r in T["growth_stages"] if not (r.get("target") == tgt
                                                                            and (r.get("stage") or 0) > mx)]
                T["costs"] = [r for r in T["costs"] if not (r.get("growth") == tgt and r.get("stage") is not None
                                                            and r["stage"] > mx)]
                change(i, v, "최대 단계", b, mx)
            elif name == "투자 순서":
                order = _list(val)
                bad = [x for x in order if x not in syskeys]
                if bad:
                    raise EconError(f"없는 성장 시스템: {', '.join(bad)}")
                pol = _pick_policy(T)
                if pol is None:
                    b = None
                    T["invest_policies"].append({"key": "_exp", "order": 0, "name": "실험", "farming": "existing",
                                                 "systems": order})
                    _setting(T, "invest_policy", "_exp")
                else:
                    b = pol.get("systems")
                    pol["systems"] = order
                change(i, v, "투자 순서", ", ".join(b or []) or "(시스템 표 순서)", ", ".join(order))
            elif name == "투자 정책":
                k = str(val).strip()
                if not any(r.get("key") == k for r in T["invest_policies"]):
                    raise EconError(f"없는 투자 정책: {k}")
                b = (_pick_policy(T) or {}).get("key")
                _setting(T, "invest_policy", k)
                change(i, v, "투자 정책", b, k)
            elif name == "파밍 정책":
                f = _enum(val, FARMING)
                pol = _pick_policy(T)
                if pol is None:
                    b = "existing"
                    T["invest_policies"].append({"key": "_exp", "order": 0, "name": "실험", "farming": f})
                    _setting(T, "invest_policy", "_exp")
                else:
                    b = pol.get("farming") or "existing"
                    pol["farming"] = f
                change(i, v, "파밍 정책", FARMING.get(b, b), FARMING.get(f, f))
            elif name == "플레이 시간":
                x = _num(val)
                if x <= 0:
                    raise EconError("분은 양수")
                run["minutes"] = x
                run.setdefault("days", None)        # 원본 기본 실행이 일수여도 이 조건은 누적 분으로 실행한다
            elif name in ("세션 길이", "숙련도"):
                rows = [r for r in T["cohorts"] if not tgt or r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 플레이어 유형: {tgt}")
                for r in rows:
                    if name == "세션 길이":
                        x = _num(val)
                        if x <= 0:
                            raise EconError("분은 양수")
                        b, r["session"] = r.get("session"), x
                    else:
                        b, r["profile"] = r.get("profile"), str(val).strip()
                    change(i, dict(v, target=r.get("key")), name, b, r["session"] if name == "세션 길이" else r["profile"])
            elif name == "활동 선택 정책":
                ch = dict(_get_setting(T, "policies.choice") or {})
                try:
                    pv = json.loads(str(val))
                except ValueError:
                    pv = str(val).strip()
                b = ch.get(tgt or "type")
                ch[tgt or "type"] = pv
                _setting(T, "policies.choice", ch)
                change(i, v, tgt or "type", b, pv)
            elif name == "회차 수":
                camp = dict(_get_setting(T, "campaign") or {})
                n = _int(val)
                if n < 1:
                    raise EconError("1 이상")
                b = camp.get("max_cycles", 1)
                camp["max_cycles"] = n
                _setting(T, "campaign", camp)
                change(i, v, "회차 수", b, n)
            elif name == "승계":
                c = _enum(val, CARRY)
                if tgt in items:
                    b = items[tgt].get("carry") or "유지"
                    items[tgt]["carry"] = "초기화" if c == "reset" else "유지"
                    change(i, v, "승계", b, items[tgt]["carry"])
                else:
                    rows = [r for r in T["growth_systems"] if r.get("key") == tgt]
                    if not rows:
                        raise EconError(f"없는 품목·성장 시스템: {tgt}")
                    b = rows[0].get("carry") or "keep"
                    rows[0]["carry"] = c
                    change(i, v, "승계", CARRY.get(b, b), CARRY.get(c, c))
            elif name == "설정 변경":
                try:
                    pv = json.loads(str(val))
                except ValueError:
                    raise EconError("값은 JSON이어야 합니다") from None
                b = _get_setting(T, tgt)
                _setting(T, tgt, pv)
                change(i, v, tgt, b, pv)
            elif name == "플레이 일수":
                n = _int(val)
                if n < 1:
                    raise EconError("1 이상")
                run["days"] = n
            elif name == "지급 배율":
                if tgt not in items:
                    raise EconError(f"없는 품목: {tgt}")
                m = _num(val)
                if m is None or m < 0:
                    raise EconError("배수는 0 이상")
                hit = [r for r in T["rewards"] if r.get("item") == tgt and (r.get("qty") or 0) > 0]
                if not hit:
                    raise EconError(f"이 품목을 주는 콘텐츠 지급 행이 없습니다: {tgt}")
                b = [r["qty"] for r in hit]
                for r in hit:
                    r["qty"] = _mul(r["qty"], m)
                change(i, v, f"지급 수량({len(hit)}행)", b, [r["qty"] for r in hit])
            elif name == "시작 단계":
                tr = next((r for r in T["growth_targets"] if r.get("key") == tgt), None)
                if tr is None:
                    raise EconError(f"없는 성장 대상: {tgt}")
                n = _int(val)
                if n < 0 or (tr.get("max") is not None and n >= int(tr["max"])):
                    raise EconError("시작 단계는 0 이상, 최대 단계 미만")
                b = tr.get("start")
                tr["start"] = n
                T["growth_stages"] = [r for r in T["growth_stages"] if not (r.get("target") == tgt
                                                                            and (r.get("stage") or 0) <= n)]
                T["costs"] = [r for r in T["costs"] if not (r.get("growth") == tgt and r.get("stage") is not None
                                                            and r["stage"] <= n)]
                change(i, v, "시작 단계", b, n)
                # 시작 단계 이하에 도달하는 조건은 시각 0에 이미 충족 — 그 조건 행을 빼고, 남는 조건이 없는 목표는 관측에서 뺀다
                from .workbook import stage_key
                gone = {stage_key(tgt, x) for x in range(0, n + 1)}
                hit = [c for c in T["conditions"] if c.get("type") == "invested" and c.get("ref") in gone]
                if hit:
                    T["conditions"] = [c for c in T["conditions"] if c not in hit]
                    for own in ("goals", "play_goals"):
                        keep = {c.get("owner_key") for c in T["conditions"] if c.get("owner") == own}
                        drop = [g.get("key") for g in T.get(own) or [] if g.get("key") in
                                {c.get("owner_key") for c in hit if c.get("owner") == own} and g.get("key") not in keep]
                        if drop:
                            T[own] = [g for g in T[own] if g.get("key") not in drop]
                            if own == "goals":
                                change(i, v, "관측 목표(시작 시 이미 도달 → 제외)", ", ".join(drop), None)
            elif name == "기간 보상 횟수":
                n = _int(val)
                if n < 1:
                    raise EconError("1 이상")
                rows = [r for r in T["rewards"] if r.get("rule") == tgt]
                if not rows:
                    raise EconError(f"없는 지급 규칙: {tgt}")
                hit = [r for r in rows if (r.get("rule_extra") or {}).get("limit")]
                if not hit:
                    raise EconError(f"기간 한도가 없는 지급 규칙입니다: {tgt}")
                b = hit[0]["rule_extra"]["limit"].get("count")
                for r in hit:
                    r["rule_extra"] = dict(r["rule_extra"], limit=dict(r["rule_extra"]["limit"], count=n))
                change(i, v, "기간 보상 횟수", b, n)
            elif name == "미션 횟수":
                n = _int(val)
                if n < 1:
                    raise EconError("1 이상")
                hit = [c for c in T.get("claims") or [] if c.get("key") == tgt and (c.get("extra") or {}).get("mission")]
                if not hit:
                    raise EconError(f"기간 미션이 있는 수령이 아닙니다: {tgt}")
                ex = hit[0]["extra"]
                b = ex["mission"].get("count")
                hit[0]["extra"] = dict(ex, mission=dict(ex["mission"], count=n))
                hit[0]["name"] = str(hit[0].get("name") or tgt).replace(f"{b}회", f"{n}회")
                change(i, v, "미션 횟수", b, n)
            elif name == "지급 활성":
                on = _yn(val)
                hit = [(r, "extra") for r in T.get("claims") or [] if r.get("key") == tgt] or [
                    (r, "rule_extra") for r in T["rewards"] if r.get("rule") == tgt]
                if not hit:
                    raise EconError(f"없는 지급 규칙·수령: {tgt}")
                was = not (hit[0][0].get(hit[0][1]) or {}).get("off")
                for r, f in hit:
                    ex = {k: x for k, x in (r.get(f) or {}).items() if k != "off"}
                    r[f] = (ex if on else dict(ex, off=True)) or None
                change(i, v, "지급 활성", "Y" if was else "N", "Y" if on else "N")
            elif name == "지급 기간":
                m = re.fullmatch(r"\s*(\d{4}-\d\d-\d\d)?\s*~\s*(\d{4}-\d\d-\d\d)?\s*", str(val or ""))
                w = [m[1], m[2]] if m else None
                if not term_ok(w):
                    raise EconError("첫날~끝난 날을 YYYY-MM-DD로 적습니다(한쪽은 비울 수 있음)")
                hit = [c for c in T.get("claims") or [] if c.get("key") == tgt]
                if not hit:
                    raise EconError(f"없는 수령: {tgt}")
                ex = dict(hit[0].get("extra") or {})
                b, ex["valid"] = ex.get("valid"), w
                hit[0]["extra"] = ex
                change(i, v, "지급 기간", "~".join(x or "" for x in b) if b else "제한 없음", "~".join(x or "" for x in w))
            elif name == "출정 횟수":
                n = _int(val)
                if n < 1:
                    raise EconError("1 이상")
                hit = [r for r in T.get("runs") or [] if r.get("content") == tgt]
                if not hit:
                    raise EconError(f"출정 횟수 표에 없는 콘텐츠입니다: {tgt}")
                b = hit[0].get("count")
                hit[0]["count"] = n
                change(i, v, "출정 횟수", b, n)
            elif name == "귀속 비율":
                n = _int(val)
                if not 0 <= n <= 100:
                    raise EconError("0 이상 100 이하")
                hit = [r for r in T["rewards"] if r.get("rule") == tgt and "bound" in (r.get("rule_extra") or {})]
                if not hit:
                    raise EconError(f"귀속 비율이 적힌 지급 규칙이 아닙니다: {tgt}")
                b = hit[0]["rule_extra"]["bound"]
                for r in hit:
                    r["rule_extra"] = dict(r["rule_extra"], bound=n)
                change(i, v, "귀속 비율(%)", b, n)
            elif name in ("변환 수량", "변환 비용"):
                side, word = ("out", "받는") if name == "변환 수량" else ("in", "내는")
                q = _int(val)
                if q < 1:
                    raise EconError("1 이상(교환을 막으려면 「변환 실행 시점」을 「사용 안 함」으로)")
                hit = [r for r in T.get("conv_lines") or [] if r.get("conv") == tgt and r.get("item") == item
                       and r.get("side") == side]
                if not hit:
                    raise EconError(f"변환 {tgt}에 {word} 품목 {item}이 없습니다")
                b = hit[0].get("qty")
                hit[0]["qty"] = q
                change(i, v, f"{word} 수량", b, q)
            elif name == "전리품 가정":
                hit = [r for r in T.get("loot") or [] if r.get("content") == tgt and r.get("item") == item]
                if not hit:
                    raise EconError(f"전리품 표에 없는 콘텐츠·품목입니다: {tgt} {item}")
                q, _, p = str(val).partition("@")
                q, p = _int(q), _num(p or "1")
                if q < 1 or not 0 < p <= 1:
                    raise EconError("수량은 1 이상, 확률은 0 초과 1 이하(예: 1@0.05)")
                b = None if hit[0].get("qty") is None else f"{hit[0]['qty']}@{hit[0].get('chance')}"
                hit[0]["qty"], hit[0]["chance"] = q, p
                change(i, v, "수량@확률(가정)", b, f"{q}@{p:g}")
            elif name == "실패 결과":
                from .workbook import FAIL_RESULT
                f = _enum(val, FAIL_RESULT)
                hit = [r for r in T["growth_stages"] if r.get("target") == tgt and r.get("stage") == _stage_of(v)]
                if not hit:
                    raise EconError(f"단계 정의가 없습니다: {tgt} {v.get('stage')}단계")
                b = hit[0].get("fail") or "keep"
                hit[0]["fail"] = f
                change(i, v, "실패 결과", FAIL_RESULT.get(b, b), FAIL_RESULT[f])
            elif name == "초기 보유":
                if tgt not in items:
                    raise EconError(f"없는 품목: {tgt}")
                q = _int(val)
                if q < 0:
                    raise EconError("수량은 0 이상")
                T.setdefault("start_stock", [])
                hit = [r for r in T["start_stock"] if r.get("item") == tgt]
                b = hit[0].get("qty") if hit else 0
                if hit:
                    hit[0]["qty"] = q
                else:
                    T["start_stock"].append({"item": tgt, "qty": q, "status": "assumed", "basis": "실험 조건"})
                change(i, v, "초기 보유", b, q)
            elif name in ("변환 실행 시점", "변환 한도", "확률 결과 횟수"):
                rows = [r for r in T.get("conversions") or [] if r.get("key") == tgt]
                if name == "확률 결과 횟수" and not rows:
                    rr = [r for r in T["rewards"] if r.get("rule") == tgt]
                    if not rr:
                        raise EconError(f"없는 변환·지급 규칙: {tgt}")
                    n = _int(val)
                    if n < 0:
                        raise EconError("0 이상")
                    ex = dict(rr[0].get("rule_extra") or {})
                    if not ex.get("draws"):
                        raise EconError(f"확률 결과표가 없는 지급 규칙입니다: {tgt}")
                    b = ex.get("rolls", 1)
                    ex["rolls"] = n
                    rr[0]["rule_extra"] = ex
                    change(i, v, "확률 결과 횟수", b, n)
                    continue
                if not rows:
                    raise EconError(f"없는 변환: {tgt}")
                r0 = rows[0]
                if name == "변환 실행 시점":
                    from .workbook import CONV_TRIGGER
                    t = _enum(val, CONV_TRIGGER)
                    b = r0.get("trigger") or "need"
                    r0["trigger"] = t
                    change(i, v, "실행 시점", CONV_TRIGGER.get(b, b), CONV_TRIGGER.get(t, t))
                elif name == "변환 한도":
                    num, _s, per = str(val).partition("/")
                    n = _int(num)
                    if n < 1 or per.strip() not in ("", "전체"):
                        raise EconError("1 이상의 정수, 또는 n/전체")
                    b = r0.get("limit_count")
                    r0["limit_count"] = n
                    if per or not r0.get("limit_period"):
                        r0["limit_period"] = "none"
                    change(i, v, "한도 횟수", b, val if per else n)
                else:
                    n = _int(val)
                    if n < 0:
                        raise EconError("0 이상")
                    b = 1 if r0.get("rolls") is None else r0["rolls"]
                    r0["rolls"] = n
                    change(i, v, "확률 결과 횟수", b, n)
            elif name == "플레이어 유형":
                run["cohorts"] = _list(val)
            elif name == "조작 순서":
                run["orders"] = _list(val)
        except EconError as e:
            err(i, v, str(e))
    # ---- 배율: 행마다 해당 배율을 모두 곱해 한 번만 반올림(배율끼리 순서 무관). 절대 비용과 겹치면 모호
    mul_vars = [(i, v) for ph, i, v in parsed if v["var"] in MULS]
    if mul_vars:
        factor = {}
        for i, v in mul_vars:
            try:
                m = _num(v.get("value"))
                if m < 0:
                    raise EconError("배율은 0 이상")
                sel_f = _cost_scope(T, v["target"])
                want = {"재료 비용 배율": "material", "재화 비용 배율": "currency"}.get(v["var"])
                n = 0
                for r in T["costs"]:
                    if not sel_f(r) or (v["item"] and r.get("item") != v["item"]):
                        continue
                    if want and (items.get(r.get("item")) or {}).get("cls") != want:
                        continue
                    if id(r) in abs_rows:
                        raise EconError(f"모호: 절대값(단계 비용)으로 바꾼 비용 행({r.get('growth')} {r.get('stage')}단계 "
                                        f"{r.get('item')})에 배율도 겹칩니다. 배율 먼저인지 절대값 먼저인지 정할 수 없습니다. "
                                        "배율의 대상·품목을 좁히거나 단계 비용에 배율을 반영한 값을 적으세요")
                    f0 = factor.setdefault(id(r), [r, 1.0, []])
                    f0[1] *= m
                    f0[2].append(i)
                    n += 1
                if n == 0:
                    raise EconError("배율을 적용할 비용 행이 없습니다(대상·품목 확인)")
            except EconError as e:
                err(i, v, str(e))
        if not errs:
            per_var = defaultdict(lambda: [0, 0])
            for r, m, idx in factor.values():
                b = r.get("qty") or 0
                r["qty"] = _mul(b, m)
                for i in idx:
                    per_var[i][0] += 1
                    per_var[i][1] += int(r["qty"] != b)
            for i, v in mul_vars:
                n, nch = per_var[i]
                changes.append({"index": i, "var": v["var"], "desc": _vdesc(v, nm), "field": "비용 행",
                                "before": f"{n}행", "after": f"×{v.get('value')} ({nch}행 바뀜)", "cell": v.get("_cell")})
                if nch == 0:
                    warns.append({"index": i, "var": v["var"], "desc": _vdesc(v, nm), "cell": v.get("_cell"),
                                  "message": f"현재 값과 같아 바뀌지 않습니다: {_vdesc(v, nm)} ×{v.get('value')}",
                                  "fix": "배율을 바꾸거나 이 변수 행을 지우세요"})
    if not errs:
        for i, hit in touched.items():
            if not hit:
                v = variables[i]
                a = next((r for r in tables.get("assumptions") or [] if r.get("key") == str(v.get("target")).strip()), {})
                warns.append({"index": i, "var": "가정값", "desc": f"가정값 · {a.get('name')}", "cell": v.get("_cell"),
                              "message": f"현재 값과 같아 바뀌지 않습니다: 가정 「{a.get('name')}」 = {v.get('value')}",
                              "fix": "값을 바꾸거나 이 변수 행을 지우세요"})
    active = [{"key": r.get("key"), "name": r.get("name") or r.get("key")} for r in T["growth_systems"]
              if r.get("enabled") is not False]
    return {"tables": T, "run": run, "errors": errs, "warnings": warns, "changes": changes, "active": active,
            "growth": {"mode": mode, "systems": sel}}


def apply_vars(tables, variables):
    """41차 호환: (새 표, 실행 덮어쓰기, 오류 목록). resolve와 같은 규칙(순서 무관·충돌 차단)."""
    r = resolve(tables, {"vars": variables})
    return r["tables"], r["run"], r["errors"]


def run_of(cond, run):
    """조건 하나의 실제 실행 설정(기본 실행 + 조건의 플레이 시간·플레이어 유형·조작 순서). 표 없이 계산한다."""
    r = dict(run)
    for v in (cond or {}).get("vars") or []:
        name = (v.get("var") or "").strip()
        try:
            if name == "플레이 시간":
                r["minutes"] = _num(v.get("value"))
                if not any((x.get("var") or "").strip() == "플레이 일수" for x in cond.get("vars") or []):
                    r["days"] = None
            elif name == "플레이 일수":
                r["days"] = _int(v.get("value"))
            elif name == "플레이어 유형":
                r["cohorts"] = _list(v.get("value"))
            elif name == "조작 순서":
                r["orders"] = _list(v.get("value"))
        except EconError:
            pass
    return r


# ---------------------------------------------------------------- 실험 조건 만들기
def list_conditions(economy):
    """엑셀 「실험조건」 표 → 조건 목록(명시 목록). 47차: 표가 비면 기준 조건 하나(자동)."""
    out = []
    for k, e in (economy.get("experiments") or {}).items():
        out.append({"key": k, "name": e.get("name") or k, "set": e.get("set"), "prod": e.get("prod"),
                    "cons": e.get("cons"), "desc": e.get("desc"), "vars": list(e.get("vars") or []),
                    # 42차: 추가 성장 고정(비우면 원본의 활성 설정 — 41차 파일 호환)
                    "growth": e.get("growth") or "source", "systems": list(e.get("systems") or []),
                    "parent": e.get("parent"),
                    "cell": e.get("_cell")})
    return out or [baseline_condition()]


def combine(axes):
    """조합 생성: axes = [{name, levels: [{name, vars}]}]. 데카르트 곱(3×2×3=18). 축마다 수준 1개 이상."""
    if not axes:
        raise EconError("축이 없습니다")
    for a in axes:
        if not a.get("levels"):
            raise EconError(f"축 「{a.get('name')}」에 수준이 없습니다")
    n = 1
    for a in axes:
        n *= len(a["levels"])
    if n > MAX_CONDITIONS:
        raise EconError(f"조건이 너무 많습니다: {n}개(최대 {MAX_CONDITIONS})")
    out = []
    for i, combo in enumerate(itertools.product(*[a["levels"] for a in axes]), 1):
        vs = []
        for lv in combo:
            vs += list(lv.get("vars") or [])
        out.append({"key": f"X{i:03d}", "name": " · ".join(str(lv.get("name")) for lv in combo),
                    "axes": {a.get("name"): lv.get("name") for a, lv in zip(axes, combo)}, "vars": vs})
    return out


def run_config(economy, override=None):
    run = dict(DEFAULT_RUN)
    run.update((economy or {}).get("run") or {})
    run.update(override or {})
    return run


def plan(conditions, run):
    """실행 수 미리보기. 조건마다 실제 실행 설정(조건별 플레이 시간·유형·순서 덮어쓰기)으로 센다."""
    rows = []
    for c in conditions:
        r = run_of(c, run)
        n = len(r["cohorts"]) * len(r["orders"]) * int(r["samples"])
        rows.append({"key": c.get("key"), "name": c.get("name") or c.get("key"), "minutes": r["minutes"], "days": r.get("days"),
                     "cohorts": list(r["cohorts"]), "orders": list(r["orders"]), "samples": int(r["samples"]), "runs": n})
    comps = {(tuple(x["cohorts"]), tuple(x["orders"]), x["samples"]) for x in rows}
    base = (tuple(run["cohorts"]), tuple(run["orders"]), int(run["samples"]))
    for x in rows:
        x["same_composition"] = (tuple(x["cohorts"]), tuple(x["orders"]), x["samples"]) == base
    per = rows[0]["runs"] if rows and len({x["runs"] for x in rows}) == 1 else None
    return {"conditions": len(conditions), "per_condition": per, "total": sum(x["runs"] for x in rows),
            "rows": rows, "mixed": len(comps) > 1 or len({x["minutes"] for x in rows}) > 1,
            "cohorts": list(run["cohorts"]), "orders": list(run["orders"]), "samples": int(run["samples"]),
            "seed": run["seed"], "minutes": run["minutes"]}


def build(tables, combat, cond, run, detail=False):
    """조건 하나 → (실행 팩 또는 None, 그 조건의 실행 설정, 오류 목록, 적용 표). detail이면 5번째로 resolve 결과."""
    res = resolve(tables, cond)
    T = res["tables"]
    r = dict(run)
    r.update(res["run"])
    for k, lab in (("minutes", "플레이 시간"), ("days", "플레이 일수"), ("cohorts", "플레이어 유형"),
                   ("orders", "조작 순서")):
        if k in res["run"] and not (k == "days" and res["run"][k] is None and run.get(k) is None):
            res["changes"].append({"index": None, "var": lab, "desc": lab, "field": lab, "before": run.get(k),
                                   "after": res["run"][k]})
            if run.get(k) == res["run"][k]:
                res["warnings"].append({"index": None, "var": lab, "desc": lab,
                                        "message": f"현재 값과 같아 바뀌지 않습니다: {lab} = {res['run'][k]}",
                                        "fix": "값을 바꾸거나 이 변수 행을 지우세요"})

    def out(pack, errs):
        return (pack, r, errs, T, res) if detail else (pack, r, errs, T)
    if res["errors"]:
        return out(None, [dict(e, kind="var") for e in res["errors"]])
    cres = compile_rows(T, combat)
    if cres.get("pack") is None:
        return out(None, [{"kind": "compile", "message": e["message"], "table": e.get("table"), "key": e.get("key"),
                           "fix": e.get("fix")} for e in cres["errors"][:20]])
    pack = cres["pack"]
    pack["policies"]["simulation_minutes"] = r["minutes"]
    if r.get("days"):
        # 47차: 달력 일수 실험. 엔진이 유형마다 하루 플레이 분 × 일수로 요청 시간을 정한다
        pack["policies"]["simulation_days"] = int(r["days"])
        spd = int((pack.get("calendar") or {}).get("sessions_per_day") or 1)
        ses = [float(pack["cohorts"][c]["session_minutes"]) for c in r["cohorts"] if c in pack["cohorts"]]
        if ses:   # 관측 칸(그래프 가로축)은 가장 긴 유형의 요청 시간까지
            r["minutes"] = int(r["days"]) * max(ses) * spd
            pack["policies"]["simulation_minutes"] = r["minutes"]
    for c in r["cohorts"]:
        if c not in pack["cohorts"]:
            return out(None, [{"kind": "var", "message": f"없는 플레이어 유형: {c}"}])
    for o in r["orders"]:
        if o not in ORDER_NAMES:
            return out(None, [{"kind": "var", "message": f"없는 조작 순서: {o} (허용: {', '.join(ORDER_NAMES)})"}])
    return out(pack, [])


# ---------------------------------------------------------------- 일괄 실행
_W = {}


def _winit(packs):
    _W["packs"] = packs


def _task(args):
    from .wbrun import run_sample
    cid, cohort, order, seed, idx = args
    rec = run_sample(_W["packs"][cid], cohort, order, seed, idx)
    return cid, trim(rec, cohort, order, idx)


KEEP = ("tx", "gtr", "invo", "bal", "play", "cycles", "starts", "ovf", "gres", "first", "cfirst", "open", "cut",
        "end", "idle", "conv", "draws", "rdraws", "enh", "att", "back",
        "goals", "glog", "acts", "ses")        # 48차: 목표 최초 달성·상태 전이가 일괄 실행에서 사라지지 않게 보존


def trim(rec, cohort, order, idx):
    out = {k: rec.get(k) for k in KEEP}
    if rec.get("rules"):
        out["rules"] = rec["rules"]          # 51차: 귀속 잔고·입장 부족·밀린 교환(규칙이 켜진 원본만)
    out.update(cohort=cohort, order=order, idx=idx)
    return out


def tasks_of(cid, run):
    return [(cid, c, o, run["seed"], i) for c in run["cohorts"] for o in run["orders"] for i in range(int(run["samples"]))]


def run_all(built, workers=1, progress=None, cancel=None):
    """built = {cid: (pack, run)}. 반환 {cid: [표본 기록]} (표본 순서 = 유형 → 순서 → 번호, 조건마다 같다)."""
    tasks = []
    for cid, (pack, run) in built.items():
        tasks += tasks_of(cid, run)
    if len(tasks) > MAX_RUNS:
        raise EconError(f"실행 수가 너무 많습니다: {len(tasks)}(최대 {MAX_RUNS})")
    out = {cid: {} for cid in built}
    packs = {cid: p for cid, (p, _r) in built.items()}
    done = 0
    if workers > 1 and len(tasks) > 8:
        import multiprocessing as mp
        ctx = mp.get_context("fork") if hasattr(__import__("os"), "fork") else mp.get_context()
        with ctx.Pool(workers, initializer=_winit, initargs=(packs,)) as pool:
            for (cid, rec), t in zip(pool.imap(_task, tasks, chunksize=8), tasks):
                out[cid][t[1:]] = rec
                done += 1
                if progress:
                    progress(done, len(tasks))
                if cancel and cancel():
                    pool.terminate()
                    raise EconError("취소했습니다")
    else:
        _winit(packs)
        for t in tasks:
            cid, rec = _task(t)
            out[cid][t[1:]] = rec
            done += 1
            if progress:
                progress(done, len(tasks))
            if cancel and cancel():
                raise EconError("취소했습니다")
    return {cid: [out[cid][t[1:]] for t in tasks_of(cid, built[cid][1])] for cid in built}


# ---------------------------------------------------------------- 원장 해석
CONV_SINK = {"exchange": "교환", "craft": "제작", "dismantle": "분해", "open": "상자 개봉", "sell": "판매", "buy": "구매"}


def _gives(x, key, item):
    """지급 규칙·수령·변환이 이 품목을 주는가(확정 수량, 이어지는 지급, 확률표, 고르는 보상)."""
    pays = [x.get(key), x.get("then"), *(x.get("sequence") or []), *(x.get("choose") or []), *(d.get("grant") for d in x.get("draws") or [])]
    return any((g or {}).get(item, 0) > 0 for g in pays)


def givers(pack, item):
    """이 품목을 얻는 곳 [(표, 키)]: 전투 지급 규칙(확정·확률표), 임무·미션·달성 보상, 교환·개봉. 화면마다 따로 세지 않는다.
    귀속 지갑은 일반 재화의 지급 가운데 귀속 몫(bound)이 붙은 것이다."""
    w = pack.get("wallets") or {}
    split = bool(w) and w.get("on", True) is not False and item == w.get("bound")
    out = []
    for part, key in (("reward_rules", "grant"), ("claims", "grant"), ("conversions", "outputs")):
        for k, x in (pack.get(part) or {}).items():
            if _gives(x, key, item) or split and x.get("bound") and _gives(x, key, w["free"]):
                out.append((part, k))
    return out


EVERY = {"day": "하루마다", "week": "한 주마다", "month": "한 달마다"}


def every(claim):
    """수령을 얼마나 자주 받는가(화면·엑셀 공용 문구). 유효 기간이 있으면 덧붙인다."""
    a, b = claim.get("valid") or (None, None)
    term = " ".join(x for x in (f"{a}부터" if a else "", f"{b} 전까지" if b else "") if x)
    return (EVERY.get(claim.get("period"), "한 번") if claim.get("limit") == "period" else "한 번") + (f"({term})" if term else "")


def takers(pack, item):
    """이 품목을 쓰는 곳 [(표, 키)]: 성장·제작 비용, 교환·개봉의 재료, 켠 강화 방식이 시도에 넣는 것(tries). 귀속 지갑은 일반 재화만 받는(pay=free) 교환을 뺀 나머지다."""
    w = pack.get("wallets") or {}
    split = bool(w) and w.get("on", True) is not False and item == w.get("bound")
    return [(part, k) for part, key in (("investments", "cost"), ("conversions", "inputs")) for k, x in (pack.get(part) or {}).items()
            if item in (x.get(key) or {}) or split and w["free"] in (x.get(key) or {}) and x.get("pay") != "free"] + [("tries", k) for k in in_tries(pack).get(item, ())]


def is_conv(pack, src):
    """47차: 변환(교환·제작·분해·개봉) 거래인가. 유입 = 교환 유입, 지출 = 교환 지출(성장 소비가 아니다)."""
    return isinstance(src, str) and src in (pack.get("conversions") or {})


def run_name(pack, src):
    """52차: 허가증을 내고 한 번 더 들어간 거래의 이름(성장 소비가 아니라 전투 입장에 쓴 것). 그 거래가 아니면 None."""
    if isinstance(src, str) and src.startswith(RUN_SRC):
        c = pack["contents"].get(src[len(RUN_SRC):])
        return f"{c['name']} · {RUN_SINK}" if c else RUN_SINK
    return None


def sink_of(pack, src):
    """소비 거래의 소비처 묶음. 신규 성장은 시스템 이름, 기존은 성장 종류에서."""
    if src in SPECIAL:
        return SPECIAL[src]
    if is_conv(pack, src):
        return CONV_SINK.get(pack["conversions"][src].get("kind"), "교환")
    if run_name(pack, src):
        return RUN_SINK
    inv = pack["investments"].get(src)
    if inv is None:
        return "기타"
    if inv.get("growth_system"):
        return inv.get("category") or inv["growth_system"]
    g = categories.use_group(src, inv, pack)
    return SINK_EXISTING.get(g, "기타")


def is_new(pack, src):
    return bool((pack["investments"].get(src) or {}).get("growth_system"))


def ledger_rows(pack, rec, item=None):
    """표본 하나의 원장 → 거래 행(잔고 전·후 포함). 회차 분 = 누적 분 − 그 회차 시작 분.
    같은 시각·같은 교환 출처의 유입·지출은 한 거래 묶음(group). 47차: 잔고는 초기 보유량(시각 0)에서 시작한다."""
    bal = Counter(rec.get("open") or {})
    starts = {int(k): v for k, v in (rec.get("starts") or {}).items()}
    names = {**{k: v["name"] for k, v in pack["contents"].items()},
             **{k: v["name"] for k, v in pack["investments"].items()},
             **{k: v["name"] for k, v in (pack.get("conversions") or {}).items()}}
    out = []
    grp = 0
    last_ex = None
    for n, (t, k, src, cur, q, a, cy) in enumerate(rec["tx"]):
        before = bal[cur]
        bal[cur] += q if k == 0 else -q
        if item is not None and cur != item:
            continue
        if src == EXCHANGE_SRC or is_conv(pack, src):
            gk = (t, src) if is_conv(pack, src) else t
            if last_ex != gk:
                grp += 1
                last_ex = gk
            g = f"X{grp}"
        else:
            g = f"T{n + 1}"
        if is_conv(pack, src):
            reason = ("교환 유입" if k == 0 else "교환 지출") + f"({sink_of(pack, src)})"
        elif k == 0:
            reason = "교환 유입" if src == EXCHANGE_SRC else "조정" if src == ADJUST_SRC else "지급"
        else:
            reason = SPECIAL.get(src) or (RUN_SINK if run_name(pack, src) else None) or ("신규 성장" if is_new(pack, src) else "기존 성장")
        content = src.split("/")[1] if (k == 0 and isinstance(src, str) and src.count("/") >= 2) else src
        cyc = cy or 1
        out.append({"seq": n + 1, "group": g, "char": a, "cycle": cyc, "t": t,
                    "tc": round(t - starts.get(cyc, 0.0), 4), "source": src,
                    "source_name": names.get(content) or names.get(src) or SPECIAL.get(src) or run_name(pack, src) or src,
                    "item": cur, "reason": reason, "in": q if k == 0 else 0, "out": q if k == 1 else 0,
                    "before": before, "after": bal[cur],
                    "sink": None if k == 0 else sink_of(pack, src)})
    return out


def end_of(pack):
    """조건의 실제 종료 분(시뮬레이션 시간). 없으면 None(관측 종료 없음)."""
    m = (pack.get("policies") or {}).get("simulation_minutes")
    return float(m) if m else None


def _kind(pack, k, src):
    """거래 하나의 항목: received 지급 / refund 조정 환급 / ex_in 교환 유입 / spent_exist·spent_new 성장 소비 /
    ex_out 교환 유출 / expired 소멸."""
    if is_conv(pack, src):
        return "ex_in" if k == 0 else "ex_out"
    if k == 0:
        return "ex_in" if src == EXCHANGE_SRC else "refund" if src == ADJUST_SRC else "received"
    if src == EXPIRE_SRC:
        return "expired"
    if src == EXCHANGE_SRC:
        return "ex_out"
    if src in SPECIAL or run_name(pack, src):
        return "other_out"
    return "spent_new" if is_new(pack, src) else "spent_exist"


# 47차: 품목 수지의 8개 흐름(화면·내보내기 공통 이름). 최종 = 초기 + 생산 + 교환유입 − 교환지출 − 성장소비 − 기타소비 − 만료·소실
FLOW = OrderedDict([("opening", "초기 보유량"), ("received", "콘텐츠 생산량"), ("ex_in", "교환 유입"),
                    ("ex_out", "교환 지출"), ("spent", "성장 소비"), ("other_out", "기타 소비"),
                    ("expired", "만료·소실"), ("closing", "최종 재고")])


def identity(pack, rec):
    """품목별 수지(47차 8개 흐름 FLOW): 최종 = 초기 + 콘텐츠 생산 + 교환유입 − 교환지출 − 성장소비 − 기타소비 − 만료·소실
    (+ 실험 조정 환급). 초기 보유량은 시각 0 상태(콘텐츠 생산이 아니다).
    기초는 엔진이 따로 남긴 실제 기초(rec["open"]), 기말은 엔진의 최종 잔고(bal). 원장으로 역산하지 않는다.
    ok = (계산한 기말 == 엔진 기말). 기초 기록이 없는 옛 결과는 ok = None(검증 불가). 넘침 손실은 별도(ovf)."""
    agg = defaultdict(Counter)
    for (t, k, src, cur, q, a, cy) in rec["tx"]:
        agg[cur][_kind(pack, k, src)] += q
    ovf = Counter()
    for (t, cur, q) in rec.get("ovf") or []:
        ovf[cur] += q
    has_open = "open" in rec and rec.get("open") is not None
    out = {}
    for cur in set(agg) | set(rec.get("bal") or {}) | set((rec.get("open") or {})):
        a = agg[cur]
        closing = (rec.get("bal") or {}).get(cur, 0)
        opening = (rec.get("open") or {}).get(cur, 0) if has_open else None
        spent = a["spent_exist"] + a["spent_new"]
        flow_ = a["received"] + a["refund"] + a["ex_in"] - spent - a["ex_out"] - a["other_out"] - a["expired"]
        calc = None if opening is None else opening + flow_
        out[cur] = {"opening": opening, "received": a["received"], "refund": a["refund"], "ex_in": a["ex_in"],
                    "spent": spent, "spent_exist": a["spent_exist"], "spent_new": a["spent_new"],
                    "ex_out": a["ex_out"], "other_out": a["other_out"], "expired": a["expired"],
                    "closing": closing, "calc_closing": calc,
                    "overflow": ovf.get(cur, 0), "net": None if opening is None else closing - opening,
                    "ok": None if calc is None else calc == closing}
    return out


def audit(pack, rec):
    """42차 원장 감사(엔진 상태와 독립): 음수 잔고, 결제 묶음의 부분 차감(비용과 다름), 같은 단계 재결제(초기화 없이),
    투자 기록에 대응하는 결제 누락, 기초·기말 불일치. 반환 문제 목록(빈 목록 = 이상 없음)."""
    probs = []
    bal = Counter((rec.get("open") or {}))
    for n, (t, k, src, cur, q, a, cy) in enumerate(rec["tx"]):
        bal[cur] += q if k == 0 else -q
        if bal[cur] < 0:
            probs.append({"type": "negative", "t": t, "item": cur, "src": src, "detail": f"잔고 {bal[cur]}"})
    groups = pay_groups(rec, pack["investments"])
    two, pol, swap = pack.get("wallets") or {}, pack["policies"], defaultdict(list)
    for g in rec.get("glog") or []:                            # 룬·쿠폰으로 바꿔 낸 시도(51차 대체 지급): 그 방식의 비용이 기준이다
        if g[3] == "alt":
            swap[(round(g[1], 4), g[4])] += [a["cost"] for a in (pol.get("alt_plans") or {}).get(pol.get("alt_plan")) or [] if a["investment"] == g[4] and a["id"] == g[5]]
    fails = _fails(rec)
    undone_by = {(b[3], b[1], int(b[4])): list(b[2]) for b in rec.get("back") or [] if len(b) >= 5}
    backs = Counter()
    reset_sys = set((pack.get("campaign") or {}).get("reset_growth") or [])
    resets = sorted((float(t), int(c)) for (t, c, _n) in rec.get("gres") or [])
    seen = {}
    for (t, src, a, cy, paid, nth) in groups:
        inv = pack["investments"][src]
        cost = Counter({k: v for k, v in (inv.get("cost") or {}).items() if v})
        if two.get("on") and paid[two["bound"]]:               # 귀속 골드와 일반 골드는 한 비용을 나눠 낸다(51차 두 지갑)
            paid, cost = (Counter({k: v for k, v in (x + Counter({two["free"]: x[two["bound"]]})).items() if k != two["bound"]}) for x in (paid, cost))
        if paid != cost and not any(paid == Counter(c) for c in swap.get((round(t, 4), src), ())):
            probs.append({"type": "partial", "t": t, "src": src, "item": ",".join(sorted(set(paid) | set(cost))),
                          "detail": f"결제 {dict(paid)} ≠ 비용 {dict(cost)}"})
        owner = "account" if inv.get("scope") == "account" else a
        epoch = sum(1 for (rt, rc) in resets if inv.get("growth_system") in reset_sys
                    and (rt, rc) <= (t, cy or 1)) if inv.get("growth_system") else 0
        # 47차: 확률 강화 실패(그 결제 자체)와 실패로 되돌린 단계의 재결제는 중복이 아니다
        if (a, src, nth) in fails:
            for u in undone_by[(a, src, nth)]:
                backs[(u, owner)] += 1          # 원장 순서: 이 실패 뒤의 같은 단계 결제는 새 회차(되돌린 뒤 재도달)
            continue
        key = (src, owner, epoch, backs[(src, owner)])
        if key in seen:
            probs.append({"type": "duplicate", "t": t, "src": src, "item": None,
                          "detail": f"초기화 없이 같은 단계를 다시 결제(처음 {seen[key]}분)"})
        else:
            seen[key] = t
    paid_at = {(src, round(t, 2)) for (t, src, a, cy, _p, _n) in groups}
    for (t, owner, iid) in rec.get("invo") or []:
        cost = (pack["investments"].get(iid) or {}).get("cost") or {}
        if any(v for v in cost.values()) and (iid, round(float(t), 2)) not in paid_at:
            probs.append({"type": "missing", "t": t, "src": iid, "item": None, "detail": "투자 기록에 대응하는 결제 거래가 없음"})
    for cur, d in identity(pack, rec).items():
        if d["ok"] is False:
            probs.append({"type": "identity", "t": None, "src": None, "item": cur,
                          "detail": f"기초 {d['opening']} + 흐름 = {d['calc_closing']} ≠ 엔진 기말 {d['closing']}"})
    return probs


def _series(rec, item, times, pack):
    """표본 하나·품목 하나의 시각별 누적 값(시각 T = T 이하에 정산된 거래만). 반환 각 시각의 dict."""
    pts = sorted(times)
    res = []
    cum = Counter()
    sinks = Counter()
    by_inv = Counter()
    bal = (rec.get("open") or {}).get(item, 0)
    j = 0
    tx = [x for x in rec["tx"] if x[3] == item]
    for T in pts:
        while j < len(tx) and tx[j][0] <= T + 1e-9:
            t, k, src, cur, q, a, cy = tx[j]
            kd = _kind(pack, k, src)
            if k == 0:
                bal += q
            else:
                bal -= q
            cum[kd] += q
            if kd in ("spent_exist", "spent_new"):
                sinks[sink_of(pack, src)] += q
                by_inv[src] += q
            j += 1
        res.append({"prod": cum["received"], "exist": cum["spent_exist"], "new": cum["spent_new"],
                    "expired": cum["expired"], "other_out": cum["ex_out"], "ex_in": cum["ex_in"],
                    "refund": cum["refund"] + cum["ex_in"], "stock": bal, "sinks": dict(sinks), "by_inv": dict(by_inv)})
    return res


def _stats(vals):
    if not vals:
        return {"mean": None, "median": None, "p10": None, "p90": None}
    s = sorted(vals)

    def q(p):
        if len(s) == 1:
            return float(s[0])
        x = p * (len(s) - 1)
        lo = int(math.floor(x))
        hi = min(lo + 1, len(s) - 1)
        return s[lo] + (s[hi] - s[lo]) * (x - lo)
    return {"mean": sum(s) / len(s), "median": statistics.median(s), "p10": q(0.1), "p90": q(0.9)}


def _new_targets(pack):
    """신규 성장 대상 → {system, start, stages: {단계: (투자 키, 비용)}}."""
    out = OrderedDict()
    for iid, inv in pack["investments"].items():
        if not inv.get("growth_system"):
            continue
        d = out.setdefault(inv["growth_target"], {"system": inv["growth_system"], "category": inv.get("category"),
                                                  "stages": OrderedDict()})
        d["stages"][inv["growth_stage"]] = (iid, dict(inv.get("cost") or {}))
    for d in out.values():
        d["start"] = min(d["stages"]) - 1
        d["max"] = max(d["stages"])
        name = pack["investments"][next(iter(d["stages"].values()))[0]].get("name") or ""
        d["name"] = name.rsplit(" ", 1)[0] if " " in name else name
    return out


def pay_groups(rec, srcs):
    """47차: 성장 결제 묶음 [(t, src, 캐릭터, 회차, Counter 비용, 그 투자의 몇 번째 결제)]. 원장 순서대로,
    같은 시각·투자·캐릭터·회차의 연속 줄이 한 결제다. 같은 품목이 다시 나오면 새 결제(같은 분에 확률 강화를 여러 번 시도)."""
    out = []
    cur_key, seen = None, set()
    nth = Counter()
    for (t, k, src, cur, q, a, cy) in rec["tx"]:
        if k != 1 or src not in srcs:
            cur_key = None
            continue
        key = (t, src, a, cy)
        if key != cur_key or cur in seen:
            nth[(a, src)] += 1
            out.append([t, src, a, cy, Counter(), nth[(a, src)]])
            cur_key, seen = key, set()
        seen.add(cur)
        out[-1][4][cur] += q
    return out


def _fails(rec):
    """47차: 강화 실패 {(캐릭터, 투자, 몇 번째 결제): 되돌린 단계 수}."""
    return {(b[3], b[1], int(b[4])): len(b[2]) for b in rec.get("back") or [] if len(b) >= 5}


def _hist(rec, pack, targets):
    """42차: 대상별 단계 이력(결제·초기화)을 시간·회차 순서로. 결제 = 원장의 성장 결제 묶음(같은 시각·투자·캐릭터),
    초기화 = 회차 진입의 성장 초기화(gres, 회차 승계가 초기화인 시스템). 반환 {대상: [(t, cyc, 0 초기화|1 결제, 캐릭터, 단계)]}."""
    iid_of = {}
    for tk, d in targets.items():
        for s, (iid, _c) in d["stages"].items():
            iid_of[iid] = (tk, s)
    ev = defaultdict(list)
    fails = _fails(rec)
    for n, (t, src, a, cy, _paid, nth) in enumerate(pay_groups(rec, iid_of)):
        tk, s = iid_of[src]
        lost = fails.get((a, src, nth))
        # 실패한 결제: 단계는 (s − 1)에서 되돌린 단계 수만큼 내려간다(유지 = 0). 성공: s
        ev[tk].append((t, cy or 1, 1, a, s if lost is None else s - 1 - lost, n))
    reset_sys = set((pack.get("campaign") or {}).get("reset_growth") or [])
    for (t, c, _n) in rec.get("gres") or []:
        for tk, d in targets.items():
            if d["system"] in reset_sys:
                ev[tk].append((float(t), int(c), 0, None, d["start"], -1))
    for tk in ev:
        ev[tk].sort(key=lambda x: (x[0], x[1], x[2], x[5]))
    return {tk: [x[:5] for x in v] for tk, v in ev.items()}


def _stage_at(rec, targets, T, pack=None, hist=None):
    """시각 T의 대상별 상태: 현재 단계(이력 기준, 여러 캐릭터면 가장 높은 단계), 다음 단계, 다음 단계 열림,
    열린 단계 수, 누적 결제 횟수(초기화 뒤 재구매 포함 — 현재 단계와 다르다)."""
    if hist is None:
        hist = _hist(rec, pack or {"campaign": {}}, targets)
    opened = defaultdict(set)
    for (a, iid, pm, inv_t, invd) in rec.get("gtr") or []:
        if pm is not None and pm <= T + 1e-9:
            opened[iid].add(a)
    out = {}
    for tk, d in targets.items():
        cur = {}
        paid = 0
        for (t, cy, kind, a, s) in hist.get(tk, []):
            if t > T + 1e-9:
                break
            if kind == 0:
                cur = {x: d["start"] for x in cur}
            else:
                cur[a] = s
                paid += 1
        st = max(cur.values()) if cur else d["start"]
        n_open = sum(1 for s, (iid, _c) in d["stages"].items() if opened.get(iid))
        nxt = d["stages"].get(st + 1)
        out[tk] = {"stage": st, "next": nxt, "next_open": bool(nxt and opened.get(nxt[0])), "opened": n_open,
                   "paid": paid}
    return out


def shortage(rec, targets, T, item, stock, pack=None, hist=None):
    """42차 부족량(표본 하나·품목 하나·시각 T): 열린 독립 성장의 다음 단계 비용을 모두 더한 뒤 공용 잔고를 한 번만 뺀다.
    반환 (대상 여부, 부족량, 대상별 단독 부족량). 대상 = 그 품목이 드는 다음 단계가 하나 이상 열림.
    잔고는 계정 지갑 하나(이 엔진의 품목 잔고는 계정 공용). 실제 소비에 더하지 않고 시각끼리 더하지 않는다."""
    st = _stage_at(rec, targets, T, pack, hist)
    need, alone = 0, {}
    for tk, x in st.items():
        if x["next"] and x["next_open"] and x["next"][1].get(item):
            c = x["next"][1][item]
            need += c
            alone[tk] = max(0, c - stock)
    if not alone:
        return False, 0, {}
    return True, max(0, need - stock), alone


def _ended_row(T, n):
    return {"t": T, "n": n, "ended": True, "prod": None, "cons_exist": None, "cons_new": None, "cons_total": None,
            "expired": None, "refund": None, "other_out": None, "ex_in": None,
            "stock": {"mean": None, "median": None, "p10": None, "p90": None}, "zero_share": None,
            "short_rate": None, "short_den": None, "short_mean": None, "short_open_mean": None,
            "short_open_rate": None, "short_open_den": None, "short_open_num": None, "short_all_mean": None,
            "short_all_rate": None, "short_all_den": None, "short_all_num": None, "sinks": {}, "by_inv": {}}


def summarize(results, packs, item, times, labels=None):
    """조건별·시각별 비교표 값. results = {cid: [표본]}, packs = {cid: pack}.
    조건의 종료 분보다 늦은 시각은 「관측 종료」(ended, 값 None) — 0이나 마지막 값으로 채우지 않는다."""
    times = sorted(float(t) for t in times)
    out = OrderedDict()
    for cid, recs in results.items():
        pack = packs[cid]
        end = end_of(pack)
        targets = _new_targets(pack)
        # 45차: 이 품목을 비용으로 쓰는 신규 성장 단계가 하나도 없으면 부족 인원·대상자는 「해당 없음」(None)이지 0이 아니다
        na = not any(c.get(item) for d in targets.values() for (_i, c) in d["stages"].values())
        hists = [_hist(r, pack, targets) for r in recs]
        per_t = []
        ser = [_series(r, item, times, pack) for r in recs]
        for ti, T in enumerate(times):
            n = len(recs)
            if end is not None and T > end + 1e-9:
                per_t.append(_ended_row(T, n))
                continue
            col = [s[ti] for s in ser]
            stock = [c["stock"] for c in col]
            amt_all, amt_open = [], []
            for r, c, h in zip(recs, col, hists):
                holder, sh, _alone = shortage(r, targets, T, item, c["stock"], pack, h)
                amt_all.append(sh)
                if holder:
                    amt_open.append(sh)
            sinks = Counter()
            by_inv = Counter()
            for c in col:
                sinks.update(c["sinks"])
                by_inv.update(c["by_inv"])
            m = lambda key: (sum(c[key] for c in col) / n) if n else None  # noqa: E731
            nopen = len(amt_open)
            o_mean = (sum(amt_open) / nopen) if nopen else None
            o_rate = (sum(1 for x in amt_open if x > 0) / nopen) if nopen else None
            per_t.append({
                "t": T, "n": n, "ended": False, "prod": m("prod"), "cons_exist": m("exist"), "cons_new": m("new"),
                "cons_total": (m("exist") + m("new")) if n else None, "expired": m("expired"),
                "refund": m("refund"), "other_out": m("other_out"), "ex_in": m("ex_in"),
                "stock": _stats(stock), "zero_share": (sum(1 for x in stock if x == 0) / n) if n else None,
                # 대상자 기준(다음 단계가 열린 표본) — 41차 열 이름 short_*는 이 값
                "short_rate": o_rate, "short_den": nopen, "short_mean": o_mean,
                "short_open_mean": o_mean, "short_open_rate": o_rate, "short_open_den": nopen,
                "short_open_num": sum(1 for x in amt_open if x > 0),
                # 전체 표본 기준(대상이 아니면 부족량 0으로 분모에 포함)
                "short_all_mean": (sum(amt_all) / n) if n else None,
                "short_all_rate": (sum(1 for x in amt_all if x > 0) / n) if n else None, "short_all_den": n,
                "short_all_num": sum(1 for x in amt_all if x > 0),
                "sinks": {k: v / n for k, v in sinks.items()},
                "by_inv": {k: v / n for k, v in by_inv.items()}, "short_na": na})
            if na:
                per_t[-1].update({k: None for k in ("short_rate", "short_den", "short_mean", "short_open_mean",
                                                    "short_open_rate", "short_open_den", "short_open_num",
                                                    "short_all_mean", "short_all_rate", "short_all_den",
                                                    "short_all_num")})
        out[cid] = per_t
    return out


def stalls(results, packs):
    """47차: 성장 정지·부족 보고(실행 끝 기준). 대상마다 표본별로 최종 단계, 마지막 변화 시각(정지 시작), 다음 단계,
    다음 단계가 열렸는지, 다음 단계 비용 대비 최종 재고의 부족 품목·부족량을 원장에서 다시 센다.
    상태: 최대 단계 도달 / 부족으로 정지 / 선행 조건으로 정지 / 진행 중(부족 없음) — 부족은 오류가 아니라 실행 결과다."""
    out = OrderedDict()
    for cid, recs in results.items():
        pack = packs[cid]
        targets = _new_targets(pack)
        names = {k: v.get("name", k) for k, v in pack["currencies"].items()}
        rows = []
        for tk, d in targets.items():
            fin, since, status, short_n, short_q, nxt_stage = [], [], Counter(), Counter(), Counter(), Counter()
            for r in recs:
                h = _hist(r, pack, {tk: d})
                x = _stage_at(r, {tk: d}, float("inf"), pack, h)[tk]
                ev = h.get(tk) or []
                fin.append(x["stage"])
                since.append(ev[-1][0] if ev else 0.0)
                if x["next"] is None:
                    status["최대 단계 도달"] += 1
                    continue
                nxt_stage[x["stage"] + 1] += 1
                bal = (r.get("bal") or {})
                miss = {cur: q - bal.get(cur, 0) for cur, q in x["next"][1].items() if bal.get(cur, 0) < q}
                if not x["next_open"]:
                    status["선행 조건으로 정지"] += 1
                elif miss:
                    status["부족으로 정지"] += 1
                else:
                    status["진행 중(부족 없음)"] += 1
                for cur, q in miss.items():
                    short_n[cur] += 1
                    short_q[cur] += q
            n = len(recs) or 1
            srt = sorted(since)
            rows.append({"target": tk, "name": d.get("name"), "system": d["system"], "start": d["start"], "max": d["max"],
                         "samples": len(recs), "avg_stage": sum(fin) / n, "min_stage": min(fin) if fin else None,
                         "max_stage": max(fin) if fin else None,
                         "stall_since_median": srt[len(srt) // 2] if srt else None,
                         "next_stage": nxt_stage.most_common(1)[0][0] if nxt_stage else None,
                         "status": {k: v / n for k, v in status.items()},
                         "short": [{"item": cur, "item_name": names.get(cur, cur), "share": short_n[cur] / n,
                                    "mean_qty": short_q[cur] / short_n[cur]} for cur in sorted(short_n, key=lambda c: -short_n[c])]})
        out[cid] = rows
    return out


def effects(conds, results, packs, base=None):
    """47차: 기준 조건과 비교한 효과 여부와, 효과가 없을 때의 이유(자동 순위·추천 없음).
    비교 = 표본별 최종 재고(모든 품목)·성장 대상 최종 단계의 평균. 같은 표본 번호끼리 같은 시드다.
    이유: 바뀐 변환이 실행되지 않음 / 대상 성장이 공급처 없는 재료로 정지 / 정수 반올림으로 값이 그대로 / 기타 제약."""
    keys = [c["key"] for c in conds if c["key"] in results]
    if not keys:
        return {}
    base = base if base in results else keys[0]

    def sig(cid):
        recs, pack = results[cid], packs[cid]
        tg = _new_targets(pack)
        bal, st = Counter(), Counter()
        for r in recs:
            for k, v in (r.get("bal") or {}).items():
                bal[k] += v
            for t, x in _stage_at(r, tg, float("inf"), pack).items():
                st[t] += x["stage"]
        n = len(recs) or 1
        return ({k: v / n for k, v in bal.items() if v}, {k: v / n for k, v in st.items()})

    b = sig(base)
    stall = {x["target"]: x for x in stalls({base: results[base]}, {base: packs[base]})[base]}
    out = {}
    for c in conds:
        cid = c["key"]
        if cid not in results:
            continue
        if cid == base:
            out[cid] = {"base": True, "changed": None, "why": []}
            continue
        s = sig(cid)
        same = s == b
        why = []
        if same:
            pack = packs[cid]
            ran = Counter()
            for r in results[cid]:
                ran.update(r.get("conv") or {})
            for ch in c.get("changes") or []:
                d = ch.get("desc") or ch.get("var") or ""
                if ch.get("before") == ch.get("after"):
                    why.append(f"{d}: 값이 그대로(정수 반올림 등)")
                    continue
                tgt = next((k for k in (pack.get("conversions") or {}) if k in d or
                            pack["conversions"][k].get("name", "\0") in d), None)
                if tgt is not None and not ran.get(tgt):
                    why.append(f"{d}: 이 변환이 실행되지 않음(수요·입력 재료 없음)")
            blocked = [x for x in stall.values() if x["status"].get("부족으로 정지") and x["short"]]
            for x in blocked:
                nos = [sh["item_name"] for sh in x["short"] if sh["share"] >= 1]
                if nos:
                    why.append(f"{x['name']}: {', '.join(nos)} 부족으로 기준에서도 정지 — 순서·비용 변화가 결과를 바꾸지 못함")
            if not why:
                why.append("바뀐 값이 이번 실행 결과를 바꿀 만큼 쓰이지 않음(한도·다른 재료 부족이 먼저 막음)")
        out[cid] = {"base": False, "changed": not same, "why": why[:6]}
    return out


def growth_summary(results, packs, times):
    """성장 누적: 대상별 평균 현재 단계(결제·초기화 이력), 누적 결제 횟수, 단계 분포, 열린 단계, 누적 비용, 미투자·부족 품목."""
    out = OrderedDict()
    for cid, recs in results.items():
        pack = packs[cid]
        end = end_of(pack)
        targets = _new_targets(pack)
        hists = [_hist(r, pack, targets) for r in recs]
        rows = []
        for T in sorted(float(t) for t in times):
            for tk, d in targets.items():
                base = {"t": T, "target": tk, "target_name": d.get("name"), "system": d["system"],
                        "name": d["category"], "start": d["start"], "max": d["max"]}
                if end is not None and T > end + 1e-9:
                    rows.append(dict(base, ended=True, avg_stage=None, avg_opened=None, paid_count=None, dist={},
                                     cost={}, unpaid_share=None, short_items={}))
                    continue
                stages, opened, paid, unpaid, short = [], [], [], 0, Counter()
                cost = Counter()
                iids = {iid for iid, _c in d["stages"].values()}
                for r, h in zip(recs, hists):
                    bal = Counter((r.get("open") or {}))
                    for (t, k, src, cur, q, a, cy) in r["tx"]:
                        if t > T + 1e-9:
                            break
                        bal[cur] += q if k == 0 else -q
                        if k == 1 and src in iids:
                            cost[cur] += q
                    x = _stage_at(r, {tk: d}, T, pack, h)[tk]
                    stages.append(x["stage"])
                    paid.append(x["paid"])
                    opened.append(d["start"] + x["opened"])
                    if x["next"] and x["next_open"]:
                        unpaid += 1
                        for cur, q in x["next"][1].items():
                            if bal[cur] < q:
                                short[cur] += 1
                n = len(recs) or 1
                dist = Counter(stages)
                rows.append(dict(base, ended=False, avg_stage=sum(stages) / n, avg_opened=sum(opened) / n,
                                 paid_count=sum(paid) / n,
                                 dist={str(s): dist.get(s, 0) / n for s in range(d["start"], d["max"] + 1)},
                                 cost={k: v / n for k, v in cost.items()}, unpaid_share=unpaid / n,
                                 short_items={k: v / n for k, v in short.items()}))
        out[cid] = rows
    return out


def flow(results, packs, item, bins):
    """시간 흐름: 구간 경계마다 누적 생산(지급)·누적 성장 소비·누적 소멸·교환·재고(평균, p10·중앙값·p90).
    구간 순증 = 기말 재고 − 기초 재고(소멸·교환 포함). 소멸은 성장 소비가 아니다."""
    edges = list(bins)
    s = summarize(results, packs, item, edges)
    out = OrderedDict()
    for cid, per in s.items():
        open0 = [(r.get("open") or {}).get(item, 0) for r in results[cid]]
        rows, prev = [], None
        for x in per:
            if x.get("ended"):
                rows.append({"t": x["t"], "ended": True, "cum_prod": None, "cum_cons": None, "cum_expired": None,
                             "cum_ex_out": None, "cum_ex_in": None, "stock": None, "p10": None, "median": None,
                             "p90": None, "int_prod": None, "int_cons": None, "int_net": None})
                continue
            row = {"t": x["t"], "ended": False, "cum_prod": x["prod"], "cum_cons": x["cons_total"],
                   "cum_expired": x["expired"], "cum_ex_out": x["other_out"], "cum_ex_in": x["refund"],
                   "stock": x["stock"]["mean"], "p10": x["stock"]["p10"], "median": x["stock"]["median"],
                   "p90": x["stock"]["p90"]}
            row["int_prod"] = x["prod"] - (prev["cum_prod"] if prev else 0)
            row["int_cons"] = x["cons_total"] - (prev["cum_cons"] if prev else 0)
            opening = prev["stock"] if prev else (sum(open0) / len(open0) if open0 else 0)
            row["int_net"] = x["stock"]["mean"] - opening
            rows.append(row)
            prev = row
        out[cid] = rows
    return out


def roadmap(results, packs, items, bins, cycle=None):
    """시간 로드맵: 구간(0~60 …)마다 콘텐츠 첫 성공, 장비 제작, 신규 성장 대상별(시간상 허용 최대 단계 · 선행 조건을
    실제로 충족한 표본 비율 · 평균 실제 투자 단계), 주요 품목의 누적 생산·구간 소비·재고.
    cycle을 주면 그 회차에 들어간 표본만(회차 분 기준). 들어가지 않은 회차는 관측 수 0 · 값 None(미진입).
    이전 회차의 첫 성공·장비 제작은 새 회차 결과로 다시 세지 않는다."""
    out = OrderedDict()
    for cid, recs in results.items():
        pack = packs[cid]
        targets = _new_targets(pack)
        gear_invs = {k for k, v in pack["investments"].items() if v.get("makes_gear")}
        stage_min = {}
        for iid, inv in pack["investments"].items():
            if inv.get("growth_system"):
                m = next((c["min"] for c in inv.get("requires", []) if c.get("type") == "play_minutes"), 0)
                stage_min[iid] = m
        if cycle is None:
            obs = [(r, 0.0, None) for r in recs]
        else:
            obs = []
            for r in recs:
                st = {int(k): float(v) for k, v in (r.get("starts") or {}).items()}
                if cycle in st:
                    nxt = st.get(cycle + 1)
                    obs.append((r, st[cycle], nxt))
        hists = {id(r): _hist(r, pack, targets) for r, _o, _e in obs}
        rows = []
        edges = [0.0] + [float(b) for b in bins]
        nobs = len(obs)
        for i in range(1, len(edges)):
            lo, hi = edges[i - 1], edges[i]
            row = {"from": lo, "to": hi, "n_obs": nobs, "n": len(recs), "contents": None, "gear": None,
                   "systems": OrderedDict(), "targets": OrderedDict(), "items": OrderedDict()}
            if nobs == 0:
                for it in items:
                    row["items"][it] = {"prod": None, "cons": None, "stock": None}
                rows.append(row)
                continue
            n = nobs
            cont = gear = 0.0
            for r, off, nxt in obs:
                lim = off + hi
                if nxt is not None:
                    lim = min(lim, nxt)
                # 첫 성공: 이 회차 창 안에서 처음 성공한 콘텐츠만(이전 회차 성공은 다시 세지 않음)
                if cycle is not None and r.get("cfirst") is not None:
                    first = (r.get("cfirst") or {}).get(str(cycle)) or {}
                else:
                    first = r.get("first") or {}
                cont += sum(1 for c, ft in first.items() if off - 1e-9 <= ft <= lim + 1e-9) / n
                gear += sum(1 for (t2, a, iid) in (r.get("invo") or []) if iid in gear_invs
                            and off - 1e-9 <= t2 <= lim + 1e-9) / n
            row["contents"], row["gear"] = cont, gear
            for tk, d in targets.items():
                allowed = d["start"] + sum(1 for s, (iid, _c) in d["stages"].items() if stage_min.get(iid, 0) <= hi)
                met = 0
                inv_sum = 0.0
                for r, off, nxt in obs:
                    T = off + hi
                    if nxt is not None:
                        T = min(T, nxt - 1e-6)
                    x = _stage_at(r, {tk: d}, T, pack, hists[id(r)])[tk]
                    inv_sum += x["stage"]
                    first_iid = d["stages"][min(d["stages"])][0]
                    if any(iid == first_iid and pm is not None and pm <= T + 1e-9
                           for (a, iid, pm, _it, _iv) in (r.get("gtr") or [])):
                        met += 1
                ent = {"name": d.get("name") or tk, "system": d["category"], "allowed": allowed,
                       "met_share": met / n, "avg": inv_sum / n, "open": allowed > d["start"], "start": d["start"],
                       "max": d["max"]}
                row["targets"][tk] = ent
                # 41차 호환: 시스템 묶음(대상을 합치지 않고 대상 목록을 둔다)
                sy = row["systems"].setdefault(d["category"], {"allowed": allowed, "avg": ent["avg"],
                                                               "open": ent["open"], "targets": []})
                sy["targets"].append(tk)
                if len(sy["targets"]) > 1:
                    sy["allowed"] = sy["avg"] = None          # 대상이 여럿이면 최대값으로 합치지 않는다
            for it in items:
                pr = cs = 0.0
                stock = 0.0
                for r, off, nxt in obs:
                    b = (r.get("open") or {}).get(it, 0)
                    lim = off + hi
                    for (t, k, src, cur, q, a, cy) in r["tx"]:
                        if cur != it:
                            continue
                        if t > lim + 1e-9:
                            break
                        if cycle is not None and (cy or 1) > cycle:
                            break
                        b += q if k == 0 else -q
                        if cycle is not None and (cy or 1) != cycle:
                            continue
                        in_win = (t > off + lo + 1e-9) or (lo == 0 and t >= off - 1e-9)
                        if in_win:
                            kd = _kind(pack, k, src)
                            if kd == "received":
                                pr += q / n
                            elif kd in ("spent_exist", "spent_new"):
                                cs += q / n
                    stock += b / n
                row["items"][it] = {"prod": pr, "cons": cs, "stock": stock}
            rows.append(row)
        out[cid] = rows
    return out


def sink_stage(recs, pack, iid, item, T, cycle=None):
    """42차 소비처 단계 드릴: 조건 하나의 단계(투자 키) 하나·품목 하나·시각 T까지(전 표본). 미결제 표본도 분모에 넣는다.
    반환 {header, rows(표본별 결제 합·거래), total, mean, n, payers}."""
    if iid not in pack["investments"]:
        raise EconError(f"없는 단계: {iid}")
    rows = []
    total = 0
    for i, r in enumerate(recs):
        q_ = 0
        txs = []
        for (t, k, src, cur, q, a, cy) in r["tx"]:
            if t > T + 1e-9:
                break
            if k == 1 and src == iid and cur == item and (cycle is None or (cy or 1) == cycle):
                q_ += q
                txs.append({"t": t, "qty": q, "char": a, "cycle": cy or 1})
        total += q_
        rows.append({"sample": i, "cohort": r.get("cohort"), "order": r.get("order"), "idx": r.get("idx"),
                     "paid": q_, "tx": txs})
    n = len(recs)
    return {"iid": iid, "name": pack["investments"][iid].get("name", iid), "item": item, "t": T, "n": n,
            "total": total, "mean": (total / n) if n else None, "payers": sum(1 for x in rows if x["paid"] > 0),
            "rows": rows}


def carry_info(pack):
    """회차 진입 때 유지·초기화되는 재고와 신규 성장."""
    camp = pack.get("campaign") or {}
    reset_items = list(camp.get("reset_stock") or [])
    reset_sys = list(camp.get("reset_growth") or [])
    keep_items = [k for k in list(pack["currencies"]) if k not in reset_items
                  and pack["currencies"][k].get("kind") != "progress"]
    return {"max_cycles": camp.get("max_cycles", 1), "reset_items": reset_items, "keep_items": keep_items,
            "reset_growth": reset_sys, "note": camp.get("carry")}


# ---------------------------------------------------------------- 내보내기
def ledger_csv(pack, recs, cond_name, item=None, limit=None):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["실험 조건", "표본", "플레이어 유형", "조작 순서", "캐릭터", "회차", "누적 분", "회차 분", "거래 묶음",
                "콘텐츠·대상", "품목", "사유", "소비처", "유입", "지출", "이전 잔고", "이후 잔고"])
    n = 0
    for r in recs:
        for x in ledger_rows(pack, r, item):
            w.writerow([cond_name, r["idx"] + 1, r["cohort"], ORDER_NAMES.get(r["order"], r["order"]), x["char"] or "",
                        x["cycle"], x["t"], x["tc"], x["group"], x["source_name"], x["item"], x["reason"],
                        x["sink"] or "", x["in"], x["out"], x["before"], x["after"]])
            n += 1
            if limit and n >= limit:
                return buf.getvalue()
    return buf.getvalue()


def shown(ch, side):
    """변경 한 줄의 전(before)·후(after) 값을 사람이 읽는 글로: 이름이 있으면 이름, 표면 JSON."""
    v = ch.get(f"{side}_name") or ch.get(side)
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v


def _chg_text(c, group):
    """설명이 없는 조건(웹에서 만든 조건)의 「바뀐 생산/소비」: 실제 적용한 변경 전 → 후(변수 분류 기준)."""
    groups = {v["name"]: v.get("group") for v in var_catalog()}
    parts = [f"{x.get('desc') or x.get('var')}: {shown(x, 'before')} → {shown(x, 'after')}" for x in c.get("changes") or []
             if groups.get(x.get("var")) == group]
    return " · ".join(parts) or None


def table_rows(conds, summ, cid_names, t):
    """비교표 한 시각의 행(화면·CSV·엑셀이 같은 함수로 만든다). 종료 뒤 시각은 ended(값 None, 「관측 종료」)."""
    out = []
    for c in conds:
        per = summ.get(c["key"])
        if not per:
            continue
        x = next((p for p in per if abs(p["t"] - t) < 1e-9), None)
        if x is None:
            continue
        out.append({"key": c["key"], "name": cid_names.get(c["key"], c["key"]),
                    "prod_change": c.get("prod") or _chg_text(c, "생산"),
                    "cons_change": c.get("cons") or _chg_text(c, "소비"), "prod": x["prod"], "cons_exist": x["cons_exist"],
                    "cons_new": x["cons_new"], "cons_total": x["cons_total"], "expired": x["expired"],
                    "stock": x["stock"]["mean"], "median": x["stock"]["median"], "zero_share": x["zero_share"],
                    "short_rate": x["short_rate"], "short_den": x["short_den"], "short_mean": x["short_mean"],
                    "short_all_mean": x.get("short_all_mean"), "short_all_rate": x.get("short_all_rate"),
                    "short_all_den": x.get("short_all_den"), "short_open_num": x.get("short_open_num"),
                    "short_all_num": x.get("short_all_num"), "short_na": bool(x.get("short_na")), "n": x["n"],
                    "ended": bool(x.get("ended")),
                    "state": "관측 종료" if x.get("ended") else "관측"})
    return out


TABLE_COLS = [("name", "실험 조건"), ("prod_change", "바뀐 생산"), ("cons_change", "바뀐 소비"),
              ("prod", "누적 생산"), ("cons_exist", "기존 성장 소비"), ("cons_new", "신규 성장 소비"),
              ("cons_total", "총 소비"), ("expired", "소멸(소비 아님)"), ("stock", "최종 재고(평균)"),
              ("median", "재고 중앙값"), ("zero_share", "재고 0 표본 비율"),
              ("short_rate", "추가 성장 다음 단계 부족률"), ("short_mean", "평균 부족량"), ("short_den", "부족 대상자 수"),
              ("short_all_rate", "부족률(전체 표본)"), ("short_all_mean", "평균 부족량(전체 표본)"),
              ("n", "표본 수"), ("state", "관측 상태")]


def econ_items(pack):
    """원본의 경제 품목 전체(진행 지표 제외, 원본 순서). 고정 목록이나 앞 4개 자르기가 없다."""
    return [k for k, v in pack["currencies"].items() if v.get("kind") != "progress"]


def currencies_of(packs):
    """비교하는 조건들의 품목 정의 합집합(첫 조건 순서 + 다른 조건에만 있는 품목). 첫 조건의 품목만 보면 어떤 조건에서만 생기는
    품목(전리품 가정 등)이 결과에서 사라진다."""
    out = OrderedDict()
    for p in packs.values():
        for k, v in p["currencies"].items():
            out.setdefault(k, v)
    return out


def default_item(pack):
    """47차: 결과·드릴·내보내기의 기본 품목 = 이 원본의 실제 품목에서 고른다(게임별 키를 코드에 두지 않는다).
    원본 품목 순서에서 성장 비용에 쓰이는 첫 품목(원본 작성자가 정한 순서를 따른다), 쓰임이 없으면 첫 경제 품목.
    품목이 없으면 None."""
    items = econ_items(pack)
    if not items:
        return None
    used = {k for inv in pack["investments"].values() for k, q in (inv.get("cost") or {}).items() if q}
    return next((k for k in items if k in used), items[0])


BASELINE_KEY = "BASE"


def baseline_condition():
    """47차: 원본에 실험 조건이 없을 때 자동으로 주는 기준 조건(변수 없음 = 원본 그대로)."""
    return {"key": BASELINE_KEY, "name": "기준(원본 그대로)", "set": None, "prod": None, "cons": None,
            "desc": "원본에 실험 조건이 없어 자동으로 만든 기준 조건", "vars": [], "growth": "source", "systems": [],
            "cell": None, "auto": True}


def by_source(recs, pack, item, T):
    """시각 T까지 공급처(콘텐츠·규칙)별 1인 평균 지급."""
    names = {k: v.get("name", k) for k, v in pack["contents"].items()}
    acc = Counter()
    for r in recs:
        for (t, k, src, cur, q, a, cy) in r["tx"]:
            if t > T + 1e-9:
                break
            if k == 0 and cur == item and src not in SPECIAL:
                parts = str(src).split("/")
                c = parts[1] if len(parts) >= 2 else src
                acc[names.get(c, c)] += q
    n = len(recs) or 1
    return OrderedDict((k, v / n) for k, v in sorted(acc.items(), key=lambda kv: -kv[1]))


def _sheet_name(base, used):
    bad = '[]:*?/\\'
    s = "".join("_" if ch in bad else ch for ch in base)[:31]
    k, i = s, 2
    while k in used:
        suf = f"~{i}"
        k = s[:31 - len(suf)] + suf
        i += 1
    used.add(k)
    return k


def _v(x):
    return None if x is None else (round(x, 4) if isinstance(x, float) else x)


def export_xlsx(conds, packs, results, items, times, run, title="경제 실험 결과", scope="all", view=None, created=None):
    """조건·결과를 엑셀로(원본은 덮어쓰지 않는 별도 파일).
    scope = all(전체 내보내기: 원본의 경제 품목 전부) / view(현재 보기: view = {item, t}의 품목·시각만).
    시트: 실행정보, 실험조건(적용 값·변경 전→후·활성 성장), 품목별 비교표, 공급처별 생산, 소비처별 결제, 성장 누적."""
    from .xlsx import SheetSpec, write_book
    defs = currencies_of(packs)
    names = {c["key"]: c["name"] for c in conds}
    unit = lambda it: defs.get(it, {}).get("name", it)  # noqa: E731
    if scope == "view" and view:
        items = [view["item"]]
        times = [float(view["t"])]
    used = set()
    sheets = []
    rows = [[("실행 정보", "title")], [("내보내기 범위", "header"), "전체 내보내기(모든 경제 품목)" if scope != "view"
                                     else f"현재 보기({unit(items[0])} · {times[0]:g}분)"],
            [("관측 시각(분)", "header"), ", ".join(f"{t:g}" for t in times)],
            [("품목", "header"), ", ".join(f"{unit(it)}({it})" for it in items)],
            [("단위", "header"), "1인(표본) 평균 수량. 비율은 0~1"],
            [("기준 실행", "header"), (json.dumps(run, ensure_ascii=False), "input")], [],
            [(x, "header") for x in ("조건 키", "이름", "종료 분", "표본 수", "플레이어 유형", "조작 순서", "표본 번호 수", "시드")]]
    for c in conds:
        pk = packs[c["key"]]
        recs = results[c["key"]]
        r = c.get("run") or run
        rows.append([c["key"], c["name"], end_of(pk), len(recs), ", ".join(r.get("cohorts") or []),
                     ", ".join(r.get("orders") or []), r.get("samples"), r.get("seed")])
    sheets.append(SheetSpec(_sheet_name("실행정보", used), rows, widths={0: 14, 1: 36, 2: 10, 3: 8, 4: 40, 5: 26, 6: 10, 7: 8}))
    rows = [[("실험 조건", "title")], [("기준 원본에서 독립 파생. 같은 표본 번호는 같은 유형·순서·시드", "note")], [],
            [(x, "header") for x in ("조건 키", "이름", "추가 성장", "활성 성장", "변수", "칸", "변경 전", "변경 후", "엑셀 위치")]]
    for c in conds:
        g = c.get("growth") or "source"
        gname = {"none": "추가 성장 없음", "selected": "선택한 성장만", "source": "원본의 활성 설정 사용"}.get(g, g)
        act = ", ".join(x.get("name") or x.get("key") for x in (c.get("active") or []))
        chs = c.get("changes") or []
        if not chs:
            rows.append([c["key"], c["name"], gname, act, "(변경 없음)", None, None, None, c.get("cell")])
        for ch in chs:
            rows.append([c["key"], c["name"], gname, act, ch.get("desc"), ch.get("field"),
                         shown(ch, "before"), shown(ch, "after"), ch.get("cell")])
    sheets.append(SheetSpec(_sheet_name("실험조건", used), rows,
                            widths={0: 10, 1: 36, 2: 16, 3: 30, 4: 30, 5: 18, 6: 14, 7: 14, 8: 16}))
    for it in items:
        summ = summarize(results, packs, it, times)
        rows = [[(f"비교표 · {unit(it)}({it})", "title")],
                [("1인 평균. 생산 = 지급 유입, 소비 = 성장 결제(소멸·교환 제외). 종료 뒤 시각은 「관측 종료」", "note")], []]
        for t in times:
            rows.append([(f"{t:g}분", "header")])
            rows.append([(lab, "header") for _k, lab in TABLE_COLS])
            for r in table_rows(conds, summ, names, t):
                rows.append([_v(r[k]) for k, _lab in TABLE_COLS])
            rows.append([])
        sheets.append(SheetSpec(_sheet_name(f"{unit(it)}({it})", used), rows, widths={i: 14 for i in range(len(TABLE_COLS))}))
    # 47차: 품목 수지(8개 흐름) — 표본마다 엔진 원장으로 identity를 구해 평균. 최종 = 초기 + 생산 + 교환유입 − … − 만료·소실
    rows = [[("품목 수지(실행 끝까지, 1인 평균)", "title")],
            [("최종 재고 = 초기 보유량 + 콘텐츠 생산량 + 교환 유입 − 교환 지출 − 성장 소비 − 기타 소비 − 만료·소실. "
              "초기 보유량은 시각 0 상태(생산 아님). 「항등식」 = 모든 표본에서 계산 최종 = 엔진 최종", "note")], [],
            [(x, "header") for x in ["조건", "품목"] + list(FLOW.values()) + ["항등식"]]]
    for c in conds:
        pk, recs = packs[c["key"]], results[c["key"]]
        per = [identity(pk, r) for r in recs]
        for it in items:
            ds = [d[it] for d in per if it in d]
            if not ds:
                continue
            avg = lambda f: _v(sum((d.get(f) or 0) for d in ds) / len(recs))  # noqa: E731
            oks = [d.get("ok") for d in ds]
            rows.append([c["name"], unit(it)] + [avg(f) for f in FLOW] +
                        ["확인" if all(o is True for o in oks) else "불일치" if any(o is False for o in oks) else "검증 불가"])
    sheets.append(SheetSpec(_sheet_name("품목수지", used), rows, widths={0: 36, 1: 20, **{i: 12 for i in range(2, 11)}}))
    rows = [[("성장 정지·부족(실행 끝)", "title")],
            [("부족·막힌 성장은 입력 오류가 아니라 실행 결과. 정지 시작 = 그 대상의 마지막 단계 변화 시각(중앙값). "
              "부족량 = 다음 단계 비용 − 최종 재고(부족한 표본 평균)", "note")], [],
            [(x, "header") for x in ("조건", "성장 대상", "평균 최종 단계", "최고 단계", "다음 단계", "정지 시작(분)",
                                     "상태", "부족 품목", "부족 표본 비율", "평균 부족량")]]
    for cid, srows in stalls(results, packs).items():
        for x in srows:
            st = " · ".join(f"{k} {v:.0%}" for k, v in x["status"].items())
            base = [names.get(cid, cid), x["name"], _v(x["avg_stage"]), x["max"], x["next_stage"],
                    _v(x["stall_since_median"]), st]
            if not x["short"]:
                rows.append(base + [None, None, None])
            for sh in x["short"]:
                rows.append(base + [sh["item_name"], _v(sh["share"]), _v(sh["mean_qty"])])
    sheets.append(SheetSpec(_sheet_name("성장정지부족", used), rows,
                            widths={0: 30, 1: 24, 2: 10, 3: 8, 4: 8, 5: 10, 6: 40, 7: 20, 8: 10, 9: 10}))
    rows = [[("공급처별 생산(1인 평균, 관측 시각까지 누적)", "title")], [],
            [(x, "header") for x in ("조건", "품목", "관측 분", "공급처", "생산")]]
    for c in conds:
        pk, recs = packs[c["key"]], results[c["key"]]
        end = end_of(pk)
        for it in items:
            for t in times:
                if end is not None and t > end + 1e-9:
                    rows.append([c["name"], unit(it), t, "관측 종료", None])
                    continue
                for src, q in by_source(recs, pk, it, t).items():
                    rows.append([c["name"], unit(it), t, src, _v(q)])
    sheets.append(SheetSpec(_sheet_name("공급처별생산", used), rows, widths={0: 36, 1: 12, 2: 8, 3: 24, 4: 10}))
    rows = [[("소비처별 결제(1인 평균, 관측 시각까지 누적)", "title")], [],
            [(x, "header") for x in ("조건", "품목", "관측 분", "소비처", "단계", "결제")]]
    for it in items:
        summ = summarize(results, packs, it, times)
        for c in conds:
            pk = packs[c["key"]]
            for x in summ[c["key"]]:
                if x.get("ended"):
                    rows.append([c["name"], unit(it), x["t"], "관측 종료", None, None])
                    continue
                for iid, q in sorted(x["by_inv"].items(), key=lambda kv: -kv[1]):
                    rows.append([c["name"], unit(it), x["t"], sink_of(pk, iid), pk["investments"][iid].get("name", iid),
                                 _v(q)])
    sheets.append(SheetSpec(_sheet_name("소비처별결제", used), rows, widths={0: 36, 1: 12, 2: 8, 3: 16, 4: 24, 5: 10}))
    g = growth_summary(results, packs, times)
    rows = [[("성장 누적", "title")], [],
            [(x, "header") for x in ("조건", "관측 분", "성장", "대상", "평균 현재 단계", "평균 결제 횟수", "평균 열린 단계",
                                     "미투자 비율", "누적 비용", "부족 품목")]]
    for cid, rs in g.items():
        for r in rs:
            if r.get("ended"):
                rows.append([names.get(cid, cid), r["t"], r["name"], r.get("target_name"), "관측 종료"])
                continue
            rows.append([names.get(cid, cid), r["t"], r["name"], r.get("target_name"), _v(r["avg_stage"]),
                         _v(r["paid_count"]), _v(r["avg_opened"]), _v(r["unpaid_share"]),
                         json.dumps({k: round(v, 3) for k, v in r["cost"].items()}, ensure_ascii=False),
                         json.dumps({k: round(v, 3) for k, v in r["short_items"].items()}, ensure_ascii=False)])
    sheets.append(SheetSpec(_sheet_name("성장누적", used), rows,
                            widths={0: 36, 1: 8, 2: 12, 3: 16, 4: 10, 5: 10, 6: 10, 7: 10, 8: 30, 9: 30}))
    return write_book(sheets, title=title, created=created)


def results_csv(conds, packs, results, item, times):
    import csv
    import io
    names = {c["key"]: c["name"] for c in conds}
    summ = summarize(results, packs, item, times)
    buf = io.StringIO()
    w = csv.writer(buf)
    iname = (currencies_of(packs).get(item) or {}).get("name", item)
    w.writerow(["관측 분", "품목", "품목 이름"] + [lab for _k, lab in TABLE_COLS])
    for t in times:
        for r in table_rows(conds, summ, names, t):
            w.writerow([f"{t:g}", item, iname] + ["" if r[k] is None else (round(r[k], 4) if isinstance(r[k], float) else r[k])
                                           for k, _lab in TABLE_COLS])
    return buf.getvalue()


def var_catalog():
    return [{"name": k, **v} for k, v in VARS.items()]


__all__ = ["VARS", "resolve", "run_of", "apply_vars", "combine", "plan", "build", "run_all", "summarize", "growth_summary", "flow",
           "roadmap", "ledger_rows", "identity", "stalls", "effects", "pay_groups", "FLOW", "export_xlsx", "results_csv", "ledger_csv", "list_conditions",
           "run_config", "carry_info", "stage_key", "TABLES"]
