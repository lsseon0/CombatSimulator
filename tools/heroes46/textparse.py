"""공식 표 문자열 해석(수량·확률·금액·품목 줄). 원문 정밀도를 보존한다(Decimal 문자열)."""
import hashlib
import re
from decimal import Decimal, InvalidOperation

PCT_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*%\s*$")
NUM_RE = re.compile(r"^\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(개|장|골드|회|단계|레벨)?\s*$")
QTY_TAIL = re.compile(r"^(?P<name>.+?)\s+(?P<q>[0-9][0-9,]*)\s*(?:개|장)(?:\s*/\s*(?P<q2>[0-9][0-9,]*)\s*(?:개|장))?\s*$")
GOLD_LINE = re.compile(r"^(?P<name>(?:캐릭터 귀속 )?골드)\s+(?P<q>[0-9][0-9,]*)\s*$")
LEAD_QTY = re.compile(r"^(?P<q>[0-9][0-9,]*)\s*(?P<name>골드|AP)$")
AP_PACK = re.compile(r"^(?P<q>[0-9][0-9,]*)\s*AP$")


def pct(s):
    """'12.50%' → Decimal('12.50') (퍼센트 단위, 원문 자릿수 보존). 아니면 None."""
    m = PCT_RE.match(s or "")
    if not m:
        return None
    return m.group(1)


def num(s):
    m = NUM_RE.match(s or "")
    if not m:
        return None
    try:
        return Decimal(m.group(1).replace(",", ""))
    except InvalidOperation:
        return None


def intval(s):
    v = num(s)
    if v is None or v != v.to_integral_value():
        return None
    return int(v)


def is_dash(s):
    return (s or "").strip() in ("-", "–", "—", "")


def item_id(name):
    return "hk_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]


def clean_name(s):
    s = re.sub(r"\s+", " ", (s or "").replace("\n", " ")).strip()
    s = re.sub(r"\s*:\s*", ": ", s)  # 표기 흔들림 '봉인의 힘:파편' = '봉인의 힘: 파편'
    return s.strip("'‘’\"")


def variant_flags(name):
    """품목명에 드러난 귀속·공유·증정·기간 표기(이름이 다르면 다른 품목으로 둔다)."""
    f = {}
    if "(귀속)" in name or "귀속)" in name or name.startswith("캐릭터 귀속"):
        f["bound"] = "character"
    if "ID 공유 가능" in name:
        f["id_shareable"] = True
    if "증정" in name:
        f["gift"] = True
    m = re.search(r"\((\d+)일", name)
    if m:
        f["period_days"] = int(m.group(1))
    m = re.search(r"\((\d+)회", name)
    if m:
        f["uses"] = int(m.group(1))
    return f


def reward_lines(cell_text):
    """보상 칸 → [(name, qty|None, qty_alt|None, raw_line)]. 수량을 못 읽은 줄은 qty=None으로 남긴다."""
    out = []
    for raw in (cell_text or "").split("\n"):
        line = raw.strip().lstrip("-·•").strip()
        if not line or line.startswith("※") or line.startswith("<") or line.startswith("■"):
            continue
        m = GOLD_LINE.match(line)
        if m:
            out.append((m.group("name"), int(m.group("q").replace(",", "")), None, raw.strip()))
            continue
        m = QTY_TAIL.match(line)
        if m:
            q2 = m.group("q2")
            out.append((clean_name(m.group("name")), int(m.group("q").replace(",", "")),
                        int(q2.replace(",", "")) if q2 else None, raw.strip()))
            continue
        m = LEAD_QTY.match(line)
        if m:
            out.append((m.group("name"), int(m.group("q").replace(",", "")), None, raw.strip()))
            continue
        out.append((clean_name(line), None, None, raw.strip()))
    return out


def split_items(cell_text):
    """'A, B\\nC' 같은 품목 나열 → 이름 목록(쉼표·줄바꿈). 괄호 안 쉼표는 보존."""
    names, depth, cur = [], 0, ""
    for ch in (cell_text or ""):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if (ch in ",\n") and depth == 0:
            if cur.strip():
                names.append(clean_name(cur))
            cur = ""
            continue
        cur += ch
    if cur.strip():
        names.append(clean_name(cur))
    return [n for n in names if n and n not in ("-", "^")]
