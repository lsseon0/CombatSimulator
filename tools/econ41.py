"""41차 경제 실험 일괄 실행(명령줄). 엑셀 원본의 실험조건 표(또는 --only)로 조건을 만들고 모두 실행해 비교표를 출력한다.

실행: python tools/econ41.py [--source packs/workbook/last_light_economy_41.xlsx] [--item hanner] [--t 420]
      [--workers 4] [--samples 20] [--json out.json]
결과 수치는 원장(tx)에서만 계산한다. 기대값을 맞추려고 데이터·계산을 바꾸지 않는다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from growthsim import econ, wbrun  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=str(ROOT / "packs" / "workbook" / "last_light_economy_41.xlsx"))
    ap.add_argument("--item", action="append")
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--workers", type=int, default=max(1, min(8, (os.cpu_count() or 2))))
    ap.add_argument("--samples", type=int, default=None)
    ap.add_argument("--only", default=None, help="조건 키 쉼표 목록")
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    data = Path(a.source).read_bytes()
    res = wbrun.compile_source(data)
    if res.get("pack") is None:
        print("원본 오류:", [e["message"] for e in res["errors"][:5]])
        return 2
    combat = wbrun.combat_for(res["info"])
    from growthsim.workbook import source_tables
    tables = source_tables(data, combat)
    eco = res["economy"]
    conds = econ.list_conditions(eco)
    if a.only:
        keep = set(a.only.split(","))
        conds = [c for c in conds if c["key"] in keep]
    run = econ.run_config(eco, {"samples": a.samples} if a.samples else None)
    pl = econ.plan(conds, run)
    print(f"조건 {pl['conditions']}개 × 표본 {pl['per_condition']} = 실행 {pl['total']}회 "
          f"(유형 {len(pl['cohorts'])} × 순서 {len(pl['orders'])} × {pl['samples']}, 시드 {pl['seed']}, {pl['minutes']:g}분)")
    built, packs = {}, {}
    for c in conds:
        pack, r, errs, _T = econ.build(tables, combat, c, run)
        if errs:
            print("조건 오류", c["key"], errs)
            return 2
        built[c["key"]] = (pack, r)
        packs[c["key"]] = pack
    t0 = time.time()
    results = econ.run_all(built, workers=a.workers)
    print(f"실행 {time.time() - t0:.1f}초")
    items = a.item or ["hanner", "ore", "ap", "grip_leather"]
    T = a.t or run["minutes"]
    out = {"plan": pl, "tables": {}}
    names = {c["key"]: c["name"] for c in conds}
    for it in items:
        summ = econ.summarize(results, packs, it, eco.get("obs_times") or [T])
        rows = econ.table_rows(conds, summ, names, T)
        out["tables"][it] = {f"{t:g}": econ.table_rows(conds, summ, names, t) for t in (eco.get("obs_times") or [T])}
        print(f"\n== {it} · {T:g}분 (1인 평균) ==")
        print(f"{'조건':<44}{'생산':>8}{'기존소비':>9}{'신규소비':>9}{'총소비':>8}{'재고':>8}{'중앙':>6}{'0비율':>7}{'부족률':>7}")
        for r in rows:
            f = lambda v, d=2: "-" if v is None else f"{v:.{d}f}"  # noqa: E731
            print(f"{r['name']:<44}{f(r['prod']):>8}{f(r['cons_exist']):>9}{f(r['cons_new']):>9}{f(r['cons_total']):>8}"
                  f"{f(r['stock']):>8}{f(r['median'], 1):>6}{f(r['zero_share']):>7}{f(r['short_rate']):>7}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
