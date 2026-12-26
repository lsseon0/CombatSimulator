"""53차 강화 설계 웹 API: 단계 계산, 저장(판 충돌 확인), 성장 경로 적용, 경로 결과, 표본 한 명의 시도 원장, 엑셀 받기.

- 단계 계산은 growthsim.enhance, 경로 적용·원장은 growthsim.enhance_path, 경로 실행·집계는 tempo_api가 한다. 여기서 따로 셈하지 않는다.
- 저장한 안은 판마다 남는다. 연 뒤에 다른 곳에서 판이 바뀌었으면 409로 알리고 저장하지 않는다. 같은 요청 키는 한 번만 저장한다.
- 경로에 적용하면 원본은 그대로 두고 새 엑셀 원본을 만든다. 구하는 비용이 비어 있는 재료를 쓰는 안은 실행하지 않는다.
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
import uuid
from pathlib import Path

from .. import enhance as H
from .. import enhance_path as P
from .. import tempo as T
from .. import tempo_run as R
from .. import workbook as WB
from ..xlsx import SheetSpec, write_book
from .review_api import ReviewError

ID_RE = re.compile(r"^h-[a-f0-9]{12}$")
KEY_RE = re.compile(r"^[\w\-]{1,64}$")
TEXT = 2000


def _bad(e):
    raise ReviewError(400, str(e)) from None


class EnhanceAPI:
    def __init__(self, app, now):
        self.app, self.now = app, now
        root = Path(app.store.root) / "enhance"
        self.docs, self.links = root / "designs", root / "runs"
        for d in (self.docs, self.links):
            d.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self._sum = {}

    # ------------------------------------------------------------ 원본 · 계산
    def base(self, sid):
        res, meta = self.app.econ._source(sid)
        out = P.base_doc(res["pack"], meta, res["info"].get("game"))
        return out | {"shorts": H.SHORTS, "metrics": H.METRICS, "saved": self.list(sid)["designs"], "runs": self.runs(sid)["runs"]}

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

    def calc(self, b):
        d = self._design(b)
        try:
            return H.evaluate(d)
        except (H.DesignError, KeyError, TypeError) as e:
            _bad(e if isinstance(e, H.DesignError) else "설계 문서의 모양이 올바르지 않습니다")

    # ------------------------------------------------------------ 저장
    def _read(self, did):
        if not ID_RE.match(str(did or "")):
            raise ReviewError(400, "저장한 설계의 키 형식이 아닙니다")
        p = self.docs / f"{did}.json"
        if not p.exists():
            raise ReviewError(404, "저장한 설계가 없습니다")
        return json.loads(p.read_text(encoding="utf-8"))

    @staticmethod
    def _write(p, doc):
        tmp = p.with_suffix(".part")
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    def list(self, sid=None):
        out = []
        for p in self.docs.glob("h-*.json"):
            try:
                x = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            v = x["versions"][-1]
            out.append({"id": x["id"], "name": v["design"]["name"], "version": v["version"], "saved": v["saved"], "source": v["design"].get("source") or {}, "gear": v["design"]["gear"]["name"]})
        return {"designs": sorted(out, key=lambda x: x["saved"], reverse=True)}

    def open(self, did, version=None):
        x = self._read(did)
        v = x["versions"][-1] if not version else next((v for v in x["versions"] if str(v["version"]) == str(version)), None)
        if v is None:
            raise ReviewError(404, "없는 판입니다")
        src, now = v["design"].get("source") or {}, None
        if src.get("id"):                                     # 저장할 때의 원본과 지금 원본이 다르면 알린다(저장한 값은 그대로 연다)
            try:
                now = self.app.econ._source(src["id"])[1]["sha"]
            except ReviewError:
                now = None
        return {"id": x["id"], "version": v["version"], "latest": x["versions"][-1]["version"], "saved": v["saved"], "design": v["design"], "result": H.evaluate(v["design"]),
                "source_changed": bool(src.get("sha")) and now != src["sha"], "versions": [{"version": z["version"], "saved": z["saved"]} for z in x["versions"]]}

    def save(self, b):
        d, key = self._design(b), b.get("request_key")
        if not KEY_RE.match(str(key or "")):
            raise ReviewError(400, "request_key: 영문·숫자·_- 1~64자")
        if not str(d.get("name") or "").strip() or len(json.dumps(d, ensure_ascii=False)) > 200_000:
            raise ReviewError(400, "저장할 이름을 적어 주세요")
        for p in d["plans"]:
            if any(len(str(p.get(k) or "")) > TEXT for k in ("name", "memo", "hold")):
                raise ReviewError(400, f"메모는 {TEXT:,}자까지입니다")
        with self.lock:
            did = b.get("id")
            x = self._read(did) if did else {"id": "h-" + uuid.uuid4().hex[:12], "versions": []}
            hit = next((v for v in x["versions"] if v.get("key") == key), None) or next((v for y in ([] if did else self._all()) for v in y["versions"] if v.get("key") == key and (x := y)), None)
            if hit:                                           # 같은 요청을 다시 보냄(끊긴 뒤 재시도): 저장을 한 번 더 하지 않는다
                return {"id": x["id"], "version": hit["version"], "saved": hit["saved"], "again": True}
            last = x["versions"][-1]["version"] if x["versions"] else 0
            if did and b.get("base_version") != last:
                raise ReviewError(409, "연 뒤에 다른 곳에서 새 판을 저장했습니다. 새 이름으로 복사하거나 최신 판을 다시 여세요", conflict="version", latest=last)
            v = {"version": last + 1, "saved": self.now(), "key": key, "design": d}
            x["versions"].append(v)
            self._write(self.docs / f"{x['id']}.json", x)
        return {"id": x["id"], "version": v["version"], "saved": v["saved"], "again": False}

    def _all(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in self.docs.glob("h-*.json")]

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
        doc = {"run": job["run"], "source": {k: src.get(k) for k in ("id", "name", "label", "sha")}, "made": up["source"]["id"], "design": d, "base": base, "at": self.now(), "request_key": key, "skip": skip,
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

    # ------------------------------------------------------------ 내보내기
    def export(self, b):
        d = self._design(b)
        r = self.calc(b)
        path = None
        if b.get("run"):
            path = self.path(b["run"])
        return export_xlsx(d, r, b.get("names") or {}, path, self.now()), "enhance_design.xlsx"


def export_xlsx(d, r, names, path, now):
    out, nm = [], lambda k: names.get(k) or str(k).removeprefix("new:")
    vec = lambda v: " · ".join(f"{nm(k)} {q:,.6g}" for k, q in (v or {}).items()) or "-"  # noqa: E731

    def sheet(name, note, head, rows, widths=None):
        out.append(SheetSpec(name, [[(name, "title")], [(note, "note")], [], [(h, "header") for h in head]] + rows, widths=widths or {0: 22, 1: 20, 2: 20}, freeze=(5, 0)))
    s = d.get("source") or {}
    sheet("설계정보", "저장한 설계 문서와 같은 값이다. 어느 안이 낫다고 고르지 않는다", ["항목", "값"],
          [["이름", d["name"]], ["장비", d["gear"]["name"]], ["범위", f"+{d['from']} → +{d['to']}"], ["기준 원본", s.get("label")], ["원본 해시", s.get("sha")], ["계산 판", r["calc"]], ["받은 때", now],
           ["기준", "관찰만" if not d.get("crit") else f"{H.METRICS[d['crit']['metric']]} {d['crit'].get('tries') or ''} {d['crit'].get('value')}"]]
          + [[f"{a['name']} 재료", f"{a.get('full') or a['name']} · 보정 {a.get('up')}%p · {'제작' if a.get('get') == 'make' else '구입'} · {'기본 재료 대체(설계 가정)' if a.get('mode') == 'swap' else '추가 투입'} · 근거 {a.get('level') or '설계 입력'}"] for a in d["aids"].values()]
          + [[f"단가 · {nm(k)}", f"{p['v']:,.6g} ({'실제 구입비' if p.get('kind') == 'buy' else '평가 단가'}) {p.get('src') or ''}"] for k, p in (d.get("prices") or {}).items() if p.get("v") is not None], {0: 26, 1: 90})
    rows, tries = [], []
    for p in d["plans"]:
        x = r["plans"][p["id"]]
        for k, v in [*[(f"+{int(t) - 1}→+{t}", v) for t, v in x["steps"].items()], ("경로 전체", x["path"])]:
            if v.get("error"):
                rows.append([p["name"], k, v["error"]])
                continue
            m = v["money"] or {}
            rows.append([p["name"], k, None, v["tries"], v["p50"], v["p90"], v["p95"], v.get("sure"), vec(v["qty"]), vec({d["aids"][a]["item"]: q for a, q in v["aid"].items()}), vec(v["make"]), m.get("mean", "미산정"), m.get("p90", "미산정"), m.get("p95", "미산정"), p.get("memo"), p.get("hold")])
            for t in v.get("rows") or []:
                tries.append([p["name"], k, t["n"], t["base"] / 100, t["up"] / 100, t["rate"] / 100, t["reach"], t["cum"], t["spent"] if v["money"] else "미산정"])
    sheet("안비교", "단계는 하나씩 따로, 경로 전체는 이어진 분포에서 구한 값이다(단계별 P90을 더하지 않는다)", ["비교안", "범위", "쓸 수 없는 까닭", "평균 시도", "시도 P50", "시도 P90", "시도 P95", "확정까지 가는 비율", "기본 재료(실제 결제)", "선택 재료", "제작에 쓴 재료", "평균 총비용", "총비용 P90", "총비용 P95", "채택 까닭·감수한 비용", "보류 근거"],
          rows, {0: 18, 1: 14, 8: 50, 9: 30, 10: 50, 14: 40, 15: 40})
    sheet("차수별확률", "누적 성공률은 그 차수까지 성공한 사람의 비율이다", ["비교안", "단계", "시도", "기본 확률", "보정", "실제 확률", "이 시도까지 온 비율", "누적 성공률", "누적 지출(온 사람 기준)"], tries)
    rows = []
    for k, w in r["sweep"].items():
        for x in w.get("rows") or []:
            rows.append([d["aids"][k]["name"], x["up"] / 100, "입력값" if x["mine"] else None, x["sure"], x["tries"], x["p90"], x["p95"], x["aid"], x["per_try"], x["payable"] if x["payable"] is not None else "미산정"])
    sheet("보정폭비교", f"+{d['focus'] - 1}→+{d['focus']} 단계 하나", ["재료", "보정", "표시", "확정까지 가는 비율", "평균 시도", "시도 P90", "시도 P95", "평균 선택 재료", "1개가 줄여 주는 시도(회)", "기본 대비 낼 수 있는 단가"], rows)
    if path:
        P.path_sheets(sheet, path)
    return write_book(out, title=d["name"])
