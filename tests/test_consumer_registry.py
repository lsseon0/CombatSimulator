"""38차 §5-7: 판정·재화 지표 경로의 단일 등록부(growthsim/web/consumers.py)를 실제 서버 경로·화면 호출·시험과 대조한다."""
import tempfile
import unittest
from pathlib import Path

from growthsim.web import consumers as C


class ConsumerRegistry(unittest.TestCase):
    def test_registry_matches_routes_screens_and_tests(self):
        self.assertEqual(C.audit(), [])

    def test_unregistered_route_or_screen_call_fails(self):
        """새 경로나 화면 호출을 등록하지 않으면 감사가 실패한다(검사 자체의 유효성)."""
        src = (C.ROOT / "growthsim" / "web" / "app.py").read_text(encoding="utf-8")
        routes = C.app_routes(src + '\n                    if path == "/api/content-policy/new-metric":\n')
        self.assertIn("/api/content-policy/new-metric", routes - set(C.METRIC) - set(C.OTHER))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x.js").write_text("api('POST', '/api/content-policy/guide', {}); api('GET', `/api/zzz/${a}`);", encoding="utf-8")
            calls = C.screen_calls(d)
            self.assertIn(("x.js", "/api/zzz/X"), calls)
            self.assertIsNone(C.match_route("/api/zzz/X", C.app_routes()))
            r = C.match_route("/api/content-policy/guide", C.app_routes())
            self.assertNotIn("x.js", C.METRIC[r]["screens"])

    def test_result_policy_uses_shared_payout_table(self):
        """/api/results/<rid>/policy: 실행 당시 스냅숏의 지급 내역 = 같은 팩으로 만든 /api/policy 표."""
        from growthsim.web.app import App
        with tempfile.TemporaryDirectory() as d:
            app = App(Path(d), workers=1)
            rid = "example:last_light"
            doc, _ = app.doc(rid)
            cand = doc["baseline"]
            got = app.result_policy(rid, cand)
            pk = doc["metadata"]["packs"][cand]["snapshot"]
            want = app.policy({"study": "last_light", "pack": pk})
            self.assertEqual(len(got), 160)                       # 37차 지급 내역 160행
            cols = [k for k in got[0] if k != "change"]             # 「기준 대비 변경」만 비교 기준에 따라 다르다
            key = lambda rows: [tuple(str(r.get(k)) for k in cols) for r in rows]
            self.assertEqual(key(got), key(want))


if __name__ == "__main__":
    unittest.main()
