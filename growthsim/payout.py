"""지급 정책 비교: 한 재화를 누가·어디서·어떤 조건으로·몇 개 받는지(지급 규칙)와, 그 규칙을 바꾼 후보의
실행 결과를 나란히 본다.

- sources / compare_table: 팩의 지급 규칙(reward_rules)·수령 보상(claims)에서 재화 지급처 표를 만든다.
- cumulative: 같은 회차에서 그 활동을 1·2·3번째 성공할 때까지의 누적 지급량(실행 전 미리보기). 엔진 규칙
  (success / first_success / cycle_first_success / sequence / success_count_after)을 그대로 따른다.
- move_source / split_first: 지급처 이동, 첫 성공·반복 지급 분리. 팩(JSON)만 바꾸고 엔진 코드는 그대로 쓴다.
- analyze: growth compare 결과 문서에서 동일 활동 재생(지급 기회·실제 지급·100분당 유입)과 경로 선택 허용
  (목표 달성률·공통 목표 변화·활동 시간·부족률·기말 잔고)을 같은 코호트 기준으로 정리하고, 기존
  허용 기준 판정(pass/fail/hold)에서 가장 취약한 코호트를 고른다.
계산은 엔진(campaign/growth)과 비교 엔진(growth_compare)이 하고, 여기서는 정리만 한다. 수치는 가상 데이터다.
"""
from __future__ import annotations

import copy

from .pack import describe

WHEN_TEXT = {"success": "성공마다", "first_success": "최초 성공 1회(계정)", "cycle_first_success": "회차마다 첫 성공",
             "success_count_after": "조건부 1회"}


def _desc(c, pack):
    try:
        return describe(c, pack)
    except Exception:
        return str(c)


def _cname(pack, cid):
    c = pack.get("contents", {}).get(cid)
    return c["name"] if c else f"{cid}(없음)"


def sources(pack, cur):
    """재화 cur의 지급처: [{id, kind, content, name, region, when, when_text, amount, sequence, unlock, requires, limit}]."""
    regions = pack.get("regions", {})
    out = []
    for rid, r in pack.get("reward_rules", {}).items():
        seq = r.get("sequence")
        amt = (r.get("grant") or {}).get(cur)
        seq_amt = [g.get(cur, 0) for g in seq] if seq else None
        then = (r.get("then") or {}).get(cur) if seq else None
        if amt is None and not (seq_amt and any(seq_amt)) and not then:
            continue
        c = pack["contents"].get(r["content"], {})
        out.append({"id": rid, "kind": "rule", "content": r["content"], "name": _cname(pack, r["content"]),
                    "region": c.get("region"), "region_name": regions.get(c.get("region"), {}).get("name"),
                    "when": r["when"], "when_text": WHEN_TEXT.get(r["when"], r["when"]),
                    "amount": amt, "sequence": seq_amt, "then": then,
                    "unlock": [_desc(x, pack) for x in c.get("unlock", [])],
                    "requires": [_desc(x, pack) for x in r.get("after", []) + r.get("requires", [])],
                    "limit": r.get("limit"), "at_count": r.get("at_count"),
                    "minutes": c.get("minutes"), "optional": bool(c.get("optional"))})
    for cid, cl in pack.get("claims", {}).items():
        amt = (cl.get("grant") or {}).get(cur)
        if amt:
            out.append({"id": cid, "kind": "claim", "content": None, "name": cl.get("name", cid), "region": None,
                        "region_name": None, "when": "claim", "when_text": "수령(" + str(cl.get("limit", "1회")) + ")",
                        "amount": amt, "sequence": None, "then": None,
                        "unlock": [_desc(x, pack) for x in cl.get("requires", [])], "requires": [],
                        "limit": cl.get("limit"), "at_count": None, "minutes": None, "optional": False})
    return out


def cumulative(pack, cur, content, n=3, first_ever=True):
    """같은 회차에서 content를 1..n번째 성공할 때까지의 누적 지급량. 실패는 지급·첫 성공 자격에 영향이 없다.

    first_ever: 계정 최초 성공(first_success 규칙 포함)으로 볼지. 조건부(success_count_after)는 at_count번째에
    조건이 채워졌다고 보고 더한다(표시용 note에 남긴다)."""
    total, out, notes = 0, [], []
    rules = [(rid, r) for rid, r in pack.get("reward_rules", {}).items() if r.get("content") == content]
    for k in range(1, n + 1):
        for rid, r in rules:
            w = r["when"]
            if w == "success":
                if "sequence" in r:
                    seq = r["sequence"]
                    g = seq[k - 1] if k <= len(seq) else r.get("then", {})
                else:
                    g = r.get("grant", {})
            elif w == "first_success":
                g = r.get("grant", {}) if (k == 1 and first_ever) else {}
            elif w == "cycle_first_success":
                g = r.get("grant", {}) if k == 1 else {}
            elif w == "success_count_after":
                g = r.get("grant", {}) if k == r.get("at_count") else {}
                if g.get(cur):
                    notes.append(f"{rid}: 조건 충족 가정")
            else:
                g = {}
            total += g.get(cur, 0)
            if r.get("limit") and g.get(cur):
                notes.append(f"{rid}: 주기 상한 {r['limit']}")
        out.append(total)
    return {"cumulative": out, "notes": sorted(set(notes))}


def compare_table(packs, cur, order=None):
    """후보별 지급처를 지급 활동(또는 수령 보상) 기준으로 나란히. packs = {key: pack}."""
    order = order or list(packs)
    rows = {}
    for k in order:
        p = packs[k]
        for s in sources(p, cur):
            rk = s["content"] or f"claim:{s['id']}"
            row = rows.setdefault(rk, {"key": rk, "content": s["content"], "name": s["name"],
                                       "region_name": s["region_name"], "unlock": s["unlock"], "by": {}})
            row["by"].setdefault(k, []).append(s)
    for rk, row in rows.items():
        row["cumulative"] = {k: (cumulative(packs[k], cur, row["content"]) if row["content"] and row["content"]
                                 in packs[k].get("contents", {}) else None) for k in order}
        base = order[0]
        sig = lambda k: sorted((x["when"], x["amount"], tuple(x["sequence"] or ())) for x in row["by"].get(k, []))
        row["changed"] = {k: sig(k) != sig(base) for k in order}
    out = sorted(rows.values(), key=lambda r: (r["content"] is None, r["name"]))
    return {"currency": cur, "name": next((p["currencies"][cur]["name"] for p in packs.values()
                                           if cur in p.get("currencies", {})), cur),
            "keys": order, "rows": out,
            "costs": {k: {iid: inv["cost"][cur] for iid, inv in packs[k].get("investments", {}).items()
                          if cur in (inv.get("cost") or {})} for k in order}}


# ------------------------------------------------------------------ 편집(팩만 바꾼다)

def _plain_rule(pack, content, when):
    for rid, r in pack.get("reward_rules", {}).items():
        if r.get("content") == content and r.get("when") == when and "sequence" not in r and not r.get("limit") \
                and not r.get("requires") and not r.get("after"):
            return rid
    return None


def _drop_if_empty(pack, rid):
    r = pack["reward_rules"][rid]
    if not (r.get("grant") or {}) and not r.get("items") and "sequence" not in r:
        del pack["reward_rules"][rid]


def _new_rid(pack, content, tag):
    rid, i = f"R/{content}/{tag}", 2
    while rid in pack["reward_rules"]:
        rid, i = f"R/{content}/{tag}{i}", i + 1
    return rid


def move_source(pack, cur, rule_id, to_content, amount=None):
    """지급 규칙 rule_id의 재화 cur 지급을 to_content로 옮긴다(같은 발동 조건). 원래 활동은 그대로 두고
    그 규칙에서 cur만 뺀다(빈 규칙은 삭제). amount를 주면 옮긴 곳의 수량."""
    p = copy.deepcopy(pack)
    rules = p.get("reward_rules", {})
    if rule_id not in rules:
        raise KeyError(f"지급 규칙 없음: {rule_id}")
    if to_content not in p.get("contents", {}):
        raise KeyError(f"콘텐츠 없음: {to_content}")
    r = rules[rule_id]
    if "sequence" in r:
        raise ValueError("순서별 지급 규칙은 옮길 수 없습니다(먼저 반복·첫 성공 지급으로 나누세요)")
    n = (r.get("grant") or {}).get(cur)
    if n is None:
        raise ValueError(f"{rule_id}는 {cur}를 지급하지 않습니다")
    if r["content"] == to_content:
        raise ValueError("같은 활동입니다")
    del r["grant"][cur]
    _drop_if_empty(p, rule_id)
    q = n if amount is None else amount
    tgt = _plain_rule(p, to_content, r["when"])
    if tgt is None:
        tgt = _new_rid(p, to_content, cur)
        p["reward_rules"][tgt] = {"content": to_content, "when": r["when"], "grant": {}}
    g = p["reward_rules"][tgt]["grant"]
    g[cur] = g.get(cur, 0) + q
    return p, tgt


def split_first(pack, cur, content, repeat, first_bonus):
    """content의 cur 지급을 「성공마다 repeat + 첫 성공 추가 first_bonus」로 나눈다. 캠페인 팩은 회차마다 첫 성공
    (cycle_first_success), 그 밖의 팩은 계정 최초 성공(first_success). repeat 0이면 반복 지급을 없앤다."""
    if repeat < 0 or first_bonus < 0:
        raise ValueError("수량은 0 이상")
    p = copy.deepcopy(pack)
    if content not in p.get("contents", {}):
        raise KeyError(f"콘텐츠 없음: {content}")
    rules = p["reward_rules"]
    first_when = "cycle_first_success" if p.get("pack", {}).get("schema") == "growth-pack/3" else "first_success"
    rep = _plain_rule(p, content, "success")
    if rep is None and repeat:
        rep = _new_rid(p, content, cur)
        rules[rep] = {"content": content, "when": "success", "grant": {}}
    if rep is not None:
        if repeat:
            rules[rep]["grant"][cur] = repeat
        else:
            rules[rep]["grant"].pop(cur, None)
            _drop_if_empty(p, rep)
    fst = next((rid for rid, r in rules.items() if r.get("content") == content and r.get("when") == first_when
                and cur in (r.get("grant") or {})), None) or _plain_rule(p, content, first_when)
    if fst is None and first_bonus:
        fst = _new_rid(p, content, f"{cur}_first")
        rules[fst] = {"content": content, "when": first_when, "grant": {}}
    if fst is not None:
        if first_bonus:
            rules[fst]["grant"][cur] = first_bonus
        else:
            rules[fst]["grant"].pop(cur, None)
            _drop_if_empty(p, fst)
    return p


# ------------------------------------------------------------------ 결과 정리

def _goal_deadline_text(g):
    d = g.get("deadline") or {}
    if d.get("unit") == "cycle_minutes":
        return f"{g.get('cycle')}회차 진입 후 {d['value']}분"
    if d.get("unit") == "play_minutes":
        return f"누적 플레이 {d['value']}분"
    return f"{d.get('value')} {d.get('unit')}"


def _rng(g, entrants=False):
    if entrants:
        if not g.get("entrants"):
            return None
        lo = g["achieved"] / g["entrants"]
        return [lo, lo + g["status"].get("censored", 0) / g["entrants"]]
    n = g["population"]
    if not n:
        return None
    lo = g["achieved"] / n
    return [lo, lo + g["status"].get("censored", 0) / n]


def analyze(doc, cur, followups=(), contents=None):
    """growth compare 결과 문서(웹 실행·CLI --json 같은 형식) → 지급 정책 비교 화면 데이터."""
    keys = [k for k in doc["keys"]]
    cands = [k for k in keys if k != "@reference"]
    cohorts = doc["cohorts"]
    packs = {k: v["snapshot"] for k, v in doc["metadata"]["packs"].items()}
    base = doc["baseline"]
    bp = packs[base]
    goals = bp["goals"]
    ref_goals = packs["@reference"]["goals"] if "@reference" in packs else {}
    new_goals = [g for g in goals if g not in ref_goals] if ref_goals else []
    common = [g for g in goals if g in ref_goals and g not in followups] if ref_goals else \
        [g for g in goals if g not in followups]
    # 지급 활동: 어느 후보든 이 재화를 주는 콘텐츠(+ 지정한 관심 활동)
    src_contents = []
    for k in cands:
        for s in sources(packs[k], cur):
            if s["content"] and s["content"] not in src_contents:
                src_contents.append(s["content"])
    for c in contents or []:
        if c not in src_contents and c in bp["contents"]:
            src_contents.append(c)
    res = {"currency": cur, "currency_name": bp["currencies"].get(cur, {}).get("name", cur), "baseline": base,
           "keys": keys, "candidates": cands, "labels": doc["labels"], "cohorts": cohorts,
           "cohort_labels": doc["cohort_labels"], "seeds": doc["seeds"], "runs_per_seed": doc["runs_per_seed"],
           "modes": doc["modes"], "contents": src_contents,
           "content_names": {c: _cname(bp, c) for c in src_contents},
           "new_goals": new_goals, "common_goals": common, "followup_goals": [g for g in followups if g in goals],
           "goal_defs": {g: {"name": d["name"], "cycle": d.get("cycle"), "deadline": d.get("deadline"),
                             "deadline_text": _goal_deadline_text(d)} for g, d in goals.items()},
           "pack_sha256": doc.get("pack_sha256", {}),
           "engine": (doc.get("metadata") or {}).get("code"),
           "fixed": {}, "linked": {}, "verdicts": {}, "followups": {}}
    R = doc["results"]
    if "fixed_activity" in R:
        for k in cands:
            res["fixed"][k] = {}
            for co in cohorts:
                a = R["fixed_activity"].get(f"{k}|{co}")
                if not a:
                    continue
                cs = a["currency_stats"].get(cur)
                play = (a.get("observation") or {}).get("play", {}).get("mean")
                per = {}
                for c in src_contents:
                    cc = a["contents"].get(c, {})
                    by_rule = {}
                    for s in sources(packs[k], cur):
                        if s["content"] == c:
                            got = (cs or {}).get("sources", {}).get(s["id"], 0.0)
                            unit = s["amount"] or 0
                            by_rule[s["id"]] = {"when": s["when"], "when_text": s["when_text"], "amount": unit,
                                                "granted": got, "fired": (got / unit) if unit else None}
                    per[c] = {"attempts": cc.get("attempts_mean"), "successes": cc.get("success_mean"),
                              "rules": by_rule, "granted": sum(x["granted"] for x in by_rule.values())}
                inflow = (cs or {}).get("inflow", {}).get("mean") if cs else None
                res["fixed"][k][co] = {"contents": per, "inflow": inflow, "play_mean": play,
                                       "per100": (inflow / play * 100) if inflow is not None and play else None,
                                       "mismatch": (a.get("mismatch") or {}).get("slots", 0),
                                       "defined": cs is not None}
    if "linked" in R:
        for k in keys:
            res["linked"][k] = {}
            for co in cohorts:
                a = R["linked"].get(f"{k}|{co}")
                if not a:
                    continue
                ref = R["linked"].get(f"@reference|{co}")
                cs = a["currency_stats"].get(cur)
                gl = {}
                for g, d in goals.items():
                    ga = a["goals"].get(g)
                    if ga is None:
                        gl[g] = None                                   # 해당 없음(이 팩에 없는 목표)
                        continue
                    seeds_all = [v.get(g) for v in (a.get("by_seed") or {}).values()]
                    seeds_ent = [v.get(g) for v in (a.get("by_seed_entrants") or {}).values() if v.get(g) is not None]
                    row = {"rate": ga["achievement_rate"], "range": _rng(ga), "population": ga["population"],
                           "entrants": ga.get("entrants"), "rate_entrants": ga.get("achievement_rate_entrants"),
                           "range_entrants": _rng(ga, True) if "cycle" in d else None,
                           "censored": ga["status"].get("censored", 0),
                           "seed_range": [min(seeds_all), max(seeds_all)] if seeds_all else None,
                           "seed_range_entrants": [min(seeds_ent), max(seeds_ent)] if seeds_ent else None}
                    if ref and g in ref["goals"]:
                        ra = ref["goals"][g]
                        x, y = _rng(ga), _rng(ra)
                        row["delta_ref"] = ga["achievement_rate"] - ra["achievement_rate"]
                        row["delta_ref_range"] = [x[0] - y[1], x[1] - y[0]] if x and y else None
                    gl[g] = row
                mins = {c: {"minutes": a["contents"].get(c, {}).get("minutes_mean"),
                            "fail_minutes": a["contents"].get(c, {}).get("fail_minutes_mean"),
                            "attempts": a["contents"].get(c, {}).get("attempts_mean"),
                            "successes": a["contents"].get(c, {}).get("success_mean")}
                        if c in a["contents"] else None for c in src_contents}
                short = {g: x["rate"] for g, x in cs["short_by_goal"].items()} if cs else None
                res["linked"][k][co] = {"goals": gl, "minutes": mins, "shortage": short,
                                        "end": {"p50": cs["end"]["p50"], "p90": cs["end"]["p90"]} if cs else None,
                                        "inflow": cs["inflow"]["mean"] if cs else None, "defined": cs is not None}
    # 판정: 기존 허용 기준 결과를 그대로 쓰고, 가장 여유가 작은 검사를 고른다
    acc = doc.get("acceptance") or {}
    rules = {r["id"]: r for r in acc.get("rules", [])}
    for k in cands:
        v = (acc.get("candidates") or {}).get(k)
        if not v:
            continue
        worst = None
        for c in v["checks"]:
            rl = rules.get(c["rule"], {})
            if c.get("range") is None or rl.get("min") is None or rl.get("min") == 0 and rl.get("metric") == "achievement_rate":
                continue
            margin = c["range"][0] - rl["min"]
            if worst is None or margin < worst["margin"]:
                gid = rl.get("goal") or (rl.get("goals") or [None])[0]
                if rl.get("goals"):                                    # 여러 목표 중 가장 크게 떨어진 목표
                    lk = res["linked"].get(k, {}).get(c["cohort"], {}).get("goals", {})
                    cand = [(lk[g]["delta_ref_range"][0], g) for g in rl["goals"]
                            if lk.get(g) and lk[g].get("delta_ref_range")]
                    if cand:
                        gid = min(cand)[1]
                worst = {"margin": margin, "rule": c["rule"], "label": rl.get("label"), "cohort": c["cohort"],
                         "cohort_label": doc["cohort_labels"].get(c["cohort"], c["cohort"]), "mode": c["mode"],
                         "metric": c["metric"], "goal": gid, "deadline_text": _goal_deadline_text(goals[gid]) if gid in goals else None,
                         "value": c["range"][0], "range": c["range"], "threshold": rl["min"], "state": c["state"]}
        res["verdicts"][k] = {"verdict": v["verdict"], "weakest": worst,
                              "fails": [{**x, "cohort_label": doc["cohort_labels"].get(x["cohort"], x["cohort"]),
                                         "label": rules.get(x["rule"], {}).get("label")} for x in v["fails"]],
                              "holds": [{**x, "cohort_label": doc["cohort_labels"].get(x["cohort"], x["cohort"]),
                                         "label": rules.get(x["rule"], {}).get("label")} for x in v["holds"]],
                              "missing": v["missing"], "evaluated": v["evaluated"], "required": v["required"]}
    res["acceptance"] = {"id": acc.get("id"), "note": acc.get("note"), "modes": acc.get("modes"),
                         "rules": acc.get("rules", []), "version": (doc.get("spec") or {}).get("acceptance", {}).get("version")
                         if isinstance((doc.get("spec") or {}).get("acceptance"), dict) else None}
    # 후속 영향(판정 밖): 진입 인원과 관측 중단 범위
    for k in keys:
        res["followups"][k] = {}
        for co in cohorts:
            a = (R.get("linked") or {}).get(f"{k}|{co}")
            if not a:
                continue
            res["followups"][k][co] = {g: {"entrants": a["goals"][g].get("entrants"),
                                           "rate": a["goals"][g]["achievement_rate"],
                                           "rate_entrants": a["goals"][g].get("achievement_rate_entrants"),
                                           "censored": a["goals"][g]["status"].get("censored", 0),
                                           "range": _rng(a["goals"][g]),
                                           "range_entrants": _rng(a["goals"][g], True)}
                                       for g in res["followup_goals"] if g in a["goals"]}
    return res
