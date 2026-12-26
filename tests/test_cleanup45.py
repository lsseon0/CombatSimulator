"""45차 정리 재현·회귀 시험(R0). 시작판 59dbbd3에서 실제로 틀린 상태가 나오던 것만 모았다.

- R0-1 실행 상태: 경제 실험이 도는 동안 health()["busy"]가 False였다(실행기 자동 업데이트가 실행 중 작업을 끊을 수 있음).
- R0-2 이름 표시: E08을 복사한 조건의 「실행 전 확인」이 내부 키(R/f_ore/repeat · ore)로 나왔다.
- R0-3 해당 없음: 철광석을 쓰는 신규 성장이 없는 조건(E01)의 부족 인원·대상자가 0/0으로 나왔다(해당 없음이어야 함).
  같은 시각 신규 성장이 켜진 E02의 60분은 진짜 0/0이다.
기대값은 이 파일의 상수·원장 직접 집계로만 둔다(제품 함수로 다시 계산하지 않는다).
"""
import shutil
import tempfile
import time
import unittest

from growthsim.web.app import App

SRC = "ex-economy"


def wait(api, jid, limit=900):
    t0 = time.time()
    while api.job(jid)["state"] == "running" and time.time() - t0 < limit:
        time.sleep(0.1)
    return api.job(jid)


class Busy45(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="c45-busy-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_busy_while_econ_runs(self):
        app = App(self.dir, workers=1)
        j = app.econ.run({"source": SRC, "keys": ["E02"], "run": {"samples": 10}})
        self.assertEqual(j["state"], "running")
        seen = app.health()["busy"]
        st = wait(app.econ, j["job"])
        self.assertEqual(st["state"], "done")
        self.assertTrue(seen, "경제 실험이 실행 중인데 busy가 False")
        self.assertFalse(app.health()["busy"], "끝난 뒤에도 busy")


class Names45(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="c45-names-")
        cls.app = App(cls.dir, workers=1)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_e08_copy_shows_names(self):
        ov = self.app.econ.overview(SRC)
        e08 = next(c for c in ov["experiments"] if c["key"] == "E08")
        copy = {"key": "U01", "name": e08["name"] + " 사본", "growth": e08.get("growth") or "source",
                "systems": e08.get("systems") or [], "base": "E08",
                "vars": [{k: v.get(k) for k in ("var", "target", "item", "stage", "value")} for v in e08["vars"]]}
        p = self.app.econ.plan({"source": SRC, "conditions": [copy], "run": {"samples": 1}})
        ch = [c for c in p["applied"][0]["changes"] if c.get("var") == "지급 수량"]
        self.assertEqual(len(ch), 1)
        d = ch[0]["desc"]
        self.assertNotIn("R/f_ore/repeat", d)
        self.assertNotIn(" ore", " " + d.replace("·", " "))
        for word in ("광맥 정찰", "매 성공", "철광석"):
            self.assertIn(word, d)
        self.assertEqual((ch[0]["before"], ch[0]["after"]), (4, 6))

    def test_same_name_material_in_other_region_keeps_target(self):
        """T11: 다른 지역(서리 수문)에 같은 이름 「철광석」 재료와 그 재료를 주는 광맥 정찰 사본을 추가해도
        E08 복사 조건은 원래 대상(잿빛 선별장 광맥 정찰의 철광석)만 4 → 6으로 바꾸고, 추가한 재료 행은 그대로다.
        화면 설명은 같은 이름이 둘이면 지역으로 구분한다. 원본 표(사본 전)는 바뀌지 않는다."""
        import copy as _copy
        from growthsim import econ
        from pathlib import Path
        from growthsim import wbrun
        from growthsim.workbook import source_tables
        data = (Path(__file__).resolve().parent.parent / "packs/workbook/last_light_economy_41.xlsx").read_bytes()
        T0 = source_tables(data, wbrun.combat_for(wbrun.compile_source(data)["info"]))
        T = _copy.deepcopy(T0)
        ore = next(r for r in T["items"] if r["key"] == "ore")
        T["items"].append(dict(ore, key="ore_frost", order=len(T["items"]) + 1))
        f_ore = next(r for r in T["contents"] if r["key"] == "f_ore")
        r3 = next(r for r in T["regions"] if r["key"] != f_ore["region"])
        T["contents"].append(dict(f_ore, key="f_ore_frost", region=r3["key"], order=len(T["contents"]) + 1))
        rw = next(r for r in T["rewards"] if r["rule"] == "R/f_ore/repeat" and r["item"] == "ore")
        T["rewards"].append(dict(rw, rule="R/f_ore_frost/repeat", source_key="f_ore_frost", item="ore_frost",
                                 order=len(T["rewards"]) + 1))
        snap = _copy.deepcopy(T)
        cond = {"key": "U02", "name": "E08 사본", "vars": [{"var": "지급 수량", "target": "R/f_ore/repeat", "item": "ore",
                                                           "stage": None, "value": "6"}]}
        res = econ.resolve(T, cond)
        self.assertEqual(res["errors"], [])
        q = {(r["rule"], r["item"]): r["qty"] for r in res["tables"]["rewards"]}
        self.assertEqual(q[("R/f_ore/repeat", "ore")], 6)
        self.assertEqual(q[("R/f_ore_frost/repeat", "ore_frost")], rw["qty"], "같은 이름의 다른 지역 재료가 바뀜")
        self.assertEqual(T, snap, "원본 표(사본 전)가 바뀜")
        ch = [c for c in res["changes"] if c.get("var") == "지급 수량"]
        self.assertEqual(len(ch), 1)
        d = ch[0]["desc"]
        self.assertNotIn("ore", d)
        self.assertIn("광맥 정찰(잿빛 선별장)", d, "같은 이름의 콘텐츠를 지역으로 구분하지 않음")
        self.assertIn("철광석(", d, "같은 이름의 재료를 구분하지 않음")
        # 같은 이름이 하나뿐인 원래 원본에서는 이름만(괄호 없이) 보인다
        d0 = [c for c in econ.resolve(T0, cond)["changes"] if c.get("var") == "지급 수량"][0]["desc"]
        self.assertIn("광맥 정찰 · 매 성공 · 철광석", d0)


class NotApplicable45(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="c45-na-")
        cls.app = App(cls.dir, workers=2)
        j = cls.app.econ.run({"source": SRC, "keys": ["E01", "E02"], "run": {"samples": 1, "seed": 4101}})
        assert wait(cls.app.econ, j["job"])["state"] == "done"
        cls.jid = j["job"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def _row(self, cond, t):
        r = self.app.econ.result(self.jid, item="ore", t=t)
        return next(x for x in r["rows"] if x["key"] == cond)

    def test_no_new_growth_is_not_zero(self):
        e1 = self._row("E01", 60)
        e2 = self._row("E02", 60)
        self.assertIsNone(e1["short_den"], "E01: 철광석을 쓰는 신규 성장이 없는데 대상자 0")
        self.assertIsNone(e1["short_open_num"])
        self.assertEqual(e2["short_den"], 0)
        self.assertEqual(e2["short_open_num"], 0)
        # 재고·생산은 해당 없음과 상관없이 숫자(0도 숫자)
        self.assertEqual(e1["stock"], 0)
        self.assertEqual(e1["prod"], 0)


class Jobs45(unittest.TestCase):
    """T05 실행 상태·T07 손상: 완료·취소·손상 결과가 재시작 뒤에도 그 상태로 목록에 남고, 목록을 읽어도 다시 실행하지 않는다."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="c45-jobs-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_history_survives_restart(self):
        import gzip
        from pathlib import Path
        app = App(self.dir, workers=1)
        a = app.econ.run({"source": SRC, "keys": ["E01"], "run": {"samples": 1}})
        self.assertEqual(wait(app.econ, a["job"])["state"], "done")
        b = app.econ.run({"source": SRC, "keys": ["E02", "E03"], "run": {"samples": 30}})
        app.econ.cancel({"job": b["job"]})
        self.assertEqual(wait(app.econ, b["job"])["state"], "cancelled")
        # 손상 파일 하나(예전 결과처럼 요약 파일 없음)
        bad = Path(self.dir) / "econ" / "e-00000000000000ff.json.gz"
        bad.write_bytes(b"not gzip")
        app2 = App(self.dir, workers=1)                       # 재시작
        h = {m["job"]: m for m in app2.econ.history()["jobs"]}
        self.assertEqual(h[a["job"]]["state"], "done")
        self.assertEqual([c["key"] for c in h[a["job"]]["conds"]], ["E01"])
        self.assertEqual(h[b["job"]]["state"], "cancelled")
        self.assertEqual(h["e-00000000000000ff"]["state"], "corrupt")
        self.assertEqual(app2.econ.job(b["job"])["state"], "cancelled")
        self.assertEqual(app2.econ.jobs, {}, "목록을 읽었는데 실행이 생김")
        self.assertFalse(app2.health()["busy"])
        self.assertEqual(bad.read_bytes(), b"not gzip", "손상 파일을 고치거나 지움")
        with gzip.open(Path(self.dir) / "econ" / f"{a['job']}.json.gz", "rt", encoding="utf-8") as f:
            self.assertIn('"job"', f.read(200))


if __name__ == "__main__":
    unittest.main()


class WriteGate45(unittest.TestCase):
    """D06 · T06: 기본 서버(serve)는 이전 화면의 쓰기를 410으로 막고, 새 화면이 쓰는 경로(경제 실험·원본 정책·파일 올리기)만 연다.
    읽기(GET)는 그대로 된다. --legacy(호환 모드)에서는 예전 쓰기가 그대로 된다. 시작판 59dbbd3에서는 모든 쓰기가 열려 있었다."""

    def _serve(self, legacy):
        import threading
        from http.server import ThreadingHTTPServer
        from growthsim.web.app import make_handler
        d = tempfile.mkdtemp(prefix="c45-gate-")
        self.addCleanup(shutil.rmtree, d, True)
        app = App(d, 1)
        app.legacy = legacy
        app.legacy_ui = legacy
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    @staticmethod
    def _req(base, method, path, body=None):
        import json
        import urllib.error
        import urllib.request
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"} if data else {})
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with op.open(r, timeout=120) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_default_blocks_legacy_writes(self):
        import json
        b = self._serve(False)
        for m, p, body in [("POST", "/api/drafts", {"name": "x"}), ("POST", "/api/runs", {}), ("POST", "/api/flows", {}),
                           ("POST", "/api/payout", {}), ("POST", "/api/review/criteria", {}), ("POST", "/api/roadmap/run", {}),
                           ("POST", "/api/content-policy/doc", {}), ("DELETE", "/api/drafts/abc", None), ("DELETE", "/api/flows/abc", None)]:
            code, raw = self._req(b, m, p, body)
            self.assertEqual(code, 410, f"{m} {p}")
            self.assertTrue(json.loads(raw)["archived"], p)
        for p in ("/api/drafts", "/api/flows", "/api/results", "/api/runs"):          # 이전 자료 읽기는 그대로
            self.assertEqual(self._req(b, "GET", p)[0], 200, p)
        code, raw = self._req(b, "POST", "/api/econ/plan", {"source": SRC, "keys": ["E01"]})
        self.assertEqual(code, 200, raw[:300])
        self.assertEqual(self._req(b, "POST", "/api/srcpolicy/save", {"source": SRC})[0], 400)   # 열린 경로(입력 오류는 400)
        code, raw = self._req(b, "GET", "/")
        self.assertIn(b"/static/shell.js", raw)

    def test_legacy_mode_keeps_old_writes(self):
        b = self._serve(True)
        code, raw = self._req(b, "POST", "/api/drafts", {"name": "호환 모드 초안", "study": "last_light"})
        self.assertNotEqual(code, 410, raw[:300])
        code, raw = self._req(b, "GET", "/")
        self.assertIn(b"/static/app.js", raw)
