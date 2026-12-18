"""39차 필수 밸런싱 실험 7종 + 2,400명 전후 비교.

    python tools/experiments39.py --out 폴더 [--cache 폴더] [--workers 4] [--only e1,e2,...]

엑셀 원본(packs/workbook/*.xlsx)을 엑셀 대역 편집기(tools/xledit.py)로 한 변수씩 고쳐 실행하고,
표본 기록(wbrun.records)만으로 결과를 센다. 결과는 --out 폴더(커밋 밖)에 results.json·results.md로 남는다.
문서(docs/39-excel-roadmap/README.md)의 수치는 이 출력에서 옮겨 적었다.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import roadmap as RM  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from growthsim.growth import GrowthSim  # noqa: E402
from growthsim.pack import variant_settings  # noqa: E402
from make_variants39 import make_adjusted, make_planner  # noqa: E402
from xledit import Book  # noqa: E402

WB = ROOT / "packs" / "workbook"
EXP = WB / "last_light_expansion_39.xlsx"
STD = {"cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101], "n": 50}            # 400명
FULL = {"cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101, 4102, 4103], "n": 100}  # 2,400명


class Ctx:
    def __init__(self, cache, workers):
        self.cache = W.Cache(cache)
        self.workers = workers

    def compile(self, data):
        r = W.compile_source(data)
        if r["errors"]:
            raise RuntimeError(f"컴파일 오류: {[e['message'] for e in r['errors'][:5]]}")
        return r

    def run(self, data, spec=STD, label=""):
        r = self.compile(data)
        job = W.Job(label, label, spec, len(W.expand_spec(spec)))
        t0 = time.time()
        W.run_job(job, r["pack"], r["pack_sha"], self.cache, self.workers)
        if job.state != "done":
            raise RuntimeError(f"{label}: {job.state} {job.error}")
        recs = W.records(self.cache, r["pack_sha"], spec)
        print(f"  {label}: {len(recs)}명 · 새로 계산 {job.total - job.cached} · {time.time() - t0:.0f}초", flush=True)
        return r, recs


# ---------------------------------------------------------------- 기록에서 직접 세기
def goal(recs, gid, filt=lambda k, r: True, pack=None):
    xs = [r["goals"][gid] for k, r in recs if filt(k, r) and gid in r["goals"] and r["goals"][gid]["asg"]]
    obs = [x for x in xs if x["ent"] and not x["cen"]]
    ok = [x for x in obs if x["ok"]]
    cyc = bool(pack and pack["goals"][gid].get("cycle") and pack["goals"][gid]["deadline"]["unit"] == "cycle_minutes")
    ts = sorted((x["tc"] if cyc else x["t"]) for x in ok)
    return {"n": len(xs), "obs": len(obs), "ok": len(ok), "rate": round(len(ok) / len(obs), 3) if obs else None,
            "p50": _q(ts, 0.5), "p90": _q(ts, 0.9)}


def _q(v, q):
    if not v:
        return None
    return v[min(len(v) - 1, int(q * len(v)))] if q != 0.5 else statistics.median(v)


def stock_at(recs, cur, t, filt=lambda k, r: True):
    vals = []
    for k, r in recs:
        if filt(k, r):
            vals.append(sum(q for (a, c, q) in r["lin"] if c == cur and a <= t) - sum(q for (a, c, q) in r["lout"] if c == cur and a <= t))
    return round(statistics.mean(vals), 2) if vals else None


def earned(recs, cur, src=None):
    tot = 0
    for _k, r in recs:
        for key, q in r["earn"].items():
            a, s = key.split("|", 1)
            if a == cur and (src is None or s == src):
                tot += q
    return round(tot / len(recs), 2)


def bought(recs, iid):
    ts = sorted(r["inv"][iid] for _k, r in recs if r["inv"].get(iid) is not None)
    return {"share": round(len(ts) / len(recs), 3), "p50": _q(ts, 0.5)}


def tried(recs, cid):
    return {"players": sum(1 for _k, r in recs if r["att"].get(cid)), "attempts_per": round(sum(r["att"].get(cid, 0) for _k, r in recs) / len(recs), 2)}


def lines(r, recs):
    return {x["key"]: x["value"] for x in W.review_lines(r["pack"], recs)}


# ---------------------------------------------------------------- 실험
def e1(ctx):
    """폐갱 구조: 검산판 A~D 고정 경로·두 행동 탐색 + 확장판에서 폐갱 구조 켜고 끄기."""
    out = {"check": {}}
    for tag, fn in (("A", "last_light_base_39.xlsx"), ("B", "last_light_check_B.xlsx"),
                    ("C", "last_light_check_C.xlsx"), ("D", "last_light_check_D.xlsx")):
        p = ctx.compile((WB / fn).read_bytes())["pack"]
        sim = RM.replay(p)
        row = {"t73": {k: sim.bal[k] for k in ("ore", "alloy_chip", "ap", "hanner")}}
        for name, order in (("equip", RM.ORDER_EQUIP), ("counter", RM.ORDER_COUNTER)):
            s = RM.two_step_search(p, order)
            row[name] = {"mastery": s["best"]["mastery"], "counter": s["best"]["counter"], "path": s["best"]["seq"],
                         "ties": s["ties"], "candidates": s["candidates"], "after": s["best"]["after"]}
        out["check"][tag] = row
        print(f"  검산 {tag}: 장비 {row['equip']['mastery']} · 반격 {row['counter']['mastery']}", flush=True)
    on = EXP.read_bytes()
    b = Book(on)
    # 폐갱 구조 행을 엑셀에서 지운다(콘텐츠·지급·해금 조건 행, 정책 계획의 연결 항목). 다른 값은 그대로
    b.delete("contents", {"key": "z39_rescue"})
    b.delete("rewards", {"source_key": "z39_rescue"})
    b.delete("conditions", {"owner_key": "z39_rescue"})
    _unbind(b, lambda c, rule: c == "z39_rescue")
    off = b.save()
    res = {}
    for name, data in (("on", on), ("off", off)):
        r, recs = ctx.run(data, STD, f"e1-{name}")
        res[name] = {"G0": goal(recs, "G0", pack=r["pack"]), "G80": goal(recs, "G80", pack=r["pack"]),
                     "ore@80": stock_at(recs, "ore", 80), "ore@150": stock_at(recs, "ore", 150),
                     "f_ore": tried(recs, "f_ore"), "z39_rescue": tried(recs, "z39_rescue") if name == "on" else None,
                     "lines": lines(r, recs)}
    out["expansion"] = res
    return out


def _unbind(b, drop):
    """정책 계획의 연결 항목(콘텐츠=규칙) 중 지운 행을 가리키는 것만 뺀다."""
    for r, d in b.rows("pol_plans"):
        items = [x.strip() for x in str(d.get("bindings") or "").split(";") if x.strip()]
        keep = [x for x in items if not drop(*x.split("=", 1))]
        if keep != items:
            b.set("pol_plans", r, bindings="; ".join(keep) or None)


def e2(ctx):
    """압축 강판 공급: 공급처 하나 제거 후 다른 곳으로 재배정 · 모든 공급처 폐쇄 오류."""
    src = EXP.read_bytes()
    b = Book(src)
    rows = [(r, d) for r, d in b.rows("rewards") if d["item"] == "press_plate"]
    target = next(d for _r, d in rows if d["event"] == "매 성공" and d["source_key"] == "exp39_022")
    keep = next(d for _r, d in rows if d["event"] == "매 성공" and d["source_key"] != "exp39_022")
    b.delete("rewards", {"rule": target["rule"], "item": "press_plate"})
    if not any(d["rule"] == target["rule"] for _r, d in b.rows("rewards")):
        _unbind(b, lambda c, rule: rule == target["rule"])
    b.update("rewards", {"rule": keep["rule"], "item": "press_plate"}, qty=keep["qty"] + target["qty"])
    moved = b.save()
    out = {"removed": f"{target['rule']} 압축 강판 {target['qty']}", "reassigned": f"{keep['rule']} {keep['qty']}→{keep['qty'] + target['qty']}",
           "sources_before": [(d["rule"], d["event"], d["qty"]) for _r, d in rows]}
    for name, data in (("before", src), ("after", moved)):
        r, recs = ctx.run(data, STD, f"e2-{name}")
        out[name] = {"press_earned": earned(recs, "press_plate"), "press@300": stock_at(recs, "press_plate", 300),
                     "camp39_press": bought(recs, "camp39_press"), "ally39_press": bought(recs, "ally39_press"),
                     "long39_c3": bought(recs, "long39_c3"), "exp39_022": tried(recs, "exp39_022"),
                     keep["source_key"]: tried(recs, keep["source_key"]), "G0": goal(recs, "G0", pack=r["pack"])}
    c = Book(src)
    gone = {d["rule"] for _r, d in c.rows("rewards") if d["item"] == "press_plate"}
    c.delete("rewards", {"item": "press_plate"})
    left = {d["rule"] for _r, d in c.rows("rewards")}
    _unbind(c, lambda cc, rule: rule in gone - left)
    res = W.compile_source(c.save())
    out["all_closed_errors"] = [f"{e['sheet']}!{e['cell']} {e['message']}" for e in res["errors"]]
    return out


def e3(ctx, full):
    """린 반격(강타 후 반격) vs 동료 보호, 로안 충전 연속타 vs 경직 후 강타 — 같은 2,400명에서 빌드 그룹별."""
    r, recs = full
    P = r["pack"]
    out = {}
    for grp in ("guard_solo", "guard_protect", "rin_taunt", "heavy_break", "heavy_stagger"):
        f = lambda k, x, g=grp: x["group"] == g
        sel = [(k, x) for k, x in recs if f(k, x)]
        att = sum(sum(x["att"].values()) for _k, x in sel)
        suc = sum(sum(x["suc"].values()) for _k, x in sel)
        boss = [c for c, d in P["contents"].items() if d["kind"] == "boss"]
        batt = sum(sum(x["att"].get(c, 0) for c in boss) for _k, x in sel)
        bsuc = sum(sum(x["suc"].get(c, 0) for c in boss) for _k, x in sel)
        out[grp] = {"n": len(sel), "success_rate": round(suc / att, 4) if att else None,
                    "boss_success_rate": round(bsuc / batt, 4) if batt else None,
                    "G0": goal(recs, "G0", f, P), "R08": goal(recs, "R08", f, P), "C1A": goal(recs, "C1A", f, P),
                    "mods": {i: bought(sel, i)["share"] for i in ("guard_sword.mod.a", "guard_sword.mod.b", "heavy.mod.a", "heavy.mod.b",
                                                                   "guard_sword.combo2.a", "guard_sword.combo2.b") if bought(sel, i)["share"]}}
    return out


def _prio(data, ids, value):
    b = Book(data)
    for r, d in b.rows("growth"):
        if d["key"] in ids:
            for k in d:
                if k.startswith("prio:") and d[k] is not None:
                    b.set("growth", r, **{k: value})
    return b.save()


def e4(ctx):
    """선별 공방(야영지 설비) 먼저 vs 선별장 교대 지시(동료 지시) 먼저."""
    src = EXP.read_bytes()
    a = _prio(_prio(src, {"camp39_press"}, 0), {"ally39_press"}, 900)
    b = _prio(_prio(src, {"ally39_press"}, 0), {"camp39_press"}, 900)
    out = {}
    for name, data in (("facility_first", a), ("ally_first", b)):
        r, recs = ctx.run(data, STD, f"e4-{name}")
        out[name] = {"camp39_press": bought(recs, "camp39_press"), "ally39_press": bought(recs, "ally39_press"),
                     "press@300": stock_at(recs, "press_plate", 300), "ore@300": stock_at(recs, "ore", 300),
                     "G0": goal(recs, "G0", pack=r["pack"]), "R07": goal(recs, "R07", pack=r["pack"]),
                     "R08": goal(recs, "R08", pack=r["pack"]), "lines": lines(r, recs)}
    return out


def _control_sample(pack, cohort, order, seed, idx, stock):
    """같은 재고 대조군(40차 H): 같은 표본(같은 시드·번호 → 2회차 직전까지 같은 상태·같은 난수 소비)을 돌리다
    2회차 진입 직후 지정 재고만 같은 값으로 맞춘다. 변경량은 실험 조정 거래(@experiment_adjust)로 장부에 남는다."""
    st = variant_settings(pack, settle=W.SETTLE, choice_order=order)
    sim = GrowthSim(pack, cohort, st, seed=seed, run_index=idx)
    orig = sim.start_next_cycle
    snap = {}

    def patched():
        if sim.cycle == 1:
            snap["log"] = len(sim.log)
            snap["rng"] = sim.rng.getstate() if hasattr(sim, "rng") else None
            snap["bal"] = dict(sim.bal)
        orig()
        if sim.cycle == 2:
            snap["adjust"] = sim.adjust_stock({k: v for k, v in stock.items()})
    sim.start_next_cycle = patched
    sim.run()
    rec = W.sample_record(sim, pack)
    rec["control"] = {"pre_c2_log": snap.get("log"), "pre_c2_bal": snap.get("bal"), "adjust": snap.get("adjust"),
                      "rng_hash": hash(str(snap.get("rng"))) if snap.get("rng") is not None else None}
    return rec


def e5(ctx, full):
    """다회차: 계정 성장 먼저 vs 회차 성장 먼저 · 설계도 이월 · 캐릭터 전환 · 연속 재고 vs 같은 재고 대조군."""
    src = EXP.read_bytes()
    longs = {"long39_c2", "long39_c3", "long39_c4", "long39_c5", "camp39_ferry", "camp39_press", "camp39_thaw", "camp39_lamp"}
    out = {}
    for name, data in (("account_first", _prio(src, longs, 0)), ("cycle_first", _prio(src, longs, 900))):
        r, recs = ctx.run(data, STD, f"e5-{name}")
        P = r["pack"]
        out[name] = {g: goal(recs, g, pack=P) for g in ("C2", "C3", "C4", "C5", "LT2", "LT3", "LT4", "LT5", "R11")}
        out[name]["cycles"] = dict(Counter(x["cycles"] for _k, x in recs))
    r, recs = full
    P = r["pack"]
    # 설계도 이월: 보유품은 한 번만 들어오고(재지급 없음) 2회차 이후 제작을 다시 요구하지 않는다
    holds = Counter(len([1 for it in x.get("hold", {}) if it == "bp_t1"]) for _k, x in recs)
    t1_after = sum(1 for _k, x in recs if x["inv"].get("t1_craft") is not None and x["starts"].get("2") is not None
                   and x["inv"]["t1_craft"] > x["starts"]["2"])
    out["blueprint"] = {"bp_t1_entries_per_sample": dict(holds), "t1_craft_bought_after_cycle2_start": t1_after,
                        "samples_reached_c2": sum(1 for _k, x in recs if "2" in x["starts"] or 2 in x["starts"])}
    # 캐릭터 전환: 2회차 조작 캐릭터(리오)의 성장 구매가 2회차 시작 뒤에 생긴다
    def c2(x):
        return x["starts"].get("2", x["starts"].get(2))
    mk = [i for i in P["investments"] if i.startswith("marksman.")]
    after = before = 0
    for _k, x in recs:
        s2 = c2(x)
        if s2 is None:
            continue
        for i in mk:
            t = x["inv"].get(i)
            if t is not None:
                after += t >= s2
                before += t < s2
    out["switch"] = {"marksman_buys_after_c2": after, "marksman_buys_before_c2": before, "C2": goal(recs, "C2", pack=P)}
    # 연속 재고 vs 같은 재고(2회차 시작 재고 중앙값으로 고정)
    op = []
    for _k, x in recs:
        s2 = c2(x)
        if s2 is None:
            continue
        bal = Counter()
        for (a, c, q) in x["lin"]:
            if a <= s2:
                bal[c] += q
        for (a, c, q) in x["lout"]:
            if a <= s2:
                bal[c] -= q
        op.append(bal)
    keys = ("hanner", "ap", "trial_mark", "ore", "alloy_chip", "frostcore", "abyss", "grip_leather")
    stock = {k: int(statistics.median([b[k] for b in op])) for k in keys}
    spec = {"cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101], "n": 25}
    ctl = [((c, o, s, i), _control_sample(P, c, o, s, i, stock)) for (c, o, s, i) in W.expand_spec(spec)]
    cont = [(k, x) for k, x in recs if k[2] == 4101 and k[3] < 25]
    # 2회차 진입 전 경로가 두 군에서 같은지(같은 표본의 연속 실행과 대조) · 조정 거래가 장부에 남았는지
    cmap = {k: x for k, x in cont}
    same_pre = diff_pre = 0
    for k, x in ctl:
        y = cmap.get(k)
        s2x, s2y = c2(x), (c2(y) if y else None)
        if y is None or s2x is None or s2y is None:
            continue
        pre = lambda z, t: ([e for e in z["lin"] if e[0] < t], [e for e in z["lout"] if e[0] < t])
        same = s2x == s2y and x["goals"]["R11"] == y["goals"]["R11"] and pre(x, s2x) == pre(y, s2y)
        same_pre += same
        diff_pre += not same
    adj = Counter()
    for _k, x in ctl:
        for cy, L in (x.get("cyl") or {}).items():
            for cur, q in (L.get("adjust_in") or {}).items():
                adj[f"+{cur}"] += q
            for cur, q in (L.get("adjust_out") or {}).items():
                adj[f"-{cur}"] += q
    unbalanced = sum(1 for _k, x in ctl for L in (x.get("cyl") or {}).values() if not L.get("balanced"))
    out["stock_control"] = {"fixed_stock": stock, "continuous": {g: goal(cont, g, pack=P) for g in ("C2", "LT2", "R11")},
                            "same_stock": {g: goal(ctl, g, pack=P) for g in ("C2", "LT2", "R11")}, "n": len(ctl),
                            "pre_c2_identical": same_pre, "pre_c2_different": diff_pre,
                            "adjust_total": dict(adj), "unbalanced_cycles": unbalanced,
                            "note": "효과는 C2 이후로만 평가한다. 1회차부터 이어서 실행한 결과(continuous)와 구분한다"}
    return out


def e6(ctx):
    """도전 증표 한 변수: 공급처 한 곳의 지급량만 +1."""
    src = EXP.read_bytes()
    b = Book(src)
    row = next(d for _r, d in b.rows("rewards") if d["item"] == "trial_mark" and d["event"] == "매 성공")
    b.update("rewards", {"rule": row["rule"], "item": "trial_mark"}, qty=row["qty"] + 1)
    out = {"change": f"{row['rule']} 도전 증표 {row['qty']}→{row['qty'] + 1}"}
    for name, data in (("before", src), ("after", b.save())):
        r, recs = ctx.run(data, STD, f"e6-{name}")
        out[name] = {"trial_earned": earned(recs, "trial_mark"), "trial@end": round(statistics.mean(x["bal"].get("trial_mark", 0) for _k, x in recs), 2),
                     "long39_c5": bought(recs, "long39_c5"), "t2_refine": bought(recs, "t2_refine"),
                     **{g: goal(recs, g, pack=r["pack"]) for g in ("LT3", "LT4", "LT5", "R09B")},
                     "source_attempts": tried(recs, row["source_key"])}
    return out


def e7(ctx):
    """기획자 실사용: 신규 콘텐츠·신규 품목·지급처·성장 비용·지급량을 엑셀에서 고친 뒤 실행."""
    src = EXP.read_bytes()
    out = {}
    for name, data in (("before", src), ("after", make_planner(src))):
        r, recs = ctx.run(data, STD, f"e7-{name}")
        P = r["pack"]
        d = {"G0": goal(recs, "G0", pack=P), "t1_mastery": bought(recs, "t1_mastery"), "camp39_press": bought(recs, "camp39_press"),
             "z39_rescue": tried(recs, "z39_rescue"), "ore_from_rescue": earned(recs, "ore", "R/z39_rescue/repeat"),
             "hanner_spent_mastery": round(sum(x["spend"].get("hanner|t1_mastery", 0) for _k, x in recs) / len(recs), 2)}
        if "exp39_901" in P["contents"]:
            d.update(exp39_901=tried(recs, "exp39_901"), slag_earned=earned(recs, "slag_seal"),
                     slag_spent=round(sum(q for _k, x in recs for kk, q in x["spend"].items() if kk.startswith("slag_seal|")) / len(recs), 2),
                     slag_sources={s: earned(recs, "slag_seal", s) for s in ("R/exp39_901/repeat", "R/exp39_019/repeat")})
        out[name] = d
    return out


def full_compare(ctx):
    """2,400명: 첫 실행본 vs 병목 조정안(한 변수)."""
    out = {}
    runs = {}
    for name, data in (("expansion", EXP.read_bytes()), ("adjusted", make_adjusted(EXP.read_bytes()))):
        r, recs = ctx.run(data, FULL, f"full-{name}")
        runs[name] = (r, recs)
        P = r["pack"]
        rows = {}
        for grp in ("rin_taunt", "guard_solo"):
            for o in W.ORDERS:
                rows[f"{grp}/{o}"] = goal(recs, "G0", lambda k, x, g=grp, oo=o: x["group"] == g and k[1] == oo, P)
        out[name] = {"lines": W.review_lines(P, recs), "G0": goal(recs, "G0", pack=P), "G0_by": rows,
                     "R08": goal(recs, "R08", pack=P), "G80": goal(recs, "G80", pack=P), "XC1": goal(recs, "XC1", pack=P),
                     "tide_earned": earned(recs, "tide_knot"), "ore@150": stock_at(recs, "ore", 150),
                     "exp39_003": tried(recs, "exp39_003"),
                     "zero_contents": sorted(c for c in P["contents"] if not any(x["att"].get(c) for _k, x in recs)),
                     "ledger_ok": all(abs(sum(q for _t, c2, q in x["lin"] if c2 == c) - sum(q for _t, c2, q in x["lout"] if c2 == c)
                                          - x["bal"].get(c, 0)) < 1e-6 for _k, x in recs for c in P["currencies"])}
    return out, runs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--workers", type=int, default=W.default_workers())
    ap.add_argument("--n", type=int, default=None, help="실험 표본 수(시드당). 기본 50")
    ap.add_argument("--only", default="full,e1,e2,e3,e4,e5,e6,e7")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.n:
        STD["n"] = a.n
    ctx = Ctx(a.cache or out / "cache", a.workers)
    only = a.only.split(",")
    res = {}
    rf = out / "results.json"
    if rf.exists():
        res = json.loads(rf.read_text(encoding="utf-8"))
    import hashlib
    adj = make_adjusted(EXP.read_bytes())
    res["meta"] = {"engine": W.ENGINE, "settle": W.SETTLE, "mode": "prob", "std": STD, "full": FULL,
                   "expansion_sha256": hashlib.sha256(EXP.read_bytes()).hexdigest(),
                   "adjusted_sha256": hashlib.sha256(adj).hexdigest(),
                   "adjusted_file_sha256": hashlib.sha256((WB / "last_light_expansion_39_adjusted.xlsx").read_bytes()).hexdigest(),
                   # 바이트(zip 시각)는 다를 수 있어 컴파일 팩 해시로 같은 안인지 확인한다
                   "adjusted_pack_equals_file": W.compile_source(adj)["pack_sha"]
                   == W.compile_source((WB / "last_light_expansion_39_adjusted.xlsx").read_bytes())["pack_sha"]}
    full = None
    if any(x in only for x in ("full", "e3", "e5")):
        print("2,400명 전후 비교", flush=True)
        res["full"], runs = full_compare(ctx)
        full = runs["expansion"]
    for name, fn in (("e1", e1), ("e2", e2), ("e3", e3), ("e4", e4), ("e5", e5), ("e6", e6), ("e7", e7)):
        if name not in only:
            continue
        print(name, fn.__doc__.strip().splitlines()[0], flush=True)
        res[name] = fn(ctx, full) if name in ("e3", "e5") else fn(ctx)
        rf.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rf.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(rf)


if __name__ == "__main__":
    main()
