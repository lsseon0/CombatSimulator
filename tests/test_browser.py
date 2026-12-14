"""웹 화면 회귀: 사용자가 여는 index.html에서 스크립트를 전부 로드한 상태를 검사한다.

- 정적 검사: index.html이 읽는 스크립트들의 최상위 함수·변수 이름이 서로 겹치지 않는다(겹치면 나중 파일이 덮어씀).
- 브라우저 검사(tests/browser/ui_regression.js): 임시 데이터 폴더로 서버를 띄우고 Chromium으로
  흐름 편집 시연(18/0/18 → 18/12/6 → 18/16/2·10분 2개 부족 → 해제·실행 취소 → 저장·다시 열기),
  게임 지도 ↔ 흐름 편집 왕복 실행 취소, 지도 빠른 비교·코호트 변경, 지급 정책 결과 → 후보 지도, 장부 열기를 확인한다.
  node·playwright가 없거나 GROWTHSIM_SKIP_BROWSER=1이면 건너뛴다.
"""
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from growthsim.growth_compare import acceptance_modes

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "growthsim" / "web" / "static"
DECL = re.compile(r"^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)|^(?:const|let|var)\s+([A-Za-z_$][\w$]*)", re.M)


def scripts():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return re.findall(r'<script src="/static/([\w.]+)"', html)


class ScriptGlobals(unittest.TestCase):
    def test_index_loads_all_screens(self):
        self.assertEqual(scripts(), ["app.js", "map.js", "atlas.js", "payout.js", "flow.js", "players.js", "review.js", "policy.js"])

    def test_no_top_level_name_collisions(self):
        seen = {}
        dup = []
        for f in scripts():
            for m in DECL.finditer((STATIC / f).read_text(encoding="utf-8")):
                name = m.group(1) or m.group(2)
                if name in seen and seen[name] != f:
                    dup.append(f"{name}: {seen[name]} · {f}")
                seen.setdefault(name, f)
        self.assertEqual(dup, [], "다른 화면 스크립트와 같은 최상위 이름(나중 파일이 덮어씀)")

    def test_flow_editor_is_isolated(self):
        src = (STATIC / "flow.js").read_text(encoding="utf-8")
        self.assertIn("(() => {", src)
        self.assertTrue(src.rstrip().endswith("})();"))
        self.assertIn("window.viewFlow = viewFlow;", src)


class AcceptanceModes(unittest.TestCase):
    def test_three_forms(self):
        self.assertEqual(acceptance_modes({"mode": "fixed_activity"}), ["fixed_activity"])        # 과거 mode
        self.assertEqual(acceptance_modes({"modes": ["linked", "fixed_activity"]}), ["linked", "fixed_activity"])
        self.assertEqual(acceptance_modes({}), ["linked"])                                       # 값 생략

    def test_web_uses_shared_helper(self):
        src = (ROOT / "growthsim" / "web" / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("def acceptance_modes_of", src)
        self.assertIn("acceptance_modes(acc)", src)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _have_browser():
    if os.environ.get("GROWTHSIM_SKIP_BROWSER") == "1" or not shutil.which("node"):
        return False
    r = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, cwd=ROOT / "tests" / "browser")
    return r.returncode == 0


@unittest.skipUnless(_have_browser(), "node·playwright 없음(또는 GROWTHSIM_SKIP_BROWSER=1)")
class BrowserRegression(unittest.TestCase):
    def test_full_page_flows(self):
        self._run("ui_regression.js", '"failed":0')

    def test_review_scenario(self):
        """성장·재화 검토(무터미널): 게임 목표 가져오기(조건 보존·판정 일치) → 후보 변경 → 비용 이력 → 연결된 변경안 수정·재실행 → 가격 깔때기 → 검토 후보 위 새 성장 적용·재실행 → 실제 구매율 → 캐릭터 → 새로 고침(1366×768)."""
        self._run("review_scenario.js", "ALL OK")

    def test_policy_scenario(self):
        """보상 정책(37차): 지도 선택 → 목적·권장량 가이드 → 계획 수량(빈칸·0·잘못된 값) → 기준 밖 사유 → 새로 고침 복구 →
        초소장 1·0 비교 → 지급 기준·성장 결과·공급 → 내보내기·가져오기 → 다시 들어오기 → 지난 실행 읽기 전용 → 표의 같은 가이드(1366×768)."""
        self._run("policy_scenario.js", "ALL OK")

    def _run(self, script, ok_mark):
        port = _free_port()
        with tempfile.TemporaryDirectory(prefix="growthsim-ui-") as data:       # 사용자 webdata는 쓰지 않는다
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
            srv = subprocess.Popen([sys.executable, "-m", "growthsim", "serve", "--host", "127.0.0.1", "--port", str(port),
                                    "--data-dir", data, "--workers", "2"], cwd=ROOT, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for _ in range(100):
                    try:
                        op.open(f"http://127.0.0.1:{port}/api/health", timeout=1).read()
                        break
                    except OSError:
                        time.sleep(0.2)
                r = subprocess.run(["node", script], cwd=ROOT / "tests" / "browser", capture_output=True,
                                   text=True, encoding="utf-8", timeout=1800, env={**env, "BASE": f"http://127.0.0.1:{port}"})
                self.assertEqual(r.returncode, 0, r.stdout[-6000:] + r.stderr[-3000:])
                self.assertIn(ok_mark, r.stdout)
            finally:
                srv.terminate()
                try:
                    srv.wait(10)
                except subprocess.TimeoutExpired:
                    srv.kill()


if __name__ == "__main__":
    unittest.main()
