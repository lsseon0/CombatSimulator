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
import hashlib
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import __version__, resources
from ..growth_batch import pack_sha256
from ..growth_compare import (EXPERIMENT_TYPES, acceptance_modes, METRICS, MODES, ROOT, _diff_paths, build_packs, check_acceptance_inputs,
                              check_fixed, compare_document, load_spec, run_compare, signature, Cancelled)
from ..pack import player_styles
from .review_api import EXPORT_COLUMNS as REVIEW_COLUMNS, ReviewAPI, ReviewError, to_csv as review_csv
from .policy_api import PolicyAPI
from .roadmap_api import RoadmapAPI
from .econ_api import EconAPI
from .enhance_api import EnhanceAPI
from .tempo_api import TempoAPI
from .srcpolicy_api import SourcePolicyAPI
from ..content_policy import PolicyError
from .review_api import change_list as review_change_list
from ..growth_compare_report import format_compare
from ..growth_table import COLUMNS, policy_rows, to_csv
from ..meta import git_info, source_sha256
from ..pack import PackError, describe, load_pack, make_patch, merge_patch, supply_check
from .. import payout as po
from .. import flow as fl
from . import graph as gr
from . import workbench as wb

STATIC = Path(__file__).resolve().parent / "static"
STUDIES = {
    # 기본(첫 항목): 마지막 등대(독립 가상 게임 데이터). 나머지는 기존 게임 데이터와 이전 결과 재현용으로 보존한다.
    "last_light": {"spec": "packs/compare/last_light_ah.json", "example": "results/last_light_ah.json",
                   "label": "마지막 등대 · 안개를 걷는 사람들(last_light): 4지역·12단계·5회차·캐릭터 12명",
                   "group": "default", "game": "last_light"},
    "campaign": {"spec": "packs/compare/vdf_campaign_options.json", "example": "results/campaign_vdf.json",
                 "label": "디파잉 페이트 스타일 캠페인(vdf_campaign): 액션·수평 성장·다회차", "group": "default"},
    "expedition": {"spec": "packs/compare/vdf_expedition_e1e2.json", "example": "results/expedition_e1e2.json",
                   "label": "침수 등대 원정 1차(vdf_expedition): 공용 지갑·지역 재료 · 개조 X1/X3 · E1/E2",
                   "group": "default"},
    "campaign_drop": {"spec": "packs/compare/vdf_campaign_drop_long.json", "example": "results/campaign_drop_long.json",
                      "label": "디파잉 페이트 스타일 캠페인: 장기 도전 제거(연결 실험·불일치 슬롯 확인)", "group": "default"},
    "campaign_training": {"spec": "packs/compare/vdf_campaign_training.json", "example": "results/campaign_training.json",
                          "label": "가상 시나리오: 2회차 선택 훈련 → 훈련 인장 → 동료 가로 액션(비용 × 지급 격자)",
                          "group": "default"},
    "campaign_seal": {"spec": "packs/compare/vdf_campaign_seal_source.json", "example": "results/campaign_seal_source.json",
                      "label": "가상 시나리오: 2회차 훈련 인장을 어디서 지급할까?(지급 정책 비교 A·B·C)",
                      "group": "default"},
    "vdf": {"spec": "packs/compare/vdf_solo_options.json", "example": "results/styles_vdf.json",
            "label": "[이전 결과 재현용] 디파잉 페이트 기본 팩(vdf_solo): 기본·제한·동료 전환", "group": "legacy"},
    "t3": {"spec": "packs/compare/t3_cost_supply.json", "example": "results/compare_t3.json",
           "label": "[이전 결과 재현용] T3 숙련: 균열 파편 비용 × 설원 추격 지급량", "group": "legacy"},
    "t1": {"spec": "packs/compare/t1_emblem_cost.json", "example": "results/compare_t1.json",
           "label": "[이전 결과 재현용] T1 숙련: 휘장 비용", "group": "legacy"},
    "mmo": {"spec": "packs/compare/vindictus_mmo_options.json", "example": "results/styles_mmo.json",
            "label": "[이전 결과 재현용] 마영전 비교 팩(vindictus_mmo): 확정·주간 상한·확률 옵션", "group": "legacy"},
}
EXAMPLE_FLOWS = ROOT / "packs" / "last_light_examples" / "flows"   # 읽기 전용 원본 흐름(편집하면 사용자 사본)
STYLES_RESULT = "results/styles_compare.json"          # 두 스타일 직접 비교(서버 고정 경로)
PLAYER_RESULTS = {"styles": "results/last_light_styles.json",        # 플레이 성향 비교(서버 고정 경로)
                  "policy_fix": "results/last_light_policy_fix.json"}  # 정책 수정 전후 A~H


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


# 새 성장 효과: 엔진이 실제로 계산하는 것만 받는다(지원하지 않는 효과를 소비만 하는 성장으로 바꾸지 않는다)
GROWTH_KINDS = {"consume": "소비만", "stat": "능력치 상승", "learn": "기술 습득", "variant": "기술 변형(같은 묶음에서 하나만 장착)"}
GROWTH_UNSUPPORTED = {"unlock": "기능 해금 효과는 엔진이 아직 계산하지 않습니다(해금 조건은 다른 성장의 선행으로 표현하세요)",
                      "repeat": "반복 구매는 엔진이 아직 계산하지 않습니다(한 번 구매만 지원)"}


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _attach(name):
    """한글 파일 이름 내려받기 머리글(RFC 5987). ASCII 이름은 대체용."""
    from urllib.parse import quote
    ascii_name = re.sub(r"[^A-Za-z0-9_.\-]+", "_", name).strip("_") or "download.xlsx"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


def _write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


PATH_RE = (r"\b(?:currencies|investments|reward_rules|claims|goals|contents|policies|items|validation|profiles|cohorts|"
           r"combat|observation|reward_plans|milestones|actions|builds|actors|party|campaign|regions|levels|stats|"
           r"opportunity_types|gear|slots)(?:\.|\[)[^\s:()]+")


def engine_id():
    """엔진 식별자: 패키지 버전 + 소스 해시 + 커밋. 결과·실행 기록에 같이 남긴다."""
    g = git_info()
    return {"package_version": __version__, "source_sha256": source_sha256(), "commit": g.get("commit"),
            "dirty": g.get("dirty")}


def parse_errors(exc: Exception):
    """PackError 문구를 줄 단위 오류로 나누고, 각 줄에서 팩 경로(입력 위치)를 뽑는다."""
    lines = [l.strip() for l in str(exc).splitlines()]
    if lines and lines[0].startswith("팩 검증 실패"):
        lines = lines[1:]
    out = []
    for l in lines:
        if not l:
            continue
        paths = re.findall(PATH_RE, l)
        out.append({"message": l, "paths": [p.rstrip(".,") for p in paths]})
    return out


def _leaf_paths(patch, prefix=""):
    if isinstance(patch, dict) and patch:
        out = []
        for k, v in patch.items():
            out += _leaf_paths(v, f"{prefix}{k}.")
        return out
    return [prefix.rstrip(".")] if prefix else []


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
        # 기준 후보에 패치가 있으면(신규 기능 도입안이 기준인 명세) 그 위에 초안 패치를 얹는다
        patches = [x for x in (bc.get("patch"), patch) if x]
        return load_pack(ROOT / p if p else None, [ROOT / o for o in base.get("overlays", []) + bc.get("overlays", [])],
                         base.get("sets", []) + bc.get("sets", []), allow, patches)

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
        self.payouts = self.root / "payout"                     # 지급 정책 비교(기준안·후보·실행·결정 기록)
        self.drafts.mkdir(parents=True, exist_ok=True)
        self.runs.mkdir(parents=True, exist_ok=True)
        self.payouts.mkdir(parents=True, exist_ok=True)
        self.flows = self.root / "flows"                        # 재화 흐름 편집기 문서(flow/1)
        self.flows.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    # 재화 흐름 문서. 저장소에 든 예시(EXAMPLE_FLOWS)는 읽기 전용 원본이다: 같은 ID의 사용자 파일이 있으면 그것을 쓰고,
    # 원본 ID로 저장하면 사용자 사본(새 ID)을 만든다. 사용자 webdata는 덮어쓰거나 배포하지 않는다.
    def _example_flow(self, fid):
        p = EXAMPLE_FLOWS / f"{fid}.json"
        if not p.exists():
            return None
        r = _read_json(p)
        return {**r, "readonly": True, "example": True}

    def save_flow(self, doc, fid=None):
        d = fl.normalize(doc)
        copied = None
        if fid:
            self.check_id(fid)
            if not (self.flows / f"{fid}.json").exists() and self._example_flow(fid):
                copied, fid = fid, None
        fid = fid or uuid.uuid4().hex[:12]
        path = self.flows / f"{fid}.json"
        old = _read_json(path) if path.exists() else {}
        rec = {"id": fid, "name": d["name"], "doc": d, "created": old.get("created", _now()), "updated": _now()}
        if copied or old.get("copied_from"):
            rec["copied_from"] = copied or old.get("copied_from")
        _write_json(path, rec)
        return rec

    def get_flow(self, fid):
        p = self.flows / f"{self.check_id(fid)}.json"
        if p.exists():
            return _read_json(p)
        ex = self._example_flow(fid)
        if ex:
            return ex
        raise ApiError(404, "흐름 문서가 없습니다")

    def list_flows(self, examples=True):
        out, mine = [], set()
        for p in self.flows.glob("*.json"):
            r = _read_json(p)
            d = r.get("doc") or {}
            mine.add(r["id"])
            out.append({"id": r["id"], "name": r["name"], "updated": r["updated"], "items": len(d.get("items") or []),
                        "contents": len(d.get("contents") or []), "links": len(d.get("links") or []),
                        "copied_from": r.get("copied_from")})
        out.sort(key=lambda r: r["updated"], reverse=True)
        ex = []
        for p in sorted(EXAMPLE_FLOWS.glob("*.json")) if EXAMPLE_FLOWS.exists() and examples else []:
            r = _read_json(p)
            if r["id"] in mine:
                continue
            d = r.get("doc") or {}
            ex.append({"id": r["id"], "name": r["name"], "updated": r["updated"], "items": len(d.get("items") or []),
                       "contents": len(d.get("contents") or []), "links": len(d.get("links") or []),
                       "readonly": True, "example": True})
        return out + ex

    def delete_flow(self, fid):
        p = self.flows / f"{self.check_id(fid)}.json"
        if p.exists():
            p.unlink()

    @staticmethod
    def check_id(i):
        if not isinstance(i, str) or not ID_RE.match(i):
            raise ApiError(404, "잘못된 ID")
        return i

    # 초안
    def save_draft(self, study, name, patch, did=None, base=None, project=None, layout=None, extra=None, origin=None):
        """초안 = 프로젝트. base: 복제할 때의 기준 팩 리비전(팩 ID·버전·해시). 이전 초안(base 없음)도 그대로 연다."""
        did = self.check_id(did) if did else uuid.uuid4().hex[:12]
        path = self.drafts / f"{did}.json"
        old = _read_json(path) if path.exists() else {}
        if old and old.get("study") != study:
            raise ApiError(400, "다른 비교 기준의 초안입니다")
        d = {"id": did, "study": study, "name": name, "patch": patch,
             "project": project or old.get("project") or name, "base": old.get("base") or base,
             "created": old.get("created", _now()), "updated": _now()}
        # 그래프 편집기: 노드 위치·편집기 설정은 팩 밖(초안)에만 둔다 → 같은 시드면 실행 결과가 같다
        lay = layout if layout is not None else old.get("layout")
        if lay:
            d["layout"] = lay
        ex = extra if extra is not None else old.get("editor")
        if ex:
            d["editor"] = ex
        og = origin if origin is not None else old.get("origin")
        if og:
            d["origin"] = og                          # 어느 실행·후보에서 복제했는지(검토 → 새 성장)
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
                out.append({**{k: d[k] for k in ("id", "study", "name", "created", "updated")},
                            "project": d.get("project") or d["name"], "base": d.get("base"),
                            "changes": len(_leaf_paths(d["patch"])), "origin": d.get("origin")})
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


def load_run_spec(d: Path):
    """실행 폴더의 명세. 스냅숏 팩(base_pack.json 등 상대 이름)은 그 실행 폴더 안 파일로 푼다."""
    spec = load_spec(d / "spec.json")
    for part in (spec["base"], spec.get("reference") or {}):
        p = part.get("pack")
        if p and not os.path.isabs(p) and "/" not in p and (d / p).exists():
            part["pack"] = str(d / p)
    return spec


# ------------------------------------------------------------------ 백그라운드 실행

class Runner:
    def __init__(self, store: Store, workers: int):
        self.store, self.workers = store, workers
        self.q = queue.Queue()
        self.cancel = set()                    # 취소 요청된 실행 ID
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

    def request_cancel(self, rid):
        st = self.store.status(rid)
        if st["status"] == "queued":
            self.store.set_status(rid, status="cancelled", finished=_now(), note="실행 전에 취소")
        elif st["status"] == "running":
            self.cancel.add(rid)
            self.store.set_status(rid, cancel_requested=True)
        else:
            raise ApiError(409, f"취소할 수 없는 상태입니다({st['status']})")
        return self.store.status(rid)

    def _loop(self):
        while True:
            rid = self.q.get()
            try:
                if self.store.status(rid)["status"] == "cancelled":
                    continue
                self._run(rid)
            except Exception:                                    # 기록 자체가 깨진 경우
                traceback.print_exc()

    def _run(self, rid):
        d = self.store.run_dir(rid)
        req = _read_json(d / "request.json")
        self.store.set_status(rid, status="running", started=_now(), error=None)
        t0 = time.time()
        last = [0.0]

        def progress(done, total):
            if rid in self.cancel:
                return False
            if time.time() - last[0] > 0.7 or done == total:
                last[0] = time.time()
                self.store.set_status(rid, progress={"done": done, "total": total,
                                                     "pct": round(100 * done / max(1, total))})
            return True
        try:
            spec = load_run_spec(d)
            out, packs = run_compare(spec, req["runs"], req["seeds"], req["cohorts"], self.workers, req["modes"],
                                     records=bool(req.get("records")), progress=progress)
            recs = out.pop("records", None)
            if recs is not None:
                # 표본별 검토 기록(원장·성장 시각): 기준만 바꿀 때 이 기록으로 다시 판정한다
                with gzip.open(d / "records.json.gz", "wt", encoding="utf-8") as f:
                    json.dump({"schema": "review-records/1", "records": recs}, f, ensure_ascii=False,
                              separators=(",", ":"))
            doc = compare_document(spec, out, packs, "web compare", ["web", "compare", rid])
            _write_json(d / "result.json", doc)
            (d / "report.txt").write_text(format_compare(out), encoding="utf-8")
            acc = out.get("acceptance") or {}
            self.store.set_status(rid, status="done", finished=_now(), seconds=round(time.time() - t0, 1),
                                  verdicts={k: v["verdict"] for k, v in (acc.get("candidates") or {}).items()},
                                  complete=acc.get("complete"))
        except Cancelled:
            self.cancel.discard(rid)
            self.store.set_status(rid, status="cancelled", finished=_now(), seconds=round(time.time() - t0, 1),
                                  note="사용자가 실행 중에 취소")
        except Exception as e:                                   # 엔진 오류는 실패 상태로 남긴다
            self.store.set_status(rid, status="failed", finished=_now(), seconds=round(time.time() - t0, 1),
                                  error=str(e), errors=parse_errors(e) if isinstance(e, PackError) else None)


# ------------------------------------------------------------------ 앱

RUN_EXTRA_FILES = ("content_policy.json",)


def _purpose(req, study):
    reasons = []
    if req["runs"] < REPRESENTATIVE["runs"]:
        reasons.append(f"표본 {req['runs']}명 < {REPRESENTATIVE['runs']}명")
    if len(req["seeds"]) < REPRESENTATIVE["seeds"]:
        reasons.append(f"시드 {len(req['seeds'])}개 < {REPRESENTATIVE['seeds']}개")
    if set(req["cohorts"]) != set(study["cohorts"]):
        reasons.append("코호트 일부만")
    # 콘텐츠·해금이 바뀌는 연결 실험은 판정 모드가 연결뿐이라 연결만 돌려도 대표 표본이다
    need = {"linked"} if req.get("experiment_type") == "linked_unlock" else set(MODES)
    if not need <= set(req["modes"]):
        reasons.append("모드 일부만")
    return ({"kind": "quick", "label": "빠른 확인용", "reasons": reasons} if reasons
            else {"kind": "representative", "label": "대표 표본", "reasons": []})


# 45차: 이전 화면(흐름 편집·플레이 실험·검토·지급 비교·로드맵 실행 등)은 「이전 자료 열기」에서 읽기·내보내기만 한다.
# 기본 서버는 아래 허용 목록 밖의 쓰기(POST·DELETE)를 410으로 막는다(D06). --legacy(호환 모드)로 띄울 때만 예전 쓰기를 연다.
WRITE_ALLOW = ("/api/econ/", "/api/srcpolicy/", "/api/tempo/", "/api/enhance/")
WRITE_ALLOW_EXACT = ("/api/roadmap/upload", "/api/roadmap/cancel")


def legacy_write_blocked(app, method, path):
    if method not in ("POST", "DELETE") or getattr(app, "legacy", True):
        return False
    return not (path.startswith(WRITE_ALLOW) or path in WRITE_ALLOW_EXACT)


class App:
    fixtures = True                   # 51차: 마영전이 아닌 가상 게임 예시를 목록에 넣을지. 단위 시험은 그대로 쓰고 제품 serve()는 False(--fixtures면 True)
    legacy = True                     # App()을 바로 쓰는 단위 시험은 예전 API를 그대로 시험한다. 제품 serve()는 False

    def __init__(self, data_dir, workers=1):
        self.studies = Studies()
        self.store = Store(data_dir)
        self.runner = Runner(self.store, workers)
        self.review = ReviewAPI(self, _now)
        self.srcpolicy = SourcePolicyAPI(self, _now)              # 45차 원본 보상 정책(웹 판·엑셀 받기·엑셀 반영)
        self.cpolicy = PolicyAPI(self, _now)                       # 콘텐츠 보상 정책(정책 문서·수량 계획·공유)
        self.roadmap = RoadmapAPI(self, _now, workers=None if workers > 1 else 1)   # 39차 엑셀 원본·성장 로드맵
        self.econ = EconAPI(self, workers=None if workers > 1 else 1)               # 41차 경제 실험(경우의 수)
        self.tempo = TempoAPI(self, workers=None if workers > 1 else 1)             # 48차 첫 회차 성장 템포(본 실행·재평가)
        self.enhance = EnhanceAPI(self, _now)                                       # 53차 강화 설계(단계 계산·저장·경로 적용·시도 원장)
        self._docs = {}
        self._doc_lock = threading.Lock()
        # 응답에서 서버 절대 경로를 지운다(저장소 안 → 상대 경로, 데이터 폴더 → webdata/…).
        self._scrub = [(str(self.store.root.resolve()) + os.sep, "webdata/"), (str(ROOT.resolve()) + os.sep, "")]

    def health(self):
        """원클릭 실행기가 「이 폴더의 시뮬레이터가 이미 떠 있는지」·「같은 코드로 떠 있는지」 확인하는 데 쓴다(경로는 해시로만).
        code는 서버가 시작할 때 읽은 파이썬 코드의 해시다. pull 뒤에 예전 서버가 남아 있으면 디스크의 코드와 달라진다."""
        return {"app": "growthsim", "version": __version__, "instance": instance_id(self.store.root), "pid": os.getpid(),
                "code": SERVER_CODE, "busy": bool(self.active_jobs())}

    def active_jobs(self):
        """45차 공통 실행 상태: 이전 실행 저장소(대기·실행)·경제 실험·성장 로드맵 계산 중인 작업 전부.
        실행기 자동 업데이트·종료 확인이 이 값을 본다(경제 실험이 도는 동안 busy가 False이던 결함)."""
        q = self.queue_info()
        out = [{"kind": "run", "id": r, "state": "running"} for r in q["running"]]
        out += [{"kind": "run", "id": r, "state": "queued"} for r in q["queued"]]
        out += [{"kind": "econ", "id": j.id, "state": j.state} for j in list(self.econ.jobs.values())
                if j.state == "running"]
        out += [{"kind": "tempo", "id": j.id, "state": j.state} for j in list(self.tempo.jobs.values())
                if j.state in ("queued", "running")]
        out += [{"kind": "roadmap", "id": j.id, "state": j.state} for j in list(self.roadmap.jobs.values())
                if j.state == "running"]
        return out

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

    def result_view(self, rid, part="full"):
        """결과 보기. part=summary면 칸마다 요약(달성률·판정·재화 요약)만 보내고 상세는 cell()로 따로 받는다."""
        doc, info = self.doc(rid)
        out = {k: v for k, v in doc.items() if k not in ("metadata", "results")}
        out["results"] = doc["results"] if part != "summary" else {
            m: {key: _slim(agg) for key, agg in cells.items()} for m, cells in doc["results"].items()}
        meta = {k: v for k, v in doc["metadata"].items() if k not in ("packs", "pack")}
        meta["packs"] = {k: {"sha256": v["sha256"], "version": v["version"]} for k, v in doc["metadata"]["packs"].items()}
        out["metadata"] = meta
        n = doc["runs_per_seed"] * len(doc["seeds"])
        req = {"runs": doc["runs_per_seed"], "seeds": doc["seeds"], "cohorts": doc["cohorts"], "modes": doc["modes"],
               "experiment_type": doc.get("experiment_type")}
        snaps = {k: v["snapshot"] for k, v in doc["metadata"]["packs"].items()}
        base_snap = snaps[doc["baseline"]]
        ents = {}
        for coll in ("goals", "currencies", "contents", "investments"):
            e = {}
            for k, p in snaps.items():
                for i, d in p.get(coll, {}).items():
                    e.setdefault(i, {"name": d.get("name", i), "in": []})["in"].append(k)
            ents[coll] = e
        goal_defs = {}
        for k, p in snaps.items():
            for g, d in p["goals"].items():
                goal_defs.setdefault(g, {kk: d.get(kk) for kk in ("name", "target", "required_investments", "compare_key",
                                                                  "basis", "cycle", "actor", "deadline", "scope",
                                                                  "population", "purpose")})
        for g, d in goal_defs.items():
            p = next(snaps[k] for k in snaps if g in snaps[k]["goals"])
            d["actor_name"] = (p.get("actors") or {}).get(d.get("actor") or (p["policies"]["defaults"].get(
                "evaluation_actor") or ""), {}).get("name")
            d["required_names"] = [p["investments"][i]["name"] for i in d["required_investments"] if i in p["investments"]]
            t = d["target"]
            d["target_text"] = ([describe(c, p) for c in t["all"]] if t.get("type") == "conditions" else None)
        out["web"] = {**info, "purpose": _purpose(req, self.studies.summary(info["study"])), "samples_per_cell": n,
                      "pack": pack_info(base_snap), "goal_defs": goal_defs, "entities": ents, "part": part,
                      "reference_goals": sorted(snaps["@reference"]["goals"]) if "@reference" in snaps else None,
                      "code": doc["metadata"].get("code"),
                      "created": (info.get("run") or {}).get("finished") or _commit_time((doc["metadata"].get("code")
                                                                                         or {}).get("commit"))}
        return out

    def result_policy(self, rid, cand):
        doc, _ = self.doc(rid)
        packs = doc["metadata"]["packs"]
        if cand not in packs:
            raise ApiError(404, f"후보가 없습니다: {cand}")
        base = packs[doc["baseline"]]["snapshot"]
        # 실행 당시 후보·기준 스냅숏에서 확장 열(목적·발동 조건·지급 범위·관련 목표 등)까지 계산한다(열 정의 WB_COLUMNS와 일치)
        return wb.policy_table(packs[cand]["snapshot"], None if cand == doc["baseline"] else base)

    def list_results(self):
        out = []
        for sid, s in STUDIES.items() if self.fixtures else ():
            if (ROOT / s["example"]).exists():
                out.append({"id": f"example:{sid}", "study": sid, "title": f"저장된 대표 결과: {s['label']}",
                            "kind": "example"})
        for st in self.store.list_runs():
            if st["status"] == "done":
                out.append({"id": f"run:{st['id']}", "study": st["study"], "title": st.get("title"), "kind": "run",
                            "created": st["created"], "purpose": st.get("purpose")})
        return out

    # 설계·검증 -----------------------------------------------------
    def base_revision(self, sid):
        bp = self.studies.get(sid)["baseline_pack"]
        return {"study": sid, "pack_id": bp["pack"]["id"], "version": bp["pack"]["version"], "sha256": pack_sha256(bp),
                "label": STUDIES[sid]["label"], "cloned": _now()}

    def candidate_from_body(self, b):
        sid = b.get("study")
        st = self.studies.get(sid)
        pack = b.get("pack")
        if not isinstance(pack, dict):
            raise ApiError(400, "pack: JSON 객체가 필요합니다")
        return sid, st, make_patch(st["baseline_pack"], pack)

    def validate(self, b):
        sid, st, patch = self.candidate_from_body(b)
        merged = merge_patch(st["baseline_pack"], patch)
        try:
            ln = wb.links(merged)
        except Exception:                                    # 구조가 깨진 초안: 연결 표시만 생략
            ln = None
        allow = [x for x in (b.get("allow_unsupplied") or []) if isinstance(x, str)][:20]
        try:
            p = self.studies.load_candidate(sid, patch, allow)
        except PackError as e:
            return {"ok": False, "errors": parse_errors(e), "warnings": [], "patch": patch, "links": ln,
                    "changes": _leaf_paths(patch)}
        warns = [{"message": w, "paths": re.findall(PATH_RE, w)} for w in supply_check(p)[1]]
        return {"ok": True, "errors": [], "warnings": warns + wb.issues(p, ln), "patch": patch, "links": ln,
                "changes": _leaf_paths(patch)}

    def policy(self, b):
        sid, st, patch = self.candidate_from_body(b)
        # 검증에 실패한 초안이라도 지급표는 보여 준다(지급처 없음 행 포함). 구조가 깨져 표를 못 만들면 오류.
        cand = merge_patch(st["baseline_pack"], patch)
        try:
            return wb.policy_table(cand, st["baseline_pack"])
        except Exception as e:
            raise ApiError(400, f"지급표를 만들 수 없습니다: {e}") from None

    def _draft_patch(self, sid, did):
        if not did:
            return {}
        d = self.store.get_draft(did)
        if d["study"] != sid:
            raise ApiError(400, "다른 비교 기준의 초안입니다")
        return d["patch"]

    def grid(self, b):
        """비용 × 지급 격자. 초안(draft)을 주면 초안 위에서 만든다: 초안에서 새로 만든 투자·지급 규칙도 대상이 된다.
        초안 값과 같은 칸이 도입 기준안(same_as_baseline)이다."""
        sid = b.get("study")
        st = self.studies.get(sid)
        base_patch = self._draft_patch(sid, b.get("draft"))
        bp = merge_patch(st["baseline_pack"], base_patch)
        inv, ccur, rule, gcur = b.get("investment"), b.get("cost_currency"), b.get("rule"), b.get("grant_currency")
        where = "초안" if base_patch else "기준안"
        if inv not in bp["investments"] or ccur not in bp["currencies"]:
            raise ApiError(400, f"비용: {where}에 있는 투자와 재화를 고르세요")
        if rule not in bp["reward_rules"] or gcur not in bp["currencies"]:
            raise ApiError(400, f"지급: {where}에 있는 지급 규칙과 재화를 고르세요")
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
        if len(cv) * len(gv) > MAX_CANDIDATES:
            raise ApiError(400, f"격자 칸 {len(cv) * len(gv)}개 > 후보 상한 {MAX_CANDIDATES}개")
        base_c = bp["investments"][inv].get("cost", {}).get(ccur)
        base_g = r.get("grant", {}).get(gcur)
        cname, gname = bp["currencies"][ccur]["name"], bp["currencies"][gcur]["name"]
        content = bp["contents"][r["content"]]["name"]
        out = []
        for c in cv:
            for g in gv:
                over = {}
                if c != base_c:
                    over["investments"] = {inv: {"cost": {ccur: c}}}
                if g != base_g:
                    over["reward_rules"] = {rule: {"grant": {gcur: g}}}
                patch = merge_patch(base_patch, over) if over else copy.deepcopy(base_patch)
                out.append({"key": f"c{c}_s{g}", "label": f"{cname} 비용 {c} · {content} 성공당 {gname} {g}",
                            "patch": patch, "same_as_baseline": not over, "cost": c, "grant": g})
        return {"candidates": out, "draft": b.get("draft"), "axes": {"cost": cv, "grant": gv},
                "baseline_values": {"cost": base_c, "grant": base_g},
                "new_goals": sorted(set(bp["goals"]) - set(st["baseline_pack"]["goals"]))}

    # 실행 ----------------------------------------------------------
    def _acceptance(self, acc):
        """브라우저에서 입력한 허용 기준(데이터). 지표·목표·코호트 검사는 엔진(check_acceptance_inputs)이 한다."""
        if acc is None:
            return None
        if not isinstance(acc, dict) or not isinstance(acc.get("rules"), list) or not 1 <= len(acc["rules"]) <= 20:
            raise ApiError(400, "허용 기준: 규칙 1~20개")
        modes = acc.get("modes") or ["linked"]
        if not isinstance(modes, list) or any(m not in MODES for m in modes):
            raise ApiError(400, "허용 기준 모드가 올바르지 않습니다")
        rules = []
        allowed = {"id", "label", "metric", "goal", "goals", "cohorts", "min", "max", "why", "currency", "content",
                   "from", "to", "among_achieved"}
        for i, r in enumerate(acc["rules"]):
            if not isinstance(r, dict) or set(r) - allowed:
                raise ApiError(400, f"허용 기준 rules[{i}]: 알 수 없는 항목 {sorted(set(r) - allowed) if isinstance(r, dict) else ''}")
            if r.get("metric") not in METRICS:
                raise ApiError(400, f"허용 기준 rules[{i}].metric: {', '.join(METRICS)} 중 하나")
            for k in ("min", "max"):
                if k in r and (isinstance(r[k], bool) or not isinstance(r[k], (int, float))):
                    raise ApiError(400, f"허용 기준 rules[{i}].{k}: 숫자")
            if "min" not in r and "max" not in r:
                raise ApiError(400, f"허용 기준 rules[{i}]: 최소 또는 최대가 필요합니다")
            rules.append({"id": str(r.get("id") or f"R{i + 1}")[:40], **{k: v for k, v in r.items() if k != "id"}})
        return {"id": str(acc.get("id") or "web")[:40], "note": str(acc.get("note") or "")[:300], "modes": modes,
                "rules": rules}

    def preview(self, b):
        """제출 전 요약: 후보·코호트·시드·모드·표본·총 실행량과 경고(실행하지 않음)."""
        return self._prepare(b, dry=True)

    def create_run(self, b, files=None):
        """files: 서버 안 호출(보상 정책 비교)만 쓰는 제출 기록 {이름: 객체}. 이름은 정해진 목록만(사용자 입력 경로 아님)."""
        return self._prepare(b, dry=False, files=files)

    def _prepare(self, b, dry, files=None):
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
        cand_spec, errors, labels, sources = {}, {}, {}, {}
        # 의도적 공급 부족 실험: 공급처가 없어도 되는 재화(ID 목록, 데이터로만 쓴다)
        allow = b.get("allow_unsupplied") or []
        if (not isinstance(allow, list) or len(allow) > 20
                or any(not isinstance(x, str) or not re.fullmatch(r"[A-Za-z0-9_.\-]{1,40}", x) for x in allow)):
            raise ApiError(400, "공급 부족 허용 재화: 재화 ID 목록")
        src_specs = {}

        def src_spec(rid):
            """다른 실행의 제출 명세(후보 패치·설정·플레이 성향). 그 실행과 같은 게임이어야 한다."""
            if not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{12}", rid):
                raise ApiError(400, "원래 실행 ID가 올바르지 않습니다")
            if rid not in src_specs:
                stt = self.store.status(rid)
                if stt.get("study") != sid:
                    raise ApiError(400, "다른 게임의 실행입니다")
                src_specs[rid] = json.loads((self.store.run_dir(rid) / "spec.json").read_text(encoding="utf-8"))
            return src_specs[rid]
        run_settings = None
        if b.get("settings_from_run"):                  # 원래 실행의 공통 설정(정책·성향 기본값)을 그대로
            run_settings = copy.deepcopy(src_spec(b["settings_from_run"]).get("settings"))
        for c in cands:
            label = c.get("label") or c["key"]
            fr = c.get("from_run")
            src_entry = None
            if fr is not None:
                if not isinstance(fr, dict) or not isinstance(fr.get("cand"), str):
                    raise ApiError(400, "from_run: {run, cand}")
                src_entry = (src_spec(fr.get("run")).get("candidates") or {}).get(fr["cand"])
                if src_entry is None:
                    raise ApiError(400, f"원래 실행에 없는 후보: {fr['cand']}")
            if not isinstance(label, str) or len(label) > 80:
                raise ApiError(400, "후보 이름은 80자 이내")
            if c.get("draft") and "patch" not in c:
                d = self.store.get_draft(c["draft"])
                if d["study"] != sid:
                    raise ApiError(400, "다른 비교 기준의 초안입니다")
                patch = copy.deepcopy(d["patch"])                # 제출 시점 내용으로 고정(이후 초안 편집과 무관)
                sources[c["key"]] = {"draft": d["id"], "draft_name": d["name"], "draft_updated": d["updated"]}
            elif src_entry is not None and "patch" not in c:   # 원래 실행의 그 후보 그대로(패치)
                patch = copy.deepcopy(src_entry.get("patch") or {})
                sources[c["key"]] = {"run": fr.get("run"), "cand": fr["cand"]}
            else:
                # 검증을 마친 고정 패치가 우선(초안 ID는 표시용 from_draft). 제출 사이에 초안이 바뀌어도 이 패치가 돈다.
                patch = c.get("patch") or {}
                fd = c.get("from_draft") or (c.get("draft") if isinstance(c.get("draft"), str) else None)
                sources[c["key"]] = {"draft": fd} if fd else {}
            if src_entry is not None:
                sources[c["key"]].update({"settings_from": {"run": fr.get("run"), "cand": fr["cand"]}})
            if not isinstance(patch, dict):
                raise ApiError(400, "patch: JSON 객체")
            try:
                self.studies.load_candidate(sid, patch, allow)
            except PackError as e:
                errors[c["key"]] = parse_errors(e)
            entry = {"label": label}
            if patch:
                entry["patch"] = patch
            if src_entry is not None and src_entry.get("settings"):   # 원래 후보의 설정(플레이 성향 포함)을 보존
                entry["settings"] = copy.deepcopy(src_entry["settings"])
            sty = c.get("style")
            if sty not in (None, "", "standard"):
                if sty not in player_styles(bp):
                    raise ApiError(400, f"없는 플레이 성향: {sty}")
                entry["settings"] = {**(entry.get("settings") or {}), "style": sty}
            cand_spec[c["key"]] = entry
            labels[c["key"]] = label
        if errors:
            raise ApiError(400, "후보 팩 검증 실패", candidate_errors=errors)
        acc = self._acceptance(b["acceptance"]) if "acceptance" in b else \
            ({k: v for k, v in (spec0.get("acceptance") or {}).items() if k != "_path"} or None)
        # 참조: 기준 후보가 기준 팩과 다르면(신규 기능 도입안) 기준 팩 = 미도입 참조. 공통 목표만 비교한다.
        base_has_patch = bool(cand_spec[baseline].get("patch"))
        ref = copy.deepcopy(spec0.get("reference"))
        ref_pack = st["reference_pack"] if ref else (bp if base_has_patch else None)
        if ref_pack is not None and not ref:
            ref = {"label": "미도입(기준 팩)"}
        spec = {"id": f"{spec0['id']}_web", "label": b.get("title") or spec0.get("label"),
                "note": "웹 UI에서 만든 비교. 가상 데이터. 팩은 제출 시점 스냅숏(base_pack.json·reference_pack.json).",
                "experiment_type": etype, "base": {"pack": "base_pack.json", "overlays": [], "sets": []},
                "baseline": baseline, "candidates": cand_spec, "settings": run_settings or spec0["settings"],
                # 허용 기준이 요구하는 코호트(all)는 명세의 코호트 전체다. 실행 코호트를 줄이면 누락 검사로 유보된다.
                "cohorts": summ["cohorts"], "runs": runs, "seeds": seeds, "modes": summ["modes"],
                "focus_currencies": spec0.get("focus_currencies", []),
                "focus_contents": list(dict.fromkeys(spec0.get("focus_contents", []) + list(b.get("focus_contents") or [])))[:8],
                "acceptance": acc}
        if allow:
            spec["allow_unsupplied"] = allow
        if b.get("quick"):
            spec["quick"] = True
        if ref:
            ref.pop("overlays", None)
            ref.pop("sets", None)
            ref["pack"] = "reference_pack.json"
            spec["reference"] = ref
        rid = uuid.uuid4().hex[:12]
        d = self.store.run_dir(rid)
        _write_json(d / "base_pack.json", bp)
        if ref:
            _write_json(d / "reference_pack.json", ref_pack)
        _write_json(d / "spec.json", spec)
        try:
            ls = load_run_spec(d)
            packs = build_packs(ls)
            warn_fixed, incompatible = check_fixed(ls, packs)
            check_acceptance_inputs(ls, packs)
        except PackError as e:
            shutil.rmtree(d, ignore_errors=True)
            raise ApiError(400, str(e), errors=parse_errors(e)) from None
        # 기대 해시(호출자가 검증한 팩)와 실제로 만든 팩이 다르면 0실행: 대기열·부분 산출물을 남기지 않는다
        mism = {}
        for c in cands:
            exp = c.get("expect_sha")
            if exp is not None:
                got = pack_sha256(packs[c["key"]][1])
                if not isinstance(exp, str) or got != exp:
                    mism[c["key"]] = {"expected": exp, "built": got}
        if mism:
            shutil.rmtree(d, ignore_errors=True)
            raise ApiError(409, "만든 게임 데이터가 검증한 데이터와 다릅니다. 실행하지 않았습니다.", mismatch=mism)
        req = {"study": sid, "baseline": baseline, "cohorts": cohorts, "modes": [m for m in MODES if m in modes],
               "runs": runs, "seeds": seeds, "experiment_type": etype, "labels": labels, "sources": sources,
               "records": b.get("records", True) is not False}
        purpose = _purpose(req, summ)
        new_goals = sorted(set(packs[baseline][1]["goals"]) - set(bp["goals"]))
        warnings = []
        if etype == "linked_unlock" and "fixed_activity" in req["modes"]:
            warnings.append("콘텐츠·해금 변경 실험: 판정은 연결 모드가 기본입니다. 동일 활동 재생은 불일치 슬롯 확인용입니다.")
        if etype == "exogenous_supply" and (incompatible or new_goals):
            warnings.append("콘텐츠·해금·목표가 바뀐 후보가 있습니다: 실험 종류를 「연결 실험」으로 바꾸세요.")
        if "fixed_activity" in req["modes"]:                     # 동일 활동 재생을 돌릴 때만 불일치 경고
            for k, why in incompatible.items():
                warnings.append(f"{labels.get(k, k)}: 동일 활동 재생과 맞지 않음 — {why}")
            warnings += warn_fixed
        if acc and set(acceptance_modes(acc)) - set(req["modes"]):
            warnings.append("허용 기준 모드 중 실행하지 않는 모드가 있어 판정이 보류됩니다.")
        if purpose["kind"] == "quick":
            warnings.append("빠른 확인용 표본: " + ", ".join(purpose["reasons"]) + " — 채택 판단에 쓰지 마세요.")
        n_cells = (len(cands) + (1 if ref else 0)) * len(cohorts) * len(req["modes"])
        summary = {"candidates": [{"key": k, "label": labels[k], "baseline": k == baseline,
                                   "changes": len(_leaf_paths(cand_spec[k].get("patch") or {}))} for k in keys],
                   "reference": ref.get("label") if ref else None, "cohorts": cohorts, "seeds": seeds,
                   "modes": req["modes"], "runs_per_seed": runs, "samples_per_cell": runs * len(seeds),
                   "cells": n_cells, "total_runs": n_cells * runs * len(seeds), "new_goals": new_goals,
                   "experiment_type": etype, "acceptance": acc, "warnings": warnings, "purpose": purpose,
                   "verdict_mode": "linked" if etype == "linked_unlock" else (acceptance_modes(acc) if acc else ["linked"])}
        if dry:
            shutil.rmtree(d, ignore_errors=True)
            return summary
        _write_json(d / "request.json", req)
        title = b.get("title") or f"{STUDIES[sid]['label']} · 후보 {len(cands)}개"
        status = {"id": rid, "study": sid, "title": str(title)[:100], "status": "queued", "created": _now(),
                  "started": None, "finished": None, "seconds": None, "error": None, "purpose": purpose,
                  "runs": runs, "seeds": seeds, "cohorts": cohorts, "modes": req["modes"], "labels": labels,
                  "baseline": baseline, "n_candidates": len(cands), "experiment_type": etype,
                  "engine": engine_id(), "base_pack": {"id": bp["pack"]["id"], "version": bp["pack"]["version"],
                                                       "sha256": pack_sha256(bp)},
                  "summary": summary, "snapshot": True, "records": req["records"],
                  "styles": {k: (e.get("settings") or {}).get("style") or "standard" for k, e in cand_spec.items()},
                  "sources": sources, "settings": spec["settings"],
                  "candidate_sha": {k: pack_sha256(packs[k][1]) for k in keys},
                  "horizon": {"max_sessions": bp["observation"].get("max_sessions"),
                              "min_minutes": bp["observation"].get("min_minutes")}}
        if isinstance(b.get("criteria"), dict):            # 실행할 때 보던 검토 기준 버전(판정은 언제든 다시 계산)
            status["criteria"] = {k: str(v)[:60] for k, v in b["criteria"].items() if k in ("id", "revision", "label")}
        if isinstance(b.get("example"), dict):             # 검토 화면의 예시 실행(사용자 변경안과 구분해 표시)
            status["example"] = {k: str(v)[:100] for k, v in b["example"].items() if k in ("preset", "label")}
        if isinstance(b.get("growth_check"), dict):              # 새 성장 실제 구매율 확인(원래 후보 ↔ 새 성장)
            gc = b["growth_check"]
            est = gc.get("estimate") if isinstance(gc.get("estimate"), dict) else {}
            status["growth_check"] = {
                "investment": str(gc.get("investment") or "")[:40], "base": str(gc.get("base") or baseline)[:40],
                "new": str(gc.get("new") or "NEW")[:40],
                "estimate": {k: est[k] for k in ("T", "clock", "cycle", "rate", "rate_all", "unlocked", "affordable",
                                                 "target", "bought_est")
                             if isinstance(est.get(k), (int, float, str)) and not isinstance(est.get(k), bool)}}
            ctx = gc.get("context") if isinstance(gc.get("context"), dict) else {}
            # 가격 탐색 때의 조건(대상·시각·원래 실행·기준 버전): 보고서가 같은 조건으로 계산한다
            status["growth_check"]["context"] = {
                k: (str(ctx[k])[:60] if isinstance(ctx[k], str) else ctx[k]) for k in
                ("source_run", "source_cand", "source_comp", "cohort", "character", "style", "T", "clock", "cycle",
                 "criteria_id", "criteria_revision", "target_event")
                if k in ctx and (ctx[k] is None or isinstance(ctx[k], (str, int, float))) and not isinstance(ctx[k], bool)}
        if isinstance(b.get("quick"), dict):                     # 그래프 편집기의 빠른 비교(초안·팩 해시)
            status["quick"] = {k: str(v)[:80] for k, v in b["quick"].items() if k in ("draft", "pack_sha", "cohort")}
        for name, obj in (files or {}).items():           # 제출 전에 모든 기록을 남긴다(제출 뒤 쓰기 없음)
            if name not in RUN_EXTRA_FILES:
                raise ApiError(500, f"허용하지 않은 실행 기록: {name}")
            _write_json(d / name, obj)
        _write_json(d / "status.json", status)
        self.runner.submit(rid)
        return status

    def apply_growth(self, b):
        """새 성장 비용 가늠하기 → 고른 비용으로 새 성장을 변경안(초안)에 넣는다. 원본 게임 데이터는 바꾸지 않는다.
        효과가 없으면 「소비만 하는 성장」(재화를 쓰기만 하는 곳)으로 들어간다."""
        sid = b.get("study")
        st = self.studies.get(sid)
        bp = st["baseline_pack"]
        g = b.get("growth") or {}
        errs = []
        origin = None
        if b.get("draft"):
            d0 = self.store.get_draft(b["draft"])
            if d0["study"] != sid:
                raise ApiError(400, "다른 게임의 변경안입니다")
            patch0 = d0["patch"]
            pk = merge_patch(bp, patch0)
        elif b.get("run"):
            # 검토 중인 후보(예: A안)의 실행 스냅숏을 그대로 복제한다: 그 후보의 데이터·정책·변경을 모두 유지
            rid = b["run"]
            rst = self.store.status(rid)
            if rst.get("study") != sid:
                raise ApiError(400, "다른 게임의 실행입니다")
            cand = b.get("cand") or rst.get("baseline")
            rp = self.run_pack(f"run:{rid}", cand)
            pk = copy.deepcopy(rp["pack"])
            d0, patch0 = None, make_patch(bp, pk)
            origin = {"run": rid, "cand": cand, "label": (rst.get("labels") or {}).get(cand, cand),
                      "title": rst.get("title"), "sha256": rp["sha256"],
                      "source_draft": ((rst.get("sources") or {}).get(cand) or {}).get("draft"),
                      "changes": len(review_change_list(bp, pk, 500))}
        else:
            d0, patch0 = None, {}
            pk = merge_patch(bp, patch0)
        inv = pk["investments"]
        name = g.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            errs.append({"path": "name", "message": "이름 1~40자"})
        iid = g.get("id") or ""
        if not isinstance(iid, str) or not re.fullmatch(r"[a-z][a-z0-9_.]{1,39}", iid):
            errs.append({"path": "id", "message": "ID: 영문 소문자로 시작, 영문·숫자·밑줄·점 2~40자"})
        elif iid in inv:
            errs.append({"path": "id", "message": "이미 있는 성장 ID입니다"})
        cost = g.get("cost")
        if not isinstance(cost, dict) or not cost:
            errs.append({"path": "cost", "message": "비용을 하나 이상 넣으세요"})
            cost = {}
        for c, n in cost.items():
            cd = pk["currencies"].get(c)
            if not cd:
                errs.append({"path": f"cost.{c}", "message": "없는 재화"})
            elif cd.get("kind") == "progress" or cd.get("spendable") is False:
                errs.append({"path": f"cost.{c}", "message": "누적 기록은 비용으로 쓸 수 없습니다"})
            if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 9999:
                errs.append({"path": f"cost.{c}", "message": "1 이상 정수"})
        req = g.get("requires") or []
        if not isinstance(req, list) or any(r not in inv for r in req):
            errs.append({"path": "requires", "message": "선행 성장은 있는 성장 ID 목록"})
            req = []
        actor = g.get("actor") or None
        actors = pk.get("actors") or {}
        if actor and actor not in actors:
            errs.append({"path": "actor", "message": "없는 캐릭터"})
        cyc = g.get("cycle")
        if cyc is not None and (isinstance(cyc, bool) or not isinstance(cyc, int) or not 1 <= cyc <= 99):
            errs.append({"path": "cycle", "message": "해금 회차: 1 이상 정수"})
        kind = g.get("kind") or ("stat" if g.get("effects") else "consume")
        if kind in GROWTH_UNSUPPORTED:
            errs.append({"path": "kind", "message": GROWTH_UNSUPPORTED[kind]})
        elif kind not in GROWTH_KINDS:
            errs.append({"path": "kind", "message": "효과 종류: " + ", ".join(GROWTH_KINDS.values())})
        effects = []
        for i, e in enumerate(g.get("effects") or [] if kind == "stat" else []):
            if not isinstance(e, dict) or e.get("stat") not in (pk.get("stats") or {}) or \
                    isinstance(e.get("value"), bool) or not isinstance(e.get("value"), (int, float)):
                errs.append({"path": f"effects[{i}]", "message": "능력치와 숫자 값"})
                continue
            ef = {"stat": e["stat"], "value": e["value"]}
            lines = (pk["stats"][e["stat"]].get("lines") or {})
            if e.get("line"):
                ef["line"] = str(e["line"])[:40]
            if lines and ef.get("line") not in lines:
                errs.append({"path": f"effects[{i}]", "message": "계통을 고르세요: " + ", ".join(f"{v}" for v in lines.values())})
                continue
            effects.append(ef)
        if kind == "stat" and not effects and not any(e.get("path", "").startswith("effects") for e in errs):
            errs.append({"path": "effects", "message": "능력치 상승: 능력치와 값을 하나 이상 넣으세요"})
        teaches, mod = [], None
        acts = pk.get("actions") or {}
        if kind == "learn":
            teaches = [a for a in (g.get("teaches") or []) if isinstance(a, str)]
            if not teaches:
                errs.append({"path": "teaches", "message": "배울 기술을 고르세요"})
            for a in teaches:
                if a not in acts:
                    errs.append({"path": "teaches", "message": f"없는 기술: {a}"})
                elif actor and acts[a].get("actor") != actor:
                    errs.append({"path": "teaches", "message": "다른 캐릭터의 기술입니다"})
        if kind == "variant":
            tpl = (pk["investments"].get(g.get("template")) or {})
            if (tpl.get("mod") or {}).get("kind") != "variant":
                errs.append({"path": "template", "message": "기존 변형 기술 하나를 본보기로 고르세요(같은 묶음에서 하나만 장착)"})
            else:
                mod = copy.deepcopy(tpl["mod"])
                if actor and tpl.get("actor") != actor:
                    errs.append({"path": "template", "message": "다른 캐릭터의 변형 기술입니다"})
                actor = actor or tpl.get("actor")
        repeat = g.get("priority") or "after"
        if repeat not in ("after", "first", "last"):
            errs.append({"path": "priority", "message": "우선순위: 선행 뒤·맨 앞·맨 뒤"})
        after = g.get("after") or (req[-1] if req else None)
        if after is not None and after not in inv:
            errs.append({"path": "after", "message": "우선순위 기준 성장이 없습니다"})
        if errs:
            raise ApiError(400, "새 성장을 넣을 수 없습니다", errors=errs)
        new = copy.deepcopy(pk)
        item = {"name": name.strip(), "scope": "character" if actor or any(
            inv[r].get("scope") == "character" for r in req) else inv[req[0]].get("scope", "character") if req else "character",
            "requires": [{"type": "invested", "investment": r} for r in req] + ([{"type": "cycle", "min": cyc}] if cyc else []),
            "cost": dict(cost), "effects": effects, "basis": "virtual",
            "design": {"note": str(g.get("note") or "새 성장 비용 가늠하기에서 추가")[:200]}}
        if actor:
            item["actor"] = actor
        if teaches:
            item["teaches"] = teaches
        if mod:
            item["mod"] = mod
        if kind == "consume":
            item["design"]["consume_only"] = True
        item["design"]["kind"] = kind
        new["investments"][iid] = item
        if origin:
            origin["growth"] = iid
        for nm, lst in new["policies"]["investment_priority"].items():
            if repeat == "first":
                pos = 0
            elif repeat == "last":
                pos = len(lst)
            else:
                pos = lst.index(after) + 1 if after in lst else len(lst)
            lst.insert(pos, iid)
        patch = make_patch(bp, new)
        try:
            self.studies.load_candidate(sid, patch)
        except PackError as e:
            raise ApiError(400, "새 성장을 넣으면 게임 데이터 검사를 통과하지 못합니다", errors=parse_errors(e)) from None
        dname = (b.get("draft_name") or (d0 or {}).get("name")
                 or (f"{origin['label']} + 새 성장 {name.strip()}" if origin else f"새 성장 {name.strip()}"))[:60]
        d = self.store.save_draft(sid, dname, patch, d0["id"] if d0 else None,
                                  base=None if d0 else self.base_revision(sid), origin=origin)
        changes = review_change_list(pk, new, 80)
        return {"draft": {k: d.get(k) for k in ("id", "name", "project", "updated", "origin")}, "investment": iid,
                "item": item, "kind": kind, "origin": origin, "changes": changes, "base_patch": patch0,
                "kept_changes": review_change_list(bp, pk, 80),
                "note": "변경안에 저장했습니다. 실제 구매율은 이 변경안으로 자동 플레이를 다시 실행해야 알 수 있어요."}

    def design_project(self, b):
        """검토 중인 실행·후보와 연결된 변경안을 연다. 실행이 변경안에서 나왔으면 그 변경안, 이미 이 후보에서 만든
        변경안이 있으면 그것, 없으면 그 후보의 스냅숏을 복제해 새로 만든다(가장 최근 변경안을 임의로 열지 않는다)."""
        rid = b.get("run")
        rst = self.store.status(rid)
        sid = rst.get("study")
        cand = b.get("cand") or rst.get("baseline")
        src = ((rst.get("sources") or {}).get(cand) or {}).get("draft")
        if src:
            try:
                d = self.store.get_draft(src)
                return {"draft": d["id"], "name": d["name"], "how": "source"}
            except ApiError:
                pass
        for d in self.store.list_drafts(sid):
            o = d.get("origin") or {}
            if o.get("run") == rid and o.get("cand") == cand and not o.get("growth"):
                return {"draft": d["id"], "name": d["name"], "how": "origin"}
        bp = self.studies.get(sid)["baseline_pack"]
        rp = self.run_pack(f"run:{rid}", cand)
        label = (rst.get("labels") or {}).get(cand, cand)
        origin = {"run": rid, "cand": cand, "label": label, "title": rst.get("title"), "sha256": rp["sha256"]}
        d = self.store.save_draft(sid, f"{label} (검토에서 연 변경안)"[:60], make_patch(bp, rp["pack"]),
                                  base=self.base_revision(sid), origin=origin)
        return {"draft": d["id"], "name": d["name"], "how": "created"}

    def rerun(self, rid):
        """같은 스냅숏(팩·후보 패치·시드·코호트)으로 다시 실행한다. 초안이 바뀌어도 영향 없음."""
        src = self.store.run_dir(rid)
        old = self.store.status(rid)
        if not (src / "spec.json").exists() or not (src / "request.json").exists():
            raise ApiError(409, "스냅숏이 없는 실행입니다")
        nid = uuid.uuid4().hex[:12]
        d = self.store.run_dir(nid)
        d.mkdir(parents=True)
        for f in ("spec.json", "request.json", "base_pack.json", "reference_pack.json"):
            if (src / f).exists():
                shutil.copyfile(src / f, d / f)
        for f in RUN_EXTRA_FILES:                                 # 보상 정책 기록도 그대로, 부모 실행을 남긴다
            if (src / f).exists():
                rec = _read_json(src / f)
                rec["parent"] = rid
                _write_json(d / f, rec)
        req = _read_json(d / "request.json")
        req["records"] = True                                    # 다시 실행하면 검토 기록도 남긴다
        _write_json(d / "request.json", req)
        status = {**{k: old.get(k) for k in ("study", "title", "purpose", "runs", "seeds", "cohorts", "modes", "labels",
                                              "baseline", "n_candidates", "experiment_type", "base_pack", "summary",
                                              "snapshot", "styles", "sources", "settings", "candidate_sha", "horizon",
                                              "criteria", "growth_check")},
                  "records": True,
                  "id": nid, "status": "queued", "created": _now(), "started": None, "finished": None,
                  "seconds": None, "error": None, "rerun_of": rid, "engine": engine_id()}
        _write_json(d / "status.json", status)
        self.runner.submit(nid)
        return status

    # 그래프 편집기 --------------------------------------------------
    def graph(self, b):
        """편집 중인 팩(전체) → 그래프·검증·변경·실험 종류 판단. 노드 위치는 받지 않는다(팩 밖, 초안에만 저장)."""
        sid, st, patch = self.candidate_from_body(b)
        bp = st["baseline_pack"]
        merged = merge_patch(bp, patch)
        try:
            g = gr.build(merged, bp)
        except Exception as e:
            raise ApiError(400, f"그래프를 만들 수 없습니다: {e}") from None
        allow = [x for x in (b.get("allow_unsupplied") or []) if isinstance(x, str)][:20]
        v = self.validate({**b, "allow_unsupplied": allow})
        diff = _diff_paths(signature(bp), signature(merged)) if v["ok"] else []
        return {"graph": g, "validation": {k: v[k] for k in ("ok", "errors", "warnings")}, "patch": patch,
                "changes": v["changes"], "pack_sha": pack_sha256(merged),
                "experiment": {"type": "linked_unlock" if diff else "exogenous_supply", "activity_changes": diff[:12],
                               "note": ("활동·해금이 바뀜: 주 판정은 경로 선택 허용(연결). 동일 활동 재생은 불일치 확인용."
                                        if diff else "지급량·비용만 바뀜: 동일 활동 재생으로 효과를 분리하고, 연결 모드도 함께 봅니다.")}}

    def origin_check(self, b):
        """편집기 지급선·비용선 검사(저장 전): 재료는 산지 활동에서만 지급, 진행 지표는 비용 불가, 재료 비용은 어느 지역 성장에든 허용."""
        sid, st, patch = self.candidate_from_body(b)
        merged = merge_patch(st["baseline_pack"], patch)
        kind, cur = b.get("kind"), b.get("currency")
        if kind not in ("grant", "cost") or not isinstance(cur, str):
            raise ApiError(400, "kind(grant|cost)와 currency가 필요합니다")
        content, inv, claim = (x if isinstance(x, str) else None for x in (b.get("content"), b.get("investment"), b.get("claim")))
        ok, reason = resources.check_edit(merged, kind, cur, content=content, investment=inv, claim=claim)
        return {"ok": ok, "reason": reason, "kind": resources.kind_of(merged, cur) if resources.classified(merged) else None,
                "origin": resources.origin_of(merged, cur) if resources.classified(merged) else None}

    def graph_delete(self, b):
        sid, st, patch = self.candidate_from_body(b)
        merged = merge_patch(st["baseline_pack"], patch)
        kind, key = b.get("kind"), b.get("key")
        if kind not in ("activity", "currency", "investment", "item") or not isinstance(key, str):
            raise ApiError(400, "삭제: 활동·재화·투자·아이템 노드만")
        try:
            newp, impact = gr.delete(merged, kind, key)
        except KeyError:
            raise ApiError(404, f"없는 노드: {kind}:{key}") from None
        return {"pack": newp, "impact": impact, "blocking": [i for i in impact if i.get("blocking")]}

    def quick(self, b):
        """빠른 비교: 같은 시드·코호트·관측 범위로 기준안과 후보안(편집 중인 팩)을 실행한다."""
        sid, st, patch = self.candidate_from_body(b)
        merged = merge_patch(st["baseline_pack"], patch)
        diff = _diff_paths(signature(st["baseline_pack"]), signature(merged))
        etype = "linked_unlock" if diff else "exogenous_supply"
        modes = b.get("modes") or (["linked"] if diff else ["fixed_activity", "linked"])
        body = {"study": sid, "baseline": "base", "cohorts": b.get("cohorts") or self.studies.summary(sid)["cohorts"],
                "modes": modes, "runs": b.get("runs", 60), "seeds": b.get("seeds") or [1], "experiment_type": etype,
                "title": str(b.get("title") or "빠른 비교")[:100],
                "candidates": [{"key": "base", "label": "기준안", "patch": {}},
                               {"key": "cand", "label": "후보안", "patch": patch,
                                **({"from_draft": b["draft"]} if isinstance(b.get("draft"), str) else {})}],
                "allow_unsupplied": b.get("allow_unsupplied") or [],
                "quick": {"draft": b.get("draft") or "", "pack_sha": pack_sha256(merged)}}
        if "acceptance" in b:
            body["acceptance"] = b["acceptance"]
        else:
            body["acceptance"] = None
        return self.create_run(body)

    def series(self, rid, mode, cohort):
        """그래프용: 후보별 재화 시계열과 목표 결과(선택 코호트). 시계열이 없는 구형 결과는 needs_rerun."""
        doc, _info = self.doc(rid)
        if mode == "auto" or mode not in doc["results"]:      # 자동: 외생 공급이면 동일 활동 재생, 아니면 연결
            ex = doc.get("experiment_type") == "exogenous_supply" and "fixed_activity" in doc["results"]
            mode = "fixed_activity" if ex else ("linked" if "linked" in doc["results"] else next(iter(doc["results"])))
        cells = doc["results"][mode]
        if cohort not in doc["cohorts"]:                      # 없는 코호트(다른 실행에서 고른 값)면 첫 코호트
            cohort = doc["cohorts"][0]
        out = {"rid": rid, "mode": mode, "cohort": cohort, "keys": doc["keys"], "labels": doc["labels"],
               "baseline": doc["baseline"], "modes": doc["modes"], "cohorts": doc["cohorts"],
               "cohort_labels": doc["cohort_labels"], "seeds": doc["seeds"], "runs_per_seed": doc["runs_per_seed"],
               "horizon": doc.get("horizon"), "experiment_type": doc.get("experiment_type"),
               "incompatible": doc.get("incompatible") or {}, "series": {}, "goals": {}, "shortage": {},
               "needs_rerun": False, "currencies": {}, "goal_defs": {}}
        packs = doc["metadata"]["packs"]
        for k in doc["keys"]:
            agg = cells.get(f"{k}|{cohort}")
            if agg is None:
                continue
            tsr = agg.get("timeseries")
            if tsr is None:
                out["needs_rerun"] = True
            out["series"][k] = tsr
            out["goals"][k] = {g: {kk: d.get(kk) for kk in ("name", "achievement_rate", "achievement_rate_entrants",
                                                             "entrants", "achieved", "status", "cycle", "investable_rate",
                                                             "group", "assigned", "started", "population", "design_target",
                                                             "cause", "cause_short", "cause_investment")
                                   if kk in d or kk in ("name", "achievement_rate")}
                               | {"achieved_time": ((d.get("times") or {}).get("achieved"))}
                               for g, d in agg["goals"].items()}
            if agg.get("expedition"):
                out.setdefault("expedition", {})[k] = agg["expedition"]
            out["shortage"][k] = {c: {g: x for g, x in d["short_by_goal"].items() if x["count"]}
                                  for c, d in agg["currency_stats"].items()
                                  if any(x["count"] for x in d["short_by_goal"].values())}
            out["mismatch"] = out.get("mismatch") or {}
            out["mismatch"][k] = agg.get("mismatch")
            pk = packs[k]["snapshot"]
            out["currencies"][k] = {c: d["name"] for c, d in pk["currencies"].items()}
            for g, d in pk["goals"].items():
                out["goal_defs"].setdefault(g, {"name": d["name"], "cycle": d.get("cycle"), "deadline": d.get("deadline"),
                                                "required_investments": d.get("required_investments", []),
                                                "target": d.get("target")})
        return out

    def run_pack(self, rid, cand):
        """실행 당시 후보 팩(스냅숏). 과거 실행을 저장 당시 설정으로 다시 연다."""
        doc, _info = self.doc(rid)
        packs = doc["metadata"]["packs"]
        if cand not in packs:
            raise ApiError(404, f"후보가 없습니다: {cand}")
        return {"rid": rid, "cand": cand, "pack": packs[cand]["snapshot"], "sha256": packs[cand]["sha256"],
                "study": (doc.get("web") or {}).get("study") or _info.get("study"), "baseline": doc["baseline"]}

    # 지급 정책 비교 ------------------------------------------------
    def _payout_path(self, eid):
        return self.store.payouts / f"{self.store.check_id(eid)}.json"

    def payout_get(self, eid, packs=True):
        p = self._payout_path(eid)
        if not p.exists():
            raise ApiError(404, "지급 정책 비교가 없습니다")
        e = _read_json(p)
        if packs:
            bp = self.studies.get(e["study"])["baseline_pack"]
            e["base"]["pack"] = merge_patch(bp, e["base"]["patch"])
            for c in e["cands"]:
                c["pack"] = merge_patch(bp, c["patch"])
            e["sha"] = _payout_sha(e)
            e["table"] = po.compare_table({e["base"]["key"]: e["base"]["pack"], **{c["key"]: c["pack"] for c in e["cands"]}},
                                          e["currency"])
            for r in e["runs"]:
                try:
                    st = self.store.status(r["rid"].split(":", 1)[1]) if r["rid"].startswith("run:") else {"status": "done"}
                    r["status"] = st["status"]
                    r["error"] = st.get("error")
                except ApiError:
                    r["status"] = "missing"
                r["stale"] = r.get("sha") != e["sha"]
        return e

    def payout_list(self, sid=None):
        out = []
        for p in sorted(self.store.payouts.glob("*.json")):
            e = _read_json(p)
            if sid is None or e["study"] == sid:
                out.append({k: e.get(k) for k in ("id", "study", "currency", "name", "created", "updated")}
                           | {"cands": [c["label"] for c in e["cands"]], "decisions": len(e.get("decisions", []))})
        return sorted(out, key=lambda x: x["updated"], reverse=True)

    def payout_save(self, b):
        """기준안(현재 설정, 고정)과 후보들. 팩은 비교 기준의 기준안 위 패치로 저장하고 엔진 검증을 거친다."""
        sid = b.get("study")
        st = self.studies.get(sid)
        bp = st["baseline_pack"]
        cur = b.get("currency")
        eid = b.get("id")
        old = _read_json(self._payout_path(eid)) if eid else None
        if old and old["study"] != sid:
            raise ApiError(400, "다른 비교 기준입니다")
        if old:                                                   # 기준안은 처음 만든 순간으로 고정
            base = old["base"]
        else:
            bb = b.get("base") or {}
            if not isinstance(bb.get("pack"), dict):
                raise ApiError(400, "base.pack: JSON 객체")
            key = bb.get("key") or "base"
            if not isinstance(key, str) or not KEY_RE.match(key):
                raise ApiError(400, "기준안 키: 영문·숫자·밑줄")
            base = {"key": key, "label": str(bb.get("label") or "기준안")[:80], "patch": make_patch(bp, bb["pack"]),
                    "draft": bb.get("draft") if isinstance(bb.get("draft"), str) and ID_RE.match(bb.get("draft") or "") else None}
        if not isinstance(cur, str) or cur not in merge_patch(bp, base["patch"]).get("currencies", {}):
            raise ApiError(400, "재화가 기준안에 없습니다")
        cands, errors = [], {}
        raw = b.get("cands") if "cands" in b else (old or {}).get("cands", [])
        if not isinstance(raw, list) or len(raw) > MAX_CANDIDATES - 1:
            raise ApiError(400, f"후보는 {MAX_CANDIDATES - 1}개 이하")
        keys = {base["key"]}
        for c in raw:
            k = c.get("key")
            if not isinstance(k, str) or not KEY_RE.match(k) or k in keys or k == "@reference":
                raise ApiError(400, f"후보 키 {k!r}: 영문·숫자·밑줄 1~24자, 서로 달라야 합니다")
            keys.add(k)
            patch = make_patch(bp, c["pack"]) if isinstance(c.get("pack"), dict) else c.get("patch")
            if not isinstance(patch, dict):
                raise ApiError(400, f"후보 {k}: pack 또는 patch")
            try:
                self.studies.load_candidate(sid, patch)
            except PackError as e:
                errors[k] = parse_errors(e)
            cands.append({"key": k, "label": str(c.get("label") or k)[:80], "patch": patch})
        if errors:
            raise ApiError(400, "후보 팩 검증 실패", candidate_errors=errors)
        ui = _editor(b.get("ui")) if b.get("ui") is not None else (old or {}).get("ui")
        e = {"id": eid or uuid.uuid4().hex[:12], "study": sid, "currency": cur,
             "name": str(b.get("name") or (old or {}).get("name") or "지급 정책 비교")[:80], "base": base, "cands": cands,
             "ui": ui, "runs": (old or {}).get("runs", []), "decisions": (old or {}).get("decisions", []),
             "created": (old or {}).get("created", _now()), "updated": _now()}
        _write_json(self._payout_path(e["id"]), e)
        return self.payout_get(e["id"])

    def payout_op(self, b):
        """지급처 이동·첫 성공/반복 분리를 팩에 적용(저장하지 않음)."""
        sid, st, patch = self.candidate_from_body(b)
        pack = merge_patch(st["baseline_pack"], patch)
        cur, op = b.get("currency"), b.get("op")
        try:
            if op == "move":
                amt = b.get("amount")
                if amt is not None and (isinstance(amt, bool) or not isinstance(amt, int) or amt < 0):
                    raise ValueError("수량은 0 이상 정수")
                newp, _rid = po.move_source(pack, cur, b.get("rule"), b.get("to"), amt)
            elif op == "split":
                rep, fst = b.get("repeat"), b.get("first")
                if any(isinstance(x, bool) or not isinstance(x, int) for x in (rep, fst)):
                    raise ValueError("수량은 0 이상 정수")
                newp = po.split_first(pack, cur, b.get("content"), rep, fst)
            else:
                raise ValueError("op: move 또는 split")
        except (KeyError, ValueError) as e:
            raise ApiError(400, str(e).strip("'")) from None
        return {"pack": newp, "table": po.compare_table({"cur": newp}, cur)}

    def payout_table(self, b):
        sid = b.get("study")
        st = self.studies.get(sid)
        packs = b.get("packs")
        if not isinstance(packs, dict) or not packs or len(packs) > MAX_CANDIDATES:
            raise ApiError(400, "packs: {키: 팩}")
        return po.compare_table({k: v for k, v in packs.items() if isinstance(v, dict)}, b.get("currency"))

    def _payout_acceptance(self, sid, pack, ref_goals):
        """허용 기준: 비교 기준(명세)에 있으면 그대로(버전 포함), 없으면 기본(공통 목표 하락 ≤ 5%p)."""
        spec0 = self.studies.get(sid)["spec"]
        if spec0.get("acceptance"):
            return None, {k: spec0["acceptance"].get(k) for k in ("id", "version")}
        follow = self._followups(sid, pack)
        goals = [g for g in pack["goals"] if g not in follow]
        metric = "achievement_delta_vs_reference" if ref_goals else "achievement_delta_vs_baseline"
        if ref_goals:
            goals = [g for g in goals if g in ref_goals]
        acc = {"id": "payout_default", "note": "기본 허용 기준: 공통 목표 달성률 하락 ≤ 5%p(전체 시작자)", "modes": ["linked"],
               "rules": [{"id": "common_drop", "label": "공통 목표 달성률 하락 ≤ 5%p(전체 시작자)", "metric": metric,
                          "goals": goals, "cohorts": "all", "min": -0.05}]}
        return acc, {"id": "payout_default", "version": "1"}

    def _followups(self, sid, pack):
        spec0 = self.studies.get(sid)["spec"]
        f = (spec0.get("payout") or {}).get("followup_goals")
        if f is not None:
            return [g for g in f if g in pack["goals"]]
        return [g for g, d in pack["goals"].items() if (d.get("cycle") or 0) >= 4]

    def payout_run(self, eid, b):
        e = self.payout_get(eid)
        sid = e["study"]
        summ = self.studies.summary(sid)
        kind = b.get("kind") if b.get("kind") in ("quick", "formal") else "quick"
        runs = b.get("runs") or (summ["runs"] if kind == "formal" else 60)
        seeds = b.get("seeds") or (summ["seeds"] if kind == "formal" else [1])
        cohorts = b.get("cohorts") or summ["cohorts"]
        st = self.studies.get(sid)
        ref_goals = (st["reference_pack"] or {}).get("goals") if st["reference_pack"] else \
            (st["baseline_pack"]["goals"] if e["base"]["patch"] else None)
        acc, accv = self._payout_acceptance(sid, e["base"]["pack"], ref_goals)
        body = {"study": sid, "baseline": e["base"]["key"], "cohorts": cohorts, "modes": ["linked", "fixed_activity"],
                "runs": runs, "seeds": seeds, "experiment_type": "linked_unlock",
                "title": f"지급 정책 비교 · {e['name']} · {'정식' if kind == 'formal' else '빠른'}",
                "candidates": [{"key": e["base"]["key"], "label": e["base"]["label"], "patch": e["base"]["patch"],
                                **({"from_draft": e["base"]["draft"]} if e["base"].get("draft") else {})}]
                + [{"key": c["key"], "label": c["label"], "patch": c["patch"]} for c in e["cands"]],
                "focus_contents": [r["content"] for r in e["table"]["rows"] if r["content"]][:6],
                "quick": {"draft": e["base"].get("draft") or "", "pack_sha": e["sha"]}}
        if acc is not None:
            body["acceptance"] = acc
        st_run = self.create_run(body)
        st_run = self.store.set_status(st_run["id"], payout={"exp": eid, "sha": e["sha"], "kind": kind,
                                                             "currency": e["currency"], "acceptance": accv})
        raw = _read_json(self._payout_path(eid))
        raw["runs"].append({"rid": f"run:{st_run['id']}", "kind": kind, "sha": e["sha"], "created": st_run["created"],
                            "runs": runs, "seeds": seeds, "cohorts": cohorts, "acceptance": accv})
        raw["updated"] = _now()
        _write_json(self._payout_path(eid), raw)
        return st_run

    def payout_result(self, rid, cur, eid=None):
        doc, info = self.doc(rid)
        sid = info.get("study")
        follow = self._followups(sid, doc["metadata"]["packs"][doc["baseline"]]["snapshot"]) if sid in STUDIES else []
        r = po.analyze(doc, cur, follow)
        r["rid"] = rid
        r["source"] = info.get("source")
        r["study"] = sid
        r["title"] = info.get("title")
        st = (info.get("run") or {})
        r["acceptance_version"] = (st.get("payout") or {}).get("acceptance") or \
            {k: (doc.get("spec") or {}).get("acceptance", {}).get(k) for k in ("id", "version")}
        r["created"] = st.get("created") or (doc.get("metadata") or {}).get("created")
        if eid:
            e = self.payout_get(eid)
            run = next((x for x in e["runs"] if x["rid"] == rid), None)
            r["stale"] = bool(run and run["stale"])
            r["exp_sha"] = e["sha"]
        return r

    def payout_decide(self, eid, b):
        e = _read_json(self._payout_path(eid))
        dec = b.get("decision")
        if dec not in ("adopt", "reject", "more"):
            raise ApiError(400, "결정: adopt(채택) · reject(기각) · more(추가 실험)")
        reason = b.get("reason")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 2000:
            raise ApiError(400, "이유: 1~2000자")
        rid, cand = b.get("rid"), b.get("cand")
        if not isinstance(rid, str) or not re.fullmatch(r"(run:[a-f0-9]{12}|example:\w+)", rid):
            raise ApiError(400, "실행 ID가 올바르지 않습니다")
        doc, info = self.doc(rid)
        if cand not in doc["keys"] or cand == "@reference":
            raise ApiError(400, "그 실행에 없는 후보입니다")
        res = self.payout_result(rid, e["currency"], eid)
        v = res["verdicts"].get(cand) or {}
        rec = {"id": uuid.uuid4().hex[:8], "at": _now(), "decision": dec, "reason": reason.strip(), "rid": rid,
               "cand": cand, "cand_label": doc["labels"].get(cand), "baseline": doc["baseline"],
               "snapshot_sha256": doc.get("pack_sha256", {}).get(cand),
               "baseline_sha256": doc.get("pack_sha256", {}).get(doc["baseline"]),
               "seeds": doc["seeds"], "runs_per_seed": doc["runs_per_seed"], "cohorts": doc["cohorts"],
               "engine": (doc.get("metadata") or {}).get("code"), "acceptance": res.get("acceptance_version"),
               "verdict": v.get("verdict"), "weakest": v.get("weakest"), "stale": res.get("stale", False)}
        e.setdefault("decisions", []).append(rec)
        e["updated"] = _now()
        _write_json(self._payout_path(eid), e)
        return rec

    def payout_example(self, sid):
        """명세의 후보(예: 훈련 인장 A·B·C)로 지급 정책 비교를 만든다. 기준안 = 명세 기준 후보."""
        st = self.studies.get(sid)
        spec0 = st["spec"]
        cur = (spec0.get("payout") or {}).get("currency")
        if not cur:
            raise ApiError(404, "이 비교 기준에는 지급 정책 예제가 없습니다")
        bp = st["baseline_pack"]
        base = spec0["baseline"]
        cands = []
        for k, c in spec0["candidates"].items():
            if k == base:
                continue
            pk = build_packs({**spec0, "candidates": {base: spec0["candidates"][base], k: c}, "reference": None})[k][1]
            cands.append({"key": k, "label": c.get("label") or k, "pack": pk})
        return self.payout_save({"study": sid, "currency": cur, "name": spec0.get("label", "")[:80],
                                 "base": {"key": base, "label": spec0["candidates"][base].get("label") or base, "pack": bp},
                                 "cands": cands})

    def queue_info(self):
        runs = self.store.list_runs()
        q = sorted([r for r in runs if r["status"] == "queued"], key=lambda r: r["created"])
        return {"running": [r["id"] for r in runs if r["status"] == "running"], "queued": [r["id"] for r in q]}

    # 결과 상세 ------------------------------------------------------
    def cell(self, rid, mode, key):
        doc, _ = self.doc(rid)
        agg = doc["results"].get(mode, {}).get(key)
        if agg is None:
            raise ApiError(404, "결과 칸이 없습니다")
        k, co = key.split("|")
        pack = doc["metadata"]["packs"][k]["snapshot"]
        return {"mode": mode, "key": key, "candidate": k, "cohort": co, "agg": agg,
                "deltas": doc["deltas"].get(f"{mode}|{key}"), "ledger": wb.ledger(pack, agg, co),
                "goal_defs": {g: {kk: d.get(kk) for kk in ("name", "cycle", "actor", "target", "required_investments",
                                                           "deadline", "purpose", "scope", "population")}
                              for g, d in pack["goals"].items()}}

    def entity(self, rid, cand, kind, eid):
        doc, _ = self.doc(rid)
        packs = doc["metadata"]["packs"]
        if cand not in packs:
            raise ApiError(404, f"후보가 없습니다: {cand}")
        e = wb.entity(packs[cand]["snapshot"], kind, eid)
        if e is None:
            raise ApiError(404, f"{cand}에 없는 {kind}: {eid}")
        e["present_in"] = [k for k, p in packs.items() if wb.entity(p["snapshot"], kind, eid) is not None]
        return e

    def bundle(self, rid):
        """재현 묶음: 입력(명세·요청)·시드·팩 스냅숏(후보별)·엔진 식별자·판정 기준."""
        doc, info = self.doc(rid)
        meta = doc["metadata"]
        out = {"bundle_schema": 1, "made": _now(), "result": rid, "title": info.get("title"),
               "engine": {"code": meta.get("code"), "result_schema_version": meta.get("result_schema_version")},
               "spec": doc["spec"], "seeds": doc["seeds"], "runs_per_seed": doc["runs_per_seed"],
               "cohorts": doc["cohorts"], "modes": doc["modes"], "experiment_type": doc.get("experiment_type"),
               "acceptance": (doc.get("spec") or {}).get("acceptance"),
               "packs": {k: {"sha256": v["sha256"], "version": v["version"], "snapshot": v["snapshot"]}
                         for k, v in meta["packs"].items()},
               "how_to": "packs.<후보>.snapshot은 엔진이 실행한 그대로의 팩이다. 기준 후보 스냅숏을 파일로 저장해 spec.base.pack으로"
                         " 두고, 다른 후보는 그 위 패치(spec.candidates.<키>.patch)로 같은 시드를 주면 같은 결과가 나온다"
                         " (python -m growthsim growth compare <명세> --seeds … --runs …)."}
        if info.get("source") == "run":
            d = self.store.run_dir(info["run"]["id"])
            out["request"] = _read_json(d / "request.json") if (d / "request.json").exists() else None
            out["run_status"] = info["run"]
        return out


_COMMIT_TIMES = {}


def _layout(x):
    """노드 위치 {노드 ID: [x, y]}: 숫자만 받는다(팩에는 넣지 않음)."""
    if x is None:
        return None
    if not isinstance(x, dict) or len(x) > 2000:
        raise ApiError(400, "layout: {노드: [x, y]}")
    out = {}
    for k, v in x.items():
        if (not isinstance(k, str) or len(k) > 120 or not isinstance(v, list) or len(v) != 2
                or any(isinstance(n, bool) or not isinstance(n, (int, float)) for n in v)):
            raise ApiError(400, "layout: {노드: [x, y]}")
        out[k] = [round(float(v[0]), 1), round(float(v[1]), 1)]
    return out


def _editor(x):
    """편집기 설정(공급 부족 실험 재화 목록 등): 작은 JSON 데이터만."""
    if x is None:
        return None
    if not isinstance(x, dict) or len(json.dumps(x)) > 4000:
        raise ApiError(400, "editor: 작은 JSON 객체")
    return x


def _commit_time(commit):
    """저장된 예시 결과의 생성 시각 = 그 결과를 만든 커밋 시각(파일 시각은 체크아웃 시각이라 쓰지 않는다)."""
    if not commit or not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        return None
    if commit not in _COMMIT_TIMES:
        try:
            _COMMIT_TIMES[commit] = subprocess.run(["git", "-C", str(ROOT), "show", "-s", "--format=%cI", commit],
                                                   capture_output=True, text=True, timeout=5).stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            _COMMIT_TIMES[commit] = None
    return _COMMIT_TIMES[commit]


def _slim(agg):
    """결과 칸 요약: 목표(시각 분포 제외)·판정용 재화 요약·시간 집중·불일치·회차 진입."""
    goals = {g: {k: v for k, v in d.items() if k not in ("times", "build_ready_minutes")} for g, d in agg["goals"].items()}
    cs = {c: {"inflow": {"mean": d["inflow"]["mean"]}, "spend": {"mean": d["spend"]["mean"]}, "end": d["end"],
              "short_unique_rate": d["short_unique_rate"],
              "short_by_goal": {g: {"rate": x["rate"], "count": x["count"]} for g, x in d["short_by_goal"].items() if x["count"]}}
          for c, d in agg["currency_stats"].items()}
    camp = agg.get("campaign")
    return {"population": agg["population"], "goals": goals, "currency_stats": cs, "concentration": agg["concentration"],
            "mismatch": agg["mismatch"], "status_by_goal": agg.get("status_by_goal"),
            "campaign": {"cycles": camp["cycles"]} if camp else None, "slim": True}


def _payout_sha(e):
    """지급 정책 비교의 입력(기준안·후보 패치·이름) 해시. 실행 때 값과 다르면 「수정 전 결과」."""
    body = json.dumps({"base": e["base"]["patch"], "cands": [[c["key"], c["patch"]] for c in e["cands"]],
                       "currency": e["currency"]}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()[:16]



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

        def _csv(self, rows, filename, columns=None):
            body = (wb.to_csv(rows, columns) if columns else "﻿" + to_csv(rows)).encode("utf-8")
            self._send(200, body, "text/csv; charset=utf-8",
                       {"Content-Disposition": f"attachment; filename=\"{filename}\""})

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ApiError(413, "요청이 너무 큽니다")
            try:
                b = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:                                          # 글자로 읽히지 않는 몸통(UnicodeDecodeError)도 입력 오류다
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
                if legacy_write_blocked(app, method, path):
                    return self._json({"error": "이전 화면의 기능은 읽기 전용입니다(이전 자료 열기에서 보기·내보내기만). "
                                                "새 실험은 「실험」, 정책 편집은 「원본 → 보상 정책」에서 하세요.",
                                       "archived": True}, 410)
                if method == "GET":
                    if path in ("/", "/index.html"):
                        return self._static("legacy.html" if getattr(app, "legacy_ui", False) else "index.html")
                    if path == "/legacy.html":
                        return self._static("legacy.html")
                    if path.startswith("/static/"):
                        return self._static(path[len("/static/"):])
                    if path == "/api/health":
                        return self._json(app.health())
                    if path == "/api/flows":
                        return self._json(app.store.list_flows(app.fixtures))
                    m = re.fullmatch(r"/api/flows/(\w+)", path)
                    if m:
                        return self._json(app.store.get_flow(m.group(1)))
                    if path == "/api/flow/import":
                        sid = (qs.get("study") or [""])[0]
                        doc = fl.from_pack(app.studies.get(sid)["baseline_pack"], sid)
                        doc["name"] = str(STUDIES[sid]["label"])[:60]
                        return self._json(doc)
                    if path == "/api/flow/meta":
                        return self._json({"types": {k: {"label": v[0], "needs_input": v[1]} for k, v in fl.TYPES.items()},
                                           "kinds": fl.KINDS, "status": fl.STATUS, "label": fl.PREVIEW_LABEL,
                                           "note": fl.PREVIEW_NOTE, "empty": fl.empty(),
                                           "studies": [{"id": s, "label": STUDIES[s]["label"]} for s in STUDIES]})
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
                    if path == "/api/players":
                        out = {}
                        for k, rel in PLAYER_RESULTS.items():
                            f = ROOT / rel
                            out[k] = _read_json(f) if f.exists() else None
                        return self._json(out)
                    if path == "/api/results":
                        return self._json(app.list_results())
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)", path)
                    if m:
                        return self._json(app.result_view(m.group(1), (qs.get("part") or ["full"])[0]))
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/policy", path)
                    if m:
                        cand = (qs.get("cand") or [""])[0]
                        rows = app.result_policy(m.group(1), cand)
                        if (qs.get("format") or ["json"])[0] == "csv":
                            return self._csv(rows, f"policy_{m.group(1).replace(':', '_')}_{cand}.csv",
                                             wb.WB_COLUMNS)
                        return self._json({"columns": wb.WB_COLUMNS, "rows": rows})
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/cell", path)
                    if m:
                        return self._json(app.cell(m.group(1), (qs.get("mode") or [""])[0], (qs.get("key") or [""])[0]))
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/entity", path)
                    if m:
                        g = lambda k: (qs.get(k) or [""])[0]
                        return self._json(app.entity(m.group(1), g("cand"), g("kind"), g("id")))
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/compare\.csv", path)
                    if m:
                        doc, _ = app.doc(m.group(1))
                        return self._csv(wb.compare_rows(doc), f"compare_{m.group(1).replace(':', '_')}.csv",
                                         wb.CMP_COLUMNS)
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/bundle\.json", path)
                    if m:
                        body = json.dumps(app.bundle(m.group(1)), ensure_ascii=False).encode("utf-8")
                        return self._send(200, body, "application/json; charset=utf-8", {
                            "Content-Disposition": f"attachment; filename=\"bundle_{m.group(1).replace(':', '_')}.json\""})
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/series", path)
                    if m:
                        return self._json(app.series(m.group(1), (qs.get("mode") or ["linked"])[0],
                                                     (qs.get("cohort") or [""])[0]))
                    m = re.fullmatch(r"/api/results/((?:example|run):\w+)/pack", path)
                    if m:
                        return self._json(app.run_pack(m.group(1), (qs.get("cand") or [""])[0]))
                    if path.startswith("/api/srcpolicy/"):
                        g = lambda k: (qs.get(k) or [None])[0]
                        spa = app.srcpolicy
                        if path == "/api/srcpolicy/view":
                            return self._json(spa.view(g("source"), g("version")))
                        if path == "/api/srcpolicy/history":
                            return self._json(spa.history(g("source")))
                        if path == "/api/srcpolicy/export.xlsx":
                            data, name = spa.export(g("source"), g("version"))
                            return self._send(200, data, XLSX_MIME, {"Content-Disposition": _attach(name)})
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/econ/"):
                        g = lambda k: (qs.get(k) or [None])[0]
                        eca = app.econ
                        if path == "/api/econ/overview":
                            return self._json(eca.overview(g("source")))
                        if path == "/api/econ/flow":
                            return self._json(eca.flow(g("source"), g("cond") or None, g("minutes"), g("day") or None))
                        if path == "/api/econ/jobs":
                            return self._json(eca.history())
                        if path == "/api/econ/job":
                            return self._json(eca.job(g("id")))
                        if path == "/api/econ/result":
                            return self._json(eca.result(g("job"), g("item") or None, g("t"), g("conds")))
                        if path == "/api/econ/growth":
                            return self._json(eca.growth(g("job"), g("t"), g("conds")))
                        if path == "/api/econ/status":
                            return self._json(eca.data_status(g("source")))
                        if path == "/api/econ/stalls":
                            return self._json(eca.stalls(g("job"), g("conds")))
                        if path == "/api/econ/roadmap":
                            return self._json(eca.roadmap(g("job"), g("conds"), g("items"), g("bins"), g("cycle")))
                        if path == "/api/econ/ledger":
                            return self._json(eca.ledger(g("job"), g("cond"), g("sample") or 0, g("item")))
                        if path == "/api/econ/sink":
                            return self._json(eca.sink(g("job"), g("cond"), g("inv"), g("item") or None, g("t"),
                                                       g("cycle")))
                        if path == "/api/econ/export.csv":
                            text, name = eca.export_csv(g("job"), g("kind") or "results", g("item"), g("cond"))
                            return self._send(200, ("\ufeff" + text).encode("utf-8"), "text/csv; charset=utf-8",
                                              {"Content-Disposition": f"attachment; filename=\"{name}\""})
                        if path == "/api/econ/export.xlsx":
                            data, name = eca.export_xlsx(g("job"), g("conds"), g("scope") or "all", g("item"), g("t"))
                            return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                              {"Content-Disposition": f"attachment; filename=\"{name}\""})
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/enhance/"):
                        g = lambda k: (qs.get(k) or [None])[0]
                        ena = app.enhance
                        if path == "/api/enhance/base":
                            return self._json(ena.base(g("source")))
                        if path == "/api/enhance/open":
                            return self._json(ena.open(g("id"), g("version")))
                        if path == "/api/enhance/runs":
                            return self._json(ena.runs(g("source")))
                        if path == "/api/enhance/path":
                            return self._json(ena.path(g("run")))
                        if path == "/api/enhance/attempts":
                            return self._json(ena.attempts(g("run"), g("cond"), g("idx") or 0))
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/tempo/"):
                        g = lambda k: (qs.get(k) or [None])[0]
                        tpa = app.tempo
                        if path == "/api/tempo/overview":
                            return self._json(tpa.overview(g("source")))
                        if path == "/api/tempo/runs":
                            return self._json(tpa.history(g("source")))
                        if path == "/api/tempo/job":
                            return self._json(tpa.job(g("run")))
                        if path == "/api/tempo/result":
                            return self._json(tpa.result(g("run"), g("cond"), g("cohort"), g("order"), g("ref")))
                        if path == "/api/tempo/segment":
                            return self._json(tpa.segment(g("run"), g("ch"), g("cond"), g("cohort"), g("order"), g("ref")))
                        if path == "/api/tempo/step":
                            return self._json(tpa.step(g("run"), g("goal"), g("cond"), g("cohort"), g("order"), g("ref")))
                        if path == "/api/tempo/row":
                            return self._json(tpa.row(g("run"), g("key")))
                        if path == "/api/tempo/ledger":
                            return self._json(tpa.ledger(g("run"), g("cond"), g("cohort"), g("order"), g("idx") or 0, g("ch"), g("item"), g("goal")))
                        if path == "/api/tempo/export.xlsx":
                            data, name = tpa.export(g("run"))
                            return self._send(200, data, XLSX_MIME, {"Content-Disposition": _attach(name)})
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/roadmap/"):
                        g = lambda k: (qs.get(k) or [None])[0]
                        filt = lambda: {k: g(k) for k in ("cohort", "order", "group", "seed")}
                        rma = app.roadmap
                        if path == "/api/roadmap/sources":
                            return self._json(rma.list_sources())
                        if path == "/api/roadmap/source":
                            return self._json(rma.source(g("id")))
                        if path == "/api/roadmap/policy":
                            return self._json(rma.policy(g("source")))
                        if path == "/api/roadmap/job":
                            return self._json(rma.job(g("id")))
                        if path == "/api/roadmap/result":
                            return self._json(rma.result(g("source"), g("preset") or "quick", mode=g("mode"), filt=filt()))
                        if path == "/api/roadmap/diff":
                            return self._json(rma.diff(g("a"), g("b")))
                        if path == "/api/roadmap/compare":
                            return self._json(rma.compare(g("a"), g("b"), g("preset") or "quick", g("mode"), filt()))
                        if path == "/api/roadmap/content":
                            return self._json(rma.content(g("source"), g("id"), g("preset") or "quick", g("mode"), filt()))
                        if path == "/api/roadmap/growth":
                            return self._json(rma.growth(g("source"), g("preset") or "quick", g("mode"), filt(),
                                                         g("gmode") or "current", g("x") or "time", g("t0"), g("t1"),
                                                         g("axis"), g("owner")))
                        if path == "/api/roadmap/item":
                            return self._json(rma.item(g("source"), g("id"), g("preset") or "quick", g("mode"), filt()))
                        if path == "/api/roadmap/bundles":
                            return self._json(rma.bundles())
                        m = re.fullmatch(r"/api/roadmap/bundle/([\w\-]+)", path)
                        if m:
                            return self._json(rma.bundle_get(m.group(1)))
                        m = re.fullmatch(r"/api/roadmap/file/([\w\-]+)\.xlsx", path)
                        if m:
                            data, name = rma.file(m.group(1))
                            safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", name)   # 머리글은 ASCII만
                            return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                              {"Content-Disposition": f"attachment; filename=\"{safe}\""})
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/content-policy/"):
                        g = lambda k: (qs.get(k) or [None])[0]
                        cpa = app.cpolicy
                        if path == "/api/content-policy/docs":
                            return self._json(cpa.list_docs(g("study")))
                        if path == "/api/content-policy/blank":
                            return self._json(cpa.blank_doc(g("study")))
                        m = re.fullmatch(r"/api/content-policy/bundle/([\w\-]+)", path)
                        if m:
                            return self._json(cpa._bundle_json(cpa._bundle(m.group(1), g("study"))))
                        m = re.fullmatch(r"/api/content-policy/doc/([\w\-]+)", path)
                        if m:
                            return self._json(cpa.doc_payload(m.group(1), g("study"), g("revision")))
                        m = re.fullmatch(r"/api/content-policy/diff/([\w\-]+)", path)
                        if m:
                            return self._json(cpa.diff(m.group(1), g("study"), g("a"), g("b")))
                        if path == "/api/content-policy/qplans":
                            return self._json(cpa.list_qplans(g("study"), g("policy")))
                        m = re.fullmatch(r"/api/content-policy/qplan/([\w\-]+)", path)
                        if m:
                            return self._json(cpa.get_qplan(m.group(1), g("revision"), g("study")))
                        m = re.fullmatch(r"/api/content-policy/run/(?:run:)?([a-f0-9]{12})", path)
                        if m:
                            return self._json({"snapshot": cpa.run_policy(m.group(1))})
                        if path == "/api/content-policy/export":
                            fmt = g("format") or "html"
                            b = {k: g(k) for k in ("study", "policy", "revision", "draft", "qplan", "qplan_revision", "run", "cand", "bundle")}
                            body = cpa.export(b, fmt)
                            name = re.sub(r"[^\w\-]", "_", f"policy_bundle_{b['bundle']}" if b.get("bundle") else
                                          f"policy_{b.get('policy')}_r{b.get('revision') or 'latest'}")
                            if fmt == "json":
                                return self._send(200, json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8"),
                                                  "application/json; charset=utf-8",
                                                  {"Content-Disposition": f"attachment; filename=\"{name}.json\""})
                            if fmt == "csv":
                                return self._send(200, body.encode("utf-8"), "text/csv; charset=utf-8",
                                                  {"Content-Disposition": f"attachment; filename=\"{name}_payout.csv\""})
                            return self._send(200, body.encode("utf-8"), "text/html; charset=utf-8",
                                              {"Content-Disposition": f"attachment; filename=\"{name}.html\""})
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/review/"):
                        g = lambda k: (qs.get(k) or [None])[0]
                        if path == "/api/review/criteria":
                            return self._json(app.review.list(g("study")))
                        m = re.fullmatch(r"/api/review/criteria/(\w+)", path)
                        if m:
                            return self._json(app.review.get(m.group(1), g("study")))
                        if path == "/api/review/runs":
                            app.studies.get(g("study"))
                            return self._json(app.review.runs(g("study")))
                        if path == "/api/review/examples":
                            return self._json(app.review.examples(g("study")))
                        if path == "/api/review/from_goal":
                            return self._json(app.review.from_goal(g("study"), g("goal")))
                        raise ApiError(404, "없는 주소")
                    if path == "/api/payout":
                        return self._json(app.payout_list((qs.get("study") or [None])[0]))
                    m = re.fullmatch(r"/api/payout/(\w+)", path)
                    if m:
                        return self._json(app.payout_get(m.group(1)))
                    if path == "/api/payout-result":
                        rid = (qs.get("rid") or [""])[0]
                        if not re.fullmatch(r"(run:[a-f0-9]{12}|example:\w+)", rid):
                            raise ApiError(400, "실행 ID가 올바르지 않습니다")
                        eid = (qs.get("exp") or [None])[0]
                        return self._json(app.payout_result(rid, (qs.get("currency") or [""])[0], eid))
                    if path == "/api/drafts":
                        return self._json(app.store.list_drafts((qs.get("study") or [None])[0]))
                    m = re.fullmatch(r"/api/drafts/(\w+)", path)
                    if m:
                        d = app.store.get_draft(m.group(1))
                        st = app.studies.get(d["study"])
                        cur = app.base_revision(d["study"])
                        d["base_changed"] = bool(d.get("base") and d["base"]["sha256"] != cur["sha256"])
                        return self._json({**d, "pack": merge_patch(st["baseline_pack"], d["patch"]),
                                           "base_pack": st["baseline_pack"], "current_base": cur})
                    if path == "/api/runs":
                        return self._json({"runs": app.store.list_runs(), "queue": app.queue_info()}
                                          if qs.get("with") == ["queue"] else app.store.list_runs())
                    m = re.fullmatch(r"/api/runs/(\w+)", path)
                    if m:
                        st = app.store.status(m.group(1))
                        req = app.store.run_dir(m.group(1)) / "spec.json"
                        spec = _read_json(req) if req.exists() else {}
                        st["changes"] = {k: c.get("patch") or {} for k, c in spec.get("candidates", {}).items()}
                        st["acceptance"] = spec.get("acceptance")
                        st["reference"] = (spec.get("reference") or {}).get("label")
                        st["queue"] = app.queue_info()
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
                    if path.startswith("/api/srcpolicy/"):
                        spa, sid = app.srcpolicy, b.get("source")
                        if path == "/api/srcpolicy/save":
                            return self._json(spa.save(sid, b))
                        if path == "/api/srcpolicy/state":
                            return self._json(spa.set_state(sid, b))
                        if path == "/api/srcpolicy/import/preview":
                            return self._json(spa.import_preview(sid, b))
                        if path == "/api/srcpolicy/import/apply":
                            return self._json(spa.import_apply(sid, b))
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/econ/"):
                        eca = app.econ
                        if path == "/api/econ/plan":
                            return self._json(eca.plan(b))
                        if path == "/api/econ/run":
                            return self._json(eca.run(b))
                        if path == "/api/econ/cancel":
                            return self._json(eca.cancel(b))
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/enhance/"):
                        ena = app.enhance
                        if path == "/api/enhance/calc":
                            return self._json(ena.calc(b))
                        if path == "/api/enhance/save":
                            return self._json(ena.save(b))
                        if path == "/api/enhance/apply":
                            return self._json(ena.apply(b))
                        if path == "/api/enhance/export.xlsx":
                            data, name = ena.export(b)
                            return self._send(200, data, XLSX_MIME, {"Content-Disposition": _attach(name)})
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/tempo/"):
                        tpa = app.tempo
                        if path == "/api/tempo/plan":
                            return self._json(tpa.plan(b))
                        if path == "/api/tempo/run":
                            return self._json(tpa.run(b))
                        if path == "/api/tempo/cancel":
                            return self._json(tpa.cancel(b))
                        if path == "/api/tempo/criteria":
                            return self._json(tpa.criteria(b))
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/roadmap/"):
                        rma = app.roadmap
                        if path == "/api/roadmap/upload":
                            return self._json(rma.upload(b))
                        if path == "/api/roadmap/run":
                            return self._json(rma.run(b))
                        if path == "/api/roadmap/cancel":
                            return self._json(rma.cancel(b))
                        if path == "/api/roadmap/plan":
                            return self._json(rma.plan(b))
                        if path == "/api/roadmap/check":
                            return self._json(rma.check(b))
                        if path == "/api/roadmap/bundle":
                            return self._json(rma.bundle_create(b))
                        raise ApiError(404, "없는 주소")
                    if path.startswith("/api/content-policy/"):
                        cpa = app.cpolicy
                        fn = {"/api/content-policy/doc": cpa.save_doc, "/api/content-policy/state": cpa.set_state,
                              "/api/content-policy/guide": cpa.guide, "/api/content-policy/overview": cpa.overview,
                              "/api/content-policy/impact": cpa.impact, "/api/content-policy/qplan": cpa.save_qplan,
                              "/api/content-policy/draft": cpa.make_draft, "/api/content-policy/compare": cpa.compare,
                              "/api/content-policy/compare-result": cpa.compare_result,
                              "/api/content-policy/import": cpa.import_doc}.get(path)
                        if not fn:
                            raise ApiError(404, "없는 주소")
                        return self._json(fn(b))
                    if path == "/api/policy":
                        rows = app.policy(b)
                        if b.get("format") == "csv":               # 기존 형식(첫 열 「재화 ID」·열 이름·순서 유지)
                            return self._csv(rows, f"policy_{b.get('study')}_draft.csv")
                        if b.get("format") == "csv_ext":           # 확장 형식: 목적·발동 조건·범위·관련 목표 포함
                            return self._csv(rows, f"policy_{b.get('study')}_draft_ext.csv", wb.WB_COLUMNS)
                        return self._json({"columns": COLUMNS, "ext_columns": wb.WB_COLUMNS, "rows": rows})
                    if path == "/api/flow/catalog":
                        # 표에서 찾기: 원본·저장한 변경안·지금 고치는 표(저장 안 함)의 값으로 목록을 만든다(데이터로만 읽음)
                        sid = b.get("study")
                        if sid not in STUDIES:
                            raise ApiError(400, "없는 게임입니다")
                        st = app.studies.get(sid)
                        src = "원본"
                        if isinstance(b.get("pack"), dict):
                            _sid, _st, patch = app.candidate_from_body({"study": sid, "pack": b["pack"]})
                            pk, src = merge_patch(st["baseline_pack"], patch), "지금 고치는 표(저장 안 함)"
                        elif b.get("draft"):
                            d = app.store.get_draft(b["draft"])
                            if d["study"] != sid:
                                raise ApiError(400, "다른 게임의 변경안입니다")
                            pk, src = merge_patch(st["baseline_pack"], d["patch"]), f"변경안 {d.get('project') or d['name']}"
                        else:
                            pk = st["baseline_pack"]
                        try:
                            cat = fl.catalog(pk, sid)
                        except (fl.FlowError, KeyError, TypeError, AttributeError, ValueError) as e:
                            raise ApiError(400, f"표의 값을 흐름으로 읽을 수 없어요: {e}")
                        cat["doc"]["name"] = str(STUDIES[sid]["label"])[:60]
                        return self._json({**cat, "study": sid, "game": (pk.get("pack") or {}).get("id") or sid,
                                           "label": STUDIES[sid]["label"], "values": src})
                    if path == "/api/drafts":
                        name = b.get("name")
                        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
                            raise ApiError(400, "초안 이름: 1~60자")
                        sid, st, patch = app.candidate_from_body(b)
                        v = app.validate(b)
                        d = app.store.save_draft(sid, name.strip(), patch, b.get("id"),
                                                 base=None if b.get("id") else app.base_revision(sid),
                                                 layout=_layout(b.get("layout")), extra=_editor(b.get("editor")))
                        return self._json({**d, "validation": v})
                    if path == "/api/projects":
                        name = b.get("name")
                        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
                            raise ApiError(400, "프로젝트 이름: 1~60자")
                        sid = b.get("study")
                        app.studies.get(sid)
                        d = app.store.save_draft(sid, name.strip(), {}, base=app.base_revision(sid), project=name.strip())
                        return self._json(d, 201)
                    if path == "/api/payout":
                        return self._json(app.payout_save(b), 201)
                    if path == "/api/payout/op":
                        return self._json(app.payout_op(b))
                    if path == "/api/payout/table":
                        return self._json(app.payout_table(b))
                    if path == "/api/payout/example":
                        return self._json(app.payout_example(b.get("study")), 201)
                    m = re.fullmatch(r"/api/payout/(\w+)/run", path)
                    if m:
                        return self._json(app.payout_run(m.group(1), b), 201)
                    m = re.fullmatch(r"/api/payout/(\w+)/decision", path)
                    if m:
                        return self._json(app.payout_decide(m.group(1), b), 201)
                    if path == "/api/flow/preview":
                        return self._json(fl.preview(b.get("doc")))
                    if path == "/api/flows":
                        return self._json(app.store.save_flow(b.get("doc"), b.get("id")), 201)
                    if path == "/api/graph":
                        return self._json(app.graph(b))
                    if path == "/api/origin-check":
                        return self._json(app.origin_check(b))
                    if path == "/api/graph/delete":
                        return self._json(app.graph_delete(b))
                    if path == "/api/quick":
                        return self._json(app.quick(b), 201)
                    if path == "/api/runs/preview":
                        return self._json(app.preview(b))
                    m = re.fullmatch(r"/api/runs/(\w+)/rerun", path)
                    if m:
                        return self._json(app.rerun(m.group(1)), 201)
                    m = re.fullmatch(r"/api/runs/(\w+)/cancel", path)
                    if m:
                        return self._json(app.runner.request_cancel(m.group(1)))
                    if path.startswith("/api/review/"):
                        rv_ = app.review
                        if path == "/api/review/criteria":
                            return self._json(rv_.save(b), 201)
                        m = re.fullmatch(r"/api/review/criteria/(\w+)/copy", path)
                        if m:
                            return self._json(rv_.copy(m.group(1), b.get("study")), 201)
                        if path == "/api/review/check":
                            return self._json(rv_.check(b))
                        if path == "/api/review/example_run":
                            return self._json(rv_.example_run(b), 201)
                        if path == "/api/review/evaluate":
                            return self._json(rv_.evaluate(b))
                        if path == "/api/review/wallet":
                            return self._json(rv_.wallet(b))
                        if path == "/api/review/wallet_detail":
                            return self._json(rv_.wallet_detail(b))
                        if path == "/api/review/price":
                            return self._json(rv_.price(b))
                        if path == "/api/review/design_project":
                            return self._json(app.design_project(b))
                        if path == "/api/review/from_goal":
                            return self._json(rv_.from_goal_run(b))
                        if path == "/api/review/changes":
                            return self._json(rv_.changes(b))
                        if path == "/api/review/growth_report":
                            return self._json(rv_.growth_report(b))
                        if path == "/api/review/cost_history":
                            return self._json(rv_.cost_history(b))
                        if path == "/api/review/apply_growth":
                            return self._json(app.apply_growth(b), 201)
                        if path == "/api/review/actions":
                            return self._json(rv_.actions(b))
                        if path == "/api/review/export.csv":
                            body = review_csv(rv_.export_rows(b), REVIEW_COLUMNS).encode("utf-8")
                            return self._send(200, body, "text/csv; charset=utf-8",
                                              {"Content-Disposition": "attachment; filename=\"review_compare.csv\""})
                        raise ApiError(404, "없는 주소")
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
                    m = re.fullmatch(r"/api/flows/(\w+)", path)
                    if m:
                        app.store.delete_flow(m.group(1))
                        return self._json({"ok": True})
                    m = re.fullmatch(r"/api/review/criteria/(\w+)", path)
                    if m:
                        return self._json(app.review.delete(m.group(1)))
                    raise ApiError(404, "없는 주소")
            except (ApiError, ReviewError) as e:
                return self._json({"error": str(e), **e.extra}, e.status)
            except PolicyError as e:
                return self._json({"error": "정책 문서 오류", "errors": e.errors}, 400)
            except fl.FlowError as e:
                return self._json({"error": "흐름 문서 오류", "errors": [{"message": m} for m in e.errors]}, 400)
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


def server_code_id():
    """growthsim 패키지(웹 서버 포함) 파이썬 코드의 해시. 같은 폴더에서 코드가 바뀌었는지(pull 뒤 예전 서버) 가린다."""
    h = hashlib.sha256()
    pkg = Path(__file__).resolve().parent.parent
    for f in sorted([*pkg.glob("*.py"), *pkg.glob("web/*.py")]):
        h.update(f.relative_to(pkg).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


SERVER_CODE = server_code_id()                              # 이 프로세스가 시작할 때 읽은 코드


def instance_id(data_dir):
    """설치 폴더 + 데이터 폴더 식별값. 같은 폴더에서 다시 실행했는지, 다른 사본이 포트를 쓰는지 가린다."""
    key = f"{ROOT.resolve()}|{Path(data_dir).resolve()}".lower() if os.name == "nt" else \
        f"{ROOT.resolve()}|{Path(data_dir).resolve()}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows의 SO_REUSEADDR는 다른 프로그램이 쓰는 포트에도 겹쳐 바인드되므로 끄고 배타 바인드를 쓴다
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def probe(host, port, inst, timeout=1.5):
    """포트 상태: free(아무도 안 씀) · ours(이 폴더의 시뮬레이터) · other_copy(다른 폴더의 시뮬레이터) · busy(다른 프로그램)."""
    h = "127.0.0.1" if host in ("0.0.0.0", "") else host
    try:
        with socket.create_connection((h, port), timeout=timeout):
            pass
    except OSError:
        return "free", None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # 시스템 프록시를 거치지 않는다
    try:
        with opener.open(f"http://{h}:{port}/api/health", timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception:
        return "busy", None
    if not isinstance(d, dict) or d.get("app") != "growthsim":
        return "busy", None
    return ("ours" if d.get("instance") == inst else "other_copy"), d


def _open_browser(url):
    print(f"브라우저를 엽니다: {url}", flush=True)
    try:
        if not webbrowser.open(url):
            print(f"[안내] 기본 브라우저를 열지 못했습니다. 브라우저 주소창에 {url} 를 넣어 주세요.", flush=True)
    except Exception as e:                                  # 브라우저가 없어도 서버는 계속 돈다
        print(f"[안내] 기본 브라우저를 열지 못했습니다({e}). 주소: {url}", flush=True)


def _port_error(kind, port, info=None):
    if kind == "other_copy":
        print(f"[오류] 포트 {port}를 다른 폴더의 CombatSimulator(프로세스 {info.get('pid')})가 쓰고 있습니다.\n"
              f"       그 창을 닫거나, 다른 포트로 실행하세요(예: Start-CombatSimulator.cmd {port + 1}).", file=sys.stderr, flush=True)
        return 3
    print(f"[오류] 포트 {port}를 다른 프로그램이 쓰고 있습니다(이 시뮬레이터가 아님).\n"
          f"       그 프로그램을 끄거나, 다른 포트로 실행하세요(예: Start-CombatSimulator.cmd {port + 1}).", file=sys.stderr, flush=True)
    return 2


def _stale_busy(host, port, info):
    """예전 서버에 진행 중·대기 실행이 있는지. 예전 버전은 busy 필드가 없어 실행 목록으로 확인한다."""
    if "busy" in info:
        return bool(info["busy"])
    h = "127.0.0.1" if host in ("0.0.0.0", "") else host
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{h}:{port}/api/runs?with=queue", timeout=3) as r:
            q = json.loads(r.read().decode("utf-8")).get("queue") or {}
        return bool(q.get("running") or q.get("queued"))
    except Exception:
        return False


def _replace_stale(host, port, inst, info):
    """같은 폴더의 서버가 예전 코드(pull 전)로 떠 있으면: 진행 중 실행이 없을 때만 그 프로세스를 끄고 새로 띄운다.
    예전 서버는 새 화면(정적 파일은 디스크에서 바로 읽음)이 부르는 API를 몰라 「없는 주소」를 낸다."""
    pid = info.get("pid")
    print(f"이 폴더의 시뮬레이터(프로세스 {pid})가 업데이트 전 코드로 실행 중입니다.", flush=True)
    if _stale_busy(host, port, info):
        print("[오류] 그 서버에서 실행이 진행 중이거나 대기 중이라 자동으로 끄지 않습니다.\n"
              "       실행이 끝난 뒤 그 서버 창을 닫고 Start-CombatSimulator.cmd를 다시 실행하세요.", file=sys.stderr, flush=True)
        return "stale_busy", info
    if not isinstance(pid, int) or pid == os.getpid():
        return "ours", info
    try:
        os.kill(pid, signal.SIGTERM)                        # Windows에서는 TerminateProcess
    except OSError as e:
        print(f"[오류] 예전 서버를 끄지 못했습니다({e}). 그 서버 창을 닫고 다시 실행하세요.", file=sys.stderr, flush=True)
        return "stale_busy", info
    for _ in range(40):
        time.sleep(0.25)
        kind, info2 = probe(host, port, inst, timeout=0.5)
        if kind == "free":
            print("예전 서버를 끄고 새 코드로 시작합니다.", flush=True)
            return "free", None
    print("[오류] 예전 서버가 꺼지지 않습니다. 그 서버 창을 닫고 다시 실행하세요.", file=sys.stderr, flush=True)
    return "stale_busy", info


AUTO_PORT_SPAN = 20


def _auto_port(host, port, inst):
    """원클릭 실행에서 포트를 직접 정하지 않았을 때 쓸 포트: port부터 AUTO_PORT_SPAN개 중
    이 폴더의 시뮬레이터가 이미 돌고 있는 포트(다시 누름) → 없으면 기본 포트가 비었거나 이 폴더 서버면 그대로 →
    아니면 첫 빈 포트. 모두 막혀 있으면 None. 반환 (포트, 건너뛴 포트 [(포트, 종류)])."""
    seen = []
    for p in range(port, min(port + AUTO_PORT_SPAN, 65536)):
        kind, _ = probe(host, p, inst, timeout=0.7)
        if kind == "ours":
            return p, [x for x in seen if x[1] != "free"]
        seen.append((p, kind))
    if seen and seen[0][1] == "free":
        return port, []
    if seen and seen[0][1] == "busy":                       # 같은 폴더 사본이 막 뜨는 중(두 번 누름)일 수 있다
        for _ in range(6):
            time.sleep(0.5)
            if probe(host, port, inst)[0] != "busy":
                return port, []
    used = [x for x in seen if x[1] != "free"]
    return next((p for p, k in seen if k == "free"), None), used


def serve(host="127.0.0.1", port=8765, data_dir="webdata", workers=1, open_browser=False, legacy=False, auto_port=False, fixtures=False):
    """서버 실행. open_browser=True면 준비된 뒤 기본 브라우저를 열고, 같은 폴더의 시뮬레이터가 이미 그 포트에서
    돌고 있으면 새로 띄우지 않고 브라우저만 연다. 단 그 서버가 예전 코드(pull 전)면 진행 중 실행이 없을 때 끄고 새로 띄운다.
    auto_port=True(포트를 직접 정하지 않은 원클릭 실행)면 기본 포트를 다른 프로그램·다른 사본이 쓸 때 이어지는 빈 포트로 연다.
    반환값: 0 정상 · 2 다른 프로그램이 포트 사용 · 3 다른 사본이 포트 사용 · 4 서버 시작 실패 · 5 예전 서버를 끌 수 없음."""
    inst = instance_id(data_dir)
    if open_browser and auto_port:
        chosen, used = _auto_port(host, port, inst)
        if chosen is None:
            print(f"[오류] 포트 {port}~{port + AUTO_PORT_SPAN - 1}을 모두 다른 프로그램이 쓰고 있습니다.\n"
                  f"       쓰지 않는 프로그램을 끄거나 다른 포트로 실행하세요(예: Start-CombatSimulator.cmd 9000).",
                  file=sys.stderr, flush=True)
            return 2
        if chosen != port:
            why = ", ".join(f"{p}({'다른 폴더의 CombatSimulator' if k == 'other_copy' else '다른 프로그램'})" for p, k in used)
            print(f"[안내] 포트 {why}가 사용 중이라 포트 {chosen}로 엽니다. 주소: http://127.0.0.1:{chosen}/", flush=True)
        port = chosen
    url = f"http://{'localhost' if host == '0.0.0.0' else host}:{port}/"
    if open_browser:
        kind, info = probe(host, port, inst)
        if kind == "busy":                                  # 같은 폴더 사본이 막 뜨는 중일 수 있다(두 번 누름)
            for _ in range(16):
                time.sleep(0.5)
                kind, info = probe(host, port, inst)
                if kind != "busy":
                    break
        if kind == "ours" and info.get("code") != server_code_id():
            kind, info = _replace_stale(host, port, inst, info)
            if kind == "stale_busy":
                return 5
        if kind == "ours":
            print(f"이 폴더의 시뮬레이터가 이미 실행 중입니다(프로세스 {info.get('pid')}). 새로 띄우지 않고 브라우저만 엽니다.",
                  flush=True)
            _open_browser(url)
            return 0
        if kind in ("busy", "other_copy"):
            return _port_error(kind, port, info)
    try:
        httpd = _Server((host, port), None)
    except OSError as e:
        if open_browser:                                    # 거의 동시에 두 번 눌러 다른 쪽이 먼저 바인드한 경우
            for _ in range(20):
                kind, info = probe(host, port, inst)
                if kind == "ours":
                    print("이 폴더의 시뮬레이터가 방금 먼저 시작했습니다. 브라우저만 엽니다.", flush=True)
                    _open_browser(url)
                    return 0
                if kind == "other_copy":
                    return _port_error(kind, port, info)
                time.sleep(0.5)
            if kind == "busy":
                return _port_error(kind, port)
        print(f"[오류] {host}:{port}에서 서버를 열 수 없습니다: {e}", file=sys.stderr, flush=True)
        return 2 if open_browser else 4
    try:
        app = App(Path(data_dir), workers)
        app.legacy = bool(legacy)                           # 45차: 기본은 이전 화면 쓰기 차단(읽기 전용 보관)
        app.fixtures = bool(fixtures or legacy)             # 51차: 기본은 마영전 원본만 목록에 보인다
        app.legacy_ui = bool(legacy)                        # 호환 모드는 예전 첫 화면(legacy.html)을 연다(이전 화면 회귀 시험용)
        httpd.RequestHandlerClass = make_handler(app)
        app.runner.start()
    except Exception:
        httpd.server_close()
        traceback.print_exc()
        print("[오류] 서버 시작 실패: 위 오류 내용을 확인하세요.", file=sys.stderr, flush=True)
        return 4
    print(f"성장·보상 분석 UI: {url}  (데이터 {Path(data_dir).resolve()})", flush=True)
    if open_browser:
        def _when_ready():
            for _ in range(100):
                if probe(host, port, inst)[0] == "ours":
                    _open_browser(url)
                    print("이 창을 닫으면 서버가 꺼집니다.", flush=True)
                    return
                time.sleep(0.1)
            print(f"[오류] 서버가 응답하지 않습니다. 주소: {url}", file=sys.stderr, flush=True)
        threading.Thread(target=_when_ready, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0
