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


    def test_unlock_history_survives_cycle_reset(self):
        """2회차에 열고 플레이한 활동이 다음 회차 초기화로 잠겨도 해금 이력이 남아야 한다.
        재현(8c037cf~wbrun/4): 기록의 해금 표(unl)가 마지막 회차 상태뿐이라 집계의 「해금 표본」이 「플레이 표본」보다 적었다
        (표준 400명: s01_training 해금 398 < 플레이 400 등 28개). 기대값은 엔진 원시 로그(sim.log의 시도)에서 직접 센다."""
        recs = [((("expert_50", "gear_first", 4101, i)), json.loads(json.dumps(W.sample_record(sim, self.p))))
                for i, sim in enumerate(self.sims)]
        agg = W.aggregate(self.p, None, recs)
        tried = {}
        for sim in self.sims:
            for c in {e[0] for e in sim.log if e[0] in self.p["contents"]}:
                tried[c] = tried.get(c, 0) + 1
        bad = [(c["id"], c["unlocked"], tried.get(c["id"], 0)) for c in agg["contents"] if c["unlocked"] < tried.get(c["id"], 0)]
        self.assertEqual(bad, [], "플레이한 표본보다 해금 표본이 적다(회차 초기화로 해금 이력 유실)")
        # 회차별 이력: 시도마다 그 시각 이전의 해금 기록이 있다. 회차 초기화 콘텐츠는 그 회차에 다시 연 기록이어야 한다
        checked = 0
        for (_k, rec), sim in zip(recs, self.sims):
            starts = sorted((int(k), v) for k, v in rec["starts"].items())
            hist = {}
            for t, c, cyc in rec["unlh"]:
                hist.setdefault(c, []).append((t, cyc))
            t = 0.0
            for e in sim.log:
                t += e[3]
                if e[0] not in self.p["contents"]:
                    continue
                t0 = t - e[3]
                cyc = max([k for k, v in starts if v <= t0 + 1e-9] or [1])
                before = [h for h in hist.get(e[0], []) if h[0] <= t0 + 1e-6]
                self.assertTrue(before, f"{e[0]} {t0}분 시도 전 해금 이력 없음")
                if e[0] in sim.reset_contents and cyc >= 2:
                    self.assertEqual(max(before)[1], cyc, f"{e[0]}: {cyc}회차 재해금 이력")
                    checked += 1
        self.assertGreater(checked, 0, "2회차 이상 시도가 없다")


if __name__ == "__main__":
    unittest.main()
