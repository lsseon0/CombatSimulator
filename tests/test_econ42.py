"""42차 재현 시험: 경제 실험 결과의 신뢰성(지시서 docs/42-econ-trust/CLAUDE-42.md).

각 시험은 2942e77(시작판)에서 틀린 수량·판정·상태가 나오는 것을 확인한 뒤 고쳤다(수정 전 실패 기록:
docs/42-econ-trust/before.txt). 기대값은 손계산 상수이거나 이 파일이 원장(tx)을 직접 더한 값이다.
"""
import copy
import unittest
from collections import Counter

from growthsim import econ, wbrun
from growthsim.workbook import compile_rows
from tests.econ41_support import econ_source, hand_pack, hand_tables
from tests.econ42_support import edited_bytes, gem41_bytes

HAND_RUN = {"minutes": 60, "samples": 1, "cohorts": ["novice_25"], "orders": ["gear_first"], "seed": 1}


def totals(tx, item, t=None):
    p = c = 0
    for (tt, k, src, cur, q, a, cy) in tx:
        if cur != item or (t is not None and tt > t + 1e-9):
            continue
        if k == 0:
            p += q
        else:
            c += q
    return p, c, p - c


def hand_run(T, c, vars_=(), minutes=60):
    pack, r, errs, _ = econ.build(T, c, {"key": "H", "vars": list(vars_)}, dict(HAND_RUN, minutes=minutes))
    return pack, errs, (wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0) if pack else None)


def two_systems(qty=5, cost=8, systems=("buy", "buy2")):
    """독립 성장 두 개(각 1단계, 0분, 골드 cost). 10분마다 골드 qty."""
    T, c = hand_tables(minutes=10, stages=((1, 0, cost),), tick_qty=qty)
    T["growth_systems"].append(dict(T["growth_systems"][0], key="buy2", name="구매2", inv_order=2))
    T["growth_targets"].append({"key": "slot2", "order": 2, "system": "buy2", "name": "구매 슬롯2", "start": 0, "max": 1})
    T["growth_stages"].append({"target": "slot2", "stage": 1, "minutes": 0})
    T["costs"].append({"growth": "slot2", "stage": 1, "item": "hanner", "qty": cost})
    for s in T["growth_systems"]:
        s["enabled"] = s["key"] in systems
    return T, c


class R1Conditions(unittest.TestCase):
    """1절: 실험에 실제 적용된 조건."""

    def test_limit_and_qty_order_independent(self):
        T, c = hand_tables()
        a = [{"var": "지급 한도", "target": "R/tick", "value": "2"},
             {"var": "지급 수량", "target": "R/tick", "item": "hanner", "value": "30"}]
        for vs in (a, list(reversed(a))):
            pack, errs, rec = hand_run(T, c, vs)
            self.assertEqual(errs, [])
            self.assertEqual(totals(rec["tx"], "hanner", 60), (60, 45, 15), vs[0]["var"])

    def test_same_field_conflict_blocked(self):
        T, c = hand_tables()
        vs = [{"var": "지급 수량", "target": "R/tick", "item": "hanner", "value": "30"},
              {"var": "지급 수량", "target": "R/tick", "item": "hanner", "value": "20"}]
        pack, errs, rec = hand_run(T, c, vs)
        self.assertIsNone(pack, "같은 칸을 두 번 바꾸면 실행 전에 막는다(나중 값으로 덮어쓰지 않는다)")
        self.assertTrue(any("충돌" in e["message"] for e in errs))

    def test_absolute_and_multiplier_ambiguous_blocked(self):
        T, c = hand_tables()
        vs = [{"var": "단계 비용", "target": "slot", "stage": 1, "item": "hanner", "value": "20"},
              {"var": "비용 배율", "target": "slot", "value": "2"}]
        pack, errs, rec = hand_run(T, c, vs)
        self.assertIsNone(pack)
        self.assertTrue(any("배율" in e["message"] and "절대" in e["message"] for e in errs))

    def test_meaningless_change_reported(self):
        T, c = hand_tables()
        res = econ.resolve(T, {"key": "H", "vars": [{"var": "지급 수량", "target": "R/tick", "item": "hanner",
                                                      "value": "10"}]}) if hasattr(econ, "resolve") else None
        warns = (res or {}).get("warnings") or []
        self.assertTrue(any("바뀌지 않" in w["message"] for w in warns), "현재 값과 같은 변경은 알린다")

    def test_sheet_typo_condition_key(self):
        r = wbrun.compile_source(edited_bytes([("실험변수", "A5", "TYPO")]))
        cells = [(e.get("sheet"), e.get("cell")) for e in r["errors"]]
        self.assertIn(("실험변수", "A5"), cells, "없는 조건 키의 변수는 행·열과 함께 오류")
        self.assertTrue(any(e.get("fix") for e in r["errors"] if e.get("cell") == "A5"))

    def test_sheet_duplicate_condition_key(self):
        r = wbrun.compile_source(edited_bytes([("실험조건", "A18", "E01")]))
        cells = [(e.get("sheet"), e.get("cell")) for e in r["errors"]]
        self.assertIn(("실험조건", "A18"), cells, "중복 조건 키는 덮어쓰지 않고 오류")

    def test_sheet_empty_target(self):
        b = edited_bytes([("실험변수", "D46", None)]) if False else None  # 아래에서 행을 찾는다
        from openpyxl import load_workbook
        import io
        wb = load_workbook(io.BytesIO(edited_bytes([])))
        ws = wb["실험변수"]
        row = next(r for r in range(5, ws.max_row + 1) if ws.cell(r, 3).value == "비용 배율")
        b = edited_bytes([("실험변수", f"D{row}", None)])
        r = wbrun.compile_source(b)
        self.assertIn(("실험변수", f"D{row}"), [(e.get("sheet"), e.get("cell")) for e in r["errors"]],
                      "대상이 비면 전체에 적용하지 않고 오류")

    def test_stage_without_cost_not_free(self):
        T, c = hand_tables()
        T["growth_targets"][0]["max"] = 4
        res = compile_rows(T, c)
        self.assertIsNone(res["pack"], "정의·비용 없는 4단계를 무료로 결제하지 않는다")
        self.assertTrue(any("4" in e["message"] for e in res["errors"]))

    def test_explicit_free_stage_allowed(self):
        T, c = hand_tables()
        T["growth_targets"][0]["max"] = 4
        T["growth_stages"].append({"target": "slot", "stage": 4, "minutes": 60, "free": True})
        res = compile_rows(T, c)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["pack"]["investments"]["slot@4"]["cost"], {})

    def test_gem41_baseline_has_no_new_spend(self):
        data = gem41_bytes()
        res = wbrun.compile_source(data)
        combat = wbrun.combat_for(res["info"])
        from growthsim.workbook import source_tables
        T = source_tables(data, combat)
        conds = {x["key"]: x for x in econ.list_conditions(res["economy"])}
        run = dict(econ.run_config(res["economy"]), samples=1, cohorts=["novice_25"], orders=["gear_first"])
        pack, r, errs, _ = econ.build(T, combat, conds["E01"], run)
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 4101, 0)
        ring = [x for x in rec["tx"] if x[1] == 1 and str(x[2]).startswith("ring@")]
        self.assertEqual(ring, [], "기준 조건(추가 성장 없음)은 연마를 결제하지 않는다")
        self.assertTrue(any(x[3] == "gem41" and x[1] == 0 for x in rec["tx"]), "공급 규칙은 그대로")
        cmp_ = dict(conds["E01"], key="P1", growth="selected", systems=["polish"])
        pack2, r2, errs2, _ = econ.build(T, combat, cmp_, run)
        self.assertEqual(errs2, [])
        rec2 = wbrun.run_sample(pack2, "novice_25", "gear_first", 4101, 0)
        ring2 = [(x[0], x[3], x[4]) for x in rec2["tx"] if x[1] == 1 and str(x[2]).startswith("ring@")]
        self.assertEqual(sum(q for _t, _c, q in ring2), 4, "연마를 켠 비교 조건만 2단계 × 보석 2개를 낸다")
        old = [x for x in rec["tx"] if x[1] == 1 and not str(x[2]).startswith("ring@")]
        self.assertTrue(old, "기존 단발 성장 소비는 유지")

    def test_per_condition_sample_override_counts(self):
        import tempfile
        import shutil
        from growthsim.web.app import App
        d = tempfile.mkdtemp(prefix="e42-")
        try:
            api = App(d, workers=1).econ
            p = api.plan({"source": "ex-economy", "mode": "list", "run": {"samples": 1},
                          "conditions": [{"key": "U1", "vars": [{"var": "플레이어 유형", "value": "novice_25"},
                                                                {"var": "조작 순서", "value": "gear_first"}]}]})
            self.assertEqual(p["total"], 1, "조건별 표본 구성이 실제 실행 수")
        finally:
            shutil.rmtree(d, ignore_errors=True)


class R1More(unittest.TestCase):
    """1절 보강: 차등 지급 거부, 옛 파일 호환, 일부 품목 누락 경고, 변경 전→후."""

    def test_graduated_rule_qty_rejected(self):
        T, c = hand_tables()
        T["rewards"][0]["rule_extra"] = {"sequence": [{"hanner": 20}, {"hanner": 10}], "then": {"hanner": 5}}
        for v in ({"var": "지급 수량", "target": "R/tick", "item": "hanner", "value": "30"},
                  {"var": "지급 한도", "target": "R/tick", "value": "2"}):
            pack, errs, rec = hand_run(T, c, [v])
            self.assertIsNone(pack, v["var"])
            self.assertTrue(any("차등" in e["message"] for e in errs), errs)
        pack, errs, rec = hand_run(T, c, [])
        self.assertEqual(errs, [])
        self.assertEqual(totals(rec["tx"], "hanner", 30)[0], 35, "기존 차등 지급(20·10·5)은 그대로")

    def test_old_file_without_growth_columns(self):
        from openpyxl import load_workbook
        import io
        wb = load_workbook(io.BytesIO(edited_bytes([])))
        ws = wb["실험조건"]
        hdr = next(r for r in range(1, 6) if any(ws.cell(r, c).value == "조건 키" for c in range(1, 12)))
        cols = [c for c in range(1, ws.max_column + 1) if ws.cell(hdr, c).value in ("추가 성장", "선택 성장")]
        self.assertEqual(len(cols), 2)
        for c in sorted(cols, reverse=True):
            ws.delete_cols(c)
        buf = io.BytesIO()
        wb.save(buf)
        r = wbrun.compile_source(buf.getvalue())
        self.assertEqual(r["errors"], [])
        conds = econ.list_conditions(r["economy"])
        self.assertEqual(len(conds), 14)
        self.assertTrue(all(x["growth"] == "source" for x in conds), "열이 없는 옛 파일 = 원본의 활성 설정")

    def test_partial_cost_warning(self):
        T, c = hand_tables(stages=((1, 0, 5), (2, 0, 5), (3, 0, 5)))
        T["rewards"].append(dict(T["rewards"][0], item="ap", qty=1))
        for s in (1, 3):
            T["costs"].append({"growth": "slot", "stage": s, "item": "ap", "qty": 1})
        res = compile_rows(T, c)
        self.assertEqual(res["errors"], [])
        self.assertTrue(any("일부 품목" in w["message"] and "slot@2" in w["message"] for w in res["warnings"]))

    def test_changes_before_after_and_active(self):
        T, c = hand_tables()
        r = econ.resolve(T, {"key": "H", "growth": "none",
                             "vars": [{"var": "지급 수량", "target": "R/tick", "item": "hanner", "value": "30"}]})
        self.assertEqual(r["errors"], [])
        ch = next(x for x in r["changes"] if x["var"] == "지급 수량")
        self.assertEqual((ch["before"], ch["after"]), (10, 30))
        self.assertEqual(r["active"], [], "추가 성장 없음 → 실제 활성 성장 목록이 비어 있다")

    def test_empty_target_not_all(self):
        T, c = hand_tables()
        r = econ.resolve(T, {"vars": [{"var": "비용 배율", "value": "2"}]})
        self.assertTrue(any("대상이 비어" in e["message"] for e in r["errors"]))


class R2Scope(unittest.TestCase):
    """2절: 시각·원장·회차 범위."""

    def test_e05_60min_no_future_tx(self):
        data, res, combat, T = econ_source()
        conds = {x["key"]: x for x in econ.list_conditions(res["economy"])}
        c = dict(conds["E05"], vars=conds["E05"]["vars"] + [{"var": "플레이 시간", "value": "60"}])
        run = dict(econ.run_config(res["economy"]), samples=1, cohorts=["novice_25"], orders=["gear_first"])
        pack, r, errs, _ = econ.build(T, combat, c, run)
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 4101, 0)
        self.assertLessEqual(max(x[0] for x in rec["tx"]), 60.0, "종료 뒤에 끝난 활동의 거래는 보고 원장에 없다")
        self.assertEqual(totals(rec["tx"], "hanner"), (10, 10, 0))
        self.assertEqual(rec["bal"].get("hanner", 0), 0)

    def test_hand_end_15(self):
        pack = hand_pack(minutes=15, stages=((1, 20, 15),))
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        self.assertEqual(totals(rec["tx"], "hanner"), (10, 0, 10))
        self.assertEqual(rec["bal"]["hanner"], 10)

    def test_ended_condition_not_filled(self):
        a = hand_pack(minutes=30)
        b = hand_pack(minutes=60)
        ra = wbrun.run_sample(a, "novice_25", "gear_first", 1, 0)
        rb = wbrun.run_sample(b, "novice_25", "gear_first", 1, 0)
        s = econ.summarize({"A": [ra], "B": [rb]}, {"A": a, "B": b}, "hanner", [30, 60])
        self.assertTrue(s["A"][1].get("ended"), "30분 조건의 60분 값은 「관측 종료」")
        self.assertIsNone(s["A"][1]["prod"])
        self.assertEqual(s["B"][1]["prod"], 60)

    def test_identity_detects_tamper(self):
        pack = hand_pack()
        rec = {"tx": [[10.0, 0, "R/tick", "hanner", 10, "guard_sword", 1]], "bal": {"hanner": 4}, "open": {}}
        ident = econ.identity(pack, rec)
        self.assertTrue(any(d.get("ok") is False for d in ident.values()), "기말 4 변조를 잡는다")

    def test_expiry_is_not_growth_consumption(self):
        pack = hand_pack(cycles=2, minutes=15, stages=((1, 0, 5),), carry_item="초기화")
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        f = econ.flow({"H": [rec]}, {"H": pack}, "hanner", [15])["H"][0]
        self.assertEqual((f["cum_prod"], f["cum_cons"], f.get("cum_expired"), f["stock"]), (10, 5, 5, 0))
        s = econ.summarize({"H": [rec]}, {"H": pack}, "hanner", [15])["H"][0]
        self.assertEqual((s["cons_total"], s["expired"], s["stock"]["mean"]), (5, 5, 0))

    def test_cycle_reset_stage_history(self):
        pack = hand_pack(cycles=2, minutes=60, stages=((1, 0, 5),), carry_growth="reset", carry_item="초기화")
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        g = econ.growth_summary({"H": [rec]}, {"H": pack}, [15, 20])["H"]
        at = {r["t"]: r for r in g}
        self.assertEqual(at[15.0]["avg_stage"], 0, "10분 전환 뒤 15분에는 0단계")
        self.assertEqual(at[20.0]["avg_stage"], 1)
        self.assertEqual(at[20.0].get("paid_count"), 2, "누적 결제 횟수는 단계와 다르다")

    def test_roadmap_cycle_not_entered(self):
        pack = hand_pack(minutes=60)
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        rm = econ.roadmap({"H": [rec]}, {"H": pack}, ["hanner"], [30, 60], cycle=2)["H"]
        self.assertEqual(rm[0].get("n_obs", 1), 0, "2회차에 들어가지 않은 표본은 관측 수 0(미진입)")
        self.assertIsNone(rm[0]["contents"])

    def test_roadmap_targets_not_merged(self):
        T, c = two_systems(qty=10, cost=5, systems=("buy", "buy2"))
        T["growth_targets"][1]["system"] = "buy"     # 같은 시스템의 다른 대상
        T["growth_systems"] = T["growth_systems"][:1]
        T["growth_systems"][0]["enabled"] = True
        pack = compile_rows(T, c)["pack"]
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        rm = econ.roadmap({"H": [rec]}, {"H": pack}, ["hanner"], [10])["H"]
        self.assertEqual(len(rm[0].get("targets", rm[0]["systems"])), 2)
        self.assertIn("met_share", next(iter(rm[0].get("targets", rm[0]["systems"]).values())))

    def test_engine_balance_equals_ledger(self):
        data, res, combat, T = econ_source()
        conds = {x["key"]: x for x in econ.list_conditions(res["economy"])}
        run = dict(econ.run_config(res["economy"]), samples=1)
        pack, r, errs, _ = econ.build(T, combat, conds["E05"], run)
        bad = 0
        for co in run["cohorts"]:
            for o in run["orders"]:
                rec = wbrun.run_sample(pack, co, o, 4101, 0)
                led = Counter()
                for (t, k, src, cur, q, a, cy) in rec["tx"]:
                    if t <= run["minutes"] + 1e-9:    # 관측 시각(종료) 이하 거래만
                        led[cur] += q if k == 0 else -q
                bad += any(led.get(k, 0) != v for k, v in rec["bal"].items()) or \
                    any(rec["bal"].get(k, 0) != v for k, v in led.items())
        self.assertEqual(bad, 0, "엔진 기말 = 종료 시각까지의 보고 원장 합")


class R2More(unittest.TestCase):
    """2절 보강: 소비처 단계 드릴, 원장 감사."""

    def test_sink_stage_e05_150(self):
        data, res, combat, T = econ_source()
        conds = {x["key"]: x for x in econ.list_conditions(res["economy"])}
        run = dict(econ.run_config(res["economy"]), samples=1)
        pack, r, errs, _ = econ.build(T, combat, conds["E05"], run)
        recs = [econ.trim(wbrun.run_sample(pack, co, o, 4101, 0), co, o, 0)
                for co in run["cohorts"] for o in run["orders"]]
        self.assertEqual(len(recs), 8)
        iid = next(k for k, v in pack["investments"].items() if v.get("name") == "주무기 +1")
        d = econ.sink_stage(recs, pack, iid, "hanner", 150)
        hand = sum(q for rec in recs for (t, k, src, cur, q, a, cy) in rec["tx"]
                   if k == 1 and src == iid and cur == "hanner" and t <= 150)
        self.assertEqual((d["total"], d["n"]), (hand, 8))
        self.assertEqual((d["total"], d["mean"]), (12, 1.5), "12 ÷ 8 = 1.50(미결제 표본도 분모)")
        for x in d["rows"]:
            self.assertTrue(all(t["t"] <= 150 for t in x["tx"]), "선택 시각 뒤 결제(249분 +2·425분)를 섞지 않는다")

    def test_audit_detects_problems(self):
        pack = hand_pack(stages=((1, 0, 5),))
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        self.assertEqual(econ.audit(pack, rec), [], "정상 원장은 문제 없음")
        cases = {}
        neg = copy.deepcopy(rec)
        neg["tx"].insert(0, [1.0, 1, "slot@1", "hanner", 5, "guard_sword", 1])
        cases["negative"] = neg
        part = copy.deepcopy(rec)
        for x in part["tx"]:
            if x[2] == "slot@1":
                x[4] = 3
        cases["partial"] = part
        dup = copy.deepcopy(rec)
        pay = next(x for x in dup["tx"] if x[2] == "slot@1")
        dup["tx"].append([pay[0] + 30, 1, "slot@1", "hanner", 5, pay[5], pay[6]])
        cases["duplicate"] = dup
        miss = copy.deepcopy(rec)
        miss["tx"] = [x for x in miss["tx"] if x[2] != "slot@1"]
        cases["missing"] = miss
        for typ, r2 in cases.items():
            self.assertIn(typ, {p["type"] for p in econ.audit(pack, r2)}, typ)


class R3Shortage(unittest.TestCase):
    """3절: 부족량 = max(0, 열린 다음 단계 비용 합 − 잔고)."""

    def _short(self, T, c, t=10):
        pack = compile_rows(T, c)["pack"]
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        return pack, rec

    def test_sum_then_subtract_once(self):
        T, c = two_systems(qty=5, cost=8)
        pack, rec = self._short(T, c)
        self.assertEqual(totals(rec["tx"], "hanner", 10)[2], 5)
        x = econ.summarize({"H": [rec]}, {"H": pack}, "hanner", [10])["H"][0]
        self.assertEqual(x.get("short_open_mean", x["short_mean"]), 11)

    def test_ten_and_two_fifteens(self):
        T, c = two_systems(qty=10, cost=15)
        pack, rec = self._short(T, c)
        x = econ.summarize({"H": [rec]}, {"H": pack}, "hanner", [10])["H"][0]
        self.assertEqual(x.get("short_open_mean", x["short_mean"]), 20)
        T, c = two_systems(qty=10, cost=15, systems=("buy",))
        pack, rec = self._short(T, c)
        x = econ.summarize({"H": [rec]}, {"H": pack}, "hanner", [10])["H"][0]
        self.assertEqual(x.get("short_open_mean", x["short_mean"]), 5)

    def test_population_vs_holders(self):
        T, c = two_systems(qty=5, cost=8)
        pack, rec = self._short(T, c)
        closed = copy.deepcopy(rec)
        closed["gtr"] = [[a, iid, None, None, None] for (a, iid, *_r) in closed["gtr"]]
        x = econ.summarize({"H": [rec, closed]}, {"H": pack}, "hanner", [10])["H"][0]
        self.assertEqual(x.get("short_all_mean"), 5.5)
        self.assertEqual(x.get("short_all_rate"), 0.5)
        self.assertEqual(x.get("short_open_mean"), 11)
        self.assertEqual(x.get("short_open_rate"), 1.0)
        self.assertEqual((x.get("short_open_den"), x.get("short_all_den")), (1, 2))


class R4Export(unittest.TestCase):
    def test_export_all_items(self):
        import io
        import shutil
        import tempfile
        import time
        import zipfile
        from growthsim.web.app import App
        d = tempfile.mkdtemp(prefix="e42x-")
        try:
            api = App(d, workers=1).econ
            j = api.run({"source": "ex-economy", "keys": ["E05"],
                         "run": {"samples": 1, "cohorts": ["novice_25"], "orders": ["gear_first"]}})
            t0 = time.time()
            while api.job(j["job"])["state"] == "running" and time.time() - t0 < 300:
                time.sleep(0.2)
            data, name = api.export_xlsx(j["job"])
            z = zipfile.ZipFile(io.BytesIO(data))
            wb = z.read("xl/workbook.xml").decode()
            doc = api._doc(j["job"])
            pack = doc["packs"]["E05"]
            items = [k for k, v in pack["currencies"].items() if v.get("kind") != "progress"]
            self.assertEqual(len(items), 12)
            for k in items:
                self.assertIn(pack["currencies"][k]["name"], wb, f"{k} 시트")
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
