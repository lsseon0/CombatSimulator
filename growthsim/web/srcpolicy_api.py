"""45차 원본 보상 정책: 현재 고른 엑셀 원본의 정책 4표를 웹에서 판으로 저장하고, 엑셀로 내려받고, 고친 엑셀을 3자 비교로 반영한다.

저장 위치: webdata/srcpolicy/<원본 키>/v0001.json … (판마다 전체 정책 표 + 부모 판·작성자·사유·시각·상태·출처)와 log.jsonl.
- 판 1은 원본 엑셀 그대로(상태 「원본」). 웹 편집·엑셀 반영·웹 문서 가져오기는 모두 새 판이다(덮어쓰지 않는다).
- 저장은 기준 판이 최신일 때만(아니면 409, 아무것도 저장하지 않음). 한 판은 한 번에 통째로 쓰거나 쓰지 않는다.
- 상태: 원본 → 초안 → 검토 요청(고정) → 승인. 검토 없이 승인하지 않고, 승인 뒤 편집은 새 초안 판이다.
- 판정은 언제나 「정책을 반영한 xlsx → wbrun.compile_source → reward_policy.evaluate」(웹·엑셀 같은 함수).
- 사용자 PC에 자동으로 쓰지 않는다. 파일은 내려받기·올리기로만 주고받는다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
from pathlib import Path

from .. import reward_policy as RP
from .. import source_policy as SP
from .. import wbrun as W
from ..workbook import KINDS, TABLES, WHENS
from .review_api import ReviewError

STATES = {"source": "원본", "draft": "초안", "review": "검토 요청", "approved": "승인"}
ORIGINS = {"source": "원본 엑셀", "web": "웹 편집", "excel": "엑셀 반영", "webdoc": "웹 정책 문서 가져오기"}
MAX_XLSX = 20 * 1024 * 1024
KEY_RE = re.compile(r"^[A-Za-z0-9_\-.]{1,40}$")


class SourcePolicyAPI:
    def __init__(self, app, now):
        self.app, self.now = app, now
        self.root = Path(app.store.root) / "srcpolicy"
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.previews = {}
        self._judged = {}

    # ------------------------------------------------------------ 저장소
    def _dir(self, sid):
        self.app.roadmap._load(sid)                       # 원본 키 검사(없으면 404)
        return self.root / sid

    def _vpath(self, sid, v):
        return self._dir(sid) / f"v{int(v):04d}.json"

    def _versions(self, sid):
        d = self._dir(sid)
        return sorted(int(p.stem[1:]) for p in d.glob("v*.json") if re.fullmatch(r"v\d{4}", p.stem))

    def _read(self, sid, v):
        p = self._vpath(sid, v)
        if not p.exists():
            raise ReviewError(404, f"없는 판입니다: {v}")
        return json.loads(p.read_text(encoding="utf-8"))

    def _write(self, sid, rec):
        p = self._vpath(sid, rec["version"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    def _log(self, sid, ev):
        with open(self._dir(sid) / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(ev, at=self.now()), ensure_ascii=False) + "\n")

    def _source_bytes(self, sid):
        data, meta = self.app.roadmap._load(sid)
        return data, meta

    def _ensure(self, sid):
        with self.lock:
            vs = self._versions(sid)
            if vs:
                return vs
            data, meta = self._source_bytes(sid)
            P = SP.read_policy(data)
            rec = {"project": sid, "version": 1, "parent": None, "state": "source", "origin": "source",
                   "source_sha": hashlib.sha256(data).hexdigest(), "source_name": meta.get("name") or meta.get("label"),
                   "author": "", "reason": "원본 엑셀의 정책 표", "created": self.now(), "tables": P["tables"],
                   "file_meta": P["meta"], "history": []}
            self._write(sid, rec)
            self._log(sid, {"event": "create", "version": 1, "origin": "source"})
            return [1]

    def latest(self, sid):
        return self._ensure(sid)[-1]

    # ------------------------------------------------------------ 판정(웹·엑셀 공통)
    def build(self, sid, tables, props=None, delete=()):
        data, _meta = self._source_bytes(sid)
        out, changed, problems = SP.write_policy(data, tables, props, delete=delete)
        return out, changed, problems

    def judge(self, sid, tables, today=None):
        """정책 표 → (컴파일 결과, 판정). 정책을 반영한 xlsx를 원본과 같은 컴파일·판정 함수로 본다."""
        out, _ch, problems = self.build(sid, tables)
        sha = hashlib.sha256(out).hexdigest()
        today = today or self.now()[:10]
        hit = self._judged.get((sha, today))
        if hit is None:
            res = W.compile_source(out)
            ev = RP.evaluate(res.get("policy_check"), today)
            hit = (res, ev, sha)
            self._judged[(sha, today)] = hit
            while len(self._judged) > 6:
                self._judged.pop(next(iter(self._judged)))
        return hit[0], hit[1], problems, hit[2]

    def policy_errors(self, res, problems):
        errs = [e for e in res.get("errors") or [] if e.get("table_id") in SP.POLICY_TABLES
                or (e.get("sheet") in {TABLES[t]["sheet"] for t in SP.POLICY_TABLES})]
        return errs + [p for p in problems if p.get("reason") in ("formula", "missing_column", "missing_sheet",
                                                                   "duplicate_key")]

    # ------------------------------------------------------------ 보기
    def _summary(self, rec):
        return {k: rec.get(k) for k in ("version", "parent", "state", "origin", "author", "reason", "created",
                                        "approved_by", "approved_at", "review_at", "labels")} | {
            "state_name": STATES.get(rec.get("state")), "origin_name": ORIGINS.get(rec.get("origin")),
            "changes": len(rec.get("changes") or [])}

    def history(self, sid):
        vs = self._ensure(sid)
        out = [self._summary(self._read(sid, v)) for v in vs]
        log = []
        lp = self._dir(sid) / "log.jsonl"
        if lp.exists():
            for line in lp.read_text(encoding="utf-8").splitlines():
                try:
                    log.append(json.loads(line))
                except ValueError:
                    continue
        approved = [v["version"] for v in out if v["state"] == "approved"]
        return {"source": sid, "versions": out[::-1], "latest": vs[-1], "approved": approved[-1] if approved else None,
                "log": log[-200:]}

    def view(self, sid, version=None):
        vs = self._ensure(sid)
        v = int(version) if version not in (None, "") else vs[-1]
        rec = self._read(sid, v)
        res, ev, problems, sha = self.judge(sid, rec["tables"])
        pack = res.get("pack") or {}
        names = {k: (c.get("name") or k) for k, c in (pack.get("contents") or {}).items()}
        items = {k: (c.get("name") or k) for k, c in (pack.get("currencies") or {}).items()}
        pc = res.get("policy_check") or {}
        rows = []
        for k in rec["tables"].get("pol_plans", {}):
            p = rec["tables"]["pol_plans"][k]
            linked = []
            for r in pc.get("rows") or []:
                ks = ([r["policy"]] if r.get("policy") else []) + (pc.get("bound") or {}).get(f"{r['rule']}|{r['item']}", [])
                if k in ks:
                    fs = RP.row_findings(ev, r["rule"], r["item"])
                    linked.append({"rule": r["rule"], "content": r.get("content"),
                                   "content_name": names.get(r.get("content"), r.get("content")),
                                   "item": r["item"], "item_name": items.get(r["item"], r["item"]), "qty": r.get("qty"),
                                   "when": WHENS.get(r.get("when"), r.get("when")), "cells": r.get("cells"),
                                   "verdict": [{"code": f["code"], "level": f["level"], "message": f["message"]}
                                               for f in fs if f.get("plan") in (None, k)]})
            rows.append({"key": k, **p, "kind_name": KINDS.get(p.get("kind"), p.get("kind")),
                         "when_name": WHENS.get(p.get("when"), p.get("when")),
                         "focus_name": items.get(p.get("focus"), p.get("focus")),
                         "content_names": [names.get(c, c) for c in p.get("ids") or []],
                         "cells": (pc.get("plan_cells") or {}).get(k, {}), "linked": linked})
        return {"source": sid, "version": v, "latest": vs[-1], "record": self._summary(rec),
                "tables": rec["tables"], "plans": rows, "judge": {k: ev.get(k) for k in ("run_block", "confirm_block",
                                                                                           "approved", "by_code", "today")},
                "findings": ev.get("findings", [])[:500], "file_sha": sha,
                "errors": self.policy_errors(res, problems),
                "columns": {t: [{"key": c.key, "label": c.label, "type": c.typ,
                                 "enum": [{"key": a, "label": b} for a, b in (c.enum or {}).items()] or None}
                                for c in TABLES[t]["cols"] if c.kind != "calc"] for t in SP.POLICY_TABLES},
                "table_names": {t: TABLES[t]["sheet"] for t in SP.POLICY_TABLES},
                "readonly": v != vs[-1] or rec.get("state") == "review", "export_name": self.export_name(sid, rec)}

    # ------------------------------------------------------------ 웹 편집 → 새 판
    def _clean_value(self, tid, field, value):
        col = next((c for c in TABLES[tid]["cols"] if c.key == field and c.kind != "calc"), None)
        if col is None:
            raise ReviewError(400, f"고칠 수 없는 칸입니다: {field}")
        from ..workbook import _conv
        if isinstance(value, list) and col.typ == "list":
            value = ", ".join(str(x) for x in value)
        if isinstance(value, (dict, list)) and col.typ == "json":
            value = json.dumps(value, ensure_ascii=False)
        v, e = _conv(col, value)
        if e:
            raise ReviewError(400, f"{col.label}: {e}", field=field)
        return SP.norm(v)

    def save(self, sid, b, user=""):
        """b = {base_version, edits:[{table,key,field,value}], add:[{table,row}], delete:[{table,key}], reason, author}."""
        if not isinstance(b, dict):
            raise ReviewError(400, "형식 오류")
        edits, adds, dels = b.get("edits") or [], b.get("add") or [], b.get("delete") or []
        if not (edits or adds or dels):
            raise ReviewError(400, "바뀐 칸이 없습니다")
        with self.lock:
            vs = self._versions(sid) or None
        if vs is None:
            vs = self._ensure(sid)
        latest = vs[-1]
        try:
            base_v = int(b.get("base_version"))
        except (TypeError, ValueError):
            raise ReviewError(400, "기준 판이 없습니다(화면을 새로 여세요)") from None
        cur = self._read(sid, latest)
        if base_v != latest:
            theirs = self._read(sid, base_v) if base_v in vs else None
            raise ReviewError(409, f"다른 곳에서 먼저 저장했습니다(내 기준 판 {base_v} · 최신 판 {latest}). 입력은 그대로 두었습니다",
                              conflict="stale", latest=latest, base_version=base_v,
                              latest_record=self._summary(cur),
                              changed_since=[{"table": i["table"], "key": i["key"], "field": i["field"], "web": i["web"]}
                                             for i in (SP.diff3(theirs["tables"], cur["tables"], theirs["tables"])
                                                       if theirs else [])][:50])
        if cur.get("state") == "review":
            raise ReviewError(409, "검토 요청 중인 판은 고칠 수 없습니다. 검토를 마치거나 요청을 거두세요", conflict="review")
        T = json.loads(json.dumps(cur["tables"]))
        changes = []
        for e in edits:
            tid, k, f = e.get("table"), str(e.get("key") or ""), e.get("field")
            if tid not in SP.POLICY_TABLES or k not in T.get(tid, {}):
                raise ReviewError(400, f"없는 정책 행입니다: {tid} {k}")
            if f == "key":
                raise ReviewError(400, "키는 고칠 수 없습니다(새 행으로 추가하세요)")
            nv = self._clean_value(tid, f, e.get("value"))
            if SP.norm(T[tid][k].get(f)) != nv:
                changes.append({"table": tid, "key": k, "field": f, "before": T[tid][k].get(f), "after": nv})
                T[tid][k][f] = nv
        for a in adds:
            tid, row = a.get("table"), a.get("row") or {}
            k = str(row.get("key") or "")
            if tid not in SP.POLICY_TABLES or not KEY_RE.match(k):
                raise ReviewError(400, "새 행의 키: 영문·숫자·_-. 1~40자")
            if k in T.get(tid, {}):
                raise ReviewError(409, f"이미 있는 키입니다: {k}", conflict="key")
            T.setdefault(tid, {})[k] = {f: (k if f == "key" else self._clean_value(tid, f, row.get(f))
                                            if row.get(f) not in (None, "") else None) for f in SP.fields(tid)}
            changes.append({"table": tid, "key": k, "field": None, "before": None, "after": "새 행"})
        delete = []
        if dels:
            data, _ = self._source_bytes(sid)
            from ..workbook import source_tables
            all_t = source_tables(data, W.combat_for(W.read_info(data)))
            for d in dels:
                tid, k = d.get("table"), str(d.get("key") or "")
                if tid not in SP.POLICY_TABLES or k not in T.get(tid, {}):
                    raise ReviewError(400, f"없는 정책 행입니다: {tid} {k}")
                refs = SP.references(all_t, tid, k)
                if refs:
                    raise ReviewError(409, f"{k}을(를) 쓰는 지급 행이 {len(refs)}개 있어 지울 수 없습니다", conflict="referenced",
                                      references=refs[:30])
                T[tid].pop(k)
                delete.append((tid, k))
                changes.append({"table": tid, "key": k, "field": None, "before": "행", "after": "삭제"})
        if not changes:
            raise ReviewError(400, "현재 값과 같아 바뀐 칸이 없습니다")
        return self._commit(sid, latest, T, "web", changes, b, user, delete=delete)

    def _deleted(self, sid, version):
        """원본 판 이후 지운 행(엑셀로 내보낼 때 그 행 칸을 비운다)."""
        rec = self._read(sid, version)
        first = self._read(sid, 1)
        return [(t, k) for t in SP.POLICY_TABLES for k in first["tables"].get(t, {}) if k not in rec["tables"].get(t, {})]

    def _commit(self, sid, parent, tables, origin, changes, b, user, extra=None, delete=()):
        res, ev, problems, _sha = self.judge(sid, tables)
        errs = self.policy_errors(res, problems)
        if errs:
            raise ReviewError(400, f"정책 표에 오류가 {len(errs)}건 있어 저장하지 않았습니다", errors=errs[:30])
        with self.lock:
            vs = self._versions(sid)
            if vs[-1] != parent:                           # 검사와 저장 사이에 다른 저장
                raise ReviewError(409, "다른 곳에서 먼저 저장했습니다. 입력은 그대로 두었습니다", conflict="stale",
                                  latest=vs[-1])
            par = self._read(sid, parent)
            rec = {"project": sid, "version": parent + 1, "parent": parent, "state": "draft", "origin": origin,
                   "source_sha": par["source_sha"], "source_name": par.get("source_name"),
                   "author": str(b.get("author") or user or "")[:40], "reason": str(b.get("reason") or "")[:200],
                   "created": self.now(), "tables": tables, "changes": changes, **(extra or {})}
            self._write(sid, rec)
            self._log(sid, {"event": "save", "version": rec["version"], "origin": origin, "changes": len(changes),
                            "author": rec["author"]})
        return {"version": rec["version"], "record": self._summary(rec), "changes": changes,
                "judge": {k: ev.get(k) for k in ("run_block", "confirm_block", "approved")}}

    # ------------------------------------------------------------ 상태
    def set_state(self, sid, b):
        act = b.get("action")
        v = int(b.get("version") or 0)
        with self.lock:
            vs = self._versions(sid)
            if v not in vs:
                raise ReviewError(404, "없는 판입니다")
            rec = self._read(sid, v)
            if act == "request_review":
                if v != vs[-1]:
                    raise ReviewError(409, "최신 판만 검토를 요청할 수 있습니다", conflict="stale", latest=vs[-1])
                if rec["state"] not in ("draft", "source"):
                    raise ReviewError(409, f"이미 {STATES[rec['state']]} 상태입니다")
                rec["state"], rec["review_at"] = "review", self.now()
            elif act == "withdraw":
                if rec["state"] != "review":
                    raise ReviewError(409, "검토 요청 중이 아닙니다")
                rec["state"] = "draft"
            elif act == "approve":
                if rec["state"] != "review":
                    raise ReviewError(409, "검토 요청한 판만 승인할 수 있습니다(재검토 없이 승인하지 않음)")
                if v != vs[-1]:
                    raise ReviewError(409, "검토 뒤 새 판이 저장돼 다시 검토해야 합니다", conflict="stale", latest=vs[-1])
                reviewer = str(b.get("reviewer") or "").strip()[:40]
                if not reviewer:
                    raise ReviewError(400, "승인자를 적으세요")
                res, ev, problems, _sha = self.judge(sid, rec["tables"])
                errs = self.policy_errors(res, problems)
                if errs:
                    raise ReviewError(409, "정책 표 오류가 있어 승인하지 않았습니다", errors=errs[:30])
                rec.update(state="approved", approved_by=reviewer, approved_at=self.now(),
                           labels=["수량 미포함", "실행 미검증"],
                           approve_judge={k: ev.get(k) for k in ("run_block", "confirm_block", "approved")})
            else:
                raise ReviewError(400, "action: request_review / withdraw / approve")
            self._write(sid, rec)
            self._log(sid, {"event": act, "version": v, "by": b.get("reviewer") or b.get("author") or ""})
        return {"version": v, "record": self._summary(rec)}

    # ------------------------------------------------------------ 엑셀 받기
    def export(self, sid, version=None):
        vs = self._ensure(sid)
        v = int(version) if version not in (None, "") else vs[-1]
        rec = self._read(sid, v)
        props = {"project": sid, "version": v, "state": rec["state"], "source_sha": rec["source_sha"],
                 "game": "", "exported": self.now()}
        out, _ch, problems = self.build(sid, rec["tables"], props, delete=self._deleted(sid, v))
        bad = [p for p in problems if p.get("reason") in ("formula", "missing_column", "missing_sheet")]
        if bad:
            raise ReviewError(409, "원본 구조 때문에 일부 칸을 쓸 수 없어 내보내지 않았습니다", problems=bad[:30])
        return out, self.export_name(sid, rec)

    @staticmethod
    def export_name(sid, rec):
        """정책 엑셀 이름: 원본 이름 · 판 · 상태(승인본/검토용/초안/원본). 실험 결과 엑셀과 구분된다."""
        tag = {"approved": "승인본", "review": "검토용", "draft": "초안", "source": "원본"}[rec["state"]]
        base = re.sub(r"[^\w\-]+", "_", re.sub(r"\.xlsx$", "", str(rec.get("source_name") or sid))).strip("_")[:40] or sid
        return f"{base}_정책_판{rec['version']}_{tag}.xlsx"

    # ------------------------------------------------------------ 엑셀 반영(3자 비교)
    def _incoming(self, sid, data, name, kind="excel", doc=None):
        if kind == "excel":
            if len(data) > MAX_XLSX or not data.startswith(b"PK"):
                raise ReviewError(400, "엑셀 통합 문서(.xlsx)가 아닙니다")
            try:
                P = SP.read_policy(data)
            except SP.PolicyFileError as e:
                raise ReviewError(400, str(e)) from None
            meta = P["meta"]
            tables = P["tables"]
            probs = P["problems"]
        else:
            tables, meta, probs = doc["tables"], doc["meta"], []
        vs = self._ensure(sid)
        reasons = []
        base_v = None
        if meta.get("project") != sid:
            reasons.append("다른 프로젝트의 파일입니다" if meta.get("project") else "판 정보가 없는 파일입니다(기준판 불명)")
        else:
            try:
                base_v = int(meta.get("version"))
            except (TypeError, ValueError):
                base_v = None
            if base_v not in vs:
                reasons.append("파일의 기준 판을 이 프로젝트에서 찾지 못했습니다")
                base_v = None
        if kind == "webdoc" and doc.get("other_game"):
            reasons.append(f"다른 게임의 정책 문서입니다({doc['other_game']})")
        base_known = base_v is not None and not reasons
        return {"tables": tables, "meta": meta, "problems": probs, "base_version": base_v, "base_known": base_known,
                "reasons": reasons, "name": name, "kind": kind,
                "sha": hashlib.sha256(data if kind == "excel" else json.dumps(tables, sort_keys=True).encode()).hexdigest()}

    def _nonpolicy(self, sid, data):
        """정책 외 시트의 차이(지급표 수량 등). 정책 반영에는 들어가지 않는다 — 원본 파일을 새로 올려야 한다."""
        try:
            from ..workbook import source_tables
            src, _ = self._source_bytes(sid)
            info = W.read_info(src)
            a = source_tables(src, W.combat_for(info))
            b = source_tables(data, W.combat_for(W.read_info(data)))
        except Exception as e:  # 비교 실패는 알리기만 한다
            return [{"table": None, "message": f"정책 외 시트를 비교하지 못했습니다: {type(e).__name__}"}]
        out = []
        for tid in a:
            if tid in SP.POLICY_TABLES or tid not in b or tid == "info":
                continue
            if a[tid] != b[tid]:
                n = sum(1 for x, y in zip(a[tid], b[tid]) if x != y) + abs(len(a[tid]) - len(b[tid]))
                out.append({"table": tid, "sheet": TABLES[tid]["sheet"] if tid in TABLES else tid, "rows": n,
                            "message": f"{TABLES[tid]['sheet'] if tid in TABLES else tid}: {n}행 다름 — 정책 반영에 포함하지 않음"})
        return out

    def import_preview(self, sid, b):
        kind = b.get("kind") or "excel"
        if kind == "excel":
            try:
                data = base64.b64decode(b.get("data") or "", validate=True)
            except (ValueError, TypeError):
                raise ReviewError(400, "파일 내용을 읽을 수 없습니다(base64)") from None
            inc = self._incoming(sid, data, str(b.get("name") or "")[:120])
            nonpol = self._nonpolicy(sid, data)
        elif kind == "webdoc":
            doc = self._webdoc(sid, b)
            inc = self._incoming(sid, b"", doc["name"], kind="webdoc", doc=doc)
            nonpol = []
        else:
            raise ReviewError(400, "kind: excel / webdoc")
        vs = self._ensure(sid)
        cur = self._read(sid, vs[-1])
        base = self._read(sid, inc["base_version"])["tables"] if inc["base_known"] else None
        items = SP.diff3(base, cur["tables"], inc["tables"], base_known=inc["base_known"])
        pid = inc["sha"][:16]
        with self.lock:
            self.previews[pid] = dict(inc, items=items)
            while len(self.previews) > 20:
                self.previews.pop(next(iter(self.previews)))
        counts = {}
        for it in items:
            counts[it["kind"]] = counts.get(it["kind"], 0) + 1
        return {"preview": pid, "current_version": vs[-1], "base_version": inc["base_version"],
                "base_known": inc["base_known"], "reasons": inc["reasons"], "file_meta": inc["meta"],
                "file_state": STATES.get(inc["meta"].get("state")), "name": inc["name"], "kind": kind,
                "items": items, "counts": counts, "nonpolicy": nonpol,
                "problems": [p for p in inc["problems"] if p.get("reason") != "formula"],
                "formula_cells": [p for p in inc["problems"] if p.get("reason") == "formula"],
                "unchanged_keys": {t: len([k for k in cur["tables"].get(t, {}) if k not in inc["tables"].get(t, {})])
                                   for t in SP.POLICY_TABLES}}

    def import_apply(self, sid, b, user=""):
        pid = str(b.get("preview") or "")
        with self.lock:
            inc = self.previews.get(pid)
        if inc is None:
            raise ReviewError(404, "비교 결과가 만료됐습니다. 파일을 다시 올리세요")
        vs = self._ensure(sid)
        try:
            cv = int(b.get("current_version"))
        except (TypeError, ValueError):
            raise ReviewError(400, "비교할 때의 판이 없습니다") from None
        if cv != vs[-1]:
            raise ReviewError(409, f"비교한 뒤 다른 곳에서 저장했습니다(비교 판 {cv} · 최신 판 {vs[-1]}). "
                              "선택은 그대로 두었으니 다시 비교하세요", conflict="stale", latest=vs[-1])
        choices = b.get("choices") or {}
        if not isinstance(choices, dict):
            raise ReviewError(400, "choices 형식 오류")
        cur = self._read(sid, cv)
        base = self._read(sid, inc["base_version"])["tables"] if inc["base_known"] else None
        items = inc["items"]
        try:
            T = SP.apply_choices(cur["tables"], items, {k: v for k, v in choices.items() if v}, base)
        except SP.PolicyFileError as e:
            raise ReviewError(400, str(e), unresolved=e.problems[:50]) from None
        applied = [it for it in items if choices.get(it["id"]) in ("excel", "base")]
        if not applied:
            raise ReviewError(400, "반영할 변경을 고르지 않았습니다(아무것도 저장하지 않음)")
        delete = [(it["table"], it["key"]) for it in applied if it["field"] is None
                  and (it["excel"] if choices[it["id"]] == "excel" else it["base"]) is None]
        refs = []
        if delete:
            data, _ = self._source_bytes(sid)
            from ..workbook import source_tables
            all_t = source_tables(data, W.combat_for(W.read_info(data)))
            refs = [r for t, k in delete for r in SP.references(all_t, t, k)]
        if refs:
            raise ReviewError(409, "지우려는 정책 행을 쓰는 지급 행이 있습니다", conflict="referenced", references=refs[:30])
        changes = [{"table": it["table"], "key": it["key"], "field": it["field"], "before": it["web"],
                    "after": it["excel"] if choices[it["id"]] == "excel" else it["base"], "choice": choices[it["id"]],
                    "kind": it["kind"]} for it in applied]
        extra = {"import": {"name": inc["name"], "sha": inc["sha"], "kind": inc["kind"], "base_version": inc["base_version"],
                            "base_known": inc["base_known"], "reasons": inc["reasons"],
                            "conflicts": [{"id": it["id"], "base": it["base"], "web": it["web"], "excel": it["excel"],
                                           "choice": choices.get(it["id"])} for it in items
                                          if it["kind"] in SP.NEEDS_CHOICE]}}
        return self._commit(sid, cv, T, "excel" if inc["kind"] == "excel" else "webdoc", changes, b, user, extra,
                            delete=delete)

    # ------------------------------------------------------------ 웹 정책 문서(예전 보상 정책 화면) → 같은 비교
    def _webdoc(self, sid, b):
        study = str(b.get("study") or "")
        pid = str(b.get("doc") or "")
        try:
            d, _m = self.app.cpolicy.get_doc(pid, study or None)
        except ReviewError:
            raise
        res, _meta = self.app.roadmap.compiled(sid)
        game = (res.get("info") or {}).get("game")
        doc_game = ((d.get("pack") or {}).get("id")) or d.get("study")
        plans = {}
        for p in d.get("plans") or []:
            ln = (p.get("lines") or [{}])[0]
            bind = ln.get("bind") or {}
            plans[str(p["id"])] = {"key": str(p["id"]), "kind": p.get("type"), "region": p.get("stage"),
                                   "goal": SP.norm(p.get("goal")), "focus": ln.get("item"), "when": ln.get("when"),
                                   "min": SP.norm(ln.get("min")), "max": SP.norm(ln.get("max")), "forbid": None,
                                   "note": SP.norm(p.get("note")), "ids": SP.norm(list(p.get("contents") or [])),
                                   "bindings": SP.norm("; ".join(f"{a}={c}" for a, c in bind.items())) if bind else None}
        cur = self._read(sid, self.latest(sid))
        for k, row in plans.items():                 # 웹 문서에 없는 칸(순서·추가 설정)은 현재 값 유지
            have = cur["tables"]["pol_plans"].get(k) or {}
            for f in SP.fields("pol_plans"):
                if f not in row:
                    row[f] = have.get(f)
        return {"tables": {"pol_plans": plans}, "meta": {"project": None},
                "name": f"웹 정책 문서 {d.get('title') or pid}", "other_game": doc_game if doc_game != game else None}


__all__ = ["SourcePolicyAPI", "STATES"]
