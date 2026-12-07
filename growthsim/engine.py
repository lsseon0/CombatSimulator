"""단일 플레이어 성장 루프.

계정 상태: 여정 XP·레벨, 어빌리티 포인트, 공용 어빌리티, 설계도, 최초 클리어 플래그, 재화 장부.
캐릭터 상태: 전용 어빌리티, 무기 제작, 숙련 단계, 스탯 장비.
"""
from __future__ import annotations

import random
from collections import Counter

from .config import goal_content

STATS = ("attack", "survival")


class Ledger:
    """재화 장부. 모든 증감을 기록하고 잔액과 합계가 일치하는지 검사한다."""

    def __init__(self, currencies):
        self.currencies = list(currencies)
        self.balance = {c: 0 for c in self.currencies}
        self.gained = {c: 0 for c in self.currencies}
        self.spent = {c: 0 for c in self.currencies}
        self.gained_by_source: Counter = Counter()
        self.spent_by_sink: Counter = Counter()

    def add(self, cur, amount, source):
        if amount <= 0:
            return
        self.balance[cur] += amount
        self.gained[cur] += amount
        self.gained_by_source[(cur, source)] += amount

    def can_afford(self, cost, reserve=None):
        for cur, amount in cost.items():
            need = amount + (reserve or {}).get(cur, 0)
            if self.balance[cur] < need:
                return False
        return True

    def spend(self, cost, sink):
        if not self.can_afford(cost):
            raise RuntimeError(f"재화 부족: {sink} {cost} / 잔액 {self.balance}")
        for cur, amount in cost.items():
            self.balance[cur] -= amount
            self.spent[cur] += amount
            self.spent_by_sink[(cur, sink)] += amount

    def consistent(self):
        return all(self.gained[c] - self.spent[c] == self.balance[c] and self.balance[c] >= 0
                   for c in self.currencies)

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

        self.chain = self._content_chain()
        self.goal = goal_content(cfg)
        self.weapon_mode = cfg["weapon"]["mode"]
        self.farm_target = "mastery_1" if self.weapon_mode == "blueprint" else "weapon"

        self.session = 0
        self.session_elapsed = 0
        self.ready_at: dict[str, int] = {}
        self.play_minutes = 0
        self.fail_minutes = 0
        self.attempt_no = 0
        self.attempts: Counter = Counter()
        self.fails: Counter = Counter()
        self.minutes_by_content: Counter = Counter()
        self.fail_minutes_by_content: Counter = Counter()
        self.milestones: dict[str, dict] = {}
        self.no_progress_streak = 0
        self.max_no_progress_streak = 0
        self.consecutive_fails = 0
        # 정책 상태
        self.final_tried_after_unlock = False
        self.farm_attempts_since_final = 0
        self.finished = False

    # ------------------------------------------------------------------ 상태 조회
    @property
    def char(self) -> CharacterState:
        return self.characters[self.current]

    def _content_chain(self):
        contents = self.cfg["contents"]
        chain = [k for k, c in contents.items() if c.get("requires") is None]
        while True:
            nxt = [k for k, c in contents.items() if c.get("requires") == chain[-1]]
            if not nxt:
                return chain
            chain.append(nxt[0])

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

    def goal_reached(self):
        if self.farm_target == "mastery_1":
            return self.char.mastery >= 1
        return self.char.weapon

    def goal_shortfall(self):
        """현재 목표(무기 제작/숙련 1단계)까지 부족한 재화 합. 무진척 판정에 쓴다."""
        w = self.cfg["weapon"]
        need: Counter = Counter()
        if self.weapon_mode == "blueprint":
            if not self.char.weapon:
                need.update(w["blueprint"]["craft_cost"])
            if self.char.mastery < 1:
                need.update(w["blueprint"]["mastery_cost"])
        elif not self.char.weapon:
            need.update(w["direct"]["craft_cost"])
        bal = self.account.ledger.balance
        return {c: max(0, n - bal[c]) for c, n in need.items() if n - bal[c] > 0}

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
        self.session += 1
        self.session_elapsed = 0
        self.ready_at = {}  # 가정: 재입장 대기는 회차 사이 실제 시간 경과로 해소된다.

    def remaining(self):
        return self.profile["session_minutes"] - self.session_elapsed

    # ------------------------------------------------------------------ 전투 한 번
    def attempt(self, content, forced_success=None):
        if self.finished:
            raise RuntimeError("목표를 달성해 실행이 끝났습니다")
        if not self.is_unlocked(content):
            raise RuntimeError(f"{content}: 입장 조건 미충족")
        if self.session == 0:
            self.start_session()
        c = self.cfg["contents"][content]
        before_stats = self.stats()
        before_short = sum(self.goal_shortfall().values())

        rate = self.success_rate(content)
        roll = self.combat_rng.random()  # 강제 결과에서도 한 번 소비해 스트림 정렬을 유지한다.
        success = roll < rate if forced_success is None else bool(forced_success)

        minutes = c["minutes"]["success" if success else "fail"]
        self.attempt_no += 1
        self.attempts[content] += 1
        self.play_minutes += minutes
        self.session_elapsed += minutes
        self.minutes_by_content[content] += minutes

        rewards: Counter = Counter()
        spends: list[dict] = []
        new_ms: list[str] = []
        drop = None
        if success:
            self.consecutive_fails = 0
            first = content not in self.account.first_clears
            self._grant(c.get("success_reward", {}), content, rewards)
            if first:
                self.account.first_clears.add(content)
                self._grant(c.get("first_reward", {}), content + ":first", rewards)
                sup = self.cfg["supply"]
                if sup.get("enabled") and content in sup.get("on_first_clear", {}):
                    self._grant(sup["on_first_clear"][content], content + ":supply", rewards)
                for u in c.get("first_unlocks", []):
                    if u == "blueprint" and not self.account.blueprint:
                        self.account.blueprint = True
                        rewards["blueprint"] = 1
                        self._milestone("blueprint", new_ms)
                self._milestone(f"{content}_first_clear", new_ms)
                for k, oc in self.cfg["contents"].items():
                    if oc.get("requires") == content:
                        self._milestone(f"{k}_unlock", new_ms)
            drop = self._roll_drop(content)
            if drop:
                rewards["weapon_drop"] = 1
            cd = c.get("cooldown_after_success", 0)
            if cd:
                self.ready_at[content] = self.session_elapsed + cd
            if content == self.goal:
                self._milestone("final_clear", new_ms)
                self.finished = True
        else:
            self.consecutive_fails += 1
            self.fails[content] += 1
            self.fail_minutes += minutes
            self.fail_minutes_by_content[content] += minutes

        self._apply_xp(new_ms)
        if drop:
            self.char.weapon = True
            self._milestone("weapon", new_ms)
            self._milestone("first_upgrade", new_ms)
        self._invest(spends, new_ms)

        # 정책 상태 갱신
        if content == self.goal:
            self.final_tried_after_unlock = True
            self.farm_attempts_since_final = 0
        elif len(self.chain) > 1 and content == self.chain[1]:
            self.farm_attempts_since_final += 1

        after_stats = self.stats()
        after_short = sum(self.goal_shortfall().values())
        progress = bool(new_ms) or after_stats != before_stats or after_short < before_short
        if progress:
            self.no_progress_streak = 0
        else:
            self.no_progress_streak += 1
            self.max_no_progress_streak = max(self.max_no_progress_streak, self.no_progress_streak)

        event = None
        if self.record_events:
            event = {
                "type": "attempt", "attempt": self.attempt_no, "session": self.session,
                "character": self.current, "content": content, "success": success,
                "rate": round(rate, 4), "minutes": minutes, "play_minutes": self.play_minutes,
                "rewards": dict(rewards), "spends": spends, "milestones": new_ms,
                "stats": after_stats, "journey_level": self.account.journey_level,
                "balance": dict(self.account.ledger.balance), "goal_shortfall": self.goal_shortfall(),
                "progress": progress,
            }
            self.events.append(event)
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

    def _roll_drop(self, content):
        d = self.cfg["weapon"]["direct"]
        if self.weapon_mode != "direct" or content != d["drop_source"] or d["drop_chance"] <= 0:
            return False
        if self.char.weapon:  # 무기 획득 후 희귀 무기 판정은 중단한다.
            return False
        return self.reward_rng.random() < d["drop_chance"]

    def _apply_xp(self, new_ms):
        j = self.cfg["journey"]
        level = 1 + sum(1 for t in j["xp_thresholds"] if self.account.xp >= t)
        gained = level - self.account.journey_level
        if gained > 0:
            self.account.journey_level = level
            if j.get("grant_points_from_xp"):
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
            owned = self._node_count(nk)
            wanted = seen[nk] if n["repeatable"] else 1
            if owned < wanted:
                self.account.ability_points -= 1
                (self.account.nodes if n["scope"] == "account" else self.char.nodes)[nk] += 1
                spends.append({"item": f"ability:{nk}", "cost": {"ability_points": 1}})
                self._milestone("first_upgrade", new_ms)

    def _invest_item(self, item, reserve):
        """구매 가능하면 (비용, 이름)을 돌려준다. 실제 지출은 호출 쪽에서 한다."""
        w = self.cfg["weapon"]
        ch = self.char
        led = self.account.ledger
        if item == "weapon_craft":
            if ch.weapon:
                return None
            if self.weapon_mode == "blueprint":
                if not self.account.blueprint:
                    return None
                cost = w["blueprint"]["craft_cost"]
            else:
                cost = w["direct"]["craft_cost"]
                if not cost:
                    return None
            return cost if led.can_afford(cost, reserve) else None
        if item == "mastery":
            if self.weapon_mode != "blueprint" or not ch.weapon or ch.mastery >= 1:
                return None
            cost = w["blueprint"]["mastery_cost"]
            return cost if led.can_afford(cost, reserve) else None
        if item == "stat_gear":
            if ch.stat_gear:
                return None
            cost = self.cfg["stat_gear"]["cost"]
            return cost if led.can_afford(cost, reserve) else None
        return None

    def _pending_cost(self, item):
        w = self.cfg["weapon"]
        ch = self.char
        if item == "weapon_craft" and not ch.weapon:
            return w["blueprint"]["craft_cost"] if self.weapon_mode == "blueprint" else w["direct"]["craft_cost"]
        if item == "mastery" and self.weapon_mode == "blueprint" and ch.mastery < 1:
            return w["blueprint"]["mastery_cost"]
        if item == "stat_gear" and not ch.stat_gear:
            return self.cfg["stat_gear"]["cost"]
        return {}

    def _invest(self, spends, new_ms):
        self._allocate_points(spends, new_ms)
        inv = self.cfg["investment"]
        bought = True
        while bought:
            bought = False
            reserve: Counter = Counter()
            for item in inv["priority"]:
                cost = self._invest_item(item, reserve if inv.get("reserve_for_higher_priority") else None)
                if cost is not None:
                    self.account.ledger.spend(cost, item)
                    spends.append({"item": item, "cost": dict(cost)})
                    self._apply_purchase(item, new_ms)
                    bought = True
                    break
                reserve.update(self._pending_cost(item))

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
    def choose(self):
        """docs/03 「전투 선택」 정책. 선호 순서 중 입장·대기·시간 조건을 통과한 첫 콘텐츠."""
        entry, farm, goal = self.chain[0], self.chain[1], self.goal
        pol = self.cfg["policy"]
        if entry not in self.account.first_clears:
            prefs = [entry]
        elif farm not in self.account.first_clears:
            prefs = [farm, entry]
        elif pol.get("try_final_on_unlock", True) and not self.final_tried_after_unlock:
            prefs = [goal, farm, entry]
        elif self.goal_reached():
            prefs = [goal, farm, entry]
        elif self.farm_attempts_since_final >= pol["final_retry_every_zone_attempts"]:
            prefs = [goal, farm, entry]
        else:
            prefs = [farm, entry]
        limit = pol.get("fallback_after_consecutive_fails")
        if limit and self.consecutive_fails >= limit and prefs[0] != entry:
            prefs = [entry] + [p for p in prefs if p != entry]
        for p in prefs:
            if self.is_unlocked(p) and self.is_ready(p) and self.remaining() >= self.max_minutes(p):
                return p
        return None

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
        return self.summary()

    def summary(self):
        return {
            "profile": self.profile_key,
            "milestones": self.milestones,
            "sessions": self.session,
            "play_minutes": self.play_minutes,
            "fail_minutes": self.fail_minutes,
            "attempts": dict(self.attempts),
            "fails": dict(self.fails),
            "minutes_by_content": dict(self.minutes_by_content),
            "fail_minutes_by_content": dict(self.fail_minutes_by_content),
            "max_no_progress_streak": self.max_no_progress_streak,
            "ledger": self.account.ledger.summary(),
            "ledger_ok": self.account.ledger.consistent(),
            "finished": self.finished,
        }
