"""캐시한 공식 원문 → 표·셀·각주 정형 자료(커밋 대상). 네트워크 요청 없음.

원문 HTML은 커밋하지 않는다. 표는 병합 원점 셀만(전개는 rowspan/colspan으로 재현), 본문은 규칙 문장
(※·-·*·■·▶·번호로 시작하는 300자 이하 줄)만 남긴다. 표 조각 해시는 첨부 색인과 같은 방식
(UTF-8, 줄바꿈 LF, <table>…</table> 원문 조각)의 SHA-256이다.
"""
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.heroes46.extract import parse  # noqa: E402
from tools.heroes46.fetch import cached  # noqa: E402
from tools.heroes46.registry import documents  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/heroes_kr/extracted"
MAX_CELL = 500
NOTE_RE = re.compile(r"^(※|:|\*|-|■|▶|▼|●|·|!|\d+[.)]|\[[^\]]{1,30}\]|<[^>]{1,30}>)")
BASIS_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일[^\n]{0,20}?기준")
REV_RE = re.compile(r"※?\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일[^\n]{0,40}?(수정|추가|변경|보완)")
OG_RE = re.compile(r'<meta property="og:title" content="([^"]*)"')
H1_RE = re.compile(r'class="title">([^<]{1,120})<')


def table_fragments(html_text):
    t = html_text.replace("\r\n", "\n")
    return re.findall(r"<table\b.*?</table>", t, re.S | re.I)


def heading_of(ctx):
    for line in reversed(ctx or []):
        s = line.strip()
        if re.match(r"^(■|\d+\.|▶|\[|<|▼|●)", s) and len(s) <= 120:
            return s
    return (ctx[-1][:120] if ctx else "")


def build(docs=None, out=OUT):
    docs = docs or documents()
    parsed = {}
    for d in docs:
        b, m = cached(d["url"])
        if b is None:
            continue
        html_text = b.decode("utf-8", errors="replace")
        parsed[d["id"]] = (d, m, html_text, parse(html_text))
    # 사이트 공통 머리·꼬리(여러 문서에 반복되는 단락)는 본문에서 뺀다
    freq = Counter()
    for _, _, _, p in parsed.values():
        freq.update({x["text"] for x in p["paragraphs"]})
    common = {t for t, n in freq.items() if n >= max(5, int(len(parsed) * 0.3))}
    out.mkdir(parents=True, exist_ok=True)
    meta_rows, table_rows, cell_rows, note_rows = [], [], [], []
    for sid, (d, m, html_text, p) in parsed.items():
        frags = table_fragments(html_text)
        body = [x for x in p["paragraphs"] if x["text"] not in common]
        alltext = "\n".join(x["text"] for x in body) + "\n" + "\n".join(
            (c["text"] if c else "") for t in p["tables"] for row in t["grid"] for c in row)
        bd = BASIS_RE.search(alltext)
        revs = sorted({"%s-%02d-%02d" % (y, int(mo), int(da)) for y, mo, da, _ in REV_RE.findall(alltext)})
        og = OG_RE.search(html_text)
        h1 = H1_RE.search(html_text)
        title = (og.group(1) if og else (h1.group(1) if h1 else d["label"])).strip()
        meta_rows.append({"doc_id": sid, "url": d["url"], "final_url": m.get("final_url"), "status": m.get("status"),
                          "response_sha256": m.get("sha256"), "size": m.get("size"),
                          "fetched_at": m.get("fetched_at"), "title": title, "label": d["label"],
                          "basis_date": ("%s-%02d-%02d" % (bd.group(1), int(bd.group(2)), int(bd.group(3)))) if bd else "",
                          "revision_dates": ";".join(revs), "tables": len(p["tables"]),
                          "tr_total": sum(t["tr_count"] for t in p["tables"]),
                          "images_in_body": sum(1 for i in p["images"] if "uploads" in i["src"]),
                          "images_in_tables": sum(1 for i in p["images"] if "uploads" in i["src"] and i["in_table"]),
                          "note_lines": 0})
        for t in p["tables"]:
            frag = frags[t["ordinal"]] if t["ordinal"] < len(frags) else ""
            g = t["grid"]
            cells = [c for row in g for c in row if c and not c["copy"]]
            table_rows.append({"doc_id": sid, "table_no": t["ordinal"] + 1, "tr_count": t["tr_count"],
                               "grid_rows": len(g), "grid_cols": max((len(r) for r in g), default=0),
                               "origin_cells": len(cells),
                               "struck_cells": sum(1 for c in cells if c["struck"]),
                               "merged_cells": sum(1 for c in cells if c["span"] != [1, 1]),
                               "fragment_sha256": hashlib.sha256(frag.encode()).hexdigest() if frag else "",
                               "heading": heading_of(t["context"])})
            for r, row in enumerate(g):
                for c, cell in enumerate(row):
                    if not cell or cell["copy"]:
                        continue
                    live = cell["live"]
                    long = len(live) > MAX_CELL
                    cell_rows.append({"doc_id": sid, "table_no": t["ordinal"] + 1, "r": r, "c": c,
                                      "rowspan": cell["span"][0], "colspan": cell["span"][1],
                                      "th": int(cell["th"]),
                                      "text": (live[:MAX_CELL] + "…") if long else live,
                                      "text_sha256": hashlib.sha256(live.encode()).hexdigest()[:16],
                                      "truncated": int(long), "struck": cell["struck"] or "",
                                      "colors": ";".join(cell["colors"]), "bg": cell["bg"] or "",
                                      "bold": int(cell["bold"])})
        n = 0
        for i, x in enumerate(body):
            s = x["text"]
            if len(s) <= 300 and NOTE_RE.match(s):
                n += 1
                note_rows.append({"doc_id": sid, "para_no": i, "text": s, "strike": int(x["strike"]),
                                  "strike_part": int(x["strike_part"]), "colors": ";".join(x["colors"])})
        meta_rows[-1]["note_lines"] = n
    for name, rows in (("documents.csv", meta_rows), ("tables.csv", table_rows), ("cells.csv", cell_rows),
                       ("notes.csv", note_rows)):
        with open(out / name, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["empty"], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    return {"documents": len(meta_rows), "tables": len(table_rows), "cells": len(cell_rows), "notes": len(note_rows)}


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False))
