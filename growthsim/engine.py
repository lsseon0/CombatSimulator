"""단일 플레이어 성장 루프.

계정 상태: 여정 XP·레벨, 어빌리티 포인트, 공용 어빌리티, 설계도, 최초 클리어 플래그, 재화 장부.
캐릭터 상태: 전용 어빌리티, 무기 제작, 숙련 단계, 스탯 장비.
"""
from __future__ import annotations

import math
import random
from collections import Counter

from .config import content_chain, goal_content


class EntryRejected(RuntimeError):
    """입장 규칙(해금·재입장 대기·회차 남은 시간)에 막힌 시도. 상태는 바뀌지 않는다."""

    def __init__(self, content, reason):
        super().__init__(f"{content}: {reason}")
        self.content = content
        self.reason = reason


def _check_amount(cur, amount, what):
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount) or amount < 0:
        raise ValueError(f"{what} {cur}: 0 이상의 유한한 수여야 합니다 (현재 {amount!r})")


class Ledger:
    """재화 장부. 모든 증감을 기록하고 잔액과 합계가 일치하는지 검사한다. 음수 지급·지출은 거절한다."""

    def __init__(self, currencies):
        self.currencies = list(currencies)
        self.balance = {c: 0 for c in self.currencies}
        self.gained = {c: 0 for c in self.currencies}
        self.spent = {c: 0 for c in self.currencies}
        self.gained_by_source: Counter = Counter()
        self.spent_by_sink: Counter = Counter()

    def _known(self, cur):
        if cur not in self.balance:
            raise KeyError(f"알 수 없는 재화 {cur!r}")

    def add(self, cur, amount, source):
        self._known(cur)
        _check_amount(cur, amount, "지급")
        if amount == 0:
            return
        self.balance[cur] += amount
        self.gained[cur] += amount
        self.gained_by_source[(cur, source)] += amount

    def can_afford(self, cost, reserve=None):
        for cur, amount in cost.items():
            self._known(cur)
            _check_amount(cur, amount, "비용")
            if self.balance[cur] < amount + (reserve or {}).get(cur, 0):
                return False
        return True

    def spend(self, cost, sink):
        if not self.can_afford(cost):  # 음수·비유한 비용은 여기서 ValueError
            raise RuntimeError(f"재화 부족: {sink} {cost} / 잔액 {self.balance}")
        for cur, amount in cost.items():
            self.balance[cur] -= amount
            self.spent[cur] += amount
            self.spent_by_sink[(cur, sink)] += amount

    def consistent(self):
        return all(self.gained[c] >= 0 and self.spent[c] >= 0 and self.balance[c] >= 0
                   and self.gained[c] - self.spent[c] == self.balance[c] for c in self.currencies)

    def summary(self):
        return {c: {"gained": self.gained[c], "spent": self.spent[c], "balance": self.balance[c]}
                for c in self.currencies}


class AccountState:
    def __init__(self, currencies):
        self.xp = 0
        self.journey_level = 1
        self.ability_points = 0
        self.nodes: Counter = Counter()
        self.blueprint = False
        self.first_clears: set[str] = set()
        self.ledger = Ledger(currencies)


class CharacterState:
    def __init__(self, name):
        self.name = name
        self.nodes: Counter = Counter()
        self.weapon = False
        self.mastery = 0
        self.stat_gear = False


class Simulation:
    def __init__(self, cfg, profile, seed=0, run_index=0, record_events=True, character="char1"):
        self.cfg = cfg
        if profile not in cfg["profiles"]:
            raise KeyError(f"알 수 없는 프로필: {profile}")
        self.profile_key = profile
        self.profile = cfg["profiles"][profile]
        self.base_rates = cfg["skills"][self.profile["skill"]]["base_rates"]
        # 전투 판정과 보상 추첨의 난수 스트림을 분리한다. 문자열 시드는 실행 간 재현된다.
        self.combat_rng = random.Random(f"{seed}|{run_index}|combat")
        self.reward_rng = random.Random(f"{seed}|{run_index}|reward")
        self.record_events = record_events
        self.events: list[dict] = []

        self.account = AccountState(cfg["currencies"])
        self.characters = {character: CharacterState(character)}
        self.current = character
        lo = cfg["growth"]["initial_loadout"]
        self.char.weapon = lo["weapon"]
        self.char.mastery = lo["mastery"]
        self.char.stat_gear = lo["stat_gear"]

        self.chain = content_chain(cfg)
        self.entry, self.farm = self.chain[0], self.chain[1]
        self.goal = goal_content(cfg)
        # 콘텐츠 ID와 무관한 역할 이름. 마일스톤과 집계는 역할로 기록한다.
        self.role = {self.entry: "intro", self.farm: "farm", self.goal: "goal"}
        g = cfg["growth"]
        self.frozen = g["frozen"]
        self.farming_policy = cfg["policy"]["farming"]
        w = cfg["weapon"]
        self.weapon_mode = w["mode"]
        self.direct_acq = w["direct"]["acquisition"]
        self.can_craft_direct = self.weapon_mode == "direct" and self.direct_acq in ("craft", "hybrid")
        self.can_drop = self.weapon_mode == "direct" and self.direct_acq in ("drop", "hybrid")
        self.farm_target = "mastery_1" if self.weapon_mode == "blueprint" else "weapon"

        self.session = 0
        self.session_elapsed = 0
        self.session_used: list = []
        self.ready_at: dict[str, float] = {}
        self.play_minutes = 0
        self.fail_minutes = 0
        self.attempt_no = 0
        self.attempts: Counter = Counter()
        self.fails: Counter = Counter()
        self.minutes_by_content: Counter = Counter()
        self.fail_minutes_by_content: Counter = Counter()
        self.choice_reasons: Counter = Counter()
        self.last_choice: dict | None = None
        self.first_attempt: dict[str, dict] = {}
        self.shortfall_attempts: Counter = Counter()   # 시도 직전 해당 재화가 부족했던 시도 수
        self.short_resolved_at: dict[str, int] = {}    # 재화별 부족이 마지막으로 해소된 시도 번호
        self.goal_bottleneck = None
        self.milestones: dict[str, dict] = {}
        self.no_progress_streak = 0
        self.max_no_progress_streak = 0
        self.consecutive_fails = 0
        self.final_tried_after_unlock = False
        self.farm_attempts_since_final = 0
        self.finished = False

    # ------------------------------------------------------------------ 상태 조회
    @property
    def char(self) -> CharacterState:
        return self.characters[self.current]

    def stats(self):
        nodes = self.cfg["abilities"]["nodes"]
        out = {"attack": 0, "survival": 0}
        for counter in (self.account.nodes, self.char.nodes):
            for nk, cnt in counter.items():
                n = nodes[nk]
                out[n["stat"]] += n["value"] * cnt
        w = self.cfg["weapon"]
        if self.char.weapon:
            out["attack"] += w["blueprint"]["craft_attack"] if self.weapon_mode == "blueprint" else w["direct"]["attack"]
        if self.weapon_mode == "blueprint":
            out["attack"] += w["blueprint"]["mastery_attack"] * self.char.mastery
        if self.char.stat_gear:
            out["survival"] += self.cfg["stat_gear"]["survival"]
        return out

    def success_rate(self, content):
        cb = self.cfg["combat"]
        if cb.get("forced_rate") is not None:
            return cb["forced_rate"]
        s = self.stats()
        rate = self.base_rates[content] + cb["per_stat_pp"] * (s["attack"] + s["survival"])
        return min(cb["max_rate"], max(cb["min_rate"], rate))

    def is_unlocked(self, content):
        req = self.cfg["contents"][content].get("requires")
        return req is None or req in self.account.first_clears

    def is_ready(self, content):
        return self.session_elapsed >= self.ready_at.get(content, 0)

    def max_minutes(self, content):
        m = self.cfg["contents"][content]["minutes"]
        return max(m["success"], m["fail"])

    def remaining(self):
        return self.profile["session_minutes"] - self.session_elapsed

    def entry_block(self, content):
        """입장할 수 없으면 이유, 가능하면 None. 콘텐츠 선택과 실제 시도가 같은 규칙을 쓴다.
        회차를 시작하기 전(session 0)에는 새 회차 기준으로 판단한다."""
        if content not in self.cfg["contents"]:
            return "없는 콘텐츠"
        if self.finished:
            return "목표를 달성해 실행이 끝났습니다"
        if not self.is_unlocked(content):
            return "입장 조건 미충족"
        if self.session == 0:
            return None if self.profile["session_minutes"] >= self.max_minutes(content) else "회차 시간 부족"
        if not self.is_ready(content):
            return f"재입장 대기 중 (회차 {self.ready_at[content]}분까지)"
        if self.remaining() < self.max_minutes(content):
            return f"회차 남은 시간 {self.remaining()}분 < 최대 소요 {self.max_minutes(content)}분"
        return None

    def goal_reached(self):
        if self.frozen:  # 성장 고정 실험: 더 얻을 성능이 없으므로 목표 도전 단계로 본다.
            return True
        if self.farm_target == "mastery_1":
            return self.char.mastery >= 1
        return self.char.weapon

    def goal_shortfall(self):
        """현재 목표(무기 제작/숙련 1단계)까지 부족한 재화. 드롭 전용은 재화 목표가 없다."""
        w = self.cfg["weapon"]
        need: Counter = Counter()
        if self.weapon_mode == "blueprint":
            if not self.char.weapon:
                need.update(w["blueprint"]["craft_cost"])
            if self.char.mastery < 1:
                need.update(w["blueprint"]["mastery_cost"])
        elif self.can_craft_direct and not self.char.weapon:
            need.update(w["direct"]["craft_cost"])
        if self.frozen:
            return {}
        bal = self.account.ledger.balance
        return {c: n - bal[c] for c, n in need.items() if n - bal[c] > 0}

    def expected_success_reward(self, content):
        c = self.cfg["contents"][content]
        r = Counter(c["success_reward"])
        if content not in self.account.first_clears:
            r.update(c["first_reward"])
            sup = self.cfg["supply"]
            if sup["enabled"]:
                r.update(sup["on_first_clear"].get(content, {}))
        return r

    # ------------------------------------------------------------------ 기록
    def _milestone(self, name, collected):
        if name in self.milestones:
            return
        self.milestones[name] = {"attempt": self.attempt_no, "session": self.session,
                                 "minutes": self.play_minutes, "character": self.current}
        collected.append(name)

    # ------------------------------------------------------------------ 캐릭터
    def switch_character(self, name):
        if name not in self.characters:
            self.characters[name] = CharacterState(name)
        self.current = name
        if self.record_events:
            self.events.append({"type": "switch_character", "character": name,
                                "play_minutes": self.play_minutes})
        spends, ms = [], []
        self._invest(spends, ms)
        return spends

    # ------------------------------------------------------------------ 회차
    def start_session(self):
        if self.session:
            self.session_used.append(self.session_elapsed)
        self.session += 1
        self.session_elapsed = 0
        self.ready_at = {}  # 가정: 재입장 대기는 회차 사이 실제 시간 경과로 해소된다.

    def close(self):
        """현재 회차 사용 시간을 기록한다(배치 위반 집계용)."""
        if self.session and len(self.session_used) < self.session:
            self.session_used.append(self.session_elapsed)

    # ------------------------------------------------------------------ 전투 한 번
    def attempt(self, content, forced_success=None):
        """입장 규칙을 지키는 시도. 막히면 EntryRejected를 내고 시간·재화·난수 상태를 바꾸지 않는다."""
        reason = self.entry_block(content)
        if reason:
            raise EntryRejected(content, reason)
        if self.session == 0:
            self.start_session()
        rate = self.success_rate(content)
        roll = self.combat_rng.random()  # 강제 결과에서도 한 번 소비해 스트림 정렬을 유지한다.
        success = roll < rate if forced_success is None else bool(forced_success)
        role = self.role[content]
        if role not in self.first_attempt:
            self.first_attempt[role] = {"rate": rate, "success": success, "session": self.session,
                                        "minutes_before": self.play_minutes}
        for cur in self.goal_shortfall():
            self.shortfall_attempts[cur] += 1
        return self._resolve(content, success, rate, timed=True)

    def simulate_isolated_success(self, content):
        """획득 단위 실험 전용 경로: 회차·대기·시간 예산을 적용하지 않고 성공 1회의 보상·드롭·투자만 처리한다.
        플레이 시간과 시도 횟수에 넣지 않으며 전투 난수도 소비하지 않는다."""
        if content not in self.cfg["contents"]:
            raise KeyError(content)
        return self._resolve(content, True, 1.0, timed=False)

    def _resolve(self, content, success, rate, timed):
        c = self.cfg["contents"][content]
        before_stats = self.stats()
        before_short = sum(self.goal_shortfall().values())
        minutes = c["minutes"]["success" if success else "fail"] if timed else 0
        if timed:
            self.attempt_no += 1
            self.attempts[content] += 1
            self.play_minutes += minutes
            self.session_elapsed += minutes
            self.minutes_by_content[content] += minutes

        rewards: Counter = Counter()
        spends: list[dict] = []
        new_ms: list[str] = []
        drop = False
        if success:
            self.consecutive_fails = 0
            first = content not in self.account.first_clears
            self._grant(c["success_reward"], content, rewards)
            if first:
                self.account.first_clears.add(content)
                self._grant(c["first_reward"], content + ":first", rewards)
                sup = self.cfg["supply"]
                if sup["enabled"] and content in sup["on_first_clear"]:
                    self._grant(sup["on_first_clear"][content], content + ":supply", rewards)
                for u in c.get("first_unlocks", []):
                    if u == "blueprint" and not self.account.blueprint:
                        self.account.blueprint = True
                        rewards["blueprint"] = 1
                        self._milestone("blueprint", new_ms)
                if content != self.goal:
                    self._milestone(f"{self.role[content]}_first_clear", new_ms)
                for k, oc in self.cfg["contents"].items():
                    if oc.get("requires") == content:
                        self._milestone(f"{self.role[k]}_unlock", new_ms)
            drop = self._roll_drop(content)
            if drop:
                rewards["weapon_drop"] = 1
            cd = c.get("cooldown_after_success", 0)
            if cd and timed:
                self.ready_at[content] = self.session_elapsed + cd
            if content == self.goal:
                self._milestone("final_clear", new_ms)
                self.finished = True
        else:
            self.consecutive_fails += 1
            self.fails[content] += 1
            self.fail_minutes += minutes
            self.fail_minutes_by_content[content] += minutes

        self._apply_xp()
        if drop:
            self.char.weapon = True
            self._milestone("weapon", new_ms)
            self._milestone("first_upgrade", new_ms)
        self._invest(spends, new_ms)

        if timed:
            if content == self.goal:
                self.final_tried_after_unlock = True
                self.farm_attempts_since_final = 0
            elif content == self.farm:
                self.farm_attempts_since_final += 1

        after_stats = self.stats()
        short_now = self.goal_shortfall()
        after_short = sum(short_now.values())
        if timed:
            self._track_bottleneck(short_now)
        progress = bool(new_ms) or after_stats != before_stats or after_short < before_short
        if progress:
            self.no_progress_streak = 0
        else:
            self.no_progress_streak += 1
            self.max_no_progress_streak = max(self.max_no_progress_streak, self.no_progress_streak)

        event = None
        if self.record_events:
            event = {
                "type": "attempt" if timed else "isolated_success", "attempt": self.attempt_no,
                "choice": self.last_choice if timed else None,
                "session": self.session, "character": self.current, "content": content, "success": success,
                "rate": round(rate, 4), "minutes": minutes, "play_minutes": self.play_minutes,
                "rewards": dict(rewards), "spends": spends, "milestones": new_ms,
                "stats": after_stats, "journey_level": self.account.journey_level,
                "balance": dict(self.account.ledger.balance), "goal_shortfall": self.goal_shortfall(),
                "progress": progress,
            }
            self.events.append(event)
        self.last_choice = None
        return {"success": success, "minutes": minutes, "rewards": dict(rewards),
                "spends": spends, "milestones": new_ms, "event": event}

    def _grant(self, reward, source, collected):
        for key, amount in reward.items():
            if not amount:
                continue
            if key == "xp":
                self.account.xp += amount
            elif key == "ability_points":
                self.account.ability_points += amount
            else:
                self.account.ledger.add(key, amount, source)
            collected[key] += amount

    def _track_bottleneck(self, short_now):
        """목표 비용의 재화마다 부족이 마지막으로 해소된 시점을 기록하고, 목표 도달 시 가장 늦게 풀린 재화를 병목으로 남긴다."""
        for cur in self._goal_cost_currencies():
            if cur not in short_now and cur not in self.short_resolved_at:
                self.short_resolved_at[cur] = self.attempt_no
            elif cur in short_now:
                self.short_resolved_at.pop(cur, None)
        if self.goal_bottleneck is None and self.goal_reached() and not self.frozen and self.short_resolved_at:
            last = max(self.short_resolved_at.values())
            self.goal_bottleneck = "+".join(sorted(c for c, t in self.short_resolved_at.items() if t == last))

    def _goal_cost_currencies(self):
        w = self.cfg["weapon"]
        if self.weapon_mode == "blueprint":
            return [c for c, n in {**w["blueprint"]["craft_cost"], **w["blueprint"]["mastery_cost"]}.items() if n > 0]
        if self.can_craft_direct:
            return [c for c, n in w["direct"]["craft_cost"].items() if n > 0]
        return []

    def _roll_drop(self, content):
        d = self.cfg["weapon"]["direct"]
        if self.frozen:
            return False
        if not self.can_drop or content != d["drop_source"] or d["drop_chance"] <= 0:
            return False
        if self.char.weapon:  # 무기 획득 후 희귀 무기 판정은 중단한다.
            return False
        return self.reward_rng.random() < d["drop_chance"]

    def _apply_xp(self):
        j = self.cfg["journey"]
        level = 1 + sum(1 for t in j["xp_thresholds"] if self.account.xp >= t)
        gained = level - self.account.journey_level
        if gained > 0:
            self.account.journey_level = level
            if j["grant_points_from_xp"]:
                self.account.ability_points += gained * j["points_per_threshold"]

    # ------------------------------------------------------------------ 투자
    def _node_count(self, nk):
        n = self.cfg["abilities"]["nodes"][nk]
        return (self.account.nodes if n["scope"] == "account" else self.char.nodes)[nk]

    def _allocate_points(self, spends, new_ms):
        nodes = self.cfg["abilities"]["nodes"]
        seen: Counter = Counter()
        for nk in self.cfg["abilities"]["allocation_order"]:
            seen[nk] += 1
            if self.account.ability_points <= 0:
                return
            n = nodes[nk]
            wanted = seen[nk] if n["repeatable"] else 1
            if self._node_count(nk) < wanted:
                self.account.ability_points -= 1
                (self.account.nodes if n["scope"] == "account" else self.char.nodes)[nk] += 1
                spends.append({"item": f"ability:{nk}", "cost": {"ability_points": 1}})
                self._milestone("first_upgrade", new_ms)

    def _pending_cost(self, item):
        """아직 하지 않았고 이 모드에서 가능한 투자 항목의 비용. 불가능하면 None."""
        w = self.cfg["weapon"]
        ch = self.char
        if item == "weapon_craft" and not ch.weapon:
            if self.weapon_mode == "blueprint":
                return w["blueprint"]["craft_cost"]
            return w["direct"]["craft_cost"] if self.can_craft_direct else None
        if item == "mastery" and self.weapon_mode == "blueprint" and ch.mastery < 1:
            return w["blueprint"]["mastery_cost"]
        if item == "stat_gear" and not ch.stat_gear:
            return self.cfg["stat_gear"]["cost"]
        return None

    def _prerequisite_met(self, item):
        if item == "weapon_craft" and self.weapon_mode == "blueprint":
            return self.account.blueprint
        if item == "mastery":
            return self.char.weapon
        return True

    def _invest(self, spends, new_ms):
        if self.frozen:  # 고정 조건 실험: 어빌리티·제작·숙련·장비 투자를 하지 않는다.
            return
        self._allocate_points(spends, new_ms)
        inv = self.cfg["investment"]
        bought = True
        while bought:
            bought = False
            reserve: Counter = Counter()
            for item in inv["priority"]:
                cost = self._pending_cost(item)
                if cost is None:
                    continue
                res = reserve if inv["reserve_for_higher_priority"] else None
                if self._prerequisite_met(item) and self.account.ledger.can_afford(cost, res):
                    self.account.ledger.spend(cost, item)
                    spends.append({"item": item, "cost": dict(cost)})
                    self._apply_purchase(item, new_ms)
                    bought = True
                    break
                reserve.update(cost)

    def _apply_purchase(self, item, new_ms):
        ch = self.char
        if item == "weapon_craft":
            ch.weapon = True
            self._milestone("weapon", new_ms)
        elif item == "mastery":
            ch.mastery = 1
            self._milestone("mastery_1", new_ms)
        elif item == "stat_gear":
            ch.stat_gear = True
            self._milestone("stat_gear", new_ms)
        self._milestone("first_upgrade", new_ms)

    # ------------------------------------------------------------------ 정책
    def preferences(self):
        """docs/03 「전투 선택」 정책의 선호 순서와 상태 이름."""
        entry, farm, goal = self.entry, self.farm, self.goal
        pol = self.cfg["policy"]
        if entry not in self.account.first_clears:
            return "entry_first_clear", [entry]
        if farm not in self.account.first_clears:
            return "farm_first_clear", [farm, entry]
        if pol["try_final_on_unlock"] and not self.final_tried_after_unlock:
            return "final_on_unlock", [goal, farm, entry]
        if self.goal_reached():
            return "goal_reached", [goal, farm, entry]
        if self.farm_attempts_since_final >= pol["final_retry_every_zone_attempts"]:
            return "final_retry", [goal, farm, entry]
        return "farming", [farm, entry]

    def expected_minutes(self, content):
        p = self.success_rate(content)
        m = self.cfg["contents"][content]["minutes"]
        return p * m["success"] + (1 - p) * m["fail"]

    def efficiency_scores(self, candidates, shortfall):
        """기대효율 점수 = 성공률 × Σ min(다음 성공 보상, 부족량) ÷ 기대 소요 시간(성공·실패 반영).
        부족량을 넘는 보상과 이미 받은 최초 보상은 세지 않는다(expected_success_reward가 첫 성공 전만 최초 보상 포함)."""
        out = {}
        for c in candidates:
            reward = self.expected_success_reward(c)
            units = sum(min(reward.get(cur, 0), need) for cur, need in shortfall.items())
            out[c] = self.success_rate(c) * units / self.expected_minutes(c)
        return out

    def choose(self):
        """다음 콘텐츠를 고르고 이유를 last_choice에 남긴다. 입장 불가 콘텐츠는 후보에서 뺀다."""
        state, prefs = self.preferences()
        limit = self.cfg["policy"]["fallback_after_consecutive_fails"]
        if limit and self.consecutive_fails >= limit and prefs[0] != self.entry:
            prefs = [self.entry] + [p for p in prefs if p != self.entry]
        open_ = [p for p in prefs if self.entry_block(p) is None]
        if not open_:
            self.last_choice = None
            return None
        choice, reason, scores = open_[0], f"rule:{state}", None
        # 파밍 단계(최종 보스 차례가 아님)에서만 보상 기반 선택을 한다. 최종 보스 우선권은 그대로다.
        if state == "farming":
            short = self.goal_shortfall()
            farm_open = [p for p in open_ if p != self.goal]
            if self.farming_policy == "expected_efficiency":
                if not short:
                    # 재화 목표가 없는 드롭 전용(또는 재화가 이미 충분): 드롭과 재화는 단위가 달라 점수를 매기지 않는다.
                    reason = "efficiency:drop_only_fallback" if self.can_drop and not self.can_craft_direct \
                        else "efficiency:no_shortfall_fallback"
                else:
                    scores = self.efficiency_scores(farm_open, short)
                    best = max(scores.values(), default=0.0)
                    if best <= 0:
                        reason = "efficiency:no_useful_content_fallback"
                    else:
                        # 동점(1e-12 이내)은 규칙 정책의 선호 순서(파밍 → 입문)를 따른다.
                        tied = [c for c in farm_open if best - scores[c] <= 1e-12]
                        choice = tied[0]
                        reason = "efficiency:best" if len(tied) == 1 else "efficiency:tie_rule_order"
            elif short:
                useful = [p for p in open_ if any(self.expected_success_reward(p).get(cur, 0) > 0 for cur in short)]
                if useful:
                    choice = useful[0]
                    reason = "rule:shortfall_redirect" if useful[0] != open_[0] else "rule:farming"
        if reason == "rule:shortfall_redirect":
            self.choice_reasons["shortfall_redirect"] += 1
        self.choice_reasons[reason] += 1
        self.last_choice = {"policy": self.farming_policy, "state": state, "reason": reason, "content": choice,
                            "open": open_, "shortfall": self.goal_shortfall() if state == "farming" else None,
                            "scores": {k: round(v, 6) for k, v in scores.items()} if scores else None}
        return choice

    def run(self, max_sessions):
        while self.session < max_sessions and not self.finished:
            self.start_session()
            while not self.finished:
                content = self.choose()
                if content is None:
                    break
                self.attempt(content)
            if self.record_events:
                self.events.append({"type": "session_end", "session": self.session,
                                    "used": self.session_elapsed, "unused": self.remaining(),
                                    "play_minutes": self.play_minutes})
        self.close()
        return self.summary()

    def summary(self):
        budget = self.profile["session_minutes"]
        return {
            "profile": self.profile_key,
            "milestones": self.milestones,
            "sessions": self.session,
            "session_used": list(self.session_used),
            "session_budget_violations": sum(1 for u in self.session_used if u > budget),
            "play_minutes": self.play_minutes,
            "fail_minutes": self.fail_minutes,
            "attempts": dict(self.attempts),
            "fails": dict(self.fails),
            "minutes_by_content": dict(self.minutes_by_content),
            "fail_minutes_by_content": dict(self.fail_minutes_by_content),
            "choice_reasons": dict(self.choice_reasons),
            "first_attempt": self.first_attempt,
            "shortfall_attempts": dict(self.shortfall_attempts),
            "end_shortfall": self.goal_shortfall(),
            "goal_bottleneck": self.goal_bottleneck,
            "farming_policy": self.farming_policy,
            "max_no_progress_streak": self.max_no_progress_streak,
            "ledger": self.account.ledger.summary(),
            "ledger_ok": self.account.ledger.consistent(),
            "finished": self.finished,
        }
