"""표시·정책 공용 분류: 활동(얻는 곳), 재화·아이템(얻는 것), 성장 항목(쓰는 곳)의 종류.

분류는 팩의 구조 필드(콘텐츠 kind, 재화 kind·origin, 성장 항목의 makes_gear·teaches·mod·slot·effects·requires)에서
계산한다. 게임별 ID나 수치를 코드에 두지 않는다. 팩이 항목에 `category`를 적으면 그 값을 우선한다.

이 분류는 보기(지도 묶음)와 플레이어 성향(어떤 성장을 먼저 살지)에만 쓴다. 지급·비용·재고 계산에는 영향이 없다.
"""
from __future__ import annotations

# 얻는 곳: 콘텐츠 kind → 묶음
SOURCE_GROUPS = {
    "story": "스토리", "field": "필드 탐색", "boss": "보스", "mission": "임무", "optional": "선택 도전",
    "endgame": "반복 도전", "repeat": "반복 도전", "farm": "반복 도전", "event": "이벤트",
}
SOURCE_ORDER = ["스토리", "필드 탐색", "보스", "임무", "선택 도전", "반복 도전", "이벤트", "보상 수령", "레벨 보상", "미분류"]

# 쓰는 곳: 성장 항목 → 묶음
USE_ORDER = ["장비 제작", "장비 숙련·강화", "기술 습득", "기술 변형·연계", "능력치 훈련", "장비 보조", "야영지", "동료",
             "미분류"]

# 얻는 것: 재화 kind → 묶음(공용 재화는 품목별로 하나씩, 재료는 산지별)
ITEM_GROUPS = {"currency": "공용 재화", "material": "재료", "progress": "누적 기록", "item": "보유 조건(설계도·교본)"}
ITEM_ORDER = ["공용 재화", "재료", "제작 재료", "보유 조건(설계도·교본)", "누적 기록", "미분류"]


def source_group(content):
    if content.get("category"):
        return content["category"]
    return SOURCE_GROUPS.get(content.get("kind"), "미분류")


def _flat(conds):
    for c in conds or []:
        if c.get("type") == "any":
            yield from _flat(c.get("of"))
        else:
            yield c


def use_group(iid, inv, pack=None):
    """성장 항목의 종류. 구조 필드만 본다(ID 접두어를 쓰지 않는다)."""
    if inv.get("category"):
        return inv["category"]
    if inv.get("makes_gear"):
        return "장비 제작"
    if any("gear" in e for e in inv.get("effects") or []) or any(c.get("type") == "gear" for c in _flat(inv.get("requires"))):
        return "장비 숙련·강화"
    if inv.get("teaches"):
        return "기술 습득"
    if inv.get("mod"):
        return "기술 변형·연계"
    axis = (inv.get("design") or {}).get("axis")
    slot = inv.get("slot")
    if slot == "camp" or axis == "camp":
        return "야영지"
    if slot == "ally_order" or axis == "companion":
        return "동료"
    if slot or axis == "equipment":
        return "장비 보조"
    if inv.get("effects"):
        return "능력치 훈련"
    return "미분류"


# 성향 정의에서 쓰는 큰 분류(여러 묶음을 하나로)
STYLE_CLASS = {
    "장비 제작": "equipment", "장비 숙련·강화": "equipment", "장비 보조": "equipment",
    "기술 습득": "action", "기술 변형·연계": "action", "능력치 훈련": "training",
    "야영지": "facility", "동료": "companion", "미분류": "other",
}


def style_class(iid, inv, pack=None):
    return STYLE_CLASS.get(use_group(iid, inv, pack), "other")


def item_group(cur, cdef):
    """재화(currencies 항목)의 묶음과 산지. (묶음, 산지 ID 또는 None)."""
    kind = cdef.get("kind")
    if kind == "material":
        return "재료", cdef.get("origin")
    if kind == "progress" or cdef.get("spendable") is False:
        return "누적 기록", None
    if kind == "currency":
        return "공용 재화", None
    return "미분류", None
