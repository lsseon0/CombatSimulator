"""콘텐츠 보상 정책: 유형별 지급 목표 → 단계별 계획 → 콘텐츠별 가이드(현행·권장·계획) → 게임 변경안.

정책 문서는 게임 팩 밖에 둔다(팩의 kind·category·policies·reward_plans·자동 플레이 로직은 바꾸지 않는다).
지급량의 「현행」은 언제나 지금 보고 있는 팩(원본 또는 변경안)의 지급 규칙에서 읽는다. 정책의 「권장 범위」는 실제 지급에
더하지 않는다. 「계획」은 콘텐츠·지급 규칙·품목별로 따로 저장한 수량이며, 변경안을 만들 때만 팩에 들어간다.

지급 계산은 엔진 규칙을 그대로 따른다(growth.GrowthSim._rule_grant · campaign.CampaignSim._rule_grant):
- 계정 첫 성공 = 성공마다(기본) + 계정 최초(first_success) + 회차 첫(cycle_first_success)
- 같은 회차 재성공 = 성공마다(기본)
- 다음 회차 첫 성공 = 성공마다(기본) + 회차 첫(cycle_first_success)   (계정 최초는 다시 주지 않는다)
- 실패·성공 0회에는 아무것도 주지 않는다. 아이템은 이미 가진 경우 다시 주지 않는다.
- 순서 지급(sequence)·조건 뒤 n번째(success_count_after)·주기 상한(limit)은 플레이 기록이 있어야 확정되므로
  「조건 확인 필요」로 표시한다. 별도 수령(claims)은 활동 자동 지급과 따로 센다.

게임별 ID나 수치를 코드에 두지 않는다. 예시 정책(packs/policy/*.json)은 읽기 전용 원본이다.
"""
from __future__ import annotations

import copy
import hashlib
import json
import datetime as _dt
import math
import re

from .categories import SOURCE_GROUPS
from .pack import make_patch

FORMAT = "content-policy/1"
SEED_FORMAT = "content-policy-seed/1"
WHEN = {"success": "성공마다", "first_success": "계정 첫 성공 추가", "cycle_first_success": "회차 첫 성공 추가",
        "success_count_after": "조건 뒤 n번째 성공", "claim": "별도 수령"}
ROLES = {"recommended": "권장", "required": "필수", "forbidden": "금지", "support": "보조"}
STATUS = {
    "in": "권장 범위 안", "below": "권장보다 적음", "above": "권장보다 많음", "zero": "0개(지급 없음)",
    "forbidden_hit": "금지 품목 지급", "missing_required": "필수 품목 없음", "no_plan": "계획 없음",
    "unlinked": "정책 미연결", "check": "조건 확인 필요", "unbound": "연결된 지급 규칙 없음",
    "hold": "대상 선택 필요(같은 순위 기준이 둘 이상)",
}
CALC_VERSION = "content-policy-calc/2"   # 판정 계산 방식(시점 합계·금지 우선·날짜 명시·단계 보관). 바뀌면 올린다.
REVIEW_STATES = {"draft": "초안", "review": "검토 요청", "final": "확정", "needs_work": "보완 필요", "archived": "보관"}
ITEM_CLASS = {"currency": "공용 재화", "material": "지역 재료", "progress": "진행 기록", "item": "보유 아이템"}
ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")
MAX_TEXT = 400


class PolicyError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(f"{e['path']}: {e['message']}" for e in errors[:5]))
        self.errors = errors


def pack_sha(pack):
    return hashlib.sha256(json.dumps(pack, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _txt(v, n=MAX_TEXT):
    return str(v if v is not None else "")[:n]


# ------------------------------------------------------------------ 시드 → 정책 문서

def from_seed(seed, pack):
    """content-policy-seed/1 → content-policy/1. 단계 키는 기획 구간(초기 매핑)이고, 지역·이정표·최초 회차는 따로 둔다."""
    if seed.get("format") != SEED_FORMAT:
        raise PolicyError([{"path": "format", "message": f"{SEED_FORMAT} 형식이 아닙니다"}])
    region_by_name = {d.get("name"): r for r, d in (pack.get("regions") or {}).items()}
    types = {}
    for tid, t in seed["types"].items():
        alias = [SOURCE_GROUPS[k] for k in SOURCE_GROUPS if k == tid and SOURCE_GROUPS[k] != t.get("name")]
        types[tid] = {"name": t["name"], "goal": t.get("goal", ""), "guide": t.get("guide", ""), "avoid": t.get("avoid", ""),
                      "metric": t.get("metric", ""), "target": t.get("target", ""), "aliases": alias,
                      "kinds": [tid], "owner": "", "version": seed.get("version", "0.1"),
                      "check": {"mode": "manual", "criteria_id": None, "criteria_revision": None,
                                "value": None, "unit": "", "deadline": "", "subject": ""}}
    stages = {}
    for sid, s in seed["stages"].items():
        region = region_by_name.get(s.get("region")) or (sid if sid in (pack.get("regions") or {}) else None)
        stages[sid] = {"name": s["name"], "region": region, "region_name": s.get("region"), "goal": s.get("goal", ""),
                       "milestones": [m["id"] for m in pack.get("milestones") or [] if m.get("region") == region],
                       "first_cycle": None, "trigger": "", "archived": False}
    plans = []
    for p in seed["plans"]:
        plans.append({"id": p["id"], "type": p["kind"], "stage": p["region"], "goal": p.get("goal", ""),
                      "note": p.get("note", ""), "contents": list(p["ids"]), "roles": {c: "main" for c in p["ids"]},
                      "archived": False,
                      "lines": [{"id": "L1", "role": "recommended", "item": p["focus"], "when": p["when"],
                                 "min": p.get("min"), "max": p.get("max"), "basis": p.get("note", ""),
                                 "bind": dict(p.get("bindings") or {}), "growth": None}]})
    doc = {"format": FORMAT, "id": seed["policy_id"], "title": f"{pack['pack'].get('title', seed['pack_id'])} 콘텐츠 보상 정책",
           "version": seed.get("version", "0.1"), "status": seed.get("status", "draft"), "study": seed["study"],
           "pack": {"id": seed["pack_id"], "version": seed["pack_version"]},
           "source": {"kind": "seed", "commit": seed.get("source_commit")},
           "types": types, "stages": stages, "plans": plans, "content_types": {}, "content_rules": [],
           "forbid": [], "exceptions": [], "review": {"state": "draft", "owner": "", "reviewer": ""}}
    return validate(doc, pack)


# ------------------------------------------------------------------ 검증

def _num(v, path, errs, allow_none=True):
    if v is None or v == "":
        if not allow_none:
            errs.append({"path": path, "message": "값이 필요합니다"})
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        errs.append({"path": path, "message": "숫자가 아닙니다"})
        return None
    if v < 0:
        errs.append({"path": path, "message": "0 이상이어야 합니다"})
        return None
    if int(v) != v:
        errs.append({"path": path, "message": "소수는 쓸 수 없습니다(개수)"})
        return None
    return int(v)


def validate(doc, pack, strict_refs=False):
    """구조·수치 검사. 팩에 없는 ID는 경고(warnings)로 남긴다: 다른 환경의 정책을 가져올 때 먼저 보여 준다.
    strict_refs=True면 모르는 ID도 오류로 본다."""
    errs, warns = [], []
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise PolicyError([{"path": "format", "message": f"{FORMAT} 문서가 아닙니다"}])
    d = copy.deepcopy(doc)
    for k in ("id",):
        if not ID_RE.match(str(d.get(k) or "")):
            errs.append({"path": k, "message": "영문·숫자·_- 1~40자"})
    d["title"] = _txt(d.get("title") or d.get("id"), 120)
    items = set(pack.get("currencies", {})) | set(pack.get("items", {}))
    contents, rules = pack.get("contents", {}), pack.get("reward_rules", {})
    types = d.get("types") or {}
    if not isinstance(types, dict) or not types:
        errs.append({"path": "types", "message": "유형이 하나 이상 필요합니다"})
        types = {}
    for tid, t in types.items():
        if not ID_RE.match(tid):
            errs.append({"path": f"types.{tid}", "message": "유형 ID가 올바르지 않습니다"})
        for f in ("name", "goal", "guide", "avoid", "metric", "target", "owner"):
            t[f] = _txt(t.get(f), 120 if f == "name" else MAX_TEXT)
        if not t["name"]:
            errs.append({"path": f"types.{tid}.name", "message": "이름이 필요합니다"})
        t["aliases"] = [_txt(a, 40) for a in (t.get("aliases") or [])][:10]
        t["kinds"] = [_txt(a, 40) for a in (t.get("kinds") or [])][:10]
        ck = t.setdefault("check", {"mode": "manual"})
        if ck.get("mode") not in ("manual", "criteria", "metric"):
            errs.append({"path": f"types.{tid}.check.mode", "message": "manual·criteria·metric 중 하나"})
        if ck.get("mode") == "criteria" and not (ck.get("criteria_id") and isinstance(ck.get("criteria_revision"), int)):
            errs.append({"path": f"types.{tid}.check", "message": "성장 기준 ID와 판(버전)을 함께 지정해야 자동 판정합니다"})
        if ck.get("value") is not None:
            _num(ck.get("value"), f"types.{tid}.check.value", errs)
    stages = d.get("stages") or {}
    for sid, s in stages.items():
        if not ID_RE.match(sid):
            errs.append({"path": f"stages.{sid}", "message": "단계 ID가 올바르지 않습니다"})
        s["name"] = _txt(s.get("name"), 80)
        s["goal"] = _txt(s.get("goal"))
        if s.get("region") and s["region"] not in (pack.get("regions") or {}):
            warns.append({"path": f"stages.{sid}.region", "message": f"팩에 없는 지역: {s['region']}"})
        ms = {m["id"] for m in pack.get("milestones") or []}
        for m in s.get("milestones") or []:
            if m not in ms:
                warns.append({"path": f"stages.{sid}.milestones", "message": f"팩에 없는 이정표: {m}"})
        if s.get("first_cycle") is not None:
            _num(s["first_cycle"], f"stages.{sid}.first_cycle", errs)
    seen_plan, seen_bind = set(), {}
    for i, p in enumerate(d.get("plans") or []):
        path = f"plans[{i}]"
        if not ID_RE.match(str(p.get("id") or "")):
            errs.append({"path": f"{path}.id", "message": "계획 ID가 올바르지 않습니다"})
        elif p["id"] in seen_plan:
            errs.append({"path": f"{path}.id", "message": f"계획 ID 중복: {p['id']}"})
        seen_plan.add(p.get("id"))
        if p.get("type") not in types:
            errs.append({"path": f"{path}.type", "message": f"없는 유형: {p.get('type')}"})
        if p.get("stage") not in stages:
            errs.append({"path": f"{path}.stage", "message": f"없는 단계: {p.get('stage')}"})
        p["goal"], p["note"] = _txt(p.get("goal")), _txt(p.get("note"))
        p["contents"] = [c for c in (p.get("contents") or []) if isinstance(c, str)]
        p.setdefault("roles", {c: "main" for c in p["contents"]})
        for c in p["contents"]:
            if c not in contents:
                warns.append({"path": f"{path}.contents", "message": f"팩에 없는 콘텐츠: {c}"})
        lids = set()
        for j, ln in enumerate(p.get("lines") or []):
            lp = f"{path}.lines[{j}]"
            if not ID_RE.match(str(ln.get("id") or "")) or ln["id"] in lids:
                errs.append({"path": f"{lp}.id", "message": "줄 ID가 없거나 중복입니다"})
            lids.add(ln.get("id"))
            if ln.get("role") not in ROLES:
                errs.append({"path": f"{lp}.role", "message": "필수·권장·금지·보조 중 하나"})
            if ln.get("when") not in ("success", "first_success", "cycle_first_success"):
                errs.append({"path": f"{lp}.when", "message": "지급 시점: 성공마다·계정 첫 성공·회차 첫 성공"})
            if not ln.get("item"):
                errs.append({"path": f"{lp}.item", "message": "품목이 필요합니다"})
            elif ln["item"] not in items:
                warns.append({"path": f"{lp}.item", "message": f"팩에 없는 품목: {ln['item']}"})
            ln["min"] = _num(ln.get("min"), f"{lp}.min", errs)
            ln["max"] = _num(ln.get("max"), f"{lp}.max", errs)
            if ln["min"] is not None and ln["max"] is not None and ln["min"] > ln["max"]:
                errs.append({"path": f"{lp}.min", "message": "최소가 최대보다 큽니다"})
            ln["basis"] = _txt(ln.get("basis"))
            ln.setdefault("growth", None)
            bind = ln.get("bind") or {}
            for c, rid in bind.items():
                r = rules.get(rid)
                if r is None:
                    warns.append({"path": f"{lp}.bind.{c}", "message": f"팩에 없는 지급 규칙: {rid}"})
                elif r.get("content") != c:
                    errs.append({"path": f"{lp}.bind.{c}", "message": f"{rid}는 {c}의 지급 규칙이 아닙니다"})
                elif r.get("when") != ln.get("when"):
                    errs.append({"path": f"{lp}.bind.{c}", "message": f"{rid}의 지급 시점({r.get('when')})이 줄과 다릅니다"})
                key = (c, ln.get("item"), ln.get("when"), ln.get("role"))
                if key in seen_bind and seen_bind[key] != (p.get("id"), ln.get("id")):
                    warns.append({"path": f"{lp}.bind.{c}", "kind": "ambiguous",
                                  "message": f"같은 콘텐츠·품목·시점에 계획이 둘 이상입니다({seen_bind[key][0]} · {p.get('id')}): 하나를 고르세요"})
                seen_bind.setdefault(key, (p.get("id"), ln.get("id")))
    for k, tid in (d.get("content_types") or {}).items():
        if tid is None:                                   # 명시적 연결 해제(미연결)
            continue
        if tid not in types:
            errs.append({"path": f"content_types.{k}", "message": f"없는 유형: {tid}"})
    for i, r in enumerate(d.get("content_rules") or []):
        r["min"] = _num(r.get("min"), f"content_rules[{i}].min", errs)
        r["max"] = _num(r.get("max"), f"content_rules[{i}].max", errs)
        if r["min"] is not None and r["max"] is not None and r["min"] > r["max"]:
            errs.append({"path": f"content_rules[{i}].min", "message": "최소가 최대보다 큽니다"})
    for i, x in enumerate(d.get("exceptions") or []):
        x["min"] = _num(x.get("min"), f"exceptions[{i}].min", errs)
        x["max"] = _num(x.get("max"), f"exceptions[{i}].max", errs)
        if not _txt(x.get("reason")).strip():
            errs.append({"path": f"exceptions[{i}].reason", "message": "예외 사유가 필요합니다"})
        if x.get("status") not in ("requested", "approved", "rejected", "expired"):
            errs.append({"path": f"exceptions[{i}].status", "message": "요청·승인·반려·만료 중 하나"})
        if x["min"] is not None and x["max"] is not None and x["min"] > x["max"]:
            errs.append({"path": f"exceptions[{i}].min", "message": "최소가 최대보다 큽니다"})
        if not x.get("item") or x["item"] not in items:
            errs.append({"path": f"exceptions[{i}].item", "message": f"팩에 없는 품목: {x.get('item')}"})
        if x.get("content") not in contents:
            errs.append({"path": f"exceptions[{i}].content", "message": f"팩에 없는 콘텐츠: {x.get('content')}"})
        if x.get("when") not in ("success", "first_success", "cycle_first_success"):
            errs.append({"path": f"exceptions[{i}].when", "message": "지급 시점: 성공마다·계정 첫 성공·회차 첫 성공"})
        if x.get("review_at") not in (None, "") and not valid_date(x.get("review_at")):
            errs.append({"path": f"exceptions[{i}].review_at", "message": "재검토일은 YYYY-MM-DD 날짜"})
    d.setdefault("content_types", {})
    d.setdefault("content_rules", [])
    d.setdefault("forbid", [])
    d.setdefault("exceptions", [])
    d.setdefault("review", {"state": "draft"})
    if d["review"].get("state") not in REVIEW_STATES:
        errs.append({"path": "review.state", "message": "초안·검토 요청·확정·보완 필요·보관 중 하나"})
    if errs:
        raise PolicyError(errs)
    if strict_refs and warns:
        raise PolicyError(warns)
    d["_warnings"] = warns
    return d


def valid_date(v):
    try:
        return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v))) and bool(_dt.date.fromisoformat(str(v)))
    except ValueError:
        return False


def active_plans(doc):
    """활성 계획: 계획 자체와 그 단계가 모두 보관되지 않은 것. 보관된 단계의 계획은 연결을 지우지 않고 쉬게 둔다."""
    st = (doc or {}).get("stages") or {}
    return [p for p in (doc or {}).get("plans") or []
            if not p.get("archived") and not (st.get(p.get("stage")) or {}).get("archived")]


def strip(doc):
    return {k: v for k, v in doc.items() if not k.startswith("_")}


# ------------------------------------------------------------------ 지급 계산(엔진과 같은 규칙)

def item_class(pack, item):
    if item in pack.get("items", {}):
        return "item"
    return (pack.get("currencies", {}).get(item) or {}).get("kind") or "currency"


def _rules_of(pack, cid):
    return [(rid, r) for rid, r in pack.get("reward_rules", {}).items() if r.get("content") == cid]


def payout(pack, cid, owned=(), runs=3):
    """한 콘텐츠의 실제 지급: 계정 첫 성공 / 같은 회차 재성공 / 다음 회차 첫 성공, 같은 회차 1..runs번 누적.
    owned: 이미 가진 아이템(다른 콘텐츠에서 받음) → 다시 주지 않는다. 순서·조건·상한 규칙은 「조건 확인 필요」."""
    camp = bool(pack.get("campaign"))
    rules = _rules_of(pack, cid)
    notes, check = [], []

    def add(dst, g):
        for k, v in (g or {}).items():
            if v:
                dst[k] = dst.get(k, 0) + v

    first, repeat, nxt = {}, {}, {}
    first_items, nxt_items = [], []
    per_run = [dict() for _ in range(runs)]
    for rid, r in rules:
        w = r.get("when")
        if r.get("limit"):
            check.append(f"{rid}: 주기 상한 {r['limit']}")
        if w == "success":
            if "sequence" in r:
                check.append(f"{rid}: 순서 지급(누적 성공 횟수에 따라 달라짐)")
                seq = r["sequence"]
                for k in range(runs):
                    add(per_run[k], seq[k] if k < len(seq) else r.get("then", {}))
                add(first, seq[0] if seq else r.get("then", {}))
                add(repeat, seq[1] if len(seq) > 1 else r.get("then", {}))
                continue
            for k in range(runs):
                add(per_run[k], r.get("grant"))
            add(first, r.get("grant"))
            add(repeat, r.get("grant"))
            add(nxt, r.get("grant"))
            first_items += r.get("items", [])
            nxt_items += r.get("items", [])
        elif w == "first_success":
            add(first, r.get("grant"))
            add(per_run[0], r.get("grant"))
            first_items += r.get("items", [])
        elif w == "cycle_first_success":
            if not camp:
                check.append(f"{rid}: 회차가 없는 팩의 회차 첫 성공 규칙")
                continue
            add(first, r.get("grant"))
            add(per_run[0], r.get("grant"))
            add(nxt, r.get("grant"))
            first_items += r.get("items", [])
            nxt_items += r.get("items", [])
        elif w == "success_count_after":
            check.append(f"{rid}: 조건 충족 후 {r.get('at_count')}번째 성공에 1회")
        else:
            check.append(f"{rid}: 알 수 없는 지급 시점 {w}")
    owned = set(owned or ())
    dup = sorted(set(first_items) & owned)
    if dup:
        notes.append("이미 가진 아이템은 다시 주지 않음: " + ", ".join(dup))
    first_items = [i for i in dict.fromkeys(first_items) if i not in owned]
    got = set(first_items) | owned
    nxt_items = [i for i in dict.fromkeys(nxt_items) if i not in got]
    cum, tot = [], {}
    for k in range(runs):
        add(tot, per_run[k])
        cum.append(dict(tot))
    other_item_sources = {}
    for it in first_items:
        o = sorted({r2.get("content") for rid2, r2 in pack.get("reward_rules", {}).items()
                    if it in (r2.get("items") or []) and r2.get("content") != cid})
        if o:
            other_item_sources[it] = o
    if other_item_sources:
        notes.append("다른 곳에서 먼저 받으면 여기서는 주지 않음: " +
                     "; ".join(f"{i} ← {', '.join(o)}" for i, o in other_item_sources.items()))
    return {"content": cid, "first": first, "repeat": repeat, "next_cycle_first": nxt if camp else None,
            "first_items": first_items, "next_cycle_items": nxt_items if camp else [],
            "cumulative": cum, "runs": runs, "fail": {}, "check": check, "notes": notes,
            "rules": [rid for rid, _ in rules], "campaign": camp}


def claims_summary(pack):
    """활동 자동 지급과 따로 받는 수령(레벨·보급 실적 등)."""
    out = []
    for cid, c in (pack.get("claims") or {}).items():
        out.append({"id": cid, "name": c.get("name", cid), "limit": c.get("limit", "account_once"),
                    "grant": c.get("grant", {}), "items": c.get("items", [])})
    return out


# ------------------------------------------------------------------ 계획 수량(콘텐츠별)

def qkey(rid, item):
    return f"{rid}|{item}"


def apply_quantities(pack, quantities, contents=None):
    """계획 수량 {콘텐츠: {"규칙ID|품목": 수량 또는 None}}을 팩 사본에 넣는다.
    None(빈칸) = 지금 값 유지, 0 = 그 품목 키를 지움(명시적 미지급). 없는 규칙이면 정해진 ID로 새로 만든다.
    같은 값을 여러 번 넣어도 결과가 같다(누적하지 않음). 지급이 모두 빈 규칙만 지운다(아이템·순서가 남으면 유지)."""
    p = copy.deepcopy(pack)
    rules = p.setdefault("reward_rules", {})
    changed, errs = [], []
    for cid, q in (quantities or {}).items():
        if contents is not None and cid not in contents:
            continue
        if cid not in p.get("contents", {}):
            errs.append({"path": cid, "message": f"팩에 없는 콘텐츠: {cid}"})
            continue
        for key, n in (q or {}).items():
            if n is None or n == "":
                continue
            rid, _, item = key.partition("|")
            if not item:
                errs.append({"path": f"{cid}.{key}", "message": "규칙ID|품목 형식이 아닙니다"})
                continue
            if isinstance(n, bool) or not isinstance(n, (int, float)) or n < 0 or int(n) != n:
                errs.append({"path": f"{cid}.{key}", "message": "0 이상의 정수만 넣을 수 있습니다"})
                continue
            n = int(n)
            r = rules.get(rid)
            if r is None:
                m = re.fullmatch(r"R/(.+)/(first|repeat|cycle)", rid)
                if not m or m.group(1) != cid:
                    errs.append({"path": f"{cid}.{key}", "message": f"없는 지급 규칙: {rid}"})
                    continue
                if n == 0:
                    continue
                when = {"first": "first_success", "repeat": "success", "cycle": "cycle_first_success"}[m.group(2)]
                r = rules[rid] = {"content": cid, "when": when, "grant": {}}
            if r.get("content") != cid:
                errs.append({"path": f"{cid}.{key}", "message": f"{rid}는 이 콘텐츠의 규칙이 아닙니다"})
                continue
            if "sequence" in r:
                errs.append({"path": f"{cid}.{key}", "message": f"{rid}는 순서 지급이라 한 수량으로 바꿀 수 없습니다(조건 확인 필요)"})
                continue
            if item in (p.get("items") or {}):
                its = list(r.get("items") or [])
                if n and item not in its:
                    its.append(item)
                if not n and item in its:
                    its.remove(item)
                if n > 1:
                    errs.append({"path": f"{cid}.{key}", "message": "보유 아이템은 0 또는 1만(계정 보유)"})
                    continue
                before = 1 if item in (r.get("items") or []) else 0
                if its:
                    r["items"] = its
                else:
                    r.pop("items", None)
            else:
                g = r.setdefault("grant", {})
                before = g.get(item, 0)
                if n:
                    g[item] = n
                else:
                    g.pop(item, None)
            if before != n:
                changed.append({"content": cid, "rule": rid, "item": item, "from": before, "to": n})
            if not r.get("grant") and not r.get("items") and "sequence" not in r and not r.get("then"):
                del rules[rid]
    return p, changed, errs


def plan_patch(base_pack, pack, quantities):
    """비교용 변경안 패치: base_pack(원본) 대비 (pack + 계획 수량)의 차이. 삭제는 null."""
    newp, changed, errs = apply_quantities(pack, quantities)
    return make_patch(base_pack, newp), newp, changed, errs


# ------------------------------------------------------------------ 공통 판정(가이드)

def type_of(doc, pack, cid):
    """콘텐츠의 정책 유형: 직접 연결 → 계획에 포함 → 팩 kind(유형 ID·별칭·분류 이름). 없으면 None(미연결)."""
    if not doc:
        return None, None
    cts = doc.get("content_types") or {}
    ct = cts.get(cid)
    if cid in cts and ct is None:
        return None, "연결 해제"
    if ct in doc["types"]:
        return ct, "직접 연결"
    for p in active_plans(doc):
        if cid in p.get("contents", []) and p.get("type") in doc["types"]:
            return p["type"], "단계 계획"
    if any(cid in p.get("contents", []) for p in doc.get("plans") or []):
        return None, "보관된 단계·계획에만 연결"
    c = pack.get("contents", {}).get(cid) or {}
    kind = c.get("kind")
    label = SOURCE_GROUPS.get(kind)
    for tid, t in doc["types"].items():
        if kind and (kind in (t.get("kinds") or []) or kind == tid):
            return tid, "콘텐츠 종류"
    for tid, t in doc["types"].items():
        if label and (label in (t.get("aliases") or []) or label == t.get("name")):
            return tid, f"별칭({label})"
    return None, None


def _milestones(pack, c):
    ms = {m["id"]: m for m in pack.get("milestones") or []}
    out, first_cycle = [], None
    for u in c.get("unlock") or []:
        if u.get("type") == "milestone" and u.get("milestone") in ms:
            out.append({"id": u["milestone"], "name": ms[u["milestone"]].get("name", u["milestone"])})
        if u.get("type") == "cycle":
            first_cycle = u.get("min")
    return out, first_cycle


def _exception_valid(x, today):
    """승인된 예외는 재검토일 당일까지 유효(포함), 다음 날 만료. 판정 날짜(today)는 서버가 명시해 넘긴다.
    날짜가 없으면(None) 재검토일이 있는 예외를 유효로 보지 않는다(9999년처럼 영원히 유효로 보지 않음)."""
    if x.get("status") != "approved":
        return False
    ra = x.get("review_at")
    if not ra:
        return True
    if not today:
        return False
    return str(ra) >= str(today)[:10]


def _growth_for(pack, item, explicit=None):
    """권장 수량의 근거가 되는 성장: 지정값 → (자동 추천) 목표 사슬에서 그 품목을 쓰는 가장 이른 성장."""
    inv = pack.get("investments", {})
    if explicit and explicit in inv:
        return explicit, "지정"
    order = []
    for gid, g in (pack.get("goals") or {}).items():
        for i in g.get("required_investments") or []:
            if i not in order:
                order.append(i)
    for i in order:
        if (inv.get(i, {}).get("cost") or {}).get(item):
            return i, "자동 추천"
    return None, None


def _runs_needed(cost, per):
    if not cost or not per:
        return None
    return math.ceil(cost / per)


def _needs(pack, cid, pay, stock=None):
    """필요 성공 수: 현재 재고 + 이 콘텐츠의 누적 지급(계정 첫 성공 추가 포함)이 성장 비용에 처음 닿는 성공 횟수.
    실제 성장 완료(자동 플레이 결과)와는 따로다. 재고를 모르면(None) 「조건 확인 필요」, 닿지 않으면 「이 경로만으로 부족」."""
    out = {}
    items = set(pay["first"]) | set(pay["repeat"])
    stock = stock or {}
    for item in sorted(items):
        gid, gsrc = _growth_for(pack, item)
        cost = (pack.get("investments", {}).get(gid, {}).get("cost") or {}).get(item) if gid else None
        first, rep = pay["first"].get(item, 0), pay["repeat"].get(item, 0)
        cum = [c.get(item, 0) for c in pay["cumulative"]]
        nd = {"item": item, "growth": gid, "growth_name": pack["investments"][gid]["name"] if gid else None,
              "growth_source": gsrc, "cost": cost, "cumulative": cum, "first": first, "repeat": rep,
              "successes": None, "base_only": None, "state": None, "stock": stock.get(item, 0)}
        st = stock.get(item, 0) if item in stock else 0
        if cost is None:
            nd["state"] = "성장 기준 없음"
        elif pay["check"]:
            nd["state"] = "조건 확인 필요"
        elif st is None or isinstance(st, bool) or not isinstance(st, (int, float)):
            nd["state"] = "조건 확인 필요"
            nd["stock"] = None
        elif st >= cost:
            nd["successes"], nd["state"] = 0, "재고로 충분"
        elif first <= 0 and rep <= 0:
            nd["state"] = "이 경로만으로 부족"
        else:
            if st + first >= cost:
                nd["successes"] = 1
            elif rep > 0:
                nd["successes"] = 1 + math.ceil((cost - st - first) / rep)
            nd["state"] = "계산됨" if nd["successes"] is not None else "이 경로만으로 부족"
        if cost is not None and rep > 0:
            nd["base_only"] = math.ceil(cost / rep)
        out[item] = nd
    return out


def guide(doc, pack, cid, quantities=None, today=None, owned=(), stock=None):
    """콘텐츠 하나의 공통 판정. 모든 화면(지도·표·흐름·공유본·비교)이 이 결과를 그대로 쓴다.
    판정 순서: 전역 금지·엔진 검증 → 승인된 유효 예외 → 개별 콘텐츠 기준 → 단계 계획 → 유형 기본값.
    줄(규칙별 편집 값)과 시점 합계(같은 지급 시점·같은 품목의 모든 규칙 합)를 따로 두고, 판정은 시점 합계로 한다.
    today: 예외 유효성 판정 날짜(서버가 명시). None이면 재검토일이 있는 예외를 유효로 보지 않는다."""
    contents = pack.get("contents", {})
    if cid not in contents:
        raise PolicyError([{"path": "content", "message": f"없는 콘텐츠: {cid}"}])
    c = contents[cid]
    regions = pack.get("regions") or {}
    ms, first_cycle = _milestones(pack, c)
    info = {"id": cid, "name": c.get("name", cid), "kind": c.get("kind"), "kind_label": SOURCE_GROUPS.get(c.get("kind"), c.get("kind")),
            "region": c.get("region"), "region_name": (regions.get(c.get("region")) or {}).get("name"),
            "milestones": ms, "first_cycle": first_cycle, "cycle_reset": bool(c.get("cycle_reset")),
            "optional": bool(c.get("optional"))}
    q = (quantities or {}).get(cid) or {}
    planned_pack, changed, qerrs = apply_quantities(pack, {cid: q}) if q else (pack, [], [])
    cur_pay = payout(pack, cid, owned)
    plan_pay = payout(planned_pack, cid, owned) if q else cur_pay
    tid, tsrc = type_of(doc, pack, cid)
    out = {"content": info, "linked": tid is not None, "type": None, "stage": None, "plans": [], "lines": [],
           "payout": {"current": cur_pay, "planned": plan_pay}, "changed": changed, "quantity_errors": qerrs,
           "claims_excluded": len(pack.get("claims") or {}), "policy": None, "today": today[:10] if today else None,
           "calc_version": CALC_VERSION, "link_source": tsrc, "link_action": None if tid else "연결",
           "needs": _needs(pack, cid, cur_pay, stock), "needs_planned": _needs(planned_pack, cid, plan_pay, stock) if q else None}
    if doc:
        out["policy"] = {"id": doc.get("id"), "version": doc.get("version"), "revision": doc.get("_revision"),
                         "title": doc.get("title"), "state": (doc.get("review") or {}).get("state")}
    if tid:
        t = doc["types"][tid]
        out["type"] = {"id": tid, "name": t["name"], "goal": t["goal"], "guide": t["guide"], "avoid": t["avoid"],
                       "metric": t["metric"], "target": t["target"], "source": tsrc,
                       "check": "직접 검토" if (t.get("check") or {}).get("mode", "manual") == "manual" else "자동 판정(지정 지표)"}
    plans = [p for p in active_plans(doc) if cid in p.get("contents", [])] if tid else []
    stage_id = plans[0]["stage"] if plans else None
    if stage_id is None and doc and tid:
        stage_id = next((s for s, d in doc["stages"].items() if d.get("region") == c.get("region") and not d.get("archived")), None)
    if stage_id and doc and stage_id in doc["stages"]:
        s = doc["stages"][stage_id]
        out["stage"] = {"id": stage_id, "name": s["name"], "goal": s.get("goal"), "region": s.get("region"),
                        "region_name": s.get("region_name"), "from_plan": bool(plans)}
    out["plans"] = [{"id": p["id"], "goal": p["goal"], "note": p["note"], "role": (p.get("roles") or {}).get(cid, "main"),
                     "type": p["type"], "stage": p["stage"]} for p in plans]
    rules = dict(_rules_of(pack, cid))
    prules = dict(_rules_of(planned_pack, cid))
    lines, seen = [], set()

    def amount(rr, rid, item):
        r = rr.get(rid)
        if r is None:
            return None
        if item in (pack.get("items") or {}):
            return 1 if item in (r.get("items") or []) else 0
        if "sequence" in r:
            return None
        return (r.get("grant") or {}).get(item, 0)

    def total(rr, item, when):
        """같은 지급 시점·같은 품목의 모든 규칙 합. 순서 지급이 끼면 모름(None)."""
        n, parts = 0, []
        for rid2, r2 in rr.items():
            if r2.get("when") != when:
                continue
            a = amount(rr, rid2, item)
            if a is None:
                return None, parts
            if a:
                parts.append({"rule": rid2, "amount": a})
            n += a
        return n, parts

    def rule_for(when, item, bound=None):
        if bound and bound in rules:
            return bound
        cands = [rid for rid, r in rules.items() if r.get("when") == when and "sequence" not in r]
        withit = [rid for rid in cands if item in (rules[rid].get("grant") or {}) or item in (rules[rid].get("items") or [])]
        return (withit or cands or [None])[0]

    def forbidden(item, when):
        return any(f.get("item") == item and (not f.get("when") or f.get("when") == when) for f in forb)

    def line(item, when, crit, chain, role="recommended", basis="", growth=None, plan_id=None, bound=None, hold=False):
        rid = rule_for(when, item, bound)
        new_rid = None
        if rid is None:
            new_rid = f"R/{cid}/{ {'success': 'repeat', 'first_success': 'first', 'cycle_first_success': 'cycle'}[when] }"
        if forbidden(item, when):                      # 전역 금지는 어떤 기준·예외보다 먼저(항상 적용)
            role = "forbidden"
            if not chain or chain[0].get("level") != "forbid":
                chain.insert(0, {"level": "forbid", "label": "전역 금지(항상 적용)", "min": 0, "max": 0})
        cur = amount(rules, rid, item) if rid else 0
        k = qkey(rid or new_rid, item)
        pv = q.get(k)
        planned = pv if pv is not None else cur
        tp_cur, parts_cur = total(rules, item, when)
        tp_plan, parts_plan = total(prules, item, when)
        if rid and rid in rules and "sequence" in rules[rid]:
            status, planned, st_cur = "check", None, "check"
        elif hold:
            status = st_cur = "hold"
        else:
            status = _judge(role, tp_plan, crit)
            st_cur = _judge(role, tp_cur, crit)
        same_item_rules = [rid2 for rid2, r2 in rules.items() if rid2 != rid and
                           (item in (r2.get("grant") or {}) or item in (r2.get("items") or []))]
        gid, gsrc = _growth_for(pack, item, growth)
        gcost = (pack.get("investments", {}).get(gid, {}).get("cost") or {}).get(item) if gid else None
        rep = when == "success"
        lines.append({
            "item": item, "item_name": (pack.get("currencies", {}).get(item) or pack.get("items", {}).get(item) or {}).get("name", item),
            "item_class": ITEM_CLASS.get(item_class(pack, item)), "when": when, "when_label": WHEN.get(when, when),
            "role": role, "role_label": ROLES.get(role, role), "rule": rid, "new_rule": new_rid, "key": k,
            "current": cur, "planned": planned, "plan_set": pv is not None, "criterion": crit, "chain": chain,
            "status": status, "status_label": STATUS[status], "basis": basis, "plan": plan_id,
            "timepoint": {"current": tp_cur, "planned": tp_plan, "rules_current": parts_cur, "rules_planned": parts_plan,
                          "status_current": st_cur, "multi": len(parts_cur) > 1 or len(parts_plan) > 1},
            "deviation": None if hold else _dev(tp_plan, crit), "other_rules": same_item_rules,
            "growth": {"id": gid, "name": pack["investments"][gid]["name"], "cost": gcost, "source": gsrc,
                       "runs_current": _runs_needed(gcost, cur) if rep else None,
                       "runs_planned": _runs_needed(gcost, planned) if rep else None} if gid else None})
        seen.add((item, when))

    excs = [x for x in (doc or {}).get("exceptions", []) if x.get("content") == cid]
    crules = [x for x in (doc or {}).get("content_rules", []) if x.get("content") == cid]
    forb = [f for f in (doc or {}).get("forbid", []) if (not f.get("type") or f.get("type") == tid)
            and (not f.get("stage") or f.get("stage") == stage_id)]

    def with_exception(item, when, crit, chain):
        ex = next((x for x in excs if x.get("item") == item and x.get("when") == when), None)
        if ex:
            ok = _exception_valid(ex, today)
            why = "승인" if ok else ("판정 날짜 없음" if ex.get("status") == "approved" and not today else
                                    {"requested": "요청 중", "rejected": "반려", "approved": "재검토 기한 지남",
                                     "expired": "만료"}.get(ex.get("status"), ex.get("status")))
            chain.insert(0, {"level": "exception", "label": f"예외({why})", "min": ex.get("min"), "max": ex.get("max"),
                             "reason": ex.get("reason"), "valid": ok, "review_at": ex.get("review_at"), "judged_on": today})
            if ok:
                crit = {"min": ex.get("min"), "max": ex.get("max"), "source": "승인된 예외", "original": dict(crit or {})}
            else:                                      # 예외가 무효여도 원래 기준과 그 예외 상태를 함께 보인다
                crit = {**dict(crit or {}), "original": dict(crit or {}), "exception": why}
        return crit

    # 같은 순위(단계 계획) 기준이 한 콘텐츠·품목·시점에 둘 이상이고 범위가 다르면 대상을 고를 때까지 판정 보류
    keyed = {}
    for p in plans:
        for ln in p.get("lines") or []:
            keyed.setdefault((ln["item"], ln["when"]), set()).add((ln.get("min"), ln.get("max"), ln.get("role")))
    for p in plans:
        for ln in p.get("lines") or []:
            item, when = ln["item"], ln["when"]
            hold = len(keyed[(item, when)]) > 1
            if (item, when) in seen and not hold:      # 같은 기준을 가진 계획이 둘(복사한 단계 등): 판정은 한 줄
                continue
            chain = [{"level": "stage", "label": f"단계 계획 {p['id']}({ROLES.get(ln['role'])})",
                      "min": ln.get("min"), "max": ln.get("max")}]
            crit = {"min": ln.get("min"), "max": ln.get("max"), "source": f"단계 계획 {p['id']}"}
            cr = next((x for x in crules if x.get("item") == item and x.get("when") == when), None)
            if cr:
                chain.insert(0, {"level": "content", "label": "개별 콘텐츠 기준", "min": cr.get("min"), "max": cr.get("max")})
                crit = {"min": cr.get("min"), "max": cr.get("max"), "source": "개별 콘텐츠 기준"}
                hold = False                       # 상위 순위(콘텐츠 기준)가 있으면 단계 계획끼리의 충돌은 판정에 쓰지 않음
            crit = with_exception(item, when, crit, chain)
            if tid:
                chain.append({"level": "type", "label": f"유형 기본값({doc['types'][tid]['name']}): 문구 목표, 수량 없음", "min": None, "max": None})
            line(item, when, crit, chain, ln.get("role", "recommended"), ln.get("basis") or p.get("note", ""), ln.get("growth"),
                 p["id"], (ln.get("bind") or {}).get(cid), hold=hold)
    for cr in crules:
        if (cr.get("item"), cr.get("when")) not in seen:
            chain = [{"level": "content", "label": "개별 콘텐츠 기준", "min": cr.get("min"), "max": cr.get("max")}]
            crit = with_exception(cr["item"], cr["when"], {"min": cr.get("min"), "max": cr.get("max"), "source": "개별 콘텐츠 기준"}, chain)
            line(cr["item"], cr["when"], crit, chain, cr.get("role", "recommended"), cr.get("basis", ""))
    # 기준이 없는 실제 지급: 계획 없음 / 미연결로 따로 표시(0개·판단 불가와 구분). 금지 품목은 계획 수량으로 판정.
    for rid, r in rules.items():
        gs = dict(r.get("grant") or {})
        for it in r.get("items") or []:
            gs[it] = 1
        for item, n in gs.items():
            if (item, r.get("when")) in seen:
                continue
            pv = q.get(qkey(rid, item))
            planned = pv if pv is not None else (n if "sequence" not in r else None)
            if r.get("when") not in ("success", "first_success", "cycle_first_success") or "sequence" in r:
                st = st_cur = "check"
            elif forbidden(item, r.get("when")):
                st = "forbidden_hit" if planned else "in"
                st_cur = "forbidden_hit" if n else "in"
            else:
                st = st_cur = "no_plan" if tid else "unlinked"
            lines.append({"item": item, "item_name": (pack.get("currencies", {}).get(item) or pack.get("items", {}).get(item) or {}).get("name", item),
                          "item_class": ITEM_CLASS.get(item_class(pack, item)), "when": r.get("when"),
                          "when_label": WHEN.get(r.get("when"), r.get("when")), "role": "forbidden" if st in ("forbidden_hit",) or forbidden(item, r.get("when")) else None,
                          "role_label": "금지" if forbidden(item, r.get("when")) else "기준 없음",
                          "rule": rid, "new_rule": None, "key": qkey(rid, item), "current": n if "sequence" not in r else None,
                          "planned": planned, "plan_set": pv is not None,
                          "criterion": {"min": 0, "max": 0, "source": "전역 금지"} if forbidden(item, r.get("when")) else None,
                          "chain": [{"level": "forbid", "label": "전역 금지(항상 적용)", "min": 0, "max": 0}] if forbidden(item, r.get("when")) else [],
                          "status": st, "status_label": STATUS[st], "basis": "", "plan": None,
                          "timepoint": {"current": n, "planned": planned, "status_current": st_cur, "multi": False},
                          "deviation": None, "other_rules": [], "growth": None})
            seen.add((item, r.get("when")))
    out["lines"] = lines
    out["summary"] = _summary(out)
    return out


def _judge(role, v, crit):
    lo, hi = (crit or {}).get("min"), (crit or {}).get("max")
    if role == "forbidden":
        return "forbidden_hit" if v else "in"
    if v is None:
        return "check"
    if role == "required" and not v:
        return "missing_required"
    if not v and (lo or 0) > 0:
        return "zero"
    if lo is not None and v < lo:
        return "below"
    if hi is not None and v > hi:
        return "above"
    return "in"


def _dev(v, crit):
    if v is None or not crit:
        return None
    lo, hi = crit.get("min"), crit.get("max")
    if lo is not None and v < lo:
        return v - lo
    if hi is not None and v > hi:
        return v - hi
    return 0


def rec_text(crit):
    if not crit:
        return "기준 없음"
    lo, hi = crit.get("min"), crit.get("max")
    if lo is None and hi is None:
        return "수량 기준 없음"
    if lo == hi:
        return str(lo)
    return f"{'' if lo is None else lo}~{'' if hi is None else hi}"


def _summary(g):
    """첫 줄 설명(지급 목적 → 권장량 → 차이). 화면·공유본이 같은 문장을 쓴다."""
    c = g["content"]
    head = [x for x in [g["type"]["name"] if g["type"] else "정책 미연결", g["stage"]["name"] if g["stage"] else None,
                        c.get("region_name")] if x]
    if c["milestones"]:
        head.append(" · ".join(f"{m['name']}({m['id']})" for m in c["milestones"]) + " 후")
    if c.get("first_cycle") and c["first_cycle"] > 1:
        head.append(f"{c['first_cycle']}회차부터")
    main = next((ln for ln in g["lines"] if ln["role"] in ("recommended", "required")), None)
    goal = g["plans"][0]["goal"] if g["plans"] else (g["type"]["goal"] if g["type"] else "")
    out = {"head": " / ".join(head), "goal": goal, "reason": None, "diff": None}
    if main and main["criterion"]:
        gr = main.get("growth")
        out["reason"] = (f"{main['when_label']} {main['item_name']} {rec_text(main['criterion'])}개 권장"
                         + (f" — {gr['name']} 비용 {gr['cost']}개를 {gr['runs_current']}번의 성공으로 모음" if gr and gr.get("runs_current") else ""))
        d = main.get("deviation")
        txt = "권장 범위 안" if not d else (f"권장량보다 {d}개 많음" if d > 0 else f"권장량보다 {-d}개 적음")
        if gr and gr.get("runs_current") and gr.get("runs_planned") and gr["runs_current"] != gr["runs_planned"]:
            txt += f" · {gr['runs_current']}회 → {gr['runs_planned']}회"
        out["diff"] = txt
    return out


def overview(doc, pack, quantities=None, today=None):
    """정책 전체 점검: 유형·계획·연결 콘텐츠·지급 규칙 수, 계획마다 기준 밖 항목. 주요 보상(계획 줄)과 그 밖의 품목을 따로 센다."""
    contents = pack.get("contents", {})
    act = active_plans(doc)
    linked = sorted({c for p in act for c in p.get("contents", [])})
    inactive = sorted({c for p in doc.get("plans", []) for c in p.get("contents", [])} - set(linked))
    rules = pack.get("reward_rules", {})
    whens = {}
    for r in rules.values():
        whens[r.get("when")] = whens.get(r.get("when"), 0) + 1
    main_out, extra = [], []
    per_content = {}
    for cid in contents:
        g = guide(doc, pack, cid, quantities, today)
        per_content[cid] = g
        for ln in g["lines"]:
            row = {"content": cid, "name": g["content"]["name"], "item": ln["item"], "item_name": ln["item_name"], "when": ln["when"],
                   "current": ln["current"], "planned": ln["planned"], "criterion": ln["criterion"],
                   "status": ln["status"], "plan": ln["plan"]}
            if ln["plan"] and ln["status"] in ("above", "below", "zero", "missing_required", "forbidden_hit", "hold"):
                main_out.append(row)
            elif not ln["plan"] and ln["status"] in ("forbidden_hit",):
                extra.append(row)
    unlinked = [c for c in contents if c not in linked]
    return {"types": len(doc.get("types", {})), "plans": len(act), "inactive_contents": inactive,
            "today": today[:10] if today else None, "calc_version": CALC_VERSION,
            "contents": len(contents), "linked_contents": len(linked), "unlinked": unlinked,
            "rules": len(rules), "rules_by_when": whens, "claims": len(pack.get("claims") or {}),
            "out_of_range": main_out, "extra_checks": extra,
            "warnings": doc.get("_warnings", [])}


# ------------------------------------------------------------------ 버전 비교·내보내기

def diff_docs(a, b, path=""):
    """두 정책 문서(같은 문서의 두 판)의 바뀐 값 목록."""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if str(k).startswith("_"):
                continue
            out += diff_docs(a.get(k), b.get(k), f"{path}.{k}" if path else str(k))
    elif isinstance(a, list) and isinstance(b, list) and all(isinstance(x, dict) and "id" in x for x in a + b):
        ia, ib = {x["id"]: x for x in a}, {x["id"]: x for x in b}
        for k in list(dict.fromkeys(list(ia) + list(ib))):
            out += diff_docs(ia.get(k), ib.get(k), f"{path}[{k}]")
    elif a != b:
        out.append({"path": path, "from": a, "to": b})
    return out


def payout_rows(doc, pack, quantities=None, today=None):
    """지급표(CSV): 콘텐츠 × 지급 줄. 지급 기준(권장·필수·금지)과 현행·계획·판정을 함께."""
    rows = []
    for cid in pack.get("contents", {}):
        g = guide(doc, pack, cid, quantities, today)
        for ln in g["lines"]:
            rows.append({"content": cid, "content_name": g["content"]["name"],
                         "type": g["type"]["name"] if g["type"] else "정책 미연결",
                         "stage": g["stage"]["name"] if g["stage"] else "", "plan": ln["plan"] or "",
                         "item": ln["item"], "item_name": ln["item_name"], "item_class": ln["item_class"],
                         "when": ln["when_label"], "role": ln["role_label"], "rule": ln["rule"] or ln["new_rule"] or "",
                         "current": "" if ln["current"] is None else ln["current"],
                         "criterion": rec_text(ln["criterion"]),
                         "criterion_source": (ln["criterion"] or {}).get("source", ""),
                         "planned": "" if ln["planned"] is None else ln["planned"],
                         "status": ln["status_label"], "status_key": ln["status"], "basis": ln["basis"]})
    return rows


PAYOUT_COLUMNS = [("content", "콘텐츠 ID"), ("content_name", "콘텐츠"), ("type", "유형"), ("stage", "단계"),
                  ("plan", "단계 계획"), ("item", "품목 ID"), ("item_name", "품목"), ("item_class", "품목 분류"),
                  ("when", "지급 시점"), ("role", "역할"), ("rule", "지급 규칙 ID"), ("current", "현행"),
                  ("criterion", "지급 기준"), ("criterion_source", "기준 출처"), ("planned", "계획 수량"),
                  ("status", "판정"), ("basis", "산정 근거")]
