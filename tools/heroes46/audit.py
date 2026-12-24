"""46차 감사 산출물: 출처 현황(R24)·추출 대조와 표본 재검(R25)·품목 생산/소비 연결(R26)·체계별 전후(R27)·
경로 검산(R28)·검증 대기 목록. 입력은 커밋된 추출 CSV와 시드(→ 메모리 DB)뿐이다. 결정적으로 같은 파일을 만든다.

    PYTHONPATH=. python tools/heroes46/audit.py            # docs/46-heroes-kr/*.csv 갱신
"""
import csv
import io
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

from growthsim.heroes_kr import db

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "data" / "heroes_kr" / "extracted"
OUT = ROOT / "docs" / "46-heroes-kr"
RESAMPLE_SEED = 4646
RESAMPLE_FRAC = 0.10
RESAMPLE_MIN = 5

# 출처에 기록이 붙는 사실 표(출처 열 이름)
FACT_TABLES = [("cost_lines", "source_id"), ("master_enhance_curves", "source_id"), ("bonus_curves", "source_id"),
               ("prob_lines", "source_id"), ("master_seals_shops", "source_id"), ("conversions", "source_id"),
               ("reward_rules", "source_id"), ("limit_rules", "source_id"), ("stat_effects", "source_id"),
               ("master_contents", "source_id"), ("content_points", "source_id"), ("master_recipes", "source_id"),
               ("level_stat_bonuses", "source_id"), ("outcome_rules", "source_id")]
ID_RE = re.compile(r"\b(PR\d+|P\d{3,4}|G\d+|N\d+|A\d+|E\d+)\b")


def _csv(path, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    path.write_text(buf.getvalue(), encoding="utf-8")
    return len(rows)


def load():
    conn = db.connect(":memory:")
    db.install(conn)
    rid = db.load_revision(conn, db.read_seeds())["rev_id"]
    return conn, rid


def seed_refs():
    """시드 전체에서 (문서, 표) 근거 좌표를 모은다: {(doc, table): Counter(seed)}, {doc: Counter(seed)}."""
    by_table, by_doc = defaultdict(Counter), defaultdict(Counter)
    for name, rows in db.read_seeds().items():
        if name in ("sources", "items", "verification_backlog", "level_states", "level_transitions", "prob_tables"):
            continue
        rows = rows if isinstance(rows, list) else [rows]

        def walk(x, hit):
            if isinstance(x, dict):
                d, t = x.get("doc"), x.get("table")
                if isinstance(d, str) and ID_RE.fullmatch(d):
                    hit.add((d, int(t) if isinstance(t, int) or (isinstance(t, str) and t.isdigit()) else 0))
                for v in x.values():
                    walk(v, hit)
            elif isinstance(x, list):
                for v in x:
                    walk(v, hit)

        for r in rows:
            hit = set()
            walk(r, hit)
            for d, t in hit:
                by_table[(d, t)][name] += 1
            for d in {d for d, _t in hit}:
                by_doc[d][name] += 1
    return by_table, by_doc


def _read(name):
    with open(EXT / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- R24 출처별 수집 현황
def source_inventory(conn, rev):
    docs = {d["doc_id"]: d for d in _read("documents.csv")}
    recs = Counter()
    by_status = defaultdict(Counter)
    for t, col in FACT_TABLES:
        cols = [x[1] for x in conn.execute(f"PRAGMA table_info({t})")]
        st = "status" if "status" in cols else None
        q = f"SELECT {col}, {st or 'NULL'}, COUNT(*) FROM {t} WHERE rev_id=? GROUP BY 1, 2"
        for sid, s, n in conn.execute(q, (rev,)):
            recs[sid] += n
            by_status[sid][s or "OFFICIAL"] += n
    for sids, n in conn.execute("SELECT source_ids, COUNT(*) FROM claim_rules WHERE rev_id=? GROUP BY 1", (rev,)):
        for sid in set(sids.split(",")):
            recs[sid] += n
            by_status[sid]["OFFICIAL"] += n
    evid = Counter(dict(conn.execute("SELECT source_id, COUNT(*) FROM field_evidence WHERE rev_id=? GROUP BY 1",
                                     (rev,)).fetchall()))
    conflicts = Counter()
    for a, b in conn.execute("SELECT source_a, source_b FROM field_conflicts WHERE rev_id=? AND status='CONFLICT'", (rev,)):
        conflicts[a] += 1
        conflicts[b] += 1
    backlog = Counter()
    for bid, subj in conn.execute("SELECT backlog_id, subject FROM verification_backlog WHERE rev_id=?", (rev,)):
        for sid in set(ID_RE.findall(f"{bid} {subj}")):
            backlog[sid] += 1
    _bt, by_doc = seed_refs()
    rows = []
    for sid, origin, stype, title, url, basis, sha in conn.execute(
            "SELECT s.source_id, NULL, s.source_type, s.title, s.url, s.basis_date, s.response_sha256 FROM sources s "
            "WHERE s.rev_id=? ORDER BY s.source_id", (rev,)):
        d = docs.get(sid, {})
        tables, tr = int(d.get("tables") or 0), int(d.get("tr_total") or 0)
        img_t, img_b = int(d.get("images_in_tables") or 0), int(d.get("images_in_body") or 0)
        n, bs = max(recs[sid], sum(by_doc[sid].values())), by_status[sid]
        test = "테스트 서버" in (title or "")
        if d.get("status") not in ("200", 200):
            status, reason = "접근 실패", f"응답 {d.get('status')}"
        elif conflicts[sid]:
            status, reason = "충돌", f"다른 출처와 값이 다른 필드 {conflicts[sid]}"
        elif test:
            status = "제외"
            reason = f"테스트 서버 변경점: 정식 적용 판정에 쓰지 않음(원장에 TEST_SERVER {bs['TEST_SERVER']}행으로만 보관)"
        elif n and backlog[sid]:
            status, reason = "부분 반영", f"반영 {n}행 · 검증 대기 {backlog[sid]}건(verification_backlog.csv)"
        elif n:
            status, reason = "검증 완료", f"반영 {n}행" + (f"(구버전 {bs['SUPERSEDED']}행 포함)" if bs["SUPERSEDED"] else "")
        elif backlog[sid] or (tables == 0 and img_b) or img_t:
            status = "판독 보류"
            reason = (f"표 안 이미지 {img_t}개" if img_t else f"본문 이미지 {img_b}개(표 없음)") + \
                     " · 이미지 호스트 접근 차단으로 판독 불가" + (f" · 대기 {backlog[sid]}건" if backlog[sid] else "")
        elif tables == 0:
            status, reason = "제외", "수치 표 없음(공지·안내문). 규칙 문장은 notes.csv로만 확인"
        else:
            status, reason = "제외", f"표 {tables}개가 분석 범위(Lv90~115 성장·재화) 밖이거나 수치 아님(일정·안내 표)"
        rows.append([sid, d.get("label") or title, stype, url, basis, d.get("fetched_at"), (sha or "")[:16], tables, tr,
                     img_t, n, bs["OFFICIAL"], bs["SUPERSEDED"], bs["TEST_SERVER"], evid[sid], backlog[sid],
                     status, reason])
    starting = {r["id"] for r in csv.DictReader(open(ROOT / "data/heroes_kr/official/sources_to_check.csv",
                                                       encoding="utf-8-sig"))}
    for r in rows:
        r.insert(1, "시작 목록" if r[0] in starting else "추가 발견")
    hdr = ["source_id", "origin", "title", "source_type", "url", "basis_date", "fetched_at", "sha256_16", "tables",
           "tr_total", "images_in_tables", "records", "official", "superseded", "test_server", "field_evidence",
           "backlog", "inventory_status", "reason"]
    return hdr, rows


# ---------------------------------------------------------------- R25 추출 대조 + 표본 재검
def _num(text):
    """원문 셀 → 수(독립 판독기: 쉼표·%·'개'·만 단위만 다룬다). 못 읽으면 None."""
    t = (text or "").strip().replace(",", "").replace("%", "").replace("개", "").strip()
    m = re.fullmatch(r"(\d+)만(?:\s*(\d+))?", t)
    if m:
        return float(int(m.group(1)) * 10000 + int(m.group(2) or 0))
    try:
        return float(t)
    except ValueError:
        return None


def extraction_reconciliation(conn, rev):
    tables = _read("tables.csv")
    hit = defaultdict(Counter)
    for t, col in FACT_TABLES:
        cols = [x[1] for x in conn.execute(f"PRAGMA table_info({t})")]
        tcol = "doc_table" if "doc_table" in cols else ("table_no" if "table_no" in cols else None)
        if not tcol:
            continue
        for sid, tn, n in conn.execute(f"SELECT {col}, {tcol}, COUNT(*) FROM {t} WHERE rev_id=? GROUP BY 1, 2", (rev,)):
            hit[(sid, int(tn) if tn is not None else 0)][t] += n
    for sid, tn, n in conn.execute("SELECT source_id, doc_table, COUNT(*) FROM field_evidence WHERE rev_id=? "
                                   "AND doc_table IS NOT NULL GROUP BY 1, 2", (rev,)):
        hit[(sid, int(tn))]["field_evidence"] += n
    by_table, _bd = seed_refs()
    for key, c in by_table.items():
        for name, n in c.items():
            hit[key]["seed:" + name] += n
    pscope = {(s, int(t)): (sc, why) for s, t, sc, why in
              conn.execute("SELECT source_id, table_no, scope, scope_reason FROM prob_tables WHERE rev_id=?", (rev,))}
    st = {}
    for r in json.loads((ROOT / "data/heroes_kr/seeds/structured_tables.json").read_text(encoding="utf-8")):
        st.setdefault((r["doc"], int(r["table"])), (r["kind"], r["status"]))
    docs = {d["doc_id"]: d for d in _read("documents.csv")}
    rows = []
    for t in tables:
        key = (t["doc_id"], int(t["table_no"]))
        h = hit.get(key, Counter())
        db_n = sum(v for k, v in h.items() if k != "field_evidence" and not k.startswith("seed:"))
        seed_n = sum(v for k, v in h.items() if k.startswith("seed:"))
        n = max(db_n, seed_n)
        title = docs.get(t["doc_id"], {}).get("label", "")
        if key in pscope:
            cls, why = pscope[key]
            why = why or "확률표 색인(prob_tables) 분류"
        elif n:
            kind, s = st.get(key, (None, None))
            cls = {"TEST_SERVER": "범위 외", "SUPERSEDED": "구버전"}.get(s, "적용")
            why = f"구조 표 {kind} · {s}" if kind else "정규화 반영"
        elif "테스트 서버" in title:
            cls, why = "범위 외", "테스트 서버 변경점"
        elif int(t["grid_rows"] or 0) <= 1:
            cls, why = "범위 외", "머리행만 있는 표"
        else:
            cls, why = "범위 외", "성장·재화 수치 표가 아님(안내·일정·보상 설명)"
        rows.append([t["doc_id"], t["table_no"], (t.get("heading") or "")[:60], t["tr_count"], t["grid_rows"],
                     t["grid_cols"], t["origin_cells"], n, h.get("field_evidence", 0),
                     ";".join(f"{k}:{v}" for k, v in sorted(h.items()) if k.startswith("seed:")), cls, why])
    hdr = ["doc_id", "table_no", "heading", "tr_count", "grid_rows", "grid_cols", "origin_cells", "records",
           "field_evidence", "seed_records", "class", "reason"]
    return hdr, rows


def resample(conn, rev):
    """정규화 수치 중 원문 셀 좌표가 있는 행에서 고정 시드로 10%(최소 5)를 뽑아 원문 셀을 독립 판독해 대조한다."""
    cells = {}
    for c in _read("cells.csv"):
        r0, c0 = int(c["r"]), int(c["c"])
        for dr in range(int(c["rowspan"] or 1)):
            for dc in range(int(c["colspan"] or 1)):
                cells.setdefault((c["doc_id"], int(c["table_no"]), r0 + dr, c0 + dc), (c["text"], c.get("struck") or ""))
    pop = []
    for a, i, q, s, t, r, cc in conn.execute(
            "SELECT action_id, item_id, qty, source_id, doc_table, doc_row, doc_col FROM cost_lines WHERE rev_id=? "
            "AND doc_col IS NOT NULL ORDER BY 1, 2", (rev,)):
        pop.append(("cost_lines", f"{a}|{i}", q, s, t, r, cc))
    for s, t, r, cc, pct in conn.execute(
            "SELECT source_id, table_no, row_no, col_no, pct FROM prob_lines WHERE rev_id=? AND pct IS NOT NULL "
            "ORDER BY 1, 2, 3, 4", (rev,)):
        pop.append(("prob_lines", f"{s}:{t}:{r}:{cc}", pct, s, t, r, cc))
    for k, s, t, r, cc in conn.execute(
            "SELECT fact_key, source_id, doc_table, doc_row, doc_col FROM field_evidence WHERE rev_id=? AND "
            "fact_table='master_enhance_curves' AND field='success_rate_pct' AND doc_col IS NOT NULL ORDER BY 1, 2", (rev,)):
        v = conn.execute("SELECT success_rate_pct FROM master_enhance_curves WHERE rev_id=? AND curve_id=?",
                         (rev, k)).fetchone()
        if v and v[0] is not None:
            pop.append(("master_enhance_curves", k, v[0], s, t, r, cc))
    n = max(RESAMPLE_MIN, -(-int(len(pop) * RESAMPLE_FRAC * 100) // 100))
    pick = random.Random(RESAMPLE_SEED).sample(pop, min(n, len(pop)))
    rows = []
    for tbl, key, val, s, t, r, cc in sorted(pick, key=lambda x: (x[0], x[1])):
        text, struck = cells.get((s, int(t), int(r), int(cc)), (None, ""))
        # 구버전(SUPERSEDED) 값은 같은 셀의 취소선 부분에서 읽는다
        raw = struck if ":SUPERSEDED:" in key else text
        got = _num(raw)
        try:
            want = float(val)
        except (TypeError, ValueError):
            want = None
        ok = got is not None and want is not None and abs(got - want) < 1e-9
        rows.append([tbl, key, s, t, r, cc, val, (raw or "")[:40], "일치" if ok else ("판독 불가" if got is None else "불일치")])
    hdr = ["fact_table", "fact_key", "source_id", "doc_table", "doc_row", "doc_col", "db_value", "raw_cell", "result"]
    return hdr, rows, len(pop)


# ---------------------------------------------------------------- R26 품목 생산/소비 연결
def item_coverage(conn, rev):
    name = dict(conn.execute("SELECT item_id, name FROM master_items WHERE rev_id=?", (rev,)).fetchall())
    kind = dict(conn.execute("SELECT item_id, kind FROM master_items WHERE rev_id=?", (rev,)).fetchall())
    prod, cons = defaultdict(list), defaultdict(list)
    fixed, prob_only, unknown_qty, periodic = set(), set(), set(), set()
    for rid, k, per, sid, iid, q, qmin, p in conn.execute(
            "SELECT r.rule_id, r.kind, r.period, r.source_id, l.item_id, l.qty, l.qty_min, l.prob_pct FROM reward_rules r "
            "JOIN reward_lines l USING(rev_id, rule_id) WHERE r.rev_id=? AND r.status='OFFICIAL' AND l.status IN "
            "('OFFICIAL','QTY_PROB_UNVERIFIED','PROB_UNVERIFIED','DRAW_UNVERIFIED')", (rev,)):
        prod[iid].append(f"보상 {k}({sid})")
        if q is None and qmin is None:
            unknown_qty.add(iid)
        elif p is not None:
            prob_only.add(iid)
        else:
            fixed.add(iid)
            if k in ("period_mission", "weekly_raid_choice", "tower_floor", "battle_gold") or per:
                periodic.add(iid)
    for iid, pid, sh, sid in conn.execute("SELECT item_id, price_item_id, shop, source_id FROM master_seals_shops "
                                          "WHERE rev_id=? AND status='OFFICIAL'", (rev,)):
        prod[iid].append(f"상점 {sh}({sid})")
        fixed.add(iid)
        if pid:
            cons[pid].append(f"상점 대금 {sh}({sid})")
    for k, i, o, f, sid in conn.execute("SELECT kind, input_item_id, output_item_id, fee_item_id, source_id FROM conversions "
                                        "WHERE rev_id=? AND status='OFFICIAL'", (rev,)):
        prod[o].append(f"전환 {k}({sid})")
        fixed.add(o)
        cons[i].append(f"전환 투입 {k}({sid})")
        if f:
            cons[f].append(f"전환 수수료 {k}({sid})")
    for a, iid, sid in conn.execute("SELECT action_id, item_id, source_id FROM cost_lines WHERE rev_id=? AND "
                                    "status='OFFICIAL'", (rev,)):
        cons[iid].append(f"성장 비용 {a.split(':')[0]}({sid})")
    for rid, iid, k, sid in conn.execute("SELECT r.recipe_id, l.item_id, r.kind, r.source_id FROM master_recipes r "
                                         "JOIN recipe_lines l USING(rev_id, recipe_id) WHERE r.rev_id=? AND "
                                         "r.status='OFFICIAL'", (rev,)):
        cons[iid].append(f"제작·승급 재료 {k}({sid})")
    by_name = {v: k for k, v in name.items()}
    for prod_name, k, sid in conn.execute("SELECT product, kind, source_id FROM master_recipes WHERE rev_id=? AND "
                                          "status='OFFICIAL' AND kind IN ('upgrade','recipe','required_material')", (rev,)):
        iid = by_name.get(prod_name)
        if iid:
            prod[iid].append(f"제작·승급 산출 {k}({sid})")
            fixed.add(iid)
    linked = set()
    for iid, link, sid in conn.execute("SELECT item_id, link, source_id FROM item_links WHERE rev_id=? AND "
                                       "status='OFFICIAL'", (rev,)):
        if link == "source":
            prod[iid].append(f"획득처 문장({sid})")
            linked.add(iid)
        else:
            cons[iid].append(f"사용처 문장({sid})")
    box_of = {}
    for s, tn, title in conn.execute("SELECT source_id, table_no, title FROM prob_tables WHERE rev_id=? AND scope='적용'",
                                     (rev,)):
        m = re.search(r"\d+\.\s*(.+)$", title or "")
        bid = by_name.get(m.group(1).strip()) if m else None
        if bid:
            box_of[(s, tn)] = bid
            cons[bid].append(f"개봉 확률표({s} 표{tn})")
    for s, tn, keys in conn.execute("SELECT source_id, table_no, keys_json FROM prob_lines WHERE rev_id=? AND "
                                    "class='적용'", (rev,)):
        for v in json.loads(keys or "{}").values():
            iid = by_name.get(v)
            if iid:
                b = box_of.get((s, tn))
                prod[iid].append(f"확률표({s}" + (f" · {name[b]} 개봉)" if b else ")"))
                prob_only.add(iid)
    rows = []
    for iid in sorted(set(prod) | set(cons), key=lambda x: name.get(x, x)):
        p, c = prod.get(iid, []), cons.get(iid, [])
        if not p:
            cls, why = "계산 불가", "공식 생산처 없음(소비만 확인)"
        elif iid in periodic:
            cls, why = "시간별 실행 가능", "주기·완수 보상(일·주·층·전투 완수) 고정 수량 · 플레이 시간 배치는 SCENARIO"
        elif iid in fixed:
            cls, why = "1회 수지 검산만", "교환·전환·1회 보상 고정 수량(입력 보유량에 의존)"
        elif iid in prob_only:
            cls, why = "가정 필요", "확률 지급만 확인(시행 빈도·회당 기회 수 미공개)"
        elif iid in unknown_qty:
            cls, why = "가정 필요", "지급 목록만 공개(수량·확률 미공개)"
        elif iid in linked:
            cls, why = "가정 필요", "획득처 문장만 공개(수량·확률 미공개)"
        else:
            cls, why = "가정 필요", "지급 목록만 공개(수량·확률 미공개)"
        rows.append([iid, name.get(iid), kind.get(iid), len(p), len(c), " / ".join(sorted(set(p)))[:300],
                     " / ".join(sorted(set(c)))[:300], cls, why])
    hdr = ["item_id", "name", "kind", "producers", "consumers", "producer_list", "consumer_list", "class", "reason"]
    return hdr, rows


# ---------------------------------------------------------------- R27 체계별 전후
SYSTEMS = [
    # (체계, 45차 가상 팩에서 해당 슬롯을 고르는 함수, 공식 DB 질의)
    ("액세서리 강화", lambda k: k.startswith("acc_enh"),
     "SELECT COUNT(*) FROM cost_lines WHERE rev_id=? AND status='OFFICIAL' AND action_id LIKE 'acc:%'",
     "SELECT COUNT(*) FROM master_enhance_curves WHERE rev_id=? AND status='OFFICIAL' AND family='accessory'"),
    ("장비 강화", lambda k: k.startswith("enh_"),
     "SELECT COUNT(*) FROM cost_lines WHERE rev_id=? AND status='OFFICIAL' AND action_id LIKE 'gear:%'",
     "SELECT COUNT(*) FROM master_enhance_curves WHERE rev_id=? AND status='OFFICIAL' AND family IN ('weapon','armor')"),
    ("아이템 강화(강화 표)", lambda k: False,
     "SELECT COUNT(*) FROM cost_lines WHERE rev_id=? AND status='OFFICIAL' AND action_id LIKE 'item:%'",
     "SELECT COUNT(*) FROM master_enhance_curves WHERE rev_id=? AND status='OFFICIAL' AND family='item'"),
    ("연마", lambda k: k.startswith("polish_"),
     "SELECT COUNT(*) FROM recipe_lines l JOIN master_recipes r USING(rev_id, recipe_id) WHERE r.rev_id=? AND "
     "r.status='OFFICIAL' AND r.kind IN ('polish_cost','polish_stat')", None),
    ("제작·승급", lambda k: k.startswith(("craft_", "promote_")),
     "SELECT COUNT(*) FROM recipe_lines l JOIN master_recipes r USING(rev_id, recipe_id) WHERE r.rev_id=? AND "
     "r.status='OFFICIAL' AND r.kind NOT IN ('polish_cost','polish_stat')", None),
    ("인챈트 복구", lambda k: False,
     "SELECT COUNT(*) FROM cost_lines WHERE rev_id=? AND status='OFFICIAL' AND action_id LIKE 'restore:%'", None),
    ("상점·교환", lambda k: False, "SELECT COUNT(*) FROM master_seals_shops WHERE rev_id=? AND status='OFFICIAL'",
     "SELECT COUNT(*) FROM conversions WHERE rev_id=? AND status='OFFICIAL'"),
    ("보상(미션·탑·레이드·도약·영웅의 길)", lambda k: False,
     "SELECT COUNT(*) FROM reward_lines WHERE rev_id=? AND status='OFFICIAL'", None),
    ("확률표", lambda k: False, "SELECT COUNT(*) FROM prob_lines WHERE rev_id=? AND class='적용'", None),
    ("성장 효과(결사대·아인라허·원정단·가호)", lambda k: False,
     "SELECT COUNT(*) FROM stat_effects WHERE rev_id=?", "SELECT COUNT(*) FROM content_points WHERE rev_id=?"),
    ("레벨(90~115) 기본 능력치·보급", lambda k: False,
     "SELECT COUNT(*) FROM level_stat_bonuses WHERE rev_id=?",
     "SELECT COUNT(*) FROM table_facts WHERE rev_id=? AND kind='supply_gear'"),
]


def before_after(conn, rev):
    vp = json.loads((ROOT / "packs/vindictus_mmo.json").read_text(encoding="utf-8"))
    rows = []
    for name_, pick, q1, q2 in SYSTEMS:
        slots = 0
        for k, inv in vp["investments"].items():
            if pick(k):
                slots += len(inv.get("cost") or {}) + (1 if "chance" in inv else 0)
        after = conn.execute(q1, (rev,)).fetchone()[0] + (conn.execute(q2, (rev,)).fetchone()[0] if q2 else 0)
        replaced = slots if (slots and after) else 0
        rows.append([name_, 0, slots, after, after - 0, replaced,
                     "가상 팩(vindictus_mmo)은 그대로 둠 · 공식값은 마영전 KR DB·팩에만" if slots else "45차 가상 팩에 해당 슬롯 없음"])
    hdr = ["system", "before_official_values", "before_virtual_slots", "after_official_values", "net_official_added",
           "virtual_slots_with_official_counterpart", "note"]
    return hdr, rows


# ---------------------------------------------------------------- R28 경로 검산
def _seg(path, step, kind, what, value, basis):
    return [path, step, kind, what, value, basis]


def path_checks(conn, rev):
    """D의 세 경로를 구간별로 다시 계산한다. kind: 공식(OFFICIAL 행만) / 가정(FIXTURE·SCENARIO) / 미확인(계산 막힘).
    원장은 growthsim.heroes_kr.ledger를 쓰되, 기대 비교값은 DB 행을 별도 질의로 읽어 대조한다."""
    from datetime import datetime
    from decimal import Decimal
    from growthsim.heroes_kr.ledger import KST, Blocked, Ledger
    from growthsim.heroes_kr.scenarios import shop_line

    q = lambda s, *a: conn.execute(s, (rev,) + a).fetchall()
    rows = []
    t0 = datetime(2026, 12, 21, 10, 0, tzinfo=KST)

    # 경로 1: 고정 지급 → 교환 → 성장 (G136 탑 5층 · G100 인장 상점 · G70 100레벨 액세서리)
    P = "1 고정 지급→교환→성장"
    (t5q, t5s), = q("SELECT l.qty, r.source_id FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) "
                    "WHERE l.rev_id=? AND r.rule_id='tower:5' AND r.status='OFFICIAL'")
    rows.append(_seg(P, 1, "공식", "미혹의 탑 보통 5층 최초 보상 용사의 인장", t5q, f"{t5s} reward_rules tower:5"))
    ch = q("SELECT COUNT(*) FROM reward_rules WHERE rev_id=? AND rule_id LIKE 'tower:%' AND subject LIKE '%도전%'")[0][0]
    rows.append(_seg(P, 2, "공식", "도전 모드 지급 규칙 수(지급 없음 = 0)", ch, f"{t5s} 보통 모드만 지급 표"))
    per, price, lq, lp, ss = q("SELECT s.qty_per_purchase, s.price, s.limit_qty, s.limit_period, s.source_id "
                               "FROM master_seals_shops s JOIN master_items i ON i.rev_id=s.rev_id AND i.item_id=s.item_id "
                               "WHERE s.rev_id=? AND i.name='봉인의 힘: 파편' AND s.status='OFFICIAL'")[0]
    rows.append(_seg(P, 3, "공식", f"파편 {per}개 = 용사의 인장 {price} (한도 {lq}/{lp})", f"{per}/{price}", f"{ss} 상점"))
    rows.append(_seg(P, 4, "가정", "기초 보유 용사의 인장(지시서 입력)", price - t5q, "FIXTURE · 지시서 예시 1"))
    for base in (price - t5q, 0):
        L = Ledger(conn, rev, t0)
        if base:
            L.grant(0, "c1", "용사의 인장", base, "FIXTURE 기초")
        L.claim_rule(1, "c1", "tower:5", request_id="t5")
        try:
            L.buy(2, "c1", shop_line(conn, rev, "용사의 인장 교환상점", "봉인의 힘: 파편"))
            got = f"구매 성공 · 파편 {L.usable('c1', '봉인의 힘: 파편')}"
        except Blocked as e:
            got = f"막힘: {e.reason}"
        if base:
            L.add_gear("acc", 100, 0)
            for nm, v in (("골드", 10 ** 7), ("AP", 999), ("강화의 비약", 99), ("여명의 광석", 99)):
                L.grant(2, "c1", nm, v, "FIXTURE 비교용 충분 보유(파편 외 비용)")
            for k in range(3):
                L.enhance(3 + k, "c1", "acc", request_id=f"e{k}", outcome="success")
            used = sum(r[0] for r in q("SELECT l.qty FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND "
                                       "i.item_id=l.item_id WHERE l.rev_id=? AND l.status='OFFICIAL' AND i.name='봉인의 힘: 파편' "
                                       "AND l.action_id IN ('acc:100:0','acc:100:1','acc:100:2')"))
            got += f" → +3 후 파편 {L.usable('c1', '봉인의 힘: 파편')} (G70 소요 {used})"
        rows.append(_seg(P, 5 if base else 6, "공식+가정" if base else "공식",
                         f"기초 {base} + 탑 5층 → 교환 → 100레벨 +0→+3(성공 고정)", got, "원장 재생(ledger)"))

    # 경로 2: 확률 생산 → 성장 (PR23 채광 9결과 · PR22 상자1 뉴에라의 가죽)
    P = "2 확률 생산→성장"
    oc = q("SELECT o.line_no, i.name, o.qty, o.pct FROM outcome_lines o JOIN master_items i ON i.rev_id=o.rev_id "
           "AND i.item_id=o.item_id WHERE o.rev_id=? ORDER BY o.line_no, i.name")
    outcomes = {}
    for ln, nm, qq, pct in oc:
        outcomes.setdefault(ln, [Decimal(pct), []])[1].append((nm, qq))
    ev = defaultdict(Decimal)
    for p, items in outcomes.values():
        for nm, qq in items:
            ev[nm] += Decimal(qq) * p / 100
    total = sum(p for p, _ in outcomes.values())
    for nm, v in sorted(ev.items()):
        rows.append(_seg(P, 1, "공식", f"채광 1회 기대 {nm}", f"{v.normalize()}",
                         f"PR23 결과 {len(outcomes)}가지 · 확률 합 {total:f}%"))
    rng = random.Random(RESAMPLE_SEED)
    tot, N = defaultdict(int), 1000
    scale = 10 ** 4                     # 확률 표기 소수 4자리 → 정수 추첨(1/1,000,000)
    for _ in range(N):
        x, acc = rng.randrange(int(total * scale)), 0
        for p, items in outcomes.values():
            acc += int(p * scale)
            if x < acc:
                for nm, qq in items:
                    tot[nm] += qq
                break
    for nm in sorted(tot):
        rows.append(_seg(P, 2, "공식(추첨)", f"채광 {N:,}회 시드 {RESAMPLE_SEED} {nm} 합계(기대 {(ev[nm] * N).normalize()})",
                         tot[nm], "결과 단위 정수 추첨"))
    pct = q("SELECT pct FROM prob_lines WHERE rev_id=? AND source_id='PR22' AND table_no=1 AND keys_json LIKE '%뉴에라의 가죽%'")
    price = q("SELECT s.price, p.name, s.limit_qty, s.limit_period, s.source_id FROM master_seals_shops s JOIN master_items i "
              "ON i.rev_id=s.rev_id AND i.item_id=s.item_id JOIN master_items p ON p.rev_id=s.rev_id AND p.item_id=s.price_item_id "
              "WHERE s.rev_id=? AND i.name LIKE '%칠흑빛 비밀의 상자1' AND s.status='OFFICIAL'")
    need = q("SELECT l.qty FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id "
             "WHERE l.rev_id=? AND l.status='OFFICIAL' AND l.action_id='acc:115:0' AND i.name='뉴에라의 가죽'")
    if pct and price and need:
        p = Decimal(pct[0][0])
        rows.append(_seg(P, 3, "공식", "칠흑빛 비밀의 상자1 → 뉴에라의 가죽 확률(%)", pct[0][0], "PR22 표1"))
        rows.append(_seg(P, 4, "공식", f"상자1 가격 {price[0][1]} {price[0][0]} · 한도 {price[0][2]}/{price[0][3]}",
                         price[0][0], f"{price[0][4]} 상점"))
        exp = (Decimal(need[0][0]) / (p / 100)).quantize(Decimal("0.1"))
        rows.append(_seg(P, 5, "공식(기대값)", f"115레벨 +0→+1 가죽 {need[0][0]}개 기대 상자 수", exp,
                         "G70 비용 ÷ PR22 확률 · 상자 1개당 가죽 1개(구성 수량 표기 기준)"))
        lim_q, lim_p = price[0][2], price[0][3]
        if lim_q and lim_p == "day":
            rows.append(_seg(P, 5, "공식(기대값)", f"구매 한도 {lim_q}/일 기준 기대 일수 · 기대 {price[0][1]}",
                             f"{(exp / lim_q).quantize(Decimal('0.1'))}일 · {(exp * price[0][0]).quantize(Decimal('1'))}",
                             "45차 앱 엔진은 콘텐츠 입장 비용·달력 일일 한도 열이 없어 실행 팩에는 넣지 않음(무비용·무제한 구매로 왜곡 방지)"))
    rows.append(_seg(P, 6, "미확인", "채광 입장 비용·회당 시간·일일 횟수", "", "공식 표 없음 → 시간 실행은 SCENARIO 분 가정 필요"))

    # 경로 3: 기간 보상 → 선택·개봉 → 투자 (G158)
    P = "3 기간 보상→선택·개봉→투자"
    wr = q("SELECT r.subject, l.qty, i.name, r.source_id FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
           "JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id WHERE r.rev_id=? AND r.rule_id='weekly_raid:1'")
    cr = q("SELECT offered, choose, share_group, claim_after_reset FROM claim_rules WHERE rev_id=? AND claim_id='weekly_raid_choice'")
    if wr:
        rows.append(_seg(P, 1, "공식", f"{wr[0][0]} → {wr[0][2]}", wr[0][1], f"{wr[0][3]} weekly_raid:1"))
    if cr:
        rows.append(_seg(P, 2, "공식", f"주간 레이드 선택 {cr[0][0]}개 중 {cr[0][1]} · 공유 {cr[0][2]}", cr[0][1],
                         f"claim_rules · 지난 주 수령: {cr[0][3]}"))
    og = q("SELECT l.qty, r.source_id FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) WHERE r.rev_id=? "
           "AND r.kind='battle_gold' AND r.subject='오르나 레이드' AND r.status='OFFICIAL'")
    if og:
        rows.append(_seg(P, 3, "공식", "오르나 레이드 완수 골드(회당)", og[0][0], f"{og[0][1]} 표30"))
    e115 = q("SELECT l.qty FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id "
             "WHERE l.rev_id=? AND l.status='OFFICIAL' AND l.action_id='acc:115:0' AND i.name='고급 강화의 비약'")
    if e115:
        rows.append(_seg(P, 4, "공식", "115레벨 +0→+1 고급 강화의 비약 소요", e115[0][0], "G70"))
    rows.append(_seg(P, 5, "가정", "10개 묶음 상자 1개 = 고급 강화의 비약 10개", 10, "품목명 표기 해석(구성표 미공개 시 SCENARIO)"))
    rows.append(_seg(P, 6, "가정", "오르나 1회 소요 분", 15, "SCENARIO · 공식 소요 시간 없음"))

    # 예외·조건(부스트·연마 배수·정령/능력 조건)
    P = "예외·조건"
    for lid, subj, qty, per_, sc in q("SELECT limit_id, subject, qty, period, share_scope FROM limit_rules WHERE rev_id=? "
                                       "AND kind='use_cap' ORDER BY limit_id"):
        rows.append(_seg(P, 1, "공식", f"{subj} 사용 한도", f"{qty}/{per_}", f"G157 · {sc}"))
    nb = q("SELECT COUNT(*) FROM reward_lines WHERE rev_id=? AND boost_doubles_prob=1")[0][0]
    rows.append(_seg(P, 2, "공식", "코어 부스트 시 확률 2배 표시 전리품 줄 수(수량·기본 확률은 미공개)", nb, "G95 등"))
    pm = q("SELECT pct FROM prob_lines WHERE rev_id=? AND source_id='PR53' AND table_no=1 ORDER BY row_no")
    if len(pm) == 3:
        e = sum(Decimal(m) * Decimal(p) / 100 for m, (p,) in zip((1, 2, 3), pm))
        rows.append(_seg(P, 3, "공식", "연마 배수 1/2/3배 기대값", f"{e.normalize()}", "PR53 표1 " + "/".join(p for p, in pm)))
    for kind_, label in (("polish_cost", "연마 비용"), ("polish_stat", "연마 능력치"), ("required_material", "정령·주입 필요 재료")):
        n = q("SELECT COUNT(*) FROM master_recipes WHERE rev_id=? AND status='OFFICIAL' AND kind=?", kind_)[0][0]
        rows.append(_seg(P, 4, "공식", f"{label} 레시피 수", n, "master_recipes"))
    return ["path", "step", "kind", "what", "value", "basis"], rows


# ---------------------------------------------------------------- 논리 테이블 대응표·테이블별 레코드 수
def mapping_csv(conn):
    from tools.heroes46.mapping import M
    cols = {t: {d[1] for d in conn.execute(f"PRAGMA table_info({t})")}
            for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    rows = []
    for lt, lf, it, ic, how, note in M:
        if it in cols:
            missing = [c for c in ic.split("+") if c and c not in cols[it]]
            check = "열 확인" if not missing else "없는 열: " + ",".join(missing)
        else:
            check = "DB 밖(" + (it or "없음") + ")"
        rows.append([lt, lf, it, ic, how, check, note])
    return ["logical_table", "logical_field", "implemented_table", "implemented_columns", "mapping", "schema_check",
            "note"], rows


def table_counts(conn, rev):
    rows = []
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        cols = {d[1] for d in conn.execute(f"PRAGMA table_info({t})")}
        if "rev_id" not in cols:
            continue
        n = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE rev_id=?", (rev,)).fetchone()[0]
        by = ""
        if "status" in cols:
            by = " / ".join(f"{k or '-'} {v}" for k, v in conn.execute(
                f"SELECT status, COUNT(*) FROM {t} WHERE rev_id=? GROUP BY 1 ORDER BY 2 DESC", (rev,)))
        rows.append([t, n, by])
    return ["table", "records", "by_status"], rows


# ---------------------------------------------------------------- 최종 보고 첫 표(영역별)
# (영역, 첨부 기준표 행 수 파일, 공식 행 질의, 관련 품목 질의, 미확인 사유)
_ACC_ITEMS = ("SELECT DISTINCT item_id FROM cost_lines WHERE rev_id=? AND status='OFFICIAL' AND action_id LIKE 'acc:%'")
AREAS = [
    ("레벨 성장·보급 장비", [], "SELECT (SELECT COUNT(*) FROM level_stat_bonuses WHERE rev_id=?1) + "
     "(SELECT COUNT(*) FROM table_facts WHERE rev_id=?1 AND kind='supply_gear')", None,
     "레벨별 필요 경험치 표를 모은 문서에서 못 찾음(25전이 NULL, README 「정정」) · 보급표는 2025-12-18 가이드 기준"),
    ("전투별 전리품", [], "SELECT COUNT(*) FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 "
     "AND r.kind IN ('battle_loot','loot_list') AND r.status='OFFICIAL'",
     "SELECT DISTINCT l.item_id FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 "
     "AND r.kind IN ('battle_loot','loot_list','battle_gold')",
     "회당 수량·확률 미공개(목록만 공개) · 완수 골드 9전투만 수량 공개"),
    ("아이템 획득처·사용처", [], "SELECT COUNT(*) FROM item_links WHERE rev_id=?1 AND status='OFFICIAL'",
     "SELECT DISTINCT item_id FROM item_links WHERE rev_id=?1", "획득처 문장만(수량 없음)"),
    ("일일·주간·월간 보상", [], "SELECT COUNT(*) FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 "
     "AND r.kind IN ('period_mission','weekly_raid_choice','tower_floor','grade_reward','reward_change') AND r.status='OFFICIAL'",
     "SELECT DISTINCT l.item_id FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 "
     "AND r.kind IN ('period_mission','weekly_raid_choice','tower_floor','grade_reward','reward_change')",
     "콘텐츠 소요 시간 미공개(분은 SCENARIO) · 입장 횟수는 모은 문서에서 못 찾음(README 「정정」)"),
    ("인장 획득·교환상점", [], "SELECT (SELECT COUNT(*) FROM master_seals_shops WHERE rev_id=?1 AND status='OFFICIAL') + "
     "(SELECT COUNT(*) FROM conversions WHERE rev_id=?1 AND status='OFFICIAL')",
     "SELECT item_id FROM master_seals_shops WHERE rev_id=?1 UNION SELECT price_item_id FROM master_seals_shops WHERE rev_id=?1 "
     "UNION SELECT input_item_id FROM conversions WHERE rev_id=?1 UNION SELECT output_item_id FROM conversions WHERE rev_id=?1",
     "일부 상점 한도 문구 미해석(UNPARSED)·이미지 상점표 판독 보류"),
    ("장비 강화(단계별 비용·확률)", [], "SELECT (SELECT COUNT(*) FROM cost_lines WHERE rev_id=?1 AND status='OFFICIAL' AND action_id NOT LIKE 'acc:%') + "
     "(SELECT COUNT(*) FROM master_enhance_curves WHERE rev_id=?1 AND status='OFFICIAL' AND family<>'accessory') + "
     "(SELECT COUNT(*) FROM bonus_curves WHERE rev_id=?1 AND family<>'accessory')",
     "SELECT DISTINCT item_id FROM cost_lines WHERE rev_id=?1 AND action_id NOT LIKE 'acc:%'", "재료 생산처(전리품 수량) 미공개"),
    ("액세서리 강화", ["accessory_costs.csv", "accessory_curves.csv", "accessory_bonus.csv"],
     "SELECT (SELECT COUNT(*) FROM cost_lines WHERE rev_id=?1 AND status='OFFICIAL' AND action_id LIKE 'acc:%') + "
     "(SELECT COUNT(*) FROM master_enhance_curves WHERE rev_id=?1 AND status='OFFICIAL' AND family='accessory') + "
     "(SELECT COUNT(*) FROM bonus_curves WHERE rev_id=?1 AND family='accessory')",
     _ACC_ITEMS.replace("rev_id=?", "rev_id=?1"), "AP 공식 생산처 없음 · 뉴에라의 가죽은 확률 상자(PR22)만"),
    ("연마·인챈트·정령", [], "SELECT (SELECT COUNT(*) FROM master_recipes WHERE rev_id=?1 AND status='OFFICIAL' AND kind IN "
     "('polish_cost','polish_stat','required_material','material_matrix')) + (SELECT COUNT(*) FROM cost_lines WHERE rev_id=?1 "
     "AND status='OFFICIAL' AND action_id LIKE 'restore:%') + (SELECT COUNT(*) FROM prob_lines WHERE rev_id=?1 AND class='적용')",
     "SELECT DISTINCT l.item_id FROM recipe_lines l JOIN master_recipes r USING(rev_id, recipe_id) WHERE r.rev_id=?1 AND r.kind IN "
     "('polish_cost','polish_stat','required_material','material_matrix')", "인챈트 스크롤 획득 확률·정령 합성 결과 일부 이미지 표"),
    ("제작 레시피·전문기술", [], "SELECT (SELECT COUNT(*) FROM master_recipes WHERE rev_id=?1 AND status='OFFICIAL' AND kind IN "
     "('upgrade','recipe','material_list','recipe_proficiency_change','commission_material_change','accessory_material_change',"
     "'new_material_source')) + (SELECT COUNT(*) FROM reward_rules WHERE rev_id=?1 AND kind='profession_bonus' AND status='OFFICIAL') + "
     "(SELECT COUNT(*) FROM table_facts WHERE rev_id=?1 AND kind='profession_grades')",
     "SELECT DISTINCT l.item_id FROM recipe_lines l JOIN master_recipes r USING(rev_id, recipe_id) WHERE r.rev_id=?1 AND r.kind NOT IN "
     "('polish_cost','polish_stat','required_material','material_matrix')", "숙련도 경험치·제작 성공률 미공개"),
    ("결사대·아인라허·원정단", [], "SELECT (SELECT COUNT(*) FROM stat_effects WHERE rev_id=?1) + (SELECT COUNT(*) FROM content_points "
     "WHERE rev_id=?1) + (SELECT COUNT(*) FROM table_facts WHERE rev_id=?1 AND kind='ein_titles')", None,
     "효과는 능력치(재화 아님) · 아인라허 메달 획득 사건 미공개"),
    ("영웅의 길·영웅의 도약", [], "SELECT COUNT(*) FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 "
     "AND r.kind IN ('leap_mission','leap_bundle','hero_road_completion') AND r.status='OFFICIAL'",
     "SELECT DISTINCT l.item_id FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 "
     "AND r.kind IN ('leap_mission','leap_bundle','hero_road_completion')", "시즌3 완료 보상은 120레벨(창 밖) · 미션 소요 시간 미공개"),
    ("상자·선택 보상", ["../official/ability_crosscheck.csv", "../official/mining_crosscheck.csv"],
     "SELECT (SELECT COUNT(*) FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 AND r.kind IN "
     "('box_open','box_contents')) + (SELECT COUNT(*) FROM prob_lines WHERE rev_id=?1) + (SELECT COUNT(*) FROM outcome_lines WHERE rev_id=?1)",
     "SELECT DISTINCT l.item_id FROM reward_lines l JOIN reward_rules r USING(rev_id, rule_id) WHERE r.rev_id=?1 AND r.kind IN "
     "('box_open','box_contents')", "이미지 표 확률 공개분 판독 보류 · 일부 상자 구성 확률 미공개(목록만)"),
]


def area_summary(conn, rev, cov_rows):
    cov = {r[0]: r for r in cov_rows}       # item_id → [.., producers, consumers, .., class, reason]
    rows = []
    for name_, ref_files, q_off, q_items, why in AREAS:
        before = sum(max(0, len((ROOT / "data/heroes_kr/ref" / f).read_text(encoding="utf-8-sig").splitlines()) - 1)
                     for f in ref_files)
        after = conn.execute(q_off, {"1": rev}).fetchone()[0] if "?1" in q_off else conn.execute(q_off, (rev,)).fetchone()[0]
        if q_items:
            ids = {r[0] for r in conn.execute(q_items, {"1": rev}) if r[0]}
            linked = sum(1 for i in ids if i in cov and int(cov[i][3]) > 0 and int(cov[i][4]) > 0)
            timed = sum(1 for i in ids if i in cov and cov[i][7] == "시간별 실행 가능")
            link_txt, time_txt = f"{linked}/{len(ids)}", f"{timed}/{len(ids)}"
        else:
            link_txt, time_txt = "해당 없음(능력치 효과)", "해당 없음"
        rows.append([name_, f"45차 팩 0 · 첨부 기준표 {before}행" if before else "45차 팩 0", after, link_txt, time_txt, why])
    return ["영역", "기존 공식값", "이번에 확인한 고유 공식값", "생산·소비 연결 품목", "실제 시간까지 계산 가능", "미확인 사유"], rows


# ---------------------------------------------------------------- 데이터 품질 엑셀
def quality_book(sheets):
    from datetime import datetime, timezone
    from growthsim.xlsx import SheetSpec, write_book
    specs = []
    for title, (hdr, rows) in sheets:
        widths = {i: min(60, max(8, max([len(str(hdr[i]))] + [len(str(r[i])) for r in rows[:300] if i < len(r)]) + 2))
                  for i in range(len(hdr))}
        specs.append(SheetSpec(title, [[(h, "header") for h in hdr]] + [list(r) for r in rows], widths=widths, freeze=(1, 0)))
    return write_book(specs, title="마영전 KR 90~115 데이터 품질(46차)",
                      created=datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc))


# ---------------------------------------------------------------- 검증 대기·커버리지
def backlog_csv(conn, rev):
    rows = conn.execute("SELECT backlog_id, domain, subject, field, status, reason, blocks, next_step FROM "
                        "verification_backlog WHERE rev_id=? ORDER BY domain, backlog_id", (rev,)).fetchall()
    return ["backlog_id", "domain", "subject", "field", "status", "reason", "blocks", "next_step"], [list(r) for r in rows]


def coverage_csv(conn, rev, inv_rows, cov_rows):
    c = db.counts(conn, rev) if hasattr(db, "counts") else {}
    rows = [["table", k, v] for k, v in sorted(c.items())]
    for s, n in sorted(Counter(r[-2] for r in inv_rows).items()):
        rows.append(["source_inventory", s, n])
    for s, n in sorted(Counter(r[-2] for r in cov_rows).items()):
        rows.append(["item_coverage", s, n])
    return ["scope", "key", "count"], rows


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    conn, rev = load()
    h, inv = source_inventory(conn, rev)
    print("source_inventory", _csv(OUT / "source_inventory.csv", h, inv), dict(Counter(r[-2] for r in inv)))
    h, rec = extraction_reconciliation(conn, rev)
    print("extraction_reconciliation", _csv(OUT / "extraction_reconciliation.csv", h, rec),
          dict(Counter(r[-2] for r in rec)))
    h, rs, pop = resample(conn, rev)
    print("resample", _csv(OUT / "resample_check.csv", h, rs), "of", pop, dict(Counter(r[-1] for r in rs)))
    h, cov = item_coverage(conn, rev)
    print("item_coverage", _csv(OUT / "item_coverage.csv", h, cov), dict(Counter(r[-2] for r in cov)))
    h, ba = before_after(conn, rev)
    print("before_after", _csv(OUT / "net_before_after.csv", h, ba))
    h, pc = path_checks(conn, rev)
    print("paths", _csv(OUT / "paths.csv", h, pc))
    h, mp = mapping_csv(conn)
    print("table_mapping", _csv(OUT / "table_mapping.csv", h, mp), dict(Counter(r[5][:5] for r in mp)))
    h, tc = table_counts(conn, rev)
    print("table_counts", _csv(OUT / "table_counts.csv", h, tc))
    h, bl = backlog_csv(conn, rev)
    print("verification_backlog", _csv(OUT / "verification_backlog.csv", h, bl))
    h, cv = coverage_csv(conn, rev, inv, cov)
    print("coverage", _csv(OUT / "coverage.csv", h, cv))
    h, sm = area_summary(conn, rev, cov)
    print("area_summary", _csv(OUT / "area_summary.csv", h, sm))
    hdr = lambda name: next(csv.reader(open(OUT / name, encoding="utf-8")))  # noqa: E731
    book = quality_book([("영역 요약", (h, sm)), ("테이블별 레코드", table_counts(conn, rev)),
                         ("논리 테이블 대응", mapping_csv(conn)), ("경로 검산(R28)", path_checks(conn, rev)),
                         ("출처 현황(R24)", (hdr("source_inventory.csv"), inv)),
                         ("추출 대조(R25)", (hdr("extraction_reconciliation.csv"), rec)),
                         ("표본 재검(R25)", (hdr("resample_check.csv"), rs)),
                         ("품목 연결(R26)", (hdr("item_coverage.csv"), cov)),
                         ("체계별 전후(R27)", (hdr("net_before_after.csv"), ba)),
                         ("검증 대기", (hdr("verification_backlog.csv"), bl)), ("커버리지", (hdr("coverage.csv"), cv))])
    (OUT / "heroes_kr_data_quality.xlsx").write_bytes(book)
    print("quality_xlsx", len(book))
    from tools.heroes46 import report
    print("audit_report", report.write(conn, rev, OUT))


if __name__ == "__main__":
    main()
