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
def _limit(text):
    t = (text or "").strip()
    if t in ("제한 없음", "없음", "무제한 구입가능"):
        return {"limit": None, "limit_kind": "UNLIMITED"}
    m = re.search(r"(캐릭터|ID)\s*당?\s*(?:(하루|일주일|한 달)\s*최대\s*)?(\d+)\s*(?:개|회)", t)
    per = None
    if m:
        per = {"하루": "day", "일주일": "week", "한 달": "month"}.get(m.group(2))
    m2 = re.search(r"\((1일|한 달)\)", t)
    if m2:
        per = {"1일": "day", "한 달": "month"}[m2.group(1)]
    n = re.search(r"(\d+)\s*(?:개|회)", t)
    return {"limit": int(n.group(1)) if n else None, "limit_period": per,
            "limit_owner": "account" if "ID" in t else "character", "limit_kind": "LIMITED" if n else "UNPARSED",
            "limit_raw": t}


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
    return [{"medal": row[0], "seal": "명예의 인장", "qty": intval(row[1]), "evidence": ev("G143", 1, r)}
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
