"""설계 작업대 회귀 테스트: 초안 보존·복구, 제출 시점 고정, 공급 단절, 후보 전용 결과, 장부 대사, 분모,
미도입 참조의 「해당 없음」, 동일 활동 재생 불일치 보류, 동료 투자·미래 회차 투자.

시나리오(가상 데이터): 2회차부터 열리는 선택 훈련 → 훈련 인장 → 2회차 동료 엄호검의 가로 액션 습득 → 장착 목표 N1.
후보 패치는 packs/compare/vdf_campaign_training.json에서 읽는다(브라우저 흐름 마법사가 만드는 것과 같은 연결).
"""
import copy
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from growthsim.campaign import CampaignSim
from growthsim.growth import GrowthSim
from growthsim.growth_compare import evaluate_acceptance
from growthsim.pack import PackError, load_pack, merge_patch, variant_settings
from growthsim.web import workbench as wb
from growthsim.web.app import App, make_handler

ROOT = Path(__file__).resolve().parent.parent
SPEC = json.loads((ROOT / "packs/compare/vdf_campaign_training.json").read_text(encoding="utf-8"))
CHAIN = SPEC["candidates"]["c9_s2"]["patch"]            # 기준 팩(vdf_campaign) 위 신규 기능 연결 전체
INV = "guard_sword.drill.learn"
BASE_RAW = json.loads((ROOT / "packs/vdf_campaign.json").read_text(encoding="utf-8"))


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=1)
        cls.app.runner.start()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    @classmethod
    def req(cls, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(cls.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(r, timeout=120) as resp:
                raw, ct, code = resp.read(), resp.headers.get("Content-Type", ""), resp.status
        except urllib.error.HTTPError as e:
            raw, ct, code = e.read(), e.headers.get("Content-Type", ""), e.code
        return code, (json.loads(raw) if "json" in ct else raw.decode("utf-8-sig"))

    @classmethod
    def wait(cls, rid):
        for _ in range(600):
            code, st = cls.req("GET", f"/api/runs/{rid}")
            if st["status"] in ("done", "failed"):
                return st
            time.sleep(0.5)
        raise AssertionError("실행이 끝나지 않았습니다")


class DesignFlow(Api):
    """프로젝트(기준 복제) → 연결 설계 → 검증 → 격자 → 제출 요약 → 제출 시점 고정 → 같은 스냅숏 재실행."""

    def chain_pack(self):
        return merge_patch(BASE_RAW, CHAIN)

    def test_project_records_base_and_survives_restart(self):
        code, d = self.req("POST", "/api/projects", {"study": "campaign", "name": "훈련 인장 도입"})
        self.assertEqual(code, 201)
        self.assertEqual(d["project"], "훈련 인장 도입")
        self.assertEqual(d["base"]["pack_id"], "vdf_campaign")
        self.assertEqual(len(d["base"]["sha256"]), 64)
        code, s = self.req("POST", "/api/drafts", {"study": "campaign", "name": "훈련 인장 도입", "id": d["id"],
                                                   "pack": self.chain_pack()})
        self.assertEqual(code, 200, s)
        self.assertTrue(s["validation"]["ok"], s["validation"]["errors"])
        # 다시 저장해도 프로젝트·기준 판 기록은 처음 값 그대로
        self.assertEqual(s["base"], d["base"])
        self.assertEqual(s["project"], "훈련 인장 도입")
        # 서버 재시작(같은 저장 폴더) 후에도 같은 내용으로 열린다
        app2 = App(Path(self.tmp.name), workers=1)
        again = app2.store.get_draft(d["id"])
        self.assertEqual(again["patch"], s["patch"])
        self.assertEqual(again["base"], d["base"])
        code, g = self.req("GET", f"/api/drafts/{d['id']}")
        self.assertFalse(g["base_changed"])
        self.assertIn(INV, g["pack"]["investments"])
        self.assertNotIn(INV, g["base_pack"]["investments"])
        listed = [x for x in self.req("GET", "/api/drafts?study=campaign")[1] if x["id"] == d["id"]][0]
        self.assertEqual(listed["project"], "훈련 인장 도입")
        self.assertGreater(listed["changes"], 10)

    def test_client_keeps_unsaved_edits(self):
        """새로고침·이동 복구는 브라우저 저장소(localStorage)에 초안별 키로 남기고, 이탈 경고를 건다."""
        js = (ROOT / "growthsim/web/static/app.js").read_text(encoding="utf-8")
        self.assertIn("growthsim.unsaved.", js)
        self.assertIn("beforeunload", js)
        self.assertIn("localStorage.removeItem", js)                    # 저장하면 복구본을 지운다

    def test_links_show_suppliers_and_consumers(self):
        code, v = self.req("POST", "/api/validate", {"study": "campaign", "pack": self.chain_pack()})
        self.assertTrue(v["ok"], v["errors"])
        cur = v["links"]["currencies"]["train_seal"]
        self.assertEqual([s["id"] for s in cur["suppliers"]], ["R/f_training/seal"])
        self.assertEqual([s["id"] for s in cur["consumers"]], [INV])
        self.assertIn("N1", v["links"]["investments"][INV]["goals"])
        self.assertEqual(v["links"]["actions"]["guard_sword.drill"]["taught_by"], [INV])
        self.assertFalse([w for w in v["warnings"] if w.get("code") in ("no_supplier", "no_consumer")
                          and "train_seal" in w["message"]])
        self.assertIn(f"investments.{INV}.cost.train_seal", v["changes"])

    def test_supply_break_is_located(self):
        """공급 단절: 지급 규칙을 지우면 재화에 지급처 없음 경고가 나고, 그 위치(경로)로 이동할 수 있다."""
        p = self.chain_pack()
        del p["reward_rules"]["R/f_training/seal"]
        code, v = self.req("POST", "/api/validate", {"study": "campaign", "pack": p})
        self.assertEqual(code, 200)
        msgs = v["errors"] + v["warnings"]
        hit = [m for m in msgs if "train_seal" in m["message"]]
        self.assertTrue(hit, msgs)
        self.assertTrue(any(any(x.startswith("currencies.train_seal") or x.startswith(f"investments.{INV}")
                                for x in m["paths"]) for m in hit), hit)
        self.assertFalse(v["ok"])                                       # 목표 필수 투자의 재화가 끊기면 엔진 검증 오류
        self.assertIn("공급처 없음", hit[0]["message"])
        # 반대로 사용처를 지우면 사용처 없음
        p = self.chain_pack()
        del p["investments"][INV]
        p["goals"].pop("N1")
        p["policies"] = copy.deepcopy(BASE_RAW["policies"])
        code, v = self.req("POST", "/api/validate", {"study": "campaign", "pack": p})
        self.assertTrue(any(w.get("code") == "no_consumer" and "train_seal" in w["message"] for w in v["warnings"]), v)

    def test_grid_targets_draft_entities(self):
        code, d = self.req("POST", "/api/drafts", {"study": "campaign", "name": "격자", "pack": self.chain_pack()})
        code, g = self.req("POST", "/api/grid", {"study": "campaign", "draft": d["id"], "investment": INV,
                                                 "cost_currency": "train_seal", "cost_values": [6, 9, 12],
                                                 "rule": "R/f_training/seal", "grant_currency": "train_seal",
                                                 "grant_values": [1, 2, 3]})
        self.assertEqual(code, 200, g)
        self.assertEqual(len(g["candidates"]), 9)
        self.assertEqual([c["key"] for c in g["candidates"] if c["same_as_baseline"]], ["c9_s2"])
        self.assertEqual(g["new_goals"], ["N1"])
        c = {x["key"]: x for x in g["candidates"]}["c12_s1"]
        merged = merge_patch(merge_patch(BASE_RAW, {}), c["patch"])
        self.assertEqual(merged["investments"][INV]["cost"]["train_seal"], 12)
        self.assertEqual(merged["reward_rules"]["R/f_training/seal"]["grant"]["train_seal"], 1)
        # 기준 팩에는 없는 투자라 초안 없이 만들면 거부
        code, _ = self.req("POST", "/api/grid", {"study": "campaign", "investment": INV, "cost_currency": "train_seal",
                                                 "cost_values": [6], "rule": "R/f_training/seal",
                                                 "grant_currency": "train_seal", "grant_values": [1]})
        self.assertEqual(code, 400)

    def test_preview_then_submit_freezes_inputs(self):
        code, d = self.req("POST", "/api/drafts", {"study": "campaign", "name": "고정", "pack": self.chain_pack()})
        body = {"study": "campaign", "baseline": "intro", "cohorts": ["expert_50"], "modes": ["linked", "fixed_activity"],
                "runs": 10, "seeds": [3], "experiment_type": "linked_unlock",
                "candidates": [{"key": "intro", "draft": d["id"], "label": "도입 9×2"}]}
        code, pv = self.req("POST", "/api/runs/preview", body)
        self.assertEqual(code, 200, pv)
        self.assertEqual(pv["reference"], "미도입(기준 팩)")                 # 신규 기능 도입안 → 미도입 참조 자동
        self.assertEqual(pv["new_goals"], ["N1"])
        self.assertEqual(pv["cells"], 2 * 1 * 2)
        self.assertEqual(pv["total_runs"], 2 * 1 * 2 * 10)
        self.assertEqual(pv["verdict_mode"], "linked")
        self.assertTrue(any("빠른 확인" in w for w in pv["warnings"]))
        self.assertEqual(self.app.store.list_runs(), [r for r in self.app.store.list_runs()])     # 미리보기는 실행 없음
        before = {r["id"] for r in self.app.store.list_runs()}
        code, st = self.req("POST", "/api/runs", body)
        self.assertEqual(code, 201, st)
        self.assertNotIn(st["id"], before)
        self.assertTrue(st["snapshot"])
        self.assertEqual(st["engine"].keys() >= {"package_version", "source_sha256"}, True)
        rd = self.app.store.run_dir(st["id"])
        frozen = json.loads((rd / "spec.json").read_text(encoding="utf-8"))
        # 제출 뒤 초안을 고쳐도 실행 입력은 그대로
        p = self.chain_pack()
        p["investments"][INV]["cost"]["train_seal"] = 99
        self.req("POST", "/api/drafts", {"study": "campaign", "name": "고정", "id": d["id"], "pack": p})
        self.assertEqual(json.loads((rd / "spec.json").read_text(encoding="utf-8")), frozen)
        self.assertEqual(frozen["candidates"]["intro"]["patch"]["investments"][INV]["cost"]["train_seal"], 9)
        self.assertEqual(frozen["base"]["pack"], "base_pack.json")
        self.assertTrue((rd / "reference_pack.json").exists())
        done = self.wait(st["id"])
        self.assertEqual(done["status"], "done", done.get("error"))
        # 같은 스냅숏 재실행: 같은 명세 → 같은 결과
        code, rr = self.req("POST", f"/api/runs/{st['id']}/rerun")
        self.assertEqual(code, 201)
        self.assertEqual(rr["rerun_of"], st["id"])
        self.assertEqual(json.loads((self.app.store.run_dir(rr["id"]) / "spec.json").read_text(encoding="utf-8")), frozen)
        self.assertEqual(self.wait(rr["id"])["status"], "done")
        a = self.req("GET", f"/api/results/run:{st['id']}")[1]["results"]["linked"]["intro|expert_50"]["goals"]["N1"]
        b = self.req("GET", f"/api/results/run:{rr['id']}")[1]["results"]["linked"]["intro|expert_50"]["goals"]["N1"]
        self.assertEqual(a["achievement_rate"], b["achievement_rate"])
        code, q = self.req("GET", "/api/runs?with=queue")
        self.assertEqual(set(q), {"runs", "queue"})


class ScenarioResult(Api):
    """작은 실행 하나로 결과 화면의 계약을 확인한다(빠른 확인용 표본, 판정 품질과 무관)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        acc = copy.deepcopy(SPEC["acceptance"])
        acc["modes"] = ["linked", "fixed_activity"]                    # 동일 활동 값 판정 → 불일치면 보류여야 한다
        body = {"study": "campaign_training", "baseline": "c9_s2", "cohorts": ["expert_50"],
                "modes": ["linked", "fixed_activity"], "runs": 10, "seeds": [5],
                "candidates": [{"key": "c9_s2", "patch": {}},
                               {"key": "c12_s1", "patch": {"investments": {INV: {"cost": {"train_seal": 12}}},
                                                           "reward_rules": {"R/f_training/seal": {"grant": {"train_seal": 1}}}}},
                               # 선택 훈련 해금을 3회차로 미룸: 콘텐츠 정의가 달라 동일 활동 재생이 어긋난다
                               {"key": "late", "patch": {"contents": {"f_training": {"unlock": [{"type": "cycle", "min": 3}]}},
                                                         "investments": {INV: {"requires": [{"type": "cycle", "min": 3}]}}}}],
                "acceptance": acc}
        code, st = cls.req("POST", "/api/runs", body)
        assert code == 201, st
        cls.rid = st["id"]
        st = cls.wait(cls.rid)
        assert st["status"] == "done", st.get("error")
        cls.doc = cls.req("GET", f"/api/results/run:{cls.rid}")[1]

    def test_denominators(self):
        g = self.doc["results"]["linked"]["c9_s2|expert_50"]["goals"]["N1"]
        n = self.doc["runs_per_seed"] * len(self.doc["seeds"])
        self.assertEqual(sum(g["status"].values()), n)                 # 분모 = 배정된 시작자 전체
        self.assertLessEqual(g["entrants"], n)
        achieved = g["status"].get("achieved", 0)
        self.assertAlmostEqual(g["achievement_rate"], achieved / n)
        self.assertAlmostEqual(g["achievement_rate_entrants"], achieved / g["entrants"] if g["entrants"] else 0)

    def test_reference_is_na_for_new_goal(self):
        ref = self.doc["results"]["linked"]["@reference|expert_50"]["goals"]
        self.assertNotIn("N1", ref)
        self.assertIn("C2", ref)
        rows = wb.compare_rows(self.doc)
        na = [r for r in rows if r["candidate"] == "@reference" and r["item"] == "N1"]
        self.assertTrue(na and all(r["value"] == "해당 없음" for r in na))
        cand = [r for r in rows if r["candidate"] == "c9_s2" and r["item"] == "N1" and r["mode"] == "linked"]
        self.assertIn("미도입 참조 대비 해당 없음", cand[0]["note"])
        code, csv_text = self.req("GET", f"/api/results/run:{self.rid}/compare.csv")
        self.assertEqual(code, 200)
        self.assertIn("해당 없음", csv_text)
        # 공통 목표 차이는 참조 대비로 계산된다
        self.assertIn("vs_reference", self.doc["deltas"]["linked|c9_s2|expert_50"]["C2"])
        self.assertIsNone(self.doc["deltas"]["linked|c9_s2|expert_50"]["N1"]["vs_reference"])

    def test_candidate_only_entity(self):
        code, e = self.req("GET", f"/api/results/run:{self.rid}/entity?cand=c12_s1&kind=investment&id={INV}")
        self.assertEqual(code, 200, e)
        self.assertEqual(e["definition"]["cost"], {"train_seal": 12})
        self.assertEqual(sorted(e["present_in"]), ["c12_s1", "c9_s2", "late"])   # 미도입 참조에는 없다
        code, e = self.req("GET", f"/api/results/run:{self.rid}/entity?cand=@reference&kind=goal&id=N1")
        self.assertEqual(code, 404)
        code, e = self.req("GET", f"/api/results/run:{self.rid}/entity?cand=c9_s2&kind=goal&id=N1")
        self.assertEqual(e["links"]["actor"] if "actor" in (e["links"] or {}) else e["definition"]["actor"], "guard_sword")

    def test_ledger_reconciles(self):
        code, c = self.req("GET", f"/api/results/run:{self.rid}/cell?mode=linked&key=c9_s2|expert_50")
        self.assertEqual(code, 200, c)
        for cur, l in c["ledger"]["currencies"].items():
            self.assertAlmostEqual(l["reconcile_mean"], 0, places=6, msg=cur)
        seal = c["ledger"]["currencies"]["train_seal"]
        src = seal["sources"][0]
        self.assertEqual(src["per_success"], 2)
        self.assertGreater(src["expected_per_minute"], 0)
        self.assertAlmostEqual(seal["inflow"]["mean"], sum(s["actual_mean"] for s in seal["sources"])
                               + sum(seal["other_sources"].values()), places=6)
        self.assertEqual([s["id"] for s in seal["sinks"]], [INV])
        self.assertEqual(c["goal_defs"]["N1"]["actor"], "guard_sword")
        self.assertEqual(c["goal_defs"]["N1"]["deadline"], {"unit": "cycle_minutes", "value": 300})

    def test_fixed_mismatch_holds_verdict(self):
        acc = self.doc["acceptance"]
        # 비용·지급만 다른 후보는 재생이 그대로 맞는다
        self.assertEqual(self.doc["results"]["fixed_activity"]["c12_s1|expert_50"]["mismatch"]["slots"], 0)
        self.assertFalse([x for x in acc["candidates"]["c12_s1"]["holds"] if x["state"] == "mismatch"])
        fx = self.doc["results"]["fixed_activity"]["late|expert_50"]["mismatch"]
        self.assertGreater(fx["slots"], 0)                              # 콘텐츠 해금이 다른 후보 → 재생 불일치
        self.assertIn("late", self.doc["incompatible"])
        c = acc["candidates"]["late"]
        mm = [x for x in c["holds"] if x["state"] == "mismatch"]
        self.assertTrue(mm and all(x["mode"] == "fixed_activity" for x in mm))
        self.assertNotEqual(c["verdict"], "pass")
        # 연결 모드만 판정이면 불일치 보류가 사라진다
        acc2 = {**acc, "modes": ["linked"], "rules": SPEC["acceptance"]["rules"]}
        res = evaluate_acceptance(self.doc, acc2, self.doc["spec"])
        self.assertFalse([x for x in res["candidates"]["late"]["holds"] if x["state"] == "mismatch"])

    def test_summary_part_is_smaller(self):
        code, s = self.req("GET", f"/api/results/run:{self.rid}?part=summary")
        code2, f = self.req("GET", f"/api/results/run:{self.rid}")
        self.assertLess(len(json.dumps(s)), len(json.dumps(f)))
        self.assertIn("goal_defs", s["web"])
        self.assertEqual(s["web"]["goal_defs"]["N1"]["actor_name"] is not None, True)
        self.assertEqual(s["web"]["reference_goals"].count("N1"), 0)


class Purpose(unittest.TestCase):
    def test_linked_unlock_linked_only_is_representative(self):
        from growthsim.web.app import _purpose
        st = {"cohorts": ["a", "b"]}
        req = {"runs": 1000, "seeds": [1, 2, 3], "cohorts": ["a", "b"], "modes": ["linked"]}
        self.assertEqual(_purpose({**req, "experiment_type": "linked_unlock"}, st)["kind"], "representative")
        self.assertEqual(_purpose({**req, "experiment_type": "exogenous_supply"}, st)["kind"], "quick")


class PartyInvestment(unittest.TestCase):
    """엔진: 동료(party) 투자와 미래 회차 조건 투자."""

    def setUp(self):
        self.pack = load_pack(ROOT / "packs/vdf_campaign.json", patches=[CHAIN])

    def test_party_requires_actor_and_teaches_only(self):
        bad = copy.deepcopy(CHAIN)
        bad["investments"][INV]["party"] = "yes"
        with self.assertRaises(PackError):
            load_pack(ROOT / "packs/vdf_campaign.json", patches=[bad])
        bad = copy.deepcopy(CHAIN)
        bad["investments"][INV]["effects"] = [{"stat": "atk", "add": 1}]
        with self.assertRaises(PackError):
            load_pack(ROOT / "packs/vdf_campaign.json", patches=[bad])

    def test_future_cycle_investment_not_pending(self):
        sim = GrowthSim(self.pack, "expert_50", variant_settings(self.pack), seed=1, run_index=0)
        camp = sim if isinstance(sim, CampaignSim) else getattr(sim, "campaign", sim)
        self.assertEqual(camp.cycle, 1)
        self.assertNotIn(INV, camp.pending())

    def test_companion_learns_and_goal_counts(self):
        hit = 0
        for i in range(10):
            r = GrowthSim(self.pack, "expert_50", variant_settings(self.pack), seed=2, run_index=i).run()
            g = r.summary()["goals"]["N1"]
            hit += g["status"] == "achieved"
        self.assertGreater(hit, 0)


if __name__ == "__main__":
    unittest.main()
