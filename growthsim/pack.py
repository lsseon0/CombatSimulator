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
            "profiles", "cohorts", "combat", "observation", "policies", "reward_plans", "experiments", "validation"}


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
    for k in TOP_KEYS - {"experiments", "claims", "items", "validation"}:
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
    for i, a in enumerate(p.get("validation", {}).get("allow_unsupplied", [])):
        if not isinstance(a, dict) or a.get("currency") not in cur:
            v.err(f"validation.allow_unsupplied[{i}].currency", "정의된 재화 ID여야 합니다")
    for i, gid in enumerate(p.get("validation", {}).get("allow_unreachable_goals", [])):
        if gid not in p["goals"]:
            v.err(f"validation.allow_unreachable_goals[{i}]", "정의된 목표 ID여야 합니다")
    if v.errors:
        raise PackError("팩 검증 실패:\n  " + "\n  ".join(v.errors))
    errors, _warnings = supply_check(p)
    if errors:
        raise PackError("팩 검증 실패(해금·공급 도달성):\n  " + "\n  ".join(errors))


# ---------------------------------------------------------------- 해금·공급 도달성

def _clearable(pack, c):
    return any(prof["success"].get(c, 0) > 0 for prof in pack["profiles"].values())


def reachability(pack, plan, carryover=None):
    """보상안 plan에서 도달 가능한 콘텐츠·재화·아이템·투자를 고정점으로 계산한다.

    반복 지급(성공마다)은 무한 공급, 최초·조건부 1회·수령·이월은 유한 공급으로 본다(지출 경쟁은 무시).
    """
    contents = pack["contents"]
    rules = {rid: r for rid, r in pack["reward_rules"].items() if "plans" not in r or plan in r["plans"]}
    claims = pack.get("claims", {})
    invs = pack["investments"]
    carry = Counter(carryover or {})
    st = {"contents": set(), "inf": set(), "fin": Counter(), "items": set(), "invs": set(), "used": set(),
          "providers": defaultdict(list)}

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
        return c["investment"] in st["invs"]

    def rule_active(r):
        return r["content"] in st["contents"] and (
            r["when"] != "success_count_after" or all(sat(x) for x in r.get("after", [])))

    changed = True
    while changed:
        changed = False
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
            if cid not in st["used"] and all(sat(x) for x in c.get("requires", [])):
                st["used"].add(cid)
                for cur, n in c.get("grant", {}).items():
                    if n > 0:
                        st["fin"][cur] += n
                        st["providers"][cur].append(cid)
                changed = True
        for iid, inv in invs.items():
            if iid in st["invs"]:
                continue
            if all(sat(x) for x in inv.get("requires", [])) and all(have(cur, n) for cur, n in inv.get("cost", {}).items()):
                st["invs"].add(iid)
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
            best = sum(e["value"] for x in st["invs"] for e in pack["investments"][x].get("effects", [])
                       if e["stat"] == t["stat"] and (not t.get("lines") or e["line"] in t["lines"]) and e["value"] > 0
                       and (g["scope"] == "character" or pack["investments"][x]["scope"] == "account"))
            if all(x in st["invs"] for x in g["required_investments"]) and best < t["min"]:
                add(f"goals.{gid}.target", f"도달 가능한 투자로 얻는 최대 {best} < 목표 {t['min']}", set(), gid)
    errors, warnings = [], []
    for (sev, m), pl in msgs.items():
        line = f"[보상안 {','.join(pl)}] {m}"
        (warnings if sev == "warn" else errors).append(line)
    return errors, warnings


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
