"""40차 G·K: 성장 그래프 API(/api/roadmap/growth) — 그래프 점 → 성장 사건 → 같은 구간 장부 → 엑셀 칸.

- 정상: 확장판 빠른 확인. 구간 사건의 순증 = 표본 기록(invo)에서 직접 센 소유자×투자 수,
  구간 장부 획득량 = 표본 기록(lin)에서 직접 더한 값 / 관측 표본 수(제품 집계 함수로 다시 계산하지 않는다)
- 편집 후: 성장비용 D14(t1_craft ore 7 → 9)를 고친 원본은 사건의 비용 칸에 9와 성장비용!D14를 보인다
- 실패 후: 잘못된 구간·기준·가로축은 400, 실행하지 않은 원본은 409(빈 결과를 성공으로 돌려주지 않는다)
- 재시작: 같은 저장 폴더의 새 App이 같은 그래프·같은 사건을 돌려준다"""
import base64
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402
from xledit import Book  # noqa: E402

WB = ROOT / "packs" / "workbook"


class GrowthApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="grw40-")
        cls.app = App(cls.dir, workers=1)
        cls.api = cls.app.roadmap
        cls._run(cls, "ex-expansion")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def _run(self, sid):
        job = self.api.run({"source": sid, "preset": "quick"})
        t0 = time.time()
        while self.api.job(job["id"])["state"] == "running" and time.time() - t0 < 900:
            time.sleep(0.3)
        assert self.api.job(job["id"])["state"] == "done", self.api.job(job["id"])

    def raw(self, sid):
        _res, _meta, recs = self.api._records(sid, "quick")
        return recs

    def test_normal_events_and_ledger_match_raw_records(self):
        g = self.api.growth("ex-expansion", "quick", t0=0, t1=150)
        recs = self.raw("ex-expansion")
        self.assertEqual(g["n"], len(recs))
        self.assertGreater(len(g["series"]["points"]), 5)
        self.assertTrue({"equipment", "action", "skill"} <= set(g["series"]["axes"]))
        ev = {(e["investment"], e["owner"]): e for e in g["drill"]["events"] if e["kind"] == "invest"}
        # 독립 집계: t1_craft 투자(소유자별) 표본 수
        want = {}
        for _k, r in recs:
            for t, o, i in r.get("invo") or []:
                if i == "t1_craft" and 0 < t <= 150:
                    want[o] = want.get(o, 0) + 1
        self.assertTrue(want, "150분 안에 t1_craft 투자가 한 번도 없으면 시험 자료가 잘못된 것")
        for o, n in want.items():
            self.assertEqual(ev[("t1_craft", o)]["samples"], n)
            self.assertEqual(ev[("t1_craft", o)]["cell"], "성장!A10")
            self.assertIn({"item": "ore", "qty": 7, "cell": "성장비용!D14"},
                          [{k: c[k] for k in ("item", "qty", "cell")} for c in ev[("t1_craft", o)]["cost"]])
        live = [r for _k, r in recs if r.get("play", 0) >= 0]
        ore_in = sum(q for r in live for t, c, q in r["lin"] if c == "ore" and 0 < t <= 150)
        ore_out = sum(q for r in live for t, c, q in r["lout"] if c == "ore" and 0 < t <= 150)
        led = {x["item"]: x for x in g["drill"]["ledger"]}
        self.assertAlmostEqual(led["ore"]["earned"], round(ore_in / len(live), 3), places=3)
        self.assertAlmostEqual(led["ore"]["spent"], round(ore_out / len(live), 3), places=3)
        self.assertTrue(all(s["cell"] and s["cell"].startswith("지급표!") for s in led["ore"]["sources"]))
        # 축·소유자 필터는 사건만 좁힌다
        only = self.api.growth("ex-expansion", "quick", t0=0, t1=150, axis="equipment")
        self.assertTrue(only["drill"]["events"] and all(e["axis"] == "equipment" for e in only["drill"]["events"]))
        # 단계 가로축·최초 획득 기준
        st = self.api.growth("ex-expansion", "quick", gmode="first", x="stage")
        self.assertEqual(st["series"]["x"], "stage")
        self.assertTrue(all("n" in p for p in st["series"]["points"]))

    def test_item_timeline_matches_raw_records(self):
        """지급·소비 화면의 시각별 획득·소비·순변화·재고(/api/roadmap/item timeline)를 표본 기록에서 직접 더한 값과 대조."""
        it = self.api.item("ex-expansion", "ore", "quick")
        rows = it["timeline"]["rows"]
        self.assertGreater(len(rows), 3)
        recs = self.raw("ex-expansion")
        for row in rows[:4]:
            a, b = row["t0"], row["t1"]
            live = [r for _k, r in recs if r["play"] > a]
            ein = sum(q for r in live for t, c, q in r["lin"] if c == "ore" and a < t <= b)
            eout = sum(q for r in live for t, c, q in r["lout"] if c == "ore" and a < t <= b)
            stock = sum(q for r in live for t, c, q in r["lin"] if c == "ore" and t <= b) - \
                sum(q for r in live for t, c, q in r["lout"] if c == "ore" and t <= b)
            self.assertEqual(row["samples"], len(live))
            self.assertAlmostEqual(row["earned"], round(ein / len(live), 3), places=3)
            self.assertAlmostEqual(row["spent"], round(eout / len(live), 3), places=3)
            self.assertAlmostEqual(row["stock"], round(stock / len(live), 3), places=3)
        # 0구간: 아무 투자도 안 한 표본의 다음 ore 필요량 = 성장비용 표 ore 최소 비용 이하
        self.assertIsNotNone(rows[0]["next_need"])
        half = self.api.item("ex-expansion", "ore", "quick", filt={"order": "gear_first"})["timeline"]["rows"]
        want = sum(1 for k, r in recs if k[1] == "gear_first" and r["play"] > 0)
        self.assertEqual(half[0]["samples"], want)
        self.assertLess(want, rows[0]["samples"])

    def test_after_edit_cost_cell_follows_source(self):
        b = Book((WB / "last_light_expansion_39.xlsx").read_bytes())
        b.update("costs", {"growth": "t1_craft", "item": "ore"}, qty=9)
        sid = self.api.upload({"data": base64.b64encode(b.save()).decode(), "name": "비용수정.xlsx"})["source"]["id"]
        with self.assertRaises(ReviewError) as cm:
            self.api.growth(sid, "quick")
        self.assertEqual(cm.exception.status, 409)
        self._run(sid)
        g = self.api.growth(sid, "quick", t0=0, t1=420)
        costs = [c for e in g["drill"]["events"] if e["investment"] == "t1_craft" for c in e["cost"] if c["item"] == "ore"]
        self.assertTrue(costs)
        self.assertTrue(all(c["qty"] == 9 and c["cell"] == "성장비용!D14" for c in costs))

    def test_after_failure_bad_inputs(self):
        for kw in ({"t0": 10, "t1": 5}, {"t0": "x", "t1": 5}, {"t0": -1, "t1": 5}, {"gmode": "best"}, {"x": "cycle"}):
            with self.subTest(kw=kw):
                with self.assertRaises(ReviewError) as cm:
                    self.api.growth("ex-expansion", "quick", **kw)
                self.assertEqual(cm.exception.status, 400)
        with self.assertRaises(ReviewError) as cm:
            self.api.growth("ex-expansion", "quick", filt={"order": "nope"})
        self.assertEqual(cm.exception.status, 400)

    def test_restart_same_series(self):
        a = self.api.growth("ex-expansion", "quick", t0=30, t1=90)
        b = App(self.dir, workers=1).roadmap.growth("ex-expansion", "quick", t0=30, t1=90)
        self.assertEqual(a["series"], b["series"])
        self.assertEqual(a["drill"], b["drill"])


if __name__ == "__main__":
    unittest.main()
