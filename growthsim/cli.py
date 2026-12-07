"""명령행 진입점: python -m growthsim <command>"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import ConfigError, deep_merge, load_raw, resolve, set_path
from .engine import Simulation
from .report import format_acquisition, format_batch, format_single
from .stats import run_batch
from .theory import run_acquisition


def _overrides(args):
    ov: dict = {}
    if getattr(args, "force_rate", None) is not None:
        ov = deep_merge(ov, {"combat": {"forced_rate": args.force_rate}})
    return ov


def _apply_sets(raw, sets):
    for s in sets or []:
        path, _, value = s.partition("=")
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = value
        set_path(raw, path, parsed)
    return raw


def _write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def cmd_run(args):
    raw = _apply_sets(load_raw(args.config), args.set)
    cfg = resolve(raw, args.scenario, _overrides(args))
    max_sessions = args.max_sessions or cfg["batch"]["max_sessions"]
    seed = cfg["batch"]["seed"] if args.seed is None else args.seed
    sim = Simulation(cfg, args.profile, seed=seed, run_index=args.run_index)
    summary = sim.run(max_sessions)
    print(format_single(sim, summary))
    if args.json:
        _write_json(args.json, {"scenario": cfg["scenario"], "profile": args.profile, "seed": seed,
                                "run_index": args.run_index, "summary": summary, "events": sim.events})
        print(f"\nJSON 저장: {args.json}")


def cmd_batch(args):
    raw = _apply_sets(load_raw(args.config), args.set)
    scenarios = args.scenarios or [raw["default_scenario"]]
    if scenarios == ["all"]:
        scenarios = list(raw["scenarios"])
    report = run_batch(raw, scenarios, args.profiles, args.runs, args.seed, args.max_sessions, args.workers)
    labels = {k: c["label"] for k, c in raw["contents"].items()}
    print(format_batch(report, labels))
    if args.json:
        _write_json(args.json, report)
        print(f"\nJSON 저장: {args.json}")


def cmd_acquisition(args):
    raw = _apply_sets(load_raw(args.config), args.set)
    seed = raw["batch"]["seed"] if args.seed is None else args.seed
    res = run_acquisition(raw, args.trials, seed)
    print(format_acquisition(res))
    if args.json:
        _write_json(args.json, res)
        print(f"\nJSON 저장: {args.json}")


def cmd_scenarios(args):
    raw = load_raw(args.config)
    print(f"기본 시나리오: {raw['default_scenario']}")
    for k, s in raw["scenarios"].items():
        print(f"  {k:<24}{s['label']} — {s.get('description', '')}")
    print("프로필:")
    for k, p in raw["profiles"].items():
        print(f"  {k:<24}{p['label']} (숙련 {p['skill']}, 회차 {p['session_minutes']}분)")


def cmd_validate(args):
    raw = _apply_sets(load_raw(args.config), args.set)
    for k in raw["scenarios"]:
        resolve(raw, k)
        print(f"OK {k}")


def build_parser():
    p = argparse.ArgumentParser(prog="growthsim", description="성장·보상 밸런스 시뮬레이터 (가상 수치)")
    p.add_argument("--config", help="설정 JSON 경로 (기본: config/default.json)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--set", action="append", metavar="PATH=JSON",
                        help="기본 설정 값 덮어쓰기, 예: --set batch.max_sessions=5")
        sp.add_argument("--seed", type=int)
        sp.add_argument("--json", metavar="FILE", help="결과를 JSON으로 저장")

    r = sub.add_parser("run", help="한 명의 진행 로그")
    common(r)
    r.add_argument("--scenario")
    r.add_argument("--profile", default="novice_25")
    r.add_argument("--run-index", type=int, default=0)
    r.add_argument("--max-sessions", type=int)
    r.add_argument("--force-rate", type=float, help="모든 전투의 성공률을 고정 (1=확정 성공, 0=확정 실패)")
    r.set_defaults(func=cmd_run)

    b = sub.add_parser("batch", help="여러 시나리오·프로필 배치 실행")
    common(b)
    b.add_argument("--scenarios", nargs="+", help="시나리오 키 목록 또는 all")
    b.add_argument("--profiles", nargs="+")
    b.add_argument("--runs", type=int)
    b.add_argument("--max-sessions", type=int)
    b.add_argument("--workers", type=int, default=1, help="프로세스 수 (결과는 워커 수와 무관하게 동일)")
    b.set_defaults(func=cmd_batch)

    a = sub.add_parser("acquisition", help="무기 획득 방식 이론값·표본값 비교")
    common(a)
    a.add_argument("--trials", type=int, default=100_000)
    a.set_defaults(func=cmd_acquisition)

    s = sub.add_parser("scenarios", help="시나리오·프로필 목록")
    s.set_defaults(func=cmd_scenarios)

    v = sub.add_parser("validate", help="모든 시나리오 설정 검증")
    v.add_argument("--set", action="append", metavar="PATH=JSON")
    v.set_defaults(func=cmd_validate)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    return 0
