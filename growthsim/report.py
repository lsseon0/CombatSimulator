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
    out.append("")
    out.append(format_horizons(report))
    return "\n".join(out)


def format_horizons(report):
    lines = ["=== 관측 구간별 최종 보스 첫 성공: 도달률 · 도달자 P50/P90 분 (선클리어/기간 만료) ==="]
    first = report["scenarios"][0]["profiles"][0]["horizons"]
    head = L("시나리오", 22) + L("프로필", 11) + "".join(R(h["label"], 30) for h in first.values())
    lines.append(head)
    for sc in report["scenarios"]:
        for p in sc["profiles"]:
            cells = ""
            for h in p["horizons"].values():
                m = h["milestones"]["final_clear"]
                cells += R(f"{m['rate'] * 100:.1f}% {_fmt(m['minutes']['p50'])}/{_fmt(m['minutes']['p90'])} "
                           f"({m['not_reached_goal_first']}/{m['not_reached_timeout']})", 30)
            lines.append(L(sc["scenario"], 22) + L(p["label"], 11) + cells)
    return "\n".join(lines)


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


# ---------------------------------------------------------------------- 비교 프리셋
def _ms_cell(m, w=30):
    if m is None:
        return R("-", w)
    return R(f"{m['rate'] * 100:5.1f}% {_fmt(m['minutes']['p50'])}/{_fmt(m['minutes']['p90'])}분 "
             f"({m['not_reached_goal_first']}/{m['not_reached_timeout']})", w)


def _pct(x):
    return "-" if x is None else f"{x * 100:.1f}%"


def format_experiment(res):
    out = [f"=== {res['label']} (프리셋 {res['experiment']}) ===", res["description"]]
    v0 = res["variants"][0]
    out.append(f"표본: 변형·프로필마다 {v0['runs']}명, seed {v0['seed']}, 관측 {v0['max_sessions']}회차 "
               f"(모든 변형이 같은 run_index·시드 사용). 셀 = 도달률 · 도달자 P50/P90 누적 분 (선클리어/기간 만료 수)")
    if res.get("match_first_reward"):
        m = res["match_first_reward"]
        out.append(f"\n[총 지급량 일치] {m['rows'][0]['content']} {m['clears']}회 클리어 시점에서 모든 변형의 총 지급량이 같습니다:")
        for r in m["rows"]:
            out.append(f"  {L(r['variant'], 4)} 최초 {r['first']} + 반복 {r['repeat']} × {m['clears']} = {r['total']}")

    # 관측 구간별 핵심 지표
    hz_keys = list(v0["profiles"][0]["horizons"].keys())
    for hk in hz_keys:
        h0 = v0["profiles"][0]["horizons"][hk]
        out.append(f"\n[관측 구간: {h0['label']}]")
        out.append(L("변형", 42) + L("프로필", 11) + R("성장 목표(무기/숙련1)", 30) + R("구간 보스 첫 성공", 30)
                   + R("최종 보스 첫 성공", 30))
        for v in res["variants"]:
            for p in v["profiles"]:
                h = p["horizons"][hk]["milestones"]
                tgt = h.get("mastery_1") or h.get("weapon")
                extra = ""
                if p["horizons"][hk]["kind"] == "minutes":
                    extra = f"  관측 가능 {h['final_clear'].get('observable', '-')}/{h['final_clear']['population']}"
                out.append(L(f"{v['key']} {v['label']}"[:40], 42) + L(p["label"], 11) + _ms_cell(tgt)
                           + _ms_cell(h.get("farm_first_clear")) + _ms_cell(h.get("final_clear")) + extra)

    focus = res["focus"]
    if focus == "bottleneck":
        out.append("\n[재료 병목] 시간 비중 · 부족 재화가 있던 시도 비율 · 성장 목표 도달 시 마지막으로 풀린 재화 · 미도달자 평균 부족량")
        for v in res["variants"]:
            for p in v["profiles"]:
                ts = " ".join(f"{k}{x * 100:.0f}%" for k, x in p["time_share"].items())
                sh = p["shortage"]
                share = " ".join(f"{k}{x * 100:.0f}%" for k, x in sh["attempt_share"].items() if x)
                bn = ", ".join(f"{k}:{c}" for k, c in sorted(sh["bottleneck_at_target"].items(), key=lambda t: -t[1]))
                end = " ".join(f"{k}{x:.1f}" for k, x in sh["end_shortfall_mean_not_reached"].items() if x)
                out.append(f"  {L(v['key'], 4)}{L(p['label'], 11)} 시간[{ts}] 부족시도[{share or '-'}] "
                           f"병목[{bn or '-'}] 미도달 {sh['not_reached']}명 부족[{end or '-'}]")
    if focus == "gear_skill":
        out.append("\n[첫 시도] 모델 성공률 / 실제 첫 시도 성공 비율 · 1인 평균 실패 소모 시간")
        for v in res["variants"]:
            for p in v["profiles"]:
                fa = p["first_attempt"]
                cells = " ".join(f"{fa[r]['label']} {_pct(fa[r]['model_rate_mean'])}/{_pct(fa[r]['success_rate'])}"
                                 for r in ("farm", "goal"))
                out.append(f"  {L(v['key'], 4)}{L(p['label'], 11)} {cells} · 실패 소모 {p['fail_minutes']['mean']:.1f}분")
        out.append("\n[장비 고정 · 숙련만 변경] 같은 변형 안에서 초보 → 숙련")
        for v in res["variants"]:
            ps = v["profiles"]
            if len(ps) >= 2:
                a, b = ps[0], ps[1]
                out.append(f"  {L(v['key'] + ' ' + v['label'], 34)} 최종 보스 첫 시도 성공 {_pct(a['first_attempt']['goal']['success_rate'])}"
                           f" → {_pct(b['first_attempt']['goal']['success_rate'])}, 실패 소모 {a['fail_minutes']['mean']:.1f}"
                           f" → {b['fail_minutes']['mean']:.1f}분, 최종 보스 P50 {_fmt(a['milestones']['final_clear']['minutes']['p50'])}"
                           f" → {_fmt(b['milestones']['final_clear']['minutes']['p50'])}분")
        out.append("[숙련 고정 · 장비만 변경] 같은 프로필에서 변형 순서대로")
        for i, prof in enumerate(res["variants"][0]["profiles"]):
            seq = [v["profiles"][i] for v in res["variants"]]
            out.append(f"  {L(prof['label'], 11)} 최종 보스 첫 시도 성공 "
                       + " → ".join(_pct(p['first_attempt']['goal']['success_rate']) for p in seq)
                       + " · 실패 소모 " + " → ".join(f"{p['fail_minutes']['mean']:.1f}" for p in seq) + "분")
    if focus == "first_reward":
        out.append("\n[최초 보상] 첫 업그레이드 · 해금→첫 성공 간격 (도달자 P50/P90 분) · 콘텐츠 시간 비중")
        for v in res["variants"]:
            for p in v["profiles"]:
                fu = p["milestones"]["first_upgrade"]
                iv = " · ".join(f"{x['label']} {_fmt(x['minutes']['p50'])}/{_fmt(x['minutes']['p90'])}"
                                for x in p["intervals"].values())
                ts = " ".join(f"{k}{x * 100:.0f}%" for k, x in p["time_share"].items())
                out.append(f"  {L(v['key'], 4)}{L(p['label'], 11)} 첫 업그레이드 {_fmt(fu['minutes']['p50'])}/{_fmt(fu['minutes']['p90'])} · {iv} · [{ts}]")
    if focus == "policy" or any(p["choice_reasons_mean"].get("efficiency:best") for v in res["variants"] for p in v["profiles"]):
        out.append("\n[선택 이유] 1인 평균 선택 횟수")
        for v in res["variants"]:
            for p in v["profiles"]:
                rs = " ".join(f"{k.split(':', 1)[1]}={x:.2f}" for k, x in p["choice_reasons_mean"].items()
                              if ":" in k and (not k.startswith("rule:") or k in ("rule:shortfall_redirect", "rule:farming")))
                out.append(f"  {L(v['key'], 12)}{L(p['label'], 11)} {rs}")
    if res["pairs"]:
        out.append("\n[정책 쌍 대응 비교] 같은 run_index끼리: B가 빠름/같음/느림 · 한쪽만 도달(A/B) · 둘 다 미도달 · 둘 다 도달 시 평균 차(B−A, 분)")
        for pr in res["pairs"]:
            identical = all(x["b_earlier"] == x["b_later"] == x["only_a"] == x["only_b"] == 0
                            for c in pr["comparison"].values() for k, x in c.items() if isinstance(x, dict))
            if identical:
                out.append(f"  {L(pr['a'] + ' vs ' + pr['b'], 26)}{L(pr['label'], 11)}모든 관측 구간·표본에서 도달 시점이 같습니다")
                continue
            for hk, c in pr["comparison"].items():
                for key, lab in (("final_clear", "최종"), ("mastery_1", "숙련1"), ("weapon", "무기")):
                    if key not in c:
                        continue
                    x = c[key]
                    md = "-" if x["mean_diff_minutes"] is None else f"{x['mean_diff_minutes']:+.2f}"
                    out.append(f"  {L(pr['a'] + ' vs ' + pr['b'], 26)}{L(pr['label'], 11)}{L(c['label'], 18)}{L(lab, 6)}"
                               f"{x['b_earlier']:>5}/{x['same']:>5}/{x['b_later']:>5} · {x['only_a']:>4}/{x['only_b']:<4} · "
                               f"{x['neither']:>5} · {md}")
    return "\n".join(out)
