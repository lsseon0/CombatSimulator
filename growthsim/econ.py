"""41차 경제 실험: 경우의 수(실험 조건) × 표본 일괄 실행과 거래 원장 기반 집계.

- 실험 조건 = 기준 원본(엑셀 입력 행)에서 변수만 바꾼 사본. 조건끼리 누적하지 않는다(매번 원본 사본에서 시작).
- 같은 표본 번호는 모든 조건에서 같은 플레이어 유형·조작 순서·시드를 쓴다(대응 표본).
- 결과 수치는 표본별 거래 원장(tx)만으로 계산한다. 같은 원장이면 화면·내보내기 수치가 같다.
- 목표(관측)는 실행에 필요 없다. 목표가 하나도 없어도 생산·소비·재고·성장 단계가 나온다.
표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import copy
import itertools
import json
import math
import statistics
from collections import Counter, OrderedDict, defaultdict

from . import categories
from .campaign import ADJUST_SRC, EXCHANGE_SRC, EXPIRE_SRC
from .workbook import (CARRY, FARMING, TABLES, WHENS, compile_rows, stage_key)

# ---------------------------------------------------------------- 변수 사전(엑셀 「실험변수」의 변수 이름)
# group: 생산·소비·플레이·표본. target: 대상 칸에 쓰는 키의 종류. value: 값 칸의 형식
VARS = OrderedDict([
    ("콘텐츠 활성", {"group": "생산", "target": "콘텐츠 키", "value": "Y/N"}),
    ("콘텐츠 소요 분", {"group": "생산", "target": "콘텐츠 키", "value": "분(품목 칸에 「실패」면 실패 분)"}),
    ("지급 수량", {"group": "생산", "target": "지급 규칙 키", "value": "정수(품목 칸 필수)"}),
    ("지급 품목", {"group": "생산", "target": "지급 규칙 키", "value": "새 품목 키(품목 칸 = 바꿀 품목)"}),
    ("지급 확률", {"group": "생산", "target": "지급 규칙 키", "value": "0~1"}),
    ("지급 사건", {"group": "생산", "target": "지급 규칙 키", "value": "매 성공 / 계정 첫 성공 / 회차 첫 성공"}),
    ("지급 한도", {"group": "생산", "target": "지급 규칙 키", "value": "처음 n번 성공까지만 지급(정수)"}),
    ("성장 시스템 활성", {"group": "소비", "target": "성장 시스템 키", "value": "Y/N"}),
    ("단계 비용", {"group": "소비", "target": "성장 대상 키", "value": "정수(품목·단계 칸 필수)"}),
    ("비용 배율", {"group": "소비", "target": "new 신규 / existing 기존 / all 전체 / 시스템 키", "value": "배수(품목 칸 = 그 품목만)"}),
    ("재료 비용 배율", {"group": "소비", "target": "new / existing / all / 시스템 키", "value": "배수(지역 재료 품목)"}),
    ("재화 비용 배율", {"group": "소비", "target": "new / existing / all / 시스템 키", "value": "배수(공용 재화 품목)"}),
    ("성장 가능 시점", {"group": "소비", "target": "성장 대상 키", "value": "누적 분(단계 칸 비우면 모든 단계)"}),
    ("최대 단계", {"group": "소비", "target": "성장 대상 키", "value": "정수"}),
    ("투자 순서", {"group": "소비", "target": "", "value": "시스템 키를 쉼표로(먼저 살 것부터)"}),
    ("플레이 시간", {"group": "플레이", "target": "", "value": "누적 분"}),
    ("세션 길이", {"group": "플레이", "target": "플레이어 유형 키(비우면 모두)", "value": "분"}),
    ("숙련도", {"group": "플레이", "target": "플레이어 유형 키(비우면 모두)", "value": "novice / expert"}),
    ("활동 선택 정책", {"group": "플레이", "target": "선택 정책 항목(비우면 type)", "value": "값"}),
    ("투자 정책", {"group": "플레이", "target": "", "value": "투자정책 표의 정책 키"}),
    ("파밍 정책", {"group": "플레이", "target": "", "value": "기존 플레이 방식 / 신규 성장까지 고려"}),
    ("회차 수", {"group": "플레이", "target": "", "value": "정수"}),
    ("승계", {"group": "플레이", "target": "품목 키 또는 성장 시스템 키", "value": "유지 / 초기화"}),
    ("설정 변경", {"group": "플레이", "target": "설정 키", "value": "JSON"}),
    ("플레이어 유형", {"group": "표본", "target": "", "value": "플레이어 유형 키를 쉼표로"}),
    ("조작 순서", {"group": "표본", "target": "", "value": "gear_first / choice_first 쉼표로"}),
])
RUN_VARS = ("플레이어 유형", "조작 순서")
DEFAULT_RUN = {"minutes": 420, "samples": 20, "seed": 4101, "cohorts": ["novice_25", "expert_25", "novice_50", "expert_50"],
               "orders": ["gear_first", "choice_first"], "bins": 60}
ORDER_NAMES = {"gear_first": "장비 우선", "choice_first": "선택 우선"}
SINK_EXISTING = {"장비 제작": "기존 장비 제작", "장비 숙련·강화": "숙련", "기술 습득": "기술 습득"}
SPECIAL = {EXPIRE_SRC: "만료", EXCHANGE_SRC: "교환", ADJUST_SRC: "실험 조정"}
MAX_CONDITIONS = 200
MAX_RUNS = 20000


class EconError(ValueError):
    pass


def _yn(v):
    s = str(v).strip().upper()
    if s in ("Y", "YES", "TRUE", "1", "예", "켜기", "활성"):
        return True
    if s in ("N", "NO", "FALSE", "0", "아니오", "끄기", "비활성"):
        return False
    raise EconError(f"Y/N 값이어야 합니다: {v}")


def _num(v):
    try:
        x = float(str(v).strip())
    except ValueError:
        raise EconError(f"숫자여야 합니다: {v}") from None
    if not math.isfinite(x):
        raise EconError(f"숫자여야 합니다: {v}")
    return x


def _int(v):
    x = _num(v)
    if abs(x - round(x)) > 1e-9:
        raise EconError(f"정수여야 합니다: {v}")
    return int(round(x))


def _enum(v, enum):
    s = str(v).strip()
    if s in enum:
        return s
    for k, lab in enum.items():
        if lab == s:
            return k
    raise EconError(f"허용 값: {' / '.join(enum.values())} (받은 값: {v})")


def _list(v):
    return [x.strip() for x in str(v or "").replace(";", ",").split(",") if x.strip()]


def _mul(q, m):
    return int(math.floor(q * m + 0.5))


def _pick_policy(T):
    ips = T.get("invest_policies") or []
    pick = next((r.get("value") for r in T["settings"] if r.get("field") == "invest_policy"), None)
    rows = sorted(ips, key=lambda r: (r.get("order") is None, r.get("order") or 0, str(r.get("key"))))
    for r in rows:
        if pick is None or r.get("key") == pick:
            return r
    return None


def _setting(T, field, value):
    for r in T["settings"]:
        if r.get("field") == field:
            r["value"] = value
            return
    T["settings"].append({"field": field, "value": value})


def _get_setting(T, field):
    return next((r.get("value") for r in T["settings"] if r.get("field") == field), None)


def _cost_scope(T, scope):
    """비용 행 선택 함수: new(단계 비용) / existing(단발 성장) / all / 시스템 키 / 성장·대상 키."""
    sys_of = {r.get("key"): r.get("system") for r in T.get("growth_targets") or []}
    systems = {r.get("key") for r in T.get("growth_systems") or []}
    scope = (scope or "all").strip()
    if scope in ("new", "신규"):
        return lambda r: r.get("stage") is not None
    if scope in ("existing", "기존"):
        return lambda r: r.get("stage") is None
    if scope in ("all", "전체", ""):
        return lambda r: True
    if scope in systems:
        return lambda r: r.get("stage") is not None and sys_of.get(r.get("growth")) == scope
    return lambda r: r.get("growth") == scope


def apply_vars(tables, variables):
    """원본 입력 행 사본에 변수를 적용한다. (새 표, 실행 덮어쓰기, 오류 목록). 원본은 바꾸지 않는다."""
    T = copy.deepcopy(tables)
    for tid in ("growth_systems", "growth_targets", "growth_stages", "invest_policies"):
        T.setdefault(tid, [])
    run, errs = {}, []
    items = {r.get("key"): r for r in T["items"]}
    for i, v in enumerate(variables or []):
        name = (v.get("var") or "").strip()
        tgt = v.get("target")
        tgt = str(tgt).strip() if tgt is not None else None
        item, stage, val = v.get("item"), v.get("stage"), v.get("value")
        try:
            if name not in VARS:
                raise EconError(f"알 수 없는 변수입니다: {name}")
            if val is None or str(val).strip() == "":
                raise EconError("값이 비어 있습니다")
            if name == "콘텐츠 활성":
                rows = [r for r in T["contents"] if r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 콘텐츠: {tgt}")
                if not _yn(val):
                    T["conditions"].append({"owner": "contents", "owner_key": tgt, "field": "unlock", "seq": 9999,
                                            "type": "cycle", "value": 999})
            elif name == "콘텐츠 소요 분":
                rows = [r for r in T["contents"] if r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 콘텐츠: {tgt}")
                x = _num(val)
                if x <= 0:
                    raise EconError("분은 양수")
                rows[0]["fail_min" if str(item or "").strip() in ("실패", "fail") else "success_min"] = x
            elif name in ("지급 수량", "지급 품목", "지급 확률", "지급 사건", "지급 한도"):
                rows = [r for r in T["rewards"] if r.get("rule") == tgt]
                if not rows:
                    raise EconError(f"없는 지급 규칙: {tgt}")
                if name == "지급 수량":
                    if not item:
                        raise EconError("품목 칸이 필요합니다")
                    if item not in items:
                        raise EconError(f"없는 품목: {item}")
                    q = _int(val)
                    if q < 0:
                        raise EconError("수량은 0 이상")
                    hit = [r for r in rows if r.get("item") == item]
                    if hit:
                        hit[0]["qty"] = q
                    else:
                        nr = {k: rows[0].get(k) for k in ("rule", "order", "source", "source_key", "event", "n",
                                                          "contents", "region", "limit", "chance")}
                        nr.update(item=item, qty=q)
                        T["rewards"].append(nr)
                elif name == "지급 품목":
                    hit = [r for r in rows if r.get("item") == item]
                    if not hit:
                        raise EconError(f"규칙 {tgt}에 품목 {item}이 없습니다")
                    if str(val).strip() not in items:
                        raise EconError(f"없는 품목: {val}")
                    hit[0]["item"] = str(val).strip()
                elif name == "지급 확률":
                    x = _num(val)
                    if not 0 <= x <= 1:
                        raise EconError("확률은 0~1")
                    for r in rows:
                        r["chance"] = x
                elif name == "지급 사건":
                    e = _enum(val, WHENS)
                    for r in rows:
                        r["event"] = e
                else:
                    n = _int(val)
                    if n < 1:
                        raise EconError("1 이상")
                    if rows[0].get("event") != "success":
                        raise EconError("지급 한도는 「매 성공」 규칙에만")
                    g = {r["item"]: r.get("qty") or 0 for r in rows
                         if (items.get(r["item"]) or {}).get("cls") != "item"}
                    ex = dict(rows[0].get("rule_extra") or {})
                    ex.update(sequence=[g] * n, then={})
                    rows[0]["rule_extra"] = ex
            elif name == "성장 시스템 활성":
                rows = [r for r in T["growth_systems"] if r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 성장 시스템: {tgt}")
                rows[0]["enabled"] = _yn(val)
            elif name == "단계 비용":
                if not any(r.get("key") == tgt for r in T["growth_targets"]):
                    raise EconError(f"없는 성장 대상: {tgt}")
                if stage is None or not item:
                    raise EconError("단계·품목 칸이 필요합니다")
                q = _int(val)
                if q < 0:
                    raise EconError("수량은 0 이상")
                hit = [r for r in T["costs"] if r.get("growth") == tgt and r.get("stage") == int(stage)
                       and r.get("item") == item]
                if hit:
                    hit[0]["qty"] = q
                else:
                    T["costs"].append({"growth": tgt, "stage": int(stage), "item": item, "qty": q, "order": 99999})
            elif name in ("비용 배율", "재료 비용 배율", "재화 비용 배율"):
                m = _num(val)
                if m < 0:
                    raise EconError("배율은 0 이상")
                sel = _cost_scope(T, tgt)
                want = {"재료 비용 배율": "material", "재화 비용 배율": "currency"}.get(name)
                n = 0
                for r in T["costs"]:
                    if not sel(r):
                        continue
                    if item and r.get("item") != item:
                        continue
                    if want and (items.get(r.get("item")) or {}).get("cls") != want:
                        continue
                    r["qty"] = _mul(r.get("qty") or 0, m)
                    n += 1
                if n == 0:
                    raise EconError("배율을 적용할 비용 행이 없습니다(대상·품목 확인)")
            elif name == "성장 가능 시점":
                tr = next((r for r in T["growth_targets"] if r.get("key") == tgt), None)
                if tr is None:
                    raise EconError(f"없는 성장 대상: {tgt}")
                x = _num(val)
                stages = [int(stage)] if stage is not None else list(range(int(tr.get("start") or 0) + 1,
                                                                          int(tr.get("max") or 0) + 1))
                for s in stages:
                    hit = [r for r in T["growth_stages"] if r.get("target") == tgt and r.get("stage") == s]
                    if hit:
                        hit[0]["minutes"] = x
                    else:
                        T["growth_stages"].append({"target": tgt, "stage": s, "minutes": x})
            elif name == "최대 단계":
                tr = next((r for r in T["growth_targets"] if r.get("key") == tgt), None)
                if tr is None:
                    raise EconError(f"없는 성장 대상: {tgt}")
                mx = _int(val)
                tr["max"] = mx
                T["growth_stages"] = [r for r in T["growth_stages"] if not (r.get("target") == tgt
                                                                            and (r.get("stage") or 0) > mx)]
                T["costs"] = [r for r in T["costs"] if not (r.get("growth") == tgt and r.get("stage") is not None
                                                            and r["stage"] > mx)]
            elif name == "투자 순서":
                order = _list(val)
                keys = {r.get("key") for r in T["growth_systems"]}
                bad = [x for x in order if x not in keys]
                if bad:
                    raise EconError(f"없는 성장 시스템: {', '.join(bad)}")
                pol = _pick_policy(T)
                if pol is None:
                    T["invest_policies"].append({"key": "_exp", "order": 0, "name": "실험", "farming": "existing",
                                                 "systems": order})
                    _setting(T, "invest_policy", "_exp")
                else:
                    pol["systems"] = order
            elif name == "투자 정책":
                k = str(val).strip()
                if not any(r.get("key") == k for r in T["invest_policies"]):
                    raise EconError(f"없는 투자 정책: {k}")
                _setting(T, "invest_policy", k)
            elif name == "파밍 정책":
                f = _enum(val, FARMING)
                pol = _pick_policy(T)
                if pol is None:
                    T["invest_policies"].append({"key": "_exp", "order": 0, "name": "실험", "farming": f})
                    _setting(T, "invest_policy", "_exp")
                else:
                    pol["farming"] = f
            elif name == "플레이 시간":
                x = _num(val)
                if x <= 0:
                    raise EconError("분은 양수")
                run["minutes"] = x
            elif name in ("세션 길이", "숙련도"):
                rows = [r for r in T["cohorts"] if not tgt or r.get("key") == tgt]
                if not rows:
                    raise EconError(f"없는 플레이어 유형: {tgt}")
                for r in rows:
                    if name == "세션 길이":
                        x = _num(val)
                        if x <= 0:
                            raise EconError("분은 양수")
                        r["session"] = x
                    else:
                        r["profile"] = str(val).strip()
            elif name == "활동 선택 정책":
                ch = dict(_get_setting(T, "policies.choice") or {})
                try:
                    pv = json.loads(str(val))
                except ValueError:
                    pv = str(val).strip()
                ch[tgt or "type"] = pv
                _setting(T, "policies.choice", ch)
            elif name == "회차 수":
                camp = dict(_get_setting(T, "campaign") or {})
                n = _int(val)
                if n < 1:
                    raise EconError("1 이상")
                camp["max_cycles"] = n
                _setting(T, "campaign", camp)
            elif name == "승계":
                c = _enum(val, CARRY)
                if tgt in items:
                    items[tgt]["carry"] = "초기화" if c == "reset" else "유지"
                else:
                    rows = [r for r in T["growth_systems"] if r.get("key") == tgt]
                    if not rows:
                        raise EconError(f"없는 품목·성장 시스템: {tgt}")
                    rows[0]["carry"] = c
            elif name == "설정 변경":
                if not tgt:
                    raise EconError("대상 칸에 설정 키가 필요합니다")
                try:
                    pv = json.loads(str(val))
                except ValueError:
                    raise EconError("값은 JSON이어야 합니다") from None
                _setting(T, tgt, pv)
            elif name == "플레이어 유형":
                run["cohorts"] = _list(val)
            elif name == "조작 순서":
                run["orders"] = _list(val)
        except EconError as e:
            errs.append({"index": i, "var": name, "target": tgt, "message": str(e)})
    return T, run, errs


# ---------------------------------------------------------------- 실험 조건 만들기
def list_conditions(economy):
    """엑셀 「실험조건」 표 → 조건 목록(명시 목록)."""
    out = []
    for k, e in (economy.get("experiments") or {}).items():
        out.append({"key": k, "name": e.get("name") or k, "set": e.get("set"), "prod": e.get("prod"),
                    "cons": e.get("cons"), "desc": e.get("desc"), "vars": list(e.get("vars") or [])})
    return out


def combine(axes):
    """조합 생성: axes = [{name, levels: [{name, vars}]}]. 데카르트 곱(3×2×3=18). 축마다 수준 1개 이상."""
    if not axes:
        raise EconError("축이 없습니다")
    for a in axes:
        if not a.get("levels"):
            raise EconError(f"축 「{a.get('name')}」에 수준이 없습니다")
    n = 1
    for a in axes:
        n *= len(a["levels"])
    if n > MAX_CONDITIONS:
        raise EconError(f"조건이 너무 많습니다: {n}개(최대 {MAX_CONDITIONS})")
    out = []
    for i, combo in enumerate(itertools.product(*[a["levels"] for a in axes]), 1):
        vs = []
        for lv in combo:
            vs += list(lv.get("vars") or [])
        out.append({"key": f"X{i:03d}", "name": " · ".join(str(lv.get("name")) for lv in combo),
                    "axes": {a.get("name"): lv.get("name") for a, lv in zip(axes, combo)}, "vars": vs})
    return out


def run_config(economy, override=None):
    run = dict(DEFAULT_RUN)
    run.update((economy or {}).get("run") or {})
    run.update(override or {})
    return run


def plan(conditions, run):
    per = len(run["cohorts"]) * len(run["orders"]) * int(run["samples"])
    return {"conditions": len(conditions), "per_condition": per, "total": per * len(conditions),
            "cohorts": list(run["cohorts"]), "orders": list(run["orders"]), "samples": int(run["samples"]),
            "seed": run["seed"], "minutes": run["minutes"]}


def build(tables, combat, cond, run):
    """조건 하나 → (실행 팩 또는 None, 그 조건의 실행 설정, 오류 목록)."""
    T, rover, verr = apply_vars(tables, cond.get("vars"))
    r = dict(run)
    r.update(rover)
    if verr:
        return None, r, [dict(e, kind="var") for e in verr], T
    res = compile_rows(T, combat)
    if res.get("pack") is None:
        return None, r, [{"kind": "compile", "message": e["message"], "table": e.get("table"), "key": e.get("key")}
                         for e in res["errors"][:20]], T
    pack = res["pack"]
    pack["policies"]["simulation_minutes"] = r["minutes"]
    for c in r["cohorts"]:
        if c not in pack["cohorts"]:
            return None, r, [{"kind": "var", "message": f"없는 플레이어 유형: {c}"}], T
    return pack, r, [], T


# ---------------------------------------------------------------- 일괄 실행
_W = {}


def _winit(packs):
    _W["packs"] = packs


def _task(args):
    from .wbrun import run_sample
    cid, cohort, order, seed, idx = args
    rec = run_sample(_W["packs"][cid], cohort, order, seed, idx)
    return cid, trim(rec, cohort, order, idx)


KEEP = ("tx", "gtr", "invo", "bal", "play", "cycles", "starts", "ovf", "gres", "first")


def trim(rec, cohort, order, idx):
    out = {k: rec.get(k) for k in KEEP}
    out.update(cohort=cohort, order=order, idx=idx)
    return out


def tasks_of(cid, run):
    return [(cid, c, o, run["seed"], i) for c in run["cohorts"] for o in run["orders"] for i in range(int(run["samples"]))]


def run_all(built, workers=1, progress=None, cancel=None):
    """built = {cid: (pack, run)}. 반환 {cid: [표본 기록]} (표본 순서 = 유형 → 순서 → 번호, 조건마다 같다)."""
    tasks = []
    for cid, (pack, run) in built.items():
        tasks += tasks_of(cid, run)
    if len(tasks) > MAX_RUNS:
        raise EconError(f"실행 수가 너무 많습니다: {len(tasks)}(최대 {MAX_RUNS})")
    out = {cid: {} for cid in built}
    packs = {cid: p for cid, (p, _r) in built.items()}
    done = 0
    if workers > 1 and len(tasks) > 8:
        import multiprocessing as mp
        ctx = mp.get_context("fork") if hasattr(__import__("os"), "fork") else mp.get_context()
        with ctx.Pool(workers, initializer=_winit, initargs=(packs,)) as pool:
            for (cid, rec), t in zip(pool.imap(_task, tasks, chunksize=8), tasks):
                out[cid][t[1:]] = rec
                done += 1
                if progress:
                    progress(done, len(tasks))
                if cancel and cancel():
                    pool.terminate()
                    raise EconError("취소했습니다")
    else:
        _winit(packs)
        for t in tasks:
            cid, rec = _task(t)
            out[cid][t[1:]] = rec
            done += 1
            if progress:
                progress(done, len(tasks))
            if cancel and cancel():
                raise EconError("취소했습니다")
    return {cid: [out[cid][t[1:]] for t in tasks_of(cid, built[cid][1])] for cid in built}


# ---------------------------------------------------------------- 원장 해석
def sink_of(pack, src):
    """소비 거래의 소비처 묶음. 신규 성장은 시스템 이름, 기존은 성장 종류에서."""
    if src in SPECIAL:
        return SPECIAL[src]
    inv = pack["investments"].get(src)
    if inv is None:
        return "기타"
    if inv.get("growth_system"):
        return inv.get("category") or inv["growth_system"]
    g = categories.use_group(src, inv, pack)
    return SINK_EXISTING.get(g, "기타")


def is_new(pack, src):
    return bool((pack["investments"].get(src) or {}).get("growth_system"))


def ledger_rows(pack, rec, item=None):
    """표본 하나의 원장 → 거래 행(잔고 전·후 포함). 회차 분 = 누적 분 − 그 회차 시작 분.
    같은 시각·같은 교환 출처의 유입·지출은 한 거래 묶음(group)."""
    bal = Counter()
    starts = {int(k): v for k, v in (rec.get("starts") or {}).items()}
    names = {**{k: v["name"] for k, v in pack["contents"].items()},
             **{k: v["name"] for k, v in pack["investments"].items()}}
    out = []
    grp = 0
    last_ex = None
    for n, (t, k, src, cur, q, a, cy) in enumerate(rec["tx"]):
        before = bal[cur]
        bal[cur] += q if k == 0 else -q
        if item is not None and cur != item:
            continue
        if src == EXCHANGE_SRC:
            if last_ex != t:
                grp += 1
                last_ex = t
            g = f"X{grp}"
        else:
            g = f"T{n + 1}"
        if k == 0:
            reason = "교환 유입" if src == EXCHANGE_SRC else "조정" if src == ADJUST_SRC else "지급"
        else:
            reason = SPECIAL.get(src) or ("신규 성장" if is_new(pack, src) else "기존 성장")
        content = src.split("/")[1] if (k == 0 and isinstance(src, str) and src.count("/") >= 2) else src
        cyc = cy or 1
        out.append({"seq": n + 1, "group": g, "char": a, "cycle": cyc, "t": t,
                    "tc": round(t - starts.get(cyc, 0.0), 4), "source": src,
                    "source_name": names.get(content) or names.get(src) or SPECIAL.get(src) or src,
                    "item": cur, "reason": reason, "in": q if k == 0 else 0, "out": q if k == 1 else 0,
                    "before": before, "after": bal[cur],
                    "sink": None if k == 0 else sink_of(pack, src)})
    return out


def identity(pack, rec):
    """품목별 기초 + 지급 + 환급 − 소비 − 만료 = 기말. 기말은 엔진의 최종 잔고(bal)와 대조한다."""
    agg = defaultdict(lambda: Counter())
    for (t, k, src, cur, q, a, cy) in rec["tx"]:
        if k == 0:
            agg[cur]["refund" if src in (EXCHANGE_SRC, ADJUST_SRC) else "received"] += q
        else:
            agg[cur]["expired" if src == EXPIRE_SRC else "spent"] += q
    out = {}
    for cur in set(agg) | set(rec.get("bal") or {}):
        a = agg[cur]
        closing = (rec.get("bal") or {}).get(cur, 0)
        opening = closing - (a["received"] + a["refund"] - a["spent"] - a["expired"])
        out[cur] = {"opening": opening, "received": a["received"], "refund": a["refund"], "spent": a["spent"],
                    "expired": a["expired"], "closing": closing}
    return out


def _series(rec, item, times, pack):
    """표본 하나·품목 하나의 시각별 누적 값. 반환 각 시각의 dict."""
    pts = sorted(times)
    res = []
    cum = Counter()
    sinks = Counter()
    by_inv = Counter()
    bal = 0
    j = 0
    tx = [x for x in rec["tx"] if x[3] == item]
    for T in pts:
        while j < len(tx) and tx[j][0] <= T + 1e-9:
            t, k, src, cur, q, a, cy = tx[j]
            if k == 0:
                cum["refund" if src in (EXCHANGE_SRC, ADJUST_SRC) else "prod"] += q
                bal += q
            else:
                bal -= q
                if src == EXPIRE_SRC:
                    cum["expired"] += q
                elif src in SPECIAL:
                    cum["other_out"] += q
                else:
                    cum["new" if is_new(pack, src) else "exist"] += q
                    sinks[sink_of(pack, src)] += q
                    by_inv[src] += q
            j += 1
        res.append({"prod": cum["prod"], "exist": cum["exist"], "new": cum["new"], "expired": cum["expired"],
                    "other_out": cum["other_out"], "refund": cum["refund"], "stock": bal, "sinks": dict(sinks),
                    "by_inv": dict(by_inv)})
    return res


def _stats(vals):
    if not vals:
        return {"mean": None, "median": None, "p10": None, "p90": None}
    s = sorted(vals)

    def q(p):
        if len(s) == 1:
            return float(s[0])
        x = p * (len(s) - 1)
        lo = int(math.floor(x))
        hi = min(lo + 1, len(s) - 1)
        return s[lo] + (s[hi] - s[lo]) * (x - lo)
    return {"mean": sum(s) / len(s), "median": statistics.median(s), "p10": q(0.1), "p90": q(0.9)}


def _new_targets(pack):
    """신규 성장 대상 → {system, start, stages: {단계: (투자 키, 비용)}}."""
    out = OrderedDict()
    for iid, inv in pack["investments"].items():
        if not inv.get("growth_system"):
            continue
        d = out.setdefault(inv["growth_target"], {"system": inv["growth_system"], "category": inv.get("category"),
                                                  "stages": OrderedDict()})
        d["stages"][inv["growth_stage"]] = (iid, dict(inv.get("cost") or {}))
    for d in out.values():
        d["start"] = min(d["stages"]) - 1
        d["max"] = max(d["stages"])
    return out


def _stage_at(rec, targets, T):
    """시각 T의 대상별 (도달 단계, 다음 단계 열림 여부, 열린 단계 수). 여러 캐릭터면 가장 높은 단계."""
    paid, opened = defaultdict(set), defaultdict(set)
    for (a, iid, pm, inv_t, invd) in rec.get("gtr") or []:
        if invd is not None and invd <= T + 1e-9:
            paid[iid].add(a)
        if pm is not None and pm <= T + 1e-9:
            opened[iid].add(a)
    out = {}
    for tk, d in targets.items():
        st = d["start"]
        for s, (iid, _c) in d["stages"].items():
            if paid.get(iid):
                st = max(st, s)
        n_open = sum(1 for s, (iid, _c) in d["stages"].items() if opened.get(iid))
        nxt = d["stages"].get(st + 1)
        out[tk] = {"stage": st, "next": nxt, "next_open": bool(nxt and opened.get(nxt[0])), "opened": n_open}
    return out


def summarize(results, packs, item, times, labels=None):
    """조건별·시각별 비교표 값. results = {cid: [표본]}, packs = {cid: pack}."""
    times = sorted(float(t) for t in times)
    out = OrderedDict()
    for cid, recs in results.items():
        pack = packs[cid]
        targets = _new_targets(pack)
        per_t = []
        ser = [_series(r, item, times, pack) for r in recs]
        for ti, T in enumerate(times):
            col = [s[ti] for s in ser]
            n = len(col)
            stock = [c["stock"] for c in col]
            short_n = short_d = 0
            short_amt = []
            for r, c in zip(recs, col):
                st = _stage_at(r, targets, T)
                need = 0
                cand = False
                for tk, x in st.items():
                    if x["next"] and x["next_open"]:
                        cand = True
                        need += max(0, x["next"][1].get(item, 0) - c["stock"]) if item in x["next"][1] else 0
                if cand:
                    short_d += 1
                    short_amt.append(need)
                    if need > 0:
                        short_n += 1
            sinks = Counter()
            by_inv = Counter()
            for c in col:
                sinks.update(c["sinks"])
                by_inv.update(c["by_inv"])
            m = lambda key: (sum(c[key] for c in col) / n) if n else None  # noqa: E731
            per_t.append({
                "t": T, "n": n, "prod": m("prod"), "cons_exist": m("exist"), "cons_new": m("new"),
                "cons_total": (m("exist") + m("new")) if n else None, "expired": m("expired"),
                "refund": m("refund"), "other_out": m("other_out"),
                "stock": _stats(stock), "zero_share": (sum(1 for x in stock if x == 0) / n) if n else None,
                "short_rate": (short_n / short_d) if short_d else None, "short_den": short_d,
                "short_mean": (sum(short_amt) / len(short_amt)) if short_amt else None,
                "sinks": {k: v / n for k, v in sinks.items()},
                "by_inv": {k: v / n for k, v in by_inv.items()}})
        out[cid] = per_t
    return out


def growth_summary(results, packs, times):
    """성장 누적: 시스템·대상별 평균 단계, 단계 분포, 열린 단계·실제 투자 단계, 누적 비용, 미투자·부족 품목."""
    out = OrderedDict()
    for cid, recs in results.items():
        pack = packs[cid]
        targets = _new_targets(pack)
        rows = []
        for T in sorted(float(t) for t in times):
            for tk, d in targets.items():
                stages, opened, unpaid, short = [], [], 0, Counter()
                cost = Counter()
                for r in recs:
                    bal = Counter()
                    for (t, k, src, cur, q, a, cy) in r["tx"]:
                        if t > T + 1e-9:
                            break
                        bal[cur] += q if k == 0 else -q
                        if k == 1 and src in {iid for iid, _c in d["stages"].values()}:
                            cost[cur] += q
                    x = _stage_at(r, {tk: d}, T)[tk]
                    stages.append(x["stage"])
                    opened.append(d["start"] + x["opened"])
                    if x["next"] and x["next_open"]:
                        unpaid += 1
                        for cur, q in x["next"][1].items():
                            if bal[cur] < q:
                                short[cur] += 1
                n = len(recs) or 1
                dist = Counter(stages)
                rows.append({"t": T, "target": tk, "system": d["system"], "name": d["category"],
                             "start": d["start"], "max": d["max"],
                             "avg_stage": sum(stages) / n, "avg_opened": sum(opened) / n,
                             "dist": {str(s): dist.get(s, 0) / n for s in range(d["start"], d["max"] + 1)},
                             "cost": {k: v / n for k, v in cost.items()}, "unpaid_share": unpaid / n,
                             "short_items": {k: v / n for k, v in short.items()}})
        out[cid] = rows
    return out


def flow(results, packs, item, bins):
    """시간 흐름: 구간 경계마다 누적 생산·누적 소비·재고(평균, p10·중앙값·p90), 구간 생산·소비·순증."""
    edges = list(bins)
    s = summarize(results, packs, item, edges)
    out = OrderedDict()
    for cid, per in s.items():
        rows, prev = [], None
        for x in per:
            cons = x["cons_total"] + (x["expired"] or 0) + (x["other_out"] or 0)
            row = {"t": x["t"], "cum_prod": x["prod"], "cum_cons": cons, "stock": x["stock"]["mean"],
                   "p10": x["stock"]["p10"], "median": x["stock"]["median"], "p90": x["stock"]["p90"]}
            row["int_prod"] = x["prod"] - (prev["cum_prod"] if prev else 0)
            row["int_cons"] = cons - (prev["cum_cons"] if prev else 0)
            row["int_net"] = row["int_prod"] - row["int_cons"]
            rows.append(row)
            prev = row
        out[cid] = rows
    return out


def roadmap(results, packs, items, bins, cycle=None):
    """시간 로드맵: 구간(0~60 …)마다 콘텐츠 진행, 장비 제작, 신규 성장(열린 시스템·허용 최대 단계·평균 실제 단계),
    주요 품목의 누적 생산·구간 소비·재고. cycle을 주면 그 회차만(회차 분 기준)."""
    out = OrderedDict()
    for cid, recs in results.items():
        pack = packs[cid]
        targets = _new_targets(pack)
        gear_invs = {k for k, v in pack["investments"].items() if v.get("makes_gear")}
        stage_min = {}
        for iid, inv in pack["investments"].items():
            if inv.get("growth_system"):
                m = next((c["min"] for c in inv.get("requires", []) if c.get("type") == "play_minutes"), 0)
                stage_min[iid] = m
        rows = []
        edges = [0.0] + [float(b) for b in bins]
        for i in range(1, len(edges)):
            lo, hi = edges[i - 1], edges[i]
            n = len(recs) or 1
            row = {"from": lo, "to": hi, "contents": 0.0, "gear": 0.0, "systems": OrderedDict(), "items": OrderedDict()}
            for r in recs:
                off = 0.0
                if cycle is not None:
                    off = float((r.get("starts") or {}).get(str(cycle), 0.0))
                row["contents"] += sum(1 for c, t in (r.get("first") or {}).items() if t <= off + hi + 1e-9) / n
                row["gear"] += sum(1 for (t, a, iid) in (r.get("invo") or []) if iid in gear_invs
                                   and t <= off + hi + 1e-9) / n
            for tk, d in targets.items():
                allowed = d["start"] + sum(1 for s, (iid, _c) in d["stages"].items() if stage_min.get(iid, 0) <= hi)
                avg = sum(_stage_at(r, {tk: d}, hi + (float((r.get("starts") or {}).get(str(cycle), 0.0))
                                                     if cycle is not None else 0.0))[tk]["stage"] for r in recs) / n
                ent = row["systems"].setdefault(d["category"], {"allowed": 0, "avg": 0.0, "open": False})
                ent["allowed"] = max(ent["allowed"], allowed)
                ent["avg"] = max(ent["avg"], avg)
                ent["open"] = ent["open"] or allowed > d["start"]
            for it in items:
                pr = cs = 0.0
                stock = 0.0
                for r in recs:
                    off = float((r.get("starts") or {}).get(str(cycle), 0.0)) if cycle is not None else 0.0
                    b = 0
                    for (t, k, src, cur, q, a, cy) in r["tx"]:
                        if cur != it:
                            continue
                        if cycle is not None and (cy or 1) != cycle:
                            if (cy or 1) < cycle:
                                b += q if k == 0 else -q
                            continue
                        if t > off + hi + 1e-9:
                            break
                        b += q if k == 0 else -q
                        if t > off + lo + 1e-9 or (lo == 0 and t >= off - 1e-9):
                            if k == 0:
                                pr += q / n
                            else:
                                cs += q / n
                    stock += b / n
                row["items"][it] = {"prod": pr, "cons": cs, "stock": stock}
            rows.append(row)
        out[cid] = rows
    return out


def carry_info(pack):
    """회차 진입 때 유지·초기화되는 재고와 신규 성장."""
    camp = pack.get("campaign") or {}
    reset_items = list(camp.get("reset_stock") or [])
    reset_sys = list(camp.get("reset_growth") or [])
    keep_items = [k for k in list(pack["currencies"]) if k not in reset_items
                  and pack["currencies"][k].get("kind") != "progress"]
    return {"max_cycles": camp.get("max_cycles", 1), "reset_items": reset_items, "keep_items": keep_items,
            "reset_growth": reset_sys, "note": camp.get("carry")}


# ---------------------------------------------------------------- 내보내기
def ledger_csv(pack, recs, cond_name, item=None, limit=None):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["실험 조건", "표본", "플레이어 유형", "조작 순서", "캐릭터", "회차", "누적 분", "회차 분", "거래 묶음",
                "콘텐츠·대상", "품목", "사유", "소비처", "유입", "지출", "이전 잔고", "이후 잔고"])
    n = 0
    for r in recs:
        for x in ledger_rows(pack, r, item):
            w.writerow([cond_name, r["idx"] + 1, r["cohort"], ORDER_NAMES.get(r["order"], r["order"]), x["char"] or "",
                        x["cycle"], x["t"], x["tc"], x["group"], x["source_name"], x["item"], x["reason"],
                        x["sink"] or "", x["in"], x["out"], x["before"], x["after"]])
            n += 1
            if limit and n >= limit:
                return buf.getvalue()
    return buf.getvalue()


def table_rows(conds, summ, cid_names, t):
    """비교표 한 시각의 행(화면·CSV·엑셀이 같은 함수로 만든다)."""
    out = []
    for c in conds:
        per = summ.get(c["key"])
        if not per:
            continue
        x = next((p for p in per if abs(p["t"] - t) < 1e-9), None)
        if x is None:
            continue
        out.append({"key": c["key"], "name": cid_names.get(c["key"], c["key"]), "prod_change": c.get("prod"),
                    "cons_change": c.get("cons"), "prod": x["prod"], "cons_exist": x["cons_exist"],
                    "cons_new": x["cons_new"], "cons_total": x["cons_total"], "stock": x["stock"]["mean"],
                    "median": x["stock"]["median"], "zero_share": x["zero_share"], "short_rate": x["short_rate"],
                    "short_den": x["short_den"], "short_mean": x["short_mean"], "n": x["n"]})
    return out


TABLE_COLS = [("name", "실험 조건"), ("prod_change", "바뀐 생산"), ("cons_change", "바뀐 소비"), ("prod", "누적 생산"),
              ("cons_exist", "기존 성장 소비"), ("cons_new", "신규 성장 소비"), ("cons_total", "총 소비"),
              ("stock", "최종 재고(평균)"), ("median", "재고 중앙값"), ("zero_share", "재고 0 표본 비율"),
              ("short_rate", "추가 성장 다음 단계 부족률"), ("short_mean", "평균 부족량"), ("n", "표본 수")]


def export_xlsx(conds, packs, results, items, times, run, title="경제 실험 결과"):
    """조건·결과를 엑셀로(원본은 덮어쓰지 않는 별도 파일). 시트: 실험조건, 비교표(품목별), 성장 누적, 소비처."""
    from .xlsx import SheetSpec, write_book
    sheets = []
    rows = [[("실험 조건", "title")], [("기준 원본에서 독립 파생. 같은 표본 번호는 같은 유형·순서·시드", "note")], [],
            [(x, "header") for x in ("조건 키", "이름", "생산 조건", "소비 조건", "변수", "대상", "품목", "단계", "값")]]
    for c in conds:
        vs = c.get("vars") or [{}]
        for v in vs:
            rows.append([c["key"], c["name"], c.get("prod"), c.get("cons"), v.get("var"), v.get("target"),
                         v.get("item"), v.get("stage"), v.get("value")])
    rows.append([])
    rows.append([("실행", "header"), (json.dumps(run, ensure_ascii=False), "input")])
    sheets.append(SheetSpec("실험조건", rows, widths={0: 10, 1: 36, 2: 20, 3: 26, 4: 14, 5: 18, 6: 12, 7: 6, 8: 28}))
    names = {c["key"]: c["name"] for c in conds}
    for it in items:
        summ = summarize(results, packs, it, times)
        rows = [[(f"비교표 · {it}", "title")], [("1인 평균. 생산 = 지급 유입, 소비 = 성장 결제(만료·교환 제외)", "note")], []]
        for t in times:
            rows.append([(f"{t:g}분", "header")])
            rows.append([(lab, "header") for _k, lab in TABLE_COLS])
            for r in table_rows(conds, summ, names, t):
                rows.append([None if r[k] is None else (round(r[k], 4) if isinstance(r[k], float) else r[k])
                             for k, _lab in TABLE_COLS])
            rows.append([])
        sheets.append(SheetSpec(f"비교_{it}"[:28], rows, widths={i: 14 for i in range(len(TABLE_COLS))}))
    g = growth_summary(results, packs, times[-1:])
    rows = [[("성장 누적(마지막 관측 시각)", "title")], [],
            [(x, "header") for x in ("조건", "성장", "평균 단계", "평균 열린 단계", "미투자 비율", "누적 비용", "부족 품목")]]
    for cid, rs in g.items():
        for r in rs:
            rows.append([names.get(cid, cid), r["name"], round(r["avg_stage"], 4), round(r["avg_opened"], 4),
                         round(r["unpaid_share"], 4), json.dumps({k: round(v, 3) for k, v in r["cost"].items()},
                                                                 ensure_ascii=False),
                         json.dumps({k: round(v, 3) for k, v in r["short_items"].items()}, ensure_ascii=False)])
    sheets.append(SheetSpec("성장누적", rows, widths={0: 36, 1: 12, 2: 10, 3: 12, 4: 10, 5: 30, 6: 30}))
    return write_book(sheets, title=title)


def results_csv(conds, packs, results, item, times):
    import csv
    import io
    names = {c["key"]: c["name"] for c in conds}
    summ = summarize(results, packs, item, times)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["관측 분", "품목"] + [lab for _k, lab in TABLE_COLS])
    for t in times:
        for r in table_rows(conds, summ, names, t):
            w.writerow([f"{t:g}", item] + ["" if r[k] is None else (round(r[k], 4) if isinstance(r[k], float) else r[k])
                                           for k, _lab in TABLE_COLS])
    return buf.getvalue()


def var_catalog():
    return [{"name": k, **v} for k, v in VARS.items()]


__all__ = ["VARS", "apply_vars", "combine", "plan", "build", "run_all", "summarize", "growth_summary", "flow",
           "roadmap", "ledger_rows", "identity", "export_xlsx", "results_csv", "ledger_csv", "list_conditions",
           "run_config", "carry_info", "stage_key", "TABLES"]
