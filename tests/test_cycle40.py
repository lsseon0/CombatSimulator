"""40차 B: 회차 목표의 전역 분(t)과 회차 분(tc). 회차 시작 시각은 한 번만 뺀다.

기대값은 엔진의 원시 상태(goal_track의 달성 시각 = 전역 분, cycle_starts)에서 직접 계산한다(goal_result를 쓰지 않는다)."""
import json
import unittest
from pathlib import Path

from growthsim import wbrun as W
from growthsim.growth import GrowthSim
from growthsim.pack import variant_settings

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


class CycleMinutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = W.compile_source(EXP.read_bytes())
        cls.p = r["pack"]
        cls.sims = []
        for idx in range(6):
            st = variant_settings(cls.p, settle=W.SETTLE, choice_order="gear_first")
            sim = GrowthSim(cls.p, "expert_50", st, seed=4101, run_index=idx).run()
            cls.sims.append(sim)

    def test_global_and_cycle_minutes(self):
        checked = 0
        for sim in self.sims:
            rec = json.loads(json.dumps(W.sample_record(sim, self.p)))      # 캐시 왕복(JSON) 뒤 값
            for gid, g in self.p["goals"].items():
                cyc = g.get("cycle")
                raw = sim.goal_track[gid]["achieved"]
                if not cyc or raw is None or cyc == 1:
                    continue
                start = sim.cycle_starts.get(cyc)
                if start is None:
                    continue
                self.assertAlmostEqual(rec["goals"][gid]["t"], raw[0], places=6, msg=gid)
                self.assertAlmostEqual(rec["goals"][gid]["tc"], max(0.0, raw[0] - start), places=6, msg=gid)
                self.assertEqual(rec["goals"][gid]["pre"], raw[0] < start - 1e-9, gid)
                if raw[0] > start + 1:
                    checked += 1
        self.assertGreater(checked, 0, "회차 진입 뒤 달성한 2회차 이상 목표가 없다")

    def test_cycle_keys_are_strings(self):
        rec = W.sample_record(self.sims[0], self.p)
        self.assertTrue(all(isinstance(k, str) for k in rec["starts"]))
        self.assertEqual(rec, json.loads(json.dumps(rec)))


if __name__ == "__main__":
    unittest.main()
