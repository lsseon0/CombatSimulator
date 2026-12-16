"""39차 회귀: 검토 재생 상태(state_trace.Replay)가 공용 성장 슬롯 장착(slot_equip: 무기 조정·동료 지시)을 잃지 않는다.

장착 중 효과(equip_effects)는 캐릭터 개조와 공용 슬롯 두 곳에서 온다. 재생 상태가 공용 슬롯을 모르면
검토 기준(stat_of)을 재생할 때 오류가 나거나, 슬롯 효과가 빠진 값으로 판정한다. 실제 값은 같은 실행의 엔진 상태와 대조한다."""
import unittest
from pathlib import Path

from growthsim import wbrun as W
from growthsim.growth import GrowthSim
from growthsim.pack import load_pack, variant_settings
from growthsim.state_trace import Replay

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"


def _run(pack, cohort, seed, idx):
    st = variant_settings(pack, settle="fixed_point")
    sim = GrowthSim(pack, cohort, st, seed=seed, run_index=idx, trace=True)
    return sim.run()


def _replay_last(pack, sim):
    rp = Replay(pack, True, sim.main)
    st = None
    for _t, _lp, diff in sim.tracer.points:
        st = rp.apply(diff)
    return st


class ReplaySlotEquip(unittest.TestCase):
    def test_slot_effects_survive_replay(self):
        r = W.compile_source(EXP.read_bytes())
        self.assertFalse(r["errors"])
        pack = r["pack"]
        found = 0
        for idx in range(8):
            sim = _run(pack, "expert_50", 4101, idx)
            if not sim.slot_equip:
                continue
            found += 1
            st = _replay_last(pack, sim)
            self.assertEqual(dict(getattr(st, "slot_equip", {})), dict(sim.slot_equip), idx)
            for a in sim.char:
                self.assertEqual(st.equip_effects(a), sim.equip_effects(a), (idx, a))
        self.assertGreater(found, 0, "공용 슬롯을 장착한 표본이 하나도 없음")

    def test_replay_stat_of_on_pack_without_slots(self):
        pack = load_pack(ROOT / "packs" / "vdf_campaign.json")
        sim = _run(pack, "expert_50", 7, 0)
        st = _replay_last(pack, sim)
        for a in sim.char:
            self.assertEqual(st.stat_of(a, "atk"), sim.stat_of(a, "atk"), a)


if __name__ == "__main__":
    unittest.main()
