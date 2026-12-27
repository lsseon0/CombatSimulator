"""40차 A 대조: 39차 동결 원본(기존안·조정안)을 다른 규칙을 바꾸기 전 확률 실행으로 다시 세어 지시서 대조값과 비교한다.

    python tools/check40a.py --out <커밋 밖 폴더> [--workers 4] [--cache 폴더]

센 값은 표본 기록(goals·att·suc)만으로 직접 집계한다(제품 집계 함수 aggregate·review_lines를 쓰지 않는다).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from growthsim import wbrun as W  # noqa: E402

FILES = {"기존안": "last_light_expansion_39.xlsx", "조정안": "last_light_expansion_39_adjusted.xlsx"}
FULL = {"cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101, 4102, 4103], "n": 100}
STD = {"cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101], "n": 50}


def g0_count(recs, goal="G0"):
    out = {"all": Counter(), "by_order": {}, "by_group_order": {}}
    for (c, o, s, i), r in recs:
        g = r["goals"].get(goal)
        if g is None:
            continue
        key = "target" if g.get("asg", True) else "non_target"
        out["all"][key] += 1
        if not g.get("asg", True):
            continue
        ok = 1 if g["ok"] else 0
        out["all"]["ok"] += ok
        bo = out["by_order"].setdefault(o, Counter())
        bo["n"] += 1
        bo["ok"] += ok
        bg = out["by_group_order"].setdefault(f"{r.get('group')}/{o}", Counter())
        bg["n"] += 1
        bg["ok"] += ok
    return {"all": dict(out["all"]), "by_order": {k: dict(v) for k, v in out["by_order"].items()},
            "by_group_order": {k: dict(v) for k, v in sorted(out["by_group_order"].items())}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--cache")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cache = W.Cache(a.cache or out / "cache")
    res = {"engine": W.ENGINE, "files": {}}
    for label, fn in FILES.items():
        data = (W.WB_DIR / fn).read_bytes()
        r = W.compile_source(data)
        assert not r["errors"], r["errors"][:2]
        ent = {"file": fn, "xlsx_sha256": hashlib.sha256(data).hexdigest(), "pack_sha": r["pack_sha"]}
        for name, spec in (("standard400", STD), ("full2400", FULL)):
            job = W.Job(name, fn, spec, len(W.expand_spec(spec)))
            W.run_job(job, r["pack"], r["pack_sha"], cache, a.workers)
            assert job.state == "done", job.error
            recs = W.records(cache, r["pack_sha"], spec)
            att = sum(sum(x["att"].values()) for _k, x in recs)
            suc = sum(sum(x["suc"].values()) for _k, x in recs)
            ent[name] = {"samples": len(recs), "computed": job.done - job.cached, "reused": job.cached,
                         "attempts": att, "successes": suc, "G0": g0_count(recs)}
            print(label, name, ent[name]["samples"], "att", att, "suc", suc, ent[name]["G0"]["all"], flush=True)
        res["files"][label] = ent
    (out / "check40a.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("->", out / "check40a.json")


if __name__ == "__main__":
    main()
