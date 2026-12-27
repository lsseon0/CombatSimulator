"""42차 시험 준비물: 경제 실험판 사본 만들기(openpyxl로 셀을 고친다. 원본 파일은 바꾸지 않는다)."""
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
ECON = ROOT / "packs" / "workbook" / "last_light_economy_41.xlsx"


def book():
    from xledit import Book
    return Book(ECON.read_bytes())


def gem41_bytes():
    """검증용 사본: 지역 재료 gem41(잿빛 선별장 r2) + 광맥 정찰 매 성공 5개 + 활성 시스템 polish(대상 ring,
    1단계 60분·2단계 120분, 각 gem41 2개). 공급 규칙은 모든 조건에 똑같이 들어간다."""
    b = book()
    b.copy_row("items", {"key": "ore"}, key="gem41", name="시험 보석", order=99, cap=None,
               role="42차 검증용 지역 재료(가설)")
    b.copy_row("rewards", {"rule": "R/f_ore/repeat", "item": "ore"}, item="gem41", qty=5, order=16, policy=None,
               classify="보조 지급 허용")
    b.copy_row("growth_systems", {"key": "weapon_enh"}, key="polish", name="연마", order=4, inv_order=4,
               enabled="Y", desc="42차 검증용 가설 성장")
    b.copy_row("growth_targets", {"key": "weapon"}, key="ring", name="반지", system="polish", order=4, start=0, max=2,
               slot="반지", swap=None)
    b.append("growth_stages", target="ring", stage=1, order=1, label="1", minutes=60)
    b.append("growth_stages", target="ring", stage=2, order=2, label="2", minutes=120)
    b.append("costs", growth="ring", stage=1, item="gem41", qty=2, order=9900)
    b.append("costs", growth="ring", stage=2, item="gem41", qty=2, order=9901)
    return b.save()


def edited_bytes(edits):
    """edits = [(시트 이름, 셀, 값)]: 지정 셀만 바꾼 사본."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(ECON.read_bytes()))
    for sheet, cell, value in edits:
        wb[sheet][cell].value = value
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
