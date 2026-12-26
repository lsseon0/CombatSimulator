"""38차: 정책 → 계획 → 변경안 → 비교 → 승인 → 공유 무결성 (CLAUDE-38 §3 필수 사례).

각 테스트 이름에 사례 ID(A01 …)가 있다. 사례 등록부는 docs/38-policy-integrity/cases.json.
기대값은 지시서 §3·§4의 고정값이고, 실제값은 실행 폴더의 records.json.gz와 제출 스냅숏을 독립 도구(integrity_support)로 센다.
작은 실험은 시드당 10명, 매번 새 임시 저장소를 쓴다(운영 데이터·webdata를 쓰지 않음).
"""
import copy
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from growthsim.web import app as appmod
from growthsim.web.app import App, ApiError
from growthsim.web.review_api import ReviewError

try:
    from . import integrity_support as I
except ImportError:                                   # python -m unittest tests.test_policy_integrity 이외의 실행
    import integrity_support as I

SID = "last_light"
BOSS, WAGON, CHAIN, SIEVE, JETTY, REDOUBT, GATE = ("b_region", "x26_r2_wagon", "x26_r2_chain", "x26_r2_sieve",
                                                   "x26_r1_jetty", "x26_r2_redoubt", "s06_upper")
BK = "R/b_region/first|alloy_chip"
WK = "R/x26_r2_wagon/repeat|alloy_chip"
WO = "R/x26_r2_wagon/repeat|ore"
ERRS = (ReviewError, ApiError)
_TMP_ROOT = os.environ.get("GROWTHSIM_TEST_TMP") or None


def _status(e):
    return getattr(e, "status", None)


def _extra(e):
    return getattr(e, "extra", None) or {}


class Env:
    """임시 저장소 하나 = 앱 하나. start=True면 실행 큐를 돌린다."""

    def __init__(self, start=False, path=None, workers=2):
        self.tmp = None
        if path is None:
            self.tmp = tempfile.TemporaryDirectory(prefix="gs38-", dir=_TMP_ROOT)
            path = self.tmp.name
        self.path = Path(path)
        self.app = App(self.path, workers=workers)
        self.P = self.app.cpolicy
        if start:
            self.app.runner.start()

    def close(self):
        if self.tmp:
            self.tmp.cleanup()

    def wait(self, rid, timeout=900):
        t0 = time.time()
        while time.time() - t0 < timeout:
            s = self.app.store.status(rid)["status"]
            if s in ("done", "failed", "cancelled"):
                if s != "done":
                    raise AssertionError(f"실행 {rid} {s}: {self.app.store.status(rid).get('error')}")
                return
            time.sleep(0.5)
        raise AssertionError(f"실행 {rid} 시간 초과")

    def runs(self):
        root = Path(self.app.store.root) / "runs"
        return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []

    def drafts(self):
        return sorted(d["id"] for d in self.app.store.list_drafts(SID))

    def policy(self):
        ex = next(x for x in self.P.list_docs(SID) if x["example"])
        d = self.P.doc_payload(ex["id"], SID)["doc"]
        return self.P.save_doc({"study": SID, "id": ex["id"], "doc": d, "by": "기획A"})["doc"]["id"]

    def base(self):
        return copy.deepcopy(self.app.studies.get(SID)["baseline_pack"])


def _needs(g, item):
    """필요 성공 수(공통 판정). 예전 판(needs 없음)은 공개 값(줄의 growth.runs_current)으로 읽는다."""
    if "needs" in g:
        return g["needs"][item]
    ln = next((x for x in g["lines"] if x["item"] == item and x["when"] == "success" and x.get("growth")), None)
    gr = (ln or {}).get("growth") or {}
    return {"cumulative": [c.get(item, 0) for c in g["payout"]["current"]["cumulative"]], "successes": gr.get("runs_current"),
            "base_only": gr.get("runs_current"), "cost": gr.get("cost"), "state": None}


def _timepoint(ln):
    """시점 합계(같은 시점·같은 품목 모든 규칙). 예전 판은 규칙 값만 판정하므로 그 값을 그대로 읽는다."""
    return ln.get("timepoint") or {"current": ln["current"], "planned": ln["planned"], "status_current": ln["status"]}


def _rows(P, b):
    """지급표 행(CSV 공개 경로). 판정 열은 상태 이름."""
    import csv as _csv
    import io as _io
    t = P.export(b, "csv")
    t = t.decode("utf-8") if isinstance(t, bytes) else t
    return list(_csv.DictReader(_io.StringIO(t.lstrip("\ufeff"))))


def _compare(env, pid, qp, seed, **kw):
    body = {"study": SID, "policy": pid, "item": "alloy_chip", "T": 150, "seeds": [seed], "runs": 10,
            "cohorts": ["novice_25"], "candidates": [{"key": "P1", "label": qp.get("name") or "계획",
                                                      "qplan": qp["id"], "qplan_revision": qp["revision"]}]}
    body.update(kw)
    return env.P.compare(body)


# ====================================================================== A. 실행할 데이터 고정

class A_FrozenRun(unittest.TestCase):
    """A01·A02(재현): 1개 계획에서 만든 변경안만 0·9로 고친 뒤 원래 계획을 다시 비교 → 1개 계획이 돈다."""

    @classmethod
    def setUpClass(cls):
        cls.env = Env(start=True)
        cls.base = cls.env.base()

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def _edited(self, n):
        env = self.env
        pid = env.policy()
        q1 = env.P.save_qplan({"study": SID, "policy": pid, "quantities": {BOSS: {BK: 1}}, "name": "1개 계획"})
        dr = env.P.make_draft({"study": SID, "policy": pid, "qplan": q1["id"], "qplan_revision": q1["revision"]})
        dd = env.app.store.get_draft(dr["draft"])
        patch = copy.deepcopy(dd["patch"])
        patch["reward_rules"]["R/b_region/first"]["grant"]["alloy_chip"] = None if n == 0 else n
        env.app.store.save_draft(SID, dd["name"], patch, did=dd["id"])
        return pid, q1, dr["draft"], patch

    def _check(self, n, seed, exp, case=None):
        env = self.env
        pid, q1, did, edited = self._edited(n)
        q_after = env.P.get_qplan(q1["id"])
        r = _compare(env, pid, q1, seed)
        env.wait(r["run"])
        rd = env.app.store.run_dir(r["run"])
        recs = I.load_records(rd)
        got = I.alloy_tally(recs, "P1")
        base = I.alloy_tally(recs, "BASE")
        # 기대 팩: 고정 원본 복사본에서 키 하나만 1로(제품 함수 안 씀) — 실제 실행 스냅숏의 후보 팩과 같아야 한다
        pk = I.run_pack(rd, "P1")
        self.assertEqual(I.sha(pk), I.sha(I.expected_boss(self.base, 1)))
        self.assertEqual(I.sha(pk), I.SHA_ONE)
        self.assertEqual(I.sha(I.run_pack(rd, "BASE")), I.SHA_ORIGINAL)
        self.assertEqual((got["rule_q"], got["in"], got["out"], got["bal"], got["n"]), exp + (10,))
        self.assertEqual((base["rule_q"], base["in"], base["out"], base["bal"]), I.SMALL[(seed, 2)])
        I.emit(case, self.id(), "small_ledger", {"boss": exp[0], "in": exp[1], "out": exp[2], "bal": exp[3], "n": 10},
               {"boss": got["rule_q"], "in": got["in"], "out": got["out"], "bal": got["bal"], "n": got["n"]},
               seed=seed, plan=1, edited_draft_value=n, total_if_edited_draft_reused=n * 10, pack_sha=I.sha(pk),
               samples=got["samples"])
        # 고친 변경안 파일은 그대로 남고, 1개 후보는 따로
        self.assertEqual(env.app.store.get_draft(did)["patch"], edited)
        made = {c["key"]: c for c in r["candidates"]}
        self.assertNotEqual(made["P1"]["draft"], did)
        self.assertEqual(env.P.get_qplan(q1["id"])["quantities"], q_after["quantities"])     # 계획 자체는 그대로
        return got, made, rd

    def test_A01_draft_edited_to_zero_recompare_runs_one(self):
        """A01: 0으로 고친 변경안을 재사용하지 않는다. 시드 3101 → 초소장 10, 유입 34, 소비 28, 잔고 6."""
        self._check(0, 3101, I.SMALL[(3101, 1)], "A01")

    def test_A02_draft_edited_to_nine_recompare_runs_one(self):
        """A02: 9로 고친 변경안 → 시드 4101 → 10, 35, 30, 5. 변경 기록 2→1과 실제 개별 지급 10건(각 1개)이 맞다."""
        got, made, rd = self._check(9, 4101, I.SMALL[(4101, 1)], "A02")
        self.assertEqual([(c["from"], c["to"]) for c in made["P1"]["changed"]], [(2, 1)])
        self.assertEqual((got["rule_n"], sorted(set(got["rule_amounts"]))), (10, [1]))


class R_SmallTable(unittest.TestCase):
    """§4 작은 기준 시험 6행: 시드 3101·4101 × 최초 합금 2·1·0(각 10명, novice_25, 150분). 원장 표본별 독립 집계."""

    def test_REF_small_table_six_rows(self):
        env = Env(start=True)
        try:
            P = env.P
            pid = next(x["id"] for x in P.list_docs(SID) if x["example"])
            base = env.base()
            for seed in (3101, 4101):
                r = P.compare({"study": SID, "policy": pid, "item": "alloy_chip", "T": 150, "seeds": [seed], "runs": 10,
                               "cohorts": ["novice_25"],
                               "candidates": [{"key": "ONE", "label": "계획 1", "quantities": {BOSS: {BK: 1}}},
                                              {"key": "ZERO", "label": "계획 0", "quantities": {BOSS: {BK: 0}}}]})
                env.wait(r["run"])
                rd = env.app.store.run_dir(r["run"])
                recs = I.load_records(rd)
                for key, n, want_sha in (("BASE", 2, I.SHA_ORIGINAL), ("ONE", 1, I.SHA_ONE), ("ZERO", 0, I.SHA_ZERO)):
                    t = I.alloy_tally(recs, key)
                    pk = I.run_pack(rd, key)
                    self.assertEqual(I.sha(pk), want_sha, (seed, key))
                    self.assertEqual(I.sha(pk), I.sha(I.expected_boss(base, n)), (seed, key))
                    exp = I.SMALL[(seed, n)]
                    got = (t["rule_q"], t["in"], t["out"], t["bal"])
                    I.emit("REF-SMALL", self.id(), "small_table", dict(zip(("boss", "in", "out", "bal"), exp)),
                           dict(zip(("boss", "in", "out", "bal"), got)), seed=seed, plan=n, n=t["n"], pack_sha=I.sha(pk),
                           samples=t["samples"])
                    self.assertEqual((t["n"], t["open"]), (10, 0), (seed, key))
                    self.assertEqual(got, exp, (seed, key))
                    self.assertTrue(all(a == n for a in t["rule_amounts"]), (seed, key))     # 개별 거래량 = 1회분
        finally:
            env.close()


class A_Submit(unittest.TestCase):
    """A03·A04: 같은 요청 키의 중복 실행 방지, 검증 뒤 제출 전 변경, 빌드 불일치, 제출 시점 파일."""

    def setUp(self):
        self.env = Env(start=False)
        self.pid = self.env.policy()
        self.q1 = self.env.P.save_qplan({"study": SID, "policy": self.pid, "quantities": {BOSS: {BK: 1}}, "name": "1개"})

    def tearDown(self):
        self.env.close()

    def test_A03_same_request_key_one_run(self):
        """A03(보호): 빠른 두 번 클릭·응답 유실 재시도(같은 키) → 1실행. 새 요청은 새 실행. 같은 키 + 다른 수량 → 충돌."""
        env = self.env
        out, errs = [], []

        def click():
            try:
                out.append(_compare(env, self.pid, self.q1, 3101, request_key="k-1")["run"])
            except ERRS as e:
                errs.append(e)
        th = [threading.Thread(target=click) for _ in range(3)]
        [t.start() for t in th]
        [t.join() for t in th]
        again = _compare(env, self.pid, self.q1, 3101, request_key="k-1")["run"]   # 응답을 잃고 같은 키로 재시도
        self.assertEqual(errs, [])
        self.assertEqual(len(set(out + [again])), 1)
        self.assertEqual(len(env.runs()), 1)
        new = _compare(env, self.pid, self.q1, 3101, request_key="k-2")["run"]
        self.assertNotEqual(new, again)
        self.assertEqual(len(env.runs()), 2)
        with self.assertRaises(ERRS) as e:
            env.P.compare({"study": SID, "policy": self.pid, "item": "alloy_chip", "seeds": [3101], "runs": 10,
                           "cohorts": ["novice_25"], "request_key": "k-1",
                           "candidates": [{"key": "P1", "quantities": {BOSS: {BK: 0}}}]})
        self.assertEqual(_status(e.exception), 409)
        self.assertEqual(len(env.runs()), 2)

    def test_A04_change_after_validation_runs_frozen(self):
        """A04(보호): 검증 뒤·제출 전 변경안을 9로 바꿔도 고정된 1이 돈다."""
        env = self.env
        real = env.app.studies.load_candidate
        calls = []

        def sneaky(sid, patch, allow):
            res = real(sid, patch, allow)
            calls.append(1)
            for d in env.app.store.list_drafts(SID):          # 검증이 끝난 직후 다른 곳에서 변경안을 9로
                dd = env.app.store.get_draft(d["id"])
                p = copy.deepcopy(dd["patch"])
                if (p.get("reward_rules") or {}).get("R/b_region/first"):
                    p["reward_rules"]["R/b_region/first"]["grant"]["alloy_chip"] = 9
                    env.app.store.save_draft(SID, dd["name"], p, did=dd["id"])
            return res
        with mock.patch.object(env.app.studies, "load_candidate", side_effect=sneaky):
            r = _compare(env, self.pid, self.q1, 3101)
        self.assertTrue(calls)
        pk = I.run_pack(env.app.store.run_dir(r["run"]), "P1")
        rule = pk["reward_rules"]["R/b_region/first"]
        self.assertEqual(rule["grant"].get("alloy_chip"), 1)
        self.assertEqual(I.sha(pk), I.SHA_ONE)

    def test_A04_build_mismatch_zero_artifacts(self):
        """A04(보호): 만든 팩이 기대 해시와 다르면 0실행(대기열·완료·부분 산출물 없음)."""
        env = self.env
        real = appmod.build_packs
        submitted = []

        def bad(ls):
            packs = real(ls)
            for k, (lab, pk) in list(packs.items()):
                if k == "P1":
                    pk["reward_rules"]["R/b_region/first"]["grant"]["alloy_chip"] = 7
            return packs
        with mock.patch.object(appmod, "build_packs", side_effect=bad), \
                mock.patch.object(env.app.runner, "submit", side_effect=submitted.append):
            with self.assertRaises(ERRS) as e:
                _compare(env, self.pid, self.q1, 3101)
        self.assertEqual(_status(e.exception), 409)
        self.assertEqual((submitted, env.runs()), ([], []))

    def test_A04_all_files_exist_at_submit(self):
        """A04(보호): 제출 입구에서 spec·request·status·base_pack·content_policy 기록이 모두 있다."""
        env = self.env
        seen = {}

        def look(rid):
            d = env.app.store.run_dir(rid)
            seen.update({f: (d / f).exists() for f in ("spec.json", "request.json", "status.json", "base_pack.json",
                                                         "content_policy.json")})
        with mock.patch.object(env.app.runner, "submit", side_effect=look):
            _compare(env, self.pid, self.q1, 3101)
        self.assertEqual(seen, {k: True for k in seen})
        self.assertEqual(len(seen), 5)


class A05_SourceChanged(unittest.TestCase):
    """A05(재현): 광차 철광석 3인 변경안에서 합금 계획 저장 → 같은 변경안 ID의 철광석을 19로 → 확인 전 409, 0생성."""

    def setUp(self):
        self.env = Env(start=False)
        env = self.env
        self.pid = env.policy()
        base = env.base()
        # 기준 출처: 광차 철광석 3(원본과 같은 값) + 다른 줄 하나를 고친 저장 변경안
        patch = {"reward_rules": {"R/x26_r2_chain/repeat": {"grant": {"hanner": 2}}}}
        self.assertEqual(base["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["ore"], 3)
        self.src = env.app.store.save_draft(SID, "광차 철광석 3 기준", patch)["id"]
        self.qp = env.P.save_qplan({"study": SID, "policy": self.pid, "draft": self.src,
                                    "quantities": {WAGON: {WK: 2}}, "name": "합금 2"})
        p2 = copy.deepcopy(patch)
        p2["reward_rules"]["R/x26_r2_wagon/repeat"] = {"grant": {"ore": 19}}
        env.app.store.save_draft(SID, "광차 철광석 3 기준", p2, did=self.src)

    def tearDown(self):
        self.env.close()

    def _body(self, **kw):
        b = {"study": SID, "policy": self.pid, "draft": self.src, "item": "alloy_chip", "seeds": [3101], "runs": 10,
             "qplan": self.qp["id"], "qplan_revision": self.qp["revision"],
             "cohorts": ["novice_25"], "candidates": [{"key": "P1", "qplan": self.qp["id"],
                                                       "qplan_revision": self.qp["revision"]}]}
        b.update(kw)
        return b

    def test_A05_conflict_before_confirmation(self):
        env = self.env
        d0, r0 = env.drafts(), env.runs()
        for call in (env.P.compare, env.P.make_draft):
            with self.assertRaises(ERRS) as e:
                call(self._body())
            self.assertEqual(_status(e.exception), 409, call.__name__)
            x = _extra(e.exception)
            paths = {c.get("path") for c in x.get("changes") or []}
            self.assertTrue(any("x26_r2_wagon" in p and "ore" in p for p in paths), x)
            ch = next(c for c in x["changes"] if "x26_r2_wagon" in c["path"] and "ore" in c["path"])
            self.assertEqual((ch["from"], ch["to"]), (3, 19))
            self.assertEqual([o["id"] for o in x.get("options") or []], ["open_old", "copy_new", "cancel"])
        self.assertEqual((env.drafts(), env.runs()), (d0, r0))

    def test_A05_open_old_and_copy_new_are_separate(self):
        env = self.env
        with mock.patch.object(env.app.runner, "submit"):
            old = env.P.compare(self._body(resolve="open_old"))
            new = env.P.compare(self._body(resolve="copy_new"))
        po = I.run_pack(env.app.store.run_dir(old["run"]), "P1")
        pn = I.run_pack(env.app.store.run_dir(new["run"]), "P1")
        bo = I.run_pack(env.app.store.run_dir(old["run"]), "BASE")
        self.assertEqual(po["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["ore"], 3)
        self.assertEqual(bo["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["ore"], 3)
        self.assertEqual(pn["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["ore"], 19)
        for p in (po, pn):
            self.assertEqual(p["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["alloy_chip"], 2)
        self.assertEqual(env.P.get_qplan(self.qp["id"])["revision"], self.qp["revision"])   # 원래 계획은 그대로

    def test_A05_reject_other_policy_game_missing_revision(self):
        env = self.env
        other = env.policy()
        with self.assertRaises(ERRS):
            env.P.compare(self._body(policy=other, resolve="open_old"))
        with self.assertRaises(ERRS):
            env.P.compare(self._body(study="campaign", resolve="open_old"))
        b = self._body(resolve="open_old")
        b["candidates"][0]["qplan_revision"] = 99
        with self.assertRaises(ERRS):
            env.P.compare(b)
        self.assertEqual(env.runs(), [])


class A06_DeriveFromRun(unittest.TestCase):
    """A06(재현): 과거 실행의 기본이 아닌 후보(행동 성향)에서 새 비교를 파생 → 다시 실행. 원래 변경안은 나중에 고친다."""

    @classmethod
    def setUpClass(cls):
        cls.env = env = Env(start=True)
        cls.pid = env.policy()
        cls.draft = env.app.store.save_draft(SID, "광차 합금 3", {"reward_rules": {"R/x26_r2_wagon/repeat": {"grant": {"alloy_chip": 3}}}})["id"]
        st = env.app.create_run({"study": SID, "baseline": "BASE", "cohorts": ["novice_25", "expert_25"], "modes": ["linked"],
                                 "runs": 10, "seeds": [3101], "experiment_type": "linked_unlock", "records": True,
                                 "candidates": [{"key": "BASE", "label": "원본"},
                                                {"key": "X", "label": "광차 합금 3 · 행동", "draft": cls.draft, "style": "action"}]})
        cls.src = st["id"]
        env.wait(cls.src)
        cls.qp = env.P.save_qplan({"study": SID, "policy": cls.pid, "run": f"run:{cls.src}", "cand": "X",
                                   "quantities": {WAGON: {WK: 2}}, "name": "실행 X에서 합금 2"})
        cls.r = env.P.compare({"study": SID, "policy": cls.pid, "run": f"run:{cls.src}", "cand": "X", "item": "alloy_chip",
                               "candidates": [{"key": "P1", "qplan": cls.qp["id"], "qplan_revision": cls.qp["revision"]}]})
        # 파생 뒤 원래 변경안을 고쳐도 영향 없음
        env.app.store.save_draft(SID, "광차 합금 3", {"reward_rules": {"R/x26_r2_wagon/repeat": {"grant": {"alloy_chip": 8}}}},
                                 did=cls.draft)
        env.wait(cls.r["run"])
        cls.re = env.app.rerun(cls.r["run"])
        env.wait(cls.re["id"])

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def _req(self, rid):
        return json.loads((self.env.app.store.run_dir(rid) / "request.json").read_text(encoding="utf-8"))

    def _spec(self, rid):
        return json.loads((self.env.app.store.run_dir(rid) / "spec.json").read_text(encoding="utf-8"))

    def test_A06_inherits_request_and_settings(self):
        src, new = self._req(self.src), self._req(self.r["run"])
        for k in ("cohorts", "modes", "seeds", "runs"):
            self.assertEqual(new[k], src[k], k)
        spec = self._spec(self.r["run"])
        self.assertEqual(spec["settings"], self._spec(self.src)["settings"])
        for k in ("BASE", "P1"):
            self.assertEqual(((spec["candidates"][k].get("settings") or {}).get("style")), "action", k)
        rd = self.env.app.store.run_dir(self.r["run"])
        base_x = I.run_pack(self.env.app.store.run_dir(self.src), "X")
        self.assertEqual(I.sha(I.run_pack(rd, "BASE")), I.sha(base_x))
        p1 = I.run_pack(rd, "P1")
        self.assertEqual(p1["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["alloy_chip"], 2)
        snap = json.loads((rd / "content_policy.json").read_text(encoding="utf-8"))
        self.assertEqual(snap.get("policy"), self.pid)

    def test_A06_rerun_keeps_policy_record_and_parent(self):
        nd = self.env.app.store.run_dir(self.re["id"])
        self.assertNotEqual(self.re["id"], self.r["run"])
        self.assertEqual(self.re.get("rerun_of"), self.r["run"])
        snap = json.loads((nd / "content_policy.json").read_text(encoding="utf-8")) if (nd / "content_policy.json").exists() else {}
        self.assertEqual(snap.get("policy"), self.pid)
        self.assertEqual(snap.get("parent"), self.r["run"])

    def test_A06_rerun_ledgers_match(self):
        a = I.load_records(self.env.app.store.run_dir(self.r["run"]))
        b = I.load_records(self.env.app.store.run_dir(self.re["id"]))
        for k in ("BASE", "P1"):
            for coh in ("novice_25", "expert_25"):
                ca, cb = I.cells(a, k, cohorts=[coh]), I.cells(b, k, cohorts=[coh])
                self.assertEqual(sum(len(v) for v in ca.values()), 10)
                self.assertEqual([[r["ledger"] for r in v] for v in ca.values()],
                                 [[r["ledger"] for r in v] for v in cb.values()])


# ====================================================================== B. 화면 이동·편집 충돌(서버 쪽 보호)

class B_ServerGuards(unittest.TestCase):
    """B01·B03·B04·B05의 서버 쪽: 편집 중 팩의 BASE, 늦은 저장 409 뒤 0생성, 낡은 판 충돌, 오류 뒤 0생성."""

    def setUp(self):
        self.env = Env(start=False)
        self.pid = self.env.policy()

    def tearDown(self):
        self.env.close()

    def test_B01_editing_pack_base_and_candidate(self):
        """B01: 지도에서 저장 안 한 광차 합금 1→3·철광석 3→6 → 정책 보기 현행 3·권장 1·차이 +2, BASE 3 대 후보 2, 철광석 6 양쪽."""
        env = self.env
        base = env.base()
        ed = copy.deepcopy(base)
        ed["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"].update(alloy_chip=3, ore=6)
        g = env.P.guide({"study": SID, "policy": self.pid, "pack": ed, "content": WAGON})
        ln = next(x for x in g["lines"] if x["key"] == WK)
        self.assertEqual((ln["current"], I.get(ln, "criterion/min"), ln["deviation"]), (3, 1, 2))
        q = env.P.save_qplan({"study": SID, "policy": self.pid, "pack": ed, "quantities": {WAGON: {WK: 2}}})
        with mock.patch.object(env.app.runner, "submit"):
            r = env.P.compare({"study": SID, "policy": self.pid, "pack": ed, "item": "alloy_chip", "seeds": [3101], "runs": 10,
                               "cohorts": ["novice_25"], "candidates": [{"key": "P1", "qplan": q["id"], "qplan_revision": q["revision"]}]})
        rd = env.app.store.run_dir(r["run"])
        b, p = I.run_pack(rd, "BASE"), I.run_pack(rd, "P1")
        self.assertEqual((b["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["alloy_chip"],
                          p["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["alloy_chip"]), (3, 2))
        self.assertEqual((b["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["ore"],
                          p["reward_rules"]["R/x26_r2_wagon/repeat"]["grant"]["ore"]), (6, 6))
        self.assertEqual(env.base(), base)                 # 원본 1·3은 그대로

    def test_B03_stale_save_then_zero_followups(self):
        """B03: 같은 2개 계획을 A가 4로 저장, B가 3 입력 → B 저장 409 → 변경안·비교·확정 요청이 막힌다(서버도 낡은 판 거부)."""
        env = self.env
        q = env.P.save_qplan({"study": SID, "policy": self.pid, "quantities": {WAGON: {WK: 2}}, "name": "2개"})
        env.P.save_qplan({"study": SID, "policy": self.pid, "id": q["id"], "base_revision": 1, "quantities": {WAGON: {WK: 4}}})
        with self.assertRaises(ERRS) as e:
            env.P.save_qplan({"study": SID, "policy": self.pid, "id": q["id"], "base_revision": 1, "quantities": {WAGON: {WK: 3}}})
        self.assertEqual(_status(e.exception), 409)
        d0, r0 = env.drafts(), env.runs()
        # B 화면은 1판(2개)을 들고 있다: 그 판 번호로 변경안·비교를 부르면 서버가 최신이 아님을 알려 준다
        for call in (env.P.make_draft, env.P.compare):
            with self.assertRaises(ERRS) as e:
                call({"study": SID, "policy": self.pid, "qplan": q["id"], "qplan_revision": 1, "require_latest": True,
                      "seeds": [3101], "runs": 10, "cohorts": ["novice_25"],
                      "candidates": [{"key": "P1", "qplan": q["id"], "qplan_revision": 1, "require_latest": True}]})
            self.assertEqual(_status(e.exception), 409)
        self.assertEqual((env.drafts(), env.runs()), (d0, r0))
        self.assertEqual(env.P.get_qplan(q["id"])["quantities"], {WAGON: {WK: 4}})

    def test_B04_legacy_id_only_resolves_once(self):
        """B04·§2.2: ID만 주는 예전 호출도 서버 검사를 건너뛰지 못한다(다른 정책의 계획 → 거부)."""
        env = self.env
        other = env.policy()
        q = env.P.save_qplan({"study": SID, "policy": other, "quantities": {WAGON: {WK: 4}}})
        with self.assertRaises(ERRS):
            env.P.make_draft({"study": SID, "policy": self.pid, "qplan": q["id"]})
        self.assertEqual(env.drafts(), [])

    def test_B05_invalid_input_zero_created(self):
        """B05(보호): 잘못된 입력 직후 실행 → 0생성(부분 변경안 없음)."""
        env = self.env
        q = env.P.save_qplan({"study": SID, "policy": self.pid, "quantities": {WAGON: {WK: 4}}})
        with self.assertRaises(ERRS):
            env.P.compare({"study": SID, "policy": self.pid, "seeds": [3101], "runs": 10, "cohorts": ["novice_25"],
                           "candidates": [{"key": "P1", "qplan": q["id"], "qplan_revision": q["revision"]},
                                          {"key": "P2", "quantities": {WAGON: {WK: -1}}}]})
        self.assertEqual((env.drafts(), env.runs()), ([], []))


# ====================================================================== C. 확정·공유·성장 기준

class C_Bundle(unittest.TestCase):
    """C01·C02·C03·C04: 검토 묶음 고정, 확정 링크, 가져오기."""

    @classmethod
    def setUpClass(cls):
        cls.env = env = Env(start=True)
        cls.pid = env.policy()
        cls.q1 = env.P.save_qplan({"study": SID, "policy": cls.pid, "quantities": {BOSS: {BK: 1}}, "name": "초소장 합금 1"})
        r = _compare(env, cls.pid, cls.q1, 3101)
        env.wait(r["run"])
        cls.rid = r["run"]

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def _final(self, pid, q=None, run=None):
        P = self.env.P
        rev = P.doc_payload(pid, SID)["revision"]
        body = {"study": SID, "id": pid, "state": "review", "base_revision": rev, "by": "기획A"}
        if q:
            body.update(qplan=q["id"], qplan_revision=q["revision"])
        if run:
            body.update(run=run, cand="P1")
        r = P.set_state(body)
        f = P.set_state({"study": SID, "id": pid, "state": "final", "base_revision": r["revision"], "by": "리뷰B",
                         "bundle": (r.get("bundle") or {}).get("id")})
        return r, f

    def _exports(self, b):
        P = self.env.P
        out = {}
        for fmt in ("json", "csv", "html"):
            x = P.export(b, fmt)
            out[fmt] = json.loads(x) if fmt == "json" and isinstance(x, (str, bytes)) else x
        return out

    def test_C01_final_link_frozen(self):
        """C01(재현): 정책 1판 → 검토 2판 → 확정 3판, 그 뒤 계획 0개·이름 변경 → 확정 링크는 3판·1개·원래 이름·판정·실행."""
        env, P = self.env, self.env.P
        pid = env.policy()
        q = P.save_qplan({"study": SID, "policy": pid, "quantities": {BOSS: {BK: 1}}, "name": "초소장 합금 1"})
        r, f = self._final(pid, q, self.rid)
        self.assertEqual((r["revision"], f["revision"]), (2, 3))
        bid = (f.get("bundle") or r.get("bundle") or {}).get("id")
        P.save_qplan({"study": SID, "policy": pid, "id": q["id"], "base_revision": q["revision"],
                      "quantities": {BOSS: {BK: 0}}, "name": "나중 이름"})
        ex = self._exports({"study": SID, "policy": pid, "bundle": bid, "qplan": q["id"]})
        js = ex["json"]
        self.assertEqual(js.get("revision"), 3)
        self.assertEqual(I.get(js, "quantities/b_region/" + BK.replace("/", "∕")), None)   # 경로 안전 확인용
        self.assertEqual(js["quantities"][BOSS][BK], 1)
        self.assertEqual(I.get(js, "qplan/name"), "초소장 합금 1")
        self.assertEqual(I.get(js, "run/id"), self.rid)
        self.assertEqual(I.get(js, "run/cand"), "P1")
        self.assertEqual(I.get(js, "run/verified"), True)
        self.assertTrue(all(x["revision"] <= 3 for x in js["revisions"]))
        self.assertNotIn("나중 이름", json.dumps(js, ensure_ascii=False))
        rows = [l.split(",") for l in ex["csv"].lstrip("﻿").splitlines()]
        hdr = rows[0]
        boss = [r_ for r_ in rows[1:] if r_[0] == BOSS and r_[hdr.index("품목 ID")] == "alloy_chip"]
        self.assertEqual([r_[hdr.index("계획 수량")] for r_ in boss], ["1"])
        self.assertIn("3판", ex["html"])
        self.assertIn("초소장 합금 1", ex["html"])
        self.assertNotIn("나중 이름", ex["html"])
        self.assertIn(self.rid, ex["html"])
        I.emit("C01", self.id(), "export", {"boss_alloy_planned": 1, "revision": 3, "qplan_name": "초소장 합금 1"},
               {"boss_alloy_planned": js["quantities"][BOSS][BK], "revision": js["revision"], "qplan_name": I.get(js, "qplan/name")},
               files={"json": {"quantities": js["quantities"], "revision": js["revision"], "qplan": js.get("qplan"),
                               "rows": [x for x in js.get("rows", []) if x.get("content") == BOSS]},
                      "csv": ex["csv"]})

    def test_C01_policy_only_finalize_labelled(self):
        """C01: 정책만 확정 → 「수량 미포함」·「실행 미검증」, 최신 수량을 자동으로 붙이지 않는다."""
        env, P = self.env, self.env.P
        pid = env.policy()
        P.save_qplan({"study": SID, "policy": pid, "quantities": {BOSS: {BK: 0}}, "name": "나중 계획"})
        r, f = self._final(pid)
        bid = (f.get("bundle") or r.get("bundle") or {}).get("id")
        ex = self._exports({"study": SID, "policy": pid, "bundle": bid})
        self.assertIn("수량 미포함", ex["html"])
        self.assertIn("실행 미검증", ex["html"])
        self.assertEqual(ex["json"].get("quantities"), {})
        self.assertEqual(I.get(ex["json"], "labels"), ["수량 미포함", "실행 미검증"])

    def test_C02_round_trip_import_restart(self):
        """C02(재현): 확정 JSON → 빈 앱 미리보기(쓰기 0) → 가져오기 → 재시작 → 다시 내보내기. 1개·0개 계획 각각."""
        env, P = self.env, self.env.P
        for n in (1, 0):
            pid = env.policy()
            q = P.save_qplan({"study": SID, "policy": pid, "quantities": {BOSS: {BK: n}}, "name": f"초소장 합금 {n}"})
            r, f = self._final(pid, q, self.rid if n == 1 else None)
            bid = (f.get("bundle") or r.get("bundle") or {}).get("id")
            src = self._exports({"study": SID, "policy": pid, "bundle": bid})
            data = json.dumps(src["json"], ensure_ascii=False)
            fresh = Env(start=False)
            try:
                before = sorted(str(p.relative_to(fresh.path)) for p in fresh.path.rglob("*") if p.is_file())
                pre = fresh.P.import_doc({"study": SID, "data": data})
                after = sorted(str(p.relative_to(fresh.path)) for p in fresh.path.rglob("*") if p.is_file())
                self.assertTrue(pre["ok"], pre)
                self.assertEqual(before, after)                 # 미리보기는 쓰지 않는다
                ok = fresh.P.import_doc({"study": SID, "data": data, "confirm": True})
                again = Env(start=False, path=fresh.path)          # 서버 재시작
                nb = ok.get("bundle")
                self.assertTrue(nb and nb != bid)
                self.assertNotEqual(ok["saved"], pid)
                self.assertNotEqual(ok.get("qplan"), q["id"])
                re = {fmt: again.P.export({"study": SID, "bundle": nb}, fmt) for fmt in ("json", "csv")}
                rj = json.loads(re["json"]) if isinstance(re["json"], (str, bytes)) else re["json"]
                self.assertEqual(rj["quantities"], {BOSS: {BK: n}})
                self.assertEqual(rj["doc"]["review"]["state"], "draft")
                for k in ("types", "stages", "plans", "exceptions"):
                    self.assertEqual(rj["doc"][k], src["json"]["doc"][k], k)
                self.assertEqual(rj["criteria"], src["json"]["criteria"])
                self.assertEqual(rj["approvals"], src["json"]["approvals"])
                self.assertEqual(I.get(rj, "run/origin"), I.get(src["json"], "run/id") if n == 1 else None)
                self.assertEqual(I.get(rj, "run/readonly"), True if n == 1 else None)
                self.assertEqual(re["csv"], src["csv"])
            finally:
                fresh.close()

    def test_C03_reimport_legacy_forged_atomic(self):
        """C03(보호): 같은 ID 재가져오기·예전 quantities·모르는 규칙·위조 해시·두 번째 파일 실패·저장 중 재시작."""
        env, P = self.env, self.env.P
        pid = env.policy()
        q = P.save_qplan({"study": SID, "policy": pid, "quantities": {BOSS: {BK: 1}}, "name": "1개"})
        r, f = self._final(pid, q, self.rid)
        js = P.export({"study": SID, "policy": pid, "bundle": (f.get("bundle") or r.get("bundle") or {}).get("id")}, "json")
        js = json.loads(js) if isinstance(js, (str, bytes)) else js
        fresh = Env(start=False)
        try:
            data = json.dumps(js, ensure_ascii=False)
            a = fresh.P.import_doc({"study": SID, "data": data, "confirm": True})
            pre = fresh.P.import_doc({"study": SID, "data": data})
            self.assertTrue(any("이미" in c for c in pre["conflicts"]), pre)
            b = fresh.P.import_doc({"study": SID, "data": data, "confirm": True})
            self.assertNotEqual(a["saved"], b["saved"])
            self.assertEqual(fresh.P.get_doc(a["saved"], SID)[0]["title"], fresh.P.get_doc(b["saved"], SID)[0]["title"])
            # 예전 형식(37차 내보내기: quantities만): 계획으로 복원
            legacy = {k: js[k] for k in ("format", "doc", "pack")}
            legacy["quantities"] = {BOSS: {BK: 1}}
            c = fresh.P.import_doc({"study": SID, "data": json.dumps(legacy, ensure_ascii=False), "confirm": True})
            self.assertEqual(fresh.P.get_qplan(c["qplan"])["quantities"], {BOSS: {BK: 1}})
            self.assertIn("기록 없음", json.dumps(c.get("run_note") or "기록 없음", ensure_ascii=False))
            # 모르는 규칙·위조 해시: 미리 오류, 쓰기 0
            files0 = sorted(p.name for p in fresh.path.rglob("*.json"))
            bad = copy.deepcopy(js)
            bad["quantities"] = {BOSS: {"R/b_region/nope|alloy_chip": 1}}
            res = fresh.P.import_doc({"study": SID, "data": json.dumps(bad, ensure_ascii=False), "confirm": True})
            self.assertFalse(res["ok"])
            forged = copy.deepcopy(js)
            forged["doc"]["types"]["mission"]["goal"] = "몰래 바꾼 목표"
            res = fresh.P.import_doc({"study": SID, "data": json.dumps(forged, ensure_ascii=False), "confirm": True})
            self.assertFalse(res["ok"])
            self.assertTrue(any("해시" in e["message"] for e in res["errors"]), res)
            self.assertEqual(sorted(p.name for p in fresh.path.rglob("*.json")), files0)
            # 두 번째 파일에서 실패 → 아무것도 남지 않음
            from growthsim.web import policy_api as pa
            real, n = pa._write, []

            def fail_second(p, obj):
                n.append(p)
                if len(n) == 2:
                    raise OSError("디스크 오류(시험)")
                return real(p, obj)
            with mock.patch.object(pa, "_write", side_effect=fail_second):
                with self.assertRaises(Exception):
                    fresh.P.import_doc({"study": SID, "data": data, "confirm": True})
            self.assertEqual(sorted(p.name for p in fresh.path.rglob("*.json")), files0)
            # 저장 중 재시작: 준비만 된 묶음은 다음 시작에서 지워지고 반쯤 저장된 문서는 없다
            with mock.patch.object(pa.PolicyAPI, "_commit_stage", side_effect=SystemExit("중단(시험)")):
                with self.assertRaises(SystemExit):
                    fresh.P.import_doc({"study": SID, "data": data, "confirm": True})
            Env(start=False, path=fresh.path)
            self.assertEqual(sorted(p.name for p in fresh.path.rglob("*.json")), files0)
        finally:
            fresh.close()

    def test_C04_no_bad_final_or_active_exception(self):
        """C04(재현): 일반 저장으로 확정 주입 · 검토 중 수량 바꿔치기 후 승인 · 잘못된 승인 예외 가져오기 → 0건."""
        env, P = self.env, self.env.P
        pid = env.policy()
        d = P.doc_payload(pid, SID)["doc"]
        d["review"] = {**(d.get("review") or {}), "state": "final"}
        s = P.save_doc({"study": SID, "id": pid, "doc": d, "base_revision": 1, "reason": "확정 주입 시도"})
        self.assertNotEqual(s["doc"]["review"]["state"], "final")
        q = P.save_qplan({"study": SID, "policy": pid, "quantities": {BOSS: {BK: 1}}, "name": "1개"})
        rv_ = P.set_state({"study": SID, "id": pid, "state": "review", "base_revision": s["revision"], "by": "기획A",
                           "qplan": q["id"], "qplan_revision": q["revision"]})
        P.save_qplan({"study": SID, "policy": pid, "id": q["id"], "base_revision": q["revision"], "quantities": {BOSS: {BK: 0}}})
        with self.assertRaises(ERRS) as e:
            P.set_state({"study": SID, "id": pid, "state": "final", "base_revision": rv_["revision"], "by": "리뷰B",
                         "bundle": (rv_.get("bundle") or {}).get("id")})
        self.assertIn(_status(e.exception), (409, 400))
        self.assertNotEqual(P.doc_payload(pid, SID)["doc"]["review"]["state"], "final")
        base_doc = P.doc_payload(pid, SID)["doc"]
        for bad in ({"item": "no_such_item", "min": 0, "max": 2, "review_at": "2026-12-31"},
                    {"item": "alloy_chip", "min": 99, "max": 2, "review_at": "2026-12-31"},
                    {"item": "alloy_chip", "min": 0, "max": 2, "review_at": "2026-13-45"}):
            dd = copy.deepcopy(base_doc)
            dd["exceptions"] = [{"content": BOSS, "when": "first_success", "reason": "가져온 예외", "status": "approved", **bad}]
            dd["review"]["state"] = "final"
            res = P.import_doc({"study": SID, "data": json.dumps({"format": "content-policy/1", "doc": dd}, ensure_ascii=False),
                                "confirm": True})
            self.assertFalse(res["ok"], bad)
            self.assertTrue(res["errors"])
            self.assertIsNone(res["saved"])


class C05_Criteria(unittest.TestCase):
    """C05(재현)·C06(보호): 유형에 지정한 성장 기준(ID·판)을 쓰고 본문을 고정한다."""

    @classmethod
    def setUpClass(cls):
        cls.env = env = Env(start=True)
        R = env.app.review
        ex = R.doc_of("ex_first_gear", None, SID)[0]
        doc = copy.deepcopy(ex)
        doc.pop("id", None)
        doc["label"] = "사용자 첫 장비 기준"
        cls.crit = R.save({"study": SID, "doc": doc})["id"]
        cls.pid = env.policy()
        d = env.P.doc_payload(cls.pid, SID)["doc"]
        for t in d["types"].values():
            t["check"] = {"mode": "criteria", "criteria_id": cls.crit, "criteria_revision": 1}
        env.P.save_doc({"study": SID, "id": cls.pid, "doc": d, "base_revision": 1, "reason": "성장 기준 지정"})
        cls.q1 = env.P.save_qplan({"study": SID, "policy": cls.pid, "quantities": {BOSS: {BK: 1}}, "name": "1개"})
        r = _compare(env, cls.pid, cls.q1, 3101)
        env.wait(r["run"])
        cls.rid = r["run"]
        cls.before = env.P.compare_result({"run": cls.rid})
        doc2 = copy.deepcopy(R.doc_of(cls.crit, None, SID)[0])
        for m in doc2["metrics"]:
            if m["key"] == "craft":
                m["deadline_inclusive"] = 1
        R.save({"study": SID, "id": cls.crit, "doc": doc2})

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def _craft(self, res, k="BASE"):          # 실행의 기준 후보(BASE): 3101·10명 첫 장비 제작 10/10
        g = res["growth"]
        by = g.get("by_candidate") or {}
        m = {x["key"]: x for x in (by.get(k) or {}).get("metrics", [])}
        return (m["craft"]["achieved"], m["craft"]["n"]) if "craft" in m else None

    def test_C05_assigned_criteria_and_frozen_body(self):
        res = self.env.P.compare_result({"run": self.rid})
        self.assertEqual(I.get(res, "growth/criteria"), self.crit)
        self.assertEqual(I.get(res, "growth/criteria_revision"), 1)
        self.assertEqual(self._craft(self.before), (10, 10))
        self.assertEqual(self._craft(res), (10, 10))                  # 같은 입력 = 같은 결과
        re2 = self.env.P.compare_result({"run": self.rid, "criteria": self.crit, "criteria_revision": 2})
        self.assertEqual(self._craft(re2), (0, 10))                   # 명시한 2판 재판정만 0/10
        self.assertEqual(I.get(re2, "growth/criteria_revision"), 2)
        self.assertEqual(self._craft(self.env.P.compare_result({"run": self.rid})), (10, 10))

    def test_C06_per_type_criteria_manual_and_empty(self):
        """C06(보호): 유형마다 기준·판을 따로, 직접 검토는 자동 통과 없음, 0명·미관측·기준 없음 구분."""
        env, R = self.env, self.env.app.review
        ex = R.doc_of("ex_first_gear", None, SID)[0]
        d2 = copy.deepcopy(ex)
        d2.pop("id", None)
        d2["label"] = "숙련 경험자 기준(0명)"
        d2["population"] = {"cohorts": ["expert_50"], "subject": "first_character"}
        c0 = R.save({"study": SID, "doc": d2})["id"]
        pid = env.policy()
        d = env.P.doc_payload(pid, SID)["doc"]
        tids = list(d["types"])
        d["types"][tids[0]]["check"] = {"mode": "criteria", "criteria_id": self.crit, "criteria_revision": 1}
        d["types"][tids[1]]["check"] = {"mode": "criteria", "criteria_id": c0, "criteria_revision": 1}
        d["types"][tids[2]]["check"] = {"mode": "manual"}
        env.P.save_doc({"study": SID, "id": pid, "doc": d, "base_revision": 1, "reason": "유형별 기준"})
        q = env.P.save_qplan({"study": SID, "policy": pid, "quantities": {BOSS: {BK: 1}}, "name": "1개"})
        with mock.patch.object(env.app.runner, "submit"):
            r = _compare(env, pid, q, 3101)
        snap = env.P.run_policy(r["run"])
        bt = snap.get("type_checks") or {}
        self.assertEqual((I.get(bt, f"{tids[0]}/criteria_id"), I.get(bt, f"{tids[0]}/criteria_revision")), (self.crit, 1))
        self.assertEqual((I.get(bt, f"{tids[1]}/criteria_id"), I.get(bt, f"{tids[1]}/criteria_revision")), (c0, 1))
        self.assertEqual(I.get(bt, f"{tids[2]}/mode"), "manual")
        self.assertTrue(I.get(bt, f"{tids[0]}/body"))
        # 같은 실행 결과로 유형별 판정(이미 끝난 실행을 그 기록으로 다시 연다)
        res = env.P.compare_result({"run": self.rid, "policy": pid, "type_checks": bt})
        tc = res["growth"]["by_type"]
        self.assertEqual(tc[tids[0]]["state"], "판정")
        self.assertEqual(tc[tids[1]]["state"], "표본 없음")
        self.assertEqual(tc[tids[2]]["state"], "직접 검토")
        self.assertNotIn("passed", tc[tids[2]])
        self.assertEqual(tc[tids[3]]["state"], "직접 검토")


# ====================================================================== D. 재화 계산·회차 장부

class D_Judgement(unittest.TestCase):
    def setUp(self):
        self.env = Env(start=False)
        self.pid = self.env.policy()

    def tearDown(self):
        self.env.close()

    def _g(self, cid, **kw):
        return self.env.P.guide({"study": SID, "policy": self.pid, "content": cid, **kw})

    def test_D01_successes_needed_with_first_extra(self):
        """D01(재현): 계정 첫 성공 가능, 시작 재고 0 → 처음 세 번 누적·필요 성공 수·첫 추가 뒤 기본만."""
        cases = [(JETTY, "grip_leather", [2, 3, 4], 1, 2), (CHAIN, "ore", [3, 5, 7], 3, 4),
                 (SIEVE, "alloy_chip", [2, 3, 4], 1, 2), (REDOUBT, "hanner", [3, 4, 5], 3, 5)]
        for cid, item, cum, need, base_only in cases:
            g = self._g(cid)
            nd = _needs(g, item)
            self.assertEqual(nd["cumulative"][:3], cum, cid)
            self.assertEqual(nd["successes"], need, cid)
            self.assertEqual(nd["base_only"], base_only, cid)
            self.assertEqual(nd["successes"], I.runs_needed(cum, nd["cost"]), cid)

    def test_D02_zero_fail_stock_gate_blueprint_unknown(self):
        """D02(보호): 0회·실패 추가 0, 재고 충분 = 0회, 수문장 결투 ap 3/0/1, 설계도 중복 0, 별도 수령 자동 합산 없음, 모름 ≠ 0."""
        g = self._g(GATE)
        pay = g["payout"]["current"]
        self.assertEqual((pay["first"].get("ap", 0), pay["repeat"].get("ap", 0), pay["next_cycle_first"].get("ap", 0)), (3, 0, 1))
        self.assertEqual(pay["fail"], {})
        b = self._g(BOSS, owned=["bp_t1"])
        self.assertEqual(b["payout"]["current"]["first_items"], [])
        self.assertTrue(all(ln["item"] != "claim" for ln in b["lines"]))
        nd = _needs(self._g(CHAIN, stock={"ore": 7}), "ore")
        self.assertEqual(nd["successes"], 0)
        unk = _needs(self._g(CHAIN, stock={"ore": None}), "ore")
        self.assertIsNone(unk["successes"])
        self.assertEqual(unk["state"], "조건 확인 필요")

    def test_D03_timepoint_total_vs_rule_part(self):
        """D03(재현): 같은 광차 성공 시점에 합금 +3 규칙 추가, 원래 1을 0으로 → 시점 합계 4→3, 규칙 1→0, 기준 1이면 둘 다 초과."""
        env = self.env
        ed = env.base()
        ed["reward_rules"]["R/x26_r2_wagon/bonus"] = {"content": WAGON, "when": "success", "grant": {"alloy_chip": 3}}
        g = self._g(WAGON, pack=ed, quantities={WAGON: {WK: 0}})
        ln = next(x for x in g["lines"] if x["key"] == WK)
        self.assertEqual((ln["current"], ln["planned"]), (1, 0))
        tp = _timepoint(ln)
        self.assertEqual((tp["current"], tp["planned"]), (4, 3))
        self.assertEqual((tp["status_current"], ln["status"]), ("above", "above"))
        self.assertEqual([c["rule"] for c in g["changed"]], ["R/x26_r2_wagon/repeat"])
        # 같은 순위의 기준 둘 → 대상 고를 때까지 보류
        d = env.P.doc_payload(self.pid, SID)["doc"]
        pl = copy.deepcopy(next(p for p in d["plans"] if WAGON in p["contents"]))
        pl["id"] = pl["id"] + "_dup"
        pl["lines"][0]["min"], pl["lines"][0]["max"] = 2, 2
        d["plans"].append(pl)
        env.P.save_doc({"study": SID, "id": self.pid, "doc": d, "base_revision": 1, "reason": "중복 기준"})
        g2 = self._g(WAGON)
        ln2 = next(x for x in g2["lines"] if x["key"] == WK)
        self.assertEqual(ln2["status"], "hold")

    def test_D04_forbid_wins(self):
        """D04(재현): 전역 철광석 금지 + 콘텐츠 허용 1–5 → 현행 3 위반, 계획 0이면 해소. 예외도 금지를 넘지 못한다."""
        env = self.env
        d = env.P.doc_payload(self.pid, SID)["doc"]
        d["forbid"] = [{"item": "ore", "when": "success"}]
        d["content_rules"] = [{"content": WAGON, "item": "ore", "when": "success", "min": 1, "max": 5}]
        d["exceptions"] = [{"content": WAGON, "item": "ore", "when": "success", "min": 0, "max": 9, "status": "approved",
                            "reason": "예외 시도", "review_at": "2099-01-01"}]
        env.P.save_doc({"study": SID, "id": self.pid, "doc": d, "base_revision": 1, "reason": "금지"})
        ln = next(x for x in self._g(WAGON)["lines"] if x["key"] == WO)
        self.assertEqual((ln["current"], ln["status"]), (3, "forbidden_hit"))
        ln0 = next(x for x in self._g(WAGON, quantities={WAGON: {WO: 0}})["lines"] if x["key"] == WO)
        self.assertEqual((ln0["planned"], ln0["status"]), (0, "in"))
        # 계획 줄이 없는 금지 품목 3(사슬 철광석): 계획 0이면 해소
        ck = "R/x26_r2_chain/repeat|ore"
        lc = next(x for x in self._g(CHAIN)["lines"] if x["key"] == ck)
        self.assertEqual((lc["current"], lc["status"]), (2, "forbidden_hit"))
        lc0 = next(x for x in self._g(CHAIN, quantities={CHAIN: {ck: 0}})["lines"] if x["key"] == ck)
        self.assertEqual(lc0["status"], "in")

    def test_D05_exception_date_inclusive(self):
        """D05(재현): 초소장 첫 합금 2, 원래 기준 0–1, 승인 예외 0–2(재검토일). 전날·당일 허용, 다음날 1 초과. 화면 모두 일치."""
        env, P = self.env, self.env.P
        d = P.doc_payload(self.pid, SID)["doc"]
        d["exceptions"] = [{"content": BOSS, "item": "alloy_chip", "when": "first_success", "min": 0, "max": 2,
                            "status": "approved", "reason": "첫 장비 전 보너스", "review_at": "2026-12-14"}]
        P.save_doc({"study": SID, "id": self.pid, "doc": d, "base_revision": 1, "reason": "예외"})
        for day, exp in (("2026-12-13", ("in", 0)), ("2026-12-14", ("in", 0)), ("2026-12-15", ("above", 1))):
            with mock.patch.object(P, "now", return_value=f"{day}T10:00:00+09:00"):
                g = self._g(BOSS)
                ln = next(x for x in g["lines"] if x["key"] == BK)
                ov = P.overview({"study": SID, "policy": self.pid})
                rows = [r for r in _rows(P, {"study": SID, "policy": self.pid})
                        if r["콘텐츠 ID"] == BOSS and r["품목 ID"] == "alloy_chip"] or [{}]
                out = [r for r in ov["out_of_range"] if r["content"] == BOSS]
                self.assertEqual((ln["status"], ln["deviation"]), exp, day)
                self.assertEqual(len(out), 1 if exp[0] == "above" else 0, day)
                self.assertEqual(rows[0].get("판정"), {"in": "권장 범위 안", "above": "권장보다 많음"}[exp[0]], day)
                self.assertEqual(I.get(ln, "criterion/original/max"), 1)
                self.assertEqual(g.get("today"), day)
        # 날짜 없이 판정하지 않는다(9999로 보지 않음)
        from growthsim import content_policy as cpm
        doc = cpm.validate(P.get_doc(self.pid, SID)[0], env.base())
        g = cpm.guide(doc, env.base(), BOSS, None, None)
        ln = next(x for x in g["lines"] if x["key"] == BK)
        self.assertEqual(ln["status"], "above")

    def test_D06_archive_stage_and_unlink(self):
        """D06(재현): 첫 장비 r2 단계 보관 → 그 단계 계획 비활성, 복원하면 연결 유지. 광차 연결 해제 → 미연결, 다른 계획 그대로."""
        env, P = self.env, self.env.P
        d = P.doc_payload(self.pid, SID)["doc"]
        sid_ = next(p["stage"] for p in d["plans"] if WAGON in p["contents"])
        others = sorted(p["id"] for p in d["plans"] if p["stage"] != sid_)
        d["stages"][sid_]["archived"] = True
        s = P.save_doc({"study": SID, "id": self.pid, "doc": d, "base_revision": 1, "reason": "단계 보관"})
        g = self._g(WAGON)
        self.assertEqual(g["plans"], [])
        self.assertIsNone(g["stage"])
        ov = P.overview({"study": SID, "policy": self.pid})
        self.assertNotIn(WAGON, [c for t in ov["types_list"] for c in t["contents"] if t.get("from_plans")])
        self.assertIn(WAGON, ov["inactive_contents"])
        d = s["doc"]
        d["stages"][sid_]["archived"] = False
        s = P.save_doc({"study": SID, "id": self.pid, "doc": d, "base_revision": s["revision"], "reason": "복원"})
        g = self._g(WAGON)
        self.assertTrue(g["plans"])
        d = s["doc"]
        for p in d["plans"]:
            if WAGON in p["contents"]:
                p["contents"].remove(WAGON)
        d["content_types"] = {**(d.get("content_types") or {}), WAGON: None}
        P.save_doc({"study": SID, "id": self.pid, "doc": d, "base_revision": s["revision"], "reason": "연결 해제"})
        g = self._g(WAGON)
        self.assertFalse(g["linked"])
        self.assertEqual(g["link_action"], "연결")
        self.assertEqual(sorted(p["id"] for p in P.doc_payload(self.pid, SID)["doc"]["plans"] if p["stage"] != sid_), others)


class D_Ledger(unittest.TestCase):
    """D07·D08(재현): 회차 2 진입 기초·소비·잔고, 집단 선택과 분모."""

    @classmethod
    def setUpClass(cls):
        cls.env = env = Env(start=True)
        cls.pid = env.policy()
        cls.q1 = env.P.save_qplan({"study": SID, "policy": cls.pid, "quantities": {BOSS: {BK: 1}}, "name": "1개"})
        r = _compare(env, cls.pid, cls.q1, 3101, cohorts=["novice_25", "expert_25"])
        env.wait(r["run"])
        cls.rid = r["run"]
        cls.recs = I.load_records(env.app.store.run_dir(cls.rid))

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def test_D07_cycle2_opening(self):
        """D07: 3101 BASE 10명 회차 2(0분) 골드: 평균 기초 39.3, 소비 12.1, 잔고 27.2. 표본 0은 38/4/34."""
        res = self.env.P.compare_result({"run": self.rid, "item": "hanner", "cohort": "novice_25"})
        c = res["candidates"]["BASE"]["supply"]["cycle"]["2"]
        ind = I.cycle_open(self.recs, "BASE", "hanner", cohorts=["novice_25"])
        self.assertEqual(len(ind), 10)
        self.assertEqual((round(c["open_mean"], 1), round(c["out_mean"], 1), round(c["bal_mean"], 1)), (39.3, 12.1, 27.2))
        self.assertEqual((c["samples"][0]["open"], c["samples"][0]["out"], c["samples"][0]["bal"]), (38, 4, 34))
        self.assertEqual([(x["open"], x["out"], x["bal"]) for x in c["samples"]], [(x["open"], x["out"], x["bal"]) for x in ind])
        self.assertEqual(c["entered"], 10)
        I.emit("D07", self.id(), "cycle_open", {"open_mean": 39.3, "out_mean": 12.1, "bal_mean": 27.2, "sample0": [38, 4, 34], "n": 10},
               {"open_mean": round(c["open_mean"], 1), "out_mean": round(c["out_mean"], 1), "bal_mean": round(c["bal_mean"], 1),
                "sample0": [c["samples"][0]["open"], c["samples"][0]["out"], c["samples"][0]["bal"]], "n": len(ind)},
               item="hanner", cycle="2", samples=ind)

    def test_D08_cohort_selection_and_denominators(self):
        """D08: 초보·숙련 각 10명, 그다음 전체. T=150·99999. 공급·성장 분모가 선택과 같고, 기한까지 관측 수를 보인다."""
        P = self.env.P
        for coh, n in (("novice_25", 10), ("expert_25", 10), ("all", 20)):
            for T in (150, 99999):
                res = P.compare_result({"run": self.rid, "item": "alloy_chip", "cohort": coh, "T": T})
                sup = res["candidates"]["P1"]["supply"]
                tally = I.alloy_tally(self.recs, "P1", T=T, cohorts=None if coh == "all" else [coh])
                self.assertEqual((sup["n"], sup["in_total"], sup["out_total"]), (n, tally["in"], tally["out"]), (coh, T))
                self.assertEqual(res["selection"]["cohorts"], ["novice_25", "expert_25"] if coh == "all" else [coh])
                gm = {m["key"]: m for m in res["growth"]["by_candidate"]["P1"]["metrics"]}
                self.assertEqual(gm["craft"]["n"], n, (coh, T))
                self.assertIn("observed", sup)
        res = P.compare_result({"run": self.rid, "item": "alloy_chip", "cohort": "novice_50"})
        self.assertEqual(res["candidates"]["P1"]["supply"]["state"], "보류")


# ====================================================================== E. 기획자 편의성(서버 쪽)

class E_Server(unittest.TestCase):
    def setUp(self):
        self.env = Env(start=False)

    def tearDown(self):
        self.env.close()

    def test_E01_first_policy_for_empty_game(self):
        """E01(재현): 정책 없는 캠페인 게임 → 「첫 정책 만들기」 템플릿 → 저장 → 다시 열기. 다른 게임 문서 노출 0."""
        P = self.env.P
        self.env.policy()                                     # last_light 문서 하나
        self.assertEqual(P.list_docs("campaign"), [])
        t = P.blank_doc("campaign") if hasattr(P, "blank_doc") else {   # 예전 판: 화면의 빈 문서와 같은 최소 형식
            "format": "content-policy/1", "title": "첫 정책", "version": "0.1",
            "types": {"t1": {"name": "첫 유형", "goal": "", "guide": "", "avoid": "", "metric": "", "target": "",
                             "check": {"mode": "manual"}}},
            "stages": {}, "plans": [], "review": {"state": "draft"}}
        self.assertEqual(t["review"]["state"], "draft")
        tid = next(iter(t["types"]))
        t["types"][tid]["goal"] = "첫 유형 목표"
        s = P.save_doc({"study": "campaign", "doc": t, "reason": "첫 정책"})
        ids = [x["id"] for x in P.list_docs("campaign")]
        self.assertEqual(ids, [s["doc"]["id"]])
        self.assertEqual(P.doc_payload(s["doc"]["id"], "campaign")["doc"]["types"][tid]["goal"], "첫 유형 목표")
        self.assertTrue(all(x["id"] != s["doc"]["id"] for x in P.list_docs(SID)))
        with self.assertRaises(ERRS):
            P.doc_payload(s["doc"]["id"], SID)

    def test_E03_validation_and_hash_stability(self):
        """E03(보호): 정책만 고치면 출처·지급 해시 그대로. 음수·소수·최소>최대·빈칸·0. 예시는 읽기 전용."""
        env, P = self.env, self.env.P
        pid = env.policy()
        before = P.guide({"study": SID, "policy": pid, "content": WAGON})
        rows0 = _rows(P, {"study": SID, "policy": pid})
        d = P.doc_payload(pid, SID)["doc"]
        tid = next(iter(d["types"]))
        d["types"][tid]["goal"] = "새 목표"
        d["types"][tid]["guide"] = "새 방향"
        pl = copy.deepcopy(d["plans"][0])
        pl["id"] = "copied_stage_plan"
        d["plans"].append(pl)
        s = P.save_doc({"study": SID, "id": pid, "doc": d, "base_revision": 1, "reason": "정책만 수정"})
        after = P.guide({"study": SID, "policy": pid, "content": WAGON})
        self.assertEqual(after["source"]["sha256"], before["source"]["sha256"])
        rows1 = _rows(P, {"study": SID, "policy": pid})
        self.assertEqual([(r["콘텐츠 ID"], r["지급 규칙 ID"], r["품목 ID"], r["현행"]) for r in rows1],
                         [(r["콘텐츠 ID"], r["지급 규칙 ID"], r["품목 ID"], r["현행"]) for r in rows0])
        for bad in (-1, 1.5):
            dd = copy.deepcopy(s["doc"])
            dd["plans"][0]["lines"][0]["min"] = bad
            with self.assertRaises(ERRS):
                P.save_doc({"study": SID, "id": pid, "doc": dd, "base_revision": s["revision"], "reason": "잘못"})
        dd = copy.deepcopy(s["doc"])
        dd["plans"][0]["lines"][0].update(min=5, max=1)
        with self.assertRaises(ERRS):
            P.save_doc({"study": SID, "id": pid, "doc": dd, "base_revision": s["revision"], "reason": "잘못"})
        q = P.save_qplan({"study": SID, "policy": pid, "quantities": {WAGON: {WK: "", WO: 0}}})
        self.assertEqual(q["quantities"], {WAGON: {WO: 0}})
        for bad in (-1, 1.5, "2"):
            with self.assertRaises(ERRS):
                P.save_qplan({"study": SID, "policy": pid, "quantities": {WAGON: {WK: bad}}})
        ex = next(x for x in P.list_docs(SID) if x["example"])
        self.assertTrue(P.doc_payload(ex["id"], SID)["readonly"])
        c = P.save_doc({"study": SID, "id": ex["id"], "doc": P.doc_payload(ex["id"], SID)["doc"]})
        self.assertNotEqual(c["doc"]["id"], ex["id"])


# ====================================================================== F. 업무 전체(서버 쪽)

class F03_OtherItems(unittest.TestCase):
    """F03(보호): 철광석·골드·임시 콘텐츠 ID로 같은 작업 → 합치지 않은 변경 누출 없음, 되돌리면 원래 해시·지급."""

    def setUp(self):
        self.env = Env(start=False)
        self.pid = self.env.policy()

    def tearDown(self):
        self.env.close()

    def test_F03_ore_gold_temp_content_and_revert(self):
        env, P = self.env, self.env.P
        base = env.base()
        ck, rk = "R/x26_r2_chain/repeat|ore", "R/x26_r2_redoubt/repeat|hanner"
        q = P.save_qplan({"study": SID, "policy": self.pid, "quantities": {CHAIN: {ck: 4}, REDOUBT: {rk: 2}}})
        dr = P.make_draft({"study": SID, "policy": self.pid, "qplan": q["id"], "qplan_revision": q["revision"]})
        pk = I.merge(base, env.app.store.get_draft(dr["draft"])["patch"])
        exp = copy.deepcopy(base)
        exp["reward_rules"]["R/x26_r2_chain/repeat"]["grant"]["ore"] = 4
        exp["reward_rules"]["R/x26_r2_redoubt/repeat"]["grant"]["hanner"] = 2
        self.assertEqual(I.leaf_diff(exp, pk), [])
        # 임시 콘텐츠 ID: 변경안 출처에만 있는 콘텐츠
        tmp = copy.deepcopy(base)
        tmp["contents"]["tmp_probe_x"] = copy.deepcopy(tmp["contents"][WAGON]) | {"name": "임시 확인 콘텐츠"}
        tmp["reward_rules"]["R/tmp_probe_x/repeat"] = {"content": "tmp_probe_x", "when": "success", "grant": {"ore": 1}}
        g = P.guide({"study": SID, "policy": self.pid, "pack": tmp, "content": "tmp_probe_x"})
        self.assertEqual(next(x for x in g["lines"] if x["item"] == "ore")["current"], 1)
        # 원래 값으로 되돌림 → 바뀌는 지급 없음, 무관한 칸 그대로
        q2 = P.save_qplan({"study": SID, "policy": self.pid, "id": q["id"], "base_revision": q["revision"],
                           "quantities": {CHAIN: {ck: 2}, REDOUBT: {rk: 1}}})
        with self.assertRaises(ERRS):
            P.make_draft({"study": SID, "policy": self.pid, "qplan": q2["id"], "qplan_revision": q2["revision"]})
        self.assertEqual(I.sha(env.base()), I.SHA_ORIGINAL)


class F02_Standard(unittest.TestCase):
    """F02(보호): 표준 3안(시드 4101–4103 × 100, ex_first_gear) 전체 재실행 — tools/content_policy_sim.py와 같은 경로."""

    def test_F02_standard_three_plans(self):
        env = Env(start=True, workers=3)
        try:
            P = env.P
            pid = next(x["id"] for x in P.list_docs(SID) if x["example"])
            r = P.compare({"study": SID, "policy": pid, "item": "alloy_chip", "T": 150, "seeds": [4101, 4102, 4103],
                           "runs": 100, "cohorts": ["novice_25"],
                           "candidates": [{"key": "ONE", "label": "계획 1", "quantities": {BOSS: {BK: 1}}},
                                          {"key": "A", "label": "계획 0", "quantities": {BOSS: {BK: 0}}}]})
            env.wait(r["run"], timeout=3600)
            res = P.compare_result({"run": r["run"]})
            rd = env.app.store.run_dir(r["run"])
            recs = I.load_records(rd)
            g = res["growth"]["by_candidate"]
            base = env.base()
            for key, n in (("BASE", 2), ("ONE", 1), ("A", 0)):
                exp = I.STANDARD[n]
                m = {x["key"]: x for x in g[key]["metrics"]}
                s = res["candidates"][key]["supply"]
                t = I.alloy_tally(recs, key)
                self.assertEqual(I.sha(I.run_pack(rd, key)), I.sha(I.expected_boss(base, n)))
                got = dict(craft=m["craft"]["achieved"], mastery=m["mastery"]["achieved"], median=m["pace"]["value"],
                           same=round(m["same"]["value"] * 100, 1), boss=s["by_source"].get(BOSS, 0),
                           sieve=s["by_source"].get(SIEVE, 0), inflow=s["in_total"], out=s["out_total"], bal=s["balance"],
                           short=(m["mastery"].get("short_currencies") or {}).get("alloy_chip", 0))
                I.emit("F02", self.id(), "standard_table", exp, got, plan=n, cand=key, boss_samples=[x["rule"] for x in t["samples"]],
                       tally={k: t[k] for k in ("rule_q", "in", "out", "bal", "n")})
                self.assertEqual(got, exp, key)
                self.assertEqual((t["rule_q"], t["in"], t["out"], t["bal"]), (exp["boss"], exp["inflow"], exp["out"], exp["bal"]))
                # 다른 보상(ap 1, bp_t1)은 그대로
                rule = I.run_pack(rd, key)["reward_rules"]["R/b_region/first"]
                self.assertEqual((rule["grant"].get("ap"), rule.get("items")), (1, ["bp_t1"]))
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()
