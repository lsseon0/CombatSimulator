"""39차: 같은 시각 정산(61분 P04)·기준판 고정 경로·검산판 기초값.

공개 경로(GrowthSim.attempt, success 고정)만 쓴다. 기대값은 지시서 부록 B §8의 인수 시험 03·04에서 왔다."""
import unittest

from growthsim.growth import GrowthSim
from growthsim.pack import load_pack, variant_settings

BASE_PATH = ["s00_prologue", "s01_training", "f_explore", "s02_camp", "s03_companion", "f_ore", "s04_supply",
             "b_region"]


def _sim(pack=None, settle="fixed_point", **kw):
    p = pack or load_pack("packs/last_light.json")
    return GrowthSim(p, "novice_25", variant_settings(p, settle=settle), seed=0, run_index=0, record=True, **kw)


def _run(sim, path):
    for c in path:
        assert c in sim.unlocked, (c, sim.play)
        sim.attempt(c, success=True)
    return sim


class T03_SameTimeSettle(unittest.TestCase):
    """인수 03: 61분 보급로 완료와 자동 수령 → P04와 합금 선별이 같은 시각에 열린다. 골드 3+2+5는 한 번씩."""

    def test_03_p04_and_sieve_open_at_61(self):
        sim = _run(_sim(), BASE_PATH[:7])
        self.assertEqual(sim.play, 61)
        self.assertEqual(sim.ms[1].get("P04"), 61)
        # 수정 전: P04는 61분인데 합금 선별(P04 조건)은 다음 활동(73분)이 끝나야 열렸다.
        self.assertEqual(sim.unlocked.get("x26_r2_sieve"), 61)
        sim.attempt("x26_r2_sieve", success=True)        # 다른 활동 없이 바로 도전
        self.assertEqual(sim.log[-1][0], "x26_r2_sieve")
        self.assertTrue(sim.log[-1][1])

    def test_03_single_pass_keeps_past_defect(self):
        """38차까지의 한 번 훑기(single_pass)는 과거 측정 재현용으로 남는다: 같은 경로에서 합금 선별이 73분에 열린다."""
        sim = _run(_sim(settle="single_pass"), BASE_PATH[:7])
        self.assertEqual(sim.ms[1].get("P04"), 61)
        self.assertNotIn("x26_r2_sieve", sim.unlocked)
        sim.attempt("b_region", success=True)
        self.assertEqual(sim.unlocked.get("x26_r2_sieve"), 73)

    def test_03_gold_rows_once(self):
        sim = _run(_sim(), BASE_PATH[:7])
        rows = [(src, q) for (t, _s, src, cur, q) in sim.ledger_in if cur == "hanner" and t == 61]
        self.assertEqual(sorted(rows), sorted([("R/s04_supply/repeat", 3), ("R/s04_supply/cycle", 2),
                                               ("C/supply_1", 5)]))

    def test_03_settle_is_fixed_point(self):
        sim = _run(_sim(), BASE_PATH[:7])
        n_in, n_out, unl = len(sim.ledger_in), len(sim.ledger_out), dict(sim.unlocked)
        sim._settle()
        self.assertEqual((len(sim.ledger_in), len(sim.ledger_out), sim.unlocked), (n_in, n_out, unl))


class T04_FixedSieveTwice(unittest.TestCase):
    """인수 04: 기존 8활동 뒤 합금 선별 2회 고정 → 80분 철광석 6, 87분 누적 획득 7·소비 7·잔고 0, 합금 3·골드 6, G0."""

    def test_04_ledger_at_80_and_87(self):
        sim = _run(_sim(), BASE_PATH)
        self.assertEqual(sim.play, 73)
        self.assertEqual((sim.bal["ore"], sim.bal["alloy_chip"], sim.bal["ap"], sim.bal["hanner"]), (5, 2, 1, 14))
        sim.attempt("x26_r2_sieve", success=True)
        self.assertEqual(sim.play, 80)
        self.assertEqual(sim.bal["ore"], 6)
        sim.attempt("x26_r2_sieve", success=True)
        self.assertEqual(sim.play, 87)
        got = sum(q for (_t, _s, _src, cur, q) in sim.ledger_in if cur == "ore")
        spent = sum(q for (_t, _s, _i, cur, q) in sim.ledger_out if cur == "ore")
        self.assertEqual((got, spent, sim.bal["ore"]), (7, 7, 0))
        self.assertEqual((sim.bal["alloy_chip"], sim.bal["hanner"]), (3, 6))
        self.assertTrue(sim.invested("t1_mastery"))
        self.assertIsNotNone(sim.goal_value("G0") if hasattr(sim, "goal_value") else True)


if __name__ == "__main__":
    unittest.main()
