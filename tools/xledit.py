"""엑셀 대역 편집기(openpyxl). 기획자가 엑셀에서 하는 편집(행 추가·값 변경·행 삭제)을 자동 시험·실험에서 재현한다.

제품 코드(growthsim)는 이 모듈을 쓰지 않는다. 우리 xlsx 쓰기와 다른 구현(openpyxl)으로 저장해서
「엑셀에서 고쳐 저장한 파일」을 다시 읽을 수 있는지도 함께 확인한다.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from growthsim.workbook import TABLES  # noqa: E402


class Book:
    def __init__(self, data: bytes):
        self.wb = openpyxl.load_workbook(io.BytesIO(data))

    def save(self) -> bytes:
        buf = io.BytesIO()
        self.wb.save(buf)
        return buf.getvalue()

    # 표 위치: 머리글 행과 열 키 → 열 번호
    def _table(self, tid):
        tdef = TABLES[tid]
        ws = self.wb[tdef["sheet"]]
        labels = {c.label: c.key for c in tdef["cols"]} | {c.key: c.key for c in tdef["cols"]}
        for r in range(1, 12):
            m = {}
            for c in range(1, ws.max_column + 1):
                v = ws.cell(r, c).value
                h = str(v).strip() if v is not None else ""
                if h in labels:
                    m[labels[h]] = c
                elif h.startswith("우선순위:"):          # 동적 열(전투 기반에서 이름이 오는 우선순위 열)
                    m["prio:" + h.split(":", 1)[1]] = c
            if len(m) >= max(2, len(tdef["cols"]) // 3):
                return ws, r, m
        raise KeyError(f"표를 찾지 못함: {tid}")

    def rows(self, tid):
        ws, hr, m = self._table(tid)
        out = []
        for r in range(hr + 1, ws.max_row + 1):
            d = {k: ws.cell(r, c).value for k, c in m.items()}
            if any(v is not None for v in d.values()):
                out.append((r, d))
        return out

    def find(self, tid, **match):
        hits = [(r, d) for r, d in self.rows(tid) if all(d.get(k) == v for k, v in match.items())]
        if not hits:
            raise KeyError(f"{tid}: 행 없음 {match}")
        return hits

    def set(self, tid, row, **vals):
        ws, hr, m = self._table(tid)
        for k, v in vals.items():
            ws.cell(row, m[k]).value = v

    def update(self, tid, match: dict, **vals):
        for r, _ in self.find(tid, **match):
            self.set(tid, r, **vals)

    def append(self, tid, **vals):
        ws, hr, m = self._table(tid)
        last = max([r for r, _ in self.rows(tid)] or [hr])
        r = last + 1
        ws.insert_rows(r)
        for k, v in vals.items():
            ws.cell(r, m[k]).value = v
        for t in ws.tables.values():           # 엑셀 표 범위를 행 추가에 맞춰 늘린다(엑셀이 자동으로 하는 일)
            a, b = t.ref.split(":")
            col_b = "".join(ch for ch in b if ch.isalpha())
            row_b = int("".join(ch for ch in b if ch.isdigit()))
            if row_b < r:
                t.ref = f"{a}:{col_b}{r}"
        return r

    def copy_row(self, tid, match: dict, **override):
        (_, d), = self.find(tid, **match)[:1]
        return self.append(tid, **{**{k: v for k, v in d.items() if v is not None}, **override})

    def delete(self, tid, match: dict):
        ws, _, _ = self._table(tid)
        for r, _ in sorted(self.find(tid, **match), reverse=True):
            ws.delete_rows(r)
