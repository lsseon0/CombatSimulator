"""41차 경제 실험 웹 경로(/api/econ/*): 결과 비교표·성장 누적·시간 로드맵·원장·CSV/엑셀 내보내기.

- 정상: 경제 실험판의 E01·E05를 작은 표본으로 실행 → 화면 값(result·growth·roadmap·ledger)이 저장된 표본 원장(tx)을
  이 파일에서 직접 더한 값과 같다(제품 집계 함수로 기대값을 다시 만들지 않는다)
- 편집 후: 무기 강화 1단계 골드 비용을 3 → 7로 고친 원본을 올리면 다른 실행 키가 되고, 원장의 무기 1단계 지출이 7이다
- 실패 후: 없는 변수·잘못된 표본 수·없는 조건은 400이고 실행이 생기지 않는다. 끝나지 않은 실행은 결과를 주지 않는다
- 재시작: 같은 저장 폴더의 새 App이 같은 조건 실행을 다시 계산하지 않고 같은 결과를 연다
"""
import base64
import csv
import io
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402

SRC = "ex-economy"
RUN = {"samples": 2, "cohorts": ["novice_25", "expert_50"], "orders": ["gear_first"]}


def wait(api, jid, limit=600):
    t0 = time.time()
    while api.job(jid)["state"] == "running" and time.time() - t0 < limit:
        time.sleep(0.2)
    return api.job(jid)


def tx_sum(tx, item, t, kind):
    return sum(q for (tt, k, src, cur, q, a, cy) in tx if cur == item and tt <= t + 1e-9 and k == kind)


class EconWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="econ41-")
        cls.app = App(cls.dir, workers=2)
        cls.api = cls.app.econ
        j = cls.api.run({"source": SRC, "keys": ["E01", "E05"], "run": RUN, "request_key": "t41-a"})
        cls.jid = j["job"]
        st = wait(cls.api, cls.jid)
        assert st["state"] == "done", st
        cls.doc = cls.api._doc(cls.jid)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    # ------------------------------------------------------------ 정상
    def test_overview_structure_counts(self):
        o = self.api.overview(SRC)
        self.assertEqual(len(o["experiments"]), 14)
        sysnames = [x["name"] for x in o["systems"]]
        self.assertEqual(len(o["systems"]), 3, sysnames)
        self.assertNotIn("전투", "".join(sysnames), "전투 기능은 성장 시스템으로 세지 않는다")
        c = o["counts"]
        # 시스템·대상·단계·전투 기능을 따로 센다(3 시스템, 3 대상, 단계 9 = 3×3)
        self.assertEqual((c["systems"], c["targets"], c["stages"]), (3, 3, 9))
        self.assertGreater(c["combat_functions"], 0)
        self.assertEqual(c["existing_growth"] + c["stages"], len(self.doc["packs"]["E05"]["investments"]))

    def test_result_table_equals_ledger(self):
        r = self.api.result(self.jid, item="hanner", t=420)
        self.assertEqual([c["key"] for c in r["columns"]][:4], ["name", "prod_change", "cons_change", "prod"])
        res = self.doc["results"]
        for row in r["rows"]:
            recs = res[row["key"]]
            prod = sum(tx_sum(x["tx"], "hanner", 420, 0) for x in recs) / len(recs)
            out = sum(tx_sum(x["tx"], "hanner", 420, 1) for x in recs) / len(recs)
            self.assertAlmostEqual(row["prod"], prod, places=9)
            self.assertAlmostEqual(row["stock"], prod - out, places=9)
        e01 = next(x for x in r["rows"] if x["key"] == "E01")
        self.assertEqual(e01["cons_new"], 0)
        e05 = next(x for x in r["rows"] if x["key"] == "E05")
        self.assertGreater(e05["cons_new"], 0)
        # 소비처 합 = 총소비, 단계 합 = 묶음 합
        for cid, sk in r["sinks"].items():
            self.assertAlmostEqual(sum(g["amount"] for g in sk["groups"]), sk["cons_total"], places=9)
            for g in sk["groups"]:
                if g["stages"]:
                    self.assertAlmostEqual(sum(s["amount"] for s in g["stages"]), g["amount"], places=9)
        # 시간 흐름: 누적은 단조 증가, 구간 합 = 누적
        for cid, rows in r["flow"].items():
            self.assertAlmostEqual(sum(x["int_prod"] for x in rows), rows[-1]["cum_prod"], places=9)
            self.assertEqual([x["cum_prod"] for x in rows], sorted(x["cum_prod"] for x in rows))

    def test_growth_unlocked_vs_invested(self):
        g = self.api.growth(self.jid, t=420)
        self.assertIn("E05", g["rows"])
        self.assertNotIn("점수", g["basis"].replace("전투력 점수는 만들지 않는다", ""))
        res = self.doc["results"]["E05"]
        paid = sum(1 for r in res for x in r["tx"] if x[1] == 1 and x[2].startswith("weapon@") and x[3] == "hanner")
        self.assertGreater(paid, 0)

    def test_roadmap_rows_are_time_bins(self):
        m = self.api.roadmap(self.jid, cond="E05", bins=60)
        rows = m["rows"]["E05"]
        self.assertEqual([(x["from"], x["to"]) for x in rows][:3], [(0.0, 60.0), (60.0, 120.0), (120.0, 180.0)])
        self.assertEqual(rows[-1]["to"], 420.0)
        res = self.doc["results"]["E05"]
        want = sum(tx_sum(r["tx"], "hanner", 420, 0) for r in res) / len(res)
        self.assertAlmostEqual(sum(x["items"]["hanner"]["prod"] for x in rows), want, places=9)
        self.assertEqual(m["cycle"], None)
        self.assertEqual(self.api.roadmap(self.jid, cond="E05", cycle="1")["cycle"], 1)
        # 이월 안내는 내부 키가 아니라 이름으로(골드·철광석)
        self.assertIn("골드", m["carry"]["keep_names"])
        self.assertNotIn("hanner", m["carry"]["keep_names"])

    def test_ledger_identity_and_rows(self):
        L = self.api.ledger(self.jid, "E05", sample=1)
        self.assertTrue(L["identity_ok"])
        tx = self.doc["results"]["E05"][1]["tx"]
        self.assertEqual(L["total_rows"], len(tx))
        self.assertEqual(sum(r["in"] for r in L["rows"] if r["item"] == "hanner"), tx_sum(tx, "hanner", 1e9, 0))
        for key in ("char", "cycle", "t", "tc", "source", "item", "reason", "in", "out", "before", "after"):
            self.assertIn(key, L["rows"][0])

    def test_exports(self):
        text, name = self.api.export_csv(self.jid, "results", "hanner")
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(len(rows), 1 + 2 * len(self.doc["obs_times"]))
        text, name = self.api.export_csv(self.jid, "ledger", "hanner", cond="E05")
        n = sum(1 for r in self.doc["results"]["E05"] for x in r["tx"] if x[3] == "hanner")
        self.assertEqual(len(list(csv.reader(io.StringIO(text)))) - 1, n)
        data, name = self.api.export_xlsx(self.jid)
        self.assertTrue(name.endswith(".xlsx"))
        self.assertIn("xl/workbook.xml", zipfile.ZipFile(io.BytesIO(data)).namelist())

    # ------------------------------------------------------------ 편집 후
    def test_after_edit_uploaded_source(self):
        from xledit import Book
        b = Book((ROOT / "packs" / "workbook" / "last_light_economy_41.xlsx").read_bytes())
        b.update("costs", {"growth": "weapon", "stage": 1, "item": "hanner"}, qty=7)
        sid = self.app.roadmap.upload({"data": base64.b64encode(b.save()).decode(), "name": "무기비용.xlsx"})["source"]["id"]
        j = self.api.run({"source": sid, "keys": ["E02"], "run": RUN})
        self.assertNotEqual(j["job"], self.jid)
        self.assertEqual(wait(self.api, j["job"])["state"], "done")
        doc = self.api._doc(j["job"])
        pays = [x[4] for r in doc["results"]["E02"] for x in r["tx"] if x[1] == 1 and x[2] == "weapon@1" and x[3] == "hanner"]
        self.assertTrue(pays)
        self.assertEqual(set(pays), {7})
        self.assertEqual((ROOT / "packs" / "workbook" / "last_light_economy_41.xlsx").read_bytes()[:4], b"PK\x03\x04")

    # ------------------------------------------------------------ 실패 후
    def test_after_failure_bad_inputs(self):
        before = set(self.api.jobs)
        bad = [
            {"source": SRC, "mode": "list", "conditions": [{"key": "Z1", "vars": [{"var": "없는변수", "value": "1"}]}],
             "run": RUN},
            {"source": SRC, "keys": ["E99"], "run": RUN},
            {"source": SRC, "keys": ["E01"], "run": dict(RUN, samples=0)},
            {"source": SRC, "keys": ["E01"], "run": dict(RUN, cohorts=["nobody"])},
        ]
        for b in bad:
            with self.assertRaises(ReviewError) as cm:
                self.api.run(b)
            self.assertEqual(cm.exception.status, 400, b)
        self.assertEqual(set(self.api.jobs), before, "실패한 요청은 실행을 만들지 않는다")
        with self.assertRaises(ReviewError) as cm:
            self.api.run({"source": SRC, "keys": ["E02"], "run": RUN, "request_key": "t41-a"})
        self.assertEqual(cm.exception.status, 409)
        with self.assertRaises(ReviewError) as cm:
            self.api.result("e-0000000000000000")
        self.assertIn(cm.exception.status, (404, 409))
        p = self.api.plan({"source": SRC, "mode": "list",
                           "conditions": [{"key": "Z1", "vars": [{"var": "없는변수", "value": "1"}]}], "run": RUN})
        self.assertEqual(len(p["problems"]), 1)

    # ------------------------------------------------------------ 재시작
    def test_restart_reopens_saved_job(self):
        app2 = App(self.dir, workers=1)
        j = app2.econ.run({"source": SRC, "keys": ["E01", "E05"], "run": RUN})
        self.assertEqual(j["job"], self.jid)
        self.assertTrue(j["reused"])
        self.assertEqual(app2.econ.job(self.jid)["state"], "done")
        a = self.api.result(self.jid, t=420)["rows"]
        b = app2.econ.result(self.jid, t=420)["rows"]
        self.assertEqual(a, b)
        self.assertEqual(app2.econ.ledger(self.jid, "E05", 0)["rows"], self.api.ledger(self.jid, "E05", 0)["rows"])


if __name__ == "__main__":
    unittest.main()
