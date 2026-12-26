"""50차 보급 장비 경로 원본: 레벨을 올릴 때마다 공식 보급 장비(+12)를 받고, 115레벨부터 그 장비를 강화하는 첫 회차.

기대값은 가이드 G49·G66·G68·G70과 패치 노트 P1097·P1144·P1181에서 손으로 옮겨 적었다(생성기·제품 함수로 다시 계산하지 않는다)."""
import copy
import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from growthsim import econ as E
from growthsim import tempo as T
from growthsim import tempo_run as R
from growthsim import wbrun as W
from growthsim import workbook as WB
from growthsim.growth import GrowthSim
from growthsim.pack import PackError, validate_pack, variant_settings
from growthsim.web.app import App

SUPPLY = "heroes_kr_supply_50.xlsx"
SRC = "ex-heroes_kr_supply"
FIRST = "heroes_kr_first_48.xlsx"


def compiled(name=SUPPLY):
    c = W.compile_source((W.WB_DIR / name).read_bytes())
    assert c["pack"] is not None, c["errors"][:5]
    return c


class SupplySource(unittest.TestCase):
    """원본 내용: 무엇을 받고, 무엇부터 스스로 키우는가."""

    # 레벨 → 그 레벨에서 받는 보급 장비(G49: 90~110레벨은 무기·방어구·액세서리, 115레벨은 무기·방어구만. P1181: 115레벨 액세서리는 주지 않는다)
    GEAR = {90: ["w90", "a90", "c90"], 95: ["w95", "a95", "c95"], 100: ["w100", "a100", "c100"], 105: ["w105", "a105", "c105"],
            110: ["w110", "a110", "c110"], 115: ["w115", "a115"]}
    # +12 → +15 강화 1회 비용과 확률(G68 115레벨 표, 확률 90레벨 이상 표)
    COST = {13: {"골드": 107000, "고급 강화의 비약": 8, "뉴에라의 강화석": 8}, 14: {"골드": 123000, "고급 강화의 비약": 9, "뉴에라의 강화석": 9},
            15: {"골드": 141000, "고급 강화의 비약": 10, "뉴에라의 강화석": 10}}
    RATE = {13: 0.35, 14: 0.30, 15: 0.25}

    @classmethod
    def setUpClass(cls):
        cls.res = compiled()
        cls.pack = cls.res["pack"]
        cls.name = {k: c["name"] for k, c in cls.pack["currencies"].items()}

    def test_supply_gear_by_level(self):
        """레벨 달성 보상 6번이 공식 구성의 보급 장비를 계정에서 한 번씩 준다."""
        got = {}
        for c in self.pack["claims"].values():
            if c.get("gear"):
                self.assertEqual(c["limit"], "account_once", c["name"])
                lv = next((x["min"] for x in c.get("requires") or [] if x["type"] == "level"), 90)
                got[lv] = c["gear"]
        self.assertEqual(got, self.GEAR)

    def test_growth_starts_from_plus_12(self):
        """115레벨 무기·방어구는 +12에서 시작해 +13~+15만 남는다. +1~+12는 받은 것이라 비용도 성장 순간도 없다."""
        inv = self.pack["investments"]
        for tk in ("weapon115_t", "armor115_t"):
            st = {d["growth_stage"]: d for d in inv.values() if d.get("growth_target") == tk}
            self.assertEqual(sorted(st), [13, 14, 15])
            for s, d in st.items():
                self.assertEqual({self.name[k]: q for k, q in d["cost"].items()}, self.COST[s])
                self.assertEqual(d["chance"]["rate"], self.RATE[s])
        on = {d.get("growth_system") for d in inv.values()}
        self.assertEqual(on, {"action", "craft_c115", "weapon115", "armor115", "acc115"})         # 교체될 보급 장비는 강화하지 않는다

    def test_accessory_115_is_crafted(self):
        """115레벨 액세서리만 공식 재료(P1097 「어둠 속 달빛」)로 만들고, 110레벨 보급 액세서리를 재료로 쓰지 않는다(공식 재료표에 없음)."""
        made = [d for d in self.pack["investments"].values() if d.get("makes_gear")]
        self.assertEqual([d["makes_gear"] for d in made], ["c115"])
        self.assertIsNone(made[0].get("consumes_gear"))
        self.assertEqual({self.name[k]: q for k, q in made[0]["cost"].items()},
                         {"골드": 350000, "브레스의 달빛 봉인된 힘": 1, "매끈한 계승 원석": 3, "단단한 계승 원석": 1, "뉴에라의 옷감": 50,
                          "뉴에라의 광석": 50, "뉴에라의 오브": 35})

    def test_invented_supply_is_left_out(self):
        """48차가 「보급 장비를 받지 않는 경우」를 실행하려고 붙인 가정 공급은 넣지 않는다."""
        self.assertNotIn("outpost", self.pack["contents"])
        given = {}
        for r in self.pack["reward_rules"].values():
            for g in [r.get("grant") or {}] + [d.get("grant") or {} for d in r.get("draws") or []]:
                for k in g:
                    given.setdefault(self.name[k], set()).add(r["content"].split("_")[0])
        self.assertNotIn("낙원의 강화석", given)
        for item in ("강화의 비약", "뉴에라의 강화석"):
            self.assertFalse(given.get(item, set()) & {"squad", "niflheim", "outpost"}, item)
        self.assertNotIn("redmoon", given["강화의 비약"])            # 붉은 달 공지(P1055)에는 「고급 강화의 비약」만 있다
        for s in ("s1", "s2", "s3", "s4", "s5", "s6", "s7"):
            rw = {self.name[k] for r in self.pack["reward_rules"].values() if r["content"] == s for k in r["grant"]}
            self.assertLessEqual(rw, {"골드", "경험치"}, s)

    def test_everything_else_is_the_48_source(self):
        """남긴 전투의 소요 분·보상·한도와 레벨 표는 48차 원본과 같다(두 경로의 차이는 장비를 얻는 방법뿐)."""
        a, b = compiled(FIRST)["pack"], self.pack
        self.assertEqual(a["levels"], b["levels"])
        self.assertEqual({k: (v["name"], v["minutes"]) for k, v in b["contents"].items() if not v["kind"] == "story"},
                         {k: (v["name"], v["minutes"]) for k, v in a["contents"].items() if not v["kind"] == "story" and k != "outpost"})
        gone = set(a["reward_rules"]) - set(b["reward_rules"])
        self.assertEqual(set(b["reward_rules"]) - set(a["reward_rules"]), set())
        name = {k: c["name"] for k, c in a["currencies"].items()}
        for k, r in b["reward_rules"].items():
            self.assertEqual(r, a["reward_rules"][k], k)
        for k in gone:                      # 빠진 것은 강화 재료 가정 공급과 이야기 전투 재료뿐
            r = a["reward_rules"][k]
            self.assertTrue(r["content"] in ("outpost", "s1", "s2", "s3", "s4", "s5", "s6") or
                            {name[x] for x in r["grant"]} <= {"낙원의 강화석", "강화의 비약", "뉴에라의 강화석"} and
                            (r["content"] in ("niflheim", "redmoon") or r["content"].startswith("squad_")), k)
        self.assertEqual(a["conversions"], b["conversions"])

    def test_generator_matches_file(self):
        from tools.heroes50 import build_supply as BS
        out, raw, _b, _res = BS.F48.workbook(BS.Supply)
        self.assertEqual(out, BS.Supply.OUT.read_bytes())
        self.assertEqual(raw, BS.Supply.COMBAT.read_bytes())

    def test_plan_and_criteria_are_not_player_rules(self):
        """계획 시각·성장 기준은 평가에만 쓰고 실행 팩에는 들어가지 않는다."""
        self.assertEqual([c["plan"] for c in self.res["tempo"]["chapters"]], [120, 480, 840, 1200, 1680, 1920, 3360])
        self.assertFalse(self.pack["policies"].get("play_goals"))


class SupplyRun(unittest.TestCase):
    """실행 기록: 받은 장비와 스스로 한 성장을 구분하고, 재료는 원장에 남는다."""

    @classmethod
    def setUpClass(cls):
        c = compiled()
        cls.pack = c["pack"]
        cls.name = {k: x["name"] for k, x in cls.pack["currencies"].items()}
        cls.spec = T.spec_of(c["tempo"], cls.pack)
        cls.pack["policies"]["simulation_days"] = 60
        cls.recs = R.simulate(cls.pack, "base_120", "gear_first", 4801, 0, 6)

    def test_gear_arrives_at_the_level(self):
        """보급 장비는 그 레벨이 된 자리에서 한 번 들어오고, 직접 제작은 115레벨 액세서리 하나뿐이다."""
        for r in self.recs:
            self.assertNotIn("error", r)
            got = {}
            for _l, t, _a, kind, key, _e in r["glog"]:
                if kind == "gear":
                    self.assertNotIn(key, got)
                    got[key] = t
            want = {g for v in SupplySource.GEAR.values() for g in v} | {"c115"}
            self.assertEqual(set(got), want)
            th, base = self.pack["levels"]["thresholds"], self.pack["levels"]["base"]
            acc, when = 0, {90: 0.0}
            for t, kind, _w, cur, q, _a, _c in r["tx"]:
                if kind == 0 and self.name[cur] == "경험치":
                    acc += q
                    for i, x in enumerate(th):
                        if acc >= x:
                            when.setdefault(base + 1 + i, t)
            for lv, gear in SupplySource.GEAR.items():
                for g in gear:
                    self.assertAlmostEqual(got[g], when[lv], places=3, msg=(lv, g))

    def test_supply_is_not_direct_growth(self):
        """받은 +12는 직접 투자·성장 순간으로 세지 않는다: +13에 성공하기 전까지 무기 성장 기록이 없고, 그 전에 쓴 고급 강화의 비약도 없다."""
        for r in self.recs:
            first = next(t for _l, t, _a, kind, key, _e in r["glog"] if kind in ("ok", "fail") and str(key).startswith("weapon115_t"))
            made = next(t for _l, t, _a, kind, key, _e in r["glog"] if kind == "gear" and key == "w115")
            self.assertGreaterEqual(first, made)
            self.assertFalse([x for x in r["tx"] if x[1] == 1 and self.name[x[3]] in ("낙원의 강화석", "강화의 비약")])       # 교체될 장비에는 쓰지 않는다
            ev = T.sample_eval(r, self.spec, self.pack, T.index_of(self.pack))
            k = next(i for i, c in enumerate(self.spec["criteria"]) if c["measure"] == "weapon115_t" and c["value"] == 13)
            ok = next(t for _l, t, _a, kind, key, _e in r["glog"] if kind == "ok" and key == "weapon115_t@13")
            self.assertAlmostEqual(ev["cr"][k]["first"][1], ok, places=3)

    def test_last_fight_needs_plus_15(self):
        """마지막 이야기 전투는 무기 +15(공식 가이드 미션 「+15강 오르나 무기」, P1181) 뒤에만 이긴다."""
        done = 0
        for r in self.recs:
            s7 = next((a[0] for a in r["acts"] if a[2] == "s7"), None)
            if s7 is not None:
                done += 1
                self.assertGreaterEqual(s7, next(t for _l, t, _a, kind, key, _e in r["glog"] if kind == "ok" and key == "weapon115_t@15"))
        self.assertGreater(done, 0)

    def test_weapon_material_is_protected(self):
        """무기 +15 전에는 방어구·액세서리 강화가 무기에 쓸 고급 강화의 비약을 먼저 써 버리지 않는다(투자정책 표의 투자 시점 = 상위 비용 보호).

        고치기 전에는 이 칸을 읽기만 하고 실행에 쓰지 않아, 액세서리 강화가 무기 +13에 쓸 비약을 4개까지 줄였다."""
        left = {12: 27, 13: 19, 14: 10, 15: 0}                # 남은 무기 단계의 1회 비용 합(8 + 9 + 10)
        high = next(k for k, n in self.name.items() if n == "고급 강화의 비약")
        seen = 0
        for r in self.recs:
            up = [(g[0], int(g[4].split("@")[1])) for g in r["glog"] if g[3] == "ok" and str(g[4]).startswith("weapon115_t@")]
            bal = 0
            for n, (_t, kind, why, cur, q, _a, _c) in enumerate(r["tx"], 1):
                if cur != high:
                    continue
                bal += q if kind == 0 else -q
                if kind == 1 and why.split("@")[0] in ("acc115_t", "armor115_t"):
                    seen += 1
                    self.assertGreaterEqual(bal, left[max([12] + [s for p, s in up if p <= n])], (r["idx"], n, why))
        self.assertGreater(seen, 0)


class PlayerChoice(unittest.TestCase):
    """갈 전투를 고를 때 기간 미션 보상도 기대량에 넣는다."""

    def test_weekly_mission_is_worth_going_for(self):
        """아르드리의 비약 확률이 오르나와 같아져도(0.2) 하루 60분 이용은 오르나를 한 주 10회 채운다: 10회에 고급 강화의 비약 20개(G158).

        고치기 전에는 눈앞의 분당 확률만 견줘 12분짜리 아르드리만 돌았고, 주간 보상을 한 번도 받지 못했다."""
        pack = compiled()["pack"]
        name = {k: c["name"] for k, c in pack["currencies"].items()}
        for r in pack["reward_rules"].values():
            if r["content"].startswith("raid110_") and [name[k] for k in r["grant"]] == ["고급 강화의 비약"]:
                r["chance"] = 0.2
        pack["policies"]["simulation_days"] = 60
        weeks = 0
        for r in R.simulate(pack, "light_60", "gear_first", 4801, 0, 3):
            self.assertNotIn("error", r)
            day = {a[5]: 0 for a in r["acts"]}
            for a in r["acts"]:
                day[a[5]] += a[2].startswith("raid115_")
            start = next(a[5] for a in r["acts"] if a[2] == "s6")
            for w in range((start - 1) // 7 + 1, (max(day) - 1) // 7):              # 115레벨 다음 주부터 끝나기 전 주까지(꽉 찬 주만)
                self.assertGreaterEqual(sum(day.get(d, 0) for d in range(7 * w + 1, 7 * w + 8)), 10, (r["idx"], w))
                weeks += 1
        self.assertGreater(weeks, 5)


class ReservedCost(unittest.TestCase):
    """비용을 남겨 두는 규칙(reserve)은 플레이어가 하기로 한 단계의 몫만 남긴다."""

    def test_stages_beyond_the_action_goal_are_not_reserved(self):
        """액세서리 +1보다 앞선 순서에서 실제로 할 단계는 무기 +13·+14·+15(고급 강화의 비약 8·9·10개)와 방어구 +13(8개)뿐이다 → 35개.

        고치기 전에는 행동 목표 밖인 방어구 +14·+15의 19개까지 더해 54개가 모일 때까지 액세서리를 강화하지 않았다."""
        pack = compiled()["pack"]
        ids = {x["name"]: i for i, x in pack["currencies"].items()}
        for have, pick in ((35, None), (36, "acc115_t@1")):
            s = GrowthSim(pack, "base_120", variant_settings(pack), 1, 0)
            for g in ("w115", "a115", "c115"):
                s.char[s.active]["gear"][g] = 0
            s.char[s.active]["done"].update({i: 0 for i in s.priority if i.startswith(("action_t", "craft_c115_t"))})
            s._sync()
            s.bal.update({c: 10 ** 9 for c in pack["currencies"]})
            s.bal[ids["뉴에라의 강화석"]] = 0                          # 무기·방어구는 강화석이 없어 지금은 강화할 수 없다
            s.bal[ids["고급 강화의 비약"]] = have
            self.assertEqual(s._next_purchase(), pick, have)


class HeldCause(unittest.TestCase):
    """앞 순서 성장에 쓸 재료를 남기느라 사지 않은 것은 「투자 정책상 보류」다(「같은 시각 처리 순서」가 아니다)."""

    def test_payable_but_held(self):
        c = compiled()
        pack = c["pack"]
        pack["policies"]["simulation_days"] = 60
        spec, ix = T.spec_of(c["tempo"], pack), T.index_of(pack)
        k = next(i for i, x in enumerate(spec["criteria"]) if x["measure"] == "acc115_t")
        high = next(i for i, x in pack["currencies"].items() if x["name"] == "고급 강화의 비약")
        held = 0
        for r in R.simulate(pack, "base_120", "gear_first", 4801, 0, 6):
            ev = T.sample_eval(r, spec, pack, ix)
            for code, text, item, _lack in ev["why"].get(str(k)) or []:
                self.assertNotEqual(code, "order", text)
                if code == "stop":
                    held += 1
                    self.assertEqual(item, high)
                    self.assertRegex(text, r"115레벨 (무기|방어구) \+1[345]")         # 앞 순서에서 아직 남은 단계
        self.assertGreater(held, 0)


class TimingColumn(unittest.TestCase):
    """투자정책 표의 「투자 시점」 칸이 실행 규칙이 된다(원본·조건 전환 모두)."""

    def build(self, timing, vars_=()):
        data = (W.WB_DIR / SUPPLY).read_bytes()
        combat = W.combat_for(W.read_info(data))
        tables = WB.source_tables(data, combat)
        row = tables["invest_policies"][0]
        row["timing"] = timing
        tables["invest_policies"].append(dict(row, key="now", order=2, name="바로 투자", timing="immediate"))
        eco = WB.compile_book(data, combat)["economy"]
        cond = dict(E.list_conditions(eco)[0], vars=list(vars_))
        pack, _r, errs, _t = E.build(tables, combat, cond, E.run_config(eco))
        self.assertEqual(errs, [])
        return pack["policies"]["defaults"]["timing"]

    def test_column_reaches_the_run(self):
        self.assertEqual(self.build("reserve"), "reserve")
        self.assertEqual(self.build("immediate"), "immediate")
        self.assertEqual(self.build("reserve", [{"var": "투자 정책", "target": None, "item": None, "stage": None, "value": "now"}]), "immediate")

    def test_other_examples_do_not_change(self):
        """50차 원본과 거기서 파생한 51차 두 경로·52차 세 경로만 「예산 보호」이고, 다른 예시는 모두 「즉시」라 실행이 그대로다."""
        want = {"heroes_kr_supply": "reserve", "heroes_kr_route_a": "reserve", "heroes_kr_route_b": "reserve",
                "heroes_kr_route_a_52": "reserve", "heroes_kr_route_b_52": "reserve", "heroes_kr_route_c_52": "reserve"}
        seen = set()
        for key, f, _label in W.EXAMPLES:
            p = W.compile_source((W.WB_DIR / f).read_bytes())["pack"]
            if p is not None:
                seen.add(key)
                self.assertEqual(p["policies"]["defaults"]["timing"], want.get(key, "immediate"), f)
        self.assertLessEqual(set(want), seen)


class RuleChecks(unittest.TestCase):
    """새 칸의 잘못된 값은 실행 전에 막는다."""

    def test_pack_rejects_wrong_rules(self):
        base = compiled()["pack"]
        inv = next(k for k, v in base["investments"].items() if (v.get("chance") or {}).get("after_fail"))
        claim = next(k for k, c in base["claims"].items() if (c.get("mission") or {}).get("of") == "prev")
        validate_pack(copy.deepcopy(base))
        for edit in (lambda p: p["investments"][inv]["chance"].update(after_fail=[]), lambda p: p["investments"][inv]["chance"].update(after_fail=[1.2]),
                     lambda p: p["investments"][inv]["chance"].update(after_fail=0.5), lambda p: p["claims"][claim]["mission"].update(of="next")):
            p = copy.deepcopy(base)
            edit(p)
            with self.assertRaises(PackError):
                validate_pack(p)

    def test_excel_points_at_the_wrong_cell(self):
        """「연속 실패 뒤 성공 확률」에 범위 밖 값을 적거나, 확률이 1인 단계에 적으면 그 칸을 짚어 알린다."""
        data = (W.WB_DIR / SUPPLY).read_bytes()
        combat = W.combat_for(W.read_info(data))
        for target, stage, value in (("weapon115_t", 13, ["0.4", "1.5"]), ("weapon115_t", 14, ["0"]), ("acc115_t", 1, ["0.5"])):
            tables = WB.source_tables(data, combat)
            next(r for r in tables["growth_stages"] if (r["target"], int(r["stage"])) == (target, stage))["after_fail"] = value
            errs = WB.compile_book(WB.write_source(tables, combat, None, title="잘못된 확률"), combat)["errors"]
            hit = [e for e in errs if "연속 실패 뒤 성공 확률" in str(e)]
            self.assertTrue(hit and f"{target}@{stage}" in str(hit[0]), (target, stage, errs[:2]))


class Report50(unittest.TestCase):
    def test_report_belongs_to_this_source(self):
        """보고서는 지금 커밋된 원본·엔진·집계 판으로 만든 것이어야 한다(원본만 바꾸고 옛 결과를 두지 않는다)."""
        from tools.heroes50 import report as RP
        text = RP.OUT.read_text(encoding="utf-8")
        self.assertEqual(RP.stamp(), hashlib.sha256((W.WB_DIR / SUPPLY).read_bytes()).hexdigest())
        self.assertIn(f"| {W.ENGINE} · {T.CALC} |", text)
        self.assertIn("조건 × 유형마다 1,000명", text)


class SupplyWeb(unittest.TestCase):
    """예시 원본 목록에 따로 나오고, 48차와 같은 화면 경로(본 실행 → 결과)로 열린다."""

    def test_example_runs_through_the_same_api(self):
        with tempfile.TemporaryDirectory() as d:
            app = App(Path(d), workers=2)
            src = {s["id"]: s for s in app.roadmap.list_sources()["sources"]}
            self.assertIn(SRC, src)
            self.assertEqual([k for k, s in src.items() if s["first_cycle"]], 
                             ["ex-heroes_kr_route_a", "ex-heroes_kr_route_b", "ex-heroes_kr_first", SRC])          # 시작 화면에 모두 나온다(51차 두 경로가 앞)
            rid = app.tempo.run({"source": SRC, "keys": ["F00"], "cohorts": ["base_120"], "samples": 6})["run"]
            t0 = time.time()
            while app.tempo.job(rid)["state"] in ("queued", "running"):
                self.assertLess(time.time() - t0, 120)
                time.sleep(0.1)
            self.assertEqual(app.tempo.job(rid)["state"], "done")
            s = app.tempo.result(rid, "F00", "base_120")["summary"]
            self.assertEqual((s["n"], len(s["chapters"]), s["bad"]), (6, 7, 0))


if __name__ == "__main__":
    unittest.main()
