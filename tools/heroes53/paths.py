"""53차 강화 자료의 성장 경로 실행: 강화안을 새 엑셀 원본의 실험 조건으로 옮겨 돌리고, 적용률·수지·시도별 원장을 센다.

화면이나 웹 주소가 아니다. tools/heroes53/run.py와 report.py가 쓴다. 원본은 그대로 두고 새 엑셀 원본을 만든다.
경로 적용·원장은 growthsim.enhance_path, 실행·집계는 tempo_api가 한다. 구하는 비용이 비어 있는 재료를 쓰는 안은 실행하지 않는다.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import re
import threading
import time
from pathlib import Path

from growthsim import enhance as H
from growthsim import enhance_path as P
from growthsim import tempo_run as R
from growthsim import workbook as WB
from growthsim.web.review_api import ReviewError


def _bad(e):
    raise ReviewError(400, str(e)) from None


class Paths:
    def __init__(self, app):
        self.app = app
        root = Path(app.store.root) / "enhance"
        self.links = root / "runs"
        self.links.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self._sum = {}

    # ------------------------------------------------------------ 원본
    def base(self, sid):
        res, meta = self.app.econ._source(sid)
        out = P.base_doc(res["pack"], meta, res["info"].get("game"))
        return out | {"shorts": H.SHORTS, "metrics": H.METRICS, "runs": self.runs(sid)["runs"]}

    @staticmethod
    def _design(b):
        d = b.get("design")
        try:
            H.check(d)
        except H.DesignError as e:
            _bad(e)
        except (TypeError, KeyError, AttributeError, ValueError):
            raise ReviewError(400, "설계 문서의 모양이 올바르지 않습니다") from None
        return d

    @staticmethod
    def _write(p, doc):
        tmp = p.with_suffix(".part")
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    # ------------------------------------------------------------ 성장 경로
    def apply(self, b):
        """고른 안들을 실험 조건으로 적은 새 엑셀 원본을 만들고 첫 회차 실행을 건다. 원본·재고·시작일·시드·표본은 모든 안이 같다."""
        d, key = self._design(b), b.get("request_key")
        for x in [json.loads(p.read_text(encoding="utf-8")) for p in self.links.glob("t-*.json")] if key else []:      # 같은 요청을 다시 보내면 새 원본도 실행도 만들지 않는다
            if x.get("request_key") == key:
                return {"run": x["run"], "job": self.app.tempo.job(x["run"]), "source": x["made"], "plans": x["plans"], "skip": x.get("skip") or {}, "again": True}
        src = d.get("source") or {}
        if not src.get("id"):
            raise ReviewError(400, "가상 예시는 원본과 이어지지 않아 성장 경로에 넣지 않습니다")
        tables, combat, res, meta = self.app.econ._tables(src["id"])
        if meta["sha"] != src.get("sha"):
            raise ReviewError(409, "이 설계를 만든 뒤 원본이 바뀌었습니다. 지금 원본으로 다시 여세요", conflict="source", sha=meta["sha"])
        ids = b.get("plans") or [p["id"] for p in d["plans"]]
        plans = [p for p in d["plans"] if p["id"] in ids]
        if not plans:
            raise ReviewError(400, "실행할 비교안을 고르세요")
        run = (res["economy"] or {}).get("run") or {}
        base = b.get("cond") or next(iter((run.get("main") or {}).get("conds") or [c["key"] for c in res["economy"]["experiments"]][:1]), None)
        names = P.base_doc(res["pack"], meta, res["info"].get("game"))["names"]
        skip = {p["id"]: why for p in plans if (why := P.apply_check(d, p, res["pack"]))}
        todo = [p for p in plans if p["id"] not in skip]
        if not todo:
            raise ReviewError(400, "성장 경로에 넣을 수 있는 안이 없습니다: " + next(iter(skip.values()))[0], skip=skip)
        try:
            T2, keys = P.apply_tables(d, todo, tables, res["pack"], names, base)
        except P.ApplyError as e:
            _bad(e)
        r = WB.compile_rows(T2, combat)
        if not r["pack"]:
            raise ReviewError(400, "설계안을 엑셀로 옮기는 중 오류가 나 실행하지 않았습니다: " + "; ".join(e["message"] for e in r["errors"][:3]))
        data = WB.write_source(T2, combat, r["pack"], title=r["pack"].get("title") or d["name"])
        up = self.app.roadmap.upload({"name": re.sub(r"\.xlsx$", "", str(meta.get("name") or "source")) + f" (강화 설계 {time.strftime('%m-%d %H%M%S')}).xlsx",
                                      "data": base64.b64encode(data).decode("ascii"), "parent": src["id"]})
        if not up["ok"]:
            raise ReviewError(400, "만든 원본에 검증 오류가 있어 실행하지 않았습니다: " + "; ".join(e["message"] for e in up["errors"][:3]))
        job = self.app.tempo.run({"source": up["source"]["id"], "keys": [k for _p, k in keys], "samples": b.get("samples", R.MAIN), "cohorts": b.get("cohorts") or run["cohorts"][:1],
                                  "seed": b.get("seed"), "request_key": b.get("request_key")})
        doc = {"run": job["run"], "source": {k: src.get(k) for k in ("id", "name", "label", "sha")}, "made": up["source"]["id"], "design": d, "base": base, "at": dt.datetime.now().isoformat(timespec="seconds"), "request_key": key, "skip": skip,
               "plans": [{"id": p["id"], "name": p["name"], "short": p.get("short") or "base", "key": H.path_key(d, p), "cond": k} for p, (_i, k) in zip(todo, keys)], "names": names | {f"enh_{k}": names[a["item"]] for k, a in d["aids"].items() if a["item"] in names}}
        with self.lock:
            self._write(self.links / f"{job['run']}.json", doc)
        return {"run": job["run"], "job": job, "source": up["source"]["id"], "plans": doc["plans"], "skip": skip}

    def _link(self, rid):
        p = self.links / f"{rid}.json"
        if not re.fullmatch(r"t-[a-f0-9]{16}", str(rid or "")) or not p.exists():
            raise ReviewError(404, "강화 설계에서 시작한 실행이 아닙니다")
        return json.loads(p.read_text(encoding="utf-8"))

    def runs(self, sid=None):
        """이 원본에서 시작한 실행과 안별 열쇠. 화면은 열쇠가 같은 안에만 결과를 붙인다."""
        sha = self.app.roadmap.compiled(sid)[1]["sha"] if sid else None
        out = []
        for p in sorted(self.links.glob("t-*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            x = json.loads(p.read_text(encoding="utf-8"))
            if sha and x["source"].get("sha") != sha:
                continue
            try:
                j = self.app.tempo.job(x["run"])
            except ReviewError:
                continue
            out.append({"run": x["run"], "at": x["at"], "state": j["state"], "name": x["design"]["name"], "plans": x["plans"]})
        return {"runs": out}

    def path(self, rid):
        """경로 결과: 안마다 실제 적용, 재료 수지, 목표별 시간. 끝난 실행만 센다."""
        x = self._link(rid)
        m = self.app.tempo._meta(rid)
        if m.get("state") != "done":
            raise ReviewError(409, "아직 끝나지 않은 실행입니다", state=m.get("state"))
        return P.path_doc(self.app.tempo, m, x, self._sum)

    def attempts(self, rid, cond, idx):
        x = self._link(rid)
        m = self.app.tempo._meta(rid)
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            raise ReviewError(400, "표본 번호는 정수") from None
        if not 0 <= idx < m["samples"]:
            raise ReviewError(400, f"표본 번호 0~{m['samples'] - 1}")
        if cond not in {p["cond"] for p in x["plans"]}:
            raise ReviewError(400, "이 실행에 없는 안입니다")
        return P.person_doc(self.app.tempo, m, x, cond, idx)
