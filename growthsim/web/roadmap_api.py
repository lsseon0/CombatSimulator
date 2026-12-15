"""39차 엑셀 원본 · 성장 로드맵 웹 API.

웹은 엑셀을 고치지 않는다. 엑셀 파일을 받아(또는 앱에 든 예시를 골라) 검증하고, 같은 파일로 시뮬레이션하고,
목표 대비 결과·지급·소비를 보이고, 두 원본을 비교하고, 검토 묶음으로 고정해 공유한다.

- 원본(source)은 내용 해시로 이름을 붙여 바꾸지 않는다. 같은 원본·같은 실행 범위면 언제나 같은 표본 기록을 쓴다.
- 표본 기록은 원본 팩 해시별 캐시에 쌓인다. 서버를 다시 켜도 남고, 같은 실행을 다시 요청하면 없는 표본만 계산한다.
- 집계는 표본 기록만으로 한다(wbrun.aggregate). 화면은 따로 계산하지 않는다.
- 사용자 입력은 파일 내용(바이트)과 키뿐이다. 경로·명령으로 쓰지 않는다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path

from .. import roadmap as RM
from .. import wbrun as W
from ..workbook import CLASSIFY, COND_LABELS, KINDS, WHENS
from .review_api import ReviewError

ID_RE = re.compile(r"^(ex|u)-[A-Za-z0-9_\-]{1,40}$")
MAX_XLSX = 2_500_000      # base64로 보내도 요청 한도(4 MB) 안
PRESETS = OrderedDict([
    ("quick", {"label": "빠른 확인(40명)", "cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101], "n": 5}),
    ("standard", {"label": "표준(400명)", "cohorts": list(W.COHORTS), "orders": list(W.ORDERS), "seeds": [4101], "n": 50}),
    ("full", {"label": "검토용 전체(2,400명)", "cohorts": list(W.COHORTS), "orders": list(W.ORDERS),
              "seeds": [4101, 4102, 4103], "n": 100}),
])
CAUSE_NAMES = {"prereq_locked": "선행 미해금", "material_only": "재료만 부족", "wallet_only": "공용 재화만 부족",
               "both_short": "재료·재화 부족", "alt_short": "대체 선택 부족", "bought_not_equipped": "구매 후 미장착",
               "withheld": "투자 보류", "target_unmet": "목표 조건 미충족", "stat_short": "목표 수치 부족"}
COHORT_NAMES = {"novice_25": "초보 · 25분 접속", "expert_25": "숙련 · 25분 접속",
                "novice_50": "초보 · 50분 접속", "expert_50": "숙련 · 50분 접속"}


def _sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def _clean_name(s):
    s = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", str(s or "엑셀 원본"))[:80].strip()
    return s or "엑셀 원본"


def cond_text(c, names):
    t = c.get("type")
    lab = COND_LABELS.get(t, t)
    if t == "any":
        return "다음 중 하나: " + " / ".join(cond_text(x, names) for x in c.get("of", []))
    bits = []
    for k, v in c.items():
        if k == "type":
            continue
        bits.append(f"{names.get(v, v)}" if isinstance(v, str) else str(v))
    return lab + (" " + " ".join(bits) if bits else "")


class RoadmapAPI:
    def __init__(self, app, now, workers=None):
        self.app, self.now = app, now
        self.root = Path(app.store.root) / "roadmap"
        self.src_dir = self.root / "sources"
        self.bundle_dir = self.root / "bundles"
        for d in (self.src_dir, self.bundle_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.cache = W.Cache(self.root / "cache")
        self.workers = workers or W.default_workers()
        self.jobs = {}
        self.lock = threading.Lock()
        self._compiled = OrderedDict()
        self._reqs = {}

    # ------------------------------------------------------------ 원본
    def _example(self, sid):
        key = sid[3:]
        for k, fn, label in W.EXAMPLES:
            if k == key and (W.WB_DIR / fn).exists():
                return fn, label
        return None

    def _load(self, sid):
        if not sid or not ID_RE.match(str(sid)):
            raise ReviewError(400, "원본 키 형식이 아닙니다")
        if sid.startswith("ex-"):
            ex = self._example(sid)
            if not ex:
                raise ReviewError(404, "없는 예시 원본입니다")
            data = (W.WB_DIR / ex[0]).read_bytes()
            return data, {"id": sid, "kind": "example", "name": ex[0], "label": ex[1]}
        p = self.src_dir / f"{sid}.xlsx"
        m = self.src_dir / f"{sid}.json"
        if not p.exists() or not m.exists():
            raise ReviewError(404, "없는 원본입니다(올린 파일 목록을 확인하세요)")
        return p.read_bytes(), {**json.loads(m.read_text(encoding="utf-8")), "id": sid, "kind": "upload"}

    def compiled(self, sid):
        data, meta = self._load(sid)
        sha = hashlib.sha256(data).hexdigest()
        with self.lock:
            hit = self._compiled.get(sha)
            if hit:
                self._compiled.move_to_end(sha)
        if not hit:
            hit = W.compile_source(data)
            with self.lock:
                self._compiled[sha] = hit
                while len(self._compiled) > 8:
                    self._compiled.popitem(last=False)
        return hit, {**meta, "sha": sha, "size": len(data)}

    def list_sources(self):
        out = []
        for k, fn, label in W.EXAMPLES:
            if (W.WB_DIR / fn).exists():
                out.append({"id": f"ex-{k}", "kind": "example", "name": fn, "label": label})
        ups = []
        for m in self.src_dir.glob("u-*.json"):
            try:
                d = json.loads(m.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            ups.append({"id": m.stem, "kind": "upload", "name": d.get("name"), "label": d.get("name"),
                        "uploaded_at": d.get("uploaded_at"), "size": d.get("size"), "errors": d.get("errors"),
                        "parent": d.get("parent")})
        ups.sort(key=lambda d: d.get("uploaded_at") or "", reverse=True)
        return {"sources": out + ups, "presets": [{"id": k, "label": v["label"], "samples": len(W.expand_spec(v))}
                                                 for k, v in PRESETS.items()]}

    def upload(self, b):
        raw = b.get("data")
        if not isinstance(raw, str) or not raw:
            raise ReviewError(400, "파일 내용(data, base64)이 없습니다")
        try:
            data = base64.b64decode(raw, validate=True)
        except (ValueError, TypeError):
            raise ReviewError(400, "파일 내용을 읽을 수 없습니다(base64)") from None
        if len(data) > MAX_XLSX:
            raise ReviewError(400, f"파일이 너무 큽니다({len(data):,} B · 최대 {MAX_XLSX:,} B)")
        if not data.startswith(b"PK"):
            raise ReviewError(400, "엑셀 통합 문서(.xlsx)가 아닙니다. 「다른 이름으로 저장 → Excel 통합 문서」로 저장하세요")
        sha = hashlib.sha256(data).hexdigest()
        sid = "u-" + sha[:16]
        p = self.src_dir / f"{sid}.xlsx"
        if not p.exists():
            tmp = p.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(p)
        res = W.compile_source(data)
        meta = {"name": _clean_name(b.get("name")), "uploaded_at": self.now(), "sha": sha, "size": len(data),
                "errors": len(res.get("errors") or []), "parent": b.get("parent") if isinstance(b.get("parent"), str)
                and ID_RE.match(b["parent"]) else None}
        mp = self.src_dir / f"{sid}.json"
        if mp.exists():                                    # 같은 내용을 다시 올림: 첫 기록(이름·시각) 유지
            meta = {**meta, **json.loads(mp.read_text(encoding="utf-8"))}
        else:
            mp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        with self.lock:
            self._compiled[sha] = res
        return self.source(sid)

    def source(self, sid):
        res, meta = self.compiled(sid)
        pack = res.get("pack")
        road = res.get("roadmap") or {}
        names = self._names(pack) if pack else {}
        cls_count = {}
        for rid, d in (road.get("reward_meta") or {}).items():
            for it, m in d.items():
                c = CLASSIFY.get(m.get("classify"), m.get("classify") or "미지정")
                cls_count[c] = cls_count.get(c, 0) + 1
        goals = []
        if pack:
            for gid, g in pack.get("goals", {}).items():
                goals.append({"id": gid, "name": g["name"], "stage": g.get("roadmap_stage"), "need": g.get("need") or "required",
                              "axis": g.get("axis"), "cycle": g.get("cycle"), "deadline": (g.get("deadline") or {}).get("value"),
                              "deadline_unit": (g.get("deadline") or {}).get("unit"),
                              "target_rate": (g.get("design_target") or {}).get("min"), "groups": g.get("groups"),
                              "actor": names.get(g.get("actor"), g.get("actor"))})
        return {"source": meta, "ok": bool(pack), "errors": res.get("errors") or [], "warnings": res.get("warnings") or [],
                "summary": res.get("summary"), "info": res.get("info") or {}, "pack_sha": res.get("pack_sha"),
                "classify": cls_count, "stages": len(road.get("stages") or []), "goals": goals,
                "review_lines": ((pack or {}).get("policies") or {}).get("review_lines"),
                "kinds": dict(KINDS)}

    def file(self, sid):
        data, meta = self._load(sid)
        return data, meta.get("name") or f"{sid}.xlsx"

    # ------------------------------------------------------------ 실행
    def _spec(self, preset):
        if preset not in PRESETS:
            raise ReviewError(400, f"실행 범위는 {', '.join(PRESETS)} 중 하나입니다")
        return {k: v for k, v in PRESETS[preset].items() if k != "label"}

    def _ready(self, sid):
        res, meta = self.compiled(sid)
        if not res.get("pack"):
            raise ReviewError(400, "검증 오류가 있는 원본은 실행할 수 없습니다. 「파일 검증」에서 오류 칸을 고치세요",
                              errors=len(res.get("errors") or []))
        return res, meta

    def run(self, b):
        sid, preset = b.get("source"), b.get("preset") or "quick"
        key = b.get("request_key")
        if key is not None and not re.fullmatch(r"[\w\-]{1,64}", str(key)):
            raise ReviewError(400, "request_key: 영문·숫자·_- 1~64자")
        res, meta = self._ready(sid)
        spec = self._spec(preset)
        jkey = f"{res['pack_sha']}|{preset}"
        with self.lock:
            if key and key in self._reqs:
                prev = self._reqs[key]
                if prev["jkey"] != jkey:
                    raise ReviewError(409, "같은 요청 키로 다른 실행을 보냈습니다", conflict="request_key")
                return self.jobs[prev["job"]].status() | {"source_id": sid, "preset": preset, "reused": True}
            for j in self.jobs.values():
                if j.key == jkey and j.state == "running":
                    if key:
                        self._reqs[key] = {"jkey": jkey, "job": j.id}
                    return j.status() | {"source_id": sid, "preset": preset, "reused": True}
            total = len(W.expand_spec(spec))
            job = W.Job("j-" + uuid.uuid4().hex[:10], meta["name"], spec, total)
            job.key = jkey
            self.jobs[job.id] = job
            if key:
                self._reqs[key] = {"jkey": jkey, "job": job.id}
        th = threading.Thread(target=W.run_job, args=(job, res["pack"], res["pack_sha"], self.cache, self.workers),
                              daemon=True)
        th.start()
        return job.status() | {"source_id": sid, "preset": preset, "reused": False}

    def job(self, jid):
        j = self.jobs.get(str(jid or ""))
        if not j:
            raise ReviewError(404, "진행 중인 실행이 없습니다(서버를 다시 켰다면 같은 실행을 다시 요청하세요. 끝난 표본은 다시 계산하지 않습니다)")
        return j.status()

    def cancel(self, b):
        j = self.jobs.get(str(b.get("job") or ""))
        if not j:
            raise ReviewError(404, "없는 실행입니다")
        j.cancel = True
        return j.status()

    def _records(self, sid, preset):
        res, meta = self._ready(sid)
        spec = self._spec(preset)
        recs = W.records(self.cache, res["pack_sha"], spec)
        if recs is None:
            have = self.cache.load(res["pack_sha"])
            done = sum(1 for (c, o, s, i) in W.expand_spec(spec)
                       if W.plan_key(res["pack_sha"], c, o, s, i, False) in have)
            running = [j.status() for j in self.jobs.values() if getattr(j, "key", "") == f"{res['pack_sha']}|{preset}"
                       and j.state == "running"]
            raise ReviewError(409, "이 원본·실행 범위의 표본이 아직 다 계산되지 않았습니다. 「시뮬레이션 실행」을 누르세요",
                              done=done, total=len(W.expand_spec(spec)), running=running[0] if running else None)
        return res, meta, recs

    def result(self, sid, preset="quick", cohort=None, order=None, group=None):
        res, meta, recs = self._records(sid, preset)
        pack = res["pack"]
        filt = {"cohort": cohort, "order": order, "group": group}
        agg = W.aggregate(pack, res["roadmap"], recs, filt)
        names = self._names(pack)
        for c in agg["contents"]:
            c["cell"] = res["cells"].get(f"content|{c['id']}")
            c["kind_name"] = KINDS.get(c["kind"], c["kind"])
        for it in agg["items"]:
            it["cell"] = res["cells"].get(f"item|{it['id']}")
            it["holding"] = it["id"] in pack.get("items", {})
            it["sources"] = [{"id": s, "name": self._src_name(pack, s, names), "q": q} for s, q in it["sources"]]
            it["uses"] = [{"id": s, "name": names.get(s, s), "q": q} for s, q in it["uses"]]
        sel = [(k, r) for k, r in recs if (not cohort or k[0] == cohort) and (not order or k[1] == order)
               and (not group or r["group"] == group)]
        lines = W.review_lines(pack, sel if (cohort or group) else recs)
        groups = pack["policies"].get("groups") or {}
        return {"source": meta, "preset": preset, "preset_label": PRESETS[preset]["label"], "pack_sha": res["pack_sha"],
                "filter": filt, "result": agg, "review_lines": lines, "next_actions": self._next_actions(agg, lines),
                "cohorts": [{"id": c, "name": COHORT_NAMES[c]} for c in W.COHORTS],
                "orders": [{"id": o, "name": W.ORDER_NAMES[o]} for o in W.ORDERS],
                "groups": [{"id": g, "name": d.get("name")} for g, d in groups.items()],
                "result_sha": _sha(agg)}

    def _next_actions(self, agg, lines):
        """다음에 볼 곳(계산 결과에서 고른다): 미달 검토선 → 미달 필수 목표의 부족 품목 → 안 쓰인 콘텐츠."""
        out = []
        for ln in lines:
            if ln["verdict"] == "미달":
                out.append({"kind": "line", "text": f"검토선 미달: {ln['label']} = {ln['value']} (기준 {ln['op']} {ln['limit']})"})
        bad = [g for g in agg["goals"] if g["need"] == "required" and g["verdict"] == "미달"]
        bad.sort(key=lambda g: (g["rate"] if g["rate"] is not None else 1))
        for g in bad[:3]:
            short = (", ".join(f"{k} 부족" for k in g["short_items"]) or ", ".join(CAUSE_NAMES.get(c, c) for c in g["causes"])
                     or "원인 기록 없음")
            out.append({"kind": "goal", "id": g["id"],
                        "text": f"필수 목표 {g['id']} 「{g['name']}」 달성률 {round((g['rate'] or 0) * 100)}% < "
                                f"{round(g['target_rate'] * 100)}% · 주 원인 {short}"})
        zero = [c for c in agg["contents"] if c["tried"] == 0]
        if zero:
            out.append({"kind": "contents", "ids": [c["id"] for c in zero],
                        "text": f"아무 표본도 하지 않은 콘텐츠 {len(zero)}개(잠김 {sum(1 for c in zero if c['unlocked'] == 0)}개)"})
        return out

    def compare(self, a, b, preset="quick"):
        ra, ma, reca = self._records(a, preset)
        rb, mb, recb = self._records(b, preset)
        aa = W.aggregate(ra["pack"], ra["roadmap"], reca)
        ab = W.aggregate(rb["pack"], rb["roadmap"], recb)
        cmp = W.compare(ra["pack"], aa, rb["pack"], ab)
        la = {x["key"]: x for x in W.review_lines(ra["pack"], reca)}
        lines = []
        for x in W.review_lines(rb["pack"], recb):
            y = la.get(x["key"]) or {}
            lines.append({"key": x["key"], "label": x["label"], "a": y.get("value"), "b": x["value"], "limit": x["limit"],
                          "verdict_a": y.get("verdict"), "verdict_b": x["verdict"]})
        return {"a": ma, "b": mb, "preset": preset, "lines": lines, **cmp,
                "diff": self._diff(ra, rb)}

    def _diff(self, ra, rb):
        """두 원본의 계산 입력 차이(엑셀 칸 위치 포함). 표본 결과 차이와 원인 후보를 잇는다."""
        pa, pb = ra["pack"], rb["pack"]
        out = []
        for k in sorted(set(pa["contents"]) | set(pb["contents"])):
            if k not in pa["contents"]:
                out.append({"what": "콘텐츠 추가", "key": k, "cell": rb["cells"].get(f"content|{k}")})
            elif k not in pb["contents"]:
                out.append({"what": "콘텐츠 삭제", "key": k, "cell": ra["cells"].get(f"content|{k}")})
            elif pa["contents"][k] != pb["contents"][k]:
                out.append({"what": "콘텐츠 변경", "key": k, "cell": rb["cells"].get(f"content|{k}")})
        for k in sorted(set(pa["reward_rules"]) | set(pb["reward_rules"])):
            x, y = pa["reward_rules"].get(k) or {}, pb["reward_rules"].get(k) or {}
            for it in sorted(set(x.get("grant", {})) | set(y.get("grant", {})) | set(x.get("items", [])) | set(y.get("items", []))):
                qa = x.get("grant", {}).get(it, 1 if it in x.get("items", []) else None)
                qb = y.get("grant", {}).get(it, 1 if it in y.get("items", []) else None)
                if qa != qb:
                    out.append({"what": "지급량", "key": f"{k} · {it}", "a": qa, "b": qb,
                                "cell": rb["cells"].get(f"reward|{k}|{it}") or ra["cells"].get(f"reward|{k}|{it}")})
        for k in sorted(set(pa["investments"]) | set(pb["investments"])):
            ca = (pa["investments"].get(k) or {}).get("cost") or {}
            cb = (pb["investments"].get(k) or {}).get("cost") or {}
            for it in sorted(set(ca) | set(cb)):
                if ca.get(it) != cb.get(it):
                    out.append({"what": "성장 비용", "key": f"{k} · {it}", "a": ca.get(it), "b": cb.get(it),
                                "cell": rb["cells"].get(f"cost|{k}|{it}") or ra["cells"].get(f"cost|{k}|{it}")})
            if (k in pa["investments"]) != (k in pb["investments"]):
                out.append({"what": "성장 추가" if k in pb["investments"] else "성장 삭제", "key": k,
                            "cell": (rb if k in pb["investments"] else ra)["cells"].get(f"growth|{k}")})
        for k in sorted(set(pa.get("items", {})) | set(pb.get("items", {})) | set(pa["currencies"]) | set(pb["currencies"])):
            ina = k in pa.get("items", {}) or k in pa["currencies"]
            inb = k in pb.get("items", {}) or k in pb["currencies"]
            if ina != inb:
                out.append({"what": "품목 추가" if inb else "품목 삭제", "key": k,
                            "cell": (rb if inb else ra)["cells"].get(f"item|{k}")})
        return out[:400]

    # ------------------------------------------------------------ 상세(셀 위치 포함)
    def _names(self, pack):
        n = {}
        for d in ("currencies", "items", "contents", "investments", "regions", "actors", "milestones", "claims"):
            src = pack.get(d) or {}
            if isinstance(src, dict):
                for k, v in src.items():
                    if isinstance(v, dict) and v.get("name"):
                        n[k] = v["name"]
        for m in pack.get("milestones", []) if isinstance(pack.get("milestones"), list) else []:
            n[m["id"]] = m.get("name", m["id"])
        return n

    def _src_name(self, pack, src, names):
        r = pack["reward_rules"].get(src)
        if r:
            return f"{names.get(r.get('content'), r.get('content') or r.get('claim') or src)} · {WHENS.get(r.get('when'), r.get('when'))}"
        return names.get(src, src)

    def _agg_opt(self, sid, preset):
        try:
            res, meta, recs = self._records(sid, preset)
        except ReviewError:
            return None
        return W.aggregate(res["pack"], res["roadmap"], recs)

    def content(self, sid, cid, preset="quick"):
        res, meta = self.compiled(sid)
        pack = res.get("pack")
        if not pack or cid not in pack["contents"]:
            raise ReviewError(404, "없는 콘텐츠입니다")
        c = pack["contents"][cid]
        names = self._names(pack)
        rows = []
        for rid, r in pack["reward_rules"].items():
            if r.get("content") != cid and cid not in (r.get("contents") or []):
                continue
            meta_r = (res["roadmap"].get("reward_meta") or {}).get(rid) or {}
            for it, q in list(r.get("grant", {}).items()) + [(i, 1) for i in r.get("items", [])]:
                m = meta_r.get(it) or {}
                rows.append({"rule": rid, "when": WHENS.get(r.get("when"), r.get("when")), "item": it,
                             "item_name": names.get(it, it), "qty": q, "classify": CLASSIFY.get(m.get("classify"), "미지정"),
                             "basis": m.get("basis"), "cell": res["cells"].get(f"reward|{rid}|{it}")})
        agg = self._agg_opt(sid, preset)
        stat = next((x for x in (agg or {}).get("contents", []) if x["id"] == cid), None)
        prof = (pack.get("profiles") or {}).get(c.get("profile") or cid) or {}
        return {"id": cid, "name": c["name"], "kind": KINDS.get(c["kind"], c["kind"]), "region": names.get(c.get("region"), c.get("region")),
                "act": c.get("act"), "stage": c.get("stage"), "purpose": c.get("purpose"), "reward_role": c.get("reward_role"),
                "minutes": c.get("minutes"), "profile": c.get("profile") or cid,
                "success_rates": prof.get("success"), "unlock": [cond_text(x, names) for x in c.get("unlock", [])],
                "cell": res["cells"].get(f"content|{cid}"), "rewards": rows, "stat": stat, "preset": preset}

    def item(self, sid, iid, preset="quick"):
        res, meta = self.compiled(sid)
        pack = res.get("pack")
        if not pack or (iid not in pack["currencies"] and iid not in pack.get("items", {})):
            raise ReviewError(404, "없는 품목입니다")
        names = self._names(pack)
        holding = iid in pack.get("items", {})
        d = pack.get("items", {}).get(iid) if holding else pack["currencies"][iid]
        sources, uses, needs = [], [], []
        for rid, r in pack["reward_rules"].items():
            q = r.get("grant", {}).get(iid, 1 if iid in r.get("items", []) else None)
            if q is not None:
                sources.append({"rule": rid, "content": r.get("content"), "name": self._src_name(pack, rid, names),
                                "when": WHENS.get(r.get("when"), r.get("when")), "qty": q,
                                "cell": res["cells"].get(f"reward|{rid}|{iid}")})
        for k, inv in pack["investments"].items():
            q = (inv.get("cost") or {}).get(iid)
            if q:
                uses.append({"growth": k, "name": inv["name"], "qty": q, "cell": res["cells"].get(f"cost|{k}|{iid}")})
            if any(c.get("type") == "item" and c.get("item") == iid for c in inv.get("requires", [])):
                needs.append({"growth": k, "name": inv["name"], "cell": res["cells"].get(f"growth|{k}")})
        agg = self._agg_opt(sid, preset)
        stat = next((x for x in (agg or {}).get("items", []) if x["id"] == iid), None)
        return {"id": iid, "name": d.get("name", iid), "holding": holding, "kind": d.get("kind"), "origin": d.get("origin"),
                "cell": res["cells"].get(f"item|{iid}"), "sources": sources, "uses": uses, "requires_by": needs,
                "stat": stat, "preset": preset}

    # ------------------------------------------------------------ 고정 경로 검산(1회차 린 73분)
    def check(self, b):
        res, meta = self._ready(b.get("source"))
        pack = res["pack"]
        try:
            sim = RM.replay(pack)
        except (ValueError, KeyError) as e:
            return {"applicable": False, "reason": f"이 원본에는 검산 고정 경로가 없습니다: {e}"}
        bal = {k: v for k, v in sim.bal.items() if v}
        bal["_items"] = list(sim.items)
        done = [i for i in pack["investments"] if sim.invested(i)]
        defs = [{"label": "필수만(제작 → 숙련)", "targets": RM.ORDER_EQUIP, "paths": RM.deficit(pack, bal, RM.ORDER_EQUIP, done=done)},
                {"label": "반격 포함(반격 → 제작 → 숙련)", "targets": RM.ORDER_COUNTER,
                 "paths": RM.deficit(pack, bal, RM.ORDER_COUNTER, done=done)}]
        out = {"applicable": True, "minutes": sim.play, "balance": {k: v for k, v in bal.items() if k != "_items"},
               "items": bal["_items"], "done": done, "deficit": defs, "searches": []}
        if b.get("search"):
            for order in (RM.ORDER_EQUIP, RM.ORDER_COUNTER):
                out["searches"].append(RM.two_step_search(pack, order))
        return out

    # ------------------------------------------------------------ 검토 묶음(공유)
    def bundle_create(self, b):
        sid, preset = b.get("source"), b.get("preset") or "quick"
        key = b.get("request_key")
        if key is not None and not re.fullmatch(r"[\w\-]{1,64}", str(key)):
            raise ReviewError(400, "request_key: 영문·숫자·_- 1~64자")
        res, meta = self._ready(sid)
        if key:
            for f in self.bundle_dir.glob("*.json"):
                d = json.loads(f.read_text(encoding="utf-8"))
                if d.get("request_key") == key:
                    if d["source"]["sha"] != meta["sha"] or d["preset"] != preset:
                        raise ReviewError(409, "같은 요청 키로 다른 묶음을 만들었습니다", conflict="request_key")
                    return self.bundle_get(d["id"])
        flags = []
        try:
            r = self.result(sid, preset)
            frozen = {"result_sha": r["result_sha"], "review_lines": r["review_lines"],
                      "goals": [{k: g[k] for k in ("id", "name", "need", "rate", "target_rate", "verdict")} | {"p50": g["time"]["p50"]}
                                for g in r["result"]["goals"]], "n": r["result"]["n"]}
        except ReviewError as e:
            if e.status != 409:
                raise
            frozen = None
            flags.append("실행 미검증")
        bid = "b-" + uuid.uuid4().hex[:12]
        d = {"id": bid, "created_at": self.now(), "note": str(b.get("note") or "")[:400], "request_key": key,
             "source": {k: meta.get(k) for k in ("id", "kind", "name", "sha", "size")}, "pack_sha": res["pack_sha"],
             "preset": preset, "spec": self._spec(preset), "engine": W.ENGINE, "frozen": frozen, "flags": flags}
        (self.bundle_dir / f"{bid}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        return self.bundle_get(bid)

    def bundle_get(self, bid):
        if not re.fullmatch(r"b-[a-f0-9]{12}", str(bid or "")):
            raise ReviewError(400, "묶음 키 형식이 아닙니다")
        p = self.bundle_dir / f"{bid}.json"
        if not p.exists():
            raise ReviewError(404, "없는 검토 묶음입니다")
        d = json.loads(p.read_text(encoding="utf-8"))
        # 다시 열기: 같은 원본 바이트·같은 팩·같은 표본으로 같은 결과가 나오는지 확인한다
        check = {"source": "없음", "result": "미검증"}
        try:
            res, meta = self.compiled(d["source"]["id"])
            check["source"] = "같음" if meta["sha"] == d["source"]["sha"] else "다름"
            if check["source"] == "같음" and res.get("pack_sha") == d["pack_sha"] and d.get("frozen"):
                try:
                    r = self.result(d["source"]["id"], d["preset"])
                    check["result"] = "재현됨" if r["result_sha"] == d["frozen"]["result_sha"] else "다름"
                except ReviewError as e:
                    check["result"] = "표본 기록 없음(다시 실행하면 확인)" if e.status == 409 else str(e)
        except ReviewError:
            pass
        return {**d, "reopen": check}

    def bundles(self):
        out = []
        for f in sorted(self.bundle_dir.glob("b-*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
            d = json.loads(f.read_text(encoding="utf-8"))
            out.append({k: d.get(k) for k in ("id", "created_at", "note", "preset", "flags")} | {"source": d["source"]["name"]})
        return {"bundles": out}
