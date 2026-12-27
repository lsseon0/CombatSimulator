"""40차 D: 보상 정책을 실제 지급 행(지급표 한 행 = 한 규칙 × 한 품목)에 적용한다.

엑셀 경로(workbook.compile_book)와 기존 보상 정책(content_policy)이 같은 수량 판정(content_policy._judge)을 쓴다.
행 번호가 아니라 안정된 키(규칙 키 · 품목 키 · 정책 계획 키 · 예외 키)로 잇고, 안내에는 현재 파일의 셀 위치를 붙인다.

판정 결과는 세 갈래로 나뉜다.
- 실행 차단(run): 깨진 참조(없는 정책 계획). 업로드 진단에서 오류로 보이고 시뮬레이션을 막는다.
- 확정 차단(confirm): 금지 위반, 품목 불변 조건 위반(허용 단계 이전 지급), 권장 범위 이탈 미승인, 미지정·누락·충돌.
  비교 실험은 허용하되 「미승인」 표시를 붙이고, 승인용 묶음·내보내기는 막는다.
- 참고(info): 승인된 예외로 덮인 이탈, 소개 단계만 이전인 지급 등.
예외는 허용 가능한 규칙(권장 범위 이탈)에만 인정한다. 대상 행·품목·변경 후 수량·검토자·사유·만료일이 맞고
만료 전이어야 한다(만료·재편집 시 다시 판정). 금지와 품목 불변 조건은 예외로 덮지 않는다.
"""
from __future__ import annotations

from collections import defaultdict

from .content_policy import _judge, rec_text

CODES = {
    "unknown_policy": ("run", "없는 정책 계획을 적용했습니다"),
    "forbidden": ("confirm", "금지된 지급입니다"),
    "below": ("confirm", "권장 범위보다 적습니다"),
    "above": ("confirm", "권장 범위보다 많습니다"),
    "zero": ("confirm", "권장량이 있는데 0개입니다"),
    "missing_required": ("confirm", "정책 계획이 요구하는 품목이 지급표에 없습니다"),
    "when_mismatch": ("confirm", "지급 시점이 정책 계획과 다릅니다"),
    "conflict": ("confirm", "같은 행에 범위가 다른 정책 계획이 둘 이상 연결돼 있습니다"),
    "unassigned": ("confirm", "정책 분류·적용 정책이 비어 있습니다(미지정)"),
    "plan_missing": ("confirm", "정책 분류가 「계획 적용」인데 연결된 정책 계획이 없습니다"),
    "stage_conflict": ("confirm", "품목의 첫 허용 단계보다 이른 회차에 지급합니다"),
    "exception_invalid": ("confirm", "예외 키가 유효하지 않습니다"),
    "exception_unapproved": ("confirm", "기존 예외 기록에 검토자·만료일이 없어 승인 근거가 아닙니다"),
    "exception_ok": ("info", "승인된 예외로 허용한 이탈입니다"),
    "intro_only": ("info", "소개 단계만 허용 단계보다 이릅니다(실제 해금은 허용 단계 이후)"),
}


def _num(x):
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else f


def _content_min_cycle(c):
    """콘텐츠의 실제 해금 조건에서 가장 이른 회차(회차 조건이 없으면 1). 소개 단계(stage)는 보지 않는다."""
    lo = 1
    for u in c.get("unlock", []) or []:
        if u.get("type") == "cycle" and u.get("min"):
            lo = max(lo, int(u["min"]))
    return lo


def collect(T, pack, sheet):
    """컴파일 중 원본 행에서 판정 재료를 모은다(날짜 무관). sheet: 표 키 → 시트 이름."""
    plans = {}
    plan_ref = {}
    for r in T.get("pol_plans") or []:
        k = r["v"].get("key")
        if k is None:
            continue
        plans[str(k)] = r["v"]
        plan_ref[str(k)] = {c: f"{sheet['pol_plans']}!{a}" for c, a in r["ref"].items()}
    bound = defaultdict(list)                  # (rule, item) -> [plan keys] (연결 규칙 + 품목)
    for k, v in plans.items():
        for part in str(v.get("bindings") or "").replace("\n", ";").split(";"):
            if "=" in part:
                rid = part.split("=", 1)[1].strip()
                bound[(rid, v.get("focus"))].append(k)
    exc = {str(r["v"].get("key")): dict(r["v"], _cell=f"{sheet['exceptions']}!{r['ref'].get('key')}")
           for r in T.get("exceptions") or [] if r["v"].get("key")}
    stage_cyc = {str(r["v"].get("key")): r["v"].get("cycle") or 1 for r in T.get("roadmap") or [] if r["v"].get("key")}
    first_stage = {}
    for r in T.get("items") or []:
        v = r["v"]
        if v.get("key") and v.get("first_stage"):
            first_stage[str(v["key"])] = {"stage": str(v["first_stage"]), "cycle": stage_cyc.get(str(v["first_stage"])),
                                          "cell": f"{sheet['items']}!{r['ref'].get('first_stage')}"}
    rows = []
    for r in T.get("rewards") or []:
        v = r["v"]
        if v.get("source") not in ("content", "활동") or not v.get("rule") or not v.get("item"):
            continue
        rid, it = str(v["rule"]), str(v["item"])
        rule = pack["reward_rules"].get(rid) or {}
        cid = rule.get("content") or v.get("source_key")
        c = pack["contents"].get(cid) or {}
        rows.append({"rule": rid, "item": it, "content": cid, "kind": c.get("kind"), "region": c.get("region"),
                     "stage": c.get("stage"), "min_cycle": _content_min_cycle(c), "when": rule.get("when") or v.get("event"),
                     "qty": v.get("qty"), "classify": v.get("classify"), "policy": v.get("policy"),
                     "exception": v.get("exception"),
                     "cells": {c2: f"{sheet['rewards']}!{a}" for c2, a in r["ref"].items()}})
    have = {(x["rule"], x["item"]) for x in rows}
    return {"plans": plans, "plan_cells": plan_ref, "bound": {f"{a}|{b}": v for (a, b), v in bound.items()},
            "exceptions": exc, "first_stage": first_stage, "rows": rows,
            "missing": [{"plan": k, "rule": rid, "item": it, "min": plans[k].get("min"),
                         "cell": plan_ref[k].get("focus") or plan_ref[k].get("key")}
                        for (rid, it), ks in bound.items() for k in ks
                        if it and (rid, it) not in have and rid in pack["reward_rules"] and (_num(plans[k].get("min")) or 0) > 0]}


def _exception_status(x, row, today):
    """예외 행 판정: (상태, 이유). 승인은 대상·변경 후 수량·검토자·사유·만료일이 모두 맞고 만료 전일 때만."""
    if x is None:
        return "invalid", "예외 표에 없는 키입니다"
    if str(x.get("target") or "") != f"{row['rule']}|{row['item']}":
        return "invalid", f"예외 대상({x.get('target')})이 이 행({row['rule']}|{row['item']})이 아닙니다"
    if not x.get("reviewer") or not x.get("expires") or not x.get("reason"):
        return "unapproved", "검토자·만료일·허용 사유 중 빈 칸이 있습니다"
    if today and str(x["expires"])[:10] < str(today)[:10]:
        return "expired", f"만료일 {x['expires']}이 지났습니다"
    if _num(x.get("after")) is not None and _num(row["qty"]) != _num(x.get("after")):
        return "stale", f"예외의 변경 후 수량({x.get('after')})과 현재 수량({row['qty']})이 다릅니다(재편집)"
    return "approved", "승인된 예외"


def evaluate(pc, today=None):
    """판정: 지급 행마다 findings. today(YYYY-MM-DD)는 서버가 넘긴다(만료 판정)."""
    if not pc:
        return {"findings": [], "run_block": 0, "confirm_block": 0, "approved": 0, "by_code": {}, "today": today}
    plans, bound, excs = pc["plans"], pc["bound"], pc["exceptions"]
    out = []
    excepted = set()

    def add(code, row, msg=None, cell=None, **kw):
        lvl, text = CODES[code]
        out.append({"code": code, "level": lvl, "message": msg or text, "rule": row.get("rule"), "item": row.get("item"),
                    "content": row.get("content"), "cell": cell, **kw})
    used_exc = set()
    for row in pc["rows"]:
        key = f"{row['rule']}|{row['item']}"
        ks = list(dict.fromkeys(([row["policy"]] if row.get("policy") else []) + bound.get(key, [])))
        if row.get("policy") and row["policy"] not in plans:
            add("unknown_policy", row, f"없는 정책 계획입니다: {row['policy']}", row["cells"].get("policy"))
            ks = [k for k in ks if k in plans]
        qty = _num(row["qty"])
        x = None
        linked = bool(row.get("exception"))
        if linked:
            used_exc.add(str(row["exception"]))
            x = excs.get(str(row["exception"]))
        else:                                   # 예외 표가 이 행을 가리키지만 지급표에서 키를 연결하지 않은 경우(구 기준선·취소)
            x = next((e for e in excs.values() if str(e.get("target") or "") == key), None)
            if x is not None:
                used_exc.add(str(x["key"]))
        if not ks:
            if not row.get("classify") and not row.get("policy"):
                add("unassigned", row, cell=row["cells"].get("classify") or row["cells"].get("item"))
            elif row.get("classify") in ("plan", "계획 적용"):
                add("plan_missing", row, cell=row["cells"].get("policy") or row["cells"].get("classify"))
            continue
        ranges = {(plans[k].get("min"), plans[k].get("max")) for k in ks if plans[k].get("focus") in (None, row["item"])}
        if len(ranges) > 1:
            add("conflict", row, f"범위가 다른 정책 계획이 함께 연결돼 있습니다: {', '.join(ks)}", row["cells"].get("policy"),
                plans=ks)
        for k in ks:
            pl = plans[k]
            if pl.get("focus") not in (None, row["item"]):
                continue
            pcell = pc["plan_cells"].get(k, {})
            if pl.get("forbid"):
                if qty:
                    add("forbidden", row, f"정책 계획 {k}이(가) 금지한 지급입니다(수량 {row['qty']})", row["cells"].get("qty"),
                        plan=k, plan_cell=pcell.get("forbid"))
                continue
            if pl.get("when") and row.get("when") and pl["when"] != row["when"]:
                add("when_mismatch", row, f"지급 시점 {row['when']} ≠ 정책 계획 {k}의 {pl['when']}", row["cells"].get("event"),
                    plan=k, plan_cell=pcell.get("when"))
            crit = {"min": _num(pl.get("min")), "max": _num(pl.get("max"))}
            v = _judge("guide", qty, crit)
            if v in ("below", "above", "zero"):
                st, why = _exception_status(x, row, today) if x is not None else (None, None)
                if st == "approved" and not linked:
                    st, why = "unlinked", "지급표의 예외 키 칸에 연결하지 않은 예외입니다(취소 또는 미연결)"
                if st == "approved":
                    excepted.add(key)
                    add("exception_ok", row, f"{k} 권장 {rec_text(crit)} · 현재 {row['qty']} · 예외 {x['key']} 승인",
                        row["cells"].get("qty"), plan=k, exception=x["key"])
                    continue
                add(v, row, f"정책 계획 {k} 권장 {rec_text(crit)} · 현재 {row['qty']}", row["cells"].get("qty"),
                    plan=k, plan_cell=pcell.get("min"), recommended=rec_text(crit), current=row["qty"])
                if x is not None:
                    code = "exception_unapproved" if st == "unapproved" else "exception_invalid"
                    add(code, row, f"예외 {x.get('key', row.get('exception'))}: {why}",
                        row["cells"].get("exception") or x.get("_cell"), exception=x.get("key") or row.get("exception"),
                        exception_state=st)
            elif x is not None and row.get("exception"):
                st, why = _exception_status(x, row, today)
                if st == "invalid":
                    add("exception_invalid", row, f"예외 {row['exception']}: {why}", row["cells"].get("exception"),
                        exception=row["exception"], exception_state=st)
        if row.get("exception") and str(row["exception"]) not in excs:
            add("exception_invalid", row, f"예외 {row['exception']}: 예외 표에 없는 키입니다", row["cells"].get("exception"),
                exception=row["exception"], exception_state="invalid")
    for m in pc.get("missing", []):
        add("missing_required", {"rule": m["rule"], "item": m["item"]},
            f"정책 계획 {m['plan']}이(가) {m['rule']}에 {m['item']} {m['min']} 이상을 요구하는데 지급 행이 없습니다", m["cell"],
            plan=m["plan"])
    for row in pc["rows"]:
        fs = pc["first_stage"].get(row["item"])
        if not fs or not fs.get("cycle") or not _num(row["qty"]):
            continue
        if row["min_cycle"] < int(fs["cycle"]):
            add("stage_conflict", row, f"{row['item']}의 첫 허용 단계 {fs['stage']}({fs['cycle']}회차)보다 이른 "
                f"{row['min_cycle']}회차부터 지급합니다", fs["cell"], stage=fs["stage"], qty_cell=row["cells"].get("qty"))
    # 중복 메시지 제거(같은 코드·행·계획)
    seen, uniq = set(), []
    for f in out:
        k = (f["code"], f["rule"], f["item"], f.get("plan"), f.get("exception"))
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return {"findings": uniq, "run_block": sum(1 for f in uniq if f["level"] == "run"),
            "confirm_block": sum(1 for f in uniq if f["level"] == "confirm"),
            "approved": sum(1 for f in uniq if f["code"] == "exception_ok"),
            "by_code": {c: sum(1 for f in uniq if f["code"] == c) for c in CODES if any(f["code"] == c for f in uniq)},
            "today": today}


def row_findings(ev, rule, item=None):
    return [f for f in ev.get("findings", []) if f["rule"] == rule and (item is None or f["item"] == item)]


def row_plans(pc, rule, item):
    """이 지급 행에 걸리는 정책 계획(행의 정책 키 + 계획의 연결 규칙): 권장 품목·수량 범위와 원본 셀."""
    if not pc:
        return []
    row = next((r for r in pc["rows"] if r["rule"] == rule and r["item"] == item), None)
    ks = ([row["policy"]] if row and row.get("policy") else []) + pc["bound"].get(f"{rule}|{item}", [])
    out = []
    for k in dict.fromkeys(ks):
        pl = pc["plans"].get(k)
        if pl is None:
            continue
        out.append({"key": k, "kind": pl.get("kind"), "region": pl.get("region"), "focus": pl.get("focus"),
                    "when": pl.get("when"), "min": _num(pl.get("min")), "max": _num(pl.get("max")),
                    "forbid": pl.get("forbid") is True,
                    "cells": pc["plan_cells"].get(k, {})})
    return out


def content_plans(pc, content):
    """콘텐츠에 연결된 정책 계획 전체(지급 행이 없는 권장 품목 포함)."""
    if not pc:
        return []
    rules = {r["rule"] for r in pc["rows"] if r["content"] == content}
    rules |= {m["rule"] for m in pc.get("missing", []) if m.get("content") == content}
    seen, out = set(), []
    for key in pc["bound"]:
        rid, it = key.split("|", 1)
        if rid in rules or rid == content:
            for p in row_plans(pc, rid, it if it != "None" else None):
                if p["key"] not in seen:
                    seen.add(p["key"])
                    out.append({**p, "rule": rid})
    for r in pc["rows"]:
        if r["content"] == content and r.get("policy") in pc["plans"] and r["policy"] not in seen:
            seen.add(r["policy"])
            out.extend({**p, "rule": r["rule"]} for p in row_plans(pc, r["rule"], r["item"]) if p["key"] == r["policy"])
    return out
