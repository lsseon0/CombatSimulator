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
from collections import Counter, OrderedDict
from pathlib import Path

from .. import econ as E
from .. import roadmap as RM
from .. import reward_policy as RP
from .. import roadmap_plan as RPL
from .. import source_diff as SD
from .. import wbrun as W
from ..economy_rules import in_tries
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


def _range(pls):
    """연결된 계획의 권장 수량 범위(여러 계획이면 교집합). 계획이 없으면 None."""
    if not pls:
        return None
    lo = max((p["min"] for p in pls if p.get("min") is not None), default=None)
    hi = min((p["max"] for p in pls if p.get("max") is not None), default=None)
    return {"min": lo, "max": hi, "forbid": any(p.get("forbid") for p in pls), "plans": [p["key"] for p in pls]}


def _row_verdict(fs, pls):
    if any(f["level"] in ("run", "confirm") for f in fs):
        return "위반"
    if any(f["code"] == "exception_ok" for f in fs):
        return "예외 승인"
    return "적합" if pls else "기준 미설정"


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


TEST_EXAMPLES = {"check_B", "check_C", "check_D", "errors"}       # 검산판·일부러 틀린 사본
FIRST_CYCLE = ("heroes_kr_route_a", "heroes_kr_route_b", "heroes_kr_first", "heroes_kr_supply")   # 첫 회차 성장 템포 예시(첫 화면에서 바로 연다): 51차 · 48차 · 50차
LATEST = ("heroes_kr_route_a_52", "heroes_kr_route_b_52", "heroes_kr_route_c_52")                 # 첫 화면 맨 위에 두는 최신 원본
REPRESENTATIVE = ("economy", "heroes_kr_route_a_52", "heroes_kr_route_a")                 # 첫 화면 대표 예시: 목록에 있는 것 가운데 앞의 것(시험용 목록 · 제품 목록)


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
        rows = [x for x in W.EXAMPLES if (W.WB_DIR / x[1]).exists() and (self.app.fixtures or x[0] not in W.FIXTURES)]
        rep = next((r for r in REPRESENTATIVE if any(x[0] == r for x in rows)), None)
        for k, fn, label in rows:
            # 45차: 검산·오류 검증 전용 예시는 일반 선택지에서 뺀다(목록에는 표시만 남겨 이전 기록이 그대로 열린다)
            out.append({"id": f"ex-{k}", "kind": "example", "name": fn, "label": label,
                        "test_only": k in TEST_EXAMPLES, "representative": k == rep, "first_cycle": k in FIRST_CYCLE, "latest": k in LATEST,
                        "has_status": (W.WB_DIR / (fn[:-5] + ".status.json")).exists()})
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
        return {"sources": out + ups, "fixtures": bool(self.app.fixtures), "presets": [{"id": k, "label": v["label"], "samples": len(W.expand_spec(v))}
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
                "kinds": dict(KINDS), "policy": self._policy_summary(sid),
                "roadmap_quality": RPL.roadmap_quality(pack, road) if pack else None}

    def _policy_summary(self, sid):
        p = self.policy(sid)
        return {k: p[k] for k in ("available", "run_allowed", "confirm_allowed", "run_block", "confirm_block",
                                  "approved", "by_code", "today")}

    def policy(self, sid):
        """지급 행 정책 판정(엑셀 원본 기준). 실행 차단(run)과 확정 차단(confirm)을 나눠 돌려준다."""
        res, meta = self.compiled(sid)
        pc = res.get("policy_check")
        ev = RP.evaluate(pc, str(self.now())[:10])
        names = self._names(res["pack"]) if res.get("pack") else {}
        for f in ev["findings"]:
            f["item_name"] = names.get(f.get("item"), f.get("item"))
            f["content_name"] = names.get(f.get("content"), f.get("content"))
        return {"source": meta.get("id"), "sha": meta.get("sha"), "available": pc is not None,
                "run_allowed": bool(res.get("pack")) and ev["run_block"] == 0,
                "confirm_allowed": bool(res.get("pack")) and pc is not None and ev["confirm_block"] == 0,
                **ev}

    def file(self, sid):
        data, meta = self._load(sid)
        return data, meta.get("name") or f"{sid}.xlsx"

    # ------------------------------------------------------------ 실행
    def _spec(self, preset, mode="prob"):
        if preset not in PRESETS:
            raise ReviewError(400, f"실행 범위는 {', '.join(PRESETS)} 중 하나입니다")
        try:
            mode = W.run_mode(mode)
        except W.SourceError as e:
            raise ReviewError(400, str(e))
        spec = {k: v for k, v in PRESETS[preset].items() if k != "label"}
        if mode == "fixed":
            spec["success"] = "fixed"
        return spec

    @staticmethod
    def _filt(f):
        try:
            return W.norm_filter(f)
        except W.SourceError as e:
            raise ReviewError(400, str(e))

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
        spec = self._spec(preset, b.get("mode"))
        jkey = f"{res['pack_sha']}|{preset}|{W.spec_mode(spec)}"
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

    def _records(self, sid, preset, mode="prob"):
        res, meta = self._ready(sid)
        spec = self._spec(preset, mode)
        recs = W.records(self.cache, res["pack_sha"], spec)
        if recs is None:
            have = self.cache.load(res["pack_sha"])
            done = sum(1 for (c, o, s, i) in W.expand_spec(spec)
                       if W.plan_key(res["pack_sha"], c, o, s, i, W.spec_mode(spec)) in have)
            running = [j.status() for j in self.jobs.values()
                       if getattr(j, "key", "") == f"{res['pack_sha']}|{preset}|{W.spec_mode(spec)}"
                       and j.state == "running"]
            raise ReviewError(409, "이 원본·실행 범위의 표본이 아직 다 계산되지 않았습니다. 「시뮬레이션 실행」을 누르세요",
                              done=done, total=len(W.expand_spec(spec)), running=running[0] if running else None)
        return res, meta, recs

    def result(self, sid, preset="quick", cohort=None, order=None, group=None, mode="prob", filt=None):
        """filt(또는 cohort·order·group 인자)는 한 번 정규화해 목표표·상단 검토선·콘텐츠·품목에 같이 쓴다."""
        filt = self._filt(filt or {"cohort": cohort, "order": order, "group": group})
        res, meta, recs = self._records(sid, preset, mode)
        pack = res["pack"]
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
        lines = W.review_lines(pack, recs, filt)
        groups = pack["policies"].get("groups") or {}
        return {"source": meta, "preset": preset, "preset_label": PRESETS[preset]["label"], "pack_sha": res["pack_sha"],
                "filter": filt, "mode": W.run_mode(mode), "mode_label": W.MODES[W.run_mode(mode)], "engine": W.ENGINE,
                "result": agg, "review_lines": lines, "next_actions": self._next_actions(agg, lines),
                "cohorts": [{"id": c, "name": COHORT_NAMES[c]} for c in W.COHORTS],
                "orders": [{"id": o, "name": W.ORDER_NAMES[o]} for o in W.ORDERS],
                "groups": [{"id": g, "name": d.get("name")} for g, d in groups.items()],
                "result_sha": _sha({"agg": agg, "lines": lines, "filter": filt, "mode": W.run_mode(mode)})}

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

    def compare(self, a, b, preset="quick", mode="prob", filt=None):
        filt = self._filt(filt)
        ra, ma, reca = self._records(a, preset, mode)
        rb, mb, recb = self._records(b, preset, mode)
        aa = W.aggregate(ra["pack"], ra["roadmap"], reca, filt)
        ab = W.aggregate(rb["pack"], rb["roadmap"], recb, filt)
        cmp = W.compare(ra["pack"], aa, rb["pack"], ab)
        la = {x["key"]: x for x in W.review_lines(ra["pack"], reca, filt)}
        lines = []
        for x in W.review_lines(rb["pack"], recb, filt):
            y = la.get(x["key"]) or {}
            lines.append({"key": x["key"], "label": x["label"], "a": y.get("value"), "b": x["value"], "limit": x["limit"],
                          "verdict_a": y.get("verdict"), "verdict_b": x["verdict"]})
        d = self.diff(a, b)
        return {"a": ma, "b": mb, "preset": preset, "mode": W.run_mode(mode), "filter": filt, "lines": lines, **cmp,
                "diff": d["rows"], "diff_total": d["total"], "diff_truncated": d["truncated"]}

    def diff(self, a, b):
        """두 원본의 입력 차이(40차 I): 모든 입력 표를 안정된 키로 대조. 실행 결과가 없어도 된다."""
        da, ma = self._load(a)
        db, mb = self._load(b)
        try:
            ca, cb = W.combat_for(W.read_info(da)), W.combat_for(W.read_info(db))
        except W.SourceError as e:
            raise ReviewError(400, f"원본을 읽을 수 없습니다: {e}") from None
        out = SD.diff_sources(da, db, ca, cb)
        return {"a": {k: ma.get(k) for k in ("id", "name")}, "b": {k: mb.get(k) for k in ("id", "name")}, **out}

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

    def _agg_opt(self, sid, preset, mode="prob", filt=None):
        try:
            res, meta, recs = self._records(sid, preset, mode)
        except ReviewError as e:
            if e.status == 409:
                return None
            raise
        return W.aggregate(res["pack"], res["roadmap"], recs, filt)

    def content(self, sid, cid, preset="quick", mode="prob", filt=None):
        filt = self._filt(filt)
        res, meta = self.compiled(sid)
        pack = res.get("pack")
        if not pack or cid not in pack["contents"]:
            raise ReviewError(404, "없는 콘텐츠입니다")
        c = pack["contents"][cid]
        names = self._names(pack)
        pc = res.get("policy_check")
        pev = RP.evaluate(pc, str(self.now())[:10])
        rows = []
        for rid, r in pack["reward_rules"].items():
            if r.get("content") != cid and cid not in (r.get("contents") or []):
                continue
            meta_r = (res["roadmap"].get("reward_meta") or {}).get(rid) or {}
            for it, q in list(r.get("grant", {}).items()) + [(i, 1) for i in r.get("items", [])]:
                m = meta_r.get(it) or {}
                pls = RP.row_plans(pc, rid, it)
                fs = RP.row_findings(pev, rid, it)
                rows.append({"rule": rid, "when": WHENS.get(r.get("when"), r.get("when")), "item": it,
                             "item_name": names.get(it, it), "qty": q, "classify": CLASSIFY.get(m.get("classify"), "미지정"),
                             "basis": m.get("basis"), "cell": res["cells"].get(f"reward|{rid}|{it}"),
                             "plans": pls, "recommended": _range(pls), "findings": fs,
                             "verdict": _row_verdict(fs, pls)})
        agg = self._agg_opt(sid, preset, mode, filt)
        stat = next((x for x in (agg or {}).get("contents", []) if x["id"] == cid), None)
        prof = (pack.get("profiles") or {}).get(c.get("profile") or cid) or {}
        return {"id": cid, "name": c["name"], "kind": KINDS.get(c["kind"], c["kind"]), "region": names.get(c.get("region"), c.get("region")),
                "act": c.get("act"), "stage": c.get("stage"), "purpose": c.get("purpose"), "reward_role": c.get("reward_role"),
                "minutes": c.get("minutes"), "profile": c.get("profile") or cid,
                "success_rates": prof.get("success"), "unlock": [cond_text(x, names) for x in c.get("unlock", [])],
                "cell": res["cells"].get(f"content|{cid}"), "rewards": rows, "stat": stat, "preset": preset,
                "filter": filt, "n": (agg or {}).get("n"),
                "policy": {"plans": [{**p, "focus_name": names.get(p.get("focus"), p.get("focus"))}
                                     for p in RP.content_plans(pc, cid)],
                           "findings": [f for f in pev["findings"] if f.get("content") == cid],
                           "confirm_block": sum(1 for f in pev["findings"] if f.get("content") == cid and f["level"] == "confirm"),
                           "run_block": sum(1 for f in pev["findings"] if f.get("content") == cid and f["level"] == "run")}}

    def item(self, sid, iid, preset="quick", mode="prob", filt=None):
        filt = self._filt(filt)
        res, meta = self.compiled(sid)
        pack = res.get("pack")
        if not pack or (iid not in pack["currencies"] and iid not in pack.get("items", {})):
            raise ReviewError(404, "없는 품목입니다")
        names = self._names(pack)
        holding = iid in pack.get("items", {})
        d = pack.get("items", {}).get(iid) if holding else pack["currencies"][iid]
        sources, uses, needs = [], [], []
        giv = [] if holding else E.givers(pack, iid)

        def _mean(x):
            """고르는 보상이면 골랐을 때의 수량, 확률표면 한 번의 평균 수량."""
            pick = next((g[iid] for g in x.get("choose") or [] if g.get(iid)), 0)
            return pick or round((x.get("rolls") or 1) * sum(d["p"] * (d.get("grant") or {}).get(iid, 0) for d in x.get("draws") or []), 4)
        for rid, r in pack["reward_rules"].items():
            q = r.get("grant", {}).get(iid, 1 if iid in r.get("items", []) else None)
            q = _mean(r) if q is None and not holding and ("reward_rules", rid) in giv else q
            if q is not None:
                sources.append({"rule": rid, "content": r.get("content"), "name": self._src_name(pack, rid, names),
                                "when": WHENS.get(r.get("when"), r.get("when")), "qty": q,
                                "cell": res["cells"].get(f"reward|{rid}|{iid}")})
        for part, k in giv:                                                  # 52차: 임무·미션·달성 보상과 교환·개봉도 얻는 곳이다
            x = (pack.get(part) or {}).get(k)
            if part != "reward_rules":
                sources.append({"rule": k, "content": None, "name": names.get(k, k), "when": E.every(x) if part == "claims" else "교환·개봉",
                                "qty": (x.get("grant" if part == "claims" else "outputs") or {}).get(iid) or _mean(x), "cell": res["cells"].get(f"reward|{k}|{iid}")})
        for k, inv in pack["investments"].items():
            q = (inv.get("cost") or {}).get(iid)
            if q:
                uses.append({"growth": k, "name": inv["name"], "qty": q, "cell": res["cells"].get(f"cost|{k}|{iid}")})
            if any(c.get("type") == "item" and c.get("item") == iid for c in inv.get("requires", [])):
                needs.append({"growth": k, "name": inv["name"], "cell": res["cells"].get(f"growth|{k}")})
        for part, k in ([] if holding else E.takers(pack, iid)):
            if part == "conversions" and iid in (x := pack[part][k])["inputs"]:
                uses.append({"growth": k, "name": names.get(k, x.get("name") or k), "qty": x["inputs"][iid], "cell": None})
            elif part == "tries":
                uses.append({"growth": k, "name": f"{pack['investments'][k]['name']} · 시도할 때 넣음", "qty": in_tries(pack)[iid][k], "cell": None})
        agg = self._agg_opt(sid, preset, mode, filt)
        stat = next((x for x in (agg or {}).get("items", []) if x["id"] == iid), None)
        timeline = None
        if agg is not None and not holding:
            _r, _m, recs = self._records(sid, preset, mode)
            timeline = self._item_timeline(pack, W.select(recs, filt), iid)
        return {"timeline": timeline, "id": iid, "name": d.get("name", iid), "holding": holding, "kind": d.get("kind"), "origin": d.get("origin"),
                "cell": res["cells"].get(f"item|{iid}"), "sources": sources, "uses": uses, "requires_by": needs,
                "stat": stat, "preset": preset, "filter": filt, "n": (agg or {}).get("n")}

    # ------------------------------------------------------------ 성장 그래프 → 사건 → 거래 → 엑셀 칸(40차 G·K)
    def growth(self, sid, preset="quick", mode="prob", filt=None, gmode="current", x="time", t0=None, t1=None,
               axis=None, owner=None):
        """실제 성장 추이(소유자×투자 단위). t0·t1을 주면 그 구간에 성장 수를 바꾼 투자·장착과
        같은 구간의 재화 획득·소비(장부), 해당 투자의 비용 칸·지급 칸을 함께 돌려준다."""
        filt = self._filt(filt)
        if gmode not in ("current", "first"):
            raise ReviewError(400, "그래프 기준은 current(현재 효과)·first(최초 획득) 중 하나입니다")
        if x not in ("time", "stage"):
            raise ReviewError(400, "가로축은 time(분)·stage(로드맵 단계) 중 하나입니다")
        res, meta, recs = self._records(sid, preset, mode)
        pack = res["pack"]
        sel = W.select(recs, filt)
        names = self._names(pack)
        out = {"source": meta, "preset": preset, "mode": W.run_mode(mode), "filter": filt, "n": len(sel),
               "series": W.growth_series(pack, res["roadmap"], sel, mode=gmode, x=x)}
        if t0 in (None, "") and t1 in (None, ""):
            return out
        try:
            a, b = float(t0), float(t1)
        except (TypeError, ValueError):
            raise ReviewError(400, "구간(t0·t1)은 분 단위 수여야 합니다") from None
        if b < a or a < 0:
            raise ReviewError(400, "구간은 0 ≤ t0 ≤ t1 이어야 합니다")
        evs = W.growth_point(pack, sel, a, b, axis or None, owner or None)
        for e in evs:
            inv = pack["investments"].get(e["investment"]) or {}
            e["name"] = inv.get("name", e["investment"])
            e["owner_name"] = names.get(e["owner"], e["owner"])
            e["cell"] = res["cells"].get(f"growth|{e['investment']}")
            e["cost"] = [{"item": c, "item_name": names.get(c, c), "qty": q, "cell": res["cells"].get(f"cost|{e['investment']}|{c}")}
                         for c, q in (inv.get("cost") or {}).items()]
        # 같은 구간의 재화 장부(표본 평균): 획득·소비·순변화
        flow = {}
        live = [r for _k, r in sel if r.get("play", 0) + 1e-9 >= a]
        for r in live:
            for t, c, q in r.get("lin") or []:
                if a < t <= b + 1e-9:
                    flow.setdefault(c, [0.0, 0.0])[0] += q
            for t, c, q in r.get("lout") or []:
                if a < t <= b + 1e-9:
                    flow.setdefault(c, [0.0, 0.0])[1] += q
        nl = max(1, len(live))
        tx = []
        for c, (i, o) in sorted(flow.items()):
            src = Counter()
            for _k, r in sel:
                for key, q in r["earn"].items():
                    cur, _, rid = key.partition("|")
                    if cur == c:
                        src[rid] += q
            tot = sum(src.values()) or 1
            tx.append({"item": c, "item_name": names.get(c, c), "earned": round(i / nl, 3), "spent": round(o / nl, 3),
                       "net": round((i - o) / nl, 3),
                       "sources": [{"rule": rid, "name": self._src_name(pack, rid, names), "share": round(q / tot, 3),
                                    "cell": res["cells"].get(f"reward|{rid}|{c}")} for rid, q in src.most_common(3)]})
        out["drill"] = {"t0": a, "t1": b, "axis": axis or None, "owner": owner or None, "samples": len(live),
                        "events": evs, "ledger": tx,
                        "basis": "사건 = 이 구간에 성장 수를 바꾼 투자·장착(표본 수). 장부 = 같은 구간 획득·소비의 표본 평균. "
                                 "지급처 비중은 전체 관측 기간 기준"}
        return out

    @staticmethod
    def _item_timeline(pack, sel, iid, bins=12):
        """시각 구간별 획득·소비·순변화·구간 끝 재고(표본 평균, 그 구간에 관측 중인 표본만)와
        다음 투자 필요량(구간 끝까지 하지 않은 투자 중 이 품목 비용이 가장 작은 것의 비용, 남은 투자가 있는 표본 평균)."""
        uses = {k: (inv.get("cost") or {}).get(iid) for k, inv in pack["investments"].items()}
        uses = {k: q for k, q in uses.items() if q}
        end = max((r.get("play", 0) for _k, r in sel), default=0)
        if not end:
            return {"step": None, "rows": []}
        step = max(5, int(-(-end // bins / 5)) * 5)
        rows, t0 = [], 0.0
        while t0 < end - 1e-9:
            t1 = t0 + step
            live = [r for _k, r in sel if r.get("play", 0) > t0 + 1e-9]
            if not live:
                break
            ein = sum(q for r in live for t, c, q in r["lin"] if c == iid and t0 < t <= t1 + 1e-9)
            eout = sum(q for r in live for t, c, q in r["lout"] if c == iid and t0 < t <= t1 + 1e-9)
            stock = sum(sum(q for t, c, q in r["lin"] if c == iid and t <= t1 + 1e-9)
                        - sum(q for t, c, q in r["lout"] if c == iid and t <= t1 + 1e-9) for r in live)
            needs = []
            for r in live:
                inv = r.get("inv") or {}
                left = [q for k, q in uses.items() if inv.get(k) is None or inv[k] > t1 + 1e-9]
                if left:
                    needs.append(min(left))
            n = len(live)
            rows.append({"t0": t0, "t1": t1, "samples": n, "earned": round(ein / n, 3), "spent": round(eout / n, 3),
                         "net": round((ein - eout) / n, 3), "stock": round(stock / n, 3),
                         "next_need": round(sum(needs) / len(needs), 3) if needs else None, "need_n": len(needs)})
            t0 = t1
        return {"step": step, "rows": rows,
                "basis": "구간마다 관측 중인 표본 평균. 다음 투자 필요량 = 아직 하지 않은 이 품목 사용 투자 중 최소 비용"}

    # ------------------------------------------------------------ 목표 묶음 → 부족량 → 배분(40차 E)
    def plan(self, b):
        res, meta = self._ready(b.get("source"))
        pack, road = res["pack"], res["roadmap"]
        bundle, segment = str(b.get("bundle") or ""), str(b.get("segment") or "")
        stages = {s["key"]: s for s in road.get("stages") or []}
        if segment not in stages:
            raise ReviewError(400, f"없는 로드맵 단계입니다: {segment}")
        known = set(pack["currencies"]) | set(pack.get("items", {}))

        def qty_map(x, what):
            if x in (None, ""):
                return {}
            if not isinstance(x, dict):
                raise ReviewError(400, f"{what}는 품목→수량 형식이어야 합니다")
            out = {}
            for k, v in x.items():
                if k not in known:
                    raise ReviewError(400, f"{what}: 없는 품목입니다: {k}")
                if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                    raise ReviewError(400, f"{what}: {k} 수량은 0 이상의 수여야 합니다")
                out[k] = v
            return out
        supply = qty_map(b.get("supply"), "확정 공급")
        rem = b.get("remaining_minutes")
        if rem not in (None, "") and (not isinstance(rem, (int, float)) or rem < 0):
            raise ReviewError(400, "남은 시간(분)은 0 이상의 수여야 합니다")
        dl = RPL.bundle_deadline(pack, bundle)
        basis = b.get("basis") or "samples"
        pc = res.get("policy_check")
        common = {"source": meta.get("id"), "sha": meta.get("sha"), "stage": {k: stages[segment].get(k) for k in
                  ("key", "cycle", "name", "minutes", "_ref")}, "deadline": dl}
        if basis == "path":
            try:
                sim = RM.replay(pack)
            except (ValueError, KeyError) as e:
                raise ReviewError(400, f"이 원본에는 검산 고정 경로가 없습니다: {e}") from None
            bal = {k: v for k, v in sim.bal.items() if v}
            done = [i for i in pack["investments"] if sim.invested(i)]
            r = RPL.plan(pack, road, bundle, segment, bal, done, list(sim.items), supply,
                         claimed_first=list(sim.first_clear),
                         remaining_minutes=rem if rem not in (None, "") else (None if dl is None else max(0, dl - sim.play)),
                         pc=pc, basis="path")
            return {**common, **r, "at_minutes": sim.play, "balance": bal, "basis_label": "검산 고정 경로(기획값)"}
        if basis == "input":
            bal = qty_map(b.get("balance"), "기초 재고")
            done = [x for x in (b.get("done") or []) if x in pack["investments"]]
            held = [x for x in (b.get("held") or []) if x in pack.get("items", {})]
            r = RPL.plan(pack, road, bundle, segment, bal, done, held, supply, remaining_minutes=rem or None, pc=pc,
                         basis="input")
            return {**common, **r, "balance": bal, "basis_label": "직접 입력 재고"}
        if basis != "samples":
            raise ReviewError(400, "재고 기준은 samples(표본)·path(검산 경로)·input(직접 입력) 중 하나입니다")
        filt = self._filt(b.get("filter"))
        _res, _meta, recs = self._records(b.get("source"), b.get("preset") or "quick", b.get("mode"))
        sel = W.select(recs, filt)
        r = RPL.sample_plan(pack, road, bundle, segment, sel, supply, rem if rem not in (None, "") else None, pc)
        return {**common, **r, "filter": filt, "preset": b.get("preset") or "quick", "basis_label": "실제 표본 재고"}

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
        defs = [{"label": o["label"], "targets": o["targets"], "paths": RM.deficit(pack, bal, o["targets"], done=done)}
                for o in RM.CHECK["orders"].values()]
        out = {"applicable": True, "minutes": sim.play, "balance": {k: v for k, v in bal.items() if k != "_items"},
               "items": bal["_items"], "done": done, "deficit": defs, "searches": []}
        if b.get("search"):
            for o in RM.CHECK["orders"].values():
                out["searches"].append(RM.two_step_search(pack, o["targets"]))
        return out

    # ------------------------------------------------------------ 검토 묶음(공유)
    def bundle_create(self, b):
        sid, preset = b.get("source"), b.get("preset") or "quick"
        mode = W.run_mode(b.get("mode")) if b.get("mode") in (None, "", "prob", "fixed") else None
        if mode is None:
            raise ReviewError(400, "실행 모드는 prob·fixed 중 하나입니다")
        filt = self._filt(b.get("filter"))
        purpose = b.get("purpose") or "review"
        if purpose not in ("review", "approve"):
            raise ReviewError(400, "묶음 목적은 review(검토 공유)·approve(승인) 중 하나입니다")
        key = b.get("request_key")
        if key is not None and not re.fullmatch(r"[\w\-]{1,64}", str(key)):
            raise ReviewError(400, "request_key: 영문·숫자·_- 1~64자")
        res, meta = self._ready(sid)
        if key:
            for f in self.bundle_dir.glob("*.json"):
                d = json.loads(f.read_text(encoding="utf-8"))
                if d.get("request_key") == key:
                    if (d["source"]["sha"] != meta["sha"] or d["preset"] != preset or d.get("mode", "prob") != mode
                            or d.get("purpose", "review") != purpose
                            or (d.get("filter") or W.norm_filter({})) != filt):
                        raise ReviewError(409, "같은 요청 키로 다른 묶음을 만들었습니다", conflict="request_key")
                    return self.bundle_get(d["id"])
        flags = []
        pol = self.policy(sid)
        unresolved = [{k: f.get(k) for k in ("code", "level", "message", "rule", "item", "content", "cell", "plan", "exception")}
                      for f in pol["findings"] if f["level"] in ("run", "confirm")]
        if purpose == "approve":
            if not pol["available"]:
                raise ReviewError(409, "정책 계획 표가 없어 지급 정책을 판정할 수 없습니다. 승인할 수 없습니다",
                                  conflict="policy", unresolved=[])
            if unresolved:
                raise ReviewError(409, f"미해결 정책 위반 {len(unresolved)}건이 있어 승인할 수 없습니다(검토 공유는 가능)",
                                  conflict="policy", unresolved=unresolved)
        try:
            r = self.result(sid, preset, mode=mode, filt=filt)
            frozen = {"result_sha": r["result_sha"], "review_lines": r["review_lines"],
                      "goals": [{k: g[k] for k in ("id", "name", "need", "rate", "target_rate", "verdict")} | {"p50": g["time"]["p50"]}
                                for g in r["result"]["goals"]], "n": r["result"]["n"]}
        except ReviewError as e:
            if e.status != 409:
                raise
            frozen = None
            flags.append("실행 미검증")
            if purpose == "approve":
                raise ReviewError(409, "실행 결과가 없어 승인할 수 없습니다. 먼저 실행하세요", conflict="run") from None
        bid = "b-" + uuid.uuid4().hex[:12]
        d = {"id": bid, "created_at": self.now(), "note": str(b.get("note") or "")[:400], "request_key": key,
             "source": {k: meta.get(k) for k in ("id", "kind", "name", "sha", "size")}, "pack_sha": res["pack_sha"],
             "preset": preset, "mode": mode, "filter": filt, "spec": self._spec(preset, mode), "engine": W.ENGINE,
             "frozen": frozen, "flags": flags, "purpose": purpose,
             "policy": {"unresolved": unresolved, "approved": pol["approved"], "today": pol["today"]}}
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
        engine = {"saved": d.get("engine"), "now": W.ENGINE, "same": d.get("engine") == W.ENGINE}
        if not engine["same"]:
            # 이전 계산 판(예: 확률이 전승으로 처리되던 wbrun/2)의 결과는 재현 대상이 아니다. 다시 실행해 새 묶음을 만든다
            check["result"] = f"이전 계산 판({d.get('engine')}) 결과 — 다시 실행해 새 묶음을 만드세요"
            return {**d, "reopen": check, "engine_check": engine, "stale": True}
        try:
            res, meta = self.compiled(d["source"]["id"])
            check["source"] = "같음" if meta["sha"] == d["source"]["sha"] else "다름"
            if check["source"] == "같음" and res.get("pack_sha") == d["pack_sha"] and d.get("frozen"):
                try:
                    r = self.result(d["source"]["id"], d["preset"], mode=d.get("mode", "prob"), filt=d.get("filter"))
                    same = (r["result_sha"] == d["frozen"]["result_sha"] and r["filter"] == (d.get("filter") or r["filter"]))
                    check["result"] = "재현됨" if same else "다름"
                except ReviewError as e:
                    check["result"] = "표본 기록 없음(다시 실행하면 확인)" if e.status == 409 else str(e)
        except ReviewError:
            pass
        return {**d, "reopen": check, "engine_check": engine}

    def bundles(self):
        out = []
        for f in sorted(self.bundle_dir.glob("b-*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
            d = json.loads(f.read_text(encoding="utf-8"))
            out.append({k: d.get(k) for k in ("id", "created_at", "note", "preset", "flags")} | {"source": d["source"]["name"]})
        return {"bundles": out}
