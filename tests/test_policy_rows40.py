"""40차 D: 엑셀 지급 행에 보상 정책을 적용한다(권장 범위·금지·없는 정책·예외·허용 단계).

원본 복사본을 엑셀 대역 편집기(openpyxl, tools/xledit.py)로 한 칸씩 고쳐 앱과 같은 경로(compile_source)로 읽는다.
기대 셀 위치와 범위는 지시서 40차 §3 D 표와 원본 파일의 칸에서 왔다."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import reward_policy as RP  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from xledit import Book  # noqa: E402

WB = ROOT / "packs" / "workbook"
TODAY = "2026-12-18"


def compile_with(edit, base="last_light_expansion_39.xlsx"):
    b = Book((WB / base).read_bytes())
    edit(b)
    return W.compile_source(b.save())


def codes(r, rule=None, item=None):
    ev = RP.evaluate(r.get("policy_check"), TODAY)
    return [(f["code"], f["cell"]) for f in ev["findings"] if (rule is None or f["rule"] == rule)
            and (item is None or f["item"] == item)]


class RangeRows(unittest.TestCase):
    def test_ore_out_of_range_marked_on_cell_and_rerun(self):
        for q in (3, 20):
            r = compile_with(lambda b: b.update("rewards", {"rule": "R/z39_rescue/repeat", "item": "ore"}, qty=q))
            self.assertFalse(r["errors"], "범위 이탈은 실험을 막지 않는다")
            self.assertIn(("above", "지급표!H194"), codes(r, "R/z39_rescue/repeat", "ore"))
        rec = W.run_sample(r["pack"], "expert_50", "gear_first", 4101, 0, "prob")
        self.assertEqual(rec["earn"].get("ore|R/z39_rescue/repeat", 0), rec["suc"].get("z39_rescue", 0) * 20)

    def test_ap_first_out_of_range(self):
        r = compile_with(lambda b: b.update("rewards", {"rule": "R/z39_rescue/first", "item": "ap"}, qty=99))
        self.assertIn(("above", "지급표!H195"), codes(r, "R/z39_rescue/first", "ap"))

    def test_adjusted_tide_exceeds_n6_without_auto_approval(self):
        r = W.compile_source((WB / "last_light_expansion_39_adjusted.xlsx").read_bytes())
        self.assertIn(("above", "지급표!H155"), codes(r, "R/exp39_003/repeat", "tide_knot"))
        n6 = r["policy_check"]["plans"]["N6"]
        self.assertEqual((n6["min"], n6["max"]), (1, 1), "정책 상한을 올리지 않는다")
        self.assertGreater(RP.evaluate(r["policy_check"], TODAY)["confirm_block"], 0)


class ForbidUnknownException(unittest.TestCase):
    def test_forbid(self):
        r = compile_with(lambda b: b.update("pol_plans", {"key": "N1"}, forbid=True))
        self.assertIn("forbidden", [c for c, _ in codes(r, "R/z39_rescue/repeat", "ore")])

    def test_unknown_policy_blocks_run(self):
        r = compile_with(lambda b: b.update("rewards", {"rule": "R/z39_rescue/repeat", "item": "ore"}, policy="NO_SUCH_POLICY"))
        self.assertIsNone(r["pack"])
        e = [x for x in r["errors"] if "NO_SUCH_POLICY" in x["message"]]
        self.assertTrue(e)
        self.assertEqual(e[0]["cell"], "M194")

    def test_dummy_exception_invalid(self):
        def ed(b):
            b.update("rewards", {"rule": "R/z39_rescue/repeat", "item": "ore"}, qty=20, exception="DUMMY-39")
        cs = [c for c, _ in codes(compile_with(ed), "R/z39_rescue/repeat", "ore")]
        self.assertIn("above", cs)
        self.assertIn("exception_invalid", cs)

    def _exc(self, expires, after=20, link=True, reviewer="검토자A"):
        def ed(b):
            b.append("exceptions", key="EX-T40", target="R/z39_rescue/repeat|ore", base_version="1", before=2, after=after,
                     reason="시험용 허용", reviewer=reviewer, expires=expires)
            b.update("rewards", {"rule": "R/z39_rescue/repeat", "item": "ore"}, qty=20, exception="EX-T40" if link else None)
        return [c for c, _ in codes(compile_with(ed), "R/z39_rescue/repeat", "ore")]

    def test_valid_expired_stale_cancelled_exceptions(self):
        self.assertEqual(self._exc("2099-12-31"), ["exception_ok"])
        self.assertEqual(set(self._exc("2000-01-01")), {"above", "exception_invalid"})        # 만료
        self.assertEqual(set(self._exc("2099-12-31", after=3)), {"above", "exception_invalid"})  # 재편집
        self.assertEqual(set(self._exc("2099-12-31", link=False)), {"above", "exception_invalid"})  # 연결 취소
        self.assertEqual(set(self._exc("2099-12-31", reviewer=None)), {"above", "exception_unapproved"})

    def test_legacy_ex_b2_is_not_approval(self):
        r = W.compile_source((WB / "last_light_expansion_39.xlsx").read_bytes())
        cs = [c for c, _ in codes(r, "R/b_region/first", "alloy_chip")]
        self.assertIn("above", cs)
        self.assertIn("exception_unapproved", cs)


class FirstStage(unittest.TestCase):
    def test_item_first_stage_in_cycle5_conflicts_with_cycle1_payout(self):
        r = compile_with(lambda b: b.update("items", {"key": "ore"}, first_stage="N5-01"))
        hits = [f for f in RP.evaluate(r["policy_check"], TODAY)["findings"] if f["code"] == "stage_conflict"]
        self.assertTrue(hits)
        self.assertTrue(all(f["item"] == "ore" and f["cell"] == "품목!K9" for f in hits))

    def test_intro_stage_move_only_does_not_change_verdict(self):
        base = compile_with(lambda b: None)
        moved = compile_with(lambda b: b.update("contents", {"key": "z39_rescue"}, stage="N5-01"))
        self.assertEqual(codes(base), codes(moved))


if __name__ == "__main__":
    unittest.main()
