"""40차 F: 장비 우선은 임박한 장비 투자 비용을 보호하고, 마감 압박이 있으면 스토리보다 부족분 활동을 고른다.

재현(시작판 8c037cf): 빠른 실행 장비 우선 20명 중 6명이 선택 변형(mod.a·mod.b)을 장비 숙련보다 먼저 샀고, 그중 4명(heavy.mod.a)은
장비에 남은 비용과 같은 재화(한너)를 깎았다. 73분 고정 경로에서 G80(80분) 마감 7분 전에도 스토리를 골랐다(exp39_001).
기대값은 실행 기록의 거래(lin/lout)·투자 시각을 직접 읽어 센다(제품 판정 함수를 쓰지 않는다)."""
import copy
import unittest
from pathlib import Path

from growthsim import roadmap as RM
from growthsim import wbrun as W
from growthsim.growth import GrowthSim
from growthsim.pack import variant_settings
from growthsim.web.roadmap_api import PRESETS

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


def bal_at(rec, t):
    b = {}
    for a, c, q in rec["lin"]:
        if a <= t:
            b[c] = b.get(c, 0) + q
    for a, c, q in rec["lout"]:
        if a <= t:
            b[c] = b.get(c, 0) - q
    return b


class GearFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = W.compile_source(SRC.read_bytes())
        cls.pack = cls.r["pack"]
        cls.recs = [((c, o, s, i), W.run_sample(cls.pack, c, o, s, i, "prob"))
                    for (c, o, s, i) in W.expand_spec(PRESETS["quick"]) if o == "gear_first"]

    def test_no_competing_choice_purchase_before_gear(self):
        gear = self.pack["policies"]["gear_first_investments"]
        cost = {g: self.pack["investments"][g]["cost"] for g in gear}
        competing, early = [], 0
        for k, rec in self.recs:
            first = self.pack["policies"]["groups"][rec["group"]]["priority_first"]
            ts = [rec["inv"].get(g) for g in gear]
            gdone = None if None in ts else max(ts)
            for ch in first:
                t = rec["inv"].get(ch)
                if t is None or (gdone is not None and t >= gdone):
                    continue
                left = {}
                for g in gear:
                    if rec["inv"].get(g) is None or rec["inv"][g] > t:
                        for c, n in cost[g].items():
                            left[c] = left.get(c, 0) + n
                bp_ready = all(h in rec["hold"] and rec["hold"][h][0] <= t
                               for g in gear for cnd in self.pack["investments"][g].get("requires", [])
                               if cnd["type"] == "item" for h in [cnd["item"]])
                b = bal_at(rec, t)
                used = self.pack["investments"][ch].get("cost", {})
                hit = [c for c in used if c in left and b.get(c, 0) < left[c]]
                if bp_ready and hit:
                    competing.append((k, ch, t, hit))
                early += 1
        self.assertEqual(competing, [], "임박한 장비 비용을 깎는 선택 결제")
        self.assertGreater(early, 0, "보유품으로 막힌 동안에는 선택 성장을 살 수 있어야 한다(영구 대기 아님)")

    def test_hold_reason_recorded_and_choice_first_unaffected(self):
        st = variant_settings(self.pack, settle=W.SETTLE, choice_order="gear_first")
        sim = GrowthSim(self.pack, "novice_25", st, seed=4101, run_index=1).run()
        reasons = {r for h in sim.holds.values() for r in h}
        self.assertTrue(any(r.startswith("gear_first:") for r in reasons), reasons)
        st2 = variant_settings(self.pack, settle=W.SETTLE, choice_order="choice_first")
        sim2 = GrowthSim(self.pack, "novice_25", st2, seed=4101, run_index=1).run()
        self.assertFalse(any(r.startswith("gear_first:") for h in sim2.holds.values() for r in h))
        grp = self.pack["policies"]["groups"][sim2.group]["priority_first"]
        self.assertEqual(sim2.priority[:len(grp)], grp, "선택 우선: 지정 선택 성장을 먼저 시도")


class DeadlineChoice(unittest.TestCase):
    def test_need_before_story_when_story_would_miss(self):
        r = W.compile_source(SRC.read_bytes())
        sim = RM.replay(r["pack"])
        sim.record = True
        self.assertEqual(sim.play, 73)
        pick = sim.choose()
        lc = sim.last_choice
        self.assertEqual(lc["reason"], "deadline:need_before_story")
        self.assertNotEqual(sim.contents[pick]["kind"], "story")
        self.assertEqual(lc["remaining"], 7.0)                     # G80 80분 − 73분
        self.assertLess(lc["need_minutes"], 7.0)
        self.assertGreaterEqual(lc["need_minutes"] + lc["story_minutes"], 7.0)
        self.assertEqual(sim.contents[lc["story"]]["kind"], "story", "탈락한 차선 후보와 이유를 남긴다")

    def test_story_first_when_deadline_is_far(self):
        r = W.compile_source(SRC.read_bytes())
        pack = copy.deepcopy(r["pack"])
        pack["goals"]["G80"]["deadline"]["value"] = 200
        sim = RM.replay(pack)
        sim.record = True
        pick = sim.choose()
        self.assertEqual(sim.last_choice["reason"], "story:progress")
        self.assertEqual(sim.contents[pick]["kind"], "story")


if __name__ == "__main__":
    unittest.main()
