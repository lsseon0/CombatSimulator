"""growth-pack/3 검증: 액터·액션·이정표·캠페인 회차·파티·빌드·액터 배치 계획.

엔진은 액터 수, 이정표 수, 최대 회차를 데이터에서만 읽는다. 여기서는 참조와 형식, 그리고 다음 설계 규칙을 검사한다.
- 메인 진행(스토리 입장, 이정표, 회차 완료 조건)은 성장·육성·수평 선택을 필수 조건으로 쓰지 않는다.
- 같은 대표 액션의 변형은 한 번에 하나만 고른다(빌드 선호 목록은 같은 액션의 변형만 담는다).
"""
from __future__ import annotations

ACTION_KINDS = ("signature", "variant", "active")
GOAL_TARGETS = ("milestone", "conditions", "build")


def _int(v, x, path, lo=0):
    if isinstance(x, bool) or not isinstance(x, int) or x < lo:
        v.err(path, f"{lo} 이상의 정수여야 합니다")


def _num(v, x, path):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or x < 0:
        v.err(path, "0 이상의 수여야 합니다")


def main_path_conditions(p):
    """메인 진행 조건 (경로, 조건) 목록: 스토리 콘텐츠 해금, 이정표, 회차 완료. 이정표 참조는 펼친다."""
    ms = {m.get("id"): m for m in p.get("milestones", []) if isinstance(m, dict)}
    out = []

    def walk(cs, path, seen):
        for i, c in enumerate(cs or []):
            if not isinstance(c, dict):
                continue
            cp = f"{path}[{i}]"
            out.append((cp, c))
            if c.get("type") == "any":
                walk(c.get("of"), f"{cp}.of", seen)
            if c.get("type") == "milestone" and c.get("milestone") in ms and c["milestone"] not in seen:
                walk(ms[c["milestone"]].get("when"), f"{cp}→milestones.{c['milestone']}.when", seen | {c["milestone"]})

    for cid, c in p["contents"].items():
        if isinstance(c, dict) and c.get("kind") == "story":
            walk(c.get("unlock"), f"contents.{cid}.unlock", frozenset())
    for m in p.get("milestones", []):
        if isinstance(m, dict):
            walk(m.get("when"), f"milestones.{m.get('id')}.when", frozenset({m.get("id")}))
    walk((p.get("campaign") or {}).get("complete_when"), "campaign.complete_when", frozenset())
    return out


def validate_v3(p, v, conds=None):
    from .pack import GROWTH_CONDITIONS
    actors = p.get("actors")
    actions = p.get("actions")
    for k in ("actors", "actions", "milestones", "regions", "campaign", "party", "builds", "opportunity_types"):
        if k not in p:
            v.err(k, "growth-pack/3 필수 항목이 없습니다")
    if v.errors:
        return
    if "characters" in p:
        v.err("characters", "growth-pack/3은 actors를 씁니다")
    cur, contents = p["currencies"], p["contents"]
    regions = p["regions"]
    otypes = p["opportunity_types"]
    for oid, o in otypes.items():
        if not isinstance(o, dict) or not isinstance(o.get("name"), str):
            v.err(f"opportunity_types.{oid}.name", "문자열이어야 합니다")
        elif o.get("side") not in ("player", "ally"):
            v.err(f"opportunity_types.{oid}.side", "player 또는 ally")
    # 액터
    if not isinstance(actors, dict) or not actors:
        v.err("actors", "액터가 하나 이상 있어야 합니다")
        return
    for a, ad in actors.items():
        path = f"actors.{a}"
        if not v.obj(ad, path):
            continue
        v.known(ad, {"name", "archetype", "group", "start_choice", "unlock", "resources", "note", "basis",
                     "share_group"}, path)
        if not isinstance(ad.get("name"), str):
            v.err(f"{path}.name", "문자열이어야 합니다")
        arch = ad.get("archetype")
        if v.obj(arch, f"{path}.archetype"):
            v.known(arch, {"style", "representative", "role"}, f"{path}.archetype")
            if not isinstance(arch.get("representative"), str):
                v.err(f"{path}.archetype.representative", "대표 행동 설명(문자열)이 필요합니다")
        for rn, r in (ad.get("resources") or {}).items():
            if v.obj(r, f"{path}.resources.{rn}"):
                v.known(r, {"max", "start", "regen", "name"}, f"{path}.resources.{rn}")
                for k in ("max", "start", "regen"):
                    _num(v, r.get(k), f"{path}.resources.{rn}.{k}")
        if not isinstance(ad.get("unlock", []), list):
            v.err(f"{path}.unlock", "조건 목록이어야 합니다")
        for i, c in enumerate(ad.get("unlock", [])):
            if isinstance(c, dict) and c.get("type") in ("learned", "equipped_action", "learned_count", "invested", "gear"):
                v.err(f"{path}.unlock[{i}]", "액터 해금은 계정 진행 조건(스토리·이정표·수령·회차)으로만 정합니다")
    if not any(isinstance(ad, dict) and ad.get("start_choice") for ad in actors.values()):
        v.err("actors", "시작 선택(start_choice) 액터가 하나 이상 있어야 합니다")
    # 액션
    sig_of = {}
    for x, xd in (actions or {}).items():
        path = f"actions.{x}"
        if not v.obj(xd, path):
            continue
        v.known(xd, {"name", "actor", "kind", "of", "initial", "category", "trigger", "requires", "cost", "cooldown",
                     "produces", "gain", "difficulty", "cancelable", "effect", "note", "basis"}, path)
        if xd.get("actor") not in actors:
            v.err(f"{path}.actor", f"정의되지 않은 액터: {xd.get('actor')}")
            continue
        if xd.get("kind") not in ACTION_KINDS:
            v.err(f"{path}.kind", f"{', '.join(ACTION_KINDS)} 중 하나여야 합니다")
        if xd.get("trigger") not in otypes:
            v.err(f"{path}.trigger", f"정의되지 않은 발동 기회: {xd.get('trigger')}")
        if "requires" in xd and not isinstance(xd["requires"], str):
            v.err(f"{path}.requires", "선행 결과 태그(문자열)여야 합니다")
        res = actors[xd["actor"]].get("resources") or {}
        for k in ("cost", "gain"):
            for rn, n in (xd.get(k) or {}).items():
                if rn not in res:
                    v.err(f"{path}.{k}.{rn}", "그 액터의 자원이 아닙니다")
                _num(v, n, f"{path}.{k}.{rn}")
        _int(v, xd.get("cooldown", 0), f"{path}.cooldown")
        if "difficulty" in xd:
            v.prob(xd["difficulty"], f"{path}.difficulty")
        if not isinstance(xd.get("produces", []), list):
            v.err(f"{path}.produces", "결과 태그 목록이어야 합니다")
        if xd.get("kind") == "signature":
            if xd["actor"] in sig_of:
                v.err(path, f"액터 {xd['actor']}의 대표 액션은 하나여야 합니다")
            sig_of[xd["actor"]] = x
            if not xd.get("initial"):
                v.err(f"{path}.initial", "대표 액션은 액터 해금과 함께 습득합니다(initial=true)")
    for x, xd in (actions or {}).items():
        if isinstance(xd, dict) and xd.get("kind") == "variant":
            if xd.get("of") != sig_of.get(xd.get("actor")):
                v.err(f"actions.{x}.of", "같은 액터의 대표 액션 ID여야 합니다")
    for a in actors:
        if a not in sig_of:
            v.err(f"actors.{a}", "대표 액션(kind=signature)이 없습니다")
    # 파티·장착
    party = p["party"]
    if v.obj(party, "party"):
        v.known(party, {"active_slots", "companion_slots", "companion_requires", "companion_weight", "note"}, "party")
        _int(v, party.get("active_slots"), "party.active_slots", 1)
        _int(v, party.get("companion_slots"), "party.companion_slots")
        _num(v, party.get("companion_weight", 0), "party.companion_weight")
    # 빌드
    for b, bd in p["builds"].items():
        path = f"builds.{b}"
        if not v.obj(bd, path):
            continue
        v.known(bd, {"name", "actor", "actives", "variants", "practical", "equip", "note", "default"}, path)
        a = bd.get("actor")
        if a not in actors:
            v.err(f"{path}.actor", "정의되지 않은 액터")
            continue
        for k, kind in (("actives", "active"), ("variants", "variant")):
            for i, x in enumerate(bd.get(k, [])):
                xd = (actions or {}).get(x)
                if not xd or xd.get("actor") != a or xd.get("kind") != kind:
                    v.err(f"{path}.{k}[{i}]", f"{a}의 {kind} 액션이어야 합니다")
        eq = bd.get("equip")
        if eq is not None and v.obj(eq, f"{path}.equip"):
            # 실용 빌드 장착 요건: 장착 슬롯의 장비, 필수 액티브(전부), 허용 변형(하나 이상 중 하나)
            v.known(eq, {"gear", "actives", "variants", "note"}, f"{path}.equip")
            slots = (party or {}).get("active_slots") if isinstance(party, dict) else None
            req = eq.get("actives", [])
            if not isinstance(req, list):
                v.err(f"{path}.equip.actives", "목록이어야 합니다")
                req = []
            if isinstance(slots, int) and len(req) > slots:
                v.err(f"{path}.equip.actives", f"액티브 슬롯({slots})보다 많은 액티브를 요구할 수 없습니다")
            if len(set(req)) != len(req):
                v.err(f"{path}.equip.actives", "같은 액티브를 두 번 요구할 수 없습니다")
            for k, kind in (("actives", "active"), ("variants", "variant")):
                xs = eq.get(k, [])
                for i, x in enumerate(xs if isinstance(xs, list) else []):
                    xd = (actions or {}).get(x)
                    if not xd or xd.get("actor") != a or xd.get("kind") != kind:
                        v.err(f"{path}.equip.{k}[{i}]", f"{a}의 {kind} 액션이어야 합니다")
            gear = eq.get("gear", {})
            if v.obj(gear, f"{path}.equip.gear"):
                slot_names = {gd.get("slot") for gd in (p.get("gear") or {}).values() if isinstance(gd, dict)}
                for sl, rq in gear.items():
                    gp = f"{path}.equip.gear.{sl}"
                    if sl not in slot_names:
                        v.err(gp, "팩 장비에 없는 슬롯")
                    if not v.obj(rq, gp):
                        continue
                    v.known(rq, {"min_tier", "any_of", "note"}, gp)
                    if "min_tier" in rq:
                        _int(v, rq["min_tier"], f"{gp}.min_tier", 1)
                    for i, g in enumerate(rq.get("any_of", [])):
                        if g not in (p.get("gear") or {}) or p["gear"][g].get("slot") != sl:
                            v.err(f"{gp}.any_of[{i}]", "그 슬롯의 장비 ID여야 합니다")
    # 이정표
    ids = []
    for i, m in enumerate(p["milestones"]):
        path = f"milestones[{i}]"
        if not v.obj(m, path):
            continue
        v.known(m, {"id", "name", "region", "when", "note"}, path)
        if not isinstance(m.get("id"), str) or m.get("id") in ids:
            v.err(f"{path}.id", "고유한 문자열이어야 합니다")
        ids.append(m.get("id"))
        if m.get("region") not in regions:
            v.err(f"{path}.region", "정의되지 않은 구역")
    for cid, c in contents.items():
        if isinstance(c, dict):
            if "region" in c and c["region"] not in regions:
                v.err(f"contents.{cid}.region", "정의되지 않은 구역")
            for oid, n in (c.get("opportunities") or {}).items():
                if oid not in otypes:
                    v.err(f"contents.{cid}.opportunities.{oid}", "정의되지 않은 발동 기회")
                _num(v, n, f"contents.{cid}.opportunities.{oid}")
            if "interrupt" in c:
                v.prob(c["interrupt"], f"contents.{cid}.interrupt")
    # 메인 진행에 성장 조건 금지. 48차: 원본이 「성장 사건으로 챕터를 진행한다」고 명시한 경우(campaign.growth_progress)만 허용
    grow_ok = isinstance(p.get("campaign"), dict) and p["campaign"].get("growth_progress") is True
    for path, c in main_path_conditions(p):
        if c.get("type") in GROWTH_CONDITIONS and not grow_ok:
            v.err(path, f"메인 진행(스토리 입장·이정표·회차 완료)에 성장·육성 조건({c['type']})을 쓰지 않습니다")
    # 캠페인
    camp = p["campaign"]
    if v.obj(camp, "campaign"):
        v.known(camp, {"max_cycles", "complete_when", "cycles", "inventory_caps", "exchange", "note", "carry",
                       "reset", "reset_stock", "reset_growth", "growth_progress"}, "campaign")
        if "growth_progress" in camp and not isinstance(camp["growth_progress"], bool):
            v.err("campaign.growth_progress", "true 또는 false")
        _int(v, camp.get("max_cycles"), "campaign.max_cycles", 1)
        if not camp.get("complete_when"):
            v.err("campaign.complete_when", "회차 완료 자격 조건이 필요합니다")
        for c, n in (camp.get("inventory_caps") or {}).items():
            if c not in cur:
                v.err(f"campaign.inventory_caps.{c}", "정의되지 않은 재화")
            _int(v, n, f"campaign.inventory_caps.{c}", 1)
        for i, e in enumerate(camp.get("exchange") or []):
            if not isinstance(e, dict) or e.get("from") not in cur or e.get("to") not in cur:
                v.err(f"campaign.exchange[{i}]", "from·to는 정의된 재화여야 합니다")
            else:
                _int(v, e.get("rate"), f"campaign.exchange[{i}].rate", 1)
                _int(v, e.get("keep", 0), f"campaign.exchange[{i}].keep")
    # 목표
    maxc = camp.get("max_cycles", 1) if isinstance(camp, dict) else 1
    for gid, g in p["goals"].items():
        path = f"goals.{gid}"
        if not isinstance(g, dict):
            continue
        if "actor" in g and g["actor"] not in actors:
            v.err(f"{path}.actor", "정의되지 않은 액터")
        if "cycle" in g:
            _int(v, g["cycle"], f"{path}.cycle", 1)
            if isinstance(g["cycle"], int) and g["cycle"] > maxc:
                v.err(f"{path}.cycle", f"최대 회차({maxc})보다 큽니다")
        t = g.get("target", {})
        if t.get("type") == "milestone" and t.get("milestone") not in ids:
            v.err(f"{path}.target.milestone", "정의되지 않은 이정표")
        if t.get("type") == "build" and t.get("build") not in p["builds"]:
            v.err(f"{path}.target.build", "정의되지 않은 빌드")
        if t.get("type") in GOAL_TARGETS and t.get("min", 1) != 1:
            v.err(f"{path}.target.min", "조건형 목표의 min은 1입니다")
        # 빈 조건 목표 금지: 조건 목록도 필수 투자도 없으면 아무 행동 없이 처음부터 성공한다(의미 없는 기준).
        if (t.get("type") == "conditions" and not (t.get("all") or []) and isinstance(g.get("required_investments"), list)
                and not g["required_investments"]):
            v.err(f"{path}.target.all", "조건과 필수 투자가 모두 비어 있으면 항상 성공합니다: 조건을 하나 이상 넣으세요")
    # 캠페인 조건 목록의 형식·참조(콘텐츠·이정표·액션 등). 후보가 콘텐츠를 빼면 그 콘텐츠를 가리키는 이정표·해금 조건도
    # 함께 바꿔야 한다. 실행 중 KeyError 대신 검증에서 경로와 함께 거절한다.
    if conds is not None:
        for i, m in enumerate(p["milestones"]):
            if isinstance(m, dict) and "when" in m:
                conds(m["when"], f"milestones[{i}].when")
        if isinstance(camp, dict) and isinstance(camp.get("complete_when"), list):
            conds(camp["complete_when"], "campaign.complete_when")
        for a, ad in actors.items():
            if isinstance(ad, dict) and isinstance(ad.get("unlock"), list):
                conds(ad["unlock"], f"actors.{a}.unlock")
        if isinstance(p.get("party"), dict) and "companion_requires" in p["party"]:
            conds(p["party"]["companion_requires"], "party.companion_requires")
        for b, bd in p["builds"].items():
            if isinstance(bd, dict) and "practical" in bd:
                conds(bd["practical"], f"builds.{b}.practical")
        for gid, g in p["goals"].items():
            if isinstance(g, dict) and isinstance(g.get("target"), dict) and "all" in g["target"]:
                conds(g["target"]["all"], f"goals.{gid}.target.all")
    # 액터 배치 계획
    pol = p["policies"]
    plans = pol.get("actor_plans", {})
    if not plans:
        v.err("policies.actor_plans", "액터 배치 계획이 하나 이상 있어야 합니다")
    for pn, plan in plans.items():
        for ck, e in plan.items():
            path = f"policies.actor_plans.{pn}.{ck}"
            if ck != "default" and not ck.isdigit():
                v.err(path, "회차 번호 또는 default")
            if not v.obj(e, path):
                continue
            v.known(e, {"control", "companions", "builds", "note", "mods"}, path)
            for grp, mid in (e.get("mods") or {}).items():
                md = (p["investments"].get(mid) or {}).get("mod") or {}
                if md.get("group") != grp:
                    v.err(f"{path}.mods.{grp}", f"그 장착 묶음의 선택 개조 ID여야 합니다: {mid}")
            if e.get("control") not in actors:
                v.err(f"{path}.control", "정의되지 않은 액터")
            for i, a in enumerate(e.get("companions", [])):
                if a not in actors:
                    v.err(f"{path}.companions[{i}]", "정의되지 않은 액터")
                elif a == e.get("control"):
                    v.err(f"{path}.companions[{i}]", "조작 액터를 동료로 동시에 배정할 수 없습니다")
            for a, b in (e.get("builds") or {}).items():
                if b not in p["builds"] or p["builds"][b].get("actor") != a:
                    v.err(f"{path}.builds.{a}", "그 액터의 빌드 ID여야 합니다")
    d = pol.get("defaults", {})
    if d.get("actor_plan") not in plans:
        v.err("policies.defaults.actor_plan", "정의되지 않은 액터 배치 계획")
    if "evaluation_actor" in d and d["evaluation_actor"] not in actors:
        v.err("policies.defaults.evaluation_actor", "정의되지 않은 액터")
    if "max_cycles" in d:
        _int(v, d["max_cycles"], "policies.defaults.max_cycles", 1)
    if "cycle_linger_minutes" in d:
        _int(v, d["cycle_linger_minutes"], "policies.defaults.cycle_linger_minutes", 0)
    for pid, prof in p["profiles"].items():
        v.prob(prof.get("timing"), f"profiles.{pid}.timing")
    _validate_expedition(p, v)


MOD_KINDS = ("foundation", "variant")
MOD_EFFECTS = ("set_marker", "followup", "restore", "guard_ally")
SLOT_KINDS = ("weapon_mod", "ally_order", "camp", "ally_drill")   # ally_drill: 39차 동료 지시(장착형, 나중 것으로 교체)


def _validate_expedition(p, v):
    """원정 팩 항목: 자원 분류·원산지, 액터 개조(기반·A/B 선택), 공용 성장 슬롯, 사전 배정 그룹."""
    from . import resources
    resources.validate(p, v)
    actions, actors, invs = p["actions"], p["actors"], p["investments"]
    groups = {}
    for iid, inv in invs.items():
        if not isinstance(inv, dict):
            continue
        md = inv.get("mod")
        if md is not None:
            path = f"investments.{iid}.mod"
            if not isinstance(md, dict):
                v.err(path, "객체여야 합니다")
                continue
            x = actions.get(md.get("action"))
            if not x:
                v.err(f"{path}.action", "정의되지 않은 액션")
            elif x["actor"] != inv.get("actor"):
                v.err(f"{path}.action", "개조 대상 액션은 투자 액터의 액션이어야 합니다")
            if md.get("kind") not in MOD_KINDS:
                v.err(f"{path}.kind", "foundation 또는 variant")
            if md.get("effect") not in MOD_EFFECTS:
                v.err(f"{path}.effect", f"{', '.join(MOD_EFFECTS)} 중 하나")
            if inv.get("scope") != "character" or not inv.get("actor"):
                v.err(f"investments.{iid}.scope", "액터 개조는 actor가 지정된 character 범위 투자입니다")
            if md.get("kind") == "variant":
                if not md.get("group"):
                    v.err(f"{path}.group", "선택 개조는 장착 묶음(group)이 필요합니다(묶음당 하나만 장착)")
                groups.setdefault(md.get("group"), []).append(iid)
                if not any(c.get("type") == "invested" and (invs.get(c.get("investment")) or {}).get("mod", {}).get("kind")
                           == "foundation" for c in inv.get("requires", []) if isinstance(c, dict)):
                    v.err(f"investments.{iid}.requires", "선택 개조는 같은 액션의 기반 개조 투자를 선행 조건으로 둡니다")
        sl = inv.get("slot")
        if sl is not None and sl not in SLOT_KINDS:
            v.err(f"investments.{iid}.slot", f"{', '.join(SLOT_KINDS)} 중 하나")
    for grp, mids in groups.items():
        acts = {invs[m]["mod"].get("action") for m in mids}
        if len(acts) > 1:
            v.err(f"investments.{mids[0]}.mod.group", f"장착 묶음 {grp}에 다른 액션의 개조가 섞였습니다")
    gp = p["policies"].get("groups")
    if gp is None:
        for gid, g in p["goals"].items():
            if isinstance(g, dict) and "group" in g:
                v.err(f"goals.{gid}.group", "사전 배정 그룹(policies.groups)이 없는 팩입니다")
        return
    plans = p["policies"].get("actor_plans", {})
    for k, g in gp.items():
        path = f"policies.groups.{k}"
        if not v.obj(g, path):
            continue
        v.known(g, {"name", "actor_plan", "evaluation_actor", "priority_first", "goals", "note"}, path)
        if g.get("actor_plan") not in plans:
            v.err(f"{path}.actor_plan", "정의되지 않은 액터 배치 계획")
        if g.get("evaluation_actor") not in actors:
            v.err(f"{path}.evaluation_actor", "정의되지 않은 액터")
        for i, iid in enumerate(g.get("priority_first", [])):
            if iid not in invs:
                v.err(f"{path}.priority_first[{i}]", f"정의되지 않은 투자: {iid}")
    for gid, g in p["goals"].items():
        if isinstance(g, dict) and "group" in g and g["group"] not in gp:
            v.err(f"goals.{gid}.group", "정의되지 않은 사전 배정 그룹")
        if isinstance(g, dict) and "groups" in g:
            if not isinstance(g["groups"], list) or not g["groups"]:
                v.err(f"goals.{gid}.groups", "대상 그룹 목록은 비어 있지 않은 목록")
            else:
                for x in g["groups"]:
                    if x not in gp:
                        v.err(f"goals.{gid}.groups", f"정의되지 않은 그룹: {x}")
