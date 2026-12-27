"""53차 강화 설계 계산: 지시서 검산값(손으로 적은 숫자)과 시험 안의 독립 계산(가능한 경로를 모두 펼치는 방법)으로 확인한다.

브라우저 계산(portfolio/site/enhance_calc.js)도 같은 설계 문서와 같은 독립 계산으로 확인한다. 제품 함수가 낸 값을 기대값으로 쓰지 않는다.
"""
import copy
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from growthsim import enhance as H  # noqa: E402

# 지시서 D-4: 52차 팩의 115레벨 무기(골드 / 고급 비약 / 뉴에라, 확률)
RATES = {13: [35, 37, 40, 100], 14: [30, 32, 35, 40, 100], 15: [25, 27, 30, 35, 38, 100]}
COST = {13: (107000, 8, 8), 14: (123000, 9, 9), 15: (141000, 10, 10)}
VIRTUAL = {13: 100, 14: 120, 15: 150}                 # 지시서 C 4단계의 가상 시도 원가


def design(virtual=False, basic=3, high=6, plans=None, **kw):
    cost = {t: {"c": VIRTUAL[t]} if virtual else dict(zip(("gold", "elixir", "stone"), COST[t])) for t in RATES}
    aids = {"basic": {"name": "일반", "item": "B", "up": basic, "cap": 14, "mode": "add", "get": "buy", "price": {"v": 7 if virtual else None, "kind": "eval"}},
            "high": {"name": "상위", "item": "H", "up": high, "cap": 14, "mode": "add", "get": "buy", "price": {"v": 19 if virtual else None, "kind": "eval"}}}
    every = lambda k: {str(t): [{"aid": k, "from": 0}] for t in RATES}  # noqa: E731
    d = {"v": 1, "gear": {"key": "w", "name": "무기", "level": 115, "value": None}, "from": 12, "to": 15, "focus": 15, "steps": [{"to": t, "rates": list(RATES[t]), "cost": cost[t]} for t in RATES],
         "prices": {"c": {"v": 1, "kind": "eval"}} if virtual else {}, "aids": aids,
         "plans": plans or [{"id": "none", "name": "기본", "use": {}}, {"id": "basic", "name": "일반", "use": every("basic")}, {"id": "high", "name": "상위", "use": every("high")},
                            {"id": "last", "name": "마지막만 상위", "use": {"15": [{"aid": "high", "from": 0}]}}, {"id": "mix", "name": "혼합", "use": {**every("basic"), "15": [{"aid": "high", "from": 0}]}}]}
    d.update(kw)
    return d


# ---------------------------------------------------------------- 독립 계산: 성공하는 차수의 모든 조합을 분수로 펼친다
def brute(d, plan, tos):
    """(시도·금액 분포, 재료 기대량). 단가가 있는 문서만 금액을 낸다. 보유분·대체·제작·실패 손실까지 손으로 따로 적는다."""
    use, price = plan.get("use") or {}, {k: F(str(v["v"])) for k, v in d["prices"].items() if v.get("v") is not None}
    st = {s["to"]: s for s in d["steps"]}

    def unit(k):
        a = d["aids"][k]
        if a["get"] == "buy":
            return None if a["price"]["v"] is None else F(str(a["price"]["v"]))
        t = F(0)
        for it, n in a["make"].items():
            sub = next((kk for kk, x in d["aids"].items() if x["item"] == it), None)
            u = unit(sub) if sub else price.get(it)
            if u is None:
                return None
            t += u * n
        return t
    dist, qty, known = {}, {}, True
    for combo in itertools.product(*[range(1, len(st[t]["rates"]) + 1) for t in tos]):
        pr, money, n, used, vec = F(1), F(0), 0, {}, {}
        for t, last in zip(tos, combo):
            s = st[t]
            for i in range(last):
                rules = [r for r in use.get(str(t), []) if r.get("from", 0) <= i]
                k = max(rules, key=lambda r: r.get("from", 0))["aid"] if rules and s["rates"][i] < 100 else None
                a = d["aids"].get(k) if k else None
                up = (a.get("ups") or {}).get(str(t), a["up"]) if a else 0
                p = min(F(1), F(str(s["rates"][i])) / 100 + F(str(up)) / 100)
                pr *= p if i == last - 1 else 1 - p
                n += 1
                cost = dict(s["cost"])
                if a:
                    if a["mode"] == "swap":
                        cost[a["swap"]["item"]] -= a["swap"]["qty"]
                    for _ in range(a.get("per", 1)):
                        vec[a["item"]] = vec.get(a["item"], 0) + 1
                        used[k] = used.get(k, 0) + 1
                        if used[k] > a.get("have", 0):
                            u = unit(k)
                            known, money = known and u is not None, money + (u or 0)
                for it, q in cost.items():
                    vec[it] = vec.get(it, 0) + q
                    known, money = known and (it in price or not q), money + price.get(it, 0) * q
                if i < last - 1:
                    lo = s.get("loss") or {}
                    money += sum(price[it] * q for it, q in lo.get("items", {}).items()) + F(str(d["gear"]["value"] or 0)) * F(str(lo.get("gear", 0))) / 100
        if pr:
            dist[(n, money)] = dist.get((n, money), 0) + pr
            for it, q in vec.items():
                qty[it] = qty.get(it, 0) + q * pr
    assert sum(dist.values()) == 1
    return dist, qty, known


def q_of(dist, at, q):
    cum, one = F(0), {}
    for k, p in dist.items():
        one[k[at]] = one.get(k[at], 0) + p
    for v in sorted(one):
        cum += one[v]
        if cum >= q:
            return float(v)


def facts(d, plan, tos):
    dist, qty, known = brute(d, plan, tos)
    out = {"tries": float(sum(k[0] * p for k, p in dist.items())), "p90": q_of(dist, 0, F(9, 10)), "p95": q_of(dist, 0, F(19, 20)), "qty": {k: float(v) for k, v in qty.items() if v}, "money": None}
    if known:
        out["money"] = {"mean": float(sum(k[1] * p for k, p in dist.items())), "p50": q_of(dist, 1, F(1, 2)), "p90": q_of(dist, 1, F(9, 10)), "p95": q_of(dist, 1, F(19, 20))}
    return out


def cases():
    """서로 다른 규칙을 섞은 설계 문서들(이름, 문서)."""
    out = [("가상 단가", design(True)), ("단가 없음", design())]
    d = design(True)
    d["aids"]["high"]["price"]["v"] = 30
    out.append(("상위 단가 30", d))
    d = design(True, basic=5, high=6)
    d["aids"]["basic"].update(have=2)
    d["aids"]["high"].update(ups={"15": 8}, have=1)
    d["plans"].append({"id": "late", "name": "두 번 실패한 뒤 상위", "use": {"14": [{"aid": "basic", "from": 1}], "15": [{"aid": "basic", "from": 0}, {"aid": "high", "from": 2}]}})
    out.append(("보유·단계별 보정·실패 뒤", d))
    d = design()
    d["prices"] = {"gold": {"v": 1, "kind": "buy"}, "elixir": {"v": 800000, "kind": "buy"}, "stone": {"v": 50000.5, "kind": "eval"}, "shard": {"v": 100, "kind": "eval"}}
    d["aids"]["basic"].update(get="make", make={"gold": 700000, "stone": 10, "shard": 3}, mode="swap", swap={"item": "stone", "qty": 8})
    d["aids"]["high"].update(get="make", make={"gold": 700000, "B": 2})
    d["steps"][2]["loss"] = {"items": {"stone": 3}, "gear": 1.5}
    d["gear"]["value"] = 12345678
    out.append(("제작·대체·실패 손실", d))
    return out


def node(d, expr):
    with tempfile.TemporaryDirectory() as t:
        Path(t, "d.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        Path(t, "run.mjs").write_text(f"import * as H from {json.dumps((ROOT / 'portfolio/site/enhance_calc.js').as_uri())};import fs from 'fs';"
                                      f"const D=JSON.parse(fs.readFileSync({json.dumps(str(Path(t, 'd.json')))},'utf-8'));console.log(JSON.stringify({expr}));", encoding="utf-8")
        r = subprocess.run(["node", str(Path(t, "run.mjs"))], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        return json.loads(r.stdout)


class Brief(unittest.TestCase):
    """지시서에 적힌 숫자 그대로."""

    def one(self, d, pid, to=15):
        return H.solve(d, next(p for p in d["plans"] if p["id"] == pid), [to])

    def test_forced_only_burden(self):
        d = design()
        for to, tries, stone in ((13, 2.3052, 18.44), (15, 3.0843, 30.84)):
            r = self.one(d, "none", to)
            self.assertAlmostEqual(r["tries"], tries, 4)
            self.assertAlmostEqual(r["qty"]["stone"], stone, 2)
            self.assertNotIn("B", r["qty"])

    def test_exact_distribution_table(self):
        for up, tries, sure, p90, p95, aid in ((0, 3.08431, 15.4450, 6, 6, 0), (3, 2.89456, 12.3523, 6, 6, 2.77104), (5, 2.77685, 10.5815, 6, 6, 2.67104), (6, 2.72049, 9.7756, 5, 6, 2.62274)):
            r = self.one(design(basic=up), "basic")
            with self.subTest(up=up):
                self.assertAlmostEqual(r["tries"], tries, 5)
                self.assertAlmostEqual(r["sure"] * 100, sure, 4)
                self.assertEqual((r["p90"], r["p95"]), (p90, p95))
                if up:
                    self.assertAlmostEqual(r["aid"]["basic"], aid, 5)
        self.assertAlmostEqual(H.within(self.one(design(basic=5), "basic"), 5) * 100, 89.4185, 4)
        self.assertAlmostEqual(H.within(self.one(design(basic=6), "basic"), 5) * 100, 90.2244, 4)

    def test_payable_per_aid(self):
        d = design()
        for pid, key, want in (("basic", "basic", .06848), ("high", "high", .13872)):
            self.assertAlmostEqual(H.per_try(self.one(d, pid), self.one(d, "none"), key), want, 5)
        self.assertAlmostEqual(self.one(d, "none")["tries"] - self.one(d, "basic")["tries"], .18975, 5)

    def test_add_and_swap_stone_totals(self):
        d = design()
        d["aids"]["basic"].update(get="make", make={"stone": 10})
        r = self.one(d, "basic")
        self.assertAlmostEqual(r["qty"]["stone"] + r["make"]["stone"], 56.66, 2)          # 추가 투입 + 매번 뉴에라 10개로 직접 제작
        d["aids"]["basic"].update(mode="swap", swap={"item": "stone", "qty": 10})
        r = self.one(d, "basic")
        self.assertAlmostEqual(r["qty"]["stone"] + r["make"]["stone"], 28.95, 1)          # 10개 전량 대체(확정 시도만 10개)

    def test_virtual_example(self):
        d = design(True)
        want = {13: (230.52, 234.35, 247.39), 14: (320.52, 320.16, 330.83), 15: (462.65, 453.58, 457.91)}
        for to, row in want.items():
            for pid, v in zip(("none", "basic", "high"), row):
                self.assertAlmostEqual(self.one(d, pid, to)["money"]["mean"], v, 2)
        for pid, p90, p95, five in (("none", 900, 900, 84.56), ("basic", 935, 935, 87.65), ("high", 845, 995, 90.22)):
            r = self.one(d, pid)
            self.assertEqual((r["money"]["p90"], r["money"]["p95"]), (p90, p95))
            self.assertAlmostEqual(H.within(r, 5) * 100, five, 2)

    def test_price_change_flips_the_order_and_keeps_probability(self):
        def at(v):
            d = design(True)
            d["aids"]["high"]["price"]["v"] = v
            return {p: self.one(d, p) for p in ("none", "basic", "high")}
        a, b, c = at(19), at(30), at(None)
        cheap = lambda r: min(r, key=lambda k: r[k]["money"]["mean"])  # noqa: E731
        self.assertEqual((cheap(a), cheap(at(10))), ("basic", "high"))
        self.assertLess(a["high"]["money"]["mean"], a["none"]["money"]["mean"])
        self.assertGreater(b["high"]["money"]["mean"], b["none"]["money"]["mean"])          # 단가를 올리면 기본보다 비싸진다
        for f in ("mean", "p90", "p95"):
            self.assertGreater(b["high"]["money"][f], a["high"]["money"][f])
        self.assertEqual([x["cum"] for x in a["high"]["rows"]], [x["cum"] for x in b["high"]["rows"]])
        self.assertIsNone(c["high"]["money"])                                                  # 단가를 지우면 금액만 사라진다
        self.assertEqual(c["high"]["aid"], a["high"]["aid"])
        be = H.breakeven(c["high"], c["none"], "high")
        self.assertIsNotNone(be["v"])
        d = design(True)
        d["aids"]["high"]["price"]["v"] = be["v"]
        self.assertAlmostEqual(self.one(d, "high")["money"]["mean"], self.one(d, "none")["money"]["mean"], 6)


class Rules(unittest.TestCase):
    def test_against_enumeration_python_and_browser(self):
        for name, d in cases():
            js = node(d, "H.evaluate(D)")
            py = H.evaluate(d)
            for p in d["plans"]:
                for scope, tos in [(str(t), [t]) for t in (13, 14, 15)] + [("path", [13, 14, 15])]:
                    want = facts(d, p, tos)
                    for who, doc in (("python", py), ("js", js)):
                        with self.subTest(case=name, plan=p["id"], scope=scope, who=who):
                            got = doc["plans"][p["id"]]["path"] if scope == "path" else doc["plans"][p["id"]]["steps"][scope]
                            self.assertAlmostEqual(got["tries"], want["tries"], 9)
                            self.assertEqual((got["p90"], got["p95"]), (want["p90"], want["p95"]))
                            qty = dict(got["qty"])
                            for k, v in got["aid"].items():
                                qty[d["aids"][k]["item"]] = qty.get(d["aids"][k]["item"], 0) + v
                            self.assertEqual(set(qty), set(want["qty"]))
                            for k, v in want["qty"].items():
                                self.assertAlmostEqual(qty[k], v, 6)
                            if want["money"] is None:
                                self.assertIsNone(got["money"])
                                self.assertTrue(got["missing"])
                            else:
                                for f, v in want["money"].items():
                                    self.assertAlmostEqual(got["money"][f], v, 2 if v > 1e5 else 5, msg=f)
            self.assertEqual([js["plans"][p["id"]]["key"] for p in d["plans"]], [py["plans"][p["id"]]["key"] for p in d["plans"]])
            self.assertEqual(js["none_meets"], py["none_meets"])

    def test_zero_bonus_equals_base(self):
        d = design(basic=0)
        a, b = (H.solve(d, d["plans"][i], [13, 14, 15]) for i in (0, 1))
        self.assertAlmostEqual(a["tries"], b["tries"], 12)
        self.assertEqual((a["p90"], a["p95"], set(a["qty"])), (b["p90"], b["p95"], set(b["qty"])))
        for k, v in a["qty"].items():
            self.assertAlmostEqual(v, b["qty"][k], 6)

    def test_no_aid_on_sure_try(self):
        d = design()
        for to in RATES:
            rows = H.solve(d, d["plans"][1], [to])["rows"]
            self.assertIsNone(rows[-1]["aid"])
            self.assertTrue(all(r["aid"] == "basic" for r in rows[:-1]))

    def test_cap_checked_before_missing_stage(self):
        d = design(to=16)
        d["plans"][2]["use"]["16"] = [{"aid": "high", "from": 0}]
        why = H.solve(d, d["plans"][2], [16])["error"]
        self.assertIn("현재 +15", why)                                    # 단계 자료가 없어도 사용 상한을 먼저 알린다
        self.assertIn("자료가 없습니다", H.solve(d, d["plans"][0], [16])["error"])
        self.assertIsNone(H.blocked(d, d["plans"][2], 15))

    def test_one_slot_does_not_add(self):
        d = design()
        p = {"id": "x", "name": "x", "use": {"15": [{"aid": "basic", "from": 0}, {"aid": "high", "from": 0}]}}
        self.assertEqual([H.receipt(d, p, 15, i)["up"] for i in range(6)], [6] * 5 + [0])

    def test_receipt_stock_zero_and_one(self):
        d = design()
        d["aids"]["basic"].update(get="make", make={"gold": 700000, "stone": 10, "shard": 3})
        p = d["plans"][1]
        r = H.receipt(d, p, 15, 0)
        self.assertEqual((r["own"], r["got"], r["make"]), (0, 1, {"gold": 700000, "stone": 10, "shard": 3}))
        d["aids"]["basic"]["have"] = 1
        r = H.receipt(d, p, 15, 0)
        self.assertEqual((r["own"], r["got"], r["make"]), (1, 0, {}))      # 가진 재료에 제작비를 다시 청구하지 않는다
        self.assertEqual(H.receipt(d, p, 15, 1, {"basic": 1})["got"], 1)

    def test_swap_receipt_and_incomplete_swap(self):
        d = design()
        a = d["aids"]["basic"]
        a.update(mode="swap", swap={"item": None, "qty": None})
        self.assertIn("대체할 기본 재료와 수량", H.solve(d, d["plans"][1], [15])["error"])
        a["swap"] = {"item": "stone", "qty": 11}
        self.assertIn("많습니다", H.solve(d, d["plans"][1], [15])["error"])
        a["swap"] = {"item": "stone", "qty": 10}
        r = H.receipt(d, d["plans"][1], 15, 0)
        self.assertEqual((r["base"]["stone"], r["off"], r["pay"], r["use"]), (10, {"stone": 10}, {"gold": 141000, "elixir": 10}, {"B": 1}))
        self.assertEqual(H.receipt(d, d["plans"][1], 15, 5)["pay"]["stone"], 10)

    def test_gear_value_only_matters_when_lost(self):
        d = design(True)
        a = H.solve(d, d["plans"][0], [15])["money"]
        d["gear"]["value"] = 10 ** 9
        self.assertEqual(H.solve(d, d["plans"][0], [15])["money"], a)
        d["steps"][2]["loss"] = {"gear": 10}
        self.assertGreater(H.solve(d, d["plans"][0], [15])["money"]["mean"], a["mean"] + 10 ** 8)

    def test_criterion_is_the_planners(self):
        d = design(True)
        self.assertTrue(all(x["meets"] is None for x in H.evaluate(d)["plans"].values()))
        d["crit"] = {"metric": "within", "tries": 5, "value": 90, "scope": "step"}
        ev = H.evaluate(d)
        self.assertEqual({k: v["meets"] for k, v in ev["plans"].items()}, {"none": False, "basic": False, "high": True, "last": True, "mix": True})
        d["crit"]["value"] = 95
        ev = H.evaluate(d)
        self.assertTrue(ev["none_meets"])
        self.assertFalse(any("best" in k or "winner" in k for k in ev))

    def test_sample_is_close_and_same_in_browser(self):
        d = design(True)
        py = H.sample(d, d["plans"][4], [13, 14, 15], 1000, 7)
        self.assertEqual(node(d, "H.sample(D,D.plans[4],[13,14,15],1000,7)"), json.loads(json.dumps(py)))
        self.assertLess(abs(py["tries"] - facts(d, d["plans"][4], [13, 14, 15])["tries"]), .25)

    def test_bad_documents(self):
        for f in (lambda d: d["steps"][0].update(rates=[]), lambda d: d["steps"][0]["cost"].update(gold=-1), lambda d: d.update(focus=20), lambda d: d["plans"].append(dict(d["plans"][0])),
                  lambda d: d["aids"]["basic"]["price"].update(v=-1), lambda d: d.update({"from": 15})):
            d = copy.deepcopy(design())
            f(d)
            with self.assertRaises(H.DesignError):
                H.evaluate(d)
            with self.assertRaises(AssertionError):
                node(d, "H.evaluate(D)")

    def test_path_key_ignores_price_and_memo(self):
        d, e = design(True), design(True)
        e["aids"]["high"]["price"]["v"] = 30
        e["plans"][4].update(memo="사유", name="다른 이름")
        self.assertEqual(H.path_key(d, d["plans"][4]), H.path_key(e, e["plans"][4]))
        e["aids"]["high"]["up"] = 5
        self.assertNotEqual(H.path_key(d, d["plans"][4]), H.path_key(e, e["plans"][4]))
        self.assertEqual(H.path_key(d, d["plans"][1]), H.path_key(e, e["plans"][1]))      # 쓰지 않는 재료의 값은 이 안의 경로를 바꾸지 않는다

    def test_path_key_follows_the_recipe_and_the_fallback(self):
        """상위의 제작식에 드는 일반의 제작식, 모자랄 때 대신 쓰는 일반의 확률이 바뀌면 상위 안의 경로 결과도 다시 돌려야 한다."""
        def doc():
            d = design()
            d["aids"]["basic"].update(get="make", make={"gold": 700000, "stone": 10})
            d["aids"]["high"].update(get="make", make={"gold": 700000, "B": 2})
            return d
        d, e = doc(), doc()
        e["aids"]["basic"]["make"]["stone"] = 9
        self.assertNotEqual(H.path_key(d, d["plans"][2]), H.path_key(e, e["plans"][2]))
        e = doc()
        e["aids"]["basic"]["up"] = 4
        self.assertEqual(H.path_key(d, d["plans"][2]), H.path_key(e, e["plans"][2]))
        for x in (d, e):
            x["plans"][2]["short"] = "lower"
        self.assertNotEqual(H.path_key(d, d["plans"][2]), H.path_key(e, e["plans"][2]))
        for x in (d, e):
            self.assertEqual(node(x, "H.pathKey(D,D.plans[2])"), H.path_key(x, x["plans"][2]))

    def test_receipts_in_order_and_materials_budget(self):
        """보유 2개는 앞의 두 시도에 쓰이고 그다음부터 만든다. 강화석 30개로 +15를 몇 번 두드릴 수 있는지."""
        d = design()
        d["aids"]["basic"].update(get="make", make={"gold": 700000, "stone": 10}, have=2)
        rs = H.receipts(d, d["plans"][1], 15)
        self.assertEqual([(r["own"], r["got"]) for r in rs], [(1, 0), (1, 0), (0, 1), (0, 1), (0, 1), (0, 0)])
        self.assertEqual(node(d, "H.receipts(D,D.plans[1],15)"), json.loads(json.dumps(rs)))
        a = H.afford(d, d["plans"][0], 15, {"stone": 30})
        self.assertEqual((a["tries"], a["short"], sorted(a["free"])), (3, ["stone"], ["elixir", "gold"]))
        self.assertAlmostEqual(a["p"], 1 - .75 * .73 * .70)
        b = H.afford(d, d["plans"][1], 15, {"stone": 40})             # 10 + 10 + (10 강화 + 10 제작)
        self.assertEqual(b["tries"], 3)
        self.assertAlmostEqual(b["p"], 1 - .72 * .70 * .67)
        self.assertEqual(H.afford(d, d["plans"][1], 15, {"stone": 39})["tries"], 2)
        self.assertEqual(node(d, "H.afford(D,D.plans[1],15,{stone:40})"), json.loads(json.dumps(b)))
        self.assertIsNone(H.afford(d, d["plans"][0], 15, {}))


if __name__ == "__main__":
    unittest.main()
