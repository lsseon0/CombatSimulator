"""growth-pack/3 캠페인: 액터·액션 기록, 1→5회차 전환, 조작/동료 배타, 주 진행 검증, 하드코딩 없음.

팩(packs/vdf_campaign.json)의 액터·액션·수치·회차 규칙은 모두 가상이다.
"""
import copy
from unittest import mock
import unittest
from collections import Counter
from pathlib import Path

from growthsim.campaign import CYCLE_MARK, CampaignSim, action_status
from growthsim.campaign_report import aggregate_campaign, format_campaign
from growthsim.growth import GrowthSim, replay_growth
from growthsim.growth_batch import aggregate
from growthsim.pack import PackError, load_pack, validate_pack, variant_settings

ROOT = Path(__file__).resolve().parent.parent
CAMP = ROOT / "packs" / "vdf_campaign.json"
PACK = load_pack(CAMP)


def settings(pack=PACK, **kw):
    s = variant_settings(pack)
    s.update(kw)
    return s


def full_run(cohort="expert_50", seed=11, run_index=0, pack=PACK, **kw):
    return GrowthSim(pack, cohort, settings(pack, **kw), seed=seed, run_index=run_index).run()


def errors_of(pack):
    try:
        validate_pack(pack)
    except PackError as e:
        return str(e)
    return ""


def play_until_ready(s, limit=400):
    """이번 회차 완료 자격(이정표 P11)까지 정책대로 고르되 결과는 모두 성공으로 둔다."""
    for _ in range(limit):
        if s.cycle in s.cycle_ready:
            return
        c = s.choose()
        if c is None:
            s.start_session()
            continue
        s.attempt(c, success=True)
    raise AssertionError(f"{s.cycle}회차 완료 자격에 이르지 못함")


def state_of(s):
    """회차 전환에서 유지돼야 하는 계정·액터 상태."""
    return {
        "bal": {k: v for k, v in s.bal.items() if v},
        "items": dict(s.items) if isinstance(s.items, dict) else sorted(s.items),
        "unlocked_actors": sorted(s.actor_unlocks),
        "chars": {a: {"learned": sorted(ch["learned"]), "done": sorted(ch["done"]),
                      "equipped": dict(ch["equipped"])}
                  for a, ch in s.char.items()},
        "account_done": sorted(getattr(s, "acc_done", [])),
        "level": s.level() if callable(getattr(s, "level", None)) else None,
    }


class PackShape(unittest.TestCase):
    def test_pack_validates_and_counts_come_from_pack(self):
        validate_pack(PACK)
        self.assertEqual(len(PACK["actors"]), 12)
        self.assertEqual([m["id"] for m in PACK["milestones"]], [f"P{i:02d}" for i in range(12)])
        starts = [a for a, d in PACK["actors"].items() if d.get("start_choice")]
        self.assertEqual(sorted(starts), ["flash_sword", "guard_sword", "heavy"])
        for a in PACK["actors"]:
            kinds = Counter(x["kind"] for x in PACK["actions"].values() if x["actor"] == a)
            self.assertEqual(kinds, {"signature": 1, "active": 4, "variant": 2}, a)
            init = [x for x, d in PACK["actions"].items() if d["actor"] == a and d.get("initial")]
            self.assertEqual(len(init), 2, a)        # 대표 액션 + 초기 액티브 1
        self.assertIn("가상", PACK["pack"]["data_notice"])
        self.assertIn("원작 공식 사양이 아닙니다", PACK["pack"]["data_notice"])

    def test_main_path_rejects_growth_conditions(self):
        p = copy.deepcopy(PACK)
        p["contents"]["s03_companion"]["unlock"].append({"type": "learned", "action": "guard_sword.counter"})
        self.assertIn("s03_companion", errors_of(p))
        p = copy.deepcopy(PACK)
        p["milestones"][6]["when"].append({"type": "invested", "investment": "t1_mastery"})
        self.assertIn("milestones", errors_of(p))
        p = copy.deepcopy(PACK)
        p["campaign"]["complete_when"].append({"type": "gear", "gear": "t2_weapon"})
        self.assertIn("complete_when", errors_of(p))
        p = copy.deepcopy(PACK)                 # 액터 해금도 액터 육성 조건을 쓰지 않는다
        p["actors"]["lancer"]["unlock"] = [{"type": "learned", "action": "guard_sword.counter"}]
        self.assertTrue(errors_of(p))

    def test_action_definition_checks(self):
        p = copy.deepcopy(PACK)
        p["actions"]["guard_sword.counter"]["of"] = "flash_sword.dodge"
        self.assertTrue(errors_of(p))
        p = copy.deepcopy(PACK)
        p["actions"]["guard_sword.counter"]["trigger"] = "no_such_opportunity"
        self.assertTrue(errors_of(p))
        p = copy.deepcopy(PACK)
        p["policies"]["actor_plans"]["guard_main"]["1"]["companions"] = ["guard_sword"]
        self.assertTrue(errors_of(p))           # 조작자와 같은 액터를 동료로 둘 수 없다


class ActionRecords(unittest.TestCase):
    """같은 장비·같은 발동 기회에서 액션 구성만 다르면 액션 기록이 달라진다."""

    @classmethod
    def setUpClass(cls):
        base = full_run("novice_50", seed=5)
        cls.log, cls.finished = list(base.log), base.finished
        cls.base = replay_growth(PACK, cls.log, settings(), "novice_50", finished=cls.finished)
        cls.prot = replay_growth(PACK, cls.log, settings(actor_plan="guard_protect"), "novice_50",
                                 finished=cls.finished)

    def test_replay_matches_original_activity(self):
        self.assertEqual(self.base.mismatch, [])
        self.assertEqual(self.prot.mismatch, [])
        self.assertGreaterEqual(self.base.cycle, 3)

    def test_counter_vs_protect_same_gear_same_opportunities(self):
        b, p = self.base, self.prot
        for a in ("guard_sword", "marksman"):
            self.assertEqual(b.char[a]["equipped"], p.char[a]["equipped"])   # 같은 장비
            self.assertEqual(b.char[a]["done"], p.char[a]["done"])
        key = lambda x: (3, "player", "guard_sword", f"guard_sword.{x}")
        # 대표 액션(가드)의 기회·성공은 같다
        self.assertEqual(b.act[key("guard")], p.act[key("guard")])
        self.assertGreater(b.act[key("guard")]["success"], 0)
        # 반격 변형: 가드 성공 뒤에만 반격, 보호 변형 기록 없음
        bc = b.act[key("counter")]
        self.assertGreater(bc["used"], 0)
        self.assertLessEqual(bc["used"], b.act[key("guard")]["success"])
        self.assertGreater(bc["unused_precondition"], 0)      # 가드 실패 때는 반격하지 못했다
        self.assertEqual(b.act[key("protect")].get("used", 0), 0)
        # 보호 변형: 같은 가드 성공 뒤 반격 대신 후속 방어 행동이 기록된다
        pp = p.act[key("protect")]
        self.assertGreater(pp["used"], 0)
        self.assertEqual(p.act[key("counter")].get("used", 0), 0)
        self.assertEqual(pp["used"] + pp.get("unused_resource", 0) + pp.get("unused_cooldown", 0),
                         bc["used"] + bc.get("unused_resource", 0) + bc.get("unused_cooldown", 0))
        self.assertGreater(b.effects[(3, "player", "guard_sword", "counter_hit")], 0)
        self.assertEqual(p.effects[(3, "player", "guard_sword", "counter_hit")], 0)
        self.assertGreater(p.effects[(3, "player", "guard_sword", "follow_guard")], 0)
        self.assertEqual(action_status(bc), "used")
        self.assertEqual(action_status(b.act[key("protect")]), "not_equipped")

    def test_actions_do_not_change_success_or_growth(self):
        # 동일 활동 재생이므로 성공·보상·투자가 같다: 액션 구성은 판정에 쓰이는 성장을 바꾸지 않는다
        self.assertEqual(dict(self.base.bal), dict(self.prot.bal))
        for gid in PACK["goals"]:
            self.assertEqual(self.base.goal_result(gid)["status"], self.prot.goal_result(gid)["status"], gid)

    def test_learning_does_not_raise_success_rate(self):
        s = GrowthSim(PACK, "novice_50", settings(timing="hold"), seed=1)
        before = {c: s.success_rate(c) for c in PACK["contents"]}
        ch = s.char["guard_sword"]
        ch["learned"].update(x for x, d in PACK["actions"].items() if d["actor"] == "guard_sword")
        s.equip_actions("guard_sword", ["guard_sword.taunt", "guard_sword.rally"], "guard_sword.protect")
        self.assertEqual(before, {c: s.success_rate(c) for c in PACK["contents"]})
        self.assertEqual(s.control, PACK["profiles"]["novice"]["timing"])

    def test_old_log_without_opportunities(self):
        old = [slot[:4] for slot in self.log]                 # 발동 기회 없는 기존 기록 형식
        s = replay_growth(PACK, old, settings(), "novice_50", finished=self.finished)
        self.assertEqual(s.mismatch, [])
        self.assertEqual(dict(s.act), {})                     # 액션 사용은 평가하지 않는다
        self.assertGreater(sum(s.slots_noopp.values()), 0)
        self.assertEqual(sum(s.slots_eval.values()), 0)
        # 해금·장착·장부는 그대로 평가된다
        self.assertEqual(dict(s.bal), dict(self.base.bal))
        self.assertEqual(s.char["guard_sword"]["learned"], self.base.char["guard_sword"]["learned"])
        self.assertEqual(s.char["guard_sword"]["loadout"], self.base.char["guard_sword"]["loadout"])
        agg = aggregate_campaign(PACK, [s.summary()])
        st = Counter()
        for r in agg["actions"].values():
            st.update({k: v for k, v in r["status"].items() if v})
        self.assertEqual(set(st), set())                      # 기록 자체가 없으므로 상태 행도 없다
        self.assertTrue(all(v["evaluated_mean"] == 0 for v in agg["slots"].values()))


class Cycles(unittest.TestCase):
    def make(self, **kw):
        p = copy.deepcopy(PACK)
        p["policies"]["defaults"]["auto_next_cycle"] = False
        return GrowthSim(p, "expert_50", settings(p, **kw), seed=3)

    def test_transitions_1_to_5_preserve_state_and_block_duplicate_rewards(self):
        s = self.make()
        self.assertIsInstance(s, CampaignSim)
        with self.assertRaises(PackError):
            s.start_next_cycle()                    # 완료 자격 전
        for n in range(1, 6):
            play_until_ready(s)
            self.assertEqual(s.cycle, n)
            # 같은 회차에서 회차 보상 콘텐츠를 다시 깨도 회차 보상은 다시 주지 않는다
            src = Counter(x[2] for x in s.ledger_in)
            s.attempt("s09_epilogue", success=True)
            src2 = Counter(x[2] for x in s.ledger_in)
            self.assertEqual(src["R/s09_epilogue/cycle"], src2["R/s09_epilogue/cycle"])
            self.assertEqual(src2["R/s09_epilogue/cycle"], 2 * n)      # 회차마다 2종(인장·Hanner) 1회
            self.assertEqual(src2["R/s09_epilogue/repeat"], src["R/s09_epilogue/repeat"] + 1)
            if n == 5:
                break
            before = state_of(s)
            # 전환 자체만 본다: 전환 직후 정책(다음 회차 액터 배치·투자)이 도는 정산은 잠시 멈춘다
            with mock.patch.object(s, "_settle", lambda: None):
                s.start_next_cycle()
            after = state_of(s)
            s._settle()
            self.assertEqual(before["chars"], after["chars"])        # 습득·투자·장비 유지
            self.assertTrue(before["chars"]["guard_sword"]["done"])    # 실제로 쌓인 상태를 비교한다
            self.assertEqual(before["bal"], after["bal"])            # 재고 유지(환전 옵션 끔)
            self.assertEqual(before["items"], after["items"])        # 설계도 등 계정 아이템 유지
            self.assertEqual(before["unlocked_actors"], after["unlocked_actors"])
            self.assertEqual(s.cycle, n + 1)
            self.assertFalse(s.cleared("s00_prologue"))              # 이번 회차 스토리는 초기화
            self.assertNotIn("s01_training", s.unlocked)
            self.assertNotIn("P11", s.ms[s.cycle])
        with self.assertRaises(PackError):
            s.start_next_cycle()                    # 최대 회차
        src = Counter(x[2] for x in s.ledger_in)
        # 계정 최초 보상은 5회차 동안 한 번만(지급 재화 종류 수만큼 장부 행)
        for rid, rd in PACK["reward_rules"].items():
            if rd["when"] == "first_success":
                self.assertLessEqual(src[rid], len(rd.get("grant", {})), rid)
        self.assertEqual(src["R/s02_camp/first"], 2)
        self.assertEqual(src["R/s08_final/cycle"], 3 * 5)
        claims = [k for k in s.claim_keys if k[0] == "C/cycle_supply"]
        self.assertEqual(len(claims), 5)            # 회차 보급 상자: 계정 + 회차 ID마다 1회
        self.assertEqual(sorted(s.cycle_starts), [1, 2, 3, 4, 5])

    def test_auto_run_reaches_five_and_fixed_replay_keeps_transitions(self):
        s = full_run("expert_50", seed=8)
        self.assertEqual(s.cycle, 5)
        marks = [x for x in s.log if x[0] == CYCLE_MARK]
        self.assertEqual([m[1] for m in marks], [2, 3, 4, 5])
        r = replay_growth(PACK, s.log, settings(), "expert_50")
        self.assertEqual(r.cycle, 5)
        self.assertEqual(r.mismatch, [])
        self.assertEqual({c: round(t, 6) for c, t in r.cycle_starts.items()},
                         {c: round(t, 6) for c, t in s.cycle_starts.items()})
        self.assertEqual(dict(r.act), dict(s.act))

    def test_inventory_cap_and_exchange_are_separate_options(self):
        s = full_run("expert_50", seed=8, options={"limits": False, "inventory_cap": True, "exchange": False})
        caps = PACK["campaign"]["inventory_caps"]
        for c, cap in caps.items():
            self.assertLessEqual(s.bal[c], cap)
        self.assertTrue(s.overflow)
        self.assertFalse(s.exchanged)
        e = full_run("expert_50", seed=8, options={"limits": False, "inventory_cap": False, "exchange": True})
        self.assertTrue(e.exchanged)
        self.assertFalse(e.overflow)
        # 환전은 회차 전환 시점에만, 보존량 이상만
        for (cyc, f, t), n in e.exchanged.items():
            self.assertGreaterEqual(cyc, 2)

    def test_cycle_goal_entrants(self):
        rs = [full_run("novice_25", seed=4, run_index=i).summary() for i in range(6)]
        agg = aggregate(PACK, rs)
        c5 = agg["goals"]["C5"]
        self.assertEqual(c5["entrants"], sum(1 for r in rs if r["goals"]["C5"]["entered"]))
        self.assertIn("cycle_not_entered", c5["status"])
        self.assertLess(c5["entrants"], len(rs))             # 25분 코호트는 관측 안에 5회차에 다 들어가지 못한다
        self.assertEqual(c5["achievement_rate"], c5["achieved"] / len(rs))
        cy = agg["campaign"]["cycles"]
        self.assertEqual(cy["1"]["entrants"], len(rs))
        self.assertLessEqual(cy["5"]["entrants"], cy["4"]["entrants"])
        self.assertIn("[회차]", format_campaign(PACK, agg["campaign"]))
        # 회차 목표 판정에 보스 클리어율을 쓰지 않는다: 목표 정의에 보스 콘텐츠가 없다
        for g in PACK["goals"].values():
            self.assertNotIn("b_region", str(g["target"]))


class ActorsAndCompanions(unittest.TestCase):
    def setUp(self):
        self.s = GrowthSim(PACK, "novice_50", settings(timing="hold"), seed=2)

    def test_exclusive_roles_and_no_state_copy(self):
        s = self.s
        with self.assertRaises(PackError):
            s.switch_character("lancer")                # 미해금
        with self.assertRaises(PackError):
            s.assign_companion("flash_sword")           # 미해금
        s._unlock_actor("flash_sword", "test")
        s._unlock_actor("lancer", "test")
        with self.assertRaises(PackError):
            s.assign_companion("flash_sword")           # 동료 조건(P03) 전
        s.ms[s.cycle]["P03"] = s.play
        s.assign_companion("flash_sword")
        with self.assertRaises(PackError):
            s.switch_character("flash_sword")           # 동료이면서 조작자 금지
        with self.assertRaises(PackError):
            s.assign_companion("guard_sword")           # 조작자를 동료로 금지
        with self.assertRaises(PackError):
            s.assign_companion("lancer")                # 동료 자리 1
        g = s.char["guard_sword"]
        g["learned"].add("guard_sword.counter")
        g_before = copy.deepcopy({k: g[k] for k in ("learned", "done", "equipped", "loadout")})
        f_before = copy.deepcopy({k: s.char["flash_sword"][k] for k in ("learned", "done", "equipped", "loadout")})
        s.unassign_companion("flash_sword")
        s.switch_character("flash_sword")
        self.assertEqual(s.active, "flash_sword")
        self.assertEqual(s.main, "guard_sword")         # 실험 평가 액터 유지
        self.assertEqual({k: s.char["flash_sword"][k] for k in g_before}, f_before)   # 복제 없음
        self.assertEqual({k: g[k] for k in g_before}, g_before)
        self.assertFalse(s._view("flash_sword").learned("guard_sword.counter"))
        s.assign_companion("guard_sword")               # 전환 후에는 이전 조작자를 동료로
        self.assertEqual(s.companions, ["guard_sword"])

    def test_equip_rules(self):
        s = self.s
        a = "guard_sword"
        s.char[a]["learned"].update(x for x, d in PACK["actions"].items() if d["actor"] == a)
        with self.assertRaises(PackError):
            s.equip_actions(a, ["guard_sword.bash", "guard_sword.taunt", "guard_sword.rally"])   # 2개까지
        with self.assertRaises(PackError):
            s.equip_actions(a, ["guard_sword.bash", "guard_sword.bash"])
        with self.assertRaises(PackError):
            s.equip_actions(a, ["guard_sword.bash"], ["guard_sword.counter", "guard_sword.protect"])
        with self.assertRaises(PackError):
            s.equip_actions(a, ["flash_sword.quick"])
        with self.assertRaises(PackError):
            s.equip_actions(a, ["guard_sword.bash"], "guard_sword.guard")    # 대표 액션은 변형이 아님
        s.char[a]["learned"].discard("guard_sword.rally")
        with self.assertRaises(PackError):
            s.equip_actions(a, ["guard_sword.rally"])                         # 미습득
        s.equip_actions(a, ["guard_sword.bash", "guard_sword.taunt"], "guard_sword.protect")
        self.assertTrue(s.is_equipped(a, "guard_sword.protect"))
        self.assertFalse(s.is_equipped(a, "guard_sword.counter"))
        self.assertTrue(s.is_equipped(a, "guard_sword.guard"))

    def test_echo_unlock_routes(self):
        s = full_run("expert_50", seed=8)
        un = {a: c for c, _t, a, _w in s.horizontal["actor_unlocks"]}
        self.assertIn("echo", un)
        self.assertTrue(s.items.get("echo_sigil") or s.items.get("return_sigil"))
        # 주 진행은 메아리검 해금·육성과 무관하게 5회차까지 간다
        self.assertEqual(s.cycle, 5)


class NotHardcoded(unittest.TestCase):
    def test_smaller_campaign_runs(self):
        p = copy.deepcopy(PACK)
        keep = {"guard_sword", "flash_sword", "heavy", "lancer", "marksman"}
        p["actors"] = {a: d for a, d in p["actors"].items() if a in keep}
        p["actions"] = {x: d for x, d in p["actions"].items() if d["actor"] in keep}
        p["builds"] = {b: d for b, d in p["builds"].items() if d["actor"] in keep}
        p["investments"] = {i: d for i, d in p["investments"].items() if d.get("actor", "guard_sword") in keep}
        p["policies"]["investment_priority"] = {k: [i for i in v if i in p["investments"]]
                                                for k, v in p["policies"]["investment_priority"].items()}
        del p["policies"]["actor_plans"]["companion_twin"]
        p["milestones"] = [m for m in p["milestones"] if m["id"] != "P10"]
        p["goals"] = {g: d for g, d in p["goals"].items() if d.get("cycle", 1) <= 3 and g != "C4"}
        p["campaign"]["max_cycles"] = 3
        p["policies"]["defaults"]["max_cycles"] = 3
        p["opportunity_types"]["parry"] = {"name": "추가 기회 종류", "side": "player"}
        validate_pack(p)
        rs = [GrowthSim(p, "expert_50", settings(p), seed=9, run_index=i).run().summary() for i in range(3)]
        self.assertTrue(all(r["campaign"]["cycle_reached"] == 3 for r in rs))
        agg = aggregate(p, rs)["campaign"]
        self.assertEqual(list(agg["cycles"]), ["1", "2", "3"])
        self.assertEqual(len(agg["milestones"]["1"]), 11)
        self.assertEqual(len(agg["actors"]), 5)


if __name__ == "__main__":
    unittest.main()


class CompareAndWeb(unittest.TestCase):
    def test_compare_report_sections(self):
        from growthsim.growth_compare import load_spec, run_compare
        from growthsim.growth_compare_report import format_compare
        spec = load_spec(ROOT / "packs" / "compare" / "vdf_campaign_options.json")
        out, _packs = run_compare(spec, runs=3, seeds=[1], cohorts=["expert_50"])
        txt = format_compare(out)
        for h in ("[회차 목표: 전체 시작자 기준 / 그 회차 실제 진입자 기준", "[회차 진입:", "[액션 사용:", "[재화 장부: 회차별"):
            self.assertIn(h, txt)
        f = out["results"]["fixed_activity"]
        k = "3|player|guard_sword|guard_sword.counter"
        self.assertGreater(f["base|expert_50"]["campaign"]["actions"][k]["mean"].get("used", 0), 0)
        self.assertEqual(f["protect|expert_50"]["campaign"]["actions"][k]["mean"].get("used", 0), 0)
        self.assertEqual(f["base|expert_50"]["goals"]["C5"]["status"], f["protect|expert_50"]["goals"]["C5"]["status"])

    def test_web_campaign_study_and_legacy_kept(self):
        # 기본 게임은 마지막 등대(tests/test_last_light.py). 캠페인은 기본 묶음에 그대로 남는다
        from growthsim.web.app import STUDIES
        self.assertEqual(next(iter(STUDIES)), "last_light")
        self.assertEqual(STUDIES["campaign"]["group"], "default")
        self.assertEqual(STUDIES["campaign"]["spec"], "packs/compare/vdf_campaign_options.json")
        for sid in ("mmo", "vdf", "t1", "t3"):
            self.assertIn("이전 결과 재현용", STUDIES[sid]["label"])
            self.assertTrue((ROOT / STUDIES[sid]["spec"]).exists())
