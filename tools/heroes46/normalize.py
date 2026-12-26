"""정형 추출본(data/heroes_kr/extracted) → 영역별 정규화 시드(data/heroes_kr/seeds/*.json).

원칙
- 공식 표의 칸을 그대로 옮긴다. 비어 있거나 '-'인 칸은 명시적 '없음'(NONE)으로, 표에 없는 값은 만들지 않는다.
- 확률은 원문 자릿수 그대로 Decimal 문자열(퍼센트 단위)로 둔다. 합계 100% 보정을 하지 않는다.
- 취소선 숫자는 현행값이 아니다. 'struck'로 따로 남기고 status=SUPERSEDED 행으로 분리한다.
- 모든 행은 evidence(doc, table, row, col)를 가진다. 같은 이름이라도 귀속·공유 표기가 다르면 다른 품목이다.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.heroes46 import cells as X  # noqa: E402
from tools.heroes46.textparse import (clean_name, intval, is_dash, item_id, num, pct, reward_lines,  # noqa: E402
                                      split_items, variant_flags)

ROOT = Path(__file__).resolve().parents[2]
SEEDS = ROOT / "data/heroes_kr/seeds"
ITEMS = {}


def ev(doc, table, r=None, c=None):
    e = {"doc": doc, "table": table}
    if r is not None:
        e["row"] = r
    if c is not None:
        e["col"] = c
    return e


def item(name, kind=None, origin=None):
    name = clean_name(name)
    if not name:
        return None
    it = ITEMS.get(name)
    if it is None:
        it = ITEMS[name] = {"item_id": item_id(name), "name": name, "kind": kind or guess_kind(name),
                            **variant_flags(name), "seen_in": []}
    if origin and origin not in it["seen_in"]:
        it["seen_in"].append(origin)
    return it["item_id"]


def guess_kind(name):
    rules = [("currency", r"^(골드|캐릭터 귀속 골드|AP)$"), ("seal", r"인장$"), ("capsule", r"캡슐"),
             ("box", r"상자|주머니|함$|보석함"), ("ticket", r"티켓|쿠폰|허가증|이용권|변경권|교환권"),
             ("enhance_material", r"강화석|비약|파편|강철|룬|승급석|계승"),
             ("craft_material", r"광석|가죽|옷감|흔적|안료|첨가제|오브|결정|조각|가루|정령수|마법의 돌|봉인된 힘|플라스크"),
             ("potion", r"포션|피로회복제|가호|날개|요리"), ("scroll", r"스크롤"),
             ("spirit_stone", r"정령석"), ("equipment", r"^\+\d+|무기|방어구|헬름|메일|그리브즈|건틀릿|부츠|귀걸이|벨트|반지|허리띠|브로치|목걸이|아티팩트|로드|팔찌")]
    for k, rx in rules:
        if re.search(rx, name):
            return k
    return "other"


def rows_of(doc, no):
    return X.grid(doc, no)


def T(doc, no):
    return X.texts(doc, no)


def level_of(s):
    m = re.search(r"(\d+)\s*레벨", s or "")
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- 강화(액세서리)
def accessory_costs():
    out = []
    for no in X.tables_of("G70"):
        head = X.table_meta("G70", no)["heading"]
        lv = level_of(head)
        g = T("G70", no)
        if not g or not g[0] or g[0][0].replace(" ", "") != "강화단계" or lv is None:
            continue
        cols = g[0]
        for r, row in enumerate(g[1:], start=1):
            stage = intval(row[0])
            for c in range(1, len(cols)):
                name = clean_name(cols[c])
                v = row[c]
                rec = {"equip_level": lv, "stage_from": stage - 1, "stage_to": stage, "cost_item": name,
                       "cost_item_id": item(name, origin="G70"), "evidence": ev("G70", no, r, c),
                       "in_window": 90 <= lv <= 115}
                if is_dash(v):
                    rec.update(qty=0, status="EXPLICIT_NONE")
                else:
                    q = intval(v)
                    rec.update(qty=q, status="OFFICIAL" if q is not None else "UNPARSED", raw=v)
                out.append(rec)
    return out


def accessory_fail_bonus():
    g = T("G70", 1)
    out = []
    for r, row in enumerate(g[1:], start=1):
        m = re.match(r"(\d+)\s*~\s*(\d+)", row[0]) or re.match(r"(\d+)", row[0])
        lo, hi = int(m.group(1)), int(m.group(m.lastindex))
        for c in range(1, len(row)):
            fails = intval(g[0][c].replace("회", ""))
            p = pct(row[c])
            out.append({"stage_to_from": lo, "stage_to_to": hi, "consecutive_fails": fails,
                        "bonus_pct": p, "status": "OFFICIAL" if p else "EXPLICIT_NONE",
                        "guaranteed": p == "100", "evidence": ev("G70", 1, r, c)})
    return out


def enhance_rates():
    """N7527 본문 표: 단계별 성공 확률. 취소선은 구버전(SUPERSEDED)으로 분리."""
    grid = rows_of("N7527", 1)
    head0 = [c["text"] if c else "" for c in grid[0]]
    head1 = [c["text"] if c else "" for c in grid[1]]
    out = []
    for r in range(2, len(grid)):
        st = grid[r][0]["text"]
        m = re.match(r"(\d+)→(\d+)", st)
        a, b = int(m.group(1)), int(m.group(2))
        for c in range(1, len(grid[r])):
            cell = grid[r][c]
            fam = {"무기": "weapon", "방어구": "armor", "액세서리": "accessory"}[head0[c]]
            band = head1[c]
            live = cell["text"]
            base = {"family": fam, "band": band, "equip_level": level_of(band) if fam == "accessory" else None,
                    "stage_from": a, "stage_to": b, "evidence": ev("N7527", 1, r, c), "colors": cell["colors"]}
            if live == "강화 불가":
                out.append(dict(base, rate_pct=None, status="NOT_APPLICABLE", note="강화 불가"))
            else:
                out.append(dict(base, rate_pct=pct(live), status="OFFICIAL"))
            if cell["struck"]:
                out.append(dict(base, rate_pct=pct(cell["struck"]), status="SUPERSEDED",
                                note="취소선(변경 전 값)"))
    return out


def gear_enhance_costs():
    out = []
    for no in X.tables_of("G68"):
        head = X.table_meta("G68", no)["heading"]
        g = T("G68", no)
        if len(g) < 3 or g[1][0] != "단계":
            continue
        m = re.search(r"레벨\s*(\d+)\s*(이상|미만)(?:\s*~\s*(\d+)\s*이하)?", head)
        lo = int(m.group(1)) if m and m.group(2) == "이상" else 1
        hi = int(m.group(3)) if m and m.group(3) else (int(m.group(1)) - 1 if m and m.group(2) == "미만" else None)
        for r, row in enumerate(g[2:], start=2):
            for off in (0, 5):
                fam = {"방어구": "armor", "무기": "weapon"}[g[0][off]]
                stage = intval(row[off])
                base = {"band": head, "equip_level_min": lo, "equip_level_max": hi, "family": fam,
                        "stage_from": stage, "stage_to": stage + 1,
                        "fail_result": None if is_dash(row[off + 1]) else row[off + 1]}
                for k, name in ((2, "골드"), (3, "강화의 비약"), (4, "강화석(장비 레벨별)")):
                    q = intval(row[off + k])
                    out.append(dict(base, cost_item=name, cost_item_id=item(name, origin="G68"), qty=q,
                                    status="OFFICIAL" if q is not None else "UNPARSED",
                                    evidence=ev("G68", no, r, off + k),
                                    in_window=lo is not None and lo >= 90 and (hi is None or hi <= 115)))
    return out


def gear_fail_bonus():
    out = []
    kinds = {3: "rate_bonus_pct", 4: "stat_bonus_pct", 5: "guarantee"}
    for no, kind in kinds.items():
        g = T("G66", no)
        for r, row in enumerate(g[1:], start=1):
            m = re.search(r"(\d+)\s*→\s*(\d+)", row[0])
            for c in range(1, len(row)):
                v = row[c]
                fails = intval(re.sub(r"\D", "", g[0][c])) if re.search(r"\d", g[0][c]) else None
                out.append({"kind": kind, "stage_from": int(m.group(1)), "stage_to": int(m.group(2)),
                            "consecutive_fails": fails, "value": v if not is_dash(v) else None,
                            "pct": pct(v), "status": "EXPLICIT_NONE" if is_dash(v) else "OFFICIAL",
                            "evidence": ev("G66", no, r, c)})
    return out


def enchant_restore_ap():
    g = T("G74", 1)
    out = []
    for r, row in enumerate(g[1:], start=1):
        for c in range(1, len(row)):
            q = intval(row[c])
            out.append({"enhance_stage": intval(row[0]), "equip_level": level_of(g[0][c]), "cost_item": "AP",
                        "cost_item_id": item("AP", "currency", "G74"), "qty": q,
                        "status": "OFFICIAL" if q is not None else "EXPLICIT_NONE",
                        "evidence": ev("G74", 1, r, c)})
    return out


# ---------------------------------------------------------------- 확률 원표(PR)
PR_DOCS = ["PR20", "PR21", "PR22", "PR23", "PR24", "PR25", "PR26", "PR27", "PR28", "PR29", "PR53"]
# 문서 단위 판정(지시서 B③): 생산·성장과 직접 연결되는 문서는 적용, 별도 시스템은 범위 외
PR_SCOPE = {"PR20": "적용", "PR21": "적용", "PR22": "적용", "PR23": "적용", "PR26": "적용", "PR27": "적용",
            "PR28": "적용", "PR29": "적용", "PR53": "적용", "PR24": "범위 외", "PR25": "범위 외"}
PR_SCOPE_WHY = {"PR24": "아이템 소각(골드 환급) 시스템: 90~115 성장 비용 품목의 생산처가 아님",
                "PR25": "낚시: 성장 비용 품목과 연결되는 산출물이 표에 없음"}


PR28_TIER_LEVEL = {"아르드리": 110, "오르나": 115, "와드네": 120, "에리우": 125}  # G94·G154·G156·G166 권장 지역 제작 등급


def pr_row_class(doc, no, title):
    """논리 행 분류(적용·중복 근거·구버전·범위 외·판독/검증 보류)와 사유."""
    if doc in PR_SCOPE_WHY:
        return "범위 외", PR_SCOPE_WHY[doc]
    if doc == "PR26" and no <= 4:
        return "범위 외", "89레벨 이하 장비 분해(분석 창 90~115 밖)"
    if doc == "PR28":
        tier = next((t for t in PR28_TIER_LEVEL if t in title), None)
        if tier is None:
            return "판독·검증 보류", "장비 착용 레벨 근거 미확보(수집 문서에서 미확인)"
        if PR28_TIER_LEVEL[tier] > 115:
            return "범위 외", f"{tier} {PR28_TIER_LEVEL[tier]}레벨 장비: 분석 창 밖 참고"
        return "적용", f"{tier} {PR28_TIER_LEVEL[tier]}레벨 장비"
    return "적용", ""


def prob_tables():
    """PR 문서의 모든 표: 표 머리·논리 행·확률 칸을 분리해 낸다."""
    tables, lines = [], []
    seen_sig = {}
    for doc in PR_DOCS:
        for no in X.tables_of(doc):
            grid = rows_of(doc, no)
            meta = X.table_meta(doc, no)
            first_data = None
            for r, row in enumerate(grid):
                if any(c and pct(c["text"]) is not None for c in row):
                    first_data = r
                    break
            hdr_rows = list(range(first_data)) if first_data is not None else list(range(len(grid)))
            logical = 0
            klass_counts = {}
            title = (grid[0][0]["text"] if grid and grid[0] and grid[0][0] else "") + " " + meta["heading"]
            tklass, twhy = pr_row_class(doc, no, title)
            sig = tuple(tuple((c["text"] if c else "") for c in row) for row in grid[len(hdr_rows):])
            dup_of = seen_sig.get((doc, sig))
            if dup_of is not None and tklass == "적용":
                tklass, twhy = "중복 근거", f"같은 문서 표 {dup_of}와 내용이 같음"
            if tklass == "적용":
                seen_sig.setdefault((doc, sig), no)
            for r in range(len(grid)):
                row = grid[r]
                if r in hdr_rows:
                    continue
                has_pct = any(c and pct(c["text"]) is not None for c in row)
                if not has_pct:
                    # 확률 칸이 없는 데이터 행(하위 표 제목, 최소·최대 범위, 예시 계산 등)
                    kind = "subheader" if len({(c["r0"], c["c0"]) for c in row if c}) == 1 else "non_probability"
                    klass = tklass
                    lines.append({"doc": doc, "table": no, "row": r, "kind": kind, "class": klass,
                                  "keys": [c["text"] for c in row if c], "evidence": ev(doc, no, r)})
                    klass_counts[klass] = klass_counts.get(klass, 0) + 1
                    logical += 1
                    continue
                logical += 1
                keys = {}
                for c, cell in enumerate(row):
                    if not cell or pct(cell["text"]) is not None:
                        continue
                    h = " / ".join(dict.fromkeys(
                        (grid[hr][c]["text"] if grid[hr][c] else "") for hr in hdr_rows)).strip(" /") or f"col{c}"
                    keys[h] = cell["text"]
                for c, cell in enumerate(row):
                    if not cell or pct(cell["text"]) is None:
                        continue
                    cond = " / ".join(dict.fromkeys(
                        (grid[hr][c]["text"] if grid[hr][c] else "") for hr in hdr_rows)).strip(" /")
                    klass = "구버전" if cell["struck"] and not cell["text"] else tklass
                    lines.append({"doc": doc, "table": no, "row": r, "col": c, "kind": "probability",
                                  "class": klass, "keys": keys, "condition": cond, "pct": pct(cell["text"]),
                                  "struck": cell["struck"] or None, "reason": twhy, "evidence": ev(doc, no, r, c)})
                klass_counts[tklass] = klass_counts.get(tklass, 0) + 1
            tables.append({"doc": doc, "table": no, "tr_count": int(meta["tr_count"]), "header_rows": len(hdr_rows),
                           "logical_rows": logical, "class_counts": klass_counts,
                           "fragment_sha256": meta["fragment_sha256"], "heading": meta["heading"],
                           "scope": tklass, "scope_reason": twhy, "title": title.strip()})
    return tables, lines


def mining_outcomes():
    """PR23: 채광 1회의 9개 결합 결과(총 수량·광석별 개수·확률). 50%를 다시 곱하지 않는다."""
    g = T("PR23", 1)
    out = []
    for r, row in enumerate(g[1:], start=1):
        m = re.match(r"뉴에라의 광석 (\d+)개 / 여명의 광석 (\d+)개", row[1])
        out.append({"total": intval(row[0]), "new_era_ore": int(m.group(1)), "dawn_ore": int(m.group(2)),
                    "pct": pct(row[2]), "evidence": ev("PR23", 1, r, 2)})
    item("뉴에라의 광석", origin="PR23")
    item("여명의 광석", origin="PR23")
    return out


# ---------------------------------------------------------------- 상점·인장
PERIOD_WORDS = (("일주일", "week"), ("한 달", "month"), ("하루", "day"), ("매일", "day"), ("매주", "week"),
                ("매월", "month"), ("주", "week"), ("월", "month"), ("일", "day"))


def _limit(text):
    t = (text or "").strip()
    if t in ("제한 없음", "없음", "무제한 구입가능"):
        return {"limit": None, "limit_kind": "UNLIMITED"}
    t2 = re.sub(r"한\s*번", "1회", t)
    words = "|".join(w for w, _p in PERIOD_WORDS)
    m = re.search(rf"(?:(캐릭터|ID)\s*당?\s*)?(?:({words})\s*(?:최대\s*)?)?(\d+)\s*(?:개|회)", t2)
    per = None
    if m:
        per = dict(PERIOD_WORDS).get(m.group(2))
        if per is None and "(" not in t2 and m.group(1):
            per = "lifetime"   # 기간 표기 없이 '캐릭터당 1회'·'ID당 1회' = 기간 초기화 없음
    m2 = re.search(r"\((1일|한 달)\)", t2)
    if m2:
        per = {"1일": "day", "한 달": "month"}[m2.group(1)]
    n = m.group(3) if m else None
    return {"limit": int(n) if n else None, "limit_period": per,
            "limit_owner": "account" if ("ID" in t or "계정" in t) else "character",
            "limit_kind": "LIMITED" if (n and per) else "UNPARSED", "limit_raw": t}


SHOPS = [
    # doc, table, shop, currency, (item col, qty col, price col, limit col)
    ("G100", 1, "용사의 인장 교환상점", "용사의 인장", ("아이템명", "획득 개수", "필요 인장 개수", "구매 제한")),
    ("G141", 2, "헌신의 인장 교환상점", "헌신의 인장", ("아이템", "획득 개수", "인장 요구개수", "교환 횟수 제한")),
    ("G143", 2, "명예의 인장 교환상점", "명예의 인장", ("아이템", "획득 개수", "인장 요구개수", "구매 제한")),
    ("G102", 1, "길드 인장 상점", "길드의 인장", ("아이템명", None, "필요 인장 수", "구매제한")),
    ("P1265", 34, "드레스 조각 상점", "드레스 조각", ("아이템 이름", "획득 개수", "교환 필요 드레스 조각 수", "구매제한")),
]


def shops():
    out = []
    for doc, no, shop, cur, (ci, cq, cp, cl) in SHOPS:
        g = T(doc, no)
        h = [x.strip() for x in g[0]]
        idx = {k: (h.index(k) if k and k in h else None) for k in (ci, cq, cp, cl)}
        for r, row in enumerate(g[1:], start=1):
            name = clean_name(row[idx[ci]])
            if not name or len(set(row)) == 1:
                continue
            price_raw = row[idx[cp]]
            price_cur = cur
            m = re.match(r"(.+?)\s+(\d+)\s*개$", price_raw)
            if m and not m.group(1).isdigit():
                price_cur, price = clean_name(m.group(1)), int(m.group(2))
            else:
                price = intval(price_raw)
            qty = intval(row[idx[cq]]) if idx[cq] is not None else 1
            rec = {"shop": shop, "item": name, "item_id": item(name, origin=doc), "qty_per_purchase": qty,
                   "price_item": price_cur, "price_item_id": item(price_cur, "seal" if "인장" in price_cur else None, doc),
                   "price": price, **_limit(row[idx[cl]] if idx[cl] is not None else ""),
                   "qty_inferred": idx[cq] is None, "status": "OFFICIAL" if price is not None else "UNPARSED",
                   "evidence": ev(doc, no, r)}
            if idx[cq] is None:
                rec["note"] = "표에 획득 개수 열이 없음: 1개로 해석(가정 표시)"
            out.append(rec)
    return out


def medal_seals():
    g = T("G143", 1)
    return [{"medal": row[0], "medal_item_id": item(row[0], "other", "G143"), "seal": "명예의 인장",
             "seal_item_id": item("명예의 인장", "seal", "G143"), "qty": intval(row[1]), "evidence": ev("G143", 1, r)}
            for r, row in enumerate(g[1:], start=1)]


def seal_dismantle():
    """P1265 표 5: 구형 재료 1개 분해 시 '옛 장인의 인장' 획득 개수."""
    g = T("P1265", 5)
    out = []
    item("옛 장인의 인장", "seal", "P1265")
    for r, row in enumerate(g[1:], start=1):
        out.append({"input_item": clean_name(row[0]), "input_item_id": item(row[0], origin="P1265"),
                    "output_item": "옛 장인의 인장", "qty": intval(row[1]), "evidence": ev("P1265", 5, r)})
    return out


# ---------------------------------------------------------------- 기간 보상
def missions():
    out = []
    periods = {2: "daily", 3: "weekly", 4: "monthly"}
    for no, per in periods.items():
        grid = rows_of("G88", no)
        for r, row in enumerate(grid[1:], start=1):
            c = row[0]
            for name, q, q2, raw in reward_lines(c["text"]):
                out.append({"period": per, "item": name, "item_id": item(name, origin="G88"), "qty": q,
                            "qty_alt": q2, "colors": c["colors"], "evidence": ev("G88", no, r),
                            "status": "OFFICIAL" if q is not None else "UNPARSED",
                            "draw": "UNVERIFIED",
                            "note": "표는 보상 품목 목록. 어떤 미션이 어떤 품목을 주는지와 '/'의 두 수량 조건은 표에 없음"})
    resets = []
    for r, row in enumerate(T("G88", 5)):
        resets.append({"mission": row[0], "reset": row[1], "evidence": ev("G88", 5, r)})
    return out, resets


def weekly_raid():
    g = T("G158", 1)
    out = []
    for r, row in enumerate(g[1:], start=1):
        m = re.match(r"(.+?)\s*(\d+)회 완료", row[0])
        for name, q, q2, raw in reward_lines(row[1]):
            out.append({"mission": row[0], "battle_group": m.group(1).strip() if m else row[0],
                        "required_runs": int(m.group(2)) if m else None, "reward_item": name,
                        "reward_item_id": item(name, origin="G158"), "qty": q, "choose": 1,
                        "evidence": ev("G158", 1, r, 1)})
    return out


def core_boost():
    g = T("G157", 1)
    return [{"target": row[0], "uses": row[1], "reset": row[2], "evidence": ev("G157", 1, r)}
            for r, row in enumerate(g[1:], start=1)]


def tower_rewards():
    g = T("G136", 1)
    out = []
    for r, row in enumerate(g[1:], start=1):
        floor = intval(row[0])
        box = clean_name(row[1])
        desc = row[2]
        mode = "choose_1" if "선택하여" in desc else ("random_1" if "확률" in desc else "fixed")
        comps = [l.strip()[1:].strip() for l in desc.split("\n") if l.strip().startswith("-")]
        m = re.match(r"(.+?)\s+(\d+)개$", box)
        out.append({"floor": floor, "mode_required": "보통", "reward": box,
                    "reward_item_id": item(m.group(1) if m else box, origin="G136"),
                    "qty": int(m.group(2)) if m else 1, "open_mode": mode if comps else "direct",
                    "components": [{"text": cp, **_comp(cp)} for cp in comps],
                    "component_probabilities": "UNVERIFIED" if mode == "random_1" else None,
                    "evidence": ev("G136", 1, r)})
    return out


def _comp(text):
    m = re.match(r"(.+?)\s+(\d+)(?:~(\d+))?개$", text.strip())
    if not m:
        return {"item": text.strip(), "qty": None}
    item(m.group(1), origin="G136")
    return {"item": m.group(1).strip(), "item_id": item(m.group(1)), "qty_min": int(m.group(2)),
            "qty_max": int(m.group(3) or m.group(2))}


def hero_road():
    out = []
    g = T("G168", 2)
    for r, row in enumerate(g[1:], start=1):
        out.append({"table": "season_rewards", "season": intval(row[0]), "reward": row[1], "attr": row[2],
                    "evidence": ev("G168", 2, r)})
    g = T("G168", 3)
    for r, row in enumerate(g[1:], start=1):
        for c in range(len(row)):
            if row[c] and row[c] != "^":
                out.append({"table": "season_box_contents", "season": c + 1, "item": clean_name(row[c]),
                            "item_id": item(row[c], origin="G168"), "evidence": ev("G168", 3, r, c)})
    g = T("G168", 4)
    for r, row in enumerate(g[1:], start=1):
        q = intval(row[1])
        out.append({"table": "season3_completion", "season": 3, "completion_level": 120,
                    "item": clean_name(row[0]), "item_id": item(row[0], origin="G168"), "qty": q,
                    "evidence": ev("G168", 4, r)})
    g = T("G168", 5)
    for r, row in enumerate(g[1:], start=1):
        out.append({"table": "restrictions_while_in_progress", "kind": row[0], "restricted": split_items(row[1]),
                    "evidence": ev("G168", 5, r)})
    return out


def leap_rewards():
    out = []
    for no in X.tables_of("E67"):
        grid = rows_of("E67", no)
        if not grid or grid[0][0]["text"] != "임무 단계":
            continue
        cat = {1: "성장", 2: "출정", 3: "마을", 4: "챌린지"}.get(no, str(no))
        for r, row in enumerate(grid[1:], start=1):
            step, mission, rew = row[0]["text"], row[1]["text"], row[2]
            bundle = "전체 완수" in mission
            for name, q, q2, raw in reward_lines(rew["text"]):
                out.append({"category": cat, "step": step, "mission": mission, "bundle_reward": bundle,
                            "item": name, "item_id": item(name, origin="E67"), "qty": q,
                            "status": "OFFICIAL" if q is not None else "UNPARSED", "evidence": ev("E67", no, r, 2)})
    return out


# ---------------------------------------------------------------- 내실·효과
def squad():
    out = {"battles": [], "achievement_effects": [], "boxes": [], "seal_sources": [], "contribution_bonus": []}
    for r, row in enumerate(T("G91", 1)[1:], start=1):
        out["battles"].append({"battle": row[0], "boss": row[1], "unlock": row[2], "min_level": level_of(row[3]),
                               "evidence": ev("G91", 1, r)})
    g = T("G91", 3)
    for r, row in enumerate(g[1:], start=1):
        for c in (1, 2):
            m = re.match(r"(.+?)\s*\+([\d,]+)", row[c])
            out["achievement_effects"].append({"battle": row[0], "threshold": intval(re.sub(r"\D", "", g[0][c])),
                                               "stat": m.group(1).strip(), "value": int(m.group(2).replace(",", "")),
                                               "evidence": ev("G91", 3, r, c)})
    g = T("P1265", 14)
    for r, row in enumerate(g[1:], start=1):
        for c in (1, 2):
            m = re.match(r"(.+?)\s*\+([\d,]+)", row[c])
            out["achievement_effects"].append({"battle": row[0], "threshold": 50 if c == 1 else 100,
                                               "stat": m.group(1).strip(), "value": int(m.group(2).replace(",", "")),
                                               "evidence": ev("P1265", 14, r, c), "duplicate_of": "G91"})
    g = T("G91", 6)
    for c in range(len(g[0])):
        out["boxes"].append({"box": g[0][c].replace("\n", " "), "contents": [
            {"item": n, "qty": q, "item_id": item(n, origin="G91")} for n, q, _, _ in reward_lines(g[2][c])],
            "emote": g[1][c], "evidence": ev("G91", 6, 0, c)})
    for r, row in enumerate(T("G91", 8)[1:], start=1):
        out["seal_sources"].append({"seal": row[0], "item_id": item(row[0], "seal", "G91"),
                                    "battles": split_items(row[1]), "evidence": ev("G91", 8, r)})
    for r, row in enumerate(T("G91", 9)[1:], start=1):
        out["contribution_bonus"].append({"contribution": row[0], "extra_qty": intval(row[1]),
                                          "evidence": ev("G91", 9, r)})
    return out


def expedition():
    g = T("G86", 1)
    out = []
    for r, row in enumerate(g[1:], start=1):
        out.append({"members_105": row[0], "grade": clean_name(row[1]),
                    "effects": {clean_name(g[0][c]): (None if is_dash(row[c]) else clean_name(row[c]))
                                for c in range(2, len(row))}, "evidence": ev("G86", 1, r)})
    return out


def level_stats():
    g = T("P1265", 13)
    out = []
    for r, row in enumerate(g[1:], start=1):
        m = re.findall(r"\d+", row[0])
        out.append({"level_min": int(m[0]), "level_max": int(m[1]) if len(m) > 1 else None,
                    "attack_and_magic": None if is_dash(row[1]) else intval(row[1].replace("+", "")),
                    "critical": intval(row[2].replace("+", "")), "balance": intval(row[3].replace("+", "")),
                    "evidence": ev("P1265", 13, r)})
    return out


def ein_titles():
    g = T("P1265", 15)
    return [{"title": row[0], "removed": row[1], "evidence": ev("P1265", 15, r)} for r, row in enumerate(g[1:], start=1)]


def goddess_grace():
    g = T("G165", 3)
    out = []
    for r, row in enumerate(g[1:], start=1):
        for c in range(1, 4):
            out.append({"battle": row[0], "difficulty": g[0][c], "points_pct": pct(row[c]),
                        "status": "OFFICIAL" if pct(row[c]) else "EXPLICIT_NONE", "max_pct": pct(row[4]),
                        "evidence": ev("G165", 3, r, c)})
    return out


# ---------------------------------------------------------------- 전리품
LOOT = [("G94", 110), ("G154", 115), ("G95", None), ("G156", 120), ("G166", 125)]


def loot():
    out = []
    for doc, rec_level in LOOT:
        notes = " ".join(n["text"] for n in X.notes(doc))
        doc_boost_all = "아래 안내된 전리품은 코어 부스트 효과 적용 시 획득 확률이 2배" in notes
        blue_boost = "파란색으로 표시된 전리품은 코어 부스트 효과 적용 시 획득 확률이 2배" in notes
        for no in X.tables_of(doc):
            grid = rows_of(doc, no)
            if not grid or not grid[0][0] or not grid[0][0]["text"].replace(" ", "").startswith("전리품"):
                continue
            head = X.table_meta(doc, no)["heading"]
            battles = {}
            for c in range(1, len(grid[0])):
                cell = grid[0][c]
                if cell and not cell["copy"]:
                    battles[c] = clean_name(cell["text"])
            for r in range(1, len(grid)):
                cat_cell = grid[r][0]
                if not cat_cell:
                    continue
                category = clean_name(cat_cell["text"])
                boost_only = "코어 부스트 한정" in cat_cell["text"]
                for c, battle in battles.items():
                    cell = grid[r][c] if c < len(grid[r]) else None
                    if not cell or is_dash(cell["text"]):
                        continue
                    shared = cell["copy"] and cell["c0"] != c
                    for name in split_items(cell["text"]):
                        blue = "#0000ff" in (cell["colors"] or "")
                        out.append({"doc": doc, "region_heading": head, "recommended_level": rec_level,
                                    "battle": battle, "category": category, "item": name,
                                    "item_id": item(name, origin=doc), "obtainable": True,
                                    "qty": None, "prob": None, "draws": None, "qty_prob_status": "UNVERIFIED",
                                    "boost_doubles_prob": bool(doc_boost_all or (blue_boost and blue)),
                                    "boost_only": boost_only, "merged_across_battles": shared,
                                    "in_window": rec_level is not None and rec_level <= 115 or doc == "G95",
                                    "evidence": ev(doc, no, r, c)})
    return out


# ---------------------------------------------------------------- 제작·전문기술
def craft_changes():
    out = []
    for r, row in enumerate(T("P1265", 3)[1:], start=1):
        out.append({"kind": "commission_material_change", "product": row[0], "before": row[1], "after": row[2],
                    "after_lines": [{"item": n, "qty": q, "item_id": item(n, origin="P1265")}
                                    for n, q, _, _ in reward_lines(row[2].replace(", ", "\n"))],
                    "partial_recipe": True, "evidence": ev("P1265", 3, r)})
    for r, row in enumerate(T("P1265", 6)[1:], start=1):
        stages = [int(x) for x in re.findall(r"\d+", row[0])]
        for n, q, _, _ in reward_lines(row[2]):
            out.append({"kind": "accessory_material_change", "equip_levels": [85, 90, 100],
                        "stage_to_min": stages[0], "stage_to_max": stages[-1], "before": row[1],
                        "after_item": n, "after_item_id": item(n, origin="P1265"), "after_qty": q,
                        "evidence": ev("P1265", 6, r)})
    for r, row in enumerate(T("P1265", 4)[1:], start=1):
        out.append({"kind": "new_material_source", "content": row[0], "method": row[1], "evidence": ev("P1265", 4, r)})
    for r, row in enumerate(T("P1265", 7)[1:], start=1):
        out.append({"kind": "recipe_proficiency_change", "profession": row[0], "recipe": row[1],
                    "before": intval(row[2]), "after": intval(row[3]), "evidence": ev("P1265", 7, r)})
    return out


def profession_grades():
    g = T("G118", 1)
    out = []
    for r, row in enumerate(g[1:], start=1):
        m = re.findall(r"\d+", row[1])
        out.append({"grade": row[0], "min": int(m[0]), "max": int(m[1]), "evidence": ev("G118", 1, r)})
    return out


def supply_gear():
    """G49 본문(표 안 서술)에서 레벨별 보급 구성. 서술 문장을 그대로 근거로 남기고 구성만 구조화한다."""
    t2 = T("G49", 2)[1][1]
    t3 = T("G49", 3)[1][1]
    t4 = T("G49", 4)[0][0] if T("G49", 4) else ""
    facts = [
        {"level": 50, "slot": "cash:badge", "item": "견습 배지", "period_days": 30, "evidence": ev("G49", 2, 1, 1)},
        {"level": 70, "slot": "weapon+armor5", "item": "+3 나이트호크 무기·머리·가슴·다리·손·발", "evidence": ev("G49", 2, 1, 1)},
        {"level": 70, "slot": "cash:necklace", "item": "하얀 고양이 목걸이", "period_days": 30, "evidence": ev("G49", 2, 1, 1)},
        {"level": 75, "slot": "brooch", "item": "하얀 고양이 브로치", "period_days": 30, "evidence": ev("G49", 2, 1, 1)},
        {"level": 80, "slot": "weapon+armor5", "item": "아마겟돈 무기·머리·가슴·다리·손·발", "evidence": ev("G49", 3, 1, 1)},
        {"level": 80, "slot": "artifact", "item": "기간제 아티팩트", "period_days": 30, "evidence": ev("G49", 3, 1, 1)},
        {"level": 85, "slot": "bracelet", "item": "미지의 구리 팔찌 + 결합 보석", "evidence": ev("G49", 3, 1, 1)},
    ]
    for lv in (90, 95, 100, 105, 110):
        facts.append({"level": lv, "slot": "weapon+armor5+accessory4", "item": f"{lv}레벨 무기·방어구·귀걸이·벨트·반지2",
                      "enhance": 12, "enchanted": True, "evidence": ev("G49", 4, 0, 0)})
    facts.append({"level": 95, "slot": "secondary", "item": "수호부(피오나: 방패, 아리샤: 캐스틀릿)", "evidence": ev("G49", 4, 0, 0)})
    facts.append({"level": 115, "slot": "weapon+armor5", "item": "115레벨 무기·방어구", "enhance": 12, "enchanted": True,
                  "evidence": ev("G49", 4, 0, 0)})
    for f in facts:
        f["guide_date"] = "2025-12-18"
        f["status"] = "OFFICIAL_GUIDE_2025"
        f["note"] = "2025-12-18 가이드. 2026 적용성은 이후 변경 대조 필요(P1265 영웅의 길·보급 변경 확인)"
    assert t2 and t3 is not None and t4 is not None
    return facts


# ---------------------------------------------------------------- 각주(규칙 문장)에서 읽는 한도·상점·수령 규칙
def _note(doc, pattern):
    """문서 각주에서 정규식 한 줄을 찾아 (match, evidence). 없으면 None — 숫자를 지어내지 않는다."""
    for n in X.notes(doc):
        m = re.search(pattern, n["text"])
        if m:
            return m, {"doc": doc, "para": int(n["para_no"]), "text": n["text"]}
    return None, None


def note_rules():
    """limits / extra_shops / claim_rules. 각 값은 각주 원문에서 정규식으로 잡은 숫자만 쓴다."""
    limits, shops_, claims = [], [], []

    def lim(limit_id, subject, kind, qty, period, reset, share, overflow, e):
        limits.append({"limit_id": limit_id, "subject": subject, "kind": kind, "qty": qty, "period": period,
                       "reset": reset, "share_scope": share, "overflow": overflow, "source_id": e["doc"],
                       "evidence": e, "status": "OFFICIAL"})

    m, e = _note("G100", r"최대 소지 개수는 캐릭터당\s*([\d,]+)개.*하루 최대\s*(\d+)개")
    if m:
        item("용사의 인장", "seal", "G100")
        lim("hold:용사의 인장", "용사의 인장", "hold_cap", intval(m.group(1)), None, None, "character", "UNSTATED", e)
        m2, e2 = _note("G100", r"일일 획득 제한 초기화 시간은 매일 오전\s*(\d+)시")
        lim("daily_battle:용사의 인장", "용사의 인장(일일 제한 전투 획득)", "gain_cap", intval(m.group(2)), "day",
            f"매일 {m2.group(1)}:00" if m2 else None, "character", None, e)
    m, e = _note("P1265", r"'옛 장인의 인장'이 최대 보유량인\s*([\d,]+)개를 초과할 경우 초과분은 우편으로")
    if m:
        item("옛 장인의 인장", "seal", "P1265")
        lim("hold:옛 장인의 인장", "옛 장인의 인장", "hold_cap", intval(m.group(1)), None, None, "character", "mail", e)
    m, e = _note("P1265", r"'옛 장인의 인장'\s*(\d+)개를 사용하여\s*(.+?)\s*중 원하는 재료\s*(\d+)개")
    if m:
        m2, e2 = _note("P1265", r"해당 상점에서 구매한 여명의 재료는 ID 내 공유 속성")
        for k, nm in enumerate(re.split(r",\s*", m.group(2)), start=1):
            nm = clean_name(nm)
            shops_.append({"shop": "옛 장인의 인장 상점", "item": nm, "item_id": item(nm, "craft_material", "P1265"),
                           "qty_per_purchase": intval(m.group(3)), "price_item": "옛 장인의 인장",
                           "price_item_id": item("옛 장인의 인장", "seal", "P1265"), "price": intval(m.group(1)),
                           "limit": None, "limit_kind": "UNSTATED", "limit_raw": "구매 한도 문구 없음(미확인)",
                           "result_share": "ID 공유" if m2 else None, "qty_inferred": False, "status": "OFFICIAL",
                           "evidence": {"doc": "P1265", "para": e["para"], "row": k, "table": None}})
    m, e = _note("G158", r"매주 주간 레이드 전투 미션이\s*(\d+)종이 제공되며, 완료한 미션 중\s*(\d+)종의 보상을 선택")
    if m:
        m2, e2 = _note("G158", r"매주 목요일 오전\s*(\d+)시에 초기화")
        m3, e3 = _note("G158", r"미션 초기화 이후 '보상 관리' 메뉴를 통해 이전 주간에 완료한 미션 보상 중 하나를 선택")
        m4, e4 = _note("G158", r"장비 공유 캐릭터 간에는 주간 레이드 보상의 미션 달성 횟수가 동기화")
        claims.append({"claim_id": "weekly_raid_choice", "subject": "주간 레이드 미션 보상", "offered": intval(m.group(1)),
                       "choose": intval(m.group(2)), "reset": f"목 {m2.group(1)}:00" if m2 else None,
                       "claim_after_reset": "이전 주 완료분에서 선택" if m3 else "UNVERIFIED",
                       "expire_unclaimed": "UNVERIFIED" if m3 else None,
                       "share_group": "장비 공유 캐릭터(달성 횟수 동기화)" if m4 else None,
                       "evidence": [x for x in (e, e2, e3, e4) if x]})
    m, e = _note("G88", r"미션을 완료하셨다면 꼭! 초기화 전에 완료 보상을 받아")
    if m:
        m4, e4 = _note("G88", r"장비 공유 중인 캐릭터들은 \(전투\) 미션의 진행 상황과 보상 획득 상태가 공유")
        m5, e5 = _note("G88", r"매일 부여되는 세 가지 미션을 모두 완료하면 ‘일일미션 완료 티켓’을 추가로 획득")
        claims.append({"claim_id": "period_mission", "subject": "기간 미션(일일·주간·월간)", "offered": None, "choose": None,
                       "reset": "mission_resets 참조", "claim_after_reset": "불가(초기화 전에 수령)",
                       "expire_unclaimed": "초기화 시 소멸", "share_group": "장비 공유 캐릭터((전투) 미션 상태 공유)" if m4 else None,
                       "daily_all_bonus": "일일미션 완료 티켓" if m5 else None,
                       "evidence": [x for x in (e, e4, e5) if x]})
    for cb in core_boost():
        m = re.search(r"(일일|주간)\s*(\d+)회", cb["uses"])
        if m:
            lim(f"core_boost:{cb['target']}", f"코어 부스트 · {cb['target']}", "use_cap", int(m.group(2)),
                {"일일": "day", "주간": "week"}[m.group(1)], cb["reset"], "장비 공유 캐릭터(횟수 동기화)", None,
                {"doc": "G157", "para": None, "table": cb["evidence"]["table"], "row": cb["evidence"]["row"],
                 "text": cb["uses"]})
    m, e = _note("E67", r"진행 기간:\s*(\d{4})년\s*(\d+)월\s*(\d+)일.*?~\s*(\d{4})년\s*(\d+)월\s*(\d+)일.*?오전\s*(\d+)시")
    if m:
        y1, mo1, d1, y2, mo2, d2, h = (int(x) for x in m.groups())
        m6, e6 = _note("P1251", r"영웅의 도약 종료 전 완료하고 수령하지 않은 미션 보상이 우편으로 지급되지 않는 문제를 수정")
        claims.append({"claim_id": "leap_season", "subject": "영웅의 도약", "offered": None, "choose": None,
                       "starts": f"{y1:04d}-{mo1:02d}-{d1:02d} 점검 이후", "ends": f"{y2:04d}-{mo2:02d}-{d2:02d}T{h:02d}:00+09:00",
                       "reset": None, "claim_after_reset": None,
                       "expire_unclaimed": "종료 전 완료·미수령 보상은 우편 지급(이전 시즌 수정 공지 근거)" if m6 else "UNVERIFIED",
                       "share_group": None, "evidence": [x for x in (e, e6) if x]})
    return limits, shops_, claims


def sources():
    from tools.heroes46.registry import documents as reg
    regd = {d["id"]: d for d in reg()}
    out = []
    for d in X.documents().values():
        r = regd.get(d["doc_id"], {})
        out.append({"source_id": d["doc_id"], "url": d["url"], "title": d["title"],
                    "source_type": r.get("source_type") or "OFFICIAL_NOTICE", "origin": r.get("origin", ""),
                    "basis_date": d["basis_date"], "revision_dates": d["revision_dates"],
                    "response_sha256": d["response_sha256"], "fetched_at": d["fetched_at"],
                    "status": "FETCHED" if d["status"] == "200" else "ACCESS_FAILED",
                    "tables": int(d["tables"] or 0), "images_in_tables": int(d["images_in_tables"] or 0)})
    return out


def backlog(D):
    """미확인·판독 보류·추정 항목. 공식 값이 없는 칸은 여기로 모으고 계산에서 0·100%로 채우지 않는다."""
    out = []

    def b(bid, domain, subject, field, status, reason, blocks, nxt):
        out.append({"backlog_id": bid, "domain": domain, "subject": subject, "field": field, "status": status,
                    "reason": reason, "blocks": blocks, "next_step": nxt})

    for t in D["level_transitions"]:
        if t["exp_to_next"] is None:
            b(f"xp:{t['level_from']}", "레벨", f"{t['level_from']}→{t['level_to']}", "exp_to_next", "UNVERIFIED",
              t["reason"], "레벨업 시간(경험치 기반)", "인게임 경험치 표시값 수동 QA 또는 공식 표 공개 대기")
    for doc in sorted({l["doc"] for l in D["loot"]}):
        n = sum(1 for l in D["loot"] if l["doc"] == doc)
        b(f"loot:{doc}", "전리품", doc, "qty·prob", "UNVERIFIED",
          f"가이드는 획득 가능 품목 목록({n}행)만 공개. 회당 수량·확률 미공개", "전리품 기반 시간별 생산량",
          "확률 공지(PR) 추가 공개 확인. 실험은 SCENARIO 가정으로만")
    b("mission:assign", "기간 미션", "G88 일일·주간·월간", "미션별 보상 배정·'/' 두 수량 조건", "UNVERIFIED",
      "표는 보상 품목 목록. 어떤 미션이 어떤 품목을 주는지 미기재", "기간 미션 보상의 품목별 시간 생산",
      "인게임 미션 창 수동 QA")
    for t in D["tower_rewards"]:
        if t["open_mode"] == "random_1":
            b(f"tower:{t['floor']}", "미혹의 탑", f"{t['floor']}층 {t['reward']}", "구성품 확률", "UNVERIFIED",
              "구성품·수량 범위만 공개, 확률 미공개", "상자 개봉 기대값", "확률 공지 확인")
    for s in D["shops"]:
        if s.get("qty_inferred"):
            b(f"shop_qty:{s['evidence']['doc']}:{s['evidence']['row']}", "상점", f"{s['shop']} · {s['item']}",
              "qty_per_purchase", "UNVERIFIED", "표에 획득 개수 열 없음(1개로 읽음)", "해당 상점 교환 수량",
              "인게임 상점 수동 QA")
        if s.get("limit_kind") in ("UNSTATED", "UNPARSED"):
            b(f"shop_limit:{s['shop']}:{s['item']}", "상점", f"{s['shop']} · {s['item']}", "구매 한도", "UNVERIFIED",
              "공지에 구매 한도 문구 없음(무제한으로 보지 않음)", "상점 구매 상한", "인게임 상점 수동 QA")
    for t in D["prob_tables"]:
        held = t["class_counts"].get("판독·검증 보류", 0)
        if held:
            b(f"pr_hold:{t['doc']}:{t['table']}", "확률표", f"{t['doc']} 표{t['table']} {t['title'][:40]}",
              "적용 등급·대상", "READ_PENDING", f"{held}행: 대상 등급·레벨을 표에서 판별할 수 없음",
              "해당 확률의 적용", "원문 제목·등급 대조")
    for d in D["sources"]:
        if d["images_in_tables"]:
            b(f"image:{d['source_id']}", "원문 판독", d["source_id"], "이미지 표", "READ_PENDING",
              f"표 안 이미지 {d['images_in_tables']}개: 이미지 호스트 접근 불가(허용 목록 밖)·OCR 미실시",
              "이미지로만 제공되는 수치", "이미지 호스트 허용 후 수동 판독")
    b("recipe:materials", "제작", "와드네 이상 장비·액세서리 제작 레시피", "재료 전체 목록", "UNVERIFIED",
      "가이드·패치에는 변경분(부분 레시피)만 공개", "제작 경로 비용", "인게임 제작창 수동 QA")
    for g in D["supply_gear"][:1]:
        b("supply:applicability", "보급 장비", "G49 보급 장비", "2026 적용 여부", "UNVERIFIED",
          g.get("note", ""), "보급 장비 지급", "현행 보급 상자 수동 QA")
    for r in D["structured_tables"]:
        if r["status"] != "CURRENT":
            continue
        miss = [m["raw"] for m in r["materials"] if m.get("item") is None or m["qty"] is None]
        if miss:
            b(f"st:{r['doc']}:{r['table']}:{r['row']}", "구조 표", f"{r['doc']} 표{r['table']} {r.get('subject') or ''}",
              "재료·가격 수량/화폐", "UNVERIFIED", f"표 칸만으로 화폐·수량 확정 불가: {', '.join(miss)[:80]}",
              "해당 행의 비용 계산", "원문 문맥 수동 확인")
    for c in D["claim_rules"]:
        if c.get("expire_unclaimed") == "UNVERIFIED":
            b(f"claim:{c['claim_id']}", "수령", c["subject"], "미수령 보상 처리", "UNVERIFIED",
              "공지에 미수령 보상 소멸·이월 문구 없음", "미수령 보상 이월", "공지 추가 확인")
    return out


def structured_tables():
    """패치 노트·가이드의 구조 표(patchtables). 재료·산출 품목을 품목 사전에 등록하고 item_id를 붙인다."""
    from tools.heroes46 import patchtables as PT
    out = []
    for r in PT.tables():
        for key in ("materials", "outputs"):
            for m in r.get(key) or []:
                m["item_id"] = item(m["item"], origin=r["doc"]) if m.get("item") else None
        if r["kind"] in ("upgrade", "recipe", "dismantle", "shop", "loot_list", "piece_shop", "box_shop", "npc_price",
                         "item_link", "infuse") and r.get("subject"):
            r["subject_item_id"] = item(r["subject"], origin=r["doc"])
        if r["kind"] == "material_matrix" and r.get("subject"):
            r["subject_item_id"] = item(r["subject"], origin=r["doc"])
        r.pop("cells", None)
        if r["kind"] in ("shop", "piece_shop", "box_shop", "npc_price"):
            lim = _limit(r.get("limit_raw") or "")
            if not (r.get("limit_raw") or "").strip():
                lim = {"limit": None, "limit_kind": "UNSTATED"}
            r.update({k: v for k, v in lim.items() if k != "limit_raw"})
        out.append(r)
    return out


def levels():
    """분석 창 90~115: 상태 26개, 전이 25개. XP는 공식 공개표를 찾지 못해 미확인(NULL)."""
    states = [{"level": lv, "status": "OFFICIAL_RANGE"} for lv in range(90, 116)]
    trans = [{"level_from": lv, "level_to": lv + 1, "exp_to_next": None, "status": "UNVERIFIED",
              "reason": "레벨별 필요 경험치 공식 표 미공개(가이드·패치·확률 문서 238건에서 미발견)"} for lv in range(90, 115)]
    return states, trans


def build(out_dir=SEEDS):
    ITEMS.clear()
    out_dir.mkdir(parents=True, exist_ok=True)
    pt, pl = prob_tables()
    ms, resets = missions()
    st, tr = levels()
    domains = {
        "accessory_costs": accessory_costs(), "accessory_fail_bonus": accessory_fail_bonus(),
        "enhance_rates": enhance_rates(), "gear_enhance_costs": gear_enhance_costs(),
        "gear_fail_bonus": gear_fail_bonus(), "enchant_restore_ap": enchant_restore_ap(),
        "prob_tables": pt, "prob_lines": pl, "mining_outcomes": mining_outcomes(),
        "shops": shops(), "medal_seals": medal_seals(), "seal_dismantle": seal_dismantle(),
        "mission_rewards": ms, "mission_resets": resets, "weekly_raid": weekly_raid(), "core_boost": core_boost(),
        "tower_rewards": tower_rewards(), "hero_road": hero_road(), "leap_rewards": leap_rewards(),
        "squad": squad(), "expedition": expedition(), "level_stats": level_stats(), "ein_titles": ein_titles(),
        "goddess_grace": goddess_grace(), "loot": loot(), "craft_changes": craft_changes(),
        "profession_grades": profession_grades(), "supply_gear": supply_gear(),
        "level_states": st, "level_transitions": tr,
    }
    domains["structured_tables"] = structured_tables()
    lims, xshops, claims = note_rules()
    domains["shops"] = domains["shops"] + xshops
    domains["limits"], domains["claim_rules"] = lims, claims
    domains["sources"] = sources()
    domains["verification_backlog"] = backlog(domains)
    domains["items"] = sorted(ITEMS.values(), key=lambda x: x["item_id"])
    counts = {}
    for k, v in domains.items():
        with open(out_dir / f"{k}.json", "w", encoding="utf-8") as f:
            json.dump(v, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        counts[k] = len(v) if isinstance(v, list) else {kk: len(vv) for kk, vv in v.items()}
    return counts


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=1))
