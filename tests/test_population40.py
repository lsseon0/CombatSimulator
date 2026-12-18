"""40차 C: 같은 실행·같은 필터는 상단 검토선·목표표·콘텐츠/품목 상세·비교·묶음에서 같은 모집단을 쓴다.

기대값은 W.records의 원시 기록을 필터 조건으로 직접 골라 센다(제품 aggregate·review_lines를 쓰지 않는다)."""
import shutil
import tempfile
import time
import unittest

from growthsim import wbrun as W
from growthsim.web.app import App


def count_g0(recs, order=None):
    xs = [r["goals"]["G0"] for k, r in recs if (order is None or k[1] == order)
          and r["goals"]["G0"].get("asg", True) and r["goals"]["G0"].get("ent", True) and not r["goals"]["G0"]["cen"]]
    return sum(1 for x in xs if x["ok"]), len(xs)


class Population(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="pop40-")
        cls.app = App(cls.dir, workers=1)
        cls.api = cls.app.roadmap
        job = cls.api.run({"source": "ex-expansion", "preset": "quick"})
        t0 = time.time()
        while cls.api.job(job["id"])["state"] == "running" and time.time() - t0 < 600:
            time.sleep(0.3)
        res, _m = cls.api.compiled("ex-expansion")
        cls.recs = W.records(cls.api.cache, res["pack_sha"], cls.api._spec("quick"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_top_line_matches_filtered_table(self):
        r = self.api.result("ex-expansion", "quick", order="choice_first")
        ok, n = count_g0(self.recs, "choice_first")
        g0 = next(g for g in r["result"]["goals"] if g["id"] == "G0")
        self.assertEqual((g0["achieved"], g0["observed"]), (ok, n))
        line = next(x for x in r["review_lines"] if x["key"] == "required_rate")
        self.assertEqual(line["n"], n, "상단 검토선이 필터를 무시하고 전체를 셌다")
        self.assertAlmostEqual(line["value"], ok / n)

    def test_two_order_lines_not_silently_replaced(self):
        r = self.api.result("ex-expansion", "quick", order="choice_first")
        for key in ("choice_delay_p90", "next_worsen_p50"):
            line = next(x for x in r["review_lines"] if x["key"] == key)
            self.assertEqual(line["verdict"], "비교 불가", key)
            self.assertIsNone(line["value"])

    def test_content_detail_uses_same_filter(self):
        r = self.api.result("ex-expansion", "quick", order="choice_first")
        cid = "z39_rescue" if any(c["id"] == "z39_rescue" for c in r["result"]["contents"]) else r["result"]["contents"][0]["id"]
        row = next(c for c in r["result"]["contents"] if c["id"] == cid)
        exp = sum(1 for k, x in self.recs if k[1] == "choice_first" and x["att"].get(cid))
        self.assertEqual(row["tried"], exp)
        d = self.api.content("ex-expansion", cid, "quick", **{"filt": {"order": "choice_first"}})
        self.assertEqual(d["stat"]["tried"], exp, "상세가 다른 모집단을 썼다")
        it = self.api.item("ex-expansion", "ore", "quick", **{"filt": {"order": "choice_first"}})
        sel = [x for k, x in self.recs if k[1] == "choice_first"]
        earned = sum(q for x in sel for key, q in x["earn"].items() if key.split("|", 1)[0] == "ore") / len(sel)
        self.assertAlmostEqual(it["stat"]["earned"], earned)

    def test_filter_cleared(self):
        r = self.api.result("ex-expansion", "quick")
        ok, n = count_g0(self.recs)
        line = next(x for x in r["review_lines"] if x["key"] == "required_rate")
        self.assertEqual((line["n"], round(line["value"] * n)), (n, ok))


if __name__ == "__main__":
    unittest.main()
