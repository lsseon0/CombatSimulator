"""콘텐츠 보상 정책 API: 정책 문서·콘텐츠별 계획 수량(버전) 저장, 공통 판정(가이드), 변경안 생성, 비교 실행, 검토·공유.

저장 위치(데이터 폴더 안):
  content_policy/docs/<정책ID>.json       {id, study, revisions: [{revision, saved, by, reason, doc, state}], history}
  content_policy/plans/<계획ID>.json      {id, study, policy, revisions: [{revision, saved, by, reason, quantities, source}]}
  runs/<실행ID>/content_policy.json       그 실행을 만들 때의 정책 판·계획 판(과거 실행은 이 판만 읽기 전용으로 보여 준다)

예시 정책(packs/policy/<게임>_content.json, 시드 형식)은 읽기 전용이다. 고치면 사본을 만든다.
저장은 원자적(임시 파일 → 이름 바꾸기)이고, 기준 판(base_revision)이 지금 판과 다르면 409와 바뀐 값을 돌려준다.
이름 기록(작성자·검토자)은 메모일 뿐 권한 인증이 아니다.
"""
from __future__ import annotations

import csv
import html
import io
import json
import re
import threading
import uuid
from pathlib import Path

from .. import content_policy as cp
from .. import review as rv
from ..pack import PackError, make_patch, merge_patch
from .review_api import ReviewError

ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = ROOT / "packs" / "policy"
PID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")
EX_PREFIX = "ex_"


def _read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _write(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _who(v):
    return str(v or "").strip()[:40]


class PolicyAPI:
    def __init__(self, app, now):
        self.app, self.now = app, now
        self.root = Path(app.store.root) / "content_policy"
        self.docs = self.root / "docs"
        self.plans = self.root / "plans"
        self.docs.mkdir(parents=True, exist_ok=True)
        self.plans.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    # ------------------------------------------------------------ 게임 데이터(지금 보는 것)
    def base_pack(self, sid):
        return self.app.studies.get(sid)["baseline_pack"]

    def source_pack(self, b):
        """현행 지급을 읽을 팩과 그 출처. 우선순위: 화면의 편집 중 팩(pack) → 저장한 변경안(draft) → 실행 스냅숏(run+cand) → 원본."""
        sid = b.get("study")
        st = self.app.studies.get(sid)
        base = st["baseline_pack"]
        if isinstance(b.get("pack"), dict):
            patch = make_patch(base, b["pack"])
            pk = merge_patch(base, patch)
            src = {"kind": "editing", "draft": b.get("draft"), "label": "편집 중(저장 안 한 수정 포함)" if patch else "원본"}
        elif b.get("draft"):
            d = self.app.store.get_draft(b["draft"])
            if d["study"] != sid:
                raise ReviewError(400, "다른 게임의 변경안입니다")
            pk = merge_patch(base, d["patch"])
            src = {"kind": "draft", "draft": d["id"], "label": f"변경안 「{d['name']}」"}
        elif b.get("run"):
            rid = str(b["run"]).replace("run:", "")
            stt = self.app.store.status(rid)
            cand = b.get("cand") or stt.get("baseline")
            pk = self.app.review._pack_for(rid, cand)
            src = {"kind": "run", "run": rid, "cand": cand, "label": f"실행 {rid} · {cand}(읽기 전용)", "readonly": True}
        else:
            pk = base
            src = {"kind": "base", "label": "원본"}
        src["sha256"] = cp.pack_sha(pk)
        src["key"] = f"{src['kind']}:{src.get('draft') or src.get('run') or ''}:{src.get('cand') or ''}"
        return pk, src

    # ------------------------------------------------------------ 정책 문서
    def _seed_doc(self, sid):
        pk = self.base_pack(sid)
        game = pk["pack"]["id"]
        f = SEED_DIR / f"{game}_content.json"
        if not f.exists():
            return None
        seed = _read(f)
        if seed.get("pack_id") != game:
            return None
        doc = cp.from_seed(seed, pk)
        doc["id"] = EX_PREFIX + doc["id"]
        doc["study"] = sid
        doc["pack"]["sha256"] = cp.pack_sha(pk)
        return doc

    def _path(self, pid):
        if not PID_RE.match(str(pid or "")) or str(pid).startswith(EX_PREFIX):
            raise ReviewError(400, "정책 ID가 올바르지 않습니다")
        return self.docs / f"{pid}.json"

    def list_docs(self, sid):
        self.app.studies.get(sid)
        out = []
        ex = self._seed_doc(sid)
        if ex:
            out.append({"id": ex["id"], "title": ex["title"], "version": ex["version"], "revision": 1, "example": True,
                        "readonly": True, "state": "draft", "updated": None})
        for p in sorted(self.docs.glob("*.json")):
            if p.stem.count(".") or not PID_RE.match(p.stem):
                continue
            d = _read(p)
            if d.get("study") != sid or d.get("deleted"):
                continue
            last = d["revisions"][-1]
            out.append({"id": d["id"], "title": last["doc"].get("title"), "version": last["doc"].get("version"),
                        "revision": last["revision"], "example": False, "readonly": False,
                        "state": (last["doc"].get("review") or {}).get("state"), "updated": last["saved"],
                        "copied_from": d.get("copied_from")})
        return out

    def get_doc(self, pid, sid=None, revision=None):
        """정책 문서(지정 판 또는 최신). 예시는 읽기 전용 1판."""
        if str(pid).startswith(EX_PREFIX):
            from .app import STUDIES
            for s in ([sid] if sid else [k for k, v in STUDIES.items() if v.get("game")]):
                ex = self._seed_doc(s)
                if ex and ex["id"] == pid:
                    pk = self.base_pack(s)
                    d = cp.validate(ex, pk)
                    d["_revision"], d["_readonly"], d["_example"] = 1, True, True
                    return d, {"id": pid, "study": s, "revisions": [{"revision": 1, "saved": None, "by": "", "reason": "예시 원본"}],
                               "history": [], "example": True}
            raise ReviewError(404, "없는 예시 정책입니다")
        p = self._path(pid)
        if not p.exists():
            raise ReviewError(404, "없는 정책입니다")
        rec = _read(p)
        revs = rec["revisions"]
        r = revs[-1] if revision in (None, "", 0) else next((x for x in revs if x["revision"] == int(revision)), None)
        if r is None:
            raise ReviewError(404, f"없는 판입니다: {revision}")
        d = dict(r["doc"])
        d["_revision"], d["_readonly"] = r["revision"], r["revision"] != revs[-1]["revision"]
        meta = {"id": rec["id"], "study": rec["study"], "copied_from": rec.get("copied_from"),
                "revisions": [{k: x.get(k) for k in ("revision", "saved", "by", "reason", "state", "version")} for x in revs],
                "history": rec.get("history", [])}
        return d, meta

    def doc_payload(self, pid, sid, revision=None):
        d, meta = self.get_doc(pid, sid, revision)
        pk = self.base_pack(meta["study"])
        try:
            v = cp.validate(d, pk)
            warns = v["_warnings"]
        except cp.PolicyError as e:
            warns = e.errors
        return {"doc": cp.strip(d), "revision": d["_revision"], "readonly": d.get("_readonly", False),
                "example": bool(meta.get("example")), "meta": meta, "warnings": warns,
                "labels": {"when": cp.WHEN, "roles": cp.ROLES, "status": cp.STATUS, "review": cp.REVIEW_STATES,
                           "item_class": cp.ITEM_CLASS}}

    def save_doc(self, b):
        """새 판 저장. 예시·확정본은 직접 고치지 않는다(예시 → 사본, 확정 → 다음 판). base_revision이 최신이 아니면 409."""
        sid = b.get("study")
        pk = self.base_pack(sid)
        doc = b.get("doc")
        if not isinstance(doc, dict):
            raise ReviewError(400, "doc: 정책 문서가 필요합니다")
        doc = dict(doc)
        pid = b.get("id") or doc.get("id")
        reason = str(b.get("reason") or "").strip()[:300]
        by = _who(b.get("by"))
        copied = None
        if not pid or str(pid).startswith(EX_PREFIX):
            copied = pid if pid else None
            pid = None
        if pid:
            doc["id"] = pid
        else:
            pid = uuid.uuid4().hex[:12]
            doc["id"] = pid
            if copied:
                doc["title"] = (str(doc.get("title") or "") + " (사본)")[:120]
        doc["study"] = sid
        doc["format"] = cp.FORMAT
        doc.setdefault("pack", {})
        doc["pack"].update({"id": pk["pack"]["id"], "version": pk["pack"]["version"], "sha256": cp.pack_sha(pk)})
        try:
            clean = cp.validate(doc, pk)
        except cp.PolicyError as e:
            raise ReviewError(400, "정책을 저장할 수 없습니다", errors=e.errors) from None
        clean = cp.strip(clean)
        t = self.now()
        with self.lock:
            p = self._path(pid)
            if p.exists():
                rec = _read(p)
                if rec.get("study") != sid:
                    raise ReviewError(400, "다른 게임의 정책입니다")
                last = rec["revisions"][-1]
                base = b.get("base_revision")
                if base is None or int(base) != last["revision"]:
                    ch = cp.diff_docs(last["doc"], clean)
                    raise ReviewError(409, f"다른 곳에서 먼저 저장했습니다(지금 {last['revision']}판, 기준 {base}판). 바뀐 값을 확인하고 다시 저장하세요.",
                                      current_revision=last["revision"], changes=ch[:80])
                if not reason and cp.diff_docs(last["doc"], clean):
                    raise ReviewError(400, "변경 사유를 적어 주세요", errors=[{"path": "reason", "message": "변경 사유가 필요합니다"}])
                prev_state = (last["doc"].get("review") or {}).get("state")
                if prev_state == "final":                      # 확정본은 고정: 수정은 다음 버전(초안)으로
                    clean["review"] = {**(clean.get("review") or {}), "state": "draft"}
                    clean["version"] = _bump(last["doc"].get("version") or clean.get("version"))
                rev = last["revision"] + 1
            else:
                rec = {"id": pid, "study": sid, "created": t, "revisions": [], "history": []}
                if copied:
                    rec["copied_from"] = copied
                rev = 1
            rec["revisions"].append({"revision": rev, "saved": t, "by": by, "reason": reason or ("사본 만들기" if copied else "처음 저장"),
                                     "doc": clean, "state": (clean.get("review") or {}).get("state"),
                                     "version": clean.get("version")})
            rec["history"].append({"at": t, "by": by, "action": "save", "revision": rev, "note": reason})
            _write(p, rec)
        return self.doc_payload(pid, sid)

    def set_state(self, b):
        """검토 흐름: 초안 → 검토 요청 → 확정 또는 보완 → 보관. 상태 바꿈도 새 판으로 남긴다."""
        pid, sid = b.get("id"), b.get("study")
        to = b.get("state")
        allowed = {"draft": {"review", "archived"}, "review": {"final", "needs_work", "draft"},
                   "needs_work": {"review", "draft", "archived"}, "final": {"archived"}, "archived": set()}
        d, meta = self.get_doc(pid, sid)
        if meta.get("example"):
            raise ReviewError(400, "예시 정책은 사본을 만든 뒤 검토를 요청하세요")
        cur = (d.get("review") or {}).get("state", "draft")
        if to not in allowed.get(cur, set()):
            raise ReviewError(400, f"{cp.REVIEW_STATES.get(cur, cur)} → {cp.REVIEW_STATES.get(to, to)}로 바꿀 수 없습니다")
        note = str(b.get("note") or "").strip()[:300]
        if to in ("final", "needs_work") and not _who(b.get("by")):
            raise ReviewError(400, "검토자 이름을 적어 주세요(기록용, 인증 아님)")
        doc = cp.strip(d)
        doc["review"] = {**(doc.get("review") or {}), "state": to}
        if to in ("final", "needs_work"):
            doc["review"]["reviewer"] = _who(b.get("by"))
        if to == "review" and b.get("owner"):
            doc["review"]["owner"] = _who(b.get("owner"))
        with self.lock:
            p = self._path(pid)
            rec = _read(p)
            last = rec["revisions"][-1]
            if int(b.get("base_revision") or 0) != last["revision"]:
                raise ReviewError(409, "다른 곳에서 먼저 바꿨습니다. 다시 불러오세요.", current_revision=last["revision"], changes=[])
            t = self.now()
            rev = last["revision"] + 1
            rec["revisions"].append({"revision": rev, "saved": t, "by": _who(b.get("by")),
                                     "reason": f"상태 {cp.REVIEW_STATES[cur]} → {cp.REVIEW_STATES[to]}" + (f": {note}" if note else ""),
                                     "doc": doc, "state": to, "version": doc.get("version")})
            rec["history"].append({"at": t, "by": _who(b.get("by")), "action": f"state:{to}", "revision": rev, "note": note})
            _write(p, rec)
        return self.doc_payload(pid, sid)

    def diff(self, pid, sid, a, b):
        da, _ = self.get_doc(pid, sid, a)
        db, meta = self.get_doc(pid, sid, b)
        revs = {r["revision"]: r for r in meta["revisions"]}
        return {"a": da["_revision"], "b": db["_revision"], "changes": cp.diff_docs(cp.strip(da), cp.strip(db)),
                "reasons": [revs[r] for r in sorted(revs) if da["_revision"] < r <= db["_revision"]]}

    # ------------------------------------------------------------ 콘텐츠별 계획 수량(버전)
    def _ppath(self, qid):
        if not PID_RE.match(str(qid or "")):
            raise ReviewError(400, "계획 ID가 올바르지 않습니다")
        return self.plans / f"{qid}.json"

    def list_qplans(self, sid, policy=None):
        out = []
        for p in sorted(self.plans.glob("*.json")):
            if not PID_RE.match(p.stem):
                continue
            r = _read(p)
            if r.get("study") != sid or (policy and r.get("policy") != policy):
                continue
            last = r["revisions"][-1]
            out.append({"id": r["id"], "name": r.get("name"), "policy": r.get("policy"), "revision": last["revision"],
                        "saved": last["saved"], "source": last.get("source"),
                        "changes": sum(1 for q in last["quantities"].values() for v in q.values() if v is not None)})
        return sorted(out, key=lambda x: x["saved"] or "", reverse=True)

    def get_qplan(self, qid, revision=None):
        r = _read(self._ppath(qid)) if self._ppath(qid).exists() else None
        if r is None:
            raise ReviewError(404, "없는 수량 계획입니다")
        revs = r["revisions"]
        x = revs[-1] if not revision else next((y for y in revs if y["revision"] == int(revision)), None)
        if x is None:
            raise ReviewError(404, "없는 판입니다")
        return {"id": r["id"], "name": r.get("name"), "study": r["study"], "policy": r.get("policy"),
                "revision": x["revision"], "quantities": x["quantities"], "source": x.get("source"),
                "revisions": [{k: y.get(k) for k in ("revision", "saved", "by", "reason")} for y in revs]}

    def save_qplan(self, b):
        sid = b.get("study")
        pk, src = self.source_pack(b)
        q = b.get("quantities")
        if not isinstance(q, dict):
            raise ReviewError(400, "quantities: {콘텐츠: {규칙ID|품목: 수량}}가 필요합니다")
        clean = {}
        errs = []
        for cid, m in q.items():
            if not isinstance(m, dict):
                errs.append({"path": cid, "message": "객체가 필요합니다"})
                continue
            for k, v in m.items():
                if v in ("", None):
                    continue                                  # 빈칸 = 현행 유지(저장하지 않음)
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or int(v) != v:
                    errs.append({"path": f"{cid}.{k}", "message": "0 이상의 정수만 넣을 수 있습니다(빈칸 = 현행 유지, 0 = 지급 안 함)"})
                    continue
                clean.setdefault(cid, {})[k] = int(v)
        _p, _ch, aerrs = cp.apply_quantities(pk, clean)
        errs += aerrs
        if errs:
            raise ReviewError(400, "계획 수량을 저장할 수 없습니다", errors=errs)
        qid = b.get("id")
        t = self.now()
        with self.lock:
            if qid and self._ppath(qid).exists():
                r = _read(self._ppath(qid))
                last = r["revisions"][-1]
                if int(b.get("base_revision") or 0) != last["revision"]:
                    raise ReviewError(409, f"다른 곳에서 먼저 저장했습니다(지금 {last['revision']}판).",
                                      current_revision=last["revision"],
                                      changes=cp.diff_docs(last["quantities"], clean)[:80])
                if (last.get("source") or {}).get("key") not in (None, src["key"]) and not b.get("rebase"):
                    raise ReviewError(409, f"이 계획은 「{last['source'].get('label')}」 기준입니다. 다른 출처(「{src['label']}」)와 섞지 않습니다.",
                                      source=last.get("source"), current_source=src, changes=[])
                rev = last["revision"] + 1
            else:
                qid = qid if (qid and PID_RE.match(qid)) else uuid.uuid4().hex[:12]
                r = {"id": qid, "study": sid, "policy": b.get("policy"), "name": str(b.get("name") or "수량 계획")[:80],
                     "revisions": []}
                rev = 1
            if b.get("name"):
                r["name"] = str(b["name"])[:80]
            r["revisions"].append({"revision": rev, "saved": t, "by": _who(b.get("by")),
                                   "reason": str(b.get("reason") or "")[:300], "quantities": clean,
                                   "source": src, "policy_revision": b.get("policy_revision")})
            _write(self._ppath(qid), r)
        return self.get_qplan(qid)

    # ------------------------------------------------------------ 공통 판정
    def _policy_for(self, b, pk):
        if b.get("run") and not b.get("policy"):
            snap = self.run_policy(str(b["run"]).replace("run:", ""))
            if not snap:
                return None, {"none": "당시 정책 기록 없음"}
            b = {**b, "policy": snap["policy"], "policy_revision": snap.get("policy_revision")}
        pid = b.get("policy")
        if not pid:
            ex = self._seed_doc(b.get("study"))
            if not ex:
                return None, {"none": "이 게임에 연결된 정책이 없습니다(직접 연결하세요)"}
            pid = ex["id"]
        d, _meta = self.get_doc(pid, b.get("study"), b.get("policy_revision"))
        d = cp.validate(d, pk)
        return d, None

    def _quantities(self, b, src):
        if isinstance(b.get("quantities"), dict):
            return b["quantities"], None
        if b.get("qplan"):
            qp = self.get_qplan(b["qplan"], b.get("qplan_revision"))
            s = qp.get("source") or {}
            if s.get("key") and s["key"] != src["key"] and not (s.get("kind") in ("base", "editing") and src["kind"] in ("base", "editing") and s.get("draft") == src.get("draft")):
                return {}, {"source": s, "current": src, "message": f"계획은 「{s.get('label')}」 기준이라 지금 보는 「{src['label']}」에 섞지 않았습니다"}
            return qp["quantities"], None
        return {}, None

    def guide(self, b):
        pk, src = self.source_pack(b)
        doc, none = self._policy_for(b, pk)
        q, mis = self._quantities(b, src)
        cid = b.get("content")
        if cid not in pk.get("contents", {}):
            raise ReviewError(404, f"없는 콘텐츠입니다: {cid}")
        owned = [x for x in (b.get("owned") or []) if isinstance(x, str)][:20]
        g = cp.guide(doc, pk, cid, q, self.now()[:10], owned)
        g["source"] = src
        g["quantity_mismatch"] = mis
        if none:
            g["policy_none"] = none["none"]
        if doc and doc.get("pack", {}).get("sha256") and src["kind"] == "base" and doc["pack"]["sha256"] != src["sha256"]:
            g["pack_changed"] = "정책을 만든 뒤 원본 게임 데이터가 바뀌었습니다"
        return g

    def overview(self, b):
        pk, src = self.source_pack(b)
        doc, none = self._policy_for(b, pk)
        if not doc:
            return {"none": none["none"], "source": src}
        q, mis = self._quantities(b, src)
        o = cp.overview(doc, pk, q, self.now()[:10])
        o["source"], o["quantity_mismatch"] = src, mis
        o["types_list"] = [{"id": k, "name": t["name"], "goal": t["goal"], "guide": t["guide"], "avoid": t["avoid"],
                            "metric": t["metric"], "target": t["target"], "aliases": t.get("aliases", []),
                            "check": (t.get("check") or {}).get("mode", "manual"),
                            "contents": [c for c in pk["contents"] if cp.type_of(doc, pk, c)[0] == k]}
                           for k, t in doc["types"].items()]
        return o

    def impact(self, b):
        """유형·구간을 바꾸면 어떤 콘텐츠의 판정이 달라지는지 미리 본다(수량은 바꾸지 않는다)."""
        pk, src = self.source_pack(b)
        doc, none = self._policy_for(b, pk)
        new = b.get("doc")
        if not doc or not isinstance(new, dict):
            raise ReviewError(400, "비교할 정책이 필요합니다")
        try:
            nd = cp.validate({**new, "format": cp.FORMAT}, pk)
        except cp.PolicyError as e:
            raise ReviewError(400, "정책을 검사할 수 없습니다", errors=e.errors) from None
        q, _ = self._quantities(b, src)
        out = []
        for cid in pk["contents"]:
            a, c = cp.guide(doc, pk, cid, q), cp.guide(nd, pk, cid, q)
            sa = [(x["item"], x["when"], x["status"], cp.rec_text(x["criterion"])) for x in a["lines"]]
            sc = [(x["item"], x["when"], x["status"], cp.rec_text(x["criterion"])) for x in c["lines"]]
            ta = (a["type"] or {}).get("id"), (a["stage"] or {}).get("id")
            tc = (c["type"] or {}).get("id"), (c["stage"] or {}).get("id")
            if sa != sc or ta != tc:
                out.append({"content": cid, "name": a["content"]["name"], "before": {"type": ta[0], "stage": ta[1], "lines": sa},
                            "after": {"type": tc[0], "stage": tc[1], "lines": sc}})
        return {"affected": out, "note": "판정만 바뀝니다. 다른 콘텐츠의 지급 수량은 자동으로 바꾸지 않습니다."}

    # ------------------------------------------------------------ 변경안(게임 데이터) 만들기
    def make_draft(self, b):
        """계획 수량을 원본·선택한 후보 전체 사본에 넣고, 검증을 통과한 경우에만 새 변경안을 만든다.
        같은 계획 판을 다시 누르면 같은 변경안을 돌려준다(보상이 두 번 들어가지 않는다)."""
        sid = b.get("study")
        st = self.app.studies.get(sid)
        base = st["baseline_pack"]
        pk, src = self.source_pack(b)
        q, mis = self._quantities(b, src)
        if mis:
            raise ReviewError(409, mis["message"], source=mis["source"], current_source=src)
        if b.get("expect_sha") and b["expect_sha"] != src["sha256"]:
            raise ReviewError(409, "계획을 세운 뒤 기준 게임 데이터가 바뀌었습니다. 최신 데이터에 임의로 덮어쓰지 않습니다.",
                              current_source=src)
        patch, newp, changed, errs = cp.plan_patch(base, pk, q)
        if errs:
            raise ReviewError(400, "계획 수량을 넣을 수 없습니다", errors=errs)
        if not changed:
            raise ReviewError(400, "바뀌는 지급이 없습니다(계획 = 현행)")
        try:
            self.app.studies.load_candidate(sid, patch, [])
        except PackError as e:
            from .app import parse_errors
            raise ReviewError(400, "게임 데이터 검사를 통과하지 못했습니다", errors=parse_errors(e)) from None
        from ..pack import supply_check
        warns = supply_check(newp)[1]
        sha = cp.pack_sha(newp)
        for d in self.app.store.list_drafts(sid):
            o = d.get("origin") or {}
            if o.get("content_policy_sha") == sha:
                return {"draft": d["id"], "reused": True, "changed": changed, "warnings": warns, "patch": patch}
        name = str(b.get("name") or f"보상 계획 반영 · {', '.join(sorted({c['content'] for c in changed}))[:60]}")[:100]
        rev = self.app.base_revision(sid)
        d = self.app.store.save_draft(sid, name, patch, base=rev,
                                      origin={"content_policy": b.get("policy"), "qplan": b.get("qplan"),
                                              "qplan_revision": b.get("qplan_revision"), "source": src,
                                              "content_policy_sha": sha})
        return {"draft": d["id"], "reused": False, "changed": changed, "warnings": warns, "patch": patch}

    # ------------------------------------------------------------ 기준과 비교(자동 플레이)
    def compare(self, b):
        """반영 전 팩을 BASE로 고정하고, 계획 후보를 각각 새 변경안으로 만들어 기존 비교 엔진에서 같은 조건으로 돌린다."""
        sid = b.get("study")
        st = self.app.studies.get(sid)
        base = st["baseline_pack"]
        pk, src = self.source_pack({k: v for k, v in b.items() if k != "quantities"})
        base_patch = make_patch(base, pk)
        cands = [{"key": "BASE", "label": str(b.get("base_label") or f"기준 · {src['label']}")[:80], "patch": base_patch}]
        made = []
        for i, c in enumerate(b.get("candidates") or []):
            key = str(c.get("key") or f"P{i + 1}")
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,15}", key) or key == "BASE":
                raise ReviewError(400, f"후보 키가 올바르지 않습니다: {key}")
            req_c = {k: v for k, v in b.items() if k not in ("quantities", "qplan", "qplan_revision")}
            if isinstance(c.get("quantities"), dict):        # 후보에 직접 준 수량이 있으면 그것, 없으면 저장한 수량 계획
                req_c["quantities"] = c["quantities"]
            r = self.make_draft({**req_c, "qplan": c.get("qplan"), "qplan_revision": c.get("qplan_revision"), "name": c.get("label")})
            d = self.app.store.get_draft(r["draft"])
            cands.append({"key": key, "label": str(c.get("label") or key)[:80], "patch": d["patch"], "draft": r["draft"]})
            made.append({"key": key, "draft": r["draft"], "changed": r["changed"], "reused": r["reused"]})
        if len(cands) < 2:
            raise ReviewError(400, "비교할 계획 후보가 필요합니다")
        req = {"study": sid, "candidates": cands, "baseline": "BASE", "cohorts": b.get("cohorts") or ["novice_25"],
               "modes": b.get("modes") or ["linked"], "runs": b.get("runs") or 40, "seeds": b.get("seeds") or [3101, 3102, 3103],
               "experiment_type": "linked_unlock", "records": True,
               "title": str(b.get("title") or "보상 계획 비교")[:100]}
        if src["kind"] == "run":
            req["settings_from_run"] = src["run"]
            for c in cands:
                c.setdefault("from_run", {"run": src["run"], "cand": src["cand"]})
        st2 = self.app.create_run(req)
        snap = {"policy": b.get("policy"), "policy_revision": b.get("policy_revision"), "source": src,
                "candidates": made, "criteria": b.get("criteria") or "ex_first_gear", "item": b.get("item"),
                "T": b.get("T", 150), "created": self.now()}
        if snap["policy"]:
            try:
                d, _ = self.get_doc(snap["policy"], sid, snap["policy_revision"])
                snap["policy_revision"] = d["_revision"]
            except ReviewError:
                pass
        _write(self.app.store.run_dir(st2["id"]) / "content_policy.json", snap)
        return {"run": st2["id"], "status": st2, "candidates": made}

    def run_policy(self, rid):
        p = self.app.store.run_dir(rid) / "content_policy.json"
        return _read(p) if p.exists() else None

    def compare_result(self, b):
        """지급 기준(정책 범위 판정)과 성장 결과(자동 플레이 지표)를 따로. 같은 기간(누적 T분)·같은 분모(시작 인원)로 센다."""
        rid = str(b.get("run") or "").replace("run:", "")
        st = self.app.store.status(rid)
        snap = self.run_policy(rid) or {}
        if st["status"] != "done":
            return {"status": st["status"], "state": "검증 전", "snapshot": snap}
        sid = st["study"]
        item = b.get("item") or snap.get("item")
        T = float(b.get("T") or snap.get("T") or 150)
        crit_id = b.get("criteria") or snap.get("criteria") or "ex_first_gear"
        recs, _ = self.app.review.records(rid)
        mode = "linked" if "linked" in recs else next(iter(recs))
        keys = list(st.get("labels") or {})
        out = {"run": rid, "state": "결과 있음", "T": T, "item": item, "labels": st.get("labels"), "snapshot": snap,
               "baseline": st.get("baseline"), "candidates": {}, "growth": None, "notes": []}
        try:
            ev = self.app.review.evaluate({"study": sid, "run": rid, "cand": st.get("baseline"), "criteria_id": crit_id,
                                           "cohort": (st.get("cohorts") or ["novice_25"])[0]})
            out["growth"] = {"criteria": crit_id, "by_candidate": ev["by_candidate"], "errors": ev.get("candidate_errors")}
        except ReviewError as e:
            out["growth"] = {"criteria": crit_id, "error": str(e)}
        doc = None
        if snap.get("policy"):
            try:
                doc, _ = self.get_doc(snap["policy"], sid, snap.get("policy_revision"))
            except ReviewError:
                doc = None
        for k in keys:
            pk = self.app.review._pack_for(rid, k)
            rows = [r for kk, v in recs[mode].items() if kk.split("|")[0] == k for r in v]
            n = len(rows)
            sup = {"n": n, "by_source": {}, "in_total": 0, "out_total": 0, "balance": 0, "carry": None}
            if item:
                rule_c = {rid2: r2.get("content") for rid2, r2 in pk.get("reward_rules", {}).items()}
                carry, entered = 0, 0
                for r in rows:
                    for t, kind, cur, qn, who, _cy in r["ledger"]:
                        if cur != item or t > T + 1e-9:
                            continue
                        if kind == "in":
                            src = rule_c.get(who) or who
                            sup["by_source"][src] = sup["by_source"].get(src, 0) + qn
                            sup["in_total"] += qn
                        elif kind == "out":
                            sup["out_total"] += qn
                    sup["balance"] += (r.get("opening") or {}).get(item, 0)
                    c2 = (r.get("cycles") or {}).get("2")
                    if c2 is not None:
                        R = rv.Rec(r, pk)
                        carry += R.balance(item, c2)
                        entered += 1
                sup["balance"] += sup["in_total"] - sup["out_total"]
                sup["carry"] = {"entered": entered, "mean": carry / entered if entered else None}
                names = {c: pk["contents"][c]["name"] for c in sup["by_source"] if c in pk.get("contents", {})}
                sup["names"] = names
            pol = None
            if doc:
                try:
                    vd = cp.validate(doc, pk)
                    o = cp.overview(vd, pk)
                    pol = {"out_of_range": o["out_of_range"], "count": len(o["out_of_range"])}
                except cp.PolicyError as e:
                    pol = {"error": e.errors}
            out["candidates"][k] = {"supply": sup, "policy": pol if doc else {"none": "당시 정책 기록 없음"}}
        out["notes"].append(f"유입·지출·잔고는 누적 {T:g}분까지 표본 {len(rows) if keys else 0}명 기준 합계입니다. 같은 거래는 한 번만 셉니다.")
        if "fixed_activity" not in recs:
            out["notes"].append("활동 고정 참고값은 이 실행에 없습니다(자동 플레이 결과만 주 판단).")
        return out

    # ------------------------------------------------------------ 공유: 내보내기·가져오기
    def export(self, b, fmt):
        pid, sid = b.get("policy"), b.get("study")
        d, meta = self.get_doc(pid, sid, b.get("revision"))
        pk, src = self.source_pack(b)
        doc = cp.validate(d, pk)
        q, _ = self._quantities(b, src)
        if fmt == "json":
            return {"format": cp.FORMAT, "exported": self.now(), "revision": d["_revision"],
                    "pack": {"id": pk["pack"]["id"], "version": pk["pack"]["version"], "sha256": src["sha256"]},
                    "source": {k: src.get(k) for k in ("kind", "label", "sha256")}, "doc": cp.strip(doc),
                    "quantities": q, "history": meta.get("history", []), "revisions": meta.get("revisions", [])}
        rows = cp.payout_rows(doc, pk, q, self.now()[:10])
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow([lab for _k, lab in cp.PAYOUT_COLUMNS])
            for r in rows:
                w.writerow([_csv_safe(r.get(k)) for k, _l in cp.PAYOUT_COLUMNS])
            return "﻿" + buf.getvalue()
        return self._html(doc, meta, pk, src, rows, b)

    def _html(self, doc, meta, pk, src, rows, b):
        e = lambda v: html.escape(str("" if v is None else v), quote=True)
        types = "".join(f"<tr><td>{e(t['name'])}</td><td>{e(t['goal'])}</td><td>{e(t['guide'])}</td><td>{e(t['avoid'])}</td>"
                        f"<td>{e(t['metric'])}</td><td>{e(t['target'])}</td><td>{'직접 검토' if (t.get('check') or {}).get('mode', 'manual') == 'manual' else '지정 지표'}</td></tr>"
                        for t in doc["types"].values())
        st = {s: x for s, x in doc["stages"].items()}
        plans = "".join(f"<tr><td>{e(p['id'])}</td><td>{e(doc['types'].get(p['type'], {}).get('name', p['type']))}</td>"
                        f"<td>{e(st.get(p['stage'], {}).get('name', p['stage']))}</td><td>{e(p['goal'])}</td>"
                        f"<td>{e(', '.join(pk['contents'].get(c, {}).get('name', c) for c in p['contents']))}</td>"
                        f"<td>{e(_lines_text(p))}</td><td>{e(p['note'])}</td></tr>"
                        for p in doc["plans"] if not p.get("archived"))
        pay = "".join("<tr>" + "".join(f"<td>{e(r.get(k))}</td>" for k, _l in cp.PAYOUT_COLUMNS) + "</tr>" for r in rows)
        exc = "".join(f"<tr><td>{e(x.get('content'))}</td><td>{e(x.get('item'))}</td><td>{e(cp.WHEN.get(x.get('when')))}</td>"
                      f"<td>{e(x.get('min'))}~{e(x.get('max'))}</td><td>{e(x.get('status'))}</td><td>{e(x.get('reason'))}</td><td>{e(x.get('review_at'))}</td></tr>"
                      for x in doc.get("exceptions") or []) or '<tr><td colspan="7">예외 없음</td></tr>'
        hist = "".join(f"<tr><td>{e(r.get('revision'))}</td><td>{e(r.get('saved'))}</td><td>{e(r.get('by'))}</td><td>{e(r.get('state'))}</td><td>{e(r.get('reason'))}</td></tr>"
                       for r in meta.get("revisions", []))
        rev = doc.get("_revision")
        return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>{e(doc['title'])} · {e(doc.get('version'))}판</title>
<style>body{{font-family:sans-serif;margin:24px;color:#1f2328}}table{{border-collapse:collapse;margin:8px 0 20px;font-size:13px}}th,td{{border:1px solid #d0d7de;padding:4px 6px;text-align:left;vertical-align:top}}th{{background:#f6f8fa}}.muted{{color:#57606a}}</style></head>
<body><h1>{e(doc['title'])}</h1>
<p class="muted">읽기 전용 공유본(서버 없이 열람) · 정책 {e(doc['id'])} · 버전 {e(doc.get('version'))} · {e(rev)}판 · 상태 {e(cp.REVIEW_STATES.get((doc.get('review') or {}).get('state'), ''))}
 · 게임 데이터 {e(pk['pack']['id'])} {e(pk['pack']['version'])} · 해시 {e(src['sha256'][:16])} · 기준: {e(src['label'])}</p>
<p class="muted">작성자·검토자 이름은 기록용 메모이며 권한 인증이 아닙니다. 「지급 기준」은 정책의 허용 수량이고, 「성장 결과」는 자동 플레이 실행에서만 판단합니다.</p>
<h2>유형별 정책</h2><table><tr><th>유형</th><th>목표</th><th>지급 방향</th><th>주의</th><th>검토 지표</th><th>목표 수치</th><th>판정</th></tr>{types}</table>
<h2>단계별 계획</h2><table><tr><th>ID</th><th>유형</th><th>단계</th><th>목표</th><th>대상 콘텐츠</th><th>지급 기준</th><th>산정 근거</th></tr>{plans}</table>
<h2>지급표(지급 기준 · 현행 · 계획)</h2><table><tr>{''.join(f'<th>{e(l)}</th>' for _k, l in cp.PAYOUT_COLUMNS)}</tr>{pay}</table>
<h2>예외</h2><table><tr><th>콘텐츠</th><th>품목</th><th>시점</th><th>허용</th><th>상태</th><th>사유</th><th>재검토</th></tr>{exc}</table>
<h2>판 기록</h2><table><tr><th>판</th><th>저장</th><th>이름(기록용)</th><th>상태</th><th>사유</th></tr>{hist}</table>
</body></html>"""

    def import_doc(self, b):
        """다른 환경에서 내보낸 정책 JSON을 검사한다. confirm이 아니면 저장하지 않고 모르는 ID·충돌만 보여 준다.
        confirm이면 새 초안(새 ID)으로 저장한다(기존 문서를 덮어쓰지 않음)."""
        sid = b.get("study")
        pk = self.base_pack(sid)
        blob = b.get("data")
        if isinstance(blob, str):
            try:
                blob = json.loads(blob)
            except ValueError:
                raise ReviewError(400, "JSON을 읽을 수 없습니다") from None
        if not isinstance(blob, dict):
            raise ReviewError(400, "정책 JSON이 필요합니다")
        doc = blob.get("doc") if blob.get("format") == cp.FORMAT and "doc" in blob else blob
        if isinstance(doc, dict) and doc.get("format") == cp.SEED_FORMAT:
            try:
                doc = cp.strip(cp.from_seed(doc, pk))
            except (cp.PolicyError, KeyError) as e:
                raise ReviewError(400, f"시드를 읽을 수 없습니다: {e}") from None
        try:
            v = cp.validate(doc, pk)
        except cp.PolicyError as e:
            return {"ok": False, "errors": e.errors, "warnings": [], "saved": None}
        warns = list(v["_warnings"])
        packinfo = blob.get("pack") or doc.get("pack") or {}
        conflicts = []
        if packinfo.get("id") and packinfo["id"] != pk["pack"]["id"]:
            conflicts.append(f"다른 게임 데이터의 정책입니다({packinfo['id']} ≠ {pk['pack']['id']})")
        if packinfo.get("version") and packinfo["version"] != pk["pack"]["version"]:
            conflicts.append(f"게임 데이터 버전이 다릅니다({packinfo['version']} ≠ {pk['pack']['version']})")
        if packinfo.get("sha256") and packinfo["sha256"] != cp.pack_sha(pk):
            conflicts.append("게임 데이터 해시가 다릅니다(내보낸 뒤 데이터가 바뀌었을 수 있음)")
        mine = [x for x in self.list_docs(sid) if x["id"] == doc.get("id")]
        if mine:
            conflicts.append(f"같은 ID의 정책이 이미 있습니다({doc.get('id')}): 새 사본으로 가져옵니다")
        res = {"ok": True, "errors": [], "warnings": warns, "conflicts": conflicts, "saved": None,
               "summary": {"types": len(v["types"]), "plans": len(v["plans"]), "exceptions": len(v.get("exceptions") or [])}}
        if b.get("confirm"):
            d2 = cp.strip(v)
            d2.pop("id", None)
            d2["review"] = {**(d2.get("review") or {}), "state": "draft"}
            d2["title"] = (d2.get("title") or "가져온 정책")[:110] + " (가져옴)"
            saved = self.save_doc({"study": sid, "doc": {**d2, "id": None}, "reason": "JSON 가져오기", "by": b.get("by")})
            res["saved"] = saved["doc"]["id"]
        return res


def _lines_text(p):
    return "; ".join("{} {} {} ({})".format(ln["item"], cp.WHEN.get(ln["when"]), cp.rec_text(ln), cp.ROLES.get(ln["role"]))
                     for ln in p.get("lines") or [])


def _bump(v):
    m = re.fullmatch(r"(\d+)\.(\d+)", str(v or "0.1"))
    return f"{m.group(1)}.{int(m.group(2)) + 1}" if m else f"{v}+1"


def _csv_safe(v):
    """CSV 수식 주입 방지: = + - @ 로 시작하는 글은 앞에 '를 붙인다(숫자는 그대로)."""
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        return v
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s
