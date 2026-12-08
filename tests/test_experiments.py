"""집계(역할 기준·관측 곡선), 비교 프리셋 B·C·D·P, 기대효율 파밍 정책 회귀 테스트."""
import contextlib
import io
import unittest

from growthsim.cli import main
from growthsim.config import ConfigError, deep_merge, load_raw, resolve
from growthsim.engine import Simulation
from growthsim.experiments import check_match, run_experiment
from growthsim.stats import run_batch

RAW = load_raw()
IDS = {"training": "intro", "zone_boss": "farm", "final_boss": "goal"}


def rename_ids(obj, mapping):
    """설정 전체에서 콘텐츠 ID(키와 참조 문자열)를 바꾼다."""
    if isinstance(obj, dict):
        return {mapping.get(k, k): rename_ids(v, mapping) for k, v in obj.items()}
    if isinstance(obj, list):
        return [rename_ids(v, mapping) for v in obj]
    if isinstance(obj, str):
        return mapping.get(obj, obj)
    return obj


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def farming_sim(scenario="origin", profile="novice_50", overrides=None, ledger=None):
    """구간 보스까지 클리어하고 최종 보스 첫 도전도 마친 파밍 단계 상태."""
    s = Simulation(resolve(RAW, scenario, overrides or {}), profile)
    s.start_session()
    s.account.first_clears.update(s.chain[:2])
    s.final_tried_after_unlock = True
    if s.weapon_mode == "blueprint":
        s.account.blueprint = True
    for cur, n in (ledger or {}).items():
        s.account.ledger.add(cur, n, "test")
    return s


class ContentIdChange(unittest.TestCase):
    def test_role_milestones_survive_renamed_ids(self):
        renamed = rename_ids(RAW, IDS)
        self.assertIn("farm", renamed["contents"])
        a = run_batch(RAW, ["origin", "control_drop"], ["novice_25"], runs=200, seed=4)
        b = run_batch(renamed, ["origin", "control_drop"], ["novice_25"], runs=200, seed=4)
        for sa, sb in zip(a["scenarios"], b["scenarios"]):
            pa, pb = sa["profiles"][0], sb["profiles"][0]
            for key in ("intro_first_clear", "farm_unlock", "farm_first_clear", "goal_unlock", "final_clear"):
                self.assertTrue(pb["milestones"][key]["applicable"])
                self.assertGreater(pb["milestones"][key]["reached"], 0, key)
                ma, mb = dict(pa["milestones"][key]), dict(pb["milestones"][key])
                ma.pop("label"), mb.pop("label")
                self.assertEqual(ma, mb, key)
            self.assertEqual(pa["curves"], pb["curves"])
            self.assertEqual(pb["milestones"]["farm_unlock"]["label"], "구간 보스 해금")
            # 해금 → 첫 성공 순서가 맞다
            fu = pb["milestones"]["farm_unlock"]["minutes"]["p50"]
            fc = pb["milestones"]["farm_first_clear"]["minutes"]["p50"]
            self.assertLessEqual(fu, fc)

    def test_engine_records_roles(self):
        cfg = resolve(rename_ids(RAW, IDS), "origin", {"combat": {"forced_rate": 1.0}})
        s = Simulation(cfg, "novice_25")
        s.run(1)
        for key in ("intro_first_clear", "farm_unlock", "farm_first_clear", "goal_unlock", "final_clear"):
            self.assertIn(key, s.milestones)
        self.assertNotIn("goal_first_clear", s.milestones)


class ObservationCurves(unittest.TestCase):
    def test_curves_run_to_configured_end_when_all_finish_early(self):
        raw = deep_merge(RAW, {"combat": {"forced_rate": 1.0}})
        rep = run_batch(raw, ["origin"], ["novice_25"], runs=50, seed=1, max_sessions=7)
        p = rep["scenarios"][0]["profiles"][0]
        self.assertEqual(p["sessions"]["p90"], 1)  # 모두 1회차에 끝남
        c = p["curves"]["final_clear"]
        self.assertEqual(c["sessions"], list(range(1, 8)))
        self.assertEqual(c["by_session"], [1.0] * 7)
        self.assertEqual(c["by_session_open"], [0.0] * 7)
        m = p["curves"]["mastery_1"]  # 숙련 전에 최종 보스로 끝남 → 선클리어
        self.assertEqual(m["by_session"], [0.0] * 7)
        self.assertEqual(m["by_session_goal_first"], [1.0] * 7)
        fm = p["milestones"]["mastery_1"]
        self.assertEqual((fm["rate"], fm["not_reached_goal_first"], fm["not_reached_timeout"]), (0, 50, 0))

    def test_never_reach_is_open_until_end(self):
        raw = deep_merge(RAW, {"combat": {"forced_rate": 0.0}})
        p = run_batch(raw, ["origin"], ["novice_25"], runs=20, seed=1, max_sessions=4)["scenarios"][0]["profiles"][0]
        c = p["curves"]["final_clear"]
        self.assertEqual(c["by_session"], [0.0] * 4)
        self.assertEqual(c["by_session_open"], [1.0] * 4)
        self.assertEqual(p["milestones"]["final_clear"]["not_reached_timeout"], 20)

    def test_horizon_equals_shorter_run(self):
        """2회차 관측 구간 = max_sessions=2로 실행한 결과 (진행이 인과적이므로)."""
        cfg = resolve(RAW, "origin")
        for i in range(60):
            a = Simulation(cfg, "novice_25", seed=9, run_index=i, record_events=False).run(10)
            b = Simulation(cfg, "novice_25", seed=9, run_index=i, record_events=False).run(2)
            cut = {k: m for k, m in a["milestones"].items() if m["session"] <= 2}
            self.assertEqual(cut, b["milestones"])

    def test_horizon_outputs(self):
        p = run_batch(RAW, ["origin"], ["novice_25"], runs=100, seed=2)["scenarios"][0]["profiles"][0]
        self.assertEqual(set(p["horizons"]), {"full", "s2", "m50"})
        h2, hm = p["horizons"]["s2"]["milestones"]["final_clear"], p["horizons"]["m50"]["milestones"]["final_clear"]
        self.assertEqual(h2["population"], 100)
        self.assertEqual(h2["reached"] + h2["not_reached_goal_first"] + h2["not_reached_timeout"], 100)
        self.assertEqual(hm["observable"], 100)
        # 25분 프로필은 2회차 = 누적 50분
        self.assertEqual(h2["reached"], hm["reached"])


class EfficiencyPolicy(unittest.TestCase):
    EFF = {"policy": {"farming": "expected_efficiency"}}

    def test_efficiency_inversion(self):
        """부족 재화가 공용뿐일 때: 규칙은 구간 보스(공용 1), 기대효율은 훈련전(공용 2, 짧은 시간)."""
        led = {"hanner": 6, "boss": 4}
        rule = farming_sim(ledger=led)
        eff = farming_sim(overrides=self.EFF, ledger=led)
        self.assertEqual(rule.goal_shortfall(), {"common": 4})
        self.assertEqual(rule.choose(), "zone_boss")
        self.assertEqual(eff.choose(), "training")
        lc = eff.last_choice
        self.assertEqual(lc["reason"], "efficiency:best")
        sc = lc["scores"]
        self.assertGreater(sc["training"], sc["zone_boss"])
        # 점수 = 성공률 × min(보상, 부족량) ÷ 기대 소요 시간
        p = eff.success_rate("training")
        self.assertAlmostEqual(sc["training"], round(p * 2 / (p * 4 + (1 - p) * 3), 6))

    def test_overshoot_not_counted(self):
        s = farming_sim(overrides=self.EFF, ledger={"common": 4, "hanner": 4, "boss": 3})
        s.char.weapon = True
        s.account.ledger.spend({"common": 4, "hanner": 4}, "test")  # 제작 끝, 숙련: 보스 1·Hanner 2 부족
        self.assertEqual(s.goal_shortfall(), {"boss": 1, "hanner": 2})
        scores = s.efficiency_scores(["zone_boss"], s.goal_shortfall())
        p = s.success_rate("zone_boss")
        # 구간 보스 보상 보스 2·Hanner 3 → 부족량 1·2까지만
        self.assertAlmostEqual(scores["zone_boss"], p * 3 / s.expected_minutes("zone_boss"))

    def test_tie_uses_rule_order(self):
        ov = deep_merge(self.EFF, {"combat": {"forced_rate": 1.0},
                                   "contents": {"training": {"success_reward": {"common": 1}},
                                                "zone_boss": {"success_reward": {"common": 2}}}})
        s = farming_sim(overrides=ov, ledger={"hanner": 6, "boss": 4})
        self.assertEqual(s.choose(), "zone_boss")  # 1/4 == 2/8
        self.assertEqual(s.last_choice["reason"], "efficiency:tie_rule_order")

    def test_first_reward_exhausted(self):
        """최초 보상은 받기 전에만 점수에 들어간다."""
        ov = deep_merge(self.EFF, {"contents": {"zone_boss": {"first_reward": {"common": 10},
                                                             "success_reward": {"common": 0}}}})
        s = Simulation(resolve(RAW, "origin", ov), "novice_50")
        self.assertEqual(s.expected_success_reward("zone_boss")["common"], 10)
        s = farming_sim(overrides=ov, ledger={"hanner": 6, "boss": 4})
        self.assertEqual(s.expected_success_reward("zone_boss")["common"], 0)
        self.assertEqual(s.choose(), "training")
        self.assertEqual(s.last_choice["scores"]["zone_boss"], 0)

    def test_drop_only_fallback(self):
        s = farming_sim("control_drop", overrides=self.EFF)
        self.assertEqual(s.goal_shortfall(), {})
        self.assertEqual(s.choose(), "zone_boss")
        self.assertEqual(s.last_choice["reason"], "efficiency:drop_only_fallback")
        a = run_batch(RAW, ["control_drop"], ["novice_25"], runs=150, seed=3)
        b = run_batch(RAW, ["control_drop"], ["novice_25"], runs=150, seed=3, overrides=self.EFF)
        pa, pb = a["scenarios"][0]["profiles"][0], b["scenarios"][0]["profiles"][0]
        self.assertEqual(pa["milestones"], pb["milestones"])
        self.assertGreater(pb["choice_reasons_mean"]["efficiency:drop_only_fallback"], 0)

    def test_final_priority_and_budget_kept(self):
        s = farming_sim(overrides=self.EFF, ledger={"hanner": 6, "boss": 4})
        s.farm_attempts_since_final = 3
        self.assertEqual(s.choose(), "final_boss")
        self.assertEqual(s.last_choice["reason"], "rule:final_retry")
        s.session_elapsed = 50 - 3
        self.assertIsNone(s.choose())

    def test_choice_logged_in_events(self):
        s = Simulation(resolve(RAW, "origin", self.EFF), "novice_25", seed=4)
        s.run(3)
        reasons = [e["choice"]["reason"] for e in s.events if e["type"] == "attempt"]
        self.assertTrue(all(reasons))
        self.assertTrue(any(r.startswith("efficiency:") for r in reasons) or s.finished)

    def test_rule_default_unchanged(self):
        self.assertEqual(resolve(RAW, "origin")["policy"]["farming"], "rule")
        with self.assertRaises(ConfigError):
            resolve(RAW, "origin", {"policy": {"farming": "greedy"}})


class FrozenGrowth(unittest.TestCase):
    def test_fixed_conditions_hold(self):
        ov = {"growth": {"frozen": True, "initial_loadout": {"weapon": True, "mastery": 1}}}
        s = Simulation(resolve(RAW, "origin", ov), "novice_25", seed=2)
        start = s.stats()
        self.assertEqual(start, {"attack": 3, "survival": 0})
        s.run(10)
        self.assertEqual(s.stats(), start)
        self.assertEqual(sum(s.account.ledger.spent.values()), 0)
        self.assertFalse(s.char.stat_gear)
        self.assertEqual(s.account.nodes, {})
        self.assertIn("goal", s.first_attempt)
        self.assertAlmostEqual(s.first_attempt["goal"]["rate"], 0.25 + 0.04 * 3)

    def test_loadout_validation(self):
        with self.assertRaises(ConfigError):
            resolve(RAW, "origin", {"growth": {"initial_loadout": {"mastery": 1}}})


class Presets(unittest.TestCase):
    def test_all_presets_run_with_same_seeds(self):
        for key in ("B", "C", "D", "P"):
            with self.subTest(preset=key):
                res = run_experiment(RAW, key, runs=40, seed=5, profiles=["novice_25"])
                self.assertGreaterEqual(len(res["variants"]), 2)
                self.assertEqual({v["seed"] for v in res["variants"]}, {5})
                self.assertEqual({v["runs"] for v in res["variants"]}, {40})

    def test_c_profiles_and_frozen(self):
        res = run_experiment(RAW, "C", runs=30, seed=1)
        for v in res["variants"]:
            self.assertEqual([p["profile"] for p in v["profiles"]], ["novice_25", "expert_25"])
            self.assertTrue(v["effective_config"]["growth"]["frozen"])
            self.assertFalse(v["profiles"][0]["milestones"]["mastery_1"]["applicable"])

    def test_d_totals_matched_and_mismatch_rejected(self):
        m = check_match(RAW, RAW["experiments"]["D"], None)
        self.assertEqual(m["clears"], 2)
        self.assertEqual(len({tuple(sorted(r["total"].items())) for r in m["rows"]}), 1)
        bad = deep_merge(RAW, {})
        bad["experiments"]["D"]["variants"][1]["overrides"]["contents"]["zone_boss"]["first_reward"]["boss"] = 5
        with self.assertRaises(ConfigError):
            run_experiment(bad, "D", runs=5)

    def test_policy_pairs_identical_when_choices_match(self):
        res = run_experiment(RAW, "P", runs=60, seed=2, profiles=["novice_25"])
        pair = next(p for p in res["pairs"] if p["a"] == "origin_rule")
        fc = pair["comparison"]["full"]["final_clear"]
        self.assertEqual(fc["same"] + fc["neither"], 60)

    def test_cli(self):
        code, out, _ = cli("experiment", "B", "--runs", "30", "--profiles", "novice_25")
        self.assertEqual(code, 0)
        self.assertIn("재료 병목", out)
        code, out, _ = cli("experiment", "--list")
        self.assertEqual(code, 0)
        self.assertIn("P:", out)
        code, _, err = cli("experiment", "Z", "--runs", "5")
        self.assertEqual(code, 2)
        code, _, _ = cli("experiment", "B", "--runs", "0")
        self.assertEqual(code, 2)
        code, _, _ = cli("run", "--farming-policy", "expected_efficiency", "--max-sessions", "1")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
