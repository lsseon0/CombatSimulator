"""45차 T20: 철광석 32행 기준표(지시서 9절, 59dbbd3에서 잰 값)와 정리 후 제품 결과가 같은지.

입력: packs/workbook/last_light_economy_41.xlsx · 시드 4101 · novice_25 · gear_first · 420분 · E01·E02·E08·E09 각 20명.
기대값은 지시서 표를 그대로 옮긴 것이다(제품 함수로 다시 계산하지 않는다).
실제 값은 두 갈래로 대조한다.
  1) 제품 summarize(화면·CSV·엑셀이 쓰는 비교표 행) — 부족 인원·다음 단계 대상자·해당 없음 포함 전 열.
  2) 이 파일의 독립 집계(표본 원장 tx를 직접 합산) — 생산·기존 소비·추가 소비·총소비·재고·재고 0 인원.
"""
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "packs/workbook/last_light_economy_41.xlsx"
NA = "해당 없음"

# 누적 분 | 조건 | 매 성공 지급 | 무기 강화 | 전체 인원 | 생산 | 기존 소비 | 추가 소비 | 총소비 | 재고 | 재고 0 인원 | 부족 인원 | 다음 단계 대상자
TABLE = """
60 | E01 | 4 | 없음 | 20 | 0 | 0 | 0 | 0 | 0 | 20 | 해당 없음 | 해당 없음
60 | E02 | 4 | 적용 | 20 | 0 | 0 | 0 | 0 | 0 | 20 | 0 | 0
60 | E08 | 6 | 없음 | 20 | 0 | 0 | 0 | 0 | 0 | 20 | 해당 없음 | 해당 없음
60 | E09 | 6 | 적용 | 20 | 0 | 0 | 0 | 0 | 0 | 20 | 0 | 0
120 | E01 | 4 | 없음 | 20 | 6.6 | 3.85 | 0 | 3.85 | 2.75 | 0 | 해당 없음 | 해당 없음
120 | E02 | 4 | 적용 | 20 | 6.6 | 3.85 | 0.4 | 4.25 | 2.35 | 6 | 0 | 0
120 | E08 | 6 | 없음 | 20 | 6.75 | 4.65 | 0 | 4.65 | 2.1 | 2 | 해당 없음 | 해당 없음
120 | E09 | 6 | 적용 | 20 | 6.75 | 4.65 | 0.5 | 5.15 | 1.6 | 9 | 2 | 2
150 | E01 | 4 | 없음 | 20 | 9.45 | 7.65 | 0 | 7.65 | 1.8 | 3 | 해당 없음 | 해당 없음
150 | E02 | 4 | 적용 | 20 | 9.45 | 7.65 | 0.65 | 8.3 | 1.15 | 11 | 4 | 5
150 | E08 | 6 | 없음 | 20 | 8.9 | 7.25 | 0 | 7.25 | 1.65 | 3 | 해당 없음 | 해당 없음
150 | E09 | 6 | 적용 | 20 | 8.95 | 7.1 | 0.75 | 7.85 | 1.1 | 14 | 6 | 8
180 | E01 | 4 | 없음 | 20 | 9.8 | 8.45 | 0 | 8.45 | 1.35 | 3 | 해당 없음 | 해당 없음
180 | E02 | 4 | 적용 | 20 | 9.8 | 8.45 | 1.15 | 9.6 | 0.2 | 17 | 14 | 15
180 | E08 | 6 | 없음 | 20 | 8.95 | 7.85 | 0 | 7.85 | 1.1 | 4 | 해당 없음 | 해당 없음
180 | E09 | 6 | 적용 | 20 | 8.95 | 7.55 | 1 | 8.55 | 0.4 | 17 | 16 | 17
240 | E01 | 4 | 없음 | 20 | 10.2 | 8.8 | 0 | 8.8 | 1.4 | 3 | 해당 없음 | 해당 없음
240 | E02 | 4 | 적용 | 20 | 10.2 | 8.8 | 1.25 | 10.05 | 0.15 | 18 | 17 | 18
240 | E08 | 6 | 없음 | 20 | 10.85 | 8.65 | 0 | 8.65 | 2.2 | 4 | 해당 없음 | 해당 없음
240 | E09 | 6 | 적용 | 20 | 10.85 | 8.5 | 1.35 | 9.85 | 1 | 17 | 16 | 16
300 | E01 | 4 | 없음 | 20 | 17.75 | 13.65 | 0 | 13.65 | 4.1 | 3 | 해당 없음 | 해당 없음
300 | E02 | 4 | 적용 | 20 | 19.3 | 13.2 | 4.75 | 17.95 | 1.35 | 8 | 7 | 7
300 | E08 | 6 | 없음 | 20 | 17.35 | 11.65 | 0 | 11.65 | 5.7 | 0 | 해당 없음 | 해당 없음
300 | E09 | 6 | 적용 | 20 | 17.35 | 11.9 | 4.2 | 16.1 | 1.25 | 12 | 7 | 8
360 | E01 | 4 | 없음 | 20 | 19.2 | 16.2 | 0 | 16.2 | 3 | 4 | 해당 없음 | 해당 없음
360 | E02 | 4 | 적용 | 20 | 21.95 | 15.65 | 5.05 | 20.7 | 1.25 | 9 | 5 | 5
360 | E08 | 6 | 없음 | 20 | 21.65 | 15.95 | 0 | 15.95 | 5.7 | 1 | 해당 없음 | 해당 없음
360 | E09 | 6 | 적용 | 20 | 22.65 | 16.15 | 5.7 | 21.85 | 0.8 | 13 | 2 | 2
420 | E01 | 4 | 없음 | 20 | 19.7 | 16.6 | 0 | 16.6 | 3.1 | 4 | 해당 없음 | 해당 없음
420 | E02 | 4 | 적용 | 20 | 22.45 | 16.2 | 5.15 | 21.35 | 1.1 | 10 | 5 | 5
420 | E08 | 6 | 없음 | 20 | 22.35 | 16.7 | 0 | 16.7 | 5.65 | 1 | 해당 없음 | 해당 없음
420 | E09 | 6 | 적용 | 20 | 23.15 | 16.5 | 5.85 | 22.35 | 0.8 | 12 | 1 | 1
"""
COLS = ("t", "cond", "grant", "upgrade", "n", "prod", "exist", "new", "total", "stock", "zero", "short", "den")
ITEM_NAME = "철광석"
EXPIRE, EXCHANGE, ADJUST = "@expire", "@exchange", "@experiment_adjust"


def _rows():
    out = []
    for line in TABLE.strip().splitlines():
        v = [x.strip() for x in line.split("|")]
        out.append(dict(zip(COLS, v)))
    return out


def _num(s):
    return None if s == NA else float(s)


class T20Ore32(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from growthsim import econ, wbrun
        from growthsim.workbook import source_tables
        data = SRC.read_bytes()
        res = wbrun.compile_source(data)
        combat = wbrun.combat_for(res["info"])
        T0 = source_tables(data, combat)
        conds = {c["key"]: c for c in econ.list_conditions(res["economy"])}
        run = econ.run_config(res["economy"], {"samples": 20, "seed": 4101, "minutes": 420,
                                               "cohorts": ["novice_25"], "orders": ["gear_first"]})
        cls.built = {}
        for k in ("E01", "E02", "E08", "E09"):
            pack, r, errs, _T = econ.build(T0, combat, conds[k], run)
            assert not errs, errs
            cls.built[k] = (pack, r)
        cls.results = econ.run_all(cls.built, workers=1)
        pack0 = cls.built["E01"][0]
        ids = [k for k, v in pack0["currencies"].items() if v.get("name") == ITEM_NAME]
        assert len(ids) == 1, ids
        cls.item = ids[0]
        cls.times = sorted({float(r["t"]) for r in _rows()})
        packs = {k: p for k, (p, _r) in cls.built.items()}
        cls.product = econ.summarize(cls.results, packs, cls.item, cls.times)

    def test_inputs_and_sample_counts(self):
        self.assertEqual(len(_rows()), 32)
        self.assertEqual(len(self.times), 8)
        for k, recs in self.results.items():
            self.assertEqual(len(recs), 20, k)
            self.assertEqual({(r["cohort"], r["order"]) for r in recs}, {("novice_25", "gear_first")}, k)

    def test_product_rows_match_32_row_table(self):
        bad = []
        for row in _rows():
            t = float(row["t"])
            p = self.product[row["cond"]][self.times.index(t)]
            got = {"n": p["n"], "prod": p["prod"], "exist": p["cons_exist"], "new": p["cons_new"],
                   "total": p["cons_total"], "stock": p["stock"]["mean"], "zero": round(p["zero_share"] * p["n"]),
                   "short": p["short_open_num"], "den": p["short_open_den"]}
            for k, v in got.items():
                want = _num(row[k])
                if want is None:
                    if v is not None:
                        bad.append((row["t"], row["cond"], k, "해당 없음인데", v))
                elif v is None or abs(float(v) - want) > 1e-9:
                    bad.append((row["t"], row["cond"], k, want, v))
        self.assertEqual(bad, [])

    def test_independent_ledger_sum_matches_table(self):
        """표본 원장(tx)을 이 파일 코드로만 합산: 생산·기존 소비·추가 소비·재고·재고 0 인원."""
        bad = []
        for row in _rows():
            cid, T = row["cond"], float(row["t"])
            inv = self.built[cid][0]["investments"]
            recs = self.results[cid]
            agg, zero = Counter(), 0
            for rec in recs:
                bal = (rec.get("open") or {}).get(self.item, 0)
                for (t, k, src, cur, q, _a, _cy) in rec["tx"]:
                    if cur != self.item or t > T + 1e-9:
                        continue
                    if k == 0:
                        bal += q
                        if src not in (EXCHANGE, ADJUST):
                            agg["prod"] += q
                    else:
                        bal -= q
                        if src not in (EXPIRE, EXCHANGE, ADJUST):
                            agg["new" if (inv.get(src) or {}).get("growth_system") else "exist"] += q
                agg["stock"] += bal
                zero += (bal == 0)
            n = len(recs)
            mine = {"n": n, "prod": agg["prod"] / n, "exist": agg["exist"] / n, "new": agg["new"] / n,
                    "total": (agg["exist"] + agg["new"]) / n, "stock": agg["stock"] / n, "zero": zero}
            for k, v in mine.items():
                if abs(v - float(row[k])) > 1e-9:
                    bad.append((row["t"], cid, k, row[k], v))
        self.assertEqual(bad, [])

    def test_condition_inputs_named_in_table(self):
        """매 성공 지급(4/6)과 무기 강화(신규 성장) 유무가 표와 같은 조건인지 — 이름으로만 확인."""
        for row in _rows():
            pack = self.built[row["cond"]][0]
            has_new = any((d.get("cost") or {}).get(self.item) for d in pack["investments"].values()
                          if d.get("growth_system"))
            self.assertEqual(has_new, row["upgrade"] == "적용", row["cond"])


if __name__ == "__main__":
    unittest.main()
