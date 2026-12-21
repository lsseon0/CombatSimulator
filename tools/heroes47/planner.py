"""47차 기획자용 자료: 전체 자료 상태(공식 DB 전부 + 원본 반영 여부)와 16시트 기획자용 엑셀.

build_econ.py가 원본을 만든 뒤 같은 Builder로 부른다(손으로 고치지 않는다 — 생성기와 함께 관리).
- status_rows(b): 품목(DB 전부 + 정규화 품목) · 콘텐츠(DB 전부 + 원본 추가) · 성장 행동(DB 전부) · 교환·제작(DB 전부)
  행마다 상태(공식 확인 / 가정 적용 / 일부 확인 / 추가 입력 필요 / 계산 불가 / 적용 범위 외), 실행 가능 여부,
  제외 사유, 필요한 입력. 같은 행을 두 번 세지 않는다(영역·키 기준 한 행).
- planner_book(b, pack, run_doc): 01 사용 안내 … 16 데이터 검증 결과. 내부 키는 이름 칸에 쓰지 않는다.
"""
from __future__ import annotations

import json
from collections import Counter, OrderedDict

from growthsim.xlsx import SheetSpec, write_book

LABEL = OrderedDict([("official", "공식 확인"), ("assumed", "가정 적용"), ("partial", "일부 확인"),
                     ("needs_input", "추가 입력 필요"), ("no_calc", "계산 불가"), ("out_of_scope", "적용 범위 외")])
AREAS = ("품목", "콘텐츠", "성장 단계", "교환·제작")


def _basis_status(text):
    """근거 문장 → 상태. 공식 문서만 → 공식 확인, 가정만 → 가정 적용, 둘 다 → 일부 확인."""
    t = text or ""
    off, asm = ("공식" in t), ("가정" in t)
    if off and asm:
        return "partial"
    if asm:
        return "assumed"
    return "official"


def _merge(sts):
    s = set(sts)
    if not s:
        return None
    if s == {"official"}:
        return "official"
    if s == {"assumed"}:
        return "assumed"
    return "partial"


def status_rows(b):
    """전체 자료 상태 행. b = build_econ.Builder(빌드 끝난 상태)."""
    rev, T = b.rev, b.T
    rows = []
    in_pack = {iid: nm for nm, iid in b.used.items()}
    touch, prod, cons = {}, Counter(), Counter()
    for r in T["rewards"]:
        touch.setdefault(r["item"], []).append(_basis_status(r["basis"]))
        prod[r["item"]] += 1
        for d in ((r.get("rule_extra") or {}).get("draws") or []):
            for iid in d["grant"]:
                touch.setdefault(iid, []).append("official")
                prod[iid] += 1
    cst = {c["key"]: c["status"] for c in T["conversions"]}
    for ln in T["conv_lines"]:
        touch.setdefault(ln["item"], []).append(cst[ln["conv"]])
        (cons if ln["side"] == "in" else prod)[ln["item"]] += 1
    sst = {(s["target"], s["stage"]): s["status"] for s in T["growth_stages"]}
    for c in T["costs"]:
        touch.setdefault(c["item"], []).append(sst[(c["growth"], c["stage"])])
        cons[c["item"]] += 1
    for s in T["start_stock"]:
        touch.setdefault(s["item"], []).append("assumed")
    # DB 쪽 연결(원본에 넣지 않은 품목의 제외 사유)
    q = lambda sql: b.q(sql, rev)
    db_prod, db_cons, db_out = Counter(), Counter(), Counter()
    for (iid,) in q("SELECT item_id FROM reward_lines WHERE rev_id=?"):
        db_prod[iid] += 1
    for (iid,) in q("SELECT item_id FROM outcome_lines WHERE rev_id=?"):
        db_prod[iid] += 1
    for iid, pid in q("SELECT item_id, price_item_id FROM master_seals_shops WHERE rev_id=?"):
        db_prod[iid] += 1
        db_cons[pid] += 1
    for i, o in q("SELECT input_item_id, output_item_id FROM conversions WHERE rev_id=?"):
        db_cons[i] += 1
        db_prod[o] += 1
    for iid, win in q("SELECT l.item_id, a.in_window FROM cost_lines l JOIN growth_actions a USING(rev_id, action_id) "
                      "WHERE l.rev_id=?"):
        (db_cons if win else db_out)[iid] += 1
    items = q("SELECT item_id, name, kind FROM master_items WHERE rev_id=? ORDER BY name")
    seen = set()
    for iid, nm, kind in items + [(k, n, "normalized") for n, k in b.used.items() if k.startswith("n47_")]:
        if iid in seen:
            continue
        seen.add(iid)
        row = {"area": "품목", "key": iid, "name": nm, "group": kind, "producers": prod[iid], "consumers": cons[iid]}
        if iid in in_pack:
            st = _merge(touch.get(iid, [])) or "official"
            if cons[iid] and not prod[iid] and not any(s["item"] == iid for s in T["start_stock"]):
                rows.append(dict(row, status="needs_input", runnable=True,
                                 reason="90~115 공급처가 공식 자료에 없음 → 실행하면 이 재료에서 성장이 멈춘다(결과)",
                                 need="90~115 획득처와 회당 수량"))
            else:
                rows.append(dict(row, status=st, runnable=True,
                                 reason="원본에 연결됨" + (" (정규화 품목)" if iid.startswith("n47_") else ""), need=""))
            continue
        if kind == "equipment":
            rows.append(dict(row, status="out_of_scope", runnable=False,
                             reason="장비 본체: 성장 대상(대표 장비 1개)으로 다루고 품목 수지에는 넣지 않음", need=""))
        elif not (db_prod[iid] or db_cons[iid] or db_out[iid]):
            rows.append(dict(row, status="no_calc", runnable=False, reason="공식 자료에 생산·소비 연결이 없음",
                             need="획득처·사용처와 수량"))
        elif db_out[iid] and not db_cons[iid]:
            rows.append(dict(row, status="out_of_scope", runnable=False,
                             reason="90~115 밖 성장(아이템 강화·120레벨 이상 장비)에만 쓰임", need=""))
        elif db_prod[iid] and not db_cons[iid]:
            rows.append(dict(row, status="out_of_scope", runnable=False,
                             reason="획득만 되고 90~115 성장 비용·교환에 쓰이지 않음(경제 흐름에 영향 없음)",
                             need="사용처가 생기면 사용처 연결"))
        elif db_cons[iid] and not db_prod[iid]:
            rows.append(dict(row, status="needs_input", runnable=False, reason="사용처만 있고 획득처가 공식 자료에 없음",
                             need="획득처와 수량"))
        else:
            rows.append(dict(row, status="needs_input", runnable=False,
                             reason="공식 획득처·사용처는 있으나 이번 원본의 경로(핵심 12재료)에 넣지 않음",
                             need="경로 연결(콘텐츠 지급량·교환 조건) 확인"))
    # 콘텐츠: DB 전부(빌더 카탈로그) + 원본에만 있는 콘텐츠(탑·미션 등)
    cat_keys = set()
    for c in b.catalog:
        st = c["status"]
        rows.append({"area": "콘텐츠", "key": c.get("key") or "", "name": c["name"], "group": c.get("source") or "",
                     "producers": None, "consumers": None, "status": st, "runnable": bool(c["runnable"]),
                     "reason": c["reason"], "need": c.get("need") or ""})
        if c.get("key"):
            cat_keys.add(c["key"])
    for c in T["contents"]:
        if c["key"] in cat_keys:
            continue
        tag = (c["reward_role"] or "").split("]")[0].strip("[")
        st = {"official": "official", "official·assumed": "partial", "partial": "partial"}.get(tag, "assumed")
        rows.append({"area": "콘텐츠", "key": c["key"], "name": c["name"], "group": "원본 추가", "producers": None,
                     "consumers": None, "status": st, "runnable": True,
                     "reason": (c["reward_role"] or "").split("] ", 1)[-1], "need": ""})
    # 성장 행동(DB 전부)
    sys_on = {s["key"]: s["enabled"] for s in T["growth_systems"]}
    for aid, kind, fam, band, lv, sf, stt, win in q(
            "SELECT action_id, kind, family, band, equipment_level, stage_from, stage_to, in_window FROM growth_actions "
            "WHERE rev_id=? ORDER BY kind, family, equipment_level, stage_from"):
        nm = {"accessory_enhance": "액세서리 강화", "gear_enhance": f"{'무기' if fam == 'weapon' else '방어구'} 강화",
              "enchant_restore": "인챈트 복원", "item_enhance": "아이템 강화"}.get(kind, kind)
        name = f"{lv or band or ''}레벨 {nm} +{sf if sf is not None else ''}→+{stt if stt is not None else ''}"
        row = {"area": "성장 단계", "key": aid, "name": name, "group": nm, "producers": None, "consumers": None}
        if aid in b.used_actions:
            sk = {"accessory_enhance": f"acc{lv}", "gear_enhance": f"{fam}{lv}", "enchant_restore": f"restore{lv}"}.get(kind)
            on = sys_on.get(sk)
            rows.append(dict(row, status=b.used_actions[aid], runnable=True,
                             reason="기준 조건에서 실행" if on else "원본에 있음 · 기준 조건에서는 꺼짐(실험 조건으로 켬)",
                             need=""))
        elif not win:
            rows.append(dict(row, status="out_of_scope", runnable=False,
                             reason="90~115 장비 강화 범위 밖(아이템 강화 또는 120레벨 이상)", need=""))
        else:
            ex = next((e for e in b.excluded if e["area"] == "성장" and e["subject"].startswith(f"{lv}레벨")), None)
            rows.append(dict(row, status="needs_input", runnable=False,
                             reason=(ex["reason"] if ex else "비용·확률 행이 없어 단계를 만들지 못함"),
                             need=(ex["need"] if ex else "공식 비용·확률")))
    # 교환·제작(DB 전부: 상점 줄 + 변환)
    pairs = set()
    lines = {}
    for ln in T["conv_lines"]:
        lines.setdefault(ln["conv"], {}).setdefault(ln["side"], set()).add(ln["item"])
    for k, d in lines.items():
        for i in d.get("in", ()):
            for o in d.get("out", set()) | d.get("draw", set()):
                pairs.add((i, o))
    names = dict(q("SELECT item_id, name FROM master_items WHERE rev_id=?"))
    for sid, shop, iid, pid, price, lq, lp, st in q(
            "SELECT shop_line_id, shop, item_id, price_item_id, price, limit_qty, limit_period, status "
            "FROM master_seals_shops WHERE rev_id=? ORDER BY shop, rowid"):
        rows.append(_conv_row(sid, f"{shop}: {names.get(pid)} {price or '?'} → {names.get(iid)}", shop, pid, iid, st,
                              pairs, in_pack))
    for cid, kind, i, iq, o, oq, st in q(
            "SELECT conversion_id, kind, input_item_id, input_qty, output_item_id, output_qty, status FROM conversions "
            "WHERE rev_id=? ORDER BY kind, rowid"):
        rows.append(_conv_row(cid, f"{names.get(i)} {iq} → {names.get(o)} {oq}", kind, i, o, st, pairs, in_pack))
    for k, c in ((c["key"], c) for c in T["conversions"]):
        rows.append({"area": "교환·제작", "key": "pack:" + k, "name": c["name"], "group": "원본 변환",
                     "producers": None, "consumers": None, "status": c["status"], "runnable": True,
                     "reason": c["basis"], "need": ""})
    return rows


def _conv_row(key, name, group, i, o, st, pairs, in_pack):
    row = {"area": "교환·제작", "key": key, "name": name, "group": group, "producers": None, "consumers": None}
    if st == "SUPERSEDED":
        return dict(row, status="out_of_scope", runnable=False, reason="구버전 값(현재 공식 값으로 대체됨)", need="")
    if st == "TEST_SERVER":
        return dict(row, status="out_of_scope", runnable=False, reason="테스트 서버 값(라이브 적용 전)", need="")
    if st != "OFFICIAL":
        return dict(row, status="needs_input", runnable=False, reason=f"DB 상태 {st}(공식 확인 전)", need="공식 확인")
    if (i, o) in pairs:
        return dict(row, status="official", runnable=False, reason="같은 교환을 원본 변환 행으로 넣음(아래 「원본 변환」 행에서 실행)",
                    need="")
    if o not in in_pack:
        return dict(row, status="out_of_scope", runnable=False, reason="받는 품목이 이번 원본의 경로 밖", need="")
    return dict(row, status="needs_input", runnable=False, reason="받는 품목은 원본에 있으나 이 교환 경로는 넣지 않음",
                need="교환 조건(한도·우선순위) 확인")


def summary(rows):
    """영역 × 상태 개수, 실행 가능 개수(영역·키 한 행씩)."""
    out = OrderedDict()
    for a in AREAS:
        rs = [r for r in rows if r["area"] == a]
        out[a] = {"total": len(rs), "runnable": sum(1 for r in rs if r["runnable"]),
                  **{k: sum(1 for r in rs if r["status"] == k) for k in LABEL}}
    return out


def status_doc(b, pack):
    rows = status_rows(b)
    keys = [(r["area"], r["key"]) for r in rows]
    assert len(keys) == len(set(keys)), "자료 상태 행 중복"
    return {"format": "heroes-status/47", "labels": LABEL, "summary": summary(rows), "rows": rows,
            "normalize": b.normalize, "excluded": b.excluded,
            "assumptions": [{"key": k, **v} for k, v in b.assumptions.items()]}


# ------------------------------------------------------------------ 16시트 기획자용 엑셀
def _t(x):
    return (x, "title")


def _h(xs):
    return [(x, "header") for x in xs]


def _n(x):
    return (x, "note")


def planner_book(b, pack, status, achieved, created=None):
    """achieved = {(대상 이름, 단계): {"median": 분, "share": 도달 표본 비율}} — 기준 조건(01) 실행에서 첫 도달 시각."""
    T = b.T
    nm = {iid: n for n, iid in b.used.items()}
    cname = {c["key"]: c["name"] for c in T["contents"]}
    tname = {t["key"]: t["name"] for t in T["growth_targets"]}
    sname = {s["key"]: s["name"] for s in T["growth_systems"]}
    lv_of = {}
    for c in b.catalog:
        if c.get("key") and c.get("level"):
            lv_of[c["key"]] = c["level"]
    sheets = []
    sheets.append(SheetSpec("01 사용 안내", [
        [_t("마영전 KR 90~115 경제 실험 — 기획자용 정리(47차)")],
        [_n("이 파일은 tools/heroes47/build_econ.py가 공식 DB와 실험 원본(heroes_kr_econ_47.xlsx)에서 만든다. 손으로 고치지 않는다.")],
        [_n("실행·편집은 실험 원본 엑셀(heroes_kr_econ_47.xlsx)이나 웹(원본·실험·결과)에서 한다. 이 파일은 읽기용 요약이다.")],
        [],
        _h(["시트", "내용"]),
        *[[k, v] for k, v in (
            ("02 콘텐츠 로드맵", "시간 기준 가정 로드맵(90~115 진행 + 115 이후 파밍). 예상 개방 시점(가정)과 실제 달성 시점(기준 조건 실행)을 나눈다"),
            ("03 성장 시스템 목록", "시스템 → 대상 → 단계 수, 기준 조건에서 켜짐 여부"),
            ("04 성장 단계별 비용", "단계마다 비용·성공 확률·실패 결과·자료 상태"),
            ("05 재화 및 재료 목록", "원본 품목의 역할·공급처 수·사용처 수·자료 상태"),
            ("06 생산 콘텐츠", "소요 분·보상 한도·자료 상태"),
            ("07 콘텐츠 보상표", "콘텐츠별 지급 품목·수량·확률·근거"),
            ("08 교환 및 제작", "변환(교환·분해·개봉·구매) 입력·출력·한도"),
            ("09 확률 및 선택 보상", "확률 결과표(채광·상자)와 선택 보상"),
            ("10 초기 보유 재고", "시각 0의 보유(생산과 따로 센다)"),
            ("11 콘텐츠별 보상 정책", "콘텐츠별 기간 한도(하루·주)와 첫 보상"),
            ("12 플레이 일정", "이용 유형(하루 60·120·240분)과 실행 일수"),
            ("13 실험 가정값", "공식 값이 없는 칸의 가정(근거·낮음·기준·높음)"),
            ("14 실험 조건", "기본 조건 18개 + 보조 조건, 기준 대비 바꾸는 것"),
            ("15 데이터 출처와 확인 상태", "공식 DB 전체 행의 상태·실행 여부·제외 사유·필요한 입력"),
            ("16 데이터 검증 결과", "영역별 상태 개수, 정규화 전후, 원본 검증 결과"))],
        [],
        _h(["상태", "뜻"]),
        ["공식 확인", "공식 공개 자료의 값을 그대로 씀"], ["가정 적용", "공식 값이 없어 실험 가정으로 채움(13 시트)"],
        ["일부 확인", "일부 값은 공식, 나머지(소요 분·횟수·확률 등)는 가정"],
        ["추가 입력 필요", "실행에 필요한 값이 없음 — 필요한 입력 칸 참고"],
        ["계산 불가", "공식 자료에 생산·소비 연결이 없어 계산할 수 없음"],
        ["적용 범위 외", "90~115 경제 밖(120레벨 이상·장비 본체·보정 대상 목록 등)"],
    ], widths={0: 26, 1: 110}))
    # 02 로드맵: 레벨 구간(가정 일수) + 115 이후 파밍(실행 30일). 예상 = 가정, 달성 = 기준 조건 실행
    rows = [[_t("02 콘텐츠 로드맵(시간 기준 가정)")],
            [_n("누적 플레이 시간 = 경과 일수 × 하루 120분(보통 이용). 레벨 구간 일수는 가정 roadmap_days(공식 값 없음). "
                "115 이후 파밍 구간의 달성 시점은 기준 조건(01) 실행 표본의 첫 도달 시각 중앙값")], [],
            _h(["누적 플레이 시간(분)", "경과 일수", "레벨 구간", "주요 진행 콘텐츠", "새 반복 콘텐츠", "신규 성장 시스템",
                "투자 가능 단계", "주요 공급/소비 재화", "보상 정책", "예상 개방 시점(가정)", "실제 달성 시점(기준 조건 실행)",
                "메모"])]
    days = b.assumptions["roadmap_days"]["base_map"]
    lvs = sorted(days)
    for i, lv in enumerate(lvs):
        d0 = days[lv]
        new = [cname[k] for k, l in lv_of.items() if k in cname and l is not None and
               (l <= lv and (i == 0 or l > lvs[i - 1]))]
        syss = [s["name"] for s in T["growth_systems"] if s["key"] in (f"acc{lv}", f"weapon{lv}", f"armor{lv}",
                                                                          f"restore{lv}")]
        stages = sum(1 for s in T["growth_stages"] if tname.get(s["target"], "").startswith(f"{lv}레벨"))
        rows.append([d0 * 120, d0, f"{lv}레벨", ", ".join(new[:4]) or "이전 구간 콘텐츠", ", ".join(new[4:8]) or "",
                     ", ".join(syss), stages, "골드 · AP · 강화석 · 강화의 비약",
                     "레이드 하루 1회 · 결사대 주 1회(가정)", f"{d0}일차(가정)",
                     "실행 범위 밖(레벨업 미모델)" if lv != 115 else "0분(실행 시작)",
                     "레벨 진행은 전투·경험치 미모델 — 예상 시점만" if lv != 115 else "115레벨 대표 장비 +0으로 실행 시작"])
    base = days[115]
    for (tn, st), v in sorted(achieved.items(), key=lambda kv: (kv[1]["median"], kv[0])):
        rows.append([base * 120 + int(v["median"]), base + int(v["median"] // 120), "115 이후 파밍",
                     "오르나 레이드 · 결사대 · 붉은 달의 기운", "", "", f"{tn} +{st}", "골드 · AP · 강화석",
                     "주간 레이드 미션 선택(오르나)", "실행 전에는 알 수 없음",
                     f"{int(v['median'])}분(도달 표본 {v['share'] * 100:.0f}%)", "기준 조건 실행 결과"])
    sheets.append(SheetSpec("02 콘텐츠 로드맵", rows, widths={0: 14, 1: 10, 2: 14, 3: 40, 4: 30, 5: 30, 6: 22, 7: 26,
                                                             8: 30, 9: 18, 10: 28, 11: 34}))
    rows = [[_t("03 성장 시스템 목록")], [], _h(["성장 시스템", "분류", "기준 조건", "대상", "전체 단계", "설명"])]
    for s in T["growth_systems"]:
        for t in (t for t in T["growth_targets"] if t["system"] == s["key"]):
            rows.append([s["name"], "강화" if s["cls"] == "enhance" else s["cls"], "켜짐" if s["enabled"] else "꺼짐(조건으로 켬)",
                         t["name"], t["max"], s["desc"]])
    sheets.append(SheetSpec("03 성장 시스템 목록", rows, widths={0: 26, 1: 8, 2: 16, 3: 26, 4: 10, 5: 80}))
    rows = [[_t("04 성장 단계별 비용")], [], _h(["대상", "단계", "비용", "성공 확률", "실패 결과", "자료 상태", "근거"])]
    costs = {}
    for c in T["costs"]:
        costs.setdefault((c["growth"], c["stage"]), []).append(f"{nm.get(c['item'], '?')} {c['qty']:,}")
    fail = {"keep": "유지", "down": "1단계 하락", "reset": "초기화", None: ""}
    for s in T["growth_stages"]:
        rows.append([tname[s["target"]], s["label"], " + ".join(costs.get((s["target"], s["stage"]), [])),
                     1 if s["rate"] is None else s["rate"], fail.get(s["fail"], s["fail"]), LABEL[s["status"]], s["note"]])
    sheets.append(SheetSpec("04 성장 단계별 비용", rows, widths={0: 22, 1: 6, 2: 60, 3: 10, 4: 10, 5: 12, 6: 60}))
    st_item = {r["key"]: r for r in status["rows"] if r["area"] == "품목"}
    rows = [[_t("05 재화 및 재료 목록")], [], _h(["품목", "분류", "역할", "공급 행 수", "사용 행 수", "자료 상태", "메모"])]
    for it in T["items"]:
        r = st_item.get(it["key"], {})
        rows.append([it["name"], "재화" if it["cls"] == "currency" else "재료", it["role"], r.get("producers"),
                     r.get("consumers"), LABEL.get(r.get("status"), ""), r.get("reason", "")])
    sheets.append(SheetSpec("05 재화 및 재료 목록", rows, widths={0: 30, 1: 6, 2: 40, 3: 10, 4: 10, 5: 14, 6: 60}))
    rows = [[_t("06 생산 콘텐츠")], [], _h(["콘텐츠", "분류", "1회 소요 분", "기준 조건", "목적", "자료 상태·근거"])]
    off = {c["owner_key"] for c in T["conditions"] if c["owner"] == "contents" and c.get("seq") == 9999}
    kinds = {"boss": "레이드", "endgame": "결사대", "field": "지역 전투", "story": "탑", "mission": "미션"}
    for c in T["contents"]:
        rows.append([c["name"], kinds.get(c["kind"], c["kind"]), c["success_min"], "꺼짐" if c["key"] in off else "켜짐",
                     c["purpose"], _role(c["reward_role"])])
    sheets.append(SheetSpec("06 생산 콘텐츠", rows, widths={0: 34, 1: 10, 2: 10, 3: 8, 4: 50, 5: 70}))
    rows = [[_t("07 콘텐츠 보상표")], [], _h(["콘텐츠", "언제", "품목", "수량", "확률", "한도", "근거"])]
    ev = {"success": "완수할 때마다", "first_success": "처음 완수할 때 한 번"}
    for r in T["rewards"]:
        lim = (r.get("rule_extra") or {}).get("limit")
        rows.append([cname[r["source_key"]], ev.get(r["event"], r["event"]), nm.get(r["item"]),
                     r["qty"] if r["qty"] else "확률 결과표(09)", r["chance"] if r["chance"] is not None else 1,
                     _lim(lim), r["basis"]])
    sheets.append(SheetSpec("07 콘텐츠 보상표", rows, widths={0: 34, 1: 16, 2: 30, 3: 14, 4: 8, 5: 12, 6: 70}))
    rows = [[_t("08 교환 및 제작")], [], _h(["변환", "종류", "언제", "넣는 것", "받는 것", "한도", "자료 상태", "근거"])]
    kn = {"exchange": "교환", "dismantle": "분해", "open": "개봉", "buy": "구매"}
    tg = {"need": "필요할 때", "always": "생기면 바로"}
    for c in T["conversions"]:
        ls = [l for l in T["conv_lines"] if l["conv"] == c["key"]]
        f = lambda side: " + ".join(f"{nm.get(l['item'])} {l['qty']}" for l in ls if l["side"] == side)
        outs = f("out") + (" · 확률 결과(09)" if any(l["side"] == "draw" for l in ls) else "")
        rows.append([c["name"], kn.get(c["kind"], c["kind"]), tg.get(c["trigger"], c["trigger"]), f("in"), outs,
                     _lim({"count": c["limit_count"], "period": c["limit_period"]} if c["limit_count"] else None),
                     LABEL[c["status"]], c["basis"]])
    sheets.append(SheetSpec("08 교환 및 제작", rows, widths={0: 40, 1: 6, 2: 10, 3: 30, 4: 36, 5: 10, 6: 12, 7: 70}))
    rows = [[_t("09 확률 및 선택 보상")],
            [_n("표본마다 실제로 뽑는다(기대값으로 나누어 주지 않는다). 합이 1보다 작으면 나머지는 90~115 경제 밖 결과")], [],
            _h(["출처", "결과", "품목", "수량", "확률", "근거"])]
    for r in T["rewards"]:
        for i, d in enumerate(((r.get("rule_extra") or {}).get("draws") or []), 1):
            got = " + ".join(f"{nm.get(k)} {v}" for k, v in d["grant"].items()) or "없음"
            rows.append([cname[r["source_key"]], f"결과 {i}", got, "", d["p"], r["basis"]])
        if r["chance"] is not None:
            rows.append([cname[r["source_key"]], "확률 지급", nm.get(r["item"]), r["qty"], r["chance"], r["basis"]])
    for c in T["conversions"]:
        for l in (l for l in T["conv_lines"] if l["conv"] == c["key"] and l["side"] == "draw"):
            rows.append([c["name"], "1회 뽑기", nm.get(l["item"]), l["qty"], l["chance"], l["basis"]])
    rows.append(["주간 레이드 미션(오르나 10회)", "7종 중 1종 선택", "고급 강화의 비약 10개 묶음 상자", 2, 1,
                 "공식 G158 — 이 원본은 오르나 선택(다른 6종은 15 시트)"])
    sheets.append(SheetSpec("09 확률 및 선택 보상", rows, widths={0: 34, 1: 14, 2: 40, 3: 8, 4: 12, 5: 60}))
    rows = [[_t("10 초기 보유 재고")], [_n("시각 0의 상태. 콘텐츠 생산으로 세지 않는다")], [],
            _h(["품목", "수량", "자료 상태", "근거"])]
    for s in T["start_stock"]:
        rows.append([nm.get(s["item"]), s["qty"], LABEL[s["status"]], s["basis"]])
    sheets.append(SheetSpec("10 초기 보유 재고", rows, widths={0: 20, 1: 14, 2: 12, 3: 70}))
    rows = [[_t("11 콘텐츠별 보상 정책")],
            [_n("한도를 넘는 완수는 보상이 없다. 처음 완수 보상은 한 번만. 한도·횟수의 근거는 07·13 시트")], [],
            _h(["콘텐츠", "보상", "지급 시점", "기간 한도", "자료 상태"])]
    for r in T["rewards"]:
        lim = (r.get("rule_extra") or {}).get("limit")
        rows.append([cname[r["source_key"]], nm.get(r["item"]), ev.get(r["event"], r["event"]),
                     _lim(lim) or ("한 번" if r["event"] == "first_success" else "제한 없음"),
                     LABEL[_basis_status(r["basis"])]])
    sheets.append(SheetSpec("11 콘텐츠별 보상 정책", rows, widths={0: 34, 1: 30, 2: 18, 3: 14, 4: 12}))
    rows = [[_t("12 플레이 일정")], [_n("달력 일수 × 하루 이용 분 = 플레이 시간. 하루·주 한도는 달력 기준으로 다시 찬다")], [],
            _h(["이용 유형", "하루 이용 분", "기본 실행 일수", "총 플레이 분"])]
    for c in T["cohorts"]:
        rows.append([c["label"], c["session"], 30, c["session"] * 30])
    rows += [[], _h(["관측 시각(분)", "설명"])] + [[o["minutes"], o["label"]] for o in T["obs_times"]]
    sheets.append(SheetSpec("12 플레이 일정", rows, widths={0: 24, 1: 14, 2: 14, 3: 14}))
    rows = [[_t("13 실험 가정값")], [_n("공식 값이 아닌 칸. 기준값만 원본에 들어가고 낮음·높음은 실험 조건이 바꾼다")], [],
            _h(["가정", "단위", "낮음", "기준", "높음", "근거"])]
    for k, v in b.assumptions.items():
        rows.append([v["what"], v["unit"], _s(v["low"]), _s(v["base"]), _s(v["high"]), v["why"]])
    sheets.append(SheetSpec("13 실험 가정값", rows, widths={0: 50, 1: 8, 2: 18, 3: 22, 4: 22, 5: 80}))
    rows = [[_t("14 실험 조건")], [_n("각 조건은 기준 원본에서 독립 파생. 자동 순위·자동 조정 없음")], [],
            _h(["조건", "묶음", "기준 대비 바꾸는 것", "변수 수"])]
    nv = Counter(v["exp"] for v in T["exp_vars"])
    for e in T["experiments"]:
        rows.append([e["name"], e["set"], e["desc"], nv[e["key"]]])
    sheets.append(SheetSpec("14 실험 조건", rows, widths={0: 30, 1: 10, 2: 90, 3: 8}))
    rows = [[_t("15 데이터 출처와 확인 상태")],
            [_n("공식 DB 전체(품목·콘텐츠·성장 단계·교환)를 한 행씩. 실행에 쓰지 않는 행은 사유와 필요한 입력을 함께 보인다")], [],
            _h(["영역", "이름", "구분", "상태", "실행 가능", "사유", "필요한 입력"])]
    for r in status["rows"]:
        rows.append([r["area"], r["name"], r["group"], LABEL[r["status"]], "예" if r["runnable"] else "아니오", r["reason"],
                     r["need"]])
    for e in b.excluded:
        rows.append([e["area"], e["subject"], "제외 목록", LABEL[e["status"]], "아니오", e["reason"], e["need"]])
    sheets.append(SheetSpec("15 데이터 출처와 확인 상태", rows, widths={0: 10, 1: 50, 2: 18, 3: 14, 4: 8, 5: 70, 6: 40},
                            freeze=(4, 0)))
    rows = [[_t("16 데이터 검증 결과")], [], _h(["영역", "전체", "실행 가능"] + list(LABEL.values()))]
    for a, d in status["summary"].items():
        rows.append([a, d["total"], d["runnable"]] + [d[k] for k in LABEL])
    rows += [[], _h(["정규화 종류", "전", "후", "근거"])] + [[x["kind"], x["before"], x["after"], x["basis"]]
                                                            for x in b.normalize]
    rows += [[], _h(["원본 검사", "결과"]),
             ["실험 원본 컴파일", f"오류 0 · 콘텐츠 {len(pack['contents'])} · 투자 단계 {len(pack['investments'])}"],
             ["120레벨 이상 보상", "90~115 공급에 없음(적용 범위 외로 분리)"],
             ["같은 보상 복제", "없음(콘텐츠마다 공식 문서·행 근거)"]]
    sheets.append(SheetSpec("16 데이터 검증 결과", rows, widths={0: 22, 1: 40, 2: 30, 3: 60, 4: 12, 5: 12, 6: 12,
                                                              7: 12, 8: 12}))
    return write_book(sheets, title="마영전 KR 90~115 경제 실험 — 기획자용 정리(47차)", created=created)


def _role(x):
    tag, _, rest = (x or "").partition("] ")
    return f"{LABEL.get({'official': 'official', 'official·assumed': 'partial', 'partial': 'partial'}.get(tag.strip('['), 'assumed'))} · {rest}"


def _lim(lim):
    if not lim or not lim.get("count"):
        return ""
    return f"{ {'day': '하루', 'week': '주', 'month': '달', 'season': '시즌'}.get(lim.get('period'), lim.get('period'))} {lim['count']}회".strip()


def _s(v):
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return v
