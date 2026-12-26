"""Windows 원클릭 실행(Start-EconomySimulator.cmd → growthsim serve --open) 회귀 테스트.

실제 서버 프로세스를 띄워 확인한다. 설치 폴더는 공백·한글이 들어간 임시 경로로 복사하고, 브라우저 열기는
BROWSER 환경 변수로 기록 스크립트를 가리켜 센다(webbrowser 모듈 표준 동작).
- 처음 실행: 서버가 준비된 뒤 브라우저가 한 번 열린다. 데이터는 설치 폴더의 webdata(기존 초안이 그대로 보인다).
- 다시 실행(두 번 누름): 새 서버를 띄우지 않고 브라우저만 다시 연다. 거의 동시에 두 번 눌러도 서버는 하나.
- 다른 프로그램이 포트를 쓰면 종료 코드 2와 원인, 다른 폴더의 사본이면 3(포트를 직접 지정한 경우).
- 포트를 지정하지 않은 원클릭 실행(인자 없는 .cmd = --auto-port, 또는 --port 생략)은 기본 포트가 막혀 있으면
  다음 빈 포트로 연다. 다시 누르면 그 포트의 이 폴더 서버를 찾아 브라우저만 연다.
- pull로 코드가 바뀐 뒤 다시 누르면: 예전 서버(진행 중 실행 없음)를 끄고 새 코드로 띄운다(예전 서버는 새 화면의 API를 몰라 「없는 주소」).
- .cmd: CRLF, 실행 파일 폴더로 이동, py -3 → python 순서, 127.0.0.1 · 8765 · --open.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CMD = ROOT / "Start-EconomySimulator.cmd"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def health(port):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(f"http://127.0.0.1:{port}/api/health", timeout=3) as r:
        return json.loads(r.read())


def install_copy(base: Path, name: str) -> Path:
    """설치 폴더 사본(엔진·팩만). 공백이 든 경로."""
    dst = base / name
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "growthsim", dst / "growthsim", ignore=ign)
    shutil.copytree(ROOT / "packs", dst / "packs", ignore=ign)
    return dst


@unittest.skipIf(os.name == "nt", "POSIX에서 BROWSER 기록 스크립트로 확인(Windows는 수동 확인)")
class OneClickLaunch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="combat sim ")
        cls.base = Path(cls.tmp.name) / "내 문서 폴더"
        cls.inst = install_copy(cls.base, "Combat Simulator")
        cls.log = Path(cls.tmp.name) / "opened.txt"
        rec = Path(cls.tmp.name) / "rec browser.sh"
        rec.write_text(f'#!/bin/sh\necho "$1" >> "{cls.log}"\n', encoding="utf-8")
        rec.chmod(0o755)
        cls.env = {**os.environ, "BROWSER": f"'{rec}' %s", "PYTHONDONTWRITEBYTECODE": "1",
                   "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        cls.env.pop("PYTHONPATH", None)
        cls.procs = []

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
        cls.tmp.cleanup()

    def launch(self, port, cwd=None, wait=False):
        p = subprocess.Popen([sys.executable, "-m", "growthsim", "serve", "--host", "127.0.0.1", "--port", str(port),
                              "--open", "--workers", "1"], cwd=cwd or self.inst, env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        self.procs.append(p)
        if wait:
            out, _ = p.communicate(timeout=60)
            return p.returncode, out
        return p

    def opened(self):
        return self.log.read_text(encoding="utf-8").split() if self.log.exists() else []

    def wait_opened(self, n, timeout=30):
        t = time.time()
        while time.time() - t < timeout:
            if len(self.opened()) >= n:
                return self.opened()
            time.sleep(0.2)
        self.fail(f"브라우저가 {n}번 열리지 않았습니다: {self.opened()}")

    def test_1_first_start_then_second_click(self):
        # 기존 초안·실행 기록이 있는 설치 폴더: 그대로 보여야 한다
        drafts = self.inst / "webdata" / "drafts"
        drafts.mkdir(parents=True)
        (drafts / "aaaaaaaaaaaa.json").write_text(json.dumps(
            {"id": "aaaaaaaaaaaa", "study": "campaign", "name": "기존 초안", "patch": {}, "created": "2026-01-01T00:00:00",
             "updated": "2026-01-01T00:00:00"}, ensure_ascii=False), encoding="utf-8")
        start = len(self.opened())
        port = free_port()
        a = self.launch(port)
        urls = self.wait_opened(start + 1)
        self.assertEqual(urls[-1], f"http://127.0.0.1:{port}/")
        h = health(port)                                      # 브라우저를 열 때 이미 응답한다
        self.assertEqual(h["app"], "growthsim")
        self.assertEqual(h["pid"], a.pid)
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(f"http://127.0.0.1:{port}/api/drafts", timeout=5) as r:
            self.assertIn("기존 초안", [d["name"] for d in json.loads(r.read())])
        with op.open(f"http://127.0.0.1:{port}/", timeout=5) as r:      # 45차(T25): 첫 화면 = shell.js, 이전 화면 = legacy.html의 app.js
            self.assertIn("/static/shell.js", r.read().decode("utf-8"))
        with op.open(f"http://127.0.0.1:{port}/legacy.html", timeout=5) as r:
            self.assertIn("/static/app.js", r.read().decode("utf-8"))
        # 두 번째 더블클릭: 브라우저만 다시 열고 바로 끝난다. 서버는 그대로 하나.
        rc, out = self.launch(port, wait=True)
        self.assertEqual(rc, 0, out)
        self.assertIn("이미 실행 중", out)
        self.assertEqual(len(self.opened()), start + 2)
        self.assertEqual(health(port)["pid"], a.pid)
        self.assertIsNone(a.poll())
        a.terminate()
        a.wait(10)

    def test_2_double_click_at_once(self):
        start = len(self.opened())
        port = free_port()
        a, b = self.launch(port), self.launch(port)
        self.wait_opened(start + 2)
        pid = health(port)["pid"]
        time.sleep(1)
        alive = [p for p in (a, b) if p.poll() is None]
        self.assertEqual([p.pid for p in alive], [pid])         # 서버 하나만 남는다
        done = [p for p in (a, b) if p.poll() is not None][0]
        self.assertEqual(done.returncode, 0, done.stdout.read())
        alive[0].terminate()
        alive[0].wait(10)

    def test_3_port_used_by_other_program(self):
        port = free_port()
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))
            s.listen()
            start = len(self.opened())
            rc, out = self.launch(port, wait=True)
        self.assertEqual(rc, 2, out)
        self.assertIn("다른 프로그램", out)
        self.assertEqual(len(self.opened()), start)            # 엉뚱한 프로그램을 브라우저로 열지 않는다

    def test_4_port_used_by_another_copy(self):
        other = install_copy(self.base, "Other Copy")
        port = free_port()
        a = self.launch(port, cwd=other)
        for _ in range(100):
            try:
                health(port)
                break
            except OSError:
                time.sleep(0.1)
        rc, out = self.launch(port, wait=True)
        self.assertEqual(rc, 3, out)
        self.assertIn("다른 폴더", out)
        a.terminate()
        a.wait(10)

    def test_5_plain_serve_unchanged(self):
        """--open 없이 기존 growthsim serve는 브라우저를 열지 않는다."""
        port = free_port()
        start = len(self.opened())
        p = subprocess.Popen([sys.executable, "-m", "growthsim", "serve", "--port", str(port), "--workers", "1"],
                             cwd=self.inst, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        for _ in range(100):
            try:
                health(port)
                break
            except OSError:
                time.sleep(0.1)
        time.sleep(0.5)
        self.assertEqual(len(self.opened()), start)
        p.terminate()
        p.wait(10)


    def test_6_stale_server_after_pull_is_replaced(self):
        inst = install_copy(self.base, "Stale Copy")
        port = free_port()
        start = len(self.opened())
        a = self.launch(port, cwd=inst)
        self.wait_opened(start + 1)
        old = health(port)
        self.assertEqual(old["pid"], a.pid)
        self.assertFalse(old["busy"])
        g = inst / "growthsim" / "web" / "graph.py"             # pull로 서버 코드가 바뀐 상황
        g.write_text(g.read_text(encoding="utf-8") + "\n# updated\n", encoding="utf-8")
        b = self.launch(port, cwd=inst)
        self.wait_opened(start + 2)
        a.wait(15)                                              # 예전 서버는 꺼진다
        new = health(port)
        self.assertEqual(new["pid"], b.pid)
        self.assertNotEqual(new["code"], old["code"])
        rc, out = self.launch(port, cwd=inst, wait=True)        # 같은 코드면 예전처럼 브라우저만
        self.assertEqual(rc, 0, out)
        self.assertIn("이미 실행 중", out)
        b.terminate()
        b.wait(10)

    def test_7_default_port_busy_falls_back(self):
        """재현: 다른 프로그램이 기본 포트 8765를 쓰는 PC에서 포트를 지정하지 않고 실행하면 멈췄다(종료 코드 2)."""
        try:
            s = socket.socket()
            s.bind(("127.0.0.1", 8765))
        except OSError:
            s.close()
            self.fail("시험 환경에서 8765를 이미 다른 프로그램이 쓰고 있어 재현 조건을 만들 수 없습니다")
        with s:
            s.listen()
            start = len(self.opened())
            p = subprocess.Popen([sys.executable, "-m", "growthsim", "serve", "--host", "127.0.0.1", "--open",
                                  "--workers", "1"], cwd=self.inst, env=self.env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8")
            self.procs.append(p)
            for _ in range(900):
                if len(self.opened()) > start or p.poll() is not None:
                    break
                time.sleep(0.1)
            self.assertIsNone(p.poll(), p.stdout.read() if p.poll() is not None else "")
            url = self.wait_opened(start + 1)[-1]
            port = int(url.rstrip("/").rsplit(":", 1)[1])
            self.assertNotEqual(port, 8765)
            self.assertEqual(health(port)["pid"], p.pid)
            p.terminate()
            p.wait(10)

    def test_8_cmd_auto_port_reuses_running_server(self):
        """.cmd(인자 없음)가 쓰는 --auto-port: 막힌 포트를 건너뛰어 열고, 다시 누르면 그 서버를 찾아 브라우저만 연다."""
        port = free_port()
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))
            s.listen()
            start = len(self.opened())
            a = subprocess.Popen([sys.executable, "-m", "growthsim", "serve", "--host", "127.0.0.1", "--port", str(port),
                                  "--open", "--auto-port", "--workers", "1"], cwd=self.inst, env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
            self.procs.append(a)
            url = self.wait_opened(start + 1)[-1]
            used = int(url.rstrip("/").rsplit(":", 1)[1])
            self.assertGreater(used, port)
            self.assertEqual(health(used)["pid"], a.pid)
            b = subprocess.run([sys.executable, "-m", "growthsim", "serve", "--host", "127.0.0.1", "--port", str(port),
                                "--open", "--auto-port", "--workers", "1"], cwd=self.inst, env=self.env,
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
            self.assertIn("이미 실행 중", b.stdout)
            self.assertEqual(self.opened()[-1], url)
            self.assertEqual(health(used)["pid"], a.pid)
        a.terminate()
        a.wait(10)


class CmdFile(unittest.TestCase):
    def test_cmd_contract(self):
        raw = CMD.read_bytes()
        self.assertTrue(raw.isascii())                          # 코드 페이지와 무관하게 읽히도록 ASCII만
        text = raw.decode("ascii")
        if b"\r\n" in raw:                                      # 체크아웃 결과(Windows는 .gitattributes로 CRLF)
            self.assertNotIn("\n", text.replace("\r\n", ""))
        attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("*.cmd text eol=crlf", attrs)
        self.assertIn('cd /d "%~dp0"', text)                    # 실행 파일 폴더(공백 경로 따옴표)
        self.assertLess(text.index("py -3 -c"), text.index("python -c"))
        self.assertIn("sys.version_info >= (3, 10)", text)
        self.assertIn("-m growthsim serve --host 127.0.0.1 --port %PORT% --open", text)
        self.assertIn('set "PORT=8765"', text)
        self.assertIn("pause", text)                            # 오류면 창이 닫히지 않는다
        self.assertNotIn("--data-dir", text)                    # 기존 기본 데이터 폴더(webdata) 그대로


if __name__ == "__main__":
    unittest.main()
