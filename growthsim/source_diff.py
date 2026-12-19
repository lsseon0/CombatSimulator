"""40차 I: 두 엑셀 원본의 입력 차이를 표·행·칸 단위로 대조한다.

- 행은 안정된 키로 맞춘다(키 열이 있는 표는 그 키, 없는 표는 자연 키: 지급표 = 규칙×품목, 성장비용 = 성장×품목 …).
  행 순서·「순서」 열·파생(calc) 열만 바뀐 것은 차이가 아니다.
- 추가·삭제·수정을 칸 위치와 함께 낸다. 같은 품목·수량이 다른 규칙으로 옮겨 가면 「지급처 이동」으로 묶는다.
- 성장 목표(마감·최소·필요 성장), 조건, 최초 자격(별도 수령), 예외, 정책 계획, 배분 계획, 해금·비용 등 모든 입력 표를 본다.
"""
from __future__ import annotations

import json

from .workbook import TABLES, load_rows
from .xlsx import read_book

NATURAL = {
    "rewards": ("rule", "item"),
    "costs": ("growth", "item"),
    "effects": ("growth", "kind", "stat", "line", "gear", "action", "mod_kind"),
    "conditions": ("owner", "owner_key", "field", "seq"),
    "alloc": ("bundle", "segment", "item", "supplier"),
}
IGNORE = {"order"}
WHAT = {("rewards", "qty"): "지급량", ("costs", "qty"): "성장 비용"}     # 39차 화면과 같은 이름


def _rows(data, combat):
    T, _errs = load_rows(read_book(data), combat)
    return T


def _key(tid, r, i):
    k = TABLES[tid].get("key")
    v = r["v"]
    if k:
        return (str(v.get(k)),)
    nat = NATURAL.get(tid)
    if nat:
        return tuple("" if v.get(c) is None else str(v.get(c)) for c in nat)
    return ("#", json.dumps(v, ensure_ascii=False, sort_keys=True, default=str))   # 키 없는 표: 내용 자체가 키


def _cols(tid):
    return [c for c in TABLES[tid]["cols"] if c.kind != "calc" and c.key not in IGNORE]


def _norm(v):
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, str):
        v = v.strip()
        return v or None
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v] or None
    return v


def diff_tables(TA, TB, limit=2000):
    out = []
    for tid in TABLES:
        if tid == "info":
            continue
        ra, rb = TA.get(tid), TB.get(tid)
        sheet = TABLES[tid]["sheet"]
        if ra is None and rb is None:
            continue
        if (ra is None) != (rb is None):
            out.append({"table": sheet, "tid": tid, "what": "표 추가" if ra is None else "표 삭제", "key": "", "cell": None})
            continue
        A = {_key(tid, r, i): r for i, r in enumerate(ra)}
        B = {_key(tid, r, i): r for i, r in enumerate(rb)}
        cols = _cols(tid)
        added, removed = [], []
        for k in A.keys() | B.keys():
            if k not in A:
                added.append(k)
            elif k not in B:
                removed.append(k)
            else:
                for c in cols:
                    x, y = _norm(A[k]["v"].get(c.key)), _norm(B[k]["v"].get(c.key))
                    if x != y:
                        what = WHAT.get((tid, c.key), "수정")
                        out.append({"table": sheet, "tid": tid, "what": what, "key": " · ".join(k), "field": c.label,
                                    "col": c.key, "a": x, "b": y,
                                    "cell": f"{sheet}!{B[k]['ref'].get(c.key) or A[k]['ref'].get(c.key) or ''}"})
        # 지급처 이동: 같은 품목·수량이 지워진 규칙에서 새 규칙으로
        if tid == "rewards":
            for ka in list(removed):
                va = A[ka]["v"]
                kb = next((kb for kb in added if B[kb]["v"].get("item") == va.get("item")
                           and _norm(B[kb]["v"].get("qty")) == _norm(va.get("qty"))), None)
                if kb is not None:
                    removed.remove(ka)
                    added.remove(kb)
                    out.append({"table": sheet, "tid": tid, "what": "지급처 이동", "key": f"{va.get('item')}",
                                "a": " · ".join(ka), "b": " · ".join(kb),
                                "cell": f"{sheet}!{B[kb]['ref'].get('rule') or ''}"})
        for k in sorted(added):
            r = B[k]
            out.append({"table": sheet, "tid": tid, "what": "추가", "key": " · ".join(k[1:] if k[0] == "#" else k),
                        "cell": f"{sheet}!A{r['row']}"})
        for k in sorted(removed):
            r = A[k]
            out.append({"table": sheet, "tid": tid, "what": "삭제", "key": " · ".join(k[1:] if k[0] == "#" else k),
                        "cell": f"(이전 파일) {sheet}!A{r['row']}"})
    out.sort(key=lambda d: (list(TABLES).index(d["tid"]), d["what"], str(d.get("key")), str(d.get("field") or "")))
    return out[:limit], len(out)


def diff_sources(data_a, data_b, combat_a, combat_b):
    TA, TB = _rows(data_a, combat_a), _rows(data_b, combat_b)
    rows, total = diff_tables(TA, TB)
    return {"rows": rows, "total": total, "truncated": total > len(rows)}
