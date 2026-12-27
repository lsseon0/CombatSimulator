"""41차 경제 실험 웹 API: 콘텐츠·재화·성장 구조 보기, 실험 조건 구성·일괄 실행, 결과 비교(원장 기반).

- 원본은 로드맵 API의 원본 보관소를 같이 쓴다(예시·올린 엑셀). 웹은 엑셀 원본을 덮어쓰지 않는다.
- 실험 조건은 원본 입력 행 사본에 변수를 적용해 만든다(econ.resolve: 순서 무관·충돌 차단·변경 전후). 조건끼리 섞이지 않는다.
- 42차: 실행 키에 계산 규칙 판(econ.CALC)을 넣는다. 이전 규칙의 저장 결과는 「이전 계산 규칙」으로 구분해 보인다.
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
import time
from collections import OrderedDict
from datetime import date
from pathlib import Path

from .. import econ as E
from .. import flowplan
from .. import wbrun as W
from ..workbook import GROWTH_CLASS, ITEM_CLASS, KINDS, source_tables
from ..xlsx import saved_stamp
from .. import reward_policy as RP
from .review_api import ReviewError

JOB_RE = re.compile(r"^e-[a-f0-9]{16}$")
KEY_RE = re.compile(r"^[\w\-@/.:]{1,80}$")
COHORT_NAMES = {"novice_25": "초보 · 25분 접속", "expert_25": "숙련 · 25분 접속",
                "novice_50": "초보 · 50분 접속", "expert_50": "숙련 · 50분 접속"}
CONV_KINDS = {"exchange": "교환", "buy": "상점 구매", "open": "상자·캡슐 열기", "dismantle": "분해", "craft": "제작"}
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
        self._old_meta = {}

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
        try:
            T0 = self._tables(sid)[0]
        except ReviewError:
            T0 = {}

        def draws(x):
            return [{"p": d["p"], "grant": [{"item": k, "name": names.get(k, k), "qty": q}
                                            for k, q in (d.get("grant") or {}).items()]} for d in x.get("draws") or []]
        convs = [{"key": k, "name": c.get("name") or k, "kind": CONV_KINDS.get(c.get("kind"), c.get("kind")),
                  "status": c.get("status"), "basis": c.get("basis"), "limit": c.get("limit"),
                  "inputs": [{"item": i, "name": names.get(i, i), "qty": q} for i, q in (c.get("inputs") or {}).items()],
                  "outputs": [{"item": i, "name": names.get(i, i), "qty": q} for i, q in (c.get("outputs") or {}).items()],
                  "draws": draws(c), "rolls": c.get("rolls", 1) if c.get("draws") else None}
                 for k, c in (pack.get("conversions") or {}).items()]
        claims = [{"key": k, "name": c.get("name") or k, "every": E.every(c), "basis": c.get("basis"),
                   "grant": [{"item": i, "name": names.get(i, i), "qty": q} for i, q in (c.get("grant") or {}).items()],
                   "choose": [[{"item": i, "name": names.get(i, i), "qty": q} for i, q in g.items()] for g in c.get("choose") or []],
                   "gear": [((pack.get("gear") or {}).get(g) or {}).get("name") or g for g in c.get("gear") or []]}
                  for k, c in (pack.get("claims") or {}).items()]
        contents = []
        for cid, c in pack["contents"].items():
            rules = [(rid, r) for rid, r in pack["reward_rules"].items() if r["content"] == cid]
            contents.append({"key": cid, "name": c["name"], "kind": KINDS.get(c.get("kind"), c.get("kind")),
                             "minutes": c["minutes"].get("success"), "region": c.get("region"),
                             "region_name": (pack.get("regions") or {}).get(c.get("region"), {}).get("name"),
                             "open": not c.get("unlock"),
                             "rewards": [{"rule": rid, "when": r["when"], "chance": r.get("chance", 1),
                                          "grant": [{"item": k, "name": names.get(k, k), "qty": q}
                                                    for k, q in r.get("grant", {}).items()],
                                          "draws": draws(r), "rolls": r.get("rolls", 1) if r.get("draws") else None,
                                          "limit": r.get("limit"),
                                          "items": [names.get(x, x) for x in r.get("items", [])]}
                                         for rid, r in rules]})
        cls_name = dict(ITEM_CLASS)
        off_sys = {k for k, s in (eco.get("systems") or {}).items() if s.get("enabled") is False}
        off_tg = {k for k, t in (eco.get("targets") or {}).items() if t.get("system") in off_sys}
        off_uses = {}
        for c in T0.get("costs") or []:
            if c.get("growth") in off_tg and c.get("qty"):
                off_uses[c["item"]] = off_uses.get(c["item"], 0) + 1
        items = []
        for k, c in pack["currencies"].items():
            # 얻는 곳 = 전투 보상(확정·확률표) + 임무·미션·달성 보상 + 교환·개봉·분해. 쓰는 곳 = 켜진 성장 항목 + 교환. 꺼 둔 성장은 따로 센다
            prod, uses = len(E.givers(pack, k)), len(E.takers(pack, k))
            items.append({"key": k, "name": c.get("name", k), "cls": c.get("kind"),
                          "cls_name": cls_name.get(c.get("kind"), c.get("kind")), "sources": prod, "uses": uses, "uses_off": off_uses.get(k, 0),
                          "origin": c.get("origin"),
                          "region_name": (pack.get("regions") or {}).get(c.get("origin"), {}).get("name"),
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
        est = eco.get("stages") or {}
        tcost = {}                            # 47차: 꺼진 시스템도 원본 비용을 보인다(실행 수치 아님)
        for c in T0.get("costs") or []:
            tcost.setdefault((c.get("growth"), c.get("stage")), []).append(
                {"item": c.get("item"), "name": names.get(c.get("item"), c.get("item")), "qty": c.get("qty")})

        def _st(tk, n):
            x = est.get(f"{tk}@{n}") or {}
            return {"status": x.get("status"), "note": x.get("note")}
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
                                                for k, q in inv["cost"].items()],
                                       **_st(t["key"], inv["growth_stage"])})
            if s.get("enabled") is False:
                for t in tg:
                    for st in range(int(t.get("start") or 0) + 1, int(t.get("max") or 0) + 1):
                        stages.append({"key": f"{t['key']}@{st}", "target": t.get("name"), "stage": st,
                                       "name": None, "minutes": None, "cost": tcost.get((t["key"], st), []),
                                       "disabled": True, **_st(t["key"], st)})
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
        conds = [{**c, "said": E.said_all(c.get("vars"), T0)} for c in E.list_conditions(eco)]      # 바꾸는 값의 문장은 서버가 만든다
        # 45차 원본 시간표(회차·누적 분) · 성장목표/행동목표 — 같은 원본 컴파일 결과에서(실행 수치 아님)
        regions = pack.get("regions") or {}
        by_stage = {}
        for cid, c in pack["contents"].items():
            if c.get("stage"):
                by_stage.setdefault(c["stage"], []).append({"key": cid, "name": c["name"]})
        timetable = [{"key": st.get("key"), "cycle": st.get("cycle"), "minutes": st.get("minutes"),
                      "level": st.get("level"), "name": st.get("name"), "act": st.get("act"),
                      "region_name": (regions.get(st.get("region")) or {}).get("name") or st.get("region"),
                      "intent": st.get("intent"), "choice": st.get("choice"), "cell": st.get("_ref"),
                      "contents": by_stage.get(st.get("key"), []),
                      **{k: st.get(k) for k in ("days", "repeat", "systems", "invest", "supply", "sink", "policy", "memo")
                         if st.get(k) is not None}}
                     for st in (res.get("roadmap") or {}).get("stages") or []]
        inv_name = {k: v.get("name", k) for k, v in pack["investments"].items()}
        goals = [{"key": gk, "name": g.get("name"), "purpose": g.get("purpose"), "stage": g.get("roadmap_stage"),
                  "deadline": (g.get("deadline") or {}).get("value"), "deadline_unit": (g.get("deadline") or {}).get("unit"),
                  "needs": [inv_name.get(i, i) for i in g.get("required_investments") or []]}
                 for gk, g in (pack.get("goals") or {}).items()]
        ptab = T0.get("play_goals") or []
        linked = {}
        for x in T0.get("assumption_links") or []:
            linked[x.get("assume")] = linked.get(x.get("assume"), 0) + 1
        assumptions = [{**{k: a.get(k) for k in ("key", "name", "unit", "value", "base", "low", "high", "why", "scope")},
                        "links": linked.get(a.get("key"), 0),
                        "editable": a.get("editable") is not False and bool(linked.get(a.get("key")))}
                       for a in T0.get("assumptions") or []]
        loot = [{"content": r.get("content"), "content_name": names.get(r.get("content"), r.get("content")),
                 "group": r.get("group"), "item": r.get("item"), "name": r.get("item_name") or names.get(r.get("item")),
                 "qty": r.get("qty"), "chance": r.get("chance"), "basis": r.get("basis")} for r in T0.get("loot") or []]
        play_goals = [{"key": r.get("key"), "name": r.get("name") or r.get("label"), "stage": r.get("stage")}
                      for r in ptab]
        return {"source": meta, "timetable": timetable, "goals_list": goals, "play_goals": play_goals, "title": res["info"].get("title") or meta.get("label"), "counts": cnt,
                "notice": res["info"].get("notice"), "contents": contents, "items": items,
                "conversions": convs, "claims": claims, "assumptions": assumptions, "loot": loot,
                "existing_growth": existing, "systems": systems,
                "invest_policies": list((eco.get("invest_policies") or {}).values()),
                "invest_policy": eco.get("invest_policy"), "experiments": conds,
                "obs_times": eco.get("obs_times") or [60, 120, 180, 240, 300, 360, 420],
                "run": E.run_config(eco), "vars": E.var_catalog(), "default_item": E.default_item(pack),
                "cohorts": [{"key": k, "name": COHORT_NAMES.get(k, c.get("label") or k)} for k, c in pack["cohorts"].items()],
                "orders": [{"key": k, "name": v} for k, v in E.ORDER_NAMES.items()],
                "carry": E.carry_info(pack), "goals": len(pack.get("goals") or {})}

    def data_status(self, sid):
        """47차 원본 「자료 상태」: 생성기가 원본과 함께 만든 전체 자료 상태(공식 DB 행마다 상태·실행 여부·제외 사유·
        필요한 입력). 내장 예시 원본에만 있고, 원본 파일의 해시가 같을 때만 보인다(다른 판에 붙이지 않는다)."""
        _res, meta = self._source(sid)
        name = meta.get("name") or ""
        known = {fn for _k, fn, _l in W.EXAMPLES}
        if meta.get("kind") != "example" or name not in known:
            return {"available": False, "reason": "이 원본에는 생성기가 만든 자료 상태 목록이 없어요(직접 올린 파일)"}
        p = W.WB_DIR / (name[:-5] + ".status.json")
        if not p.is_file():
            return {"available": False, "reason": "이 원본에는 자료 상태 목록이 없어요"}
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("source_sha") != meta.get("sha"):
            return {"available": False, "reason": "자료 상태 목록이 이 원본 판과 다릅니다(생성기를 다시 실행해야 함)"}
        return {"available": True, **doc}

    def flow(self, sid, cond=None, minutes=None, day=None):
        """52차 원본 > 재화 흐름: 재화마다 나오는 곳·드는 곳과 「재화정책」 표의 판정. 원본의 지급·비용으로 계산한 최대치이고 시뮬레이션 결과가 아니다.
        cond = 엑셀 실험 조건 키(비우면 원본 그대로), minutes = 하루 접속 분(비우면 원본의 대표 유형),
        day = 어느 날의 규칙으로 셀 것인가(비우면 시작하는 날)."""
        tables, combat, res, meta = self._tables(sid)
        eco = res.get("economy") or {}
        conds, pack, name = E.list_conditions(eco), res["pack"], "원본 그대로"
        kinds = [{"minutes": c["session_minutes"], "label": c.get("label") or COHORT_NAMES.get(k, k)} for k, c in pack["cohorts"].items() if c.get("session_minutes")]
        try:
            mins = int(minutes) if minutes not in (None, "") else None
        except ValueError:
            mins = 0
        if mins is not None and not 1 <= mins <= 1440:
            raise ReviewError(400, "하루 접속 시간은 1~1440분 사이의 정수로 적으세요")
        if mins is None:
            rep = pack["cohorts"].get(next(iter((eco.get("run") or {}).get("cohorts") or []), None)) or {}
            mins = rep.get("session_minutes") or (kinds[0]["minutes"] if kinds else 60)
        if cond:
            c = next((x for x in conds if x["key"] == cond), None)
            if c is None:
                raise ReviewError(404, "이 원본에 없는 실험 조건이에요")
            pack, _r, errs, _t = E.build(tables, combat, c, E.run_config(eco))
            if errs:
                raise ReviewError(400, "이 조건은 오류가 있어 볼 수 없어요: " + str(errs[0].get("message")))
            name = c["name"]
        try:
            day = date.fromisoformat(day).isoformat() if day else None
        except ValueError:
            raise ReviewError(400, "날짜는 YYYY-MM-DD로 적으세요") from None
        v = flowplan.view(pack, res.get("flow_policies"), mins, day)
        return {**v, "source": meta["id"], "sha": meta["sha"], "cond": cond or "", "cond_name": name, "conds": [{"key": c["key"], "name": c["name"]} for c in conds if c.get("vars")],
                "kinds": kinds, "has_policy": bool(res.get("flow_policies"))}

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
                    g = c.get("growth") or "source"
                    if g not in ("none", "selected", "source"):
                        raise ReviewError(400, f"조건 {key}: 추가 성장은 none / selected / source")
                    sy = c.get("systems") or []
                    if not isinstance(sy, list) or not all(isinstance(x, str) and KEY_RE.match(x) for x in sy):
                        raise ReviewError(400, f"조건 {key}: 선택 성장 형식 오류")
                    out.append({"key": key, "name": str(c.get("name") or key)[:80],
                                "prod": None if c.get("prod") is None else str(c.get("prod"))[:80],
                                "cons": None if c.get("cons") is None else str(c.get("cons"))[:80],
                                "growth": g, "systems": list(sy), "base": c.get("base") if isinstance(c.get("base"), str)
                                else None,
                                "vars": [self._var(v) for v in c.get("vars") or []]})
                if len({c["key"] for c in out}) != len(out):
                    raise ReviewError(400, "같은 조건 키가 두 번 있습니다")
                if not out:
                    raise ReviewError(400, "실험 조건이 없습니다. 조건을 하나 이상 고르세요(빈 실행은 하지 않습니다)")
                return out
            keys = b.get("keys") or list(allc)
            if not keys:
                raise ReviewError(400, "실험 조건이 없습니다")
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
        if "days" in r or "minutes" in out:       # 일수를 비우고 분을 보내면 누적 분으로 실행한다(분 입력을 조용히 무시하지 않음)
            d = r.get("days")
            try:
                out["days"] = None if d in (None, "") else int(d)
            except (TypeError, ValueError):
                raise ReviewError(400, "days: 정수") from None
            if out["days"] is not None and not 1 <= out["days"] <= 365:
                raise ReviewError(400, "days: 1~365")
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
        problems, warnings, applied = [], [], []
        resolved = {}
        for c in conds:
            rs = E.resolve(tables, c)
            resolved[c["key"]] = rs["tables"]
            for e in rs["errors"]:
                problems.append({"cond": c["key"], "name": c["name"], **e})
            for w in rs["warnings"]:
                warnings.append({"cond": c["key"], "name": c["name"], **w})
            r = E.run_of(c, run)
            ch = list(rs["changes"])
            for k, lab in (("minutes", "플레이 시간"), ("days", "플레이 일수"), ("cohorts", "플레이어 유형"), ("orders", "조작 순서")):
                if r.get(k) != run.get(k):
                    ch.append({"var": lab, "desc": lab, "field": lab, "before": run.get(k), "after": r.get(k)})
            applied.append({"key": c["key"], "name": c["name"], "growth": rs.get("growth"), "active": rs.get("active"),
                            "changes": ch})
        return {**p, "list": [{"key": c["key"], "name": c["name"], "prod": c.get("prod"), "cons": c.get("cons"),
                               "growth": c.get("growth"), "systems": c.get("systems"), "vars": c.get("vars")}
                              for c in conds], "problems": problems, "warnings": warnings, "applied": applied,
                "policy": self.policy_verdicts(b.get("source"), tables, resolved),
                "input_key": _sha({"source": meta["sha"], "conds": conds, "run": run})[:16],
                "limit": {"conditions": E.MAX_CONDITIONS, "runs": E.MAX_RUNS}}

    # ------------------------------------------------------------ 45차 조건별 정책 판정(같은 판정 함수)
    VERDICT = {"above": "범위 초과", "below": "범위 미만", "zero": "권장량 0", "forbidden": "금지 위반",
               "exception_ok": "승인된 예외", "when_mismatch": "지급 시점 다름", "conflict": "정책 충돌",
               "unknown_policy": "없는 정책", "exception_invalid": "예외 미연결·무효", "exception_unapproved": "예외 미승인"}

    def policy_verdicts(self, sid, tables, resolved):
        """조건마다 바뀐 지급 행(규칙·품목)의 정책 판정. 정책은 이 원본의 현재 정책 판(웹·엑셀 공통 저장소),
        판정은 reward_policy.evaluate(원본 판정과 같은 함수)에 조건의 수량만 바꿔 넣는다. 수량을 맞추지 않는다."""
        sp = self.app.srcpolicy
        ver = sp.latest(sid)
        rec = sp._read(sid, ver)
        res, _ev, _p, _sha = sp.judge(sid, rec["tables"])
        pc = res.get("policy_check")
        if not pc:
            return {"version": ver, "state": rec.get("state"), "rows": [], "conds": {}}
        base = {(str(r.get("rule")), str(r.get("item"))): r.get("qty") for r in tables.get("rewards") or []}
        touched = []
        for _cid, T in resolved.items():
            for r in T.get("rewards") or []:
                k = (str(r.get("rule")), str(r.get("item")))
                if k in base and r.get("qty") != base[k] and k not in touched:
                    touched.append(k)
        names = self._names(res["pack"]) if res.get("pack") else {}
        rows_meta = []
        for rule, item in touched:
            pl = RP.row_plans(pc, rule, item)
            src = next((r for r in pc["rows"] if r["rule"] == rule and r["item"] == item), {})
            rows_meta.append({"rule": rule, "item": item, "content": src.get("content"),
                              "content_name": names.get(src.get("content"), src.get("content")),
                              "item_name": names.get(item, item), "when": src.get("when"),
                              "base_qty": base[(rule, item)], "cells": src.get("cells"),
                              "plans": [{"key": p["key"], "min": p["min"], "max": p["max"], "forbid": p["forbid"],
                                         "cells": p["cells"]} for p in pl]})
        today = self.app.srcpolicy.now()[:10]
        out = {}
        for cid, T in resolved.items():
            q = {(str(r.get("rule")), str(r.get("item"))): r.get("qty") for r in T.get("rewards") or []}
            rows = [dict(x, qty=q.get((x["rule"], x["item"]), x["qty"])) for x in pc["rows"]]
            ev = RP.evaluate(dict(pc, rows=rows), today)
            per = []
            for m in rows_meta:
                fs = RP.row_findings(ev, m["rule"], m["item"])
                codes = [f["code"] for f in fs]
                if not m["plans"]:
                    v, why = "정책 미설정", "이 지급 행에 연결된 정책 계획이 없습니다"
                else:
                    hit = next((c for c in ("forbidden", "exception_ok", "above", "below", "zero", "when_mismatch",
                                            "conflict", "unknown_policy") if c in codes), None)
                    v = self.VERDICT.get(hit, "정상(범위 안)")
                    why = next((f["message"] for f in fs if f["code"] == hit), None) if hit else "정책 범위 안"
                per.append({"rule": m["rule"], "item": m["item"], "qty": q.get((m["rule"], m["item"])),
                            "verdict": v, "why": why, "codes": codes})
            out[cid] = per
        return {"version": ver, "state": rec.get("state"), "state_name": sp._summary(rec)["state_name"],
                "rows": rows_meta, "conds": out}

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
        built, problems, applied = {}, [], {}
        resolved = {}
        for c in conds:
            pack, r, errs, _T, rs = E.build(tables, combat, c, run, detail=True)
            resolved[c["key"]] = _T
            if errs:
                problems += [{"cond": c["key"], "name": c["name"], **e} for e in errs]
            else:
                built[c["key"]] = (pack, r)
                applied[c["key"]] = {"run": r, "changes": rs["changes"], "active": rs["active"],
                                     "warnings": rs["warnings"], "growth": (rs.get("growth") or {}).get("mode"),
                                     "end": r["minutes"]}
        if problems:
            raise ReviewError(400, "실험 조건에 오류가 있어 실행하지 않았습니다", problems=problems[:30])
        pl = E.plan(conds, run)
        if pl["total"] <= 0:
            raise ReviewError(400, "실행할 표본이 없습니다(조건·플레이어 유형·조작 순서·표본 수를 확인하세요)",
                              plan=pl)
        if pl["total"] > E.MAX_RUNS:
            raise ReviewError(400, f"실행 수가 너무 많습니다: {pl['total']}(최대 {E.MAX_RUNS})")
        spec = {"source_sha": meta["sha"],
                "conds": [{k: c.get(k) for k in ("key", "name", "vars", "growth", "systems")} for c in conds],
                "run": run, "engine": W.ENGINE, "calc": E.CALC}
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
                    "conds": [dict({k: c.get(k) for k in ("key", "name", "prod", "cons", "vars", "axes", "growth",
                                                         "systems", "base", "cell")}, **applied[c["key"]])
                              for c in conds],
                    "run": run, "plan": pl, "obs_times": eco.get("obs_times") or [60, 120, 180, 240, 300, 360, 420],
                    "calc": E.CALC, "engine": W.ENGINE,
                    # 실행 당시 정책 판과 조건별 판정(나중에 정책을 고쳐도 이 실행은 이 판정으로 연다)
                    "policy": self.policy_verdicts(sid, tables, resolved)}
        th = threading.Thread(target=self._work, args=(j, built, meta_doc), daemon=True)
        th.start()
        return j.status() | {"reused": False}

    def _work(self, j, built, meta_doc):
        def prog(d, t):
            j.done = d
        try:
            results = E.run_all(built, workers=self.workers, progress=prog, cancel=lambda: j.cancel)
            empty = [cid for cid, recs in results.items() if not recs]
            if not results or empty:                 # 47차: 빈 결과를 완료로 두지 않는다
                raise E.EconError(f"표본 결과가 없는 조건: {', '.join(empty) or '전체'}")
            doc = dict(meta_doc, packs={cid: p for cid, (p, _r) in built.items()}, results=results)
            tmp = self._file(j.id).with_suffix(".part")
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
            tmp.replace(self._file(j.id))
            self._write_meta(j.id, self._summary(doc))
            j.state = "done"
        except E.EconError as e:
            j.state, j.error = ("cancelled" if j.cancel else "error"), str(e)
        except Exception as e:                       # 실행 오류는 상태로 보인다(화면 「오류」)
            j.state, j.error = "error", f"{type(e).__name__}: {e}"
        if j.state != "done":                        # 실패·취소도 목록에 남긴다(완료로 보이지 않게)
            self._write_meta(j.id, dict(self._summary(meta_doc), state=j.state, error=j.error))

    # ------------------------------------------------------------ 45차 실행 기록(파일에서 다시 만든다)
    @staticmethod
    def _summary(doc):
        src = doc.get("source") or {}
        return {"job": doc.get("job"), "state": "done", "source": {k: src.get(k) for k in ("id", "label", "name", "sha")},
                "conds": [{"key": c.get("key"), "name": c.get("name")} for c in doc.get("conds") or []],
                "total": (doc.get("plan") or {}).get("total"), "samples": (doc.get("run") or {}).get("samples"),
                "seed": (doc.get("run") or {}).get("seed"), "calc": doc.get("calc"), "engine": doc.get("engine"),
                "policy": doc.get("policy")}

    def _meta_path(self, jid):
        return self.root / f"{jid}.meta.json"

    def _write_meta(self, jid, m):
        m = dict(m, saved=time.strftime("%Y-%m-%d %H:%M:%S"))
        tmp = self._meta_path(jid).with_suffix(".part")
        tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._meta_path(jid))

    def _saved_at(self, jid):
        """이 결과를 저장한 시각(요약 파일, 없으면 결과 파일의 수정 시각). 서버를 다시 켜도 같다."""
        try:
            return json.loads(self._meta_path(jid).read_text(encoding="utf-8")).get("saved")
        except (OSError, ValueError):
            p = self._file(jid)
            return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime)) if p.exists() else None

    def history(self):
        """완료·실패·취소한 경제 실험 목록. 저장 폴더의 결과 파일에서 만든다(서버를 다시 켜도 같다, 읽기만 하고 다시 실행하지 않는다).
        요약 파일이 없는 예전 결과는 한 번 읽어 메모리에만 둔다(사용자 저장 폴더를 고치지 않는다)."""
        out, seen = [], set()
        for p in sorted(self.root.glob("e-*.meta.json")):
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            jid = m.get("job")
            if not jid or not JOB_RE.match(jid):
                continue
            if m.get("state", "done") == "done" and not self._file(jid).exists():
                m = dict(m, state="missing")
            seen.add(jid)
            out.append(m)
        for p in sorted(self.root.glob("e-*.json.gz")):
            jid = p.name[:-len(".json.gz")]
            if jid in seen or not JOB_RE.match(jid):
                continue
            m = self._old_meta.get(jid)
            if m is None:
                try:
                    with gzip.open(p, "rt", encoding="utf-8") as f:
                        doc = json.load(f)
                    m = dict(self._summary(doc), saved=time.strftime("%Y-%m-%d %H:%M:%S",
                                                                      time.localtime(p.stat().st_mtime)))
                except (OSError, ValueError, EOFError) as e:
                    m = {"job": jid, "state": "corrupt", "error": f"읽을 수 없는 결과 파일: {type(e).__name__}"}
                self._old_meta[jid] = m
            seen.add(jid)
            out.append(m)
        for j in list(self.jobs.values()):
            if j.id not in seen and j.state == "running":
                out.append({"job": j.id, "state": "running", "done": j.done, "total": j.total})
        for m in out:
            j = self.jobs.get(m.get("job"))
            if j and j.state == "running":
                m.update(state="running", done=j.done, total=j.total)
            m["state_name"] = STATE_NAMES.get(m.get("state"), {"missing": "결과 파일 없음",
                                                               "corrupt": "손상"}.get(m.get("state"), m.get("state")))
        out.sort(key=lambda m: m.get("saved") or "", reverse=True)
        return {"jobs": out, "busy": [m["job"] for m in out if m.get("state") == "running"]}

    def job(self, jid):
        jid = str(jid or "")
        j = self.jobs.get(jid)
        if j:
            return j.status()
        if JOB_RE.match(jid) and self._file(jid).exists():
            return {"job": jid, "state": "done", "state_name": STATE_NAMES["done"], "done": None, "total": None,
                    "error": None}
        if JOB_RE.match(jid) and self._meta_path(jid).exists():     # 재시작 뒤에도 실패·취소는 그 상태로
            try:
                m = json.loads(self._meta_path(jid).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                m = {}
            if m.get("state") in ("error", "cancelled"):
                return {"job": jid, "state": m["state"], "state_name": STATE_NAMES[m["state"]], "done": None,
                        "total": m.get("total"), "error": m.get("error")}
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
        """47차: 품목을 비우면 이 실행 원본의 기본 품목. 게임별 품목 키를 기본값으로 쓰지 않는다."""
        if not doc.get("packs"):
            raise ReviewError(409, "이 실행에는 표본 결과가 없습니다(빈 실행은 결과로 열지 않습니다)", state="empty")
        p = next(iter(doc["packs"].values()))
        if item in (None, ""):
            item = E.default_item(p)
            if item is None:
                raise ReviewError(400, "이 원본에는 경제 품목이 없습니다")
        if item not in E.currencies_of(doc["packs"]):
            raise ReviewError(400, f"없는 품목(재화·재료): {item}", items=E.econ_items(p)[:50])
        return item

    @staticmethod
    def _ends(doc, packs):
        out = [E.end_of(p) for p in packs.values()]
        return [x for x in out if x is not None] or [float(doc["run"]["minutes"])]

    def _t(self, doc, t, packs=None):
        """질의 시각. 비우면 고른 조건의 실제 종료 분(가장 늦은 것) — 구간 경계가 아니어도 그대로."""
        if t in (None, ""):
            return max(self._ends(doc, packs or doc["packs"]))
        try:
            x = float(t)
        except ValueError:
            raise ReviewError(400, "관측 시각은 숫자") from None
        if x <= 0:
            raise ReviewError(400, "관측 시각은 양수")
        return x

    @staticmethod
    def _calc(doc):
        """결과를 만든 계산 규칙. 42차 이전 저장 결과는 old(종료 뒤 활동·역산 기초 등 이전 규칙)."""
        return {"calc": doc.get("calc") or "econ-41", "old": doc.get("calc") != E.CALC,
                "note": None if doc.get("calc") == E.CALC else "이전 계산 규칙으로 만든 저장 결과입니다. 같은 조건으로 다시 실행하세요"}

    def _times(self, doc, packs, T):
        ends = self._ends(doc, packs)
        return sorted(set([float(x) for x in doc["obs_times"] if float(x) <= max(ends) + 1e-9] + ends + [T]))

    def result(self, jid, item=None, t=None, conds=None):
        doc = self._doc(jid)
        item = self._item(doc, item)
        res, packs = self._sel(doc, conds)
        T = self._t(doc, t, packs)
        times = self._times(doc, packs, T)
        summ = E.summarize(res, packs, item, times)
        names = {c["key"]: c["name"] for c in doc["conds"]}
        conds_l = [c for c in doc["conds"] if c["key"] in res]
        rows = E.table_rows(conds_l, summ, names, T)
        bins = list(range(int(doc["run"].get("bins") or 60), int(max(times)) + 1, int(doc["run"].get("bins") or 60)))
        if not bins or bins[-1] < max(times):
            bins.append(max(times))
        for e in self._ends(doc, packs):
            if e not in bins:
                bins.append(e)
        bins = sorted(b for b in bins if b <= max(times) + 1e-9)
        fl = E.flow(res, packs, item, bins)
        sinks = OrderedDict()
        for cid, per in summ.items():
            x = next(p for p in per if abs(p["t"] - T) < 1e-9)
            if x.get("ended"):
                sinks[cid] = {"total": None, "groups": [], "cons_total": None, "ended": True}
                continue
            tot = sum(x["sinks"].values())
            pk = packs[cid]
            sinks[cid] = {"total": tot, "groups": [{"name": k, "amount": v, "share": (v / tot) if tot else None,
                                                     "stages": sorted([{"key": i, "name": pk["investments"][i]["name"],
                                                                        "amount": a} for i, a in x["by_inv"].items()
                                                                       if E.sink_of(pk, i) == k],
                                                                      key=lambda d: -d["amount"])}
                                                    for k, v in sorted(x["sinks"].items(), key=lambda kv: -kv[1])],
                          "cons_total": x["cons_total"]}
        defs = E.currencies_of(doc["packs"])
        return {"job": jid, "item": item, "item_name": defs[item].get("name", item), "t": T,
                "times": times, "rows": rows, "columns": [{"key": k, "label": lab} for k, lab in E.TABLE_COLS],
                "flow": fl, "sinks": sinks, "names": names, "plan": doc["plan"], "run": doc["run"],
                "ends": {cid: E.end_of(p) for cid, p in packs.items()}, "source": doc.get("source"),
                "policy": doc.get("policy"),
                "conds": [{k: c.get(k) for k in ("key", "name", "growth", "active", "changes", "run", "end")}
                          for c in conds_l], **self._calc(doc),
                # 47차: 기준(첫 조건) 대비 효과 여부와 효과가 없을 때의 이유. 자동 순위·추천은 만들지 않는다
                "effects": E.effects(conds_l, res, packs, conds_l[0]["key"] if conds_l else None),
                "items": [{"key": k, "name": v.get("name", k)} for k, v in defs.items()
                          if v.get("kind") != "progress"],
                "basis": "1인(표본) 평균. 생산 = 지급 유입, 소비 = 성장 결제. 표본별 원장에서 계산"}

    def growth(self, jid, t=None, conds=None):
        doc = self._doc(jid)
        res, packs = self._sel(doc, conds)
        T = self._t(doc, t, packs)
        g = E.growth_summary(res, packs, [T])
        names = {c["key"]: c["name"] for c in doc["conds"]}
        return {"job": jid, "t": T, "rows": g, "names": names,
                "basis": "열린 단계 = 시간·선행 조건을 충족한 단계, 투자 단계 = 실제로 결제한 단계. 합산 전투력 점수는 만들지 않는다"}

    def stalls(self, jid, conds=None):
        """47차: 성장 정지·부족 보고(정지 시각·품목·부족량·단계). 부족은 실행 결과로 보인다."""
        doc = self._doc(jid)
        res, packs = self._sel(doc, conds)
        names = {c["key"]: c["name"] for c in doc["conds"]}
        return {"job": jid, "rows": E.stalls(res, packs), "names": names,
                "basis": "실행 끝 기준. 정지 시작 = 마지막 단계 변화 시각(중앙값), 부족량 = 다음 단계 비용 − 최종 재고"}

    def roadmap(self, jid, cond=None, items=None, bins=None, cycle=None):
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        step = int(bins or doc["run"].get("bins") or 60)
        if not 5 <= step <= 1440:
            raise ReviewError(400, "구간은 5~1440분")
        mx = max(self._ends(doc, packs))
        edges = [float(x) for x in range(step, int(mx) + 1, step)]
        if not edges or edges[-1] < mx:
            edges.append(mx)
        p0 = next(iter(packs.values()))
        its = [x for x in str(items or "").split(",") if x] or self._main_items(p0)
        for it in its:
            self._item(doc, it)
        defs = E.currencies_of(doc["packs"])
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
        return {"job": jid, "rows": rm, "items": [{"key": k, "name": defs[k].get("name", k)} for k in its],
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
        d = E.default_item(pack)
        base = [d] if d else []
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
        aud = E.audit(packs[cid], r)
        return {"job": jid, "cond": cid, "sample": i, "cohort": r["cohort"], "order": r["order"], "idx": r["idx"],
                "cohort_name": COHORT_NAMES.get(r["cohort"], r["cohort"]),
                "order_name": E.ORDER_NAMES.get(r["order"], r["order"]), "rows": rows[:int(limit)],
                "total_rows": len(rows), "identity": idn,
                # 독립 기초(엔진 기록) + 흐름 = 엔진 기말. 기초 기록이 없는 이전 결과는 None(검증 불가)
                "identity_ok": (None if any(v["ok"] is None for v in idn.values())
                                else all(v["ok"] for v in idn.values())),
                "audit": aud, "end": E.end_of(packs[cid]), "cut": r.get("cut"), **self._calc(doc),
                "samples": len(recs)}

    def sink(self, jid, cond, inv, item=None, t=None, cycle=None):
        """42차 소비처 단계 드릴: 조건·단계·품목·시각까지, 전 표본(미결제 표본도 분모). 표본별 결제와 거래."""
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        if len(res) != 1:
            raise ReviewError(400, "조건 하나를 고르세요")
        cid = next(iter(res))
        item = self._item(doc, item)
        T = self._t(doc, t, packs)
        cyc = None
        if cycle not in (None, "", "all"):
            try:
                cyc = int(cycle)
            except ValueError:
                raise ReviewError(400, "회차는 정수") from None
        if not isinstance(inv, str) or inv not in packs[cid]["investments"]:
            raise ReviewError(400, f"없는 단계: {inv}")
        d = E.sink_stage(res[cid], packs[cid], inv, item, T, cyc)
        names = {c["key"]: c["name"] for c in doc["conds"]}
        end = E.end_of(packs[cid])
        p = packs[cid]
        for r in d["rows"]:
            r["cohort_name"] = COHORT_NAMES.get(r["cohort"], r["cohort"])
            r["order_name"] = E.ORDER_NAMES.get(r["order"], r["order"])
        return {"job": jid, "cond": cid, "cond_name": names.get(cid, cid), "stage": d["name"], "inv": inv,
                "item": item, "item_name": E.currencies_of(doc["packs"])[item].get("name", item), "t": T, "n": d["n"],
                "total": d["total"], "mean": d["mean"], "payers": d["payers"], "rows": d["rows"],
                "ended": end is not None and T > end + 1e-9, "sink": E.sink_of(p, inv), "cycle": cyc,
                "basis": "선택 시각까지 이 단계에 이 품목으로 결제한 양. 1인 평균 = 합계 ÷ 전체 표본 수(결제하지 않은 표본 포함)"}

    def export_csv(self, jid, kind="results", item=None, cond=None):
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        conds = [c for c in doc["conds"] if c["key"] in res]
        if kind == "results":
            item = self._item(doc, item)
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

    def export_xlsx(self, jid, cond=None, scope="all", item=None, t=None):
        """결과 엑셀. scope = all(원본의 모든 경제 품목 · 모든 관측 시각) / view(현재 보기의 품목·시각)."""
        doc = self._doc(jid)
        res, packs = self._sel(doc, cond)
        conds = [c for c in doc["conds"] if c["key"] in res]
        items = E.econ_items({"currencies": E.currencies_of(packs)})
        if scope not in ("all", "view"):
            raise ReviewError(400, "scope는 all 또는 view")
        view = None
        if scope == "view":
            view = {"item": self._item(doc, item), "t": self._t(doc, t, packs)}
        times = self._times(doc, packs, self._t(doc, None, packs))
        return E.export_xlsx(conds, packs, res, items, times, doc["run"], scope=scope, view=view, created=saved_stamp(self._saved_at(jid))), \
            f"econ_{jid}_{'view' if scope == 'view' else 'all'}.xlsx"
