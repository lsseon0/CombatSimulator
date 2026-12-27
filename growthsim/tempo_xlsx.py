"""48차 첫 회차 결과 엑셀: 화면과 같은 칸 문서(tempo.cell_doc)를 표로 옮긴다. 계산하지 않는다(원본은 덮어쓰지 않는 별도 파일).

시트(51차 결과): 성장순서표 · 목표별수지 · 교환양쪽 · 규칙근거 · 입장능력치 · 구매가능시점 · 플레이테스트후보
시트: 실행정보 · 조건이력 · 챕터흐름 · 목표별결과 · 묶음 · 성장수준 · 원인 · 필요비용 · 챕터수지 · 계획시각수지 · 성장경험 · 전후비교 · 표본별시각 · 가정 · 실플레이질문
"""
from __future__ import annotations

from . import journey as J
from . import tempo as T
from .xlsx import SheetSpec, saved_stamp, write_book

H = "header"
PACE = {"fast": "빠름", "in": "범위 안", "slow": "지연", "miss": "미달", "unobs": "미관측", "unset": "미설정"}
JUDGE = {"ok": "충족", "miss": "미달", "hold": "판정 유보", None: "미설정"}
NEED = {"required": "필수", "optional": "선택"}


def r2(v, d=2):
    return round(v, d) if isinstance(v, float) else v


def q_text(t, k):
    """분위 시간 칸: 닿지 못하면 「기간 내 미도달」, 중도 관측 손실로 달라질 수 있으면 「판정 유보」를 붙인다."""
    if t[k] is None:
        return "기간 내 미도달" if not t["lost"] else f"기간 내 미도달(미관측 {t['lost']}명)"
    return f"{r2(t[k]):g} (판정 유보)" if t.get(k + "_held") else r2(t[k])


def mean_text(t):
    if t["mean"] is None:
        return "달성자 없음", 0
    return ("전체 평균" if t["full"] else f"달성자 평균 {t['achieved']}/{t['n']}"), r2(t["mean"])


def top_cause(c):
    w = c.get("why")
    if not w:
        return "미달 없음"
    t = w["top"][0]
    return f"{T.CAUSES[t['code']]}: {t['text']} ({t['n']}/{w['late']}명)"


def delay_text(c):
    d = c.get("delay")
    return None if not d else f"{d['n']}명 · P50 {r2(d['p50']):g}분 · P90 {r2(d['p90']):g}분 ({d['item_name']} ← {d['sink']})"


def value(v):
    return {"none": "미보유", "gone": "상위 교체"}.get(v, r2(v))


def export_xlsx(meta, cells, pairs):
    conds = {c["key"]: c["name"] for c in meta["conds"]}
    cohorts = {c["key"]: c["name"] for c in meta["cohorts"]}
    orders = {c["key"]: c["name"] for c in meta["orders"]}
    out = []

    def sheet(name, title, note, head, rows, widths=None):
        body = [[(title, "title")], [(note, "note")], [], [(h, H) for h in head]] + rows
        out.append(SheetSpec(name, body, widths=widths or {0: 22, 1: 20, 2: 26, 3: 20}, freeze=(5, 0)))

    def lab(k):
        return [conds[k[0]], cohorts[k[1]]]
    src = meta["source"]
    route = src.get("label") or src.get("name")
    info = [("원본", src.get("label") or src.get("name")), ("원본 파일", src.get("name")), ("원본 해시", src.get("sha")), ("엔진", meta["engine"]), ("계산 판", meta["calc"]),
            ("시드", meta["seed"]), ("표본 수(조건 × 유형마다)", meta["samples"]), ("전역 표본 번호", f"{meta['sample_ids'][0]}~{meta['sample_ids'][1]}"),
            ("실행 구분", "본 실행" if meta["main"] else "미리보기(1,000명 미만)"), ("관측 설정", f"{meta['days']}일" if meta.get("days") else f"{meta['minutes']:g}분"),
            ("조작 순서", ", ".join(orders.values())), ("재사용한 저장 표본", meta.get("reused")), ("총 표본", meta["total"]),
            ("기술적 중단", sum((meta.get("errors") or {}).values())), ("시작", meta.get("started")), ("끝", meta.get("finished")),
            ("가정 수", len(meta.get("assumptions") or [])),
            ("시간 단위", "누적 플레이 분 = 활동 소요 분의 합(대기 제외) · 접속 분 = 대기 포함 · 경과일 = 접속일 번호"),
            ("분모 N", "시작할 때 그 조건에 배정된 전체 표본. 챕터에 못 들어간 표본도 포함"),
            ("분위 시간", "누적 달성자 수가 ceil(q×N)에 처음 닿은 시각. 닿지 못하면 「기간 내 미도달」"),
            ("표본 짝", next((p["basis"] for p in pairs), "비교안 없음"))]
    info += [(f"행동 해시 · {conds.get(k, k)}", v) for k, v in (meta.get("behaviour") or {}).items()]
    sheet("실행정보", "첫 회차 성장 템포 · 실행 정보", "같은 원본 해시·조건·시드·표본 번호·엔진이면 같은 결과가 나온다", ["항목", "값"], [[a, b] for a, b in info], {0: 26, 1: 90})
    if meta.get("evidence") and cells and all("steps" in d["summary"] for _k, d in cells):       # 「규칙근거」 시트가 있는 원본만. 앞 차수 원본의 결과 엑셀은 시트 구성이 그대로다
        _steps(sheet, lab, route, cells, meta)
    rows = []
    for c in meta["conds"]:
        if c.get("parent"):
            rows.append([c["name"], "부모안", None, None, conds.get(c["parent"], c["parent"]), "이 조건은 부모안의 값을 모두 이어받고 아래 줄을 더 바꾼다"])
        if not c.get("changes"):
            rows.append([c["name"], "(바꾼 값 없음)", None, None, None, c.get("desc")])
        for x in c.get("changes") or []:
            rows.append([c["name"], x.get("desc") or x.get("var"), x.get("field"), _plain(x.get("before_name") or x.get("before")),
                         _plain(x.get("after_name") or x.get("after")), "수량 차이 없음(반올림 뒤 같은 값)" if x.get("before") == x.get("after") else c.get("desc")])
    sheet("조건이력", "실험 조건 · 바꾼 값", "조건마다 원본 사본에 적용한 값. 원본 엑셀은 그대로다", ["조건", "바꾼 것", "칸", "변경 전", "변경 후", "설명"], rows,
          {0: 24, 1: 52, 2: 14, 3: 12, 4: 12, 5: 50})
    rows = []
    for k, d in cells:
        for c in d["summary"]["chapters"]:
            t = c["time"]["play"]
            ml, mv = mean_text(t)
            rows.append(lab(k) + [c["act"], c["act_name"], c["name"], c["plan"], c["win_from"], c["win_to"], c["n"], c["entered"], c["exited"], ml, mv or None,
                                  q_text(t, "p50"), q_text(t, "p90"), q_text(t, "p95"), PACE[c["pace"]],
                                  None if t["p50"] is None or c["plan"] is None else r2(t["p50"] - c["plan"]), q_text(c["length"], "p50"), q_text(c["length"], "p90"),
                                  q_text(c["time"]["day"], "p50"), q_text(c["time"]["day"], "p90"), q_text(c["time"]["clock"], "p50"), c["exit_name"]])
    sheet("챕터흐름", "ACT·챕터별 실제 종료 시각", "실제 사건이 일어난 시각(누적 플레이 분). 구간 분은 표본마다 실제 진입부터 잰다",
          ["조건", "플레이 유형", "ACT", "ACT 이름", "챕터", "계획 누적 분", "허용 시작", "허용 끝", "시작 N", "진입", "종료", "평균 종류", "평균 분", "P50", "P90", "P95",
           "속도", "P50 − 계획", "구간 P50", "구간 P90", "경과일 P50", "경과일 P90", "접속 분 P50", "종료 이벤트"], rows, {0: 18, 1: 22, 3: 12, 4: 24, 11: 22, 23: 26})
    rows, vals, whys, chains = [], [], [], []
    for k, d in cells:
        ch = d["summary"]["chapters"]
        for c in d["summary"]["criteria"]:
            head = lab(k) + [ch[c["ch"]]["act_name"], ch[c["ch"]]["name"], c["name"], NEED[c["need"]]]
            if c.get("skip"):
                rows.append(head + [c["value"], c["unit"], c["plan"], None, None, None, c["skip"]] + [None] * 20 + [c["cell"], c["basis"]])
                continue
            t, st, ap = c["time"]["play"], c["state"], c.get("at_plan")
            ml, mv = mean_text(t)
            rows.append(head + [c["value"], c["unit"], c["plan"] if c["plan"] is not None else "미설정", c["rate"] if c["rate"] is not None else "미설정",
                                None if c["by_plan"] is None else r2(c["by_plan"] / c["n"], 4), JUDGE[c["judge"]["rate"]], ml, mv or None,
                                q_text(t, "p50"), q_text(t, "p90"), c["p90_max"] if c["p90_max"] is not None else "미설정", JUDGE[c["judge"]["p90"]],
                                q_text(t, "p95"), c["p95_max"] if c["p95_max"] is not None else "미설정", JUDGE[c["judge"]["p95"]],
                                None if t["p50"] is None or c["plan"] is None else r2(t["p50"] - c["plan"]), c["n"], st["in_time"], st["late"], st["cycle_end"], st["window"], st["tech"],
                                c["pre"], q_text(c["seg"], "p50"), q_text(c["seg"], "p90"), top_cause(c), delay_text(c), c["cell"], c["basis"]])
            for nm, x in (("계획 시각", ap), ("실제 챕터 종료", c["at_exit"])):
                if x:
                    vals.append(lab(k) + [ch[c["ch"]]["name"], c["name"], c["unit"], c["value"], nm, x["obs"], x["n"], r2(x["mean"]), value(x["p10"]), value(x["p50"]), value(x["p90"]),
                                          None if x["mean"] is None or c["value"] is None else r2(x["mean"] - c["value"]), x["hold"], x["none"], x["gone"],
                                          x.get("not_entered"), x.get("ended"), x.get("unobs")])
            w = c.get("why")
            for y in (w or {}).get("top") or []:
                whys.append(lab(k) + [ch[c["ch"]]["name"], c["name"], w["late"], T.CAUSES[y["code"]], y["text"], y["n"], r2(y["n"] / w["late"], 4)])
            for part, nm in (("entry", "챕터 진입"), ("plan", "계획 시각(미달자)")):
                x = (d["chain"].get(c["key"]) or {}).get(part)
                for it in (x or {}).get("items") or []:
                    chains.append(lab(k) + [ch[c["ch"]]["name"], c["name"], nm, x["n"], it["name"], r2(it["need"]), r2(it["have"]), r2(it["short"]), it["short_n"], r2(it["opt"]),
                                            " · ".join(f"{s['name']} {r2(s['mean']):g}" for s in it["in"]), " · ".join(f"{s['name']} {r2(s['mean']):g}" for s in it["out"])])
    sheet("목표별결과", "성장 기준 대비 결과", "평균은 전원 달성일 때만 전체 평균. 기한 내 달성률의 분모는 시작 배정 전체(N)",
          ["조건", "플레이 유형", "ACT", "챕터", "목표", "필수·선택", "기준 성장치", "단위", "목표 분", "목표 달성률", "기한 내 달성률", "달성률 판정", "평균 종류", "평균 분", "P50", "P90",
           "허용 P90", "P90 판정", "P95", "허용 P95", "P95 판정", "P50 − 목표", "N", "기한 내", "기한 뒤", "첫 회차 종료 미달", "관측 부족", "기술 중단", "선달성", "구간 P50", "구간 P90",
           "대표 원인(계획 시각 미달자)", "선택 투자로 늦어진 시간(추정)", "기준 엑셀 칸", "기준 근거"], rows, {0: 18, 1: 22, 2: 12, 3: 24, 4: 24, 12: 22, 31: 48, 32: 48, 33: 14, 34: 40})
    rows = []
    for k, d in cells:
        for c in d["summary"]["comps"]:
            t = c["time"]["play"]
            ml, mv = mean_text(t)
            rows.append(lab(k) + [d["summary"]["chapters"][c["ch"]]["name"], c["name"], len(c["members"]), c["plan"], None if c["by_plan"] is None else r2(c["by_plan"] / c["n"], 4),
                                  ml, mv or None, q_text(t, "p50"), q_text(t, "p90"), q_text(t, "p95"), JUDGE[c["judge"]["rate"]], JUDGE[c["judge"]["p90"]], JUDGE[c["judge"]["p95"]],
                                  c["hold"], c["n"]])
    sheet("묶음", "복수 필수 목표 · 같은 표본에서 동시에 충족한 첫 시각", "개별 목표 P90의 합이나 최댓값이 아니다",
          ["조건", "플레이 유형", "챕터", "묶음", "목표 수", "목표 분", "기한 내 달성률", "평균 종류", "평균 분", "P50", "P90", "P95", "달성률 판정", "P90 판정", "P95 판정", "계획 시각 동시 보유", "N"], rows)
    sheet("성장수준", "계획 시각 · 실제 챕터 종료 시점의 성장치", "평균은 보유자만. 미보유는 가장 낮은 값으로 줄 세운다. 상위 장비로 교체된 표본은 따로 센다",
          ["조건", "플레이 유형", "챕터", "목표", "단위", "기준", "시점", "관측 표본", "보유 표본", "평균", "P10", "P50", "P90", "평균 − 기준", "기준 이상 보유", "미보유", "상위 교체",
           "챕터 미진입", "이미 첫 회차 종료", "미관측"], vals)
    sheet("원인", "계획 시각 미달자의 다음 투자 조건", "한 표본에 여러 원인이 겹칠 수 있어 비율 합이 100%를 넘을 수 있다. 상관은 후보이고 확인은 한 값만 바꾼 재실행으로 한다",
          ["조건", "플레이 유형", "챕터", "목표", "미달자", "원인", "내용", "표본", "비율"], whys, {0: 18, 1: 22, 2: 24, 3: 24, 6: 46})
    sheet("필요비용", "필요 비용 → 당시 보유 → 부족 → 받은 곳 · 쓴 곳", "표본 평균. 챕터 진입 = 기준에 못 미친 채 들어온 표본, 받은 곳·쓴 곳은 그 뒤 달성할 때까지",
          ["조건", "플레이 유형", "챕터", "목표", "시점", "표본", "품목", "필요", "보유", "부족", "부족 표본", "선택 소비", "받은 곳", "쓴 곳"], chains, {0: 18, 1: 22, 2: 24, 3: 24, 6: 24, 12: 70, 13: 70})
    FL = ["received", "ex_in", "refund", "spent", "ex_out", "other_out", "expired"]
    rows, prow = [], []
    for k, d in cells:
        for i, x in sorted(d["ledger"].items(), key=lambda kv: int(kv[0])):
            for r in x["rows"]:
                rows.append(lab(k) + [d["summary"]["chapters"][int(i)]["name"], x["n"], r["name"], r2(r["opening"])] + [r2(r[f]) for f in FL] +
                            [r2(r["closing"]), "맞음" if r["check"] else "틀림", " · ".join(f"{s['name']} {r2(s['mean']):g}" for s in r["src"][:4]),
                             " · ".join(f"{s['name']} {r2(s['mean']):g}" for s in r["sink"][:4])])
        for x in d["plan_ledger"]:
            for r in x["rows"]:
                prow.append(lab(k) + [x["plan"], x["n"], r["name"], r2(r["opening"])] + [r2(r[f]) for f in FL] + [r2(r["closing"])])
    fh = ["기초", "직접 생산", "교환·개봉 유입", "조정·환급", "성장 소비", "교환 지출", "기타 소비", "만료·소실", "기말"]
    sheet("챕터수지", "실제 챕터 경계의 수지(진입 표본 평균)", "기초 + 직접 생산 + 교환 유입 + 조정 − 성장 소비 − 교환 지출 − 기타 − 만료 = 기말. 거래 하나는 한 챕터에만 들어간다",
          ["조건", "플레이 유형", "챕터", "진입 표본", "품목"] + fh + ["항등식(합계)", "주요 지급처", "주요 소비처"], rows, {0: 18, 1: 22, 2: 24, 4: 24, 15: 60, 16: 60})
    sheet("계획시각수지", "계획 시각까지의 누적 수지(그 분을 관측한 표본 평균)", "실제 챕터 수지와 다른 기준이다. 이미 첫 회차를 끝낸 표본은 넣지 않는다", ["조건", "플레이 유형", "계획 분", "관측 표본", "품목"] + fh, prow)
    rows = []
    for k, d in cells:
        for i, g in d["summary"]["growth"].items():
            ch = d["summary"]["chapters"]
            o = d["summary"]["over"].get(i) or {}
            rows.append(lab(k) + ["첫 회차 전체" if i == "all" else ch[int(i)]["name"], g["n"]] +
                        [g[x]["mean"] for x in ("moments", "steps", "direct", "swap", "free", "recover", "fail")] +
                        [g["first"]["p50"], g["gap"]["p50"], g["gap"]["p90"], g["gap"]["p95"], g["gap_day"]["p90"], g["zero"], g["repeat"], g["noreward"]["p90"], g["burst"]["p90"], g["use"],
                         None if not o.get("next_n") else r2(o["done"] / o["next_n"], 4), None if not o.get("next_n") else r2(o["paid"] / o["next_n"], 4),
                         " · ".join(f"{x['name']} {x['mean']:g}" for x in (o.get("idle") or [])[:4])])
    sheet("성장경험", "성장 시점·공백·반복·과속", "같은 시각에 여러 단계가 오르면 단계는 여럿, 성장 시점은 1회. 재미나 체감을 판정하지 않는다",
          ["조건", "플레이 유형", "구간", "표본", "성장 시점(평균)", "성장 단계(평균)", "직접 투자", "교체", "무료 보급", "복구", "강화 실패", "첫 성장까지 P50 분", "최장 공백 P50", "최장 공백 P90", "최장 공백 P95",
           "최장 공백 경과일 P90", "성장 0회 표본", "반복 파밍 비중", "연속 무보상 P90", "한 번에 오른 단계 P90", "다음 전투로 이어진 성장", "다음 챕터 필수 투자 선달성", "다음 챕터 비용 미리 보유",
           "쓸 곳 없는 재고(보유자 평균)"], rows, {0: 18, 1: 22, 2: 24, 23: 60})
    rows = []
    by = {c["key"]: c for c in (cells[0][1]["summary"]["criteria"] if cells else [])}
    chn = {c["key"]: c["name"] for c in (cells[0][1]["summary"]["chapters"] if cells else [])}
    cpn = {c["key"]: c["name"] for c in (cells[0][1]["summary"]["comps"] if cells else [])}
    for p in pairs:
        head = [conds[p["a"]], conds[p["b"]], cohorts[p["cohort"]]]
        rows.append(head + ["표본 짝", f"같은 거래로 끝난 표본 {p['identical']}/{p['pairs']}", p["pairs"], None, p["diverged"]["mean"] if p.get("diverged") else None,
                            p["diverged"]["p50"] if p.get("diverged") else None, None, None, None, None, None, None, None, None, None])
        for kind, xs, nm in (("챕터 종료", p["chapters"], chn), ("필수 묶음", p["comps"], cpn), ("목표", p["criteria"], None)):
            for x in xs:
                rows.append(head + [kind, nm.get(x["key"], x["key"]) if nm else (by.get(x["key"]) or {}).get("name", x["key"]), p["pairs"], x["both"], r2(x["mean"]), r2(x["p50"]),
                                    x["faster"], x["slower"], x["same"], x["only_a"], x["only_b"], x["neither"], r2(x.get("day")), x.get("day_faster"), x.get("day_slower")])
    sheet("전후비교", "같은 표본 짝의 차이(비교안 − 기준안, 분)", "평균·중앙 차이는 누적 플레이 분. 플레이 분이 늘어도 기다리던 날을 채워 놀면 경과일은 줄 수 있다. 표본 짝 줄의 평균·중앙 = 거래가 처음 갈라진 시각. 한쪽만 달성한 표본은 평균에 넣지 않고 수로 적는다",
          ["기준안", "비교안", "플레이 유형", "구분", "이름", "짝 수", "둘 다 달성", "평균 차이", "중앙 차이", "빨라짐", "늦어짐", "같음", "기준안만", "비교안만", "둘 다 미달", "경과일 평균 차이(일)", "경과일 빨라짐", "경과일 늦어짐"], rows, {0: 18, 1: 24, 2: 22, 4: 34})
    rows = []
    for k, d in cells:
        cr = d["summary"]["criteria"]
        for r in d["rows"]:
            if r.get("tech"):
                rows.append(lab(k) + [r["i"], "기술적 중단"])
                continue
            rows.append(lab(k) + [r["i"], "첫 회차 완료" if r["fin"] else "관측 종료", r["end"][0], r["end"][1], r["end"][2]] + [c[1][0] if c[1] else None for c in r["ch"]] +
                        [x["first"][0] if x["first"] else None for x in r["cr"]])
    c0 = cells[0][1]["summary"] if cells else {"chapters": [], "criteria": []}
    sheet("표본별시각", "표본별 실제 시각(누적 플레이 분)", "빈 칸 = 첫 회차가 끝날 때까지(또는 관측이 끝날 때까지) 이루지 못함",
          ["조건", "플레이 유형", "표본 번호", "끝", "종료 플레이 분", "종료 접속 분", "종료 경과일"] + [f"종료: {c['name']}" for c in c0["chapters"]] + [f"최초: {c['name']}" for c in c0["criteria"]], rows)
    sheet("가정", "원본의 기획 가정", "공개 자료에 없어 근거를 달아 둔 값. 공식 수치가 아니다. 원본 엑셀의 「가정」 표에서 고친다", ["가정", "기준 값", "단위"],
          [[a["name"], _plain(a["base"]), a["unit"]] for a in meta.get("assumptions") or []], {0: 60, 1: 30, 2: 10})
    rows = []
    for k, d in cells[:1]:
        for x in T.playtest(d["summary"]):
            for i, q in enumerate(x["questions"]):
                rows.append([x["name"] if i == 0 else None, x["gap_p90"] if i == 0 else None, x["repeat"] if i == 0 else None, q])
    sheet("실플레이질문", "실제 플레이 테스트에서 대조할 질문", "수치만으로 재미·체감을 판정하지 않는다. 공백이 긴 구간부터 확인한다", ["구간", "최장 공백 P90 분", "반복 파밍 비중", "질문"], rows, {0: 26, 1: 16, 2: 14, 3: 90})
    return write_book(out, title="첫 회차 성장 템포 결과", created=saved_stamp(meta.get("finished")))


def _steps(sheet, lab, route, cells, meta):
    """51차 성장 순서표와 그 근거 시트. 화면(steps·flow·fires)과 같은 문서를 옮긴다."""
    S0 = cells[0][1]["summary"]["steps"]
    rs = {k: v["name"] for k, v in S0["reasons"].items()}
    rs["none"] = "막힌 조건 없음"
    rows, flows, conv, gates, shop, play = [], [], [], [], [], []
    for k, d in cells:
        S, chs, fires = d["summary"]["steps"], d["summary"]["chapters"], d.get("fires") or {}
        for n, r in enumerate(S["rows"]):
            t = r["time"]["play"]
            ml, mv = mean_text(t)
            rep = max(r["rep"], key=lambda x: x[1], default=None)
            rows.append([route] + lab(k) + [r["no"], chs[r["ch"]]["name"], r["name"], r["cond"], r["plan"] if r["plan"] is not None else "미설정", r["n"],
                                            None if r["by_plan"] is None else r2(r["by_plan"] / r["n"], 4), ml, mv or None, q_text(t, "p50"), q_text(t, "p90"), q_text(t, "p95"),
                                            r["miss"], r["state"]["cycle_end"], r["state"]["window"], r["state"]["tech"], r2(r["since"]["p50"]), r2(r["since"]["p90"]), r["since"]["rev"],
                                            r2(r["gap"]["p50"]), r2(r["gap"]["p90"]), r2(r["gap"]["max"]), f"{rs[rep[0]]} {rep[1]}/{r['stalled']}명" if rep else "멈춘 구간 없음",
                                            " · ".join(f"{rs[a]} {b}" for a, b in r["multi"]), " · ".join(f"{x['text']} {x['n']}명" for x in r["texts"][:3]), r["cell"], q_text(r["time"]["day"], "p50"), q_text(r["time"]["day"], "p90")])
            f = d["flow"][n]
            for x in (f or {}).get("rows") or []:
                flows.append(lab(k) + [r["no"], r["name"], f["n"], x["name"]] + [r2(v) for v in x["v"]] + ["맞음" if not f["bad"] else "틀림"])
            for x in (f or {}).get("conv") or []:
                for side, ys in (("낸 것", x["pay"]), ("받은 것", x["get"])):
                    for y in ys or [{"name": "(재화 없음 · 상태만 바뀜)", "mean": None}]:
                        conv.append(lab(k) + [r["no"], r["name"], x["name"], f"{x['n']}/{f['n']}", side, y["name"], r2(y["mean"])])
        for g in S["gates"]:
            gates.append(lab(k) + [g["name"], " · ".join(f"{x['stat']} {x['min']:g}" for x in g["need"]), g["n"], g["blocked"], g["short"], g["opened"], r2(g["open"]["p50"]),
                                   r2(g["open"]["p90"]), r2(g["wait"]["p50"]), r2(g["wait"]["p90"])])
        for s in S["shop"]:
            shop.append(lab(k) + [s["name"], s["cur_name"], s["price"], s["n"], s["of"], r2(s["play"]["p50"]), r2(s["play"]["p90"]), r2(s["day"]["p50"]), (fires.get(s["key"]) or [0])[0]])
        for x in J.candidates(S):
            play.append(lab(k) + [x["kind_name"], x["name"], x.get("n"), r2(x["p50"]), r2(x["p90"]), r2(x["at"]), " · ".join(f"{rs[a]} {b}" for a, b in x["why"]), x["ask"]])
    sheet("성장순서표", "성장 순서표 · 한 행 = 성장 목표 하나(목표 분 순서)", "누적 플레이 분(대기 제외). 들어갈 수 있는 전투가 적으면 하루에 쌓이는 분이 줄어드니 빨라졌는지는 경과일과 함께 본다. 직전 이후 시간은 표본마다 뺀 뒤 줄 세운 값이다. " + S0["rule"],
          ["경로", "조건", "플레이 유형", "순서", "챕터", "목표", "성장 조건", "목표 분", "전체 N", "기한 내 달성률", "평균 종류", "평균 분", "P50", "P90", "P95", "미달", "첫 회차 종료 미달", "기간 끝 미달",
           "기술 오류", "직전 이후 P50", "직전 이후 P90", "순서 바뀜", "최장 무투자 P50", "최장 무투자 P90", "최장 무투자 최대", "대표 정체 이유", "겹친 이유 모두", "내용", "원본 칸", "경과일 P50", "경과일 P90"], rows,
          {0: 30, 1: 24, 2: 20, 4: 24, 5: 24, 6: 30, 10: 18, 25: 24, 26: 40, 27: 60, 28: 14})
    sheet("목표별수지", "직전 목표부터 이 목표까지의 품목별 수지(표본 평균)", "시작 재고 + 들어온 것 − 나간 것 = 기말 재고. 품목마다 단위가 달라 더하지 않는다",
          ["조건", "플레이 유형", "순서", "목표", "표본", "품목"] + list(J.COLS.values()) + ["항등식(모든 표본)"], flows, {0: 24, 1: 20, 3: 24, 5: 30})
    sheet("교환양쪽", "교환·상점·상자의 양쪽 거래(표본 평균)", "한 표본 = 이 구간에서 그 교환을 한 번이라도 한 표본", ["조건", "플레이 유형", "순서", "목표", "교환", "한 표본", "구분", "품목", "수량"], conv,
          {0: 24, 1: 20, 3: 24, 4: 44, 7: 34})
    sheet("입장능력치", "전투 입장 최소 능력치 · 막힘과 열림(누적 플레이 분)", "막힌 표본 = 다른 조건은 되었는데 능력치만 모자라 들어가지 못한 적이 있는 표본",
          ["조건", "플레이 유형", "전투", "필요 능력치", "표본", "막힌 표본", "부족(중앙)", "조건을 채운 표본", "채운 때 P50", "채운 때 P90", "막힌 뒤 P50", "막힌 뒤 P90"], gates, {0: 24, 1: 20, 2: 34, 3: 24})
    sheet("구매가능시점", "교환을 처음 살 수 있게 된 때", "잔고가 값에 처음 닿은 때다. 샀다는 뜻이 아니다(실제 거래한 표본은 마지막 열)",
          ["조건", "플레이 유형", "교환", "지불 품목", "값", "살 수 있던 표본", "전체", "플레이 분 P50", "플레이 분 P90", "경과일 P50", "실제 거래한 표본"], shop, {0: 24, 1: 20, 2: 44, 3: 18})
    ev = []
    for k, d in cells:
        for e in J.evidence_doc(meta.get("evidence"), d.get("fires") or {}, d["summary"]["n"]):
            ev.append(lab(k) + [e["key"], e["name"], e.get("route"), e.get("patch"), e.get("valid"), e.get("status_name"), e.get("value"), e.get("unit"), e.get("why"), e.get("url"), e.get("title"),
                                e.get("run_key"), e.get("test"), e["stage"], e["who"], e["of"], e["fired"], e.get("impact"), e["cell"]])
    if ev:
        sheet("규칙근거", "규칙 근거와 이 실행에서의 실제 발동", "발동 표본·줄 수가 빈 칸이면 거래로 세지 않는 규칙이다(시험으로 확인). 줄 수는 거래·판정 기록의 줄을 센 것이라, 여러 품목이 오간 교환 한 번은 여러 줄이다. 미확인 값은 빈칸과 사유로 둔다",
              ["조건", "플레이 유형", "규칙 키", "규칙", "적용 경로", "패치", "유효 기간", "근거 상태", "근거값", "단위", "빈칸·가정의 사유", "출처 URL", "표·문단 제목", "실행 키", "시험", "단계", "발동 표본", "전체",
               "발동한 기록 줄 수", "영향 범위", "원본 칸"], [[_plain(v) for v in r] for r in ev], {0: 24, 1: 20, 3: 40, 7: 16, 8: 30, 10: 44, 11: 46, 12: 30, 13: 30, 14: 40, 19: 40})
    sheet("플레이테스트후보", "직접 플레이해 확인할 구간", "오래 멈추거나 재료를 남겨 두는 자리만 고른다. 재미있다·없다를 판정하지 않는다",
          ["조건", "플레이 유형", "고른 이유", "목표", "보류 표본", "무투자 P50", "무투자 P90", "시작 분 P50", "대표 원인", "확인할 질문"], play, {0: 24, 1: 20, 3: 24, 8: 44, 9: 70})


def _plain(v):
    return v if v is None or isinstance(v, (int, float, str)) else str(v)
