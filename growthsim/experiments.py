"""비교 프리셋(B 재료 병목, C 장비와 숙련, D 최초 보상, P 파밍 정책 쌍) 실행.

모든 변형은 같은 프로필·시드·run_index 집합·관측 기간으로 실행한다. 따라서 변형 사이의 차이는 설정 차이에서만 온다.
적용 순서: 기본 설정 → 시나리오 → 변형 overrides → 사용자 --set.
"""
from __future__ import annotations

from collections import Counter

from .config import ConfigError, content_chain, deep_merge, goal_content, resolve
from .stats import HORIZON_KEYS, _within, aggregate, run_profile


def variant_config(raw, var, user_overrides=None):
    ov = deep_merge(var.get("overrides", {}), user_overrides or {})
    cfg = resolve(raw, var["scenario"], ov)
    cfg["variant"] = {"key": var["key"], "label": var["label"]}
    return cfg


def reward_totals(cfg, role, clears):
    """역할 콘텐츠를 clears번 클리어했을 때의 총 지급량(최초 + 반복 × clears, 보급 포함)."""
    chain = content_chain(cfg)
    content = {"intro": chain[0], "farm": chain[1], "goal": goal_content(cfg)}[role]
    c = cfg["contents"][content]
    total = Counter()
    for k, v in c["first_reward"].items():
        total[k] += v
    sup = cfg["supply"]
    if sup["enabled"]:
        for k, v in sup["on_first_clear"].get(content, {}).items():
            total[k] += v
    for k, v in c["success_reward"].items():
        total[k] += v * clears
    first = {k: v for k, v in c["first_reward"].items() if v}
    rep = {k: v for k, v in c["success_reward"].items() if v}
    return content, {k: v for k, v in sorted(total.items()) if v}, first, rep


def check_match(raw, exp, user_overrides):
    m = exp["match_first_reward"]
    rows = []
    for var in exp["variants"]:
        cfg = variant_config(raw, var, user_overrides)
        content, total, first, rep = reward_totals(cfg, m["role"], m["clears"])
        rows.append({"variant": var["key"], "label": var["label"], "content": content,
                     "first": first, "repeat": rep, "total": total})
    totals = {tuple(sorted(r["total"].items())) for r in rows}
    if len(totals) != 1:
        detail = "; ".join(f"{r['variant']}={r['total']}" for r in rows)
        raise ConfigError(f"{exp['label']}: {m['role']} {m['clears']}회 클리어 시점의 총 지급량이 다릅니다: {detail}")
    return {"role": m["role"], "clears": m["clears"], "rows": rows}


def paired(cfg_a, res_a, res_b, horizons):
    """같은 run_index끼리 비교: 목표(최종 보스 첫 성공)와 성장 목표 도달 시점."""
    target = "mastery_1" if cfg_a["weapon"]["mode"] == "blueprint" else "weapon"
    out = {}
    for hk, h in horizons.items():
        hz = None if hk == "full" else (h["kind"], h["limit"])
        row = {}
        for key in ("final_clear", target):
            c = Counter()
            diffs = []
            for a, b in zip(res_a, res_b):
                ma, mb = a["milestones"].get(key), b["milestones"].get(key)
                ia, ib = _within(ma, hz), _within(mb, hz)
                if ia and ib:
                    d = mb["minutes"] - ma["minutes"]
                    diffs.append(d)
                    c["b_earlier" if d < 0 else "b_later" if d > 0 else "same"] += 1
                elif ia:
                    c["only_a"] += 1
                elif ib:
                    c["only_b"] += 1
                else:
                    c["neither"] += 1
            row[key] = {**{k: c.get(k, 0) for k in ("b_earlier", "same", "b_later", "only_a", "only_b", "neither")},
                        "mean_diff_minutes": sum(diffs) / len(diffs) if diffs else None, "n": len(res_a)}
        out[hk] = {"label": h["label"], **row}
    return out


def run_experiment(raw, key, runs=None, seed=None, max_sessions=None, workers=1, profiles=None, user_overrides=None):
    exps = raw.get("experiments", {})
    if key not in exps:
        raise ValueError(f"알 수 없는 실험 프리셋: {key} (가능: {', '.join(exps)})")
    for name, val in (("runs", runs), ("max_sessions", max_sessions), ("workers", workers)):
        if val is not None and (isinstance(val, bool) or not isinstance(val, int) or val < 1):
            raise ValueError(f"{name}는 1 이상의 정수여야 합니다 (현재 {val!r})")
    exp = exps[key]
    match = check_match(raw, exp, user_overrides) if exp.get("match_first_reward") else None
    out = {"experiment": key, "label": exp["label"], "focus": exp["focus"], "description": exp.get("description", ""),
           "match_first_reward": match, "variants": [], "pairs": []}
    raw_results = {}
    for var in exp["variants"]:
        cfg = variant_config(raw, var, user_overrides)
        b = cfg["batch"]
        r = runs or b["runs"]
        s = b["seed"] if seed is None else seed
        ms = max_sessions or b["max_sessions"]
        profs = profiles or var.get("profiles") or exp.get("profiles") or list(cfg["profiles"])
        unknown = [p for p in profs if p not in cfg["profiles"]]
        if unknown:
            raise ValueError(f"알 수 없는 프로필: {unknown}")
        entry = {"key": var["key"], "label": var["label"], "scenario": var["scenario"],
                 "runs": r, "seed": s, "max_sessions": ms, "effective_config": cfg, "profiles": []}
        for p in profs:
            res = run_profile(cfg, p, r, s, ms, workers)
            entry["profiles"].append(aggregate(cfg, p, res, ms))
            if exp.get("pairs"):
                raw_results[(var["key"], p)] = (cfg, res)
        out["variants"].append(entry)
    for a, b in exp.get("pairs", []):
        va = next(v for v in out["variants"] if v["key"] == a)
        for prof in va["profiles"]:
            p = prof["profile"]
            if (b, p) not in raw_results:
                continue
            cfg_a, res_a = raw_results[(a, p)]
            _, res_b = raw_results[(b, p)]
            out["pairs"].append({"a": a, "b": b, "profile": p, "label": prof["label"],
                                 "comparison": paired(cfg_a, res_a, res_b, prof["horizons"])})
    return out


__all__ = ["run_experiment", "reward_totals", "check_match", "paired", "variant_config", "HORIZON_KEYS"]
