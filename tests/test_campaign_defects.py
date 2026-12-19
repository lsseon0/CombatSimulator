"""캠페인 검토 결함 세 가지의 회귀 테스트(기준 커밋 ee6e67e의 재현 조건).

1. 회차 종료 보상이 같은 시각에 시작한 다음 회차 유입으로 잡히던 문제: 장부를 시각이 아니라 발생 회차로 나눈다.
2. 실용 빌드가 액션·변형을 해제해도 달성으로 남던 문제: 빌드 준비와 실제 장착을 나눈다.
3. 고정 활동 재생에서 후보에 없는 콘텐츠가 기회 재생성 KeyError를 내던 문제: 불일치 슬롯으로 남기고 넘어간다.
"""
import copy
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from growthsim.campaign import EXCHANGE_SRC, OPP_REF
from growthsim.campaign_report import aggregate_campaign, format_campaign
from growthsim.growth import GrowthSim, replay_growth
from growthsim.growth_batch import aggregate
from growthsim.pack import PackError, load_pack, validate_pack, variant_settings

ROOT = Path(__file__).resolve().parent.parent
CAMP = ROOT / "packs" / "vdf_campaign.json"
PACK = load_pack(CAMP)
RAW = json.loads(CAMP.read_text(encoding="utf-8"))


def settings(pack=PACK, **kw):
    s = variant_settings(pack)
    s.update(kw)
    return s


def full_run(cohort="expert_50", seed=8, run_index=0, pack=PACK, **kw):
    return GrowthSim(pack, cohort, settings(pack, **kw), seed=seed, run_index=run_index).run()


def without_content(c, fix_milestones=True):
    """후보 패치: 콘텐츠 하나와 그 보상 규칙·성공률을 뺀다(해금·콘텐츠가 달라지는 연결 실험용).
    fix_milestones: 그 콘텐츠를 대체 경로로 쓰는 이정표 조건에서 그 경로를 함께 뺀다."""
    patch = {"contents": {c: None},
             "reward_rules": {k: None for k, v in RAW["reward_rules"].items() if v["content"] == c},
             "profiles": {p: {"success": {c: None}} for p in RAW["profiles"]}}
    if fix_milestones:
        ms = copy.deepcopy(RAW["milestones"])
        for m in ms:
            when = []
            for cd in m.get("when", []):
                if cd.get("type") == "any":
                    rest = [x for x in cd["of"] if x.get("content") != c]
                    cd = rest[0] if len(rest) == 1 else {**cd, "of": rest}
                when.append(cd)
            m["when"] = when
        patch["milestones"] = ms
    return patch


class CycleLedger(unittest.TestCase):
    """결함 1: 회차 종료 보상은 그 회차 유입, 보유 재고는 다음 회차 기초, 환전은 신규 생산과 따로."""

    @classmethod
    def setUpClass(cls):
        cls.s = full_run()
        cls.led = cls.s.summary()["campaign"]["currency_by_cycle"]

    def test_epilogue_reward_counts_in_the_cycle_it_was_earned(self):
        s = self.s
        t2 = s.cycle_starts[2]
        # 1회차 마지막 전투 완료와 2회차 시작이 같은 시각
        same_time = [(row, cy) for row, cy in zip(s.ledger_in, s.ledger_cyc_in)
                     if row[2].startswith("R/s09_epilogue") and abs(row[0] - t2) < 1e-9]
        self.assertTrue(same_time, "재현 조건: 회차 종료 보상과 다음 회차 시작이 같은 시각")
        self.assertTrue(all(cy == 1 for _row, cy in same_time))
        grant = Counter()
        for row, _cy in same_time:
            grant[row[3]] += row[4]
        for cur, n in grant.items():
            in1 = sum(r[4] for r, cy in zip(s.ledger_in, s.ledger_cyc_in) if cy == 1 and r[3] == cur
                      and r[2] != EXCHANGE_SRC)
            self.assertEqual(self.led["1"]["inflow"].get(cur, 0), in1)
        # 2회차 유입에는 1회차 종료 보상이 없다
        in2_epi = [r for r, cy in zip(s.ledger_in, s.ledger_cyc_in) if cy == 2 and r[2].startswith("R/s09_epilogue")
                   and abs(r[0] - t2) < 1e-9]
        self.assertEqual(in2_epi, [])

    def test_opening_inflow_spend_end_balance_every_cycle(self):
        cycles = sorted(self.led, key=int)
        self.assertEqual(cycles, ["1", "2", "3", "4", "5"])
        for k in cycles:
            row = self.led[k]
            self.assertTrue(row["balanced"], k)
            for cur in set(row["opening"]) | set(row["end"]) | set(row["inflow"]) | set(row["spend"]):
                self.assertEqual(row["opening"].get(cur, 0) + row["inflow"].get(cur, 0) - row["spend"].get(cur, 0)
                                 + row["exchange_in"].get(cur, 0) - row["exchange_out"].get(cur, 0),
                                 row["end"].get(cur, 0), (k, cur))
        for a, b in zip(cycles, cycles[1:]):
            self.assertEqual(self.led[b]["opening"], self.led[a]["end"], f"{b}회차 기초 = {a}회차 말")

    def test_exchange_is_recorded_apart_from_new_inflow(self):
        s = full_run(options={"exchange": True})
        led = s.summary()["campaign"]["currency_by_cycle"]
        out = sum(sum(r["exchange_out"].values()) for r in led.values())
        self.assertGreater(out, 0)
        for k, r in led.items():
            self.assertTrue(r["balanced"], k)
            ex_rows = [row for row, cy in zip(s.ledger_in, s.ledger_cyc_in) if cy == int(k) and row[2] == EXCHANGE_SRC]
            for cur, n in r["exchange_in"].items():
                self.assertEqual(n, sum(row[4] for row in ex_rows if row[3] == cur))
                # 환전 유입은 신규 생산(inflow)에 더하지 않는다
                prod = sum(row[4] for row, cy in zip(s.ledger_in, s.ledger_cyc_in)
                           if cy == int(k) and row[3] == cur and row[2] != EXCHANGE_SRC)
                self.assertEqual(r["inflow"].get(cur, 0), prod)

    def test_inventory_cap_still_balances_and_aggregate_reports_opening(self):
        s = full_run(options={"inventory_cap": True})
        self.assertTrue(all(r["balanced"] for r in s.summary()["campaign"]["currency_by_cycle"].values()))
        agg = aggregate_campaign(PACK, [self.s.summary(), s.summary()])
        row = agg["currency_by_cycle"]["2"]
        self.assertEqual(row["balanced_rate"], 1.0)
        self.assertIn("opening", row["currencies"]["hanner"])
        self.assertIn("기초 +유입 -지출", format_campaign(PACK, agg))


class PracticalBuild(unittest.TestCase):
    """결함 2: 빌드 준비(투자·습득)와 실용 빌드(장비·필수 액션·허용 변형 실제 장착)를 나눈다."""

    def setUp(self):
        self.s = full_run()
        self.g = PACK["goals"]["C2"]
        self.b = self.g["target"]["build"]
        self.a = PACK["builds"][self.b]["actor"]
        self.assertTrue(self.s._goal_met(self.g, self.a), "재현 조건: C2 충족 상태")

    def test_unequip_after_meeting_is_not_met_and_tracked_apart(self):
        s = self.s
        first = s.goal_result("C2")["times"]["achieved"]
        s.equip_actions(self.a, [], None)
        self.assertTrue(s.build_ready(self.b))
        self.assertFalse(s.build_equipped(self.b))
        self.assertFalse(s._goal_met(self.g, self.a))
        s._check_goals()
        r = s.goal_result("C2")
        self.assertEqual(r["times"]["achieved"], first, "최초 달성 시각은 그대로")
        self.assertTrue(r["unequipped_after"])
        self.assertIsNotNone(r["times"]["lost"])

    def test_wrong_variant_empty_slot_and_other_actor_gear(self):
        s = self.s
        eq = PACK["builds"][self.b]["equip"]
        other_var = next(x for x, xd in PACK["actions"].items()
                         if xd["actor"] == self.a and xd["kind"] == "variant" and x not in eq["variants"])
        s.char[self.a]["learned"].add(other_var)
        s.equip_actions(self.a, eq["actives"], other_var)
        self.assertFalse(s._goal_met(self.g, self.a), "허용되지 않은 변형")
        s.equip_actions(self.a, eq["actives"][:1], eq["variants"][0])
        self.assertFalse(s._goal_met(self.g, self.a), "빈 액티브 슬롯")
        s.equip_actions(self.a, eq["actives"], eq["variants"][0])
        self.assertTrue(s._goal_met(self.g, self.a))
        # 무기를 다른 액터에게: 그 액터의 장비는 이 빌드 판정에 쓰지 않는다
        w = s.char[self.a]["equipped"].pop("weapon")
        other = next(x for x in s.char if x != self.a)
        s.char[other]["equipped"]["weapon"] = w
        self.assertFalse(s._goal_met(self.g, self.a), "다른 액터 장비")
        self.assertIn("weapon", " ".join(s.equip_unmet(self.b)))

    def test_requirements_come_from_build_data(self):
        p = copy.deepcopy(PACK)
        p["builds"][self.b]["equip"]["gear"]["weapon"]["min_tier"] = 3   # 팩에 T3 무기 없음: 장착 요건 미충족
        validate_pack(p)
        s = full_run(pack=p)
        r = s.goal_result("C2")
        self.assertFalse(r["achieved"])
        self.assertTrue(r["build_ready"])
        self.assertFalse(r["practical"])
        self.assertTrue(any("weapon" in e for e in r["equip_unmet"]))
        # 장착 요건이 없는 빌드(이전 팩 형식)는 빌드 준비가 곧 실용 빌드
        p2 = copy.deepcopy(PACK)
        del p2["builds"][self.b]["equip"]
        validate_pack(p2)
        self.assertTrue(full_run(pack=p2).goal_result("C2")["achieved"])

    def test_equip_validation(self):
        p = copy.deepcopy(PACK)
        other = next(x for x, xd in PACK["actions"].items() if xd["actor"] != self.a and xd["kind"] == "active")
        p["builds"][self.b]["equip"]["actives"] = [other]
        p["builds"][self.b]["equip"]["gear"]["no_such_slot"] = {"min_tier": 1}
        with self.assertRaises(PackError) as cm:
            validate_pack(p)
        self.assertIn("equip.actives[0]", str(cm.exception))
        self.assertIn("no_such_slot", str(cm.exception))

    def test_used_metric_separate_and_none_without_opportunities(self):
        r = self.s.goal_result("C2")
        self.assertTrue(r["achieved"])
        self.assertIsNotNone(r["used"])
        self.assertEqual(set(r["used"]["by_action"]),
                         set(PACK["builds"][self.b]["equip"]["actives"]) | set(PACK["builds"][self.b]["equip"]["variants"]))
        log = [e if e[0] == "@cycle" else (*e[:4], None) for e in self.s.log]
        old = replay_growth(PACK, log, settings(), "expert_50")
        self.assertIsNone(old.goal_result("C2")["used"], "기회 기록이 없으면 사용 여부를 판정하지 않는다")

    def test_aggregate_separates_ready_and_practical(self):
        rs = [full_run(seed=8, run_index=i).summary() for i in range(4)]
        g = aggregate(PACK, rs)["goals"]["C2"]
        for k in ("build_ready", "build_ready_rate_entrants", "practical", "ready_not_equipped", "unequipped_after",
                  "used_rate"):
            self.assertIn(k, g)
        self.assertGreaterEqual(g["build_ready"], g["practical"])


class FixedReplayMissingContent(unittest.TestCase):
    """결함 3: 후보에 없는 콘텐츠·잠긴 슬롯은 시각과 불일치 사유만 남기고 다음 슬롯으로."""

    def test_replay_with_opportunity_refs_skips_missing_content(self):
        base = full_run(cohort="novice_50", seed=5)
        refs = [e for e in base.log if e[0] != "@cycle" and isinstance(e[4], tuple) and e[4] and e[4][0] == OPP_REF]
        self.assertTrue(refs, "재현 조건: 기회 참조로 저장된 로그")
        cand = load_pack(CAMP, [], [], [], [without_content("o_long")])
        self.assertTrue(any(e[0] == "o_long" for e in base.log))
        r = replay_growth(cand, base.log, settings(cand), "novice_50")
        reasons = Counter(m[-1].split(":")[0] for m in r.mismatch)
        self.assertGreater(reasons["콘텐츠 없음"], 0)
        self.assertEqual(sum(reasons.values()), sum(r.mismatch_by_cycle.values()))
        played = sum(1 for e in base.log if e[0] != "@cycle")
        # 빠진 슬롯은 보상·성공·액션 기록 없이 넘어가고 재생은 끝까지 간다
        self.assertEqual(r.attempt_no, played)
        self.assertNotIn("o_long", {k.split("|")[0] for k in r.summary()["campaign"]["mismatch_by_cycle"]})
        self.assertFalse(any(row[2].startswith("R/o_long") for row in r.ledger_in))
        summ = r.summary()
        self.assertEqual(summ["mismatch"]["콘텐츠 없음"], reasons["콘텐츠 없음"])

    def test_candidate_referencing_removed_content_is_rejected(self):
        # 이정표가 빠진 콘텐츠를 가리키면 실행 중 KeyError가 아니라 검증에서 경로와 함께 거절
        with self.assertRaises(PackError) as cm:
            load_pack(CAMP, [], [], [], [without_content("o_long", fix_milestones=False)])
        self.assertIn("milestones[", str(cm.exception))
        self.assertIn("o_long", str(cm.exception))

    def test_linked_unlock_compare_reports_mismatch(self):
        from growthsim.growth_compare import load_spec, run_compare
        from growthsim.growth_compare_report import format_compare
        spec = {"id": "drop_o_long", "label": "장기 도전 제거(연결 실험)", "experiment_type": "linked_unlock",
                "base": {"pack": str(CAMP), "overlays": [], "sets": []}, "baseline": "base",
                "candidates": {"base": {"label": "기본"},
                               "no_long": {"label": "장기 도전 없음", "patch": without_content("o_long")}},
                "settings": {"plan": "A", "priority": "balanced", "timing": "immediate", "claims": True},
                "cohorts": ["novice_50"], "runs": 2, "seeds": [3], "modes": ["fixed_activity", "linked"]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "spec.json"
            path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            sp = load_spec(path)
            out, _packs = run_compare(sp)
            m = out["results"]["fixed_activity"]["no_long|novice_50"]["mismatch"]
            self.assertGreater(m["slots"], 0)
            self.assertIn("콘텐츠 없음", m["reasons"])
            self.assertGreater(out["results"]["fixed_activity"]["no_long|novice_50"]["campaign"]["mismatch_runs_rate"], 0)
            self.assertEqual(out["results"]["linked"]["no_long|novice_50"]["mismatch"]["slots"], 0)
            self.assertIn("콘텐츠 없음", format_compare(out))
            # 외생 공급 실험에서는 콘텐츠를 바꾸는 후보를 거절한다(기존 규칙 유지)
            spec["experiment_type"] = "exogenous_supply"
            path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PackError):
                run_compare(load_spec(path))


if __name__ == "__main__":
    unittest.main()
