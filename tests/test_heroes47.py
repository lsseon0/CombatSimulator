"""47차: 마영전 KR 90~115 실무용 경제 데이터·시뮬레이션 정상화 시험.

재현 시험(P0)을 먼저 둔다. 기대값은 이 파일의 상수와 원장(tx)을 직접 더한 값이며 제품 함수로 다시 계산하지 않는다.
"""
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from datetime import datetime  # noqa: E402

from growthsim.heroes_kr import db  # noqa: E402
from growthsim.heroes_kr.ledger import KST, Blocked, Ledger  # noqa: E402
from growthsim.web.app import App  # noqa: E402
from growthsim.web.review_api import ReviewError  # noqa: E402

SRC = "ex-heroes_kr"


def wait(api, jid, limit=600):
    t0 = time.time()
    while api.job(jid)["state"] == "running" and time.time() - t0 < limit:
        time.sleep(0.1)
    return api.job(jid)


class P0Run(unittest.TestCase):
    """4-1 실행 오류: 기본 실행이 0표본 「완료」가 되어 결과에서 StopIteration(500), 새 조건은 hanner 기본 품목(400)."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="h47-")
        cls.app = App(cls.dir, workers=1)
        cls.api = cls.app.econ

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_default_run_has_samples_and_result(self):
        j = self.api.run({"source": SRC, "run": {"samples": 1}})
        self.assertGreater(j["total"], 0, "기본 실행이 0표본이면 안 된다(기준 조건 자동 제공)")
        st = wait(self.api, j["job"])
        self.assertEqual(st["state"], "done", st)
        r = self.api.result(j["job"])                      # 품목을 비우면 원본의 실제 품목
        ov = self.api.overview(SRC)
        keys = {i["key"] for i in ov["items"]}
        self.assertIn(r["item"], keys)
        self.assertNotEqual(r["item"], "hanner")
        self.assertTrue(r["rows"], "결과 행이 비면 안 된다")
        self.assertEqual(ov.get("default_item"), r["item"])

    def test_new_condition_runs_without_hanner(self):
        j = self.api.run({"source": SRC, "conditions": [{"key": "U01", "name": "새 조건", "vars": []}],
                          "run": {"samples": 1}})
        self.assertEqual(wait(self.api, j["job"])["state"], "done")
        r = self.api.result(j["job"], None)
        self.assertNotEqual(r["item"], "hanner")
        cid = r["rows"][0]["key"] if "key" in r["rows"][0] else "U01"
        led = self.api.ledger(j["job"], "U01", 0)
        self.assertTrue(led["rows"])
        self.assertTrue(led["identity_ok"])
        self.assertTrue(cid)
        body, name = self.api.export_xlsx(j["job"])
        self.assertTrue(body[:2] == b"PK" and name.endswith(".xlsx"))
        csv, _n = self.api.export_csv(j["job"], "results", None)
        self.assertIn(r["item_name"], csv if isinstance(csv, str) else csv.decode("utf-8-sig"))
        sk = self.api.sink(j["job"], "U01", next(iter(self.api._doc(j["job"])["packs"]["U01"]["investments"])), None)
        self.assertEqual(sk["item"], r["item"])

    def test_flow_identity_eight_parts(self):
        """초기 보유량은 시각 0 상태(생산 아님). 8개 흐름으로 최종 재고를 원장에서 직접 다시 더한다."""
        j = self.api.run({"source": SRC, "conditions": [{"key": "U02", "name": "기준 사본", "vars": []}],
                          "run": {"samples": 1}})
        self.assertEqual(wait(self.api, j["job"])["state"], "done")
        led = self.api.ledger(j["job"], "U02", 0)
        self.assertTrue(led["identity_ok"])
        gold = "hk_715d9a37ce"
        d = led["identity"][gold]
        self.assertEqual(d["opening"], 300000)                      # 원본 「초기 보유」 시트의 골드
        rows = self.api.ledger(j["job"], "U02", 0, gold)["rows"]
        made = sum(r["in"] for r in rows if r["reason"] == "지급")
        self.assertEqual(d["received"], made)
        self.assertFalse([r for r in rows if r["t"] == 0 and r["reason"] == "지급" and r["in"] == 300000],
                         "초기 보유를 0분 콘텐츠 생산으로 넣으면 안 된다")
        last = rows[-1]["after"] if rows else d["opening"]
        self.assertEqual(d["closing"], last)
        self.assertEqual(d["opening"] + d["received"] + d["ex_in"] - d["ex_out"] - d["spent"] - d["other_out"]
                         - d["expired"] + d["refund"], d["closing"])

    def test_stalls_report_time_item_qty_stage(self):
        """부족은 실행 결과: 정지 시각·품목·부족량·단계를 보인다.
        공식 수량만 쓰면(가정 수량 0) 무기 115는 강화의 비약(90~115 공식 공급처 없음)으로 정지한다.
        가정 공급을 넣은 기준 조건에서는 비약이 아니라 뉴에라의 강화석(공식 상자 확률표뿐)으로 정지한다."""
        off = next(c for c in self.api.overview(SRC)["experiments"] if c["key"] == "C19")["vars"]
        j = self.api.run({"source": SRC, "conditions": [{"key": "U03", "name": "공식 수량만", "vars": off},
                                                        {"key": "U04", "name": "기준 사본", "vars": []}],
                          "run": {"samples": 2}})
        self.assertEqual(wait(self.api, j["job"])["state"], "done")
        st = self.api.stalls(j["job"])
        b = next(x for x in st["rows"]["U04"] if x["target"] == "weapon115_t")
        self.assertEqual(b["status"].get("부족으로 정지"), 1.0)
        self.assertEqual({x["item_name"] for x in b["short"]} & {"강화의 비약", "뉴에라의 강화석"}, {"뉴에라의 강화석"})
        w = next(x for x in st["rows"]["U03"] if x["target"] == "weapon115_t")
        self.assertEqual(w["samples"], 2)
        self.assertEqual(w["status"].get("부족으로 정지"), 1.0)
        el = next(x for x in w["short"] if x["item_name"] == "강화의 비약")
        self.assertEqual(el["share"], 1.0)
        self.assertGreaterEqual(el["mean_qty"], 1)
        self.assertIsNotNone(w["next_stage"])
        self.assertIsNotNone(w["stall_since_median"])
        body, _n = self.api.export_xlsx(j["job"])
        from growthsim.xlsx import read_book
        names = list(read_book(body).sheets)
        self.assertIn("성장정지부족", names)
        self.assertIn("품목수지", names)

    def test_empty_run_is_rejected(self):
        with self.assertRaises(ReviewError) as cm:
            self.api.run({"source": SRC, "conditions": [], "run": {"samples": 1}})
        self.assertEqual(cm.exception.status, 400)

    def test_foreign_item_is_input_error(self):
        j = self.api.run({"source": SRC, "run": {"samples": 1}})
        wait(self.api, j["job"])
        with self.assertRaises(ReviewError) as cm:
            self.api.result(j["job"], "hanner")
        self.assertEqual(cm.exception.status, 400)


class P0Ledger(unittest.TestCase):
    """4-5 원장 무결성: 자격·진행·주체·기간·한도·첫 보상·상자 보유를 지키고, 막히면 전부 되돌린다."""

    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(":memory:")
        db.install(cls.conn)
        cls.rev = db.load_revision(cls.conn, db.read_seeds())["rev_id"]

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def ledger(self):
        return Ledger(self.conn, self.rev, datetime(2026, 12, 21, 10, 0, tzinfo=KST), seed=1)

    def test_weekly_raid_reward_needs_battles(self):
        L = self.ledger()
        with self.assertRaises(Blocked):
            L.claim_rule(0, "c1", "weekly_raid:1")              # 오르나 전투 0회
        self.assertEqual(L.entries, [])
        L.record_battle(0, "c1", "오르나 레이드 전투", 9)
        with self.assertRaises(Blocked):
            L.claim_rule(1, "c1", "weekly_raid:1")              # 9/10회
        L.record_battle(2, "c1", "오르나 레이드 전투", 1)
        out = L.claim_rule(3, "c1", "weekly_raid:1")
        self.assertEqual(out["granted"][0][1], 2)
        with self.assertRaises(Blocked):                         # 같은 주 두 번째 선택(7종 중 1종)
            L.claim_rule(4, "c1", "weekly_raid:2")

    def test_first_reward_once_even_with_new_request_id(self):
        L = self.ledger()
        L.claim_rule(0, "c1", "tower:5", request_id="r-1")
        n = len(L.entries)
        with self.assertRaises(Blocked):
            L.claim_rule(5, "c1", "tower:5", request_id="r-2")
        self.assertEqual(len(L.entries), n)
        self.assertEqual(L.qty("char:c1", "용사의 인장"), 15)
        dup = L.claim_rule(6, "c1", "tower:5", request_id="r-1")  # 같은 요청 키는 결과 재사용(지급 없음)
        self.assertTrue(dup["duplicate"])
        self.assertEqual(L.qty("char:c1", "용사의 인장"), 15)

    def test_box_contents_need_the_box(self):
        L = self.ledger()
        for rid in ("box_shop:G87:2:2:0:open", "tower:15:open", "tower:20:open", "squad_box:1"):   # 첫 줄: 고정 묶음 상자
            with self.assertRaises(Blocked):
                L.claim_rule(0, "c1", rid)
        self.assertEqual(L.entries, [])

    def test_cap_overflow_rolls_back_everything(self):
        L = self.ledger()
        L.grant(0, "c1", "용사의 인장", 1500, "시험 준비")
        L.grant(0, "c1", "명예의 인장", 20, "시험 준비")
        before = (dict(L.hold), len(L.entries), dict(L.counters), L._tx)
        with self.assertRaises(Blocked):        # 명예의 인장 2개 지불 → 용사의 인장 1개 지급이 보유 한도 1500 초과(처리 규칙 미확인)
            L.buy(1, "c1", "G143:2:2:hk_34ee94f153", 1)
        self.assertEqual(L.qty("char:c1", "명예의 인장"), 20, "지불만 남으면 안 된다")
        self.assertEqual((dict(L.hold), len(L.entries), dict(L.counters), L._tx), before)
        with self.assertRaises(Blocked):        # 첫 보상도 같은 이유로 막히면 수령 기록이 남지 않는다
            L.claim_rule(1, "c1", "tower:5")
        self.assertEqual(L.qty("char:c1", "용사의 인장"), 1500)
        self.assertEqual(getattr(L, "claims", {}), {})

def _book(fn):
    from growthsim import econ as E, wbrun
    from growthsim.workbook import compile_book, source_tables
    data = (ROOT / "packs" / "workbook" / fn).read_bytes()
    combat = wbrun.combat_for(wbrun.read_info(data))
    eco = compile_book(data, combat)
    return source_tables(data, combat), combat, eco, E.run_config(eco.get("economy"))


def _run(book, cond, **over):
    from growthsim import econ as E, wbrun
    T, combat, _eco, run = book
    run = {**run, **over}
    pack, r, errs, _ = E.build(T, combat, cond, run)
    return pack, r, errs, (wbrun.run_sample(pack, r["cohorts"][0], r["orders"][0], r["seed"], 0) if not errs else None)


class P0Engine(unittest.TestCase):
    """4-2 시작 재고 · 4-3 요청/실제 시간 · 4-4 부족은 실행 결과."""

    @classmethod
    def setUpClass(cls):
        cls.b46 = _book("heroes_kr_90_115.xlsx")

    def test_requested_1440_minutes_runs_to_1440(self):
        _p, r, errs, rec = _run(self.b46, {"key": "C01", "vars": []}, minutes=1440, days=None)
        self.assertEqual(errs, [])
        end = rec["end"]
        self.assertEqual(end["requested"], 1440)
        self.assertEqual(end["actual"], 1440, end)        # 46차: 250분에서 끝남
        self.assertEqual(end["reason"], "requested_time")

    def test_start_stock_is_time_zero_not_a_content(self):
        pack, _r, errs, rec = _run(self.b46, {"key": "C01", "vars": []})
        self.assertEqual(errs, [])
        self.assertFalse([k for k, c in pack["contents"].items() if "시작" in (c.get("name") or "")],
                         "1분짜리 시작 콘텐츠가 남으면 안 된다")
        self.assertTrue(pack.get("start_stock"))

    def test_tower_15_to_14_runs_as_shortage(self):
        cond = {"key": "U14", "vars": [{"var": "지급 수량", "target": "R/tower5", "item": "hk_34ee94f153", "value": "14"}]}
        _p, _r, errs, rec = _run(self.b46, cond, minutes=600, days=None)
        self.assertEqual(errs, [], "보상 15→14는 입력 오류가 아니라 실행 결과(부족)여야 한다")
        self.assertEqual(rec["end"]["actual"], 600)
        bought = [x for x in rec["invo"] if x[2].startswith("x_shop_shard")]
        self.assertEqual(bought, [], "용사의 인장 14 < 20: 파편 교환이 일어나면 안 된다")

    def test_daily_limited_raid_is_not_replayed_without_reward(self):
        """하루 1회 완수 보상 레이드: 확률 전리품이 안 나와도 그 완수로 하루 보상 기회를 쓴다.
        47차 시작 코드는 확률이 빗나가면 한도를 세지 않아 보상 없는 같은 레이드를 30일에 148번 반복했다."""
        b = _book("heroes_kr_econ_47.xlsx")
        _p, _r, errs, rec = _run(b, {"key": "C01", "vars": []})
        self.assertEqual(errs, [])
        days = rec["end"]["sessions"]
        for k in ("raid110_1", "raid110_2", "raid115_1"):
            self.assertLessEqual(rec["att"].get(k, 0), days, k)


def _stocked_cond():
    v = lambda i, q: {"var": "초기 보유", "target": i, "value": str(q)}  # noqa: E731
    return {"key": "U1", "vars": [v("hk_e0b3f96653", 300), v("hk_ecda340ea3", 300), v("hk_715d9a37ce", 20000000)]}


class P0FailBack(unittest.TestCase):
    """강화 실패 결과: 공식 「단계 하락」(+3·+4 → 1단계), 「초기화」(+5~+7 → +0). 46차는 실패해도 단계를 유지했다."""

    def test_weapon_fail_down_and_reset(self):
        b = _book("heroes_kr_econ_47.xlsx")
        _p, _r, errs, rec = _run(b, _stocked_cond())
        self.assertEqual(errs, [])
        enh = rec["enh"]
        down = enh["weapon115_t@5"]                    # +4→+5: 실패하면 +3으로(1단계 하락)
        self.assertGreater(down["fails"], 0)
        self.assertEqual(down.get("lost", 0), down["fails"])
        reset = enh["weapon115_t@6"]                   # +5→+6: 실패하면 +0으로(+1~+5 다섯 단계를 잃음)
        self.assertGreater(reset["fails"], 0)
        self.assertEqual(reset.get("lost", 0), reset["fails"] * 5)
        keep = enh["weapon115_t@4"]                    # +3→+4 시도 실패가 있었다면 1단계 하락(+3→+2)
        self.assertEqual(keep.get("lost", 0), keep["fails"])

    def test_ledger_stage_matches_engine_after_failures(self):
        """같은 분에 여러 번 시도한 결제를 한 묶음으로 합치지 않는다. 원장으로 다시 센 최종 단계 = 엔진 최종 상태, 감사 문제 0."""
        from growthsim import econ as E, wbrun
        from growthsim.growth import GrowthSim
        from growthsim.pack import variant_settings
        T, combat, _eco, run = _book("heroes_kr_econ_47.xlsx")
        pack, r, errs, _ = E.build(T, combat, _stocked_cond(), run)
        self.assertEqual(errs, [])
        for k in range(3):
            sim = GrowthSim(pack, r["cohorts"][0], variant_settings(pack, settle=wbrun.SETTLE),
                            seed=r["seed"] + k, run_index=0).run()
            rec = wbrun.sample_record(sim, pack)
            self.assertTrue(rec["back"])
            tg = E._new_targets(pack)
            got = {t: x["stage"] for t, x in E._stage_at(rec, tg, float("inf"), pack).items()}
            want = {t: sum(1 for i in sim.done if i.startswith(t + "@")) for t in tg}
            self.assertEqual(got, want)
            self.assertEqual(E.audit(pack, rec), [])


# ======================================================================= 47차 R01~R28 (지시서 15절)
# 기대값은 공식 DB 쿼리·이 파일의 상수·실행 원장(tx·conv·draws)을 직접 센 값이다. 제품 집계 함수로 기대값을 만들지 않는다.
SEAL, SHARD, GOLD, AP = "hk_34ee94f153", "hk_da9f1ca921", "hk_715d9a37ce", "hk_bc5af774c8"
STATUS_FILE = ROOT / "packs" / "workbook" / "heroes_kr_econ_47.status.json"


def _db():
    c = db.connect(":memory:")
    db.install(c)
    rev = db.load_revision(c, db.read_seeds())["rev_id"]
    return c, rev


def _tx_sum(rec, src_prefix, item, out):
    """원장 거래에서 (출처 접두어, 품목, 방향) 합. tx = [t, 1 지출|0 유입, 출처, 품목, 수량, 캐릭터, 묶음]."""
    return sum(x[4] for x in rec["tx"] if x[2].startswith(src_prefix) and x[3] == item and x[1] == (1 if out else 0))


class R47(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.rev = _db()
        cls.book = _book("heroes_kr_econ_47.xlsx")
        cls.base = _run(cls.book, {"key": "C01", "vars": []})

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def q(self, sql, *a):
        return self.conn.execute(sql, a).fetchall()

    def name(self, iid):
        return self.q("SELECT name FROM master_items WHERE item_id=?", iid)[0][0]

    # R01 빈 DB 설치·다시 읽기
    def test_r01_empty_db_install_reload(self):
        c, _rev = _db()
        db.install(c)                                           # 두 번째 설치도 그대로
        n = lambda t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
        self.assertEqual((n("master_items"), n("master_contents"), n("growth_actions")), (840, 78, 722))
        c.close()

    # R02 공식 값 보존: 원본의 공식 골드 지급 = DB 공식 행 그대로
    def test_r02_official_values_preserved(self):
        pack = self.base[0]
        gold = dict(self.q("SELECT r.subject, l.qty FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
                           "WHERE r.kind='battle_gold' AND r.status='OFFICIAL'"))
        want = {"squad_1": gold["결사대"], "raid115_1": gold["오르나 레이드"], "raid110_1": gold["아르드리 레이드"],
                "redmoon": gold["붉은 달의 기운"], "niflheim": gold["니플헤임"], "special": gold["스페셜 던전"]}
        got = {k: pack["reward_rules"][f"R/{k}/gold"]["grant"][GOLD] for k in want}
        self.assertEqual(got, want)
        t5 = self.q("SELECT l.qty FROM reward_lines l WHERE rule_id='tower:5'")[0][0]
        self.assertEqual(pack["reward_rules"]["R/tower5"]["grant"][SEAL], t5)

    # R06 경로 A: 미혹의 탑 5층 보상 14·15·16 + 시작 보유 인장 5 → 파편 교환(인장 20 → 파편 15, G100)
    def test_r06_path_a_tower_14_15_16(self):
        price, per = self.q("SELECT price, qty_per_purchase FROM master_seals_shops WHERE shop_line_id='G100:1:5:hk_da9f1ca921'")[0]
        out = {}
        for x in (14, 15, 16):
            vs = [{"var": "콘텐츠 활성", "target": "seal_battle", "value": "N"},
                  {"var": "초기 보유", "target": SEAL, "value": "5"},
                  {"var": "지급 수량", "target": "R/tower5", "item": SEAL, "value": str(x)}]
            vs += [{"var": "변환 실행 시점", "target": f"buy_box{n}", "value": "off"} for n in (1, 2, 3)]
            _p, _r, errs, rec = _run(self.book, {"key": f"A{x}", "vars": vs}, minutes=240, days=None)
            self.assertEqual(errs, [], x)
            out[x] = (rec["bal"].get(SEAL, 0), _tx_sum(rec, "shop_shard", SHARD, False), rec["conv"].get("shop_shard", 0))
        self.assertEqual(out[14], (19, 0, 0))                    # 1개 부족 → 교환 막힘(오류 아님)
        self.assertEqual(out[15], (5 + 15 - price, per, 1))      # 0개 남음, 파편 15
        self.assertEqual(out[16], (5 + 16 - price, per, 1))      # 1개 남음

    # R07 경로 B: 철광석 분해 → 옛 장인의 인장 38(P1265) → 여명 재료(인장 30) → 100레벨 액세서리
    # 강화의 비약은 90~115 공급처가 공식 자료에 없어(추가 입력 필요) 이 경로만 보려고 시작 보유로 준다
    def test_r07_ore_dismantle_and_seal_exchange(self):
        iq, oq = self.q("SELECT input_qty, output_qty FROM conversions WHERE conversion_id='dismantle:1'")[0]
        price = {nm: p for p, nm in self.q("SELECT s.price, i.name FROM master_seals_shops s JOIN master_items i ON "
                                           "i.rev_id=s.rev_id AND i.item_id=s.item_id WHERE s.shop='옛 장인의 인장 상점'")}
        v = lambda k, x: {"var": "성장 시스템 활성", "target": k, "value": x}  # noqa: E731
        cond = {"key": "B", "vars": [v("acc115", "N"), v("weapon115", "N"), v("armor115", "N"), v("acc100", "Y"),
                                     {"var": "초기 보유", "target": "hk_e0b3f96653", "value": "100"}]}
        _p, _r, errs, rec = _run(self.book, cond)
        self.assertEqual(errs, [])
        items = {i["name"]: i["key"] for i in self.book[0]["items"]}
        n = rec["conv"].get("dis_ore", 0)
        self.assertGreater(n, 0)
        old = items["옛 장인의 인장"]
        self.assertEqual(_tx_sum(rec, "dis_ore", old, False), n * oq)
        self.assertEqual(_tx_sum(rec, "dis_ore", items["철광석"], True), n * iq)
        spent = 0
        for k, nm in (("ore", "여명의 광석"), ("leather", "여명의 가죽"), ("cloth", "여명의 옷감")):
            m = rec["conv"].get(f"old_seal_{k}", 0)
            self.assertEqual(_tx_sum(rec, f"old_seal_{k}", old, True), m * price[nm])
            spent += m * price[nm]
        self.assertGreater(spent, 0)
        self.assertEqual(n * oq - spent, rec["bal"].get(old, 0))
        self.assertGreaterEqual(rec["inv"].get("acc100_t@4") is not None, True)

    # R08 채광: 결과는 9개 정수 결과 중 하나, 뽑은 광석은 원장에 들어간다
    def test_r08_mining_draws_are_integer_outcomes(self):
        rows = self.q("SELECT line_no, i.name, qty FROM outcome_lines o JOIN master_items i ON i.rev_id=o.rev_id AND "
                      "i.item_id=o.item_id WHERE outcome_id='mining:PR23'")
        qty = {}
        for no, nm, q in rows:
            qty.setdefault(no, {})[nm] = q
        self.assertEqual(len(qty), 9)
        vs = [{"var": "확률 결과 횟수", "target": "R/redmoon/mining", "value": "2"}]
        _p, _r, errs, rec = _run(self.book, {"key": "M", "vars": vs})
        self.assertEqual(errs, [])
        draws = {int(k.split("#")[1]): n for k, n in rec["rdraws"].items() if k.startswith("R/redmoon/mining#")}
        self.assertEqual(sum(draws.values()), 2 * rec["suc"]["redmoon"])
        newera = next(i["key"] for i in self.book[0]["items"] if i["name"] == "뉴에라의 광석")
        want = sum(n * qty[no].get("뉴에라의 광석", 0) for no, n in draws.items())
        self.assertEqual(_tx_sum(rec, "R/redmoon/mining", newera, False), want)

    # R09 주간 선택: 오르나 10회 표 → 주 1회만, 받은 묶음 상자는 필요할 때 개봉(지급·개봉 시각 분리)
    def test_r09_weekly_choice_once_per_week(self):
        _p, _r, _e, rec = self.base
        n = rec["conv"].get("orna_weekly", 0)
        weeks = -(-rec["end"]["sessions"] // 7)                 # 하루 1접속 · 주 7일(달력 주)
        self.assertGreater(n, 0)
        self.assertLessEqual(n, weeks)
        token = next(i["key"] for i in self.book[0]["items"] if i["name"] == "오르나 레이드 주간 완료 표")
        self.assertEqual(_tx_sum(rec, "orna_weekly", token, True), 10 * n)   # 10회 완료 표 → 선택 1회
        self.assertLessEqual(rec["conv"].get("open_elixir_box", 0), rec["conv"]["orna_weekly"])

    # R10 확률 상자: 골드 가격·하루 1개 한도(G87), 상자마다 표본별 실제 뽑기
    def test_r10_box_price_limit_and_draws(self):
        price = {nm: p for p, nm in self.q("SELECT s.price, i.name FROM master_seals_shops s JOIN master_items i ON "
                                           "i.rev_id=s.rev_id AND i.item_id=s.item_id WHERE s.shop='반가운 인사 상점' AND "
                                           "i.name LIKE '칠흑빛 비밀의 상자%'")}
        _p, _r, _e, rec = self.base
        days = rec["end"]["sessions"]
        for n in (1, 2, 3):
            k = rec["conv"].get(f"buy_box{n}", 0)
            self.assertLessEqual(k, days)
            self.assertEqual(_tx_sum(rec, f"buy_box{n}", GOLD, True), k * price[f"칠흑빛 비밀의 상자{n}"])
            # 상자 1개 = 확률표 1회 뽑기. 90~115 밖 결과(기록하지 않는 구간)가 있어 기록된 결과 수 ≤ 개봉 수
            opened = rec["conv"].get(f"open_box{n}", 0)
            self.assertLessEqual(sum(v for d, v in rec["draws"].items() if d.startswith(f"open_box{n}#")), opened)
            box = next(i["key"] for i in self.book[0]["items"] if i["name"] == f"칠흑빛 비밀의 상자{n}")
            self.assertEqual(_tx_sum(rec, f"open_box{n}", box, True), opened)

    # R12 AP·강화석 공급 연결
    def test_r12_ap_and_stone_supply_links(self):
        pack, _r, _e, rec = self.base
        ap_in = {x[2] for x in rec["tx"] if x[3] == AP and x[1] == 0}
        self.assertTrue(any(s.startswith("open_") for s in ap_in), ap_in)        # 캡슐 → AP
        caps = [n for (n,) in self.q("SELECT name FROM master_items WHERE name LIKE 'AP %캡슐%'")]
        self.assertTrue(caps)
        self.assertNotIn(AP, [k for k, c in pack["currencies"].items() if "캡슐" in c.get("name", "")])
        stone = "hk_ecda340ea3"
        self.assertGreater(sum(x[4] for x in rec["tx"] if x[3] == stone and x[1] == 0), 0)

    def _costs(self, prefix):
        T = self.book[0]
        by = {}
        for c in T["costs"]:
            by.setdefault((c["growth"], c["stage"]), {})[c["item"]] = c["qty"]
        return by

    # R13 액세서리 전이 100개 비용 = DB(G70)
    def test_r13_all_accessory_transition_costs(self):
        by = self._costs("acc")
        n = 0
        for aid, lv, sf in self.q("SELECT action_id, equipment_level, stage_from FROM growth_actions WHERE "
                                  "kind='accessory_enhance' AND in_window=1"):
            want = {i: q for i, q in self.q("SELECT item_id, qty FROM cost_lines WHERE action_id=? AND status='OFFICIAL' "
                                            "AND qty>0", aid)}
            self.assertEqual(by[(f"acc{lv}_t", sf + 1)], want, aid)
            n += 1
        self.assertEqual(n, 100)

    # R14 무기·방어구 전이 120개 비용 = DB(G68), 강화석은 레벨별(G65)로 정규화
    def test_r14_weapon_armor_costs(self):
        by = self._costs("gear")
        stone = {i: k for k, i in self.q("SELECT name, item_id FROM master_items WHERE name IN ('뉴에라의 강화석')")}
        n = 0
        for aid, fam, lv, sf in self.q("SELECT action_id, family, equipment_level, stage_from FROM growth_actions WHERE "
                                       "kind='gear_enhance' AND in_window=1"):
            got = dict(by[(f"{fam}{lv}_t", sf + 1)])
            want = {}
            for i, q in self.q("SELECT l.item_id, l.qty FROM cost_lines l WHERE action_id=? AND status='OFFICIAL' AND qty>0", aid):
                if self.name(i) == "강화석(장비 레벨별)":
                    continue
                want[i] = q
            stones = {k: v for k, v in got.items() if k not in want}
            self.assertEqual({k: got[k] for k in want}, want, aid)
            self.assertLessEqual(len(stones), 1, aid)
            if lv > 100 and stones:
                self.assertIn(next(iter(stones)), stone)
            n += 1
        self.assertEqual(n, 120)

    # R17·R18 콘텐츠 추가·제거 전후(기준 대비): 같은 시드에서 생산량 변화
    def test_r17_r18_add_and_remove_content(self):
        base = self.base[3]
        gold = lambda rec: sum(x[4] for x in rec["tx"] if x[3] == GOLD and x[1] == 0 and x[2].startswith("R/"))  # noqa: E731
        add = _run(self.book, {"key": "C11", "vars": [{"var": "콘텐츠 활성", "target": "special", "value": "Y"}]})[3]
        self.assertGreater(add["suc"].get("special", 0), 0)
        self.assertGreater(gold(add), gold(base))
        self.assertEqual(base["suc"].get("special", 0), 0)
        rm = _run(self.book, {"key": "C12", "vars": [{"var": "콘텐츠 활성", "target": "redmoon", "value": "N"}]})[3]
        self.assertEqual(rm["suc"].get("redmoon", 0), 0)
        self.assertGreater(base["suc"].get("redmoon", 0), 0)
        self.assertFalse([d for d in rm["rdraws"] if d.startswith("R/redmoon")])

    # R19 240분 · 1·7·30·90일
    def test_r19_run_lengths(self):
        _p, _r, e, rec = _run(self.book, {"key": "M240", "vars": []}, minutes=240, days=None)
        self.assertEqual((e, rec["end"]["actual"]), ([], 240))
        for d in (1, 7, 30, 90):
            _p, _r, e, rec = _run(self.book, {"key": f"D{d}", "vars": [{"var": "플레이 일수", "value": str(d)}]})
            self.assertEqual(e, [])
            self.assertEqual(rec["end"]["actual"], d * 120, d)
            self.assertEqual(rec["end"]["reason"], "requested_time", d)

    # R20 모든 품목 수지 항등식(원장 직접 합산)
    def test_r20_balance_identity_all_items(self):
        _p, _r, _e, rec = self.base
        items = set(rec["bal"]) | set(rec["open"]) | {x[3] for x in rec["tx"]}
        for i in items:
            inflow = sum(x[4] for x in rec["tx"] if x[3] == i and x[1] == 0)
            outflow = sum(x[4] for x in rec["tx"] if x[3] == i and x[1] == 1)
            self.assertEqual(rec["open"].get(i, 0) + inflow - outflow, rec["bal"].get(i, 0), i)

    # R21 같은 시드 = 같은 결과
    def test_r21_same_seed_same_result(self):
        a = _run(self.book, {"key": "C01", "vars": []})[3]
        self.assertEqual(a["tx"], self.base[3]["tx"])
        self.assertEqual(a["bal"], self.base[3]["bal"])

    # R22 공식/가정 분리: 모든 지급 행에 근거, 「공식 확인」 상태 행에는 가정이 없다, 가정은 가정 표에만
    def test_r22_official_and_assumption_separated(self):
        import json
        T = self.book[0]
        for r in T["rewards"]:
            self.assertTrue(("공식" in (r.get("basis") or "")) or ("가정" in (r.get("basis") or "")), r["rule"])
        d = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        for r in d["rows"]:
            if r["status"] == "official" and r["runnable"]:
                self.assertNotIn("가정", r["reason"], r["name"])
        self.assertGreaterEqual(len(d["assumptions"]), 10)
        # 공식 확인값만(C19): 가정 확률을 0으로 → 전리품 고급 강화의 비약이 레이드에서 나오지 않는다
        c19 = next(c for c in __import__("growthsim.econ", fromlist=["x"]).list_conditions(self.book[2]["economy"]) if c["key"] == "C19")
        _p, _r, e, rec = _run(self.book, c19)
        self.assertEqual(e, [])
        self.assertFalse([x for x in rec["tx"] if "/elixir" in x[2] and x[1] == 0])

    # R23 엑셀 고치고 다시 읽기: 지급표 수량을 고치면 원본·실행이 바뀐다
    def test_r23_excel_edit_and_reload(self):
        try:
            import openpyxl
        except ImportError:                                     # tests/requirements.txt 고정 — 없으면 실패로 본다
            self.fail("openpyxl 필요(python -m pip install -r tests/requirements.txt)")
        import io
        from growthsim import wbrun
        from growthsim.workbook import compile_book
        data = (ROOT / "packs" / "workbook" / "heroes_kr_econ_47.xlsx").read_bytes()
        wb = openpyxl.load_workbook(io.BytesIO(data))
        hit = 0
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if c.value == "R/tower5":
                        hdr = {ws.cell(r, cc.column).value: cc.column for r in range(1, 6) for cc in ws[r] if cc.value}
                        col = next((v for k, v in hdr.items() if k in ("수량", "qty")), None)
                        if col:
                            ws.cell(c.row, col).value = 16
                            hit += 1
        self.assertEqual(hit, 1)
        buf = io.BytesIO(); wb.save(buf)
        combat = wbrun.combat_for(wbrun.read_info(buf.getvalue()))
        res = compile_book(buf.getvalue(), combat)
        self.assertIsNotNone(res["pack"], [e["message"] for e in res["errors"][:3]])
        self.assertEqual(res["pack"]["reward_rules"]["R/tower5"]["grant"][SEAL], 16)

    # R28 기획자 데이터 완성도: 공식 DB 전체가 상태 목록에 한 번씩, 안 쓰는 행마다 사유
    def test_r28_completeness_report(self):
        import json
        d = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        keys = [(r["area"], r["key"]) for r in d["rows"]]
        self.assertEqual(len(keys), len(set(keys)))
        items = {r["key"] for r in d["rows"] if r["area"] == "품목"}
        self.assertTrue({i for (i,) in self.q("SELECT item_id FROM master_items")} <= items)
        acts = {r["key"] for r in d["rows"] if r["area"] == "성장 단계"}
        self.assertEqual(acts, {a for (a,) in self.q("SELECT action_id FROM growth_actions")})
        self.assertFalse([r for r in d["rows"] if not r["runnable"] and not r["reason"]])
        self.assertEqual(set(d["labels"].values()), {"공식 확인", "가정 적용", "일부 확인", "추가 입력 필요", "계산 불가", "적용 범위 외"})
        for a, x in d["summary"].items():
            self.assertEqual(x["total"], sum(x[k] for k in d["labels"]), a)


class Generated47(unittest.TestCase):
    """생성물(실험 원본·전투 팩·자료 상태·기획자 엑셀·실행 보고서)은 생성기 출력과 같아야 한다(손 수정 금지)."""

    def test_planner_book_sheets_and_no_internal_keys(self):
        import re
        from growthsim.xlsx import read_book
        b = read_book((ROOT / "packs" / "workbook" / "heroes_kr_47_planner.xlsx").read_bytes())
        names = list(b.sheets)
        self.assertEqual(len(names), 16)
        self.assertEqual([n[:2] for n in names], [f"{i:02d}" for i in range(1, 17)])
        self.assertEqual((names[0], names[-1]), ("01 사용 안내", "16 데이터 검증 결과"))
        for n, sh in b.sheets.items():
            bad = [c.value for c in sh.cells.values() if isinstance(c.value, str) and re.search(r"\b(hk|n47)_[0-9a-f]{6}", c.value)]
            self.assertEqual(bad, [], n)

    def test_generated_outputs_match_generators(self):
        import contextlib
        import io
        from tools.heroes47 import build_econ as BE, report as RP
        wb = ROOT / "packs" / "workbook"
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            old = (BE.OUT, BE.COMBAT, BE.STATUS, BE.PLANNER, RP.SRC, RP.STATUS, RP.PLANNER, RP.OUT)
            try:
                BE.OUT, BE.COMBAT, BE.STATUS, BE.PLANNER = (td / BE.OUT.name, td / BE.COMBAT.name, td / BE.STATUS.name,
                                                            td / BE.PLANNER.name)
                RP.SRC, RP.STATUS, RP.PLANNER, RP.OUT = BE.OUT, BE.STATUS, BE.PLANNER, td / "report.md"
                with contextlib.redirect_stdout(io.StringIO()):
                    BE.main()
                    RP.main()
            finally:
                BE.OUT, BE.COMBAT, BE.STATUS, BE.PLANNER, RP.SRC, RP.STATUS, RP.PLANNER, RP.OUT = old
            for f in sorted(td.iterdir()):
                ref = ROOT / "docs" / "47-heroes-econ" / "report.md" if f.name == "report.md" else wb / f.name
                self.assertEqual(f.read_bytes(), ref.read_bytes(), f.name)
            self.assertEqual(len(list(td.iterdir())), 5)


if __name__ == "__main__":
    unittest.main()
