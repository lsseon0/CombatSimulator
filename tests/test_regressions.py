"""검토 결함 회귀 테스트 (기준 커밋 80cf556에서 재현된 사례)."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from growthsim.cli import main
from growthsim.config import ConfigError, deep_merge, load_raw, resolve
from growthsim.engine import EntryRejected, Ledger, Simulation
from growthsim.stats import run_batch
from growthsim.theory import acquisition_params, run_acquisition, sampled, summarize_sample, theoretical

RAW = load_raw()


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as e:  # argparse 사용 오류
            code = e.code
    return code, out.getvalue(), err.getvalue()


def rng_states(s):
    return s.combat_rng.getstate(), s.reward_rng.getstate()


class NegativeCost(unittest.TestCase):
    """결함 1: 음수 비용으로 재화가 늘어남."""

    def test_validate_rejects_negative_cost_with_path(self):
        code, _, err = cli("validate", "--set", "weapon.blueprint.craft_cost.hanner=-4")
        self.assertEqual(code, 2)
        self.assertIn("weapon.blueprint.craft_cost.hanner", err)

    def test_rejects_bad_types_and_non_finite(self):
        cases = {
            "weapon.blueprint.mastery_cost.boss": "1.5",
            "contents.training.success_reward.hanner": "true",
            "stat_gear.cost.common": "\"8\"",
            "contents.zone_boss.success_reward.boss": "1e999",
            "contents.zone_boss.minutes.fail": "0",
            "weapon.direct.drop_chance": "1.2",
            "combat.per_stat_pp": "-0.1",
        }
        for path, value in cases.items():
            with self.subTest(path=path):
                code, _, err = cli("validate", "--set", f"{path}={value}")
                self.assertEqual(code, 2)
                self.assertIn(path, err)

    def test_nan_in_config_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text(json.dumps(RAW).replace('"per_stat_pp": 0.04', '"per_stat_pp": NaN'), encoding="utf-8")
            code, _, err = cli("--config", str(p), "validate")
            self.assertEqual(code, 2)
            self.assertIn("NaN", err)

    def test_ledger_rejects_negative_spend_and_grant(self):
        led = Ledger(["hanner"])
        led.add("hanner", 5, "test")
        with self.assertRaises(ValueError):
            led.spend({"hanner": -4}, "craft")
        with self.assertRaises(ValueError):
            led.add("hanner", -1, "test")
        with self.assertRaises(ValueError):
            led.spend({"hanner": float("nan")}, "craft")
        self.assertEqual(led.balance["hanner"], 5)
        self.assertTrue(led.consistent())


class DropOnly(unittest.TestCase):
    """결함 2: 드롭 전용 시나리오가 제작 비용을 상속해 제작됨."""

    def _sim(self, scenario, **direct):
        ov = {"combat": {"forced_rate": 1.0},
              "contents": {"zone_boss": {"success_reward": {"boss": 2}}},
              "weapon": {"direct": direct}}
        s = Simulation(resolve(RAW, scenario, ov), "expert_50")
        s.attempt("training")
        return s

    def test_drop_only_never_crafts(self):
        s = self._sim("control_drop", drop_chance=0.0)
        for _ in range(5):
            s.attempt("zone_boss")
        self.assertFalse(s.char.weapon)
        self.assertEqual(s.account.ledger.spent["boss"], 0)
        self.assertEqual(s.account.ledger.balance["boss"], 10)
        self.assertEqual(s.goal_shortfall(), {})

    def test_craft_and_hybrid_keep_rules(self):
        s = self._sim("control_craft")
        for i in range(3):
            self.assertFalse(s.char.weapon)
            s.attempt("zone_boss")
        self.assertTrue(s.char.weapon)
        self.assertEqual(s.account.ledger.spent["boss"], 6)
        s = self._sim("control_hybrid", drop_chance=0.0)
        for i in range(4):
            self.assertFalse(s.char.weapon)
            s.attempt("zone_boss")
        self.assertTrue(s.char.weapon)
        self.assertEqual(s.account.ledger.spent["boss"], 8)

    def test_acquisition_mode_validated(self):
        with self.assertRaises(ConfigError):
            resolve(RAW, "control_craft", {"weapon": {"direct": {"drop_chance": 0.2}}})
        with self.assertRaises(ConfigError):
            resolve(RAW, "control_hybrid", {"weapon": {"direct": {"craft_cost": {"boss": 0}}}})
        with self.assertRaises(ConfigError):
            resolve(RAW, "control_drop", {"weapon": {"direct": {"acquisition": "drops"}}})


class CliOverrides(unittest.TestCase):
    """결함 3: 시나리오 값이 --set을 덮어쓰고, 오타 키가 통과함."""

    def test_user_override_applied_after_scenario(self):
        code, out, _ = cli("config", "--scenario", "origin_alpha_cooldown",
                           "--set", "contents.zone_boss.cooldown_after_success=1")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["contents"]["zone_boss"]["cooldown_after_success"], 1)

    def test_override_used_by_engine(self):
        cfg = resolve(RAW, "origin_alpha_cooldown",
                      {"contents": {"zone_boss": {"cooldown_after_success": 1}}, "combat": {"forced_rate": 1.0}})
        s = Simulation(cfg, "novice_25")
        s.attempt("training")
        s.attempt("zone_boss")
        self.assertEqual(s.ready_at["zone_boss"], s.session_elapsed + 1)

    def test_unknown_key_rejected(self):
        code, _, err = cli("validate", "--set", "policy.final_retry_every_zone_attempt=3")
        self.assertEqual(code, 2)
        self.assertIn("policy.final_retry_every_zone_attempt", err)
        code, _, err = cli("validate", "--set", "contents.zone_boss.cooldown=1")
        self.assertEqual(code, 2)
        code, _, err = cli("validate", "--set", "scenarios.origin.overrides.supply.enabld=true")
        self.assertEqual(code, 2)
        self.assertIn("supply.enabld", err)

    def test_typo_in_scenario_overrides_rejected(self):
        raw = deep_merge(RAW, {"scenarios": {"origin": {"overrides": {"policy": {"retry": 1}}}}})
        with self.assertRaises(ConfigError):
            resolve(raw, "origin")

    def test_effective_config_visible(self):
        code, out, _ = cli("run", "--scenario", "origin_alpha_cooldown", "--max-sessions", "1", "--show-config",
                           "--set", "contents.zone_boss.cooldown_after_success=1")
        self.assertEqual(code, 0)
        self.assertIn('"cooldown_after_success": 1', out)


class EntryRules(unittest.TestCase):
    """결함 4: attempt() 직접 호출로 대기·회차 예산 우회."""

    def setUp(self):
        cfg = resolve(RAW, "origin_alpha_cooldown", {"combat": {"forced_rate": 1.0}})
        self.s = Simulation(cfg, "novice_25", seed=3)
        self.s.attempt("training")
        self.s.attempt("zone_boss")

    def _snapshot(self):
        s = self.s
        return (s.play_minutes, s.session_elapsed, s.attempt_no, dict(s.account.ledger.balance),
                dict(s.attempts), rng_states(s), s.account.xp)

    def test_cooldown_rejected_without_side_effects(self):
        before = self._snapshot()
        with self.assertRaises(EntryRejected) as cm:
            self.s.attempt("zone_boss")
        self.assertIn("대기", cm.exception.reason)
        self.assertEqual(before, self._snapshot())
        self.assertEqual(self.s.choose(), "final_boss")  # 선택도 같은 규칙: 대기 중 구간 보스는 고르지 않는다

    def test_session_budget_rejected_without_side_effects(self):
        s = self.s
        for _ in range(3):
            s.attempt("training")  # 12 + 4×3 = 24분 → 남은 1분
        self.assertEqual(s.session_elapsed, 24)
        before = self._snapshot()
        for c in ("training", "zone_boss", "final_boss"):
            with self.assertRaises(EntryRejected):
                s.attempt(c)
        self.assertEqual(before, self._snapshot())
        self.assertIsNone(s.choose())

    def test_locked_content_rejected_before_session_start(self):
        s = Simulation(resolve(RAW, "origin"), "novice_25")
        with self.assertRaises(EntryRejected):
            s.attempt("final_boss")
        self.assertEqual(s.session, 0)
        self.assertEqual(s.play_minutes, 0)

    def test_batch_counts_session_violations(self):
        s = Simulation(resolve(RAW, "origin_alpha_cooldown"), "novice_25", seed=5)
        summary = s.run(10)
        self.assertEqual(len(summary["session_used"]), summary["sessions"])
        self.assertTrue(all(u <= 25 for u in summary["session_used"]))
        self.assertEqual(summary["session_budget_violations"], 0)
        s.session_used.append(30)  # 위반을 주입하면 회차 단위로 센다
        self.assertEqual(s.summary()["session_budget_violations"], 1)
        rep = run_batch(RAW, ["origin_alpha_cooldown"], ["novice_25"], runs=200, seed=1)
        p = rep["scenarios"][0]["profiles"][0]
        self.assertEqual(p["budget_violations"], 0)
        self.assertGreaterEqual(p["sessions_checked"], 200)

    def test_isolated_success_path_is_explicit(self):
        cfg = resolve(RAW, "control_drop")
        s = Simulation(cfg, "novice_25")
        combat = s.combat_rng.getstate()
        s.account.first_clears.update({"training", "zone_boss"})
        for _ in range(10):
            s.simulate_isolated_success("zone_boss")
        self.assertEqual(s.play_minutes, 0)
        self.assertEqual(s.attempt_no, 0)
        self.assertEqual(s.session, 0)
        self.assertEqual(combat, s.combat_rng.getstate())


class ShortfallChoice(unittest.TestCase):
    """결함 5: 부족 재화를 주지 않는 전투를 반복함."""

    def _farming_sim(self, **ov):
        over = deep_merge({"contents": {"zone_boss": {"success_reward": {"hanner": 0}}}}, ov)
        s = Simulation(resolve(RAW, "origin", over), "novice_50")
        s.start_session()
        s.account.first_clears.update({"training", "zone_boss"})
        s.account.blueprint = True
        s.final_tried_after_unlock = True
        s.char.weapon = True
        s.account.ledger.add("boss", 4, "test")  # 숙련 보스 재료 충족, Hanner 0/2
        return s

    def test_training_chosen_when_only_training_gives_missing_currency(self):
        s = self._farming_sim()
        self.assertEqual(s.goal_shortfall(), {"hanner": 2})
        self.assertEqual(s.choose(), "training")
        s.attempt("training", True)
        self.assertEqual(s.char.mastery, 1)

    def test_zone_kept_when_it_gives_missing_currency(self):
        s = self._farming_sim(contents={"zone_boss": {"success_reward": {"hanner": 3}}})
        self.assertEqual(s.choose(), "zone_boss")

    def test_final_retry_turn_still_applies(self):
        s = self._farming_sim()
        s.farm_attempts_since_final = 3
        self.assertEqual(s.choose(), "final_boss")

    def test_time_limit_still_applies(self):
        s = self._farming_sim()
        s.session_elapsed = 50 - 3  # 훈련전(최대 4분)도 못 들어감
        self.assertIsNone(s.choose())


class Theory(unittest.TestCase):
    """결함 6: 획득 이론의 재화·극단 확률 처리."""

    def test_tiny_drop_rate_p90(self):
        th = theoretical(0.0001, None, 5)
        self.assertEqual(th["p90"], 23025)
        self.assertAlmostEqual(th["mean"], 10000)

    def test_all_craft_currencies_considered(self):
        cfg = resolve(RAW, "control_hybrid", {"weapon": {"direct": {"craft_cost": {"boss": 6, "common": 5}}}})
        self.assertEqual(acquisition_params(cfg)[1], 5)  # 구간 보스 공용 1/성공 → 5회
        cfg = resolve(RAW, "control_hybrid", {"weapon": {"direct": {"craft_cost": {"boss": 6, "hanner": 4}}}})
        p, cap, note = acquisition_params(cfg)
        self.assertIsNone(cap)
        self.assertIn("hanner", note)
        self.assertEqual(theoretical(p, cap, 5)["p90"], theoretical(0.2, None, 5)["p90"])

    def test_unobtainable(self):
        cfg = resolve(RAW, "control_drop", {"weapon": {"direct": {"drop_chance": 0.0}}})
        p, cap, _ = acquisition_params(cfg)
        self.assertFalse(theoretical(p, cap, 5)["obtainable"])

    def test_sample_cap_reports_not_obtained(self):
        cfg = resolve(RAW, "control_drop", {"weapon": {"direct": {"drop_chance": 0.0001}}})
        counts = sampled(cfg, trials=30, seed=1, max_successes=50)
        sm = summarize_sample(counts, 5, 50)
        self.assertEqual(sm["obtained"] + sm["not_obtained"], 30)
        self.assertGreater(sm["not_obtained"], 25)
        self.assertIsNone(sm["p90"])  # 상한 초과

    def test_run_acquisition_with_overrides(self):
        res = run_acquisition(RAW, trials=200, seed=2, overrides={"contents": {"zone_boss": {"success_reward": {"boss": 3}}}})
        craft = next(r for r in res["rows"] if r["policy"] == "craft")
        self.assertEqual(craft["craft_cap"], 2)
        self.assertEqual(craft["sample"]["p90"], 2)


class Graph(unittest.TestCase):
    """결함 7: 순환·도달 불가·분기 구조."""

    def assertRejected(self, ov, text):
        with self.assertRaises(ConfigError) as cm:
            resolve(RAW, "origin", ov)
        self.assertIn(text, str(cm.exception))

    def test_cycle(self):
        self.assertRejected({"contents": {"final_boss": {"requires": "final_boss"}}}, "순환")
        self.assertRejected({"contents": {"training": {"requires": "final_boss"}}}, "순환")

    def test_goal_not_last(self):
        self.assertRejected({"contents": {"final_boss": {"is_goal": False}, "zone_boss": {"is_goal": True}}}, "마지막")

    def test_branch(self):
        self.assertRejected({"contents": {"final_boss": {"requires": "training"}}}, "분기")

    def test_missing_requirement(self):
        self.assertRejected({"contents": {"zone_boss": {"requires": "tutorial"}}}, "zone_boss.requires")


class RunArgsAndMetadata(unittest.TestCase):
    """결함 8: 0·음수 실행 인자와 결과 재현 정보."""

    def test_non_positive_args(self):
        for argv in (["batch", "--runs", "0"], ["batch", "--workers", "-1"], ["batch", "--max-sessions", "0"],
                     ["acquisition", "--trials", "0"], ["acquisition", "--max-successes", "-5"],
                     ["run", "--max-sessions", "0"], ["run", "--force-rate", "2"]):
            with self.subTest(argv=argv):
                code, _, err = cli(*argv)
                self.assertEqual(code, 2)
                self.assertIn("error", err)
        with self.assertRaises(ValueError):
            run_batch(RAW, ["origin"], runs=0)

    def test_batch_json_reproducible_from_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "b.json"
            code, _, _ = cli("batch", "--scenarios", "origin_alpha_cooldown", "--profiles", "novice_25",
                             "--runs", "120", "--seed", "77", "--set", "contents.zone_boss.cooldown_after_success=2",
                             "--json", str(out))
            self.assertEqual(code, 0)
            rep = json.loads(out.read_text(encoding="utf-8"))
        meta = rep["metadata"]
        self.assertEqual(meta["result_schema_version"], "3.0")
        self.assertEqual(meta["seed"], 77)
        self.assertEqual(len(meta["code"]["source_sha256"]), 64)
        self.assertIn("commit", meta["code"])
        self.assertEqual(meta["config"]["user_overrides"], ["contents.zone_boss.cooldown_after_success=2"])
        sc = rep["scenarios"][0]
        self.assertEqual(sc["effective_config"]["contents"]["zone_boss"]["cooldown_after_success"], 2)
        # 스냅샷과 덮어쓰기만으로 같은 결과를 다시 만든다
        from growthsim.config import split_overrides
        _, ov = split_overrides(meta["config"]["user_overrides"])
        again = run_batch(meta["config"]["raw_snapshot"], [sc["scenario"]], ["novice_25"], runs=sc["runs"],
                          seed=sc["seed"], max_sessions=sc["max_sessions"], overrides=ov)
        self.assertEqual(json.loads(json.dumps(again["scenarios"][0]["profiles"])), sc["profiles"])


if __name__ == "__main__":
    unittest.main()
