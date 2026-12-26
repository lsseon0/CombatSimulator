"""제출용 웹 데모(portfolio/): 화면에 나오는 숫자를 원본 엑셀과 따로 대조한다.

기대값은 여기서 openpyxl로 원본을 직접 읽어 만든다(portfolio/build.py와 growthsim.xlsx를 쓰지 않는다).
"""
import contextlib
import functools
import hashlib
import http.server
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PORT = ROOT / "portfolio"
SITE = PORT / "site"
BOOK = "docs/52-money-flow/comparison.xlsx"
COL = {"n": "표본", "done": "달성", "ontime": "기한 내 달성률", "mean": "달성자 평균", "p50": "P50", "p90": "P90", "p95": "P95", "miss": "미달", "prev50": "직전 뒤 P50",
       "prev90": "직전 뒤 P90", "idle50": "무투자 P50", "idle90": "무투자 P90", "idlemax": "무투자 최대", "dmean": "경과일 평균(달성자)", "d50": "경과일 P50", "d90": "경과일 P90"}


def load_build():
    sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
    spec = importlib.util.spec_from_file_location("portfolio_build", PORT / "build.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@functools.lru_cache(None)
def workbook_rows():
    """(경로, 조건, 하루 접속 분, 순서) → 원본 행. 열은 4행 이름으로 찾는다."""
    import openpyxl
    ws = openpyxl.load_workbook(ROOT / BOOK, read_only=True, data_only=True)["성장순서표"]
    it = ws.iter_rows(min_row=4, values_only=True)
    head = list(next(it))
    out, count = {}, 0
    for v in it:
        if v[0] is None:
            continue
        r = dict(zip(head, v))
        count += 1
        key = (re.match(r"경로 (\w)", r["경로"]).group(1), r["조건"], int(re.search(r"_(\d+)$", r["하루 접속"]).group(1)), r["순서"])
        if key in out:
            assert {k: x for k, x in out[key].items() if k != "하루 접속"} == {k: x for k, x in r.items() if k != "하루 접속"}, key
        out[key] = r
    return out, count


@functools.lru_cache(None)
def demo():
    return json.loads((SITE / "data" / "demo.json").read_text(encoding="utf-8"))


def names():
    """화면 id → 원본 이름."""
    d = demo()
    return {r["id"]: (r["id"].upper(), {c["id"]: c["key"] for c in r["conds"]}, r) for r in d["routes"]}


def half_up(v, nd="1"):
    return Decimal(str(v)).quantize(Decimal(nd), ROUND_HALF_UP)


def text(v, unit):
    return "미도달" if v == "미도달" else f"{int(half_up(v)):,}{unit}"


def pct(v):
    s = f"{half_up(Decimal(str(v)) * 100, '0.1')}"
    return (s[:-2] if s.endswith(".0") else s) + "%"


def table_row(r):
    """「표」 보기에서 한 조건 한 줄에 나와야 하는 글자."""
    return [pct(r["기한 내 달성률"]), "달성한 사람 없음" if r["달성자 평균"] is None else text(r["달성자 평균"], "분"), text(r["P50"], "분"), text(r["P90"], "분"), text(r["P95"], "분"),
            text(r["경과일 P50"], "일"), text(r["경과일 P90"], "일"), f"{r['미달']:,}명"]


class Data(unittest.TestCase):
    def test_every_row_equals_workbook(self):
        rows, count = workbook_rows()
        d, seen = demo(), set()
        for c in d["combos"]:
            R, conds, route = names()[c["route"]]
            self.assertEqual(len(c["rows"]), len(route["goals"]))
            for g, v in zip(route["goals"], c["rows"], strict=True):
                key = (R, conds[c["cond"]], c["minutes"], g["no"])
                self.assertNotIn(key, seen, "같은 조합이 두 번 있음")
                seen.add(key)
                src, got = rows[key], dict(zip(d["fields"], v, strict=True))
                self.assertEqual((g["cond"], g["plan"]), (src["성장 조건"], src["목표 분"]))
                for f, col in COL.items():
                    a, b = got[f], src[col]
                    if isinstance(b, (int, float)):
                        self.assertIsInstance(a, (int, float), (key, col))
                        self.assertAlmostEqual(a, b, places=5, msg=(key, col))
                    else:
                        self.assertEqual(a, b, (key, col))
                self.assertLessEqual(got["ontime"], 1)
        self.assertEqual(seen, set(rows), "빠진 행")
        self.assertEqual((count, len({k[:2] for k in rows}), len({k[:3] for k in rows})), (621, 26, 38))
        self.assertEqual(len(d["combos"]), 38)

    def test_three_cases_from_workbook(self):
        rows, _ = workbook_rows()
        goal = next(k[3] for k, r in rows.items() if k[:3] == ("A", "N01", 120) and r["성장 목표"] == "115레벨 무기 +15")
        at = lambda c, m, col: rows[("A", c, m, goal)][col]
        self.assertEqual([at("N01", 120, "P50"), at("U4", 120, "P50"), at("N01", 120, "경과일 P50"), at("U4", 120, "경과일 P50")], [3263, 1836, 29, 28])
        self.assertEqual([at("N01", 120, "P50"), at("U8", 120, "P50"), at("N01", 120, "P90"), at("U8", 120, "P90")], [3263, 3038, 4103, 4103])
        self.assertEqual([at("N01", m, "경과일 P50") for m in (60, 120, 240)], [36, 29, 23])
        self.assertEqual([(c["id"], c["goal"]) for c in demo()["cases"]], [("raid", goal), ("stone", goal), ("time", goal)])

    def test_deals_only_where_report_has_them(self):
        md = (ROOT / "docs/52-money-flow/report.md").read_text(encoding="utf-8")
        md = md[md.index("## 실제로 오간 재화"):].split("\n## ")[0]
        want = {}
        for b in md.split("\n### ")[1:]:
            m = re.match(r"경로 (\w).*? · (\w\d+) ", b)
            for ln in b.splitlines():
                c = [x.strip() for x in ln.strip("|").split("|")]
                if ln.startswith("| ") and len(c) == 6 and c[0] != "품목":
                    want[(m.group(1), m.group(2), c[0])] = [float(c[i].replace(",", "")) for i in (1, 3, 5)]
        got = {(r["id"].upper(), names()[r["id"]][1][c], it): [x["in"], x["out"], x["end"]] for r in demo()["routes"] for c, t in r["deals"].items() for it, x in t.items()}
        self.assertTrue(want)
        self.assertEqual(got, want)
        self.assertNotIn("raid", demo()["routes"][0]["deals"], "집계하지 않은 조건에 거래를 만들면 안 된다")

    def test_groups_add_up(self):
        for r in demo()["routes"]:
            for c, t in r["deals"].items():
                for it, x in t.items():
                    total = sum(g["q"] for g in x["by"]["groups"]) + (x["by"]["rest"][1] if x["by"]["rest"] else 0)
                    n = len(x["by"]["groups"]) + 1
                    self.assertAlmostEqual(total, x["in"], delta=max(0.1 * n, x["in"] * 1e-6), msg=(r["id"], c, it))


class Build(unittest.TestCase):
    def setUp(self):
        self.b = load_build()

    def run_main(self, *argv, data=None, site=None):
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out), contextlib.ExitStack() as st:
            if data:
                st.enter_context(mock.patch.object(self.b, "read_sources", lambda: data))
            if site:
                st.enter_context(mock.patch.object(self.b, "SITE", site))
            return self.b.main(list(argv)), err.getvalue()

    def edited(self, change):
        import openpyxl
        data = dict(self.b.read_sources())
        wb = openpyxl.load_workbook(io.BytesIO(data[BOOK]))
        change(wb)
        f = io.BytesIO()
        wb.save(f)
        data[BOOK] = f.getvalue()
        return data

    def test_check_matches_sources(self):
        self.assertEqual(self.run_main("--check"), (0, ""))
        rec = json.loads((SITE / "data" / "build.json").read_text(encoding="utf-8"))
        self.assertRegex(rec["커밋"], r"^[0-9a-f]{40}$")
        self.assertEqual({x["파일"]: x["sha256"] for x in rec["원본"]}, {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in self.b.SOURCES})

    def test_edited_source_fails_check(self):
        """원본을 고치고 화면 자료를 다시 만들지 않으면 --check가 실패한다."""
        def change(wb):
            ws = wb["규칙근거"]
            ws.cell(5, 2).value = "시험에서 고친 규칙 이름"
        code, err = self.run_main("--check", data=self.edited(change))
        self.assertEqual(code, 1)
        self.assertIn("멈춤", err)

    def test_broken_source_keeps_files(self):
        """열 이름이 없거나 값이 어긋나면 이유를 말하고 멈추며, 있던 자료를 건드리지 않는다."""
        def drop(wb):
            ws = wb["성장순서표"]
            next(c for c in ws[4] if c.value == "P90").value = "아흔"

        def percent(wb):
            ws = wb["성장순서표"]
            col = next(c.column for c in ws[4] if c.value == "기한 내 달성률")
            ws.cell(5, col).value = 100.0

        def nan(wb):
            ws = wb["성장순서표"]
            col = next(c.column for c in ws[4] if c.value == "P50")
            ws.cell(5, col).value = "NaN"
        with tempfile.TemporaryDirectory() as d:
            site = Path(d) / "site"
            shutil.copytree(SITE, site)
            before = {p.name: p.read_bytes() for p in (site / "data").iterdir()}
            for name, change, word in (("열 없음", drop, "P90"), ("퍼센트 두 번", percent, "기한 내 달성률"), ("숫자 아님", nan, "NaN")):
                with self.subTest(name):
                    code, err = self.run_main(data=self.edited(change), site=site)
                    self.assertEqual(code, 1)
                    self.assertIn(word, err)
                    self.assertEqual({p.name: p.read_bytes() for p in (site / "data").iterdir()}, before)

    def test_only_allowed_files_are_published(self):
        have = {p.relative_to(SITE).as_posix() for p in SITE.rglob("*") if p.is_file()}
        self.assertEqual(have, set(self.b.ALLOW))
        self.assertFalse([p for p in have if re.search(r"\.(xlsx|db|py|md|csv|gz|env)$", p)])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_main("--out", d + "/out")[0], 0)
            self.assertEqual({p.relative_to(d + "/out").as_posix() for p in Path(d, "out").rglob("*") if p.is_file()}, set(self.b.ALLOW))
            site = Path(d) / "site"
            shutil.copytree(SITE, site)
            (site / "notes.db").write_bytes(b"x")
            self.assertEqual(self.b.check_site.__defaults__, (SITE,))
            with self.assertRaises(self.b.BuildError):
                self.b.check_site(site)

    def test_no_secrets_paths_or_external_resources(self):
        for p in SITE.rglob("*"):
            if p.suffix not in (".html", ".js", ".css", ".json", ".svg"):
                continue
            t = p.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"/home/|/root/|[A-Z]:\\\\|/tmp/|webdata|test_[0-9a-f]{32}|api[_-]?key|[\w.]+@[\w-]+\.\w+", t, re.I), p.name)
            if p.suffix in (".html", ".css"):
                self.assertIsNone(re.search(r"(?:src|href)=\"(?:https?:)?//|url\(\"?(?:https?:)?//|@import|=\"/", t), f"{p.name}: 외부·절대 주소")
        js = (SITE / "app.js").read_text(encoding="utf-8") + (SITE / "model.js").read_text(encoding="utf-8")
        self.assertNotRegex(js, r"innerHTML|insertAdjacentHTML|document\.write|eval\(")
        self.assertNotRegex((SITE / "design.js").read_text(encoding="utf-8"), r"innerHTML|insertAdjacentHTML|document\.write|eval\(")
        self.assertNotRegex((SITE / "enhance_ui.js").read_text(encoding="utf-8"), r"insertAdjacentHTML|document\.write|eval\(|style=|\bon\w+=")      # 화면 정책(CSP)이 막는 것
        self.assertEqual(sorted(set(re.findall(r"https?://[^\"'` ]+", js))), ["http://www.w3.org/2000/svg"])

    def test_results_are_not_written_in_screen_code(self):
        """결과 숫자와 조건 키를 화면 코드·이름표에 적지 않는다."""
        t = "".join((SITE / f).read_text(encoding="utf-8") for f in ("app.js", "model.js", "index.html"))
        t += (PORT / "labels.json").read_text(encoding="utf-8").split('"conditions"')[1].split('"cases"')[0].replace("N01", "", 1)
        for unit in ("f * 1000) / 10", "}, 1800);"):              # 결과가 아닌 수: 소수 첫째 자리 반올림, 안내 글자가 머무는 시간
            self.assertEqual(t.count(unit), 1)
            t = t.replace(unit, "")
        rows, _ = workbook_rows()
        hit = {str(v) for r in rows.values() for v in (r["P50"], r["P90"], r["P95"]) if isinstance(v, (int, float)) and v >= 1000 for v in (int(v), f"{int(v):,}")}
        self.assertEqual([h for h in sorted(hit) if re.search(rf"(?<!\d){re.escape(h)}(?!\d)", re.sub(r"<svg.*?</svg>", "", t))], [])
        js = (SITE / "app.js").read_text(encoding="utf-8") + (SITE / "model.js").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b[NMULV]\d{1,2}\b(?!\d)", re.sub(r'"M[^"]*"|`M\$[^`]*`', "", js)))

    def test_design_page_uses_the_same_screen_and_values_as_the_tool(self):
        """강화 설계: 화면 파일은 본편과 한 글자까지 같고, 처음 값은 원본 엑셀의 확률·비용이며, 경로 결과는 같은 원본으로 1,000명을 돌린 것이다."""
        import openpyxl
        for f in ("enhance_ui.js", "enhance_ui.css"):
            self.assertEqual((SITE / f).read_bytes(), (ROOT / "growthsim/web/static" / f).read_bytes())
        src = ROOT / "packs/workbook/heroes_kr_route_a_52.xlsx"
        base = json.loads((SITE / "data/enhance.json").read_text(encoding="utf-8"))
        path = json.loads((SITE / "data/path.json").read_text(encoding="utf-8"))
        want = hashlib.sha256(src.read_bytes()).hexdigest()
        self.assertEqual((base["source"]["sha"], path["sha"]), (want, want))
        d = base["design"]
        self.assertEqual({s["to"]: s["rates"] for s in d["steps"]}, {13: [35, 37, 40, 100], 14: [30, 32, 35, 40, 100], 15: [25, 27, 30, 35, 38, 100]})                          # N7527
        self.assertEqual({s["to"]: sorted(s["cost"].values()) for s in d["steps"]}, {13: [8, 8, 107000], 14: [9, 9, 123000], 15: [10, 10, 141000]})                                  # G68
        self.assertEqual({k: (a["up"], a["level"], a["cap"]) for k, a in d["aids"].items()}, {"basic": (3, "공식", 14), "high": (6, "이용자 글", 14)})
        self.assertEqual({(x["samples"], x["tech"]) for x in path["docs"].values()}, {(1000, 0)})
        wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
        self.assertIn("성장단계", " ".join(wb.sheetnames).replace(" ", ""))
        for r in path["runs"]:
            for p in path["docs"][r["run"]]["plans"]:
                for x in p["use"]["flows"]:
                    self.assertAlmostEqual(x["open"] + x["got"] - x["spent"], x["left"], delta=max(1e-6 * max(x["got"], 1), 1e-6), msg=(p["name"], x["name"]))
                    self.assertAlmostEqual(sum(v[1] for v in x["out"]), x["spent"], delta=max(1e-6 * max(x["spent"], 1), 1e-6))
                self.assertTrue(all(y["identity_ok"] for y in path["people"][r["run"]][p["cond"]].values()))

    def test_stale_path_result_is_refused(self):
        """원본이 바뀌었는데 경로 결과를 다시 돌리지 않으면 멈춘다."""
        data = dict(self.b.read_sources())
        k = self.b.ENH["path"]
        data[k] = data[k].replace(json.loads(data[k])["sha"].encode(), b"0" * 64)
        code, err = self.run_main("--check", data=data)
        self.assertEqual(code, 1)
        self.assertIn("tools/heroes53", err)

    def test_fonts_have_every_character(self):
        spec = importlib.util.spec_from_file_location("portfolio_fonts", PORT / "fonts.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        rec = json.loads((PORT / "fonts.json").read_text(encoding="utf-8"))
        for f in ("title.woff2", "text.woff2"):
            self.assertEqual(hashlib.sha256((SITE / "fonts" / f).read_bytes()).hexdigest(), rec[f]["sha256"])
        lost = set(m.chars()) - set(rec["text.woff2"]["글자"])
        self.assertEqual(sorted(lost), [], "글꼴에 없는 글자: portfolio/fonts.py를 다시 돌리세요")


class Workflow(unittest.TestCase):
    def test_pages_is_manual_and_checks_first(self):
        t = (ROOT / ".github" / "workflows" / "portfolio-pages.yml").read_text(encoding="utf-8")
        on = t[t.index("\non:"):t.index("\npermissions:")]
        self.assertIn("workflow_dispatch", on)
        self.assertNotRegex(on, r"push|schedule|pull_request")
        self.assertLess(t.index("build.py --check"), t.index("upload-pages-artifact"))


class Handler(http.server.SimpleHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def send_response(self, code, message=None):
        Handler.seen.append((code, self.path))
        super().send_response(code, message)


class Browser(unittest.TestCase):
    @unittest.skipIf(os.environ.get("GROWTHSIM_SKIP_BROWSER") == "1", "GROWTHSIM_SKIP_BROWSER=1")
    def test_browser_under_pages_subpath(self):
        """GitHub Pages처럼 /CombatSimulator/ 아래에 배포 폴더만 두고 화면을 연다. 화면의 글자를 엑셀에서 만든 기대 글자와 비교한다."""
        rows, _ = workbook_rows()
        ids = {R: {k: c for c, k in conds.items()} for R, conds, _ in names().values()}
        want = {f"{R.lower()}/{ids[R][c]}/{m}/{no}": {"cells": table_row(r), "p50": r["P50"], "d50": r["경과일 P50"], "p90": r["P90"], "d90": r["경과일 P90"], "plan": text(r["목표 분"], "분")} for (R, c, m, no), r in rows.items()}
        with tempfile.TemporaryDirectory(prefix="portfolio-") as d:
            r = subprocess.run([sys.executable, str(PORT / "build.py"), "--out", f"{d}/www/CombatSimulator"], capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            Path(d, "want.json").write_text(json.dumps(want, ensure_ascii=False), encoding="utf-8")
            Handler.seen = []
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=f"{d}/www"))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                env = {**os.environ, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", "BASE": f"http://127.0.0.1:{srv.server_address[1]}/CombatSimulator/", "WANT": f"{d}/want.json"}
                runs = {n: subprocess.run(["node", f"{n}.js"], cwd=ROOT / "tests" / "browser", capture_output=True, text=True, encoding="utf-8", timeout=900, env={**env, "PATHS": str(SITE / "data/path.json")}) for n in ("portfolio", "portfolio_enhance")}
            finally:
                srv.shutdown()
                srv.server_close()
            ev = os.environ.get("POLICY_EVIDENCE_DIR")
            for n, r in runs.items():
                if ev:
                    Path(ev, f"browser_{n}.log").write_text(r.stdout + ("\n[stderr]\n" + r.stderr if r.stderr else ""), encoding="utf-8")
            for n, mark in (("portfolio", "PORTFOLIO OK"), ("portfolio_enhance", "PORTFOLIO ENHANCE OK")):
                self.assertEqual(runs[n].returncode, 0, runs[n].stdout[-6000:] + runs[n].stderr[-3000:])
                self.assertIn(mark, runs[n].stdout)
            self.assertEqual([x for x in Handler.seen if x[0] >= 400 or not x[1].startswith("/CombatSimulator/")], [])


if __name__ == "__main__":
    unittest.main()
