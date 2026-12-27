"""42차 경제 실험 원장 전수 대조(제품 집계 함수와 독립).

경제 실험판(packs/workbook/last_light_economy_41.xlsx)의 14조건 × 160표본(유형 4 × 순서 2 × 20, 시드 4101, 420분)
= 2,240회를 돌리고, 각 표본 기록을 이 파일의 코드로만 읽어 아래를 센다.

1. 원장 수지: 기초(엔진이 따로 남긴 기초, 없으면 0) + T 이하 원장 합 = 엔진 최종 잔고(T = 그 조건의 종료 분)인지.
   품목 12개 전부, 골드는 따로 센다(지시문의 「2,240건 중 1,692건」).
2. 종료 뒤 거래: 종료 분보다 늦은 시각의 정산(마감 위반) 수와 대표 거래.
3. 원장 감사: 음수 잔고, 결제 묶음 ≠ 단계 비용(부분 차감), 초기화 없이 같은 단계 재결제.
4. 비교 지점 14조건 × 8시각 × 12품목 = 1,344곳: 제품 summarize의 생산·기존소비·신규소비·평균 재고가
   이 파일의 독립 합산과 같은지.
5. E05 420분 부족량: 같은 표본 원장으로 옛 정의(대상마다 잔고를 따로 뺌)와 42차 정의(열린 다음 단계 비용을
   모두 더한 뒤 잔고를 한 번 뺌), 분모(대상자 / 전체 표본)를 나란히 계산.

엔진·제품 버전과 상관없이 같은 파일을 쓴다(옛 판은 git worktree로 꺼내 PYTHONPATH만 바꿔 돌린다).
실행: PYTHONPATH=. python tools/econ42_audit.py --out DIR [--samples 20] [--workers 4]
비교: python tools/econ42_audit.py --compare BEFORE.json AFTER.json --out DIR   (Markdown 요약)
결과는 DIR/audit.json(·summary.md)에 쓴다. 사용자 데이터·개인 경로는 쓰지 않는다.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = "packs/workbook/last_light_economy_41.xlsx"
EXPIRE, EXCHANGE, ADJUST = "@expire", "@exchange", "@experiment_adjust"   # 엔진 장부의 특수 출처 ID(campaign.py와 같은 문자열)
EPS = 1e-9


def _kind(inv, k, src):
    """거래 분류(독립 구현): 지급 / 환급 / 교환 유입 / 기존 소비 / 신규 소비 / 교환 유출 / 소멸."""
    if k == 0:
        return "ex_in" if src == EXCHANGE else "refund" if src == ADJUST else "prod"
    if src == EXPIRE:
        return "expired"
    if src in (EXCHANGE, ADJUST):
        return "ex_out"
    return "new" if (inv.get(src) or {}).get("growth_system") else "exist"


def _targets(inv):
    """신규 성장 대상 → {sys, start, stages: {단계: (투자 키, 비용)}} (팩의 투자 정의를 직접 읽는다)."""
    out = {}
    for iid, d in inv.items():
        if d.get("growth_system"):
            t = out.setdefault(d["growth_target"], {"sys": d["growth_system"], "stages": {}})
            t["stages"][d["growth_stage"]] = (iid, {k: v for k, v in (d.get("cost") or {}).items() if v})
    for t in out.values():
        t["start"] = min(t["stages"]) - 1
    return out


def _stages(rec, targets, T, reset_sys, use_resets):
    """시각 T의 대상별 (현재 단계, 다음 단계 비용 또는 None, 다음 단계 열림).
    현재 단계 = T 이하 결제 묶음의 마지막 단계(여러 캐릭터면 최댓값). use_resets면 회차 초기화(gres) 뒤 시작 단계로."""
    iid_of = {iid: (tk, s) for tk, t in targets.items() for s, (iid, _c) in t["stages"].items()}
    ev = defaultdict(list)
    seen = set()
    for (t, k, src, cur, q, a, cy) in rec["tx"]:
        if k == 1 and src in iid_of and t <= T + EPS and (t, src, a, cy) not in seen:
            seen.add((t, src, a, cy))
            tk, s = iid_of[src]
            ev[tk].append((t, cy or 1, 1, a, s))
    if use_resets:
        for (t, c, _n) in rec.get("gres") or []:
            if float(t) <= T + EPS:
                for tk, tg in targets.items():
                    if tg["sys"] in reset_sys:
                        ev[tk].append((float(t), int(c), 0, None, None))
    opened = defaultdict(bool)
    for (a, iid, pm, _it, _ivd) in rec.get("gtr") or []:
        if pm is not None and pm <= T + EPS:
            opened[iid] = True
    out = {}
    for tk, tg in targets.items():
        cur = {}
        for (t, cy, kind, a, s) in sorted(ev.get(tk, []), key=lambda x: (x[0], x[1], x[2])):
            if kind == 0:
                cur = {x: tg["start"] for x in cur}
            else:
                cur[a] = s
        st = max(cur.values()) if cur else tg["start"]
        nxt = tg["stages"].get(st + 1)
        out[tk] = (st, nxt[1] if nxt else None, bool(nxt and opened[nxt[0]]))
    return out


def _stock(rec, item, T):
    bal = (rec.get("open") or {}).get(item, 0)
    for (t, k, src, cur, q, a, cy) in rec["tx"]:
        if cur == item and t <= T + EPS:
            bal += q if k == 0 else -q
    return bal


def run_audit(samples, workers, items_limit=None):
    sys.path.insert(0, str(Path.cwd()))
    from growthsim import econ, wbrun
    from growthsim.workbook import source_tables
    data = (Path.cwd() / SRC).read_bytes()
    res = wbrun.compile_source(data)
    combat = wbrun.combat_for(res["info"])
    T0 = source_tables(data, combat)
    conds = econ.list_conditions(res["economy"])
    run = dict(econ.run_config(res["economy"]), samples=samples)
    built, names = {}, {}
    for c in conds:
        b = econ.build(T0, combat, c, run)
        pack, r, errs = b[0], b[1], b[2]
        if errs:
            raise SystemExit(f"{c['key']} 조건 오류: {errs[:2]}")
        built[c["key"]] = (pack, r)
        names[c["key"]] = c.get("name")
    t_start = time.time()
    results = econ.run_all(built, workers=workers)
    elapsed = time.time() - t_start
    any_pack = next(iter(built.values()))[0]
    items = [k for k, v in any_pack["currencies"].items() if v.get("kind") != "progress"]   # 원본 순서, 진행 지표 제외
    items = items[:items_limit] if items_limit else items
    times = [float(x) for x in range(0, int(run["minutes"]) + 1, int(run.get("bins") or 60))]

    out = {"source": SRC, "seed": run["seed"], "minutes": run["minutes"], "cohorts": run["cohorts"], "orders": run["orders"],
           "samples_per": samples, "conditions": len(built), "runs": sum(len(v) for v in results.values()),
           "items": items, "times": times, "elapsed_s": round(elapsed, 1),
           "engine_has_open": all("open" in r and r["open"] is not None for v in results.values() for r in v),
           "per_cond": {}, "identity": {"runs_bad_any": 0, "runs_bad_gold": 0, "cells_bad": 0, "cells": 0},
           "late": {"runs": 0, "tx": 0, "example": None}, "audit": Counter(), "audit_examples": [],
           "points": {"total": 0, "bad": 0, "bad_examples": [], "skipped_product": None},
           "point_values": {}, "sample_digest": {}}
    gold = "hanner" if "hanner" in items else items[0]
    for cid, recs in results.items():
        pack, r = built[cid]
        inv = pack["investments"]
        end = float(r["minutes"])
        pc = {"name": names[cid], "runs": len(recs), "bad_gold": 0, "bad_any": 0, "late_tx": 0}
        out["sample_digest"][cid] = [
            {"key": f"{rec['cohort']}|{rec['order']}|{rec['idx']}",
             "tx": len(rec["tx"]),
             "sha": hashlib.sha256(json.dumps([rec["tx"], rec.get("bal"), rec.get("open"), rec.get("gtr"), rec.get("gres")],
                                              sort_keys=True, default=str).encode()).hexdigest()[:20]}
            for rec in recs]
        for rec in recs:
            # 1) 원장 수지(종료 분까지) vs 엔진 최종 잔고
            bad_any = False
            for it in items:
                calc = _stock(rec, it, end)
                eng = (rec.get("bal") or {}).get(it, 0)
                out["identity"]["cells"] += 1
                if calc != eng:
                    out["identity"]["cells_bad"] += 1
                    bad_any = True
                    if it == gold:
                        pc["bad_gold"] += 1
            pc["bad_any"] += bad_any
            # 2) 종료 뒤 정산
            late = [x for x in rec["tx"] if x[0] > end + EPS]
            if late:
                out["late"]["runs"] += 1
                out["late"]["tx"] += len(late)
                pc["late_tx"] += len(late)
                if out["late"]["example"] is None:
                    x = late[0]
                    out["late"]["example"] = {"cond": cid, "cohort": rec["cohort"], "order": rec["order"], "idx": rec["idx"],
                                              "t": x[0], "kind": "지급" if x[1] == 0 else "소비", "src": x[2], "item": x[3],
                                              "qty": x[4], "end": end}
            # 3) 감사
            bal = Counter(rec.get("open") or {})
            for (t, k, src, cur, q, a, cy) in rec["tx"]:
                if t > end + EPS:
                    continue
                bal[cur] += q if k == 0 else -q
                if bal[cur] < 0:
                    out["audit"]["negative"] += 1
            groups = {}
            for (t, k, src, cur, q, a, cy) in rec["tx"]:
                if k == 1 and src in inv and t <= end + EPS:
                    groups.setdefault((t, src, a, cy), Counter())[cur] += q
            reset_sys = set((pack.get("campaign") or {}).get("reset_growth") or [])
            resets = sorted((float(t), int(c)) for (t, c, _n) in rec.get("gres") or [])
            seen = set()
            for (t, src, a, cy), paid in groups.items():
                cost = Counter({k: v for k, v in (inv[src].get("cost") or {}).items() if v})
                if paid != cost:
                    out["audit"]["partial"] += 1
                    if len(out["audit_examples"]) < 5:
                        out["audit_examples"].append({"cond": cid, "t": t, "src": src, "paid": dict(paid), "cost": dict(cost)})
                owner = "account" if inv[src].get("scope") == "account" else a
                ep = sum(1 for (rt, rc) in resets if (rt, rc) <= (t, cy or 1)) if inv[src].get("growth_system") in reset_sys else 0
                if (src, owner, ep) in seen:
                    out["audit"]["duplicate"] += 1
                seen.add((src, owner, ep))
        out["identity"]["runs_bad_gold"] += pc["bad_gold"]
        out["identity"]["runs_bad_any"] += pc["bad_any"]
        out["per_cond"][cid] = pc
        # 4) 비교 지점: 제품 summarize vs 독립 합산(평균)
        for it in items:
            prod_rows = econ.summarize({cid: recs}, {cid: pack}, it, times)[cid]
            for ti, T in enumerate(times):
                agg = Counter()
                for rec in recs:
                    agg["stock"] += _stock(rec, it, T)
                    for (t, k, src, cur, q, a, cy) in rec["tx"]:
                        if cur == it and t <= T + EPS:
                            agg[_kind(inv, k, src)] += q
                n = len(recs)
                mine = {"prod": agg["prod"] / n, "cons_exist": agg["exist"] / n, "cons_new": agg["new"] / n,
                        "stock": agg["stock"] / n}
                out["point_values"][f"{cid}|{T:g}|{it}"] = [mine["prod"], mine["cons_exist"], mine["cons_new"], mine["stock"]]
                row = prod_rows[ti]
                theirs = {"prod": row.get("prod"), "cons_exist": row.get("cons_exist"), "cons_new": row.get("cons_new"),
                          "stock": (row.get("stock") or {}).get("mean") if isinstance(row.get("stock"), dict) else row.get("stock")}
                out["points"]["total"] += 1
                diff = {k: (mine[k], theirs[k]) for k in mine
                        if theirs[k] is None or abs(mine[k] - float(theirs[k])) > 1e-9}
                if diff:
                    out["points"]["bad"] += 1
                    if len(out["points"]["bad_examples"]) < 8:
                        out["points"]["bad_examples"].append({"cond": cid, "t": T, "item": it, "diff": diff})
    out["audit"] = dict(out["audit"])
    out["gold"] = gold
    # 5) E05 420분 부족량(같은 표본 원장)
    out["e05_shortage"] = shortage_e05(results, built, gold)
    out["metrics_420"] = metrics(results, built, gold)
    return out


def shortage_e05(results, built, item):
    if "E05" not in results:
        return None
    pack, r = built["E05"]
    T = float(r["minutes"])
    targets = _targets(pack["investments"])
    reset_sys = set((pack.get("campaign") or {}).get("reset_growth") or [])
    rows = []
    for rec in results["E05"]:
        stock = _stock(rec, item, T)
        variants = {}
        for label, use_resets in (("resets", True), ("no_resets", False)):
            st = _stages(rec, targets, T, reset_sys, use_resets)
            holder_any = any(nx is not None and op for (_s, nx, op) in st.values())
            costs = [nx[item] for (_s, nx, op) in st.values() if nx is not None and op and nx.get(item)]
            variants[label] = {"holder_any": holder_any, "holder_item": bool(costs),
                               "per_target": sum(max(0, c - stock) for c in costs), "summed": max(0, sum(costs) - stock),
                               "n_open": len(costs), "need": sum(costs)}
        rows.append({"cohort": rec["cohort"], "order": rec["order"], "idx": rec["idx"], "stock": stock,
                     "end_bal": (rec.get("bal") or {}).get(item, 0), **{f"{k}": v for k, v in variants.items()}})
    n = len(rows)

    def mean(vals):
        return sum(vals) / len(vals) if vals else None
    rep = {"n": n, "item": item, "t": T}
    for lab in ("resets", "no_resets"):
        h_any = [x for x in rows if x[lab]["holder_any"]]
        h_item = [x for x in rows if x[lab]["holder_item"]]
        rep[lab] = {
            "holders_any": len(h_any), "holders_item": len(h_item),
            "old_per_target_mean_holders": mean([x[lab]["per_target"] for x in h_any]),
            "summed_mean_holders": mean([x[lab]["summed"] for x in h_any]),
            "summed_mean_holders_item": mean([x[lab]["summed"] for x in h_item]),
            "summed_mean_all": mean([x[lab]["summed"] for x in rows]),
            "multi_open": sum(1 for x in h_any if x[lab]["n_open"] >= 2)}
    # 대표 표본: 두 정의 차이가 가장 큰 표본 하나(같은 원장)
    ex = max(rows, key=lambda x: x["resets"]["summed"] - x["resets"]["per_target"])
    rep["example"] = {k: ex[k] for k in ("cohort", "order", "idx", "stock", "end_bal")}
    rep["example"].update({"need": ex["resets"]["need"], "n_open": ex["resets"]["n_open"],
                           "per_target": ex["resets"]["per_target"], "summed": ex["resets"]["summed"]})
    return rep


def metrics(results, built, item):
    """조건별 420분(종료 분) 골드 평균: 생산·기존·신규 소비·재고(T 이하 원장) — 전후 비교용."""
    out = {}
    for cid, recs in results.items():
        pack, r = built[cid]
        inv = pack["investments"]
        T = float(r["minutes"])
        agg = Counter()
        for rec in recs:
            agg["stock"] += _stock(rec, item, T)
            agg["bal"] += (rec.get("bal") or {}).get(item, 0)
            for (t, k, src, cur, q, a, cy) in rec["tx"]:
                if cur == item and t <= T + EPS:
                    agg[_kind(inv, k, src)] += q
        n = len(recs)
        out[cid] = {k: agg[k] / n for k in ("prod", "exist", "new", "expired", "stock", "bal")}
        out[cid]["active_new"] = sorted({d["growth_system"] for d in inv.values() if d.get("growth_system")})
    return out


def compare(before, after):
    L = ["# 42차 원장 전수 대조 — 수정 전후", ""]
    L.append(f"원본 {after['source']} · 시드 {after['seed']} · {after['minutes']}분 · 유형 {len(after['cohorts'])} × 순서 "
             f"{len(after['orders'])} × {after['samples_per']} = 조건당 {after['runs'] // after['conditions']}표본 · "
             f"{after['conditions']}조건 = {after['runs']}회 · 비교 지점 {after['points']['total']}곳")
    L += ["", "| 항목 | 수정 전 | 수정 후 |", "|---|---:|---:|"]
    rows = [("원장(종료 분까지) ≠ 엔진 골드 잔고 실행 수", before["identity"]["runs_bad_gold"], after["identity"]["runs_bad_gold"]),
            ("품목 하나라도 다른 실행 수", before["identity"]["runs_bad_any"], after["identity"]["runs_bad_any"]),
            ("다른 품목 칸 수(실행 × 품목)", before["identity"]["cells_bad"], after["identity"]["cells_bad"]),
            ("종료 분 뒤 정산 거래 수", before["late"]["tx"], after["late"]["tx"]),
            ("종료 분 뒤 정산이 있는 실행 수", before["late"]["runs"], after["late"]["runs"]),
            ("감사: 음수 잔고", before["audit"].get("negative", 0), after["audit"].get("negative", 0)),
            ("감사: 부분 차감", before["audit"].get("partial", 0), after["audit"].get("partial", 0)),
            ("감사: 초기화 없이 재결제", before["audit"].get("duplicate", 0), after["audit"].get("duplicate", 0)),
            ("비교 지점 불일치(제품 집계 ≠ 독립 합산)", before["points"]["bad"], after["points"]["bad"]),
            ("엔진 독립 기초 기록", "없음" if not before["engine_has_open"] else "있음", "있음" if after["engine_has_open"] else "없음")]
    L += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    ex = before["late"]["example"]
    if ex:
        L += ["", f"대표 거래(수정 전): {ex['cond']} · {ex['cohort']} · {ex['order']} · 표본 {ex['idx']} — 종료 {ex['end']:g}분인데 "
              f"{ex['t']:g}분에 {ex['kind']} {ex['item']} {ex['qty']} (출처 {ex['src']}). 엔진 최종 잔고에는 들어가고 420분 원장에는 없다."]
    L += ["", "## 조건별 420분 골드 평균(T 이하 원장) — 전후", "",
          "| 조건 | 활성 신규 성장(전 → 후) | 생산 전 → 후 | 기존 소비 전 → 후 | 신규 소비 전 → 후 | 재고 전 → 후 | 엔진 잔고 전 → 후 | 원장≠엔진 실행 전 → 후 |",
          "|---|---|---:|---:|---:|---:|---:|---:|"]
    for cid, a in after["metrics_420"].items():
        b = before["metrics_420"].get(cid, {})
        f = lambda k: f"{b.get(k, 0):.3f} → {a[k]:.3f}"  # noqa: E731
        L.append(f"| {cid} {after['per_cond'][cid]['name']} | {', '.join(b.get('active_new', [])) or '없음'} → "
                 f"{', '.join(a['active_new']) or '없음'} | {f('prod')} | {f('exist')} | {f('new')} | {f('stock')} | {f('bal')} | "
                 f"{before['per_cond'].get(cid, {}).get('bad_gold', '-')} → {after['per_cond'][cid]['bad_gold']} |")
    pa, pb = after.get("point_values"), before.get("point_values")
    if pa and pb:
        keys = sorted(set(pa) | set(pb))
        diff = [k for k in keys if pa.get(k) != pb.get(k)]
        L += ["", "## 비교 지점 값 직접 대조(조건 × 시각 × 품목, 반올림 전 독립 합산)", "",
              f"전 {len(pb)}곳 · 후 {len(pa)}곳 · 값이 완전히 같은 곳 {len(keys) - len(diff)} · 다른 곳 {len(diff)}"
              + ("" if not diff else " — 예: " + "; ".join(f"{k} {pb.get(k)} → {pa.get(k)}" for k in diff[:5]))]
    da, db = after.get("sample_digest"), before.get("sample_digest")
    if da and db:
        n = same = 0
        bad = []
        for cid in sorted(set(da) | set(db)):
            xa = {x["key"]: x["sha"] for x in da.get(cid, [])}
            xb = {x["key"]: x["sha"] for x in db.get(cid, [])}
            for k in sorted(set(xa) | set(xb)):
                n += 1
                if xa.get(k) == xb.get(k):
                    same += 1
                elif len(bad) < 5:
                    bad.append(f"{cid}|{k}")
        L += ["", "## 표본별 원장·잔고·성장 이력 대조(거래 목록 · 최종 잔고 · 기초 · 성장 단계 · 회차 초기화의 해시)", "",
              f"표본 {n}개 중 같은 것 {same} · 다른 것 {n - same}" + (f" — 예: {', '.join(bad)}" if bad else "")]
    for tag, d in (("수정 전 원장", before.get("e05_shortage")), ("수정 후 원장", after.get("e05_shortage"))):
        if not d:
            continue
        r_, nr = d["resets"], d["no_resets"]
        L += ["", f"## E05 {d['t']:g}분 {d['item']} 부족량 — {tag}(표본 {d['n']}명)", "",
              "| 정의 | 분모 | 평균 |", "|---|---:|---:|",
              f"| 옛 정의: 대상마다 잔고를 따로 뺀 합(초기화 무시) | 다음 단계 열린 {nr['holders_any']}명 | {nr['old_per_target_mean_holders']:.5f} |",
              f"| 합산 기준: 열린 다음 단계 비용 합 − 잔고 1회(초기화 무시) | {nr['holders_any']}명 | {nr['summed_mean_holders']:.5f} |",
              f"| 합산 기준(초기화 무시) | 전체 {d['n']}명 | {nr['summed_mean_all']:.5f} |",
              f"| 42차: 합산 기준 + 회차 초기화 반영 | 골드가 드는 다음 단계 열린 {r_['holders_item']}명 | {r_['summed_mean_holders_item']:.5f} |",
              f"| 42차: 합산 기준 + 회차 초기화 반영 | 전체 {d['n']}명 | {r_['summed_mean_all']:.5f} |",
              "", f"다음 단계가 둘 이상 동시에 열린 표본: {nr['multi_open']}명(초기화 무시) / {r_['multi_open']}명(반영). "
              f"대표 표본 {d['example']['cohort']} · {d['example']['order']} · {d['example']['idx']}: 잔고 {d['example']['stock']}, "
              f"열린 다음 단계 {d['example']['n_open']}개 비용 합 {d['example']['need']} → 대상별 차감 {d['example']['per_target']}, "
              f"합산 {d['example']['summed']}."]
    L += ["", f"제품 집계 불일치 예(수정 후): {json.dumps(after['points']['bad_examples'][:3], ensure_ascii=False) if after['points']['bad'] else '없음'}"]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--samples", type=int, default=20)
    ap.add_argument("--workers", type=int, default=max(1, min(8, (os.cpu_count() or 2))))
    ap.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.compare:
        b, c = (json.loads(Path(p).read_text(encoding="utf-8")) for p in a.compare)
        (out / "summary.md").write_text(compare(b, c), encoding="utf-8")
        print((out / "summary.md").read_text(encoding="utf-8"))
        return
    res = run_audit(a.samples, a.workers)
    (out / "audit.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("runs", "identity", "late", "audit", "points", "elapsed_s")}, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
