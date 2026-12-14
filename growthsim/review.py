"""성장·재화 검토: 저장된 플레이 기록(표본별 거래 원장과 성장 시각)으로 검토 기준을 판정한다.

검토 기준(review-criteria/1)은 게임 팩의 goals와 따로 저장한다. 팩에 넣지 않으므로 기준을 만들거나 기한을 바꿔도
자동 플레이의 활동 선택·구매 순서·회차 이동·난수 소비가 그대로다. 기준만 바꾸면 같은 기록으로 다시 계산하고,
보상·비용·해금·정책을 바꾸면 새 실행이 필요하다.

시간 기준은 서로 자동 변환하지 않는다.
- play_minutes: 게임 시작 후 누적 플레이 분(기한 시각에 일어난 거래·성장 포함)
- cycle_minutes: N회차 진입 후 경과 분(진입 전에 이미 가진 상태는 0분, 회차에서 새로 할 일은 진입 뒤 사건만)
- session: N번째 접속이 끝날 때까지
- since: 다른 사건(예: 제작) 뒤 경과 분

판정은 대상 N명 중 성공 S명, 결과 미확인 U명(관측이 기한 전에 끝남)일 때 가능한 범위 [S/N, (S+U)/N] 전체가
기준 안이어야 「기준 안」이다. 전부 하한 아래면 「미달」, 전부 상한 위면 「초과」, 걸치면 「판단 보류」, N=0이면 「대상 없음」.
중앙값은 짝수 표본일 때 가운데 두 값의 평균이다.
"""
from __future__ import annotations

import bisect
import copy
import json
import math
import re
from collections import Counter, defaultdict

from . import timeseries as ts
from .pack import check

RECORD_SCHEMA = "review-record/2"
CRITERIA_SCHEMA = "review-criteria/1"
EXCHANGE_SRC = "@exchange"
INF = float("inf")
EPS = 1e-6


def by(t, D):
    """시각 t(None = 기록 없음/아직 아님)가 D 이전(포함)인가. 0분은 그대로 0분이다(`t or INF` 금지)."""
    return t is not None and t <= D + EPS


def t_or_inf(t):
    """None만 무한대로. 0은 0."""
    return INF if t is None else t
CLOCKS = ("play_minutes", "cycle_minutes", "session", "since")
METRIC_KINDS = ("rate_by_deadline", "median_delay", "same_timestamp_rate", "value_at", "shortage_rate")
COND_TYPES = ("invested", "investable", "stat", "earned", "balance", "cost_ready", "learned", "learned_count",
              "equipped_action", "mod_equipped", "build", "actor_unlocked", "companion", "companion_assigned",
              "milestone", "cycle_entered", "cycle", "in_cycle", "cleared", "cleared_in_cycle", "item", "level", "gear",
              "item_level", "gear_tier", "claimed", "on_main", "all", "any")
DENOMS = ("starters", "assigned", "entrants", "eligible", "both_observed")
VERDICT_LABEL = {"in": "기준 안", "under": "미달", "over": "초과", "hold": "판단 보류", "no_target": "대상 없음",
                 "measure": "측정만", "not_applicable": "해당 없음"}
CAUSE_ORDER = ("not_entered", "entered_late", "unobserved", "actor_not_joined", "prereq", "cost_short", "withheld", "not_equipped", "stat_short",
               "condition")
CAUSE_LABEL = {"not_entered": "회차 미진입", "unobserved": "끝까지 관측 못함", "prereq": "선행 미해금",
               "cost_short": "비용 부족", "withheld": "지출 보류", "not_equipped": "미장착", "stat_short": "능력치 부족",
               "condition": "조건 미충족", "entered_late": "기한 뒤 회차 진입", "actor_not_joined": "캐릭터 미합류"}
# 공통 상태(모든 표·보고서가 같은 말로): 0%나 미달로 뭉뚱그리지 않는다
COMMON_STATUS = {"achieved": "정상 달성", "failed": "목표 미달", "prereq": "선행 조건 미충족", "cost_short": "비용 부족",
                 "withheld": "구매 가능하지만 지출 보류", "locked": "미해금", "unobserved": "관측 부족",
                 "not_applicable": "해당 없음", "needs_rerun": "기록 부족", "error": "계산 불가"}
CAUSE_TO_STATUS = {"prereq": "prereq", "cost_short": "cost_short", "withheld": "withheld", "unobserved": "unobserved",
                   "actor_not_joined": "locked", "not_entered": "locked", "entered_late": "locked",
                   "not_equipped": "failed", "stat_short": "failed", "condition": "failed"}
ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,60}$")


class CriteriaError(ValueError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(f"{e['path']}: {e['message']}" for e in errors[:6]))


# ====================================================================== 기록

def record(sim, summary=None):
    """실행이 끝난 sim 하나의 검토용 기록(JSON). 거래 원장·성장 시각·습득·장착·능력치 변화·보류 사유를 담는다.
    시각은 누적 플레이 분. 원장 행: [분, 종류(in·out·xin·xout), 재화, 수량, 출처·사용처, 회차 ID]이고, 목록 순서가
    엔진의 실제 처리 순서다(같은 시각의 지급 → 소비 → 다음 지급…을 보존). 상한으로 받지 못한 양은 overflow에 따로.
    trace: 목표 판정 시점의 상태(state_trace), 각 시점의 원장 행 수로 원장 순서와 이어진다."""
    camp = hasattr(sim, "cycle_starts")
    r = lambda x: None if x is None else round(float(x), 4)
    rows, ordered = ts.ledger_rows(sim)             # 지도 시계열과 같은 처리 순서·회차 ID
    led = [[r(t), k, cur, q, who, cy] for t, k, cur, q, who, cy in rows]
    over = [[r(t), cur, q] for t, cur, q in getattr(sim, "overflow_log", [])]
    if camp:
        tracks = sim.track
        main = sim.main
    else:
        main = sim.main
        tracks = {main: sim.inv_track}
    inv = {}
    for a, tr in tracks.items():
        row = {}
        for iid, d in tr.items():
            v = [r(d["prereq_met"][0]) if d["prereq_met"] else None,
                 r(d["investable"][0]) if d["investable"] else None,
                 r(d["invested"][0]) if d["invested"] else None]
            if any(x is not None for x in v):
                row[iid] = v
        if row:
            inv[a] = row
    rec = {"schema": RECORD_SCHEMA, "seed": sim.seed, "run": sim.run_index, "cohort": sim.cohort_id,
           "style": sim.style_id, "main": main, "end": r(sim.play), "sessions": sim.session,
           "finished": bool(sim.finished), "session_starts": [r(x) for x in sim.session_starts],
           "opening": {c: n for c, n in sim.opening.items() if n}, "final": {c: n for c, n in sim.bal.items() if n},
           "ledger": led, "inv": inv, "stats": [[r(t), a, s, ln, v] for t, a, s, ln, v in sim.stat_log],
           "holds": {i: {k: r(t) for k, t in v.items()} for i, v in sim.holds.items()},
           "hold_detail": sim.hold_detail, "first_short": {c: r(t) for c, t in sim.first_short.items()},
           "items": {it: r(t) for it, t in sim.items.items()},
           "overflow": over, "ledger_ordered": ordered,
           "first_short_cyc": _nest({(str(c), cur): r(t) for (c, cur), t in getattr(sim, "first_short_cyc", {}).items()}),
           "goal_times": {g: r(tr["achieved"][0]) if tr.get("achieved") else None for g, tr in sim.goal_track.items()},
           "trace_kind": "campaign" if camp else "growth"}
    if getattr(sim, "tracer", None) is not None:
        rec["trace"] = sim.tracer.points
    if camp:
        rec.update({
            "group": sim.group, "control_start": sim.control_start,
            "cycles": {str(c): r(t) for c, t in sim.cycle_starts.items()},
            "milestones": {str(c): {m: r(t) for m, t in ms.items()} for c, ms in sim.ms.items()},
            "learned": _nest({(a, x): r(t) for (a, x), t in sim.learn_log.items()}),
            "loadouts": [[r(t), a, acts, var] for t, a, acts, var in sim.loadout_log],
            "mods": [[r(t), a, g, m] for t, a, g, m in getattr(sim, "mod_hist", [])],
            "unlocks": {a: r(t) for a, t in sim.actor_unlocks.items()},
            # 조작 캐릭터 변경 이력(시작 캐릭터 포함): 성장은 그 캐릭터를 조작할 때만 산다(엔진 _owner_here)
            "controls": [[0.0, sim.control_start]] + [[r(t), c] for _cy, t, c in sim.horizontal["controls"]],
            "companions": [[r(t), list(cs)] for _c, t, cs in sim.horizontal["companions"]],
            "post": {k: [list(x) for x in v] for k, v in getattr(sim, "post_detail", {}).items()},
        })
    else:
        rec.update({"group": None, "control_start": main, "cycles": {"1": 0.0}, "milestones": {}, "learned": {},
                    "loadouts": [], "mods": [], "unlocks": {main: 0.0}, "companions": [], "post": {},
                    "controls": [[0.0, main]]})
    if summary is not None:
        rec["goals"] = {g: {"status": x.get("status"), "achieved": x.get("achieved")}
                        for g, x in summary.get("goals", {}).items()}
    return rec


def _nest(d):
    out = {}
    for (a, x), t in d.items():
        out.setdefault(a, {})[x] = t
    return out


# ====================================================================== 기록 위의 시간 함수

class RecordGap(Exception):
    """기록에 없는 정보가 필요한 조건(예전 실행). 수치를 만들지 않고 「기록 부족 · 다시 실행 필요」로 답한다."""

    def __init__(self, what):
        self.what = what
        super().__init__(what)


class Rec:
    """기록 하나를 판정용으로 감싼다(재화별 처리 순서 거래, 판정 시점 상태 재생 결과 캐시)."""

    def __init__(self, rec, pack):
        self.r = rec
        self.pack = pack
        self.end = rec["end"]
        self._cur = {}
        self._cache = {}
        self._pts = {}

    # 기본 정보
    @property
    def main(self):
        return self.r["main"]

    def cycle_start(self, c):
        return self.r.get("cycles", {}).get(str(c))

    def cycle_end(self, c):
        nxt = self.cycle_start(int(c) + 1)
        return INF if nxt is None else nxt

    def session_of(self, t):
        """시각 t가 속한 접속 번호(1부터). 접속 경계와 같은 시각의 사건은 앞 접속의 끝으로 본다."""
        st = self.r.get("session_starts") or [0.0]
        return max(1, bisect.bisect_left(st, t - EPS))

    def session_end(self, k):
        """접속 k가 끝나는 시각(다음 접속 시작). 관측한 마지막 접속이면 관측 끝, 관측하지 못한 접속이면 INF(결과 미확인)."""
        st = self.r.get("session_starts") or [0.0]
        if k < len(st):
            return st[k]
        return self.end if k == len(st) else INF

    # 재화(원장 순서 = 엔진 처리 순서)
    def rows(self, cur):
        if cur not in self._cur:
            self._cur[cur] = [x for x in self.r["ledger"] if x[2] == cur]
        return self._cur[cur]

    def totals(self, cur, t, cyc=None):
        """시각 t까지(포함) 종류별 합계와 t 시점 잔고. cyc를 주면 그 회차 ID 이후 행만 합계에 넣고, 회차 ID가 더 이른
        행은 그 회차의 기초 재고(open)로 넘긴다(같은 시각에 회차가 바뀌어도 행의 회차 ID로 가른다)."""
        out = Counter()
        bal = self.r["opening"].get(cur, 0)
        opening = bal
        for tt, k, _c, q, _who, cy in self.rows(cur):
            if tt > t + EPS:
                break
            d = q if k in ("in", "xin") else -q if k in ("out", "xout") else 0
            if k == "over":
                d = 0
            bal += d
            if cyc is not None and cy is not None and cy < cyc:
                opening += d
                continue
            out[k] += q
        for tt, c2, q in self.r.get("overflow") or []:
            if c2 == cur and tt <= t + EPS and (cyc is None or tt >= t_or_inf(self.cycle_start(cyc)) - EPS):
                out["over"] += q
        out["bal"] = bal
        out["open"] = opening
        return out

    def balance(self, cur, t):
        return self.totals(cur, t)["bal"]

    def balance_steps(self, cur):
        """[(시각, 그 시각 거래를 모두 처리한 뒤 잔고)] 시각순."""
        key = ("bsteps", cur)
        if key not in self._cache:
            bal = self.r["opening"].get(cur, 0)
            out = [(0.0, bal)]
            for tt, k, _c, q, _w, _cy in self.rows(cur):
                if k in ("in", "xin"):
                    bal += q
                elif k in ("out", "xout"):
                    bal -= q
                else:
                    continue
                if out and abs(out[-1][0] - tt) < EPS:
                    out[-1] = (tt, bal)
                else:
                    out.append((tt, bal))
            self._cache[key] = out
        return self._cache[key]

    def cost_iv(self, cost):
        """비용(여러 재화)을 동시에 갖고 있던 구간. 원장 행마다(같은 시각 안에서도 처리 순서대로) 잔고를 보므로
        받자마자 쓴 경우도 그 순간의 확보로 남는다(같은 시각 안에서만 확보: (t, t) 순간 구간)."""
        key = ("cost", tuple(sorted(cost.items())))
        if key in self._cache:
            return self._cache[key]
        bal = {c: self.r["opening"].get(c, 0) for c in cost}
        ok = lambda: all(bal[c] >= n for c, n in cost.items())
        out, start = [], (0.0 if ok() else None)
        for tt, k, cur, q, _w, _cy in self.r["ledger"]:
            if cur not in cost or k == "over":
                continue
            bal[cur] += q if k in ("in", "xin") else -q
            now = ok()
            if now and start is None:
                start = tt
            elif not now and start is not None:
                out.append((start, tt))
                start = None
        if start is not None:
            out.append((start, INF))
        self._cache[key] = out
        return out

    # 성장(엔진 기록)
    def inv(self, actor, iid):
        """[선행 충족, 투자 가능(선행 + 비용), 투자] 시각."""
        return (self.r["inv"].get(actor) or {}).get(iid) or [None, None, None]

    def active_at(self, t):
        """시각 t(포함)에 조작 중인 캐릭터. 같은 시각에 바뀌면 마지막 것. 이전 기록(조작 이력 없음)이면 None."""
        ctl = self.r.get("controls")
        if ctl is None:
            return None
        cur = None
        for tt, c in ctl:
            if tt > t + EPS:
                break
            cur = c
        return cur

    def companions_at(self, t):
        cur = []
        for tt, cs in self.r.get("companions") or []:
            if tt > t + EPS:
                break
            cur = cs
        return cur

    def actor_of(self, iid, subject):
        inv = self.pack["investments"].get(iid) or {}
        return inv.get("actor") or subject

    def paid(self, iid):
        """이 성장에 실제로 지불한 행(처리 순서)."""
        return [x for x in self.r["ledger"] if x[1] == "out" and x[4] == iid]

    # 판정 시점 상태 재생(엔진 조건 함수 그대로)
    def has_trace(self):
        return bool(self.r.get("trace"))

    def point_times(self):
        return [p[0] for p in self.r.get("trace") or []]

    def replay(self, items):
        """items: [(키, 함수(재생 상태) -> 값)]. 판정 시점마다 값 목록. 기록 한 번 훑기로 모두 계산하고 캐시한다."""
        need = [(k, f) for k, f in items if k not in self._pts]
        if need:
            if not self.has_trace():
                raise RecordGap("state_trace")
            from .state_trace import Replay
            rp = Replay(self.pack, self.r.get("trace_kind", "campaign") == "campaign", self.main)
            outs = {k: [] for k, _f in need}
            for _t, _lp, diff in self.r["trace"]:
                st = rp.apply(diff)
                for k, f in need:
                    outs[k].append(f(st))
            self._pts.update(outs)
        return [self._pts[k] for k, _f in items]

    def value_at(self, key, fn, t):
        """시각 t(포함) 마지막 판정 시점의 값."""
        (vals,) = self.replay([(key, fn)])
        times = self.point_times()
        i = bisect.bisect_right(times, t + EPS) - 1
        return vals[i] if i >= 0 else None


# ---------------------------------------------------------------- 구간 연산
# 참인 구간 [시작, 끝)과 같은 시각 안에서만 참이었던 순간 (t, t)를 함께 다룬다.

def _mono(t):
    return [] if t is None else [(t, INF)]


def _bools_to_iv(times, vals):
    out, start = [], None
    for t, v in zip(times, vals):
        if v and start is None:
            start = t
        elif not v and start is not None:
            out.append((start, t))
            start = None
    if start is not None:
        out.append((start, INF))
    return out


def _steps_to_intervals(steps, ok):
    return _bools_to_iv([t for t, _v in steps], [ok(v) for _t, v in steps])


def _covers(iv, t):
    lo, hi = iv
    if lo == hi:
        return abs(lo - t) <= EPS
    return lo <= t + EPS and (hi == INF or t < hi - EPS)


def _intersect(a, b):
    out = set()
    for a0, a1 in a:
        for b0, b1 in b:
            if a0 < a1 and b0 < b1:
                lo, hi = max(a0, b0), min(a1, b1)
                if lo < hi:
                    out.add((lo, hi))
            elif a0 == a1 and _covers((b0, b1), a0):
                out.add((a0, a0))
            elif b0 == b1 and _covers((a0, a1), b0):
                out.add((b0, b0))
    return sorted(out)


def _union(lists):
    allv = sorted(x for lst in lists for x in lst)
    prop = []
    for lo, hi in allv:
        if lo == hi:
            continue
        if prop and lo <= prop[-1][1] + EPS:
            prop[-1] = (prop[-1][0], max(prop[-1][1], hi))
        else:
            prop.append((lo, hi))
    inst = [(lo, hi) for lo, hi in allv if lo == hi and not any(_covers(p, lo) for p in prop)]
    return sorted(set(prop + inst))


def first_true(iv, after=0.0):
    best = None
    for lo, hi in iv:
        if lo == hi:
            if lo < after - EPS:
                continue
            c = lo
        elif hi == INF or hi > after + EPS:
            c = max(lo, after)
        else:
            continue
        best = c if best is None else min(best, c)
    return best


def held_at(iv, t):
    """시각 t의 거래·판정을 모두 처리한 뒤 참인가(같은 시각 안에서만 참이었던 순간은 아니다)."""
    return any(lo < hi and lo <= t + EPS and (hi == INF or hi > t + EPS) for lo, hi in iv)


# ---------------------------------------------------------------- 조건

# 엔진 조건(pack.check)과 이름·뜻이 같은 것: 판정 시점 상태를 재생해 엔진 함수로 판정한다.
ENGINE_TYPES = ("cleared", "earned", "balance", "item", "invested", "level", "gear", "item_level", "milestone",
                "cycle", "actor_unlocked", "learned", "equipped_action", "learned_count", "claimed",
                "companion_assigned", "mod_equipped", "cleared_in_cycle")
# 원장·성장 기록으로 판정하는 것(상태 재생 없이)
LEDGER_TYPES = ("cost_ready", "investable")


def _is_trace(c):
    t = c["type"]
    if t in ("all", "any"):
        return all(_is_trace(x) for x in c["of"])
    if t in LEDGER_TYPES:
        return False
    if t == "earned" and c.get("cycle"):
        return False
    return True


def _actor_of(c, subject, view, pk):
    """조건을 볼 캐릭터. view(게임 목표와 같은 해석)면 목표 대상 캐릭터, 아니면 성장·기술의 주인."""
    if c.get("actor"):
        return c["actor"]
    if view:
        return subject
    t = c["type"]
    if t in ("invested", "investable", "mod_equipped", "cost_ready"):
        return (pk["investments"].get(c.get("investment")) or {}).get("actor") or subject
    if t in ("learned", "equipped_action"):
        return ((pk.get("actions") or {}).get(c.get("action")) or {}).get("actor") or subject
    return subject


def _stat(st, a, stat, lines, scope):
    lines = lines or None
    if hasattr(st, "stat_of"):
        return st.stat_of(a, stat, lines, scope or "character")
    return st.stat(stat, lines, scope or "character")


def _leaf_fn(c, subject, view, pk):
    t = c["type"]
    a = _actor_of(c, subject, view, pk)
    if t == "build":
        b = c["build"]
        return lambda st: st.build_ready(b) and st.build_equipped(b)
    if t == "stat":
        return lambda st: _stat(st, a, c["stat"], c.get("lines"), c.get("scope")) >= c["min"]
    if t == "gear_tier":
        def gear_tier(st):
            g = st.char[a]["equipped"].get(c["slot"])
            return (st.gear_defs[g].get("tier", 0) if g else 0) >= c["min"]
        return gear_tier
    if t == "cycle_entered":
        return lambda st: getattr(st, "cycle", 1) >= c["cycle"]
    if t == "in_cycle":
        return lambda st: getattr(st, "cycle", 1) == c["cycle"]
    if t == "on_main":
        return lambda st: st.active == st.main
    if t == "companion":
        if c.get("actor"):
            return lambda st: c["actor"] in st.companions
        return lambda st: bool(st.companions)
    if t == "balance" and c.get("cycle"):
        return lambda st: getattr(st, "cycle", 1) == c["cycle"] and st.bal[c["currency"]] >= c["min"]
    if t == "milestone" and c.get("cycle"):
        return lambda st: c["milestone"] in st.ms.get(c["cycle"], {})
    if t in ENGINE_TYPES:
        return lambda st: check(c, st._view(a))
    raise CriteriaError([{"path": "type", "message": f"알 수 없는 조건 종류: {t}"}])


def _tree_fn(c, subject, view, pk):
    if c["type"] in ("all", "any"):
        fs = [_tree_fn(x, subject, view, pk) for x in c["of"]]
        agg = all if c["type"] == "all" else any
        return lambda st: agg(f(st) for f in fs)
    return _leaf_fn(c, subject, view, pk)


def _ckey(c, subject, view):
    return json.dumps([c, subject, bool(view)], sort_keys=True, ensure_ascii=False)


def trace_parts(cond):
    """조건 트리에서 상태 재생으로 한 번에 판정할 수 있는 가장 큰 부분들."""
    if _is_trace(cond):
        return [cond]
    if cond["type"] in ("all", "any"):
        return [p for x in cond["of"] for p in trace_parts(x)]
    return []


def warm(R, conds, subject, view=False):
    """여러 조건의 상태 재생을 기록 한 번 훑기로 미리 계산한다."""
    items = []
    for c in conds:
        for p in trace_parts(c):
            items.append((_ckey(p, subject, view), _tree_fn(p, subject, view, R.pack)))
    if items:
        R.replay(items)


def intervals(R, cond, subject, view=False):
    """조건이 참인 시간 구간 목록. subject = 이 기준의 대상 캐릭터. view = 게임 목표와 같은 해석(모든 조건을
    대상 캐릭터 상태로 본다). 같은 시각에 여러 번 판정한 경우(활동 끝 → 회차 시작 등)는 판정 순서대로 본다."""
    pk = R.pack
    if _is_trace(cond):
        (vals,) = R.replay([(_ckey(cond, subject, view), _tree_fn(cond, subject, view, pk))])
        return _bools_to_iv(R.point_times(), vals)
    t = cond["type"]
    if t == "all":
        out = [(0.0, INF)]
        for c in cond["of"]:
            out = _intersect(out, intervals(R, c, subject, view))
        return out
    if t == "any":
        return _union([intervals(R, c, subject, view) for c in cond["of"]])
    if t == "earned":                                  # 회차 지정: 그 회차에 새로 얻은 양(환전 제외)
        tot = 0
        for tt, k, _c, q, _w, cy in R.rows(cond["currency"]):
            if k != "in" or cy != cond["cycle"]:
                continue
            tot += q
            if tot >= cond["min"]:
                return [(tt, INF)]
        return []
    if t == "cost_ready":
        cost = cond.get("cost") or (pk["investments"].get(cond.get("investment")) or {}).get("cost", {})
        cost = {c: n for c, n in cost.items() if n > 0}
        if not cost:
            return [(0.0, INF)]                        # 비용 없는 성장: 처음부터 확보(「비용 없음」으로 따로 표시)
        return R.cost_iv(cost)
    if t == "investable":
        a = _actor_of(cond, subject, view, pk)
        return _mono(R.inv(a, cond["investment"])[1])
    raise CriteriaError([{"path": "type", "message": f"알 수 없는 조건 종류: {t}"}])


def event_conds(ev):
    """사건 정의 → 조건 하나. first_invested · first_all_true · first_any_true · 조건 그대로.
    cycle이 있으면 그 회차 동안만 판정한다(게임 목표의 회차 목표와 같다). main_only는 주 캐릭터를 조작할 때만."""
    e = ev.get("event")
    if e == "first_invested":
        c = {"type": "invested", "investment": ev["investment"], **({"actor": ev["actor"]} if ev.get("actor") else {})}
    elif e == "first_all_true":
        c = {"type": "all", "of": ev["all"]}
    elif e == "first_any_true":
        c = {"type": "any", "of": ev["any"]}
    else:
        c = ev.get("cond") or ev
    win = []
    if ev.get("cycle"):
        win.append({"type": "in_cycle", "cycle": ev["cycle"]})
    if ev.get("main_only"):
        win.append({"type": "on_main"})
    return {"type": "all", "of": win + [c]} if win else c


# ====================================================================== 기준 검사

def _err(errs, path, msg):
    errs.append({"path": path, "message": msg})


def _miss(errs, path, msg, ref):
    """이 게임 데이터(후보)에 없는 항목을 가리킨다: 기준이 틀린 게 아니라 그 후보에 해당하지 않을 수 있다."""
    errs.append({"path": path, "message": msg, "code": "missing_ref", "ref": ref})


ACTION_KINDS = ("signature", "active", "variant")
NEED = {"invested": ["investment"], "investable": ["investment"], "stat": ["stat", "min"], "earned": ["currency", "min"],
        "balance": ["currency", "min"], "learned": ["action"], "learned_count": ["kind", "min"],
        "equipped_action": ["action"], "mod_equipped": ["investment"], "build": ["build"], "actor_unlocked": ["actor"],
        "milestone": ["milestone"], "cycle_entered": ["cycle"], "cycle": ["min"], "in_cycle": ["cycle"],
        "cost_ready": [], "companion": [], "companion_assigned": [], "cleared": ["content"],
        "cleared_in_cycle": ["content"], "item": ["item"], "level": ["min"], "gear": ["gear"],
        "item_level": ["slot", "min"], "gear_tier": ["slot", "min"], "claimed": ["claim"], "on_main": []}
CAMPAIGN_ONLY = ("learned", "learned_count", "equipped_action", "mod_equipped", "build", "actor_unlocked", "companion",
                 "companion_assigned", "milestone", "cycle_entered", "cycle", "in_cycle", "cleared_in_cycle", "claimed")


def _check_cond(c, pack, path, errs, depth=0):
    if not isinstance(c, dict):
        return _err(errs, path, "조건은 객체여야 합니다")
    t = c.get("type")
    if t not in COND_TYPES:
        return _err(errs, path + ".type", f"알 수 없는 조건 종류: {t}")
    invs, curs = pack["investments"], pack["currencies"]
    if t in ("all", "any"):
        of = c.get("of")
        if not isinstance(of, list) or not of:
            return _err(errs, path + ".of", "하나 이상의 조건이 필요합니다(빈 조건은 항상 성공)")
        if depth > 4:
            return _err(errs, path, "조건을 너무 깊게 묶었습니다")
        for i, x in enumerate(of):
            _check_cond(x, pack, f"{path}.of[{i}]", errs, depth + 1)
        return
    if t in CAMPAIGN_ONLY and "campaign" not in pack:
        _err(errs, path + ".type", "이 게임 데이터에는 액터·회차 조건이 없습니다")
    for k in NEED[t]:
        if k not in c:
            _err(errs, f"{path}.{k}", "값이 필요합니다")
    if "investment" in c and c["investment"] not in invs:
        _miss(errs, path + ".investment", f"게임 데이터에 없는 성장: {c['investment']}", c["investment"])
    if t == "cost_ready" and "investment" not in c and not isinstance(c.get("cost"), dict):
        _err(errs, path, "성장 또는 비용을 지정하세요")
    if "currency" in c and c["currency"] not in curs:
        _miss(errs, path + ".currency", f"게임 데이터에 없는 재화: {c['currency']}", c["currency"])
    if t == "stat":
        sd = pack.get("stats", {}).get(c.get("stat"))
        if not sd:
            _miss(errs, path + ".stat", "게임 데이터에 없는 능력치", c.get("stat"))
        else:
            for ln in c.get("lines") or []:
                if ln not in sd.get("lines", {}):
                    _miss(errs, path + ".lines", f"없는 계통: {ln}", ln)
        if c.get("scope") not in (None, "character", "account"):
            _err(errs, path + ".scope", "character 또는 account")
    if "min" in c and (isinstance(c["min"], bool) or not isinstance(c["min"], (int, float)) or c["min"] < 0):
        _err(errs, f"{path}.min", "0 이상의 수")
    refs = (("action", "actions"), ("build", "builds"), ("actor", "actors"), ("content", "contents"),
            ("item", "items"), ("gear", "gear"), ("claim", "claims"))
    for k, coll in refs:
        if k in c and c[k] is not None and c[k] not in (pack.get(coll) or ({} if coll != "actors" else pack.get("characters") or {})):
            _miss(errs, f"{path}.{k}", f"게임 데이터에 없는 항목: {c[k]}", c[k])
    if t == "learned_count" and c.get("kind") not in ACTION_KINDS:
        _err(errs, path + ".kind", "기술 종류: signature · active · variant")
    if t in ("item_level", "gear_tier") and c.get("slot") not in {g.get("slot") for g in (pack.get("gear") or {}).values()}:
        _err(errs, path + ".slot", f"게임 데이터에 없는 장비 부위: {c.get('slot')}")
    if t == "milestone" and c.get("milestone") not in {m["id"] for m in pack.get("milestones", [])}:
        _miss(errs, path + ".milestone", "게임 데이터에 없는 이정표", c.get("milestone"))
    mc = (pack.get("campaign") or {}).get("max_cycles", 1)
    for k in ("cycle",) + (("min",) if t == "cycle" else ()):
        if k in c and c[k] is not None and (isinstance(c[k], bool) or not isinstance(c[k], int) or not 1 <= c[k] <= mc):
            _err(errs, path + "." + k, f"1~{mc} 회차")


def validate(doc, pack):
    """검토 기준 문서 검사. 경로와 한국어 사유 목록을 담은 CriteriaError. 통과하면 정리된 사본."""
    errs = []
    if not isinstance(doc, dict):
        raise CriteriaError([{"path": "", "message": "기준은 객체여야 합니다"}])
    d = copy.deepcopy(doc)
    d.setdefault("format", CRITERIA_SCHEMA)
    if not isinstance(d.get("label"), str) or not d["label"].strip() or len(d["label"]) > 80:
        _err(errs, "label", "이름을 1~80자로 적으세요")
    pop = d.setdefault("population", {})
    if not isinstance(pop, dict):
        _err(errs, "population", "대상은 객체")
        pop = d["population"] = {}
    for co in pop.get("cohorts") or []:
        if co not in pack["cohorts"]:
            _err(errs, "population.cohorts", f"없는 플레이 그룹: {co}")
    for gname in pop.get("groups") or []:
        if gname not in ((pack.get("policies") or {}).get("groups") or {}):
            _err(errs, "population.groups", f"없는 사전 배정 그룹: {gname}")
    for a in pop.get("characters") or []:
        if a not in (pack.get("actors") or pack.get("characters") or {}):
            _err(errs, "population.characters", f"없는 캐릭터: {a}")
    if pop.get("cycle_entrants") is not None and not isinstance(pop["cycle_entrants"], int):
        _err(errs, "population.cycle_entrants", "회차 번호")
    for i, iid in enumerate(pop.get("completed") or []):
        if iid not in pack["investments"]:
            _miss(errs, f"population.completed[{i}]", f"없는 성장: {iid}", iid)
    subj = pop.get("subject", "first_character")
    if subj != "first_character" and subj not in (pack.get("actors") or pack.get("characters") or {}):
        _err(errs, "population.subject", f"없는 캐릭터: {subj}")
    evs = d.get("events")
    if not isinstance(evs, dict) or not evs:
        _err(errs, "events", "사건을 하나 이상 정하세요")
        evs = {}
    mc = (pack.get("campaign") or {}).get("max_cycles", 1)
    for name, ev in evs.items():
        if not ID_RE.match(str(name)):
            _err(errs, f"events.{name}", "사건 이름: 영문·숫자·밑줄")
        if not isinstance(ev, dict):
            _err(errs, f"events.{name}", "사건은 객체")
            continue
        if ev.get("cycle") is not None and (isinstance(ev["cycle"], bool) or not isinstance(ev["cycle"], int)
                                            or not 1 <= ev["cycle"] <= mc):
            _err(errs, f"events.{name}.cycle", f"1~{mc} 회차")
        for k in ("engine_view", "main_only"):
            if k in ev and not isinstance(ev[k], bool):
                _err(errs, f"events.{name}.{k}", "참/거짓")
        e = ev.get("event")
        if e == "first_invested":
            if ev.get("investment") not in pack["investments"]:
                if ev.get("investment"):
                    _miss(errs, f"events.{name}.investment", f"게임 데이터에 없는 성장: {ev['investment']}", ev["investment"])
                else:
                    _err(errs, f"events.{name}.investment", "성장을 고르세요")
        elif e in ("first_all_true", "first_any_true"):
            key = "all" if e == "first_all_true" else "any"
            lst = ev.get(key)
            if not isinstance(lst, list) or not lst:
                _err(errs, f"events.{name}.{key}", "조건이 비어 있으면 항상 성공합니다: 하나 이상 넣으세요")
            else:
                for i, c in enumerate(lst):
                    _check_cond(c, pack, f"events.{name}.{key}[{i}]", errs)
        elif e == "condition":
            _check_cond(ev.get("cond"), pack, f"events.{name}.cond", errs)
        else:
            _err(errs, f"events.{name}.event", "first_invested · first_all_true · first_any_true · condition 중 하나")
    ms = d.get("metrics")
    if not isinstance(ms, list) or not ms:
        _err(errs, "metrics", "측정 항목을 하나 이상 정하세요")
        ms = []
    keys = set()
    for i, m in enumerate(ms):
        p = f"metrics[{i}]"
        if not isinstance(m, dict):
            _err(errs, p, "측정 항목은 객체")
            continue
        if not ID_RE.match(str(m.get("key", ""))) or m["key"] in keys:
            _err(errs, p + ".key", "서로 다른 영문 키")
        keys.add(m.get("key"))
        k = m.get("kind")
        if k not in METRIC_KINDS:
            _err(errs, p + ".kind", "측정 종류가 올바르지 않습니다")
            continue
        for ref in ("event", "start", "end"):
            if ref in m and m[ref] not in evs:
                _err(errs, f"{p}.{ref}", f"정의되지 않은 사건: {m[ref]}")
        if k in ("rate_by_deadline", "value_at", "shortage_rate") and "event" not in m and k != "value_at":
            _err(errs, p + ".event", "사건을 고르세요")
        if k in ("median_delay", "same_timestamp_rate") and not ("start" in m and "end" in m):
            _err(errs, p, "시작 사건과 끝 사건을 고르세요")
        clock = m.get("clock", "play_minutes")
        if clock not in CLOCKS:
            _err(errs, p + ".clock", "시간 기준: 누적 플레이 분 · 회차 진입 후 분 · 접속 횟수 · 다른 성장 뒤 분")
        if clock == "cycle_minutes" and not isinstance(m.get("cycle"), int):
            _err(errs, p + ".cycle", "회차 진입 후 시간은 회차 번호가 필요합니다")
        if clock == "since" and m.get("since") not in evs:
            _err(errs, p + ".since", "기준이 되는 사건을 고르세요")
        dl = m.get("deadline_inclusive")
        if k in ("rate_by_deadline", "value_at", "shortage_rate") and (
                isinstance(dl, bool) or not isinstance(dl, (int, float)) or dl <= 0):
            _err(errs, p + ".deadline_inclusive", "기한은 0보다 큰 수")
        if clock == "session" and dl is not None and (not isinstance(dl, int) or dl < 1):
            _err(errs, p + ".deadline_inclusive", "접속 횟수는 1 이상의 정수")
        unit = m.get("unit", "ratio")
        for b in ("min", "max"):
            v = m.get(b)
            if v is None:
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                _err(errs, f"{p}.{b}", "0 이상의 수")
            elif unit == "ratio" and v > 1:
                _err(errs, f"{p}.{b}", "비율은 0~100% 사이")
        if isinstance(m.get("min"), (int, float)) and isinstance(m.get("max"), (int, float)) and m["min"] > m["max"]:
            _err(errs, f"{p}.max", "최대가 최소보다 작습니다")
        if k == "value_at":
            if m.get("currency") and m["currency"] not in pack["currencies"] and not m.get("stat"):
                _miss(errs, p + ".currency", f"게임 데이터에 없는 재화: {m['currency']}", m["currency"])
            elif m.get("currency") not in pack["currencies"] and not m.get("stat"):
                _err(errs, p + ".currency", "재화 또는 능력치를 고르세요")
            elif m.get("stat") and not m.get("currency") and m["stat"] not in (pack.get("stats") or {}):
                _miss(errs, p + ".stat", f"게임 데이터에 없는 능력치: {m['stat']}", m["stat"])
            if m.get("currency") and m.get("stat"):
                _err(errs, p + ".currency", "재화와 능력치 중 하나만 고르세요")
        if k == "shortage_rate" and m.get("investment") is not None and m["investment"] not in pack["investments"]:
            _miss(errs, p + ".investment", f"게임 데이터에 없는 성장: {m['investment']}", m["investment"])
        if "window" in m and m["window"] not in ("entire_run", "deadline"):
            _err(errs, p + ".window", "entire_run 또는 deadline")
    if errs:
        raise CriteriaError(errs)
    return d


def is_empty_goal(doc):
    """빈 조건(사건이 모두 빈 조건) 기준인가: 서버·화면이 저장 전에 거절한다."""
    for ev in (doc.get("events") or {}).values():
        lst = ev.get("all") if ev.get("event") == "first_all_true" else ev.get("any") if ev.get("event") == "first_any_true" else [1]
        if lst:
            return False
    return True


# ====================================================================== 판정

def median(vals):
    v = sorted(vals)
    n = len(v)
    if not n:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def quantile(vals, q):
    """선형 보간 분위수(P10·P90 표시용)."""
    v = sorted(vals)
    if not v:
        return None
    if len(v) == 1:
        return v[0]
    x = q * (len(v) - 1)
    lo = int(math.floor(x))
    hi = min(len(v) - 1, lo + 1)
    return v[lo] + (v[hi] - v[lo]) * (x - lo)


def verdict(lo, hi, mn=None, mx=None, n=None):
    """가능한 범위 [lo, hi]를 기준 [mn, mx]와 비교. 경계 포함."""
    if n == 0 or lo is None:
        return "no_target"
    if mn is None and mx is None:
        return "measure"
    lo_ok = mn is None or lo >= mn - EPS
    hi_ok = mx is None or hi <= mx + EPS
    if lo_ok and hi_ok:
        return "in"
    if mn is not None and hi < mn - EPS:
        return "under"
    if mx is not None and lo > mx + EPS:
        return "over"
    return "hold"


def subject_of(R, crit):
    s = (crit.get("population") or {}).get("subject", "first_character")
    return R.main if s == "first_character" else s


def in_population(R, crit):
    pop = crit.get("population") or {}
    r = R.r
    if pop.get("empty"):                               # 화면 선택과 기준 대상의 교집합이 비었다
        return False
    if pop.get("cohorts") and r["cohort"] not in pop["cohorts"]:
        return False
    if pop.get("style") and pop["style"] != "any" and r.get("style", "standard") != pop["style"]:
        return False
    if pop.get("characters") and r["main"] not in pop["characters"]:
        return False
    if pop.get("groups") and r.get("group") not in pop["groups"]:
        return False
    if pop.get("cycle_entrants") and R.cycle_start(pop["cycle_entrants"]) is None:
        return False
    for iid in pop.get("completed") or []:
        if R.inv(R.actor_of(iid, R.main), iid)[2] is None:
            return False
    return True


class _Eval:
    """한 기준·한 기록 묶음의 사건 시각 캐시."""

    def __init__(self, crit, recs, pack):
        self.crit, self.pack = crit, pack
        self.R = [Rec(r, pack) if not isinstance(r, Rec) else r for r in recs]
        self.pop = [R for R in self.R if in_population(R, crit)]
        self._ev = {}
        self.gaps = set()
        conds = [(event_conds(e), bool(e.get("engine_view"))) for e in crit["events"].values()]
        for R in self.pop:                         # 사건 조건의 상태 재생을 기록마다 한 번 훑기로
            if R.has_trace():
                for v in (False, True):
                    warm(R, [c for c, vv in conds if vv == v], subject_of(R, crit), v)

    def ev_iv(self, R, name):
        key = (id(R), name)
        if key not in self._ev:
            e = self.crit["events"][name]
            self._ev[key] = intervals(R, event_conds(e), subject_of(R, self.crit), bool(e.get("engine_view")))
        return self._ev[key]

    def ev_time(self, R, name, after=0.0):
        return first_true(self.ev_iv(R, name), after)


def _deadline_abs(R, m, ev):
    """기한의 게임 시작 기준 시각과 사건 시각 기준점. (기한 절대 시각, 사건 탐색 시작, 상태) 상태: ok · not_entered · no_start."""
    clock = m.get("clock", "play_minutes")
    D = m.get("deadline_inclusive")
    if clock == "play_minutes":
        return (D if D is not None else INF), 0.0, "ok"
    if clock == "cycle_minutes":
        st = R.cycle_start(m["cycle"])
        if st is None:
            return None, None, "not_entered"
        return (st + D if D is not None else INF), st, "ok"
    if clock == "session":
        return (R.session_end(int(D)) if D is not None else INF), 0.0, "ok"
    if clock == "since":
        st = ev.ev_time(R, m["since"])
        if st is None:
            return None, None, "no_start"
        return (st + D if D is not None else INF), st, "ok"
    raise CriteriaError([{"path": "clock", "message": "시간 기준이 올바르지 않습니다"}])


def _rel(R, m, t, ev):
    clock = m.get("clock", "play_minutes")
    if t is None:
        return None
    if clock == "cycle_minutes":
        return t - R.cycle_start(m["cycle"])
    if clock == "since":
        return t - ev.ev_time(R, m["since"])
    if clock == "session":
        return R.session_of(t)
    return t


def _denominator(R, m, ev, status):
    d = m.get("denominator")
    if d is None:
        d = "entrants" if m.get("clock") == "cycle_minutes" else "eligible" if m.get("clock") == "since" else "starters"
    if d == "starters":
        return True
    if d == "assigned":
        a = (ev.crit.get("population") or {}).get("subject", "first_character")
        return a == "first_character" or R.main == a or a in (R.r.get("unlocks") or {})
    if d == "entrants":
        return status != "not_entered"
    if d == "eligible":
        return status not in ("not_entered", "no_start")
    return True


def eval_rate(ev, m):
    """기한 안 달성률: 대상별 성공·실패·미확인과 가능한 범위, 달성 시각 분위수, 미달 원인."""
    hold_mode = m.get("hold", "first")              # first: 한 번이라도 · at_deadline: 기한 시점에 유지
    rows = []
    for R in ev.pop:
        D, after, st = _deadline_abs(R, m, ev)
        if st != "ok":
            rows.append((R, st, None, None))
            continue
        iv = ev.ev_iv(R, m["event"])
        if hold_mode == "at_deadline":
            if R.end + EPS < D:                        # 기한 시점을 관측하지 못함: 마지막 상태를 미래로 늘리지 않는다
                rows.append((R, "unresolved", None, D))
                continue
            ok = held_at(iv, D)
            t = first_true(iv, after) if ok else None
        else:
            t = first_true(iv, after)
            ok = t is not None and t <= D + EPS
        if ok:
            rows.append((R, "achieved", t, D))
        elif R.end + EPS < D:
            rows.append((R, "unresolved", t, D))
        else:
            rows.append((R, "failed", t, D))
    tgt = [x for x in rows if _denominator(x[0], m, ev, x[1])]
    N = len(tgt)
    S = sum(1 for x in tgt if x[1] == "achieved")
    U = sum(1 for x in tgt if x[1] == "unresolved")
    lo, hi = (S / N, (S + U) / N) if N else (None, None)
    times = [_rel(x[0], m, x[2], ev) for x in tgt if x[1] == "achieved"]
    causes, detail = Counter(), Counter()
    short_cur = Counter()
    for R, st, _t, D in tgt:
        if st == "achieved":
            continue
        c = diagnose(R, ev.crit["events"][m["event"]], D, subject_of(R, ev.crit), st, ev.pack)
        causes[c["cause"]] += 1
        if c.get("investment"):
            detail[(c["cause"], c["investment"])] += 1
        for cur in c.get("short", {}):
            short_cur[cur] += 1
    excluded = Counter(x[1] for x in rows if not _denominator(x[0], m, ev, x[1]))
    v = verdict(lo, hi, m.get("min"), m.get("max"), N)
    src = _source_check(ev, m, tgt)
    # 관측 상태(사람 수): 달성 · 미달 · 미진입 · 대상 제외 · 관측 미완료. 기록 부족은 판정 전체가 보류된다.
    states = {"achieved": S, "failed": N - S - U, "unresolved": U,
              "not_entered": sum(1 for x in rows if x[1] == "not_entered"),
              "excluded": sum(n for k, n in excluded.items() if k != "not_entered"),
              "outside_population": len(ev.R) - len(ev.pop)}
    status = Counter({"achieved": S})
    for c, k in causes.items():
        status[CAUSE_TO_STATUS.get(c, "failed")] += k
    return {"key": m["key"], "kind": m["kind"], "n": N, "achieved": S, "unresolved": U, "failed": N - S - U,
            "source_check": src, "states": states,
            "status": {k: status[k] for k in COMMON_STATUS if status.get(k)},
            "lo": lo, "hi": hi, "value": lo if U == 0 else None, "verdict": v,
            "times": {"p10": quantile(times, 0.1), "p50": median(times), "p90": quantile(times, 0.9)},
            "causes": dict(causes), "cause_detail": [{"cause": k[0], "investment": k[1], "n": n}
                                                      for k, n in detail.most_common(8)],
            "short_currencies": dict(short_cur), "excluded": dict(excluded),
            "denominator": m.get("denominator") or ("entrants" if m.get("clock") == "cycle_minutes" else
                                                    "eligible" if m.get("clock") == "since" else "starters")}


def _source_check(ev, m, tgt):
    """게임 목표에서 가져온 사건이면, 엔진이 실행 중 기록한 그 목표의 최초 달성 시각과 사람별로 대조한다
    (조건을 고치지 않았다면 모두 같아야 한다. 고쳤다면 달라진 인원이 곧 조건 변경의 영향)."""
    e = ev.crit["events"].get(m["event"]) or {}
    gid = e.get("source_goal")
    if not gid:
        return None
    same = diff = missing = 0
    samples = []
    for R, _st, _t, _D in tgt:
        gt = R.r.get("goal_times")
        if gt is None or gid not in gt:
            missing += 1
            continue
        mine = ev.ev_time(R, m["event"])
        if (mine is None and gt[gid] is None) or (mine is not None and gt[gid] is not None and abs(mine - gt[gid]) <= 1e-3):
            same += 1
        else:
            diff += 1
            if len(samples) < 5:
                samples.append({"seed": R.r["seed"], "run": R.r["run"], "review": mine, "game": gt[gid]})
    return {"goal": gid, "compared": same + diff, "same": same, "different": diff, "missing": missing,
            "samples": samples}


def _delays(ev, m):
    """개인별 (끝 − 시작) 지연. 두 사건이 모두 관측된 사람만 값, 시작만 본 사람은 미완료(하한 = 관측 끝 − 시작)."""
    win = m.get("window", "entire_run")
    D = m.get("deadline_inclusive")
    done, incomplete, no_start = [], [], 0
    for R in ev.pop:
        a = ev.ev_time(R, m["start"])
        if a is None or (win == "deadline" and D is not None and a > D + EPS):
            no_start += 1
            continue
        b = ev.ev_time(R, m["end"], a)
        if b is not None and (win != "deadline" or D is None or b <= D + EPS):
            done.append(round(b - a, 4))
        else:
            limit = R.end if win != "deadline" or D is None else min(R.end, D)
            incomplete.append(max(0.0, limit - a))
    return done, incomplete, no_start


def eval_delay(ev, m):
    done, inc, no_start = _delays(ev, m)
    med = median(done)
    lo = median(done + inc) if done or inc else None
    hi = median(done + [INF] * len(inc)) if done or inc else None
    v = verdict(lo, hi, m.get("min"), m.get("max"), len(done) + len(inc))
    if hi == INF and v not in ("under", "no_target"):
        v = "hold" if v != "over" else v
    return {"key": m["key"], "kind": m["kind"], "n": len(done), "incomplete": len(inc), "no_start": no_start,
            "value": med, "lo": lo, "hi": None if hi == INF else hi, "verdict": v,
            "p10": quantile(done, 0.1), "p90": quantile(done, 0.9),
            "buckets": _buckets(done)}


def _buckets(vals):
    b = Counter()
    for x in vals:
        b["0" if x <= EPS else "1-10" if x <= 10 else "11-25" if x <= 25 else "26+"] += 1
    return {k: b.get(k, 0) for k in ("0", "1-10", "11-25", "26+")}


def eval_same(ev, m):
    done, inc, no_start = _delays(ev, m)
    Z = sum(1 for x in done if x <= EPS)
    B, U = len(done), len(inc)
    lo = Z / (B + U) if B + U else None
    hi = Z / B if B else (0.0 if U else None)
    v = verdict(lo, hi, m.get("min"), m.get("max"), B + U)
    return {"key": m["key"], "kind": m["kind"], "n": B, "same": Z, "incomplete": U, "no_start": no_start,
            "value": Z / B if B and not U else None, "lo": lo, "hi": hi, "verdict": v}


def eval_value(ev, m):
    """기한 시점 보유량·능력치 분포(관측 중인 사람만). 중앙값을 기준과 비교."""
    vals, unobs, not_entered = [], 0, 0
    for R in ev.pop:
        D, _after, st = _deadline_abs(R, m, ev)
        if st != "ok":
            not_entered += 1
            continue
        if R.end + EPS < D:
            unobs += 1
            continue
        if m.get("currency"):
            vals.append(R.balance(m["currency"], D))
        else:
            a = m.get("actor") or subject_of(R, ev.crit)
            key = json.dumps(["stat", a, m["stat"], m.get("lines"), m.get("scope")], ensure_ascii=False)
            v = R.value_at(key, lambda st, a=a: _stat(st, a, m["stat"], m.get("lines"), m.get("scope")), D)
            if v is None:                              # 그 시각 이전 판정 시점이 없음: 0으로 바꾸지 않고 판단 보류
                unobs += 1
                continue
            vals.append(v)
    med = median(vals)
    v = verdict(med, med, m.get("min"), m.get("max"), len(vals)) if not unobs else (
        "hold" if vals else "no_target")
    lo = min(vals) if vals else None
    hi = max(vals) if vals else None
    return {"key": m["key"], "kind": m["kind"], "n": len(vals), "unresolved": unobs, "value": med,
            "lo": med, "hi": med, "min_value": lo, "max_value": hi, "verdict": v,
            "states": {"observed": len(vals), "unresolved": unobs, "not_entered": not_entered,
                       "outside_population": len(ev.R) - len(ev.pop)},
            "value_unit": ("currency", m["currency"]) if m.get("currency") else ("stat", m.get("stat")),
            "mean": (sum(vals) / len(vals)) if vals else None,
            "p10": quantile(vals, 0.1), "p90": quantile(vals, 0.9),
            "zero": sum(1 for x in vals if x == 0)}


def eval_shortage(ev, m):
    """기한까지 사건을 못 이룬 대상 중 '비용 부족'이 첫 원인인 비율(허용 부족률과 비교). 분모 = 대상 인원."""
    r = eval_rate(ev, {**m, "kind": "rate_by_deadline"})
    n = r["n"]
    k = r["causes"].get("cost_short", 0)
    cur = m.get("currency")
    if cur:
        k = r["short_currencies"].get(cur, 0)
    U = r["unresolved"]
    lo = k / n if n else None
    hi = (k + U) / n if n else None
    v = verdict(lo, hi, m.get("min"), m.get("max"), n)          # 판정 분모는 기존대로 대상 인원
    locked = sum(r["causes"].get(c, 0) for c in LOCKED_CAUSES)
    nu = n - locked                                              # 기한까지 해금된(또는 이미 이룬) 대상
    return {"key": m["key"], "kind": m["kind"], "n": n, "short": k, "unresolved": U, "lo": lo,
            "hi": hi, "value": lo if not U else None, "verdict": v, "causes": r["causes"],
            "short_currencies": r["short_currencies"], "states": r["states"],
            "unlocked": nu, "locked": locked,
            "rate_all": {"num": k, "den": n, "lo": lo, "hi": hi},
            "rate_unlocked": {"num": k, "den": nu, "lo": k / nu if nu else None,
                              "hi": (k + U) / nu if nu else None},
            "formula": "비용 부족률 = 기한까지 사건을 못 이룬 사람 중 첫 막힌 단계가 「비용 부족」인 사람 ÷ 대상 인원"
                       "(해금자 기준은 ÷ 기한까지 해금된 대상 인원). 이미 산 사람은 이후 잔고가 모자라도 부족으로 세지 않음."}


LOCKED_CAUSES = ("prereq", "not_entered", "entered_late", "actor_not_joined")


def _needs_trace(crit, m):
    """이 지표가 쓰는 조건 중 상태 기록이 있어야 판정할 수 있는 조건 종류."""
    out = []
    for k in ("event", "start", "end", "since"):
        e = (crit.get("events") or {}).get(m.get(k))
        if e:
            for p in trace_parts(event_conds(e)):
                for leaf in _flatten_any(p):
                    if leaf["type"] not in out:
                        out.append(leaf["type"])
    if m.get("kind") == "value_at" and m.get("stat"):
        out.append("stat")
    return out


def _flatten_any(c):
    if c["type"] in ("all", "any"):
        return [x for y in c["of"] for x in _flatten_any(y)]
    return [c]


def _metric_refs(m):
    return [m[k] for k in ("event", "start", "end", "since") if m.get(k)]


def evaluate_candidate(crit, recs, pack):
    """후보 하나의 게임 데이터로 독립 검사·판정한다. 그 후보에 없는 성장·재화 등을 가리키는 측정 항목은
    「해당 없음」(0%가 아님)으로 두고 나머지는 판정한다. 없는 항목이 아닌 오류(값·형식)는 CriteriaError 그대로."""
    try:
        validate(crit, pack)
        return evaluate(crit, recs, pack)
    except CriteriaError as e:
        real = [x for x in e.errors if x.get("code") != "missing_ref"]
        if real:
            raise
        miss = e.errors
    bad_ev, bad_m, whole = {}, {}, []
    for x in miss:
        path = x["path"]
        if path.startswith("events."):
            bad_ev.setdefault(path.split(".")[1], []).append(x)
        elif path.startswith("metrics["):
            bad_m.setdefault(int(path[8:path.index("]")]), []).append(x)
        else:
            whole.append(x)
    ms = crit.get("metrics") or []
    na = {}
    for i, m in enumerate(ms):
        why = list(bad_m.get(i, [])) + [y for r in _metric_refs(m) for y in bad_ev.get(r, [])]
        if whole or why:
            na[i] = whole + why
    keep = [m for i, m in enumerate(ms) if i not in na]
    res = None
    if keep:
        used = {r for m in keep for r in _metric_refs(m)}
        sub = {**crit, "metrics": keep, "events": {k: v for k, v in (crit.get("events") or {}).items() if k in used}}
        res = evaluate(sub, recs, pack)
    by_key = {m["key"]: m for m in (res["metrics"] if res else [])}
    out = []
    for i, m in enumerate(ms):
        if i in na:
            refs = sorted({str(y.get("ref")) for y in na[i]})
            out.append({"key": m.get("key"), "kind": m.get("kind"), "label": m.get("label") or m.get("key"),
                        "required": bool(m.get("required", True)), "min": m.get("min"), "max": m.get("max"),
                        "unit": m.get("unit", "ratio"), "clock": m.get("clock", "play_minutes"),
                        "deadline": m.get("deadline_inclusive"), "cycle": m.get("cycle"),
                        "n": None, "value": None, "lo": None, "hi": None, "verdict": "not_applicable",
                        "verdict_label": VERDICT_LABEL["not_applicable"], "not_applicable": refs,
                        "reason": "이 후보의 게임 데이터에 없는 항목: " + ", ".join(refs)
                                  + " (이 후보에서는 해당 없음 · 0%와 다름)"})
        else:
            out.append(by_key[m["key"]])
    if res is None:
        res = {"criteria": crit.get("id"), "revision": crit.get("revision"), "label": crit.get("label"),
               "population": None, "overall": "not_applicable", "overall_label": "해당 없음"}
    res = {**res, "metrics": out, "not_applicable": sorted({str(y.get("ref")) for v in na.values() for y in v})}
    return res


def evaluate(crit, recs, pack):
    """기준 하나를 기록 묶음으로 판정한다. 기록만 읽는다(상태·원장을 바꾸지 않는다)."""
    crit = validate(crit, pack)
    ev = _Eval(crit, recs, pack)
    out = []
    fn = {"rate_by_deadline": eval_rate, "median_delay": eval_delay, "same_timestamp_rate": eval_same,
          "value_at": eval_value, "shortage_rate": eval_shortage}
    for m in crit["metrics"]:
        try:
            res = fn[m["kind"]](ev, m)
        except RecordGap as g:
            res = {"key": m["key"], "kind": m["kind"], "n": None, "value": None, "lo": None, "hi": None,
                   "verdict": "hold", "needs_rerun": True, "missing": _needs_trace(crit, m),
                   "reason": "기록 부족: 이 실행에는 조건 판정용 상태 기록이 없습니다. 같은 조건으로 다시 실행하면 판정할 수 있어요."}
        res.update({"label": m.get("label") or m["key"], "required": bool(m.get("required", True)),
                    "min": m.get("min"), "max": m.get("max"), "unit": m.get("unit", "ratio"),
                    "clock": m.get("clock", "play_minutes"), "deadline": m.get("deadline_inclusive"),
                    "cycle": m.get("cycle"), "verdict_label": VERDICT_LABEL[res["verdict"]]})
        out.append(res)
    req = [x for x in out if x["required"] and x["verdict"] != "measure"]
    if not ev.pop:
        overall = "no_target"
    elif any(x["verdict"] in ("under", "over") for x in req):
        overall = "out"
    elif all(x["verdict"] == "in" for x in req) and req:
        overall = "in"
    elif not req:
        overall = "measure"
    else:
        overall = "hold"
    return {"criteria": crit.get("id"), "revision": crit.get("revision"), "label": crit["label"],
            "population": len(ev.pop), "metrics": out, "overall": overall,
            "overall_label": {"out": "벗어남", "in": "기준 안", "hold": "판단 보류", "no_target": "대상 없음",
                              "measure": "측정만"}[overall]}


# ---------------------------------------------------------------- 늦은 원인

def _flatten(cond):
    if cond["type"] == "all":
        out = []
        for c in cond["of"]:
            out += _flatten(c)
        return out
    return [cond]


def _invs_of(cond, pack):
    """조건이 기대는 성장(대안 묶음은 목록)."""
    t = cond["type"]
    if t in ("invested", "investable", "mod_equipped"):
        return [cond["investment"]]
    if t == "any":
        out = []
        for c in cond["of"]:
            out += _invs_of(c, pack)
        return out
    if t == "cost_ready" and cond.get("investment"):
        return [cond["investment"]]
    if t == "build":
        bd = (pack.get("builds") or {}).get(cond["build"]) or {}
        return [c["investment"] for c in bd.get("practical", []) if c.get("type") == "invested"]
    return []


EQUIP_TYPES = ("mod_equipped", "equipped_action", "build")


def shortage(R, iids, actor, D, pack):
    """기한 D 시점 잔고로 본 비용 부족. 대안(여러 성장 중 하나)이면 하나라도 살 수 있으면 부족이 아니고,
    모두 모자라면 공통 부족 재화(가장 적게 모자란 양)와 대안별 부족을 돌려준다. 비용을 합산하지 않는다."""
    per = {}
    for iid in iids:
        cost = (pack["investments"].get(iid) or {}).get("cost", {})
        per[iid] = {c: n - R.balance(c, D) for c, n in cost.items() if n > 0 and R.balance(c, D) < n}
    if not per or any(not v for v in per.values()):
        return {}, per
    common = set.intersection(*(set(v) for v in per.values()))
    return {c: min(v[c] for v in per.values()) for c in sorted(common)}, per


def diagnose(R, event, D, subject, status, pack):
    """기한까지 사건을 못 이룬 한 사람의 첫 막힌 단계: 미진입 → 관측 끝 → 선행 미해금 → 비용 부족 → 지출 보류 → 미장착 → 능력치.
    「미장착」은 장착 조건(개조·기술·조합)에서 성장을 이미 샀을 때만이다. 비용 확보 조건이 막혔으면 비용 부족으로 본다."""
    if status == "not_entered":
        return {"cause": "not_entered"}
    if status == "unresolved":
        return {"cause": "unobserved"}
    if status == "no_start":
        return {"cause": "condition"}
    view = bool(event.get("engine_view"))
    cond = event_conds(event)
    for c in _flatten(cond):
        cyc = c.get("cycle") if c["type"] in ("earned", "balance", "milestone", "cycle_entered", "in_cycle") else (
            c.get("min") if c["type"] == "cycle" else None)
        if isinstance(cyc, int) and cyc > 1:          # 회차 조건: 미진입과 기한 뒤 진입을 먼저 가른다
            st = R.cycle_start(cyc)
            if st is None:
                return {"cause": "not_entered", "cycle": cyc}
            if st > D + EPS:
                return {"cause": "entered_late", "cycle": cyc, "entered": st}
        if c["type"] in ("in_cycle", "on_main"):
            continue
        iv = intervals(R, c, subject, view)
        t0 = first_true(iv)
        if held_at(iv, D) or (t0 is not None and t0 <= D + EPS):
            continue
        iids = _invs_of(c, pack)
        if not iids:
            return {"cause": "stat_short" if c["type"] in ("stat", "gear_tier", "level", "item_level") else "condition",
                    "cond": c["type"]}
        who = lambda i: c.get("actor") or (subject if view else R.actor_of(i, subject))
        actor = who(iids[0])
        done = [i for i in iids if by(R.inv(who(i), i)[2], D)]
        if done and c["type"] in EQUIP_TYPES:
            return {"cause": "not_equipped", "investment": done[0]}
        if done:
            continue                                  # 이미 샀다: 다음 조건으로(비용 없이 얻은 경우 포함)
        open_ = [i for i in iids if by(R.inv(who(i), i)[0], D)]
        if not open_:
            joined = (R.r.get("unlocks") or {}).get(actor) if actor else None
            if actor and actor != R.main and not by(joined, D):   # 그 캐릭터가 아직 합류하지 않음(선행 미해금과 다름)
                return {"cause": "actor_not_joined", "investment": iids[0], "actor": actor, "joined": joined}
            return {"cause": "prereq", "investment": iids[0],
                    "requires": [x for x in (pack["investments"][iids[0]].get("requires") or [])][:4]}
        short, per = shortage(R, open_, actor, D, pack)
        if short or (per and all(per.values())):
            return {"cause": "cost_short", "investment": open_[0], "short": short, "alts": per if len(per) > 1 else None}
        hold = {k: t for i in open_ for k, t in (R.r.get("holds", {}).get(i) or {}).items() if t <= D + EPS}
        return {"cause": "withheld", "investment": open_[0], "holds": hold}
    return {"cause": "condition"}


# ====================================================================== 재화 관리표

def _observed(recs, T, clock="play_minutes", cycle=None):
    """시각 T에 관측 중인 사람과 그 사람의 축 원점. cycle_minutes면 그 회차 진입자만, T는 진입 후 분."""
    out = []
    for R in recs:
        o = 0.0
        if clock == "cycle_minutes":
            o = R.cycle_start(cycle)
            if o is None:
                continue
        if R.end + EPS >= o + T:
            out.append((R, o))
    return out


def _cyc(clock, cycle):
    return cycle if clock == "cycle_minutes" else None


def wallet(recs, pack, T, clock="play_minutes", cycle=None, crit=None, event=None):
    """재화 관리표: 시각 T까지(포함, 같은 시각 거래 모두) 1인 평균 획득·소비·잔량, 잔고 0인 인원, 거래가 없던 인원,
    부족 인원(선택 기준 사건을 못 이룬 사람 중 이 재화가 비용 부족 원인). 분모는 T까지 관측된 사람.
    회차 기준이면 그 회차 ID의 거래만 합계에 넣고, 앞 회차에서 넘어온 양은 기초 재고(opening)로 따로 보인다."""
    Rs = [Rec(r, pack) if not isinstance(r, Rec) else r for r in recs]
    obs = _observed(Rs, T, clock, cycle)
    n = len(obs)
    cy = _cyc(clock, cycle)
    short = Counter()
    short_n = 0
    if crit and event:
        ev = _Eval(crit, [R for R, _o in obs], pack)
        for R, o in obs:
            if not in_population(R, crit):
                continue
            t = ev.ev_time(R, event, o)
            if t is not None and t <= o + T + EPS:
                continue
            c = diagnose(R, crit["events"][event], o + T, subject_of(R, crit), "failed", pack)
            if c["cause"] == "cost_short":
                short_n += 1
                for cur in c.get("short") or {}:
                    short[cur] += 1
    rows = []
    for cur, cd in pack["currencies"].items():
        tot = Counter()
        zero, no_trade, bals, opens = 0, 0, [], 0
        for R, o in obs:
            x = R.totals(cur, o + T, cyc=cy)
            tot.update({k: v for k, v in x.items() if k not in ("bal", "open")})
            opens += x["open"]
            bals.append(x["bal"])
            zero += x["bal"] == 0
            no_trade += not (x["in"] or x["out"] or x["xin"] or x["xout"])
        kind = cd.get("kind") or ("progress" if cd.get("spendable") is False else "currency")
        rows.append({"currency": cur, "name": cd.get("name", cur), "kind": kind, "origin": cd.get("origin"),
                     "earned": tot["in"] / n if n else None, "spent": tot["out"] / n if n else None,
                     "exchange_in": tot["xin"] / n if n else None, "exchange_out": tot["xout"] / n if n else None,
                     "overflow": tot["over"] / n if n else None,
                     "opening": (opens / n) if n and cy is not None else None,
                     "balance": (sum(bals) / n) if n else None, "zero": zero, "no_trade": no_trade,
                     "holders": n - zero, "short": short.get(cur, 0), "spendable": kind != "progress"})
    return {"T": T, "clock": clock, "cycle": cycle, "observed": n, "population": len(Rs),
            "short_people": short_n, "rows": rows}


def first_short_of(R, cur, clock="play_minutes", cycle=None):
    """첫 부족 시각(축 기준). 회차 기준이면 그 회차 안에서 처음 본 부족(앞 회차의 부족을 쓰지 않는다).
    기록이 없으면 RecordGap."""
    if clock == "cycle_minutes":
        fsc = R.r.get("first_short_cyc")
        if fsc is None:
            raise RecordGap("first_short_cyc")
        t = (fsc.get(str(cycle)) or {}).get(cur)
        return None if t is None else t - R.cycle_start(cycle)
    return (R.r.get("first_short") or {}).get(cur)


def wallet_detail(recs, pack, cur, T, clock="play_minutes", cycle=None, crit=None, event=None, step=None):
    """재화 상세: 누적·시간당 생산·소비, 잔고 분위수, 지급처·사용처(1인 평균, 실제 수령 횟수), 첫 부족 시각, 지연된 성장,
    시간 그래프(각 시점 관측 중인 사람의 누적 획득·누적 소비·잔고 평균, 선택 시각 T를 반드시 포함)."""
    Rs = [Rec(r, pack) if not isinstance(r, Rec) else r for r in recs]
    obs = _observed(Rs, T, clock, cycle)
    n = len(obs)
    cy = _cyc(clock, cycle)
    src, snk, src_n, snk_n = Counter(), Counter(), Counter(), Counter()
    bals, first_short, opens = [], [], 0
    fs_gap = False
    tot = Counter()
    delayed = Counter()
    no_trade = 0
    for R, o in obs:
        x = R.totals(cur, o + T, cyc=cy)
        tot.update({k: v for k, v in x.items() if k not in ("bal", "open")})
        opens += x["open"]
        bals.append(x["bal"])
        no_trade += not (x["in"] or x["out"] or x["xin"] or x["xout"])
        for tt, k, _c, q, who, rcy in R.rows(cur):
            if tt > o + T + EPS:
                break
            if cy is not None and rcy is not None and rcy < cy:
                continue
            if k == "in":
                src[who] += q
                src_n[who] += 1
            elif k == "out":
                snk[who] += q
                snk_n[who] += 1
            elif k in ("xin", "xout"):
                (src if k == "xin" else snk)[EXCHANGE_SRC] += q
        try:
            fs = first_short_of(R, cur, clock, cycle)
        except RecordGap:
            fs_gap = True
            fs = None
        if fs is not None and fs <= T + EPS:
            first_short.append(fs)
        # 지연된 성장: T 시점에 선행 조건은 갖췄지만 이 재화가 모자라 아직 못 산 대상 캐릭터의 성장
        subj = R.main
        for iid, v in (R.r["inv"].get(subj) or {}).items():
            pm, _ok, done = v
            need = (pack["investments"].get(iid) or {}).get("cost", {}).get(cur, 0)
            if need and pm is not None and pm <= o + T + EPS and (done is None or done > o + T + EPS) and x["bal"] < need:
                delayed[iid] += 1
    cd = pack["currencies"][cur]
    hours = T / 60.0 if T > EPS else None           # 0분: 시간당 환산 불가(극소값으로 나누지 않는다)
    out = {"currency": cur, "name": cd.get("name", cur), "kind": cd.get("kind"), "origin": cd.get("origin"),
           "role": cd.get("role"), "T": T, "clock": clock, "cycle": cycle, "observed": n,
           "earned": tot["in"] / n if n else None, "spent": tot["out"] / n if n else None,
           "opening": opens / n if n and cy is not None else None,
           "balance": sum(bals) / n if n else None,
           "earned_per_hour": tot["in"] / n / hours if n and hours else None,
           "spent_per_hour": tot["out"] / n / hours if n and hours else None,
           "per_hour_note": None if hours else "0분: 시간당 환산은 시간이 지난 뒤부터 계산해요(지급·소비량은 그대로 표시)",
           "p10": quantile(bals, 0.1), "p50": median(bals), "p90": quantile(bals, 0.9),
           "zero": sum(1 for b in bals if b == 0), "no_trade": no_trade,
           "overflow": tot["over"] / n if n else None,
           "sources": [{"id": k, "per_player": v / n, "times": src_n[k] / n} for k, v in src.most_common()] if n else [],
           "sinks": [{"id": k, "per_player": v / n, "times": snk_n[k] / n} for k, v in snk.most_common()] if n else [],
           "first_short": {"n": len(first_short), "p50": median(first_short), "missing_record": fs_gap,
                           "basis": "cycle" if cy is not None else "play"},
           "delayed": [{"investment": k, "n": v} for k, v in delayed.most_common(8)],
           "uses": [{"investment": i, "cost": inv["cost"][cur]} for i, inv in pack["investments"].items()
                    if inv.get("cost", {}).get(cur)][:30]}
    if crit and event:
        w = wallet(recs, pack, T, clock, cycle, crit, event)
        out["short"] = next((r["short"] for r in w["rows"] if r["currency"] == cur), 0)
    out["series"] = wallet_series(Rs, cur, clock, cycle, max(T, 1), step, must=T)
    return out


def wallet_series(Rs, cur, clock="play_minutes", cycle=None, until=None, step=None, must=None):
    """시간 그래프 점: 각 시점에 관측 중인 사람의 누적 획득·누적 소비·잔고를 각자 계산한 뒤 평균한다.
    관측 인원이 바뀌는 구간의 평균을 이어 더하지 않는다(각 점은 그 시점 관측자만의 평균). 잔고는 거래가 있을 때만
    바뀌므로 화면은 계단형으로 그린다(점과 점 사이를 직선으로 잇지 않는다). must: 반드시 넣을 시각(선택 시각 T)."""
    if until is None:
        until = max((R.end for R in Rs), default=0)
    cy = _cyc(clock, cycle)
    horizon = max([R.end - ((R.cycle_start(cycle) or 0) if clock == "cycle_minutes" else 0) for R in Rs] + [until])
    step = step or max(1, int(math.ceil(horizon / 240)))
    grid = []
    t = 0.0
    while t <= horizon + EPS:
        grid.append(round(t, 4))
        t += step
    if must is not None and must <= horizon + EPS:
        grid.append(round(float(must), 4))
    pts = []
    for t in sorted(set(grid)):
        obs = _observed(Rs, t, clock, cycle)
        n = len(obs)
        if not n:
            break
        e = s = b = 0
        for R, o in obs:
            x = R.totals(cur, o + t, cyc=cy)
            e += x["in"]
            s += x["out"]
            b += x["bal"]
        pts.append([round(t, 2), round(e / n, 4), round(s / n, 4), round(b / n, 4), n])
    return {"step": step, "points": pts, "shape": "step"}


def ledger_check(rec, pack=None):
    """원장 검산: 재화마다 종료 잔고 = 시작 + 실제 획득 + 환전 유입 − 실제 소비 − 환전 유출. 넘친 양은 따로.
    (재화 → {opening, in, xin, out, xout, over, end, final, ok})."""
    out = {}
    curs = set(rec["opening"]) | set(rec["final"]) | {x[2] for x in rec["ledger"]}
    over = Counter()
    for _t, c, q in rec.get("overflow") or []:
        over[c] += q
    for cur in sorted(curs):
        t = Counter()
        for _tt, k, c, q, _w, _cy in rec["ledger"]:
            if c == cur:
                t[k] += q
        op = rec["opening"].get(cur, 0)
        end = op + t["in"] + t["xin"] - t["out"] - t["xout"]
        fin = rec["final"].get(cur, 0)
        out[cur] = {"opening": op, "in": t["in"], "xin": t["xin"], "out": t["out"], "xout": t["xout"],
                    "over": t["over"] + over[cur], "end": end, "final": fin, "ok": end == fin}
    return out


def cost_history(recs, pack, iid, T, clock="play_minutes", cycle=None, subject=None):
    """한 성장의 비용 이력을 단계별로 나눈다(T까지, 포함).
    ① T 시점 재고 ② 비용 최초 확보(같은 시각 안의 순간 포함) ③ 선행 조건까지 갖춘 최초 투자 가능(엔진 기록)
    ④ 실제 투자 ⑤ 투자 직후 남은 재고 ⑥ 선행은 갖췄는데 비용이 모자라 기다린 이력.
    비용 없는 성장·비용을 내지 않고 얻은 경우(대체 획득)는 따로 센다."""
    Rs = [Rec(r, pack) if not isinstance(r, Rec) else r for r in recs]
    inv = pack["investments"].get(iid)
    if not inv:
        raise CriteriaError([{"path": "investment", "message": f"게임 데이터에 없는 성장: {iid}"}])
    cost = {c: n for c, n in (inv.get("cost") or {}).items() if n > 0}
    obs = _observed(Rs, T, clock, cycle)
    c = Counter()
    after, bal_now, waits = [], Counter(), []
    for R, o in obs:
        D = o + T
        a = inv.get("actor") or subject or R.main
        pm, ok, done = R.inv(a, iid)
        c["observed"] += 1
        c["prereq"] += pm is not None and pm <= D + EPS
        if cost:
            t2 = first_true(R.cost_iv(cost), o if clock == "cycle_minutes" else 0.0)
            c["secured"] += t2 is not None and t2 <= D + EPS
        c["investable"] += ok is not None and ok <= D + EPS
        if done is not None and done <= D + EPS:
            c["invested"] += 1
            paid = [x for x in R.paid(iid) if abs(x[0] - done) <= EPS]
            if not cost:
                c["free_cost"] += 1
            elif paid:
                c["paid"] += 1
                # 투자 직후 재고: 그 투자 지불 행까지 처리한 잔고
                for cur in cost:
                    bal = R.r["opening"].get(cur, 0)
                    last = max(i for i, x in enumerate(R.r["ledger"]) if x[1] == "out" and x[4] == iid and x[2] == cur)
                    for x in R.r["ledger"][:last + 1]:
                        if x[2] == cur:
                            bal += x[3] if x[1] in ("in", "xin") else -x[3] if x[1] in ("out", "xout") else 0
                    after.append((cur, bal))
            else:
                c["alt_acquired"] += 1
        if pm is not None and pm <= D + EPS and (ok is None or ok > pm + EPS):
            c["waited"] += 1
            waits.append(min(ok if ok is not None else D, D) - pm)
            if ok is None or ok > D + EPS:
                c["short_at_T"] += 1
        for cur in cost:
            bal_now[cur] += R.balance(cur, D)
    n = c["observed"]
    aft = defaultdict(list)
    for cur, b in after:
        aft[cur].append(b)
    return {"investment": iid, "name": inv.get("name", iid), "cost": cost, "T": T, "clock": clock, "cycle": cycle,
            "observed": n, "prereq": c["prereq"], "secured": c["secured"] if cost else None,
            "investable": c["investable"], "invested": c["invested"], "paid": c["paid"], "free_cost": c["free_cost"],
            "alt_acquired": c["alt_acquired"], "waited": c["waited"], "short_at_T": c["short_at_T"],
            "wait_p50": median(waits), "balance_now": {k: v / n for k, v in bal_now.items()} if n else {},
            "balance_after": {k: {"mean": sum(v) / len(v), "zero": sum(1 for x in v if x == 0)} for k, v in aft.items()}}


def effect_stages(recs, pack, iid, T, clock="play_minutes", cycle=None):
    """새 성장의 효과가 실제로 생겼는지 구매 전후 상태 변화로 센다(T까지, 포함). 최종 상태에 있다는 이유만으로 세지 않는다.
    단계: 구매 → 능력치 실제 증가 / 기술 신규 습득 / 변형 해금 → 변형 장착 → 사용 기회 → 사용 → 효과(연계 성공)."""
    Rs = [Rec(r, pack) if not isinstance(r, Rec) else r for r in recs]
    inv = pack["investments"].get(iid) or {}
    kind = (inv.get("design") or {}).get("kind") or (
        "variant" if (inv.get("mod") or {}).get("kind") == "variant" else
        "learn" if inv.get("teaches") else "stat" if inv.get("effects") else "consume")
    stats = {e.get("stat") for e in inv.get("effects") or [] if isinstance(e, dict)}
    teach = set(inv.get("teaches") or [])
    c = Counter()
    for R, o in _observed(Rs, T, clock, cycle):
        D = o + T
        c["observed"] += 1
        a = inv.get("actor") or R.main
        done = R.inv(a, iid)[2]
        learned = (R.r.get("learned") or {}).get(a) or {}
        # 기한까지 모두 배웠는데 새 성장 구매 시각보다 먼저(또는 사지 않고) 배운 사람 = 기존 성장·시작 기술로 이미 가짐
        if teach and all(by(learned.get(x), D) for x in teach) and (
                done is None or any(learned[x] < done - EPS for x in teach)):
            c["already_had"] += 1
        if not by(done, D):
            continue
        c["bought"] += 1
        if stats:
            if any(abs(t - done) <= EPS and aa == a and st in stats for t, aa, st, _ln, _v in R.r.get("stats") or []):
                c["stat_up"] += 1
        if teach:
            new = [x for x in teach if learned.get(x) is not None and abs(learned[x] - done) <= EPS]
            c["learned_new"] += bool(new)
            if not new:
                c["learned_dup"] += 1                 # 샀지만 이미 배운 기술이라 바뀐 것이 없음
            eq = any(t >= done - EPS and t <= D + EPS and aa == a and (set(acts) | ({var} if var else set())) & teach
                     for t, aa, acts, var in R.r.get("loadouts") or [])
            c["equipped"] += eq
        if kind == "variant":
            c["variant_unlocked"] += 1
            if any(m == iid and aa == a and t >= done - EPS and t <= D + EPS for t, aa, _g, m in R.r.get("mods") or []):
                c["equipped"] += 1
            post = [x for x in ((R.r.get("post") or {}).get(f"{a}|{iid}") or []) if len(x) >= 6 and x[5] <= D + EPS]
            if any(x[0] > 0 for x in post):
                c["opportunity"] += 1
            if any(x[1] > 0 for x in post):
                c["used"] += 1
            if any(x[2] > 0 for x in post):
                c["effect"] += 1
    labels = {"bought": "구매 완료", "stat_up": "능력치 실제 증가", "learned_new": "기술 신규 습득",
              "learned_dup": "샀지만 이미 배운 기술", "already_had": "기한 전 이미 배운 사람(기존 성장·시작 기술)",
              "variant_unlocked": "변형 해금", "equipped": "장착", "opportunity": "사용 기회 발생", "used": "실제 사용",
              "effect": "효과 발생(연계 성공)"}
    stages = {"stat": ["bought", "stat_up"], "learn": ["bought", "learned_new", "learned_dup", "equipped", "already_had"],
              "variant": ["bought", "variant_unlocked", "equipped", "opportunity", "used", "effect"],
              "consume": ["bought"]}.get(kind, ["bought"])
    applied = {"stat": c["stat_up"], "learn": c["learned_new"], "variant": c["equipped"]}.get(kind)
    notes = []
    if teach and c["already_had"]:
        notes.append(f"가르치는 기술을 이미 배운 사람 {c['already_had']}명: 기존 성장·시작 기술과 효과가 겹칩니다. "
                     "이미 배운 캐릭터는 이 성장을 사지 않습니다(사도 바뀌는 것이 없음).")
    if kind == "learn":
        notes.append("기술 사용 횟수는 기록하지 않아 「사용 기회·사용」 단계는 계산하지 않습니다(장착까지).")
    return {"investment": iid, "kind": kind, "T": T, "clock": clock, "cycle": cycle, "observed": c["observed"],
            "stages": [{"key": k, "label": labels[k], "n": c[k]} for k in stages], "applied": applied,
            "notes": notes}


# ====================================================================== 새 성장 비용 가늠

def control_spans(R, actor, until):
    """actor를 조작한 구간 [(시작, 끝)] (until까지). 조작 이력이 없는 이전 기록이면 None."""
    ctl = R.r.get("controls")
    if ctl is None:
        return None
    out = []
    for i, (t, c) in enumerate(ctl):
        if t > until + EPS:
            break
        if c == actor:
            nxt = ctl[i + 1][0] if i + 1 < len(ctl) else INF
            out.append((t, min(nxt, until)))
    return out


def unlock_state(R, unlock, tT, subject=None):
    """새 성장이 시각 tT까지 그 사람에게 열렸는가(엔진 해금 조건과 같은 순서). None = 열림, 아니면 잠긴 이유.
    전용 캐릭터는 첫 캐릭터가 아니라 실제로 합류·조작한 캐릭터로 본다: 합류 → 해금 회차 진입 → 그 캐릭터의 선행 성장 →
    그 뒤(tT까지) 그 캐릭터를 조작한 적이 있는가(엔진은 조작 중인 캐릭터의 성장만 산다)."""
    u_actor, u_req, u_cyc = unlock.get("actor"), list(unlock.get("requires") or []), unlock.get("cycle")
    subj = u_actor or subject or R.main
    ready = 0.0
    if u_actor:
        joined = (R.r.get("unlocks") or {}).get(u_actor)
        if not by(joined, tT):
            return "actor_not_joined"
        ready = max(ready, joined)
    if u_cyc:
        cs = R.cycle_start(u_cyc)
        if not by(cs, tT):
            return "cycle"
        ready = max(ready, cs)
    for q in u_req:
        d = R.inv(R.actor_of(q, subj), q)[2]
        if not by(d, tT):
            return "prereq"                           # 그 캐릭터의 선행 성장(캐릭터 범위면 그 캐릭터가 끝냈는가)
        ready = max(ready, d)
    if u_actor:
        spans = control_spans(R, u_actor, tT)
        if spans is None:                             # 조작 이력 없는 이전 기록: 첫 캐릭터로만 근사
            return "approx" if R.main == u_actor else "character"
        party = unlock.get("party") and any(u_actor in cs for t, cs in (R.r.get("companions") or []) if t <= tT + EPS)
        if not party and not any(b >= ready - EPS and a <= tT + EPS for a, b in spans):
            return "not_controlled"
    return None


def price_check(recs, pack, T, cost, eligible_event=None, crit=None, protect=(), subject=None, clock="play_minutes",
                cycle=None, unlock=None):
    """시각 T에 각자 실제 재고로 새 성장 비용을 낼 수 있는 사람 수를 깔때기로 센다.
    전체 → 플레이 그룹 등 대상 → 캐릭터 → 회차 → 선행 성장 → 해금 → 지킬 비용 차감 → 모든 재화 동시 충족 → 구매 가능.
    사용 가능량 = max(0, 잔고 − 아직 끝내지 않은 보호 성장 비용 합). 이미 끝낸 성장(0분 완료 포함)은 다시 빼지 않는다.
    해금되지 않은 사람은 비율의 분모에서 빼고(해금자 기준), 전체 기준 비율도 함께 준다."""
    Rs = [Rec(r, pack) if not isinstance(r, Rec) else r for r in recs]
    ev = _Eval(crit, Rs, pack) if crit else None
    unlock = unlock or {}
    u_actor, u_req, u_cyc = unlock.get("actor"), list(unlock.get("requires") or []), unlock.get("cycle")
    f = Counter()
    locked = Counter()
    elig, pot = [], []
    short_by, protect_hit = Counter(), 0
    for R in Rs:
        f["total"] += 1
        o = 0.0
        if clock == "cycle_minutes":
            o = R.cycle_start(cycle)
            if o is None:
                locked["not_entered"] += 1
                continue
        tT = o + T
        if R.end + EPS < tT:
            locked["unobserved"] += 1
            continue
        if crit and not in_population(R, crit):
            locked["population"] += 1
            continue
        if eligible_event and ev:
            te = ev.ev_time(R, eligible_event)
            if te is None or te > tT + EPS:
                locked["event"] += 1
                continue
        f["target"] += 1
        subj = u_actor or subject or R.main
        keep = Counter()
        prot_any = False
        for iid in protect:
            a = R.actor_of(iid, subj)
            done = R.inv(a, iid)[2]
            if done is not None and done <= tT + EPS:
                continue                              # 이미 끝낸 성장은 다시 빼지 않는다(0분 완료 포함)
            prot_any = True
            keep.update((pack["investments"].get(iid) or {}).get("cost", {}))
        avail = {c: max(0, R.balance(c, tT) - keep.get(c, 0)) for c in cost}
        raw = {c: R.balance(c, tT) for c in cost}
        pot.append(raw)                               # 잠재 구매력: 해금과 지킬 비용을 무시한 참고값
        why = unlock_state(R, unlock, tT, subj)
        if why == "approx":
            f["approx_control"] += 1
            why = None
        if why:
            locked[why] += 1
            continue
        f["unlocked"] += 1
        protect_hit += prot_any
        elig.append(avail)
        miss = [c for c, n in cost.items() if n > 0 and avail[c] < n]
        if not miss:
            f["affordable"] += 1
        for c in miss:
            short_by[c] += 1
    n = len(elig)
    return {"eligible": n, "affordable": f["affordable"], "rate": f["affordable"] / n if n else None,
            "rate_all": f["affordable"] / f["target"] if f["target"] else None, "short_by": dict(short_by),
            "protected_people": protect_hit, "out_of_target": f["total"] - f["target"], "_avail": elig, "_pot": pot,
            "funnel": {"total": f["total"], "target": f["target"], "unlocked": n, "locked": f["target"] - n,
                       "locked_by": {k: locked[k] for k in ("actor_not_joined", "not_controlled", "character", "cycle",
                                                            "prereq") if locked[k]},
                       "approx_control": f["approx_control"],
                       "excluded_by": {k: locked[k] for k in ("not_entered", "unobserved", "population", "event")
                                       if locked[k]}},
            "verdict": "no_target" if not n else None}


def price_search(recs, pack, T, ranges, rate_range=None, **kw):
    """재화별 최소~최대 수량의 모든 조합(최대 400개)을 같은 사람들의 실제 재고로 시험한다. 가장 많이 부족한 재화와
    목표 구매 가능률 범위에 드는 후보를 표시한다. 범위 밖이면 가장 가까운 조합과 이유를 함께 준다.
    해금된 사람이 0명이면 비율 대신 「대상 없음」이다(0%로 보지 않는다)."""
    base = price_check(recs, pack, T, {c: 0 for c in ranges}, **kw)
    avail = base.pop("_avail")
    pot = base.pop("_pot")
    n = len(avail)
    tgt = base["funnel"]["target"]
    curs = list(ranges)
    combos = [{}]
    for c in curs:
        lo, hi = ranges[c]
        combos = [dict(x, **{c: v}) for x in combos for v in range(int(lo), int(hi) + 1)]
        if len(combos) > 400:
            raise CriteriaError([{"path": "ranges", "message": "조합이 400개를 넘습니다: 범위를 줄이세요"}])
    rows = []
    for cost in combos:
        ok = 0
        sb = Counter()
        for a in avail:
            miss = [c for c, v in cost.items() if v > 0 and a.get(c, 0) < v]
            ok += not miss
            for c in miss:
                sb[c] += 1
        potential = sum(1 for a in pot if all(a.get(c, 0) >= v for c, v in cost.items() if v > 0))
        rate = ok / n if n else None
        inside = None
        if rate is not None and rate_range:
            inside = rate_range[0] - EPS <= rate <= rate_range[1] + EPS
        rows.append({"cost": cost, "affordable": ok, "short": n - ok, "rate": rate,
                     "rate_all": ok / tgt if tgt else None, "in_range": inside,
                     "potential": potential, "potential_rate": potential / tgt if tgt else None,
                     "most_short": sb.most_common(1)[0][0] if sb else None, "short_by": dict(sb)})
    nearest = None
    if rate_range and rows and not any(r["in_range"] for r in rows) and n:
        mid = (rate_range[0] + rate_range[1]) / 2
        nearest = min(rows, key=lambda r: abs(r["rate"] - mid))
    return {"eligible": n, "out_of_target": base["out_of_target"], "protected_people": base["protected_people"],
            "funnel": base["funnel"], "verdict": base["verdict"], "rows": rows, "nearest": nearest}


def contention(pack, cost, exclude=()):
    """같은 재화를 쓰는 기존 성장(재화 경합)."""
    out = defaultdict(list)
    for iid, inv in pack["investments"].items():
        if iid in exclude:
            continue
        for c, n in inv.get("cost", {}).items():
            if c in cost and cost[c] and n:
                out[c].append({"investment": iid, "name": inv.get("name", iid), "cost": n, "actor": inv.get("actor")})
    return {c: v[:12] for c, v in out.items()}


# ====================================================================== 액션 성장 단계

FUNNEL = ("unlockable", "cost_ready", "learned", "equipped", "opportunity", "attempted", "succeeded")
FUNNEL_LABEL = {"unlockable": "해금 가능", "cost_ready": "비용 확보", "learned": "습득", "equipped": "장착",
                "opportunity": "기회 발생", "attempted": "행동 시도", "succeeded": "행동 성공"}
POST_LABEL = {"no_opportunity": "기회 없음", "failed": "기회가 있었으나 실패", "success": "한 번 이상 성공",
              "unobserved": "관측 부족", "not_equipped": "미장착"}


STATE_ORDER = ("not_entered", "locked", "not_learned", "not_equipped", "unobserved", "no_opportunity", "no_attempt",
               "attempt_failed", "success", "needs_rerun")
STATE_LABEL = {"not_entered": "회차 미진입", "locked": "미해금", "not_learned": "미습득", "not_equipped": "미장착",
               "unobserved": "관측 부족", "no_opportunity": "기회 없음", "no_attempt": "기회만(시도 안 함)",
               "attempt_failed": "시도·실패", "success": "성공", "needs_rerun": "다시 실행 필요(예전 기록)"}


def action_funnel(recs, pack, actor, mods, deadline=None, clock="play_minutes", cycle=None):
    """캐릭터의 선택 기술(대안 목록 mods 중 하나)에 대한 단계별 인원. 배정자 = 그 캐릭터가 첫 캐릭터인 사람.
    장착 뒤 그 캐릭터가 참가한 처음 세 활동: 기회 없음 / 기회가 있었으나 실패 / 한 번 이상 성공 / 관측 부족.
    미장착은 '기회 없음'에 넣지 않는다. 전투 시간 단축·승률 같은 효과로 바꾸지 않는다."""
    Rs = [Rec(r, pack) if not isinstance(r, Rec) else r for r in recs]
    tgt = [R for R in Rs if R.main == actor]
    stage = Counter()
    post = Counter()
    states = Counter()                               # 사람마다 하나: 가장 앞에서 멈춘 단계
    by_mod = Counter()
    times = {k: [] for k in ("unlockable", "cost_ready", "learned", "equipped")}
    for R in tgt:
        o = 0.0
        if clock == "cycle_minutes":
            o = R.cycle_start(cycle)
            if o is None:
                post["not_entered"] += 1
                states["not_entered"] += 1
                continue
        D = o + deadline if deadline is not None else INF
        tr = [R.inv(actor, m) for m in mods]
        reached = {}
        for i, k in enumerate(("unlockable", "cost_ready", "learned")):
            first = min(((t[i] if t[i] is not None else INF) for t in tr), default=INF)
            reached[k] = first <= D + EPS
            if first <= D + EPS:
                stage[k] += 1
                times[k].append(first - o)
        eq = None
        for tt, a, _g, m in R.r.get("mods", []):
            if a == actor and m in mods and tt <= D + EPS:
                eq = m
                break
        if not eq:
            post["not_equipped"] += 1
            states["locked" if not reached["unlockable"] else "not_learned" if not reached["learned"]
                   else "not_equipped"] += 1
            continue
        stage["equipped"] += 1
        by_mod[eq] += 1
        times["equipped"].append(next(tt for tt, a, _g, m in R.r.get("mods", []) if a == actor and m == eq) - o)
        obs = R.r.get("post", {}).get(f"{actor}|{eq}") or []
        if obs and any(len(x) < 6 for x in obs):
            states["needs_rerun"] += 1                 # 활동 시작 시 장착 상태를 복원할 수 없는 예전 기록
        opp = sum(x[0] for x in obs)
        att = sum(x[1] for x in obs)
        suc = sum(x[2] for x in obs)
        stage["opportunity"] += bool(opp)
        stage["attempted"] += bool(att)
        stage["succeeded"] += bool(suc)
        if len(obs) < 3 and not suc:                   # 세 활동을 다 보기 전에 관측이 끝남(성공은 이미 확정)
            post["unobserved"] += 1
            if not any(len(x) < 6 for x in obs):
                states["unobserved"] += 1
            continue
        old = any(len(x) < 6 for x in obs)
        if suc:
            post["success"] += 1
            states["success"] += 0 if old else 1
        elif opp:
            post["failed"] += 1
            states["attempt_failed" if att else "no_attempt"] += 0 if old else 1
        else:
            post["no_opportunity"] += 1
            states["no_opportunity"] += 0 if old else 1
    observed = post["success"] + post["failed"] + post["no_opportunity"]
    with_opp = post["success"] + post["failed"]
    return {"actor": actor, "mods": list(mods), "assigned": len(tgt), "stages": {k: stage.get(k, 0) for k in FUNNEL},
            "post": {k: post.get(k, 0) for k in ("success", "failed", "no_opportunity", "unobserved", "not_equipped",
                                                   "not_entered")},
            "observed3": observed, "with_opportunity": with_opp,
            "states": {k: states.get(k, 0) for k in STATE_ORDER}, "needs_rerun": states["needs_rerun"],
            "success_rate_assigned": post["success"] / len(tgt) if tgt else None,
            "success_rate_opportunity": post["success"] / with_opp if with_opp else None,
            "equipped_by_mod": dict(by_mod),
            "time_p50": {k: (median(v) if v else None) for k, v in times.items()}}
