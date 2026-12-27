"""성장 팩 엔진: 콘텐츠 해금·선택, 보상 규칙, 수령, 투자, 성장 목표 판정.

같은 시각의 처리 순서는 고정이다: 보상·해금 → 수령 → 투자 가능 기록 → 투자 → 목표 판정.
보스 첫 성공으로 관측을 끝내지 않는다. 관측은 누적 플레이 시간이 가장 늦은 목표 기한에 닿을 때까지 이어진다.
"""
from __future__ import annotations

import random
from collections import Counter

from . import categories
from .economy_rules import EconomyRules
from .pack import (PackError, check, check_all, cond_key, describe, level_of, level_need, options_of, player_styles,
                   unmet, variant_settings)
from .state_trace import Tracer

NEG_EPS = 1e-12


class EntryRejected(PackError):
    pass


class _HypoView:
    """보상을 받은 뒤의 상태를 가정한 조건 판정용 보기."""

    def __init__(self, sim, content, grant, items):
        self.sim, self.content, self.grant, self.items = sim, content, grant, items

    def cleared(self, c):
        return c == self.content or self.sim.cleared(c)

    def earned(self, cur):
        return self.sim.earned_total[cur] + self.grant.get(cur, 0)

    def balance(self, cur):
        return self.sim.have(cur) + self.grant.get(cur, 0)

    def has_item(self, it):
        return it in self.items or self.sim.has_item(it)

    def invested(self, iid):
        return self.sim.invested(iid)

    def level(self):
        lv = self.sim.pack.get("levels")
        return level_of(self.sim.pack, self.earned(lv["currency"])) if lv else 1

    def has_gear(self, g):
        return self.sim.has_gear(g)

    def item_level(self, slot):
        return self.sim.item_level(slot)

    def __getattr__(self, name):               # growth-pack/3 조건(이정표·회차·액터·액션)은 현재 상태 그대로
        return getattr(self.sim, name)


class GrowthSim(EconomyRules):
    def __new__(cls, pack=None, *args, **kwargs):        # pack=None: copy.deepcopy(복제 탐색)
        # growth-pack/3(액터·액션·이정표·캠페인 회차)은 확장 엔진으로 만든다. 호출하는 쪽(배치·비교·웹)은 그대로.
        if cls is GrowthSim and isinstance(pack, dict) and pack.get("pack", {}).get("schema") == "growth-pack/3":
            from .campaign import CampaignSim
            cls = CampaignSim
        return object.__new__(cls)

    def __init__(self, pack, cohort, settings=None, seed=0, run_index=0, record=False, carryover=None,
                 horizon_minutes=None, trace=False):
        """carryover: 기존 유저의 이월 잔고(기초 보유량). 유입이 아니므로 누적 획득(earned)에는 넣지 않는다.
        horizon_minutes: 관측 끝을 팩의 마지막 기한보다 늦게 잡을 때(여러 팩을 같은 기록으로 비교)."""
        self.pack = pack
        if cohort not in pack["cohorts"]:
            raise PackError(f"정의되지 않은 코호트: {cohort}")
        self.cohort_id = cohort
        self.cohort = pack["cohorts"][cohort]
        self.profile = pack["profiles"][self.cohort["profile"]]
        self.settings = settings or variant_settings(pack)
        self.plan = self.settings["plan"]
        self.priority = list(pack["policies"]["investment_priority"][self.settings["priority"]])
        self.timing = self.settings["timing"]
        self.auto_claims = self.settings["claims"]
        self.rng = random.Random(f"{seed}|{run_index}|combat")
        self.seed, self.run_index = seed, run_index
        self.v2 = pack["pack"].get("schema") in ("growth-pack/2", "growth-pack/3")
        self.options = options_of(pack, self.settings) if self.v2 else set()
        on = lambda x: "option" not in x or x["option"] in self.options
        # 확률 강화는 전투와 다른 난수열을 쓴다(고정 활동 재생에서도 전투 기록이 흔들리지 않게).
        self.rng_enh = random.Random(f"{seed}|{run_index}|enhance")
        self.contents = pack["contents"]
        self.order = list(self.contents)
        self.rules = {rid: r for rid, r in pack["reward_rules"].items()
                      if ("plans" not in r or self.plan in r["plans"]) and on(r)}
        self.rules_by_content = {c: [(rid, r) for rid, r in self.rules.items() if r["content"] == c]
                                 for c in self.contents}
        self._claim_ix = {}                    # 콘텐츠 -> 그 성공이 열 수 있는 수령
        self._prov_ix = {}                     # (재화·아이템, 종류) -> [(콘텐츠, [(규칙, 첫 성공 보상인가)])]
        self.claims = {cid: c for cid, c in pack.get("claims", {}).items() if on(c)}
        # 캐릭터: 첫 캐릭터가 주 캐릭터(목표 판정 대상). 계정 범위 상태는 공유, 캐릭터 범위는 캐릭터별.
        self.char_defs = pack.get("characters") or pack.get("actors") or {"main": {"name": "주 캐릭터"}}
        self.main = next(iter(self.char_defs))
        self.active = self.main
        self.char = {c: {"done": {}, "lines": Counter(), "gear": {}, "bonus": Counter(), "equipped": {}}
                     for c in self.char_defs}
        self.acc_done = {}
        self.acc_lines = Counter()
        self.gear_defs = pack.get("gear", {})
        self.schedule = {}
        for e in pack["policies"].get("character_schedule", []):
            self.schedule[e["session"]] = e["character"]
        self.limit_n = Counter()               # (범위 키, 규칙 ID, 주기 번호) -> 지급 횟수
        self.capped = Counter()                # 규칙 ID -> 상한으로 지급하지 않은 성공 수
        self.claim_keys = set()                # 캐릭터·주기 수령 키
        self.claim_n = Counter()
        self.missions = any(c.get("mission") for c in self.claims.values())
        self.clear_n = Counter()               # 49차 기간 미션: (기간, 기간 번호, 콘텐츠) -> 성공 횟수(미션이 있는 팩만 센다)
        self.equip_track = {}                  # 장비 -> 주 캐릭터 첫 장착 시각
        self.gear_track = {}                   # 장비 -> 주 캐릭터 첫 획득 시각
        self.level_times = {}                  # 레벨 -> 도달 시각
        self.enh = {}                          # 투자 ID -> {"attempts", "fails"}(주 캐릭터)
        self.back_log = []                     # 47차: [(분, 실패한 투자, 되돌린 단계들, 캐릭터, 그 투자의 몇 번째 결제)] 강화 실패
        self.pay_no = {}                       # 47차: (캐릭터, 투자) -> 결제 횟수(성공·실패 모두)
        self.enh_fails = Counter()             # (캐릭터, 투자 ID) -> 현재 연속 실패(실패 보정)
        self.switches = 0
        self.invs = pack["investments"]
        self.goals = pack["goals"]
        # 41차: 관측 목표(goals)와 플레이 행동 목표(policies.play_goals)를 나눈다. 행동 목표가 팩에 있으면 행동(부족분 묶음·
        # 마감 압박·회차 전환 대기·관측 길이)은 그것만 보고, 관측 목표는 판정·보고에만 쓴다. 없는 옛 팩은 관측 목표가 행동도 정한다.
        pg = pack["policies"].get("play_goals")
        self.play_sep = pg is not None
        self.play_goals = pg if self.play_sep else self.goals
        self.goal_of = {}
        for gid, g in self.play_goals.items():
            for iid in g.get("required_investments") or []:
                self.goal_of.setdefault(iid, gid)
        # 41차: 신규 성장 시스템(growth_system 표시) 비용을 모으려고 따로 파밍하는가. existing = 기존 플레이 방식(파밍 안 함)
        self.growth_farming = self.settings.get("growth_farming") or pack["policies"].get("growth_farming") or "existing"
        # 41차: 시뮬레이션 시간(분)을 정하면 그 시각까지만 실행한다(목표 기한·관측 최소 시간과 무관)
        self.stop_minutes = self.settings.get("simulation_minutes") or pack["policies"].get("simulation_minutes")
        # 47차: 달력 일수로 정하면(플레이 일수) 유형마다 하루 플레이 분 × 일수가 요청 시간이다(플레이 시간과 달력 시간 분리)
        self.sim_days = self.settings.get("simulation_days") or pack["policies"].get("simulation_days")
        if self.sim_days:
            spd = int((pack.get("calendar") or {}).get("sessions_per_day") or 1)
            self.stop_minutes = float(self.sim_days) * float(self.cohort["session_minutes"]) * spd
        # 하루 단위 실행(일수 지정 또는 보상 소진 시 쉬는 정책): 남은 분에 할 것이 없어도 그날의 분은 지나간다.
        # 그렇지 않으면 남은 분만큼 달력이 앞당겨져 요청 일수보다 하루·주 한도를 더 받는다
        self.day_fill = bool(self.stop_minutes) and bool(
            self.sim_days or (pack["policies"].get("choice") or {}).get("skip_exhausted"))
        self.idle_minutes = 0.0
        # 42차: 시뮬레이션 시간을 정하면 종료 시각을 넘겨 끝나는 활동은 정산하지 않는다(보상·결제·로그 없음).
        # 관측 시각 T = T 이하에 정산된 거래만. 정산하지 않은 활동은 감사용으로 cut에 남긴다(end_cut: false면 41차 동작)
        ec = self.settings.get("end_cut", pack["policies"].get("end_cut", True))
        self.end_cut = ec is not False and bool(self.stop_minutes)
        self.cut = None
        # 48차: 상태 전이 기록 [거래 순번, 분, 캐릭터, 종류, 대상, 부가]. 거래 순번 = 그 일이 일어난 직후의 원장 줄 수라
        # 같은 분에 일어난 결제·성공·하락·교체·챕터 사건의 앞뒤가 그대로 남는다(행동에는 영향을 주지 않는다).
        self.glog = []
        self.act_log = []                     # 48차: 활동 [시작 분, 소요 분, 콘텐츠, 성공, 시작 때 원장 줄 수, 접속 번호]
        self.stops = set(self.pack["policies"].get("invest_stops") or [])   # 48차: 플레이어가 투자하지 않는 단계(행동 목표)
        self._lmeta = []                      # 41차: 거래 순서(_lseq)와 같은 줄 수 — (액터, 회차)
        self.record = record
        self.events = [] if record else None
        # 계정 상태. 47차: 팩의 초기 보유(start_stock)는 시각 0의 기초 잔고다(생산·지급으로 세지 않는다)
        if carryover is None and pack.get("start_stock"):
            carryover = dict(pack["start_stock"])
        for cur in (carryover or {}):
            if cur not in pack["currencies"]:
                raise PackError(f"이월 잔고: 정의되지 않은 재화 {cur}")
            if isinstance(carryover[cur], bool) or not isinstance(carryover[cur], int) or carryover[cur] < 0:
                raise PackError(f"이월 잔고 {cur}: 0 이상의 정수여야 합니다")
        self.opening = Counter({c: n for c, n in (carryover or {}).items() if n})
        self.bal = Counter(self.opening)
        self.earned_total = Counter()
        self.horizon_minutes = horizon_minutes
        self.items = {}                       # item -> 시각
        self.success_n = Counter()            # 콘텐츠별 성공 수(계정)
        self.first_clear = {}                 # 콘텐츠 -> 시각
        self.unlocked = {}                    # 콘텐츠 -> 시각
        self.unlock_log = []                  # [(시각, 콘텐츠, 회차)] 해금 이력(회차 초기화와 무관하게 누적)
        self.count_after = Counter()          # success_count_after 규칙 카운터
        self.rule_once = set()
        self.claimed = {}                     # 수령 ID -> 시각
        self.done = {}                        # 투자 ID -> 시각 (조작 캐릭터 보기: 계정 + 그 캐릭터)
        self.lines = Counter()                # (stat, line, scope) -> 값 (조작 캐릭터 보기)
        # 시간
        self.play = 0.0
        self.session = 0
        self.session_used = 0.0
        self.attempt_no = 0
        # 기록
        self.ledger_in = []                   # (분, 회차, 출처 ID, 재화, 수량)
        self.ledger_items = []                # (분, 출처 ID, 아이템)
        self.ledger_out = []                  # (분, 회차, 투자 ID, 재화, 수량)
        self.inv_track = {i: {"prereq_met": None, "investable": None, "invested": None} for i in self.invs}
        self.cond_met = {i: {} for i in self.invs}   # 투자 ID -> {조건 키: 처음 충족 시각}
        self.goal_track = {g: {"target_met": None, "achieved": None} for g in self.goals}
        self.play_track = ({g: {"target_met": None, "achieved": None} for g in self.play_goals} if self.play_sep
                           else self.goal_track)
        self.content_stats = {c: {"attempts": 0, "successes": 0, "minutes": 0.0, "fail_minutes": 0.0}
                              for c in self.contents}
        self.choice_reasons = Counter()
        self.log = []                         # 활동 기록 (콘텐츠, 성공, 회차, 소요 분) — 재생용
        self.mismatch = []                    # 고정 활동 재생에서 해금이 맞지 않은 슬롯 (번호, 콘텐츠, 사유)
        self.last_choice = None
        self._pending_event = None
        self.finished = None
        # 정책 진단: 부족분 대상 규칙, 성향, 보류 사유(투자 -> {사유: 처음 본 시각}), 재화별 첫 부족 시각
        self.needs_rule = self.settings.get("needs_rule", "first_pending")
        self.holds = {}
        self.hold_detail = {}
        self.session_marks = []               # 51차: 접속 k가 시작할 때의 [원장 줄 수, 상태 전이 수](접속 직후의 수령을 전날로 세지 않게)
        self.session_starts = []              # 접속 번호 k의 시작 시각(누적 분) = session_starts[k-1]
        self.stat_log = []                    # (분, 액터, 능력치, 계통, 값) 값이 바뀔 때만(검토 기록용)
        self._stat_last = {}
        self.first_short = {}
        self.first_short_cyc = {}              # (회차, 재화) -> 그 회차에서 처음 부족을 본 시각
        self.style, self.style_id = {}, "standard"
        # 검토 기록: 목표 판정 시점의 상태(바뀐 값만)와 지급·소비의 실제 처리 순서(0 지급, 1 소비)
        self.tracer = Tracer() if trace else None
        self._lseq = []
        # 47차: 변환(교환·제작·분해·개봉) — 반복 가능, 주기 한도, 확률 결과. 거래 출처 = 변환 키
        self.convs = {k: c for k, c in (pack.get("conversions") or {}).items() if c.get("enabled", True) is not False}
        self.conv_n = Counter()               # (변환, 주기 번호) -> 실행 수
        self.conv_total = Counter()           # 변환 -> 실행 수
        self.conv_draws = Counter()           # (변환, 결과 번호) -> 뽑힌 수
        self.rule_draws = Counter()           # (규칙, 결과 번호) -> 뽑힌 수
        self.rng_conv = random.Random(f"{seed}|{run_index}|convert")
        self.skip_exhausted = bool((pack["policies"].get("choice") or {}).get("skip_exhausted"))
        self.next_need = bool((pack["policies"].get("choice") or {}).get("next_need"))
        self.expected_drops = bool((pack["policies"].get("choice") or {}).get("expected_drops"))
        self.opens = self._open_table() if self.expected_drops else {}
        self.idle_log = []                    # [(접속 번호, 누적 분, 남은 분, 사유)] 할 활동이 없어 쉬는 시간
        self.end_info = None
        self._init_extra()
        self._init_rules()                    # 51차: 달력 시각·지갑·입장 능력치·대체 지급(팩에 정의가 있을 때만)
        self._init_style()
        self._sync()
        self._settle()

    def _init_extra(self):
        """확장 엔진이 첫 정리(_settle) 전에 상태를 더하는 자리. 기본 엔진은 아무것도 하지 않는다."""

    # ------------------------------------------------------------ 조건 보기
    def cleared(self, c):
        return c in self.first_clear

    def earned(self, cur):
        return self.earned_total[cur]

    def balance(self, cur):
        return self.have(cur)

    def has_item(self, it):
        return it in self.items

    def invested(self, iid):
        return iid in self.done

    def play_minutes(self):
        return self.play

    def level(self):
        lv = self.pack.get("levels")
        return level_of(self.pack, self.earned_total[lv["currency"]]) if lv else 1

    def has_gear(self, g):
        return g in self.char[self.active]["gear"]

    def item_level(self, slot):
        g = self.char[self.active]["equipped"].get(slot)
        return self.gear_defs[g]["ilvl"] if g else 0

    # ------------------------------------------------------------ 캐릭터
    def _sync(self):
        """조작 캐릭터 보기(done·lines)를 계정 상태 + 그 캐릭터 상태로 다시 만든다."""
        ch = self.char[self.active]
        self.done = {**self.acc_done, **ch["done"]}
        lines = Counter()
        for src in (self.acc_lines, ch["lines"]):
            for k, val in src.items():
                lines[k] += val
        self.lines = lines

    def switch_character(self, cid):
        """조작 캐릭터 전환. 계정 상태(여정·공용·설계도·재화·클리어)는 그대로, 캐릭터 상태는 각자 유지된다."""
        if cid not in self.char:
            raise PackError(f"정의되지 않은 캐릭터: {cid}")
        if cid == self.active:
            return
        self.active = cid
        self.switches += 1
        self._sync()
        if self.record:
            self.events.append({"type": "switch", "minutes_at": self.play, "session": self.session, "character": cid})

    def on_main(self):
        return self.active == self.main

    def _tracked(self, iid):
        """주 캐릭터 기준 기록 대상인지(계정 범위는 언제나)."""
        return self.invs[iid]["scope"] == "account" or self.on_main()

    def _enh_tracked(self, iid):
        """47차: 강화 시도·실패·되돌림 기록 대상(평가 캐릭터 또는 계정 범위). 캠페인 엔진도 같은 기준을 쓴다."""
        return self.invs[iid]["scope"] == "account" or self.active == self.main

    # ------------------------------------------------------------ 장비
    def gear_power(self, g, ch=None):
        ch = ch or self.char[self.active]
        base = sum(e["value"] for e in self.gear_defs[g].get("effects", []))
        return base + sum(val for (gg, _s, _l), val in ch["bonus"].items() if gg == g)

    def _give_gear(self, g, source):
        ch = self.char[self.active]
        if g in ch["gear"]:
            return False
        ch["gear"][g] = self.play
        self._mark("gear", g, source)
        if self.on_main() and g not in self.gear_track:
            self.gear_track[g] = self.play
        if self._pending_event is not None:
            self._pending_event.setdefault("gear", []).append({"gear": g, "source": source})
        self._equip_update()
        return True

    def _take_gear(self, g):
        ch = self.char[self.active]
        if ch["gear"].pop(g, None) is not None:
            self._mark("ungear", g)
        for k in [k for k in ch["bonus"] if k[0] == g]:
            del ch["bonus"][k]
        slot = self.gear_defs[g]["slot"]
        if ch["equipped"].get(slot) == g:
            del ch["equipped"][slot]
        self._equip_update()

    def _equip_update(self):
        """부위마다 가장 센 장비를 장착한다(교체: 효과를 더하지 않는다). 같으면 아이템 레벨, 그다음 현재 장비."""
        ch = self.char[self.active]
        by_slot = {}
        for g in ch["gear"]:
            by_slot.setdefault(self.gear_defs[g]["slot"], []).append(g)
        for slot, gs in by_slot.items():
            cur = ch["equipped"].get(slot)
            by_lv = self.equip_rule == "ilvl"         # 51차: 아이템 레벨이 높은 것부터(옛 장비의 강화 합이 더 커도 갈아입는다)
            best = max(gs, key=lambda g: (self.gear_defs[g]["ilvl"] if by_lv else 0, self.gear_power(g, ch), self.gear_defs[g]["ilvl"], g == cur))
            if best != cur:
                ch["equipped"][slot] = best
                self._mark("equip", best, slot)
                if self.on_main() and best not in self.equip_track:
                    self.equip_track[best] = self.play
                if self._pending_event is not None:
                    self._pending_event.setdefault("equips", []).append({"slot": slot, "gear": best, "from": cur})
                elif self.record:
                    self.events.append({"type": "equip", "minutes_at": self.play, "session": self.session,
                                        "character": self.active, "slot": slot, "gear": best, "from": cur})

    # ------------------------------------------------------------ 주기 제한
    _per_at = None

    def period(self, kind):
        if self.clock:
            at = (self.session, self.session_used)
            if self._per_at != at:             # 같은 시각의 기간 번호는 한 번만 센다
                self._per_at, self._per = at, {}
            if kind not in self._per:
                self._per[kind] = self.clock.number(kind, self.wall_now())
            return self._per[kind]
        cal = self.pack["calendar"]
        day = max(0, self.session - 1) // cal["sessions_per_day"]
        return day if kind == "day" else day // cal["days_per_week"]

    def scope_key(self, scope):
        if scope == "share_group":
            return "group:" + (self.char_defs[self.active].get("share_group") or self.active)
        return "account"

    def _limit_key(self, rid, lim):
        return (self.scope_key(lim.get("scope", "account")), rid, lim["period"], self.period(lim["period"]))

    def _capped(self, rid, r):
        lim = r.get("limit")
        if not lim or "limits" not in self.options:
            return False
        return self.limit_n[self._limit_key(rid, lim)] >= lim["count"] or self._cap_full(r)

    def now(self):
        return (self.play, self.session)

    # ------------------------------------------------------------ 능력치
    def stat(self, stat, lines=None, scope="character"):
        tot = 0
        for (s, ln, sc), v in self.lines.items():
            if s != stat or (lines is not None and ln not in lines):
                continue
            if scope == "account" and sc != "account":
                continue
            tot += v
        if scope == "character" and self.gear_defs:
            ch = self.char[self.active]
            for g in ch["equipped"].values():
                for e in self.gear_defs[g].get("effects", []):
                    if e["stat"] == stat and (lines is None or e["line"] in lines):
                        tot += e["value"]
                for (gg, s, ln), v in ch["bonus"].items():
                    if gg == g and s == stat and (lines is None or ln in lines):
                        tot += v
        if scope == "character":
            tot += self._buff_sum(self.active, stat, lines)
        return tot

    def success_rate(self, content):
        base = self.profile["success"][content]
        cb = self.pack["combat"]
        k = cb["stat_bonus_per_point"]
        if not k:
            return base
        pts = self.stat("attack") + self.stat("survival")
        return min(cb["max_rate"], max(cb["min_rate"], base + k * pts))

    def expected_minutes(self, content):
        p = self.success_rate(content)
        return p * self.minutes_of(content, True) + (1 - p) * self.minutes_of(content, False)

    def minutes_of(self, content, ok):
        """한 번 도전에 드는 분. 확장 엔진은 장착 효과(지역 활동 시간 단축)를 반영한다."""
        return self.contents[content]["minutes"]["success" if ok else "fail"]

    # ------------------------------------------------------------ 입장
    def remaining(self):
        return self.cohort["session_minutes"] - self.session_used

    def fits(self, content):
        m = self.contents[content]["minutes"]
        return max(m["success"], m["fail"]) <= self.remaining() + NEG_EPS

    def open_contents(self):
        out = [c for c in self.order if c in self.unlocked and self.fits(c)]
        if self.gates:
            now = {}
            out = [c for c in out if not self.entry_short(c, now)]
        if self.skip_exhausted:
            out = [c for c in out if not self._exhausted(c)]
        if self.runs:                         # 52차: 출정 횟수가 남은 전투를 앞에, 허가증을 써야 하는 전투를 뒤에 둔다(점수가 같으면 앞의 것)
            out = [c for c in out if self.run_left(c)] + [c for c in out if not self.run_left(c) and self.permit_ok(c)]
        return out

    def _exhausted(self, c):
        """47차(선택 정책 skip_exhausted): 이미 깬 콘텐츠인데 지금 다시 해도 줄 보상이 하나도 없으면(주기 한도·1회 보상 소진)
        고르지 않는다. 할 것이 없으면 접속을 쉬고(대기 기록) 다음 초기화(다음 접속)를 기다린다."""
        if c not in self.first_clear and self.success_n[c] == 0:
            return False
        n = self.success_n[c] + 1
        for rid, r in self.rules_by_content[c]:
            if r["when"] == "success_count_after":
                if rid not in self.rule_once and check_all(r.get("after", []), self):
                    return False
                continue
            if self._rule_grant(rid, r, n) is not None:
                return False
        return True

    def start_session(self):
        self.session += 1
        self.session_used = 0.0
        self.session_starts.append(self.play)
        self.session_marks.append([len(self._lseq), len(self.glog)])
        if self.session in self.schedule:
            self.switch_character(self.schedule[self.session])
            self._settle()
        if self.clock and self.clock.claim_at == "login":
            self._settle()                    # 51차: 접속하자마자 지난 기간의 권리를 받고 바로 쓴다

    # ------------------------------------------------------------ 시도
    def attempt(self, content, success=None, session=None):
        """콘텐츠 한 번 도전. success로 결과를 강제할 수 있다(검증·재생용).

        session을 주면 그 회차로 넘어간다. 시간이 모자라면 다음 회차를 연다.
        """
        if content not in self.contents:
            raise EntryRejected(f"정의되지 않은 콘텐츠: {content}")
        if content not in self.unlocked:
            raise EntryRejected(f"{content}: 아직 해금되지 않았습니다")
        if session is not None:
            while self.session < session:
                self.start_session()
        if self.session == 0 or not self.fits(content):
            self.start_session()
            if not self.fits(content):
                raise EntryRejected(f"{content}: 회차 시간({self.cohort['session_minutes']}분)보다 깁니다")
        short = self.entry_short(content)
        if short:
            raise EntryRejected(f"{content}: 입장 능력치가 모자랍니다({', '.join(f'{k} {n}' for k, n in short.items())})")
        if not self.run_left(content) and not self.permit_ok(content):
            raise EntryRejected(f"{content}: 이번 기간의 출정 횟수를 다 썼고 출정 허가증도 없습니다")
        p = self.success_rate(content)
        roll = self.rng.random()            # 강제 결과여도 난수 1회 소비
        ok = (roll < p) if success is None else bool(success)
        m = self.minutes_of(content, ok)
        if self.end_cut and self.play + m > float(self.stop_minutes) + 1e-9:
            # 42차: 종료 시각 뒤에 끝나는 활동 — 보고 범위 밖. 시간만 종료 시각까지 흐르고 정산하지 않는다
            self.cut = {"content": content, "success": ok, "start": round(self.play, 4), "end": round(self.play + m, 4)}
            self.session_used += float(self.stop_minutes) - self.play
            self.play = float(self.stop_minutes)
            return None
        self.attempt_no += 1
        self.act_log.append([round(self.play, 4), m, content, ok, len(self._lseq), self.session])
        self.log.append((content, ok, self.session, m))
        self.play += m
        self.session_used += m
        cs = self.content_stats[content]
        cs["attempts"] += 1
        cs["minutes"] += m
        ev = None
        if self.record:
            ev = {"type": "attempt", "n": self.attempt_no, "session": self.session, "minutes_at": self.play,
                  "content": content, "success": ok, "rate": round(p, 4), "spent_minutes": m,
                  "rewards": [], "unlocks": [], "claims": [], "investments": [], "goals": [],
                  "choice": self.last_choice}
            self.events.append(ev)
        self.last_choice = None
        self._pending_event = ev
        if ok:
            cs["successes"] += 1
            self._use_run(content)
            self._reward(content)
        else:
            cs["fail_minutes"] += m
        self._settle()
        self._pending_event = None
        return ok

    def apply_slot(self, content, success, session, minutes):
        """고정 활동 슬롯 하나. 전투 결과와 시간은 기록 그대로 쓰고 다시 굴리지 않는다.

        이 팩의 해금 상태와 맞지 않는 슬롯(콘텐츠 없음·잠김)은 시간만 흐르고 보상을 주지 않는다.
        """
        while self.session < session:
            self.start_session()
        self.attempt_no += 1
        self.log.append((content, success, session, minutes))
        self.rng.random()                   # 난수 소비 위치를 연결 모드와 맞춘다(결과에는 쓰지 않음)
        self.play += minutes
        self.session_used += minutes
        reason = None
        if content not in self.contents:
            reason = "콘텐츠 없음"
        elif content not in self.unlocked:
            reason = "잠김: " + ", ".join(describe(c, self.pack) for c in unmet(self.contents[content].get("unlock", []), self))
        elif success and not self.run_left(content) and not self.permit_ok(content):
            reason = "출정 횟수 없음"
        ev = None
        if self.record:
            ev = {"type": "attempt", "n": self.attempt_no, "session": session, "minutes_at": self.play,
                  "content": content, "success": bool(success), "rate": None, "spent_minutes": minutes,
                  "rewards": [], "unlocks": [], "claims": [], "investments": [], "goals": [], "choice": None,
                  "mismatch": reason}
            self.events.append(ev)
        self._pending_event = ev
        if reason:
            self.mismatch.append((self.attempt_no, content, reason))
        else:
            cs = self.content_stats[content]
            cs["attempts"] += 1
            cs["minutes"] += minutes
            if success:
                cs["successes"] += 1
                self._use_run(content)
                self._reward(content)
            else:
                cs["fail_minutes"] += minutes
        self._settle()
        self._pending_event = None
        return reason

    def _grant(self, source, grant, items=(), kind="rewards"):
        t, s = self.now()
        out = {}
        lv = self.pack.get("levels")
        before = self.level() if lv else None
        for cur, n in grant.items():
            if n <= 0:
                continue
            self.bal[cur] += n
            if self.wallet and cur == self.wallet["bound"]:
                self.bound[self.active] += n
            self.earned_total[cur] += n
            self.ledger_in.append((t, s, source, cur, n))
            self._lmark(0)
            out[cur] = n
        if lv:
            for L in range(before + 1, self.level() + 1):
                self.level_times[L] = t
                if self._pending_event is not None:
                    self._pending_event.setdefault("levels", []).append(L)
        new_items = []
        for it in items:
            if it not in self.items:          # 이미 가진 아이템(다른 경로의 설계도 등)은 다시 주지 않는다
                self.items[it] = t
                self.ledger_items.append((t, source, it))
                new_items.append(it)
        if self._pending_event is not None:
            self._pending_event[kind].append(
                {"id": source, "grant": out, "items": new_items})
        return out

    def _rule_grant(self, rid, r, n_after):
        """규칙이 이번 성공(누적 n_after번째)에 줄 보상. 상태는 바꾸지 않는다. 주기 상한에 닿았으면 None."""
        if self._capped(rid, r):
            return None
        when = r["when"]
        if when == "first_success":
            return (r.get("grant", {}), r.get("items", [])) if n_after == 1 else None
        if when == "success":
            if "sequence" in r:
                seq = r["sequence"]
                g = seq[n_after - 1] if n_after <= len(seq) else r.get("then", {})
                return g, r.get("items", [])
            return r.get("grant", {}), r.get("items", [])
        if when == "success_count_after":
            if rid in self.rule_once or not check_all(r.get("after", []), self):
                return None
            if self.count_after[rid] + 1 == r["at_count"]:
                return r.get("grant", {}), r.get("items", [])
        return None

    def _reward(self, content):
        # 조건(대장 첫 성공 이후 등)은 이번 보상을 주기 전 상태로 판정한다.
        counted = [rid for rid, r in self.rules_by_content[content]
                   if r["when"] == "success_count_after" and rid not in self.rule_once
                   and check_all(r.get("after", []), self)]
        self.success_n[content] += 1
        if self.missions:
            for per in ("day", "week", "month") if self.clock else ("day", "week"):
                self.clear_n[(per, self.period(per), content)] += 1
        n = self.success_n[content]
        for rid, r in self.rules_by_content[content]:
            if r["when"] == "success_count_after":
                if rid not in counted:
                    continue
                self.count_after[rid] += 1
                if self.count_after[rid] == r["at_count"]:
                    self.rule_once.add(rid)
                    self._grant(rid, r.get("grant", {}), r.get("items", []))
                continue
            if self._capped(rid, r) and self._rule_grant_uncapped(rid, r, n) is not None:
                self.capped[rid] += 1
                continue
            got = self._rule_grant(rid, r, n)
            if got is not None and r.get("chance") is not None and r["chance"] < 1:
                # 41차 지급 확률: 전투 난수와 다른 난수열(확률이 없는 규칙은 난수를 쓰지 않는다)
                if not hasattr(self, "rng_drop"):
                    self.rng_drop = random.Random(f"{self.seed}|{self.run_index}|drop")
                if self.rng_drop.random() >= r["chance"]:
                    self.drop_miss = getattr(self, "drop_miss", Counter())
                    self.drop_miss[rid] += 1
                    got = None
                    # 47차 limit.per=clear: 완수 보상 기회는 확률이 빗나가도 쓴 것으로 센다(보상 없는 반복 방지)
                    if (r.get("limit") or {}).get("per") == "clear" and "limits" in self.options:
                        self.limit_n[self._limit_key(rid, r["limit"])] += 1
                        if (r["limit"].get("cap") or {}).get("unit") == "clear":
                            self.limit_n[self._cap_key(r["limit"])] += 1
            if got is not None and r.get("draws"):
                # 47차: 확률 결과표(한 번 뽑을 때 결과 하나, 결과 확률 합 ≤ 1). 정수 수량을 그대로 지급(기대값 지급 아님)
                g2 = Counter(got[0])
                g2.update(self._draw(r["draws"], int(r.get("rolls", 1)), self.rng_draw, self.rule_draws, rid))
                got = (dict(g2), got[1])
            if got is not None:
                if r.get("limit") and "limits" in self.options:
                    self.limit_n[self._limit_key(rid, r["limit"])] += 1
                    if r["limit"].get("cap"):
                        self.limit_n[self._cap_key(r["limit"])] += self._cap_use(r["limit"], got[0])
                self._grant(rid, self._split(got[0], r.get("bound")), got[1])
        if n == 1:
            self.first_clear[content] = self.play

    @property
    def rng_draw(self):
        if not hasattr(self, "_rng_draw"):
            self._rng_draw = random.Random(f"{self.seed}|{self.run_index}|draw")
        return self._rng_draw

    @staticmethod
    def _draw(outcomes, rolls, rng, counter, key):
        """결과표에서 rolls번 뽑는다(매번 난수 1개, 누적 확률 구간). 합이 1보다 작으면 남은 구간은 「없음」."""
        out = Counter()
        for _ in range(max(0, rolls)):
            u, acc = rng.random(), 0.0
            for i, o in enumerate(outcomes):
                acc += float(o["p"])
                if u < acc:
                    counter[(key, i)] += 1
                    for cur, n in (o.get("grant") or {}).items():
                        if n:
                            out[cur] += n
                    break
        return out

    # ------------------------------------------------------------ 47차 변환(교환·제작·분해·개봉)
    def _conv_key(self, k, c):
        lim = c.get("limit")
        if not lim:
            return None
        per = lim.get("period")
        return (k, per, self.period(per) if per in ("day", "week") else 0)

    def _conv_ok(self, k, c):
        lim = c.get("limit")
        if lim and self.conv_n[self._conv_key(k, c)] >= int(lim["count"]):
            return False
        if not check_all(c.get("requires", []), self) or not self._on_sale(c):
            return False
        return all(self.have(cur, c.get("pay") == "free") >= n for cur, n in c["inputs"].items())

    def _expand_need(self, need):
        """47차: 부족 품목을 만드는 변환이 있으면 그 입력도 모을 대상이다(교환 재료를 주는 콘텐츠를 고르게)."""
        need = Counter(need)
        for _ in range(4):
            add = Counter()
            for k, c in self.convs.items():
                if (c.get("trigger") or "need") == "off" or not self._on_sale(c):
                    continue
                outs = c.get("outputs") or {}
                hit = [cur for cur in outs if need[cur] > 0 and outs[cur] > 0]
                drawn = any(need[cur] > 0 for o in c.get("draws") or [] for cur in o.get("grant", {}))
                if not hit and not drawn:
                    continue
                # 확률 결과로만 나오는 품목은 기대값으로 횟수를 내다보지 않는다(한 번씩 실제로 뽑는다)
                runs = max([-(-need[cur] // outs[cur]) for cur in hit] or [1])
                for cur, n in c["inputs"].items():
                    d = runs * n - self.have(cur, c.get("pay") == "free")
                    if d > need[cur] + add[cur]:
                        add[cur] = d - need[cur]
            if not add:
                break
            need.update(add)
        return {c: n for c, n in need.items() if n > 0}

    def _open_table(self):
        """50차(expected_drops): 품목 하나를 조건·한도 없이 바꿔 얻는 양 {품목: {얻는 품목: 1개당 양}}(상자 → 내용물, 이어지는 교환 포함).
        내용물이 하나로 정해지지 않는 변환(재료 두 가지 이상)과 확률 결과는 넣지 않는다."""
        one = {}
        for c in self.convs.values():
            inp = [(cur, n) for cur, n in c["inputs"].items() if n > 0]
            if (c.get("trigger") or "need") != "off" and len(inp) == 1 and not c.get("limit") and not c.get("requires"):
                to = one.setdefault(inp[0][0], {})
                for cur, n in (c.get("outputs") or {}).items():
                    to[cur] = max(to.get(cur, 0), n / inp[0][1])
        out = {}
        for cur in one:
            seen, step = {}, {cur: 1.0}
            for _ in range(4):
                nxt = {}
                for x, q in step.items():
                    for y, r in one.get(x, {}).items():
                        if y != cur and y not in seen:
                            nxt[y] = max(nxt.get(y, 0), q * r)
                seen.update(nxt)
                step = nxt
            out[cur] = seen
        return out

    def _opened(self, grant):
        """받을 보상에 바로 바꿀 수 있는 양을 더한다(상자는 상자로도, 내용물로도 센다)."""
        out = Counter(grant)
        for cur, q in grant.items():
            for x, r in self.opens.get(cur, {}).items():
                out[x] += q * r
        return out

    def _conv_demand(self):
        """지금 결제를 기다리는 성장(선행 충족·미완료)의 부족 재료를 변환 사슬로 거슬러 올라간 수요 {품목: 부족량}."""
        if self.convert_in_order:
            return self._demand_in_order()
        need = Counter()
        for iid in self.pending():
            if not self.prereq_met(iid):
                continue
            for cur, n in self._want_cost(iid).items():
                d = n - self.have(cur)
                if d > need[cur]:
                    need[cur] = d
        return Counter(self._expand_need(need)) if need else need

    def _convert(self):
        """변환 실행: trigger always(보유하면 바로, 예: 상자 개봉) / need(성장 비용 부족을 메울 때만) / off.
        한 번 = 입력 결제(출처=변환 키) → 출력·확률 결과 지급(출처=변환 키). 주기 한도를 넘지 않는다."""
        if not self.convs:
            return
        for _guard in range(5000):
            demand = None
            did = False
            hold = Counter()                  # 51차: 앞세운 변환(룬·쿠폰 구매)이 모으는 중인 재료 — 뒤 변환이 먼저 쓰지 않는다
            for k, c in self.convs.items():
                trig = c.get("trigger") or "need"
                if trig == "off":
                    continue
                if not self._conv_ok(k, c):
                    if (c.get("first") or c.get("pay") == "free") and self._wanted(k, c, demand):
                        if c.get("first"):
                            hold.update(c["inputs"])
                            hold_by = k
                        else:
                            self._free_short(k, c)
                    continue
                if trig == "need":
                    if demand is None:
                        demand = self._conv_demand()
                    outs = set(c.get("outputs") or {}) | {cur for o in c.get("draws") or [] for cur in o.get("grant", {})}
                    if not any(demand[cur] > 0 for cur in outs):
                        continue
                if hold and any(hold[cur] and self.have(cur) - n < hold[cur] for cur, n in c["inputs"].items()):
                    self._delay(k, hold_by)
                    continue
                self._do_convert(k, c)
                did = True
                break
            if not did:
                return
        raise PackError("변환이 끝나지 않습니다(순환 교환 의심)")

    def _do_convert(self, k, c):
        for cur, n in c["inputs"].items():
            if n > 0:
                self._pay(k, cur, n, c.get("pay") == "free")
        g = Counter(c.get("outputs") or {})
        if c.get("draws"):
            g.update(self._draw(c["draws"], int(c.get("rolls", 1)), self.rng_conv, self.conv_draws, k))
        if c.get("limit"):
            self.conv_n[self._conv_key(k, c)] += 1
        self.conv_total[k] += 1
        self._grant(k, dict(g), kind="claims")

    def _rule_grant_uncapped(self, rid, r, n):
        lim, r2 = r.get("limit"), dict(r)
        r2.pop("limit", None)
        return self._rule_grant(rid, r2, n) if lim else None

    # ------------------------------------------------------------ 같은 시각 정리
    def _mark(self, kind, key, extra=None):
        """48차 상태 전이 한 줄. 종류: ok 투자 성공 · fail 강화 실패(부가 = 되돌린 단계) · gear/ungear 장비 획득·소모 ·
        equip 장착 · unlock 콘텐츠 해금 · event 진행 사건 · done 회차 완료 자격 · reset 성장 초기화."""
        self.glog.append([len(self._lseq), round(self.play, 4), self.active, kind, key, extra])

    def _lmark(self, kind):
        """거래 한 줄의 순서(0 지급·1 소비)와 그때 조작 캐릭터·회차를 함께 남긴다(거래 원장 복원용)."""
        self._lseq.append(kind)
        self._lmeta.append((self.active, getattr(self, "cycle", 1)))

    def _settle(self):
        t = self.now()
        self._prio_memo = None
        # 1) 해금
        for c in self.order:
            if c not in self.unlocked and check_all(self.contents[c].get("unlock", []), self):
                self.unlocked[c] = t[0]
                # 40차 B: 해금 이력(시각, 콘텐츠, 회차). 회차 초기화로 unlocked에서 빠져도 이전 회차 이력은 남는다
                self.unlock_log.append((t[0], c, getattr(self, "cycle", 1)))
                self._mark("unlock", c)
                if self._pending_event is not None:
                    self._pending_event["unlocks"].append(c)
        # 2) 수령
        if self.auto_claims:
            for cid in self.claims:
                self.claim(cid)
        # 2-1) 47차 변환(교환·제작·분해·개봉)
        self._convert()
        # 3) 투자 가능 기록
        self._note_all()
        # 4) 투자
        if self.timing != "hold":
            while True:
                pick = self._next_purchase()
                if pick is None:
                    break
                if self.alts:
                    self._fetch_aid(pick)
                self.invest(pick)
        if self.gates:
            self._note_entry()
        # 5) 목표 판정
        self._check_goals()

    def _claim_key(self, cid):
        """수령 한도 키. account_once는 None(claimed로 판정)."""
        c = self.claims[cid]
        lim = c.get("limit", "account_once")
        if lim == "character_once":
            return (cid, "char", self.active)
        if lim == "period":
            return (cid, self.scope_key(c.get("scope", "account")), c["period"], self.period(c["period"]))
        return None

    def claim_open(self, cid):
        if not self._claim_term(self.claims[cid]):
            return False                      # 52차: 날짜가 정해진 규칙(예고된 변경으로 끝나거나 새로 생기는 지급)
        k = self._claim_key(cid)
        if self.claims[cid].get("pick") and self._pick_key(cid) in self.claim_keys:
            return False                      # 51차: 여러 권리 가운데 기간마다 하나만 고르는 보상에서 이미 골랐다
        return (cid not in self.claimed) if k is None else (k not in self.claim_keys)

    def claimable(self, cid):
        c = self.claims[cid]
        return self.claim_open(cid) and check_all(c.get("requires", []), self) and self.mission_done(c) and self._page_open(cid)

    def mission_done(self, c, extra=None):
        """49차 기간 미션: 이번 기간(하루·주)에 정해진 콘텐츠를 count번 성공했는가. prev.any = 바로 앞 기간에 하나라도 성공,
        prev.none = 바로 앞 기간에 하나도 성공하지 않음(미션 부여 기준). extra = 이번에 성공할 콘텐츠(미리보기).
        50차 of=prev: 횟수를 바로 앞 기간에서 센다(지난 기간 실적으로 이번 기간에 받는 보상)."""
        m = c.get("mission")
        if not m:
            return True
        per, now = c["period"], self.period(c["period"])
        last = m.get("of") == "prev"
        if sum(self.clear_n[(per, now - last, x)] for x in m["contents"]) + (extra in m["contents"] and not last) < m["count"]:
            return False
        return self._mission_given(c)

    def _mission_given(self, c):
        """미션 부여 기준(prev): 바로 앞 기간에 any 가운데 하나라도 성공했고 none은 하나도 성공하지 않았는가."""
        per, now = c["period"], self.period(c["period"])
        prev = c["mission"].get("prev") or {}
        won = {k: any(self.clear_n[(per, now - 1, x)] for x in prev.get(k) or []) for k in ("any", "none")}
        return (won["any"] or not prev.get("any")) and not won["none"]

    def _mission_share(self, content):
        """50차(expected_drops): 여러 번 이겨야 받는 기간 미션 보상 가운데 이번 한 번의 몫 = 보상 ÷ 남은 횟수.
        이번 기간의 남은 접속 시간에 남은 횟수를 다 채울 수 없으면 0. 이번 한 번으로 채워 바로 받는 보상은 _preview가 온전히 센다."""
        out = Counter()
        for cid, c in self._claims_by(content):
            m = c.get("mission")
            if not m or content not in m["contents"] or not self._claim_preview_ok(cid, content):
                continue
            last = m.get("of") == "prev"
            if last and not self._claim_term(c, ahead=True) or not last and not (self.claim_open(cid) and self._mission_given(c)):
                continue
            left = m["count"] - sum(self.clear_n[(c["period"], self.period(c["period"]), x)] for x in m["contents"])
            if left < (1 if last else 2) or left * self.expected_minutes(content) > self._period_left(c["period"]) + NEG_EPS:
                continue
            for cur, q in (c.get("grant") or {}).items():
                out[cur] += q / left
        return out

    def _period_left(self, kind):
        """이번 기간(하루·주)이 끝날 때까지 남은 접속 분(지금 접속의 남은 시간 포함)."""
        if self.clock:
            now, more = self.period(kind), 0
            while self.clock.number(kind, self.clock.wall(self.session + more + 1, 0)) == now:
                more += 1
            return self.remaining() + more * self.cohort["session_minutes"]
        cal = self.pack["calendar"]
        per = cal["sessions_per_day"] * (1 if kind == "day" else cal["days_per_week"])
        idx = max(0, self.session - 1)
        return self.remaining() + ((idx // per + 1) * per - 1 - idx) * self.cohort["session_minutes"]

    def _choose_grant(self, c):
        """선택 수령: 지금 부족한 재화를 가장 많이 메우는 묶음(같으면 앞의 것)."""
        need = self.needs()[0]
        return max(c["choose"], key=lambda g: (sum(min(g.get(cu, 0), n) for cu, n in need.items()),
                                               -c["choose"].index(g)))

    def claim(self, cid):
        """수령. 한도(계정 1회·캐릭터 1회·주기)를 이미 썼거나 조건이 안 되면 False(중복 지급 없음)."""
        if cid not in self.claims:
            raise PackError(f"정의되지 않은 수령: {cid}")
        if not self.claimable(cid):
            return False
        c = self.claims[cid]
        k = self._claim_key(cid)
        if k is not None:
            self.claim_keys.add(k)
        if c.get("pick"):
            self.claim_keys.add(self._pick_key(cid))
        self.claim_n[cid] += 1
        self.claimed.setdefault(cid, self.play)
        grant = dict(c.get("grant", {}))
        if "choose" in c:
            for cu, n in self._choose_grant(c).items():
                grant[cu] = grant.get(cu, 0) + n
        if self.clock:
            # 51차: 권리가 생긴 시각(지난 기간 실적이면 기간이 바뀐 시각)과 받은 시각을 따로 남긴다
            now = self.wall_now()
            past = (c.get("mission") or {}).get("of") == "prev"
            self._mark("claim", cid, [self.clock.opened(c["period"], now) if past else now, now])
        self._grant(cid, self._split(grant, c.get("bound")), kind="claims")
        for g in c.get("gear", []):
            self._give_gear(g, cid)
        if c.get("buff"):
            self._add_buff(cid, c["buff"])
        return True

    # ------------------------------------------------------------ 투자
    def prereq_met(self, iid):
        return check_all(self.invs[iid].get("requires", []), self)

    def affordable(self, iid):
        return all(self.have(c) >= n for c, n in self._pay_cost(iid)[0].items())

    def investable(self, iid):
        return iid not in self.done and self.prereq_met(iid) and self.affordable(iid)

    def _note(self, iid):
        if not self._tracked(iid):
            return
        tr = self.inv_track[iid]
        t = self.now()
        cm = self.cond_met[iid]
        for c in self.invs[iid].get("requires", []):
            k = cond_key(c)
            if k not in cm and check(c, self):
                cm[k] = t
        if tr["prereq_met"] is None and self.prereq_met(iid):
            tr["prereq_met"] = t
        if tr["investable"] is None and self.prereq_met(iid) and self.affordable(iid):
            tr["investable"] = t

    def _note_all(self):
        for iid in self.invs:
            if iid not in self.done:
                self._note(iid)

    def _protected_cost(self, iid):
        """iid보다 우선순위가 높은 미완료 항목 중, 선행 조건이 충족됐거나 그 사슬에 있는 항목의 비용 합과
        재화별로 그 비용을 요구한 항목 목록. 지금 이 플레이어가 살 수 없는 항목(다른 캐릭터 전용, 다음 회차,
        이미 대안을 산 선택 성장)은 보호하지 않는다(설정 reserve_others면 다른 캐릭터 항목도 보호).
        A 또는 B처럼 같은 묶음의 대안은 하나(우선순위가 높은 것)만 보호한다: 대안 비용을 합산하지 않는다.
        50차: 행동 목표 밖의 단계(stops)는 사지 않으므로 그 몫도 남기지 않는다."""
        prot, need, by = set(), Counter(), {}
        alt_seen = set()
        for h in self._prio():
            if h == iid:
                break
            if h in self.done or h in self.stops or not self._protectable(h):
                continue
            miss = unmet(self.invs[h].get("requires", []), self._cond_view(h))
            if all(c["type"] == "invested" and c["investment"] in prot for c in miss):
                prot.add(h)
                grp = self._alt_group(h)
                if grp is not None:
                    if grp in alt_seen:
                        continue
                    alt_seen.add(grp)
                for c, n in self._want_cost(h).items():
                    if n > 0:
                        need[c] += n
                        by.setdefault(c, []).append(h)
        return need, by

    def _protectable(self, h):
        """보호 대상이 될 수 있는 미완료 항목인가(확장 엔진: 소유 캐릭터·회차·대안 확인)."""
        return True

    def _cond_view(self, h):
        return self

    def _alt_group(self, h):
        """같은 묶음의 대안(A 또는 B) 식별자. 기본 엔진에는 없다."""
        return None

    def _skip_purchase(self, iid):
        return False                           # 확장 엔진의 정책 제외 훅

    def _order_hold(self, iid):
        """확장 엔진의 순서 정책 보류 훅: (사유, 상세) 또는 None."""
        return None

    def _next_purchase(self):
        for iid in self._prio():
            if not self.investable(iid) or self._skip_purchase(iid):
                continue
            if self.style.get("usable_actions_only") and not self._style_usable(iid):
                self._hold(iid, "not_equippable")
                continue
            if iid in self.stops:
                self._hold(iid, "policy_stop")
                continue
            cost = self._pay_cost(iid)[0]
            oh = self._order_hold(iid)
            if oh is not None:
                self._hold(iid, oh[0], oh[1])
                continue
            if self._style_protect(iid):
                # 성향 보호: 이 항목이 실제로 쓰는 재화만 본다(다음 장비 단계 비용을 깎지 않으면 산다)
                nxt = self._style_next_cost()
                short = sorted(c for c in cost if cost[c] > 0 and self.have(c) - cost[c] < nxt.get(c, 0))
                if short:
                    self._hold(iid, "protect_next_gear:" + ",".join(short),
                               {c: {"keep": nxt[c], "have": self.have(c), "cost": cost[c], "for": [self._style_next_id]}
                                for c in short})
                    continue
            if self.timing == "reserve" or self._reserve_only(iid):
                # 이번 구매가 실제로 쓰는 재화만 본다: 쓰지 않는 재화가 상위 항목 몫보다 적어도 이 구매는 막지 않는다.
                prot, by = self._protected_cost(iid)
                short = sorted(c for c, n in prot.items() if cost.get(c, 0) > 0 and self.have(c) - cost[c] < n)
                if short:
                    self._hold(iid, "reserve:" + ",".join(short),
                               {c: {"keep": prot[c], "have": self.have(c), "cost": cost[c], "for": by[c]} for c in short})
                    continue
            return iid
        return None

    # ------------------------------------------------------------ 플레이어 성향(packs/player_styles.json)
    def _init_style(self):
        """성향은 구매 순서·보호할 비용·활동 선택 방식만 바꾼다(보상·비용·확률은 그대로)."""
        sid = self.settings.get("style")
        self.style_id = sid or "standard"
        self.style = player_styles(self.pack).get(sid, {}) if sid else {}
        order = self.style.get("order")
        if not order:
            return
        # 선호 종류의 항목을 팩 구매 순서에서 lead칸 앞당긴다(없으면 맨 앞으로). 같은 칸이면 order에 적은 종류 순.
        rank = {k: n for n, k in enumerate(order)}
        lead = self.style.get("lead", len(self.priority))
        pos = {i: n for n, i in enumerate(self.priority)}

        def key(i):
            inv = self.invs[i]
            r = min(rank.get(categories.use_group(i, inv), len(rank)), rank.get(categories.style_class(i, inv), len(rank)))
            return (pos[i] - lead + r / (len(rank) + 1), pos[i]) if r < len(rank) else (pos[i], pos[i])
        self.priority.sort(key=key)

    def _style_protect(self, iid):
        """장비형: 선호 종류가 아닌 성장은 '다음 장비 단계'(우선순위상 첫 미완료 선호 항목 중 선행 조건을 갖춘 것) 비용을
        남겨 둘 수 있을 때만 산다. 이 경우 _next_purchase가 _protected_cost 대신 _style_next_cost를 쓴다."""
        prot = self.style.get("protect")
        if not prot:
            return False
        inv = self.invs[iid]
        return categories.style_class(iid, inv) not in prot and categories.use_group(iid, inv) not in prot

    def _style_next_cost(self):
        prot = self.style.get("protect")
        self._style_next_id = None
        for i in self.pending():
            inv = self.invs[i]
            if (categories.style_class(i, inv) in prot or categories.use_group(i, inv) in prot) and self.prereq_met(i):
                self._style_next_id = i
                return Counter(inv.get("cost", {}))      # 선행 조건을 갖춰 비용만 모으면 되는 다음 장비 단계
        return Counter()

    def _style_usable(self, iid):
        """지금 장착해 쓸 수 있는 기술·연계인가(기본 엔진: 액션 개념 없음)."""
        return True

    def _hold(self, iid, reason, detail=None):
        """구매 보류 기록: 사유별 처음 본 시각과(있으면) 어떤 상위 성장의 어떤 비용 때문인지."""
        if reason not in self.holds.setdefault(iid, {}):
            self.holds[iid][reason] = self.play
            if detail:
                self.hold_detail.setdefault(iid, {})[reason] = detail

    def invest(self, iid):
        """비용 차감 직전에도 투자 가능 여부를 기록한다(즉시 구매도 누락되지 않게)."""
        if iid in self.done:
            raise PackError(f"{iid}: 이미 투자했습니다")
        self._note(iid)
        if not self.investable(iid):
            raise PackError(f"{iid}: 선행 조건 또는 비용이 부족합니다")
        t, s = self.now()
        inv = self.invs[iid]
        cost, alt = self._pay_cost(iid)
        for c, n in cost.items():
            if n > 0:
                self._pay(iid, c, n)
        self._prio_memo = None
        ak = (self.active, iid)
        self.pay_no[ak] = self.pay_no.get(ak, 0) + 1
        if alt:
            self.alt_n[(iid, alt["id"])] += 1
            self._mark("alt", iid, alt["id"])
        if "chance" in inv and "chance" in self.options and not self._roll(iid, inv, alt):
            self._fail_back(iid, inv["chance"])
            return False
        ch = self.char[self.active]
        for e in inv.get("effects", []):
            if "gear" in e:
                ch["bonus"][(e["gear"], e["stat"], e["line"])] += e["value"]
            else:
                key = (e["stat"], e["line"], inv["scope"])
                self.lines[key] += e["value"]
                (self.acc_lines if inv["scope"] == "account" else ch["lines"])[key] += e["value"]
        self.done[iid] = (t, s)
        self._mark("ok", iid, inv.get("actor") if inv.get("actor") not in (None, self.active) else None)
        (self.acc_done if inv["scope"] == "account" else ch["done"])[iid] = (t, s)
        if self._tracked(iid):
            self.inv_track[iid]["invested"] = (t, s)
        if self._pending_event is not None:
            self._pending_event["investments"].append({"id": iid, "cost": dict(cost)})
        elif self.record:
            self.events.append({"type": "invest", "minutes_at": t, "session": s, "id": iid})
        if inv.get("consumes_gear"):
            self._take_gear(inv["consumes_gear"])
        if inv.get("makes_gear"):
            self._give_gear(inv["makes_gear"], iid)
        elif any("gear" in e for e in inv.get("effects", [])):
            self._equip_update()
        self._note_all()
        self._mark_stats(inv.get("actor") or self.active)
        return True

    def _stat_value(self, a, stat, line):
        return self.stat(stat, [line], "character") if a == self.active else None

    def _mark_stats(self, a):
        """능력치 계통별 현재 값을 기록한다(바뀐 것만). 검토 기준의 「특정 부위 능력치 도달」을 저장된 기록으로 다시 판정한다."""
        t = self.play
        for st, sd in self.pack.get("stats", {}).items():
            for ln in sd.get("lines", {}):
                v = self._stat_value(a, st, ln)
                if v is None:
                    continue
                k = (a, st, ln)
                if self._stat_last.get(k, 0) != v:
                    self._stat_last[k] = v
                    self.stat_log.append((t, a, st, ln, v))

    def _rate_now(self, iid, inv):
        """이번 시도의 성공 확률(연속 실패 표·pity까지, 대체 지급·코어 부스트 전)."""
        ch_def, fails = inv["chance"], self.enh_fails[(self.active, iid)]
        rate, after = ch_def["rate"], ch_def.get("after_fail")
        if after and fails:
            rate = after[min(fails, len(after)) - 1]
        if "pity" in self.options and ch_def.get("pity_step"):
            rate += ch_def["pity_step"] * fails
        return rate

    def _roll(self, iid, inv, alt=None):
        """확률 강화 1회(비용은 이미 냄). 실패 보정(pity)·코어 부스트는 옵션이 켜졌을 때만.
        50차 after_fail: 연속 n번 실패한 뒤의 성공 확률 표(n이 표보다 길면 마지막 값). 확률 강화의 일부라 옵션 없이 적용한다."""
        ch_def = inv["chance"]
        key = (self.active, iid)
        rate = self._rate_now(iid, inv)
        if alt:
            # 51차: 룬·쿠폰은 정한 성공률을 그대로 쓴다(보정과 겹치지 않는다). 52차 보조재는 지금 확률에 더한다
            rate = rate + alt["add"] if "add" in alt else alt.get("rate", 1)
        b = ch_def.get("boost")
        boosted = False
        if b and "core_boost" in self.options and self.bal[b["currency"]] >= 1:
            t, s = self.now()
            self.bal[b["currency"]] -= 1
            self.ledger_out.append((t, s, iid, b["currency"], 1))
            self._lmark(1)
            rate += b["bonus"]
            boosted = True
        rate = min(1.0, rate)
        ok = self.rng_enh.random() < rate
        if self._enh_tracked(iid):
            e = self.enh.setdefault(iid, {"attempts": 0, "fails": 0, "boosted": 0})
            e["attempts"] += 1
            e["fails"] += 0 if ok else 1
            e["boosted"] += boosted
            if alt:
                e["alt"] = e.get("alt", 0) + 1
        self.enh_fails[key] = 0 if ok else self.enh_fails[key] + 1
        if self._pending_event is not None:
            self._pending_event.setdefault("enhance", []).append(
                {"id": iid, "rate": round(rate, 4), "success": ok, "boosted": boosted})
        return ok

    def _fail_back(self, iid, ch_def):
        """47차: 실패 결과 「1단계 하락」「초기 단계로」 — 이미 오른 단계를 되돌린다(비용은 돌려주지 않는다).
        되돌린 단계의 효과도 뺀다. 처음 도달 시각(추적 기록)은 그대로 둔다."""
        fail = ch_def.get("fail")
        undo = []
        if fail not in ("down", "reset"):
            self.back_log.append((round(self.play, 4), iid, [], self.active, self.pay_no.get((self.active, iid), 0)))
            self._mark("fail", iid, [])
            return
        for k in ch_def.get("chain") or []:
            if k in self.done:
                undo.append(k)
                if fail == "down":
                    break
        ch = self.char[self.active]
        for k in undo:
            inv = self.invs[k]
            for e in inv.get("effects", []):
                if "gear" in e:
                    ch["bonus"][(e["gear"], e["stat"], e["line"])] -= e["value"]
                else:
                    key = (e["stat"], e["line"], inv["scope"])
                    self.lines[key] -= e["value"]
                    (self.acc_lines if inv["scope"] == "account" else ch["lines"])[key] -= e["value"]
            self.done.pop(k, None)
            (self.acc_done if inv["scope"] == "account" else ch["done"]).pop(k, None)
        if undo and self._enh_tracked(iid):
            e = self.enh.setdefault(iid, {"attempts": 0, "fails": 0, "boosted": 0})
            e["lost"] = e.get("lost", 0) + len(undo)
        self.back_log.append((round(self.play, 4), iid, list(undo), self.active, self.pay_no.get((self.active, iid), 0)))
        self._mark("fail", iid, list(undo))
        if undo and self._pending_event is not None:
            self._pending_event.setdefault("enhance_back", []).append({"id": iid, "fail": fail, "undone": undo})
        if undo:
            self._note_all()

    # ------------------------------------------------------------ 목표
    def goal_value(self, gid):
        tg = self.goals[gid]["target"]
        if tg.get("type") == "gear_tier":
            g = self.char[self.active]["equipped"].get(tg["slot"])
            return self.gear_defs[g]["tier"] if g else 0
        return self.stat(tg["stat"], tg.get("lines"), self.goals[gid]["scope"])

    def _check_goals(self):
        if self.tracer is not None:
            self.tracer.point(self)
        self._track_goals(self.goals, self.goal_track, True)
        if self.play_sep:
            self._track_goals(self.play_goals, self.play_track, False)

    def _goal_value_of(self, g):
        tg = g["target"]
        if tg.get("type") == "gear_tier":
            gg = self.char[self.active]["equipped"].get(tg["slot"])
            return self.gear_defs[gg]["tier"] if gg else 0
        return self.stat(tg["stat"], tg.get("lines"), g["scope"])

    def _track_goals(self, goals, track, emit):
        t = self.now()
        for gid, g in goals.items():
            if g["scope"] == "character" and not self.on_main():
                continue                      # 목표는 주 캐릭터 기준
            tr = track[gid]
            met = (self.goal_value(gid) if goals is self.goals else self._goal_value_of(g)) >= g["target"]["min"]
            if met and tr["target_met"] is None:
                tr["target_met"] = t
            if tr["achieved"] is None and met and all(i in self.done for i in g["required_investments"]):
                tr["achieved"] = t
                if emit and self._pending_event is not None:
                    self._pending_event["goals"].append(gid)

    # ------------------------------------------------------------ 선택 정책
    def _preview(self, content):
        """이번 콘텐츠를 성공하면 받을 보상(수령 포함). 상태는 바꾸지 않는다.
        50차(선택 정책 expected_drops): 확률 지급·결과표는 기대량(확률 × 수량)으로, 여러 번 이겨야 받는 기간 미션은 한 번의 몫으로
        센다. 끄면 이전 판처럼 확률을 보지 않고, 미션은 마지막 한 번에만 센다."""
        n = self.success_n[content] + 1
        grant, items = Counter(), set()
        for rid, r in self.rules_by_content[content]:
            got = self._rule_grant(rid, r, n)
            if got and self.expected_drops and (r.get("chance", 1) < 1 or r.get("draws")):
                p = r.get("chance", 1)
                g = Counter({cur: q * p for cur, q in got[0].items()})
                for o in r.get("draws") or []:
                    for cur, q in (o.get("grant") or {}).items():
                        g[cur] += p * int(r.get("rolls", 1)) * float(o["p"]) * q
                got = (g, got[1])
            if got:
                grant.update(got[0])
                items.update(got[1])
        if self.auto_claims and self.claims:
            view = _HypoView(self, content, grant, items)
            for cid, c in self._claims_by(content):
                if self.claim_open(cid) and self._claim_preview_ok(cid, content) \
                        and not (check_all(c.get("requires", []), self) and self.mission_done(c)) \
                        and check_all(c.get("requires", []), view) and self.mission_done(c, content):
                    grant.update(c.get("grant", {}))
            if self.expected_drops and self.missions:
                grant.update(self._mission_share(content))
        return self._fold(grant), items

    def _claims_by(self, content):
        """이 콘텐츠의 성공이 열 수 있는 수령만: 다른 콘텐츠를 세는 미션뿐이고 조건이 없는 수령은 이번 성공과 무관하다."""
        out = self._claim_ix.get(content)
        if out is None:
            out = self._claim_ix[content] = [(cid, c) for cid, c in self.claims.items()
                                             if c.get("requires") or content in (c.get("mission") or {}).get("contents", ())]
        return out

    def _explore_candidates(self, open_):
        """할 일이 없을 때 처음 가 볼 콘텐츠 후보."""
        return open_

    def _reserve_only(self, iid):
        """상위 우선순위 비용을 보호한 뒤에만 사는 투자인가(타이밍 설정과 무관)."""
        return False

    def _claim_preview_ok(self, cid, content):
        """선택 정책 미리보기에서 이 콘텐츠 성공이 이 수령을 열 수 있는가(현지 수령 팩은 자격 활동만)."""
        return True

    def pending(self):
        return [i for i in self._prio() if i not in self.done and i not in self.stops]

    def needs(self):
        """현재 목표 묶음의 부족 재화·아이템. 묶음 = 우선순위 첫 미완료 항목(목표 소속이면 그 목표의 미완료 필수 투자)."""
        pend = self.pending()
        if self.growth_farming != "include_new":
            pend = [i for i in pend if not self.invs[i].get("growth_system")]
        if not pend:
            return {}, set(), []
        first = self._needs_target(pend)
        if first is None:
            return {}, set(), []
        gid = self.goal_of.get(first)
        bundle = [i for i in pend if gid and self.goal_of.get(i) == gid] if gid else [first]
        if first not in bundle:
            bundle.insert(0, first)
        cost = Counter()
        for i in bundle:
            cost.update(self._want_cost(i))
        need = {c: n - self.have(c) for c, n in cost.items() if n - self.have(c) > 0}
        if self.convs and need:
            need = self._expand_need(need)
        items, conds = set(), []
        for i in bundle:
            for c in self._primitive(unmet(self.invs[i].get("requires", []), self)):
                if c["type"] == "invested" and c["investment"] in bundle:
                    continue
                if c["type"] == "item":
                    items.add(c["item"])
                elif c["type"] in ("earned", "balance"):
                    have = self.earned_total[c["currency"]] if c["type"] == "earned" else self.have(c["currency"])
                    need[c["currency"]] = max(need.get(c["currency"], 0), c["min"] - have)
                else:
                    conds.append(c)
        if need and self.prereq_met(first):
            for c in need:
                self.first_short.setdefault(c, self.play)
                self.first_short_cyc.setdefault((getattr(self, "cycle", 1), c), self.play)
        return need, items, conds

    def _needs_target(self, pend):
        """부족분을 모을 대상(묶음의 첫 항목). first_pending(이전 규칙): 우선순위 첫 미완료 항목.
        reachable: 지금 열 수 있는 경로가 있는 첫 항목. 다음 회차 조건·막힌 선행 투자·이정표 대기·순환 참조로
        지금 진행할 수 없는 항목은 보류 사유를 남기고 건너뛴다(매번 다시 평가: 조건이 열리면 다시 대상이 된다)."""
        usable = self.style.get("usable_actions_only")
        if self.needs_rule != "reachable" and not usable:
            return pend[0]
        pset, memo = set(pend), {}
        for i in pend:
            if usable and categories.style_class(i, self.invs[i]) == "action" and not self._style_usable(i):
                self._hold(i, "not_equippable")
                continue
            if self.needs_rule == "reachable":
                why = self._blocked(i, pset, memo, ())
                if why:
                    self._hold(i, why)
                    continue
            return i
        return None if self.needs_rule == "reachable" else pend[0]

    def _blocked(self, i, pset, memo, stack):
        """항목 i를 지금 준비할 수 없는 이유(없으면 None). 재료·재화 부족은 막힘이 아니다(모으면 된다)."""
        if i in memo:
            return memo[i]
        if i in stack:
            return "circular"
        why = None
        for c in self._primitive(unmet(self.invs[i].get("requires", []), self)):
            t = c["type"]
            if t == "invested":
                x = c["investment"]
                if x not in pset:
                    why = f"prereq_unavailable:{x}"
                elif self._blocked(x, pset, memo, stack + (i,)):
                    why = f"prereq_blocked:{x}"
            elif t == "cycle":
                why = "future_cycle"
            elif t == "item":
                if not self._providers(c["item"], "item") and not self._claim_providers(c["item"]):
                    why = f"no_source:{c['item']}"
            elif t in ("earned", "balance"):
                if not self._providers(c["currency"], "cur"):
                    why = f"no_source:{c['currency']}"
            elif t == "cleared":
                pass                                   # 해금 경로는 활동 선택이 연다
            elif t == "milestone":
                why = f"wait_milestone:{c['milestone']}"
            else:
                why = f"wait:{t}"
            if why:
                break
        if why is None:
            # 47차: 비용 재화가 모자라고 그 재화를 주는 곳(콘텐츠 지급·변환·수령)이 팩 어디에도 없으면 모아도 소용없다
            for cur, n in self._want_cost(i).items():
                if n > 0 and self.have(cur) < n and not self._cur_source(cur):
                    why = f"no_source:{cur}"
                    break
        memo[i] = why
        return why

    def _cur_source(self, cur):
        """재화를 주는 곳이 있는가: 콘텐츠 지급 규칙, 변환 출력·확률 결과, 수령."""
        if self._providers(cur, "cur"):
            return True
        for c in (self.convs or {}).values():
            if c.get("trigger") == "off":
                continue
            if (c.get("outputs") or {}).get(cur, 0) > 0 or any((o.get("grant") or {}).get(cur, 0) > 0
                                                                for o in c.get("draws") or []):
                return True
        return any((cl.get("grant") or {}).get(cur, 0) > 0 for cl in (self.claims or {}).values())

    def _claim_providers(self, item):
        return [cid for cid, c in self.claims.items() if item in (c.get("items") or [])]

    def _primitive(self, conds):
        """선택 정책용으로 조건을 기본형으로 펼친다: 레벨 → 누적 재화, 대체 경로(OR) → 가장 가까운 하위 조건 하나."""
        out = []
        for c in conds:
            t = c["type"]
            if t == "level":
                lv = self.pack["levels"]
                out.append({"type": "earned", "currency": lv["currency"], "min": level_need(self.pack, c["min"])})
            elif t == "any":
                subs = [x for x in c["of"] if not check(x, self)]
                if subs:
                    # 이미 해금된 콘텐츠로 이어지는 하위 조건을 먼저(가장 가까운 경로), 아니면 첫 하위 조건
                    near = [x for x in subs if x["type"] == "cleared" and x["content"] in self.unlocked]
                    out += self._primitive([(near or subs)[0]])
            elif t == "gear" and self.gear_path and (path := self._gear_path(c["gear"])) is not None:
                out += self._primitive(path)
            else:
                out.append(c)
        return out

    def _providers(self, what, kind):
        """지금 그 재화·아이템을 줄 수 있는 콘텐츠(원본 순서). 어느 규칙이 무엇을 주는지는 실행 중에 바뀌지 않아 한 번만 찾아 둔다."""
        ix = self._prov_ix.get((what, kind))
        if ix is None:
            ix = []
            for c in self.order:
                rs = [(rid, r["when"] == "first_success") for rid, r in self.rules_by_content[c]
                      if (what in r.get("items", []) if kind == "item" else
                          any(g.get(what, 0) > 0 for g in [r.get("grant", {})] + r.get("sequence", []) + [r.get("then", {})]))]
                if rs:
                    ix.append((c, rs))
            self._prov_ix[(what, kind)] = ix
        return [c for c, rs in ix if any(not (first and self.success_n[c] > 0) and rid not in self.rule_once for rid, first in rs)]

    def _unlock_frontier(self, targets):
        """잠긴 공급처로 가는 길에서 지금 도전할 수 있는(해금됐지만 미클리어) 콘텐츠와 필요한 누적 재화."""
        frontier, cur_need, seen = [], {}, set()
        stack = list(targets)
        while stack:
            c = stack.pop(0)
            if c in seen:
                continue
            seen.add(c)
            for cond in self._primitive(unmet(self.contents[c].get("unlock", []), self)):
                if cond["type"] == "cleared":
                    x = cond["content"]
                    if x in self.unlocked:
                        if x not in frontier:
                            frontier.append(x)
                    else:
                        stack.append(x)
                elif cond["type"] in ("earned", "balance"):
                    have = self.earned_total[cond["currency"]] if cond["type"] == "earned" else self.have(cond["currency"])
                    cur_need[cond["currency"]] = max(cur_need.get(cond["currency"], 0), cond["min"] - have)
        return frontier, cur_need

    def _score(self, c, need, items):
        grant, its = self._preview(c)
        units = sum(min(grant.get(cur, 0), n) for cur, n in need.items())
        units += self.pack["policies"]["choice"].get("item_weight", 1000) * len(its & items)
        return self.success_rate(c) * units / self.expected_minutes(c)

    def _score_time_fn(self, open_, need, items):
        """효율형 점수. 부족 재화(아이템은 1개)마다 '다음 성공 보상 × 성공률 / 시도당 기대 시간'으로 가장 빠른 공급 속도를 구하고,
        남은 부족량 ÷ 그 속도가 가장 큰(가장 오래 걸리는) 재화를 병목으로 본다. 활동 점수 = 병목 부족량 중 1분당 줄이는 비율.
        서로 다른 재화의 수량을 더하지 않는다(동점일 때만 다른 부족 재화의 비율 합으로 가른다).
        다음 성공 보상에는 계정·회차 첫 성공 추가 보상 자격이 들어간다."""
        wants = dict(need)
        wants.update({("item", i): 1 for i in items})
        if not wants:
            return lambda c: 0.0
        prev = {c: self._preview(c) for c in open_}
        if self.opens:
            prev = {c: (self._opened(g), its) for c, (g, its) in prev.items()}

        def got(c, w):
            g, its = prev[c]
            return (1 if w[1] in its else 0) if isinstance(w, tuple) else g.get(w, 0)

        def rate(c, w):
            return self.success_rate(c) * min(got(c, w), wants[w]) / self.expected_minutes(c)
        best = {w: max((rate(c, w) for c in open_), default=0.0) for w in wants}
        reach = [w for w in wants if best[w] > 0]
        if not reach:
            return lambda c: 0.0
        b = max(reach, key=lambda w: wants[w] / best[w])

        def score_time(c):
            main = rate(c, b) / wants[b]
            rest = sum(rate(c, w) / wants[w] for w in reach if w != b)
            return main + 1e-6 * rest
        return score_time

    def _best(self, cands, score):
        scores = {c: score(c) for c in cands}
        best = max(scores.values(), default=0.0)
        if best <= 0:
            return None, scores, 0
        tied = [c for c in cands if best - scores[c] <= 1e-12]
        return tied[0], scores, len(tied)

    def choose(self):
        """목표 지향 선택. 입장 가능한(해금·회차 남은 시간) 콘텐츠만 후보로 쓴다."""
        open_ = self.open_contents()
        if not open_:
            return None
        if self.try_new:
            # 51차(선택 정책 try_new): 입장 능력치가 있는 전투가 처음 열리면 한 번은 들어가 본다(원본 순서대로)
            new = [c for c in open_ if self.contents[c].get("entry") and not self.cleared(c)]
            if new:
                self.choice_reasons["new:first_clear"] += 1
                if self.record:
                    self.last_choice = {"reason": "new:first_clear", "open": open_}
                return new[0]
        if self.quest_first:
            pick = self._quest_pick(open_)
            if pick:
                self.choice_reasons["quest:most_left"] += 1
                if self.record:
                    self.last_choice = {"reason": "quest:most_left", "open": open_}
                return pick
        need, items, conds = self.needs()
        reason, scores, pick = None, None, None
        if self.style.get("choice") == "first_items":
            # 수집형: 아직 없는 아이템(설계도·교본)을 다음 성공에 주는 활동을 먼저(성공률/기대 시간 순)
            firsts = [c for c in open_ if self._preview(c)[1] - set(self.items)]
            if firsts:
                pick, scores, _n = self._best(firsts, lambda c: self.success_rate(c) / self.expected_minutes(c))
                if pick:
                    reason = "style:first_items"
                    self.choice_reasons[reason] += 1
                    if self.record:
                        self.last_choice = {"reason": reason, "open": open_}
                    return pick
        score_need = self._score_time_fn(open_, need, items) if self.next_need or \
            self.style.get("choice") == "expected_time" else \
            (lambda c: self._score(c, need, items))
        # 지금 열린 콘텐츠로 얻을 수 없는 필요(아이템·재화)는 잠긴 공급처로 가는 해금 경로를 먼저 연다.
        blocked = [("item", i) for i in items if not any(c in self.unlocked for c in self._providers(i, "item"))]
        blocked += [("cur", c) for c in need if not any(x in self.unlocked for x in self._providers(c, "cur"))]
        targets = []
        for kind, w in blocked:
            targets += [c for c in self._providers(w, kind) if c not in self.unlocked]
        targets += [cd["content"] for cd in conds if cd["type"] == "cleared" and cd["content"] not in self.unlocked]
        frontier = [cd["content"] for cd in conds if cd["type"] == "cleared" and cd["content"] in self.unlocked]
        if targets or frontier:
            fr, cur_need = self._unlock_frontier(targets)
            frontier = [c for c in frontier + fr if c in open_]
            if frontier:
                pick, scores, n = self._best(frontier, lambda c: self.success_rate(c) / self.expected_minutes(c))
                reason = "unlock_path" if n == 1 else "unlock_path:tie_pack_order"
            elif cur_need:
                pick, scores, n = self._best(open_, lambda c: self._score(c, cur_need, set()))
                reason = "unlock_path:earn" if pick else None
        if pick is None and (need or items):
            pick, scores, n = self._best(open_, score_need)
            if pick:
                reason = ("need:best" if n == 1 else "need:tie_pack_order") if score_need.__name__ == "<lambda>" else \
                    ("style:expected_time" if n == 1 else "style:expected_time:tie")
        if pick is None and self.next_need:
            pick, scores = self._next_need(open_)
            if pick is None:
                return None                 # 지금 열린 활동 가운데 어떤 투자에도 보탬이 되는 것이 없다 → 접속을 마친다(대기 기록)
            reason = "need:next_target"
        if pick is None:
            unclear = [c for c in self._explore_candidates(open_) if not self.cleared(c)]
            if unclear:
                pick, reason = unclear[0], "explore:first_uncleared"
            else:
                pick, scores, n = self._best(open_, lambda c: self._score(c, {"xp": 10 ** 9}, set()))
                pick = pick or open_[0]
                reason = "idle:xp_per_minute"
        self.choice_reasons[reason] += 1
        if self.record:
            self.last_choice = {"reason": reason, "open": open_, "need": dict(need), "need_items": sorted(items),
                                "scores": {k: round(v, 4) for k, v in (scores or {}).items()}}
        return pick

    def _next_need(self, open_):
        """48차(선택 정책 next_need): 투자 순서 첫 항목의 부족분을 지금 열린 활동으로 모을 수 없으면(하루 한도 소진 등)
        순서대로 다음 항목의 부족분을 본다. 대상마다 바로 다음 단계만 본다. (활동, 점수) 또는 (None, None)."""
        pend = self.pending()
        pset, memo = set(pend), {}
        for i in pend:
            conds = self._primitive(unmet(self.invs[i].get("requires", []), self))
            if any(c["type"] == "invested" for c in conds) or self._blocked(i, pset, memo, ()):
                continue
            need = {c: n - self.have(c) for c, n in self._want_cost(i).items() if n > self.have(c)}
            if self.convs and need:
                need = self._expand_need(need)
            items = {c["item"] for c in conds if c["type"] == "item"}
            for c in conds:
                if c["type"] in ("earned", "balance"):
                    have = self.earned_total[c["currency"]] if c["type"] == "earned" else self.have(c["currency"])
                    need[c["currency"]] = max(need.get(c["currency"], 0), c["min"] - have)
            if need or items:
                pick, scores, _n = self._best(open_, self._score_time_fn(open_, need, items))
                if pick:
                    return pick, scores
        return None, None

    # ------------------------------------------------------------ 실행
    def horizon(self):
        if self.stop_minutes:
            return float(self.stop_minutes), None
        hg = list(self.goals.values()) + (list(self.play_goals.values()) if self.play_sep else [])
        mins = [g["deadline"]["value"] for g in hg if (g.get("deadline") or {}).get("unit") == "play_minutes"]
        if self.pack["observation"].get("min_minutes"):
            mins.append(self.pack["observation"]["min_minutes"])
        if self.horizon_minutes:
            mins.append(self.horizon_minutes)
        sess = [g["deadline"]["value"] for g in hg if (g.get("deadline") or {}).get("unit") == "sessions"]
        return (max(mins) if mins else None), (max(sess) if sess else None)

    def _max_sessions(self):
        """47차: 시뮬레이션 시간을 정하면 접속 수 상한(관측 기본값)으로 일찍 끊지 않는다. 시간을 다 쓰거나
        할 수 있는 활동이 없을 때까지 접속을 만든다(안전 상한만 둔다)."""
        if self.stop_minutes:
            per = min([float(self.cohort.get("session_minutes") or 1)] or [1.0])
            return int(float(self.stop_minutes) / max(per, 1.0)) * 8 + 64
        return self.pack["observation"]["max_sessions"]

    def _idle_limit(self):
        cal = self.pack.get("calendar") or {}
        return int(cal.get("sessions_per_day") or 1) * int(cal.get("days_per_week") or 7) + 1

    def _session_end(self, before):
        """접속 하나가 끝났다. 시도가 없었으면 대기(남은 분·사유)를 남긴다. 연속 대기가 한 주를 넘으면 True.
        하루 단위 실행이면 남은 분을 대기로 흘려보내고 요청 시간까지 계속한다."""
        left = self.remaining()
        if self.day_fill:
            wait = max(0.0, min(left, float(self.stop_minutes) - self.play))
            self.play += wait
            self.session_used += wait
            self.idle_minutes += wait
        if self.attempt_no != before:
            self._idle_run = 0
            return False
        why = "열린 콘텐츠 없음" if not [c for c in self.order if c in self.unlocked] else \
            "줄 보상이 남은 콘텐츠 없음(한도·1회 보상 소진)" if self.skip_exhausted else "들어갈 수 있는 콘텐츠 없음"
        self.idle_log.append((self.session, round(self.play, 4), round(left, 4), why))
        self._idle_run = getattr(self, "_idle_run", 0) + 1
        return bool(self.stop_minutes) and not self.day_fill and self._idle_run >= self._idle_limit()

    def _days_cap(self):
        """요청 시간이 정확히 하루 단위로 끝나면 마지막에 열린 빈 세션은 달력 일수에 넣지 않는다."""
        if not self.stop_minutes:
            return None
        per = float(self.cohort.get("session_minutes") or 0)
        if per <= 0:
            return None
        spd = int((self.pack.get("calendar") or {}).get("sessions_per_day") or 1)
        return -(-float(self.stop_minutes) // (per * spd))

    def _end(self, hm, hs, finished, reason=None):
        cal = self.pack.get("calendar") or {}
        spd = int(cal.get("sessions_per_day") or 1)
        if reason is None:
            if self.cut is not None or (hm is not None and self.play >= hm - NEG_EPS):
                reason = "requested_time"
            elif not finished:
                reason = "session_cap"
            else:
                reason = "goal_or_session"
        self.end_info = {"requested": None if hm is None else round(float(hm), 4), "actual": round(self.play, 4),
                         "reason": reason, "sessions": self.session, "sessions_per_day": spd,
                         "requested_days": self.sim_days,
                         "days": round(min(self.session, max_days * spd) / spd, 4) if (max_days := self._days_cap()) else
                         round(self.session / spd, 4), "idle_sessions": len(self.idle_log),
                         "idle_minutes": round(self.idle_minutes, 4),
                         "unobserved": (None if hm is None or self.play >= hm - NEG_EPS
                                        else [round(self.play, 4), round(float(hm), 4)])}

    def run(self):
        hm, hs = self.horizon()
        max_s = self._max_sessions()
        finished = False
        reason = None
        while self.session < max_s and not finished:
            self.start_session()
            before = self.attempt_no
            while True:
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

    # ------------------------------------------------------------ 판정
    @staticmethod
    def _within(t, deadline):
        if t is None:
            return False
        v = deadline["value"]
        return (t[0] <= v + NEG_EPS) if deadline["unit"] == "play_minutes" else (t[1] <= v)

    def observed_until(self, deadline):
        """관측이 기한까지 이어졌는지."""
        if deadline["unit"] == "play_minutes":
            return self.play >= deadline["value"] - NEG_EPS
        return self.session >= deadline["value"]

    def goal_result(self, gid):
        """목표 하나의 판정. status: achieved / prereq_locked / material_short / withheld / stat_short / censored."""
        g = self.goals[gid]
        d = g["deadline"]
        tr = self.goal_track[gid]
        req = g["required_investments"]
        res = {"goal": gid, "achieved": self._within(tr["achieved"], d), "blocked_by": [], "first_incomplete": None}
        completed = all(self._within(self.inv_track[i]["invested"], d) for i in req)
        first = next((i for i in req if not self._within(self.inv_track[i]["invested"], d)), None)
        res["first_incomplete"] = first
        if res["achieved"]:
            reason = "achieved"
        elif completed:
            reason = "stat_short"
        else:
            it = self.inv_track[first]
            if not self._within(it["prereq_met"], d):
                reason = "prereq_locked"
                cm = self.cond_met[first]
                res["blocked_by"] = [describe(c, self.pack) for c in self.invs[first].get("requires", [])
                                     if not self._within(cm.get(cond_key(c)), d)]
            elif not self._within(it["investable"], d):
                reason = "material_short"
                # 그 목표 기한 시점의 잔액으로 계산(분 기한: 그 분까지, 회차 기한: 그 회차 끝까지)
                bal = self.balance_at(d["value"]) if d["unit"] == "play_minutes" else self.balance_at_session(d["value"])
                res["short_by"] = {c: n - bal[c] for c, n in self.invs[first].get("cost", {}).items() if bal[c] < n}
            else:
                reason = "withheld"
        res["investable"] = reason in ("achieved", "stat_short", "withheld")
        res["completed"] = completed
        res["target_met"] = self._within(tr["target_met"], d)
        res["censored"] = not res["achieved"] and not self.observed_until(d)
        res["status"] = "censored" if res["censored"] else reason
        if res["censored"] and "short_by" in res:
            # 관측이 기한 전에 끝난 표본: 확정 부족이 아니다. 관측 끝 시점의 잔액 기준 값만 따로 둔다.
            res["short_by_unconfirmed"] = res.pop("short_by")
        res["reason"] = reason
        res["times"] = {
            "unlock": self.inv_track[req[0]]["prereq_met"],
            "investable": _max_time([self.inv_track[i]["investable"] for i in req]),
            "invested": _max_time([self.inv_track[i]["invested"] for i in req]),
            "target_met": tr["target_met"],
            "achieved": tr["achieved"],
        }
        return res

    def balance_at(self, t):
        """시각 t(포함)의 잔액 = 기초 보유량 + 유입 − 지출."""
        b = Counter(self.opening)
        for tt, _s, _src, cur, q in self.ledger_in:
            if tt <= t + NEG_EPS:
                b[cur] += q
        for tt, _s, _i, cur, q in self.ledger_out:
            if tt <= t + NEG_EPS:
                b[cur] -= q
        return b

    def balance_at_session(self, sess):
        """회차 sess(포함)가 끝난 시점의 잔액."""
        b = Counter(self.opening)
        for _t, ss, _src, cur, q in self.ledger_in:
            if ss <= sess:
                b[cur] += q
        for _t, ss, _i, cur, q in self.ledger_out:
            if ss <= sess:
                b[cur] -= q
        return b

    def currency_totals(self, until):
        """관측 끝(until 분, 포함)까지 재화별 기초·유입·지출·기말과 지급처·사용처. 재화끼리 합산하지 않는다."""
        inflow, spend, src, snk = Counter(), Counter(), Counter(), Counter()
        for t, _s, source, cur, q in self.ledger_in:
            if t <= until + NEG_EPS:
                inflow[cur] += q
                src[f"{source}:{cur}"] += q
        for t, _s, iid, cur, q in self.ledger_out:
            if t <= until + NEG_EPS:
                spend[cur] += q
                snk[f"{iid}:{cur}"] += q
        end = Counter(self.opening)
        end.update(inflow)
        end.subtract(spend)
        return {"opening": dict(self.opening), "inflow": dict(inflow), "spend": dict(spend), "end": dict(end),
                "sources": dict(src), "sinks": dict(snk)}

    # ------------------------------------------------------------ 요약
    def summary(self):
        goals = {gid: self.goal_result(gid) for gid in self.goals}
        edges = stage_edges(self.pack)
        n = len(edges)
        inflow = [Counter() for _ in range(n)]
        inflow_src = [Counter() for _ in range(n)]
        spend = [Counter() for _ in range(n)]
        spend_inv = [Counter() for _ in range(n)]
        for t, _s, src, cur, q in self.ledger_in:
            k = window_of(t, edges)
            if k is not None:
                inflow[k][cur] += q
                inflow_src[k][f"{src}:{cur}"] += q
        for t, _s, iid, cur, q in self.ledger_out:
            k = window_of(t, edges)
            if k is not None:
                spend[k][cur] += q
                spend_inv[k][f"{iid}:{cur}"] += q
        balance = [self.balance_at(d) for _gid, d in edges]
        hm, _hs = self.horizon()
        out = {
            "goals": goals,
            "inflow": inflow, "inflow_by_source": inflow_src, "spend": spend, "spend_by_investment": spend_inv,
            "balance_at_deadline": balance,
            "investments": {i: dict(t) for i, t in self.inv_track.items()},
            "claims": dict(self.claimed),
            "first_clear": dict(self.first_clear),
            "contents": self.content_stats,
            "play": self.play, "sessions": self.session, "attempts": self.attempt_no,
            "finished": self.finished,
            "choice_reasons": dict(self.choice_reasons),
            "style": self.style_id, "needs_rule": self.needs_rule,
            "holds": {i: dict(v) for i, v in self.holds.items()},
            "hold_detail": {i: dict(v) for i, v in self.hold_detail.items()},
            "first_short": dict(self.first_short),
            "currency": self.currency_totals(hm if hm is not None else self.play),
            "mismatch": Counter(r for _n, _c, r in self.mismatch),
        }
        if self.v2:
            # 해금, 설계도·재료 획득, 투자 가능, 실제 투자·장착, 목표 달성을 따로 남긴다(주 캐릭터 기준).
            first_cur = {}
            for t, _s, _src, cur, _q in self.ledger_in:
                first_cur.setdefault(cur, t)
            out["records"] = {
                "unlocks": dict(self.unlocked), "items": dict(self.items), "first_currency": first_cur,
                "gear": dict(self.gear_track), "equips": dict(self.equip_track),
                "levels": {str(k): v for k, v in self.level_times.items()},
                "enhance": {k: dict(v) for k, v in self.enh.items()},
                "capped": dict(self.capped), "claims_n": dict(self.claim_n), "switches": self.switches,
            }
        return out


def _max_time(ts):
    if any(t is None for t in ts):
        return None
    return max(ts)


def stage_edges(pack):
    """누적 플레이 분 기한을 가진 목표의 구간 경계 [(목표, 기한)], 기한 순."""
    gs = [(gid, g["deadline"]["value"]) for gid, g in pack["goals"].items() if g["deadline"]["unit"] == "play_minutes"]
    return sorted(gs, key=lambda x: x[1])


def window_of(t, edges):
    """시각 t가 속한 단계 구간 번호. 구간 k = (앞 기한, 기한 k]. 첫 구간은 0분을 포함한다. 마지막 기한 뒤는 None."""
    for k, (_g, d) in enumerate(edges):
        if t <= d + NEG_EPS:
            return k
    return None


def replay(pack, log, plan, claims=True, cohort=None):
    """같은 활동 기록(콘텐츠·성공·회차)을 보상안 plan으로 다시 지급한다. 투자는 하지 않는다(지급표 비교용)."""
    cohort = cohort or next(iter(pack["cohorts"]))
    s = variant_settings(pack, plan=plan, timing="hold", claims=claims)
    sim = GrowthSim(pack, cohort, s, record=True)
    for slot in log:
        content, success, session = slot[:3]
        sim.attempt(content, success=success, session=session)
    return sim


def replay_growth(pack, log, settings, cohort, carryover=None, finished=True, record=False, seed=None, run_index=None,
                  trace=False):
    """성장 비교: 같은 활동 기록에 이 팩의 보상·비용과 같은 투자 정책을 적용한다(전투·시간 재추첨 없음).

    지급 감사용 replay와 달리 실제로 투자하고 성장 목표를 판정한다. finished는 원래 기록이 관측 끝까지
    이어졌는지이며, 아니면 기한 전 미달은 추적 중단으로 분류된다.
    """
    # 사전 배정 그룹이 있는 팩(원정)은 원래 표본의 시드·번호로 다시 만든다: 그룹 배정·개조 파생 난수가 원래 실행과 같아야 한다.
    # 그 밖의 팩은 예전 방식 그대로(과거 결과 재현).
    ident = {"seed": seed, "run_index": run_index} if seed is not None and (pack.get("policies") or {}).get("groups") else {}
    sim = GrowthSim(pack, cohort, settings, carryover=carryover, record=record, trace=trace, **ident)
    for slot in log:
        sim.apply_slot(*slot)              # 캠페인 기록은 발동 기회·회차 전환 표시를 함께 담는다
    sim.finished = finished
    return sim


__all__ = ["GrowthSim", "EntryRejected", "replay", "replay_growth", "stage_edges", "window_of", "check", "cond_key"]
