"""51차 성장 경제 규칙: 여정의 인장 · 실제 달력 · 룬/쿠폰 · 귀속 골드 · 입장 능력치 · 부위 · 경로 B · 투자 순서.

기대값은 패치 노트 P1055·P1066·P1083·P1097·P1114·P1117·P1181·P1254·P1259·P1261·P1267과 가이드 G68·G88·G158·G168에서 손으로 옮겨 적었다
(생성기·제품 함수로 다시 계산하지 않는다). 엔진을 직접 움직이는 시험은 경로 B 원본(120레벨, 레벨로 잠긴 전투가 없음)의 사본에서 값을 고쳐 쓴다."""
import base64
import copy
import datetime as dt
import json
import sys
import tempfile
import time
import unittest
from unittest import mock
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from growthsim import econ as E
from growthsim import tempo as T
from growthsim import tempo_run as R
from growthsim import wbrun as W
from growthsim import workbook as WB
from growthsim.economy_rules import Clock
from growthsim.growth import EntryRejected, GrowthSim
from growthsim.pack import PackError, validate_pack, variant_settings
from growthsim.web.app import App
from growthsim.web.review_api import ReviewError

A, B = "heroes_kr_route_a_51.xlsx", "heroes_kr_route_b_51.xlsx"
COHORT = "base_120"
DAY = 1440


@lru_cache(None)
def source(name):
    data = (W.WB_DIR / name).read_bytes()
    res = W.compile_source(data)
    assert res["pack"] is not None, res["errors"][:5]
    combat = W.combat_for(W.read_info(data))
    return data, res, WB.source_tables(data, combat), combat


@lru_cache(None)
def cond_pack(name, key):
    _d, res, tables, combat = source(name)
    c = next(c for c in E.list_conditions(res["economy"]) if c["key"] == key)
    pack, _r, errs, _t = E.build(tables, combat, c, E.run_config(res["economy"]))
    assert not errs, errs[:5]
    return pack


@lru_cache(None)
def records(name, key, n, start=0):
    recs = R.simulate(cond_pack(name, key), COHORT, "gear_first", 4801, start, n)
    assert not [r["error"] for r in recs if r.get("error")]
    return recs


def item(pack, name):
    hit = [k for k, v in pack["currencies"].items() if v["name"] == name]
    assert len(hit) == 1, (name, hit)
    return hit[0]


def edited(name=B, key="M01", **kw):
    """실행 팩의 사본. clock: 달력 칸, stock: {품목 이름: 수량}, pol: 정책, minutes: 하루 접속 분, convs: 남길 변환."""
    p = copy.deepcopy(cond_pack(name, key))
    p["calendar"]["clock"].update(kw.get("clock") or {})
    p["policies"].update(kw.get("pol") or {})
    if "minutes" in kw:
        p["cohorts"][COHORT]["session_minutes"] = kw["minutes"]
    if "convs" in kw:                                           # 남길 변환만(다른 상점이 시험 재료를 먼저 쓰지 않게)
        p["conversions"] = {k: c for k, c in p["conversions"].items() if k in kw["convs"]}
    if "stock" in kw:
        p["start_stock"] = {item(p, k): q for k, q in kw["stock"].items() if q}
    return p


def sim(p, timing="hold", seed=4801, idx=0):
    """timing hold = 성장 결제를 하지 않는다(보상·한도만 볼 때)."""
    st = variant_settings(p, settle=W.SETTLE)
    st["timing"] = timing or st["timing"]
    return GrowthSim(p, COHORT, st, seed=seed, run_index=idx)


def got(s, cur, src=None):
    return sum(q for (_t, _s, a, c, q) in s.ledger_in if c == cur and (src is None or a == src))


def at(s, session, used):
    """접속 session의 used분으로 시각을 옮기고 정리한다."""
    s.session, s.session_used = session, float(used)
    s._settle()


class SealRules(unittest.TestCase):
    """여정의 인장: 이름을 열거한 전투만, 전투 획득은 하루 15개까지, 주간 미션 12개는 그 밖(P1254)."""

    BATTLES = {"raid110_1", "raid110_2", "raid110_3", "raid110_4", "raid110_5", "raid115_1", "raid115_2", "raid115_3", "raid115_4",
               "redmoon", "redmoon_2", "redmoon_3", "redmoon_4"}

    def day(self):
        """09시부터 13시간 접속, 인장 전투를 하루 두 번까지 이길 수 있게 고친 사본(실제 하루 13회로는 15개에 닿지 않는다)."""
        p = edited(clock={"start_minute": 540}, minutes=780, pol={"entry_gate": False})
        for r in p["reward_rules"].values():
            if (r.get("limit") or {}).get("cap"):
                r["limit"]["count"] = 2
        return p, item(p, "여정의 인장")

    def test_only_listed_battles_pay(self):
        for name, key in ((A, "N01"), (B, "M01")):
            p = cond_pack(name, key)
            seal = item(p, "여정의 인장")
            pay = {r["content"]: r for r in p["reward_rules"].values() if seal in (r.get("grant") or {})}
            self.assertEqual(set(pay), self.BATTLES)
            for r in pay.values():
                self.assertEqual((r["grant"], r["when"]), ({seal: 1}, "success"))
                self.assertEqual({k: r["limit"]["cap"][k] for k in ("count", "period")}, {"count": 15, "period": "day"})

    def test_15th_yes_16th_no_and_mission_is_separate(self):
        p, seal = self.day()
        s = sim(p)
        s.start_session()
        week = s.period("week")
        s.clear_n[("week", week - 1, "raid115_1")] = 1          # 지난주 오르나 완수 1회(미션 부여 조건)
        order = [c for c in sorted(self.BATTLES) if c.startswith("raid115")] * 2 + [c for c in sorted(self.BATTLES) if not c.startswith("raid115")]
        src = lambda: sum(q for (_t, _s, a, c, q) in s.ledger_in if c == seal and a.startswith("R/"))
        for n, c in enumerate(order[:16], 1):
            s.attempt(c, success=True)
            self.assertEqual(src(), min(n, 15), (n, c))
        self.assertEqual(s.session, 1)                          # 하루 안이다
        self.assertEqual(got(s, seal, "mission_week_orna"), 0)  # 오르나 8회: 아직 10회가 아니다
        for c in ("raid115_1", "raid115_2"):
            s.attempt(c, success=True)
        self.assertEqual((src(), got(s, seal, "mission_week_orna"), s.bal[seal]), (15, 12, 27))      # 상한을 채운 날에도 미션 12개는 그대로
        s.start_session()                                       # 다음 날 09시: 하루 상한이 풀린다
        s.attempt("raid110_1", success=True)
        self.assertEqual(src(), 16)

    def test_shop_uses_share_one_balance(self):
        """정령석 3 · 인챈트 상자 5 · 룬 1 · 쿠폰 3 · 재료 상자 1 · AP 1 · 매끈한 원석 3 · 단단한 원석 6(P1254·P1259), 모두 같은 인장 잔고에서 나간다."""
        p = cond_pack(B, "M01")
        seal = item(p, "여정의 인장")
        self.assertEqual({k: c["inputs"][seal] for k, c in p["conversions"].items() if seal in c["inputs"]},
                         {"seal_rune": 1, "seal_coupon": 3, "seal_jewel": 3, "seal_enchant": 5, "seal_box": 1, "seal_ap": 1, "seal_smooth": 3, "seal_hard": 6})
        self.assertEqual({k: p["conversions"][k]["trigger"] for k in ("seal_jewel", "seal_enchant")}, {"seal_jewel": "off", "seal_enchant": "off"})
        self.assertNotEqual(seal, item(p, "용사의 인장"))
        s = sim(edited(stock={"여정의 인장": 6}, convs=["seal_enchant", "seal_jewel"]))
        s._do_convert("seal_enchant", p["conversions"]["seal_enchant"])
        self.assertEqual(s.bal[seal], 1)
        self.assertFalse(s._conv_ok("seal_jewel", p["conversions"]["seal_jewel"]))

    def test_seal_uses_change_the_run(self):
        """인장 용도 비교: 정령석 2개(인장 6)·인챈트 상자 1개(인장 5)를 딱 그만큼만 먼저 산다. 인장이 곧 강화 비용인 가정에서는 그만큼 강화와 다음 전투가 늦어진다."""
        for key, src, n, cost in (("Q01", "seal_jewel", 2, 6), ("Q02", "seal_enchant", 1, 5)):
            base, r = records(A, "P03", 2), records(A, key, 2)
            for x, y in zip(base, r):
                seal = item(cond_pack(A, key), "여정의 인장")
                self.assertEqual(sum(q for t in y["tx"] if t[1] and t[2] == src and t[3] == seal for q in [t[4]]), cost)
                self.assertEqual(sum(1 for t in y["tx"] if t[1] and t[2] == src), n)
                a, b = ([t[0] for t in z["tx"] if t[1] and t[2] == "seal_coupon"] for z in (x, y))
                self.assertTrue(all(v >= u for u, v in zip(a, b)) and b[0] > a[0], key)
                done = [next(g[1] for g in z["glog"] if g[3] == "alt") for z in (x, y)]
                self.assertGreater(done[1], done[0], key)       # 첫 +13이 늦어진다


class ClockRules(unittest.TestCase):
    """초기화: 하루·주(목)·월(1일) 모두 09시(P1254·G88). 권리가 생긴 시각과 받은 시각은 다르다."""

    def clock(self, day="2026-12-17", start=480):
        return Clock({"start_date": day, "start_minute": start, "reset_minute": 540, "week_day": 3})

    def test_boundary_minutes(self):
        ck = self.clock()                                       # 접속 1의 시작 = 목요일 08:00
        for kind in ("day", "week"):
            self.assertEqual(ck.number(kind, ck.wall(1, 60)) - ck.number(kind, ck.wall(1, 59)), 1, kind)       # 08:59 → 09:00
            self.assertEqual(ck.number(kind, ck.wall(1, 59)), ck.number(kind, ck.wall(1, 0)), kind)
        self.assertEqual([ck.number("week", ck.wall(k, 60)) - ck.number("week", ck.wall(1, 60)) for k in (1, 2, 7, 8)], [0, 0, 0, 1])
        for i, d in enumerate(("2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23")):
            c, first = self.clock(d), None                      # 어느 요일에 시작해도 다음 목요일 09시에 주가 바뀐다
            for k in range(1, 9):
                if c.number("week", c.wall(k, 60)) != c.number("week", c.wall(k, 59)):
                    first = k
                    break
            self.assertEqual(first, 1 if i == 0 else 8 - i, d)
        m = self.clock("2027-01-01")
        self.assertEqual(m.number("month", m.wall(1, 60)) - m.number("month", m.wall(1, 59)), 1)
        self.assertEqual(m.number("month", m.wall(2, 60)), m.number("month", m.wall(1, 60)))

    def test_reset_in_the_middle_of_a_session_happens_once(self):
        """08:00에 접속해 09:00을 넘긴다: 하루 1회 보상은 경계 앞뒤로 한 번씩, 세 번째는 없다."""
        p = edited(clock={"start_minute": 480})
        rid = "R/raid110_1/seal"                                # 하루 1회 규칙(금액이 한 줄로 들어온다)
        self.assertEqual({k: p["reward_rules"][rid]["limit"][k] for k in ("count", "period")}, {"count": 1, "period": "day"})
        s = sim(p)
        s.start_session()
        n = lambda: sum(1 for x in s.ledger_in if x[2] == rid)
        s.attempt("raid110_1", success=True)
        s.attempt("raid110_1", success=True)
        self.assertEqual(n(), 1)
        s.session_used = 60.0
        for _ in range(3):
            s.attempt("raid110_1", success=True)
        self.assertEqual(n(), 2)

    def weekly(self, count=0, extra=None):
        p = edited()
        if extra:
            extra(p)
        s = sim(p)
        s.attempt("niflheim", success=True)                     # 이 지역에서 한 번은 이긴 캐릭터
        box = item(p, "고급 강화의 비약 10개 묶음 상자 (ID 공유 가능)")
        s.clear_n[("week", s.period("week"), "raid115_1")] = count
        return p, s, box

    def test_last_week_9_or_10(self):
        """주간 레이드 보상(G158): 지난주 9회면 없음, 10회면 상자 2개. 같은 주에 두 번 받지 못한다."""
        for n, boxes in ((9, 0), (10, 2)):
            _p, s, box = self.weekly(n)
            at(s, 1, 100)
            self.assertEqual(got(s, box), 0)                    # 그 주 안에서는 아직 없다
            at(s, 8, 0)                                         # 다음 목요일 20:00
            self.assertEqual(got(s, box), boxes, n)
            at(s, 9, 0)
            at(s, 14, 0)
            self.assertEqual(got(s, box), boxes, n)

    def test_right_and_claim_are_two_times(self):
        """권리는 목요일 09시에 생기고, 받는 것은 그날 20시 접속이다."""
        p, s, _box = self.weekly(10)
        at(s, 8, 0)
        mark = next(g for g in s.glog if g[3] == "claim" and g[4] == "week_raid_orna")
        self.assertEqual(mark[5], [7 * DAY + 540, 7 * DAY + 1200])
        self.assertEqual(s.clock.text(mark[5][0]), "2026-12-24(목) 09:00")

    def test_login_claim_or_after_first_battle(self):
        for key, when in (("N01", "login"), ("P02", "battle")):
            r = records(A, key, 1)[0]
            p = cond_pack(A, key)
            self.assertEqual(p["calendar"]["clock"]["claim_at"], when)
            tx = [n for n, t in enumerate(r["tx"]) if not t[0 + 1] and t[2] == "week_raid_orna"]
            self.assertTrue(tx)
            pos = [m[0] for m in r["rules"]["ses_pos"]]         # 접속마다 시작할 때의 원장 줄 수
            for n in tx:
                k = max(i for i, x in enumerate(pos) if x <= n)
                before = [t for t in r["tx"][pos[k]:n] if t[2].startswith("R/")]
                self.assertEqual(bool(before), when == "battle", (key, n))

    def test_pick_one_of_several(self):
        """달성한 미션이 여럿이어도 한 주에 한 종만 고른다. 다음 주에는 다시 고를 수 있다."""
        def extra(p):
            c = copy.deepcopy(p["claims"]["week_raid_orna"])
            c["mission"] = {"contents": ["raid110_1"], "count": 10, "of": "prev"}
            p["claims"]["week_raid_ardri"] = c
        p, s, box = self.weekly(10, extra)
        s.clear_n[("week", s.period("week"), "raid110_1")] = 10
        at(s, 8, 0)
        self.assertEqual((s.claim_n["week_raid_orna"], s.claim_n["week_raid_ardri"], got(s, box)), (1, 0, 2))
        s.clear_n[("week", s.period("week"), "raid110_1")] = 10
        at(s, 15, 0)
        self.assertEqual((s.claim_n["week_raid_orna"], s.claim_n["week_raid_ardri"], got(s, box)), (1, 1, 4))

    def test_two_boxes_are_twenty_elixirs(self):
        p, s, box = self.weekly(10)
        at(s, 8, 0)
        elixir, c = item(p, "고급 강화의 비약"), p["conversions"]["open_elixir_box"]
        have = s.bal[elixir]
        while s._conv_ok("open_elixir_box", c):
            s._do_convert("open_elixir_box", c)
        self.assertEqual((got(s, elixir, "open_elixir_box"), s.bal[box], have + 20 - s.bal[elixir] <= 20), (20, 0, True))
        self.assertFalse(s._conv_ok("open_elixir_box", c))

    def test_month_mission(self):
        """월간(오르나 30회 → 인장 24개)은 이전 달에 오르나를 완수한 캐릭터에게만, 새 달 1일 09시부터 센다."""
        for before, seals in ((0, 0), (1, 24)):
            p = edited(clock={"start_date": "2026-12-31", "start_minute": 480}, minutes=600, pol={"entry_gate": False})
            s = sim(p)
            s.start_session()
            now = s.period("month")
            s.clear_n[("month", now, "raid115_2")] = before
            s.clear_n[("month", now + 1, "raid115_2")] = 29
            at(s, 2, 60)                                        # 2027-01-01 09:00
            self.assertEqual(s.period("month"), now + 1)
            s.attempt("raid115_1", success=True)
            self.assertEqual(got(s, item(p, "여정의 인장"), "mission_month_orna"), seals)

    def test_announced_counts_only_in_the_comparison(self):
        """테스트 서버 예고(P1267): 7·7·4·20·7회. 기준안은 지금 규칙(10·10·5·30·10회) 그대로다."""
        want = {"mission_week_ardri": (10, 7), "mission_week_orna": (10, 7), "mission_week_redmoon": (5, 4), "mission_month_orna": (30, 20), "week_raid_orna": (10, 7)}
        for name, base in ((A, "N01"), (B, "M01")):
            for k, two in want.items():
                self.assertEqual(tuple(cond_pack(name, c)["claims"][k]["mission"]["count"] for c in (base, "T01")), two, (name, k))
            self.assertIn("7회", cond_pack(name, "T01")["claims"]["week_raid_orna"]["name"])

    def test_wrong_clock_is_refused(self):
        for bad in ({"start_date": "2026-13-01"}, {"start_minute": 1440}, {"week_day": 7}, {"claim_at": "later"}):
            p = edited(clock=bad)
            with self.assertRaises(PackError):
                validate_pack(p)


class RuneRules(unittest.TestCase):
    """+13 룬은 2026-10-15~11-11에만 팔았고(P1254·P1259) 효과가 공개되지 않았다. 쿠폰은 11-12부터, 평생 18개. 기준안에는 쓰지 않는다."""

    def buy(self, s, p, key, n):
        c, k = p["conversions"][key], 0
        for _ in range(n):
            if s._conv_ok(key, c):
                s._do_convert(key, c)
                k += 1
        return k

    def test_six_a_week(self):
        p = edited(clock={"start_date": "2026-10-15", "start_minute": 480}, stock={"여정의 인장": 100})
        s = sim(p)
        s.start_session()                                       # 목요일 08:00
        s.session_used = 60.0
        self.assertEqual(self.buy(s, p, "seal_rune", 7), 6)     # 여섯 번까지, 일곱 번째는 막힘
        s.session, s.session_used = 8, 59.0                     # 다음 목요일 08:59
        self.assertEqual(self.buy(s, p, "seal_rune", 7), 0)
        s.session_used = 60.0                                   # 09:00
        self.assertEqual(self.buy(s, p, "seal_rune", 7), 6)

    def test_sale_dates_and_lifetime_limit(self):
        for day, rune, coupon in (("2026-10-14", 0, 0), ("2026-10-15", 6, 0), ("2026-11-11", 6, 0), ("2026-11-12", 0, 18), ("2026-12-17", 0, 18)):
            p = edited(clock={"start_date": day, "start_minute": 600}, stock={"여정의 인장": 200})
            s = sim(p)
            s.start_session()
            self.assertEqual((self.buy(s, p, "seal_rune", 30), self.buy(s, p, "seal_coupon", 30)), (rune, coupon), day)
            if coupon:
                s.session += 60                                 # 두 달 뒤에도 늘지 않는다
                self.assertEqual(self.buy(s, p, "seal_coupon", 5), 0)

    def test_two_assumptions_cost_differently(self):
        """재료를 내지 않는 가정과 원래 재료를 1회 내는 가정. 둘 다 실패가 없다."""
        cost = {"골드(캐릭터 귀속)": 107000, "고급 강화의 비약": 8, "뉴에라의 강화석": 8}           # G68 115레벨 +13
        for plan, own in (("rune1_direct", 0), ("rune1_sure", 1)):
            p = edited(clock={"start_date": "2026-10-15"}, pol={"alt_plan": plan},
                       stock={"여정의 인장": 1, "골드(캐릭터 귀속)": 107000, "고급 강화의 비약": 8, "뉴에라의 강화석": 8})
            s = sim(p, timing=None)
            self.assertIn("weapon115_t@13", s.done)
            self.assertEqual(s.enh.get("weapon115_t@13", {}).get("fails", 0), 0)
            paid = Counter()
            for (_t, _s, src, cur, q) in s.ledger_out:
                if src == "weapon115_t@13":
                    paid[p["currencies"][cur]["name"]] += q
            self.assertEqual(dict(paid), dict({"+13강 강화의 룬 (오르나 무기, 방어구)": 1}, **{k: v for k, v in cost.items() if own}), plan)

    def test_only_from_plus_12_and_not_twice(self):
        """룬 한 개는 한 부위의 +13에 한 번. 이미 +13인 부위에는 쓰지 않고, 여섯 부위에 여섯 개다."""
        p = edited(clock={"start_date": "2026-10-15"}, pol={"alt_plan": "rune6_direct"}, stock={"여정의 인장": 20})
        s = sim(p, timing=None)
        self.assertEqual(s.conv_total["seal_rune"], 6)
        self.assertEqual({k[0]: n for k, n in s.alt_n.items()}, {f"{t}115_t@13": 1 for t in ("weapon", "head", "chest", "legs", "hands", "feet")})
        self.assertEqual({k.split("@")[1] for k in s.done}, {"13"})
        self.assertEqual({a["investment"].split("@")[1] for a in p["policies"]["alt_plans"]["rune6_direct"]}, {"13"})
        self.assertEqual(s.bal[item(p, "+13강 강화의 룬 (오르나 무기, 방어구)")], 0)

    def test_base_runs_use_no_unverified_effect(self):
        """기준안과 세 통합안의 거래에 룬·쿠폰·정령석·인챈트 상자가 한 건도 없다. 살 수 있게 되는 시각만 잰다."""
        for name, keys in ((A, ("N01", "N02", "N03")), (B, ("M01", "M02", "M03"))):
            for key in keys:
                self.assertEqual(cond_pack(name, key)["policies"]["alt_plan"], "none")
                for r in records(name, key, 2):
                    self.assertFalse({t[2] for t in r["tx"]} & {"seal_rune", "seal_coupon", "seal_jewel", "seal_enchant"}, key)
                    self.assertFalse([g for g in r["glog"] if g[3] == "alt"], key)
        for name in (A, B):
            for e in source(name)[1]["evidence"]:
                if e["status"] == "UNVERIFIED":
                    self.assertIsNone(e.get("value"), e["key"])         # 0원·100%로 채우지 않는다
                    self.assertTrue(e.get("why"), e["key"])

    def test_delayed_boxes_are_recorded(self):
        """쿠폰을 앞세우면 인장 3개가 모일 때까지 재료 상자(인장 1개) 교환을 미루고, 그 처음 시각과 횟수를 남긴다."""
        for plan, delayed in (("coupon_sure", True), ("none", False)):
            p = edited(pol={"alt_plan": plan}, stock={"여정의 인장": 2, "골드": 10 ** 6, "고급 강화의 비약": 8}, convs=["seal_coupon", "seal_box"])
            s = sim(p, timing=None)
            self.assertEqual(s.conv_total["seal_box"] == 0, delayed)
            self.assertEqual("seal_box" in s.delayed, delayed)
            s.bal[item(p, "여정의 인장")] += 1
            s._settle()
            self.assertEqual(s.conv_total["seal_coupon"], int(delayed))


class WalletRules(unittest.TestCase):
    """귀속 골드를 먼저 쓰고 모자란 만큼 일반 골드(P1259). 거래소는 일반 골드만."""

    def pack(self, price=7000, market=4000):
        p = edited(stock={"골드(캐릭터 귀속)": 6500, "골드": 3500}, convs=[])
        gold = item(p, "골드")
        inv = p["investments"]["weapon115_t@13"]
        inv["cost"] = {gold: price}
        inv["chance"] = {"rate": 1.0}
        p["conversions"]["market"] = {"name": "거래소 구매", "kind": "buy", "trigger": "need", "pay": "free", "inputs": {gold: market},
                                      "outputs": {item(p, "고급 강화의 비약"): 1}, "status": "assumed"}
        return p, gold, item(p, "골드(캐릭터 귀속)")

    def test_bound_first_then_free(self):
        p, gold, bound = self.pack()
        s = sim(p)
        s.invest("weapon115_t@13")
        self.assertEqual((s.bal[bound], s.bal[gold]), (0, 3000))
        self.assertEqual([(c, q) for (_t, _s, src, c, q) in s.ledger_out if src == "weapon115_t@13"], [(bound, 6500), (gold, 500)])

    def test_market_refuses_bound_gold(self):
        """합치면 10,000이지만 일반은 3,500뿐: 4,000짜리는 사지 못하고 잔고도 그대로다. 총액 부족과 다른 사유로 남는다."""
        p, gold, bound = self.pack()
        s = sim(p)
        self.assertFalse(s._conv_ok("market", p["conversions"]["market"]))
        s._convert()
        self.assertEqual((s.bal[bound], s.bal[gold], s.conv_total["market"]), (6500, 3500, 0))
        s.invs["weapon115_t@14"] = dict(s.invs["weapon115_t@14"], requires=[])                        # 비약이 필요한 투자를 기다리게 한다
        s._convert()
        self.assertIn("market", s.free_short)
        p2, _g, _b = self.pack(market=3500)
        s2 = sim(p2)                                            # 일반 골드만큼이면 산다: 귀속 골드는 그대로 남는다
        self.assertEqual((s2.conv_total["market"], s2.bal[gold], s2.bal[bound]), (1, 0, 6500))

    def test_other_characters_bound_gold(self):
        """귀속 골드는 받은 캐릭터의 것이다."""
        p, gold, bound = self.pack(price=7000)
        s = sim(p)
        s.bound["other"], s.bound[s.active] = s.bound[s.active], 0
        self.assertEqual((s.have(gold), s.have(bound)), (3500, 0))
        self.assertFalse(s.affordable("weapon115_t@13"))

    def test_battle_ratio(self):
        """코어를 쓰지 않은 완수의 귀속 비율: 아르드리 85 · 오르나 65 · 붉은 달 75 · 니플헤임 75 · 기사단 75(P1259)."""
        p = edited(pol={"entry_gate": False})
        gold, bound = item(p, "골드"), item(p, "골드(캐릭터 귀속)")
        for c, pct in (("raid110_1", 85), ("raid115_4", 65), ("redmoon_3", 75), ("niflheim", 75), ("knight", 75), ("squad_1", 75)):
            r = next(r for r in p["reward_rules"].values() if r["content"] == c and gold in (r.get("grant") or {}))
            total = r["grant"][gold]
            s = sim(p)
            s.attempt(c, success=True)
            b, f = got(s, bound), got(s, gold)
            self.assertEqual((b + f, b), (total, total * pct // 100), c)
        self.assertEqual(next(r["grant"][gold] for r in p["reward_rules"].values() if r["content"] == "knight" and gold in r["grant"]), 211200)

    def test_level_gold_once_and_bound(self):
        """105·110·115레벨 귀속 200만씩(P1261). P1259의 100만에 더하지 않고, 이야기 전투마다 다시 주지 않는다."""
        p = cond_pack(A, "N01")
        gold, bound = item(p, "골드"), item(p, "골드(캐릭터 귀속)")
        for r in records(A, "N01", 2):
            lv = [(t[2], t[3], t[4]) for t in r["tx"] if not t[1] and t[2].startswith("lv") and t[3] in (gold, bound)]
            self.assertEqual(sorted(lv), [("lv105_gift", bound, 2000000), ("lv110_gift", bound, 2000000), ("lv115_gift", bound, 2000000)])
            story = [t for t in r["tx"] if not t[1] and t[2].startswith("R/s") and t[2][3].isdigit() and t[3] in (gold, bound)]
            self.assertTrue(story)
            self.assertEqual(len(story), len({t[2] for t in story}))                                     # 첫 완수 한 번뿐
            self.assertEqual({t[3] for t in story}, {bound})    # 표에 없는 전투의 완수 골드는 전부 귀속(P1259)
        self.assertFalse([1 for c in p["claims"].values() if (c.get("grant") or {}).get(gold) == 3000000])

    def test_gold_only_changes_no_time(self):
        """일반 골드만 쓰는 소비처가 없으면 지갑을 나눠도 활동과 시각이 같다. 잔고의 합도 같다."""
        for x, y in zip(records(A, "F00", 2), records(A, "A04", 2)):
            act = lambda r: [a[:4] + a[5:] for a in r["acts"]]     # a[4]는 원장 줄 번호: 지갑이 둘이면 한 결제가 두 줄일 수 있다
            self.assertEqual((act(x), x["first"], x["invo"]), (act(y), y["first"], y["invo"]))
            p = cond_pack(A, "A04")
            two = {item(p, "골드"), item(p, "골드(캐릭터 귀속)")}
            net = lambda r: sum(-t[4] if t[1] else t[4] for t in r["tx"] if t[3] in two)
            self.assertEqual(net(x), net(y))
            self.assertTrue(any(t[3] == item(p, "골드(캐릭터 귀속)") for t in y["tx"]))

    def test_plain_elixir_is_not_advanced(self):
        """「강화의 비약」이 아무리 많아도 「고급 강화의 비약」이 드는 115레벨 강화는 하지 못한다."""
        p = edited(stock={"골드": 10 ** 7, "강화의 비약": 10 ** 4, "뉴에라의 강화석": 10 ** 4})
        s = sim(p)
        self.assertFalse(s.affordable("weapon115_t@13"))
        s.bal[item(p, "고급 강화의 비약")] = 8
        self.assertTrue(s.affordable("weapon115_t@13"))


class GateRules(unittest.TestCase):
    """입장 조건: 장비를 바꾸거나 효과가 끝나면 다시 판정한다. 값은 P1117·P1181·P971·P1055."""

    NEED = {"raid110_1": 4400, "raid110_2": 4500, "raid110_3": 4600, "raid110_4": 4700, "raid110_5": 4800, "raid115_1": 5600, "raid115_2": 5600,
            "raid115_3": 5900, "raid115_4": 6150, "redmoon": 5600, "redmoon_2": 5600, "redmoon_3": 5600, "redmoon_4": 5600, "knight": 7150, "special": 7550}
    ADDL = {"weapon110_t": (2610, [330, 330, 330]), "weapon115_t": (3000, [250, 250, 250]), "head115_t": (600, [50, 50, 50]), "feet115_t": (600, [50, 50, 50])}

    def test_official_numbers(self):
        for name, key in ((A, "N01"), (B, "M01")):
            p = cond_pack(name, key)
            self.assertEqual({k: [e["min"] for e in c["entry"] if e["use"]][0] for k, c in p["contents"].items() if c.get("entry")},
                             {k: v for k, v in self.NEED.items() if k in p["contents"]})
            for c in p["contents"].values():
                self.assertTrue(all(e["stat"] == "addl" for e in c.get("entry") or [] if e["use"]))     # 내 값을 모르는 능력치로 막지 않는다
        p = cond_pack(A, "N01")
        for t, (start, steps) in self.ADDL.items():
            st = {d["growth_stage"]: d for d in p["investments"].values() if d.get("growth_target") == t}
            g = next(iter(st.values()))["effects"][0]["gear"]
            self.assertEqual(sum(e["value"] for e in p["gear"][g]["effects"] if e["stat"] == "addl"), start, t)
            self.assertEqual([st[s]["effects"][0]["value"] for s in sorted(st)], steps[:len(st)], t)

    def test_short_by_one_then_open_then_income(self):
        """1이 모자라면 들어가지 못하고 보상도 없다. 투자로 채운 뒤 들어가 이겨야 처음 수입이 생긴다."""
        p = edited()
        for e in p["contents"]["raid115_4"]["entry"]:
            if e["stat"] == "addl":
                e["min"] = 6001                                 # 시작 추가피해 3,000 + 600×5 = 6,000
        inv = p["investments"]["weapon115_t@13"]
        inv["cost"], inv["chance"] = {}, {"rate": 1.0}
        s = sim(p)
        s.start_session()
        self.assertEqual(s.entry_short("raid115_4"), {"addl": 1})
        n, bal = len(s.ledger_in), Counter(s.bal)
        with self.assertRaises(EntryRejected):
            s.attempt("raid115_4", success=True)
        self.assertEqual((len(s.ledger_in), s.bal, s.play), (n, bal, 0.0))
        self.assertNotIn("raid115_4", s.open_contents())
        s.invest("weapon115_t@13")
        s._settle()
        self.assertEqual((s.entry_short("raid115_4"), s.stat("addl")), ({}, 6250))
        self.assertFalse([x for x in s.ledger_in if x[2].startswith("R/raid115_4/")])                    # 열렸다고 받지 않는다
        s.attempt("raid115_4", success=True)
        self.assertTrue([x for x in s.ledger_in if x[2].startswith("R/raid115_4/")])

    def test_replaced_gear_is_not_added_twice(self):
        """+13까지 키운 110 무기를 115 무기로 바꾸면 옛 무기와 그 강화분은 합에서 빠진다."""
        p = edited(A, "N01")
        s = sim(p)
        for g in ("w110", "head110", "chest110", "legs110", "hands110", "feet110"):
            s._give_gear(g, "test")
        s._equip_update()
        self.assertEqual(s.stat("addl"), 2610 + 350 * 5)
        s.char[s.active]["bonus"][("w110", "addl", "none")] += 330
        self.assertEqual(s.stat("addl"), 2940 + 350 * 5)
        s._give_gear("w115", "test")
        s._equip_update()
        self.assertEqual(s.char[s.active]["equipped"]["weapon"], "w115")
        self.assertEqual(s.stat("addl"), 3000 + 350 * 5)

    def test_buff_does_not_stack_and_expires(self):
        """같은 이름의 기간 효과는 시각만 갱신하고, 끝나면 입장이 다시 막힌다."""
        p = edited(clock={"start_minute": 600}, minutes=600)
        s = sim(p)
        s.start_session()
        b = {"id": "scroll", "stat": "addl", "line": "none", "value": 150, "minutes": 30}
        s._add_buff("x", b)
        s._add_buff("y", b)
        self.assertEqual(s.stat("addl"), 6150)
        self.assertEqual(s.entry_short("raid115_4"), {})
        s.session_used = 29.0
        self.assertEqual(s.entry_short("raid115_4"), {})
        s.session_used = 30.0
        self.assertEqual((s.stat("addl"), s.entry_short("raid115_4")), (6000, {"addl": 150}))

    def test_account_growth_counts_once_for_each_character(self):
        """내실처럼 계정이 함께 쓰는 능력치는 캐릭터를 바꿔도 한 번만 더한다."""
        p = edited()
        p["investments"]["weapon115_t@13"] = dict(p["investments"]["weapon115_t@13"], scope="account", cost={}, chance={"rate": 1.0}, requires=[],
                                                  effects=[{"stat": "addl", "line": "none", "value": 100}])
        s = sim(p)
        base = s.stat("addl")
        s.invest("weapon115_t@13")
        self.assertEqual(s.stat("addl"), base + 100)
        s._sync()
        s._settle()
        self.assertEqual(s.stat("addl"), base + 100)

    def test_cyclic_gate_is_an_error(self):
        """부족을 채울 재료가 막힌 전투에서만 나오면 영원히 열리지 않는다: 실행하지 않고 오류로 알린다."""
        p = edited()
        key = item(p, "크리티컬 +1 정령석")
        p["conversions"].pop("seal_jewel")
        p["reward_rules"]["R/raid115_4/key"] = {"content": "raid115_4", "when": "success", "grant": {key: 1}}
        validate_pack(copy.deepcopy(p))
        for i in p["investments"].values():
            i["cost"] = {key: 1}
        with self.assertRaises(PackError) as cm:
            validate_pack(p)
        self.assertIn("순환 입장 조건", str(cm.exception))


class PartRules(unittest.TestCase):
    """방어구 다섯 부위·액세서리 네 부위를 따로 센다."""

    PARTS = ("head", "chest", "legs", "hands", "feet")
    COST = {13: (107000, 8), 14: (123000, 9), 15: (141000, 10)}                 # G68: 골드 · 고급 강화의 비약과 뉴에라의 강화석

    def test_each_part_pays_its_own_cost(self):
        p = cond_pack(A, "N01")
        name = {k: v["name"] for k, v in p["currencies"].items()}
        for t in ("weapon",) + self.PARTS:
            for d in (d for d in p["investments"].values() if d.get("growth_target") == f"{t}115_t"):
                g, n = self.COST[d["growth_stage"]]
                self.assertEqual({name[k]: q for k, q in d["cost"].items()}, {"골드": g, "고급 강화의 비약": n, "뉴에라의 강화석": n})
        for r in records(A, "N01", 2):
            tries = Counter(g[4].split("@")[0] for g in r["glog"] if g[3] in ("ok", "fail") and g[4].endswith("115_t@13"))
            self.assertTrue(set(tries) <= {f"{t}115_t" for t in ("weapon",) + self.PARTS})
            self.assertGreater(len(tries), 1)

    def test_supply_gear(self):
        """110레벨: 무기·방어구 다섯 부위와 액세서리 네 개(+13·+13·+12·+12, P1114). 115레벨: 무기·방어구만(P1181)."""
        p = cond_pack(A, "N01")
        g110, g115 = set(p["claims"]["lv110_gift"]["gear"]), set(p["claims"]["lv115_gift"]["gear"])
        self.assertTrue({f"{k}110" for k in self.PARTS} | {"w110", "ear_110", "belt_110", "ring1_110", "ring2_110"} <= g110)
        self.assertTrue({f"{k}115" for k in self.PARTS} | {"w115"} <= g115)
        self.assertFalse({p["gear"][g]["slot"] for g in g115} & {"ear", "belt", "ring1", "ring2", "accessory"})
        nm = {k: p["gear"][k]["name"] for k in ("ear_110", "belt_110", "ring1_110", "ring2_110")}
        self.assertEqual([("+13" in v, "+12" in v) for v in nm.values()], [(True, False), (True, False), (False, True), (False, True)])

    def test_accessories_stay_110_and_recipes_differ(self):
        base, q = cond_pack(A, "N01"), cond_pack(A, "Q03")
        made = lambda p: {d["makes_gear"]: d for d in p["investments"].values() if d.get("makes_gear")}
        self.assertEqual(made(base), {})
        for r in records(A, "N01", 2):
            worn = {g[4] for g in r["glog"] if g[3] == "gear"}
            self.assertTrue({"ear_110", "belt_110", "ring1_110", "ring2_110"} <= worn)
            self.assertFalse({x for x in worn if x.endswith("_115")})
        name = {k: v["name"] for k, v in q["currencies"].items()}
        common = {"골드": 350000, "매끈한 계승 원석": 3, "단단한 계승 원석": 1}
        want = {"ear_115": {"에메트의 봉인된 힘": 1, "뉴에라의 오브": 35, "뉴에라의 옷감": 20, "뉴에라의 광석": 60},              # P1066
                "belt_115": {"야르니르의 봉인된 힘": 1, "뉴에라의 가죽": 25, "뉴에라의 광석": 60, "뉴에라의 오브": 35},           # P1083
                "ring1_115": {"브레스의 달빛 봉인된 힘": 1, "뉴에라의 옷감": 50, "뉴에라의 광석": 50, "뉴에라의 오브": 35},        # P1097
                "ring2_115": {"브레스의 그림자 봉인된 힘": 1, "뉴에라의 옷감": 50, "뉴에라의 광석": 50, "뉴에라의 오브": 35}}
        self.assertEqual({k: {name[c]: n for c, n in d["cost"].items()} for k, d in made(q).items()}, {k: dict(common, **v) for k, v in want.items()})

    def test_one_part_control_equals_f00(self):
        """대표 1벌을 머리 한 부위로 이름만 바꾼 대조군은 활동과 품목별 수지가 F00과 같다."""
        for x, y in zip(records(A, "F00", 2), records(A, "A07", 2)):
            self.assertEqual((x["acts"], x["first"]), (y["acts"], y["first"]))
            self.assertEqual([[t[0], t[1], t[3], t[4]] for t in x["tx"]], [[t[0], t[1], t[3], t[4]] for t in y["tx"]])


class RouteB(unittest.TestCase):
    """경로 B: 영웅의 길 시즌3 완료 직후의 120레벨(G168). 경로 A의 레벨별 지급을 옮기지 않는다."""

    def test_start_is_the_official_reward(self):
        p = cond_pack(B, "M01")
        name = {k: v["name"] for k, v in p["currencies"].items()}
        stock = {name[k]: q for k, q in p["start_stock"].items()}
        # G168 표 + 105레벨 뉴에라 재료 상자(내용물 10개씩은 가정) + P1261 귀속 200만(표의 100만에 더하지 않는다)
        self.assertEqual(stock, {"강화의 비약": 300, "뉴에라의 강화석": 210, "자르딘 강철": 60, "봉인의 힘: 파편": 15, "고급 강화의 비약": 5, "AP": 5000,
                                 "골드(캐릭터 귀속)": 2000000, "뉴에라의 옷감": 10, "뉴에라의 가죽": 10, "뉴에라의 광석": 10, "뉴에라의 오브": 10})
        self.assertNotIn("골드", stock)
        self.assertEqual(sorted(p["claims"]["start_gear"]["gear"]),
                         sorted(["w115", "head115", "chest115", "legs115", "hands115", "feet115", "ear_110", "belt_110", "ring1_110", "ring2_110"]))
        self.assertFalse([k for k in p["claims"] if k.startswith("lv")])                                  # 레벨별 지급 없음
        self.assertFalse([k for k in p["contents"] if k in {f"s{i}" for i in range(1, 8)}])
        self.assertEqual(p["levels"]["base"], 120)

    def test_two_gates_chain_in_the_ledger(self):
        """시드 별궁(6,150)과 기사단(7,150)을 요구치 → 투자 → 입장 → 첫 완수 → 보상 → 재투자 순서로 원장에서 확인한다."""
        done = 0
        for r in records(B, "M02", 3):
            g = r["rules"]["gates"]
            self.assertEqual((g["raid115_4"]["blocked"], g["raid115_4"]["short"]), (0.0, {"addl": 150}))
            self.assertEqual(g["knight"]["short"], {"addl": 1150})
            seq = lambda kind, key: next((x[0] for x in r["glog"] if x[3] == kind and x[4] == key), None)
            for c in ("raid115_4", "knight"):
                enter = seq("enter", c)
                income = [n for n, t in enumerate(r["tx"]) if not t[1] and t[2].startswith(f"R/{c}/")]
                if enter is None:
                    self.assertEqual(income, [])
                    continue
                paid = [n for n, t in enumerate(r["tx"]) if t[1] and "115_t@" in t[2] and n < enter]
                self.assertTrue(paid)                           # 투자가 먼저 있다
                self.assertGreaterEqual(income[0], enter)       # 들어갈 수 있게 된 뒤에만 수입
                after = [n for n, t in enumerate(r["tx"]) if t[1] and "115_t@" in t[2] and n > income[0]]
                done += bool(after)
        self.assertGreaterEqual(done, 3)

    def test_no_level_penalty(self):
        """120레벨이 아르드리·오르나를 완수해도 골드가 줄지 않는다(P1259). 지급 규칙은 경로 A와 같다."""
        a, b = cond_pack(A, "N01"), cond_pack(B, "M01")
        for k, r in b["reward_rules"].items():
            if r["content"].startswith("raid1") and k in a["reward_rules"]:
                self.assertEqual({x: r[x] for x in ("grant", "limit", "when", "bound") if x in r}, {x: a["reward_rules"][k][x] for x in ("grant", "limit", "when", "bound") if x in a["reward_rules"][k]}, k)

    def test_special_dungeon_stays_shut(self):
        """무기 +15와 다섯 부위 +15도 3,750 + 750×5 = 7,500이라 스페셜 던전 7,550에 50이 모자란다."""
        p = cond_pack(B, "Q06")
        best = 3750 + 750 * 5
        self.assertEqual((best, self_need := next(e["min"] for e in p["contents"]["special"]["entry"] if e["use"])), (7500, 7550))
        for r in records(B, "Q06", 1):
            self.assertIsNone(r["rules"]["gates"]["special"]["open"])
            self.assertNotIn("special", r["first"])


class CoreBoost(unittest.TestCase):
    """코어 부스트(G157): 110레벨 이상 레이드 하루 10회, 주요 보상 확률 2배. 고급 강화의 비약은 아르드리(G94)·오르나(G154) 모두 대상이다."""

    def test_only_the_elixir_chance_doubles(self):
        for name, base in ((A, "N01"), (B, "M01")):
            x, y = cond_pack(name, base), cond_pack(name, "C1")
            diff = {k for k in x["reward_rules"] if x["reward_rules"][k] != y["reward_rules"][k]}
            self.assertEqual(diff, {f"R/raid110_{i}/elixir" for i in range(1, 6)} | {f"R/raid115_{i}/elixir" for i in range(1, 5)})
            self.assertEqual({y["reward_rules"][k]["chance"] for k in diff if "110" in k}, {0.2})
            self.assertEqual({y["reward_rules"][k]["chance"] for k in diff if "115" in k}, {0.4})
            for k in ("contents", "investments", "conversions", "claims", "start_stock", "policies", "calendar"):
                self.assertEqual(x.get(k), y.get(k), k)

    def test_more_elixir_is_produced_and_spent(self):
        el = item(cond_pack(A, "N01"), "고급 강화의 비약")
        got = {}
        for key in ("N01", "C1"):
            loot = wins = spent = 0
            for r in records(A, key, 4):
                day = Counter()
                for a in r["acts"]:
                    if a[2].startswith(("raid110_", "raid115_")) and a[3]:
                        wins += 1
                        day[int(a[0] // 120)] += 1
                self.assertLessEqual(max(day.values()), 10)                       # 하루 부스트 10회 안
                loot += sum(t[4] for t in r["tx"] if t[1] == 0 and t[3] == el and t[2].endswith("/elixir"))
                spent += sum(t[4] for t in r["tx"] if t[1] == 1 and t[3] == el and "115_t@" in t[2])
            got[key] = (loot / wins, spent)
        self.assertGreater(got["C1"][0], 1.5 * got["N01"][0])
        self.assertGreater(got["C1"][1], 0)


class PolicyRules(unittest.TestCase):
    """투자 순서는 지금 상태로만 정한다. 순서가 다르면 실제로 다른 곳에 먼저 쓴다."""

    def test_closed_content_is_out_of_scope(self):
        """끈 전투의 「첫 완수」는 미달이 아니라 재지 않는 목표다. 마지막 챕터가 그 전투로 끝나면 앞 챕터에서 회차가 끝난다."""
        tempo = source(B)[1]["tempo"]
        on, off = T.spec_of(tempo, cond_pack(B, "M01")), T.spec_of(tempo, cond_pack(B, "Q05"))
        name = lambda s: [s["criteria"][i]["name"] for i in s["steps"]]                        # noqa: E731
        self.assertIn("기사단 첫 완수", name(on))
        self.assertEqual(name(off), [x for x in name(on) if x != "기사단 첫 완수"])
        seen = Counter()
        for r in records(B, "Q05", 6):
            up = [g[1] for g in r["glog"] if g[3] == "ok" and g[4].endswith("115_t@13")]
            seen[len(up) == 6] += 1
            self.assertEqual(r["end"]["reason"] == "cycle_complete", len(up) == 6)              # 여섯 부위 +13이 끝이다
            if len(up) == 6:
                self.assertEqual(r["end"]["actual"], up[-1])
        self.assertGreater(seen[True], 0)

    def stages(self, r):
        return [g[4] for g in r["glog"] if g[3] == "ok" and "115_t@" in g[4]]

    def test_every_goal_keeps_its_own_plan(self):
        """기준마다 정한 계획 분이 엑셀에 그대로 들어간다(챕터 마감으로 대신 채우면 첫 완수의 기한이 달라진다)."""
        want = {A: {"K41": 1200, "K43": 1320, "K53": 1440, "K54": 1440, "K63": 1800, "K64": 1800, "K65": 1920, "K74": 3360, "K81": 6480},
                B: {"B11": 960, "B12": 960, "B21": 2640, "B31": 5160, "B35": 5160, "B41": 7200}}
        for wb, exp in want.items():
            crit = {c["key"]: c for c in source(wb)[1]["tempo"]["criteria"]}
            self.assertEqual({k: crit[k]["plan"] for k in exp}, exp)

    def test_orders_differ_in_the_run(self):
        w, by, en = (self.stages(records(B, k, 2)[0]) for k in ("M01", "M02", "M03"))
        self.assertEqual(w[:3], ["weapon115_t@13", "weapon115_t@14", "weapon115_t@15"])                   # 무기 우선
        self.assertEqual({x.split("@")[1] for x in by[:6]}, {"13"})                                       # 여섯 부위를 +13까지 고르게
        self.assertEqual(en[0], "weapon115_t@13")                                                         # 150 부족을 한 번에 메우는 유일한 투자
        self.assertNotEqual(w, en)

    def test_decision_uses_only_the_present(self):
        """같은 상태면 앞으로의 운(난수열)이 달라도 같은 순서를 고른다."""
        for key in ("M01", "M02", "M03"):
            p = cond_pack(B, key)
            self.assertEqual(*[[s._prio(), s._next_need(s.open_contents())] for s in (sim(p, seed=1), sim(p, seed=999, idx=7))])

    def test_choice_reasons_are_recorded(self):
        r = records(A, "N03", 1)[0]
        self.assertTrue(r["rules"]["choice"])
        self.assertEqual(sum(r["rules"]["choice"].values()), len(r["acts"]))


class Tools(unittest.TestCase):
    """보고 도구: 독립 검산이 틀린 기록을 실제로 잡고, 표본 재현 명령이 본 실행과 같은 투자 순서를 보이고, 보고서가 지금 원본의 것이다."""

    @staticmethod
    def meta(p):
        from tools.heroes51 import audit
        clock = p["calendar"]["clock"]
        m = {"name": {c: v["name"] for c, v in p["currencies"].items()}, "free": False, "clock": clock["on"],
             "start": dt.datetime.fromisoformat(clock["start_date"]), "gate": p["policies"]["entry_gate"]}
        return dict(m, goals=audit.goals(m["name"]))

    def test_audit_catches_wrong_records(self):
        from tools.heroes51 import audit
        p, r = cond_pack(B, "M01"), records(B, "M01", 1)[0]
        m = self.meta(p)
        bad, got, n = audit.sample(r, m)
        self.assertEqual(bad, [])
        self.assertGreater(n["강화 시도"], 0)
        self.assertGreater(n["주간 상자"], 0)
        self.assertGreater(got["115레벨 무기 +13"], 0)
        el = item(p, "고급 강화의 비약")
        x = copy.deepcopy(r)                                                                  # 강화 한 번이 비약 1개를 덜 냈다
        i = next(i for i, t in enumerate(x["tx"]) if t[1] == 1 and t[3] == el and t[2].startswith("weapon115_t@"))
        x["tx"][i][4] -= 1
        self.assertTrue(any("강화 비용" in b for b in audit.sample(x, m)[0]))
        x = copy.deepcopy(r)                                                                  # 같은 레이드를 하루 두 번 이겼다
        a = next(a for a in x["acts"] if a[2] == "raid115_1" and a[3])
        x["acts"].append(list(a))
        self.assertIn("하루 한도 초과", audit.sample(x, m)[0])
        x = copy.deepcopy(r)                                                                  # 입장 능력치가 모자란 날에 이겼다
        x["acts"].insert(0, [0.0, 0.0, "raid115_4", True, 0, 1])
        self.assertTrue(any(b.startswith("입장 raid115_4") for b in audit.sample(x, m)[0]))
        x = copy.deepcopy(r)                                                                  # 지난주 오르나 완수가 모자란데 주간 상자를 받았다
        x["acts"] = [a for a in x["acts"] if not (a[2].startswith("raid115_") and a[5] <= 7)]
        self.assertIn("주간 레이드 보상", audit.sample(x, m)[0])

    def test_sample_story_is_the_same_run(self):
        from tools.heroes51 import sample
        pack, r = sample.run(B, "M01", 0)
        self.assertEqual(r["tx"], records(B, "M01", 1)[0]["tx"])
        rows = sample.story(pack, r)
        what = [x[2] for x in rows]
        self.assertIn("입장이 막힘", what)
        self.assertLess(what.index("입장이 막힘"), what.index("입장이 열림"))
        shut, opened = rows[what.index("입장이 막힘")], rows[what.index("입장이 열림")]
        self.assertIn("시드 별궁", shut[3])
        paid = [x for x in rows if x[3] == "115레벨 무기 +13" and x[2].endswith("성공")]
        self.assertEqual(paid[0][1], opened[1])                                              # 이 투자가 끝난 때 문이 열린다
        won = next(x for x in rows if x[2] == "첫 완수" and "시드 별궁" in x[3])
        self.assertGreater(won[1], opened[1])
        self.assertTrue([x for x in rows if x[1] > won[1] and "시도" in x[2]])                  # 그 뒤에 다시 투자한다
        t = sample.trail(pack, r, "고급 강화의 비약")
        self.assertEqual(t[-1][5], r["bal"].get(item(pack, "고급 강화의 비약"), 0))

    def test_evidence_counts_both_routes(self):
        """근거표 요약은 두 경로의 규칙을 합쳐 센다: 경로 B에만 있는 규칙이 빠지지 않고, 한쪽에서라도 발동했으면 발동으로 센다."""
        from tools.heroes51 import report as RP
        row = lambda key, status, stage: {"key": key, "name": key, "status": status, "stage": stage, "why": "-"}            # noqa: E731
        res = {"a_plan": [row("둘다", "OFFICIAL", "이 실행에서는 발동 없음"), row("A만", "ASSUMPTION", "시험으로 확인")],
               "b_all": [row("둘다", "OFFICIAL", "발동 확인"), row("B만", "UNVERIFIED", "실행에 쓰지 않음")]}
        rows, cnt, gap = RP.evidence(mock.Mock(res=lambda g, _c: {"evidence": res[g]}))
        self.assertEqual([(e or f)["key"] for e, f in rows], ["둘다", "A만", "B만"])
        body = {r.split(" | ")[0].strip("| "): [int(v) for v in r.strip(" |").split(" | ")[1:]] for r in cnt[2:] if r}
        self.assertEqual((body["공식"], body["미확인"], body["합계"]), ([1, 1, 0, 0, 0], [1, 0, 0, 0, 1], [3, 1, 0, 1, 1]))
        self.assertTrue(any("B만" in r for r in gap))

    def test_day_at_the_end_of_a_session(self):
        """접속 끝과 다음 접속 시작은 분이 같다: 전투를 마치며 생긴 줄은 그날, 접속하자마자 생긴 줄은 다음 날이다(표본 도구와 보고서가 함께 쓴다)."""
        from tools.heroes51 import sample
        r = {"acts": [[0, 60, "x", True, 0, 1], [60, 60, "x", True, 0, 1], [120, 60, "x", True, 0, 2]], "ses": [0, 120],
             "tx": [[120, 0, "x", "m", 1, "p", 1], [120, 0, "주간", "m", 9, "p", 1]], "glog": []}
        self.assertEqual(sample.clock(r)(120), (120, 1))                                      # 실제 시각이 없는 원본: 그 순간 끝난 전투의 날
        self.assertEqual(sample.clock(r)(130), (120, 2))
        r["rules"] = {"ses_pos": [[0, 0], [1, 0]]}                                            # 두 번째 접속은 원장 1번 줄부터
        self.assertEqual([sample.clock(r)(120, tx=n) for n in (0, 1)], [(120, 1), (120, 2)])
        for key in ("F00", "N01"):                                                            # 화면 집계와 줄마다 같은 날
            p = cond_pack(A, key)
            for r in records(A, key, 2):
                line, at, seen = T.Line(r, p, T.index_of(p)), sample.clock(r), 0
                for n, x in enumerate(r["tx"]):
                    self.assertEqual(at(x[0], tx=n)[1], line.day_tx(n, x[0]), (key, x))
                    seen += at(x[0])[1] != max(i for i, v in enumerate(r["ses"], 1) if v <= x[0] + 1e-6)
                want = Counter((e[4], str(e[6]), e[3]) for e in line.ev if e[4] in ("ok", "gate", "enter"))
                self.assertEqual(Counter((e[3], str(e[4]), at(e[1], gl=j)[1]) for j, e in enumerate(r["glog"]) if e[3] in ("ok", "gate", "enter")), want)
                self.assertGreater(seen, 0, key)

    def test_investment_that_opens_a_battle(self):
        """투자가 연 전투: 최소값을 넘긴 투자 하나에만 세고, 나중에 적힌 성공과 보급 장비만으로 열린 전투는 세지 않는다."""
        from tools.heroes51 import report as RP
        inv = lambda name, v: {"name": name, "effects": [{"stat": "s", "value": v}]}                         # noqa: E731
        gate = lambda name, v: {"name": name, "entry": [{"stat": "x", "min": 9, "use": False}, {"stat": "s", "min": v, "use": True}]}    # noqa: E731
        pack = {"currencies": {"m": {"name": "재료"}}, "investments": {"a": inv("가", 100), "b": inv("나", 50), "c": inv("다", 100)},
                "contents": {"low": gate("낮은 문", 1000), "mid": gate("가운데 문", 1100), "high": gate("높은 문", 1150)}}
        log = [[1, 5, "p", "fail", "a", None], [2, 10, "p", "ok", "a", None], [3, 10, "p", "ok", "b", None],
               [4, 10, "p", "enter", "low", {"s": 1150}], [5, 10, "p", "enter", "mid", {"s": 1150}], [6, 10, "p", "enter", "high", {"s": 1150}],  # 1000 → 가 1100 → 나 1150
               [7, 20, "p", "enter", "mid", {"s": 1100}], [8, 20, "p", "ok", "c", None]]                                                   # 입장이 먼저 적혔다: 「다」의 몫이 아니다
        rec = {"acts": [[0, 5, "low", True, 0, 1], [5, 5, "low", True, 0, 1], [10, 10, "low", True, 0, 1]], "ses": [0], "glog": log,
               "tx": [[5, 1, "a", "m", 8, "p", 1], [10, 1, "a", "m", 8, "p", 1], [10, 1, "b", "m", 9, "p", 1], [20, 1, "c", "m", 10, "p", 1], [20, 0, "a", "m", 99, "p", 1]]}
        idle = {"acts": [], "ses": [0], "glog": [], "tx": []}
        with mock.patch.object(RP, "raws", return_value=(pack, iter([rec, idle]))):
            got = {r["name"]: r for r in RP.invested(mock.Mock(n=2), "묶음", "조건")}
        self.assertEqual({k: (r["n"], r["play"], r["day"], r["tries"], r["ok"], r["cost"], r["open"]) for k, r in got.items()}, {
            "가": (1, 5, 1, 2, 1, [("재료", 8.0)], [("가운데 문", 1)]), "나": (1, 10, 1, 1, 1, [("재료", 4.5)], [("높은 문", 1)]), "다": (1, 20, 1, 1, 1, [("재료", 5.0)], [])})
        self.assertEqual(list(got), ["가", "나", "다"])

    def test_report_belongs_to_this_source(self):
        """보고서와 비교 엑셀은 지금 커밋된 두 원본·엔진·집계 판의 1,000명 실행에서 만든 것이다(원본만 바꾸고 옛 결과를 두지 않는다)."""
        import hashlib
        from growthsim.xlsx import read_book
        from tools.heroes51 import report
        text = report.OUT.read_text(encoding="utf-8")
        for name in (A, B):
            self.assertIn(hashlib.sha256((W.WB_DIR / name).read_bytes()).hexdigest(), text)
        self.assertIn(f"| {W.ENGINE} · {T.CALC} |", text)
        self.assertIn("조건 × 유형마다 1,000명", text)
        self.assertIn("| 기술 중단 · 수지 불일치 | 0명 · 0건 |", text)
        book = read_book(report.BOOK.read_bytes())
        self.assertEqual(list(book.sheets), ["차수비교", "조건비교", "성장순서표", "실제투자", "규칙근거", "조건이력", "재현명령"])


class Baseline(unittest.TestCase):
    """50차 결과는 그대로 두고, F00이 같은 거래를 다시 만든다."""

    def test_f00_is_the_50_run(self):
        old = E.build(source("heroes_kr_supply_50.xlsx")[2], source("heroes_kr_supply_50.xlsx")[3],
                      E.list_conditions(source("heroes_kr_supply_50.xlsx")[1]["economy"])[0], E.run_config(source("heroes_kr_supply_50.xlsx")[1]["economy"]))[0]
        for x, y in zip(R.simulate(old, COHORT, "gear_first", 4801, 0, 3), records(A, "F00", 3)):
            for k in ("tx", "acts", "first", "invo", "play", "end", "cut"):
                self.assertEqual(x.get(k), y.get(k), k)

    def test_f00_repeats_the_rune_question(self):
        """지시서의 표본 0: +13을 두 번 시도(1249·1684분)해 골드 214,000·고급 비약 16·강화석 16을 쓰고, 그 앞에 115 액세서리 제작을 먼저 결제한다."""
        r, p = records(A, "F00", 1)[0], cond_pack(A, "F00")
        name = {k: v["name"] for k, v in p["currencies"].items()}
        pay = defaultdict(Counter)
        for t in r["tx"]:
            if t[1] and t[2] == "weapon115_t@13":
                pay[t[0]][name[t[3]]] += t[4]
        self.assertEqual(len(pay), 2)
        self.assertEqual(sum(pay.values(), Counter()), Counter({"골드": 214000, "고급 강화의 비약": 16, "뉴에라의 강화석": 16}))
        craft = min(n for n, t in enumerate(r["tx"]) if t[1] and t[2] == "craft_c115_t@1")
        self.assertLess(craft, min(n for n, t in enumerate(r["tx"]) if t[1] and t[2] == "weapon115_t@13"))
        self.assertNotIn("craft_c115_t@1", {t[2] for t in records(A, "N01", 1)[0]["tx"]})

    def test_first_clear_counts_waiting(self):
        """콘텐츠 첫 성공 시각은 활동의 시작 분 + 소요 분이다(기다린 시간 포함). 48·50차 기록은 소요 분만 더해 이르게 적었다."""
        waited = 0
        for name, key in ((A, "N01"), (B, "M01")):
            for r in records(name, key, 2):
                want = {}
                for a in r["acts"]:
                    if a[3] and a[2] not in want:
                        want[a[2]] = a[0] + a[1]
                self.assertEqual({k: round(v, 4) for k, v in r["first"].items()}, {k: round(v, 4) for k, v in want.items()})
                waited += r["end"]["idle_minutes"] > 0
        self.assertGreater(waited, 0)

    def test_ledger_and_repeat(self):
        """표본마다 처음 + 유입 - 유출 = 마지막 잔고, 어느 때도 음수가 없다. 같은 표본을 다시 돌리면 글자까지 같다."""
        for name, key in ((A, "N01"), (B, "M02")):
            again = R.simulate(cond_pack(name, key), COHORT, "gear_first", 4801, 1, 1)[0]
            self.assertEqual(json.dumps(again, sort_keys=True), json.dumps(records(name, key, 2)[1], sort_keys=True))
            for r in records(name, key, 2):
                bal = Counter(r["open"])
                for t in r["tx"]:
                    bal[t[3]] += -t[4] if t[1] else t[4]
                    self.assertGreaterEqual(bal[t[3]], 0, t)
                self.assertEqual({k: v for k, v in bal.items() if v}, {k: v for k, v in r["bal"].items() if v})


class Percentiles(unittest.TestCase):
    def test_94_of_100(self):
        """100명 중 94명이 이루면 P90은 있고 P95는 「관측 내 미도달」이다. 평균은 달성자 평균이라 부른다."""
        s = T.time_stats([float(i) for i in range(1, 95)], 100)
        self.assertEqual((s["achieved"], s["p50"], s["p90"], s["p95"]), (94, 50.0, 90.0, None))
        self.assertAlmostEqual(s["mean"], sum(range(1, 95)) / 94)


def wait(api, rid, sec=240):
    t0 = time.time()
    while api.job(rid)["state"] in ("queued", "running"):
        if time.time() - t0 > sec:
            raise AssertionError("실행이 끝나지 않음")
        time.sleep(0.1)
    return api.job(rid)


class Web(unittest.TestCase):
    """웹 경로: 시작 화면의 원본 → 본 실행 → 성장 순서표 → 한 줄 상세 → 원본 엑셀 행 → 엑셀 값 바꾸기."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=2)
        cls.app.fixtures = False                                # serve()의 기본값과 같다
        cls.rid = cls.app.tempo.run({"source": "ex-heroes_kr_route_b", "keys": ["M01", "M03"], "cohorts": [COHORT], "samples": 6})["run"]
        assert wait(cls.app.tempo, cls.rid)["state"] == "done"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_only_mabinogi_examples_are_shown(self):
        """제품 목록에는 마영전 원본만 나온다. 회귀 시험용 원본은 시험용으로 켠 서버에서만 보인다."""
        own = [s for s in self.app.roadmap.list_sources()["sources"] if s["id"].startswith("ex-")]
        self.assertTrue(own)
        self.assertTrue(all("heroes_kr" in s["id"] for s in own), [s["id"] for s in own])
        self.assertEqual(own[0]["id"], "ex-heroes_kr_route_a")
        self.assertFalse([f for f in self.app.store.list_flows(examples=self.app.fixtures) if f.get("example")])

    def test_step_table(self):
        s = self.app.tempo.result(self.rid, "M01", COHORT)["summary"]
        rows = s["steps"]["rows"]
        self.assertEqual([r["plan"] for r in rows], sorted(r["plan"] for r in rows))                     # 시간순
        for r in rows:
            self.assertEqual(r["n"], 6)
            self.assertEqual(r["miss"], 6 - r["time"]["play"]["achieved"])
        k = next(r["key"] for r in rows if r["cond"].startswith("시드 별궁"))
        d = self.app.tempo.step(self.rid, k, "M01", COHORT, ref="M03")
        self.assertEqual((d["main"]["n"], d["ref_key"]), (6, "M03"))
        self.assertEqual(d["main"]["flow"]["bad"], 0)
        for x in d["main"]["flow"]["rows"]:
            v = dict(zip([c for c, _n in d["cols"]], x["v"]))
            self.assertAlmostEqual(v["open"] + v["battle"] + v["mission"] + v["shop"] + v["box"] + v["adjust"] -
                                   sum(v[c] for c in ("enhance", "train", "craft", "paid", "opened", "other", "expired")), v["close"], places=2)
        # 표본마다 따로 다시 센다: 시드 별궁 첫 완수 시각
        want = [min(a[0] + a[1] for a in r["acts"] if a[2] == "raid115_4" and a[3]) for r in records(B, "M01", 6)]
        row = next(r for r in rows if r["key"] == k)
        self.assertAlmostEqual(row["time"]["clock"]["mean"], sum(want) / 6, places=2)
        with self.assertRaises(ReviewError):
            self.app.tempo.step(self.rid, "없는목표", "M01", COHORT)
        self.assertEqual(self.app.tempo.step(self.rid, k, "M01", COHORT)["main"]["n"], 6)               # 실패 뒤에도 그대로

    def test_evidence_and_rows(self):
        d = self.app.tempo.result(self.rid, "M01", COHORT)
        ev = {e["key"]: e for e in d["evidence"]}
        self.assertGreater(ev["seal_battle_1"]["fired"], 0)
        self.assertEqual((ev["coupon_effect"]["status"], ev["coupon_effect"]["fired"], ev["coupon_effect"].get("value")), ("UNVERIFIED", 0, None))
        for e in d["evidence"]:
            self.assertIn(e["status"], ("OFFICIAL", "MANUAL_QA", "COMMUNITY", "ASSUMPTION", "UNVERIFIED"))
            if e["status"] == "OFFICIAL":
                self.assertTrue(str(e["url"]).startswith("https://heroes.nexon.com/"), e["key"])
            if e["status"] in ("COMMUNITY", "UNVERIFIED"):
                self.assertTrue(e["why"], e["key"])                            # 가설·미확인은 까닭이 있어야 한다
            if e["status"] == "COMMUNITY":
                self.assertFalse(e.get("run_key"), e["key"])                       # 커뮤니티 글의 값은 실행에 넣지 않는다
        r = self.app.tempo.row(self.rid, "seal_box")
        self.assertTrue(r["rows"])
        self.assertTrue(all(x["row"] > 1 and x["sheet"] for x in r["rows"]))
        with self.assertRaises(ReviewError):
            self.app.tempo.row(self.rid, "")

    def test_restart_reads_the_same(self):
        again = App(Path(self.tmp.name), workers=1)
        for ref in (None, "M03"):
            k = self.app.tempo.result(self.rid, "M01", COHORT)["summary"]["steps"]["rows"][0]["key"]
            self.assertEqual(json.dumps(again.tempo.step(self.rid, k, "M01", COHORT, ref=ref), sort_keys=True),
                             json.dumps(self.app.tempo.step(self.rid, k, "M01", COHORT, ref=ref), sort_keys=True))

    def test_price_lever(self):
        """화면의 「한 값만 바꿔 비교하기」에 상점 가격이 있고, 그 값 하나만 바뀐다. 0원·없는 품목은 거부한다."""
        seal = item(cond_pack(B, "M01"), "여정의 인장")
        s = self.app.tempo.result(self.rid, "M01", COHORT)["summary"]
        got = [x for c in s["chapters"] for l in self.app.tempo.segment(self.rid, c["key"], "M01", COHORT)["levers"] for x in l["prices"]]
        self.assertIn(("seal_box", seal, 1), {(x["target"], x["item"], x["qty"]) for x in got})
        src = source(B)
        for q, ok in ((5, True), (0, False)):
            c = {"key": "X1", "name": "가격", "vars": [{"var": "변환 비용", "target": "seal_box", "item": seal, "value": str(q)}], "systems": [], "growth": "source"}
            pack, _r, errs, _t = E.build(src[2], src[3], c, E.run_config(src[1]["economy"]))
            self.assertEqual(bool(errs), not ok)
            if ok:
                self.assertEqual(pack["conversions"]["seal_box"]["inputs"], {seal: 5})
                old = dict(cond_pack(B, "M01"), conversions=None)
                self.assertEqual({k: v for k, v in pack.items() if k not in ("conversions", "pack", "provenance")},
                                 {k: v for k, v in old.items() if k not in ("conversions", "pack", "provenance")})

    def test_price_change_goes_all_the_way(self):
        """엑셀에서 재료 상자의 인장 가격을 1 → 100으로 바꿔 올리면 구매 수·재고·원장이 바뀐다. 내보낸 원본을 다시 넣으면 같은 원본이다.
        (1 → 3처럼 조금 올리면 구매 수는 그대로다: 기준안은 인장이 수백 개 남아 상자 값이 제약이 아니기 때문이다.)"""
        from xledit import Book
        b = Book(source(B)[0])
        seal = item(cond_pack(B, "M01"), "여정의 인장")
        b.update("conv_lines", {"conv": "seal_box", "item": seal}, qty=100)
        raw = b.save()
        up = self.app.roadmap.upload({"data": base64.b64encode(raw).decode(), "name": "재료 상자 인장 100.xlsx"})["source"]["id"]
        rid = self.app.tempo.run({"source": up, "keys": ["M01"], "cohorts": [COHORT], "samples": 6})["run"]
        self.assertEqual(wait(self.app.tempo, rid)["state"], "done")
        n = {}
        for name, run in (("old", self.rid), ("new", rid)):
            led = self.app.tempo.ledger(run, "M01", COHORT, idx=0, item=seal)
            rows = [r for r in led["rows"] if r["source"] == "seal_box"]
            n[name] = (len(rows), {r["out"] for r in rows}, led["rows"][-1])
            self.assertTrue(led["identity_ok"])
        self.assertEqual((n["old"][1], n["new"][1]), ({1}, {100}))
        self.assertLess(n["new"][0], n["old"][0])
        self.assertNotEqual(n["old"][2], n["new"][2])
        out = self.app.roadmap.file(up)[0]                      # 화면의 「원본 엑셀 받기」가 주는 파일
        again = self.app.roadmap.upload({"data": base64.b64encode(out).decode(), "name": "다시 넣은 원본.xlsx"})["source"]
        self.assertEqual(W.compile_source(out)["pack"]["conversions"]["seal_box"]["inputs"], {seal: 100})
        self.assertEqual(W.compile_source(self.app.roadmap.file(again["id"])[0])["pack"], W.compile_source(raw)["pack"])


if __name__ == "__main__":
    unittest.main()
