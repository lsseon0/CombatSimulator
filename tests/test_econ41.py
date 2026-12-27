"""41차 경제 시뮬레이터 필수 시험 20종 + 수동 검산.

기대값은 손으로 정한 상수(수동 검산 60/45/15, 단계 비용표 3/5/8·1/2/3, 조합 수 18)이거나 원장(tx)을 이 파일에서
독립 집계한 값이다. 제품 함수 결과를 기대값으로 다시 쓰지 않는다(제품 함수 결과는 「실제 값」으로만 비교한다).
"""
import copy
import io
import json
import unittest
import zipfile
from datetime import datetime, timezone
from collections import Counter, defaultdict

from growthsim import econ, wbrun
from growthsim.content_policy import pack_sha
from growthsim.workbook import compile_rows, source_tables, write_source
from tests.econ41_support import ECON, EXP39, econ_source, hand_pack, hand_tables

NEW_SYSTEMS = ("weapon_enh", "skill_lv", "opt_grow")
# 지시서의 가설 비용표(손으로 옮긴 상수): 대상 → 단계 → {품목: 수량}
COST_TABLE = {
    "weapon": {1: {"hanner": 3, "ore": 1}, 2: {"hanner": 5, "ore": 2}, 3: {"hanner": 8, "ore": 3}},
    "main_skill": {2: {"hanner": 3, "ap": 1}, 3: {"hanner": 5, "ap": 2}, 4: {"hanner": 8, "ap": 3}},
    "gear_option": {1: {"hanner": 3, "grip_leather": 1}, 2: {"hanner": 5, "grip_leather": 2},
                    3: {"hanner": 8, "grip_leather": 3}},
}
STAGE_MIN = [60, 150, 240]  # 단계 순서별 성장 가능 시점(분)
RUN = {"samples": 2, "cohorts": ["novice_25", "expert_50"], "orders": ["gear_first", "choice_first"], "minutes": 420}


# ---------------------------------------------------------------- 독립 집계(제품 집계 함수를 쓰지 않는다)
def tx_totals(tx, item, t=None):
    prod = out = 0
    for (tt, k, src, cur, q, a, cy) in tx:
        if cur != item or (t is not None and tt > t + 1e-9):
            continue
        if k == 0:
            prod += q
        else:
            out += q
    return prod, out


def payments(tx):
    """지출 거래를 (출처, 캐릭터, 회차) → (시각 집합, 품목별 수량)으로 묶는다."""
    g = defaultdict(lambda: [set(), Counter()])
    for (t, k, src, cur, q, a, cy) in tx:
        if k == 1 and not src.startswith("@"):
            g[(src, a, cy)][0].add(t)
            g[(src, a, cy)][1][cur] += q
    return g


def new_src(src):
    return "@" in src and src.split("@")[0] in COST_TABLE and not src.startswith("@")


_CACHE = {}


def econ_batch():
    """E01·E02·E05·E07 네 조건을 같은 시드·같은 표본으로 한 번 실행(시험끼리 공유)."""
    if "batch" not in _CACHE:
        data, res, combat, T = econ_source()
        eco = res["economy"]
        conds = {c["key"]: c for c in econ.list_conditions(eco)}
        run = econ.run_config(eco, RUN)
        built, packs = {}, {}
        for k in ("E01", "E02", "E05", "E07"):
            pack, r, errs, _ = econ.build(T, combat, conds[k], run)
            assert not errs, errs
            built[k] = (pack, r)
            packs[k] = pack
        results = econ.run_all(built, workers=4)
        _CACHE["batch"] = dict(data=data, res=res, combat=combat, T=T, eco=eco, conds=conds, run=run,
                               built=built, packs=packs, results=results)
    return _CACHE["batch"]


class HandCalc(unittest.TestCase):
    """수동 검산: 시작 골드 0, 10분마다 +10, 20분마다 15골드 구매, 같은 시각은 생산 먼저."""

    @classmethod
    def setUpClass(cls):
        cls.pack = hand_pack()
        cls.rec = wbrun.run_sample(cls.pack, "novice_25", "gear_first", 1, 0)

    def test_hand_60min(self):
        prod, out = tx_totals(self.rec["tx"], "hanner", 60)
        self.assertEqual(prod, 60)
        self.assertEqual(out, 45)
        self.assertEqual(prod - out, 15)
        self.assertEqual(self.rec["bal"]["hanner"], 15)

    def test_production_before_purchase_same_minute(self):
        tx = self.rec["tx"]
        for t in (20.0, 40.0, 60.0):
            ks = [k for (tt, k, *_r) in tx if tt == t]
            self.assertEqual(ks, [0, 1], f"{t}분: 생산 → 구매 순서")

    def test_15_cumulative_and_interval(self):
        """시험 15: 누적·구간 값(구간 20분)."""
        f = econ.flow({"H": [self.rec]}, {"H": self.pack}, "hanner", [20, 40, 60])["H"]
        self.assertEqual([r["cum_prod"] for r in f], [20, 40, 60])
        self.assertEqual([r["cum_cons"] for r in f], [15, 30, 45])
        self.assertEqual([r["int_prod"] for r in f], [20, 20, 20])
        self.assertEqual([r["int_cons"] for r in f], [15, 15, 15])
        self.assertEqual([r["int_net"] for r in f], [5, 5, 5])
        self.assertEqual([r["stock"] for r in f], [5, 10, 15])


class Econ41(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.B = econ_batch()

    # 1
    def test_01_runs_without_goals(self):
        T = copy.deepcopy(self.B["T"])
        T["goals"], T["play_goals"] = [], []
        T["conditions"] = [c for c in T["conditions"] if c["owner"] not in ("goals", "play_goals")]
        pack, r, errs, _ = econ.build(T, self.B["combat"], self.B["conds"]["E05"], self.B["run"])
        self.assertEqual(errs, [])
        self.assertEqual(pack["goals"], {})
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 4101, 0)
        prod, out = tx_totals(rec["tx"], "hanner")
        self.assertGreater(prod, 0)
        self.assertGreater(out, 0)
        self.assertTrue(any(new_src(x[2]) for x in rec["tx"]), "목표 없이도 신규 성장 소비가 생긴다")

    # 2
    def test_02_goal_only_change_keeps_transactions(self):
        T = copy.deepcopy(self.B["T"])
        T["goals"] = T["goals"][:3]  # 관측 목표만 줄인다(행동 목표는 그대로)
        keep = {g["key"] for g in T["goals"]}
        T["conditions"] = [c for c in T["conditions"] if c["owner"] != "goals" or c["owner_key"] in keep]
        pack, r, errs, _ = econ.build(T, self.B["combat"], self.B["conds"]["E05"], self.B["run"])
        self.assertEqual(errs, [])
        self.assertNotEqual(set(pack["goals"]), set(self.B["packs"]["E05"]["goals"]))
        for i, (c, o) in enumerate([("novice_25", "gear_first"), ("expert_50", "choice_first")]):
            a = wbrun.run_sample(pack, c, o, 4101, 0)["tx"]
            b = wbrun.run_sample(self.B["packs"]["E05"], c, o, 4101, 0)["tx"]
            self.assertEqual(a, b)

    # 3
    def test_03_disabled_new_systems_keep_existing_economy(self):
        x39 = wbrun.compile_source(EXP39.read_bytes())["pack"]
        x39["policies"]["simulation_minutes"] = 420
        p1 = self.B["packs"]["E01"]
        self.assertEqual(set(p1["investments"]), set(x39["investments"]))
        for c, o in (("novice_25", "gear_first"), ("expert_50", "choice_first")):
            a = wbrun.run_sample(p1, c, o, 4101, 0)["tx"]
            b = wbrun.run_sample(x39, c, o, 4101, 0)["tx"]
            self.assertEqual(a, b, "새 시스템을 끄면 39차 확장판 경제와 거래가 같다")
        for rec in self.B["results"]["E01"]:
            self.assertFalse([x for x in rec["tx"] if new_src(x[2])], "꺼진 성장은 소비 0")

    # 4
    def test_04_new_growth_consumes(self):
        for k in ("E02", "E05", "E07"):
            spent = sum(x[4] for rec in self.B["results"][k] for x in rec["tx"] if x[1] == 1 and new_src(x[2]))
            self.assertGreater(spent, 0, k)
        e02 = {x[2].split("@")[0] for rec in self.B["results"]["E02"] for x in rec["tx"] if x[1] == 1 and new_src(x[2])}
        self.assertEqual(e02, {"weapon"}, "무기 강화만 켠 조건은 무기 강화만 소비")

    # 5
    def test_05_stage_cost_and_prerequisites(self):
        n = 0
        for rec in self.B["results"]["E05"]:
            pays = payments(rec["tx"])
            first_craft = {}
            for (src, a, cy), (ts, _q) in pays.items():
                if src == "t1_craft":
                    first_craft[a] = min(ts)
            paid_at = {}
            for (src, a, cy), (ts, q) in pays.items():
                if not new_src(src):
                    continue
                tgt, st = src.split("@")
                st = int(st)
                self.assertEqual(dict(q), COST_TABLE[tgt][st], src)
                t = min(ts)
                order = sorted(COST_TABLE[tgt]).index(st)
                self.assertGreaterEqual(t, STAGE_MIN[order], f"{src} 성장 가능 시점 이전 지급")
                if tgt in ("weapon", "gear_option"):
                    self.assertIn(a, first_craft, f"{src}: 첫 무기 제작 없이 지급")
                    self.assertGreaterEqual(t, first_craft[a])
                paid_at[(tgt, st, a)] = t
                n += 1
            for (tgt, st, a), t in paid_at.items():
                prev = st - 1
                if prev in COST_TABLE[tgt]:
                    self.assertIn((tgt, prev, a), paid_at, "이전 단계 없이 다음 단계")
                    self.assertLessEqual(paid_at[(tgt, prev, a)], t)
        self.assertGreater(n, 0)

    # 6
    def test_06_atomic_payment_no_negative_no_duplicate(self):
        for k, recs in self.B["results"].items():
            pack = self.B["packs"][k]
            for rec in recs:
                for (src, a, cy), (ts, q) in payments(rec["tx"]).items():
                    self.assertEqual(len(ts), 1, f"{src}: 한 번에 모두 지급")
                    if src in pack["investments"]:
                        self.assertEqual(dict(q), dict(pack["investments"][src]["cost"]), f"{src} 부분 지급")
                bal = Counter()
                for (t, kk, src, cur, qq, a, cy) in rec["tx"]:
                    bal[cur] += qq if kk == 0 else -qq
                    self.assertGreaterEqual(bal[cur], 0, f"{k} {src} {cur} 음수 재고")

    def test_06b_atomic_when_short(self):
        """비용 2품목 중 하나가 모자라면 아무것도 내지 않는다(손 구성: 10분마다 골드 10·가죽 1, 비용 골드 5 + 가죽 2).
        10분: 골드는 충분하지만 가죽 1 < 2 → 지급 없음. 20분: 가죽 2 → 골드 5·가죽 2를 한 번에."""
        T, c = hand_tables(minutes=30, stages=((1, 0, 5),))
        T["costs"].append({"growth": "slot", "stage": 1, "item": "grip_leather", "qty": 2})
        T["rewards"].append({"rule": "R/leather", "order": 2, "source": "content", "source_key": "tick",
                             "event": "success", "item": "grip_leather", "qty": 1})
        res = compile_rows(T, c)
        self.assertEqual(res["errors"], [])
        rec = wbrun.run_sample(res["pack"], "novice_25", "gear_first", 1, 0)
        out = [(x[0], x[3], x[4]) for x in rec["tx"] if x[1] == 1]
        self.assertEqual(out, [(20.0, "hanner", 5), (20.0, "grip_leather", 2)])
        self.assertEqual((rec["bal"]["hanner"], rec["bal"]["grip_leather"]), (25, 1))

    # 7
    def test_07_balance_identity(self):
        for k, recs in self.B["results"].items():
            for rec in recs:
                agg = defaultdict(Counter)
                for (t, kk, src, cur, q, a, cy) in rec["tx"]:
                    agg[cur]["in" if kk == 0 else "out"] += q
                for cur in set(agg) | set(rec["bal"]):
                    self.assertEqual(0 + agg[cur]["in"] - agg[cur]["out"], rec["bal"].get(cur, 0), f"{k} {cur}")
                ident = econ.identity(self.B["packs"][k], rec)
                for cur, d in ident.items():
                    self.assertEqual(d["opening"], 0)
                    self.assertEqual(d["opening"] + d["received"] + d["refund"] - d["spent"] - d["expired"], d["closing"])
                rows = econ.ledger_rows(self.B["packs"][k], rec)
                last = Counter()
                for r in rows:
                    self.assertEqual(r["before"], last[r["item"]])
                    self.assertEqual(r["after"], r["before"] + r["in"] - r["out"])
                    last[r["item"]] = r["after"]

    # 8
    def test_08_sink_sum_equals_consumption(self):
        times = [60, 240, 420]
        s = econ.summarize(self.B["results"], self.B["packs"], "hanner", times)
        for k, recs in self.B["results"].items():
            for i, t in enumerate(times):
                x = s[k][i]
                self.assertAlmostEqual(sum(x["sinks"].values()), x["cons_total"], places=9)
                ind = sum(tx_totals(r["tx"], "hanner", t)[1] for r in recs) / len(recs)
                self.assertAlmostEqual(x["cons_total"] + x["expired"] + x["other_out"], ind, places=9)
                new = sum(q for r in recs for (tt, kk, src, cur, q, a, cy) in r["tx"]
                          if kk == 1 and cur == "hanner" and tt <= t and new_src(src)) / len(recs)
                self.assertAlmostEqual(x["cons_new"], new, places=9)

    # 9
    def test_09_same_seed_reproduces(self):
        p = self.B["packs"]["E05"]
        a = wbrun.run_sample(p, "novice_25", "choice_first", 4101, 1)
        b = wbrun.run_sample(p, "novice_25", "choice_first", 4101, 1)
        self.assertEqual(a["tx"], b["tx"])
        self.assertEqual(a["tx"], self.B["results"]["E05"][3]["tx"], "일괄 실행(병렬)과 단독 실행이 같다")
        c = wbrun.run_sample(p, "novice_25", "choice_first", 999, 1)
        self.assertNotEqual(a["tx"], c["tx"])

    # 10
    def test_10_no_contamination_between_conditions(self):
        T0 = copy.deepcopy(self.B["T"])
        for k in ("E07", "E02"):
            econ.build(self.B["T"], self.B["combat"], self.B["conds"][k], self.B["run"])
        self.assertEqual(self.B["T"], T0, "변수 적용이 원본 행을 바꾸지 않는다")
        run = dict(self.B["run"], samples=1, cohorts=["novice_25"], orders=["gear_first"])
        alone = {"E02": econ.build(self.B["T"], self.B["combat"], self.B["conds"]["E02"], run)[:2]}
        mixed = {k: econ.build(self.B["T"], self.B["combat"], self.B["conds"][k], run)[:2] for k in ("E07", "E02", "E05")}
        ra = econ.run_all(alone)
        rm = econ.run_all(mixed)
        self.assertEqual(ra["E02"][0]["tx"], rm["E02"][0]["tx"])
        self.assertEqual(ra["E02"][0]["tx"], self.B["results"]["E02"][0]["tx"])
        # 기준 시작 조건·시드가 같다: 첫 지급 거래(신규 성장 이전)는 모든 조건에서 같다
        firsts = {k: rm[k][0]["tx"][:5] for k in rm}
        self.assertEqual(len({json.dumps(v) for v in firsts.values()}), 1)

    # 11
    def test_11_combination_count(self):
        ax = [{"name": "광석", "levels": [{"name": f"o{i}", "vars": []} for i in range(3)]},
              {"name": "무기", "levels": [{"name": "켬", "vars": []}, {"name": "끔", "vars": []}]},
              {"name": "시간", "levels": [{"name": f"t{i}", "vars": []} for i in range(3)]}]
        cs = econ.combine(ax)
        self.assertEqual(len(cs), 18)
        self.assertEqual(len({c["name"] for c in cs}), 18)
        pl = econ.plan(cs, dict(self.B["run"], samples=20, cohorts=["a", "b", "c", "d"], orders=["x", "y"]))
        self.assertEqual((pl["per_condition"], pl["total"]), (160, 2880))
        self.assertEqual(len(econ.list_conditions(self.B["eco"])), 14)
        pl14 = econ.plan(econ.list_conditions(self.B["eco"]), econ.run_config(self.B["eco"]))
        self.assertEqual((pl14["per_condition"], pl14["total"], pl14["seed"]), (160, 2240, 4101))
        with self.assertRaises(econ.EconError):
            econ.combine([{"name": "a", "levels": [{"name": str(i)} for i in range(15)]}] * 2)

    # 12
    def test_12_multi_cycle_carry_and_reset(self):
        def run(**kw):
            p = hand_pack(cycles=2, minutes=60, stages=((1, 0, 5),), **kw)
            return wbrun.run_sample(p, "novice_25", "gear_first", 1, 0)
        keep = run()
        self.assertEqual(keep["starts"], {"1": 0.0, "2": 10.0})
        self.assertEqual([x[2] for x in keep["tx"] if x[1] == 1], ["slot@1"], "유지: 2회차에 다시 사지 않는다")
        self.assertEqual(keep["bal"]["hanner"], 15)
        rs = run(carry_item="초기화")
        exp = [x for x in rs["tx"] if x[2] == "@expire"]
        self.assertEqual(exp, [[10.0, 1, "@expire", "hanner", 5, "guard_sword", 2]], "재고 초기화는 소멸 거래 5")
        self.assertEqual(rs["bal"]["hanner"], 10)
        rg = run(carry_growth="reset")
        self.assertEqual([(x[2], x[6]) for x in rg["tx"] if x[1] == 1], [("slot@1", 1), ("slot@1", 2)])
        self.assertEqual(rg["bal"]["hanner"], 10)
        info = econ.carry_info(compile_rows(*hand_tables(cycles=2, carry_item="초기화", carry_growth="reset"))["pack"])
        self.assertEqual((info["reset_items"], info["reset_growth"], info["max_cycles"]), (["hanner"], ["buy"], 2))

    # 13
    def test_13_add_item_and_stage_as_data(self):
        T, c = hand_tables(minutes=60, stages=((1, 0, 5),))
        T["items"].append(dict(T["items"][0], key="gem41", name="시험 보석"))
        T["rewards"].append({"rule": "R/gem", "order": 2, "source": "content", "source_key": "tick", "event": "success",
                             "item": "gem41", "qty": 1})
        T["growth_systems"].append(dict(T["growth_systems"][0], key="polish", name="연마", inv_order=2))
        T["growth_targets"].append({"key": "ring", "order": 2, "system": "polish", "name": "반지", "start": 0, "max": 2})
        T["growth_stages"] += [{"target": "ring", "stage": 1, "minutes": 0}, {"target": "ring", "stage": 2, "minutes": 30}]
        T["costs"] += [{"growth": "ring", "stage": 1, "item": "gem41", "qty": 2},
                       {"growth": "ring", "stage": 2, "item": "gem41", "qty": 2}]
        res = compile_rows(T, c)
        self.assertEqual(res["errors"], [])
        pack = res["pack"]
        self.assertIn("gem41", pack["currencies"])
        self.assertEqual(pack["investments"]["ring@2"]["cost"], {"gem41": 2})
        rec = wbrun.run_sample(pack, "novice_25", "gear_first", 1, 0)
        paid = [(x[0], x[2]) for x in rec["tx"] if x[1] == 1 and x[3] == "gem41"]
        self.assertEqual(paid, [(20.0, "ring@1"), (40.0, "ring@2")])

    # 14
    def test_14_excel_export_and_reload(self):
        data, res, combat, T = self.B["data"], self.B["res"], self.B["combat"], self.B["T"]
        out = write_source(T, combat, res["pack"], title="시험 원본", created=datetime(2026, 12, 19, tzinfo=timezone.utc))
        back = wbrun.compile_source(out)
        self.assertEqual(back["errors"], [])
        self.assertEqual(pack_sha(back["pack"]), pack_sha(res["pack"]))
        self.assertEqual(back["economy"]["experiments"].keys(), res["economy"]["experiments"].keys())
        self.assertEqual(data, ECON.read_bytes(), "원본 파일은 바뀌지 않는다")
        conds = [self.B["conds"][k] for k in self.B["results"]]
        x = econ.export_xlsx(conds, self.B["packs"], self.B["results"], ["hanner", "ore"], [60, 420], self.B["run"])
        names = zipfile.ZipFile(io.BytesIO(x)).namelist()
        self.assertTrue(any(n.startswith("xl/worksheets/") for n in names))
        csv = econ.results_csv(conds, self.B["packs"], self.B["results"], "hanner", [420])
        self.assertEqual(len(csv.strip().splitlines()), 1 + len(conds))

    # 16
    def test_16_stock_changes_later_choices(self):
        """같은 시드에서 E01(기존만)과 E05(세 성장)의 활동이 갈라지고, 갈라지는 시점은 첫 신규 성장 지급 이후다."""
        diverged = 0
        for a, b in zip(self.B["results"]["E01"], self.B["results"]["E05"]):
            pa = [(x[0], x[2]) for x in a["tx"] if x[1] == 0]
            pb = [(x[0], x[2]) for x in b["tx"] if x[1] == 0]
            first_new = min((x[0] for x in b["tx"] if x[1] == 1 and new_src(x[2])), default=None)
            i = next((i for i, (u, v) in enumerate(zip(pa, pb)) if u != v), None)
            if i is None:
                continue
            diverged += 1
            self.assertIsNotNone(first_new)
            self.assertGreaterEqual(pb[i][0], first_new, "신규 성장 지급 전에는 활동이 같다")
        self.assertGreater(diverged, 0, "재고 변화가 이후 활동 선택을 바꾼다")

    # 17
    def test_17_material_cost_shift(self):
        """E07(재료·기술점 2배) vs E05: 신규 단계 재료 비용은 정확히 2배, 다른 소비(기존 성장 시각)도 달라진다."""
        mat = {"ore", "ap", "grip_leather"}
        for rec in self.B["results"]["E07"]:
            for (src, a, cy), (ts, q) in payments(rec["tx"]).items():
                if new_src(src):
                    tgt, st = src.split("@")
                    want = {k: v * (2 if k in mat else 1) for k, v in COST_TABLE[tgt][int(st)].items()}
                    self.assertEqual(dict(q), want)
        shifted = 0
        for a, b in zip(self.B["results"]["E05"], self.B["results"]["E07"]):
            ea = sorted((x[0], x[2]) for x in a["tx"] if x[1] == 1 and not new_src(x[2]))
            eb = sorted((x[0], x[2]) for x in b["tx"] if x[1] == 1 and not new_src(x[2]))
            shifted += ea != eb
        self.assertGreater(shifted, 0, "재료 비용 변화가 기존 성장 소비에도 영향")

    # 18 (화면 = 원장: 집계 함수 결과를 원장 독립 합계와 대조. 웹 경로는 test_econ41_web)
    def test_18_summary_equals_ledger(self):
        s = econ.summarize(self.B["results"], self.B["packs"], "ore", [420])
        for k, recs in self.B["results"].items():
            p = sum(tx_totals(r["tx"], "ore", 420)[0] for r in recs) / len(recs)
            st = sorted(tx_totals(r["tx"], "ore", 420)[0] - tx_totals(r["tx"], "ore", 420)[1] for r in recs)
            self.assertAlmostEqual(s[k][0]["prod"], p, places=9)
            self.assertAlmostEqual(s[k][0]["stock"]["mean"], sum(st) / len(st), places=9)
            self.assertEqual(s[k][0]["zero_share"], sum(1 for v in st if v == 0) / len(st))

    # 19
    def test_19_legacy_workbooks_compatible(self):
        data = EXP39.read_bytes()
        a = wbrun.compile_source(data)
        self.assertEqual(a["errors"], [])
        self.assertFalse(any(v.get("growth_system") for v in a["pack"]["investments"].values()))
        combat = wbrun.combat_for(a["info"])
        b = compile_rows(source_tables(data, combat), combat)
        self.assertEqual(pack_sha(a["pack"]), pack_sha(b["pack"]))
        for name, fn, _t in wbrun.EXAMPLES:
            r = wbrun.compile_source((ECON.parent / fn).read_bytes())
            if fn.endswith("_errors.xlsx"):  # 오류 검증용 예시는 그대로 오류여야 한다
                self.assertIsNone(r["pack"], fn)
                self.assertTrue(r["errors"], fn)
            else:
                self.assertIsNotNone(r["pack"], fn)

    # 20 (화면 상태는 브라우저 시험 [E-STATE]가 실제로 본다. 여기서는 상태 이름이 서로 다른지)
    def test_20_ui_state_names_distinct(self):
        from growthsim.web.econ_api import STATE_NAMES
        self.assertEqual(len(set(STATE_NAMES.values())), len(STATE_NAMES))
        self.assertGreaterEqual(set(STATE_NAMES), {"idle", "running", "done", "error", "cancelled"})


if __name__ == "__main__":
    unittest.main()
