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
        L.append(_pad("후보", W) + _pad("코호트", 12) + "".join(_pad(g, 18) for g in goals) + "마지막 목표 미달: 사유별 / 추적 중단")
        last = goals[-1]
        for k in out["keys"]:
            for co in out["cohorts"]:
                a = rows[f"{k}|{co}"]
                d = out["deltas"][f"{mode}|{k}|{co}"]
                cells = ""
                for g in goals:
                    if g not in a["goals"]:
                        cells += _pad("-", 18)
                        continue
                    dv = d[g]["vs_baseline"]
                    cells += _pad(f"{_pct(a['goals'][g]['achievement_rate'])}" +
                                  (f" ({dv * 100:+.1f})" if dv is not None and k != out["baseline"] else ""), 18)
                stt = a["goals"].get(last, {}).get("status")
                reasons = " ".join(f"{REASON_LABELS[r]} {stt[r]}" for r in ("prereq_locked", "material_short", "withheld",
                                                                            "stat_short") if stt and stt[r]) if stt else "-"
                cens = stt["censored"] if stt else "-"
                L.append(_pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + cells + f"{reasons or '-'} / {cens}")
        L.append("")
        L.append("[기존 목표 영향: T3 등 신규 성장 미도입(참조) 대비 %p]")
        for k in out["keys"]:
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
                     "부족 = 목표 미달 시 첫 미완료 투자의 비용 대비 기한 시점 잔액이 모자란 인원·양")
            L.append(_pad("후보", W) + _pad("코호트", 12) + _pad("기초", 7) + _pad("유입", 22) + _pad("지출", 22) + _pad("기말", 22) + "부족 인원(부족량 평균)")
            for k in out["keys"]:
                for co in out["cohorts"]:
                    cs = rows[f"{k}|{co}"]["currency_stats"].get(cur)
                    if cs is None:
                        L.append(_pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + "(이 팩에 없는 재화)")
                        continue
                    q = lambda x: f"{_n(x['mean'], 2)} ({_n(x['p10'], 0)}/{_n(x['p50'], 0)}/{_n(x['p90'], 0)})"
                    L.append(_pad(_lab(out, k), W) + _pad(out["cohort_labels"][co], 12) + _pad(_n(cs["opening"]["mean"], 1), 7) +
                             _pad(q(cs["inflow"]), 22) + _pad(q(cs["spend"]), 22) + _pad(q(cs["end"]), 22) +
                             f"{cs['short_count']} ({_n(cs['short_amount']['mean'], 2)})")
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
        passed = [k for k, v in acc["candidates"].items() if v["pass"]]
        L.append("합격: " + (", ".join(passed) if passed else "없음"))
        for k, v in acc["candidates"].items():
            if v["pass"]:
                L.append(f"  {_lab(out, k)}: 합격")
                continue
            by = {}
            for f in v["fails"]:
                val = f["value"]
                pct = f["metric"] in PCT_METRICS
                s = "-" if val is None else (f"{val * 100:+.1f}%p" if f["metric"].startswith("achievement_delta")
                                             else f"{val * 100:.1f}%" if pct else _n(val, 1))
                by.setdefault(f["rule"], []).append(f"{out['cohort_labels'][f['cohort']]} {s}")
            L.append(f"  {_lab(out, k)}: 탈락 — " + "; ".join(f"{r}({', '.join(xs)})" for r, xs in by.items()))
    return "\n".join(L)
