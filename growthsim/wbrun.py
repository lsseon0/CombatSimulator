"""39차 엑셀 원본 실행: 원본 컴파일 → 표본 실행(캐시·재개) → 목표·콘텐츠·품목·단계 집계 → 전후 비교.

- 원본은 packs/workbook의 엑셀이나 사용자가 올린 엑셀이다. 전투 기반(비경제) 파일은 기본 정보 표의 combat_base 이름으로
  packs/workbook 안에서만 찾는다(사용자 입력을 경로로 열지 않는다). 해시가 다르면 오류다.
- 표본 기록은 엔진(GrowthSim/CampaignSim)이 낸 값(goal_result·원장·로그·투자 추적)만 옮긴다. 집계는 이 기록만 쓴다.
- 장비 우선(gear_first)·선택 우선(choice_first)은 같은 비교군·시드·표본 번호로 짝을 맞춘다(지연 쌍).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .growth import GrowthSim
from .pack import variant_settings
from .stats import percentile
from .workbook import compile_book

ROOT = Path(__file__).resolve().parents[1]
WB_DIR = ROOT / "packs" / "workbook"
ENGINE = "wbrun/10"         # 48차(10): 상태 전이(glog)·활동(acts)·접속 시작(ses) 기록, 첫 회차 종료 사유. 행동은 9와 같다. 9: 하루 단위 실행은 남은 분을 대기로 흘려 요청 일수 = 접속 일수. 47차(8): 강화 실패 되돌림 기록(back)·결제 횟수. 47차: 초기 보유(기초 잔고)·변환(교환·제작·분해·개봉)·확률 결과표·확률 강화 단계·요청/실제 종료·대기 기록.          # 41차: 거래 원장(tx)·지급 확률·시뮬레이션 시간 기록 추가(행동은 그대로). 40차: 확률 실행 전승 결함 수정(3) + 장비 우선 비용 보호·마감 압박 선택(4) + 회차별 해금 이력(5). 이전 판 결과는 재사용하지 않는다
RECORD = 2                  # 51차: 콘텐츠 첫 성공 시각에 대기 분을 넣었다(행동·원장은 그대로). 결과 화면의 표본 재사용만 가른다
SETTLE = "fixed_point"      # 같은 시각 고정점 정산(실행 식별에 넣는다)
MODES = {"prob": "원본 확률", "fixed": "성공 고정(100%)"}
EXAMPLES = [
    ("expansion", "last_light_expansion_39.xlsx", "마지막 등대 확장판(96개) · 첫 실행본"),
    ("economy", "last_light_economy_41.xlsx", "마지막 등대 경제 실험판 · 가설 성장 3종(무기 강화·스킬 레벨·장비 옵션)"),
    ("expansion_adj", "last_light_expansion_39_adjusted.xlsx", "마지막 등대 확장판 · 병목 조정안"),
    ("base", "last_light_base_39.xlsx", "마지막 등대 기준판(43개, 1.2.0 동결)"),
    ("check_B", "last_light_check_B.xlsx", "검산판 B · 폐갱 구조 8분·기술점 2"),
    ("check_C", "last_light_check_C.xlsx", "검산판 C · 폐갱 구조 7분·기술점 2"),
    ("check_D", "last_light_check_D.xlsx", "검산판 D · 폐갱 구조 7분·기술점 1"),
    ("errors", "last_light_expansion_39_errors.xlsx", "오류 검증용 사본(일부러 틀린 셀)"),
    ("heroes_kr_route_a", "heroes_kr_route_a_51.xlsx", "마영전 KR 비시즌 경로 A · 90레벨 시작(51차 가설: 여정의 인장·달력·귀속 골드·입장 능력치·방어구 다섯 부위)"),
    ("heroes_kr_route_b", "heroes_kr_route_b_51.xlsx", "마영전 KR 비시즌 경로 B · 영웅의 길 시즌 3 완료 직후 120레벨(51차 가설)"),
    ("heroes_kr", "heroes_kr_econ_47.xlsx", "마영전 KR 90~115 · 경제 실험 원본(47차, 공식 값 + 근거를 단 가정)"),
    ("heroes_kr_first", "heroes_kr_first_48.xlsx", "마영전 KR 90~115 · 첫 회차 전체(48차 가설, 90레벨 시작 → 115레벨 첫 주력 장비)"),
    ("heroes_kr_supply", "heroes_kr_supply_50.xlsx", "마영전 KR 90~115 · 첫 회차, 보급 장비 경로(50차 가설, 레벨마다 공식 +12 장비 → 오르나 무기 +15)"),
    ("heroes_kr_46", "heroes_kr_90_115.xlsx", "마영전 KR 90~115 · 46차 공식 검산 팩(경로 A·D 검산)"),
    ("heroes_kr_route_a_52", "heroes_kr_route_a_52.xlsx", "마영전 KR 경로 A · 90레벨에서 시작, 이벤트 없음(52차: 출정 횟수·허가증·코어·쿠폰 비교)"),
    ("heroes_kr_route_b_52", "heroes_kr_route_b_52.xlsx", "마영전 KR 경로 B · 영웅의 길 완료 직후 120레벨(52차: 기사단 하루 1회로 정정)"),
    ("heroes_kr_route_c_52", "heroes_kr_route_c_52.xlsx", "마영전 KR 경로 C · 120레벨에서 영웅의 도약 시즌3을 받음(52차: 와드네 여섯 부위 초급·중급 승급)"),
]
# 51차: 마영전이 아닌 가상 게임 예시. 앱 목록에서는 뺐고, 회귀 시험과 이 파일로 만든 예전 결과를 다시 열 때만 쓴다(파일·ID는 그대로)
FIXTURES = ("expansion", "economy", "expansion_adj", "base", "check_B", "check_C", "check_D", "errors")
COHORTS = ("novice_25", "expert_25", "novice_50", "expert_50")
ORDERS = ("gear_first", "choice_first")
ORDER_NAMES = {"gear_first": "장비 우선", "choice_first": "선택 우선"}
TRACK_ITEMS_MAX = 40


class SourceError(Exception):
    pass


# ---------------------------------------------------------------- 원본
def combat_for(info):
    name = Path(str(info.get("combat_base") or "")).name
    if not name or not name.endswith(".json"):
        raise SourceError("기본 정보 표의 전투 기반 파일(combat_base)이 비어 있습니다")
    files = {p.name: p for p in WB_DIR.glob("combat_*.json")}
    if name not in files:
        raise SourceError(f"전투 기반 파일 「{name}」은 앱에 없습니다(허용: {', '.join(sorted(files))})")
    data = files[name].read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if info.get("combat_sha") and info["combat_sha"] != sha:
        raise SourceError(f"전투 기반 파일 해시가 다릅니다: 엑셀 {info['combat_sha'][:12]} · 앱 {sha[:12]}")
    return json.loads(data)


def read_info(data):
    from .workbook import _Errs, read_rows
    from .xlsx import read_book
    book = read_book(data)
    errs = _Errs()
    rows = read_rows(book, "info", errs)
    return {r["v"].get("field"): r["v"].get("value") for r in rows if r["v"].get("field")}


def compile_source(data: bytes):
    """엑셀 바이트 → 컴파일 결과(+원본 해시). 전투 기반을 찾지 못하면 그 이유를 오류 한 줄로 돌려준다."""
    sha = hashlib.sha256(data).hexdigest()
    try:
        info = read_info(data)
        combat = combat_for(info)
    except SourceError as e:
        return {"source_sha": sha, "pack": None, "errors": [{"severity": "error", "table": "info", "sheet": "기본정보",
                                                            "message": str(e), "fix": "앱이 제공한 예시 파일의 기본 정보 표를 그대로 두세요"}],
                "warnings": [], "summary": None, "info": {}}
    except Exception as e:  # 표를 못 읽음(xlsx 오류 등)
        return {"source_sha": sha, "pack": None, "errors": [{"severity": "error", "message": str(e),
                                                            "fix": "매크로 없는 .xlsx로 저장했는지 확인하세요"}],
                "warnings": [], "summary": None, "info": {}}
    res = compile_book(data, combat)
    res["source_sha"] = sha
    return res


# ---------------------------------------------------------------- 표본 하나
def _cyc_t(starts, t):
    """활동 시작 시각 t가 속한 회차."""
    c = 1
    for k, st in starts.items():
        if st is not None and st <= t + 1e-9 and k > c:
            c = k
    return c


def sample_record(sim, pack):
    """엔진 결과 → 집계용 기록. 시각은 전역 분(t)과 회차(cyc)를 함께 둔다."""
    goals = {}
    starts = {int(k): v for k, v in sim.cycle_starts.items()}
    for gid in pack.get("goals", {}):
        r = sim.goal_result(gid)
        g = pack["goals"][gid]
        cyc = g.get("cycle")
        # 전역 분은 엔진의 원시 달성 시각(goal_track). goal_result의 times는 회차 기한이면 이미 회차 분이라
        # 거기서 회차 시작을 다시 빼면 두 번 빠진다(40차 B). 회차 분은 여기서 한 번만 뺀다.
        raw = (sim.goal_track.get(gid) or {}).get("achieved") if hasattr(sim, "goal_track") else None
        at = raw[0] if raw else None
        st0 = starts.get(cyc or 1, 0.0) if cyc else 0.0
        goals[gid] = {"ok": bool(r.get("achieved")), "st": r.get("status"), "cen": bool(r.get("censored")),
                      "asg": r.get("assigned", True), "ent": r.get("entered", True),
                      "t": at,
                      # 회차 목표를 그 회차 시작 전에 이미 충족(이월): 회차 분 0, pre = True
                      "tc": (max(0.0, at - st0) if st0 is not None else None) if at is not None else None,
                      "pre": bool(cyc and at is not None and st0 is not None and at < st0 - 1e-9),
                      "cause": r.get("cause"), "short": r.get("cause_short") or r.get("short_by")}
    att, suc = Counter(), Counter()
    first = {}
    cfirst = {}                                # 42차: 회차별 첫 성공(이전 회차 성공을 새 회차 결과로 다시 세지 않는다)
    marks = []
    # 51차: 시각은 활동 기록의 시작 분 + 소요 분(대기 포함)이다. 소요 분만 더하면 대기가 있는 실행에서 실제보다 이르게 나온다
    ends = iter([a[0] + a[1] for a in getattr(sim, "act_log", [])])
    whole = len(getattr(sim, "act_log", [])) == sum(1 for e in sim.log if e[0] in pack["contents"])
    t = 0.0
    for e in sim.log:
        t = next(ends) if whole and e[0] in pack["contents"] else t + e[3]
        if e[0] not in pack["contents"]:
            marks.append([e[0], e[1], round(t, 2)])       # 회차 전환 등 표시 행: 전투(시도·성공)가 아니다
            continue
        c, ok = e[0], e[1] is True
        att[c] += 1
        if ok:
            suc[c] += 1
            if c not in first:
                first[c] = t
            cf = cfirst.setdefault(str(_cyc_t(starts, t - e[3])), {})
            if c not in cf:
                cf[c] = t
    inv = {}
    invo = []                                  # 40차 G: 소유자별 투자 [시각, 소유자, 투자] (같은 투자도 캐릭터마다 따로)
    seen_acc = set()
    for a, tr in sim.track.items():
        for iid, d in tr.items():
            v = d.get("invested")
            v = v[0] if isinstance(v, tuple) else v
            if v is not None and (iid not in inv or v < inv[iid]):
                inv[iid] = v
            if v is not None:
                if (pack["investments"].get(iid) or {}).get("scope") == "account":
                    if iid in seen_acc:
                        continue
                    seen_acc.add(iid)
                    invo.append([round(v, 2), "account", iid])
                else:
                    invo.append([round(v, 2), a, iid])
    invo.sort(key=lambda x: (x[0], x[1], x[2]))
    earn, spend = Counter(), Counter()
    for (tt, _s, src, cur, q) in sim.ledger_in:
        earn[f"{cur}|{src}"] += q
    for (tt, _s, iid, cur, q) in sim.ledger_out:
        spend[f"{cur}|{iid}"] += q
    unl = {c: (v[0] if isinstance(v, tuple) else v) for c, v in sim.unlocked.items()}
    tx = transactions(sim)
    return {"group": sim.group, "cycles": sim.cycle, "play": sim.play, "starts": {str(k): v for k, v in sim.cycle_starts.items()},
            "goals": goals, "att": dict(att), "suc": dict(suc), "first": first, "cfirst": cfirst, "marks": marks, "inv": inv, "unl": unl,
            "invo": invo,
            # 40차 B: 해금 이력 [시각, 콘텐츠, 회차] — 회차 초기화로 다시 잠겨도 이전 회차 해금이 남는다
            "unlh": [[round(t, 2), c, cyc] for (t, c, cyc) in getattr(sim, "unlock_log", [])],
            # 변형 장착 이력 [시각, 액터, 묶음, 장착한 변형]: 같은 묶음의 다음 장착이 이전 변형의 해제다
            "eq": [[round(t, 2), a, g, m] for (t, a, g, m) in getattr(sim, "mod_hist", [])],
            # 40차 H: 회차별 장부(기초 + 유입 − 지출 ± 환전 = 기말)와 상한 때문에 받지 못한 양(지급 시도 − 실제 수령)
            "cyl": sim.cycle_ledger() if hasattr(sim, "cycle_ledger") else None,
            "ovf": [[round(t, 2), c, q] for (t, c, q) in getattr(sim, "overflow_log", [])],
            "earn": dict(earn), "spend": dict(spend),
            "lin": [[round(a, 2), c, q] for (a, _s, _src, c, q) in sim.ledger_in],
            "lout": [[round(a, 2), c, q] for (a, _s, _i, c, q) in sim.ledger_out],
            "bal": {k: v for k, v in sim.bal.items() if v},
            # 42차: 독립 기초 잔고(이월)와 종료 시각 뒤에 끝나 정산하지 않은 활동(감사용)
            "open": {k: v for k, v in sim.opening.items() if v},
            "cut": getattr(sim, "cut", None),
            # 보유품(설계도·통행증 등): 소비하지 않는다. 처음 얻은 시각과 출처만 남는다
            "hold": {it: [round(t, 2), src] for (t, src, it) in sim.ledger_items},
            # 41차: 거래 원장 — 엔진이 처리한 순서 그대로 [분, 0 지급·1 소비, 출처 콘텐츠·규칙 또는 성장 항목, 품목, 수량, 캐릭터, 회차]
            "tx": tx,
            # 41차: 회차 진입 때 초기화한 신규 성장 [분, 회차, 항목 수]
            "gres": [[round(a, 2), c, n] for (a, c, n) in getattr(sim, "growth_resets", [])],
            # 41차: 신규 성장 단계의 [캐릭터, 항목, 조건 충족(열림) 분, 비용 충족 분, 투자 분]
            "gtr": _growth_track(sim, pack),
            # 47차: 요청 시간과 실제 종료(사유·접속 수·달력 일수·관측 안 된 구간), 대기(할 활동 없음), 변환·확률 결과 횟수
            "end": getattr(sim, "end_info", None),
            "idle": [list(x) for x in getattr(sim, "idle_log", [])],
            "conv": dict(getattr(sim, "conv_total", {}) or {}),
            "draws": {f"{k}#{i}": n for (k, i), n in sorted((getattr(sim, "conv_draws", {}) or {}).items())},
            "rdraws": {f"{k}#{i}": n for (k, i), n in sorted((getattr(sim, "rule_draws", {}) or {}).items())},
            "enh": {k: dict(v) for k, v in (getattr(sim, "enh", {}) or {}).items()},
            "back": [[t, i, list(u), a, n] for (t, i, u, a, n) in getattr(sim, "back_log", [])],
            # 48차: 상태 전이 [원장 순번, 분, 캐릭터, 종류, 대상, 부가] · 활동 [시작, 소요, 콘텐츠, 성공, 원장 순번, 접속] ·
            # 접속 시작 분. 목표 최초 달성·시점 보유·챕터 경계를 저장된 기록만으로 다시 집계한다
            "glog": [list(x) for x in getattr(sim, "glog", [])],
            "acts": [list(x) for x in getattr(sim, "act_log", [])],
            "ses": [round(x, 4) for x in getattr(sim, "session_starts", [])], **sim.rules_record()}


def _growth_track(sim, pack):
    out = []
    invs = pack["investments"]
    for a, tr in sim.track.items():
        for iid, d in tr.items():
            if not (invs.get(iid) or {}).get("growth_system"):
                continue
            ts = []
            for k in ("prereq_met", "investable", "invested"):
                v = d.get(k)
                v = v[0] if isinstance(v, tuple) else v
                ts.append(None if v is None else round(v, 4))
            if any(x is not None for x in ts):
                out.append([a] + [iid] + ts)
    out.sort(key=lambda x: (str(x[0]), x[1]))
    return out


def transactions(sim):
    """엔진의 지급·소비 장부(ledger_in·ledger_out)를 실제 처리 순서(_lseq)대로 한 줄씩 합친다."""
    ins, outs = iter(sim.ledger_in), iter(sim.ledger_out)
    meta = getattr(sim, "_lmeta", None) or []
    out = []
    for n, k in enumerate(sim._lseq):
        t, _s, src, cur, q = next(ins) if k == 0 else next(outs)
        a, cy = meta[n] if n < len(meta) else (None, None)
        out.append([round(t, 4), k, src, cur, q, a, cy])
    return out


def run_mode(x):
    """외부 입력의 실행 모드를 한 번만 정규화한다. 확률 = 원본 확률, 성공 고정만 100%.
    구 호출부 호환: None·False·빈 값은 확률, True는 성공 고정. 그 밖의 값은 오류."""
    if x is None or x is False or x == "" or x == "prob" or x == "probability":
        return "prob"
    if x is True or x == "fixed":
        return "fixed"
    raise SourceError(f"알 수 없는 실행 모드입니다: {x!r} (허용: prob·fixed)")


def run_sample(pack, cohort, order, seed, idx, mode="prob"):
    mode = run_mode(mode)
    st = variant_settings(pack, settle=SETTLE,
                          choice_order=order if pack["policies"].get("gear_first_investments") else None)
    if mode == "fixed":
        pack = _fixed_success(pack)
    sim = GrowthSim(pack, cohort, st, seed=seed, run_index=idx).run()
    return sample_record(sim, pack)


_FIXED = {}


def _fixed_success(pack):
    """성공 고정 사본. id(pack)만으로 찾지 않는다: 같은 객체일 때만 재사용한다(id 재사용으로 다른 팩이 섞이지 않게)."""
    hit = _FIXED.get(id(pack))
    if hit is not None and hit[0] is pack:
        return hit[1]
    import copy
    q = copy.deepcopy(pack)
    q["combat"]["max_rate"] = 1.0
    for pr in q["profiles"].values():
        for c in pr["success"]:
            pr["success"][c] = 1.0
    _FIXED.clear()
    _FIXED[id(pack)] = (pack, q)
    return q


_WPACK = {}


def _winit(pack):
    _WPACK["p"] = pack


def _wtask(args):
    cohort, order, seed, idx, mode = args
    return (cohort, order, seed, idx), run_sample(_WPACK["p"], cohort, order, seed, idx, mode)


# ---------------------------------------------------------------- 작업(진행률·재개·캐시)
def plan_key(pack_sha, cohort, order, seed, idx, mode):
    """실행 식별: 엔진·기록 판, 팩 해시(내용·전투 기반·정책·회차 한도 포함), 정산, 비교군, 순서, 시드, 번호, 실행 모드."""
    return f"{ENGINE}.{RECORD}|{pack_sha}|{SETTLE}|{cohort}|{order}|{seed}|{idx}|{run_mode(mode)}"


def spec_mode(spec):
    return run_mode((spec or {}).get("success"))


class Cache:
    """표본 기록 캐시: 데이터 폴더/roadmap_cache/<팩 해시>.jsonl. 같은 팩·조건·시드·번호는 다시 돌리지 않는다."""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.mem = {}

    def _file(self, pack_sha):
        return self.root / f"{pack_sha[:24]}.jsonl"

    def load(self, pack_sha):
        if pack_sha in self.mem:
            return self.mem[pack_sha]
        d = {}
        f = self._file(pack_sha)
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                try:
                    k, v = json.loads(line)
                    d[k] = v
                except (ValueError, TypeError):
                    continue                     # 중단으로 잘린 마지막 줄은 버리고 다시 돌린다
        self.mem[pack_sha] = d
        return d

    def add(self, pack_sha, key, rec):
        with self.lock:
            self.load(pack_sha)[key] = rec
            with self._file(pack_sha).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps([key, rec], ensure_ascii=False, separators=(",", ":")) + "\n")


class Job:
    def __init__(self, jid, source, spec, total):
        self.id, self.source, self.spec, self.total = jid, source, spec, total
        self.done = 0
        self.cached = 0
        self.state = "running"
        self.error = None
        self.started = time.time()
        self.finished = None
        self.cancel = False

    def status(self):
        return {"id": self.id, "source": self.source, "spec": self.spec, "total": self.total, "done": self.done,
                "cached": self.cached, "state": self.state, "error": self.error,
                "elapsed": round((self.finished or time.time()) - self.started, 1)}


def expand_spec(spec):
    cohorts = [c for c in spec.get("cohorts") or COHORTS if c in COHORTS]
    orders = [o for o in spec.get("orders") or ORDERS if o in ORDERS]
    seeds = [int(s) for s in spec.get("seeds") or [4101, 4102, 4103]]
    n = int(spec.get("n") or 100)
    if not cohorts or not orders or not seeds or n <= 0:
        raise SourceError("비교군·투자 순서·시드·표본 수가 비어 있습니다")
    if n > 300 or len(seeds) > 5:
        raise SourceError("표본은 시드당 300명, 시드 5개까지입니다")
    return [(c, o, s, i) for c in cohorts for o in orders for s in seeds for i in range(n)]


def run_job(job, pack, pack_sha, cache, workers=1):
    try:
        success = spec_mode(job.spec)
    except SourceError as e:
        job.state, job.error, job.finished = "failed", str(e), time.time()
        return
    have = cache.load(pack_sha)
    todo = []
    for (c, o, s, i) in expand_spec(job.spec):
        if plan_key(pack_sha, c, o, s, i, success) in have:
            job.done += 1
            job.cached += 1
        else:
            todo.append((c, o, s, i, success))
    try:
        if workers > 1 and len(todo) > 40:
            with ProcessPoolExecutor(max_workers=workers, initializer=_winit, initargs=(pack,)) as ex:
                for (c, o, s, i), rec in ex.map(_wtask, todo, chunksize=8):
                    cache.add(pack_sha, plan_key(pack_sha, c, o, s, i, success), rec)
                    job.done += 1
                    if job.cancel:
                        break
        else:
            for (c, o, s, i, sc) in todo:
                if job.cancel:
                    break
                cache.add(pack_sha, plan_key(pack_sha, c, o, s, i, sc), run_sample(pack, c, o, s, i, sc))
                job.done += 1
        job.state = "cancelled" if job.cancel and job.done < job.total else "done"
    except Exception as e:  # noqa: BLE001 — 진행 상태로 돌려준다
        job.state, job.error = "failed", f"{type(e).__name__}: {e}"
    job.finished = time.time()


def records(cache, pack_sha, spec):
    """spec의 모든 표본 기록. 하나라도 없으면 None(미완료 배치를 완료로 쓰지 않는다)."""
    success = spec_mode(spec)
    have = cache.load(pack_sha)
    out = []
    for (c, o, s, i) in expand_spec(spec):
        r = have.get(plan_key(pack_sha, c, o, s, i, success))
        if r is None:
            return None
        out.append(((c, o, s, i), r))
    return out


# ---------------------------------------------------------------- 모집단(필터) — 모든 화면·비교·묶음이 이 한 곳을 쓴다
FILTER_KEYS = ("cohort", "order", "group", "seed")


def norm_filter(f):
    """필터 정규화: 빈 값은 「전체」. 알 수 없는 비교군·순서는 오류(조용히 전체로 바꾸지 않는다)."""
    f = f or {}
    out = {}
    for k in FILTER_KEYS:
        v = f.get(k)
        out[k] = None if v in (None, "", "all") else str(v)
    if out["cohort"] and out["cohort"] not in COHORTS:
        raise SourceError(f"없는 비교군입니다: {out['cohort']}")
    if out["order"] and out["order"] not in ORDERS:
        raise SourceError(f"없는 투자 순서입니다: {out['order']}")
    return out


def select(recs, filt=None):
    f = norm_filter(filt)
    return [(k, r) for k, r in recs if (not f["cohort"] or k[0] == f["cohort"]) and (not f["order"] or k[1] == f["order"])
            and (not f["seed"] or str(k[2]) == f["seed"]) and (not f["group"] or r.get("group") == f["group"])]


# ---------------------------------------------------------------- 집계
def _dist(vals):
    v = sorted(x for x in vals if x is not None)
    return {"n": len(v), "p50": percentile(v, 0.5) if v else None, "p90": percentile(v, 0.9) if v else None}


def aggregate(pack, road, recs, filt=None):
    """기록만으로 집계. filt: {"cohort":…, "order":…, "group":…}"""
    sel = select(recs, filt)
    n = len(sel)
    goals = []
    for gid, g in pack.get("goals", {}).items():
        asg = [r["goals"][gid] for _k, r in sel if r["goals"].get(gid, {}).get("asg", True)]
        ent = [x for x in asg if x.get("ent", True)]
        obs = [x for x in ent if not x["cen"]]
        ok = [x for x in obs if x["ok"]]
        dt = g.get("design_target") or {}
        rate = (len(ok) / len(obs)) if obs else None
        verdict = "기준 미설정" if dt.get("min") is None else ("미관측" if rate is None else
                                                               ("충족" if rate >= dt["min"] else "미달"))
        causes = Counter(x.get("cause") or x["st"] for x in obs if not x["ok"])
        short = Counter()
        for x in obs:
            if not x["ok"]:
                for cur, q in (x.get("short") or {}).items():
                    short[cur] += 1
        goals.append({"id": gid, "name": g["name"], "stage": g.get("roadmap_stage"), "axis": g.get("axis"),
                      "need": g.get("need") or "required", "cycle": g.get("cycle"), "actor": g.get("actor"),
                      "group": g.get("group"), "deadline": (g.get("deadline") or {}).get("value"),
                      "deadline_unit": (g.get("deadline") or {}).get("unit"),
                      "targets": len(asg), "entered": len(ent), "observed": len(obs), "unobserved": len(ent) - len(obs),
                      "not_entered": len(asg) - len(ent), "achieved": len(ok), "rate": rate,
                      "target_rate": dt.get("min"), "verdict": verdict,
                      "time": _dist([x["tc"] if g.get("cycle") else x["t"] for x in ok]),
                      "reach_time": _dist([x["tc"] if g.get("cycle") else x["t"] for x in ent if x["t"] is not None]),
                      "causes": dict(causes.most_common(4)), "short_items": dict(short.most_common(4))})
    contents = []
    for cid, c in pack["contents"].items():
        unl = sum(1 for _k, r in sel if cid in r["unl"] or any(h[1] == cid for h in r.get("unlh") or []))
        tried = sum(1 for _k, r in sel if r["att"].get(cid))
        won = sum(1 for _k, r in sel if r["suc"].get(cid))
        tot = sum(r["att"].get(cid, 0) for _k, r in sel)
        sucs = sum(r["suc"].get(cid, 0) for _k, r in sel)
        why = None
        if tried == 0:
            why = "잠김(해금한 표본 없음)" if unl == 0 else "열렸지만 고르지 않음(목적·효율·대체 경로 확인)"
        contents.append({"id": cid, "name": c["name"], "kind": c["kind"], "region": c.get("region"), "act": c.get("act"),
                         "stage": c.get("stage"), "unlocked": unl, "tried": tried, "succeeded": won,
                         "attempts": tot, "successes": sucs, "first": _dist([r["first"].get(cid) for _k, r in sel]),
                         "zero_reason": why})
    items = []
    names = {**{k: v["name"] for k, v in pack["currencies"].items()}, **{k: v["name"] for k, v in pack.get("items", {}).items()}}
    for cur in list(pack["currencies"]) + list(pack.get("items", {})):
        e_by, s_by = Counter(), Counter()
        for _k, r in sel:
            for key, q in r["earn"].items():
                a, src = key.split("|", 1)
                if a == cur:
                    e_by[src] += q
            for key, q in r["spend"].items():
                a, iid = key.split("|", 1)
                if a == cur:
                    s_by[iid] += q
        if cur in pack.get("items", {}):          # 보유품: 획득 표본 비율·출처(소비 없음)
            for _k, r in sel:
                h = (r.get("hold") or {}).get(cur)
                if h:
                    e_by[h[1]] += 1
        earned, spent = sum(e_by.values()), sum(s_by.values())
        recv = sum(1 for _k, r in sel if any(key.split("|", 1)[0] == cur for key in r["earn"]))
        lost = sum(q for _k, r in sel for _t, c2, q in (r.get("ovf") or []) if c2 == cur)
        cyc_rows = {}
        if cur in pack["currencies"]:
            for _k, r in sel:
                for cy, L in (r.get("cyl") or {}).items():
                    row = cyc_rows.setdefault(cy, Counter())
                    row["n"] += 1
                    for part in ("opening", "inflow", "spend", "exchange_in", "exchange_out", "end"):
                        row[part] += (L.get(part) or {}).get(cur, 0)
                    row["balanced"] += 1 if L.get("balanced") else 0
            cyc_rows = {cy: {**{k: (v / row["n"] if k not in ("n", "balanced") else v) for k, v in row.items()}}
                        for cy, row in sorted(cyc_rows.items(), key=lambda kv: int(kv[0]))}
        end = (sum(1 for _k, r in sel if cur in (r.get("hold") or {})) if cur in pack.get("items", {})
               else sum(r["bal"].get(cur, 0) for _k, r in sel))
        items.append({"id": cur, "name": names.get(cur, cur), "earned": earned / n if n else None,
                      "spent": spent / n if n else None, "end": end / n if n else None,
                      # 출처·사용처는 자르지 않는다(40차 H: 상위 8개만 보여 출처 합계가 총획득과 달랐다)
                      "sources": [(s, v / n) for s, v in e_by.most_common()] if n else [],
                      "uses": [(s, v / n) for s, v in s_by.most_common()] if n else [],
                      "earned_total": earned, "spent_total": spent,
                      "receivers": recv if cur in pack["currencies"] else None,
                      "per_receiver": (earned / recv) if (cur in pack["currencies"] and recv) else None,
                      "lost_cap": (lost / n) if n else None, "attempted": ((earned + lost) / n) if n else None,
                      "cycles": cyc_rows,
                      "ledger_ok": all(abs(sum(q for _t, c2, q in r["lin"] if c2 == cur) -
                                           sum(q for _t, c2, q in r["lout"] if c2 == cur) - r["bal"].get(cur, 0)) < 1e-6
                                       for _k, r in sel) if cur in pack["currencies"] else None})
    stages = []
    gby = defaultdict(list)
    for g in goals:
        if g["stage"]:
            gby[g["stage"]].append(g["id"])
    for s in (road or {}).get("stages", []):
        row = {k: s.get(k) for k in ("key", "cycle", "level", "name", "act", "region", "minutes", "event", "intent",
                                     "observe", "choice")}
        row["goals"] = gby.get(s["key"], [])
        row["new_contents"] = Counter(c["kind"] for c in pack["contents"].values() if c.get("stage") == s["key"])
        row["ref"] = s.get("_ref")
        stages.append(row)
    return {"n": n, "goals": goals, "contents": contents, "items": items, "stages": stages,
            "groups": dict(Counter(r["group"] for _k, r in sel)),
            "growth_series": growth_series(pack, road, sel)}


def growth_axis(inv):
    """투자 하나의 성장 축: 엑셀 성장 표의 축 → 없으면 효과로 판단(장비 제작·장비 효과 = 장비, 액션·변형 = 액션, 그 밖 = 스킬)."""
    if inv.get("axis"):
        return inv["axis"]
    if inv.get("makes_gear") or any(e.get("gear") for e in inv.get("effects") or []):
        return "equipment"
    if inv.get("teaches") or inv.get("mod"):
        return "action"
    return "skill"


def growth_events(pack, rec):
    """표본 하나의 성장 사건(시간순): (시각, 소유자, 투자, 축, +1/−1, 종류). 같은 소유자의 같은 투자는 한 번만 센다.
    변형(mod.kind=variant)의 현재 효과는 장착 이력으로 바뀐다: 같은 묶음에 다른 변형을 장착하면 이전 변형은 −1."""
    ev = []
    variants = set()
    for t, owner, iid in rec.get("invo") or []:
        inv = pack["investments"].get(iid) or {}
        ax = growth_axis(inv)
        if (inv.get("mod") or {}).get("kind") == "variant":
            variants.add((owner, iid))
            continue                               # 현재 효과는 장착 이력에서
        ev.append((t, owner, iid, ax, 1, "invest"))
    cur = {}
    for t, a, grp, m in rec.get("eq") or []:
        prev = cur.get((a, grp))
        if prev == m:
            continue
        if prev is not None:
            ev.append((t, a, prev, growth_axis(pack["investments"].get(prev) or {}), -1, "unequip"))
        cur[(a, grp)] = m
        ev.append((t, a, m, growth_axis(pack["investments"].get(m) or {}), 1, "equip"))
    ev.sort(key=lambda e: (e[0], -e[4], e[1], e[2]))
    return ev


def _first_events(pack, rec):
    """최초 획득 기준: 같은 소유자·투자의 첫 +1만(해제해도 내려가지 않는다)."""
    out, seen = [], set()
    for e in growth_events(pack, rec):
        if e[4] > 0 and (e[1], e[2]) not in seen:
            seen.add((e[1], e[2]))
            out.append(e)
    return out


def _count_at(events, t, axes):
    c = Counter()
    for e in events:
        if e[0] > t + 1e-9:
            break
        c[e[3]] += e[4]
    return {ax: c.get(ax, 0) for ax in axes}


def growth_series(pack, road, sel, mode="current", x="time", points=48):
    """성장 축별 실제 달성 수(표본별로 먼저 센 뒤 평균). 목표 수가 아니라 소유자×투자 단위라 여러 목표가 같은 성장을
    참조해도 한 번만 센다. 표본의 관측 끝(play)을 넘는 지점은 그 표본을 분모에서 뺀다(전부 빠지면 빈 구간).
    x="time": 전역 분(가로축 끝 = 가장 긴 관측). x="stage": 로드맵 단계마다 표본별 (회차 시작 + 단계 목표 분)의 상태."""
    evs = [(k, r, (growth_events(pack, r) if mode == "current" else _first_events(pack, r))) for k, r in sel]
    axes = sorted({e[3] for _k, _r, ev in evs for e in ev} | {g.get("axis") for g in pack.get("goals", {}).values()
                                                            if g.get("axis") in ("equipment", "action", "skill")})
    axes = [a for a in axes if a]
    pts = []
    if x == "stage":
        stages = sorted((s for s in (road or {}).get("stages") or [] if s.get("minutes") is not None),
                        key=lambda s: ((s.get("cycle") or 1), s.get("order") or 0))
        for s in stages:
            vals, n = Counter(), 0
            for _k, r, ev in evs:
                st0 = (r.get("starts") or {}).get(str(s.get("cycle") or 1))
                if st0 is None:
                    continue                        # 그 회차에 들어가지 않음
                t = st0 + s["minutes"]
                if t > r.get("play", 0) + 1e-9:
                    continue                        # 미관측
                n += 1
                vals.update(_count_at(ev, t, axes))
            pts.append({"x": s["key"], "label": s.get("name"), "cycle": s.get("cycle") or 1, "n": n,
                        **{ax: (round(vals[ax] / n, 3) if n else None) for ax in axes}})
    else:
        end = max((r.get("play", 0) for _k, r in sel), default=0)
        step = max(1, int(math.ceil(end / max(1, points) / 5.0)) * 5) if end else 5
        t = 0
        while t <= end + 1e-9:
            vals, n = Counter(), 0
            for _k, r, ev in evs:
                if t > r.get("play", 0) + 1e-9:
                    continue
                n += 1
                vals.update(_count_at(ev, t, axes))
            pts.append({"x": t, "n": n, **{ax: (round(vals[ax] / n, 3) if n else None) for ax in axes}})
            t += step
    lines = []
    for gid, g in pack.get("goals", {}).items():
        req = g.get("required_investments") or []
        if not req:
            continue
        by = Counter(growth_axis(pack["investments"].get(i) or {}) for i in req)
        dl = (g.get("deadline") or {})
        lines.append({"goal": gid, "name": g.get("name"), "need": g.get("need") or "required", "cycle": g.get("cycle"),
                      "deadline": dl.get("value"), "unit": dl.get("unit"), "by_axis": dict(by)})
    return {"mode": mode, "x": x, "axes": axes, "points": pts, "goal_lines": lines,
            "basis": "소유자×투자 단위로 표본마다 센 뒤 평균. 현재 효과는 변형 해제를 반영, 최초 획득은 첫 획득만"}


def growth_point(pack, sel, t0, t1, axis=None, owner=None):
    """(t0, t1] 사이에 성장 수를 바꾼 사건: 투자·소유자별 표본 수와 방향. 화면에서 원본 셀로 잇는 재료."""
    c = Counter()
    for _k, r in sel:
        for e in growth_events(pack, r):
            if t0 < e[0] <= t1 + 1e-9 and (axis is None or e[3] == axis) and (owner is None or e[1] == owner):
                c[(e[2], e[1], e[3], e[4], e[5])] += 1
    return [{"investment": i, "owner": o, "axis": ax, "delta": d, "kind": kd, "samples": n}
            for (i, o, ax, d, kd), n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0][0]))]


def owner_times(sel, iid):
    """투자 하나의 소유자별 최초 시각(표본마다). 예: 같은 제작을 린·리오가 각각 다른 시각에."""
    out = []
    for k, r in sel:
        for t, o, i in r.get("invo") or []:
            if i == iid:
                out.append({"sample": list(k), "owner": o, "t": t})
    return out


def delay_pairs(recs, required="G0", choice="G80X"):
    """같은 비교군·초기 캐릭터/빌드(그룹)·시드·표본 번호의 선택 우선 − 장비 우선(필수 목표 최초 달성 시각, 전역 분).

    기본 지연 = 관측 중 양쪽 모두 최초 달성한 쌍(늦은 달성 포함). 양쪽 기한 내 달성 쌍은 within으로 따로 센다.
    한쪽만 달성·양쪽 미달·미관측(어느 쪽이든 관측 중단)·짝 없음을 분모와 함께 나눈다. 분위수는 최근접 순위."""
    by = {k: r for k, r in recs}
    diffs, within = [], []
    cnt = Counter()
    for (c, o, s, i), r in by.items():
        if o != "gear_first":
            continue
        q = by.get((c, "choice_first", s, i))
        if q is None or q.get("group") != r.get("group"):
            cnt["unpaired"] += 1
            continue
        a, b = r["goals"].get(required), q["goals"].get(required)
        if not a or not b or not a.get("asg", True) or not b.get("asg", True):
            cnt["not_target"] += 1
            continue
        if a.get("cen") or b.get("cen"):
            cnt["unobserved"] += 1
            continue
        ta, tb = a.get("t"), b.get("t")
        if ta is not None and tb is not None:
            cnt["both"] += 1
            diffs.append(tb - ta)
            if a["ok"] and b["ok"]:
                within.append(tb - ta)
        elif ta is not None:
            cnt["only_gear"] += 1
        elif tb is not None:
            cnt["only_choice"] += 1
        else:
            cnt["neither"] += 1
    for (c, o, s, i) in by:
        if o == "choice_first" and (c, "gear_first", s, i) not in by:
            cnt["unpaired"] += 1
    d, w = _dist(diffs), _dist(within)
    pairs = cnt["both"] + cnt["only_gear"] + cnt["only_choice"] + cnt["neither"]
    return {"required": required, "pairs": pairs, "both": cnt["both"], "only_gear_first": cnt["only_gear"],
            "only_choice_first": cnt["only_choice"], "neither": cnt["neither"], "unobserved": cnt["unobserved"],
            "unpaired": cnt["unpaired"], "not_target": cnt["not_target"],
            "delay_p50": d["p50"], "delay_p90": d["p90"],
            "within_n": w["n"], "within_p50": w["p50"], "within_p90": w["p90"],
            "basis": "관측 중 양쪽 최초 달성 쌍(전역 분) · 최근접 순위 분위수"}


def compare(pack_a, agg_a, pack_b, agg_b):
    ga = {g["id"]: g for g in agg_a["goals"]}
    rows = []
    for g in agg_b["goals"]:
        a = ga.get(g["id"])
        rows.append({"id": g["id"], "name": g["name"], "need": g["need"], "rate_a": a and a["rate"], "rate_b": g["rate"],
                     "p50_a": a and a["time"]["p50"], "p50_b": g["time"]["p50"],
                     "d_rate": None if not a or a["rate"] is None or g["rate"] is None else g["rate"] - a["rate"],
                     "d_p50": None if not a or a["time"]["p50"] is None or g["time"]["p50"] is None
                     else g["time"]["p50"] - a["time"]["p50"]})
    ca = {c["id"]: c for c in agg_a["contents"]}
    crows = [{"id": c["id"], "name": c["name"], "tried_a": (ca.get(c["id"]) or {}).get("tried"), "tried_b": c["tried"],
              "attempts_a": (ca.get(c["id"]) or {}).get("attempts"), "attempts_b": c["attempts"]}
             for c in agg_b["contents"]]
    ia = {i["id"]: i for i in agg_a["items"]}
    irows = [{"id": i["id"], "name": i["name"], "earned_a": (ia.get(i["id"]) or {}).get("earned"), "earned_b": i["earned"],
              "end_a": (ia.get(i["id"]) or {}).get("end"), "end_b": i["end"]} for i in agg_b["items"]]
    return {"goals": rows, "contents": [r for r in crows if r["tried_a"] != r["tried_b"] or r["attempts_a"] != r["attempts_b"]],
            "items": irows}


def default_workers():
    return max(1, min(4, (os.cpu_count() or 2) - 1))


def review_lines(pack, recs, filt=None):
    """policies.review_lines(엑셀 설정 표)로 검토선 판정. 값이 없으면 「기준 미설정」, 표본 0은 「미관측」.
    필터가 있으면 같은 모집단으로 센다. 두 투자 순서를 짝지어야 하는 지표는 순서를 하나로 좁히면 「비교 불가」."""
    rl = (pack.get("policies") or {}).get("review_lines") or {}
    f = norm_filter(filt)
    sel = select(recs, f)
    one_order = f["order"] is not None
    pair_sel = select(recs, dict(f, order=None))
    out = []
    by_order = defaultdict(list)
    for k, r in pair_sel:
        by_order[k[1]].append((k, r))

    def verdict(lim, v, op):
        if lim is None:
            return "기준 미설정"
        if v is None:
            return "미관측"
        return "충족" if (v >= lim if op == ">=" else v <= lim) else "미달"
    req = rl.get("required_goal")
    if req and req in pack.get("goals", {}):
        xs = [r["goals"][req] for _k, r in sel if r["goals"].get(req, {}).get("asg", True)
              and r["goals"][req].get("ent", True) and not r["goals"][req]["cen"]]
        ok = sum(1 for x in xs if x["ok"])
        rate = ok / len(xs) if xs else None
        lim = rl.get("required_rate")
        out.append({"key": "required_rate", "label": f"필수 목표 {req} 기한 내 달성률", "value": rate, "limit": lim,
                    "op": ">=", "n": len(xs), "ok": ok, "filter": f, "verdict": verdict(lim, rate, ">=")})
        lim = rl.get("choice_delay_p90")
        if one_order:
            out.append({"key": "choice_delay_p90", "label": f"선택 우선이 {req} 달성을 늦춘 시간 p90(분, 짝 비교)",
                        "value": None, "limit": lim, "op": "<=", "n": 0, "filter": f, "needs_orders": True,
                        "verdict": "비교 불가", "reason": "두 투자 순서를 짝지어야 합니다. 투자 순서 필터를 「전체」로 바꾸세요"})
        else:
            dp = delay_pairs(pair_sel, required=req, choice=rl.get("choice_goal"))
            v = dp["delay_p90"]
            out.append({"key": "choice_delay_p90", "label": f"선택 우선이 {req} 달성을 늦춘 시간 p90(분, 짝 비교)", "value": v,
                        "limit": lim, "op": "<=", "n": dp["both"], "pairs": dp, "filter": f, "verdict": verdict(lim, v, "<=")})
    nxt = rl.get("next_goal")
    if nxt and nxt in pack.get("goals", {}):
        cyc = pack["goals"][nxt].get("cycle")
        lim = rl.get("next_worsen_p50")
        label = f"다음 장비 목표 {nxt} 중앙값 악화(선택 우선 − 장비 우선, 분)"
        if one_order:
            out.append({"key": "next_worsen_p50", "label": label, "value": None, "limit": lim, "op": "<=", "n": 0,
                        "filter": f, "needs_orders": True, "verdict": "비교 불가",
                        "reason": "두 투자 순서를 비교해야 합니다. 투자 순서 필터를 「전체」로 바꾸세요"})
        else:
            def p50(order):
                ts = [(r["goals"][nxt]["tc"] if cyc else r["goals"][nxt]["t"]) for _k, r in by_order.get(order, [])
                      if r["goals"].get(nxt, {}).get("ok")]
                return _dist(ts)["p50"], len(ts)
            a, na = p50("gear_first")
            b, nb = p50("choice_first")
            v = None if a is None or b is None else b - a
            out.append({"key": "next_worsen_p50", "label": label, "value": v, "limit": lim, "op": "<=", "n": min(na, nb),
                        "gear_first": a, "choice_first": b, "filter": f, "verdict": verdict(lim, v, "<="),
                        "basis": "두 집단 중앙값의 차(개별 지연의 중앙값이 아님)"})
    return out
