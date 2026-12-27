"""40차 E: 목표 묶음 → 필요한 투자 → 품목별 부족량 → 공급처 배분을 실제 엑셀·웹 경로에서 계산한다.

기대값은 지시서 40차 §4 E 인수(73분 고정 검산 철광석 2/2·기술점 0/2, 예비량 5 → 부족 7, 고정 1 + 2대1 → 4·2)와
원본 칸(성장비용 t1_craft 철광석 7, 지급표 z39_rescue 회당 2·첫 기술점 2, f_ore 회당 4)에서 왔다."""
import base64
import copy
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import roadmap as RM  # noqa: E402
from growthsim import roadmap_plan as RPL  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402
from xledit import Book  # noqa: E402

WB = ROOT / "packs" / "workbook"
SRC = WB / "last_light_expansion_39.xlsx"


def compiled(edit=None):
    b = Book(SRC.read_bytes())
    if edit:
        edit(b)
    return W.compile_source(b.save())


def at73(r):
    sim = RM.replay(r["pack"])
    bal = {k: v for k, v in sim.bal.items() if v}
    return sim, bal, [i for i in r["pack"]["investments"] if sim.invested(i)], list(sim.items)


def best(p):
    return min(p["paths"], key=lambda x: sum(x["shortage"].values()))


class Acceptance73(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = compiled()
        cls.sim, cls.bal, cls.done, cls.held = at73(cls.r)

    def plan(self, bundle, r=None, **kw):
        r = r or self.r
        sim, bal, done, held = at73(r) if r is not self.r else (self.sim, self.bal, self.done, self.held)
        return RPL.plan(r["pack"], r["roadmap"], bundle, "L23", bal, done, held, pc=r["policy_check"], **kw)

    def test_required_only_vs_with_counter(self):
        self.assertEqual(self.sim.play, 73)
        req = best(self.plan("G80"))["shortage"]
        both = best(self.plan("G80+G80X"))["shortage"]
        self.assertEqual((req.get("ore", 0), both.get("ore", 0)), (2, 2))
        self.assertEqual((req.get("ap", 0), both.get("ap", 0)), (0, 2))

    def test_g80x_found_from_conditions_without_required_column(self):
        g = self.r["pack"]["goals"]["G80X"]
        self.assertEqual(g["required_investments"], [])
        info = RPL.goal_targets(self.r["pack"], "G80X")
        self.assertEqual(info["source"], "conditions")
        self.assertIn("guard_sword.mod.a", info["alts"][0])
        path = best(self.plan("G80+G80X"))["path"]
        self.assertIn("guard_sword.mod.a", path)
        self.assertNotIn("guard_sword.mod.base", path, "이미 낸 선행 비용을 다시 세지 않는다")

    def test_reserve_h5_only(self):
        r = compiled(lambda b: b.update("alloc", {"bundle": "G80+G80X", "item": "ore", "supplier": "z39_rescue"}, reserve=5))
        a, b0 = best(self.plan("G80+G80X", r)), best(self.plan("G80+G80X"))
        self.assertEqual(a["need"]["ore"], 7 + 5)
        self.assertEqual(a["have"]["ore"], 5)
        self.assertEqual(a["shortage"]["ore"], 7)
        for it in ("hanner", "ap", "alloy_chip"):                 # 화폐·다른 재료 불변
            self.assertEqual(a["shortage"].get(it), b0["shortage"].get(it), it)
        self.assertEqual(a["blockers"], b0["blockers"], "설계도(보유품) 자격 불변")

    def test_fixed_then_two_to_one(self):
        def edit(b):
            b.update("alloc", {"bundle": "G80+G80X", "item": "ore", "supplier": "z39_rescue"}, reserve=5, fixed=1)
        a = best(self.plan("G80+G80X", compiled(edit)))
        ore = next(x for x in a["alloc"] if x["item"] == "ore")
        self.assertEqual(ore["shortage"], 7)
        self.assertEqual(ore["mode"], "병행")
        self.assertEqual(ore["assigned"], {"z39_rescue": 1 + 2, "f_ore": 4})   # 7 − 고정 1 = 6 → 비중 1:2 → 2·4
        self.assertEqual(sum(ore["assigned"].values()) + ore["unassigned"], 7)
        f = next(s for s in ore["suppliers"] if s["supplier"] == "f_ore")
        self.assertEqual((f["per_success"], f["successes"], f["min_minutes"]), (4, 1, 7))
        z = next(s for s in ore["suppliers"] if s["supplier"] == "z39_rescue")
        self.assertEqual((z["per_success"], z["successes"]), (2, 2))

    def test_either_or(self):
        def edit(b):
            b.update("alloc", {"bundle": "G80+G80X", "item": "ore", "supplier": "z39_rescue"}, reserve=5, fixed=1, role="택일")
        a = best(self.plan("G80+G80X", compiled(edit), remaining_minutes=7))
        ore = next(x for x in a["alloc"] if x["item"] == "ore")
        self.assertEqual(ore["mode"], "택일")
        opts = {o["supplier"]: o for o in ore["either"]}
        self.assertEqual(opts["z39_rescue"]["need"], 6)
        self.assertEqual((opts["z39_rescue"]["cap"], opts["z39_rescue"]["ok"]), (2, False))   # 7분 = 1회 × 2
        self.assertEqual((opts["f_ore"]["cap"], opts["f_ore"]["ok"]), (4, False))
        self.assertEqual(ore["unassigned"], 6)

    def test_cap_leaves_unassigned(self):
        r = compiled(lambda b: b.update("alloc", {"bundle": "G80+G80X", "item": "ore", "supplier": "z39_rescue"}, reserve=5))
        a = best(self.plan("G80+G80X", r, remaining_minutes=7))      # 7분: z39 1회 2개 + f_ore 1회 4개 = 6 < 7
        ore = next(x for x in a["alloc"] if x["item"] == "ore")
        self.assertEqual(ore["assigned"], {"z39_rescue": 2, "f_ore": 4})
        self.assertEqual(ore["unassigned"], 1)

    def test_first_bonus_exhausted(self):
        p = self.plan("G80+G80X", claimed_first=["z39_rescue"])
        ap = next(x for x in best(p)["alloc"] if x["item"] == "ap")
        z = ap["suppliers"][0]
        self.assertFalse(z["first_eligible"])
        self.assertIsNone(z["successes"])
        self.assertTrue(z["warnings"])

    def test_unused_new_mission_flagged(self):
        p = self.plan("G80+G80X", usage={"f_ore": 3.0})
        ore = next(x for x in best(p)["alloc"] if x["item"] == "ore")
        z = next(s for s in ore["suppliers"] if s["supplier"] == "z39_rescue")
        self.assertIn("표본에서 이용 0회(실제로 쓰이지 않는 공급처)", z["warnings"])

    def test_bad_inputs(self):
        p = self.plan("G80+NOPE")
        self.assertIn("없는 목표입니다: NOPE", [e["message"] for e in p["errors"]])
        road = copy.deepcopy(self.r["roadmap"])
        road["alloc"] = [{"bundle": "B", "segment": "L23", "item": "ore", "supplier": "nowhere", "weight": 1},
                         {"bundle": "B", "segment": "L23", "item": "ore", "supplier": "f_ore", "weight": -1},
                         {"bundle": "B", "segment": "L23", "item": "ore", "supplier": "f_ore", "reserve": 2},
                         {"bundle": "B", "segment": "L23", "item": "ore", "supplier": "z39_rescue", "reserve": 3}]
        rows, errs, reserve, _ = RPL.alloc_rows(road, "B", "L23", self.r["pack"])
        msgs = " / ".join(e["message"] for e in errs)
        self.assertIn("없는 공급처입니다: nowhere", msgs)
        self.assertIn("0 이상의 수", msgs)
        self.assertIn("예비량이 행마다 다릅니다", msgs)

    def test_renamed_keys_and_row_order(self):
        """예시 키만 통과하지 않도록 목표·콘텐츠 키와 배분 행 순서를 바꿔도 같은 수량이 나와야 한다."""
        r = compiled(lambda b: b.update("alloc", {"bundle": "G80+G80X", "item": "ore", "supplier": "z39_rescue"},
                                        reserve=5, fixed=1))
        ren = {"G80": "GOAL_A", "G80X": "GOAL_B", "z39_rescue": "mission_q", "f_ore": "field_q"}
        txt = json.dumps({"pack": r["pack"], "roadmap": r["roadmap"]}, ensure_ascii=False)
        for a, b in ren.items():
            txt = txt.replace(f'"{a}"', f'"{b}"').replace(f"/{a}/", f"/{b}/")
        d = json.loads(txt)
        d["pack"]["goals"] = dict(reversed(list(d["pack"]["goals"].items())))
        for rr in d["roadmap"]["alloc"]:
            if rr["bundle"] == "G80+G80X":
                rr["bundle"] = "GOAL_A+GOAL_B"
        d["roadmap"]["alloc"].reverse()
        sim = RM.replay(d["pack"], path=[ren.get(c, c) for c in RM.CHECK_PATH])
        bal = {k: v for k, v in sim.bal.items() if v}
        done = [i for i in d["pack"]["investments"] if sim.invested(i)]
        p = RPL.plan(d["pack"], d["roadmap"], "GOAL_A+GOAL_B", "L23", bal, done, list(sim.items))
        a = best(p)
        ore = next(x for x in a["alloc"] if x["item"] == "ore")
        self.assertEqual(a["shortage"]["ore"], 7)
        self.assertEqual(a["shortage"]["ap"], 2)
        self.assertEqual(ore["assigned"], {"mission_q": 3, "field_q": 4})


class PlanWeb(unittest.TestCase):
    """웹 경로: 표본 재고(실행 기록) · 검산 경로 · 직접 입력, 편집 후 · 실패 후 · 재시작."""
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="plan40-")
        cls.app = App(cls.dir, workers=1)
        cls.api = cls.app.roadmap

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def run_quick(self, sid):
        job = self.api.run({"source": sid, "preset": "quick"})
        t0 = time.time()
        while self.api.job(job["id"])["state"] == "running" and time.time() - t0 < 600:
            time.sleep(0.3)

    def test_path_basis_matches_engine(self):
        p = self.api.plan({"source": "ex-expansion", "bundle": "G80+G80X", "segment": "L23", "basis": "path"})
        self.assertEqual(p["at_minutes"], 73)
        self.assertEqual(best(p)["shortage"]["ore"], 2)
        self.assertEqual(best(p)["shortage"]["ap"], 2)
        self.assertEqual(p["deadline"], 80)

    def test_samples_basis_independent_count(self):
        with self.assertRaises(ReviewError) as cm:                # 실행 전: 409(빈 결과를 성공으로 처리하지 않는다)
            self.api.plan({"source": "ex-expansion", "bundle": "G0", "segment": "L23", "basis": "samples"})
        self.assertEqual(cm.exception.status, 409)
        self.run_quick("ex-expansion")
        p = self.api.plan({"source": "ex-expansion", "bundle": "G0", "segment": "L23", "basis": "samples",
                           "filter": {"order": "gear_first"}})
        res, _ = self.api.compiled("ex-expansion")
        recs = [(k, r) for k, r in W.records(self.api.cache, res["pack_sha"], self.api._spec("quick")) if k[1] == "gear_first"]
        # 독립 집계: L23 바로 앞 단계(L22)의 회차 내 목표 분에서 철광석 재고 = 유입 − 유출
        stages = sorted((s for s in res["roadmap"]["stages"] if s["cycle"] == 1 and s["order"] < 23 and s.get("minutes") is not None),
                        key=lambda s: s["order"])
        t = stages[-1]["minutes"]
        short = []
        for _k, r in recs:
            ore = sum(q for a, c, q in r["lin"] if c == "ore" and a <= t) - sum(q for a, c, q in r["lout"] if c == "ore" and a <= t)
            inv = {k for k, a in r["inv"].items() if a <= t}
            need = sum(q for k in ("t1_craft", "t1_mastery") if k not in inv
                       for q in [res["pack"]["investments"][k]["cost"].get("ore", 0)])
            short.append(max(0, need - ore))
        self.assertEqual(p["samples"], len(recs))
        self.assertEqual(p["distribution"]["ore"]["short_n"], sum(1 for x in short if x > 0))
        self.assertEqual(p["distribution"]["ore"]["p50"], sorted(short)[(len(short) + 1) // 2 - 1])
        app2 = App(self.dir, workers=1)                            # 재시작 후 같은 값
        p2 = app2.roadmap.plan({"source": "ex-expansion", "bundle": "G0", "segment": "L23", "basis": "samples",
                                "filter": {"order": "gear_first"}})
        self.assertEqual(p2["distribution"], p["distribution"])

    def test_edit_then_plan_and_bad_inputs(self):
        b = Book(SRC.read_bytes())
        b.update("costs", {"growth": "t1_craft", "item": "ore"}, qty=9)
        sid = self.api.upload({"data": base64.b64encode(b.save()).decode(), "name": "ore9.xlsx"})["source"]["id"]
        p = self.api.plan({"source": sid, "bundle": "G80", "segment": "L23", "basis": "input", "balance": {"ore": 5},
                           "held": ["bp_t1"]})
        self.assertEqual(best(p)["shortage"]["ore"], 4)            # 9 − 5
        for bad in ({"segment": "NOPE"}, {"basis": "zzz"}, {"basis": "input", "balance": {"ore": -1}},
                    {"basis": "input", "balance": {"nope": 1}}, {"supply": [1]}):
            with self.assertRaises(ReviewError):
                self.api.plan({"source": sid, "bundle": "G80", "segment": "L23", "basis": "input", **bad})


if __name__ == "__main__":
    unittest.main()
