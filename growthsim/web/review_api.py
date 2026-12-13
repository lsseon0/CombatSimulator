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
from ..pack import merge_patch, player_styles

CID_RE = re.compile(r"^(ex_[a-z0-9_]{1,40}|[a-f0-9]{12})$")
EXAMPLE_DIR = ROOT / "packs" / "review"
MODE_LABEL = {"linked": "자동 플레이 재실행", "fixed_activity": "동일 활동 기록 재생"}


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

    def save(self, b):
        """새 기준 또는 새 버전. 예시 기준을 고쳐 저장하면 사본이 된다(예시 원본은 읽기 전용)."""
        sid = b.get("study")
        pack = self.pack(sid)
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
        try:
            clean = rv.validate(b.get("doc"), self.pack(b.get("study")))
        except rv.CriteriaError as e:
            return {"ok": False, "errors": e.errors}
        if rv.is_empty_goal(clean):
            return {"ok": False, "errors": [{"path": "events", "message": "빈 조건은 항상 성공합니다: 조건을 하나 이상 넣으세요"}]}
        return {"ok": True, "errors": []}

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

    def from_goal(self, sid, gid):
        """게임 목표의 조건만 검토 기준으로 복사한다(목표 자체·진행 조건은 바꾸지 않는다)."""
        pack = self.pack(sid)
        g = pack["goals"].get(gid)
        if not g:
            raise ReviewError(404, "없는 게임 목표입니다")
        conds = [{"type": "invested", "investment": i} for i in g.get("required_investments", [])]
        t = g.get("target") or {}
        actor = g.get("actor")
        if t.get("type") == "conditions":
            conds += [_conv(c, actor) for c in t.get("all", [])]
        elif t.get("type") == "build":
            conds.append({"type": "build", "build": t["build"]})
        elif t.get("type") == "milestone":
            conds.append({"type": "milestone", "milestone": t["milestone"], **({"cycle": g["cycle"]} if g.get("cycle") else {})})
        elif t.get("stat"):
            conds.append({"type": "stat", "stat": t["stat"], "lines": t.get("lines") or [], "min": t.get("min", 0)})
        conds = [c for c in conds if c]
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
        pop = {"subject": actor or "first_character"}
        if g.get("group"):
            grp = ((pack.get("policies") or {}).get("groups") or {}).get(g["group"]) or {}
            if grp.get("evaluation_actor"):
                pop["characters"] = [grp["evaluation_actor"]]
        return {"format": rv.CRITERIA_SCHEMA, "label": f"{g.get('name', gid)} (게임 목표 {gid}에서)"[:80],
                "source_goal": gid, "population": pop,
                "events": {"goal": {"event": "first_all_true", "all": conds or [{"type": "cycle_entered", "cycle": 1}]}},
                "metrics": [m]}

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
                        "example": st.get("example"), "error": st.get("error")})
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
        ch = b.get("character")
        if ch and ch != "all":
            out = [r for r in out if r["main"] == ch]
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
            res = rv.evaluate(crit, recs, pack)
        except rv.CriteriaError as e:
            raise ReviewError(400, "기준을 판정할 수 없습니다", errors=e.errors) from None
        rows = {}
        for k in (st.get("labels") or {}):
            try:
                rr, _st, _m, _c = self._cell({**b, "cand": k})
                rows[k] = rv.evaluate(crit, rr, self._pack_for(b["run"], k))
            except ReviewError:
                continue
        return {"result": res, "by_candidate": rows, "meta": self._meta(st, mode, cand, b, rev),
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
        ev = b.get("event")
        if crit:
            crit = rv.validate(_with_filters(crit, b), pack)
            ev = ev or next((m.get("event") for m in crit["metrics"] if m.get("event")), None)
        out = rv.wallet(recs, pack, T, clock, cycle, crit, ev)
        comp = None
        if b.get("comp") and b["comp"] != cand:
            r2, _s, _m, _c = self._cell(b, "comp")
            comp = rv.wallet(r2, self._pack_for(b["run"], b["comp"]), T, clock, cycle, crit, ev)
        checks = [rv.ledger_check(r) for r in recs]
        bad = sum(1 for c in checks for v in c.values() if not v["ok"])
        items = _items(recs, pack, T)
        return {"table": out, "compare": comp, "ledger": {"people": len(recs), "rows": sum(len(c) for c in checks),
                                                          "mismatch": bad},
                "items": items, "meta": self._meta(st, mode, cand, b), "names": _names(pack)}

    def wallet_detail(self, b):
        recs, st, mode, cand = self._cell(b)
        pack = self._pack_for(b["run"], cand)
        cur = b.get("currency")
        if cur not in pack["currencies"]:
            raise ReviewError(400, "없는 재화입니다")
        T, clock, cycle = _time(b)
        crit, _rev = self._crit(b, st["study"])
        ev = b.get("event")
        if crit:
            crit = rv.validate(_with_filters(crit, b), pack)
            ev = ev or next((m.get("event") for m in crit["metrics"] if m.get("event")), None)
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
        d["rules"] = _rules_of(pack, cur)
        return d

    def price(self, b):
        recs, st, mode, cand = self._cell(b)
        pack = self._pack_for(b["run"], cand)
        T, clock, cycle = _time(b)
        crit, _rev = self._crit(b, st["study"])
        if crit:
            crit = rv.validate(_with_filters(crit, b), pack)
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
        try:
            res = rv.price_search(recs, pack, T, clean, rr, eligible_event=ev, crit=crit, protect=protect,
                                  clock=clock, cycle=cycle)
        except rv.CriteriaError as e:
            raise ReviewError(400, "조합을 계산할 수 없습니다", errors=e.errors) from None
        res["contention"] = rv.contention(pack, {c: 1 for c in clean})
        res["protect"] = [{"id": i, "name": pack["investments"][i].get("name", i),
                           "cost": pack["investments"][i].get("cost", {})} for i in protect]
        res["meta"] = self._meta(st, mode, cand, b)
        res["names"] = _names(pack)
        res["note"] = ("현재 재고 기준 구매 가능 인원입니다. 실제 구매율은 새 성장을 넣은 게임 데이터로 자동 플레이를 "
                       "다시 실행해야 알 수 있어요. 이 계산은 원장과 결과를 바꾸지 않습니다.")
        return res

    def actions(self, b):
        """캐릭터 비교: 첫 캐릭터별 기준 판정, 선택 기술 단계·장착 후 세 활동, 부족률·경합."""
        recs, st, mode, cand = self._cell({**b, "character": "all"})
        pack = self._pack_for(b["run"], cand)
        crit, _rev = self._crit(b, st["study"])
        actors = sorted({r["main"] for r in recs})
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
                try:
                    row["criteria"] = rv.evaluate(cc, mine, pack)
                except rv.CriteriaError:
                    row["criteria"] = None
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


def _conv(c, actor):
    t = c.get("type")
    if t in ("equipped_action", "mod_equipped", "learned"):
        return dict(c)
    if t == "any":
        of = [_conv(x, actor) for x in c.get("of", [])]
        of = [x for x in of if x]
        return {"type": "any", "of": of} if of else None
    if t in ("invested", "milestone", "earned", "balance", "cycle"):
        if t == "cycle":
            return {"type": "cycle_entered", "cycle": c.get("min", 1)}
        return dict(c)
    if t == "companion_assigned":
        return {"type": "companion"}
    return None                                         # 검토 기록이 아직 다루지 않는 조건(기록 부족)


def _with_filters(crit, b):
    """화면의 공통 선택(플레이 그룹·첫 캐릭터·성향)을 기준의 대상에 덧붙인다(기준 문서 자체는 바꾸지 않는다)."""
    c = copy.deepcopy(crit)
    pop = c.setdefault("population", {})
    co = b.get("cohort")
    if co and co != "all":
        pop["cohorts"] = [co]
    ch = b.get("character")
    if ch and ch != "all":
        pop["characters"] = [ch]
    return c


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


def _items(recs, pack, T):
    """보유 조건 아이템: T 시점 보유 인원과 그 아이템을 조건으로 쓰는 성장(비용에서 차감하지 않는다)."""
    out = []
    n = sum(1 for r in recs if r["end"] + rv.EPS >= T)
    for it, d in (pack.get("items") or {}).items():
        users = [i for i, inv in pack["investments"].items()
                 if any(c.get("type") == "item" and c.get("item") == it for c in inv.get("requires", []))]
        have = sum(1 for r in recs if r["end"] + rv.EPS >= T and (r.get("items") or {}).get(it) is not None
                   and r["items"][it] <= T + rv.EPS)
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
