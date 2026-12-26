"""52차 재화 흐름과 콘텐츠별 재화 정책.

컴파일된 원본(팩)만 읽어 재화마다 「어디서 하루에 얼마까지 나오고, 어디에 얼마가 드는가」를 세고, 원본 「재화정책」 표의 문장을 그 값으로 판정한다.
- 여기서 내는 공급은 표로 계산한 최대치다. 「한도」는 횟수를 다 채울 때, 「접속 시간 안」은 그 재화만 보고 하루 N분을 쓸 때의 기대 수량이다.
  플레이어가 실제로 번 양은 시뮬레이션 결과(원장)에만 있고 이 파일은 그것을 섞지 않는다.
- 단위가 다른 재화는 더하지 않는다. 비중은 같은 재화 안에서만 낸다.
- 화면(원본 > 재화 흐름)·결과 엑셀·문서가 모두 view() 하나를 쓴다."""
from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict

from .economy_rules import expected_attempts, in_term, in_tries

ROLES = OrderedDict([("core", "핵심"), ("support", "보조"), ("extra", "부산물"), ("pace", "속도 조절")])
CHECKS = OrderedDict([
    ("runs_day", "하루 성공 횟수"), ("runs_week", "주 성공 횟수"), ("once_match", "한 번만 주는 양 ÷ 필요한 양"), ("share", "반복 공급에서 맡는 비중(%)"),
    ("bound", "귀속 비율(%)"), ("days", "필요한 양을 채우는 날 수"), ("sinks", "쓰는 성장 수"), ("per_win", "한 번 이길 때 기대 수량"), ("none", "문장만(판정 없음)")])
NEED_ITEM = ("once_match", "share", "bound", "days", "sinks", "per_win")
WEEK = 7
VERDICT = OrderedDict([("ok", "지킴"), ("off", "어긋남"), ("na", "값 부족"), ("text", "판정 없음")])


def expected(rule):
    """지급 규칙 한 번의 기대 수량 {품목: 수량}."""
    out = Counter()
    p = float(rule.get("chance", 1))
    for c, n in (rule.get("grant") or {}).items():
        out[c] += n * p
    for d in rule.get("draws") or []:
        for c, n in d["grant"].items():
            out[c] += n * d["p"] * int(rule.get("rolls", 1)) * p
    return Counter({c: n for c, n in out.items() if n})


def closed(content):
    """꺼 둔 콘텐츠(입장 조건이 이번 실행에서 열리지 않는 회차)."""
    return any(c.get("type") == "cycle" and c.get("min", 0) >= 999 for c in content.get("unlock") or [])


def _runs(content, minutes):
    """(하루 성공, 주 성공, 제한이 있는가). 제한이 없으면 하루 접속 시간을 이 콘텐츠에만 썼을 때의 횟수."""
    r = content.get("runs")
    if r:
        return (r["count"], r["count"] * WEEK, True) if r["period"] == "day" else (min(r["count"], 1), r["count"], True)
    m = content["minutes"]
    m = m["success"] if isinstance(m, dict) else m
    n = int(minutes // m) if m else 0
    return n, n * WEEK, False


def _limited(limit, day, week):
    """지급 한도를 횟수에 겹친다."""
    if not limit:
        return day, week, False
    n = limit["count"]
    return (min(day, n), min(week, n * WEEK), True) if limit.get("period") == "day" else (min(day, n), min(week, n), True) if limit.get("period") == "week" else (0, 0, True)


def supply(pack, minutes=120, on=None):
    """생산 줄: 콘텐츠·미션·한 번 지급·변환. day/week = 기대 수량의 최대치, once = 한 번만 주는 합계."""
    rows, shut = [], {k for k, c in pack["contents"].items() if closed(c)}
    by = defaultdict(lambda: {"once": 0.0, "day": 0.0, "week": 0.0, "win": 0.0, "limited": True, "bound": None, "chance": False, "caps": set(), "lims": set()})
    for rid, r in pack["reward_rules"].items():
        c = r["content"]
        if c in shut:
            continue
        day, week, lim = _runs(pack["contents"][c], minutes)
        for cur, q in expected(r).items():
            x = by[(c, cur)]
            if r.get("bound") is not None:
                x["bound"] = r["bound"]
            if r["when"] != "success":
                x["once"] += q
                continue
            cap = (r.get("limit") or {}).get("cap")
            # 여러 전투가 나눠 쓰는 상한(여정의 인장 하루 15개 등)은 전투별 한도가 아니라 재화 전체의 상한으로 적는다
            d, w, l2 = (day, week, True) if cap else _limited(r.get("limit"), day, week)
            if cap:
                x["caps"].add((cap["group"], cap["count"], cap["period"], cap.get("unit") or "grant"))
            elif r.get("limit"):
                x["lims"].add((r["limit"]["count"], r["limit"]["period"]))
            x["win"] += q
            x["day"] += q * d
            x["week"] += q * w
            x["limited"] = x["limited"] and (lim or l2)
            x["chance"] = x["chance"] or "chance" in r or bool(r.get("draws"))
    for (c, cur), x in by.items():
        rows.append({"type": "content", "key": c, "name": pack["contents"][c]["name"], "item": cur, **{k: x[k] for k in ("once", "day", "week", "win", "limited", "bound", "chance")},
                     "caps": sorted(x["caps"]), "lims": sorted(x["lims"])})
    on = on or start_day(pack)
    for cid, c in (pack.get("claims") or {}).items():
        m = c.get("mission") or {}
        if on and not in_term(c.get("valid"), on):
            continue
        for cur, q in (c.get("grant") or {}).items():
            if not q:
                continue
            per = c.get("period") if c.get("limit") == "period" else None
            rows.append({"type": "mission" if m else "claim", "key": cid, "name": c["name"], "item": cur, "once": 0 if per else q, "day": q if per == "day" else 0,
                         "week": q * WEEK if per == "day" else q if per == "week" else 0, "win": 0, "limited": True, "bound": c.get("bound"), "chance": False, "caps": [], "pick": c.get("pick"),
                         "from": list(m.get("contents") or [])})
    for cur, q in (pack.get("start_stock") or {}).items():
        if q:
            rows.append({"type": "start", "key": "start", "name": "시작할 때 가진 것", "item": cur, "once": q, "day": 0, "week": 0, "win": 0, "limited": True, "bound": None, "chance": False, "caps": []})
    return rows


def aimed(pack):
    """관측 목표가 곧바로 요구하는 성장: 목표의 성장, 같은 대상의 앞 단계, 선행으로 적힌 성장.
    전투 완수·레벨처럼 어떤 성장으로 이룰지 정해지지 않은 목표는 세지 않는다."""
    inv, miles, got, seen = pack["investments"], {m["id"]: m.get("when") or [] for m in pack.get("milestones") or []}, set(), set()
    todo = [c for g in (pack.get("goals") or {}).values() for c in (g.get("target") or {}).get("all") or []]
    while todo:
        c = todo.pop()
        if c.get("type") == "milestone" and c["milestone"] not in seen:
            seen.add(c["milestone"])
            todo += miles.get(c["milestone"], [])
        if c.get("type") != "invested" or c["investment"] in got or c["investment"] not in inv:
            continue
        d = inv[c["investment"]]
        got.add(c["investment"])
        todo += d.get("requires") or []
        if d.get("growth_target"):
            todo += [{"type": "invested", "investment": k} for k, x in inv.items() if x.get("growth_target") == d["growth_target"] and x.get("growth_stage", 0) < d.get("growth_stage", 0)]
    return got


def demand(pack):
    """소비 줄: 성장(기대 시도 횟수를 곱한 비용). aim = 그중 관측 목표까지 드는 양."""
    by, aim, near, use = defaultdict(float), defaultdict(float), aimed(pack), next(iter(pack["policies"].get("investment_priority", {}).values()), list(pack["investments"]))
    lab = {}
    for iid in use:
        d = pack["investments"].get(iid)
        if d is None:
            continue
        s = d.get("growth_system") or iid
        lab[s] = d.get("category") or d["name"]
        n = expected_attempts(d.get("chance"))
        for cur, q in (d.get("cost") or {}).items():
            by[(s, cur)] += q * n
            aim[(s, cur)] += q * n * (iid in near)
    return [{"type": "growth", "key": s, "name": lab[s], "item": cur, "qty": q, "aim": aim[(s, cur)]} for (s, cur), q in by.items() if q]


def start_day(pack):
    """시작 날짜(실제 시각 달력을 켠 원본에만 있다)."""
    clock = (pack.get("calendar") or {}).get("clock") or {}
    return clock.get("start_date") if clock.get("on", True) is not False else None


def turns(pack):
    """시작한 뒤에 규칙이 바뀌는 날: [{day, ends, starts}]. 날짜가 정해진 지급·교환이 끝나거나 새로 생기는 날이다."""
    day, by = start_day(pack), defaultdict(lambda: {"ends": [], "starts": []})
    for part in ("claims", "conversions"):
        for c in (pack.get(part) or {}).values() if day else ():
            if (c.get("trigger") or "need") == "off":
                continue
            for d, k in zip(c.get("valid") or (None, None), ("starts", "ends")):
                if d and d > day:
                    by[d][k].append(c["name"])
    return [{"day": d, **by[d]} for d in sorted(by)]


def exchanges(pack, day=None):
    """켜져 있고 그날(비우면 시작하는 날) 파는 기간 안인 교환·상자·분해."""
    day = day or start_day(pack)
    out = []
    for k, c in (pack.get("conversions") or {}).items():
        if (c.get("trigger") or "need") == "off" or (day and not in_term(c.get("valid"), day)):
            continue
        ins, outs = dict(c["inputs"]), Counter(c.get("outputs") or {})
        for o in c.get("draws") or []:
            for cur, n in o["grant"].items():
                outs[cur] += n * o["p"] * int(c.get("rolls", 1))
        out.append({"key": k, "name": c["name"], "inputs": ins, "outputs": dict(outs), "limit": c.get("limit"), "valid": c.get("valid")})
    return out


def _reach(rows, contents, minutes):
    """하루 minutes분을 이 재화에만 쓸 때 한 주에 얻는 기대 수량. 1분에 많이 주는 콘텐츠부터 횟수 한도까지 채운다."""
    left, out = minutes * WEEK, 0.0
    fights = []
    for r in rows:
        if r["type"] == "content" and r["win"] and r["week"]:
            m = contents[r["key"]]["minutes"]
            fights.append((r["win"], r["week"] / r["win"], m["success"] if isinstance(m, dict) else m))
        elif r["type"] != "content":
            out += r["week"]
    for win, n, m in sorted(fights, key=lambda x: (-x[0] / max(x[2], 1e-9), x[2])):
        n = min(n, left / m) if m else n
        left -= n * m
        out += n * win
        if left <= 1e-9:
            break
    return out


def _chain(pack, sup, conv, minutes):
    """재화마다 {once, week, reach}: 직접 받는 양에 상자·상점·분해로 바꿔 얻을 수 있는 양을 더한다(들어가는 재화를 모두 이쪽에 썼을 때). by = 교환마다의 몫."""
    by, made, memo = defaultdict(list), defaultdict(list), {}
    for r in sup:
        by[r["item"]].append(r)
    for c in conv:
        for k, n in c["outputs"].items():
            made[k].append((c, n))

    def of(k, seen):
        if k in memo:
            return memo[k]
        rows = by.get(k, [])
        base = {"once": sum(r["once"] for r in rows), "week": sum(r["week"] for r in rows), "reach": _reach(rows, pack["contents"], minutes)}
        cut = None
        for g, n, per, unit in sorted({c for r in rows for c in r["caps"]}):
            if unit != "grant":
                continue
            mine, top = [r for r in rows if (g, n, per, unit) in r["caps"]], n * (WEEK if per == "day" else 1)
            over = sum(r["week"] for r in mine) - top
            if over > 0:
                base["week"] -= over
                base["reach"] = min(base["reach"], base["week"])
                cut = f"여러 전투를 합쳐 {'하루' if per == 'day' else '주'} {n:,}개까지"
        via, each = {"once": 0.0, "week": 0.0, "reach": 0.0}, {}
        for c, n in made.get(k, []):
            if c["key"] in seen or not c["inputs"]:
                continue
            src = [(of(i, seen | {c["key"]}), q) for i, q in c["inputs"].items()]
            lim, part = c["limit"] or {}, each.setdefault(c["key"], {})
            for f in ("once", "week", "reach"):
                t = min((x[f] + x["via"][f]) / q for x, q in src)
                if lim and f != "once":
                    t = min(t, lim["count"] * {"day": WEEK, "week": 1}.get(lim.get("period"), 0))
                elif lim.get("period") == "none":
                    t = min(t, lim["count"])
                part[f] = t * n
                via[f] += t * n
        out = dict(base, via=via, by=each, cut=cut)
        if not seen:
            memo[k] = out
        return out
    return of


def _pay(rows):
    """이겨서 받는 재화가 모두 같은 횟수까지만 나오면 그 한도(입장은 더 할 수 있지만 보상은 여기까지)."""
    lims = {tuple(r["lims"]) for r in rows if r["win"]}
    one = next(iter(lims)) if len(lims) == 1 else ()
    return {"count": one[0][0], "period": one[0][1]} if len(one) == 1 and one[0][1] in ("day", "week") else None


def _band(v, lo, hi):
    return (lo is None or v >= lo - 1e-9) and (hi is None or v <= hi + 1e-9)


def _group_of(policies):
    g = OrderedDict()
    for p in policies:
        for c in p["contents"]:
            g.setdefault(c, p["group"])
    return g


def _runs_of(p, pack):
    per = "day" if p["check"] == "runs_day" else "week"
    got = [(pack["contents"][c]["name"], pack["contents"][c].get("runs") or {}) for c in p["contents"] if c in pack["contents"] and not closed(pack["contents"][c])]
    other = [n for n, r in got if r.get("period") != per]
    if not got:
        return None, "이 조건에서 열리는 전투가 없음"
    if other:
        return None, "이 기간의 횟수 제한이 없는 전투: " + ", ".join(sorted(other)[:3])
    n = {r["count"] for _n, r in got}
    return (n.pop(), None) if len(n) == 1 else (None, "전투마다 횟수가 다름")


def _judge(ck, item, cs, sup, x):
    """재화 하나의 (실제 값, 판정 못 한 까닭). x = view()의 재화 줄."""
    if x is None:
        return None, "이 원본에서 나오지도 쓰지도 않는 재화"
    if ck in ("once_match", "days") and not x["need"]:
        return None, "이 재화를 쓰는 성장이 없음"
    if ck == "once_match":
        return x["once"] / x["need"], None
    if ck == "days":
        return (x["days"], None) if x["days"] is not None else (None, "반복해서 주는 곳이 없음")
    if ck == "sinks":
        return len(x["sinks"]) + len(x["to"]), None
    mine = [r for r in sup if r["item"] == item and (not cs or r["key"] in cs or (r.get("from") and set(r["from"]) <= cs))]
    if ck == "share":
        tot = sum(r["week"] for r in sup if r["item"] == item)
        return (100 * sum(r["week"] for r in mine) / tot, None) if tot else (None, "반복해서 주는 곳이 없음")
    fights = [r for r in mine if r["type"] == "content" and r["week"]]
    if not fights:
        return None, "이 콘텐츠가 반복해서 주지 않음"
    v = {None if (g := r["bound"] if ck == "bound" else r["win"]) is None else round(g, 6) for r in fights}
    if None in v:
        return None, "귀속 비율이 적히지 않은 지급이 있음"
    return (v.pop(), None) if len(v) == 1 else (None, "전투마다 값이 다름")


def view(pack, policies=None, minutes=120, day=None):
    """화면·엑셀·문서가 함께 쓰는 결과. minutes = 횟수 제한이 없는 콘텐츠를 셀 때의 하루 접속 분. day = 어느 날의 규칙으로 셀 것인가(비우면 시작하는 날)."""
    day = day or start_day(pack)
    policies = policies or []
    cur, sup, dem, conv = pack["currencies"], supply(pack, minutes, day), demand(pack), exchanges(pack, day)
    group = _group_of(policies)
    need = Counter()
    for r in dem:
        need[r["item"]] += r["qty"]
    items = []
    fed, used = defaultdict(list), defaultdict(list)
    for c in conv:
        for k, n in c["outputs"].items():
            fed[k].append({"key": c["key"], "name": c["name"], "qty": n, "limit": c["limit"]})
        for k, n in c["inputs"].items():
            used[k].append({"key": c["key"], "name": c["name"], "qty": n, "limit": c["limit"]})
    for k in {c["runs"]["permit"] for c in pack["contents"].values() if (c.get("runs") or {}).get("permit")} & ({r["item"] for r in sup} | set(fed)):
        used[k].append({"key": "permit", "name": "횟수를 다 쓴 전투에 한 번 더 입장", "qty": 1, "limit": None})          # 허가증: 받는 곳이 있을 때만 줄을 만든다
    for k, by in in_tries(pack).items():                                              # 켠 강화 방식(룬·쿠폰·보조재)이 시도마다 넣는 것
        used[k].append({"key": "tries", "name": f"강화를 시도할 때 넣음({len(by)}개 단계)", "qty": max(by.values()), "stages": len(by), "limit": None})
    keys = {r["item"] for r in sup} | set(need) | set(fed) | set(used)
    order = {k: i for i, k in enumerate(cur)}
    of = _chain(pack, sup, conv, minutes)
    for k in sorted(keys, key=lambda x: (not need[x], order.get(x, 1e9))):
        rows, f, n = [r for r in sup if r["item"] == k], of(k, frozenset()), need[k]
        wk = f["reach"] + f["via"]["reach"]
        sinks = [{"key": r["key"], "name": r["name"], "qty": r["qty"], "aim": r["aim"]} for r in dem if r["item"] == k]
        aim = sum(r["aim"] for r in sinks)
        left, near = (max(0.0, q - f["once"] - f["via"]["once"]) for q in (n, aim))
        srcs = defaultdict(lambda: {"once": 0.0, "week": 0.0, "names": []})
        for r in rows:
            s = srcs[group.get(r["key"]) or {"content": "그 밖의 전투", "mission": "미션", "claim": "한 번 받는 보상", "start": "시작할 때 가진 것"}[r["type"]]]
            for t in ("once", "week"):
                s[t] += r[t]
            if r["name"] not in s["names"]:
                s["names"].append(r["name"])
        items.append({"item": k, "name": cur[k]["name"], "need": n, "once": f["once"], "week": f["week"], "reach": f["reach"], "via": f["via"], "note": f["cut"],
                      "left": left, "days": (left / (wk / WEEK) if wk else None) if left else 0.0,
                      "aim": aim, "aim_days": None if not aim else (near / (wk / WEEK) if wk else None) if near else 0.0,
                      "sources": [{"group": g, **s} for g, s in sorted(srcs.items(), key=lambda x: (-x[1]["week"], -x[1]["once"]))],
                      "sinks": sinks, "from": [{**c, **{t: f["by"].get(c["key"], {}).get(t, 0.0) for t in ("once", "week")}} for c in fed[k]], "to": used[k],
                      "use": "none" if not sinks and not used[k] else "alone" if len(sinks) == 1 and not used[k] else "shared",
                      "dead": bool(n) and not rows and not fed[k]})
    pol, by_item = [], {x["item"]: x for x in items}
    for p in policies:
        cs, got = set(p["contents"]), []
        if p["check"] in ("runs_day", "runs_week"):
            got = [(None, *_runs_of(p, pack))]
        elif p["check"] != "none":
            got = [(cur[i]["name"], *_judge(p["check"], i, cs, sup, by_item.get(i))) for i in p["items"]]
        res = [{"name": n, "got": g, "why": w, "ok": None if g is None else _band(g, p.get("lo"), p.get("hi"))} for n, g, w in got]
        st = "text" if p["check"] == "none" else "off" if any(r["ok"] is False for r in res) else "na" if not res or all(r["ok"] is None for r in res) else "ok"
        pol.append({**p, "role_name": ROLES.get(p.get("role"), "-"), "check_name": CHECKS[p["check"]], "item_names": [cur[i]["name"] for i in p["items"] if i in cur],
                    "names": [pack["contents"][c]["name"] for c in p["contents"] if c in pack["contents"]], "results": res, "verdict": st, "verdict_name": VERDICT[st],
                    "want": band_text(p["check"], p.get("lo"), p.get("hi")), "said": say(p["check"], res),
                    "aim_said": aim_text([by_item[i] for i in p["items"] if i in by_item]) if p["check"] == "days" else ""})
    contents = []
    for c, x in pack["contents"].items():
        if closed(x):
            continue
        mine = [r for r in sup if r["type"] == "content" and r["key"] == c]
        contents.append({"key": c, "name": x["name"], "group": group.get(c), "minutes": x["minutes"]["success"] if isinstance(x["minutes"], dict) else x["minutes"], "runs": x.get("runs"),
                         "entry": next((e["min"] for e in x.get("entry") or [] if e.get("use")), None),
                         "gives": [{"item": r["item"], "name": cur[r["item"]]["name"], "win": r["win"], "once": r["once"], "chance": r["chance"], "bound": r["bound"], "limited": r["limited"],
                                    "limits": [{"count": n, "period": per} for n, per in r["lims"]]} for r in mine],
                         "pay": _pay(mine)})
    return {"minutes": minutes, "day": day, "start_day": start_day(pack), "turns": turns(pack), "items": items, "policies": pol, "contents": contents, "checks": CHECKS, "verdicts": VERDICT, "roles": ROLES,
            "count": dict(Counter(p["verdict"] for p in pol))}


def text_value(check, v):
    """판정 값의 표시 글."""
    if v is None:
        return "-"
    unit = {"runs_day": "회/일", "runs_week": "회/주", "once_match": "배", "share": "%", "bound": "%", "days": "일", "sinks": "곳", "per_win": "개"}[check]
    return f"{v:,.0f}{unit}" if abs(v - round(v)) < 1e-9 else f"{v:,.2f}{unit}" if check in ("once_match", "per_win") else f"{v:,.1f}{unit}"


def say(check, res):
    """판정 결과를 한 줄로. 여러 재화가 같은 값이면 한 번만 쓰고, 어긋난 것은 이름을 적는다."""
    if check == "none" or not res:
        return "-"
    vals = [r for r in res if r["got"] is not None]
    if not vals:
        return res[0]["why"] or "-"
    texts = {text_value(check, r["got"]) for r in vals}
    if len(texts) == 1:
        return texts.pop() + (f" ({len(vals)}종 모두)" if len(vals) > 1 else "")
    off = [r for r in vals if r["ok"] is False]
    lo, hi = min(r["got"] for r in vals), max(r["got"] for r in vals)
    return f"{text_value(check, lo)} ~ {text_value(check, hi)}" + ("" if not off else " · 어긋남: " + ", ".join(f"{r['name']} {text_value(check, r['got'])}" for r in off[:4]))


def aim_text(items):
    """「채우는 날」을 관측 목표까지의 양으로 다시 센 값. 원본의 성장이 목표보다 멀리까지 있으면 두 값이 갈리므로 판정 옆에 함께 보인다."""
    xs = [x for x in items if x["need"] and abs(x["aim"] - x["need"]) > 1e-9]
    if not xs:
        return ""
    one = lambda x: "곧바로 드는 곳 없음" if not x["aim"] else "반복해서 나오지 않음" if x["aim_days"] is None else "받는 것으로 충분" if not x["aim_days"] else text_value("days", x["aim_days"])      # noqa: E731
    return "관측 목표까지만 세면 " + (one(xs[0]) if len(items) == 1 else ", ".join(f"{x['name']} {one(x)}" for x in xs[:4]))


def band_text(check, lo, hi):
    if check == "none":
        return "-"
    a, b = (None if x is None else text_value(check, float(x)) for x in (lo, hi))
    return a if a == b else f"{b} 이하" if a is None else f"{a} 이상" if b is None else f"{a} ~ {b}"


__all__ = ["aimed", "aim_text", "CHECKS", "NEED_ITEM", "ROLES", "VERDICT", "band_text", "closed", "say", "demand", "exchanges", "expected", "supply", "text_value", "view"]
