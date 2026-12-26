"""48차 첫 회차 성장 템포 웹 API: 기준표 보기·고치기, 본 실행(분할·대기열·취소·진행률), 저장된 표본의 재평가, 구간 원인 추적, 전후 비교.

- 계산은 tempo·tempo_run만 한다. 화면·엑셀·보고서는 같은 칸 문서(tempo.cell_doc)를 읽는다.
- 실행 하나 = (원본 해시 · 조건 · 유형 · 순서 · 시드 · 표본 수 · 엔진 · 계산 판). 결과는 폴더에 저장해 서버를 다시 켜도 같은 값이 열린다.
- 표본은 행동 해시로 저장한다. 성장 기준만 고친 원본은 저장된 표본을 다시 평가하고, 지급·비용·행동·입장 조건이 바뀌면 다시 실행한다.
- 기준표 고치기는 엑셀 칸을 고친 「새 원본」을 만든다. 올린 파일을 덮어쓰지 않는다.
- 조건은 경제 실험과 같은 형식(econ.resolve의 변수)을 쓴다. 수치를 자동으로 맞추거나 순위를 매기지 않는다.
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

from .. import econ as E
from .. import source_policy as SP
from .. import journey as J
from .. import tempo as T
from .. import tempo_run as R
from .. import wbrun as W
from .review_api import ReviewError

RUN_RE = re.compile(r"^t-[a-f0-9]{16}$")
STATE_NAMES = {"queued": "대기 중", "running": "실행 중", "done": "완료", "error": "오류", "cancelled": "취소됨", "missing": "결과 파일 없음"}
# 웹에서 고칠 수 있는 기준 칸(표, 엑셀 칸 키, 이름, 최소, 최대). 비우면 「미설정」
EDIT = {
    "criteria": ("goals", OrderedDict([("value", ("min", "기준 성장치", 0, 10 ** 6)), ("plan", ("deadline", "목표 누적 분", 0, 10 ** 6)),
                                       ("rate", ("target_rate", "목표 달성률", 0, 1)), ("p90_max", ("p90_max", "허용 P90 분", 0, 10 ** 6)),
                                       ("p95_max", ("p95_max", "허용 P95 분", 0, 10 ** 6)), ("need", ("need", "필수·선택", None, None)),
                                       ("bundle", ("bundle", "목표 묶음", None, None))])),
    "chapters": ("roadmap", OrderedDict([("plan", ("plan_end", "계획 누적 분", 0, 10 ** 6)), ("win_from", ("win_from", "허용 시작 분", 0, 10 ** 6)),
                                         ("win_to", ("win_to", "허용 끝 분", 0, 10 ** 6))])),
}


class Job:
    def __init__(self, rid, total, spec):
        self.id, self.total, self.spec = rid, total, spec
        self.done = self.reused = 0
        self.state, self.phase, self.error, self.cancel = "queued", "대기", None, False
        self.started = None

    def status(self, ahead=0):
        return {"run": self.id, "state": self.state, "state_name": STATE_NAMES[self.state], "done": self.done, "total": self.total,
                "reused": self.reused, "phase": self.phase, "error": self.error, "ahead": ahead,
                "seconds": round(time.time() - self.started, 1) if self.started else None}


class TempoAPI:
    def __init__(self, app, workers=None):
        self.app = app
        self.root = Path(app.store.root) / "tempo"
        self.shards, self.runs = self.root / "shards", self.root / "runs"
        for d in (self.shards, self.runs):
            d.mkdir(parents=True, exist_ok=True)
        self.workers = workers or W.default_workers()
        self.jobs, self.queue = OrderedDict(), deque()
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self._reqs = {}
        self._thread = None

    # ------------------------------------------------------------ 원본·기준표
    def overview(self, sid):
        res, meta = self.app.econ._source(sid)
        pack, eco, tempo = res["pack"], res.get("economy") or {}, res.get("tempo") or {}
        spec = T.spec_of(tempo, pack) if tempo.get("chapters") else {"chapters": [], "criteria": [], "comps": []}
        ready = bool(spec["chapters"]) and any(not c["unset"] for c in spec["criteria"])
        run = E.run_config(eco)
        main = (eco.get("run") or {}).get("main") or {}
        conds = E.list_conditions(eco)
        asm = eco.get("assumptions") or []
        return {"source": {k: meta.get(k) for k in ("id", "name", "label", "sha", "kind")}, "ready": ready,
                "missing": [] if ready else self._missing(res, tempo), "chapters": spec["chapters"],
                "criteria": [{k: v for k, v in c.items() if k != "char"} for c in spec["criteria"]],
                "separate": pack["policies"].get("play_goals") is not None,
                "conds": [{"key": c["key"], "name": c["name"], "desc": c.get("desc"), "changes": len(c.get("vars") or [])} for c in conds],
                "cohorts": [{"key": k, "name": c.get("label") or k, "session": c.get("session_minutes")} for k, c in pack["cohorts"].items()],
                "orders": [{"key": o, "name": E.ORDER_NAMES.get(o, o)} for o in run["orders"]],
                "actors": [{"key": k, "name": a.get("name") or k} for k, a in (pack.get("actors") or {}).items()],
                "run": {"samples": int(main.get("samples") or R.MAIN), "preview": 100, "seed": run["seed"], "days": run.get("days"),
                        "minutes": run["minutes"], "cohorts": main.get("cohorts") or run["cohorts"], "orders": run["orders"],
                        "conds": main.get("conds") or ([conds[0]["key"]] if conds else [])},
                "limits": {"main": R.MAIN, "samples": R.MAX_SAMPLES, "batch": E.MAX_RUNS, "shard": R.SHARD},
                "assumptions": {"n": len(asm), "names": [a.get("name") or a.get("what") or a["key"] for a in asm[:8]]},
                "edit": {t: [{"field": f, "name": v[1]} for f, v in d[1].items()] for t, d in EDIT.items()},
                "runs": self.history(sid)["runs"]}

    @staticmethod
    def _missing(res, tempo):
        """기준이 비어 있을 때 설정할 엑셀 위치. 값을 대신 채우지 않는다."""
        out = []
        road = (res.get("roadmap") or {}).get("stages") or []
        if not tempo.get("chapters"):
            out.append({"sheet": "로드맵", "cols": "종료 이벤트 · 계획 누적 분(챕터 종료) · 허용 시간대", "rows": len(road),
                        "text": "「로드맵」 시트의 각 챕터 행에 「종료 이벤트」(사건 표의 사건 키)와 「계획 누적 분(챕터 종료)」 열을 채우세요"})
        cr = tempo.get("criteria") or []
        if not any(c.get("value") is not None for c in cr):
            out.append({"sheet": "성장목표", "cols": "측정 대상 · 최소 · 마감 값 · 목표 달성률", "rows": len(cr),
                        "text": "「성장목표」 시트의 목표 행에 「측정 대상」(성장대상 표의 대상 키)과 「최소」(기준 성장치), 「마감 값」(목표 누적 분)을 채우세요"})
        return out

    def criteria(self, b):
        """기준표 고치기 → 엑셀 칸만 고친 새 원본. 엑셀 전체를 다시 검증해 오류가 있으면 저장하지 않는다."""
        sid = b.get("source")
        res, meta = self.app.econ._source(sid)
        if b.get("sha") != meta["sha"]:
            raise ReviewError(409, "기준표를 연 뒤 원본이 바뀌었습니다. 다시 열어 고치세요", conflict="source", sha=meta["sha"])
        tempo = res.get("tempo") or {}
        have = {"criteria": {c["key"]: c for c in tempo.get("criteria") or []}, "chapters": {c["key"]: c for c in tempo.get("chapters") or []}}
        ed = b.get("edits")
        if not isinstance(ed, list) or not ed or len(ed) > 500:
            raise ReviewError(400, "고친 칸이 없습니다")
        changes = []
        for x in ed:
            if not isinstance(x, dict) or x.get("table") not in EDIT:
                raise ReviewError(400, "고칠 표가 아닙니다")
            tid, cols = EDIT[x["table"]]
            f, key = x.get("field"), x.get("key")
            if f not in cols or key not in have[x["table"]]:
                raise ReviewError(400, f"고칠 칸이 아닙니다: {key} {f}")
            col, nm, lo, hi = cols[f]
            v = x.get("value")
            v = None if v is None or (isinstance(v, str) and not v.strip()) else v
            if f == "need":
                if v not in ("required", "optional"):
                    raise ReviewError(400, "필수·선택은 필수 또는 선택")
            elif lo is None:
                v = None if v is None else str(v).strip()[:40]
            elif v is not None:
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    raise ReviewError(400, f"{have[x['table']][key]['name']} · {nm}: 숫자") from None
                if not lo <= v <= hi or v != v:
                    raise ReviewError(400, f"{have[x['table']][key]['name']} · {nm}: {lo}~{hi}")
                v = int(v) if v == int(v) else v
            changes.append({"table": tid, "key": key, "field": col, "value": v})
        data, _m = self.app.roadmap._load(sid)
        out, changed, probs = SP.patch_table_cells(data, changes)
        if probs:
            raise ReviewError(400, probs[0]["message"], problems=probs[:20])
        chk = W.compile_source(out)
        if not chk.get("pack"):
            es = (chk.get("errors") or [])[:10]
            raise ReviewError(400, "고친 값에 오류가 있어 저장하지 않았습니다: " + "; ".join(e["message"] for e in es),
                              problems=[{k: e.get(k) for k in ("sheet", "cell", "message", "fix")} for e in es])
        base = re.sub(r"( \(기준 수정[^)]*\))?\.xlsx$", "", str(meta.get("name") or "source.xlsx"))
        doc = self.app.roadmap.upload({"name": f"{base} (기준 수정 {time.strftime('%m-%d %H%M%S')}).xlsx",
                                       "data": base64.b64encode(out).decode("ascii"), "parent": sid})
        same = R.behaviour(res["pack"]) == R.behaviour(chk["pack"])
        return {"source": doc["source"], "changed": changed, "same_behaviour": same,
                "note": "저장된 표본을 다시 평가합니다(재실행 없음)" if same else
                "이 원본은 행동 목표가 따로 없어 기준이 플레이 행동에도 쓰입니다. 다시 실행해야 합니다"}

    # ------------------------------------------------------------ 실행 입력
    def _inputs(self, b):
        old = None
        if b.get("like"):
            old = self._meta(b["like"])
            b = dict(b, conditions=old["input"]["conds"], cohorts=b.get("cohorts") or old["input"]["cohorts"],
                     orders=b.get("orders") or old["input"]["orders"], samples=b.get("samples") or old["input"]["samples"],
                     seed=old["input"]["seed"] if b.get("seed") is None else b["seed"], minutes=old["input"]["minutes"], days=old["input"]["days"])
        sid = b.get("source")
        tables, combat, res, meta = self.app.econ._tables(sid)
        eco, tempo = res.get("economy") or {}, res.get("tempo") or {}
        if not tempo.get("chapters"):
            raise ReviewError(400, "챕터의 종료 이벤트가 없는 원본입니다. 로드맵 시트에 진행 구간을 먼저 정하세요", missing=self._missing(res, tempo))
        allc = {c["key"]: c for c in E.list_conditions(eco)}
        conds = []
        for k in b.get("keys") or []:
            if k not in allc:
                raise ReviewError(400, f"없는 실험 조건: {k}")
            conds.append(allc[k])
        if b.get("conditions"):
            conds += self.app.econ._conditions({"mode": "list", "conditions": b["conditions"]}, eco)
        if not conds:
            raise ReviewError(400, "실험 조건을 하나 이상 고르세요")
        if len({c["key"] for c in conds}) != len(conds):
            raise ReviewError(400, "같은 조건 키가 두 번 있습니다")
        n = b.get("samples", R.MAIN)
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= R.MAX_SAMPLES:
            raise ReviewError(400, f"표본 수는 1~{R.MAX_SAMPLES:,}명(조건·유형마다)")
        ov = {"seed": b.get("seed"), "cohorts": b.get("cohorts"), "orders": b.get("orders")}
        ov = {k: v for k, v in ov.items() if v is not None}
        if b.get("days") is not None or b.get("minutes") is not None:
            ov.update(minutes=b.get("minutes"), days=b.get("days"))
        ov = {k: v for k, v in ov.items() if v is not None}
        run = E.run_config(eco, self.app.econ._run_override({"run": ov}))
        run["samples"] = n
        for k in ("vars", "systems"):
            for c in conds:
                c.setdefault(k, [])
        built, problems, applied, resolved = OrderedDict(), [], {}, {}
        for c in conds:
            pack, r, errs, tb, rs = E.build(tables, combat, c, run, detail=True)
            resolved[c["key"]] = tb
            if errs:
                problems += [{"cond": c["key"], "name": c["name"], **e} for e in errs]
                continue
            if r["cohorts"] != run["cohorts"] or r["orders"] != run["orders"]:
                problems.append({"cond": c["key"], "name": c["name"], "message": "플레이어 유형·조작 순서를 바꾸는 조건은 첫 회차 비교에 쓸 수 없습니다(유형은 위에서 고르세요)"})
                continue
            built[c["key"]] = (pack, r)
            applied[c["key"]] = {"changes": rs["changes"], "warnings": rs["warnings"]}
        if problems:
            raise ReviewError(400, "실험 조건에 오류가 있어 실행하지 않았습니다: " + str(problems[0].get("message")), problems=problems[:30])
        inp = {"source_sha": meta["sha"], "conds": [{k: c.get(k) for k in ("key", "name", "vars", "growth", "systems")} for c in conds],
               "cohorts": run["cohorts"], "orders": run["orders"], "seed": run["seed"], "samples": n, "minutes": run["minutes"],
               "days": run.get("days"), "engine": W.ENGINE, "calc": T.CALC}
        return {"sid": sid, "tables": tables, "resolved": resolved, "eco": eco, "tempo": tempo, "meta": meta, "evidence": res.get("evidence") or [], "conds": conds, "built": built,
                "applied": applied, "run": run, "input": inp, "id": "t-" + R.sha(inp)[:16], "like": old}

    def plan(self, b):
        x = self._inputs(b)
        run, n = x["run"], x["run"]["samples"]
        cells = len(x["built"]) * len(run["cohorts"]) * len(run["orders"])
        stored = 0
        keys = {cid: R.behaviour(p) for cid, (p, _r) in x["built"].items()}
        for cid in x["built"]:
            for co in run["cohorts"]:
                for o in run["orders"]:
                    stored += sum(m for s, m in R.shards_of(n) if R.shard_path(self.shards, keys[cid], co, o, run["seed"], s, m))
        total = cells * n
        base = next(iter(keys))
        return {"run": x["id"], "samples": n, "cells": cells, "total": total, "stored": stored, "todo": total - stored,
                "batches": -(-total // E.MAX_RUNS), "batch_max": E.MAX_RUNS, "main": n >= R.MAIN,
                "conds": [{"key": c["key"], "name": c["name"], "changes": x["applied"][c["key"]]["changes"],
                           "warnings": x["applied"][c["key"]]["warnings"],
                           "no_change": c["key"] != base and keys[c["key"]] == keys[base]} for c in x["conds"]],
                "exists": self._file(x["id"], "run.json").exists()}

    # ------------------------------------------------------------ 실행(대기열 하나, 분할·취소·이어하기)
    def _file(self, rid, name):
        return self.runs / rid / name

    def run(self, b):
        key = b.get("request_key")
        if key is not None and not re.fullmatch(r"[\w\-]{1,64}", str(key)):
            raise ReviewError(400, "request_key: 영문·숫자·_- 1~64자")
        x = self._inputs(b)
        rid = x["id"]
        total = len(x["built"]) * len(x["run"]["cohorts"]) * len(x["run"]["orders"]) * x["run"]["samples"]
        with self.lock:
            if key and self._reqs.get(key, rid) != rid:
                raise ReviewError(409, "같은 요청 키로 다른 실행을 보냈습니다", conflict="request_key")
            if key:
                self._reqs[key] = rid
            j = self.jobs.get(rid)
            if j and j.state in ("queued", "running"):
                return j.status() | {"already": True}
            m = self._read_meta(rid)
            if m and m.get("state") == "done":
                return {"run": rid, "state": "done", "state_name": STATE_NAMES["done"], "done": total, "total": total,
                        "reused": total, "phase": "저장된 결과", "error": None, "already": True}
            j = Job(rid, total, x)
            self.jobs[rid] = j
            self.queue.append(j)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, daemon=True)
                self._thread.start()
        return j.status() | {"already": False}

    def _loop(self):
        while True:
            with self.lock:
                if not self.queue:
                    self._thread = None
                    return
                j = self.queue.popleft()
            if j.cancel:
                j.state = "cancelled"
                continue
            self._work(j)

    def _work(self, j):
        x = j.spec
        j.state, j.started = "running", time.time()
        meta = {"run": j.id, "source": {k: x["meta"].get(k) for k in ("id", "name", "label", "sha")}, "input": x["input"],
                "conds": [dict({k: c.get(k) for k in ("key", "name", "desc", "base", "prod", "cons", "vars", "cell", "parent")},
                               **x["applied"][c["key"]]) for c in x["conds"]],
                "cohorts": [{"key": k, "name": x["built"][x["conds"][0]["key"]][0]["cohorts"][k].get("label") or k,
                             "session": x["built"][x["conds"][0]["key"]][0]["cohorts"][k]["session_minutes"]} for k in x["run"]["cohorts"]],
                "orders": [{"key": o, "name": E.ORDER_NAMES.get(o, o)} for o in x["run"]["orders"]],
                "samples": x["run"]["samples"], "seed": x["run"]["seed"], "sample_ids": [0, x["run"]["samples"] - 1],
                "main": x["run"]["samples"] >= R.MAIN, "days": x["run"].get("days"), "minutes": x["run"]["minutes"],
                "engine": W.ENGINE, "calc": T.CALC, "settle": W.SETTLE, "total": j.total,
                "assumptions": [{"key": a["key"], "name": a.get("name") or a.get("what"), "base": a.get("base"), "unit": a.get("unit")}
                                for a in x["eco"].get("assumptions") or []],
                "tempo": x["tempo"], "evidence": x["evidence"], "started": self._now()}
        try:
            meta["policy"] = self.app.econ.policy_verdicts(x["sid"], x["tables"], x["resolved"])
        except Exception as e:                                      # 정책 판정은 참고 표시라 실행을 막지 않는다(실패 사실은 남긴다)
            meta["policy"] = {"error": f"{type(e).__name__}: {e}"}

        def prog(done, total, reused, phase):
            j.done, j.reused, j.phase = done, reused, phase
        d = self.runs / j.id
        d.mkdir(parents=True, exist_ok=True)
        cells = []
        try:
            for i, (cid, (p, _r)) in enumerate(x["built"].items()):
                R.write_gz(d / f"pack{i}.json.gz", p)

            def on_cell(cid, co, o, doc):
                R.write_gz(d / f"cell{len(cells)}.json.gz", doc)
                cells.append([cid, co, o])
                self._write_meta(j.id, dict(meta, state="running", cells=cells))
            res = R.run_cells(self.shards, x["built"], x["tempo"], x["run"], workers=self.workers, progress=prog,
                              cancel=lambda: j.cancel, on_cell=on_cell, parents={c["key"]: c.get("parent") for c in x["conds"] if c.get("parent")})
            pairs = [dict(v, a=k[0], b=k[1], cohort=k[2], order=k[3]) for k, v in res["pairs"].items()]
            R.write_gz(d / "pairs.json.gz", pairs)
            meta.update(cells=cells, behaviour=res["keys"], reused=res["reused"], errors=res["errors"])
            self._write_meta(j.id, dict(meta, state="done", finished=self._now(), seconds=round(time.time() - j.started, 1)))
            j.done, j.state, j.phase = j.total, "done", "완료"
        except R.Cancelled as e:
            j.state, j.error = "cancelled", str(e)
        except Exception as e:                                       # 실행 오류는 상태로 보인다
            j.state, j.error = "error", f"{type(e).__name__}: {e}"
        if j.state != "done":
            self._write_meta(j.id, dict(meta, cells=cells, state=j.state, error=j.error, finished=self._now()))
        j.spec = None

    @staticmethod
    def _now():
        return time.strftime("%Y-%m-%d %H:%M:%S")

    def _write_meta(self, rid, m):
        p = self._file(rid, "run.json")
        tmp = p.with_suffix(".part")
        tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    def _read_meta(self, rid):
        p = self._file(rid, "run.json")
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, ValueError):
            return None

    def _meta(self, rid):
        rid = str(rid or "")
        if not RUN_RE.match(rid):
            raise ReviewError(400, "실행 키 형식이 아닙니다")
        m = self._read_meta(rid)
        if not m and rid in self.jobs:                              # 대기열에 있거나, 시작 전에 취소한 실행
            st = self.jobs[rid].state
            raise ReviewError(409, f"아직 결과가 없습니다({STATE_NAMES[st]})", state=st)
        if not m:
            raise ReviewError(404, "없는 실행입니다(같은 조건으로 다시 실행하면 저장된 표본을 씁니다)")
        return m

    def job(self, rid):
        rid = str(rid or "")
        with self.lock:
            j = self.jobs.get(rid)
            ahead = list(self.queue).index(j) if j in self.queue else 0
        if j:
            return j.status(ahead)
        m = self._meta(rid)
        st = m.get("state") if m.get("state") != "running" else "cancelled"        # 실행 중에 서버가 꺼진 기록
        return {"run": rid, "state": st, "state_name": STATE_NAMES[st], "done": m.get("total") if st == "done" else None,
                "total": m.get("total"), "reused": m.get("reused"), "phase": "저장된 결과" if st == "done" else "중단",
                "error": m.get("error") or (None if st == "done" else "실행 중에 서버가 꺼졌습니다. 다시 실행하면 저장된 표본부터 이어서 합니다"),
                "ahead": 0, "seconds": m.get("seconds")}

    def cancel(self, b):
        j = self.jobs.get(str(b.get("run") or ""))
        if not j:
            raise ReviewError(404, "없는 실행입니다")
        j.cancel = True
        if j.state == "queued":
            j.state = "cancelled"
        return j.status()

    def history(self, sid=None):
        """실행 목록(저장 폴더에서). 원본을 주면 그 원본(같은 해시)의 실행을 앞에 둔다."""
        sha = None
        if sid:
            sha = self.app.roadmap.compiled(sid)[1]["sha"]
        out = []
        for p in self.runs.glob("t-*/run.json"):
            m = self._read_meta(p.parent.name)
            if not m:
                continue
            j = self.jobs.get(m["run"])
            st = j.state if j else (m.get("state") if m.get("state") != "running" else "cancelled")
            out.append({"run": m["run"], "state": st, "state_name": STATE_NAMES.get(st, st), "source": m["source"], "samples": m["samples"],
                        "seed": m["seed"], "main": m["main"], "conds": [{"key": c["key"], "name": c["name"]} for c in m["conds"]],
                        "cohorts": m["cohorts"], "started": m.get("started"), "seconds": m.get("seconds"), "error": m.get("error"),
                        "same_source": sha is not None and m["source"]["sha"] == sha})
        for j in self.jobs.values():
            if j.state in ("queued", "running") and not any(m["run"] == j.id for m in out):
                out.append({"run": j.id, "state": j.state, "state_name": STATE_NAMES[j.state], "samples": j.spec["run"]["samples"] if j.spec else None,
                            "source": {k: j.spec["meta"].get(k) for k in ("id", "name", "label", "sha")} if j.spec else {}, "conds": [], "cohorts": [],
                            "started": None, "same_source": bool(j.spec and j.spec["meta"]["sha"] == sha)})
        out.sort(key=lambda m: (m["same_source"], m.get("started") or "9"), reverse=True)
        return {"runs": out}

    # ------------------------------------------------------------ 결과(저장된 칸 문서에서만)
    def _load(self, rid, name):
        k = (rid, name)
        with self.lock:
            hit = self.cache.get(k)
            if hit is not None:
                self.cache.move_to_end(k)
                return hit
        p = self._file(rid, name)
        if not p.exists():
            raise ReviewError(404, "결과 파일이 없습니다. 다시 실행하면 저장된 표본으로 다시 만듭니다")
        doc = R.read_gz(p)
        with self.lock:
            self.cache[k] = doc
            while len(self.cache) > 16:
                self.cache.popitem(last=False)
        return doc

    def _cell(self, m, cond, cohort, order):
        cells = [tuple(c) for c in m.get("cells") or []]
        cond = cond or m["conds"][0]["key"]
        cohort = cohort or m["cohorts"][0]["key"]
        order = order or m["orders"][0]["key"]
        if (cond, cohort, order) not in cells:
            if cond not in {c["key"] for c in m["conds"]} or cohort not in {c["key"] for c in m["cohorts"]}:
                raise ReviewError(400, "없는 조건·플레이 유형입니다")
            raise ReviewError(409, "이 조건·유형은 아직 끝나지 않았습니다", state=m.get("state"))
        return (cond, cohort, order), self._load(m["run"], f"cell{cells.index((cond, cohort, order))}.json.gz")

    def _pack(self, m, cond):
        return self._load(m["run"], f"pack{[c['key'] for c in m['conds']].index(cond)}.json.gz")

    def _ref(self, m, key, ref):
        if not ref or ref == key[0]:
            return None, None, None
        rk, rd = self._cell(m, ref, key[1], key[2])
        pair = None
        if m.get("state") == "done" and len(m["conds"]) > 1:
            for p in self._load(m["run"], "pairs.json.gz"):
                if {p["a"], p["b"]} == {rk[0], key[0]} and (p["cohort"], p["order"]) == key[1:]:
                    pair = dict(p, flip=p["a"] != rk[0])
        if pair is None:                                              # 비교안끼리: 저장된 표본별 값으로 바로 짝짓는다
            pair = dict(T.compare(rd["rows"], self._cell(m, *key)[1]["rows"], self._spec(m, ref), self._spec(m, key[0])), a=ref, b=key[0],
                        diverged=None, basis=R.STREAMS, flip=False, same_behaviour=m.get("behaviour", {}).get(ref) == m.get("behaviour", {}).get(key[0]))
        return rk, rd, pair

    def _spec(self, m, cond):
        return T.spec_of(m["tempo"], self._pack(m, cond))

    @staticmethod
    def _head(m):
        return {"run": m["run"], "state": m.get("state"), "source": m["source"], "conds": [{k: c.get(k) for k in ("key", "name", "desc", "changes", "warnings")}
                                                                                       for c in m["conds"]],
                "cohorts": m["cohorts"], "orders": m["orders"], "samples": m["samples"], "seed": m["seed"], "sample_ids": m["sample_ids"],
                "main": m["main"], "days": m["days"], "engine": m["engine"], "calc": m["calc"], "reused": m.get("reused"), "total": m["total"],
                "errors": m.get("errors"), "assumptions": len(m.get("assumptions") or []), "cells": m.get("cells") or [],
                "started": m.get("started"), "seconds": m.get("seconds"), "behaviour": m.get("behaviour"), "policy": m.get("policy"),
                "old": m["calc"] != T.CALC or m["engine"] != W.ENGINE}

    def result(self, rid, cond=None, cohort=None, order=None, ref=None):
        m = self._meta(rid)
        key, d = self._cell(m, cond, cohort, order)
        rk, rd, pair = self._ref(m, key, ref)
        return {"head": self._head(m), "cond": key[0], "cohort": key[1], "order": key[2], "summary": d["summary"], "horizon": d["horizon"],
                "timeline": d["timeline"], "playtest": T.playtest(d["summary"]), "causes": T.CAUSES, "ref": rk[0] if rk else None,
                "ref_summary": rd["summary"] if rd else None, "pair": pair, "fires": d.get("fires") or {},
                "candidates": J.candidates(d["summary"]["steps"]) if "steps" in d["summary"] else [],
                "evidence": J.evidence_doc(m.get("evidence"), d.get("fires") or {}, d["summary"]["n"])}

    def step(self, rid, goal, cond=None, cohort=None, order=None, ref=None):
        """성장 순서표의 줄 하나: 누적 달성 곡선 · 목표선 · 주간 수령 시점 · 직전 목표부터의 품목별 수지 · 교환의 양쪽 거래 · 오래 막힌 표본."""
        m = self._meta(rid)
        key, d = self._cell(m, cond, cohort, order)
        if "steps" not in d["summary"]:
            raise ReviewError(409, "이전 계산 판의 결과라 성장 순서표가 없습니다. 같은 조건으로 다시 실행하면 저장된 표본으로 다시 셉니다", state="old")
        n = next((i for i, r in enumerate(d["summary"]["steps"]["rows"]) if r["key"] == goal), None)
        if n is None:
            raise ReviewError(400, "이 조건에서 재지 않는 목표입니다")

        def part(x, k):
            i = next((i for i, r in enumerate(x["summary"]["steps"]["rows"]) if r["key"] == k), None)
            return None if i is None else {"row": x["summary"]["steps"]["rows"][i], "curves": x["curves"].get(k), "flow": x["flow"][i], "n": x["summary"]["n"],
                                           "weekly": x["summary"]["steps"]["weekly"]}
        rk = self._cell(m, ref, key[1], key[2]) if ref and ref != key[0] else None
        rows = [(r["st"][n], r["cr"][d["summary"]["steps"]["rows"][n]["i"]]["first"], r["i"]) for r in d["rows"] if not r.get("tech")]
        rows.sort(key=lambda x: (x[1] is not None, -x[0][2], x[2]))
        return {"head": self._head(m), "cond": key[0], "cohort": key[1], "order": key[2], "goal": goal, "main": part(d, goal),
                "ref": part(rk[1], goal) if rk and "steps" in rk[1]["summary"] else None, "ref_key": rk[0][0] if rk else None,
                "cols": list(J.COLS.items()), "reasons": d["summary"]["steps"]["reasons"], "rule": d["summary"]["steps"]["rule"],
                "slow": [{"idx": i, "at": f, "gap": s[2], "gap_at": s[3], "days": s[4], "why": s[5], "text": s[6][0] if s[6] else None} for s, f, i in rows[:8]]}

    def row(self, rid, key):
        """거래 출처·성장 단계·목표의 키 하나가 적힌 원본 엑셀 행(실행한 원본과 같은 파일일 때만)."""
        m = self._meta(rid)
        key = str(key or "")
        if not 0 < len(key) <= 120:
            raise ReviewError(400, "키 형식이 아닙니다")
        data, _x = self.app.roadmap._load(m["source"]["id"])
        res, meta = self.app.econ._source(m["source"]["id"])
        if meta["sha"] != m["source"]["sha"]:
            raise ReviewError(409, "이 결과를 만든 뒤 원본이 바뀌었습니다. 결과의 원본 해시와 다른 파일의 행은 보이지 않습니다", conflict="source", sha=meta["sha"])
        from ..workbook import source_rows
        rows = source_rows(data, W.combat_for(res["info"]), key)
        nm = self.app.econ._names(res["pack"])
        return {"key": key, "source": m["source"], "rows": rows,
                "names": {v: nm[v] for r in rows for _l, _c, v in r["cells"] if isinstance(v, str) and v in nm and nm[v] != v}}

    def segment(self, rid, ch, cond=None, cohort=None, order=None, ref=None):
        """구간 하나: 달성 곡선 · 성장 범위 · 필요 비용→보유→부족→받은 곳·쓴 곳 · 수지 · 느린 표본 · 바꿔 볼 수 있는 값."""
        m = self._meta(rid)
        key, d = self._cell(m, cond, cohort, order)
        i = next((k for k, c in enumerate(d["summary"]["chapters"]) if c["key"] == ch), None)
        if i is None:
            raise ReviewError(400, "없는 챕터입니다")
        rk, rd, pair = self._ref(m, key, ref)
        spec, pack = self._spec(m, key[0]), self._pack(m, key[0])
        mine = [c["key"] for c in spec["criteria"] if c["ch"] == i]
        comps = [c["key"] for c in spec["comps"] if c["ch"] == i]

        def part(x):
            return {"curves": {k: x["curves"][k] for k in mine + comps if k in x["curves"]}, "bands": {k: x["bands"][k] for k in mine if k in x["bands"]},
                    "chain": {k: x["chain"].get(k) for k in mine}, "ledger": x["ledger"].get(str(i)), "growth": x["summary"]["growth"].get(str(i)),
                    "over": x["summary"]["over"].get(str(i)), "n": x["summary"]["n"]}
        plan = spec["chapters"][i].get("plan")
        pl = next((p for p in d["plan_ledger"] if plan is not None and abs(p["plan"] - plan) < 1e-6), None)
        return {"head": self._head(m), "cond": key[0], "cohort": key[1], "order": key[2], "ch": i, "chapter": d["summary"]["chapters"][i],
                "criteria": [c for c in d["summary"]["criteria"] if c["ch"] == i], "comps": [c for c in d["summary"]["comps"] if c["ch"] == i],
                "main": part(d), "ref": part(rd) if rd else None, "ref_key": rk[0] if rk else None, "pair": pair, "plan_ledger": pl,
                "slow": self._slow(d, spec, i), "levers": self._levers(pack, d, mine, i), "causes": T.CAUSES}

    @staticmethod
    def _slow(d, spec, i, top=6):
        """이 챕터를 가장 늦게 끝낸(또는 못 끝낸) 표본. 원장으로 바로 연다."""
        rows = [r for r in d["rows"] if not r.get("tech") and r["ch"][i][0] is not None]
        rows.sort(key=lambda r: (r["ch"][i][1] is not None, -(r["ch"][i][1] or r["end"])[0], r["i"]))
        mid = sorted((r for r in rows if r["ch"][i][1] is not None), key=lambda r: (r["ch"][i][1][0], r["i"]))
        pick = rows[:top] + ([mid[T.rank(0.5, len(mid)) - 1]] if mid else [])
        seen, out = set(), []
        for r in pick:
            if r["i"] in seen:
                continue
            seen.add(r["i"])
            out.append({"idx": r["i"], "enter": r["ch"][i][0], "exit": r["ch"][i][1], "end": r["end"], "median": bool(mid) and r is pick[-1],
                        "unmet": [spec["criteria"][int(k)]["name"] for k in (r.get("why") or {}) if spec["criteria"][int(k)]["ch"] == i]})
        return out

    def _levers(self, pack, d, mine, i):
        """이 구간의 필요 재료를 주는 지급 행(수량 · 하루/주 보상 횟수, 선택 상자는 상자를 주는 행)과 같은 재료를 쓰는 성장 비용(현재 값).
        하나를 골라 비교안을 만든다."""
        items = []
        for k in mine:
            for part in ("plan", "entry"):
                for x in ((d["chain"].get(k) or {}).get(part) or {}).get("items") or []:
                    if x["item"] not in items:
                        items.append(x["item"])
        names = {k: v["name"] for k, v in pack["currencies"].items()}
        led = {r["item"]: r for r in (d["ledger"].get(str(i)) or {}).get("rows") or []}
        off = T.index_of(pack)["off_content"]
        out = []
        for it in items:
            src = {x["name"]: x["mean"] for x in (led.get(it) or {}).get("src") or []}
            snk = {x["name"]: x["mean"] for x in (led.get(it) or {}).get("sink") or []}
            boxes = {next(iter(c["inputs"])) for c in (pack.get("conversions") or {}).values()
                     if (c.get("outputs") or {}).get(it) and len(c.get("inputs") or {}) == 1 and c.get("trigger") == "need"}
            rw = []
            for rid, r in pack["reward_rules"].items():
                if r["content"] in off:
                    continue
                nm = pack["contents"][r["content"]]["name"]
                g = r.get("grant") or {}
                for k in [it] + sorted(boxes - {it}):
                    if g.get(k):
                        rw.append({"kind": "qty", "target": rid, "item": k, "via": None if k == it else names[k], "name": nm, "when": r["when"],
                                   "qty": g[k], "mean": src.get(nm) if k == it else None})
                lim = r.get("limit") or {}
                if lim.get("period") in ("day", "week") and (g.get(it) or any(it in x["grant"] for x in r.get("draws") or [])):
                    rw.append({"kind": "limit", "target": rid, "item": None, "via": None, "name": nm, "when": r["when"], "period": lim["period"],
                               "qty": lim["count"], "mean": src.get(nm)})
            for cid, c in (pack.get("claims") or {}).items():               # 49차: 미션·레벨 보상도 같은 재료의 지급처다
                for k in [it] + sorted(boxes - {it}):
                    if (c.get("grant") or {}).get(k):
                        rw.append({"kind": "qty", "target": cid, "item": k, "via": None if k == it else names[k], "name": c["name"], "when": "claim",
                                   "qty": c["grant"][k], "mean": src.get(c["name"]) if k == it else None})
            cs = [{"target": v["growth_target"], "stage": v["growth_stage"], "name": v["name"], "qty": v["cost"][it], "mean": snk.get(v["name"])}
                  for v in pack["investments"].values() if v.get("growth_target") and (v.get("cost") or {}).get(it)]
            pr = [{"target": k, "item": cur, "item_name": names[cur], "name": c["name"], "qty": n, "mean": src.get(c["name"])}    # 51차: 이 재료로 바꾸는 상점·교환의 가격
                  for k, c in (pack.get("conversions") or {}).items() if c.get("trigger") != "off" and c.get("kind") in ("exchange", "buy")
                  and any((c.get("outputs") or {}).get(x) for x in {it} | boxes) for cur, n in (c.get("inputs") or {}).items()]
            for x in (rw, cs, pr):
                x.sort(key=lambda x: -(x["mean"] or 0))
            out.append({"item": it, "name": names[it], "rewards": rw[:30], "costs": cs[:12], "prices": pr[:12]})
        return out

    def ledger(self, rid, cond=None, cohort=None, order=None, idx=0, ch=None, item=None, goal=None):
        """표본 하나의 거래(챕터 구간, 또는 성장 순서표 한 줄의 구간). 저장된 표본 기록에서 읽는다. 잔고는 첫 회차 처음부터 이어진 값이다."""
        m = self._meta(rid)
        key, d = self._cell(m, cond, cohort, order)
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            raise ReviewError(400, "표본 번호는 정수") from None
        if not 0 <= idx < m["samples"]:
            raise ReviewError(400, f"표본 번호 0~{m['samples'] - 1}")
        pack, spec = self._pack(m, key[0]), self._spec(m, key[0])
        s = idx - idx % R.SHARD
        n = min(R.SHARD, m["samples"] - s)
        recs = R.load(self.shards, d["behaviour"], key[1], key[2], m["seed"], s, n)
        if recs is None:
            raise ReviewError(404, "이 표본의 저장 기록이 없습니다. 같은 조건으로 다시 실행하면 같은 표본이 만들어집니다")
        rec = next(r for r in recs if r["idx"] == idx)
        L = T.Line(rec, pack, T.index_of(pack))
        row = next(r for r in d["rows"] if r["i"] == idx)
        lo, hi = 0, len(rec["tx"])
        i = None
        if ch not in (None, "", "all"):
            i = next((k for k, c in enumerate(spec["chapters"]) if c["key"] == ch), None)
            if i is None:
                raise ReviewError(400, "없는 챕터입니다")
            c = spec["chapters"][i]
            if row["ch"][i][0] is None:
                raise ReviewError(400, "이 표본은 이 챕터에 들어가지 못했습니다")
            lo = L.ev[L.events[c["enter"]]][0] if c.get("enter") else 0
            hi = L.ev[L.events[c["exit"]]][0] if row["ch"][i][1] is not None else hi
        elif goal:
            st = d["summary"].get("steps") or {"rows": []}
            n = next((k for k, r in enumerate(st["rows"]) if r["key"] == goal), None)
            if n is None:
                raise ReviewError(400, "이 조건에서 재지 않는 목표입니다")
            at = [row["cr"][r["i"]]["first"] for r in st["rows"][:n + 1]]
            win = [max([f for f in at[:n] if f is not None and (at[n] is None or f[1] <= at[n][1])], default=[0.0, 0.0, 1]), at[n]]
            lo = sum(1 for x in rec["tx"] if x[0] <= win[0][1] + 1e-6) if win[0][1] else 0
            hi = sum(1 for x in rec["tx"] if x[0] <= win[1][1] + 1e-6) if win[1] is not None else hi
        if item and item not in pack["currencies"]:
            raise ReviewError(400, "없는 품목입니다")
        names = {k: v["name"] for k, v in pack["currencies"].items()}
        label = T._source_namer(pack)
        rows = [dict(r, item_name=names[r["item"]], source_name=label(r["source"]), play=round(L.play(r["t"]), 2), day=L.day_tx(r["seq"] - 1, r["t"]))
                for r in E.ledger_rows(pack, rec, item or None) if lo < r["seq"] <= hi]
        gn = {**{k: v["name"] for k, v in pack["investments"].items()}, **{k: v["name"] for k, v in (pack.get("gear") or {}).items()},
              **{x["id"]: x["name"] for x in pack.get("milestones") or []}, **{k: v["name"] for k, v in pack["contents"].items()},
              **{k: v["name"] for k, v in (pack.get("claims") or {}).items()}}
        kn = {"ok": "성장 성공", "fail": "강화 실패", "gear": "장비 획득", "ungear": "장비 사라짐", "event": "챕터 사건", "level": "레벨", "equip": "장착",
              "unlock": "해금", "done": "첫 회차 완료", "reset": "초기화", "gate": "입장 막힘(능력치 부족)", "enter": "입장 능력치 충족", "claim": "보상 수령",
              "alt": "룬·쿠폰·보조재 사용", "aidwait": "선택 재료를 기다림"}
        evs = [{"seq": p, "t": c, "play": round(pl, 2), "day": dy, "kind": k, "kind_name": kn.get(k, k), "name": gn.get(o, f"레벨 {o}" if k == "level" else o),
                "lost": [gn.get(u, u) for u in ex] if k == "fail" and isinstance(ex, list) else None}
               for (p, c, pl, dy, k, _a, o, ex) in L.ev if lo < p <= hi or (p == lo == 0)]
        idn = E.identity(pack, rec)
        return {"run": rid, "cond": key[0], "cohort": key[1], "order": key[2], "idx": idx, "ch": i, "goal": goal, "seed": m["seed"], "rows": rows[:3000],
                "total_rows": len(rows), "events": evs, "enter": row["ch"][i][0] if i is not None else win[0] if goal else [0, 0, 1],
                "exit": row["ch"][i][1] if i is not None else win[1] if goal else row["end"], "end": row["end"], "fin": row["fin"],
                "identity_ok": all(v["ok"] for v in idn.values()), "items": sorted({(r["item"], r["item_name"]) for r in rows}, key=lambda x: x[1])}

    def export(self, rid):
        from ..tempo_xlsx import export_xlsx
        m = self._meta(rid)
        if m.get("state") != "done":
            raise ReviewError(409, "끝난 실행만 엑셀로 받을 수 있습니다", state=m.get("state"))
        cells = [(tuple(c), self._load(rid, f"cell{i}.json.gz")) for i, c in enumerate(m["cells"])]
        pairs = self._load(rid, "pairs.json.gz") if len(m["conds"]) > 1 else []
        return export_xlsx(m, cells, pairs), f"first_cycle_{rid}.xlsx"
