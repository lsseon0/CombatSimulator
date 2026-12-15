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

import copy
import csv
import hashlib
import html
import io
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from .. import content_policy as cp
from .. import review as rv
from ..categories import SOURCE_GROUPS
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


def _sha(obj):
    """내용 해시(정렬된 키). 시각·표시 이름·임의 ID는 넣지 않는다."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _doc_content(doc):
    """판정·지급에 쓰는 정책 내용(검토 상태·검토자·판 번호 같은 상태 기록은 뺀다)."""
    d = cp.strip(doc or {})
    return {k: v for k, v in d.items() if k not in ("review", "id", "study", "title", "version", "status", "pack", "source")}


def SOURCE_LABEL(kind):
    return SOURCE_GROUPS.get(kind, kind)


_OPTIONS = [{"id": "open_old", "label": "기존 기준으로 열기"}, {"id": "copy_new", "label": "바뀐 기준에 새 계획으로 복사"},
            {"id": "cancel", "label": "취소"}]


class PolicyAPI:
    def __init__(self, app, now):
        self.app, self.now = app, now
        self.root = Path(app.store.root) / "content_policy"
        self.docs = self.root / "docs"
        self.plans = self.root / "plans"
        self.docs.mkdir(parents=True, exist_ok=True)
        self.plans.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.req_lock = threading.Lock()
        self.bundles = self.root / "bundles"
        self.bundles.mkdir(parents=True, exist_ok=True)
        self._recover_stages()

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
        if sid and rec.get("study") != sid:                 # 다른 게임의 문서는 이 게임 화면에 보이지 않는다
            raise ReviewError(404, "없는 정책입니다(다른 게임)")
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

    def _doc_rec(self, pid, sid):
        if str(pid).startswith(EX_PREFIX):
            self.get_doc(pid, sid)
            return None
        p = self._path(pid)
        if not p.exists():
            raise ReviewError(404, "없는 정책입니다")
        rec = _read(p)
        if rec.get("study") != sid:
            raise ReviewError(400, "다른 게임의 정책입니다")
        return rec

    def blank_doc(self, sid):
        """정책이 없는 게임의 「첫 정책 만들기」 시작본(저장 전). 팩의 콘텐츠 종류로 유형 하나를 제안한다."""
        pk = self.base_pack(sid)
        kinds = [c.get("kind") for c in pk.get("contents", {}).values() if c.get("kind")]
        kind = max(set(kinds), key=kinds.count) if kinds else "content"
        tid = re.sub(r"[^A-Za-z0-9_\-]", "_", kind)[:40] or "type1"
        return {"format": cp.FORMAT, "id": None, "title": f"{pk['pack'].get('title', pk['pack']['id'])} 보상 정책", "version": "0.1",
                "study": sid, "pack": {"id": pk["pack"]["id"], "version": pk["pack"]["version"]},
                "types": {tid: {"name": SOURCE_LABEL(kind), "goal": "", "guide": "", "avoid": "", "metric": "", "target": "",
                                "aliases": [], "kinds": [kind], "owner": "", "check": {"mode": "manual"}}},
                "stages": {}, "plans": [], "content_types": {}, "content_rules": [], "forbid": [], "exceptions": [],
                "review": {"state": "draft", "owner": "", "reviewer": ""}}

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
                same = _doc_content(last["doc"]) == _doc_content(clean)
                # 상태는 검토 흐름(set_state)으로만 바뀐다: 일반 저장은 내용이 같으면 이전 상태, 바뀌면 초안(재검토)
                st = prev_state if (same and prev_state in ("draft", "review", "needs_work")) else "draft"
                clean["review"] = {**(clean.get("review") or {}), "state": st}
                if prev_state == "final":                      # 확정본은 고정: 수정은 다음 버전(초안)으로
                    clean["version"] = _bump(last["doc"].get("version") or clean.get("version"))
                rev = last["revision"] + 1
            else:
                rec = {"id": pid, "study": sid, "created": t, "revisions": [], "history": []}
                if copied:
                    rec["copied_from"] = copied
                clean["review"] = {**(clean.get("review") or {}), "state": "draft"}    # 새 문서는 언제나 초안
                rev = 1
            rec["revisions"].append({"revision": rev, "saved": t, "by": by, "reason": reason or ("사본 만들기" if copied else "처음 저장"),
                                     "doc": clean, "state": (clean.get("review") or {}).get("state"),
                                     "version": clean.get("version")})
            rec["history"].append({"at": t, "by": by, "action": "save", "revision": rev, "note": reason})
            _write(p, rec)
        return self.doc_payload(pid, sid)

    def set_state(self, b):
        """검토 흐름: 초안 → 검토 요청 → 확정 또는 보완 → 보관. 상태 바꿈도 새 판으로 남긴다.
        검토 요청은 검토자가 볼 묶음(정책 내용·선택한 계획 판과 수량·출처·기준·승인 예외·판정 날짜·실행 요약)을 고정한다.
        확정은 그 묶음과 지금 내용이 같을 때만 된다(상태만 바뀐 판은 같은 묶음, 본문·수량이 바뀌면 새 검토)."""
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
            bundle = None
            if to == "review":
                bundle = self._freeze_bundle(b, sid, pid, doc, rev, meta)
            elif to in ("final", "needs_work"):
                bid = b.get("bundle") or rec.get("pending_bundle")
                if not bid:
                    raise ReviewError(409, "검토 묶음이 없습니다: 검토 요청부터 다시 하세요")
                if rec.get("pending_bundle") and bid != rec["pending_bundle"]:
                    raise ReviewError(409, "검토 요청한 묶음과 다른 묶음입니다", bundle=rec["pending_bundle"])
                bundle = self._bundle(bid, sid)
                if to == "final":
                    why = self._bundle_drift(bundle, doc)
                    if why:
                        raise ReviewError(409, "검토 요청 뒤 바뀌었습니다: " + "; ".join(why) + ". 새 초안으로 다시 검토를 요청하세요.",
                                          conflict="bundle_changed", reasons=why)
            rec["revisions"].append({"revision": rev, "saved": t, "by": _who(b.get("by")),
                                     "reason": f"상태 {cp.REVIEW_STATES[cur]} → {cp.REVIEW_STATES[to]}" + (f": {note}" if note else ""),
                                     "doc": doc, "state": to, "version": doc.get("version"),
                                     **({"bundle": bundle["id"]} if bundle else {})})
            rec["history"].append({"at": t, "by": _who(b.get("by")), "action": f"state:{to}", "revision": rev, "note": note,
                                   **({"bundle": bundle["id"]} if bundle else {})})
            if to == "review":
                rec["pending_bundle"] = bundle["id"]
            elif to in ("final", "needs_work", "draft", "archived"):
                rec.pop("pending_bundle", None)
            if bundle and to in ("final", "needs_work"):
                bundle["state"] = to
                bundle["approvals"].append({"at": t, "by": _who(b.get("by")), "revision": rev, "state": to, "note": note})
                if to == "final":
                    bundle["approved_revision"] = rev
                    rec["final_bundle"] = bundle["id"]
                bundle["revisions"] = [{k: x.get(k) for k in ("revision", "saved", "by", "reason", "state", "version")}
                                       for x in rec["revisions"]]
                bundle["history"] = list(rec.get("history", []))
            if bundle:
                _write(self.bundles / f"{bundle['id']}.json", bundle)
            _write(p, rec)
        out = self.doc_payload(pid, sid)
        if bundle:
            out["bundle"] = {k: bundle.get(k) for k in ("id", "state", "labels", "requested_revision", "approved_revision")}
        return out

    def _bundle(self, bid, sid=None):
        if not PID_RE.match(str(bid or "")):
            raise ReviewError(400, "묶음 ID가 올바르지 않습니다")
        p = self.bundles / f"{bid}.json"
        if not p.exists():
            raise ReviewError(404, "없는 검토 묶음입니다")
        x = _read(p)
        if sid and x.get("study") != sid:
            raise ReviewError(404, "없는 검토 묶음입니다(다른 게임)")
        return x

    def _bundle_drift(self, bundle, doc):
        why = []
        if _sha(_doc_content(doc)) != bundle["doc_sha"]:
            why.append("정책 본문")
        qp = bundle.get("qplan")
        if qp:
            try:
                r, x = self._qplan_rev(qp["id"])
            except ReviewError:
                why.append("수량 계획(없어짐)")
            else:
                if x["revision"] != qp["revision"] or _sha(x["quantities"]) != qp["content_sha"]:
                    why.append(f"수량 계획({qp['revision']}판 → {x['revision']}판)")
        return why

    def _freeze_bundle(self, b, sid, pid, doc, rev, meta):
        # 묶음의 출처는 계획의 출처다(실행은 검증용). 실행을 출처로 바꾸지 않는다.
        sb = {k: v for k, v in b.items() if k in ("study", "draft", "pack")}
        if b.get("source_run"):
            sb.update(run=b["source_run"], cand=b.get("source_cand"))
        pk, src = self.source_pack(sb)
        labels, qp, q = [], None, {}
        if b.get("qplan"):
            q, info, pk, src = self._resolve_plan(b, sid, pk, src, b["qplan"], b.get("qplan_revision"), pid)
            qp = {**info, "quantities": q}
        else:
            labels.append("수량 미포함")
        today = self._today()
        vd = cp.validate({**doc, "format": cp.FORMAT}, pk)
        rows = cp.payout_rows(vd, pk, q, today)
        run = None
        if b.get("run"):
            run = self._run_summary(str(b["run"]).replace("run:", ""), b.get("cand"), pk, q, qp)
        if not run or not run.get("verified"):
            labels.append("실행 미검증")
        crit = {"types": self._type_checks(vd, sid)}
        if run and run.get("criteria"):
            crit["run"] = run.pop("criteria")
        ex = [{**x, "valid_on_review": cp._exception_valid(x, today)} for x in doc.get("exceptions") or [] if x.get("status") == "approved"]
        bid = uuid.uuid4().hex[:12]
        x = {"id": bid, "study": sid, "policy": pid, "state": "review", "requested_revision": rev, "approved_revision": None,
             "doc": doc, "doc_sha": _sha(_doc_content(doc)), "qplan": qp,
             "source": {k: v for k, v in src.items() if k != "patch"}, "source_patch": make_patch(self.base_pack(sid), pk),
             "pack": {"id": pk["pack"]["id"], "version": pk["pack"]["version"], "sha256": src["sha256"]},
             "today": today, "tz": time.strftime("%z") or "local", "calc_version": cp.CALC_VERSION,
             "criteria": crit, "exceptions": ex, "run": run, "labels": labels, "rows": rows, "approvals": [],
             "revisions": [], "history": [], "created": self.now()}
        return x

    def _run_summary(self, rid, cand, pk, q, qp):
        """확정 묶음에 넣을 실행 요약. 실행 후보의 실제 팩 해시가 (출처 + 계획 수량)의 기대 해시와 같아야 「검증 완료」."""
        try:
            st = self.app.store.status(rid)
        except Exception:
            return {"id": rid, "cand": cand, "verified": False, "state": "기록 없음"}
        cand = cand or next((k for k in (st.get("labels") or {}) if k != st.get("baseline")), st.get("baseline"))
        exp = cp.pack_sha(cp.apply_quantities(pk, q)[0]) if q else cp.pack_sha(pk)
        got = (st.get("candidate_sha") or {}).get(cand)
        snap = self.run_policy(rid) or {}
        out = {"id": rid, "cand": cand, "label": (st.get("labels") or {}).get(cand), "expected_sha": exp, "actual_sha": got,
               "verified": bool(got) and got == exp and st.get("status") == "done", "status": st.get("status"),
               "seeds": st.get("seeds"), "runs": st.get("runs"), "cohorts": st.get("cohorts"),
               "criteria": {"id": snap.get("criteria"), "revision": snap.get("criteria_revision"), "body": snap.get("criteria_body")}}
        if st.get("status") == "done":
            try:
                res = self.compare_result({"run": rid})
                g = ((res.get("growth") or {}).get("by_candidate") or {}).get(cand) or {}
                sup = (res["candidates"].get(cand) or {}).get("supply") or {}
                out["verdict"] = {"metrics": [{k: m.get(k) for k in ("key", "label", "achieved", "n", "value", "pass")}
                                              for m in g.get("metrics") or []],
                                  "supply": {k: sup.get(k) for k in ("n", "in_total", "out_total", "balance")},
                                  "item": res.get("item"), "T": res.get("T")}
            except Exception as e:                       # 판정 실패도 기록(빈 성공으로 두지 않음)
                out["verdict"] = {"error": str(e)}
        if got != exp:
            out["mismatch"] = "실행 후보의 게임 데이터가 이 계획과 다릅니다"
        return out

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

    def get_qplan(self, qid, revision=None, study=None):
        r = _read(self._ppath(qid)) if self._ppath(qid).exists() else None
        if r is None or (study and r.get("study") != study):
            raise ReviewError(404, "없는 수량 계획입니다")
        revs = r["revisions"]
        x = revs[-1] if not revision else next((y for y in revs if y["revision"] == int(revision)), None)
        if x is None:
            raise ReviewError(404, f"없는 판입니다: {revision}")
        src = {k: v for k, v in (x.get("source") or {}).items() if k != "patch"}
        return {"id": r["id"], "name": x.get("name") or r.get("name"), "study": r["study"], "policy": r.get("policy"),
                "revision": x["revision"], "latest_revision": revs[-1]["revision"], "quantities": x["quantities"],
                "source": src, "content_sha": _sha(x["quantities"]), "copied_from": r.get("copied_from"),
                "revisions": [{k: y.get(k) for k in ("revision", "saved", "by", "reason", "name")} for y in revs]}

    def _qplan_rev(self, qid, revision=None):
        r = _read(self._ppath(qid)) if self._ppath(qid).exists() else None
        if r is None:
            raise ReviewError(404, "없는 수량 계획입니다")
        x = r["revisions"][-1] if not revision else next((y for y in r["revisions"] if y["revision"] == int(revision)), None)
        if x is None:
            raise ReviewError(404, f"없는 판입니다: {revision}")
        return r, x

    @staticmethod
    def _clean_quantities(q):
        if not isinstance(q, dict):
            raise ReviewError(400, "quantities: {콘텐츠: {규칙ID|품목: 수량}}가 필요합니다")
        clean, errs = {}, []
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
        return clean, errs

    def save_qplan(self, b):
        """수량 계획의 새 판. 출처(종류·ID·해시)와 그 출처의 전체 팩을 다시 만들 수 있는 패치를 함께 고정한다."""
        sid = b.get("study")
        pk, src = self.source_pack(b)
        clean, errs = self._clean_quantities(b.get("quantities"))
        _p, _ch, aerrs = cp.apply_quantities(pk, clean)
        errs += aerrs
        if errs:
            raise ReviewError(400, "계획 수량을 저장할 수 없습니다", errors=errs)
        if b.get("policy"):
            self._doc_rec(b["policy"], sid)                    # 다른 게임·없는 정책의 계획을 만들지 않는다
        qid = b.get("id")
        t = self.now()
        frozen = {**src, "patch": make_patch(self.base_pack(sid), pk), "base_sha": cp.pack_sha(self.base_pack(sid))}
        with self.lock:
            if qid and self._ppath(qid).exists():
                r = _read(self._ppath(qid))
                if r.get("study") != sid:
                    raise ReviewError(400, "다른 게임의 수량 계획입니다")
                last = r["revisions"][-1]
                if int(b.get("base_revision") or 0) != last["revision"]:
                    raise ReviewError(409, f"다른 곳에서 먼저 저장했습니다(지금 {last['revision']}판). 입력값은 화면에 남아 있습니다.",
                                      current_revision=last["revision"],
                                      changes=cp.diff_docs(last["quantities"], clean)[:80])
                if (last.get("source") or {}).get("key") not in (None, src["key"]) and not b.get("rebase"):
                    raise ReviewError(409, f"이 계획은 「{last['source'].get('label')}」 기준입니다. 다른 출처(「{src['label']}」)와 섞지 않습니다.",
                                      source={k: v for k, v in last["source"].items() if k != "patch"}, current_source=src, changes=[])
                rev = last["revision"] + 1
            else:
                qid = qid if (qid and PID_RE.match(qid)) else uuid.uuid4().hex[:12]
                r = {"id": qid, "study": sid, "policy": b.get("policy"), "name": str(b.get("name") or "수량 계획")[:80],
                     "revisions": []}
                if b.get("copied_from"):
                    r["copied_from"] = b["copied_from"]
                rev = 1
            if b.get("name"):
                r["name"] = str(b["name"])[:80]
            r["revisions"].append({"revision": rev, "saved": t, "by": _who(b.get("by")), "name": r["name"],
                                   "reason": str(b.get("reason") or "")[:300], "quantities": clean,
                                   "source": frozen, "policy_revision": b.get("policy_revision")})
            _write(self._ppath(qid), r)
        return self.get_qplan(qid)

    # ------------------------------------------------------------ 하나의 출처·계획 해석(모든 화면·변경안·비교가 같은 경로)
    def _frozen_pack(self, sid, fs):
        """계획에 고정한 출처 팩을 다시 만든다. 원본 게임 데이터가 바뀌어 그대로 만들 수 없으면 출처 충돌."""
        if "patch" not in (fs or {}):
            return None
        pk = merge_patch(self.base_pack(sid), fs["patch"])
        if fs.get("sha256") and cp.pack_sha(pk) != fs["sha256"]:
            raise ReviewError(409, "계획을 세울 때의 게임 데이터를 다시 만들 수 없습니다(원본 데이터가 바뀜). 새 계획으로 복사하세요.",
                              conflict="source_unrecoverable", options=_OPTIONS[1:])
        return pk

    def _resolve_plan(self, b, sid, pk, src, qid, qrev, policy, require_latest=False):
        """계획 하나를 지금 출처에 맞춘다. 반환: (수량, 계획 정보, 쓸 출처 팩, 출처). 바뀐 출처는 확인 전 409."""
        r, x = self._qplan_rev(qid, qrev)
        if r.get("study") != sid:
            raise ReviewError(400, "다른 게임의 수량 계획입니다")
        if policy and r.get("policy") and r["policy"] != policy:
            raise ReviewError(400, f"다른 정책({r['policy']})의 수량 계획입니다")
        last = r["revisions"][-1]["revision"]
        if require_latest and x["revision"] != last:
            raise ReviewError(409, f"화면의 계획은 {x['revision']}판이고 지금은 {last}판입니다. 다시 불러오세요.",
                              current_revision=last, conflict="stale_plan")
        fs = x.get("source") or {}
        info = {"id": r["id"], "revision": x["revision"], "name": x.get("name") or r.get("name"),
                "content_sha": _sha(x["quantities"]), "source_sha": fs.get("sha256")}
        if fs.get("key") and fs["key"] != src["key"] and not (fs.get("kind") in ("base", "editing") and src["kind"] in ("base", "editing")):
            raise ReviewError(409, f"계획은 「{fs.get('label')}」 기준이라 지금 보는 「{src['label']}」에 섞지 않습니다",
                              conflict="other_source", source={k: v for k, v in fs.items() if k != "patch"}, current_source=src)
        if fs.get("sha256") and fs["sha256"] != src["sha256"]:
            how = b.get("resolve")
            old = self._frozen_pack(sid, fs)
            if how == "open_old":
                osrc = {k: v for k, v in fs.items() if k not in ("patch", "base_sha")}
                osrc["label"] = f"{fs.get('label')} · 계획 당시 기준(고정본)"
                osrc["frozen"] = True
                return x["quantities"], info, old, osrc
            if how == "copy_new":
                nq = self.save_qplan({"study": sid, "policy": r.get("policy"), "quantities": x["quantities"],
                                      "name": f"{x.get('name') or r.get('name')} (바뀐 기준 복사)"[:80], "copied_from": r["id"],
                                      "reason": f"{r['id']} {x['revision']}판을 바뀐 출처로 복사",
                                      **{k: b[k] for k in ("pack", "draft", "run", "cand") if k in b}})
                info = {"id": nq["id"], "revision": nq["revision"], "name": nq["name"], "content_sha": nq["content_sha"],
                        "source_sha": src["sha256"], "copied_from": {"id": r["id"], "revision": x["revision"]}}
                return nq["quantities"], info, pk, src
            ch = cp.diff_docs(old, pk) if old is not None else []
            raise ReviewError(409, "계획을 세운 뒤 같은 출처의 게임 데이터가 바뀌었습니다. 확인 전에는 만들지 않습니다.",
                              conflict="source_changed", changes=ch[:80], options=_OPTIONS,
                              plan={"id": r["id"], "revision": x["revision"]},
                              source={k: v for k, v in fs.items() if k != "patch"}, current_source=src)
        return x["quantities"], info, pk, src

    def _quantities(self, b, src):
        """화면 판정용 수량(읽기). 출처가 다르거나 바뀌었으면 섞지 않고 그 사실을 돌려준다(쓰기 경로는 _resolve_plan)."""
        if isinstance(b.get("quantities"), dict):
            return b["quantities"], None
        if b.get("qplan"):
            try:
                r, x = self._qplan_rev(b["qplan"], b.get("qplan_revision"))
            except ReviewError:
                return {}, {"message": "기록 없음: 수량 계획을 찾지 못했습니다"}
            fs = x.get("source") or {}
            if fs.get("key") and fs["key"] != src["key"] and not (fs.get("kind") in ("base", "editing") and src["kind"] in ("base", "editing")):
                return {}, {"source": {k: v for k, v in fs.items() if k != "patch"}, "current": src,
                            "message": f"계획은 「{fs.get('label')}」 기준이라 지금 보는 「{src['label']}」에 섞지 않았습니다"}
            if fs.get("sha256") and fs["sha256"] != src["sha256"]:
                return {}, {"source": {k: v for k, v in fs.items() if k != "patch"}, "current": src, "conflict": "source_changed",
                            "options": _OPTIONS, "message": "계획을 세운 뒤 출처 데이터가 바뀌었습니다: 기존 기준으로 열거나 새 계획으로 복사하세요"}
            return x["quantities"], None
        return {}, None

    def _today(self):
        return self.now()[:10]

    def guide(self, b):
        pk, src = self.source_pack(b)
        doc, none = self._policy_for(b, pk)
        q, mis = self._quantities(b, src)
        cid = b.get("content")
        if cid not in pk.get("contents", {}):
            raise ReviewError(404, f"없는 콘텐츠입니다: {cid}")
        owned = [x for x in (b.get("owned") or []) if isinstance(x, str)][:20]
        stock = b.get("stock") if isinstance(b.get("stock"), dict) else None
        g = cp.guide(doc, pk, cid, q, self._today(), owned, stock)
        g["source"] = src
        g["quantity_mismatch"] = mis
        if b.get("qplan") and not mis and not isinstance(b.get("quantities"), dict):
            qp = self.get_qplan(b["qplan"], b.get("qplan_revision"))
            g["qplan"] = {"id": qp["id"], "revision": qp["revision"], "name": qp["name"], "latest_revision": qp["latest_revision"]}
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
        o = cp.overview(doc, pk, q, self._today())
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
        today = self._today()
        out = []
        for cid in pk["contents"]:
            a, c = cp.guide(doc, pk, cid, q, today), cp.guide(nd, pk, cid, q, today)
            sa = [(x["item"], x["when"], x["status"], cp.rec_text(x["criterion"])) for x in a["lines"]]
            sc = [(x["item"], x["when"], x["status"], cp.rec_text(x["criterion"])) for x in c["lines"]]
            ta = (a["type"] or {}).get("id"), (a["stage"] or {}).get("id")
            tc = (c["type"] or {}).get("id"), (c["stage"] or {}).get("id")
            if sa != sc or ta != tc:
                out.append({"content": cid, "name": a["content"]["name"], "before": {"type": ta[0], "stage": ta[1], "lines": sa},
                            "after": {"type": tc[0], "stage": tc[1], "lines": sc}})
        return {"affected": out, "today": today, "note": "판정만 바뀝니다. 다른 콘텐츠의 지급 수량은 자동으로 바꾸지 않습니다."}

    # ------------------------------------------------------------ 변경안(게임 데이터) 만들기
    def _build(self, b, sid, base, pk, src, q):
        """계획 수량을 출처 전체 사본에 넣고 검증한다(저장하지 않음). 반환: patch, 새 팩, 해시, 바뀐 지급, 경고."""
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
        return {"patch": copy.deepcopy(patch), "pack": newp, "sha": cp.pack_sha(newp), "changed": changed,
                "warnings": supply_check(newp)[1]}

    def _save_built(self, sid, built, name, origin):
        """검증한 변경안을 저장한다. 같은 결과(전체 팩 해시)이고 지금도 그 내용 그대로인 변경안만 다시 쓴다.
        이후 편집된 변경안(해시가 달라짐)은 재사용하지 않고 새 ID를 만들며, 그 편집본은 건드리지 않는다."""
        base = self.base_pack(sid)
        for d in self.app.store.list_drafts(sid):
            o = d.get("origin") or {}
            if o.get("content_policy_sha") != built["sha"]:
                continue
            dd = self.app.store.get_draft(d["id"])
            if cp.pack_sha(merge_patch(base, dd.get("patch") or {})) == built["sha"]:
                return dd["id"], True
        d = self.app.store.save_draft(sid, name, built["patch"], base=self.app.base_revision(sid),
                                      origin={**origin, "content_policy_sha": built["sha"]})
        return d["id"], False

    def make_draft(self, b):
        """계획 수량을 출처 전체 사본에 넣고, 검증을 통과한 경우에만 변경안을 만든다(비교와 같은 계산).
        같은 계획 판을 다시 누르면 같은 변경안(내용이 그대로일 때만)을 돌려준다."""
        sid = b.get("study")
        base = self.app.studies.get(sid)["baseline_pack"]
        pk, src = self.source_pack(b)
        if b.get("expect_sha") and b["expect_sha"] != src["sha256"]:
            raise ReviewError(409, "계획을 세운 뒤 기준 게임 데이터가 바뀌었습니다. 최신 데이터에 임의로 덮어쓰지 않습니다.",
                              current_source=src, options=_OPTIONS)
        if isinstance(b.get("quantities"), dict):
            q, info = self._clean_quantities(b["quantities"])[0], None
        elif b.get("qplan"):
            q, info, pk, src = self._resolve_plan(b, sid, pk, src, b["qplan"], b.get("qplan_revision"), b.get("policy"),
                                                  bool(b.get("require_latest")))
        else:
            raise ReviewError(400, "수량 계획(qplan) 또는 수량이 필요합니다")
        built = self._build(b, sid, base, pk, src, q)
        name = str(b.get("name") or f"보상 계획 반영 · {', '.join(sorted({c['content'] for c in built['changed']}))[:60]}")[:100]
        did, reused = self._save_built(sid, built, name, {"content_policy": b.get("policy"), "qplan": (info or {}).get("id"),
                                                          "qplan_revision": (info or {}).get("revision"), "source": src})
        return {"draft": did, "reused": reused, "changed": built["changed"], "warnings": built["warnings"],
                "patch": built["patch"], "expected_sha": built["sha"], "qplan": info, "source": src}

    # ------------------------------------------------------------ 기준과 비교(자동 플레이)
    def _request_hash(self, b):
        return _sha({k: v for k, v in b.items() if k not in ("request_key",)})

    def compare(self, b):
        """한 번에 고정한 출처(BASE)와 계획 후보 전체를 먼저 모두 검증하고, 기대 해시와 함께 제출한다.
        - 후보 하나라도 실패하면 제출·부분 저장 없음. 실행 기록(정책·계획 판·출처·기준·날짜)은 제출 전에 쓴다.
        - request_key: 같은 키 + 같은 내용 → 같은 실행 하나, 같은 키 + 다른 내용 → 409."""
        key = b.get("request_key")
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", key)):
            raise ReviewError(400, "request_key: 영문·숫자·_- 1~64자")
        if key is None:
            return self._compare(b)
        rq = self.root / "requests" / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"
        h = self._request_hash(b)
        with self.req_lock:
            if rq.exists():
                old = _read(rq)
                if old["body_sha"] != h:
                    raise ReviewError(409, "같은 요청 키로 다른 내용을 보냈습니다. 새 요청으로 다시 보내세요.", conflict="request_key")
                st = self.app.store.status(old["run"])
                return {"run": old["run"], "status": st, "candidates": old.get("candidates", []), "repeated": True}
            res = self._compare(b, key)
            _write(rq, {"body_sha": h, "run": res["run"], "candidates": res["candidates"], "at": self.now()})
            return res

    def _compare(self, b, request_key=None):
        sid = b.get("study")
        st = self.app.studies.get(sid)
        base = st["baseline_pack"]
        pid = b.get("policy")
        pdoc = None
        if pid:
            pdoc, _m = self.get_doc(pid, sid, b.get("policy_revision"))
        pk, src = self.source_pack({k: v for k, v in b.items() if k != "quantities"})
        derived = None
        if src["kind"] == "run":                       # 과거 실행에서 파생: 그 실행의 요청 조건을 물려받는다
            derived = _read(self.app.store.run_dir(src["run"]) / "request.json")
        plans, frozen_src = [], None
        for i, c in enumerate(b.get("candidates") or []):
            k = str(c.get("key") or f"P{i + 1}")
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,15}", k) or k == "BASE":
                raise ReviewError(400, f"후보 키가 올바르지 않습니다: {k}")
            if isinstance(c.get("quantities"), dict):
                q, qerrs = self._clean_quantities(c["quantities"])
                if qerrs:
                    raise ReviewError(400, f"{k}: 계획 수량이 올바르지 않습니다", errors=qerrs, candidate=k)
                plans.append((k, c, q, None, pk, src))
                continue
            if not c.get("qplan"):
                raise ReviewError(400, f"{k}: 수량 계획(qplan) 또는 수량이 필요합니다")
            q, info, cpk, csrc = self._resolve_plan(b, sid, pk, src, c["qplan"], c.get("qplan_revision"), pid,
                                                    bool(c.get("require_latest") or b.get("require_latest")))
            plans.append((k, c, q, info, cpk, csrc))
            if csrc.get("frozen"):
                if frozen_src and frozen_src[1]["sha256"] != csrc["sha256"]:
                    raise ReviewError(409, "후보마다 고정된 출처가 달라 한 비교에서 같은 기준으로 돌릴 수 없습니다")
                frozen_src = (cpk, csrc)
        if not plans:
            raise ReviewError(400, "비교할 계획 후보가 필요합니다")
        if frozen_src:                                 # 「기존 기준으로 열기」: BASE와 모든 후보가 같은 고정 출처
            pk, src = frozen_src
            plans = [(k, c, q, info, pk, src) for k, c, q, info, _p, _s in plans]
        built, errors = {}, {}
        for k, c, q, info, cpk, csrc in plans:          # 모두 먼저 검증(저장 없음)
            try:
                built[k] = self._build(b, sid, base, cpk, csrc, q)
            except ReviewError as e:
                errors[k] = {"message": str(e), **e.extra}
        if errors:
            raise ReviewError(400, "검증을 통과하지 못한 후보가 있어 아무것도 만들지 않았습니다", candidate_errors=errors)
        base_patch = make_patch(base, pk)
        cands = [{"key": "BASE", "label": str(b.get("base_label") or f"기준 · {src['label']}")[:80], "patch": base_patch,
                  "expect_sha": src["sha256"]}]
        made = []
        for k, c, q, info, cpk, csrc in plans:
            bt = built[k]
            did, reused = self._save_built(sid, bt, str(c.get("label") or f"보상 계획 반영 · {k}")[:100],
                                           {"content_policy": pid, "qplan": (info or {}).get("id"),
                                            "qplan_revision": (info or {}).get("revision"), "source": csrc})
            cands.append({"key": k, "label": str(c.get("label") or (info or {}).get("name") or k)[:80], "patch": bt["patch"],
                          "from_draft": did, "expect_sha": bt["sha"]})
            made.append({"key": k, "draft": did, "changed": bt["changed"], "reused": reused, "expected_sha": bt["sha"],
                         "qplan": info, "quantities": q})
        dflt = derived or {}
        req = {"study": sid, "candidates": cands, "baseline": "BASE",
               "cohorts": b.get("cohorts") or dflt.get("cohorts") or ["novice_25"],
               "modes": b.get("modes") or dflt.get("modes") or ["linked"],
               "runs": b.get("runs") or dflt.get("runs") or 40,
               "seeds": b.get("seeds") or dflt.get("seeds") or [3101, 3102, 3103],
               "experiment_type": "linked_unlock", "records": True,
               "title": str(b.get("title") or "보상 계획 비교")[:100]}
        if src["kind"] == "run" and not src.get("frozen"):
            req["settings_from_run"] = src["run"]
            for c in cands:
                c.setdefault("from_run", {"run": src["run"], "cand": src["cand"]})
        crit = self._criteria_for(b, pdoc, sid)
        snap = {"policy": pid, "policy_revision": pdoc["_revision"] if pdoc else None,
                "policy_sha": _sha(_doc_content(pdoc)) if pdoc else None,
                "source": {k: v for k, v in src.items() if k != "patch"},
                "base_expected_sha": src["sha256"], "candidates": made, "criteria": crit["id"],
                "criteria_revision": crit["revision"], "criteria_body": crit["body"], "criteria_example": crit["example"],
                "type_checks": self._type_checks(pdoc, sid) if pdoc else {},
                "item": b.get("item"), "T": b.get("T", 150), "today": self._today(), "tz": time.strftime("%z") or "local",
                "calc_version": cp.CALC_VERSION, "request_key": request_key, "derived_from": (
                    {"run": src["run"], "cand": src["cand"]} if src["kind"] == "run" else None),
                "created": self.now()}
        st2 = self.app.create_run(req, files={"content_policy.json": snap})
        return {"run": st2["id"], "status": st2, "candidates": made, "frozen": snap["source"]}

    def _criteria_for(self, b, pdoc, sid):
        """비교의 성장 기준: 요청에 지정 → 정책 유형에 지정한 기준(하나일 때) → 예시 ex_first_gear(예시로 표시). 본문을 함께 고정."""
        cid, rev = b.get("criteria"), b.get("criteria_revision")
        if not cid and pdoc:
            chosen = {(t["check"].get("criteria_id"), t["check"].get("criteria_revision"))
                      for t in pdoc["types"].values() if (t.get("check") or {}).get("mode") == "criteria"}
            if len(chosen) == 1:
                cid, rev = next(iter(chosen))
        cid = cid or "ex_first_gear"
        try:
            body, rev = self.app.review.doc_of(cid, int(rev) if rev else None, sid)
        except ReviewError:
            body, rev = None, rev
        return {"id": cid, "revision": rev, "body": body, "example": str(cid).startswith("ex_")}

    def _type_checks(self, pdoc, sid):
        out = {}
        for tid, t in pdoc["types"].items():
            ck = t.get("check") or {"mode": "manual"}
            row = {"mode": ck.get("mode", "manual"), "criteria_id": ck.get("criteria_id"),
                   "criteria_revision": ck.get("criteria_revision"), "body": None}
            if row["mode"] == "criteria" and row["criteria_id"]:
                try:
                    row["body"], _r = self.app.review.doc_of(row["criteria_id"], row["criteria_revision"], sid)
                except ReviewError:
                    row["missing"] = True
            out[tid] = row
        return out

    def run_policy(self, rid):
        p = self.app.store.run_dir(rid) / "content_policy.json"
        return _read(p) if p.exists() else None

    def _evaluate(self, sid, rid, st, crit, cohorts):
        """성장 결과(자동 플레이 지표). 선택한 집단을 분모로 쓴다. 표본 0명은 「표본 없음」(통과로 보지 않음)."""
        c2 = copy.deepcopy(crit)
        pop = c2.setdefault("population", {})
        pop["cohorts"] = list(cohorts)
        by, errs = {}, {}
        recs, _st = self.app.review.records(rid)
        mode = "linked" if "linked" in recs else next(iter(recs))
        for k in (st.get("labels") or {}):
            rows = [r for kk, v in recs[mode].items() if kk.split("|")[0] == k and kk.split("|")[1] in cohorts for r in v]
            if not rows:
                errs[k] = "표본 없음"
                continue
            try:
                by[k] = rv.evaluate_candidate(c2, rows, self.app.review._pack_for(rid, k))
            except rv.CriteriaError as e:
                errs[k] = e.errors
        return by, errs

    def compare_result(self, b):
        """지급 기준(정책 범위 판정)과 성장 결과(자동 플레이 지표)를 따로. 같은 선택(집단)·같은 기간(누적 T분)·같은 분모.
        성장 기준은 실행 때 고정한 본문으로 판정한다. 다른 판은 요청에 판을 명시할 때만(명시적 재판정)."""
        rid = str(b.get("run") or "").replace("run:", "")
        st = self.app.store.status(rid)
        snap = self.run_policy(rid) or {}
        if st["status"] != "done":
            return {"status": st["status"], "state": "검증 전", "snapshot": snap}
        sid = st["study"]
        item = b.get("item") or snap.get("item")
        T = float(b.get("T") or snap.get("T") or 150)
        run_cohorts = list(st.get("cohorts") or ["novice_25"])
        # 성장 기준: 명시적 재판정(ID+판) → 실행 때 고정한 본문 → 예전 실행(본문 없음)은 예시만 그 판으로, 아니면 기록 없음
        if b.get("criteria"):
            try:
                body, crev = self.app.review.doc_of(b["criteria"], int(b["criteria_revision"]) if b.get("criteria_revision") else None, sid)
            except ReviewError as e:
                body, crev = None, b.get("criteria_revision")
            crit_id, how = b["criteria"], "명시한 판으로 다시 판정"
        elif snap.get("criteria_body"):
            body, crev, crit_id, how = snap["criteria_body"], snap.get("criteria_revision"), snap.get("criteria"), "실행 때 고정한 기준"
        elif str(snap.get("criteria") or "ex_first_gear").startswith("ex_"):
            crit_id = snap.get("criteria") or "ex_first_gear"
            body, crev = self.app.review.doc_of(crit_id, None, sid)
            how = "예시 기준(예전 실행: 판 기록 없음)"
        else:
            body, crev, crit_id, how = None, None, snap.get("criteria"), "기록 없음"
        sel = b.get("cohort")
        if sel in (None, ""):
            pc = [c for c in ((body or {}).get("population") or {}).get("cohorts") or [] if c in run_cohorts]
            cohorts = pc if ((body or {}).get("population") or {}).get("cohorts") else run_cohorts
        elif sel == "all":
            cohorts = run_cohorts
        else:
            cohorts = [sel] if sel in run_cohorts else []
        recs, _ = self.app.review.records(rid)
        mode = "linked" if "linked" in recs else next(iter(recs))
        keys = list(st.get("labels") or {})
        out = {"run": rid, "state": "결과 있음", "T": T, "item": item, "labels": st.get("labels"), "snapshot": snap,
               "baseline": st.get("baseline"), "candidates": {}, "growth": None, "notes": [],
               "selection": {"cohorts": cohorts, "mode": mode, "T": T, "clock": "누적 플레이 분",
                             "denominator": "선택한 집단의 시작 인원"}}
        if body:
            by, errs = self._evaluate(sid, rid, st, body, cohorts) if cohorts else ({}, {k: "표본 없음" for k in keys})
            out["growth"] = {"criteria": crit_id, "criteria_revision": crev, "how": how, "by_candidate": by, "errors": errs,
                             "example": str(crit_id).startswith("ex_")}
        else:
            out["growth"] = {"criteria": crit_id, "criteria_revision": crev, "how": how, "state": "기록 없음", "by_candidate": {}}
        tcs = b.get("type_checks") if isinstance(b.get("type_checks"), dict) else snap.get("type_checks")
        if tcs:
            out["growth"]["by_type"] = self._by_type(sid, rid, st, tcs, cohorts, explicit=isinstance(b.get("type_checks"), dict))
        doc = None
        if snap.get("policy"):
            try:
                doc, _ = self.get_doc(snap["policy"], sid, snap.get("policy_revision"))
            except ReviewError:
                doc = None
        for k in keys:
            pk = self.app.review._pack_for(rid, k)
            rows = [r for kk, v in recs[mode].items() if kk.split("|")[0] == k and kk.split("|")[1] in cohorts for r in v]
            n = len(rows)
            sup = {"n": n, "by_source": {}, "in_total": 0, "out_total": 0, "balance": 0, "cycle": {},
                   "observed": sum(1 for r in rows if (r.get("end") or 0) >= T - 1e-9),
                   "state": "보류" if n == 0 else "집계"}
            if item and n:
                rule_c = {rid2: r2.get("content") for rid2, r2 in pk.get("reward_rules", {}).items()}
                cyc = {}
                for r in rows:
                    for t, kind, cur, qn, who, _cy in r["ledger"]:
                        if cur != item or t > T + 1e-9:
                            continue
                        if kind in ("in", "xin"):
                            s2 = rule_c.get(who) or who
                            sup["by_source"][s2] = sup["by_source"].get(s2, 0) + qn
                            sup["in_total"] += qn
                        elif kind in ("out", "xout"):
                            sup["out_total"] += qn
                    sup["balance"] += (r.get("opening") or {}).get(item, 0)
                    R = rv.Rec(r, pk)
                    for cn, t0 in (r.get("cycles") or {}).items():
                        if t0 is None or int(cn) < 2:
                            continue
                        tt = R.totals(item, t0, int(cn))      # 회차 진입 시각: 기초(앞 회차 거래 모두) · 그 시각 이 회차 소비 · 직후 잔고
                        cyc.setdefault(cn, []).append({"open": tt["open"], "out": tt.get("out", 0) + tt.get("xout", 0),
                                                       "in": tt.get("in", 0) + tt.get("xin", 0), "bal": tt["bal"]})
                sup["balance"] += sup["in_total"] - sup["out_total"]
                for cn, xs in sorted(cyc.items(), key=lambda kv: int(kv[0])):
                    m = len(xs)
                    sup["cycle"][cn] = {"entered": m, "of": n, "open_mean": sum(x["open"] for x in xs) / m,
                                        "out_mean": sum(x["out"] for x in xs) / m, "bal_mean": sum(x["bal"] for x in xs) / m,
                                        "samples": xs, "at": "회차 진입 시각(회차 기준 0분)",
                                        "note": "기초 = 앞 회차 거래까지의 잔고(이월), 소비 = 진입 시각 이 회차 소비, 잔고 = 진입 직후"}
                sup["carry"] = {"entered": len(cyc.get("2", [])),
                                "mean": (sum(x["open"] for x in cyc["2"]) / len(cyc["2"])) if cyc.get("2") else None}
                sup["names"] = {c: pk["contents"][c]["name"] for c in sup["by_source"] if c in pk.get("contents", {})}
            pol = None
            if doc:
                try:
                    vd = cp.validate(doc, pk)
                    o = cp.overview(vd, pk, None, snap.get("today"))
                    pol = {"out_of_range": o["out_of_range"], "count": len(o["out_of_range"]),
                           "today": snap.get("today") or "기록 없음"}
                except cp.PolicyError as e:
                    pol = {"error": e.errors}
            out["candidates"][k] = {"supply": sup, "policy": pol if doc else {"none": "당시 정책 기록 없음"}}
        out["notes"].append(f"유입·지출·잔고는 누적 {T:g}분까지, 집단 {', '.join(cohorts) or '없음'} 표본 기준 합계입니다. 같은 거래는 한 번만 셉니다.")
        if "fixed_activity" not in recs:
            out["notes"].append("활동 고정 참고값은 이 실행에 없습니다(자동 플레이 결과만 주 판단).")
        return out

    def _by_type(self, sid, rid, st, tcs, cohorts, explicit=False):
        """유형마다 지정한 기준(ID·판·본문)으로 따로 판정. 직접 검토는 자동 통과 없음, 기준 없음·표본 없음을 구분."""
        out = {}
        for tid, tc in tcs.items():
            mode = (tc or {}).get("mode", "manual")
            if mode != "criteria":
                out[tid] = {"state": "직접 검토", "mode": mode}
                continue
            body = None if explicit else tc.get("body")
            if body is None and tc.get("criteria_id") and tc.get("criteria_revision"):
                try:
                    body, _r = self.app.review.doc_of(tc["criteria_id"], int(tc["criteria_revision"]), sid)
                except ReviewError:
                    body = None
            row = {"criteria_id": tc.get("criteria_id"), "criteria_revision": tc.get("criteria_revision")}
            if not body:
                out[tid] = {**row, "state": "기준 없음"}
                continue
            pc = [c for c in (body.get("population") or {}).get("cohorts") or cohorts if c in cohorts]
            if not pc:
                out[tid] = {**row, "state": "표본 없음", "n": 0}
                continue
            by, errs = self._evaluate(sid, rid, st, body, pc)
            n = sum(len(v.get("metrics") or []) and (v["metrics"][0].get("n") or 0) for v in by.values())
            out[tid] = {**row, "state": "판정" if by and n else "표본 없음", "cohorts": pc, "by_candidate": by, "errors": errs}
        return out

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

    # ------------------------------------------------------------ 공유: 내보내기·가져오기
    def export(self, b, fmt):
        if b.get("bundle"):
            return self._export_bundle(self._bundle(b["bundle"], b.get("study")), fmt)
        pid, sid = b.get("policy"), b.get("study")
        d, meta = self.get_doc(pid, sid, b.get("revision"))
        pk, src = self.source_pack(b)
        doc = cp.validate(d, pk)
        q, _ = self._quantities(b, src)
        today = self._today()
        rows = cp.payout_rows(doc, pk, q, today)
        if fmt == "json":
            return {"format": cp.FORMAT, "exported": self.now(), "revision": d["_revision"],
                    "pack": {"id": pk["pack"]["id"], "version": pk["pack"]["version"], "sha256": src["sha256"]},
                    "source": {k: src.get(k) for k in ("kind", "label", "sha256")}, "doc": cp.strip(doc),
                    "quantities": q, "history": meta.get("history", []), "revisions": meta.get("revisions", []),
                    "rows": rows, "today": today, "calc_version": cp.CALC_VERSION,
                    "labels": ["수량 미포함"] if not q else [], "note": "검토 묶음이 아닌 지금 판(공유는 확정 묶음 링크를 쓰세요)"}
        if fmt == "csv":
            return _csv_text(rows)
        return self._html(doc, meta.get("revisions", []), pk["pack"], src, rows, {"labels": [], "qplan": None, "run": None,
                                                                                 "revision": d["_revision"], "today": today})

    def _bundle_json(self, x):
        rev = x.get("approved_revision") or x.get("requested_revision")
        body = {"format": cp.FORMAT, "kind": "content-policy-bundle/1", "bundle": x["id"], "state": x["state"],
                "revision": rev, "policy": x["policy"], "pack": x["pack"], "source": x["source"], "source_patch": x.get("source_patch"),
                "doc": x["doc"], "quantities": (x.get("qplan") or {}).get("quantities") or {},
                "qplan": {k: v for k, v in (x.get("qplan") or {}).items() if k != "quantities"} or None,
                "criteria": x.get("criteria"), "exceptions": x.get("exceptions"), "approvals": x.get("approvals"),
                "run": x.get("run"), "labels": x.get("labels"), "rows": x.get("rows"), "today": x.get("today"), "tz": x.get("tz"),
                "calc_version": x.get("calc_version"),
                "revisions": [r for r in x.get("revisions") or [] if r.get("revision") is not None and r["revision"] <= (rev or 0)],
                "history": [h for h in x.get("history") or [] if (h.get("revision") or 0) <= (rev or 0)],
                "imported": x.get("imported")}
        body["content_sha"] = _sha(_hash_body(body))
        return body

    def _export_bundle(self, x, fmt):
        """확정·검토 묶음 링크: HTML·CSV·JSON이 같은 고정 데이터에서 나온다. 이후 이름·수량 변경은 섞이지 않는다."""
        body = self._bundle_json(x)
        if fmt == "json":
            return {**body, "exported": self.now()}
        if fmt == "csv":
            return _csv_text(x.get("rows") or [])
        pk = {"id": x["pack"]["id"], "version": x["pack"]["version"], "title": x["pack"]["id"]}
        doc = {**x["doc"], "_revision": body["revision"]}
        return self._html(doc, body["revisions"], pk, {**x["source"], "sha256": x["pack"]["sha256"]}, x.get("rows") or [],
                          {"labels": x.get("labels") or [], "qplan": x.get("qplan"), "run": x.get("run"),
                           "revision": body["revision"], "today": x.get("today"), "bundle": x["id"], "state": x["state"],
                           "approvals": x.get("approvals") or [], "imported": x.get("imported")})

    def _html(self, doc, revisions, packinfo, src, rows, ctx):
        e = lambda v: html.escape(str("" if v is None else v), quote=True)
        types = "".join(f"<tr><td>{e(t['name'])}</td><td>{e(t['goal'])}</td><td>{e(t['guide'])}</td><td>{e(t['avoid'])}</td>"
                        f"<td>{e(t['metric'])}</td><td>{e(t['target'])}</td><td>{'직접 검토' if (t.get('check') or {}).get('mode', 'manual') == 'manual' else '지정 기준 ' + e((t.get('check') or {}).get('criteria_id')) + ' ' + e((t.get('check') or {}).get('criteria_revision')) + '판'}</td></tr>"
                        for t in doc["types"].values())
        st = {s: x for s, x in doc["stages"].items()}
        plans = "".join(f"<tr><td>{e(p['id'])}</td><td>{e(doc['types'].get(p['type'], {}).get('name', p['type']))}</td>"
                        f"<td>{e(st.get(p['stage'], {}).get('name', p['stage']))}</td><td>{e(p['goal'])}</td>"
                        f"<td>{e(', '.join(p['contents']))}</td>"
                        f"<td>{e(_lines_text(p))}</td><td>{e(p['note'])}</td></tr>"
                        for p in cp.active_plans(doc))
        pay = "".join("<tr>" + "".join(f"<td>{e(r.get(k))}</td>" for k, _l in cp.PAYOUT_COLUMNS) + "</tr>" for r in rows)
        exc = "".join(f"<tr><td>{e(x.get('content'))}</td><td>{e(x.get('item'))}</td><td>{e(cp.WHEN.get(x.get('when')))}</td>"
                      f"<td>{e(x.get('min'))}~{e(x.get('max'))}</td><td>{e(x.get('status'))}</td><td>{e(x.get('reason'))}</td><td>{e(x.get('review_at'))}</td></tr>"
                      for x in doc.get("exceptions") or []) or '<tr><td colspan="7">예외 없음</td></tr>'
        hist = "".join(f"<tr><td>{e(r.get('revision'))}</td><td>{e(r.get('saved'))}</td><td>{e(r.get('by'))}</td><td>{e(r.get('state'))}</td><td>{e(r.get('reason'))}</td></tr>"
                       for r in revisions)
        rev = ctx.get("revision")
        qp, run = ctx.get("qplan"), ctx.get("run")
        lab = "".join(f'<span class="tag">{e(x)}</span> ' for x in ctx.get("labels") or [])
        qline = (f"<p>수량 계획 「{e(qp.get('name'))}」 {e(qp.get('revision'))}판 · 계획 ID {e(qp.get('id'))}</p>" if qp else "<p>수량 계획 없음(정책만)</p>")
        if run:
            v = run.get("verdict") or {}
            ms = ", ".join(f"{m.get('label')} {m.get('achieved')}/{m.get('n')}" for m in v.get("metrics") or [] if m.get("n") is not None)
            sp = v.get("supply") or {}
            rline = (f"<p>실행 {e(run.get('origin') or run.get('id'))} · 후보 {e(run.get('cand'))} · "
                     f"{'검증 완료(실행 후보 = 이 계획)' if run.get('verified') else '실행 미검증'}"
                     f"{' · 가져온 실행 요약(읽기 전용)' if run.get('readonly') else ''} · {e(ms)} · "
                     f"{e(v.get('item'))} 유입 {e(sp.get('in_total'))} 소비 {e(sp.get('out_total'))} 잔고 {e(sp.get('balance'))}</p>")
        else:
            rline = "<p>실행 기록 없음</p>"
        appr = "".join(f"<li>{e(a.get('at'))} {e(a.get('by'))} {e(cp.REVIEW_STATES.get(a.get('state'), a.get('state')))} {e(a.get('revision'))}판</li>"
                       for a in ctx.get("approvals") or [])
        return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>{e(doc['title'])} · {e(rev)}판</title>
<style>body{{font-family:sans-serif;margin:24px;color:#1f2328}}table{{border-collapse:collapse;margin:8px 0 20px;font-size:13px}}th,td{{border:1px solid #d0d7de;padding:4px 6px;text-align:left;vertical-align:top}}th{{background:#f6f8fa}}.muted{{color:#57606a}}.tag{{border:1px solid #bf8700;border-radius:4px;padding:1px 6px;color:#7d4e00}}</style></head>
<body><h1>{e(doc['title'])}</h1>
<p class="muted">읽기 전용 공유본(서버 없이 열람) · 정책 {e(doc.get('id'))} · 버전 {e(doc.get('version'))} · {e(rev)}판 · 상태 {e(cp.REVIEW_STATES.get(ctx.get('state') or (doc.get('review') or {}).get('state'), ''))}
 · 게임 데이터 {e(packinfo.get('id'))} {e(packinfo.get('version'))} · 해시 {e(str(src.get('sha256'))[:16])} · 기준: {e(src.get('label'))}
 · 판정 날짜 {e(ctx.get('today') or '기록 없음')}{(' · 묶음 ' + e(ctx['bundle'])) if ctx.get('bundle') else ''}</p>
<p>{lab}</p>{qline}{rline}{('<ul>' + appr + '</ul>') if appr else ''}
<p class="muted">작성자·검토자 이름은 기록용 메모이며 권한 인증이 아닙니다. 「지급 기준」은 정책의 허용 수량이고, 「성장 결과」는 자동 플레이 실행에서만 판단합니다.</p>
<h2>유형별 정책</h2><table><tr><th>유형</th><th>목표</th><th>지급 방향</th><th>주의</th><th>검토 지표</th><th>목표 수치</th><th>판정</th></tr>{types}</table>
<h2>단계별 계획</h2><table><tr><th>ID</th><th>유형</th><th>단계</th><th>목표</th><th>대상 콘텐츠</th><th>지급 기준</th><th>산정 근거</th></tr>{plans}</table>
<h2>지급표(지급 기준 · 현행 · 계획)</h2><table><tr>{''.join(f'<th>{e(l)}</th>' for _k, l in cp.PAYOUT_COLUMNS)}</tr>{pay}</table>
<h2>예외</h2><table><tr><th>콘텐츠</th><th>품목</th><th>시점</th><th>허용</th><th>상태</th><th>사유</th><th>재검토</th></tr>{exc}</table>
<h2>판 기록</h2><table><tr><th>판</th><th>저장</th><th>이름(기록용)</th><th>상태</th><th>사유</th></tr>{hist}</table>
</body></html>"""

    # ------------------------------------------------------------ 가져오기(미리보기 → 모두 또는 아무것도)
    def _stage_dir(self):
        return self.root / f".stage-{uuid.uuid4().hex[:10]}"

    def _recover_stages(self):
        """시작할 때 반쯤 저장된 가져오기를 정리: 이동 기록(commit.json)이 있으면 끝까지 옮기고, 없으면 모두 버린다."""
        for d in self.root.glob(".stage-*"):
            j = d / "commit.json"
            if j.exists():
                try:
                    moves = _read(j)["moves"]
                    for src, dst in moves:
                        sp = d / src
                        if sp.exists():
                            (self.root / dst).parent.mkdir(parents=True, exist_ok=True)
                            sp.replace(self.root / dst)
                except (ValueError, KeyError, OSError):
                    pass
            shutil.rmtree(d, ignore_errors=True)

    def _commit_stage(self, stage, moves):
        _write(stage / "commit.json", {"moves": moves})
        for src, dst in moves:
            (self.root / dst).parent.mkdir(parents=True, exist_ok=True)
            (stage / src).replace(self.root / dst)
        shutil.rmtree(stage, ignore_errors=True)

    def import_doc(self, b):
        """다른 환경에서 내보낸 정책·묶음 JSON을 검사한다. confirm이 아니면 아무것도 쓰지 않고 오류·충돌만 먼저 보여 준다.
        confirm이면 새 ID(정책·계획·묶음)로, 참조를 새 ID로 바꿔, 모두 함께 저장한다(중간 실패·재시작이면 아무것도 남지 않음).
        승인 이력·예외 이력은 그대로 두되 새 상태는 초안이다. 가져온 실행은 출처를 밝힌 읽기 전용 요약이다."""
        sid = b.get("study")
        base = self.base_pack(sid)
        blob = b.get("data")
        if isinstance(blob, str):
            try:
                blob = json.loads(blob)
            except ValueError:
                raise ReviewError(400, "JSON을 읽을 수 없습니다") from None
        if not isinstance(blob, dict):
            raise ReviewError(400, "정책 JSON이 필요합니다")
        errs = []
        if blob.get("content_sha") and _sha(_hash_body({k: v for k, v in blob.items() if k not in ("content_sha", "exported")})) != blob["content_sha"]:
            errs.append({"path": "content_sha", "message": "내용 해시가 맞지 않습니다(내보낸 뒤 고쳐졌거나 손상됨)"})
        doc = blob.get("doc") if blob.get("format") == cp.FORMAT and "doc" in blob else blob
        if isinstance(doc, dict) and doc.get("format") == cp.SEED_FORMAT:
            try:
                doc = cp.strip(cp.from_seed(doc, base))
            except (cp.PolicyError, KeyError) as e:
                raise ReviewError(400, f"시드를 읽을 수 없습니다: {e}") from None
        pk = base
        if isinstance(blob.get("source_patch"), dict):
            try:
                pk = merge_patch(base, blob["source_patch"])
            except Exception:
                errs.append({"path": "source_patch", "message": "출처 데이터를 다시 만들 수 없습니다"})
        v = None
        try:
            v = cp.validate({**(doc or {}), "id": (doc or {}).get("id") or "imported"}, pk)
        except cp.PolicyError as e:
            errs += e.errors
        q = blob.get("quantities") or {}
        if q:
            cq, qe = self._clean_quantities(q)
            errs += qe
            errs += cp.apply_quantities(pk, cq)[2]
            q = cq
        if errs:
            return {"ok": False, "errors": errs, "warnings": [], "conflicts": [], "saved": None, "writes": 0}
        warns = list(v["_warnings"])
        packinfo = blob.get("pack") or doc.get("pack") or {}
        conflicts = []
        if packinfo.get("id") and packinfo["id"] != base["pack"]["id"]:
            conflicts.append(f"다른 게임 데이터의 정책입니다({packinfo['id']} ≠ {base['pack']['id']})")
        if packinfo.get("version") and packinfo["version"] != base["pack"]["version"]:
            conflicts.append(f"게임 데이터 버전이 다릅니다({packinfo['version']} ≠ {base['pack']['version']})")
        if packinfo.get("sha256") and packinfo["sha256"] != cp.pack_sha(pk):
            conflicts.append("게임 데이터 해시가 다릅니다(내보낸 뒤 데이터가 바뀌었을 수 있음)")
        origin = {"bundle": blob.get("bundle"), "policy": blob.get("policy") or doc.get("id"), "content_sha": blob.get("content_sha")
                  or _sha(_hash_body(blob))}
        if any((x.get("imported") or {}).get("content_sha") == origin["content_sha"] for x in self._doc_recs(sid)):
            conflicts.append("이미 가져온 적이 있는 같은 내용입니다: 기존 문서를 덮어쓰지 않고 새 사본으로 가져옵니다")
        if [x for x in self.list_docs(sid) if x["id"] == doc.get("id")]:
            conflicts.append(f"같은 ID의 정책이 이미 있습니다({doc.get('id')}): 새 사본으로 가져옵니다")
        run = blob.get("run") if isinstance(blob.get("run"), dict) else None
        res = {"ok": True, "errors": [], "warnings": warns, "conflicts": conflicts, "saved": None, "writes": 0,
               "summary": {"types": len(v["types"]), "plans": len(v["plans"]), "exceptions": len(v.get("exceptions") or []),
                           "quantities": sum(len(m) for m in q.values()), "approvals": len(blob.get("approvals") or []),
                           "run": (run or {}).get("origin") or (run or {}).get("id")},
               "run_note": None if run else "실행 기록 없음"}
        if not b.get("confirm"):
            return res
        t = self.now()
        pid, qid, bid = uuid.uuid4().hex[:12], (uuid.uuid4().hex[:12] if q else None), uuid.uuid4().hex[:12]
        d2 = cp.strip(v)
        d2.update(id=pid, study=sid)
        d2["review"] = {**(d2.get("review") or {}), "state": "draft"}
        d2["title"] = (d2.get("title") or "가져온 정책")[:110] + " (가져옴)"
        d2["format"] = cp.FORMAT
        d2.setdefault("pack", {})
        d2["pack"].update({"id": base["pack"]["id"], "version": base["pack"]["version"], "sha256": cp.pack_sha(base)})
        clean = cp.strip(cp.validate(d2, pk))
        clean["review"]["state"] = "draft"
        imported = {**origin, "at": t, "from_revision": blob.get("revision")}
        drec = {"id": pid, "study": sid, "created": t, "imported": imported,
                "revisions": [{"revision": 1, "saved": t, "by": _who(b.get("by")), "reason": "JSON 가져오기", "doc": clean,
                               "state": "draft", "version": clean.get("version")}],
                "history": [{"at": t, "by": _who(b.get("by")), "action": "import", "revision": 1,
                             "note": f"가져옴: 정책 {origin['policy']} · 묶음 {origin['bundle'] or '없음'}"}]}
        files = [(f"docs/{pid}.json", drec)]
        src = {"kind": "base", "label": "원본", "sha256": cp.pack_sha(pk), "key": "base::"}
        if q:
            qrec = {"id": qid, "study": sid, "policy": pid, "name": ((blob.get("qplan") or {}).get("name") or "가져온 수량 계획")[:80],
                    "imported": imported,
                    "revisions": [{"revision": 1, "saved": t, "by": _who(b.get("by")), "reason": "JSON 가져오기", "quantities": q,
                                   "name": ((blob.get("qplan") or {}).get("name") or "가져온 수량 계획")[:80],
                                   "source": {**src, "patch": make_patch(base, pk), "base_sha": cp.pack_sha(base)}}]}
            files.append((f"plans/{qid}.json", qrec))
        rsum = None
        if run:
            rsum = {k: v2 for k, v2 in run.items() if k not in ("criteria",)}
            rsum.update(origin=run.get("origin") or run.get("id"), readonly=True, id=None)
        nb = {"id": bid, "study": sid, "policy": pid, "state": "draft", "requested_revision": 1, "approved_revision": None,
              "doc": clean, "doc_sha": _sha(_doc_content(clean)),
              "qplan": ({**(blob.get("qplan") or {}), "id": qid, "revision": 1, "quantities": q, "content_sha": _sha(q)} if q else None),
              "source": blob.get("source") or src, "source_patch": blob.get("source_patch") or {}, "pack": blob.get("pack") or {
                  "id": base["pack"]["id"], "version": base["pack"]["version"], "sha256": cp.pack_sha(pk)},
              "today": blob.get("today"), "tz": blob.get("tz"), "calc_version": blob.get("calc_version"),
              "criteria": blob.get("criteria"), "exceptions": blob.get("exceptions") or [], "run": rsum,
              "labels": list(blob.get("labels") or []), "rows": blob.get("rows") or cp.payout_rows(v, pk, q, blob.get("today")),
              "approvals": list(blob.get("approvals") or []), "revisions": list(blob.get("revisions") or []),
              "history": list(blob.get("history") or []), "imported": imported, "created": t}
        if nb["qplan"]:
            nb["qplan"].pop("source_sha", None)
        files.append((f"bundles/{bid}.json", nb))
        stage = self._stage_dir()
        try:
            for rel, obj in files:
                _write(stage / rel, obj)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        self._commit_stage(stage, [[rel, rel] for rel, _o in files])
        res.update(saved=pid, qplan=qid, bundle=bid, writes=len(files))
        return res

    def _doc_recs(self, sid):
        for p in sorted(self.docs.glob("*.json")):
            if p.stem.count(".") or not PID_RE.match(p.stem):
                continue
            r = _read(p)
            if r.get("study") == sid:
                yield r


def _hash_body(body):
    """공유 묶음의 내용 해시 대상: 내보낸 시각·해시 자신은 뺀다."""
    return {k: v for k, v in body.items() if k not in ("content_sha", "exported")}


def _csv_text(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([lab for _k, lab in cp.PAYOUT_COLUMNS])
    for r in rows:
        w.writerow([_csv_safe(r.get(k)) for k, _l in cp.PAYOUT_COLUMNS])
    return "﻿" + buf.getvalue()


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
