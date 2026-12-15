"""36차 검수 회귀 검사: 0분과 기록 없음 구분, 비용 부족률, 후보별 독립 검증, 새 성장 보고서의 대상·시각,
다회차 합류 캐릭터 가격, 플레이 성향 보존, 효과 실제 적용, 재화 관리표·지도 정합.

작은 합성 기록으로 경계 사례(0분·같은 시각·기록 없음)를 정확히 짚고, 실제 자동 플레이 기록으로 검수 수치를 다시 센다.
게임 데이터와 기대 수치를 코드에 맞춰 바꾸지 않는다.
"""
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path

from growthsim import review as rv
from growthsim import timeseries as ts
from growthsim.growth import GrowthSim
from growthsim.growth_compare import build_packs, load_spec

from tests.test_review import SPEC, Fixture, settings_of


def _pack(cand="C"):
    return Fixture.get()["packs"][cand]


def fake(inv, ledger=(), opening=None, end=200.0, main="guard_sword", **kw):
    """검토 기록 형식의 최소 합성 기록. inv: {성장: [선행 충족, 투자 가능, 투자]} (주 캐릭터)."""
    r = {"schema": rv.RECORD_SCHEMA, "seed": 0, "run": 0, "cohort": "novice_25", "style": "standard", "main": main,
         "end": end, "sessions": 1, "finished": False, "session_starts": [0.0], "opening": opening or {},
         "final": {}, "ledger": [list(x) for x in ledger], "inv": {main: inv}, "stats": [], "holds": {},
         "hold_detail": {}, "first_short": {}, "items": {}, "overflow": [], "ledger_ordered": True,
         "first_short_cyc": {}, "goal_times": {}, "trace_kind": "campaign", "group": None, "control_start": main,
         "cycles": {"1": 0.0}, "milestones": {}, "learned": {}, "loadouts": [], "mods": [], "unlocks": {main: 0.0},
         "companions": [], "post": {}, "controls": [[0.0, main]]}
    r.update(kw)
    if "trace" not in kw:                              # 판정 시점 상태: 시작 + 각 구매 시각에 끝낸 성장 목록
        pts, done = [[0.0, 0, {"active": main, "cycle": 1}]], []
        for t, iid in sorted((v[2], k) for k, v in inv.items() if v[2] is not None):
            done.append(iid)
            if pts[-1][0] == t:
                pts[-1][2]["d." + main] = list(done)
            else:
                pts.append([t, 0, {"d." + main: list(done)}])
        pts.append([end, 0, {}])
        r["trace"] = pts
    return r


SHORT = {"label": "흉갑 비용 부족", "events": {"e": {"event": "first_all_true", "all": [
    {"type": "invested", "investment": "statgear_1"}]}},
         "metrics": [{"key": "s", "kind": "shortage_rate", "event": "e", "clock": "play_minutes",
                      "deadline_inclusive": 75, "max": 0.1}]}


SHORT1 = {"label": "흉갑 비용 부족", "events": {"e": {"event": "first_invested", "investment": "statgear_1"}},
          "metrics": [{"key": "s", "kind": "shortage_rate", "event": "e", "clock": "play_minutes",
                       "deadline_inclusive": 75, "max": 0.1}]}


class ZeroIsNotMissing(unittest.TestCase):
    """§2 0분은 0분이다: 해금·구매 시각 0을 「기록 없음」으로 바꾸지 않는다."""

    def test_unlocked_at_zero_short(self):
        pk = _pack()
        r = fake({"statgear_1": [0.0, None, None]})
        m = rv.evaluate(SHORT1, [r], pk)["metrics"][0]
        self.assertEqual(m["rate_all"]["num"], 1)
        self.assertEqual((m["n"], m["lo"]), (1, 1.0))
        self.assertEqual(m["verdict"], "over")
        self.assertEqual(m["rate_unlocked"]["den"], 1)
        self.assertEqual(set(m["short_currencies"]), {"ore", "grip_leather", "hanner"})

    def test_bought_at_zero_is_achieved(self):
        pk = _pack()
        r = fake({"statgear_1": [0.0, 0.0, 0.0]})
        m = rv.evaluate(SHORT1, [r], pk)["metrics"][0]
        self.assertEqual((m["rate_all"]["num"], m["lo"]), (0, 0.0))

    def test_none_is_locked_not_short(self):
        pk = _pack()
        r = fake({})                                   # 엔진이 이 성장을 한 번도 열지 않음
        m = rv.evaluate(SHORT1, [r], pk)["metrics"][0]
        self.assertEqual(m["rate_all"]["num"], 0)
        self.assertEqual(m["locked"], 1)
        self.assertEqual(m["rate_unlocked"]["den"], 0)   # 해금자 0명: 해금자 기준 비율은 계산하지 않음
        self.assertIsNone(m["rate_unlocked"]["lo"])

    def test_bought_then_poor_is_not_short(self):
        """이미 산 사람은 이후 잔고가 모자라도 비용 부족이 아니다."""
        pk = _pack()
        r = fake({"statgear_1": [0.0, 10.0, 10.0]},
                 ledger=[[5.0, "in", "ore", 3, "x", 1], [5.0, "in", "grip_leather", 3, "x", 1],
                         [5.0, "in", "hanner", 6, "x", 1], [10.0, "out", "ore", 3, "statgear_1", 1],
                         [10.0, "out", "grip_leather", 3, "statgear_1", 1], [10.0, "out", "hanner", 6, "statgear_1", 1]])
        m = rv.evaluate(SHORT1, [r], pk)["metrics"][0]
        self.assertEqual(m["rate_all"]["num"], 0)        # 75분 잔고 0이어도 10분에 이미 구매

    def test_overflow_cycle1_counted(self):
        """회차 1 시작 시각 0을 「없음」으로 보던 탓에 1회차 상한 유실이 빠졌다."""
        pk = _pack()
        R = rv.Rec(fake({}, overflow=[[3.0, "hanner", 2]]), pk)
        self.assertEqual(R.totals("hanner", 10, cyc=1)["over"], 2)

    def test_by_helper(self):
        self.assertTrue(rv.by(0.0, 0.0))
        self.assertFalse(rv.by(None, 1e9))
        self.assertEqual(rv.t_or_inf(0.0), 0.0)


class ShortageRealData(unittest.TestCase):
    """§2 검수 사례: C 기본안 · 초보 25분 · 3101~3103 × 40 · 경비대 흉갑 75분 · 부족률 10% 이하."""

    def test_statgear_75(self):
        fx = Fixture.get()
        pk = fx["packs"]["C"]
        Rs = [rv.Rec(r, pk) for r in fx["recs"]["C"]]
        self.assertEqual(sum(1 for R in Rs if R.inv(R.main, "statgear_1")[0] == 0.0), 120)
        self.assertTrue(all(R.balance("ore", 75) < 3 for R in Rs))
        m = rv.evaluate(SHORT, Rs, pk)["metrics"][0]
        self.assertEqual((m["short"], m["n"]), (120, 120))
        self.assertEqual(m["lo"], 1.0)
        self.assertEqual(m["verdict"], "over")
        self.assertEqual(m["short_currencies"]["ore"], 120)
        self.assertEqual(m["rate_unlocked"], {"num": 120, "den": 120, "lo": 1.0, "hi": 1.0})


class CandidateOwnData(unittest.TestCase):
    """§3 후보마다 그 후보의 게임 데이터로 검사한다. 없는 성장 = 해당 없음(0%가 아님)."""

    def _crit(self, iid):
        return {"label": "새 성장", "events": {"new": {"event": "first_invested", "investment": iid},
                                               "craft": {"event": "first_invested", "investment": "t1_craft"}},
                "metrics": [{"key": "n", "kind": "rate_by_deadline", "event": "new", "deadline_inclusive": 150},
                            {"key": "c", "kind": "rate_by_deadline", "event": "craft", "deadline_inclusive": 150}]}

    def test_new_only_in_new(self):
        fx = Fixture.get()
        pk = fx["packs"]["C"]
        crit = self._crit("only_new")
        with self.assertRaises(rv.CriteriaError):
            rv.evaluate(crit, fx["recs"]["C"], pk)        # 기존 동작: 전체 실패
        res = rv.evaluate_candidate(crit, fx["recs"]["C"], pk)
        m = {x["key"]: x for x in res["metrics"]}
        self.assertEqual(m["n"]["verdict"], "not_applicable")
        self.assertIsNone(m["n"]["value"])                  # 0%가 아님
        self.assertIn("only_new", m["n"]["not_applicable"])
        self.assertEqual(m["c"]["verdict"] in ("in", "measure", "under", "over", "hold"), True)
        self.assertGreater(m["c"]["achieved"], 0)

    def test_present_is_evaluated_and_zero_is_zero(self):
        fx = Fixture.get()
        pk = copy.deepcopy(fx["packs"]["C"])
        pk["investments"]["only_new"] = copy.deepcopy(pk["investments"]["statgear_1"])
        res = rv.evaluate_candidate(self._crit("only_new"), fx["recs"]["C"], pk)
        m = {x["key"]: x for x in res["metrics"]}
        self.assertEqual(m["n"]["value"], 0.0)              # 데이터엔 있지만 아무도 안 산 경우는 0%
        self.assertNotEqual(m["n"]["verdict"], "not_applicable")

    def test_removed_growth(self):
        """성장을 뺀 후보: 그 성장을 보는 항목만 해당 없음, 나머지는 판정."""
        fx = Fixture.get()
        pk = copy.deepcopy(fx["packs"]["C"])
        del pk["investments"]["statgear_1"]
        crit = self._crit("statgear_1")
        res = rv.evaluate_candidate(crit, fx["recs"]["C"], pk)
        self.assertEqual([m["verdict"] == "not_applicable" for m in res["metrics"]], [True, False])

    def test_real_error_still_raises(self):
        fx = Fixture.get()
        crit = self._crit("only_new")
        crit["metrics"][1]["deadline_inclusive"] = -3
        with self.assertRaises(rv.CriteriaError) as cm:
            rv.evaluate_candidate(crit, fx["recs"]["C"], fx["packs"]["C"])
        self.assertTrue(any(e["path"].endswith("deadline_inclusive") for e in cm.exception.errors))


class JoinedCharacterPrice(unittest.TestCase):
    """§5 첫 캐릭터와 성장을 쓰는 캐릭터를 나눈다: 합류 → 회차 → 그 캐릭터의 선행 → 그 뒤 조작."""

    UNLOCK = {"actor": "marksman", "requires": ["t1_craft"], "cycle": 2}

    def _rec(self, **kw):
        base = dict(main="heavy", unlocks={"heavy": 0.0, "marksman": 400.0}, cycles={"1": 0.0, "2": 500.0},
                    controls=[[0.0, "heavy"], [520.0, "marksman"], [600.0, "heavy"]], end=800.0,
                    ledger=[[10.0, "in", "hanner", 30, "x", 1]])
        base.update(kw)
        r = fake({}, **base)
        r["inv"]["marksman"] = {"t1_craft": [520.0, 540.0, 550.0]}
        return r

    def test_700_unlocked(self):
        pk = _pack()
        p = rv.price_check([self._rec()], pk, 700, {"hanner": 1}, unlock=self.UNLOCK)
        self.assertEqual((p["funnel"]["unlocked"], p["affordable"]), (1, 1))

    def test_150_none(self):
        pk = _pack()
        p = rv.price_check([self._rec()], pk, 150, {"hanner": 1}, unlock=self.UNLOCK)
        self.assertEqual(p["funnel"]["unlocked"], 0)
        self.assertEqual(p["funnel"]["locked_by"], {"actor_not_joined": 1})
        self.assertEqual(p["verdict"], "no_target")

    def test_never_controlled_after_ready(self):
        pk = _pack()
        r = self._rec(controls=[[0.0, "heavy"], [520.0, "marksman"], [530.0, "heavy"]])   # 제작(550) 전에 떠남
        p = rv.price_check([r], pk, 700, {"hanner": 1}, unlock=self.UNLOCK)
        self.assertEqual(p["funnel"]["locked_by"], {"not_controlled": 1})

    def test_old_record_without_controls(self):
        pk = _pack()
        r = self._rec()
        r.pop("controls")
        p = rv.price_check([r], pk, 700, {"hanner": 1}, unlock=self.UNLOCK)
        self.assertEqual(p["funnel"]["locked_by"], {"character": 1})   # 근사: 첫 캐릭터만

    def test_real_c_3101_rio(self):
        """검수 사례: C · 3101 · 표본 0~9 · 리오 전용 · 2회차 · 제작 선행 · 골드 1 · 700분 → 10명 해금."""
        spec = load_spec(SPEC)
        p = build_packs(spec)["C"][1]
        s = settings_of(spec, p)
        recs = [rv.record(GrowthSim(p, "novice_25", s, seed=3101, run_index=i).run()) for i in range(10)]
        a = rv.price_check(recs, p, 700, {"hanner": 1}, unlock=self.UNLOCK)
        self.assertEqual((a["funnel"]["unlocked"], a["affordable"]), (10, 10))
        b = rv.price_check(recs, p, 150, {"hanner": 1}, unlock=self.UNLOCK)
        self.assertEqual(b["funnel"]["unlocked"], 0)
        self.assertEqual(b["verdict"], "no_target")


class EffectStages(unittest.TestCase):
    """§7 효과는 구매 전후 상태 변화로 센다: 이미 배운 기술은 「신규 습득」이 아니다."""

    def _pk(self):
        pk = copy.deepcopy(_pack())
        pk["investments"]["rin_bash"] = {"name": "방패 강타", "actor": "guard_sword", "scope": "character",
                                         "requires": [], "cost": {"hanner": 1}, "effects": [],
                                         "teaches": ["guard_sword.bash"], "design": {"kind": "learn"}}
        return pk

    def test_already_had(self):
        pk = self._pk()
        r = fake({"rin_bash": [0.0, 5.0, 5.0]}, learned={"guard_sword": {"guard_sword.bash": 0.0}})
        e = rv.effect_stages([r], pk, "rin_bash", 100)
        st = {x["key"]: x["n"] for x in e["stages"]}
        self.assertEqual((st["bought"], st["learned_new"], st["learned_dup"], st["already_had"]), (1, 0, 1, 1))
        self.assertEqual(e["applied"], 0)
        self.assertTrue(e["notes"])

    def test_new_learn(self):
        pk = self._pk()
        r = fake({"rin_bash": [0.0, 5.0, 5.0]}, learned={"guard_sword": {"guard_sword.bash": 5.0}})
        e = rv.effect_stages([r], pk, "rin_bash", 100)
        self.assertEqual(e["applied"], 1)

    def test_engine_skips_redundant_learn(self):
        """엔진: 가르치는 기술을 이미 모두 배운 캐릭터는 그 성장을 사지 않는다(골드를 쓰지 않음)."""
        spec = load_spec(SPEC)
        p = copy.deepcopy(build_packs(spec)["C"][1])
        p["investments"]["rin_bash"] = {"name": "방패 강타", "actor": "guard_sword", "scope": "character",
                                        "requires": [{"type": "invested", "investment": "t1_craft"}],
                                        "cost": {"hanner": 1}, "effects": [], "teaches": ["guard_sword.bash"]}
        for lst in p["policies"]["investment_priority"].values():
            lst.insert(lst.index("t1_craft") + 1 if "t1_craft" in lst else len(lst), "rin_bash")
        s = settings_of(spec, p)
        recs = [rv.record(GrowthSim(p, "novice_25", s, seed=3101, run_index=i).run()) for i in range(10)]
        # 린을 조작하며 선행(제작)을 갖춘 적이 있는 사람(= 사지 않는 게 의미 있는 사람)이 있어야 한다
        opened = [r for r in recs if rv.unlock_state(rv.Rec(r, p), {"actor": "guard_sword", "requires": ["t1_craft"]},
                                                     r["end"]) is None]
        self.assertTrue(opened)
        for r in recs:
            self.assertFalse([x for x in r["ledger"] if x[4] == "rin_bash"])
            self.assertIsNone(((r["inv"].get("guard_sword") or {}).get("rin_bash") or [None] * 3)[2])


class WalletMapSame(unittest.TestCase):
    """§8 지도 구간 값 = 같은 시각 재화 관리표(그 시각까지 플레이한 사람, 그 시각까지의 거래). 0분 시간당 환산 없음."""

    @classmethod
    def setUpClass(cls):
        spec = load_spec(SPEC)
        cls.p = build_packs(spec)["C"][1]
        s = settings_of(spec, cls.p)
        acc = ts.new_acc(1200)
        cls.recs = []
        for i in range(12):
            sim = GrowthSim(cls.p, "novice_25", s, seed=3101, run_index=i).run()
            ts.add_run(acc, sim)
            cls.recs.append(rv.record(sim))
        cls.fin = ts.finalize(acc)

    def test_bucket_end_equals_ledger(self):
        g = self.fin["abs"]["hanner"]
        for T in (75, 145, 150, 300):
            k = T // 5 - 1
            w = rv.wallet_detail(self.recs, self.p, "hanner", T, "play_minutes", None)
            self.assertEqual(g["nobs"][k], w["observed"], T)
            self.assertAlmostEqual(g["cum_in"][k], round(w["earned"], 4), places=4)
            self.assertAlmostEqual(g["cum_out"][k], round(w["spent"], 4), places=4)

    def test_between_buckets_excludes_future(self):
        w148 = rv.wallet_detail(self.recs, self.p, "hanner", 148, "play_minutes", None)
        w150 = rv.wallet_detail(self.recs, self.p, "hanner", 150, "play_minutes", None)
        R = [rv.Rec(r, self.p) for r in self.recs]
        direct = sum(R_.totals("hanner", 148)["in"] for R_ in R) / len(R)
        self.assertAlmostEqual(w148["earned"], direct)
        self.assertLessEqual(w148["earned"], w150["earned"])

    def test_zero_minutes_no_per_hour(self):
        w = rv.wallet_detail(self.recs, self.p, "hanner", 0.0, "cycle_minutes", 2)
        self.assertIsNone(w["earned_per_hour"])
        self.assertIsNone(w["spent_per_hour"])
        self.assertTrue(w["per_hour_note"])
        self.assertIsNotNone(w["spent"])

    def test_cycle_ledger_identity(self):
        """회차 장부: 기초 + 유입 + 환전 유입 − 소비 − 환전 유출 = 그 시각 잔고(1회차·2회차, 거래 없는 재화 포함)."""
        for R in (rv.Rec(r, self.p) for r in self.recs):
            for cyc in (1, 2):
                st = R.cycle_start(cyc)
                if st is None:
                    continue
                for dt in (0.0, 10.0, 120.0):
                    for cur in ("hanner", "alloy_chip", "frostcore"):
                        x = R.totals(cur, st + dt, cyc=cyc)
                        self.assertAlmostEqual(x["open"] + x["in"] + x["xin"] - x["out"] - x["xout"], x["bal"])


class ReportSameTargetAndTime(unittest.TestCase):
    """§4·§6 가격 탐색 → 새 성장 → 재실행 → 보고서가 같은 대상·같은 시각을 쓴다. 원래 후보(패치·성향)를 보존한다.
    검수 사례: A안 · 초보 25분 · 3101~3103 × 40 · 로안 60명 · 누적 150분 · 추가 훈련(골드 3 + 기술점 1, 무기 공격 +1)."""

    @classmethod
    def setUpClass(cls):
        from growthsim.web.app import App
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=2)
        cls.app.runner.start()
        spec = cls.app.review.review_spec("last_light")
        ex = cls.app.review.example_run({"study": "last_light", "preset": next(iter(spec["presets"]))})
        cls.ex = cls._wait(ex["id"])
        r = cls.app.apply_growth({"study": "last_light", "run": cls.ex["id"], "cand": "A", "growth": {
            "id": "extra_practice", "name": "추가 훈련", "requires": ["t1_craft"], "cost": {"hanner": 3, "ap": 1},
            "kind": "stat", "effects": [{"stat": "attack", "line": "weapon", "value": 1}]}})
        src = {"run": cls.ex["id"], "cand": "A"}
        ctx = {"source_run": cls.ex["id"], "source_cand": "A", "cohort": "novice_25", "character": "heavy",
               "style": "all", "T": 150, "clock": "play_minutes", "cycle": None}
        st = cls.app.create_run({
            "study": "last_light", "baseline": "BASE", "settings_from_run": cls.ex["id"],
            "candidates": [{"key": "BASE", "label": "A(새 성장 전)", "from_run": src},
                           {"key": "NEW", "label": "A + 추가 훈련", "draft": r["draft"]["id"], "from_run": src}],
            "cohorts": cls.ex["cohorts"], "modes": ["linked"], "runs": cls.ex["runs"], "seeds": cls.ex["seeds"],
            "experiment_type": "linked_unlock", "records": True, "title": "추가 훈련",
            "growth_check": {"investment": "extra_practice", "base": "BASE", "new": "NEW", "context": ctx,
                             "estimate": {"T": 150, "clock": "play_minutes"}}})
        cls.rerun = cls._wait(st["id"])

    @classmethod
    def _wait(cls, rid):
        t0 = time.time()
        while cls.app.store.status(rid)["status"] not in ("done", "error", "cancelled") and time.time() - t0 < 1200:
            time.sleep(1)
        return cls.app.store.status(rid)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        if self.rerun["status"] != "done":
            self.skipTest(f"실행 상태: {self.rerun['status']}")

    def _rep(self, **kw):
        b = {"run": self.rerun["id"]}
        b.update(kw)
        return self.app.review.growth_report(b)

    def test_roan_60(self):
        g = self._rep(cohort="novice_25", character="heavy", T=150, clock="play_minutes")
        o = g["own"]
        self.assertEqual((o["observed"], o["unlocked"], o["bought"]), (60, 56, 56))
        self.assertEqual(o["spent_total"], {"hanner": 168, "ap": 56})
        self.assertAlmostEqual(o["spent_per_player"]["hanner"], 2.8)
        self.assertAlmostEqual(o["spent_per_player"]["ap"], 56 / 60)
        adv = next(x for x in g["impact"] if x["investment"] == "node_excl_2")
        self.assertEqual((adv["hit_base"], adv["hit_new"], adv["n_base"]), (55, 22, 60))
        self.assertAlmostEqual(adv["rate_diff"], -0.55)
        self.assertEqual(g["context"]["character"], "heavy")
        self.assertEqual(g["context_mismatch"], [])
        self.assertEqual(o["effect"]["applied"], 56)       # 능력치 실제 증가 = 구매 시각의 능력치 기록

    def test_all_120(self):
        g = self._rep(cohort="novice_25", character="all", T=150, clock="play_minutes")
        o = g["own"]
        self.assertEqual((o["observed"], o["bought"]), (120, 112))
        adv = next(x for x in g["impact"] if x["investment"] == "node_excl_2")
        self.assertEqual((adv["hit_base"], adv["hit_new"]), (75, 32))
        self.assertAlmostEqual(adv["rate_diff"], (32 - 75) / 120)
        self.assertAlmostEqual(o["spent_per_player"]["hanner"], 2.8)
        self.assertGreater(o["whole_run"]["spent_per_player"]["hanner"], 2.8)   # 관측 끝까지는 따로(참고)
        self.assertIn("character", g["context_mismatch"])   # 가격 탐색(로안)과 다른 선택은 알린다

    def test_defaults_to_price_context(self):
        g = self._rep()                                      # 화면 값 없이: 가격 탐색 때 조건(로안·150분)
        self.assertEqual(g["own"]["observed"], 60)

    def test_base_keeps_candidate(self):
        recs0, _ = self.app.review.records(self.ex["id"])
        recs1, _ = self.app.review.records(self.rerun["id"])
        a = [r for k, v in recs0["linked"].items() if k.startswith("A|") for r in v]
        b = [r for k, v in recs1["linked"].items() if k.startswith("BASE|") for r in v]
        self.assertEqual(len(a), len(b))
        self.assertTrue(all(x["ledger"] == y["ledger"] and x["inv"] == y["inv"] for x, y in zip(a, b)))

    def test_export_rows_same_as_evaluate(self):
        """38차 등록부: 비교표 CSV(export_rows)는 화면과 같은 evaluate 결과를 그대로 옮긴다(독자 계산 없음)."""
        crit = {"label": "추가 훈련 150분(내보내기 대조)",
                "events": {"e": {"event": "first_invested", "investment": "extra_practice"}},
                "metrics": [{"key": "r", "kind": "rate_by_deadline", "event": "e", "deadline_inclusive": 150,
                             "min": 0.5}]}
        saved = self.app.review.save({"study": "last_light", "run": self.rerun["id"], "cand": "NEW", "doc": crit})
        b = {"study": "last_light", "run": self.rerun["id"], "cand": "NEW", "cohort": "novice_25",
             "criteria_id": saved["id"]}
        res = self.app.review.evaluate(dict(b))
        rows = self.app.review.export_rows(dict(b))
        want = [(k, m["label"], m.get("value"), m.get("achieved"), m.get("n"), m["verdict_label"])
                for k, r in res["by_candidate"].items() for m in r["metrics"]]
        got = [(x["candidate"], x["metric"], x["value"], x["achieved"], x["n"], x["verdict"]) for x in rows]
        self.assertTrue(want)
        self.assertEqual(got, want)

    def test_criterion_on_new_only_growth(self):
        """§3 재현: NEW에만 있는 성장의 첫 완료를 기준으로 → BASE는 해당 없음, NEW는 계산, 서버 오류 없음."""
        crit = {"label": "추가 훈련 150분", "events": {"e": {"event": "first_invested", "investment": "extra_practice"}},
                "metrics": [{"key": "r", "kind": "rate_by_deadline", "event": "e", "deadline_inclusive": 150,
                             "min": 0.5}]}
        saved = self.app.review.save({"study": "last_light", "run": self.rerun["id"], "cand": "NEW", "doc": crit})
        res = self.app.review.evaluate({"study": "last_light", "run": self.rerun["id"], "cand": "NEW",
                                        "criteria_id": saved["id"], "cohort": "novice_25"})
        self.assertEqual(res["by_candidate"]["BASE"]["metrics"][0]["verdict"], "not_applicable")
        self.assertEqual(res["by_candidate"]["NEW"]["metrics"][0]["achieved"], 112)
        self.assertEqual(res["candidate_errors"], {})
        res_b = self.app.review.evaluate({"study": "last_light", "run": self.rerun["id"], "cand": "BASE",
                                          "criteria_id": saved["id"], "cohort": "novice_25"})
        self.assertEqual(res_b["result"]["metrics"][0]["verdict"], "not_applicable")
        w = self.app.review.wallet({"study": "last_light", "run": self.rerun["id"], "cand": "BASE",
                                    "criteria_id": saved["id"], "cohort": "novice_25", "T": 150})
        self.assertTrue(w["criteria_na"])


class StyleKept(unittest.TestCase):
    """§6 원래 후보의 패치와 플레이 성향을 함께 넘긴다(실행 명세만 확인: 자동 플레이는 돌리지 않음)."""

    def test_from_run_keeps_style(self):
        from growthsim.web.app import App
        with tempfile.TemporaryDirectory() as d:
            app = App(Path(d), workers=1)                    # 실행기를 시작하지 않는다(대기열에만)
            a = app.create_run({"study": "last_light", "baseline": "C",
                                "candidates": [{"key": "C", "label": "C"},
                                               {"key": "AX", "label": "A 액션", "style": "action"}],
                                "cohorts": ["novice_25"], "modes": ["linked"], "runs": 10, "seeds": [1],
                                "experiment_type": "linked_unlock"})
            b = app.create_run({"study": "last_light", "baseline": "BASE", "settings_from_run": a["id"],
                                "candidates": [{"key": "BASE", "label": "B", "from_run": {"run": a["id"], "cand": "AX"}},
                                               {"key": "NEW", "label": "N", "patch": {},
                                                "from_run": {"run": a["id"], "cand": "AX"}}],
                                "cohorts": ["novice_25"], "modes": ["linked"], "runs": 10, "seeds": [1],
                                "experiment_type": "linked_unlock"})
            self.assertEqual(b["styles"], {"BASE": "action", "NEW": "action"})
            spec = json.loads((app.store.run_dir(b["id"]) / "spec.json").read_text(encoding="utf-8"))
            self.assertEqual(spec["candidates"]["BASE"]["settings"]["style"], "action")
            self.assertEqual(b["sources"]["BASE"]["settings_from"], {"run": a["id"], "cand": "AX"})
            self.assertEqual(spec["candidates"]["NEW"]["settings"]["style"], "action")


if __name__ == "__main__":
    unittest.main()
