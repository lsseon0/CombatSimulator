"""51차 실행: 두 원본(경로 A·B)의 조건 묶음을 웹과 같은 코드(TempoAPI)로 돌린다.

실행: PYTHONPATH=. python tools/heroes51/run_all.py --data <저장 폴더> [--samples 1000] [--workers 4] [--group a_step ...]
- 표본은 25명씩 저장된다. 중간에 끊겨도, 100명으로 먼저 돌린 뒤 1,000명으로 늘려도 저장된 표본은 다시 돌리지 않는다.
- 본 실행 표본·시드는 모든 묶음이 같다(전역 표본 번호 0부터, 시드 4801).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim.web.app import App  # noqa: E402

A, B = "ex-heroes_kr_route_a", "ex-heroes_kr_route_b"
DAY, ALL = ["base_120"], ["light_60", "base_120", "heavy_240"]
GROUPS = {                                   # 묶음: (원본, 조건, 하루 접속, 무엇을 보는가)
    "a_step": (A, ["F00", "A01", "A02", "A03", "A04", "A00", "A05", "A06", "A07", "A08", "A09", "A10"], DAY, "한 가지씩만 바꾼 효과"),
    "a_plan": (A, ["N01", "N02", "N03", "P01", "P02", "P03", "P04", "Q01", "Q02", "Q03", "Q04", "T01", "C1"], DAY, "통합안과 투자 순서·인장 용도"),
    "a_day": (A, ["N01", "D1", "D2", "D3", "D4", "D5", "D6"], DAY, "시작 요일"),
    "a_time": (A, ["F00", "N01"], ALL, "하루 접속 시간"),
    "b_all": (B, ["M01", "M02", "M03", "P01", "P03", "P04", "Q03", "Q05", "Q06", "T01", "C1"], DAY, "영웅의 길 완료 뒤 투자 순서"),
    "b_time": (B, ["M01", "M02", "M03"], ALL, "하루 접속 시간"),
}


def run(app, group, samples=1000, say=print):
    """묶음 하나를 끝까지 돌리고 실행 번호를 돌려준다(이미 끝난 실행이면 바로)."""
    src, keys, cohorts, _why = GROUPS[group]
    t = app.tempo
    rid = t.run({"source": src, "keys": keys, "cohorts": cohorts, "samples": samples})["run"]
    last = time.time()
    while t.job(rid)["state"] in ("queued", "running"):
        time.sleep(0.5)
        if time.time() - last > 60:
            last, j = time.time(), t.job(rid)
            say(f"{group} {j['done']}/{j['total']} {j['phase']} {j['seconds']}초", flush=True)
    j = t.job(rid)
    if j["state"] != "done":
        raise SystemExit(f"{group} 실행 실패: {j}")
    m = t._meta(rid)
    say(f"{group} {rid} 표본 {m['samples']} × {len(m['cells'])}칸 · 기술 중단 {sum(m['errors'].values())}", flush=True)
    return rid


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, help="표본·결과를 저장할 폴더(커밋하지 않는다)")
    ap.add_argument("--samples", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--group", nargs="*", default=list(GROUPS), choices=list(GROUPS))
    a = ap.parse_args(argv)
    app = App(Path(a.data), workers=a.workers)
    app.tempo.workers = max(1, a.workers)                # 화면용 기본값(CPU 수 − 1) 대신 적은 만큼 쓴다
    for g in a.group:
        run(app, g, a.samples)


if __name__ == "__main__":
    main()
