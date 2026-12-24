"""45차 원본 정책 양방향 편집: 엑셀 원본의 보상 정책 4표(유형정책·정책단계·정책계획·예외변경)를 웹과 엑셀 양쪽에서 고친다.

- 읽기: 원본 xlsx → 정책 표(키별 행). 판정은 언제나 같은 길 — 정책을 반영한 xlsx를 wbrun.compile_source로 컴파일해
  reward_policy.evaluate로 판정한다(웹 판이든 올린 엑셀이든 같은 함수).
- 쓰기(엑셀 받기): 원본 xlsx 바이트에서 정책 시트의 바뀐 칸만 고친다. 다른 시트·서식(s)·수식·목록·검증 규칙·표·추가 열은
  바이트 그대로 둔다. 행을 더하면 표 범위·필터·검증 범위를 늘린다. 판 정보(프로젝트·판·기준 해시·상태)는
  docProps/custom.xml 사용자 지정 속성에 넣는다(엑셀에서 저장해도 남는다).
- 3자 비교: 공통 기준판·현재 웹 판·올린 엑셀을 (표, 키, 칸) 단위로 비교한다. 키로만 잇는다(행 순서·표시 이름으로 잇지 않는다).
  기준판이 불분명하거나 다른 프로젝트 파일이면 어떤 변경도 자동 선택하지 않는다. 없는 행을 지우지 않는다(누락 ≠ 삭제).
- 제품 코드에 키·수치를 고정하지 않는다. 표 정의는 workbook.TABLES를 그대로 쓴다.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from xml.sax.saxutils import escape

from . import workbook as WB
from .xlsx import XlsxError, _rels, cell_ref, col_letter, read_book, split_ref

POLICY_TABLES = ("pol_types", "pol_stages", "pol_plans", "exceptions")
PROP_PREFIX = "growthsim."
CUSTOM_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
CUSTOM_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"


class PolicyFileError(ValueError):
    def __init__(self, message, problems=None):
        super().__init__(message)
        self.problems = problems or []


def fields(tid):
    return [c.key for c in WB.TABLES[tid]["cols"] if c.kind != "calc"]


def labels(tid):
    return {c.key: c.label for c in WB.TABLES[tid]["cols"]}


def norm(v):
    """비교용 정규화(엑셀 저장 형식 차이를 변경으로 보지 않게)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        return s or None
    if isinstance(v, (list, tuple)):
        out = [norm(x) for x in v]
        return out or None
    if isinstance(v, dict):
        return {k: norm(x) for k, x in sorted(v.items())} or None
    return v


# ------------------------------------------------------------------ 읽기
def _columns(book, tid):
    """(시트, 머리글 행, {칸: 열 번호}) 또는 None. workbook.read_rows와 같은 머리글 규칙."""
    tdef = WB.TABLES[tid]
    found = WB._find_table(book, tdef)
    if found is None:
        return None
    sh, hr, c0, c1 = found
    by = {}
    for c in tdef["cols"]:
        by[c.label] = c
        by[c.key] = c
    cols = {}
    for ci in range(c0, c1 + 1):
        cell = sh.get(hr, ci)
        if cell is None or cell.value is None:
            continue
        h = str(cell.value).strip()
        col = by.get(h) or by.get(re.sub(r"\s*\(.*\)$", "", h))
        if col is not None and col.kind != "calc" and col.key not in cols:
            cols[col.key] = ci
    return sh, hr, cols


def read_policy(data: bytes):
    """xlsx → {tables: {표: {키: {칸: 값}}}, order: {표: [키]}, rows: {표: {키: 행 번호}}, layout, meta, problems}."""
    try:
        book = read_book(data)
    except XlsxError as e:
        raise PolicyFileError(str(e)) from None
    errs = WB._Errs()
    tables, order, rows, layout, problems = {}, {}, {}, {}, []
    for tid in POLICY_TABLES:
        lay = _columns(book, tid)
        got = WB.read_rows(book, tid, errs)
        if lay is None or got is None:
            problems.append({"table": tid, "sheet": WB.TABLES[tid]["sheet"], "cell": None,
                             "message": "정책 시트(또는 머리글)를 찾지 못했습니다", "reason": "missing_sheet"})
            tables[tid], order[tid], rows[tid] = {}, [], {}
            continue
        sh, hr, cols = lay
        layout[tid] = {"sheet": sh.name, "header": hr, "cols": cols,
                       "last": max([r["row"] for r in got] + [hr])}
        T, o, rn = {}, [], {}
        for r in got:
            k = r["v"].get("key")
            if k in (None, ""):
                continue
            k = str(k)
            if k in T:
                problems.append({"table": tid, "sheet": sh.name, "cell": r["ref"].get("key"), "key": k,
                                 "message": f"같은 키가 두 번 있습니다: {k}", "reason": "duplicate_key"})
                continue
            T[k] = {f: norm(r["v"].get(f)) for f in fields(tid)}
            o.append(k)
            rn[k] = r["row"]
        tables[tid], order[tid], rows[tid] = T, o, rn
    for e in errs.items:
        if e.get("table_id") in POLICY_TABLES and e["severity"] == "error":
            problems.append({"table": e["table_id"], "sheet": e.get("sheet"), "cell": e.get("cell"),
                             "message": e["message"], "reason": "invalid_value"})
    # 정책 시트의 입력 칸 수식(값을 고치면 수식이 사라진다) — 위치와 이유를 미리 알린다
    for tid, lay in layout.items():
        sh = book.sheets[lay["sheet"]]
        for (r, c), cell in sh.cells.items():
            if r > lay["header"] and cell.formula and c in lay["cols"].values():
                problems.append({"table": tid, "sheet": sh.name, "cell": cell.ref, "reason": "formula",
                                 "message": "정책 입력 칸에 수식이 있습니다. 이 칸을 바꾸는 변경은 저장 전에 막습니다"})
    return {"tables": tables, "order": order, "rows": rows, "layout": layout, "meta": read_props(data),
            "problems": problems}


def read_props(data: bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if "docProps/custom.xml" not in z.namelist():
                return {}
            x = z.read("docProps/custom.xml").decode("utf-8", "replace")
    except zipfile.BadZipFile:
        return {}
    out = {}
    for m in re.finditer(r'<property\b[^>]*\bname="([^"]+)"[^>]*>\s*<vt:\w+[^>]*>([^<]*)</vt:\w+>', x):
        if m.group(1).startswith(PROP_PREFIX):
            out[m.group(1)[len(PROP_PREFIX):]] = _unesc(m.group(2))
    return out


def _unesc(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


# ------------------------------------------------------------------ 3자 비교·적용
def diff3(base, web, excel, base_known=True):
    """(표, 키, 칸) 단위 변경 목록. base/web/excel = {표: {키: {칸: 값}}}. base_known=False면 공통 기준 없음:
    다른 값은 모두 「확인 필요」(자동 선택 없음), 엑셀에 없는 키는 그대로 둔다(지우지 않는다)."""
    items = []
    for tid in POLICY_TABLES:
        B, Wt, X = (base or {}).get(tid, {}), web.get(tid, {}), excel.get(tid, {})
        keys = list(dict.fromkeys(list(Wt) + list(X) + list(B)))
        for k in keys:
            b, w, x = B.get(k), Wt.get(k), X.get(k)
            if not base_known:
                if x is None:
                    continue                                   # 엑셀에 없음: 삭제로 보지 않는다
                if w is None:
                    items.append(_it(tid, k, None, "row_add", None, None, x, choice=None, note="기준판 불명: 새 행"))
                    continue
                for f in fields(tid):
                    if norm(w.get(f)) != norm(x.get(f)):
                        items.append(_it(tid, k, f, "unknown_base", None, w.get(f), x.get(f), choice=None))
                continue
            if b is None:                                      # 새 행
                if w is not None and x is not None:
                    for f in fields(tid):
                        if norm(w.get(f)) != norm(x.get(f)):
                            items.append(_it(tid, k, f, "conflict", None, w.get(f), x.get(f), choice=None,
                                             note="양쪽에서 같은 키를 새로 만듦"))
                elif x is not None:
                    items.append(_it(tid, k, None, "row_add", None, None, x, choice="excel"))
                elif w is not None:
                    items.append(_it(tid, k, None, "web_add", None, w, None, choice="web"))
                continue
            if w is None and x is None:
                items.append(_it(tid, k, None, "both_deleted", b, None, None, choice="web"))
                continue
            if w is None or x is None:
                other = x if w is None else w
                modified = any(norm(other.get(f)) != norm(b.get(f)) for f in fields(tid))
                side = "web" if w is None else "excel"
                if modified:
                    items.append(_it(tid, k, None, "delete_vs_modify", b, w, x, choice=None,
                                     note=f"{'웹' if side == 'web' else '엑셀'}에서 지우고 다른 쪽에서 고침"))
                else:
                    items.append(_it(tid, k, None, f"{side}_delete" if side == "web" else "row_delete", b, w, x,
                                     choice="web" if side == "web" else None))
                continue
            for f in fields(tid):
                bv, wv, xv = norm(b.get(f)), norm(w.get(f)), norm(x.get(f))
                if bv == wv == xv:
                    continue
                if wv == xv:
                    items.append(_it(tid, k, f, "same", b.get(f), w.get(f), x.get(f), choice="web"))
                elif bv == wv:
                    items.append(_it(tid, k, f, "excel", b.get(f), w.get(f), x.get(f), choice="excel"))
                elif bv == xv:
                    items.append(_it(tid, k, f, "web", b.get(f), w.get(f), x.get(f), choice="web"))
                else:
                    items.append(_it(tid, k, f, "conflict", b.get(f), w.get(f), x.get(f), choice=None))
    for i, it in enumerate(items):
        it["id"] = f"{it['table']}|{it['key']}|{it['field'] or '*'}"
    return items


def _it(tid, k, f, kind, b, w, x, choice, note=None):
    return {"table": tid, "table_name": WB.TABLES[tid]["sheet"], "key": k, "field": f,
            "field_name": labels(tid).get(f) if f else "행 전체", "kind": kind, "base": b, "web": w, "excel": x,
            "default": choice, "note": note}


NEEDS_CHOICE = ("conflict", "delete_vs_modify", "unknown_base")


def apply_choices(web, items, choices, base=None):
    """현재 웹 판에 선택을 적용한 새 표. choices = {항목 id: "web"|"excel"|"base"}. 선택 없는 엑셀 단독 변경은 적용하지
    않는다(「선택한 변경만」). 충돌·삭제/수정·기준 불명 항목에 선택이 없으면 오류(일부만 저장하지 않는다)."""
    out = json.loads(json.dumps(web))
    unresolved = []
    for it in items:
        ch = choices.get(it["id"])
        if ch is None and it["kind"] in NEEDS_CHOICE:
            unresolved.append(it["id"])
            continue
        if ch in (None, "web"):
            continue
        if ch not in ("excel", "base"):
            raise PolicyFileError(f"선택 값 오류: {it['id']}")
        val = it["excel"] if ch == "excel" else it["base"]
        T = out.setdefault(it["table"], {})
        if it["field"] is None:
            if val is None:
                T.pop(it["key"], None)
            else:
                T[it["key"]] = json.loads(json.dumps(val))
        else:
            row = T.get(it["key"])
            if row is None:
                if ch == "base" and base is not None and it["key"] in base.get(it["table"], {}):
                    row = T[it["key"]] = json.loads(json.dumps(base[it["table"]][it["key"]]))
                else:
                    continue
            row[it["field"]] = val
    if unresolved:
        raise PolicyFileError(f"선택하지 않은 충돌이 {len(unresolved)}건 있습니다", [{"id": i} for i in unresolved])
    return out


def references(tables_all, tid, key):
    """정책 행을 지우기 전 참조 확인: 지급표(rewards.policy)·예외(target)가 이 계획을 가리키는가."""
    refs = []
    if tid == "pol_plans":
        for r in tables_all.get("rewards") or []:
            if str(r.get("policy") or "") == key:
                refs.append({"table": "rewards", "sheet": WB.TABLES["rewards"]["sheet"],
                             "row": f"{r.get('rule')} · {r.get('item')}"})
    return refs


# ------------------------------------------------------------------ 쓰기(칸만 고친다)
def _cell_xml(ref, style, v, enum=None):
    s = f' s="{style}"' if style is not None else ""
    if v is None or v == [] or v == "":
        return f'<c r="{ref}"{s}/>'
    if isinstance(v, bool):
        return f'<c r="{ref}"{s} t="b"><v>{1 if v else 0}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{s}><v>{repr(v) if isinstance(v, float) else v}</v></c>'
    if isinstance(v, list):
        v = ", ".join(str(x) for x in v)
    elif isinstance(v, dict):
        v = json.dumps(v, ensure_ascii=False)
    v = str(v)
    if enum is not None:
        v = enum.get(v, v)
    sp = ' xml:space="preserve"' if v != v.strip() or "\n" in v else ""
    return f'<c r="{ref}"{s} t="inlineStr"><is><t{sp}>{escape(v)}</t></is></c>'


_ROW = re.compile(r'<row\b[^>]*\br="(\d+)"[^>]*?(?:/>|>.*?</row>)', re.S)
_CELL = re.compile(r'<c\b[^>]*?\br="([A-Z]+\d+)"[^>]*?(?:/>|>.*?</c>)', re.S)


def _style(cell_xml):
    m = re.search(r'\bs="(\d+)"', cell_xml or "")
    return m.group(1) if m else None


def patch_sheet(xml, edits, problems, sheet):
    """edits = {(행, 열): (값, enum 또는 None)}. 칸 서식(s)은 그대로, 같은 열 윗행의 서식을 새 칸에 쓴다.
    수식 칸을 바꾸려 하면 problems에 위치·이유를 남기고 그 칸은 바꾸지 않는다."""
    by_row = {}
    for (r, c), v in edits.items():
        by_row.setdefault(r, {})[c] = v
    rows = {int(m.group(1)): m for m in _ROW.finditer(xml)}
    col_style = {}
    for rn in sorted(rows):
        for cm in _CELL.finditer(rows[rn].group(0)):
            ci, _ = split_ref(cm.group(1))
            st = _style(cm.group(0))
            if st is not None:
                col_style[(rn, ci)] = st

    def style_for(r, c):
        for rr in range(r - 1, 0, -1):
            if (rr, c) in col_style:
                return col_style[(rr, c)]
        return None

    new_rows = {}
    for r, cells in by_row.items():
        m = rows.get(r)
        body = m.group(0) if m else f'<row r="{r}"></row>'
        if body.endswith("/>"):
            body = body[:-2] + "></row>"
        head = body[:body.index(">") + 1]
        inner = body[len(head):-len("</row>")]
        cur = {}
        for cm in _CELL.finditer(inner):
            ci, _ = split_ref(cm.group(1))
            cur[ci] = cm.group(0)
        for c, (v, enum) in cells.items():
            old = cur.get(c)
            if old is not None and "<f" in old:
                problems.append({"sheet": sheet, "cell": cell_ref(c, r), "reason": "formula",
                                 "message": "수식 칸이라 값을 쓰지 않았습니다(수식을 값으로 바꾼 뒤 다시 시도)"})
                continue
            st = _style(old) if old is not None else style_for(r, c)
            cur[c] = _cell_xml(cell_ref(c, r), st, v, enum)
        new_rows[r] = head + "".join(cur[c] for c in sorted(cur)) + "</row>"
    # 기존 행 바꾸기(뒤에서부터) → 새 행 끼워 넣기(행 번호 순서)
    out = xml
    for r in sorted((r for r in new_rows if r in rows), reverse=True):
        m = rows[r]
        out = out[:m.start()] + new_rows[r] + out[m.end():]
    add = sorted(r for r in new_rows if r not in rows)
    if add:
        rows2 = {int(m.group(1)): m for m in _ROW.finditer(out)}
        for r in reversed(add):
            after = [x for x in rows2 if x < r]
            if after:
                pos = rows2[max(after)].end()
            else:
                pos = out.index("<sheetData>") + len("<sheetData>") if "<sheetData>" in out else out.index("<sheetData/>")
            out = out[:pos] + new_rows[r] + out[pos:]
        out = out.replace("<sheetData/>", "<sheetData></sheetData>")
    return out


def _extend_ranges(xml, old_last, new_last, attr_tags):
    """old_last 행에서 끝나는 범위(표 ref·필터·검증 sqref·dimension)를 new_last까지 늘린다."""
    if new_last <= old_last:
        return xml

    def fix(rng):
        out = []
        for part in rng.split():
            if ":" in part:
                a, b = part.split(":")
                cb, rb = split_ref(b)
                if rb == old_last:
                    b = cell_ref(cb, new_last)
                out.append(f"{a}:{b}")
            else:
                out.append(part)
        return " ".join(out)

    for tag, attr in attr_tags:
        xml = re.sub(rf'(<{tag}\b[^>]*\b{attr}=")([^"]+)(")', lambda m: m.group(1) + fix(m.group(2)) + m.group(3), xml)
    return xml


def _props_xml(existing, props):
    keep = []
    if existing:
        for m in re.finditer(r'<property\b[^>]*>.*?</property>', existing, re.S):
            nm = re.search(r'\bname="([^"]+)"', m.group(0))
            if nm and not nm.group(1).startswith(PROP_PREFIX):
                keep.append(m.group(0))
    pid = 2
    out = []
    for p in keep:
        out.append(re.sub(r'\bpid="\d+"', f'pid="{pid}"', p))
        pid += 1
    for k, v in props.items():
        out.append(f'<property fmtid="{FMTID}" pid="{pid}" name="{PROP_PREFIX}{escape(k)}"><vt:lpwstr>'
                   f'{escape(str(v))}</vt:lpwstr></property>')
        pid += 1
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">' + "".join(out) + "</Properties>")


def write_policy(data: bytes, target, props=None, delete=()):
    """원본 xlsx 바이트 + 목표 정책 표 → (새 바이트, 바뀐 칸 목록, 문제 목록). 원본 바이트는 바꾸지 않는다.
    정책 시트의 바뀐 칸·늘린 범위·사용자 지정 속성 외의 zip 항목은 바이트 그대로 복사한다.
    목표에 없는 기존 키는 그대로 둔다(없는 행 ≠ 삭제). delete=[(표, 키)]로 명시한 행만 칸 값을 비운다(서식은 남김)."""
    cur = read_policy(data)
    problems = [p for p in cur["problems"] if p["reason"] in ("missing_sheet", "duplicate_key")]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        files = {i.filename: z.read(i.filename) for i in infos}
        wb_rels = _rels(z, "xl/workbook.xml")
        sheet_path = {}
        wbx = files["xl/workbook.xml"].decode("utf-8")
        for m in re.finditer(r'<sheet\b[^>]*/>', wbx):
            nm = re.search(r'\bname="([^"]+)"', m.group(0))
            rid = re.search(r'\br:id="([^"]+)"', m.group(0))
            if nm and rid and rid.group(1) in wb_rels:
                sheet_path[_unesc(nm.group(1))] = wb_rels[rid.group(1)][1]
        sheet_tables = {p: [t for kind, t in _rels(z, p).values() if kind == "table"] for p in sheet_path.values()}
    changed = []
    sheets_edit = {}
    for tid in POLICY_TABLES:
        lay = cur["layout"].get(tid)
        want = (target or {}).get(tid) or {}
        if lay is None:
            if want:
                problems.append({"table": tid, "sheet": WB.TABLES[tid]["sheet"], "cell": None, "reason": "missing_sheet",
                                 "message": "정책 시트가 없어 쓸 수 없습니다"})
            continue
        cols = lay["cols"]
        enums = {c.key: (c.enum or None) for c in WB.TABLES[tid]["cols"]}
        edits = {}
        last = lay["last"]
        nxt = last
        for k, row in want.items():
            have = cur["tables"][tid].get(k)
            if have is None:
                nxt += 1
                r = nxt
                for f in fields(tid):
                    if f not in cols:
                        if norm(row.get(f)) is not None:
                            problems.append({"table": tid, "sheet": lay["sheet"], "cell": None, "reason": "missing_column",
                                             "message": f"{labels(tid).get(f)} 열이 없어 {k}의 값을 쓸 수 없습니다"})
                        continue
                    v = row.get(f) if f != "key" else k
                    edits[(r, cols[f])] = (v, enums.get(f))
                changed.append({"table": tid, "key": k, "field": None, "cell": cell_ref(cols.get("key", 0), r),
                                "before": None, "after": "새 행"})
                continue
            r = cur["rows"][tid][k]
            for f in fields(tid):
                if norm(have.get(f)) == norm(row.get(f)):
                    continue
                if f not in cols:
                    problems.append({"table": tid, "sheet": lay["sheet"], "cell": None, "reason": "missing_column",
                                     "message": f"{labels(tid).get(f)} 열이 없어 {k}의 값을 쓸 수 없습니다"})
                    continue
                edits[(r, cols[f])] = (row.get(f), enums.get(f))
                changed.append({"table": tid, "key": k, "field": f, "cell": f"{lay['sheet']}!{cell_ref(cols[f], r)}",
                                "before": have.get(f), "after": row.get(f)})
        for dt, dk in delete:
            if dt != tid or dk not in cur["rows"][tid]:
                continue
            r = cur["rows"][tid][dk]
            for f, ci in cols.items():
                edits[(r, ci)] = (None, None)
            changed.append({"table": tid, "key": dk, "field": None, "cell": f"{lay['sheet']}!{cell_ref(cols['key'], r)}",
                            "before": "행", "after": "삭제"})
        if edits:
            sheets_edit[lay["sheet"]] = (edits, last, nxt)
    for p in cur["problems"]:
        if p["reason"] == "formula" and any(c.get("cell", "").endswith("!" + p["cell"]) for c in changed):
            problems.append(p)
    for sheet, (edits, last, nxt) in sheets_edit.items():
        path = sheet_path[sheet]
        x = files[path].decode("utf-8")
        x = patch_sheet(x, edits, problems, sheet)
        if nxt > last:
            x = _extend_ranges(x, last, nxt, [("dimension", "ref"), ("dataValidation", "sqref"),
                                              ("conditionalFormatting", "sqref"), ("autoFilter", "ref")])
            for tp in sheet_tables.get(path, []):
                tx = files[tp].decode("utf-8")
                files[tp] = _extend_ranges(tx, last, nxt, [("table", "ref"), ("autoFilter", "ref")]).encode("utf-8")
        files[path] = x.encode("utf-8")
    if props is not None:
        files["docProps/custom.xml"] = _props_xml(files.get("docProps/custom.xml", b"").decode("utf-8") or None,
                                                  props).encode("utf-8")
        ct = files["[Content_Types].xml"].decode("utf-8")
        if "/docProps/custom.xml" not in ct:
            ct = ct.replace("</Types>", f'<Override PartName="/docProps/custom.xml" ContentType="{CUSTOM_CT}"/></Types>')
            files["[Content_Types].xml"] = ct.encode("utf-8")
        rr = files["_rels/.rels"].decode("utf-8")
        if "docProps/custom.xml" not in rr:
            ids = {int(i) for i in re.findall(r'Id="rId(\d+)"', rr)}
            rid = f"rId{max(ids | {0}) + 1}"
            rr = rr.replace("</Relationships>", f'<Relationship Id="{rid}" Type="{CUSTOM_REL}" '
                                                 f'Target="docProps/custom.xml"/></Relationships>')
            files["_rels/.rels"] = rr.encode("utf-8")
    buf = io.BytesIO()
    names = [i.filename for i in infos]
    with zipfile.ZipFile(buf, "w") as zo:
        for i in infos:
            zo.writestr(i, files[i.filename])
        if "docProps/custom.xml" in files and "docProps/custom.xml" not in names:
            zi = zipfile.ZipInfo("docProps/custom.xml", date_time=infos[0].date_time if infos else (1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zo.writestr(zi, files["docProps/custom.xml"])
    return buf.getvalue(), changed, problems


def zip_diff(a: bytes, b: bytes):
    """두 xlsx의 zip 항목 비교: 바뀐·더한·뺀 항목 이름(서식·다른 시트 보존 확인용)."""
    with zipfile.ZipFile(io.BytesIO(a)) as za, zipfile.ZipFile(io.BytesIO(b)) as zb:
        na, nb = set(za.namelist()), set(zb.namelist())
        return {"changed": sorted(n for n in na & nb if za.read(n) != zb.read(n)), "added": sorted(nb - na),
                "removed": sorted(na - nb)}


__all__ = ["POLICY_TABLES", "PolicyFileError", "read_policy", "read_props", "diff3", "apply_choices", "write_policy",
           "zip_diff", "references", "norm", "fields", "labels", "col_letter"]


# ------------------------------------------------------------------ 48차: 표의 칸 고치기(성장 기준·챕터 계획)
def patch_table_cells(data: bytes, changes):
    """원본 xlsx의 표 칸만 고친 새 바이트. changes = [{table, key, field, value}].
    바뀐 시트 외의 zip 항목은 바이트 그대로 복사한다. 반환 (새 바이트, 바뀐 칸 목록, 문제 목록). 문제가 있으면 바이트는 원본 그대로."""
    book = read_book(data)
    edits, changed, problems = {}, [], []
    lay = {}
    for ch in changes:
        tid = ch["table"]
        tdef = WB.TABLES[tid]
        if tid not in lay:
            found = WB._find_table(book, tdef)
            if found is None:
                problems.append({"table": tid, "reason": "missing_sheet", "message": f"「{tdef['sheet']}」 시트를 찾을 수 없습니다"})
                lay[tid] = None
                continue
            sh, hr, c0, c1 = found
            by = {c.label: c.key for c in tdef["cols"]}
            by.update({c.key: c.key for c in tdef["cols"]})
            cols = {}
            for ci in range(c0, c1 + 1):
                x = sh.get(hr, ci)
                h = "" if x is None or x.value is None else str(x.value).strip()
                k = by.get(h) or by.get(re.sub(r"\s*\(.*\)$", "", h))
                if k and k not in cols:
                    cols[k] = ci
            rows = {}
            for r in range(hr + 1, sh.max_row() + 1):
                x = sh.get(r, cols[tdef["key"]]) if tdef["key"] in cols else None
                if x is not None and x.value not in (None, ""):
                    rows.setdefault(str(x.value).strip(), r)
            lay[tid] = {"sheet": sh, "cols": cols, "rows": rows}
        L = lay[tid]
        if L is None:
            continue
        col = next(c for c in tdef["cols"] if c.key == ch["field"])
        if ch["key"] not in L["rows"]:
            problems.append({"table": tid, "key": ch["key"], "reason": "missing_row", "message": f"「{tdef['sheet']}」에 {ch['key']} 행이 없습니다"})
            continue
        if ch["field"] not in L["cols"]:
            problems.append({"table": tid, "key": ch["key"], "field": ch["field"], "reason": "missing_column",
                             "message": f"「{tdef['sheet']}」 시트에 「{col.label}」 열이 없습니다. 엑셀의 머리글 행에 「{col.label}」 열을 더한 뒤 다시 올리세요"})
            continue
        r, c = L["rows"][ch["key"]], L["cols"][ch["field"]]
        old = L["sheet"].get(r, c)
        before = None if old is None else old.value
        edits.setdefault(L["sheet"].name, {})[(r, c)] = (ch["value"], col.enum or None)
        changed.append({"table": tid, "key": ch["key"], "field": ch["field"], "label": col.label, "cell": f"{L['sheet'].name}!{cell_ref(c, r)}",
                        "before": before, "after": ch["value"]})
    if problems or not edits:
        return data, changed, problems
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        files = {i.filename: z.read(i.filename) for i in infos}
        rels = _rels(z, "xl/workbook.xml")
    paths = {}
    for m in re.finditer(r'<sheet\b[^>]*/>', files["xl/workbook.xml"].decode("utf-8")):
        nm, rid = re.search(r'\bname="([^"]+)"', m.group(0)), re.search(r'\br:id="([^"]+)"', m.group(0))
        if nm and rid and rid.group(1) in rels:
            paths[_unesc(nm.group(1))] = rels[rid.group(1)][1]
    for sheet, ed in edits.items():
        p = paths[sheet]
        files[p] = patch_sheet(files[p].decode("utf-8"), ed, problems, sheet).encode("utf-8")
    if problems:
        return data, changed, problems
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zo:
        for i in infos:
            zo.writestr(i, files[i.filename])
    return buf.getvalue(), changed, problems
