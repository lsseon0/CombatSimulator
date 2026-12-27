"""성장 팩: 콘텐츠·해금·보상 규칙·수령·투자·목표·정책·실험을 나눈 버전 있는 JSON.

적용 순서: 팩 파일 → 오버레이 파일(들) → --set 덮어쓰기. 모든 참조(콘텐츠, 재화, 아이템, 투자, 목표)는
실행 전에 필드 경로와 함께 검증한다. 엔진은 팩 데이터만 읽으므로 콘텐츠나 규칙을 데이터로 더할 수 있다.
"""
from __future__ import annotations

import copy
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from .config import ConfigError, parse_set, path_to_dict

PACK_SCHEMA = "growth-pack/1"
PACK_SCHEMAS = ("growth-pack/1", "growth-pack/2", "growth-pack/3")
# /2: 여정 레벨·캐릭터·장비·주기 제한·옵션(V2_KEYS). /3: /2 + 액터·액션·이정표·캠페인 회차(V3_KEYS, campaign_pack.py)
DEFAULT_PACK = Path(__file__).resolve().parent.parent / "packs" / "frontier_v1.json"

CONDITION_TYPES = {
    "cleared": ("content",),           # 콘텐츠 첫 성공
    "earned": ("currency", "min"),     # 누적 획득량(지출과 무관)
    "balance": ("currency", "min"),    # 현재 잔액
    "item": ("item",),                 # 계정 아이템 보유(설계도 등)
    "invested": ("investment",),       # 투자 완료
    # growth-pack/2
    "level": ("min",),                 # 여정(계정) 레벨 ≥ min. levels.currency 누적 획득량으로 정한다.
    "any": ("of",),                    # 대체 경로(OR): 하위 조건 중 하나. 목록의 조건끼리는 AND.
    "gear": ("gear",),                 # 조작 캐릭터가 이 장비를 보유
    "item_level": ("slot", "min"),     # 조작 캐릭터가 그 부위에 장착한 장비의 아이템 레벨 ≥ min
    # growth-pack/3
    "milestone": ("milestone",),       # 현재 캠페인 회차에서 이 진행 이정표에 도달
    "cycle": ("min",),                 # 캠페인 회차 ≥ min
    "cycle_at_most": ("max",),         # 캠페인 회차 ≤ max(39차: 엑셀 최대 회차)
    "actor_unlocked": ("actor",),      # 계정이 이 액터를 해금(선택·육성·동료 배정 권한)
    "learned": ("action",),            # 판정 대상 액터가 이 액션을 습득
    "equipped_action": ("action",),    # 판정 대상 액터가 이 액션을 장착(대표 액션은 습득 = 장착)
    "learned_count": ("kind", "min"),  # 판정 대상 액터가 습득한 그 종류(active/variant) 액션 수 ≥ min
    "claimed": ("claim",),             # 수령함(계정 1회 또는 이번 회차)
    "companion_assigned": (),          # 동료가 한 명 이상 배정됨
    "mod_equipped": ("investment",),   # 판정 대상 액터가 이 개조를 습득하고 장착(원정 팩)
    "cleared_in_cycle": ("content",),  # 이번 캠페인 회차에 이 콘텐츠를 성공(회차 초기화 여부와 무관)
    # 41차
    "play_minutes": ("min",),          # 누적 플레이 시간(분) ≥ min. 정산 시점에 판정한다(시각을 지난 뒤 첫 정산에서 결제)
}
V2_CONDITIONS = {"level", "any", "gear", "item_level"}
V3_CONDITIONS = {"milestone", "cycle", "cycle_at_most", "actor_unlocked", "learned", "equipped_action", "learned_count", "claimed",
                 "companion_assigned", "mod_equipped", "cleared_in_cycle"}
# 메인 진행(스토리 입장·이정표·회차 완료)에 쓰면 안 되는 조건: 성장·육성·수평 선택을 필수로 만들지 않는다.
GROWTH_CONDITIONS = {"invested", "gear", "item_level", "learned", "equipped_action", "learned_count",
                     "actor_unlocked", "companion_assigned", "mod_equipped"}
RULE_WHEN = ("success", "first_success", "success_count_after", "cycle_first_success")
TIMINGS = ("immediate", "reserve", "hold")
DEADLINE_UNITS = ("play_minutes", "sessions", "cycle_minutes")
SCOPES = ("account", "character")
TOP_KEYS = {"pack", "currencies", "items", "stats", "contents", "reward_rules", "claims", "investments", "goals",
            "profiles", "cohorts", "combat", "observation", "policies", "reward_plans", "experiments", "validation",
            "start_stock", "conversions", "wallets"}
V2_KEYS = {"levels", "characters", "slots", "gear", "calendar", "provenance"}
V3_KEYS = {"actors", "actions", "milestones", "regions", "campaign", "party", "builds", "opportunity_types"}
PERIODS = ("day", "week")
CLOCK_PERIODS = ("day", "week", "month")   # 51차: 월간은 실제 시각 달력(calendar.clock)이 있을 때만
LIMIT_SCOPES = ("account", "share_group")
CLAIM_LIMITS = ("account_once", "character_once", "period", "cycle")


class PackError(ConfigError):
    pass


def merge_patch(base, patch):
    """팩 오버레이·덮어쓰기 병합(JSON Merge Patch). dict는 재귀 병합, null은 그 키를 삭제, 나머지는 교체.

    예: --set 'claims.C/escort_supply=null' 은 일회 수령을 삭제한다.
    """
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if value is None:
            out.pop(key, None)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge_patch(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def make_patch(base, new):
    """merge_patch(base, make_patch(base, new)) == new 이 되는 최소 패치(JSON Merge Patch). 목록은 통째로 교체."""
    out = {}
    for k in base:
        if k not in new:
            out[k] = None
    for k, v in new.items():
        if k not in base:
            out[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(base[k], dict):
            d = make_patch(base[k], v)
            if d:
                out[k] = d
        elif v != base[k]:
            out[k] = copy.deepcopy(v)
    return out


def load_pack(path=None, overlays=(), sets=(), allow_unsupplied=(), patches=()):
    """팩을 읽고 오버레이·덮어쓰기를 적용한 뒤 검증한다.

    allow_unsupplied: 의도적 공급 부족 실험으로 허용할 재화 ID. 팩의 validation.allow_unsupplied에 기록되어
    결과 스냅샷과 보고서에 남는다.
    """
    p = Path(path) if path else DEFAULT_PACK
    try:
        pack = json.loads(p.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except FileNotFoundError:
        raise PackError(f"팩 파일이 없습니다: {p}") from None
    for ov in overlays or ():
        try:
            pack = merge_patch(pack, json.loads(Path(ov).read_text(encoding="utf-8"), parse_constant=_reject_constant))
        except FileNotFoundError:
            raise PackError(f"오버레이 파일이 없습니다: {ov}") from None
    for expr in sets or ():
        k, v = parse_set(expr)
        pack = merge_patch(pack, path_to_dict(k, v))
    for patch in patches or ():          # 메모리 패치(웹 후보 초안). 파일 경로가 아니라 dict만 받는다.
        if not isinstance(patch, dict):
            raise PackError("패치는 JSON 객체여야 합니다")
        pack = merge_patch(pack, patch)
    if allow_unsupplied:
        val = pack.setdefault("validation", {})
        lst = list(val.get("allow_unsupplied", []))
        have = {a.get("currency") for a in lst if isinstance(a, dict)}
        lst += [{"currency": c, "reason": "명령행 --allow-unsupplied"} for c in allow_unsupplied if c not in have]
        val["allow_unsupplied"] = lst
    validate_pack(pack)
    return pack


def _reject_constant(name):
    raise PackError(f"JSON에 허용되지 않는 값: {name}")


# ---------------------------------------------------------------- 조건

def check(cond, view):
    """조건 하나가 참인지. view는 cleared/earned/balance/has_item/invested 메서드를 가진다."""
    t = cond["type"]
    if t == "cleared":
        return view.cleared(cond["content"])
    if t == "earned":
        return view.earned(cond["currency"]) >= cond["min"]
    if t == "balance":
        return view.balance(cond["currency"]) >= cond["min"]
    if t == "item":
        return view.has_item(cond["item"])
    if t == "invested":
        return view.invested(cond["investment"])
    if t == "level":
        return view.level() >= cond["min"]
    if t == "any":
        return any(check(c, view) for c in cond["of"])
    if t == "gear":
        return view.has_gear(cond["gear"])
    if t == "item_level":
        return view.item_level(cond["slot"]) >= cond["min"]
    if t == "milestone":
        return view.milestone(cond["milestone"])
    if t == "cycle":
        return view.cycle_no() >= cond["min"]
    if t == "cycle_at_most":
        return view.cycle_no() <= cond["max"]
    if t == "actor_unlocked":
        return view.actor_unlocked(cond["actor"])
    if t == "learned":
        return view.learned(cond["action"])
    if t == "equipped_action":
        return view.equipped_action(cond["action"])
    if t == "learned_count":
        return view.learned_count(cond["kind"]) >= cond["min"]
    if t == "claimed":
        return view.claimed_flag(cond["claim"])
    if t == "companion_assigned":
        return view.companion_assigned()
    if t == "mod_equipped":
        return view.mod_equipped(cond["investment"])
    if t == "cleared_in_cycle":
        return view.cleared_in_cycle(cond["content"])
    if t == "play_minutes":
        return view.play_minutes() >= cond["min"] - 1e-9
    raise PackError(f"알 수 없는 조건: {t}")


def level_of(pack, earned):
    """누적 획득량 → 여정 레벨(기본 1부터). thresholds[i]는 레벨 base+1+i에 필요한 누적량(48차: base = 시작 레벨, 기본 1)."""
    lv = pack.get("levels")
    if not lv:
        return 1
    return lv.get("base", 1) + sum(1 for t in lv["thresholds"] if earned >= t)


def level_need(pack, level):
    """레벨 level에 필요한 누적 획득량."""
    base, th = pack["levels"].get("base", 1), pack["levels"]["thresholds"]
    if level <= base:
        return 0
    return th[level - base - 1]


def options_of(pack, settings=None):
    """켜진 옵션 집합(팩 기본값 + 설정)."""
    o = dict(pack["policies"]["defaults"].get("options", {}))
    o.update((settings or {}).get("options", {}))
    return {k for k, v in o.items() if v}


def check_all(conds, view):
    return all(check(c, view) for c in conds)


def unmet(conds, view):
    return [c for c in conds if not check(c, view)]


def describe(cond, pack):
    t = cond["type"]
    if t == "cleared":
        return f"{pack['contents'][cond['content']]['name']} 클리어"
    if t in ("earned", "balance"):
        word = "누적" if t == "earned" else "보유"
        return f"{pack['currencies'][cond['currency']]['name']} {word} {cond['min']}"
    if t == "item":
        return pack["items"][cond["item"]]["name"]
    if t == "invested":
        return pack["investments"][cond["investment"]]["name"]
    if t == "level":
        return f"{pack['levels'].get('name', '레벨')} {cond['min']}"
    if t == "any":
        return "(" + " 또는 ".join(describe(c, pack) for c in cond["of"]) + ")"
    if t == "gear":
        return f"장비 {pack['gear'][cond['gear']]['name']} 보유"
    if t == "item_level":
        return f"{pack['slots'][cond['slot']]['name']} 아이템 레벨 {cond['min']}"
    if t == "milestone":
        m = next((x for x in pack.get("milestones", []) if x.get("id") == cond["milestone"]), {})
        return f"이정표 {cond['milestone']} {m.get('name', '')}".strip()
    if t == "cycle":
        return f"캠페인 {cond['min']}회차 이상"
    if t == "cycle_at_most":
        return f"캠페인 {cond['max']}회차 이하"
    if t == "actor_unlocked":
        return f"액터 {pack['actors'][cond['actor']]['name']} 해금"
    if t in ("learned", "equipped_action"):
        return f"액션 {pack['actions'][cond['action']]['name']} {'습득' if t == 'learned' else '장착'}"
    if t == "learned_count":
        return f"{'액티브' if cond['kind'] == 'active' else '변형'} {cond['min']}개 습득"
    if t == "claimed":
        return f"수령 {pack['claims'][cond['claim']].get('name', cond['claim'])}"
    if t == "companion_assigned":
        return "동료 배정"
    if t == "mod_equipped":
        return f"개조 {pack['investments'][cond['investment']]['name']} 장착"
    if t == "cleared_in_cycle":
        return f"이번 회차 {pack['contents'][cond['content']]['name']} 성공"
    if t == "play_minutes":
        return f"누적 플레이 {cond['min']:g}분 이후"
    return t


def cond_key(cond):
    return "|".join(f"{k}={json.dumps(cond[k], sort_keys=True, ensure_ascii=False) if isinstance(cond[k], (list, dict)) else cond[k]}"
                    for k in sorted(cond))


# ---------------------------------------------------------------- 검증

class _V:
    def __init__(self):
        self.errors = []

    def err(self, path, msg):
        self.errors.append(f"{path}: {msg}")

    def obj(self, x, path):
        if not isinstance(x, dict):
            self.err(path, "객체여야 합니다")
            return False
        return True

    def nonneg_int(self, x, path):
        if isinstance(x, bool) or not isinstance(x, int) or x < 0:
            self.err(path, "0 이상의 정수여야 합니다")

    def pos_num(self, x, path):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0:
            self.err(path, "0보다 큰 유한한 수여야 합니다")

    def prob(self, x, path):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not 0 <= x <= 1:
            self.err(path, "0~1 사이 수여야 합니다")

    def known(self, d, allowed, path):
        for k in d:
            if k not in allowed:
                self.err(f"{path}.{k}", "알 수 없는 키")


def validate_pack(p):
    v = _V()
    if not v.obj(p, "pack"):
        raise PackError(v.errors[0])
    schema = p["pack"].get("schema") if isinstance(p.get("pack"), dict) else None
    v3 = schema == "growth-pack/3"
    v2 = schema in ("growth-pack/2", "growth-pack/3")
    v.known(p, TOP_KEYS | (V2_KEYS if v2 else set()) | (V3_KEYS if v3 else set()), "")
    for k in TOP_KEYS - {"experiments", "claims", "items", "validation", "start_stock", "conversions", "wallets"}:
        if k not in p:
            v.err(k, "필수 항목이 없습니다")
    if v.errors:
        raise PackError("팩 검증 실패:\n  " + "\n  ".join(v.errors))
    meta = p["pack"]
    if meta.get("schema") not in PACK_SCHEMAS:
        v.err("pack.schema", f"{', '.join(PACK_SCHEMAS)}만 지원합니다")
    for k in ("id", "version"):
        if not isinstance(meta.get(k), str) or not meta.get(k):
            v.err(f"pack.{k}", "문자열이어야 합니다")
    cur = p["currencies"]
    items = p.get("items", {})
    contents = p["contents"]
    invs = p["investments"]
    stats = p["stats"]
    gear = p.get("gear", {})
    slots = p.get("slots", {})
    chars = p.get("characters", {})
    periods = CLOCK_PERIODS if (p.get("calendar") or {}).get("clock") else PERIODS
    v2keys = lambda *ks: set(ks) if v2 else set()
    v3keys = lambda *ks: set(ks) if v3 else set()

    def grant(g, path):
        if v.obj(g, path):
            for c, n in g.items():
                if c not in cur:
                    v.err(f"{path}.{c}", "정의되지 않은 재화")
                v.nonneg_int(n, f"{path}.{c}")

    def conds(cs, path):
        if not isinstance(cs, list):
            v.err(path, "조건 목록이어야 합니다")
            return
        for i, c in enumerate(cs):
            cp = f"{path}[{i}]"
            if not v.obj(c, cp):
                continue
            t = c.get("type")
            if t not in CONDITION_TYPES or (t in V2_CONDITIONS and not v2) or (t in V3_CONDITIONS and not v3):
                allowed = [x for x in CONDITION_TYPES if (v2 or x not in V2_CONDITIONS) and (v3 or x not in V3_CONDITIONS)]
                v.err(f"{cp}.type", f"{', '.join(allowed)} 중 하나여야 합니다")
                continue
            v.known(c, {"type", *CONDITION_TYPES[t]}, cp)
            for f in CONDITION_TYPES[t]:
                if f not in c:
                    v.err(f"{cp}.{f}", "필수 항목이 없습니다")
            ref = {"content": contents, "currency": cur, "item": items, "investment": invs, "gear": gear, "slot": slots,
                   "actor": p.get("actors", {}), "action": p.get("actions", {}), "claim": p.get("claims", {}),
                   "milestone": {m.get("id"): m for m in p.get("milestones", []) if isinstance(m, dict)}}
            for f, table in ref.items():
                if f in c and c[f] not in table:
                    v.err(f"{cp}.{f}", f"정의되지 않은 참조: {c[f]}")
            if "min" in c:
                v.nonneg_int(c["min"], f"{cp}.min")
            if t == "learned_count" and c.get("kind") not in ("active", "variant"):
                v.err(f"{cp}.kind", "active 또는 variant")
            if t == "level" and not p.get("levels"):
                v.err(cp, "level 조건에는 levels 정의가 필요합니다")
            if t == "any":
                if not isinstance(c.get("of"), list) or len(c.get("of", [])) < 2:
                    v.err(f"{cp}.of", "대체 경로(OR)는 조건 2개 이상의 목록이어야 합니다")
                else:
                    conds(c["of"], f"{cp}.of")

    for cid, c in contents.items():
        path = f"contents.{cid}"
        if not v.obj(c, path):
            continue
        v.known(c, {"name", "kind", "minutes", "unlock", "note",
                    *v3keys("region", "cycle_reset", "opportunities", "interrupt", "optional", "basis", "pattern",
                            "design", "act", "stage", "purpose", "reward_role", "alt_source", "profile", "entry", "runs")}, path)
        if not isinstance(c.get("name"), str):
            v.err(f"{path}.name", "문자열이어야 합니다")
        m = c.get("minutes")
        if v.obj(m, f"{path}.minutes"):
            for k in ("success", "fail"):
                v.pos_num(m.get(k), f"{path}.minutes.{k}")
        conds(c.get("unlock", []), f"{path}.unlock")
    if not any(not c.get("unlock") for c in contents.values() if isinstance(c, dict)):
        v.err("contents", "시작부터 열린 콘텐츠가 하나 이상 있어야 합니다")
    plans = p["reward_plans"]
    for rid, r in p["reward_rules"].items():
        path = f"reward_rules.{rid}"
        if not v.obj(r, path):
            continue
        v.known(r, {"content", "when", "grant", "items", "plans", "sequence", "then", "after", "at_count", "note",
                    "draws", "rolls", *v2keys("limit", "option", "basis", "chance"), *v3keys("bound")}, path)
        if "bound" in r:
            _check_bound(r["bound"], path, p, v)
        if "chance" in r:
            v.prob(r["chance"], f"{path}.chance")
        for i, d in enumerate(r.get("draws") or []):        # 47차 확률 결과표
            if v.obj(d, f"{path}.draws[{i}]"):
                v.prob(d.get("p"), f"{path}.draws[{i}].p")
                for cu in (d.get("grant") or {}):
                    if cu not in p["currencies"]:
                        v.err(f"{path}.draws[{i}].grant.{cu}", "정의되지 않은 재화")
        if r.get("when") == "cycle_first_success" and not v3:
            v.err(f"{path}.when", "cycle_first_success는 growth-pack/3에서만 씁니다")
        if "limit" in r:
            lp = f"{path}.limit"
            if v.obj(r["limit"], lp):
                v.known(r["limit"], {"period", "count", "scope", "per", *v3keys("cap")}, lp)
                if "cap" in r["limit"]:
                    _check_cap(r, f"{lp}.cap", periods, v)
                if r["limit"].get("per", "grant") not in ("grant", "clear"):
                    v.err(f"{lp}.per", "grant(지급할 때 센다) 또는 clear(완수할 때 센다 — 확률 전리품이 빗나가도 한 번)")
                if r["limit"].get("period") not in periods:
                    v.err(f"{lp}.period", f"{', '.join(periods)} 중 하나여야 합니다")
                if r["limit"].get("scope", "account") not in LIMIT_SCOPES:
                    v.err(f"{lp}.scope", f"{', '.join(LIMIT_SCOPES)} 중 하나여야 합니다")
                if isinstance(r["limit"].get("count"), bool) or not isinstance(r["limit"].get("count"), int) or r["limit"]["count"] < 1:
                    v.err(f"{lp}.count", "1 이상의 정수여야 합니다")
                if not p.get("calendar"):
                    v.err(lp, "주기 제한에는 calendar(회차→일·주) 정의가 필요합니다")
        if r.get("content") not in contents:
            v.err(f"{path}.content", f"정의되지 않은 콘텐츠: {r.get('content')}")
        if r.get("when") not in RULE_WHEN:
            v.err(f"{path}.when", f"{', '.join(RULE_WHEN)} 중 하나여야 합니다")
        if "grant" in r:
            grant(r["grant"], f"{path}.grant")
        if "sequence" in r:
            if r.get("when") != "success" or not isinstance(r["sequence"], list):
                v.err(f"{path}.sequence", "when=success에서 목록으로만 씁니다")
            else:
                for i, g in enumerate(r["sequence"]):
                    grant(g, f"{path}.sequence[{i}]")
            grant(r.get("then", {}), f"{path}.then")
        for i, it in enumerate(r.get("items", [])):
            if it not in items:
                v.err(f"{path}.items[{i}]", f"정의되지 않은 아이템: {it}")
        for i, pl in enumerate(r.get("plans", [])):
            if pl not in plans:
                v.err(f"{path}.plans[{i}]", f"정의되지 않은 보상안: {pl}")
        if r.get("when") != "success_count_after":
            for k in ("after", "at_count"):
                if k in r:
                    v.err(f"{path}.{k}", "when=success_count_after에서만 씁니다(다른 지급 시점에서는 무시되므로 거절)")
        if r.get("when") == "success_count_after":
            conds(r.get("after", []), f"{path}.after")
            if isinstance(r.get("at_count"), bool) or not isinstance(r.get("at_count"), int) or r["at_count"] < 1:
                v.err(f"{path}.at_count", "1 이상의 정수여야 합니다")
    for cid, c in p.get("claims", {}).items():
        path = f"claims.{cid}"
        if not v.obj(c, path):
            continue
        v.known(c, {"name", "limit", "requires", "grant", "note",
                    *v2keys("gear", "choose", "period", "scope", "option", "basis"), *v3keys("site", "mission", "bound", "pick", "buff", "valid")}, path)
        if "bound" in c:
            _check_bound(c["bound"], path, p, v)
        lims = CLAIM_LIMITS if v3 else CLAIM_LIMITS[:3] if v2 else ("account_once",)
        if c.get("limit") not in lims:
            v.err(f"{path}.limit", f"{', '.join(lims)}만 지원합니다")
        if c.get("limit") == "period":
            if c.get("period") not in periods:
                v.err(f"{path}.period", f"{', '.join(periods)} 중 하나여야 합니다")
            if c.get("scope", "account") not in LIMIT_SCOPES:
                v.err(f"{path}.scope", f"{', '.join(LIMIT_SCOPES)} 중 하나여야 합니다")
            if not p.get("calendar"):
                v.err(path, "주기 수령에는 calendar 정의가 필요합니다")
        if "mission" in c:
            _check_mission(c, f"{path}.mission", contents, v)
        conds(c.get("requires", []), f"{path}.requires")
        grant(c.get("grant", {}), f"{path}.grant")
        if "choose" in c:
            if not isinstance(c["choose"], list) or len(c["choose"]) < 2:
                v.err(f"{path}.choose", "선택 수령은 지급 묶음 2개 이상의 목록이어야 합니다")
            else:
                for i, g in enumerate(c["choose"]):
                    grant(g, f"{path}.choose[{i}]")
        for i, gid in enumerate(c.get("gear", [])):
            if gid not in gear:
                v.err(f"{path}.gear[{i}]", f"정의되지 않은 장비: {gid}")
    for iid, inv in invs.items():
        path = f"investments.{iid}"
        if not v.obj(inv, path):
            continue
        v.known(inv, {"name", "scope", "requires", "cost", "effects", "note",
                      *v2keys("makes_gear", "consumes_gear", "chance", "basis"),
                      *v3keys("actor", "teaches", "party", "mod", "slot", "grants_on", "design",
                              "axis", "effect_text", "metric", "equip_effects", "category", "growth_system",
                              "growth_target", "growth_stage")}, path)
        for i, e in enumerate(inv.get("equip_effects") or []):
            ep = f"{path}.equip_effects[{i}]"
            if not (inv.get("mod") or inv.get("slot")):
                v.err(ep, "장착 효과는 선택 개조(mod)나 공용 슬롯(slot) 성장에만 둘 수 있습니다")
            if "stat" in e:
                if e["stat"] not in p.get("stats", {}) or not isinstance(e.get("value"), (int, float)):
                    v.err(ep, "stat은 정의된 능력치, value는 숫자여야 합니다")
            elif "minutes" in e:
                if not isinstance(e["minutes"], (int, float)) or e["minutes"] >= 0:
                    v.err(ep, "minutes는 음수(성공 시간 단축 분)여야 합니다")
                if e.get("region") is not None and e["region"] not in p.get("regions", {}):
                    v.err(ep, f"정의되지 않은 지역: {e['region']}")
            else:
                v.err(ep, "stat+value 또는 minutes(+region) 중 하나가 필요합니다")
        if inv.get("scope") not in SCOPES:
            v.err(f"{path}.scope", "account 또는 character")
        if "party" in inv:
            # 동료 투자: 그 액터가 조작자이거나 동료로 배정됐을 때 투자 가능(액션 습득 전용)
            if inv["party"] is not True:
                v.err(f"{path}.party", "true만 허용(동료로 배정된 액터도 투자 대상)")
            if not inv.get("actor") or inv.get("scope") != "character":
                v.err(f"{path}.party", "동료 투자는 actor가 지정된 character 범위 투자여야 합니다")
            if inv.get("effects") or "makes_gear" in inv or "consumes_gear" in inv or "chance" in inv:
                v.err(f"{path}.party", "동료 투자는 액션 습득(teaches)만 지원합니다(효과·장비·확률 불가)")
        for k in ("makes_gear", "consumes_gear"):
            if k in inv:
                if inv[k] not in gear:
                    v.err(f"{path}.{k}", f"정의되지 않은 장비: {inv[k]}")
                if inv.get("scope") != "character":
                    v.err(f"{path}.scope", "장비를 만들거나 쓰는 투자는 character 범위여야 합니다")
        if "consumes_gear" in inv and {"type": "gear", "gear": inv["consumes_gear"]} not in inv.get("requires", []):
            v.err(f"{path}.requires", f"재료 장비 {inv['consumes_gear']} 보유 조건(type=gear)을 명시해야 합니다")
        if "chance" in inv:
            ch = inv["chance"]
            if v.obj(ch, f"{path}.chance"):
                v.known(ch, {"rate", "pity_step", "boost", "option", "fail", "chain", "after_fail"}, f"{path}.chance")
                if "after_fail" in ch:
                    af = ch["after_fail"]
                    if not isinstance(af, list) or not af:
                        v.err(f"{path}.chance.after_fail", "연속 실패 뒤 성공 확률 1개 이상의 목록이어야 합니다")
                    for x in af if isinstance(af, list) else []:
                        v.prob(x, f"{path}.chance.after_fail")
                if ch.get("fail") not in (None, "keep", "down", "reset"):
                    v.err(f"{path}.chance.fail", "keep·down·reset 중 하나")
                for k in ch.get("chain") or []:
                    if k not in p.get("investments", {}):
                        v.err(f"{path}.chance.chain", f"없는 투자: {k}")
                v.prob(ch.get("rate"), f"{path}.chance.rate")
                if "pity_step" in ch:
                    v.prob(ch["pity_step"], f"{path}.chance.pity_step")
                b = ch.get("boost")
                if b is not None and v.obj(b, f"{path}.chance.boost"):
                    if b.get("currency") not in cur:
                        v.err(f"{path}.chance.boost.currency", "정의되지 않은 재화")
                    v.prob(b.get("bonus"), f"{path}.chance.boost.bonus")
                if not any(n > 0 for n in inv.get("cost", {}).values() if isinstance(n, int)):
                    v.err(f"{path}.cost", "확률 투자는 시도마다 비용이 있어야 합니다(무한 재시도 방지)")
        conds(inv.get("requires", []), f"{path}.requires")
        grant(inv.get("cost", {}), f"{path}.cost")
        for c in inv.get("cost", {}):
            if c in cur and cur[c].get("spendable", True) is False:
                v.err(f"{path}.cost.{c}", "지출할 수 없는 재화")
        for i, e in enumerate(inv.get("effects", [])):
            ep = f"{path}.effects[{i}]"
            if "gear" in e and e["gear"] not in gear:
                v.err(f"{ep}.gear", f"정의되지 않은 장비: {e['gear']}")
            if not v2 and "gear" in e:
                v.err(f"{ep}.gear", "growth-pack/2에서만 씁니다")
            if e.get("stat") not in stats:
                v.err(f"{ep}.stat", "정의되지 않은 능력치")
            elif e.get("line") not in stats[e["stat"]]["lines"]:
                v.err(f"{ep}.line", "정의되지 않은 계통")
            if isinstance(e.get("value"), bool) or not isinstance(e.get("value"), int):
                v.err(f"{ep}.value", "정수여야 합니다")
    for gid, g in p["goals"].items():
        path = f"goals.{gid}"
        if not v.obj(g, path):
            continue
        v.known(g, {"stage", "name", "population", "scope", "required_investments", "target", "deadline", "note",
                    *v2keys("compare_key", "basis"), *v3keys("actor", "cycle", "purpose", "group", "groups", "design_target",
                                                                 "diagnostics", "roadmap_stage", "axis", "need",
                                                                 "delay_max", "stock_min", "stock_max")}, path)
        if g.get("population") != "all":
            v.err(f"{path}.population", "all(배정된 전체 시작 인원)만 지원합니다")
        if g.get("scope") not in SCOPES:
            v.err(f"{path}.scope", "account 또는 character")
        req = g.get("required_investments")
        if not isinstance(req, list) or (not req and not v3):
            v.err(f"{path}.required_investments", "투자 ID 목록이어야 합니다")
        else:
            for i, iid in enumerate(req):
                if iid not in invs:
                    v.err(f"{path}.required_investments[{i}]", f"정의되지 않은 투자: {iid}")
        t = g.get("target", {})
        if v3 and t.get("type") in ("milestone", "conditions", "build"):
            pass                                   # campaign_pack.validate_v3에서 검사
        elif v2 and t.get("type") == "gear_tier":
            v.known(t, {"type", "slot", "min"}, f"{path}.target")
            if t.get("slot") not in slots:
                v.err(f"{path}.target.slot", "정의되지 않은 부위")
            if g.get("scope") != "character":
                v.err(f"{path}.scope", "장비 단계 목표는 character 범위여야 합니다")
        elif t.get("stat") not in stats:
            v.err(f"{path}.target.stat", "정의되지 않은 능력치")
        else:
            for i, ln in enumerate(t.get("lines", [])):
                if ln not in stats[t["stat"]]["lines"]:
                    v.err(f"{path}.target.lines[{i}]", "정의되지 않은 계통")
        v.nonneg_int(t.get("min"), f"{path}.target.min")
        d = g.get("deadline", {})
        if d.get("unit") == "cycle_minutes" and not (v3 and "cycle" in g):
            v.err(f"{path}.deadline.unit", "cycle_minutes는 growth-pack/3에서 cycle이 있는 목표에만 씁니다")
        if d.get("unit") not in DEADLINE_UNITS:
            v.err(f"{path}.deadline.unit", f"{', '.join(DEADLINE_UNITS)} 중 하나여야 합니다")
        v.pos_num(d.get("value"), f"{path}.deadline.value")
    for pid, prof in p["profiles"].items():
        for cid in contents:
            if cid not in prof.get("success", {}):
                v.err(f"profiles.{pid}.success.{cid}", "콘텐츠 성공률이 없습니다")
        for cid, r in prof.get("success", {}).items():
            if cid not in contents:
                v.err(f"profiles.{pid}.success.{cid}", "정의되지 않은 콘텐츠")
            v.prob(r, f"profiles.{pid}.success.{cid}")
    for cid, c in p["cohorts"].items():
        if c.get("profile") not in p["profiles"]:
            v.err(f"cohorts.{cid}.profile", "정의되지 않은 프로필")
        v.pos_num(c.get("session_minutes"), f"cohorts.{cid}.session_minutes")
    cb = p["combat"]
    for k in ("min_rate", "max_rate"):
        v.prob(cb.get(k), f"combat.{k}")
    if not isinstance(cb.get("stat_bonus_per_point"), (int, float)) or cb["stat_bonus_per_point"] < 0:
        v.err("combat.stat_bonus_per_point", "0 이상의 수여야 합니다")
    v.nonneg_int(p["observation"].get("max_sessions"), "observation.max_sessions")
    if "min_minutes" in p["observation"]:
        v.pos_num(p["observation"]["min_minutes"], "observation.min_minutes")
    if v2:
        _validate_v2(p, v)
        for i, pg in enumerate(p["policies"].get("claim_pages") or []):
            if isinstance(pg, dict) and isinstance(pg.get("done"), list):
                conds(pg["done"], f"policies.claim_pages[{i}].done")
    if v3:
        from .campaign_pack import validate_v3
        validate_v3(p, v, conds)
    pol = p["policies"]
    for name, lst in pol.get("investment_priority", {}).items():
        for i, iid in enumerate(lst):
            if iid not in invs:
                v.err(f"policies.investment_priority.{name}[{i}]", f"정의되지 않은 투자: {iid}")
        missing = [i for i in invs if i not in lst]
        if missing:
            v.err(f"policies.investment_priority.{name}", f"모든 투자를 포함해야 합니다(빠짐: {', '.join(missing)})")
    d = pol.get("defaults", {})
    if d.get("plan") not in plans:
        v.err("policies.defaults.plan", "정의되지 않은 보상안")
    if d.get("priority") not in pol.get("investment_priority", {}):
        v.err("policies.defaults.priority", "정의되지 않은 우선순위")
    if d.get("timing") not in TIMINGS:
        v.err("policies.defaults.timing", f"{', '.join(TIMINGS)} 중 하나여야 합니다")
    for i, a in enumerate(p.get("validation", {}).get("allow_unsupplied", [])):
        if not isinstance(a, dict) or a.get("currency") not in cur:
            v.err(f"validation.allow_unsupplied[{i}].currency", "정의된 재화 ID여야 합니다")
    for i, gid in enumerate(p.get("validation", {}).get("allow_unreachable_goals", [])):
        if gid not in p["goals"]:
            v.err(f"validation.allow_unreachable_goals[{i}]", "정의된 목표 ID여야 합니다")
    st = pol.get("invest_stops")            # 48차: 행동 목표 단계 밖(플레이어가 투자하지 않는 단계)
    if st is not None and (not isinstance(st, list) or any(i not in invs for i in st)):
        v.err("policies.invest_stops", "정의된 투자 ID 목록이어야 합니다")
    # 47차: 초기 보유·변환
    for cu, n in (p.get("start_stock") or {}).items():
        if cu not in p["currencies"]:
            v.err(f"start_stock.{cu}", "정의되지 않은 재화")
        elif isinstance(n, bool) or not isinstance(n, int) or n < 0:
            v.err(f"start_stock.{cu}", "0 이상의 정수")
    for ck, c in (p.get("conversions") or {}).items():
        path = f"conversions.{ck}"
        if not v.obj(c, path):
            continue
        v.known(c, {"name", "kind", "trigger", "inputs", "outputs", "draws", "rolls", "limit", "requires", "status",
                    "enabled", "basis", "note", "pay", "first", "valid"}, path)
        if c.get("pay") not in (None, "free"):
            v.err(f"{path}.pay", "free(거래소 전용: 일반 재화만)만 적을 수 있습니다")
        if not c.get("inputs"):
            v.err(f"{path}.inputs", "입력이 없는 변환은 무한 지급이 된다")
        for side in ("inputs", "outputs"):
            for cu, n in (c.get(side) or {}).items():
                if cu not in p["currencies"]:
                    v.err(f"{path}.{side}.{cu}", "정의되지 않은 재화")
                elif isinstance(n, bool) or not isinstance(n, int) or n <= 0:
                    v.err(f"{path}.{side}.{cu}", "1 이상의 정수")
        for i, d in enumerate(c.get("draws") or []):
            v.prob(d.get("p"), f"{path}.draws[{i}].p")
            for cu in (d.get("grant") or {}):
                if cu not in p["currencies"]:
                    v.err(f"{path}.draws[{i}].grant.{cu}", "정의되지 않은 재화")
        if c.get("trigger", "need") not in ("need", "always", "off"):
            v.err(f"{path}.trigger", "need / always / off")
        lim = c.get("limit")
        if lim is not None and (not isinstance(lim, dict) or not isinstance(lim.get("count"), int) or lim["count"] < 1
                                or lim.get("period") not in (*periods, "none")):
            v.err(f"{path}.limit", "{count: 1 이상 정수, period: day/week/none}")
    if v.errors:
        raise PackError("팩 검증 실패:\n  " + "\n  ".join(v.errors))
    errors, _warnings = supply_check(p)
    if errors:
        raise PackError("팩 검증 실패(해금·공급 도달성):\n  " + "\n  ".join(errors))


def _check_bound(x, path, p, v):
    """51차 귀속 비율: 지급하는 일반 재화 가운데 귀속분(%)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 <= x <= 100:
        v.err(f"{path}.bound", "귀속 비율은 0~100(%)입니다")
    if not p.get("wallets"):
        v.err(f"{path}.bound", "귀속 비율에는 지갑(wallets) 정의가 필요합니다")


def _check_cap(r, path, periods, v):
    """51차 묶음 한도: 여러 규칙이 함께 쓰는 기간 상한(지급 수량으로 센다)."""
    cap = r["limit"]["cap"]
    if not v.obj(cap, path):
        return
    v.known(cap, {"group", "count", "period", "scope", "unit"}, path)
    if cap.get("unit", "grant") not in ("grant", "clear") or (cap.get("unit") == "clear" and r["limit"].get("per") != "clear"):
        v.err(f"{path}.unit", "grant(지급 수량으로 센다) 또는 clear(완수 1회로 센다 — 한도도 per=clear여야 한다)")
    if not isinstance(cap.get("group"), str) or not cap["group"]:
        v.err(f"{path}.group", "묶음 이름이 필요합니다")
    if isinstance(cap.get("count"), bool) or not isinstance(cap.get("count"), int) or cap["count"] < 1:
        v.err(f"{path}.count", "1 이상의 정수여야 합니다")
    if cap.get("period") not in periods:
        v.err(f"{path}.period", f"{', '.join(periods)} 중 하나여야 합니다")
    if cap.get("scope", "account") not in LIMIT_SCOPES:
        v.err(f"{path}.scope", f"{', '.join(LIMIT_SCOPES)} 중 하나여야 합니다")
    if r.get("draws") or r.get("sequence"):
        v.err(path, "묶음 한도는 수량이 정해진 지급(grant)에만 둡니다")


def _check_mission(c, path, contents, v):
    """49차 기간 미션: {contents: 세는 콘텐츠, count: 성공 횟수, prev: {any·none: 바로 앞 기간 성공 이력}, of: 50차 횟수를 세는 기간}.
    of = now 이번 기간(기본) · prev 바로 앞 기간(지난 기간의 실적으로 이번 기간에 받는다)."""
    m = c["mission"]
    if not v.obj(m, path):
        return
    v.known(m, {"contents", "count", "prev", "of"}, path)
    if m.get("of", "now") not in ("now", "prev"):
        v.err(f"{path}.of", "now(이번 기간)·prev(바로 앞 기간) 중 하나")
    if c.get("limit") != "period":
        v.err(path, "기간 미션은 한도가 「기간」(period)인 수령에만 둘 수 있습니다")
    if isinstance(m.get("count"), bool) or not isinstance(m.get("count"), int) or m["count"] < 1:
        v.err(f"{path}.count", "1 이상의 정수여야 합니다")
    prev = m.get("prev", {})
    lists = [("contents", m.get("contents"))]
    if v.obj(prev, f"{path}.prev"):
        v.known(prev, {"any", "none"}, f"{path}.prev")
        lists += [(f"prev.{k}", x) for k, x in prev.items()]
    for f, xs in lists:
        if not isinstance(xs, list) or not xs:
            v.err(f"{path}.{f}", "콘텐츠 1개 이상의 목록이어야 합니다")
            continue
        for x in xs:
            if x not in contents:
                v.err(f"{path}.{f}", f"정의되지 않은 콘텐츠: {x}")


def _level_conditions(p):
    """level 조건 (경로, 조건) 목록(콘텐츠 해금·투자·수령·이정표·회차 완료, OR 안쪽 포함)."""
    out = []

    def walk(cs, path):
        for i, c in enumerate(cs or []):
            if isinstance(c, dict):
                if c.get("type") == "level":
                    out.append((f"{path}[{i}]", c))
                walk(c.get("of"), f"{path}[{i}].of")
    for k, d in (("contents", "unlock"), ("investments", "requires"), ("claims", "requires")):
        for i, x in (p.get(k) or {}).items():
            if isinstance(x, dict):
                walk(x.get(d), f"{k}.{i}.{d}")
    for m in p.get("milestones") or []:
        if isinstance(m, dict):
            walk(m.get("when"), f"milestones.{m.get('id')}.when")
    walk((p.get("campaign") or {}).get("complete_when"), "campaign.complete_when")
    return out


def _validate_v2(p, v):
    cur, stats = p["currencies"], p["stats"]
    lv = p.get("levels")
    if lv is not None and v.obj(lv, "levels"):
        if lv.get("currency") not in cur:
            v.err("levels.currency", "정의되지 않은 재화")
        th = lv.get("thresholds")
        if not isinstance(th, list) or any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in th) \
                or th != sorted(set(th)):
            v.err("levels.thresholds", "증가하는 양의 정수 목록이어야 합니다")
        elif isinstance(lv.get("base", 1), bool) or not isinstance(lv.get("base", 1), int) or lv.get("base", 1) < 1:
            v.err("levels.base", "시작 레벨은 1 이상의 정수")
        else:
            top = lv.get("base", 1) + len(th)
            for path, c in _level_conditions(p):
                if isinstance(c.get("min"), int) and c["min"] > top:
                    v.err(path, f"레벨 표에 없는 레벨입니다: {c['min']}(최고 {top})")
    slots = p.get("slots", {})
    for sid, s in slots.items():
        if not isinstance(s, dict) or not isinstance(s.get("name"), str):
            v.err(f"slots.{sid}.name", "문자열이어야 합니다")
    for gid, g in p.get("gear", {}).items():
        path = f"gear.{gid}"
        if not v.obj(g, path):
            continue
        v.known(g, {"name", "slot", "ilvl", "tier", "effects", "note", "basis"}, path)
        if g.get("slot") not in slots:
            v.err(f"{path}.slot", "정의되지 않은 부위")
        v.nonneg_int(g.get("ilvl"), f"{path}.ilvl")
        v.nonneg_int(g.get("tier"), f"{path}.tier")
        for i, e in enumerate(g.get("effects", [])):
            if e.get("stat") not in stats or e.get("line") not in stats.get(e.get("stat"), {}).get("lines", {}):
                v.err(f"{path}.effects[{i}]", "정의되지 않은 능력치·계통")
    chars = p.get("characters", {})
    for cid, c in chars.items():
        if not isinstance(c, dict) or not isinstance(c.get("name"), str):
            v.err(f"characters.{cid}.name", "문자열이어야 합니다")
        elif c.get("share_group") is not None and not isinstance(c["share_group"], str):
            v.err(f"characters.{cid}.share_group", "문자열이어야 합니다")
    for i, e in enumerate(p["policies"].get("character_schedule", [])):
        if not isinstance(e, dict) or e.get("character") not in (chars or p.get("actors", {})):
            v.err(f"policies.character_schedule[{i}].character", "정의되지 않은 캐릭터")
        elif isinstance(e.get("session"), bool) or not isinstance(e.get("session"), int) or e["session"] < 1:
            v.err(f"policies.character_schedule[{i}].session", "1 이상의 정수여야 합니다")
    cal = p.get("calendar")
    if cal is not None:
        for k in ("sessions_per_day", "days_per_week"):
            if isinstance(cal.get(k), bool) or not isinstance(cal.get(k), int) or cal[k] < 1:
                v.err(f"calendar.{k}", "1 이상의 정수여야 합니다")
    for k, x in p["policies"]["defaults"].get("options", {}).items():
        if not isinstance(x, bool):
            v.err(f"policies.defaults.options.{k}", "true/false여야 합니다")
    from .economy_rules import check_rules
    check_rules(p, v)


# ---------------------------------------------------------------- 해금·공급 도달성

def _clearable(pack, c):
    return any(prof["success"].get(c, 0) > 0 for prof in pack["profiles"].values())


def reachability(pack, plan, carryover=None, options=None):
    """보상안 plan에서 도달 가능한 콘텐츠·재화·아이템·투자를 고정점으로 계산한다.

    반복 지급(성공마다)·주기 수령은 무한 공급, 최초·조건부 1회·일회 수령·이월은 유한 공급으로 본다(지출 경쟁은
    무시). 옵션(option)이 꺼진 규칙·수령은 공급처가 아니다. 주기 제한은 공급을 끊지 않으므로 무시한다.
    """
    opts = options_of(pack) if options is None else set(options)
    on = lambda x: "option" not in x or x["option"] in opts
    contents = pack["contents"]
    rules = {rid: r for rid, r in pack["reward_rules"].items() if ("plans" not in r or plan in r["plans"]) and on(r)}
    claims = {cid: c for cid, c in pack.get("claims", {}).items() if on(c)}
    invs = pack["investments"]
    carry = Counter(carryover if carryover is not None else (pack.get("start_stock") or {}))
    st = {"contents": set(), "inf": set(), "fin": Counter(), "items": set(), "invs": set(), "used": set(),
          "providers": defaultdict(list), "gear": set(), "milestones": set(), "actors": set(), "learned": set(),
          "claims": set(), "cycle": 1}
    gear = pack.get("gear", {})
    actions = pack.get("actions", {})
    camp = pack.get("campaign") or {}

    def have(cur, n, earned=False):
        return cur in st["inf"] or st["fin"][cur] + (0 if earned else carry[cur]) >= n

    def sat(c):
        t = c["type"]
        if t == "cleared":
            return c["content"] in st["contents"]
        if t == "earned":
            return have(c["currency"], c["min"], earned=True)
        if t == "balance":
            return have(c["currency"], c["min"])
        if t == "item":
            return c["item"] in st["items"]
        if t == "level":
            return have(pack["levels"]["currency"], level_need(pack, c["min"]), earned=True)
        if t == "any":
            return any(sat(x) for x in c["of"])
        if t == "gear":
            return c["gear"] in st["gear"]
        if t == "item_level":
            return any(gear[g]["slot"] == c["slot"] and gear[g]["ilvl"] >= c["min"] for g in st["gear"])
        if t == "milestone":
            return c["milestone"] in st["milestones"]
        if t == "cycle":
            return st["cycle"] >= c["min"]
        if t == "cycle_at_most":
            return True                        # 도달성: 이른 회차에서 열린다고 본다
        if t == "actor_unlocked":
            return c["actor"] in st["actors"]
        if t in ("learned", "equipped_action"):
            return c["action"] in st["learned"]
        if t == "learned_count":
            return True                        # 액터별 수는 도달성 검사에서 세지 않는다(습득 투자 도달성으로 검사)
        if t == "claimed":
            return c["claim"] in st["claims"]
        if t == "companion_assigned":
            return len(st["actors"]) >= 2
        if t == "cleared_in_cycle":
            return c["content"] in st["contents"]
        if t == "play_minutes":
            return True                        # 도달성: 시간은 흐른다
        return c["investment"] in st["invs"]          # invested, mod_equipped

    def rule_active(r):
        return r["content"] in st["contents"] and (
            r["when"] != "success_count_after" or all(sat(x) for x in r.get("after", [])))

    changed = True
    while changed:
        changed = False
        for m in pack.get("milestones", []):
            if m["id"] not in st["milestones"] and all(sat(x) for x in m.get("when", [])):
                st["milestones"].add(m["id"])
                changed = True
        if camp and st["cycle"] < camp.get("max_cycles", 1) and all(sat(x) for x in camp.get("complete_when", [])):
            st["cycle"] = camp["max_cycles"]   # 완료 조건이 도달 가능하면 모든 회차에 도달 가능
            changed = True
        for a, ad in pack.get("actors", {}).items():
            if a not in st["actors"] and (ad.get("start_choice") or all(sat(x) for x in ad.get("unlock", []))):
                st["actors"].add(a)
                st["learned"].update(x for x, xd in actions.items() if xd["actor"] == a and xd.get("initial"))
                changed = True
        for c, d in contents.items():
            if c not in st["contents"] and _clearable(pack, c) and all(sat(x) for x in d.get("unlock", [])):
                st["contents"].add(c)
                changed = True
        for rid, r in rules.items():
            # 재화와 아이템에 같은 지급 조건을 적용한다: 콘텐츠 도달 + (success_count_after면) after 조건 충족.
            # 성공 횟수(at_count)는 콘텐츠가 반복 가능(성공률 > 0)하므로 도달 가능하다.
            if not rule_active(r):
                continue
            if r["when"] == "success":
                rep = r.get("then", {}) if "sequence" in r else r.get("grant", {})
                for cur, n in rep.items():
                    if n > 0 and cur not in st["inf"]:
                        st["inf"].add(cur)
                        st["providers"][cur].append(rid)
                        changed = True
                once = [g for g in r.get("sequence", [])]
            else:
                once = [r.get("grant", {})]
            if once and rid not in st["used"]:
                st["used"].add(rid)
                for g in once:
                    for cur, n in g.items():
                        if n > 0:
                            st["fin"][cur] += n
                            st["providers"][cur].append(rid)
                changed = True
            for it in r.get("items", []):
                if it not in st["items"]:
                    st["items"].add(it)
                    changed = True
        for cid, c in claims.items():
            site = c.get("site") or {}
            mis = c.get("mission") or {}
            if not all(any(x in st["contents"] for x in xs) for xs in (mis.get("contents"), (mis.get("prev") or {}).get("any")) if xs):
                continue                               # 49차 기간 미션: 세는 콘텐츠·부여 기준 콘텐츠에 닿아야 받을 수 있다
            if cid not in st["used"] and all(sat(x) for x in c.get("requires", [])) \
                    and all(x in st["contents"] for x in site.get("earn_on", [])):
                st["used"].add(cid)
                st["claims"].add(cid)
                grants = [c.get("grant", {})] + list(c.get("choose", []))
                for g in grants:
                    for cur, n in g.items():
                        if n <= 0:
                            continue
                        if c.get("limit") in ("period", "cycle"):
                            st["inf"].add(cur)
                        elif "choose" not in c:
                            st["fin"][cur] += n
                        st["providers"][cur].append(cid)
                st["gear"].update(c.get("gear", []))
                changed = True
        for rid, r in rules.items():                   # 47차: 확률 결과표도 공급(반복이면 반복 공급)
            if not r.get("draws") or not rule_active(r):
                continue
            for d in r["draws"]:
                for cur, n in (d.get("grant") or {}).items():
                    if n > 0 and float(d.get("p") or 0) > 0 and cur not in st["inf"]:
                        if r["when"] == "success":
                            st["inf"].add(cur)
                        elif rid + "|draw" not in st["used"]:
                            st["fin"][cur] += n
                        st["providers"][cur].append(rid)
                        changed = True
                st["used"].add(rid + "|draw")
        for ck, c in (pack.get("conversions") or {}).items():   # 47차: 교환·제작·분해·개봉
            if c.get("trigger") == "off" or ck in st["used"]:
                continue
            if not all(sat(x) for x in c.get("requires", [])) or not all(have(cur, n) for cur, n in c["inputs"].items()):
                continue
            st["used"].add(ck)
            rep = all(cur in st["inf"] for cur in c["inputs"])
            outs = Counter(c.get("outputs") or {})
            for d in c.get("draws") or []:
                if float(d.get("p") or 0) > 0:
                    outs.update(d.get("grant") or {})
            for cur, n in outs.items():
                if n <= 0:
                    continue
                if rep:
                    st["inf"].add(cur)
                else:
                    st["fin"][cur] += n
                st["providers"][cur].append(ck)
            changed = True
        for iid, inv in invs.items():
            if iid in st["invs"]:
                continue
            if inv.get("actor") and inv["actor"] not in st["actors"]:
                continue
            if all(sat(x) for x in inv.get("requires", [])) and all(have(cur, n) for cur, n in inv.get("cost", {}).items()):
                st["invs"].add(iid)
                st["learned"].update(inv.get("teaches", []))
                for cg in inv.get("grants_on", []):
                    # 투자 뒤 조건부 지급(회차마다 1회): 정해진 활동에 도달하면 회차마다 다시 생기므로 반복 공급으로 본다
                    if all(x in st["contents"] for x in cg.get("contents", [])):
                        for cur, n in cg.get("grant", {}).items():
                            if n > 0 and cur not in st["inf"]:
                                st["inf"].add(cur)
                                st["providers"][cur].append(f"{iid}@grant")
                if inv.get("makes_gear"):
                    st["gear"].add(inv["makes_gear"])
                changed = True
    st["carry"] = carry
    return st


def _cycle_from(pack, start, unreachable):
    """해금 조건의 cleared 관계에서 start가 속한 순환 경로를 찾는다."""
    contents = pack["contents"]

    def deps(c):
        return [x["content"] for x in contents[c].get("unlock", []) if x["type"] == "cleared" and x["content"] in unreachable]

    stack, onpath = [(start, iter(deps(start)))], [start]
    while stack:
        node, it = stack[-1]
        nxt = next(it, None)
        if nxt is None:
            stack.pop()
            onpath.pop()
            continue
        if nxt in onpath:
            return onpath[onpath.index(nxt):] + [nxt]
        if len(onpath) < len(contents) + 1:
            stack.append((nxt, iter(deps(nxt))))
            onpath.append(nxt)
    return None


def _sat_v3(c, st):
    t = c["type"]
    return {"milestone": lambda: c["milestone"] in st["milestones"], "cycle": lambda: st["cycle"] >= c["min"],
            "cycle_at_most": lambda: True,
            "actor_unlocked": lambda: c["actor"] in st["actors"], "learned": lambda: c["action"] in st["learned"],
            "equipped_action": lambda: c["action"] in st["learned"], "claimed": lambda: c["claim"] in st["claims"],
            "companion_assigned": lambda: len(st["actors"]) >= 2,
            "mod_equipped": lambda: c["investment"] in st["invs"],
            "cleared_in_cycle": lambda: c["content"] in st["contents"]}[t]()


def best_value(pack, invs, target, scope="character"):
    """도달 가능한 투자 집합으로 얻는 목표 수치 최댓값. 장비 효과는 부위마다 가장 센 장비 하나만 센다(교체)."""
    gear = pack.get("gear", {})
    if target.get("type") in ("milestone", "conditions", "build"):
        return target.get("min", 1)            # 조건형 목표: 도달성은 campaign_pack에서 조건으로 검사
    if target.get("type") == "gear_tier":
        made = {pack["investments"][x].get("makes_gear") for x in invs}
        return max([gear[g]["tier"] for g in made if g and gear[g]["slot"] == target["slot"]], default=0)
    match = lambda e: e["stat"] == target["stat"] and (not target.get("lines") or e["line"] in target["lines"])
    tot, per_gear = 0, Counter()
    for x in invs:
        inv = pack["investments"][x]
        if scope == "account" and inv["scope"] != "account":
            continue
        for e in inv.get("effects", []):
            if match(e) and e["value"] > 0:
                if "gear" in e:
                    per_gear[e["gear"]] += e["value"]
                else:
                    tot += e["value"]
        g = inv.get("makes_gear")
        if g:
            per_gear[g] += sum(e["value"] for e in gear[g].get("effects", []) if match(e) and e["value"] > 0)
    by_slot = defaultdict(int)
    for g, val in per_gear.items():
        by_slot[gear[g]["slot"]] = max(by_slot[gear[g]["slot"]], val)
    return tot + sum(by_slot.values())


def supply_check(pack, plans=None, carryover=None):
    """필수 목표의 선행 조건과 보상안별 공급처 도달성. (오류, 경고) 목록.

    의도적 공급 부족(validation.allow_unsupplied)에 해당하는 문제만 있는 경우는 경고로 내린다.
    """
    allowed = {a["currency"]: a.get("reason", "") for a in pack.get("validation", {}).get("allow_unsupplied", [])}
    allowed_goals = set(pack.get("validation", {}).get("allow_unreachable_goals", []))
    plans = plans or list(pack["reward_plans"])
    msgs = defaultdict(list)          # (심각도, 문구) -> [보상안]
    cur_name = lambda c: f"{c}({pack['currencies'][c]['name']})"
    for plan in plans:
        st = reachability(pack, plan, carryover)
        unreachable = [c for c in pack["contents"] if c not in st["contents"]]
        check_reach_ilvl = lambda c: any(pack["gear"][g]["slot"] == c["slot"] and pack["gear"][g]["ilvl"] >= c["min"]
                                         for g in st["gear"])

        def missing_for_cond(cond, seen):
            """조건이 안 되는 이유: (설명, 빠진 재화 집합)."""
            t = cond["type"]
            if t == "cleared":
                c = cond["content"]
                if c in st["contents"]:
                    return None, set()
                return content_reason(c, seen)
            if t in ("earned", "balance"):
                cu = cond["currency"]
                if cu in st["inf"]:
                    return None, set()
                return (f"재화 {cur_name(cu)} 공급처 없음" if not st["fin"][cu] and not st["carry"][cu]
                        else f"재화 {cur_name(cu)} 공급 총량 부족({st['fin'][cu] + st['carry'][cu]} < {cond['min']})"), {cu}
            if t == "level":
                cu = pack["levels"]["currency"]
                n = level_need(pack, cond["min"])
                if cu in st["inf"] or st["fin"][cu] >= n:
                    return None, set()
                return f"{describe(cond, pack)} ← 재화 {cur_name(cu)} 누적 공급 부족({st['fin'][cu]} < {n})", {cu}
            if t == "any":
                reasons, miss_all = [], set()
                for x in cond["of"]:
                    why, miss = missing_for_cond(x, seen)
                    if why is None:
                        return None, set()
                    reasons.append(why)
                    miss_all |= miss
                return "대체 경로 모두 막힘: " + " / ".join(reasons), miss_all
            if t == "gear":
                if cond["gear"] in st["gear"]:
                    return None, set()
                return f"장비 {cond['gear']} 획득처(제작 투자·수령) 도달 불가", set()
            if t == "item_level":
                if check_reach_ilvl(cond):
                    return None, set()
                return f"{describe(cond, pack)} 장비 도달 불가", set()
            if t in V3_CONDITIONS:
                if t == "learned_count" or _sat_v3(cond, st):
                    return None, set()
                return f"{describe(cond, pack)} 도달 불가", set()
            if t == "item":
                it = cond["item"]
                if it in st["items"]:
                    return None, set()
                srcs = [(rid, r) for rid, r in pack["reward_rules"].items()
                        if it in r.get("items", []) and ("plans" not in r or plan in r["plans"])]
                if not srcs:
                    return f"아이템 {it} 지급처 없음(보상안 {plan}에 이 아이템을 주는 규칙 없음)", set()
                return item_reason(it, srcs, seen)
            return inv_reason(cond["investment"], seen)

        def item_reason(it, srcs, seen):
            """아이템을 주는 규칙이 모두 막힌 이유. 첫 규칙 기준으로 지급 규칙·조건을 표시."""
            parts, miss_all = [], set()
            for rid, r in srcs:
                c = r["content"]
                if c not in st["contents"]:
                    why, miss = content_reason(c, seen)
                    parts.append(f"지급 규칙 reward_rules.{rid} ← {why}")
                    miss_all |= miss
                    continue
                for cond in r.get("after", []) if r["when"] == "success_count_after" else []:
                    why, miss = missing_for_cond(cond, seen)
                    if why:
                        parts.append(f"지급 규칙 reward_rules.{rid}({pack['contents'][c]['name']}, "
                                     f"조건 「{describe(cond, pack)} 이후 {r['at_count']}번째 성공」) 조건 충족 불가: {why}")
                        miss_all |= miss
                        break
            return f"아이템 {it}({pack['items'][it]['name']}) ← " + " / ".join(parts or ["도달 불가"]), miss_all

        def content_reason(c, seen):
            if c in seen:
                return "순환", set()
            seen = seen | {c}
            if not _clearable(pack, c):
                return f"{c}: 모든 프로필 성공률 0", set()
            cyc = _cycle_from(pack, c, set(unreachable))
            if cyc:
                return "해금 순환 " + " → ".join(cyc), set()
            for cond in pack["contents"][c].get("unlock", []):
                why, miss = missing_for_cond(cond, seen)
                if why:
                    return f"{c} ← {why}", miss
            return f"{c} 도달 불가", set()

        def inv_reason(iid, seen):
            if iid in st["invs"]:
                return None, set()
            if iid in seen:
                return "순환", set()
            seen = seen | {iid}
            inv = pack["investments"][iid]
            for cond in inv.get("requires", []):
                why, miss = missing_for_cond(cond, seen)
                if why:
                    return f"{iid} ← {why}", miss
            for cu, n in inv.get("cost", {}).items():
                if cu in st["inf"] or st["fin"][cu] + st["carry"][cu] >= n:
                    continue
                if not st["fin"][cu] and not st["carry"][cu]:
                    return f"{iid} ← 재화 {cur_name(cu)} 공급처 없음 (사용처 investments.{iid}.cost.{cu})", {cu}
                return (f"{iid} ← 재화 {cur_name(cu)} 공급 총량 부족({st['fin'][cu] + st['carry'][cu]} < {n}, "
                        f"사용처 investments.{iid}.cost.{cu})"), {cu}
            return f"{iid} 도달 불가", set()

        def add(path, why, miss, goal=None):
            sev = "warn" if miss and miss <= set(allowed) else "err"
            if sev == "warn":
                why += " — 의도적 공급 부족 허용: " + ", ".join(f"{c}({allowed[c] or '사유 없음'})" for c in sorted(miss))
            elif pack.get("validation", {}).get("shortage") == "result":
                # 47차 경제 실험 원본: 공급이 모자라 막히는 것은 입력 오류가 아니라 실행 결과(정체·부족)로 보고한다
                sev = "warn"
                why += " — 부족은 실행 결과로 보고(경제 실험 원본)"
            elif goal in allowed_goals:
                sev = "warn"
                why += f" — 의도적 목표 도달 불가 허용: {goal}"
            msgs[(sev, f"{path}: {why}")].append(plan)

        for c in unreachable:
            why, miss = content_reason(c, frozenset())
            add(f"contents.{c}.unlock", why, miss)
        in_goal = set()
        for g in pack["goals"].values():
            todo = list(g["required_investments"])
            while todo:
                x = todo.pop()
                if x not in in_goal:
                    in_goal.add(x)
                    todo += [c["investment"] for c in pack["investments"][x].get("requires", []) if c["type"] == "invested"]
        for iid, inv in pack["investments"].items():
            # 목표 사슬 밖의 투자도, 지급처가 전혀 없는 재화를 비용으로 쓰면 그 입력 위치에서 거절한다.
            if iid in in_goal:
                continue
            for cu in inv.get("cost", {}):
                if cu not in st["inf"] and not st["fin"][cu] and not st["carry"][cu]:
                    add(f"investments.{iid}.cost.{cu}", f"재화 {cur_name(cu)} 공급처 없음 (이 재화를 주는 지급 규칙·수령·이월 없음)", {cu})
        for gid, g in pack["goals"].items():
            for i, iid in enumerate(g["required_investments"]):
                why, miss = inv_reason(iid, frozenset())
                if why:
                    add(f"goals.{gid}.required_investments[{i}]", why, miss, gid)
            # 유한 공급 재화의 총량: 목표 필수 투자와 그 선행 투자 사슬 비용 합
            chain, todo = [], list(g["required_investments"])
            while todo:
                x = todo.pop()
                if x in chain:
                    continue
                chain.append(x)
                todo += [c["investment"] for c in pack["investments"][x].get("requires", []) if c["type"] == "invested"]
            need = Counter()
            for x in chain:
                need.update(pack["investments"][x].get("cost", {}))
            for cu, n in need.items():
                if cu in st["inf"] or not (st["fin"][cu] or st["carry"][cu]):
                    continue
                if st["fin"][cu] + st["carry"][cu] < n:
                    add(f"goals.{gid}", f"재화 {cur_name(cu)} 반복 공급처 없음, 일회 공급 {st['fin'][cu] + st['carry'][cu]} < 필요 {n}", {cu}, gid)
            t = g["target"]
            best = best_value(pack, st["invs"], t, g["scope"])
            if all(x in st["invs"] for x in g["required_investments"]) and best < t["min"]:
                add(f"goals.{gid}.target", f"도달 가능한 투자로 얻는 최대 {best} < 목표 {t['min']}", set(), gid)
    errors, warnings = [], []
    for (sev, m), pl in msgs.items():
        line = f"[보상안 {','.join(pl)}] {m}"
        (warnings if sev == "warn" else errors).append(line)
    return errors, warnings


NEEDS_RULES = ("first_pending", "reachable")
# 같은 시각 정산: single_pass = 38차까지(한 번 훑기, 과거 측정 재현용) · fixed_point = 39차(더 바뀌지 않을 때까지 재평가)
SETTLE_RULES = ("single_pass", "fixed_point")
# 선택 성장(그룹의 priority_first) 순서: choice_first = 기존(맨 앞) · gear_first = policies.gear_first_investments 뒤로(39차 장비 우선)
CHOICE_ORDERS = ("choice_first", "gear_first")
STYLES_FILE = Path(__file__).resolve().parent.parent / "packs" / "player_styles.json"


def player_styles(pack=None):
    """플레이어 성향 정의: 공용 정의(packs/player_styles.json) 위에 팩의 policies.styles를 덮는다."""
    out = {}
    if STYLES_FILE.exists():
        out.update(json.loads(STYLES_FILE.read_text(encoding="utf-8")).get("styles", {}))
    out.update(((pack or {}).get("policies") or {}).get("styles") or {})
    return out


def variant_settings(pack, plan=None, priority=None, timing=None, claims=None, options=None, style=None, needs_rule=None,
                     settle=None, choice_order=None):
    """정책 조합. None은 팩 기본값. options(growth-pack/2)는 팩 기본 옵션에 덮어쓴다.
    style(플레이어 성향)·needs_rule(부족분 대상 고르기)은 지정할 때만 설정에 들어간다(이전 결과와 같은 설정 사전)."""
    d = pack["policies"]["defaults"]
    s = {"plan": plan or d["plan"], "priority": priority or d["priority"], "timing": timing or d["timing"],
         "claims": d["claims"] if claims is None else bool(claims)}
    if "options" in d or options:
        o = dict(d.get("options", {}))
        o.update(options or {})
        s["options"] = o
    if s["plan"] not in pack["reward_plans"]:
        raise PackError(f"정의되지 않은 보상안: {s['plan']}")
    if s["priority"] not in pack["policies"]["investment_priority"]:
        raise PackError(f"정의되지 않은 투자 우선순위: {s['priority']}")
    if s["timing"] not in TIMINGS:
        raise PackError(f"알 수 없는 투자 시점: {s['timing']}")
    style = style or d.get("style")
    if style and style != "standard":
        if style not in player_styles(pack):
            raise PackError(f"정의되지 않은 플레이어 성향: {style}")
        s["style"] = style
    needs_rule = needs_rule or d.get("needs_rule")
    if needs_rule and needs_rule != "first_pending":
        if needs_rule not in NEEDS_RULES:
            raise PackError(f"알 수 없는 부족분 규칙: {needs_rule}")
        s["needs_rule"] = needs_rule
    settle = settle or d.get("settle")
    if settle and settle != "single_pass":
        if settle not in SETTLE_RULES:
            raise PackError(f"알 수 없는 정산 규칙: {settle}")
        s["settle"] = settle
    choice_order = choice_order or d.get("choice_order")
    if choice_order and choice_order != "choice_first":
        if choice_order not in CHOICE_ORDERS:
            raise PackError(f"알 수 없는 선택 성장 순서: {choice_order}")
        if not pack["policies"].get("gear_first_investments"):
            raise PackError("장비 우선(gear_first)에는 policies.gear_first_investments(먼저 끝낼 장비 투자)가 필요합니다")
        s["choice_order"] = choice_order
    return s


def copy_pack(pack):
    return copy.deepcopy(pack)
