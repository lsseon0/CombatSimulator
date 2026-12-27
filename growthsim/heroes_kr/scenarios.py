"""시나리오 실행기: 시간순 사건(JSON) → Ledger. FIXTURE(검산용 고정 입력)와 SCENARIO(실험 가정)를 구분해 기록한다.

사건 op
- grant: 시작 보유·가정 지급 {char, item, qty, rule}
- dismantle: {char, item, qty}
- buy / buy_upto: {char, shop, item, n} — buy_upto는 화폐가 허락하는 만큼 최대 n회(1회씩, 원자)
- claim: {char, rule_id, times}
- open_box: {char, box, contents:[[item, qty]], n}
- enhance: {char, gear, outcome?} — 비용·확률은 DB 공식값
"""
import json
from datetime import datetime
from pathlib import Path

from growthsim.heroes_kr.ledger import KST, Blocked, Ledger

FIXTURES = Path(__file__).resolve().parents[2] / "data" / "heroes_kr" / "scenarios"


def shop_line(conn, rev, shop, item):
    rows = conn.execute("SELECT s.shop_line_id FROM master_seals_shops s JOIN master_items i "
                        "ON i.rev_id=s.rev_id AND i.item_id=s.item_id WHERE s.rev_id=? AND s.shop=? AND i.name=? "
                        "AND s.status='OFFICIAL'", (rev, shop, item)).fetchall()
    if len(rows) != 1:
        raise Blocked(f"상점 행 {len(rows)}건: {shop} · {item}")
    return rows[0][0]


def run(conn, rev, spec, seed=None):
    start = datetime.fromisoformat(spec.get("start", "2026-12-21T10:00:00")).replace(tzinfo=KST)
    L = Ledger(conn, rev, start, account=spec.get("account", "A"), seed=seed)
    for g in spec.get("gear", []):
        L.add_gear(g["id"], g["level"], g.get("stage", 0))
    log = []
    for ev in sorted(spec["events"], key=lambda e: (e["t"], spec["events"].index(e))):
        op, t, ch = ev["op"], ev["t"], ev.get("char", "c1")
        try:
            if op == "grant":
                r = L.grant(t, ch, ev["item"], ev["qty"], ev.get("rule", spec["kind"]),
                            location=ev.get("location"))
            elif op == "dismantle":
                q = L.usable(ch, ev["item"]) if ev["qty"] == "all" else ev["qty"]
                r = L.dismantle(t, ch, ev["item"], q)
            elif op in ("buy", "buy_upto"):
                sl = shop_line(conn, rev, ev["shop"], ev["item"])
                done, short = 0, None
                for _ in range(ev["n"]):
                    try:
                        L.buy(t, ch, sl, 1, scenario_cap=ev.get("scenario_cap"))
                        done += 1
                    except Blocked as b:
                        if op == "buy":
                            raise
                        short = b.need
                        break
                r = {"bought": done, "short_for_next": short}
            elif op == "claim":
                r = L.claim_rule(t, ch, ev["rule_id"], ev.get("times", 1))
            elif op == "open_box":
                r = L.open_box(t, ch, ev["box"], [tuple(x) for x in ev["contents"]], ev.get("n", 1))
            elif op == "enhance":
                r = L.enhance(t, ch, ev["gear"], outcome=ev.get("outcome"), request_id=ev.get("request_id"))
            else:
                raise ValueError(op)
            log.append({"t": t, "op": op, "ok": True, **{k: v for k, v in r.items() if k != "granted"}})
        except Blocked as b:
            log.append({"t": t, "op": op, "ok": False, "reason": b.reason, "need": b.need})
    return {"ledger": L, "log": log}


def load_fixtures():
    return json.loads((FIXTURES / "fixtures.json").read_text(encoding="utf-8"))


def expand(fx, name):
    """base·replace·add로 정의한 변형을 완전한 사건 목록으로 편다(변경 1개 = 실험 복사본 1개)."""
    s = fx[name]
    if "base" not in s:
        return json.loads(json.dumps(s))
    b = expand(fx, s["base"])
    b["kind"] = s["kind"]
    for ev in b["events"]:
        if ev["op"] == "grant" and ev["t"] == 0 and ev["item"] in s.get("replace", {}):
            ev["qty"] = s["replace"][ev["item"]]
    b["events"] += s.get("add", [])
    b["changed_from"] = s["base"]
    return b
