"""53차 강화 설계 ↔ 성장 경로: 선택 재료의 투입 규칙(엔진), 엑셀로 옮기기, 시도 원장, 저장·적용 API.

115레벨 무기 +13의 1회 비용(G68: 107,000 골드 · 고급 비약 8 · 강화석 8)과 확률(N7527: 35 · 37 · 40 · 100%), 제작식(P1181: 70만 골드 · 강화석 10 · 파편 3 → 게브네 1,
N9531: 70만 골드 · 게브네 2 → +게브네 1)에서 손으로 옮겨 적은 수로 확인한다."""
import copy
import json
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import test_heroes52 as H52  # noqa: E402
from growthsim import econ as E  # noqa: E402
from growthsim import enhance as H  # noqa: E402
from growthsim import enhance_path as P  # noqa: E402
from growthsim import tempo_run as R  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from growthsim import workbook as WB  # noqa: E402
from growthsim.pack import validate_pack  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402

BOUND, ELIXIR, STONE, SHARD, LOW, HIGH = H52.BOUND, H52.ELIXIR, "뉴에라의 강화석", "신비의 힘: 파편", "게브네의 강화석", "시험용 상위 강화석"
KEY, TRY = "weapon115_t@13", {BOUND: 107_000, ELIXIR: 8, STONE: 8}
SRC = "ex-heroes_kr_route_a_52"


def with_rows(*rows, make_high=True):
    """경로 B의 게브네 조건에 상위 재료를 더하고 +13 단계의 투입 규칙만 바꾼 팩."""
    p = copy.deepcopy(H52.edited(H52.B, "U8", stock={}))
    low, gold = H52.item(p, LOW), H52.item(p, H52.GOLD)
    p["currencies"]["x_high"] = dict(p["currencies"][low], name=HIGH)
    if make_high:
        p["conversions"]["x_make"] = dict(copy.deepcopy(p["conversions"]["gebne_make"]), name="상위 제작", inputs={gold: 700_000, low: 2}, outputs={"x_high": 1})
    base = p["investments"][KEY]["cost"]
    out = []
    for r in rows:
        r = dict(r)
        cur, drop, n = {"low": low, "high": "x_high"}[r.pop("aid")], r.pop("drop", 0), r.pop("per", 1)
        cost = dict(base)
        stone = H52.item(p, STONE)
        cost[stone] -= drop
        cost = {k: v for k, v in cost.items() if v}
        cost[cur] = n
        out.append({"id": cur, "investment": KEY, "cost": cost, "add": r.pop("add"), "wait": False, **r})
    p["policies"]["alt_plans"]["gebne"] = out
    validate_pack(p)
    return p


def play(p, stock, *rolls):
    s = H52.sim(p, timing=None)
    s.rng_enh = H52.GebneRules.Fixed(*rolls)
    s._grant("시험", {H52.item(p, k): n for k, n in stock.items() if n}, kind="claims")
    s._settle()
    paid = {}
    for (_t, _s, src, cur, q) in s.ledger_out:
        paid.setdefault(src, Counter())[p["currencies"][cur]["name"]] += q
    return s, {k: dict(v) for k, v in paid.items()}


def times(n, **more):
    return {**{k: v * n for k, v in TRY.items()}, **more}


class Engine(unittest.TestCase):
    LOW, HIGH = {"aid": "low", "add": .03, "rank": 1}, {"aid": "high", "add": .06, "rank": 2}

    def test_only_one_material_per_try(self):
        """둘 다 있으면 순위가 높은 것 하나만 넣는다. 35 + 6 = 41%이고 3을 더하지 않는다."""
        p = with_rows(self.LOW, self.HIGH)
        for roll, ok in ((.409, True), (.411, False)):
            s, paid = play(p, times(1, **{LOW: 1, HIGH: 1}), roll)
            self.assertEqual(KEY in s.done, ok)
            self.assertEqual(paid, {KEY: {**TRY, HIGH: 1}})

    def test_from_the_nth_failure(self):
        """두 번 실패한 뒤부터: 처음 두 시도에는 넣지 않고 세 번째(40%)에 넣어 46%, 확정인 네 번째에는 넣지 않는다."""
        p = with_rows(dict(self.HIGH, fails=2))
        s, paid = play(p, times(4, **{HIGH: 5}), .99, .99, .461, .999999)
        self.assertIn(KEY, s.done)
        self.assertEqual(paid[KEY], {**times(4), HIGH: 1})
        self.assertIn(KEY, play(p, times(3, **{HIGH: 5}), .351, .371, .459)[0].done)

    def test_rule_can_change_after_a_failure(self):
        """처음은 일반, 한 번 실패한 뒤부터 상위."""
        p = with_rows(self.LOW, dict(self.HIGH, fails=1))
        s, paid = play(p, times(2, **{LOW: 5, HIGH: 5}), .381, .429)
        self.assertIn(KEY, s.done)
        self.assertEqual(paid[KEY], {**times(2), LOW: 1, HIGH: 1})

    def test_lower_material_when_short(self):
        """상위가 없고 만들 수도 없으면 일반을 넣는다. 일반도 없으면 그냥 시도한다."""
        p = with_rows(self.LOW, dict(self.HIGH, short="lower"), make_high=False)
        self.assertEqual(play(p, times(1, **{LOW: 1}), .379)[1], {KEY: {**TRY, LOW: 1}})
        s, paid = play(p, times(1), .36)
        self.assertEqual((paid, KEY in s.done), ({KEY: TRY}, False))

    def test_plain_try_when_short(self):
        """「그냥 시도」면 일반이 있어도 내려가지 않는다."""
        p = with_rows(self.LOW, self.HIGH, make_high=False)
        self.assertEqual(play(p, times(1, **{LOW: 1}), .36)[1], {KEY: TRY})

    def test_wait_keeps_the_materials(self):
        """「구할 때까지 대기」: 원래 비용이 있어도 시도하지 않는다. 재료가 생기면 시도한다. 얻을 길이 없으면 기다리지 않는다."""
        p = with_rows(dict(self.HIGH, short="wait"))
        s, paid = play(p, times(1, **{BOUND: 107_000 + 60_000}), .5)          # 6만은 기다리는 동안 상점 상자 셋을 사는 값
        self.assertEqual((KEY in paid, KEY in s.done), (False, False))
        self.assertEqual({n: s.have(H52.item(p, n)) for n in (ELIXIR, STONE)}, {ELIXIR: 8, STONE: 8})
        self.assertEqual([g[3] for g in s.glog if g[4] == KEY], ["aidwait"])
        s._grant("시험", {"x_high": 1}, kind="claims")
        s._settle()
        self.assertEqual([g[3] for g in s.glog if g[4] == KEY], ["aidwait", "alt", "fail"])
        q = with_rows(dict(self.HIGH, short="wait"), make_high=False)
        self.assertEqual(play(q, times(1), .5)[1], {KEY: TRY})

    def test_swap_takes_the_dropped_stones_out_of_the_try_only(self):
        """대체 투입: 직접 강화에서 강화석 8개가 빠지고, 제작용 10개는 그대로 든다."""
        p = with_rows(dict(self.LOW, drop=8))
        stock = {BOUND: 107_000 + 700_000 + 10_000, ELIXIR: 8, STONE: 10, "밀레드의 봉인된 힘": 1}
        _s, paid = play(p, dict(stock, **{STONE: 18}), .5)
        self.assertEqual(paid["gebne_make"][STONE], 10)
        self.assertEqual(paid[KEY], {BOUND: 107_000, ELIXIR: 8, LOW: 1})

    def test_nothing_is_half_paid(self):
        """상위 제작이 끝까지 안 되면 중간 재료도 만들지 않는다. 파편이 모자라 게브네를 하나만 만들 수 있는 경우."""
        p = with_rows(self.HIGH)
        gold = 107_000 + 3 * 700_000
        s, paid = play(p, {BOUND: gold, ELIXIR: 8, STONE: 28, SHARD: 5}, .36)
        self.assertEqual(paid, {KEY: TRY})
        self.assertEqual({p["currencies"][c]["name"]: n for c, n in s.bal.items() if n}, {BOUND: gold - 107_000, STONE: 20, SHARD: 5})
        _s, paid = play(p, {BOUND: gold, ELIXIR: 8, STONE: 28, SHARD: 6}, .36)
        self.assertEqual(paid, {"gebne_make": {BOUND: 1_400_000, STONE: 20, SHARD: 6}, "x_make": {BOUND: 700_000, LOW: 2}, KEY: {**TRY, HIGH: 1}})


def source():
    d = (ROOT / "packs/workbook/heroes_kr_route_a_52.xlsx").read_bytes()
    combat, res = W.combat_for(W.read_info(d)), W.compile_source(d)
    return WB.source_tables(d, combat), combat, res["pack"]


class Apply(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.T, cls.combat, cls.pack = source()
        cls.base = P.base_doc(cls.pack, {"id": SRC, "name": "a", "label": "A", "sha": "0" * 64}, "heroes_kr")

    def one(self, change=lambda d: None, plan="high", short=None):
        d = copy.deepcopy(self.base["design"])
        change(d)
        p = next(x for x in d["plans"] if x["id"] == plan)
        if short:
            p["short"] = short
        T2, keys = P.apply_tables(d, [p], self.T, self.pack, self.base["names"], "N01")
        r = WB.compile_rows(T2, self.combat)
        self.assertEqual([e["message"] for e in r["errors"]], [])
        data = WB.write_source(T2, self.combat, r["pack"], title="t")          # 파일로 썼다가 다시 읽어도 같아야 한다
        r2, T3 = W.compile_source(data), WB.source_tables(data, self.combat)
        cond = next(c for c in E.list_conditions(r2["economy"]) if c["key"] == keys[0][1])
        return d, E.build(T3, self.combat, cond, E.run_config(r2["economy"]))[0]

    def rows(self, p, stage=13):
        nm = lambda c: p["currencies"][c]["name"]  # noqa: E731
        plan = p["policies"]["alt_plans"][p["policies"]["alt_plan"]]
        return [dict({nm(k): v for k, v in r["cost"].items()}, add=r["add"], rank=r["rank"], fails=r.get("fails", 0), short=r.get("short", "base")) for r in plan if r["investment"] == f"weapon115_t@{stage}"]

    def test_source_is_not_touched(self):
        before = json.dumps(self.T, sort_keys=True, default=str)
        self.one()
        self.assertEqual(json.dumps(self.T, sort_keys=True, default=str), before)

    def test_high_with_lower_fallback(self):
        _d, p = self.one(short="lower")
        base = {H52.GOLD: 107_000, ELIXIR: 8, STONE: 8}
        self.assertEqual(sorted(self.rows(p), key=lambda r: r["rank"]), [dict(base, **{LOW: 1}, add=.03, rank=1, fails=0, short="lower"), dict(base, **{"+게브네의 강화석": 1}, add=.06, rank=2, fails=0, short="lower")])
        nm = lambda d: {p["currencies"][c]["name"]: n for c, n in d.items()}  # noqa: E731
        self.assertEqual([(nm(c["inputs"]), nm(c["outputs"])) for c in p["conversions"].values() if "+게브네의 강화석" in nm(c["outputs"])], [({H52.GOLD: 700_000, LOW: 2}, {"+게브네의 강화석": 1})])

    def test_changed_table_and_swap_reach_the_pack(self):
        def change(d):
            st = d["steps"][0]
            st["rates"], st["cost"] = [50, 60, 100], dict(st["cost"])
            stone = next(k for k, v in self.base["names"].items() if v == STONE)
            st["cost"][stone] = 6
            for s in d["steps"]:
                s["cost"] = dict(s["cost"])
            d["aids"]["basic"].update(mode="swap", swap={"item": stone, "qty": 4})
            next(p for p in d["plans"] if p["id"] == "basic")["use"]["13"][0]["from"] = 1
        _d, p = self.one(change, plan="basic")
        c = p["investments"]["weapon115_t@13"]["chance"]
        self.assertEqual([c["rate"], *c["after_fail"]], [.5, .6, 1.0])
        self.assertEqual(self.rows(p), [{H52.GOLD: 107_000, ELIXIR: 8, STONE: 2, LOW: 1, "add": .03, "rank": 1, "fails": 1, "short": "base"}])

    def test_unknown_cost_is_not_run(self):
        """상위의 구하는 방법이 없으면 그 안만 실행하지 않는다. 공짜로 바꾸지 않는다."""
        d = copy.deepcopy(self.base["design"])
        d["aids"]["high"].update(get="buy", price={"v": 30, "kind": "eval"})
        by = {p["id"]: P.apply_check(d, p, self.pack) for p in d["plans"]}
        self.assertEqual({k: bool(v) for k, v in by.items()}, {"none": False, "basic": False, "high": True, "last": True, "mix": True})
        with self.assertRaises(P.ApplyError):
            P.apply_tables(d, d["plans"], self.T, self.pack, self.base["names"], "N01")

    def test_attempt_receipts_from_the_ledger(self):
        """시도 원장: 앞 시도 뒤 보유 + 그 사이 거래 = 시도 전 보유, 시도 전 + 제작 − 결제 = 시도 뒤. 거래를 시험에서 따로 더해 맞춘다."""
        _d, p = self.one(plan="mix")
        low, high = H52.item(p, LOW), H52.item(p, "+게브네의 강화석")
        for rec in R.simulate(p, "base_120", "gear_first", 4801, 0, 3):
            got = P.attempts(p, rec, "weapon115_t")
            tries = [g for g in rec["glog"] if g[3] in ("ok", "fail") and g[4].startswith("weapon115_t@") and int(g[4][-2:]) >= 13]
            mine = [a for a in got if a["stage"] >= 13]
            self.assertEqual([(a["t"], a["key"], a["ok"]) for a in mine], [(g[1], g[4], g[3] == "ok") for g in tries])
            wal = p["wallets"]
            same = lambda c: wal["free"] if c == wal["bound"] else c  # noqa: E731,B023
            for g, a in zip(tries, mine, strict=True):
                have = Counter()
                for c, n in rec["open"].items():
                    have[same(c)] += n
                for _t, k, _s, c, q, *_ in rec["tx"][:g[0]]:
                    have[same(c)] += -q if k else q
                self.assertEqual({k: v for k, v in a["after"].items() if v}, {k: v for k, v in have.items() if v})
                mid = Counter(a["before"])
                for _s, c, q in a["craft"]:
                    mid[c] += q
                mid.subtract(a["pay"])
                self.assertEqual({k: v for k, v in mid.items() if v}, {k: v for k, v in have.items() if v})
                sure = [4, 5, 6][a["stage"] - 13] - 1 <= a["fails"]
                self.assertEqual(a["want"], None if sure else high if a["stage"] == 15 else low)
                if a["aid"]:
                    self.assertEqual(a["pay"][a["aid"]], 1)
                    self.assertAlmostEqual(a["rate"] - a["base"], .06 if a["aid"] == high else .03)
                else:
                    self.assertEqual(a["rate"], a["base"])

    def test_zero_stock_is_not_a_wait(self):
        """가진 재료가 0이어도 같은 순간에 만들어 넣었으면 기다린 것이 아니다. 시간이 실제로 흐른 것만 센다."""
        p = with_rows(dict(Engine.HIGH, short="wait"))
        cost = next(a["cost"] for a in p["policies"]["alt_plans"]["gebne"] if a["id"] == "x_high")
        for tried, want in ((10.0, None), (25.0, 15.0)):
            tx = [[tried, 0, "x_make", "x_high", 1, "main", 0], *([tried, 1, KEY, c, n, "main", 0] for c, n in cost.items())]
            rec = {"open": {c: n for c, n in cost.items() if c != "x_high"}, "tx": tx,
                   "glog": [[0, 10.0, "main", "aidwait", KEY, "x_high"], [len(tx), tried, "main", "alt", KEY, "x_high"], [len(tx), tried, "main", "fail", KEY, None]]}
            with self.subTest(tried=tried):
                (a,) = P.attempts(p, rec, "weapon115_t")
                self.assertEqual((a["aid"], a["wait"]), ("x_high", want))


class Api(unittest.TestCase):
    """설계 저장·적용 API: 정상 · 편집 후 · 실패 후 · 서버를 다시 켠 뒤."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.app = App(Path(cls.dir.name), workers=1)
        cls.api = cls.app.enhance
        cls.base = cls.api.base(SRC)
        d = copy.deepcopy(cls.base["design"])
        d["plans"] = [p for p in d["plans"] if p["id"] in ("none", "mix")]
        d.update(base="none", pick="mix")
        cls.design = d
        cls.run_ = cls.api.apply({"design": d, "samples": 100, "request_key": "t-run"})
        t = time.time()
        while cls.app.tempo.job(cls.run_["run"])["state"] in ("queued", "running"):
            if time.time() - t > 600:
                raise AssertionError("실행이 끝나지 않음")
            time.sleep(.5)

    def raises(self, code, fn):
        with self.assertRaises(ReviewError) as c:
            fn()
        self.assertEqual(c.exception.status, code)
        return c.exception

    def test_calc_and_edit(self):
        r = self.api.calc({"design": self.design})
        self.assertAlmostEqual(r["plans"]["none"]["path"]["tries"], 8.06059, places=4)              # 지시서 D-4 표: 단계 평균의 합
        d = copy.deepcopy(self.design)
        d["aids"]["high"]["up"] = 5
        e = self.api.calc({"design": d})
        self.assertAlmostEqual(e["plans"]["mix"]["steps"]["15"]["rows"][0]["rate"], 30)
        self.assertAlmostEqual(r["plans"]["mix"]["steps"]["15"]["rows"][0]["rate"], 31)
        self.raises(400, lambda: self.api.calc({"design": {"v": 1}}))
        d["steps"][0]["rates"] = [120]
        self.raises(400, lambda: self.api.calc({"design": d}))

    def test_save_versions_conflict_and_restart(self):
        d = copy.deepcopy(self.design)
        d["name"] = "마지막 단계 보정안"
        d["plans"][1].update(memo="+14→+15만 위험을 줄인다", hold="상위의 확률은 이용자 글")
        d["crit"] = {"metric": "within", "tries": 5, "value": 90, "scope": "step"}
        a = self.api.save({"design": d, "request_key": "k1"})
        self.assertEqual((a["version"], self.api.save({"design": d, "request_key": "k1"})["version"]), (1, 1))              # 끊긴 뒤 다시 보낸 같은 요청
        d["aids"]["high"]["up"] = 5
        b = self.api.save({"design": d, "id": a["id"], "base_version": 1, "request_key": "k2"})
        self.assertEqual(b["version"], 2)
        self.raises(409, lambda: self.api.save({"design": d, "id": a["id"], "base_version": 1, "request_key": "k3"}))          # 다른 탭의 옛 판
        self.raises(400, lambda: self.api.save({"design": dict(d, name=""), "id": a["id"], "base_version": 2, "request_key": "k4"}))
        again = App(Path(self.dir.name), workers=1).enhance
        x = again.open(a["id"])
        self.assertEqual((x["version"], x["design"], x["source_changed"]), (2, d, False))
        self.assertEqual(again.open(a["id"], 1)["design"]["aids"]["high"]["up"], 6)
        self.assertEqual([q["version"] for q in again.base(SRC)["saved"] if q["id"] == a["id"]], [2])

    def test_run_results_are_tied_to_the_same_settings(self):
        rid = self.run_["run"]
        self.assertTrue(self.api.apply({"design": self.design, "samples": 100, "request_key": "t-run"})["again"])
        row = next(r for r in self.api.runs(SRC)["runs"] if r["run"] == rid)
        self.assertEqual((row["state"], [p["key"] for p in row["plans"]]), ("done", [H.path_key(self.design, p) for p in self.design["plans"]]))
        d = copy.deepcopy(self.design)
        d["prices"] = {next(iter(d["steps"][0]["cost"])): {"v": 5, "kind": "eval"}}
        d["plans"][1]["memo"] = "단가와 메모는 경로를 바꾸지 않는다"
        self.assertEqual(H.path_key(d, d["plans"][1]), row["plans"][1]["key"])
        for change in (lambda q: q["aids"]["high"].update(up=5), lambda q: q["plans"][1].update(short="wait"), lambda q: q["steps"][2]["cost"].update({next(iter(q["steps"][2]["cost"])): 1})):
            e = copy.deepcopy(self.design)
            change(e)
            self.assertNotEqual(H.path_key(e, e["plans"][1]), row["plans"][1]["key"])

    def test_path_counts_match_the_stored_records(self):
        """화면의 1인 평균 = 저장된 표본의 거래를 시험에서 따로 더한 값. 서버를 다시 켜도 같다."""
        rid, app = self.run_["run"], App(Path(self.dir.name), workers=1)
        doc = app.enhance.path(rid)
        self.assertEqual((doc["samples"], doc["tech"]), (100, 0))
        m = app.tempo._meta(rid)
        for p in doc["plans"]:
            k, cell = app.tempo._cell(m, p["cond"], m["cohorts"][0]["key"], m["orders"][0]["key"])
            pack, flow = app.tempo._pack(m, p["cond"]), Counter()
            recs = [r for s, n in R.shards_of(100) for r in R.load(app.tempo.shards, cell["behaviour"], k[1], k[2], m["seed"], s, n)]
            self.assertEqual(len(recs), 100)
            stone, tries, used, reach = H52.item(pack, STONE), 0, 0, 0
            aids = {H52.item(pack, n) for n in (LOW, "+게브네의 강화석") if any(v["name"] == n for v in pack["currencies"].values())}
            for r in recs:
                flow["open"] += r["open"].get(stone, 0)
                for _t, out, src, c, q, *_ in r["tx"]:
                    if c == stone:
                        flow["out" if out else "in"] += q
                        if out:
                            flow["self" if src.startswith("weapon115_t@") else "make" if "make" in src else "rest"] += q
                    if out and c in aids and src.startswith("weapon115_t@"):
                        used += q
                tries += sum(1 for g in r["glog"] if g[3] in ("ok", "fail") and g[4] == "weapon115_t@15")
                reach += any(g[3] == "ok" and g[4] == "weapon115_t@15" for g in r["glog"])
            f = next(x for x in p["use"]["flows"] if x["name"] == STONE)
            for a, b in ((f["open"], flow["open"]), (f["got"], flow["in"]), (f["spent"], flow["out"]), (f["left"], flow["open"] + flow["in"] - flow["out"]), (p["use"]["used"], used),
                         (next(s["tries"] for s in p["use"]["stages"] if s["stage"] == 15), tries), (sum(q for n, q, _ in f["out"] if n == "이 장비 강화"), flow["self"]),
                         (sum(q for n, q, _ in f["out"] if "제작" in n), flow["make"])):
                self.assertAlmostEqual(a, b / 100, places=6)
            self.assertEqual(next(g["done"] for g in p["goals"] if g["name"].endswith("무기 +15")), reach)
            for q in p["pick"]:
                x = app.enhance.attempts(rid, p["cond"], q["idx"])
                self.assertTrue(x["identity_ok"] and x["rows"])
        self.raises(400, lambda: self.api.attempts(rid, "E99", 0))
        self.raises(400, lambda: self.api.attempts(rid, doc["plans"][0]["cond"], 100))
        self.raises(404, lambda: self.api.path("t-" + "0" * 16))

    def test_export_matches_the_screen(self):
        import io

        import openpyxl
        data, _n = self.api.export({"design": self.design, "names": self.base["names"], "run": self.run_["run"]})
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = list(wb["안비교"].iter_rows(min_row=4, values_only=True))
        r = self.api.calc({"design": self.design})
        got = {(v[0], v[1]): v for v in rows[1:]}
        self.assertAlmostEqual(got[("내 혼합안", "경로 전체")][3], r["plans"]["mix"]["path"]["tries"])
        self.assertEqual(got[("내 혼합안", "경로 전체")][11], "미산정")
        self.assertTrue(any("원장" in n or "수지" in n for n in wb.sheetnames), wb.sheetnames)

    def test_failed_apply_leaves_nothing(self):
        n = len(self.api.runs(SRC)["runs"])
        self.raises(400, lambda: self.api.apply({"design": self.base["virtual"], "samples": 100, "request_key": "v"}))
        old = copy.deepcopy(self.design)
        old["source"]["sha"] = "0" * 64
        self.assertEqual(self.raises(409, lambda: self.api.apply({"design": old, "samples": 100, "request_key": "o"})).extra["conflict"], "source")
        self.assertEqual(len(self.api.runs(SRC)["runs"]), n)


if __name__ == "__main__":
    unittest.main()
