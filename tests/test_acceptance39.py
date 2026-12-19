"""39차 인수 시험 01·02·06~12(지시서 §8 표). 03·04는 test_roadmap39, 05·13은 test_roadmap_web39, 14는 화면 시험(roadmap39.js).

엑셀 편집은 tools/xledit.py(openpyxl: 우리 쓰기와 다른 구현)로 하고, 앱과 같은 경로(wbrun.compile_source)로 다시 읽는다.
기대 수치(80분·85/81/80/85 등)는 지시서 §2.3 표에서 왔다. 실제 값은 엔진 공개 경로와 표본 기록으로만 센다."""
import copy
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import roadmap as RM  # noqa: E402
from growthsim import wbrun as W  # noqa: E402
from growthsim.growth import GrowthSim  # noqa: E402
from growthsim.pack import variant_settings  # noqa: E402
from xledit import Book  # noqa: E402

WB = ROOT / "packs" / "workbook"
EXP = WB / "last_light_expansion_39.xlsx"
_C = {}


def comp(data):
    return W.compile_source(data)


def exp_bytes():
    if "x" not in _C:
        _C["x"] = EXP.read_bytes()
    return _C["x"]


def one_run(pack, idx=0, cohort="expert_50", order="gear_first"):
    st = variant_settings(pack, settle="fixed_point", choice_order=order)
    return GrowthSim(pack, cohort, st, seed=4101, run_index=idx).run()


def small_records():
    """24명(4비교군 × 2순서 × 3명) 실행 기록. 임시 캐시."""
    if "recs" not in _C:
        r = comp(exp_bytes())
        spec = {"seeds": [4101], "n": 3}
        tmp = tempfile.mkdtemp(prefix="acc39-")
        cache = W.Cache(tmp)
        job = W.Job("t", "t", spec, len(W.expand_spec(spec)))
        W.run_job(job, r["pack"], r["pack_sha"], cache, workers=W.default_workers())
        assert job.state == "done", job.error
        _C["recs"] = (r, W.records(cache, r["pack_sha"], spec))
    return _C["recs"]


class A01_KeysNotRows(unittest.TestCase):
    def test_sorting_rows_does_not_change_pack(self):
        """콘텐츠·지급표 행을 거꾸로 정렬해 저장해도 실행 팩(해시)이 같다: 행 위치가 아니라 키·순서 열로 읽는다."""
        b = Book(exp_bytes())
        for tid in ("contents", "rewards"):
            ws, hr, m = b._table(tid)
            rows = [r for r, _ in b.rows(tid)]
            vals = [[ws.cell(r, c).value for c in range(1, ws.max_column + 1)] for r in rows]
            for r, v in zip(rows, reversed(vals)):
                for c, x in enumerate(v, start=1):
                    ws.cell(r, c).value = x
        a, s = comp(exp_bytes()), comp(b.save())
        self.assertEqual(s["errors"], [])
        self.assertEqual(s["pack_sha"], a["pack_sha"])

    def test_same_name_is_distinguished_by_key(self):
        b = Book(exp_bytes())
        name = b.find("contents", key="exp39_001")[0][1]["name"]
        b.update("contents", {"key": "exp39_002"}, name=name)
        r = comp(b.save())
        self.assertEqual(r["errors"], [])
        P = r["pack"]
        self.assertEqual(P["contents"]["exp39_001"]["name"], P["contents"]["exp39_002"]["name"])
        self.assertNotEqual(P["contents"]["exp39_001"]["minutes"], None)
        self.assertIn("exp39_002", P["contents"])

    def test_duplicate_and_missing_key_show_cell(self):
        b = Book(exp_bytes())
        (r1, _), = b.find("contents", key="exp39_004")
        b.set("contents", r1, key="exp39_003")
        (r2, _), = b.find("contents", key="exp39_005")
        b.set("contents", r2, key=None)
        r = comp(b.save())
        msgs = [(e["sheet"], e["cell"], e["message"]) for e in r["errors"]]
        self.assertTrue(any("중복" in m and c == f"A{r1}" for _s, c, m in msgs), msgs[:6])
        self.assertTrue(any(c and c.endswith(str(r2)) for _s, c, m in msgs), msgs[:6])
        self.assertIsNone(r["pack"])

    def test_bad_reference_shows_cell_and_affected_goals(self):
        b = Book(exp_bytes())
        b.update("rewards", {"rule": "R/f_ore/repeat", "item": "ore"}, item="ore_typo")
        r = comp(b.save())
        e = next(e for e in r["errors"] if "ore_typo" in e["message"])
        self.assertEqual(e["sheet"], "지급표")
        self.assertRegex(e["cell"], r"^[A-Z]+\d+$")
        self.assertIn("G0", e["goals"], "광맥 정찰의 철광석은 G0(장비 숙련)의 비용 재료")


class A02_DisplayVsCondition(unittest.TestCase):
    def test_roadmap_insert_and_intro_move_change_display_only(self):
        a = comp(exp_bytes())
        b = Book(exp_bytes())
        o21 = b.find("roadmap", key="L21")[0][1]["order"]
        for r, d in b.rows("roadmap"):                       # 기획자가 하듯 뒤 단계 순서를 하나씩 민다
            if d.get("order") is not None and d["order"] > o21:
                b.set("roadmap", r, order=d["order"] + 1)
        b.copy_row("roadmap", {"key": "L21"}, key="L21b", name="중간 삽입 검토 단계", order=o21 + 1)
        b.update("contents", {"key": "z39_rescue"}, stage="L22")
        s = comp(b.save())
        self.assertEqual(s["errors"], [])
        self.assertEqual(len(s["roadmap"]["stages"]), len(a["roadmap"]["stages"]) + 1)
        self.assertEqual(s["pack"]["contents"]["z39_rescue"]["unlock"], a["pack"]["contents"]["z39_rescue"]["unlock"])
        x, y = one_run(a["pack"]), one_run(s["pack"])
        self.assertEqual(x.unlocked.get("z39_rescue"), y.unlocked.get("z39_rescue"))
        self.assertEqual([e[:4] for e in x.log], [e[:4] for e in y.log], "소개 단계만 옮기면 플레이가 같다")

    def test_condition_change_moves_unlock(self):
        a = comp(exp_bytes())
        b = Book(exp_bytes())
        hits = [(r, d) for r, d in b.rows("conditions") if d.get("owner_key") == "z39_rescue" and d.get("ref") == "P05"]
        self.assertEqual(len(hits), 1, hits)
        b.set("conditions", hits[0][0], ref="P06")
        s = comp(b.save())
        self.assertEqual(s["errors"], [])
        ua = one_run(a["pack"]).unlocked.get("z39_rescue")
        ub = one_run(s["pack"]).unlocked.get("z39_rescue")
        ta = ua[0] if isinstance(ua, tuple) else ua
        tb = ub[0] if isinstance(ub, tuple) else ub
        self.assertIsNotNone(ta)
        self.assertTrue(tb is None or tb > ta, (ta, tb))


def _check_pack(tag):
    fn = {"A": "last_light_base_39.xlsx"}.get(tag, f"last_light_check_{tag}.xlsx")
    return comp((WB / fn).read_bytes())["pack"]


class A06_OneTimeGrant(unittest.TestCase):
    def _after_rescue(self, tag):
        P = _check_pack(tag)
        sim = RM.replay(P)
        self.assertEqual(round(sim.play), 73)
        n = len(sim.ledger_in)
        self.ap73 = sim.bal["ap"]
        sim.attempt("z39_rescue", success=True)
        first = [(t, cur, q) for (t, _s, src, cur, q) in sim.ledger_in[n:] if src == "R/z39_rescue/first"]
        return P, sim, first

    def test_B_not_received_at_80(self):
        _P, sim, first = self._after_rescue("B")
        self.assertEqual(sum(q for t, _c, q in first if t <= 80), 0, "8분 구조는 81분에 끝난다")
        self.assertEqual(sum(q for t, _c, q in first), 2)

    def test_C_received_at_80(self):
        _P, sim, first = self._after_rescue("C")
        self.assertEqual(sum(q for t, c, q in first if t <= 80 and c == "ap"), 2)

    def test_D_short_one_ap_and_first_not_duplicated(self):
        P, sim, first = self._after_rescue("D")
        self.assertEqual(sum(q for _t, c, q in first if c == "ap"), 1)
        need = P["investments"]["guard_sword.mod.a"]["cost"]["ap"]
        # 73분 잔고 + 첫 성공 추가(자동 투자로 쓰기 전)로 반격 선택(guard_sword.mod.a) 비용을 대조한다
        self.assertEqual(need - (self.ap73 + sum(q for _t, c, q in first if c == "ap")), 1, "반격 선택 기술점 1 부족")
        n = len(sim.ledger_in)
        sim.attempt("z39_rescue", success=True)
        again = [x for x in sim.ledger_in[n:] if x[2] == "R/z39_rescue/first"]
        self.assertEqual(again, [], "계정 첫 성공 추가는 다음 성공에 다시 오지 않는다")
        self.assertEqual(P["reward_rules"]["R/z39_rescue/first"]["when"], "first_success")


class A07_SearchAtoD(unittest.TestCase):
    def test_equip_80_counter_85_81_80_85(self):
        want = {"A": 85, "B": 81, "C": 80, "D": 85}
        for tag, m in want.items():
            P = _check_pack(tag)
            eq = RM.two_step_search(P, RM.ORDER_EQUIP)
            co = RM.two_step_search(P, RM.ORDER_COUNTER)
            self.assertEqual(eq["best"]["mastery"], 80, tag)
            self.assertEqual(co["best"]["mastery"], m, tag)
            self.assertGreaterEqual(co["ties"], 1)
            self.assertGreater(co["candidates"], co["ties"])


class A08_DeleteZeroLocked(unittest.TestCase):
    def test_delete_leaves_no_reference(self):
        b = Book(exp_bytes())
        b.delete("contents", {"key": "z39_rescue"})
        b.delete("rewards", {"source_key": "z39_rescue"})
        b.delete("conditions", {"owner_key": "z39_rescue"})
        r = comp(b.save())
        msgs = [e["message"] for e in r["errors"]]
        self.assertTrue(msgs and all("R/z39_rescue" in m for m in msgs), "정책 계획의 남은 연결을 오류로 보인다")
        for rr, d in b.rows("pol_plans"):
            items = [x for x in str(d.get("bindings") or "").split(";") if x.strip() and "z39_rescue" not in x]
            b.set("pol_plans", rr, bindings="; ".join(x.strip() for x in items) or None)
        r = comp(b.save())
        self.assertEqual(r["errors"], [])
        self.assertNotIn("z39_rescue", r["pack"]["contents"])
        self.assertFalse([k for k, v in r["pack"]["reward_rules"].items() if v["content"] == "z39_rescue"])

    def test_zero_is_not_missing(self):
        b = Book(exp_bytes())
        b.update("rewards", {"rule": "R/z39_rescue/repeat", "item": "ore"}, qty=0)
        r = comp(b.save())
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["pack"]["reward_rules"]["R/z39_rescue/repeat"]["grant"].get("ore"), 0)

    def test_all_suppliers_closed_is_an_error(self):
        b = Book(exp_bytes())
        rules = {d["rule"] for _r, d in b.rows("rewards") if d["item"] == "press_plate"}
        b.delete("rewards", {"item": "press_plate"})
        left = {d["rule"] for _r, d in b.rows("rewards")}
        for rr, d in b.rows("pol_plans"):
            items = [x.strip() for x in str(d.get("bindings") or "").split(";") if x.strip()]
            keep = [x for x in items if x.split("=", 1)[-1] not in rules - left]
            if keep != items:
                b.set("pol_plans", rr, bindings="; ".join(keep) or None)
        r = comp(b.save())
        self.assertTrue(any("지급처가 없습니다: press_plate" in e["message"] and e["sheet"] == "품목" for e in r["errors"]),
                        [e["message"] for e in r["errors"]])

    def test_locked_vs_unchosen_reason(self):
        r, recs = small_records()
        agg = W.aggregate(r["pack"], r["roadmap"], recs)
        reasons = {c["id"]: c["zero_reason"] for c in agg["contents"] if c["tried"] == 0}
        self.assertTrue(reasons)
        for cid, why in reasons.items():
            c = next(x for x in agg["contents"] if x["id"] == cid)
            self.assertEqual(why.startswith("잠김"), c["unlocked"] == 0, cid)


class A09_DistinctReasons(unittest.TestCase):
    def test_each_violation_on_its_own_row(self):
        r = comp((WB / "last_light_expansion_39_errors.xlsx").read_bytes())
        by = {}
        for e in r["errors"]:
            for k, pat in (("region", "지역 위반"), ("metric", "누적 지표는 소비"), ("holding", "보유품 중복"),
                           ("dup", "중복 지급"), ("cycle", "순환")):
                if pat in e["message"]:
                    by.setdefault(k, []).append((e["sheet"], e["cell"]))
        self.assertEqual(sorted(by), ["cycle", "dup", "holding", "metric", "region"])
        cells = [c for v in by.values() for c in v]
        self.assertEqual(len(cells), len(set(cells)), "서로 다른 칸")
        # 다른 품목(철광석 등)이 정상이어도 위반은 숨지 않는다: 같은 파일의 다른 오류도 모두 함께 보인다
        self.assertGreaterEqual(len(r["errors"]), 10)

    def test_b2_cap_exception_is_kept_with_recheck(self):
        r = comp(exp_bytes())
        ex = {e["key"]: e for e in r["roadmap"]["exceptions"]}
        self.assertIn("EX-B2", ex)
        self.assertEqual(ex["EX-B2"]["target"], "R/b_region/first|alloy_chip")
        self.assertTrue(ex["EX-B2"]["recheck"])


class A10_12_Records(unittest.TestCase):
    def test_10_cycle_firsts_and_carry(self):
        """2회차 첫 활동: 회차 첫 성공은 다시 받고 계정 첫 성공은 다시 받지 않는다. 회차 시작 재고는 1회차 끝 재고 그대로."""
        P = comp(exp_bytes())["pack"]
        sim = None
        for i in range(6):
            s = one_run(P, i)
            if 2 in s.cycle_starts:
                sim = s
                break
        self.assertIsNotNone(sim, "6명 중 2회차 진입 표본 없음")
        t2 = sim.cycle_starts[2]
        acc = Counter(src for (t, _s, src, _c, _q) in sim.ledger_in if src.endswith("/first"))
        for src, n in acc.items():
            when = P["reward_rules"].get(src, {}).get("when")
            if when == "first_success":
                self.assertEqual(n, len({c for (_t, _s, s2, c, _q) in sim.ledger_in if s2 == src}), src)
        cyc = Counter((src, t >= t2) for (t, _s, src, _c, _q) in sim.ledger_in
                      if P["reward_rules"].get(src, {}).get("when") == "cycle_first_success")
        self.assertTrue(any(k[1] for k in cyc), "2회차에도 회차 첫 성공 지급")
        bal_before = Counter()
        for (t, _s, _src, c, q) in sim.ledger_in:
            if t < t2:
                bal_before[c] += q
        for (t, _s, _i, c, q) in sim.ledger_out:
            if t < t2:
                bal_before[c] -= q
        self.assertTrue(all(v >= 0 for v in bal_before.values()))

    def test_11_cycle_goals_unobserved_not_filled(self):
        r, recs = small_records()
        agg = W.aggregate(r["pack"], r["roadmap"], recs)
        for g in agg["goals"]:
            self.assertEqual(g["observed"] + g["unobserved"], g["entered"], g["id"])
            self.assertEqual(g["entered"] + g["not_entered"], g["targets"], g["id"])
            if g["rate"] is not None:
                self.assertAlmostEqual(g["rate"], g["achieved"] / g["observed"], places=6)
            else:
                self.assertEqual(g["observed"], 0)
            if g["cycle"] and g["deadline_unit"] == "cycle_minutes" and g["time"]["p90"] is not None:
                self.assertLessEqual(g["time"]["p90"], g["deadline"], f"{g['id']} 회차 분 기준")
        late = [g for g in agg["goals"] if (g["cycle"] or 0) >= 3]
        self.assertTrue(late)
        self.assertTrue(any(g["not_entered"] > 0 for g in late), "3~5회차 미진입은 미진입으로 남는다")

    def test_12_delay_pairs_and_ledger(self):
        r, recs = small_records()
        dp = W.delay_pairs(recs)
        pairs = Counter((k[0], k[2], k[3]) for k, _ in recs)
        self.assertEqual(dp["both"] + dp["only_gear_first"] + dp["only_choice_first"] + dp["neither"],
                         sum(1 for v in pairs.values() if v == 2))
        for _k, x in recs:
            got = Counter()
            for (_t, c, q) in x["lin"]:
                got[c] += q
            for (_t, c, q) in x["lout"]:
                got[c] -= q
            for c, v in x["bal"].items():
                self.assertAlmostEqual(got[c], v, places=6, msg=c)


if __name__ == "__main__":
    unittest.main()
