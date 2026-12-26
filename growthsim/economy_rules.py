"""51·52차 성장 경제 규칙: 실제 시각 달력 · 귀속/일반 지갑 · 입장 능력치 · 대체 지급(룬·쿠폰) · 투자 순서 · 출정 횟수와 허가증.

모두 팩에 정의가 있을 때만 켜진다. 정의가 없는 팩(이전 차수 원본)은 예전과 같은 순서로 같은 값을 계산한다.
품목·콘텐츠 키나 게임 수치는 여기에 두지 않는다(전부 팩에서 읽는다).
"""
from __future__ import annotations

import math
from collections import Counter
from datetime import date, timedelta

from .pack import check_all, unmet

DAY = 1440
CLAIM_AT = ("battle", "login")             # 기간이 바뀐 뒤 받는 때: 첫 전투를 마친 뒤 / 접속하자마자
INVEST_RULES = ("order", "by_stage", "entry_first")
CLOCK_KEYS = {"on", "start_date", "start_minute", "reset_minute", "week_day", "claim_at"}
WALLET_KEYS = {"on", "free", "bound"}
RUN_KEYS = {"count", "period", "permit", "basis"}
RUN_PERIODS = ("day", "week")
RUN_SRC = "run:"                           # 원장에서 허가증을 낸 입장의 출처 = run:<콘텐츠 키>


class Clock:
    """접속 번호·접속 안에서 지난 분 → 실제 시각(시작 날짜 0시부터 센 분)과 하루·주·월 기간 번호.
    하루는 reset_minute(예: 09시)에, 주는 week_day(월=0)의 그 시각에, 월은 1일의 그 시각에 바뀐다."""

    def __init__(self, d):
        self.start = date.fromisoformat(d["start_date"])
        self.at = int(d.get("start_minute", 0))
        self.reset = int(d.get("reset_minute", 0))
        self.week_day = int(d.get("week_day", 0))
        self.claim_at = d.get("claim_at", "battle")

    def wall(self, session, used):
        return (max(1, session) - 1) * DAY + self.at + used

    def day(self, wall):
        return math.floor((wall - self.reset + 1e-9) / DAY)

    def number(self, kind, wall):
        d = self.day(wall)
        if kind == "day":
            return d
        if kind == "week":
            return (d + (self.start.weekday() - self.week_day) % 7) // 7
        if kind == "month":
            g = self.start + timedelta(days=d)
            return g.year * 12 + g.month - 1
        return 0

    def opened(self, kind, wall):
        """이 시각이 속한 기간이 시작된 시각(권리가 생긴 시각)."""
        d, n = self.day(wall), self.number(kind, wall)
        while self.number(kind, (d - 1) * DAY + self.reset) == n and kind in ("day", "week", "month"):
            d -= 1
        return d * DAY + self.reset

    def date(self, wall):
        return self.start + timedelta(days=math.floor(wall / DAY))

    def text(self, wall):
        g = self.start + timedelta(days=math.floor(wall / DAY))
        m = wall % DAY
        return f"{g.isoformat()}({'월화수목금토일'[g.weekday()]}) {int(m // 60):02d}:{int(m % 60):02d}"


def clock_of(pack):
    c = (pack.get("calendar") or {}).get("clock")
    return Clock(c) if c and c.get("on", True) is not False else None


def in_term(term, day):
    """날짜(YYYY-MM-DD)가 [첫날, 끝난 날) 안인가. 빈 쪽은 제한이 없고, 끝난 날부터는 밖이다."""
    a, b = term or (None, None)
    return (not a or day >= a) and (not b or day < b)


def term_ok(w):
    """유효 기간 [첫날, 끝난 날]의 모양이 맞는가(한쪽은 비울 수 있고, 첫날이 끝난 날보다 앞이어야 한다)."""
    try:
        return isinstance(w, list) and len(w) == 2 and any(w) and all(x is None or date.fromisoformat(str(x)).isoformat() == x for x in w) and not (w[0] and w[1] and w[0] >= w[1])
    except ValueError:
        return False


def expected_attempts(chance):
    """성공할 때까지 드는 기대 시도 횟수(연속 실패 표 포함). 확률이 없으면 1."""
    if not chance:
        return 1.0
    rate, after = float(chance.get("rate", 1)), list(chance.get("after_fail") or [])
    out, left = 0.0, 1.0
    for p in [rate] + after:
        out += left
        left *= 1 - p
    return out + (left / (after[-1] if after else rate) if left > 0 else 0)


AID_SHORT = ("base", "lower", "wait")         # 53차 선택 재료가 없을 때: 그냥 시도 · 낮은 순위 재료 · 구할 때까지 대기


def in_tries(pack):
    """켠 강화 방식(룬·쿠폰·보조재)이 시도에 넣는 품목 {품목: {투자: 수량}}. 원래 비용에 있는 몫은 뺀다. 성장 비용 표에는 없지만 쓰는 곳이다."""
    pol, out = pack["policies"], {}
    for a in (pol.get("alt_plans") or {}).get(pol.get("alt_plan")) or []:
        base = pack["investments"][a["investment"]].get("cost") or {}
        for cur, n in a["cost"].items():
            if n > base.get(cur, 0):
                out.setdefault(cur, {})[a["investment"]] = n - base.get(cur, 0)
    return out


class EconomyRules:
    """GrowthSim이 섞어 쓰는 규칙. 켜지지 않은 규칙은 예전 식을 그대로 돌려준다."""

    def _init_rules(self):
        p, pol = self.pack, self.pack["policies"]
        self.clock = clock_of(p)
        w = p.get("wallets")
        self.wallet = w if w and w.get("on", True) is not False else None
        self.bound = Counter()                 # 캐릭터 -> 귀속 재화 보유량(합계는 self.bal[귀속 재화])
        if self.wallet and self.bal[self.wallet["bound"]]:
            self.bound[self.active] = self.bal[self.wallet["bound"]]
        gate = pol.get("entry_gate", True) is not False
        self.gates = {}                        # 콘텐츠 -> [(능력치, 최소)] 판정에 쓰는 줄만(자료 미확인 줄은 표시만)
        for cid, c in self.contents.items():
            rows = [(e["stat"], e["min"]) for e in c.get("entry") or [] if e.get("use", True)]
            if rows and gate:
                self.gates[cid] = rows
        self.gate_log = {}                     # 콘텐츠 -> {"blocked": 처음 막힌 분, "short": {능력치: 부족}, "open": 처음 열린 분}
        self.invest_rule = self.settings.get("invest_rule") or pol.get("invest_rule") or "order"
        self.stage_group = set(pol.get("stage_group") or [])
        plan = self.settings.get("alt_plan") or pol.get("alt_plan")
        self.alts = {}
        for a in (pol.get("alt_plans") or {}).get(plan) or []:
            self.alts.setdefault(a["investment"], []).append(a)
        self.aid_waits = set()                 # 선택 재료를 기다린 시도(투자, 결제 번호)
        self.alt_n = Counter()                 # (투자, 대체 지급) -> 쓴 횟수
        self.delayed = {}                      # 변환 -> [처음 밀린 분, 밀린 횟수, 앞세운 변환]
        self.free_short = {}                   # 거래소 전용 변환 -> [처음 막힌 분, 막힌 횟수](귀속분까지 합치면 충분했던 경우)
        self.buffs = {}                        # (캐릭터, 효과 이름) -> (끝나는 분, 효과). 같은 이름은 갱신만 한다
        self.equip_rule = self.settings.get("equip_rule") or pol.get("equip_rule") or "power"
        self.gate_only = set(pol.get("gate_only") or [])
        self.gear_path = pol.get("gear_path") is True
        self.try_new = pol.get("try_new") is True
        self.quest_first = pol.get("quest_first") is True
        self.claim_pages = pol.get("claim_pages") or []
        self.claim_page = {cid: n for n, pg in enumerate(self.claim_pages) for cid in pg["claims"]}
        self.convert_in_order = pol.get("convert_rule") == "order"
        self.runs = {cid: c["runs"] for cid, c in self.contents.items() if c.get("runs")}      # 52차 출정 횟수 제한
        self.run_n = Counter()                 # (콘텐츠, 기간 번호) -> 이 기간에 성공한 횟수
        self.permit_n = Counter()              # 콘텐츠 -> 허가증을 내고 성공한 횟수
        self._prio_memo = None
        if not self.clock:                     # 달력을 끈 실행: 월 단위 수령은 셀 수 없어 받지 않는다
            self.claims = {k: c for k, c in self.claims.items() if c.get("period") != "month"}

    # ------------------------------------------------------------ 실제 시각
    def wall_now(self):
        return self.clock.wall(self.session, self.session_used)

    def _until(self):
        return self.wall_now() if self.clock else self.play

    # ------------------------------------------------------------ 기간마다 하나 고르기 · 기간 효과
    def _pick_key(self, cid):
        c = self.claims[cid]
        return ("pick", c["pick"], self.scope_key(c.get("scope", "account")), c["period"], self.period(c["period"]))

    def _add_buff(self, cid, b):
        """기간 효과(버프). 같은 이름이면 끝나는 시각만 새로 잡고 값은 더하지 않는다."""
        self.buffs[(self.active, b.get("id") or cid)] = (self._until() + b["minutes"], b)

    def _buff_sum(self, a, stat, lines=None):
        if not self.buffs:
            return 0
        now = self._until()
        return sum(b["value"] for (who, _k), (end, b) in self.buffs.items()
                   if who == a and end > now + 1e-9 and b["stat"] == stat and (lines is None or b["line"] in lines))

    # ------------------------------------------------------------ 지갑
    def have(self, cur, free_only=False):
        """지금 조작 캐릭터가 쓸 수 있는 양. 일반 재화는 자기 귀속분까지 합친다(일반 전용 결제는 일반만)."""
        w = self.wallet
        if w:
            if cur == w["free"] and not free_only:
                return self.bal[cur] + self.bound[self.active]
            if cur == w["bound"]:
                return self.bound[self.active]
        return self.bal[cur]

    def _pay(self, src, cur, n, free_only=False):
        """결제 한 줄. 귀속분을 먼저 쓰고 모자란 만큼만 일반에서 뺀다(원장에는 지갑마다 한 줄)."""
        t, s = self.now()
        w = self.wallet
        parts = [(cur, n)]
        if w and cur == w["free"] and not free_only:
            b = min(self.bound[self.active], n)
            parts = [(w["bound"], b), (cur, n - b)]
        for c, q in parts:
            if q <= 0:
                continue
            self.bal[c] -= q
            if w and c == w["bound"]:
                self.bound[self.active] -= q
            self.ledger_out.append((t, s, src, c, q))
            self._lmark(1)

    def _split(self, grant, pct):
        """지급 묶음의 일반 재화를 귀속 비율(%)로 나눈다. 귀속분은 내림(가정: 원문에 반올림 규칙이 없다)."""
        w = self.wallet
        if not w or not pct or not grant.get(w["free"]):
            return grant
        g = dict(grant)
        q = g[w["free"]]
        b = int(q * pct // 100)
        g[w["free"]] = q - b
        g[w["bound"]] = g.get(w["bound"], 0) + b
        return g

    def _fold(self, grant):
        """선택 정책의 미리보기: 귀속분도 일반 결제의 부족을 메운다."""
        w = self.wallet
        if w and grant.get(w["bound"]):
            grant[w["free"]] += grant[w["bound"]]
        return grant

    # ------------------------------------------------------------ 지급 한도 묶음(여러 전투가 함께 쓰는 하루 상한)
    def _cap_key(self, lim):
        cap = lim.get("cap")
        if not cap:
            return None
        return ("cap", self.scope_key(cap.get("scope", "account")), cap["group"], cap["period"], self.period(cap["period"]))

    def _cap_full(self, r):
        lim = r.get("limit") or {}
        k = self._cap_key(lim)
        return k is not None and self.limit_n[k] + self._cap_use(lim, r.get("grant", {})) > lim["cap"]["count"]

    @staticmethod
    def _cap_use(lim, grant):
        """묶음 한도를 얼마나 쓰는가: 지급 수량(하루 인장 15개) 또는 완수 1회(unit=clear, 하루 코어 부스트 10회)."""
        return 1 if lim["cap"].get("unit") == "clear" else sum(grant.values())

    # ------------------------------------------------------------ 출정 횟수와 허가증(52차)
    def run_left(self, cid):
        """이번 기간에 허가증 없이 더 들어갈 수 있는가(횟수 제한이 없는 전투는 늘 참)."""
        d = self.runs.get(cid)
        return d is None or self.run_n[(cid, self.period(d["period"]))] < d["count"]

    def permit_ok(self, cid):
        """횟수를 다 쓴 전투에 허가증으로 들어갈 수 있는가."""
        d = self.runs.get(cid)
        return bool(d and d.get("permit")) and self.have(d["permit"]) >= 1

    def _use_run(self, cid):
        """성공 한 번을 센다(공식 문구가 「전투 성공 제한」이다). 횟수를 넘긴 성공은 허가증 1개를 낸다."""
        d = self.runs.get(cid)
        if d is None:
            return
        if not self.run_left(cid):
            self._pay(RUN_SRC + cid, d["permit"], 1)
            self.permit_n[cid] += 1
        self.run_n[(cid, self.period(d["period"]))] += 1

    def quest_left(self, cid):
        """이 전투의 「n회 완수」 임무를 끝내려면 더 이겨야 하는 횟수."""
        return max((r["at_count"] - self.count_after[rid] for rid, r in self.rules_by_content[cid]
                    if r["when"] == "success_count_after" and rid not in self.rule_once and check_all(r.get("after", []), self)), default=0)

    def _quest_pick(self, open_):
        """선택 정책 quest_first: 완수 횟수 임무가 가장 많이 남은 전투부터. 공짜 출정을 먼저 쓰고 허가증은 그다음에 쓴다."""
        left = [(self.run_left(c), self.quest_left(c), c) for c in open_]
        left = [x for x in left if x[1] > 0]
        for free in (True, False):
            pick = max((x for x in left if x[0] is free), key=lambda x: x[1], default=None)
            if pick:
                return pick[2]
        return None

    def _page_open(self, cid):
        """수령 페이지(claim_pages): 앞 페이지의 조건을 모두 채워야 다음 페이지의 보상을 받는다. 페이지에 없는 수령은 그대로."""
        n = self.claim_page.get(cid)
        return n is None or all(check_all(pg["done"], self) for pg in self.claim_pages[:n])

    def _demand_in_order(self):
        """convert_rule=order: 고르는 상자를 투자 순서대로 쓴다. 앞 성장이 쓸 만큼은 이미 쓴 것으로 치고, 지금 바꿀 수 있는 부족이 있는
        첫 성장의 수요만 돌려준다(끄면 이전 판처럼 기다리는 모든 성장의 부족을 한꺼번에 본다)."""
        used, order = Counter(), {i: n for n, i in enumerate(self._prio())}
        for iid in sorted((i for i in self.pending() if i in order), key=order.get):
            if not self.prereq_met(iid):
                continue
            need = Counter()
            for cur, n in self._want_cost(iid).items():
                d = n - max(0, self.have(cur) - used[cur])
                used[cur] += n
                if d > 0:
                    need[cur] = d
            if need:
                need = Counter(self._expand_need(need))
                if any(need[cur] > 0 for k, c in self.convs.items() if (c.get("trigger") or "need") == "need" and self._conv_ok(k, c)
                       for cur in list(c.get("outputs") or {}) + [x for o in c.get("draws") or [] for x in o.get("grant", {})]):
                    return need
        return Counter()

    # ------------------------------------------------------------ 입장 능력치
    def stat_now(self, st):
        return self.stat_of(self.active, st) if hasattr(self, "stat_of") else self.stat(st)

    def entry_short(self, cid, now=None):
        """모자란 능력치 {능력치: 부족량}. 매번 지금 장착 상태로 다시 센다(장비를 바꾸거나 효과가 빠지면 다시 막힌다).
        now = 같은 순간에 여러 전투를 볼 때 이미 센 능력치."""
        out = {}
        for st, need in self.gates.get(cid, ()):
            if now is None:
                v = self.stat_now(st)
            else:
                v = now[st] if st in now else now.setdefault(st, self.stat_now(st))
            if v < need:
                out[st] = need - v
        return out

    def _note_entry(self):
        now = {}
        for cid in self.gates:
            if cid not in self.unlocked:
                continue
            short = self.entry_short(cid, now)
            g = self.gate_log.setdefault(cid, {"blocked": None, "short": None, "open": None})
            if short and g["blocked"] is None and g["open"] is None:
                g["blocked"], g["short"] = self.play, short
                self._mark("gate", cid, dict(short))
            elif not short and g["open"] is None:
                g["open"] = self.play
                self._mark("enter", cid, {st: self.stat_now(st) for st, _n in self.gates[cid]})

    def _entry_gap(self):
        """해금은 됐지만 능력치가 모자란 콘텐츠 가운데 부족량이 가장 작은 것: (콘텐츠, {능력치: 부족}).
        지금 입은 장비를 행동 목표 단계까지 키워도 닿지 않는 전투는 목표로 삼지 않는다(그 부족은 다음 장비가 메운다)."""
        best, room = None, None
        for cid in self.gates:
            if cid in self.unlocked:
                short = self.entry_short(cid)
                if not short:
                    continue
                if room is None:
                    room = Counter()
                    for i in self.priority:
                        if i not in self.done and i not in self.stops:
                            for e in self.invs[i].get("effects", []):
                                if e.get("stat") and self._worn(e):
                                    room[e["stat"]] += e["value"]
                if any(room[st] < n for st, n in short.items()):
                    continue
                if best is None or sum(short.values()) < sum(best[1].values()):
                    best = (cid, short)
        return best

    def _gear_path(self, gear):
        """아직 없는 장비를 수령으로 얻는 길: 그 장비를 주는 수령 가운데 하나의 채우지 못한 조건들(없으면 None).
        이 규칙을 켜면 「다음 장비를 받으려고 레벨을 올리는 것」이 활동 선택의 이유가 된다(끄면 장비 조건은 기다리기만 한다)."""
        for cid, c in self.claims.items():
            if gear in (c.get("gear") or ()) and self.claim_open(cid):
                return unmet(c.get("requires", []), self)
        return None

    def _on_sale(self, c):
        """교환·구매가 파는 기간 안인가. 날짜는 실제 시각 달력을 켠 실행에서만 안다(끄면 기간을 보지 않는다)."""
        w = c.get("valid")
        if not w or not self.clock:
            return True
        return in_term(w, self.clock.date(self.wall_now()).isoformat())

    def _claim_term(self, c, ahead=False):
        """수령이 주어지는 기간 안인가(52차: 날짜가 정해진 규칙 변경). 하루가 바뀌는 시각(09시 등)까지는 앞 날짜로 본다.
        ahead = 다음 기간(하루·주·월)의 첫날에 받을 수 있는가(지난주 실적으로 이번 주에 받는 보상의 미리보기)."""
        w = c.get("valid")
        if not w or not self.clock:
            return True
        d, per = self.clock.day(self.wall_now()), c.get("period")
        if ahead and per in ("day", "week", "month"):
            now = self.clock.number(per, d * DAY + self.clock.reset)
            while self.clock.number(per, d * DAY + self.clock.reset) == now:
                d += 1
        return in_term(w, (self.clock.start + timedelta(days=d)).isoformat())

    # ------------------------------------------------------------ 투자 순서
    def _prio(self):
        """지금의 투자 순서. 순서 규칙(invest_rule)과 「입장이 막혔을 때만 하는 성장」(gate_only)을 반영한다."""
        if self.invest_rule == "order" and not self.gate_only and not self.claim_pages:
            return self.priority
        if self._prio_memo is None:
            out = {"order": lambda: self.priority, "by_stage": self._by_stage, "entry_first": self._by_entry}[self.invest_rule]()
            if self.gate_only:
                # 곧 갈아입을 장비는 막힌 전투를 여는 만큼만 키운다
                gap = {st for st in (self._entry_gap() or (None, {}))[1]}
                out = [i for i in out if self.invs[i].get("growth_system") not in self.gate_only
                       or any(e.get("stat") in gap and self._worn(e) for e in self.invs[i].get("effects", []))]
            if self.claim_pages:
                out = self._by_page(out)
            self._prio_memo = out
        return self._prio_memo

    def _by_page(self, ids):
        """아직 끝내지 못한 첫 페이지가 요구하는 성장을 앞에 둔다(그 페이지를 끝내야 다음 보상이 열린다)."""
        page = next((pg for pg in self.claim_pages if not check_all(pg["done"], self)), None)
        want = {}
        for c in (page or {}).get("done", []):
            if c["type"] == "invested" and c["investment"] not in self.done:
                d = self.invs[c["investment"]]
                want[d.get("growth_target")] = max(want.get(d.get("growth_target"), 0), d.get("growth_stage") or 0)
        first = [i for i in ids if (self.invs[i].get("growth_stage") or 0) <= want.get(self.invs[i].get("growth_target"), -1)]
        return first + [i for i in ids if i not in set(first)] if first else ids

    def _worn(self, e):
        """그 효과가 지금 쓰는 장비에 붙는가(갈아입은 옛 장비를 키우지 않는다)."""
        g = e.get("gear")
        return g is None or self.char[self.active]["equipped"].get(self.gear_defs[g]["slot"]) == g

    def _by_stage(self):
        """정한 시스템들끼리는 단계가 낮은 것부터(모든 부위를 한 단계씩). 나머지 순서는 그대로."""
        at = [n for n, i in enumerate(self.priority) if self.invs[i].get("growth_system") in self.stage_group]
        ids = sorted((self.priority[n] for n in at), key=lambda i: self.invs[i].get("growth_stage") or 0)
        out = list(self.priority)
        for n, i in zip(at, ids):
            out[n] = i
        return out

    def _by_entry(self):
        """입장이 막힌 콘텐츠가 있으면 그 부족을 메우는 성장을 앞으로. 메우는 데 드는 기대 시도 수가 적은 것부터."""
        gap = self._entry_gap()
        if gap is None:
            return self.priority
        cands = []
        for n, i in enumerate(self.priority):
            if i in self.done or i in self.stops or not self.prereq_met(i):
                continue
            inv = self.invs[i]
            runs = []
            for st, short in gap[1].items():
                g = sum(e["value"] for e in inv.get("effects", []) if e.get("stat") == st and self._worn(e))
                if g > 0:
                    runs.append(math.ceil(short / g))
            if runs:
                a = 1.0 if self._alt_want(i) else expected_attempts(inv.get("chance"))
                cands.append((max(runs) * a, n, i))
        first = [i for _r, _n, i in sorted(cands)]
        return first + [i for i in self.priority if i not in set(first)]

    # ------------------------------------------------------------ 대체 지급(룬·쿠폰)
    def _alt_ok(self, a):
        return all(self.have(c) >= n for c, n in a["cost"].items())

    def _alt_reachable(self, a):
        """대체 지급 재료를 이번 기간에 더 얻을 수 있는가: 이미 갖고 있거나, 한도가 남은 변환이 만든다."""
        for cur, n in a["cost"].items():
            if self.have(cur) >= n:
                continue
            makes = [k for k, c in self.convs.items() if (c.get("trigger") or "need") != "off" and self._on_sale(c)
                     and (c.get("outputs") or {}).get(cur, 0) > 0
                     and (not c.get("limit") or self.conv_n[self._conv_key(k, c)] < int(c["limit"]["count"]))]
            if not makes and cur in (a.get("special") or ()):
                return False
            if not makes and not self._cur_source(cur):
                return False
        return True

    def _alt_want(self, iid):
        """이 투자에 쓰려는 대체 지급(없으면 None). 있을 때만 쓰는 보조재는 기다리지 않으므로 여기에 들지 않는다."""
        for a in self.alts.get(iid, ()):
            if a.get("wait", True) and self._alt_reachable(a):
                return a
        return None

    def _aid_line(self, iid):
        """이번 시도에 넣을 보조재 후보(먼저 쓸 것부터). 이번 시도가 이미 100%면 없다(넘는 확률은 쓰이지 않는다).
        53차: 실패 횟수가 찬 재료 가운데 순위가 높은 것부터. 「낮은 순위 재료」로 적은 것만 다음 후보로 내려간다."""
        got = [a for a in self.alts.get(iid, ()) if not a.get("wait", True)]
        if not got or self._rate_now(iid, self.invs[iid]) >= 1:
            return []
        fails = self.enh_fails[(self.active, iid)]
        best = {}                                                       # 같은 순위는 실패 횟수가 가장 늦은 줄 하나
        for a in got:
            r = a.get("rank", 1)
            if a.get("fails", 0) <= fails and (r not in best or a.get("fails", 0) > best[r].get("fails", 0)):
                best[r] = a
        out = []
        for _r, a in sorted(best.items(), key=lambda x: -x[0]):
            out.append(a)
            if a.get("short") != "lower":
                break
        return out

    def _alt_aid(self, iid):
        """있을 때만 쓰는 보조재(52차, 없으면 None): 지금 가진 것 가운데 먼저 쓸 것. 하나도 없으면 첫 후보."""
        line = self._aid_line(iid)
        return next((a for a in line if self._alt_ok(a)), line[0] if line else None)

    def _aid_wait(self, iid):
        """53차 「구할 때까지 대기」: 기다리는 재료(더 얻을 길이 없으면 기다리지 않고 그냥 시도한다)."""
        line = self._aid_line(iid)
        a = line[-1] if line else None
        if a is None or a.get("short") != "wait" or any(self._alt_ok(x) for x in line) or not self._alt_reachable(a):
            return None
        return a

    def _fetch_aid(self, iid):
        """52차: 지금 하려는 시도에 넣을 보조재를 남는 재료로 구한다(이번 시도의 원래 비용은 남겨 둔다).
        끝까지 만들 수 없으면 아무것도 바꾸지 않는다. 53차: 첫 후보를 못 만들면 정한 대로 다음 후보를 본다."""
        for a in self._aid_line(iid):
            if self._alt_ok(a) or self._make_aid(iid, a):
                return

    def _make_aid(self, iid, a):
        base = self.invs[iid].get("cost") or {}
        keep = {c: min(n, a["cost"].get(c, 0)) for c, n in base.items()}      # 대체 투입이면 빠진 몫은 남기지 않는다
        left = {c: self.have(c) - keep.get(c, 0) for c in self.pack["currencies"]}
        if min(left[c] for c in base) < 0:
            return False
        todo = []
        for cur, n in a["cost"].items():
            got = self._craft_plan(cur, n - base.get(cur, 0), left, Counter())
            if got is None:
                return False
            left, todo = got[0], todo + got[2]
        for k in todo:
            self._do_convert(k, self.convs[k])
        return self._alt_ok(a)

    def _craft_plan(self, cur, n, left, used, depth=5):
        """cur을 n개 쓰려고 돌릴 변환 차례: (쓰고 남는 양, 변환마다 쓴 횟수, [변환 키…]). 만들 수 없으면 None.
        표에 적힌 차례로 한 가지 변환을 고르고, 모자라는 재료도 같은 방법으로 구한다."""
        if n <= 0:
            return left, used, []
        if left[cur] >= n:
            return dict(left, **{cur: left[cur] - n}), used, []
        if depth == 0:
            return None
        for k, c in self.convs.items():
            out = (c.get("outputs") or {}).get(cur, 0)
            if out <= 0 or (c.get("trigger") or "need") == "off" or c.get("pay") == "free" or not self._on_sale(c) or not check_all(c.get("requires", []), self):
                continue
            runs, lim = -(-(n - left[cur]) // out), c.get("limit")
            if lim and self.conv_n[self._conv_key(k, c)] + used[k] + runs > int(lim["count"]):
                continue
            state = (left, used, [])
            for x, q in c["inputs"].items():
                got = self._craft_plan(x, q * runs, state[0], state[1], depth - 1)
                if got is None:
                    break
                state = (got[0], got[1], state[2] + got[2])
            else:
                lft, use = dict(state[0]), Counter(state[1])
                use[k] += runs
                for x, q in c["outputs"].items():
                    lft[x] += q * runs
                lft[cur] -= n
                return lft, use, state[2] + [k] * runs
        return None

    def _want_cost(self, iid):
        a = (self._alt_want(iid) or self._aid_wait(iid)) if self.alts else None
        return a["cost"] if a else (self.invs[iid].get("cost") or {})

    def _pay_cost(self, iid):
        """지금 낼 수 있는 비용 묶음: (비용, 대체 지급 또는 None)."""
        if self.alts:
            a = self._alt_want(iid) or self._alt_aid(iid)
            if a and (a.get("wait", True) or self._alt_ok(a)):
                return a["cost"], a
            a = self._aid_wait(iid)
            if a:
                if (iid, self.pay_no.get((self.active, iid), 0)) not in self.aid_waits and all(self.have(c) >= n for c, n in (self.invs[iid].get("cost") or {}).items()):
                    self.aid_waits.add((iid, self.pay_no.get((self.active, iid), 0)))      # 원래 비용은 있는데 선택 재료가 없어 미룬 첫 순간
                    self._mark("aidwait", iid, a["id"])
                return a["cost"], a
        return self.invs[iid].get("cost") or {}, None

    def _wanted(self, k, c, demand):
        """지금 쓰려고 하는데 재료만 모자란 변환인가(한도가 남았을 때만). 「보유하면 바로」는 부족한 성장이 없어도 늘 쓰려는 변환이다."""
        lim = c.get("limit")
        if not self._on_sale(c) or lim and self.conv_n[self._conv_key(k, c)] >= int(lim["count"]) or not check_all(c.get("requires", []), self):
            return False
        if c.get("trigger") == "always":
            return True
        demand = self._conv_demand() if demand is None else demand
        return any(demand[cur] > 0 for cur in c.get("outputs") or {})

    def _free_short(self, k, c):
        """거래소 전용 결제가 막혔는데 귀속분까지 합치면 낼 수 있는 경우: 총액 부족과 다른 사유로 센다."""
        w = self.wallet
        if w and all(self.have(cur) >= n for cur, n in c["inputs"].items()):
            d = self.free_short.setdefault(k, [round(self.play, 4), 0])
            d[1] += 1

    def rules_record(self):
        """51차 규칙이 켜진 실행에만 붙는 기록(꺼져 있으면 빈 사전 — 예전 기록과 같다)."""
        out = {}
        if self.wallet:
            out["bound"] = {a: n for a, n in self.bound.items() if n}
            out["free_short"] = {k: list(v) for k, v in self.free_short.items()}
        if self.gates:
            out["gates"] = {c: dict(g) for c, g in self.gate_log.items()}
        if self.clock:
            out["ses_pos"] = [list(x) for x in self.session_marks]
        if self.runs:
            out["permits"] = dict(self.permit_n)            # 전투마다 허가증을 내고 이긴 횟수
        if out:
            out["choice"] = dict(self.choice_reasons)       # 활동을 고른 이유별 횟수
        if self.delayed:
            out["delayed"] = {k: list(v) for k, v in self.delayed.items()}
        capped = {r: n for r, n in self.capped.items() if n and (self.pack["reward_rules"][r].get("limit") or {}).get("cap")}
        if capped:
            out["seal_capped"] = capped
        return {"rules": out} if out else {}

    def _delay(self, k, first):
        d = self.delayed.setdefault(k, [round(self.play, 4), 0, first])
        d[1] += 1


def check_rules(pack, v):
    """validate_pack이 부르는 검사(달력 시각·지갑·입장 능력치·대체 지급)."""
    ck = (pack.get("calendar") or {}).get("clock")
    if ck is not None and v.obj(ck, "calendar.clock"):
        v.known(ck, CLOCK_KEYS, "calendar.clock")
        try:
            date.fromisoformat(str(ck.get("start_date")))
        except ValueError:
            v.err("calendar.clock.start_date", "YYYY-MM-DD 날짜여야 합니다")
        for k, hi in (("start_minute", DAY - 1), ("reset_minute", DAY - 1), ("week_day", 6)):
            x = ck.get(k, 0)
            if isinstance(x, bool) or not isinstance(x, int) or not 0 <= x <= hi:
                v.err(f"calendar.clock.{k}", f"0~{hi} 정수여야 합니다")
        if ck.get("claim_at", "battle") not in CLAIM_AT:
            v.err("calendar.clock.claim_at", f"{', '.join(CLAIM_AT)} 중 하나")
        if pack["calendar"].get("sessions_per_day") != 1:
            v.err("calendar.clock", "실제 시각 달력은 하루 접속 1회(sessions_per_day=1)에서만 씁니다")
        for cid, c in pack.get("cohorts", {}).items():
            if (c.get("session_minutes") or 0) > DAY:
                v.err(f"cohorts.{cid}.session_minutes", "하루(1440분)를 넘을 수 없습니다")
    w = pack.get("wallets")
    cur = pack["currencies"]
    if w is not None and v.obj(w, "wallets"):
        v.known(w, WALLET_KEYS, "wallets")
        for k in ("free", "bound"):
            if w.get(k) not in cur:
                v.err(f"wallets.{k}", f"정의되지 않은 재화: {w.get(k)}")
        if w.get("free") == w.get("bound"):
            v.err("wallets.bound", "일반 재화와 귀속 재화는 서로 다른 품목이어야 합니다")
        for iid, inv in pack["investments"].items():
            if w.get("bound") in (inv.get("cost") or {}):
                v.err(f"investments.{iid}.cost", "귀속 재화는 비용에 직접 적지 않습니다(일반 재화로 적으면 귀속분을 먼저 씁니다)")
    stats = pack["stats"]
    for cid, c in pack["contents"].items():
        for i, e in enumerate((c.get("entry") if isinstance(c, dict) else None) or []):
            ep = f"contents.{cid}.entry[{i}]"
            if not v.obj(e, ep):
                continue
            v.known(e, {"stat", "min", "use", "basis"}, ep)
            if e.get("stat") not in stats:
                v.err(f"{ep}.stat", f"정의되지 않은 능력치: {e.get('stat')}")
            if isinstance(e.get("min"), bool) or not isinstance(e.get("min"), (int, float)):
                v.err(f"{ep}.min", "숫자여야 합니다")
    for cid, c in pack["contents"].items():
        d = c.get("runs") if isinstance(c, dict) else None
        if d is None or not v.obj(d, f"contents.{cid}.runs"):
            continue
        rp = f"contents.{cid}.runs"
        v.known(d, RUN_KEYS, rp)
        if isinstance(d.get("count"), bool) or not isinstance(d.get("count"), int) or d["count"] < 1:
            v.err(f"{rp}.count", "1 이상의 정수여야 합니다")
        if d.get("period") not in RUN_PERIODS:
            v.err(f"{rp}.period", f"{', '.join(RUN_PERIODS)} 중 하나")
        if d.get("permit") is not None and d["permit"] not in cur:
            v.err(f"{rp}.permit", f"정의되지 않은 품목: {d['permit']}")
        if not pack.get("calendar"):
            v.err(rp, "출정 횟수에는 calendar(접속 → 일·주) 정의가 필요합니다")
    for cid, c in pack.get("claims", {}).items():
        b = c.get("buff")
        if b is not None and v.obj(b, f"claims.{cid}.buff"):
            v.known(b, {"id", "stat", "line", "value", "minutes"}, f"claims.{cid}.buff")
            if b.get("stat") not in stats or b.get("line") not in (stats.get(b.get("stat")) or {}).get("lines", {}):
                v.err(f"claims.{cid}.buff", "정의된 능력치·계통이어야 합니다")
            for k in ("value", "minutes"):
                if isinstance(b.get(k), bool) or not isinstance(b.get(k), (int, float)) or b[k] <= 0:
                    v.err(f"claims.{cid}.buff.{k}", "0보다 큰 숫자여야 합니다")
        if c.get("valid") is not None and not term_ok(c["valid"]):
            v.err(f"claims.{cid}.valid", "[주는 첫날, 주지 않게 된 날] YYYY-MM-DD(한쪽은 비울 수 있음)")
        if c.get("pick") is not None and (not isinstance(c["pick"], str) or c.get("limit") != "period"):
            v.err(f"claims.{cid}.pick", "기간 수령(limit=period)에 묶음 이름(글자)으로 적습니다")
    pol = pack["policies"]
    for k in ("stage_group", "gate_only"):
        if pol.get(k) is not None and not (isinstance(pol[k], list) and all(isinstance(x, str) for x in pol[k])):
            v.err(f"policies.{k}", "성장 시스템 키 목록이어야 합니다")
    if pol.get("equip_rule", "power") not in ("power", "ilvl"):
        v.err("policies.equip_rule", "power 또는 ilvl")
    for k in ("gear_path", "try_new", "quest_first"):
        if pol.get(k) not in (None, True, False):
            v.err(f"policies.{k}", "참 또는 거짓이어야 합니다")
    seen = set()
    for i, pg in enumerate(pol.get("claim_pages") or []):
        path = f"policies.claim_pages[{i}]"
        if not isinstance(pg, dict) or not isinstance(pg.get("claims"), list) or not isinstance(pg.get("done"), list):
            v.err(path, "claims(수령 키 목록)와 done(조건 목록)이 필요합니다")
            continue
        for cid in pg["claims"]:
            if cid not in (pack.get("claims") or {}):
                v.err(f"{path}.claims", f"정의되지 않은 수령: {cid}")
            if cid in seen:
                v.err(f"{path}.claims", f"두 페이지에 있는 수령: {cid}")
            seen.add(cid)
    if pol.get("convert_rule", "all") not in ("all", "order"):
        v.err("policies.convert_rule", "all(기다리는 모든 성장의 부족) 또는 order(투자 순서대로)")
    if pol.get("invest_rule", "order") not in INVEST_RULES:
        v.err("policies.invest_rule", f"{', '.join(INVEST_RULES)} 중 하나")
    for k, c in (pack.get("conversions") or {}).items():
        if c.get("valid") is not None and not term_ok(c["valid"]):
            v.err(f"conversions.{k}.valid", "[파는 첫날, 팔지 않게 된 날] YYYY-MM-DD(한쪽은 비울 수 있음)")
    plans = pol.get("alt_plans") or {}
    if pol.get("alt_plan") not in (None, "none") and pol["alt_plan"] not in plans:
        v.err("policies.alt_plan", f"없는 대체 지급 방식: {pol['alt_plan']} (있는 것: {', '.join(plans) or '없음'})")
    for pk, rows in plans.items():
        for i, a in enumerate(rows):
            ap = f"policies.alt_plans.{pk}[{i}]"
            v.known(a, {"id", "investment", "cost", "rate", "special", "add", "wait", "fails", "rank", "short"}, ap)
            if a.get("investment") not in pack["investments"]:
                v.err(f"{ap}.investment", f"정의되지 않은 투자: {a.get('investment')}")
            for c, n in (a.get("cost") or {}).items():
                if c not in cur or isinstance(n, bool) or not isinstance(n, int) or n <= 0:
                    v.err(f"{ap}.cost.{c}", "정의된 품목과 1 이상의 정수여야 합니다")
            if not a.get("cost"):
                v.err(f"{ap}.cost", "대체 지급에도 비용이 있어야 합니다")
            v.prob(a.get("rate", 1), f"{ap}.rate")
            if "add" in a:
                v.prob(a["add"], f"{ap}.add")
                if "rate" in a:
                    v.err(f"{ap}.add", "정한 성공률(rate)과 더하는 확률(add)은 함께 쓰지 않습니다")
            if a.get("short", "base") not in AID_SHORT:
                v.err(f"{ap}.short", f"{', '.join(AID_SHORT)} 중 하나")
            if not isinstance(a.get("wait", True), bool):
                v.err(f"{ap}.wait", "참/거짓이어야 합니다(거짓 = 있을 때만 쓴다)")
    _gate_cycles(pack, v)


def _reach(pack, gates, free=False):
    """확률·한도·수량을 보지 않고 「언젠가 얻을 수 있는 것」을 넓혀 간다. free = 비용을 묻지 않는다(능력치 상한 계산용).
    반환 (들어갈 수 있는 콘텐츠, 능력치 상한 함수)."""
    invs, convs = pack["investments"], pack.get("conversions") or {}
    lv_cur = (pack.get("levels") or {}).get("currency")
    top = (pack.get("campaign") or {}).get("max_cycles") or 1
    have, done, gear, opened = set(pack.get("start_stock") or {}), set(), set(), set()
    stops = set(pack["policies"].get("invest_stops") or [])

    def ok(c):
        t = c["type"]
        if t == "any":
            return any(ok(x) for x in c["of"])
        return {"cleared": lambda: c["content"] in opened, "cleared_in_cycle": lambda: c["content"] in opened,
                "invested": lambda: c["investment"] in done, "gear": lambda: c["gear"] in gear,
                "item": lambda: ("item", c["item"]) in have, "earned": lambda: c["currency"] in have,
                "balance": lambda: c["currency"] in have, "level": lambda: lv_cur in have or c["min"] <= 1,
                "cycle": lambda: c["min"] <= top}.get(t, lambda: True)()

    def best(stat):
        tot = sum(e["value"] for i in done for e in invs[i].get("effects", []) if e.get("stat") == stat and "gear" not in e)
        slots = {}
        for g in gear:
            d = pack["gear"][g]
            x = sum(e["value"] for e in d.get("effects", []) if e["stat"] == stat) + sum(
                e["value"] for i in done for e in invs[i].get("effects", []) if e.get("gear") == g and e.get("stat") == stat)
            slots[d["slot"]] = max(slots.get(d["slot"], 0), x)
        return tot + sum(slots.values())

    def give(g):
        have.update(k for k, n in (g or {}).items() if n)

    while True:
        before = (len(have), len(done), len(gear), len(opened))
        for cid, c in pack["contents"].items():
            if cid not in opened and all(ok(x) for x in c.get("unlock", [])) and (
                    free or all(best(st) >= n for st, n in gates.get(cid, ()))):
                opened.add(cid)
        for r in pack["reward_rules"].values():
            if r["content"] in opened:
                for g in [r.get("grant"), r.get("then")] + list(r.get("sequence") or []) + [d.get("grant") for d in r.get("draws") or []]:
                    give(g)
                have.update(("item", x) for x in r.get("items") or [])
        for c in pack.get("claims", {}).values():
            if all(ok(x) for x in c.get("requires", [])) and all(
                    x in opened for x in (c.get("mission") or {}).get("contents", [])[:1]):
                for g in [c.get("grant")] + list(c.get("choose") or []):
                    give(g)
                gear.update(c.get("gear") or [])
        for c in convs.values():
            if c.get("trigger") != "off" and all(k in have for k in c["inputs"]):
                for g in [c.get("outputs")] + [d.get("grant") for d in c.get("draws") or []]:
                    give(g)
        for i, inv in invs.items():
            if i not in done and i not in stops and all(ok(x) for x in inv.get("requires", [])) and (
                    free or all(k in have for k, n in (inv.get("cost") or {}).items() if n)):
                done.add(i)
                if inv.get("makes_gear"):
                    gear.add(inv["makes_gear"])
        if (len(have), len(done), len(gear), len(opened)) == before:
            return opened, best


def _gate_cycles(pack, v):
    """순환 입장 조건: 부족 능력치를 채울 성장이 막힌 콘텐츠에서만 나오는 재료를 요구하면 영원히 열리지 않는다."""
    if pack["policies"].get("entry_gate", True) is False:
        return
    gates = {cid: [(e["stat"], e["min"]) for e in c.get("entry") or [] if e.get("use", True) and e.get("stat")]
             for cid, c in pack["contents"].items() if isinstance(c, dict)}
    if v.errors or not any(gates.values()):
        return
    opened, _best = _reach(pack, gates)
    everything, top = _reach(pack, gates, free=True)
    for cid, rows in gates.items():
        if rows and cid not in opened and cid in everything and all(top(st) >= n for st, n in rows):
            v.err(f"contents.{cid}.entry", "순환 입장 조건: 능력치를 채울 성장의 재료가 막힌 콘텐츠에서만 나옵니다")


__all__ = ["Clock", "EconomyRules", "check_rules", "clock_of", "expected_attempts", "DAY"]
