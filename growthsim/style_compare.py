"""두 스타일(디파잉 페이트 기본 팩 · 마영전 비교 팩) 사이의 직접 비교.

각 스타일의 growth compare 결과(같은 코호트·시드·모드)를 읽어, 두 팩에서 **동등하게 정의된 목표**만 나란히 놓는다.
동등 = 같은 compare_key이면서 목표 수치 정의(target)·기한·범위·모집단이 같고, 코호트 정의(회차 분·라벨)도 같다.
필수 투자 목록은 스타일마다 다른 것이 정상이라 비교 조건이 아니다(무엇을 거쳐 같은 상태에 닿는지가 비교 대상).
스타일 전용 목표와 재화는 직접 비교하지 않고 따로 나열한다. 보스 클리어율은 쓰지 않는다.
"""
from __future__ import annotations

STYLE_SCHEMA = "styles/1"
TIME_KEYS = ("unlock", "investable", "invested", "achieved")


def _pack(doc, key=None):
    key = key or doc["baseline"]
    return doc["metadata"]["packs"][key]["snapshot"]


def _goal_def(g):
    return {k: g[k] for k in ("target", "deadline", "scope", "population")}


def match_goals(pa, pb):
    """(직접 비교 목록 [(키, 목표 a, 목표 b)], 제외 목록 [(스타일, 목표, 사유)])."""
    ka = {g["compare_key"]: gid for gid, g in pa["goals"].items() if g.get("compare_key")}
    kb = {g["compare_key"]: gid for gid, g in pb["goals"].items() if g.get("compare_key")}
    pairs, excluded = [], []
    for key, ga in ka.items():
        gb = kb.get(key)
        if gb is None:
            excluded.append(("a", ga, f"compare_key {key}가 다른 스타일에 없음"))
            continue
        da, db = _goal_def(pa["goals"][ga]), _goal_def(pb["goals"][gb])
        if da != db:
            diff = [k for k in da if da[k] != db[k]]
            excluded.append(("a", ga, f"compare_key {key}의 정의가 다름({', '.join(diff)})"))
            excluded.append(("b", gb, f"compare_key {key}의 정의가 다름({', '.join(diff)})"))
            continue
        pairs.append((key, ga, gb))
    for key, gb in kb.items():
        if key not in ka:
            excluded.append(("b", gb, f"compare_key {key}가 다른 스타일에 없음"))
    for side, p, keyed in (("a", pa, ka), ("b", pb, kb)):
        for gid, g in p["goals"].items():
            if not g.get("compare_key"):
                excluded.append((side, gid, "스타일 전용 목표(compare_key 없음)"))
    return pairs, excluded


def compare_styles(doc_a, doc_b, cand_a=None, cand_b=None):
    cand_a = cand_a or doc_a["baseline"]
    cand_b = cand_b or doc_b["baseline"]
    for d, c in ((doc_a, cand_a), (doc_b, cand_b)):
        if c not in d["keys"]:
            raise ValueError(f"후보 {c}가 결과에 없습니다")
    pa, pb = _pack(doc_a, cand_a), _pack(doc_b, cand_b)
    cohorts = [c for c in doc_a["cohorts"] if c in doc_b["cohorts"]]
    co_bad = [c for c in cohorts if pa["cohorts"][c]["session_minutes"] != pb["cohorts"][c]["session_minutes"]]
    if co_bad:
        raise ValueError(f"코호트 정의(회차 분)가 다릅니다: {', '.join(co_bad)}")
    modes = [m for m in doc_a["modes"] if m in doc_b["modes"]]
    same_samples = doc_a["runs_per_seed"] == doc_b["runs_per_seed"] and doc_a["seeds"] == doc_b["seeds"]
    pairs, excluded = match_goals(pa, pb)
    rows = []
    for mode in modes:
        for co in cohorts:
            ra = doc_a["results"][mode][f"{cand_a}|{co}"]
            rb = doc_b["results"][mode][f"{cand_b}|{co}"]
            for key, ga, gb in pairs:
                a, b = ra["goals"][ga], rb["goals"][gb]

                def side(x, pack, gid):
                    return {"goal": gid, "name": x["name"], "required_investments": pack["goals"][gid]["required_investments"],
                            "achievement_rate": x["achievement_rate"], "achieved": x["achieved"], "population": x["population"],
                            "censored": x["status"].get("censored", 0), "investable_rate": x["investable_rate"],
                            "status": x["status"], "prereq_blocked_by": x["prereq_blocked_by"],
                            "first_incomplete": x["first_incomplete"],
                            "times_p50": {k: x["times"][k]["p50"] for k in TIME_KEYS},
                            "times_rate": {k: x["times"][k]["rate"] for k in TIME_KEYS}}
                rows.append({"mode": mode, "cohort": co, "compare_key": key, "a": side(a, pa, ga), "b": side(b, pb, gb),
                             "diff_b_minus_a": b["achievement_rate"] - a["achievement_rate"]})
    ledger = {}
    for side, doc, cand, pack in (("a", doc_a, cand_a, pa), ("b", doc_b, cand_b, pb)):
        ledger[side] = {}
        for mode in modes:
            for co in cohorts:
                cs = doc["results"][mode][f"{cand}|{co}"]["currency_stats"]
                ledger[side][f"{mode}|{co}"] = {
                    cur: {"inflow_mean": x["inflow"]["mean"], "spend_mean": x["spend"]["mean"], "end_p50": x["end"]["p50"],
                          "short_unique_rate": x["short_unique_rate"]}
                    for cur, x in cs.items() if cur in (doc["spec"].get("focus_currencies") or cs)}
    return {
        "schema": STYLE_SCHEMA,
        "notice": "가상 수치 비교입니다. 원작 수치가 아닙니다. 동등하게 정의된 목표만 직접 비교하고 보스 클리어율은 쓰지 않습니다.",
        "a": {"pack": pa["pack"]["id"], "title": pa["pack"]["title"], "candidate": cand_a, "label": doc_a["labels"][cand_a],
              "spec": doc_a["spec"]["id"], "pack_sha256": doc_a["pack_sha256"][cand_a]},
        "b": {"pack": pb["pack"]["id"], "title": pb["pack"]["title"], "candidate": cand_b, "label": doc_b["labels"][cand_b],
              "spec": doc_b["spec"]["id"], "pack_sha256": doc_b["pack_sha256"][cand_b]},
        "same_samples": same_samples, "runs_per_seed": doc_a["runs_per_seed"], "seeds": doc_a["seeds"],
        "modes": modes, "cohorts": cohorts, "cohort_labels": {c: pa["cohorts"][c]["label"] for c in cohorts},
        "pairs": [{"compare_key": k, "a": ga, "b": gb, "definition": _goal_def(pa["goals"][ga])} for k, ga, gb in pairs],
        "excluded": [{"style": s, "goal": g, "reason": r} for s, g, r in excluded],
        "rows": rows, "ledger": ledger,
        "currency_names": {"a": {c: d["name"] for c, d in pa["currencies"].items()},
                           "b": {c: d["name"] for c, d in pb["currencies"].items()}},
    }


MODE_LABEL = {"fixed_activity": "동일 활동 재생(고정 활동)", "linked": "경로 선택 허용(연결)"}


def format_styles(res):
    a, b = res["a"], res["b"]
    pct = lambda v: f"{v * 100:5.1f}%"
    t = lambda v: "-" if v is None else f"{v:.0f}"
    L = [f"=== 두 스타일 직접 비교: {a['pack']}({a['label']}) vs {b['pack']}({b['label']}) ===", res["notice"],
         f"표본: 셀마다 {res['runs_per_seed']}명 × 시드 {len(res['seeds'])}개 {res['seeds']}"
         + ("" if res["same_samples"] else " — 주의: 두 결과의 표본 설정이 다릅니다"), ""]
    L.append("[직접 비교하는 목표: 두 팩에서 정의(목표 수치·기한·범위·모집단)가 같은 것만]")
    for p in res["pairs"]:
        d = p["definition"]
        L.append(f"  {p['compare_key']}: A {p['a']} / B {p['b']} · 목표 {d['target']} · 기한 누적 {d['deadline']['value']}분")
    L.append("")
    for mode in res["modes"]:
        L.append(f"##### {MODE_LABEL.get(mode, mode)} #####")
        L.append("  목표 키                  코호트      A 달성률(달성/분모)   B 달성률(달성/분모)   B−A      "
                 "P50 분 A: 해금/투자가능/투자/달성 | B")
        for r in [x for x in res["rows"] if x["mode"] == mode]:
            ra, rb = r["a"], r["b"]
            ta = "/".join(t(ra["times_p50"][k]) for k in TIME_KEYS)
            tb = "/".join(t(rb["times_p50"][k]) for k in TIME_KEYS)
            L.append(f"  {r['compare_key']:<24}{res['cohort_labels'][r['cohort']]:<10}"
                     f"{pct(ra['achievement_rate'])} ({ra['achieved']}/{ra['population']})   "
                     f"{pct(rb['achievement_rate'])} ({rb['achieved']}/{rb['population']})   "
                     f"{r['diff_b_minus_a'] * 100:+6.1f}%p  {ta} | {tb}")
        L.append("")
    L.append("[직접 비교하지 않는 목표]")
    for e in res["excluded"]:
        L.append(f"  {'A' if e['style'] == 'a' else 'B'} {e['goal']}: {e['reason']}")
    L.append("")
    L.append("[재화는 스타일마다 달라 합산·직접 비교하지 않음: 1인 평균 유입/지출, 기말 P50, 확정 부족 비율(연결 모드)]")
    for side in ("a", "b"):
        L.append(f"  {res[side]['pack']}")
        for co in res["cohorts"]:
            led = res["ledger"][side].get(f"linked|{co}") or {}
            cells = [f"{res['currency_names'][side].get(c, c)} {x['inflow_mean']:.1f}/{x['spend_mean']:.1f}/{t(x['end_p50'])}/"
                     f"{x['short_unique_rate'] * 100:.0f}%" for c, x in led.items()]
            L.append(f"    {res['cohort_labels'][co]}: " + " · ".join(cells))
    return "\n".join(L)
