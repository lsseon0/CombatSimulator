"""성장 팩 결과의 텍스트 출력."""
from __future__ import annotations

from .pack import describe

REASON_LABELS = {"prereq_locked": "선행 미해금", "material_short": "재료 부족", "withheld": "투자 보류",
                 "stat_short": "투자 후 수치 미달", "censored": "추적 중단"}
TIMING_LABELS = {"immediate": "즉시", "reserve": "유보", "hold": "보류"}
PRIORITY_LABELS = {"weapon_first": "무기 우선", "armor_first": "방호구 우선", "balanced": "균형(액션·장비 교대)", "action_first": "액션 우선"}
KEY_CURRENCIES = ("ap", "ore", "hanner", "emblem", "frostcore")


def _pct(x):
    return "-" if x is None else f"{x * 100:.1f}%"


def _num(x, d=1):
    return "-" if x is None else (f"{x:.{d}f}" if isinstance(x, float) else str(x))


def _pad(s, w):
    s = str(s)
    width = sum(2 if ord(ch) > 0x2E80 else 1 for ch in s)
    return s + " " * max(0, w - width)


def _goal_head(pack, gid):
    g = pack["goals"][gid]
    d = g["deadline"]
    unit = "분" if d["unit"] == "play_minutes" else "회차"
    req = ", ".join(f"{pack['investments'][i]['name']}({i})" for i in g["required_investments"])
    t = g["target"]
    lines = "·".join(pack["stats"][t["stat"]]["lines"][ln] for ln in t.get("lines", []))
    scope = "계정" if g["scope"] == "account" else "캐릭터"
    return (f"[{gid} {g['name']}] 기한 누적 {d['value']}{unit}(경계 포함) · 범위 {scope} · 필수 투자 {req} · "
            f"목표 {lines} {pack['stats'][t['stat']]['name']} ≥ {t['min']} · 대상 {g['population']}(배정 전체)")


def _variant_label(row):
    return f"{row['inflow_label']} / {PRIORITY_LABELS.get(row['priority'], row['priority'])} / " \
           f"{TIMING_LABELS.get(row['timing'], row['timing'])}"


def format_linked(res, pack):
    out = []
    pm = pack["pack"]
    seeds = res["seeds"]
    out.append(f"=== 성장 달성 교차 실험 (연결 모드) — 팩 {pm['id']} {pm['version']} ===")
    out.append(pm["data_notice"])
    out.append("판정 지표: 성장 달성률 = 기한 내 필수 투자 완료 + 목표 수치 충족 인원 / 배정된 전체 시작 인원. "
               "보스 클리어율은 아래 보조 지표로만 기록하고 판정에 쓰지 않는다.")
    out.append(f"표본: 안·코호트·시드별 {res['runs_per_seed']}명 × 시드 {len(seeds)}개({', '.join(map(str, seeds))}) = "
               f"안·코호트별 {res['runs_per_seed'] * len(seeds)}명. 관측: 누적 플레이가 가장 늦은 기한에 닿을 때까지"
               f"(최대 {pack['observation']['max_sessions']}회차). 보스 첫 성공으로 관측을 끝내지 않는다.")
    k = pack["combat"]["stat_bonus_per_point"]
    out.append("성공·시간 가정: 프로필·콘텐츠별 성공률과 성공/실패 시간 고정" +
               ("(투자로 성공률이 바뀌지 않음)." if not k else f"(능력치 1당 +{k * 100:.0f}%p)."))
    out.append("열: 투자 가능률(전체 대비) · 가능자 중 투자율 · 성장 달성률(시드별 최소~최대) · "
               "미달 사유 = 선행 미해금 / 재료 부족 / 투자 보류 / 투자 후 수치 미달 / 추적 중단")
    rows = res["rows"]
    for gid in pack["goals"]:
        out.append("")
        out.append(_goal_head(pack, gid))
        out.append(_pad("보상 유입 / 투자 우선 / 시점", 40) + _pad("코호트", 12) + _pad("투자가능", 10) +
                   _pad("가능자중투자", 14) + _pad("성장 달성률 (시드 범위)", 28) + "미달 사유")
        for r in rows:
            g = r["goals"][gid]
            seeds_rates = [v[gid] for v in r.get("by_seed", {}).values()]
            rng = f"({_pct(min(seeds_rates))}~{_pct(max(seeds_rates))})" if seeds_rates else ""
            st = g["status"]
            reasons = " / ".join(str(st[s]) for s in ("prereq_locked", "material_short", "withheld", "stat_short",
                                                       "censored"))
            out.append(_pad(_variant_label(r), 40) + _pad(r["cohort_label"], 12) + _pad(_pct(g["investable_rate"]), 10) +
                       _pad(_pct(g["invest_rate_among_investable"]), 14) +
                       _pad(f"{_pct(g['achievement_rate'])} {rng}", 28) + reasons)
        blocked = {}
        for r in rows:
            for k2, v in r["goals"][gid]["prereq_blocked_by"].items():
                blocked[k2] = blocked.get(k2, 0) + v
        if blocked:
            out.append("  선행 미해금 내역(전체 행 합): " + ", ".join(f"{k2 or '-'} {v}명" for k2, v in blocked.items()))
    # 단계 시각
    out.append("")
    out.append("=== 단계 시각: 기한 내 도달 비율 · 도달자 P50/P90 누적 분 (선행 해금 → 투자 가능 → 투자 완료 → 목표 수치) ===")
    for gid in pack["goals"]:
        out.append(f"[{gid}]")
        for r in rows:
            t = r["goals"][gid]["times"]
            cells = "  ".join(f"{lab} {_pct(t[k2]['rate'])} {_num(t[k2]['p50'], 0)}/{_num(t[k2]['p90'], 0)}"
                              for k2, lab in (("unlock", "해금"), ("investable", "가능"), ("invested", "투자"),
                                              ("target_met", "수치")))
            out.append("  " + _pad(_variant_label(r), 40) + _pad(r["cohort_label"], 12) + cells)
    # 단계별 유입·지출·잔액
    out.append("")
    out.append("=== 단계별 재료: 1인 평균 유입 / 지출 / 기한 시점 잔액 (구간 = (앞 기한, 이 기한]) ===")
    curs = [c for c in KEY_CURRENCIES if c in pack["currencies"]] or list(pack["currencies"])[:5]
    for r in rows:
        out.append(f"[{_variant_label(r)} · {r['cohort_label']}]")
        for st in r["stages"]:
            lo, hi = st["window"]
            cells = "  ".join(f"{pack['currencies'][c]['name']} {st['inflow'].get(c, 0):.1f}/{st['spend'].get(c, 0):.1f}/"
                              f"{st['balance_at_deadline'].get(c, 0):.1f}" for c in curs)
            out.append(f"  {st['goal']} ({lo}~{hi}분]  {cells}")
    # 유입 출처(규칙 ID)
    out.append("")
    out.append("=== 휘장 유입 출처: 지급 규칙 ID별 1인 평균 (단계별) ===")
    for r in rows:
        parts = []
        for st in r["stages"]:
            src = {k2.rsplit(":", 1)[0]: v for k2, v in st["inflow_by_source"].items() if k2.endswith(":emblem")}
            parts.append(f"{st['goal']}: " + (", ".join(f"{k2} {v:.2f}" for k2, v in src.items()) or "-"))
        out.append("  " + _pad(_variant_label(r), 40) + _pad(r["cohort_label"], 12) + " | ".join(parts))
    # 보조 지표
    out.append("")
    out.append("=== 보조 지표 (성장 달성·보상안 판정에 쓰지 않음): 보스 첫 성공 비율 (G0/G1/G2 기한까지) ===")
    bosses = [c for c, d in pack["contents"].items() if d.get("kind") == "boss"]
    for r in rows:
        cells = "  ".join(f"{pack['contents'][c]['name']} " + "/".join(_pct(r["auxiliary_first_clear"][c][f"by_{g}"])
                                                                 for g in pack["goals"] if f"by_{g}" in r["auxiliary_first_clear"][c])
                          for c in bosses)
        out.append("  " + _pad(_variant_label(r), 40) + _pad(r["cohort_label"], 12) + cells)
    # 비교 요약
    out.append("")
    out.append(format_plan_deltas(res, pack))
    return "\n".join(out)


def format_plan_deltas(res, pack):
    """같은 우선·시점·코호트에서 기준 유입(첫 번째) 대비 성장 달성률 차이(%p)."""
    rows = res["rows"]
    inflows = []
    for r in rows:
        if r["inflow"] not in inflows:
            inflows.append(r["inflow"])
    base = inflows[0]
    idx = {(r["inflow"], r["priority"], r["timing"], r["cohort"]): r for r in rows}
    out = [f"=== 보상 유입안 비교: {base} 대비 성장 달성률 차이(%p), 같은 우선·시점·코호트 ==="]
    out.append("판정에는 성장 달성률만 쓴다. B는 대장 3회 성공 시점에 A와 휘장 총량이 같고, C는 수급처(호위)와 총량(+1)이 함께 바뀐다.")
    for gid in pack["goals"]:
        out.append(f"[{gid}]")
        for r in rows:
            if r["inflow"] != base:
                continue
            cells = []
            for f in inflows[1:]:
                o = idx.get((f, r["priority"], r["timing"], r["cohort"]))
                if o:
                    dlt = (o["goals"][gid]["achievement_rate"] - r["goals"][gid]["achievement_rate"]) * 100
                    cells.append(f"{f} {dlt:+.1f}")
            out.append("  " + _pad(f"{PRIORITY_LABELS.get(r['priority'], r['priority'])} / {TIMING_LABELS.get(r['timing'])}", 22) +
                       _pad(r["cohort_label"], 12) + f"{base} {_pct(r['goals'][gid]['achievement_rate'])}  " + "  ".join(cells))
    return "\n".join(out)


def format_replay(res, pack):
    out = []
    pm = pack["pack"]
    out.append(f"=== 활동 기록 재생: 보상안 지급표 비교 — 팩 {pm['id']} {pm['version']} ===")
    out.append("같은 활동 기록(콘텐츠·성공 여부·회차)에 보상안만 바꿔 지급한다. 선택·투자는 다시 하지 않는다.")
    for p in res["plans"]:
        out.append(f"  {p}: {pack['reward_plans'][p]['name']} — {pack['reward_plans'][p].get('note', '')}")
    ref = res["reference"]
    cur = ref["currency"]
    out.append("")
    out.append(f"[기준 활동 기록] 시도별 {pack['currencies'][cur]['name']} 지급 (+이번/누적, 지급 규칙 ID)")
    for row in ref["rows"]:
        cells = "  ".join(f"{p} +{v['gain']}/{v['total']} {','.join(v['rules']) or '-'}" for p, v in row["plans"].items())
        out.append(f"  {row['n']:>2}. {_pad(pack['contents'][row['content']]['name'], 10)} "
                   f"{'성공' if row['success'] else '실패'}  {cells}")
    src = res["source"]
    out.append("")
    out.append(f"[시뮬레이션 활동 기록] 출처: 보상안 {src['plan']} · {PRIORITY_LABELS.get(src['priority'], src['priority'])} · "
               f"{TIMING_LABELS.get(src['timing'])} 정책으로 만든 기록, 코호트별 {res['runs_per_seed']}명 × 시드 {len(res['seeds'])}개")
    cp = res["checkpoint"]
    for co, c in res["cohorts"].items():
        out.append(f"<{c['label']}> 기록 {c['logs']}개")
        for p, v in c["plans"].items():
            tots = "  ".join(f"{gid}까지 " + "·".join(f"{pack['currencies'][k]['name']} {v['totals_at_deadline'][gid].get(k, 0):.2f}"
                                                     for k in (cur,)) for gid in v["totals_at_deadline"])
            marks = "  ".join(f"{k}회 {_num(m['mean'], 2)}" for k, m in v["checkpoint_mean"].items())
            eq = "  ".join(f"{k}회 {_pct(e['equal_share'])}" for k, e in c["vs_base_at_checkpoint"].get(p, {}).items())
            out.append(f"  {p}: 1인 평균 {tots} | 대장 k회 성공 직후 누적 {marks} | {res['plans'][0]}와 같은 비율 {eq}")
        srcs = {p: {k.rsplit(':', 1)[0]: x for k, x in v["by_source_mean"].items() if k.endswith(f":{cur}")}
                for p, v in c["plans"].items()}
        out.append("    출처(관측 전체, 1인 평균): " + " | ".join(
            f"{p} " + ", ".join(f"{k} {x:.2f}" for k, x in s.items()) for p, s in srcs.items()))
    return "\n".join(out)


def format_run(sim):
    pack = sim.pack
    out = [f"=== 단일 실행: {sim.cohort['label']} · 보상안 {sim.plan} · {PRIORITY_LABELS.get(sim.settings['priority'], sim.settings['priority'])} · "
           f"{TIMING_LABELS.get(sim.timing)} · 보급 수령 {'켬' if sim.auto_claims else '끔'} ==="]
    camp = hasattr(sim, "cycle_starts")       # growth-pack/3: '세션'(플레이 단위)과 '캠페인 회차'를 구분해 표기
    sl = "세션" if camp else "회차"
    for e in sim.events:
        if e["type"] == "switch":
            out.append(f"    -- {sl}{e['session']:>2} 조작 캐릭터 전환 → {e['character']}")
            continue
        if camp and e["type"] in ("cycle_start", "actor_unlock", "companion", "control"):
            out.append(f"    -- [{e.get('cycle')}회차] 세션{e['session']:>2} {e['minutes_at']:.0f}분 " +
                       ", ".join(f"{k}={v}" for k, v in e.items() if k not in ("type", "session", "minutes_at", "cycle"))
                       + f" ({e['type']})")
            continue
        if e["type"] != "attempt":
            continue
        rew = "; ".join(f"{r['id']} {r['grant']}{(' ' + ','.join(r['items'])) if r['items'] else ''}" for r in e["rewards"])
        cl = "; ".join(f"수령 {c['id']} {c['grant']}" for c in e["claims"])
        inv = "; ".join(f"투자 {i['id']} -{i['cost']}" for i in e["investments"])
        enh = "; ".join(f"강화 {x['id']} {'성공' if x['success'] else '실패'}({x['rate']:.2f})" for x in e.get("enhance", []))
        if enh:
            inv = f"{inv} ({enh})" if inv else enh
        v2 = "; ".join([f"장비 {g['gear']}" for g in e.get("gear", [])]
                       + [f"장착 {q['slot']}={q['gear']}" for q in e.get("equips", [])]
                       + [f"레벨 {lv}" for lv in e.get("levels", [])])
        extra = " | ".join(x for x in (rew, cl, inv, v2, ("해금 " + ",".join(e["unlocks"])) if e["unlocks"] else "",
                                       ("★" + ",".join(e["goals"])) if e["goals"] else "") if x)
        why = e["choice"]["reason"] if e.get("choice") else "-"
        if camp and e.get("campaign"):
            extra = " | ".join(x for x in (extra, ", ".join(
                f"{c['type']}:{c.get('milestone') or c.get('actor') or c.get('cycle')}" for c in e["campaign"])) if x)
        cyc = f"[{e['cycle']}회차] " if camp and "cycle" in e else ""
        out.append(f"#{e['n']:>3} {cyc}{sl}{e['session']:>2} {e['minutes_at']:>6.1f}분 {_pad(pack['contents'][e['content']]['name'], 10)} "
                   f"{'성공' if e['success'] else '실패'}({e['rate']:.2f}) [{why}] {extra}")
    out.append("")
    out.append("목표 판정:")
    for gid in pack["goals"]:
        r = sim.goal_result(gid)
        t = r["times"]
        fmt = lambda x: "-" if x is None else f"{x[0]:.0f}분"
        reason = "달성" if r["achieved"] else REASON_LABELS.get(r["status"], r["status"])
        blk = f" ({', '.join(r['blocked_by'])})" if r["blocked_by"] else ""
        out.append(f"  {gid}: {reason}{blk} · 해금 {fmt(t['unlock'])} · 투자 가능 {fmt(t['investable'])} · "
                   f"투자 완료 {fmt(t['invested'])} · 목표 수치 {fmt(t['target_met'])}")
        if "build_ready" in r:
            u = r.get("used")
            out.append(f"      빌드 {r['build']}: 빌드 준비 {fmt(t['build_ready'])} · 실용 빌드(실제 장착) "
                       f"{fmt(t['target_met'])}" + (f" · 미장착: {', '.join(r['equip_unmet'])}" if r["equip_unmet"] else "")
                       + (f" · 달성 뒤 해제 {r['lost_cycle']}회차" if r["unequipped_after"] else "")
                       + " · 필수 액션 실제 사용 " + ("기회 기록 없음" if u is None else
                                                  ("모두 사용" if u["all"] else "일부 미사용")
                                                  + " " + str(u["by_action"])))
    if getattr(sim, "mismatch", None):
        from collections import Counter as _C
        out.append("고정 활동 불일치 슬롯: " + ", ".join(f"{k} {v}" for k, v in _C(m.split(':')[0] for m in
                                                                           _reasons(sim.mismatch)).items()))
    out.append("잔액: " + ", ".join(f"{pack['currencies'][c]['name']} {n}" for c, n in sorted(sim.bal.items()) if n))
    if camp:
        from .campaign_report import aggregate_campaign, format_campaign
        out.append("캠페인 요약(이 표본 1명, 평가 액터의 액션만):")
        out.append(format_campaign(pack, aggregate_campaign(pack, [sim.summary()]), actor_filter={sim.main}))
    bosses = [c for c, d in pack["contents"].items() if d.get("kind") == "boss"]
    out.append("보조(보스 첫 성공): " + ", ".join(f"{pack['contents'][c]['name']} " +
                                         (f"{sim.first_clear[c]:.0f}분" if c in sim.first_clear else "미완료") for c in bosses))
    return "\n".join(out)


__all__ = ["format_linked", "format_replay", "format_run", "format_plan_deltas", "describe"]


def _reasons(mm):
    """불일치 기록(문자열 또는 (슬롯, 사유) 튜플)에서 사유만."""
    return [m[-1] if isinstance(m, tuple) else str(m) for m in mm]
