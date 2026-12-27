"""40차 A: 확률 실행과 성공 고정의 분리, 실행 식별(캐시 키) 판.

기대값은 제품 일괄 실행 경로(wbrun.run_sample·run_job)가 아니라 엔진을 직접 돌린 결과(GrowthSim)에서 얻는다.
결함: run_job이 확률 실행에도 success=False를 넘기고 run_sample이 `success is not None`으로 검사해 전승이 됐다."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from growthsim import wbrun as W
from growthsim.growth import GrowthSim
from growthsim.pack import variant_settings

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"
_C = {}


def pack():
    if "p" not in _C:
        r = W.compile_source(EXP.read_bytes())
        _C["p"], _C["sha"] = r["pack"], r["pack_sha"]
    return _C["p"]


def direct(p, cohort, order, seed, idx):
    """엔진 직접 실행(원본 확률). 일괄 실행과 독립된 기대 경로."""
    st = variant_settings(p, settle="fixed_point", choice_order=order)
    sim = GrowthSim(p, cohort, st, seed=seed, run_index=idx).run()
    fights = [e for e in sim.log if e[0] in p["contents"]]          # 회차 전환 표시(@cycle)는 전투가 아니다
    att = len(fights)
    suc = sum(1 for e in fights if e[1] is True)
    at = (sim.goal_result("G0").get("times") or {}).get("achieved")
    return {"att": att, "suc": suc, "G0": at[0] if at else None, "G0ok": bool(sim.goal_result("G0").get("achieved"))}


def summary(rec):
    return {"att": sum(rec["att"].values()), "suc": sum(rec["suc"].values()), "G0": rec["goals"]["G0"]["t"],
            "G0ok": rec["goals"]["G0"]["ok"]}


class ModeNormalize(unittest.TestCase):
    def test_false_and_none_are_probability(self):
        p = pack()
        exp = direct(p, "novice_25", "choice_first", 4101, 0)
        self.assertLess(exp["suc"], exp["att"], "직접 확률 실행에 실패가 있어야 시험이 의미 있다")
        for legacy in (False, None, "prob"):
            got = summary(W.run_sample(p, "novice_25", "choice_first", 4101, 0, legacy))
            self.assertEqual(got, exp, legacy)

    def test_fixed_is_all_success(self):
        got = W.run_sample(pack(), "novice_25", "choice_first", 4101, 0, "fixed")
        self.assertEqual(sum(got["att"].values()), sum(got["suc"].values()))
        self.assertGreater(sum(got["att"].values()), 0)

    def test_unknown_mode_is_error(self):
        for bad in ("fixd", "probability!", 3):
            with self.assertRaises(W.SourceError):
                W.run_mode(bad)
        with self.assertRaises(W.SourceError):
            W.spec_mode({"success": "always"})


class CycleEventsNotCombat(unittest.TestCase):
    def test_cycle_marks_excluded(self):
        p = pack()
        st = variant_settings(p, settle="fixed_point", choice_order="gear_first")
        sim = GrowthSim(p, "expert_50", st, seed=4101, run_index=0).run()
        marks = [e for e in sim.log if e[0] not in p["contents"]]
        self.assertTrue(marks, "회차 전환이 있는 표본이어야 한다")
        rec = W.sample_record(sim, p)
        self.assertFalse(set(rec["att"]) - set(p["contents"]), "회차 전환이 시도로 집계됐다")
        self.assertEqual(sum(rec["att"].values()), len(sim.log) - len(marks))


class ZeroMidFull(unittest.TestCase):
    """한 콘텐츠의 성공 확률을 0으로 바꾼 팩: 확률 실행은 실패해도 시간이 흐르고 첫 성공 보상이 없다. 성공 고정은 100%."""

    def test_zero_probability_content(self):
        p = copy.deepcopy(pack())
        rec0 = W.run_sample(p, "expert_50", "gear_first", 4101, 1, "prob")
        target = max(rec0["att"], key=lambda c: rec0["att"][c] if c in p["contents"] else -1)
        for pr in p["profiles"].values():
            if target in pr["success"]:
                pr["success"][target] = 0.0
        p["combat"]["min_rate"] = 0.0 if "min_rate" in p["combat"] else p["combat"].get("min_rate", 0.0)
        rec = W.run_sample(p, "expert_50", "gear_first", 4101, 1, "prob")
        exp = direct(p, "expert_50", "gear_first", 4101, 1)
        self.assertEqual(summary(rec), exp)
        fx = W.run_sample(p, "expert_50", "gear_first", 4101, 1, "fixed")
        self.assertEqual(fx["att"].get(target), fx["suc"].get(target))


class JobPaths(unittest.TestCase):
    def _job(self, workers, spec):
        p = pack()
        with tempfile.TemporaryDirectory() as d:
            cache = W.Cache(d)
            job = W.Job("j", "s", spec, len(W.expand_spec(spec)))
            W.run_job(job, p, _C["sha"], cache, workers)
            self.assertEqual(job.state, "done", job.error)
            recs = W.records(cache, _C["sha"], spec)
            # 재시작: 같은 폴더를 새 캐시로 다시 읽어도 같은 기록
            again = W.records(W.Cache(d), _C["sha"], spec)
            self.assertEqual(json.dumps(recs, sort_keys=True), json.dumps(again, sort_keys=True))
            return recs, job

    def test_sequential_and_parallel_match_direct(self):
        spec = {"cohorts": ["novice_25"], "orders": ["choice_first", "gear_first"], "seeds": [4101], "n": 3}
        seq, _ = self._job(1, spec)
        par, _ = self._job(2, dict(spec, n=21))      # 42명 > 40 → 병렬 경로
        p = pack()
        for recs in (seq, par[:6] if False else [x for x in par if x[0][3] < 3]):
            for (c, o, s, i), rec in recs:
                self.assertEqual(summary(rec), direct(p, c, o, s, i), (c, o, s, i))
        self.assertLess(sum(sum(r["suc"].values()) for _k, r in par), sum(sum(r["att"].values()) for _k, r in par))

    def test_old_engine_cache_not_reused(self):
        p = pack()
        spec = {"cohorts": ["novice_25"], "orders": ["choice_first"], "seeds": [4101], "n": 1}
        with tempfile.TemporaryDirectory() as d:
            cache = W.Cache(d)
            stale = W.run_sample(p, "novice_25", "choice_first", 4101, 0, "fixed")
            old_key = f"wbrun/2|{_C['sha']}|novice_25|choice_first|4101|0|prob"
            cache.add(_C["sha"], old_key, stale)
            job = W.Job("j", "s", spec, 1)
            W.run_job(job, p, _C["sha"], cache, 1)
            self.assertEqual(job.cached, 0, "이전 판(wbrun/2) 기록을 재사용했다")
            self.assertNotEqual(W.ENGINE, "wbrun/2")
            (_, rec), = W.records(cache, _C["sha"], spec)
            self.assertEqual(summary(rec), direct(p, "novice_25", "choice_first", 4101, 0))

    def test_run_key_separates_modes_and_settings(self):
        k = lambda m: W.plan_key(_C.get("sha") or "x", "novice_25", "gear_first", 4101, 0, m)
        pack()
        self.assertNotEqual(k("prob"), k("fixed"))
        self.assertEqual(k(False), k("prob"))
        self.assertIn(W.ENGINE, k("prob"))


if __name__ == "__main__":
    unittest.main()
