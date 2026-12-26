"""53차 강화 설계 ↔ 성장 경로: 원본에서 설계 문서를 만들고, 채택안을 엑셀 정책으로 적고, 저장된 표본의 원장에서 실제 적용을 센다.

- base_doc: 원본 팩 + packs/enhance/<게임>.json(선택 재료의 근거와 초기값) → 처음 여는 설계 문서.
- apply_tables: 설계안마다 「강화보조재」 행과 실험 조건 행을 더한 새 원본 표. 원본은 바꾸지 않는다.
- attempts: 표본 하나의 강화 시도 영수증(시도 전 보유 · 제작 · 결제 · 결과 · 시도 뒤 보유). 엔진 상태가 아니라 저장된 거래만 읽는다.
- aggregate: 조건 하나의 1인 평균 시도·적용률·하향·대기와 재료의 들어온 곳·쓴 곳.
"""
from __future__ import annotations

import copy
import json
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

from . import enhance as H

DATA = Path(__file__).resolve().parents[1] / "packs" / "enhance"


class ApplyError(ValueError):
    pass


# ---------------------------------------------------------------- 원본 → 설계 문서
def guide_of(game):
    p = DATA / f"{game}.json"
    return json.loads(p.read_text(encoding="utf-8")) if game and game.isidentifier() and p.is_file() else None


def gears(pack):
    """확률 강화가 있는 성장 대상 [{"key","name","from","steps":[{"to","rates"(%),"cost"}]}]. 한 단계라도 확률이 있는 구간만 이어서 담는다."""
    by = OrderedDict()
    for inv in pack["investments"].values():
        if inv.get("chance") and inv.get("growth_target"):
            by.setdefault(inv["growth_target"], []).append(inv)
    out = []
    for key, rows in by.items():
        rows.sort(key=lambda v: v["growth_stage"])
        steps = [{"to": v["growth_stage"], "rates": [round(100 * p, 6) for p in [v["chance"]["rate"], *(v["chance"].get("after_fail") or [])]], "cost": dict(v.get("cost") or {}),
                  "fail": v["chance"].get("fail") or "keep"} for v in rows]
        run = [steps[-1]]
        for s in reversed(steps[:-1]):
            if s["to"] != run[0]["to"] - 1:
                break
            run.insert(0, s)
        name = rows[-1]["name"].rsplit(" +", 1)[0]
        out.append({"key": key, "name": name, "level": next((int(w[:-2]) for w in name.split() if w.endswith("레벨") and w[:-2].isdigit()), None), "from": run[0]["to"] - 1, "steps": run})
    return out


def _use(aid, tos):
    return {str(t): [{"aid": aid, "from": 0}] for t in tos}


def templates(tos):
    """처음 놓이는 비교안. 기본 · 일반 상시 · 상위 상시 · 마지막 단계만 상위 · 사용자가 고칠 혼합안."""
    last = tos[-1]
    return [{"id": "none", "name": "기본 강화", "use": {}, "short": "base", "fixed": True},
            {"id": "basic", "name": "일반 상시", "use": _use("basic", tos), "short": "base", "fixed": True},
            {"id": "high", "name": "상위 상시", "use": _use("high", tos), "short": "base", "fixed": True},
            {"id": "last", "name": "마지막만 상위", "use": _use("high", [last]), "short": "base", "fixed": True},
            {"id": "mix", "name": "내 혼합안", "use": {**_use("basic", tos[:-1]), str(last): [{"aid": "high", "from": 0}]}, "short": "lower"}]


def base_doc(pack, meta, game):
    """처음 여는 화면에 필요한 것: 장비 목록, 설계 문서, 품목 이름, 근거, 가상 예시. 확률 강화가 없는 원본이면 gears가 비어 있다."""
    gs, g = gears(pack), guide_of(game) or {}
    names = {k: v["name"] for k, v in pack["currencies"].items()}
    key = {v: k for k, v in names.items()}
    aids = OrderedDict()
    for k, a in (g.get("aids") or {"basic": {"name": "일반", "full": "선택 재료(일반)", "item_name": "선택 재료(일반)", "up": 0}, "high": {"name": "상위", "full": "선택 재료(상위)", "item_name": "선택 재료(상위)", "up": 0}}).items():
        a = copy.deepcopy(a)
        nm = a.pop("item_name")
        a["item"] = key.get(nm, f"new:{nm}")
        names.setdefault(a["item"], nm)
        aids[k] = a
    for a in aids.values():
        a["make"] = {key.get(n, f"new:{n}"): q for n, q in (a.get("make") or {}).items()}
        for i in a["make"]:
            names.setdefault(i, i.removeprefix("new:"))
    used = {i for x in gs for s in x["steps"] for i in s["cost"]} | {i for a in aids.values() for i in [a["item"], *a["make"]]}
    src = {k: meta.get(k) for k in ("id", "name", "label", "sha")}
    out = {"gears": gs, "names": {k: names[k] for k in sorted(used)}, "facts": g.get("facts") or [], "source": src, "design": None, "virtual": None}
    if gs:
        pick = next((x for x in gs if x["key"] == g.get("gear")), gs[0])
        out["designs"] = {x["key"]: design_of(out, x, aids, g.get("focus")) for x in gs}      # 장비를 바꿀 때 쓰는 처음 값
        out["design"] = out["designs"][pick["key"]]
        if g.get("virtual"):
            out["virtual"] = virtual_of(out["design"], g["virtual"])
            out["names"][f"new:{g['virtual']['item']}"] = g["virtual"]["item"]
    return out


def design_of(base, gear, aids, focus=None):
    tos = [s["to"] for s in gear["steps"]]
    return {"v": 1, "name": f"{gear['name']} +{tos[0] - 1} → +{tos[-1]}", "source": base["source"], "gear": {"key": gear["key"], "name": gear["name"], "level": gear["level"], "value": None},
            "from": tos[0] - 1, "to": tos[-1], "focus": focus if focus in tos else tos[-1], "steps": [{"to": s["to"], "rates": s["rates"], "cost": s["cost"], "loss": {"items": {}, "gear": 0}} for s in gear["steps"]],
            "prices": {}, "aids": copy.deepcopy(aids), "plans": templates(tos), "base": "none", "pick": "high", "crit": None, "budget": None}


def virtual_of(design, v):
    """검산용 가상 예시: 시도 원가를 한 품목으로 묶고 선택 재료를 순증 단가로만 적는다. 원본과 이어지지 않으므로 경로에는 넣지 않는다."""
    d = copy.deepcopy(design)
    item = f"new:{v['item']}"
    d.update(name=v["name"], note=v["note"], source={"id": None, "name": v["name"], "label": v["name"], "sha": None}, prices={item: {"v": 1, "kind": "eval", "src": v["src"]}})
    for s in d["steps"]:
        s["cost"] = {item: v["cost"][str(s["to"])]}
    for k, a in d["aids"].items():
        a.update(get="buy", price={"v": v["price"][k], "kind": "eval", "src": v["src"]})
    return d


# ---------------------------------------------------------------- 설계안 → 엑셀 정책
def _pack_items(design, tables):
    return {r["key"] for r in tables["items"]} | {a["item"] for a in design["aids"].values()}


def apply_check(design, plan, pack):
    """이 안을 성장 경로에 넣을 수 없는 까닭 목록(넣을 수 있으면 빈 목록)."""
    out = []
    if not design["gear"].get("key") or design["gear"]["key"] not in {v.get("growth_target") for v in pack["investments"].values()}:
        return ["원본에 없는 장비입니다"]
    for to in H.tos_of(design):
        why = H.blocked(design, plan, to)
        if why:
            out.append(why)
        st = H.step_of(design, to) or {}
        lo = st.get("loss") or {}
        if lo.get("gear") or any((lo.get("items") or {}).values()):
            out.append(f"+{to}: 실패할 때 더 잃는 재료·장비 값은 성장 경로가 아직 다루지 않습니다")
        if any(c not in pack["currencies"] for c in st.get("cost") or {}):
            out.append(f"+{to}: 원본에 없는 품목이 비용에 있습니다")
        if f"{design['gear']['key']}@{to}" not in pack["investments"]:
            out.append(f"+{to}: 원본에 없는 단계입니다")
    for k in dict.fromkeys(r["aid"] for rs in (plan.get("use") or {}).values() for r in rs if r.get("aid")):
        a = design["aids"][k]
        if a.get("get") != "make" or not a.get("make"):
            out.append(f"{a['full'] if a.get('full') else a['name']}: 구하는 방법(제작 재료)이 없어 비용을 낼 수 없습니다. 제작 재료를 적으면 실행할 수 있습니다")
            continue
        for i in a["make"]:
            if i not in pack["currencies"] and not any(x["item"] == i and x.get("make") for x in design["aids"].values()):
                out.append(f"{a['name']}: 제작 재료 가운데 원본에 없는 품목이 있습니다")
    return list(dict.fromkeys(out))


def _row(like, **kw):
    r = {k: None for k in like}
    r.update(kw)
    return r


def apply_tables(design, plans, tables, pack, names, base_cond):
    """설계안들을 실험 조건으로 더한 새 표와 조건 키 [(안 ID, 조건 키)]. 기준 조건(base_cond)의 변수는 그대로 물려받는다."""
    T = copy.deepcopy(tables)
    gear, tos = design["gear"]["key"], H.tos_of(design)
    exp = next((r for r in T["experiments"] if r["key"] == base_cond), None)
    if exp is None:
        raise ApplyError("기준 실험 조건이 없습니다")
    for p in plans:
        bad = apply_check(design, p, pack)
        if bad:
            raise ApplyError(f"{p['name']}: {bad[0]}")
    # 1) 단계표에서 바꾼 확률·비용(모든 안에 똑같이 적용된다)
    for to in tos:
        st, inv = H.step_of(design, to), pack["investments"][f"{gear}@{to}"]
        row = next(r for r in T["growth_stages"] if r["target"] == gear and r["stage"] == to)
        now = [round(100 * x, 6) for x in [inv["chance"]["rate"], *(inv["chance"].get("after_fail") or [])]] if inv.get("chance") else None
        if st["rates"] != now:
            row["rate"], row["after_fail"] = st["rates"][0] / 100, [f"{x / 100:g}" for x in st["rates"][1:]] or None
            row["status"] = "assumed"
        if {k: v for k, v in st["cost"].items() if v} != inv["cost"]:
            like = next(r for r in T["costs"] if r["growth"] == gear and r["stage"] == to)
            T["costs"] = [r for r in T["costs"] if not (r["growth"] == gear and r["stage"] == to)]
            T["costs"] += [_row(like, growth=gear, stage=to, order=(like["order"] or 0) + i, item=c, qty=n) for i, (c, n) in enumerate(st["cost"].items()) if n]
    # 2) 원본에 없는 선택 재료와 제작식
    used = list(dict.fromkeys(r["aid"] for p in plans for rs in (p.get("use") or {}).values() for r in rs if r.get("aid")))
    have, chain = {r["key"] for r in T["items"]}, []

    def need(k):
        if k in chain:
            return
        for i in design["aids"][k]["make"]:
            sub = H.aid_by_item(design, i)
            if sub and sub != k:
                need(sub)
        chain.append(k)
    for k in used:
        need(k)
    key_of = {}
    for k in chain:
        a = design["aids"][k]
        key_of[a["item"]] = a["item"] if a["item"] in have else f"enh_{k}"
    for k in chain:
        a = design["aids"][k]
        item, nm = key_of[a["item"]], names.get(a["item"]) or a["name"]
        note = "강화 설계 화면에서 적음" + (f" · {a['assume']}" if a.get("assume") else "")
        if item not in have:
            like = T["items"][0]
            T["items"].append(_row(like, key=item, order=len(T["items"]) + 1, name=nm, cls="material", unit="개", origin=next((r["origin"] for r in T["items"] if r["key"] in a["make"] and r.get("origin")), None), role=note, spendable=True, scope="character"))
            have.add(item)
        want = {key_of.get(i, i): n for i, n in a["make"].items()}
        outs = [l["conv"] for l in T["conv_lines"] if l["side"] == "out" and l["item"] == item]
        same = [c for c in outs if {l["item"]: l["qty"] for l in T["conv_lines"] if l["conv"] == c and l["side"] == "in"} == want]
        if not same:
            T["conv_lines"] = [l for l in T["conv_lines"] if l["conv"] not in outs]
            T["conversions"] = [c for c in T["conversions"] if c["key"] not in outs]
            c, like, ll = f"enh_make_{k}", tables["conversions"][0], tables["conv_lines"][0]
            T["conversions"].append(_row(like, key=c, order=len(T["conversions"]) + 1, name=f"{nm} 제작", kind="craft", trigger="need", status="official" if a.get("level") == "공식" else "assumed", basis=note))
            T["conv_lines"] += [_row(ll, conv=c, side="in", item=i, qty=n, basis=note) for i, n in want.items()] + [_row(ll, conv=c, side="out", item=item, qty=1, basis=note)]
    # 3) 안마다 보조재 행 + 실험 조건
    aid_cols = ("plan", "order", "name", "growth", "stage", "item", "qty", "add", "fails", "rank", "drop_item", "drop_qty", "short", "cap", "status", "basis")
    T["aid"] = [dict({c: None for c in aid_cols}, **r) for r in T.get("aid") or []]
    keys, ranks = [], {k: i + 1 for i, k in enumerate(design["aids"])}
    taken = {r["key"] for r in T["experiments"]}
    inherit = [r for r in T["exp_vars"] if r["exp"] == base_cond]
    for n, p in enumerate(plans, 1):
        cond, plan = f"E{n:02d}", f"enh_{p['id']}"
        while cond in taken:
            cond = "E" + cond
        taken.add(cond)
        any_use = False
        for to in tos:
            rules = [r for r in (p.get("use") or {}).get(str(to)) or [] if r.get("aid")]
            if p.get("short") == "lower":        # 「한 단계 낮은 재료로」: 화면에서 고른 재료 아래 순위의 줄을 같은 실패 횟수부터 함께 적는다
                rules = rules + [{"aid": k, "from": r.get("from") or 0, "_low": True} for r in rules for k in design["aids"] if ranks[k] < ranks[r["aid"]] and design["aids"][k].get("make")
                                 and not any(x["aid"] == k for x in rules)]
            for r in rules:
                a, any_use = design["aids"][r["aid"]], True
                if key_of.get(a["item"]) is None:
                    key_of[a["item"]] = a["item"]
                T["aid"].append({"plan": plan, "order": len(T["aid"]) + 1, "name": f"{p['name']} · {a.get('full') or a['name']}", "growth": gear, "stage": to, "item": key_of[a["item"]],
                                 "qty": a.get("per") or 1, "add": round(H.up_of(a, to) / 100, 6), "fails": r.get("from") or None, "rank": ranks[r["aid"]],
                                 "drop_item": a["swap"]["item"] if a.get("mode") == "swap" else None, "drop_qty": a["swap"]["qty"] if a.get("mode") == "swap" else None,
                                 "short": None if p.get("short", "base") == "base" else p["short"], "cap": a.get("cap"),
                                 "status": {"공식": "OFFICIAL", "이용자 글": "COMMUNITY"}.get(a.get("level"), "ASSUMPTION"), "basis": f"강화 설계 「{design['name']}」 · {a.get('assume') or a.get('full') or a['name']}"})
        T["experiments"].append(_row(exp, key=cond, order=len(T["experiments"]) + 1, set="강화 설계", name=p["name"], growth="source", parent=base_cond,
                                     desc=f"{design['name']} · 재료가 없으면: {H.SHORTS[p.get('short') or 'base']}" + (f" · {p['memo']}" if p.get("memo") else "")))
        vs = [dict(v, exp=cond) for v in inherit if not (any_use and v.get("target") == "policies.alt_plan")]
        if any_use:
            like = T["exp_vars"][0]
            vs.append(_row(like, exp=cond, var="설정 변경", target="policies.alt_plan", value=json.dumps(plan)))
            for k in used:
                a = design["aids"][k]
                if a.get("have") and any(r.get("aid") == k for rs in p["use"].values() for r in rs):
                    vs.append(_row(like, exp=cond, var="초기 보유", target=key_of[a["item"]], value=str(a["have"])))
        for i, v in enumerate(vs, 1):
            v["seq"] = i
        T["exp_vars"] += vs
        keys.append((p["id"], cond))
    return T, keys


# ---------------------------------------------------------------- 원장 → 시도 영수증
def _same(w, c):
    return w["free"] if w and c == w.get("bound") else c


def attempts(pack, rec, target=None):
    """표본 하나의 확률 강화 시도를 원장에서 되짚는다. 시도 하나 = {t, stage, fails(앞선 연속 실패), before, craft, pay, aid, want, rate, ok, after, short, waited}.
    두 지갑(귀속·일반)은 한 재화로 합쳐 센다. 모든 수량은 거래에서 더한 값이고 엔진의 잔고를 읽지 않는다."""
    inv, conv, w = pack["investments"], pack.get("conversions") or {}, pack.get("wallets")
    w = w if w and w.get("on", True) else None
    pol = pack["policies"]
    rows = defaultdict(list)
    for a in (pol.get("alt_plans") or {}).get(pol.get("alt_plan")) or []:
        if "add" in a:
            rows[a["investment"]].append(a)
    bal, pos, tx = Counter(), 0, rec["tx"]
    for c, n in (rec.get("open") or {}).items():
        bal[_same(w, c)] += n
    fails, waits, used_alt, out = Counter(), {}, {}, []

    def walk(to):
        nonlocal pos
        while pos < to:
            _t, k, _src, c, q, *_ = tx[pos]
            bal[_same(w, c)] += q if k == 0 else -q
            pos += 1
    for seq, t, actor, kind, key, extra in rec.get("glog") or []:
        if key not in inv or not inv[key].get("chance"):
            continue
        if kind == "aidwait":
            waits.setdefault(key, (t, extra))
            continue
        if kind == "alt":
            used_alt[key] = extra
            continue
        if kind not in ("ok", "fail"):
            continue
        end = seq
        a = end                                   # pos보다 앞은 앞 시도의 거래다(같은 분에 이어서 시도하면 시각만으로는 못 가른다)
        while a > pos and tx[a - 1][1] == 1 and tx[a - 1][2] == key and abs(tx[a - 1][0] - t) < 1e-3:
            a -= 1
        b = a
        aid = used_alt.pop(key, None)
        if aid:                                   # 이 시도에 넣을 재료를 만든 거래: 같은 분에 바로 앞에서 이어진 변환
            while b > pos and tx[b - 1][2] in conv and abs(tx[b - 1][0] - t) < 1e-3:
                b -= 1
        walk(b)
        before = Counter(bal)
        craft, pay = [], Counter()
        for _t, k, src, c, q, *_ in tx[b:a]:
            craft.append([src, _same(w, c), q if k == 0 else -q])
        for _t, _k, _s, c, q, *_ in tx[a:end]:
            pay[_same(w, c)] += q
        walk(end)
        ch, f = inv[key]["chance"], fails[(actor, key)]
        chance = [ch["rate"], *(ch.get("after_fail") or [])]
        base = chance[min(f, len(chance) - 1)]
        cand = sorted((x for x in rows.get(key, ()) if x.get("fails", 0) <= f), key=lambda x: (-x.get("rank", 1), -x.get("fails", 0))) if base < 1 else []
        want = cand[0] if cand else None
        got = next((x for x in rows.get(key, ()) if x["id"] == aid), None) if aid else None
        wait = waits.pop(key, None)
        if wait and t - wait[0] < 1e-6:             # 보유 0이어도 같은 순간에 만들어 넣었으면 기다린 것이 아니다
            wait = None
        if target is None or inv[key].get("growth_target") == target:
            out.append({"t": t, "key": key, "stage": inv[key].get("growth_stage"), "fails": f, "base": base, "rate": min(1.0, base + (got["add"] if got and "add" in got else 0)), "want": want["id"] if want else None,
                        "aid": aid, "ok": kind == "ok", "before": dict(before), "craft": craft, "pay": dict(pay), "after": dict(bal), "wait": round(t - wait[0], 2) if wait else None,
                        "short": _short(pack, want, before, inv[key], w) if want and aid != want["id"] else []})
        fails[(actor, key)] = 0 if kind == "ok" else f + 1
    return out


def _short(pack, want, before, inv, w):
    """쓰려던 재료를 못 넣은 시도에서 제작식의 어떤 재료가 모자랐는가(이번 시도의 원래 비용을 남긴 뒤). 완성품이 없고 만들 재료도 모자란 경우만 적는다."""
    make = next((c for c in (pack.get("conversions") or {}).values() if (c.get("outputs") or {}).get(want["id"])), None)
    if make is None:
        return [want["id"]]
    base = inv.get("cost") or {}
    return [c for c, n in make["inputs"].items() if before.get(_same(w, c), 0) - base.get(c, 0) < n] or [want["id"]]


# ---------------------------------------------------------------- 조건 하나의 집계
def tally(pack, recs, target, watch=()):
    """표본 묶음의 합(합치기 쉬운 수만). watch = 들어온 곳·쓴 곳을 나눠 셀 품목."""
    inv, conv, w = pack["investments"], pack.get("conversions") or {}, pack.get("wallets")
    goal = max((k for k, v in inv.items() if v.get("growth_target") == target), key=lambda k: inv[k]["growth_stage"])
    rated = {k for k, v in inv.items() if (v.get("chance") or {}).get("rate", 1) < 1}
    w = w if w and w.get("on", True) else None
    A = {"n": 0, "bad": 0, "stage": {}, "short": Counter(), "in": {c: Counter() for c in watch}, "out": {c: Counter() for c in watch}, "late": {c: Counter() for c in watch}, "left": Counter(), "open": Counter(), "reach": 0,
         "other": Counter(), "made": Counter()}
    for rec in recs:
        A["n"] += 1
        if rec.get("error"):
            A["bad"] += 1
            continue
        done = next((i for i, g in enumerate(rec.get("glog") or []) if g[3] == "ok" and g[4] == goal), None)
        cut = rec["glog"][done][0] if done is not None else len(rec["tx"]) + 1
        A["reach"] += done is not None
        seen = set()
        for a in attempts(pack, rec):
            mine = inv[a["key"]].get("growth_target") == target
            if not mine:
                A["other"]["tries"] += 1
                A["other"]["want"] += a["want"] is not None
                A["other"]["used"] += a["aid"] is not None
                continue
            s = A["stage"].setdefault(str(a["stage"]), Counter())
            s["people"] += a["stage"] not in seen
            seen.add(a["stage"])
            s["tries"] += 1
            s["rolls"] += a["base"] < 1
            s["want"] += a["want"] is not None
            s["used"] += a["want"] is not None and a["aid"] == a["want"]
            s["lower"] += a["aid"] is not None and a["aid"] != a["want"]
            s["plain"] += a["want"] is not None and a["aid"] is None
            s["waits"] += a["wait"] is not None
            s["waited"] += a["wait"] or 0
            s["ok"] += a["ok"]
            if a["want"] is not None and a["aid"] is None:
                A["short"].update(_same(w, c) for c in a["short"])
        for c, n in (rec.get("open") or {}).items():
            if _same(w, c) in A["in"]:
                A["open"][_same(w, c)] += n
                A["left"][_same(w, c)] += n
        for i, (_t, k, src, c, q, *_) in enumerate(rec["tx"]):
            c = _same(w, c)
            if k == 0 and src in conv:
                A["made"][c] += q if c in A["in"] else 0
            if c not in A["in"]:
                continue
            A["left"][c] += q if k == 0 else -q
            if k == 0:
                A["in"][c][src] += q
            else:
                part = "gear" if src in inv and inv[src].get("growth_target") == target else "enhance" if src in rated or src in inv and inv[src].get("chance") else src if src in conv else "grow"
                A["out"][c][part] += q
                if i >= cut:
                    A["late"][c][part] += q
    return A


def merge(a, b):
    for k, v in b.items():
        if isinstance(v, Counter):
            a[k].update(v)
        elif isinstance(v, dict):
            for x, y in v.items():
                a[k].setdefault(x, Counter()).update(y)
        else:
            a[k] += v
    return a


def summary(A, pack, target, names):
    """합 → 1인 평균. 분모는 언제나 표본 전체다(그 단계에 이르지 못한 사람은 0번 시도한 것으로 센다)."""
    n, conv = max(1, A["n"] - A["bad"]), pack.get("conversions") or {}
    src = {**{k: v["name"] for k, v in pack["contents"].items()}, **{k: v["name"] for k, v in (pack.get("claims") or {}).items()}, **{k: v["name"] for k, v in conv.items()}}

    def label(k):
        if k in src:
            return src[k]
        r = (pack.get("reward_rules") or {}).get(k) or {}
        return src.get(r.get("content") or r.get("source")) or src.get(k.split("/")[1] if "/" in k else k) or k
    st = [dict(stage=int(k), people=v["people"], **{f: v[f] / n for f in ("tries", "rolls", "want", "used", "lower", "plain", "waits", "waited", "ok")},
               share=v["used"] / v["want"] if v["want"] else None) for k, v in sorted(A["stage"].items(), key=lambda x: int(x[0]))]
    flows = []
    for c in A["in"]:
        rows = Counter()
        for k, q in A["in"][c].items():
            rows[label(k)] += q
        outs = {"gear": "이 장비 강화", "enhance": "다른 장비 강화", "grow": "그 밖의 성장"}
        flows.append({"item": c, "name": names.get(c) or pack["currencies"][c]["name"], "open": A["open"][c] / n, "got": sum(rows.values()) / n, "spent": sum(A["out"][c].values()) / n, "left": A["left"][c] / n,
                      "in": [[k, q / n] for k, q in rows.most_common()], "out": [[outs.get(k) or src.get(k, k), q / n, A["late"][c][k] / n] for k, q in A["out"][c].most_common()]})
    want, used = sum(x["want"] for x in st), sum(x["used"] for x in st)
    return {"n": A["n"], "bad": A["bad"], "reach": A["reach"], "stages": st, "want": want, "used": used, "share": used / want if want else None, "lower": sum(x["lower"] for x in st), "plain": sum(x["plain"] for x in st),
            "waits": sum(x["waits"] for x in st), "waited": sum(x["waited"] for x in st), "flows": flows, "other": {k: v / n for k, v in A["other"].items()},
            "short": [[names.get(c) or pack["currencies"][c]["name"], q / n] for c, q in A["short"].most_common()]}


# ---------------------------------------------------------------- 끝난 실행 → 화면·엑셀·데모가 함께 읽는 문서
KIND = {"ok": "성공", "fail": "실패"}


def _labels(pack, names):
    cur = {k: names.get(k) or v["name"] for k, v in pack["currencies"].items()}
    src = {**{k: v["name"] for k, v in (pack.get("conversions") or {}).items()}, **{k: v["name"] for k, v in pack["investments"].items()}}
    return cur, src


def path_doc(tempo, m, link, cache=None, watch=None):
    """경로 실행 하나 → 안마다 {적용, 재료 수지, 목표, 챕터, 끝난 까닭}. 저장된 표본을 다시 읽어 세고, 한 번 센 값은 기억해 둔다."""
    from . import tempo_run as R
    key = m["run"]
    if cache is not None and key in cache:
        return cache[key]
    d, target = link["design"], link["design"]["gear"]["key"]
    stone = watch_items(d)
    out = {"run": m["run"], "samples": m["samples"], "seed": m["seed"], "days": m["days"], "cohort": m["cohorts"][0], "engine": m["engine"], "source": link["source"], "gear": d["gear"]["name"], "from": d["from"], "to": d["to"],
           "at": link["at"], "tech": sum((m.get("errors") or {}).values()), "plans": []}
    for p in link["plans"]:
        k, cell = tempo._cell(m, p["cond"], m["cohorts"][0]["key"], m["orders"][0]["key"])
        pack, A = tempo._pack(m, p["cond"]), None
        w = [c for c in [*stone, *(i for i in pack["currencies"] if i.startswith("enh_"))] if c in pack["currencies"]]
        for s, n in R.shards_of(m["samples"]):
            recs = R.load(tempo.shards, cell["behaviour"], k[1], k[2], m["seed"], s, n)
            if recs is None:
                raise ApplyError("저장된 표본이 없습니다. 같은 조건으로 다시 실행하세요")
            a = tally(pack, recs, target, w)
            A = a if A is None else merge(A, a)
        sm, pick = cell["summary"], summary(A, pack, target, link["names"])
        goals = [{"key": c["key"], "name": c["name"], "ch": c["ch"], "plan": c["plan"], "need": c["need"], "n": c["n"], "done": c["time"]["play"]["achieved"], "ontime": c["state"]["in_time"] / c["n"],
                  **{f: c["time"]["play"].get(f) for f in ("mean", "p50", "p90", "p95")}, "gear": c.get("measure") == target, "value": c["value"]} for c in sm["criteria"] if not c.get("unset") and "time" in c]
        ch = [{"key": c["key"], "name": c["name"], "plan": c["plan"], "n": c["n"], "done": c["time"]["play"]["achieved"], "ontime": c["state"]["in_time"] / c["n"], **{f: c["time"]["play"].get(f) for f in ("mean", "p50", "p90", "p95")}} for c in sm["chapters"] if "time" in c]
        out["plans"].append({**p, "use": pick, "goals": goals, "chapters": ch, "ends": sm["ends"], "bad": sm["bad"], "pick": picks(cell, target, sm)})
    if cache is not None:
        cache[key] = out
    return out


def watch_items(design):
    """수지를 나눠 볼 품목: 단계 비용의 재료와 제작에 쓰는 재료(설계 문서에 있는 품목)."""
    out = [i for s in design["steps"] for i in s["cost"]] + [i for a in design["aids"].values() for i in [*(a.get("make") or {}), a["item"]]]
    return list(dict.fromkeys(out))


def picks(cell, target, sm):
    """원장으로 열어 볼 표본: 이 장비의 마지막 목표에 먼저·중앙·늦게 닿은 사람."""
    i = next((n for n, c in reversed(list(enumerate(sm["criteria"]))) if c.get("measure") == target and "time" in c), None)
    if i is None:
        return []
    at = sorted((r["cr"][i]["first"][0], r["i"]) for r in cell["rows"] if r["cr"][i]["first"])
    if not at:
        return []
    return [{"name": nm, "idx": at[min(len(at) - 1, int(q * (len(at) - 1)))][1], "play": at[min(len(at) - 1, int(q * (len(at) - 1)))][0]} for nm, q in (("빠른 쪽(P10)", .1), ("중앙(P50)", .5), ("느린 쪽(P90)", .9))]


def person_doc(tempo, m, link, cond, idx):
    """표본 한 명의 강화 시도 전부: 시도 전 보유, 제작, 결제, 결과, 시도 뒤 보유. 앞 시도 뒤 보유와 다음 시도 전 보유 사이의 차이(그 사이 받은·쓴 양)도 적는다."""
    from . import econ as E, tempo as T, tempo_run as R
    k, cell = tempo._cell(m, cond, m["cohorts"][0]["key"], m["orders"][0]["key"])
    pack = tempo._pack(m, cond)
    s = idx - idx % R.SHARD
    recs = R.load(tempo.shards, cell["behaviour"], k[1], k[2], m["seed"], s, min(R.SHARD, m["samples"] - s))
    rec = next(r for r in recs if r["idx"] == idx)
    L = T.Line(rec, pack, T.index_of(pack))
    cur, src = _labels(pack, link["names"])
    d = link["design"]
    show = [c for c in [*watch_items(d), *(i for i in pack["currencies"] if i.startswith("enh_"))] if c in cur]
    rows, last = [], None
    for a in attempts(pack, rec, d["gear"]["key"]):
        if a["base"] >= 1 and len((pack["investments"][a["key"]]["chance"].get("after_fail") or [])) == 0:
            continue
        craft = {}
        for sc, c, q in a["craft"]:
            craft.setdefault(sc, {})[c] = craft.get(sc, {}).get(c, 0) + q
        rows.append({"t": a["t"], "play": round(L.play(a["t"]), 1), "to": a["stage"], "fails": a["fails"], "base": a["base"], "rate": a["rate"], "want": cur.get(a["want"], a["want"]), "aid": cur.get(a["aid"], a["aid"]), "ok": a["ok"], "wait": a["wait"],
                     "short": [cur[c] for c in a["short"]], "before": {c: a["before"].get(c, 0) for c in show}, "between": {c: a["before"].get(c, 0) - last.get(c, 0) for c in show if a["before"].get(c, 0) != last.get(c, 0)} if last is not None else {},
                     "craft": [{"name": src.get(sc, sc), "items": v} for sc, v in craft.items()], "pay": a["pay"], "after": {c: a["after"].get(c, 0) for c in show}})
        last = a["after"]
    idn = E.identity(pack, rec)
    return {"run": m["run"], "cond": cond, "idx": idx, "seed": m["seed"], "items": {c: cur[c] for c in show} | {c: cur[c] for r in rows for c in r["pay"] if c in cur}, "rows": rows, "identity_ok": all(v["ok"] for v in idn.values())}


def path_sheets(sheet, doc):
    """경로 결과 시트 넷. 화면과 같은 문서를 그대로 적는다."""
    never, t = "미도달", lambda v: "미도달" if v is None else v  # noqa: E731
    head = [f"{doc['source'].get('label')} · {doc['cohort']['name']} · {doc['samples']:,}명 · 최대 {doc['days']}일 · 시드 {doc['seed']} · 기술 오류 {doc['tech']}명"]
    rows = [[p["name"], SHORT_NAME[p["short"]], f"+{s['stage'] - 1}→+{s['stage']}", s["people"], s["tries"], s["rolls"], s["want"], s["used"], s["share"], s["lower"], s["plain"], s["waits"], s["waited"]] for p in doc["plans"] for s in p["use"]["stages"]]
    sheet("경로_적용", head[0] + " · 횟수는 전체 표본 1인 평균", ["비교안", "재료가 없으면", "단계", "이 단계에 도전한 사람", "시도", "확률 시도", "재료를 쓰려던 시도", "그 재료로 한 시도", "실제 적용률", "낮은 재료로 바꿈", "재료 없이 진행", "기다린 횟수", "기다린 분(접속 시간)"], rows)
    rows = [[p["name"], f["name"], k, nm, q, late] for p in doc["plans"] for f in p["use"]["flows"] for k, nm, q, late in [("처음", "시작 재고", f["open"], None), *[("받은 양", a, b, None) for a, b in f["in"]], *[("쓴 양", a, b, c) for a, b, c in f["out"]], ("끝", "끝 재고", f["left"], None)]]
    sheet("경로_재료수지", head[0] + " · 전체 표본 1인 평균", ["비교안", "품목", "구분", "내용", "양", f"그 가운데 +{doc['to']} 이후"], rows, {0: 18, 1: 22, 3: 44})
    for name, f in (("경로_목표", "goals"), ("경로_챕터", "chapters")):
        rows = [[p["name"], g["name"], g["plan"], g["n"], g["done"], g["ontime"], g["mean"] if g["mean"] is not None else never, t(g["p50"]), t(g["p90"]), t(g["p95"])] for p in doc["plans"] for g in p[f]]
        sheet(name, head[0] + " · 누적 플레이 분 · 분위수의 분모는 전체 표본", ["비교안", "목표" if f == "goals" else "챕터", "목표 분", "전체 표본", "달성", "기한 내 달성률(전체 분모)", "달성자 평균", "P50", "P90", "P95"], rows, {0: 18, 1: 34})
    sheet("경로_끝난까닭", head[0], ["비교안", "끝난 까닭", "사람"], [[p["name"], k, v] for p in doc["plans"] for k, v in [*p["ends"].items(), ("기술 오류", p["bad"])]])


SHORT_NAME = H.SHORTS
