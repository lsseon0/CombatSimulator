"""45차 T02 복구 · T06 보관 자료(읽기 전용).

시작판 방식(호환 모드)으로 초안·흐름을 만들고, 새 화면 경로로 원본 정책 판·경제 실험 결과를 만든 데이터 폴더를
다른 임시 폴더로 통째로 복제한 뒤 기본 서버(정리 후 화면)로 연다.
- 형식별로 개수와 내용이 같고(초안·흐름·정책 판·실험 결과), 과거 자료가 열린다.
- 이전 자료 화면이 부르는 읽기(GET)만 해도 데이터 폴더의 파일 해시가 하나도 바뀌지 않는다.
- 이전 자료에 대한 쓰기(초안·흐름 저장·삭제)는 410이고, 그 뒤에도 파일은 그대로다.
- 내보낸 원형(흐름 JSON·정책 엑셀)을 다시 읽으면 저장 당시 값과 같다.
실제 사용자 데이터는 쓰지 않는다(임시 폴더에서 만든 자료만).
"""
import hashlib
import json
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from growthsim.web.app import App, EXAMPLE_FLOWS, make_handler

SRC = "ex-economy"


def tree_hash(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob("*")) if p.is_file()}


class Restore45(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = tempfile.mkdtemp(prefix="r45-a-")
        cls.b = tempfile.mkdtemp(prefix="r45-b-")
        app = App(cls.a, workers=1)
        # 이전 자료: 초안·흐름(시작판 저장 함수 그대로)
        cls.draft = app.store.save_draft("last_light", "복구 시험 초안", {})
        ex = sorted(EXAMPLE_FLOWS.glob("*.json"))[0]
        doc = json.loads(ex.read_text(encoding="utf-8"))["doc"]
        cls.flow = app.store.save_flow(doc)
        # 현재 자료: 원본 정책 판 2 · 경제 실험 결과 1건
        v1 = app.srcpolicy.history(SRC)["latest"]
        app.srcpolicy.save(SRC, {"base_version": v1, "edits": [{"table": "pol_plans", "key": "F2", "field": "max", "value": 5}],
                                 "reason": "복구 시험", "author": "기획A"})
        cls.pol_view = app.srcpolicy.view(SRC)
        j = app.econ.run({"source": SRC, "keys": ["E01"], "run": {"samples": 1}})
        t0 = time.time()
        while app.econ.job(j["job"])["state"] == "running" and time.time() - t0 < 600:
            time.sleep(0.1)
        cls.job = j["job"]
        cls.job_res = app.econ.result(cls.job)
        cls.export_a, _n = app.srcpolicy.export(SRC)
        # 통째로 복제 → 다른 폴더에서 복구
        shutil.rmtree(cls.b)
        shutil.copytree(cls.a, cls.b)
        cls.hash_a = tree_hash(cls.a)
        app2 = App(cls.b, workers=1)
        app2.legacy = app2.legacy_ui = False                 # 기본 서버(정리 후)
        cls.app2 = app2
        cls.srv = __import__("http.server").server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app2))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.a, ignore_errors=True)
        shutil.rmtree(cls.b, ignore_errors=True)

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data else {})
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with op.open(r, timeout=120) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_t02_copy_restores_every_kind(self):
        self.assertEqual(tree_hash(self.b), self.hash_a, "복제본이 원본 폴더와 다름")
        # 형식별 대조: 초안·흐름·정책 판·실험 결과
        drafts = json.loads(self.req("GET", "/api/drafts")[1])
        ids = [d["id"] for d in (drafts.get("drafts") if isinstance(drafts, dict) else drafts)]
        self.assertIn(self.draft["id"], ids)
        code, raw = self.req("GET", f"/api/flows/{self.flow['id']}")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["doc"], self.flow["doc"])
        v = self.app2.srcpolicy.view(SRC)
        self.assertEqual(v["version"], self.pol_view["version"])
        self.assertEqual(v["tables"], self.pol_view["tables"])
        self.assertEqual(v["tables"]["pol_plans"]["F2"]["max"], 5)
        self.assertEqual(len(self.app2.srcpolicy.history(SRC)["versions"]), 2)
        h = {m["job"]: m for m in self.app2.econ.history()["jobs"]}
        self.assertEqual(h[self.job]["state"], "done")
        r2 = self.app2.econ.result(self.job)
        self.assertEqual(json.dumps(r2, sort_keys=True, default=str), json.dumps(self.job_res, sort_keys=True, default=str))

    def test_t06_reads_do_not_touch_files_and_writes_are_blocked(self):
        before = tree_hash(self.b)
        for p in ("/api/drafts", f"/api/drafts/{self.draft['id']}", "/api/flows", f"/api/flows/{self.flow['id']}",
                  "/api/results", "/api/runs", f"/api/srcpolicy/view?source={SRC}",
                  f"/api/srcpolicy/history?source={SRC}", f"/api/srcpolicy/export.xlsx?source={SRC}", "/api/econ/jobs",
                  f"/api/econ/job?id={self.job}", f"/api/econ/result?job={self.job}",
                  f"/api/econ/export.csv?job={self.job}"):
            code, raw = self.req("GET", p)
            self.assertEqual(code, 200, f"{p}: {code} {raw[:200]}")
        for m, p, body in (("POST", "/api/drafts", {"name": "덮어쓰기", "id": self.draft["id"], "study": "last_light"}),
                           ("POST", "/api/flows", {"id": self.flow["id"], "doc": self.flow["doc"]}),
                           ("DELETE", f"/api/drafts/{self.draft['id']}", None),
                           ("DELETE", f"/api/flows/{self.flow['id']}", None)):
            code, raw = self.req(m, p, body)
            self.assertEqual(code, 410, f"{m} {p}")
            self.assertTrue(json.loads(raw)["archived"])
        self.assertEqual(tree_hash(self.b), before, "읽기·차단된 쓰기 뒤 데이터 폴더가 바뀜")

    def test_t06_export_roundtrip(self):
        # 흐름 원형 내보내기 = 저장 파일 그대로
        stored = json.loads((Path(self.b) / "flows" / f"{self.flow['id']}.json").read_text(encoding="utf-8"))
        code, raw = self.req("GET", f"/api/flows/{self.flow['id']}")
        self.assertEqual(json.loads(raw)["doc"], stored["doc"])
        # 정책 엑셀: 복구한 폴더에서 다시 받은 파일의 정책 값이 원래 폴더에서 받은 파일과 같다
        from growthsim import source_policy as SP
        out_b, _n = self.app2.srcpolicy.export(SRC)
        za = SP.zip_diff(self.export_a, out_b)
        self.assertEqual(za["changed"] + za["added"] + za["removed"],
                         [x for x in za["changed"] + za["added"] + za["removed"] if x == "docProps/custom.xml"],
                         f"정책 엑셀 차이: {za}")


if __name__ == "__main__":
    unittest.main()
