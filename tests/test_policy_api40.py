"""40차 D: 지급 행 정책 판정을 웹 API(원본·콘텐츠·검토 묶음)에 같은 판정으로 보인다.

- 정상: 확장판 원본 그대로(B2 초과 1건 → 확정 차단, 실험은 가능)
- 편집 후: H194 ore 20 → 「위반」·권장 2~2·지급표!H194, 승인 묶음 409(미해결 사유 포함), 검토 공유는 사유 보존
- 실패 후: M194 없는 정책 → 실행 차단(pack 없음), 정책 판정은 그대로 셀을 보인다
- 재시작: 새 App으로 묶음을 다시 열어도 미해결 사유가 남는다
기대 셀·범위는 지시서 40차 §3 D와 원본 정책계획 표(N1 2~2)에서 왔다(제품 판정 함수로 다시 계산하지 않는다)."""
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


def edited(tid, match, **vals):
    b = Book((WB / "last_light_expansion_39.xlsx").read_bytes())
    b.update(tid, match, **vals)
    return b.save()


class PolicyApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="pol40-")
        cls.app = App(cls.dir, workers=1)
        cls.api = cls.app.roadmap

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def upload(self, data, name):
        return self.api.upload({"data": base64.b64encode(data).decode(), "name": name})["source"]["id"]

    def wait(self, sid):
        job = self.api.run({"source": sid, "preset": "quick"})
        t0 = time.time()
        while self.api.job(job["id"])["state"] == "running" and time.time() - t0 < 600:
            time.sleep(0.3)
        self.assertEqual(self.api.job(job["id"])["state"], "done")

    def test_normal_expansion_run_allowed_confirm_blocked(self):
        p = self.api.policy("ex-expansion")
        self.assertTrue(p["available"])
        self.assertTrue(p["run_allowed"])
        self.assertFalse(p["confirm_allowed"])
        self.assertIn(("above", "지급표!H64"), [(f["code"], f["cell"]) for f in p["findings"]])
        s = self.api.source("ex-expansion")["policy"]
        self.assertEqual((s["run_block"], s["confirm_block"]), (p["run_block"], p["confirm_block"]))

    def test_edit_ore_20_content_panel_and_approve_gate(self):
        sid = self.upload(edited("rewards", {"rule": "R/z39_rescue/repeat", "item": "ore"}, qty=20), "ore20.xlsx")
        p = self.api.policy(sid)
        self.assertIn(("above", "지급표!H194"), [(f["code"], f["cell"]) for f in p["findings"]])
        c = self.api.content(sid, "z39_rescue", "quick")
        ore = next(r for r in c["rewards"] if r["rule"] == "R/z39_rescue/repeat" and r["item"] == "ore")
        self.assertEqual(ore["qty"], 20)
        self.assertEqual((ore["recommended"]["min"], ore["recommended"]["max"]), (2, 2))
        self.assertEqual(ore["verdict"], "위반")
        self.assertIn("지급표!H194", [f["cell"] for f in ore["findings"]])
        self.assertGreater(c["policy"]["confirm_block"], 0)
        self.wait(sid)
        with self.assertRaises(ReviewError) as cm:
            self.api.bundle_create({"source": sid, "preset": "quick", "purpose": "approve"})
        self.assertEqual(cm.exception.status, 409)
        self.assertIn("지급표!H194", [u["cell"] for u in cm.exception.extra["unresolved"]])
        rv = self.api.bundle_create({"source": sid, "preset": "quick", "purpose": "review", "request_key": "pol40-r"})
        self.assertEqual(rv["purpose"], "review")
        self.assertIn("지급표!H194", [u["cell"] for u in rv["policy"]["unresolved"]])
        app2 = App(self.dir, workers=1)                     # 재시작 후 다시 열기
        again = app2.roadmap.bundle_get(rv["id"])
        self.assertEqual(again["policy"]["unresolved"], rv["policy"]["unresolved"])
        self.assertEqual(again["reopen"]["result"], "재현됨")

    def test_in_range_source_can_be_approved(self):
        sid = self.upload(edited("rewards", {"rule": "R/b_region/first", "item": "alloy_chip"}, qty=1), "b2ok.xlsx")
        p = self.api.policy(sid)
        self.assertTrue(p["confirm_allowed"], p["findings"])
        with self.assertRaises(ReviewError) as cm:                # 실행 전에는 승인할 수 없다
            self.api.bundle_create({"source": sid, "preset": "quick", "purpose": "approve"})
        self.assertEqual(cm.exception.extra.get("conflict"), "run")
        self.wait(sid)
        ap = self.api.bundle_create({"source": sid, "preset": "quick", "purpose": "approve"})
        self.assertEqual((ap["purpose"], ap["policy"]["unresolved"]), ("approve", []))

    def test_unknown_policy_blocks_run_but_policy_view_shows_cell(self):
        sid = self.upload(edited("rewards", {"rule": "R/z39_rescue/repeat", "item": "ore"}, policy="NO_SUCH_POLICY"),
                          "badpol.xlsx")
        src = self.api.source(sid)
        self.assertFalse(src["ok"])
        self.assertIn(("지급표", "M194", "NO_SUCH_POLICY"), [(e.get("sheet"), e.get("cell"), e.get("value")) for e in src["errors"]])
        p = self.api.policy(sid)
        self.assertFalse(p["run_allowed"])
        self.assertIn(("unknown_policy", "지급표!M194"), [(f["code"], f["cell"]) for f in p["findings"]])
        with self.assertRaises(ReviewError):
            self.api.run({"source": sid, "preset": "quick"})

    def test_old_engine_bundle_is_stale_not_reproduced(self):
        """이전 계산 판(확률이 전승으로 처리되던 wbrun/2 등)의 묶음은 재현 대상이 아니다: 다시 실행을 요구한다."""
        import json
        b = self.api.bundle_create({"source": "ex-expansion", "preset": "quick", "purpose": "review"})
        p = self.api.bundle_dir / f"{b['id']}.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["engine"] = "wbrun/2"
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        again = App(self.dir, workers=1).roadmap.bundle_get(b["id"])
        self.assertTrue(again["stale"])
        self.assertFalse(again["engine_check"]["same"])
        self.assertNotEqual(again["reopen"]["result"], "재현됨")
        self.assertIn("다시 실행", again["reopen"]["result"])

    def test_purpose_validated(self):
        with self.assertRaises(ReviewError) as cm:
            self.api.bundle_create({"source": "ex-expansion", "preset": "quick", "purpose": "publish"})
        self.assertEqual(cm.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
