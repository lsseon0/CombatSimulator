"""신규 성장 비용·지급량 비교: 해금·공급 도달성 검증, 고정 활동 재생, 해금 불일치, 이월 잔고, 허용 기준, 정책표."""
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from growthsim.cli import main
from growthsim.growth import GrowthSim, replay_growth
from growthsim.growth_compare import check_fixed, build_packs, load_spec, run_compare
from growthsim.growth_table import UNSUPPORTED, policy_rows, to_csv, to_markdown
from growthsim.pack import PackError, load_pack, supply_check, variant_settings

ROOT = Path(__file__).resolve().parent.parent
OV = ROOT / "packs" / "overlays"
T3 = [OV / "t3_mastery.json", OV / "t3_shard_supply.json"]
SPEC_T3 = ROOT / "packs" / "compare" / "t3_cost_supply.json"
COST = "investments.t3_mastery.cost.rift_shard"
PAY = "reward_rules.R/snow_chase/rift_shard.grant.rift_shard"


def t3(cost=3, pay=1, extra=()):
    return load_pack(None, T3, [f"{COST}={cost}", f"{PAY}={pay}", *extra])


def settings(pack):
    return variant_settings(pack, "A", "weapon_first", "immediate", True)


def write_spec(d, **over):
    spec = json.loads(SPEC_T3.read_text(encoding="utf-8"))
    spec.update(over)
    spec.pop("acceptance", None) if "acceptance" not in over else None
    p = Path(d) / "spec.json"
    p.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return p


class TestSupplyValidation(unittest.TestCase):
    def test_missing_supplier_names_path_and_currency(self):
        with self.assertRaises(PackError) as cm:
            load_pack(None, [OV / "t3_mastery.json"])
        msg = str(cm.exception)
        self.assertIn("rift_shard", msg)
        self.assertIn("공급처 없음", msg)
        self.assertIn("goals.G3.required_investments[0]: t3_mastery", msg)
        self.assertIn("investments.t3_mastery.cost.rift_shard", msg)

    def test_allowed_shortage_is_warning_and_marked(self):
        p = load_pack(None, [OV / "t3_mastery.json"], allow_unsupplied=["rift_shard"])
        errors, warnings = supply_check(p)
        self.assertEqual(errors, [])
        self.assertTrue(any("rift_shard" in w and "의도적 공급 부족" in w for w in warnings))
        # 허용된 부족 실험은 실제로 G3가 재료 부족으로 끝난다
        sim = GrowthSim(p, "expert_50", settings(p), seed=1).run()
        g3 = sim.summary()["goals"]["G3"]
        self.assertFalse(g3["achieved"])
        self.assertEqual(g3["status"], "material_short")
        self.assertEqual(g3["short_by"], {"rift_shard": 3})

    def test_unlock_cycle(self):
        with self.assertRaises(PackError) as cm:
            load_pack(None, (), ['contents.snow_chase.unlock=[{"type":"cleared","content":"snow_final"}]'])
        msg = str(cm.exception)
        self.assertIn("해금 순환", msg)
        self.assertIn("snow_chase", msg)
        self.assertIn("snow_final", msg)

    def test_finite_supply_shortfall(self):
        # 반복 지급을 1회 지급(first_success)으로 바꾸면 총 공급 1 < 비용 3
        with self.assertRaises(PackError) as cm:
            t3(extra=['reward_rules.R/snow_chase/rift_shard.when="first_success"'])
        self.assertIn("rift_shard", str(cm.exception))

    def test_supplied_t3_passes(self):
        for c in (3, 4, 5):
            for s in (1, 2):
                self.assertEqual(supply_check(t3(c, s))[0], [])


class TestFixedActivity(unittest.TestCase):
    def setUp(self):
        self.base = t3(3, 1)
        self.sims = [GrowthSim(self.base, "novice_25", settings(self.base), seed=7, run_index=i).run() for i in range(20)]

    def test_baseline_replay_equals_linked(self):
        for sim in self.sims:
            r = replay_growth(self.base, sim.log, settings(self.base), "novice_25", finished=sim.finished)
            a, b = sim.summary(), r.summary()
            for g in a["goals"]:
                self.assertEqual(a["goals"][g]["achieved"], b["goals"][g]["achieved"])
                self.assertEqual(a["goals"][g]["status"], b["goals"][g]["status"])
            self.assertEqual(a["currency"], b["currency"])
            self.assertEqual(sum(b["mismatch"].values()), 0)

    def test_candidate_really_invests_on_same_log(self):
        rich, poor = t3(3, 2), t3(5, 1)
        for sim in self.sims:
            r = replay_growth(rich, sim.log, settings(rich), "novice_25", finished=sim.finished)
            s = r.summary()
            # 같은 기록: 콘텐츠별 시도·시간이 같다
            self.assertEqual(s["contents"], sim.summary()["contents"])
            if s["goals"]["G2"]["achieved"]:
                self.assertTrue(s["goals"]["G3"]["achieved"])
                self.assertIn("t3_mastery", r.done)
                tg = rich["goals"]["G3"]["target"]
                self.assertGreaterEqual(r.stat(tg["stat"], tg.get("lines")), 6)
                self.assertEqual(s["currency"]["spend"]["rift_shard"], 3)
            q = replay_growth(poor, sim.log, settings(poor), "novice_25", finished=sim.finished).summary()
            self.assertFalse(q["goals"]["G3"]["achieved"])
            if q["goals"]["G2"]["achieved"]:
                self.assertEqual(q["goals"]["G3"]["status"], "material_short")
                self.assertEqual(q["goals"]["G3"]["short_by"], {"rift_shard": 2})


class TestMismatch(unittest.TestCase):
    LOCK = 'contents.snow_chase.unlock=[{"type":"cleared","content":"outpost_captain"},{"type":"earned","currency":"xp","min":400}]'

    def test_locked_slots_get_no_reward(self):
        base = t3(3, 1)
        cand = t3(3, 1, [self.LOCK])
        hit = 0
        for i in range(10):
            sim = GrowthSim(base, "expert_50", settings(base), seed=3, run_index=i).run()
            r = replay_growth(cand, sim.log, settings(cand), "expert_50", finished=sim.finished)
            s = r.summary()
            n = sum(s["mismatch"].values())
            if n:
                hit += 1
                self.assertTrue(all(k.startswith("잠김: ") for k in s["mismatch"]))
                self.assertTrue(any("XP 누적 400" in k for k in s["mismatch"]))
                # 잠긴 슬롯은 보상·콘텐츠 통계 없음 → 설원 추격 성공 수가 줄고 파편 유입도 준다
                ok_base = sim.summary()["contents"]["snow_chase"]["successes"]
                ok_cand = s["contents"].get("snow_chase", {}).get("successes", 0)
                self.assertLess(ok_cand, ok_base)
                self.assertEqual(s["currency"]["inflow"].get("rift_shard", 0), ok_cand)
                # 시간은 그대로 흐른다
                self.assertEqual(r.play, sim.play)
        self.assertGreater(hit, 0)

    def test_exogenous_rejects_unlock_change_linked_accepts(self):
        with tempfile.TemporaryDirectory() as d:
            cands = {"c3_s1": {"label": "기준", "sets": [f"{COST}=3", f"{PAY}=1"]},
                     "lock": {"label": "해금 지연", "sets": [f"{COST}=3", f"{PAY}=1", self.LOCK]}}
            spec = load_spec(write_spec(d, candidates=cands))
            with self.assertRaises(PackError) as cm:
                check_fixed(spec, build_packs(spec))
            self.assertIn("linked_unlock", str(cm.exception))
            self.assertIn("contents.snow_chase.unlock", str(cm.exception))
            spec = load_spec(write_spec(d, candidates=cands, experiment_type="linked_unlock"))
            out, _ = run_compare(spec, runs=20, seeds=[1], cohorts=["expert_50"])
            mm = out["results"]["fixed_activity"]["lock|expert_50"]["mismatch"]
            self.assertGreater(mm["slots"], 0)
            self.assertTrue(all(k.startswith("잠김") for k in mm["reasons"]))
            self.assertEqual(out["results"]["fixed_activity"]["c3_s1|expert_50"]["mismatch"]["slots"], 0)
            self.assertTrue(any("참고용" in w for w in out["warnings"]))

    def test_goal_and_cohort_fixed(self):
        with tempfile.TemporaryDirectory() as d:
            cands = {"c3_s1": {"label": "기준"}, "g": {"label": "목표 변경", "sets": ["goals.G3.target.min=7"]}}
            spec = load_spec(write_spec(d, candidates=cands))
            with self.assertRaises(PackError) as cm:
                check_fixed(spec, build_packs(spec))
            self.assertIn("G3", str(cm.exception))
            cands["g"] = {"label": "기한 변경", "sets": ["cohorts.novice_25.label=\"x\""]}
            spec = load_spec(write_spec(d, candidates=cands))
            with self.assertRaises(PackError):
                check_fixed(spec, build_packs(spec))


class TestCarryover(unittest.TestCase):
    def test_ledger_and_not_earned(self):
        p = t3(5, 1)
        carry = {"rift_shard": 2, "hanner": 10}
        for i in range(10):
            sim = GrowthSim(p, "novice_25", settings(p), seed=5, run_index=i, carryover=carry).run()
            ct = sim.currency_totals(sim.play)
            for cur in p["currencies"]:
                self.assertEqual(ct["opening"].get(cur, 0) + ct["inflow"].get(cur, 0) - ct["spend"].get(cur, 0),
                                 ct["end"].get(cur, 0), cur)
                self.assertEqual(ct["end"].get(cur, 0), sim.bal[cur], cur)
                self.assertEqual(ct["inflow"].get(cur, 0), sim.earned_total[cur], cur)
                self.assertEqual(sum(v for k, v in ct["sources"].items() if k.endswith(":" + cur)),
                                 ct["inflow"].get(cur, 0))
                self.assertEqual(sum(v for k, v in ct["sinks"].items() if k.endswith(":" + cur)),
                                 ct["spend"].get(cur, 0))
            self.assertEqual(ct["opening"]["rift_shard"], 2)

    def test_carryover_closes_gap(self):
        # 파편 5·성공당 1: 고정 기록(설원 추격 성공 3회)에선 2 부족 → 이월 2로 달성
        p = t3(5, 1)
        sim = GrowthSim(p, "expert_50", settings(t3(3, 1)), seed=2).run()
        base_log = GrowthSim(t3(3, 1), "expert_50", settings(t3(3, 1)), seed=2).run()
        a = replay_growth(p, base_log.log, settings(p), "expert_50").summary()["goals"]["G3"]
        b = replay_growth(p, base_log.log, settings(p), "expert_50", carryover={"rift_shard": 2}).summary()["goals"]["G3"]
        self.assertEqual(a["status"], "material_short")
        self.assertTrue(b["achieved"])
        del sim

    def test_bad_carryover(self):
        p = t3()
        with self.assertRaises(PackError):
            GrowthSim(p, "novice_25", settings(p), carryover={"gold": 1})
        with self.assertRaises(PackError):
            GrowthSim(p, "novice_25", settings(p), carryover={"rift_shard": -1})


class TestCompareRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = load_spec(SPEC_T3)
        cls.out, _ = run_compare(cls.spec, runs=40, seeds=[11])   # 명세의 4코호트 전부(허용 기준 완전 평가)

    def test_baseline_fixed_equals_linked(self):
        f = self.out["results"]["fixed_activity"]["c3_s1|novice_25"]
        l = self.out["results"]["linked"]["c3_s1|novice_25"]
        for g in self.out["goals"]:
            self.assertEqual(f["goals"][g]["achievement_rate"], l["goals"][g]["achievement_rate"])
        self.assertEqual(f["currency_stats"], l["currency_stats"])

    def test_same_rate_different_balance(self):
        rows = self.out["results"]["fixed_activity"]
        ends = [rows[f"c{c}_s2|novice_25"]["currency_stats"]["rift_shard"]["end"]["p50"] for c in (3, 4, 5)]
        rates = [rows[f"c{c}_s2|novice_25"]["goals"]["G3"]["achievement_rate"] for c in (3, 4, 5)]
        self.assertEqual(len(set(rates)), 1)
        self.assertEqual(ends, [3, 2, 1])

    def test_currency_not_summed(self):
        cs = self.out["results"]["linked"]["c4_s1|novice_25"]["currency_stats"]
        self.assertEqual(set(cs), set(t3()["currencies"]))
        for cur, v in cs.items():
            for k in ("opening", "inflow", "spend", "end"):
                self.assertEqual(set(v[k]), {"mean", "p10", "p50", "p90"})

    def test_acceptance(self):
        acc = self.out["acceptance"]
        self.assertTrue(acc["complete"])
        self.assertEqual(acc["passed"], ["c4_s1"])
        self.assertEqual(acc["candidates"]["c4_s1"]["evaluated"], 18)
        self.assertEqual(acc["candidates"]["c4_s1"]["required"], 18)
        fails = {k: {f["rule"] for f in v["fails"]} for k, v in acc["candidates"].items()}
        self.assertIn("G3_needs_play", fails["c3_s1"])
        self.assertIn("shard_surplus", fails["c3_s2"])
        self.assertNotIn("@reference", acc["candidates"])

    def test_reference_has_no_g3(self):
        r = self.out["results"]["linked"]["@reference|novice_25"]
        self.assertNotIn("G3", r["goals"])
        d = self.out["deltas"]["linked|c5_s1|novice_25"]
        self.assertIsNone(d["G3"]["vs_reference"])
        self.assertIsNotNone(d["G1"]["vs_reference"])


class TestPolicyTable(unittest.TestCase):
    def test_unsupported_and_changes(self):
        base = load_pack()
        p = t3(5, 2)
        rows = policy_rows(p, base)
        self.assertTrue(all(r["binding"] == r["cap"] == r["reset"] == UNSUPPORTED for r in rows))
        rs = [r for r in rows if r["currency"] == "rift_shard"]
        self.assertEqual(len(rs), 1)
        self.assertIn("신규 지급", rs[0]["change"])
        self.assertIn("신규 재화", rs[0]["change"])
        self.assertEqual(rs[0]["amount"], "2")
        self.assertEqual(rs[0]["kind"], "반복")
        self.assertIn("t3_mastery 5", rs[0]["sinks"])
        rows2 = policy_rows(p, t3(3, 1))
        rs = [r for r in rows2 if r["currency"] == "rift_shard"][0]
        self.assertIn("수량 1→2", rs["change"])
        self.assertIn("사용처 t3_mastery 3→5", rs["change"])

    def test_no_supplier_row_and_export(self):
        p = load_pack(None, [OV / "t3_mastery.json"], allow_unsupplied=["rift_shard"])
        rows = policy_rows(p)
        rs = [r for r in rows if r["currency"] == "rift_shard"]
        self.assertEqual(rs[0]["source"], "지급처 없음")
        parsed = list(csv.reader(io.StringIO(to_csv(rows))))
        self.assertEqual(len(parsed), len(rows) + 1)
        self.assertEqual(parsed[0][-3:], ["귀속", "상한", "리셋"])
        md = to_markdown(rows, "t", "n")
        self.assertIn("지급처 없음", md)
        self.assertEqual(md.count("\n| rift_shard"), 1)


class TestCli(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_compare_and_table(self):
        with tempfile.TemporaryDirectory() as d:
            js = Path(d) / "c.json"
            rc, out, _ = self.run_cli("growth", "compare", str(SPEC_T3), "--runs", "10", "--seeds", "1",
                                      "--cohorts", "novice_25", "--carryover", "rift_shard=1", "--json", str(js))
            self.assertEqual(rc or 0, 0)
            self.assertIn("원작 수치가 아닙니다", out)
            self.assertIn("rift_shard", out)
            self.assertIn("합격", out)
            data = json.loads(js.read_text(encoding="utf-8"))
            self.assertEqual(data["carryover"]["novice_25"], {"rift_shard": 1})
            self.assertIn("c5_s2", data["metadata"]["packs"])
            md = Path(d) / "t.md"
            rc, out, _ = self.run_cli("growth", "table", "--overlay", str(T3[0]), "--overlay", str(T3[1]),
                                      "--base-pack", str(ROOT / "packs" / "frontier_v1.json"), "--out", str(md))
            self.assertIn("미지원", md.read_text(encoding="utf-8"))

    def test_validate_reports(self):
        rc, out, err = self.run_cli("growth", "validate", "--overlay", str(T3[0]))
        self.assertEqual(rc, 2)
        self.assertIn("rift_shard", out + err)
        rc, out, _ = self.run_cli("growth", "validate", "--overlay", str(T3[0]), "--allow-unsupplied", "rift_shard")
        self.assertEqual(rc or 0, 0)
        self.assertIn("경고(허용됨)", out)


if __name__ == "__main__":
    unittest.main()
