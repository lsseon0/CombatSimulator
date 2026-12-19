"""40차 I: 입력 비교와 로드맵 품질.

재현(시작판 8c037cf): 성장목표!S5(G0 마감) 150→90을 바꿔도 비교 화면의 입력 차이가 []였다(콘텐츠·지급량·비용·성장·품목만 봤다).
기대 칸과 개수는 지시서 40차 §4 I(목표 연결 19 · 전부 빈 단계 18 · 319→100→31 역행 · L23 이름 80분/계획 135분)와 원본에서 왔다."""
import base64
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import roadmap_plan as RPL  # noqa: E402
from growthsim import source_diff as SD  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from xledit import Book  # noqa: E402

SRC = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


def edited(fn):
    b = Book(SRC.read_bytes())
    fn(b)
    return b.save()


def diff(data):
    base = SRC.read_bytes()
    c = W.combat_for(W.read_info(base))
    return SD.diff_sources(base, data, c, c)


class InputDiff(unittest.TestCase):
    def test_goal_deadline_s5(self):
        d = diff(edited(lambda b: b.update("goals", {"key": "G0"}, deadline=90)))
        self.assertEqual([(r["what"], r["cell"], r["a"], r["b"]) for r in d["rows"]], [("수정", "성장목표!S5", 150, 90)])

    def test_same_file_and_row_order_only(self):
        self.assertEqual(diff(SRC.read_bytes())["total"], 0)
        d = diff(edited(lambda b: b.update("contents", {"key": "z39_rescue"}, order=999)))
        self.assertEqual(d["total"], 0, "정렬용 순서 열만 바꾼 것은 입력 차이가 아니다")

    def test_policy_exception_alloc_cost_changes(self):
        def ed(b):
            b.update("pol_plans", {"key": "N1"}, max=3)
            b.update("exceptions", {"key": "EX-B2"}, reviewer="kim")
            b.update("alloc", {"bundle": "G80+G80X", "item": "ore", "supplier": "z39_rescue"}, reserve=5)
            b.update("costs", {"growth": "t1_craft", "item": "ore"}, qty=8)
        d = diff(edited(ed))
        got = {(r["table"], r.get("field")) for r in d["rows"]}
        for want in {("정책계획", "최대"), ("예외변경", "검토자"), ("배분계획", "예비량"), ("성장비용", "수량")}:
            self.assertIn(want, got)

    def test_condition_and_claim_changes(self):
        def ed(b):
            rows = [r for r in b.rows("conditions")]
            row, v = rows[0]
            b.update("conditions", {k: v[k] for k in ("owner", "owner_key", "field", "seq")}, value=(v.get("value") or 0) + 1)
        d = diff(edited(ed))
        self.assertTrue(any(r["table"] == "조건" and r["what"] == "수정" for r in d["rows"]), d["rows"][:3])

    def test_payout_moved(self):
        def ed(b):
            b.update("rewards", {"rule": "R/z39_rescue/first", "item": "ap"}, rule="R/z39_rescue/first2")
        d = diff(edited(ed))
        self.assertIn("지급처 이동", [r["what"] for r in d["rows"]])

    def test_web_compare_uses_full_diff(self):
        dd = tempfile.mkdtemp(prefix="in40-")
        try:
            api = App(dd, workers=1).roadmap
            data = edited(lambda b: b.update("goals", {"key": "G0"}, deadline=90))
            sid = api.upload({"data": base64.b64encode(data).decode(), "name": "s5.xlsx"})["source"]["id"]
            d = api.diff("ex-expansion", sid)
            self.assertEqual([r["cell"] for r in d["rows"]], ["성장목표!S5"])
        finally:
            shutil.rmtree(dd, ignore_errors=True)


class Quality(unittest.TestCase):
    def test_roadmap_quality(self):
        r = W.compile_source(SRC.read_bytes())
        q = RPL.roadmap_quality(r["pack"], r["roadmap"])
        self.assertEqual((q["total"], q["linked"], q["empty"]), (96, 19, 18))
        by = {s["key"]: s for s in q["stages"]}
        self.assertEqual([i["code"] for i in by["L04"]["issues"]], ["regress"])
        self.assertEqual((by["L04"]["issues"][0]["prev_minutes"], by["L04"]["planned_minutes"]), (319, 100))
        self.assertEqual(by["L05"]["planned_minutes"], 31)
        self.assertIn("regress", [i["code"] for i in by["L05"]["issues"]])
        l23 = by["L23"]
        self.assertEqual(l23["planned_minutes"], 135)
        self.assertEqual([i["name_minutes"] for i in l23["issues"] if i["code"] == "name_conflict"], [[80]])
        self.assertEqual({d["goal"]: d["value"] for d in l23["deadlines"]}["G80"], 80, "마감은 계획 시간과 따로")

    def test_intro_stage_move_does_not_change_unlock(self):
        a = W.compile_source(SRC.read_bytes())
        b = W.compile_source(edited(lambda bk: bk.update("contents", {"key": "z39_rescue"}, stage="L05")))
        self.assertEqual(a["pack"]["contents"]["z39_rescue"]["unlock"], b["pack"]["contents"]["z39_rescue"]["unlock"])


if __name__ == "__main__":
    unittest.main()
