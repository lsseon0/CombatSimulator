"""39차 빌드 24개(캐릭터 12 × 2) 검증 장치: 자격 → 구매 → 장착 → 발동 기회 → 실제 발동.

자동 플레이는 정책 그룹이 조작하는 캐릭터만 키운다(확장판 2,400명 기준 12명 중 일부). 그래서 빌드마다
같은 표본을 끝까지 재생한 뒤 그 캐릭터로 전환해 엔진 공개 경로(invest·equip_actions·attempt)로만 확인한다.
재화·보유품을 채우는 것은 이 검증 전용이며(가격과 무관한 「구매 가능하면 실제로 사지는가」 확인), 결과 수치는 밸런스 판단에 쓰지 않는다.

    python tools/verify_builds39.py [엑셀 원본]
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from growthsim import roadmap as RM  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from growthsim.growth import GrowthSim  # noqa: E402
from growthsim.pack import variant_settings  # noqa: E402

DEFAULT = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


def _base(pack, seed=4101, idx=0):
    sim = GrowthSim(pack, "expert_50", variant_settings(pack, settle="fixed_point"), seed=seed, run_index=idx).run()
    return sim


def check_build(pack, b, sim=None):
    """한 빌드: 결과 사전. 실패하면 stage에 멈춘 단계와 이유가 남는다."""
    import copy
    sim = copy.deepcopy(sim) if sim is not None else _base(pack)
    bd = pack["builds"][b]
    a = bd["actor"]
    out = {"build": b, "actor": a, "stage": "eligibility", "why": None}
    if not sim.actor_unlocked(a):
        out["why"] = f"{sim.play}분까지 {a} 해금 안 됨"
        return out
    for cur in pack["currencies"]:
        sim.bal[cur] = sim.bal.get(cur, 0) + 999
    for it, d in pack.get("items", {}).items():
        if d.get("class") == "item" and it not in sim.items:
            sim.items[it] = sim.play
    if a in sim.companions:
        sim.unassign_companion(a)
    if sim.active != a:
        sim.switch_character(a)
    sim.build[a] = b
    # 자격: 빌드 데이터의 practical 조건 + 장착할 액션·변형을 가르치는 투자
    teach = {x: iid for iid, inv in pack["investments"].items() for x in inv.get("teaches", ()) if inv.get("actor") == a}
    want = [c["investment"] for c in bd.get("practical", []) if c.get("type") == "invested"]
    eq = bd.get("equip") or {}
    want += [teach[x] for x in list(eq.get("actives", [])) + list(eq.get("variants", [])) if x in teach]
    want += [teach[x] for x in bd["actives"] + bd["variants"] if x in teach]
    gear = [iid for iid, inv in pack["investments"].items() if inv.get("makes_gear") and inv.get("scope") != "account"]
    done = {i for i in pack["investments"] if sim.invested(i)}
    path = RM.expand(pack, want, done)[0]
    out["stage"] = "purchase"
    bought = []
    for _ in range(3):                                  # 선행이 다른 성장 뒤에 열리는 경우를 위해 몇 바퀴
        for iid in path:
            if sim.invested(iid):
                continue
            if sim.prereq_met(iid) and sim.affordable(iid):
                sim.invest(iid)
                bought.append(iid)
    missing = [i for i in path if not sim.invested(i)]
    out["bought"] = len(bought)
    if missing:
        out["why"] = "구매 못 함: " + ", ".join(missing[:4])
        return out
    out["ready"] = sim.build_ready(b)
    if not out["ready"]:
        out["why"] = "빌드 자격(practical) 미충족"
        return out
    out["stage"] = "equip"
    sim._auto_equip(a)
    out["unmet"] = sim.equip_unmet(b)
    if out["unmet"]:
        # 장비 요건(무기 등급)이 남았으면 그 캐릭터 장비 제작 투자를 산다
        for iid in gear:
            if not sim.invested(iid) and sim.prereq_met(iid) and sim.affordable(iid):
                sim.invest(iid)
        sim._auto_equip(a)
        out["unmet"] = sim.equip_unmet(b)
    if out["unmet"]:
        out["why"] = "장착 요건 미충족: " + str(out["unmet"][:3])
        return out
    out["stage"] = "opportunity"
    var = (eq.get("variants") or [None])[0]
    other = next((x for x in bd["variants"] if x != var), None)
    before = Counter()
    for k, d in sim.act.items():
        if k[2] == a:
            before[(k[3], "used")] += d.get("used", 0)
            before[(k[3], "opp")] += d.get("opp", 0)
    played = Counter()
    # 변형이 반응하는 기회 종류(opportunity_types의 as·side)를 주는 열린 콘텐츠를 고른다
    trig = pack["actions"][var]["trigger"] if var else None
    ot = pack.get("opportunity_types", {})
    fits = [c for c in sim.order if c in sim.unlocked and any(
        ot.get(t, {}).get("as", t) == trig and ot.get(t, {}).get("side", "player") == "player"
        for t in (pack["contents"][c].get("opportunities") or {}))]
    fits.sort(key=lambda c: -sum(m for t, m in pack["contents"][c]["opportunities"].items() if ot.get(t, {}).get("as", t) == trig))
    out["contents"] = fits[:4]
    for c in fits[:4]:
        for _ in range(8):
            sim.attempt(c, success=True)
            played[c] += 1
    after = Counter()
    for k, d in sim.act.items():
        if k[2] == a:
            after[(k[3], "used")] += d.get("used", 0)
            after[(k[3], "opp")] += d.get("opp", 0)
            after[(k[3], "not_equipped")] += d.get("not_equipped", 0)
    out["variant"] = var
    out["variant_opp"] = after[(var, "opp")] - before[(var, "opp")]
    out["variant_used"] = after[(var, "used")] - before[(var, "used")]
    out["other"] = other
    out["other_not_equipped"] = after[(other, "not_equipped")] if other else None
    out["actives_used"] = {x: after[(x, "used")] - before[(x, "used")] for x in eq.get("actives", [])}
    out["attempts"] = sum(played.values())
    if out["variant_opp"] <= 0:
        out["why"] = "변형 발동 기회 없음"
        return out
    out["stage"] = "fire"
    if out["variant_used"] <= 0:
        out["why"] = "기회는 있으나 발동 0"
        return out
    out["stage"] = "ok"
    return out


def check_all(pack):
    base = _base(pack)
    return [check_build(pack, b, base) for b in pack["builds"]]


def main(argv=None):
    path = Path((argv or sys.argv[1:] or [str(DEFAULT)])[0])
    r = W.compile_source(path.read_bytes())
    if r["errors"]:
        raise SystemExit(f"오류 {len(r['errors'])}칸")
    for x in check_all(r["pack"]):
        print(f"{x['build']:18} {x['stage']:11} 구매 {x.get('bought', '-'):>3} 변형 {x.get('variant')} 기회 {x.get('variant_opp', '-')} "
              f"발동 {x.get('variant_used', '-')} 다른 변형 미장착 {x.get('other_not_equipped', '-')} {x['why'] or ''}")


if __name__ == "__main__":
    main()
