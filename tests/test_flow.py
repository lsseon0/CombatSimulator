"""재화 흐름 편집기(flow/1) 주기 미리보기 계산·가져오기·API 테스트.

기준 숫자(요청서 표): 시작 광석 0, 채집 5분마다 3개, 조회 30분.
"""
import copy
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from growthsim import flow
from growthsim.pack import load_pack

ROOT = Path(__file__).resolve().parent.parent


def base_doc():
    d = flow.empty()
    d["horizon"] = 30
    d["regions"] = {"r1": "1지역", "r2": "2지역"}
    d["items"] = [{"id": "ore", "name": "광석", "kind": "material", "origin": "r1", "start": 0}]
    d["contents"] = [
        {"id": "gather", "name": "채집", "type": "gather", "region": "r1", "schedule": {"mode": "every", "every": 5}},
        {"id": "craft", "name": "제작", "type": "craft", "region": "r2", "schedule": {"mode": "every", "every": 10}},
    ]
    d["links"] = [{"id": "g", "content": "gather", "item": "ore", "dir": "grant", "qty": 3}]
    return d


def with_craft(qty=4, schedule=None):
    d = base_doc()
    d["links"].append({"id": "s", "content": "craft", "item": "ore", "dir": "spend", "qty": qty})
    if schedule:
        d["contents"][1]["schedule"] = schedule
    return d


def ore(r):
    s = r["items"]["ore"]
    return s["produced"], s["consumed"], s["end"]


class SpecTable(unittest.TestCase):
    def test_gather_only(self):
        r = flow.preview(base_doc())
        self.assertEqual(ore(r), (18, 0, 18))
        steps = dict(map(tuple, r["items"]["ore"]["steps"]))
        self.assertEqual(steps[0], 0)                       # 0분에는 시작 재고만
        self.assertEqual(steps[5], 3)
        self.assertEqual(steps[10], 6)
        self.assertEqual(steps[30], 18)                     # 30분 조회에 30분 거래 포함

    def test_craft_4(self):
        r = flow.preview(with_craft(4))
        self.assertEqual(ore(r), (18, 12, 6))
        t10 = next(t for t in r["items"]["ore"]["timeline"] if t["t"] == 10)
        self.assertEqual((t10["before"], t10["grant"], t10["spend"], t10["after"]), (3, 3, 4, 2))
        kinds = [x["kind"] for x in r["ledger"] if x["t"] == 10]
        self.assertEqual(kinds, ["grant", "spend"])          # 같은 시각: 순수 생산 먼저

    def test_craft_8_skips_at_10(self):
        r = flow.preview(with_craft(8))
        self.assertEqual(ore(r), (18, 16, 2))
        self.assertEqual([(s["t"], s["content"]) for s in r["skips"]], [(10, "craft")])
        self.assertEqual(r["skips"][0]["needs"], [{"item": "ore", "need": 8, "have": 6, "short": 2}])
        ok = [(x["t"], x["ok"]) for x in r["runs"] if x["content"] == "craft"]
        self.assertEqual(ok, [(10, False), (20, True), (30, True)])
        t10 = next(t for t in r["items"]["ore"]["timeline"] if t["t"] == 10)
        self.assertEqual(t10["skips"][0]["short"], 2)
        self.assertEqual(r["items"]["ore"]["short_total"], 2)

    def test_unlink_last_cost_is_incomplete_not_free(self):
        d = with_craft(8)
        d["contents"][1]["type"] = "craft"
        d["items"].append({"id": "gear", "name": "장비", "kind": "currency", "start": 0})
        d["links"].append({"id": "out", "content": "craft", "item": "gear", "dir": "grant", "qty": 1})
        d["links"] = [l for l in d["links"] if l["id"] != "s"]       # 8개 비용선 해제
        r = flow.preview(d)
        self.assertEqual(r["status"]["craft"], "incomplete")
        self.assertEqual(ore(r), (18, 0, 18))
        self.assertEqual(r["items"]["gear"]["produced"], 0)          # 무료 제작 없음
        self.assertEqual(r["skips"], [])
        # 실행 취소(문서 복원)하면 같은 결과로 돌아온다
        self.assertEqual(ore(flow.preview(with_craft(8))), (18, 16, 2))

    def test_once_at_10(self):
        r = flow.preview(with_craft(4, {"mode": "once", "at": 10}))
        self.assertEqual(ore(r), (18, 4, 14))
        self.assertEqual({x["t"] for x in r["ledger"] if x["kind"] == "spend"}, {10})


class Rules(unittest.TestCase):
    def test_two_producers_share_one_stock(self):
        d = base_doc()
        d["contents"].append({"id": "mine", "name": "광산", "type": "gather", "schedule": {"mode": "every", "every": 10}})
        d["links"].append({"id": "m", "content": "mine", "item": "ore", "dir": "grant", "qty": 5})
        self.assertEqual(ore(flow.preview(d)), (18 + 15, 0, 33))

    def test_all_or_nothing_multi_material(self):
        d = with_craft(4)
        d["items"] += [{"id": "wood", "name": "목재", "kind": "material", "origin": "r2", "start": 1},
                       {"id": "sword", "name": "검", "kind": "currency", "start": 0}]
        d["links"] += [{"id": "w", "content": "craft", "item": "wood", "dir": "spend", "qty": 2},
                       {"id": "o", "content": "craft", "item": "sword", "dir": "grant", "qty": 1}]
        r = flow.preview(d)
        self.assertEqual(ore(r), (18, 0, 18))                 # 광석은 충분해도 목재 부족 → 광석도 차감하지 않음
        self.assertEqual(r["items"]["sword"]["produced"], 0)
        self.assertEqual(r["items"]["wood"]["end"], 1)
        n = r["skips"][0]["needs"]
        self.assertEqual({x["item"]: x["short"] for x in n}, {"ore": 0, "wood": 1})

    def test_same_time_consumer_order_is_saved_and_deterministic(self):
        d = with_craft(4)
        d["contents"].append({"id": "shop", "name": "구매", "type": "shop", "schedule": {"mode": "every", "every": 10}})
        d["links"].append({"id": "b", "content": "shop", "item": "ore", "dir": "spend", "qty": 4})
        a = flow.preview(d)
        self.assertEqual(a["settle"]["consumers"], ["craft", "shop"])
        self.assertEqual([(s["t"], s["content"]) for s in a["skips"]][:1], [(10, "shop")])
        d["order"] = ["shop", "craft", "gather"]
        b = flow.preview(json.loads(json.dumps(flow.normalize(d))))   # 저장·다시 열기
        self.assertEqual(b["settle"]["consumers"], ["shop", "craft"])
        self.assertEqual([(s["t"], s["content"]) for s in b["skips"]][:1], [(10, "craft")])
        self.assertEqual(flow.preview(d), b)

    def test_summary_and_timeline_come_from_ledger(self):
        r = flow.preview(with_craft(8))
        for iid, s in r["items"].items():
            rows = [x for x in r["ledger"] if x["item"] == iid]
            self.assertEqual(s["produced"], sum(x["delta"] for x in rows if x["delta"] > 0))
            self.assertEqual(s["consumed"], -sum(x["delta"] for x in rows if x["delta"] < 0))
            self.assertEqual(s["end"], s["steps"][-1][1])
            self.assertEqual(s["end"], rows[-1]["after"])

    def test_needs_schedule_and_validation(self):
        d = base_doc()
        d["contents"][0]["schedule"] = None
        self.assertEqual(flow.preview(d)["status"]["gather"], "needs_schedule")
        bad = base_doc()
        bad["contents"][0]["schedule"] = {"mode": "once", "at": 0}
        with self.assertRaises(flow.FlowError):
            flow.preview(bad)
        bad = base_doc()
        bad["links"][0]["qty"] = 0
        with self.assertRaises(flow.FlowError):
            flow.preview(bad)
        bad = base_doc()
        bad["links"][0]["item"] = "nope"
        with self.assertRaises(flow.FlowError):
            flow.preview(bad)

    def test_material_consumed_in_other_region_allowed(self):
        r = flow.preview(with_craft(4))                      # 광석 원산지 r1, 제작 r2
        self.assertEqual(r["status"]["craft"], "ok")
        self.assertEqual(ore(r), (18, 12, 6))


class ImportPack(unittest.TestCase):
    def test_campaign_import(self):
        pack = load_pack(ROOT / "packs" / "vdf_expedition.json")
        d = flow.from_pack(pack, "expedition")
        self.assertTrue(all(c["schedule"] is None for c in d["contents"]))   # 기존 팩: 주기 설정 필요
        kinds = {i["id"]: (i["kind"], i["origin"]) for i in d["items"]}
        self.assertEqual(kinds["alloy_chip"], ("material", "r2"))
        self.assertEqual(kinds["hanner"][0], "currency")
        r = flow.preview(d)
        self.assertTrue(set(r["status"].values()) <= {"needs_schedule", "incomplete", "no_links"})
        self.assertEqual(r["ledger"], [])
        # 활동 해금(누적 획득·보유)은 반복 비용(소모선)이 아니다
        spend_contents = {l["content"] for l in d["links"] if l["dir"] == "spend"}
        self.assertTrue(all(c.startswith("i:") for c in spend_contents))
        for u in d["unlocks"]:
            self.assertNotIn(u["content"], spend_contents)

    def test_import_with_unlock_conditions(self):
        pack = {"id": "t", "regions": {}, "currencies": {"gold": {"name": "골드"}},
                "contents": {"a": {"name": "A"}, "b": {"name": "B", "unlock": [{"type": "earned", "currency": "gold", "min": 50}]}},
                "reward_rules": {"ra": {"content": "a", "when": "success", "grant": {"gold": 5}}},
                "investments": {}}
        d = flow.from_pack(pack)
        self.assertEqual([(l["content"], l["dir"]) for l in d["links"]], [("c:a", "grant")])
        self.assertEqual(d["unlocks"], [{"item": "gold", "content": "c:b", "label": "누적 획득 50 해금"}])


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from growthsim.web.app import App, _Server, make_handler
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), 1)
        cls.srv = _Server(("127.0.0.1", 0), make_handler(cls.app))
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def call(self, method, path, body=None):
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"} if body is not None else {})
        try:
            with op.open(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_preview_save_reopen_delete(self):
        st, r = self.call("POST", "/api/flow/preview", {"doc": with_craft(8)})
        self.assertEqual(st, 200)
        self.assertEqual(ore(r), (18, 16, 2))
        self.assertEqual(r["label"], "주기 미리보기")
        st, saved = self.call("POST", "/api/flows", {"doc": with_craft(8)})
        self.assertEqual(st, 201)
        st, again = self.call("GET", f"/api/flows/{saved['id']}")
        self.assertEqual(again["doc"], saved["doc"])
        st, r2 = self.call("POST", "/api/flow/preview", {"doc": again["doc"]})
        self.assertEqual(r2, r)                                      # 저장·다시 열기 후 같은 결과
        self.assertIn(saved["id"], [x["id"] for x in self.call("GET", "/api/flows")[1]])
        self.assertEqual(self.call("DELETE", f"/api/flows/{saved['id']}")[0], 200)
        self.assertEqual(self.call("GET", f"/api/flows/{saved['id']}")[0], 404)

    def test_invalid_doc_400_and_no_path_execution(self):
        bad = with_craft(4)
        bad["links"][1]["qty"] = -1
        st, r = self.call("POST", "/api/flow/preview", {"doc": bad})
        self.assertEqual(st, 400)
        self.assertTrue(r["errors"])
        st, _ = self.call("GET", "/api/flows/..%2F..%2Fetc")
        self.assertEqual(st, 404)

    def test_meta_and_import(self):
        st, m = self.call("GET", "/api/flow/meta")
        self.assertEqual(st, 200)
        self.assertTrue(m["types"]["craft"]["needs_input"])
        self.assertFalse(m["types"]["gather"]["needs_input"])
        st, d = self.call("GET", "/api/flow/import?study=expedition")
        self.assertEqual(st, 200)
        self.assertGreater(len(d["contents"]), 15)


if __name__ == "__main__":
    unittest.main()
