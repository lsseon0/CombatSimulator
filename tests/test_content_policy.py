"""37차: 콘텐츠별 보상 정책(정책 기준 · 현재 지급량 · 변경 계획 분리).

수치 기대값은 문서(CLAUDE-37 §7)의 회귀 기준이다. 엔진·화면은 이 ID나 숫자를 조건문으로 갖지 않고, 시드 JSON과 팩에서 계산한다.
"""
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from growthsim import content_policy as cp
from growthsim.pack import load_pack
from growthsim.web import workbench as wb
from growthsim.web.app import App
from growthsim.web.review_api import ReviewError

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "packs" / "policy" / "last_light_content.json"
PACK = ROOT / "packs" / "last_light.json"
A_OVERLAY = ROOT / "packs" / "overlays" / "last_light" / "A.json"
WAGON, CHAIN, GATE, BOSS = "x26_r2_wagon", "x26_r2_chain", "s06_upper", "b_region"
WK = "R/x26_r2_wagon/repeat|alloy_chip"
BK = "R/b_region/first|alloy_chip"


def _pack():
    return load_pack(PACK)


def _doc(pack=None):
    pack = pack or _pack()
    return cp.validate(cp.from_seed(json.loads(SEED.read_text(encoding="utf-8")), pack), pack)


class SeedCounts(unittest.TestCase):
    """§7-1: 6유형·27계획·43활동·75규칙(성공 43·첫 성공 22·회차 첫 성공 10)·수령 13. 주요 범위 밖은 초소장 격파 하나."""

    @classmethod
    def setUpClass(cls):
        cls.pack = _pack()
        cls.doc = _doc(cls.pack)
        cls.ov = cp.overview(cls.doc, cls.pack)

    def test_counts(self):
        o = self.ov
        self.assertEqual((o["types"], o["plans"], o["contents"], o["linked_contents"], o["rules"], o["claims"]),
                         (6, 27, 43, 43, 75, 13))
        self.assertEqual(o["rules_by_when"], {"success": 43, "first_success": 22, "cycle_first_success": 10})
        self.assertEqual(o["unlinked"], [])

    def test_seed_ids_match_pack(self):
        seed = json.loads(SEED.read_text(encoding="utf-8"))
        ids = {c for p in seed["plans"] for c in p["ids"]}
        self.assertEqual(ids, set(self.pack["contents"]))
        self.assertEqual([w for w in self.doc.get("_warnings", []) if "모르는" in w["message"]], [])

    def test_only_boss_region_out_of_main_range(self):
        out = self.ov["out_of_range"]
        self.assertEqual([(r["content"], r["item"], r["current"]) for r in out], [(BOSS, "alloy_chip", 2)])
        # 주요 범위(계획 줄)와 확장 점검(계획 밖 품목)을 따로 센다
        self.assertIsInstance(self.ov["extra_checks"], list)

    def test_aliases_and_check_mode(self):
        t = self.doc["types"]
        self.assertIn("임무", t["mission"]["aliases"])
        self.assertIn("반복 도전", t["endgame"]["aliases"])
        self.assertTrue(all(x["check"]["mode"] == "manual" for x in t.values()))   # 문구 목표는 직접 검토로 시작


class WagonGuide(unittest.TestCase):
    """§1·§7-2: 광차 호송 — 목적·권장량부터, 계획만 바꾸면 원본·해시는 그대로."""

    @classmethod
    def setUpClass(cls):
        cls.pack = _pack()
        cls.doc = _doc(cls.pack)

    def test_first_line_and_amounts(self):
        g = cp.guide(self.doc, self.pack, WAGON)
        self.assertEqual(g["summary"]["head"], "반복 미션 / 첫 장비 / 잿빛 선별장 / 첫 설계도 확보(P05) 후")
        ln = next(x for x in g["lines"] if x["key"] == WK)
        self.assertEqual((ln["current"], ln["criterion"]["min"], ln["criterion"]["max"], ln["planned"]), (1, 1, 1, 1))
        self.assertEqual(ln["growth"]["cost"], 2)
        self.assertEqual(ln["growth"]["runs_current"], 2)
        self.assertEqual(g["summary"]["diff"], "권장 범위 안")

    def test_plan_two(self):
        sha0 = cp.pack_sha(self.pack)
        g = cp.guide(self.doc, self.pack, WAGON, {WAGON: {WK: 2}})
        self.assertEqual(g["summary"]["diff"], "권장량보다 1개 많음 · 2회 → 1회")
        ln = next(x for x in g["lines"] if x["key"] == WK)
        self.assertEqual((ln["current"], ln["planned"], ln["status"]), (1, 2, "above"))
        cur, plan = g["payout"]["current"], g["payout"]["planned"]
        self.assertEqual((cur["cumulative"][1]["alloy_chip"], plan["cumulative"][1]["alloy_chip"]), (2, 4))
        for k in ("ore", "hanner"):                                   # 다른 보상(철광석·골드)은 그대로
            self.assertEqual(cur["repeat"].get(k), plan["repeat"].get(k))
        self.assertEqual((plan["repeat"]["ore"], plan["repeat"]["hanner"]), (3, 2))
        self.assertEqual(cp.pack_sha(self.pack), sha0)                 # 원본 팩 불변

    def test_criterion_only_change_keeps_amounts(self):
        doc = json.loads(json.dumps(cp.strip(self.doc)))
        for p in doc["plans"]:
            if WAGON in p["contents"]:
                p["lines"][0]["max"] = 3
        doc = cp.validate(doc, self.pack)
        sha0 = cp.pack_sha(self.pack)
        g = cp.guide(doc, self.pack, WAGON)
        ln = next(x for x in g["lines"] if x["key"] == WK)
        self.assertEqual((ln["current"], ln["planned"]), (1, 1))
        self.assertEqual(g["changed"], [])
        self.assertEqual(cp.pack_sha(self.pack), sha0)


class Payouts(unittest.TestCase):
    """§5·§7-3·§7-4: 계정 첫·같은 회차 반복·다음 회차 첫, 아이템 중복 없음, 초소장 계획 1·0."""

    @classmethod
    def setUpClass(cls):
        cls.pack = _pack()

    def test_chain_three_runs(self):
        p = cp.payout(self.pack, CHAIN, runs=3)
        self.assertEqual({k: p["cumulative"][2].get(k) for k in ("ore", "hanner")}, {"ore": 7, "hanner": 3})

    def test_gate_ap(self):
        p = cp.payout(self.pack, GATE)
        self.assertEqual((p["first"].get("ap", 0), p["repeat"].get("ap", 0), p["next_cycle_first"].get("ap", 0)), (3, 0, 1))

    def test_boss_does_not_duplicate_owned_blueprint(self):
        self.assertIn("bp_t1", cp.payout(self.pack, BOSS)["first_items"])
        self.assertNotIn("bp_t1", cp.payout(self.pack, BOSS, owned={"bp_t1"})["first_items"])

    def test_boss_plan_one(self):
        patch, newp, changed, errs = cp.plan_patch(self.pack, self.pack, {BOSS: {BK: 1}})
        self.assertEqual(errs, [])
        self.assertEqual(patch, {"reward_rules": {"R/b_region/first": {"grant": {"alloy_chip": 1}}}})
        p = cp.payout(newp, BOSS)
        self.assertEqual((p["first"].get("alloy_chip", 0), p["repeat"].get("alloy_chip", 0), p["next_cycle_first"].get("alloy_chip", 0)), (1, 0, 0))
        r = newp["reward_rules"]["R/b_region/first"]
        self.assertEqual(r["grant"].get("ap"), 1)
        self.assertIn("bp_t1", r.get("items", []))
        self.assertNotIn("R/b_region/cycle", newp["reward_rules"])      # 회차 첫 성공 규칙을 만들지 않음

    def test_boss_plan_zero_equals_A(self):
        _, newp, _, errs = cp.plan_patch(self.pack, self.pack, {BOSS: {BK: 0}})
        self.assertEqual(errs, [])
        self.assertNotIn("alloy_chip", newp["reward_rules"]["R/b_region/first"]["grant"])
        self.assertEqual(cp.pack_sha(newp), cp.pack_sha(load_pack(PACK, overlays=[A_OVERLAY])))

    def test_blank_keeps_zero_removes_and_idempotent(self):
        p1, _, _ = cp.apply_quantities(self.pack, {BOSS: {BK: None}})
        self.assertEqual(cp.pack_sha(p1), cp.pack_sha(self.pack))
        p2, _, _ = cp.apply_quantities(self.pack, {BOSS: {BK: 1}})
        p3, _, _ = cp.apply_quantities(p2, {BOSS: {BK: 1}})
        self.assertEqual(cp.pack_sha(p2), cp.pack_sha(p3))             # 두 번 반영해도 같은 결과(중복 지급 없음)

    def test_bad_quantities(self):
        for bad in (-1, 1.5, "x"):
            _, _, errs = cp.apply_quantities(self.pack, {BOSS: {BK: bad}})
            self.assertTrue(errs, bad)

    def test_min_over_max_rejected(self):
        doc = cp.strip(_doc(self.pack))
        doc["plans"][0]["lines"][0].update({"min": 3, "max": 1})
        with self.assertRaises(cp.PolicyError):
            cp.validate(doc, self.pack)

    def test_precedence_exception_over_plan(self):
        doc = cp.strip(_doc(self.pack))
        doc["exceptions"] = [{"id": "X1", "content": BOSS, "item": "alloy_chip", "when": "first_success", "min": 0, "max": 2,
                              "reason": "보스 첫 승리 체감", "status": "approved", "review_at": "2099-01-01"}]
        g = cp.guide(cp.validate(doc, self.pack), self.pack, BOSS, today="2026-12-14")
        ln = next(x for x in g["lines"] if x["key"] == BK)
        self.assertEqual((ln["status"], ln["criterion"]["source"]), ("in", "승인된 예외"))
        self.assertEqual(ln["criterion"]["original"]["max"], 1)          # 원래 기준과 이탈을 계속 보여 줌
        self.assertEqual(ln["chain"][0]["level"], "exception")
        doc["exceptions"][0]["status"] = "requested"                       # 승인 전 예외는 기준을 바꾸지 않음
        g2 = cp.guide(cp.validate(doc, self.pack), self.pack, BOSS, today="2026-12-14")
        self.assertEqual(next(x for x in g2["lines"] if x["key"] == BK)["status"], "above")

    def test_unlinked_vs_no_plan(self):
        # 새 콘텐츠(정책 유형에 없는 종류) → 정책 미연결. 연결됐지만 계획 줄이 없는 품목 → 계획 없음.
        pk = json.loads(json.dumps(self.pack))
        pk["contents"]["new_event"] = dict(pk["contents"][WAGON], name="새 이벤트", kind="event")
        pk["reward_rules"]["R/new_event/repeat"] = {"content": "new_event", "when": "success", "grant": {"ore": 1}}
        g = cp.guide(_doc(self.pack), pk, "new_event")
        self.assertFalse(g["linked"])
        self.assertEqual([x["status"] for x in g["lines"]], ["unlinked"])
        self.assertEqual(g["summary"]["head"].split(" / ")[0], "정책 미연결")
        g2 = cp.guide(_doc(self.pack), self.pack, WAGON)
        self.assertTrue(any(x["status"] == "no_plan" for x in g2["lines"]))   # 광석·골드: 연결됐지만 계획 줄 없음


class OldTableFixed(unittest.TestCase):
    """§2: 지급 내역 확장 열이 비지 않고, 회차 첫 성공을 반복과 섞지 않는다. 기존 CSV 열·순서는 유지."""

    def test_extended_fields(self):
        rows = wb.policy_table(_pack())
        keys = [k for k, _ in wb.WB_COLUMNS if k != "change"]
        blank = [(r["currency"], k) for r in rows for k in keys if str(r.get(k, "")).strip() == ""]
        self.assertEqual(blank, [])
        self.assertTrue(any("회차 첫 성공" in str(r.get("trigger", "")) or "회차 첫 성공" in str(r.get("kind", "")) for r in rows))


class PolicyStore(unittest.TestCase):
    """§3·§6: 예시 읽기 전용 → 사본, 사유·409, 확정 고정, 수량 계획·변경안(중복 없음), 내보내기·가져오기."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.tmp.name), workers=1)
        self.P = self.app.cpolicy

    def tearDown(self):
        self.tmp.cleanup()

    def _copy(self):
        ex = self.P.list_docs("last_light")[0]
        self.assertTrue(ex["example"])
        pl = self.P.doc_payload(ex["id"], "last_light")
        self.assertTrue(pl["readonly"])
        return self.P.save_doc({"study": "last_light", "id": ex["id"], "doc": pl["doc"], "by": "기획A"})

    def test_copy_reason_conflict_final(self):
        s = self._copy()
        pid, doc = s["doc"]["id"], s["doc"]
        self.assertTrue(doc["title"].endswith("(사본)"))
        doc["types"]["mission"]["goal"] = "바뀐 목표"
        with self.assertRaises(ReviewError) as e:
            self.P.save_doc({"study": "last_light", "id": pid, "doc": doc, "base_revision": 1})
        self.assertEqual(e.exception.status, 400)
        s2 = self.P.save_doc({"study": "last_light", "id": pid, "doc": doc, "base_revision": 1, "reason": "목표 수정"})
        self.assertEqual(s2["revision"], 2)
        with self.assertRaises(ReviewError) as e:
            self.P.save_doc({"study": "last_light", "id": pid, "doc": doc, "base_revision": 1, "reason": "늦은 저장"})
        self.assertEqual((e.exception.status, e.exception.extra["current_revision"]), (409, 2))
        with self.assertRaises(ReviewError):
            self.P.set_state({"study": "last_light", "id": pid, "state": "final", "base_revision": 2, "by": "리뷰B"})   # 초안 → 확정 불가
        r = self.P.set_state({"study": "last_light", "id": pid, "state": "review", "base_revision": 2, "by": "기획A"})
        f = self.P.set_state({"study": "last_light", "id": pid, "state": "final", "base_revision": r["revision"], "by": "리뷰B"})
        self.assertEqual(f["doc"]["review"]["state"], "final")
        n = self.P.save_doc({"study": "last_light", "id": pid, "doc": f["doc"], "base_revision": f["revision"], "reason": "다음 판"})
        self.assertEqual(n["doc"]["review"]["state"], "draft")
        self.assertNotEqual(n["doc"]["version"], f["doc"]["version"])
        self.assertTrue(self.P.diff(pid, "last_light", 1, n["revision"])["changes"])

    def test_policy_change_does_not_change_amounts(self):
        s = self._copy()
        doc = s["doc"]
        for p in doc["plans"]:
            if BOSS in p["contents"]:
                p["lines"][0]["max"] = 2
        imp = self.P.impact({"study": "last_light", "policy": s["doc"]["id"], "doc": doc})
        self.assertIn("자동으로 바꾸지 않습니다", imp["note"])
        g = self.P.guide({"study": "last_light", "policy": s["doc"]["id"], "content": BOSS})
        self.assertEqual(next(x for x in g["lines"] if x["key"] == BK)["current"], 2)

    def test_qplan_draft_idempotent_and_validated(self):
        s = self._copy()
        pid = s["doc"]["id"]
        for bad in (-1, 1.5):
            with self.assertRaises(ReviewError):
                self.P.save_qplan({"study": "last_light", "policy": pid, "quantities": {BOSS: {BK: bad}}})
        q = self.P.save_qplan({"study": "last_light", "policy": pid, "quantities": {BOSS: {BK: 1}}, "name": "ONE"})
        d1 = self.P.make_draft({"study": "last_light", "policy": pid, "qplan": q["id"]})
        d2 = self.P.make_draft({"study": "last_light", "policy": pid, "qplan": q["id"]})
        self.assertFalse(d1["reused"])
        self.assertTrue(d2["reused"])
        self.assertEqual(d1["draft"], d2["draft"])
        self.assertEqual(d1["patch"], {"reward_rules": {"R/b_region/first": {"grant": {"alloy_chip": 1}}}})
        # 정책만 바꾼 계획(수량 변경 없음)은 변경안을 만들지 않는다
        q0 = self.P.save_qplan({"study": "last_light", "policy": pid, "quantities": {}, "name": "빈 계획"})
        with self.assertRaises(ReviewError):
            self.P.make_draft({"study": "last_light", "policy": pid, "qplan": q0["id"]})

    def test_exports_and_import(self):
        s = self._copy()
        pid = s["doc"]["id"]
        csv_text = self.P.export({"study": "last_light", "policy": pid}, "csv")
        if isinstance(csv_text, bytes):
            csv_text = csv_text.decode("utf-8")
        self.assertTrue(csv_text.startswith("﻿콘텐츠 ID"))
        rows = list(csv.reader(io.StringIO(csv_text.lstrip("﻿"))))
        self.assertTrue(all(not str(c).startswith(("=", "+", "-", "@")) or str(c).startswith("'") for r in rows[1:] for c in r if c))
        html = self.P.export({"study": "last_light", "policy": pid}, "html")
        html = html.decode("utf-8") if isinstance(html, bytes) else html
        self.assertIn("읽기 전용 공유본", html)
        self.assertNotIn("<script", html.lower())
        js = self.P.export({"study": "last_light", "policy": pid}, "json")
        js = json.loads(js) if isinstance(js, (str, bytes)) else js
        j = json.dumps(js, ensure_ascii=False)
        self.assertEqual(len(js["pack"]["sha256"]), 64)
        dry = self.P.import_doc({"study": "last_light", "data": j})
        self.assertTrue(dry["ok"])
        self.assertTrue(dry["conflicts"])
        self.assertIsNone(dry["saved"])
        ok = self.P.import_doc({"study": "last_light", "data": j, "confirm": True})
        self.assertNotEqual(ok["saved"], pid)
        bad = self.P.import_doc({"study": "last_light", "data": json.dumps({"format": "content-policy/1", "types": "x"})})
        self.assertFalse(bad["ok"])

    def test_html_escaping(self):
        s = self._copy()
        doc = s["doc"]
        doc["types"]["mission"]["goal"] = "<img src=x onerror=alert(1)>"
        s2 = self.P.save_doc({"study": "last_light", "id": doc["id"], "doc": doc, "base_revision": 1, "reason": "<b>사유</b>"})
        html = self.P.export({"study": "last_light", "policy": s2["doc"]["id"]}, "html")
        html = html.decode("utf-8") if isinstance(html, bytes) else html
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;img", html)


if __name__ == "__main__":
    unittest.main()
