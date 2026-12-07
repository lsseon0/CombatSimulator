"""배치 실행과 집계."""
from __future__ import annotations

import math
from concurrent.futures import ProcessPoolExecutor

from .config import resolve
from .engine import Simulation

MILESTONES = [
    ("blueprint", "설계도 획득"),
    ("weapon", "무기 제작·획득"),
    ("mastery_1", "숙련 1단계"),
    ("final_clear", "최종 보스 첫 성공"),
]
EXTRA_MILESTONES = [
    ("first_upgrade", "첫 업그레이드"),
    ("zone_boss_unlock", "구간 보스 해금"),
    ("zone_boss_first_clear", "구간 보스 첫 성공"),
    ("final_boss_unlock", "최종 보스 해금"),
    ("stat_gear", "스탯 장비"),
]


def percentile(sorted_values, q):
    """최근접 순위(nearest-rank) 분위수. 정수 횟수 분포와 그대로 비교할 수 있다."""
    if not sorted_values:
        return None
    k = max(1, math.ceil(q * len(sorted_values)))
    return sorted_values[k - 1]


def applicable_milestones(cfg):
    keys = {"weapon", "final_clear", "first_upgrade", "zone_boss_unlock", "zone_boss_first_clear",
            "final_boss_unlock", "stat_gear"}
    if cfg["weapon"]["mode"] == "blueprint":
        keys |= {"blueprint", "mastery_1"}
    return keys


def _run_chunk(args):
    cfg, profile, seed, start, stop, max_sessions = args
    return [Simulation(cfg, profile, seed=seed, run_index=i, record_events=False).run(max_sessions)
            for i in range(start, stop)]


def run_profile(cfg, profile, runs, seed, max_sessions, workers=1):
    if workers <= 1:
        return _run_chunk((cfg, profile, seed, 0, runs, max_sessions))
    step = math.ceil(runs / workers)
    chunks = [(cfg, profile, seed, s, min(runs, s + step), max_sessions) for s in range(0, runs, step)]
    out = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for part in ex.map(_run_chunk, chunks):
            out.extend(part)
    return out


def _dist(values):
    v = sorted(values)
    if not v:
        return {"n": 0, "mean": None, "p50": None, "p90": None}
    return {"n": len(v), "mean": sum(v) / len(v), "p50": percentile(v, 0.5), "p90": percentile(v, 0.9)}


def aggregate(cfg, profile, results, max_sessions_limit):
    n = len(results)
    applicable = applicable_milestones(cfg)
    contents = list(cfg["contents"])
    ms_out = {}
    for key, label in MILESTONES + EXTRA_MILESTONES:
        if key not in applicable:
            ms_out[key] = {"label": label, "applicable": False}
            continue
        reached = [r["milestones"][key] for r in results if key in r["milestones"]]
        # 미도달자 중 목표(최종 보스)를 먼저 달성해 실험이 끝난 경우와 관측 기간이 끝난 경우를 나눈다.
        ended_by_goal = sum(1 for r in results if key not in r["milestones"] and r["finished"])
        ms_out[key] = {
            "label": label, "applicable": True, "population": n,
            "reached": len(reached), "not_reached": n - len(reached),
            "not_reached_goal_first": ended_by_goal,
            "not_reached_timeout": n - len(reached) - ended_by_goal,
            "rate": len(reached) / n if n else 0,
            "minutes": _dist([m["minutes"] for m in reached]),
            "sessions": _dist([m["session"] for m in reached]),
            "attempts": _dist([m["attempt"] for m in reached]),
        }
    max_sessions = max((r["sessions"] for r in results), default=0)
    curves = {}
    for key in ("weapon", "mastery_1", "final_clear"):
        if key not in applicable:
            continue
        ms = [r["milestones"].get(key) for r in results]
        curves[key] = {
            "by_session": [sum(1 for m in ms if m and m["session"] <= s) / n for s in range(1, max_sessions + 1)],
            "by_minutes": {str(t): sum(1 for m in ms if m and m["minutes"] <= t) / n
                           for t in cfg["batch"]["minute_checkpoints"]},
        }
    total_minutes = sum(r["play_minutes"] for r in results) or 1
    out = {
        "profile": profile, "label": cfg["profiles"][profile]["label"], "runs": n,
        "milestones": ms_out, "curves": curves,
        "play_minutes": _dist([r["play_minutes"] for r in results]),
        "sessions": _dist([r["sessions"] for r in results]),
        "fail_minutes": _dist([r["fail_minutes"] for r in results]),
        "attempts_mean": {c: sum(r["attempts"].get(c, 0) for r in results) / n for c in contents},
        "fails_mean": {c: sum(r["fails"].get(c, 0) for r in results) / n for c in contents},
        "fail_minutes_mean": {c: sum(r["fail_minutes_by_content"].get(c, 0) for r in results) / n for c in contents},
        "time_share": {c: sum(r["minutes_by_content"].get(c, 0) for r in results) / total_minutes for c in contents},
        "max_no_progress_streak": _dist([r["max_no_progress_streak"] for r in results]),
        "ledger_mean": {cur: {k: sum(r["ledger"][cur][k] for r in results) / n for k in ("gained", "spent", "balance")}
                        for cur in cfg["currencies"]},
        "ledger_errors": sum(1 for r in results if not r["ledger_ok"]),
        # 회차별 예산 위반: 한 회차에 쓴 시간이 프로필 회차 예산을 넘은 경우의 수(정상 0)
        "budget_violations": sum(r["session_budget_violations"] for r in results),
        "sessions_checked": sum(len(r["session_used"]) for r in results),
        "session_overruns": sum(1 for r in results if r["sessions"] > max_sessions_limit),
        "choice_shortfall_redirects": sum(r["choice_reasons"].get("shortfall_redirect", 0) for r in results) / n,
    }
    return out


def run_batch(raw, scenarios, profiles=None, runs=None, seed=None, max_sessions=None, workers=1, overrides=None):
    for name, val in (("runs", runs), ("max_sessions", max_sessions), ("workers", workers)):
        if val is not None and (isinstance(val, bool) or not isinstance(val, int) or val < 1):
            raise ValueError(f"{name}는 1 이상의 정수여야 합니다 (현재 {val!r})")
    report = {"notice": raw["meta"]["data_notice"], "scenarios": []}
    for sc in scenarios:
        cfg = resolve(raw, sc, overrides)
        b = cfg["batch"]
        r = runs or b["runs"]
        s = b["seed"] if seed is None else seed
        ms = max_sessions or b["max_sessions"]
        profs = profiles or list(cfg["profiles"])
        unknown = [p for p in profs if p not in cfg["profiles"]]
        if unknown:
            raise ValueError(f"알 수 없는 프로필: {unknown} (가능: {', '.join(cfg['profiles'])})")
        entry = {"scenario": sc, "label": cfg["scenario"]["label"], "description": cfg["scenario"]["description"],
                 "runs": r, "seed": s, "max_sessions": ms, "effective_config": cfg, "profiles": []}
        for p in profs:
            results = run_profile(cfg, p, r, s, ms, workers)
            agg = aggregate(cfg, p, results, ms)
            entry["profiles"].append(agg)
        report["scenarios"].append(entry)
    return report
