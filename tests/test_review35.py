"""35차 구현 검토 회귀 검사: 목표 판정 공유·비용 확보·회차 장부·관리표와 지도 일치.

숫자는 검토자가 원장에서 다시 센 값과 같은 정의를 확인한다. 게임 데이터는 바꾸지 않는다.
"""
import copy
import unittest

from growthsim import review as rv
from growthsim import timeseries as ts
from growthsim.growth_compare import build_packs, load_spec, run_compare
from growthsim.web.review_api import goal_criteria

from tests.test_review import SPEC, Fixture


def _recs(cand="C"):
    fx = Fixture.get()
    pack = fx["packs"][cand]
    return [rv.Rec(r, pack) for r in fx["recs"][cand]], pack


class GoalImport(unittest.TestCase):
    """§1 게임 목표 → 검토 기준: 조건을 잃지 않고 엔진 판정과 사람별 최초 시각이 같다."""

    def test_every_goal_matches_engine_times(self):
        Rs, pack = _recs()
        self.assertTrue(all(R.has_trace() for R in Rs))
        for gid in pack["goals"]:
            crit = goal_criteria(pack, gid)
            m = rv.evaluate(crit, Rs, pack)["metrics"][0]
            sc = m.get("source_check")
            self.assertIsNotNone(sc, gid)
            self.assertEqual(sc["different"], 0, (gid, sc.get("samples")))

    def test_conditions_kept_verbatim(self):
        _, pack = _recs()
        for gid, g in pack["goals"].items():
            crit = goal_criteria(pack, gid)
            ev = next(iter(crit["events"].values()))
            self.assertTrue(ev.get("engine_view"))
            self.assertEqual(ev.get("source_goal"), gid)
            tgt = g.get("target") or {}
            if "all" in tgt:
                for c in tgt["all"]:
                    self.assertIn(c, ev["all"], gid)
            if g.get("cycle"):
                self.assertEqual(ev.get("cycle"), g["cycle"])

    def test_case_A_C1B_150(self):
        Rs, pack = _recs()
        crit = goal_criteria(pack, "C1B")
        crit["metrics"][0]["deadline_inclusive"] = 150
        m = rv.evaluate(crit, Rs, pack)["metrics"][0]
        self.assertEqual(m["achieved"], 0)
        ev = rv._Eval(rv.validate(crit, pack), Rs, pack)
        times = [t for t in (ev.ev_time(R, "goal") for R in ev.pop) if t is not None]
        self.assertGreater(min(times), 150)
        self.assertGreater(rv.median(times), 150)

    def test_case_B_C2_cycle2_120(self):
        Rs, pack = _recs()
        crit = goal_criteria(pack, "C2")
        crit["metrics"][0]["deadline_inclusive"] = 120
        m = rv.evaluate(crit, Rs, pack)["metrics"][0]
        # 2회차 기준 120분: 회차 진입 전 시각은 쓰지 않는다
        direct = 0
        for R in Rs:
            st = R.cycle_start(2)
            t = (R.r.get("goal_times") or {}).get("C2")
            if st is not None and t is not None and t - st <= 120 + 1e-9:
                direct += 1
        self.assertEqual(m["achieved"], direct)

    def test_missing_trace_is_hold_not_zero(self):
        fx = Fixture.get()
        pack = fx["packs"]["C"]
        recs = []
        for r in fx["recs"]["C"][:10]:
            r = dict(r)
            r.pop("trace", None)
            recs.append(rv.Rec(r, pack))
        crit = goal_criteria(pack, "C1B")
        res = rv.evaluate(crit, recs, pack)
        m = res["metrics"][0]
        self.assertEqual(m["verdict"], "hold")
        self.assertTrue(m.get("needs_rerun"))


class CostSecured(unittest.TestCase):
    """§2 비용 확보 ≥ 투자, 같은 시각 순서 보존."""

    def test_cost_ready_not_below_invested(self):
        Rs, pack = _recs()
        for iid in ("t1_craft", "t1_mastery"):
            c = {"label": "x", "events": {
                "cr": {"event": "condition", "cond": {"type": "cost_ready", "investment": iid}},
                "iv": {"event": "condition", "cond": {"type": "investable", "investment": iid}},
                "dn": {"event": "first_invested", "investment": iid}},
                "metrics": [{"key": k, "kind": "rate_by_deadline", "event": k, "deadline_inclusive": 150}
                            for k in ("cr", "iv", "dn")]}
            got = {m["key"]: m["achieved"] for m in rv.evaluate(c, Rs, pack)["metrics"]}
            self.assertGreaterEqual(got["cr"], got["iv"], iid)
            self.assertGreaterEqual(got["iv"], got["dn"], iid)
            h = rv.cost_history(Rs, pack, iid, 150)
            self.assertEqual(h["paid"], got["dn"])
            self.assertGreaterEqual(h["secured"], h["invested"])

    def test_same_time_secured_then_spent_is_instant(self):
        iv = [(5.0, 5.0)]
        self.assertEqual(rv.first_true(iv), 5.0)
        self.assertTrue(rv._covers(iv[0], 5.0))
        self.assertFalse(rv.held_at(iv, 5.0))  # 같은 시각에 쓴 뒤에는 보유가 아니다
        self.assertFalse(rv.held_at(iv, 5.5))


class CycleLedger(unittest.TestCase):
    """§6 회차 장부: 누적 시각과 회차 시각을 섞지 않는다."""

    def test_cycle2_gold_by_cumulative_150(self):
        Rs, pack = _recs()
        c = {"label": "x", "events": {"g": {"event": "condition",
                                            "cond": {"type": "balance", "currency": "hanner", "min": 1, "cycle": 2}}},
             "metrics": [{"key": "g", "kind": "rate_by_deadline", "event": "g", "deadline_inclusive": 150}]}
        m = rv.evaluate(c, Rs, pack)["metrics"][0]
        self.assertEqual(m["achieved"], 0)
        self.assertGreater(min(R.cycle_start(2) for R in Rs if R.cycle_start(2) is not None), 150)

    def test_first_short_never_negative(self):
        Rs, pack = _recs()
        d = rv.wallet_detail(Rs, pack, "alloy_chip", 10, "cycle_minutes", 2)
        fs = d["first_short"]
        if fs.get("n"):
            self.assertGreaterEqual(fs["p50"], 0)

    def test_seed3101_run0_opening_and_spend(self):
        Rs, pack = _recs()
        R0 = next(R for R in Rs if R.r["seed"] == 3101 and R.r["run"] == 0)
        st = R0.cycle_start(2)
        x = R0.totals("hanner", st, cyc=2)
        # 원장 순서: 이전 회차 행은 기초, 2회차 진입 비용은 2회차 지출
        led = [r for r in R0.r["ledger"] if r[2] == "hanner"]
        before = sum((q if k in ("in", "xin") else -q if k in ("out", "xout") else 0)
                     for t, k, c, q, _w, cy in led if cy is not None and cy < 2) \
            + R0.r.get("opening", {}).get("hanner", 0)
        self.assertEqual(x["open"], before)
        self.assertEqual(x["bal"], x["open"] + x["in"] - x["out"])
        w = rv.wallet([R0], pack, 0, "cycle_minutes", 2)
        row = next(r for r in w["rows"] if r["currency"] == "hanner")
        self.assertEqual(row["opening"], x["open"])
        self.assertEqual(row["spent"], x["out"])

    def test_items_use_cycle_basis(self):
        Rs, pack = _recs()
        d = rv.wallet(Rs, pack, 0, "cycle_minutes", 2)
        self.assertGreater(d["observed"], 0)


class WalletMapAgree(unittest.TestCase):
    """§6-E 숙련 50분 시드 3101: 5회차 이월만 있고 거래 없는 합금을 지도도 남긴다."""

    @classmethod
    def setUpClass(cls):
        spec = copy.deepcopy(load_spec(SPEC))
        spec["candidates"] = {"C": spec["candidates"]["C"]}
        spec["baseline"] = "C"
        out, *_ = run_compare(spec, runs=40, seeds=[3101], cohorts=["expert_50"], modes=["linked"],
                              workers=2, records=True)
        cls.pack = build_packs(spec)["C"][1]
        cls.recs = [rv.Rec(r, cls.pack) for r in out["records"]["linked"]["C|expert_50"]]
        cls.series = out["results"]["linked"]["C|expert_50"]["timeseries"]

    def test_cycle5_carry(self):
        w = rv.wallet(self.recs, self.pack, 0, "cycle_minutes", 5)
        row = next(r for r in w["rows"] if r["currency"] == "alloy_chip")
        cyc = (self.series.get("cyc") or {}).get("5")
        if not w["observed"]:
            self.skipTest("5회차 진입자 없음")
        self.assertIsNotNone(cyc)
        m = cyc["cur"].get("alloy_chip")
        self.assertIsNotNone(m, "이월 재고만 있는 재화도 지도에 남아야 한다")
        self.assertAlmostEqual(m["mean"][0], row["balance"], places=3)
        self.assertEqual(row.get("holders"), sum(1 for R in self.recs if R.cycle_start(5) is not None
                                                 and R.totals("alloy_chip", R.cycle_start(5), cyc=5)["bal"] > 0))


class LedgerRows(unittest.TestCase):
    def test_engine_order_kept(self):
        fx = Fixture.get()
        for r in fx["recs"]["C"][:5]:
            self.assertTrue(r.get("ledger_ordered"))


if __name__ == "__main__":
    unittest.main()
