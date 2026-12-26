"""47차 적대적 검증(2026-12-22)에서 나온 결함의 재현·회귀 시험.

기대값은 공식 DB 쿼리, 달력(일수), 이 파일의 상수, 실행 원장(tx·conv·suc)을 직접 센 값이다. 제품 집계 함수로 만들지 않는다.
"""
from __future__ import annotations

import io
import json
import unittest
from pathlib import Path

from test_heroes47 import GOLD, SHARD, STATUS_FILE, _book, _db, _run

ROOT = Path(__file__).resolve().parent.parent
BOOK = "heroes_kr_econ_47.xlsx"
ELIXIR, STONE100 = "강화의 비약", "낙원의 강화석"


def _sample(book, cond, i, **over):
    from growthsim import econ as E, wbrun
    T, combat, _eco, run = book
    pack, r, errs, _ = E.build(T, combat, cond, {**run, **over})
    assert not errs, errs
    return pack, wbrun.run_sample(pack, r["cohorts"][0], r["orders"][0], r["seed"], i)


def _cond(book, key):
    from growthsim import econ as E
    return next(c for c in E.list_conditions(book[2]["economy"]) if c["key"] == key)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = _book(BOOK)
        cls.items = {i["name"]: i["key"] for i in cls.book[0]["items"]}


class D1Calendar(Base):
    """D1: 요청 일수보다 하루 한도를 더 받는다(남은 분이 짧으면 하루가 끝나지 않은 채 달력만 넘어감)."""

    def test_daily_limits_never_exceed_calendar_days(self):
        for d in (1, 7, 30, 90):
            weeks = -(-d // 7)
            for i in range(4 if d < 30 else 2):
                _p, rec = _sample(self.book, {"key": f"D{d}", "vars": [{"var": "플레이 일수", "value": str(d)}]}, i)
                self.assertEqual(rec["end"]["sessions"], d, (d, i))
                self.assertEqual(rec["end"]["actual"], d * 120, (d, i))
                for k in ("buy_box1", "buy_box2", "buy_box3"):
                    self.assertLessEqual(rec["conv"].get(k, 0), d, (k, d, i))
                self.assertLessEqual(rec["suc"].get("daily_mission", 0), d, (d, i))
                self.assertLessEqual(rec["conv"].get("orna_weekly", 0), weeks, (d, i))

    def test_every_cohort_and_minutes_only_run(self):
        for c, m in (("light_60", 60), ("heavy_240", 240)):
            _p, rec = _sample(self.book, {"key": c, "vars": [{"var": "플레이어 유형", "value": c}]}, 0)
            self.assertEqual((rec["end"]["sessions"], rec["end"]["actual"]), (30, 30 * m), c)
        _p, rec = _sample(self.book, {"key": "M", "vars": []}, 1, minutes=600, days=None)
        self.assertEqual((rec["end"]["sessions"], rec["end"]["actual"]), (5, 600))

    def test_play_time_variable_is_not_ignored(self):
        """원본 기본 실행이 「일수」여도 조건의 「플레이 시간」은 적용된다(조용히 무시하면 안 된다)."""
        _p, rec = _sample(self.book, {"key": "T", "vars": [{"var": "플레이 시간", "value": "600"}]}, 0)
        self.assertEqual(rec["end"]["requested"], 600)


class D2Supply(Base):
    """D2: 성장 비용 재료에 공급이 없다 → 라벨을 단 가정 공급(낮음·기준·높음)."""

    def test_every_core_cost_item_has_a_supply(self):
        T = self.book[0]
        made = {r["item"] for r in T["rewards"] if (r.get("qty") or 0) > 0}
        made |= {i for r in T["rewards"] for d in ((r.get("rule_extra") or {}).get("draws") or []) for i in d["grant"]}
        made |= {ln["item"] for ln in T["conv_lines"] if ln["side"] != "in"}
        core = tuple(f"{f}{lv}" for f in ("acc", "weapon", "armor", "restore") for lv in (90, 95, 100, 105, 110, 115))
        need = {c["item"] for c in T["costs"] if str(c["growth"]).startswith(core)}
        nm = {v: k for k, v in self.items.items()}
        self.assertEqual({nm[i] for i in need - made}, set())
        for r in T["rewards"]:
            if r["item"] in (self.items[ELIXIR], self.items[STONE100]):
                self.assertIn("가정", r["basis"])                    # 공식 공급처가 없으므로 공식으로 표시하지 않는다
                self.assertTrue((r.get("rule_extra") or {}).get("limit"), r["rule"])   # 무제한 지급 금지

    def test_weapon_and_armor_really_upgrade(self):
        """무기는 기준 조건에서, 방어구는 무기를 끈 조건에서 실제로 강화된다.
        (115레벨 강화석은 공식 상자 확률표로만 나와 한 달에 몇 개뿐이다. 기준 조건에서는 먼저 오는 무기가 다 쓴다)"""
        off = {"key": "A", "vars": [{"var": "성장 시스템 활성", "target": "weapon115", "value": "N"}]}
        for cond, k in ((_cond(self.book, "C01"), "weapon115_t@1"), (off, "armor115_t@1")):
            got = [sum(t[4] for t in _sample(self.book, cond, i)[1]["tx"] if t[1] == 1 and t[2] == k and
                       t[3] == self.items[ELIXIR]) for i in range(3)]
            self.assertGreater(sum(got), 0, k)                       # 비약이 실제로 결제된 원장 행


class D3SupplyShown(Base):
    """D3: 교환·상자·채광으로 얻는 재료가 화면·보고서에서 공급 0으로 보인다."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import tempfile
        from growthsim.web import app as A
        cls.tmp = tempfile.TemporaryDirectory()
        cls.api = A.App(cls.tmp.name, workers=1).econ
        cls.ov = cls.api.overview("ex-heroes_kr")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_converted_items_have_sources(self):
        by = {i["name"]: i for i in self.ov["items"]}
        T = self.book[0]
        for nm in ("봉인의 힘: 파편", "AP", "여명의 광석", "여명의 가죽", "여명의 옷감", "뉴에라의 강화석"):
            want = len({ln["conv"] for ln in T["conv_lines"] if ln["item"] == self.items[nm] and ln["side"] != "in"})
            self.assertGreater(want, 0, nm)
            self.assertGreaterEqual(by[nm]["sources"], want, nm)

    def test_overview_lists_conversions_and_draws(self):
        cv = {c["key"]: c for c in self.ov["conversions"]}
        self.assertEqual(set(cv), {c["key"] for c in self.book[0]["conversions"]})
        self.assertEqual([(x["item"], x["qty"]) for x in cv["shop_shard"]["outputs"]], [(SHARD, 15)])   # 공식 G100
        red = next(c for c in self.ov["contents"] if c["key"] == "redmoon")
        mine = next(r for r in red["rewards"] if r["rule"].endswith("/mining"))
        self.assertEqual(len(mine["draws"]), 9)                                                  # 공식 PR23 9개 결과


class D5Growth(Base):
    """D5: 확보한 공식 레시피(연마·승급·제작·주입)가 실행에도 자료 상태에도 없다."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conn, cls.rev = _db()
        cls.status = json.loads(STATUS_FILE.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_every_recipe_has_a_status_row(self):
        want = {r for (r,) in self.conn.execute("SELECT recipe_id FROM master_recipes")}
        got = {r["key"] for r in self.status["rows"] if r["area"] == "레시피"}
        self.assertEqual(got, want)

    def test_official_recipe_costs_are_growth_stages(self):
        """수량이 모두 공식으로 확인된 연마·승급 레시피는 성장 단계 비용으로 들어가고 DB 수량과 같다."""
        T = self.book[0]
        by = {}
        for c in T["costs"]:
            by.setdefault((c["growth"], c["stage"]), {})[c["item"]] = c["qty"]
        ref = {s["note"].split("[")[-1].rstrip("]"): (s["target"], s["stage"]) for s in T["growth_stages"]
               if "[polish_cost:" in (s.get("note") or "") or "[upgrade:" in (s.get("note") or "")}
        n = 0
        for rid, in self.conn.execute("SELECT recipe_id FROM master_recipes WHERE status='OFFICIAL' AND kind IN "
                                      "('polish_cost','upgrade')"):
            want = {}
            # 앞 단계 장비(초급→중급 …)는 앞 단계를 마친 것으로 충족되므로 재화 비용이 아니다
            for i, q in self.conn.execute("SELECT l.item_id, l.qty FROM recipe_lines l JOIN master_items i USING(rev_id, item_id) "
                                          "WHERE l.recipe_id=? AND l.qty>0 AND i.kind<>'equipment' AND l.raw NOT LIKE '%선택 재료%'",
                                          (rid,)):
                want[i] = want.get(i, 0) + q
            self.assertEqual(by[ref[rid]], want, rid)
            n += 1
        self.assertEqual(n, 33 + 65)

    def test_growth_review_covers_requested_systems(self):
        got = {r["name"]: r for r in self.status["growth_review"]}
        for nm in ("무기 강화", "방어구 강화", "액세서리 강화", "장비 연마", "인챈트", "인챈트 복원", "정령 합성", "팔찌 보석",
                   "어빌리티", "전문기술 제작 및 장비 생산", "결사대", "아인라허", "파르홀른 원정단", "레벨별 보급 장비",
                   "영웅의 길 지원", "성장 이벤트", "장비 교체와 기존 투자 자산 처리"):
            self.assertIn(nm, got)
            self.assertTrue(got[nm]["reason"], nm)


class D6Assumptions(Base):
    """D6: 가정값을 엑셀·조건에서 바꾸고 기준값으로 되돌릴 수 없다. 낮음·높음 조건이 가정 표와 다르다."""

    def test_source_has_editable_assumption_table(self):
        rows = {r["key"]: r for r in self.book[0]["assumptions"]}
        self.assertGreaterEqual(len(rows), 15)
        for r in rows.values():
            for k in ("name", "base", "low", "high", "why"):
                self.assertTrue(str(r.get(k, "")) != "", (r["key"], k))

    def test_condition_changes_every_linked_cell(self):
        """레이드 하루 횟수 가정 1 → 2: 레이드 지급 한도가 모두 2가 되고 원본은 그대로다."""
        cond = {"key": "A", "vars": [{"var": "가정값", "target": "clear_per_day_raid", "value": "2"}]}
        p, _r, errs, _rec = _run(self.book, cond, days=1)
        self.assertEqual(errs, [])
        lim = {k: r["limit"]["count"] for k, r in p["reward_rules"].items() if k.startswith(("R/raid115", "R/raid110"))}
        self.assertGreater(len(lim), 9)
        self.assertEqual(set(lim.values()), {2})
        p0 = _run(self.book, {"key": "B", "vars": []}, days=1)[0]
        self.assertEqual(p0["reward_rules"]["R/raid115_1/gold"]["limit"]["count"], 1)

    def test_low_and_high_cover_all_runnable_assumptions(self):
        rows = [r for r in self.book[0]["assumptions"] if r.get("editable") is not False]
        for key, col in (("C20", "low"), ("C21", "high")):
            got = {v["target"]: str(v["value"]) for v in _cond(self.book, key)["vars"] if v["var"] == "가정값"}
            want = {r["key"] for r in rows if str(r[col]) != str(r["base"])}
            self.assertEqual(set(got), want, key)

    def _edit(self, key, value):
        try:
            import openpyxl
        except ImportError:
            self.fail("openpyxl 필요(python -m pip install -r tests/requirements.txt)")
        wb = openpyxl.load_workbook(io.BytesIO((ROOT / "packs" / "workbook" / BOOK).read_bytes()))
        ws = wb["가정값"]
        hdr = {c.value: c.column for c in ws[4] if c.value}
        row = next(r for r in range(5, ws.max_row + 1) if ws.cell(r, hdr["가정 키"]).value == key)
        ws.cell(row, hdr["적용값"]).value = value
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    def test_excel_edit_changes_run_and_blank_restores(self):
        from growthsim import wbrun
        from growthsim.workbook import compile_book
        combat = self.book[1]

        def gold_stock(data):
            r = compile_book(data, combat)
            self.assertEqual(r["errors"], [])
            return r["pack"].get("start_stock", {}).get(GOLD, 0)
        self.assertEqual(gold_stock(self._edit("start_gold", 777)), 777)
        self.assertEqual(gold_stock(self._edit("start_gold", None)), 300000)
        bad = compile_book(self._edit("clear_per_day_raid", "많이"), combat)
        self.assertTrue(bad["errors"])                         # 잘못 적은 값은 조용히 무시하지 않는다
        self.assertEqual(wbrun.read_info(self._edit("start_gold", 1))["game"], "heroes_kr")

    def test_multiplier_applies_on_top_of_assumption(self):
        """가정값(수량)과 지급 배율을 함께 쓰면 배율은 바뀐 가정값에 곱한다. 순서와 무관하다."""
        a = {"var": "가정값", "target": "seal_daily_qty", "value": "10"}
        b = {"var": "지급 배율", "target": self.items["용사의 인장"], "value": "2"}
        for vs in ([a, b], [b, a]):
            p, _r, errs, _rec = _run(self.book, {"key": "X", "vars": vs}, days=1)
            self.assertEqual(errs, [])
            r = p["reward_rules"]["R/seal_battle"]
            self.assertEqual((r["grant"][self.items["용사의 인장"]], r["limit"]["count"]), (20, 2))

    def test_unknown_assumption_and_double_edit_are_errors(self):
        from growthsim import econ as E
        T, combat, _e, run = self.book
        for vs in ([{"var": "가정값", "target": "nope", "value": "1"}],
                   [{"var": "가정값", "target": "start_gold", "value": "1"}, {"var": "초기 보유", "target": GOLD, "value": "2"}]):
            self.assertTrue(E.build(T, combat, {"key": "E", "vars": vs}, run)[2])


class D7Official(unittest.TestCase):
    """D7: 공식 검산 모드가 없다. 공식 값만으로 계산되는 것과 보류를 나눠 보인다."""

    @classmethod
    def setUpClass(cls):
        cls.conn, cls.rev = _db()
        cls.doc = json.loads(STATUS_FILE.read_text(encoding="utf-8"))["official"]

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_official_check_uses_official_values_only(self):
        rows = self.doc["stages"]
        n, blank = self.conn.execute(
            "SELECT COUNT(*), SUM(NOT EXISTS(SELECT 1 FROM cost_lines l WHERE l.rev_id=a.rev_id AND l.action_id=a.action_id "
            "AND l.status='OFFICIAL' AND l.qty>0)) FROM growth_actions a WHERE in_window=1").fetchone()
        self.assertEqual((n, blank), (286, 10))
        self.assertEqual((len(rows), sum(1 for x in rows if x["hold"])), (n, blank))   # 빈칸은 0이 아니라 보류
        r = next(x for x in rows if x["action"] == "acc:115:19")
        pct = self.conn.execute("SELECT success_rate_pct FROM master_enhance_curves WHERE family='accessory' AND "
                                "band='115레벨' AND stage_from=19 AND status='OFFICIAL'").fetchone()[0]
        self.assertAlmostEqual(r["tries"], 100 / float(pct), places=4)
        gold = self.conn.execute("SELECT qty FROM cost_lines l JOIN master_items i USING(rev_id,item_id) WHERE "
                                 "action_id='acc:115:19' AND i.name='골드'").fetchone()[0]
        self.assertAlmostEqual(r["expected"]["골드"], gold * 100 / float(pct), places=2)

    def test_time_based_results_are_held(self):
        self.assertTrue(self.doc["held"])
        self.assertTrue(all(h["reason"] and h["need"] for h in self.doc["held"]))
        self.assertTrue((ROOT / "packs" / "workbook" / "heroes_kr_official_47.xlsx").exists())


class D8Loot(Base):
    """D8: 수량·확률 미확인 전리품 486줄을 볼 수도, 가정 입력으로 쓸 수도 없다."""

    def test_all_486_lines_are_listed(self):
        conn, _rev = _db()
        want = conn.execute("SELECT COUNT(*) FROM reward_lines l JOIN reward_rules r USING(rev_id,rule_id) WHERE "
                            "r.kind IN ('battle_loot','loot_list') AND r.status='OFFICIAL'").fetchone()[0]
        conn.close()
        self.assertEqual(want, 486)
        d = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        rows = [r for r in d["rows"] if r["area"] == "전리품"]
        self.assertEqual(len(rows), 486)
        self.assertTrue(all(r["reason"] and r["need"] for r in rows if not r["runnable"]))

    def test_loot_assumption_makes_real_transactions(self):
        ln = next(r for r in self.book[0]["loot"] if r["content"] == "raid115_1" and r.get("qty") is None)
        cond = {"key": "L", "vars": [{"var": "전리품 가정", "target": "raid115_1", "item": ln["item"], "value": "3@1"}]}
        _p, rec = _sample(self.book, cond, 0)
        n = rec["suc"].get("raid115_1", 0)
        got = sum(x[4] for x in rec["tx"] if x[3] == ln["item"] and x[1] == 0)
        self.assertGreater(n, 0)
        self.assertEqual(got, 3 * n)
        _p, rec0 = _sample(self.book, {"key": "B", "vars": []}, 0)
        self.assertEqual([x for x in rec0["tx"] if x[3] == ln["item"]], [])      # 입력 전에는 지급하지 않는다


class D8LootShown(unittest.TestCase):
    """D8b: 한 조건에서만 생기는 품목(전리품 가정)도 결과·원장·엑셀·CSV에 이름과 수량이 나온다."""

    def test_item_of_one_condition_is_visible_everywhere(self):
        import tempfile
        from growthsim.web.app import App
        from growthsim.xlsx import read_book
        from test_heroes47 import wait
        with tempfile.TemporaryDirectory() as d:
            api = App(d, workers=1).econ
            ov = api.overview("ex-heroes_kr")
            have = {i["key"] for i in ov["items"]}
            ln = next(x for x in ov["loot"] if x["content"] == "raid115_1" and x["item"] not in have)
            j = api.run({"source": "ex-heroes_kr", "run": {"samples": 1, "days": 3}, "conditions": [
                {"key": "B", "name": "기준", "vars": []},
                {"key": "L", "name": "전리품", "vars": [{"var": "전리품 가정", "target": "raid115_1", "item": ln["item"],
                                                     "value": "2@1"}]}]})["job"]
            self.assertEqual(wait(api, j)["state"], "done")
            led = api.ledger(j, "L", 0, ln["item"])
            got = sum(r["in"] or 0 for r in led["rows"])
            self.assertGreater(got, 0)
            r = api.result(j, ln["item"])
            self.assertEqual((r["item_name"], {x["key"]: x["prod"] for x in r["rows"]}), (ln["name"], {"B": 0, "L": got}))
            self.assertIn(ln["item"], {i["key"] for i in r["items"]})
            self.assertEqual(api.ledger(j, "B", 0, ln["item"])["rows"], [])
            self.assertIn(ln["name"], api.export_csv(j, "results", ln["item"])[0])
            info = read_book(api.export_xlsx(j)[0]).sheets["실행정보"]
            cells = [str(info.get(a, 1).value) for a in range(1, 8) if info.get(a, 1)]
            self.assertTrue(any(ln["name"] in c for c in cells))


class D9Roadmap(Base):
    def test_source_roadmap_covers_90_to_115(self):
        lv = [str(r.get("level")) for r in self.book[0]["roadmap"]]
        for x in ("90", "100", "105", "110", "115"):
            self.assertTrue(any(x in y for y in lv), (x, lv))

    def test_planner_roadmap_separates_supply_and_sink(self):
        from growthsim.xlsx import read_book
        b = read_book((ROOT / "packs" / "workbook" / "heroes_kr_47_planner.xlsx").read_bytes())
        sh = b.sheets["02 콘텐츠 로드맵"]
        cells = [[(sh.get(r, c).value if sh.get(r, c) else None) for c in range(0, 16)] for r in range(1, 12)]
        hdr = next(r for r in cells if "주요 공급 재화" in r)
        self.assertIn("주요 소비 재화", hdr)
        i = hdr.index("주요 소비 재화")
        body = cells[cells.index(hdr) + 1:]
        self.assertGreater(len({r[i] for r in body if r[i]}), 1)       # 모든 행에 같은 문구를 넣지 않는다


if __name__ == "__main__":
    unittest.main()
