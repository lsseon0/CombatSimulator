"""53차 결과 정리: 저장된 표본 → docs/53-enhance-design/path.json(웹 데모가 읽는 결과)과 report.md(계산 검산표·적용률·수지·표본 원장).

    PYTHONPATH=. python tools/heroes53/report.py --data webdata

여기서 새로 셈하지 않는다. 단계 계산은 growthsim.enhance, 경로 집계·원장은 growthsim.enhance_path의 값을 그대로 적는다.
"""
import argparse
import json
from pathlib import Path

from growthsim import enhance as H
from growthsim import enhance_path as P

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "53-enhance-design"
SRC = "ex-heroes_kr_route_a_52"


def f(v, d=2):
    return "미도달" if v is None else f"{v:,.{d}f}".rstrip("0").rstrip(".") if d else f"{v:,.0f}"


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(str(c) for c in r) + " |" for r in rows)])


def steps_md(design, title):
    r, out = H.evaluate(design), [f"### {title}", ""]
    rows = []
    for p in design["plans"]:
        x = r["plans"][p["id"]]
        for k, v in [*[(f"+{int(t) - 1}→+{t}", v) for t, v in x["steps"].items()], ("경로 전체", x["path"])]:
            m = v["money"]
            rows.append([p["name"], k, f(v["tries"], 4), v["p50"], v["p90"], v["p95"], f"{v['sure'] * 100:.2f}%" if "sure" in v else "", f(sum(v["aid"].values()), 4), *([f(m["mean"]), f(m["p90"]), f(m["p95"])] if m else ["미산정"] * 3)])
    return out + [table(["안", "범위", "평균 시도", "P50", "P90", "P95", "확정까지", "평균 재료", "평균 비용", "비용 P90", "비용 P95"], rows), ""], r


def main():
    from growthsim.web.app import App
    from tools.heroes53.paths import Paths
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="webdata")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    e = Paths(App(a.data, workers=1))
    ids, base = json.loads((Path(a.data) / "enhance" / "h53.json").read_text(encoding="utf-8")), e.base(SRC)
    links = {x["run"]: x for x in base["runs"]}
    doc = {"sha": base["source"]["sha"], "at": None, "runs": [], "docs": {}, "people": {}}
    for i, (k, rid) in enumerate(ids.items(), 1):
        x, r = links[rid], f"r{i}"
        d = dict(e.path(rid), run=r)
        doc["at"] = max(doc["at"] or "", x["at"][:10])
        doc["runs"].append({"run": r, "state": x["state"], "name": x["name"], "plans": [{n: p[n] for n in ("id", "name", "key", "cond")} for p in x["plans"]]})
        doc["docs"][r] = d
        doc["people"][r] = {p["cond"]: {str(q["idx"]): dict(e.attempts(rid, p["cond"], q["idx"]), run=r) for q in p["pick"]} for p in d["plans"]}
    (out / "path.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

    md = ["# 53차 강화 설계: 계산 검산과 1,000명 경로 결과", "", "`tools/heroes53/run.py`로 돌리고 `tools/heroes53/report.py`로 만든 파일이다. 어느 안이 낫다고 고르지 않는다.", "", "## 단계 계산", ""]
    s, _ = steps_md(base["design"], f"{base['design']['name']} (일반 +3%p 공식 · 상위 +6%p 이용자 글)")
    md += s
    five = json.loads(json.dumps(base["design"]))
    five["aids"]["high"]["up"] = 5
    md += steps_md(five, "같은 표에서 상위 보정만 +5%p")[0]
    s, r = steps_md(base["virtual"], "가상 단가 예시(검산용 단위. 게임의 골드·시세가 아니다)")
    md += s
    md += [table(["+14→+15 손익분기", "1개가 줄이는 시도", "평균 비용이 같아지는 단가"], [[b["name"] if "name" in b else k, f(b["per_try"], 5), f(b["step"]["v"], 3)] for k, b in r["breakeven"].items()]), ""] if r.get("breakeven") else []
    md += ["## 성장 경로 적용", ""]
    for rn in doc["runs"]:
        d = doc["docs"][rn["run"]]
        md += [f"### {rn['name']}", "", f"{d['cohort']['name']} · {d['samples']:,}명 · 최대 {d['days']}일 · 시드 {d['seed']} · 기술 오류 {d['tech']}명 · 끝난 까닭 " + " / ".join(f"{p['name']} {json.dumps(p['ends'], ensure_ascii=False)}" for p in d["plans"][:1]), ""]
        md += [table(["안", "단계", "실제 시도", "쓰려던 횟수", "실제 넣은 재료", "적용률", "낮은 재료로", "재료 없이", "기다림(회)"],
                     [[p["name"], f"+{s['stage'] - 1}→+{s['stage']}", f(s["tries"], 3), f(s["want"], 3), f(s["used"], 3), "-" if s["share"] is None else f"{s['share'] * 100:.1f}%", f(s["lower"], 3), f(s["plain"], 3), f(s["waits"], 3)] for p in d["plans"] for s in p["use"]["stages"]]), ""]
        md += [table(["안", "목표", "기한 내", "달성", "달성자 평균", "P50", "P90", "P95"], [[p["name"], g["name"], f"{g['ontime'] * 100:.1f}%", g["done"], *(f(g[q], 0) for q in ("mean", "p50", "p90", "p95"))] for p in d["plans"] for g in p["goals"] if g["gear"]]), ""]
        md += [table(["안", "품목", "시작", "받은 양", "쓴 양", "남은 양", "쓴 곳"], [[p["name"], x["name"], f(x["open"], 1), f(x["got"], 1), f(x["spent"], 1), f(x["left"], 1), " · ".join(f"{n} {f(q, 1)}" for n, q, _ in x["out"] if q >= 0.05)] for p in d["plans"] for x in p["use"]["flows"]]), ""]
    (out / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("path.json", f"{(out / 'path.json').stat().st_size:,}바이트", "report.md", len(md), "줄")


if __name__ == "__main__":
    main()
