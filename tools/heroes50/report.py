"""50차 본 실행과 보고서: 보급 장비 경로 원본을 끝까지 실행하고, 48차(직접 제작·강화) 결과와 나란히 놓은 report.md를 만든다.

실행: PYTHONPATH=. python tools/heroes50/report.py --data <저장 폴더> [--workers 4] [--xlsx <결과 엑셀 경로>]
- 실행·집계·글은 48차 보고서와 같은 코드(tools/heroes48/report.py)를 쓴다. 48차 결과가 저장 폴더에 있으면 다시 쓰고, 없으면 함께 실행한다.
- 두 원본의 목표·가정이 달라 어느 쪽이 낫다고 고르지 않는다. report.md는 손으로 고치지 않는다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim.web.app import App  # noqa: E402
from tools.heroes48 import report as R48  # noqa: E402

SRC = "ex-heroes_kr_supply"
OUT = ROOT / "docs" / "50-supply-gear" / "report.md"
TITLE, TOOL, NAME = "50차 보급 장비 경로의 첫 회차 성장 템포", "tools/heroes50/report.py", "보급 장비 경로 가설"
# 두 원본에서 같은 일이 일어나는 챕터: (이름, 48차 챕터 키, 50차 챕터 키)
SAME = [("이야기 전투 2 승리", "CH1", "CH1"), ("100레벨", "CH2", "CH2"), ("105레벨 · 이야기 전투 3 승리", "CH3", "CH3"),
        ("110레벨 · 이야기 전투 5 승리", "CH5", "CH4"), ("115레벨 · 이야기 전투 6 승리", "CH7", "CH5"), ("첫 회차 끝(목표가 다름)", "CH9", "CH7")]


def side(t, a, b):
    """48차(a)와 50차(b) 기준안을 같은 사건끼리 나란히 적는다."""
    ma, mb = t._meta(a), t._meta(b)
    ka, kb = ({c["key"]: i for i, c in enumerate(m["tempo"]["chapters"])} for m in (ma, mb))
    g = R48.g
    out = ["## 48차 원본(보급 장비를 받지 않는 경우)과 나란히 보기", "",
           "콘텐츠·입장 한도·공식 보상이 같고 장비를 얻는 방법이 다른 두 원본의 기준안이다. 48차는 90레벨 장비를 직접 강화하고 105·110·115레벨 장비를 제작하며, 115레벨 무기 +5·방어구 +3에서 끝난다. "
           "50차는 레벨마다 +12 장비를 받고 115레벨 무기 +15에서 끝난다. 끝나는 목표, 재료 공급 가정, 재료를 남기는 규칙이 달라 마지막 줄은 빠르기를 견주는 값이 아니다. 단위는 누적 플레이 분(P50 / P90)과 경과일(P50).", ""]
    for h in mb["cohorts"]:
        ra, rb = (t.result(r, m["conds"][0]["key"], h["key"])["summary"]["chapters"] for r, m in ((a, ma), (b, mb)))
        out += [f"### {h['name']}", "", "| 사건 | 48차 | 48차 경과일 | 50차 | 50차 경과일 |", "|---|---:|---:|---:|---:|"]
        for nm, x, y in SAME:
            cells = []
            for rows, k in ((ra, ka[x]), (rb, kb[y])):
                q = rows[k]["time"]
                cells += [f"{R48.tcell(q['play'], 'p50')} / {R48.tcell(q['play'], 'p90')}", f"{R48.tcell(q['day'], 'p50')}일"]
            out.append(f"| {nm} | " + " | ".join(cells) + " |")
        out += [""]
    sa, sb = (t.result(r, m["conds"][0]["key"], "base_120")["summary"]["growth"]["all"] for r, m in ((a, ma), (b, mb)))
    out += ["보통 이용의 첫 회차 전체:", "", "| 항목 | 48차 | 50차 |", "|---|---:|---:|"]
    for lab, f in (("직접 투자한 성장 단계(표본 평균)", lambda s: g(s["steps"]["mean"], 1)), ("직접 투자한 성장 시점(표본 평균)", lambda s: g(s["moments"]["mean"], 1)),
                   ("받은 장비(표본 평균)", lambda s: g(s["free"]["mean"], 1)), ("강화 실패(표본 평균)", lambda s: g(s["fail"]["mean"], 1)),
                   ("성장이 없는 가장 긴 시간 P50 / P90(분)", lambda s: f"{g(s['gap']['p50'])} / {g(s['gap']['p90'])}"),
                   ("그 시간의 경과일 P50 / P90", lambda s: f"{g(s['gap_day']['p50'])} / {g(s['gap_day']['p90'])}일")):
        out.append(f"| {lab} | {f(sa)} | {f(sb)} |")
    return "\n".join(out) + "\n"


def stamp(path=OUT):
    return R48.stamp(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, help="표본·결과를 저장할 폴더(커밋하지 않는다)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--samples", type=int, help="확인용으로 표본 수를 줄인다(--out과 함께)")
    ap.add_argument("--xlsx", help="결과 엑셀을 쓸 경로")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    if a.samples and a.out == str(OUT):
        ap.error("표본 수를 줄인 실행은 --out으로 다른 파일에 씁니다")
    app = App(Path(a.data), workers=a.workers)
    first = R48.main_run(app, samples=a.samples)
    rid = R48.main_run(app, samples=a.samples, src=SRC)
    text = R48.render(app.tempo, rid, TITLE, TOOL, NAME) + "\n" + side(app.tempo, first, rid)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(text, encoding="utf-8")
    if a.xlsx:
        Path(a.xlsx).write_bytes(app.tempo.export(rid)[0])
    print("실행 번호", first, rid, "→", a.out, a.xlsx or "")


if __name__ == "__main__":
    main()
