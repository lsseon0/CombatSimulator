"""growth-pack/3 캠페인 엔진: 액터, 액션(발동 기회 기록), 진행 이정표, 캠페인 회차(NG+).

GrowthSim(growth-pack/1·2)을 확장한다. 액터 수·이정표 수·최대 회차는 팩 데이터에서만 읽는다.

용어
- 액터: 선택·육성·동료 배정이 가능한 캐릭터. 원형(archetype, 팩 데이터)과 성장 상태(습득 액션·노드·장비·장착,
  엔진 상태)를 나눈다. 계정은 액터 해금 권한만 갖고, 액터마다 상태를 따로 둔다.
- 평가 대상 액터: 목표를 판정하는 액터. 조작 액터를 바꿔도 바뀌지 않는다(목표에 actor를 적으면 그 액터).
- 캠페인 회차: 한 바퀴를 완료한 뒤 다시 도는 NG+. 플레이 세션(회차 번호 session)이나 배치 표본과 다르다.
  완료 자격을 확인한 뒤 start_next_cycle()로 명시적으로 시작한다.
- 액션: 발동 기회 → 선행 조건 → 자원·재사용 대기 → 효과 → 실패·취소. 전투 성공률과 시간은 바꾸지 않는다
  (스킬 습득은 조작 숙련·기본 성공률을 올리지 않는다). 같은 시도의 발동 기회는 시드와 시도 번호로만 정해져
  장착이 달라도 같다.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict

from .growth import NEG_EPS, GrowthSim, _max_time
from .pack import PackError, check, check_all, cond_key, describe, unmet

ROLE_PLAYER, ROLE_ALLY = "player", "ally"
ACTION_STATUSES = ("used", "unused", "no_opportunity", "not_equipped", "not_learned", "not_evaluated")
ACTION_STATUS_LABELS = {"used": "실제 사용", "unused": "기회 있었지만 미사용", "no_opportunity": "기회 없음(미배치 포함)",
                        "not_equipped": "미장착", "not_learned": "미습득", "not_evaluated": "기회 기록 없음(평가 안 함)"}
CYCLE_MARK = "@cycle"
EXPIRE_SRC = "@expire"                 # 41차: 회차 진입 때 초기화되어 사라진 재고(소멸)
EXCHANGE_SRC = "@exchange"                    # 회차 전환 환전 장부 행의 출처·사용처 ID
ADJUST_SRC = "@experiment_adjust"             # 실험 전용 재고 조정 거래(40차 H·E5). 생산이 아니다
OPP_REF = "@opp"                              # 활동 기록의 발동 기회 참조 (OPP_REF, 시드, 표본 번호, 시도 번호)


class _ActorView:
    """특정 액터 기준 조건 판정. 계정 상태(클리어·재화·아이템·레벨·이정표·회차)는 공유, 액터 상태는 그 액터의 것."""

    def __init__(self, sim, actor):
        self.sim, self.a = sim, actor

    def __getattr__(self, name):
        return getattr(self.sim, name)

    def invested(self, iid):
        return iid in self.sim.acc_done or iid in self.sim.char[self.a]["done"]

    def has_gear(self, g):
        return g in self.sim.char[self.a]["gear"]

    def item_level(self, slot):
        g = self.sim.char[self.a]["equipped"].get(slot)
        return self.sim.gear_defs[g]["ilvl"] if g else 0

    def learned(self, x):
        return x in self.sim.char[self.a]["learned"]

    def equipped_action(self, x):
        return self.sim.is_equipped(self.a, x)

    def learned_count(self, kind):
        return self.sim.learned_count_of(self.a, kind)

    def mod_equipped(self, iid):
        return self.sim.mod_equipped_of(self.a, iid)


def _flat_conds(conds):
    for c in conds or []:
        if c.get("type") == "any":
            yield from _flat_conds(c.get("of"))
        else:
            yield c


def run_index_of(sim):
    return sim.run_index


class CampaignSim(GrowthSim):
    # ------------------------------------------------------------ 초기화
    def _init_extra(self):
        p = self.pack
        d = p["policies"]["defaults"]
        st = self.settings
        self.actors = p["actors"]
        self.actions = p["actions"]
        self.party = p["party"]
        self.camp = p["campaign"]
        self.builds = p["builds"]
        self.otypes = p["opportunity_types"]
        groups = p["policies"].get("groups") or {}
        # 사전 배정 그룹(원정 팩): 표본 번호로 그룹을 정한다(설정 group이 있으면 그 그룹만). 목표는 자기 그룹 표본으로만 판정.
        self.group = None
        if groups:
            self.group = st.get("group") or list(groups)[run_index_of(self) % len(groups)]
            if self.group not in groups:
                raise PackError(f"정의되지 않은 사전 배정 그룹: {self.group}")
        gdef = groups.get(self.group) or {}
        self.plan_id = st.get("actor_plan") or gdef.get("actor_plan") or d["actor_plan"]
        if self.plan_id not in p["policies"]["actor_plans"]:
            raise PackError(f"정의되지 않은 액터 배치 계획: {self.plan_id}")
        self.actor_plan = p["policies"]["actor_plans"][self.plan_id]
        self.max_cycles = min(self.camp["max_cycles"], st.get("max_cycles") or d.get("max_cycles") or self.camp["max_cycles"])
        self.auto_next = d.get("auto_next_cycle", True)
        # 회차 전환 시점(가상 정책): 완료 자격 + (이번 회차 목표가 모두 끝남 또는 자격 충족 후 linger분 경과)
        self.linger = (st.get("cycle_linger_minutes") if st.get("cycle_linger_minutes") is not None
                       else d.get("cycle_linger_minutes", 0))
        self.control = self.profile.get("timing", 0.6)        # 코호트 조작 숙련(스킬 습득과 무관)
        self.cycle = 1
        self.cycle_starts = {1: 0.0}
        self.cycle_ready = {}                  # 회차 -> 완료 자격 첫 충족 시각
        self.cycle_clear = {}                  # 이번 회차 클리어(회차 초기화 콘텐츠)
        self.cycle_once = set()                # (규칙, 회차): 회차 한정 보상 지급
        self.cycle_clear_log = defaultdict(dict)   # 회차 -> {콘텐츠: 첫 클리어 시각}
        self.ms = {1: {}}                      # 회차 -> {이정표: 시각}
        self.reset_contents = {c for c, cd in self.contents.items() if cd.get("cycle_reset")}
        self.actor_unlocks = {}
        for a in self.char:
            self.char[a].update(learned=set(), loadout={"actives": [], "variant": None}, equip_hist=set(),
                                mod_equip={})
        self.companions = []
        self.learn_log = {}                    # (액터, 액션) -> 처음 습득한 시각
        self.loadout_log = []                  # (분, 액터, 액티브 목록, 변형) 장착이 바뀔 때마다
        self.overflow_log = []                 # (분, 재화, 상한 때문에 받지 못한 양)
        self.post_detail = defaultdict(list)   # "액터|개조" -> 장착 후 참가 활동 3번의 (기회, 시도, 성공)
        self.build = {}
        self.track = {a: {i: {"prereq_met": None, "investable": None, "invested": None} for i in self.invs}
                      for a in self.actors}
        self.cond_by = {a: {i: {} for i in self.invs} for a in self.actors}
        self.act = defaultdict(Counter)        # (회차, 역할, 액터, 액션) -> 기록
        self.effects = Counter()               # (회차, 역할, 액터, 효과) -> 성공 수
        self.slots_eval = Counter()            # 회차 -> 발동 기회를 평가한 슬롯 수
        self.slots_noopp = Counter()           # 회차 -> 발동 기회 기록이 없는 슬롯 수
        self.horizontal = {"controls": [], "companions": [], "builds": [], "actor_unlocks": []}
        self.overflow = Counter()              # (회차, 재화) -> 재고 상한으로 받지 못한 양
        self.exchanged = Counter()             # (회차, from, to) -> 환전으로 만든 양
        # 장부 행마다 그 행이 생긴 회차 ID(ledger_in/out과 같은 순서). 시각으로 회차를 추정하지 않는다:
        # 회차 종료 활동과 다음 회차 시작이 같은 시각이어도 종료 보상은 그 회차 유입이다.
        self.ledger_cyc_in, self.ledger_cyc_out = [], []
        self.mismatch_by_cycle = Counter()     # (회차, 사유 종류) -> 고정 활동 재생에서 맞지 않은 슬롯 수
        self.cycle_open = {1: Counter(self.opening)}   # 회차 -> 기초 잔고(전환 직전 재고, 환전 전)
        self.cycle_close = {}                  # 회차 -> 기말 잔고(전환 직전)
        self.actions_by = {}
        kind_rank = {"signature": 0, "active": 1, "variant": 2}
        order = {x: i for i, x in enumerate(self.actions)}
        for a in self.actors:
            by = defaultdict(list)
            for x, xd in self.actions.items():
                if xd["actor"] == a:
                    by[xd["trigger"]].append(x)
            for t in by:
                by[t].sort(key=lambda x: (1 if self.actions[x].get("requires") else 0,
                                          kind_rank[self.actions[x]["kind"]], order[x]))
            self.actions_by[a] = dict(by)
        start = self._plan_for(1)["control"]
        if not self.actors[start].get("start_choice"):
            raise PackError(f"1회차 조작 액터 {start}는 시작 선택 액터(start_choice)여야 합니다")
        self.main = st.get("evaluation_actor") or gdef.get("evaluation_actor") or d.get("evaluation_actor") or start
        self._init_expedition(gdef)
        self.active = start
        self.control_start = start
        self.inv_track = self.track[self.main]
        self.cond_met = self.cond_by[self.main]
        self._unlock_actor(start, "시작 선택")

    # ------------------------------------------------------------ 조건 보기
    def cleared(self, c):
        return c in self.cycle_clear if c in self.reset_contents else c in self.first_clear

    def milestone(self, m):
        return m in self.ms[self.cycle]

    def cycle_no(self):
        return self.cycle

    def actor_unlocked(self, a):
        return a in self.actor_unlocks

    def learned(self, x):
        return x in self.char[self.active]["learned"]

    def equipped_action(self, x):
        return self.is_equipped(self.active, x)

    def learned_count(self, kind):
        return self.learned_count_of(self.active, kind)

    def learned_count_of(self, a, kind):
        return sum(1 for x in self.char[a]["learned"] if self.actions[x]["kind"] == kind)

    def mod_equipped(self, iid):
        return self.mod_equipped_of(self.active, iid)

    def mod_equipped_of(self, a, iid):
        """개조 장착: 기반은 습득(투자) = 상시 적용, 선택 개조(A/B)는 그 장착 묶음에 장착된 하나."""
        inv = self.invs.get(iid) or {}
        md = inv.get("mod")
        if not md or inv.get("actor") != a or iid not in self.char[a]["done"]:
            return False
        return md["kind"] == "foundation" or self.char[a]["mod_equip"].get(md["group"]) == iid

    def cleared_in_cycle(self, c):
        return c in self.cycle_clear

    def claimed_flag(self, cid):
        c = self.claims.get(cid) or {}
        if c.get("limit") == "cycle":
            return (cid, "cycle", self.cycle) in self.claim_keys
        return cid in self.claimed

    def companion_assigned(self):
        return bool(self.companions)

    def _view(self, actor=None):
        """조건 판정 보기: 조작 액터면 시뮬레이터 그대로, 다른 액터면 그 액터의 상태."""
        return self if actor in (None, self.active) else _ActorView(self, actor)

    # ------------------------------------------------------------ 액터·동료
    def _plan_for(self, cycle):
        nums = sorted(int(k) for k in self.actor_plan if k.isdigit())
        best = [n for n in nums if n <= cycle]
        if best:
            return self.actor_plan[str(best[-1])]
        return self.actor_plan.get("default") or self.actor_plan[str(nums[0])]

    def _unlock_actor(self, a, reason):
        self.actor_unlocks[a] = self.play
        ch = self.char[a]
        init = [x for x, xd in self.actions.items() if xd["actor"] == a and xd.get("initial")]
        ch["learned"].update(init)
        for x in init:
            self.learn_log.setdefault((a, x), self.play)
        self._auto_equip(a)
        self.horizontal["actor_unlocks"].append((self.cycle, self.play, a, reason))
        self._event({"type": "actor_unlock", "actor": a, "reason": reason})

    def _update_actors(self):
        changed = False
        for a, ad in self.actors.items():
            if a in self.actor_unlocks or "unlock" not in ad:
                continue
            if check_all(ad["unlock"], self._view()):
                self._unlock_actor(a, "조건 충족")
                changed = True
        return changed

    def switch_character(self, cid):
        """조작 액터 전환. 해금된 액터만, 동료로 배정된 액터는 먼저 동료에서 빼야 한다(동시 배정 금지).
        상태는 복제하지 않는다: 각 액터의 습득·장비·장착은 그대로 남고 평가 대상 액터도 그대로다."""
        if cid not in self.char:
            raise PackError(f"정의되지 않은 액터: {cid}")
        if cid not in self.actor_unlocks:
            raise PackError(f"{cid}: 해금되지 않은 액터는 조작할 수 없습니다")
        if cid in self.companions:
            raise PackError(f"{cid}: 동료로 배정된 액터는 조작자로 동시에 배정할 수 없습니다(동료 해제 후 전환)")
        if cid == self.active:
            return
        super().switch_character(cid)
        self.horizontal["controls"].append((self.cycle, self.play, cid))

    def _companion_open(self):
        return check_all(self.party.get("companion_requires", []), self._view())

    def assign_companion(self, a):
        if a not in self.actor_unlocks:
            raise PackError(f"{a}: 해금되지 않은 액터는 동료로 배정할 수 없습니다")
        if a == self.active:
            raise PackError(f"{a}: 조작 중인 액터는 동료로 동시에 배정할 수 없습니다")
        if a in self.companions:
            return
        if len(self.companions) >= self.party.get("companion_slots", 0):
            raise PackError("동료 자리가 없습니다")
        if not self._companion_open():
            raise PackError("동료 배정 조건이 아직 열리지 않았습니다")
        self.companions.append(a)
        self.horizontal["companions"].append((self.cycle, self.play, list(self.companions)))
        self._event({"type": "companion", "companions": list(self.companions)})

    def unassign_companion(self, a):
        if a in self.companions:
            self.companions.remove(a)
            self.horizontal["companions"].append((self.cycle, self.play, list(self.companions)))

    def _apply_plan(self):
        e = self._plan_for(self.cycle)
        for a, b in (e.get("builds") or {}).items():
            if self.build.get(a) != b:
                self.build[a] = b
                self.horizontal["builds"].append((self.cycle, self.play, a, b))
                if a in self.actor_unlocks:
                    self._auto_equip(a)
        c = e["control"]
        if c != self.active and c in self.actor_unlocks:
            self.unassign_companion(c)
            self.switch_character(c)
        want = [a for a in e.get("companions", []) if a in self.actor_unlocks and a != self.active]
        want = want[:self.party.get("companion_slots", 0)]
        if want != self.companions and (not want or self._companion_open()):
            for a in list(self.companions):
                if a not in want:
                    self.unassign_companion(a)
            for a in want:
                if a not in self.companions:
                    self.assign_companion(a)

    # ------------------------------------------------------------ 액션 습득·장착
    def is_equipped(self, a, x):
        xd = self.actions[x]
        ch = self.char[a]
        if x not in ch["learned"]:
            return False
        if xd["kind"] == "signature":
            return True
        if xd["kind"] == "variant":
            return ch["loadout"]["variant"] == x
        return x in ch["loadout"]["actives"]

    def equip_actions(self, a, actives, variant=None):
        """장착: 액티브는 party.active_slots개까지, 대표 액션 변형은 하나만. 습득한 그 액터의 액션만."""
        ch = self.char[a]
        slots = self.party["active_slots"]
        actives = list(actives)
        if len(actives) > slots:
            raise PackError(f"액티브는 {slots}개까지 장착합니다")
        if len(set(actives)) != len(actives):
            raise PackError("같은 액티브를 두 번 장착할 수 없습니다")
        for x in actives:
            xd = self.actions.get(x)
            if not xd or xd["actor"] != a or xd["kind"] != "active":
                raise PackError(f"{x}: {a}의 액티브가 아닙니다")
            if x not in ch["learned"]:
                raise PackError(f"{x}: 습득하지 않은 액티브")
        if isinstance(variant, (list, tuple)):
            if len(variant) > 1:
                raise PackError("같은 대표 액션의 변형은 동시에 하나만 선택합니다")
            variant = variant[0] if variant else None
        if variant is not None:
            xd = self.actions.get(variant)
            if not xd or xd["actor"] != a or xd["kind"] != "variant":
                raise PackError(f"{variant}: {a}의 대표 액션 변형이 아닙니다")
            if variant not in ch["learned"]:
                raise PackError(f"{variant}: 습득하지 않은 변형")
        new = {"actives": actives, "variant": variant}
        if new != ch["loadout"]:
            ch["loadout"] = new
            self.loadout_log.append((self.play, a, list(actives), variant))
            ch["equip_hist"].update(actives + ([variant] if variant else []))
            self._event({"type": "loadout", "actor": a, **new})

    # ------------------------------------------------------------ 빌드 준비·실용 빌드
    def build_ready(self, b):
        """빌드 준비: 빌드 데이터의 practical 조건(투자·습득)을 그 빌드의 액터가 충족."""
        bd = self.builds[b]
        return check_all(bd.get("practical", []), self._view(bd["actor"]))

    def equip_unmet(self, b):
        """실용 빌드 장착 요건(빌드 데이터 equip) 중 지금 그 빌드의 액터가 충족하지 못한 항목.
        다른 액터의 장비·장착은 보지 않는다. equip이 없는 빌드(이전 팩)는 장착 요건이 없다."""
        bd = self.builds[b]
        eq = bd.get("equip")
        if not eq:
            return []
        ch = self.char[bd["actor"]]
        out = []
        for sl, rq in (eq.get("gear") or {}).items():
            g = ch["equipped"].get(sl)
            tier = self.gear_defs[g].get("tier", 0) if g else 0
            if not g or tier < rq.get("min_tier", 0) or (rq.get("any_of") and g not in rq["any_of"]):
                out.append(f"{sl} 장비 요건 미충족" + (f"(T{rq['min_tier']} 이상)" if rq.get("min_tier") else ""))
        for x in eq.get("actives", []):
            if not self.is_equipped(bd["actor"], x):
                out.append(f"액티브 {self.actions[x]['name']} 미장착")
        allowed = eq.get("variants") or []
        if allowed and not any(self.is_equipped(bd["actor"], x) for x in allowed):
            out.append("허용 변형(" + "/".join(self.actions[x]["name"] for x in allowed) + ") 미장착")
        return out

    def build_equipped(self, b):
        return not self.equip_unmet(b)

    def _default_build(self, a):
        bs = [b for b, bd in self.builds.items() if bd["actor"] == a]
        return next((b for b in bs if self.builds[b].get("default")), bs[0] if bs else None)

    def _auto_equip(self, a):
        ch = self.char[a]
        b = self.build.get(a) or self._default_build(a)
        bd = self.builds.get(b, {}) if b else {}
        mine = [x for x, xd in self.actions.items() if xd["actor"] == a]
        act_pref = [x for x in bd.get("actives", [])] + [x for x in mine if self.actions[x]["kind"] == "active"]
        actives = []
        for x in act_pref:
            if x in ch["learned"] and x not in actives:
                actives.append(x)
        var_pref = [x for x in bd.get("variants", [])] + [x for x in mine if self.actions[x]["kind"] == "variant"]
        variant = next((x for x in var_pref if x in ch["learned"]), None)
        self.equip_actions(a, actives[:self.party["active_slots"]], variant)

    # ------------------------------------------------------------ 투자
    def _owner_here(self, inv):
        """액터 투자의 대상이 지금 투자 가능한 자리에 있는가: 조작자, 또는 동료 투자(party)면 동료도."""
        a = inv.get("actor")
        return not a or a == self.active or (inv.get("party") and a in self.companions)

    def prereq_met(self, iid):
        inv = self.invs[iid]
        if not self._owner_here(inv):
            return False
        return check_all(inv.get("requires", []), self._view())

    def _future_cycle(self, inv):
        """선행 조건에 아직 오지 않은 회차 조건(type=cycle, min > 현재 회차)이 있다: 이번 회차에는 준비할 수 없다."""
        return any(c.get("type") == "cycle" and c.get("min", 0) > self.cycle for c in inv.get("requires", []))

    def pending(self):
        # 다음 회차에야 열리는 투자는 이번 회차 목표 묶음(needs)에 넣지 않는다(얻을 수 없는 재화를 좇지 않게).
        return [i for i in self._prio() if i not in self.done and i not in self.stops and self._owner_here(self.invs[i])
                and not self._future_cycle(self.invs[i]) and not self._sibling_done(i)]

    def _sibling_done(self, iid):
        """목표 A/B 개조 중 하나를 이미 배웠으면 나머지는 목표 묶음에서 뺀다(사지 않을 투자를 위해 파밍하지 않게)."""
        md = self.invs[iid].get("mod")
        if not md or md["kind"] != "variant" or iid not in getattr(self, "goal_mods", ()):
            return False
        a = self.invs[iid]["actor"]
        return any(self.invs[x].get("mod", {}).get("group") == md["group"] and x in self.char[a]["done"]
                   for x in self.goal_mods if x != iid)

    def _tracked(self, iid):
        return False                           # 기본 엔진의 주 캐릭터 기록 대신 액터별 기록(_note)을 쓴다

    def _note(self, iid):
        inv = self.invs[iid]
        if not self._owner_here(inv):
            return
        targets = list(self.actors) if inv["scope"] == "account" else [inv.get("actor") or self.active]
        t = self.now()
        pm = self.prereq_met(iid)
        inv_ok = pm and self.affordable(iid)
        for b in targets:
            tr, cm = self.track[b][iid], self.cond_by[b][iid]
            for c in inv.get("requires", []):
                k = cond_key(c)
                if k not in cm and check(c, self._view()):
                    cm[k] = t
            if tr["prereq_met"] is None and pm:
                tr["prereq_met"] = t
            if tr["investable"] is None and inv_ok:
                tr["investable"] = t

    def invest(self, iid):
        ok = super().invest(iid)
        if ok:
            inv = self.invs[iid]
            a = inv.get("actor") or self.active
            t = self.now()
            if a != self.active and inv["scope"] == "character":
                # 동료 투자: 기본 엔진은 조작자 기록에 넣으므로 대상 액터로 옮긴다
                self.char[a]["done"][iid] = self.char[self.active]["done"].pop(iid)
            if inv.get("teaches"):
                self.char[a]["learned"].update(inv["teaches"])
                for x in inv["teaches"]:
                    self.learn_log.setdefault((a, x), self.play)
                self._auto_equip(a)
            md = inv.get("mod")
            if md and md["kind"] == "variant":
                self._equip_mod(a, iid)
            if inv.get("slot") in ("weapon_mod", "ally_order") and inv["slot"] not in self.slot_equip:
                self.slot_equip[inv["slot"]] = iid
            elif inv.get("slot") and inv.get("equip_effects"):
                # 39차 장착형 슬롯(동료 지시 등): 마지막에 산 것으로 교체. 이전 것의 비용은 돌려주지 않는다.
                prev = self.slot_equip.get(inv["slot"])
                self.slot_equip[inv["slot"]] = iid
                self._event({"type": "slot_equip", "slot": inv["slot"], "investment": iid, "replaced": prev})
            for b in (list(self.actors) if inv["scope"] == "account" else [a]):
                if self.track[b][iid]["invested"] is None:
                    self.track[b][iid]["invested"] = t
        return ok

    # ------------------------------------------------------------ 보상·수령
    def _rule_grant(self, rid, r, n_after):
        if r["when"] == "cycle_first_success":
            if self._capped(rid, r) or (rid, self.cycle) in self.cycle_once or r["content"] in self.cycle_clear:
                return None
            return r.get("grant", {}), r.get("items", [])
        return super()._rule_grant(rid, r, n_after)

    def _reward(self, content):
        first_here = content not in self.cycle_clear
        super()._reward(content)
        self._expedition_reward(content)
        if first_here:
            for rid, r in self.rules_by_content[content]:
                if r["when"] == "cycle_first_success":
                    self.cycle_once.add((rid, self.cycle))
            self.cycle_clear[content] = self.play
            self.cycle_clear_log[self.cycle][content] = self.play

    def _claim_key(self, cid):
        if self.claims[cid].get("limit") == "cycle":
            return (cid, "cycle", self.cycle)
        return super()._claim_key(cid)

    def _grant(self, source, grant, items=(), kind="rewards"):
        caps = self.camp.get("inventory_caps") or {}
        if "inventory_cap" in self.options and caps:
            g2 = {}
            for cur, n in grant.items():
                cap = caps.get(cur)
                if cap is not None and n > 0:
                    keep = min(n, max(0, cap - self.bal[cur]))
                    if n - keep:
                        self.overflow[(self.cycle, cur)] += n - keep
                        self.overflow_log.append((self.play, cur, n - keep))
                    g2[cur] = keep
                else:
                    g2[cur] = n
            grant = g2
        return super()._grant(source, grant, items, kind)


    # ------------------------------------------------------------ 원정 팩: 그룹·개조·현지 수령·조건부 지급·지역
    def _init_expedition(self, gdef):
        from . import resources
        self.classified = resources.classified(self.pack)
        first = list(gdef.get("priority_first") or [])
        if gdef:
            # 사전 배정 정책: 그룹 목표 투자를 먼저, 그 밖의 액터 개조는 일괄 구매하지 않는다.
            rest = [i for i in self.priority if i not in first and not self.invs[i].get("mod")]
            gear = [i for i in (self.pack["policies"].get("gear_first_investments") or []) if i in rest]
            if self.settings.get("choice_order") == "gear_first" and gear:
                # 장비 우선(39차): 지정한 장비 투자까지는 기존 순서, 그 뒤에 선택 성장
                k = max(rest.index(i) for i in gear) + 1
                self.priority = rest[:k] + first + rest[k:]
            else:
                self.priority = first + rest
        self.goal_mods = set(first)
        self.slot_equip = {}                   # 공용 성장 슬롯 -> 장착 투자(무기 조정·협력 지시)
        self.cur_region = None
        self.region_visits = Counter()         # (회차, 지역) -> 진입 횟수(직전 활동과 다른 지역에서 시작)
        self.region_minutes = Counter()        # (회차, 지역) -> 그 지역 활동에 쓴 플레이 분(실패 포함)
        self.site_ok = set()                   # (수령 ID, 회차): 현지 활동 성공 정산에서 생긴 미수령 자격
        self.cg_by_content = defaultdict(list)
        self.cg_manual = []
        for iid, inv in self.invs.items():
            for k, cg in enumerate(inv.get("grants_on") or []):
                if cg["method"] == "activity_success":
                    for c in cg["contents"]:
                        self.cg_by_content[c].append((iid, k, cg))
                else:
                    self.cg_manual.append((iid, k, cg))
        self.cg_done = set()                   # (투자, 번호, 회차)
        self.mod_stats = defaultdict(Counter)  # (회차, 액터, 개조·슬롯 투자) -> 표지·소비·만료·효과
        self.mod_hist = []                     # (분, 액터, 묶음, 장착 개조)
        self.post_equip = defaultdict(list)    # "액터|개조" -> 장착 후 참가 활동 3번의 (후속 기회, 후속 성공)

    def _explore_candidates(self, open_):
        # 원정 선택 전장은 부족분이 있을 때만 고른다(빈 시간에 처음 가 보기 대상이 아니다).
        if not self.classified:
            return open_
        return [c for c in open_ if not self.contents[c].get("pattern")]

    def _order_hold(self, iid):
        """장비 우선(40차 F): 지정한 장비 투자가 「임박」(비용 말고는 조건을 다 갖춤)하면, 그 미완료 장비 비용과
        같은 재화를 쓰는 선택 성장 결제를 미룬다. 장비가 보유품·사건·회차로 막혀 있으면 미루지 않는다(영구 대기 방지)."""
        if self.settings.get("choice_order") != "gear_first" or iid not in getattr(self, "goal_mods", ()):
            return None
        gear = [g for g in self.pack["policies"].get("gear_first_investments") or []
                if g in self.invs and self._owner_here(self.invs[g]) and not self._owned(g)]
        if not gear:
            return None
        made = {self.invs[g].get("makes_gear") for g in gear if self.invs[g].get("makes_gear")}
        g0 = gear[0]
        if self._future_cycle(self.invs[g0]):
            return None
        miss = [c for c in unmet(self.invs[g0].get("requires", []), self._view())
                if not (c["type"] == "invested" and c.get("investment") in gear)
                and not (c["type"] == "gear" and c.get("gear") in made)]
        if miss:
            return None
        need = Counter()
        for g in gear:
            for c, n in (self.invs[g].get("cost") or {}).items():
                if n > 0:
                    need[c] += n
        cost = self.invs[iid].get("cost", {})
        short = sorted(c for c in cost if cost[c] > 0 and need.get(c, 0) > 0 and self.have(c) - cost[c] < need[c])
        if not short:
            return None
        return ("gear_first:" + ",".join(short),
                {c: {"keep": need[c], "have": self.have(c), "cost": cost[c], "for": gear} for c in short})

    def _reserve_only(self, iid):
        # 목표 밖의 원정 공용 성장은 상위 우선순위(기존 성장·목표 투자) 비용을 보호한 뒤에만 산다.
        inv = self.invs[iid]
        return self.classified and bool(inv.get("slot")) and iid not in self.goal_mods

    def _owned(self, iid):
        inv = self.invs[iid]
        if inv["scope"] == "account":
            return iid in self.acc_done
        return iid in self.char[inv.get("actor") or self.active]["done"]

    def _style_usable(self, iid):
        """액션형 성향: 그 캐릭터가 지금 장착해 쓸 수 있는 기술·연계인가. 캐릭터가 조작·동행 중이 아니면(_owner_here) 살 수 없고,
        액티브는 빌드가 앞에 둔 슬롯 수 안이거나 빈 슬롯이 있을 때, 변형은 빌드가 허용한 것만, 개조는 바탕 액션을 배웠을 때만."""
        inv = self.invs[iid]
        a = inv.get("actor")
        if not a:
            return True
        if not self._owner_here(inv):
            return False
        b = self.build.get(a) or self._default_build(a)
        bd = self.builds.get(b, {}) if b else {}
        slots = self.party["active_slots"]
        learned = self.char[a]["learned"]
        eq = bd.get("equip") or {}
        # 빌드의 실용 조건(learned_count)이 요구하는 개수까지는 빌드 순서대로 배울 수 있다(장착 슬롯보다 많을 수 있다)
        need_n = max([slots] + [c.get("min", 0) for c in bd.get("practical") or []
                                if c.get("type") == "learned_count" and c.get("kind") == "active"])
        want = set(eq.get("actives") or []) | set((bd.get("actives") or [])[:need_n])
        for x in inv.get("teaches") or []:
            k = self.actions[x]["kind"]
            if k == "active":
                n_act = sum(1 for y in learned if self.actions[y]["kind"] == "active")
                if x not in want and n_act >= slots:
                    return False
            elif k == "variant" and bd.get("variants") and x not in bd["variants"]:
                return False
        md = inv.get("mod")
        if md and md.get("action") and md["action"] not in learned:
            return False
        return True

    def _protectable(self, h):
        inv = self.invs[h]
        if self._future_cycle(inv) or self._sibling_done(h):
            return False
        if self.settings.get("reserve_others"):
            return True                          # 명시적 보호 정책: 다른 캐릭터 몫도 남긴다
        return self._owner_here(inv)

    def _cond_view(self, h):
        a = self.invs[h].get("actor")
        return self._view(a) if a else self._view()

    def _alt_group(self, h):
        md = self.invs[h].get("mod")
        return md.get("group") if md and md.get("kind") == "variant" else None

    def _skip_purchase(self, iid):
        # 정책: 목표는 A/B 중 하나. 같은 묶음의 다른 선택 개조를 이미 배웠으면 나머지는 사지 않는다
        # (직접 구매는 둘 다 가능하고 장착만 하나).
        return self._sibling_done(iid) or self._redundant_learn(iid)

    def _redundant_learn(self, iid):
        """기술 습득만 하는 성장인데 그 캐릭터가 가르치는 기술을 이미 모두 배웠다: 사도 바뀌는 것이 없으므로 사지 않는다
        (능력치·개조·장비·부위 효과가 함께 있으면 산다)."""
        inv = self.invs[iid]
        tch = inv.get("teaches")
        if not tch or inv.get("effects") or inv.get("mod") or inv.get("makes_gear") or inv.get("slot") or inv.get("party"):
            return False
        a = inv.get("actor") or self.active
        return set(tch) <= set(self.char[a]["learned"])

    def _equip_mod(self, a, iid):
        md = self.invs[iid]["mod"]
        cur = self.char[a]["mod_equip"].get(md["group"])
        pref = (self._plan_for(self.cycle).get("mods") or {}).get(md["group"])
        if cur is None or (pref == iid and cur != iid):
            self.char[a]["mod_equip"][md["group"]] = iid
            self.mod_hist.append((self.play, a, md["group"], iid))
            self._event({"type": "mod_equip", "actor": a, "group": md["group"], "mod": iid})

    def _claim_preview_ok(self, cid, content):
        site = self.claims[cid].get("site")
        return not site or (content in site.get("earn_on", []) and self.contents[content].get("region") == site["region"])

    def claimable(self, cid):
        if not super().claimable(cid):
            return False
        site = self.claims[cid].get("site")
        if not site:
            return True
        return (cid, self.cycle) in self.site_ok and self.cur_region == site["region"]

    def _cg_due(self, iid, k, cg):
        if not self._owned(iid) or (iid, k, self.cycle) in self.cg_done:
            return False
        return True

    def _expedition_reward(self, content):
        # 현지 수령 자격: 통상 보상과 누적 반영 뒤 기본 조건을 검사해 이번 회차 미수령 자격을 만든다.
        for cid, c in self.claims.items():
            site = c.get("site")
            if site and content in site.get("earn_on", []) and self.claim_open(cid) \
                    and check_all(c.get("requires", []), self):
                self.site_ok.add((cid, self.cycle))
        # 투자 뒤 조건부 지급(예: 광맥 지도 — 습득 뒤 그 회차 첫 광맥 정찰 성공에서 광석 2)
        for iid, k, cg in self.cg_by_content.get(content, []):
            if self._cg_due(iid, k, cg):
                self.cg_done.add((iid, k, self.cycle))
                self._grant(f"G/{iid}", cg["grant"], kind="claims")

    def _manual_grants(self):
        for iid, k, cg in self.cg_manual:
            if self._cg_due(iid, k, cg) and all(c in self.cycle_clear for c in cg["contents"]) \
                    and (not cg.get("region") or self.cur_region == cg["region"]):
                self.cg_done.add((iid, k, self.cycle))
                self._grant(f"G/{iid}", cg["grant"], kind="claims")

    # ------------------------------------------------------------ 이정표·회차
    def _event(self, e):
        if self._pending_event is not None:
            self._pending_event.setdefault("campaign", []).append(e)
        elif self.record:
            self.events.append({**e, "minutes_at": self.play, "session": self.session, "cycle": self.cycle})

    def _update_milestones(self):
        cur = self.ms[self.cycle]
        changed = False
        for m in self.pack["milestones"]:
            if m["id"] not in cur and check_all(m.get("when", []), self._view()):
                cur[m["id"]] = self.play
                self._mark("event", m["id"], self.cycle)
                changed = True
                self._event({"type": "milestone", "milestone": m["id"], "cycle": self.cycle})
        return changed

    def _progress(self):
        while self._update_milestones() | self._update_actors():
            pass
        self._apply_plan()
        if self.cycle not in self.cycle_ready and check_all(self.camp["complete_when"], self._view()):
            self.cycle_ready[self.cycle] = self.play
            self._mark("done", "cycle", self.cycle)

    def _settle_sig(self):
        return (len(self.unlocked), sum(len(v) for v in self.ms.values()), len(self.ledger_in), len(self.ledger_out),
                len(self.claimed), len(self.claim_keys), len(self.cg_done), len(self.site_ok),
                len(self.cycle_ready))

    def _settle(self):
        """같은 시각 정산: 수령·이정표·해금·투자·투자로 열린 지급을 더 바뀌는 것이 없을 때까지 반복한다(39차).
        한 번의 지급·투자·해금은 각자의 한도 표시로 중복되지 않는다. 끝나지 않으면 순환으로 보고 멈춘다.
        설정 settle이 fixed_point가 아니면 38차까지의 한 번 훑기(과거 측정 재현용)."""
        if self.settings.get("settle") != "fixed_point":
            self._progress()
            if self.cg_manual:
                self._manual_grants()
            super()._settle()
            self._progress()
            return
        seen = []
        for _ in range(64):
            sig = self._settle_sig()
            self._progress()
            if self.cg_manual:
                self._manual_grants()
            super()._settle()
            self._progress()
            new = self._settle_sig()
            if new == sig:
                return
            if new in seen:
                break
            seen.append(new)
        raise PackError(f"같은 시각 재평가가 끝나지 않습니다(순환 의심) · {self.play}분 · 해금 {len(self.unlocked)}")

    def cycle_eligible(self):
        return self.cycle < self.max_cycles and check_all(self.camp["complete_when"], self._view())

    def start_next_cycle(self):
        """다음 캠페인 회차 시작(NG+). 계정 여정·액터·습득·노드·설계도·장비·재고는 유지하고, 회차 초기화
        콘텐츠의 클리어·해금과 회차 한정 보상 자격만 새로 연다. 계정 최초 보상은 다시 주지 않는다."""
        if self.cycle >= self.max_cycles:
            raise PackError(f"최대 회차({self.max_cycles})입니다")
        if not check_all(self.camp["complete_when"], self._view()):
            raise PackError("이번 회차의 완료 자격을 아직 충족하지 않았습니다")
        self._tag_ledger()
        self.cycle_close[self.cycle] = Counter({c: n for c, n in self.bal.items() if n})
        self.cycle += 1
        self.cycle_open[self.cycle] = Counter({c: n for c, n in self.bal.items() if n})
        self.cycle_starts[self.cycle] = self.play
        self.ms[self.cycle] = {}
        self.cycle_clear = {}
        for c in self.reset_contents:
            self.unlocked.pop(c, None)
        if "exchange" in self.options:
            self._exchange()
        self._cycle_resets()
        self.log.append((CYCLE_MARK, self.cycle, self.session, 0.0))
        self._event({"type": "cycle_start", "cycle": self.cycle})
        self._settle()

    def _tag_ledger(self):
        """아직 회차가 붙지 않은 장부 행에 지금 회차 ID를 붙인다(행은 생긴 순서대로 쌓인다)."""
        self.ledger_cyc_in.extend([self.cycle] * (len(self.ledger_in) - len(self.ledger_cyc_in)))
        self.ledger_cyc_out.extend([self.cycle] * (len(self.ledger_out) - len(self.ledger_cyc_out)))

    def cycle_ledger(self):
        """회차별 장부: 기초 + 활동 유입 − 투자 지출 + 환전 유입 − 환전 지출 = 기말. 환전은 신규 생산이 아니다."""
        self._tag_ledger()
        out = {}
        for c in sorted(self.cycle_starts):
            inflow, spend, ex_in, ex_out = Counter(), Counter(), Counter(), Counter()
            adj_in, adj_out = Counter(), Counter()
            for (_t, _s, src, cur, q), cy in zip(self.ledger_in, self.ledger_cyc_in):
                if cy == c:
                    (ex_in if src == EXCHANGE_SRC else adj_in if src == ADJUST_SRC else inflow)[cur] += q
            for (_t, _s, iid, cur, q), cy in zip(self.ledger_out, self.ledger_cyc_out):
                if cy == c:
                    (ex_out if iid == EXCHANGE_SRC else adj_out if iid == ADJUST_SRC else spend)[cur] += q
            opening = self.cycle_open[c]
            end = self.cycle_close.get(c) or Counter({k: n for k, n in self.bal.items() if n})
            curs = set(opening) | set(inflow) | set(spend) | set(ex_in) | set(ex_out) | set(end) | set(adj_in) | set(adj_out)
            balanced = all(opening[k] + inflow[k] - spend[k] + ex_in[k] - ex_out[k] + adj_in[k] - adj_out[k] == end[k]
                           for k in curs)
            out[str(c)] = {"opening": dict(opening), "inflow": dict(inflow), "spend": dict(spend),
                           "exchange_in": dict(ex_in), "exchange_out": dict(ex_out), "end": dict(end),
                           "adjust_in": dict(adj_in), "adjust_out": dict(adj_out),
                           "overflow": {cur: n for (cy, cur), n in self.overflow.items() if cy == c},
                           "balanced": balanced}
        return out

    def adjust_stock(self, target):
        """실험 전용(E5 같은 재고 대조군): 지정 재고를 target 값으로 맞추고 차이를 조정 거래로 남긴다.
        총획득(earned_total)에는 넣지 않는다(생산이 아니다). 반환: 품목별 변경량."""
        t, s = self.now()
        out = {}
        for cur, want in sorted(target.items()):
            d = want - self.bal[cur]
            if d > 0:
                self.bal[cur] += d
                self.ledger_in.append((t, s, ADJUST_SRC, cur, d))
                self._lmark(0)
            elif d < 0:
                self.bal[cur] += d
                self.ledger_out.append((t, s, ADJUST_SRC, cur, -d))
                self._lmark(1)
            if d:
                out[cur] = d
        self.adjustments = getattr(self, "adjustments", []) + [(self.play, self.cycle, out)]
        return out

    def _cycle_resets(self):
        """41차 승계 규칙: 회차 진입 때 초기화하는 재고는 소멸 거래로 0이 되고(생산·소비가 아니다),
        초기화하는 신규 성장 시스템은 투자 단계가 처음으로 돌아간다(이미 낸 비용은 돌려주지 않는다)."""
        t, s = self.now()
        for cur in self.camp.get("reset_stock") or []:
            n = self.bal[cur]
            if n > 0:
                self.bal[cur] = 0
                self.ledger_out.append((t, s, EXPIRE_SRC, cur, n))
                self._lmark(1)
        systems = set(self.camp.get("reset_growth") or [])
        if not systems:
            return
        drop = [i for i, inv in self.invs.items() if inv.get("growth_system") in systems and not inv.get("effects")]
        for i in drop:
            self.acc_done.pop(i, None)
            for ch in self.char.values():
                ch["done"].pop(i, None)
        self.growth_resets = getattr(self, "growth_resets", []) + [(self.play, self.cycle, len(drop))]
        self._mark("reset", "growth", sorted(drop))
        self._sync()

    def _exchange(self):
        t, s = self.now()
        for e in self.camp.get("exchange") or []:
            k = (self.bal[e["from"]] - e.get("keep", 0)) // e["rate"]
            if k > 0:
                self.bal[e["from"]] -= k * e["rate"]
                self.ledger_out.append((t, s, EXCHANGE_SRC, e["from"], k * e["rate"]))
                self._lmark(1)
                self._grant(EXCHANGE_SRC, {e["to"]: k}, kind="claims")
                self.exchanged[(self.cycle, e["from"], e["to"])] += k

    def _stat_value(self, a, stat, line):
        return self.stat_of(a, stat, [line], "character")

    # ------------------------------------------------------------ 전투 성공률(동료 장비 기여)
    def equip_effects(self, a):
        """장착 중에만 적용하는 효과(39차 equip_effects): 그 캐릭터의 선택 개조(장착 묶음당 하나)와 공용 슬롯(동료 지시 등).
        해제·교체하면 바로 빠진다. 이미 지불한 비용은 돌려주지 않는다."""
        out = []
        for iid in self.char[a]["mod_equip"].values():
            out += self.invs[iid].get("equip_effects") or []
        for iid in self.slot_equip.values():
            out += self.invs[iid].get("equip_effects") or []
        return out

    def minutes_of(self, content, ok):
        m = super().minutes_of(content, ok)
        if not ok:
            return m
        r = self.contents[content].get("region")
        d = sum(e["minutes"] for e in self.equip_effects(self.active)
                if "minutes" in e and (e.get("region") in (None, r)))
        return max(1, m + d) if d else m

    def stat_of(self, a, stat, lines=None, scope="character"):
        ch = self.char[a]
        tot = 0
        if scope == "character":
            for e in self.equip_effects(a):
                if e.get("stat") == stat and (lines is None or e.get("line") in lines):
                    tot += e["value"]
        for src in (self.acc_lines, ch["lines"]):
            for (s, ln, sc), v in src.items():
                if s == stat and (lines is None or ln in lines) and (scope != "account" or sc == "account"):
                    tot += v
        if scope == "character":
            for g in ch["equipped"].values():
                for e in self.gear_defs[g].get("effects", []):
                    if e["stat"] == stat and (lines is None or e["line"] in lines):
                        tot += e["value"]
                for (gg, s, ln), v in ch["bonus"].items():
                    if gg == g and s == stat and (lines is None or ln in lines):
                        tot += v
            tot += self._buff_sum(a, stat, lines)
        return tot

    def success_rate(self, content):
        base = super().success_rate(content)
        cb = self.pack["combat"]
        w = self.party.get("companion_weight", 0)
        if not (w and cb["stat_bonus_per_point"] and self.companions):
            return base
        pts = sum(self.stat_of(a, "attack") + self.stat_of(a, "survival") for a in self.companions) * w
        return min(cb["max_rate"], max(cb["min_rate"], base + cb["stat_bonus_per_point"] * pts))

    # ------------------------------------------------------------ 발동 기회와 액션 기록
    def opportunities(self, content, n, seed=None, run_index=None):
        """시도 n의 발동 기회. 시드·표본 번호·시도 번호·콘텐츠로만 정해진다(장착·습득과 무관)."""
        seed = self.seed if seed is None else seed
        run_index = self.run_index if run_index is None else run_index
        rng = random.Random(f"{seed}|{run_index}|opp|{n}")
        evs = []
        for t, mean in sorted((self.contents[content].get("opportunities") or {}).items()):
            k = int(mean) + (1 if rng.random() < mean - int(mean) else 0)
            for _ in range(k):
                evs.append([t] + [round(rng.random(), 4) for _ in range(4)])
        rng.shuffle(evs)
        return evs

    def _snapshot(self):
        roles = [(ROLE_PLAYER, self.active)] + [(ROLE_ALLY, a) for a in self.companions]
        return [(r, a, frozenset(self.char[a]["learned"]), tuple(self.char[a]["loadout"]["actives"]),
                 self.char[a]["loadout"]["variant"]) for r, a in roles]

    def _mod_snapshot(self):
        """전투 시작 시 고정하는 개조·슬롯 장착(조작 액터 소유). 기반 + 장착된 선택 개조, 무기 조정·협력 지시."""
        a = self.active
        ch = self.char[a]
        found = {}
        for iid in ch["done"]:
            md = self.invs[iid].get("mod")
            if md and md["kind"] == "foundation":
                found[md["action"]] = iid
        mods = []
        for x, fid in found.items():
            var = next((v for v in ch["mod_equip"].values() if self.invs[v]["mod"]["action"] == x), None)
            mods.append((x, fid, var))
        return {"mods": mods, "slots": dict(self.slot_equip)}

    def _equipped_in(self, x, learned, actives, variant):
        k = self.actions[x]["kind"]
        return x in learned and (k == "signature" or (k == "variant" and variant == x) or (k == "active" and x in actives))

    def _simulate(self, content, opps, snap, msnap=None):
        if msnap and (msnap["mods"] or msnap["slots"]):
            return self._simulate_mods(content, opps, snap, msnap)
        cyc = self.cycle
        self.slots_eval[cyc] += 1
        interrupt = self.contents[content].get("interrupt", 0.0)
        for role, a, learned, actives, variant in snap:
            res_def = self.actors[a].get("resources") or {}
            res = {r: d["start"] for r, d in res_def.items()}
            cd = Counter()
            by = self.actions_by[a]
            for ev in opps:
                od = self.otypes[ev[0]]
                if od["side"] != role:
                    continue
                trig = od.get("as", ev[0])
                for r, d in res_def.items():
                    res[r] = min(d["max"], res[r] + d["regen"])
                for x in list(cd):
                    cd[x] = max(0, cd[x] - 1)
                tags, occupied, k = set(), False, 0
                for x in by.get(trig, []):
                    xd = self.actions[x]
                    st = self.act[(cyc, role, a, x)]
                    st["opp"] += 1
                    if x not in learned:
                        st["not_learned"] += 1
                        continue
                    if not self._equipped_in(x, learned, actives, variant):
                        st["not_equipped"] += 1
                        continue
                    st["equipped_opp"] += 1
                    req = xd.get("requires")
                    if req and req not in tags:
                        st["unused_precondition"] += 1
                        continue
                    if not req and occupied:
                        st["unused_occupied"] += 1
                        continue
                    if cd[x] > 0:
                        st["unused_cooldown"] += 1
                        continue
                    cost = xd.get("cost") or {}
                    if any(res[r] < n for r, n in cost.items()):
                        st["unused_resource"] += 1
                        continue
                    for r, n in cost.items():
                        res[r] -= n
                    cd[x] = xd.get("cooldown", 0)
                    st["used"] += 1
                    if not req:
                        occupied = True
                    u = ev[1 + k % 3]
                    k += 1
                    if u >= self.control * (1 - xd.get("difficulty", 0.0)):
                        st["fail"] += 1
                    elif xd.get("cancelable") and ev[4] < interrupt:
                        st["cancel"] += 1
                    else:
                        st["success"] += 1
                        tags.update(xd.get("produces", []))
                        for r, n in (xd.get("gain") or {}).items():
                            res[r] = min(res_def[r]["max"], res[r] + n)
                        if xd.get("effect"):
                            self.effects[(cyc, role, a, xd["effect"])] += 1

    def _preview(self, content):
        grant, items = super()._preview(content)
        if self.cg_by_content.get(content):
            for iid, k, cg in self.cg_by_content[content]:
                if self._cg_due(iid, k, cg):
                    grant.update(cg["grant"])
        site_open = [cid for cid, c in self.claims.items() if c.get("site") and content in c["site"].get("earn_on", [])
                     and (cid, self.cycle) not in self.site_ok and self.claim_open(cid)
                     and check_all(c.get("requires", []), self) and self.mission_done(c)]
        for cid in site_open:                  # 이미 조건을 채운 현지 수령: 자격 활동 성공으로 바로 받는다
            grant.update(self.claims[cid].get("grant", {}))
        return grant, items

    def _region_before(self, content):
        r = self.contents.get(content, {}).get("region")
        if r is not None and r != self.cur_region:
            self.region_visits[(self.cycle, r)] += 1
            self.cur_region = r

    def _simulate_mods(self, content, opps, snap, msnap):
        """개조·슬롯이 있는 전투. 자연 기회를 시간순으로 한 번씩 읽고(동료 쪽 포함) 기존 액션 결과를 먼저 낸 뒤,
        직전 기회까지 살아 있던 표지가 이번 기회와 맞으면 장착 분기를 적용한다. 새 표지는 그 뒤에 만든다.
        개조가 없을 때 액션 기록은 역할별 처리(_simulate)와 같다. 전투 성공·보상·시간은 바꾸지 않는다."""
        cyc = self.cycle
        self.slots_eval[cyc] += 1
        interrupt = self.contents[content].get("interrupt", 0.0)
        player = snap[0][1]
        ally_present = len(snap) > 1
        state = {}
        for role, a, learned, actives, variant in snap:
            res_def = self.actors[a].get("resources") or {}
            state[role] = {"a": a, "learned": learned, "actives": actives, "variant": variant, "def": res_def,
                           "res": {r: d["start"] for r, d in res_def.items()}, "cd": Counter()}
        pst = state[ROLE_PLAYER]
        mods = [(x, fid, var) for x, fid, var in msnap["mods"] if x in pst["actives"]]
        markers = {}                            # 원본 액션 -> 만료 기회 번호(포함)
        guard_pending, signal_state = {}, {"armed": False, "done": False}
        wrap = msnap["slots"].get("weapon_mod")
        wrap_used = False
        signal = msnap["slots"].get("ally_order") if ally_present else None
        drv = lambda j, iid, role: random.Random(f"{self.seed}|{self.run_index}|mod|{self.attempt_no}|{j}|{iid}|{role}").random()

        def stat(iid):
            return self.mod_stats[(cyc, player, iid)]

        def gain(st, n):
            got = lost = 0
            for r, d in st["def"].items():
                new = min(d["max"], st["res"][r] + n)
                got += new - st["res"][r]
                lost += st["res"][r] + n - new
                st["res"][r] = new
            return got, lost

        for j, ev in enumerate(opps):
            od = self.otypes[ev[0]]
            side = od["side"]
            outcome = {}
            st = state.get(side)
            if st is not None:
                a = st["a"]
                res_def, res, cd = st["def"], st["res"], st["cd"]
                trig = od.get("as", ev[0])
                for r, d in res_def.items():
                    res[r] = min(d["max"], res[r] + d["regen"])
                for x in list(cd):
                    cd[x] = max(0, cd[x] - 1)
                tags, occupied, k = set(), False, 0
                for x in self.actions_by[a].get(trig, []):
                    xd = self.actions[x]
                    ast = self.act[(cyc, side, a, x)]
                    ast["opp"] += 1
                    if x not in st["learned"]:
                        ast["not_learned"] += 1
                        continue
                    if not self._equipped_in(x, st["learned"], st["actives"], st["variant"]):
                        ast["not_equipped"] += 1
                        continue
                    ast["equipped_opp"] += 1
                    req = xd.get("requires")
                    if req and req not in tags:
                        ast["unused_precondition"] += 1
                        continue
                    if not req and occupied:
                        ast["unused_occupied"] += 1
                        continue
                    if cd[x] > 0:
                        ast["unused_cooldown"] += 1
                        continue
                    cost = xd.get("cost") or {}
                    if any(res[r] < n for r, n in cost.items()):
                        ast["unused_resource"] += 1
                        continue
                    for r, n in cost.items():
                        res[r] -= n
                    cd[x] = xd.get("cooldown", 0)
                    ast["used"] += 1
                    if not req:
                        occupied = True
                    u = ev[1 + k % 3]
                    k += 1
                    if u >= self.control * (1 - xd.get("difficulty", 0.0)):
                        ast["fail"] += 1
                        outcome.setdefault(x, "fail")
                    elif xd.get("cancelable") and ev[4] < interrupt:
                        ast["cancel"] += 1
                        outcome.setdefault(x, "cancel")
                    else:
                        ast["success"] += 1
                        outcome.setdefault(x, "success")
                        tags.update(xd.get("produces", []))
                        for r, n in (xd.get("gain") or {}).items():
                            res[r] = min(res_def[r]["max"], res[r] + n)
                        if xd.get("effect"):
                            self.effects[(cyc, side, a, xd["effect"])] += 1
            # 동료 보호(가림판 등): 예약 뒤 첫 동료 빈틈에서 장착 액티브의 첫 입력 실패를 한 번 재판정
            if ev[0] == "ally_opening" and guard_pending:
                for iid in list(guard_pending):
                    fails = [x for x, o in outcome.items() if o == "fail"]
                    s2 = stat(iid)
                    if fails:
                        s2["guard_retry"] += 1
                        if drv(j, iid, ROLE_ALLY) < self.control:
                            s2["guard_saved"] += 1
                    else:
                        s2["guard_unneeded"] += 1
                    del guard_pending[iid]
            # 협력 지시(합류 수신호): 플레이어 첫 방어 계열 성공 뒤 동료 다음 빈틈에 동료 자원 보충
            if signal and ev[0] == "ally_opening" and signal_state["armed"] and not signal_state["done"]:
                got, lost = gain(state[ROLE_ALLY], 1)
                s2 = stat(signal)
                s2["signal_fired"] += 1
                s2["restore"] += got
                s2["restore_lost"] += lost
                signal_state["done"] = True
            if side == ROLE_PLAYER:
                if signal and not signal_state["armed"] and any(
                        o == "success" and self.actions[x].get("category") == "defense" for x, o in outcome.items()):
                    signal_state["armed"] = True
                    stat(signal)["signal_reserved"] += 1
                if wrap and not wrap_used and ev[0] == "cast" and "cancel" in outcome.values():
                    wrap_used = True
                    got, lost = gain(pst, 1)
                    s2 = stat(wrap)
                    s2["wrap_fired"] += 1
                    s2["restore"] += got
                    s2["restore_lost"] += lost
            # 장착 분기: 직전 기회까지 살아 있던 표지가 이번 기회와 맞으면 소비
            for x, fid, var in mods:
                if x not in markers or var is None:
                    continue
                md = self.invs[var]["mod"]
                if md["trigger"] != ev[0]:
                    continue
                if md.get("condition") == "ally_present" and not ally_present:
                    continue
                if md.get("condition") not in (None, "ally_present"):
                    continue                    # 1차 납품에서 지원하지 않는 조건(기회 없음으로 센다)
                del markers[x]
                s2 = stat(var)
                s2["consumed"] += 1
                if md["effect"] == "followup":
                    s2["followup"] += 1
                    if drv(j, var, ROLE_PLAYER) < self.control:
                        s2["followup_success"] += 1
                elif md["effect"] == "restore":
                    got, lost = gain(pst, int(md["param"]))
                    s2["restore"] += got
                    s2["restore_lost"] += lost
                elif md["effect"] == "guard_ally":
                    guard_pending[var] = j
                    s2["guard_reserved"] += 1
            # 만료: 창을 넘긴 표지는 액터 고유 자원 1점을 돌려준다(상한까지)
            for x in [x for x, e in markers.items() if e == j]:
                del markers[x]
                fid = next(f for xx, f, _v in mods if xx == x)
                got, lost = gain(pst, 1)
                s2 = stat(fid)
                s2["expired"] += 1
                s2["refund"] += got
                s2["refund_lost"] += lost
            # 새 표지: 원본 액션 성공 뒤 만들고 다음 자연 기회부터 센다(재생성은 지속만 갱신)
            if side == ROLE_PLAYER:
                for x, fid, var in mods:
                    if outcome.get(x) == "success":
                        if x in markers:
                            stat(fid)["refreshed"] += 1
                        else:
                            stat(fid)["markers"] += 1
                        markers[x] = j + self.invs[fid]["mod"]["window"]
        for x in markers:                       # 전투 종료: 환급 없음
            fid = next(f for xx, f, _v in mods if xx == x)
            self.mod_stats[(cyc, player, fid)]["ended"] += 1

    def attempt(self, content, success=None, session=None):
        snap = self._snapshot()
        msnap = self._mod_snapshot() if self.classified else None
        cyc = self.cycle
        t_start = self.play
        # 장착 후 활동은 「활동을 시작할 때 장착한 상태」로 센다: 활동이 끝난 뒤 구매·장착한 것은 다음 활동부터
        watch = self._post_equip_watch(snap, cyc)
        detail = self._post_detail_watch(snap, cyc)
        if content in self.contents and content in self.unlocked:
            self._region_before(content)
        ok = super().attempt(content, success, session)
        if self.cut is not None and self.cut.get("content") == content and ok is None:
            return None                         # 42차: 종료 시각 뒤에 끝나는 활동 — 정산 없음
        r = self.contents[content].get("region")
        if r is not None:
            self.region_minutes[(cyc, r)] += self.log[-1][3]
        if self.record and self.events and self.events[-1].get("type") == "attempt":
            self.events[-1]["cycle"] = cyc
        opps = self.opportunities(content, self.attempt_no)
        c, s_ok, sess, m = self.log[-1]
        # 기록에는 발동 기회 자체 대신 재생성 참조(시드·표본·시도 번호)를 둔다: 같은 콘텐츠 정의(고정 활동
        # 비교에서 후보 간 동일함을 검사)에서 똑같은 기회가 다시 만들어진다. 대량 표본의 메모리를 줄인다.
        self.log[-1] = (c, s_ok, sess, m, (OPP_REF, self.seed, self.run_index, self.attempt_no))
        self._simulate(content, opps, snap, msnap)
        for key, a, mod, before in watch:
            now = self.mod_stats[(cyc, a, mod)]
            self.post_equip[key].append((now["followup"] - before[0], now["followup_success"] - before[1]))
        for key, a, mod, before in detail:
            now = self.mod_stats.get((cyc, a, mod)) or Counter()
            att = now["followup"] + now["guard_retry"]
            suc = now["followup_success"] + now["guard_saved"]
            self.post_detail[key].append((now["consumed"] - before[0], att - before[1], suc - before[2], self.play, cyc,
                                          t_start))
        self._mark_stats(self.active)
        return ok

    def _post_detail_watch(self, snap, cyc):
        """장착한 모든 선택 개조(변형)에 대해, 장착 뒤 그 캐릭터가 참가한 처음 3번의 활동에서
        후속 행동 기회(표지 소비)·시도·성공을 센다. 목표 개조만 보던 post_equip과 별도 기록(형식 유지)."""
        if not self.classified:
            return []
        out = []
        for a in {x[1] for x in snap}:
            for mod in self.char[a]["mod_equip"].values():
                key = f"{a}|{mod}"
                if len(self.post_detail.get(key, ())) < 3:
                    st = self.mod_stats.get((cyc, a, mod)) or Counter()
                    out.append((key, a, mod, (st["consumed"], st["followup"] + st["guard_retry"],
                                              st["followup_success"] + st["guard_saved"])))
        return out

    def _post_equip_watch(self, snap, cyc):
        """목표 연계(사전 배정 그룹의 개조)를 장착한 뒤 그 캐릭터가 참가한 처음 3번의 활동: 후속 행동 기회·성공 기록용."""
        if not getattr(self, "goal_mods", None):
            return []
        out = []
        for a in {x[1] for x in snap}:
            for mod in self.char[a]["mod_equip"].values():
                key = f"{a}|{mod}"
                if mod in self.goal_mods and len(self.post_equip[key]) < 3:
                    st = self.mod_stats[(cyc, a, mod)]
                    out.append((key, a, mod, (st["followup"], st["followup_success"])))
        return out

    def apply_slot(self, content, success, session, minutes, opps=None):
        """고정 활동 슬롯. 회차 전환 표시는 같은 시점에 자격이 있으면 전환한다. 발동 기회가 없는 기존 기록은
        해금·장착·장부까지만 평가한다(액션 사용은 '기회 기록 없음')."""
        if content == CYCLE_MARK:
            while self.session < session:
                self.start_session()
            if self.cycle_eligible():
                self.start_next_cycle()
            else:
                self.mismatch.append((self.attempt_no, content, "회차 완료 자격 없음"))
            return None
        snap = self._snapshot()
        msnap = self._mod_snapshot() if self.classified else None
        cyc = self.cycle
        if content in self.contents and content in self.unlocked:
            self._region_before(content)
            self.region_minutes[(cyc, self.contents[content].get("region"))] += minutes
        reason = super().apply_slot(content, success, session, minutes)
        if opps is not None:
            self.log[-1] = (*self.log[-1][:4], opps)
        if reason is not None:
            # 콘텐츠 없음·입장 불가 슬롯: 시간과 불일치 사유만 남긴다(보상·성공·액션 집계·발동 기회 생성 없음)
            self.mismatch_by_cycle[(cyc, reason.split(":")[0])] += 1
            return reason
        if opps is None:
            self.slots_noopp[cyc] += 1
            return reason
        if isinstance(opps, tuple) and opps and opps[0] == OPP_REF:
            opps = self.opportunities(content, opps[3], opps[1], opps[2])
        self._simulate(content, opps, snap, msnap)
        return reason

    # ------------------------------------------------------------ 선택·실행
    def choose(self):
        """스토리 진행 우선: 해금된 이번 회차 미클리어 스토리가 정책 성공률 이상이면 먼저 도전한다.
        아니면 기본 목표 지향 선택(부족 재화·해금 경로)."""
        thr = self.pack["policies"]["choice"].get("story_min_rate", 0.3)
        for c in self.open_contents():
            if self.contents[c].get("kind") == "story" and not self.cleared(c) and self.success_rate(c) >= thr:
                alt = self._deadline_first(c)
                if alt is not None:
                    pick, info = alt
                    self.choice_reasons["deadline:need_before_story"] += 1
                    if self.record:
                        self.last_choice = {"reason": "deadline:need_before_story", "open": self.open_contents(), **info}
                    return pick
                self.choice_reasons["story:progress"] += 1
                if self.record:
                    self.last_choice = {"reason": "story:progress", "open": self.open_contents()}
                return c
        return super().choose()

    def _deadline_left(self):
        """이번 회차에 아직 달성하지 않은 배정 필수 목표 중 가장 이른 마감까지 남은 분(분 단위 마감만). 없으면 None."""
        rem = None
        for gid, g in self.play_goals.items():
            if (g.get("need") or "required") != "required" or not self._goal_assigned(g):
                continue
            if self.play_track[gid]["achieved"] is not None:
                continue
            if g["deadline"]["unit"] not in ("play_minutes", "cycle_minutes") or (g.get("cycle") and g["cycle"] != self.cycle):
                continue
            r = _abs_deadline(g, self.cycle_starts.get(self.cycle)) - self.play
            if r > 0 and (rem is None or r < rem):
                rem = r
        return rem

    def _deadline_first(self, story):
        """40차 F: 스토리를 먼저 하면 마감을 넘기고 부족분 활동을 먼저 하면 마감 안에 끝나는 경우에만 부족분 활동을 고른다.
        부족분은 기대 시간(실패 시간 포함, 성공 확률로 나눔)으로 추정한다. 반환 (콘텐츠, 근거) 또는 None."""
        rem = self._deadline_left()
        if rem is None:
            return None
        need, items, conds = self.needs()
        if not need or items or conds:
            return None
        best = None
        for c in self.open_contents():
            if c == story or self.contents[c].get("kind") == "story":
                continue
            g = self._preview(c)[0]
            if any(g.get(cur, 0) <= 0 for cur in need):
                continue                                # 한 활동으로 필요한 재화를 모두 채울 수 없다
            p = max(self.success_rate(c), 1e-6)
            runs = max(-(-n // g[cur]) for cur, n in need.items())
            est = runs * self.expected_minutes(c) / p
            if best is None or est < best[1]:
                best = (c, est)
        if best is None:
            return None
        story_t = self.expected_minutes(story)
        if best[1] <= rem < best[1] + story_t:
            return best[0], {"need": dict(need), "remaining": round(rem, 2), "need_minutes": round(best[1], 2),
                             "story": story, "story_minutes": round(story_t, 2),
                             "why": "스토리를 먼저 하면 마감 안에 부족분을 채울 수 없다"}
        return None

    def run(self):
        hm, hs = self.horizon()
        max_s = self._max_sessions()
        finished = False
        reason = None
        while self.session < max_s and not finished:
            self.start_session()
            before = self.attempt_no
            while True:
                if self.auto_next and self._ready_to_advance():
                    if self.cycle >= self.max_cycles:
                        finished = True            # 마지막 회차까지 끝냈다(관측 종료)
                        reason = "cycle_complete"  # 48차: 시간이 다 된 것과 구분한다(첫 회차 종료)
                        break
                    self.start_next_cycle()
                c = self.choose()
                if c is None:
                    break
                self.attempt(c)
                if self.cut is not None:
                    finished = True
                    break
                if (hm is None or self.play >= hm) and (hs is None or self.session > hs):
                    finished = True
                    break
            if not finished and self._session_end(before):
                finished, reason = True, "no_activity"
                break
            if (hm is None or self.play >= hm) and (hs is None or self.session >= hs):
                finished = True
        self.finished = finished
        self._end(hm, hs, finished, reason)
        return self

    def _cycle_goals_open(self):
        """이번 회차 목표 중 아직 달성하지 않은 것(회차 지정 목표만)."""
        return [g for g, gd in self.play_goals.items() if gd.get("cycle") == self.cycle
                and self.play_track[g]["achieved"] is None and self._goal_assigned(gd)]

    def _ready_to_advance(self):
        if self.cycle not in self.cycle_ready:
            return False
        if not self._cycle_goals_open():
            return True
        return self.play - self.cycle_ready[self.cycle] >= self.linger - 1e-9

    # ------------------------------------------------------------ 목표
    def _goal_actor(self, g):
        return g.get("actor") or self.main

    def _goal_met(self, g, a):
        t = g["target"]
        view = self._view(a)
        typ = t.get("type")
        if typ == "milestone":
            return t["milestone"] in self.ms[self.cycle]
        if typ == "conditions":
            return check_all(t["all"], view)
        if typ == "build":
            return self.build_ready(t["build"]) and self.build_equipped(t["build"])
        if typ == "gear_tier":
            gg = self.char[a]["equipped"].get(t["slot"])
            return (self.gear_defs[gg]["tier"] if gg else 0) >= t["min"]
        return self.stat_of(a, t["stat"], t.get("lines"), g["scope"]) >= t["min"]

    def goal_value(self, gid):
        g = self.goals[gid]
        t = g["target"]
        a = self._goal_actor(g)
        if t.get("type") in ("milestone", "conditions", "build"):
            return int(self._goal_met(g, a))
        if t.get("type") == "gear_tier":
            gg = self.char[a]["equipped"].get(t["slot"])
            return self.gear_defs[gg]["tier"] if gg else 0
        return self.stat_of(a, t["stat"], t.get("lines"), g["scope"])

    # _check_goals는 GrowthSim 것을 그대로 쓴다(45차 D18: 같은 본문 중복 제거). 회차·빌드 판정은 아래 _track_goals가 맡는다.

    def _track_goals(self, goals, track, emit):
        t = self.now()
        for gid, g in goals.items():
            tr = track[gid]
            is_build = g["target"].get("type") == "build"
            if is_build and tr["achieved"] is not None:
                # 달성 뒤 장착 해제·변형 교체(이후 회차 포함): 최초 달성 시각은 그대로 두고 해제 시각·회차를 따로 남긴다
                b = g["target"]["build"]
                if tr.get("lost") is None and not (self.build_ready(b) and self.build_equipped(b)):
                    tr["lost"], tr["lost_cycle"] = t, self.cycle
                continue
            if "cycle" in g and g["cycle"] != self.cycle:
                continue
            a = self._goal_actor(g)
            if is_build and tr.get("build_ready") is None and self.build_ready(g["target"]["build"]):
                tr["build_ready"] = t
            if tr["achieved"] is not None:
                continue
            met = self._goal_met(g, a)
            if met and tr["target_met"] is None:
                tr["target_met"] = t
            view = self._view(a)
            if met and all(view.invested(i) for i in g["required_investments"]):
                tr["achieved"] = t
                if emit and self._pending_event is not None:
                    self._pending_event["goals"].append(gid)

    def _rel(self, g, t):
        """회차 목표의 시각을 그 회차 진입 후 경과 분으로 바꾼다. 기한이 cycle_minutes일 때만 바꾼다:
        누적 플레이 기한(play_minutes)·접속 기한은 회차 목표라도 게임 시작 기준 시각 그대로 잰다."""
        cyc = g.get("cycle")
        if t is None or not cyc or g["deadline"]["unit"] != "cycle_minutes":
            return t
        st = self.cycle_starts.get(cyc)
        return None if st is None else (max(0.0, t[0] - st), t[1])   # 회차 진입 전에 이미 충족: 0분

    def _goal_assigned(self, g):
        """목표 대상 그룹: group(하나, 사전 배정) 또는 groups(목록, 39차: 그 캐릭터를 직접 조작하는 그룹만)."""
        if g.get("group") and g["group"] != self.group:
            return False
        return not g.get("groups") or self.group in g["groups"]

    def goal_result(self, gid):
        g = self.goals[gid]
        if not self._goal_assigned(g):
            return self._unassigned(gid)
        res = self._goal_result(gid)
        if g.get("group") or g.get("groups"):
            res["assigned"], res["group"] = True, self.group
        if self.classified:
            self._cause(gid, res)
            if res.get("status") == "stat_short" and res.get("cause_short"):
                # 필수 투자는 끝났지만 목표 조건의 선택 성장(A 또는 B)을 못 샀다: 공통 부족 재화를 부족으로 센다
                res["short_by"] = dict(res["cause_short"])
        return res

    def _unassigned(self, gid):
        g = self.goals[gid]
        res = {"goal": gid, "actor": self._goal_actor(g), "achieved": False, "assigned": False, "group": self.group,
               "status": "not_assigned", "reason": "not_assigned", "blocked_by": [], "first_incomplete": None,
               "investable": False, "completed": False, "target_met": False, "censored": False,
               "times": {k: None for k in ("unlock", "investable", "invested", "target_met", "achieved")}}
        if g.get("cycle"):
            res.update(cycle=g["cycle"], entered=False, entered_by=None)
        return res

    def _or_mods(self, g):
        """목표 조건 안의 대체 개조(A 또는 B) 묶음."""
        out = []
        for c in g["target"].get("all", []) if g["target"].get("type") == "conditions" else []:
            if c.get("type") == "any":
                alts = [x["investment"] for x in c["of"] if x.get("type") == "mod_equipped"]
                if alts:
                    out.append(alts)
            elif c.get("type") == "mod_equipped":
                out.append([c["investment"]])
        return out

    def _cause(self, gid, res):
        """목표 미달 원인: 선행 미해금 / 재화만 부족 / 재료만 부족 / 둘 다 부족 / 구매 후 미장착 (+ 다른 투자 선행).
        기한 시점 잔고로 첫 미완료 투자의 부족분을 공용 재화와 지역 재료로 나눈다."""
        from . import resources
        g = self.goals[gid]
        st = res["status"]
        if res["achieved"]:
            res["cause"] = "achieved"
            return
        if st in ("cycle_not_entered", "censored", "entered_late"):
            res["cause"] = st
            return
        a = res["actor"]
        trk = self.track[a]
        cyc = g.get("cycle")
        start = self.cycle_starts.get(cyc) if cyc else 0.0
        d = g["deadline"]
        dm = {"unit": "play_minutes" if d["unit"] == "cycle_minutes" else d["unit"], "value": d["value"]}
        within = lambda t: self._within(self._rel(g, t), dm)
        todo = [i for i in g["required_investments"] if not within(trk[i]["invested"])]
        alt_of = {}
        for alts in self._or_mods(g):
            if not any(within(trk[x]["invested"]) for x in alts):
                pref = sorted(alts, key=lambda x: self.priority.index(x) if x in self.priority else 10 ** 6)
                todo.append(pref[0])
                alt_of[pref[0]] = alts
        if not todo:
            # 필수 성장을 모두 샀는데 목표 미달: 장착 조건이 있으면 「구매 후 미장착」, 아니면 목표 조건(이정표·능력치) 미충족
            t = g.get("target") or {}
            eq = t.get("type") == "conditions" and any(c.get("type") in ("equipped_action", "mod_equipped")
                                                        for c in _flat_conds(t.get("all")))
            res["cause"] = "bought_not_equipped" if eq else "target_unmet"
            return
        m = todo[0]
        res["cause_investment"] = m
        if not within(trk[m]["prereq_met"]):
            res["cause"] = "prereq_locked"
            return
        bal = self.balance_at(_abs_deadline(g, start)) if dm["unit"] == "play_minutes" else self.balance_at_session(d["value"])
        short = {c: n - bal[c] for c, n in self.invs[m].get("cost", {}).items() if bal[c] < n}
        if m in alt_of:
            # A 또는 B: 비용을 합산하지 않는다. 선행 조건을 갖춘 대안 중 하나라도 살 수 있으면 부족이 아니다.
            # 모두 모자라면 대안별 부족량을 남기고, 공통으로 모자란 재화만 대표 부족(가장 적게 모자란 양)으로 센다.
            alts = [x for x in alt_of[m] if within(trk[x]["prereq_met"])] or [m]
            per = {x: {c: n - bal[c] for c, n in self.invs[x].get("cost", {}).items() if bal[c] < n} for x in alts}
            if any(not v for v in per.values()):
                short = {}
            else:
                common = set.intersection(*(set(v) for v in per.values()))
                short = {c: min(v[c] for v in per.values()) for c in sorted(common)}
                res["cause_short_alts"] = per
                if not short:
                    res["cause_alt_split"] = True
        res["cause_short"] = short
        kinds = {resources.kind_of(self.pack, c) for c in short}
        if not short and res.get("cause_alt_split"):
            res["cause"] = "alt_short"               # 대안마다 다른 재화가 모자람
        elif not short:
            res["cause"] = "withheld"
        elif kinds == {"material"}:
            res["cause"] = "material_only"
        elif "material" in kinds:
            res["cause"] = "both_short"
        else:
            res["cause"] = "wallet_only"

    def _goal_result(self, gid):
        """캠페인 목표 판정. 회차 목표는 그 회차 시작부터 잰다(기한 cycle_minutes). 그 회차에 진입하지 못한
        표본은 cycle_not_entered: 전체 시작 코호트 기준으로는 미달, 진입자 기준 분모에서는 빠진다."""
        g = self.goals[gid]
        d = g["deadline"]
        cyc = g.get("cycle")
        a = self._goal_actor(g)
        trk, cm = self.track[a], self.cond_by[a]
        tr = self.goal_track[gid]
        req = g["required_investments"]
        dm = {"unit": "play_minutes" if d["unit"] == "cycle_minutes" else d["unit"], "value": d["value"]}
        start = self.cycle_starts.get(cyc) if cyc else 0.0
        entered = start is not None
        within = lambda t: entered and self._within(self._rel(g, t), dm)
        res = {"goal": gid, "actor": a, "achieved": within(tr["achieved"]), "blocked_by": [],
               "first_incomplete": None}
        if cyc:
            res["cycle"], res["entered"] = cyc, entered
            res["entered_by"] = start
        completed = all(within(trk[i]["invested"]) for i in req)
        first = next((i for i in req if not within(trk[i]["invested"])), None)
        res["first_incomplete"] = first
        abs_deadline = _abs_deadline(g, start)
        if res["achieved"]:
            reason = "achieved"
        elif cyc and not entered:
            reason = "cycle_not_entered"
        elif cyc and d["unit"] == "play_minutes" and start > d["value"] + NEG_EPS:
            reason = "entered_late"                  # 누적 기한이 회차 진입보다 먼저 끝났다(기한 안 성공 불가)
        elif completed:
            reason = "stat_short" if req else "prereq_locked"
            if not req:
                res["blocked_by"] = self._target_blockers(g, a)
        else:
            it = trk[first]
            if not within(it["prereq_met"]):
                reason = "prereq_locked"
                res["blocked_by"] = [describe(c, self.pack) for c in self.invs[first].get("requires", [])
                                     if not (entered and self._within(self._rel(g, cm[first].get(cond_key(c))), dm))]
                if self.invs[first].get("actor") and self.invs[first]["actor"] not in self.actor_unlocks:
                    res["blocked_by"].insert(0, f"액터 {self.actors[self.invs[first]['actor']]['name']} 미해금")
            elif not within(it["investable"]):
                reason = "material_short"
                bal = self.balance_at(abs_deadline) if dm["unit"] == "play_minutes" else self.balance_at_session(d["value"])
                res["short_by"] = {c: n - bal[c] for c, n in self.invs[first].get("cost", {}).items() if bal[c] < n}
            else:
                reason = "withheld"
        res["investable"] = reason in ("achieved", "stat_short", "withheld") or (
            not req and reason not in ("cycle_not_entered", "entered_late"))
        res["completed"] = completed and entered
        res["target_met"] = within(tr["target_met"])
        observed = self.play >= abs_deadline - NEG_EPS if dm["unit"] == "play_minutes" else self.observed_until(d)
        res["censored"] = not res["achieved"] and reason not in ("cycle_not_entered", "entered_late") and not observed
        res["status"] = "censored" if res["censored"] else reason
        if res["censored"] and "short_by" in res:
            res["short_by_unconfirmed"] = res.pop("short_by")
        res["reason"] = reason
        first_unlock = trk[req[0]]["prereq_met"] if req else (start, 0) if entered else None
        res["times"] = {
            "unlock": self._rel(g, first_unlock) if req else ((0.0, 0) if entered and cyc else first_unlock),
            "investable": self._rel(g, _max_time([trk[i]["investable"] for i in req])) if req else None,
            "invested": self._rel(g, _max_time([trk[i]["invested"] for i in req])) if req else None,
            "target_met": self._rel(g, tr["target_met"]),
            "achieved": self._rel(g, tr["achieved"]),
        }
        if g["target"].get("type") == "build":
            self._build_goal_result(g, tr, res, within)
        return res

    def _build_goal_result(self, g, tr, res, within):
        """빌드 목표: 빌드 준비(투자·습득)와 실용 빌드(준비 + 장비·필수 액션·허용 변형 실제 장착)를 나눠 남긴다.
        최초 달성 뒤의 장착 해제는 lost로 따로 기록하고 달성 시각은 바꾸지 않는다. 기회가 기록된 회차에서는
        필수 액션의 실제 사용을 별도 지표로 남긴다(기회 기록이 없으면 None)."""
        b = g["target"]["build"]
        bd = self.builds[b]
        res["build"] = b
        res["build_ready"] = within(tr.get("build_ready"))
        res["practical"] = within(tr["target_met"])
        res["times"]["build_ready"] = self._rel(g, tr.get("build_ready"))
        res["times"]["lost"] = self._rel(g, tr.get("lost"))
        res["unequipped_after"] = tr["achieved"] is not None and tr.get("lost") is not None
        res["lost_cycle"] = tr.get("lost_cycle")
        res["equip_unmet"] = self.equip_unmet(b) if not res["practical"] else []
        cyc = g.get("cycle") or self.cycle
        eq = bd.get("equip") or {}
        if not self.slots_eval.get(cyc):
            res["used"] = None
            return
        a = bd["actor"]
        used = {x: sum(st["used"] for (c, _r, aa, xx), st in self.act.items() if c == cyc and aa == a and xx == x)
                for x in list(eq.get("actives", [])) + list(eq.get("variants", []))}
        acts_ok = all(used[x] > 0 for x in eq.get("actives", []))
        var_ok = not eq.get("variants") or any(used[x] > 0 for x in eq["variants"])
        res["used"] = {"all": acts_ok and var_ok, "by_action": used}

    def _target_blockers(self, g, a):
        t = g["target"]
        if t.get("type") == "milestone":
            m = next(x for x in self.pack["milestones"] if x["id"] == t["milestone"])
            return [describe(c, self.pack) for c in unmet(m.get("when", []), self._view(a))] or [f"이정표 {t['milestone']}"]
        if t.get("type") == "build":
            bd = self.builds[t["build"]]
            return ([describe(c, self.pack) for c in unmet(bd.get("practical", []), self._view(bd["actor"]))]
                    + self.equip_unmet(t["build"]))
        conds = t.get("all") if t.get("type") == "conditions" else []
        return [describe(c, self.pack) for c in unmet(conds, self._view(a))]

    # ------------------------------------------------------------ 요약
    def summary(self):
        out = super().summary()
        by_cycle = self.cycle_ledger()
        out["campaign"] = {
            "eval_actor": self.main, "plan": self.plan_id, "cycle_reached": self.cycle,
            "cycles": {str(c): {"start": self.cycle_starts[c], "ready": self.cycle_ready.get(c),
                                "milestones": dict(self.ms.get(c, {})),
                                "clears": dict(self.cycle_clear_log.get(c, {}))} for c in self.cycle_starts},
            "actors": {a: {"unlocked": self.actor_unlocks.get(a), "learned": sorted(self.char[a]["learned"]),
                           "loadout": dict(self.char[a]["loadout"]), "equip_hist": sorted(self.char[a]["equip_hist"]),
                           "build": self.build.get(a) or self._default_build(a),
                           "weapon_tier": (self.gear_defs[self.char[a]["equipped"]["weapon"]]["tier"]
                                           if self.char[a]["equipped"].get("weapon") else 0),
                           "invested": sorted(self.char[a]["done"])}
                       for a in self.actors},
            "horizontal": {k: [list(x) for x in v] for k, v in self.horizontal.items()},
            "actions": {"|".join(map(str, k)): dict(v) for k, v in self.act.items()},
            "effects": {"|".join(map(str, k)): v for k, v in self.effects.items()},
            "slots_eval": {str(k): v for k, v in self.slots_eval.items()},
            "slots_noopp": {str(k): v for k, v in self.slots_noopp.items()},
            "currency_by_cycle": by_cycle,
            "mismatch_by_cycle": {f"{c}|{r}": v for (c, r), v in sorted(self.mismatch_by_cycle.items())},
            "overflow": {f"{c}|{cur}": n for (c, cur), n in self.overflow.items()},
            "exchanged": {f"{c}|{f}|{t}": n for (c, f, t), n in self.exchanged.items()},
            "companions_final": list(self.companions), "control_final": self.active,
            "control_start": self.control_start,
        }
        if self.classified:
            out["expedition"] = self._expedition_summary()
        return out

    EARN_STEPS = (1, 2, 4, 6)

    def _expedition_summary(self):
        """원정 지표: 그룹, 지역 방문·플레이 분, 자원별 누적 입고 도달 시각, 개조 장착·발동, T1 제작 시각."""
        from . import resources
        cum, reach = Counter(), {}
        for t, _s, _src, cur, q in self.ledger_in:
            before = cum[cur]
            cum[cur] += q
            for k in self.EARN_STEPS:
                if before < k <= cum[cur]:
                    reach.setdefault(cur, {})[str(k)] = t
        main = self.track[self.main]
        return {
            "group": self.group, "eval_actor": self.main,
            "regions": {f"{c}|{r}": {"visits": self.region_visits[(c, r)], "minutes": self.region_minutes[(c, r)]}
                        for (c, r) in set(self.region_visits) | set(self.region_minutes)},
            "earned_at": reach,
            "mods": {"|".join(map(str, k)): dict(v) for k, v in self.mod_stats.items()},
            "mod_equip": {a: dict(self.char[a]["mod_equip"]) for a in self.actors if self.char[a]["mod_equip"]},
            "mod_hist": [list(x) for x in self.mod_hist],
            "slots": dict(self.slot_equip),
            "post_equip": {k: [list(x) for x in v] for k, v in self.post_equip.items()},
            "t1_craft": main.get("t1_craft", {}).get("invested") if "t1_craft" in main else None,
            "kinds": {c: resources.kind_of(self.pack, c) for c in self.pack["currencies"]},
        }


def _abs_deadline(g, start):
    """목표 기한의 게임 시작 기준 시각(분). cycle_minutes면 회차 진입 시각 + 기한, 그 밖에는 기한 그대로."""
    d = g["deadline"]
    if g.get("cycle") and d["unit"] == "cycle_minutes":
        return (start or 0.0) + d["value"]
    return d["value"]


def action_status(c, evaluated=True):
    """한 표본·한 회차·한 액션의 상태(그 회차 기록 기준). 우선순위: 실제 사용 > 기회 있었지만 미사용(장착 중 기회)
    > 미장착(습득했지만 기회 때 미장착) > 미습득 > 기회 없음(배치되지 않았거나 발동 기회가 없음).
    발동 기회 기록이 없는 슬롯만 있었던 회차는 평가 안 함."""
    if not evaluated:
        return "not_evaluated"
    c = c or {}
    if c.get("used", 0) > 0:
        return "used"
    if c.get("equipped_opp", 0) > 0:
        return "unused"
    if c.get("not_equipped", 0) > 0:
        return "not_equipped"
    if c.get("not_learned", 0) > 0:
        return "not_learned"
    return "no_opportunity"
