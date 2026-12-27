"""45차 원본 보상 정책 양방향 편집(T12~T18). 엑셀 편집은 제품과 다른 구현(openpyxl)으로 만든다.

기대값은 이 파일의 상수(원본 엑셀 F2 = 3~4, 지급표 광맥 정찰 철광석 4)와 파일을 직접 읽은 값으로만 둔다.
"""
import base64
import io
import json
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

import openpyxl

from growthsim import source_policy as SP
from growthsim.web.app import App
from growthsim.web.review_api import ReviewError

SRC = "ex-economy"
XLSX = Path(__file__).resolve().parents[1] / "packs" / "workbook" / "last_light_economy_41.xlsx"


def b64(data):
    return base64.b64encode(data).decode()


def xl_edit(data, edits):
    """openpyxl로 연 뒤 (시트, 키 열 값, 머리글 이름) → 값 고치기. 머리글은 4행(원본 서식)."""
    wb = openpyxl.load_workbook(io.BytesIO(data))
    for sheet, key, header, value in edits:
        ws = wb[sheet]
        hdr = {str(c.value).strip(): c.column for c in ws[4] if c.value is not None}
        col = hdr[header]
        for row in ws.iter_rows(min_row=5):
            if row[0].value is not None and str(row[0].value) == key:
                ws.cell(row=row[0].row, column=col, value=value)
                break
        else:
            raise AssertionError(f"{sheet} {key} 없음")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def xl_read(data, sheet, key, header):
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb[sheet]
    hdr = {str(c.value).strip(): c.column for c in ws[4] if c.value is not None}
    for row in ws.iter_rows(min_row=5):
        if row[0].value is not None and str(row[0].value) == key:
            return ws.cell(row=row[0].row, column=hdr[header]).value
    return None


def reward_qty(data, rule, item):
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb["지급표"]
    hdr = {str(c.value).strip(): c.column for c in ws[4] if c.value is not None}
    for row in ws.iter_rows(min_row=5):
        if row[0].value == rule and ws.cell(row=row[0].row, column=hdr["품목"]).value == item:
            return ws.cell(row=row[0].row, column=hdr["수량"]).value
    return None


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sp45-")
        self.app = App(self.dir, workers=1)
        self.sp = self.app.srcpolicy

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def f2(self, version=None):
        return self.sp.view(SRC, version)["tables"]["pol_plans"]["F2"]


class T13WebEdit(Base):
    def test_web_edit_export_keeps_payout_and_other_sheets(self):
        before = XLSX.read_bytes()
        v1 = self.sp.history(SRC)["latest"]
        self.assertEqual((self.f2()["min"], self.f2()["max"]), (3, 4))
        r = self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max", "value": 5}],
                               "reason": "철광석 상한 완화", "author": "기획A"})
        self.assertEqual(r["version"], v1 + 1)
        # 다시 열기(새 App = 서버 재시작)
        app2 = App(self.dir, workers=1)
        self.assertEqual(app2.srcpolicy.view(SRC)["tables"]["pol_plans"]["F2"]["max"], 5)
        out, name = app2.srcpolicy.export(SRC)
        self.assertIn("초안", name)
        self.assertEqual((xl_read(out, "정책계획", "F2", "최소"), xl_read(out, "정책계획", "F2", "최대")), (3, 5))
        self.assertEqual(reward_qty(out, "R/f_ore/repeat", "ore"), 4, "지급표 수량이 바뀜")
        d = SP.zip_diff(before, out)
        sheet_files = [n for n in d["changed"] if n.startswith("xl/worksheets/")]
        self.assertEqual(len(sheet_files), 1, d)                      # 정책계획 시트 하나만
        self.assertTrue(set(d["changed"]) <= {sheet_files[0], "[Content_Types].xml", "_rels/.rels"}, d)
        self.assertEqual(d["added"], ["docProps/custom.xml"])
        self.assertEqual(d["removed"], [])
        self.assertEqual(XLSX.read_bytes(), before, "원본 파일이 바뀜")
        # 목록·검증 규칙(정책계획 시트 안의 dataValidations) 유지
        with zipfile.ZipFile(io.BytesIO(out)) as z, zipfile.ZipFile(io.BytesIO(before)) as z0:
            a, b = z0.read(sheet_files[0]).decode(), z.read(sheet_files[0]).decode()
        import re
        self.assertEqual(re.findall(r"<dataValidations.*?</dataValidations>", a, re.S),
                         re.findall(r"<dataValidations.*?</dataValidations>", b, re.S))
        self.assertEqual(re.findall(r"<cols>.*?</cols>", a), re.findall(r"<cols>.*?</cols>", b))
        props = SP.read_props(out)
        self.assertEqual((props["project"], props["version"], props["state"]), (SRC, str(v1 + 1), "draft"))
        # 다른 구현(openpyxl)으로도 열린다
        openpyxl.load_workbook(io.BytesIO(out))


class T14ExcelEdit(Base):
    def test_excel_roundtrip_only_policy_changes(self):
        v1 = self.sp.history(SRC)["latest"]
        out, _ = self.sp.export(SRC)
        g0 = self.sp.view(SRC)["tables"]["pol_stages"]
        sk = sorted(g0)[0]
        edited = xl_edit(out, [("정책단계", sk, "목표", "엑셀에서 바꾼 단계 목표"),
                               ("정책계획", "F2", "근거", "엑셀에서 바꾼 근거"),
                               ("지급표", "R/f_ore/repeat", "수량", 9)])      # 지급표 첫 행(xp) 수량 — 비정책
        p = self.sp.import_preview(SRC, {"data": b64(edited), "name": "고친 파일.xlsx"})
        self.assertTrue(p["base_known"], p["reasons"])
        ids = {i["id"]: i for i in p["items"]}
        self.assertEqual(set(ids), {f"pol_stages|{sk}|goal", "pol_plans|F2|note"})
        self.assertTrue(all(i["kind"] == "excel" for i in ids.values()))
        self.assertTrue(any(n["table"] == "rewards" for n in p["nonpolicy"]), p["nonpolicy"])
        # 하나만 골라 반영
        r = self.sp.import_apply(SRC, {"preview": p["preview"], "current_version": p["current_version"],
                                       "choices": {"pol_plans|F2|note": "excel"}})
        v = self.sp.view(SRC)
        self.assertEqual(v["tables"]["pol_plans"]["F2"]["note"], "엑셀에서 바꾼 근거")
        self.assertEqual(v["tables"]["pol_stages"][sk]["goal"], g0[sk]["goal"], "고르지 않은 변경이 반영됨")
        out2, _ = self.sp.export(SRC)
        self.assertEqual(xl_read(out2, "정책계획", "F2", "근거"), "엑셀에서 바꾼 근거")
        self.assertEqual(reward_qty(out2, "R/f_ore/repeat", "xp"), 12, "지급표 별도 변경이 반영됨")
        self.assertEqual(len(v["tables"]["pol_plans"]), 133)
        # 같은 파일을 다시 올려도 행이 늘지 않는다
        p2 = self.sp.import_preview(SRC, {"data": b64(edited), "name": "고친 파일.xlsx"})
        self.assertFalse([i for i in p2["items"] if i["kind"] in ("row_add",)])
        self.assertEqual(r["version"], v1 + 1)
        self.assertEqual(len(self.sp.view(SRC)["tables"]["pol_plans"]), 133)


class T15Concurrent(Base):
    def test_4_5_6_conflict_and_stale_save(self):
        v1 = self.sp.history(SRC)["latest"]
        out_v1, _ = self.sp.export(SRC)
        self.sp.save(SRC, {"base_version": v1, "edits": [
            {"table": "pol_plans", "key": "F2", "field": "max", "value": 5},
            {"table": "pol_plans", "key": "F2", "field": "goal", "value": "웹에서 바꾼 목표"}]})
        edited = xl_edit(out_v1, [("정책계획", "F2", "최대", 6), ("정책계획", "F2", "근거", "엑셀 근거")])
        p = self.sp.import_preview(SRC, {"data": b64(edited)})
        c = next(i for i in p["items"] if i["id"] == "pol_plans|F2|max")
        self.assertEqual((c["kind"], c["base"], c["web"], c["excel"]), ("conflict", 4, 5, 6))
        self.assertIsNone(c["default"])
        # 충돌을 고르지 않으면 저장하지 않음
        with self.assertRaises(ReviewError) as e:
            self.sp.import_apply(SRC, {"preview": p["preview"], "current_version": p["current_version"],
                                       "choices": {"pol_plans|F2|note": "excel"}})
        self.assertEqual(e.exception.status, 400)
        # 비교 도중 다른 탭이 저장 → 늦은 반영은 409, 기존 판 그대로
        latest = self.sp.history(SRC)["latest"]
        self.sp.save(SRC, {"base_version": latest, "edits": [{"table": "pol_plans", "key": "S1", "field": "note",
                                                              "value": "다른 탭"}]})
        n_before = self.sp.history(SRC)["latest"]
        choices = {"pol_plans|F2|max": "excel", "pol_plans|F2|note": "excel"}
        with self.assertRaises(ReviewError) as e:
            self.sp.import_apply(SRC, {"preview": p["preview"], "current_version": p["current_version"],
                                       "choices": choices})
        self.assertEqual(e.exception.status, 409)
        self.assertEqual(self.sp.history(SRC)["latest"], n_before)
        # 다시 비교해 엑셀 6 선택 → 다른 칸(웹 목표·다른 탭 근거)은 유지
        p = self.sp.import_preview(SRC, {"data": b64(edited)})
        self.sp.import_apply(SRC, {"preview": p["preview"], "current_version": p["current_version"], "choices": choices})
        f2 = self.f2()
        self.assertEqual((f2["min"], f2["max"], f2["goal"], f2["note"]), (3, 6, "웹에서 바꾼 목표", "엑셀 근거"))
        self.assertEqual(self.sp.view(SRC)["tables"]["pol_plans"]["S1"]["note"], "다른 탭")
        h = self.sp.history(SRC)
        rec = self.sp._read(SRC, h["latest"])
        self.assertEqual(rec["import"]["conflicts"][0]["base"], 4)
        self.assertEqual((rec["import"]["conflicts"][0]["web"], rec["import"]["conflicts"][0]["excel"]), (5, 6))
        # 지급표는 그대로 4
        out, _ = self.sp.export(SRC)
        self.assertEqual(reward_qty(out, "R/f_ore/repeat", "ore"), 4)

    def test_stale_web_save_keeps_old_version(self):
        v1 = self.sp.history(SRC)["latest"]
        self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max", "value": 5}]})
        with self.assertRaises(ReviewError) as e:
            self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max",
                                                               "value": 6}]})
        self.assertEqual(e.exception.status, 409)
        self.assertEqual(self.f2()["max"], 5)


class T16Missing(Base):
    def test_web_doc_27_vs_excel_133(self):
        docs = self.app.cpolicy.list_docs("last_light")
        ex = next(d for d in docs if d.get("example"))
        p = self.sp.import_preview(SRC, {"kind": "webdoc", "doc": ex["id"], "study": "last_light"})
        self.assertFalse(p["base_known"])
        self.assertTrue(any("다른 게임" in r for r in p["reasons"]), p["reasons"])
        self.assertTrue(all(i["default"] is None for i in p["items"]), "기준 불명인데 자동 선택")
        self.assertEqual(p["unchanged_keys"]["pol_plans"], 106)
        self.assertFalse([i for i in p["items"] if i["kind"] in ("row_delete", "web_delete", "both_deleted")])
        # 아무것도 고르지 않으면 저장하지 않는다
        with self.assertRaises(ReviewError):
            self.sp.import_apply(SRC, {"preview": p["preview"], "current_version": p["current_version"], "choices": {}})
        self.assertEqual(len(self.sp.view(SRC)["tables"]["pol_plans"]), 133)

    def test_reordered_multi_item_no_base_and_delete_conflict(self):
        v1 = self.sp.history(SRC)["latest"]
        out, _ = self.sp.export(SRC)
        # 행 순서 뒤집기(키·값은 그대로) — openpyxl로 정책계획 5행 이후를 거꾸로
        wb = openpyxl.load_workbook(io.BytesIO(out))
        ws = wb["정책계획"]
        rows = [[c.value for c in r] for r in ws.iter_rows(min_row=5, max_row=ws.max_row) if r[0].value is not None]
        for i, vals in enumerate(reversed(rows)):
            for j, v in enumerate(vals):
                ws.cell(row=5 + i, column=1 + j, value=v)
        buf = io.BytesIO()
        wb.save(buf)
        p = self.sp.import_preview(SRC, {"data": b64(buf.getvalue())})
        self.assertEqual(p["items"], [], "행 순서만 바꿨는데 변경으로 봄")
        # 복수 품목(대상 콘텐츠 목록) 변경은 칸 하나로
        k = next(k for k, r in self.sp.view(SRC)["tables"]["pol_plans"].items() if len(r.get("ids") or []) >= 3)
        ids = self.sp.view(SRC)["tables"]["pol_plans"][k]["ids"]
        e2 = xl_edit(out, [("정책계획", k, "대상 콘텐츠", ", ".join(ids[:-1]))])
        p = self.sp.import_preview(SRC, {"data": b64(e2)})
        self.assertEqual([i["id"] for i in p["items"]], [f"pol_plans|{k}|ids"])
        # 판 정보 없는 파일(원본 그대로 + 한 칸) → 기준 불명, 자동 선택 없음
        e3 = xl_edit(XLSX.read_bytes(), [("정책계획", "F2", "최대", 7)])
        p = self.sp.import_preview(SRC, {"data": b64(e3)})
        self.assertFalse(p["base_known"])
        self.assertEqual([(i["id"], i["default"]) for i in p["items"]], [("pol_plans|F2|max", None)])
        # 웹 삭제 vs 엑셀 수정 → 확인 필요(웹에서 새로 만든 참조 없는 행 ZX1로 시험)
        r = self.sp.save(SRC, {"base_version": v1, "add": [{"table": "pol_plans", "row": {
            "key": "ZX1", "kind": "field", "region": "r2", "focus": "ore", "when": "success", "min": 1, "max": 2,
            "note": "새 계획"}}]})
        out2, _ = self.sp.export(SRC)
        self.assertEqual(xl_read(out2, "정책계획", "ZX1", "근거"), "새 계획")
        self.sp.save(SRC, {"base_version": r["version"], "delete": [{"table": "pol_plans", "key": "ZX1"}]})
        out3, _ = self.sp.export(SRC)
        self.assertIsNone(xl_read(out3, "정책계획", "ZX1", "근거"), "지운 행이 내보낸 파일에 남음")
        e4 = xl_edit(out2, [("정책계획", "ZX1", "근거", "엑셀에서 고침")])
        p = self.sp.import_preview(SRC, {"data": b64(e4)})
        it = next(i for i in p["items"] if i["key"] == "ZX1")
        self.assertEqual((it["kind"], it["default"]), ("delete_vs_modify", None))
        # 참조 있는 행(F2: 지급표가 씀)은 지울 수 없다
        with self.assertRaises(ReviewError) as e:
            self.sp.save(SRC, {"base_version": self.sp.history(SRC)["latest"],
                               "delete": [{"table": "pol_plans", "key": "F2"}]})
        self.assertEqual(e.exception.status, 409)


class T17History(Base):
    def test_review_approve_and_new_draft(self):
        v1 = self.sp.history(SRC)["latest"]
        r = self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max", "value": 5}]})
        v2 = r["version"]
        with self.assertRaises(ReviewError):                   # 검토 없이 승인 불가
            self.sp.set_state(SRC, {"action": "approve", "version": v2, "reviewer": "검토자"})
        self.sp.set_state(SRC, {"action": "request_review", "version": v2})
        with self.assertRaises(ReviewError):                   # 검토 중 판은 고칠 수 없음
            self.sp.save(SRC, {"base_version": v2, "edits": [{"table": "pol_plans", "key": "F2", "field": "max",
                                                               "value": 6}]})
        out_review, name = self.sp.export(SRC, v2)
        self.assertIn("검토용", name)
        self.sp.set_state(SRC, {"action": "approve", "version": v2, "reviewer": "검토자"})
        out_ok, name2 = self.sp.export(SRC, v2)
        self.assertIn("승인본", name2)
        self.assertNotEqual(SP.read_props(out_review)["state"], SP.read_props(out_ok)["state"])
        # 확정본을 웹으로 고침 → 새 초안, 확정본 그대로
        r3 = self.sp.save(SRC, {"base_version": v2, "edits": [{"table": "pol_plans", "key": "F2", "field": "max",
                                                                "value": 6}]})
        h = self.sp.history(SRC)
        st = {v["version"]: v["state"] for v in h["versions"]}
        self.assertEqual((st[v2], st[r3["version"]]), ("approved", "draft"))
        self.assertEqual(h["approved"], v2)
        self.assertEqual(self.f2(v2)["max"], 5)
        self.assertEqual(self.sp._read(SRC, v2)["labels"], ["수량 미포함", "실행 미검증"])
        # 확정본을 엑셀로 고침 → 기준 판 v2로 비교되고 새 초안
        e = xl_edit(out_ok, [("정책계획", "F2", "근거", "승인본에서 엑셀 수정")])
        p = self.sp.import_preview(SRC, {"data": b64(e)})
        self.assertEqual(p["base_version"], v2)
        self.sp.import_apply(SRC, {"preview": p["preview"], "current_version": p["current_version"],
                                   "choices": {"pol_plans|F2|note": "excel"}})
        self.assertEqual(self.sp.history(SRC)["approved"], v2)

    def test_invalid_value_and_partial_failure_save_nothing(self):
        v1 = self.sp.history(SRC)["latest"]
        with self.assertRaises(ReviewError) as e:
            self.sp.save(SRC, {"base_version": v1, "edits": [
                {"table": "pol_plans", "key": "F2", "field": "max", "value": 5},
                {"table": "pol_plans", "key": "F2", "field": "when", "value": "없는 시점"}]})
        self.assertEqual(e.exception.status, 400)
        self.assertEqual(self.sp.history(SRC)["latest"], v1)
        self.assertEqual(self.f2()["max"], 4)
        # 저장 중 실패(쓰기 오류)도 일부만 남지 않는다
        orig = self.sp._write
        self.sp._write = lambda sid, rec: (_ for _ in ()).throw(OSError("디스크 오류"))
        try:
            with self.assertRaises(OSError):
                self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max",
                                                                   "value": 5}]})
        finally:
            self.sp._write = orig
        self.assertEqual(self.sp.history(SRC)["latest"], v1)
        self.assertFalse(list((Path(self.dir) / "srcpolicy" / SRC).glob("*.part")))

    def test_expired_exception_and_forbid(self):
        v1 = self.sp.history(SRC)["latest"]
        self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "forbid",
                                                          "value": "Y"}]})
        p = self.app.econ.plan({"source": SRC, "keys": ["E01", "E08"], "run": {"samples": 1}})
        self.assertEqual(p["policy"]["conds"]["E08"][0]["verdict"], "금지 위반")
        self.assertEqual(p["policy"]["version"], v1 + 1)


class T12T18Judge(Base):
    def test_condition_verdicts_and_same_judge_from_both_paths(self):
        p = self.app.econ.plan({"source": SRC, "keys": ["E01", "E08"], "run": {"samples": 1}})
        pol = p["policy"]
        row = pol["rows"][0]
        self.assertEqual((row["content_name"], row["item_name"], row["base_qty"]), ("광맥 정찰", "철광석", 4))
        self.assertEqual([(x["key"], x["min"], x["max"]) for x in row["plans"]], [("F2", 3, 4)])
        self.assertEqual([(x["qty"], x["verdict"]) for x in pol["conds"]["E01"]], [(4, "정상(범위 안)")])
        self.assertEqual([(x["qty"], x["verdict"]) for x in pol["conds"]["E08"]], [(6, "범위 초과")])
        # 정책 미설정: 정책이 없는 지급 행(광맥 정찰 한너)을 바꾼 조건
        cond = {"key": "U01", "name": "한너 3", "vars": [{"var": "지급 수량", "target": "R/f_ore/repeat", "item": "hanner",
                                                        "value": "3"}]}
        p2 = self.app.econ.plan({"source": SRC, "conditions": [cond], "run": {"samples": 1}})
        self.assertEqual(p2["policy"]["conds"]["U01"][0]["verdict"], "정책 미설정")
        # 같은 정책(F2 상한 6)을 웹과 엑셀에서 각각 만들어 판정 비교
        v1 = self.sp.history(SRC)["latest"]
        out_v1, _ = self.sp.export(SRC)
        self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max", "value": 6}]})
        web = self.sp.view(SRC)
        p_web = self.app.econ.plan({"source": SRC, "keys": ["E01", "E08"], "run": {"samples": 1}})["policy"]
        d2 = tempfile.mkdtemp(prefix="sp45b-")
        try:
            app2 = App(d2, workers=1)
            e = xl_edit(out_v1, [("정책계획", "F2", "최대", 6)])
            pv = app2.srcpolicy.import_preview(SRC, {"data": b64(e)})
            app2.srcpolicy.import_apply(SRC, {"preview": pv["preview"], "current_version": pv["current_version"],
                                              "choices": {"pol_plans|F2|max": "excel"}})
            xl = app2.srcpolicy.view(SRC)
            p_xl = app2.econ.plan({"source": SRC, "keys": ["E01", "E08"], "run": {"samples": 1}})["policy"]
        finally:
            shutil.rmtree(d2, ignore_errors=True)
        self.assertEqual(web["tables"], xl["tables"])
        self.assertEqual(web["findings"], xl["findings"])
        self.assertEqual(web["file_sha"], xl["file_sha"])
        f2w = next(r for r in web["plans"] if r["key"] == "F2")
        f2x = next(r for r in xl["plans"] if r["key"] == "F2")
        self.assertEqual(f2w["linked"], f2x["linked"])
        self.assertEqual(p_web["conds"], p_xl["conds"])
        self.assertEqual([(x["qty"], x["verdict"]) for x in p_web["conds"]["E08"]], [(6, "정상(범위 안)")])

    def test_policy_only_change_keeps_ledger(self):
        """정책만 바꾼 원본(엑셀 받기 파일을 새 원본으로 올림)과 원래 원본의 실행 원장이 같다.
        먼저 한 실행은 그때 정책 판의 판정(범위 초과)을 그대로 연다(T17 이전 실행 보존)."""
        import gzip

        def run(sid):
            j = self.app.econ.run({"source": sid, "keys": ["E08"], "run": {"samples": 1}})
            t0 = time.time()
            while self.app.econ.job(j["job"])["state"] == "running" and time.time() - t0 < 300:
                time.sleep(0.1)
            with gzip.open(Path(self.dir) / "econ" / f"{j['job']}.json.gz", "rt", encoding="utf-8") as f:
                return json.load(f)

        first = run(SRC)
        v1 = self.sp.history(SRC)["latest"]
        self.sp.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max", "value": 6}]})
        out, name = self.sp.export(SRC)
        up = self.app.roadmap.upload({"name": name, "data": b64(out)})
        second = run(up["source"]["id"])
        self.assertNotEqual(first["job"], second["job"])
        ra, rb = first["results"]["E08"], second["results"]["E08"]
        self.assertEqual(len(ra), len(rb))
        self.assertGreater(len(ra), 0)
        for a, b in zip(ra, rb):
            self.assertEqual(a["tx"], b["tx"])
        self.assertEqual(first["policy"]["conds"]["E08"][0]["verdict"], "범위 초과")
        self.assertEqual(first["policy"]["version"], v1)
        self.assertEqual(second["policy"]["conds"]["E08"][0]["verdict"], "정상(범위 안)")
        # 원래 실행을 다시 열어도(재시작) 그때 판정
        app2 = App(self.dir, workers=1)
        self.assertEqual(app2.econ._doc(first["job"])["policy"]["conds"]["E08"][0]["verdict"], "범위 초과")

if __name__ == "__main__":
    unittest.main()
