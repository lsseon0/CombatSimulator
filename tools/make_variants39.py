"""39차 파생 엑셀 만들기(엑셀 대역 편집기 사용).

    python tools/make_variants39.py errors     # 오류 사본: 검증 화면 시연·인수 01·13용(일부러 틀린 칸 10곳)
    python tools/make_variants39.py adjusted   # 조정안: 실험에서 찾은 병목 한 변수만 바꾼 후보(수초밭 정리 물길 매듭 1→2)
    python tools/make_variants39.py planner OUT.xlsx   # 기획자 실사용(실험 7): 신규 콘텐츠·신규 품목·지급처·비용·지급량 변경

원본 확장판(packs/workbook/last_light_expansion_39.xlsx)을 열어 기획자가 엑셀에서 하는 편집을 그대로 하고 저장한다.
조정안의 근거(변경 전후 수치)는 docs/39-excel-roadmap/experiments.md에 있다.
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


# 병목 조정(한 변수): 린 「도발 뒤 역습」 그룹이 선택 우선일 때 G0를 0%로 놓친 원인 = 연계기 재료(물길 매듭) 반복 공급 부족.
ADJUST = ("rewards", {"rule": "R/exp39_003/repeat", "item": "tide_knot"}, {"qty": 2})


def make_adjusted(data: bytes) -> bytes:
    b = Book(data)
    tid, match, vals = ADJUST
    b.update(tid, match, **vals)
    b.update("info", {"field": "reason"}, value="병목 조정: 수초밭 정리 매 성공 물길 매듭 1→2(한 변수)")
    b.update("info", {"field": "parent_version"}, value="last_light_expansion_39.xlsx")
    return b.save()


# 기획자 실사용(실험 7·인수 14): 엑셀에서 하는 네 가지 편집
PLANNER = {
    "new_content": "exp39_901", "new_item": "slag_seal",
    "cost_change": ("t1_mastery", "hanner", 3, 4), "payout_change": ("R/z39_rescue/repeat", "ore", 2, 3),
}


def make_planner(data: bytes) -> bytes:
    b = Book(data)
    # 1) 신규 보상 아이템 등록(2지역 재료)
    b.copy_row("items", {"key": "press_plate"}, key="slag_seal", name="슬래그 봉인", order=99,
               role="녹슨 배수로에서 나오는 2지역 재료. 선별 공방과 선별장 교대 지시가 나눠 쓴다",
               sources_view=None, uses_view=None)
    # 2) 신규 콘텐츠(기존 전투 프로필 참조) + 진입 조건(P05)
    b.copy_row("contents", {"key": "z39_rescue"}, key="exp39_901", name="녹슨 배수로 정리", order=200, success_min=8, fail_min=4,
               profile="x26_r2_chain", purpose="막힌 배수로를 치워 슬래그 봉인을 모으는 반복 의뢰", reward_role="선별 공방 재료 공급",
               alt_source="exp39_019")
    b.append("conditions", owner="contents", owner_key="exp39_901", field="unlock", seq=1, type="사건 도달", ref="P05")
    # 3) 지급처 연결: 새 콘텐츠(매 성공 2 + 골드 2) + 기존 2지역 탐색(잿가루 체질 매 성공 1)
    b.append("rewards", rule="R/exp39_901/repeat", source="활동", source_key="exp39_901", event="매 성공", item="slag_seal", qty=2,
             classify="계획 적용", basis="신규 재료 기본 공급")
    b.append("rewards", rule="R/exp39_901/repeat", source="활동", source_key="exp39_901", event="매 성공", item="hanner", qty=2,
             classify="보조 지급 허용", basis="반복 의뢰 기본 골드")
    b.append("rewards", rule="R/exp39_019/repeat", source="활동", source_key="exp39_019", event="매 성공", item="slag_seal", qty=1,
             classify="계획 적용", basis="두 번째 반복 공급처")
    # 4) 사용처 두 곳(경쟁): 선별 공방 2 · 선별장 교대 지시 1
    b.append("costs", growth="camp39_press", item="slag_seal", qty=2)
    b.append("costs", growth="ally39_press", item="slag_seal", qty=1)
    # 5) 기존 성장 비용 변경 · 6) 콘텐츠 지급량 변경
    g, it, _a, new = PLANNER["cost_change"]
    b.update("costs", {"growth": g, "item": it}, qty=new)
    rule, it, _a, new = PLANNER["payout_change"]
    b.update("rewards", {"rule": rule, "item": it}, qty=new)
    b.update("info", {"field": "reason"}, value="기획자 실사용: 녹슨 배수로·슬래그 봉인 추가, 숙련 골드 3→4, 폐갱 구조 철광석 2→3")
    return b.save()


def main(argv):
    what = argv[1] if len(argv) > 1 else "errors"
    if what == "errors":
        out = SRC.with_name("last_light_expansion_39_errors.xlsx")
        out.write_bytes(make_errors(SRC.read_bytes()))
    elif what == "adjusted":
        out = SRC.with_name("last_light_expansion_39_adjusted.xlsx")
        out.write_bytes(make_adjusted(SRC.read_bytes()))
    elif what == "planner" and len(argv) > 2:
        out = Path(argv[2]).resolve()
        out.write_bytes(make_planner(SRC.read_bytes()))
        print(out)
        return
    else:
        raise SystemExit("사용: make_variants39.py errors | adjusted | planner OUT.xlsx")
    print(out.relative_to(ROOT))


if __name__ == "__main__":
    main(sys.argv)
