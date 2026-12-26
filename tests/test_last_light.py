"""마지막 등대(packs/last_light.json): 원본 규모·분류, 비교안 복원, 흐름 예시, 부족분 규칙 수정, 플레이어 성향."""
import copy
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from growthsim import categories, resources
from growthsim import flow as fl
from growthsim.growth import GrowthSim
from growthsim.growth_compare import ROOT, _diff_paths, build_packs, check_fixed, load_spec
from growthsim.pack import PackError, load_pack, merge_patch, player_styles, variant_settings

PACK = ROOT / "packs" / "last_light.json"
SPEC = ROOT / "packs" / "compare" / "last_light_ah.json"
FLOWS = ROOT / "packs" / "last_light_examples" / "flows"


def _pack():
    return load_pack(PACK)


class Scale(unittest.TestCase):
    """원본 참조와 규칙: 4지역·12단계·최대 5회차·캐릭터 12·활동 43·기술 84(배우는 60)·성장 113."""

    @classmethod
    def setUpClass(cls):
        cls.p = _pack()

    def test_counts(self):
        p = self.p
        self.assertEqual(len(p["regions"]), 4)
        self.assertEqual(len(p["milestones"]), 12)
        self.assertEqual(p["campaign"]["max_cycles"], 5)
        self.assertEqual(len(p["actors"]), 12)
        self.assertEqual(len(p["contents"]), 43)
        self.assertEqual(len(p["actions"]), 84)
        self.assertEqual(len(p["investments"]), 113)
        taught = [x for inv in p["investments"].values() for x in inv.get("teaches") or []]
        self.assertEqual(len(taught), 60)
        self.assertTrue(set(taught) <= set(p["actions"]))
        initial = [x for x, a in p["actions"].items() if a.get("initial")]
        self.assertEqual(len(initial), 24)                     # 캐릭터마다 기본 제공 기술 2개

    def test_currency_kinds(self):
        p = self.p
        by = {k: {c for c in p["currencies"] if resources.kind_of(p, c) == k} for k in ("currency", "material", "progress")}
        names = lambda cs: {p["currencies"][c]["name"] for c in cs}
        self.assertEqual(names(by["currency"]), {"골드", "기술점", "도전 증표"})
        self.assertEqual(names(by["material"]), {"방수 가죽", "철광석", "합금 조각", "서리 결정", "등대 유리"})
        self.assertEqual(names(by["progress"]), {"여정 경험치", "보급 실적"})
        # 설계도·교본은 재화가 아니라 보유 조건(아이템)이다
        self.assertTrue({"bp_t1", "bp_t2", "variant_manual", "deep_manual"} <= set(p["items"]))
        self.assertFalse({"bp_t1", "bp_t2"} & set(p["currencies"]))
        # 재료는 산지 하나: 지급은 산지 활동·수령에서만(소비는 어느 지역 성장에서도)
        for path, cur, _n, region, where in resources.grant_sites(p):
            o = resources.origin_of(p, cur)
            if o and region is not None:
                self.assertEqual(region, o, f"{path}: {where}")

    def test_ore_source_and_craft_cost(self):
        p = self.p
        grants = [r["grant"].get("ore") for rid, r in p["reward_rules"].items()
                  if r["content"] == "f_ore" and r["when"] in ("always", "every_success", "success") and r.get("grant")]
        self.assertIn(4, grants)                                # 광맥 정찰: 성공할 때마다 철광석 4
        craft = p["investments"]["t1_craft"]
        self.assertEqual(craft["cost"], {"ore": 7, "hanner": 5})
        self.assertIn({"type": "item", "item": "bp_t1"}, craft["requires"])   # 설계도는 비용이 아니다

    def test_categories_from_structure(self):
        p = self.p
        groups = Counter(categories.use_group(i, v) for i, v in p["investments"].items())
        self.assertEqual(groups["기술 습득"], 60)
        self.assertEqual(groups["장비 제작"], 4)
        self.assertEqual(groups["야영지"], 3)
        src = Counter(categories.source_group(c) for c in p["contents"].values())
        self.assertEqual(sum(src.values()), 43)
        self.assertNotIn("미분류", src)


class Variants(unittest.TestCase):
    """첨부 초안(옛 원정 기준 차이)을 원래 기준으로 복원한 뒤 C와의 차이만 남긴 비교안."""

    def test_restore_log_and_overlays(self):
        log = json.loads((ROOT / "packs/overlays/last_light/RESTORE_LOG.json").read_text(encoding="utf-8"))
        rest = log["base_restore"]["differs_from_pack_only_in"]
        self.assertTrue(all(x.startswith("goals.") and x.rsplit(".", 1)[1] in ("name", "purpose", "diagnostics") for x in rest))
        c = json.loads(PACK.read_text(encoding="utf-8"))
        for k, v in log["variants"].items():
            ov = json.loads((ROOT / f"packs/overlays/last_light/{k}.json").read_text(encoding="utf-8"))
            self.assertEqual(_diff_paths(c, merge_patch(c, ov)), v["paths"], k)

    def test_spec_builds_all_candidates(self):
        spec = load_spec(SPEC)
        packs = build_packs(spec)
        self.assertEqual(set(packs), set("ABCDEFGH"))
        warn, _inc = check_fixed(spec, packs)
        self.assertIsInstance(warn, list)

    def test_goal_labels_vs_terms(self):
        spec = load_spec(SPEC)
        packs = build_packs(spec)
        lab = copy.deepcopy(packs["A"][1])
        lab["goals"]["G0"]["name"] = "다른 이름"
        warn, _ = check_fixed(spec, {"C": packs["C"], "A": ("A", lab)})
        self.assertTrue(any("이름·설명만" in w for w in warn))
        bad = copy.deepcopy(packs["A"][1])
        bad["goals"]["G0"]["deadline"]["value"] = 200
        with self.assertRaises(PackError):
            check_fixed(spec, {"C": packs["C"], "A": ("A", bad)})


class FlowExamples(unittest.TestCase):
    def _doc(self, fid):
        return json.loads((FLOWS / f"{fid}.json").read_text(encoding="utf-8"))["doc"]

    def test_flow02_alloy_short_then_fixed(self):
        d = self._doc("31e1f457a1a2")
        r = fl.preview(d)
        ends = {i: s["end"] for i, s in r["items"].items()}
        self.assertEqual(ends, {"hanner": 6, "ore": 2, "alloy_chip": 1})
        skips = [(t["t"], k["content"], k["need"] - k["have"]) for t in r["items"]["alloy_chip"]["timeline"] for k in t["skips"]]
        self.assertEqual(skips, [(19, "heavy.mod.a", 1)])          # 19분 합금 1개 부족 → 구매 통째로 건너뜀
        d2 = copy.deepcopy(d)
        for ln in d2["links"]:
            if ln["content"] == "x26_r2_sieve" and ln["item"] == "alloy_chip":
                ln["qty"] = 2
        r2 = fl.preview(d2)
        self.assertEqual({i: s["end"] for i, s in r2["items"].items()}, {"hanner": 3, "ore": 2, "alloy_chip": 0})

    def test_other_flows_match_readme(self):
        ends = lambda fid: {i: s["end"] for i, s in fl.preview(self._doc(fid))["items"].items()}
        self.assertEqual(ends("31e1f457a1a1"), {"hanner": 3, "ore": 2, "alloy_chip": 0})   # 첫 선별로 둘 다 완성
        self.assertEqual(ends("31e1f457a1a3")["alloy_chip"], 1)                            # 파수꾼: 합금 1 여유
        r4 = fl.preview(self._doc("31e1f457a1a4"))
        self.assertTrue(any(k["content"] == "t1_mastery" for t in r4["items"]["alloy_chip"]["timeline"] for k in t["skips"]))

    def test_conservation(self):
        for f in FLOWS.glob("*.json"):
            d = json.loads(f.read_text(encoding="utf-8"))["doc"]
            r = fl.preview(d)
            for i, s in r["items"].items():
                start = next(x["start"] for x in d["items"] if x["id"] == i)
                self.assertEqual(start + s["produced"] - s["consumed"], s["end"], f"{f.name} {i}")

    def test_examples_are_read_only_originals(self):
        from growthsim.web.app import App
        with tempfile.TemporaryDirectory() as tmp:
            app = App(tmp)
            ls = app.store.list_flows()
            self.assertEqual(sum(1 for x in ls if x.get("example")), 4)
            ex = app.store.get_flow("31e1f457a1a2")
            self.assertTrue(ex["readonly"])
            rec = app.store.save_flow(ex["doc"], "31e1f457a1a2")              # 원본 ID로 저장 → 사용자 사본
            self.assertNotEqual(rec["id"], "31e1f457a1a2")
            self.assertEqual(rec["copied_from"], "31e1f457a1a2")
            self.assertFalse((Path(tmp) / "flows" / "31e1f457a1a2.json").exists())
            # 같은 ID의 사용자 파일이 있으면(이전 안내대로 복사한 경우) 그것을 연다
            (Path(tmp) / "flows" / "31e1f457a1a2.json").write_text(json.dumps(
                {"id": "31e1f457a1a2", "name": "내 사본", "doc": ex["doc"], "created": "x", "updated": "x"}), encoding="utf-8")
            self.assertEqual(app.store.get_flow("31e1f457a1a2")["name"], "내 사본")


class Policy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = load_spec(SPEC)
        cls.packs = build_packs(spec)

    def _run(self, key, rule=None, style=None, i=0, seed=3101):
        p = self.packs[key][1]
        return GrowthSim(p, "novice_25", variant_settings(p, style=style, needs_rule=rule), seed=seed, run_index=i).run()

    def test_deterministic(self):
        a = self._run("C", "reachable", "efficiency", 3).summary()
        b = self._run("C", "reachable", "efficiency", 3).summary()
        self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))

    def test_old_rule_reproduces_past_measurement(self):
        """이전 규칙(first_pending)은 과거 측정치를 그대로 재현한다: C 105/120(초보 25분, 150분 내 장비 숙련)."""
        p = self.packs["C"][1]
        st = variant_settings(p)
        ok = sum(GrowthSim(p, "novice_25", st, seed=sd, run_index=i).run().goal_result("G0")["achieved"]
                 for sd in (3101, 3102, 3103) for i in range(40))
        self.assertEqual(ok, 105)

    def test_locked_successor_is_held_not_targeted(self):
        """G: 광맥 지도가 2회차부터 열리면 1회차의 야영지 보급함(지도 필요)은 부족분 대상이 아니라 보류(사유 기록)."""
        sim = self._run("G", "reachable", i=0)
        self.assertIn("camp26_cache", sim.holds)
        self.assertTrue(any(w.startswith("prereq_unavailable:camp26_chart") for w in sim.holds["camp26_cache"]))
        old = self._run("G", None, i=0)
        self.assertEqual(old.holds.get("camp26_cache"), None)

    def test_ledger_balances(self):
        for key, style in (("C", None), ("H", "collection"), ("E", "equipment")):
            sim = self._run(key, "reachable", style, i=5)
            for c, v in sim.summary()["campaign"]["currency_by_cycle"].items():
                self.assertTrue(v["balanced"], (key, c))
            inflow, spend = Counter(), Counter()
            for _t, _s, _src, cur, q in sim.ledger_in:
                inflow[cur] += q
            for _t, _s, _i, cur, q in sim.ledger_out:
                spend[cur] += q
            for cur in sim.pack["currencies"]:
                self.assertEqual(sim.opening.get(cur, 0) + inflow[cur] - spend[cur], sim.bal[cur], (key, cur))

    def test_styles_change_order_not_economy(self):
        defs = player_styles(self.packs["C"][1])
        self.assertTrue({"standard", "equipment", "action", "collection", "efficiency"} <= set(defs))
        base = self._run("C", "reachable")
        eq = self._run("C", "reachable", "equipment")
        self.assertEqual(base.rules, eq.rules)
        self.assertEqual(base.invs, eq.invs)
        self.assertLess(eq.priority.index("t1_craft"), base.priority.index("t1_craft") + 1)
        self.assertNotEqual(base.priority, eq.priority)
        coll = self._run("C", "reachable", "collection", i=1)
        self.assertGreater(coll.choice_reasons.get("style:first_items", 0), 0)
        eff = self._run("C", "reachable", "efficiency", i=1)
        self.assertGreater(sum(v for k, v in eff.choice_reasons.items() if k.startswith("style:expected_time")), 0)

    def test_trace_and_post_equip(self):
        s = self._run("C", "reachable", i=2).summary()
        self.assertIn("holds", s)
        self.assertIn("first_short", s)
        pe = s["expedition"]["post_equip"]
        self.assertTrue(all(len(v) <= 3 for v in pe.values()))

    def test_unknown_style_rejected(self):
        with self.assertRaises(PackError):
            variant_settings(self.packs["C"][1], style="nope")


if __name__ == "__main__":
    unittest.main()


class MapAndLookup(unittest.TestCase):
    """보상·성장 지도 묶음(보기 전용)과 표에서 찾기 목록(반복이 아닌 규칙은 이유와 함께 제외)."""

    def test_atlas_groups(self):
        from growthsim.web import graph as gr
        g = gr.build(_pack())
        n = {x["id"]: x for x in g["nodes"]}
        self.assertEqual(n["currency:ore"]["atlas"], {"col": "mid", "group": "재료", "origin": "r2", "origin_name": "잿빛 선별장"})
        self.assertEqual(n["currency:hanner"]["atlas"]["group"], "공용 재화")
        self.assertEqual(n["item:bp_t1"]["atlas"]["group"], "보유 조건(설계도·교본)")
        self.assertEqual(n["activity:f_ore"]["atlas"], {"col": "src", "group": "필드 탐색"})
        self.assertEqual(n["investment:t1_craft"]["atlas"]["group"], "장비 제작")
        self.assertTrue(all("atlas" in x for x in g["nodes"]))
        labels = {e["label"] for e in g["edges"] if e["kind"] == "grant"}
        self.assertFalse(any("cycle_first_success" in str(x) for x in labels))   # 회차 첫 성공도 한국어

    def test_display_map_only_for_reviewed_items(self):
        from growthsim.web import graph as gr
        g = gr.build(load_pack(ROOT / "packs" / "vdf_campaign.json"))
        ore = next(x for x in g["nodes"] if x["id"] == "currency:ore")
        self.assertEqual(ore["atlas"]["group"], "제작 재료")
        self.assertIsNone(ore["atlas"]["origin"])                     # 확인되지 않은 산지를 붙이지 않는다

    def test_catalog_keeps_repeat_only(self):
        cat = fl.catalog(_pack(), "last_light")
        d = cat["doc"]
        g = {(l["item"], l["qty"]) for l in d["links"] if l["content"] == "c:f_ore"}
        self.assertEqual(g, {("xp", 12), ("ore", 4), ("hanner", 2), ("credit", 1)})
        sp = {(l["item"], l["qty"]) for l in d["links"] if l["content"] == "i:t1_craft"}
        self.assertEqual(sp, {("ore", 7), ("hanner", 5)})                 # 설계도는 비용에 더하지 않는다
        held = cat["excluded"]["i:t1_craft"]
        self.assertTrue(any(x["when"] == "보유 조건" and x["items"] for x in held))
        whens = {x["when"] for xs in cat["excluded"].values() for x in xs}
        self.assertTrue({"첫 성공", "회차 첫 성공", "성장 보유 중"} <= whens)
        self.assertEqual(cat["info"]["c:f_ore"]["minutes"], {"success": 7, "fail": 4})
        self.assertTrue(cat["claims"])
