"""획득 단위 실험: 드롭 출처 콘텐츠의 성공만 반복할 때 무기 획득까지의 성공 횟수.

이론값은 설정에서 정확한 분포로 계산하고, 표본값은 엔진의 획득 실험 전용 경로(simulate_isolated_success)로 뽑는다.
"""
from __future__ import annotations

import math

from .config import resolve
from .engine import Simulation
from .stats import percentile


def acquisition_params(cfg):
    """(드롭 확률, 제작 확정 성공 횟수 또는 None, 설명).

    제작 확정 횟수는 반복 성공 보상만으로 모든 제작 재화를 모으는 데 필요한 성공 횟수의 최댓값이다.
    반복 보상으로 얻을 수 없는 필수 재화가 있으면 제작 확정을 계산하지 않는다(None)."""
    if cfg["weapon"]["mode"] != "direct":
        raise ValueError("획득 단위 실험은 weapon.mode=direct 시나리오에서만 계산합니다")
    d = cfg["weapon"]["direct"]
    acq = d["acquisition"]
    p = d["drop_chance"] if acq in ("drop", "hybrid") else 0.0
    if acq not in ("craft", "hybrid"):
        return p, None, "제작 경로 없음"
    per = cfg["contents"][d["drop_source"]]["success_reward"]
    cap, missing = 0, []
    for cur, need in d["craft_cost"].items():
        if need <= 0:
            continue
        gain = per.get(cur, 0)
        if gain <= 0:
            missing.append(cur)
        else:
            cap = max(cap, math.ceil(need / gain))
    if missing:
        return p, None, f"반복 보상으로 얻을 수 없는 제작 재화: {', '.join(missing)}"
    return p, max(cap, 1), f"{max(cap, 1)}번째 성공에서 제작 확정"


def _quantile(p, cap, level):
    """P(N <= k) >= level 인 최소 k. 기하분포 부분은 닫힌 식으로 계산한다."""
    if p >= 1:
        return 1
    if p <= 0:
        return cap  # cap이 None이면 획득 불가
    q = 1 - p
    k = max(1, math.ceil(math.log1p(-level) / math.log1p(-p)))
    # 부동소수 경계 보정
    while k > 1 and 1 - q ** (k - 1) >= level - 1e-15:
        k -= 1
    while 1 - q ** k < level - 1e-15:
        k += 1
    return min(k, cap) if cap is not None else k


def theoretical(p, cap, tail_after):
    """P(N=k): k<cap이면 (1-p)^(k-1)p, k=cap이면 (1-p)^(cap-1). cap이 없으면 기하분포."""
    if cap is None and p <= 0:
        return {"obtainable": False, "mean": None, "p50": None, "p90": None, "tail": 1.0}
    q = 1 - p
    if cap is None:
        mean = 1 / p
    elif p <= 0:
        mean = float(cap)
    else:
        mean = (1 - q ** cap) / p
    tail = 0.0 if (cap is not None and tail_after >= cap) else q ** tail_after
    return {"obtainable": True, "mean": mean, "p50": _quantile(p, cap, 0.5), "p90": _quantile(p, cap, 0.9),
            "tail": tail}


def sampled(cfg, trials, seed, max_successes):
    """엔진으로 드롭 출처 콘텐츠의 성공을 반복해 무기 획득까지의 성공 횟수를 뽑는다.
    max_successes까지 얻지 못한 시행은 None(미획득)으로 남긴다."""
    src = cfg["weapon"]["direct"]["drop_source"]
    profile = next(iter(cfg["profiles"]))
    counts = []
    for i in range(trials):
        sim = Simulation(cfg, profile, seed=seed, run_index=i, record_events=False)
        # 최초 보상을 빼고 반복 성공 보상만 비교하도록 출처까지의 최초 클리어 플래그를 미리 세운다.
        sim.account.first_clears.update(sim.chain[: sim.chain.index(src) + 1])
        n = 0
        while not sim.char.weapon and n < max_successes:
            sim.simulate_isolated_success(src)
            n += 1
        counts.append(n if sim.char.weapon else None)
    return counts


def summarize_sample(counts, tail_after, max_successes):
    n = len(counts)
    got = sorted(c for c in counts if c is not None)
    missing = n - len(got)
    # 분위수는 미획득을 무한대로 둔 전체 기준. 미획득 구간에 걸리면 None(= 상한 초과)으로 표시한다.
    full = got + [math.inf] * missing

    def q(level):
        v = percentile(full, level)
        return None if v is None or v == math.inf else v

    return {"trials": n, "obtained": len(got), "not_obtained": missing, "max_successes": max_successes,
            "mean": (sum(got) / len(got)) if got else None, "mean_is_conditional": missing > 0,
            "p50": q(0.5), "p90": q(0.9),
            "tail": sum(1 for c in counts if c is None or c > tail_after) / n if n else None}


def run_acquisition(raw, trials, seed, overrides=None, max_successes=None):
    exp = raw["acquisition_experiment"]
    tail_after = exp.get("tail_after_successes", 5)
    max_successes = max_successes or exp.get("max_successes", 100_000)
    rows = []
    for key, pol in exp["policies"].items():
        cfg = resolve(raw, pol["scenario"], overrides)
        p, cap, note = acquisition_params(cfg)
        th = theoretical(p, cap, tail_after)
        sm = summarize_sample(sampled(cfg, trials, seed, max_successes), tail_after, max_successes)
        rows.append({"policy": key, "label": pol["label"], "scenario": pol["scenario"],
                     "acquisition": cfg["weapon"]["direct"]["acquisition"], "drop_chance": p,
                     "craft_cap": cap, "note": note, "theory": th, "sample": sm,
                     "reference": exp.get("reference", {}).get(key)})
    return {"tail_after": tail_after, "max_successes": max_successes, "trials": trials, "rows": rows, "seed": seed}
