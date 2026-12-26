"""목표 판정 시점의 엔진 상태 기록(검토용)과 그 기록을 엔진 조건 판정 함수로 다시 읽는 재생 상태.

자동 플레이는 정리(_settle)가 끝날 때마다 성장 목표를 판정한다(_check_goals). 검토 기록을 켠 실행은 그 판정 직전
상태 중 조건 판정에 쓰이는 부분(클리어·아이템·재화·투자·습득·장착·동료·장비·능력치 계통·이정표·회차·수령)을
바뀐 값만 남긴다. 검토 화면은 이 기록으로 엔진의 조건 함수(pack.check, build_ready, stat_of …)를 그대로 다시
불러, 게임 목표와 같은 해석으로 기준을 판정한다(조건 해석 로직을 따로 만들지 않는다).

각 판정 시점은 [누적 분, 그때까지의 원장 행 수, {바뀐 키: 값(없어지면 null)}]이다. 원장 행 수로 같은 시각의
지급·소비 순서와 판정 시점을 이어 볼 수 있다.
"""
from __future__ import annotations

import json
from collections import Counter

TRACE_SCHEMA = "state-trace/1"

# 키 접두어별 값 모양(기록 ↔ 재생)
_SETS = ("fc", "cc", "it", "ad", "cl", "au", "ms", "d", "g", "l")       # 문자열 집합
_PAIRS = ("al", "ln", "bo")                                               # (튜플 키 → 수) Counter
_DICTS = ("eq", "me", "se")                                                   # 문자열 → 문자열


def _pre(k):
    return k.split(".", 1)[0]


def _jsonable(v):
    if isinstance(v, frozenset):
        return sorted((_jsonable(x) for x in v), key=lambda e: json.dumps(e, ensure_ascii=False, default=str))
    if isinstance(v, tuple):
        return [_jsonable(x) for x in v]
    return v


def _tup(x):
    return tuple(_tup(y) for y in x) if isinstance(x, list) else x


def snapshot(sim):
    """조건 판정에 쓰이는 상태(키 → 비교 가능한 값). 빈 집합·0은 넣지 않는다."""
    s = {"active": sim.active}
    camp = hasattr(sim, "cycle_starts")
    if camp:
        s["cycle"] = sim.cycle
    for c, n in sim.bal.items():
        if n:
            s["b." + c] = n
    for c, n in sim.earned_total.items():
        if n:
            s["e." + c] = n

    def put(k, v):
        if v:
            s[k] = v

    put("fc", frozenset(sim.first_clear))
    put("it", frozenset(sim.items))
    put("ad", frozenset(sim.acc_done))
    put("al", frozenset((k, v) for k, v in sim.acc_lines.items() if v))
    put("cl", frozenset(sim.claimed))
    put("ck", frozenset(sim.claim_keys))
    if camp:
        put("cc", frozenset(sim.cycle_clear))
        for c, ms in sim.ms.items():
            put(f"ms.{c}", frozenset(ms))
        put("au", frozenset(sim.actor_unlocks))
        put("cp", tuple(sim.companions))
        put("se", frozenset(sim.slot_equip.items()))   # 공용 성장 슬롯 장착(무기 조정·동료 지시): 장착 중 효과의 출처
    for a, ch in sim.char.items():
        put(f"d.{a}", frozenset(ch["done"]))
        put(f"ln.{a}", frozenset((k, v) for k, v in ch["lines"].items() if v))
        put(f"g.{a}", frozenset(ch["gear"]))
        put(f"bo.{a}", frozenset((k, v) for k, v in ch["bonus"].items() if v))
        put(f"eq.{a}", frozenset(ch["equipped"].items()))
        if camp:
            put(f"l.{a}", frozenset(ch["learned"]))
            lo = ch["loadout"]
            if lo["actives"] or lo["variant"]:
                s[f"lo.{a}"] = (tuple(lo["actives"]), lo["variant"])
            put(f"me.{a}", frozenset(ch["mod_equip"].items()))
    return s


class Tracer:
    """엔진에 붙는 기록기: 판정 시점마다 바뀐 상태만 남긴다."""

    def __init__(self):
        self.last = {}
        self.points = []

    def point(self, sim):
        cur = snapshot(sim)
        last = self.last
        diff = {k: _jsonable(v) for k, v in cur.items() if last.get(k) != v}
        for k in last:
            if k not in cur:
                diff[k] = None
        if diff or not self.points:
            self.points.append([round(float(sim.play), 4), len(sim.ledger_in) + len(sim.ledger_out), diff])
        self.last = cur


# ---------------------------------------------------------------- 재생

def untraced(pack):
    """판정 시점 기록에 상태가 남지 않는 규칙(51차 귀속 지갑·기간 효과). 하나라도 켜진 팩은 재생으로 판정하면 값이 빠진다."""
    w = pack.get("wallets")
    out = ["wallets"] if w and w.get("on", True) is not False else []
    return out + (["buffs"] if any(c.get("buff") for c in (pack.get("claims") or {}).values()) else [])


class Replay:
    """기록된 판정 시점의 상태를 엔진 객체 모양으로 되살린다. 엔진 클래스의 조건 메서드를 그대로 쓴다
    (object.__new__로 만든 엔진 인스턴스에 상태만 채운다: 실행·난수·정책은 없다)."""

    def __init__(self, pack, campaign, main=None):
        from .campaign import CampaignSim
        from .growth import GrowthSim
        cls = CampaignSim if campaign else GrowthSim
        r = object.__new__(cls)
        r.pack = pack
        r.invs = pack["investments"]
        r.goals = pack.get("goals", {})
        r.contents = pack["contents"]
        r.gear_defs = pack.get("gear", {})
        r.claims = pack.get("claims", {})
        r.char_defs = pack.get("characters") or pack.get("actors") or {"main": {"name": "주 캐릭터"}}
        r.active = next(iter(r.char_defs))
        r.main = main or r.active
        r.bal, r.earned_total = Counter(), Counter()
        r.first_clear, r.items, r.acc_done, r.claimed = {}, {}, {}, {}
        r.acc_lines = Counter()
        r.claim_keys = set()
        r.clock, r.wallet, r.bound, r.buffs, r.gates = None, None, Counter(), {}, {}      # 51차 규칙은 꺼진 상태(켜진 팩은 untraced로 거른다)
        r.char = {}
        if campaign:
            r.actions = pack["actions"]
            r.actors = pack["actors"]
            r.builds = pack.get("builds", {})
            r.party = pack.get("party", {})
            r.reset_contents = {c for c, cd in r.contents.items() if cd.get("cycle_reset")}
            r.cycle = 1
            r.cycle_clear, r.ms, r.actor_unlocks, r.companions = {}, {1: {}}, {}, []
            r.slot_equip = {}
        for a in r.char_defs:
            r.char[a] = self._blank(campaign)
        self.r = r
        self.campaign = campaign

    @staticmethod
    def _blank(campaign):
        ch = {"done": {}, "lines": Counter(), "gear": {}, "bonus": Counter(), "equipped": {}}
        if campaign:
            ch.update(learned=set(), loadout={"actives": [], "variant": None}, mod_equip={})
        return ch

    def apply(self, diff):
        r = self.r
        for k, v in diff.items():
            p = _pre(k)
            rest = k.split(".", 1)[1] if "." in k else None
            if k == "active":
                r.active = v
            elif k == "cycle":
                r.cycle = v
            elif p == "b":
                r.bal[rest] = v or 0
            elif p == "e":
                r.earned_total[rest] = v or 0
            elif p in ("fc", "it", "ad", "cl", "cc", "au"):
                d = {x: True for x in (v or [])}
                setattr(r, {"fc": "first_clear", "it": "items", "ad": "acc_done", "cl": "claimed",
                            "cc": "cycle_clear", "au": "actor_unlocks"}[p], d)
            elif p == "al":
                r.acc_lines = Counter({_tup(x[0]): x[1] for x in (v or [])})
            elif p == "ck":
                r.claim_keys = {_tup(x) for x in (v or [])}
            elif p == "ms":
                r.ms[int(rest)] = {x: True for x in (v or [])}
            elif p == "cp":
                r.companions = list(v or [])
            elif p == "se":
                r.slot_equip = {x[0]: x[1] for x in (v or [])}
            else:
                ch = r.char.setdefault(rest, self._blank(self.campaign))
                if p == "d":
                    ch["done"] = {x: True for x in (v or [])}
                elif p == "ln":
                    ch["lines"] = Counter({_tup(x[0]): x[1] for x in (v or [])})
                elif p == "g":
                    ch["gear"] = {x: True for x in (v or [])}
                elif p == "bo":
                    ch["bonus"] = Counter({_tup(x[0]): x[1] for x in (v or [])})
                elif p == "eq":
                    ch["equipped"] = {x[0]: x[1] for x in (v or [])}
                elif p == "l":
                    ch["learned"] = set(v or [])
                elif p == "lo":
                    ch["loadout"] = {"actives": list(v[0]), "variant": v[1]} if v else {"actives": [], "variant": None}
                elif p == "me":
                    ch["mod_equip"] = {x[0]: x[1] for x in (v or [])}
        # 조작 캐릭터 보기(done·lines)를 엔진과 같은 방식으로 다시 만든다
        from .growth import GrowthSim
        GrowthSim._sync(r)
        return r
