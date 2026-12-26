"""52차 성장 경제 원본을 만든다. 51차 원본에서 파생하고, 48·50·51차 파일은 고치지 않는다.

출력
- packs/workbook/heroes_kr_route_a_52.xlsx : 경로 A(90레벨 시작) — 출정 횟수·허가증·코어 부스트를 더한 후속판
- packs/workbook/heroes_kr_route_b_52.xlsx : 경로 B(영웅의 길 완료 직후 120레벨) — 기사단 하루 1회 정정 포함
- packs/workbook/heroes_kr_route_c_52.xlsx : 경로 C(같은 캐릭터가 「영웅의 도약」 시즌3을 받는 경우) — 와드네 장비 6부위와 초급·중급 승급까지
- packs/workbook/combat_heroes_kr_route_{a,b,c}_52.json

계획 시각은 실행 전에 완수 횟수(하루 1회 × 필요한 횟수)로 정한 기획 입력이고, 결과에 맞춰 고치지 않는다.
실행: PYTHONPATH=. python tools/heroes52/build_route.py
"""
from __future__ import annotations

import sys
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.heroes48 import build_first as F48  # noqa: E402
from tools.heroes48 import official as OF  # noqa: E402
from tools.heroes51 import build_route as R51  # noqa: E402
from tools.heroes51 import official51 as O  # noqa: E402
from tools.heroes52 import official52 as Q  # noqa: E402
from tools.heroes52 import policy52 as P  # noqa: E402

WB, var, plan, js = R51.WB, R51.var, R51.plan, R51.js
STAMP = datetime(2026, 12, 26, tzinfo=timezone.utc)
ELIXIR = "고급 강화의 비약"
CORE_NOTE = ("코어 부스트를 하루 10회까지 켠다. 고급 강화의 비약 확률 2배는 공식 관계(G157), 처음 확률은 가정이다. 귀속 비율이 낮아져 일반 골드가 늘어난다(P1259). "
             "기본 보상금 +50%는 금액 구성을 몰라 넣지 않았다")


def runs_table(T, item):
    """출정 횟수 표를 채우고, 같은 뜻으로 보상마다 붙어 있던 「기간 1회」 한도를 뗀다(횟수를 두 번 세지 않게)."""
    T["runs"] = []
    for c in T["contents"]:
        hit = next((r for r in Q.RUNS if c["key"].startswith(r[0])), None)
        if hit is None:
            continue
        _head, n, per, doc = hit
        permit = item(Q.PERMIT) if c["key"].startswith(Q.PERMIT_FOR) else None
        T["runs"].append({"content": c["key"], "order": len(T["runs"]) + 1, "count": n, "period": per, "permit": permit, "status": "OFFICIAL" if doc else "ASSUMPTION",
                          "basis": (f"공식 {doc} 전투 성공 제한" if doc else "같은 문구를 찾지 못해 P1158·P1170의 와드네 전투와 같다고 봄") + (" · 허가증 대상인지는 이용자 글로만 확인" if permit else "")})
        for r in T["rewards"]:
            lim = (r["rule_extra"] or {}).get("limit") if r["source"] == "content" and r["source_key"] == c["key"] else None
            if not lim:
                continue
            ex = dict(r["rule_extra"])
            if lim.get("cap"):                      # 여정의 인장: 하루 15개 상한만 남긴다(전투마다 1회 한도는 횟수 표가 맡는다)
                ex["limit"] = dict(lim, count=lim["cap"]["count"])
            else:
                del ex["limit"]
            r["rule_extra"] = ex or None


def permit_claim(T, item):
    T["claims"].append({"key": "permit_guild", "order": len(T["claims"]) + 1, "name": f"길드 출정 허가증 하루 {Q.PERMIT_DAY}장", "limit": "period", "site_region": "kr", "earn_on": [r["content"] for r in T["runs"]],
                        "extra": {"period": "day", "off": True, "valid": [None, Q.NEXT_DAY], "basis": f"이용자 글 I40641. {Q.NEXT_DAY} 점검에서 길드 스킬이 없어진다(공식 N10977). 길드에 들어 있을 때만 받으므로 원본에서는 꺼 두고 비교안에서만 켠다"}})
    T["rewards"].append({"rule": "permit_guild", "order": len(T["rewards"]) + 1, "source": "claim", "source_key": "permit_guild", "event": "claim", "item": item(Q.PERMIT),
                         "qty": Q.PERMIT_DAY, "classify": "support", "basis": "이용자 글 I40641(하루 3장)"})


def next_rules(T):
    """날짜가 정해진 변경(N10977·P1267): 요구 횟수를 낮춘 미션 줄을 그날부터 유효한 새 줄로 둔다(기본은 꺼 둠). 켜는 변수 목록을 돌려준다."""
    out = []
    for key, n in Q.O.NEXT_COUNT.items():
        c = next(c for c in T["claims"] if c["key"] == key)
        day, was = Q.NEXT_WEEK if c["extra"]["mission"].get("of") == "prev" else Q.NEXT_DAY, c["extra"]["mission"]["count"]
        ex = dict(c["extra"], mission=dict(c["extra"]["mission"], count=n), valid=[day, None], off=True, basis=f"공식 예고 N10977(날짜)·P1267(횟수 {was}→{n})")
        T["claims"].append(dict(c, key=f"{key}_next", order=len(T["claims"]) + 1, name=c["name"].replace(f"{was}회", f"{n}회"), extra=ex))
        for r in [r for r in T["rewards"] if r["source"] == "claim" and r["source_key"] == key]:
            T["rewards"].append(dict(r, rule=f"{key}_next", source_key=f"{key}_next", order=len(T["rewards"]) + 1))
        out += [var("지급 기간", key, f"~{day}"), var("지급 활성", f"{key}_next", "Y")]
    return out


def core_rules(T):
    """코어 부스트로 늘어나는 비약: 같은 확률의 지급을 하나 더 둔다(기본은 꺼 둠). 하루 10회 한도는 완수 횟수로 센다. 켜는 변수 목록을 돌려준다."""
    out = []
    for r in list(T["rewards"]):
        s = r["source_key"] or ""
        if r["source"] != "content" or not r["rule"].endswith("/elixir") or not s.startswith(("raid110_", "raid115_")):
            continue
        key = f"R/{s}/elixir_core"
        T["rewards"].append(dict(r, rule=key, order=len(T["rewards"]) + 1, basis=f"코어 부스트로 늘어난 몫 · 공식 G157(확률 {O.CORE_TIMES}배, 하루 {O.CORE_DAY}회)",
                                 rule_extra={"off": True, "limit": {"count": O.CORE_DAY, "period": "day", "per": "clear",
                                                                    "cap": {"group": "core_day", "count": O.CORE_DAY, "period": "day", "unit": "clear"}}}))
        out.append(var("지급 활성", key, "Y"))
    for r in T["rewards"]:
        pct = next((p for h, p in Q.CORE_BOUND if (r["source_key"] or "").startswith(h)), None)
        if pct is not None and r["rule"].endswith("/gold"):
            out.append(var("귀속 비율", r["rule"], pct))
    return out


def gebne_rules(self):
    """게브네의 강화석: 액세서리 봉인된 힘을 분해해 파편을 얻고 NPC 브린에게 제작한다. 부족할 때만 쓰는 변환이고, 찾는 성장이 없으면(기본) 한 번도 돌지 않는다."""
    for i, (nm, n) in enumerate(Q.SEALED, 1):
        self.conv(f"sealed_{i}", f"{nm} 분해", "dismantle", "need", [(nm, 1), ("골드", Q.SEALED_FEE)], [(Q.SHARD, n)],
                  basis=f"공식 P1114 전문기술 분해 표({n}개). 비용 {Q.SEALED_FEE:,} 골드는 이용자 글 H4892. 전문기술 100이 있어야 한다")
    self.conv("gebne_make", "게브네의 강화석 제작(NPC 브린)", "craft", "need", Q.GEBNE_MAKE, [(Q.GEBNE, 1)], basis="공식 P1181 NPC 제작 비용 조정 · 재료 P1114")


def gebne_aid(self):
    """확률이 있는 강화 단계마다 시도 한 번에 게브네 하나(설정 policies.alt_plan = gebne일 때만)."""
    T = self.T
    T["aid"] = []
    for r in T["growth_stages"]:
        if r["target"].partition("_")[0][-3:] in ("110", "115") and r.get("rate") and r["rate"] < 1:
            T["aid"].append({"plan": "gebne", "order": len(T["aid"]) + 1, "name": "게브네의 강화석 · 남는 재료로 만들어 시도마다 1개", "growth": r["target"], "stage": r["stage"], "item": self.it(Q.GEBNE), "qty": 1,
                             "add": Q.GEBNE_ADD, "status": "OFFICIAL", "basis": "공식 G64(+3%) · N9531(115레벨 이하 장비)"})


GUILD = [var("지급 활성", "permit_guild", "Y")]
FAST = [var("가정값", k, Q.RAID_MIN_FAST) for k in ("min_raid110", "min_raid115")]


def cases(base, core, fast=FAST, own=None, coming=None):
    """이용자 사례 조건: 한 번에 하나씩 켠 뒤, 마지막(U6)에만 함께 켠다. own = 이 경로에만 있는 이용자 사례(경로 C의 임무 차례)."""
    ones = ([("U1", "강화 +1 쿠폰을 씀(+13~+15 바로 적용)", "이용자 글 I40693·I222439. 인장 3개로 산 쿠폰 한 장이 한 단계를 올린다고 읽었다", [plan("coupon_direct")])] if own is None else []) + [
        ("U2", "코어 부스트를 매일 씀", CORE_NOTE, core),
        ("U3", f"길드 출정 허가증 하루 {Q.PERMIT_DAY}장", "이용자 글 I40641. 다 쓴 전투에 한 번 더 들어간다. 한 판의 시간은 그대로 든다", GUILD),
        ("U4", f"레이드 한 판 {Q.RAID_MIN_FAST}분", "이용자 글 I39561(숙련 이용자 한 명의 기록)", fast)]
    if own is None:
        ones.append(("U5", "다음 레이드 입장에 모자란 능력치부터", "이용자 글 I40661. 막힌 전투를 가장 적은 비용으로 여는 부위부터 강화한다", [R51.rule("entry_first")]))
    out = [(k, "이용자 사례", base, nm, desc, vs) for k, nm, desc, vs in ones]
    both = [v for o in ones for v in o[3]] + (own or [])
    late = [("U7", "예고된 변경", base, "1월 7일에 바뀌는 미션 횟수를 그날부터", "공식 공지 N10977·P1267. 아르드리·오르나 주간 10→7회, 붉은 달 주간 5→4회, 오르나 월간 30→20회. 이용자 사례는 켜지 않는다", coming)] if coming else []
    if own is None:
        late.append(("U8", "공식 제작식", base, "게브네의 강화석을 만들어 강화마다 1개", "공식 가이드 G64(+3%p)·P1181(제작)·P1114(분해). 액세서리 봉인된 힘을 분해하고 남는 인장과 귀속 골드로 만든다. "
                     "강화 직전에 만들 수 있을 때만 넣고, 없으면 그냥 시도한다. 이미 100%인 시도에는 넣지 않는다. 아이템 분해 전문기술 100이 있는 이용자만 해당한다", [plan("gebne")]))
    return out + late + [("U6", "이용자 사례", base, "이용자 사례를 모두 켬", "길드에 들어 있고, 코어를 쓰고, 빠르게 도는 이용자"
                   + ("가 쿠폰으로 강화하고 막힌 전투부터 연다" if own is None else "가 도약 임무를 앞 페이지부터 끝낸다") + ". 한 가지씩 켠 결과와 함께 읽는다", both)]


class Common:
    """51차 생성기 위에 얹는 52차 공통 규칙: 출정 횟수 표, 허가증, 코어 부스트 줄, 근거표."""

    STAMP = STAMP

    def build_first_contents(self):
        super().build_first_contents()
        T = self.T
        for r in T["rewards"]:
            if r["rule"] == "R/knight/gold":
                r["basis"] += f" · 하루 {Q.KNIGHT_PER_DAY}회 공식 {Q.KNIGHT_DOC}(51차의 3회를 정정)"
        for c in T["contents"]:
            if c["key"] == "knight":
                c["reward_role"] = c["reward_role"].replace(f"하루 {O.KNIGHT['per_day']}회 성공", f"하루 {Q.KNIGHT_PER_DAY}회 성공({Q.KNIGHT_DOC})")
        self.it(Q.PERMIT, basis="공식 P1250 품목 표")
        self.core = core_rules(T)
        runs_table(T, self.it)
        self.links = [x for x in self.links if not (x["var"] == "기간 보상 횟수" and any(str(x["target"]).startswith(f"R/{r['content']}/") for r in T["runs"]))]

    def missions(self):
        super().missions()
        if not any(c["key"] == "permit_guild" for c in self.T["claims"]):
            permit_claim(self.T, self.it)
            self.coming = next_rules(self.T)

    def build_conversions(self, week_token):
        super().build_conversions(week_token)
        if self.ROUTE != "C":
            gebne_rules(self)

    def build_first_growth(self):
        super().build_first_growth()
        if self.ROUTE != "C":
            gebne_aid(self)
        self.T["evidence"] = Q.rows(self.ROUTE)
        self.T["flow_policy"] = P.rows(self.ROUTE, [c["key"] for c in self.T["contents"]], self.it)

    def build_items(self):
        super().build_items()
        for r in self.T["items"]:
            if r["name"] == Q.PERMIT:
                r["role"] = "횟수를 다 쓴 레이드·붉은 달에 한 번 더 들어갈 때 1장"

    def build_info(self, combat):
        super().build_info(combat)
        for r in self.T["info"]:
            if r["field"] == "parent_version":
                r["value"] = "51.0"


class RouteA(Common, R51.RouteA):
    TITLE = "마영전 KR 90~115 성장 경제(52차 경로 A: 90레벨 시작)"
    KEY, VERSION, SET = "heroes_kr_route_a_52", "52.0", "성장 경제 52"
    OUT, COMBAT = WB / "heroes_kr_route_a_52.xlsx", WB / "combat_heroes_kr_route_a_52.json"
    F00 = ("N01", "무기 우선(51차 통합안과 같은 규칙)", "출정 횟수 표를 더했을 뿐 51차 통합안과 거래가 같아야 한다", [])
    MAIN = ["N01", "U6"]
    PLAN_NOTE = "51차 규칙 + 출정 횟수·허가증·코어 부스트(뒤의 둘은 비교안에서만 켬)"
    REASON = "52차: 51차 원본에서 파생. 전투마다 출정 횟수를 세고, 이용자 글에서 확인한 허가증·코어·쿠폰·짧은 레이드를 비교안으로 더했다"
    COMPARE = []

    def build_experiments(self):
        self.COMPARE = cases("N01", self.core, coming=self.coming)
        super().build_experiments()


class RouteB(Common, R51.RouteB):
    TITLE = "마영전 KR 120 성장 경제(52차 경로 B: 영웅의 길 시즌3 완료 직후)"
    KEY, VERSION, SET = "heroes_kr_route_b_52", "52.0", "영웅의 길 52"
    OUT, COMBAT = WB / "heroes_kr_route_b_52.xlsx", WB / "combat_heroes_kr_route_b_52.json"
    MAIN = ["M01", "U6"]
    PLAN_NOTE = "영웅의 길 시즌3 완료 보상(G168) + 51차 규칙 + 출정 횟수"
    REASON = "52차: 51차 경로 B에서 파생. 기사단 하루 3회를 1회로 정정(P1244)하고 출정 횟수·허가증·코어 부스트를 더했다"
    COMPARE = []

    def build_experiments(self):
        self.COMPARE = [c for c in R51.COMPARE_B if c[0] == "M02"] + cases("M01", self.core, coming=self.coming)
        super().build_experiments()


# ---------------------------------------------------------------- 경로 C: 같은 120레벨 캐릭터가 영웅의 도약 시즌3을 받는다
W120 = [f"w120_{k}" for k, _n, _m, _s in Q.WPARTS]
RAID120 = [w[0] for w in Q.WADNE]
ACC = [("ring1", "반지 1(어둠 속 달빛)"), ("ring2", "반지 2(어둠 속 그림자)"), ("belt", "허리띠(투쟁의 허리띠)")]
SCROLL = ["복수의 인챈트 스크롤", "잊혀진 인챈트 스크롤", "예언의 인챈트 스크롤", "승자의 인챈트 스크롤", "잊혀진 인챈트 스크롤"]
TICKET = {"crit": "무기 연마 티켓 (120레벨/125레벨, 크리티컬)", "bal": "무기 연마 티켓 (120레벨/125레벨, 밸런스)"}
ARMOR_BOX = "와드네 승급석 방어구 선택 상자 (귀속)"
ACC_COST = {17: (901_000, 300, 6, 1, 14), 18: (997_000, 300, 6, 1, 16)}      # G70 115레벨 액세서리: 골드·AP·파편·고급 비약·옷감
ACC_BONUS = [2, 3, 4, 5, 6, 7, 8, 9, 10]                                     # G70 연속 실패 1~9번의 보너스(%p), 10번째부터 확정
ACC_RATE = {17: 15, 18: 10}                                                  # N7527(+16→+17, +17→+18)
CHAPTERS_C = [
    ("LH1", 1, "와드네 장비", "와드네 장비 여섯 부위", "120", 960, 960, 1200, "아르드리·오르나 레이드(도약 임무)",
     "하루 한 번뿐인 레이드의 완수 횟수가 장비를 준다", "하루 120분 기준 8일차. 도약 임무가 오르나 네 전투를 각각 8회 요구하고, 전투마다 하루 1회다"),
    ("LH2", 2, "초급 승급", "여섯 부위 모두 초급", "120", 2040, 1800, 2400, "와드네 레이드(도약 임무) · 장비 승급",
     "네 전투가 부위마다 다른 재료를 준다. 가장 늦은 재료가 부위 순서를 정한다", "하루 120분 기준 17일차. 초급 여섯 부위에 드는 재료가 제단을 지키는 자 9회째에 다 모인다(8일 + 9일)"),
    ("LH3", 3, "중급 승급", "여섯 부위 모두 중급", "120", 2880, 2640, 3360, "와드네 레이드 · 장비 승급 · 액세서리 강화",
     "한 번 더 같은 네 전투로 다음 등급의 재료를 모은다", "하루 120분 기준 24일차. 중급 무기의 예리한 결정이 그릇된 고해 16회째에 다 모인다(8일 + 16일)"),
]
EVENTS_C = [("LE1", "와드네 장비 여섯 부위 보유", [("invested", f"{t}@1", None) for t in W120]), ("LE2", "여섯 부위 모두 초급", [("invested", f"{t}@2", None) for t in W120]),
            ("LE3", "여섯 부위 모두 중급", [("invested", f"{t}@3", None) for t in W120])]
CRITERIA_C = [
    ("C11", "LH1", "와드네 무기 보유", "equipment", "w120_weapon", 1, False, None, "로흘란의 바람 2회째", 240),
    ("C12", "LH1", "시드 별궁 첫 완수", None, "G115_4", 1, False, None, "경로 B의 첫 관문과 같은 전투", 240),
    ("C13", "LH1", "와드네 장비 여섯 부위", "equipment", "LE1", 1, True, None, "챕터 종료와 같은 상태", 960),
    ("C14", "LH1", "기사단 첫 완수", None, "GKNIGHT", 1, False, None, "경로 B의 마지막 관문과 같은 전투. 최소 추가피해 7,150", 960),
    ("C21", "LH2", "초급 와드네 무기", "equipment", "w120_weapon", 2, True, None, "제단을 지키는 자 6회째의 재료", 1680),
    ("C22", "LH2", "여섯 부위 모두 초급", "equipment", "LE2", 1, True, None, "챕터 종료와 같은 상태", 2040),
    ("C31", "LH3", "중급 와드네 무기", "equipment", "w120_weapon", 3, True, None, "그릇된 고해 16회째의 재료", 2880),
    ("C32", "LH3", "여섯 부위 모두 중급", "equipment", "LE3", 1, True, None, "챕터 종료와 같은 상태", 2880),
    ("C33", "LH3", "115레벨 반지 1 +18", "equipment", "acc_ring1", 18, False, None, "도약 임무 「+18 이상 액세서리 3개」의 하나", 2880),
]
WATCH_C = [w for w in R51.RouteB.WATCH if w[0] in ("G110_1", "G115_1", "G115_4", "GRED", "GKNIGHT")] + [
    (f"G120_{i}", f"{nm} 첫 완수", [("cleared", k, None)]) for i, (k, nm, _e, _d) in enumerate(Q.WADNE, 1)] + [
    ("GSPECIAL", "스페셜 던전 첫 완수", [("cleared", "special", None)]),
    ("LACC", "115레벨 액세서리 세 개 +18", [("invested", f"acc_{k}@18", None) for k, _n in ACC])]
GEAR_C = OrderedDict(R51.RouteB.GEAR)
for _k, _n, _m, _s in Q.WPARTS:
    GEAR_C[f"w120_{_k}_g"] = {"name": f"와드네 {_m}", "slot": _k, "ilvl": 120, "tier": 7}
# 성장 임무 가운데 이 원본이 보상을 쓰는 것: 임무 → 채우는 조건. 조건이 None이면 지급품으로 바로 끝난다고 본다(가정 leap_free)
_INV, _CLR, _HAS = (lambda k: ("invested", k, None)), (lambda k: ("cleared", k, None)), (lambda *c: list(c))
_ALLW = [_INV(f"w120_{k}@1") for k, _n, _m, _s in Q.WPARTS]
LEAP_NEED = OrderedDict([
    ("+17 이상 반지 1개 보유 (115레벨 이상)", [_INV("acc_ring1@17")]),
    ("[비덱의 영업 전략] 스토리 완료", []),
    ("밸런스 +2 이상 정령 합성된 반지, 벨트, 귀걸이 중 1개 보유 (115레벨 이상)", [_INV("acc_ring1@17"), _INV("acc_ring2@17"), _INV("acc_belt@17")]),
    ("4랭크 이상 인챈트가 된 120레벨 이상 무기 보유", [_INV("enchant@1")]),
    ("110레벨 이상 로드 보유", [_CLR("wadne_1")]),
    ("4랭크 이상 인챈트가 된 아티팩트 보유", [_CLR("wadne_2")]),
    ("장비 연마를 통해 크리티컬 +1 달성 (120레벨 이상 무기)", [_INV("polish_crit@1")]),
    ("크리티컬 +2 또는 밸런스 +2 이상 정령 합성된 무기 보유 (120레벨 이상)", [_INV("polish_crit@1"), _INV("polish_bal@1")]),
    ("크리티컬 290, 밸런스 152 이상 달성", [_CLR("wadne_3")]),
    ("[와드네의 파편 선택 상자] 획득", [_CLR("wadne_1")]),
    ("초급 와드네 무기 보유", [_INV("w120_weapon@2")]), ("초급 와드네 헬름 보유", [_INV("w120_head@2")]), ("초급 와드네 그리브즈 보유", [_INV("w120_legs@2")]),
    ("+18 이상 액세서리 3개 보유 (115레벨 이상)", [_INV(f"acc_{k}@18") for k, _n in ACC]),
    ("4랭크 이상 인챈트가 된 120레벨 이상 머리 방어구 보유", [_INV("enchant@2")]), ("4랭크 이상 인챈트가 된 120레벨 이상 다리 방어구 보유", [_INV("enchant@3")]),
    ("4랭크 이상 인챈트가 된 120레벨 이상 가슴 방어구 보유", [_INV("enchant@4")]),
    ("밸런스 +2 또는 크리티컬 +2 이상 정령 합성된 목걸이 보유 (100레벨 이상)", [_INV("enchant@5"), _INV("acc_ring1@17")]),
    ("밸런스 +2 또는 크리티컬 +2 이상 정령 합성된 브로치 보유 (100레벨 이상)", [_INV("enchant@5"), _INV("acc_ring1@17")]),
    ("밸런스 +2 또는 크리티컬 +2 이상 정령 합성된 보조 장비 보유 (120레벨 이상)", [_INV("enchant@5"), _INV("acc_ring1@17")]),
    ("장비 연마를 통해 크리티컬 +4 달성 (120레벨 이상 무기)", [_INV("polish_crit@4")]), ("장비 연마를 통해 밸런스 +4 달성 (120레벨 이상 무기)", [_INV("polish_bal@4")]),
    ("초급 와드네 메일 보유", [_INV("w120_chest@2")]), ("초급 와드네 건틀릿 보유", [_INV("w120_hands@2")]), ("초급 와드네 부츠 보유", [_INV("w120_feet@2")]),
])
_ALLACC17, _ALLACC18 = [_INV(f"acc_{k}@17") for k, _n in ACC], [_INV(f"acc_{k}@18") for k, _n in ACC]
LEAP_ALL = OrderedDict([                                 # 단계 전체 완수: 그 단계의 임무를 모두 채운 상태
    ("팔찌 제작", []), ("액세서리 강화", _ALLACC17 + [_CLR("wadne_3")]), ("장비 인챈트", _ALLACC17 + [_INV("enchant@1")]), ("아티팩트 인챈트", [_CLR("wadne_1"), _CLR("wadne_2")]),
    ("와드네 무기 성장", [_INV("polish_crit@1"), _INV("polish_bal@1"), _CLR("wadne_3")]),
    ("와드네 초급 장비 승급", [_INV("w120_weapon@2"), _INV("w120_head@2"), _INV("w120_legs@2"), _CLR("wadne_3")]),
    ("액세서리 강화 II", _ALLACC18 + [_CLR("wadne_4")]), ("장비 인챈트 II", [_INV("enchant@5")]), ("장비 정령 합성", _ALLACC17 + [_INV("enchant@5")]),
    ("무기 연마", [_INV("polish_crit@4"), _INV("polish_bal@4"), _CLR("wadne_4")]),
    ("와드네 초급 장비 승급 II", [_INV("w120_chest@2"), _INV("w120_hands@2"), _INV("w120_feet@2")]),
])
LEAP_KEY = {"크리티컬 290, 밸런스 152 이상 달성": "leap_stat_1"}
# 도약이 주는 품목 → 이 원본의 품목(캡슐·상자는 내용물이 공식인 것만 푼다)
SAME = {"캐릭터 귀속 골드": (R51.BOUND, 1), "AP 1000 캡슐 (증정)": ("AP", 1000), "AP 2000 캡슐 (증정)": ("AP", 2000), "자르딘 강철 (귀속)": ("자르딘 강철", 1)}
KEEP_SAME = {ELIXIR, "봉인의 힘: 파편", OF.SEAL, "뉴에라 재료 상자", "와드네 승급석: 무기", ARMOR_BOX, "프리미엄 강화의 룬 (120레벨)", "프리미엄 방어구 강화의 룬 (120레벨)",
             TICKET["crit"], TICKET["bal"], *SCROLL, *[f"{k}의 정수" for k in ("스렝", "스피노스", "고르바스", "모르간트")],
             *[f"{k} 와드네의 결정" for k in ("예리한", "단단한", "매끈한", "견고한", "가벼운", "굳건한")], *[f"와드네의 파편: {s}" for _k, _n, _m, s in Q.WPARTS]}
RUNES = {"프리미엄 강화의 룬": "프리미엄 강화의 룬 (120레벨)", "프리미엄 방어구 강화의 룬": "프리미엄 방어구 강화의 룬 (120레벨)"}
WEAR = {"영웅의 도약 와드네 무기 지원품 상자": "weapon", "냉철의 진격 와드네 헬름": "head", "고결한 한탄 와드네 메일": "chest", "냉철의 진격 와드네 그리브즈": "legs",
        "비통한 광분 와드네 건틀릿": "hands", "비통한 광분 와드네 부츠": "feet"}


class RouteC(Common, R51.RouteB):
    """영웅의 길 완료 직후의 120레벨 캐릭터가 도약 시즌3 임무를 처음부터 받는다. 시작 상태와 공용 규칙은 경로 B와 같다."""

    ROUTE = "C"
    TITLE = "마영전 KR 120 성장 경제(52차 경로 C: 영웅의 도약 시즌3)"
    KEY, VERSION, SET = "heroes_kr_route_c_52", "52.0", "영웅의 도약 52"
    OUT, COMBAT = WB / "heroes_kr_route_c_52.xlsx", WB / "combat_heroes_kr_route_c_52.json"
    CHAPTERS, EVENTS, GEAR, WATCH = CHAPTERS_C, EVENTS_C, GEAR_C, WATCH_C
    CRITERIA, PLAN_AT = [c[:9] for c in CRITERIA_C], {c[0]: c[9] for c in CRITERIA_C}
    ORDER = [*W120, "polish_crit", "polish_bal", "enchant", *[f"acc_{k}" for k, _n in ACC], "weapon115", *R51.SYS115, "action"]
    STAGE_OF = dict({k: "LH1" for k in R51.RouteB.STAGE_OF}, knight="LH1", special="LH3", **{k: "LH2" for k in RAID120})
    UNLOCK = dict(R51.RouteB.UNLOCK, **{k: [("level", None, 120)] for k in RAID120})
    STOPS = {}
    NEW = OrderedDict(R51.RouteB.NEW, min_raid120=dict(what="120레벨 와드네 레이드 1회 소요 분", low=5, base=15, high=25, unit="분",
                                                       why="공식 소요 시간이 없어 115레벨 레이드와 같게 둠. 숙련 이용자 기록은 레이드 한 판 4~5분(I39561)"))
    DAYS, OBS = 45, (240, 960, 2040, 2880, 5400)
    F00 = ("L01", "도약 임무를 따라감", "이 원본 그대로: 완수 횟수 임무가 가장 많이 남은 전투부터 하루 1회씩 돈다", [])
    MAIN, COMPARE = ["L01", "U6"], []
    PLAN_NOTE = "영웅의 길 시즌3 완료 보상(G168) + 영웅의 도약 시즌3 임무(E67) + 와드네 승급 재료표(G159)"
    REASON = "52차: 경로 B와 같은 시작 상태에서 도약 이벤트를 받는 경우만 따로 만든 원본. 이벤트 없는 경로 A·B와 섞지 않는다"
    NOTICE = ("「성장 경제 재현 가설」: 마비노기 영웅전 KR 공개 자료(기준일 2026-12-17)로, 영웅의 길 시즌3을 막 마친 120레벨 캐릭터가 「영웅의 도약」 시즌3 임무를 처음부터 하며 "
              "와드네 장비 여섯 부위를 받고 초급·중급으로 승급하는 과정이다. 이벤트를 받는 경우이므로 경로 A·B와 따로 읽는다. 공식 값·가정·미확인을 행마다 구분한다(「근거표」). 전투 미모델(재생 모드)")
    NOTE_ONLY = OrderedDict(R51.RouteB.NOTE_ONLY)
    NOTE_ONLY.update([
        ("stop_rule", dict(R51.RouteB.NOTE_ONLY["stop_rule"], base="와드네 여섯 부위 중급 · 액세서리 세 개 +18 · 오르나 장비는 강화하지 않음", why="도약 임무가 요구하는 마지막 단계와 같다")),
        ("invest_reserve", dict(R51.RouteB.NOTE_ONLY["invest_reserve"], base="와드네 여섯 부위를 모두 초급으로 올린 뒤 중급으로 → 연마 → 인챈트 → 액세서리. 앞 순서에 쓸 재료를 남기고 남을 때만 뒤 순서에 쓴다",
                                why="도약의 성장 임무가 초급 승급 → 초급 승급 II → 중급 승급 차례로 적혀 있다. 부위 하나를 먼저 중급까지 올리는 경우는 조건 V1로 견준다")),
        ("quest_first", dict(what="도약 임무를 도는 순서", low="-", base="남은 완수 횟수가 가장 많은 전투부터, 무료 횟수를 다 쓴 뒤 허가증", high="-", unit="규칙",
                             why="네 전투를 고르게 끝내는 가장 단순한 규칙이다. 이용자마다 순서가 다를 수 있다", scope="엑셀 「설정」 표의 policies.quest_first")),
    ])

    def build_first_contents(self):
        T = self.T
        for nm in sorted(KEEP_SAME) + list(WEAR) + [i for c in Q.upgrade_costs().values() for i, _q in c if i not in RUNES]:
            self.it(nm, basis="공식 E67 영웅의 도약 보상 · G159 승급 재료 이름")
        for k, nm, _need, _doc in Q.WADNE:
            self.content(k, nm, "boss", "min_raid120", "official·assumed", "골드 공식 P1259 · 전리품 확률 미확인 · 분 가정", "와드네 승급 재료를 주는 120레벨 레이드")
            self.reward(f"R/{k}/gold", k, "success", "골드", Q.WADNE_GOLD, "공식 P1259 와드네 레이드 완수 골드", extra={"limit": {"count": 1, "period": "day"}})
        super().build_first_contents()
        T["conditions"] = [c for c in T["conditions"] if (c["owner"], c["owner_key"], c.get("seq")) != ("contents", "special", 9999)]       # 켜 둔다: 초급 여섯 부위면 최소 추가피해 7,550을 넘는다
        self.cond("contents", "special", "unlock", [("level", None, 120)])
        next(c for c in T["contents"] if c["key"] == "special")["reward_role"] = "[official·assumed] 골드 공식 P1259 · 주 1회 성공 공식 P1181 · 분 가정"
        gold = self.it("골드")
        for r in T["rewards"]:
            if r["source_key"] in RAID120 and r["item"] == gold:
                r["rule_extra"] = dict(r["rule_extra"] or {}, bound=Q.WADNE_BOUND)
                r["basis"] += f" · 귀속 {Q.WADNE_BOUND}% 공식 P1259(코어 미사용)"
        for k, _nm, need, doc in Q.WADNE:
            for i, (st, label) in enumerate(O.STATS.items()):
                use = st == "addl"
                T["entry"].append({"content": k, "order": len(T["entry"]) + 1, "stat": st, "min": need[i], "use": use, "status": "OFFICIAL",
                                   "basis": f"공식 {doc} 최소 입장 능력치({label})" + ("" if use else ". 내 값을 셀 자료가 없어 판정에는 쓰지 않음")})
        self.quests()

    def quests(self):
        """출정 임무: 「전투 n회 완수」마다 한 번 주는 보상. 쓰는 곳이 없는 소모품은 넣지 않는다."""
        T, left = self.T, Counter()
        for cat, step, mission, item, q, whole in Q.leap():
            words = mission.rsplit(" ", 2)
            if cat != "출정" or whole or words[-1] != "완수" or words[0] not in Q.BATTLE:
                continue
            k, n = Q.BATTLE[words[0]], int(words[1].rstrip("회"))
            if item in WEAR or item in KEEP_SAME:
                self.reward(f"R/{k}/leap_{n}", k, "success_count_after", item, q, f"공식 E67 「{mission}」", n=n)
            else:
                # 남은 완수 횟수를 세려고 수량 0인 줄을 둔다: 임무 자체는 공식이고 보상만 이 원본에 쓰는 곳이 없다
                left[item] += q
                self.reward(f"R/{k}/leap_{n}", k, "success_count_after", ARMOR_BOX, 0, f"공식 E67 「{mission}」. 실제 보상은 {item} {q}개(이 원본에 쓰는 곳이 없어 넣지 않음)", n=n)
        self.excl("지급", "영웅의 도약 출정 임무 보상 가운데 넣지 않은 것", "out_of_scope", " · ".join(f"{k} {v}" for k, v in left.items()), "이 원본에 쓰는 곳이 없음")

    def level_gifts(self):
        self.missions()
        T, left, no = self.T, Counter(), Counter()
        for cat, step, mission, item, q, whole in Q.leap():
            if cat != "성장":
                continue
            need = LEAP_ALL.get(step) if whole else LEAP_NEED.get(mission)
            nm, times = SAME.get(item, (item, 1))
            if need is None or (item not in SAME and item not in KEEP_SAME):
                left[item] += q
                continue
            base = f"leap_all_{list(LEAP_ALL).index(step) + 1}" if whole else LEAP_KEY.get(mission, f"leap_{list(LEAP_NEED).index(mission) + 1}")
            if not any(c["key"] == base for c in T["claims"]):
                free = not need
                T["claims"].append({"key": base, "order": len(T["claims"]) + 1, "name": f"영웅의 도약: {mission}", "limit": "account_once", "site_region": "kr", "earn_on": [c["key"] for c in T["contents"]],
                                    "extra": {"bound": 100, "basis": f"공식 E67 {step}" + (". 비용 자료가 없는 임무라 시작할 때 끝난 것으로 봄(가정 leap_free)" if free else "")}})
                self.cond("claims", base, "requires", need or [("level", None, 120)])
            no[base] += 1
            T["rewards"].append({"rule": base, "order": len(T["rewards"]) + 1, "source": "claim", "source_key": base, "event": "claim", "item": self.it(nm), "qty": q * times,
                                 "classify": "support", "basis": f"공식 E67 「{mission}」 {item} {q}"})
        self.excl("지급", "영웅의 도약 성장 임무 보상 가운데 넣지 않은 것", "out_of_scope", " · ".join(f"{k} {v}" for k, v in left.items()),
                  "이 원본에 쓰는 곳이 없거나(포션·날개·팔찌·아티팩트), 내용물이 공지에 없음(출정 허가증 상자)")

    def build_conversions(self, week_token):
        super().build_conversions(week_token)
        n = OF.SHOP_BOX_QTY
        self.conv("open_newera_box", "뉴에라 재료 상자 개봉", "open", "need", [("뉴에라 재료 상자", 1)], [(x, n) for x in OF.SHOP_BOX_ITEMS], basis=f"공식 P1181 뉴에라 재료 상자 내용물(다섯 품목 {n}개씩)")
        for k, _n, _m, stone in Q.WPARTS[1:]:
            self.conv(f"stone_{k}", f"와드네 승급석 방어구 선택 상자 → {stone}", "open", "need", [(ARMOR_BOX, 1)], [(f"와드네 승급석: {stone}", 1)], basis="공식 E67 상자 이름(방어구 부위를 고른다)")

    def build_first_growth(self):
        super().build_first_growth()
        T = self.T
        rank = {k: i for i, k in enumerate(self.ORDER, 1)}
        off = {"weapon115", *R51.SYS115, *R51.ACC115}
        for s in T["growth_systems"]:
            if s["key"] in off:
                s["enabled"] = False
        costs = Q.upgrade_costs()

        def target(key, nm, desc, unit, start, stop, gear=None, equip="바로 적용", slot=None):
            T["growth_systems"].append({"key": key, "order": len(T["growth_systems"]) + 1, "name": nm, "cls": "enhance", "scope": "character", "enabled": True,
                                        "inv_order": rank[key], "carry": "keep", "effects_on": bool(gear) and gear.startswith("w120"), "desc": desc})
            T["growth_targets"].append({"key": key, "order": len(T["growth_targets"]) + 1, "system": key, "name": nm, "slot": slot or nm, "start": start, "max": stop, "stop": stop,
                                        "gear": None if gear and gear.startswith("w120") else gear, "equip": equip, "swap": "이 원본의 마지막 장비", "unit": unit})

        def stage(key, st, label, items, note, status="official", **kw):
            T["growth_stages"].append({"target": key, "stage": st, "order": st, "label": label, "minutes": 0, "status": status, "note": note, "apply": "바로 적용", **kw})
            for i, (item, q) in enumerate(items, 1):
                T["costs"].append({"growth": key, "stage": st, "order": 100 * st + i, "item": self.it(item), "qty": q})
        made_of = {v: k for k, v in WEAR.items()}
        for k, nm, made, _stone in Q.WPARTS:
            key, gear = f"w120_{k}", f"w120_{k}_g"
            table = Q.WADNE_ADDL["weapon" if k == "weapon" else "armor"]
            target(key, f"와드네 {nm}", "도약 임무가 준 장비를 입고 초급·중급으로 승급한다. 승급은 확률 없이 재료만 낸다(공식 G159)", "등급", 0, 3, gear, "받으면 바로 장착", nm)
            stage(key, 1, "일반(지급)", [(made_of[k], 1)], f"공식 E67 도약 출정 임무 지급품. 추가피해 {table[0][0]:,} 공식 {table[0][1]}", makes_gear=gear)
            next(g for g in T["gear"] if g["key"] == gear).update(stat="addl", line="none", value=table[0][0])
            for st, label in ((2, "초급"), (3, "중급")):
                stage(key, st, label, [(RUNES.get(i, i), q) for i, q in costs[(k, st)]], f"공식 G159 승급 재료. 추가피해 {table[st - 1][0]:,} 공식 {table[st - 1][1]}")
                T["effects"].append({"growth": f"{key}@{st}", "order": len(T["effects"]) + 1, "kind": "stat", "stat": "addl", "line": "none",
                                     "value": table[st - 1][0] - table[st - 2][0], "gear": gear})
        for k, nm in (("crit", "크리티컬"), ("bal", "밸런스")):
            target(f"polish_{k}", f"와드네 무기 연마({nm})", "도약이 준 연마 티켓 4장으로 +4까지. 티켓은 골드·재료 없이 1회 연마한다(공식 E67). 한 장에 +1이 되는 것은 가정 leap_free", "단계", 0, 4)
            for st in range(1, 5):
                stage(f"polish_{k}", st, f"+{st}", [(TICKET[k], 1)], "공식 E67 연마 티켓 · 한 장에 +1은 가정", "assumed")
                self.cond("growth_stages", f"polish_{k}@{st}", "requires", [_INV("w120_weapon@1")])
        target("enchant", "와드네 장비 4랭크 인챈트", "도약이 준 스크롤 5장 = 임무 5개(무기·머리·다리·가슴·보조). 어느 스크롤을 어디에 쓰는지와 실패는 자료가 없다(가정 leap_free)", "부위", 0, 5)
        for st, sc in enumerate(SCROLL, 1):
            stage("enchant", st, f"{st}부위", [(sc, 1)], "공식 E67 스크롤 지급 · 바로 성공은 가정", "assumed")
        for k, nm in ACC:
            key = f"acc_{k}"
            target(key, f"115레벨 {nm} 강화", "도약이 +16을 주고 +17·+18은 직접 강화한다. 비용 공식 G70, 확률 공식 N7527", "단계", 16, 18, slot=nm)
            for st in (17, 18):
                gold, ap, shard, el, cloth = ACC_COST[st]
                rate = ACC_RATE[st]
                stage(key, st, f"+{st}", [("골드", gold), ("AP", ap), ("봉인의 힘: 파편", shard), (ELIXIR, el), ("뉴에라의 옷감", cloth)],
                      f"공식 G70 비용 · N7527 확률 {rate}% · 연속 실패 보너스 G70(10번째 확정)", rate=rate / 100, fail="keep",
                      after_fail=[round((rate + b) / 100, 2) for b in ACC_BONUS] + [1])
        self.cond("growth_stages", "acc_ring1@17", "requires", [_CLR("raid110_1")])
        self.cond("growth_stages", "acc_ring2@17", "requires", [_CLR("raid110_2")])
        self.cond("growth_stages", "acc_belt@17", "requires", [_CLR("raid110_3")])

    def build_experiments(self):
        # 와드네 레이드도 코어 부스트 대상이지만 전리품 확률이 미확인이라 귀속 비율만 바뀐다
        pages = []
        for n, (step, need) in enumerate([("와드네 장비 준비", _ALLW), *LEAP_ALL.items()]):
            own = {f"leap_all_{n}"} | {LEAP_KEY.get(m) or f"leap_{list(LEAP_NEED).index(m) + 1}" for c, s, m, _i, _q, whole in Q.leap() if c == "성장" and s == step and not whole and m in LEAP_NEED}
            pages.append({"name": step, "claims": sorted(own & {c["key"] for c in self.T["claims"]}), "done": [{"type": t, {"invested": "investment", "cleared": "content"}[t]: ref} for t, ref, _v in need]})
        lock = var("설정 변경", "policies.claim_pages", js(pages))
        self.COMPARE = [("V1", "선택 순서", "L01", "부위 하나씩 중급까지", "무기를 중급까지 올린 뒤 머리, 다리 차례로 넘어간다. 승급석과 룬이 임무 수와 똑같은 만큼만 나와 순서가 어긋나면 남은 임무를 못 끝낼 수 있다",
                         [R51.rule("order")]),
                        ("V2", "임무 차례", "L01", "성장 임무를 앞 페이지부터", "앞 페이지의 성장 임무를 모두 끝내야 다음 페이지의 보상을 받는다(이용자 글 I40642, 지난 시즌). 115레벨 액세서리 세 개를 +18까지 "
                         "직접 강화해야 여덟째 페이지 뒤의 승급석과 룬이 나온다. 거래소에서 사서 임무를 채우는 방법은 넣지 않았다", [lock])] + cases("L01", self.core, FAST + [var("가정값", "min_raid120", Q.RAID_MIN_FAST)], own=[lock])
        super().build_experiments()

    def build_info(self, combat):
        super().build_info(combat)
        for r in self.T["settings"]:
            if r["field"] == "campaign":
                r["value"]["note"] = "120레벨 시작 → 와드네 여섯 부위 중급. 끝나면 집계를 멈춘다"
            elif r["field"] == "policies.invest_rule":
                r["value"] = "by_stage"
            elif r["field"] == "policies.stage_group":
                r["value"] = list(W120)
        self.T["settings"] += [{"field": "policies.quest_first", "value": True}, {"field": "policies.convert_rule", "value": "order"}, {"field": "policies.claim_pages", "value": []}]


def main():
    for B in (RouteA, RouteB, RouteC):
        F48.main(B)


if __name__ == "__main__":
    main()
