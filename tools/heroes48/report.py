"""48차 본 실행과 보고서: 첫 회차 원본의 기준안·비교안을 끝까지 실행(저장된 표본은 다시 씀)하고 결과 엑셀과 report.md를 만든다.

실행: PYTHONPATH=. python tools/heroes48/report.py --data <저장 폴더> [--workers 4] [--xlsx <결과 엑셀 경로>]
- 실행·집계·엑셀은 웹과 같은 코드(TempoAPI · tempo.cell_doc · tempo_xlsx)를 쓴다. 이 파일은 저장된 결과를 글로 옮기기만 한다.
- 중간에 끊겨도 같은 명령을 다시 실행하면 저장된 표본부터 이어서 한다. report.md는 손으로 고치지 않는다.
- 본 실행 조건(조건·유형·표본 수·시드)은 엑셀 원본의 실행 설정(econ.run)을 읽는다.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim import tempo as T  # noqa: E402
from growthsim import tempo_xlsx as X  # noqa: E402
from growthsim.web.app import App  # noqa: E402

SRC = "ex-heroes_kr_first"
OUT = ROOT / "docs" / "48-first-cycle" / "report.md"
TITLE, TOOL, NAME = "48차 첫 회차 성장 템포", "tools/heroes48/report.py", "첫 회차 가설"


def main_run(app, samples=None, conds=None, cohorts=None, say=print, src=SRC):
    """본 실행. 돌려주는 값 = 실행 번호."""
    t = app.tempo
    info = app.roadmap.compiled(src)[0]
    m = (info["economy"].get("run") or {}).get("main") or {}
    b = {"source": src, "keys": conds or m["conds"], "cohorts": cohorts or m["cohorts"], "samples": samples or m["samples"]}
    rid = t.run(b)["run"]
    last = 0
    while t.job(rid)["state"] in ("queued", "running"):
        time.sleep(0.5)
        if time.time() - last > 60:
            last = time.time()
            j = t.job(rid)
            say(f"{j['done']}/{j['total']} {j['phase']} {j['seconds']}초", flush=True)
    j = t.job(rid)
    if j["state"] != "done":
        raise SystemExit(f"실행 실패: {j}")
    return rid


def g(v, d=0):
    return "-" if v is None else f"{v:,.{d}f}"


def sg(v, d=1):
    return "-" if v is None else f"{v:+,.{d}f}"


def pct(a, n):
    return "미관측" if a is None else f"{a / n * 100:.1f}%"


def miss(a, n):
    return "미관측" if a is None else f"{(n - a) / n * 100:.1f}%"


def tcell(t, k):
    if t.get(k + "_held"):
        return f"{g(t[k])} (판정 유보)"
    v = X.q_text(t, k)
    return v if isinstance(v, str) else g(v)


def mean(t):
    return "달성자 없음" if t["mean"] is None else f"{g(t['mean'], 1)}" + ("" if t["full"] else f" (달성자 {t['achieved']}/{t['n']})")


def cause(c):
    w = c.get("why")
    return "미달 없음" if not w else " · ".join(f"{T.CAUSES[x['code']]}: {x['text']} {x['n']}명" for x in w["top"][:2])


def render(t, rid, title=TITLE, tool=TOOL, name=NAME):
    m = t._meta(rid)
    base = m["conds"][0]["key"]
    others = [c["key"] for c in m["conds"][1:]]
    main = next((c["key"] for c in m["cohorts"] if c["key"] == "base_120"), m["cohorts"][0]["key"])
    n = m["samples"]
    pack = t._pack(m, base)
    res = {(c["key"], k["key"]): t.result(rid, c["key"], k["key"], ref=base if c["key"] != base else None) for c in m["conds"] for k in m["cohorts"]}
    docs = {k: t._cell(m, k[0], k[1], None)[1] for k in res}
    cname = {c["key"]: c["name"] for c in m["conds"]}
    hname = {c["key"]: c["name"] for c in m["cohorts"]}
    R0 = res[(base, main)]["summary"]
    act = [c["act"] for c in m["tempo"]["chapters"]]
    out = [f"# {title}: 본 실행 보고서", "",
           f"이 문서는 `{tool}`가 저장된 실행 결과에서 만든 생성물이다(손으로 고치지 않는다). 값은 모두 「{name}」 원본의 "
           "시뮬레이션 결과이며, 실제 게임의 성장 속도가 아니다. 특정 안을 승자로 고르지 않는다.", "",
           "## 실행 조건", "", "| 항목 | 값 |", "|---|---|",
           f"| 원본 | {m['source']['label'] or m['source']['name']} |", f"| 원본 파일 해시 | `{m['source']['sha']}` |",
           f"| 엔진 · 집계 판 | {m['engine']} · {m['calc']} |",
           f"| 조건 | {' / '.join(f'{k} {v}' for k, v in cname.items())} |", f"| 플레이 유형 | {' / '.join(hname.values())} |",
           f"| 표본 | 조건 × 유형마다 {n:,}명(전역 표본 번호 {m['sample_ids'][0]}~{m['sample_ids'][1]}, 시드 {m['seed']}), 모두 {m['total']:,}명 |",
           f"| 관측 | {m['days']}일(접속 분 = 하루 플레이 분 × 일수), 첫 회차가 끝나면 집계를 멈춤 |",
           f"| 기획 가정 | {len(m['assumptions'])}개(원본 「가정값」 시트) |",
           f"| 기술 중단 | {sum(r['summary']['ends'].get('기술 중단', 0) for r in res.values())}명 |",
           f"| 수지 항등식 불일치 | {sum(r['summary']['bad'] for r in res.values())}건 |", ""]
    many = any(v.get("var") == "가정값" for c in m["conds"][1:] for v in c["vars"])
    out += ["조건마다 바뀐 값은 하나뿐이다." + (" 가정값 하나를 여러 콘텐츠가 함께 쓰면 콘텐츠마다 한 줄씩 적는다." if many else ""), "", "| 조건 | 바뀐 값 | 전 | 후 |", "|---|---|---:|---:|"]
    for c in m["conds"][1:]:
        out += [f"| {c['key']} | {x['desc']} | {x['before']} | {x['after']} |" for x in c["changes"]] or [f"| {c['key']} | 차이 없음 | | |"]

    # 첫 보고 표
    out += ["", f"## 첫 보고 표: 챕터 · 목표별({hname[main]})", "",
            f"미달률의 분모는 시작한 표본 전체 {n:,}명이다. 평균은 전원이 달성했을 때만 전체 평균이고, 미달이 있으면 달성자 평균과 인원을 적는다. "
            "변경 전후는 미달률이다.", "",
            "| ACT | 챕터 | 목표 | 구분 | 목표 분 | 평균 | P50 | P90 | P95 | 기한 내 미달률 | 미달 원인(중복 가능) | " + " | ".join(f"{k} 미달률" for k in others) + " |",
            "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---|" + "---:|" * len(others)]
    for i, c in enumerate(R0["criteria"]):
        if c.get("skip"):
            continue
        tm = c["time"]["play"]
        ot = []
        for k in others:
            x = res[(k, main)]["summary"]["criteria"][i]
            ot.append(miss(x["by_plan"], n))
        out.append(f"| {act[c['ch']]} | {R0['chapters'][c['ch']]['name']} | {c['name']} | {X.NEED[c['need']]} | {g(c['plan'])} | {mean(tm)} | {tcell(tm, 'p50')} | "
                   f"{tcell(tm, 'p90')} | {tcell(tm, 'p95')} | {miss(c['by_plan'], n)} | {cause(c)} | " + " | ".join(ot) + " |")

    # 챕터 흐름
    out += ["", "## 챕터 종료 시각: 계획과 실제", "", "계획은 기획 입력이고 실행에 쓰지 않는다. 단위는 누적 플레이 분. "
            "「판정 유보」는 관측이 끝난 표본이 더 일찍 달성했을 수도 있어 그 분위 시각이 확정되지 않은 칸이다.", ""]
    for h in hname:
        out += [f"### {hname[h]}", "", "| 챕터 | 계획(허용) | " + " | ".join(f"{k} P50 / P90 / P95" for k in cname) + " | 기준안 속도 |",
                "|---|---:|" + "---:|" * len(cname) + "---|"]
        for i, c in enumerate(res[(base, h)]["summary"]["chapters"]):
            cells = []
            for k in cname:
                x = res[(k, h)]["summary"]["chapters"][i]["time"]["play"]
                cells.append(" / ".join(tcell(x, q) for q in ("p50", "p90", "p95")))
            win = m["tempo"]["chapters"][i]
            out.append(f"| {c['name']} | {g(c['plan'])} ({g(win['win_from'])}~{g(win['win_to'])}) | " + " | ".join(cells) + f" | {X.PACE[c['pace']]} |")
        fin = [f"{k} {res[(k, h)]['summary']['ends'].get('첫 회차 완료', 0):,}/{n:,}명" for k in cname]
        out += ["", "첫 회차 완료: " + " · ".join(fin), ""]

    # 경과일과 대기
    out += ["## 경과일과 대기", "", "하루·주 한도에 걸려 할 일이 없으면 그날 남은 접속 시간은 대기로 흘러간다. 그래서 플레이 분은 계획보다 짧아도 경과일은 그만큼 짧아지지 않는다. 접속 분 − 플레이 분 = 대기. 「계획 일수」는 계획 분을 하루 접속 분으로 나눈 환산값이며 따로 정한 목표가 아니다.", "",
            "| 플레이 유형 | 조건 | 계획 일수(환산) | 첫 회차 완료 경과일 P50 / P90 / P95 | 플레이 분 P50 | 접속 분(대기 포함) P50 | 대기 P50 / P90 |", "|---|---|---:|---:|---:|---:|---:|"]
    ses = {c["key"]: c["session"] for c in m["cohorts"]}
    for h in hname:
        for k in cname:
            f, w = res[(k, h)]["summary"]["finish"], res[(k, h)]["summary"]["waits"]
            out.append(f"| {hname[h]} | {k} | {-(-R0['chapters'][-1]['plan'] // ses[h]):g}일 | {' / '.join(tcell(f['day'], q) for q in ('p50', 'p90', 'p95'))}일 | {tcell(f['play'], 'p50')} | {tcell(f['clock'], 'p50')} | {g(w['p50'])} / {g(w['p90'])} |")
    out += [""]

    # 변경 파급
    out += ["## 한 값만 바꿨을 때 챕터별 파급(같은 표본끼리 짝지은 차이)", "",
            "비교안 − 기준안, 분. 빨라짐/늦어짐/같음은 짝지은 표본 수다. 원인 후보를 확인하는 단일 변수 실험이며, 좋은 결과만 남기지 않는다.", ""]
    for k in others:
        out += [f"### {k} {cname[k]}", ""]
        out += ["| 챕터 | " + " | ".join(f"{hname[h]} 평균 (빨라짐/늦어짐/같음)" for h in hname) + " |", "|---|" + "---:|" * len(hname)]
        prs = {h: res[(k, h)]["pair"] for h in hname}
        for i, c in enumerate(R0["chapters"]):
            out.append(f"| {c['name']} | " + " | ".join(f"{sg(p['chapters'][i]['mean'])} ({p['chapters'][i]['faster']}/{p['chapters'][i]['slower']}/{p['chapters'][i]['same']})"
                                                       for p in prs.values()) + " |")
        out += ["", "같은 짝의 경과일 차이(일, 평균). 하루 한도 때문에 기다리던 날에 할 일이 생기면 플레이 분은 늘고 경과일은 줄 수 있다.", "",
                "| 챕터 | " + " | ".join(f"{hname[h]} (빨라짐/늦어짐)" for h in hname) + " |", "|---|" + "---:|" * len(hname)]
        for i, c in enumerate(R0["chapters"]):
            out.append(f"| {c['name']} | " + " | ".join(f"{sg(p['chapters'][i]['day'], 2)} ({p['chapters'][i]['day_faster']}/{p['chapters'][i]['day_slower']})" for p in prs.values()) + " |")
        out += [""]
        out += [f"- {hname[h]}: 거래가 끝까지 같은 표본 {p['identical']}/{p['pairs']}명, 거래가 처음 갈라진 시각 중앙 {g((p['diverged'] or {}).get('p50'))}분" for h, p in prs.items()]
        x = prs[main]
        moved = [(R0["criteria"][j], y) for j, c0 in enumerate(R0["criteria"]) if not c0.get("skip") for y in x["criteria"] if y["key"] == c0["key"]
                 and res[(k, main)]["summary"]["criteria"][j]["by_plan"] != c0["by_plan"]]
        out += ["", f"목표 분까지 달성 인원이 달라진 목표({hname[main]}):", ""]
        for c0, y in moved:
            c1 = next(z for z in res[(k, main)]["summary"]["criteria"] if z["key"] == c0["key"])
            out.append(f"- {c0['name']}({X.NEED[c0['need']]}, {g(c0['plan'])}분): {c0['by_plan']:,} → {c1['by_plan']:,}명"
                       + (f" · 둘 다 달성한 {y['both']:,}쌍의 평균 차이 {sg(y['mean'])}분" if y["both"] else " · 관측 끝까지 둘 다 달성한 쌍 없음")
                       + f", 기준안만 {y['only_a']}명, {k}만 {y['only_b']}명")
        out += [] if moved else ["- 없음"]
        out += [""]

    # 늦어진 챕터에서 무엇에 더 썼는가(표본 전체 평균, 챕터 수지)
    out += [f"## 비교안에서 늦어진 챕터는 무엇에 더 썼나({hname[main]}, 표본 평균)", "",
            "짝지은 평균이 5분 넘게 늦어진 챕터에서, 성장 소비 + 교환 지출이 가장 많이(비율) 늘어난 재료 5개와 그 재료를 가장 많이 더 쓴 곳. "
            "늘어난 까닭의 후보이며 인과로 확정하지 않는다.", "",
            "| 비교안 | 챕터 | 평균 차이(분) | 재료 | 기준안 → 비교안 소비 | 가장 많이 더 쓴 곳(기준안 → 비교안) |", "|---|---|---:|---|---:|---|"]
    late = 0
    for k in others:
        for i, c in enumerate(R0["chapters"]):
            d = res[(k, main)]["pair"]["chapters"][i]["mean"]
            if d is None or d <= 5:
                continue
            A, B = ({x["item"]: x for x in (docs[(q, main)]["ledger"].get(str(i)) or {}).get("rows") or []} for q in (base, k))
            use = lambda x: x["spent"] + x["ex_out"] if x else 0
            more = sorted(((use(B[it]) / max(use(A.get(it)), 0.1), it) for it in B if use(B[it]) - use(A.get(it)) >= 0.5), reverse=True)[:5]
            for _q, it in more:
                late += 1
                sa = {x["name"]: x["mean"] for x in (A.get(it) or {}).get("sink") or []}
                sb = {x["name"]: x["mean"] for x in B[it]["sink"]}
                w = max(sb, key=lambda z: (sb[z] - sa.get(z, 0), z))
                out.append(f"| {k} | {c['name']} | {sg(d)} | {B[it]['name']} | {g(use(A.get(it)), 1)} → {g(use(B[it]), 1)} | {w} ({g(sa.get(w, 0), 1)} → {g(sb[w], 1)}) |")
    out += [""] if late else ["| 없음 | | | | | |", ""]

    out += [f"## 선택 투자가 필수 성장을 늦춘 시간(기준안 추정, {hname[main]})", "",
            "필수 목표에 모자랐던 재료를 먼저 쓴 양 ÷ 그 구간의 분당 획득량. 원장에서 나온 후보 값이고, 확인은 위 단일 변수 비교로 한다.", "",
            "| 목표 | 늦어진 표본 | P50 | P90 | 대표 재료 ← 먼저 쓴 곳 |", "|---|---:|---:|---:|---|"]
    dl = [c for c in R0["criteria"] if c.get("delay")]
    out += [f"| {c['name']} | {c['delay']['n']:,}/{n:,}명 | {g(c['delay']['p50'], 1)}분 | {g(c['delay']['p90'], 1)}분 | {c['delay']['item_name']} ← {c['delay']['sink']} |" for c in dl]
    out += [] if dl else ["| 없음 | | | | |"]
    out += [""]

    # 핵심 재료 수지: 바꾼 값이 가리키는 품목
    items = {}
    for c in m["conds"][1:]:
        for v in c["vars"]:
            its = [v["item"]] if v.get("item") else []
            if v.get("var") == "가정값":           # 가정이 바꾼 지급 규칙의 품목(두 팩에서 달라진 규칙을 찾는다)
                its += [it for r, x in t._pack(m, c["key"])["reward_rules"].items() if x != pack["reward_rules"].get(r) for it in x.get("grant") or {}]
            for it in its:
                items[it] = pack["currencies"][it]["name"]
    out += [f"## 바꾼 재료의 챕터별 수지({hname[main]}, 표본 평균)", "",
            "기초 + 직접 생산 + 교환·개봉 유입 − 성장 소비 − 교환 지출 − 기타 − 만료 = 기말. 표본마다 실제 챕터 경계로 잘랐다.", ""]
    for it, nm in items.items():
        out += [f"### {nm}", "", "| 챕터 | " + " | ".join(f"{k} 기초 → 받음 → 씀 → 기말" for k in cname) + " | 기준안에서 가장 많이 준 곳 | 기준안에서 가장 많이 쓴 곳 |",
                "|---|" + "---:|" * len(cname) + "---|---|"]
        for i, c in enumerate(R0["chapters"]):
            cells, src, snk = [], "-", "-"
            for k in cname:
                r = next((x for x in (docs[(k, main)]["ledger"].get(str(i)) or {}).get("rows") or [] if x["item"] == it), None)
                if not r:
                    cells.append("-")
                    continue
                cells.append(f"{g(r['opening'], 1)} → {g(r['received'] + r['ex_in'] + r['refund'], 1)} → {g(r['spent'] + r['ex_out'] + r['other_out'] + r['expired'], 1)} → {g(r['closing'], 1)}")
                if k == base:
                    src = f"{r['src'][0]['name']} {g(r['src'][0]['mean'], 1)}" if r["src"] else "-"
                    snk = f"{r['sink'][0]['name']} {g(r['sink'][0]['mean'], 1)}" if r["sink"] else "-"
            out.append(f"| {c['name']} | " + " | ".join(cells) + f" | {src} | {snk} |")
        out += [""]

    # 체험
    out += [f"## 체험이 약해질 수 있는 구간(기준안, {hname[main]})", "",
            "성장 공백은 재료를 들인 투자나 장비 제작이 없는 플레이 분이다(구간 시작~첫 성장, 마지막 성장~종료 포함). 보상으로 받은 장비는 성장으로 세지 않고 따로 적는다. 숫자는 후보일 뿐이고 재미나 실제 체감을 뜻하지 않는다.", "",
            "| 챕터 | 성장 단계 | 성장 시점 | 받은 장비 | 최장 공백 P50 / P90 / P95 | 공백의 경과일 P90 | 반복 전투 비중 | 연속 무보상 P90 | 성장 0회 | 한 번에 몰린 단계 P90 | 다음 챕터 비용을 이미 가진 비율 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for i, c in enumerate(R0["chapters"]):
        q = R0["growth"].get(str(i))
        ov = R0["over"].get(str(i)) or {}
        if not q:
            continue
        nn = ov.get("next_n")
        out.append(f"| {c['name']} | {g(q['steps']['mean'], 1)} | {g(q['moments']['mean'], 1)} | {g(q['free']['mean'], 1)} | {g(q['gap']['p50'])} / {g(q['gap']['p90'])} / {g(q['gap']['p95'])} | {g(q['gap_day']['p90'])}일 | "
                   f"{g((q['repeat'] or 0) * 100)}% | {g(q['noreward']['p90'])}회 | {q['zero']}명 | {g(q['burst']['p90'])} | {'-' if not nn else pct(ov['paid'], nn)} |")
    al = R0["growth"]["all"]
    out += ["", f"시작 후 첫 유효 성장까지 P50 {g(al['first']['p50'])}분, P95 {g(al['first']['p95'])}분.", ""]
    for x in res[(base, main)]["playtest"]:
        out += [f"### 확인할 구간: {x['name']}", "", f"새 성장이 없는 시간 P50 {g(x['gap_p50'])}분 · P90 {g(x['gap_p90'])}분, 반복 전투 {g((x['repeat'] or 0) * 100)}%, 성장 0회 {x['zero']}/{x['n']}명.", ""]
        out += [f"- {q}" for q in x["questions"]] + [""]
    return "\n".join(out).rstrip() + "\n"


def stamp(path=OUT):
    """보고서에 적힌 원본 해시(시험이 현재 원본과 대조한다)."""
    import re
    m = re.search(r"원본 파일 해시 \| `([0-9a-f]{64})`", path.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, help="표본·결과를 저장할 폴더(커밋하지 않는다)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--xlsx", help="결과 엑셀을 쓸 경로")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    app = App(Path(a.data), workers=a.workers)
    rid = main_run(app)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(render(app.tempo, rid), encoding="utf-8")
    if a.xlsx:
        Path(a.xlsx).write_bytes(app.tempo.export(rid)[0])
    print("실행 번호", rid, "→", a.out, a.xlsx or "")


if __name__ == "__main__":
    main()
