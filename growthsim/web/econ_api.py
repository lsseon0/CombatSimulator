"""41차 경제 실험 웹 API: 콘텐츠·재화·성장 구조 보기, 실험 조건 구성·일괄 실행, 결과 비교(원장 기반).

- 원본은 로드맵 API의 원본 보관소를 같이 쓴다(예시·올린 엑셀). 웹은 엑셀 원본을 덮어쓰지 않는다.
- 실험 조건은 원본 입력 행 사본에 변수를 적용해 만든다(econ.apply_vars). 조건끼리 섞이지 않는다.
- 실행 결과는 (원본 해시·조건·실행 설정) 해시로 이름을 붙여 저장한다. 서버를 다시 켜도 같은 실행을 다시 열 수 있다.
- 모든 결과 수치는 저장된 표본 원장(tx)에서 econ.summarize·growth_summary·flow·roadmap·ledger_rows로만 계산한다.
- 사용자 입력은 키·숫자·변수 목록뿐이다. 경로·명령으로 쓰지 않는다.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import threading
from collections import OrderedDict
from pathlib import Path

from .. import econ as E
from .. import wbrun as W
from ..workbook import GROWTH_CLASS, ITEM_CLASS, KINDS, source_tables
from .review_api import ReviewError

JOB_RE = re.compile(r"^e-[a-f0-9]{16}$")
KEY_RE = re.compile(r"^[\w\-@/.:]{1,80}$")
COHORT_NAMES = {"novice_25": "초보 · 25분 접속", "expert_25": "숙련 · 25분 접속",
                "novice_50": "초보 · 50분 접속", "expert_50": "숙련 · 50분 접속"}
STATE_NAMES = {"idle": "미실행", "running": "실행 중", "done": "완료", "error": "오류", "cancelled": "취소됨"}


def _sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class EconJob:
    def __init__(self, jid, total):
        self.id, self.total, self.done = jid, total, 0
        self.state, self.error, self.cancel = "running", None, False

    def status(self):
        return {"job": self.id, "state": self.state, "state_name": STATE_NAMES[self.state], "done": self.done,
                "total": self.total, "error": self.error}


class EconAPI:
    def __init__(self, app, workers=None):
        self.app = app
        self.root = Path(app.store.root) / "econ"
        self.root.mkdir(parents=True, exist_ok=True)
        self.workers = workers or W.default_workers()
        self.jobs = {}
        self.loaded = OrderedDict()
        self.lock = threading.Lock()
        self._reqs = {}

    # ------------------------------------------------------------ 원본
    def _source(self, sid):
        res, meta = self.app.roadmap.compiled(sid)
        if not res.get("pack"):
            raise ReviewError(400, "검증 오류가 있는 원본은 실험할 수 없습니다. 「파일 검증」에서 오류 칸을 고치세요",
                              errors=len(res.get("errors") or []))
        return res, meta

    def _tables(self, sid):
        data, _meta = self.app.roadmap._load(sid)
        res, meta = self._source(sid)
        combat = W.combat_for(res["info"])
        return source_tables(data, combat), combat, res, meta

    @staticmethod
    def _names(pack):
        n = {}
        n.update({k: v.get("name", k) for k, v in pack["currencies"].items()})
        n.update({k: v.get("name", k) for k, v in pack.get("items", {}).items()})
        n.update({k: v.get("name", k) for k, v in pack["contents"].items()})
        n.update({k: v.get("name", k) for k, v in pack["investments"].items()})
        return n

    def overview(self, sid):
        """첫 화면·1~3단계: 불러온 데이터, 경제 구조(생산 콘텐츠·공용 재화·지역 재료·보유품·성장 시스템·대상·단계·
        전투 기능), 바꿀 수 있는 것, 실행·비교 위치. 결과 수치가 아니라 원본 입력이다."""
        res, meta = self._source(sid)
        pack, eco = res["pack"], res.get("economy") or {}
        names = self._names(pack)
        contents = []
        for cid, c in pack["contents"].items():
            rules = [(rid, r) for rid, r in pack["reward_rules"].items() if r["content"] == cid]
            contents.append({"key": cid, "name": c["name"], "kind": KINDS.get(c.get("kind"), c.get("kind")),
                             "minutes": c["minutes"].get("success"), "region": c.get("region"),
                             "open": not c.get("unlock"),
                             "rewards": [{"rule": rid, "when": r["when"], "chance": r.get("chance", 1),
                                          "grant": [{"item": k, "name": names.get(k, k), "qty": q}
                                                    for k, q in r.get("grant", {}).items()],
                                          "items": [names.get(x, x) for x in r.get("items", [])]}
                                         for rid, r in rules]})
        cls_name = dict(ITEM_CLASS)
        items = []
        for k, c in pack["currencies"].items():
            prod = sum(1 for r in pack["reward_rules"].values() if k in r.get("grant", {}))
            uses = sum(1 for inv in pack["investments"].values() if k in inv.get("cost", {}))
            items.append({"key": k, "name": c.get("name", k), "cls": c.get("kind"),
                          "cls_name": cls_name.get(c.get("kind"), c.get("kind")), "sources": prod, "uses": uses,
                          "cap": (pack.get("campaign") or {}).get("inventory_caps", {}).get(k)})
        for k, c in pack.get("items", {}).items():
            items.append({"key": k, "name": c.get("name", k), "cls": "item", "cls_name": cls_name.get("item", "보유품"),
                          "sources": sum(1 for r in pack["reward_rules"].values() if k in r.get("items", [])), "uses": 0})
        existing, new = [], []
        for iid, inv in pack["investments"].items():
            row = {"key": iid, "name": inv["name"], "group": E.sink_of(pack, iid),
                   "cost": [{"item": k, "name": names.get(k, k), "qty": q} for k, q in inv.get("cost", {}).items()]}
            (new if inv.get("growth_system") else existing).append(row)
        systems = []
        for sk, s in (eco.get("systems") or {}).items():
            tg = [dict(t, key=tk) for tk, t in (eco.get("targets") or {}).items() if t.get("system") == sk]
            stages = []
            for t in tg:
                for iid, inv in pack["investments"].items():
                    if inv.get("growth_target") == t["key"]:
                        pm = next((c["min"] for c in inv["requires"] if c.get("type") == "play_minutes"), None)
                        stages.append({"key": iid, "target": t["name"], "stage": inv["growth_stage"],
                                       "name": inv["name"], "minutes": pm,
                                       "cost": [{"item": k, "name": names.get(k, k), "qty": q}
                                                for k, q in inv["cost"].items()]})
            if s.get("enabled") is False:
                for t in tg:
                    for st in range(int(t.get("start") or 0) + 1, int(t.get("max") or 0) + 1):
                        stages.append({"key": f"{t['key']}@{st}", "target": t.get("name"), "stage": st,
                                       "name": None, "minutes": None, "cost": [], "disabled": True})
            systems.append({"key": sk, "name": s.get("name"), "cls": GROWTH_CLASS.get(s.get("cls"), s.get("cls")),
                            "enabled": s.get("enabled") is not False, "scope": s.get("scope"),
                            "carry": s.get("carry"), "effects_on": bool(s.get("effects_on")), "desc": s.get("desc"),
                            "targets": [{"key": t["key"], "name": t.get("name"), "start": t.get("start"),
                                         "max": t.get("max"), "slot": t.get("slot"), "swap": t.get("swap")} for t in tg],
                            "stages": stages})
        actions = pack.get("actions") or {}
        cnt = {"contents": len(contents), "currency": sum(1 for i in items if i["cls"] == "currency"),
               "material": sum(1 for i in items if i["cls"] == "material"),
               "progress": sum(1 for i in items if i["cls"] == "progress"),
               "held": sum(1 for i in items if i["cls"] == "item"),
               "systems": len(systems), "targets": sum(len(s["targets"]) for s in systems),
               "stages": sum(len(s["stages"]) for s in systems), "existing_growth": len(existing),
               "combat_functions": len(actions)}
        conds = E.list_conditions(eco)
        return {"source": meta, "title": res["info"].get("title") or meta.get("label"), "counts": cnt,
                "notice": res["info"].get("notice"), "contents": contents, "items": items,
                "existing_growth": existing, "systems": systems,
                "invest_policies": list((eco.get("invest_policies") or {}).values()),
                "invest_policy": eco.get("invest_policy"), "experiments": conds,
                "obs_times": eco.get("obs_times") or [60, 120, 180, 240, 300, 360, 420],
                "run": E.run_config(eco), "vars": E.var_catalog(),
                "cohorts": [{"key": k, "name": COHORT_NAMES.get(k, c.get("label") or k)} for k, c in pack["cohorts"].items()],
                "orders": [{"key": k, "name": v} for k, v in E.ORDER_NAMES.items()],
                "carry": E.carry_info(pack), "goals": len(pack.get("goals") or {})}

    # ------------------------------------------------------------ 조건 · 계획
    def _conditions(self, b, eco):
        mode = b.get("mode") or "list"
        if mode == "list":
            allc = {c["key"]: c for c in E.list_conditions(eco)}
            extra = b.get("conditions")
            if extra is not None:
                if not isinstance(extra, list):
                    raise ReviewError(400, "conditions는 목록이어야 합니다")
                out = []
                for i, c in enumerate(extra):
                    if not isinstance(c, dict) or not isinstance(c.get("vars", []), list):
                        raise ReviewError(400, f"조건 {i + 1}: 형식 오류")
                    key = str(c.get("key") or f"U{i + 1:02d}")
                    if not KEY_RE.match(key):
                        raise ReviewError(400, f"조건 키 형식 오류: {key}")
                    out.append({"key": key, "name": str(c.get("name") or key)[:80], "prod": c.get("prod"),
                                "cons": c.get("cons"), "vars": [self._var(v) for v in c.get("vars") or []]})
                return out
            keys = b.get("keys") or list(allc)
            missing = [k for k in keys if k not in allc]
            if missing:
                raise ReviewError(400, f"없는 실험 조건: {', '.join(map(str, missing))}")
            return [allc[k] for k in keys]
        if mode == "combo":
            axes = b.get("axes")
            if not isinstance(axes, list):
                raise ReviewError(400, "axes는 목록이어야 합니다")
            clean = []
            for a in axes:
                if not isinstance(a, dict) or not isinstance(a.get("levels"), list):
                    raise ReviewError(400, "축 형식 오류")
                clean.append({"name": str(a.get("name") or "축")[:40],
                              "levels": [{"name": str(lv.get("name") or "수준")[:40],
                                          "vars": [self._var(v) for v in lv.get("vars") or []]}
                                         for lv in a["levels"] if isinstance(lv, dict)]})
            try:
                return E.combine(clean)
            except E.EconError as e:
                raise ReviewError(400, str(e))
        raise ReviewError(400, "mode는 list 또는 combo")

    @staticmethod
    def _var(v):
        if not isinstance(v, dict):
            raise ReviewError(400, "변수 형식 오류")
        out = {}
        for k in ("var", "target", "item", "value"):
            x = v.get(k)
            if x is not None and not isinstance(x, (str, int, float)):
                raise ReviewError(400, f"변수 {k} 형식 오류")
            out[k] = None if x is None or x == "" else str(x)[:200]
        st = v.get("stage")
        if st not in (None, ""):
            try:
                out["stage"] = int(st)
            except (TypeError, ValueError):
                raise ReviewError(400, "단계는 정수") from None
        else:
            out["stage"] = None
        return out

    @staticmethod
    def _run_override(b):
        r = b.get("run") or {}
        if not isinstance(r, dict):
            raise ReviewError(400, "run 형식 오류")
        out = {}
        for k, lo, hi in (("samples", 1, 200), ("seed", 0, 10 ** 9), ("minutes", 10, 20000), ("bins", 5, 1440)):
            if r.get(k) is not None:
                try:
                    x = float(r[k])
                except (TypeError, ValueError):
                    raise ReviewError(400, f"{k}: 숫자") from None
                if not lo <= x <= hi:
                    raise ReviewError(400, f"{k}: {lo}~{hi}")
                out[k] = int(x) if k != "minutes" else x
        for k in ("cohorts", "orders"):
            if r.get(k) is not None:
                if not isinstance(r[k], list) or not r[k] or not all(isinstance(x, str) for x in r[k]):
                    raise ReviewError(400, f"{k}: 하나 이상 고르세요")
                out[k] = list(r[k])
        return out

    def plan(self, b):
        tables, combat, res, meta = self._tables(b.get("source"))
        eco = res.get("economy") or {}
        conds = self._conditions(b, eco)
        run = E.run_config(eco, self._run_override(b))
        bad = [c for c in run["orders"] if c not in E.ORDER_NAMES] + [c for c in run["cohorts"]
                                                                     if c not in res["pack"]["cohorts"]]
        if bad:
            raise ReviewError(400, f"없는 플레이어 유형·조작 순서: {', '.join(bad)}")
        p = E.plan(conds, run)
        problems = []
        for c in conds:
            _T, _r, errs = E.apply_vars(tables, c.get("vars"))
            for e in errs:
                problems.append({"cond": c["key"], "name": c["name"], **e})
        return {**p, "list": [{"key": c["key"], "name": c["name"], "prod": c.get("prod"), "cons": c.get("cons"),
                               "vars": c.get("vars")} for c in conds], "problems": problems,
                "limit": {"conditions": E.MAX_CONDITIONS, "runs": E.MAX_RUNS}}

    # ------------------------------------------------------------ 실행
    def _file(self, jid):
        return self.root / f"{jid}.json.gz"

    def run(self, b):
        key = b.get("request_key")
        if key is not None and not re.fullmatch(r"[\w\-]{1,64}", str(key)):
            raise ReviewError(400, "request_key: 영문·숫자·_- 1~64자")
        sid = b.get("source")
        tables, combat, res, meta = self._tables(sid)
        eco = res.get("economy") or {}
        conds = self._conditions(b, eco)
        run = E.run_config(eco, self._run_override(b))
        built, problems = {}, []
        for c in conds:
            pack, r, errs, _T = E.build(tables, combat, c, run)
            if errs:
                problems += [{"cond": c["key"], "name": c["name"], **e} for e in errs]
            else:
                built[c["key"]] = (pack, r)
        if problems:
            raise ReviewError(400, "실험 조건에 오류가 있어 실행하지 않았습니다", problems=problems[:30])
        pl = E.plan(conds, run)
        if pl["total"] > E.MAX_RUNS:
            raise ReviewError(400, f"실행 수가 너무 많습니다: {pl['total']}(최대 {E.MAX_RUNS})")
        spec = {"source_sha": meta["sha"], "conds": [{k: c.get(k) for k in ("key", "name", "vars")} for c in conds],
                "run": run, "engine": W.ENGINE}
        jid = "e-" + _sha(spec)[:16]
        with self.lock:
            if key and key in self._reqs and self._reqs[key] != jid:
                raise ReviewError(409, "같은 요청 키로 다른 실행을 보냈습니다", conflict="request_key")
            if key:
                self._reqs[key] = jid
            j = self.jobs.get(jid)
            if j and j.state in ("running", "done"):
                return j.status() | {"reused": True}
            if self._file(jid).exists():
                j = EconJob(jid, pl["total"])
                j.state, j.done = "done", pl["total"]
                self.jobs[jid] = j
                return j.status() | {"reused": True}
            j = EconJob(jid, pl["total"])
            self.jobs[jid] = j
        meta_doc = {"job": jid, "source": {k: meta.get(k) for k in ("id", "name", "label", "sha")},
                    "conds": [{k: c.get(k) for k in ("key", "name", "prod", "cons", "vars", "axes")} for c in conds],
                    "run": run, "plan": pl, "obs_times": eco.get("obs_times") or [60, 120, 180, 240, 300, 360, 420]}
        th = threading.Thread(target=self._work, args=(j, built, meta_doc), daemon=True)
        th.start()
        return j.status() | {"reused": False}

    def _work(self, j, built, meta_doc):
        def prog(d, t):
            j.done = d
        try:
            results = E.run_all(built, workers=self.workers, progress=prog, cancel=lambda: j.cancel)
            doc = dict(meta_doc, packs={cid: p for cid, (p, _r) in built.items()}, results=results)
            tmp = self._file(j.id).with_suffix(".part")
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
            tmp.replace(self._file(j.id))
            j.state = "done"
        except E.EconError as e:
            j.state, j.error = ("cancelled" if j.cancel else "error"), str(e)
        except Exception as e:                       # 실행 오류는 상태로 보인다(화면 「오류」)
            j.state, j.error = "error", f"{type(e).__name__}: {e}"

    def job(self, jid):
        jid = str(jid or "")
        j = self.jobs.get(jid)
        if j:
            return j.status()
        if JOB_RE.match(jid) and self._file(jid).exists():
            return {"job": jid, "state": "done", "state_name": STATE_NAMES["done"], "done": None, "total": None,
                    "error": None}
        raise ReviewError(404, "없는 실행입니다(같은 조건으로 다시 실행하면 저장된 결과를 엽니다)")

    def cancel(self, b):
        j = self.jobs.get(str(b.get("job") or ""))
        if not j:
            raise ReviewError(404, "없는 실행입니다")
        j.cancel = True
        return j.status()

    def _doc(self, jid):
        jid = str(jid or "")
        if not JOB_RE.match(jid):
            raise ReviewError(400, "실행 키 형식이 아닙니다")
        with self.lock:
            hit = self.loaded.get(jid)
        if hit:
            return hit
        j = self.jobs.get(jid)
        if j and j.state != "done":
            raise ReviewError(409, f"실행이 끝나지 않았습니다({STATE_NAMES[j.state]})", state=j.state)
        p = self._file(jid)
        if not p.exists():
            raise ReviewError(404, "결과가 없습니다(먼저 실행하세요)")
        with gzip.open(p, "rt", encoding="utf-8") as f:
            doc = json.load(f)
        with self.lock:
            self.loaded[jid] = doc
            while len(self.loaded) > 4:
                self.loaded.popitem(last=False)
        return doc

    # ------------------------------------------------------------ 결과(모두 원장에서)
    def _sel(self, doc, conds):
        keys = [c["key"] for c in doc["conds"]]
        if conds:
            want = [c for c in str(conds).split(",") if c]
            bad = [c for c in want if c not in keys]
            if bad:
                raise ReviewError(400, f"없는 조건: {', '.join(bad)}")
            keys = want
        return {k: doc["results"][k] for k in keys}, {k: doc["packs"][k] for k in keys}

    @staticmethod
    def _item(doc, item):
        p = next(iter(doc["packs"].values()))
        if item not in p["currencies"]:
            raise ReviewError(400, f"없는 품목(재화·재료): {item}")
        return item

    @staticmethod
    def _t(doc, t):
        obs = [float(x) for x in doc["obs_times"]]
        if t in (None, ""):
            return obs[-1]
        try:
            x = float(t)
        except ValueError:
            raise ReviewError(400, "관측 시각은 숫자") from None
        if x <= 0:
            raise ReviewError(400, "관측 시각은 양수")
        return x

    def result(self, jid, item="hanner", t=None, conds=None):
        doc = self._doc(jid)
        item = self._item(doc, item or "hanner")
        T = self._t(doc, t)
        res, packs = self._sel(doc, conds)
        times = sorted(set([float(x) for x in doc["obs_times"]] + [T]))
        summ = E.summarize(res, packs, item, times)
        names = {c["key"]: c["name"] for c in doc["conds"]}
        conds_l = [c for c in doc["conds"] if c["key"] in res]
        rows = E.table_rows(conds_l, summ, names, T)
        bins = list(range(int(doc["run"].get("bins") or 60), int(max(times)) + 1, int(doc["run"].get("bins") or 60)))
        if not bins or bins[-1] < max(times):
            bins.append(max(times))
        fl = E.flow(res, packs, item, bins)
        sinks = OrderedDict()
        for cid, per in summ.items():
            x = next(p for p in per if abs(p["t"] - T) < 1e-9)
            tot = sum(x["sinks"].values())
            pk = packs[cid]
            sinks[cid] = {"total": tot, "groups": [{"name": k, "amount": v, "share": (v / tot) if tot else None,
                                                     "stages": sorted([{"key": i, "name": pk["investments"][i]["name"],
                                                                        "amount": a} for i, a in x["by_inv"].items()
                                                                       if E.sink_of(pk, i) == k],
                                                                      key=lambda d: -d["amount"])}
                                                    for k, v in sorted(x["sinks"].items(), key=lambda kv: -kv[1])],
                          "cons_total": x["cons_total"]}
        p0 = next(iter(packs.values()))
        return {"job": jid, "item": item, "item_name": p0["currencies"][item].get("name", item), "t": T,
                "times": times, "rows": rows, "columns": [{"key": k, "label": lab} for k, lab in E.TABLE_COLS],
                "flow": fl, "sinks": sinks, "names": names, "plan": doc["plan"], "run": doc["run"],
                "items": [{"key": k, "name": v.get("name", k)} for k, v in p0["currencies"].items()
                          if v.get("kind") != "progress"],
                "basis": "1인(표본) 평균. 생산 = 지급 유입, 소비 = 성장 결제. 표본별 원장에서 계산"}

    def growth(self, jid, t=None, conds=None):
        doc = self._doc(jid)
        res, packs = self._sel(doc, conds)
        T = self._t(doc, t)
        g = E.growth_summary(res, packs, [T])
        names = {c["key"]: c["name"] for c in doc["conds"]}
        return {"job": jid, "t": T, "rows": g, "names": names,
                "basis": "열린 단계 = 시간·선행 조건을 충족한 단계, 투자 단계 = 실제로 결제한 단계. 합산 전투력 점수는 만들지 않는다"}

    def roadmap(self, jid, cond=None, items=None, bins=None, cycle=None):
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        step = int(bins or doc["run"].get("bins") or 60)
        if not 5 <= step <= 1440:
            raise ReviewError(400, "구간은 5~1440분")
        mx = float(doc["run"]["minutes"])
        edges = [float(x) for x in range(step, int(mx) + 1, step)]
        if not edges or edges[-1] < mx:
            edges.append(mx)
        p0 = next(iter(packs.values()))
        its = [x for x in str(items or "").split(",") if x] or self._main_items(p0)
        for it in its:
            self._item(doc, it)
        cyc = None
        if cycle not in (None, "", "all"):
            try:
                cyc = int(cycle)
            except ValueError:
                raise ReviewError(400, "회차는 정수") from None
        rm = E.roadmap(res, packs, its, edges, cyc)
        names = {c["key"]: c["name"] for c in doc["conds"]}
        carry = E.carry_info(p0)
        nm = self._names(p0)
        sysn = {k: (v.get("name") or k) for k, v in ((p0.get("economy") or {}).get("systems") or {}).items()}
        sysn.update({inv["growth_system"]: inv.get("category") or inv["growth_system"]
                     for inv in p0["investments"].values() if inv.get("growth_system")})
        carry.update(keep_names=[nm.get(k, k) for k in carry["keep_items"]],
                     reset_names=[nm.get(k, k) for k in carry["reset_items"]],
                     reset_growth_names=[sysn.get(k, k) for k in carry["reset_growth"]])
        return {"job": jid, "rows": rm, "items": [{"key": k, "name": p0["currencies"][k].get("name", k)} for k in its],
                "names": names, "cycle": cyc, "carry": carry,
                "cycles": max((r.get("cycles") or 1) for rs in res.values() for r in rs)}

    @staticmethod
    def _main_items(pack):
        new_items = []
        for inv in pack["investments"].values():
            if inv.get("growth_system"):
                for k in inv.get("cost", {}):
                    if k not in new_items:
                        new_items.append(k)
        base = ["hanner"] if "hanner" in pack["currencies"] else []
        return base + [k for k in new_items if k not in base] or list(pack["currencies"])[:4]

    def ledger(self, jid, cond, sample=0, item=None, limit=2000):
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        if len(res) != 1:
            raise ReviewError(400, "조건 하나를 고르세요")
        cid = next(iter(res))
        recs = res[cid]
        try:
            i = int(sample)
        except (TypeError, ValueError):
            raise ReviewError(400, "표본 번호는 정수") from None
        if not 0 <= i < len(recs):
            raise ReviewError(400, f"표본 번호 0~{len(recs) - 1}")
        if item:
            self._item(doc, item)
        r = recs[i]
        rows = E.ledger_rows(packs[cid], r, item or None)
        idn = E.identity(packs[cid], r)
        return {"job": jid, "cond": cid, "sample": i, "cohort": r["cohort"], "order": r["order"], "idx": r["idx"],
                "cohort_name": COHORT_NAMES.get(r["cohort"], r["cohort"]),
                "order_name": E.ORDER_NAMES.get(r["order"], r["order"]), "rows": rows[:int(limit)],
                "total_rows": len(rows), "identity": idn,
                "identity_ok": all(v["opening"] + v["received"] + v["refund"] - v["spent"] - v["expired"]
                                   == v["closing"] for v in idn.values()),
                "samples": len(recs)}

    def export_csv(self, jid, kind="results", item="hanner", cond=None):
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        conds = [c for c in doc["conds"] if c["key"] in res]
        if kind == "results":
            item = self._item(doc, item or "hanner")
            return E.results_csv(conds, packs, res, item, [float(x) for x in doc["obs_times"]]), f"econ_{item}.csv"
        if kind == "ledger":
            if len(res) != 1:
                raise ReviewError(400, "원장 내보내기는 조건 하나")
            cid = next(iter(res))
            if item:
                self._item(doc, item)
            return E.ledger_csv(packs[cid], res[cid], conds[0]["name"], item or None, limit=200000), \
                f"ledger_{cid}.csv"
        raise ReviewError(400, "kind는 results 또는 ledger")

    def export_xlsx(self, jid, cond=None):
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        conds = [c for c in doc["conds"] if c["key"] in res]
        items = self._main_items(next(iter(packs.values())))
        return E.export_xlsx(conds, packs, res, items, [float(x) for x in doc["obs_times"]], doc["run"]), \
            f"econ_{jid}.xlsx"
