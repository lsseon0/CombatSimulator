"""성장·재화 검토(growthsim/review.py · web/review_api.py) 인수 검사.

ACCEPTANCE 01~09와 검증 시나리오 A~C를 실제 엔진 기록 또는 작은 고정 기록으로 확인한다.
숫자는 엔진에 맞추지 않는다. 정책 수정 뒤 값이 바뀐 항목은 구조(분모·경계·원인 순서)를 검사한다.
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from growthsim import flow, review as rv
from growthsim.growth import GrowthSim
from growthsim.growth_compare import build_packs, load_spec, run_compare
from growthsim.pack import PackError, load_pack, variant_settings

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "packs" / "compare" / "last_light_review.json"
CRIT = json.loads((ROOT / "packs" / "review" / "last_light.json").read_text(encoding="utf-8"))["criteria"]


def crit(cid):
    return copy.deepcopy(next(c for c in CRIT if c["id"] == cid))


def settings_of(spec, pack):
    st = spec["settings"]
    return variant_settings(pack, st.get("plan"), st.get("priority"), st.get("timing"), st.get("claims"),
                            st.get("options"), st.get("style"), st.get("needs_rule"))


class Fixture:
    """C·A 후보, 초보 25분, 시드 3101~3103 × 40명의 검토 기록(한 번만 실행)."""
    _done = None

    @classmethod
    def get(cls):
        if cls._done is None:
            spec = load_spec(SPEC)
            spec = copy.deepcopy(spec)
            spec["candidates"] = {k: spec["candidates"][k] for k in ("C", "A")}
            out, *_ = run_compare(spec, runs=40, seeds=[3101, 3102, 3103], cohorts=["novice_25"], modes=["linked"],
                                  workers=2, records=True)
            packs = build_packs(spec)
            cls._done = {"spec": spec, "packs": {k: v[1] for k, v in packs.items()},
                         "recs": {k: out["records"]["linked"][f"{k}|novice_25"] for k in ("C", "A")}}
        return cls._done


class TimeBases(unittest.TestCase):
    """01: 누적 플레이 기한과 회차 진입 후 기한을 섞지 않는다. 기한 뒤 진입·미진입을 구분한다."""

    def test_01_cycle2_ap_by_300(self):
        spec = load_spec(SPEC)
        p = build_packs(spec)["C"][1]
        s = settings_of(spec, p)
        recs = [rv.record(GrowthSim(p, "novice_25", s, seed=3101, run_index=i).run()) for i in range(10)]
        starts = [r["cycles"].get("2") for r in recs]
        self.assertTrue(all(x is None or x > 300 for x in starts), starts)
        c = {"label": "t", "events": {"e": {"event": "first_all_true", "all": [
            {"type": "earned", "currency": "ap", "min": 1, "cycle": 2}]}},
             "metrics": [{"key": "abs", "kind": "rate_by_deadline", "event": "e", "clock": "play_minutes", "deadline_inclusive": 300},
                         {"key": "rel", "kind": "rate_by_deadline", "event": "e", "clock": "cycle_minutes", "cycle": 2,
                          "deadline_inclusive": 300}]}
        m = {x["key"]: x for x in rv.evaluate(c, recs, p)["metrics"]}
        self.assertEqual(m["abs"]["achieved"], 0)
        late = sum(1 for x in starts if x is not None)
        self.assertEqual(m["abs"]["causes"].get("entered_late", 0), late)
        self.assertEqual(m["abs"]["causes"].get("not_entered", 0) + m["abs"].get("excluded", {}).get("not_entered", 0)
                         + m["abs"]["causes"].get("unobserved", 0), 10 - late)
        self.assertEqual(m["rel"]["achieved"], late)           # 진입 후 300분: 진입한 사람은 모두 기술점을 얻음


class EmptyGoal(unittest.TestCase):
    """02: 조건과 필수 투자가 모두 빈 목표·기준은 거부한다. 능력치 단독 기준은 허용한다."""

    def test_02_pack_goal(self):
        p = json.loads((ROOT / "packs" / "last_light.json").read_text(encoding="utf-8"))
        g = next(iter(p["goals"]))
        patch = {"goals": {g: {"target": {"type": "conditions", "all": []}, "required_investments": []}}}
        with self.assertRaises(PackError) as cm:
            load_pack(ROOT / "packs" / "last_light.json", [], [], (), [patch])
        self.assertIn("항상 성공", str(cm.exception))

    def test_02_criteria(self):
        p = Fixture.get()["packs"]["C"]
        bad = {"label": "빈", "events": {"e": {"event": "first_all_true", "all": []}},
               "metrics": [{"key": "m", "kind": "rate_by_deadline", "event": "e", "deadline_inclusive": 150}]}
        with self.assertRaises(rv.CriteriaError):
            rv.validate(bad, p)
        ok = {"label": "공격 2", "events": {"e": {"event": "first_all_true", "all": [
            {"type": "stat", "stat": "attack", "lines": ["weapon"], "min": 2}]}},
              "metrics": [{"key": "m", "kind": "rate_by_deadline", "event": "e", "deadline_inclusive": 150}]}
        rv.validate(ok, p)


class AltShortage(unittest.TestCase):
    """03: 대안 비용은 합치지 않고, 부족률 분모는 그 목표의 배정 인원이다."""

    def test_03_stress(self):
        spec = copy.deepcopy(load_spec(SPEC))
        spec["candidates"] = {"S": {"label": "stress", "patch": {"investments": {
            "guard_sword.mod.a": {"cost": {"ap": 100}}, "guard_sword.mod.b": {"cost": {"ap": 100}},
            "heavy.mod.a": {"cost": {"alloy_chip": 30}}}}}}
        spec["baseline"] = "S"
        out, *_ = run_compare(spec, runs=10, seeds=[3101], cohorts=["novice_25"], modes=["linked"])
        cs = out["results"]["linked"]["S|novice_25"]["currency_stats"]
        x1, x3 = cs["ap"]["short_by_goal"]["X1"], cs["alloy_chip"]["short_by_goal"]["X3"]
        self.assertEqual((x1["count"], x1["population"], x1["rate"]), (5, 5, 1.0))
        self.assertEqual((x3["count"], x3["population"], x3["rate"]), (4, 5, 0.8))


class Ledger(unittest.TestCase):
    """04·05·09: 기한 시각 포함·이월 무거래·사람별 평균·상한과 교환."""

    def test_04_gold_150_inclusive(self):
        d = Fixture.get()
        p = d["packs"]["C"]
        recs = d["recs"]["C"][:40]                          # 시드 3101
        w = {r["currency"]: r for r in rv.wallet(recs, p, 150)["rows"]}
        self.assertAlmostEqual(w["hanner"]["earned"], 35.425, places=6)
        manual = sum(q for r in recs for t, k, c, q, _w, _c in r["ledger"] if c == "hanner" and k == "in" and t <= 150) / 40
        self.assertAlmostEqual(w["hanner"]["earned"], manual, places=9)
        after = sum(q for r in recs for t, k, c, q, _w, _c in r["ledger"] if c == "hanner" and k == "in" and t <= 151) / 40
        self.assertGreaterEqual(after, manual)

    def test_05_carry_without_trades_and_observed_mean(self):
        spec = load_spec(SPEC)
        p = build_packs(spec)["C"][1]
        s = settings_of(spec, p)
        recs = [rv.record(GrowthSim(p, "expert_50", s, seed=3101, run_index=i).run()) for i in range(40)]
        # 각자 종료 잔고 평균(최종 잔고의 단순 평균)
        end_mean = sum(r["final"].get("hanner", 0) for r in recs) / 40
        self.assertAlmostEqual(end_mean, sum(rv.Rec(r, p).balance("hanner", r["end"]) for r in recs) / 40, places=9)
        # 임의 시각 평균은 그 시각까지 관측된 사람만
        T = sorted(r["end"] for r in recs)[20]
        w = rv.wallet(recs, p, T)
        self.assertEqual(w["observed"], sum(1 for r in recs if r["end"] + rv.EPS >= T))
        # 5회차 무거래 이월: 거래가 없어도 잔고는 이월 수량 그대로
        carry = []
        for r in recs:
            R = rv.Rec(r, p)
            c5 = R.cycle_start(5)
            if c5 is None or any(x[2] == "alloy_chip" and x[5] == 5 for x in r["ledger"]):
                continue
            b = R.balance("alloy_chip", c5)
            self.assertEqual(R.balance("alloy_chip", r["end"]), b)
            if b > 0:
                carry.append(b)
        self.assertTrue(carry, "5회차에 합금을 이월하고 거래가 없는 사람이 있어야 함(시드 3101 #3)")
        w5 = rv.wallet(recs, p, 0, clock="cycle_minutes", cycle=5)
        row = next(r for r in w5["rows"] if r["currency"] == "alloy_chip")
        self.assertAlmostEqual(row["opening"], row["balance"], places=9)

    def test_09_cap_exchange(self):
        rec = {"opening": {"g": 5, "x": 0}, "final": {"g": 5, "x": 4},
               "ledger": [[1, "in", "g", 5, "", 1], [1, "over", "g", 3, "", 1], [2, "xout", "g", 2, "", 1],
                          [2, "xin", "x", 4, "", 1], [3, "out", "g", 3, "", 1]]}
        chk = rv.ledger_check(rec)
        self.assertTrue(chk["g"]["ok"] and chk["x"]["ok"])
        self.assertEqual((chk["g"]["in"], chk["g"]["over"], chk["g"]["end"]), (5, 3, 5))
        rec["final"]["g"] = 4
        self.assertFalse(rv.ledger_check(rec)["g"]["ok"])

    def test_all_or_nothing_cost_in_flow(self):
        d = flow.empty()
        d["horizon"] = 10
        d["regions"] = {"r1": "1지역"}
        d["items"] = [{"id": "a", "name": "A", "kind": "material", "origin": "r1", "start": 5},
                      {"id": "b", "name": "B", "kind": "material", "origin": "r1", "start": 1}]
        d["contents"] = [{"id": "k", "name": "제작", "type": "craft", "region": "r1", "schedule": {"mode": "every", "every": 10}}]
        d["links"] = [{"id": "s1", "content": "k", "item": "a", "dir": "spend", "qty": 3},
                      {"id": "s2", "content": "k", "item": "b", "dir": "spend", "qty": 2}]
        r = flow.preview(d)
        self.assertEqual((r["items"]["a"]["end"], r["items"]["b"]["end"]), (5, 1))   # 하나라도 모자라면 아무것도 안 뺌


class CriteriaIndependence(unittest.TestCase):
    """06·B: 기준을 만들고 바꾸고 지워도 기록(경로·거래·회차 진입)은 그대로. 기한 150→175는 재판정만."""

    def test_06_and_B(self):
        d = Fixture.get()
        p = d["packs"]["A"]
        recs = d["recs"]["A"]
        snap = json.dumps(recs, sort_keys=True)
        c150 = crit("ex_first_gear")
        c175 = copy.deepcopy(c150)
        for m in c175["metrics"]:
            if m.get("deadline_inclusive") == 150:
                m["deadline_inclusive"] = 175
        m150 = {m["key"]: m for m in rv.evaluate(c150, recs, p)["metrics"]}
        m175 = {m["key"]: m for m in rv.evaluate(c175, recs, p)["metrics"]}
        rv.evaluate(crit("ex_cycle2_marks"), recs, p)
        self.assertEqual(json.dumps(recs, sort_keys=True), snap)
        self.assertEqual(m150["mastery"]["achieved"], 104)       # 시안 기록: A 150분 숙련 104/120
        self.assertEqual(m175["mastery"]["achieved"], 115)       # 175분 115/120
        # 같은 시드·번호로 다시 실행하면 같은 기록(기준은 실행에 들어가지 않음)
        spec = load_spec(SPEC)
        s = settings_of(spec, p)
        again = rv.record(GrowthSim(p, "novice_25", s, seed=3101, run_index=5).run())
        self.assertEqual(again["ledger"], recs[5]["ledger"])
        self.assertEqual(again["cycles"], recs[5]["cycles"])


class Holds(unittest.TestCase):
    """07: 보류는 이번 구매가 쓰는 재화와, 같은 캐릭터(또는 공용)의 실제 상위 구매 비용만 이유가 된다."""

    def test_07_hold_reasons(self):
        d = Fixture.get()
        p = d["packs"]["C"]
        seen = 0
        for r in d["recs"]["C"]:
            for iid, det in (r.get("hold_detail") or {}).items():
                cost = p["investments"][iid].get("cost", {})
                actor = p["investments"][iid].get("actor")
                for cur, x in ((c, x) for reason in det.values() if isinstance(reason, dict)
                               for c, x in reason.items()):
                    if not isinstance(x, dict) or "for" not in x:
                        continue
                    seen += 1
                    self.assertIn(cur, cost, f"{iid}: 쓰지 않는 재화 {cur} 때문에 보류")
                    for h in x["for"]:
                        ha = p["investments"].get(h, {}).get("actor")
                        self.assertTrue(ha in (None, actor) or actor is None, f"{iid}: 다른 캐릭터 {h} 비용 때문에 보류")
        self.assertGreater(seen, 0, "보류 사유 기록이 있어야 함")


class Verdicts(unittest.TestCase):
    """08: 범위 판정·대상 없음·미확정은 실패가 아님·단계 관측."""

    def test_08_bounds(self):
        self.assertEqual(rv.verdict(0.79, 0.84, 0.8, 0.9, 100), "hold")
        self.assertEqual(rv.verdict(0.81, 0.84, 0.8, 0.9, 100), "in")
        self.assertEqual(rv.verdict(0.91, 0.95, 0.8, 0.9, 100), "over")
        self.assertEqual(rv.verdict(None, None, 0.8, 0.9, 0), "no_target")
        self.assertEqual(rv.median([1, 2, 3, 4]), 2.5)

    def test_08_no_target(self):
        d = Fixture.get()
        c = crit("ex_first_gear")
        c["population"]["characters"] = ["marksman"]           # 첫 캐릭터가 아닌 캐릭터 → 0명
        res = rv.evaluate(c, d["recs"]["C"], d["packs"]["C"])
        self.assertTrue(all(m["verdict"] == "no_target" for m in res["metrics"]))

    def test_08_funnel_post_equip(self):
        p = Fixture.get()["packs"]["C"]
        mod = "heavy.mod.a"
        base = {"opening": {}, "final": {}, "ledger": [], "end": 500, "main": "heavy", "cycles": {"1": 0.0},
                "inv": {"heavy": {mod: [10, 20, 30]}}, "mods": [[30, "heavy", "heavy.swing.mod", mod]]}
        posts = [[[0, 0, 0]], [[0, 0, 0]] * 3, [[1, 1, 0], [0, 0, 0], [1, 1, 0]], [[1, 1, 1]] * 3, [[0, 0, 0], [1, 1, 1], [0, 0, 0]]]
        recs = []
        for ob in posts:
            r = copy.deepcopy(base)
            r["post"] = {f"heavy|{mod}": ob}
            recs.append(r)
        f = rv.action_funnel(recs, p, "heavy", [mod])
        self.assertEqual(f["post"]["unobserved"], 1)
        self.assertEqual(f["observed3"], 4)
        self.assertEqual(f["with_opportunity"], 3)
        self.assertEqual(f["post"]["success"], 2)
        self.assertAlmostEqual(f["success_rate_opportunity"], 2 / 3)
        self.assertEqual(f["post"]["no_opportunity"], 1)
        r = copy.deepcopy(base)
        r["mods"] = []                                           # 배웠지만 장착 안 함 → 미장착(기회 없음과 다름)
        self.assertEqual(rv.action_funnel([r], p, "heavy", [mod])["post"]["not_equipped"], 1)


class ScenarioA(unittest.TestCase):
    """A: 잿빛 선별장 연마석, 10분마다 2개 지급 · 25분마다 3개 소비, 50분 조회. 같은 시각은 지급 뒤 소비."""

    def doc(self, qty):
        d = flow.empty()
        d["horizon"] = 50
        d["regions"] = {"r2": "잿빛 선별장"}
        d["items"] = [{"id": "hone", "name": "연마석", "kind": "material", "origin": "r2", "start": 0}]
        d["contents"] = [{"id": "sieve", "name": "선별", "type": "gather", "region": "r2", "schedule": {"mode": "every", "every": 10}},
                         {"id": "polish", "name": "연마", "type": "craft", "region": "r2", "schedule": {"mode": "every", "every": 25}}]
        d["links"] = [{"id": "g", "content": "sieve", "item": "hone", "dir": "grant", "qty": qty},
                      {"id": "s", "content": "polish", "item": "hone", "dir": "spend", "qty": 3}]
        return d

    def test_A(self):
        h = flow.preview(self.doc(2))["items"]["hone"]
        self.assertEqual((h["produced"], h["consumed"], h["end"]), (10, 6, 4))
        t50 = next(t for t in h["timeline"] if t["t"] == 50)
        self.assertEqual((t50["before"], t50["grant"], t50["spend"], t50["after"]), (5, 2, 3, 4))   # 지급 뒤 소비
        h1 = flow.preview(self.doc(1))["items"]["hone"]
        self.assertEqual((h1["produced"], h1["consumed"], h1["end"]), (5, 3, 2))
        t25 = next(t for t in h1["timeline"] if t["t"] == 25)
        self.assertEqual(t25["spend"], 0)                      # 25분에는 2개뿐이라 건너뜀


class ScenarioC(unittest.TestCase):
    """C: 골드 10·기술점 0인 사람과 골드 0·기술점 10인 사람에게 골드 3 + 기술점 1 → 0명. 대상 0명이면 대상 없음."""

    def rec(self, gold, ap):
        return {"opening": {"hanner": gold, "ap": ap}, "final": {"hanner": gold, "ap": ap}, "ledger": [], "end": 300,
                "main": "guard_sword", "cycles": {"1": 0.0}, "inv": {}}

    def test_C(self):
        p = Fixture.get()["packs"]["C"]
        res = rv.price_check([self.rec(10, 0), self.rec(0, 10)], p, 150, {"hanner": 3, "ap": 1})
        self.assertEqual((res["affordable"], res["eligible"]), (0, 2))
        both = rv.price_check([self.rec(10, 10)], p, 150, {"hanner": 3, "ap": 1})
        self.assertEqual(both["affordable"], 1)

    def test_price_on_real_records(self):
        d = Fixture.get()
        p = d["packs"]["C"]
        c = rv.validate(crit("ex_first_gear"), p)
        res = rv.price_search(d["recs"]["C"], p, 150, {"hanner": [3, 3], "ap": [1, 2], "alloy_chip": [0, 1]},
                              eligible_event="crafted", crit=c, protect=["t1_mastery"])
        rows = {tuple(sorted((k, v) for k, v in r["cost"].items() if v)): r["affordable"] for r in res["rows"]}
        self.assertEqual(res["eligible"], 114)
        self.assertEqual(rows[(("ap", 1), ("hanner", 3))], 55)  # 미숙련자에게만 숙련 비용을 남김
        self.assertEqual(rows[(("ap", 2), ("hanner", 3))], 34)
        self.assertLessEqual(rows[(("alloy_chip", 1), ("ap", 1), ("hanner", 3))], 2)


class AlloyTable(unittest.TestCase):
    """재화 관리표: 기본안 C 150분 합금 획득·소비·잔량·잔고 0·부족이 원장과 맞고 섞이지 않는다."""

    def test_alloy(self):
        d = Fixture.get()
        p = d["packs"]["C"]
        c = rv.validate(crit("ex_first_gear"), p)
        w = rv.wallet(d["recs"]["C"], p, 150, crit=c, event="mastered")
        a = next(r for r in w["rows"] if r["currency"] == "alloy_chip")
        n = w["observed"]
        self.assertEqual(n, 120)
        self.assertEqual(round(a["earned"] * n), 344)
        self.assertEqual(round(a["spent"] * n), 334)
        self.assertEqual(round(a["balance"] * n), 10)
        self.assertEqual(a["zero"], 115)
        self.assertEqual(a["short"], 4)
        self.assertTrue(all(v["ok"] for r in d["recs"]["C"] for v in rv.ledger_check(r).values()))


class ReviewApiStore(unittest.TestCase):
    """기준 저장(버전·사본·삭제)·검사·예시 보호·새 성장 적용(원본 불변)."""

    @classmethod
    def setUpClass(cls):
        from growthsim.web.app import App
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_store(self):
        api = self.app.review
        lst = api.list("last_light")
        self.assertIn("ex_first_gear", [c["id"] for c in lst])
        doc = crit("ex_first_gear")
        s1 = api.save({"study": "last_light", "doc": doc, "id": "ex_first_gear"})   # 예시를 고치면 사본
        self.assertNotEqual(s1["id"], "ex_first_gear")
        doc2 = copy.deepcopy(s1["doc"])
        doc2["metrics"][0]["deadline_inclusive"] = 175
        s2 = api.save({"study": "last_light", "doc": doc2, "id": s1["id"]})
        self.assertEqual(s2["revision"], 2)
        self.assertEqual(api.doc_of(s1["id"], 1)[0]["metrics"][0]["deadline_inclusive"], 150)
        cp = api.copy(s1["id"], "last_light")
        self.assertNotEqual(cp["id"], s1["id"])
        api.delete(cp["id"])
        self.assertNotIn(cp["id"], [c["id"] for c in api.list("last_light")])
        bad = api.check({"study": "last_light", "doc": {"label": "x", "events": {"e": {"event": "first_all_true", "all": []}},
                                                         "metrics": []}})
        self.assertFalse(bad["ok"])
        self.assertTrue(any(e["path"].startswith("events.e") for e in bad["errors"]))
        with self.assertRaises(Exception):
            api._path("../../etc")

    def test_apply_growth(self):
        from growthsim.web.app import ApiError
        base = json.dumps(self.app.studies.get("last_light")["baseline_pack"], sort_keys=True)
        r = self.app.apply_growth({"study": "last_light", "growth": {"id": "guard_choice", "name": "경비대 선택 기술",
                                                                      "requires": ["t1_craft"], "cost": {"hanner": 3, "ap": 1}}})
        d = self.app.store.get_draft(r["draft"]["id"])
        self.assertEqual(d["patch"]["investments"]["guard_choice"]["cost"], {"hanner": 3, "ap": 1})
        self.assertTrue(r["item"]["design"]["consume_only"])
        pk = self.app.studies.load_candidate("last_light", d["patch"])
        for lst in pk["policies"]["investment_priority"].values():
            self.assertEqual(lst[lst.index("t1_craft") + 1], "guard_choice")
        self.assertEqual(json.dumps(self.app.studies.get("last_light")["baseline_pack"], sort_keys=True), base)
        with self.assertRaises(ApiError) as cm:
            self.app.apply_growth({"study": "last_light", "growth": {"id": "g2", "name": "x", "cost": {"xp": 1}}})
        self.assertTrue(any("누적 기록" in e["message"] for e in cm.exception.extra["errors"]))


if __name__ == "__main__":
    unittest.main()
