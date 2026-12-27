"""37차 시뮬레이션 확인: 초소장 격파 계정 첫 성공 합금 C(현행 2) / ONE(계획 1) / A(계획 0).

웹 화면과 같은 경로(PolicyAPI.compare → 기존 비교 엔진 → compare_result)로 돌린다. 데이터는 임시 폴더에만 쓴다(webdata 안 씀).
기본 조건: last_light, novice_25, 시드 4101–4103 × 100명, linked, 검토 표준 설정, 성장 기준 ex_first_gear, 합금 누적 150분.

    python tools/content_policy_sim.py [--runs 100] [--seeds 4101,4102,4103] [--json out.json]
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from growthsim.web.app import App  # noqa: E402

RULE = "R/b_region/first|alloy_chip"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=100)
    ap.add_argument("--seeds", default="4101,4102,4103")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--json")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="growthsim-policy-") as d:
        app = App(Path(d), workers=a.workers)
        app.runner.start()
        P = app.cpolicy
        pid = next(x["id"] for x in P.list_docs("last_light") if x["example"])
        r = P.compare({"study": "last_light", "policy": pid, "item": "alloy_chip", "T": 150, "base_label": "C · 현행 2",
                       "seeds": [int(s) for s in a.seeds.split(",")], "runs": a.runs, "cohorts": ["novice_25"],
                       "candidates": [{"key": "ONE", "label": "계획 1", "quantities": {"b_region": {RULE: 1}}},
                                      {"key": "A", "label": "계획 0", "quantities": {"b_region": {RULE: 0}}}]})
        rid = r["run"]
        while app.store.status(rid)["status"] not in ("done", "failed", "cancelled"):
            time.sleep(3)
        res = P.compare_result({"run": rid})
    g = (res.get("growth") or {}).get("by_candidate") or {}
    print("| 안 | 제작 | 숙련 | 간격(분) | 동시 | 150분 합금 유입 | 출처별 | 합금 부족(숙련) |")
    print("|---|---|---|---|---|---|---|---|")
    for k, c in res["candidates"].items():
        m = {x["key"]: x for x in g.get(k, {}).get("metrics", [])}
        s = c["supply"]
        src = ", ".join(f"{s['names'].get(x, x)} {v}" for x, v in s["by_source"].items())
        short = (m.get("mastery", {}).get("short_currencies") or {}).get("alloy_chip", 0)
        print(f"| {k} | {m['craft']['achieved']}/{m['craft']['n']} | {m['mastery']['achieved']}/{m['mastery']['n']} | "
              f"{m['pace']['value']:g} | {m['same']['value'] * 100:.1f}% | {s['in_total']} | {src} | {short} |")
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
