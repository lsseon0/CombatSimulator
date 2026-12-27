"""지급 정책표: 팩에서 재화별 지급처·조건·수량·구분·사용처·기준 대비 변경값을 만든다(CSV·Markdown).

귀속·상한·리셋은 현재 엔진이 지원하지 않으므로 '미지원'으로 표시한다. 운영 달력은 범위 밖이다.
"""
from __future__ import annotations

import csv
import io

from .pack import describe

COLUMNS = [("currency", "재화 ID"), ("currency_name", "재화"), ("role", "담당 티어·용도"),
           ("source_id", "지급 규칙·수령 ID"), ("source", "지급처"), ("kind", "구분"), ("condition", "조건"),
           ("amount", "회당 수량"), ("plans", "보상안"), ("sinks", "사용처(투자 ID 비용)"),
           ("change", "기준 대비 변경"), ("binding", "귀속"), ("cap", "상한"), ("reset", "리셋")]
UNSUPPORTED = "미지원"


def _tiers(pack):
    """투자 ID → 목표 단계(필수 투자 사슬 포함)."""
    tier = {}
    for gid, g in sorted(pack["goals"].items(), key=lambda x: x[1]["deadline"]["value"]):
        todo = list(g["required_investments"])
        while todo:
            x = todo.pop()
            tier.setdefault(x, g["stage"])
            todo += [c["investment"] for c in pack["investments"][x].get("requires", []) if c["type"] == "invested"]
    return tier


def _role(pack, cur, tier):
    if pack["currencies"][cur].get("role"):
        return pack["currencies"][cur]["role"]
    uses = [(tier.get(i, "목표 외"), inv["name"]) for i, inv in pack["investments"].items()
            if inv.get("cost", {}).get(cur)]
    if not uses:
        return "사용처 없음" if pack["currencies"][cur].get("spendable", True) else "조건·기록용(지출 불가)"
    stages = sorted({u[0] for u in uses})
    return f"{'·'.join(stages)} / " + ", ".join(u[1] for u in uses)


def _amount(rule, cur):
    if "sequence" in rule:
        seq = [str(g.get(cur, 0)) for g in rule["sequence"]]
        return f"{'·'.join(seq)}, 이후 {rule.get('then', {}).get(cur, 0)}"
    return str(rule.get("grant", {}).get(cur, 0))


def _kind(rule):
    w = rule["when"]
    if w == "first_success":
        return "최초"
    if w == "success_count_after":
        return "조건부 1회"
    if w == "cycle_first_success":
        return "회차 첫 성공"                      # 계정 최초·반복과 따로(회차마다 다시 받음)
    return "반복(순서별)" if "sequence" in rule else "반복"


def _rule_touches(rule, cur):
    gs = [rule.get("grant", {})] + rule.get("sequence", []) + [rule.get("then", {})]
    return any(cur in g for g in gs)


# 변경 비교 필드(표시 이름). 같은 지급 규칙·수령 ID끼리 이전→이후로 비교한다.
FIELDS = [("source", "지급처"), ("kind", "구분"), ("count", "성공 횟수"), ("cond_core", "조건"),
          ("amount", "수량"), ("plans", "보상안")]


def _entries(pack):
    """{(자원, 지급 ID): 필드}. 자원 = 재화 ID 또는 아이템 ID. 지급 규칙과 일회 수령 모두."""
    out = {}
    for rid, r in pack["reward_rules"].items():
        content = pack["contents"][r["content"]]
        cond = [f"{content['name']} 성공"]
        cond += [f"해금: {describe(c, pack)}" for c in content.get("unlock", [])]
        if r["when"] == "success_count_after":
            cond += [f"이후 조건: {describe(c, pack)}" for c in r.get("after", [])]
        core = "; ".join(cond)           # 변경 비교용(성공 횟수는 따로 비교)
        if r["when"] == "success_count_after":
            cond.append(f"조건 충족 후 {r['at_count']}번째 성공에 1회")
        base = {"source": content["name"], "kind": _kind(r),
                "count": f"{r['at_count']}회" if r["when"] == "success_count_after" else "",
                "condition": "; ".join(cond), "cond_core": core,
                "plans": ",".join(r.get("plans", [])) or "전체", "type": "rule"}
        for cur in pack["currencies"]:
            if _rule_touches(r, cur):
                out[(cur, rid)] = {**base, "amount": _amount(r, cur)}
        for it in r.get("items", []):
            out[(it, rid)] = {**base, "amount": "1개(계정 보유)"}
    for cid, c in pack.get("claims", {}).items():
        base = {"source": c.get("name", cid), "kind": "수령(계정 1회)", "count": "",
                "condition": "; ".join(describe(x, pack) for x in c.get("requires", [])) or "없음",
                "plans": "전체", "type": "claim"}
        base["cond_core"] = base["condition"]
        for cur, n in c.get("grant", {}).items():
            out[(cur, cid)] = {**base, "amount": str(n)}
    return out


def _diff(a, b):
    return [f"{lab} {a[k] or '없음'}→{b[k] or '없음'}" for k, lab in FIELDS if a[k] != b[k]]


def _summary(e):
    return ", ".join(f"{lab} {e['condition'] if k == 'cond_core' else e[k]}" for k, lab in FIELDS
                     if e[k] and k != "count")


def policy_rows(pack, base=None):
    """재화·아이템별 지급 행. base가 있으면 같은 지급 ID끼리 필드별 이전→이후, 추가·삭제 행을 표시한다."""
    tier = _tiers(pack)
    cur_e, base_e = _entries(pack), (_entries(base) if base is not None else {})
    rows = []

    def sinks(p, cur):
        if cur not in p.get("currencies", {}):
            used = [i for i, inv in p["investments"].items()
                    if any(c.get("type") == "item" and c.get("item") == cur for c in inv.get("requires", []))]
            return "; ".join(f"{i} 선행 조건 ({p['investments'][i]['name']})" for i in used)
        return "; ".join(f"{i} {inv['cost'][cur]} ({inv['name']})" for i, inv in p["investments"].items()
                         if inv.get("cost", {}).get(cur))

    def row(res, name, role, sid, e, change):
        return {"currency": res, "currency_name": name, "role": role, "source_id": sid,
                "source": e["source"] if e else "지급처 없음", "kind": e["kind"] if e else "-",
                "condition": e["condition"] if e else "-", "amount": e["amount"] if e else "0",
                "plans": e["plans"] if e else "-", "sinks": snk, "change": change,
                "binding": UNSUPPORTED, "cap": UNSUPPORTED, "reset": UNSUPPORTED}

    resources = [(c, d["name"], _role(pack, c, tier)) for c, d in pack["currencies"].items()]
    resources += [(i, d["name"], "아이템(설계도 등)") for i, d in pack.get("items", {}).items()]
    if base is not None:
        resources += [(c, d["name"], "기준에만 있는 재화") for c, d in base["currencies"].items() if c not in pack["currencies"]]
        resources += [(i, d["name"], "기준에만 있는 아이템") for i, d in base.get("items", {}).items()
                      if i not in pack.get("items", {})]
    for res, name, role in resources:
        snk = sinks(pack, res) if (res in pack["currencies"] or res in pack.get("items", {})) else ""
        snk_change = ""
        if base is not None:
            in_base = res in base["currencies"] or res in base.get("items", {})
            in_cur = res in pack["currencies"] or res in pack.get("items", {})
            if not in_base:
                snk_change = "신규 재화" if res in pack["currencies"] else "신규 아이템"
            elif not in_cur:
                snk_change = "재화 삭제" if res in base["currencies"] else "아이템 삭제"
            elif res in pack["currencies"]:
                diffs = []
                for i in sorted(set(pack["investments"]) | set(base["investments"])):
                    a = base["investments"].get(i, {}).get("cost", {}).get(res)
                    b = pack["investments"].get(i, {}).get("cost", {}).get(res)
                    if a != b and (a or b):
                        diffs.append(f"사용처 {i} {a if a is not None else '없음'}→{b if b is not None else '없음'}")
                snk_change = "; ".join(diffs)
        mine = [(sid, e) for (r, sid), e in cur_e.items() if r == res]
        for sid, e in mine:
            ch = []
            if base is not None:
                be = base_e.get((res, sid))
                if be is None:
                    ch.append("신규 수령" if e["type"] == "claim" else "신규 지급")
                else:
                    ch += _diff(be, e)
            rows.append(row(res, name, role, sid, e, "; ".join(x for x in ch + [snk_change] if x)))
        gone = [(sid, e) for (r, sid), e in base_e.items() if r == res and (res, sid) not in cur_e]
        for sid, be in gone:
            what = "수령 삭제" if be["type"] == "claim" else "지급 삭제"
            r = row(res, name, role, sid, None, "; ".join(x for x in (f"{what}(이전: {_summary(be)})", snk_change) if x))
            r.update({"source": "-", "kind": "-"})
            rows.append(r)
        if not mine and (res in pack["currencies"] or res in pack.get("items", {})):
            rows.append(row(res, name, role, "-", None, snk_change))
    return rows


def to_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([lab for _k, lab in COLUMNS])
    for r in rows:
        w.writerow([r[k] for k, _l in COLUMNS])
    return buf.getvalue()


def to_markdown(rows, title=None, note=None):
    esc = lambda x: str(x).replace("|", "\\|")
    out = []
    if title:
        out += [f"# {title}", ""]
    if note:
        out += [note, ""]
    out.append("| " + " | ".join(lab for _k, lab in COLUMNS) + " |")
    out.append("|" + "---|" * len(COLUMNS))
    for r in rows:
        out.append("| " + " | ".join(esc(r[k]) for k, _l in COLUMNS) + " |")
    return "\n".join(out) + "\n"
