"""획득 단위 실험: 구간 보스 성공만 반복할 때 무기 획득까지의 성공 횟수.

이론값은 정확한 분포로 계산하고, 표본값은 시뮬레이터 엔진의 보상 판정으로 따로 뽑는다.
"""
from __future__ import annotations

import math

from .config import resolve
from .engine import Simulation
from .stats import percentile


def acquisition_params(cfg):
    d = cfg["weapon"]["direct"]
    src = d["drop_source"]
    per_success = cfg["contents"][src]["success_reward"].get("boss", 0)
    cost = d["craft_cost"].get("boss")
    p = d["drop_chance"]
    cap = math.ceil(cost / per_success) if cost and per_success else None
    return p, cap


def theoretical(p, cap, tail_after, max_k=10_000):
    """P(N=k): k<cap이면 (1-p)^(k-1)p, k=cap이면 (1-p)^(cap-1). cap이 없으면 기하분포."""
    if cap is None and p <= 0:
        raise ValueError("드롭 확률과 제작 경로가 모두 없으면 획득할 수 없습니다")
    q = 1 - p
    mean = (1 - q ** cap) / p if (cap and p > 0) else (cap if cap else 1 / p)

    def cdf(k):
        if cap is not None and k >= cap:
            return 1.0
        return 1 - q ** k

    def quant(level):
        k = 1
        while cdf(k) < level - 1e-12 and k < max_k:
            k += 1
        return k

    return {"mean": mean, "p50": quant(0.5), "p90": quant(0.9), "tail": 1 - cdf(tail_after)}


def sampled(raw, scenario, trials, seed):
    """엔진으로 구간 보스를 강제 성공시켜 무기 획득까지의 성공 횟수를 표본 추출한다."""
    cfg = resolve(raw, scenario, overrides={"combat": {"forced_rate": 1.0}})
    src = cfg["weapon"]["direct"]["drop_source"]
    profile = next(iter(cfg["profiles"]))
    counts = []
    for i in range(trials):
        sim = Simulation(cfg, profile, seed=seed, run_index=i, record_events=False)
        # 구간 보스 입장 조건을 위해 선행 콘텐츠의 최초 클리어 플래그만 세운다(보상 계산 대상 아님).
        sim.account.first_clears.update(k for k in sim.chain if k != src and sim.chain.index(k) < sim.chain.index(src))
        sim.account.first_clears.add(src)  # 최초 보상 제외: 반복 성공 보상만으로 비교한다.
        n = 0
        while not sim.char.weapon:
            sim.attempt(src, forced_success=True)
            n += 1
            if n > 10_000:
                raise RuntimeError("획득 실패: 설정을 확인하세요")
        counts.append(n)
    counts.sort()
    return counts


def run_acquisition(raw, trials, seed):
    exp = raw["acquisition_experiment"]
    tail_after = exp["tail_after_successes"]
    rows = []
    for key, pol in exp["policies"].items():
        cfg = resolve(raw, pol["scenario"])
        p, cap = acquisition_params(cfg)
        th = theoretical(p, cap, tail_after)
        counts = sampled(raw, pol["scenario"], trials, seed)
        n = len(counts)
        sm = {"mean": sum(counts) / n, "p50": percentile(counts, 0.5), "p90": percentile(counts, 0.9),
              "tail": sum(1 for c in counts if c > tail_after) / n, "trials": n}
        rows.append({"policy": key, "label": pol["label"], "drop_chance": p, "craft_cap": cap,
                     "theory": th, "sample": sm, "reference": exp.get("reference", {}).get(key)})
    return {"tail_after": tail_after, "rows": rows, "seed": seed}
