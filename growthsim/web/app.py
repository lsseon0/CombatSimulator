"""브라우저 분석 UI 서버.

- 계산·검증·판정은 기존 엔진만 쓴다: 팩 검증 growthsim.pack, 비교 실행·판정 growthsim.growth_compare,
  지급 정책표 growthsim.growth_table. 브라우저는 표시와 입력 편집만 한다.
- 사용자 입력은 데이터(JSON)로만 받는다. 파일 경로·명령을 받지 않는다. 기준 비교(스터디)는 서버에 등록된
  목록(STUDIES)에서 ID로만 고르고, 초안·실행 기록은 서버가 만든 ID로만 저장·조회한다.
- 기준 팩 파일은 수정하지 않는다. 후보는 기준안 대비 JSON Merge Patch 초안으로 저장한다.
- 실행은 백그라운드 큐(스레드 하나)에서 순서대로 처리하고, 상태·결과를 디스크에 남겨 서버 재시작 뒤에도 다시 연다.
"""
from __future__ import annotations

import copy
import gzip
import json
import os
import queue
import re
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..growth_compare import (EXPERIMENT_TYPES, MODES, ROOT, build_packs, check_acceptance_inputs, check_fixed,
                              compare_document, load_spec, run_compare)
from ..growth_compare_report import format_compare
from ..growth_table import COLUMNS, policy_rows, to_csv
from ..pack import PackError, load_pack, make_patch, merge_patch, supply_check

STATIC = Path(__file__).resolve().parent / "static"
STUDIES = {
    # 기본(첫 항목): 디파잉 페이트 스타일 캠페인. 나머지는 이전 결과 재현용으로 보존한다.
    "campaign": {"spec": "packs/compare/vdf_campaign_options.json", "example": "results/campaign_vdf.json",
                 "label": "디파잉 페이트 스타일 캠페인(vdf_campaign): 액션·수평 성장·다회차", "group": "default"},
    "campaign_drop": {"spec": "packs/compare/vdf_campaign_drop_long.json", "example": "results/campaign_drop_long.json",
                      "label": "디파잉 페이트 스타일 캠페인: 장기 도전 제거(연결 실험·불일치 슬롯 확인)", "group": "default"},
    "vdf": {"spec": "packs/compare/vdf_solo_options.json", "example": "results/styles_vdf.json",
            "label": "[이전 결과 재현용] 디파잉 페이트 기본 팩(vdf_solo): 기본·제한·동료 전환", "group": "legacy"},
    "t3": {"spec": "packs/compare/t3_cost_supply.json", "example": "results/compare_t3.json",
           "label": "[이전 결과 재현용] T3 숙련: 균열 파편 비용 × 설원 추격 지급량", "group": "legacy"},
    "t1": {"spec": "packs/compare/t1_emblem_cost.json", "example": "results/compare_t1.json",
           "label": "[이전 결과 재현용] T1 숙련: 휘장 비용", "group": "legacy"},
    "mmo": {"spec": "packs/compare/vindictus_mmo_options.json", "example": "results/styles_mmo.json",
            "label": "[이전 결과 재현용] 마영전 비교 팩(vindictus_mmo): 확정·주간 상한·확률 옵션", "group": "legacy"},
}
STYLES_RESULT = "results/styles_compare.json"          # 두 스타일 직접 비교(서버 고정 경로)


def pack_info(pack):
    """팩 출처 표시: 공식 확인 구조 규칙과 가상 수치를 나눠 보인다."""
    meta = pack["pack"]
    return {"id": meta["id"], "version": meta["version"], "schema": meta["schema"], "title": meta.get("title"),
            "data_notice": meta.get("data_notice"), "provenance": pack.get("provenance"),
            "options": pack["policies"]["defaults"].get("options"),
            "characters": {c: d["name"] for c, d in (pack.get("characters") or {}).items()},
            "actors": {a: {"name": d["name"], "group": d.get("group"), "representative": d["archetype"].get("representative")}
                       for a, d in (pack.get("actors") or {}).items()},
            "milestones": [{"id": m["id"], "name": m["name"], "region": m["region"]} for m in pack.get("milestones", [])],
            "regions": {r: d["name"] for r, d in (pack.get("regions") or {}).items()},
            "campaign": ({"max_cycles": pack["campaign"]["max_cycles"], "carry": pack["campaign"].get("carry"),
                          "reset": pack["campaign"].get("reset")} if pack.get("campaign") else None)}
ID_RE = re.compile(r"^[a-f0-9]{12}$")                 # 서버가 만든 초안·실행 ID
KEY_RE = re.compile(r"^[A-Za-z0-9_]{1,24}$")          # 후보 키
MAX_BODY = 4_000_000
MAX_CANDIDATES = 12
RUNS_RANGE = (10, 2000)
MAX_SEEDS = 5
REPRESENTATIVE = {"runs": 1000, "seeds": 3}


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def parse_errors(exc: Exception):
    """PackError 문구를 줄 단위 오류로 나누고, 각 줄에서 팩 경로(입력 위치)를 뽑는다."""
    lines = [l.strip() for l in str(exc).splitlines()]
    if lines and lines[0].startswith("팩 검증 실패"):
        lines = lines[1:]
    out = []
    for l in lines:
        if not l:
            continue
        paths = re.findall(r"(?:currencies|investments|reward_rules|claims|goals|contents|policies|items|validation|"
                           r"profiles|cohorts|combat|observation|reward_plans)\.[^\s:()]+", l)
        out.append({"message": l, "paths": [p.rstrip(".,") for p in paths]})
    return out


# ------------------------------------------------------------------ 스터디(기준 비교)

class Studies:
    def __init__(self):
        self._cache = {}
        self._lock = threading.Lock()

    def get(self, sid):
        if sid not in STUDIES:
            raise ApiError(404, f"알 수 없는 비교 기준: {sid}")
        with self._lock:
            if sid not in self._cache:
                spec = load_spec(ROOT / STUDIES[sid]["spec"])
                packs = build_packs(spec)
                self._cache[sid] = {"spec": spec, "baseline_pack": packs[spec["baseline"]][1],
                                    "reference_pack": packs.get("@reference", (None, None))[1]}
            return self._cache[sid]

    def load_candidate(self, sid, patch, allow=()):
        """기준안(기준 후보) 위에 패치를 얹어 엔진 검증(load_pack)까지 통과한 팩."""
        st = self.get(sid)
        spec = st["spec"]
        base, bc = spec["base"], spec["candidates"][spec["baseline"]]
        p = base.get("pack")
        return load_pack(ROOT / p if p else None, [ROOT / o for o in base.get("overlays", []) + bc.get("overlays", [])],
                         base.get("sets", []) + bc.get("sets", []), allow, [patch] if patch else ())

    def summary(self, sid):
        st = self.get(sid)
        spec, bp = st["spec"], st["baseline_pack"]
        return {"id": sid, "label": STUDIES[sid]["label"], "group": STUDIES[sid].get("group"), "spec_label": spec.get("label"),
                "baseline": spec["baseline"], "baseline_label": spec["candidates"][spec["baseline"]].get("label"),
                "cohorts": spec.get("cohorts") or list(bp["cohorts"]),
                "cohort_labels": {c: d["label"] for c, d in bp["cohorts"].items()},
                "modes": spec.get("modes", list(MODES)), "runs": spec.get("runs", 1000),
                "seeds": spec.get("seeds", [20261208]), "experiment_type": spec.get("experiment_type", "exogenous_supply"),
                "settings": spec["settings"],
                "acceptance": {k: v for k, v in (spec.get("acceptance") or {}).items() if k != "_path"} or None,
                "reference_label": (spec.get("reference") or {}).get("label"),
                "example": STUDIES[sid]["example"] if (ROOT / STUDIES[sid]["example"]).exists() else None,
                "pack_info": pack_info(bp)}


# ------------------------------------------------------------------ 저장소

class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.drafts = self.root / "drafts"
        self.runs = self.root / "runs"
        self.drafts.mkdir(parents=True, exist_ok=True)
        self.runs.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    @staticmethod
    def check_id(i):
        if not isinstance(i, str) or not ID_RE.match(i):
            raise ApiError(404, "잘못된 ID")
        return i

    # 초안
    def save_draft(self, study, name, patch, did=None):
        did = self.check_id(did) if did else uuid.uuid4().hex[:12]
        path = self.drafts / f"{did}.json"
        old = _read_json(path) if path.exists() else {}
        d = {"id": did, "study": study, "name": name, "patch": patch,
             "created": old.get("created", _now()), "updated": _now()}
        _write_json(path, d)
        return d

    def get_draft(self, did):
        p = self.drafts / f"{self.check_id(did)}.json"
        if not p.exists():
            raise ApiError(404, "초안이 없습니다")
        return _read_json(p)

    def list_drafts(self, study=None):
        out = []
        for p in sorted(self.drafts.glob("*.json")):
            d = _read_json(p)
            if study is None or d["study"] == study:
                out.append({k: d[k] for k in ("id", "study", "name", "created", "updated")})
        return sorted(out, key=lambda d: d["updated"], reverse=True)

    def delete_draft(self, did):
        p = self.drafts / f"{self.check_id(did)}.json"
        if p.exists():
            p.unlink()

    # 실행
    def run_dir(self, rid):
        return self.runs / self.check_id(rid)

    def status(self, rid):
        p = self.run_dir(rid) / "status.json"
        if not p.exists():
            raise ApiError(404, "실행 기록이 없습니다")
        return _read_json(p)

    def set_status(self, rid, **kw):
        with self.lock:
            st = self.status(rid)
            st.update(kw)
            _write_json(self.run_dir(rid) / "status.json", st)
            return st

    def list_runs(self):
        out = []
        for d in self.runs.iterdir():
            if d.is_dir() and ID_RE.match(d.name) and (d / "status.json").exists():
                out.append(_read_json(d / "status.json"))
        return sorted(out, key=lambda s: s["created"], reverse=True)


# ------------------------------------------------------------------ 백그라운드 실행

class Runner:
    def __init__(self, store: Store, workers: int):
        self.store, self.workers = store, workers
        self.q = queue.Queue()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="compare-runner")

    def start(self):
        # 서버 재시작: 대기·실행 중이던 기록을 다시 큐에 넣는다(같은 시드라 결과가 같다).
        for st in sorted(self.store.list_runs(), key=lambda s: s["created"]):
            if st["status"] in ("queued", "running"):
                note = "서버 재시작 후 다시 대기" if st["status"] == "running" else st.get("note")
                self.store.set_status(st["id"], status="queued", note=note)
                self.q.put(st["id"])
        self.thread.start()

    def submit(self, rid):
        self.q.put(rid)

    def _loop(self):
        while True:
            rid = self.q.get()
            try:
                self._run(rid)
            except Exception:                                    # 기록 자체가 깨진 경우
                traceback.print_exc()

    def _run(self, rid):
        d = self.store.run_dir(rid)
        req = _read_json(d / "request.json")
        self.store.set_status(rid, status="running", started=_now(), error=None)
        t0 = time.time()
        try:
            spec = load_spec(d / "spec.json")
            out, packs = run_compare(spec, req["runs"], req["seeds"], req["cohorts"], self.workers, req["modes"])
            doc = compare_document(spec, out, packs, "web compare", ["web", "compare", rid])
            _write_json(d / "result.json", doc)
            (d / "report.txt").write_text(format_compare(out), encoding="utf-8")
            acc = out.get("acceptance") or {}
            self.store.set_status(rid, status="done", finished=_now(), seconds=round(time.time() - t0, 1),
                                  verdicts={k: v["verdict"] for k, v in (acc.get("candidates") or {}).items()},
                                  complete=acc.get("complete"))
        except Exception as e:                                   # 엔진 오류는 실패 상태로 남긴다
            self.store.set_status(rid, status="failed", finished=_now(), seconds=round(time.time() - t0, 1),
                                  error=str(e), errors=parse_errors(e) if isinstance(e, PackError) else None)


# ------------------------------------------------------------------ 앱

def _purpose(req, study):
    reasons = []
    if req["runs"] < REPRESENTATIVE["runs"]:
        reasons.append(f"표본 {req['runs']}명 < {REPRESENTATIVE['runs']}명")
    if len(req["seeds"]) < REPRESENTATIVE["seeds"]:
        reasons.append(f"시드 {len(req['seeds'])}개 < {REPRESENTATIVE['seeds']}개")
    if set(req["cohorts"]) != set(study["cohorts"]):
        reasons.append("코호트 일부만")
    if set(req["modes"]) != set(MODES):
        reasons.append("모드 일부만")
    return ({"kind": "quick", "label": "빠른 확인용", "reasons": reasons} if reasons
            else {"kind": "representative", "label": "대표 표본", "reasons": []})


class App:
    def __init__(self, data_dir, workers=1):
        self.studies = Studies()
        self.store = Store(data_dir)
        self.runner = Runner(self.store, workers)
        self._docs = {}
        self._doc_lock = threading.Lock()
        # 응답에서 서버 절대 경로를 지운다(저장소 안 → 상대 경로, 데이터 폴더 → webdata/…).
        self._scrub = [(str(self.store.root.resolve()) + os.sep, "webdata/"), (str(ROOT.resolve()) + os.sep, "")]

    def scrub(self, body: bytes) -> bytes:
        for a, b in self._scrub:
            body = body.replace(a.encode("utf-8"), b.encode("utf-8"))
        return body

    # 결과 문서 -----------------------------------------------------
    def _doc_path(self, rid):
        if rid.startswith("example:"):
            sid = rid.split(":", 1)[1]
            if sid not in STUDIES:
                raise ApiError(404, "예시 결과가 없습니다")
            return ROOT / STUDIES[sid]["example"], {"source": "example", "study": sid,
                                                   "title": f"저장된 대표 결과: {STUDIES[sid]['label']}"}
        if rid.startswith("run:"):
            run = rid.split(":", 1)[1]
            st = self.store.status(run)
            if st["status"] != "done":
                raise ApiError(409, f"실행이 완료되지 않았습니다({st['status']})")
            return self.store.run_dir(run) / "result.json", {"source": "run", "study": st["study"], "run": st,
                                                             "title": st.get("title")}
        raise ApiError(404, "알 수 없는 결과")

    def doc(self, rid):
        path, info = self._doc_path(rid)
        if not path.exists():
            raise ApiError(404, "결과 파일이 없습니다")
        key = (str(path), path.stat().st_mtime)
        with self._doc_lock:
            if key not in self._docs:
                if len(self._docs) > 6:
                    self._docs.clear()
                self._docs[key] = _read_json(path)
            return self._docs[key], info

    def result_view(self, rid):
        doc, info = self.doc(rid)
        out = {k: v for k, v in doc.items() if k != "metadata"}
        meta = {k: v for k, v in doc["metadata"].items() if k not in ("packs", "pack")}
        meta["packs"] = {k: {"sha256": v["sha256"], "version": v["version"]} for k, v in doc["metadata"]["packs"].items()}
        out["metadata"] = meta
        n = doc["runs_per_seed"] * len(doc["seeds"])
        req = {"runs": doc["runs_per_seed"], "seeds": doc["seeds"], "cohorts": doc["cohorts"], "modes": doc["modes"]}
        out["web"] = {**info, "purpose": _purpose(req, self.studies.summary(info["study"])), "samples_per_cell": n,
                      "pack": pack_info(doc["metadata"]["packs"][doc["baseline"]]["snapshot"]),
                      "goal_defs": {g: {k: d.get(k) for k in ("target", "required_investments", "compare_key", "basis")}
                                    for g, d in doc["metadata"]["packs"][doc["baseline"]]["snapshot"]["goals"].items()}}
        return out

    def result_policy(self, rid, cand):
        doc, _ = self.doc(rid)
        packs = doc["metadata"]["packs"]
        if cand not in packs:
            raise ApiError(404, f"후보가 없습니다: {cand}")
        base = packs[doc["baseline"]]["snapshot"]
        return policy_rows(packs[cand]["snapshot"], None if cand == doc["baseline"] else base)

    def list_results(self):
        out = []
        for sid, s in STUDIES.items():
            if (ROOT / s["example"]).exists():
                out.append({"id": f"example:{sid}", "study": sid, "title": f"저장된 대표 결과: {s['label']}",
                            "kind": "example"})
        for st in self.store.list_runs():
            if st["status"] == "done":
                out.append({"id": f"run:{st['id']}", "study": st["study"], "title": st.get("title"), "kind": "run",
                            "created": st["created"], "purpose": st.get("purpose")})
        return out

    # 설계·검증 -----------------------------------------------------
    def candidate_from_body(self, b):
        sid = b.get("study")
        st = self.studies.get(sid)
        pack = b.get("pack")
        if not isinstance(pack, dict):
            raise ApiError(400, "pack: JSON 객체가 필요합니다")
        return sid, st, make_patch(st["baseline_pack"], pack)

    def validate(self, b):
        sid, st, patch = self.candidate_from_body(b)
        try:
            p = self.studies.load_candidate(sid, patch)
        except PackError as e:
            return {"ok": False, "errors": parse_errors(e), "warnings": [], "patch": patch}
        return {"ok": True, "errors": [], "warnings": [{"message": w, "paths": []} for w in supply_check(p)[1]],
                "patch": patch}

    def policy(self, b):
        sid, st, patch = self.candidate_from_body(b)
        # 검증에 실패한 초안이라도 지급표는 보여 준다(지급처 없음 행 포함). 구조가 깨져 표를 못 만들면 오류.
        cand = merge_patch(st["baseline_pack"], patch)
        try:
            return policy_rows(cand, st["baseline_pack"])
        except Exception as e:
            raise ApiError(400, f"지급표를 만들 수 없습니다: {e}") from None

    def grid(self, b):
        sid = b.get("study")
        st = self.studies.get(sid)
        bp = st["baseline_pack"]
        inv, ccur, rule, gcur = b.get("investment"), b.get("cost_currency"), b.get("rule"), b.get("grant_currency")
        if inv not in bp["investments"] or ccur not in bp["currencies"]:
            raise ApiError(400, "비용: 기준안에 있는 투자와 재화를 고르세요")
        if rule not in bp["reward_rules"] or gcur not in bp["currencies"]:
            raise ApiError(400, "지급: 기준안에 있는 지급 규칙과 재화를 고르세요")
        r = bp["reward_rules"][rule]
        if "sequence" in r:
            raise ApiError(400, "순서별 지급 규칙은 회당 수량 격자를 만들 수 없습니다")

        def vals(x, name):
            if not isinstance(x, list) or not 1 <= len(x) <= 6:
                raise ApiError(400, f"{name}: 값 1~6개")
            if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 999 for v in x):
                raise ApiError(400, f"{name}: 0~999 정수")
            return list(dict.fromkeys(x))

        cv, gv = vals(b.get("cost_values"), "비용 값"), vals(b.get("grant_values"), "지급 값")
        base_c = bp["investments"][inv].get("cost", {}).get(ccur)
        base_g = r.get("grant", {}).get(gcur)
        cname, gname = bp["currencies"][ccur]["name"], bp["currencies"][gcur]["name"]
        content = bp["contents"][r["content"]]["name"]
        out = []
        for c in cv:
            for g in gv:
                patch = {}
                if c != base_c:
                    patch["investments"] = {inv: {"cost": {ccur: c}}}
                if g != base_g:
                    patch["reward_rules"] = {rule: {"grant": {gcur: g}}}
                out.append({"key": f"c{c}_s{g}", "label": f"{cname} 비용 {c} · {content} 성공당 {gname} {g}",
                            "patch": patch, "same_as_baseline": not patch})
        return {"candidates": out}

    # 실행 ----------------------------------------------------------
    def create_run(self, b):
        sid = b.get("study")
        st = self.studies.get(sid)
        summ = self.studies.summary(sid)
        spec0, bp = st["spec"], st["baseline_pack"]
        cands = b.get("candidates")
        if not isinstance(cands, list) or not 1 <= len(cands) <= MAX_CANDIDATES:
            raise ApiError(400, f"후보는 1~{MAX_CANDIDATES}개")
        keys = [c.get("key") for c in cands]
        if any(not isinstance(k, str) or not KEY_RE.match(k) for k in keys) or len(set(keys)) != len(keys):
            raise ApiError(400, "후보 키: 영문·숫자·밑줄 1~24자, 서로 달라야 합니다")
        baseline = b.get("baseline")
        if baseline not in keys:
            raise ApiError(400, "기준 후보가 후보 목록에 없습니다")
        cohorts = b.get("cohorts")
        if not isinstance(cohorts, list) or not cohorts or any(c not in bp["cohorts"] for c in cohorts):
            raise ApiError(400, "코호트를 하나 이상 고르세요")
        modes = b.get("modes")
        if not isinstance(modes, list) or not modes or any(m not in MODES for m in modes):
            raise ApiError(400, "모드를 하나 이상 고르세요")
        runs = b.get("runs")
        if isinstance(runs, bool) or not isinstance(runs, int) or not RUNS_RANGE[0] <= runs <= RUNS_RANGE[1]:
            raise ApiError(400, f"표본(시드당 인원): {RUNS_RANGE[0]}~{RUNS_RANGE[1]}")
        seeds = b.get("seeds")
        if (not isinstance(seeds, list) or not 1 <= len(seeds) <= MAX_SEEDS or len(set(seeds)) != len(seeds)
                or any(isinstance(s, bool) or not isinstance(s, int) or not 0 <= s < 2 ** 31 for s in seeds)):
            raise ApiError(400, f"시드: 서로 다른 정수 1~{MAX_SEEDS}개")
        etype = b.get("experiment_type") or summ["experiment_type"]
        if etype not in EXPERIMENT_TYPES:
            raise ApiError(400, "실험 종류가 올바르지 않습니다")
        bc = spec0["candidates"][spec0["baseline"]]
        cand_spec, errors, labels = {}, {}, {}
        for c in cands:
            label = c.get("label") or c["key"]
            if not isinstance(label, str) or len(label) > 80:
                raise ApiError(400, "후보 이름은 80자 이내")
            if c.get("draft"):
                d = self.store.get_draft(c["draft"])
                if d["study"] != sid:
                    raise ApiError(400, "다른 비교 기준의 초안입니다")
                patch = d["patch"]
            else:
                patch = c.get("patch") or {}
            if not isinstance(patch, dict):
                raise ApiError(400, "patch: JSON 객체")
            try:
                self.studies.load_candidate(sid, patch)
            except PackError as e:
                errors[c["key"]] = parse_errors(e)
            entry = {"label": label, "overlays": [str(ROOT / o) for o in bc.get("overlays", [])],
                     "sets": list(bc.get("sets", []))}
            if patch:
                entry["patch"] = patch
            cand_spec[c["key"]] = entry
            labels[c["key"]] = label
        if errors:
            raise ApiError(400, "후보 팩 검증 실패", candidate_errors=errors)
        base = dict(spec0["base"])
        base["overlays"] = [str(ROOT / o) for o in base.get("overlays", [])]
        if base.get("pack"):
            base["pack"] = str(ROOT / base["pack"])
        ref = copy.deepcopy(spec0.get("reference"))
        if ref:
            ref["overlays"] = [str(ROOT / o) for o in ref.get("overlays", [])]
        acc = {k: v for k, v in (spec0.get("acceptance") or {}).items() if k != "_path"} or None
        spec = {"id": f"{spec0['id']}_web", "label": b.get("title") or spec0.get("label"),
                "note": "웹 UI에서 만든 비교. 가상 데이터.", "experiment_type": etype, "base": base,
                "baseline": baseline, "candidates": cand_spec, "reference": ref, "settings": spec0["settings"],
                # 허용 기준이 요구하는 코호트(all)는 명세의 코호트 전체다. 실행 코호트를 줄이면 누락 검사로 유보된다.
                "cohorts": summ["cohorts"], "runs": runs, "seeds": seeds, "modes": summ["modes"],
                "focus_currencies": spec0.get("focus_currencies", []), "focus_contents": spec0.get("focus_contents", []),
                "acceptance": acc}
        if not ref:
            spec.pop("reference")
        # 실행 전 빠른 사전 검사: 목표·코호트 고정, 활동 호환, 허용 기준 입력
        rid = uuid.uuid4().hex[:12]
        d = self.store.run_dir(rid)
        _write_json(d / "spec.json", spec)
        try:
            ls = load_spec(d / "spec.json")
            packs = build_packs(ls)
            check_fixed(ls, packs)
            check_acceptance_inputs(ls, packs)
        except PackError as e:
            for f in d.iterdir():
                f.unlink()
            d.rmdir()
            raise ApiError(400, str(e), errors=parse_errors(e)) from None
        req = {"study": sid, "baseline": baseline, "cohorts": cohorts, "modes": [m for m in MODES if m in modes],
               "runs": runs, "seeds": seeds, "experiment_type": etype, "labels": labels}
        _write_json(d / "request.json", req)
        purpose = _purpose(req, summ)
        title = b.get("title") or f"{STUDIES[sid]['label']} · 후보 {len(cands)}개"
        status = {"id": rid, "study": sid, "title": str(title)[:100], "status": "queued", "created": _now(),
                  "started": None, "finished": None, "seconds": None, "error": None, "purpose": purpose,
                  "runs": runs, "seeds": seeds, "cohorts": cohorts, "modes": req["modes"], "labels": labels,
                  "baseline": baseline, "n_candidates": len(cands), "experiment_type": etype}
        _write_json(d / "status.json", status)
        self.runner.submit(rid)
        return status


# ------------------------------------------------------------------ HTTP

def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = "growthsim-web"

        def log_message(self, fmt, *args):
            if os.environ.get("GROWTHSIM_WEB_LOG"):
                super().log_message(fmt, *args)

        def _send(self, status, body: bytes, ctype, extra=None):
            body = app.scrub(body)
            if len(body) > 2048 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                body = gzip.compress(body, 5)
                extra = {**(extra or {}), "Content-Encoding": "gzip"}
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status=200):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _csv(self, rows, filename):
            body = ("﻿" + to_csv(rows)).encode("utf-8")      # 엑셀 한글 표시용 BOM
            self._send(200, body, "text/csv; charset=utf-8",
                       {"Content-Disposition": f"attachment; filename=\"{filename}\""})

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ApiError(413, "요청이 너무 큽니다")
            try:
                b = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                raise ApiError(400, "JSON 형식이 아닙니다") from None
            if not isinstance(b, dict):
                raise ApiError(400, "JSON 객체가 필요합니다")
            return b

        def _static(self, name):
            files = {p.name: p for p in STATIC.iterdir() if p.is_file()}
            if name not in files:
                raise ApiError(404, "없는 파일")
            ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                     ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}.get(files[name].suffix,
                                                                                    "application/octet-stream")
            self._send(200, files[name].read_bytes(), ctype)

        def _dispatch(self, method):
            u = urlparse(self.path)
            path, qs = u.path, parse_qs(u.query)
            try:
                if method == "GET":
                    if path in ("/", "/index.html"):
                        return self._static("index.html")
                    if path.startswith("/static/"):
                        return self._static(path[len("/static/"):])
                    if path == "/api/studies":
                        return self._json([app.studies.summary(s) for s in STUDIES])
                    m = re.fullmatch(r"/api/studies/(\w+)", path)
                    if m:
                        st = app.studies.get(m.group(1))
                        return self._json({**app.studies.summary(m.group(1)), "pack": st["baseline_pack"]})
                    if path == "/api/styles":
                        f = ROOT / STYLES_RESULT
                        if not f.exists():
                            raise ApiError(404, "두 스타일 비교 결과가 없습니다(results/styles_compare.json)")
                        return self._json(_read_json(f))
                    if path == "/api/results":
                        return self._json(app.list_results())
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)", path)
                    if m:
                        return self._json(app.result_view(m.group(1)))
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/policy", path)
                    if m:
                        cand = (qs.get("cand") or [""])[0]
                        rows = app.result_policy(m.group(1), cand)
                        if (qs.get("format") or ["json"])[0] == "csv":
                            return self._csv(rows, f"policy_{m.group(1).replace(':', '_')}_{cand}.csv")
                        return self._json({"columns": COLUMNS, "rows": rows})
                    if path == "/api/drafts":
                        return self._json(app.store.list_drafts((qs.get("study") or [None])[0]))
                    m = re.fullmatch(r"/api/drafts/(\w+)", path)
                    if m:
                        d = app.store.get_draft(m.group(1))
                        st = app.studies.get(d["study"])
                        return self._json({**d, "pack": merge_patch(st["baseline_pack"], d["patch"])})
                    if path == "/api/runs":
                        return self._json(app.store.list_runs())
                    m = re.fullmatch(r"/api/runs/(\w+)", path)
                    if m:
                        st = app.store.status(m.group(1))
                        req = app.store.run_dir(m.group(1)) / "spec.json"
                        spec = _read_json(req) if req.exists() else {}
                        st["changes"] = {k: c.get("patch") or {} for k, c in spec.get("candidates", {}).items()}
                        return self._json(st)
                    m = re.fullmatch(r"/api/runs/(\w+)/report\.txt", path)
                    if m:
                        p = app.store.run_dir(m.group(1)) / "report.txt"
                        if not p.exists():
                            raise ApiError(404, "보고서가 없습니다")
                        return self._send(200, p.read_bytes(), "text/plain; charset=utf-8",
                                          {"Content-Disposition": f"attachment; filename=\"report_{m.group(1)}.txt\""})
                    raise ApiError(404, "없는 주소")
                if method == "POST":
                    b = self._body()
                    if path == "/api/validate":
                        return self._json(app.validate(b))
                    if path == "/api/policy":
                        rows = app.policy(b)
                        if b.get("format") == "csv":
                            return self._csv(rows, f"policy_{b.get('study')}_draft.csv")
                        return self._json({"columns": COLUMNS, "rows": rows})
                    if path == "/api/drafts":
                        name = b.get("name")
                        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
                            raise ApiError(400, "초안 이름: 1~60자")
                        sid, st, patch = app.candidate_from_body(b)
                        v = app.validate(b)
                        d = app.store.save_draft(sid, name.strip(), patch, b.get("id"))
                        return self._json({**d, "validation": v})
                    if path == "/api/grid":
                        return self._json(app.grid(b))
                    if path == "/api/runs":
                        return self._json(app.create_run(b), 201)
                    raise ApiError(404, "없는 주소")
                if method == "DELETE":
                    m = re.fullmatch(r"/api/drafts/(\w+)", path)
                    if m:
                        app.store.delete_draft(m.group(1))
                        return self._json({"ok": True})
                    raise ApiError(404, "없는 주소")
            except ApiError as e:
                return self._json({"error": str(e), **e.extra}, e.status)
            except PackError as e:
                return self._json({"error": str(e), "errors": parse_errors(e)}, 400)
            except Exception as e:                                  # 내부 오류는 숨기지 않되 경로는 노출하지 않음
                traceback.print_exc()
                return self._json({"error": f"서버 오류: {type(e).__name__}"}, 500)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_DELETE(self):
            self._dispatch("DELETE")

    return H


def serve(host="127.0.0.1", port=8765, data_dir="webdata", workers=1):
    app = App(Path(data_dir), workers)
    app.runner.start()
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    print(f"성장·보상 분석 UI: http://{host if host != '0.0.0.0' else 'localhost'}:{port}/  (데이터 {Path(data_dir).resolve()})",
          flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
