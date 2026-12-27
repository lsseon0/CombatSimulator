"""40차 G: 성장 그래프는 목표 수가 아니라 소유자×투자 단위로 한 번만 센다(Memo식).

재현(시작판 8c037cf): axis_series는 1회차 필수 목표 수를 셌다. 130분 숙련 한 번이 G0·G80 두 목표로 장비 +2가 됐고,
가로축은 420분·1회차로 고정됐다. 기록의 inv는 투자마다 가장 이른 시각만 남겨 리오의 775분 제작이 사라졌다."""
import unittest
from pathlib import Path

from growthsim import wbrun as W
from growthsim.growth import GrowthSim
from growthsim.pack import variant_settings

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = W.compile_source(SRC.read_bytes())["pack"]

    def rec(self, **kw):
        base = {"group": "guard_solo", "play": 300.0, "starts": {"1": 0.0},
                "goals": {"G0": {"ok": True, "t": 130.0, "asg": True, "cen": False},
                          "G80": {"ok": False, "t": 130.0, "asg": True, "cen": False}},
                "invo": [[100.0, "guard_sword", "t1_craft"], [130.0, "guard_sword", "t1_mastery"]], "eq": []}
        base.update(kw)
        return base

    def test_one_mastery_is_one_growth_not_two_goals(self):
        sel = [(("c", "gear_first", 1, 0), self.rec())]
        ch = W.growth_point(self.pack, sel, 125, 130, axis="equipment")
        self.assertEqual([(x["investment"], x["delta"], x["samples"]) for x in ch], [("t1_mastery", 1, 1)])
        ev = W.growth_events(self.pack, sel[0][1])
        self.assertEqual(W._count_at(ev, 129, ["equipment"])["equipment"], 1)
        self.assertEqual(W._count_at(ev, 130, ["equipment"])["equipment"], 2)   # 제작 1 + 숙련 1
        g = sel[0][1]["goals"]
        self.assertEqual((g["G0"]["ok"], g["G80"]["ok"]), (True, False), "마감별 판정은 따로 남는다")

    def test_unequip_lowers_current_keeps_first(self):
        r = self.rec(invo=[[114.0, "guard_sword", "guard_sword.mod.a"], [200.0, "guard_sword", "guard_sword.mod.b"]],
                     eq=[[114.0, "guard_sword", "guard_sword.bash.mod", "guard_sword.mod.a"],
                         [200.0, "guard_sword", "guard_sword.bash.mod", "guard_sword.mod.b"]])
        cur = W.growth_events(self.pack, r)
        first = W._first_events(self.pack, r)
        self.assertEqual(W._count_at(cur, 150, ["action"])["action"], 1)
        self.assertEqual(W._count_at(cur, 210, ["action"])["action"], 1, "A 해제 −1, B 장착 +1")
        self.assertEqual(W._count_at(first, 210, ["action"])["action"], 2, "최초 획득은 내려가지 않는다")
        ch = W.growth_point(self.pack, [(("c", "o", 1, 0), r)], 199, 200, axis="action")
        self.assertEqual(sorted((x["investment"], x["delta"]) for x in ch),
                         [("guard_sword.mod.a", -1), ("guard_sword.mod.b", 1)])

    def test_owners_not_merged_and_horizon_not_fixed(self):
        r = self.rec(play=900.0, starts={"1": 0.0, "2": 686.0},
                     invo=[[114.0, "guard_sword", "t1_craft"], [734.0, "marksman", "t1_craft"]])
        sel = [(("c", "o", 1, 0), r)]
        own = W.owner_times(sel, "t1_craft")
        self.assertEqual(sorted((x["owner"], x["t"]) for x in own), [("guard_sword", 114.0), ("marksman", 734.0)])
        gs = W.growth_series(self.pack, {"stages": [{"key": "A", "cycle": 1, "order": 1, "minutes": 120},
                                                     {"key": "B", "cycle": 2, "order": 1, "minutes": 60}]}, sel)
        self.assertGreaterEqual(gs["points"][-1]["x"], 900)
        st = W.growth_series(self.pack, {"stages": [{"key": "A", "cycle": 1, "order": 1, "minutes": 120},
                                                     {"key": "B", "cycle": 2, "order": 1, "minutes": 60},
                                                     {"key": "C", "cycle": 3, "order": 1, "minutes": 10}]}, sel, x="stage")
        by = {p["x"]: p for p in st["points"]}
        self.assertEqual(by["A"]["equipment"], 1.0)
        self.assertEqual(by["B"]["equipment"], 2.0)                 # 686 + 60 = 746분: 리오 제작 포함
        self.assertIsNone(by["C"]["equipment"], "들어가지 않은 회차는 빈 구간")
        self.assertEqual(by["C"]["n"], 0)


class RealRecord(unittest.TestCase):
    def test_record_keeps_every_owner(self):
        pack = W.compile_source(SRC.read_bytes())["pack"]
        rec = W.run_sample(pack, "novice_25", "gear_first", 4101, 0, "prob")
        st = variant_settings(pack, settle=W.SETTLE, choice_order="gear_first")
        sim = GrowthSim(pack, "novice_25", st, seed=4101, run_index=0).run()
        want = set()
        for a, tr in sim.track.items():                              # 엔진 원시 추적에서 직접
            v = tr["t1_craft"]["invested"]
            if v is not None:
                want.add((a, round(v[0] if isinstance(v, tuple) else v, 2)))
        got = {(x["owner"], x["t"]) for x in W.owner_times([(("k",), rec)], "t1_craft")}
        self.assertEqual(got, want)
        self.assertGreaterEqual(len(got), 2, "두 캐릭터가 각각 제작")


if __name__ == "__main__":
    unittest.main()
