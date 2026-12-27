"""48차 첫 회차 성장 템포: 계산 계약 · 평가/행동 분리 · 분할 합치기 · 첫 회차 원본 · 웹 API 시험.

단위 사례의 기대값은 이 파일에 손으로 적은 값이다(제품 함수로 다시 계산하지 않는다)."""
import base64
import copy
import hashlib
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from growthsim import econ as E
from growthsim import tempo as T
from growthsim import tempo_run as R
from growthsim import wbrun as W
from growthsim import workbook as WB
from growthsim.pack import variant_settings
from growthsim.web.app import App
from growthsim.web.review_api import ReviewError

FIRST = "heroes_kr_first_48.xlsx"
SRC = "ex-heroes_kr_first"


# ------------------------------------------------------------------ 손으로 만든 작은 게임(사례 시험 전용)
def small_pack():
    inv = {
        "make_a": {"name": "A 제작", "cost": {"gold": 10}, "makes_gear": "wA", "requires": []},
        "make_b": {"name": "B 제작", "cost": {"gold": 20}, "makes_gear": "wB", "consumes_gear": "wA", "requires": [{"type": "gear", "gear": "wA"}]},
        "skill": {"name": "기술", "cost": {"gold": 5}, "requires": []},
        "gift": {"name": "0원 투자", "cost": {}, "requires": []},
    }
    for s in range(1, 11):
        inv[f"wa@{s}"] = {"name": f"A +{s}", "cost": {"ore": s}, "growth_target": "wa", "growth_stage": s, "category": "무기 강화",
                          "requires": [{"type": "gear", "gear": "wA"}] + ([{"type": "invested", "investment": f"wa@{s - 1}"}] if s > 1 else [])}
    for s in range(1, 4):
        inv[f"wb@{s}"] = {"name": f"B +{s}", "cost": {"ore": s}, "growth_target": "wb", "growth_stage": s, "category": "무기 강화",
                          "requires": [{"type": "gear", "gear": "wB"}] + ([{"type": "invested", "investment": f"wb@{s - 1}"}] if s > 1 else [])}
        inv[f"acc@{s}"] = {"name": f"장신구 +{s}", "cost": {"ore": 2 * s}, "growth_target": "acc", "growth_stage": s, "category": "장신구 강화",
                           "requires": [{"type": "invested", "investment": f"acc@{s - 1}"}] if s > 1 else []}
    return {"actors": {"a1": {"name": "가"}, "a2": {"name": "나"}}, "investments": inv,
            "currencies": {"gold": {"name": "골드"}, "ore": {"name": "광석"}},
            "contents": {"c1": {"name": "전투", "kind": "battle", "unlock": []}},
            "reward_rules": {"r1": {"content": "c1", "when": "success", "grant": {"ore": 3}}},
            "conversions": {}, "milestones": [{"id": k, "name": k, "when": []} for k in ("E1", "E2", "E3")],
            "gear": {"wA": {"name": "A"}, "wB": {"name": "B"}}, "policies": {}, "calendar": {}}


def crit(key, ch, measure, value, plan, kind="target", need="required", actor="a1", **kw):
    return dict({"key": key, "order": int(key[1:]), "name": key, "chapter": ch, "scope": "character", "actor": actor, "axis": None, "need": need,
                 "measure": measure, "kind": kind, "unit": "단계", "op": "ge", "value": value, "bundle": None, "plan": plan, "rate": None,
                 "p90_max": None, "p95_max": None, "basis": None, "cell": "성장목표!X1", "target_name": measure, "gear": None, "off": False}, **kw)


def tempo(crits, chapters=None):
    chs = chapters or [("C1", None, "E1", 30)]
    return {"chapters": [{"key": k, "order": i + 1, "name": k, "act": 1, "act_name": "1막", "enter": en, "exit": ex, "plan": pl, "win_from": None, "win_to": None}
                         for i, (k, en, ex, pl) in enumerate(chs)], "criteria": crits}


def rec(idx, evs, end, reason="time", tx=None):
    """evs = [(분, 종류, 대상, 부가[, 캐릭터])] 시간순. 거래는 투자마다 한 줄씩 만든다(같은 분도 순번이 다르다)."""
    txs, glog = list(tx or []), []
    pack = small_pack()
    for e in evs:
        t, kind, key, ex = e[:4]
        who = e[4] if len(e) > 4 else "a1"
        if kind in ("ok", "fail"):
            for cur, q in (pack["investments"][key].get("cost") or {}).items():
                txs.append([t, 1, key, cur, q, who, 1])
        glog.append([len(txs), t, who, kind, key, ex])
    acts, t = [], 0.0
    marks = sorted({float(e[0]) for e in evs if e[0] > 0} | {float(end)})
    for m in marks:                                         # 활동이 끝나는 분마다 활동 하나(대기 없음 → 플레이 분 = 접속 분)
        if m > t:
            acts.append([t, m - t, "c1", True, sum(1 for x in txs if x[0] < m), 1])
            t = m
    return {"idx": idx, "tx": txs, "glog": glog, "acts": acts, "ses": [0.0], "open": {"gold": 1000, "ore": 1000},
            "end": {"actual": float(end), "reason": reason}}


def run_eval(recs, tm, pack=None, grid=()):
    pack = pack or small_pack()
    spec = T.spec_of(tm, pack)
    acc = T.evaluate(recs, spec, pack, grid)
    return acc, spec, T.summarize(acc, spec, pack)


class Counting(unittest.TestCase):
    """§10 N=100: 50명 20분, 39명 30분, 5명 50분, 6명 60분까지 미달. 목표 30분."""

    def recs(self, extra=None, reason="cycle_complete"):
        out = []
        for i in range(100):
            t = 20 if i < 50 else 30 if i < 89 else 50 if i < 94 else (extra if extra and i == 94 else None)
            evs = ([(t, "ok", "skill", None)] if t else []) + [(60, "event", "E1", None)]
            out.append(rec(i, evs, 60, reason))
        return out

    def test_hundred_players_fixed_answers(self):
        _a, _s, sm = run_eval(self.recs(), tempo([crit("K1", "C1", "skill", 1, 30, kind="once")]))
        c = sm["criteria"][0]
        t = c["time"]["play"]
        self.assertEqual((c["n"], c["by_plan"], t["achieved"]), (100, 89, 94))
        self.assertEqual((t["p50"], t["p90"], t["p95"]), (20.0, 50.0, None))
        self.assertFalse(t["full"])
        self.assertAlmostEqual(t["mean"], 25.74468085, places=6)          # 2,420 / 94
        self.assertEqual(c["state"], {"in_time": 89, "late": 5, "cycle_end": 6, "window": 0, "tech": 0})

    def test_one_more_at_55_moves_only_p95(self):
        _a, _s, sm = run_eval(self.recs(extra=55), tempo([crit("K1", "C1", "skill", 1, 30, kind="once")]))
        t = sm["criteria"][0]["time"]["play"]
        self.assertEqual((t["p50"], t["p90"], t["p95"], t["achieved"]), (20.0, 50.0, 55.0, 95))

    def test_technical_stop_stays_in_the_denominator(self):
        recs = self.recs()
        recs[0] = {"idx": 0, "error": "RuntimeError: x"}
        _a, _s, sm = run_eval(recs, tempo([crit("K1", "C1", "skill", 1, 30, kind="once")]))
        c = sm["criteria"][0]
        self.assertEqual((c["n"], c["by_plan"], c["state"]["tech"]), (100, 88, 1))

    def test_lost_before_percentile_is_held(self):
        """관측이 25분에 끝난 표본이 12명이면 88명만으로 P90을 확정하지 않는다."""
        out = [rec(i, [(20 if i < 50 else 30, "ok", "skill", None), (60, "event", "E1", None)], 60, "cycle_complete") for i in range(92)]
        out += [rec(92 + i, [(10, "event", "E2", None)], 25) for i in range(8)]
        _a, _s, sm = run_eval(out, tempo([crit("K1", "C1", "skill", 1, 30, kind="once")]))
        t = sm["criteria"][0]["time"]["play"]
        self.assertEqual((t["p50"], t["p90"], t["p95"]), (20.0, 30.0, None))
        self.assertTrue(t["p50_held"] is False and t["lost"] == 8)

    def test_result_is_the_same_however_samples_are_split(self):
        recs = self.recs()
        tm = tempo([crit("K1", "C1", "skill", 1, 30, kind="once")])
        pack = small_pack()
        spec = T.spec_of(tm, pack)
        grid = [0, 20, 40, 60]
        whole = T.cell_doc(T.evaluate(recs, spec, pack, grid), spec, pack, grid)
        acc = T.new_acc()
        for part in (recs[70:], recs[:33], recs[33:70]):                  # 순서도 바꿔 합친다
            T.merge(acc, T.evaluate(part, spec, pack, grid))
        split = T.cell_doc(acc, spec, pack, grid)
        self.assertEqual(json.dumps(whole, sort_keys=True), json.dumps(split, sort_keys=True))


class Cases(unittest.TestCase):
    """§10 한 표본 사례. 기대 시각·판정은 손으로 정한 값."""

    def one(self, evs, crits, end=60, chapters=None, **kw):
        _a, _s, sm = run_eval([rec(0, evs, end, **kw)], tempo(crits, chapters))
        return sm

    def test_met_from_the_start_is_minute_zero(self):
        sm = self.one([(0, "ok", "gift", None), (40, "event", "E1", None)], [crit("K1", "C1", "gift", 1, 30, kind="once")])
        self.assertEqual(sm["criteria"][0]["time"]["play"]["p50"], 0.0)
        self.assertEqual(sm["criteria"][0]["by_plan"], 1)
        self.assertEqual(sm["growth"]["0"]["free"]["mean"], 1)             # 0원 투자는 직접 성장 횟수가 아니다
        self.assertEqual(sm["growth"]["0"]["steps"]["mean"], 0)

    def test_reaching_exactly_at_the_deadline_counts(self):
        sm = self.one([(30, "ok", "skill", None), (40, "event", "E1", None)], [crit("K1", "C1", "skill", 1, 30, kind="once")])
        c = sm["criteria"][0]
        self.assertEqual((c["by_plan"], c["state"]["in_time"], c["at_plan"]["hold"]), (1, 1, 1))

    def test_drop_and_recover_keep_first_and_current_apart(self):
        """10분 +2 → 20분 실패로 +1 → 50분 +2 회복. 최초 달성 10분, 30분 시점 보유는 +1(미충족)."""
        evs = [(5, "ok", "make_a", None), (5, "gear", "wA", "make_a"), (8, "ok", "wa@1", None), (10, "ok", "wa@2", None),
               (20, "fail", "wa@3", ["wa@2"]), (50, "ok", "wa@2", None), (55, "event", "E1", None)]
        sm = self.one(evs, [crit("K1", "C1", "wa", 2, 30)])
        c = sm["criteria"][0]
        self.assertEqual(c["time"]["play"]["p50"], 10.0)
        self.assertEqual((c["by_plan"], c["at_plan"]["hold"], c["at_plan"]["p50"]), (1, 0, 1.0))
        self.assertEqual((c["at_exit"]["hold"], c["at_exit"]["p50"]), (1, 2.0))
        g = sm["growth"]["0"]
        self.assertEqual((g["recover"]["mean"], g["fail"]["mean"], g["direct"]["mean"]), (1, 1, 3))

    def test_same_minute_drop_uses_ledger_order(self):
        """같은 10분에 +2 성공 뒤 실패로 하락: 최초 달성은 10분, 그 분의 보유는 +1."""
        evs = [(5, "ok", "make_a", None), (5, "gear", "wA", "make_a"), (8, "ok", "wa@1", None), (10, "ok", "wa@2", None),
               (10, "fail", "wa@3", ["wa@2"]), (55, "event", "E1", None)]
        c = self.one(evs, [crit("K1", "C1", "wa", 2, 10)])["criteria"][0]
        self.assertEqual((c["time"]["play"]["p50"], c["by_plan"], c["at_plan"]["hold"], c["at_plan"]["p50"]), (10.0, 1, 0, 1.0))

    def test_chapter_never_entered_stays_in_n(self):
        chs = [("C1", None, "E1", 30), ("C2", "E1", "E2", 60)]
        recs = [rec(0, [(20, "event", "E1", None), (40, "ok", "skill", None), (50, "event", "E2", None)], 50, "cycle_complete"),
                rec(1, [(10, "ok", "gift", None)], 80)]
        _a, _s, sm = run_eval(recs, tempo([crit("K1", "C2", "skill", 1, 60, kind="once")], chs))
        c, ch = sm["criteria"][0], sm["chapters"][1]
        self.assertEqual((ch["n"], ch["entered"], ch["exited"]), (2, 1, 1))
        self.assertEqual((c["n"], c["by_plan"], c["time"]["play"]["achieved"]), (2, 1, 1))
        self.assertEqual(c["time"]["play"]["p90"], None)                   # 2명 중 1명만 달성 → 90%에 닿지 못함
        self.assertEqual(c["state"]["window"], 1)                           # 첫 회차가 끝나지 않은 채 관측이 끝난 표본

    def test_one_actor_does_not_satisfy_the_other(self):
        sm = self.one([(10, "ok", "skill", "a1", "a1"), (40, "event", "E1", None)],
                      [crit("K1", "C1", "skill", 1, 30, kind="once"), crit("K2", "C1", "skill", 1, 30, kind="once", actor="a2")])
        self.assertEqual([c["by_plan"] for c in sm["criteria"]], [1, 0])
        self.assertEqual(sm["comps"][0]["by_plan"], 0)

    def test_joint_target_needs_the_same_moment(self):
        """무기 +2는 10~20분, 장신구 +1은 30분부터. 무기는 50분에 회복 → 동시에 충족한 첫 시각은 50분."""
        evs = [(5, "ok", "make_a", None), (5, "gear", "wA", "make_a"), (8, "ok", "wa@1", None), (10, "ok", "wa@2", None),
               (20, "fail", "wa@3", ["wa@2"]), (30, "ok", "acc@1", None), (50, "ok", "wa@2", None), (55, "event", "E1", None)]
        sm = self.one(evs, [crit("K1", "C1", "wa", 2, 40), crit("K2", "C1", "acc", 1, 40)])
        self.assertEqual([c["time"]["play"]["p50"] for c in sm["criteria"]], [10.0, 30.0])
        self.assertEqual((sm["comps"][0]["time"]["play"]["p50"], sm["comps"][0]["by_plan"]), (50.0, 0))

    def test_replaced_gear_is_not_reported_as_kept(self):
        """A +2를 만든 뒤 B로 교체: A 기준의 최초 달성은 남고 챕터 끝의 보유는 「상위 교체」, B는 +0."""
        evs = [(5, "ok", "make_a", None), (5, "gear", "wA", "make_a"), (8, "ok", "wa@1", None), (10, "ok", "wa@2", None),
               (20, "ok", "make_b", None), (20, "ungear", "wA", "make_b"), (20, "gear", "wB", "make_b"), (40, "event", "E1", None)]
        sm = self.one(evs, [crit("K1", "C1", "wa", 2, 30), crit("K2", "C1", "wb", 1, 30)])
        a, b = sm["criteria"]
        self.assertEqual((a["time"]["play"]["p50"], a["at_exit"]["gone"], a["at_exit"]["hold"]), (10.0, 1, 0))
        self.assertEqual((b["at_exit"]["p50"], b["time"]["play"]["achieved"]), (0.0, 0))      # A의 +2가 B의 +2가 되지 않는다
        self.assertEqual(sm["growth"]["0"]["swap"]["mean"], 1)

    def test_several_steps_in_one_minute_are_one_growth_moment(self):
        evs = [(12, "ok", "acc@1", None), (12, "ok", "acc@2", None), (12, "ok", "acc@3", None), (40, "event", "E1", None)]
        g = self.one(evs, [crit("K1", "C1", "acc", 3, 30)])["growth"]["0"]
        self.assertEqual((g["steps"]["mean"], g["moments"]["mean"], g["burst"]["mean"]), (3, 1, 3))
        self.assertEqual((g["first"]["p50"], g["gap"]["p50"]), (12.0, 28.0))            # 최장 공백 12→40분

    def test_growth_after_first_cycle_is_not_counted(self):
        evs = [(40, "event", "E1", None), (50, "ok", "skill", None)]
        c = self.one(evs, [crit("K1", "C1", "skill", 1, 30, kind="once")])["criteria"][0]
        self.assertEqual((c["time"]["play"]["achieved"], c["state"]["cycle_end"]), (0, 1))

    def test_unset_criterion_is_not_judged(self):
        sm = self.one([(10, "ok", "skill", None), (40, "event", "E1", None)], [crit("K1", "C1", "skill", None, 30, kind="once")])
        self.assertTrue(sm["criteria"][0]["skip"])

    def test_already_met_before_chapter_is_marked_not_zero_length(self):
        chs = [("C1", None, "E1", 30), ("C2", "E1", "E2", 60)]
        c = self.one([(10, "ok", "skill", None), (20, "event", "E1", None), (50, "event", "E2", None)],
                     [crit("K1", "C2", "skill", 1, 60, kind="once")], chapters=chs)["criteria"][0]
        self.assertEqual((c["pre"], c["seg"]["pre"]), (1, 1))

    def test_shortage_names_the_competing_optional_spend(self):
        """광석 5개: 필수 A +3(3개)이 남았는데 선택 장신구가 4개를 먼저 썼다 → 공급 부족 + 선택 소비."""
        r = rec(0, [(5, "ok", "make_a", None), (5, "gear", "wA", "make_a"), (8, "ok", "wa@1", None), (10, "ok", "wa@2", None),
                    (15, "ok", "acc@1", None), (18, "ok", "acc@2", None), (55, "event", "E1", None)], 55)
        r["open"] = {"gold": 10, "ore": 10}                            # 1+2(무기) + 2+4(장신구) = 9 → 1개 남음, 필요 3
        _a, _s, sm = run_eval([r], tempo([crit("K1", "C1", "wa", 3, 30), crit("K2", "C1", "acc", 3, 30, need="optional")]))
        why = {t["code"]: t["text"] for t in sm["criteria"][0]["why"]["top"]}
        self.assertEqual(why.get("supply"), "광석")
        self.assertIn("장신구 강화", why.get("compete", ""))

    def test_period_limit_looks_through_exchanges(self):
        """광석을 주는 전투는 하루 1회를 다 했다. 인장으로 바꾸는 길이 남아 보여도 인장을 더 얻을 수 없으면 기간 한도에 걸린 것이고,
        인장을 주는 전투가 남아 있으면 아직 한도에 걸린 것이 아니다."""
        def codes(seal_rule):
            pack = small_pack()
            pack["currencies"]["seal"] = {"name": "인장"}
            pack["contents"]["c2"] = {"name": "인장 전투", "kind": "battle", "unlock": []}
            pack["reward_rules"]["r1"]["limit"] = {"count": 1, "period": "day"}
            pack["reward_rules"].update(seal_rule)
            pack["conversions"] = {"shop": {"name": "인장 상점", "trigger": "need", "inputs": {"seal": 1}, "outputs": {"ore": 10}, "limit": {"count": 50, "period": "week"}}}
            r = rec(0, [(10, "ok", "acc@1", None), (55, "event", "E1", None)], 55)
            r["open"] = {"ore": 2}                                      # 장신구 +1에 2개를 쓰고 +2에 4개가 모자란다
            _a, _s, sm = run_eval([r], tempo([crit("K1", "C1", "acc", 2, 30)]), pack)
            return {t["code"] for t in sm["criteria"][0]["why"]["top"]}
        lim = {"count": 1, "period": "day"}
        self.assertIn("limit", codes({}))
        self.assertIn("limit", codes({"r2": {"content": "c1", "when": "success", "grant": {"seal": 1}, "limit": lim}}))
        self.assertNotIn("limit", codes({"r2": {"content": "c2", "when": "success", "grant": {"seal": 1}, "limit": lim}}))

    def test_optional_spend_delay_is_an_estimate_from_the_ledger(self):
        """10·20·30분에 광석 3개씩. 필수 장신구 +2(2+4개)보다 먼저 선택 무기 +1(1개)을 샀다 → 1개 ÷ (9개/30분) = 3.33분."""
        tx = [[10, 0, "r1", "ore", 3, "a1", 1], [10, 1, "acc@1", "ore", 2, "a1", 1], [10, 1, "wa@1", "ore", 1, "a1", 1], [20, 0, "r1", "ore", 3, "a1", 1],
              [30, 0, "r1", "ore", 3, "a1", 1], [30, 1, "acc@2", "ore", 4, "a1", 1]]
        glog = [[0, 0, "a1", "gear", "wA", "start"], [2, 10, "a1", "ok", "acc@1", None], [3, 10, "a1", "ok", "wa@1", None], [6, 30, "a1", "ok", "acc@2", None], [6, 40, "a1", "event", "E1", None]]
        r = {"idx": 0, "tx": tx, "glog": glog, "acts": [[0, 10, "c1", True, 0, 1], [10, 10, "c1", True, 3, 1], [20, 10, "c1", True, 4, 1], [30, 10, "c1", True, 6, 1]],
             "ses": [0.0], "open": {"gold": 0, "ore": 0}, "end": {"actual": 40.0, "reason": "cycle_complete"}}
        _a, _s, sm = run_eval([r], tempo([crit("K1", "C1", "acc", 2, 35), crit("K2", "C1", "wa", 1, 35, need="optional")]))
        d = sm["criteria"][0]["delay"]
        self.assertEqual((d["n"], d["p50"], d["item_name"]), (1, 3.33, "광석"))

    def test_overspeed_when_next_required_is_already_done(self):
        chs = [("C1", None, "E1", 30), ("C2", "E1", "E2", 60)]
        sm = self.one([(10, "ok", "skill", None), (20, "event", "E1", None), (50, "event", "E2", None)], [crit("K1", "C2", "skill", 1, 60, kind="once")], chapters=chs)
        self.assertEqual((sm["over"]["0"]["done"], sm["over"]["0"]["next_n"]), (1, 1))

    def test_ledger_identity_and_no_double_counting(self):
        chs = [("C1", None, "E1", 30), ("C2", "E1", "E2", 60)]
        tx = [[10, 0, "r1", "ore", 3, "a1", 1]]
        r = rec(0, [(20, "event", "E1", None), (40, "ok", "acc@1", None), (50, "event", "E2", None)], 50, "cycle_complete", tx=tx)
        r["glog"][0][0] = 1
        r["open"] = {"ore": 7}
        acc, spec, sm = run_eval([r], tempo([crit("K1", "C2", "acc", 1, 60)], chs))
        led = T.ledger_doc(acc, spec, small_pack())
        a, b = (next(x for x in led[k]["rows"] if x["item"] == "ore") for k in ("0", "1"))
        self.assertEqual((a["opening"], a["received"], a["spent"], a["closing"]), (7, 3, 0, 10))
        self.assertEqual((b["opening"], b["received"], b["spent"], b["closing"]), (10, 0, 2, 8))
        self.assertEqual(sm["bad"], 0)


class Compare(unittest.TestCase):
    def test_pairs_report_one_sided_results(self):
        tm = tempo([crit("K1", "C1", "skill", 1, 30, kind="once")])
        a, sa, _ = run_eval([rec(0, [(20, "ok", "skill", None)], 60), rec(1, [(30, "ok", "skill", None)], 60), rec(2, [], 60)], tm)
        b, sb, _ = run_eval([rec(0, [(15, "ok", "skill", None)], 60), rec(1, [], 60), rec(2, [(40, "ok", "skill", None)], 60)], tm)
        p = T.compare(a["rows"], b["rows"], sa, sb)["criteria"][0]
        self.assertEqual((p["both"], p["mean"], p["faster"], p["only_a"], p["only_b"]), (1, -5.0, 1, 1, 1))


    def test_pair_difference_in_days_can_go_the_other_way(self):
        """플레이 분은 30 → 40으로 늘었지만 2번째 접속(2일)에서 1번째 접속(1일)으로 당겨진 짝: 분 +10, 경과일 −1."""
        slow, fast = rec(0, [(30, "event", "E1", None)], 30), rec(0, [(40, "event", "E1", None)], 40)
        slow["ses"] = [0.0, 20.0]
        slow["acts"] = [[0.0, 20.0, "c1", True, 0, 1], [20.0, 10.0, "c1", True, 0, 2]]
        a, sa, _ = run_eval([slow], tempo([]))
        b, sb, _ = run_eval([fast], tempo([]))
        p = T.compare(a["rows"], b["rows"], sa, sb)["chapters"][0]
        self.assertEqual((p["mean"], p["slower"], p["day"], p["day_faster"], p["day_slower"]), (10.0, 1, -1.0, 1, 0))


# ------------------------------------------------------------------ 첫 회차 원본(90레벨 시작 → 115레벨 첫 주력 장비)
def compiled(name=FIRST):
    return W.compile_source((W.WB_DIR / name).read_bytes())


class FirstCycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = compiled()
        cls.pack, cls.tempo = cls.res["pack"], cls.res["tempo"]
        cls.pack["policies"]["simulation_days"] = 45                              # 본 실행과 같은 관측 기간(원본에 적은 45일)
        cls.recs = R.simulate(cls.pack, "base_120", "gear_first", 4801, 0, 6)
        cls.spec = T.spec_of(cls.tempo, cls.pack)

    def test_source_compiles_and_original_is_kept(self):
        self.assertFalse(self.res["errors"])
        self.assertEqual(len(self.tempo["chapters"]), 9)
        self.assertEqual({c["act"] for c in self.tempo["chapters"]}, {1, 2, 3, 4, 5})
        old = compiled("heroes_kr_econ_47.xlsx")
        self.assertFalse((old.get("tempo") or {}).get("chapters"))              # 47차 원본에는 첫 회차 기준을 섞지 않는다

    def test_same_sample_continues_from_90_to_115(self):
        """90에서 시작한 같은 표본이 실제 사건으로 다음 구간에 들어가 115 첫 주력 장비까지 간다. 비면 막힌 이유가 있어야 한다."""
        names = {x["id"]: x["name"] for x in self.pack["milestones"]}
        for r in self.recs:
            L = T.Line(r, self.pack, T.index_of(self.pack))
            seq = [e[6] for e in L.ev if e[4] == "event"]
            exits = [c["exit"] for c in self.tempo["chapters"]]
            self.assertEqual([x for x in seq if x in exits], exits, [names[x] for x in seq])
            self.assertEqual(r["end"]["reason"], "cycle_complete")
            lv = [e[6] for e in L.ev if e[4] == "level"]
            self.assertEqual(lv, list(range(91, 116)))                           # 레벨은 받은 경험치로만 하나씩 오른다
            row = T.sample_eval(r, self.spec, self.pack, L.ix)
            times = [b[1][0] for b in row["ch"]]
            self.assertEqual(times, sorted(times))
            for (_a, b), (a2, _b2) in zip(row["ch"], row["ch"][1:]):
                self.assertEqual(b, a2)                                          # 앞 챕터의 종료 사건 = 다음 챕터의 진입

    def test_plan_minutes_do_not_move_the_player(self):
        """계획 시각을 절반으로 줄여도 실행 기록은 그대로다(계획을 실측에 더하거나 강제 레벨업하지 않는다)."""
        t2 = copy.deepcopy(self.tempo)
        for c in t2["chapters"]:
            c["plan"] = c["plan"] / 2
        a = T.evaluate(self.recs, self.spec, self.pack)
        b = T.evaluate(self.recs, T.spec_of(t2, self.pack), self.pack)
        self.assertEqual([r["ch"] for r in a["rows"]], [r["ch"] for r in b["rows"]])

    def test_gear_and_stock_carry_over_chapters(self):
        acc = T.evaluate(self.recs, self.spec, self.pack)
        self.assertEqual(acc["bad"], 0)
        led = T.ledger_doc(acc, self.spec, self.pack)
        for i in range(len(self.spec["chapters"]) - 1):
            a = {r["item"]: r["closing"] for r in led[str(i)]["rows"]}
            b = {r["item"]: r["opening"] for r in led[str(i + 1)]["rows"]}
            for it, v in a.items():
                self.assertAlmostEqual(b.get(it, 0), v, places=6)

    def test_same_plus_three_on_other_tier_is_other_growth(self):
        ms = {c["measure"] for c in self.tempo["criteria"] if c["kind"] == "target" and c["value"] == 3}
        self.assertGreater(len(ms), 1)

    def test_everyone_counted_once(self):
        acc = T.evaluate(self.recs, self.spec, self.pack)
        sm = T.summarize(acc, self.spec, self.pack)
        for c in sm["criteria"]:
            if not c.get("skip"):
                self.assertEqual(sum(c["state"].values()), 6)


class Official49(unittest.TestCase):
    """49차: 48차 원본이 공식 공지와 어긋났던 곳(기대값은 마영전 패치 노트 P<번호>·가이드 G<번호>에서 손으로 옮겨 적었다).

    고치기 전 원본에서는 붉은 달을 90레벨부터 하루 3회, 미혹의 탑을 90레벨부터, 결사대를 주 1회 이용했고 경험치·레벨 보상은 가정이거나 없었다."""

    RAIDS = {f"raid110_{i}" for i in range(1, 6)} | {f"raid115_{i}" for i in range(1, 5)}
    SQUADS = {f"squad_{i}" for i in range(1, 5)}
    LEVEL_NEED = {106: 85529930, 107: 86104796, 108: 86684205, 109: 87267172, 110: 87854231,        # P971(2021-06-10)
                  111: 88445153, 112: 89040093, 113: 89639013, 114: 90241973, 115: 90848983}        # P1055(2023-03-16)
    LEVEL_GIFT = {95: {"AP": 300}, 100: {"AP": 300},                                                 # P1144(2024-11-14)
                  110: {"AP": 2500, "강화의 비약": 300, "뉴에라의 강화석": 100, "골드": 2000000},
                  115: {"AP": 2500, "고급 강화의 비약": 5, "뉴에라의 강화석": 100, "자르딘 강철": 20, "골드": 2000000}}  # P1181(2025-07-17)
    LEVEL_GOLD = {105: 2000000, 110: 2000000, 115: 2000000}                                          # P1261(2026-11-26, 귀속 골드 100만 → 200만)

    @classmethod
    def setUpClass(cls):
        cls.data = (W.WB_DIR / FIRST).read_bytes()
        cls.res = compiled()
        cls.pack = cls.res["pack"]
        cls.recs = [r for co in ("base_120", "heavy_240") for r in R.simulate(cls.pack, co, "gear_first", 4801, 0, 4)]
        cls.name = {k: c["name"] for k, c in cls.pack["currencies"].items()}
        cls.xp = cls.pack["levels"]["currency"]
        cls.tables = WB.source_tables(cls.data, W.combat_for(W.read_info(cls.data)))

    def level_at(self, r):
        """레벨별 도달 분(거래 원장의 경험치 줄만 더해서 따로 센다)."""
        th, base = self.pack["levels"]["thresholds"], self.pack["levels"]["base"]
        got, out = 0, {}
        for t, kind, _why, item, q, _w, _c in r["tx"]:
            if item == self.xp and kind == 0:
                got += q
                for i, x in enumerate(th):
                    if got >= x:
                        out.setdefault(base + 1 + i, t)
        return out

    def plays(self, r, keys):
        """(시작 분, 날 번호, 콘텐츠). 날 = 그 활동을 시작한 접속(하루 1회 접속)."""
        out = []
        for a in r["acts"]:
            if a[2] in keys and a[3]:
                out.append((a[0], sum(1 for s in r["ses"] if s <= a[0] + 1e-6) - 1, a[2]))
        return out

    def test_entry_levels(self):
        """붉은 달의 기운은 110레벨(P1114), 미혹의 탑은 100레벨(P931)부터만 이용한다."""
        seen = set()
        for r in self.recs:
            lv = self.level_at(r)
            for keys, need in (({"redmoon"}, 110), ({"tower5", "tower20"}, 100)):
                for at, _d, k in self.plays(r, keys):
                    seen.add(k)
                    self.assertGreaterEqual(at + 1e-6, lv[need], (k, at, lv[need]))
        self.assertLessEqual({"redmoon", "tower5"}, seen)                       # 아예 이용하지 않아서 통과하는 일이 없게

    def test_daily_and_weekly_limits(self):
        """붉은 달 하루 1회(P1181), 레이드 전투마다 하루 1회(P971~P1097), 결사대 전투마다 주 2회(P1001)를 넘기지 않고, 결사대는 2회를 실제로 쓴다."""
        week = self.pack["calendar"]["days_per_week"]
        top = 0
        for r in self.recs:
            day, wk = {}, {}
            for _at, d, k in self.plays(r, self.RAIDS | {"redmoon"}):
                day[(d, k)] = day.get((d, k), 0) + 1
            for _at, d, k in self.plays(r, self.SQUADS):
                wk[(d // week, k)] = wk.get((d // week, k), 0) + 1
            self.assertLessEqual(max(day.values()), 1)
            self.assertLessEqual(max(wk.values()), 2)
            top = max(top, max(wk.values()))
        self.assertEqual(top, 2)

    def test_level_experience(self):
        """105→115 레벨별 필요 경험치와 붉은 달·결사대 1회 경험치(P1144·P1114)."""
        th, base = self.pack["levels"]["thresholds"], self.pack["levels"]["base"]
        need = {base + 1 + i: x - (th[i - 1] if i else 0) for i, x in enumerate(th)}
        self.assertEqual({k: need[k] for k in self.LEVEL_NEED}, self.LEVEL_NEED)
        got = {}
        for r in self.pack["reward_rules"].values():
            if self.xp in r["grant"]:
                got.setdefault(r["content"], set()).add(r["grant"][self.xp])
        self.assertEqual(got["redmoon"], {16000000})
        for k in self.SQUADS:
            self.assertEqual(got[k], {21400000}, k)

    def test_level_gifts_once(self):
        """레벨 달성 보상(P1144·P1181·P1261)을 그 레벨에 닿은 분에 한 번만 받는다."""
        claims = self.pack["claims"]
        for r in self.recs:
            lv, got = self.level_at(r), {}
            for t, kind, why, item, q, _w, _c in r["tx"]:
                if kind == 0 and why in claims:
                    got.setdefault(why, []).append((t, self.name[item], q))
            for need, want in self.LEVEL_GIFT.items():
                hit = [v for v in got.values() if {n: q for _t, n, q in v} == want and abs(v[0][0] - lv[need]) < 1e-6]
                self.assertEqual(len(hit), 1, (need, got))
                self.assertEqual(len(hit[0]), len(want))
            gold = {}
            for v in got.values():
                for t, n, q in v:
                    if n == "골드":
                        gold[t] = gold.get(t, 0) + q
            self.assertEqual(gold, {lv[n]: q for n, q in self.LEVEL_GOLD.items()})

    BOX = {"뉴에라의 옷감": 10, "뉴에라의 가죽": 10, "뉴에라의 광석": 10, "뉴에라의 강화석": 10, "뉴에라의 오브": 10}   # P1181(2025-07-17)
    SHOP = [({"여정의 인장": 1}, BOX, 50), ({"여정의 인장": 1}, {"AP": 1000}, 5),                                 # P1254(2026-10-15)
            ({"여정의 인장": 3}, {"매끈한 계승 원석": 1}, 20), ({"여정의 인장": 6}, {"단단한 계승 원석": 1}, 20)]
    RECIPE = {"craft_c110_t": {"골드": 350000, "밀레드의 봉인된 힘": 1, "매끈한 계승석 조각": 3, "단단한 계승석 조각": 1,          # P998(2022-01-06)
                               "뉴에라의 오브": 30, "뉴에라의 옷감": 20, "뉴에라의 광석": 40},
              "craft_c115_t": {"골드": 350000, "브레스의 달빛 봉인된 힘": 1, "매끈한 계승 원석": 3, "단단한 계승 원석": 1,         # P1097(2024-01-18)
                               "뉴에라의 옷감": 50, "뉴에라의 광석": 50, "뉴에라의 오브": 35}}

    def missions(self, r):
        """전투 완수 기록만으로 센 기간 미션 보상(P1114·P1115·P1134·P1181·P1254). 돌려주는 값: 선택 상자로 받을 재료 {날: 개수}, 인장 {주: 개수}.
        일일: 전날 오르나(115) 완수 이력이 있으면 「오르나 2회」 20개, 없고 아르드리(110) 이력이 있으면 「아르드리 2회」 10개.
        주간: 붉은 달 5회 20개. 지난주 오르나 이력이 있으면 「오르나 10회」 인장 12개, 없으면 「아르드리 10회」 인장 6개."""
        week, day, wk = self.pack["calendar"]["days_per_week"], {}, {}
        mats, seals = {}, {}
        for _at, d, k in self.plays(r, self.RAIDS | {"redmoon"}):
            f = "orna" if k.startswith("raid115") else "ardri" if k.startswith("raid110") else k
            day[(d, f)] = day.get((d, f), 0) + 1
            wk[(d // week, f)] = wk.get((d // week, f), 0) + 1
            if f == "redmoon" and wk[(d // week, f)] == 5:
                mats[d] = mats.get(d, 0) + 20
        for (d, f), n in day.items():
            if n >= 2 and f == "orna" and day.get((d - 1, "orna")):
                mats[d] = mats.get(d, 0) + 20
            if n >= 2 and f == "ardri" and day.get((d - 1, "ardri")) and not day.get((d - 1, "orna")):
                mats[d] = mats.get(d, 0) + 10
        for (w, f), n in wk.items():
            if n >= 10 and f == ("orna" if wk.get((w - 1, "orna")) else "ardri"):
                seals[w] = seals.get(w, 0) + (12 if f == "orna" else 6)
        return mats, seals

    def test_period_missions(self):
        """뉴에라 재료 선택 상자는 정해진 레이드·붉은 달을 정해진 횟수만큼 완수한 날에만 받고, 상자 하나에서 10개 또는 20개를 고른다."""
        size = {k: max(c["outputs"].values()) for c in self.pack["conversions"].values() for k in c["inputs"] if "재료 선택 상자" in self.name[k]}
        total = 0
        for r in self.recs:
            got = {}
            for t, kind, _why, item, q, _w, _c in r["tx"]:
                if kind == 0 and item in size:
                    d = sum(1 for s in r["ses"] if s <= t - 1e-6) - 1
                    got[d] = got.get(d, 0) + q * size[item]
            want = self.missions(r)[0]
            self.assertEqual(got, want, (r["cohort"], r["idx"]))
            total += sum(want.values())
        self.assertGreater(total, 0)

    def test_journey_seal(self):
        """레이드·붉은 달을 완수할 때마다 여정의 인장 1개와 주간 미션 인장, 상점에서 재료 상자·AP·계승 원석으로 주간 한도까지 바꾼다(P1254)."""
        clears = self.RAIDS | {"redmoon"}
        wins = seals = boxes = 0
        for r in self.recs:
            wins += sum(1 for a in r["acts"] if a[2] in clears and a[3]) + sum(self.missions(r)[1].values())
            seals += sum(t[4] for t in r["tx"] if t[1] == 0 and self.name[t[3]] == "여정의 인장")
            boxes += sum(1 for t in r["tx"] if t[1] == 0 and self.name[t[3]] == "뉴에라의 오브" and t[4] == 10)
        self.assertGreater(wins, 0)
        self.assertEqual(seals, wins)
        self.assertGreater(boxes, 0)
        got = [({self.name[k]: q for k, q in c["inputs"].items()}, {self.name[k]: q for k, q in (c.get("outputs") or {}).items()}, c.get("limit"))
               for c in self.pack["conversions"].values() if any(self.name[k] == "여정의 인장" for k in c["inputs"])]
        self.assertEqual(got, [(i, o, {"count": n, "period": "week"}) for i, o, n in self.SHOP])

    def test_accessory_recipes(self):
        """110·115 액세서리는 공식 제작 재료(어둠의 허리띠 P998, 어둠 속 달빛 P1097)를 그대로 쓴다."""
        inv = {i: x for i, x in self.pack["investments"].items() if i.startswith("craft_c11")}
        self.assertEqual({i.split("@")[0]: {self.name[k]: q for k, q in x["cost"].items()} for i, x in inv.items()}, self.RECIPE)

    def test_no_false_missing_claims(self):
        """공식 자료가 있는 것을 없다고 적지 않는다. 쓰지 않은 공식 보급 장비(+12, G49)는 뺐다고 밝힌다."""
        text = "\n".join(str(v) for rows in self.tables.values() for r in rows for v in r.values() if v is not None)
        for bad in ("공식 경험치 미공개", "공식 레벨 경험치 미공개", "공식 획득처 미공개", "가정 clear_per_week_squad", "가정 clear_per_day_raid",
                    "미공개", "공개 자료 없음", "newera_select_qty"):
            self.assertNotIn(bad, text)
        gear = next(r for r in self.tables["claims"] if r["key"] == "start_gear")["extra"]["basis"]
        self.assertIn("+12", gear)
        self.assertNotIn("공개 자료 없음", gear)
        a = {r["key"]: r for r in self.tables["assumptions"]}
        self.assertIn("+12", a["supply_gear"]["why"])
        self.assertFalse({"clear_per_week_squad", "clear_per_day_raid"} & set(a))       # 공식 값은 가정 표에 두지 않는다


class Enhance50(unittest.TestCase):
    """50차: 48차 원본의 장비 강화가 공식 자료와 어긋났던 곳. 기대값은 가이드 G65·G66·G68·G158과 패치 노트 P1055·P1181·P1202에서 손으로 옮겨 적었다.

    고치기 전 원본에서는 115레벨 장비를 「강화의 비약」으로 강화했고(공식은 「고급 강화의 비약」), +9 이상에서 실패하면 +0으로 돌아갔으며,
    연속 실패 보너스가 없었고, 주간 레이드 보상(오르나 10회)을 여러 주에 걸쳐 모아 그 자리에서 받았다."""

    #  115레벨 무기·방어구 강화 1회 비용(G68 8번 표): +0→+1 ~ +14→+15
    GOLD = [20000, 23000, 26000, 30000, 35000, 40000, 46000, 53000, 61000, 70000, 81000, 93000, 107000, 123000, 141000]
    ELIXIR = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 7, 8, 9, 10]
    STONE = [2, 2, 2, 3, 3, 4, 4, 4, 5, 5, 6, 7, 8, 9, 10]
    RATES = {11: [0.45, 0.47, 1.0], 12: [0.40, 0.42, 1.0],                                  # G66: 연속 실패 0·1·2…회 뒤의 성공 확률
             13: [0.35, 0.37, 0.40, 1.0], 14: [0.30, 0.32, 0.35, 0.40, 1.0], 15: [0.25, 0.27, 0.30, 0.35, 0.38, 1.0]}

    @classmethod
    def setUpClass(cls):
        cls.pack = compiled()["pack"]
        cls.name = {k: c["name"] for k, c in cls.pack["currencies"].items()}

    def rich(self, *targets):
        """재료를 넉넉히 갖고 시작해 대상 장비를 +15까지 강화하는 팩(강화 규칙만 보려고 행동 목표 단계와 시작 재고만 바꾼다)."""
        p = copy.deepcopy(self.pack)
        p["policies"]["invest_stops"] = [i for i in p["policies"]["invest_stops"] if i.split("@")[0] not in targets]
        p["start_stock"] = {k: 10 ** 7 for k, n in self.name.items() if n in ("골드", "강화의 비약", "고급 강화의 비약", "뉴에라의 강화석")}
        return p

    def long(self, days=28):
        """마지막 이야기 전투를 막고 days일 동안 계속 플레이하는 팩(주간 보상이 여러 번 도는 것을 보려고)."""
        p = copy.deepcopy(self.pack)
        p["contents"]["s7"]["unlock"].append({"type": "cycle", "min": 999})
        p["policies"]["simulation_days"] = days
        return p

    def test_115_gear_uses_advanced_elixir(self):
        """오르나(115레벨) 장비 강화 재료는 「고급 강화의 비약」이다(P1055·G65). 110레벨 이하는 「강화의 비약」."""
        for f in ("weapon", "armor"):
            got = [{self.name[k]: q for k, q in self.pack["investments"][f"{f}115_t@{s}"]["cost"].items()} for s in range(1, 16)]
            self.assertEqual(got, [{"골드": a, "고급 강화의 비약": b, "뉴에라의 강화석": c} for a, b, c in zip(self.GOLD, self.ELIXIR, self.STONE)])
            low = {self.name[k] for lv in (105, 110) for s in range(1, 16) for k in self.pack["investments"][f"{f}{lv}_t@{s}"]["cost"]}
            self.assertEqual(low, {"골드", "강화의 비약", "뉴에라의 강화석"})

    def test_ledger_spends_advanced_elixir(self):
        """실행 거래에서도 115레벨 장비 강화에 쓴 비약은 전부 「고급 강화의 비약」이다."""
        spent = {}
        for r in R.simulate(self.pack, "base_120", "gear_first", 4801, 0, 4):
            for _t, kind, why, item, q, _w, _c in r["tx"]:
                if kind == 1 and why.split("@")[0] in ("weapon115_t", "armor115_t") and "비약" in self.name[item]:
                    spent[self.name[item]] = spent.get(self.name[item], 0) + q
        self.assertEqual(set(spent), {"고급 강화의 비약"})

    def test_fail_above_plus_9_keeps_the_stage(self):
        """+9 이상에서 실패하면 「영혼을 되살린」 상태로 그 단계에서 바로 다시 강화하고(P1202), 정해진 횟수를 연속 실패하면 다음은 반드시 성공한다(G66)."""
        p = self.rich("weapon115_t", "armor115_t")
        cap = {s: len(v) - 1 for s, v in self.RATES.items()}
        seen, streak = set(), 0
        for r in R.simulate(p, "heavy_240", "gear_first", 4801, 0, 12):
            self.assertNotIn("error", r)
            run = {}
            for _l, _t, _a, kind, key, ex in r["glog"]:
                tk, _, st = key.partition("@") if isinstance(key, str) else ("", "", "")
                if tk not in ("weapon115_t", "armor115_t") or kind not in ("ok", "fail") or int(st) < 9:
                    continue
                st = int(st)
                if kind == "ok":
                    run[(tk, st)] = 0
                    continue
                self.assertEqual(ex, [], (key, "실패했는데 단계가 떨어짐"))
                run[(tk, st)] = run.get((tk, st), 0) + 1
                seen.add(st)
                if st in cap:
                    self.assertLessEqual(run[(tk, st)], cap[st], key)
                    streak = max(streak, run[(tk, st)])
        self.assertTrue({13, 14, 15} <= seen, seen)
        self.assertGreaterEqual(streak, 3)                                         # 연속 실패가 실제로 쌓이는 표본이 있어야 한다

    def test_rate_after_consecutive_fails(self):
        """연속으로 실패할 때 실제로 적용되는 성공 확률이 공식 표(G66)와 같고, 성공하면 처음 확률로 돌아간다."""
        class Never:
            def random(self):
                return 0.999999
        for st, want in self.RATES.items():
            p = self.rich("weapon115_t")
            g = W.GrowthSim(p, "base_120", variant_settings(p, settle=W.SETTLE), seed=1, run_index=0)
            g.rng_enh = Never()
            iid = f"weapon115_t@{st}"
            got = []
            for _ in range(len(want)):
                g._pending_event = {}
                ok = g._roll(iid, p["investments"][iid])
                got.append(g._pending_event["enhance"][0]["rate"])
            self.assertEqual(got, want, iid)
            self.assertTrue(ok)
            g._pending_event = {}
            g._roll(iid, p["investments"][iid])
            self.assertEqual(g._pending_event["enhance"][0]["rate"], want[0])

    def test_weekly_raid_reward(self):
        """주간 레이드 보상: 한 주에 오르나 레이드를 10회 이긴 다음 주에 「고급 강화의 비약 10개 묶음 상자」 2개(G158, 2026-10-15 기준)."""
        week, total = self.pack["calendar"]["days_per_week"], 0
        for r in R.simulate(self.long(), "base_120", "gear_first", 4801, 0, 2):
            self.assertNotIn("error", r)
            wins, got = {}, {}
            for a in r["acts"]:
                if a[2].startswith("raid115") and a[3]:
                    w = (sum(1 for s in r["ses"] if s <= a[0] + 1e-6) - 1) // week
                    wins[w] = wins.get(w, 0) + 1
            for t, kind, _why, item, q, _w, _c in r["tx"]:
                if kind == 0 and self.name[item] == "고급 강화의 비약 10개 묶음 상자 (ID 공유 가능)":
                    w = (sum(1 for s in r["ses"] if s <= t + 1e-6) - 1) // week
                    got[w] = got.get(w, 0) + q
            last = (len(r["ses"]) - 1) // week
            self.assertEqual(got, {w + 1: 2 for w, n in wins.items() if n >= 10 and w + 1 <= last}, wins)
            total += sum(got.values())
        self.assertGreater(total, 0)

    def test_player_weighs_the_drop_chance(self):
        """남은 부족이 고급 강화의 비약뿐이면 기대량이 큰 전투로 간다: 오르나 레이드 0.2개/15분 > 아르드리 레이드 0.1개/12분(가정값 표).

        고치기 전에는 확률 지급을 확정 1개로 세어 1개/12분인 아르드리만 돌았고, 가벼운 이용은 115레벨 장비를 만든 뒤 오르나를 한 번도 가지 않았다."""
        p = copy.deepcopy(self.pack)
        p["policies"]["simulation_days"] = 45
        late = []
        for r in R.simulate(p, "light_60", "gear_first", 4801, 0, 3):
            self.assertNotIn("error", r)
            made = max(t for _l, t, _a, kind, key, _e in r["glog"] if kind == "gear" and key in ("w115", "a115", "c115"))
            acts = [a[2] for a in r["acts"] if a[0] > made + 60]
            late.append((sum(a.startswith("raid115") for a in acts), sum(a.startswith("raid110") for a in acts)))
        self.assertGreater(sum(o for o, _a in late), sum(a for _o, a in late), late)


class CriteriaOnly(unittest.TestCase):
    """평가 기준과 플레이 행동은 따로다."""

    @classmethod
    def setUpClass(cls):
        cls.data = (W.WB_DIR / FIRST).read_bytes()
        cls.res = compiled()

    def edited(self, changes):
        from growthsim.source_policy import patch_table_cells
        out, changed, probs = patch_table_cells(self.data, changes)
        self.assertEqual(probs, [])
        self.assertEqual(len(changed), len(changes))
        return W.compile_source(out)

    def test_criteria_edit_changes_no_transaction(self):
        k = self.res["tempo"]["criteria"][0]["key"]
        ch = self.res["tempo"]["chapters"][0]["key"]
        new = self.edited([{"table": "goals", "key": k, "field": "min", "value": 1}, {"table": "goals", "key": k, "field": "deadline", "value": 77},
                           {"table": "goals", "key": k, "field": "need", "value": "optional"}, {"table": "roadmap", "key": ch, "field": "plan_end", "value": 77}])
        self.assertFalse(new["errors"])
        self.assertEqual((new["tempo"]["criteria"][0]["value"], new["tempo"]["criteria"][0]["plan"], new["tempo"]["chapters"][0]["plan"]), (1, 77, 77))
        self.assertEqual(R.behaviour(self.res["pack"]), R.behaviour(new["pack"]))
        a = R.simulate(self.res["pack"], "base_120", "gear_first", 4801, 3, 1)[0]
        b = R.simulate(new["pack"], "base_120", "gear_first", 4801, 3, 1)[0]
        for f in ("tx", "glog", "acts", "ses", "end", "open"):
            self.assertEqual(a[f], b[f], f)

    def test_cost_edit_is_a_new_behaviour(self):
        T0 = WB.source_tables(self.data, W.combat_for(W.read_info(self.data)))
        combat = W.combat_for(W.read_info(self.data))
        eco = WB.compile_book(self.data, combat)["economy"]
        run = E.run_config(eco)
        base = E.list_conditions(eco)[0]
        inv = next(v for v in self.res["pack"]["investments"].values() if v.get("growth_target") and v.get("cost") and v["growth_stage"] == 1)
        it, q = next(iter(inv["cost"].items()))
        cond = {"key": "X", "name": "x", "vars": [{"var": "단계 비용", "target": inv["growth_target"], "stage": 1, "item": it, "value": str(q + 1)}], "systems": []}
        p0, _r, e0, _t = E.build(T0, combat, base, run)
        p1, _r, e1, _t, rs = E.build(T0, combat, cond, run, detail=True)
        self.assertEqual((e0, e1), ([], []))
        self.assertNotEqual(R.behaviour(p0), R.behaviour(p1))
        self.assertEqual([(c["before"], c["after"]) for c in rs["changes"]], [(q, q + 1)])

    def test_twelve_chapters_and_two_actors_need_no_code(self):
        """구간 12개·챕터에 두 캐릭터·목표 추가를 평가 입력만으로 받는다."""
        tm = copy.deepcopy(self.res["tempo"])
        last = tm["chapters"][-1]
        for i in range(3):
            tm["chapters"].insert(-1, dict(last, key=f"X{i}", name=f"추가 {i}", enter=tm["chapters"][-2]["exit"], exit=tm["chapters"][-2]["exit"], plan=last["plan"]))
        pack = copy.deepcopy(self.res["pack"])
        me = next(iter(pack["actors"]))
        pack["actors"]["second"] = dict(pack["actors"][me], name="둘째")
        c = tm["criteria"][0]
        tm["criteria"].append(dict(c, key="K_second", name="둘째 캐릭터", actor="second", chapter="X0", order=99))
        spec = T.spec_of(tm, pack)
        recs = R.simulate(self.res["pack"], "base_120", "gear_first", 4801, 0, 2)
        sm = T.summarize(T.evaluate(recs, spec, pack), spec, pack)
        self.assertEqual(len(sm["chapters"]), 12)
        two = next(x for x in sm["criteria"] if x["key"] == "K_second")
        self.assertEqual(two["time"]["play"]["achieved"], 0)                     # 첫째의 성장이 둘째의 달성이 되지 않는다


class RuleEdits(unittest.TestCase):
    """실제 지급·비용·입장 조건을 바꾸면 영향받는 기록이 바뀐 곳부터 달라진다(그 앞은 같다)."""

    @classmethod
    def setUpClass(cls):
        cls.data = (W.WB_DIR / FIRST).read_bytes()
        cls.combat = W.combat_for(W.read_info(cls.data))
        cls.tables = WB.source_tables(cls.data, cls.combat)
        cls.eco = WB.compile_book(cls.data, cls.combat)["economy"]
        cls.conds = {c["key"]: c for c in E.list_conditions(cls.eco)}
        cls.base = cls.run_cond("F00")

    @classmethod
    def run_cond(cls, k):
        pack, _r, errs, _t = E.build(cls.tables, cls.combat, cls.conds[k], E.run_config(cls.eco))
        assert not errs, errs
        return pack, R.simulate(pack, "base_120", "gear_first", 4801, 0, 4)

    def first_change(self, a, b):
        for i, (x, y) in enumerate(zip(a["tx"], b["tx"])):
            if x != y:
                return i, x, y
        return None

    def test_payout_edit_starts_at_the_edited_reward(self):
        """F01: 이야기 전투 3의 뉴에라의 광석 5 → 10. 그 지급 줄 앞까지는 모든 거래가 같다."""
        pack, recs = self.run_cond("F01")
        for a, b in zip(self.base[1], recs):
            _i, x, y = self.first_change(a, b)
            self.assertEqual((x[0], x[1], x[2], x[3]), (y[0], y[1], y[2], y[3]))
            self.assertEqual((y[2], pack["currencies"][y[3]]["name"], x[4], y[4]), ("R/s3/3", "뉴에라의 광석", 5, 10))

    def test_cost_edit_starts_at_or_after_the_edited_cost(self):
        """F02: 105레벨 방어구 제작의 광석 10 → 5. 처음 갈라지기 전에는 방어구 제작 비용을 낸 적이 없다."""
        _pack, recs = self.run_cond("F02")
        for a, b in zip(self.base[1], recs):
            i, _x, _y = self.first_change(a, b)
            self.assertFalse(any(t[2].startswith("craft_a105_t") for t in b["tx"][:i] if t[1] == 1 and t[4] == 5))
            paid = [t for t in b["tx"] if t[1] == 1 and t[2].startswith("craft_a105_t") and self.base[0]["currencies"][t[3]]["name"] == "뉴에라의 광석"]
            self.assertEqual([t[4] for t in paid], [5])

    def test_each_condition_changes_one_number(self):
        run = E.run_config(self.eco)
        for k in ("F01", "F02"):
            _p, _r, _e, _t, rs = E.build(self.tables, self.combat, self.conds[k], run, detail=True)
            self.assertEqual(len(rs["changes"]), 1, k)
            self.assertNotEqual(rs["changes"][0]["before"], rs["changes"][0]["after"])

    def test_entry_rule_edit_delays_the_chapter_not_the_criteria(self):
        """입장 조건(무기 +3 → +5)을 바꾸면 그 전투부터 늦어진다. 평가 기준 행은 그대로다."""
        T1 = copy.deepcopy(self.tables)
        rows = [r for r in T1["conditions"] if r.get("owner") == "contents" and r["owner_key"] == "s2" and r.get("ref") == "weapon90_t@3"]
        self.assertEqual(len(rows), 1)
        rows[0]["ref"] = "weapon90_t@5"
        res = WB.compile_book(WB.write_source(T1, self.combat, None, title="입장 조건 시험"), self.combat)
        self.assertFalse(res["errors"])
        self.assertEqual([c["value"] for c in res["tempo"]["criteria"]], [c["value"] for c in compiled()["tempo"]["criteria"]])
        self.assertNotEqual(R.behaviour(res["pack"]), R.behaviour(self.base[0]))
        for a, b in zip(self.base[1], R.simulate(res["pack"], "base_120", "gear_first", 4801, 0, 4)):
            ta, tb = (next(x[0] for x in r["acts"] if x[2] == "s2" and x[3]) for r in (a, b))
            self.assertGreater(tb, ta)
            five = next(x[1] for x in b["glog"] if x[3] == "ok" and x[4] == "weapon90_t@5")
            self.assertGreaterEqual(tb, five)

    def test_player_goal_is_not_the_criterion(self):
        """평가 기준을 +5 → +9로 올려도 플레이어는 행동 목표 단계(성장대상)까지만 투자한다."""
        T1 = copy.deepcopy(self.tables)
        g = next(r for r in T1["goals"] if r["measure"] == "weapon90_t" and r["min"] == 5)
        g["min"] = 9
        res = WB.compile_book(WB.write_source(T1, self.combat, None, title="기준 시험"), self.combat)
        self.assertFalse(res["errors"])
        self.assertEqual(R.behaviour(res["pack"]), R.behaviour(compiled()["pack"]))
        stops = res["pack"]["policies"]["invest_stops"]
        self.assertTrue(stops)
        done = {x[4] for r in self.base[1] for x in r["glog"] if x[3] == "ok"}
        self.assertFalse(done & set(stops))


class ExcelShape(unittest.TestCase):
    """구간 12개 · 한 챕터에 여러 캐릭터 · 여러 목표를 엑셀 행만 고쳐서 받는다(캐릭터 12명인 기존 원본에 행을 채워 확인)."""

    def test_twelve_chapters_two_actors_from_excel_rows(self):
        data = (W.WB_DIR / "last_light_economy_41.xlsx").read_bytes()
        combat = W.combat_for(W.read_info(data))
        X = WB.source_tables(data, combat)
        ev = ["P00", "P01", "P02", "P03", "P04", "P05", "P06", "P07", "P08", "P09", "P11"]
        for i, r in enumerate(X["roadmap"][:11]):
            r.update(exit=ev[i], plan_end=50.0 * (i + 1), act_name=f"{1 + i // 3}막")
        X["roadmap"][11].update(enter="P11", exit="P10", plan_end=700.0)
        ch = X["roadmap"][4]["key"]
        for i, (who, inv) in enumerate((("guard_sword", "guard_sword.taunt.learn"), ("heavy", "heavy.slam.learn"))):
            X["goals"].append({"key": f"T48_{i}", "order": 100 + i, "stage": ch, "label": f"T48_{i}", "name": f"{who} 기술", "scope": "character", "actor": who, "axis": "skill",
                               "need": "required", "population": "all", "target_kind": "conditions", "min": 1, "deadline_unit": "play_minutes", "deadline": 400,
                               "measure": inv, "unit": "보유", "op": "ge"})
        bad = copy.deepcopy(X)
        bad["goals"][-1]["actor"] = None                          # 누구의 기준인지 모르면 합쳐 세지 않고 오류로 알린다
        err = WB.compile_book(WB.write_source(bad, combat, None, title="캐릭터 없음"), combat)["errors"]
        self.assertTrue([e for e in err if "적용 캐릭터" in e["message"] and e["cell"]], err[:3])
        out = WB.write_source(X, combat, None, title="12챕터 두 캐릭터")
        res = WB.compile_book(out, combat)
        self.assertFalse(res["errors"], res["errors"][:3])
        spec = T.spec_of(res["tempo"], res["pack"])
        self.assertEqual((len(spec["chapters"]), len(spec["criteria"])), (12, 2))
        recs = R.simulate(res["pack"], "expert_50", "gear_first", 1, 0, 6)
        self.assertFalse([r for r in recs if r.get("error")])
        sm = T.summarize(T.evaluate(recs, spec, res["pack"]), spec, res["pack"])
        self.assertEqual(sm["bad"], 0)
        self.assertEqual([c["name"] for c in sm["chapters"]], [r["name"] for r in X["roadmap"][:12]])
        for c, (who, inv) in zip(sm["criteria"], (("guard_sword", "guard_sword.taunt.learn"), ("heavy", "heavy.slam.learn"))):
            n = 0
            for r in recs:                                       # 원장의 결제 줄로 따로 센다(첫 회차가 끝나기 전, 그 캐릭터의 결제)
                end = next((x[1] for x in r["glog"] if x[3] == "done"), r["end"]["actual"])
                n += any(x[1] == 1 and x[2] == inv and x[0] <= end for x in r["tx"])
            self.assertEqual(c["time"]["play"]["achieved"], n, who)

    def test_broken_rows_name_the_cell(self):
        data = (W.WB_DIR / FIRST).read_bytes()
        combat = W.combat_for(W.read_info(data))
        for table, i, field, value, word in (("goals", 0, "measure", "없는대상", "측정 대상"), ("goals", 0, "stage", "없는챕터", "챕터"), ("goals", 0, "actor", "없는사람", "캐릭터"),
                                             ("roadmap", 1, "exit", None, "종료 이벤트"), ("roadmap", 1, "win_from", 9999, "허용 시간대"), ("goals", 0, "target_rate", 1.5, "달성률")):
            X = WB.source_tables(data, combat)
            X[table][i][field] = value
            res = WB.compile_book(WB.write_source(X, combat, None, title="오류 시험"), combat)
            hit = [e for e in res["errors"] if word in e["message"]]
            self.assertTrue(hit, (table, field, res["errors"][:3]))
            self.assertTrue(hit[0].get("cell"), (table, field))


class Engine48(unittest.TestCase):
    def test_level_starts_at_base(self):
        from growthsim import pack as P
        p = {"levels": {"currency": "xp", "thresholds": [300, 600, 900], "base": 90}}
        fn = P.level_of
        self.assertEqual([fn(p, x) for x in (0, 299, 300, 899, 900)], [90, 90, 91, 92, 93])
        del p["levels"]["base"]
        self.assertEqual([fn(p, x) for x in (0, 300)], [1, 2])

    def test_growth_event_progress_needs_explicit_flag(self):
        """성장 조건으로 진행 사건을 여는 것은 원본이 밝힌 경우만 받는다."""
        from growthsim.pack import PackError, validate_pack
        p = copy.deepcopy(compiled()["pack"])
        validate_pack(p)
        p["campaign"].pop("growth_progress")
        with self.assertRaises(PackError):
            validate_pack(p)

    def test_period_mission_rules_are_checked(self):
        """기간 미션 정의의 오류를 실행 전에 막는다: 기간 한도가 아닌 수령, 0회, 없는 콘텐츠, 빈 목록, 모르는 칸."""
        from growthsim.pack import PackError, validate_pack
        base = compiled()["pack"]
        key = next(k for k, c in base["claims"].items() if c.get("mission"))
        validate_pack(copy.deepcopy(base))
        for edit in (lambda c: c.update(limit="account_once"), lambda c: c["mission"].update(count=0), lambda c: c["mission"].update(count=True),
                     lambda c: c["mission"].update(contents=["없는 전투"]), lambda c: c["mission"].update(contents=[]),
                     lambda c: c["mission"].update(prev={"any": []}), lambda c: c["mission"].update(prev={"before": ["redmoon"]}),
                     lambda c: c.update(mission="2회")):
            p = copy.deepcopy(base)
            edit(p["claims"][key])
            with self.assertRaises(PackError):
                validate_pack(p)

    def test_bulk_run_keeps_first_reach_and_transitions(self):
        """47차 경로(econ)의 저장 표본에도 목표 최초 달성·상태 전이·활동이 남는다."""
        for k in ("goals", "glog", "acts", "ses", "end"):
            self.assertIn(k, E.KEEP)


class Generated48(unittest.TestCase):
    def test_workbook_matches_generator(self):
        from tools.heroes48 import build_first as BF
        out, raw, _b, _res = BF.workbook()
        self.assertEqual(out, BF.OUT.read_bytes())
        self.assertEqual(raw, BF.COMBAT.read_bytes())

    def test_report_belongs_to_this_source(self):
        """보고서는 지금 커밋된 원본·엔진·집계 판으로 만든 것이어야 한다(원본만 바꾸고 옛 결과를 두지 않는다)."""
        import hashlib
        from tools.heroes48 import report as RP
        text = RP.OUT.read_text(encoding="utf-8")
        self.assertEqual(RP.stamp(), hashlib.sha256((W.WB_DIR / FIRST).read_bytes()).hexdigest())
        self.assertIn(f"| {W.ENGINE} · {T.CALC} |", text)
        self.assertIn("조건 × 유형마다 1,000명", text)


class Recheck47(unittest.TestCase):
    """§11 검산: 47차 C01(기준), 보통 이용, 장비 우선, 30일, 시드 4701~4705 × 표본 0~199. 엔진이 센 최초 달성 접속 분."""

    def test_c01_thousand_samples(self):
        import multiprocessing as mp
        data = (W.WB_DIR / "heroes_kr_econ_47.xlsx").read_bytes()
        combat = W.combat_for(W.read_info(data))
        tables = WB.source_tables(data, combat)
        eco = WB.compile_book(data, combat)["economy"]
        pack, _r, errs, _t = E.build(tables, combat, E.list_conditions(eco)[0], E.run_config(eco))
        self.assertEqual(errs, [])
        jobs = [(s, i) for s in range(4701, 4706) for i in range(0, 200, 10)]
        ctx = mp.get_context("fork") if hasattr(__import__("os"), "fork") else mp.get_context()
        with ctx.Pool(W.default_workers(), initializer=_c01_init, initargs=(pack,)) as pool:
            rows = [r for part in pool.imap_unordered(_c01, jobs) for r in part]
        self.assertEqual(len(rows), 1000)
        acc = sorted(r[0] for r in rows if r[0] is not None)
        weapon = sorted(r[1] for r in rows if r[1] is not None)
        self.assertEqual([sum(1 for t in acc if t <= x) for x in (2040, 2043, 2163)], [762, 949, 1000])
        self.assertAlmostEqual(sum(acc) / len(acc), 1867.4, places=1)
        a = T.time_stats(acc, 1000)
        self.assertEqual((a["p50"], a["p90"], a["p95"]), (1923, 2043, 2163))
        w = T.time_stats(weapon, 1000)
        self.assertEqual((w["achieved"], w["p90"], w["p95"], w["full"]), (777, None, None, False))
        self.assertAlmostEqual(w["mean"], 1792.4, places=1)
        late = [r for r in rows if r[0] is not None and 2040 < r[0] <= 2043]
        self.assertEqual((len(late), sum(r[2] for r in late)), (187, 187))       # 2,043분 추가 달성자는 모두 그 시각에 뉴에라 옷감을 받았다


_C = {}


def _c01_init(pack):
    _C["p"] = pack


def _c01(a):
    seed, start = a
    out = []
    for i in range(start, start + 10):
        r = W.run_sample(_C["p"], "base_120", "gear_first", seed, i)
        first = {}
        for g in r["gtr"]:
            if g[4] is not None:
                first.setdefault(g[1], g[4])
        t = first.get("acc115_t@7")
        got = t is not None and any(x[0] == t and x[1] == 0 and x[2] == "newera_select_cloth" for x in r["tx"])
        out.append((t, first.get("weapon115_t@1"), got))
    return out


# ------------------------------------------------------------------ 웹 API(정상 · 편집 후 · 실패 후 · 재시작)
class TempoWeb(unittest.TestCase):
    N = 6

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name), workers=2)
        cls.t = cls.app.tempo
        o = cls.t.overview(SRC)
        cls.ov = o
        pack = cls.app.roadmap.compiled(SRC)[0]["pack"]
        inv = next(v for v in pack["investments"].values() if v.get("growth_target") and v.get("cost") and v["growth_stage"] == 1)
        it, q = next(iter(inv["cost"].items()))
        cls.qty = q
        cls.change = {"key": "Z01", "name": "한 값 변경", "vars": [{"var": "단계 비용", "target": inv["growth_target"], "stage": 1, "item": it, "value": str(q * 3)}]}
        cls.body = {"source": SRC, "keys": [o["conds"][0]["key"]], "conditions": [cls.change], "cohorts": ["base_120"], "samples": cls.N}
        cls.rid = cls.wait(cls.t, cls.t.run(cls.body)["run"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def wait(t, rid, want="done"):
        end = time.time() + 240
        while t.job(rid)["state"] in ("queued", "running"):
            if time.time() > end:
                raise AssertionError("시간 초과")
            time.sleep(0.05)
        s = t.job(rid)
        if s["state"] != want:
            raise AssertionError(s)
        return rid

    def test_overview_points_to_excel_when_unset(self):
        self.assertTrue(self.ov["ready"] and self.ov["separate"])
        o = self.t.overview("ex-heroes_kr")
        self.assertFalse(o["ready"])
        self.assertEqual([m["sheet"] for m in o["missing"]], ["로드맵", "성장목표"])
        with self.assertRaises(ReviewError):
            self.t.run({"source": "ex-heroes_kr", "keys": [], "samples": 5})

    def test_plan_shows_change_and_no_difference(self):
        p = self.t.plan(self.body)
        self.assertEqual((p["total"], p["stored"], p["main"]), (2 * self.N, 2 * self.N, False))
        ch = p["conds"][1]["changes"][0]
        self.assertEqual((ch["before"], ch["after"]), (self.qty, self.qty * 3))
        same = dict(self.change, vars=[dict(self.change["vars"][0], value=str(self.qty))])
        self.assertTrue(self.t.plan(dict(self.body, conditions=[same]))["conds"][1]["no_change"])

    def test_result_segment_ledger_agree(self):
        r = self.t.result(self.rid, "Z01", ref=self.ov["conds"][0]["key"])
        self.assertEqual((r["summary"]["n"], r["head"]["main"], r["pair"]["pairs"]), (self.N, False, self.N))
        ch = r["summary"]["chapters"][3]["key"]
        s = self.t.segment(self.rid, ch, "Z01", ref=self.ov["conds"][0]["key"])
        self.assertTrue(all(x["check"] for x in s["main"]["ledger"]["rows"]))
        idx = s["slow"][0]["idx"]
        led = self.t.ledger(self.rid, "Z01", idx=idx, ch=ch)
        self.assertTrue(led["identity_ok"] and led["rows"])
        lo, hi = led["enter"][1], led["exit"][1]
        self.assertTrue(all(lo <= x["t"] <= hi for x in led["rows"]))

    def test_levers_cover_every_direct_supplier(self):
        """「한 값만 바꿔 비교하기」 목록에 이 구간에서 실제로 재료를 준 곳이 빠지지 않는다. 레벨 보상·기간 미션을 고르면 그 값만 바뀐다."""
        convs = {c["name"] for c in self.app.roadmap.compiled(SRC)[0]["pack"]["conversions"].values()}
        claim = None
        for ch in [c["key"] for c in self.ov["chapters"]]:
            s = self.t.segment(self.rid, ch, self.ov["conds"][0]["key"])
            led = {r["item"]: {x["name"] for x in r["src"]} - convs for r in s["main"]["ledger"]["rows"]}
            for lv in s["levers"]:
                self.assertLessEqual(led.get(lv["item"], set()), {r["name"] for r in lv["rewards"]}, (ch, lv["name"]))
                claim = claim or next((r for r in lv["rewards"] if r["when"] == "claim" and r["item"] == lv["item"]), None)
        self.assertIsNotNone(claim)
        var = {"var": "지급 수량", "target": claim["target"], "stage": None, "item": claim["item"], "value": str(claim["qty"] + 1)}
        ch = self.t.plan(dict(self.body, conditions=[dict(self.change, vars=[var])]))["conds"][1]["changes"]
        self.assertEqual([(x["before"], x["after"]) for x in ch], [(claim["qty"], claim["qty"] + 1)])

    def test_same_request_key_runs_once(self):
        a = self.t.run(dict(self.body, request_key="same-1"))
        self.assertTrue(a["already"])
        with self.assertRaises(ReviewError) as c:
            self.t.run(dict(self.body, samples=self.N + 1, request_key="same-1"))
        self.assertEqual(c.exception.status, 409)

    def test_more_samples_reuse_and_agree(self):
        """표본을 늘리면 앞 번호는 저장분을 쓰고, 한 번에 돌린 것과 결과가 같다."""
        b = dict(self.body, conditions=[], samples=R.SHARD + 2)
        rid = self.wait(self.t, self.t.run(b)["run"])
        with tempfile.TemporaryDirectory() as d:
            t2 = App(Path(d), workers=1).tempo
            r2 = self.wait(t2, t2.run(b)["run"])
            self.assertEqual(rid, r2)
            self.assertEqual(json.dumps(self.t.result(rid)["summary"], sort_keys=True), json.dumps(t2.result(r2)["summary"], sort_keys=True))

    def test_criteria_edit_re_evaluates_without_running(self):
        c = next(x for x in self.ov["criteria"] if x["plan"] and x["kind"] == "target")
        before = self.app.roadmap.file(SRC)[0]
        d = self.t.criteria({"source": SRC, "sha": self.ov["source"]["sha"], "edits": [
            {"table": "criteria", "key": c["key"], "field": "plan", "value": 1}, {"table": "criteria", "key": c["key"], "field": "rate", "value": None}]})
        self.assertTrue(d["same_behaviour"])
        self.assertEqual(self.app.roadmap.file(SRC)[0], before)                   # 원본은 그대로
        self.assertNotEqual(d["source"]["id"], SRC)
        rid = self.wait(self.t, self.t.run({"source": d["source"]["id"], "like": self.rid})["run"])
        self.assertEqual(self.t.job(rid)["reused"], 2 * self.N)
        a, b = self.t.result(self.rid), self.t.result(rid)
        self.assertEqual([x["time"] for x in a["summary"]["chapters"]], [x["time"] for x in b["summary"]["chapters"]])
        y = next(x for x in b["summary"]["criteria"] if x["key"] == c["key"])
        self.assertEqual((y["plan"], y["rate"], y["by_plan"], y["judge"]["rate"]), (1, None, 0, None))

    def test_bad_edit_saves_nothing(self):
        n = len(self.app.roadmap.list_sources())
        k = self.ov["criteria"][0]["key"]
        base = {"source": SRC, "sha": self.ov["source"]["sha"]}
        for ed, st in (([{"table": "criteria", "key": k, "field": "plan", "value": "x"}], 400), ([{"table": "criteria", "key": k, "field": "measure", "value": "z"}], 400),
                       ([{"table": "criteria", "key": "없음", "field": "plan", "value": 3}], 400), ([{"table": "criteria", "key": k, "field": "rate", "value": 1.2}], 400)):
            with self.assertRaises(ReviewError) as c:
                self.t.criteria(dict(base, edits=ed))
            self.assertEqual(c.exception.status, st)
        with self.assertRaises(ReviewError) as c:
            self.t.criteria({"source": SRC, "sha": "0" * 64, "edits": [{"table": "criteria", "key": k, "field": "plan", "value": 3}]})
        self.assertEqual(c.exception.status, 409)
        self.assertEqual(len(self.app.roadmap.list_sources()), n)

    def test_cancel_then_resume_and_failed_run_is_visible(self):
        b = dict(self.body, conditions=[], seed=999, samples=R.SHARD * 6)
        j = self.t.run(b)
        self.t.cancel({"run": j["run"]})
        self.wait(self.t, j["run"], "cancelled")
        with self.assertRaises(ReviewError) as c:
            self.t.export(j["run"])
        self.assertEqual(c.exception.status, 409)
        keep = R.run_cells
        try:
            R.run_cells = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("시험용 실패"))
            bad = self.t.run(dict(self.body, conditions=[], seed=998, samples=2))
            self.wait(self.t, bad["run"], "error")
        finally:
            R.run_cells = keep
        self.assertIn("시험용 실패", self.t.job(bad["run"])["error"])
        self.wait(self.t, self.t.run(dict(self.body, conditions=[], seed=998, samples=2))["run"])            # 실패 뒤 같은 입력으로 다시 실행

    def test_restart_opens_the_same_result_and_excel(self):
        a = self.t.result(self.rid)
        app2 = App(Path(self.tmp.name), workers=1)
        b = app2.tempo.result(self.rid)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertIn(self.rid, [r["run"] for r in app2.tempo.history(SRC)["runs"]])
        x1, name = self.t.export(self.rid)
        x2, _n = app2.tempo.export(self.rid)
        self.assertEqual(x1, x2)
        self.assertTrue(name.endswith(".xlsx"))
        import openpyxl
        import io
        wb = openpyxl.load_workbook(io.BytesIO(x1), read_only=True)
        self.assertEqual(wb.sheetnames, ["실행정보", "조건이력", "챕터흐름", "목표별결과", "묶음", "성장수준", "원인", "필요비용", "챕터수지", "계획시각수지", "성장경험", "전후비교",
                                         "표본별시각", "가정", "실플레이질문"])
        rows = [r for r in wb["챕터흐름"].iter_rows(min_row=5, values_only=True) if r[0]]
        self.assertEqual(len(rows), 2 * len(a["summary"]["chapters"]))
        first = a["summary"]["chapters"][0]
        self.assertEqual((rows[0][4], rows[0][8], rows[0][13]), (first["name"], self.N, first["time"]["play"]["p50"]))

    def test_same_result_gives_the_same_file_whenever_it_is_downloaded(self):
        """받는 시각이 달라도(1시간 뒤) 같은 결과면 같은 파일이다. 받은 순간의 초가 파일에 들어가면 다른 결과로 보인다."""
        x1, _n = self.t.export(self.rid)

        class Later(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(hours=1)
        with mock.patch("growthsim.xlsx.datetime", Later):
            x2, _n = self.t.export(self.rid)
        self.assertEqual(hashlib.sha256(x1).hexdigest(), hashlib.sha256(x2).hexdigest())

    def test_busy_until_done(self):
        """본 실행 중에는 전역 실행 상태에 보인다(같은 원본을 두고 다른 화면이 「쉬는 중」으로 보지 않게)."""
        j = self.t.run(dict(self.body, conditions=[], seed=777, samples=R.SHARD * 4))
        kinds = [x["kind"] for x in self.app.active_jobs()]
        self.t.cancel({"run": j["run"]})
        self.assertIn("tempo", kinds)
        while self.t.job(j["run"])["state"] in ("queued", "running"):
            time.sleep(0.05)


if __name__ == "__main__":
    unittest.main()
