"""46차 공식 문서 HTML → 구조화 추출(표준 라이브러리 html.parser).

문서마다 다음을 만든다(원문 HTML은 저장하지 않고 해시만 남긴다).
- tables: 표 순번, 표 앞 문맥(제목·소제목 최대 4줄), 표 뒤 각주(※·* 로 시작하는 줄), 물리 행(tr) 수,
  행렬 전개 결과(rowspan/colspan을 펼친 격자). 셀마다 text, 취소선(strike), 글자색(color), 배경색(bg),
  굵게(bold), 머리글(th), 병합 원점(origin=[r,c], 원점이 아니면 펼친 사본), 원래 span.
- paragraphs: 본문 단락·목록 줄(표 밖), 각 줄의 색·취소선 여부.
- links: 본문의 다른 공식 문서 링크(가이드·공지·확률·패치).
- images: 본문 이미지 URL과 alt(이미지 표는 판독 대상으로만 기록).
"""
import html
import re
from html.parser import HTMLParser

BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "br", "tr", "dt", "dd"}
STRIKE_TAGS = {"s", "strike", "del"}
COLOR_RE = re.compile(r"(?<![-\w])color\s*:\s*([^;\"']+)", re.I)
BG_RE = re.compile(r"background(?:-color)?\s*:\s*([^;\"']+)", re.I)


def _norm(t):
    t = html.unescape(t).replace("\xa0", " ").replace("\u200b", "")
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\s*\n\s*", "\n", t)).strip()


class _Doc(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []            # (tag, attrs dict)
        self.tables = []           # 진행 중인 표 스택
        self.done_tables = []
        self.paras = []            # (text, flags)
        self.cur = []              # 현재 단락 조각 (text, strike, color, bold)
        self.links, self.images = [], []
        self.title = None
        self._in_title = False
        self._skip = 0

    # 스타일 상태
    def _state(self):
        strike = bold = False
        color = bg = None
        for tag, a in self.stack:
            st = a.get("style") or ""
            if tag in STRIKE_TAGS or "line-through" in st:
                strike = True
            if tag in ("strong", "b") or "font-weight: bold" in st or "font-weight:bold" in st:
                bold = True
            m = COLOR_RE.search(st)
            if m:
                color = m.group(1).strip().lower()
            if tag == "font" and a.get("color"):
                color = a["color"].lower()
            m = BG_RE.search(st)
            if m:
                bg = m.group(1).strip().lower()
            if tag in ("td", "th") and a.get("bgcolor"):
                bg = a["bgcolor"].lower()
        return strike, color, bg, bold

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag == "br":
            self._piece("\n")
        if tag in BLOCK and not self.tables:
            self._flush()
        self.stack.append((tag, a))
        if tag == "table":
            self.tables.append({"rows": [], "row": None, "cell": None, "ctx": [p[0] for p in self.paras[-6:]],
                                "class": a.get("class", "")})
        elif tag == "tr" and self.tables:
            t = self.tables[-1]
            t["row"] = []
            t["rows"].append(t["row"])
        elif tag in ("td", "th") and self.tables:
            t = self.tables[-1]
            if t["row"] is None:
                t["row"] = []
                t["rows"].append(t["row"])
            st = a.get("style") or ""
            m = BG_RE.search(st)
            t["cell"] = {"th": tag == "th", "rs": int(a.get("rowspan") or 1 if str(a.get("rowspan") or "1").isdigit() else 1),
                         "cs": int(a.get("colspan") or 1 if str(a.get("colspan") or "1").isdigit() else 1),
                         "pieces": [], "bg": (m.group(1).strip().lower() if m else (a.get("bgcolor") or "").lower() or None)}
        elif tag == "a" and a.get("href"):
            self.links.append(html.unescape(a["href"]))
        elif tag == "img" and a.get("src"):
            self.images.append({"src": a["src"], "alt": a.get("alt", ""), "in_table": bool(self.tables)})

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
        if tag == "title":
            self._in_title = False
        # 스택에서 짝 찾기(잘못 닫힌 태그 허용)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if tag in ("td", "th") and self.tables and self.tables[-1]["cell"] is not None:
            t = self.tables[-1]
            t["row"].append(t["cell"])
            t["cell"] = None
        elif tag == "tr" and self.tables:
            self.tables[-1]["row"] = None
        elif tag == "table" and self.tables:
            t = self.tables.pop()
            self.done_tables.append(t)
        if tag in BLOCK and not self.tables:
            self._flush()

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title = (self.title or "") + data
            return
        self._piece(data)

    def _piece(self, data):
        strike, color, bg, bold = self._state()
        if self.tables and self.tables[-1]["cell"] is not None:
            self.tables[-1]["cell"]["pieces"].append((data, strike, color, bold))
        elif not self.tables:
            self.cur.append((data, strike, color, bold))

    def _flush(self):
        if not self.cur:
            return
        txt = _norm("".join(p[0] for p in self.cur))
        if txt:
            vis = [p for p in self.cur if p[0].strip()]
            self.paras.append((txt, {"strike": bool(vis) and all(p[1] for p in vis),
                                     "strike_part": any(p[1] for p in vis),
                                     "colors": sorted({p[2] for p in vis if p[2]}),
                                     "bold": bool(vis) and all(p[3] for p in vis)}))
        self.cur = []


def _cell_out(c):
    vis = [p for p in c["pieces"] if p[0].strip()]
    full = _norm("".join(p[0] for p in c["pieces"]))
    live = _norm("".join(p[0] for p in c["pieces"] if not p[1]))
    struck = _norm(" ".join(p[0] for p in c["pieces"] if p[1] and p[0].strip()))
    return {"text": full, "live": live, "struck": struck or None, "th": c["th"],
            "strike": bool(vis) and all(p[1] for p in vis), "strike_part": any(p[1] for p in vis),
            "colors": sorted({p[2] for p in vis if p[2]}), "bg": c.get("bg"),
            "bold": bool(vis) and all(p[3] for p in vis)}


def grid(rows):
    """rowspan/colspan 전개. 반환 (격자, 원점 표시). 격자[r][c] = 셀 사전(+origin, span)."""
    g = {}
    for r, row in enumerate(rows):
        c = 0
        for cell in row:
            while (r, c) in g:
                c += 1
            out = _cell_out(cell)
            rs, cs = max(1, cell["rs"]), max(1, cell["cs"])
            for dr in range(rs):
                for dc in range(cs):
                    g[(r + dr, c + dc)] = dict(out, origin=[r, c], span=[rs, cs], copy=(dr, dc) != (0, 0))
            c += cs
    if not g:
        return []
    nr = max(r for r, _ in g) + 1
    nc = max(c for _, c in g) + 1
    return [[g.get((r, c)) for c in range(nc)] for r in range(nr)]


def parse(html_text):
    d = _Doc()
    d.feed(html_text)
    d._flush()
    tables = []
    for i, t in enumerate(d.done_tables):
        # 표 뒤 각주: 이 표 다음에 나온 단락 중 ※·*로 시작하는 연속 줄(다음 표 전까지는 아래에서 채운다)
        tables.append({"ordinal": i, "class": t["class"], "context": t["ctx"], "tr_count": len(t["rows"]),
                       "grid": grid(t["rows"])})
    return {"title": _norm(d.title or ""), "tables": tables,
            "paragraphs": [{"text": p[0], **p[1]} for p in d.paras],
            "links": sorted(set(d.links)), "images": d.images}


def table_rows_text(tbl, live=True):
    """격자를 문자열 행렬로(취소선 부분 제외가 기본)."""
    return [[(c["live"] if live else c["text"]) if c else None for c in row] for row in tbl["grid"]]
