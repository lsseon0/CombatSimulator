"""52차 규칙: 출정 횟수 · 길드 출정 허가증 · 코어 부스트 비약 · 켜고 끄는 지급 · 영웅의 도약(경로 C) · 투자 순서대로 쓰는 선택 상자.

기대값은 P1244(기사단 하루 1회), P1181(하루 1회 성공 제한), G157(코어 하루 10회), P1259(귀속 비율), E67(영웅의 도약 임무 표), G159(와드네 승급 재료),
G70(115레벨 액세서리 비용), P1117·P1132·P1158·P1170(최소 입장 능력치)과 이용자 글 I40641(허가증 하루 3장)에서 손으로 옮겨 적었다.
51차 원본은 비교군으로 그대로 두므로, 고친 결함은 51차 원본에서 틀린 값이 나오는 것까지 함께 확인한다."""
import base64
import bisect
import copy
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import test_heroes51 as H51  # noqa: E402
from growthsim import econ as E  # noqa: E402
from growthsim import flowplan as F  # noqa: E402
from growthsim import tempo as T  # noqa: E402
from growthsim import tempo_run as R  # noqa: E402
from growthsim import wbrun as W52  # noqa: E402
from growthsim import workbook as WB  # noqa: E402
from growthsim.growth import EntryRejected  # noqa: E402
from growthsim.pack import PackError, validate_pack  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402
from tools.heroes52 import market as MK  # noqa: E402

A, B, C = (f"heroes_kr_route_{x}_52.xlsx" for x in "abc")
COHORT, item, sim, at, got, cond_pack, records = H51.COHORT, H51.item, H51.sim, H51.at, H51.got, H51.cond_pack, H51.records
GOLD, BOUND, PERMIT, ELIXIR = "골드", "골드(캐릭터 귀속)", "길드 출정 허가증", "고급 강화의 비약"
ARMOR_BOX = "와드네 승급석 방어구 선택 상자 (귀속)"


def edited(name, key, **kw):
    return H51.edited(name, key, **kw)


def first(rec, kind, key):
    """성장 기록에서 처음 일어난 접속 번호(1부터)."""
    t = next((g[1] for g in rec["glog"] if g[3] == kind and g[4] == key), None)
    return None if t is None else next(i for i, s in enumerate(rec["ses"] + [1e18]) if s > t - 1e-6 or (s >= t and i)) if t else 1


class RunRules(unittest.TestCase):
    """출정 횟수: 이긴 횟수로 세고, 다 쓰면 허가증이 있을 때만 한 번 더 들어간다."""

    def open_all(self, name=B, key="M01", stock=None):
        p = edited(name, key, stock=stock or {})
        for c in p["contents"].values():                       # 이 시험은 횟수만 본다: 입장 능력치는 GateRules가 확인한다
            for e in c.get("entry") or []:
                e["min"] = 0
        p["contents"]["special"]["unlock"] = []
        s = sim(p)
        s.start_session()
        return p, s

    def test_knight_pays_once_a_day(self):
        """51차의 결함: 하루에 세 번 211,200을 줬다(P1244가 하루 1회로 줄이고 금액을 2배로 올린 뒤의 값)."""
        pay = {}
        for name in (H51.B, B):
            p, s = self.open_all(name)
            gold, n = [item(p, GOLD), item(p, BOUND)], 0
            for _ in range(3):
                try:
                    s.attempt("knight", success=True)
                    n += 1
                except EntryRejected:
                    pass
            pay[name] = (n, sum(got(s, g, "R/knight/gold") for g in gold))
        self.assertEqual(pay[H51.B], (3, 633_600))             # 비교군으로 남긴 51차 원본의 틀린 값
        self.assertEqual(pay[B], (1, 211_200))

    def test_second_win_is_refused_and_a_loss_is_not_counted(self):
        p, s = self.open_all()
        s.attempt("raid115_1", success=False)
        self.assertTrue(s.run_left("raid115_1"))               # 「전투 성공 제한」: 져도 줄지 않는다
        s.attempt("raid115_1", success=True)
        n, play = len(s.ledger_in), s.play
        self.assertNotIn("raid115_1", s.open_contents())
        with self.assertRaises(EntryRejected):
            s.attempt("raid115_1", success=True)
        self.assertEqual((len(s.ledger_in), s.play), (n, play))
        at(s, 2, 0)                                            # 다음 날 접속
        self.assertIn("raid115_1", s.open_contents())

    def test_special_dungeon_is_weekly(self):
        p, s = self.open_all()
        self.assertEqual({k: (c["runs"]["count"], c["runs"]["period"]) for k, c in p["contents"].items() if c.get("runs")},
                         {**{k: (1, "day") for k in ["raid110_1", "raid110_2", "raid110_3", "raid110_4", "raid110_5", "raid115_1", "raid115_2", "raid115_3", "raid115_4",
                                                     "redmoon", "redmoon_2", "redmoon_3", "redmoon_4", "knight"]}, "special": (1, "week")})
        s.attempt("special", success=True)
        self.assertEqual([d for d in range(2, 9) if (at(s, d, 0), "special" in s.open_contents())[1]][:1], [8])     # 목요일(2026-12-17) 저녁에 시작 → 다음 목요일 09시가 지난 8일째에 다시 열린다

    def test_permit_buys_one_more_run(self):
        p, s = self.open_all(stock={PERMIT: 2})
        pid = item(p, PERMIT)
        s.attempt("raid115_1", success=True)
        self.assertEqual(s.have(pid), 2)                       # 무료 횟수부터 쓴다
        self.assertEqual(s.open_contents()[-1], "raid115_1")   # 허가증이 드는 전투는 맨 뒤
        s.attempt("raid115_1", success=False)
        self.assertEqual(s.have(pid), 2)
        s.attempt("raid115_1", success=True)
        self.assertEqual(s.have(pid), 1)
        self.assertEqual([(a, q) for (_t, _s, a, c, q) in s.ledger_out if c == pid], [("run:raid115_1", 1)])
        s.attempt("knight", success=True)
        with self.assertRaises(EntryRejected):                 # 기사단에 쓸 수 있다는 근거를 찾지 못했다
            s.attempt("knight", success=True)

    def test_permits_are_paid_only_in_the_comparison(self):
        """원본에서는 꺼져 있고, 켠 조건에서만 하루 3장씩 들어온다(이용자 글 I40641)."""
        self.assertNotIn("permit_guild", cond_pack(B, "M01")["claims"])
        p = cond_pack(B, "U3")
        r = records(B, "U3", 1)[0]
        paid = Counter(t[0] for t in r["tx"] if t[3] == item(p, PERMIT) and t[4] > 0 and t[2] == "permit_guild")
        self.assertTrue(paid)
        self.assertEqual({t[4] for t in r["tx"] if t[3] == item(p, PERMIT) and t[2] == "permit_guild"}, {3})
        self.assertGreater(sum(r["rules"]["permits"].values()), 0)
        self.assertEqual(sum(r["rules"]["permits"].values()), sum(-t[4] if t[4] < 0 else t[4] for t in r["tx"] if t[3] == item(p, PERMIT) and str(t[2]).startswith("run:")))

    def test_permits_end_on_the_announced_day(self):
        """공식 공지 N10977: 길드 스킬 「길드 출정 허가증 지급」은 2027-01-07 점검에서 없어진다. 받아 둔 허가증은 그대로 쓴다.
        12-17에 시작한 달력에서 1-07은 22번째 접속이다. 고치기 전에는 관측 끝까지 하루 3장씩 들어왔다."""
        r = records(B, "U3", 1)[0]
        pid = item(cond_pack(B, "U3"), PERMIT)
        pos = [m[0] for m in r["rules"]["ses_pos"]]            # 접속마다 시작할 때의 원장 줄 수 → 몇 번째 접속인가
        ses = [bisect.bisect_right(pos, n) for n, t in enumerate(r["tx"]) if t[3] == pid and t[2] == "permit_guild"]
        self.assertGreater(len(r["ses"]), 30)                  # 1월 7일을 넘겨 관측한 표본이다
        self.assertEqual((len(ses), max(ses)), (21, 21))

    def test_fast_raids_change_only_the_minutes(self):
        a, b = ({k: c["minutes"]["success"] for k, c in cond_pack(B, key)["contents"].items()} for key in ("M01", "U4"))
        self.assertEqual({k: (a[k], b[k]) for k in a if a[k] != b[k]},
                         {**{f"raid110_{i}": (12, 5) for i in range(1, 6)}, **{f"raid115_{i}": (15, 5) for i in range(1, 5)}})

    def test_core_elixir_is_an_extra_draw_with_ten_a_day(self):
        """코어 부스트(G157): 같은 확률을 하루 10회까지 한 번 더. 꺼 둔 원본에는 이 줄이 없다."""
        off, on = cond_pack(B, "M01"), cond_pack(B, "U2")
        self.assertFalse([r for r in off["reward_rules"] if r.endswith("/elixir_core")])
        extra = sorted(r for r in on["reward_rules"] if r.endswith("/elixir_core"))
        self.assertEqual(len(extra), 9)                        # 아르드리 5 + 오르나 4
        for r in extra:
            base = on["reward_rules"][r[:-5]]
            self.assertEqual({k: on["reward_rules"][r].get(k) for k in ("chance", "grant", "when")}, {k: base.get(k) for k in ("chance", "grant", "when")})
        p = copy.deepcopy(on)
        for r in extra:
            p["reward_rules"][r]["chance"] = 1.0
        for c in p["contents"].values():
            c.pop("runs", None)
            for e in c.get("entry") or []:
                e["min"] = 0
        p["cohorts"][COHORT]["session_minutes"] = 600
        s = sim(p)
        s.start_session()
        for i in range(12):
            s.attempt(f"raid115_{i % 4 + 1}", success=True)
        self.assertEqual(sum(1 for x in s.ledger_in if x[2].endswith("/elixir_core")), 10)
        self.assertEqual({k: on["reward_rules"][f"R/{k}/gold"]["bound"] for k in ("raid110_1", "raid115_1")}, {"raid110_1": 70, "raid115_1": 50})     # P1259 코어 사용 열
        self.assertEqual({k: off["reward_rules"][f"R/{k}/gold"]["bound"] for k in ("raid110_1", "raid115_1")}, {"raid110_1": 85, "raid115_1": 65})

    def test_same_run_as_51(self):
        """횟수 표를 더했을 뿐 기준안의 거래·성장·시각은 51차와 한 줄도 다르지 않다."""
        for old, new, key in ((H51.A, A, "N01"), (H51.B, B, "M01")):
            for x, y in zip(records(old, key, 2), records(new, key, 2)):
                self.assertEqual([k for k in x if k != "rules" and x[k] != y[k]], [])

    def test_wrong_runs_are_refused(self):
        for bad in ({"count": 0, "period": "day"}, {"count": 1, "period": "month"}, {"count": 1, "period": "day", "permit": "없는품목"}):
            p = copy.deepcopy(cond_pack(B, "M01"))
            p["contents"]["knight"]["runs"] = bad
            with self.assertRaises(PackError, msg=str(bad)):
                validate_pack(p)


class LeapRules(unittest.TestCase):
    """경로 C: 영웅의 도약 시즌3 임무(E67)와 와드네 승급(G159)."""

    # E67 출정 카테고리에서 손으로 옮긴 줄: (전투, n회째, 품목, 수량)
    MISSION = [("raid115_1", 2, "영웅의 도약 와드네 무기 지원품 상자", 1), ("raid115_2", 2, "냉철의 진격 와드네 헬름", 1), ("raid115_4", 8, "비통한 광분 와드네 부츠", 1),
               ("wadne_1", 2, "스렝의 정수", 1), ("wadne_1", 5, "와드네의 파편: 무기", 1), ("wadne_2", 14, "와드네의 파편: 무기", 2), ("wadne_3", 9, "고르바스의 정수", 1),
               ("wadne_4", 12, "모르간트의 정수", 1), ("wadne_4", 16, "굳건한 와드네의 결정", 2)]
    # G159 승급 재료 가운데 정수(도약이 주는 수와 1:1로 맞아야 하는 전용 재료)
    GATE = {"wadne_1": 7150, "wadne_2": 7250, "wadne_3": 7350, "wadne_4": 7450}

    def test_missions_pay_once_at_the_named_win(self):
        p = cond_pack(C, "L01")
        for k, n, nm, q in self.MISSION:
            r = p["reward_rules"][f"R/{k}/leap_{n}"]
            self.assertEqual((r["when"], r["at_count"], r["grant"]), ("success_count_after", n, {item(p, nm): q}))
        self.assertEqual(Counter(r.split("/")[1] for r in p["reward_rules"] if "/leap_" in r),
                         Counter({**{f"raid115_{i}": 4 for i in range(1, 5)}, **{f"wadne_{i}": 16 for i in range(1, 5)}, **{f"raid110_{i}": 1 for i in range(1, 6)}}))
        for r in records(C, "L01", 2):
            seen = Counter(t[2] for t in r["tx"] if "/leap_" in str(t[2]))
            self.assertLessEqual(max(seen.values()), 1)

    def test_gates_and_upgrade_effects(self):
        p = cond_pack(C, "L01")
        self.assertEqual({k: next(e["min"] for e in p["contents"][k]["entry"] if e["use"]) for k in self.GATE}, self.GATE)
        for k, (first_, step) in {"w120_weapon": (3750, 100), "w120_head": (750, 30)}.items():
            self.assertEqual(p["gear"][f"{k}_g"]["effects"][0]["value"], first_)
            for st in (2, 3):
                self.assertEqual([(e["stat"], e["value"]) for e in p["investments"][f"{k}@{st}"]["effects"]], [("addl", step)])

    def test_exclusive_materials_end_at_zero(self):
        """전용 재료는 임무가 주는 수와 승급이 쓰는 수가 같다: 여섯 부위 중급이 끝나면 남지 않는다. 공용 재화는 남는다."""
        p = cond_pack(C, "L01")
        for r in records(C, "L01", 2):
            last = {g[4] for g in r["glog"] if g[3] == "event"}
            self.assertIn("LE3", last)
            self.assertIn("GSPECIAL", last)                    # 초급 여섯 부위의 추가피해 7,750이 스페셜 던전의 7,550을 넘는다
            left = {p["currencies"][k]["name"]: v for k, v in r["bal"].items() if v}
            for nm in ("스렝의 정수", "스피노스의 정수", "고르바스의 정수", "모르간트의 정수", "와드네 승급석: 무기", ARMOR_BOX, "굳건한 와드네의 결정"):
                self.assertEqual(left.get(nm, 0), 0, nm)
            self.assertGreater(left["자르딘 강철"], 0)

    def test_box_is_opened_for_the_earlier_growth(self):
        """선택 상자 하나와 기다리는 부위 둘: 투자 순서가 앞선 머리의 승급석으로 바꾼다. 표의 순서가 거꾸로여도 같다."""
        for flip in (False, True):
            p = edited(C, "L01", pol={"stage_group": [], "invest_rule": "order"})
            if flip:
                p["conversions"] = dict(reversed(list(p["conversions"].items())))
            s = sim(p, timing="hold")
            for k in ("head", "feet"):
                s.done.add(f"w120_{k}@1") if isinstance(s.done, set) else s.done.__setitem__(f"w120_{k}@1", 0.0)
            s._grant("시험", {item(p, ARMOR_BOX): 1})
            s._settle()
            self.assertEqual((s.have(item(p, "와드네 승급석: 머리 방어구")), s.have(item(p, "와드네 승급석: 발 방어구"))), (1, 0), flip)

    def test_one_part_first_can_run_out_of_missions(self):
        """무기를 먼저 중급까지 올리면 나머지 임무가 요구하는 초급 승급에 쓸 상자를 앞 부위가 써 버린다."""
        p = cond_pack(C, "V1")
        self.assertEqual(p["policies"].get("invest_rule", "order"), "order")
        a, b = records(C, "L01", 2), records(C, "V1", 2)
        done = lambda rs: [sum(1 for g in r["glog"] if g[3] == "event" and g[4] == "LE2") for r in rs]             # noqa: E731
        self.assertEqual((done(a), done(b)), ([1, 1], [0, 0]))

    def test_locked_pages(self):
        """조건 V2(이용자 글 I40642): 앞 페이지를 끝내야 다음 페이지의 보상이 나온다. 페이지 차례는 E67 성장 표의 차례다."""
        p = cond_pack(C, "V2")
        pages = p["policies"]["claim_pages"]
        self.assertEqual([x["name"] for x in pages], ["와드네 장비 준비", "팔찌 제작", "액세서리 강화", "장비 인챈트", "아티팩트 인챈트", "와드네 무기 성장", "와드네 초급 장비 승급",
                                                      "액세서리 강화 II", "장비 인챈트 II", "장비 정령 합성", "무기 연마", "와드네 초급 장비 승급 II"])
        self.assertEqual(sorted(k for x in pages for k in x["claims"]), sorted(k for k in p["claims"] if k.startswith("leap_")))
        at_ = lambda r, kind, key: next((g[1] for g in r["glog"] if g[3] == kind and g[4] == key), None)             # noqa: E731
        for r in records(C, "V2", 2):
            free, last18 = at_(r, "claim", "leap_all_1"), max((at_(r, "ok", f"acc_{k}@18") or 1e9) for k in ("ring1", "ring2", "belt"))
            self.assertGreaterEqual(free, at_(r, "event", "LE1"))                 # 둘째 페이지는 장비 여섯 부위 뒤
            for key in ("leap_all_8", "leap_all_10", "leap_all_11", "leap_21", "leap_23"):
                self.assertGreaterEqual(at_(r, "claim", key) or 1e9, last18, key)
        early = records(C, "L01", 1)[0]
        self.assertLess(at_(early, "claim", "leap_all_10"), at_(early, "ok", "acc_ring1@18") or 1e9)      # 잠그지 않으면 액세서리와 관계없이 받는다
        bad = copy.deepcopy(p)
        bad["policies"]["claim_pages"][0]["claims"] = ["없는수령"]
        with self.assertRaises(PackError):
            validate_pack(bad)

    def test_accessory_cost_and_pity(self):
        """G70 115레벨 액세서리 +17: 골드 901,000 · AP 300 · 파편 6 · 비약 1 · 옷감 14, 15%에서 시작해 열 번 실패하면 확정."""
        p = cond_pack(C, "L01")
        d = p["investments"]["acc_ring1@17"]
        self.assertEqual({p["currencies"][k]["name"]: v for k, v in d["cost"].items()}, {GOLD: 901_000, "AP": 300, "봉인의 힘: 파편": 6, ELIXIR: 1, "뉴에라의 옷감": 14})
        self.assertEqual((d["chance"]["rate"], d["chance"]["after_fail"]), (0.15, [0.17, 0.18, 0.19, 0.2, 0.21, 0.22, 0.23, 0.24, 0.25, 1]))

    def test_event_route_is_separate(self):
        """경로 A·B에는 도약 보상이 없다."""
        for name, key in ((A, "N01"), (B, "M01")):
            p = cond_pack(name, key)
            self.assertFalse([k for k in list(p["claims"]) + list(p["reward_rules"]) if "leap" in k])


class ComingRules(unittest.TestCase):
    """날짜가 정해진 변경(N10977·P1267): 2027-01-07부터 미션 횟수가 줄고, 지난주 실적으로 받는 주간 레이드 보상은 01-14부터 새 횟수로 센다."""
    # 미션: (전투 묶음, 바뀌기 전 횟수, 뒤 횟수, 바뀌는 접속일). 접속일은 12-17을 1로 센다
    WANT = {"mission_week_ardri": ("raid110_", 10, 7, 22), "mission_week_orna": ("raid115_", 10, 7, 22), "mission_week_redmoon": ("redmoon", 5, 4, 22),
            "mission_month_orna": ("raid115_", 30, 20, 22), "week_raid_orna": ("raid115_", 10, 7, 29)}

    def test_only_the_comparison_changes(self):
        for name, key in ((A, "N01"), (B, "M01")):
            old, new = cond_pack(name, key)["claims"], cond_pack(name, "U7")["claims"]
            self.assertFalse([k for k in old if k.endswith("_next")])
            for k, (_g, a, b, _d) in self.WANT.items():
                self.assertEqual((old[k]["mission"]["count"], new[k]["mission"]["count"], new[f"{k}_next"]["mission"]["count"]), (a, a, b), k)
                self.assertEqual(old[k]["grant"], new[f"{k}_next"]["grant"])
            self.assertEqual({k: v for k, v in new.items() if k.removesuffix("_next") not in self.WANT}, {k: v for k, v in old.items() if k not in self.WANT})

    def test_rewards_switch_on_the_day(self):
        """거래 기록에서 직접 센다: 그 주(달)에 이긴 횟수가 언제 요구 횟수에 닿았는가."""
        for r in records(B, "U7", 2):
            pos = [m[0] for m in r["rules"]["ses_pos"]]                                             # 접속마다 시작할 때의 원장 줄 수
            day = lambda n: bisect.bisect_right(pos, n)                                             # noqa: E731
            week, month = (lambda d: (d - 1) // 7), (lambda d: 0 if d < 16 else 1 if d < 47 else 2 if d < 75 else 3)     # 12-17은 목요일, 1-01은 16일째
            free = item(cond_pack(B, "U7"), GOLD)                                                   # 완수 골드는 귀속·일반 두 줄이라 한쪽만 센다
            wins = [(n, day(n), t[2].split("/")[1]) for n, t in enumerate(r["tx"]) if not t[1] and str(t[2]).startswith("R/") and str(t[2]).endswith("/gold") and t[3] == free]
            seen = Counter()
            for key, (grp, a, b, cut) in self.WANT.items():
                span = month if "month" in key else week
                for src, need in ((key, a), (f"{key}_next", b)):
                    for n in [n for n, t in enumerate(r["tx"]) if t[2] == src and not t[1]]:
                        d = day(n)
                        self.assertEqual(d >= cut, src.endswith("_next"), (src, d))
                        if key == "week_raid_orna":                                             # 지난주 실적으로 받는다
                            got_ = sum(1 for _n, w, c in wins if c.startswith(grp) and span(w) == span(d) - 1)
                            self.assertGreaterEqual(got_, need, (src, d))
                        else:                                                                   # 요구 횟수를 채운 그 완수에서 받는다
                            got_ = sum(1 for m, w, c in wins if c.startswith(grp) and span(w) == span(d) and m < n)
                            had = sum(1 for m, w, c in wins if c.startswith(grp) and span(w) == span(d) and w < cut)
                            # 달 중간에 횟수가 줄면 이미 넘긴 사람은 그날 첫 완수에서 받는다(1월 1~6일의 24번 + 1)
                            self.assertEqual(got_, had + 1 if d == cut and had >= need else need, (src, d))
                        seen[src] += 1
            for k in ("mission_week_orna", "mission_week_orna_next", "week_raid_orna", "week_raid_orna_next", "mission_month_orna_next"):
                self.assertTrue(seen[k], (k, seen))

    def test_dates_are_checked(self):
        """지급 기간은 「첫날~끝난 날」 한 가지로만 적는다. 뒤집힌 날짜나 없는 수령은 실행 전에 알린다."""
        tables = H51.source(A)[2]
        one = lambda target, value: E.apply_vars(tables, [{"var": "지급 기간", "target": target, "value": value}])         # noqa: E731
        for value, target in (("2027-01-07", "permit_guild"), ("2027-02-01~2027-01-01", "permit_guild"), ("~2027-13-01", "permit_guild"), ("~20270107", "permit_guild"), ("~2027-01-07", "없는수령")):
            self.assertTrue(one(target, value)[2], (value, target))
        t, _run, errs = one("mission_week_orna", "2026-12-24~2027-01-07")
        self.assertEqual((errs, next(c for c in t["claims"] if c["key"] == "mission_week_orna")["extra"]["valid"]), ([], ["2026-12-24", "2027-01-07"]))


class UserTables(unittest.TestCase):
    """이용자 글의 표와 수치를 공식 표·이 원본과 견준다(글의 값은 여기에 옮겨 적었다)."""

    def seed(self, name):
        return json.loads((ROOT / "data" / "heroes_kr" / "seeds" / f"{name}.json").read_text(encoding="utf-8"))

    def test_elixir_per_try_and_rates_match_the_user_table(self):
        """인벤 39608(2024-02) 「오르나 무기 강화 · 방어구 강화」. 무기 +13~+15의 20·16·15%는 공식 표에서도 옛 값(취소선)이다."""
        cost = {(r["family"], r["stage_to"]): r["qty"] for r in self.seed("gear_enhance_costs") if r["equip_level_min"] == 115 and r["cost_item"] == "강화의 비약"}
        for fam in ("weapon", "armor"):
            self.assertEqual([cost[fam, i] for i in range(1, 16)], [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 7, 8, 9, 10], fam)
        rate = {(r["family"], r["stage_to"], r["status"]): float(r["rate_pct"]) for r in self.seed("enhance_rates") if r["band"] == "90레벨 이상" and r["rate_pct"]}
        self.assertEqual([rate["armor", s, "OFFICIAL"] for s in range(4, 16)], [90, 90, 80, 70, 60, 55, 50, 45, 40, 35, 30, 25])
        self.assertEqual([rate["weapon", s, "SUPERSEDED"] for s in (13, 14, 15)], [20, 16, 15])
        p = cond_pack(A, "N01")
        for t in ("weapon115_t", "head115_t"):
            self.assertEqual([(p["investments"][f"{t}@{s}"]["cost"][item(p, ELIXIR)], p["investments"][f"{t}@{s}"]["chance"]["rate"]) for s in (13, 14, 15)], [(8, .35), (9, .3), (10, .25)])

    def test_daily_elixir_is_inside_what_a_player_reported(self):
        """공식 홈페이지 공략 게시판 4897(2024-09): 레이드를 숙제처럼 돌면 하루 1~2개 먹는 날이 많다."""
        p = cond_pack(A, "N01")
        e = item(p, ELIXIR)
        day = sum(r["chance"] * r["grant"][e] for k, r in p["reward_rules"].items() if k.startswith(("R/raid110_", "R/raid115_")) and e in (r.get("grant") or {}))
        self.assertAlmostEqual(day, 5 * .10 + 4 * .20)
        self.assertTrue(1 <= day <= 2)

    def test_aid_materials_reduce_expected_tries(self):
        """보고서의 강화 보조재 표: +12 → +13은 35%, 37%, 40%, 확정이라 1 + .65 + .65×.63 + .65×.63×.60회."""
        from tools.heroes52 import report as RP
        c = cond_pack(A, "N01")["investments"]["weapon115_t@13"]["chance"]
        self.assertAlmostEqual(RP.tries(c), 1 + .65 + .65 * .63 + .65 * .63 * .60)
        self.assertAlmostEqual(RP.tries(c, 16), 1 + .49 + .49 * .47 + .49 * .47 * .44)

    def test_upgrade_costs_match_the_user_table(self):
        """인벤 40669(2026-07) 「와드네 승급 재료표」. 이 표는 승급석을 제작 재료로 풀어 적었다: 무기 승급석 = 파편 1 + 비약 20, 방어구 승급석 = 파편 1 + 비약 10(공식 P1114 제작식과 같다)."""
        p = cond_pack(C, "L01")
        nm = lambda iid: {p["currencies"][c]["name"]: n for c, n in p["investments"][iid]["cost"].items()}                      # noqa: E731
        weapon = {2: dict(shard=2, elixir=20, steel=15, rune=2, crystal={"예리한": 10}, essence={"스렝의 정수": 1}),
                  3: dict(shard=4, elixir=50, steel=33, rune=2, crystal={"예리한": 10, "가벼운": 10}, essence={"스피노스의 정수": 2})}
        armor = {2: dict(shard=2, elixir=10, steel=5, rune=1), 3: dict(shard=2, elixir=15, steel=11, rune=1)}
        part = {"head": ("머리 방어구", "단단한", "스렝의 정수"), "chest": ("가슴 방어구", "견고한", "고르바스의 정수"), "legs": ("다리 방어구", "매끈한", "스피노스의 정수"),
                "hands": ("손 방어구", "굳건한", "모르간트의 정수"), "feet": ("발 방어구", "굳건한", "모르간트의 정수")}
        want = {f"w120_weapon@{s}": (w, "무기", "프리미엄 강화의 룬 (120레벨)", 20) for s, w in weapon.items()}
        want.update({f"w120_{k}@{s}": (dict(w, crystal={c: 5}, essence={e: 1}), t, "프리미엄 방어구 강화의 룬 (120레벨)", 10) for k, (t, c, e) in part.items() for s, w in armor.items()})
        for iid, (w, t, rune, high) in want.items():
            c = nm(iid)
            stone = c[f"와드네 승급석: {t}"]
            got = dict(shard=c[f"와드네의 파편: {t}"] + stone, elixir=c.get(ELIXIR, 0) + high * stone, steel=c["자르딘 강철"], rune=c[rune],
                       crystal={k.split()[0]: v for k, v in c.items() if k.endswith("와드네의 결정")}, essence={k: v for k, v in c.items() if k.endswith("의 정수")})
            self.assertEqual(got, w, iid)


class GebneRules(unittest.TestCase):
    """게브네의 강화석(조건 U8): 가이드 G64(+3%, 최대 100%), P1181(제작: 70만 골드 + 뉴에라의 강화석 10 + 신비의 힘: 파편 3), P1114(액세서리 봉인된 힘 분해: 4개·40개),
    이용자 글 H4892(분해 비용 1만 골드)에서 손으로 옮겨 적었다. 115레벨 무기 +13의 1회 비용은 G68(107,000 골드 · 고급 비약 8 · 강화석 8)."""

    ONE = {BOUND: 107_000 + 700_000 + 10_000, ELIXIR: 8, "뉴에라의 강화석": 8 + 10, "밀레드의 봉인된 힘": 1}

    class Fixed:
        """정한 수를 차례로 돌려주는 난수."""

        def __init__(self, *xs):
            self.xs = list(xs)

        def random(self):
            return self.xs.pop(0)

    def run_with(self, stock, *rolls, key="U8", **kw):
        """빈 가방으로 시작해 재료를 한꺼번에 주고 정리한다."""
        p = edited(B, key, stock={}, **kw)
        s = sim(p, timing=None)
        s.rng_enh = self.Fixed(*rolls)
        s._grant("시험", {item(p, k): n for k, n in stock.items()}, kind="claims")
        s._settle()
        paid = {}
        for (_t, _s, src, cur, q) in s.ledger_out:
            row = paid.setdefault(src, Counter())
            row[p["currencies"][cur]["name"]] += q
        return p, s, {k: dict(v) for k, v in paid.items()}

    def test_recipe_and_where_it_is_used(self):
        for name in (A, B):
            p = cond_pack(name, "U8")
            nm = lambda d: {p["currencies"][c]["name"]: n for c, n in d.items()}                # noqa: E731
            mk = p["conversions"]["gebne_make"]
            self.assertEqual((nm(mk["inputs"]), nm(mk["outputs"])), ({GOLD: 700_000, "뉴에라의 강화석": 10, "신비의 힘: 파편": 3}, {"게브네의 강화석": 1}))
            shard = {}
            for k, c in p["conversions"].items():
                if k.startswith("sealed_"):
                    self.assertEqual(nm(c["inputs"])[GOLD], 10_000)
                    shard[next(n for n in nm(c["inputs"]) if n != GOLD)] = nm(c["outputs"])["신비의 힘: 파편"]
            self.assertEqual(shard, {"밀레드의 봉인된 힘": 4, "에메트의 봉인된 힘": 40, "야르니르의 봉인된 힘": 40, "브레스의 달빛 봉인된 힘": 40, "브레스의 그림자 봉인된 힘": 40})
            rows = p["policies"]["alt_plans"]["gebne"]
            chance = {k for k, i in p["investments"].items() if "chance" in i}
            self.assertEqual({r["investment"] for r in rows}, chance)
            for r in rows:
                extra = Counter(nm(r["cost"]))
                extra.subtract(nm(p["investments"][r["investment"]]["cost"]))
                self.assertEqual(({k: v for k, v in extra.items() if v}, r["add"], r["wait"]), ({"게브네의 강화석": 1}, .03, False))
            self.assertEqual(cond_pack(name, "N01" if name == A else "M01")["policies"]["alt_plan"], "none")

    def test_one_try_makes_and_uses_one(self):
        p, s, paid = self.run_with(self.ONE, .99)
        self.assertEqual(paid, {"sealed_1": {"밀레드의 봉인된 힘": 1, BOUND: 10_000}, "gebne_make": {BOUND: 700_000, "뉴에라의 강화석": 10, "신비의 힘: 파편": 3},
                                "weapon115_t@13": {BOUND: 107_000, ELIXIR: 8, "뉴에라의 강화석": 8, "게브네의 강화석": 1}})
        self.assertEqual({p["currencies"][c]["name"]: n for c, n in s.bal.items() if n}, {"신비의 힘: 파편": 1})      # 4 - 3

    def test_stones_come_from_the_seal_shop(self):
        """강화석이 모자라면 여정의 인장 1개로 재료 상자(강화석 10개)를 산다."""
        _p, _s, paid = self.run_with(dict(self.ONE, **{"뉴에라의 강화석": 8, "여정의 인장": 1}), .99)
        self.assertEqual(paid["seal_box"], {"여정의 인장": 1})
        self.assertEqual(paid["weapon115_t@13"]["게브네의 강화석"], 1)

    def test_try_is_not_delayed_and_its_cost_is_kept(self):
        """끝까지 만들 수 없으면 분해도 하지 않고, 보조재 없이 바로 시도한다."""
        for lack in ({"뉴에라의 강화석": 17}, {BOUND: 107_000 + 700_000 + 9_999}, {"밀레드의 봉인된 힘": 0}):
            _p, s, paid = self.run_with({k: v for k, v in dict(self.ONE, **lack).items() if v}, .36)
            self.assertEqual(paid, {"weapon115_t@13": {BOUND: 107_000, ELIXIR: 8, "뉴에라의 강화석": 8}}, lack)
            self.assertNotIn("weapon115_t@13", s.done)                      # 0.36은 기본 35%로는 실패다

    def test_three_points_are_added(self):
        """+13은 35%, 한 번 실패하면 37%(N7527). 게브네를 넣으면 38%, 40%이고 100%를 넘지 않는다."""
        two = {k: n * 2 for k, n in self.ONE.items()}
        self.assertIn("weapon115_t@13", self.run_with(self.ONE, .379)[1].done)
        self.assertNotIn("weapon115_t@13", self.run_with(self.ONE, .381)[1].done)
        self.assertIn("weapon115_t@13", self.run_with(two, .381, .399)[1].done)
        s = self.run_with(two, .381, .401)[1]
        self.assertEqual((s.enh["weapon115_t@13"]["attempts"], s.enh["weapon115_t@13"]["alt"], s.enh["weapon115_t@13"]["fails"]), (2, 2, 2))
        four = {k: n * 4 for k, n in self.ONE.items()}
        self.assertIn("weapon115_t@13", self.run_with(four, .99, .99, .99, .999999)[1].done)            # 네 번째는 확정

    def test_nothing_is_added_to_a_certain_try(self):
        """세 번 실패한 뒤의 네 번째는 확정(100%)이다. 100%를 넘는 확률은 쓰이지 않으므로(G64) 게브네를 만들지도 넣지도 않는다."""
        four = {k: n * 4 for k, n in self.ONE.items()}
        _p, s, paid = self.run_with(four, .99, .99, .99, .999999)
        self.assertEqual((s.enh["weapon115_t@13"]["attempts"], s.enh["weapon115_t@13"]["alt"]), (4, 3))
        self.assertEqual((paid["weapon115_t@13"]["게브네의 강화석"], paid["gebne_make"][BOUND]), (3, 3 * 700_000))

    def test_ledger_of_whole_runs(self):
        """만든 수 = 쓴 수, 제작·분해 재료는 공식 수량의 배수, 원장 감사에 이상이 없다. 기준안에는 이 거래가 한 줄도 없다."""
        for name, base in ((A, "N01"), (B, "M01")):
            p, made = cond_pack(name, "U8"), 0
            nm = lambda c: p["currencies"][c]["name"]                                             # noqa: E731,B023
            for r in records(name, "U8", 3):
                self.assertEqual(E.audit(p, r), [])
                tx = Counter()
                for x in r["tx"]:
                    tx[(x[1], x[2].split("@")[0].split("_")[0] if x[1] else x[2], nm(x[3]))] += x[4]
                n = tx[(0, "gebne_make", "게브네의 강화석")]
                used = sum(q for (o, _s, c), q in tx.items() if o and c == "게브네의 강화석")
                self.assertEqual((used, tx[(1, "gebne", "뉴에라의 강화석")], tx[(1, "gebne", "신비의 힘: 파편")], tx[(1, "gebne", BOUND)] + tx[(1, "gebne", GOLD)]), (n, 10 * n, 3 * n, 700_000 * n))
                self.assertEqual(sum(1 for g in r["glog"] if g[3] == "alt"), n)
                made += n
            self.assertGreater(made, 0)
            for r in records(name, base, 3):
                self.assertFalse([x for x in r["tx"] if x[2] == "gebne_make" or x[2].startswith("sealed_")])

    def test_booster_price_by_hand(self):
        """강화 촉진제(실행에는 없음)를 인장 상점만으로 만드는 값. 제작식 P1114, 봉인된 힘 상자 인장 10개·주 6회와 계승 원석 6개(매끈한 것은 3개) P1254,
        용사의 인장 상점: 봉인의 힘: 파편 15개에 20개·주 5회(G100), 전승의 힘: 파편 50개에 10개(P1241)."""
        from tools.heroes52 import report as RP
        rows = {z[0]: z[1:] for z in RP.boost_price()}
        self.assertEqual({k: v[:3] for k, v in rows.items()},
                         {"무기": [8, 16, 8 * 10 + 16 * 6], "가슴 · 다리 방어구": [6, 6, 6 * 10 + 2 * 6 + 4 * 3], "머리 · 손 · 발 방어구": [9, 3, 9 * 10 + 3 * 6]})
        self.assertEqual({v[4] for v in rows.values()}, {7 * 20 + 2 * 10})               # 봉인 7번(105개) + 전승 2번(100개)
        self.assertEqual([round(v[3], 4) for v in rows.values()], [1.3333, 1, 1.5])
        self.assertEqual({v[5] for v in rows.values()}, {7 / 5})

    def test_wrong_rows_name_the_cell(self):
        _d, _res, tables, combat = H51.source(B)
        t = copy.deepcopy(tables)
        t["aid"][0]["add"], t["aid"][1]["item"], t["aid"][2]["growth"] = 3, "없는품목", "없는성장"
        t["aid"][3]["stage"] = 99
        text = str(WB.compile_rows(t, combat)["errors"])
        for want in ("강화보조재", "더하는 확률", "없는품목", "없는성장", "@99"):
            self.assertIn(want, text)
        p = copy.deepcopy(cond_pack(B, "U8"))
        p["policies"]["alt_plans"]["gebne"][0]["rate"] = 1
        with self.assertRaises(PackError) as e:
            validate_pack(p)
        self.assertIn("add", str(e.exception))


class Switches(unittest.TestCase):
    """켜고 끄는 지급과 새 실험 변수: 원본에는 남고, 켠 조건에서만 계산에 들어간다."""

    def test_new_variables(self):
        _d, res, tables, combat = H51.source(B)
        base = next(c for c in E.list_conditions(res["economy"]) if c["key"] == "M01")

        def pack(*vs):
            p, _r, errs, _t = E.build(tables, combat, {**copy.deepcopy(base), "vars": list(vs)}, E.run_config(res["economy"]))
            return p, errs
        v = lambda name, target, val: {"var": name, "target": target, "value": val, "item": None, "stage": None}            # noqa: E731
        p, errs = pack(v("출정 횟수", "knight", 3), v("귀속 비율", "R/raid115_1/gold", 10), v("지급 활성", "permit_guild", "Y"), v("지급 활성", "R/raid115_1/seal", "N"))
        self.assertEqual(errs, [])
        self.assertEqual((p["contents"]["knight"]["runs"]["count"], p["reward_rules"]["R/raid115_1/gold"]["bound"]), (3, 10))
        self.assertIn("permit_guild", p["claims"])
        self.assertNotIn("R/raid115_1/seal", p["reward_rules"])
        for bad in (v("출정 횟수", "knight", 0), v("귀속 비율", "R/raid115_1/gold", 120), v("지급 활성", "없는규칙", "Y"), v("지급 활성", "permit_guild", "켜")):
            self.assertTrue(pack(bad)[1], bad)

    def test_runs_table_errors_name_the_cell(self):
        _d, _res, tables, combat = H51.source(B)
        t = copy.deepcopy(tables)
        t["runs"][0]["count"] = 0
        t["runs"][1]["content"] = "없는전투"
        text = str(WB.compile_rows(t, combat)["errors"])
        self.assertIn("출정횟수", text)
        self.assertIn("없는전투", text)


class Evidence(unittest.TestCase):
    def test_rows_point_at_real_keys_and_tests(self):
        """근거표가 가리키는 실행 키는 원본에 있고, 시험 이름은 실제 클래스다."""
        import importlib
        for name, key in ((A, "N01"), (B, "M01"), (C, "L01")):
            _d, res, tables, _c = H51.source(name)
            rows = tables["evidence"]
            self.assertEqual(len({r["key"] for r in rows}), len(rows))
            for r in rows:
                if r["status"] in ("OFFICIAL", "COMMUNITY"):
                    self.assertTrue(r["url"], r["key"])
                else:
                    self.assertTrue(r["why"], r["key"])
                if r.get("test"):
                    mod, cls = r["test"].split("::") if "::" in r["test"] else (r["test"], "unittest")
                    self.assertTrue(hasattr(importlib.import_module(Path(mod).stem), cls.split(".")[0]), r["test"])
        knight = next(r for r in H51.source(B)[2]["evidence"] if r["key"] == "knight_day")
        self.assertEqual((knight["value"], knight["patch"], knight["status"]), ("1", "P1244", "OFFICIAL"))


class Dictionary(unittest.TestCase):
    """엑셀 열 설명서는 표 정의에서 만든다. 「출정횟수」·「재화정책」 표를 더하고 다시 만들지 않아 두 시트가 빠져 있었다."""

    def test_document_matches_the_table_definitions(self):
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "doc_dictionary39.py")], capture_output=True, text=True, encoding="utf-8",
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(out.returncode, 0, out.stderr)
        doc = (ROOT / "docs" / "39-excel-roadmap" / "data-dictionary.md").read_text(encoding="utf-8")
        self.assertEqual(out.stdout, doc)
        for name in ("## 출정횟수 · T_runs", "## 재화정책 · T_flow_policy"):
            self.assertIn(name, doc)


class WorkerLoss(unittest.TestCase):
    """본 실행 도중 계산 프로세스가 죽는 경우(메모리 부족 등). 52차 본 실행이 실제로 「집계」에서 끝없이 멈춰 있었다."""

    N = R.SHARD * 4

    def go(self, die, sec=90):
        """표본 100명을 2개 프로세스로 돌리며 묶음 평가에서 프로세스를 죽인다. die = 죽일 횟수. (결과, 오류, 멈췄는가)"""
        _d, res, _t, _c = H51.source(A)
        p, run = cond_pack(A, "N01"), dict(E.run_config(res["economy"]), samples=self.N, cohorts=[COHORT])
        keep, out, self.said = T.evaluate, {}, set()
        with tempfile.TemporaryDirectory() as tmp:
            def evaluate(*a, **k):
                for i in range(die):
                    try:
                        os.close(os.open(os.path.join(tmp, f"dead{i}"), os.O_CREAT | os.O_EXCL))
                    except FileExistsError:
                        continue
                    os.kill(os.getpid(), signal.SIGKILL)
                return keep(*a, **k)

            def work():
                try:
                    R.run_cells(self.root, {"N01": (p, run)}, res["tempo"], run, workers=2, on_cell=lambda *a: out.update(doc=a[3]), progress=lambda d, t, r, w: self.said.add(w))
                except Exception as e:
                    out["error"] = str(e)
            T.evaluate = evaluate
            try:
                t = threading.Thread(target=work, daemon=True)
                t.start()
                t.join(sec)
            finally:
                T.evaluate = keep
        return out.get("doc"), out.get("error"), t.is_alive()

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.addClassCleanup(cls._tmp.cleanup)

    def test_lost_worker_is_replaced_or_reported(self):
        clean, err, stuck = self.go(0)
        self.assertEqual((err, stuck), (None, False))
        self.assertFalse([w for w in self.said if "줄임" in w])
        doc, err, stuck = self.go(1)
        self.assertFalse(stuck, "프로세스 하나가 죽자 실행이 끝나지 않는다")
        self.assertIsNone(err)
        self.assertTrue([w for w in self.said if "프로세스 1개로 줄임(SIGKILL" in w], self.said)
        self.assertEqual(json.dumps(doc, sort_keys=True, default=str), json.dumps(clean, sort_keys=True, default=str))      # 잃은 묶음만 다시 돌아 결과가 같다
        doc, err, stuck = self.go(99)
        self.assertEqual((doc, stuck), (None, False))
        self.assertIn("계산 프로세스", err)
        self.assertIn("SIGKILL", err)                                 # 어떻게 죽었는지를 추측하지 않고 종료 신호로 적는다



def small_pack():
    """재화 흐름을 손으로 셈할 수 있는 작은 팩. 전투 4곳(하루 1회 · 제한 없음 · 한 번 · 꺼 둔 곳), 주간 상자, 교환 3개(여는 것 · 끈 것 · 판매가 끝난 것), 성장 2개."""
    def reward(content, grant=None, when="success", **kw):
        return {"content": content, "when": when, "grant": grant or {}, **kw}
    return {
        "currencies": {k: {"name": n} for k, n in (("g", "금화"), ("m", "재료"), ("s", "인장"), ("x", "가루"))},
        "contents": {"raid": {"name": "레이드", "minutes": {"success": 10, "fail": 10}, "runs": {"count": 1, "period": "day"}},
                     "farm": {"name": "사냥터", "minutes": {"success": 20, "fail": 20}}, "story": {"name": "이야기", "minutes": {"success": 10, "fail": 10}},
                     "shut": {"name": "닫힌 곳", "minutes": {"success": 1, "fail": 1}, "unlock": [{"type": "cycle", "min": 999}]}},
        "reward_rules": {"r1": reward("raid", {"m": 2}, chance=0.5), "r2": reward("raid", {"g": 50}, bound=70),
                         "r3": reward("raid", draws=[{"p": 0.25, "grant": {"x": 4}}], rolls=2), "r4": reward("farm", {"g": 100}, limit={"count": 3, "period": "day"}, bound=40),
                         "r5": reward("story", {"g": 500}, when="first_success"), "r6": reward("shut", {"g": 10 ** 6})},
        "claims": {"box": {"name": "주간 상자", "period": "week", "limit": "period", "grant": {"s": 5}}, "gift": {"name": "선물", "grant": {"m": 3}}},
        "start_stock": {"m": 1},
        "conversions": {"shop": {"name": "인장 상점", "trigger": "need", "inputs": {"s": 2}, "outputs": {"m": 1}, "limit": {"count": 2, "period": "week"}},
                        "off": {"name": "끈 상점", "trigger": "off", "inputs": {"s": 1}, "outputs": {"m": 99}},
                        "old": {"name": "끝난 상점", "trigger": "need", "inputs": {"s": 1}, "outputs": {"m": 99}, "valid": ["2026-11-01", "2026-12-01"]}},
        "calendar": {"clock": {"start_date": "2026-12-17"}},
        "investments": {"sword": {"name": "검 강화", "chance": {"rate": 0.25}, "cost": {"m": 4, "g": 1000}}, "armor": {"name": "갑옷 제작", "cost": {"m": 2, "g": 100}}},
        "policies": {}, "cohorts": {}}


class SourceCounts(unittest.TestCase):
    """원본 화면의 「얻는 곳」: 전투 보상·교환뿐 아니라 임무·미션·달성 보상도 센다. 귀속 골드는 귀속 몫이 붙은 지급을 센다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.dir.name), workers=1)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def by_hand(self, p, nm):
        """팩의 표에서 손으로 센 (전투 보상, 임무·미션·달성, 교환·개봉)."""
        w, k = p["wallets"], item(p, nm)

        def n(rows, key):
            out = 0
            for r in rows.values():
                pays = [r.get(key) or {}] + [d.get("grant") or {} for d in r.get("draws") or []]
                # 귀속 지갑에 바로 주거나(도약 임무 일부), 일반 골드로 적혀 있고 귀속 몫이 붙은 지급
                out += any(g.get(k) for g in pays) or (k == w["bound"] and bool(r.get("bound")) and any(g.get(w["free"]) for g in pays))
            return out
        return n(p["reward_rules"], "grant"), n(p["claims"], "grant"), n(p["conversions"], "outputs")

    def test_items_given_only_by_missions(self):
        for sid, nm, want in (("ex-heroes_kr_route_c_52", "와드네 승급석: 무기", (0, 2, 0)), ("ex-heroes_kr_route_c_52", "프리미엄 강화의 룬 (120레벨)", None),
                              ("ex-heroes_kr_route_a_52", "고급 강화의 비약 10개 묶음 상자 (ID 공유 가능)", None), ("ex-heroes_kr_route_c_52", "골드(캐릭터 귀속)", None),
                              ("ex-heroes_kr_route_a_52", "골드", None), ("ex-heroes_kr_route_a_52", "고급 강화의 비약", None)):
            p = self.app.econ._source(sid)[0]["pack"]
            hand = self.by_hand(p, nm)
            if want:
                self.assertEqual(hand, want)
            self.assertGreater(sum(hand), 0, nm)
            o = self.app.econ.overview(sid)
            row = next(x for x in o["items"] if x["name"] == nm)
            self.assertEqual(row["sources"], sum(hand), (sid, nm))
            self.assertEqual(sum(1 for c in o["claims"] for g in c["grant"] if g["name"] == nm), sum(1 for c in p["claims"].values() if c["grant"].get(item(p, nm))), (sid, nm))
            if nm != "골드(캐릭터 귀속)":                                                                          # 품목 상세의 지급처도 같은 수
                self.assertEqual(len(self.app.roadmap.item(sid, item(p, nm))["sources"]), sum(hand), (sid, nm))
            else:
                self.assertEqual((hand, row["uses"] > 0), ((24, 12, 0), True))                                   # 성장 비용은 두 지갑으로 낸다


class ShortageCause(unittest.TestCase):
    """멈춘 까닭: 임무·미션 보상도 그 품목을 얻는 길이다. 전투 보상과 교환만 길로 세면 임무가 주는 재료가 「획득처 없음」이 된다."""

    CASES = {"와드네 승급석: 무기", "프리미엄 방어구 강화의 룬 (120레벨)"}               # 원본에서 영웅의 도약 임무만 주는 재료

    def test_material_from_missions_has_a_source(self):
        seen, real = {}, T.diagnose

        def spy(*a):
            out = real(*a)
            for code, text, *_ in out:
                seen.setdefault((key, text), set()).add(code)
            return out
        for key in ("V2", "U6"):
            p = cond_pack(C, key)
            spec, ix = T.spec_of(H51.source(C)[1]["tempo"], p), T.index_of(p)
            for r in records(C, key, 6):
                with mock.patch.object(T, "diagnose", spy):
                    ev = T.sample_eval(r, spec, p, ix)
                self.assertFalse([x for x in ev["st"] if "nodata" in x[5]], key)                                  # 성장 순서표의 멈춘 까닭
        self.assertEqual({k for k, v in seen.items() if "nodata" in v}, set())
        for nm in self.CASES:
            self.assertTrue(any("supply" in v for (_k, t), v in seen.items() if t == nm), nm)

    def state(self, acts=(), tx=(), at=60.0, **claim):
        """수령 하나만 품목 m을 주는 팩에서, 적은 전투와 거래 뒤의 획득 가능 상태."""
        p = small_pack()
        p["conversions"] = {}
        for r in ("r1", "r3"):
            p["reward_rules"].pop(r)
        p["claims"] = {"gift": {"name": "선물", "grant": {"m": 3}, **claim}}
        p["claims"].update(claim.pop("more", {}))
        p["claims"]["gift"].pop("more", None)
        rec = {"tx": [list(t) for t in tx], "acts": [list(a) for a in acts], "glog": [], "open": {}, "ses": [0.0], "bal": {}, "rules": {"ses_pos": [[0, 0]]}}
        line = T.Line(rec, p, T.index_of(p))
        return T._source_state(T.Snap(line, at, -1, len(tx)), "m", frozenset())

    def test_states_of_a_claim(self):
        got = [5.0, 0, "gift", "m", 3, "me", 1]
        win = lambda n: [[10.0 * i, 10.0, "raid", True, 0, 1] for i in range(n)]                                      # noqa: E731
        self.assertEqual(self.state(), "open")                                                                    # 아직 안 받은 임무
        self.assertEqual(self.state(tx=[got]), "capped")                                                          # 한 번 받는 보상을 이미 받음
        week = {"limit": "period", "period": "week"}
        self.assertEqual((self.state(**week), self.state(tx=[got], **week)), ("open", "capped"))
        other = {"other": {"name": "다른 상자", "grant": {"g": 1}, "pick": "one", **week}}
        self.assertEqual(self.state(tx=[[5.0, 0, "other", "g", 1, "me", 1]], pick="one", more=other, **week), "capped")      # 하나만 고르는 보상에서 다른 것을 고름
        self.assertEqual(self.state(valid=["2027-01-07", None]), "none")                                          # 아직 시작하지 않은 규칙
        self.assertEqual(self.state(valid=[None, "2026-12-17"]), "none")                                          # 이미 끝난 규칙
        need = lambda c: [{"type": "cleared", "content": c}]                                                       # noqa: E731
        self.assertEqual((self.state(requires=need("raid")), self.state(requires=need("shut"))), ("open", "none"))   # 꺼 둔 콘텐츠를 이겨야 하는 임무는 길이 아니다
        last = {"mission": {"contents": ["raid"], "count": 2, "of": "prev"}, **week}
        self.assertEqual(self.state(acts=win(3), **last), "none")                                                 # 지난주 실적으로 받는 보상: 지난주에 못 채웠으면 이번 주에는 길이 아니다


class StoredSamples(unittest.TestCase):
    """저장한 표본의 열쇠(행동 해시)는 그 조건이 실제로 쓰는 규칙만 본다. 켜지 않은 강화 방식을 표에 더해도 다시 돌릴 까닭이 없다."""

    def test_only_the_scheme_in_use_is_part_of_the_key(self):
        off, on = cond_pack(A, "N01"), cond_pack(A, "U8")
        name = on["policies"]["alt_plan"]
        self.assertIn(name, off["policies"]["alt_plans"])
        self.assertNotEqual(off["policies"].get("alt_plan"), name)
        less = copy.deepcopy(off)
        del less["policies"]["alt_plans"][name]
        self.assertEqual(R.behaviour(less), R.behaviour(off))                     # 끈 방식은 있으나 없으나 같다
        self.assertNotEqual(R.behaviour(on), R.behaviour(off))                    # 켜면 다르다
        more = copy.deepcopy(on)
        more["policies"]["alt_plans"][name][0]["add"] = .5
        self.assertNotEqual(R.behaviour(more), R.behaviour(on))                   # 켠 방식의 값을 고치면 다르다
        other = copy.deepcopy(on)
        other["policies"]["alt_plans"] = {name: on["policies"]["alt_plans"][name]}
        self.assertEqual(R.behaviour(other), R.behaviour(on))                     # 켠 조건에서도 다른 방식은 상관없다


class LeftoverStock(unittest.TestCase):
    """쓸 곳 없는 재고: 켠 강화 방식이 시도에 넣는 쿠폰·보조재와 그것을 만드는 재료는 강화할 단계가 남은 동안 쓸 곳이 있다."""

    def left(self, name, key, done=()):
        p = cond_pack(name, key)
        rec = {"tx": [], "acts": [], "glog": [], "open": {}, "ses": [0.0], "bal": {}, "rules": {"ses_pos": [[0, 0]]}}
        snap = T.Snap(T.Line(rec, p, T.index_of(p)), 0.0, -1, 0)
        snap.done |= set(done)
        return {p["currencies"][k]["name"] for k in T._uses_left(snap)}

    def test_items_of_a_try_have_a_use_until_the_last_stage(self):
        made = {"게브네의 강화석", "신비의 힘: 파편", "밀레드의 봉인된 힘", "에메트의 봉인된 힘", "야르니르의 봉인된 힘", "브레스의 달빛 봉인된 힘", "브레스의 그림자 봉인된 힘"}
        coupon = {"강화 +1 쿠폰 (완전 귀속)"}
        for name, base in ((A, "N01"), (B, "M01")):
            self.assertEqual(self.left(name, base) & (made | coupon), set())
            self.assertEqual(self.left(name, "U8") & (made | coupon), made)
            self.assertEqual(self.left(name, "U1") & (made | coupon), coupon)
            enh = {k for k, i in cond_pack(name, "U8")["investments"].items() if "chance" in i}
            self.assertEqual(self.left(name, "U8", enh) & made, set())                             # 강화를 다 마치면 쓸 곳이 없다


class PermitLedger(unittest.TestCase):
    """허가증을 내고 한 번 더 들어간 거래는 성장 소비가 아니고, 화면·엑셀에 이름으로 나온다."""

    def test_permit_is_not_growth_spending(self):
        from growthsim import tempo as TP
        p = H51.cond_pack(C, "U3")
        rec = R.simulate(p, "base_120", "gear_first", 4801, 0, 1)[0]
        pid = item(p, PERMIT)
        used = [t for t in rec["tx"] if t[1] and t[3] == pid]
        self.assertTrue(used)
        n = sum(t[4] for t in used)
        idn = E.identity(p, rec)[pid]
        self.assertEqual((idn["spent"], idn["other_out"], idn["ok"]), (0, n, True))
        label = TP._source_namer(p)
        for r in (r for r in E.ledger_rows(p, rec, pid) if r["out"]):
            cid = r["source"].split(":", 1)[1]
            for name in (r["source_name"], label(r["source"])):
                self.assertEqual(name, p["contents"][cid]["name"] + " · 허가증 입장")
            self.assertEqual((r["reason"], r["sink"]), ("허가증 입장", "허가증 입장"))


class LedgerAudit(unittest.TestCase):
    """원장 감사(경제 실험 > 거래): 귀속·일반 골드로 나눠 낸 결제와 쿠폰으로 바꿔 낸 결제는 문제가 아니다. 모자라게 낸 결제는 그대로 잡는다."""

    def test_two_wallets_and_coupons_are_not_problems(self):
        for name, key in ((H51.A, "N01"), (A, "U1"), (B, "M01"), (C, "U3")):
            p = H51.cond_pack(name, key)
            rec = R.simulate(p, "base_120", "gear_first", 4801, 0, 1)[0]
            self.assertEqual(E.audit(p, rec), [], (name, key))
            # 결제 하나에서 골드 1을 덜 낸 것으로 바꾸면 잡힌다
            i = next(i for i, t in enumerate(rec["tx"]) if t[1] and t[2] in p["investments"] and p["currencies"][t[3]]["name"].startswith("골드") and t[4] > 1)
            bad = copy.deepcopy(rec)
            t = list(bad["tx"][i])
            t[4] -= 1
            bad["tx"][i] = t
            self.assertEqual([(x["type"], x["src"]) for x in E.audit(p, bad)], [("partial", t[2]), ("identity", None)], (name, key))            # 끝 재고도 1이 남아 어긋난다

    def test_coupon_must_be_paid(self):
        p = H51.cond_pack(A, "U1")
        rec = R.simulate(p, "base_120", "gear_first", 4801, 0, 1)[0]
        g = next(g for g in rec["glog"] if g[3] == "alt")
        bad = dict(rec, glog=[x for x in rec["glog"] if x is not g])                 # 쿠폰을 쓴 기록이 없으면 원래 비용과 견준다
        self.assertEqual([(x["type"], x["src"]) for x in E.audit(p, bad)], [("partial", g[4])])


class FlowPlan(unittest.TestCase):
    """재화 흐름의 셈. 기대값은 위 작은 팩에서 손으로 셈했다."""

    def rows(self, **kw):
        return {x["item"]: x for x in F.view(small_pack(), **kw)["items"]}

    def test_need_counts_expected_tries(self):
        r = self.rows()
        self.assertEqual((r["m"]["need"], r["g"]["need"]), (4 * 4 + 2, 1000 * 4 + 100))             # 25% 강화는 기대 4번
        self.assertEqual({s["name"]: s["qty"] for s in r["m"]["sinks"]}, {"검 강화": 16, "갑옷 제작": 2})

    def test_supply_limits_and_time(self):
        r = self.rows()
        self.assertEqual((r["m"]["once"], r["m"]["week"]), (3 + 1, 7 * 1.0))                       # 50%로 2개, 하루 한 번
        self.assertEqual((r["g"]["once"], r["g"]["week"]), (500, 50 * 7 + 100 * 3 * 7))             # 보상 하루 3회까지, 닫힌 곳은 세지 않는다
        self.assertEqual(r["x"]["week"], 7 * 2)                                                     # 25%로 4개를 두 번 뽑음 = 한 판 2개
        self.assertEqual(r["g"]["reach"], 2450)                                                     # 70분 + 420분이 840분 안에 든다
        short = self.rows(minutes=40)                                                               # 하루 40분 = 한 주 280분
        self.assertEqual(short["g"]["week"], 50 * 7 + 100 * 2 * 7)
        self.assertAlmostEqual(short["g"]["reach"], 350 + (280 - 70) / 20 * 100)

    def test_exchange_adds_only_what_is_on_sale(self):
        m = self.rows()["m"]
        self.assertEqual([c["name"] for c in m["from"]], ["인장 상점"])
        self.assertEqual([(c["week"], c["once"]) for c in m["from"]], [(m["via"]["week"], m["via"]["once"])])     # 교환마다 한 주에 얼마인지도 보인다
        self.assertEqual(m["via"]["week"], 2)                                                       # 인장 5개로 2.5번이지만 주 2번까지
        self.assertAlmostEqual(m["days"], (18 - 4) / ((7 + 2) / 7))

    def test_items_put_into_a_try_have_a_use(self):
        """룬·쿠폰·보조재는 성장 비용 표가 아니라 강화 방식에 있다. 그 방식을 켠 조건에서 「쓰는 곳 없음」이 되면 안 되고, 끈 조건에서는 쓰는 곳이 아니다."""
        for name, off, on, nm, src in ((A, "N01", "U8", "게브네의 강화석", "제작"), (B, "M01", "U8", "게브네의 강화석", "제작"),
                                       (A, "N01", "U1", "강화 +1 쿠폰 (완전 귀속)", "상점"), (B, "M01", "U1", "강화 +1 쿠폰 (완전 귀속)", "상점")):
            for key, use in ((off, "none"), (on, "shared")):
                p = cond_pack(name, key)
                k = item(p, nm)
                x = next(x for x in F.view(p)["items"] if x["item"] == k)
                self.assertTrue(any(src in c["name"] for c in x["from"]), (name, key, nm))
                self.assertEqual(x["use"], use, (name, key, nm))
                plan = p["policies"]["alt_plans"].get(p["policies"]["alt_plan"]) or []
                hand = {a["investment"] for a in plan if a["cost"].get(k)}                       # 팩에서 손으로 센 단계 수
                self.assertEqual({i for t, i in E.takers(p, k) if t == "tries"}, hand)
                self.assertEqual([c["stages"] for c in x["to"] if c["key"] == "tries"], [len(hand)] if hand else [])

    def test_goal_only_need_is_shown_beside_the_whole(self):
        """필요한 양은 원본의 성장을 끝까지 했을 때다. 관측 목표가 그보다 앞에서 끝나면 목표까지의 양과 날도 함께 낸다(판정 기준은 바꾸지 않는다)."""
        p = small_pack()
        for n, m in ((1, 6), (2, 8), (3, 50)):                                                       # 검 1~3단계: 목표는 2단계까지
            p["investments"][f"blade@{n}"] = {"name": f"검 {n}단계", "cost": {"m": m}, "growth_target": "blade", "growth_stage": n}
        p["investments"]["hilt"] = {"name": "손잡이", "cost": {"m": 1}}
        p["investments"]["blade@2"]["requires"] = [{"type": "invested", "investment": "hilt"}]
        p["milestones"] = [{"id": "M", "when": [{"type": "invested", "investment": "blade@2"}]}, {"id": "W", "when": [{"type": "cleared", "content": "raid"}]}]
        p["goals"] = {"a": {"target": {"type": "conditions", "all": [{"type": "milestone", "milestone": "M"}]}}, "b": {"target": {"type": "conditions", "all": [{"type": "milestone", "milestone": "W"}]}}}
        ps = [{"key": "days", "group": "묶음", "contents": [], "items": ["m"], "role": "core", "text": "", "check": "days", "lo": None, "hi": 20, "nature": "PLAN", "basis": ""}]
        v = F.view(p, ps)
        m = next(x for x in v["items"] if x["item"] == "m")
        self.assertEqual((m["need"], m["aim"]), (18 + 6 + 8 + 50 + 1, 6 + 8 + 1))
        self.assertAlmostEqual(m["days"], (83 - 4) / (9 / 7))
        self.assertAlmostEqual(m["aim_days"], (15 - 4) / (9 / 7))
        self.assertEqual((v["policies"][0]["verdict"], v["policies"][0]["aim_said"]), ("off", "관측 목표까지만 세면 8.6일"))
        g = next(x for x in v["items"] if x["item"] == "g")
        self.assertEqual((g["aim"], g["aim_days"]), (0, None))

    def test_route_a_elixir_whole_and_goal(self):
        """경로 A의 고급 비약: 여섯 부위 +15까지 439.9개, 관측 목표(무기 +15 · 방어구 다섯 부위 +13)까지 165.5개. 공식 확률·비용(+13 8개 35·37·40·100%, +14 9개 30·32·35·40·100%, +15 10개 25·27·30·35·38·100%)으로 손계산."""
        tries = lambda ps: sum(math.prod(1 - q for q in ps[:i]) for i in range(len(ps)))      # noqa: E731
        a, b, c = 8 * tries([.35, .37, .4, 1]), 9 * tries([.3, .32, .35, .4, 1]), 10 * tries([.25, .27, .3, .35, .38, 1])
        x = next(x for x in F.view(W52.compile_source((ROOT / "packs" / "workbook" / A).read_bytes())["pack"])["items"] if x["name"] == ELIXIR)
        self.assertAlmostEqual(x["need"], 6 * (a + b + c), 6)
        self.assertAlmostEqual(x["aim"], 6 * a + b + c, 6)
        self.assertAlmostEqual(x["aim_days"], (6 * a + b + c - 5) / (29.1 / 7), 3)

    def test_unused_items_are_named(self):
        r = self.rows()
        self.assertEqual((r["x"]["use"], r["x"]["days"], r["x"]["dead"]), ("none", 0.0, False))
        p = small_pack()
        p["investments"]["ring"] = {"name": "반지", "cost": {"z": 1}}
        p["currencies"]["z"] = {"name": "없는 재료"}
        z = next(x for x in F.view(p)["items"] if x["item"] == "z")
        self.assertEqual((z["dead"], z["days"]), (True, None))

    def test_policy_verdicts(self):
        def pol(key, check, items, contents=(), lo=None, hi=None):
            return {"key": key, "group": "묶음", "contents": list(contents), "items": items, "role": "core", "text": key, "check": check, "lo": lo, "hi": hi, "nature": "PLAN", "basis": ""}
        ps = [pol("day1", "runs_day", [], ["raid"], 1, 1), pol("day_farm", "runs_day", [], ["farm"], 1, 1), pol("half", "share", ["g"], ["farm"], None, 50),
              pol("bind", "bound", ["g"], ["raid"], 70, 70), pol("bind2", "bound", ["g"], ["raid", "farm"], 40, 70), pol("once", "once_match", ["m"], [], 0.2, None),
              pol("days", "days", ["m"], [], None, 10), pol("use", "sinks", ["x"], [], 1, None), pol("per", "per_win", ["x"], ["raid"], 2, 2), pol("words", "none", [])]
        v = F.view(small_pack(), ps)
        got = {p["key"]: (p["verdict"], p["results"][0]["got"] if p["results"] else None) for p in v["policies"]}
        self.assertEqual(got["day1"], ("ok", 1))
        self.assertEqual(got["day_farm"], ("na", None))                                             # 횟수 제한이 없으면 지킨다고 하지 않는다
        self.assertEqual(got["half"][0], "off")
        self.assertAlmostEqual(got["half"][1], 100 * 2100 / 2450)
        self.assertEqual((got["bind"], got["bind2"]), (("ok", 70), ("na", None)))                   # 전투마다 다르면 하나로 말하지 않는다
        self.assertEqual(got["once"][0], "ok")
        self.assertAlmostEqual(got["once"][1], 4 / 18)
        self.assertEqual(got["days"][0], "off")
        self.assertEqual((got["use"], got["per"], got["words"]), (("off", 0), ("ok", 2), ("text", None)))
        self.assertEqual(v["count"], {"ok": 4, "off": 3, "na": 2, "text": 1})


def b64(data):
    return base64.b64encode(data).decode()


class FlowAPI(unittest.TestCase):
    """원본 > 재화 흐름: 정상 · 엑셀을 고친 뒤 · 실패 · 다시 켠 뒤."""
    A52 = "ex-heroes_kr_route_a_52"

    @staticmethod
    def pick(d, name):
        return next(x for x in d["items"] if x["name"] == name)

    @staticmethod
    def week(x, group):
        return next(s["week"] for s in x["sources"] if s["group"] == group)

    def test_normal_condition_and_edit_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            app = App(Path(d), workers=1)
            v = app.econ.flow(self.A52)
            g = self.pick(v, GOLD)
            # 완수 골드 × 하루 1회 × 7일 × 전투 수. 금액은 공식 P1244·P1259 표에서 옮겼다
            self.assertEqual({k: round(self.week(g, k)) for k in ("아르드리 레이드", "오르나 레이드", "붉은 달의 기운", "니플헤임", "결사대")},
                             {"아르드리 레이드": 97100 * 7 * 5, "오르나 레이드": 131700 * 7 * 4, "붉은 달의 기운": 28800 * 7 * 4, "니플헤임": 22100 * 3 * 7, "결사대": 220000 * 2 * 4})
            self.assertEqual((v["minutes"], v["cond"], v["has_policy"]), (120, "", True))
            ver = {p["key"]: p["verdict"] for p in v["policies"]}
            self.assertEqual((ver["raid110_day"], ver["high_days"], ver["gold_days"], ver["story_once"]), ("ok", "off", "off", "text"))
            squad = [c for c in v["contents"] if c["group"] == "결사대"]
            self.assertEqual([(c["runs"], c["pay"]) for c in squad], [(None, {"count": 2, "period": "week"})] * 4)      # 보상은 주 2회까지
            # 조건: 허가증을 받으면 쓰는 곳이 「한 번 더 입장」으로 보이고, 받지 않는 기준안에는 줄이 없다
            u3 = self.pick(app.econ.flow(self.A52, "U3"), PERMIT)
            self.assertEqual((u3["week"], [t["name"] for t in u3["to"]], u3["use"]), (21, ["횟수를 다 쓴 전투에 한 번 더 입장"], "shared"))
            self.assertNotIn(PERMIT, [x["name"] for x in v["items"]])
            # 조건: 코어 부스트를 켜면 귀속 비율이 P1259의 낮은 쪽으로 바뀐다
            u2 = app.econ.flow(self.A52, "U2")
            self.assertEqual([next(p for p in x["policies"] if p["key"] == "raid110_bound")["results"][0]["got"] for x in (v, u2)], [85, 70])
            # 엑셀 고치기: 결사대 골드를 반으로, 비약 정책의 범위를 넓힘 → 새 원본에만 반영
            sys.path.insert(0, str(ROOT / "tools"))
            from xledit import Book
            raw = (ROOT / "packs" / "workbook" / A).read_bytes()
            b = Book(raw)
            b.update("flow_policy", {"key": "high_days"}, hi=200)
            self.assertEqual(b.find("rewards", source_key="squad_1", item=g["item"])[0][1]["qty"], 220000)
            b.update("rewards", {"source_key": "squad_1", "item": g["item"]}, qty=110000)
            up = app.roadmap.upload({"name": "고친 원본.xlsx", "data": b64(b.save())})["source"]["id"]
            e = app.econ.flow(up)
            self.assertEqual(round(self.week(self.pick(e, GOLD), "결사대")), 220000 * 2 * 3 + 110000 * 2)
            self.assertEqual(next(p["verdict"] for p in e["policies"] if p["key"] == "high_days"), "ok")
            self.assertEqual(app.econ.flow(self.A52), v)                                                          # 예시 원본은 그대로
            # 다시 켠 뒤: 같은 자료 폴더면 같은 값
            self.assertEqual(json.dumps(App(Path(d), workers=1).econ.flow(up), sort_keys=True), json.dumps(e, sort_keys=True))

    def test_rules_with_dates(self):
        """날짜가 정해진 규칙: 기준 날짜를 바꾸면 그날 유효한 지급만 센다."""
        with tempfile.TemporaryDirectory() as d:
            app = App(Path(d), workers=1)
            v = app.econ.flow(self.A52)
            self.assertEqual((v["day"], v["start_day"], v["turns"]), ("2026-12-17", "2026-12-17", []))
            u3 = app.econ.flow(self.A52, "U3")
            self.assertEqual([(t["day"], len(t["ends"]), t["starts"]) for t in u3["turns"]], [("2027-01-07", 1, [])])
            after = app.econ.flow(self.A52, "U3", None, "2027-01-07")
            self.assertEqual((self.pick(u3, PERMIT)["week"], self.pick(after, PERMIT)["week"] if any(x["name"] == PERMIT for x in after["items"]) else 0), (21, 0))
            self.assertEqual([(t["day"], len(t["ends"]), len(t["starts"])) for t in app.econ.flow(self.A52, "U7")["turns"]], [("2027-01-07", 4, 4), ("2027-01-14", 1, 1)])
            for bad in ("2027-13-01", "내일"):
                with self.assertRaises(ReviewError) as c:
                    app.econ.flow(self.A52, "U3", None, bad)
                self.assertEqual(c.exception.status, 400)

    def test_condition_sentences_have_no_keys(self):
        """실험 화면의 「바꾸는 값」: 표의 키나 JSON이 아니라 이름과 단위로 적는다. 고치기 전에는 「permit_guild 지급 켬」 「policies.claim_pages → [...]」이 보였다."""
        with tempfile.TemporaryDirectory() as d:
            app = App(Path(d), workers=1)
            for sid in ("ex-heroes_kr_route_a_52", "ex-heroes_kr_route_b_52", "ex-heroes_kr_route_c_52"):
                n = 0
                for x in app.econ.overview(sid)["experiments"]:
                    self.assertEqual(len(x["said"]), len(x["vars"]))
                    for one in x["said"]:
                        n += 1
                        self.assertNotRegex(one, r"[a-z]+[0-9]*_[a-z0-9]|[\[\]{}]|None|null", (sid, x["key"]))
                self.assertGreater(n, 20)
            said = {x["key"]: x["said"] for x in app.econ.overview(self.A52)["experiments"]}
            self.assertEqual(said["U3"], ["길드 출정 허가증 하루 3장 지급 켬"])
            self.assertIn("주간 미션: 오르나 레이드 7회 완료 지급 켬", said["U7"])

    def test_bad_requests_leave_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            app = App(Path(d), workers=1)
            for args, code in (((self.A52, None, "0"), 400), ((self.A52, None, "1441"), 400), ((self.A52, None, "두 시간"), 400), ((self.A52, "없는조건"), 404),
                               (("ex-nope",), 404), (("ex-없는원본",), 400), (("ex-errors",), 400)):
                with self.assertRaises(ReviewError) as c:
                    app.econ.flow(*args)
                self.assertEqual(c.exception.status, code, args)
            old = app.econ.flow("ex-economy")                                                       # 정책 표가 없는 예전 원본도 흐름은 보인다
            self.assertEqual((old["has_policy"], old["policies"]), (False, []))
            self.assertTrue(old["items"])

    def test_policy_sheet_errors_name_the_cell(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from xledit import Book
        raw = (ROOT / "packs" / "workbook" / A).read_bytes()
        for change, word in (({"text": None}, "문장"), ({"lo": 5, "hi": 1}, "최소"), ({"items": "없는재화"}, "없는재화")):
            b = Book(raw)
            b.update("flow_policy", {"key": "raid110_bound"}, **change)
            errs = [e for e in W52.compile_source(b.save())["errors"] if e["sheet"] == "재화정책"]
            self.assertTrue(errs and errs[0]["cell"] and word in errs[0]["message"], (change, errs[:1]))


class BadBody(unittest.TestCase):
    """엑셀 파일을 JSON 자리에 그대로 보내면(글자로 읽히지 않는 몸통) 서버 오류가 아니라 입력 오류다. 서버는 계속 답한다."""

    def test_binary_body_is_400(self):
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer

        from growthsim.web.app import make_handler
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with tempfile.TemporaryDirectory() as d:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(Path(d), workers=1)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                for body in ((ROOT / "packs" / "workbook" / A).read_bytes(), b"{", b"[1]"):
                    with self.assertRaises(urllib.error.HTTPError) as e:
                        op.open(urllib.request.Request(base + "/api/roadmap/upload", data=body), timeout=60)
                    self.assertEqual(e.exception.code, 400, body[:4])
                    self.assertIn("JSON", json.loads(e.exception.read())["error"])
                self.assertEqual(op.open(base + "/api/health", timeout=60).status, 200)
            finally:
                srv.shutdown()
                srv.server_close()


class Market(unittest.TestCase):
    """거래소 시세 수집기: 명세의 응답 모양으로 만든 가짜 응답으로만 시험한다(실제 시세가 아니다)."""

    @staticmethod
    def opener(pages):
        from io import BytesIO
        seen = []

        def go(req, timeout=0):
            seen.append(req)
            page = pages[len(seen) - 1]
            if isinstance(page, Exception):
                raise page
            return BytesIO(json.dumps(page, ensure_ascii=False).encode("utf-8"))
        return go, seen

    def test_latest_exact_name_and_paging(self):
        row = lambda n, d, p, **o: {"item_name": n, "date_update": d, "average_price": p, "min_price": p - 1, "max_price": p + 1, "item_option": o or None}      # noqa: E731
        go, seen = self.opener([{"next_cursor": "c2", "item": [row("가", "2026-12-20T00:00:00Z", 100), row("가 상자", "2026-12-24T00:00:00Z", 999)]},
                                {"next_cursor": None, "item": [row("가", "2026-12-22T00:00:00Z", 130), row("가", "2026-12-21T00:00:00Z", 90), row("가", "2026-12-23T00:00:00Z", 500, enhancement_level=5)]}])
        d = MK.collect(["가"], "시험", go, wait=0)
        self.assertEqual([(p["average"], p["min"], p["max"], p["updated"], p["records"], p["week_low"], p["week_high"]) for p in d["prices"]], [(130, 129, 131, "2026-12-22T00:00:00Z", 3, 90, 130)])
        self.assertIn("cursor=c2", seen[1].full_url)
        self.assertEqual((d["missing"], seen[0].get_header(MK.HEADER.capitalize())), ([], "시험"))

    def test_empty_and_errors_are_not_zero(self):
        import urllib.error
        from io import BytesIO
        bad = urllib.error.HTTPError("u", 400, "x", {}, BytesIO(json.dumps({"error": {"name": "OPENAPI00005", "message": "유효하지 않은 API KEY"}}, ensure_ascii=False).encode()))
        go, _ = self.opener([{"item": []}, bad, OSError("x"), {"item": [{"item_name": "라", "date_update": "2026-12-22T00:00:00Z", "average_price": 0}]}])
        d = MK.collect(["가", "나", "다", "라"], "시험", go, wait=0)
        self.assertEqual(d["prices"], [])
        self.assertEqual([m["item"] for m in d["missing"]], ["가", "나", "다", "라"])
        self.assertIn("OPENAPI00005", d["missing"][1]["why"])

    def test_no_key_saves_nothing(self):
        import contextlib
        import io
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {MK.ENV: ""}), contextlib.redirect_stderr(io.StringIO()):
            out = Path(d) / "m.json"
            self.assertEqual((MK.main(["--out", str(out)]), out.exists()), (2, False))


if __name__ == "__main__":
    unittest.main()
