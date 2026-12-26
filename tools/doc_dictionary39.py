"""엑셀 원본 데이터 사전(docs/39-excel-roadmap/data-dictionary.md)을 표 정의(growthsim.workbook.TABLES)에서 만든다.

    python tools/doc_dictionary39.py > docs/39-excel-roadmap/data-dictionary.md
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from growthsim.workbook import TABLES, REQUIRED_TABLES  # noqa: E402

TYP = {"str": "글자", "num": "수", "int": "정수", "bool": "예/아니오", "list": "목록(쉼표)"}
KIND = {"key": "키", "input": "입력", "calc": "계산(읽지 않음)"}


def main():
    out = ["# 엑셀 원본 데이터 사전(39차)", "",
           "이 문서는 `tools/doc_dictionary39.py`가 `growthsim/workbook.py`의 표 정의에서 만든다. 손으로 고치지 않는다.",
           "앱은 시트 위치가 아니라 **표 ID·열 키(머리글 이름)**로 읽는다. 행 순서·정렬·필터는 결과를 바꾸지 않는다(인수 01).",
           "회색 계산 열(`calc`)과 `…보기` 열은 사람이 읽는 표시용이고 앱이 읽지 않는다. 입력 열에 수식이 있으면 오류다.", ""]
    for tid, t in TABLES.items():
        req = "필수" if tid in REQUIRED_TABLES else "선택"
        out += [f"## {t['sheet']} · {t['name']} (`{tid}`, {req})", ""]
        if t.get("help"):
            out += [t["help"], ""]
        out += ["| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |", "|---|---|---|---|---|---|"]
        for c in t["cols"]:
            note = (getattr(c, "note", "") or "").replace("|", "/").replace("\n", " ")
            ref = c.ref or (", ".join(map(str, c.enum))[:80] if c.enum else "")
            out.append(f"| {c.label} | `{c.key}` | {KIND.get(c.kind, c.kind)} | {TYP.get(c.typ, c.typ)} | {ref} | {note} |")
        out.append("")
    print("\n".join(out))


if __name__ == "__main__":
    main()
