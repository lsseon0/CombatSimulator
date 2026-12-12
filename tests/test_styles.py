"""두 스타일 팩(vdf_solo·vindictus_mmo): AND/OR 조건, 설계도 중복, 장비 교체, 수령 한도, 캐릭터 전환,
아이템 레벨·연마 문턱, 주간 공유 제한, 확률 옵션, 스타일 간 목표 매칭."""
import json
import unittest
from pathlib import Path

from growthsim.growth import EntryRejected, GrowthSim
from growthsim.pack import PackError, load_pack, validate_pack, variant_settings
from growthsim.style_compare import match_goals

ROOT = Path(__file__).resolve().parent.parent
VDF = ROOT / "packs" / "vdf_solo.json"
MMO = ROOT / "packs" / "vindictus_mmo.json"


class _Fixed:
    """확률 강화 결과를 고정하는 난수열."""
    def __init__(self, v):
        self.v = v

    def random(self):
        return self.v


def sim(path, cohort="novice_50", timing="hold", options=None, pack=None):
    p = pack or load_pack(path)
    return GrowthSim(p, cohort, variant_settings(p, timing=timing, options=options), seed=1)


def give(s, **grant):
    s._grant("test", grant)
    s._settle()


def clear(s, *contents):
    for c in contents:
        s.attempt(c, success=True)


def atk(s, line="weapon"):
    return s.stat("attack", [line])


class TestAndOr(unittest.TestCase):
    def test_missing_and_condition_blocks_entry(self):
        s = sim(VDF)
        clear(s, "intro", "region_field")              # 지역 클리어는 됐지만 레벨 3 미만
        self.assertLess(s.level(), 3)
        self.assertNotIn("special_mission", s.unlocked)
        with self.assertRaises(EntryRejected):
            s.attempt("special_mission", success=True)
        give(s, xp=70 - s.earned("xp"))
        self.assertIn("special_mission", s.unlocked)

    def test_mmo_raid_needs_level_and_story(self):
        s = sim(MMO)
        give(s, xp=250)                               # 레벨 6이지만 스토리 미완료
        self.assertGreaterEqual(s.level(), 5)
        self.assertNotIn("raid_1", s.unlocked)
        clear(s, "prologue", "story_2")
        self.assertIn("raid_1", s.unlocked)
        s2 = sim(MMO)
        clear(s2, "prologue", "story_2")              # 스토리는 됐지만 레벨 부족
        self.assertLess(s2.level(), 5)
        self.assertNotIn("raid_1", s2.unlocked)

    def test_mmo_craft_needs_npc_quest_and_trial(self):
        s = sim(MMO)
        clear(s, "prologue", "story_2", "npc_quest")
        give(s, mat_common=20, gold=100)
        self.assertTrue(s.has_gear("supply_sword"))
        self.assertFalse(s.prereq_met("craft_sword"))  # 숙련 시험 미완료
        with self.assertRaises(PackError):
            s.invest("craft_sword")
        give(s, xp=180)
        clear(s, "prof_trial")
        self.assertTrue(s.invest("craft_sword"))
        self.assertFalse(s.has_gear("supply_sword"))  # 기존 장비를 소모
        self.assertEqual(s.char[s.active]["equipped"]["weapon"], "crafted_sword")

    def test_or_unlock_from_either_path(self):
        a = sim(VDF)
        clear(a, "intro", "region_field", "region_boss")
        self.assertIn("frost_chase", a.unlocked)
        b = sim(VDF)
        clear(b, "intro", "region_field")
        give(b, xp=70)
        clear(b, "special_mission")
        self.assertNotIn("region_boss", b.first_clear)
        self.assertIn("frost_chase", b.unlocked)

    def test_blueprint_two_paths_no_duplicate(self):
        s = sim(VDF)
        clear(s, "intro", "region_field", "region_boss")
        give(s, xp=70)
        clear(s, "special_mission")
        got = [it for _t, _src, it in s.ledger_items if it == "bp_t1"]
        self.assertEqual(got, ["bp_t1"])              # 두 경로 모두 열었지만 설계도는 1회
        self.assertEqual(s.items["bp_t1"], s.first_clear["region_boss"])


class TestWeaponReplace(unittest.TestCase):
    def setUp(self):
        self.s = sim(VDF)
        clear(self.s, "intro", "region_field", "region_boss")

    def test_craft_only_is_zero(self):
        s = self.s
        give(s, ore=10, hanner=10)
        self.assertTrue(s.invest("t1_craft"))
        self.assertEqual(s.char[s.active]["equipped"]["weapon"], "t1_weapon")
        self.assertEqual(atk(s), 0)                   # 제작만으로는 무기 공격 0
        give(s, emblem=3, hanner=2)
        s.invest("t1_mastery")
        self.assertEqual(atk(s), 2)

    def test_t2_replaces_not_adds(self):
        s = self.s
        give(s, ore=20, hanner=30, emblem=3, frostcore=3)
        s.invest("t1_craft")
        s.invest("t1_mastery")
        s.items["bp_t2"] = s.play                     # 설계도만 직접 지급(경로 검증은 별도)
        s._settle()
        s.invest("t2_craft")
        self.assertEqual(atk(s), 2)                   # 숙련 전 T2(0)는 T1(+2)보다 약해 장착하지 않음
        self.assertEqual(s.char[s.active]["equipped"]["weapon"], "t1_weapon")
        s.invest("t2_mastery")
        self.assertEqual(s.char[s.active]["equipped"]["weapon"], "t2_weapon")
        self.assertEqual(atk(s), 4)                   # 4, 6 아님
        self.assertEqual(s.goal_value("X2"), 2)


class TestClaims(unittest.TestCase):
    def test_supply_thresholds_once_each(self):
        s = sim(VDF)
        for _ in range(12):
            give(s, credit=1)
        for c in ("C/supply_1", "C/supply_2", "C/supply_3"):
            self.assertEqual(s.claim_n[c], 1)
            self.assertFalse(s.claim(c))
        ins = [src for _t, _s, src, _c, _n in s.ledger_in if src.startswith("C/supply")]
        self.assertEqual(sorted(set(ins)), ["C/supply_1", "C/supply_2", "C/supply_3"])
        self.assertEqual(s.earned("hanner"), 4 + 6)

    def test_supply_gear_once_per_character(self):
        s = sim(MMO)
        clear(s, "prologue")
        self.assertEqual(s.claim_n["C/supply_gear"], 1)
        s.switch_character("alt")
        s._settle()
        self.assertEqual(s.claim_n["C/supply_gear"], 2)   # 보조 캐릭터 몫 1회
        self.assertTrue(s.has_gear("supply_sword"))
        s.switch_character("hero")
        s.switch_character("alt")
        s._settle()
        self.assertEqual(s.claim_n["C/supply_gear"], 2)   # 다시 전환해도 중복 없음


class TestCharacters(unittest.TestCase):
    def test_switch_keeps_growth_no_duplicates(self):
        s = sim(VDF)
        clear(s, "intro", "region_field", "region_boss")
        give(s, ap=5, ore=20, hanner=20, emblem=3)
        for i in ("active_1", "node_common_1", "node_excl_1", "t1_craft", "t1_mastery"):
            s.invest(i)
        lv_claims = dict(s.claim_n)
        main_atk = s.stat("attack")
        s.switch_character("delia")
        s._settle()
        self.assertIn("node_common_1", s.done)        # 공용 노드: 계정 공유
        self.assertNotIn("node_excl_1", s.done)       # 전용 노드·무기·숙련: 캐릭터별
        self.assertNotIn("active_1", s.done)
        self.assertNotIn("t1_craft", s.done)
        self.assertEqual(atk(s), 0)
        self.assertTrue(s.has_item("bp_t1"))          # 설계도는 계정 보유
        self.assertEqual(dict(s.claim_n), lv_claims)   # 계정 수령 재지급 없음
        s.invest("active_1")                          # 델리아 첫 액티브(이 캐릭터 1회)
        with self.assertRaises(PackError):
            s.invest("active_1")
        s.switch_character("lisita")
        self.assertEqual(s.stat("attack"), main_atk)  # 기존 성장 유지
        self.assertEqual(s.switches, 2)

    def test_companion_goals_judged_on_main(self):
        s = sim(VDF)
        clear(s, "intro")
        s.switch_character("delia")
        give(s, ap=3)
        s.invest("active_1")
        self.assertIsNone(s.inv_track["active_1"]["invested"])   # 주 캐릭터 기록에 넣지 않음
        s.invest("node_common_1")
        self.assertIsNotNone(s.inv_track["node_common_1"]["invested"])  # 계정 범위는 기록


class TestThresholds(unittest.TestCase):
    def setUp(self):
        s = self.s = sim(MMO, options={"chance": False})
        clear(s, "prologue", "story_2", "npc_quest")
        give(s, xp=250)
        clear(s, "prof_trial", "raid_1")
        give(s, mat_common=40, mat_rare=20, gold=500, acc_stone=20, polish_stone=50)

    def test_accessory_item_level(self):
        s = self.s
        self.assertEqual(s.item_level("accessory"), 10)
        self.assertFalse(s.prereq_met("acc_enh_1"))
        s.invest("craft_ring")
        self.assertEqual(s.item_level("accessory"), 20)
        self.assertTrue(s.prereq_met("acc_enh_1"))
        self.assertTrue(s.invest("acc_enh_1"))
        self.assertEqual(atk(s, "accessory"), 3)      # 반지 2 + 강화 1(교체 아님: 같은 장비에 붙음)

    def test_upper_polish_needs_lower_max(self):
        s = self.s
        s.invest("craft_sword")
        s.invest("promote_sword")
        self.assertEqual(s.char[s.active]["equipped"]["weapon"], "promoted_sword")
        self.assertFalse(s.prereq_met("polish_atk2_1"))
        s.invest("polish_atk_1")
        s.invest("polish_atk_2")
        self.assertFalse(s.prereq_met("polish_atk2_1"))   # 하위 연마 MAX 전
        s.invest("polish_def_1")
        self.assertFalse(s.prereq_met("polish_atk2_1"))   # 다른 부위 연마는 무관
        s.invest("polish_atk_3")
        self.assertTrue(s.prereq_met("polish_atk2_1"))
        self.assertEqual(atk(s, "polish"), 3)


class TestWeeklyShared(unittest.TestCase):
    def _ready(self, options):
        s = sim(MMO, options=options)
        clear(s, "prologue", "story_2")
        give(s, xp=250)
        return s

    def test_raid_cap_shared_across_switch(self):
        s = self._ready({"limits": True})
        clear(s, *["raid_1"] * 3)
        s.switch_character("alt")
        clear(s, *["raid_1"] * 3)
        self.assertEqual(s.period("week"), 0)
        n = len([1 for *_x, src, cur, _n in s.ledger_in if src == "R/raid_1/repeat" and cur == "gold"])
        self.assertEqual(n, 6)
        clear(s, "raid_1")                             # 같은 주 7번째: 캐릭터를 바꿔도 상한 공유
        self.assertEqual(s.capped["R/raid_1/repeat"], 1)
        while s.period("week") == 0:
            s.start_session()
        clear(s, "raid_1")                             # 다음 주는 다시 지급
        self.assertEqual(s.capped["R/raid_1/repeat"], 1)

    def test_no_cap_when_option_off(self):
        s = self._ready({"limits": False})
        clear(s, *["raid_1"] * 8)
        self.assertEqual(sum(s.capped.values()), 0)

    def test_weekly_choice_shared(self):
        s = self._ready({"weekly_choice": True})
        clear(s, "raid_1")
        self.assertEqual(s.claim_n["C/weekly_choice"], 1)
        s.switch_character("alt")
        s._settle()
        self.assertFalse(s.claim("C/weekly_choice"))   # 같은 공유 그룹·같은 주
        self.assertEqual(s.claim_n["C/weekly_choice"], 1)
        while s.period("week") == 0:
            s.start_session()
        s._settle()
        self.assertEqual(s.claim_n["C/weekly_choice"], 2)

    def test_weekly_choice_absent_when_off(self):
        s = self._ready({})
        self.assertNotIn("C/weekly_choice", s.claims)


class TestChanceOptions(unittest.TestCase):
    def _sword(self, options):
        s = sim(MMO, options=options)
        clear(s, "prologue", "story_2", "npc_quest")
        give(s, xp=250)
        clear(s, "prof_trial", "raid_1")
        give(s, mat_common=40, mat_rare=20, gold=500, core=5)
        s.invest("craft_sword")
        s.invest("promote_sword")
        return s

    def test_off_always_succeeds(self):
        s = self._sword({})
        s.rng_enh = _Fixed(0.999)
        self.assertTrue(s.invest("enh_sword_1"))

    def test_fail_spends_cost_and_pity_raises_rate(self):
        s = self._sword({"chance": True, "pity": True})
        s.rng_enh = _Fixed(0.85)                       # 0.8 실패, 0.9(보정 1회) 성공
        gold = s.balance("gold")
        self.assertFalse(s.invest("enh_sword_1"))
        self.assertNotIn("enh_sword_1", s.done)
        self.assertEqual(s.balance("gold"), gold - 15)
        self.assertTrue(s.invest("enh_sword_1"))
        self.assertEqual(s.enh["enh_sword_1"], {"attempts": 2, "fails": 1, "boosted": 0})

    def test_no_pity_keeps_failing(self):
        s = self._sword({"chance": True})
        s.rng_enh = _Fixed(0.85)
        self.assertFalse(s.invest("enh_sword_1"))
        self.assertFalse(s.invest("enh_sword_1"))

    def test_core_boost_consumes_core(self):
        s = self._sword({"chance": True, "core_boost": True})
        s.rng_enh = _Fixed(0.95)                       # 0.8 + 0.25
        core = s.balance("core")
        self.assertTrue(s.invest("enh_sword_1"))
        self.assertEqual(s.balance("core"), core - 1)


class TestSchemaAndMatch(unittest.TestCase):
    def test_v2_keys_rejected_in_v1(self):
        p = json.loads((ROOT / "packs" / "frontier_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(p["pack"]["schema"], "growth-pack/1")
        p["gear"] = {}
        with self.assertRaises(PackError):
            validate_pack(p)

    def test_packs_mark_basis(self):
        for f in (VDF, MMO):
            p = load_pack(f)
            self.assertTrue(p["provenance"]["official_rules"])
            for g in p["goals"].values():
                self.assertIn(g.get("basis"), ("official_rule", "requested_spec", "virtual"))

    def test_style_match_only_equivalent(self):
        a, b = load_pack(VDF), load_pack(MMO)
        pairs, excluded = match_goals(a, b)
        self.assertEqual(sorted(k for k, _ga, _gb in pairs), ["craft_weapon_equipped", "upper_weapon_equipped"])
        self.assertIn("G1", [g for _s, g, _r in excluded])
        b["goals"]["X2"]["deadline"]["value"] = 999   # 기한이 다르면 직접 비교하지 않는다
        pairs, excluded = match_goals(a, b)
        self.assertEqual([k for k, _ga, _gb in pairs], ["craft_weapon_equipped"])
        self.assertTrue(any(g == "X2" for _s, g, _r in excluded))


if __name__ == "__main__":
    unittest.main()
