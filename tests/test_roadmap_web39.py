"""39차 엑셀 원본 · 성장 로드맵 웹 API(정상 · 편집 후 · 실패 후 · 재시작).

엑셀 편집은 tools/xledit.py(openpyxl)로 한다. 우리 xlsx 쓰기와 다른 구현으로 저장한 파일을 다시 읽는 것까지 확인한다.
기대값은 지시서(인수 01·05·13)와 원본 파일의 키·칸에서 왔고, 집계 결과는 표본 기록(records)을 따로 세어 대조한다.
"""
import base64
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import wbrun as W  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402
from make_variants39 import ERRORS  # noqa: E402
from xledit import Book  # noqa: E402

WB = ROOT / "packs" / "workbook"


def b64(data):
    return base64.b64encode(data).decode()


class RoadmapWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="rm39-")
        cls.app = App(cls.dir, workers=4)
        cls.api = cls.app.roadmap

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def wait(self, job, timeout=600):
        t0 = time.time()
        while time.time() - t0 < timeout:
            st = self.api.job(job["id"])
            if st["state"] != "running":
                self.assertEqual(st["state"], "done", st)
                return st
            time.sleep(0.3)
        self.fail("실행이 끝나지 않음")

    def run_quick(self, sid):
        return self.wait(self.api.run({"source": sid, "preset": "quick"}))

    # ---------------------------------------------------------------- 원본·검증
    def test_sources_list_examples(self):
        ids = {s["id"] for s in self.api.list_sources()["sources"]}
        for need in ("ex-expansion", "ex-base", "ex-check_B", "ex-check_C", "ex-check_D", "ex-errors"):
            self.assertIn(need, ids)

    def test_expansion_scale(self):
        v = self.api.source("ex-expansion")
        self.assertTrue(v["ok"], v["errors"][:3])
        s = v["summary"]
        self.assertEqual(s["contents"], 96)
        self.assertEqual(s["kinds"], {"story": 19, "field": 20, "mission": 22, "boss": 12, "optional": 15, "endgame": 8})
        self.assertEqual(s["items"], 24)
        self.assertGreaterEqual(s["growth"], 161)
        self.assertGreaterEqual(v["stages"], 96)
        self.assertEqual(s["actors"], 12)
        self.assertGreaterEqual(s["builds"], 24)

    def test_01_13_error_copy_shows_every_cell_and_refuses_run(self):
        """인수 01·13: 오류 사본의 10가지 오류가 시트·칸과 함께 모두 보이고, 실행·결과는 거절된다."""
        v = self.api.source("ex-errors")
        self.assertFalse(v["ok"])
        msgs = [e["message"] for e in v["errors"] + v["warnings"]]
        for name, m in ERRORS:
            hit = [e for e in v["errors"] + v["warnings"] if m in e["message"]]
            self.assertTrue(hit, f"{name}: {m} 없음 / {msgs}")
            self.assertTrue(all(e.get("sheet") and e.get("cell") for e in hit), (name, hit))
        with self.assertRaises(ReviewError) as cm:
            self.api.run({"source": "ex-errors", "preset": "quick"})
        self.assertEqual(cm.exception.status, 400)

    def test_13_bad_upload_does_not_replace_existing(self):
        before = {s["id"] for s in self.api.list_sources()["sources"]}
        for bad in (b"not a zip", b"PK\x03\x04garbage"):
            try:
                r = self.api.upload({"name": "bad.xlsx", "data": b64(bad)})
            except ReviewError as e:
                self.assertEqual(e.status, 400)
            else:
                self.assertFalse(r["ok"])
                self.assertTrue(r["errors"])
        with self.assertRaises(ReviewError):
            self.api.upload({"name": "x", "data": "@@@"})
        after = {s["id"] for s in self.api.list_sources()["sources"]}
        self.assertTrue(before <= after)
        self.assertTrue(self.api.source("ex-expansion")["ok"])            # 기준본은 그대로

    def test_upload_name_and_path_are_data_only(self):
        r = self.api.upload({"name": "../../etc/passwd.xlsx", "data": b64((WB / "last_light_base_39.xlsx").read_bytes())})
        sid = r["source"]["id"]
        self.assertRegex(sid, r"^u-[0-9a-f]{16}$")
        self.assertNotIn("/", r["source"]["name"])
        self.assertTrue((Path(self.dir) / "roadmap" / "sources" / f"{sid}.xlsx").exists())
        with self.assertRaises(ReviewError):
            self.api.source("../x")
        data, name = self.api.file(sid)
        self.assertEqual(data, (WB / "last_light_base_39.xlsx").read_bytes())

    # ---------------------------------------------------------------- 검산(인수 05)
    def test_05_check_73min_shortfalls(self):
        ck = self.api.check({"source": "ex-base"})
        self.assertTrue(ck["applicable"])
        self.assertEqual(ck["minutes"], 73)
        for k, v in {"ore": 5, "alloy_chip": 2, "ap": 1, "hanner": 14}.items():
            self.assertEqual(ck["balance"][k], v)
        self.assertIn("bp_t1", ck["items"])
        req, ctr = ck["deficit"]
        self.assertEqual(req["paths"][0]["shortage"]["ore"], 2)
        self.assertEqual(req["paths"][0]["shortage"].get("ap", 0), 0)
        self.assertEqual(ctr["paths"][0]["shortage"]["ore"], 2)
        self.assertEqual(ctr["paths"][0]["shortage"]["ap"], 2)
        # 설계도는 비용으로 차감하지 않고, 이미 산 선행(방패 강타 준비·도발)은 다시 청구하지 않는다
        for d in (req, ctr):
            self.assertNotIn("bp_t1", d["paths"][0]["need"])
            self.assertNotIn("guard_sword.mod.base", d["paths"][0]["path"])
        self.assertIn("guard_sword.mod.base", ck["done"])
        self.assertIn("guard_sword.taunt.learn", ck["done"])

    # ---------------------------------------------------------------- 실행·결과·재시작
    def test_run_result_matches_records_and_restart(self):
        st = self.run_quick("ex-expansion")
        self.assertEqual(st["done"], st["total"])
        r = self.api.result("ex-expansion", "quick")
        n = r["result"]["n"]
        self.assertEqual(n, 40)                                           # 빠른 확인: 조건 4 × 순서 2 × 시드 1 × 5명
        # 집계를 표본 기록에서 따로 센다(제품 집계 함수를 쓰지 않는다)
        res, _ = self.api.compiled("ex-expansion")
        recs = W.records(self.api.cache, res["pack_sha"], self.api._spec("quick"))
        g0 = next(g for g in r["result"]["goals"] if g["id"] == "G0")
        asg = [x["goals"]["G0"] for _k, x in recs if x["goals"]["G0"]["asg"]]
        obs = [x for x in asg if x["ent"] and not x["cen"]]
        self.assertEqual(g0["targets"], len(asg))
        self.assertEqual(g0["achieved"], sum(1 for x in obs if x["ok"]))
        for it in r["result"]["items"]:
            if it["ledger_ok"] is not None:
                self.assertTrue(it["ledger_ok"], it["id"])
            if not it["holding"]:
                tot_in = sum(q for _k, x in recs for (_t, c, q) in x["lin"] if c == it["id"]) / n
                self.assertAlmostEqual(it["earned"], tot_in, places=6)
        ore = next(i for i in r["result"]["items"] if i["id"] == "ore")
        self.assertAlmostEqual(ore["earned"] - ore["spent"], ore["end"], places=6)
        self.assertEqual(len(r["review_lines"]), 3)
        # 다시 요청: 같은 표본을 다시 계산하지 않는다(캐시)
        again = self.run_quick("ex-expansion")
        self.assertEqual(again["cached"], again["total"])
        self.assertEqual(self.api.result("ex-expansion", "quick")["result_sha"], r["result_sha"])
        # 재시작: 새 앱이 같은 폴더를 읽으면 실행 없이 같은 결과
        app2 = App(self.dir, workers=1)
        self.assertEqual(app2.roadmap.result("ex-expansion", "quick")["result_sha"], r["result_sha"])
        with self.assertRaises(ReviewError) as cm:
            app2.roadmap.job(st["id"])
        self.assertEqual(cm.exception.status, 404)

    def test_result_before_run_is_409(self):
        with self.assertRaises(ReviewError) as cm:
            self.api.result("ex-check_D", "full")
        self.assertEqual(cm.exception.status, 409)
        self.assertEqual(cm.exception.extra["total"], 2400)

    def test_request_key_dedup_and_conflict(self):
        a = self.api.run({"source": "ex-check_C", "preset": "quick", "request_key": "k-c1"})
        b = self.api.run({"source": "ex-check_C", "preset": "quick", "request_key": "k-c1"})
        self.assertEqual(a["id"], b["id"])
        with self.assertRaises(ReviewError) as cm:
            self.api.run({"source": "ex-check_B", "preset": "quick", "request_key": "k-c1"})
        self.assertEqual(cm.exception.status, 409)
        self.wait(a)

    # ---------------------------------------------------------------- 편집 후: 엑셀 값이 바뀌면 결과가 바뀐다
    def test_edit_in_excel_changes_result_and_compare_points_to_cell(self):
        self.run_quick("ex-expansion")
        b = Book((WB / "last_light_expansion_39.xlsx").read_bytes())
        b.update("rewards", {"rule": "R/f_ore/repeat", "item": "ore"}, qty=1)        # 광맥 정찰 철광석 4 → 1
        up = self.api.upload({"name": "edited.xlsx", "data": b64(b.save()), "parent": "ex-expansion"})
        self.assertTrue(up["ok"], up["errors"][:3])
        sid = up["source"]["id"]
        with self.assertRaises(ReviewError):
            self.api.result(sid, "quick")
        self.run_quick(sid)
        ra, rb = self.api.result("ex-expansion", "quick"), self.api.result(sid, "quick")
        self.assertNotEqual(ra["result_sha"], rb["result_sha"])
        ore_a = next(i for i in ra["result"]["items"] if i["id"] == "ore")
        ore_b = next(i for i in rb["result"]["items"] if i["id"] == "ore")
        src_a = dict((s["id"], s["q"]) for s in ore_a["sources"])
        src_b = dict((s["id"], s["q"]) for s in ore_b["sources"])
        self.assertLess(src_b.get("R/f_ore/repeat", 0), src_a["R/f_ore/repeat"])
        c = self.api.compare("ex-expansion", sid, "quick")
        d = [x for x in c["diff"] if x["what"] == "지급량"]
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0]["key"], d[0]["a"], d[0]["b"]), ("R/f_ore/repeat · ore", 4, 1))
        self.assertTrue(d[0]["cell"].startswith("지급표!"))
        self.assertTrue(any(g["d_p50"] or g["d_rate"] for g in c["goals"]))

    # ---------------------------------------------------------------- 상세(셀 위치)
    def test_content_and_item_detail_cells(self):
        self.run_quick("ex-expansion")
        c = self.api.content("ex-expansion", "z39_rescue", "quick")
        self.assertTrue(c["cell"].startswith("콘텐츠!"))
        rows = {(w["when"], w["item"]): w for w in c["rewards"]}
        self.assertEqual(rows[("매 성공", "ore")]["qty"], 2)
        self.assertTrue(rows[("매 성공", "ore")]["cell"].startswith("지급표!"))
        self.assertIsNotNone(c["stat"])
        it = self.api.item("ex-expansion", "press_plate", "quick")
        self.assertGreaterEqual(len({s["content"] for s in it["sources"]}), 2)
        self.assertGreaterEqual(len(it["uses"]), 2)
        self.assertTrue(all(u["cell"].startswith("성장비용!") for u in it["uses"]))
        h = self.api.item("ex-expansion", "bp_t1", "quick")
        self.assertTrue(h["holding"])
        self.assertEqual(h["uses"], [])                                       # 보유품은 소비하지 않는다
        self.assertIn("t1_craft", [x["growth"] for x in h["requires_by"]])
        with self.assertRaises(ReviewError):
            self.api.content("ex-expansion", "nope", "quick")

    # ---------------------------------------------------------------- 검토 묶음(공유·다시 열기)
    def test_13_bundle_reopen_reproduces(self):
        self.run_quick("ex-expansion")
        bd = self.api.bundle_create({"source": "ex-expansion", "preset": "quick", "note": "검토", "request_key": "bk-1"})
        self.assertEqual(bd["flags"], [])
        self.assertEqual(bd["reopen"], {"source": "같음", "result": "재현됨"})
        again = self.api.bundle_create({"source": "ex-expansion", "preset": "quick", "request_key": "bk-1"})
        self.assertEqual(again["id"], bd["id"])
        app2 = App(self.dir, workers=1)
        self.assertEqual(app2.roadmap.bundle_get(bd["id"])["reopen"]["result"], "재현됨")
        nb = self.api.bundle_create({"source": "ex-check_D", "preset": "full"})
        self.assertIn("실행 미검증", nb["flags"])
        self.assertIsNone(nb["frozen"])
        with self.assertRaises(ReviewError):
            self.api.bundle_get("../../x")


if __name__ == "__main__":
    unittest.main()
