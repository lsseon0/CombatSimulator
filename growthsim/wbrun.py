"""39차 엑셀 원본 실행: 원본 컴파일 → 표본 실행(캐시·재개) → 목표·콘텐츠·품목·단계 집계 → 전후 비교.

- 원본은 packs/workbook의 엑셀이나 사용자가 올린 엑셀이다. 전투 기반(비경제) 파일은 기본 정보 표의 combat_base 이름으로
  packs/workbook 안에서만 찾는다(사용자 입력을 경로로 열지 않는다). 해시가 다르면 오류다.
- 표본 기록은 엔진(GrowthSim/CampaignSim)이 낸 값(goal_result·원장·로그·투자 추적)만 옮긴다. 집계는 이 기록만 쓴다.
- 장비 우선(gear_first)·선택 우선(choice_first)은 같은 비교군·시드·표본 번호로 짝을 맞춘다(지연 쌍).
"""
from __future__ import annotations

import hashlib
import json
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
ENGINE = "wbrun/2"
EXAMPLES = [
    ("expansion", "last_light_expansion_39.xlsx", "마지막 등대 확장판(96개) · 첫 실행본"),
    ("expansion_adj", "last_light_expansion_39_adjusted.xlsx", "마지막 등대 확장판 · 병목 조정안"),
    ("base", "last_light_base_39.xlsx", "마지막 등대 기준판(43개, 1.2.0 동결)"),
    ("check_B", "last_light_check_B.xlsx", "검산판 B · 폐갱 구조 8분·기술점 2"),
    ("check_C", "last_light_check_C.xlsx", "검산판 C · 폐갱 구조 7분·기술점 2"),
    ("check_D", "last_light_check_D.xlsx", "검산판 D · 폐갱 구조 7분·기술점 1"),
    ("errors", "last_light_expansion_39_errors.xlsx", "오류 검증용 사본(일부러 틀린 셀)"),
]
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
def _cyc_of(sim, t):
    return max(k for k, st in sim.cycle_starts.items() if st <= t + 1e-9)


def sample_record(sim, pack):
    """엔진 결과 → 집계용 기록. 시각은 전역 분(t)과 회차(cyc)를 함께 둔다."""
    goals = {}
    for gid in pack.get("goals", {}):
        r = sim.goal_result(gid)
        at = (r.get("times") or {}).get("achieved")
        g = pack["goals"][gid]
        within = bool(r.get("achieved"))
        goals[gid] = {"ok": within, "st": r.get("status"), "cen": bool(r.get("censored")),
                      "asg": r.get("assigned", True), "ent": r.get("entered", True),
                      "t": at[0] if at else None,
                      # 회차 목표를 그 회차 시작 전에 이미 충족했으면 회차 내 0분(시작과 동시에 충족)
                      "tc": max(0.0, at[0] - sim.cycle_starts.get(g.get("cycle") or 1, 0.0)) if at else None,
                      "cause": r.get("cause"), "short": r.get("cause_short") or r.get("short_by")}
    att, suc = Counter(), Counter()
    first = {}
    for e in sim.log:
        c, ok = e[0], e[1]
        att[c] += 1
        if ok:
            suc[c] += 1
    t = 0.0
    for e in sim.log:
        t += e[3]
        if e[1] and e[0] not in first:
            first[e[0]] = t
    inv = {}
    for a, tr in sim.track.items():
        for iid, d in tr.items():
            v = d.get("invested")
            v = v[0] if isinstance(v, tuple) else v
            if v is not None and (iid not in inv or v < inv[iid]):
                inv[iid] = v
    earn, spend = Counter(), Counter()
    for (tt, _s, src, cur, q) in sim.ledger_in:
        earn[f"{cur}|{src}"] += q
    for (tt, _s, iid, cur, q) in sim.ledger_out:
        spend[f"{cur}|{iid}"] += q
    unl = {c: (v[0] if isinstance(v, tuple) else v) for c, v in sim.unlocked.items()}
    return {"group": sim.group, "cycles": sim.cycle, "play": sim.play, "starts": dict(sim.cycle_starts),
            "goals": goals, "att": dict(att), "suc": dict(suc), "first": first, "inv": inv, "unl": unl,
            "earn": dict(earn), "spend": dict(spend),
            "lin": [(round(a, 2), c, q) for (a, _s, _src, c, q) in sim.ledger_in],
            "lout": [(round(a, 2), c, q) for (a, _s, _i, c, q) in sim.ledger_out],
            "bal": {k: v for k, v in sim.bal.items() if v},
            # 보유품(설계도·통행증 등): 소비하지 않는다. 처음 얻은 시각과 출처만 남는다
            "hold": {it: [round(t, 2), src] for (t, src, it) in sim.ledger_items}}


def run_sample(pack, cohort, order, seed, idx, success=None):
    st = variant_settings(pack, settle="fixed_point",
                          choice_order=order if pack["policies"].get("gear_first_investments") else None)
    if success is not None:
        pack = _fixed_success(pack)
    sim = GrowthSim(pack, cohort, st, seed=seed, run_index=idx).run()
    return sample_record(sim, pack)


_FIXED = {}


def _fixed_success(pack):
    key = id(pack)
    if key not in _FIXED:
        import copy
        q = copy.deepcopy(pack)
        q["combat"]["max_rate"] = 1.0
        for pr in q["profiles"].values():
            for c in pr["success"]:
                pr["success"][c] = 1.0
        _FIXED[key] = q
    return _FIXED[key]


_WPACK = {}


def _winit(pack):
    _WPACK["p"] = pack


def _wtask(args):
    cohort, order, seed, idx, success = args
    return (cohort, order, seed, idx), run_sample(_WPACK["p"], cohort, order, seed, idx, success)


# ---------------------------------------------------------------- 작업(진행률·재개·캐시)
def plan_key(pack_sha, cohort, order, seed, idx, success):
    return f"{ENGINE}|{pack_sha}|{cohort}|{order}|{seed}|{idx}|{'fixed' if success else 'prob'}"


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
    success = job.spec.get("success") == "fixed"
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
    success = spec.get("success") == "fixed"
    have = cache.load(pack_sha)
    out = []
    for (c, o, s, i) in expand_spec(spec):
        r = have.get(plan_key(pack_sha, c, o, s, i, success))
        if r is None:
            return None
        out.append(((c, o, s, i), r))
    return out


# ---------------------------------------------------------------- 집계
def _dist(vals):
    v = sorted(x for x in vals if x is not None)
    return {"n": len(v), "p50": percentile(v, 0.5) if v else None, "p90": percentile(v, 0.9) if v else None}


def aggregate(pack, road, recs, filt=None):
    """기록만으로 집계. filt: {"cohort":…, "order":…, "group":…}"""
    filt = filt or {}
    sel = [(k, r) for k, r in recs if (not filt.get("cohort") or k[0] == filt["cohort"]) and
           (not filt.get("order") or k[1] == filt["order"]) and (not filt.get("group") or r["group"] == filt["group"])]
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
        unl = sum(1 for _k, r in sel if cid in r["unl"])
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
        end = (sum(1 for _k, r in sel if cur in (r.get("hold") or {})) if cur in pack.get("items", {})
               else sum(r["bal"].get(cur, 0) for _k, r in sel))
        items.append({"id": cur, "name": names.get(cur, cur), "earned": earned / n if n else None,
                      "spent": spent / n if n else None, "end": end / n if n else None,
                      "sources": [(s, v / n) for s, v in e_by.most_common(8)] if n else [],
                      "uses": [(s, v / n) for s, v in s_by.most_common(8)] if n else [],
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
            "axis_series": axis_series(pack, sel)}


def axis_series(pack, sel, step=10, horizon=420):
    """1회차 필수 목표(축별) 충족 조건 수의 평균(같은 모집단). 처음 달성 기준. 분모 = 그 목표 대상 표본."""
    req = [(gid, g) for gid, g in pack.get("goals", {}).items()
           if (g.get("cycle") or 1) == 1 and (g.get("need") or "required") == "required" and g.get("axis")]
    axes = sorted({g["axis"] for _gid, g in req})
    pts = []
    for t in range(0, horizon + 1, step):
        row = {"t": t}
        for ax in axes:
            tot = 0.0
            for gid, g in req:
                if g["axis"] != ax:
                    continue
                xs = [r["goals"][gid] for _k, r in sel if r["goals"].get(gid, {}).get("asg", True)]
                if xs:
                    tot += sum(1 for x in xs if x["t"] is not None and x["t"] <= t) / len(xs)
            row[ax] = round(tot, 3)
        pts.append(row)
    return {"axes": axes, "limits": {ax: sum(1 for _g, g in req if g["axis"] == ax) for ax in axes},
            "goals": {ax: [gid for gid, g in req if g["axis"] == ax] for ax in axes}, "points": pts}


def delay_pairs(recs, required="G0", choice="G80X"):
    """같은 비교군·시드·표본 번호의 선택 우선 − 장비 우선(필수 목표 달성 시각). 양쪽·한쪽 미달 수를 나눈다."""
    by = {}
    for (c, o, s, i), r in recs:
        by[(c, o, s, i)] = r
    diffs, both, only_gear, only_choice, neither = [], 0, 0, 0, 0
    for (c, o, s, i), r in by.items():
        if o != "gear_first":
            continue
        q = by.get((c, "choice_first", s, i))
        if q is None:
            continue
        a, b = r["goals"].get(required), q["goals"].get(required)
        if not a or not b:
            continue
        ta, tb = a["t"] if a["ok"] else None, b["t"] if b["ok"] else None
        if ta is not None and tb is not None:
            both += 1
            diffs.append(tb - ta)
        elif ta is not None:
            only_gear += 1
        elif tb is not None:
            only_choice += 1
        else:
            neither += 1
    d = _dist(diffs)
    return {"required": required, "pairs": both + only_gear + only_choice + neither, "both": both,
            "only_gear_first": only_gear, "only_choice_first": only_choice, "neither": neither,
            "delay_p50": d["p50"], "delay_p90": d["p90"]}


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


def review_lines(pack, recs):
    """policies.review_lines(엑셀 설정 표)로 검토선 판정. 값이 없으면 「기준 미설정」. 기록만으로 계산한다."""
    rl = (pack.get("policies") or {}).get("review_lines") or {}
    out = []
    by_order = defaultdict(list)
    for k, r in recs:
        by_order[k[1]].append((k, r))
    req = rl.get("required_goal")
    if req and req in pack.get("goals", {}):
        xs = [r["goals"][req] for _k, r in recs if r["goals"].get(req, {}).get("asg", True)
              and r["goals"][req].get("ent", True) and not r["goals"][req]["cen"]]
        rate = sum(1 for x in xs if x["ok"]) / len(xs) if xs else None
        lim = rl.get("required_rate")
        out.append({"key": "required_rate", "label": f"필수 목표 {req} 기한 내 달성률", "value": rate, "limit": lim,
                    "op": ">=", "n": len(xs),
                    "verdict": "기준 미설정" if lim is None else ("미관측" if rate is None else ("충족" if rate >= lim else "미달"))})
        dp = delay_pairs(recs, required=req, choice=rl.get("choice_goal"))
        lim = rl.get("choice_delay_p90")
        v = dp["delay_p90"]
        out.append({"key": "choice_delay_p90", "label": f"선택 우선이 {req} 달성을 늦춘 시간 p90(분, 짝 비교)", "value": v,
                    "limit": lim, "op": "<=", "n": dp["both"], "pairs": dp,
                    "verdict": "기준 미설정" if lim is None else ("미관측" if v is None else ("충족" if v <= lim else "미달"))})
    nxt = rl.get("next_goal")
    if nxt and nxt in pack.get("goals", {}):
        cyc = pack["goals"][nxt].get("cycle")

        def p50(order):
            ts = [(r["goals"][nxt]["tc"] if cyc else r["goals"][nxt]["t"]) for _k, r in by_order.get(order, [])
                  if r["goals"].get(nxt, {}).get("ok")]
            return _dist(ts)["p50"], len(ts)
        a, na = p50("gear_first")
        b, nb = p50("choice_first")
        v = None if a is None or b is None else b - a
        lim = rl.get("next_worsen_p50")
        out.append({"key": "next_worsen_p50", "label": f"다음 장비 목표 {nxt} 중앙값 악화(선택 우선 − 장비 우선, 분)",
                    "value": v, "limit": lim, "op": "<=", "n": min(na, nb), "gear_first": a, "choice_first": b,
                    "verdict": "기준 미설정" if lim is None else ("미관측" if v is None else ("충족" if v <= lim else "미달"))})
    return out
