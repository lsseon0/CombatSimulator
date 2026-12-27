"""공식 검산(47차 11절 A): 공식 확인값만으로 계산되는 것과 계산을 보류하는 것을 나눈다.

- 시간·횟수·미공개 수량이 필요 없는 계산만 한다: 단계별 기대 시도·기대 비용, +0부터의 누적 기대 비용(실패 결과 포함),
  콘텐츠 1회 공식 지급, 교환 비율, 확률표 1회 기대값.
- 실험 가정은 한 칸도 쓰지 않는다. 가정이 필요한 계산은 held에 이유와 필요한 입력을 남긴다.
- 누적 기대 비용: 단계 k의 기대 비용 E_k = C_k/p_k + (1−p_k)/p_k × (실패로 잃은 단계를 다시 올리는 기대 비용).
  유지 = 0, 1단계 하락 = E_(k−1), 초기화 = E_0+…+E_(k−1).
"""
from __future__ import annotations

from collections import OrderedDict

from growthsim.xlsx import SheetSpec, write_book

SOUL = "영혼을 되살린 상태"


def _mul(d, m):
    return OrderedDict((k, v * m) for k, v in d.items())


def _add(*ds):
    out = OrderedDict()
    for d in ds:
        for k, v in d.items():
            out[k] = out.get(k, 0) + v
    return out


def official_doc(b):
    q, rev = b.q, b.rev
    nm = {v: k for k, v in b.used.items()}
    cost = {}
    for aid, name, n in q("SELECT l.action_id, i.name, l.qty FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND "
                          "i.item_id=l.item_id WHERE l.rev_id=? AND l.status='OFFICIAL' AND l.qty>0 ORDER BY l.action_id, "
                          "l.doc_col", rev):
        cost.setdefault(aid, OrderedDict())[name] = n
    rate = {(f, bd, s): float(p) / 100 for f, bd, s, p in q(
        "SELECT family, band, stage_from, success_rate_pct FROM master_enhance_curves WHERE rev_id=? AND status='OFFICIAL'", rev)
        if p is not None}
    stages, chains = [], OrderedDict()
    for aid, kind, fam, lv, sf, st, fail in q(
            "SELECT action_id, kind, family, equipment_level, stage_from, stage_to, fail_result FROM growth_actions WHERE "
            "rev_id=? AND in_window=1 ORDER BY kind, family, equipment_level, stage_from", rev):
        c = OrderedDict()
        for k, v in cost.get(aid, {}).items():
            c[nm[b.stone_of(lv)] if k == "강화석(장비 레벨별)" else k] = v
        if kind == "enchant_restore":
            what, p, label = f"{lv}레벨 장비 인챈트 복원", 1.0, f"{lv}레벨 +{sf} 장비 인챈트 복원 1회"
        elif kind == "accessory_enhance":
            what, p = f"{lv}레벨 액세서리", rate.get(("accessory", f"{lv}레벨", sf))
            label = f"{what} +{sf}→+{st}"
        else:
            what, p = f"{lv}레벨 {'무기' if fam == 'weapon' else '방어구'}", rate.get((fam, "90레벨 이상", sf))
            label = f"{what} +{sf}→+{st}"
        row = {"action": aid, "what": what, "name": label, "to": st, "rate": p, "fail": fail or "단계 유지", "cost": c,
               "tries": None, "expected": None, "total": None, "hold": None}
        if not c or not p:
            row["hold"] = "비용 행 없음(공식 표 빈칸)" if not c else "성공 확률 행 없음"
        else:
            row["tries"] = round(1 / p, 6)
            row["expected"] = OrderedDict((k, round(v / p, 6)) for k, v in c.items())
        stages.append(row)
        if kind != "enchant_restore":
            chains.setdefault(what, []).append(row)
    for rows in chains.values():
        es, broken = [], None
        for r in rows:
            if broken is None and r["hold"]:
                broken = r["hold"]
            if broken is None and r["fail"] == SOUL and r["rate"] < 1:
                broken = f"실패 결과 '{SOUL}'의 단계 처리 미공개"
            if broken:
                r["total_hold"] = broken
                continue
            p, back = r["rate"], OrderedDict()
            if p < 1 and r["fail"] == "단계 하락" and es:
                back = es[-1]
            elif p < 1 and r["fail"] == "초기화":
                back = _add(*es)
            es.append(_add(_mul(r["cost"], 1 / p), _mul(back, (1 - p) / p)))
            r["total"] = OrderedDict((k, round(v, 4)) for k, v in _add(*es).items())
    # 콘텐츠 1회 공식 지급: 수량·확률·품목이 가정에 연결된 행은 뺀다
    asm = {x["target"] for x in b.links if x["var"] in ("지급 수량", "지급 확률", "지급 품목", "확률 결과 횟수")}
    cname = {c["key"]: c["name"] for c in b.T["contents"]}
    grants, draws = [], []
    for r in b.T["rewards"]:
        if r["item"] in nm and "엔진용" in b.extra_items.get(nm[r["item"]], ""):
            continue
        ds = (r.get("rule_extra") or {}).get("draws")
        if ds:
            exp = _add(*[_mul({nm[i]: n for i, n in d["grant"].items()}, d["p"]) for d in ds])
            draws.append({"name": f"{cname[r['source_key']]} — 채광 1회", "expected": {k: round(v, 6) for k, v in exp.items()},
                          "basis": r["basis"]})
        elif r["rule"] not in asm and r["qty"]:
            grants.append({"name": cname[r["source_key"]], "item": nm[r["item"]], "qty": r["qty"], "event": r["event"],
                           "basis": r["basis"].split(" · 하루")[0].split(" · 주간")[0]})
    lines = {}
    for ln in b.T["conv_lines"]:
        lines.setdefault(ln["conv"], []).append(ln)
    convs = []
    for c in b.T["conversions"]:
        if c["status"] == "assumed":
            continue
        ls = lines[c["key"]]
        f = lambda side: OrderedDict((nm[x["item"]], x["qty"]) for x in ls if x["side"] == side)  # noqa: E731
        convs.append({"name": c["name"], "in": f("in"), "out": f("out"), "basis": c["basis"],
                      "limit": [c["limit_count"], c["limit_period"]] if c["limit_count"] else None})
        dl = [x for x in ls if x["side"] == "draw"]
        if dl:
            exp = OrderedDict()
            for x in dl:
                exp[nm[x["item"]]] = round(exp.get(nm[x["item"]], 0) + x["qty"] * x["chance"], 6)
            draws.append({"name": c["name"], "expected": exp, "basis": c["basis"]})
    held = [{"what": w, "reason": r, "need": n} for w, r, n in (
        ("하루·주·30일 생산량과 재고 추이", "콘텐츠 소요 분과 115레벨 이하 레이드의 보상 횟수가 공개되지 않음", "콘텐츠별 1회 소요 분, 하루·주 보상 횟수"),
        ("성장 도달 시각·성장 정지 시점", "생산량 계산이 보류라 함께 보류", "위와 같음"),
        ("강화의 비약 수급", "90~115 획득처가 공식 자료에 없음(120레벨 보상 300개만 있음)", "획득처와 회당 수량"),
        ("낙원의 강화석 수급", "획득처가 공식 자료에 없음", "획득처와 회당 수량"),
        ("용사의 인장 하루 획득에 드는 전투 수", "하루 상한 20개만 공개, 회당 수량 미공개", "일일 제한 전투 1회 인장 수량"),
        ("뉴에라 재료 선택 상자의 내용", "상자는 공식 지급이지만 고르는 재료 수량이 미공개", "상자 1개에서 받는 수량"),
        ("레이드 전리품 수급", "공식 목록에 이름만 있고 수량·확률이 미공개", "전리품별 회당 수량·확률"),
        ("무기·방어구 고강화 누적 비용", f"실패 결과 '{SOUL}'에서 단계가 어떻게 되는지 미공개(단계별 1회 기대 비용은 계산함)", "실패 뒤 단계"),
        ("연마·인챈트·어빌리티·정령 합성의 능력치 효과", "능력치를 전투력·콘텐츠 난이도로 바꾸는 공식 자료가 없음", "능력치 효과 모델"))]
    ok = sum(1 for r in stages if r["expected"])
    return {"stages": stages, "grants": grants, "conversions": convs, "draws": draws, "held": held,
            "scope": {"단계별 기대 비용": [ok, len(stages)],
                      "+0부터 누적 기대 비용": [sum(1 for r in stages if r["total"]), sum(len(x) for x in chains.values())],
                      "콘텐츠 1회 공식 지급": [len(grants), len(grants)], "교환·개봉 비율": [len(convs), len(b.T["conversions"])],
                      "확률표 1회 기대값": [len(draws), len(draws)]}}


def _j(d):
    return " + ".join(f"{k} {v:,.4g}" if v < 1 else f"{k} {v:,.2f}".rstrip("0").rstrip(".") for k, v in (d or {}).items())


def official_book(doc, created=None):
    """공식 검산용 엑셀(읽기용). 실험 가정은 들어가지 않는다."""
    h = lambda xs: [(x, "header") for x in xs]  # noqa: E731
    top = lambda t, note: [[(t, "title")], [(note, "note")], []]  # noqa: E731
    items = list(OrderedDict((k, 1) for r in doc["stages"] for k in r["cost"]))
    sheets = [SheetSpec("01 계산 범위", top("마영전 KR 90~115 공식 검산(47차)", "공식 확인값만 쓴다. 실험 가정이 필요한 계산은 "
                                                                    "「06 계산 보류」에 이유와 필요한 입력을 적었다") +
                        [h(["계산", "계산 가능", "전체"])] + [[k, a, n] for k, (a, n) in doc["scope"].items()],
                        widths={0: 40, 1: 12, 2: 12})]
    rows = top("02 단계별 기대 비용", "기대 시도 = 1 ÷ 성공 확률, 기대 비용 = 1회 비용 ÷ 성공 확률(실패 때 잃는 단계는 03에서 다룬다)")
    rows.append(h(["단계", "성공 확률", "실패 결과", "기대 시도"] + [f"1회 {x}" for x in items] + [f"기대 {x}" for x in items] + ["보류 사유"]))
    for r in doc["stages"]:
        rows.append([r["name"], r["rate"], r["fail"], r["tries"]] + [r["cost"].get(x) for x in items] +
                    [(r["expected"] or {}).get(x) for x in items] + [r["hold"]])
    sheets.append(SheetSpec("02 단계별 기대 비용", rows, widths={0: 30, 2: 18}, freeze=(5, 1)))
    rows = top("03 누적 기대 비용", "+0에서 그 단계까지. 유지·1단계 하락·초기화를 모두 반영. 실패 뒤 단계가 미공개면 보류")
    rows.append(h(["대상", "도달 단계"] + items + ["보류 사유"]))
    for r in doc["stages"]:
        if r["total"] or r.get("total_hold"):
            rows.append([r["what"], r["to"]] + [(r["total"] or {}).get(x) for x in items] + [r.get("total_hold")])
    sheets.append(SheetSpec("03 누적 기대 비용", rows, widths={0: 22}, freeze=(5, 2)))
    rows = top("04 콘텐츠·교환", "1회 완수의 공식 지급과 공식 교환 비율(횟수·시간은 쓰지 않는다)") + [h(["구분", "이름", "넣는 것", "받는 것", "근거"])]
    rows += [["콘텐츠 1회", g["name"], "", f"{g['item']} {g['qty']:,}", g["basis"]] for g in doc["grants"]]
    rows += [["교환·개봉", c["name"], _j(c["in"]), _j(c["out"]), c["basis"]] for c in doc["conversions"]]
    sheets.append(SheetSpec("04 콘텐츠·교환", rows, widths={0: 12, 1: 44, 2: 34, 3: 40, 4: 60}))
    rows = top("05 확률표 기대값", "확률표 1회의 기대 수량(실행은 기대값이 아니라 실제로 뽑는다)") + [h(["확률표", "기대 수량", "근거"])]
    rows += [[d["name"], _j(d["expected"]), d["basis"]] for d in doc["draws"]]
    sheets.append(SheetSpec("05 확률표 기대값", rows, widths={0: 44, 1: 80, 2: 60}))
    rows = top("06 계산 보류", "공식 자료에 없는 값이 필요한 계산. 경제 실험에서는 가정으로 채워 볼 수 있다") + [h(["계산", "보류 이유", "필요한 입력"])]
    rows += [[x["what"], x["reason"], x["need"]] for x in doc["held"]]
    sheets.append(SheetSpec("06 계산 보류", rows, widths={0: 44, 1: 70, 2: 50}))
    return write_book(sheets, title="마영전 KR 90~115 공식 검산(47차)", created=created)
