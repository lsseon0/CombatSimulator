"""42차 경제 실험 웹 경로: 소비처 단계 드릴(/api/econ/sink), 조건별 표본 구성, 관측 종료, 계산 규칙 판, 전체 품목 내보내기.

- 정상: E05(8표본, 시드 4101)의 150분 「주무기 +1」 골드 = 12 ÷ 8 = 1.50. 기대값은 이 파일이 원장(tx)을 직접 더한 값과 상수
- 편집 후: 무기 1단계 골드 비용을 3 → 7로 고친 원본은 다른 실행이고, 드릴 합계가 7의 배수
- 실패 후: 없는 단계·조건 여러 개·없는 품목은 400이고 기존 결과는 그대로
- 재시작: 같은 저장 폴더의 새 App이 같은 드릴 값을 연다
"""
import base64
import hashlib
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import econ as E  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402

SRC = "ex-economy"
RUN8 = {"samples": 1}                                  # 기본 4유형 × 2순서 × 1 = 8표본


def wait(api, jid, limit=600):
    t0 = time.time()
    while api.job(jid)["state"] == "running" and time.time() - t0 < limit:
        time.sleep(0.2)
    return api.job(jid)


class EconWeb42(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="econ42-")
        cls.app = App(cls.dir, workers=2)
        cls.api = cls.app.econ
        j = cls.api.run({"source": SRC, "keys": ["E05"], "run": RUN8})
        cls.jid = j["job"]
        assert wait(cls.api, cls.jid)["state"] == "done"
        cls.doc = cls.api._doc(cls.jid)
        cls.iid = next(k for k, v in cls.doc["packs"]["E05"]["investments"].items() if v.get("name") == "주무기 +1")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    # ------------------------------------------------------------ 정상
    def test_sink_drill_e05_150(self):
        d = self.api.sink(self.jid, "E05", self.iid, "hanner", 150)
        hand = sum(q for r in self.doc["results"]["E05"] for (t, k, src, cur, q, a, cy) in r["tx"]
                   if k == 1 and src == self.iid and cur == "hanner" and t <= 150)
        self.assertEqual((d["n"], d["total"], d["mean"]), (8, hand, 1.5))
        self.assertEqual(d["total"], 12)
        self.assertEqual((d["cond_name"], d["stage"], d["t"]), (self.doc["conds"][0]["name"], "주무기 +1", 150.0))
        self.assertEqual(len(d["rows"]), 8, "결제하지 않은 표본도 행이 있다(분모 8)")
        self.assertTrue(all(t["t"] <= 150 for r in d["rows"] for t in r["tx"]))

    def test_calc_version_and_default_time(self):
        r = self.api.result(self.jid, "hanner")
        self.assertEqual(r["calc"], E.CALC)
        self.assertFalse(r["old"])
        self.assertEqual(r["t"], 420.0, "기본 질의 시각 = 조건의 실제 종료")
        old = json.loads(json.dumps(self.doc))
        old.pop("calc", None)
        self.api.loaded["e-00000000000000aa"] = old
        self.assertTrue(self.api.result("e-00000000000000aa", "hanner")["old"], "이전 계산 규칙 결과는 구분")
        self.api.loaded.pop("e-00000000000000aa", None)

    def test_short_condition_default_end_and_ended_view(self):
        j = self.api.run({"source": SRC, "mode": "list", "run": RUN8,
                          "conditions": [{"key": "S60", "name": "E05 60분", "growth": "selected",
                                          "systems": ["weapon_enh", "skill_lv", "opt_grow"],
                                          "vars": [{"var": "플레이 시간", "value": "60"},
                                                   {"var": "투자 순서", "value": "weapon_enh, skill_lv, opt_grow"}]},
                                         {"key": "L420", "name": "E05 420분", "growth": "selected",
                                          "systems": ["weapon_enh", "skill_lv", "opt_grow"],
                                          "vars": [{"var": "투자 순서", "value": "weapon_enh, skill_lv, opt_grow"}]}]})
        self.assertEqual(wait(self.api, j["job"])["state"], "done")
        one = self.api.result(j["job"], "hanner", conds="S60")
        self.assertEqual(one["t"], 60.0, "60분 조건만 보면 기본 시각은 60")
        doc = self.api._doc(j["job"])
        self.assertTrue(all(x[0] <= 60 for r in doc["results"]["S60"] for x in r["tx"]), "종료 뒤 거래 없음")
        both = self.api.result(j["job"], "hanner", t=420)
        row = next(x for x in both["rows"] if x["key"] == "S60")
        self.assertTrue(row["ended"])
        self.assertIsNone(row["prod"], "관측 종료는 0도 마지막 값도 아니다")
        self.assertEqual(row["state"], "관측 종료")
        fl = both["flow"]["S60"]
        self.assertTrue(any(x["ended"] for x in fl))
        self.assertTrue(all(x["cum_prod"] is None for x in fl if x["ended"]))
        led = self.api.ledger(j["job"], "S60", 0)
        self.assertTrue(led["identity_ok"])
        self.assertEqual(led["audit"], [])

    def test_per_condition_sample_override_everywhere(self):
        b = {"source": SRC, "mode": "list", "run": {"samples": 1},
             "conditions": [{"key": "U1", "growth": "none", "vars": [{"var": "플레이어 유형", "value": "novice_25"},
                                                                    {"var": "조작 순서", "value": "gear_first"}]},
                            {"key": "U2", "growth": "none", "vars": []}]}
        p = self.api.plan(b)
        self.assertEqual(p["total"], 1 + 8)
        u1 = next(x for x in p["rows"] if x["key"] == "U1")
        self.assertEqual((u1["runs"], u1["same_composition"]), (1, False))
        self.assertTrue(p["mixed"], "구성이 다른 조건은 대응 비교에서 표시")
        j = self.api.run(b)
        self.assertEqual(j["total"], 9)
        self.assertEqual(wait(self.api, j["job"])["state"], "done")
        self.assertEqual(self.api.job(j["job"])["done"], 9)
        doc = self.api._doc(j["job"])
        self.assertEqual(len(doc["results"]["U1"]), 1)
        data, _name = self.api.export_xlsx(j["job"])
        z = zipfile.ZipFile(io.BytesIO(data))
        sheet1 = z.read("xl/worksheets/sheet1.xml").decode()
        strings = z.read("xl/sharedStrings.xml").decode() if "xl/sharedStrings.xml" in z.namelist() else ""
        self.assertIn("novice_25", sheet1 + strings)

    def test_same_result_gives_the_same_file_whenever_it_is_downloaded(self):
        """받는 시각이 달라도(1시간 뒤), 서버를 다시 켜도 같은 결과면 같은 파일(48차에서 찾은 결함)."""
        a, _n = self.api.export_xlsx(self.jid)

        class Later(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(hours=1)
        with mock.patch("growthsim.xlsx.datetime", Later):
            b, _n = self.api.export_xlsx(self.jid)
            c, _n = App(Path(self.dir), workers=1).econ.export_xlsx(self.jid)
        self.assertEqual({hashlib.sha256(x).hexdigest() for x in (a, b, c)}, {hashlib.sha256(a).hexdigest()})

    def test_export_all_vs_view(self):
        a, na = self.api.export_xlsx(self.jid)
        v, nv = self.api.export_xlsx(self.jid, scope="view", item="ore", t=150)
        self.assertNotEqual(na, nv)
        wa = zipfile.ZipFile(io.BytesIO(a)).read("xl/workbook.xml").decode()
        wv = zipfile.ZipFile(io.BytesIO(v)).read("xl/workbook.xml").decode()
        pack = self.doc["packs"]["E05"]
        items = [k for k, x in pack["currencies"].items() if x.get("kind") != "progress"]
        for k in items:
            self.assertIn(f"({k})", wa)
        self.assertIn("(ore)", wv)
        self.assertNotIn("(hanner)", wv, "현재 보기 내보내기는 고른 품목만")
        for s in ("공급처별생산", "소비처별결제", "실행정보"):
            self.assertIn(s, wa)

    # ------------------------------------------------------------ 편집 후
    def test_sink_after_edit(self):
        from xledit import Book
        b = Book((ROOT / "packs" / "workbook" / "last_light_economy_41.xlsx").read_bytes())
        b.update("costs", {"growth": "weapon", "stage": 1, "item": "hanner"}, qty=7)
        sid = self.app.roadmap.upload({"data": base64.b64encode(b.save()).decode(), "name": "무기비용7.xlsx"})["source"]["id"]
        j = self.api.run({"source": sid, "keys": ["E05"], "run": RUN8})
        self.assertNotEqual(j["job"], self.jid)
        self.assertEqual(wait(self.api, j["job"])["state"], "done")
        d = self.api.sink(j["job"], "E05", self.iid, "hanner", 420)
        self.assertGreater(d["payers"], 0)
        self.assertTrue(all(r["paid"] in (0, 7) for r in d["rows"]))

    # ------------------------------------------------------------ 실패 후
    def test_sink_after_failure(self):
        for args in ((self.jid, "E05", "없는단계", "hanner", 150), (self.jid, "E05,E01", self.iid, "hanner", 150),
                     (self.jid, "E05", self.iid, "없는품목", 150)):
            with self.assertRaises(ReviewError) as cm:
                self.api.sink(*args)
            self.assertEqual(cm.exception.status, 400, args)
        self.assertEqual(self.api.sink(self.jid, "E05", self.iid, "hanner", 150)["total"], 12)
        with self.assertRaises(ReviewError):
            self.api.run({"source": SRC, "mode": "list", "conditions": [
                {"key": "Z", "vars": [{"var": "지급 수량", "target": "R/f_ore/repeat", "item": "ore", "value": "5"},
                                      {"var": "지급 수량", "target": "R/f_ore/repeat", "item": "ore", "value": "6"}]}]})

    # ------------------------------------------------------------ 재시작
    def test_sink_after_restart(self):
        app2 = App(self.dir, workers=1)
        j = app2.econ.run({"source": SRC, "keys": ["E05"], "run": RUN8})
        self.assertEqual(j["job"], self.jid)
        self.assertTrue(j["reused"])
        a = self.api.sink(self.jid, "E05", self.iid, "hanner", 150)
        b = app2.econ.sink(self.jid, "E05", self.iid, "hanner", 150)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
