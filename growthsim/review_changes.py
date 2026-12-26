"""검토 후보의 변경점을 게임 데이터에서 자동으로 뽑는다(문서·화면 설명이 실제 오버레이와 어긋나지 않게).

python -m growthsim.review_changes [--spec packs/compare/last_light_review.json] [--markdown]

각 후보의 팩을 기준 후보(보통 기본안)와 비교해 바뀐 값을 사람이 읽는 이름으로 적는다.
후보 이름(label)은 사람이 쓴 설명이므로 그대로 믿지 않고, 변경 목록을 함께 보인다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .growth_compare import ROOT, build_packs, load_spec

_MISSING = object()
WHEN = {"first_success": "최초 성공", "success": "반복(성공마다)", "cycle_first_success": "회차마다 첫 성공",
        "success_count_after": "조건부 1회"}


def diff(base, new, path=()):
    """두 팩의 바뀐 값(경로·이전·이후). 목록은 통째로 비교한다."""
    out = []
    if isinstance(base, dict) and isinstance(new, dict):
        for k in list(base) + [k for k in new if k not in base]:
            out += diff(base.get(k, _MISSING), new.get(k, _MISSING), path + (str(k),))
    elif base != new:
        out.append((path, None if base is _MISSING else base, None if new is _MISSING else new))
    return out


def _name(pack, coll, key):
    return ((pack.get(coll) or {}).get(key) or {}).get("name", key)


def describe_change(base, new, path, before, after):
    """경로 하나를 사람이 읽는 문장으로. 모르는 경로는 경로 그대로."""
    p = list(path)
    if len(p) >= 4 and p[0] == "reward_rules" and p[2] == "grant":
        rid, cur = p[1], p[3]
        r = base["reward_rules"].get(rid) or new["reward_rules"].get(rid) or {}
        when = WHEN.get(r.get("when"), r.get("when", ""))
        return (f"{_name(new, 'contents', r.get('content'))} {when} 보상 {_name(new, 'currencies', cur)} "
                f"{before if before is not None else 0} → {after if after is not None else 0}")
    if len(p) >= 4 and p[0] == "investments" and p[2] == "cost":
        return (f"{_name(new, 'investments', p[1])} 비용 {_name(new, 'currencies', p[3])} "
                f"{before if before is not None else 0} → {after if after is not None else 0}")
    if len(p) == 2 and p[0] == "investments":
        return f"성장 {'추가' if before is None else '삭제' if after is None else '변경'}: {_name(new if after else base, 'investments', p[1])}"
    return f"{'.'.join(p)}: {json.dumps(before, ensure_ascii=False)} → {json.dumps(after, ensure_ascii=False)}"


def candidate_changes(spec_path):
    spec = load_spec(spec_path)
    packs = build_packs(spec)
    base_k = spec.get("baseline") or next(iter(spec["candidates"]))
    base = packs[base_k][1]
    out = {}
    for k, c in spec["candidates"].items():
        pk = packs[k][1]
        rows = [describe_change(base, pk, *d) for d in diff(base, pk) if d[0][:1] != ("pack",)]
        out[k] = {"label": c.get("label", k), "changes": rows, "overlays": c.get("overlays") or []}
    return base_k, out


MARK_BEGIN = "<!-- 자동 추출: python -m growthsim.review_changes --markdown -->"
MARK_END = "<!-- 자동 추출 끝 -->"


def markdown(spec_path):
    base_k, ch = candidate_changes(spec_path)
    lines = [MARK_BEGIN, "", f"| 후보 | 기준({base_k}) 대비 실제 변경 |", "|---|---|"]
    for k, d in ch.items():
        lines.append(f"| {k} | {'<br>'.join(d['changes']) or '변경 없음(기준)'} |")
    lines += ["", MARK_END]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="검토 후보 변경점 자동 추출")
    ap.add_argument("--spec", default=str(ROOT / "packs" / "compare" / "last_light_review.json"))
    ap.add_argument("--markdown", action="store_true")
    a = ap.parse_args(argv)
    if a.markdown:
        print(markdown(Path(a.spec)))
    else:
        print(json.dumps(candidate_changes(Path(a.spec))[1], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
