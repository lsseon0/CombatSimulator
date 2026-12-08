"""성장 팩: 콘텐츠·해금·보상 규칙·수령·투자·목표·정책·실험을 나눈 버전 있는 JSON.

적용 순서: 팩 파일 → 오버레이 파일(들) → --set 덮어쓰기. 모든 참조(콘텐츠, 재화, 아이템, 투자, 목표)는
실행 전에 필드 경로와 함께 검증한다. 엔진은 팩 데이터만 읽으므로 콘텐츠나 규칙을 데이터로 더할 수 있다.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from .config import ConfigError, deep_merge, parse_set, path_to_dict

PACK_SCHEMA = "growth-pack/1"
DEFAULT_PACK = Path(__file__).resolve().parent.parent / "packs" / "frontier_v1.json"

CONDITION_TYPES = {
    "cleared": ("content",),           # 콘텐츠 첫 성공
    "earned": ("currency", "min"),     # 누적 획득량(지출과 무관)
    "balance": ("currency", "min"),    # 현재 잔액
    "item": ("item",),                 # 계정 아이템 보유(설계도 등)
    "invested": ("investment",),       # 투자 완료
}
RULE_WHEN = ("success", "first_success", "success_count_after")
TIMINGS = ("immediate", "reserve", "hold")
DEADLINE_UNITS = ("play_minutes", "sessions")
SCOPES = ("account", "character")
TOP_KEYS = {"pack", "currencies", "items", "stats", "contents", "reward_rules", "claims", "investments", "goals",
            "profiles", "cohorts", "combat", "observation", "policies", "reward_plans", "experiments"}


class PackError(ConfigError):
    pass


def load_pack(path=None, overlays=(), sets=()):
    """팩을 읽고 오버레이·덮어쓰기를 적용한 뒤 검증한다."""
    p = Path(path) if path else DEFAULT_PACK
    try:
        pack = json.loads(p.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except FileNotFoundError:
        raise PackError(f"팩 파일이 없습니다: {p}") from None
    for ov in overlays or ():
        try:
            pack = deep_merge(pack, json.loads(Path(ov).read_text(encoding="utf-8"), parse_constant=_reject_constant))
        except FileNotFoundError:
            raise PackError(f"오버레이 파일이 없습니다: {ov}") from None
    for expr in sets or ():
        k, v = parse_set(expr)
        pack = deep_merge(pack, path_to_dict(k, v))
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
    raise PackError(f"알 수 없는 조건: {t}")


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
    return t


def cond_key(cond):
    return "|".join(f"{k}={cond[k]}" for k in sorted(cond))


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
    v.known(p, TOP_KEYS, "")
    for k in TOP_KEYS - {"experiments", "claims", "items"}:
        if k not in p:
            v.err(k, "필수 항목이 없습니다")
    if v.errors:
        raise PackError("팩 검증 실패:\n  " + "\n  ".join(v.errors))
    meta = p["pack"]
    if meta.get("schema") != PACK_SCHEMA:
        v.err("pack.schema", f"{PACK_SCHEMA}만 지원합니다")
    for k in ("id", "version"):
        if not isinstance(meta.get(k), str) or not meta.get(k):
            v.err(f"pack.{k}", "문자열이어야 합니다")
    cur = p["currencies"]
    items = p.get("items", {})
    contents = p["contents"]
    invs = p["investments"]
    stats = p["stats"]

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
            if t not in CONDITION_TYPES:
                v.err(f"{cp}.type", f"{', '.join(CONDITION_TYPES)} 중 하나여야 합니다")
                continue
            v.known(c, {"type", *CONDITION_TYPES[t]}, cp)
            for f in CONDITION_TYPES[t]:
                if f not in c:
                    v.err(f"{cp}.{f}", "필수 항목이 없습니다")
            ref = {"content": contents, "currency": cur, "item": items, "investment": invs}
            for f, table in ref.items():
                if f in c and c[f] not in table:
                    v.err(f"{cp}.{f}", f"정의되지 않은 참조: {c[f]}")
            if "min" in c:
                v.nonneg_int(c["min"], f"{cp}.min")

    for cid, c in contents.items():
        path = f"contents.{cid}"
        if not v.obj(c, path):
            continue
        v.known(c, {"name", "kind", "minutes", "unlock", "note"}, path)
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
        v.known(r, {"content", "when", "grant", "items", "plans", "sequence", "then", "after", "at_count", "note"}, path)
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
        if r.get("when") == "success_count_after":
            conds(r.get("after", []), f"{path}.after")
            if isinstance(r.get("at_count"), bool) or not isinstance(r.get("at_count"), int) or r["at_count"] < 1:
                v.err(f"{path}.at_count", "1 이상의 정수여야 합니다")
    for cid, c in p.get("claims", {}).items():
        path = f"claims.{cid}"
        if not v.obj(c, path):
            continue
        v.known(c, {"name", "limit", "requires", "grant", "note"}, path)
        if c.get("limit") != "account_once":
            v.err(f"{path}.limit", "account_once만 지원합니다")
        conds(c.get("requires", []), f"{path}.requires")
        grant(c.get("grant", {}), f"{path}.grant")
    for iid, inv in invs.items():
        path = f"investments.{iid}"
        if not v.obj(inv, path):
            continue
        v.known(inv, {"name", "scope", "requires", "cost", "effects", "note"}, path)
        if inv.get("scope") not in SCOPES:
            v.err(f"{path}.scope", "account 또는 character")
        conds(inv.get("requires", []), f"{path}.requires")
        grant(inv.get("cost", {}), f"{path}.cost")
        for c in inv.get("cost", {}):
            if c in cur and cur[c].get("spendable", True) is False:
                v.err(f"{path}.cost.{c}", "지출할 수 없는 재화")
        for i, e in enumerate(inv.get("effects", [])):
            ep = f"{path}.effects[{i}]"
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
        v.known(g, {"stage", "name", "population", "scope", "required_investments", "target", "deadline", "note"}, path)
        if g.get("population") != "all":
            v.err(f"{path}.population", "all(배정된 전체 시작 인원)만 지원합니다")
        if g.get("scope") not in SCOPES:
            v.err(f"{path}.scope", "account 또는 character")
        req = g.get("required_investments")
        if not isinstance(req, list) or not req:
            v.err(f"{path}.required_investments", "투자 ID 목록이어야 합니다")
        else:
            for i, iid in enumerate(req):
                if iid not in invs:
                    v.err(f"{path}.required_investments[{i}]", f"정의되지 않은 투자: {iid}")
        t = g.get("target", {})
        if t.get("stat") not in stats:
            v.err(f"{path}.target.stat", "정의되지 않은 능력치")
        else:
            for i, ln in enumerate(t.get("lines", [])):
                if ln not in stats[t["stat"]]["lines"]:
                    v.err(f"{path}.target.lines[{i}]", "정의되지 않은 계통")
        v.nonneg_int(t.get("min"), f"{path}.target.min")
        d = g.get("deadline", {})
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
    if v.errors:
        raise PackError("팩 검증 실패:\n  " + "\n  ".join(v.errors))


def variant_settings(pack, plan=None, priority=None, timing=None, claims=None):
    """정책 조합. None은 팩 기본값."""
    d = pack["policies"]["defaults"]
    s = {"plan": plan or d["plan"], "priority": priority or d["priority"], "timing": timing or d["timing"],
         "claims": d["claims"] if claims is None else bool(claims)}
    if s["plan"] not in pack["reward_plans"]:
        raise PackError(f"정의되지 않은 보상안: {s['plan']}")
    if s["priority"] not in pack["policies"]["investment_priority"]:
        raise PackError(f"정의되지 않은 투자 우선순위: {s['priority']}")
    if s["timing"] not in TIMINGS:
        raise PackError(f"알 수 없는 투자 시점: {s['timing']}")
    return s


def copy_pack(pack):
    return copy.deepcopy(pack)
