"""52차 콘텐츠별 재화 정책(엑셀 「재화정책」 표의 내용).

허용 범위는 원본을 판정해 보기 전에 정했다. 공식 문구·수치(FACT)는 그 값, 공식 두 표를 맞춰 읽은 것(READ)은 그 뜻(1배 등),
기획 기준(PLAN)은 관측 기간처럼 원본에 이미 있는 값을 쓴다. 어긋나는 행이 나와도 범위를 고치지 않고 README에 이유를 적는다."""
from __future__ import annotations

A, R, S, K, W, M, N = "아르드리 레이드", "오르나 레이드", "결사대", "기사단", "와드네 레이드", "붉은 달의 기운", "니플헤임"
HEADS = {A: ("raid110_",), R: ("raid115_",), S: ("squad_",), K: ("knight",), W: ("wadne_",), M: ("redmoon",), N: ("niflheim",), "스페셜 던전": ("special",),
         "미혹의 탑": ("tower",), "일일 활동": ("seal_battle", "prof_ore", "daily_mission"), "이야기 전투": tuple(f"s{i}" for i in range(1, 8))}
LEAP = "영웅의 도약 임무"
GOLD, SEAL, HIGH, LOW, STONE = "골드", "여정의 인장", "고급 강화의 비약", "강화의 비약", "뉴에라의 강화석"
SHARD = [f"와드네의 파편: {x}" for x in ("무기", "머리 방어구", "가슴 방어구", "다리 방어구", "손 방어구", "발 방어구")]
ESSENCE = ["스렝의 정수", "스피노스의 정수", "고르바스의 정수", "모르간트의 정수"]
ACC_SEAL = ["밀레드의 봉인된 힘", "에메트의 봉인된 힘", "야르니르의 봉인된 힘", "브레스의 달빛 봉인된 힘", "브레스의 그림자 봉인된 힘"]
CRYSTAL = [f"{x} 와드네의 결정" for x in ("예리한", "가벼운", "단단한", "매끈한", "견고한", "굳건한")]
RUNE = ["프리미엄 강화의 룬 (120레벨)", "프리미엄 방어구 강화의 룬 (120레벨)"]
DAYS = {"A": 60, "B": 60, "C": 45}        # 경로별 관측 기간(일). 원본의 관측 상한과 같다

# (키, 경로, 묶음, 대상 묶음들, 재화들, 역할, 정책, 판정, 최소, 최대, 성격, 근거)
ROWS = [
    ("raid110_day", "ABC", A, [A], [], "pace", "전투마다 하루 한 번만 이길 수 있게 해 하루 공급을 고정한다. 더 얻으려면 다음 날을 기다리거나 허가증을 쓴다", "runs_day", 1, 1, "FACT", "P971·P986·P998·P1008·P1028 전투 성공 제한"),
    ("raid115_day", "ABC", R, [R], [], "pace", "전투마다 하루 한 번. 재료는 전투를 넓혀야 늘고 같은 전투를 되풀이해서는 늘지 않는다", "runs_day", 1, 1, "FACT", "P1055·P1066·P1083·P1097 전투 성공 제한"),
    ("redmoon_day", "ABC", M, [M], [], "pace", "네 전투를 하루 한 번씩. 레이드를 못 여는 동안에도 인장과 광석이 끊기지 않게 한다", "runs_day", 1, 1, "FACT", "P1181 전투 성공 제한"),
    ("knight_day", "BC", K, [K], [], "pace", "하루 한 번. 골드가 많은 대신 반복할 수 없다", "runs_day", 1, 1, "FACT", "P1244 전투 성공 제한(51차 원본의 하루 3회를 정정)"),
    ("wadne_day", "C", W, [W], [], "pace", "전투마다 하루 한 번. 도약 임무는 이긴 횟수로 재료를 주므로 날짜가 곧 진도다", "runs_day", 1, 1, "READ", "P1158·P1170은 뒤 두 전투의 문구. 앞 두 전투는 같은 문구를 찾지 못해 같다고 봄"),
    ("special_week", "C", "스페셜 던전", ["스페셜 던전"], [], "pace", "한 주에 한 번", "runs_week", 1, 1, "FACT", "P1181 전투 성공 제한"),

    ("squad_gold", "ABC", S, [S], [GOLD], "core", "주 2회로 묶는 대신 한 판 금액을 가장 크게 둔다. 레벨이 낮을 때 강화 비용을 대는 곳이다", "per_win", 220000, 220000, "FACT", "P1259 전투 완수 골드 표"),
    ("squad_share", "ABC", S, [S], [GOLD], "core", "한 콘텐츠가 반복 골드의 절반을 넘지 않게 나눈다", "share", None, 50, "PLAN", "하나를 못 돌아도 골드가 끊기지 않게 하려는 기준"),
    ("raid110_bound", "ABC", A, [A], [GOLD], "core", "아래 단계 레이드의 골드는 대부분 캐릭터에 묶는다", "bound", 70, 85, "FACT", "P1259 귀속 비율: 코어를 쓰면 70%, 안 쓰면 85%"),
    ("raid115_bound", "ABC", R, [R], [GOLD], "core", "다음 단계로 갈수록 묶는 비율을 낮춘다", "bound", 50, 65, "FACT", "P1259 귀속 비율: 코어를 쓰면 50%, 안 쓰면 65%"),
    ("wadne_bound", "C", W, [W], [GOLD], "core", "거래할 수 있는 골드가 처음으로 묶인 골드보다 많아지는 단계", "bound", 20, 40, "FACT", "P1259 귀속 비율: 코어를 쓰면 20%, 안 쓰면 40%"),
    ("raid115_share", "ABC", R, [R], [GOLD], "core", "한 콘텐츠가 반복 골드의 절반을 넘지 않게 나눈다", "share", None, 50, "PLAN", "하나를 못 돌아도 골드가 끊기지 않게 하려는 기준"),
    ("gold_days", "ABC", "공용 재화", [], [GOLD], "core", "정한 성장에 드는 골드를 관측 기간 안에 벌 수 있되, 한 주보다는 오래 걸려 무엇부터 할지 고르게 한다", "days", 7, "DAYS", "PLAN", "위쪽은 관측 기간, 아래쪽은 초기화 한 주기(한 주 안에 다 모이면 골드로 고를 일이 없다)"),
    ("gold_sinks", "ABC", "공용 재화", [], [GOLD], "core", "모든 성장이 함께 쓰는 재화로 둬 무엇을 먼저 할지 고르게 한다", "sinks", 3, None, "PLAN", "쓰는 곳이 둘 이하면 고를 것이 없음"),

    ("seal_win", "ABC", "레이드·붉은 달", [A, R, M], [SEAL], "core", "어느 전투를 이겨도 한 개. 쉬운 전투만 돌아도 같은 속도로 모인다", "per_win", 1, 1, "FACT", "P1254 인장 대상 전투 표(하루 15개까지)"),
    ("seal_use", "ABC", "공용 재화", [], [SEAL], "core", "모자란 재료를 골라 바꾸는 재화다. 그래서 어느 한 재료가 막혀도 다른 길이 있다", "sinks", 2, None, "READ", "P1254·P1259 여정의 인장 상점 표"),
    ("high_days", "ABC", "레이드 공통", [A, R], [HIGH], "pace", "확률로만 나오는 강화 재료. 정한 성장에 드는 양이 관측 기간 안에 모여야 한다", "days", None, "DAYS", "PLAN", "관측 기간을 상한으로 둠. 확률은 공개되지 않아 가정"),
    ("low_days", "A", "레이드 공통", [A, R], [LOW], "support", "이기면 반드시 나오는 강화 재료. 고급 비약보다 먼저 모자라지 않아야 한다", "days", None, "DAYS", "PLAN", "관측 기간을 상한으로 둠"),
    ("stone_days", "AB", "미션·인장 상점", [], [STONE], "support", "인장 상점의 재료 상자로 채운다. 관측 기간 안에 모여야 한다", "days", None, "DAYS", "PLAN", "관측 기간을 상한으로 둠"),
    ("cloth_days", "C", "미션·인장 상점", [], ["뉴에라의 옷감"], "support", "액세서리 강화 재료. 고르는 상자와 인장 상점으로 채운다", "days", None, "DAYS", "PLAN", "관측 기간을 상한으로 둠"),
    ("ap_once", "AC", "레벨·임무 보상", [], ["AP"], "support", "한 번 받는 보상만으로 필요한 액션 랭크를 올릴 수 있게 한다. AP로는 막지 않는다", "once_match", 1, None, "READ", "레벨 달성·도약 임무 보상의 AP 합계와 액션 랭크 비용"),
    ("old_mats", "ABC", R, [R], ["오르나의 봉인된 힘: 무기", "오르나의 봉인된 힘: 가슴 방어구"], "extra", "나온 재료는 이 구간에서 쓸 곳이 있어야 한다. 실제 게임에서는 분해해 봉인의 힘: 파편을 얻거나 강화 촉진제를 만든다", "sinks", 1, None, "PLAN", "쓸 곳 없는 전리품이 쌓이는지 보려는 기준. 실제 소비처(P1072 분해 표 · P1114 촉진제 제작식)는 이 원본에 넣지 않아 어긋남으로 남긴다"),
    ("acc_seal", "AB", R, [A, R], ACC_SEAL, "support", "액세서리 봉인된 힘은 분해해 신비의 힘: 파편으로 바꾼다. 당장 만들 액세서리가 없어도 강화 재료(게브네의 강화석)가 된다", "sinks", 1, None, "FACT", "P1114 전문기술 분해 표(밀레드 4개, 나머지 40개)"),
    ("gebne", "AB", "NPC 제작", [], ["게브네의 강화석"], "support", "귀속 골드와 남는 강화석·파편을 강화 확률(+3%p)로 바꾸는 선택 소비처다. 없어도 강화는 되고, 성장 비용으로 요구하지 않는다", "none", None, None, "FACT", "G64 강화 재료 효과 · P1181 제작 비용 70만 골드(귀속 골드로 낼 수 있음 P1256)"),
    ("hero_seal", "ABC", "일일 활동", ["일일 활동", "미혹의 탑"], ["용사의 인장"], "support", "하루 정해진 전투에서만 나오고 파편 교환에 쓴다", "sinks", 1, None, "READ", "공식 용사의 인장 교환 표"),
    ("niflheim_gold", "ABC", N, [N], [GOLD], "support", "한 판이 짧은 대신 금액이 가장 작다. 남는 시간에 하는 활동이다", "per_win", 22100, 22100, "FACT", "P1259 전투 완수 골드 표"),
    ("story_once", "A", "이야기 전투", ["이야기 전투"], [], "pace", "처음 한 번만 주는 골드와 경험치로 첫 강화 비용을 댄다. 실제 에피소드 보상이 아니라 가정한 전투다", "none", None, None, "GAP", "구간별 이야기 보상 금액을 공개 자료에서 찾지 못함"),

    ("leap_shard", "C", LEAP, [W], SHARD, "core", "부위 전용 재료는 승급에 드는 만큼만 준다. 남지도 모자라지도 않는다", "once_match", 1, 1, "READ", "임무 보상 E67 ÷ 승급 재료 G159(초급·중급)"),
    ("leap_essence", "C", LEAP, [W], ESSENCE, "core", "보스별 정수도 두 단계 승급에 드는 만큼만 준다", "once_match", 1, 1, "READ", "임무 보상 E67 ÷ 승급 재료 G159"),
    ("leap_crystal", "C", LEAP, [W], CRYSTAL, "core", "결정도 두 단계 승급에 드는 만큼만 준다", "once_match", 1, 1, "READ", "임무 보상 E67 ÷ 승급 재료 G159"),
    ("leap_rune", "C", LEAP, [], RUNE, "core", "프리미엄 룬은 승급에 드는 만큼만 준다. 다른 곳에 쓰면 승급이 막힌다", "once_match", 1, 1, "READ", "임무 보상 E67 ÷ 승급 재료 G159"),
    ("leap_common", "C", LEAP, [], [HIGH, "자르딘 강철", "봉인의 힘: 파편"], "support", "여러 성장이 함께 쓰는 재료는 모자라지 않게 여유를 둔다", "once_match", 1, None, "READ", "임무 보상 E67 ÷ 정한 성장의 비용"),
    ("leap_box", "C", LEAP, [], ["와드네 승급석 방어구 선택 상자 (귀속)"], "core", "부위를 고르는 상자로 주지만 합계는 다섯 부위의 두 단계 몫과 같다. 한 부위에 몰아 쓰면 다른 부위가 막힌다", "none", None, None, "READ", "임무 보상 E67의 상자 합계 10개 = 다섯 부위 × 2개"),
    ("wadne_drop", "C", W, [W], [], "extra", "전리품으로 나오는 정수·결정·파편은 넣지 않았다. 실제 게임은 이 원본보다 빠를 수 있다", "none", None, None, "GAP", "G156 전리품 목록에는 확률이 없음"),
]


def rows(route, contents, item):
    """이 경로에 쓰는 정책 줄. contents = 원본의 콘텐츠 키 목록, item(이름) → 품목 키."""
    out = []
    for key, routes, group, heads, names, role, text, check, lo, hi, nature, basis in ROWS:
        if route not in routes:
            continue
        cs = [c for h in heads for c in contents if c.startswith(HEADS[h]) and (h != "이야기 전투" or c in HEADS[h])]
        if heads and not cs:
            continue
        out.append({"key": key, "order": len(out) + 1, "group": group, "contents": cs, "items": [item(n) for n in names], "role": role, "text": text, "check": check,
                    "lo": lo, "hi": DAYS[route] if hi == "DAYS" else hi, "nature": nature, "basis": basis})
    return out
