"""설정 로드, 시나리오 병합, 검증."""
from __future__ import annotations

import copy
import json
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "default.json"


class ConfigError(ValueError):
    pass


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
    with open(path or DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def set_path(cfg: dict, dotted: str, value) -> None:
    """'contents.zone_boss.cooldown_after_success' 형태의 경로에 값을 넣는다."""
    keys = dotted.split(".")
    node = cfg
    for key in keys[:-1]:
        if key not in node or not isinstance(node[key], dict):
            raise ConfigError(f"설정 경로가 없습니다: {dotted}")
        node = node[key]
    node[keys[-1]] = value


def resolve(raw: dict, scenario: str | None = None, overrides: dict | None = None) -> dict:
    """기본 설정에 시나리오 overrides와 추가 overrides를 적용한 실행 설정을 만든다."""
    scenario = scenario or raw.get("default_scenario", "origin")
    scenarios = raw.get("scenarios", {})
    if scenario not in scenarios:
        raise ConfigError(f"알 수 없는 시나리오: {scenario} (가능: {', '.join(scenarios)})")
    base = {k: v for k, v in raw.items() if k not in ("scenarios", "acquisition_experiment")}
    cfg = deep_merge(base, scenarios[scenario].get("overrides", {}))
    if overrides:
        cfg = deep_merge(cfg, overrides)
    cfg["scenario"] = {"key": scenario, "label": scenarios[scenario].get("label", scenario),
                       "description": scenarios[scenario].get("description", "")}
    validate(cfg)
    return cfg


def validate(cfg: dict) -> None:
    errors: list[str] = []
    contents = cfg["contents"]
    currencies = set(cfg["currencies"])
    reward_keys = currencies | {"xp", "ability_points"}
    for key, c in contents.items():
        req = c.get("requires")
        if req is not None and req not in contents:
            errors.append(f"{key}: 입장 조건 {req} 콘텐츠가 없습니다")
        for field in ("success_reward", "first_reward"):
            for rk, rv in c.get(field, {}).items():
                if rk not in reward_keys:
                    errors.append(f"{key}.{field}: 알 수 없는 보상 {rk}")
                if not isinstance(rv, (int, float)) or rv < 0:
                    errors.append(f"{key}.{field}.{rk}: 0 이상의 수여야 합니다")
        for u in c.get("first_unlocks", []):
            if u != "blueprint":
                errors.append(f"{key}.first_unlocks: 알 수 없는 해금 {u}")
        m = c["minutes"]
        if m["success"] <= 0 or m["fail"] <= 0:
            errors.append(f"{key}: 소요 시간은 양수여야 합니다")
    goals = [k for k, c in contents.items() if c.get("is_goal")]
    if len(goals) != 1:
        errors.append("is_goal 콘텐츠가 정확히 하나여야 합니다")

    nodes = cfg["abilities"]["nodes"]
    for n in cfg["abilities"]["allocation_order"]:
        if n not in nodes:
            errors.append(f"abilities.allocation_order: 알 수 없는 노드 {n}")
    for nk, n in nodes.items():
        if n["scope"] not in ("account", "character") or n["stat"] not in ("attack", "survival"):
            errors.append(f"abilities.nodes.{nk}: scope/stat 값이 잘못됐습니다")

    w = cfg["weapon"]
    if w["mode"] not in ("blueprint", "direct"):
        errors.append("weapon.mode는 blueprint 또는 direct")
    d = w["direct"]
    if not 0 <= d["drop_chance"] <= 1:
        errors.append("weapon.direct.drop_chance는 0~1")
    if d["drop_source"] not in contents:
        errors.append("weapon.direct.drop_source 콘텐츠가 없습니다")
    if d.get("duplicate_policy", "none") != "none":
        errors.append("weapon.direct.duplicate_policy는 현재 'none'(보상 없는 중복)만 지원합니다")
    for cost in (w["blueprint"]["craft_cost"], w["blueprint"]["mastery_cost"], d["craft_cost"],
                 cfg["stat_gear"]["cost"]):
        for ck in cost:
            if ck not in currencies:
                errors.append(f"비용에 알 수 없는 재화 {ck}")
    for item in cfg["investment"]["priority"]:
        if item not in ("weapon_craft", "mastery", "stat_gear"):
            errors.append(f"investment.priority: 알 수 없는 항목 {item}")

    fr = cfg["combat"].get("forced_rate")
    if fr is not None and not 0 <= fr <= 1:
        errors.append("combat.forced_rate는 0~1 또는 null")

    for pk, p in cfg["profiles"].items():
        if p["skill"] not in cfg["skills"]:
            errors.append(f"profiles.{pk}: 알 수 없는 숙련 {p['skill']}")
            continue
        rates = cfg["skills"][p["skill"]]["base_rates"]
        for ck in contents:
            if ck not in rates:
                errors.append(f"skills.{p['skill']}.base_rates에 {ck}가 없습니다")
        for ck, c in contents.items():
            need = max(c["minutes"]["success"], c["minutes"]["fail"])
            if p["session_minutes"] < need:
                errors.append(f"profiles.{pk}: 회차 {p['session_minutes']}분으로 {ck}(최대 {need}분)에 입장할 수 없습니다")
    if errors:
        raise ConfigError("설정 검증 실패:\n- " + "\n- ".join(errors))


def goal_content(cfg: dict) -> str:
    return next(k for k, c in cfg["contents"].items() if c.get("is_goal"))
