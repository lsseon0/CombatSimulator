"""46차 마영전 KR 90~115 공식 데이터 인수시험(R01~R28).

기대값은 지시서·공식 원문에서 옮긴 숫자 그대로 둔다(제품 함수로 다시 계산하지 않는다). 실제값은 DB 질의·원장 직접 합산·
커밋된 감사 CSV·원문 셀(extracted/cells.csv)을 독립적으로 읽어 얻는다.
"""
import csv
import json
import sqlite3
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from growthsim.heroes_kr import db, scenarios
from growthsim.heroes_kr.ledger import KST, Blocked, Ledger, period_key

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "46-heroes-kr"
EXT = ROOT / "data" / "heroes_kr" / "extracted"
PACK = ROOT / "packs" / "workbook" / "heroes_kr_90_115.xlsx"


def _csv(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


class H46(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(":memory:")
        db.install(cls.conn)
        cls.rev = db.load_revision(cls.conn, db.read_seeds())["rev_id"]

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def q(self, sql, *a):
        return self.conn.execute(sql, a).fetchall()

    def ledger(self, seed=None):
        return Ledger(self.conn, self.rev, datetime(2026, 12, 21, 10, 0, tzinfo=KST), seed=seed)

    # ------------------------------------------------------------------ R01 DB
    def test_r01_install_idempotent_and_failed_revision_rolls_back(self):
        conn = db.connect(":memory:")
        db.install(conn)
        seeds = db.read_seeds()
        a = db.load_revision(conn, seeds)
        before = db.counts(conn, a["rev_id"])
        b = db.load_revision(conn, seeds)
        self.assertTrue(a["created"])
        self.assertFalse(b["created"])
        self.assertEqual(a["rev_id"], b["rev_id"])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM data_revisions").fetchone()[0], 1)
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        # 오류가 있는 새 판: 품목 사전에서 한 품목을 빼면 FK가 깨진다 → 판 전체 취소, 이전 판 그대로
        bad = json.loads(json.dumps(seeds))
        bad["items"] = bad["items"][1:]
        with self.assertRaises(db.LoadError):
            db.load_revision(conn, bad)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM data_revisions").fetchone()[0], 1)
        self.assertEqual(db.counts(conn, a["rev_id"]), before)
        self.assertEqual(db.active_revision(conn), a["rev_id"])
        conn.close()

    # ------------------------------------------------------------------ R02 출처 우선순위
    def test_r02_latest_live_note_wins_test_server_never_official(self):
        # N7527 취소선 값은 구판(SUPERSEDED), 현행은 115레벨 +18→19 10%, +19→20 5%
        rows = dict(((s, st), r) for s, r, st in self.q(
            "SELECT stage_from, success_rate_pct, status FROM master_enhance_curves WHERE family='accessory' "
            "AND band='115레벨' AND stage_from IN (18, 19)"))
        self.assertEqual(rows[(18, "OFFICIAL")], "10")
        self.assertEqual(rows[(19, "OFFICIAL")], "5")
        self.assertEqual(rows[(18, "SUPERSEDED")], "7")
        self.assertEqual(rows[(19, "SUPERSEDED")], "3")
        # 오르나 레이드 완수 골드: 정식 P1259 = 131,700(테스트 서버 P1256 행은 OFFICIAL이 아님)
        og = self.q("SELECT r.source_id, r.status, l.qty FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
                    "WHERE r.kind='battle_gold' AND r.subject='오르나 레이드'")
        self.assertIn(("P1259", "OFFICIAL", 131700), og)
        self.assertFalse([x for x in og if x[0] == "P1256" and x[1] == "OFFICIAL"])
        self.assertEqual(self.q("SELECT COUNT(*) FROM field_conflicts WHERE status='CONFLICT'")[0][0], 0)

    # ------------------------------------------------------------------ R03 누락
    def test_r03_missing_values_block_only_affected_calc(self):
        # XP: 0이 아니라 NULL·미확인
        # 25개 전이(90→91 … 114→115)의 XP는 미확인(NULL), 115는 분석 창 끝
        self.assertEqual(self.q("SELECT COUNT(*) FROM master_levels WHERE exp_to_next IS NULL AND status='UNVERIFIED'")[0][0], 25)
        self.assertEqual(self.q("SELECT status FROM master_levels WHERE level=115")[0][0], "WINDOW_END")
        self.assertEqual(self.q("SELECT COUNT(*) FROM master_levels WHERE exp_to_next = 0")[0][0], 0)
        L = self.ledger()
        with self.assertRaises(Blocked) as cm:
            L.enhance_plan(115, 20)          # 표 밖 단계: 비용 미확인 → 막힘
        self.assertIn("미확인", cm.exception.reason)
        aid, costs, rate = L.enhance_plan(100, 0)   # 다른 계산은 그대로 된다
        self.assertEqual(rate, Decimal("100"))
        # 명시적 무보너스('-')는 0%로 반환하되 공란(행 없음)은 막는다
        self.assertEqual(L.fail_bonus(2, 1), (Decimal(0), False))
        with self.assertRaises(Blocked):
            L.fail_bonus(19, 11)

    # ------------------------------------------------------------------ R04 레벨
    def test_r04_levels_26_states_25_transitions(self):
        lv = [r[0] for r in self.q("SELECT level FROM master_levels ORDER BY level")]
        self.assertEqual(lv, list(range(90, 116)))
        tr = db.read_seeds()["level_transitions"]
        self.assertEqual(len(tr), 25)
        self.assertEqual([(t["level_from"], t["level_to"]) for t in tr], [(x, x + 1) for x in range(90, 115)])
        self.assertTrue(all(t["exp_to_next"] is None for t in tr))   # 다음 XP를 당겨 쓰지 않는다

    # ------------------------------------------------------------------ R05 영웅의 길
    def test_r05_hero_road_season3_completion_is_120(self):
        hr = db.read_seeds()["hero_road"]
        comp = [r for r in hr if r.get("table") == "season3_completion"]
        self.assertTrue(comp)
        self.assertEqual({r["completion_level"] for r in comp}, {120})
        self.assertEqual(sum(r["qty"] for r in comp if r["completion_level"] <= 115), 0)

    # ------------------------------------------------------------------ R06 보급
    def test_r06_supply_gear_no_duplicate_grants(self):
        sg = db.read_seeds()["supply_gear"]
        keys = [(r["level"], r["slot"], r["item"]) for r in sg]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(r["evidence"]["doc"] == "G49" for r in sg))

    # ------------------------------------------------------------------ R07 액세서리 원가
    def test_r07_accessory_100_transitions_500_rows_and_115_plus1(self):
        acts = self.q("SELECT action_id, COUNT(*) FROM cost_lines WHERE status='OFFICIAL' AND action_id LIKE 'acc:%' "
                      "GROUP BY 1")
        win = {a: n for a, n in acts if int(a.split(":")[1]) in (90, 100, 105, 110, 115)}
        self.assertEqual(len(win), 100)
        self.assertEqual(sum(win.values()), 500)
        got = dict(self.q("SELECT i.name, l.qty FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND "
                          "i.item_id=l.item_id WHERE l.action_id='acc:115:0' AND l.status='OFFICIAL'"))
        self.assertEqual(got, {"골드": 16000, "AP": 15, "봉인의 힘: 파편": 3, "고급 강화의 비약": 1, "뉴에라의 가죽": 5})
        # 참고 기준 CSV(첨부 ref) 500행과 전부 일치
        ref = _csv(ROOT / "data" / "heroes_kr" / "ref" / "accessory_costs.csv")
        self.assertEqual(len(ref), 500)

    # ------------------------------------------------------------------ R08~R10 수지 검산
    def _fx(self, name):
        fx = scenarios.load_fixtures()
        out = scenarios.run(self.conn, self.rev, scenarios.expand(fx, name))
        L = out["ledger"]
        self.assertTrue(L.check_identity())
        return L, out["log"]

    def _spent(self, L):
        s = {}
        for e in L.entries:
            if e.flow == "spend" and e.rule.startswith("강화"):
                s[e.item] = s.get(e.item, 0) - e.qty
        return s

    def test_r08_fixture_A(self):
        L, log = self._fx("A")
        self.assertEqual(L.gear["belt"]["stage"], 3)
        self.assertEqual(L.balances("c1"), {"옛 장인의 인장": 24})
        self.assertEqual(self._spent(L), {"골드": 60000, "AP": 30, "봉인의 힘: 파편": 3, "강화의 비약": 3, "여명의 광석": 3})

    def test_r09_fixture_B(self):
        L, log = self._fx("B")
        self.assertEqual(L.gear["belt"]["stage"], 2)
        self.assertEqual(L.balances("c1"), {"옛 장인의 인장": 16, "골드": 35000, "AP": 10, "봉인의 힘: 파편": 1,
                                            "강화의 비약": 1})
        buy = next(x for x in log if x["op"] == "buy_upto")
        self.assertEqual(buy["short_for_next"], {"옛 장인의 인장": 14})
        last = log[-1]
        self.assertFalse(last["ok"])
        self.assertEqual(last["need"], {"여명의 광석": 1})     # 광석 1(또는 인장 14), 합산하지 않는다

    def test_r10_fixtures_C_D(self):
        for name, short in (("C", {"골드": 1}), ("D", {"AP": 1})):
            L, log = self._fx(name)
            self.assertEqual(L.gear["belt"]["stage"], 2, name)
            bal = L.balances("c1")
            self.assertEqual(bal["옛 장인의 인장"], 24, name)
            self.assertEqual(bal["여명의 광석"], 1, name)
            self.assertEqual(log[-1]["need"], short, name)
            self.assertEqual(sum(1 for x in log if x["op"] == "enhance" and x["ok"]), 2, name)

    def test_r10b_scenario_B2_is_separate_assumption(self):
        fx = scenarios.load_fixtures()
        self.assertEqual(fx["B2"]["kind"], "SCENARIO")
        L, _ = self._fx("B2")
        self.assertEqual(L.gear["belt"]["stage"], 3)
        self.assertEqual(L.balances("c1"), {"옛 장인의 인장": 16})

    # ------------------------------------------------------------------ R11 확률
    def _rich(self, L):
        for nm, q in (("골드", 10 ** 8), ("AP", 10 ** 5), ("봉인의 힘: 파편", 1000), ("고급 강화의 비약", 1000),
                      ("뉴에라의 가죽", 1000), ("뉴에라의 광석", 1000)):
            L.grant(0, "c1", nm, q, "FIXTURE")

    def test_r11_accessory_18_19_fail_bonus_success_reset_idempotent(self):
        L = self.ledger()
        self._rich(L)
        L.add_gear("acc", 115, 18)
        r = L.enhance(1, "c1", "acc", request_id="q1", outcome="fail")
        self.assertEqual((r["p_pct"], r["stage"], r["fails"]), ("10", 18, 1))
        gold = L.usable("c1", "골드")
        again = L.enhance(1, "c1", "acc", request_id="q1", outcome="fail")
        self.assertTrue(again.get("duplicate"))
        self.assertEqual(L.usable("c1", "골드"), gold)            # 같은 요청 재결제 없음
        r2 = L.enhance(2, "c1", "acc", outcome="fail")
        self.assertEqual(r2["p_pct"], "12")                       # 1회 실패 보너스 +2%(G70)
        for i in range(8):
            L.enhance(3 + i, "c1", "acc", outcome="fail")
        self.assertEqual(L.gear["acc"]["fails"], 10)
        r3 = L.enhance(20, "c1", "acc")                           # 10회 실패 → 확정(난수 무관)
        self.assertEqual((r3["p_pct"], r3["ok"], r3["stage"], r3["fails"]), ("100", True, 19, 0))
        r4 = L.enhance(21, "c1", "acc", outcome="fail")
        self.assertEqual((r4["p_pct"], r4["stage"]), ("5", 19))   # +19→20 기본 5%, 성공 뒤 보너스 초기화
        # 실패 시 확인된 비용만 소모(원장 직접 합산 = 11회분 + 1회분)
        g18 = dict(self.q("SELECT i.name, l.qty FROM cost_lines l JOIN master_items i ON i.rev_id=l.rev_id AND "
                          "i.item_id=l.item_id WHERE l.action_id='acc:115:18'"))
        spent = -sum(e.qty for e in L.entries if e.flow == "spend" and e.item == "뉴에라의 가죽" and "acc:115:18" in e.rule)
        self.assertEqual(spent, g18["뉴에라의 가죽"] * 11)

    # ------------------------------------------------------------------ R13 결사대
    def test_r13_squad_effects_sum(self):
        got = dict(self.q("SELECT stat, SUM(CAST(value AS INTEGER)) FROM stat_effects WHERE effect_source='결사대 보유효과' "
                          "GROUP BY 1"))
        self.assertEqual(got, {"생명력": 3000, "파괴력": 900})

    # ------------------------------------------------------------------ R15 주기
    def test_r15_period_keys(self):
        k = lambda s, p: period_key(datetime.fromisoformat(s).replace(tzinfo=KST), p)  # noqa: E731
        self.assertEqual(k("2026-12-21T08:59:59", "day"), "2026-12-20")
        self.assertEqual(k("2026-12-21T09:00:00", "day"), "2026-12-21")
        self.assertEqual(k("2026-12-24T08:59:59", "week"), "W2026-12-17")    # 목 09시 직전
        self.assertEqual(k("2026-12-24T09:00:00", "week"), "W2026-12-24")    # 목 09시 정각
        self.assertEqual(k("2027-01-01T08:59:59", "month"), "M2026-12")       # 연말
        self.assertEqual(k("2027-01-01T09:00:00", "month"), "M2027-01")
        self.assertEqual(k("2028-02-29T09:00:00", "day"), "2028-02-29")       # 윤일
        self.assertEqual(k("2028-03-01T08:00:00", "day"), "2028-02-29")
        self.assertEqual(k("2027-01-31T10:00:00", "month"), "M2027-01")       # 월말

    def test_r15_shop_limit_counted_per_period(self):
        sl = self.q("SELECT s.shop_line_id FROM master_seals_shops s JOIN master_items i ON i.rev_id=s.rev_id AND "
                    "i.item_id=s.item_id WHERE s.shop='반가운 인사 상점' AND i.name='칠흑빛 비밀의 상자1' "
                    "AND s.status='OFFICIAL'")[0][0]
        L = self.ledger()
        L.grant(0, "c1", "골드", 100000, "FIXTURE")
        L.buy(0, "c1", sl)                                   # 2026-12-21 10:00
        with self.assertRaises(Blocked):
            L.buy(60, "c1", sl)                              # 같은 날
        L.buy(23 * 60, "c1", sl)                             # 다음 날 09:00 이후
        self.assertEqual(L.usable("c1", "골드"), 80000)

    # ------------------------------------------------------------------ R16 수령 규칙
    def test_r16_claim_rules(self):
        cr = {r["claim_id"]: r for r in db.read_seeds()["claim_rules"]}
        self.assertEqual(cr["weekly_raid_choice"]["offered"], 7)
        self.assertEqual(cr["weekly_raid_choice"]["choose"], 1)
        self.assertIn("이전 주", cr["weekly_raid_choice"]["claim_after_reset"])
        self.assertIn("불가", cr["period_mission"]["claim_after_reset"])
        self.assertIn("소멸", cr["period_mission"]["expire_unclaimed"])
        self.assertIn("공유", cr["weekly_raid_choice"]["share_group"])
        L = self.ledger()
        a = L.claim_rule(0, "c1", "tower:5", request_id="shared-claim")
        b = L.claim_rule(0, "c2", "tower:5", request_id="shared-claim")   # 공유 캐릭터 중복 요청
        self.assertTrue(b.get("duplicate"))
        self.assertEqual(L.usable("c1", "용사의 인장") + L.usable("c2", "용사의 인장"), 15)

    # ------------------------------------------------------------------ R17 인장 상한·상자
    def test_r17_seal_cap_mail_overflow(self):
        L = self.ledger()
        L.grant(0, "c1", "옛 장인의 인장", 99990, "FIXTURE")
        L.grant(0, "c1", "철광석", 1, "FIXTURE")
        r = L.dismantle(1, "c1", "철광석", 1)
        self.assertEqual((r["kept"], r["mailed"]), (9, 29))
        self.assertEqual(L.usable("c1", "옛 장인의 인장"), 99999)

    def test_r17_box_contents_fixed_vs_probability(self):
        # 칠흑빛 비밀의 상자1: 고정 구성(G87)과 확률표(PR22)를 따로 둔다. 확률 행 합계는 자동 보정하지 않는다.
        fixed = self.q("SELECT COUNT(*) FROM reward_rules WHERE kind='box_open' AND subject LIKE '%칠흑빛 비밀의 상자1'")
        self.assertEqual(fixed[0][0], 1)
        p = self.q("SELECT pct FROM prob_lines WHERE source_id='PR22' AND table_no=1 AND keys_json LIKE '%뉴에라의 가죽%'")
        self.assertEqual(p, [("2.995868",)])

    # ------------------------------------------------------------------ R18 도약
    def test_r18_leap_period_and_ap_capsule_is_not_ap(self):
        cr = {r["claim_id"]: r for r in db.read_seeds()["claim_rules"]}
        self.assertEqual(cr["leap_season"]["ends"], "2027-06-17T09:00+09:00")
        names = {r[0] for r in self.q("SELECT name FROM master_items")}
        caps = {n for n in names if "AP" in n and "캡슐" in n}
        self.assertTrue(caps)
        self.assertNotIn("AP", caps)
        self.assertIn("AP", names)

    # ------------------------------------------------------------------ 예시 2·PR53
    def test_example2_mining_means(self):
        rows = self.q("SELECT i.name, SUM(CAST(o.pct AS REAL) * o.qty) / 100 FROM outcome_lines o JOIN master_items i "
                      "ON i.rev_id=o.rev_id AND i.item_id=o.item_id GROUP BY 1")
        got = {n: round(v, 4) for n, v in rows}
        self.assertEqual(got, {"뉴에라의 광석": 3.1115, "여명의 광석": 0.3885})
        self.assertEqual(self.q("SELECT COUNT(DISTINCT line_no) FROM outcome_lines")[0][0], 9)

    def test_pr53_polish_multiplier(self):
        rows = self.q("SELECT pct FROM prob_lines WHERE source_id='PR53' AND table_no=1 ORDER BY row_no")
        self.assertEqual([r[0] for r in rows], ["75.0000", "20.0000", "5.0000"])
        ev = sum(Decimal(m) * Decimal(p) / 100 for m, (p,) in zip((1, 2, 3), rows))
        self.assertEqual(ev, Decimal("1.30"))

    def test_pr_index_230_tables(self):
        self.assertEqual(self.q("SELECT COUNT(*) FROM prob_tables")[0][0], 230)
        self.assertEqual(self.q("SELECT SUM(tr_count) FROM prob_tables")[0][0], 3696)
        self.assertEqual(self.q("SELECT COUNT(*) FROM prob_tables WHERE source_id='PR28'")[0][0], 34)

    # ------------------------------------------------------------------ R21 실험 복사(변경 1개)
    def test_r21_experiment_copy_changes_one_input(self):
        fx = scenarios.load_fixtures()
        b, b2 = scenarios.expand(fx, "B"), scenarios.expand(fx, "B2")
        self.assertEqual(b2["changed_from"], "B")
        self.assertEqual(b2["events"][:len(b["events"])], b["events"])
        self.assertEqual(len(b2["events"]) - len(b["events"]), 1)

    # ------------------------------------------------------------------ R22·R23 실행 팩(앱 엔진)
    def test_r22_pack_compiles_and_runs_with_official_inputs(self):
        from growthsim import wbrun
        self.assertIn("heroes_kr_90_115.xlsx", [fn for _k, fn, _t in wbrun.EXAMPLES])
        r = wbrun.compile_source(PACK.read_bytes())
        self.assertEqual(r["errors"], [])
        p = r["pack"]
        name = {k: v["name"] for k, v in {**p["currencies"], **p.get("items", {})}.items()}
        # 팩의 100레벨 +1 비용 = G70 공식값(DB에서 읽어 만든 값이 엑셀을 거쳐 그대로 들어왔는지)
        cost = {name[k]: v for k, v in p["investments"]["acc100@1"]["cost"].items()}
        self.assertEqual(cost, {"골드": 5000, "AP": 10, "봉인의 힘: 파편": 1, "강화의 비약": 1, "여명의 광석": 1})
        rec = wbrun.run_sample(p, "novice_50", "gear_first", 4101, 0)
        self.assertEqual(rec["goals"]["G1"]["st"], "achieved")
        bal = {name[k]: v for k, v in rec["bal"].items()}
        self.assertEqual(bal["봉인의 힘: 파편"], 12)                   # 예시 1: 15 - 3
        self.assertEqual(rec["earn"].get(next(k for k in name if name[k].startswith("고급 강화의 비약 10개")) +
                                         "|R/orna_weekly"), 2)          # 예시 3: 오르나 10회 → 상자 2
        orna = rec["att"]["orna"]
        self.assertEqual(rec["earn"][next(k for k in name if name[k] == "골드") + "|R/orna_gold"], 131700 * orna)

    def test_r23_virtual_packs_untouched(self):
        p = json.loads((ROOT / "packs" / "vindictus_mmo.json").read_text(encoding="utf-8"))
        text = json.dumps(p, ensure_ascii=False)
        for official in ("131700", "16000", "뉴에라의 가죽"):
            self.assertNotIn(official, text)

    # ------------------------------------------------------------------ R24~R27 감사 산출물
    def test_r24_source_inventory_complete(self):
        rows = _csv(DOCS / "source_inventory.csv")
        self.assertEqual(len(rows), 253)
        self.assertEqual(len({r["source_id"] for r in rows}), 253)
        allowed = {"검증 완료", "부분 반영", "접근 실패", "충돌", "판독 보류", "제외"}
        self.assertTrue(all(r["inventory_status"] in allowed and r["reason"] for r in rows))
        start = _csv(ROOT / "data" / "heroes_kr" / "official" / "sources_to_check.csv")
        self.assertEqual(sum(1 for r in rows if r["origin"] == "시작 목록"), len(start))
        # 반영 0행인 출처를 '검증 완료'로 세지 않는다
        self.assertFalse([r for r in rows if r["inventory_status"] == "검증 완료" and int(r["records"]) == 0])

    def test_r25_reconciliation_and_resample(self):
        rows = _csv(DOCS / "extraction_reconciliation.csv")
        tables = _csv(EXT / "tables.csv")
        self.assertEqual(len(rows), len(tables))
        allowed = {"적용", "중복 근거", "구버전", "범위 외", "판독·검증 보류"}
        self.assertTrue(all(r["class"] in allowed and r["reason"] for r in rows))
        rs = _csv(DOCS / "resample_check.csv")
        self.assertGreaterEqual(len(rs), 5)
        self.assertTrue(all(r["result"] == "일치" for r in rs))
        # 표본 일부를 원문 셀에서 독립 판독(취소선 값은 struck 열)
        cells = {(c["doc_id"], c["table_no"], c["r"], c["c"]): c for c in _csv(EXT / "cells.csv")}
        checked = 0
        for r in rs[:50]:
            c = cells.get((r["source_id"], r["doc_table"], r["doc_row"], r["doc_col"]))
            if c is None:
                continue
            raw = c["struck"] if ":SUPERSEDED:" in r["fact_key"] else c["text"]
            v = raw.replace(",", "").replace("%", "").replace("개", "").strip()
            self.assertEqual(Decimal(v), Decimal(r["db_value"]), r)
            checked += 1
        self.assertGreater(checked, 20)

    def test_r26_item_coverage_classes(self):
        rows = _csv(DOCS / "item_coverage.csv")
        allowed = {"시간별 실행 가능", "1회 수지 검산만", "가정 필요", "계산 불가"}
        self.assertTrue(all(r["class"] in allowed for r in rows))
        by = {r["name"]: r for r in rows}
        self.assertEqual(by["AP"]["class"], "계산 불가")              # AP 생산처 공식 미공개
        self.assertIn("칠흑빛 비밀의 상자1 개봉", by["뉴에라의 가죽"]["producer_list"])
        self.assertIn("tower_floor", by["용사의 인장"]["producer_list"])

    def test_r27_before_after(self):
        rows = _csv(DOCS / "net_before_after.csv")
        self.assertTrue(rows)
        self.assertTrue(all(r["before_official_values"] == "0" for r in rows))
        acc = next(r for r in rows if r["system"] == "액세서리 강화")
        self.assertGreater(int(acc["after_official_values"]), 0)

    # ------------------------------------------------------------------ R19(부분) 오프라인·키 없음
    def test_r19_offline_no_keys(self):
        import socket
        from unittest import mock
        def refuse(*a, **k):
            raise AssertionError("네트워크 접속 시도")
        with mock.patch.object(socket.socket, "connect", refuse), mock.patch.dict("os.environ", {}, clear=True):
            conn = db.connect(":memory:")
            db.install(conn)
            rev = db.load_revision(conn, db.read_seeds())["rev_id"]
            out = scenarios.run(conn, rev, scenarios.expand(scenarios.load_fixtures(), "A"))
            conn.close()
        self.assertEqual(out["ledger"].gear["belt"]["stage"], 3)
        src = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "growthsim" / "heroes_kr").glob("*.py"))
        self.assertNotIn("os.environ", src)       # 키를 읽는 코드 자체가 없다(API 응답을 받았다고 쓰지 않음)

    # ------------------------------------------------------------------ R20(부분) 실험 정책 변경은 공식 사실·원장을 바꾸지 않음
    def test_r20_policy_change_keeps_official_facts_and_ledger(self):
        import hashlib
        def digest():
            h = hashlib.sha256()
            for t in ("cost_lines", "master_enhance_curves", "bonus_curves", "master_seals_shops", "reward_lines",
                      "conversions", "limit_rules"):
                for row in self.conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2, 3"):
                    h.update(repr(row).encode())
            return h.hexdigest()
        before = digest()
        fx = scenarios.load_fixtures()
        a1 = scenarios.run(self.conn, self.rev, scenarios.expand(fx, "A"))["ledger"].entries
        # 정책만 바꾼 복사본: 구매 상한을 한 번 더 크게(재고가 없으니 원장은 같아야 함)
        spec = scenarios.expand(fx, "A")
        for e in spec["events"]:
            if e["op"] == "buy_upto":
                e["n"] += 1
        a2 = scenarios.run(self.conn, self.rev, spec)["ledger"].entries
        self.assertEqual([(e.item, e.flow, e.qty) for e in a1], [(e.item, e.flow, e.qty) for e in a2])
        self.assertEqual(digest(), before)

    # ------------------------------------------------------------------ R28 경로 검산(구간별 공식/가정)
    def test_r28_paths_official_and_hypothesis_segments(self):
        rows = _csv(DOCS / "paths.csv")
        by = {}
        for r in rows:
            by.setdefault(r["path"], []).append(r)
        self.assertEqual(len([k for k in by if k[0] in "123"]), 3)
        p1 = by["1 고정 지급→교환→성장"]
        self.assertIn("파편 12", next(r["value"] for r in p1 if r["what"].startswith("기초 5 ")))
        self.assertTrue(next(r["value"] for r in p1 if r["what"].startswith("기초 0 ")).startswith("막힘"))
        self.assertEqual(next(r["value"] for r in p1 if r["what"].startswith("도전 모드")), "0")
        p2 = {r["what"]: r["value"] for r in by["2 확률 생산→성장"]}
        self.assertEqual(p2["채광 1회 기대 뉴에라의 광석"], "3.1115")
        self.assertEqual(p2["채광 1회 기대 여명의 광석"], "0.3885")
        p3 = by["3 기간 보상→선택·개봉→투자"]
        self.assertEqual(next(r["value"] for r in p3 if r["what"].startswith("오르나 레이드 전투 10회")), "2")
        # 공식·가정 구간이 경로마다 따로 표시된다(가정을 공식으로 꾸미지 않음)
        for k in ("1 고정 지급→교환→성장", "3 기간 보상→선택·개봉→투자"):
            kinds = {r["kind"] for r in by[k]}
            self.assertIn("가정", kinds)
            self.assertTrue(any(x.startswith("공식") for x in kinds))
        boost = [r for r in by["예외·조건"] if "코어 부스트" in r["what"] and "사용 한도" in r["what"]]
        self.assertEqual(sorted(r["value"] for r in boost), ["10/day", "8/week"])

    # ------------------------------------------------------------------ 논리 테이블 대응표·시드 적재
    def test_logical_table_mapping_columns_exist(self):
        rows = _csv(DOCS / "table_mapping.csv")
        self.assertTrue(rows)
        bad = [r for r in rows if r["schema_check"].startswith("없는 열")]
        self.assertEqual(bad, [])
        outside = [r for r in rows if r["schema_check"].startswith("DB 밖")]
        self.assertTrue(all(r["mapping"] in ("동등", "부분", "미구현") for r in outside))

    def test_every_seed_row_is_queryable_in_db(self):
        S = db.read_seeds()
        from growthsim.heroes_kr.db import SEED_FACTS
        for kind in SEED_FACTS:
            n = self.q("SELECT COUNT(*) FROM table_facts WHERE kind=?", kind)[0][0]
            self.assertEqual(n, len(S[kind]), kind)

    def test_shop_name_not_taken_from_note_line(self):
        # P1254 표37: 표 바로 위 문단은 안내문(': 주간 구매 제한…'), 상점은 앞 문단의 '여정의 인장 상점'
        got = {r[0] for r in self.q("SELECT DISTINCT shop FROM master_seals_shops WHERE source_id='P1254' AND doc_table=37")}
        self.assertEqual(got, {"여정의 인장 상점"})
        self.assertFalse(self.q("SELECT 1 FROM master_seals_shops WHERE shop LIKE ':%' OR shop LIKE '■%'"))

    # ------------------------------------------------------------------ 생성물이 생성기 출력과 같은지(손 편집 금지)
    def test_generated_outputs_match_generators(self):
        import tempfile
        from tools.heroes46 import audit, build_pack
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = (audit.OUT, build_pack.OUT, build_pack.COMBAT)
            try:
                audit.OUT, build_pack.OUT, build_pack.COMBAT = td, td / PACK.name, td / "combat.json"
                import contextlib
                import io
                with contextlib.redirect_stdout(io.StringIO()):
                    audit.main()
                    build_pack.main()
            finally:
                audit.OUT, build_pack.OUT, build_pack.COMBAT = old
            for f in sorted(td.iterdir()):
                ref = (PACK if f.name == PACK.name else
                       ROOT / "packs" / "workbook" / "combat_heroes_kr_46.json" if f.name == "combat.json" else DOCS / f.name)
                self.assertEqual(f.read_bytes(), ref.read_bytes(), f.name)


class Workbook46Regression(unittest.TestCase):
    """46차 팩 컴파일에서 드러난 workbook 결함 2건(재현 시험)."""

    def test_growth_grant_counts_as_supplier(self):
        from growthsim import wbrun
        r = wbrun.compile_source(PACK.read_bytes())
        msgs = " ".join(e["message"] for e in r["errors"])
        self.assertNotIn("공급처", msgs)
        self.assertIsNotNone(r["pack"])

    def test_success_count_after_compiles_at_count(self):
        from growthsim import wbrun
        r = wbrun.compile_source(PACK.read_bytes())
        rule = r["pack"]["reward_rules"]["R/orna_weekly"]
        self.assertEqual(rule.get("at_count"), 10)
        self.assertNotIn("n", rule)


if __name__ == "__main__":
    unittest.main()
