"""38차 무결성 검수의 독립 집계·기대 팩 도구.

제품 코드(content_policy·policy_api·review)를 호출하지 않는다. 기대 팩은 고정 원본 복사본에서 키 하나를 직접 고치고,
실제 값은 실행 폴더의 records.json.gz를 표본·시각·회차·거래·품목·규칙별로 직접 센다.
"""
import copy
import gzip
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "docs" / "38-policy-integrity" / "cases.json"

# §4 고정 기준(테스트 전용). 제품 코드는 이 값을 읽지 않는다.
SHA_ORIGINAL = "feb89e947f3d323908f3c8790427611b56311535cb48a7e3f6f31e158118f50b"
SHA_ONE = "91370bf979574f2ca6733bfcbaa46244e8333547059a1f885fffae5a04529c29"
SHA_ZERO = "633814ec8a2fb898282a817786e9aa457ab8fa8c64660dfd5a4adcdd40a96547"
BOSS_RULE = "R/b_region/first"
WAGON_RULE = "R/x26_r2_wagon/repeat"
SMALL = {  # (시드, 최초 합금) → (초소장 지급, 전체 유입, 소비, 잔고)
    (3101, 2): (20, 28, 28, 0), (3101, 1): (10, 34, 28, 6), (3101, 0): (0, 27, 26, 1),
    (4101, 2): (20, 32, 30, 2), (4101, 1): (10, 35, 30, 5), (4101, 0): (0, 30, 30, 0)}
STANDARD = {  # 최초 합금 → 표준 3안 기준표
    2: dict(craft=290, mastery=284, median=0, same=52.3, boss=584, sieve=300, inflow=884, out=866, bal=18, short=6),
    1: dict(craft=287, mastery=272, median=7, same=5.3, boss=292, sieve=705, inflow=997, out=838, bal=159, short=15),
    0: dict(craft=285, mastery=261, median=13, same=7.3, boss=0, sieve=833, inflow=833, out=816, bal=17, short=24)}


def emit(case, test, kind, expected, actual, **data):
    """증거 기록(verify_policy.py가 POLICY_EVIDENCE_DIR을 줄 때만). 사례 ID·시험 이름·실행 커밋·기대·실제·원자료를 한 줄 JSON으로."""
    d = os.environ.get("POLICY_EVIDENCE_DIR")
    if not d:
        return
    rec = {"case": case, "test": test, "kind": kind, "commit": os.environ.get("POLICY_EVIDENCE_COMMIT", ""),
           "expected": expected, "actual": actual, **data}
    with open(os.path.join(d, "cases.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")


def sha(pack):
    """기존 pack_sha256과 같은 규약(정렬된 키·ensure_ascii False)."""
    return hashlib.sha256(json.dumps(pack, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def expected_boss(base, n):
    """고정 원본 복사본에서 R/b_region/first의 grant.alloy_chip 하나만 직접 고친다(0이면 키 삭제)."""
    p = copy.deepcopy(base)
    g = p["reward_rules"][BOSS_RULE]["grant"]
    if n == 0:
        g.pop("alloy_chip", None)
    else:
        g["alloy_chip"] = n
    return p


def leaf_diff(a, b, path=""):
    """두 팩의 잎 경로 차이(구조 비교)."""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            out += leaf_diff(a.get(k, _MISSING), b.get(k, _MISSING), f"{path}/{k}")
    elif a != b:
        out.append(path)
    return out


class _Missing:
    def __repr__(self):
        return "<없음>"


_MISSING = _Missing()


def load_records(run_dir):
    with gzip.open(Path(run_dir) / "records.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)["records"]


def cells(recs, cand, mode="linked", cohorts=None, seeds=None):
    """후보·집단·시드별 표본 목록 {(cohort, seed): [rec]}. 기록 키는 'cand|cohort', 시드는 기록의 seed."""
    out = {}
    for k, rs in recs[mode].items():
        parts = k.split("|")
        if parts[0] != cand:
            continue
        coh = parts[1] if len(parts) > 1 else None
        if cohorts and coh not in cohorts:
            continue
        for r in rs:
            seed = r.get("seed")
            if seeds and seed not in seeds:
                continue
            out.setdefault((coh, seed), []).append(r)
    return out


def alloy_tally(recs, cand, item="alloy_chip", T=150.0, rule=BOSS_RULE, mode="linked", cohorts=None):
    """150분까지: 지정 규칙의 그 품목 수령(횟수·개별 거래량), 전체 유입·소비, 기초+유입−소비 잔고. 표본별로 센 뒤 합한다."""
    per = []
    for (_coh, _seed), rs in cells(recs, cand, mode, cohorts).items():
        for r in rs:
            g = {"rule_n": 0, "rule_q": 0, "rule_amounts": [], "in": 0, "out": 0,
                 "open": (r.get("opening") or {}).get(item, 0)}
            for t, kind, cur, q, who, _cy in r["ledger"]:
                if cur != item or t > T + 1e-9:
                    continue
                if kind in ("in", "xin"):
                    g["in"] += q
                    if who == rule:
                        g["rule_n"] += 1
                        g["rule_q"] += q
                        g["rule_amounts"].append(q)
                elif kind in ("out", "xout"):
                    g["out"] += q
            g["bal"] = g["open"] + g["in"] - g["out"]
            per.append(g)
    tot = {k: sum(p[k] for p in per) for k in ("rule_n", "rule_q", "in", "out", "open", "bal")}
    tot["rule_amounts"] = [a for p in per for a in p["rule_amounts"]]
    tot["n"] = len(per)
    tot["per_sample_rule_q"] = [p["rule_q"] for p in per]
    # 증거용 표본별 거래(규칙 수령 개별량·전체 유입·소비·기초): 검증기가 이것만으로 합계를 다시 센다
    tot["samples"] = [{"rule": p["rule_amounts"], "in": p["in"], "out": p["out"], "open": p["open"]} for p in per]
    return tot


def cycle_open(recs, cand, cur, cycle="2", mode="linked", cohorts=None):
    """회차 진입 시각의 기초(앞 회차 거래 모두 반영)·진입 시각 그 회차 소비·진입 직후 잔고. 표본별 값 목록."""
    out = []
    for (_c, _s), rs in cells(recs, cand, mode, cohorts).items():
        for r in rs:
            t0 = (r.get("cycles") or {}).get(cycle)
            if t0 is None:
                continue
            opening = (r.get("opening") or {}).get(cur, 0)
            spend = 0
            for t, kind, c, q, _who, cy in r["ledger"]:
                if c != cur or t > t0 + 1e-9:
                    continue
                d = q if kind in ("in", "xin") else -q if kind in ("out", "xout") else 0
                if cy is not None and str(cy) == str(cycle) and abs(t - t0) < 1e-9:
                    if kind in ("out", "xout"):
                        spend += q
                    continue
                opening += d
            out.append({"open": opening, "out": spend, "bal": opening - spend})
    return out


def runs_needed(cum, cost, stock=0):
    """누적 지급 목록에서 재고+누적이 비용에 처음 닿는 성공 횟수(1부터). 닿지 않으면 None."""
    if stock >= cost:
        return 0
    for i, c in enumerate(cum, 1):
        if stock + c >= cost:
            return i
    return None


def merge(base, patch):
    """독립 병합(제품 merge_patch를 쓰지 않음): dict는 재귀, None은 키 삭제, 그 밖은 교체."""
    out = copy.deepcopy(base)
    for k, v in (patch or {}).items():
        if v is None:
            out.pop(k, None)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def run_pack(run_dir, cand):
    """실행 폴더의 제출 스냅숏(base_pack.json + spec 후보 패치)을 독립 병합한 후보 팩."""
    run_dir = Path(run_dir)
    base = json.loads((run_dir / "base_pack.json").read_text(encoding="utf-8"))
    spec = json.loads((run_dir / "spec.json").read_text(encoding="utf-8"))
    return merge(base, (spec["candidates"][cand] or {}).get("patch") or {})


def get(d, path, default=None):
    """'a/b/c' 경로 값."""
    for k in path.strip("/").split("/"):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d
