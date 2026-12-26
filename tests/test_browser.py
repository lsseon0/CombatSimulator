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


def scripts(page="index.html"):
    html = (STATIC / page).read_text(encoding="utf-8")
    return re.findall(r'<script src="/static/([\w.]+)"', html)


# 45차: 기본 화면(index.html)은 원본·실험·결과 세 메뉴만 읽고, 이전 화면 스크립트 9개는 호환 모드(legacy.html)에서만 읽는다(D07).
# 예전 단언(index.html이 이전 10개를 모두 읽는다)은 같은 목록을 legacy.html에 대해 그대로 확인하고(econ.js는 새 화면으로 옮김 → core.js로 대체),
# 기본 화면 목록과 「기본 화면은 이전 스크립트를 읽지 않는다」를 따로 확인한다.
LEGACY_JS = ["app.js", "map.js", "atlas.js", "payout.js", "flow.js", "players.js", "review.js", "policy.js", "roadmap.js"]


class ScriptGlobals(unittest.TestCase):
    def test_index_loads_all_screens(self):
        self.assertEqual(scripts("legacy.html"), ["core.js"] + LEGACY_JS)
        self.assertEqual(scripts(), ["core.js", "shell.js", "econ.js", "source.js", "archive.js", "enhance.js"])
        self.assertFalse(set(scripts()) & set(LEGACY_JS), "기본 화면이 이전 화면 스크립트를 읽음")

    def test_no_top_level_name_collisions(self):
        for page in ("index.html", "legacy.html"):
            with self.subTest(page=page):
                self._collisions(page)

    def _collisions(self, page):
        seen = {}
        dup = []
        for f in scripts(page):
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

    def test_policy_integrity(self):
        """38차 화면 사례(B01–B06 · E01–E03 · F01): 두 브라우저 세션, 다른 데이터 폴더의 「다른 앱」으로 가져오기까지(1366×768)."""
        out = self._run("policy_integrity.js", "ALL OK", servers=2)
        cases = next((ln.split(" ", 1)[1] for ln in out.splitlines() if ln.startswith("CASES ")), "")
        self.assertEqual(cases.split(","), ["B01", "B02", "B03", "B04", "B05", "B06", "E01", "E02", "E03", "F01"])

    def test_roadmap39(self):
        """39차 엑셀 원본 실사용(1366×768): 첫 화면 → 오류 사본 → 기획자 수정 엑셀 올리기 → 실행 → 검토선·그래프 → 73분 역산 →
        신규 품목·콘텐츠 상세(엑셀 칸) → 확장판과 비교 → 검토 묶음 → 다른 탭에서 다시 열기 → 잘못된 파일 거부."""
        out = self._run("roadmap39.js", "ALL OK")
        for tag in ("[R-FIRST]", "[R-VALIDATE]", "[R-ERRORS]", "[R-RESULT]", "[R-CHECK]", "[R-ITEM]", "[R-CONTENT]", "[R-COMPARE]", "[R-BUNDLE]",
                    "[R-POLICY]", "[R-PLAN]", "[R-GROWTH]"):                   # 40차: 정책 판정·역산 배분·실제 성장 그래프
            self.assertIn(tag, out)

    def test_econ41(self):
        """41차 경제 실험 화면(1366×768 · 1920×1080): 첫 화면 구조 → 1~3 단계 → 실험 2조건 실행(미실행→실행 중→완료) →
        비교표 = 서버 = 원장, 시간 흐름 2조건, 소비처 → 단계 → 원장 항등식, 성장 누적, 시간 로드맵, 잘못된 변수 → 오류."""
        out = self._run("econ41.js", "ALL OK")
        for tag in ("[E-FIRST]", "[E-RUN]", "[E-STATE]", "[E-TABLE]", "[E-FLOW]", "[E-SINK]", "[E-GROWTH]", "[E-ROAD]", "[E-LEDGER]"):
            self.assertIn(tag, out)

    def test_econ42(self):
        """42차 경제 실험 사용자 흐름(1366×768 · 1920×1080): 엑셀 조건 복사 → 이름으로 콘텐츠·성장 단계 고치기(키 입력 없음) →
        변경 전→후·실제 활성 성장 → 조건 파일 저장·불러오기 → 실행·재실행 → 관측 시각 변경·관측 종료 → 소비처 단계 드릴 = 원장 →
        현재 보기·전체 엑셀 파일 비교 → 줄바꿈 없음 → 원본 전환 상태 정리."""
        out = self._run("econ42.js", "ALL OK")
        for tag in ("[E-EDIT]", "[E-STATE]", "[E-TABLE]", "[E-SINK]", "[E-LEDGER]", "[E-EXPORT]"):
            self.assertIn(tag, out)

    def test_econ45(self):
        """45차 화면 정리(1366×768 · 1920×1080): 시작 화면·주 메뉴 3개·검증 전용 파일 숨김 → 원본 전환 초기화 → 조회 전용 지도 →
        보상 정책 웹 편집(새 판)·정책 엑셀 받기 → 엑셀 고쳐 올리기 3자 비교(4·5·6) → 동시 편집 409 → 조건별 정책 판정 →
        E08 복사(내부 키 없음) → 이전 화면 쓰기 410·이전 자료 읽기 전용 → 가로 넘침 없음."""
        out = self._run("econ45.js", "ALL OK")
        for tag in ("[T03]", "[T04]", "[T05]", "[T06]", "[T07]", "[T09]", "[T10]", "[T11]", "[T12]", "[T13]", "[T15]", "[T17]"):
            self.assertIn(tag, out)

    def test_heroes47(self):
        """47차 R27 실제 브라우저 전체 흐름(1366×768): 마영전 경제 원본 선택 → 시간표·콘텐츠·품목·성장·지도 → 자료 상태(전체 DB 검색·
        실행 가능 필터·제외 사유) → 기준 실행 → 조건 바꿔 비교 실행 → 그래프 → 품목 바꾸기 → 원장 항등식 → 성장 정지·부족 →
        전체 엑셀 받기 → 서버 재시작 → 같은 결과. 스크립트가 자기 서버를 띄우고 재시작한다."""
        out = self._run("heroes47.js", "ALL OK")
        for tag in ("[H47-FLOW]", "[H47-STATUS]", "[H47-RUN]", "[H47-LEDGER]", "[H47-STALL]", "[H47-EXPORT]", "[H47-RESTART]"):
            self.assertIn(tag, out)

    def test_tempo48(self):
        """48차 첫 회차 성장 템포 전체 흐름(1366×768): 엑셀 올리기 → 기준 고치기 → 기준안 실행 → 로드맵 → 지연 구간 → 부족 재료 → 원장 →
        한 값만 바꾼 비교안 → 전후 비교 → 결과 엑셀 → 기준만 재평가 → 재시작 → 기준 없는 원본 안내. 스크립트가 자기 서버를 띄운다."""
        out = self._run("tempo48.js", "ALL OK")
        for tag in self.T48:
            self.assertIn(tag, out)

    def test_tempo50(self):
        """50차 보급 장비 경로 원본도 같은 화면에서 끝까지 된다: 48차와 같은 스크립트에 원본만 바꿔 넣는다."""
        out = self._run("tempo48.js", "ALL OK", WB="heroes_kr_supply_50.xlsx")
        for tag in self.T48:
            self.assertIn(tag, out)

    def test_heroes51(self):
        """51차 제품 화면(1366×768): 시작 화면은 마영전 원본만 → 비시즌 경로 A 실행 → 성장 순서표 → 줄 상세(곡선·주간 수령·수지·교환 양쪽·원본 행·원장) →
        인장 가격을 고친 엑셀 올리기 → 다시 실행 → 구매 수·재고·원장 변동 → 내보내기 → 서버 재시작. 스크립트가 자기 서버를 띄운다."""
        out = self._run("heroes51.js", "ALL OK")
        for tag in ("[H51-START]", "[H51-RUN]", "[H51-STEP]", "[H51-ROW]", "[H51-LEDGER]", "[H51-PRICE]", "[H51-XLSX]", "[H51-RESTART]"):
            self.assertIn(tag, out)

    def test_heroes52(self):
        """52차 화면(1366×768 · 390×844): 최신 원본 먼저 → 재화 흐름(정책 판정·나오는 곳·드는 곳·콘텐츠별 지급) → 조건·접속 시간 → 실패와 되돌리기 → 고친 엑셀 → 재시작 →
        실행 전 규모 확인·큰 실행 되묻기 → 실행 → 순서표 너비 → 화면 규칙(대비·누르는 크기·입력칸 이름·가로 넘침)·키보드. 스크립트가 자기 서버를 띄운다."""
        out = self._run("heroes52.js", "ALL OK")
        for tag in ("[H52-START]", "[H52-FLOW]", "[H52-EDIT]", "[H52-RUN]", "[H52-UX]"):
            self.assertIn(tag, out)

    def test_enhance53(self):
        """53차 강화 설계(1366×768 · 390×844): 첫 화면에서 보정 +6 ↔ +5 → 가상 예시·단가 → 혼합안 저장·다시 열기·판 충돌 → 경로 적용·원장 → 대체 복제 → 못 실행하는 안 → 엑셀·재시작."""
        out = self._run("enhance53.js", "ALL OK")
        for tag in ("[E53-FIRST]", "[E53-VIRTUAL]", "[E53-SAVE]", "[E53-CONFLICT]", "[E53-PATH]", "[E53-LEDGER]", "[E53-SWAP]", "[E53-FAIL]", "[E53-XLSX]", "[E53-RESTART]", "[E53-PHONE]"):
            self.assertIn(tag, out)

    T48 = ("[T48-START]", "[T48-LOAD]", "[T48-CRIT]", "[T48-PLAN]", "[T48-FLOW]", "[T48-SEG]", "[T48-LEDGER]", "[T48-DELTA]", "[T48-XLSX]", "[T48-RESTART]", "[T48-ECON]")

    # 45차: 이전 화면 시험(흐름 편집·플레이 실험·검토·보상 정책 문서·로드맵 실행)은 그 화면이 「이전 자료」로 옮겨져
    # 기본 서버에서 쓰기가 막히므로, 같은 단언 그대로 호환 모드(serve --legacy, legacy.html)에서 돌린다.
    # 기본 서버의 쓰기 차단과 새 화면은 econ41·econ42·econ45가 기본 모드에서 확인한다.
    LEGACY_SCRIPTS = ("ui_regression.js", "review_scenario.js", "policy_scenario.js", "policy_integrity.js", "roadmap39.js")

    # 51차: 제품 서버는 마영전 원본만 목록에 보인다. 마지막 등대 예시로 짠 화면 시험은 단언을 그대로 두고 시험용 목록(--fixtures)에서 돌린다.
    # 제품 목록(마영전만)은 heroes51.js가 확인한다.
    FIXTURE_SCRIPTS = ("econ41.js", "econ42.js", "econ45.js")

    def _run(self, script, ok_mark, servers=1, **extra):
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        dirs, procs, bases = [], [], []
        try:
            for _ in range(servers):                     # 서버마다 따로 만든 임시 데이터 폴더(사용자 webdata는 쓰지 않는다)
                d = tempfile.TemporaryDirectory(prefix="growthsim-ui-")
                dirs.append(d)
                port = _free_port()
                procs.append(subprocess.Popen([sys.executable, "-m", "growthsim", "serve", "--host", "127.0.0.1", "--port", str(port),
                                               "--data-dir", d.name, "--workers", "2"]
                                              + (["--legacy"] if script in self.LEGACY_SCRIPTS else [])
                                              + (["--fixtures"] if script in self.FIXTURE_SCRIPTS else []), cwd=ROOT, env=env,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                bases.append(f"http://127.0.0.1:{port}")
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for base in bases:
                for _ in range(100):
                    try:
                        op.open(f"{base}/api/health", timeout=1).read()
                        break
                    except OSError:
                        time.sleep(0.2)
            benv = {**env, "BASE": bases[0], "PYTHON": sys.executable, **extra}
            if len(bases) > 1:
                benv["BASE2"] = bases[1]
            r = subprocess.run(["node", script], cwd=ROOT / "tests" / "browser", capture_output=True,
                               text=True, encoding="utf-8", timeout=2400, env=benv)
            ev = os.environ.get("POLICY_EVIDENCE_DIR")             # tools/verify_policy.py: 화면 시험 출력도 증거로 남긴다
            if ev:
                Path(ev, f"browser_{Path(script).stem}{''.join('_' + Path(v).stem for v in extra.values())}.log").write_text(r.stdout + ("\n[stderr]\n" + r.stderr if r.stderr else ""),
                                                                       encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout[-6000:] + r.stderr[-3000:])
            self.assertIn(ok_mark, r.stdout)
            return r.stdout
        finally:
            for srv in procs:
                srv.terminate()
                try:
                    srv.wait(10)
                except subprocess.TimeoutExpired:
                    srv.kill()
            for d in dirs:
                d.cleanup()


if __name__ == "__main__":
    unittest.main()
