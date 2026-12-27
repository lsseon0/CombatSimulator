"""48차 첫 회차 본 실행: 표본을 25명씩 나눠 실행·저장하고, 저장된 표본을 기준표로 평가해 합친다.

- 표본 키 = (행동 해시, 플레이 유형, 조작 순서, 시드, 전역 표본 번호). 어떤 크기로 나눠 돌려도 같은 키면 같은 기록이다.
- 행동 해시 = 실행 팩에서 평가에만 쓰는 부분(성장 기준·제목)을 뺀 해시. 기준표만 고치면 저장된 표본을 다시 쓰고, 지급·비용·행동·
  입장 조건이 바뀌면 해시가 달라져 다시 실행한다. 행동 목표 표가 따로 없는 원본은 기준이 곧 행동이라 기준도 해시에 들어간다.
- 분위수는 표본별 값을 모두 모은 뒤 한 번만 센다(묶음별 분위수를 평균 내지 않는다).
- 비교안은 같은 (시드, 표본 번호)끼리 짝짓고, 거래가 처음 갈라진 시각을 함께 적는다.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import signal
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from . import econ as E
from . import tempo as T
from . import wbrun as W

SHARD = 25
MAIN = 1000                       # 본 실행으로 부르는 최소 표본(그보다 적으면 「미리보기」)
MAX_SAMPLES = 20000               # 조건 × 유형 하나의 표본 상한
EVAL_ONLY = ("goals",)            # 행동 목표가 따로 있는 팩에서 평가에만 쓰는 부분
STREAMS = ("거래가 처음 갈라지기 전까지는 두 조건의 모든 거래·추첨·강화 판정이 같다. 갈라진 뒤에는 난수 흐름(강화 판정 · 확률 지급 · 지급 추첨 · "
           "상자 개봉)이 서로 독립이고, 흐름마다 n번째 뽑기가 같은 난수다. 그래서 뽑는 순서·대상이 바뀐 흐름은 그때부터 짝이 유지되지 않는다")


class Cancelled(Exception):
    pass


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def behaviour(pack):
    """행동(플레이·재화 흐름)을 정하는 부분만의 해시."""
    p = {k: v for k, v in pack.items() if k not in ("pack", "provenance")}
    if pack["policies"].get("play_goals") is not None:
        p = {k: v for k, v in p.items() if k not in EVAL_ONLY}
    if pack["policies"].get("simulation_days"):          # 일수 실행: 유형마다 하루 접속 분 × 일수로 끝난다(전체 분은 화면 가로축용)
        p["policies"] = {k: v for k, v in pack["policies"].items() if k != "simulation_minutes"}
    plans = p["policies"].get("alt_plans")
    if plans:                                            # 52차: 켠 강화 방식 하나만 행동에 든다. 표에 방식을 더해도 끈 조건의 표본은 그대로다
        used = p["policies"].get("alt_plan")
        p["policies"] = {**p["policies"], "alt_plans": {k: v for k, v in plans.items() if k == used}}
    return sha({"engine": W.ENGINE, "settle": W.SETTLE, "pack": p})[:20]


# ---------------------------------------------------------------- 저장(표본 묶음)
def _dir(root, bkey, cohort, order, seed):
    return Path(root) / bkey / hashlib.sha256(f"{cohort}|{order}|{seed}".encode()).hexdigest()[:12]


def write_gz(path, doc):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=5) as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(path)


def read_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def shard_path(root, bkey, cohort, order, seed, start, n):
    """이 구간을 담은 저장 파일(같은 시작에서 더 많이 돌린 파일이 있으면 그것). 없으면 None."""
    d = _dir(root, bkey, cohort, order, seed)
    best = None
    for p in d.glob(f"{start}-*.json.gz") if d.exists() else ():
        try:
            m = int(p.name[:-8].split("-")[1])
        except (ValueError, IndexError):
            continue
        if m >= n and (best is None or m < best[0]):
            best = (m, p)
    return best[1] if best else None


def shards_of(samples, start=0):
    return [(s, min(SHARD, start + samples - s)) for s in range(start, start + samples, SHARD)]


_P = {}


def _init(packs, evals):
    _P["packs"], _P["evals"] = packs, evals


def simulate(pack, cohort, order, seed, start, n):
    """표본 n명. 한 표본의 기술적 오류는 그 표본만 「기술적 중단」으로 남긴다(집계 분모에는 그대로 들어간다)."""
    out = []
    for i in range(start, start + n):
        try:
            out.append(E.trim(W.run_sample(pack, cohort, order, seed, i), cohort, order, i))
        except Exception as e:                                       # 표본 하나의 실패가 전체를 숨기지 않게 기록한다
            out.append({"idx": i, "cohort": cohort, "order": order, "error": f"{type(e).__name__}: {e}"})
    return out


def _sim_task(a):
    root, cid, bkey, cohort, order, seed, start, n = a
    recs = simulate(_P["packs"][cid], cohort, order, seed, start, n)
    bad = sum(1 for r in recs if r.get("error"))
    if not bad:                                                       # 오류가 난 묶음은 재사용하지 않는다(다음 실행에서 다시 돈다)
        write_gz(_dir(root, bkey, cohort, order, seed) / f"{start}-{n}.json.gz", {"engine": W.ENGINE, "recs": recs})
        return n, bad, None
    return n, bad, recs


def load(root, bkey, cohort, order, seed, start, n):
    p = shard_path(root, bkey, cohort, order, seed, start, n)
    return read_gz(p)["recs"][:n] if p else None


def _eval_task(a):
    root, cid, bkey, cohort, order, seed, start, n, recs = a
    pack, spec, grids = _P["evals"][cid]
    recs = recs if recs is not None else load(root, bkey, cohort, order, seed, start, n)
    return T.evaluate(recs, spec, pack, grids[cohort])


def _pair_task(a):
    root, ca, ka, cb, kb, cohort, order, seed, start, n = a
    pack = _P["packs"][ca]
    ix = T.index_of(pack)
    A = load(root, ka, cohort, order, seed, start, n) or []
    B = {r["idx"]: r for r in load(root, kb, cohort, order, seed, start, n) or []}
    return [T.first_diff(r, B[r["idx"]], pack, ix) for r in A if r["idx"] in B]


class Crew:
    """계산 프로세스 묶음. 프로세스가 도중에 죽으면(메모리 부족 등) 새로 띄워 끝나지 않은 묶음만 다시 맡긴다.
    52차 전에는 multiprocessing.Pool을 썼고, 프로세스 하나가 죽으면 그 묶음의 답을 끝없이 기다렸다."""

    MAX_LOST = 3

    def __init__(self, workers, packs, evals):
        self.workers, self.args, self.lost, self.ex, self.why, self.on_lost = workers, (packs, evals), 0, None, [], lambda: None

    def _open(self):
        import multiprocessing as mp
        ctx = mp.get_context("fork") if hasattr(os, "fork") else mp.get_context()
        self.ex = ProcessPoolExecutor(self.workers, mp_context=ctx, initializer=_init, initargs=self.args)

    def _exit(self):
        """먼저 죽은 프로세스가 어떻게 끝났는지(까닭을 추측해 적지 않는다). 나머지는 실행기가 정리하며 끝낸 것(SIGTERM)이라 뺀다."""
        codes = [p.exitcode for p in list((getattr(self.ex, "_processes", None) or {}).values())]
        names = [signal.Signals(-c).name if c < 0 else f"종료 코드 {c}" for c in codes if c not in (None, 0, -signal.SIGTERM)]
        return ", ".join(sorted(set(names))) + (" · 메모리 부족일 때 흔함" if "SIGKILL" in names else "") if names else "종료 신호를 확인하지 못함"

    def close(self):
        ex, self.ex = self.ex, None
        if ex is None:
            return
        procs = list((getattr(ex, "_processes", None) or {}).values())
        ex.shutdown(wait=False, cancel_futures=True)
        for p in procs:                                               # 취소했을 때 돌던 묶음이 끝나기를 기다리지 않는다
            p.terminate()
        for p in procs:
            p.join()

    def map(self, fn, tasks, ordered=False):
        """결과를 끝나는 대로(ordered면 맡긴 차례로) 하나씩 돌려준다."""
        left, held, turn = dict(enumerate(tasks)), {}, 0
        while left:
            if self.ex is None:
                self._open()
            try:
                jobs = {self.ex.submit(fn, t): i for i, t in left.items()}
                for f in as_completed(jobs):
                    x, i = f.result(), jobs[f]
                    del left[i]
                    if not ordered:
                        yield x
                        continue
                    held[i] = x
                    while turn in held:
                        yield held.pop(turn)
                        turn += 1
            except BrokenProcessPool:
                self.lost += 1
                self.why.append(self._exit())
                self.close()
                if self.lost >= self.MAX_LOST:
                    raise RuntimeError(f"계산 프로세스가 {self.lost}번 도중에 종료돼 멈췄습니다({' / '.join(self.why)}). 끝난 묶음은 저장돼 다시 실행하면 이어서 합니다") from None
                self.workers = max(1, self.workers // 2)              # 메모리가 모자라 죽은 경우를 대비해 동시에 도는 수를 줄인다
                self.on_lost()


def run_cells(root, built, tempo, run, workers=1, progress=None, cancel=None, on_cell=None, parents=None):
    """built = {조건 키: (팩, 그 조건의 실행 설정)}. 조건 × 유형 × 순서 칸마다 표본을 (필요한 만큼만) 실행하고 평가 문서를 만든다.
    parents = {조건: 부모 조건}이면 첫 조건과의 비교에 더해 부모안과도 짝지어 견준다(한 가지만 바꾼 효과를 보려고).
    progress(끝난 표본, 전체, 재사용한 표본, 단계) · on_cell(조건, 유형, 순서, 문서) · cancel() → True면 묶음 사이에서 멈춘다."""
    packs = {cid: p for cid, (p, _r) in built.items()}
    keys = {cid: behaviour(p) for cid, p in packs.items()}
    evals = {}
    for cid, (p, r) in built.items():
        spec = T.spec_of(tempo, p)
        evals[cid] = (p, spec, {co: T.grid_of(spec, _horizon(p, co, r)["clock"]) for co in run["cohorts"]})
    n, seed = int(run["samples"]), run["seed"]
    parts = shards_of(n)
    cells = [(cid, co, o) for cid in built for co in run["cohorts"] for o in run["orders"]]
    total, done, reused = len(cells) * n, 0, 0
    say = progress or (lambda *a: None)
    stop = cancel or (lambda: False)
    pool = Crew(workers, packs, evals) if workers > 1 else None
    if pool:
        tell = say

        def say(d, t, r, what):                                      # 프로세스를 잃어 느려졌으면 진행 문구에 까닭을 붙인다
            tell(d, t, r, what + (f" · 프로세스 {pool.workers}개로 줄임({pool.why[-1]})" if pool.why else ""))
        pool.on_lost = lambda: say(done, total, reused, "다시 계산")
    if pool is None:
        _init(packs, evals)

    def imap(fn, tasks, ordered=False):
        return pool.map(fn, tasks, ordered) if pool else map(fn, tasks)
    made = {}
    try:
        for cid, co, o in cells:
            tasks, extra = [], {}
            for s, m in parts:
                if shard_path(root, keys[cid], co, o, seed, s, m):
                    done += m
                    reused += m
                else:
                    tasks.append((str(root), cid, keys[cid], co, o, seed, s, m))
            say(done, total, reused, "표본 실행")
            if tasks:
                for (m, bad, recs) in imap(_sim_task, tasks):
                    if recs is not None:
                        extra[recs[0]["idx"]] = recs
                    done += m
                    say(done, total, reused, "표본 실행")
                    if stop():
                        raise Cancelled("취소했습니다. 끝난 묶음은 저장돼 다시 실행하면 이어서 합니다")
            if stop():
                raise Cancelled("취소했습니다")
            say(done, total, reused, "집계")
            acc = T.new_acc()
            for a in imap(_eval_task, [(str(root), cid, keys[cid], co, o, seed, s, m, extra.get(s)) for s, m in parts], ordered=True):
                T.merge(acc, a)
            p, spec, grids = evals[cid]
            doc = T.cell_doc(acc, spec, p, grids[co])
            doc.update(cond=cid, cohort=co, order=o, seed=seed, samples=n, behaviour=keys[cid], horizon=_horizon(p, co, built[cid][1]))
            made[(cid, co, o)] = doc["rows"]
            if on_cell:
                on_cell(cid, co, o, doc)
        pairs = {}
        base = next(iter(built))
        duo = [(base, cid) for cid in list(built)[1:]]
        duo += [(p, cid) for cid, p in (parents or {}).items() if cid in built and p in built and p != cid and (p, cid) not in duo]
        for base, cid in duo:
            for co in run["cohorts"]:
                for o in run["orders"]:
                    say(done, total, reused, "전후 비교")
                    d = []
                    if keys[cid] != keys[base]:
                        for x in imap(_pair_task, [(str(root), base, keys[base], cid, keys[cid], co, o, seed, s, m) for s, m in parts], ordered=True):
                            d += x
                    pairs[(base, cid, co, o)] = dict(T.compare(made[(base, co, o)], made[(cid, co, o)], evals[base][1], evals[cid][1]),
                                                     same_behaviour=keys[cid] == keys[base], diverged=T._dist(d),
                                                     identical=sum(1 for x in d if x is None) if d else n, basis=STREAMS)
        return {"keys": keys, "cells": [list(c) for c in cells], "pairs": pairs, "total": total, "reused": reused,
                "errors": {"|".join(k): sum(1 for r in v if r.get("tech")) for k, v in made.items()}}
    finally:
        if pool:
            pool.close()


def _horizon(pack, cohort, r):
    """이 유형의 관측 종료(접속 분 기준). 일수 설정이면 하루 접속 분 × 일수."""
    if r.get("days"):
        spd = int((pack.get("calendar") or {}).get("sessions_per_day") or 1)
        return {"clock": float(pack["cohorts"][cohort]["session_minutes"]) * int(r["days"]) * spd, "days": int(r["days"])}
    return {"clock": float(r["minutes"]), "days": None}
