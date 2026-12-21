"""패치 노트·가이드의 구조 표(제작·승급·연마·분해·상점·강화·보상 변경·전리품 목록) → 유형별 시드.

- 표 머리글로 유형을 정한다(문서 ID·숫자를 조건으로 쓰지 않는다).
- 정식 서버 공지와 기준일이 있는 가이드는 OFFICIAL, 테스트 서버 공지는 TEST_SERVER(현행 아님, 근거로만 보존).
- 같은 유형·대상·단계가 여러 공지에 있으면 가장 늦은 정식 공지가 현행(CURRENT), 앞선 것은 SUPERSEDED.
- '35만 골드'·'112만 5천 골드' 같은 한글 수량은 그대로 정수로 읽고, 못 읽은 칸은 qty=None으로 남긴다.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.heroes46 import cells as X  # noqa: E402
from tools.heroes46.textparse import clean_name, intval  # noqa: E402

KOR_UNITS = (("억", 100_000_000), ("만", 10_000), ("천", 1_000))


def kor_amount(s):
    """'112만 5천' → 1125000, '7,500,000' → 7500000, '35만' → 350000. 못 읽으면 None."""
    t = (s or "").replace(",", "").replace(" ", "")
    if not t:
        return None
    if t.isdigit():
        return int(t)
    total, rest = 0, t
    for u, mul in KOR_UNITS:
        if u in rest:
            a, rest = rest.split(u, 1)
            if not a.isdigit():
                return None
            total += int(a) * mul
    if rest:
        if not rest.isdigit():
            return None
        total += int(rest)
    return total


QTY_RE = re.compile(r"^(?P<name>.+?)\s*(?P<q>[\d,]+)\s*개$")
GOLD_RE = re.compile(r"^(?P<q>[\d,억만천\s]+?)\s*골드$")


def material(cell):
    """재료 칸 하나 → (name, qty, raw). '-'·빈칸은 None."""
    raw = (cell or "").strip()
    if not raw or raw in ("-", "–"):
        return None
    line = re.sub(r"\s+", " ", raw.replace("\n", " "))
    m = GOLD_RE.match(line)
    if m:
        return ("골드", kor_amount(m.group("q")), raw)
    m = QTY_RE.match(line)
    if m:
        return (clean_name(m.group("name")), int(m.group("q").replace(",", "")), raw)
    m = re.match(r"^(?P<name>.+?)\s*\((?P<note>[^)]*)\)\s*(?P<q>[\d,]+)\s*개$", line)
    if m:
        return (clean_name(m.group("name")), int(m.group("q").replace(",", "")), raw)
    m = re.match(r"^(?P<name>.+?)\s*(?P<q>[\d,]+)\s*개\s*\((?P<note>[^)]*)\)$", line)
    if m:
        return (clean_name(m.group("name")), int(m.group("q").replace(",", "")), raw)
    return (clean_name(line), 1 if not re.search(r"\d+\s*개", line) else None, raw)


def patch_dates():
    """패치 노트 postno 순으로 'M/D' 제목에 연도를 붙인다(월이 줄면 다음 해). 시작 연도는 첫 목록 공지의 연도."""
    docs = X.documents()
    ps = sorted((int(d[1:]), d) for d in docs if re.fullmatch(r"P\d+", d))
    out, year, last_m = {}, None, None
    for _, d in ps:
        title = docs[d]["title"]
        m = re.search(r"(\d{1,2})/(\d{1,2})\(", title)
        if not m:
            continue
        mo, dd = int(m.group(1)), int(m.group(2))
        if year is None:
            year = START_YEAR
        elif last_m is not None and mo < last_m:
            year += 1
        last_m = mo
        out[d] = f"{year:04d}-{mo:02d}-{dd:02d}"
    return out


START_YEAR = 2024   # 수집한 업데이트 목록 6쪽의 첫 공지(P1145)가 2024년 11월 공지


def doc_status(doc):
    d = X.documents()[doc]
    if re.fullmatch(r"P\d+", doc):
        return ("TEST_SERVER" if "테스트" in d["title"] else "LIVE"), patch_dates().get(doc)
    return "LIVE", d.get("basis_date") or None


def kind_of(header):
    j = " ".join(h.replace("\n", " ") for h in header)
    hs = [_hdr(h) for h in header]
    # 46차 추가 유형(머리글로만 판단)
    if "완수 골드" in j and ("기존" in j or "변경" in j):
        return "battle_gold"
    if "캐릭터 귀속 골드" in j and "일반 골드" in j:
        return "gold_split"
    if "NPC 상점 구매 가격" in j:
        return "npc_price"
    if "보너스 목표" in j:
        return "profession_bonus"
    if "개봉 시 획득 가능" in j:
        return "box_shop"
    if len(hs) == 2 and hs[1] in ("아이템 획득처", "획득처", "사용처"):
        return "item_link"
    if re.search(r"필요 .+ 수량", j) and "구매 제한" in j and "필요 재료" not in j:
        return "piece_shop"
    if re.search(r"필요 [‘'][^’']+[’'] 수량", j) and len(hs) == 2:
        return "infuse"
    if hs and hs[0] == "필요 재료" and len(hs) >= 3 and "수량" not in j:
        return "material_matrix"
    if hs and re.sub(r"\s", "", hs[0]) in ("강화단계/실패횟수", "강화단계실패횟수"):
        return "fail_bonus_matrix"
    if hs == ["아이템"]:
        return "item_list"
    if ("성공 확률" in j or "성공\n확률" in j or "성공 확률" in j.replace("  ", " ")) and "강화" in j:
        return "enhance_table"
    if "승급 단계" in j:
        return "upgrade"
    if "제작 레시피명" in j:
        return "recipe"
    if "연마 능력치" in j and "재료" in j:
        return "polish_cost"
    if "연마 1회" in j or "최대 연마" in j:
        return "polish_stat"
    if "분해 시" in j:
        return "dismantle"
    if re.search(r"필요 인장|교환 필요|인장 요구", j):
        return "shop"
    if "기존 보상" in j and "변경 보상" in j:
        return "reward_change"
    if "필요 재료" in j and "수량" in j:
        return "material_list"
    if "획득 가능 아이템" in j:
        return "loot_list"
    if "등급" in j and "보상" in j and "DPS" in j:
        return "grade_reward"
    return None


def _hdr(h):
    return re.sub(r"\s+", " ", h.replace("\n", " ")).strip()


def tables(docs=None):
    """모든 문서의 구조 표 → 레코드 목록(유형별). 범위: 패치 노트(P숫자)와 가이드(G) 중 유형이 잡힌 표."""
    out = []
    for doc in sorted(docs or X.documents()):
        if not re.fullmatch(r"(P|G)\d+", doc):
            continue
        st, date = doc_status(doc)
        for no in X.tables_of(doc):
            g = X.texts(doc, no)
            if len(g) < 2:
                continue
            k = kind_of(g[0])
            if not k or (k == "shop" and doc.startswith("G")):
                continue     # 가이드 상점 표는 normalize.shops()가 화폐를 명시해 읽는다
            head = [_hdr(h) for h in g[0]]
            if any(h.startswith("(정식 서버)") for h in head):     # 테스트/정식 두 값이 나란히 있으면 정식 값만 쓴다
                keep = [i for i, h in enumerate(head) if not h.startswith("(테스트 서버)")]
                head = [head[i].replace("(정식 서버)", "").strip() for i in keep]
                g = [[row[i] for i in keep] for row in g]
            heading = X.table_meta(doc, no)["heading"]
            for r, row in enumerate(g[1:], start=1):
                if len(set(row)) == 1 and len(row) > 1:
                    continue     # 전체 병합 행(안내 문구)
                rec = {"kind": k, "doc": doc, "table": no, "row": r, "doc_status": st, "date": date,
                       "heading": heading[:120], "cells": dict(zip(head, row))}
                parsed = PARSE[k](head, row)
                if k == "loot_list":       # 한 칸에 여러 품목: 품목마다 한 레코드(같은 근거 칸)
                    for j, nm in enumerate(parsed.pop("names")):
                        out.append({**rec, **parsed, "subject": nm, "item_no": j})
                    continue
                rec.update(parsed)
                if k == "piece_shop":
                    m = re.search(r"\[([^\]]+)\]", heading or "")
                    rec["materials"][0]["item"] = clean_name(m.group(1)) if m else None
                    rec["price_currency_from"] = "heading" if m else "UNRESOLVED"
                if k in ("fail_bonus_matrix", "material_matrix", "infuse", "gold_split", "battle_gold", "item_list",
                         "material_list"):
                    rec["table_subject"] = (re.search(r"\[([^\]]+)\]", heading or "") or [None, heading[:40]])[1]
                if k in ("shop", "box_shop"):
                    rec["shop_title"] = shop_title(doc, heading)
                if k == "shop" and rec["materials"] and rec["materials"][0]["item"] is None:
                    cur = _shop_currency(heading, head)
                    rec["materials"][0]["item"] = cur
                    rec["price_currency_from"] = "heading" if cur else "UNRESOLVED"
                out.append(rec)
    return supersede(out)


SHOP_NAME_RE = [re.compile(r"\[([^\]]*상점[^\]]*)\]"), re.compile(r"[‘'\"]([^’'\"]*상점)[’'\"]"),
                re.compile(r"^■\s*(.+?상점)")]


def shop_title(doc, heading):
    """상점 표의 상점 이름. 표 바로 위 문단에 '[X 상점]'·'X 상점' 표기가 있으면 그 이름, 없으면(안내문·'<테스트 서버 이후
    변경점>' 등) 앞 문단을 같은 절(■ 제목) 안에서 거슬러 올라가 찾는다. 못 찾으면 표 바로 위 문단(■·괄호 제거)을 쓴다."""
    h = (heading or "").strip()

    def name_in(t):
        for rx in SHOP_NAME_RE:
            m = rx.search(t)
            if m:
                return m.group(1).strip()
        return None

    if name_in(h):
        return name_in(h)
    notes = X.notes(doc)
    idx = next((i for i, n in enumerate(notes) if (n.get("text") or "").strip() == h), None)
    if idx is not None:
        for n in reversed(notes[max(0, idx - 12):idx]):
            t = (n.get("text") or "").strip()
            if name_in(t):
                return name_in(t)
            if t.startswith("■"):
                break
    return re.sub(r"^■\s*|^\[|\]$", "", h).strip()


def _shop_currency(heading, head):
    """수량만 적힌 가격 칸의 화폐: 머리글 '교환 필요 X 수' → 표 제목 '[X 인장]'·'X의 인장 상점' 순. 못 찾으면 None."""
    for h in head:
        m = re.search(r"교환 필요\s*(.+?)\s*수$", h)
        if m and "인장" not in m.group(1) or (m and m.group(1).endswith("인장")):
            return clean_name(m.group(1))
    m = re.search(r"\[([^\]]*?인장)\]", heading or "") or re.search(r"([가-힣']+의 인장)\s*(?:교환)?\s*상점", heading or "")
    return clean_name(m.group(1)) if m else None


def _materials(head, row, pred):
    mats = []
    for h, c in zip(head, row):
        if pred(h):
            m = material(c)
            if m:
                mats.append({"item": m[0], "qty": m[1], "raw": m[2]})
    return mats


def p_upgrade(head, row):
    c = dict(zip(head, row))
    name = c.get("승급 장비") or c.get("승급 장비 이름") or c.get("아이템명") or row[0]
    mats = _materials(head, row, lambda h: h.startswith("재료"))
    base = mats[0] if mats and mats[0]["qty"] == 1 and "골드" not in mats[0]["item"] else None
    return {"subject": clean_name(name), "stage": re.sub(r"\s*>\s*", ">", c.get("승급 단계", "")).strip(),
            "base_item": base["item"] if base else None, "materials": mats}


def p_recipe(head, row):
    c = dict(zip(head, row))
    return {"subject": clean_name(c.get("제작 레시피명", row[0])),
            "profession": next((v for k, v in c.items() if k.startswith("전문기술")), None),
            "stage": "", "materials": _materials(head, row, lambda h: h.startswith("제작 재료"))}


def p_polish_cost(head, row):
    c = dict(zip(head, row))
    return {"subject": c.get("연마 능력치", row[0]).strip(), "stage": "",
            "materials": _materials(head, row, lambda h: h.startswith("재료"))}


def p_polish_stat(head, row):
    return {"subject": clean_name(row[0]), "stage": (row[1] if len(row) > 1 else "").strip(), "materials": [],
            "values": dict(zip(head[1:], row[1:]))}


def p_dismantle(head, row):
    c = dict(zip(head, row))
    fee_raw = c.get("분해 시 필요 골드", "")
    fee = ("골드", kor_amount(fee_raw.replace("골드", "")), fee_raw) if kor_amount(fee_raw.replace("골드", "")) is not None \
        else material(fee_raw)
    got = material(c.get("분해 시 획득 아이템", ""))
    return {"subject": clean_name(row[0]), "stage": "",
            "materials": [{"item": fee[0], "qty": fee[1], "raw": fee[2]}] if fee else [],
            "outputs": [{"item": got[0], "qty": got[1], "raw": got[2]}] if got else []}


def p_shop(head, row):
    c = dict(zip(head, row))
    name = clean_name(c.get("아이템명") or c.get("아이템 이름") or c.get("아이템") or row[0])
    price_cell = next((v for k, v in c.items() if re.search(r"필요 인장|교환 필요|인장 요구", k)), "")
    p = material(price_cell)
    bare = re.fullmatch(r"\s*([\d,]+)\s*개?\s*", price_cell or "")
    if bare:      # 칸에 수량만 있으면 화폐는 표 제목의 '…인장 상점'에서 읽는다(_shop_currency)
        p = (None, int(bare.group(1).replace(",", "")), price_cell)
    qk = next((k for k in c if "획득 개수" in k), None)
    qty = intval(c[qk]) if qk else None
    lim = next((v for k, v in c.items() if "제한" in k), None)
    return {"subject": name, "stage": "", "qty_per_purchase": qty, "qty_inferred": qk is None,
            "materials": [{"item": p[0], "qty": p[1], "raw": p[2]}] if p else [], "limit_raw": lim}


def p_reward_change(head, row):
    c = dict(zip(head, row))
    return {"subject": clean_name(row[0]), "stage": "", "before": c.get("기존 보상"), "after": c.get("변경 보상"),
            "materials": [], "outputs": [dict(zip(("item", "qty", "raw"), m))
                                         for m in [material(x) for x in (c.get("변경 보상") or "").split("\n")] if m]}


def p_material_list(head, row):
    # 행 = 재료 한 줄(표 전체가 레시피 하나). subject는 재료 이름: 현행 판정이 재료 줄 단위로 되게 한다.
    m = material(f"{row[1]}" if "골드" in row[1] else f"{row[0]} {row[1]}")
    if m and m[0] == "골드":
        return {"subject": "골드", "stage": "", "materials": [{"item": "골드", "qty": m[1], "raw": row[1]}]}
    m = material(row[0] + " " + row[1].replace(" ", ""))
    return {"subject": m[0] if m else clean_name(row[0]), "stage": "",
            "materials": [{"item": m[0], "qty": m[1], "raw": row[1]}] if m else []}


def p_loot(head, row):
    from tools.heroes46.textparse import split_items
    c = dict(zip(head, row))
    names = [clean_name(x) for x in split_items(c.get("획득 가능 아이템", row[-1]))]
    return {"names": [n for n in names if n], "stage": (c.get("구분") or "").strip(), "materials": []}


def p_grade(head, row):
    c = dict(zip(head, row))
    outs = [m for m in (material(x) for x in (c.get("보상") or "").split("\n")) if m]
    return {"subject": (c.get("등급") or row[0]).strip(), "stage": (c.get("DPS") or "").strip(), "materials": [],
            "outputs": [{"item": o[0], "qty": o[1], "raw": o[2]} for o in outs]}


def p_enhance(head, row):
    c = dict(zip(head, row))
    m = re.search(r"(\d+)\s*(?:→|->|~|>)\s*(\d+)", row[0] or "")
    stage = int(m.group(2)) if m else intval(row[0])
    rate = next((v for k, v in c.items() if "확률" in k), None)
    mats = []
    for h, v in zip(head, row):
        if h.startswith("강화") or "확률" in h or "증가 능력치" in h:
            continue
        if v.strip() in ("-", ""):
            continue
        q = kor_amount(v)
        mats.append({"item": "골드" if h == "골드" else clean_name(h), "qty": q, "raw": v})
    return {"subject": "", "stage": stage, "rate_pct": (rate or "").replace("%", "").strip() or None,
            "stat_gain": c.get("증가 능력치"), "materials": mats}


def _gold(v):
    v = (v or "").replace("골드", "").strip()
    return kor_amount(v)


def p_battle_gold(head, row):
    c = dict(zip(head, row))
    before = next((v for k, v in c.items() if "기존" in k), None)
    after = next((v for k, v in c.items() if "변경" in k), None)
    return {"subject": clean_name(row[0]), "stage": "", "materials": [],
            "outputs": [{"item": "골드", "qty": _gold(after), "raw": after}],
            "before": {"item": "골드", "qty": _gold(before), "raw": before}}


def p_gold_split(head, row):
    c = dict(zip(head, row))
    pct = lambda v: (v or "").replace("%", "").strip() or None  # noqa: E731
    return {"subject": clean_name(row[0]), "stage": "", "materials": [],
            "values": {"character_bound_pct": pct(c.get("캐릭터 귀속 골드")), "normal_pct": pct(c.get("일반 골드"))}}


def p_npc_price(head, row):
    c = dict(zip(head, row))
    buy = next((v for k, v in c.items() if "구매 가격" in k), None)
    sell = next((v for k, v in c.items() if "판매 가격" in k), None)
    return {"subject": clean_name(row[0]), "stage": "", "qty_per_purchase": 1, "qty_inferred": True,
            "materials": [{"item": "골드", "qty": _gold(buy), "raw": buy}] if _gold(buy) is not None else [],
            "outputs": [{"item": "골드", "qty": _gold(sell), "raw": sell}] if _gold(sell) is not None else [],
            "limit_raw": None}


BONUS_RE = re.compile(r"^(?P<name>.+?)\s*(?P<q>[\d,]+)\s*개\s*(?P<verb>획득|제작|채집|수집)?")


def p_profession_bonus(head, row):
    goal = (row[1] if len(row) > 1 else "").strip()
    outs = []
    for line in goal.split("\n"):
        m = BONUS_RE.match(line.strip())
        if m:
            outs.append({"item": clean_name(m.group("name")), "qty": int(m.group("q").replace(",", "")), "raw": line})
    return {"subject": clean_name(row[0]), "stage": "", "materials": [], "outputs": outs, "goal_text": goal}


def p_item_link(head, row):
    return {"subject": clean_name(row[0]), "stage": "", "materials": [], "link": head[1],
            "lines": [x.strip(" -") for x in (row[1] if len(row) > 1 else "").split("\n") if x.strip(" -")]}


COMP_RE = re.compile(r"^-\s*(?P<name>.+?)\s+(?P<q>[\d,]+)\s*(?:개|장)?$")


def p_box_shop(head, row):
    c = dict(zip(head, row))
    price = next((v for k, v in c.items() if "교환 필요" in k or "필요" in k), "")
    body = next((v for k, v in c.items() if "개봉 시" in k), "")
    p = material(price.replace("장", "개")) if price else None
    if p and p[0] == "골드" and p[1] is None:
        p = None
    outs, lim = [], None
    for line in body.split("\n"):
        line = line.strip()
        m = COMP_RE.match(line)
        if m:
            nm = clean_name(m.group("name"))
            outs.append({"item": nm, "qty": int(m.group("q").replace(",", "")), "raw": line})
        elif "구입" in line or "구매" in line:
            lim = line.strip("※ ")
    return {"subject": clean_name(row[0]), "stage": "", "qty_per_purchase": 1, "qty_inferred": True,
            "materials": [{"item": p[0], "qty": p[1], "raw": p[2]}] if p else [], "outputs": outs, "limit_raw": lim}


def p_piece_shop(head, row):
    c = dict(zip(head, row))
    price = next((v for k, v in c.items() if re.search(r"필요 .+ 수량", k)), "")
    qk = next((k for k in c if "획득 개수" in k), None)
    lim = next((v for k, v in c.items() if "제한" in k), None)
    return {"subject": clean_name(row[0]), "stage": "", "qty_per_purchase": intval(c[qk]) if qk else None,
            "qty_inferred": qk is None, "materials": [{"item": None, "qty": intval(price), "raw": price}],
            "limit_raw": None if (lim or "").strip() in ("-", "") else lim}


def p_infuse(head, row):
    m = re.search(r"필요 [‘']([^’']+?)[’'] 수량", head[1])
    return {"subject": clean_name(row[0]), "stage": "",
            "materials": [{"item": clean_name(m.group(1)) if m else None, "qty": intval(row[1]), "raw": row[1]}]}


def p_material_matrix(head, row):
    # 행 = 재료 하나, 열 = 산출물. 표 전체를 산출물별 레시피로 묶는 일은 matrix_recipes()가 한다.
    return {"subject": clean_name(row[0]), "stage": "", "materials": [],
            "values": {h: kor_amount((v or "").replace("골드", "")) for h, v in zip(head[1:], row[1:])}}


def p_item_list(head, row):
    m = re.match(r"^(?P<name>.+?)\s*\((?P<q>[\d,]+)개\)$", (row[0] or "").strip())
    nm, q = (m.group("name"), int(m.group("q").replace(",", ""))) if m else (row[0], 1)
    return {"subject": clean_name(nm), "stage": "", "materials": [],
            "outputs": [{"item": clean_name(nm), "qty": q, "raw": row[0]}]}


def p_fail_bonus(head, row):
    vals = {}
    for h, v in zip(head[1:], row[1:]):
        mm = re.match(r"\s*(\d+)", h or "")
        n = int(mm.group(1)) if mm else None
        t = (v or "").strip()
        if n is not None and t not in ("-", ""):
            vals[str(n)] = t.replace("%", "")
    return {"subject": "", "stage": (row[0] or "").strip(), "materials": [], "values": vals}


PARSE = {"upgrade": p_upgrade, "recipe": p_recipe, "polish_cost": p_polish_cost, "polish_stat": p_polish_stat,
         "dismantle": p_dismantle, "shop": p_shop, "reward_change": p_reward_change,
         "material_list": p_material_list, "loot_list": p_loot, "grade_reward": p_grade, "enhance_table": p_enhance,
         "battle_gold": p_battle_gold, "gold_split": p_gold_split, "npc_price": p_npc_price,
         "profession_bonus": p_profession_bonus, "item_link": p_item_link, "box_shop": p_box_shop,
         "piece_shop": p_piece_shop, "infuse": p_infuse, "material_matrix": p_material_matrix,
         "fail_bonus_matrix": p_fail_bonus, "item_list": p_item_list}


def _subject_of_enhance(rec):
    h = rec["heading"]
    m = re.search(r"\[([^\]]+?)\s*강화\]", h)
    return m.group(1) if m else h[:40]


def supersede(recs):
    """같은 (유형, 표 대상, 행 대상, 단계)에 대해 가장 늦은 정식 공지를 현행으로 둔다."""
    for r in recs:
        if r["kind"] == "enhance_table":
            r["subject"] = _subject_of_enhance(r)
        r["key"] = "|".join(str(x) for x in (r["kind"], r["subject"], r["stage"],
                                             r["heading"][:30] if r["kind"] == "loot_list" else "",
                                             r["heading"][:30] if r["kind"] in ("material_list", "polish_cost") else "",
                                             r.get("table_subject") or ""))
    latest = {}
    for r in recs:
        if r["doc_status"] != "LIVE":
            continue
        cur = latest.get(r["key"])
        if cur is None or (r["date"] or "") > (cur["date"] or "") or (
                (r["date"] or "") == (cur["date"] or "") and r["doc"].startswith("P") and cur["doc"].startswith("G")):
            latest[r["key"]] = r
    for r in recs:
        if r["doc_status"] == "TEST_SERVER":
            r["status"] = "TEST_SERVER"
        elif latest.get(r["key"]) is r:
            r["status"] = "CURRENT"
        else:
            r["status"] = "SUPERSEDED"
    return recs
