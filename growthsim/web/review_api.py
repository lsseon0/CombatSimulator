"""성장·재화 검토 화면의 서버 쪽: 검토 기준 저장(버전), 실행 기록으로 판정·재화 관리표·새 성장 비용·캐릭터 비교.

- 기준은 webdata/criteria/<ID>.json에 버전 목록으로 저장한다. 게임 팩(goals)에는 넣지 않는다.
- 판정은 실행 폴더의 records.json.gz(표본별 원장·성장 시각)를 읽어 계산한다. 기록이 없는 예전 실행은
  「기록 부족 · 다시 실행 필요」로 답하고 수치를 만들어 내지 않는다.
- 사용자 입력은 데이터로만 쓴다(파일 경로·명령으로 해석하지 않는다). ID는 정해진 형식만 받는다.
"""
from __future__ import annotations

import copy
from collections import Counter
import csv
import gzip
import io
import json
import re
import threading
import uuid
from pathlib import Path

from .. import review as rv
from ..growth_compare import ROOT
from ..pack import describe, make_patch, merge_patch, player_styles

CID_RE = re.compile(r"^(ex_[a-z0-9_]{1,40}|[a-f0-9]{12})$")
EXAMPLE_DIR = ROOT / "packs" / "review"
MODE_LABEL = {"linked": "자동 플레이 재실행", "fixed_activity": "동일 활동 기록 재생"}


def _filter_recs(recs, b):
    """화면 공통 선택(첫 캐릭터·플레이 성향)으로 기록을 거른다. 모든 표·보고서가 이 함수 하나로 대상을 고른다."""
    ch = b.get("character")
    if ch and ch != "all":
        recs = [r for r in recs if r["main"] == ch]
    sty = b.get("style")
    if sty and sty != "all":
        recs = [r for r in recs if r.get("style") == sty]
    return recs


def _crit_for(crit, pack, b):
    """후보의 게임 데이터로 기준을 검사한다. 그 후보에 없는 항목만 가리키면 (None, 사유) — 그 후보에는 해당 없음.
    다른 오류는 칸별 사유와 함께 400."""
    try:
        return rv.validate(_with_filters(crit, b), pack), None
    except rv.CriteriaError as e:
        if all(x.get("code") == "missing_ref" for x in e.errors):
            refs = sorted({str(x.get("ref")) for x in e.errors})
            return None, "이 후보의 게임 데이터에 없는 항목(" + ", ".join(refs) + ")을 보는 기준이라 이 후보에는 해당 없음"
        raise ReviewError(400, "기준을 판정할 수 없습니다", errors=e.errors) from None


class ReviewError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def _read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _write(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


class ReviewAPI:
    def __init__(self, app, now):
        self.app = app
        self.now = now
        self.dir = Path(app.store.root) / "criteria"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._recs = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 게임 데이터
    def pack(self, sid):
        return self.app.studies.get(sid)["baseline_pack"]

    # ------------------------------------------------------------ 기준 저장(버전)
    def _examples(self, sid):
        f = EXAMPLE_DIR / f"{sid}.json"
        if not f.exists():
            return []
        out = []
        for d in _read(f).get("criteria", []):
            out.append({"id": d["id"], "study": sid, "label": d["label"], "example": True, "updated": None,
                        "revisions": [{"revision": d.get("revision", 1), "saved": None, "doc": d}]})
        return out

    def _path(self, cid):
        if not CID_RE.match(str(cid or "")) or cid.startswith("ex_"):
            raise ReviewError(400, "기준 ID가 올바르지 않습니다")
        return self.dir / f"{cid}.json"

    def list(self, sid):
        self.app.studies.get(sid)
        own = []
        for p in sorted(self.dir.glob("*.json")):
            if not CID_RE.match(p.stem):
                continue
            d = _read(p)
            if d.get("study") == sid and not d.get("deleted"):
                own.append(d)
        own.sort(key=lambda d: d.get("updated") or "", reverse=True)
        return [_brief(d) for d in self._examples(sid) + own]

    def get(self, cid, sid=None):
        if str(cid).startswith("ex_"):
            for s in ([sid] if sid else [p.stem for p in EXAMPLE_DIR.glob("*.json")]):
                for d in self._examples(s):
                    if d["id"] == cid:
                        return d
            raise ReviewError(404, "없는 예시 기준입니다")
        p = self._path(cid)
        if not p.exists():
            raise ReviewError(404, "없는 기준입니다")
        return _read(p)

    def doc_of(self, cid, revision=None, sid=None):
        d = self.get(cid, sid)
        revs = d["revisions"]
        if revision is None:
            return revs[-1]["doc"], revs[-1]["revision"]
        for r in revs:
            if r["revision"] == revision:
                return r["doc"], revision
        raise ReviewError(404, f"없는 기준 버전입니다: {revision}")

    def _pack_of(self, b):
        """검사에 쓸 게임 데이터: 실행과 후보를 주면 그 실행의 스냅숏, 아니면 게임의 기본 데이터."""
        if b.get("run"):
            st = self.app.store.status(b["run"])
            return self._pack_for(b["run"], b.get("cand") or st.get("baseline"))
        return self.pack(b.get("study"))

    def save(self, b):
        """새 기준 또는 새 버전. 예시 기준을 고쳐 저장하면 사본이 된다(예시 원본은 읽기 전용)."""
        sid = b.get("study")
        pack = self._pack_of(b)
        doc = b.get("doc")
        try:
            clean = rv.validate(doc, pack)
        except rv.CriteriaError as e:
            raise ReviewError(400, "검토 기준을 저장할 수 없습니다", errors=e.errors) from None
        if rv.is_empty_goal(clean):
            raise ReviewError(400, "빈 조건은 항상 성공합니다", errors=[{"path": "events", "message": "조건을 하나 이상 넣으세요"}])
        cid = b.get("id")
        if cid and str(cid).startswith("ex_"):
            cid = None                                 # 예시 → 사본으로 저장
        t = self.now()
        if cid:
            p = self._path(cid)
            if not p.exists():
                raise ReviewError(404, "없는 기준입니다")
            d = _read(p)
            if d.get("study") != sid:
                raise ReviewError(400, "다른 게임의 기준입니다")
            rev = d["revisions"][-1]["revision"] + 1
            clean.update(id=cid, revision=rev)
            d["revisions"].append({"revision": rev, "saved": t, "doc": clean, "note": str(b.get("note") or "")[:200]})
            d["label"], d["updated"] = clean["label"], t
        else:
            cid = uuid.uuid4().hex[:12]
            clean.update(id=cid, revision=1)
            if b.get("from"):
                clean["copied_from"] = str(b["from"])[:40]
            d = {"id": cid, "study": sid, "label": clean["label"], "created": t, "updated": t,
                 "revisions": [{"revision": 1, "saved": t, "doc": clean, "note": str(b.get("note") or "")[:200]}]}
        _write(self._path(cid), d)
        return _brief(d) | {"doc": clean}

    def check(self, b):
        """저장하지 않고 검사만(편집 창의 칸별 오류)."""
        pack = self._pack_of(b)
        try:
            clean = rv.validate(b.get("doc"), pack)
        except rv.CriteriaError as e:
            return {"ok": False, "errors": e.errors}
        if rv.is_empty_goal(clean):
            return {"ok": False, "errors": [{"path": "events", "message": "빈 조건은 항상 성공합니다: 조건을 하나 이상 넣으세요"}]}
        return {"ok": True, "errors": [], "describe": describe_doc(clean, pack)}

    def copy(self, cid, sid):
        src = self.get(cid, sid)
        doc = copy.deepcopy(src["revisions"][-1]["doc"])
        doc["label"] = (doc["label"] + " (사본)")[:80]
        doc.pop("id", None)
        return self.save({"study": src.get("study") or sid, "doc": doc, "from": cid})

    def delete(self, cid):
        p = self._path(cid)
        if not p.exists():
            raise ReviewError(404, "없는 기준입니다")
        d = _read(p)
        d["deleted"] = self.now()                      # 지운 기준도 파일은 남긴다(예전 결과의 기준 버전 추적)
        _write(p, d)
        return {"ok": True}

    def from_goal(self, sid, gid, pack=None):
        """게임 목표의 조건을 그대로 검토 기준으로 복사한다(목표 자체·진행 조건은 바꾸지 않는다).
        조건은 엔진 형식 그대로 두고(learned_count·companion_assigned·중첩 any 포함), 회차 목표는 그 회차 동안만,
        목표 대상 캐릭터의 상태로 판정한다(engine_view). 빠뜨리는 조건이 없다: 변환할 수 없으면 오류로 알린다."""
        pack = pack or self.pack(sid)
        g = pack["goals"].get(gid)
        if not g:
            raise ReviewError(404, "없는 게임 목표입니다")
        doc = goal_criteria(pack, gid)
        return doc | {"describe": describe_doc(doc, pack)}

    def from_goal_run(self, b):
        """실행에 쓴 후보 데이터(스냅숏)의 게임 목표로 기준을 만든다."""
        st = self.app.store.status(b["run"])
        pack = self._pack_for(b["run"], b.get("cand") or st.get("baseline"))
        return self.from_goal(st.get("study"), b.get("goal"), pack)

    # ------------------------------------------------------------ 예시 실행
    def review_spec(self, sid):
        """게임별 검토 예시 명세(packs/compare/<게임>_review.json). 기본 게임 데이터는 바꾸지 않고 후보는 오버레이로만 둔다."""
        game = self.app.studies.summary(sid).get("pack_info", {}).get("id") or sid
        f = ROOT / "packs" / "compare" / f"{sid}_review.json"
        if not f.exists():
            f = ROOT / "packs" / "compare" / f"{game}_review.json"
        return _read(f) if f.exists() else None

    def examples(self, sid):
        spec = self.review_spec(sid)
        styles = {k: (v.get("name") or v.get("label") or k) if isinstance(v, dict) else str(v) for k, v in player_styles(self.pack(sid)).items()}
        if not spec:
            return {"presets": [], "note": None, "styles": styles}
        return {"presets": [{"id": k, "label": v["label"], "candidates": v["candidates"], "runs": v["runs"],
                             "seeds": v["seeds"], "cohorts": v["cohorts"]} for k, v in (spec.get("presets") or {}).items()],
                "candidates": {k: c.get("label", k) for k, c in spec["candidates"].items()}, "note": spec.get("note"),
                "styles": styles}

    def example_run(self, b):
        """예시 후보(오버레이)로 자동 플레이를 실제로 돌린다. 결과는 「예시 실행」으로 표시돼 사용자 변경안과 섞이지 않는다."""
        sid = b.get("study")
        spec = self.review_spec(sid)
        if not spec:
            raise ReviewError(404, "이 게임에는 검토 예시가 없습니다")
        pre = (spec.get("presets") or {}).get(b.get("preset"))
        if not pre:
            raise ReviewError(400, "없는 예시입니다")
        cands = []
        for k in pre["candidates"]:
            c = spec["candidates"][k]
            patch = copy.deepcopy(c.get("patch") or {})
            for o in c.get("overlays", []):
                patch = _compose(patch, _read(ROOT / o))
            cands.append({"key": k, "label": c.get("label", k), "patch": patch})
        req = {"study": sid, "candidates": cands, "baseline": pre["candidates"][0], "cohorts": pre["cohorts"],
               "modes": ["linked"], "runs": pre["runs"], "seeds": pre["seeds"],
               "experiment_type": spec.get("experiment_type", "linked_unlock"), "records": True,
               "title": f"[예시] {pre['label']}"[:100], "example": {"preset": b.get("preset"), "label": pre["label"]}}
        if isinstance(b.get("criteria"), dict):
            req["criteria"] = b["criteria"]
        return self.app.create_run(req)

    # ------------------------------------------------------------ 실행 기록
    def runs(self, sid):
        out = []
        for st in self.app.store.list_runs():
            if st.get("study") != sid:
                continue
            d = self.app.store.run_dir(st["id"])
            out.append({"id": st["id"], "title": st.get("title"), "status": st.get("status"), "created": st.get("created"),
                        "labels": st.get("labels"), "baseline": st.get("baseline"), "cohorts": st.get("cohorts"),
                        "modes": st.get("modes"), "runs": st.get("runs"), "seeds": st.get("seeds"),
                        "styles": st.get("styles"), "records": (d / "records.json.gz").exists(),
                        "progress": st.get("progress"), "purpose": st.get("purpose"),
                        "criteria": st.get("criteria"), "engine": st.get("engine"), "base_pack": st.get("base_pack"),
                        "candidate_sha": st.get("candidate_sha"), "sources": st.get("sources"),
                        "example": st.get("example"), "error": st.get("error"),
                        "growth_check": st.get("growth_check")})
        return out

    def records(self, rid):
        st = self.app.store.status(rid)
        if st["status"] != "done":
            raise ReviewError(409, f"실행이 끝나지 않았습니다({st['status']})")
        p = self.app.store.run_dir(rid) / "records.json.gz"
        if not p.exists():
            raise ReviewError(409, "기록 부족: 이 실행은 표본별 거래·성장 기록을 남기기 전에 만들어졌습니다. "
                                   "같은 조건으로 다시 실행하면 기준을 판정할 수 있어요.", needs_rerun=True)
        key = (rid, p.stat().st_mtime)
        with self._lock:
            if key not in self._recs:
                if len(self._recs) >= 3:
                    self._recs.clear()
                with gzip.open(p, "rt", encoding="utf-8") as f:
                    self._recs[key] = json.load(f)["records"]
            return self._recs[key], st

    def _cell(self, b, cand_key="cand"):
        rid = b.get("run")
        recs, st = self.records(rid)
        mode = b.get("mode") or (st.get("modes") or ["linked"])[0]
        if mode not in recs:
            raise ReviewError(400, f"이 실행에는 「{MODE_LABEL.get(mode, mode)}」 기록이 없습니다")
        cand = b.get(cand_key) or st["baseline"]
        cohort = b.get("cohort") or "all"
        cells = [k for k in recs[mode] if k.split("|")[0] == cand and (cohort == "all" or k.split("|")[1] == cohort)]
        if not cells:
            raise ReviewError(400, f"후보 {cand} · 플레이 그룹 {cohort} 기록이 없습니다")
        out = [r for k in cells for r in recs[mode][k]]
        out = _filter_recs(out, b)
        return out, st, mode, cand

    def _pack_for(self, rid, cand):
        """실행에 쓴 후보 팩(스냅숏). 실행 뒤 편집과 무관하게 그 실행의 데이터로 판정한다."""
        return self.app.run_pack(f"run:{rid}", cand)["pack"]

    def _crit(self, b, sid):
        if isinstance(b.get("criteria"), dict):
            return b["criteria"], None
        if b.get("criteria_id"):
            doc, rev = self.doc_of(b["criteria_id"], b.get("revision"), sid)
            return doc, rev
        return None, None

    # ------------------------------------------------------------ 판정
    def evaluate(self, b):
        recs, st, mode, cand = self._cell(b)
        pack = self._pack_for(b["run"], cand)
        crit, rev = self._crit(b, st["study"])
        if not crit:
            raise ReviewError(400, "검토 기준을 고르세요")
        crit = _with_filters(crit, b)
        try:
            res = rv.evaluate_candidate(crit, recs, pack)
        except rv.CriteriaError as e:
            raise ReviewError(400, "기준을 판정할 수 없습니다", errors=e.errors) from None
        try:
            res["describe"] = describe_doc(rv.validate(crit, pack), pack)
        except rv.CriteriaError:
            res["describe"] = {}
        res["filters"] = (crit.get("population") or {}).get("filter_note")
        rows, row_err = {}, {}
        for k in (st.get("labels") or {}):           # 후보마다 그 후보의 게임 데이터로 따로 검사·판정
            try:
                rr, _st, _m, _c = self._cell({**b, "cand": k})
                rows[k] = rv.evaluate_candidate(crit, rr, self._pack_for(b["run"], k))
            except rv.CriteriaError as e:            # 그 후보에서만 틀린 기준: 이유를 남기고 다른 후보는 계속
                row_err[k] = e.errors
            except ReviewError as e:
                row_err[k] = [{"path": "", "message": str(e)}]
        return {"result": res, "by_candidate": rows, "candidate_errors": row_err, "status_labels": rv.COMMON_STATUS, "meta": self._meta(st, mode, cand, b, rev),
                "names": _names(pack)}

    def _meta(self, st, mode, cand, b, rev=None):
        return {"run": st["id"], "title": st.get("title"), "mode": mode, "mode_label": MODE_LABEL.get(mode, mode),
                "cand": cand, "labels": st.get("labels"), "baseline": st.get("baseline"), "cohort": b.get("cohort") or "all",
                "cohorts": st.get("cohorts"), "seeds": st.get("seeds"), "runs_per_seed": st.get("runs"),
                "styles": st.get("styles") or {}, "engine": st.get("engine"), "base_pack": st.get("base_pack"),
                "candidate_sha": st.get("candidate_sha"), "created": st.get("created"), "example": st.get("example"),
                "sources": st.get("sources"), "horizon": st.get("horizon"),
                "criteria_revision": rev, "settings": st.get("settings")}

    def wallet(self, b):
        recs, st, mode, cand = self._cell(b)
        pack = self._pack_for(b["run"], cand)
        T, clock, cycle = _time(b)
        crit, _rev = self._crit(b, st["study"])
        crit_na = None
        ev = b.get("event")
        if crit:
            crit, crit_na = _crit_for(crit, pack, b)
            if crit:
                ev = ev or next((m.get("event") for m in crit["metrics"] if m.get("event")), None)
            else:
                ev = None
        out = rv.wallet(recs, pack, T, clock, cycle, crit, ev)
        comp = None
        if b.get("comp") and b["comp"] != cand:
            r2, _s, _m, _c = self._cell(b, "comp")
            comp = rv.wallet(r2, self._pack_for(b["run"], b["comp"]), T, clock, cycle, crit, ev)
        checks = [rv.ledger_check(r) for r in recs]
        bad = sum(1 for c in checks for v in c.values() if not v["ok"])
        items = _items(recs, pack, T, clock, cycle)
        return {"table": out, "compare": comp, "criteria_na": crit_na,
                "ledger": {"people": len(recs), "rows": sum(len(c) for c in checks), "mismatch": bad},
                "items": items, "meta": self._meta(st, mode, cand, b), "names": _names(pack)}

    def wallet_detail(self, b):
        recs, st, mode, cand = self._cell(b)
        pack = self._pack_for(b["run"], cand)
        cur = b.get("currency")
        if cur not in pack["currencies"]:
            raise ReviewError(400, "없는 재화입니다")
        T, clock, cycle = _time(b)
        crit, _rev = self._crit(b, st["study"])
        crit_na = None
        ev = b.get("event")
        if crit:
            crit, crit_na = _crit_for(crit, pack, b)
            if crit:
                ev = ev or next((m.get("event") for m in crit["metrics"] if m.get("event")), None)
            else:
                ev = None
        d = rv.wallet_detail(recs, pack, cur, T, clock, cycle, crit, ev)
        if b.get("comp") and b["comp"] != cand:
            r2, _s, _m, _c = self._cell(b, "comp")
            p2 = self._pack_for(b["run"], b["comp"])
            if cur in p2["currencies"]:
                R2 = [rv.Rec(r, p2) for r in r2]
                d["compare_series"] = rv.wallet_series(R2, cur, clock, cycle, max(T, 1), d["series"]["step"])
                d["compare"] = {k: v for k, v in rv.wallet_detail(r2, p2, cur, T, clock, cycle).items()
                                if k in ("earned", "spent", "balance", "zero", "observed")}
        d["names"] = _names(pack)
        d["criteria_na"] = crit_na
        d["rules"] = _rules_of(pack, cur)
        subj = None
        if crit:
            s0 = (crit.get("population") or {}).get("subject")
            subj = s0 if s0 and s0 != "first_character" else None
        # 기준이 보는 성장을 먼저, 그다음 이 재화를 많이 쓴 성장 순(최대 8개)
        mine = []

        def walk(c):
            if isinstance(c, dict):
                if c.get("investment") and c["investment"] not in mine:
                    mine.append(c["investment"])
                for v in c.values():
                    walk(v)
            elif isinstance(c, list):
                for v in c:
                    walk(v)
        for e in (crit or {}).get("events", {}).values():
            walk(rv.event_conds(e))
        spend = {x["id"]: x["per_player"] for x in d["sinks"]}
        uses = sorted(d["rules"]["use"], key=lambda u: (u["investment"] not in mine, -spend.get(u["investment"], 0)))
        d["costs"] = [rv.cost_history(recs, pack, u["investment"], T, clock, cycle, subj) for u in uses[:8]]
        return d

    def cost_history(self, b):
        recs, st, mode, cand = self._cell(b)
        pack = self._pack_for(b["run"], cand)
        T, clock, cycle = _time(b)
        if b.get("investment") not in pack["investments"]:
            raise ReviewError(400, "없는 성장입니다")
        out = rv.cost_history(recs, pack, b["investment"], T, clock, cycle)
        out["names"] = _names(pack)
        return out

    def price(self, b):
        recs, st, mode, cand = self._cell(b)
        pack = self._pack_for(b["run"], cand)
        T, clock, cycle = _time(b)
        crit, _rev = self._crit(b, st["study"])
        if crit:
            crit, crit_na = _crit_for(crit, pack, b)
        protect = [i for i in (b.get("protect") or []) if i in pack["investments"]]
        ranges = b.get("ranges") or {}
        if not isinstance(ranges, dict) or not ranges:
            raise ReviewError(400, "비용 재화와 범위를 정하세요")
        clean = {}
        for c, r in ranges.items():
            if c not in pack["currencies"]:
                raise ReviewError(400, f"없는 재화: {c}", errors=[{"path": f"ranges.{c}", "message": "없는 재화"}])
            if (pack["currencies"][c].get("kind") == "progress" or pack["currencies"][c].get("spendable") is False):
                raise ReviewError(400, "누적 기록은 비용으로 쓸 수 없습니다",
                                  errors=[{"path": f"ranges.{c}", "message": "누적 기록은 비용으로 쓸 수 없습니다"}])
            if (not isinstance(r, list) or len(r) != 2 or any(isinstance(x, bool) or not isinstance(x, int) for x in r)
                    or r[0] < 0 or r[1] < r[0] or r[1] > 999):
                raise ReviewError(400, "범위는 0 이상 정수 [최소, 최대]", errors=[{"path": f"ranges.{c}", "message": "0 이상 정수, 최소 ≤ 최대"}])
            clean[c] = r
        rr = b.get("rate_range")
        if rr is not None and (not isinstance(rr, list) or len(rr) != 2 or not 0 <= rr[0] <= rr[1] <= 1):
            raise ReviewError(400, "목표 구매 가능률은 0~100%", errors=[{"path": "rate_range", "message": "0~100%, 최소 ≤ 최대"}])
        ev = b.get("eligible_event")
        if ev and (not crit or ev not in crit["events"]):
            raise ReviewError(400, "대상 사건이 기준에 없습니다")
        g = b.get("growth") or {}
        unlock, uerr = {}, []
        if g.get("actor"):
            if g["actor"] not in (pack.get("actors") or {}):
                uerr.append({"path": "actor", "message": "없는 캐릭터"})
            unlock["actor"] = g["actor"]
        req = g.get("requires") or []
        if not isinstance(req, list) or any(r not in pack["investments"] for r in req):
            uerr.append({"path": "requires", "message": "선행 성장은 있는 성장 ID 목록"})
        else:
            unlock["requires"] = req
        if g.get("cycle") not in (None, ""):
            mc = (pack.get("campaign") or {}).get("max_cycles", 1)
            if isinstance(g["cycle"], bool) or not isinstance(g["cycle"], int) or not 1 <= g["cycle"] <= mc:
                uerr.append({"path": "cycle", "message": f"해금 회차: 1~{mc}"})
            else:
                unlock["cycle"] = g["cycle"]
        if uerr:
            raise ReviewError(400, "해금 조건을 확인하세요", errors=uerr)
        try:
            res = rv.price_search(recs, pack, T, clean, rr, eligible_event=ev, crit=crit, protect=protect,
                                  clock=clock, cycle=cycle, unlock=unlock)
        except rv.CriteriaError as e:
            raise ReviewError(400, "조합을 계산할 수 없습니다", errors=e.errors) from None
        res["contention"] = rv.contention(pack, {c: 1 for c in clean})
        res["protect"] = [{"id": i, "name": pack["investments"][i].get("name", i),
                           "cost": pack["investments"][i].get("cost", {})} for i in protect]
        res["meta"] = self._meta(st, mode, cand, b)
        res["names"] = _names(pack)
        res["note"] = ("현재 재고 기준 구매 가능 인원입니다. 실제 구매율은 새 성장을 넣은 게임 데이터로 자동 플레이를 "
                       "다시 실행해야 알 수 있어요. 이 계산은 원장과 결과를 바꾸지 않습니다.")
        res["inputs"] = {"run": b.get("run"), "cand": cand, "T": T, "clock": clock, "cycle": cycle, "ranges": clean,
                         "protect": protect, "unlock": unlock, "eligible_event": ev, "cohort": b.get("cohort") or "all",
                         "character": b.get("character") or "all"}
        return res

    def actions(self, b):
        """캐릭터 비교: 첫 캐릭터별 기준 판정, 선택 기술 단계·장착 후 세 활동, 부족률·경합."""
        recs, st, mode, cand = self._cell({**b, "character": "all"})
        pack = self._pack_for(b["run"], cand)
        crit, _rev = self._crit(b, st["study"])
        actors = sorted({r["main"] for r in recs})
        ch = b.get("character")
        if ch and ch != "all":
            actors = [a for a in actors if a == ch]
        names = _names(pack)
        groups = (pack.get("policies") or {}).get("groups") or {}
        goal_mods = {g.get("evaluation_actor"): [i for i in g.get("priority_first") or []
                                                 if ((pack["investments"].get(i) or {}).get("mod") or {}).get("kind") == "variant"]
                     for g in groups.values()}
        dl = b.get("deadline")
        out = []
        for a in actors:
            mine = [r for r in recs if r["main"] == a]
            mods = goal_mods.get(a) or [i for i, inv in pack["investments"].items()
                                       if inv.get("actor") == a and (inv.get("mod") or {}).get("kind") == "variant"]
            alts = set(mods)
            for i in list(mods):
                g = (pack["investments"][i].get("mod") or {}).get("group")
                alts |= {x for x, inv in pack["investments"].items() if (inv.get("mod") or {}).get("group") == g
                         and (inv.get("mod") or {}).get("kind") == "variant"}
            mods = sorted(alts, key=lambda x: list(pack["investments"]).index(x))
            goal = next((g for g in pack["goals"].values() if g.get("actor") == a and g.get("group")), None)
            gdl = dl if dl is not None else (goal["deadline"]["value"] if goal else None)
            clock = "cycle_minutes" if goal and goal["deadline"]["unit"] == "cycle_minutes" and dl is None else "play_minutes"
            fun = rv.action_funnel(mine, pack, a, mods, gdl, clock, goal.get("cycle") if goal else None)
            row = {"actor": a, "name": names["actors"].get(a, a), "assigned": len(mine), "funnel": fun,
                   "mods": [{"id": m, "name": pack["investments"][m].get("name", m),
                             "cost": pack["investments"][m].get("cost", {})} for m in mods],
                   "deadline": gdl, "clock": clock}
            if crit:
                cc = _with_filters(crit, {**b, "character": a})
                if (cc.get("population") or {}).get("empty"):
                    row["criteria"] = {"overall": "no_target", "overall_label": "대상 없음", "metrics": [],
                                       "population": 0, "reason": cc["population"].get("filter_note")}
                    cc = None
            if crit and cc:
                try:
                    row["criteria"] = rv.evaluate_candidate(cc, mine, pack)
                except rv.CriteriaError as e:
                    row["criteria"] = {"overall": "error", "overall_label": "계산 불가", "metrics": [],
                                       "errors": e.errors}
            # 경합: 이 캐릭터의 선택 기술이 다른 성장 비용을 지키느라 보류된 적이 있는 인원(무엇을 지켰는지 함께)
            kept = Counter()
            held = 0
            for r in mine:
                hit = False
                for i in mods:
                    for k in (r.get("holds") or {}).get(i) or {}:
                        if k.startswith("reserve") or k.startswith("protect"):
                            hit = True
                    for reason in (((r.get("hold_detail") or {}).get(i) or {}).values()):
                        for dd in (reason.values() if isinstance(reason, dict) else []):
                            for f in (dd.get("for") or [] if isinstance(dd, dict) else []):
                                kept[f] += 1
                held += hit
            row["contention"] = held
            row["contention_for"] = [{"id": k, "name": names["investments"].get(k, k), "count": n}
                                     for k, n in kept.most_common(5)]
            out.append(row)
        return {"actors": out, "meta": self._meta(st, mode, cand, b), "names": names,
                "note": "장착 뒤 그 캐릭터가 참가한 처음 세 활동의 기록입니다(실패한 활동 포함). 후속 행동 성공률로 "
                        "전투 시간 단축·승률·재미를 추정하지 않습니다."}

    def changes(self, b):
        """검토 중인 후보의 원본 대비 변경점(실행 스냅숏 기준)과 원본이 실행 뒤 바뀌었는지(오래된 결과 표시)."""
        st = self.app.store.status(b["run"])
        cand = b.get("cand") or st.get("baseline")
        sid = st.get("study")
        bp = self.app.studies.get(sid)["baseline_pack"]
        pk = self._pack_for(b["run"], cand)
        rows = change_list(bp, pk, 200)
        from ..growth_batch import pack_sha256
        cur = pack_sha256(bp)
        return {"cand": cand, "label": (st.get("labels") or {}).get(cand, cand), "changes": rows,
                "patch": make_patch(bp, pk),
                "base_changed": (st.get("base_pack") or {}).get("sha256") not in (None, cur),
                "source": (st.get("sources") or {}).get(cand) or {}, "example": st.get("example")}

    def growth_report(self, b):
        """새 성장 실제 구매율 보고서: 같은 시드·표본으로 돌린 「원래 후보」와 「새 성장을 넣은 후보」를 비교한다.
        ① 새 성장 자체 성과 ② 기존 성장에 준 영향 ③ 가늠값과 실제값의 차이와 이유. 원래 후보에 없는 항목은 「해당 없음」."""
        rid = b.get("run")
        recs_all, st = self.records(rid)
        gc = st.get("growth_check") or {}
        ctx = gc.get("context") or {}
        iid = b.get("investment") or gc.get("investment")
        new_k = b.get("new") or gc.get("new") or "NEW"
        base_k = b.get("base") or gc.get("base") or st.get("baseline")
        mode = (st.get("modes") or ["linked"])[0]
        est = gc.get("estimate") or {}
        # 대상·시각: 화면에서 보낸 값, 없으면 가격 탐색 때 저장한 값. 보고서의 모든 수치가 이 하나의 조건을 쓴다.
        pick_ = lambda k, d=None: b[k] if b.get(k) not in (None, "") else ctx.get(k, est.get(k, d))
        sel = {"cohort": pick_("cohort", "all"), "character": pick_("character", "all"), "style": pick_("style", "all")}
        T = pick_("T", 150)
        clock = pick_("clock", "play_minutes")
        cycle = pick_("cycle") if clock == "cycle_minutes" else None
        try:
            T = float(T)
        except (TypeError, ValueError):
            raise ReviewError(400, "평가 시각이 올바르지 않습니다") from None
        cohort = sel["cohort"]
        pick = lambda k: _filter_recs([r for kk, rr in recs_all[mode].items() if kk.split("|")[0] == k
                                       and (cohort in (None, "all") or kk.split("|")[1] == cohort) for r in rr], sel)
        rn, rb = pick(new_k), pick(base_k)
        if not rn or not rb:
            raise ReviewError(400, "고른 대상(플레이 그룹·첫 캐릭터·성향)에 해당하는 기록이 두 후보 중 하나에 없습니다 — 대상 없음")
        pn, pb = self._pack_for(rid, new_k), self._pack_for(rid, base_k)
        if iid not in pn["investments"]:
            raise ReviewError(400, "새 성장이 이 실행의 데이터에 없습니다")
        Rn = [rv.Rec(r, pn) for r in rn]
        Rb = [rv.Rec(r, pb) for r in rb]
        inv = pn["investments"][iid]
        own = rv.cost_history(Rn, pn, iid, T, clock, cycle)
        # 평가 시각까지(포함)의 구매 시각·비용 소비. 분모 = 그 시각을 관측한 대상 인원(own["observed"]).
        times, spent, run_times, run_spent = [], Counter(), [], Counter()
        obs_T = rv._observed(Rn, T, clock, cycle)
        for R, o in obs_T:
            a = inv.get("actor") or R.main
            done = R.inv(a, iid)[2]
            if rv.by(done, o + T) and done >= o - rv.EPS:
                times.append(done - o)
            for x in R.paid(iid):
                if x[0] <= o + T + rv.EPS:
                    spent[x[2]] += x[3]
        obs_all = rv._observed(Rn, 0, clock, cycle)
        for R, o in obs_all:                      # 관측 끝까지(참고, 평가 시각 기준과 구분)
            a = inv.get("actor") or R.main
            done = R.inv(a, iid)[2]
            if done is not None:
                run_times.append(done - o)
            for x in R.paid(iid):
                run_spent[x[2]] += x[3]
        q = lambda p: rv.quantile(times, p) if times else None
        eff = rv.effect_stages(Rn, pn, iid, T, clock, cycle)
        bought_T = own["invested"]
        unlocked_T = own["prereq"]
        nT = own["observed"]
        own_out = {"investment": iid, "name": inv.get("name", iid), "cost": inv.get("cost", {}),
                   "kind": eff["kind"], "T": T, "clock": clock, "cycle": cycle, "observed": nT,
                   "unlocked": unlocked_T, "secured": own["secured"], "investable": own["investable"],
                   "bought": bought_T,
                   "rate_unlocked": bought_T / unlocked_T if unlocked_T else None,
                   "rate_all": bought_T / nT if nT else None,
                   "time": {"mean": sum(times) / len(times) if times else None, "p10": q(0.1), "p50": q(0.5),
                            "p90": q(0.9)},
                   "causes": {"locked": nT - unlocked_T, "cost_short": own["short_at_T"],
                              "investable_not_bought": max(0, own["investable"] - bought_T)},
                   "spent_total": dict(spent),
                   "spent_per_player": {c: v / nT for c, v in spent.items()} if nT else {},
                   "whole_run": {"observed": len(obs_all), "bought": len(run_times),
                                 "spent_total": dict(run_spent),
                                 "spent_per_player": {c: v / len(obs_all) for c, v in run_spent.items()} if obs_all else {},
                                 "note": "관측 끝까지(평가 시각 이후 포함) · 참고용"},
                   "effect": {"kind": eff["kind"], "applied": eff["applied"], "stages": eff["stages"],
                              "notes": eff["notes"]},
                   "history": own}
        # 기존 성장 영향: 같은 시각 기준 투자율·중앙 시각(두 후보 모두에 있는 성장만 비교)
        impact = []
        for k, d in pb["investments"].items():
            if k not in pn["investments"]:
                continue
            a = self._inv_stats(Rb, k, d, T, clock, cycle)
            c = self._inv_stats(Rn, k, pn["investments"][k], T, clock, cycle)
            if a["rate"] is None and c["rate"] is None:
                continue
            # 한쪽이 관측 0명(None)이면 차이를 0으로 만들지 않는다: 차이 「해당 없음」
            dr = (c["rate"] - a["rate"]) if a["rate"] is not None and c["rate"] is not None else None
            dt = (c["p50"] - a["p50"]) if a["p50"] is not None and c["p50"] is not None else None
            if dr is not None and abs(dr) < 1e-9 and (dt is None or abs(dt) < 1e-9):
                continue
            impact.append({"investment": k, "name": d.get("name", k), "actor": d.get("actor"),
                           "rate_base": a["rate"], "rate_new": c["rate"], "rate_diff": dr,
                           "hit_base": a["hit"], "hit_new": c["hit"], "n_base": a["n"], "n_new": c["n"],
                           "p50_base": a["p50"], "p50_new": c["p50"], "p50_diff": dt,
                           "shares_cost": bool(set(d.get("cost") or {}) & set(inv.get("cost") or {}))})
        impact.sort(key=lambda x: (-abs(x["rate_diff"] if x["rate_diff"] is not None else 0),
                                   -abs(x["p50_diff"] if x["p50_diff"] is not None else 0)))
        # 재화: 새 성장 비용 재화의 잔고·잔고 0·회차 이월
        curs = {}
        for cur in inv.get("cost") or {}:
            wb = rv.wallet(Rb, pb, T, clock, cycle)
            wn = rv.wallet(Rn, pn, T, clock, cycle)
            rb_ = next((r for r in wb["rows"] if r["currency"] == cur), None)
            rn_ = next((r for r in wn["rows"] if r["currency"] == cur), None)
            row = {"currency": cur, "name": pn["currencies"][cur].get("name", cur),
                   "balance_base": rb_ and rb_["balance"], "balance_new": rn_ and rn_["balance"],
                   "zero_base": rb_ and rb_["zero"], "zero_new": rn_ and rn_["zero"],
                   "spent_base": rb_ and rb_["spent"], "spent_new": rn_ and rn_["spent"]}
            mc = (pn.get("campaign") or {}).get("max_cycles", 1)
            if mc > 1:
                cb = next((r for r in rv.wallet(Rb, pb, 0, "cycle_minutes", 2)["rows"] if r["currency"] == cur), None)
                cn = next((r for r in rv.wallet(Rn, pn, 0, "cycle_minutes", 2)["rows"] if r["currency"] == cur), None)
                row["carry_base"] = cb and cb["opening"]
                row["carry_new"] = cn and cn["opening"]
            curs[cur] = row
        # 경합: 새 성장 비용을 지키느라(또는 새 성장 때문에) 다른 성장이 보류된 인원
        held = Counter()
        for R in Rn:
            for k, why in (R.r.get("hold_detail") or {}).items():
                for reason in (why.values() if isinstance(why, dict) else []):
                    for dd in (reason.values() if isinstance(reason, dict) else []):
                        if isinstance(dd, dict) and iid in (dd.get("for") or []):
                            held[k] += 1
        # 가늠값과 실제값
        why = []
        rate = own_out["rate_unlocked"]
        if est.get("rate") is not None and rate is not None:
            if own_out["causes"]["investable_not_bought"]:
                why.append(f"살 수 있었지만 그 시각까지 사지 않은 사람 {own_out['causes']['investable_not_bought']}명: "
                           "우선순위상 다른 성장을 먼저 샀거나 지출을 보류했습니다")
            if any(x["shares_cost"] and x["rate_diff"] is not None and x["rate_diff"] < 0 for x in impact):
                why.append("같은 재화를 쓰는 기존 성장과 경합했습니다(가늠은 다른 성장의 구매를 반영하지 않음)")
            if own_out["causes"]["cost_short"]:
                why.append(f"선행은 갖췄지만 비용이 모자라 기다린 사람 {own_out['causes']['cost_short']}명")
            if not why:
                why.append("가늠은 원래 후보의 재고로 계산했고, 실제 실행에서는 새 성장 때문에 이후 경로가 달라질 수 있습니다")
        return {"own": own_out, "impact": impact[:30], "impact_total": len(impact), "currencies": curs,
                "contention": [{"investment": k, "name": pn["investments"].get(k, {}).get("name", k), "count": n}
                               for k, n in held.most_common(8)],
                "estimate": est, "actual_rate": rate, "estimate_gap": (rate - est["rate"]) if est.get("rate") is not None and rate is not None else None,
                "why": why, "base": base_k, "new": new_k, "labels": st.get("labels"),
                "not_in_base": [k for k in pn["investments"] if k not in pb["investments"]],
                "names": _names(pn), "meta": self._meta(st, mode, new_k, b),
                "context": {**sel, "T": T, "clock": clock, "cycle": cycle, "people_new": len(rn), "people_base": len(rb),
                            "observed_T": nT, "seeds": st.get("seeds"), "runs_per_seed": st.get("runs"),
                            "styles": st.get("styles") or {}},
                "price_context": ctx,
                "context_mismatch": [k for k in ("cohort", "character", "style", "T", "clock", "cycle")
                                     if k in ctx and ctx.get(k) not in (None, "")
                                     and str(ctx[k]) != str({**sel, "T": T, "clock": clock, "cycle": cycle}[k])
                                     and not (k == "T" and float(ctx[k]) == T)]}

    @staticmethod
    def _inv_stats(Rs, k, d, T, clock, cycle):
        obs = rv._observed(Rs, T, clock, cycle)
        n = len(obs)
        ts = []
        hit = 0
        for R, o in obs:
            done = R.inv(d.get("actor") or R.main, k)[2]
            if done is not None and done <= o + T + rv.EPS:
                hit += 1
                ts.append(done - o)
        return {"rate": hit / n if n else None, "p50": rv.median(ts) if ts else None, "hit": hit, "n": n}

    def export_rows(self, b):
        """비교표 CSV: 후보별 기준 측정값·판정과 실행 정보(게임 데이터 버전·엔진·시드·표본·정책·기준 버전)."""
        res = self.evaluate(b)
        meta = res["meta"]
        rows = []
        for k, r in res["by_candidate"].items():
            for m in r["metrics"]:
                rows.append({"candidate": k, "label": (meta["labels"] or {}).get(k, k), "metric": m["label"],
                             "kind": m["kind"], "value": m.get("value"), "lo": m.get("lo"), "hi": m.get("hi"),
                             "n": m.get("n"), "achieved": m.get("achieved"), "unresolved": m.get("unresolved"),
                             "min": m.get("min"), "max": m.get("max"), "verdict": m["verdict_label"],
                             "mode": meta["mode_label"], "cohort": meta["cohort"], "style": (meta["styles"] or {}).get(k),
                             "seeds": " ".join(map(str, meta["seeds"] or [])), "runs_per_seed": meta["runs_per_seed"],
                             "engine": _engine_label(meta["engine"]),
                             "pack_sha256": (meta["candidate_sha"] or {}).get(k),
                             "criteria": r["label"], "criteria_revision": r.get("revision")})
        return rows


EXPORT_COLUMNS = ["candidate", "label", "metric", "kind", "value", "lo", "hi", "n", "achieved", "unresolved", "min", "max",
                  "verdict", "mode", "cohort", "style", "seeds", "runs_per_seed", "engine", "pack_sha256", "criteria",
                  "criteria_revision"]


def _engine_label(e):
    if not isinstance(e, dict):
        return e
    return f"{e.get('package_version', '')} {str(e.get('commit') or '')[:10]}{' (수정됨)' if e.get('dirty') else ''}".strip()


def _compose(a, b):
    """두 병합 패치를 하나로(뒤 패치 우선, null 삭제 표시는 그대로 남긴다)."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return copy.deepcopy(b)
    out = copy.deepcopy(a)
    for k, v in b.items():
        out[k] = _compose(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else copy.deepcopy(v)
    return out


def _brief(d):
    last = d["revisions"][-1]
    return {"id": d["id"], "study": d.get("study"), "label": d["label"], "example": bool(d.get("example")),
            "updated": d.get("updated"), "revision": last["revision"], "revisions": len(d["revisions"]),
            "doc": last["doc"]}


def goal_criteria(pack, gid):
    """게임 목표 → 검토 기준 문서. 필수 성장 + 목표 조건(엔진 형식 그대로) + 회차 범위 + 대상 캐릭터 + 사전 배정 그룹."""
    g = pack["goals"][gid]
    conds = [{"type": "invested", "investment": i} for i in g.get("required_investments", [])]
    t = g.get("target") or {}
    typ = t.get("type")
    if typ == "conditions":
        conds += copy.deepcopy(t.get("all") or [])
    elif typ == "build":
        conds.append({"type": "build", "build": t["build"]})
    elif typ == "milestone":
        conds.append({"type": "milestone", "milestone": t["milestone"]})
    elif typ == "gear_tier":
        conds.append({"type": "gear_tier", "slot": t["slot"], "min": t["min"]})
    elif "stat" in t:
        c = {"type": "stat", "stat": t["stat"], "min": t.get("min", 0), "scope": g.get("scope", "character")}
        if t.get("lines") is not None:
            c["lines"] = list(t["lines"])
        conds.append(c)
    else:
        raise ReviewError(400, f"이 게임 목표의 조건 종류({typ})는 검토 기준으로 옮길 수 없습니다")
    if not conds:
        raise ReviewError(400, "조건이 없는 게임 목표입니다")
    ev = {"label": g.get("name", gid)[:60], "event": "first_all_true", "all": conds, "engine_view": True, "source_goal": gid}
    if g.get("cycle"):
        ev["cycle"] = g["cycle"]
    if "campaign" not in pack and g.get("scope") == "character":
        ev["main_only"] = True                         # 기본 엔진: 캐릭터 목표는 주 캐릭터를 조작할 때만 판정
    d = g["deadline"]
    m = {"key": "rate", "label": g.get("name", gid), "kind": "rate_by_deadline", "event": "goal",
         "deadline_inclusive": d["value"], "unit": "ratio", "required": True}
    if d["unit"] == "cycle_minutes":
        m.update(clock="cycle_minutes", cycle=g["cycle"])
    elif d["unit"] == "sessions":
        m.update(clock="session")
    else:
        m["clock"] = "play_minutes"
    dt = g.get("design_target") or {}
    if "min" in dt:
        m["min"] = dt["min"]
    if "max" in dt:
        m["max"] = dt["max"]
    pop = {"subject": g.get("actor") or "first_character"}
    if g.get("group"):
        pop["groups"] = [g["group"]]
    return {"format": rv.CRITERIA_SCHEMA, "label": f"{g.get('name', gid)} (게임 목표 {gid}에서)"[:80],
            "source_goal": gid, "population": pop, "events": {"goal": ev}, "metrics": [m]}


def _with_filters(crit, b):
    """화면의 공통 선택(플레이 그룹·첫 캐릭터·성향)을 기준의 대상에 덧붙인다(기준 문서 자체는 바꾸지 않는다)."""
    c = copy.deepcopy(crit)
    pop = c.setdefault("population", {})
    notes = []
    co = b.get("cohort")
    if co and co != "all":
        if pop.get("cohorts") and co not in pop["cohorts"]:
            pop["empty"] = True
            notes.append("기준의 플레이 그룹과 화면에서 고른 플레이 그룹이 겹치지 않습니다")
        pop["cohorts"] = [co]
    ch = b.get("character")
    if ch and ch != "all":
        if pop.get("characters") and ch not in pop["characters"]:
            pop["empty"] = True
            notes.append("기준의 첫 캐릭터와 화면에서 고른 캐릭터가 겹치지 않습니다")
        pop["characters"] = [ch]
    st = b.get("style")
    if st and st != "all":
        if pop.get("style") and pop["style"] not in ("any", st):
            pop["empty"] = True
            notes.append("기준의 플레이 성향과 화면에서 고른 성향이 겹치지 않습니다")
        pop["style"] = st
    if notes:
        pop["filter_note"] = " · ".join(notes)
    return c


def describe_doc(doc, pack):
    """기준의 사건 조건을 사람이 읽는 문장으로(엔진 형식 조건 포함). 설명할 수 없는 조건은 종류 이름을 그대로 보인다."""
    out = {}
    for name, ev in (doc.get("events") or {}).items():
        if ev.get("event") == "first_invested":
            out[name] = [f"{pack['investments'].get(ev.get('investment'), {}).get('name', ev.get('investment'))} 첫 투자"]
            continue
        lst = ev.get("all") or ev.get("any") or ([ev["cond"]] if ev.get("cond") else [])
        txt = []
        for c in lst:
            txt.append(_desc(c, pack))
        if ev.get("cycle"):
            txt.append(f"{ev['cycle']}회차 안에서")
        if ev.get("engine_view"):
            txt.append("목표 대상 캐릭터의 상태로 판정(게임 목표와 같은 판정)")
        out[name] = txt
    return out


def _desc(c, pack):
    try:
        return describe(c, pack)
    except (KeyError, TypeError, ValueError):
        t = c.get("type")
        if t in ("all", "any"):
            inner = [_desc(x, pack) for x in c.get(t) or []]
            return ("모두: " if t == "all" else "하나 이상: ") + ", ".join(inner)
        return f"{t} {json.dumps({k: v for k, v in c.items() if k != 'type'}, ensure_ascii=False)}"


def change_list(base, pack, limit=60):
    """기준 데이터 대비 바뀐 값 목록(경로·이전·이후). 원본 대비 변경점 자동 추출."""
    rows = []

    def walk(a, b, path):
        if len(rows) >= limit:
            return
        if isinstance(a, dict) and isinstance(b, dict):
            for k in list(a) + [k for k in b if k not in a]:
                walk(a.get(k, _MISSING), b.get(k, _MISSING), path + [str(k)])
        elif a != b:
            rows.append({"path": ".".join(path), "before": None if a is _MISSING else a,
                         "after": None if b is _MISSING else b,
                         "kind": "added" if a is _MISSING else "removed" if b is _MISSING else "changed"})
    walk(base, pack, [])
    return rows


_MISSING = object()


def _time(b):
    clock = b.get("clock") or "play_minutes"
    if clock not in ("play_minutes", "cycle_minutes"):
        raise ReviewError(400, "시간 기준은 누적 플레이 분 또는 회차 진입 후 분")
    T = b.get("T", 150)
    if isinstance(T, bool) or not isinstance(T, (int, float)) or not 0 <= T <= 100000:
        raise ReviewError(400, "시각은 0 이상의 분", errors=[{"path": "T", "message": "0 이상의 분"}])
    cyc = b.get("cycle") if clock == "cycle_minutes" else None
    if clock == "cycle_minutes" and not isinstance(cyc, int):
        raise ReviewError(400, "회차를 고르세요")
    return T, clock, cyc


def _names(pack):
    return {"currencies": {c: d.get("name", c) for c, d in pack["currencies"].items()},
            "investments": {i: d.get("name", i) for i, d in pack["investments"].items()},
            "contents": {c: d.get("name", c) for c, d in pack["contents"].items()},
            "claims": {c: d.get("name", c) for c, d in (pack.get("claims") or {}).items()},
            "actors": {a: d.get("name", a) for a, d in (pack.get("actors") or pack.get("characters") or {}).items()},
            "regions": {r: d.get("name", r) for r, d in (pack.get("regions") or {}).items()},
            "items": {i: d.get("name", i) for i, d in (pack.get("items") or {}).items()},
            "cohorts": {c: d.get("label", c) for c, d in pack["cohorts"].items()},
            "rules": {r: x.get("content") for r, x in pack["reward_rules"].items()}}


def _rules_of(pack, cur):
    """이 재화를 주는 지급 규칙(첫 보상·반복 보상 구분)과 쓰는 성장."""
    give = [{"rule": rid, "content": r["content"], "when": r["when"], "amount": r.get("grant", {}).get(cur),
             "limit": r.get("limit")} for rid, r in pack["reward_rules"].items() if cur in (r.get("grant") or {})]
    give += [{"claim": cid, "amount": c.get("grant", {}).get(cur)} for cid, c in (pack.get("claims") or {}).items()
             if cur in (c.get("grant") or {})]
    use = [{"investment": i, "cost": inv["cost"][cur]} for i, inv in pack["investments"].items()
           if inv.get("cost", {}).get(cur)]
    return {"give": give, "use": use}


def _items(recs, pack, T, clock="play_minutes", cycle=None):
    """보유 조건 아이템: T 시점 보유 인원과 그 아이템을 조건으로 쓰는 성장(비용에서 차감하지 않는다).
    재화표와 같은 시간 기준: 회차 기준이면 그 회차 진입 시각 + T, 진입하지 않은 사람은 관측에서 뺀다."""
    out = []
    Rs = [rv.Rec(r, pack) for r in recs]
    obs = [(R.r, o + T) for R, o in rv._observed(Rs, T, clock, cycle)]
    n = len(obs)
    for it, d in (pack.get("items") or {}).items():
        users = [i for i, inv in pack["investments"].items()
                 if any(c.get("type") == "item" and c.get("item") == it for c in inv.get("requires", []))]
        have = sum(1 for r, D in obs if (r.get("items") or {}).get(it) is not None and r["items"][it] <= D + rv.EPS)
        out.append({"item": it, "name": d.get("name", it), "used_by": users[:6], "holders": have, "observed": n,
                    "recorded": any("items" in r for r in recs)})
    return out


def to_csv(rows, columns):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return "﻿" + buf.getvalue()
