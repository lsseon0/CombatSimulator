"""설정 로드, 병합, 검증.

적용 순서: 기본 설정(config/default.json) → 시나리오 overrides → 사용자 덮어쓰기(--set).
병합 결과 전체를 스키마로 검증하므로 시나리오나 --set의 오타 키, 잘못된 자료형·범위가 실행 전에 거절된다.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "default.json"

# 덮어쓰기 경로 중 시나리오 병합 전의 원본 설정에 적용하는 최상위 키
RAW_LEVEL_KEYS = ("scenarios", "acquisition_experiment", "default_scenario", "experiments")
FARMING_POLICIES = ("rule", "expected_efficiency")
CONTENT_ROLES = 3  # 현재 엔진: 입문(훈련전) → 파밍(구간 보스) → 목표(최종 보스) 3단 선형 체인
DIRECT_ACQUISITIONS = ("craft", "drop", "hybrid")


class ConfigError(ValueError):
    pass


# ---------------------------------------------------------------------- 병합
def deep_merge(base: dict, override: dict) -> dict:
    """override의 dict는 재귀 병합하고, 그 밖의 값은 교체한다."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_raw(path: str | Path | None = None) -> dict:
    try:
        with open(path or DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f, parse_constant=_reject_constant)
    except json.JSONDecodeError as e:
        raise ConfigError(f"설정 JSON 파싱 실패: {e}") from e


def _reject_constant(name):
    raise ConfigError(f"설정 JSON에 유한하지 않은 수 {name}는 쓸 수 없습니다")


def parse_set(expr: str) -> tuple[str, object]:
    """'a.b.c=JSON' → (경로, 값). JSON이 아니면 문자열로 본다."""
    path, sep, value = expr.partition("=")
    if not sep or not path or any(not k for k in path.split(".")):
        raise ConfigError(f"--set 형식은 PATH=JSON 입니다: {expr!r}")
    try:
        parsed = json.loads(value, parse_constant=_reject_constant)
    except json.JSONDecodeError:
        parsed = value
    return path, parsed


def path_to_dict(path: str, value) -> dict:
    out: dict = {}
    node = out
    keys = path.split(".")
    for k in keys[:-1]:
        node[k] = {}
        node = node[k]
    node[keys[-1]] = value
    return out


def split_overrides(sets) -> tuple[dict, dict]:
    """--set 목록을 (원본 수준 덮어쓰기, 시나리오 뒤에 적용할 덮어쓰기)로 나눈다."""
    raw_ov: dict = {}
    user_ov: dict = {}
    for expr in sets or []:
        path, value = parse_set(expr)
        target = raw_ov if path.split(".")[0] in RAW_LEVEL_KEYS else user_ov
        merged = deep_merge(target, path_to_dict(path, value))
        target.clear()
        target.update(merged)
    return raw_ov, user_ov


def apply_raw_overrides(raw: dict, raw_ov: dict) -> dict:
    if not raw_ov:
        return raw
    _check_known_paths(raw, raw_ov, "")
    return deep_merge(raw, raw_ov)


def _check_known_paths(base, ov, prefix):
    for k, v in ov.items():
        p = f"{prefix}{k}"
        if not isinstance(base, dict) or k not in base:
            raise ConfigError(f"{p}: 존재하지 않는 설정 키입니다")
        # 시나리오 overrides 안쪽은 새 경로가 정상이다. 병합 결과를 스키마 검증이 확인한다.
        if k == "overrides" and prefix.startswith("scenarios."):
            continue
        if isinstance(v, dict) and isinstance(base[k], dict):
            _check_known_paths(base[k], v, p + ".")


def resolve(raw: dict, scenario: str | None = None, overrides: dict | None = None) -> dict:
    """기본 설정 → 시나리오 → 사용자 overrides 순으로 병합하고 검증한 실행 설정을 만든다."""
    validate_raw(raw)
    scenario = scenario or raw.get("default_scenario", "origin")
    scenarios = raw["scenarios"]
    if scenario not in scenarios:
        raise ConfigError(f"알 수 없는 시나리오: {scenario} (가능: {', '.join(scenarios)})")
    base = {k: v for k, v in raw.items() if k not in RAW_LEVEL_KEYS}
    cfg = deep_merge(base, scenarios[scenario].get("overrides", {}))
    if overrides:
        cfg = deep_merge(cfg, overrides)
    cfg["scenario"] = {"key": scenario, "label": scenarios[scenario].get("label", scenario),
                       "description": scenarios[scenario].get("description", "")}
    try:
        validate(cfg)
    except ConfigError as e:
        raise ConfigError(f"[시나리오 {scenario}] {e}") from None
    return cfg


# ---------------------------------------------------------------------- 검증 도구
class _V:
    def __init__(self):
        self.errors: list[str] = []

    def err(self, path, msg):
        self.errors.append(f"{path}: {msg}")

    def keys(self, path, d, required, optional=()):
        if not isinstance(d, dict):
            self.err(path, f"객체여야 합니다 (현재 {type(d).__name__})")
            return False
        for k in required:
            if k not in d:
                self.err(f"{path}.{k}" if path else k, "필수 키가 없습니다")
        allowed = set(required) | set(optional)
        for k in d:
            if k not in allowed:
                self.err(f"{path}.{k}" if path else k, "알 수 없는 키입니다")
        return True

    def num(self, path, v, lo=None, hi=None, integer=False, lo_open=False):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            self.err(path, f"수여야 합니다 (현재 {v!r})")
            return False
        if not math.isfinite(v):
            self.err(path, f"유한한 수여야 합니다 (현재 {v!r})")
            return False
        if integer and not (isinstance(v, int) or float(v).is_integer()):
            self.err(path, f"정수여야 합니다 (현재 {v!r})")
            return False
        if lo is not None and (v <= lo if lo_open else v < lo):
            self.err(path, f"{'>' if lo_open else '>='} {lo} 이어야 합니다 (현재 {v!r})")
            return False
        if hi is not None and v > hi:
            self.err(path, f"<= {hi} 이어야 합니다 (현재 {v!r})")
            return False
        return True

    def boolean(self, path, v):
        if not isinstance(v, bool):
            self.err(path, f"true/false여야 합니다 (현재 {v!r})")

    def string(self, path, v):
        if not isinstance(v, str):
            self.err(path, f"문자열이어야 합니다 (현재 {v!r})")

    def amounts(self, path, d, allowed_keys):
        """재화·보상 수량 맵: 허용된 키, 0 이상의 유한한 정수."""
        if not isinstance(d, dict):
            self.err(path, f"객체여야 합니다 (현재 {d!r})")
            return
        for k, v in d.items():
            if k not in allowed_keys:
                self.err(f"{path}.{k}", f"알 수 없는 재화·보상입니다 (가능: {', '.join(sorted(allowed_keys))})")
            self.num(f"{path}.{k}", v, lo=0, integer=True)


# ---------------------------------------------------------------------- 원본 수준 검증
def validate_raw(raw: dict) -> None:
    v = _V()
    if not isinstance(raw, dict):
        raise ConfigError("설정 최상위는 객체여야 합니다")
    sc = raw.get("scenarios")
    if not isinstance(sc, dict) or not sc:
        v.err("scenarios", "시나리오가 하나 이상 있어야 합니다")
    else:
        for k, s in sc.items():
            if v.keys(f"scenarios.{k}", s, ["overrides"], ["label", "description"]):
                if not isinstance(s.get("overrides"), dict):
                    v.err(f"scenarios.{k}.overrides", "객체여야 합니다")
        if raw.get("default_scenario") not in sc:
            v.err("default_scenario", f"scenarios에 없는 키입니다: {raw.get('default_scenario')!r}")
    acq = raw.get("acquisition_experiment")
    if acq is not None and v.keys("acquisition_experiment", acq, ["policies"],
                                  ["description", "tail_after_successes", "max_successes", "reference"]):
        v.num("acquisition_experiment.tail_after_successes", acq.get("tail_after_successes", 5), lo=1, integer=True)
        v.num("acquisition_experiment.max_successes", acq.get("max_successes", 100_000), lo=1, integer=True)
        for pk, p in acq.get("policies", {}).items():
            if v.keys(f"acquisition_experiment.policies.{pk}", p, ["label", "scenario"]):
                if isinstance(sc, dict) and p["scenario"] not in sc:
                    v.err(f"acquisition_experiment.policies.{pk}.scenario", f"없는 시나리오 {p['scenario']!r}")
    exps = raw.get("experiments", {})
    if not isinstance(exps, dict):
        v.err("experiments", "객체여야 합니다")
        exps = {}
    for ek, e in exps.items():
        p = f"experiments.{ek}"
        if not v.keys(p, e, ["label", "focus", "variants"], ["description", "profiles", "match_first_reward", "pairs"]):
            continue
        if e["focus"] not in ("bottleneck", "gear_skill", "first_reward", "policy"):
            v.err(f"{p}.focus", "bottleneck / gear_skill / first_reward / policy 중 하나")
        variants = e["variants"] if isinstance(e["variants"], list) else []
        if len(variants) < 2:
            v.err(f"{p}.variants", "비교할 변형이 두 개 이상 있어야 합니다")
        keys = []
        for i, var in enumerate(variants):
            vp = f"{p}.variants[{i}]"
            if v.keys(vp, var, ["key", "label", "scenario"], ["overrides", "profiles", "description"]):
                keys.append(var["key"])
                if isinstance(sc, dict) and var["scenario"] not in sc:
                    v.err(f"{vp}.scenario", f"없는 시나리오 {var['scenario']!r}")
                if not isinstance(var.get("overrides", {}), dict):
                    v.err(f"{vp}.overrides", "객체여야 합니다")
        if len(set(keys)) != len(keys):
            v.err(f"{p}.variants", "key가 중복됩니다")
        for i, pair in enumerate(e.get("pairs", [])):
            if not (isinstance(pair, list) and len(pair) == 2 and all(k in keys for k in pair)):
                v.err(f"{p}.pairs[{i}]", "변형 key 두 개의 목록이어야 합니다")
        m = e.get("match_first_reward")
        if m is not None and v.keys(f"{p}.match_first_reward", m, ["role", "clears"]):
            if m["role"] not in ("intro", "farm"):
                v.err(f"{p}.match_first_reward.role", "intro 또는 farm")
            v.num(f"{p}.match_first_reward.clears", m["clears"], lo=1, integer=True)

    if v.errors:
        raise ConfigError("설정 검증 실패:\n- " + "\n- ".join(v.errors))


# ---------------------------------------------------------------------- 실행 설정 검증
TOP_KEYS = ["meta", "currencies", "currency_labels", "contents", "supply", "journey", "abilities", "weapon",
            "stat_gear", "investment", "combat", "skills", "profiles", "policy", "batch", "growth"]


def validate(cfg: dict) -> None:
    v = _V()
    v.keys("", cfg, TOP_KEYS, ["scenario"])
    if v.errors:
        raise ConfigError("설정 검증 실패:\n- " + "\n- ".join(v.errors))

    cur = cfg["currencies"]
    if not isinstance(cur, list) or not cur or not all(isinstance(c, str) for c in cur) or len(set(cur)) != len(cur):
        v.err("currencies", "중복 없는 문자열 목록이어야 합니다")
        cur = []
    currencies = set(cur)
    reward_keys = currencies | {"xp", "ability_points"}
    if isinstance(cfg["currency_labels"], dict):
        for k in cfg["currency_labels"]:
            if k not in currencies:
                v.err(f"currency_labels.{k}", "currencies에 없는 재화입니다")

    contents = cfg["contents"]
    content_ok = isinstance(contents, dict) and bool(contents)
    if not content_ok:
        v.err("contents", "콘텐츠가 하나 이상 있어야 합니다")
        contents = {}
    for key, c in contents.items():
        p = f"contents.{key}"
        if not v.keys(p, c, ["label", "requires", "minutes", "success_reward", "first_reward"],
                      ["first_unlocks", "cooldown_after_success", "is_goal"]):
            continue
        v.string(f"{p}.label", c["label"])
        if c["requires"] is not None and not isinstance(c["requires"], str):
            v.err(f"{p}.requires", "콘텐츠 키 또는 null이어야 합니다")
        elif c["requires"] is not None and c["requires"] not in contents:
            v.err(f"{p}.requires", f"없는 콘텐츠 {c['requires']!r}")
        if v.keys(f"{p}.minutes", c["minutes"], ["success", "fail"]):
            for k in ("success", "fail"):
                v.num(f"{p}.minutes.{k}", c["minutes"][k], lo=0, lo_open=True)
        v.amounts(f"{p}.success_reward", c["success_reward"], reward_keys)
        v.amounts(f"{p}.first_reward", c["first_reward"], reward_keys)
        fu = c.get("first_unlocks", [])
        if not isinstance(fu, list) or any(u != "blueprint" for u in fu):
            v.err(f"{p}.first_unlocks", "현재 지원하는 해금은 [\"blueprint\"]뿐입니다")
        v.num(f"{p}.cooldown_after_success", c.get("cooldown_after_success", 0), lo=0)
        if "is_goal" in c:
            v.boolean(f"{p}.is_goal", c["is_goal"])
    chain = _validate_graph(v, contents) if content_ok else None

    sup = cfg["supply"]
    if v.keys("supply", sup, ["enabled", "on_first_clear"]):
        v.boolean("supply.enabled", sup["enabled"])
        if isinstance(sup["on_first_clear"], dict):
            for ck, r in sup["on_first_clear"].items():
                if ck not in contents:
                    v.err(f"supply.on_first_clear.{ck}", "없는 콘텐츠입니다")
                v.amounts(f"supply.on_first_clear.{ck}", r, reward_keys)
        else:
            v.err("supply.on_first_clear", "객체여야 합니다")

    j = cfg["journey"]
    if v.keys("journey", j, ["xp_thresholds", "points_per_threshold", "grant_points_from_xp"]):
        th = j["xp_thresholds"]
        if not isinstance(th, list) or not all(v.num(f"journey.xp_thresholds[{i}]", t, lo=0, lo_open=True, integer=True)
                                               for i, t in enumerate(th)):
            v.err("journey.xp_thresholds", "양의 정수 목록이어야 합니다")
        elif any(a >= b for a, b in zip(th, th[1:])):
            v.err("journey.xp_thresholds", "오름차순이어야 합니다")
        v.num("journey.points_per_threshold", j["points_per_threshold"], lo=0, integer=True)
        v.boolean("journey.grant_points_from_xp", j["grant_points_from_xp"])

    ab = cfg["abilities"]
    nodes = {}
    if v.keys("abilities", ab, ["nodes", "allocation_order"]):
        nodes = ab["nodes"] if isinstance(ab["nodes"], dict) else {}
        for nk, n in nodes.items():
            p = f"abilities.nodes.{nk}"
            if v.keys(p, n, ["label", "scope", "stat", "value", "repeatable"]):
                if n["scope"] not in ("account", "character"):
                    v.err(f"{p}.scope", "account 또는 character")
                if n["stat"] not in ("attack", "survival"):
                    v.err(f"{p}.stat", "attack 또는 survival")
                v.num(f"{p}.value", n["value"], lo=0)
                v.boolean(f"{p}.repeatable", n["repeatable"])
        if not isinstance(ab["allocation_order"], list):
            v.err("abilities.allocation_order", "목록이어야 합니다")
        else:
            for i, nk in enumerate(ab["allocation_order"]):
                if nk not in nodes:
                    v.err(f"abilities.allocation_order[{i}]", f"없는 노드 {nk!r}")

    w = cfg["weapon"]
    if v.keys("weapon", w, ["mode", "blueprint", "direct"]):
        if w["mode"] not in ("blueprint", "direct"):
            v.err("weapon.mode", "blueprint 또는 direct")
        b = w["blueprint"]
        if v.keys("weapon.blueprint", b, ["craft_cost", "craft_attack", "mastery_cost", "mastery_attack"]):
            v.amounts("weapon.blueprint.craft_cost", b["craft_cost"], currencies)
            v.amounts("weapon.blueprint.mastery_cost", b["mastery_cost"], currencies)
            v.num("weapon.blueprint.craft_attack", b["craft_attack"], lo=0)
            v.num("weapon.blueprint.mastery_attack", b["mastery_attack"], lo=0)
        d = w["direct"]
        if v.keys("weapon.direct", d, ["acquisition", "drop_source", "drop_chance", "craft_cost", "attack"],
                  ["duplicate_policy"]):
            acq = d["acquisition"]
            if acq not in DIRECT_ACQUISITIONS:
                v.err("weapon.direct.acquisition", f"{' / '.join(DIRECT_ACQUISITIONS)} 중 하나")
            v.num("weapon.direct.drop_chance", d["drop_chance"], lo=0, hi=1)
            v.amounts("weapon.direct.craft_cost", d["craft_cost"], currencies)
            v.num("weapon.direct.attack", d["attack"], lo=0)
            if d["drop_source"] not in contents:
                v.err("weapon.direct.drop_source", f"없는 콘텐츠 {d['drop_source']!r}")
            elif chain and d["drop_source"] == chain[-1]:
                v.err("weapon.direct.drop_source", "목표 콘텐츠(최종 보스)는 드롭 출처가 될 수 없습니다")
            if d.get("duplicate_policy", "none") != "none":
                v.err("weapon.direct.duplicate_policy", "현재 'none'(보상 없는 중복)만 지원합니다")
            if w["mode"] == "direct" and acq in ("craft", "hybrid") and isinstance(d["craft_cost"], dict) \
                    and not any(isinstance(x, (int, float)) and x > 0 for x in d["craft_cost"].values()):
                v.err("weapon.direct.craft_cost", f"acquisition={acq}에는 0보다 큰 제작 비용이 필요합니다")
            if w["mode"] == "direct" and acq == "craft" and isinstance(d["drop_chance"], (int, float)) \
                    and d["drop_chance"] > 0:
                v.err("weapon.direct.drop_chance", "acquisition=craft에서는 0이어야 합니다 (드롭과 함께 쓰려면 hybrid)")

    sg = cfg["stat_gear"]
    if v.keys("stat_gear", sg, ["label", "cost", "survival"]):
        v.amounts("stat_gear.cost", sg["cost"], currencies)
        v.num("stat_gear.survival", sg["survival"], lo=0)

    inv = cfg["investment"]
    if v.keys("investment", inv, ["priority", "reserve_for_higher_priority"]):
        pr = inv["priority"]
        if not isinstance(pr, list) or len(set(map(str, pr))) != len(pr):
            v.err("investment.priority", "중복 없는 목록이어야 합니다")
        else:
            for i, item in enumerate(pr):
                if item not in ("weapon_craft", "mastery", "stat_gear"):
                    v.err(f"investment.priority[{i}]", f"알 수 없는 항목 {item!r}")
        v.boolean("investment.reserve_for_higher_priority", inv["reserve_for_higher_priority"])

    cb = cfg["combat"]
    if v.keys("combat", cb, ["per_stat_pp", "min_rate", "max_rate", "forced_rate"]):
        v.num("combat.per_stat_pp", cb["per_stat_pp"], lo=0)
        ok = v.num("combat.min_rate", cb["min_rate"], lo=0, hi=1) & v.num("combat.max_rate", cb["max_rate"], lo=0, hi=1)
        if ok and cb["min_rate"] > cb["max_rate"]:
            v.err("combat.min_rate", "max_rate 이하여야 합니다")
        if cb["forced_rate"] is not None:
            v.num("combat.forced_rate", cb["forced_rate"], lo=0, hi=1)

    skills = cfg["skills"] if isinstance(cfg["skills"], dict) else {}
    for sk, s in skills.items():
        p = f"skills.{sk}"
        if v.keys(p, s, ["label", "base_rates"]) and isinstance(s["base_rates"], dict):
            for ck in contents:
                if ck not in s["base_rates"]:
                    v.err(f"{p}.base_rates.{ck}", "콘텐츠 기준 성공률이 없습니다")
            for ck, r in s["base_rates"].items():
                if ck not in contents:
                    v.err(f"{p}.base_rates.{ck}", "없는 콘텐츠입니다")
                v.num(f"{p}.base_rates.{ck}", r, lo=0, hi=1)

    profiles = cfg["profiles"] if isinstance(cfg["profiles"], dict) else {}
    if not profiles:
        v.err("profiles", "프로필이 하나 이상 있어야 합니다")
    for pk, pr in profiles.items():
        p = f"profiles.{pk}"
        if not v.keys(p, pr, ["label", "skill", "session_minutes"]):
            continue
        if pr["skill"] not in skills:
            v.err(f"{p}.skill", f"없는 숙련 {pr['skill']!r}")
        if v.num(f"{p}.session_minutes", pr["session_minutes"], lo=0, lo_open=True):
            for ck, c in contents.items():
                m = c.get("minutes") if isinstance(c, dict) else None
                try:
                    need = max(m["success"], m["fail"])
                except (TypeError, KeyError):
                    continue
                if pr["session_minutes"] < need:
                    v.err(f"{p}.session_minutes",
                          f"회차 {pr['session_minutes']}분으로 {ck}(최대 {need}분)에 입장할 수 없습니다")

    g = cfg["growth"]
    if v.keys("growth", g, ["frozen", "initial_loadout"]):
        v.boolean("growth.frozen", g["frozen"])
        lo = g["initial_loadout"]
        if v.keys("growth.initial_loadout", lo, ["weapon", "mastery", "stat_gear"]):
            v.boolean("growth.initial_loadout.weapon", lo["weapon"])
            v.boolean("growth.initial_loadout.stat_gear", lo["stat_gear"])
            if v.num("growth.initial_loadout.mastery", lo["mastery"], lo=0, hi=1, integer=True) \
                    and lo["mastery"] and lo["weapon"] is not True:
                v.err("growth.initial_loadout.mastery", "숙련은 무기가 있어야 합니다 (weapon=true)")

    pol = cfg["policy"]
    if v.keys("policy", pol, ["try_final_on_unlock", "final_retry_every_zone_attempts",
                              "fallback_after_consecutive_fails", "farming"]):
        if pol["farming"] not in FARMING_POLICIES:
            v.err("policy.farming", f"{' / '.join(FARMING_POLICIES)} 중 하나")
        v.boolean("policy.try_final_on_unlock", pol["try_final_on_unlock"])
        v.num("policy.final_retry_every_zone_attempts", pol["final_retry_every_zone_attempts"], lo=1, integer=True)
        if pol["fallback_after_consecutive_fails"] is not None:
            v.num("policy.fallback_after_consecutive_fails", pol["fallback_after_consecutive_fails"], lo=1, integer=True)

    bt = cfg["batch"]
    if v.keys("batch", bt, ["runs", "max_sessions", "seed", "minute_checkpoints", "horizons"]):
        hz = bt["horizons"]
        if v.keys("batch.horizons", hz, ["sessions", "minutes"]):
            for k in ("sessions", "minutes"):
                if not isinstance(hz[k], list):
                    v.err(f"batch.horizons.{k}", "목록이어야 합니다")
                    continue
                for i, t in enumerate(hz[k]):
                    if v.num(f"batch.horizons.{k}[{i}]", t, lo=1, integer=True) and k == "sessions" \
                            and isinstance(bt["max_sessions"], int) and t > bt["max_sessions"]:
                        v.err(f"batch.horizons.sessions[{i}]", f"관측 종료 회차 {bt['max_sessions']} 이하여야 합니다")
        v.num("batch.runs", bt["runs"], lo=1, integer=True)
        v.num("batch.max_sessions", bt["max_sessions"], lo=1, integer=True)
        v.num("batch.seed", bt["seed"], integer=True)
        if not isinstance(bt["minute_checkpoints"], list):
            v.err("batch.minute_checkpoints", "목록이어야 합니다")
        else:
            for i, t in enumerate(bt["minute_checkpoints"]):
                v.num(f"batch.minute_checkpoints[{i}]", t, lo=0, lo_open=True)

    if v.errors:
        raise ConfigError("설정 검증 실패:\n- " + "\n- ".join(v.errors))


def _validate_graph(v: _V, contents: dict):
    """입장 조건 그래프: 순환 없음, 하나의 입문 콘텐츠, 분기 없는 3단 선형 체인, 목표는 마지막."""
    goals = [k for k, c in contents.items() if isinstance(c, dict) and c.get("is_goal")]
    if len(goals) != 1:
        v.err("contents", f"is_goal=true 콘텐츠가 정확히 하나여야 합니다 (현재 {goals})")
    req = {k: c.get("requires") for k, c in contents.items() if isinstance(c, dict)}
    for start in req:
        seen, node = [], start
        while node is not None and node in req:
            if node in seen:
                v.err(f"contents.{start}.requires", f"입장 조건이 순환합니다: {' → '.join(seen + [node])}")
                return None
            seen.append(node)
            node = req[node]
    roots = [k for k, r in req.items() if r is None]
    if len(roots) != 1:
        v.err("contents", f"입장 조건이 없는 시작 콘텐츠가 정확히 하나여야 합니다 (현재 {roots})")
        return None
    children: dict = {}
    for k, r in req.items():
        if r is not None:
            children.setdefault(r, []).append(k)
    for parent, kids in children.items():
        if len(kids) > 1:
            v.err(f"contents.{parent}", f"분기 구조는 지원하지 않습니다: {parent} 뒤에 {kids}")
            return None
    chain = [roots[0]]
    while chain[-1] in children:
        chain.append(children[chain[-1]][0])
    if len(chain) != len(req):
        v.err("contents", f"시작 콘텐츠에서 도달할 수 없는 콘텐츠가 있습니다: {sorted(set(req) - set(chain))}")
        return None
    if len(chain) != CONTENT_ROLES:
        v.err("contents", f"현재 엔진은 입문 → 파밍 → 목표의 3단 선형 체인만 지원합니다 (현재 {' → '.join(chain)})")
        return None
    if goals and chain[-1] != goals[0]:
        v.err(f"contents.{goals[0]}.is_goal", f"목표는 체인의 마지막({chain[-1]})이어야 합니다")
        return None
    return chain


def content_chain(cfg: dict) -> list[str]:
    contents = cfg["contents"]
    chain = [k for k, c in contents.items() if c.get("requires") is None]
    while True:
        nxt = [k for k, c in contents.items() if c.get("requires") == chain[-1]]
        if not nxt:
            return chain
        chain.append(nxt[0])


def goal_content(cfg: dict) -> str:
    return next(k for k, c in cfg["contents"].items() if c.get("is_goal"))
