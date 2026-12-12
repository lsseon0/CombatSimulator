"""자원 분류(공용 재화·지역 재료·진행 지표)와 원산지 검증.

원정 팩(growth-pack/3 + currencies[*].kind)에서만 켜진다. kind가 하나도 없는 팩(기존 캠페인·과거 결과 스냅숏)은
예전 그대로 읽는다.

- currency(공용 재화): 지역·조작 액터가 바뀌어도 같은 계정 잔고. 어느 지역 활동에서나 지급할 수 있다.
- material(지역 재료): 원산지(origin) 하나. 지급(반복·계정/회차 최초·별도 수령·투자 뒤 조건부 지급)은 원산지 지역의
  활동·수령에서만 생긴다. 이미 모은 재료는 어느 지역 성장의 비용으로도 쓸 수 있다.
- progress(진행 지표): 여정 XP·보급 크레딧 같은 누적 지표. 성장 비용·환전에 쓸 수 없다.
"""
from __future__ import annotations

KINDS = ("currency", "material", "progress")
KIND_LABELS = {"currency": "공용 재화", "material": "지역 재료", "progress": "진행 지표"}


def classified(pack):
    """자원 분류를 쓰는 팩인가(원정 팩)."""
    return any(isinstance(c, dict) and "kind" in c for c in (pack.get("currencies") or {}).values())


def kind_of(pack, cur):
    c = (pack.get("currencies") or {}).get(cur) or {}
    if "kind" in c:
        return c["kind"]
    return "progress" if c.get("spendable") is False else "currency"


def origin_of(pack, cur):
    c = (pack.get("currencies") or {}).get(cur) or {}
    return c.get("origin") if c.get("kind") == "material" else None


def region_name(pack, r):
    return ((pack.get("regions") or {}).get(r) or {}).get("name", r)


def cur_name(pack, cur):
    return ((pack.get("currencies") or {}).get(cur) or {}).get("name", cur)


def origin_message(pack, cur, region, where):
    """원산지 불일치 문구: 재료·원산지·지급 위치를 함께 보여 준다."""
    o = origin_of(pack, cur)
    return (f"원산지 불일치 — {cur_name(pack, cur)}({cur})의 원산지는 {region_name(pack, o)}({o})인데 "
            f"{where}은(는) {region_name(pack, region) if region else '지역 없음'}({region or '-'})에서 지급합니다. "
            f"지역 재료는 원산지 활동·수령에서만 지급할 수 있습니다(다른 지역 성장의 비용으로 쓰는 것은 허용).")


def _grants_of_rule(r):
    yield from (r.get("grant") or {}).items()
    for g in r.get("sequence") or []:
        yield from g.items()
    yield from (r.get("then") or {}).items()


def grant_sites(pack):
    """모든 지급선: (경로, 재화, 수량, 지급 지역, 설명). 원산지 검사·지도·편집기가 같이 쓴다."""
    contents = pack.get("contents") or {}
    out = []
    for rid, r in (pack.get("reward_rules") or {}).items():
        if not isinstance(r, dict):
            continue
        c = contents.get(r.get("content")) or {}
        for cur, n in _grants_of_rule(r):
            out.append((f"reward_rules.{rid}.grant.{cur}", cur, n, c.get("region"),
                        f"활동 「{c.get('name', r.get('content'))}」 지급 규칙 {rid}"))
    for cid, cl in (pack.get("claims") or {}).items():
        if not isinstance(cl, dict):
            continue
        site = (cl.get("site") or {}).get("region")
        for g in [cl.get("grant") or {}] + list(cl.get("choose") or []):
            for cur, n in g.items():
                out.append((f"claims.{cid}.grant.{cur}", cur, n, site,
                            f"별도 수령 「{cl.get('name', cid)}」" + ("" if site else "(수령 지역 미지정)")))
    for iid, inv in (pack.get("investments") or {}).items():
        if not isinstance(inv, dict):
            continue
        for i, cg in enumerate(inv.get("grants_on") or []):
            for cur, n in (cg.get("grant") or {}).items():
                out.append((f"investments.{iid}.grants_on[{i}].grant.{cur}", cur, n, cg.get("region"),
                            f"투자 「{inv.get('name', iid)}」의 조건부 지급"))
    return out


def validate(p, v):
    """원정 팩 자원 분류 검증(validate_v3에서 부른다). 분류가 없는 팩은 건너뛴다."""
    if not classified(p):
        return
    cur = p["currencies"]
    regions = p.get("regions") or {}
    contents = p.get("contents") or {}
    for c, d in cur.items():
        path = f"currencies.{c}"
        if not isinstance(d, dict):
            continue
        k = d.get("kind")
        if k not in KINDS:
            v.err(f"{path}.kind", f"{', '.join(KINDS)} 중 하나여야 합니다(원정 팩은 모든 자원을 분류합니다)")
            continue
        if k == "material":
            if d.get("origin") not in regions:
                v.err(f"{path}.origin", "지역 재료는 원산지 지역(regions의 ID) 하나가 필요합니다")
        elif "origin" in d:
            v.err(f"{path}.origin", "원산지는 지역 재료에만 둡니다")
        if k == "progress" and d.get("spendable", False) is not False:
            v.err(f"{path}.spendable", "진행 지표는 지출할 수 없습니다(spendable=false)")
    # 지급선 원산지
    for path, c, n, region, where in grant_sites(p):
        if kind_of(p, c) == "material" and n and region != origin_of(p, c):
            v.err(path, origin_message(p, c, region, where))
    # 비용: 진행 지표 금지(지역 재료는 어느 지역 성장에도 사용 가능)
    for iid, inv in (p.get("investments") or {}).items():
        if not isinstance(inv, dict):
            continue
        for c in inv.get("cost") or {}:
            if c in cur and kind_of(p, c) == "progress":
                v.err(f"investments.{iid}.cost.{c}",
                      f"진행 지표 {cur_name(p, c)}는 성장 비용으로 연결할 수 없습니다(누적 진행 판정에만 사용)")
    for i, e in enumerate((p.get("campaign") or {}).get("exchange") or []):
        if not isinstance(e, dict):
            continue
        for side in ("from", "to"):
            c = e.get(side)
            if c in cur and kind_of(p, c) != "currency":
                v.err(f"campaign.exchange[{i}].{side}",
                      f"환전은 공용 재화끼리만 합니다({cur_name(p, c)}는 {KIND_LABELS[kind_of(p, c)]})")
    # 수령 지역·조건부 지급
    for cid, cl in (p.get("claims") or {}).items():
        site = cl.get("site") if isinstance(cl, dict) else None
        if site is None:
            continue
        path = f"claims.{cid}.site"
        if not isinstance(site, dict) or site.get("region") not in regions:
            v.err(f"{path}.region", "수령 지역은 정의된 지역이어야 합니다")
            continue
        for j, c in enumerate(site.get("earn_on") or []):
            if c not in contents:
                v.err(f"{path}.earn_on[{j}]", f"정의되지 않은 콘텐츠: {c}")
            elif contents[c].get("region") != site["region"]:
                v.err(f"{path}.earn_on[{j}]", f"자격을 만드는 활동 {contents[c]['name']}은(는) 수령 지역 밖입니다")
    for iid, inv in (p.get("investments") or {}).items():
        if not isinstance(inv, dict):
            continue
        for i, cg in enumerate(inv.get("grants_on") or []):
            path = f"investments.{iid}.grants_on[{i}]"
            if cg.get("method") not in ("activity_success", "manual_claim"):
                v.err(f"{path}.method", "activity_success 또는 manual_claim")
            if cg.get("limit") not in ("cycle_first_while_owned", "cycle_once"):
                v.err(f"{path}.limit", "cycle_first_while_owned 또는 cycle_once")
            for j, c in enumerate(cg.get("contents") or []):
                if c not in contents:
                    v.err(f"{path}.contents[{j}]", f"정의되지 않은 콘텐츠: {c}")
            for c in cg.get("grant") or {}:
                if c not in cur:
                    v.err(f"{path}.grant.{c}", "정의되지 않은 재화")
            if cg.get("region") is not None and cg["region"] not in regions:
                v.err(f"{path}.region", "정의되지 않은 지역")


def check_edit(pack, kind, cur, content=None, investment=None, claim=None):
    """편집기 저장 전 검사: (허용 여부, 이유). kind='grant'는 활동 → 재화 지급선, kind='cost'는 재화 → 성장 비용선."""
    if not classified(pack) or cur not in (pack.get("currencies") or {}):
        return True, ""
    k = kind_of(pack, cur)
    if kind == "grant":
        if k == "material" and claim is not None:
            c = (pack.get("claims") or {}).get(claim) or {}
            region = (c.get("site") or {}).get("region")
            if region != origin_of(pack, cur):
                return False, origin_message(pack, cur, region, f"수령 「{c.get('name', claim)}」(현지 수령 지역 없음)"
                                             if region is None else f"수령 「{c.get('name', claim)}」")
        elif k == "material":
            region = ((pack.get("contents") or {}).get(content) or {}).get("region")
            if region != origin_of(pack, cur):
                cname = (pack["contents"].get(content) or {}).get("name", content)
                return False, origin_message(pack, cur, region, f"활동 「{cname}」")
        return True, ""
    if k == "progress":
        return False, f"진행 지표 {cur_name(pack, cur)}는 성장 비용으로 연결할 수 없습니다(누적 진행 판정에만 사용)"
    if k == "material":
        inv = (pack.get("investments") or {}).get(investment) or {}
        return True, (f"허용 — {cur_name(pack, cur)}(원산지 {region_name(pack, origin_of(pack, cur))})는 다른 지역에서 열리는 "
                      f"「{inv.get('name', investment)}」의 비용으로도 쓸 수 있습니다. 부족분은 원산지 재방문으로 확보합니다.")
    return True, ""
