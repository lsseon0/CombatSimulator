"""사람이 읽는 텍스트 출력."""
from __future__ import annotations

import unicodedata

from .stats import MILESTONES


def width(s):
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in str(s))


def L(s, w):
    s = str(s)
    return s + " " * max(0, w - width(s))


def R(s, w):
    s = str(s)
    return " " * max(0, w - width(s)) + s


def _fmt(v, digits=0):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return str(v)


def format_event(e, cfg):
    if e["type"] == "session_end":
        return (f"  └ 회차 {e['session']} 종료: 사용 {e['used']}분, 미사용 {e['unused']}분(플레이 시간 미포함), "
                f"누적 {e['play_minutes']}분")
    if e["type"] == "switch_character":
        return f"  ⇄ 캐릭터 전환: {e['character']}"
    label = cfg["contents"][e["content"]]["label"]
    res = "성공" if e["success"] else "실패"
    rw = ", ".join(f"{k}+{v}" for k, v in e["rewards"].items()) or "없음"
    sp = "; ".join(f"{s['item']}({', '.join(f'{k}-{v}' for k, v in s['cost'].items())})" for s in e["spends"])
    ms = (" ★" + ",".join(e["milestones"])) if e["milestones"] else ""
    st = e["stats"]
    bal = " ".join(f"{k}{v}" for k, v in e["balance"].items())
    return (f"#{e['attempt']:>3} 회차{e['session']:>2} {L(label, 10)} {res} p={e['rate']:.2f} {e['minutes']:>2}분 "
            f"누적{e['play_minutes']:>4}분 | 보상 {rw}" + (f" | 지출 {sp}" if sp else "")
            + f" | 공{st['attack']}/생{st['survival']} Lv{e['journey_level']} [{bal}]{ms}")


def format_single(sim, summary):
    cfg = sim.cfg
    lines = [f"[{cfg['scenario']['label']}] 프로필 {sim.profile['label']}",
             f"※ {cfg['meta']['data_notice']}"]
    lines += [format_event(e, cfg) for e in sim.events]
    lines.append("")
    lines.append("마일스톤 (시도#, 회차, 누적 플레이 분):")
    for key, m in summary["milestones"].items():
        lines.append(f"  {L(key, 24)} #{m['attempt']:<4} 회차 {m['session']:<3} {m['minutes']}분")
    lines.append(f"누적 플레이 {summary['play_minutes']}분, 실패 소모 {summary['fail_minutes']}분, "
                 f"회차 {summary['sessions']}, 장부 일치 {summary['ledger_ok']}, 최종 보스 달성 {summary['finished']}")
    return "\n".join(lines)


def format_batch(report, labels):
    out = [f"※ {report['notice']}"]
    for sc in report["scenarios"]:
        out.append("")
        out.append(f"=== {sc['label']} ({sc['scenario']}) — 프로필당 {sc['runs']}명, 최대 {sc['max_sessions']}회차, "
                   f"seed {sc['seed']} ===")
        for p in sc["profiles"]:
            out.append(f"[{p['label']}] 누적 플레이 P50/P90 {_fmt(p['play_minutes']['p50'])}/{_fmt(p['play_minutes']['p90'])}분 · "
                       f"사용 회차 P50/P90 {_fmt(p['sessions']['p50'])}/{_fmt(p['sessions']['p90'])} · "
                       f"실패 소모 평균 {p['fail_minutes']['mean']:.1f}분(P90 {_fmt(p['fail_minutes']['p90'])}) · "
                       f"장부 오류 {p['ledger_errors']} · 회차 예산 위반 {p['budget_violations']}/{p['sessions_checked']}회차")
            out.append("  " + L("지표", 18) + R("도달률", 8) + R("도달", 7) + R("미도달", 8) + R("(선클리어/기간)", 17)
                       + R("P50분", 7) + R("P90분", 7) + R("P50회차", 9) + R("P90회차", 9))
            for key, label in MILESTONES:
                m = p["milestones"][key]
                if not m["applicable"]:
                    out.append("  " + L(label, 18) + R("해당 없음", 8))
                    continue
                split = f"({m['not_reached_goal_first']}/{m['not_reached_timeout']})"
                out.append("  " + L(label, 18) + R(f"{m['rate'] * 100:.1f}%", 8) + R(m["reached"], 7)
                           + R(m["not_reached"], 8) + R(split, 17)
                           + R(_fmt(m["minutes"]["p50"]), 7) + R(_fmt(m["minutes"]["p90"]), 7)
                           + R(_fmt(m["sessions"]["p50"]), 9) + R(_fmt(m["sessions"]["p90"]), 9))
            for c in p["attempts_mean"]:
                out.append(f"  {L(labels[c], 10)} 1인 평균 시도 {p['attempts_mean'][c]:5.2f} · 실패 {p['fails_mean'][c]:5.2f}"
                           f" · 실패 소모 {p['fail_minutes_mean'][c]:5.1f}분 · 시간 비중 {p['time_share'][c] * 100:4.1f}%")
            st = p["max_no_progress_streak"]
            out.append(f"  최대 연속 무진척 시도 P50/P90 {_fmt(st['p50'])}/{_fmt(st['p90'])}")
    out.append("")
    out.append(format_summary_table(report))
    return "\n".join(out)


def _cell(m):
    if not m["applicable"]:
        return R("-", 26)
    return R(f"{m['rate'] * 100:.1f}% {_fmt(m['minutes']['p50'])}/{_fmt(m['minutes']['p90'])}분 미{m['not_reached']}", 26)


def format_summary_table(report):
    lines = ["=== 요약: 도달률 · 도달자 P50/P90 누적 플레이 분 · 미도달 수 ===",
             L("시나리오", 22) + L("프로필", 11) + R("무기 제작·획득", 26) + R("숙련 1단계", 26) + R("최종 보스 첫 성공", 26)]
    for sc in report["scenarios"]:
        for p in sc["profiles"]:
            ms = p["milestones"]
            lines.append(L(sc["scenario"], 22) + L(p["label"], 11)
                         + _cell(ms["weapon"]) + _cell(ms["mastery_1"]) + _cell(ms["final_clear"]))
    return "\n".join(lines)


def format_acquisition(res):
    lines = [f"=== 무기 획득 단위 실험: 드롭 출처 성공만 반복, 획득까지 성공 횟수 (seed {res['seed']}) ===",
             "문서 = docs/03 기준표, 이론 = 설정에서 계산한 정확한 분포, 표본 = 엔진 실행 결과(표본 오차 포함)",
             f"표본 1회 최대 {res['max_successes']}회 성공. 넘으면 미획득으로 따로 셉니다(분위수 '>상한').",
             L("정책", 16) + L("구분", 6) + R("평균", 10) + R("P50", 8) + R("P90", 8)
             + R(f"{res['tail_after']}회 후 미획득", 16) + "  비고"]
    cap = f">{res['max_successes']}"
    for r in res["rows"]:
        for tag, d in (("문서", r["reference"]), ("이론", r["theory"]), ("표본", r["sample"])):
            if not d:
                continue
            if tag == "이론" and not d.get("obtainable", True):
                lines.append(L(r["label"], 16) + L(tag, 6) + R("획득 불가", 10) + f"  {r['note']}")
                continue
            note = ""
            if tag == "이론":
                note = f"  {r['note']}"
            if tag == "표본":
                note = f"  n={d['trials']}, 미획득 {d['not_obtained']}"
                if d["mean_is_conditional"]:
                    note += " (평균은 획득자 기준)"
            mean = "-" if d["mean"] is None else f"{d['mean']:.3f}"
            p50 = cap if d["p50"] is None and tag == "표본" else d["p50"]
            p90 = cap if d["p90"] is None and tag == "표본" else d["p90"]
            lines.append(L(r["label"], 16) + L(tag, 6) + R(mean, 10) + R(p50, 8) + R(p90, 8)
                         + R(f"{d['tail'] * 100:.2f}%", 16) + note)
    return "\n".join(lines)
