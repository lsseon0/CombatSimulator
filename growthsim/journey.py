"""51차 「성장 순서표」: 성장 목표를 시간순 한 줄씩 놓고, 표본마다 직전 목표부터 걸린 시간·가장 긴 무투자 구간·막힌 까닭·구간 수지를 잰다.

tempo.sample_eval이 표본 하나를 평가할 때 함께 부르고, 묶음끼리 더해도 한 번에 돌린 것과 같다.
- 직전 단계 이후 시간 = 같은 표본의 (이 목표를 처음 이룬 분 − 바로 앞 줄 목표를 처음 이룬 분). 분위수끼리 빼지 않는다.
  이 목표를 앞 줄보다 먼저 이룬 표본은 「순서 바뀜」으로 따로 센다(음수를 섞지 않는다).
- 무투자 구간 = 비용을 치른 성장 시도(성공·실패 모두)가 하나도 없는 가장 긴 플레이 구간. 직전 목표부터 이 목표(또는 관측 끝)까지에서 찾는다.
- 막힌 까닭 = 그 구간의 한가운데 상태에서 이 목표의 다음 투자·입장 조건을 진단한 결과. 여러 개면 모두 남기고, 합산용 대표는 REASONS 순서에서 먼저 나온 하나다.
- 구간 수지는 품목마다 따로 센다. 단위가 다른 품목을 더하지 않는다.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, OrderedDict, defaultdict

from . import econ as E
from . import tempo as T
from .economy_rules import clock_of

# 대표 원인은 이 순서에서 먼저 나온 것. 앞의 까닭이 풀리지 않으면 뒤의 까닭을 채워도 진행되지 않는다
REASONS = OrderedDict([
    ("nodata", ("자료 미확인", "그 품목을 주는 곳이 원본에 없다")),
    ("entry", ("입장 조건", "레벨·앞 단계·최소 능력치가 모자라 들어가지 못한다")),
    ("bound", ("잘못된 귀속", "두 지갑을 합치면 살 수 있지만 거래소에 쓸 일반 골드가 모자란다")),
    ("cap", ("기간 한도", "그 품목을 주는 열린 길이 모두 이번 하루·주·월 한도를 다 썼거나, 한 번 받는 보상을 이미 받았다")),
    ("luck", ("확률 실패", "이 구간에서 실패로 쓴 양이 지금 모자란 양 이상이다")),
    ("choice", ("선택 투자", "이 목표에 필요 없는 성장에 쓴 양이 모자란 양 이상이거나, 앞 순서 성장의 몫으로 남겨 두었다")),
    ("short", ("잔고 부족", "더 벌 수 있지만 아직 다 모으지 못했다"))])
CODE = {"nodata": "nodata", "gate": "entry", "prereq": "entry", "wallet": "bound", "limit": "cap", "fail": "luck", "compete": "choice",
        "stop": "choice", "supply": "short"}
RULE = "한 표본에 까닭이 여럿이면 모두 원장에 남긴다. 합산용 대표는 " + " → ".join(v[0] for v in REASONS.values()) + " 순서에서 먼저 나온 하나다"

COLS = OrderedDict([
    ("open", "시작 재고"), ("battle", "전투 보상"), ("mission", "미션·달성 보상"), ("shop", "교환·상점"), ("box", "상자 개봉"), ("adjust", "조정 환급"),
    ("enhance", "강화"), ("train", "그 밖의 성장"), ("craft", "제작"), ("paid", "교환·구매 지출"), ("opened", "개봉한 상자"), ("other", "기타 소비"),
    ("expired", "만료·폐기"), ("close", "기말 재고")])
IN = ("battle", "mission", "shop", "box", "adjust")
OUT = ("enhance", "train", "craft", "paid", "opened", "other", "expired")
IDX = {k: i for i, k in enumerate(COLS)}


def order_of(crit):
    """성장 기준 가운데 이 조건에서 재는 것을 시간순(목표 분 → 챕터 → 원본 순서)으로 놓은 번호 목록."""
    return sorted((i for i, c in enumerate(crit) if not c["unset"] and not c["off"]),
                  key=lambda i: (crit[i]["plan"] if crit[i].get("plan") is not None else float("inf"), crit[i]["ch"], crit[i]["order"], i))


def flow_index(pack):
    """거래 출처 → 수지 열. 전투·미션·교환·개봉과 강화·제작을 데이터의 종류로 가른다(이름·키를 보지 않는다)."""
    out = {}
    mission = {k for k, c in pack["contents"].items() if c.get("kind") == "mission"}
    for rid, r in pack["reward_rules"].items():
        out[rid] = ("mission" if r["content"] in mission else "battle", None)
    for cid in pack.get("claims") or {}:
        out[cid] = ("mission", None)
    for k, c in (pack.get("conversions") or {}).items():
        out[k] = ("box", "opened") if c.get("kind") == "open" else ("shop", "paid")
    for iid, d in pack["investments"].items():
        out[iid] = ("battle", "craft" if d.get("makes_gear") else "enhance" if d.get("chance") is not None or d.get("growth_target") and
                    any(x.get("type") == "gear" for x in d.get("requires") or []) else "train")
    return out


def column(pack, fx, k, src):
    if src in fx:
        return fx[src][1 if k else 0] or ("other" if k else "mission")
    kd = E._kind(pack, k, src)
    return {"received": "mission", "refund": "adjust", "ex_in": "shop", "ex_out": "paid", "expired": "expired", "other_out": "other"}.get(kd, "train" if k else "mission")


def index_of(pack):
    """팩마다 한 번 만드는 조회표."""
    weekly = {k for k, c in (pack.get("claims") or {}).items() if c.get("period") == "week"} | \
        {k for k, r in pack["reward_rules"].items() if (r.get("limit") or {}).get("period") == "week"
         and pack["contents"][r["content"]].get("kind") == "mission"}
    shop = {}
    for k, c in (pack.get("conversions") or {}).items():
        if c.get("kind") != "open" and len(c.get("inputs") or {}) == 1 and c.get("trigger") != "off":
            (cur, n), = c["inputs"].items()
            shop.setdefault(cur, []).append((n, k, c.get("valid")))
    return {"flow": flow_index(pack), "weekly": weekly, "shop": shop, "clock": clock_of(pack),
            "paid": {i for i, d in pack["investments"].items() if any((d.get("cost") or {}).values())}}


def snap_at(L, plays, t):
    """누적 플레이 t분까지 끝난 일만 반영한 상태."""
    j = bisect_right(plays, t + T.EPS) - 1
    k = bisect_right(L.a_cum, t + T.EPS)
    clock = L.a_end[k - 1] if k else 0.0
    pos = L.acts[k][4] if k < len(L.acts) else len(L.rec["tx"])
    if j >= 0:
        clock, pos = max(clock, L.ev[j][1]), max(pos, L.ev[j][0])
    return T.Snap(L, clock, j, pos)


def sample(L, spec, firsts, req_t, jend, end_play, jx):
    """표본 하나 → {"st": 줄마다 [직전 이후 분, 순서 바뀜, 최장 무투자 분, 그 시작 분, 그 경과일, 까닭들, 대표 설명], "wk", "aff"} 와 접어 둘 수지."""
    crit, steps = spec["criteria"], spec["steps"]
    plays = [e[2] for e in L.ev[:jend + 1]]
    tries = [(e[2], e[3]) for e in L.ev[:jend + 1] if e[4] in ("ok", "fail") and e[6] in jx["paid"]]
    tp = [x[0] for x in tries]
    end = (end_play, L.ev[jend][3] if jend >= 0 else 1)
    st, snaps, flows = [], {}, {}
    prev = (0.0, 0, 1)                                              # 바로 앞 줄을 이룬 (분, 거래 순번, 일). 못 이뤘으면 None
    last = prev                                                     # 앞 줄들 가운데 가장 늦게 이룬 것(무투자 구간·수지의 시작)
    for i in steps:
        f = firsts[i]
        me = None if f is None else (0.0, 0, 1) if f < 0 else (L.ev[f][2], L.ev[f][0], L.ev[f][3])
        since = rev = None
        if me is not None and prev is not None:
            rev = me[0] < prev[0] - T.EPS
            since = None if rev else round(me[0] - prev[0], 4)
        a, b = last, me if me is not None else (end[0], L.ev[jend][0] if jend >= 0 else 0, end[1])
        row = [since, bool(rev), 0.0, None, 0, [], None]
        if b[0] > a[0] + T.EPS:
            lo, hi = bisect_right(tp, a[0] + T.EPS), bisect_right(tp, b[0] - T.EPS)
            pts = [(a[0], a[2])] + tries[lo:hi] + [(b[0], b[2])]
            g = max(((y[0] - x[0], x[0], y[1] - x[1]) for x, y in zip(pts, pts[1:])), key=lambda x: (x[0], -x[1]))
            row[2:5] = [round(g[0], 4), round(g[1], 4), g[2]]
            mid = round(g[1] + g[0] / 2, 3)
            if mid not in snaps:
                snaps[mid] = snap_at(L, plays, mid)
            sn = snaps[mid]
            w = T.diagnose(sn, (a[1], 0.0), req_t[crit[i]["ch"]], crit[i])
            codes = {CODE[x[0]] for x in w if x[0] in CODE}
            row[5] = [k for k in REASONS if k in codes]
            if row[5]:
                x = next(x for x in w if CODE.get(x[0]) == row[5][0])
                row[6] = [x[1], x[2]]
            flows[str(len(st))] = _flows(L, jx, a[1], b[1])
        st.append(row)
        prev = me
        if me is not None and me[0] > last[0]:
            last = me
    wk, aff = _weekly(L, jx), _afford(L, jx)
    return {"st": st, "wk": wk, "aff": aff}, {"st": flows, "fires": _fires(L)}


def _flows(L, jx, p0, p1):
    """거래 순번 p0 뒤부터 p1까지의 품목별 수지 14칸과 교환의 양쪽 거래."""
    pack, bal = L.pack, Counter(L.rec.get("open") or {})
    tx = L.rec["tx"]
    for (_t, k, _s, cur, q, _a, _cy) in tx[:p0]:
        bal[cur] += -q if k else q
    rows, conv = {}, {}
    for cur, v in bal.items():
        if v:
            rows[cur] = [0] * len(COLS)
            rows[cur][0] = v
    for (_t, k, src, cur, q, _a, _cy) in tx[p0:p1]:
        r = rows.setdefault(cur, [0] * len(COLS))
        r[IDX[column(pack, jx["flow"], k, src)]] += q
        bal[cur] += -q if k else q
        if E.is_conv(pack, src):
            c = conv.setdefault(src, [{}, {}])[1 - k]
            c[cur] = c.get(cur, 0) + q
    for cur, r in rows.items():
        r[-1] = bal[cur]
    return {"rows": rows, "conv": conv}


def _fires(L):
    """규칙이 실제로 일어난 기록 줄 수: 거래 출처마다 거래 줄 수, 상태 전이(막힘·입장·대체 지급)마다 횟수."""
    c = Counter(x[2] for x in L.rec["tx"])
    for e in L.ev:
        if e[4] in ("gate", "enter", "claim"):
            c[f"{e[4]}:{e[6]}"] += 1
        elif e[4] == "alt":
            c[f"alt:{e[7]}"] += 1
    for b in L.ix["alias"]:
        c["wallet:in"] = sum(1 for x in L.rec["tx"] if x[3] == b and x[1] == 0)
        c["wallet:out"] = sum(1 for x in L.rec["tx"] if x[3] == b and x[1] == 1)
    for k, n in ((L.rec.get("rules") or {}).get("seal_capped") or {}).items():
        c[f"cap:{k}"] += n
    return c


def _weekly(L, jx):
    """주간 보상을 받은 때 [[플레이, 접속, 일]…]: 같은 주에 여러 개 받았으면 처음 것 하나."""
    out, seen = [], set()
    ck = jx["clock"]
    for n, (t, k, src, *_x) in enumerate(L.rec["tx"]):
        if k or src not in jx["weekly"]:
            continue
        w = ck.number("week", L.wall(t, L.ses_tx(n))) if ck and L.tx_pos else (L.day(t) - 1) // L.ix["days_per_week"]
        if w not in seen:
            seen.add(w)
            out.append([round(L.play(t), 2), round(float(t), 2), L.day_tx(n, t)])
    return out


def _afford(L, jx):
    """교환 한 번을 처음 살 수 있게 된 때 {교환: [플레이, 일, 그때 잔고]}. 파는 기간이 정해진 교환은 그 기간 안에서만 센다."""
    out, bal, ck = {}, Counter(L.rec.get("open") or {}), jx["clock"]
    al = L.ix["alias"]
    for i, (t, k, _s, cur, q, _a, _cy) in enumerate(L.rec["tx"]):
        cur = al.get(cur, cur)
        bal[cur] += -q if k else q
        if k:
            continue
        for n, key, valid in jx["shop"].get(cur, ()):
            if key in out or bal[cur] < n:
                continue
            if valid and ck and L.tx_pos:
                d = ck.date(L.wall(t, L.ses_tx(i))).isoformat()
                if valid[0] and d < valid[0] or valid[1] and d >= valid[1]:
                    continue
            out[key] = [round(L.play(t), 2), L.day_tx(i, t), bal[cur]]
    return out


# ---------------------------------------------------------------- 접기·합치기
def new_acc():
    return {"st": {}, "fires": {}}


def fold(acc, x):
    for k, d in x["st"].items():
        a = acc["st"].setdefault(k, {"n": 0, "rows": {}, "conv": {}, "bad": 0})
        a["n"] += 1
        for cur, r in d["rows"].items():
            if r[0] + sum(r[IDX[c]] for c in IN) - sum(r[IDX[c]] for c in OUT) != r[-1]:
                a["bad"] += 1
            s = a["rows"].setdefault(cur, [0] * len(COLS))
            for i, v in enumerate(r):
                s[i] += v
        for ck, two in d["conv"].items():
            s = a["conv"].setdefault(ck, [0, Counter(), Counter()])
            s[0] += 1
            s[1].update(two[0])
            s[2].update(two[1])
    for src, n in x["fires"].items():
        s = acc["fires"].setdefault(src, [0, 0])
        s[0] += 1
        s[1] += n


def merge(a, b):
    for k, d in b["st"].items():
        t = a["st"].get(k)
        if t is None:
            a["st"][k] = d
            continue
        t["n"] += d["n"]
        t["bad"] += d["bad"]
        for cur, r in d["rows"].items():
            s = t["rows"].setdefault(cur, [0] * len(COLS))
            for i, v in enumerate(r):
                s[i] += v
        for ck, (n, x, y) in d["conv"].items():
            s = t["conv"].setdefault(ck, [0, Counter(), Counter()])
            s[0] += n
            s[1].update(x)
            s[2].update(y)
    for src, (n, q) in b["fires"].items():
        s = a["fires"].setdefault(src, [0, 0])
        s[0] += n
        s[1] += q


# ---------------------------------------------------------------- 결과 문서
def cond_text(c):
    """성장 조건 한 줄: 무엇이 얼마 이상(이하)이면 이 목표를 이룬 것인가."""
    v = c.get("value")
    if c["kind"] == "event":
        return c.get("target_name") or c["name"]
    if c["kind"] == "level":
        return f"레벨 {v:g} 이상"
    if c["kind"] == "once":
        return f"{c.get('target_name') or c['name']} 1회"
    op = {"le": "이하", "eq": "정확히"}.get(c["op"], "이상")
    unit = c.get("unit") or ""
    return f"{c.get('target_name') or c['name']} " + (f"+{v:g}" if unit == "단계" else f"{v:g}{unit}") + f" {op}"


def summarize(rows, spec, pack, criteria):
    """줄마다: 조건·목표 분·N·기한 내 달성률·달성자 평균·분위·미달·직전 이후 시간·최장 무투자 구간·막힌 까닭."""
    ok = [r for r in rows if not r.get("tech")]
    names = {k: v["name"] for k, v in pack["currencies"].items()}
    out = []
    for n, i in enumerate(spec["steps"]):
        c = criteria[i]
        xs = [r["st"][n] for r in ok]
        since = [x[0] for x in xs if x[0] is not None]
        gaps = [(x[2], x[3], x[4]) for x in xs]
        rep, multi, texts = Counter(), Counter(), Counter()
        for x in xs:
            if x[2] > 0:
                rep[x[5][0] if x[5] else "none"] += 1
                multi.update(x[5])
                if x[5]:
                    texts[(x[5][0], x[6][0], x[6][1])] += 1
        t = c["time"]["play"]
        worst = max(gaps, key=lambda g: g[0], default=None)
        out.append({
            "key": c["key"], "i": i, "no": n + 1, "name": c["name"], "cond": cond_text(spec["criteria"][i]), "ch": c["ch"], "cell": c["cell"], "need": c["need"],
            "plan": c["plan"], "rate": c["rate"], "n": c["n"], "by_plan": c["by_plan"], "by_plan_unobs": c["by_plan_unobs"], "time": c["time"],
            "miss": c["n"] - t["achieved"], "state": c["state"],
            "since": dict(T._dist(since), rev=sum(1 for x in xs if x[1]), from_=None if n == 0 else criteria[spec["steps"][n - 1]]["name"]),
            "gap": dict(T._dist([g[0] for g in gaps]), max=worst[0] if worst else None, at=T._dist([g[1] for g in gaps if g[1] is not None])["p50"],
                        days=T._dist([g[2] for g in gaps])["p90"]),
            "stalled": sum(rep.values()), "rep": [[k, rep[k]] for k in list(REASONS) + ["none"] if rep[k]],
            "multi": [[k, multi[k]] for k in REASONS if multi[k]],
            "texts": [{"code": k, "text": tx, "item": it, "n": v} for (k, tx, it), v in
                      sorted(texts.items(), key=lambda kv: (-kv[1], list(REASONS).index(kv[0][0]), str(kv[0][1])))[:6]]})
    return {"rows": out, "reasons": {k: {"name": v[0], "desc": v[1]} for k, v in REASONS.items()}, "rule": RULE,
            "weekly": _weekly_doc(ok), "shop": _afford_doc(ok, pack, names), "gates": _gate_doc(ok, pack)}


def _weekly_doc(ok):
    """k번째 주간 보상을 받은 때의 중앙값(받은 표본만, 받은 표본 수와 함께). 달성률 곡선에 겹치는 세로선."""
    out, k = [], 0
    while True:
        xs = [r["wk"][k] for r in ok if len(r["wk"]) > k]
        if not xs or len(xs) * 2 < len(ok):
            return out
        out.append({"k": k + 1, "n": len(xs), **{b: T._dist([x[i] for x in xs])["p50"] for i, b in enumerate(T.BASES)}})
        k += 1


def _afford_doc(ok, pack, names):
    """교환 상점 품목마다 처음 살 수 있게 된 때와 인원. 실제로 산 횟수는 규칙 발동 표에 있다."""
    out = []
    for k, c in (pack.get("conversions") or {}).items():
        xs = [r["aff"][k] for r in ok if k in r["aff"]]
        if not xs:
            continue
        (cur, n), = c["inputs"].items()
        out.append({"key": k, "name": c["name"], "price": n, "cur": cur, "cur_name": names[cur], "n": len(xs), "of": len(ok), "limit": c.get("limit"),
                    "valid": c.get("valid"), "play": T._dist([x[0] for x in xs]), "day": T._dist([x[1] for x in xs])})
    return out


def _gate_doc(ok, pack):
    """입장 능력치: 막힌 표본, 처음 막힌 때, 처음 열린 때, 그 사이 분."""
    out = []
    for cid, c in pack["contents"].items():
        xs = [r["gt"][cid] for r in ok if cid in (r.get("gt") or {})]
        if not xs:
            continue
        opened = [x[1] for x in xs if x[1] is not None]
        out.append({"key": cid, "name": c["name"], "need": [{"stat": pack["stats"][e["stat"]].get("name") or e["stat"], "min": e["min"]} for e in c.get("entry") or [] if e.get("use", True)],
                    "n": len(xs), "blocked": sum(1 for x in xs if x[0] is not None), "short": T._dist([x[2] for x in xs if x[2] is not None])["p50"],
                    "opened": len(opened), "open": T._dist(opened), "wait": T._dist([x[1] - x[0] for x in xs if x[0] is not None and x[1] is not None])})
    return out


def gate_rows(L):
    """기록의 입장 상태 → {콘텐츠: [처음 막힌 플레이 분, 처음 열린 플레이 분, 막혔을 때 가장 큰 부족]}"""
    out = {}
    for cid, g in ((L.rec.get("rules") or {}).get("gates") or {}).items():
        out[cid] = [None if g["blocked"] is None else round(L.play(g["blocked"]), 2), None if g["open"] is None else round(L.play(g["open"]), 2),
                    max(g["short"].values()) if g.get("short") else None]
    return out


def flow_doc(acc, spec, pack):
    """줄마다 품목별 수지(그 구간이 있던 표본의 평균)와 교환의 양쪽 거래. 품목 순서는 원본 표 순서."""
    names = {k: v["name"] for k, v in pack["currencies"].items()}
    prog = {k for k, v in pack["currencies"].items() if v.get("kind") == "progress"} | {(pack.get("levels") or {}).get("currency")}
    conv, out = pack.get("conversions") or {}, []
    for n, _i in enumerate(spec["steps"]):
        a = acc["st"].get(str(n))
        if not a:
            out.append(None)
            continue
        m = a["n"]
        out.append({"n": m, "bad": a["bad"],
                    "rows": [{"item": c, "name": names[c], "v": [round(v / m, 4) for v in a["rows"][c]]} for c in pack["currencies"] if c in a["rows"] and c not in prog],
                    "conv": [{"key": k, "name": conv[k]["name"], "n": x[0], "pay": [{"item": c, "name": names[c], "mean": round(q / m, 4)} for c, q in x[1].items()],
                              "get": [{"item": c, "name": names[c], "mean": round(q / m, 4)} for c, q in x[2].items()]}
                             for k, x in sorted(a["conv"].items(), key=lambda kv: (-kv[1][0], kv[0])) if k in conv]})
    return out


# ---------------------------------------------------------------- 실제 플레이 테스트 후보
def candidates(steps, top=5):
    """수치로 오래 멈추거나 보류하는 구간. 재미를 판정하지 않는다: 직접 해 보고 확인할 자리만 고른다."""
    out = []
    rows = [r for r in steps["rows"] if r["gap"]["p90"]]
    for r in sorted(rows, key=lambda r: (-r["gap"]["p90"], r["no"]))[:top]:
        out.append({"kind": "gap", "kind_name": "긴 무투자 구간", "key": r["key"], "name": r["name"], "p50": r["gap"]["p50"], "p90": r["gap"]["p90"], "at": r["gap"]["at"],
                    "why": r["rep"], "ask": "이 구간에서 플레이어가 지금 모으는 것과 다음에 할 일을 말할 수 있는가? 몇 분째에 그만두는가?"})
    for r in sorted(steps["rows"], key=lambda r: (-dict(map(tuple, r["multi"])).get("choice", 0), r["no"]))[:top]:
        k = dict(map(tuple, r["multi"])).get("choice", 0)
        if k:
            out.append({"kind": "hold", "kind_name": "선택 보류", "key": r["key"], "name": r["name"], "p50": r["gap"]["p50"], "p90": r["gap"]["p90"], "at": r["gap"]["at"], "n": k,
                        "why": r["rep"], "ask": "재료가 있는데 쓰지 않고 남기는 이유를 화면에서 알 수 있는가? 먼저 쓰고 싶은 곳은 어디였는가?"})
    return out


def evidence_doc(rows, fires, n):
    """근거표 한 줄마다 이 실행에서의 실제 발동(가장 많은 키의 표본 수 · 모든 키의 기록 줄 수). 발동 집계 키가 없는 규칙은 0이 아니라 「세지 않음」이다."""
    out = []
    for e in rows or []:
        keys = e.get("fires") or []
        hit = [v for k, v in fires.items() if any(k == x or x.endswith("*") and k.startswith(x[:-1]) for x in keys)]
        out.append(dict(e, fired=sum(v[1] for v in hit) if keys else None, who=max((v[0] for v in hit), default=0) if keys else None, of=n,
                        stage="발동 확인" if hit else "이 실행에서는 발동 없음" if keys else "시험으로 확인" if e.get("test") else "실행에 쓰지 않음"))
    return out
