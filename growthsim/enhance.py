"""53차 강화 설계 계산: 단계별 확률·비용에서 시도 횟수·재료·총비용의 정확한 분포를 구한다.

- 입력은 설계 문서(dict) 하나다. 화면·저장·내보내기·경로 적용이 모두 이 문서를 쓴다. 웹 데모의 portfolio/site/enhance_calc.js는 같은 계산을
  브라우저에서 한다(두 결과의 일치는 tests/test_enhance.py가 독립 계산으로 확인한다).
- 확률은 %p 단위로 적는다. 시도 확률 = min(100, 그 차수의 기본 확률 + 보정). 이미 100%인 시도에는 선택 재료를 쓰지 않는다.
- 한 시도에 선택 재료는 한 종류만 넣는다(일반과 상위를 더하지 않는다).
- 값을 모르는 단가는 None이다. 0으로 채우지 않으며, 그 단가가 드는 금액만 「미산정」으로 둔다. 수량과 확률은 그대로 나온다.
- 여러 단계의 분위수는 경로 전체 분포에서 구한다. 단계별 분위수를 더하지 않는다.
- 어느 안이 낫다고 고르지 않는다. 기획자가 적은 기준을 넘었는지만 따로 알린다.
"""
from __future__ import annotations

import json
import math

CALC = "enhance/1"
EPS = 1e-12
MAX_TRIES = 400                 # 확정 차수가 없는 표에서 셈을 멈추는 시도 수
SWEEP = range(0, 11)            # 보정폭 비교의 편집 기본 범위(%p)
MC = 1000                       # 정확한 분포와 나란히 두는 표본 수
SHORTS = {"base": "선택 재료 없이 진행", "lower": "한 단계 낮은 재료로 진행", "wait": "재료를 구할 때까지 대기"}
METRICS = {"within": "N회 안에 성공할 확률(%)", "p90": "시도 P90(회)", "p95": "시도 P95(회)", "sure": "확정 강화까지 가는 비율(%)",
           "mean_cost": "평균 총비용", "p90_cost": "총비용 P90", "p95_cost": "총비용 P95"}
MIN_METRICS = ("within",)       # 클수록 기준을 넘는 지표. 나머지는 작을수록 넘는다


def _r6(x):
    return math.floor(x * 1e6 + .5) / 1e6


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def add_to(d, items, k=1.0):
    for c, n in items.items():
        if n:
            d[c] = d.get(c, 0) + n * k
    return d


# ---------------------------------------------------------------- 입력 읽기
def step_of(design, to):
    return next((s for s in design["steps"] if s["to"] == to), None)


def rate_at(step, i):
    r = step["rates"]
    return r[min(i, len(r) - 1)]


def up_of(aid, to):
    """이 단계의 보정(%p). 단계별 값이 있으면 그것만 쓴다(공통값에 더하지 않는다)."""
    v = (aid.get("ups") or {}).get(str(to))
    return v if v is not None else aid.get("up") or 0


def rule_at(plan, to, i):
    """i번 실패한 뒤의 시도에 쓸 선택 재료 키(없으면 None): 「n번 실패한 뒤부터」 가운데 가장 늦은 규칙 하나."""
    got = None
    for r in (plan.get("use") or {}).get(str(to)) or []:
        if (r.get("from") or 0) <= i and (got is None or (r.get("from") or 0) >= (got.get("from") or 0)):
            got = r
    return got["aid"] if got and got.get("aid") else None


def blocked(design, plan, to):
    """이 안을 이 단계에 쓸 수 없는 까닭(쓸 수 있으면 None)."""
    st = step_of(design, to)
    for r in (plan.get("use") or {}).get(str(to)) or []:
        k = r.get("aid")
        if not k:
            continue
        a = design["aids"].get(k)
        if a is None:
            return "없는 선택 재료입니다"
        cap = a.get("cap")
        if cap is not None and to - 1 > cap:
            return f"{a['name']}: 현재 +{to - 1} 장비에는 쓸 수 없습니다(현재 +{cap}까지)"
        up = up_of(a, to)
        if not _num(up) or not 0 <= up <= 100:
            return f"{a['name']}: 보정은 0~100%p 숫자여야 합니다"
        if st and a.get("mode") == "swap":
            sw = a.get("swap") or {}
            if not sw.get("item") or not _num(sw.get("qty")) or sw["qty"] <= 0:
                return f"{a['name']}: 대체할 기본 재료와 수량을 입력해야 합니다"
            if sw["qty"] > st["cost"].get(sw["item"], 0):
                return f"{a['name']}: 대체 수량이 +{to} 1회 비용보다 많습니다"
    if st is None:
        return f"+{to} 강화 단계의 자료가 없습니다"
    return None


def price_of(design, item):
    p = (design.get("prices") or {}).get(item) or {}
    return (p["v"], p.get("kind") or "eval") if _num(p.get("v")) else (None, None)


def aid_by_item(design, item):
    return next((k for k, a in design["aids"].items() if a.get("item") == item), None)


def get_one(design, key, seen=()):
    """선택 재료 하나를 구하는 데 드는 것: {"items": 제작에 쓰는 재료, "buy": 실제 구입비, "eval": 평가액, "missing": 단가를 모르는 품목}.
    제작식에 다른 선택 재료가 들어 있으면 그 재료를 구하는 방법까지 따라간다."""
    a = design["aids"][key]
    out = {"items": {}, "buy": 0.0, "eval": 0.0, "missing": []}
    if a.get("get") != "make":
        p = a.get("price") or {}
        if _num(p.get("v")):
            out["buy" if p.get("kind") == "buy" else "eval"] += p["v"]
        else:
            out["missing"].append(a["item"])
        return out
    if not a.get("make"):
        out["missing"].append(a["item"])
        return out
    for it, n in a["make"].items():
        sub = aid_by_item(design, it)
        if sub and sub != key and sub not in seen:
            g = get_one(design, sub, seen + (key,))
            add_to(out["items"], {it: n})
            add_to(out["items"], g["items"], n)
            out["buy"] += g["buy"] * n
            out["eval"] += g["eval"] * n
            out["missing"] += [m for m in g["missing"] if m not in out["missing"]]
            continue
        add_to(out["items"], {it: n})
        v, kind = price_of(design, it)
        if v is None:
            if it not in out["missing"]:
                out["missing"].append(it)
        else:
            out[kind] += v * n
    return out


def receipt(design, plan, to, i, used=None):
    """i번 실패한 뒤의 시도 1회 영수증. used = 이미 쓴 선택 재료 수(보유분을 먼저 쓴다)."""
    st = step_of(design, to)
    base = rate_at(st, i)
    key = rule_at(plan, to, i) if base < 100 else None
    a = design["aids"][key] if key else None
    up = up_of(a, to) if a else 0
    pay, off, aid = dict(st["cost"]), {}, {}
    make, own, got = {}, 0, 0
    m = {"base": 0.0, "acq": 0.0, "buy": 0.0, "eval": 0.0, "miss": [], "miss_aid": []}
    if a:
        n = a.get("per") or 1
        if a.get("mode") == "swap":
            off = {a["swap"]["item"]: a["swap"]["qty"]}
            pay[a["swap"]["item"]] -= a["swap"]["qty"]
        aid = {a["item"]: n}
        own = min(n, max(0, (a.get("have") or 0) - (used or {}).get(key, 0)))
        got = n - own
        if got:
            g = get_one(design, key)
            add_to(make, g["items"], got)
            m["miss_aid"] = g["missing"]
            m["buy"] += g["buy"] * got
            m["eval"] += g["eval"] * got
            m["acq"] = (g["buy"] + g["eval"]) * got
    for it, n in pay.items():
        if not n:
            continue
        v, kind = price_of(design, it)
        if v is None:
            m["miss"].append(it)
        else:
            m[kind] += v * n
            m["base"] += v * n
    return {"aid": key, "base_rate": base, "up": up, "rate": min(100, base + up), "base": dict(st["cost"]), "off": off, "pay": {k: v for k, v in pay.items() if v},
            "use": aid, "make": make, "own": own, "got": got, "money": m}


def loss_of(design, st):
    """실패 한 번에 더 잃는 것: (재료, 금액 또는 None). 장비 값은 「실패 때 잃는 비율」을 적었을 때만 들어간다."""
    lo = st.get("loss") or {}
    money, miss = 0.0, []
    for it, n in (lo.get("items") or {}).items():
        v, _k = price_of(design, it)
        if v is None:
            miss.append(it)
        else:
            money += v * n
    if lo.get("gear"):
        g = (design.get("gear") or {}).get("value")
        if _num(g):
            money += g * lo["gear"] / 100
        else:
            miss.append("장비 가치")
    return dict(lo.get("items") or {}), money, miss


# ---------------------------------------------------------------- 분포
def quant(dist, q):
    """[(값, 확률)] 가운데 누적 확률이 q 이상인 첫 값."""
    cum = 0.0
    for v, p in dist:
        cum += p
        if cum >= q - EPS:
            return v
    return dist[-1][0] if dist else None


def _dist(states, at):
    d = {}
    for k, p in states.items():
        d[k[at]] = d.get(k[at], 0) + p
    return sorted(d.items())


def _blank():
    return {"tries": 0.0, "qty": {}, "make": {}, "loss": {}, "aid": {}, "own": {}, "got": {}, "m_base": 0.0, "m_acq": {}, "m_loss": 0.0, "buy": 0.0, "eval": 0.0,
            "miss": [], "miss_aid": {}}


def walk(design, plan, tos):
    """단계들을 차례로 성공할 때까지. 상태 = (쓴 일반, 쓴 상위, 누적 금액, 누적 시도). 반환 (상태 분포, 전체 기대값, 단계별 기대값, 단계별 차수 표)."""
    keys = list(design["aids"])
    states = {(tuple(0 for _ in keys), 0.0, 0): 1.0}
    tot, per, rows = _blank(), {}, {}
    for to in tos:
        st = step_of(design, to)
        acc = _blank()
        l_items, l_money, l_miss = loss_of(design, st)
        cur, out, tab, i = states, {}, [], 0
        while cur and i < MAX_TRIES:
            reach = sum(cur.values())
            nxt, spent, first = {}, 0.0, None
            for (used, cost, n), pr in cur.items():
                r = receipt(design, plan, to, i, dict(zip(keys, used)))
                first = first or r
                p, m = r["rate"] / 100, r["money"]
                acc["tries"] += pr
                add_to(acc["qty"], r["pay"], pr)
                add_to(acc["make"], r["make"], pr)
                acc["m_base"] += m["base"] * pr
                acc["buy"] += m["buy"] * pr
                acc["eval"] += m["eval"] * pr
                acc["miss"] += [x for x in m["miss"] if x not in acc["miss"]]
                u2 = used
                if r["aid"]:
                    k, q = r["aid"], sum(r["use"].values())
                    for f, v in (("aid", q), ("own", r["own"]), ("got", r["got"]), ("m_acq", m["acq"])):
                        acc[f][k] = acc[f].get(k, 0) + v * pr
                    if m["miss_aid"]:
                        acc["miss_aid"][k] = m["miss_aid"]
                    u2 = tuple(x + (q if kk == k else 0) for kk, x in zip(keys, used))
                c1 = _r6(cost + m["base"] + m["acq"])
                spent += c1 * pr
                if p > 0:
                    s = (u2, c1, n + 1)
                    out[s] = out.get(s, 0) + pr * p
                if p < 1:
                    f = pr * (1 - p)
                    add_to(acc["loss"], l_items, f)
                    acc["m_loss"] += l_money * f
                    acc["miss"] += [x for x in l_miss if x not in acc["miss"]]
                    s = (u2, _r6(c1 + l_money), n + 1)
                    nxt[s] = nxt.get(s, 0) + f
            tab.append({"n": i + 1, "reach": reach, "base": first["base_rate"], "up": first["up"] if first["aid"] else 0, "rate": first["rate"], "aid": first["aid"],
                        "cum": 1 - sum(nxt.values()), "spent": spent / reach})
            cur, i = nxt, i + 1
            if sum(cur.values()) < 1e-10:
                break
        states, per[to], rows[to] = out, acc, tab
        for f in ("tries", "m_base", "m_loss", "buy", "eval"):
            tot[f] += acc[f]
        for f in ("qty", "make", "loss", "aid", "own", "got", "m_acq"):
            add_to(tot[f], acc[f])
        tot["miss"] += [x for x in acc["miss"] if x not in tot["miss"]]
        tot["miss_aid"].update(acc["miss_aid"])
    return states, tot, per, rows


def _pack(states, e):
    """기대값·분위수 묶음. 모르는 단가가 하나라도 쓰이면 금액은 None(미산정)이다."""
    tries = _dist(states, 2)
    miss = list(e["miss"]) + [x for v in e["miss_aid"].values() for x in v if x not in e["miss"]]
    miss = list(dict.fromkeys(miss))
    out = {"tries": e["tries"], "p50": quant(tries, .5), "p90": quant(tries, .9), "p95": quant(tries, .95), "qty": e["qty"], "make": e["make"], "loss": e["loss"],
           "aid": e["aid"], "own": e["own"], "got": e["got"], "missing": miss, "money": None}
    if not miss:
        d = _dist(states, 1)
        out["money"] = {"mean": e["m_base"] + sum(e["m_acq"].values()) + e["m_loss"], "buy": e["buy"], "eval": e["eval"], "loss": e["m_loss"], "acq": dict(e["m_acq"]),
                        "p50": quant(d, .5), "p90": quant(d, .9), "p95": quant(d, .95), "dist": [[v, p] for v, p in d]}
    return out


def solve(design, plan, tos):
    """안 하나를 단계 묶음 tos에 적용한 결과. 쓸 수 없는 단계가 있으면 {"error": 까닭}."""
    for to in tos:
        why = blocked(design, plan, to)
        if why:
            return {"error": why}
    states, tot, per, rows = walk(design, plan, tos)
    out = _pack(states, tot)
    out["_e"] = tot
    out["steps"] = {str(to): {"tries": per[to]["tries"], "aid": per[to]["aid"], "qty": per[to]["qty"], "make": per[to]["make"],
                              "mean": per[to]["m_base"] + sum(per[to]["m_acq"].values()) + per[to]["m_loss"] if not out["missing"] else None} for to in tos}
    if len(tos) == 1:
        t = rows[tos[0]]
        out["rows"] = t
        sure = t[-1]["rate"] >= 100
        out["sure"], out["sure_n"] = (t[-1]["reach"], len(t)) if sure else (None, None)
    return out


def within(res, n):
    """n회 안에 성공할 확률."""
    rows = res["rows"]
    return rows[min(n, len(rows)) - 1]["cum"] if n >= 1 else 0.0


def breakeven(plan_res, ref_res, key):
    """선택 재료 key의 손익분기 단가 = (기준 기대비용 − 이 안에서 key를 구하는 값을 뺀 기대비용) ÷ key를 새로 구하는 기대 수량."""
    if plan_res.get("error") or ref_res.get("error"):
        return {"v": None, "why": "계산할 수 없는 안입니다"}
    p, r = plan_res["_e"], ref_res["_e"]
    q = p["got"].get(key, 0)
    if q <= EPS:
        return {"v": None, "why": "새로 구하는 수량이 0이라 해당 없음"}
    miss = list(p["miss"]) + list(r["miss"]) + [x for k, v in r["miss_aid"].items() for x in v] + [x for k, v in p["miss_aid"].items() if k != key for x in v]
    if miss:
        return {"v": None, "why": "단가 미입력", "missing": list(dict.fromkeys(miss))}
    ref = r["m_base"] + r["m_loss"] + sum(r["m_acq"].values())
    rest = p["m_base"] + p["m_loss"] + sum(v for k, v in p["m_acq"].items() if k != key)
    return {"v": (ref - rest) / q, "why": None}


def per_try(plan_res, ref_res, key):
    """단가를 몰라도 쓸 수 있는 손익분기: 재료 하나가 줄여 주는 기본 시도 횟수(1회 비용의 몇 배까지 낼 수 있는가). 대체형이면 빠진 재료 몫은 따로 더한다."""
    if plan_res.get("error") or ref_res.get("error"):
        return None
    q = plan_res["aid"].get(key, 0)
    return (ref_res["tries"] - plan_res["tries"]) / q if q > EPS else None


# ---------------------------------------------------------------- 기준·보정폭·표본
def metric(res, crit):
    m = crit["metric"]
    if res.get("error"):
        return None
    if m == "within":
        return within(res, int(crit.get("tries") or 1)) * 100 if "rows" in res else None
    if m == "sure":
        return None if res.get("sure") is None else res["sure"] * 100
    if m in ("p90", "p95"):
        return res[m]
    return res["money"][{"mean_cost": "mean", "p90_cost": "p90", "p95_cost": "p95"}[m]] if res["money"] else None


def meets(res, crit):
    """기획자가 적은 기준을 넘었는가. 기준이 없거나(관찰만) 값을 셀 수 없으면 None."""
    if not crit or crit.get("metric") not in METRICS or not _num(crit.get("value")):
        return None
    v = metric(res, crit)
    if v is None:
        return None
    return v >= crit["value"] - 1e-9 if crit["metric"] in MIN_METRICS else v <= crit["value"] + 1e-9


def sweep(design, to, key):
    """보정폭 비교: 이 단계의 확률 시도마다 key를 넣는다고 하고 보정만 바꾼다. 사용자 입력값도 한 줄로 넣는다."""
    a = design["aids"][key]
    mine = up_of(a, to)
    ref = solve(design, {"use": {}}, [to])
    plan = {"use": {str(to): [{"aid": key, "from": 0}]}}
    out = []
    for up in sorted(set(SWEEP) | {mine}):
        d = dict(design, aids=dict(design["aids"], **{key: dict(a, up=up, ups={})}))
        r = solve(d, plan, [to])
        if r.get("error"):
            return {"error": r["error"]}
        be = breakeven(r, ref, key)
        out.append({"up": up, "mine": up == mine, "sure": r["sure"], "tries": r["tries"], "p90": r["p90"], "p95": r["p95"], "cum": [x["cum"] for x in r["rows"]],
                    "aid": r["aid"].get(key, 0), "per_try": per_try(r, ref, key), "payable": be["v"], "money": {k: v for k, v in r["money"].items() if k != "dist"} if r["money"] else None})
    return {"rows": out}


def _rng(seed):
    """mulberry32: 브라우저와 같은 난수열을 낸다."""
    s = seed & 0xFFFFFFFF

    def imul(a, b):
        return (a * b) & 0xFFFFFFFF

    def nxt():
        nonlocal s
        s = (s + 0x6D2B79F5) & 0xFFFFFFFF
        t = imul(s ^ (s >> 15), 1 | s)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & 0xFFFFFFFF) ^ t
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296
    return nxt


def sample(design, plan, tos, n=1000, seed=1):
    """몬테카를로 표본 n명. 정확한 분포와 나란히 두어 표본이 얼마나 흔들리는지 보인다."""
    for to in tos:
        why = blocked(design, plan, to)
        if why:
            return {"error": why}
    rnd, keys = _rng(seed), list(design["aids"])
    tries, costs, known = [], [], True
    memo = {}
    for _ in range(n):
        used, c, t = dict.fromkeys(keys, 0), 0.0, 0
        for to in tos:
            st = step_of(design, to)
            lm = loss_of(design, st)
            i = 0
            while True:
                mk = (to, min(i, len(st["rates"]) + 50), tuple(used.values()))
                r = memo.get(mk) or memo.setdefault(mk, receipt(design, plan, to, i, used))
                m = r["money"]
                known = known and not (m["miss"] or m["miss_aid"] or lm[2])
                c, t, i = c + m["base"] + m["acq"], t + 1, i + 1
                if r["aid"]:
                    used[r["aid"]] += sum(r["use"].values())
                if rnd() < r["rate"] / 100 or i >= MAX_TRIES:
                    break
                c += lm[1]
        tries.append(t)
        costs.append(_r6(c))
    tries.sort()
    costs.sort()

    def q(v, x):
        return v[max(0, math.ceil(x * n - 1e-9) - 1)]
    out = {"n": n, "seed": seed, "tries": sum(tries) / n, "p90": q(tries, .9), "p95": q(tries, .95), "money": None}
    if known:
        out["money"] = {"mean": sum(costs) / n, "p90": q(costs, .9), "p95": q(costs, .95)}
    return out


def receipts(design, plan, to):
    """이 단계의 시도 1, 2, …차 영수증(보유분은 이 단계 첫 시도부터 쓴다)."""
    used, out = dict.fromkeys(design["aids"], 0), []
    for i in range(len(step_of(design, to)["rates"])):
        r = receipt(design, plan, to, i, used)
        if r["aid"]:
            used[r["aid"]] += sum(r["use"].values())
        out.append(r)
    return out


def afford(design, plan, to, budget):
    """단가 없이 쓰는 예산: 품목별로 가진 양만으로 몇 번까지 시도할 수 있고 그 안에 성공할 확률은 얼마인가. 예산을 적지 않은 품목은 넉넉하다고 보고 이름을 알린다."""
    have = {k: v for k, v in (budget or {}).items() if _num(v)}
    if not have:
        return None
    st, left, n, alive, free = step_of(design, to), dict(have), 0, 1.0, []
    short = None
    used = dict.fromkeys(design["aids"], 0)
    lost, _m, _x = loss_of(design, st)
    while n < MAX_TRIES and alive > EPS:
        r = receipt(design, plan, to, n, used)
        want = add_to(add_to(dict(r["pay"]), r["make"]), lost if n else {})
        for k, a in design["aids"].items():                   # 제작식 중간의 다른 선택 재료는 그 재료의 원료로 이미 셌다
            if a["item"] in want and k != r["aid"]:
                want.pop(a["item"])
        if r["aid"] and design["aids"][r["aid"]].get("get") != "make" and r["got"]:
            want[design["aids"][r["aid"]]["item"]] = r["got"]
        free += [c for c in want if c not in have and c not in free]
        short = [c for c, q in want.items() if c in left and left[c] < q - 1e-9]
        if short:
            break
        for c, q in want.items():
            if c in left:
                left[c] -= q
        if r["aid"]:
            used[r["aid"]] += sum(r["use"].values())
        alive *= 1 - r["rate"] / 100
        n += 1
    return {"tries": n, "p": 1 - alive, "short": short or [], "free": free}


# ---------------------------------------------------------------- 문서 하나 전체
def tos_of(design):
    return list(range(design["from"] + 1, design["to"] + 1))


def _clean(r):
    return {k: v for k, v in r.items() if k != "_e"}


def evaluate(design):
    """화면 한 장에 필요한 결과 전부. 안마다 단계별(독립)·경로 전체, 서로의 손익분기 단가, 기준 판정, 보정폭 비교."""
    check(design)
    tos, plans = tos_of(design), design["plans"]
    one = {p["id"]: {to: solve(design, p, [to]) for to in tos} for p in plans}
    path = {p["id"]: solve(design, p, tos) for p in plans}
    focus = design["focus"]
    crit = design.get("crit")
    out = {"calc": CALC, "plans": {}, "sweep": {}, "unit": {}}
    for k in design["aids"]:
        g = get_one(design, k)
        out["unit"][k] = {"items": g["items"], "missing": g["missing"], "v": None if g["missing"] else g["buy"] + g["eval"], "buy": g["buy"], "eval": g["eval"]}
        out["sweep"][k] = sweep(design, focus, k)
    for p in plans:
        pid = p["id"]
        be = {}
        for r in plans:
            if r["id"] == pid:
                continue
            be[r["id"]] = {k: {"step": breakeven(one[pid][focus], one[r["id"]][focus], k), "path": breakeven(path[pid], path[r["id"]], k),
                               "per_try": per_try(one[pid][focus], one[r["id"]][focus], k)}
                           for k in design["aids"] if not one[pid][focus].get("error") and (one[pid][focus]["aid"].get(k) or not path[pid].get("error") and path[pid]["aid"].get(k))}
        scope = path[pid] if (crit or {}).get("scope") == "path" else one[pid][focus]
        out["plans"][pid] = {"steps": {str(to): _clean(one[pid][to]) for to in tos}, "path": _clean(path[pid]), "be": be, "meets": meets(scope, crit),
                             "metric": metric(scope, crit) if crit and crit.get("metric") in METRICS else None, "key": path_key(design, p)}
        if not one[pid][focus].get("error"):
            out["plans"][pid].update(receipts=receipts(design, p, focus), afford=afford(design, p, focus, design.get("budget")),
                                     mc=sample(design, p, [focus], MC, design.get("seed") or 1))
    v = [out["plans"][p["id"]]["meets"] for p in plans]
    out["none_meets"] = bool(v) and all(x is False for x in v)
    return out


class DesignError(ValueError):
    pass


def check(design):
    """설계 문서의 모양을 확인한다. 화면에서 온 값이든 저장된 파일이든 같은 검사를 거친다."""
    def bad(t):
        raise DesignError(t)
    if not isinstance(design, dict):
        bad("설계 문서가 아닙니다")
    for k, t in (("steps", list), ("aids", dict), ("plans", list), ("gear", dict)):
        if not isinstance(design.get(k), t):
            bad(f"설계 문서에 {k}가 없습니다")
    a, b = design.get("from"), design.get("to")
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (a, b)) or not 0 <= a < b <= 40 or b - a > 12:
        bad("시작·목표 강화는 0~40, 목표는 시작보다 1~12단계 위여야 합니다")
    if len(design["plans"]) > 12 or not design["plans"] or len(design["aids"]) > 4:
        bad("비교안은 1~12개, 선택 재료는 4개까지입니다")
    for s in design["steps"]:
        r = s.get("rates")
        if not isinstance(r, list) or not 1 <= len(r) <= 40 or not all(_num(x) and 0 <= x <= 100 for x in r) or r[-1] <= 0:
            bad(f"+{s.get('to')}: 확률은 0~100 숫자 1~40개이고 마지막은 0보다 커야 합니다")
        for d in (s.get("cost"), (s.get("loss") or {}).get("items") or {}):
            if not isinstance(d, dict) or not all(_num(x) and x >= 0 for x in d.values()):
                bad(f"+{s.get('to')}: 비용은 0 이상의 숫자여야 합니다")
        g = (s.get("loss") or {}).get("gear") or 0
        if not _num(g) or not 0 <= g <= 100:
            bad(f"+{s.get('to')}: 실패 때 잃는 장비 가치는 0~100%여야 합니다")
    if len({s.get("to") for s in design["steps"]}) != len(design["steps"]):
        bad("같은 단계가 두 번 있습니다")
    for k, a in design["aids"].items():
        if not isinstance(a, dict) or not a.get("name") or not a.get("item"):
            bad(f"{k}: 선택 재료의 이름과 품목이 필요합니다")
        if a.get("mode", "add") not in ("add", "swap") or a.get("get", "buy") not in ("buy", "make"):
            bad(f"{a['name']}: 투입 방식·획득 경로가 올바르지 않습니다")
        for f, lo in (("per", 1), ("have", 0)):
            v = a.get(f)
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= 10 ** 6):
                bad(f"{a['name']}: 수량은 {lo} 이상의 정수여야 합니다")
        p = (a.get("price") or {}).get("v")
        if p is not None and (not _num(p) or p < 0):
            bad(f"{a['name']}: 단가는 0 이상의 숫자이거나 비워야 합니다")
        if not all(_num(x) and x > 0 for x in (a.get("make") or {}).values()):
            bad(f"{a['name']}: 제작 재료 수량은 0보다 커야 합니다")
    for it, p in (design.get("prices") or {}).items():
        if (p or {}).get("v") is not None and (not _num(p["v"]) or p["v"] < 0):
            bad(f"{it}: 단가는 0 이상의 숫자이거나 비워야 합니다")
    ids = [p.get("id") for p in design["plans"]]
    if None in ids or len(set(ids)) != len(ids):
        bad("비교안마다 다른 ID가 필요합니다")
    for p in design["plans"]:
        if p.get("short", "base") not in SHORTS:
            bad(f"{p.get('name')}: 부족할 때의 행동이 올바르지 않습니다")
        for rs in (p.get("use") or {}).values():
            if not isinstance(rs, list) or not all(isinstance(r, dict) and isinstance(r.get("from") or 0, int) and (r.get("from") or 0) >= 0 for r in rs):
                bad(f"{p.get('name')}: 사용 규칙이 올바르지 않습니다")
    if design.get("focus") not in tos_of(design):
        bad("고른 단계가 강화 범위 밖입니다")


# ---------------------------------------------------------------- 성장 경로와 맞대는 열쇠
def _norm(v):
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, dict):
        return {str(k): _norm(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    return v


def path_key(design, plan):
    """성장 경로 결과를 바꾸는 설정만 한 줄로 적은 글. 이 글이 같을 때만 미리 돌린 경로 결과를 붙인다(단가·메모·기준은 들어가지 않는다)."""
    use, aids, order = {}, {}, list(design["aids"])

    def put(k, to=None):                 # 제작식에 드는 다른 선택 재료와, 모자랄 때 대신 쓰는 낮은 재료의 규칙도 결과를 바꾼다
        a = design["aids"].get(k) or {}
        x = aids.setdefault(k, {"item": a.get("item"), "ups": {}, "per": a.get("per") or 1, "mode": a.get("mode") or "add", "get": a.get("get") or "buy",
                                "make": a.get("make") if a.get("get") == "make" else None, "have": a.get("have") or 0, "swap": a.get("swap") if a.get("mode") == "swap" else None})
        if to:
            x["ups"][str(to)] = up_of(a, to)
        for it in (a.get("make") or {}) if a.get("get") == "make" else ():
            sub = aid_by_item(design, it)
            if sub and sub not in aids:
                put(sub)
    for to in tos_of(design):
        rs = sorted([[r.get("from") or 0, r["aid"]] for r in (plan.get("use") or {}).get(str(to)) or [] if r.get("aid")])
        if rs:
            use[str(to)] = rs
            for _n, k in rs:
                put(k, to)
                if plan.get("short") == "lower":
                    for low in order[:order.index(k)] if k in order else ():
                        if design["aids"][low].get("make"):
                            put(low, to)
    doc = {"source": (design.get("source") or {}).get("sha"), "gear": design["gear"].get("key"), "steps": {str(t): [step_of(design, t)["rates"], step_of(design, t)["cost"]] for t in tos_of(design) if step_of(design, t)},
           "use": use, "aids": aids, "short": plan.get("short") or "base" if use else "base"}
    return json.dumps(_norm(doc), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
