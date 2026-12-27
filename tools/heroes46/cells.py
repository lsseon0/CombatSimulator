"""커밋된 정형 추출본(data/heroes_kr/extracted)에서 표를 다시 격자로 펼친다(원문 캐시 불필요)."""
import csv
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "data/heroes_kr/extracted"


@lru_cache(maxsize=1)
def _load(ext=str(EXT)):
    cells, tables, notes, docs = {}, {}, {}, {}
    with open(Path(ext) / "cells.csv", encoding="utf-8") as f:
        for c in csv.DictReader(f):
            cells.setdefault((c["doc_id"], int(c["table_no"])), []).append(c)
    with open(Path(ext) / "tables.csv", encoding="utf-8") as f:
        for t in csv.DictReader(f):
            tables[(t["doc_id"], int(t["table_no"]))] = t
    with open(Path(ext) / "notes.csv", encoding="utf-8") as f:
        for n in csv.DictReader(f):
            notes.setdefault(n["doc_id"], []).append(n)
    with open(Path(ext) / "documents.csv", encoding="utf-8") as f:
        for d in csv.DictReader(f):
            docs[d["doc_id"]] = d
    return cells, tables, notes, docs


def table_meta(doc, no):
    return _load()[1][(doc, no)]


def tables_of(doc):
    return sorted(no for (d, no) in _load()[1] if d == doc)


def notes(doc):
    return _load()[2].get(doc, [])


def document(doc):
    return _load()[3].get(doc)


def documents():
    return _load()[3]


def grid(doc, no):
    """[[cell]] 전개 격자. cell: dict(text, struck, colors, th, r0, c0, copy)."""
    cs = _load()[0].get((doc, no), [])
    g = {}
    for c in cs:
        r0, c0, rs, cspan = int(c["r"]), int(c["c"]), int(c["rowspan"]), int(c["colspan"])
        for dr in range(rs):
            for dc in range(cspan):
                g[(r0 + dr, c0 + dc)] = {"text": c["text"], "struck": c["struck"], "colors": c["colors"],
                                         "th": c["th"] == "1", "r0": r0, "c0": c0, "copy": (dr, dc) != (0, 0),
                                         "truncated": c["truncated"] == "1"}
    if not g:
        return []
    nr = max(r for r, _ in g) + 1
    nc = max(c for _, c in g) + 1
    return [[g.get((r, c)) for c in range(nc)] for r in range(nr)]


def texts(doc, no):
    return [[(c["text"] if c else "") for c in row] for row in grid(doc, no)]
