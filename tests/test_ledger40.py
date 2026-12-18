"""40차 H: 재고·출처·이월 검산. 표본×품목×회차마다 기초 + 수령 + 교환 유입 + 조정 − 소비 − 교환 유출 = 기말.

재현(시작판 8c037cf): 품목 상세가 출처를 상위 8개만 보여 출처 합이 총획득보다 작았다(빠른 실행 철광석 39.30 중 2.65,
한너 252.45 중 145.65). 기대값은 기록의 lin/lout(시각·품목·수량)을 회차 시작 시각으로 직접 잘라 센다."""
import unittest
from collections import Counter
from pathlib import Path

from growthsim import wbrun as W
from growthsim.campaign import ADJUST_SRC
from growthsim.growth import GrowthSim
from growthsim.pack import variant_settings
from growthsim.web.roadmap_api import PRESETS

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


class Ledger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = W.compile_source(SRC.read_bytes())
        cls.pack, cls.road = r["pack"], r["roadmap"]
        spec = dict(PRESETS["quick"])
        cls.recs = [(k, W.run_sample(cls.pack, *k, "prob")) for k in W.expand_spec(spec)[:16]]

    def test_cycle_identity_independent(self):
        for k, r in self.recs:
            starts = sorted((int(c), t) for c, t in r["starts"].items())
            prev_end = Counter()
            for cy, _t0 in starts:
                L = r["cyl"][str(cy)]
                opening = Counter(L["opening"])
                self.assertEqual(+opening, +prev_end if cy > 1 else +opening, (k, cy, "이전 기말 = 다음 기초"))
                end = Counter(L["end"])
                for cur in set(opening) | set(end) | set(L["inflow"]) | set(L["spend"]):
                    lhs = (opening[cur] + L["inflow"].get(cur, 0) - L["spend"].get(cur, 0) + L["exchange_in"].get(cur, 0)
                           - L["exchange_out"].get(cur, 0) + L.get("adjust_in", {}).get(cur, 0) - L.get("adjust_out", {}).get(cur, 0))
                    self.assertEqual(lhs, end[cur], (k, cy, cur))
                prev_end = end
            # 마지막 기말 = 기록 잔고, 그리고 장부 전체 합(lin − lout) = 잔고
            self.assertEqual(+prev_end, +Counter(r["bal"]), k)
            tot = Counter()
            for _t, c, q in r["lin"]:
                tot[c] += q
            for _t, c, q in r["lout"]:
                tot[c] -= q
            self.assertEqual(+tot, +Counter(r["bal"]), k)

    def test_sources_sum_to_earned_all_items(self):
        agg = W.aggregate(self.pack, self.road, self.recs)
        n = len(self.recs)
        for it in agg["items"]:
            if it["id"] not in self.pack["currencies"]:
                continue
            raw = sum(q for _k, r in self.recs for _t, c, q in r["lin"] if c == it["id"]) / n
            self.assertAlmostEqual(sum(v for _s, v in it["sources"]), raw, 6, it["id"])
            self.assertAlmostEqual(it["earned"], raw, 6, it["id"])
            if it["receivers"]:
                self.assertAlmostEqual(it["per_receiver"], it["earned_total"] / it["receivers"], 6)
            for cy, row in it["cycles"].items():
                self.assertEqual(row["balanced"], row["n"], (it["id"], cy))

    def test_adjust_is_recorded_not_production(self):
        st = variant_settings(self.pack, settle=W.SETTLE, choice_order="gear_first")
        sim = GrowthSim(self.pack, "novice_50", st, seed=4101, run_index=0)
        orig = sim.start_next_cycle

        def patched():
            orig()
            if sim.cycle == 2:
                sim.adjust_stock({"ore": 3, "hanner": 40})
        sim.start_next_cycle = patched
        sim.run()
        rec = W.sample_record(sim, self.pack)
        self.assertIn("2", rec["cyl"], "2회차까지 관측된 표본이어야 한다")
        L = rec["cyl"]["2"]
        self.assertTrue(L["balanced"])
        moved = {c: L.get("adjust_in", {}).get(c, 0) - L.get("adjust_out", {}).get(c, 0) for c in ("ore", "hanner")}
        self.assertEqual(moved["ore"], 3 - L["opening"].get("ore", 0))
        self.assertEqual(moved["hanner"], 40 - L["opening"].get("hanner", 0))
        self.assertIn(f"ore|{ADJUST_SRC}", rec["earn"], "출처 표기는 실험 조정으로 남는다")
        prod = sum(q for (_t, _s, src, c, q) in sim.ledger_in if c == "ore" and src != ADJUST_SRC)
        self.assertEqual(sim.earned_total["ore"], prod, "조정은 총획득(생산)이 아니다")


if __name__ == "__main__":
    unittest.main()
