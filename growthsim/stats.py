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
# 콘텐츠 ID가 아니라 역할(intro/farm/goal)로 기록한다. 라벨은 설정의 콘텐츠 라벨로 채운다.
EXTRA_MILESTONES = [
    ("first_upgrade", "첫 업그레이드"),
    ("intro_first_clear", "{intro} 첫 성공"),
    ("farm_unlock", "{farm} 해금"),
    ("farm_first_clear", "{farm} 첫 성공"),
    ("goal_unlock", "{goal} 해금"),
    ("stat_gear", "스탯 장비"),
]
HORIZON_KEYS = ("weapon", "mastery_1", "farm_first_clear", "final_clear")
INTERVALS = [("farm_unlock", "farm_first_clear", "{farm} 해금→첫 성공"),
             ("goal_unlock", "final_clear", "{goal} 해금→첫 성공")]


def role_labels(cfg):
    from .config import content_chain, goal_content
    chain = content_chain(cfg)
    lab = {k: c["label"] for k, c in cfg["contents"].items()}
    return {"intro": lab[chain[0]], "farm": lab[chain[1]], "goal": lab[goal_content(cfg)]}


def percentile(sorted_values, q):
    """최근접 순위(nearest-rank) 분위수. 정수 횟수 분포와 그대로 비교할 수 있다."""
    if not sorted_values:
        return None
    k = max(1, math.ceil(q * len(sorted_values)))
    return sorted_values[k - 1]


def applicable_milestones(cfg):
    keys = {"weapon", "final_clear", "first_upgrade", "intro_first_clear", "farm_unlock", "farm_first_clear",
            "goal_unlock", "stat_gear"}
    if cfg["weapon"]["mode"] == "blueprint":
        keys |= {"blueprint", "mastery_1"}
    if cfg["growth"]["frozen"]:  # 성장 고정 실험에서는 성장 마일스톤이 생기지 않는다.
        keys -= {"weapon", "mastery_1", "stat_gear", "first_upgrade"}
    return keys


def _within(m, horizon):
    if m is None:
        return False
    if horizon is None:
        return True
    kind, limit = horizon
    return (m["session"] if kind == "sessions" else m["minutes"]) <= limit


def milestone_stats(results, key, horizon=None):
    """관측 구간(전체 / N회차까지 / 누적 T분까지) 안에서의 도달 집계.
    미도달자는 ① 구간 안에서 최종 보스를 먼저 깨 실행이 끝난 경우(선클리어)와 ② 구간 끝까지 진행 중이었거나
    관측 기간이 끝난 경우(기간 만료)로 나눈다."""
    n = len(results)
    reached = [r["milestones"][key] for r in results if _within(r["milestones"].get(key), horizon)]
    goal_first = sum(1 for r in results if not _within(r["milestones"].get(key), horizon)
                     and _within(r["milestones"].get("final_clear"), horizon))
    out = {"population": n, "reached": len(reached), "not_reached": n - len(reached),
           "not_reached_goal_first": goal_first, "not_reached_timeout": n - len(reached) - goal_first,
           "rate": len(reached) / n if n else 0,
           "minutes": _dist([m["minutes"] for m in reached]),
           "sessions": _dist([m["session"] for m in reached]),
           "attempts": _dist([m["attempt"] for m in reached])}
    if horizon and horizon[0] == "minutes":
        # 누적 T분까지 관측 가능한 표본: T분 이상 플레이했거나 그 전에 최종 보스로 끝난 경우
        out["observable"] = sum(1 for r in results if r["play_minutes"] >= horizon[1] or r["finished"])
    return out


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
    labels = role_labels(cfg)
    ms_out = {}
    for key, label in MILESTONES + EXTRA_MILESTONES:
        label = label.format(**labels)
        if key not in applicable:
            ms_out[key] = {"label": label, "applicable": False}
            continue
        ms_out[key] = {"label": label, "applicable": True, **milestone_stats(results, key)}

    # 누적 도달률 곡선: 일찍 끝난 표본이 있어도 설정한 관측 종료 회차까지 낸다.
    curves = {}
    for key in ("weapon", "mastery_1", "farm_first_clear", "final_clear"):
        if key not in applicable:
            continue
        per = [milestone_stats(results, key, ("sessions", s_)) for s_ in range(1, max_sessions_limit + 1)]
        curves[key] = {
            "sessions": list(range(1, max_sessions_limit + 1)),
            "by_session": [x["rate"] for x in per],
            "by_session_goal_first": [x["not_reached_goal_first"] / n for x in per],
            "by_session_open": [x["not_reached_timeout"] / n for x in per],
            "by_minutes": {str(t): milestone_stats(results, key, ("minutes", t))["rate"]
                           for t in cfg["batch"]["minute_checkpoints"]},
        }

    horizons = {"full": {"kind": "sessions", "limit": max_sessions_limit,
                         "label": f"{max_sessions_limit}회차(관측 종료)", "milestones": {}}}
    for t in cfg["batch"]["horizons"]["sessions"]:
        if t < max_sessions_limit:
            horizons[f"s{t}"] = {"kind": "sessions", "limit": t, "label": f"{t}회차", "milestones": {}}
    for t in cfg["batch"]["horizons"]["minutes"]:
        horizons[f"m{t}"] = {"kind": "minutes", "limit": t, "label": f"누적 {t}분", "milestones": {}}
    for hk, h in horizons.items():
        hz = None if hk == "full" else (h["kind"], h["limit"])
        for key in HORIZON_KEYS:
            if key in applicable:
                h["milestones"][key] = milestone_stats(results, key, hz)

    intervals = {}
    for start, end, label in INTERVALS:
        both = [r["milestones"][end]["minutes"] - r["milestones"][start]["minutes"] for r in results
                if start in r["milestones"] and end in r["milestones"]]
        both_att = [r["milestones"][end]["attempt"] - r["milestones"][start]["attempt"] for r in results
                    if start in r["milestones"] and end in r["milestones"]]
        intervals[f"{start}->{end}"] = {"label": label.format(**labels), "minutes": _dist(both),
                                        "attempts": _dist(both_att)}

    first_attempt = {}
    for role in ("intro", "farm", "goal"):
        fa = [r["first_attempt"][role] for r in results if role in r["first_attempt"]]
        first_attempt[role] = {"label": labels[role], "n": len(fa),
                               "model_rate_mean": sum(x["rate"] for x in fa) / len(fa) if fa else None,
                               "success_rate": sum(1 for x in fa if x["success"]) / len(fa) if fa else None}

    total_attempts = sum(sum(r["attempts"].values()) for r in results) or 1
    target = "mastery_1" if cfg["weapon"]["mode"] == "blueprint" else "weapon"
    not_target = [r for r in results if target not in r["milestones"]]
    bottleneck: dict = {}
    for r in results:
        if r["goal_bottleneck"]:
            bottleneck[r["goal_bottleneck"]] = bottleneck.get(r["goal_bottleneck"], 0) + 1
    shortage = {
        "target": target,
        "attempt_share": {cur: sum(r["shortfall_attempts"].get(cur, 0) for r in results) / total_attempts
                          for cur in cfg["currencies"]},
        "bottleneck_at_target": bottleneck,
        "end_shortfall_mean_not_reached": {cur: (sum(r["end_shortfall"].get(cur, 0) for r in not_target)
                                                 / len(not_target)) if not_target else 0
                                           for cur in cfg["currencies"]},
        "not_reached": len(not_target),
    }
    reasons: dict = {}
    for r in results:
        for k, v in r["choice_reasons"].items():
            reasons[k] = reasons.get(k, 0) + v

    total_minutes = sum(r["play_minutes"] for r in results) or 1
    out = {
        "profile": profile, "label": cfg["profiles"][profile]["label"], "runs": n,
        "observation": {"max_sessions": max_sessions_limit,
                        "session_minutes": cfg["profiles"][profile]["session_minutes"]},
        "farming_policy": cfg["policy"]["farming"],
        "milestones": ms_out, "curves": curves, "horizons": horizons, "intervals": intervals,
        "first_attempt": first_attempt, "shortage": shortage,
        "choice_reasons_mean": {k: v / n for k, v in sorted(reasons.items())},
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
