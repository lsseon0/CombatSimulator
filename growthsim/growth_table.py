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
        return f"조건부 1회({rule['at_count']}번째 성공)"
    return "반복(순서별)" if "sequence" in rule else "반복"


def _rule_touches(rule, cur):
    gs = [rule.get("grant", {})] + rule.get("sequence", []) + [rule.get("then", {})]
    return any(cur in g for g in gs)


def policy_rows(pack, base=None):
    tier = _tiers(pack)
    rows = []

    def sinks(p, cur):
        return "; ".join(f"{i} {inv['cost'][cur]} ({inv['name']})" for i, inv in p["investments"].items()
                         if inv.get("cost", {}).get(cur))

    for cur in pack["currencies"]:
        snk = sinks(pack, cur)
        snk_change = ""
        if base is not None:
            if cur not in base["currencies"]:
                snk_change = "신규 재화"
            else:
                diffs = []
                for i, inv in pack["investments"].items():
                    a = base["investments"].get(i, {}).get("cost", {}).get(cur)
                    b = inv.get("cost", {}).get(cur)
                    if a != b and (a or b):
                        diffs.append(f"사용처 {i} {a if a is not None else '없음'}→{b if b is not None else '없음'}")
                snk_change = "; ".join(diffs)
        found = False
        for rid, r in pack["reward_rules"].items():
            if not _rule_touches(r, cur):
                continue
            found = True
            content = pack["contents"][r["content"]]
            cond = [f"{content['name']} 성공"]
            cond += [f"해금: {describe(c, pack)}" for c in content.get("unlock", [])]
            cond += [f"이후 조건: {describe(c, pack)}" for c in r.get("after", [])]
            change = ""
            if base is not None:
                br = base["reward_rules"].get(rid)
                if br is None or not _rule_touches(br, cur):
                    change = "신규 지급"
                elif _amount(br, cur) != _amount(r, cur):
                    change = f"수량 {_amount(br, cur)}→{_amount(r, cur)}"
                elif br.get("plans") != r.get("plans"):
                    change = f"보상안 {br.get('plans')}→{r.get('plans')}"
            rows.append({"currency": cur, "currency_name": pack["currencies"][cur]["name"],
                         "role": _role(pack, cur, tier), "source_id": rid, "source": content["name"],
                         "kind": _kind(r), "condition": "; ".join(cond), "amount": _amount(r, cur),
                         "plans": ",".join(r.get("plans", [])) or "전체", "sinks": snk,
                         "change": "; ".join(x for x in (change, snk_change) if x),
                         "binding": UNSUPPORTED, "cap": UNSUPPORTED, "reset": UNSUPPORTED})
        for cid, c in pack.get("claims", {}).items():
            if cur not in c.get("grant", {}):
                continue
            found = True
            change = ""
            if base is not None:
                bc = base.get("claims", {}).get(cid)
                if bc is None:
                    change = "신규 수령"
                elif bc.get("grant", {}).get(cur) != c["grant"][cur]:
                    change = f"수량 {bc.get('grant', {}).get(cur)}→{c['grant'][cur]}"
            rows.append({"currency": cur, "currency_name": pack["currencies"][cur]["name"],
                         "role": _role(pack, cur, tier), "source_id": cid, "source": c.get("name", cid),
                         "kind": "수령(계정 1회)", "condition": "; ".join(describe(x, pack) for x in c.get("requires", [])),
                         "amount": str(c["grant"][cur]), "plans": "전체", "sinks": snk,
                         "change": "; ".join(x for x in (change, snk_change) if x),
                         "binding": UNSUPPORTED, "cap": UNSUPPORTED, "reset": UNSUPPORTED})
        if base is not None:
            for rid, br in base["reward_rules"].items():
                if _rule_touches(br, cur) and (rid not in pack["reward_rules"] or not _rule_touches(pack["reward_rules"][rid], cur)):
                    found = True
                    rows.append({"currency": cur, "currency_name": pack["currencies"][cur]["name"],
                                 "role": _role(pack, cur, tier), "source_id": rid, "source": "-", "kind": "-",
                                 "condition": "-", "amount": "0", "plans": "-", "sinks": snk,
                                 "change": f"지급 삭제(기준 {_amount(br, cur)})", "binding": UNSUPPORTED,
                                 "cap": UNSUPPORTED, "reset": UNSUPPORTED})
        if not found:
            rows.append({"currency": cur, "currency_name": pack["currencies"][cur]["name"],
                         "role": _role(pack, cur, tier), "source_id": "-", "source": "지급처 없음", "kind": "-",
                         "condition": "-", "amount": "0", "plans": "-", "sinks": snk, "change": snk_change,
                         "binding": UNSUPPORTED, "cap": UNSUPPORTED, "reset": UNSUPPORTED})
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
