"""마영전 KR 원장: 공식 DB 판(rev)에서 규칙을 읽어 지급·분해·구매·상자·강화를 원자적으로 기록한다.

원칙
- 모든 거래는 원자적: 필요한 품목을 전부 확인한 뒤 한 번에 차감·지급한다. 일부만 지불하지 않는다.
- 비용·확률·한도는 DB의 OFFICIAL 행만 쓴다. 값이 없거나 미확인이면 Blocked(사유)로 멈추고 0·100%로 채우지 않는다.
- 같은 요청 키는 한 번만 실행한다(두 번째 요청은 처음 결과를 돌려주고 원장을 바꾸지 않는다).
- 기간 키는 Asia/Seoul 09:00 초기화: 일(매일), 주(목요일), 월(1일). 기간 한도 카운터는 기간 키마다 따로 센다.
- 소유 위치: 캐릭터(char:<id>) / ID 공유(id:<account>). ID 공유로 받은 품목은 같은 ID의 캐릭터가 쓸 수 있다.
"""
from __future__ import annotations

import copy
import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal

KST = timezone(timedelta(hours=9))
RESET_HOUR = 9


class Blocked(Exception):
    """규칙상 실행할 수 없음. reason은 사람이 읽는 문장, need는 부족 품목별 {item: 부족량}(합산하지 않음)."""

    def __init__(self, reason, need=None):
        super().__init__(reason)
        self.reason = reason
        self.need = need or {}


def period_key(ts: datetime, period: str) -> str:
    """09:00 KST 기준 기간 키. day=그날, week=그 주 목요일, month=그 달, lifetime=all."""
    t = ts.astimezone(KST) - timedelta(hours=RESET_HOUR)
    d = t.date()
    if period == "day":
        return d.isoformat()
    if period == "week":
        thu = d - timedelta(days=(d.weekday() - 3) % 7)
        return f"W{thu.isoformat()}"
    if period == "month":
        return f"M{d.year:04d}-{d.month:02d}"
    if period in (None, "lifetime"):
        return "all"
    raise ValueError(f"알 수 없는 기간: {period}")


@dataclass
class Entry:
    seq: int
    t_min: float
    tx_id: str
    attempt_id: str | None
    owner: str
    location: str
    item: str
    flow: str
    qty: int
    before: int
    after: int
    rule: str


@dataclass
class Ledger:
    conn: object
    rev: int
    start: datetime
    account: str = "A"
    seed: int | None = None
    entries: list = field(default_factory=list)
    hold: dict = field(default_factory=dict)            # (location, item_id) -> qty
    mail: dict = field(default_factory=dict)            # (location, item_id) -> qty
    counters: dict = field(default_factory=dict)        # (limit_key, owner, period_key) -> used
    requests: dict = field(default_factory=dict)        # request_id -> 결과
    gear: dict = field(default_factory=dict)            # gear_id -> {level, stage, fails}
    claims: dict = field(default_factory=dict)          # 47차: (수령 묶음, 주체, 기간 키) -> 규칙 ID
    progress: dict = field(default_factory=dict)        # 47차: (전투, 주체, 기간 키) -> 완료 횟수
    share: dict = field(default_factory=dict)           # 47차: 캐릭터 -> 장비 공유 그룹(없으면 캐릭터 자신)
    _tx: int = 0

    def __post_init__(self):
        self.rng = random.Random(self.seed)
        rows = self.conn.execute("SELECT item_id, name, id_shareable FROM master_items WHERE rev_id=?", (self.rev,))
        self.items = {r[0]: {"name": r[1], "id_shareable": bool(r[2])} for r in rows}
        self.by_name = {v["name"]: k for k, v in self.items.items()}

    # ------------------------------------------------------------ 기본
    def iid(self, name):
        if name not in self.by_name:
            raise Blocked(f"공식 품목 사전에 없는 품목: {name}")
        return self.by_name[name]

    def now(self, t_min):
        return self.start + timedelta(minutes=t_min)

    def qty(self, location, name):
        return self.hold.get((location, self.iid(name)), 0)

    def usable(self, char, name):
        """캐릭터가 쓸 수 있는 수량 = 캐릭터 보유 + 같은 ID 공유 보관."""
        return self.qty(f"char:{char}", name) + self.qty(f"id:{self.account}", name)

    def _post(self, t_min, tx, att, owner, loc, item_id, flow, q, rule):
        key = (loc, item_id)
        before = self.hold.get(key, 0)
        after = before + q
        if after < 0:
            raise AssertionError("원장 음수: 원자 거래 검사를 통과한 뒤에는 생길 수 없음")
        self.hold[key] = after
        self.entries.append(Entry(len(self.entries) + 1, t_min, tx, att, owner, loc, self.items[item_id]["name"],
                                  flow, q, before, after, rule))

    def _new_tx(self, kind):
        self._tx += 1
        return f"{kind}-{self._tx:04d}"

    def _snapshot(self):
        return (copy.deepcopy(self.hold), copy.deepcopy(self.mail), copy.deepcopy(self.counters),
                copy.deepcopy(self.claims), copy.deepcopy(self.progress), copy.deepcopy(self.gear),
                len(self.entries), self._tx, self.rng.getstate())

    def _restore(self, snap):
        (self.hold, self.mail, self.counters, self.claims, self.progress, self.gear, n, self._tx, st) = snap
        del self.entries[n:]
        self.rng.setstate(st)

    def _once(self, request_id, fn):
        """같은 요청 키는 한 번만. 47차: 거래 도중 막히면(한도·자격·보유 한도 처리 미확인 등) 그 거래가 바꾼
        재고·지출·수령·구매 한도·진행·강화 상태를 모두 되돌린다(부분 변경 없음)."""
        if request_id is not None and request_id in self.requests:
            return {**self.requests[request_id], "duplicate": True}
        snap = self._snapshot()
        try:
            out = fn()
        except BaseException:
            self._restore(snap)
            raise
        if request_id is not None:
            self.requests[request_id] = out
        return out

    # ------------------------------------------------------------ 47차 진행·수령 자격
    def owner_group(self, char):
        return self.share.get(char, char)

    def record_battle(self, t_min, char, subject, n=1, request_id=None):
        """전투 완료 n회를 기록한다(주간 레이드 미션 집계). 장비 공유 그룹이 같은 캐릭터는 횟수를 함께 센다."""
        def run():
            ts = self.now(t_min)
            own = self.owner_group(char)
            for per in ("day", "week", "lifetime"):
                k = (subject, own, period_key(ts, per))
                self.progress[k] = self.progress.get(k, 0) + n
            return {"subject": subject, "owner": own, "week": self.progress[(subject, own, period_key(ts, "week"))]}
        return self._once(request_id, run)

    def _prev_week(self, ts):
        return period_key(ts - timedelta(days=7), "week")

    def _claim_slot(self, t_min, char, rule_id, kind, subject, period):
        """이 수령이 들어갈 자리(수령 묶음, 주체, 기간 키). 자격이 없거나 이미 받았으면 Blocked."""
        ts = self.now(t_min)
        if kind == "weekly_raid_choice":
            m = re.match(r"^(.*?)\s*(\d+)회 완료$", subject or "")
            if not m:
                raise Blocked(f"{rule_id}: 완료 조건을 읽을 수 없음({subject})")
            battle, need = m.group(1).strip(), int(m.group(2))
            own = self.owner_group(char)
            weeks = [self._prev_week(ts), period_key(ts, "week")]     # 이전 주 완료분 → 초기화 뒤 선택, 이번 주 완료분
            have = {w: self.progress.get((battle, own, w), 0) for w in weeks}
            done = [w for w in weeks if have[w] >= need]
            if not done:
                raise Blocked(f"주간 레이드 보상 자격 없음: {battle} 이번 주 {have[weeks[1]]}/{need}회, "
                              f"지난 주 {have[weeks[0]]}/{need}회", {battle: need - max(have.values())})
            free = [w for w in done if ("weekly_raid_choice", own, w) not in self.claims]
            if not free:
                raise Blocked("주간 레이드 보상은 완료 주마다 7종 중 1종만 선택(이미 선택함)")
            return ("weekly_raid_choice", own, free[0])
        if period in ("season", "event") or kind in ("tower_floor", "hero_road_completion"):
            return (rule_id, char, "first")                         # 첫 보상: 캐릭터당 한 번
        if period in ("daily", "weekly", "monthly"):
            per = {"daily": "day", "weekly": "week", "monthly": "month"}[period]
            return (rule_id, self.owner_group(char), period_key(ts, per))
        return None

    # ------------------------------------------------------------ 한도
    def _hold_cap(self, item_id):
        name = self.items[item_id]["name"]
        r = self.conn.execute("SELECT qty, overflow, source_id FROM limit_rules WHERE rev_id=? AND kind='hold_cap' "
                              "AND subject=?", (self.rev, name)).fetchone()
        return r

    def grant(self, t_min, char, name, q, rule, location=None, request_id=None):
        """지급. 보유 한도가 있으면 한도까지 보유, 초과분은 overflow 규칙(mail)대로. 규칙 미확인이면 막는다."""
        def run():
            item_id = self.iid(name)
            loc = location or f"char:{char}"
            tx = self._new_tx("grant")
            cap = self._hold_cap(item_id)
            have = self.hold.get((loc, item_id), 0)
            keep, over = q, 0
            if cap and have + q > cap[0]:
                keep, over = max(0, cap[0] - have), have + q - max(cap[0], have)
                if cap[1] != "mail":
                    raise Blocked(f"{name} 보유 한도 {cap[0]} 초과분 처리 규칙 미확인({cap[2]})", {name: over})
            if keep:
                self._post(t_min, tx, None, char, loc, item_id, "grant", keep, rule)
            if over:
                self.mail[(loc, item_id)] = self.mail.get((loc, item_id), 0) + over
                self.entries.append(Entry(len(self.entries) + 1, t_min, tx, None, char, f"mail:{loc}", name,
                                          "grant_mail", over, 0, self.mail[(loc, item_id)], rule + " · 보유 한도 초과분 우편"))
            return {"tx": tx, "kept": keep, "mailed": over}
        return self._once(request_id, run)

    # ------------------------------------------------------------ 원자 지불
    def _pay(self, t_min, tx, att, char, costs, rule):
        """costs: [(name, qty)]. 캐릭터 → ID 공유 순으로 쓴다. 하나라도 모자라면 아무것도 빼지 않는다."""
        need = {}
        for name, q in costs:
            have = self.usable(char, name)
            if have < q:
                need[name] = q - have
        if need:
            raise Blocked("비용 부족: " + ", ".join(f"{k} {v}" for k, v in need.items()), need)
        for name, q in costs:
            item_id = self.iid(name)
            left = q
            for loc in (f"char:{char}", f"id:{self.account}"):
                take = min(left, self.hold.get((loc, item_id), 0))
                if take:
                    self._post(t_min, tx, att, char, loc, item_id, "spend", -take, rule)
                    left -= take

    # ------------------------------------------------------------ 분해·구매·상자
    def dismantle(self, t_min, char, name, n, request_id=None):
        def run():
            r = self.conn.execute(
                "SELECT c.output_item_id, c.output_qty, c.source_id, c.doc_row, c.fee_item_id, c.fee_qty FROM conversions c "
                "WHERE c.rev_id=? AND c.input_item_id=? AND c.kind IN ('dismantle_to_seal','dismantle') "
                "AND c.status='OFFICIAL'", (self.rev, self.iid(name))).fetchall()
            if len(r) != 1:
                raise Blocked(f"{name} 분해 규칙이 {len(r)}건(1건이어야 함)")
            out_id, out_q, src, row, fee_id, fee_q = r[0]
            tx = self._new_tx("dismantle")
            costs = [(name, n)] + ([(self.items[fee_id]["name"], fee_q * n)] if fee_id else [])
            self._pay(t_min, tx, None, char, costs, f"분해 {src} 행{row}")
            g = self.grant(t_min, char, self.items[out_id]["name"], out_q * n, f"분해 {src} 행{row}")
            return {"tx": tx, "got": out_q * n, **g}
        return self._once(request_id, run)

    def buy(self, t_min, char, shop_line_id, n=1, request_id=None, scenario_cap=None):
        """상점 구매 n회. 공식 한도(기간·주체)를 기간 키로 센다. 공식 한도 문구가 없으면 scenario_cap(실험 가정)만 적용."""
        def run():
            r = self.conn.execute(
                "SELECT item_id, qty_per_purchase, price_item_id, price, limit_qty, limit_period, limit_owner, limit_kind, "
                "result_share, source_id, shop FROM master_seals_shops WHERE rev_id=? AND shop_line_id=? AND status='OFFICIAL'",
                (self.rev, shop_line_id)).fetchone()
            if not r:
                raise Blocked(f"현행 상점 행 없음: {shop_line_id}")
            item_id, per, price_id, price, lq, lp, lo, lk, share, src, shop = r
            if price is None:
                raise Blocked(f"{shop} 가격 미확인")
            ts = self.now(t_min)
            if lk == "LIMITED":
                owner = self.account if lo == "account" else char
                ck = (shop_line_id, owner, period_key(ts, lp or "lifetime"))
                if self.counters.get(ck, 0) + n > lq:
                    raise Blocked(f"구매 한도 초과: {shop} {self.items[item_id]['name']} {lq}회/{lp or '기간 없음'}",
                                  {"구매 가능 횟수": self.counters.get(ck, 0) + n - lq})
            elif lk in ("UNSTATED", "UNPARSED") and scenario_cap is not None:
                ck = (shop_line_id, char, "scenario")
                if self.counters.get(ck, 0) + n > scenario_cap:
                    raise Blocked(f"실험 가정 한도 {scenario_cap}회 초과")
            else:
                ck = None
            tx = self._new_tx("buy")
            self._pay(t_min, tx, None, char, [(self.items[price_id]["name"], price * n)], f"구매 {src} {shop}")
            loc = f"id:{self.account}" if share and "ID" in share else f"char:{char}"
            self.grant(t_min, char, self.items[item_id]["name"], per * n, f"구매 {src} {shop}", location=loc)
            if ck:
                self.counters[ck] = self.counters.get(ck, 0) + n
            return {"tx": tx, "location": loc, "limit_kind": lk}
        return self._once(request_id, run)

    def claim_rule(self, t_min, char, rule_id, times=1, request_id=None):
        """고정 묶음 보상(fixed_bundle)만 지급. 무작위·목록형은 확률 미공개이므로 Blocked."""
        def run():
            mode = self.conn.execute("SELECT draw_mode, source_id, kind, subject, period FROM reward_rules "
                                     "WHERE rev_id=? AND rule_id=?", (self.rev, rule_id)).fetchone()
            if not mode:
                raise Blocked(f"보상 규칙 없음: {rule_id}")
            if mode[2] in ("box_contents", "box_open"):
                raise Blocked(f"{rule_id}: 상자 내용물은 상자를 보유하고 열 때만 받는다(open_box)")
            if mode[0] != "fixed_bundle":
                raise Blocked(f"{rule_id}: 지급 방식 {mode[0]} — 품목별 수량·확률 미공개라 지급할 수 없음")
            slot = self._claim_slot(t_min, char, rule_id, mode[2], mode[3], mode[4])
            if slot is not None and slot in self.claims:
                raise Blocked(f"{rule_id}: 이미 받은 보상({slot[2]})")
            if slot is not None and times != 1:
                raise Blocked(f"{rule_id}: 한 번에 한 번만 받는 보상")
            lines = self.conn.execute("SELECT item_id, qty, status FROM reward_lines WHERE rev_id=? AND rule_id=? "
                                      "ORDER BY line_no", (self.rev, rule_id)).fetchall()
            if any(q is None for _, q, _ in lines):
                raise Blocked(f"{rule_id}: 수량 미확인 줄 포함")
            out = []
            for item_id, q, _ in lines:
                name = self.items[item_id]["name"]
                loc = f"id:{self.account}" if self.items[item_id]["id_shareable"] else None
                self.grant(t_min, char, name, q * times, f"보상 {mode[1]} {rule_id}", location=loc)
                out.append((name, q * times))
            if slot is not None:
                self.claims[slot] = rule_id
            return {"granted": out, "slot": list(slot) if slot else None}
        return self._once(request_id, run)

    def open_box(self, t_min, char, box_name, contents, n=1, request_id=None, rule="상자 개봉"):
        """구성이 확정된 상자(contents=[(name, qty)])를 n개 연다. contents는 획득 시점 판의 구성(호출자가 판 고정)."""
        def run():
            tx = self._new_tx("open")
            self._pay(t_min, tx, None, char, [(box_name, n)], rule)
            for name, q in contents:
                self.grant(t_min, char, name, q * n, rule)
            return {"tx": tx, "opened": n}
        return self._once(request_id, run)

    # ------------------------------------------------------------ 강화
    def add_gear(self, gear_id, level, stage=0):
        self.gear[gear_id] = {"level": level, "stage": stage, "fails": 0}

    def enhance_plan(self, level, stage_from):
        aid = f"acc:{level}:{stage_from}"
        costs = self.conn.execute(
            "SELECT i.name, l.qty, l.status FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id "
            "WHERE l.rev_id=? AND l.action_id=? ORDER BY l.doc_col", (self.rev, aid)).fetchall()
        if not costs or any(st != "OFFICIAL" or q is None for _, q, st in costs):
            raise Blocked(f"{level}레벨 +{stage_from}→+{stage_from + 1} 비용 미확인")
        rate = self.conn.execute(
            "SELECT success_rate_pct FROM master_enhance_curves WHERE rev_id=? AND family='accessory' AND band=? "
            "AND stage_from=? AND status='OFFICIAL'", (self.rev, f"{level}레벨", stage_from)).fetchall()
        if len(rate) != 1 or rate[0][0] is None:
            raise Blocked(f"{level}레벨 +{stage_from + 1} 성공 확률 미확인({len(rate)}건)")
        return aid, [(n, q) for n, q, _ in costs], Decimal(rate[0][0])

    def fail_bonus(self, stage_to, fails):
        """연속 실패 fails회 뒤 다음 시도의 성공 확률 가산(%)과 확정 여부. 표에 '-'면 0이 아니라 '보너스 없음'."""
        if fails <= 0:
            return Decimal(0), False
        r = self.conn.execute(
            "SELECT bonus_pct, guaranteed, status FROM bonus_curves WHERE rev_id=? AND family='accessory' "
            "AND ? BETWEEN stage_to_min AND stage_to_max AND consecutive_fails=?", (self.rev, stage_to, fails)).fetchone()
        if r is None:
            # 표가 다루는 최대 실패 횟수를 넘으면 마지막 행 유지 여부가 공지에 없으므로 미확인
            raise Blocked(f"+{stage_to} 연속 실패 {fails}회 보너스 행 없음(공지 범위 밖)")
        if r[2] == "EXPLICIT_NONE":
            return Decimal(0), False
        return Decimal(r[0]), bool(r[1])

    def enhance(self, t_min, char, gear_id, request_id=None, outcome=None, attempt_id=None):
        """액세서리 강화 1회. outcome='success'|'fail'이면 그 결과로(시나리오 고정), None이면 seed 난수."""
        def run():
            g = self.gear[gear_id]
            aid, costs, rate = self.enhance_plan(g["level"], g["stage"])
            bonus, sure = self.fail_bonus(g["stage"] + 1, g["fails"])
            p = Decimal(100) if sure else min(Decimal(100), rate + bonus)
            tx = self._new_tx("enhance")
            att = attempt_id or tx
            self._pay(t_min, tx, att, char, costs, f"강화 {aid}")
            if outcome is None:
                ok = Decimal(str(self.rng.random() * 100)) < p
            else:
                ok = outcome == "success"
            before = g["stage"]
            if ok:
                g["stage"] += 1
                g["fails"] = 0
            else:
                g["fails"] += 1          # 실패: 단계 유지(G70), 확인된 비용만 소모
            return {"tx": tx, "action": aid, "p_pct": str(p), "ok": ok, "stage_before": before, "stage": g["stage"],
                    "fails": g["fails"]}
        return self._once(request_id, run)

    # ------------------------------------------------------------ 요약
    def balances(self, char):
        out = {}
        for (loc, item_id), q in self.hold.items():
            if q and loc in (f"char:{char}", f"id:{self.account}"):
                out[self.items[item_id]["name"]] = out.get(self.items[item_id]["name"], 0) + q
        return out

    def check_identity(self):
        """독립 항등식: 위치·품목별 원장 합 = 현재 보유."""
        s = {}
        for e in self.entries:
            if e.location.startswith("mail:"):
                continue
            s[(e.location, e.item)] = s.get((e.location, e.item), 0) + e.qty
        for (loc, item_id), q in self.hold.items():
            if s.get((loc, self.items[item_id]["name"]), 0) != q:
                return False
        return True
