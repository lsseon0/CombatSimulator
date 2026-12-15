"""39차 성장 로드맵 계산: 목표 → 비용 역산 → 부족분 → 지급 배분, 그리고 검산용 고정 경로·두 행동 탐색.

- 부족분은 품목별로 따로 계산한다(철광석·골드·기술점을 한 숫자로 합치지 않는다).
  구간 필요량 = 아직 지불하지 않은 선행·본 투자 비용의 합 + 목표 기말 재고
  배분할 부족분 = max(0, 구간 필요량 − 사용 가능한 기초 재고 − 마감 전 확정된 기존 순공급)
- 같은 소유자의 같은 선행 투자는 한 번만 센다. 보유품(설계도) 조건은 비용이 아니라 자격이다.
- 「A 또는 B」 조건은 경로마다 따로 계산한다.
- 배분: 고정 배정량을 먼저 빼고 남은 양을 비중으로 나눈다. 정수 품목은 내림 후 소수 잔여가 큰 순서로 1개씩.
  동률은 고정 키 순. 한도가 찬 곳은 빼고 다시 나눈다. 비중이 없으면 자동 균등 배분하지 않고 미배정으로 남긴다.
- 검산 탐색(two_step_search)은 이번 검산 전용이다. 앱의 자동 선택이나 전체 유저 평균이 아니다.
"""
from __future__ import annotations

import copy
import math
from collections import Counter, OrderedDict

from .pack import check, check_all


# ---------------------------------------------------------------- 비용 역산
def _prereq_paths(pack, iid, done, seen=None):
    """iid까지 아직 하지 않은 투자 목록(선행 먼저). 「하나 이상」 조건이면 경로 여러 개."""
    seen = set() if seen is None else seen
    inv = pack["investments"][iid]
    paths = [[]]
    for c in inv.get("requires", []):
        if c["type"] == "invested" and c["investment"] not in done:
            sub = _prereq_paths(pack, c["investment"], done, seen | {iid})
            paths = [p + s for p in paths for s in sub]
        elif c["type"] == "any":
            alts = []
            for o in c["of"]:
                if o["type"] == "invested":
                    if o["investment"] in done:
                        alts = [[]]
                        break
                    alts += _prereq_paths(pack, o["investment"], done, seen | {iid})
            if alts:
                paths = [p + s for p in paths for s in alts]
    return [p + [iid] for p in paths]


def expand(pack, targets, done=()):
    """목표 투자 목록 → 경로들(각 경로는 중복 없는 투자 순서). 이미 한 투자와 같은 선행은 한 번만."""
    done = set(done)
    paths = [[]]
    for t in targets:
        if t in done:
            continue
        sub = _prereq_paths(pack, t, done)
        paths = [p + [x for x in s if x not in p] for p in paths for s in sub]
    return [[x for i, x in enumerate(p) if x not in p[:i]] for p in paths]


def deficit(pack, balance, targets, done=(), end_stock=None, supply=None, blockers_view=None):
    """품목별 필요·보유·부족. 경로가 여럿이면 경로별. blockers: 비용이 아닌 막힘(보유품·사건·장착 칸 등)."""
    out = []
    for path in expand(pack, targets, done):
        need = Counter()
        for iid in path:
            for cur, q in pack["investments"][iid].get("cost", {}).items():
                need[cur] += q
        for cur, q in (end_stock or {}).items():
            need[cur] += q
        sup = Counter(supply or {})
        short = {cur: max(0, need[cur] - balance.get(cur, 0) - sup[cur]) for cur in need}
        blockers = []
        for iid in path:
            for c in pack["investments"][iid].get("requires", []):
                if c["type"] in ("invested", "any", "cycle"):
                    continue
                if blockers_view is not None and not check(c, blockers_view):
                    blockers.append({"investment": iid, "condition": c})
                elif blockers_view is None and c["type"] == "item" and c["item"] not in (balance.get("_items") or ()):
                    blockers.append({"investment": iid, "condition": c})
        out.append({"path": path, "need": dict(need), "have": {c: balance.get(c, 0) for c in need},
                    "shortage": short, "blockers": blockers})
    return out


# ---------------------------------------------------------------- 배분
def allocate(total, fixed=None, weights=None, caps=None):
    """부족분 total을 공급처에 나눈다. 반환 {공급처: 수량}, 미배정 수량."""
    fixed = dict(fixed or {})
    out = Counter(fixed)
    rest = max(0, total - sum(fixed.values()))
    weights = {k: w for k, w in (weights or {}).items() if w and w > 0}
    caps = dict(caps or {})
    while rest > 0 and weights:
        live = {k: w for k, w in weights.items() if caps.get(k) is None or out[k] < caps[k]}
        if not live:
            break
        tw = sum(live.values())
        shares = {k: rest * w / tw for k, w in live.items()}
        base = {k: math.floor(s) for k, s in shares.items()}
        left = rest - sum(base.values())
        for k in sorted(live, key=lambda k: (-(shares[k] - base[k]), k))[:left]:
            base[k] += 1
        moved = 0
        for k, n in base.items():
            if caps.get(k) is not None:
                n = min(n, caps[k] - out[k])
            out[k] += n
            moved += n
        rest -= moved
        if moved == 0:
            break
        weights = live
    return dict(out), rest


def successes_needed(d, per, first_bonus=0, first_eligible=True, limit=None):
    """담당량 d를 매 성공 per와 실제 자격 있는 첫 보너스로 채우는 최저 성공 횟수(None = 불가)."""
    if d <= 0:
        return 0
    b = first_bonus if first_eligible else 0
    if per <= 0:
        return 1 if 0 < d <= b else None
    n = max(1, math.ceil((d - b) / per)) if b else math.ceil(d / per)
    if limit is not None and n > limit:
        return None
    return n


# ---------------------------------------------------------------- 검산: 고정 경로·지정 투자·두 행동 탐색
CHECK_PATH = ["s00_prologue", "s01_training", "f_explore", "s02_camp", "s03_companion", "f_ore", "s04_supply",
              "b_region"]
ORDER_EQUIP = ["t1_craft", "t1_mastery"]
ORDER_COUNTER = ["guard_sword.mod.a", "t1_craft", "t1_mastery"]


def replay(pack, path=CHECK_PATH, cohort="novice_25"):
    """1회차 린, 성공 고정, 자동 수령, 기존 balanced 즉시 투자로 고정 경로를 재생한다."""
    from .growth import GrowthSim
    from .pack import variant_settings
    sim = GrowthSim(pack, cohort, variant_settings(pack, settle="fixed_point"), seed=0, run_index=0)
    for c in path:
        if c not in sim.unlocked:
            raise ValueError(f"고정 경로의 {c}가 {sim.play}분에 열려 있지 않습니다")
        sim.attempt(c, success=True)
    return sim


def _drive(sim, order, st, watch_mastery="t1_mastery", watch_mod="guard_sword.mod.a"):
    """지정한 투자만 순서대로 즉시 결제(앞 항목이 안 되면 뒤도 보류)."""
    while st["i"] < len(order):
        iid = order[st["i"]]
        if sim.invested(iid):
            st["i"] += 1
            continue
        if sim.prereq_met(iid) and sim.affordable(iid):
            sim.invest(iid)
            st["i"] += 1
            sim._settle()
        else:
            break
    if st.get("mastery") is None and sim.invested(watch_mastery):
        st["mastery"] = sim.play
    if st.get("counter") is None and sim.mod_equipped(watch_mod):
        st["counter"] = sim.play


def two_step_search(pack, order, depth=2, path=CHECK_PATH):
    """고정 경로 뒤 열린 콘텐츠로 최대 depth번 활동하는 모든 경로를 대조한다(성공 고정).
    선정: 숙련 시각 → 반격 장착 시각 → 활동 수 → 콘텐츠 키. 동률 경로 수와 숙련 직후 잔고를 함께 돌려준다."""
    base = replay(pack, path)
    base.timing = "hold"
    st0 = {"i": 0}
    _drive(base, order, st0)
    start = {"minutes": base.play, "balance": {k: v for k, v in base.bal.items() if v}}
    res = []
    memo = {id(pack): pack}

    def rec(sim, st, seq):
        if seq:
            res.append({"mastery": st.get("mastery"), "counter": st.get("counter"), "seq": list(seq),
                        "after": {k: sim.bal[k] for k in ("ore", "hanner", "ap", "alloy_chip")}})
        if len(seq) == depth:
            return
        for c in [c for c in sim.order if c in sim.unlocked]:
            s2 = copy.deepcopy(sim, dict(memo))
            st2 = dict(st)
            s2.attempt(c, success=True)
            _drive(s2, order, st2)
            rec(s2, st2, seq + [c])

    rec(base, st0, [])
    big = 10 ** 9
    key = lambda r: (r["mastery"] or big, r["counter"] or big, len(r["seq"]), tuple(r["seq"]))
    res.sort(key=key)
    best = res[0]
    ties = [r for r in res if key(r)[:3] == key(best)[:3]]
    return {"start": start, "best": best, "ties": len(ties), "tie_paths": [r["seq"] for r in ties],
            "candidates": len(res), "order": order, "depth": depth}


def rescue_variant(pack, success_min, first_ap, fail_min=4, profile_from="x26_r2_chain"):
    """검산판 B~D: 폐갱 구조 한 개만 넣는다(전투 프로필은 광차 끌어올리기, P05 해금, 지급 교체)."""
    q = copy.deepcopy(pack)
    ch = q["contents"][profile_from]
    c = OrderedDict(copy.deepcopy(ch))
    c.update(name="폐갱 구조", kind="mission", region="r2", minutes={"success": success_min, "fail": fail_min},
             unlock=[{"type": "milestone", "milestone": "P05"}], profile=profile_from)
    c.pop("design", None)
    q["contents"]["z39_rescue"] = c
    q["reward_rules"]["R/z39_rescue/repeat"] = {"content": "z39_rescue", "when": "success", "grant": {"ore": 2}}
    q["reward_rules"]["R/z39_rescue/first"] = {"content": "z39_rescue", "when": "first_success",
                                               "grant": {"ap": first_ap}}
    for pr in q["profiles"].values():
        pr["success"]["z39_rescue"] = pr["success"][profile_from]
    return q
