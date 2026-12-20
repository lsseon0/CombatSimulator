"""45차 배포 정리(D12·D13·D14·D16): 기본 배포본에 넣을 파일 목록과 용량을 만든다. 저장소의 파일은 지우지 않는다.

- 기본 배포본 = `git archive HEAD`(.gitattributes의 export-ignore 제외). 검증 산출물 results/(대표 결과·과거 실험)와
  문서 스크린샷(docs/**/*.png)은 저장소에는 남고 배포본에서만 빠진다.
- 보호 목록(packs/workbook 원본·검산 기준 check39.json·combat_*.json, docs/38 사례·기준표, 실행에 필요한 코드)은
  배포본에 반드시 있어야 한다. 빠지면 비정상 종료.
- --check: 배포본을 임시 폴더에 풀어 그 폴더의 코드로 서버 객체를 만들고 첫 화면에 필요한 조회(상태·원본 목록·원본 개요·
  보상 정책)를 실제로 불러 본다. 사용자 데이터(webdata/)는 쓰지 않는다(임시 데이터 폴더).

사용: python tools/deploy_manifest.py [--json out.json] [--zip out.zip] [--check]
"""
from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTECT = ["growthsim/__init__.py", "growthsim/web/app.py", "growthsim/web/static/index.html", "growthsim/web/static/legacy.html",
           "packs/workbook/check39.json", "packs/workbook/last_light_economy_41.xlsx", "docs/38-policy-integrity/cases.json",
           "Start-CombatSimulator.cmd", "README.md", "tools/verify_policy.py"]
PROTECT_GLOBS = ["packs/workbook/combat_*.json", "packs/workbook/*.xlsx"]


def git(*a, text=True):
    return subprocess.run(["git", *a], cwd=ROOT, check=True, capture_output=True, text=text).stdout


def tracked():
    out = {}
    for f in git("ls-files", "-z").split("\0"):
        if f and (ROOT / f).is_file():
            out[f] = (ROOT / f).stat().st_size
    return out


def archive_members(ref="HEAD"):
    data = git("archive", "--format=tar", ref, text=False)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        return {m.name: m.size for m in t.getmembers() if m.isfile()}, data


def group(path):
    p = path.split("/")
    if p[0] == "docs" and path.endswith(".png"):
        return "docs 스크린샷"
    return p[0] if len(p) > 1 else "(최상위 파일)"


def summarize(files):
    g = {}
    for f, n in files.items():
        k = group(f)
        a = g.setdefault(k, [0, 0])
        a[0] += 1
        a[1] += n
    return {k: {"files": v[0], "bytes": v[1]} for k, v in sorted(g.items())}


def check_archive(data):
    """배포본만으로 서버 객체를 만들고 첫 화면 조회를 불러 본다."""
    with tempfile.TemporaryDirectory(prefix="deploy45-") as d:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(d, filter="data")
        code = (
            "import sys, json, tempfile\n"
            "from growthsim.web.app import App\n"
            "a = App(tempfile.mkdtemp(prefix='deploy45-data-'), 1)\n"
            "src = a.roadmap.list_sources()['sources']\n"
            "rep = next(s for s in src if s.get('representative'))\n"
            "ov = a.econ.overview(rep['id'])\n"
            "pv = a.srcpolicy.view(rep['id'])\n"
            "print(json.dumps({'health': a.health().get('ok', True), 'sources': len(src), 'representative': rep['id'],"
            " 'contents': len(ov['contents']), 'experiments': len(ov['experiments']), 'timetable': len(ov['timetable']),"
            " 'policy_plans': len(pv['plans']), 'policy_version': pv['version']}, ensure_ascii=False))\n")
        r = subprocess.run([sys.executable, "-I", "-c", code], cwd=d, capture_output=True, text=True,
                           env={"PYTHONPATH": d, "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"})
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr[-2000:]}
        return {"ok": True, **json.loads(r.stdout.strip().splitlines()[-1])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json")
    ap.add_argument("--zip", help="기본 배포본을 zip으로도 만든다(git archive)")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    repo = tracked()
    dist, data = archive_members()
    excluded = sorted(set(repo) - set(dist))
    missing = [p for p in PROTECT if p not in dist]
    for g in PROTECT_GLOBS:
        for f in sorted(ROOT.glob(g)):
            rel = f.relative_to(ROOT).as_posix()
            if rel in repo and rel not in dist:
                missing.append(rel)
    out = {"repo": {"files": len(repo), "bytes": sum(repo.values()), "groups": summarize(repo)},
           "dist": {"files": len(dist), "bytes": sum(dist.values()), "groups": summarize(dist)},
           "excluded": {"files": len(excluded), "bytes": sum(repo[f] for f in excluded), "groups": summarize({f: repo[f] for f in excluded})},
           "protect_missing": missing}
    if a.check:
        out["check"] = check_archive(data)
    if a.zip:
        git("archive", "--format=zip", "-o", str(Path(a.zip).resolve()), "HEAD")
        out["zip"] = {"bytes": Path(a.zip).stat().st_size}
    mib = lambda n: f"{n / 1048576:.1f} MiB"
    print(f"저장소 추적 파일 {out['repo']['files']}개 {mib(out['repo']['bytes'])} → 기본 배포본 {out['dist']['files']}개 {mib(out['dist']['bytes'])}"
          f" (제외 {out['excluded']['files']}개 {mib(out['excluded']['bytes'])})")
    for k, v in out["excluded"]["groups"].items():
        print(f"  제외: {k} {v['files']}개 {mib(v['bytes'])}")
    if "check" in out:
        print("배포본 실행 확인:", json.dumps(out["check"], ensure_ascii=False)[:400])
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = bool(missing) or ("check" in out and not out["check"]["ok"])
    if missing:
        print("보호 파일이 배포본에 없음:", missing)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
