"""성장 팩: 목표 달성률 정의, 같은 시각 처리 순서, 보상안 재생, 데이터로 콘텐츠 추가."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from growthsim.cli import main
from growthsim.growth import GrowthSim, replay
from growthsim.growth_batch import aggregate, linked_variants, reference_table, run_cells, run_replay
from growthsim.pack import PackError, load_pack, variant_settings

ROOT = Path(__file__).resolve().parent.parent
PACK = load_pack()
OVERLAY = ROOT / "packs" / "overlays" / "eighth_content_frost_cave.json"

TR, OP, SC, ES, CA, CH, FI = ("merc_training", "ruined_outpost", "ore_scout", "supply_escort", "outpost_captain",
                              "snow_chase", "snow_final")


def mk(cohort="novice_50", pack=None, **kw):
    pack = pack or PACK
    return GrowthSim(pack, cohort, variant_settings(pack, **kw), seed=1, record=True)


def drive(sim, steps):
    for c, ok in steps:
        sim.attempt(c, success=ok)
    return sim


def fill(sim, until, content=TR, ok=False):
    """보상 없이(실패로) 시간을 채운다. 관측을 기한까지 잇기 위함."""
    while sim.play < until:
        sim.attempt(content, success=ok)
    return sim


# 플랜 B + 유보: 대장 2회 성공으로 휘장 3, T1 숙련 완료. 설원 결전은 건드리지 않음.
G1_VIA_B = [(TR, True), (OP, True), (CA, True), (SC, True), (CA, True)]


class GoalDefinition(unittest.TestCase):
    def test_boss_cleared_but_g1_missed(self):
        s = drive(mk(timing="reserve"), [(TR, True), (OP, True), (CA, True), (CH, True), (TR, True), (TR, True), (FI, True)])
        self.assertIn(FI, s.first_clear)
        self.assertLess(s.first_clear[FI], 100)
        fill(s, 100)
        r = s.goal_result("G1")
        self.assertFalse(r["achieved"])
        self.assertEqual(r["status"], "material_short")       # 휘장 1개뿐: 숙련 비용 부족
        self.assertEqual(r["first_incomplete"], "t1_mastery")

    def test_g1_achieved_without_final_boss(self):
        s = drive(mk(plan="B", timing="reserve"), G1_VIA_B)
        fill(s, 100)
        r = s.goal_result("G1")
        self.assertTrue(r["achieved"])
        self.assertNotIn(FI, s.first_clear)
        self.assertEqual(s.goal_value("G1"), 2)

    def test_materials_enough_but_withheld(self):
        # 방호구 우선 + 유보에서 방호구(Hanner 20)를 지키느라 살 수 있는 T1 제작을 미룬다.
        pack = load_pack(sets=['investments.armor.cost={"ore":3,"hanner":20}'])
        s = drive(mk(pack=pack, priority="armor_first", timing="reserve"), [(TR, True), (OP, True), (CA, True), (SC, True)])
        self.assertTrue(s.investable("t1_craft"))
        fill(s, 100)
        r = s.goal_result("G1")
        self.assertEqual(r["status"], "withheld")
        self.assertTrue(r["investable"])
        self.assertFalse(r["completed"])
        self.assertIsNotNone(s.inv_track["t1_craft"]["investable"])
        same = drive(mk(pack=pack, priority="armor_first", timing="immediate"), [(TR, True), (OP, True), (CA, True), (SC, True)])
        self.assertIn("t1_craft", same.done)

    def test_hold_policy_withholds_g0(self):
        s = fill(drive(mk(timing="hold"), [(TR, True)]), 25)
        r = s.goal_result("G0")
        self.assertEqual(r["status"], "withheld")
        self.assertTrue(r["investable"])

    def test_g1_achieved_g2_missed(self):
        s = fill(drive(mk(plan="B", timing="reserve"), G1_VIA_B), 200)
        self.assertTrue(s.goal_result("G1")["achieved"])
        r = s.goal_result("G2")
        self.assertFalse(r["achieved"])
        self.assertEqual(r["status"], "prereq_locked")
        self.assertEqual(r["blocked_by"], ["T2 설계도"])

    def test_g2_blocked_by_earlier_stage(self):
        s = fill(drive(mk(), [(TR, True), (OP, True), (CA, True), (CH, True)]), 200)
        r = s.goal_result("G2")
        self.assertEqual(r["status"], "prereq_locked")
        self.assertIn("T1 숙련", r["blocked_by"])

    def test_deadline_boundary_inclusive(self):
        t = drive(mk(plan="B", timing="reserve"), G1_VIA_B).inv_track["t1_mastery"]["invested"][0]
        for dl, ok in ((t, True), (t - 1, False)):
            pack = load_pack(sets=[f"goals.G1.deadline.value={dl}"])
            s = fill(drive(mk(pack=pack, plan="B", timing="reserve"), G1_VIA_B), 200)
            self.assertEqual(s.goal_result("G1")["achieved"], ok, dl)

    def test_weapon_target_not_substitutable(self):
        pack = load_pack(sets=['investments.t1_mastery.effects=[{"stat":"attack","line":"weapon","value":1}]',
                               'validation.allow_unreachable_goals=["G2"]'])
        s = fill(drive(mk(pack=pack, plan="B", timing="reserve"), G1_VIA_B), 100)
        self.assertIn("node_counter", s.done)
        self.assertEqual(s.stat("attack"), 2)             # 무기 1 + 전용 반격 노드 1
        self.assertEqual(s.goal_value("G1"), 1)           # 목표는 무기 계통만
        r = s.goal_result("G1")
        self.assertEqual(r["status"], "stat_short")
        self.assertTrue(r["completed"])

    def test_investable_recorded_right_before_deduction(self):
        s = mk(timing="hold")
        s.bal["ap"] += 1                                   # 정리 단계 없이 바로 구매
        self.assertIsNone(s.inv_track["node_recovery"]["investable"])
        s.invest("node_recovery")
        tr = s.inv_track["node_recovery"]
        self.assertEqual(tr["investable"], tr["invested"])

    def test_boss_does_not_end_observation(self):
        for i in range(40):
            s = GrowthSim(PACK, "expert_50", variant_settings(PACK), seed=3, run_index=i).run()
            if FI in s.first_clear and s.first_clear[FI] < 150:
                self.assertGreaterEqual(s.play, 200)
                self.assertTrue(s.finished)
                return
        self.fail("설원 결전을 일찍 깬 표본이 없음")

    def test_censored_separate_from_confirmed(self):
        pack = load_pack(sets=["observation.max_sessions=3"])
        res = run_cells(pack, [("k", "novice_25", variant_settings(pack), 1)], 60)["k"]
        a = aggregate(pack, res)["goals"]["G2"]
        self.assertGreater(a["status"]["censored"], 0)
        self.assertEqual(sum(a["status"].values()), 60)
        self.assertEqual(a["population"], 60)
        self.assertAlmostEqual(a["achievement_rate"], a["status"]["achieved"] / 60)

    def test_denominator_keeps_everyone(self):
        res = run_cells(PACK, [("k", "novice_25", variant_settings(PACK), 2)], 200)["k"]
        for gid, g in aggregate(PACK, res)["goals"].items():
            self.assertEqual(sum(g["status"].values()), 200, gid)
            self.assertAlmostEqual(g["achievement_rate"], g["achieved"] / 200)
            self.assertLessEqual(g["achieved"], g["completed"])
            self.assertLessEqual(g["completed"], g["investable"])


class SameTimeOrder(unittest.TestCase):
    def test_reward_claim_invest_goal_order(self):
        pack = load_pack(sets=["reward_rules.R/supply_escort/repeat.grant.ore=0"])
        s = drive(mk(pack=pack, timing="reserve"), [(TR, True), (OP, True), (CA, True)])
        self.assertNotIn("t1_craft", s.done)
        s.attempt(ES, success=True)
        ev = s.events[-1]
        self.assertEqual([r["id"] for r in ev["rewards"]], ["R/supply_escort/repeat", "R/supply_escort/first"])
        self.assertEqual([c["id"] for c in ev["claims"]], ["C/escort_supply"])
        self.assertEqual([i["id"] for i in ev["investments"]], ["t1_craft"])
        t = s.play
        self.assertEqual(s.claimed["C/escort_supply"], t)
        self.assertEqual(s.inv_track["t1_craft"]["invested"][0], t)
        self.assertEqual(s.inv_track["t1_craft"]["investable"][0], t)


class EscortSupply(unittest.TestCase):
    def test_claimed_once(self):
        s = drive(mk(), [(TR, True), (OP, True), (ES, True), (ES, True), (ES, True)])
        self.assertEqual(sum(1 for x in s.ledger_in if x[2] == "C/escort_supply"), 2)   # 광석·Hanner 한 줄씩
        self.assertFalse(s.claim("C/escort_supply"))
        self.assertEqual(s.bal["trust"], 1)                                             # 신뢰는 소비하지 않음

    def test_no_claim_variant(self):
        s = drive(mk(claims=False), [(TR, True), (OP, True), (ES, True)])
        self.assertNotIn("C/escort_supply", s.claimed)
        self.assertTrue(s.claimable("C/escort_supply"))
        self.assertTrue(s.claim("C/escort_supply"))
        self.assertFalse(s.claim("C/escort_supply"))

    def test_claim_needs_trust(self):
        s = drive(mk(claims=False), [(TR, True), (OP, True)])
        self.assertFalse(s.claim("C/escort_supply"))


class RewardPlans(unittest.TestCase):
    def emblems(self, plan, steps):
        s = drive(mk(plan=plan, timing="hold"), steps)
        return s.earned_total["emblem"]

    def test_plan_b_sequence(self):
        base = [(TR, True), (OP, True)]
        got = [self.emblems("B", base + [(CA, True)] * k) for k in range(1, 6)]
        self.assertEqual(got, [2, 3, 3, 4, 5])
        self.assertEqual([self.emblems("A", base + [(CA, True)] * k) for k in range(1, 6)], [1, 2, 3, 4, 5])

    def test_plan_c_counts_escort_after_captain_only(self):
        steps = [(TR, True), (OP, True), (ES, True), (ES, True), (CA, True), (ES, True)]
        self.assertEqual(self.emblems("C", steps), 1)
        self.assertEqual(self.emblems("C", steps + [(ES, False), (ES, True)]), 2)
        self.assertEqual(self.emblems("C", steps + [(ES, True), (ES, True), (ES, True)]), 2)   # 한 번만

    def test_reference_log_table(self):
        rows = reference_table(PACK)["rows"]
        third = [r for r in rows if r["content"] == CA and r["success"]][2]
        self.assertEqual({p: v["total"] for p, v in third["plans"].items()}, {"A": 3, "B": 3, "C": 4})
        self.assertIn("R/supply_escort/emblem_bonus_C", sum((r["plans"]["C"]["rules"] for r in rows), []))

    def test_replay_same_log_only_payout_changes(self):
        s = GrowthSim(PACK, "novice_25", variant_settings(PACK), seed=5, run_index=1).run()
        sims = {p: replay(PACK, s.log, p, cohort="novice_25") for p in "ABC"}
        for p, r in sims.items():
            self.assertEqual(r.log, s.log, p)
        a = sims["A"].earned_total
        for cur in ("ore", "hanner", "xp", "frostcore"):
            self.assertEqual(sims["B"].earned_total[cur], a[cur])
            self.assertEqual(sims["C"].earned_total[cur], a[cur])
        self.assertIn(sims["C"].earned_total["emblem"] - a["emblem"], (0, 1))

    def test_replay_batch_b_equals_a_at_third(self):
        res = run_replay(PACK, runs=30, seeds=[1], cohorts=["expert_50"])
        eq = res["cohorts"]["expert_50"]["vs_base_at_checkpoint"]
        self.assertEqual(eq["B"][3]["equal_share"], 1.0)
        self.assertEqual(eq["B"][1]["equal_share"], 0.0)
        self.assertGreaterEqual(eq["C"][2]["mean_diff"], 0)
        self.assertLessEqual(eq["C"][2]["mean_diff"], 1)


class DataOnlyContent(unittest.TestCase):
    def setUp(self):
        self.pack = load_pack(overlays=[OVERLAY])

    def test_engine_has_no_content_ids(self):
        for f in (ROOT / "growthsim").glob("*.py"):
            text = f.read_text(encoding="utf-8")
            for cid in ("frost_cave", "outpost_captain", "supply_escort", "t1_mastery"):
                self.assertNotIn(cid, text, f"{f.name}: {cid}")

    def test_unlock_reward_and_choice(self):
        s = drive(mk(pack=self.pack), [(TR, True), (OP, True), (CA, True)])
        self.assertNotIn("frost_cave", s.unlocked)
        s.attempt(CH, success=True)
        self.assertIn("frost_cave", s.unlocked)
        s.attempt("frost_cave", success=True)
        srcs = {x[2] for x in s.ledger_in}
        self.assertIn("R/frost_cave/repeat", srcs)
        self.assertIn("R/frost_cave/first", srcs)
        self.assertEqual(s.bal["frostcore"], 3)

    def test_aggregated(self):
        res = run_cells(self.pack, [("k", "expert_50", variant_settings(self.pack), 1)], 50)["k"]
        a = aggregate(self.pack, res)
        self.assertIn("frost_cave", a["contents"])
        self.assertGreater(a["contents"]["frost_cave"]["attempts_mean"], 0)
        self.assertIn("frost_cave", a["auxiliary_first_clear"])
        srcs = set().union(*(st["inflow_by_source"] for st in a["stages"]))
        self.assertIn("R/frost_cave/repeat:frostcore", srcs)


class PackValidation(unittest.TestCase):
    def test_bad_reference(self):
        with self.assertRaisesRegex(PackError, r"contents.ruined_outpost.unlock\[0\].content"):
            load_pack(sets=['contents.ruined_outpost.unlock=[{"type":"cleared","content":"nope"}]'])

    def test_bad_condition_type_and_cost(self):
        with self.assertRaisesRegex(PackError, r"unlock\[0\].type"):
            load_pack(sets=['contents.ruined_outpost.unlock=[{"type":"magic"}]'])
        with self.assertRaisesRegex(PackError, r"investments.armor.cost.xp"):
            load_pack(sets=['investments.armor.cost={"xp":5}'])
        with self.assertRaisesRegex(PackError, r"goals.G1.required_investments\[0\]"):
            load_pack(sets=['goals.G1.required_investments=["nope"]'])

    def test_overlay_missing_profile_rate(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"contents": {"x": {"name": "X", "minutes": {"success": 3, "fail": 2}, "unlock": []}}}, f)
        with self.assertRaisesRegex(PackError, r"profiles.novice.success.x"):
            load_pack(overlays=[f.name])


class BatchAndCli(unittest.TestCase):
    def test_variants(self):
        v = linked_variants(PACK)
        self.assertEqual(len(v), 16)
        self.assertFalse(dict(v)["A_noclaim|weapon_first|immediate"]["settings"]["claims"])

    def test_workers_identical(self):
        cells = [("k", "novice_25", variant_settings(PACK, plan="C"), 4)]
        a = run_cells(PACK, cells, 40, 1)["k"]
        b = run_cells(PACK, cells, 40, 2)["k"]
        self.assertEqual(json.dumps(aggregate(PACK, a), sort_keys=True, default=str),
                         json.dumps(aggregate(PACK, b), sort_keys=True, default=str))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "b.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["growth", "batch", "--runs", "5", "--seeds", "1", "2", "--cohorts", "novice_25",
                           "--inflow", "A", "C", "--priority", "weapon_first", "--timing", "immediate", "--json", str(out)])
            self.assertEqual(rc, 0)
            self.assertIn("성장 달성률", buf.getvalue())
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["metadata"]["pack"]["id"], "frontier")
            self.assertEqual(len(data["rows"]), 2)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["growth", "run", "--overlay", str(OVERLAY), "--cohort", "expert_50"]), 0)
                self.assertEqual(main(["growth", "validate", "--set", "goals.G1.deadline.unit=\"days\""]), 2)


if __name__ == "__main__":
    unittest.main()
