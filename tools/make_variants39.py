"""39차 파생 엑셀 만들기(엑셀 대역 편집기 사용).

    python tools/make_variants39.py errors     # 오류 사본: 검증 화면 시연·인수 01·13용(일부러 틀린 칸 10곳)

원본 확장판(packs/workbook/last_light_expansion_39.xlsx)을 열어 기획자가 엑셀에서 하는 편집을 그대로 하고 저장한다.
조정 사본(_adjusted)은 실험 결과에 따라 tools/experiments39.py가 만든다.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xledit import Book  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"

# (설명, 기대 메시지 일부) — 시험이 각 오류가 칸과 함께 보이는지 확인한다.
ERRORS = [
    ("콘텐츠 키 중복", "키가 중복됩니다"),
    ("없는 품목 지급", "없는 품목입니다"),
    ("음수 지급량", "수량은 음수일 수 없습니다"),
    ("입력 열 수식", "입력 열에 수식이 있습니다"),
    ("선행 조건 순환", "선행 조건이 순환합니다"),
    ("지역 위반", "지역 위반"),
    ("누적 지표 소비", "누적 지표는 소비할 수 없습니다"),
    ("보유품 매 성공 지급", "보유품 중복 부여"),
    ("성공 분 0", "분은 0보다 커야 합니다"),
    ("같은 규칙 같은 품목 두 번", "같은 규칙에 같은 품목이 두 번"),
]


def make_errors(data: bytes) -> bytes:
    b = Book(data)
    b.copy_row("contents", {"key": "exp39_010"})                                    # 1 키 중복
    b.update("rewards", {"rule": "R/exp39_012/repeat", "item": "tide_knot"}, item="unknown_mat")  # 2 없는 품목
    b.update("rewards", {"rule": "R/f_ore/repeat", "item": "ore"}, qty=-2)            # 3 음수
    r, _ = b.find("costs", growth="t1_craft", item="hanner")[0]
    b.set("costs", r, qty="=2+3")                                                    # 4 입력 열 수식
    b.append("conditions", owner="growth", owner_key="node_common_1", field="requires", seq=1,
             type="성장 완료", ref="node_common_3")                                   # 5 순환
    b.append("rewards", rule="R/exp39_001/repeat", source="활동", source_key="exp39_001", event="매 성공",
             item="press_plate", qty=1, classify="계획 적용")                          # 6 지역 위반(r2 재료를 r1에서)
    b.append("costs", growth="t1_mastery", item="xp", qty=5)                          # 7 누적 지표 소비
    b.append("rewards", rule="R/exp39_002/repeat", source="활동", source_key="exp39_002", event="매 성공",
             item="ferry_pass", qty=1)                                                # 8 보유품 매 성공
    b.update("contents", {"key": "exp39_003"}, success_min=0)                        # 9 성공 분 0
    b.append("rewards", rule="R/s00_prologue/repeat", source="활동", source_key="s00_prologue", event="매 성공",
             item="xp", qty=3)                                                        # 10 같은 규칙·품목 두 번
    return b.save()


def main(argv):
    what = argv[1] if len(argv) > 1 else "errors"
    if what != "errors":
        raise SystemExit("사용: make_variants39.py errors")
    out = SRC.with_name("last_light_expansion_39_errors.xlsx")
    out.write_bytes(make_errors(SRC.read_bytes()))
    print(out.relative_to(ROOT))


if __name__ == "__main__":
    main(sys.argv)
