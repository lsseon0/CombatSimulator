import unittest

from growthsim.config import ConfigError, deep_merge, load_raw, resolve
from growthsim.engine import EntryRejected, Simulation
from growthsim.stats import percentile, run_batch
from growthsim.theory import acquisition_params, run_acquisition, theoretical

RAW = load_raw()


def sim_for(scenario="origin", profile="novice_25", forced=None, overrides=None, seed=1, **kw):
    ov = dict(overrides or {})
    if forced is not None:
        ov = deep_merge(ov, {"combat": {"forced_rate": forced}})
    cfg = resolve(RAW, scenario, ov)
    return Simulation(cfg, profile, seed=seed, **kw)


def play(s, content, forced_success=None):
    """입장 규칙을 지키는 직접 호출. 회차 남은 시간이 모자랄 때만 다음 회차를 연다."""
    try:
        return s.attempt(content, forced_success)
    except EntryRejected as e:
        if s.session and "남은 시간" in e.reason:
            s.start_session()
            return s.attempt(content, forced_success)
        raise


class FixedSuccessPath(unittest.TestCase):
    """docs/03 「검증할 순서」: 확정 성공 고정 경로."""

    def test_training_then_zone_twice(self):
        s = sim_for(forced=1.0)
        r = play(s, "training")
        self.assertTrue(r["success"])
        self.assertEqual(s.account.nodes["shared_survival"], 1)  # 첫 공용 어빌리티
        self.assertFalse(s.account.blueprint)

        r = play(s, "zone_boss")
        self.assertTrue(s.account.blueprint)                     # 계정 설계도
        self.assertEqual(s.char.nodes["exclusive_attack"], 1)    # 두 번째 어빌리티(전용)
        self.assertTrue(s.char.weapon)                           # 현재 캐릭터 무기 제작
        self.assertEqual(s.char.mastery, 0)
        self.assertIn("blueprint", r["milestones"])
        self.assertIn("weapon", r["milestones"])

        r = play(s, "zone_boss")
        self.assertEqual(s.char.mastery, 1)                      # 숙련 1단계
        self.assertIn("mastery_1", r["milestones"])
        # 타임스탬프는 따로 기록된다
        self.assertEqual(s.milestones["blueprint"]["minutes"], 12)
        self.assertEqual(s.milestones["weapon"]["minutes"], 12)
        self.assertEqual(s.milestones["mastery_1"]["minutes"], 20)
        self.assertTrue(s.account.ledger.consistent())

    def test_policy_run_with_forced_success_reaches_final(self):
        s = sim_for(forced=1.0)
        summary = s.run(10)
        self.assertTrue(summary["finished"])
        self.assertEqual([e["content"] for e in s.events if e["type"] == "attempt"],
                         ["training", "zone_boss", "final_boss"])
        self.assertIn("final_clear", s.milestones)
        self.assertIn("blueprint", s.milestones)


class CharacterSwitch(unittest.TestCase):
    def test_account_shared_character_separate(self):
        s = sim_for(forced=1.0)
        play(s, "training")
        play(s, "zone_boss")
        play(s, "zone_boss")
        xp, level = s.account.xp, s.account.journey_level
        s.switch_character("char2")
        # 계정 공유
        self.assertEqual(s.account.xp, xp)
        self.assertEqual(s.account.journey_level, level)
        self.assertTrue(s.account.blueprint)
        self.assertEqual(s.account.nodes["shared_survival"], 1)
        # 캐릭터 분리
        self.assertEqual(s.char.nodes["exclusive_attack"], 0)
        self.assertFalse(s.char.weapon)
        self.assertEqual(s.char.mastery, 0)
        self.assertEqual(s.stats(), {"attack": 0, "survival": 1})
        # 최초 보상은 계정 단위라 두 번째 캐릭터에서도 재지급되지 않는다
        ap_before = s.account.ability_points
        play(s, "zone_boss")
        self.assertEqual(s.account.ability_points, ap_before)
        # 두 번째 캐릭터도 같은 설계도로 자기 무기를 따로 제작한다
        s.account.ledger.add("common", 10, "test")
        s.account.ledger.add("hanner", 10, "test")
        spends = s.switch_character("char2")
        self.assertTrue(s.char.weapon)
        self.assertTrue(any(x["item"] == "weapon_craft" for x in spends))
        self.assertEqual(s.account.ledger.spent_by_sink[("common", "weapon_craft")], 8)
        # 원래 캐릭터의 진행은 유지된다
        s.switch_character("char1")
        self.assertTrue(s.char.weapon)
        self.assertEqual(s.char.mastery, 1)
        self.assertEqual(s.char.nodes["exclusive_attack"], 1)
        self.assertTrue(s.account.ledger.consistent())


class RewardsAndFailures(unittest.TestCase):
    def test_first_reward_not_regranted(self):
        s = sim_for(forced=1.0)
        for _ in range(3):
            play(s, "training")
        self.assertEqual(s.account.xp, 10 + 10 * 3)
        self.assertEqual(s.account.ledger.gained_by_source[("common", "training")], 6)
        for _ in range(4):
            play(s, "zone_boss")
        self.assertEqual(s.account.ledger.gained_by_source[("common", "zone_boss:first")], 2)
        self.assertEqual(s.account.ledger.gained_by_source[("boss", "zone_boss")], 8)
        self.assertEqual(s.account.nodes["shared_survival"] + s.char.nodes["exclusive_attack"], 2)
        self.assertEqual(s.account.ability_points, 0)
        self.assertTrue(s.account.ledger.consistent())

    def test_failure_gives_nothing_and_records_time(self):
        s = sim_for(forced=0.0)
        r = play(s, "training")
        self.assertFalse(r["success"])
        self.assertEqual(r["rewards"], {})
        self.assertEqual(s.account.xp, 0)
        self.assertEqual(s.fail_minutes, 3)
        self.assertEqual(s.play_minutes, 3)
        self.assertNotIn("training", s.account.first_clears)
        with self.assertRaises(EntryRejected):
            play(s, "zone_boss")  # 입장 조건 미충족

    def test_failure_time_by_content(self):
        s = sim_for(forced=1.0)
        play(s, "training")
        play(s, "zone_boss")
        before = dict(s.account.ledger.balance)
        play(s, "zone_boss", False)
        play(s, "final_boss", False)
        self.assertEqual(s.fail_minutes, 5 + 7)
        self.assertEqual(s.fail_minutes_by_content["zone_boss"], 5)
        self.assertEqual(s.fail_minutes_by_content["final_boss"], 7)
        self.assertEqual(s.account.ledger.balance, before)
        self.assertEqual(s.play_minutes, 4 + 8 + 5 + 7)

    def test_spending_exact(self):
        s = sim_for(forced=1.0)
        play(s, "training")
        play(s, "zone_boss")
        play(s, "zone_boss")
        led = s.account.ledger
        self.assertEqual(led.spent, {"common": 4, "hanner": 6, "boss": 4})
        self.assertEqual(led.gained, {"common": 2 + 3 + 1, "hanner": 2 + 3 + 3, "boss": 4})
        self.assertEqual(led.balance, {"common": 2, "hanner": 2, "boss": 0})
        self.assertTrue(led.consistent())

    def test_final_boss_entry_without_weapon(self):
        s = sim_for("control_drop", forced=1.0, overrides={"weapon": {"direct": {"drop_chance": 0.0}}})
        play(s, "training")
        play(s, "zone_boss")
        self.assertFalse(s.char.weapon)
        r = play(s, "final_boss")
        self.assertTrue(r["success"])

    def test_stat_gear_waits_for_weapon_craft(self):
        """재료가 겹치면 무기 제작 우선: 제작 전에는 제작 비용을 남겨야 스탯 장비를 산다."""
        s = sim_for(forced=1.0)
        play(s, "training")
        s.account.ledger.add("common", 6, "test")  # common 8, 설계도 없음
        s._invest([], [])
        self.assertFalse(s.char.stat_gear)
        s.account.ledger.add("common", 4, "test")  # common 12 = 8 + 제작 예약 4
        s._invest([], [])
        self.assertTrue(s.char.stat_gear)


class SpecExamples(unittest.TestCase):
    """docs/02 경계 검증 예시."""

    def _direct(self, drop, cost=6, first_boss=2):
        ov = {"contents": {"zone_boss": {"first_reward": {"boss": first_boss}}},
              "weapon": {"direct": {"drop_chance": drop, "craft_cost": {"boss": cost}}}}
        s = sim_for("control_hybrid" if drop else "control_craft", forced=1.0, overrides=ov)
        play(s, "training")
        return s

    def test_craft_after_second_success(self):
        s = self._direct(0.0)
        play(s, "zone_boss")
        self.assertFalse(s.char.weapon)
        play(s, "zone_boss")
        self.assertTrue(s.char.weapon)
        self.assertEqual(s.account.ledger.balance["boss"], 0)
        self.assertEqual(s.account.ledger.spent["boss"], 6)

    def test_drop_100_percent(self):
        s = self._direct(1.0)
        play(s, "zone_boss")
        self.assertTrue(s.char.weapon)
        self.assertEqual(s.account.ledger.spent["boss"], 0)

    def test_hybrid_drop_first_no_spend(self):
        s = sim_for("control_hybrid", forced=1.0, overrides={"weapon": {"direct": {"drop_chance": 1.0}}})
        play(s, "training")
        s.account.first_clears.add("zone_boss")
        s.account.ledger.add("boss", 6, "test")
        play(s, "zone_boss")  # 이 성공으로 8개 충족 + 드롭
        self.assertTrue(s.char.weapon)
        self.assertEqual(s.account.ledger.spent["boss"], 0)
        self.assertEqual(s.account.ledger.balance["boss"], 8)
        # 획득 후 드롭 판정은 중단된다
        draws = s.reward_rng.getstate()
        play(s, "zone_boss")
        self.assertEqual(draws, s.reward_rng.getstate())


class Reproducibility(unittest.TestCase):
    def test_same_seed_same_result(self):
        a = sim_for(seed=7).run(10)
        b = sim_for(seed=7).run(10)
        self.assertEqual(a, b)
        runs = [sim_for(seed=8, run_index=i).run(10)["play_minutes"] for i in range(20)]
        self.assertGreater(len(set(runs)), 1)

    def test_batch_reproducible_and_worker_independent(self):
        r1 = run_batch(RAW, ["origin"], ["novice_25"], runs=300, seed=3)
        r2 = run_batch(RAW, ["origin"], ["novice_25"], runs=300, seed=3, workers=2)
        self.assertEqual(r1, r2)

    def test_combat_stream_independent_of_reward_policy(self):
        """같은 시도 순서라면 보상 정책(드롭 확률)이 달라도 전투 판정이 같다."""
        outcomes = []
        for scenario in ("control_craft", "control_drop", "control_hybrid"):
            s = sim_for(scenario, profile="novice_25", seed=11, overrides={"combat": {"min_rate": 0.5, "max_rate": 0.5}})
            s.account.first_clears.update({"training", "zone_boss"})
            outcomes.append([play(s, "zone_boss")["success"] for _ in range(30)])
        self.assertEqual(outcomes[0], outcomes[1])
        self.assertEqual(outcomes[0], outcomes[2])


class BatchInvariants(unittest.TestCase):
    def test_budget_ledger_and_non_reach(self):
        rep = run_batch(RAW, ["origin", "control_drop", "origin_alpha_cooldown"], runs=300, seed=5)
        for sc in rep["scenarios"]:
            for p in sc["profiles"]:
                self.assertEqual(p["ledger_errors"], 0)
                self.assertEqual(p["budget_violations"], 0)
                for m in p["milestones"].values():
                    if m["applicable"]:
                        self.assertEqual(m["reached"] + m["not_reached"], p["runs"])
                        self.assertEqual(m["not_reached_goal_first"] + m["not_reached_timeout"], m["not_reached"])

    def test_session_budget_respected_in_log(self):
        s = sim_for(profile="novice_25", seed=4)
        s.run(10)
        for e in s.events:
            if e["type"] == "session_end":
                self.assertLessEqual(e["used"], 25)
                self.assertGreaterEqual(e["unused"], 0)
        total = sum(e["used"] for e in s.events if e["type"] == "session_end")
        self.assertEqual(total, s.play_minutes)

    def test_never_reaching_is_reported(self):
        rep = run_batch(RAW, ["origin"], ["novice_25"], runs=50, seed=1,
                        max_sessions=1)
        rep_fail = run_batch(deep_merge(RAW, {"combat": {"forced_rate": 0.0}}), ["origin"], ["novice_25"], runs=20, seed=1)
        m = rep_fail["scenarios"][0]["profiles"][0]["milestones"]["final_clear"]
        self.assertEqual(m["rate"], 0)
        self.assertEqual(m["not_reached_timeout"], 20)
        self.assertIsNone(m["minutes"]["p50"])
        self.assertTrue(rep["scenarios"][0]["profiles"][0]["runs"] == 50)

    def test_alpha_cooldown_picks_training(self):
        s = sim_for("origin_alpha_cooldown", forced=1.0, overrides={"policy": {"try_final_on_unlock": False}})
        s.start_session()
        play(s, "training")
        play(s, "zone_boss")
        self.assertFalse(s.is_ready("zone_boss"))
        self.assertEqual(s.choose(), "training")
        play(s, "training")
        play(s, "training")
        self.assertTrue(s.is_ready("zone_boss"))


class ConfigAndTheory(unittest.TestCase):
    def test_short_session_rejected(self):
        with self.assertRaises(ConfigError):
            resolve(deep_merge(RAW, {"profiles": {"novice_25": {"session_minutes": 10}}}), "origin")

    def test_unknown_scenario(self):
        with self.assertRaises(ConfigError):
            resolve(RAW, "nope")

    def test_percentile_nearest_rank(self):
        self.assertEqual(percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.9), 9)
        self.assertEqual(percentile([1, 2], 0.5), 1)
        self.assertIsNone(percentile([], 0.5))

    def test_theory_matches_doc(self):
        ref = RAW["acquisition_experiment"]["reference"]
        for key, pol in RAW["acquisition_experiment"]["policies"].items():
            p, cap, _ = acquisition_params(resolve(RAW, pol["scenario"]))
            th = theoretical(p, cap, 5)
            self.assertAlmostEqual(th["mean"], ref[key]["mean"], places=3)
            self.assertEqual(th["p50"], ref[key]["p50"])
            self.assertEqual(th["p90"], ref[key]["p90"])
            self.assertAlmostEqual(th["tail"], ref[key]["tail"], places=4)

    def test_sample_close_to_theory(self):
        res = run_acquisition(RAW, trials=20000, seed=9)
        for r in res["rows"]:
            self.assertAlmostEqual(r["sample"]["mean"], r["theory"]["mean"], delta=0.05)
            self.assertEqual(r["sample"]["p90"], r["theory"]["p90"])


if __name__ == "__main__":
    unittest.main()
