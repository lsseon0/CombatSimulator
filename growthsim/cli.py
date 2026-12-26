"""명령행 진입점: python -m growthsim <command>

설정 적용 순서: 기본 설정 → 시나리오 overrides → --set 사용자 덮어쓰기.
"""
from __future__ import annotations

import argparse
import os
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
from .growth import GrowthSim
from .growth_batch import build_growth_metadata, run_linked, run_replay
from .growth_report import format_linked, format_replay, format_run
from .growth_compare import load_spec, run_compare
from .growth_compare_report import format_compare
from .growth_table import policy_rows, to_csv, to_markdown
from .pack import TIMINGS, load_pack, supply_check, variant_settings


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


def _pack(args):
    return load_pack(args.pack, args.overlay, args.set, getattr(args, "allow_unsupplied", None) or ())


def _carry(items):
    out = {}
    for it in items or ():
        k, _, v = it.partition("=")
        try:
            out[k] = int(v)
        except ValueError:
            raise ValueError(f"--carryover는 재화=정수 형식입니다: {it!r}") from None
    return out


def _allowed(pack):
    """의도적 공급 부족·도달 불가 허용 실험이면 결과에 표시."""
    ws = supply_check(pack)[1]
    if ws:
        print("\n[의도적 공급 부족 실험 — 검증 경고를 허용하고 실행함]")
        for w in ws:
            print("  " + w)


def _save_growth(args, argv, command, pack, res, seeds):
    if args.json:
        meta = build_growth_metadata(command, argv, pack, args.pack, args.overlay, args.set, seeds)
        meta["validation_warnings"] = supply_check(pack)[1]
        _write_json(args.json, {"metadata": meta, **res})
        print(f"\nJSON 저장: {args.json}")


def cmd_growth_validate(args, argv):
    pack = _pack(args)
    pm = pack["pack"]
    print(f"OK {pm['id']} {pm['version']} ({pm['schema']}): 콘텐츠 {len(pack['contents'])}, 보상 규칙 "
          f"{len(pack['reward_rules'])}, 수령 {len(pack.get('claims', {}))}, 투자 {len(pack['investments'])}, "
          f"목표 {len(pack['goals'])}")
    for w in supply_check(pack)[1]:
        print("경고(허용됨): " + w)


def cmd_growth_run(args, argv):
    pack = _pack(args)
    s = variant_settings(pack, args.plan, args.priority, args.timing, None if args.claims is None else args.claims == "on",
                         style=args.style, needs_rule=args.needs_rule)
    seed = args.seed if args.seed is not None else ((pack.get("experiments") or {}).get("linked") or {}).get("seeds", [0])[0]
    sim = GrowthSim(pack, args.cohort, s, seed=seed, run_index=args.run_index, record=True).run()
    print(format_run(sim))
    _allowed(pack)
    if args.json:
        res = {"settings": s, "cohort": args.cohort, "run_index": args.run_index, "events": sim.events,
               "goals": {g: sim.goal_result(g) for g in pack["goals"]}}
        _save_growth(args, argv, "growth run", pack, res, [seed])


def cmd_growth_replay(args, argv):
    pack = _pack(args)
    res = run_replay(pack, args.runs, args.seeds, args.cohorts, args.workers)
    print(format_replay(res, pack))
    _allowed(pack)
    _save_growth(args, argv, "growth replay", pack, res, res["seeds"])


def cmd_serve(args, argv):
    from .web.app import serve
    # 포트를 직접 정하지 않은 원클릭 실행(--port 생략 또는 --auto-port)은 기본 포트가 막혀 있으면 다음 빈 포트로 연다
    auto = bool(args.open and (args.auto_port or args.port is None))
    return serve(args.host, args.port or 8765, args.data_dir, args.workers, open_browser=args.open,
                 legacy=getattr(args, "legacy", False), auto_port=auto, fixtures=getattr(args, "fixtures", False))


def cmd_growth_compare(args, argv):
    spec = load_spec(args.spec, args.acceptance)
    out, packs = run_compare(spec, args.runs, args.seeds, args.cohorts, args.workers, args.modes,
                             _carry(args.carryover), args.allow_unsupplied or ())
    print(format_compare(out))
    if args.json:
        from .growth_compare import compare_document
        _write_json(args.json, compare_document(spec, out, packs, "growth compare", argv))
        print(f"\nJSON 저장: {args.json}")


def cmd_growth_table(args, argv):
    pack = _pack(args)
    base = None
    if args.base_overlay or args.base_set or args.base_pack:
        base = load_pack(args.base_pack, args.base_overlay or (), args.base_set or (), args.allow_unsupplied or ())
    rows = policy_rows(pack, base)
    note = (f"팩 {pack['pack']['id']} {pack['pack']['version']}" +
            (f" · 기준 {base['pack']['version']}" if base else "") +
            ". 가상 검토 데이터(원작 수치 아님). 귀속·상한·리셋은 현재 엔진 미지원.")
    text = to_csv(rows) if args.format == "csv" else to_markdown(rows, "지급 정책표", note)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"저장: {args.out} ({len(rows)}행)")
    else:
        print(text)


def cmd_growth_batch(args, argv):
    pack = _pack(args)
    res = run_linked(pack, args.runs, args.seeds, args.cohorts, args.workers, args.inflow, args.priority, args.timing)
    print(format_linked(res, pack))
    _allowed(pack)
    _save_growth(args, argv, "growth batch", pack, res, res["seeds"])


def cmd_growth_styles(args, argv):
    from .style_compare import compare_styles, format_styles
    docs = []
    for f in (args.a, args.b):
        try:
            docs.append(json.loads(Path(f).read_text(encoding="utf-8")))
        except FileNotFoundError:
            raise ConfigError(f"결과 파일이 없습니다: {f}") from None
    res = compare_styles(docs[0], docs[1], args.candidate_a, args.candidate_b)
    print(format_styles(res))
    if args.json:
        _write_json(args.json, {"metadata": {"command": "growth styles", "argv": argv, "inputs": [args.a, args.b]}, **res})
        print(f"\nJSON 저장: {args.json}")


def cmd_growth_players(args, argv):
    """플레이어 성향 비교 또는(--policy-fix) 부족분 규칙 수정 전후 비교."""
    from .growth_compare import build_packs
    from .player_styles import format_players, run_styles
    if args.policy_fix:
        spec = load_spec(args.policy_fix)
        packs = build_packs(spec)
        keys = args.candidates or list(spec["candidates"])
        conds = []
        for k in keys:
            lab, pk = packs[k]
            conds.append((f"{k}:old", f"{lab} · 이전 규칙", pk, {"needs_rule": "first_pending"}))
            conds.append((f"{k}:new", f"{lab} · 수정 규칙", pk, {"needs_rule": "reachable"}))
        base = packs[spec["baseline"]][1]
        res = run_styles(base, cohorts=args.cohorts, seeds=tuple(args.seeds or spec.get("seeds") or (3101, 3102, 3103)),
                         runs=args.runs or spec.get("runs", 40), workers=args.workers, focus_goal=args.goal,
                         label=f"{spec['label']} · 부족분 규칙 수정 전후", conditions=conds)
        res["spec"] = {"id": spec["id"], "path": str(args.policy_fix)}
    else:
        pack = _pack(args)
        res = run_styles(pack, styles=args.styles, cohorts=args.cohorts, seeds=tuple(args.seeds or (3101, 3102, 3103)),
                         runs=args.runs or 40, needs_rule=args.needs_rule, workers=args.workers, focus_goal=args.goal)
    res["metadata"] = {"command": "growth players", "argv": argv}
    print(format_players(res))
    if args.json:
        _write_json(args.json, res)
        print(f"\nJSON 저장: {args.json}")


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

    w = sub.add_parser("serve", help="브라우저 분석 UI 서버(결과 조회·성장 설계·후보 비교 실행)")
    w.add_argument("--host", default="127.0.0.1", help="바인드 주소(다른 PC에서 접속하려면 0.0.0.0)")
    w.add_argument("--port", type=positive_int, default=None, help="포트(기본 8765)")
    w.add_argument("--data-dir", default="webdata", help="초안·실행 기록 저장 폴더")
    w.add_argument("--workers", type=positive_int, default=min(4, os.cpu_count() or 1), help="비교 실행 병렬 프로세스 수")
    w.add_argument("--open", action="store_true",
                   help="서버가 준비되면 기본 브라우저로 연다. 이 폴더의 시뮬레이터가 이미 그 포트에서 실행 중이면 브라우저만 다시 연다"
                        "(Windows 원클릭 실행 Start-EconomySimulator.cmd가 쓴다)")
    w.add_argument("--auto-port", action="store_true",
                   help="--open과 함께: 그 포트를 다른 프로그램·다른 폴더 사본이 쓰고 있으면 이어지는 빈 포트(최대 19개 뒤)로 연다. "
                        "이 폴더의 서버가 그 범위에서 이미 돌고 있으면 그 서버를 연다(--port를 생략해도 같다)")
    w.add_argument("--legacy", action="store_true",
                   help="호환 모드: 이전 화면(legacy.html)을 첫 화면으로 열고 이전 화면의 쓰기를 허용한다(회귀 시험용). "
                        "기본은 원본·실험·결과 화면이고 이전 자료는 읽기 전용")
    w.add_argument("--fixtures", action="store_true",
                   help="회귀 시험용: 마영전이 아닌 가상 게임 예시(마지막 등대 등)도 목록에 보인다. 기본은 마영전 원본만")
    w.set_defaults(func=cmd_serve)

    g = sub.add_parser("growth", help="성장 팩: 성장 목표 달성률, 보상안 지급표 재생, 교차 실험")
    gsub = g.add_subparsers(dest="growth_cmd", required=True)

    def gcommon(sp, seeds=True):
        sp.add_argument("--pack", help="팩 JSON (기본 packs/frontier_v1.json)")
        sp.add_argument("--overlay", action="append", metavar="FILE", help="팩 위에 병합할 JSON (콘텐츠 추가 등)")
        sp.add_argument("--set", action="append", metavar="PATH=JSON", help="팩 값 덮어쓰기")
        sp.add_argument("--json", metavar="FILE")
        sp.add_argument("--allow-unsupplied", nargs="+", metavar="CUR",
                        help="의도적 공급 부족 실험: 공급처가 없어도 검증을 통과시킬 재화 ID(결과에 표시)")
        if seeds:
            sp.add_argument("--runs", type=positive_int, help="안·코호트·시드별 인원")
            sp.add_argument("--seeds", type=int, nargs="+")
            sp.add_argument("--cohorts", nargs="+")
            sp.add_argument("--workers", type=positive_int, default=1)

    gv = gsub.add_parser("validate", help="팩 검증")
    gcommon(gv, seeds=False)
    gv.set_defaults(func=cmd_growth_validate)
    gr = gsub.add_parser("run", help="한 명의 진행 로그와 목표 판정")
    gcommon(gr, seeds=False)
    gr.add_argument("--cohort", default="novice_25")
    gr.add_argument("--plan")
    gr.add_argument("--priority")
    gr.add_argument("--timing", choices=TIMINGS)
    gr.add_argument("--claims", choices=("on", "off"))
    gr.add_argument("--seed", type=int)
    gr.add_argument("--run-index", type=int, default=0)
    gr.add_argument("--style", help="플레이어 성향 ID(packs/player_styles.json)")
    gr.add_argument("--needs-rule", choices=("first_pending", "reachable"))
    gr.set_defaults(func=cmd_growth_run)
    gp = gsub.add_parser("replay", help="같은 활동 기록에 보상안 A/B/C를 재생해 지급표만 비교")
    gcommon(gp)
    gp.set_defaults(func=cmd_growth_replay)
    gb = gsub.add_parser("batch", help="연결 모드 교차 실험: 유입 × 투자 우선 × 투자 시점 × 코호트 × 시드")
    gcommon(gb)
    gb.add_argument("--inflow", nargs="+", help="유입안 키 (기본: 팩의 전체)")
    gb.add_argument("--priority", nargs="+")
    gb.add_argument("--timing", nargs="+", choices=TIMINGS)
    gb.set_defaults(func=cmd_growth_batch)
    gc = gsub.add_parser("compare", help="기준 팩 고정, 비용·보상 후보를 고정 활동·연결 모드로 나란히 비교")
    gc.add_argument("spec", help="비교 명세 JSON (예: packs/compare/t3_cost_supply.json)")
    gc.add_argument("--runs", type=positive_int)
    gc.add_argument("--seeds", type=int, nargs="+")
    gc.add_argument("--cohorts", nargs="+")
    gc.add_argument("--workers", type=positive_int, default=1)
    gc.add_argument("--modes", nargs="+", choices=("fixed_activity", "linked"))
    gc.add_argument("--carryover", nargs="+", metavar="CUR=N", help="모든 코호트의 기초 보유량(기존 유저 이월 잔고)")
    gc.add_argument("--acceptance", help="허용 기준 JSON (명세의 acceptance 대신)")
    gc.add_argument("--allow-unsupplied", nargs="+", metavar="CUR")
    gc.add_argument("--json", metavar="FILE")
    gc.set_defaults(func=cmd_growth_compare)
    gs = gsub.add_parser("styles", help="두 스타일의 growth compare 결과에서 동등하게 정의된 목표만 직접 비교")
    gs.add_argument("a", help="스타일 A 결과 JSON (예: results/styles_vdf.json)")
    gs.add_argument("b", help="스타일 B 결과 JSON (예: results/styles_mmo.json)")
    gs.add_argument("--candidate-a", help="A 후보 키(기본: 기준 후보)")
    gs.add_argument("--candidate-b", help="B 후보 키(기본: 기준 후보)")
    gs.add_argument("--json", metavar="FILE")
    gs.set_defaults(func=cmd_growth_styles)
    gpl = gsub.add_parser("players", help="플레이어 성향별(장비·액션·수집·효율) 성장·재화 지표 비교, 또는 부족분 규칙 수정 전후")
    gcommon(gpl)
    gpl.add_argument("--styles", nargs="+", help="성향 ID(기본: packs/player_styles.json 전체)")
    gpl.add_argument("--needs-rule", choices=("first_pending", "reachable"), default="reachable")
    gpl.add_argument("--goal", default="G0", help="단계별로 볼 목표(기본 G0)")
    gpl.add_argument("--policy-fix", metavar="SPEC", help="비교 명세의 후보마다 이전 규칙/수정 규칙을 함께 실행")
    gpl.add_argument("--candidates", nargs="+", help="--policy-fix에서 쓸 후보 키")
    gpl.set_defaults(func=cmd_growth_players)
    gt = gsub.add_parser("table", help="재화별 지급 정책표(Markdown·CSV), 기준 대비 변경값")
    gcommon(gt, seeds=False)
    gt.add_argument("--format", choices=("md", "csv"), default="md")
    gt.add_argument("--out", help="저장 경로(없으면 출력)")
    gt.add_argument("--base-pack")
    gt.add_argument("--base-overlay", action="append")
    gt.add_argument("--base-set", action="append")
    gt.set_defaults(func=cmd_growth_table)
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    args = build_parser().parse_args(argv)
    try:
        rc = args.func(args, argv)
        if isinstance(rc, int) and rc:
            return rc
    except (ConfigError, ValueError, KeyError) as e:
        msg = e.args[0] if isinstance(e, KeyError) and e.args else e
        print(f"오류: {msg}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # 출력이 `| head` 등으로 잘린 경우
        sys.stderr.close()
        return 0
    return 0
