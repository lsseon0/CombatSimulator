"""지급 정책 비교 회귀 테스트(가상 데이터): 2회차 훈련 인장을 어디서 지급할까?

A 전용 훈련 반복형(동료 대련 성공마다 3), B 기존 활동 병행형(옛 야영지 복귀 성공마다 3, 대련 인장 제거),
C 첫 참여 보상형(대련 성공마다 1 + 회차 첫 성공 4). 비용 6, 나머지 정의는 같다.
"""
import copy
import json
import unittest
from pathlib import Path

from growthsim import payout as po
from growthsim.growth import GrowthSim
from growthsim.growth_compare import build_packs, evaluate_acceptance, load_spec, run_compare
from growthsim.pack import variant_settings

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "packs/compare/vdf_campaign_seal_source.json"
SPEC = load_spec(SPEC_PATH)
PACKS = {k: p for k, (_l, p) in build_packs(SPEC).items()}
SEAL = "train_seal"


def cycle2_sim(key, seed=1):
    """2회차에 막 들어온 상태(동료 대련 해금). 회차 완료 조건만 비워 실제 start_next_cycle로 넘어간다."""
    pack = copy.deepcopy(PACKS[key])
    s = GrowthSim(pack, "novice_50", variant_settings(pack, timing="hold"), seed=seed)
    s.camp = dict(s.camp, complete_when=[])
    s.start_next_cycle()
    assert s.cycle == 2 and "f_training" in s.unlocked
    return s


def seal_total(s):
    return sum(q for _t, _s, _src, c, q in s.ledger_in if c == SEAL)


def run_attempts(key, seq, content="f_training", next_cycle_after=None):
    s = cycle2_sim(key)
    if content == "f_return":
        s.unlocked["f_return"] = s.play                       # 옛 야영지 복귀(2회차·야영지 개척 클리어) 열림 상태
    out = []
    for i, ok in enumerate(seq):
        if next_cycle_after is not None and i == next_cycle_after:
            s.start_next_cycle()
            s.unlocked.setdefault(content, s.play)
        s.attempt(content, success=ok)
        out.append(seal_total(s))
    return s, out


class Cumulative(unittest.TestCase):
    def test_preview_matches_rules(self):
        self.assertEqual(po.cumulative(PACKS["A"], SEAL, "f_training")["cumulative"], [3, 6, 9])
        self.assertEqual(po.cumulative(PACKS["B"], SEAL, "f_training")["cumulative"], [0, 0, 0])
        self.assertEqual(po.cumulative(PACKS["B"], SEAL, "f_return")["cumulative"], [3, 6, 9])
        self.assertEqual(po.cumulative(PACKS["C"], SEAL, "f_training")["cumulative"], [5, 6, 7])

    def test_engine_three_training_successes(self):
        for key, want in (("A", [3, 6, 9]), ("B", [0, 0, 0]), ("C", [5, 6, 7])):
            _s, got = run_attempts(key, [True, True, True])
            self.assertEqual(got, want, key)

    def test_failure_does_not_consume_first_bonus(self):
        _s, got = run_attempts("C", [False, True, False, True])
        self.assertEqual(got, [0, 5, 5, 6])

    def test_next_cycle_first_success_again(self):
        s, got = run_attempts("C", [True, True, True], next_cycle_after=2)
        self.assertEqual(s.cycle, 3)
        self.assertEqual(got, [5, 6, 11])                     # 3회차 첫 대련 성공에서 다시 5

    def test_return_two_successes(self):
        res = {}
        for key in ("A", "B", "C"):
            s, got = run_attempts(key, [True, True], content="f_return")
            res[key] = (got[-1], sorted((src, c, q) for _t, _s2, src, c, q in s.ledger_in if c != SEAL))
        self.assertEqual({k: v[0] for k, v in res.items()}, {"A": 0, "B": 6, "C": 0})
        self.assertEqual(res["A"][1], res["B"][1])            # 인장 밖 기존 보상은 같은 기록에서 동일
        self.assertEqual(res["A"][1], res["C"][1])
        self.assertTrue(res["A"][1])


class Edits(unittest.TestCase):
    def test_move_source_builds_B(self):
        p, tgt = po.move_source(PACKS["A"], SEAL, "R/f_training/seal", "f_return")
        self.assertNotIn("R/f_training/seal", p["reward_rules"])             # 빈 규칙은 삭제, 활동은 유지
        self.assertIn("f_training", p["contents"])
        self.assertEqual(p["reward_rules"][tgt]["grant"][SEAL], 3)
        self.assertEqual(p["reward_rules"]["R/f_return/repeat"]["grant"], PACKS["A"]["reward_rules"]["R/f_return/repeat"]["grant"]
                         if tgt != "R/f_return/repeat" else p["reward_rules"]["R/f_return/repeat"]["grant"])
        for c in ("f_training", "f_return"):
            self.assertEqual(po.cumulative(p, SEAL, c), po.cumulative(PACKS["B"], SEAL, c))
        self.assertEqual(PACKS["A"]["reward_rules"]["R/f_training/seal"]["grant"], {SEAL: 3})   # 원본 불변

    def test_split_first_builds_C(self):
        p = po.split_first(PACKS["A"], SEAL, "f_training", 1, 4)
        self.assertEqual(po.cumulative(p, SEAL, "f_training"), po.cumulative(PACKS["C"], SEAL, "f_training"))
        whens = sorted(r["when"] for r in p["reward_rules"].values() if r["content"] == "f_training")
        self.assertEqual(whens, ["cycle_first_success", "success"])

    def test_compare_table_side_by_side(self):
        t = po.compare_table({k: PACKS[k] for k in "ABC"}, SEAL)
        rows = {r["content"]: r for r in t["rows"]}
        self.assertEqual(rows["f_training"]["cumulative"]["A"]["cumulative"], [3, 6, 9])
        self.assertEqual(rows["f_training"]["cumulative"]["C"]["cumulative"], [5, 6, 7])
        self.assertEqual(rows["f_return"]["cumulative"]["B"]["cumulative"], [3, 6, 9])
        self.assertTrue(rows["f_return"]["changed"]["B"])
        self.assertFalse(rows["f_training"]["changed"]["A"])
        self.assertEqual(t["costs"]["A"], {"guard_sword.drill.learn": 6})
        self.assertEqual(t["costs"]["B"], t["costs"]["C"])

    def test_other_rewards_identical(self):
        def without_seal(p):
            out = {}
            for rid, r in p["reward_rules"].items():
                g = {c: q for c, q in (r.get("grant") or {}).items() if c != SEAL}
                if g or r.get("items"):
                    out[(r["content"], r["when"], json.dumps(g, sort_keys=True))] = r.get("items")
            return out
        self.assertEqual(without_seal(PACKS["A"]), without_seal(PACKS["B"]))
        self.assertEqual(without_seal(PACKS["A"]), without_seal(PACKS["C"]))
        for k in ("B", "C"):
            for sec in ("contents", "profiles", "investments", "goals", "policies", "builds", "actions"):
                self.assertEqual(PACKS["A"][sec], PACKS[k][sec], f"{k}.{sec}")


class AASame(unittest.TestCase):
    def test_aa_zero_difference(self):
        spec = copy.deepcopy(SPEC)
        spec["candidates"] = {"A": spec["candidates"]["A"], "A2": copy.deepcopy(spec["candidates"]["A"])}
        spec.pop("reference")
        spec["acceptance"] = None
        out, _ = run_compare(spec, runs=6, seeds=[5], cohorts=["novice_25"], modes=["linked", "fixed_activity"])
        for m in ("linked", "fixed_activity"):
            a, b = out["results"][m]["A|novice_25"], out["results"][m]["A2|novice_25"]
            self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True), m)
            self.assertTrue(all(v["vs_baseline"] == 0 for v in out["deltas"][f"{m}|A2|novice_25"].values()))


def _goal(pop, achieved, censored=0, entrants=None):
    g = {"population": pop, "achieved": achieved, "achievement_rate": achieved / pop,
         "status": {"achieved": achieved, "censored": censored}}
    if entrants is not None:
        g.update(entrants=entrants, achievement_rate_entrants=achieved / entrants, cycle=2)
    return g


class VirtualVerdict(unittest.TestCase):
    """판정 규칙(기존 pass/fail/hold)을 가상 집계로 확인. 코호트 하나만 요구하도록 줄인다."""
    ACC = copy.deepcopy(SPEC["acceptance"])
    for r in ACC["rules"]:
        r["cohorts"] = ["novice_25"]

    def out(self, n1_ach, n1_cens, c2_ach):
        common = ["G0", "C1A", "C1B", "C2", "C3"]
        cand = {"goals": {"N1": _goal(1000, n1_ach, n1_cens, entrants=1000),
                          **{g: _goal(1000, c2_ach if g == "C2" else 800) for g in common}}}
        ref = {"goals": {g: _goal(1000, 800) for g in common}}
        return {"keys": ["A", "@reference"], "baseline": "A", "modes": ["linked"], "cohorts": ["novice_25"],
                "results": {"linked": {"A|novice_25": cand, "@reference|novice_25": ref}}}

    def test_new_goal_ok_but_common_drop_fails(self):
        v = evaluate_acceptance(self.out(650, 0, 740), self.ACC, {"cohorts": ["novice_25"]})["candidates"]["A"]
        self.assertEqual(v["verdict"], "fail")
        self.assertEqual([f["rule"] for f in v["fails"]], ["common_drop"])

    def test_straddling_range_holds(self):
        v = evaluate_acceptance(self.out(590, 30, 800), self.ACC, {"cohorts": ["novice_25"]})["candidates"]["A"]
        self.assertEqual(v["verdict"], "hold")
        h = [x for x in v["holds"] if x["rule"] == "N1_entrants"][0]
        self.assertAlmostEqual(h["range"][0], 0.59)
        self.assertAlmostEqual(h["range"][1], 0.62)

    def test_pass(self):
        v = evaluate_acceptance(self.out(650, 0, 790), self.ACC, {"cohorts": ["novice_25"]})["candidates"]["A"]
        self.assertEqual(v["verdict"], "pass")


class Analyze(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out, packs = run_compare(SPEC, runs=6, seeds=[3, 4], cohorts=["novice_25"], modes=["linked", "fixed_activity"])
        from growthsim.growth_compare import compare_document
        cls.doc = json.loads(json.dumps(compare_document(SPEC, out, packs, "test", [])))
        cls.r = po.analyze(cls.doc, SEAL, ["C4", "C5"])

    def test_structure(self):
        r = self.r
        self.assertEqual(r["new_goals"], ["N1"])
        self.assertEqual(r["common_goals"], ["G0", "C1A", "C1B", "C2", "C3"])
        self.assertEqual(r["candidates"], ["A", "B", "C"])
        self.assertIsNone(r["linked"]["@reference"]["novice_25"]["goals"]["N1"])          # 미도입: 해당 없음
        self.assertFalse(r["linked"]["@reference"]["novice_25"]["defined"])
        n1 = r["linked"]["A"]["novice_25"]["goals"]["N1"]
        self.assertEqual(len(r["linked"]["A"]["novice_25"]["minutes"]), 2)
        self.assertIsNotNone(n1["seed_range_entrants"])
        for k in "ABC":
            self.assertIn(r["verdicts"][k]["verdict"], ("pass", "fail", "hold"))
        self.assertIn("C4", r["followups"]["A"]["novice_25"])

    def test_fixed_same_record_supply_differs(self):
        f = self.r["fixed"]
        # 같은 활동 기록: 시도 횟수는 후보 간 같고, 지급은 규칙과 그 활동 빈도에 따라 다르다
        for c in ("f_training", "f_return"):
            self.assertEqual(f["A"]["novice_25"]["contents"][c]["attempts"], f["B"]["novice_25"]["contents"][c]["attempts"])
        a, b = f["A"]["novice_25"], f["B"]["novice_25"]
        self.assertAlmostEqual(a["contents"]["f_training"]["granted"], 3 * a["contents"]["f_training"]["successes"])
        self.assertAlmostEqual(b["contents"]["f_return"]["granted"], 3 * b["contents"]["f_return"]["successes"])
        self.assertEqual(b["contents"]["f_training"]["granted"], 0)
        self.assertAlmostEqual(a["per100"], a["inflow"] / a["play_mean"] * 100)


if __name__ == "__main__":
    unittest.main()


class PayoutApi(unittest.TestCase):
    """맵 → 지급 정책 비교: 예제 만들기 → 후보 편집(첫 성공 분리) → 빠른 비교 → 판정 → 결정 → 다시 열기."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from growthsim.web.app import App
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=2)
        cls.app.runner.start()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def wait(self, rid):
        import time
        for _ in range(1200):
            st = self.app.store.status(rid)
            if st["status"] in ("done", "failed"):
                return st
            time.sleep(0.5)
        raise AssertionError("실행이 끝나지 않았습니다")

    def test_flow(self):
        from growthsim.growth_batch import pack_sha256
        app = self.app
        e = app.payout_example("campaign_seal")
        self.assertEqual(e["base"]["key"], "A")
        self.assertEqual(e["base"]["patch"], {})                                 # 기준안 = 명세 기준 후보(A) 그대로
        self.assertEqual([c["key"] for c in e["cands"]], ["B", "C"])
        rows = {r["content"]: r for r in e["table"]["rows"]}
        self.assertEqual(rows["f_training"]["cumulative"]["C"]["cumulative"], [5, 6, 7])
        # 후보 하나를 기준안 복제 + 첫 성공 분리로 다시 만들면 예제 C와 같은 누적
        op = app.payout_op({"study": "campaign_seal", "pack": e["base"]["pack"], "currency": SEAL, "op": "split",
                            "content": "f_training", "repeat": 1, "first": 4})
        e = app.payout_save({"id": e["id"], "study": "campaign_seal", "currency": SEAL,
                             "cands": [{"key": "C", "label": "C 첫 참여 보상형", "pack": op["pack"]}]})
        self.assertEqual({r["content"]: r for r in e["table"]["rows"]}["f_training"]["cumulative"]["C"]["cumulative"], [5, 6, 7])
        st = app.payout_run(e["id"], {"kind": "quick", "runs": 10, "seeds": [7], "cohorts": ["novice_25"]})
        st = self.wait(st["id"])
        self.assertEqual(st["status"], "done", st.get("error"))
        rid = f"run:{st['id']}"
        doc, _ = app.doc(rid)
        # 맵·정식 실험과 같은 후보 팩: 실행 스냅숏 해시 = 편집한 후보 팩 해시
        cpack = app.payout_get(e["id"])["cands"][0]["pack"]
        self.assertEqual(doc["pack_sha256"]["C"], pack_sha256(app.studies.load_candidate("campaign_seal", e["cands"][0]["patch"])))
        self.assertEqual(cpack["reward_rules"], doc["metadata"]["packs"]["C"]["snapshot"]["reward_rules"])
        self.assertIn("@reference", doc["keys"])
        r = app.payout_result(rid, SEAL, e["id"])
        self.assertFalse(r["stale"])
        self.assertIn(r["verdicts"]["C"]["verdict"], ("fail", "hold"))          # 세 코호트 미실행 → 최소 보류
        self.assertEqual(r["acceptance_version"], {"id": "seal_source_n1", "version": "1"})
        d = app.payout_decide(e["id"], {"rid": rid, "cand": "C", "decision": "more", "reason": "표본 확대"})
        for k in ("snapshot_sha256", "seeds", "engine", "acceptance", "weakest", "verdict", "rid"):
            self.assertIn(k, d)
        self.assertEqual(d["seeds"], [7])
        self.assertEqual(d["snapshot_sha256"], doc["pack_sha256"]["C"])
        # 입력을 바꾸면 이전 실행은 「수정 전」
        op2 = app.payout_op({"study": "campaign_seal", "pack": cpack, "currency": SEAL, "op": "split",
                             "content": "f_training", "repeat": 1, "first": 5})
        e2 = app.payout_save({"id": e["id"], "study": "campaign_seal", "currency": SEAL,
                              "cands": [{"key": "C", "label": "C2", "pack": op2["pack"]}]})
        self.assertTrue(e2["runs"][0]["stale"])
        self.assertTrue(app.payout_result(rid, SEAL, e["id"])["stale"])
        # 다시 열기: 결정 기록과 그 실행 결과(저장 당시 팩)
        again = app.payout_get(e["id"])
        self.assertEqual(again["decisions"][0]["rid"], rid)
        self.assertEqual(app.run_pack(rid, "C")["pack"]["reward_rules"], cpack["reward_rules"])

    def test_move_op_and_validation(self):
        e = self.app.payout_example("campaign_seal")
        r = self.app.payout_op({"study": "campaign_seal", "pack": e["base"]["pack"], "currency": SEAL, "op": "move",
                                "rule": "R/f_training/seal", "to": "f_return", "amount": 3})
        self.assertEqual(po.cumulative(r["pack"], SEAL, "f_return")["cumulative"], [3, 6, 9])
        from growthsim.web.app import ApiError
        with self.assertRaises(ApiError):
            self.app.payout_op({"study": "campaign_seal", "pack": e["base"]["pack"], "currency": SEAL, "op": "move",
                                "rule": "R/nope", "to": "f_return"})
        with self.assertRaises(ApiError):
            self.app.payout_decide(e["id"], {"rid": "run:000000000000", "cand": "B", "decision": "adopt", "reason": ""})

    def test_other_currency(self):
        e = self.app.payout_save({"study": "campaign", "currency": "ore", "base": {"key": "A", "pack": self.app.studies.get("campaign")["baseline_pack"]},
                                  "cands": []})
        self.assertTrue(any(r["content"] == "f_ore" for r in e["table"]["rows"]))
        op = self.app.payout_op({"study": "campaign", "pack": e["base"]["pack"], "currency": "ore", "op": "split",
                                 "content": "f_ore", "repeat": 3, "first": 2})
        self.assertEqual(po.cumulative(op["pack"], "ore", "f_ore")["cumulative"], [5, 8, 11])
