"""재화·성장 그래프 편집기(첫 화면) 회귀 테스트.

- 인수 사례: 광석 0에서 광맥 정찰 2회 성공 → T1 제작(광석 7). 지급 4 → 0·4·8·1, 지급 5 → 0·5·10·3, 비용 8 → 마지막 0.
- 맵 = 실제 팩: 광석의 공급처·소비처·조건 연결, 지급량 수정이 다른 보상을 보존, 삭제 영향·연쇄 정리.
- 시계열: 엔진 거래 기록과 대사, 위치(layout)만 바뀌면 같은 시드 결과 동일, 빠른 비교 API·구형 결과 「재실행 필요」.
- 새 활동·새 투자를 광석에 연결하고 Hanner 비용을 붙이면 실제 실행에서 지급·지출이 생긴다.
- 지급선 이동 → 삭제 → 되돌림 → 저장 → 다시 열기, 과거 실행은 저장 당시 팩(스냅숏)으로 열린다.
수치는 모두 가상 데이터다.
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

from growthsim import timeseries as ts
from growthsim.growth import GrowthSim
from growthsim.pack import load_pack, merge_patch, variant_settings
from growthsim.web import graph as gr
from growthsim.web.app import App, make_handler

ROOT = Path(__file__).resolve().parent.parent
CAMP = ROOT / "packs" / "vdf_campaign.json"
RAW = json.loads(CAMP.read_text(encoding="utf-8"))


def ore_case(patch):
    """다른 제작 조건(설계도·Hanner)은 채운 상태에서 광석 0 → 정찰 성공 2회 → T1 제작. 광석 잔고 경로."""
    pack = load_pack(CAMP, patches=[patch] if patch else ())
    s = GrowthSim(pack, "novice_50", variant_settings(pack), seed=1)
    assert s.bal["ore"] == 0
    s.items["bp_t1"] = 0
    s.bal["hanner"] += 20
    for t in (10, 20):
        s.play = t
        s.content_stats["f_ore"]["successes"] += 1
        s._reward("f_ore")
    s.play = 30
    ok = s.invest("t1_craft")
    return ok, s, [0] + [b for *_, b in ts.balance_path(s, "ore")]


class AcceptanceBalances(unittest.TestCase):
    def test_grant4(self):
        ok, _s, path = ore_case({})
        self.assertTrue(ok)
        self.assertEqual(path, [0, 4, 8, 1])

    def test_grant5_keeps_other_rewards(self):
        ok, s, path = ore_case({"reward_rules": {"R/f_ore/repeat": {"grant": {"ore": 5}}}})
        self.assertTrue(ok)
        self.assertEqual(path, [0, 5, 10, 3])
        # 광석만 바꿨으니 같은 규칙의 XP·Hanner·크레딧은 그대로 지급
        got = {c: q for _t, _s2, src, c, q in s.ledger_in if src == "R/f_ore/repeat"}
        base = RAW["reward_rules"]["R/f_ore/repeat"]["grant"]
        self.assertEqual(got, {**base, "ore": 5})

    def test_cost8(self):
        ok, _s, path = ore_case({"investments": {"t1_craft": {"cost": {"ore": 8}}}})
        self.assertTrue(ok)
        self.assertEqual(path, [0, 4, 8, 0])


class GraphModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = gr.build(RAW)
        cls.E = cls.g["edges"]

    def ins(self, nid, kind):
        return sorted(e["from"] for e in self.E if e["to"] == nid and e["kind"] == kind)

    def test_ore_suppliers_consumers(self):
        sup = set(self.ins("currency:ore", "grant"))
        for a in ("activity:f_explore", "activity:f_ore", "activity:b_region", "activity:f_return"):
            self.assertIn(a, sup)
        cons = sorted(e["to"] for e in self.E if e["from"] == "currency:ore" and e["kind"] == "cost")
        self.assertEqual(cons, ["investment:statgear_1", "investment:t1_craft", "investment:t2_craft"])
        f_ret = next(n for n in self.g["nodes"] if n["id"] == "activity:f_return")
        self.assertTrue(any("2회차" in c for c in f_ret["conds"]))
        t1 = {e["from"]: e for e in self.E if e["to"] == "investment:t1_craft"}
        self.assertEqual(t1["currency:ore"]["amount"], 7)
        self.assertEqual(t1["currency:hanner"]["amount"], 5)
        self.assertFalse(t1["item:bp_t1"]["solid"])               # 설계도 요건은 점선
        self.assertTrue(t1["currency:ore"]["solid"])              # 비용은 실선

    def test_every_rule_grant_is_an_edge(self):
        want = {(r["content"], c) for r in RAW["reward_rules"].values() if r.get("grant") for c in r["grant"]}
        have = {(e["from"].split(":", 1)[1], e["to"].split(":", 1)[1]) for e in self.E
                if e["kind"] == "grant" and e["from"].startswith("activity:")}
        self.assertTrue(want <= have, want - have)

    def test_changed_status_only_on_edited_edge(self):
        p = merge_patch(RAW, {"reward_rules": {"R/f_ore/repeat": {"grant": {"ore": 5}}}})
        g = gr.build(p, RAW)
        ch = [e for e in g["edges"] if e.get("status")]
        self.assertEqual(len(ch), 1)
        self.assertEqual((ch[0]["from"], ch[0]["to"], ch[0]["amount"]), ("activity:f_ore", "currency:ore", 5))

    def test_delete_impact_and_cascade(self):
        p, impact = gr.delete(RAW, "currency", "ore")
        self.assertNotIn("ore", p["currencies"])
        self.assertNotIn("ore", p["investments"]["t1_craft"]["cost"])
        self.assertNotIn("ore", p["reward_rules"]["R/f_ore/repeat"]["grant"])
        self.assertEqual(p["reward_rules"]["R/f_ore/repeat"]["grant"]["hanner"], 2)
        self.assertTrue(any("t1_craft" in i["id"] for i in impact))
        p2, imp2 = gr.delete(RAW, "investment", "t1_craft")
        self.assertNotIn("t1_craft", p2["investments"])
        for lst in p2["policies"]["investment_priority"].values():
            self.assertNotIn("t1_craft", lst)
        self.assertTrue(any(i.get("blocking") for i in imp2))     # 목표가 요구하던 투자 → 목표 정의 변경


class Timeseries(unittest.TestCase):
    def test_reconciles_with_ledger(self):
        pack = load_pack(CAMP)
        sim = GrowthSim(pack, "novice_25", variant_settings(pack), seed=3).run()
        acc = ts.new_acc(2000)
        ts.add_run(acc, sim)
        out = ts.finalize(acc)
        ore = out["abs"]["ore"]
        got_in = sum(q for *_x, c, q in sim.ledger_in if c == "ore")
        got_out = sum(q for *_x, c, q in sim.ledger_out if c == "ore")
        self.assertAlmostEqual(sum(ore["src_total"].values()), got_in, places=6)
        self.assertAlmostEqual(sum(ore["snk_total"].values()), got_out, places=6)
        path = ts.balance_path(sim, "ore")
        self.assertEqual(path[-1][3], sim.bal["ore"])


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=2)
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
            with urllib.request.urlopen(r, timeout=300) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    @classmethod
    def wait(cls, rid):
        for _ in range(1200):
            _c, st = cls.req("GET", f"/api/runs/{rid}")
            if st["status"] in ("done", "failed"):
                return st
            time.sleep(0.5)
        raise AssertionError("실행이 끝나지 않았습니다")

    def quick(self, pack, **kw):
        code, st = self.req("POST", "/api/quick", {"study": "campaign", "pack": pack, "runs": 12, "seeds": [1],
                                                   "cohorts": ["novice_25"], **kw})
        self.assertEqual(code, 201, st)
        st = self.wait(st["id"])
        self.assertEqual(st["status"], "done", st.get("error"))
        return st

    def series(self, rid, mode="linked"):
        code, s = self.req("GET", f"/api/results/run:{rid}/series?mode={mode}&cohort=novice_25")
        self.assertEqual(code, 200, s)
        return s


class QuickCompare(Api):
    def test_supply_edit_uses_fixed_replay_and_series(self):
        cand = merge_patch(RAW, {"reward_rules": {"R/f_ore/repeat": {"grant": {"ore": 5}}}})
        code, g = self.req("POST", "/api/graph", {"study": "campaign", "pack": cand})
        self.assertEqual(code, 200)
        self.assertEqual(g["experiment"]["type"], "exogenous_supply")
        st = self.quick(cand)
        self.assertEqual(st["modes"], ["fixed_activity", "linked"])
        s = self.series(st["id"], "fixed_activity")
        self.assertFalse(s["needs_rerun"])
        b, c = s["series"]["base"]["abs"]["ore"], s["series"]["cand"]["abs"]["ore"]
        # 동일 활동 재생: 정찰 성공 횟수가 같으니 광석 유입은 정확히 5/4배
        self.assertAlmostEqual(c["src_total"]["R/f_ore/repeat"], b["src_total"]["R/f_ore/repeat"] * 5 / 4, places=3)
        self.assertEqual(s["series"]["base"]["abs"]["hanner"]["src_total"].get("R/f_ore/repeat"),
                         s["series"]["cand"]["abs"]["hanner"]["src_total"].get("R/f_ore/repeat"))
        self.assertIn("C2", s["goals"]["cand"])
        code, snap = self.req("GET", f"/api/results/run:{st['id']}/pack?cand=cand")
        self.assertEqual(snap["pack"]["reward_rules"]["R/f_ore/repeat"]["grant"]["ore"], 5)

    def test_new_activity_and_investment_on_ore(self):
        p = copy.deepcopy(RAW)
        p["contents"]["f_new_1"] = {**copy.deepcopy(p["contents"]["f_ore"]), "name": "새 활동"}
        for pr in p["profiles"].values():
            pr["success"]["f_new_1"] = 0.8
        p["reward_rules"]["R/f_new_1/repeat"] = {"content": "f_new_1", "when": "success", "grant": {"ore": 3}}
        p["investments"]["inv_new_1"] = {"name": "새 성장", "scope": "character", "requires": [],
                                         "cost": {"ore": 4, "hanner": 1}, "effects": []}
        for lst in p["policies"]["investment_priority"].values():
            lst.append("inv_new_1")
        code, g = self.req("POST", "/api/graph", {"study": "campaign", "pack": p})
        self.assertTrue(g["validation"]["ok"], g["validation"]["errors"])
        self.assertEqual(g["experiment"]["type"], "linked_unlock")
        st = self.quick(p)
        self.assertEqual(st["modes"], ["linked"])
        s = self.series(st["id"])
        ore, han = s["series"]["cand"]["abs"]["ore"], s["series"]["cand"]["abs"]["hanner"]
        self.assertGreater(ore["src_total"].get("R/f_new_1/repeat", 0), 0)
        self.assertGreater(ore["snk_total"].get("inv_new_1", 0), 0)
        self.assertGreater(han["snk_total"].get("inv_new_1", 0), 0)
        self.assertNotIn("R/f_new_1/repeat", s["series"]["base"]["abs"]["ore"]["src_total"])

    def test_layout_only_same_result(self):
        # 노드 위치는 초안(팩 밖)에만 저장 → 팩·해시·결과가 그대로
        code, d = self.req("POST", "/api/drafts", {"study": "campaign", "name": "위치만", "pack": RAW,
                                                   "layout": {"activity:f_ore": [10, 20]}})
        self.assertEqual(code, 200)
        code, d2 = self.req("POST", "/api/drafts", {"study": "campaign", "name": "위치만", "id": d["id"], "pack": RAW,
                                                    "layout": {"activity:f_ore": [300, 400]}})
        self.assertEqual(d2["patch"], {})
        code, got = self.req("GET", f"/api/drafts/{d['id']}")
        self.assertEqual(got["layout"], {"activity:f_ore": [300, 400]})
        pack = load_pack(CAMP)
        a = GrowthSim(pack, "novice_25", variant_settings(pack), seed=5).run().summary()
        b = GrowthSim(load_pack(CAMP, patches=[got["patch"]]), "novice_25", variant_settings(pack), seed=5).run().summary()
        self.assertEqual(a, b)

    def test_old_result_needs_rerun(self):
        st = self.quick(RAW)
        doc = self.app.store.run_dir(st["id"]) / "result.json"
        d = json.loads(doc.read_text(encoding="utf-8"))
        for cells in d["results"].values():
            for agg in cells.values():
                agg.pop("timeseries", None)
        doc.write_text(json.dumps(d), encoding="utf-8")
        s = self.series(st["id"])
        self.assertTrue(s["needs_rerun"])

    def test_remove_only_supplier_needs_allow(self):
        p = copy.deepcopy(RAW)
        code, r = self.req("POST", "/api/graph/delete", {"study": "campaign", "pack": p, "kind": "currency", "key": "ore"})
        self.assertEqual(code, 200)
        # 서리핵: 공급처를 모두 끊는 공급 부족 실험
        q = copy.deepcopy(RAW)
        n = 0
        for coll in ("reward_rules", "claims"):
            for x in q.get(coll, {}).values():
                if "frostcore" in (x.get("grant") or {}):
                    del x["grant"]["frostcore"]
                    n += 1
        self.assertGreater(n, 0)
        code, g = self.req("POST", "/api/graph", {"study": "campaign", "pack": q})
        self.assertFalse(g["validation"]["ok"])
        self.assertFalse([e for e in g["graph"]["edges"] if e["to"] == "currency:frostcore" and e["kind"] == "grant"])
        code, g = self.req("POST", "/api/graph", {"study": "campaign", "pack": q, "allow_unsupplied": ["frostcore"]})
        self.assertTrue(g["validation"]["ok"], g["validation"]["errors"])

    def test_move_delete_undo_save_reopen(self):
        p = copy.deepcopy(RAW)
        p["contents"]["f_new_1"] = {**copy.deepcopy(p["contents"]["f_ore"]), "name": "새 활동"}
        for pr in p["profiles"].values():
            pr["success"]["f_new_1"] = 0.8
        p["reward_rules"]["R/f_new_1/repeat"] = {"content": "f_new_1", "when": "success", "grant": {"ore": 3}}
        moved = copy.deepcopy(p)
        moved["reward_rules"]["R/f_new_1/repeat"]["grant"] = {"hanner": 3}       # 지급선을 Hanner로 이동
        g = gr.build(moved, RAW)
        e = [x for x in g["edges"] if x["from"] == "activity:f_new_1" and x["kind"] == "grant"]
        self.assertEqual([(x["to"], x["amount"]) for x in e], [("currency:hanner", 3)])
        deleted = copy.deepcopy(moved)
        del deleted["reward_rules"]["R/f_new_1/repeat"]                           # 연결 해제(빈 규칙 제거)
        self.assertFalse([x for x in gr.build(deleted)["edges"] if x["from"] == "activity:f_new_1" and x["kind"] == "grant"])
        undone = moved                                                             # 되돌림 = 직전 팩
        code, d = self.req("POST", "/api/drafts", {"study": "campaign", "name": "이동 실험", "pack": undone,
                                                   "editor": {"allow_unsupplied": []}})
        code, got = self.req("GET", f"/api/drafts/{d['id']}")
        self.assertEqual(got["pack"]["reward_rules"]["R/f_new_1/repeat"]["grant"], {"hanner": 3})
        code, g2 = self.req("POST", "/api/graph", {"study": "campaign", "pack": got["pack"]})
        e2 = [x for x in g2["graph"]["edges"] if x["from"] == "activity:f_new_1" and x["kind"] == "grant"]
        self.assertEqual([(x["to"], x["amount"]) for x in e2], [("currency:hanner", 3)])


if __name__ == "__main__":
    unittest.main()
