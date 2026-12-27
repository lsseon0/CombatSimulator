"""침수 등대 원정 1차 구간: 재화/재료 구분, 원산지 검증, 개조 구매·장착, 첫 보상 자격, 그룹 배정, 원인 진단.

수치는 packs/expedition/data(가상 설계값)에서 만든 packs/vdf_expedition.json을 따른다.
"""
import copy
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

from growthsim import expedition, resources
from growthsim.growth import GrowthSim
from growthsim.growth_batch import aggregate, run_cells
from growthsim.pack import PackError, load_pack, validate_pack, variant_settings

ROOT = Path(__file__).resolve().parent.parent
EXP_PATH = ROOT / "packs" / "vdf_expedition.json"
EXP = load_pack(EXP_PATH)
CAMP_PATH = ROOT / "packs" / "vdf_campaign.json"


def at_p04(pack=EXP, run_index=0):
    """P04까지 연 1회차, 관련 시작 잔고 0, 첫 보상 미수령. 정책 투자는 멈춘다(hold)."""
    s = GrowthSim(pack, "novice_25", variant_settings(pack), seed=1, run_index=run_index)
    for m in ("P01", "P02", "P03", "P04"):
        s.ms[1][m] = 0.0
    s.timing = "hold"
    s._settle()
    return s


def bal(s):
    return {k: v for k, v in s.bal.items() if v}


class Arithmetic(unittest.TestCase):
    def test_p04_rewards_and_two_purchases(self):
        s = at_p04()
        self.assertEqual(bal(s), {})
        for c in ("x26_r1_jetty", "x26_r1_jetty", "x26_r1_bell", "x26_r2_guard"):
            s.attempt(c, success=True)
        self.assertEqual(bal(s), {"grip_leather": 3, "hanner": 3, "training_point": 3, "ap": 1})
        s.active = "guard_sword"
        s.invest("guard_sword.mod.base")             # 강타 받침
        s.invest("guard_sword.mod.a")                # 되받는 테두리
        self.assertEqual(bal(s), {"grip_leather": 1, "hanner": 1})
        self.assertEqual(s.char["guard_sword"]["mod_equip"].get("guard_sword.bash.mod"), "guard_sword.mod.a")

    def test_sieve_first_bonus_and_hammer(self):
        s = at_p04()
        s.attempt("x26_r2_sieve", success=True)
        self.assertEqual(s.bal["alloy_chip"], 2)     # 첫 성공 1 + 반복 1
        s.attempt("x26_r2_sieve", success=True)
        self.assertEqual(s.bal["alloy_chip"], 3)     # 이후 성공당 1
        s.attempt("x26_r2_hammer", success=True)
        self.assertEqual(s.bal["alloy_chip"], 6)     # 성공당 3
        s.attempt("x26_r2_hammer", success=True)
        self.assertEqual(s.bal["alloy_chip"], 9)

    def test_failure_keeps_first_reward_eligibility(self):
        s = at_p04()
        s.attempt("x26_r1_jetty", success=False)
        self.assertEqual(s.bal["grip_leather"], 0)
        s.attempt("x26_r1_jetty", success=True)
        self.assertEqual(s.bal["grip_leather"], 2)   # 첫 보상 1 + 반복 1
        src = Counter(x[2] for x in s.ledger_in)
        self.assertEqual(src["R/x26_r1_jetty/first"], 1)

    def test_shortage_of_any_single_cost_spends_nothing(self):
        for short in ("grip_leather", "hanner"):
            s = at_p04()
            s.active = "guard_sword"
            s.bal["grip_leather"], s.bal["hanner"] = 2, 2
            s.bal[short] -= 1
            before = dict(s.bal)
            with self.assertRaises(PackError):
                s.invest("guard_sword.mod.base")
            self.assertEqual(dict(s.bal), before)
            self.assertNotIn("guard_sword.mod.base", s.done)
            self.assertFalse(s.ledger_out)

    def test_both_variants_learnable_one_equipped(self):
        s = at_p04()
        s.active = "guard_sword"
        s.bal.update({"grip_leather": 10, "hanner": 10, "training_point": 10, "ap": 10})
        for i in ("guard_sword.mod.base", "guard_sword.mod.b", "guard_sword.mod.a"):
            s.invest(i)
        self.assertTrue({"guard_sword.mod.a", "guard_sword.mod.b"} <= set(s.char["guard_sword"]["done"]))
        equip = s.char["guard_sword"]["mod_equip"]
        self.assertEqual(len([v for k, v in equip.items() if k == "guard_sword.bash.mod"]), 1)
        self.assertEqual(equip["guard_sword.bash.mod"], "guard_sword.mod.a")   # 계획 선호(A)로 교체 장착


class Origins(unittest.TestCase):
    def test_classification(self):
        cur = EXP["currencies"]
        for c in ("hanner", "ap", "training_point", "tech_token", "emblem", "trial_mark", "cycle_seal"):
            self.assertEqual(cur[c]["kind"], "currency", c)
        self.assertEqual({c: cur[c]["origin"] for c in cur if cur[c]["kind"] == "material"},
                         {"grip_leather": "r1", "ore": "r2", "alloy_chip": "r2", "frostcore": "r3", "abyss": "r4"})
        self.assertEqual({c for c in cur if cur[c]["kind"] == "progress"}, {"xp", "credit"})

    def test_editor_rejects_off_origin_grant_but_allows_cost(self):
        ok, why = resources.check_edit(EXP, "grant", "alloy_chip", content="e_abyss")
        self.assertFalse(ok)
        self.assertIn("선별장", why)
        ok, _ = resources.check_edit(EXP, "grant", "alloy_chip", content="x26_r2_hammer")
        self.assertTrue(ok)
        ok, why = resources.check_edit(EXP, "cost", "alloy_chip", investment="guard_sword.mod.a")
        self.assertTrue(ok)
        self.assertIn("허용", why)
        ok, _ = resources.check_edit(EXP, "cost", "xp", investment="guard_sword.mod.a")
        self.assertFalse(ok)
        ok, _ = resources.check_edit(EXP, "grant", "hanner", content="e_abyss")   # 공용 재화는 어디서나
        self.assertTrue(ok)

    def test_pack_validation_rejects_off_origin_sources(self):
        cases = []
        p = copy.deepcopy(EXP)
        p["reward_rules"]["R/x26_r1_jetty/repeat"]["grant"]["alloy_chip"] = 1      # 반복 보상
        cases.append(p)
        p = copy.deepcopy(EXP)
        p["reward_rules"]["R/x26_r2_sieve/first"]["grant"]["grip_leather"] = 1     # 첫 보상
        cases.append(p)
        p = copy.deepcopy(EXP)
        p["investments"]["camp26_chart"]["grants_on"][0]["grant"] = {"frostcore": 1}  # 야영지 보너스
        cases.append(p)
        p = copy.deepcopy(EXP)
        p["investments"]["guard_sword.mod.a"]["cost"]["xp"] = 1                     # 진행 지표 비용
        cases.append(p)
        for p in cases:
            with self.assertRaises(PackError):
                validate_pack(p)

    def test_material_cost_from_other_region_is_allowed(self):
        p = copy.deepcopy(EXP)
        p["investments"]["guard_sword.mod.a"]["cost"]["alloy_chip"] = 1
        validate_pack(p)


class BuildAndOverlay(unittest.TestCase):
    def test_build_is_reproducible_and_detail_lines_match(self):
        built = expedition.build()
        self.assertEqual(json.dumps(built, sort_keys=True, ensure_ascii=False),
                         json.dumps(json.loads(EXP_PATH.read_text(encoding="utf-8")), sort_keys=True, ensure_ascii=False))
        prov = EXP["provenance"]["expedition"]
        self.assertEqual(prov["detail_lines_checked"], {"reward_lines": 64, "cost_lines": 102})

    def test_overlay_only_in_expedition_campaign_unchanged(self):
        prov = EXP["provenance"]["expedition"]
        self.assertEqual(prov["base_sha256"], hashlib.sha256(CAMP_PATH.read_bytes()).hexdigest())
        camp = load_pack(CAMP_PATH)
        self.assertIn("char_mat", camp["currencies"])
        self.assertNotIn("kind", camp["currencies"]["hanner"])
        self.assertNotIn("char_mat", EXP["currencies"])
        self.assertIn("tech_token", EXP["currencies"])
        self.assertEqual(EXP["claims"]["C/supply_2"]["site"]["region"], "r2")

    def test_no_duplicate_grants(self):
        s = at_p04()
        for _ in range(3):
            s.attempt("x26_r2_sieve", success=True)
        src = Counter(x[2] for x in s.ledger_in)
        self.assertEqual(src["R/x26_r2_sieve/first"], 1)
        self.assertEqual(src["R/x26_r2_sieve/repeat"], 3 * 2)    # 합금편·철광석 2행 × 3회


class GroupsAndCauses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_cells(EXP, [("k", "novice_25", variant_settings(EXP), 1)], 40, workers=1)["k"]
        cls.agg = aggregate(EXP, cls.out)

    def test_groups_alternate_and_goals_are_group_scoped(self):
        groups = Counter(r["expedition"]["group"] for r in self.out)
        self.assertEqual(groups, {"guard_solo": 20, "heavy_break": 20})
        for r in self.out:
            g = r["expedition"]["group"]
            self.assertEqual(r["goals"]["X1"]["assigned"], g == "guard_solo")
            self.assertEqual(r["goals"]["X3"]["assigned"], g == "heavy_break")
        x1 = self.agg["goals"]["X1"]
        self.assertEqual(x1["n"] if "n" in x1 else x1.get("assigned_n", 20), 20)

    def test_causes_use_the_five_labels(self):
        allowed = {"achieved", "cycle_not_entered", "censored", "bought_not_equipped", "prereq_locked",
                   "wallet_only", "material_only", "both_short", "withheld", "target_unmet"}
        for r in self.out:
            for g in ("X1", "X3", "G0"):
                if r["goals"][g].get("assigned", True):
                    self.assertIn(r["goals"][g]["cause"], allowed)
            # 장착 조건이 없는 목표(이정표 C1A)는 「구매 후 미장착」으로 분류하지 않는다
            self.assertNotEqual(r["goals"]["C1A"]["cause"], "bought_not_equipped")

    def test_region_revisits_and_minutes_recorded(self):
        ex = self.agg["expedition"]
        for grp in ("guard_solo", "heavy_break"):
            reg = ex["groups"][grp]["regions"]["r2"]["1"]
            self.assertGreater(reg["minutes_mean"], 0)
            self.assertGreaterEqual(reg["visits_mean"], 1)
            self.assertEqual(reg["revisits_mean"], reg["visits_mean"] - 1)

    def test_same_seed_same_result(self):
        a = run_cells(EXP, [("k", "novice_25", variant_settings(EXP), 7)], 6, workers=1)["k"]
        b = run_cells(EXP, [("k", "novice_25", variant_settings(EXP), 7)], 6, workers=1)["k"]
        self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))


if __name__ == "__main__":
    unittest.main()


class WebAndCompare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        from growthsim.web.app import App
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=1)
        cls.base = cls.app.studies.get("expedition")["baseline_pack"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_graph_splits_wallet_and_materials(self):
        from growthsim.web import graph as gr
        g = gr.build(self.base)
        self.assertTrue(g["classified"])
        n = {x["id"]: x for x in g["nodes"]}
        self.assertEqual((n["currency:alloy_chip"]["ckind"], n["currency:alloy_chip"]["origin"]), ("material", "r2"))
        self.assertEqual(n["currency:hanner"]["ckind"], "currency")
        self.assertEqual(n["currency:xp"]["ckind"], "progress")
        self.assertEqual(n["investment:heavy.mod.a"]["opens_region"], "r2")
        cond = [e for e in g["edges"] if e["ref"].get("conditional")]
        self.assertTrue(any(e["from"] == "activity:f_ore" and e["to"] == "currency:ore" for e in cond))
        # 기존 캠페인 그래프에는 구분이 없다
        self.assertFalse(gr.build(load_pack(CAMP_PATH))["classified"])

    def test_origin_check_api(self):
        r = self.app.origin_check({"study": "expedition", "pack": self.base, "kind": "grant", "currency": "alloy_chip",
                                   "content": "e_abyss"})
        self.assertFalse(r["ok"])
        self.assertIn("원산지 불일치", r["reason"])
        self.assertIn("침수 등대", r["reason"])
        # 등대(P09)에서 열리는 성장의 비용으로 합금편: 허용
        p = copy.deepcopy(self.base)
        p["investments"]["t2_refine"]["requires"] = list(p["investments"]["t2_refine"].get("requires", [])) + [
            {"type": "milestone", "milestone": "P09"}]
        from growthsim.web import graph as gr
        self.assertEqual({x["id"]: x for x in gr.build(p)["nodes"]}["investment:t2_refine"]["opens_region"], "r4")
        r = self.app.origin_check({"study": "expedition", "pack": p, "kind": "cost", "currency": "alloy_chip",
                                   "investment": "t2_refine"})
        self.assertTrue(r["ok"])
        self.assertIn("허용", r["reason"])
        r = self.app.origin_check({"study": "expedition", "pack": self.base, "kind": "grant", "currency": "ore",
                                   "claim": "C/supply_2"})
        self.assertTrue(r["ok"])
        r = self.app.origin_check({"study": "expedition", "pack": self.base, "kind": "grant", "currency": "frostcore",
                                   "claim": "C/supply_2"})
        self.assertFalse(r["ok"])

    def test_aa_and_reference_incompatible_activities(self):
        from growthsim.growth_compare import check_fixed, load_spec, build_packs, run_compare
        spec = load_spec(ROOT / "packs" / "compare" / "vdf_expedition_e1e2.json")
        packs = build_packs(spec)
        self.assertEqual(packs["e1_0"][1]["reward_rules"]["R/x26_r2_sieve/first"]["grant"]["alloy_chip"], 0)
        self.assertEqual(packs["e2_4"][1]["investments"]["guard_sword.mod.a"]["cost"]["training_point"], 4)
        # 지급량만 바꾼 외생 공급 실험: 활동이 다른 미도입 참조는 거절하지 않는다(참조는 정의상 다른 버전)
        s2 = dict(spec, experiment_type="exogenous_supply")
        warns, inc = check_fixed(s2, packs)
        self.assertIn("@reference", inc)
        self.assertTrue(any("미도입 참조" in w for w in warns))
        # A/A: 같은 확장안을 복제하면 모든 결과 차이 0
        aa = dict(spec, candidates={"base": spec["candidates"]["base"], "aa": {"label": "A/A 복제", "patch": {}}},
                  reference=None, acceptance=None)
        out, _ = run_compare(aa, runs=8, seeds=[3], cohorts=["novice_25"], workers=1, modes=["linked", "fixed_activity"])
        for m in ("linked", "fixed_activity"):
            a, b = out["results"][m]["base|novice_25"], out["results"][m]["aa|novice_25"]
            self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))

    def test_fixed_replay_keeps_group_and_mod_randomness(self):
        from growthsim.growth_compare import load_spec, run_compare
        spec = load_spec(ROOT / "packs" / "compare" / "vdf_expedition_e1e2.json")
        one = dict(spec, candidates={"base": spec["candidates"]["base"]}, reference=None, acceptance=None)
        out, _ = run_compare(one, runs=8, seeds=[5], cohorts=["novice_25"], workers=1, modes=["linked", "fixed_activity"])
        a, b = out["results"]["linked"]["base|novice_25"], out["results"]["fixed_activity"]["base|novice_25"]
        self.assertEqual({g: v["n"] for g, v in a["expedition"]["groups"].items()},
                         {g: v["n"] for g, v in b["expedition"]["groups"].items()})
        for g in ("X1", "X3", "G0", "C2"):
            self.assertEqual(a["goals"][g]["achieved"], b["goals"][g]["achieved"], g)
        self.assertEqual(a["expedition"]["groups"]["heavy_break"]["mods"], b["expedition"]["groups"]["heavy_break"]["mods"])
