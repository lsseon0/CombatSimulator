"""52차 실행: 세 원본(경로 A·B·C)의 조건 묶음을 웹과 같은 코드로 돌린다. 저장·재개 규칙은 51차 실행기와 같다.

실행: PYTHONPATH=. python tools/heroes52/run_all.py --data <저장 폴더> [--samples 1000] [--workers 4] [--group a_all ...]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim.web.app import App  # noqa: E402
from tools.heroes51 import run_all as R51  # noqa: E402

A, B, C = (f"ex-heroes_kr_route_{x}_52" for x in "abc")
DAY, ALL = R51.DAY, R51.ALL
CASES = ["U1", "U2", "U3", "U4", "U5", "U6", "U7", "U8"]
GROUPS = {                                   # 묶음: (원본, 조건, 하루 접속, 무엇을 보는가)
    "a_all": (A, ["N01", *CASES], DAY, "이용자 사례를 하나씩 켠 효과"),
    "a_time": (A, ["N01", "U6"], ALL, "하루 접속 시간"),
    "b_all": (B, ["M01", "M02", *CASES], DAY, "이용자 사례를 하나씩 켠 효과"),
    "b_time": (B, ["M01", "U6"], ALL, "하루 접속 시간"),
    "c_all": (C, ["L01", "V1", "V2", "U2", "U3", "U4", "U6"], DAY, "승급 순서·임무 차례·이용자 사례"),
    "c_time": (C, ["L01", "V2"], ALL, "하루 접속 시간"),
}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, help="표본·결과를 저장할 폴더(커밋하지 않는다)")
    ap.add_argument("--samples", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--group", nargs="*", default=list(GROUPS), choices=list(GROUPS))
    a = ap.parse_args(argv)
    app = App(Path(a.data), workers=a.workers)
    app.tempo.workers = max(1, a.workers)
    R51.GROUPS = {**R51.GROUPS, **GROUPS}
    for g in a.group:
        R51.run(app, g, a.samples)


if __name__ == "__main__":
    main()
