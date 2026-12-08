"""명령행 진입점: python -m growthsim <command>

설정 적용 순서: 기본 설정 → 시나리오 overrides → --set 사용자 덮어쓰기.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import (FARMING_POLICIES, ConfigError, apply_raw_overrides, deep_merge, load_raw, resolve,
                     split_overrides)
from .engine import Simulation
from .experiments import run_experiment
from .meta import build_metadata
from .report import format_acquisition, format_batch, format_experiment, format_single
from .stats import run_batch
from .theory import run_acquisition


def positive_int(text):
    try:
        v = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"정수가 아닙니다: {text!r}") from None
    if v < 1:
        raise argparse.ArgumentTypeError(f"1 이상이어야 합니다: {v}")
    return v


def probability(text):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"수가 아닙니다: {text!r}") from None
    if not 0 <= v <= 1:
        raise argparse.ArgumentTypeError(f"0~1 사이여야 합니다: {v}")
    return v


def _load(args):
    """(원본 설정, 사용자 overrides). 원본 수준 키(scenarios 등)는 여기서 반영한다."""
    raw = load_raw(args.config)
    raw_ov, user_ov = split_overrides(getattr(args, "set", None))
    raw = apply_raw_overrides(raw, raw_ov)
    if getattr(args, "force_rate", None) is not None:
        user_ov = deep_merge(user_ov, {"combat": {"forced_rate": args.force_rate}})
    if getattr(args, "farming_policy", None):
        user_ov = deep_merge(user_ov, {"policy": {"farming": args.farming_policy}})
    return raw, user_ov


def _write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)


def _print_config(cfg):
    print(json.dumps(cfg, ensure_ascii=False, indent=2))


def cmd_run(args, argv):
    raw, ov = _load(args)
    cfg = resolve(raw, args.scenario, ov)
    if args.show_config:
        _print_config(cfg)
    max_sessions = args.max_sessions or cfg["batch"]["max_sessions"]
    seed = cfg["batch"]["seed"] if args.seed is None else args.seed
    sim = Simulation(cfg, args.profile, seed=seed, run_index=args.run_index)
    summary = sim.run(max_sessions)
    print(format_single(sim, summary))
    if args.json:
        meta = build_metadata("run", argv, raw, args.set, args.config, seed)
        _write_json(args.json, {"metadata": meta, "effective_config": cfg, "profile": args.profile,
                                "run_index": args.run_index, "max_sessions": max_sessions,
                                "summary": summary, "events": sim.events})
        print(f"\nJSON 저장: {args.json}")


def cmd_batch(args, argv):
    raw, ov = _load(args)
    scenarios = args.scenarios or [raw["default_scenario"]]
    if scenarios == ["all"]:
        scenarios = list(raw["scenarios"])
    report = run_batch(raw, scenarios, args.profiles, args.runs, args.seed, args.max_sessions, args.workers, ov)
    if args.show_config:
        for sc in report["scenarios"]:
            print(f"--- 유효 설정: {sc['scenario']} ---")
            _print_config(sc["effective_config"])
    labels = {k: c["label"] for k, c in raw["contents"].items()}
    print(format_batch(report, labels))
    if args.json:
        seed = report["scenarios"][0]["seed"] if report["scenarios"] else None
        report = {"metadata": build_metadata("batch", argv, raw, args.set, args.config, seed), **report}
        _write_json(args.json, report)
        print(f"\nJSON 저장: {args.json}")


def cmd_acquisition(args, argv):
    raw, ov = _load(args)
    seed = raw["batch"]["seed"] if args.seed is None else args.seed
    res = run_acquisition(raw, args.trials, seed, ov, args.max_successes)
    print(format_acquisition(res))
    if args.json:
        res = {"metadata": build_metadata("acquisition", argv, raw, args.set, args.config, seed), **res}
        _write_json(args.json, res)
        print(f"\nJSON 저장: {args.json}")


def cmd_experiment(args, argv):
    raw, ov = _load(args)
    if args.list or not args.preset:
        for k, e in raw.get("experiments", {}).items():
            print(f"{k}: {e['label']} — {e.get('description', '')}")
            for v in e["variants"]:
                print(f"    {v['key']:<14}{v['label']} (시나리오 {v['scenario']})")
        return
    res = run_experiment(raw, args.preset, args.runs, args.seed, args.max_sessions, args.workers, args.profiles, ov)
    print(format_experiment(res))
    if args.json:
        seed = res["variants"][0]["seed"]
        res = {"metadata": build_metadata("experiment", argv, raw, args.set, args.config, seed), **res}
        _write_json(args.json, res)
        print(f"\nJSON 저장: {args.json}")


def cmd_config(args, argv):
    raw, ov = _load(args)
    _print_config(resolve(raw, args.scenario, ov))


def cmd_scenarios(args, argv):
    raw = load_raw(args.config)
    print(f"기본 시나리오: {raw['default_scenario']}")
    for k, s in raw["scenarios"].items():
        print(f"  {k:<24}{s.get('label', k)} — {s.get('description', '')}")
    print("프로필:")
    for k, p in raw["profiles"].items():
        print(f"  {k:<24}{p['label']} (숙련 {p['skill']}, 회차 {p['session_minutes']}분)")


def cmd_validate(args, argv):
    raw, ov = _load(args)
    for k in raw["scenarios"]:
        resolve(raw, k, ov)
        print(f"OK {k}")


def build_parser():
    p = argparse.ArgumentParser(prog="growthsim", description="성장·보상 밸런스 시뮬레이터 (가상 수치)")
    p.add_argument("--config", help="설정 JSON 경로 (기본: config/default.json)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def sets(sp):
        sp.add_argument("--set", action="append", metavar="PATH=JSON",
                        help="시나리오 적용 뒤 값 덮어쓰기, 예: --set contents.zone_boss.cooldown_after_success=1")

    def common(sp):
        sets(sp)
        sp.add_argument("--seed", type=int)
        sp.add_argument("--json", metavar="FILE", help="결과를 JSON으로 저장 (재현 메타데이터 포함)")

    r = sub.add_parser("run", help="한 명의 진행 로그")
    common(r)
    r.add_argument("--scenario")
    r.add_argument("--profile", default="novice_25")
    r.add_argument("--run-index", type=int, default=0)
    r.add_argument("--max-sessions", type=positive_int)
    r.add_argument("--force-rate", type=probability, help="모든 전투의 성공률을 고정 (1=확정 성공, 0=확정 실패)")
    r.add_argument("--show-config", action="store_true", help="실제로 적용된 설정을 먼저 출력")
    r.add_argument("--farming-policy", choices=FARMING_POLICIES, help="파밍 선택 정책 (기본 rule)")
    r.set_defaults(func=cmd_run)

    b = sub.add_parser("batch", help="여러 시나리오·프로필 배치 실행")
    common(b)
    b.add_argument("--scenarios", nargs="+", help="시나리오 키 목록 또는 all")
    b.add_argument("--profiles", nargs="+")
    b.add_argument("--runs", type=positive_int)
    b.add_argument("--max-sessions", type=positive_int)
    b.add_argument("--workers", type=positive_int, default=1, help="프로세스 수 (결과는 워커 수와 무관하게 동일)")
    b.add_argument("--show-config", action="store_true", help="시나리오별 유효 설정을 먼저 출력")
    b.add_argument("--farming-policy", choices=FARMING_POLICIES, help="파밍 선택 정책 (기본 rule)")
    b.set_defaults(func=cmd_batch)

    e = sub.add_parser("experiment", help="비교 프리셋 실행 (B 재료 병목, C 장비·숙련, D 최초 보상, P 정책 쌍)")
    common(e)
    e.add_argument("preset", nargs="?", help="프리셋 키 (B, C, D, P)")
    e.add_argument("--list", action="store_true", help="프리셋 목록")
    e.add_argument("--profiles", nargs="+")
    e.add_argument("--runs", type=positive_int)
    e.add_argument("--max-sessions", type=positive_int)
    e.add_argument("--workers", type=positive_int, default=1)
    e.add_argument("--farming-policy", choices=FARMING_POLICIES, help="모든 변형의 파밍 정책을 덮어쓰기")
    e.set_defaults(func=cmd_experiment)

    a = sub.add_parser("acquisition", help="무기 획득 방식 이론값·표본값 비교")
    common(a)
    a.add_argument("--trials", type=positive_int, default=100_000)
    a.add_argument("--max-successes", type=positive_int, help="표본 1회의 최대 성공 횟수 (넘으면 미획득으로 집계)")
    a.set_defaults(func=cmd_acquisition)

    c = sub.add_parser("config", help="유효 설정(기본 → 시나리오 → --set) 출력")
    sets(c)
    c.add_argument("--scenario")
    c.set_defaults(func=cmd_config)

    s = sub.add_parser("scenarios", help="시나리오·프로필 목록")
    s.set_defaults(func=cmd_scenarios)

    v = sub.add_parser("validate", help="모든 시나리오 설정 검증 (--set 포함)")
    sets(v)
    v.set_defaults(func=cmd_validate)
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    args = build_parser().parse_args(argv)
    try:
        args.func(args, argv)
    except (ConfigError, ValueError, KeyError) as e:
        msg = e.args[0] if isinstance(e, KeyError) and e.args else e
        print(f"오류: {msg}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # 출력이 `| head` 등으로 잘린 경우
        sys.stderr.close()
        return 0
    return 0
