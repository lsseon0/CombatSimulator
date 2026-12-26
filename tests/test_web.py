"""브라우저 UI 서버(growthsim.web) API: 검증 위치, 후보 격자, 실행 수명주기, 경로·명령 입력 거부, 지급표 CSV."""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from growthsim.pack import make_patch, merge_patch
from growthsim.web.app import App, make_handler

ROOT = Path(__file__).resolve().parent.parent


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=1)
        cls.app.runner.start()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                raw, ct, code = resp.read(), resp.headers.get("Content-Type", ""), resp.status
        except urllib.error.HTTPError as e:
            raw, ct, code = e.read(), e.headers.get("Content-Type", ""), e.code
        return code, (json.loads(raw) if "json" in ct else raw.decode("utf-8"))

    def pack(self, sid):
        return self.req("GET", f"/api/studies/{sid}")[1]["pack"]

    # ---------------------------------------------------------------- 공통
    def test_make_patch_roundtrip(self):
        base = {"a": 1, "b": {"c": 2, "d": 3}, "e": [1, 2]}
        new = {"a": 1, "b": {"c": 5}, "e": [1], "f": {"g": 1}}
        p = make_patch(base, new)
        self.assertEqual(p, {"b": {"c": 5, "d": None}, "e": [1], "f": {"g": 1}})
        self.assertEqual(merge_patch(base, p), new)

    def test_static_and_paths_rejected(self):
        code, html = self.req("GET", "/")
        self.assertEqual(code, 200)
        # 45차(T25): 첫 화면이 원본·실험·결과 틀(shell.js)로 바뀌었다. 예전 단언(첫 화면이 화면 스크립트를 읽는다)을 같은 강도로
        # 새 첫 화면에 적용하고, 이전 화면(app.js)은 호환 모드 페이지(legacy.html)에서 그대로 확인한다. 두 스크립트 모두 실제로 내려온다.
        self.assertIn("/static/shell.js", html)
        code, legacy = self.req("GET", "/legacy.html")
        self.assertEqual(code, 200)
        self.assertIn("/static/app.js", legacy)
        for js in ("shell.js", "app.js"):
            code, _ = self.req("GET", f"/static/{js}")
            self.assertEqual(code, 200, js)
        for bad in ["/static/../app.py", "/static/%2e%2e/app.py", "/static/app.py", "/api/runs/../../etc",
                    "/api/drafts/..%2F..%2Fetc", "/api/results/run:../../x", "/api/results/example:../x"]:
            code, _ = self.req("GET", bad)
            self.assertIn(code, (400, 404), bad)

    def test_example_results_unchanged(self):
        code, doc = self.req("GET", "/api/results/example:t3")
        self.assertEqual(code, 200)
        saved = json.loads((ROOT / "results" / "compare_t3.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["results"], saved["results"])
        self.assertEqual(doc["acceptance"], saved["acceptance"])
        self.assertEqual(doc["web"]["purpose"]["kind"], "representative")
        self.assertNotIn("snapshot", json.dumps(doc["metadata"]))

    def test_style_studies_show_provenance_and_validate(self):
        for sid in ("vdf", "mmo"):
            code, s = self.req("GET", f"/api/studies/{sid}")
            self.assertEqual(code, 200, sid)
            self.assertEqual(s["pack"]["pack"]["schema"], "growth-pack/2")
            self.assertTrue(s["pack_info"]["provenance"]["official_rules"])
            code, v = self.req("POST", "/api/validate", {"study": sid, "pack": s["pack"]})
            self.assertEqual(code, 200, sid)
            self.assertEqual(v["errors"], [], sid)
        code, _ = self.req("GET", "/api/styles")
        self.assertIn(code, (200, 404))

    # ---------------------------------------------------------------- 검증
    def test_validate_missing_supplier_located(self):
        p = self.pack("t1")
        p["currencies"]["gem"] = {"name": "보석"}
        p["investments"]["armor"]["cost"]["gem"] = 1
        code, v = self.req("POST", "/api/validate", {"study": "t1", "pack": p})
        self.assertEqual(code, 200)
        self.assertFalse(v["ok"])
        self.assertTrue(any("investments.armor.cost.gem" in e["paths"] and "공급처 없음" in e["message"]
                            for e in v["errors"]), v["errors"])

    def test_validate_cost_edit_and_patch(self):
        p = self.pack("t1")
        p["investments"]["t1_mastery"]["cost"]["emblem"] = 4
        code, v = self.req("POST", "/api/validate", {"study": "t1", "pack": p})
        self.assertTrue(v["ok"], v)
        self.assertEqual(v["patch"], {"investments": {"t1_mastery": {"cost": {"emblem": 4}}}})

    def test_policy_csv_shows_change_and_deletion(self):
        p = self.pack("t1")
        p["investments"]["t1_mastery"]["cost"]["emblem"] = 4
        del p["reward_rules"]["R/supply_escort/emblem_bonus_C"]
        code, res = self.req("POST", "/api/policy", {"study": "t1", "pack": p})
        changes = [r["change"] for r in res["rows"] if r["change"]]
        self.assertTrue(any("3→4" in c for c in changes), changes)
        self.assertTrue(any("삭제" in c for c in changes), changes)
        code, csv_text = self.req("POST", "/api/policy", {"study": "t1", "pack": p, "format": "csv"})
        self.assertEqual(code, 200)
        self.assertTrue(csv_text.startswith("﻿재화 ID"))
        self.assertIn("3→4", csv_text)

    def test_drafts_do_not_touch_base_pack(self):
        before = (ROOT / "packs" / "frontier_v1.json").read_bytes()
        p = self.pack("t1")
        p["investments"]["t1_mastery"]["cost"]["emblem"] = 4
        code, d = self.req("POST", "/api/drafts", {"study": "t1", "name": "휘장 4", "pack": p})
        self.assertEqual(code, 200)
        self.assertTrue(d["validation"]["ok"])
        code, got = self.req("GET", f"/api/drafts/{d['id']}")
        self.assertEqual(got["patch"], {"investments": {"t1_mastery": {"cost": {"emblem": 4}}}})
        self.assertEqual((ROOT / "packs" / "frontier_v1.json").read_bytes(), before)
        code, _ = self.req("POST", "/api/drafts", {"study": "t1", "name": "x", "pack": p, "id": "../../etc"})
        self.assertIn(code, (400, 404))

    # ---------------------------------------------------------------- 후보·실행
    def test_grid_t3_six(self):
        code, r = self.req("POST", "/api/grid", {"study": "t3", "investment": "t3_mastery", "cost_currency": "rift_shard",
                                                 "cost_values": [3, 4, 5], "rule": "R/snow_chase/rift_shard",
                                                 "grant_currency": "rift_shard", "grant_values": [1, 2]})
        self.assertEqual(code, 200)
        self.assertEqual([c["key"] for c in r["candidates"]], ["c3_s1", "c3_s2", "c4_s1", "c4_s2", "c5_s1", "c5_s2"])
        self.assertEqual([c["key"] for c in r["candidates"] if c["same_as_baseline"]], ["c3_s1"])

    def test_run_rejects_bad_input(self):
        ok = {"study": "t1", "baseline": "emblem3", "cohorts": ["novice_25"], "modes": ["linked"], "runs": 10,
              "seeds": [1], "candidates": [{"key": "emblem3", "patch": {}}]}
        bad = [
            {**ok, "study": "../etc"},
            {**ok, "candidates": [{"key": "a;rm -rf /", "patch": {}}], "baseline": "a;rm -rf /"},
            {**ok, "runs": 999999},
            {**ok, "seeds": ["1"]},
            {**ok, "cohorts": ["../../x"]},
            {**ok, "candidates": [{"key": "emblem3", "draft": "../../etc/passwd"}]},
        ]
        for b in bad:
            code, _ = self.req("POST", "/api/runs", b)
            self.assertIn(code, (400, 404), b)
        # 사용자가 overlays 경로를 넣어도 무시된다(서버 명세의 경로만 쓴다)
        p = self.pack("t1")
        p["currencies"]["gem"] = {"name": "보석"}
        p["investments"]["armor"]["cost"]["gem"] = 1
        code, r = self.req("POST", "/api/runs", {**ok, "candidates": [
            {"key": "emblem3", "patch": {}}, {"key": "gem", "patch": make_patch(self.pack("t1"), p)}]})
        self.assertEqual(code, 400)
        self.assertIn("gem", r["candidate_errors"])

    def test_run_lifecycle_hold_and_no_paths(self):
        body = {"study": "t1", "baseline": "emblem3", "cohorts": ["novice_25"], "modes": ["fixed_activity"],
                "runs": 10, "seeds": [7], "title": "빠른",
                "candidates": [{"key": "emblem3", "patch": {}, "overlays": ["/etc/passwd"]},
                               {"key": "emblem4", "patch": {"investments": {"t1_mastery": {"cost": {"emblem": 4}}}}}]}
        code, st = self.req("POST", "/api/runs", body)
        self.assertEqual(code, 201, st)
        self.assertEqual(st["status"], "queued")
        self.assertEqual(st["purpose"]["kind"], "quick")
        rid = st["id"]
        for _ in range(240):
            code, st = self.req("GET", f"/api/runs/{rid}")
            if st["status"] in ("done", "failed"):
                break
            time.sleep(0.5)
        self.assertEqual(st["status"], "done", st.get("error"))
        # 일부 모드·코호트만 실행 → 엔진이 누락 검사로 판정 유보. 화면이 다시 판정하지 않는다.
        self.assertEqual(set(st["verdicts"].values()), {"hold"})
        self.assertFalse(st["complete"])
        code, doc = self.req("GET", f"/api/results/run:{rid}")
        self.assertEqual(doc["acceptance"]["candidates"]["emblem4"]["verdict"], "hold")
        self.assertTrue(doc["acceptance"]["candidates"]["emblem4"]["missing"])
        text = json.dumps(doc, ensure_ascii=False)
        self.assertNotIn(str(ROOT), text)
        self.assertNotIn(self.tmp.name, text)
        self.assertNotIn("/etc/passwd", text)
        code, csv_text = self.req("GET", f"/api/results/run:{rid}/policy?cand=emblem4&format=csv")
        self.assertIn("3→4", csv_text)
        code, rep = self.req("GET", f"/api/runs/{rid}/report.txt")
        self.assertEqual(code, 200)
        # 재시작 후에도 기록이 남는다
        app2 = App(Path(self.tmp.name), workers=1)
        self.assertIn(rid, [r["id"] for r in app2.store.list_runs()])


if __name__ == "__main__":
    unittest.main()
