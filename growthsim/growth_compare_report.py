"""후보 비교 결과의 텍스트 출력."""
from __future__ import annotations

from .growth_report import REASON_LABELS, _pad, _pct

PCT_METRICS = {"achievement_rate", "time_share", "top_time_share", "shortage_rate"}
MODE_LABELS = {"fixed_activity": "고정 활동(같은 기록, 외생 공급)", "linked": "연결(해금·선택·투자 재실행)"}


def _n(x, d=1):
    if x is None:
        return "-"
    return f"{x:.{d}f}" if isinstance(x, float) else str(x)


def _lab(out, k):
    return ("기준 " if k == out["baseline"] else ("참조 " if k == "@reference" else "")) + f"{k} {out['labels'][k]}"


def format_compare(out):
    L = []
    sp = out["spec"]
    W = 2 + max(sum(2 if ord(ch) > 0x2E80 else 1 for ch in _lab(out, k)) for k in out["keys"])
    L.append(f"=== 비용·지급량 후보 비교: {sp['id']} — {sp.get('label', '')} ===")
    L.append("모든 수치는 검토용 가상 데이터입니다. 원작 수치가 아닙니다.")
    L.append(f"기준 팩: {sp['base'].get('pack') or 'packs/frontier_v1.json'} + 오버레이 {sp['base'].get('overlays', [])} · "
             f"기준 후보 {out['baseline']} · 실험 종류 {out['experiment_type']}")
    st = sp["settings"]
    L.append(f"정책(모든 후보 동일): 보상안 {st.get('plan')} · {st.get('priority')} · {st.get('timing')} · 보급 수령 "
             f"{'켬' if st.get('claims', True) else '끔'}. 목표 수치·기한·코호트는 기준과 고정(다르면 실행 거절).")
    L.append(f"표본: 후보·코호트·시드별 {out['runs_per_seed']}명 × 시드 {len(out['seeds'])}개({', '.join(map(str, out['seeds']))}) "
             f"= 후보·코호트별 {out['runs_per_seed'] * len(out['seeds'])}명. 관측: 누적 {out['horizon']}분까지.")
    carry = {co: c for co, c in out["carryover"].items() if c}
    L.append("기초 보유량(이월 잔고): " + ("; ".join(f"{out['cohort_labels'][co]} {c}" for co, c in carry.items()) or "없음(신규 계정)"))
    L.append("판정: 성장 달성률(기한 내 필수 투자 + 목표 수치 / 배정 전체)만 사용. 보스 클리어율은 쓰지 않음. "
             "성장 미달(사유별)과 관측 중단(추적 중단)은 따로 셈.")
    for w in out["warnings"]:
        L.append("주의: " + w)
    seen = set()
    for k, ws in out["validation_warnings"].items():
        for w in ws:
            if w not in seen:
                seen.add(w)
                L.append("검증 경고(허용됨): " + w)
    acc = out.get("acceptance")
    if acc:
        L.append(f"허용 기준 판정 요약: 합격 {', '.join(acc['passed']) or '없음'} · 판정 유보 {', '.join(acc['held']) or '없음'}"
                 + ("" if acc["complete"] else " · !! 요구한 모드·코호트 일부 미실행(맨 아래 「못 한 검사」 참고)"))
    L.append("")
    L.append("[후보]")
    for k in out["keys"]:
        ch = out["changes"].get(k) or {}
        parts = [*ch.get("overlays", []), *ch.get("sets", [])]
        L.append(f"  {_pad(_lab(out, k), W)} {'; '.join(parts) or '-'}")
    goals = out["goals"]
    for mode in out["modes"]:
        rows = out["results"][mode]
        L.append("")
        L.append(f"##### 모드: {MODE_LABELS[mode]} #####")
        if mode == "fixed_activity":
            L.append("기준 후보의 연결 실행 기록(콘텐츠·성공·회차·소요 분)을 모든 후보에 그대로 적용. 전투·시간 재추첨 없음. "
                     "공급은 고정된 활동의 부산물로만 들어온다(외생 공급).")
        L.append("")
        L.append("[성장 달성률 (기준 대비 %p)] " + " · ".join(f"{g} {out['goal_labels'][g]}" for g in goals))
        GW = 30 if any(r["goals"][g]["status"].get("censored", 0) for r in rows.values() for g in r["goals"]) else 18
        if GW > 18:
            L.append("관측 중단 표본이 있습니다: 달성률을 「확인된 달성 ~ 관측 중단을 모두 달성으로 칠 때」 범위로 표시합니다.")
        L.append(_pad("후보", W) + _pad("코호트", 12) + "".join(_pad(g, GW) for g in goals) + "마지막 목표 미달: 사유별 / 추적 중단")
        last = goals[-1]
        for k in out["keys"]:
            for co in out["cohorts"]:
                a = rows[f"{k}|{co}"]
                d = out["deltas"][f"{mode}|{k}|{co}"]
                cells = ""
                for g in goals:
                    if g not in a["goals"]:
                        cells += _pad("-", GW)
                        continue
                    dv = d[g]["vs_baseline"]
                    ga = a["goals"][g]
                    cz = ga["status"].get("censored", 0)
                    rate = _pct(ga["achievement_rate"]) + (f"~{_pct(ga['achievement_rate'] + cz / ga['population'])}" if cz else "")
                    cells += _pad(rate + (f" ({dv * 100:+.1f})" if dv is not None and k != out["baseline"] else ""), GW)
                stt = a["goals"].get(last, {}).get("status")
                reasons = " ".join(f"{REASON_LABELS[r]} {stt[r]}" for r in ("prereq_locked", "material_short", "withheld",
                                                                            "stat_short") if stt and stt[r]) if stt else "-"
                cens = stt["censored"] if stt else "-"
                L.append(_pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + cells + f"{reasons or '-'} / {cens}")
        L.append("")
        if any(r.get("campaign") for r in rows.values()):
            from .campaign_report import campaign_compare_lines
            L += campaign_compare_lines(out, mode, rows, W, lambda k: _lab(out, k))
        v2 = any("records" in r for r in rows.values())
        if v2 and "@reference" not in out["keys"]:
            L += _records_lines(out, mode, rows, W)
        else:
            L.append("[기존 목표 영향: T3 등 신규 성장 미도입(참조) 대비 %p]")
        for k in out["keys"] if not (v2 and "@reference" not in out["keys"]) else []:
            if k == "@reference":
                continue
            cells = []
            for co in out["cohorts"]:
                d = out["deltas"][f"{mode}|{k}|{co}"]
                cells.append(f"{out['cohort_labels'][co]} " + "/".join(
                    f"{g} {d[g]['vs_reference'] * 100:+.1f}" for g in goals if d[g]["vs_reference"] is not None))
            L.append("  " + _pad(_lab(out, k), W) + "  ".join(cells))
        L.append("")
        L.append("[목표 간 달성 간격 P50/P90 분 (둘 다 달성한 표본)]")
        for k in out["keys"]:
            cells = []
            for co in out["cohorts"]:
                gp = rows[f"{k}|{co}"]["goal_gaps"]
                key = list(gp)[-1] if gp else None
                if key:
                    cells.append(f"{out['cohort_labels'][co]} {key} {_n(gp[key]['p50'], 0)}/{_n(gp[key]['p90'], 0)}")
            L.append("  " + _pad(_lab(out, k), W) + "  ".join(cells))
        L.append("")
        focus = out["spec"].get("focus_contents", [])
        L.append("[파밍 집중도] 최다 콘텐츠(시간 비중) · 지정 콘텐츠 비중 · HHI(시간 비중 제곱합, 1=한 콘텐츠만)")
        for k in out["keys"]:
            cells = []
            for co in out["cohorts"]:
                c = rows[f"{k}|{co}"]["concentration"]
                fc = " ".join(f"{out['content_names'].get(x, x)} {_pct(v)}" for x, v in c["focus"].items())
                cells.append(f"{out['cohort_labels'][co]} {out['content_names'].get(c['top'], c['top'])} {_pct(c['top_share'])} · {fc} · {c['hhi']:.2f}")
            L.append("  " + _pad(_lab(out, k), W) + " | ".join(cells))
        curs = out["spec"].get("focus_currencies") or list(out["currency_names"])
        for cur in curs:
            L.append("")
            L.append(f"[재화 {cur} {out['currency_names'].get(cur, cur)}] 1인 평균(P10/P50/P90). 기초 = 이월 잔고, 기말 = {out['horizon']}분 시점. "
                     "부족 = 목표마다 그 기한 시점 잔액이 첫 미완료 투자의 비용에 모자란 확정 인원(관측 중단 제외). "
                     "기한이 다른 부족량은 더하지 않는다. 고유 = 어느 기한에서든 한 번이라도 부족했던 인원")
            L.append(_pad("후보", W) + _pad("코호트", 12) + _pad("기초", 7) + _pad("유입", 22) + _pad("지출", 22) + _pad("기말", 22) + "고유 부족 인원")
            for k in out["keys"]:
                for co in out["cohorts"]:
                    cs = rows[f"{k}|{co}"]["currency_stats"].get(cur)
                    if cs is None:
                        L.append(_pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + "(이 팩에 없는 재화)")
                        continue
                    q = lambda x: f"{_n(x['mean'], 2)} ({_n(x['p10'], 0)}/{_n(x['p50'], 0)}/{_n(x['p90'], 0)})"
                    L.append(_pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + _pad(_n(cs["opening"]["mean"], 1), 7) +
                             _pad(q(cs["inflow"]), 22) + _pad(q(cs["spend"]), 22) + _pad(q(cs["end"]), 22) +
                             f"{cs['short_unique_count']}")
            L.append("  목표·기한별 확정 부족 인원(부족량 평균, P50/P90) [관측 중단으로 미확정인 인원]:")
            for k in out["keys"]:
                for co in out["cohorts"]:
                    cs = rows[f"{k}|{co}"]["currency_stats"].get(cur)
                    if cs is None:
                        continue
                    cells = []
                    for gid, b in cs["short_by_goal"].items():
                        if not b["count"] and not b["censored_unconfirmed"]:
                            continue
                        dl = b["deadline"]
                        a = b["amount"]
                        cells.append(f"{gid}(≤{dl['value']}{'분' if dl['unit'] == 'play_minutes' else '회차'}) "
                                     f"{b['count']}명({_n(a['mean'], 2)}, {_n(a['p50'], 0)}/{_n(a['p90'], 0)})"
                                     + (f" [{b['censored_unconfirmed']}]" if b["censored_unconfirmed"] else ""))
                    if cells:
                        L.append("    " + _pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + "; ".join(cells))
            L.append("  지급처·사용처(코호트 평균, 1인 평균):")
            for k in out["keys"]:
                src, snk = {}, {}
                n = 0
                for co in out["cohorts"]:
                    cs = rows[f"{k}|{co}"]["currency_stats"].get(cur)
                    if cs is None:
                        continue
                    n += 1
                    for x, v in cs["sources"].items():
                        src[x] = src.get(x, 0) + v
                    for x, v in cs["sinks"].items():
                        snk[x] = snk.get(x, 0) + v
                if n:
                    L.append("    " + _pad(_lab(out, k), W) + "지급 " + (", ".join(f"{x} {v / n:.2f}" for x, v in src.items()) or "-") +
                             " | 사용 " + (", ".join(f"{x} {v / n:.2f}" for x, v in snk.items()) or "-"))
        if mode == "fixed_activity":
            L.append("")
            L.append("[해금 불일치 슬롯: 보상 없이 시간만 흐른 기록 슬롯]")
            for k in out["keys"]:
                cells = []
                for co in out["cohorts"]:
                    m = rows[f"{k}|{co}"]["mismatch"]
                    cells.append(f"{out['cohort_labels'][co]} {m['slots']}건({m['runs_affected']}명)")
                reasons = {}
                for co in out["cohorts"]:
                    for r, c in rows[f"{k}|{co}"]["mismatch"]["reasons"].items():
                        reasons[r] = reasons.get(r, 0) + c
                L.append("  " + _pad(_lab(out, k), W) + "  ".join(cells) +
                         ("  사유: " + "; ".join(f"{r} {c}건" for r, c in reasons.items()) if reasons else ""))
    acc = out.get("acceptance")
    if acc:
        L.append("")
        L.append(f"##### 허용 기준 {acc.get('id')} (모드 {', '.join(MODE_LABELS[m] for m in acc['modes'])}) #####")
        if acc.get("note"):
            L.append(acc["note"])
        for r in acc["rules"]:
            L.append(f"  - {r['id']}: {r.get('label', '')}" + (f" — {r['why']}" if r.get("why") else ""))
        L.append(f"실행한 모드: {', '.join(acc['run_modes'])} · 실행한 코호트: {', '.join(out['cohort_labels'][c] for c in acc['run_cohorts'])}")
        L.append("판정: 합격 = 요구한 모드·코호트·규칙을 모두 평가했고 모두 기준 안 · 탈락 = 하나라도 기준 밖 · "
                 "판정 유보 = 검사 누락·측정 불가·관측 중단 때문에 가능한 범위가 기준을 가로지름. 검사 0건은 합격이 아님.")
        if not acc["complete"]:
            L.append("!! 요구한 검사를 모두 실행하지 않았습니다. 이 실행의 합격 표시는 없으며, 누락 검사는 후보별로 아래에 표시합니다.")
        L.append("합격: " + (", ".join(acc["passed"]) if acc["passed"] else "없음") +
                 (" · 판정 유보: " + ", ".join(acc["held"]) if acc["held"] else ""))

        def fmt(f):
            if f.get("range") is None:
                return f"{out['cohort_labels'][f['cohort']]} 측정 불가"
            lo, hi = f["range"]
            delta = f["metric"].startswith("achievement_delta")
            pct = f["metric"] in PCT_METRICS
            one = lambda v: f"{v * 100:+.1f}%p" if delta else (f"{v * 100:.1f}%" if pct else _n(v, 1))
            txt = one(lo) if abs(hi - lo) < 1e-12 else f"{one(lo)}~{one(hi)}"
            return f"{out['cohort_labels'][f['cohort']]} {txt}" + (" (가로지름)" if f["state"] == "straddle" else "")

        def group(items):
            by = {}
            for f in items:
                by.setdefault(f"{f['rule']}[{f['mode']}]" if len(acc["modes"]) > 1 else f["rule"], []).append(fmt(f))
            return "; ".join(f"{r}({', '.join(xs)})" for r, xs in by.items())

        for k, v in acc["candidates"].items():
            head = f"  {_lab(out, k)}: "
            cnt = f" [검사 {v['evaluated']}/{v['required']}건]"
            if v["verdict"] == "pass":
                L.append(head + "합격" + cnt)
                continue
            if v["verdict"] == "fail":
                L.append(head + "탈락" + cnt + " — " + group(v["fails"]))
            else:
                L.append(head + "판정 유보" + cnt)
            if v["holds"]:
                L.append("      유보 사유: " + group(v["holds"]))
            if v["missing"]:
                miss = {}
                for m in v["missing"]:
                    miss.setdefault(m["why"], set()).add(m["rule"])
                L.append("      못 한 검사: " + "; ".join(f"{w} → {', '.join(sorted(rs))}" for w, rs in miss.items()))
    return "\n".join(L)


def _records_lines(out, mode, rows, W):
    """growth-pack/2: 목표별 첫 해금·첫 투자 가능·실제 투자 P50(기한 안 도달자), 장착, 확률 강화, 주기 상한."""
    L = ["[목표 단계 기록 P50 분: 첫 해금 / 첫 투자 가능 / 실제 투자 / 달성 (기한 안, 도달 비율)]"]
    f = lambda t: "-" if t["p50"] is None else f"{t['p50']:.0f}"
    for k in out["keys"]:
        for co in out["cohorts"]:
            a = rows[f"{k}|{co}"]
            cells = []
            for g in out["goals"]:
                t = a["goals"][g]["times"]
                cells.append(f"{g} {f(t['unlock'])}/{f(t['investable'])}/{f(t['invested'])}/{f(t['achieved'])}")
            L.append("  " + _pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + "  ".join(cells))
    L.append("")
    L.append("[확률 강화(시도 평균·실패율) · 주기 상한으로 못 받은 성공 수(평균) · 장비 첫 장착 P50]")
    for k in out["keys"]:
        for co in out["cohorts"]:
            rec = rows[f"{k}|{co}"].get("records", {})
            enh = ", ".join(f"{i} {e['attempts_mean']:.2f}회/{e['fail_rate'] * 100:.0f}%" for i, e in rec.get("enhance", {}).items())
            cap = ", ".join(f"{r} {v:.1f}" for r, v in rec.get("capped_mean", {}).items())
            eq = ", ".join(f"{g} {e['p50']:.0f}" for g, e in rec.get("equips", {}).items() if e["p50"] is not None)
            L.append("  " + _pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12)
                     + f"강화 {enh or '-'} | 상한 {cap or '-'} | 장착 {eq or '-'}")
    return L
