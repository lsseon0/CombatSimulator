"""47차 실행 보고서(생성물): docs/47-heroes-econ/report.md

실험 원본(heroes_kr_econ_47.xlsx)의 기본 조건을 원본 실행 설정(표본 수·시드) 그대로 실행해
- 표 2: 핵심 재료별 공급처·소비처·초기 재고·누적 생산·누적 소비·최종 재고·부족 시점·적용 가정
- 표 3: 성장 시스템별 전체 단계·비용 확인 단계·실험 가능 단계·실제 투자 단계·정지 이유
- 조건별 결과: 실제 종료 시각·골드·대상별 평균 단계·기준 대비 효과(없으면 이유)
를 만든다. 손으로 고치지 않는다(생성기와 함께 관리). 실행: PYTHONPATH=. python tools/heroes47/report.py
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter, OrderedDict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim import econ as E, wbrun  # noqa: E402
from growthsim.workbook import compile_book, source_tables  # noqa: E402
from growthsim.xlsx import read_book  # noqa: E402

SRC = ROOT / "packs" / "workbook" / "heroes_kr_econ_47.xlsx"
STATUS = ROOT / "packs" / "workbook" / "heroes_kr_econ_47.status.json"
PLANNER = ROOT / "packs" / "workbook" / "heroes_kr_47_planner.xlsx"
OUT = ROOT / "docs" / "47-heroes-econ" / "report.md"
# 46차 열: 46차 최종 커밋(e8f5f6a)의 heroes_kr_90_115.xlsx를 그 커밋의 코드로 컴파일·기본 실행(표본 1)해 센 값.
# 이번 생성기가 다시 셀 수 없는 과거 판의 관측값이라 기록으로 둔다(47차 값은 아래에서 매번 다시 센다).
V46 = OrderedDict([
    ("전체 품목 수", "8"), ("웹 조회 가능한 품목 수", "8"), ("실제 생산되는 품목 수", "6(시작 보유 콘텐츠 지급 포함)"),
    ("실제 소비되는 품목 수", "6"), ("생산과 소비가 모두 발생한 품목 수", "6"),
    ("실제 플레이 가능한 콘텐츠 수", "3(시작 보유 가상 콘텐츠 1 포함)"), ("성장 시스템 수", "1"), ("성장 대상 수", "1"),
    ("성장 단계 수", "3"), ("실제 투자 가능한 성장 단계 수", "3"), ("교환 및 제작 경로 수", "0"), ("로드맵 행 수", "0"),
    ("보상 지급 규칙 수", "4"), ("보상 정책(허용 범위) 수", "0"), ("기본 실험 조건 수", "0")])
CORE = ("골드", "AP", "뉴에라의 강화석", "낙원의 강화석", "강화의 비약", "고급 강화의 비약", "봉인의 힘: 파편",
        "여명의 광석", "여명의 가죽", "여명의 옷감", "뉴에라의 광석", "뉴에라의 가죽", "뉴에라의 옷감")


def _f(x, d=0):
    if x is None:
        return "-"
    return f"{x:,.{d}f}"


def run_cond(T, combat, cond, run):
    pack, r, errs, _ = E.build(T, combat, cond, run)
    if errs:
        raise SystemExit(f"{cond['key']} 오류: {errs[:2]}")
    recs = [wbrun.run_sample(pack, r["cohorts"][0], r["orders"][0], r["seed"], i) for i in range(r["samples"])]
    return pack, recs


def main():
    data = SRC.read_bytes()
    combat = wbrun.combat_for(wbrun.read_info(data))
    eco = compile_book(data, combat)
    T = source_tables(data, combat)
    run = E.run_config(eco.get("economy"))
    conds = E.list_conditions(eco["economy"])
    status = json.loads(STATUS.read_text(encoding="utf-8"))
    packs, results = OrderedDict(), OrderedDict()
    # 조건은 서로 독립(같은 원본·같은 시드)이라 나눠 돌리고, 결과는 조건 순서로 모은다
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as ex:
        for c, (pk, rs) in zip(conds, ex.map(run_cond, *zip(*[(T, combat, c, run) for c in conds]))):
            packs[c["key"]], results[c["key"]] = pk, rs
    base = conds[0]["key"]
    pack, recs = packs[base], results[base]
    n = len(recs)
    names = {k: v.get("name", k) for k, v in pack["currencies"].items()}
    key_of = {v: k for k, v in names.items()}
    cname = {k: c["name"] for k, c in pack["contents"].items()}
    L = [f"# 47차 실행 보고서(생성물 · {SRC.name})", "",
         f"기준 조건 「{conds[0]['name']}」 · 표본 {n} · 시드 {run['seed']} · 하루 이용 유형 {run['cohorts'][0]} · "
         f"{run.get('days') or '-'}일. 값은 표본 평균(1인). 원장(거래)에서 다시 센 값이며 자동 조정·순위는 없다.", ""]
    ids = [E.identity(pack, r) for r in recs]
    # ---------------------------------------------------------------- 표 1 46차 대비
    rows_by = {}
    for r in status["rows"]:
        rows_by.setdefault(r["area"], []).append(r)

    def split(area, only_run):
        c = Counter(r["status"] for r in rows_by.get(area, []) if r["runnable"] or not only_run)
        return (str(c["official"]), f"{c['assumed'] + c['partial']}(일부 확인 {c['partial']})",
                str(c["needs_input"] + c["no_calc"]))

    made = lambda x: (x.get("received") or 0) + (x.get("ex_in") or 0) > 0  # noqa: E731
    used = lambda x: (x.get("spent") or 0) + (x.get("ex_out") or 0) + (x.get("other_out") or 0) > 0  # noqa: E731
    n_made = sum(1 for cur in pack["currencies"] if any(made(x.get(cur) or {}) for x in ids))
    n_used = sum(1 for cur in pack["currencies"] if any(used(x.get(cur) or {}) for x in ids))
    n_both = sum(1 for cur in pack["currencies"] if any(made(x.get(cur) or {}) for x in ids)
                 and any(used(x.get(cur) or {}) for x in ids))
    played = {k for r in recs for k, v in (r.get("suc") or {}).items() if v}
    eco_st0 = (eco.get("economy") or {}).get("stages") or {}
    invested = {k for r in recs for k in (r.get("inv") or {})}
    pb = read_book(PLANNER.read_bytes()).sheets["02 콘텐츠 로드맵"]
    pbr = sum(1 for row in range(5, pb.max_row() + 1) if getattr(pb.get(row, 3), "value", None))
    road = len(T["roadmap"])
    sm = status["summary"]
    dash = ("-", "-", "-")
    t1 = [("전체 품목 수", str(sm["품목"]["total"]), split("품목", False)),
          ("웹 조회 가능한 품목 수", f"{sm['품목']['total']}(자료 상태) · 실행 원본 {len(pack['currencies'])}", split("품목", True)),
          ("실제 생산되는 품목 수", str(n_made), dash), ("실제 소비되는 품목 수", str(n_used), dash),
          ("생산과 소비가 모두 발생한 품목 수", str(n_both), dash),
          ("실제 플레이 가능한 콘텐츠 수", f"{len(pack['contents'])}(기준 실행에서 실제 플레이 {len(played)})", split("콘텐츠", True)),
          ("성장 시스템 수", str(len((eco.get("economy") or {}).get("systems") or {})), dash),
          ("성장 대상 수", str(len((eco.get("economy") or {}).get("targets") or {})), dash),
          ("성장 단계 수", f"{sm['성장 단계']['total']}(공식 DB 전체) · 실행 원본 {len(eco_st0)}", split("성장 단계", False)),
          ("실제 투자 가능한 성장 단계 수", f"{sm['성장 단계']['runnable']}(기준 실행에서 실제 투자 {len(invested)})",
           split("성장 단계", True)),
          ("교환 및 제작 경로 수", f"{len(pack.get('conversions') or {})}(공식 DB 교환·제작 행 {sm['교환·제작']['total']})",
           split("교환·제작", True)),
          ("로드맵 행 수", f"{road}(실행 원본·웹 시간표) · 기획자용 엑셀 {pbr}(실제 도달 행 포함)", ("-", "레벨 구간 일수(가정 roadmap_days)", "-")),
          ("보상 지급 규칙 수", str(len(pack["reward_rules"])), dash),
          ("보상 정책(허용 범위) 수", str(len(T.get("pol_plans") or [])), dash), ("기본 실험 조건 수", str(len(conds)), dash)]
    L += ["## 표 1. 46차 대비", "",
          "공식 확인·가정 적용·미해결은 자료 상태 판정(packs/workbook/heroes_kr_econ_47.status.json) 기준이다. "
          "가정 적용 열의 괄호는 공식 값과 가정이 섞인 「일부 확인」 수, 미해결은 「추가 입력 필요」+「계산 불가」. "
          "공식 자료에서 추출한 행 수(DB 전체)와 실행 원본에서 실제로 작동하는 수를 나눠 적었다.", "",
          "| 항목 | 46차 | 47차 | 공식 확인 | 가정 적용 | 미해결 |", "|---|---|---|---:|---|---:|"]
    for name, v, (a, b, c) in t1:
        L.append(f"| {name} | {V46[name]} | {v} | {a} | {b} | {c} |")
    L.append("")
    # ---------------------------------------------------------------- 표 2 핵심 재료
    st = E.stalls({base: recs}, {base: pack})[base]
    short_t = {}
    for row in st:
        for s in row["short"]:
            if row["stall_since_median"] is not None:
                short_t[s["item"]] = min(short_t.get(s["item"], 1e18), row["stall_since_median"])
    sources, sinks = {}, {}
    for rid, r in pack["reward_rules"].items():
        for cur in r.get("grant", {}):
            sources.setdefault(cur, set()).add(cname.get(r["content"], r["content"]))
        for d in r.get("draws") or []:
            for cur in d.get("grant", {}):
                sources.setdefault(cur, set()).add(cname.get(r["content"], r["content"]) + "(확률)")
    for k, c in (pack.get("conversions") or {}).items():
        for cur in (c.get("outputs") or {}):
            sources.setdefault(cur, set()).add(c.get("name", k))
        for d in c.get("draws") or []:
            for cur in d.get("grant", {}):
                sources.setdefault(cur, set()).add(c.get("name", k) + "(확률)")
        for cur in (c.get("inputs") or {}):
            sinks.setdefault(cur, set()).add(c.get("name", k))
    systems = (eco.get("economy") or {}).get("systems") or {}
    for iid, inv in pack["investments"].items():
        sysname = (systems.get(inv.get("growth_system")) or {}).get("name") or inv.get("name")
        for cur in inv.get("cost", {}):
            sinks.setdefault(cur, set()).add(sysname)
    off_sinks = {}                      # 기준 조건에서 꺼 둔 성장의 소비처(없음과 구분)
    tsys = {k: t.get("system") for k, t in ((eco.get("economy") or {}).get("targets") or {}).items()}
    for c in T["costs"]:
        s = systems.get(tsys.get(c["growth"])) or {}
        if s.get("enabled") is False and c["qty"]:
            off_sinks.setdefault(c["item"], OrderedDict())[s["name"]] = 1

    def sink_text(cur):
        on, off = sorted(sinks.get(cur, [])), list(off_sinks.get(cur, []))
        txt = ", ".join(on[:3]) + (" 외" if len(on) > 3 else "")
        if off:
            txt += (" · " if txt else "기준에서는 없음 · ") + f"꺼 둔 성장 {len(off)}개({', '.join(off[:2])}{' 외' if len(off) > 2 else ''})"
        return txt or "없음"

    # 적용 가정: 원본 「가정적용위치」 표에서 이 품목의 수량·확률·횟수를 정하는 가정을 센다(손으로 적지 않음)
    aname = {a["key"]: a["name"] for a in T["assumptions"]}
    asm = {}
    gives = {}
    for rid, r in pack["reward_rules"].items():
        gives[rid] = set(r.get("grant", {})) | {c for d in r.get("draws") or [] for c in d.get("grant", {})}
    for x in T["assumption_links"]:
        its = {x["item"]} if x.get("item") else {x["target"]} if x["target"] in names else gives.get(x["target"], set())
        if x["var"] in ("지급 수량", "지급 확률", "확률 결과 횟수", "초기 보유", "변환 수량"):
            for i in its:
                asm.setdefault(i, OrderedDict())[aname[x["assume"]]] = 1
    L += ["## 표 2. 핵심 재료(기준 조건)", "",
          "| 품목 | 공급처 | 소비처 | 초기 재고 | 누적 생산 | 누적 소비 | 최종 재고 | 부족 발생 시점(분) | 적용 가정 |",
          "|---|---|---|---:|---:|---:|---:|---:|---|"]
    for nm in CORE:
        cur = key_of.get(nm)
        if cur is None:
            L.append(f"| {nm} | 원본에 없음 | - | - | - | - | - | - | - |")
            continue
        g = lambda f: sum((x.get(cur) or {}).get(f) or 0 for x in ids) / n  # noqa: E731
        prod = g("received") + g("ex_in")
        cons = g("spent") + g("ex_out") + g("other_out")
        L.append(f"| {nm} | {', '.join(sorted(sources.get(cur, []))[:4]) or '없음'}{' 외' if len(sources.get(cur, [])) > 4 else ''} | "
                 f"{sink_text(cur)} | "
                 f"{_f(g('opening'))} | {_f(prod, 1)} | {_f(cons, 1)} | {_f(g('closing'), 1)} | "
                 f"{_f(short_t.get(cur))} | {'; '.join(asm.get(cur, [])) or '없음(소요 분·보상 횟수 가정만 영향)'} |")
    # ---------------------------------------------------------------- 표 3 성장 시스템
    eco_st = (eco.get("economy") or {}).get("stages") or {}
    targets = (eco.get("economy") or {}).get("targets") or {}
    L += ["", "## 표 3. 성장 시스템(기준 조건 실행 기준)", "",
          "| 성장 시스템 | 기준 조건 | 전체 단계 | 비용 확인 단계(공식) | 실험 가능 단계 | 실제 투자 단계(평균 최종) | 성장 정지 이유 |",
          "|---|---|---:|---:|---:|---:|---|"]
    by_t = {r["target"]: r for r in st}
    for sk, s in systems.items():
        tks = [tk for tk, t in targets.items() if t.get("system") == sk]
        tot = sum(int(targets[tk].get("max") or 0) - int(targets[tk].get("start") or 0) for tk in tks)
        off = sum(1 for k, v in eco_st.items() if k.split("@")[0] in tks and v.get("status") == "official")
        exp = sum(1 for k in eco_st if k.split("@")[0] in tks)
        if s.get("enabled") is False:
            L.append(f"| {s.get('name')} | 꺼짐 | {tot} | {off} | {exp} | - | 기준 조건에서 끔(실험 조건으로 켬) |")
            continue
        rows = [by_t[tk] for tk in tks if tk in by_t]
        avg = sum(r["avg_stage"] for r in rows) / (len(rows) or 1)
        why = []
        for r in rows:
            top = max(r["status"].items(), key=lambda kv: kv[1])[0] if r["status"] else "-"
            sh = ", ".join(f"{x['item_name']} {x['share'] * 100:.0f}%" for x in r["short"][:3])
            why.append(f"{top}" + (f" · 부족: {sh}" if sh else "") + (f" · 정지 시작 {_f(r['stall_since_median'])}분" if r["stall_since_median"] else ""))
        L.append(f"| {s.get('name')} | 켜짐 | {tot} | {off} | {exp} | {_f(avg, 2)} | {' / '.join(why)} |")
    # ---------------------------------------------------------------- 조건별 결과
    eff = E.effects(conds, results, packs, base)
    gold = key_of.get("골드")
    L += ["", "## 조건별 결과(기준 대비, 자동 순위 없음)", "",
          "| 조건 | 바꾸는 것 | 실제 종료(분) | 골드 최종(평균) | 성장 대상 평균 최종 단계 | 기준 대비 |", "|---|---|---:|---:|---|---|"]
    for c in conds:
        rs, pk = results[c["key"]], packs[c["key"]]
        tg = E._new_targets(pk)
        stg = Counter()
        for r in rs:
            for tk, x in E._stage_at(r, tg, float("inf"), pk).items():
                stg[tg[tk].get("name", tk)] += x["stage"]
        end = sum(r["end"]["actual"] for r in rs) / len(rs)
        gl = sum((r.get("bal") or {}).get(gold, 0) for r in rs) / len(rs)
        e = eff.get(c["key"]) or {}
        diff = "기준" if c["key"] == base else ("달라짐" if e.get("changed") else "같음: " + " / ".join(e.get("why") or []))
        L.append(f"| {c['name']} | {c.get('desc') or ''} | {_f(end)} | {_f(gl)} | "
                 f"{', '.join(f'{k} {v / len(rs):.2f}' for k, v in stg.items())} | {diff} |")
    # ---------------------------------------------------------------- 자료 상태 요약
    L += ["", "## 자료 상태(공식 DB 전체)", "", "| 영역 | 전체 | 실행 가능 | " + " | ".join(status["labels"].values()) + " |",
          "|---|---:|---:|" + "---:|" * len(status["labels"])]
    for a, x in status["summary"].items():
        L.append(f"| {a} | {x['total']} | {x['runnable']} | " + " | ".join(str(x[k]) for k in status["labels"]) + " |")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"{OUT.name}: 조건 {len(conds)} · 표본 {n}")


if __name__ == "__main__":
    main()
