"""dc9ac00 검토 결함 회귀: 검사하지 않은 후보의 합격, 조건부 설계도 도달성, 기한별 부족량, 지급 변경표."""
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from growthsim.cli import main
from growthsim.growth import GrowthSim
from growthsim.growth_compare import METRICS, currency_stats, load_spec, run_compare
from growthsim.growth_table import policy_rows, to_csv, to_markdown
from growthsim.pack import PackError, load_pack, supply_check, variant_settings

ROOT = Path(__file__).resolve().parent.parent
OV = ROOT / "packs" / "overlays"
SPEC_T3 = ROOT / "packs" / "compare" / "t3_cost_supply.json"
BP_TRUST = ('reward_rules.R/snow_chase/first={"content":"snow_chase","when":"success_count_after",'
            '"after":[{"type":"earned","currency":"trust","min":%d}],"at_count":1,"items":["bp_t2"]}')


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(list(argv))
    return rc or 0, out.getvalue(), err.getvalue()


def spec_file(d, **over):
    spec = json.loads(SPEC_T3.read_text(encoding="utf-8"))
    acc = over.pop("acceptance_obj", None)
    spec.update(over)
    if acc is not None:
        (Path(d) / "acc.json").write_text(json.dumps(acc, ensure_ascii=False), encoding="utf-8")
        spec["acceptance"] = "acc.json"
    p = Path(d) / "spec.json"
    p.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return p


# ------------------------------------------------------------------ P0: 합격 판정

class TestAcceptanceCompleteness(unittest.TestCase):
    def test_missing_mode_is_hold_not_pass(self):
        """재현: 허용 기준은 linked를 요구하는데 fixed_activity만 실행 → 검사 0건, 합격 없음."""
        out, _ = run_compare(load_spec(SPEC_T3), runs=3, seeds=[20261208], cohorts=["novice_25"],
                             modes=["fixed_activity"])
        acc = out["acceptance"]
        self.assertEqual(acc["passed"], [])
        self.assertFalse(acc["complete"])
        for k, v in acc["candidates"].items():
            self.assertEqual(v["verdict"], "hold", k)
            self.assertFalse(v["pass"])
            self.assertEqual(v["evaluated"], 0)
            self.assertEqual(v["required"], 18)
            self.assertTrue(all(m["why"] == "모드 linked 미실행" for m in v["missing"]))

    def test_missing_cohort_is_hold(self):
        out, _ = run_compare(load_spec(SPEC_T3), runs=20, seeds=[1], cohorts=["novice_25"], modes=["linked"])
        v = out["acceptance"]["candidates"]["c4_s1"]
        self.assertEqual(v["verdict"], "hold")
        self.assertEqual(v["fails"], [])
        whys = {m["why"] for m in v["missing"]}
        self.assertEqual(whys, {"코호트 novice_50 미실행", "코호트 expert_25 미실행", "코호트 expert_50 미실행"})
        # 확정 실패는 누락이 있어도 탈락
        self.assertEqual(out["acceptance"]["candidates"]["c3_s1"]["verdict"], "fail")

    def test_cli_and_json_do_not_show_pass(self):
        with tempfile.TemporaryDirectory() as d:
            js = Path(d) / "o.json"
            rc, out, _ = cli("growth", "compare", str(SPEC_T3), "--runs", "3", "--seeds", "20261208",
                             "--cohorts", "novice_25", "--modes", "fixed_activity", "--json", str(js))
            self.assertEqual(rc, 0)
            self.assertIn("합격: 없음", out)
            self.assertIn("판정 유보 [검사 0/18건]", out)
            self.assertIn("못 한 검사: 모드 linked 미실행", out)
            self.assertIn("허용 기준 판정 요약: 합격 없음", out)
            self.assertNotRegex(out, r": 합격 \[")
            data = json.loads(js.read_text(encoding="utf-8"))
            acc = data["acceptance"]
            self.assertEqual(acc["passed"], [])
            self.assertFalse(acc["complete"])
            self.assertEqual({v["verdict"] for v in acc["candidates"].values()}, {"hold"})

    def test_censored_rate_straddle_is_hold(self):
        """관측이 기한 전에 끝나면 달성률은 범위. 범위가 기준을 가로지르면 유보, 범위 전체가 밖이면 탈락."""
        with tempfile.TemporaryDirectory() as d:
            sp = json.loads(SPEC_T3.read_text(encoding="utf-8"))
            obs = "observation.max_sessions=9"   # 25분 × 9 = 225분 < G3 기한 260분 → 관측 중단
            base = {**sp["base"], "sets": sp["base"].get("sets", []) + [obs]}
            ref = {**sp["reference"], "sets": sp["reference"].get("sets", []) + [obs]}
            rules = lambda mn: [{"id": "floor", "metric": "achievement_rate", "goal": "G3", "min": mn, "cohorts": ["novice_25"]}]
            acc = {"id": "t", "modes": ["linked"], "rules": rules(0.5)}
            out, _ = run_compare(load_spec(spec_file(d, base=base, reference=ref, acceptance_obj=acc)), runs=60, seeds=[3],
                                 cohorts=["novice_25"], modes=["linked"])
            g3 = out["results"]["linked"]["c5_s1|novice_25"]["goals"]["G3"]
            n, lo, cz = g3["population"], g3["achieved"], g3["status"]["censored"]
            self.assertGreater(cz, 0)
            lo_r, hi_r = lo / n, (lo + cz) / n
            mid = (lo_r + hi_r) / 2
            for mn, want in ((mid, "hold"), (hi_r + 0.01, "fail"), (max(0.0, lo_r - 0.01), "pass")):
                acc["rules"] = rules(mn)
                out, _ = run_compare(load_spec(spec_file(d, base=base, reference=ref, acceptance_obj=acc)), runs=60, seeds=[3],
                                     cohorts=["novice_25"], modes=["linked"])
                v = out["acceptance"]["candidates"]["c5_s1"]
                self.assertEqual(v["verdict"], want, (mn, lo_r, hi_r))
                self.assertEqual(tuple(v["checks"][0]["range"]), (lo_r, hi_r))

    def test_bad_acceptance_inputs_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            for rules, frag in (([], "규칙이 하나도"),
                                ([{"id": "x", "metric": "achievement_rate", "goal": "G9", "min": 0.5}], "G9"),
                                ([{"id": "x", "metric": "achievement_rate", "goal": "G3", "min": 0.5,
                                   "cohorts": ["nobody"]}], "nobody"),
                                ([{"id": "x", "metric": "time_share", "max": 0.3}], "content")):
                spec = load_spec(spec_file(d, acceptance_obj={"id": "t", "modes": ["linked"], "rules": rules}))
                with self.assertRaises(PackError) as cm:
                    run_compare(spec, runs=2, seeds=[1], cohorts=["novice_25"])
                self.assertIn(frag, str(cm.exception))

    def test_no_boss_metric(self):
        self.assertFalse([m for m in METRICS if "boss" in m or "clear" in m])


# ------------------------------------------------------------------ P0: 조건부 설계도

class TestConditionalItemReachability(unittest.TestCase):
    def test_blueprint_after_trust2_rejected(self):
        with self.assertRaises(PackError) as cm:
            load_pack(None, (), [BP_TRUST % 2])
        msg = str(cm.exception)
        for frag in ("goals.G2", "bp_t2", "reward_rules.R/snow_chase/first", "신뢰 누적 2", "trust", "1 < 2"):
            self.assertIn(frag, msg)

    def test_satisfiable_control_passes_and_grants(self):
        p = load_pack(None, (), [BP_TRUST % 1])
        self.assertEqual(supply_check(p), ([], []))
        sim = GrowthSim(p, "expert_50", variant_settings(p), seed=1).run()
        self.assertIn("bp_t2", sim.items)

    def test_explicit_shortage_experiment_is_warning(self):
        p = load_pack(None, (), [BP_TRUST % 2], allow_unsupplied=["trust"])
        errors, warnings = supply_check(p)
        self.assertEqual(errors, [])
        self.assertTrue(any("bp_t2" in w and "의도적 공급 부족 허용" in w for w in warnings))
        sim = GrowthSim(p, "expert_50", variant_settings(p), seed=1).run()
        self.assertNotIn("bp_t2", sim.items)
        self.assertEqual(sim.summary()["goals"]["G2"]["status"], "prereq_locked")

    def test_after_on_other_when_rejected(self):
        with self.assertRaises(PackError) as cm:
            load_pack(None, (), ['reward_rules.R/snow_chase/first.after=[{"type":"earned","currency":"trust","min":2}]'])
        self.assertIn("reward_rules.R/snow_chase/first.after", str(cm.exception))

    def test_unlock_cycle_and_item_currency_same_rule(self):
        # 재화도 같은 조건: 휘장 보너스 C가 도달 불가 조건이면 공급에 넣지 않는다
        p = load_pack(None, (), ['reward_rules.R/supply_escort/emblem_bonus_C.after=[{"type":"earned","currency":"trust","min":5}]',
                                 'reward_rules.R/outpost_captain/emblem_A.plans=["A"]',
                                 'validation.allow_unsupplied=[{"currency":"emblem","reason":"test"}]'])
        _e, w = supply_check(p, ["C"])
        self.assertTrue(any("emblem" in x for x in w))


# ------------------------------------------------------------------ P1: 기한별 부족량

def _fake(goal_shorts, censored=()):
    goals = {}
    for gid in ("G0", "G1", "G2", "G3"):
        g = {"achieved": False}
        if gid in goal_shorts:
            g["short_by_unconfirmed" if gid in censored else "short_by"] = goal_shorts[gid]
        goals[gid] = g
    z = {"opening": {}, "inflow": {}, "spend": {}, "end": {}, "sources": {}, "sinks": {}}
    return {"goals": goals, "currency": z}


class TestShortageByDeadline(unittest.TestCase):
    def setUp(self):
        self.pack = load_pack(None, [OV / "t3_mastery.json", OV / "t3_shard_supply.json"])

    def test_three_goals_one_each_not_summed(self):
        rs = [_fake({"G1": {"hanner": 1}, "G2": {"hanner": 1}, "G3": {"hanner": 1}}), _fake({})]
        cs = currency_stats(self.pack, rs)["hanner"]
        self.assertNotIn("short_amount", cs)
        self.assertEqual(cs["short_unique_count"], 1)
        self.assertEqual(cs["short_unique_rate"], 0.5)
        for gid in ("G1", "G2", "G3"):
            b = cs["short_by_goal"][gid]
            self.assertEqual(b["count"], 1)
            self.assertEqual(b["amount"]["p50"], 1)
            self.assertEqual(b["amount"]["p90"], 1)
            self.assertEqual(b["deadline"], self.pack["goals"][gid]["deadline"])
        self.assertEqual(cs["short_by_goal"]["G0"]["count"], 0)

    def test_censored_not_confirmed(self):
        rs = [_fake({"G3": {"rift_shard": 2}}, censored={"G3"})]
        cs = currency_stats(self.pack, rs)["rift_shard"]
        self.assertEqual(cs["short_by_goal"]["G3"]["count"], 0)
        self.assertEqual(cs["short_by_goal"]["G3"]["censored_unconfirmed"], 1)
        self.assertEqual(cs["short_unique_count"], 0)

    def test_engine_censored_goal_has_no_confirmed_shortage(self):
        p = load_pack(None, [OV / "t3_mastery.json"], ["observation.max_sessions=9"], allow_unsupplied=["rift_shard"])
        sim = GrowthSim(p, "novice_25", variant_settings(p), seed=1).run()
        g3 = sim.summary()["goals"]["G3"]
        self.assertEqual(g3["status"], "censored")
        self.assertNotIn("short_by", g3)
        if g3["reason"] == "material_short":
            self.assertEqual(g3["short_by_unconfirmed"], {"rift_shard": 3})

    def test_each_deadline_uses_its_own_balance(self):
        # 같은 실행에서 G1(100분)·G3(260분) 기한 잔액이 다르면 부족량도 다르다
        p = load_pack(None, [OV / "t3_mastery.json"], ["investments.t3_mastery.cost.hanner=500"],
                      allow_unsupplied=["rift_shard"])
        sim = GrowthSim(p, "expert_50", variant_settings(p), seed=2).run()
        s = sim.summary()
        for gid in ("G1", "G2", "G3"):
            g = s["goals"][gid]
            if "short_by" in g:
                bal = sim.balance_at(p["goals"][gid]["deadline"]["value"])
                cost = p["investments"][g["first_incomplete"]]["cost"]
                self.assertEqual(g["short_by"], {c: n - bal[c] for c, n in cost.items() if bal[c] < n})
        self.assertEqual(sim.balance_at_session(sim.session), sim.bal)


# ------------------------------------------------------------------ P1: 지급 변경표

class TestPolicyChanges(unittest.TestCase):
    def setUp(self):
        self.base = load_pack()

    def changed(self, *sets):
        rows = policy_rows(load_pack(None, (), list(sets)), self.base)
        return rows, {(r["currency"], r["source_id"]): r["change"] for r in rows if r["change"]}

    def both_formats(self, rows, needle):
        self.assertIn(needle, to_markdown(rows))
        self.assertTrue(any(needle in cell for line in csv.reader(io.StringIO(to_csv(rows))) for cell in line))

    def test_c_plan_count_2_to_4(self):
        rows, ch = self.changed("reward_rules.R/supply_escort/emblem_bonus_C.at_count=4")
        self.assertEqual(ch, {("emblem", "R/supply_escort/emblem_bonus_C"): "성공 횟수 2회→4회"})
        self.both_formats(rows, "성공 횟수 2회→4회")
        r = [x for x in rows if x["source_id"] == "R/supply_escort/emblem_bonus_C"][0]
        self.assertIn("4번째 성공", r["condition"])

    def test_claim_deleted(self):
        rows, ch = self.changed("claims.C/escort_supply=null")
        self.assertEqual(set(ch), {("ore", "C/escort_supply"), ("hanner", "C/escort_supply")})
        for v in ch.values():
            self.assertTrue(v.startswith("수령 삭제(이전: 지급처 호위 일회 보급"))
            self.assertIn("수량 2", v)
        self.both_formats(rows, "수령 삭제(이전: 지급처 호위 일회 보급")

    def test_claim_added_and_condition_changed(self):
        rows, ch = self.changed('claims.C/bonus={"name":"보너스","limit":"account_once","requires":[],"grant":{"ore":1}}',
                                'claims.C/escort_supply.requires=[{"type":"cleared","content":"outpost_captain"},'
                                '{"type":"balance","currency":"trust","min":1}]')
        self.assertEqual(ch[("ore", "C/bonus")], "신규 수령")
        self.assertEqual(ch[("ore", "C/escort_supply")], "조건 폐허 초소 클리어; 신뢰 보유 1→초소 대장 클리어; 신뢰 보유 1")

    def test_source_plans_amount_rule_delete(self):
        rows, ch = self.changed('reward_rules.R/outpost_captain/emblem_A.plans=["A","B","C"]',
                                'reward_rules.R/snow_chase/first.content="snow_final"',
                                'reward_rules.R/ore_scout/repeat.grant.ore=5',
                                'reward_rules.R/ruined_outpost/first=null')
        self.assertEqual(ch[("emblem", "R/outpost_captain/emblem_A")], "보상안 A,C→A,B,C")
        self.assertIn("지급처 설원 추격→설원 결전", ch[("bp_t2", "R/snow_chase/first")])
        self.assertEqual(ch[("ore", "R/ore_scout/repeat")], "수량 4→5")
        self.assertTrue(ch[("ore", "R/ruined_outpost/first")].startswith("지급 삭제(이전: 지급처 폐허 초소, 구분 최초"))
        self.both_formats(rows, "보상안 A,C→A,B,C")

    def test_identical_pack_has_no_changes(self):
        _rows, ch = self.changed()
        self.assertEqual(ch, {})

    def test_cli_csv_md_same_rows(self):
        with tempfile.TemporaryDirectory() as d:
            args = ["growth", "table", "--set", "claims.C/escort_supply=null", "--set",
                    "reward_rules.R/supply_escort/emblem_bonus_C.at_count=4", "--base-pack", str(ROOT / "packs" / "frontier_v1.json")]
            cli(*args, "--format", "csv", "--out", str(Path(d) / "t.csv"))
            cli(*args, "--format", "md", "--out", str(Path(d) / "t.md"))
            c = list(csv.reader(io.StringIO((Path(d) / "t.csv").read_text(encoding="utf-8"))))
            md = [l for l in (Path(d) / "t.md").read_text(encoding="utf-8").splitlines() if l.startswith("| ") and "---" not in l]
            self.assertEqual(len(c), len(md))
            chg = [r[10] for r in c[1:] if r[10]]
            self.assertEqual(len(chg), 3)
            for x in chg:
                self.assertIn(x.replace("|", "\\\\|"), "\n".join(md))


if __name__ == "__main__":
    unittest.main()
