"""보상 정책·지급·성장·이월 무결성 한 번에 검수(38차 §5).

    python tools/verify_policy.py --release           # 완료 판정용: 전체 시험 + 기준표 + 변조 탐지 + 증거
    python tools/verify_policy.py --quick             # 개발 중 빠른 확인(완료 판정 아님)
    python tools/verify_policy.py --check-evidence DIR  # 저장된 증거 폴더만 다시 검사

--release는 아래를 한 번씩만 실행한다(같은 시험을 두 번 돌리지 않는다).
1. 실행 판: 커밋·트리 해시, 작업 트리 깨끗함, Python·Node·Playwright 버전(tests/browser/package.json 고정), 브라우저 사용 가능.
2. 전체 시험: unittest discover -s tests 를 한 번 실행(단위·통합·브라우저·38차 사례·기준표 시험 포함).
   실패·오류·건너뜀·예상 실패·예상 밖 성공·시험 0건·중복 이름은 비정상 종료.
3. 시작판 435개 시험(docs/38-policy-integrity/baseline_tests_e4f502c.json)을 이름으로 대조: 하나라도 없거나 통과하지 않으면 실패.
4. 32개 사례(docs/38-policy-integrity/cases.json): 사례마다 연결된 시험이 실제로 실행·통과했는지, 화면 사례는
   policy_integrity.js 출력의 [사례 ID] 줄이 모두 ok인지. 사례 누락·중복·연결 시험 없음은 실패.
5. 기준표: 작은 기준 시험 6행·표준 3안 3행·D07·C01 내보내기를 증거(표본별 거래)에서 다시 세어 cases.json 기대값과 대조.
6. 등록부: growthsim/web/consumers.py와 실제 서버 경로·화면 호출·시험 대조.
7. 변조 탐지: 정상 증거의 복사본에 거래 1→9, 기초 38→34, 내보낸 계획 1→누락, 사례 하나 제거, 다른 커밋 기록 혼입을
   하나씩 넣고, 다섯 번 모두 검증기가 그 사례를 지목하며 실패하는지 확인. 하나라도 통과하면 실패.
증거는 매번 새 임시 폴더에 쓴다(경로는 마지막 줄에 출력). 사용자 저장소 내용·개인 경로는 넣지 않는다.
"""
import argparse
import copy
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "38-policy-integrity"
CASES_FILE = DOCS / "cases.json"
BASELINE_FILE = DOCS / "baseline_tests_e4f502c.json"
PKG_FILE = ROOT / "tests" / "browser" / "package.json"
CASE_IDS = [f"{g}{i:02d}" for g, n in (("A", 6), ("B", 6), ("C", 6), ("D", 8), ("E", 3), ("F", 3)) for i in range(1, n + 1)]
BROWSER_TEST = "test_browser.BrowserRegression.test_policy_integrity"
BAD_OUTCOMES = ("fail", "error", "skip", "expected_failure", "unexpected_success")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _git(*a):
    r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def scrub(text):
    """증거에 개인 경로를 남기지 않는다: 저장소·홈·임시 폴더 경로를 이름표로 바꾼다."""
    reps = [(str(ROOT), "<repo>"), (str(Path.home()), "<home>"), (tempfile.gettempdir(), "<tmp>")]
    for a, b in sorted(reps, key=lambda x: -len(x[0])):
        if a and len(a) > 1:
            text = text.replace(a, b).replace(a.replace("\\", "/"), b)
    text = re.sub(r"[A-Za-z]:\\Users\\[^\\\s\"']+", "<home>", text)
    return re.sub(r"/(?:home|Users)/[^/\s\"']+", "<home>", text)


# ---------------------------------------------------------------- 시험 실행(같은 프로세스 밖에서 한 번)
RUNNER = r'''
import json, os, sys, time, unittest
out = sys.argv[1]
sys.path[:0] = [sys.argv[2], os.path.join(sys.argv[2], "tests")]
res = []
class R(unittest.TextTestResult):
    def _add(self, t, o, msg=""):
        res.append({"id": t.id(), "outcome": o, "message": msg[-4000:]})
    def addSuccess(self, t): super().addSuccess(t); self._add(t, "ok")
    def addFailure(self, t, e): super().addFailure(t, e); self._add(t, "fail", self._exc_info_to_string(e, t))
    def addError(self, t, e):
        super().addError(t, e); self._add(t, "error", self._exc_info_to_string(e, t))
    def addSkip(self, t, r): super().addSkip(t, r); self._add(t, "skip", str(r))
    def addExpectedFailure(self, t, e): super().addExpectedFailure(t, e); self._add(t, "expected_failure")
    def addUnexpectedSuccess(self, t): super().addUnexpectedSuccess(t); self._add(t, "unexpected_success")
suite = unittest.defaultTestLoader.discover("tests", top_level_dir="tests")
ids = []
def walk(s):
    for x in s:
        if isinstance(x, unittest.TestSuite): walk(x)
        else: ids.append(x.id())
walk(suite)
t0 = time.time()
r = unittest.TextTestRunner(verbosity=2, resultclass=R, stream=sys.stderr).run(suite)
json.dump({"collected": ids, "results": res, "seconds": round(time.time() - t0, 1), "testsRun": r.testsRun},
          open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
'''


def run_tests(outdir, env, only=None):
    runner = outdir / "_runner.py"
    runner.write_text(RUNNER if not only else RUNNER.replace(
        'unittest.defaultTestLoader.discover("tests", top_level_dir="tests")',
        "unittest.defaultTestLoader.loadTestsFromNames(%r)" % (only,)), encoding="utf-8")
    log = outdir / "unittest.log"
    with open(log, "w", encoding="utf-8") as f:
        p = subprocess.run([sys.executable, str(runner), str(outdir / "tests.json"), str(ROOT)], cwd=ROOT,
                           env=env, stdout=f, stderr=subprocess.STDOUT)
    runner.unlink()
    text = log.read_text(encoding="utf-8", errors="replace")
    log.write_text(scrub(text), encoding="utf-8")
    if not (outdir / "tests.json").exists():
        return None, p.returncode
    return json.loads((outdir / "tests.json").read_text(encoding="utf-8")), p.returncode


# ---------------------------------------------------------------- 증거 검사(변조 탐지에도 같은 함수를 쓴다)
def _recount(samples):
    return {"boss": sum(sum(s["rule"]) for s in samples), "in": sum(s["in"] for s in samples),
            "out": sum(s["out"] for s in samples), "bal": sum(s["open"] + s["in"] - s["out"] for s in samples),
            "n": len(samples)}


def _csv_rows(text):
    import csv
    import io
    return list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))


def check_evidence(evdir, cases_doc, commit):
    """증거 폴더를 독립적으로 다시 센다. 문제 목록 [(사례 ID, 설명)]을 돌려준다(빈 목록 = 통과)."""
    evdir = Path(evdir)
    probs = []
    refs = cases_doc["references"]
    ids = [c["id"] for c in cases_doc["cases"]]
    if sorted(ids) != sorted(CASE_IDS) or len(set(ids)) != len(ids):
        probs.append(("cases.json", f"사례 목록이 32개 필수 ID와 다름(중복·누락): {sorted(set(CASE_IDS) ^ set(ids))}"))
    # 사례별 결과(실행 기록에서 자동 생성한 파일)
    try:
        cr = json.loads((evdir / "case_results.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return probs + [("*", "case_results.json 없음")]
    for cid in CASE_IDS:
        x = cr.get(cid)
        if not x:
            probs.append((cid, "사례 결과 없음(누락)"))
        elif x.get("status") != "pass":
            probs.append((cid, f"사례 통과 아님: {x.get('status')} {x.get('why', '')}"))
        elif not x.get("tests"):
            probs.append((cid, "연결된 실행 시험 없음"))
    if cr.get("_commit") != commit:
        probs.append(("*", f"사례 결과의 커밋이 실행 커밋과 다름: {cr.get('_commit')}"))
    # 시험이 남긴 원자료
    recs = []
    try:
        for ln in (evdir / "cases.jsonl").read_text(encoding="utf-8").splitlines():
            if ln.strip():
                recs.append(json.loads(ln))
    except OSError:
        probs.append(("*", "cases.jsonl 없음"))
    for r in recs:
        if r.get("commit") != commit:
            probs.append((r.get("case", "?"), f"다른 커밋의 기록 혼입: {r.get('commit')!r} ≠ {commit}"))
    by = {}
    for r in recs:
        by.setdefault(r.get("case"), []).append(r)
    need = {c["id"]: c["evidence"] for c in cases_doc["cases"] if c.get("evidence")}
    need["REF-SMALL"] = "small_table"
    for cid, kind in need.items():
        if not any(r.get("kind") == kind for r in by.get(cid, [])):
            probs.append((cid, f"필수 증거({kind}) 없음"))
    small = {(x["seed"], x["plan"]): x for x in refs["small"]["rows"]}
    for r in recs:
        cid, kind = r.get("case"), r.get("kind")
        if kind in ("small_ledger", "small_table"):
            plan = r.get("plan")
            want = small.get((r.get("seed"), plan))
            got = _recount(r.get("samples") or [])
            if not want:
                probs.append((cid, f"기준표에 없는 행: seed {r.get('seed')} plan {plan}"))
                continue
            if got["n"] != refs["small"]["runs_per_seed"]:
                probs.append((cid, f"표본 수 {got['n']} ≠ {refs['small']['runs_per_seed']}"))
            for k in ("boss", "in", "out", "bal"):
                if got[k] != want[k]:
                    probs.append((cid, f"seed {r['seed']} 계획 {plan}: 거래에서 다시 센 {k} {got[k]} ≠ 기준 {want[k]}"))
                if (r.get("actual") or {}).get(k) != got[k]:
                    probs.append((cid, f"seed {r['seed']} 계획 {plan}: 기록된 {k} {(r.get('actual') or {}).get(k)} ≠ 거래 합 {got[k]}"))
            bad = [a for s in r.get("samples") or [] for a in s["rule"] if a != plan]
            if bad:
                probs.append((cid, f"seed {r['seed']}: 1회분이 {plan}이 아닌 수령 거래 {bad[:5]}"))
            if kind == "small_ledger" and r.get("total_if_edited_draft_reused") == got["boss"] and r.get("edited_draft_value") != plan:
                probs.append((cid, "고친 변경안 값이 실행에 쓰였다"))
            sha = refs["pack"]["sha256"][{2: "original", 1: "one", 0: "zero"}[plan]]
            if r.get("pack_sha") != sha:
                probs.append((cid, f"실행 팩 해시 {r.get('pack_sha')} ≠ 기준 {sha}"))
        elif kind == "cycle_open":
            d = refs["d07"]
            s = r.get("samples") or []
            n = len(s)
            m = lambda k: round(sum(x[k] for x in s) / n, 1) if n else None
            got = {"open_mean": m("open"), "out_mean": m("out"), "bal_mean": m("bal"),
                   "sample0": [s[0]["open"], s[0]["out"], s[0]["bal"]] if s else None, "n": n}
            for k in ("open_mean", "out_mean", "bal_mean", "sample0", "n"):
                if got[k] != d[k]:
                    probs.append((cid, f"표본에서 다시 센 {k} {got[k]} ≠ 기준 {d[k]}"))
            if any(x["bal"] != x["open"] - x["out"] for x in s):
                probs.append((cid, "표본 잔고 ≠ 기초 − 소비"))
        elif kind == "export":
            d = refs["c01"]
            rid, it = d["rule_item"].split("|")
            files = r.get("files") or {}
            q = (((files.get("json") or {}).get("quantities") or {}).get("b_region") or {}).get(d["rule_item"])
            if q != d["boss_alloy_planned"]:
                probs.append((cid, f"내보낸 JSON 계획 수량 {q!r} ≠ {d['boss_alloy_planned']}"))
            rows = [x for x in _csv_rows(files.get("csv") or "") if x.get("콘텐츠 ID") == "b_region" and x.get("품목 ID") == it
                    and x.get("지급 규칙 ID") == rid]
            if [x.get("계획 수량") for x in rows] != [str(d["boss_alloy_planned"])]:
                probs.append((cid, f"내보낸 CSV 계획 수량 {[x.get('계획 수량') for x in rows]} ≠ ['{d['boss_alloy_planned']}']"))
            if (files.get("json") or {}).get("revision") != d["revision"]:
                probs.append((cid, f"내보낸 판 {(files.get('json') or {}).get('revision')} ≠ {d['revision']}"))
        elif kind == "standard_table":
            want = next((x for x in refs["standard"]["rows"] if x["plan"] == r.get("plan")), None)
            got = r.get("actual") or {}
            if not want:
                probs.append((cid, f"표준표에 없는 계획 {r.get('plan')}"))
                continue
            for k, v in want.items():
                if k != "plan" and got.get(k) != v:
                    probs.append((cid, f"계획 {r['plan']}: {k} {got.get(k)} ≠ 기준 {v}"))
            bs = sum(sum(x) for x in r.get("boss_samples") or [])
            if bs != want["boss"]:
                probs.append((cid, f"계획 {r['plan']}: 초소장 수령 거래 합 {bs} ≠ {want['boss']}"))
    # 표 전체가 다 있는지(행 누락도 실패)
    have = {(r.get("seed"), r.get("plan")) for r in recs if r.get("kind") == "small_table"}
    for k in small:
        if k not in have:
            probs.append(("REF-SMALL", f"작은 기준표 행 없음: seed {k[0]} 계획 {k[1]}"))
    have = {r.get("plan") for r in recs if r.get("kind") == "standard_table"}
    for x in refs["standard"]["rows"]:
        if x["plan"] not in have:
            probs.append(("F02", f"표준표 행 없음: 계획 {x['plan']}"))
    return probs


# ---------------------------------------------------------------- 변조 탐지(증거 복사본만 바꾼다)
def _rewrite_jsonl(p, fn):
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    hit = fn(rows)
    p.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
    return hit


def _t_txn(rows):
    for r in rows:
        if r.get("kind") == "small_ledger":
            for s in r["samples"]:
                if 1 in s["rule"]:
                    s["rule"][s["rule"].index(1)] = 9
                    return r["case"]


def _t_open(rows):
    for r in rows:
        if r.get("kind") == "cycle_open" and r["samples"] and r["samples"][0]["open"] == 38:
            r["samples"][0]["open"] = 34
            return r["case"]


def _t_export(rows):
    for r in rows:
        if r.get("kind") == "export":
            q = r["files"]["json"]["quantities"]["b_region"]
            q.pop("R/b_region/first|alloy_chip", None)
            import csv
            import io
            rows_ = _csv_rows(r["files"]["csv"])
            for x in rows_:
                if x.get("콘텐츠 ID") == "b_region" and x.get("품목 ID") == "alloy_chip" and x.get("지급 규칙 ID") == "R/b_region/first":
                    x["계획 수량"] = ""
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=list(rows_[0].keys()))
            w.writeheader()
            w.writerows(rows_)
            r["files"]["csv"] = buf.getvalue()
            return r["case"]


def _t_commit(rows):
    for r in rows:
        if r.get("kind") == "small_table":
            r["commit"] = "0" * 40
            return r["case"]


TAMPERS = [("거래 1→9", "cases.jsonl", _t_txn), ("기초 38→34", "cases.jsonl", _t_open),
           ("내보낸 계획 1→누락", "cases.jsonl", _t_export), ("사례 하나 제거", "case_results.json", None),
           ("다른 커밋 기록 혼입", "cases.jsonl", _t_commit)]


def tamper_selftest(evdir, cases_doc, commit, work):
    out = []
    for name, fname, fn in TAMPERS:
        d = Path(work) / f"tamper_{len(out)}"
        shutil.copytree(evdir, d)
        if fn:
            target = _rewrite_jsonl(d / fname, fn)
        else:
            cr = json.loads((d / fname).read_text(encoding="utf-8"))
            target = "B03"
            cr.pop(target)
            (d / fname).write_text(json.dumps(cr, ensure_ascii=False), encoding="utf-8")
        probs = check_evidence(d, cases_doc, commit) if target else [("*", "변조할 기록을 찾지 못함")]
        named = [m for c, m in probs if c == target]
        out.append({"tamper": name, "target_case": target, "detected": bool(target and named),
                    "messages": [f"{c}: {m}" for c, m in probs][:6]})
        shutil.rmtree(d)
    return out


# ---------------------------------------------------------------- 본 실행
def versions():
    v = {"python": platform.python_version(), "platform": platform.system()}
    def cmd(*a, cwd=None):
        try:
            r = subprocess.run(a, capture_output=True, text=True, cwd=cwd, timeout=60)
            return r.stdout.strip() if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    v["node"] = cmd("node", "--version")
    v["playwright"] = cmd("node", "-e", "console.log(require('playwright/package.json').version)", cwd=ROOT / "tests" / "browser")
    v["chromium"] = cmd("node", "-e", "const {chromium}=require('playwright');chromium.launch().then(async b=>{console.log(b.version());await b.close()}).catch(()=>process.exit(1))",
                        cwd=ROOT / "tests" / "browser")
    try:
        sys.path.insert(0, str(ROOT))
        from growthsim import content_policy as cp
        v["content_policy_calc"] = cp.CALC_VERSION
    except Exception:
        v["content_policy_calc"] = None
    return v


def case_results(cases_doc, tests, browser_log, commit):
    st = {x["id"]: x["outcome"] for x in tests["results"]}
    blines = browser_log.splitlines() if browser_log else []
    out = {"_commit": commit}
    for c in cases_doc["cases"]:
        why = []
        ran = [t for t in c["tests"] if t in st]
        for t in c["tests"]:
            if t not in st:
                why.append(f"실행 안 됨: {t}")
            elif st[t] != "ok":
                why.append(f"{st[t]}: {t}")
        b = None
        if c.get("browser"):
            mine = [ln for ln in blines if re.match(rf"^(ok  |FAIL) \[{c['id']}\]", ln)]
            b = {"ok": sum(ln.startswith("ok") for ln in mine), "fail": sum(ln.startswith("FAIL") for ln in mine)}
            if not mine:
                why.append("화면 시험 출력에 이 사례 줄이 없음")
            if b["fail"]:
                why.append(f"화면 시험 실패 {b['fail']}줄")
        out[c["id"]] = {"status": "pass" if not why else "fail", "why": "; ".join(why), "tests": ran, "browser_checks": b,
                        "kind": c["kind"]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--release", action="store_true", help="완료 판정용 전체 검수")
    ap.add_argument("--quick", action="store_true", help="개발 중 빠른 확인(38차 서버 사례·등록부만, 완료 판정 아님)")
    ap.add_argument("--check-evidence", metavar="DIR", help="저장된 증거 폴더만 검사")
    ap.add_argument("--allow-dirty", action="store_true", help="개발용: 커밋 안 한 변경이 있어도 실행(완료 판정에는 쓰지 않는다)")
    ap.add_argument("--out", help="증거 폴더(기본: 새 임시 폴더)")
    a = ap.parse_args(argv)
    cases_doc = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    commit = _git("rev-parse", "HEAD")
    if a.check_evidence:
        man = json.loads((Path(a.check_evidence) / "manifest.json").read_text(encoding="utf-8"))
        probs = check_evidence(a.check_evidence, cases_doc, man["commit"])
        for c, m in probs:
            print(f"FAIL {c}: {m}")
        print("EVIDENCE OK" if not probs else f"EVIDENCE FAILED {len(probs)}")
        return 0 if not probs else 1
    if not (a.release or a.quick):
        ap.error("--release 또는 --quick")
    out = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="policy-verify-"))
    out.mkdir(parents=True, exist_ok=True)
    ev = out / "evidence"
    ev.mkdir(exist_ok=True)
    fails = []
    t0 = time.time()
    tree = _git("rev-parse", "HEAD^{tree}")
    dirty = _git("status", "--porcelain", "--untracked-files=no")
    src_hash0 = _git("ls-files", "-s")
    v = versions()
    pin = json.loads(PKG_FILE.read_text(encoding="utf-8"))["dependencies"]["playwright"]
    if a.release:
        if dirty and not a.allow_dirty:
            fails.append(f"작업 트리에 커밋 안 한 변경이 있음(완료 판정은 커밋한 판으로): {len(dirty.splitlines())}개 파일")
        if os.environ.get("GROWTHSIM_SKIP_BROWSER") == "1":
            fails.append("GROWTHSIM_SKIP_BROWSER=1: 브라우저 시험을 끌 수 없음")
        if not v["node"]:
            fails.append("node 없음(브라우저 시험 불가)")
        if v["playwright"] != pin:
            fails.append(f"Playwright 버전 {v['playwright']} ≠ 고정 {pin} (tests/browser/package.json · npm ci)")
        if not v["chromium"]:
            fails.append("Chromium을 띄울 수 없음(npx playwright install chromium)")
        if sys.version_info < (3, 10):
            fails.append(f"Python {platform.python_version()} < 3.10")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "POLICY_EVIDENCE_DIR": str(ev), "POLICY_EVIDENCE_COMMIT": commit,
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    env.pop("GROWTHSIM_SKIP_BROWSER", None) if a.release else None
    only = None
    if a.quick:
        only = ["test_consumer_registry"] + [f"test_policy_integrity.{k}" for k in
                                             ("D_Judgement", "E_Server", "B_ServerGuards", "A05_SourceChanged", "A_Submit", "F03_OtherItems")]
    print(f"[verify] 시험 실행 중… (증거: {out})", flush=True)
    tests, rc = run_tests(ev, env, only)
    if tests is None:
        fails.append(f"시험 실행기가 결과를 남기지 못함(종료 코드 {rc})")
        tests = {"collected": [], "results": [], "seconds": 0, "testsRun": 0}
    res = tests["results"]
    if not res:
        fails.append("실행된 시험 0건")
    ids = [x["id"] for x in res]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if dups:
        fails.append(f"중복 시험 이름 {dups[:5]}")
    if sorted(tests["collected"]) != sorted(set(tests["collected"])):
        fails.append("수집 목록에 같은 시험이 두 번")
    bad = [x for x in res if x["outcome"] in BAD_OUTCOMES]
    for x in bad:
        fails.append(f"{x['outcome']}: {x['id']}")
    notrun = sorted(set(tests["collected"]) - set(ids))
    if notrun:
        fails.append(f"수집했지만 결과가 없는 시험 {len(notrun)}개: {notrun[:5]}")
    base = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
    okset = {x["id"] for x in res if x["outcome"] == "ok"}
    if a.release:
        miss = [t for t in base["ids"] if t not in okset]
        if base["count"] != len(base["ids"]) or len(base["ids"]) != 435:
            fails.append("시작판 기준 목록이 435개가 아님")
        if miss:
            fails.append(f"시작판 435개 중 통과 기록 없음 {len(miss)}개: {miss[:8]}")
    blog = (ev / "browser_policy_integrity.log").read_text(encoding="utf-8") if (ev / "browser_policy_integrity.log").exists() else ""
    if a.release and not blog:
        fails.append("화면 사례 출력(browser_policy_integrity.log) 없음")
    cr = case_results(cases_doc, tests, blog, commit) if a.release else {}
    if a.release:
        (ev / "case_results.json").write_text(json.dumps(cr, ensure_ascii=False, indent=1), encoding="utf-8")
        cl = next((ln.split(" ", 1)[1] for ln in blog.splitlines() if ln.startswith("CASES ")), "")
        want_b = sorted(c["id"] for c in cases_doc["cases"] if c.get("browser"))
        if sorted(cl.split(",")) != want_b:
            fails.append(f"화면 시험이 다룬 사례 {cl} ≠ {','.join(want_b)}")
    # 등록부
    sys.path.insert(0, str(ROOT))
    from growthsim.web import consumers
    reg = consumers.audit()
    for p_ in reg:
        fails.append(f"등록부: {p_}")
    probs, tam = [], []
    if a.release:
        probs = check_evidence(ev, cases_doc, commit)
        for c, m in probs:
            fails.append(f"증거 {c}: {m}")
        if not probs:
            work = Path(tempfile.mkdtemp(prefix="policy-tamper-"))
            tam = tamper_selftest(ev, cases_doc, commit, work)
            shutil.rmtree(work, ignore_errors=True)
            for t in tam:
                if not t["detected"]:
                    fails.append(f"변조 탐지 실패: {t['tamper']}({t['target_case']}) — 검증기가 통과시킴")
        else:
            fails.append("정상 증거가 통과하지 않아 변조 탐지 시험을 할 수 없음")
    if _git("ls-files", "-s") != src_hash0 or _git("rev-parse", "HEAD") != commit:
        fails.append("검수 중 소스가 바뀜: 다시 검증하세요")
    # 증거 목록·요약(전체 로그에서 자동 생성)
    arts = {}
    for f in sorted(ev.rglob("*")):
        if f.is_file():
            if f.suffix in (".log", ".json", ".jsonl"):
                f.write_text(scrub(f.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
            arts[str(f.relative_to(out)).replace("\\", "/")] = sha256_file(f)
    outcomes = {}
    for x in res:
        outcomes[x["outcome"]] = outcomes.get(x["outcome"], 0) + 1
    man = {"tool": "tools/verify_policy.py", "mode": "release" if a.release else "quick", "commit": commit, "tree": tree,
           "dirty_files": len(dirty.splitlines()) if dirty else 0, "versions": v, "playwright_pinned": pin,
           "inputs": {"cases.json": sha256_file(CASES_FILE), "baseline": sha256_file(BASELINE_FILE),
                      "pack_last_light": cases_doc["references"]["pack"]["sha256"]["original"],
                      "spec": sha256_file(DOCS / "CLAUDE-38.md")},
           "tests": {"collected": len(tests["collected"]), "run": len(res), "outcomes": outcomes, "seconds": tests["seconds"],
                     "baseline_435_ok": sum(t in okset for t in base["ids"])},
           "cases": {k: {kk: vv for kk, vv in v_.items() if kk != "tests"} for k, v_ in cr.items() if not k.startswith("_")},
           "tamper": tam, "registry_problems": reg, "evidence_problems": [f"{c}: {m}" for c, m in probs],
           "artifacts": arts, "seconds": round(time.time() - t0, 1), "result": "PASS" if not fails else "FAIL", "failures": fails}
    (out / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "test_names.txt").write_text("\n".join(f"{x['outcome']}\t{x['id']}" for x in res) + "\n", encoding="utf-8")
    lines = [f"# 보상 정책 무결성 검수 ({man['mode']})", "", f"- 커밋 `{commit}` · 트리 `{tree}`",
             f"- Python {v['python']} · Node {v['node']} · Playwright {v['playwright']}(고정 {pin}) · Chromium {v['chromium']}",
             f"- 시험: 수집 {len(tests['collected'])} · 실행 {len(res)} · 결과 {outcomes} · 시작판 435개 중 통과 {man['tests']['baseline_435_ok']}",
             "", "| 사례 | 구분 | 결과 | 시험 수 | 화면 확인 | 사유 |", "|---|---|---|---|---|---|"]
    for k in CASE_IDS:
        x = cr.get(k) or {}
        b = x.get("browser_checks")
        lines.append(f"| {k} | {x.get('kind', '')} | {x.get('status', '-')} | {len(x.get('tests') or [])} | "
                     f"{'' if not b else str(b['ok']) + ' ok / ' + str(b['fail']) + ' fail'} | {x.get('why', '')} |")
    lines += ["", "## 변조 탐지", ""] + [f"- {t['tamper']} → {t['target_case']}: {'탐지' if t['detected'] else '놓침'} — {t['messages'][:1]}" for t in tam]
    lines += ["", "## 실패", ""] + ([f"- {f}" for f in fails] or ["- 없음"]) + ["", f"결과: **{man['result']}**"]
    (out / "summary.md").write_text(scrub("\n".join(lines)) + "\n", encoding="utf-8")
    for f in fails[:60]:
        print("FAIL", scrub(f))
    # 45차: 화면 시험이 실패하면 그 시험의 실패 줄을 콘솔에도 보인다(CI 로그만으로 원인을 볼 수 있게). 판정은 바꾸지 않는다.
    for bl in sorted((out / "evidence").glob("browser_*.log")) if fails else []:
        t = bl.read_text(encoding="utf-8", errors="replace")
        if "ALL OK" in t:
            continue
        bad = [ln for ln in t.splitlines() if ln.startswith("FAIL") or "Error" in ln or "Timeout" in ln][:30]
        print(f"[verify] {bl.name}: " + (" | ".join(scrub(x)[:300] for x in bad) or scrub(t[-1500:])))
    print(f"[verify] {man['result']} · 시험 {len(res)}건 {outcomes} · {man['seconds']}초")
    print(f"[verify] 증거 폴더: {out}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
