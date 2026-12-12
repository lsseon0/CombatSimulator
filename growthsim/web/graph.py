"""재화·성장 그래프: 팩 정의 → 노드·연결, 노드 삭제 영향과 연쇄 삭제.

노드 종류
- activity(생산 활동 = 콘텐츠), claim(수령 보상), currency(재화 재고), item(설계도·교본 같은 아이템),
  investment(소비 성장 콘텐츠 = 투자), goal(성장 목표).
연결 종류(실선 = 수량이 오가는 흐름, 점선 = 조건)
- grant: 활동/수령 → 재화(지급 규칙별, 수량), item_grant: 활동 → 아이템, cost: 재화 → 투자(비용),
  exchange: 재화 → 재화(환전), requires: 투자/아이템/활동/재화 → 투자(선행 투자·아이템·클리어·보유 조건),
  unlock: 활동/아이템/재화 → 활동(해금), goal_req: 투자 → 목표(필수 투자), goal_cond: 투자 → 목표(습득·장착 요건).
회차·레벨·이정표 조건은 노드에 붙은 조건 표시(conds)로 보인다.

엔진 계산은 하지 않는다. 노드 위치(layout)는 팩이 아니라 초안에만 저장하므로 실행 결과에 영향이 없다.
"""
from __future__ import annotations

import copy

import json
from pathlib import Path

from .. import categories
from ..pack import describe

DISPLAY = Path(__file__).resolve().parent.parent.parent / "packs" / "display"

REGION_ORDER = ["r1", "r2", "r3", "r4"]


def _desc(c, pack):
    try:
        return describe(c, pack)
    except Exception:                                     # 끊어진 참조: 화면에 그대로 보인다(검증 오류와 같이)
        return f"{c.get('type')}: {c.get('content') or c.get('investment') or c.get('item') or c.get('currency') or '?'} (없음)"


def _axis(iid, inv, pack):
    if inv.get("actor"):
        a = inv["actor"]
        return "actions", f"actor:{a}", f"{(pack.get('actors') or {}).get(a, {}).get('name', a)} 액션"
    if iid.startswith(("t1_", "t2_")) or "무기" in inv.get("name", ""):
        return "weapon", None, None
    if iid.startswith("statgear"):
        return "gear", None, None
    if iid.startswith("node_"):
        return "nodes", None, None
    return "other", None, None


AXES = {"weapon": "무기 제작·숙련·정련", "gear": "스탯 장비", "nodes": "공용·전용 노드", "actions": "액터 액션 습득",
        "other": "신규·기타 성장"}


def _flat(conds):
    for c in conds or []:
        if c.get("type") == "any":
            yield from _flat(c.get("of"))
        else:
            yield c


def _opens_region(inv, pack):
    """성장이 열리는 지역: 선행 이정표 중 가장 늦은 것의 지역(이정표가 없으면 없음)."""
    ms = {m["id"]: (i, m.get("region")) for i, m in enumerate(pack.get("milestones") or [])}
    best = None
    for c in _flat(inv.get("requires")):
        if c.get("type") == "milestone" and c.get("milestone") in ms:
            i, r = ms[c["milestone"]]
            if best is None or i > best[0]:
                best = (i, r)
    return best[1] if best else None


def build(pack, base=None):
    """노드·연결 목록. base(기준 팩)를 주면 노드·연결마다 기준 대비 상태(new/changed)를 붙인다."""
    regions = pack.get("regions") or {}
    nodes, edges = [], []
    curs, contents, invs, items = pack["currencies"], pack["contents"], pack["investments"], pack.get("items") or {}
    claims = pack.get("claims") or {}

    def add_edge(kind, a, b, label=None, amount=None, ref=None, solid=True, note=None):
        eid = f"{kind}|{a}|{b}|{(ref or {}).get('rule') or (ref or {}).get('path') or ''}"
        edges.append({"id": eid, "kind": kind, "from": a, "to": b, "label": label, "amount": amount,
                      "solid": solid, "ref": ref or {}, "note": note})

    def conds_text(conds, skip=()):
        return [_desc(c, pack) for c in _flat(conds) if c.get("type") not in skip]

    # 활동(콘텐츠)
    for i, (cid, c) in enumerate(contents.items()):
        nodes.append({"id": f"activity:{cid}", "type": "activity", "key": cid, "label": c["name"], "kind": c.get("kind"),
                      "region": c.get("region"), "region_name": (regions.get(c.get("region")) or {}).get("name"),
                      "order": i, "optional": bool(c.get("optional")),
                      "minutes": c.get("minutes"),
                      "conds": conds_text(c.get("unlock"), skip=("cleared", "item")) })
        for x in _flat(c.get("unlock")):
            t = x.get("type")
            if t == "cleared" and x.get("content") in contents:
                add_edge("unlock", f"activity:{x['content']}", f"activity:{cid}", "클리어", solid=False,
                         ref={"path": f"contents.{cid}.unlock"})
            elif t == "item" and x.get("item") in items:
                add_edge("unlock", f"item:{x['item']}", f"activity:{cid}", "보유", solid=False,
                         ref={"path": f"contents.{cid}.unlock"})
            elif t in ("earned", "balance") and x.get("currency") in curs:
                add_edge("unlock", f"currency:{x['currency']}", f"activity:{cid}",
                         f"{'누적' if t == 'earned' else '보유'} {x.get('min')}", solid=False,
                         ref={"path": f"contents.{cid}.unlock"})
    # 지급 규칙
    for rid, r in pack["reward_rules"].items():
        src = f"activity:{r['content']}"
        when = {"success": "성공마다", "first_success": "첫 성공", "cycle_first_success": "회차 첫 성공",
                "fail": "실패마다"}.get(r.get("when"), r.get("when"))
        g = dict(r.get("grant") or {})
        for seq in r.get("sequence", []) or []:
            for k, v in seq.items():
                g.setdefault(k, v)
        for cur, n in g.items():
            if cur in curs:
                add_edge("grant", src, f"currency:{cur}", f"{when} {n}", amount=n,
                         ref={"rule": rid, "path": f"reward_rules.{rid}.grant.{cur}", "when": r.get("when"),
                              "sequence": "sequence" in r, "conds": conds_text(r.get("requires"))})
        for it in r.get("items", []) or []:
            if it in items:
                add_edge("item_grant", src, f"item:{it}", f"{when} 획득", amount=1,
                         ref={"rule": rid, "path": f"reward_rules.{rid}.items"})
    # 수령
    for k, c in claims.items():
        site = c.get("site") or {}
        nodes.append({"id": f"claim:{k}", "type": "claim", "key": k, "label": c.get("name", k),
                      "group": "level" if k.startswith("C/level") else "supply",
                      "limit": c.get("limit"), "conds": conds_text(c.get("requires")),
                      **({"site_region": site.get("region"), "site_name": (regions.get(site.get("region")) or {}).get("name"),
                          "earn_on": site.get("earn_on", [])} if site else {})})
        for cur, n in (c.get("grant") or {}).items():
            if cur in curs:
                add_edge("grant", f"claim:{k}", f"currency:{cur}", f"수령 {n}", amount=n,
                         ref={"claim": k, "path": f"claims.{k}.grant.{cur}"})
    # 재화
    caps = (pack.get("campaign") or {}).get("inventory_caps") or {}
    classified = any("kind" in c for c in curs.values())
    for i, (cur, c) in enumerate(curs.items()):
        nodes.append({"id": f"currency:{cur}", "type": "currency", "key": cur, "label": c["name"], "role": c.get("role"),
                      "order": i, "cap": caps.get(cur), "conds": [],
                      **({"ckind": c.get("kind"), "origin": c.get("origin"),
                          "origin_name": (regions.get(c.get("origin")) or {}).get("name")} if classified else {})})
    for it, d in items.items():
        nodes.append({"id": f"item:{it}", "type": "item", "key": it, "label": d.get("name", it), "conds": []})
    opts = ((pack.get("policies") or {}).get("defaults") or {}).get("options") or {}
    for i, e in enumerate((pack.get("campaign") or {}).get("exchange", []) or []):
        if e.get("from") in curs and e.get("to") in curs:
            add_edge("exchange", f"currency:{e['from']}", f"currency:{e['to']}",
                     f"환전 {e.get('rate')}:1" + (f" (보유 {e['keep']} 유지)" if e.get("keep") else ""), amount=e.get("rate"),
                     ref={"path": f"campaign.exchange[{i}]"}, note=None if opts.get("exchange") else "환전 옵션 꺼짐(기본)")
    # 투자
    prio = (pack.get("policies") or {}).get("investment_priority") or {}
    for i, (iid, v) in enumerate(invs.items()):
        axis, sub, sub_label = _axis(iid, v, pack)
        opens = _opens_region(v, pack)
        md = v.get("mod") or {}
        nodes.append({"id": f"investment:{iid}", "type": "investment", "key": iid, "label": v["name"], "axis": axis,
                      **({"opens_region": opens, "opens_name": (regions.get(opens) or {}).get("name")} if opens else {}),
                      **({"mod": {"kind": md.get("kind"), "group": md.get("group"), "action": md.get("action")}} if md else {}),
                      **({"slot": v["slot"]} if v.get("slot") else {}),
                      "axis_label": AXES[axis], "sub": sub, "sub_label": sub_label, "order": i, "actor": v.get("actor"),
                      "scope": v.get("scope"), "party": bool(v.get("party")),
                      "priority": {k: (lst.index(iid) + 1 if iid in lst else None) for k, lst in prio.items()},
                      "teaches": v.get("teaches", []),
                      "conds": conds_text(v.get("requires"), skip=("invested", "item", "cleared", "earned", "balance"))})
        for cur, n in (v.get("cost") or {}).items():
            if cur in curs:
                add_edge("cost", f"currency:{cur}", f"investment:{iid}", f"비용 {n}", amount=n,
                         ref={"path": f"investments.{iid}.cost.{cur}"})
        for j, cg in enumerate(v.get("grants_on") or []):
            how = "회차 첫 성공(보유 중)" if cg.get("limit") == "cycle_first_while_owned" else "회차 1회"
            for cid in cg.get("contents") or []:
                if cid not in contents:
                    continue
                for cur, n in (cg.get("grant") or {}).items():
                    if cur in curs:
                        add_edge("grant", f"activity:{cid}", f"currency:{cur}", f"{v['name']} 보유: {how} +{n}", amount=n,
                                 ref={"investment": iid, "path": f"investments.{iid}.grants_on[{j}].grant.{cur}",
                                      "conditional": True})
        for x in _flat(v.get("requires")):
            t = x.get("type")
            if t == "invested" and x.get("investment") in invs:
                add_edge("requires", f"investment:{x['investment']}", f"investment:{iid}", "선행 투자", solid=False,
                         ref={"path": f"investments.{iid}.requires"})
            elif t == "item" and x.get("item") in items:
                add_edge("requires", f"item:{x['item']}", f"investment:{iid}", "필요", solid=False,
                         ref={"path": f"investments.{iid}.requires"})
            elif t == "cleared" and x.get("content") in contents:
                add_edge("requires", f"activity:{x['content']}", f"investment:{iid}", "클리어", solid=False,
                         ref={"path": f"investments.{iid}.requires"})
            elif t in ("earned", "balance") and x.get("currency") in curs:
                add_edge("requires", f"currency:{x['currency']}", f"investment:{iid}",
                         f"{'누적' if t == 'earned' else '보유'} {x.get('min')}", solid=False,
                         ref={"path": f"investments.{iid}.requires"})
    # 목표
    teach = {}
    for iid, v in invs.items():
        for a in v.get("teaches", []) or []:
            teach.setdefault(a, []).append(iid)
    for gid, g in pack["goals"].items():
        dl = g.get("deadline") or {}
        dl_text = (f"{g.get('cycle')}회차 시작 후 {dl.get('value')}분" if dl.get("unit") == "cycle_minutes"
                   else f"누적 플레이 {dl.get('value')}분" if dl.get("unit") == "play_minutes" else str(dl))
        t = g.get("target") or {}
        tconds = t.get("all") if t.get("type") == "conditions" else []
        nodes.append({"id": f"goal:{gid}", "type": "goal", "key": gid, "label": g["name"], "cycle": g.get("cycle"),
                      "actor": g.get("actor"), "deadline": dl, "deadline_text": dl_text,
                      "conds": [_desc(c, pack) for c in tconds] + ([f"목표: {t.get('type')}"] if t.get("type") not in (None, "conditions") else [])})
        for iid in g.get("required_investments", []):
            if iid in invs:
                add_edge("goal_req", f"investment:{iid}", f"goal:{gid}", "필수 투자", solid=False,
                         ref={"path": f"goals.{gid}.required_investments"})
        for x in _flat(tconds):
            if x.get("type") in ("learned", "equipped_action") and x.get("action") in teach:
                for iid in teach[x["action"]]:
                    add_edge("goal_cond", f"investment:{iid}", f"goal:{gid}",
                             "습득" if x["type"] == "learned" else "장착", solid=False,
                             ref={"path": f"goals.{gid}.target.all"})
    # 같은 연결이 여러 번(습득·장착) 생기면 하나로 합친다
    seen = {}
    for e in edges:
        k = (e["kind"], e["from"], e["to"], e["ref"].get("rule"))
        if k in seen and e["kind"] in ("goal_cond", "requires", "unlock"):
            if e["label"] not in seen[k]["label"]:
                seen[k]["label"] += "·" + e["label"]
            e["_dup"] = True
        else:
            seen[k] = e
    edges = [e for e in edges if not e.pop("_dup", False)]
    if base is not None:
        bg = build(base)
        bn = {n["id"]: n for n in bg["nodes"]}
        be = {e["id"]: e for e in bg["edges"]}
        for n in nodes:
            n["status"] = "new" if n["id"] not in bn else None
        for e in edges:
            o = be.get(e["id"])
            e["status"] = "new" if o is None else ("changed" if o.get("amount") != e.get("amount") or o["label"] != e["label"] else None)
        ids = {e["id"] for e in edges}
        removed = [{**e, "status": "removed"} for eid, e in be.items() if eid not in ids]
    else:
        removed = []
    _atlas(pack, nodes, regions)
    return {"atlas_order": {"src": categories.SOURCE_ORDER, "mid": categories.ITEM_ORDER, "use": categories.USE_ORDER},
            "nodes": nodes, "edges": edges, "removed_edges": removed, "axes": AXES, "classified": classified,
            "regions": [{"id": r, "name": (regions.get(r) or {}).get("name", r)} for r in REGION_ORDER if r in regions]
            + [{"id": r, "name": d.get("name", r)} for r, d in regions.items() if r not in REGION_ORDER]}


# ------------------------------------------------------------------ 삭제 영향·연쇄 삭제

def display_map(pack):
    """팩별 표시용 분류 파일(packs/display/<팩 ID>.json). 없으면 빈 사전."""
    f = DISPLAY / f"{(pack.get('pack') or {}).get('id', '')}.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def _atlas(pack, nodes, regions):
    """보상·성장 지도(얻는 곳 → 얻는 것 → 쓰는 곳)의 열과 묶음. 보기 전용: 팩·계산에는 영향이 없다."""
    disp = display_map(pack).get("currencies") or {}
    contents, invs, curs = pack["contents"], pack["investments"], pack["currencies"]
    for n in nodes:
        t, k = n["type"], n["key"]
        if t == "activity":
            n["atlas"] = {"col": "src", "group": categories.source_group(contents[k])}
        elif t == "claim":
            n["atlas"] = {"col": "src", "group": "레벨 보상" if n.get("group") == "level" else "보상 수령"}
        elif t == "currency":
            grp, origin = categories.item_group(k, curs[k])
            if grp == "미분류" and k in disp:
                grp = disp[k]
            n["atlas"] = {"col": "mid", "group": grp, "origin": origin,
                          "origin_name": (regions.get(origin) or {}).get("name") if origin else None}
        elif t == "item":
            n["atlas"] = {"col": "mid", "group": categories.ITEM_GROUPS["item"]}
        elif t == "investment":
            n["atlas"] = {"col": "use", "group": categories.use_group(k, invs[k], pack)}
        elif t == "goal":
            n["atlas"] = {"col": "goal", "group": "성장 목표"}


def _strip(conds, pred):
    """조건 목록에서 pred에 걸리는 조건을 뺀다(any 안쪽도). 바뀐 조건 수를 함께 돌려준다."""
    out, n = [], 0
    for c in conds or []:
        if c.get("type") == "any":
            inner, k = _strip(c.get("of"), pred)
            n += k
            if not inner:
                n += 1
                continue
            out.append({**c, "of": inner} if len(inner) > 1 else inner[0])
            continue
        if pred(c):
            n += 1
            continue
        out.append(c)
    return out, n


def delete(pack, kind, key):
    """노드 하나를 지우고 그 노드를 가리키던 지급 규칙·비용·조건·목표·정책 참조를 정리한 팩과 영향 목록."""
    p = copy.deepcopy(pack)
    impact = []
    if kind == "activity":
        if key not in p["contents"]:
            raise KeyError(key)
        del p["contents"][key]
        for rid in [r for r, d in p["reward_rules"].items() if d["content"] == key]:
            impact.append({"what": "지급 규칙 삭제", "id": rid, "path": f"reward_rules.{rid}",
                           "detail": ", ".join(f"{c} {n}" for c, n in (p["reward_rules"][rid].get("grant") or {}).items())})
            del p["reward_rules"][rid]
        for prof, d in p.get("profiles", {}).items():
            if key in (d.get("success") or {}):
                del d["success"][key]
                impact.append({"what": "코호트 성공률 삭제", "id": prof, "path": f"profiles.{prof}.success.{key}"})
        pred = lambda c: c.get("type") == "cleared" and c.get("content") == key   # noqa: E731
    elif kind == "currency":
        if key not in p["currencies"]:
            raise KeyError(key)
        del p["currencies"][key]
        for rid, r in list(p["reward_rules"].items()):
            if key in (r.get("grant") or {}):
                del r["grant"][key]
                impact.append({"what": "지급 끊김", "id": rid, "path": f"reward_rules.{rid}.grant.{key}"})
                if not r["grant"] and not r.get("items") and not r.get("sequence"):
                    del p["reward_rules"][rid]
                    impact.append({"what": "빈 지급 규칙 삭제", "id": rid, "path": f"reward_rules.{rid}"})
        for cid, c in (p.get("claims") or {}).items():
            if key in (c.get("grant") or {}):
                del c["grant"][key]
                impact.append({"what": "수령 지급 끊김", "id": cid, "path": f"claims.{cid}.grant.{key}"})
        for iid, v in p["investments"].items():
            if key in (v.get("cost") or {}):
                del v["cost"][key]
                impact.append({"what": "비용 삭제", "id": iid, "path": f"investments.{iid}.cost.{key}"})
        camp = p.get("campaign") or {}
        if key in (camp.get("inventory_caps") or {}):
            del camp["inventory_caps"][key]
            impact.append({"what": "재고 상한 삭제", "id": key, "path": f"campaign.inventory_caps.{key}"})
        ex = camp.get("exchange") or []
        keep = [e for e in ex if key not in (e.get("from"), e.get("to"))]
        if len(keep) != len(ex):
            camp["exchange"] = keep
            impact.append({"what": "환전 삭제", "id": key, "path": "campaign.exchange"})
        pred = lambda c: c.get("type") in ("earned", "balance") and c.get("currency") == key   # noqa: E731
    elif kind == "investment":
        if key not in p["investments"]:
            raise KeyError(key)
        del p["investments"][key]
        for k, lst in (p.get("policies") or {}).get("investment_priority", {}).items():
            if key in lst:
                lst.remove(key)
                impact.append({"what": "투자 우선순위에서 제거", "id": k, "path": f"policies.investment_priority.{k}"})
        for gid, g in p["goals"].items():
            if key in g.get("required_investments", []):
                impact.append({"what": "목표 필수 투자 끊김(목표 정의는 비교 중 고정: 실행 불가)", "id": gid,
                               "path": f"goals.{gid}.required_investments", "blocking": True})
                g["required_investments"] = [x for x in g["required_investments"] if x != key]
        pred = lambda c: c.get("type") == "invested" and c.get("investment") == key   # noqa: E731
    elif kind == "item":
        if key not in p.get("items", {}):
            raise KeyError(key)
        del p["items"][key]
        for rid, r in p["reward_rules"].items():
            if key in (r.get("items") or []):
                r["items"] = [x for x in r["items"] if x != key]
                impact.append({"what": "아이템 지급 끊김", "id": rid, "path": f"reward_rules.{rid}.items"})
        pred = lambda c: c.get("type") == "item" and c.get("item") == key   # noqa: E731
    else:
        raise ValueError(f"삭제할 수 없는 노드 종류: {kind}")
    # 조건 참조(해금·선행·수령·이정표·목표)
    for cid, c in p["contents"].items():
        c["unlock"], n = _strip(c.get("unlock"), pred)
        if n:
            impact.append({"what": "해금 조건 제거", "id": cid, "path": f"contents.{cid}.unlock"})
    for iid, v in p["investments"].items():
        v["requires"], n = _strip(v.get("requires"), pred)
        if n:
            impact.append({"what": "선행 조건 제거", "id": iid, "path": f"investments.{iid}.requires"})
    for k, c in (p.get("claims") or {}).items():
        if "requires" in c:
            c["requires"], n = _strip(c.get("requires"), pred)
            if n:
                impact.append({"what": "수령 조건 제거", "id": k, "path": f"claims.{k}.requires"})
    for rid, r in p["reward_rules"].items():
        if "requires" in r:
            r["requires"], n = _strip(r.get("requires"), pred)
            if n:
                impact.append({"what": "지급 조건 제거", "id": rid, "path": f"reward_rules.{rid}.requires"})
    for i, m in enumerate(p.get("milestones") or []):
        m["when"], n = _strip(m.get("when"), pred)
        if n:
            impact.append({"what": "이정표 조건 제거(주 진행 경로 변경)", "id": m.get("id"), "path": f"milestones[{i}].when",
                           "blocking": False})
    for gid, g in p["goals"].items():
        t = g.get("target") or {}
        if t.get("type") == "conditions":
            t["all"], n = _strip(t.get("all"), pred)
            if n:
                impact.append({"what": "목표 조건 끊김(목표 정의는 비교 중 고정: 실행 불가)", "id": gid,
                               "path": f"goals.{gid}.target", "blocking": True})
    return p, impact
