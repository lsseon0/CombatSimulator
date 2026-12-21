"""마영전 KR 90~115 실무용 경제 실험 원본(47차)을 공식 DB에서 만든다.

출력
- packs/workbook/heroes_kr_econ_47.xlsx  : 앱 실행용 엑셀 원본(공식값 + 근거를 단 실험 가정)
- packs/workbook/combat_heroes_kr_47.json : 전투 기반(재생 모드 — 마영전 전투는 모델링하지 않는다)

원칙(47차 지시)
- 공식 값은 DB(data/heroes_kr/seeds)에서 그대로 읽는다. 행마다 「자료 상태」와 근거(문서·표·행)를 단다.
- 공식 값이 없는 칸만 실험 가정으로 채운다. 가정은 ASSUMPTIONS 표 한 곳에 근거·낮음/기준/높음과 함께 둔다.
  같은 보상을 모든 콘텐츠에 복제하지 않고, 목표에 맞춰 역산하지 않으며, 비용을 낮추지 않는다.
- 공식 값을 덮어쓰지 않는다. 정규화(별칭·지급 단위·변환)는 NORMALIZE 표에 전후를 남긴다.
- 실행에 넣지 못한 행은 EXCLUDED에 사유와 필요한 입력을 남긴다(카탈로그·보고서가 그대로 보인다).

실행: PYTHONPATH=. python tools/heroes47/build_econ.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from growthsim.heroes_kr import db as HDB  # noqa: E402
from growthsim.workbook import compile_book, write_source  # noqa: E402

WB = ROOT / "packs" / "workbook"
OUT = WB / "heroes_kr_econ_47.xlsx"
COMBAT = WB / "combat_heroes_kr_47.json"
STATUS = WB / "heroes_kr_econ_47.status.json"      # 자료 상태(공식 DB 전체 행 · 웹 「자료 상태」 화면)
PLANNER = WB / "heroes_kr_47_planner.xlsx"         # 기획자용 16시트 정리(읽기용)
STAMP = datetime(2026, 12, 21, tzinfo=timezone.utc)

# 경제 모형의 핵심 12재료(강화석은 장비 레벨별 2종으로 정규화: G65)
CORE = ("골드", "AP", "낙원의 강화석", "뉴에라의 강화석", "강화의 비약", "고급 강화의 비약", "봉인의 힘: 파편",
        "여명의 광석", "여명의 가죽", "여명의 옷감", "뉴에라의 광석", "뉴에라의 가죽", "뉴에라의 옷감")
ACC_LEVELS = (90, 100, 105, 110, 115)
GEAR_LEVELS = (90, 105, 110, 115)
RESTORE_LEVELS = (90, 95, 100, 105, 110, 115)
BASE_LEVEL = 115            # 기준 조건에서 강화하는 장비 레벨(대표 장비 1벌). 다른 레벨은 조건으로 켠다

# ---------------------------------------------------------------- 실험 가정(공식값 아님). 근거·낮음/기준/높음
# 키는 엑셀·보고서·조건에서 같은 이름으로 쓴다. 기준값만 원본에 들어가고 낮음/높음은 실험 조건이 바꾼다.
ASSUMPTIONS = OrderedDict([
    ("min_raid115", dict(what="115레벨 레이드 전투 1회 소요 분", low=12, base=15, high=20, unit="분",
                         why="공식 소요 시간 없음. 4인 레이드 1회를 보스전 1회 길이로 본 기획 가정")),
    ("min_raid110", dict(what="110레벨 레이드 전투 1회 소요 분", low=10, base=12, high=16, unit="분",
                         why="115레벨보다 짧게 둔다(권장 레벨이 낮음). 공식 값 없음")),
    ("min_squad", dict(what="결사대 1회 소요 분", low=20, base=25, high=35, unit="분",
                       why="결사대는 여러 전투로 이어지는 콘텐츠(G91). 공식 소요 시간 없음")),
    ("min_redmoon", dict(what="붉은 달의 기운 지역 전투 1회(채광 포함) 소요 분", low=8, base=10, high=14, unit="분",
                         why="일반 지역 전투 1회 + 채광 1회. 공식 값 없음")),
    ("min_short", dict(what="짧은 전투·탑 1층·전문기술 보너스 전투 1회 소요 분", low=5, base=8, high=12, unit="분",
                       why="공식 값 없음")),
    ("min_mission", dict(what="일일 미션 보상 수령에 드는 분", low=2, base=3, high=5, unit="분",
                         why="미션 자체는 다른 전투로 채운다고 보고 수령 동작만 센다")),
    ("clear_per_day_raid", dict(what="레이드 전투 1종의 하루 완수 보상 횟수", low=1, base=1, high=2, unit="회/일",
                                why="120·125레벨 레이드의 공식 '하루 1회 전투 성공 제한'(P1181·P1254)을 115·110레벨에 준용. "
                                    "115 이하 레이드의 공식 제한은 미수집")),
    ("clear_per_week_squad", dict(what="결사대 1종의 주간 완수 보상 횟수", low=1, base=1, high=3, unit="회/주",
                                  why="결사대 보상 제한 미수집. 결사대 골드(220,000)가 무한 지급되지 않게 주 1회로 둔다")),
    ("clear_per_day_field", dict(what="붉은 달의 기운·니플헤임 전투의 하루 완수 보상 횟수", low=2, base=3, high=5, unit="회/일",
                                 why="피로도 소모로 하루 출정이 제한된다는 전제. 공식 값 미수집")),
    ("clear_per_week_special", dict(what="스페셜 던전 주간 완수 보상 횟수(신규 반복 파밍 후보, 기본 꺼짐)", low=4, base=8, high=8,
                                    unit="회/주", why="G157 코어 부스트 특수 전투 주간 8회를 상한 근거로 씀. 입장 제한 공식 값 미수집")),
    ("min_special", dict(what="스페셜 던전 1회 소요 분", low=10, base=12, high=15, unit="분",
                         why="특수 전투 1회. 공식 소요 시간 미공개(레이드보다 짧다는 전제)")),
    ("elixir_raid115", dict(what="115레벨 레이드 1회 고급 강화의 비약 획득 확률(1개)", low=0.1, base=0.2, high=0.4, unit="확률",
                            why="G154 전리품 목록에 있음(수량·확률 미공개). 주간 미션(10회=20개, G158)보다 작은 규모")),
    ("elixir_raid110", dict(what="110레벨 레이드 1회 고급 강화의 비약 획득 확률(1개)", low=0.05, base=0.1, high=0.2, unit="확률",
                            why="G94 전리품 목록에 있음(수량·확률 미공개). 115레벨 가정의 절반")),
    ("seal_daily_qty", dict(what="일일 제한 전투 1회 용사의 인장 획득량", low=3, base=5, high=10, unit="개",
                            why="일일 획득 상한 20(G100 공식)만 공개. 하루 상한에 4회로 닿는 수량을 기준으로 둔다")),
    ("tower20_choice", dict(what="미혹의 탑 20층 선택 상자에서 고르는 품목", low="게브네의 강화석", base="AP 2000 캡슐",
                            high="AP 2000 캡슐", unit="선택",
                            why="공식 선택지(G136). 90~115 경제에 쓰이는 AP를 기준 선택으로 둔다")),
    ("mining_rolls", dict(what="붉은 달의 기운 전투 1회의 채광 횟수", low=0, base=1, high=2, unit="회",
                          why="채광 결과표(PR23)는 공식. 1회 전투에 채광을 몇 번 하는지는 미공개")),
    ("newera_select_qty", dict(what="뉴에라 재료 선택 상자 1개에서 고르는 뉴에라 재료 수량", low=1, base=1, high=3,
                               unit="개", why="일일·주간 미션 보상(G88)으로 공식 지급되지만 상자 내용 수량은 미공개. 품목명 "
                                              "'선택 상자'에 따라 필요한 재료 1종을 고른다고 보고 최소 1개를 기준으로 둔다")),
    ("start_stock", dict(what="시작 보유(시각 0)", low="없음", base="골드 300,000 · AP 500", high="골드 1,000,000 · AP 2,000",
                         unit="수량", why="90레벨 도달 캐릭터의 보유는 공개 자료가 없다. 생산이 아니라 시작 상태로 따로 보인다")),
    ("gear_soul_fail", dict(what="장비 강화 실패 결과 '영혼을 되살린 상태'의 단계 처리", low="초기화", base="초기화",
                            high="초기화", unit="규칙",
                            why="G68은 실패 결과 이름만 공개. 단계가 어떻게 되는지는 미확인 → 가장 보수적인 초기화로 둔다")),
    ("roadmap_days", dict(what="레벨 구간 도달 경과 일수(로드맵 표시용, 실행에는 쓰지 않음)", low="90·100·105·110·115 = 0·3·5·8·10일",
                          base="90·100·105·110·115 = 0·4·7·10·14일", high="90·100·105·110·115 = 0·6·10·15·21일", unit="일",
                          base_map={90: 0, 100: 4, 105: 7, 110: 10, 115: 14},
                          why="레벨 경험치·전투를 모델링하지 않는다. 기획 검토용 예상 개방 시점(가정)이며 실행은 115레벨 도달 시점에서 시작")),
])
A = {k: v["base"] for k, v in ASSUMPTIONS.items()}


def combat_base():
    """전투 미모델(재생 모드). 47차: 부족은 검증 오류가 아니라 실행 결과로 본다(validation.shortage=result)."""
    return {
        "format": "combat-base/1",
        "source": {"pack": "heroes_kr_47", "version": "47.0.0"},
        "stats": {"attack": {"name": "공격", "lines": {"none": "미모델"}},
                  "survival": {"name": "생존", "lines": {"none": "미모델"}}},
        "slots": {"weapon": {"name": "무기"}},
        "opportunity_types": {"incoming": {"name": "미모델", "side": "player"}},
        "actors": {"mercenary": {"name": "용병(전투 미모델)", "group": "start",
                                 "archetype": {"style": "재생 모드", "representative": "전투 미모델"},
                                 "resources": {}, "basis": "replay_placeholder", "start_choice": True, "unlock": []}},
        "actions": {"mercenary.none": {"name": "전투 미모델", "actor": "mercenary", "kind": "signature", "initial": True,
                                       "trigger": "incoming", "produces": [], "category": "attack", "effect": "none",
                                       "basis": "replay_placeholder"}},
        "builds": {"mercenary.b0": {"name": "전투 미모델", "actor": "mercenary", "default": True, "actives": [],
                                    "variants": [], "practical": [], "equip": {}}},
        "party": {"active_slots": 1, "companion_slots": 0, "companion_requires": [], "companion_weight": 0,
                  "note": "전투 미모델(재생 모드)"},
        "combat": {"stat_bonus_per_point": 0, "min_rate": 1.0, "max_rate": 1.0,
                   "note": "마영전 전투는 모델링하지 않는다. 콘텐츠 성공률 1(재생 모드)"},
        "observation": {"max_sessions": 30, "min_minutes": 60, "note": "1세션 = 하루. 실행 시간은 실험 조건이 정한다"},
        "calendar": {"sessions_per_day": 1, "days_per_week": 7},
        "validation": {"shortage": "result"},
        "provenance": {"legend": {"official": "마영전 공식 공개 자료(문서·표·행 근거)",
                                  "assumed": "실험 가정(공식값 아님, 근거·범위는 가정 표)",
                                  "replay_placeholder": "엔진 구조용 자리표시(전투 미모델)"},
                       "official_rules": [], "requested_structure": ["마영전 KR 라이브 90~115, 기준일 2026-12-20 KST"],
                       "unsupported": ["전투·레벨 경험치 미모델", "인챈트 실패 미모델(복원은 조건으로만 켠다)"]},
        "_profiles": {"replay": {"name": "재생(성공 고정)"}},
        "_priorities": ["official_order"],
    }


class Builder:
    def __init__(self):
        self.assumptions = ASSUMPTIONS
        self.conn = HDB.connect()
        HDB.install(self.conn)
        self.rev = HDB.load_revision(self.conn)["rev_id"]
        self.name = dict(self.q("SELECT item_id, name FROM master_items WHERE rev_id=?", self.rev))
        self.by_name = {}
        for k, v in self.name.items():
            self.by_name.setdefault(v, k)
        self.used = OrderedDict()
        self.extra_items = OrderedDict()      # DB에 없는 정규화 품목(근거 문서와 함께)
        self.T = {k: [] for k in ("info", "roadmap", "goals", "play_goals", "items", "regions", "milestones",
                                  "contents", "profiles", "rewards", "claims", "growth", "costs", "effects",
                                  "growth_systems", "growth_targets", "growth_stages", "conditions", "gear", "levels",
                                  "cohorts", "settings", "pol_types", "pol_stages", "pol_plans", "alloc", "exceptions",
                                  "invest_policies", "experiments", "exp_vars", "obs_times", "start_stock",
                                  "conversions", "conv_lines")}
        self.excluded = []        # {area, subject, status, reason, need}
        self.normalize = []       # {kind, before, after, basis}
        self.catalog = []         # 모든 대상 행: {area, key, name, status, runnable, reason, basis}
        self.used_actions = {}    # DB 성장 행동 → 원본에 넣은 단계 상태

    def q(self, sql, *a):
        return self.conn.execute(sql, a).fetchall()

    def it(self, nm, kind=None, basis=None):
        """품목 키. DB 품목이면 DB 키, 정규화로 새로 만든 품목이면 n47_ 키(근거 문서 필수)."""
        if nm in self.used:
            return self.used[nm]
        iid = self.by_name.get(nm)
        if iid is None:
            if not basis:
                raise SystemExit(f"DB에 없는 품목은 근거가 필요합니다: {nm}")
            iid = "n47_" + hashlib.sha1(nm.encode()).hexdigest()[:10]
            self.extra_items[nm] = basis
        self.used[nm] = iid
        return iid

    def excl(self, area, subject, status, reason, need=""):
        self.excluded.append({"area": area, "subject": subject, "status": status, "reason": reason, "need": need})

    # ------------------------------------------------------------ 콘텐츠
    def content(self, key, nm, kind, minutes, status, basis, purpose, unlock=None):
        self.T["contents"].append({"key": key, "order": len(self.T["contents"]) + 1, "name": nm, "kind": kind,
                                   "region": "kr", "act": 1, "success_min": minutes, "fail_min": minutes,
                                   "profile": "replay", "cycle_reset": False, "purpose": purpose,
                                   "reward_role": f"[{status}] {basis}"})
        for i, ref in enumerate(unlock or [], 1):
            self.T["conditions"].append({"owner": "contents", "owner_key": key, "field": "unlock", "seq": i,
                                         "type": "cleared", "ref": ref})

    def reward(self, rule, src, event, item, qty, basis, n=None, chance=None, extra=None):
        self.T["rewards"].append({"rule": rule, "order": len(self.T["rewards"]) + 1, "source": "content",
                                  "source_key": src, "event": event, "n": n, "item": self.it(item), "qty": qty,
                                  "classify": "support", "basis": basis, "chance": chance,
                                  "rule_extra": extra})

    def build_contents(self):
        gold = {s: (q, sid, t, r) for s, q, sid, t, r in self.q(
            "SELECT r.subject, l.qty, r.source_id, r.doc_table, r.doc_row FROM reward_rules r JOIN reward_lines l "
            "USING(rev_id, rule_id) WHERE r.rev_id=? AND r.kind='battle_gold' AND r.status='OFFICIAL'", self.rev)}
        week_token = self.it("오르나 레이드 주간 완료 표", basis="G158 주간 레이드 미션 집계(엔진용 집계 품목)")
        loot = {}
        for subj, nm, rid in self.q(
                "SELECT r.subject, i.name, r.rule_id FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
                "JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id WHERE r.rev_id=? "
                "AND r.kind='battle_loot' AND r.status='OFFICIAL'", self.rev):
            loot.setdefault(subj.split(" · ")[0], set()).add((nm, rid))
        cont = self.q("SELECT content_id, name, kind, difficulty, min_level, recommended_level, source_id "
                      "FROM master_contents WHERE rev_id=? ORDER BY rowid", self.rev)
        n115 = n110 = nsq = 0
        for cid, nm, kind, diff, minlv, rec, sid in cont:
            lv = rec or minlv
            row = {"area": "콘텐츠", "key": cid, "name": nm + (f" [{diff}]" if diff else ""), "level": lv,
                   "source": sid}
            if kind == "여신의 가호 대상 전투":
                self.catalog.append(dict(row, status="out_of_scope", runnable=False,
                                         reason="여신의 가호 적용 대상 표시(G165). 보상 원천이 아니라 보정 대상 목록",
                                         need="여신의 가호 보정의 경제 효과(지급량 변화) 공식 값"))
                continue
            if lv is not None and lv >= 120:
                self.catalog.append(dict(row, status="out_of_scope", runnable=False,
                                         reason=f"권장 {lv}레벨 — 90~115 공급에 넣지 않는다", need=""))
                continue
            key = None
            if kind == "전투" and sid == "G154":
                n115 += 1
                key = f"raid115_{n115}"
                g = gold["오르나 레이드"]
                self.content(key, nm, "boss", A["min_raid115"], "official·assumed",
                             f"골드 공식 {g[1]} 표{g[2]} 행{g[3]}(오르나 레이드 완수 골드) · 분·완수 횟수 가정",
                             "115레벨 레이드(오르나). 주간 미션 10회 집계 대상(G158)")
                lim = {"limit": {"count": A["clear_per_day_raid"], "period": "day"}}
                self.reward(f"R/{key}/gold", key, "success", "골드", g[0],
                            f"공식 {g[1]} 표{g[2]} 행{g[3]} · 하루 완수 횟수는 가정 clear_per_day_raid", extra=lim)
                self.reward(f"R/{key}/week", key, "success", "오르나 레이드 주간 완료 표", 1,
                            "공식 G158 '오르나 레이드 전투 10회 완료' 집계(완수 1회 = 1)", extra=lim)
                if any(x[0] == "고급 강화의 비약" for x in loot.get(nm, ())):
                    rid = next(x[1] for x in loot[nm] if x[0] == "고급 강화의 비약")
                    self.reward(f"R/{key}/elixir", key, "success", "고급 강화의 비약", 1,
                                f"공식 획득 목록 {rid}(G154, 수량·확률 미공개) · 확률은 가정 elixir_raid115",
                                chance=A["elixir_raid115"], extra={"limit": dict(lim["limit"], per="clear")})
                status = "partial"
            elif kind == "전투" and sid == "G94":
                n110 += 1
                key = f"raid110_{n110}"
                g = gold["아르드리 레이드"]
                self.content(key, nm, "boss", A["min_raid110"], "official·assumed",
                             f"골드 공식 {g[1]} 표{g[2]} 행{g[3]}(아르드리 레이드 완수 골드) · 분·완수 횟수 가정",
                             "110레벨 레이드(아르드리)")
                lim = {"limit": {"count": A["clear_per_day_raid"], "period": "day"}}
                self.reward(f"R/{key}/gold", key, "success", "골드", g[0],
                            f"공식 {g[1]} 표{g[2]} 행{g[3]} · 하루 완수 횟수는 가정 clear_per_day_raid", extra=lim)
                if any(x[0] == "고급 강화의 비약" for x in loot.get(nm, ())):
                    rid = next(x[1] for x in loot[nm] if x[0] == "고급 강화의 비약")
                    self.reward(f"R/{key}/elixir", key, "success", "고급 강화의 비약", 1,
                                f"공식 획득 목록 {rid}(G94, 수량·확률 미공개) · 확률은 가정 elixir_raid110",
                                chance=A["elixir_raid110"], extra={"limit": dict(lim["limit"], per="clear")})
                status = "partial"
            elif kind == "결사대":
                nsq += 1
                key = f"squad_{nsq}"
                g = gold["결사대"]
                self.content(key, f"결사대: {nm}", "endgame", A["min_squad"], "official·assumed",
                             f"골드 공식 {g[1]} 표{g[2]} 행{g[3]} · 분·주간 완수 횟수 가정",
                             f"결사대(최소 {minlv}레벨, G91). 강림의 상자류 내용물은 90~115 핵심 재료가 아님",
                             )
                self.reward(f"R/{key}/gold", key, "success", "골드", g[0],
                            f"공식 {g[1]} 표{g[2]} 행{g[3]} · 주간 완수 횟수는 가정 clear_per_week_squad",
                            extra={"limit": {"count": A["clear_per_week_squad"], "period": "week"}})
                status = "partial"
            else:
                self.catalog.append(dict(row, status="needs_input", runnable=False,
                                         reason="이 전투의 완수 골드 구분·전리품 수량이 공식 자료에 없음(G95 목록만)",
                                         need="전투 구분(기사단·스페셜 던전 등) 또는 회당 지급량"))
                continue
            self.catalog.append(dict(row, status=status, runnable=True, key=key,
                                     reason="공식 골드 + 가정(소요 분·완수 횟수·전리품 확률)", need=""))
        # 지역 전투(붉은 달의 기운: 채광 PR23), 니플헤임 — master_contents에 없는 공식 골드 구분
        g = gold["붉은 달의 기운"]
        draws = self.mining_draws()
        self.content("redmoon", "붉은 달의 기운 지역 전투(채광)", "field", A["min_redmoon"], "official·assumed",
                     f"골드 공식 {g[1]} 표{g[2]} 행{g[3]} · 채광 결과표 공식 PR23 · 분·횟수 가정",
                     "뉴에라·여명의 광석 채광(일반·히어로+ 모드). 채광 결과는 표본마다 실제로 뽑는다")
        lim = {"count": A["clear_per_day_field"], "period": "day"}
        self.reward("R/redmoon/gold", "redmoon", "success", "골드", g[0],
                    f"공식 {g[1]} 표{g[2]} 행{g[3]} · 하루 완수 횟수는 가정 clear_per_day_field", extra={"limit": lim})
        self.reward("R/redmoon/mining", "redmoon", "success", "뉴에라의 광석", 0,
                    "공식 PR23 채광 결과표 9행(정수 결과). 고정 지급 0, 결과는 확률 결과표",
                    extra={"limit": lim, "draws": draws, "rolls": A["mining_rolls"]})
        self.catalog.append({"area": "콘텐츠", "key": "redmoon", "name": "붉은 달의 기운 지역 전투(채광)", "level": None,
                             "source": "P1259·PR23", "status": "partial", "runnable": True,
                             "reason": "공식 골드·채광표 + 가정(분·횟수·채광 횟수)", "need": ""})
        g = gold["니플헤임"]
        self.content("niflheim", "니플헤임 전투", "field", A["min_short"], "official·assumed",
                     f"골드 공식 {g[1]} 표{g[2]} 행{g[3]} · 분·횟수 가정", "골드 보조 생산")
        self.reward("R/niflheim/gold", "niflheim", "success", "골드", g[0],
                    f"공식 {g[1]} 표{g[2]} 행{g[3]} · 하루 완수 횟수는 가정 clear_per_day_field",
                    extra={"limit": {"count": A["clear_per_day_field"], "period": "day"}})
        self.catalog.append({"area": "콘텐츠", "key": "niflheim", "name": "니플헤임 전투", "level": None, "source": "P1259",
                             "status": "partial", "runnable": True, "reason": "공식 골드 + 가정(분·횟수)", "need": ""})
        # 47차 조건 11(신규 반복 파밍 추가)용: 스페셜 던전 — 원본에서는 꺼 둔다(콘텐츠 활성 N 표시 행)
        g = gold["스페셜 던전"]
        self.content("special", "스페셜 던전(신규 반복 파밍 후보)", "field", A["min_special"], "official·assumed",
                     f"골드 공식 {g[1]} 표{g[2]} 행{g[3]} · 분·주간 횟수 가정 · 기본 꺼짐(조건 11에서 켬)",
                     "새 반복 파밍이 골드 경제에 주는 영향 관측용")
        self.reward("R/special/gold", "special", "success", "골드", g[0],
                    f"공식 {g[1]} 표{g[2]} 행{g[3]} · 주간 완수 횟수는 가정 clear_per_week_special",
                    extra={"limit": {"count": A["clear_per_week_special"], "period": "week"}})
        self.T["conditions"].append({"owner": "contents", "owner_key": "special", "field": "unlock", "seq": 9999,
                                     "type": "cycle", "value": 999})
        self.catalog.append({"area": "콘텐츠", "key": "special", "name": "스페셜 던전", "level": None, "source": "P1259·G157",
                             "status": "partial", "runnable": True,
                             "reason": "공식 골드 + 가정(분·주간 횟수). 기준 조건에서는 꺼짐(조건 11 신규 반복 파밍 추가)",
                             "need": ""})
        # 미혹의 탑(시즌 1회): 5층 용사의 인장 15, 20층 선택 상자
        t5 = self.q("SELECT l.qty, r.source_id, r.doc_row FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
                    "WHERE r.rev_id=? AND r.rule_id='tower:5'", self.rev)[0]
        self.content("tower5", "미혹의 탑 보통 5층", "story", A["min_short"], "official·assumed",
                     f"보상 공식 {t5[1]} 행{t5[2]}(시즌 1회) · 분 가정", "용사의 인장 → 봉인의 힘: 파편(경로 A)")
        self.reward("R/tower5", "tower5", "first_success", "용사의 인장", t5[0], f"공식 {t5[1]} 표1 행{t5[2]}")
        ch = A["tower20_choice"]
        chn = {"AP 2000 캡슐": "AP 2000 캡슐 (ID 공유 가능)", "게브네의 강화석": "게브네의 강화석"}[ch]
        self.content("tower20", "미혹의 탑 보통 20층", "story", A["min_short"], "official·assumed",
                     "보상 공식 G136 행4(선택 상자, 시즌 1회) · 선택은 가정 tower20_choice", "선택 상자에서 AP 2000 캡슐",
                     unlock=["tower5"])
        self.reward("R/tower20", "tower20", "first_success", chn, 1,
                    "공식 G136 표1 행4 '미혹의 탑 20층 선택 상자'에서 1개 선택(선택은 가정)")
        # 일일 미션: AP 50 캡슐(G88 일일 목록). 어떤 미션이 주는지 미배정 → 일부 확인
        self.content("daily_mission", "일일 미션 보상 수령", "mission", A["min_mission"], "partial",
                     "G88 일일 미션 보상 목록(미션별 배정 미공개) · 분 가정", "AP 50 캡슐(경로 F)")
        self.reward("R/daily_mission", "daily_mission", "success", "AP 50 캡슐 (증정)", 1,
                    "공식 G88 표1 행1 일일 목록(전부 완료 가정)", extra={"limit": {"count": 1, "period": "day"}})
        self.reward("R/daily_mission", "daily_mission", "success", "뉴에라 재료 선택 상자 (ID 공유 가능)", 1,
                    "공식 G88 표1 행1 일일 목록(전부 완료 가정)")
        self.content("weekly_mission", "주간 미션 보상 수령", "mission", A["min_mission"], "partial",
                     "G88 주간 미션 보상 목록(미션별 배정 미공개) · 분 가정", "뉴에라 재료 선택 상자(주 1회)")
        self.reward("R/weekly_mission", "weekly_mission", "success", "뉴에라 재료 선택 상자 (ID 공유 가능)", 1,
                    "공식 G88 표1 주간 목록(전부 완료 가정). 여정의 인장·와드네의 인장 등은 제외 목록 참고",
                    extra={"limit": {"count": 1, "period": "week"}})
        # 용사의 인장 일일 제한 전투(획득 상한 20/일 공식 G100, 회당 수량 가정)
        cap = self.q("SELECT qty FROM limit_rules WHERE rev_id=? AND limit_id='daily_battle:용사의 인장'", self.rev)
        cap = cap[0][0] if cap else 20
        per = A["seal_daily_qty"]
        self.content("seal_battle", "용사의 인장 일일 제한 전투", "mission", A["min_short"], "official·assumed",
                     f"일일 획득 상한 {cap} 공식 G100 · 회당 수량 가정 seal_daily_qty", "용사의 인장(경로 A)")
        self.reward("R/seal_battle", "seal_battle", "success", "용사의 인장", per,
                    f"회당 {per}(가정) · 하루 {cap}개 상한(공식 G100) → 하루 {cap // per}회",
                    extra={"limit": {"count": max(1, cap // per), "period": "day"}})
        # 전문기술 보너스 전투: 철광석 1(P1266 공식 고정 지급). 경로 B
        pb = self.q("SELECT r.subject, l.qty, r.doc_row FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
                    "JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id WHERE r.rev_id=? AND "
                    "r.kind='profession_bonus' AND i.name='철광석' AND r.status='OFFICIAL' ORDER BY r.doc_row LIMIT 1",
                    self.rev)[0]
        self.content("prof_ore", f"전문기술 보너스 전투({pb[0]})", "field", A["min_short"], "official·assumed",
                     f"철광석 {pb[1]} 공식 P1266 표1 행{pb[2]} · 분·횟수 가정", "철광석 → 옛 장인의 인장 → 여명(경로 B)")
        self.reward("R/prof_ore", "prof_ore", "success", "철광석", pb[1], f"공식 P1266 표1 행{pb[2]}",
                    extra={"limit": {"count": 1, "period": "day"}})
        return week_token

    def mining_draws(self):
        rows = self.q("SELECT line_no, pct, item_id, qty FROM outcome_lines WHERE rev_id=? AND "
                      "outcome_id='mining:PR23' ORDER BY line_no, item_id", self.rev)
        by = OrderedDict()
        for no, p, iid, qty in rows:
            d = by.setdefault(no, {"p": round(float(p) / 100, 6), "grant": {}})
            if qty:
                nm = self.name[iid]
                d["grant"][self.it(nm)] = qty
        out = list(by.values())
        tot = sum(d["p"] for d in out)
        # 공개 확률은 반올림 표기(합 100.00%). 엔진은 합이 1 이하면 남는 확률을 「결과 없음」으로 본다
        assert tot <= 1 + 1e-9, tot
        return out

    # ------------------------------------------------------------ 변환(교환·분해·개봉·구매)
    def conv(self, key, nm, kind, trigger, ins, outs=(), draws=(), limit=None, status="official", basis=""):
        self.T["conversions"].append({"key": key, "order": len(self.T["conversions"]) + 1, "name": nm, "kind": kind,
                                      "trigger": trigger, "limit_count": limit[0] if limit else None,
                                      "limit_period": limit[1] if limit else None, "status": status, "basis": basis})
        for item, q in ins:
            self.T["conv_lines"].append({"conv": key, "side": "in", "item": self.it(item), "qty": q, "basis": basis})
        for item, q in outs:
            self.T["conv_lines"].append({"conv": key, "side": "out", "item": self.it(item), "qty": q, "basis": basis})
        for item, q, p, b in draws:
            self.T["conv_lines"].append({"conv": key, "side": "draw", "item": self.it(item), "qty": q, "chance": p,
                                         "basis": b})

    def build_conversions(self, week_token):
        sh = self.q("SELECT s.price, s.qty_per_purchase, s.limit_qty, s.limit_period, s.doc_row FROM master_seals_shops s "
                    "JOIN master_items i ON i.rev_id=s.rev_id AND i.item_id=s.item_id WHERE s.rev_id=? AND "
                    "s.shop='용사의 인장 교환상점' AND i.name='봉인의 힘: 파편' AND s.status='OFFICIAL'", self.rev)[0]
        self.conv("shop_shard", "용사의 인장 교환: 봉인의 힘: 파편", "exchange", "need", [("용사의 인장", sh[0])],
                  [("봉인의 힘: 파편", sh[1])], limit=(sh[2], sh[3]), basis=f"공식 G100 표1 행{sh[4]}")
        d = self.q("SELECT c.input_qty, c.output_qty, c.doc_row FROM conversions c JOIN master_items a ON "
                   "a.rev_id=c.rev_id AND a.item_id=c.input_item_id WHERE c.rev_id=? AND c.kind='dismantle_to_seal' "
                   "AND a.name='철광석'", self.rev)[0]
        self.conv("dis_ore", "철광석 분해 → 옛 장인의 인장", "dismantle", "need", [("철광석", d[0])],
                  [("옛 장인의 인장", d[1])], basis=f"공식 P1265 표1 행{d[2]}")
        for nm in ("여명의 광석", "여명의 가죽", "여명의 옷감"):
            s = self.q("SELECT s.price, s.qty_per_purchase, s.doc_row FROM master_seals_shops s JOIN master_items i ON "
                       "i.rev_id=s.rev_id AND i.item_id=s.item_id WHERE s.rev_id=? AND s.shop='옛 장인의 인장 상점' AND "
                       "i.name=? AND s.status='OFFICIAL'", self.rev, nm)[0]
            self.conv("old_seal_" + {"여명의 광석": "ore", "여명의 가죽": "leather", "여명의 옷감": "cloth"}[nm],
                      f"옛 장인의 인장 상점: {nm}", "exchange", "need", [("옛 장인의 인장", s[0])], [(nm, s[1])],
                      basis=f"공식 P1265 표 행{s[2]}")
        wr = self.q("SELECT l.qty, i.name, r.doc_row FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) "
                    "JOIN master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id WHERE r.rev_id=? AND "
                    "r.kind='weekly_raid_choice' AND r.subject='오르나 레이드 전투 10회 완료'", self.rev)[0]
        self.conv("orna_weekly", "주간 레이드 미션(오르나 10회) 보상 선택", "exchange", "always",
                  [("오르나 레이드 주간 완료 표", 10)], [(wr[1], wr[0])], limit=(1, "week"),
                  basis=f"공식 G158 표1 행{wr[2]}(7종 중 1종 선택 — 이 원본은 오르나 선택)")
        self.conv("open_elixir_box", "고급 강화의 비약 10개 묶음 상자 개봉", "open", "need", [(wr[1], 1)],
                  [("고급 강화의 비약", 10)], status="partial",
                  basis="품목명 '10개 묶음'(G158). 지급 시각과 개봉 시각을 나눈다(필요할 때 개봉)")
        # 칠흑빛 비밀의 상자 1~3: 골드 구매(하루 1개씩, G87) → 개봉(G87 고정 + PR22 확률표)
        for n, table_no in ((1, 1), (2, 2), (3, 3)):
            box = f"칠흑빛 비밀의 상자{n}"
            b = self.q("SELECT s.price, s.limit_qty, s.limit_period, s.doc_row FROM master_seals_shops s JOIN "
                       "master_items i ON i.rev_id=s.rev_id AND i.item_id=s.item_id WHERE s.rev_id=? AND "
                       "s.shop='반가운 인사 상점' AND i.name=? AND s.status='OFFICIAL'", self.rev, box)[0]
            self.conv(f"buy_box{n}", f"반가운 인사 상점: {box} 구매", "buy", "need", [("골드", b[0])], [(box, 1)],
                      limit=(b[1], b[2]), basis=f"공식 G87 표2 행{b[3]}")
            fixed = self.q("SELECT i.name, l.qty FROM reward_rules r JOIN reward_lines l USING(rev_id, rule_id) JOIN "
                           "master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id WHERE r.rev_id=? AND "
                           "r.rule_id=?", self.rev, f"box_shop:G87:2:{n + 1}:0:open")
            draws, other = [], 0.0
            for keys, pct in self.q("SELECT keys_json, pct FROM prob_lines WHERE rev_id=? AND source_id='PR22' AND "
                                    "table_no=? AND kind='probability'", self.rev, table_no):
                kj = json.loads(keys)
                nm, cnt = kj.get("아이템 이름"), int(kj.get("개수") or 1)
                p = float(pct) / 100
                if nm in CORE or nm in ("AP 50 캡슐 (증정)", "용사의 인장"):
                    draws.append((nm, cnt, round(p, 8), f"공식 PR22 표{table_no}"))
                else:
                    other += p
            self.conv(f"open_box{n}", f"{box} 개봉", "open", "always", [(box, 1)],
                      [(x[0], x[1]) for x in fixed], draws, status="partial",
                      basis=f"고정 구성 G87 표2 행{b[3]} + 확률표 PR22 표{table_no}(90~115 경제 밖 품목 {other * 100:.2f}%는 "
                            "기록하지 않는 결과). G87·PR22 동시 적용은 교차 확인 필요")
            self.normalize.append({"kind": "확률표 교차 확인", "before": f"G87 {box}: AP 30 캡슐·티켓 고정",
                                   "after": f"G87 고정 + PR22 표{table_no} 1회 뽑기",
                                   "basis": "두 공식 문서가 서로 다른 내용을 보여 둘 다 적용(일부 확인)"})
        # AP 캡슐 → AP (지급 단위 정규화)
        for nm, amt, src in (("AP 30 캡슐 (증정)", 30, "G87"), ("AP 50 캡슐 (증정)", 50, "G88·PR22"),
                             ("AP 2000 캡슐 (ID 공유 가능)", 2000, "G136")):
            self.conv("open_" + hashlib.sha1(nm.encode()).hexdigest()[:6], f"{nm} 사용 → AP {amt}", "open", "always",
                      [(nm, 1)], [("AP", amt)], status="official", basis=f"품목명 표기 AP {amt}({src})")
            self.normalize.append({"kind": "지급 단위", "before": nm, "after": f"AP {amt}",
                                   "basis": "캡슐은 사용 시 AP로 바뀐다(품목명 표기)"})
        self.normalize.append({"kind": "지급 단위", "before": "5,000 AP(G168 품목 칸)", "after": "AP 5,000",
                               "basis": "보상 칸의 '5,000 AP'는 수량 5,000의 AP. 영웅의 길 시즌3(120레벨)이라 90~115 공급에서 제외"})
        self.excl("보상", "영웅의 길 시즌3 완료(120레벨)", "out_of_scope", "120레벨 보상 — 90~115 공급에 넣지 않음")
        self.excl("교환", "칠흑빛 여행자 티켓 50 → 칠흑빛 여행자의 비밀 상자", "out_of_scope",
                  "PR22 표4 내용물에 90~115 핵심 재료가 없음(티켓은 개봉 결과로 쌓인다)")
        q = A["newera_select_qty"]
        for nm, tag in (("뉴에라의 가죽", "leather"), ("뉴에라의 광석", "ore"), ("뉴에라의 옷감", "cloth")):
            self.conv(f"newera_select_{tag}", f"뉴에라 재료 선택 상자 → {nm}", "open", "need",
                      [("뉴에라 재료 선택 상자 (ID 공유 가능)", 1)], [(nm, q)], status="assumed",
                      basis="선택 상자(G88 일일·주간 미션) · 고르는 재료·수량은 가정 newera_select_qty(필요한 재료를 고른다)")
        self.excl("보상", "기간 미션 월간(뉴에라 재료 선택 상자 2)", "needs_input",
                  "달력 한도 '매월'을 엔진이 아직 다루지 않음(매일·매주만)", "월 단위 한도")
        self.excl("보상", "기간 미션 주간·월간(여정의 인장·와드네의 인장)", "needs_input",
                  "여정의 인장 → 뉴에라 재료 상자(P1254) 내용물·와드네의 인장 사용처가 120레벨 이상 중심",
                  "뉴에라 재료 상자 내용물·확률")
        self.excl("보상", "영웅의 도약(E67) 임무 보상", "out_of_scope",
                  "이벤트 기간 한정·임무 진행 조건(장비 보유 등) 미모델. 공식 수량은 DB에 있음")
        self.excl("교환", "오르나의 인장 2 → 고급 강화의 비약 1(P1179)", "needs_input",
                  "오르나의 인장 획득량이 공식 자료에 없음", "오르나 레이드 1회 오르나의 인장 수량")

    # ------------------------------------------------------------ 성장(강화·복원)
    def stone_of(self, lv):
        """강화석(장비 레벨별) 정규화(G65 강화 재료 가이드): 100 이하 낙원의 강화석, 115 이하 뉴에라의 강화석."""
        if lv <= 100:
            return self.it("낙원의 강화석", basis="G65 표2 행2 '착용 레벨 100이하 무기 및 장비' 강화석")
        return self.it("뉴에라의 강화석")

    def build_growth(self):
        T = self.T
        systems = []
        cost_rows = {}
        for aid, nm, q, src, dt, dr in self.q(
                "SELECT l.action_id, i.name, l.qty, l.source_id, l.doc_table, l.doc_row FROM cost_lines l JOIN "
                "master_items i ON i.rev_id=l.rev_id AND i.item_id=l.item_id WHERE l.rev_id=? AND l.status='OFFICIAL' "
                "ORDER BY l.action_id, l.doc_col", self.rev):
            cost_rows.setdefault(aid, []).append((nm, q, src, dt, dr))
        acts = self.q("SELECT action_id, kind, family, band, equipment_level, stage_from, stage_to, fail_result, source_id "
                      "FROM growth_actions WHERE rev_id=? AND in_window=1", self.rev)
        acts = {a[0]: a for a in acts}
        rate = {}
        for fam, band, sf, pct in self.q("SELECT family, band, stage_from, success_rate_pct FROM master_enhance_curves "
                                         "WHERE rev_id=? AND status='OFFICIAL'", self.rev):
            rate[(fam, band, sf)] = float(pct) / 100
        order = 0
        fail_map = {None: "keep", "단계 하락": "down", "초기화": "reset", "영혼을 되살린 상태": "reset"}

        def system(key, nm, enabled, desc):
            nonlocal order
            order += 1
            T["growth_systems"].append({"key": key, "order": order, "name": nm, "cls": "enhance", "scope": "character",
                                        "enabled": enabled, "inv_order": order, "carry": "keep", "effects_on": False,
                                        "desc": desc})
            systems.append(key)

        def stage_rows(tk, tname, steps):
            """steps = [(stage_to, action_id, rate, fail, costs, status, note)]"""
            T["growth_targets"].append({"key": tk, "order": len(T["growth_targets"]) + 1, "system": self._sys_of[tk], "name": tname, "slot": tname, "start": 0,
                                        "max": len(steps), "equip": "대표 장비 1개", "swap": "실패 결과는 단계 행"})
            for j, (st, aid, r, fail, costs, status, note) in enumerate(steps, 1):
                self.used_actions[aid] = status
                T["growth_stages"].append({"target": tk, "stage": st, "order": j, "label": f"+{st}", "minutes": 0,
                                           "rate": None if r >= 1 else r, "fail": fail if r < 1 else None,
                                           "status": status, "note": note})
                for k, (iid, q) in enumerate(costs):
                    T["costs"].append({"growth": tk, "stage": st, "order": 100 * j + k, "item": iid, "qty": q})

        self._sys_of = {}
        # 액세서리: 레벨별 시스템·대상 1개(+0→+20). G70 비용, N7527 확률, 실패 시 단계 유지
        for lv in ACC_LEVELS:
            sk, tk = f"acc{lv}", f"acc{lv}_t"
            system(sk, f"{lv}레벨 액세서리 강화", lv == BASE_LEVEL,
                   "공식 비용 G70 · 확률 N7527(레벨 구간) · 실패 시 단계 유지(G70). 대표 장비 1개")
            self._sys_of[tk] = sk
            steps = []
            for sf in range(0, 20):
                aid = f"acc:{lv}:{sf}"
                if aid not in acts or aid not in cost_rows:
                    self.excl("성장", f"{lv}레벨 액세서리 +{sf}→+{sf + 1}", "needs_input", "비용 행 없음", "공식 비용")
                    break
                band = f"{lv}레벨"
                r = rate.get(("accessory", band, sf))
                if r is None:
                    self.excl("성장", f"{lv}레벨 액세서리 +{sf}→+{sf + 1}", "needs_input", "확률 행 없음", "공식 확률")
                    break
                costs = [(self.it(nm), q) for nm, q, *_ in cost_rows[aid] if q]
                src = cost_rows[aid][0][2]
                steps.append((sf + 1, aid, r, "keep", costs, "official",
                              f"공식 {src} 비용 · 확률 {r * 100:g}% · 실패 시 유지"))
            stage_rows(tk, f"{lv}레벨 액세서리", steps)
        # 무기·방어구: 레벨 구간별 시스템(G68 비용, 90레벨 이상 확률 곡선, 실패 결과 G68)
        for fam, fnm in (("weapon", "무기"), ("armor", "방어구")):
            for lv in GEAR_LEVELS:
                sk, tk = f"{fam}{lv}", f"{fam}{lv}_t"
                system(sk, f"{lv}레벨 {fnm} 강화", lv == BASE_LEVEL,
                       "공식 비용 G68 · 확률 '90레벨 이상' 곡선 · 실패 결과 G68(유지·하락·초기화). 대표 장비 1개")
                self._sys_of[tk] = sk
                steps = []
                for sf in range(0, 15):
                    aid = f"gear:{fam}:{lv}:{sf}"
                    a = acts.get(aid)
                    if a is None or aid not in cost_rows:
                        self.excl("성장", f"{lv}레벨 {fnm} +{sf}", "needs_input", "비용 행 없음", "공식 비용")
                        break
                    r = rate[(fam, "90레벨 이상", sf)]
                    costs = []
                    for nm, q, *_ in cost_rows[aid]:
                        if not q:
                            continue
                        iid = self.stone_of(lv) if nm == "강화석(장비 레벨별)" else self.it(nm)
                        costs.append((iid, q))
                    fr = a[7]
                    status = "assumed" if fr == "영혼을 되살린 상태" and r < 1 else "official"
                    note = f"공식 G68 비용 · 확률 {r * 100:g}% · 실패: {fr or '단계 유지'}"
                    if status == "assumed":
                        note += " → 가정 gear_soul_fail(초기화)"
                    steps.append((sf + 1, aid, r, fail_map[fr], costs, status, note))
                stage_rows(tk, f"{lv}레벨 {fnm}", steps)
                if lv <= 100:
                    self.normalize.append({"kind": "강화석 레벨별", "before": f"G68 {lv}레벨 구간 '강화석'",
                                           "after": "낙원의 강화석", "basis": "G65 표2 행2(착용 레벨 100이하)"})
                else:
                    self.normalize.append({"kind": "강화석 레벨별", "before": f"G68 {lv}레벨 구간 '강화석'",
                                           "after": "뉴에라의 강화석", "basis": "G65 표2 행3(착용 레벨 115이하)"})
        # 인챈트 복원: 레벨별 시스템(기본 꺼짐 — 인챈트 실패 미모델). 복원 1회 = 대상 1단계
        for lv in RESTORE_LEVELS:
            sk = f"restore{lv}"
            system(sk, f"{lv}레벨 장비 인챈트 복원", False,
                   "공식 AP 비용 · 인챈트 실패를 모델링하지 않아 기본 꺼짐(조건으로 켜면 복원 1회씩 AP를 쓴다)")
            for st in range(10, 21):
                aid = f"restore:{lv}:{st}"
                if aid not in acts:
                    continue
                rows = [(nm, q) for nm, q, *_ in cost_rows.get(aid, []) if q]
                if not rows:
                    self.excl("성장", f"{lv}레벨 +{st} 장비 인챈트 복원", "needs_input", "AP 비용 행 없음(공식 표 빈칸)",
                              "복원 비용")
                    continue
                tk = f"restore{lv}_{st}"
                self._sys_of[tk] = sk
                stage_rows(tk, f"{lv}레벨 +{st} 인챈트 복원", [(1, aid, 1.0, None, [(self.it(nm), q) for nm, q in rows],
                                                              "official", f"공식 {cost_rows[aid][0][2]} AP 비용")])
        return systems

    # ------------------------------------------------------------ 품목·초기 보유·로드맵·조건
    def build_items(self):
        roles = {"골드": "공용 재화", "AP": "공용 재화(액세서리 강화·인챈트 복원)",
                 "오르나 레이드 주간 완료 표": "엔진 집계 품목(주간 미션 10회 집계, 다음 주로 넘어가도 주 1회만 쓴다)"}
        out = []
        for k, (nm, iid) in enumerate(self.used.items(), 1):
            cls = "currency" if nm in ("골드", "AP") else "material"
            out.append({"key": iid, "order": k, "name": nm, "cls": cls, "unit": "개",
                        "origin": None if cls == "currency" else "kr",
                        "role": roles.get(nm) or ("핵심 재료" if nm in CORE else "경로 중간 재료"),
                        "spendable": True, "scope": "character"})
        self.T["items"] = out

    def build_stock(self):
        for nm, q in (("골드", 300000), ("AP", 500)):
            self.T["start_stock"].append({"item": self.it(nm), "qty": q, "status": "assumed",
                                          "basis": "가정 start_stock(기준). 90레벨 도달 시 보유 공개 자료 없음"})

    def build_roadmap(self):
        T = self.T
        T["regions"] = [{"key": "kr", "order": 1, "name": "마영전 KR"}]
        T["profiles"] = [{"key": "replay", "order": 1, "name": "재생(성공 고정)", "interrupt": 0, "rate:replay": 1,
                          "opp:incoming": 0}]
        T["cohorts"] = [{"key": k, "order": i, "label": lab, "profile": "replay", "session": m}
                        for i, (k, lab, m) in enumerate((("light_60", "가벼운 이용(하루 60분)", 60),
                                                         ("base_120", "보통 이용(하루 120분)", 120),
                                                         ("heavy_240", "많이 이용(하루 240분)", 240)), 1)]
        stages = (("S1", "115레벨 장비 강화 시작", "115레벨 무기·방어구·액세서리 대표 1개씩 +0에서 시작",
                   "골드·강화의 비약·강화석·AP 소비가 어디서 막히는가"),
                  ("S2", "주간 루틴 안정", "오르나 레이드·결사대·채광·상자 구매를 매일·매주 반복",
                   "주간 상자(고급 강화의 비약)와 하루 한도가 성장 속도를 얼마나 정하는가"),
                  ("S3", "고강화 구간", "확률이 낮은 단계(무기·방어구 +8 이상, 액세서리 +10 이상)",
                   "실패 결과(하락·초기화)와 재료 소모량"))
        for i, (k, nm, intent, obs) in enumerate(stages, 1):
            T["roadmap"].append({"key": k, "order": i, "cycle": 1, "level": "115", "name": nm, "act": 1, "region": "kr",
                                 "minutes": None, "event": None, "intent": intent, "observe": obs,
                                 "choice": "실험 조건으로 비교"})
        T["milestones"] = [{"key": "M1", "order": 1, "name": "미혹의 탑 보통 5층 완료", "region": "kr"}]
        T["conditions"] += [
            {"owner": "milestones", "owner_key": "M1", "field": "when", "seq": 1, "type": "cleared", "ref": "tower5"},
            {"owner": "campaign", "owner_key": "campaign", "field": "complete_when", "seq": 1, "type": "cleared",
             "ref": "tower5"}]
        goals = [("G1", "S1", "115레벨 액세서리 +10", "acc115_t@10"), ("G2", "S1", "115레벨 무기 +7", "weapon115_t@7"),
                 ("G3", "S3", "115레벨 방어구 +7", "armor115_t@7"), ("G4", "S3", "115레벨 액세서리 +15", "acc115_t@15")]
        for i, (k, st, nm, ref) in enumerate(goals, 1):
            T["goals"].append({"key": k, "order": i, "stage": st, "label": k, "name": nm, "scope": "character",
                               "axis": "equipment", "need": "optional", "population": "all",
                               "target_kind": "conditions", "purpose": "성장 진행 시점 관측(자동 조정 없음)",
                               "deadline_unit": "play_minutes", "deadline": 120 * 90})
            T["conditions"].append({"owner": "goals", "owner_key": k, "field": "target", "seq": 1, "type": "invested",
                                    "ref": ref})
        T["play_goals"] = json.loads(json.dumps(T["goals"]))
        T["conditions"] += [dict(c, owner="play_goals") for c in T["conditions"] if c["owner"] == "goals"]
        T["obs_times"] = [{"minutes": m, "label": f"{m // 120}일(120분 기준)"} for m in (840, 3600, 10800)]
        T["invest_policies"] = [{"key": "existing", "order": 1, "name": "열린 강화를 바로 시도", "farming": "include_new",
                                 "timing": "immediate", "desc": "결제할 수 있으면 바로 강화(확률 단계는 실패해도 다시 시도)"}]

    def build_experiments(self):
        """지시서 47차 기본 조건 18개 + 보조 조건. 각 조건은 기준 원본에서 독립 파생(누적하지 않는다).
        정수·반올림: 지급·비용 배율은 행마다 정수 반올림(0.5 올림), 확률은 0~1로 자른다. 자동 순위는 만들지 않는다."""
        T = self.T
        gold, ap = self.it("골드"), self.it("AP")
        mats = []
        for r in T["rewards"]:
            nm = self.name.get(r["item"]) or next((k for k, v in self.used.items() if v == r["item"]), "")
            if r["item"] not in mats and r.get("qty") and any(w in nm for w in ("강화", "파편", "여명", "뉴에라", "인장", "철광석",
                                                                              "선택 상자")):
                mats.append(r["item"])
        golds = [r for r in T["rewards"] if r["item"] == gold]
        conds = [
            ("C01", "01 기준", "가정 기준값 · 보통 이용(하루 120분) · 30일 · 115레벨 무기·방어구·액세서리 +0 시작", []),
            ("C02", "02 초기 재고 없음", "시각 0 보유 골드·AP를 0으로(기준 300,000 / 500, 가정)",
             [("초기 보유", gold, None, None, 0), ("초기 보유", ap, None, None, 0)]),
            ("C03", "03 보급 장비 지원", "115레벨 무기·방어구를 +12에서 시작(공식 가이드 보급 장비 115레벨 +12, 2025-12-18 · "
                                       "2026 적용성은 가정). 실패 초기화는 시작 단계(+12)로 되돌린다(가정)",
             [("시작 단계", "weapon115_t", None, None, 12), ("시작 단계", "armor115_t", None, None, 12)]),
            ("C04", "04 성장 이벤트", "성장 이벤트 기간(가정): 레이드·결사대·지역 전투 완수 골드 1.5배. 공지(N10958 「성장 레이드 "
                                    "이벤트」)는 있으나 수치 미수집 — 공식 값 아님",
             [("지급 배율", gold, None, None, 1.5)]),
            ("C05", "05 골드 지급 +20%", f"콘텐츠 골드 지급 {len(golds)}행 × 1.2(정수 반올림)", [("지급 배율", gold, None, None, 1.2)]),
            ("C06", "06 골드 지급 −20%", f"콘텐츠 골드 지급 {len(golds)}행 × 0.8(정수 반올림)", [("지급 배율", gold, None, None, 0.8)]),
            ("C07", "07 강화 재료 지급 +20%", "콘텐츠가 직접 주는 강화 재료(인장·철광석·선택 상자 등) 수량 × 1.2(정수 반올림, "
                                           "1 × 1.2 = 1이라 바뀌지 않는 행이 있음)",
             [("지급 배율", it, None, None, 1.2) for it in mats]),
            ("C08", "08 강화 재료 지급 −20%", "콘텐츠가 직접 주는 강화 재료 수량 × 0.8(정수 반올림, 1 × 0.8 = 1)",
             [("지급 배율", it, None, None, 0.8) for it in mats]),
            ("C09", "09 강화 골드 비용 +20%", "모든 강화 단계의 골드 비용 × 1.2(정수 반올림)",
             [("재화 비용 배율", "all", gold, None, 1.2)]),
            ("C10", "10 강화 재료 비용 +20%", "모든 강화 단계의 재료 비용 × 1.2(정수 반올림: 1개 → 1개, 5개 → 6개)",
             [("재료 비용 배율", "all", None, None, 1.2)]),
            ("C11", "11 신규 반복 파밍 추가", "스페셜 던전(골드 공식 73,300, 주 8회 가정)을 켠다",
             [("콘텐츠 활성", "special", None, None, "Y")]),
            ("C12", "12 기존 반복 파밍 제거", "붉은 달의 기운 지역 전투(골드·채광)를 끈다",
             [("콘텐츠 활성", "redmoon", None, None, "N")]),
            ("C13", "13 주간 보상 횟수 변경", "주간 레이드 보상(오르나 고급 강화의 비약 상자 2개) 주 1회 → 2회(가정 비교)",
             [("변환 한도", "orna_weekly", None, None, 2)]),
            ("C14", "14 장비 우선", "투자 순서: 무기 → 방어구 → 액세서리",
             [("투자 순서", None, None, None, "weapon115,armor115,acc115")]),
            ("C15", "15 액세서리 우선", "투자 순서: 액세서리 → 무기 → 방어구",
             [("투자 순서", None, None, None, "acc115,weapon115,armor115")]),
            ("C16", "16 짧은 플레이", "하루 60분(가벼운 이용)", [("플레이어 유형", None, None, None, "light_60")]),
            ("C17", "17 긴 플레이", "하루 240분(많이 이용)", [("플레이어 유형", None, None, None, "heavy_240")]),
            ("C18", "18 확률형 재료 획득량 변화", "붉은 달의 기운 채광 횟수 전투 1회당 1 → 2(결과는 표본마다 실제로 뽑음)",
             [("확률 결과 횟수", "R/redmoon/mining", None, None, 2)]),
            # 보조 조건(공식 검산·가정 폭·기간·경로 끄기)
            ("C19", "공식 확인값만", "가정으로 채운 전리품 확률(고급 강화의 비약)을 0으로", self._zero_assumed()),
            ("C20", "가정 낮음", "소요 분·완수 횟수·전리품 확률을 가정 표의 낮음 값으로", self._level_vars("low")),
            ("C21", "가정 높음", "소요 분·완수 횟수·전리품 확률을 가정 표의 높음 값으로", self._level_vars("high")),
            ("C22", "1일", "달력 1일", [("플레이 일수", None, None, None, 1)]),
            ("C23", "7일", "달력 7일", [("플레이 일수", None, None, None, 7)]),
            ("C24", "90일", "달력 90일", [("플레이 일수", None, None, None, 90)]),
            ("C25", "칠흑빛 상자 구매 안 함", "상자 구매 경로를 끈다",
             [("변환 실행 시점", f"buy_box{n}", None, None, "사용 안 함") for n in (1, 2, 3)]),
            ("C26", "철광석 분해 경로 끔", "철광석 → 옛 장인의 인장 분해를 끈다",
             [("변환 실행 시점", "dis_ore", None, None, "사용 안 함")]),
            ("C27", "105레벨 장비 기준", "115레벨 강화를 끄고 105레벨 무기·방어구·액세서리를 켠다(115 목표는 적용 범위 외)",
             [("성장 시스템 활성", k, None, None, v) for k, v in
              (("acc115", "N"), ("weapon115", "N"), ("armor115", "N"), ("acc105", "Y"), ("weapon105", "Y"),
               ("armor105", "Y"))]),
            ("C28", "인챈트 복원 사용", "115레벨 장비 인챈트 복원을 켠다(AP 소비)",
             [("성장 시스템 활성", "restore115", None, None, "Y")]),
        ]
        for i, (k, nm, desc, vs) in enumerate(conds, 1):
            T["experiments"].append({"key": k, "order": i, "set": "47 기본" if i <= 18 else "47 보조", "name": nm,
                                     "desc": desc, "prod": None, "cons": None, "growth": "source"})
            for j, (var, tgt, item, st, val) in enumerate(vs, 1):
                T["exp_vars"].append({"exp": k, "seq": j, "var": var, "target": tgt, "item": item, "stage": st,
                                      "value": val})

    def _zero_assumed(self):
        return [("지급 확률", r["rule"], None, None, 0) for r in self.T["rewards"]
                if r.get("chance") is not None and "가정" in (r.get("basis") or "")]

    def _level_vars(self, lv):
        vs = []
        a = {k: v[lv] for k, v in ASSUMPTIONS.items()}
        for c in self.T["contents"]:
            k = c["key"]
            m = {"raid115": "min_raid115", "raid110": "min_raid110", "squad": "min_squad", "redmoon": "min_redmoon",
                 "daily": "min_mission"}.get(k.split("_")[0], "min_short")
            if a[m] != c["success_min"]:
                vs.append(("콘텐츠 소요 분", k, None, None, a[m]))
        for r in self.T["rewards"]:
            if r.get("chance") is not None and "elixir_raid115" in (r.get("basis") or ""):
                vs.append(("지급 확률", r["rule"], None, None, a["elixir_raid115"]))
            elif r.get("chance") is not None and "elixir_raid110" in (r.get("basis") or ""):
                vs.append(("지급 확률", r["rule"], None, None, a["elixir_raid110"]))
        if a["mining_rolls"] != A["mining_rolls"] and a["mining_rolls"] > 0:
            vs.append(("확률 결과 횟수", "R/redmoon/mining", None, None, a["mining_rolls"]))
        return vs

    def build_info(self, combat):
        T = self.T
        info = [("format", "roadmap-workbook/1"), ("game", "heroes_kr"), ("title", "마영전 KR 90~115 경제 실험 원본(47차)"),
                ("version", "47.0"), ("schema", "growth-pack/3"),
                ("notice", "마비노기 영웅전 KR 라이브 공개 자료(기준일 2026-12-20) 기반. 공식 값과 실험 가정을 행마다 "
                           "「자료 상태」로 구분한다. 가정은 가정 표(근거·낮음/기준/높음). 전투 미모델(재생 모드)"),
                ("combat_base", "packs/workbook/combat_heroes_kr_47.json"), ("combat_sha", None),
                ("parent_version", "46.0"), ("owner", None), ("reason", "47차 실무용 경제 데이터"),
                ("active_compare", None), ("policy_id", "heroes_kr_47"), ("policy_version", "1"),
                ("policy_status", "draft")]
        T["info"] = [{"field": f, "value": v} for f, v in info]
        T["settings"] = [
            {"field": "campaign", "value": {"max_cycles": 1, "carry": "해당 없음", "reset": "해당 없음", "exchange": [],
                                            "note": "단일 기간(달력 일수 실험)"}},
            {"field": "reward_plans", "value": {"A": {"name": "공식 + 가정", "note": "마영전 공식 자료 + 실험 가정"}}},
            {"field": "policies.choice", "value": {"type": "goal_directed", "item_weight": 1000, "story_min_rate": 0,
                                                   "skip_exhausted": True}},
            {"field": "policies.investment_timing", "value": {"immediate": "즉시"}},
            {"field": "policies.actor_plans", "value": {"replay": {"default": {"control": "mercenary", "companions": [],
                                                                               "note": "전투 미모델"}}}},
            {"field": "policies.defaults", "value": {"plan": "A", "priority": "official_order", "timing": "immediate",
                                                     "claims": True, "options": {"limits": True, "chance": True,
                                                                                 "inventory_cap": False,
                                                                                 "exchange": False},
                                                     "actor_plan": "replay", "evaluation_actor": "mercenary",
                                                     "max_cycles": 1, "auto_next_cycle": False,
                                                     "settle": "fixed_point", "needs_rule": "reachable"}},
            {"field": "policies.groups", "value": {}},
            {"field": "investment_priority.names", "value": ["official_order"]},
            {"field": "profiles.replay", "value": {"name": "재생", "timing": 1}},
            {"field": "econ.run", "value": {"minutes": 3600, "days": 30, "samples": 8, "seed": 4701,
                                            "cohorts": ["base_120"], "orders": ["gear_first"], "bins": 30}},
        ]


def build():
    b = Builder()
    week = b.build_contents()
    b.build_conversions(week)
    b.build_growth()
    b.build_stock()
    b.build_roadmap()
    b.build_items()
    b.build_experiments()
    combat = combat_base()
    b.build_info(combat)
    return b, combat


def achieved(data, combat):
    """기준 조건(01)을 원본 실행 설정(표본·시드) 그대로 실행해 대상·단계별 첫 도달 시각(표본 중앙값)과 도달 비율."""
    from growthsim import econ as E, wbrun
    from growthsim.workbook import source_tables
    T = source_tables(data, combat)
    eco = compile_book(data, combat)
    run = E.run_config(eco.get("economy"))
    base = E.list_conditions(eco["economy"])[0]
    pack, r, errs, _ = E.build(T, combat, base, run)
    if errs:
        raise SystemExit(f"기준 조건 오류: {errs[:2]}")
    tg = E._new_targets(pack)
    names = {k: d["name"] for k, d in tg.items()}
    first = {}
    n = r["samples"]
    for i in range(n):
        rec = wbrun.run_sample(pack, r["cohorts"][0], r["orders"][0], r["seed"], i)
        hist = E._hist(rec, pack, tg)
        for tk, ev in hist.items():
            best, seen = 0, {}
            for (t, _c, kind, _a, s) in ev:
                if kind == 1 and s > best:
                    for x in range(best + 1, s + 1):
                        seen.setdefault(x, t)
                    best = s
            for s, t in seen.items():
                first.setdefault((names[tk], s), []).append(t)
    out = {}
    for k, ts in first.items():
        ts = sorted(ts)
        out[k] = {"median": ts[len(ts) // 2], "share": len(ts) / n}
    return out


def main():
    b, combat = build()
    data = json.dumps(combat, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    COMBAT.write_text(data, encoding="utf-8")
    combat_loaded = json.loads(data)
    sha = hashlib.sha256(COMBAT.read_bytes()).hexdigest()
    for r in b.T["info"]:
        if r["field"] == "combat_sha":
            r["value"] = sha
    combat_loaded["_sha"] = sha
    title = "마영전 KR 90~115 경제 실험(47차)"
    first = write_source(b.T, combat_loaded, None, title=title, created=STAMP)
    res = compile_book(first, combat_loaded)
    if res["pack"] is None:
        for e in res["errors"][:40]:
            print("오류:", e.get("sheet"), e.get("cell"), e.get("key"), e["message"])
        raise SystemExit(1)
    out = write_source(b.T, combat_loaded, res["pack"], title=title, created=STAMP)
    OUT.write_bytes(out)
    p = compile_book(out, combat_loaded)["pack"]
    from tools.heroes47 import planner as PL
    doc = PL.status_doc(b, p)
    doc["source_sha"] = hashlib.sha256(out).hexdigest()      # 이 판의 원본에만 붙인다(웹이 대조)
    STATUS.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"), default=str) + "\n", encoding="utf-8")
    PLANNER.write_bytes(PL.planner_book(b, p, doc, achieved(out, combat_loaded), created=STAMP))
    print("자료 상태:", {a: (d["total"], d["runnable"]) for a, d in doc["summary"].items()})
    print(f"{OUT.name}: 콘텐츠 {len(p['contents'])}, 투자 {len(p['investments'])}, 품목 {len(b.T['items'])}, "
          f"변환 {len(p.get('conversions') or {})}, 조건 {len(b.T['experiments'])}, 제외 {len(b.excluded)}")
    return b, p


if __name__ == "__main__":
    main()
