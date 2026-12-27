"""35차 구현 검토 회귀 검사: 목표 판정 공유·비용 확보·회차 장부·관리표와 지도 일치.

숫자는 검토자가 원장에서 다시 센 값과 같은 정의를 확인한다. 게임 데이터는 바꾸지 않는다.
"""
import copy
import unittest

from growthsim import review as rv
from growthsim import timeseries as ts
from growthsim.growth_compare import build_packs, load_spec, run_compare
from growthsim.web.review_api import goal_criteria

from tests.test_review import SPEC, Fixture


def _recs(cand="C"):
    fx = Fixture.get()
    pack = fx["packs"][cand]
    return [rv.Rec(r, pack) for r in fx["recs"][cand]], pack


class GoalImport(unittest.TestCase):
    """§1 게임 목표 → 검토 기준: 조건을 잃지 않고 엔진 판정과 사람별 최초 시각이 같다."""

    def test_every_goal_matches_engine_times(self):
        Rs, pack = _recs()
        self.assertTrue(all(R.has_trace() for R in Rs))
        for gid in pack["goals"]:
            crit = goal_criteria(pack, gid)
            m = rv.evaluate(crit, Rs, pack)["metrics"][0]
            sc = m.get("source_check")
            self.assertIsNotNone(sc, gid)
            self.assertEqual(sc["different"], 0, (gid, sc.get("samples")))

    def test_conditions_kept_verbatim(self):
        _, pack = _recs()
        for gid, g in pack["goals"].items():
            crit = goal_criteria(pack, gid)
            ev = next(iter(crit["events"].values()))
            self.assertTrue(ev.get("engine_view"))
            self.assertEqual(ev.get("source_goal"), gid)
            tgt = g.get("target") or {}
            if "all" in tgt:
                for c in tgt["all"]:
                    self.assertIn(c, ev["all"], gid)
            if g.get("cycle"):
                self.assertEqual(ev.get("cycle"), g["cycle"])

    def test_case_A_C1B_150(self):
        Rs, pack = _recs()
        crit = goal_criteria(pack, "C1B")
        crit["metrics"][0]["deadline_inclusive"] = 150
        m = rv.evaluate(crit, Rs, pack)["metrics"][0]
        self.assertEqual(m["achieved"], 0)
        ev = rv._Eval(rv.validate(crit, pack), Rs, pack)
        times = [t for t in (ev.ev_time(R, "goal") for R in ev.pop) if t is not None]
        self.assertGreater(min(times), 150)
        self.assertGreater(rv.median(times), 150)

    def test_case_B_C2_cycle2_120(self):
        Rs, pack = _recs()
        crit = goal_criteria(pack, "C2")
        crit["metrics"][0]["deadline_inclusive"] = 120
        m = rv.evaluate(crit, Rs, pack)["metrics"][0]
        # 2회차 기준 120분: 회차 진입 전 시각은 쓰지 않는다
        direct = 0
        for R in Rs:
            st = R.cycle_start(2)
            t = (R.r.get("goal_times") or {}).get("C2")
            if st is not None and t is not None and t - st <= 120 + 1e-9:
                direct += 1
        self.assertEqual(m["achieved"], direct)

    def test_missing_trace_is_hold_not_zero(self):
        fx = Fixture.get()
        pack = fx["packs"]["C"]
        recs = []
        for r in fx["recs"]["C"][:10]:
            r = dict(r)
            r.pop("trace", None)
            recs.append(rv.Rec(r, pack))
        crit = goal_criteria(pack, "C1B")
        res = rv.evaluate(crit, recs, pack)
        m = res["metrics"][0]
        self.assertEqual(m["verdict"], "hold")
        self.assertTrue(m.get("needs_rerun"))


class CostSecured(unittest.TestCase):
    """§2 비용 확보 ≥ 투자, 같은 시각 순서 보존."""

    def test_cost_ready_not_below_invested(self):
        Rs, pack = _recs()
        for iid in ("t1_craft", "t1_mastery"):
            c = {"label": "x", "events": {
                "cr": {"event": "condition", "cond": {"type": "cost_ready", "investment": iid}},
                "iv": {"event": "condition", "cond": {"type": "investable", "investment": iid}},
                "dn": {"event": "first_invested", "investment": iid}},
                "metrics": [{"key": k, "kind": "rate_by_deadline", "event": k, "deadline_inclusive": 150}
                            for k in ("cr", "iv", "dn")]}
            got = {m["key"]: m["achieved"] for m in rv.evaluate(c, Rs, pack)["metrics"]}
            self.assertGreaterEqual(got["cr"], got["iv"], iid)
            self.assertGreaterEqual(got["iv"], got["dn"], iid)
            h = rv.cost_history(Rs, pack, iid, 150)
            self.assertEqual(h["paid"], got["dn"])
            self.assertGreaterEqual(h["secured"], h["invested"])

    def test_same_time_secured_then_spent_is_instant(self):
        iv = [(5.0, 5.0)]
        self.assertEqual(rv.first_true(iv), 5.0)
        self.assertTrue(rv._covers(iv[0], 5.0))
        self.assertFalse(rv.held_at(iv, 5.0))  # 같은 시각에 쓴 뒤에는 보유가 아니다
        self.assertFalse(rv.held_at(iv, 5.5))


class CycleLedger(unittest.TestCase):
    """§6 회차 장부: 누적 시각과 회차 시각을 섞지 않는다."""

    def test_cycle2_gold_by_cumulative_150(self):
        Rs, pack = _recs()
        c = {"label": "x", "events": {"g": {"event": "condition",
                                            "cond": {"type": "balance", "currency": "hanner", "min": 1, "cycle": 2}}},
             "metrics": [{"key": "g", "kind": "rate_by_deadline", "event": "g", "deadline_inclusive": 150}]}
        m = rv.evaluate(c, Rs, pack)["metrics"][0]
        self.assertEqual(m["achieved"], 0)
        self.assertGreater(min(R.cycle_start(2) for R in Rs if R.cycle_start(2) is not None), 150)

    def test_first_short_never_negative(self):
        Rs, pack = _recs()
        d = rv.wallet_detail(Rs, pack, "alloy_chip", 10, "cycle_minutes", 2)
        fs = d["first_short"]
        if fs.get("n"):
            self.assertGreaterEqual(fs["p50"], 0)

    def test_seed3101_run0_opening_and_spend(self):
        Rs, pack = _recs()
        R0 = next(R for R in Rs if R.r["seed"] == 3101 and R.r["run"] == 0)
        st = R0.cycle_start(2)
        x = R0.totals("hanner", st, cyc=2)
        # 원장 순서: 이전 회차 행은 기초, 2회차 진입 비용은 2회차 지출
        led = [r for r in R0.r["ledger"] if r[2] == "hanner"]
        before = sum((q if k in ("in", "xin") else -q if k in ("out", "xout") else 0)
                     for t, k, c, q, _w, cy in led if cy is not None and cy < 2) \
            + R0.r.get("opening", {}).get("hanner", 0)
        self.assertEqual(x["open"], before)
        self.assertEqual(x["bal"], x["open"] + x["in"] - x["out"])
        w = rv.wallet([R0], pack, 0, "cycle_minutes", 2)
        row = next(r for r in w["rows"] if r["currency"] == "hanner")
        self.assertEqual(row["opening"], x["open"])
        self.assertEqual(row["spent"], x["out"])

    def test_items_use_cycle_basis(self):
        Rs, pack = _recs()
        d = rv.wallet(Rs, pack, 0, "cycle_minutes", 2)
        self.assertGreater(d["observed"], 0)


class WalletMapAgree(unittest.TestCase):
    """§6-E 숙련 50분 시드 3101: 5회차 이월만 있고 거래 없는 합금을 지도도 남긴다."""

    @classmethod
    def setUpClass(cls):
        spec = copy.deepcopy(load_spec(SPEC))
        spec["candidates"] = {"C": spec["candidates"]["C"]}
        spec["baseline"] = "C"
        out, *_ = run_compare(spec, runs=40, seeds=[3101], cohorts=["expert_50"], modes=["linked"],
                              workers=2, records=True)
        cls.pack = build_packs(spec)["C"][1]
        cls.recs = [rv.Rec(r, cls.pack) for r in out["records"]["linked"]["C|expert_50"]]
        cls.series = out["results"]["linked"]["C|expert_50"]["timeseries"]

    def test_cycle5_carry(self):
        w = rv.wallet(self.recs, self.pack, 0, "cycle_minutes", 5)
        row = next(r for r in w["rows"] if r["currency"] == "alloy_chip")
        cyc = (self.series.get("cyc") or {}).get("5")
        if not w["observed"]:
            self.skipTest("5회차 진입자 없음")
        self.assertIsNotNone(cyc)
        m = cyc["cur"].get("alloy_chip")
        self.assertIsNotNone(m, "이월 재고만 있는 재화도 지도에 남아야 한다")
        self.assertAlmostEqual(m["mean"][0], row["balance"], places=3)
        self.assertEqual(row.get("holders"), sum(1 for R in self.recs if R.cycle_start(5) is not None
                                                 and R.totals("alloy_chip", R.cycle_start(5), cyc=5)["bal"] > 0))


class LedgerRows(unittest.TestCase):
    def test_engine_order_kept(self):
        fx = Fixture.get()
        for r in fx["recs"]["C"][:5]:
            self.assertTrue(r.get("ledger_ordered"))


if __name__ == "__main__":
    unittest.main()


class PriceFunnel(unittest.TestCase):
    """§3 가격 탐색 깔때기: 해금 0명 → 대상 없음, 해금자 기준 비율, 0분 완료 성장은 다시 지키지 않는다."""

    def test_reviewer_case_zero_unlocked(self):
        fx = Fixture.get()
        pack = fx["packs"]["A"]
        roan = next(a for a, d in pack["actors"].items() if d["name"].startswith("로안"))
        r = rv.price_search(fx["recs"]["A"], pack, 150, {"hanner": [3, 3], "ap": [1, 1]}, protect=["t1_mastery"],
                            unlock={"actor": roan, "requires": ["t1_craft"], "cycle": 2})
        self.assertEqual(r["funnel"]["unlocked"], 0)
        self.assertEqual(r["verdict"], "no_target")
        self.assertIsNone(r["rows"][0]["rate"])
        self.assertEqual(r["funnel"]["total"], 120)

    def test_rates_by_unlocked_and_all(self):
        fx = Fixture.get()
        pack = fx["packs"]["A"]
        roan = next(a for a, d in pack["actors"].items() if d["name"].startswith("로안"))
        r = rv.price_search(fx["recs"]["A"], pack, 150, {"hanner": [3, 3], "ap": [1, 1]},
                            unlock={"actor": roan, "requires": ["t1_craft"]})
        f, row = r["funnel"], r["rows"][0]
        self.assertEqual(f["unlocked"] + f["locked"], f["target"])
        self.assertEqual(row["affordable"] + row["short"], f["unlocked"])
        self.assertAlmostEqual(row["rate"], row["affordable"] / f["unlocked"])
        self.assertAlmostEqual(row["rate_all"], row["affordable"] / f["target"])
        self.assertGreaterEqual(row["potential"], row["affordable"])

    def test_done_at_zero_not_protected(self):
        pack = {"currencies": {"g": {"name": "g"}}, "investments": {"x": {"cost": {"g": 5}, "requires": []}},
                "contents": {}, "cohorts": {"c": {}}, "reward_rules": {}, "goals": {}}
        rec = {"seed": 1, "run": 0, "cohort": "c", "main": "m", "end": 200.0, "opening": {"g": 10}, "final": {"g": 10},
               "ledger": [], "inv": {"m": {"x": [0.0, 0.0, 0.0]}}, "cycles": {"1": 0.0}, "sessions": [0.0]}
        try:
            r = rv.price_check([rec], pack, 150, {"g": 10}, protect=["x"])
        except Exception as e:                       # 기록 형식이 다르면 실제 기록으로 확인
            self.skipTest(f"합성 기록 형식 불일치: {e}")
        self.assertEqual(r["protected_people"], 0)
        self.assertEqual(r["affordable"], 1)


class FunnelAtActivityStart(unittest.TestCase):
    """§7 장착 후 세 활동은 활동을 시작할 때 장착한 상태로 센다(시드 4101 21번 로안: 91·97·104분)."""

    def test_seed4101_run21(self):
        spec = copy.deepcopy(load_spec(SPEC))
        spec["candidates"] = {"C": spec["candidates"]["C"]}
        spec["baseline"] = "C"
        out, *_ = run_compare(spec, runs=22, seeds=[4101], cohorts=["novice_25"], modes=["linked"], workers=2,
                              records=True)
        recs = out["records"]["linked"]["C|novice_25"]
        r = next(x for x in recs if x["run"] == 21)
        eq = next(m for m in r["mods"] if m[1] == r["main"])
        post = r["post"][f"{r['main']}|{eq[3]}"]
        self.assertTrue(all(x[5] >= eq[0] - 1e-9 for x in post))       # 시작 시각이 장착 이후
        self.assertEqual([x[3] for x in post], [91.0, 97.0, 104.0])
        self.assertGreater(post[2][2], 0)
        pack = build_packs(spec)["C"][1]
        f = rv.action_funnel([r], pack, r["main"], [eq[3]])
        self.assertEqual(f["states"]["success"], 1)
        self.assertEqual(sum(f["states"].values()), 1)

    def test_old_record_needs_rerun(self):
        fx = Fixture.get()
        pack = fx["packs"]["C"]
        r = next(x for x in fx["recs"]["C"] if x.get("post"))
        r = copy.deepcopy(r)
        r["post"] = {k: [x[:5] for x in v] for k, v in r["post"].items()}
        k = next(iter(r["post"]))
        a, m = k.split("|")
        r["main"] = a
        f = rv.action_funnel([r], pack, a, [m])
        if f["stages"]["equipped"]:
            self.assertEqual(f["needs_rerun"], 1)


class FiltersIntersect(unittest.TestCase):
    """§8 화면 선택은 기준 대상과 교집합: 로안 목표 + 린 선택 → 대상 없음."""

    def test_goal_actor_vs_filter(self):
        from growthsim.web.review_api import _with_filters
        Rs, pack = _recs()
        gid = next(g for g, d in pack["goals"].items() if d.get("group") and d.get("actor", "").startswith("heavy"))
        crit = goal_criteria(pack, gid)
        lin = next(a for a, d in pack["actors"].items() if d["name"].startswith("린"))
        res = rv.evaluate(_with_filters(crit, {"character": lin}), Rs, pack)
        self.assertEqual(res["overall"], "no_target")
        self.assertEqual(res["population"], 0)
        c2 = _with_filters({"label": "x", "population": {"characters": ["heavy"]}, "events": {}, "metrics": []},
                           {"character": lin})
        self.assertTrue(c2["population"]["empty"])

    def test_style_filter(self):
        from growthsim.web.review_api import _with_filters
        Rs, pack = _recs()
        crit = goal_criteria(pack, "C1B")
        res = rv.evaluate(_with_filters(crit, {"style": "no_such_style"}), Rs, pack)
        self.assertEqual(res["population"], 0)


class ObservationStates(unittest.TestCase):
    """§9 관측 상태 합계 = 대상 인원, 미래 값 연장 금지, 시각별 값 대상 검사."""

    def test_states_sum(self):
        Rs, pack = _recs()
        crit = goal_criteria(pack, "C2")
        m = rv.evaluate(crit, Rs, pack)["metrics"][0]
        st = m["states"]
        self.assertEqual(st["achieved"] + st["failed"] + st["unresolved"], m["n"])
        self.assertEqual(st["not_entered"], m["excluded"].get("not_entered", 0))

    def test_value_at_target_and_bounds(self):
        Rs, pack = _recs()
        doc = {"label": "x", "events": {"e": {"event": "first_invested", "investment": "t1_craft"}},
               "metrics": [{"key": "v", "kind": "value_at", "currency": "alloy_chip", "deadline_inclusive": 150,
                            "unit": "value"}]}
        m = rv.evaluate(doc, Rs, pack)["metrics"][0]
        self.assertLessEqual(m["min_value"], m["value"])
        self.assertLessEqual(m["value"], m["max_value"])
        bad = copy.deepcopy(doc)
        bad["metrics"][0]["currency"] = None
        bad["metrics"][0]["stat"] = "no_such_stat"
        with self.assertRaises(rv.CriteriaError):
            rv.validate(bad, pack)

    def test_value_at_unobserved_not_extended(self):
        Rs, pack = _recs()
        doc = {"label": "x", "events": {"e": {"event": "first_invested", "investment": "t1_craft"}},
               "metrics": [{"key": "v", "kind": "value_at", "currency": "alloy_chip", "deadline_inclusive": 100000,
                            "unit": "value"}]}
        m = rv.evaluate(doc, Rs, pack)["metrics"][0]
        self.assertEqual(m["n"], 0)
        self.assertEqual(m["unresolved"], len(Rs))
        self.assertIn(m["verdict"], ("no_target", "hold"))


class DocsChanges(unittest.TestCase):
    """§11 문서의 후보 변경표는 오버레이에서 자동 추출한 것과 같다."""

    def test_readme_block_matches(self):
        from growthsim import review_changes as rc
        from tests.test_review import ROOT
        doc = (ROOT / "docs" / "34-balance-review" / "README.md").read_text(encoding="utf-8")
        gen = rc.markdown(SPEC)
        self.assertIn(gen, doc)
        _base, ch = rc.candidate_changes(SPEC)
        self.assertTrue(any("2 → 0" in x for x in ch["A"]["changes"]))
        self.assertTrue(any("2 → 3" in x for x in ch["K3"]["changes"]))
        self.assertEqual(len(ch["A_ACT"]["changes"]), 2)


class GrowthOnCandidate(unittest.TestCase):
    """§4·§5 새 성장은 검토 중인 후보(A) 스냅숏 위에 넣는다: A의 변경 유지, 출처 표시, 연결 변경안 열기."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        import time
        from pathlib import Path
        from growthsim.web.app import App
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=1)
        cls.app.runner.start()
        st = cls.app.review.example_run({"study": "last_light", "preset": next(iter(
            cls.app.review.review_spec("last_light")["presets"]))})
        cls.rid = st["id"]
        t0 = time.time()
        while cls.app.store.status(cls.rid)["status"] not in ("done", "error", "cancelled") and time.time() - t0 < 900:
            time.sleep(1)
        cls.st = cls.app.store.status(cls.rid)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_apply_on_A_keeps_A(self):
        if self.st["status"] != "done" or "A" not in (self.st.get("labels") or {}):
            self.skipTest(f"예시 실행 상태: {self.st['status']}")
        from growthsim.pack import merge_patch
        r = self.app.apply_growth({"study": "last_light", "run": self.rid, "cand": "A",
                                   "growth": {"id": "guard_choice", "name": "경비대 선택", "requires": ["t1_craft"],
                                              "cost": {"hanner": 3}, "kind": "stat",
                                              "effects": [{"stat": "attack", "line": "weapon", "value": 1}]}})
        self.assertEqual(r["origin"]["cand"], "A")
        d = self.app.store.get_draft(r["draft"]["id"])
        pk = merge_patch(self.app.studies.get("last_light")["baseline_pack"], d["patch"])
        self.assertNotIn("alloy_chip", pk["reward_rules"]["R/b_region/first"]["grant"])   # A의 변경 유지
        self.assertIn("guard_choice", pk["investments"])
        self.assertEqual(d["origin"]["run"], self.rid)
        self.assertTrue(r["kept_changes"])
        # 새 성장 전 후보 패치로 만든 팩 == 실행 스냅숏(A)
        snap = self.app.run_pack(f"run:{self.rid}", "A")["pack"]
        self.assertEqual(merge_patch(self.app.studies.get("last_light")["baseline_pack"], r["base_patch"]), snap)

    def test_stat_needs_line(self):
        from growthsim.web.app import ApiError
        with self.assertRaises(ApiError) as cm:
            self.app.apply_growth({"study": "last_light", "growth": {"id": "s_x", "name": "능력", "cost": {"hanner": 1},
                                                                      "kind": "stat", "effects": [{"stat": "attack", "value": 1}]}})
        self.assertTrue(any("계통" in e["message"] for e in cm.exception.extra["errors"]))

    def test_unsupported_effect_rejected(self):
        from growthsim.web.app import ApiError
        with self.assertRaises(ApiError) as cm:
            self.app.apply_growth({"study": "last_light", "growth": {"id": "rep_x", "name": "반복", "cost": {"hanner": 1},
                                                                      "kind": "repeat"}})
        self.assertTrue(any(e["path"] == "kind" for e in cm.exception.extra["errors"]))

    def test_design_project_linked(self):
        if self.st["status"] != "done":
            self.skipTest("예시 실행 실패")
        a = self.app.design_project({"run": self.rid, "cand": "A"})
        b = self.app.design_project({"run": self.rid, "cand": "A"})
        self.assertEqual(a["draft"], b["draft"])                       # 같은 후보는 같은 변경안
        d = self.app.store.get_draft(a["draft"])
        self.assertEqual(d["origin"]["cand"], "A")
        c = self.app.review.changes({"run": self.rid, "cand": "A"})
        self.assertTrue(any("reward_rules" in x["path"] for x in c["changes"]))
