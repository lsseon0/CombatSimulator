"""매크로 없는 .xlsx 읽기·쓰기(표준 라이브러리만). 39차 엑셀 원본의 교환 형식.

읽기: 시트·셀 값·수식 여부·엑셀 표(ListObject) 범위를 읽는다. 외부 링크·매크로·압축 폭탄·지나치게 큰 파일은
열지 않고 오류로 돌려준다. 계산 캐시(수식의 저장된 값)는 「수식 셀」로 표시해 입력 열에 섞이지 않게 한다.
쓰기: 시트·스타일(제목·머리글·입력·계산·키)·틀 고정·열 너비·엑셀 표·목록 검사(데이터 유효성)·메모 행을 만든다.
Excel·LibreOffice·openpyxl에서 열고 저장한 파일을 다시 읽을 수 있다.
"""
from __future__ import annotations

import io
import re
import time
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}
M = "{%s}" % NS["m"]
R = "{%s}" % NS["r"]
MAX_FILE = 20 * 1024 * 1024          # 업로드 파일 한도
MAX_UNZIPPED = 200 * 1024 * 1024     # 압축 해제 합계 한도
MAX_RATIO = 200                      # 항목별 압축률 한도(압축 폭탄)
MAX_CELLS = 2_000_000


class XlsxError(ValueError):
    """파일 단위 오류(열 수 없음). message는 사용자에게 그대로 보인다."""


def col_letter(i):
    """0 → A"""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def col_index(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def split_ref(ref):
    m = re.fullmatch(r"\$?([A-Z]+)\$?(\d+)", ref)
    if not m:
        raise XlsxError(f"셀 주소를 읽을 수 없습니다: {ref}")
    return col_index(m.group(1)), int(m.group(2))


def cell_ref(ci, row):
    return f"{col_letter(ci)}{row}"


# ---------------------------------------------------------------- 읽기

class Cell:
    __slots__ = ("value", "formula", "ref")

    def __init__(self, value, formula, ref):
        self.value, self.formula, self.ref = value, formula, ref

    def __repr__(self):
        return f"Cell({self.ref}={self.value!r}{' f' if self.formula else ''})"


class Sheet:
    def __init__(self, name, cells, tables, hidden=False):
        self.name, self.cells, self.tables, self.hidden = name, cells, tables, hidden   # cells: {(row, ci): Cell}

    def get(self, row, ci):
        return self.cells.get((row, ci))

    def max_row(self):
        return max((r for r, _ in self.cells), default=0)

    def max_col(self):
        return max((c for _, c in self.cells), default=-1)


class Book:
    def __init__(self, sheets, meta):
        self.sheets, self.meta = sheets, meta          # sheets: {name: Sheet} (문서 순서 유지)

    def table(self, name):
        """엑셀 표 이름 → (시트, 표 정보). 없으면 None."""
        for sh in self.sheets.values():
            for t in sh.tables:
                if t["name"] == name or t["display"] == name:
                    return sh, t
        return None


def _check_zip(zf, size):
    total = 0
    for info in zf.infolist():
        total += info.file_size
        if info.file_size > 1024 * 1024 and info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            raise XlsxError(f"압축 해제 크기가 비정상적으로 큽니다({info.filename}). 다른 이름으로 다시 저장해 주세요.")
        if total > MAX_UNZIPPED:
            raise XlsxError("압축을 푼 크기가 한도(200MB)를 넘습니다.")
    names = set(zf.namelist())
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise XlsxError("매크로가 들어 있는 파일입니다. 매크로 없는 .xlsx로 저장해 주세요(파일 형식: Excel 통합 문서).")
    if any(n.startswith("xl/externalLinks/") for n in names):
        raise XlsxError("다른 파일을 참조하는 외부 링크가 있습니다. 링크를 끊고(값으로 붙여넣기) 다시 저장해 주세요.")
    if "xl/workbook.xml" not in names:
        raise XlsxError("엑셀 통합 문서(.xlsx)가 아닙니다.")
    ct = zf.read("[Content_Types].xml").decode("utf-8", "replace")
    if "macroEnabled" in ct:
        raise XlsxError("매크로 사용 통합 문서(.xlsm)입니다. 매크로 없는 .xlsx로 저장해 주세요.")


def _rels(zf, path):
    d, base = {}, path.rsplit("/", 1)[0]
    rp = f"{base}/_rels/{path.rsplit('/', 1)[1]}.rels"
    if rp not in zf.namelist():
        return d
    for rel in ET.fromstring(zf.read(rp)).findall("pr:Relationship", NS):
        tgt = rel.get("Target")
        if rel.get("TargetMode") == "External":
            d[rel.get("Id")] = ("external", tgt)
            continue
        if tgt.startswith("/"):
            full = tgt[1:]
        else:
            parts = (base + "/" + tgt).split("/")
            out = []
            for p in parts:
                if p == "..":
                    out.pop()
                elif p and p != ".":
                    out.append(p)
            full = "/".join(out)
        d[rel.get("Id")] = (rel.get("Type", "").rsplit("/", 1)[-1], full)
    return d


def _shared_strings(zf):
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    out = []
    for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).findall("m:si", NS):
        out.append("".join(t.text or "" for t in si.iter(M + "t")))
    return out


def _num(s):
    try:
        f = float(s)
    except ValueError:
        return s
    return int(f) if f.is_integer() and abs(f) < 2 ** 53 else f


def read_book(data: bytes) -> Book:
    if len(data) > MAX_FILE:
        raise XlsxError(f"파일이 너무 큽니다({len(data) // 1024 // 1024}MB). 20MB 이하로 줄여 주세요.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise XlsxError("엑셀 통합 문서(.xlsx)가 아닙니다. Excel에서 「Excel 통합 문서(*.xlsx)」로 저장해 주세요.")
    with zf:
        _check_zip(zf, len(data))
        ss = _shared_strings(zf)
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = _rels(zf, "xl/workbook.xml")
        if any(v[0] == "external" for v in rels.values()):
            raise XlsxError("다른 파일을 참조하는 외부 링크가 있습니다. 링크를 끊고 다시 저장해 주세요.")
        sheets, ncell = {}, 0
        for s in wb.find("m:sheets", NS).findall("m:sheet", NS):
            name = s.get("name")
            rid = s.get(R + "id")
            target = rels.get(rid, (None, None))[1]
            if not target or target not in zf.namelist():
                continue
            root = ET.fromstring(zf.read(target))
            cells = {}
            for c in root.iter(M + "c"):
                ref = c.get("r")
                if ref is None:
                    continue
                ci, row = split_ref(ref)
                t = c.get("t")
                f = c.find("m:f", NS)
                v = c.find("m:v", NS)
                if t == "inlineStr":
                    is_ = c.find("m:is", NS)
                    val = "".join(x.text or "" for x in is_.iter(M + "t")) if is_ is not None else ""
                elif v is None:
                    val = None
                elif t == "s":
                    val = ss[int(v.text)]
                elif t == "b":
                    val = v.text == "1"
                elif t in ("str", "e"):
                    val = v.text
                else:
                    val = _num(v.text or "")
                if val is None and f is None:
                    continue
                cells[(row, ci)] = Cell(val, f is not None, ref)
                ncell += 1
                if ncell > MAX_CELLS:
                    raise XlsxError("셀이 너무 많습니다(200만 개 초과).")
            tables = []
            srels = _rels(zf, target)
            for tp in root.iter(M + "tablePart"):
                kind, tpath = srels.get(tp.get(R + "id"), (None, None))
                if tpath and tpath in zf.namelist():
                    tr = ET.fromstring(zf.read(tpath))
                    tables.append({"name": tr.get("name"), "display": tr.get("displayName"), "ref": tr.get("ref"),
                                   "header_rows": int(tr.get("headerRowCount", "1"))})
            sheets[name] = Sheet(name, cells, tables, hidden=s.get("state") in ("hidden", "veryHidden"))
        meta = {}
        if "docProps/core.xml" in zf.namelist():
            core = zf.read("docProps/core.xml").decode("utf-8", "replace")
            m = re.search(r"<dcterms:modified[^>]*>([^<]+)<", core)
            meta["modified"] = m.group(1) if m else None
        return Book(sheets, meta)


# ---------------------------------------------------------------- 쓰기

STYLE = {"default": 0, "title": 1, "header": 2, "input": 3, "calc": 4, "key": 5, "note": 6, "warn": 7, "int": 8}
_FILLS = ["none", "gray125", "FFE8EEF7", "FFFFFFFF", "FFF2F2F2", "FFFFF7E0", "FFFDECEA"]


def _styles_xml():
    fills = "".join(
        f'<fill><patternFill patternType="{p}"/></fill>' if p in ("none", "gray125") else
        f'<fill><patternFill patternType="solid"><fgColor rgb="{p}"/><bgColor indexed="64"/></patternFill></fill>'
        for p in _FILLS)
    fonts = ('<font><sz val="10"/><name val="맑은 고딕"/></font>'
             '<font><b/><sz val="13"/><name val="맑은 고딕"/></font>'
             '<font><b/><sz val="10"/><name val="맑은 고딕"/></font>'
             '<font><sz val="9"/><color rgb="FF666666"/><name val="맑은 고딕"/></font>'
             '<font><sz val="10"/><color rgb="FF1F4E79"/><name val="Consolas"/></font>')
    border = ('<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
              '<border><left style="thin"><color rgb="FFD0D7E2"/></left><right style="thin"><color rgb="FFD0D7E2"/></right>'
              '<top style="thin"><color rgb="FFD0D7E2"/></top><bottom style="thin"><color rgb="FFD0D7E2"/></bottom>'
              '<diagonal/></border></borders>')
    # (font, fill, border, numFmt, wrap)
    xfs = [(0, 0, 0, 0, 0), (1, 0, 0, 0, 0), (2, 2, 1, 0, 1), (0, 3, 1, 0, 0), (0, 4, 1, 0, 0), (4, 5, 1, 0, 0),
           (3, 0, 0, 0, 1), (0, 6, 1, 0, 0), (0, 3, 1, 1, 0)]
    xf = "".join(
        f'<xf numFmtId="{n}" fontId="{f}" fillId="{fi}" borderId="{b}" xfId="0" applyFont="1" applyFill="1" '
        f'applyBorder="1"' + (' applyNumberFormat="1"' if n else '') + '>'
        + ('<alignment wrapText="1" vertical="top"/>' if w else '<alignment vertical="top"/>') + '</xf>'
        for f, fi, b, n, w in xfs)
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<styleSheet xmlns="{NS["m"]}"><fonts count="5">{fonts}</fonts><fills count="{len(_FILLS)}">{fills}</fills>'
            f'{border}<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            f'<cellXfs count="{len(xfs)}">{xf}</cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


class SheetSpec:
    """쓰기용 시트. rows: [[값 또는 (값, 스타일 이름)]] 1행부터."""

    def __init__(self, name, rows, widths=None, freeze=None, tables=(), validations=(), hidden=False, formulas=None):
        self.name, self.rows, self.widths, self.freeze = name, rows, widths or {}, freeze
        self.tables, self.validations, self.hidden = list(tables), list(validations), hidden
        self.formulas = formulas or {}          # {(row, ci): "SUM(A1:A3)"}


def _cell_xml(row, ci, v, style, formula=None):
    ref = cell_ref(ci, row)
    s = f' s="{STYLE[style]}"' if style and style != "default" else ""
    if formula is not None:
        return f'<c r="{ref}"{s}><f>{escape(formula)}</f></c>'
    if v is None or v == "":
        return f'<c r="{ref}"{s}/>' if s else ""
    if isinstance(v, bool):
        return f'<c r="{ref}"{s} t="b"><v>{int(v)}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{s}><v>{v!r}</v></c>'
    txt = escape(str(v))
    sp = ' xml:space="preserve"' if txt != txt.strip() or "\n" in txt else ""
    return f'<c r="{ref}"{s} t="inlineStr"><is><t{sp}>{txt}</t></is></c>'


def _sheet_xml(sp: SheetSpec, table_rids):
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             f'<worksheet xmlns="{NS["m"]}" xmlns:r="{NS["r"]}"><sheetViews><sheetView workbookViewId="0">']
    if sp.freeze:
        r, c = sp.freeze           # 고정할 첫 데이터 셀(행 번호, 열 번호 0부터)
        tl = cell_ref(c, r)
        attrs = (f' xSplit="{c}"' if c else "") + (f' ySplit="{r - 1}"' if r > 1 else "")
        pane = "bottomRight" if c and r > 1 else ("bottomLeft" if r > 1 else "topRight")
        parts.append(f'<pane{attrs} topLeftCell="{tl}" activePane="{pane}" state="frozen"/>')
    parts.append('</sheetView></sheetViews><sheetFormatPr defaultRowHeight="16"/>')
    if sp.widths:
        parts.append("<cols>" + "".join(f'<col min="{ci + 1}" max="{ci + 1}" width="{w}" customWidth="1"/>'
                                        for ci, w in sorted(sp.widths.items())) + "</cols>")
    parts.append("<sheetData>")
    for ri, row in enumerate(sp.rows, start=1):
        cells = []
        for ci, v in enumerate(row):
            style = "default"
            if isinstance(v, tuple):
                v, style = v
            f = sp.formulas.get((ri, ci))
            x = _cell_xml(ri, ci, v, style, f)
            if x:
                cells.append(x)
        if cells:
            parts.append(f'<row r="{ri}">{"".join(cells)}</row>')
    parts.append("</sheetData>")
    if sp.validations:
        parts.append(f'<dataValidations count="{len(sp.validations)}">')
        for v in sp.validations:
            parts.append(f'<dataValidation type="list" allowBlank="1" showErrorMessage="1" errorStyle="warning" '
                         f'sqref="{v["sqref"]}"><formula1>{escape(v["formula"])}</formula1></dataValidation>')
        parts.append("</dataValidations>")
    parts.append('<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/>')
    if table_rids:
        parts.append(f'<tableParts count="{len(table_rids)}">' +
                     "".join(f'<tablePart r:id="{rid}"/>' for rid in table_rids) + "</tableParts>")
    parts.append("</worksheet>")
    return "".join(parts)


def _table_xml(tid, t):
    cols = "".join(f'<tableColumn id="{i + 1}" name="{escape(n)}"/>' for i, n in enumerate(t["columns"]))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<table xmlns="{NS["m"]}" id="{tid}" name="{t["name"]}" displayName="{t["name"]}" ref="{t["ref"]}" '
            f'totalsRowShown="0"><autoFilter ref="{t["ref"]}"/><tableColumns count="{len(t["columns"])}">{cols}'
            '</tableColumns><tableStyleInfo name="TableStyleLight1" showFirstColumn="0" showLastColumn="0" '
            'showRowStripes="1" showColumnStripes="0"/></table>')


class _StampedZip:
    """같은 입력이면 같은 바이트가 나오도록 압축 항목 시각을 고정한다."""

    def __init__(self, zf, stamp):
        self.zf, self.stamp = zf, stamp

    def writestr(self, name, data):
        zi = zipfile.ZipInfo(name, date_time=self.stamp)
        zi.compress_type = zipfile.ZIP_DEFLATED
        self.zf.writestr(zi, data)


def saved_stamp(text):
    """저장 기록의 시각(「YYYY-MM-DD HH:MM:SS」, 이 컴퓨터 시간) → write_book의 created. 결과 엑셀은 받은 시각이 아니라
    결과가 만들어진 시각을 넣어, 언제 받아도 같은 결과면 같은 파일이 되게 한다."""
    return datetime.fromtimestamp(time.mktime(time.strptime(text, "%Y-%m-%d %H:%M:%S")), timezone.utc) if text else None


def write_book(sheets, defined_names=None, title="", created=None) -> bytes:
    """SheetSpec 목록 → .xlsx 바이트. defined_names: {이름: "'시트'!$A$2:$A$9"}(이름 선택 목록)."""
    buf = io.BytesIO()
    stamp = created or datetime.now(timezone.utc)
    now = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
    zstamp = tuple(max(1980, stamp.year) if i == 0 else v for i, v in enumerate(stamp.timetuple()[:6]))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        z = _StampedZip(zf, zstamp)
        ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
              '<Default Extension="xml" ContentType="application/xml"/>',
              '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'spreadsheetml.sheet.main+xml"/>',
              '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'spreadsheetml.styles+xml"/>',
              '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.'
              'core-properties+xml"/>',
              '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'extended-properties+xml"/>']
        wb_rels, sheet_entries, tid = [], [], 0
        for i, sp in enumerate(sheets, start=1):
            ct.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.'
                      'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            rids, srels = [], []
            for t in sp.tables:
                tid += 1
                rid = f"rId{len(rids) + 1}"
                rids.append(rid)
                srels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                             f'relationships/table" Target="../tables/table{tid}.xml"/>')
                z.writestr(f"xl/tables/table{tid}.xml", _table_xml(tid, t))
                ct.append(f'<Override PartName="/xl/tables/table{tid}.xml" ContentType="application/vnd.'
                          'openxmlformats-officedocument.spreadsheetml.table+xml"/>')
            if srels:
                z.writestr(f"xl/worksheets/_rels/sheet{i}.xml.rels",
                           '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="'
                           f'{NS["pr"]}">{"".join(srels)}</Relationships>')
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(sp, rids))
            wb_rels.append(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                           f'relationships/worksheet" Target="worksheets/sheet{i}.xml"/>')
            state = ' state="hidden"' if sp.hidden else ""
            sheet_entries.append(f'<sheet name="{escape(sp.name)}" sheetId="{i}"{state} r:id="rId{i}"/>')
        n = len(sheets)
        wb_rels.append(f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                       'relationships/styles" Target="styles.xml"/>')
        dn = ""
        if defined_names:
            dn = "<definedNames>" + "".join(f'<definedName name="{k}">{escape(v)}</definedName>'
                                            for k, v in defined_names.items()) + "</definedNames>"
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<workbook xmlns="{NS["m"]}" xmlns:r="{NS["r"]}"><bookViews><workbookView activeTab="0"/>'
                   f'</bookViews><sheets>{"".join(sheet_entries)}</sheets>{dn}<calcPr calcId="191029" '
                   'fullCalcOnLoad="1"/></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{NS["pr"]}">'
                   f'{"".join(wb_rels)}</Relationships>')
        z.writestr("xl/styles.xml", _styles_xml())
        z.writestr("_rels/.rels",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{NS["pr"]}">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.'
                   'openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                   '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'extended-properties" Target="docProps/app.xml"/></Relationships>')
        z.writestr("docProps/core.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://'
                   'schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/'
                   'elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/'
                   f'XMLSchema-instance"><dc:title>{escape(title)}</dc:title><dc:creator>CombatSimulator</dc:creator>'
                   f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
                   f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')
        z.writestr("docProps/app.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.'
                   'openxmlformats.org/officeDocument/2006/extended-properties"><Application>CombatSimulator'
                   '</Application></Properties>')
        ct.append("</Types>")
        z.writestr("[Content_Types].xml", "".join(ct))
    return buf.getvalue()
