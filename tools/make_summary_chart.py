"""results/experiment_{B,C,D}.json에서 요약 차트(SVG→PNG)를 만든다. 표준 라이브러리 + 사전 설치 Playwright.

python3 tools/make_summary_chart.py  → results/summary.svg, results/summary.png
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
PROFILES = [("novice_25", "초보·25분", "#257de0"), ("expert_25", "숙련·25분", "#f47230")]
TEXT, TEXT2, GRID, SURF = "#191919", "#666666", "#e6e6e6", "#ffffff"
W, H = 1500, 620
PW, PH, TOP, LEFT0, GAP = 400, 330, 170, 60, 70


def load(k):
    return json.loads((RES / f"experiment_{k}.json").read_text(encoding="utf-8"))


def prof(variant, key):
    return next(p for p in variant["profiles"] if p["profile"] == key)


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;")


def text(x, y, s, size=13, fill=TEXT, anchor="start", weight=400):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{esc(s)}</text>')


def bar(x, y0, w, h):
    """아래 기준선에 붙고 위쪽 끝만 4px 둥근 막대."""
    r = min(4, h, w / 2)
    y = y0 - h
    return (f'<path d="M{x:.1f},{y0:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} H{x + w - r:.1f} '
            f'Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} V{y0:.1f} Z"/>')


def axes(x0, ymax, ticks, unit):
    out = []
    for t in ticks:
        y = TOP + PH - PH * t / ymax
        out.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        out.append(text(x0 - 8, y + 4, f"{t}{unit}", 11, TEXT2, "end"))
    return out


def panel_bars(x0, title, sub, cats, values, labels, ymax, ticks, unit):
    out = [text(x0, TOP - 62, title, 17, TEXT, weight=700), text(x0, TOP - 40, sub, 12.5, TEXT2)]
    out += axes(x0, ymax, ticks, unit)
    gw = PW / len(cats)
    bw = min(46, (gw - 30) / 2)
    for i, cat in enumerate(cats):
        cx = x0 + gw * i + gw / 2
        for j, (_, _, color) in enumerate(PROFILES):
            v = values[j][i]
            if v is None:
                continue
            x = cx - bw - 1 + j * (bw + 2)  # 막대 사이 2px 간격
            h = PH * v / ymax
            out.append(f'<g fill="{color}">{bar(x, TOP + PH, bw, h)}</g>')
            for k, line in enumerate(reversed(labels[j][i].split("\n"))):
                out.append(text(x + bw / 2, TOP + PH - h - 7 - 15 * k, line, 11.5, TEXT if k == 0 else TEXT2,
                                "middle", 600 if k == 0 else 400))
        for k, line in enumerate(cat):
            out.append(text(cx, TOP + PH + 20 + 16 * k, line, 12, TEXT if k == 0 else TEXT2, "middle", 600 if k == 0 else 400))
    out.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{TOP + PH}" y2="{TOP + PH}" stroke="#bdbdbd" stroke-width="1"/>')
    return out


def panel_lines(x0, title, sub, cats, values, ymax, ticks, unit):
    out = [text(x0, TOP - 62, title, 17, TEXT, weight=700), text(x0, TOP - 40, sub, 12.5, TEXT2)]
    out += axes(x0, ymax, ticks, unit)
    gw = PW / len(cats)
    xs = [x0 + gw * i + gw / 2 for i in range(len(cats))]
    for j, (_, _, color) in enumerate(PROFILES):
        pts = [(xs[i], TOP + PH - PH * v / ymax) for i, v in enumerate(values[j])]
        out.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}" fill="none" '
                   f'stroke="{color}" stroke-width="2" stroke-linejoin="round"/>')
        for (x, y), v in zip(pts, values[j]):
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{color}" stroke="{SURF}" stroke-width="2"/>')
            dy = -12 if j == 1 else 22
            out.append(text(x, y + dy, f"{v:.0f}%", 11.5, TEXT, "middle", 600))
    for i, cat in enumerate(cats):
        for k, line in enumerate(cat):
            out.append(text(xs[i], TOP + PH + 20 + 16 * k, line, 12, TEXT if k == 0 else TEXT2, "middle", 600 if k == 0 else 400))
    out.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{TOP + PH}" y2="{TOP + PH}" stroke="#bdbdbd" stroke-width="1"/>')
    return out


def main():
    B, C, D = load("B"), load("C"), load("D")
    n, seed, ms = B["variants"][0]["runs"], B["variants"][0]["seed"], B["variants"][0]["max_sessions"]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
             f'font-family="WenQuanYi Zen Hei, Noto Sans CJK KR, sans-serif">',
             f'<rect width="{W}" height="{H}" fill="{SURF}"/>',
             text(LEFT0, 42, "보상 정책이 성장 경험을 바꾸는 지점 — 실험 B·C·D 요약", 22, TEXT, weight=700),
             text(LEFT0, 66, f"프로필당 {n:,}명 · seed {seed} · 관측 {ms}회차 · 모든 변형이 같은 시드와 run_index 사용. "
                  "수치는 docs/03의 포트폴리오용 가상값이며 원작 공식 데이터가 아닙니다.", 13, TEXT2)]
    lx = W - 330
    for j, (_, label, color) in enumerate(PROFILES):
        parts.append(f'<rect x="{lx + j * 140}" y="30" width="14" height="14" rx="3" fill="{color}"/>')
        parts.append(text(lx + j * 140 + 20, 42, label, 13, TEXT))

    # B: 숙련 1단계 도달자 P50 + 도달률
    bv = B["variants"]
    cats = [[v["key"], v["label"].split("(")[0]] for v in bv]
    vals, labs = [], []
    for key, _, _ in PROFILES:
        ms_ = [prof(v, key)["milestones"]["mastery_1"] for v in bv]
        vals.append([m["minutes"]["p50"] for m in ms_])
        labs.append([f"{m['rate'] * 100:.0f}%\n{m['minutes']['p50']}분" for m in ms_])
    x0 = LEFT0 + 10
    parts += panel_bars(x0, "B. 재료 병목: 숙련 1단계까지", "도달자 P50 누적 분 · 위 = 도달률(미도달은 최종 보스 선클리어)",
                        cats, vals, labs, 80, [0, 20, 40, 60, 80], "")

    # C: 최종 보스 첫 시도 성공률
    cv = C["variants"]
    cats = [[v["key"], v["label"].split("(")[1].rstrip(")") if "(" in v["label"] else ""] for v in cv]
    vals = [[prof(v, key)["first_attempt"]["goal"]["success_rate"] * 100 for v in cv] for key, _, _ in PROFILES]
    x0 = LEFT0 + 10 + PW + GAP
    parts += panel_lines(x0, "C. 장비와 숙련: 최종 보스 첫 시도", "성장 고정 · 실제 첫 시도 성공 비율 · 공=공격, 생=생존",
                         cats, vals, 100, [0, 25, 50, 75, 100], "%")

    # D: 최종 보스 해금→첫 성공 간격
    dv = D["variants"]
    cats = [[v["key"], v["label"].split("(")[0]] for v in dv]
    vals, labs = [], []
    for key, _, _ in PROFILES:
        iv = [prof(v, key)["intervals"]["goal_unlock->final_clear"]["minutes"] for v in dv]
        vals.append([x["p50"] for x in iv])
        labs.append([f"{x['p50']}분" for x in iv])
    m = D["match_first_reward"]
    x0 = LEFT0 + 10 + 2 * (PW + GAP)
    parts += panel_bars(x0, "D. 최초 보상: 최종 보스 해금→첫 성공", f"도달자 P50 분 · 구간 보스 {m['clears']}회 클리어 시 총 지급량 동일",
                        cats, vals, labs, 40, [0, 10, 20, 30, 40], "")
    parts.append(text(LEFT0, H - 22, "자료: results/experiment_B.json · experiment_C.json · experiment_D.json "
                      "(python3 -m growthsim experiment B|C|D --workers 4)", 11.5, TEXT2))
    parts.append("</svg>")
    svg = "\n".join(parts)
    (RES / "summary.svg").write_text(svg, encoding="utf-8")

    # PNG 렌더링은 사전 설치된 Node Playwright(Chromium)로 한다. 없으면 SVG만 남긴다.
    js = (
        "const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();"
        f"const p=await b.newPage({{viewport:{{width:{W},height:{H}}},deviceScaleFactor:2}});"
        "await p.goto('file://'+process.argv[1]);"
        "await p.screenshot({path:process.argv[2]});await b.close();})();"
    )
    try:
        subprocess.run(["node", "-e", js, str(RES / "summary.svg"), str(RES / "summary.png")], check=True,
                       timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"PNG 렌더링 생략({e}); SVG만 저장했습니다.")
        return 0
    print("saved", RES / "summary.png")


if __name__ == "__main__":
    sys.exit(main())
