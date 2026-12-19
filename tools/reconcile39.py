"""이관 대사(지시서 §7-3): 기준판 엑셀(last_light_base_39.xlsx)을 앱 경로로 읽은 팩과 원래 팩(packs/last_light.json 1.2.0)을
행 수·지급·비용·별도 수령·같은 표본의 지급 원장까지 대조한다. 차이가 있으면 항목별로 남기고 조용히 버리지 않는다.

    python tools/reconcile39.py            # 표 출력, 불일치가 있으면 종료 코드 1
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from growthsim import wbrun as W  # noqa: E402
from growthsim.growth import GrowthSim  # noqa: E402
from growthsim.pack import load_pack, variant_settings  # noqa: E402


def counts(P):
    rules = P["reward_rules"]
    return {"콘텐츠": len(P["contents"]), "품목(재화+보유품)": len(P["currencies"]) + len(P["items"]),
            "지급 규칙": len(rules),
            "직접 지급 행": sum(len(r.get("grant", {})) + len(r.get("items", [])) for r in rules.values()),
            "별도 수령": len(P.get("claims", {})),
            "투자 효과 지급": sum(len(i.get("grants_on") or []) for i in P["investments"].values()),
            "성장": len(P["investments"]), "비용 행": sum(len(i.get("cost", {})) for i in P["investments"].values())}


def ledger(P, settle, idx):
    sim = GrowthSim(P, "novice_25", variant_settings(P, settle=settle), seed=4101, run_index=idx).run()
    return [(round(t, 4), src, cur, q) for (t, _s, src, cur, q) in sim.ledger_in], \
           [(round(t, 4), i, cur, q) for (t, _s, i, cur, q) in sim.ledger_out]


def reconcile(n=3):
    orig = load_pack(str(ROOT / "packs" / "last_light.json"))
    r = W.compile_source((ROOT / "packs" / "workbook" / "last_light_base_39.xlsx").read_bytes())
    assert not r["errors"], r["errors"][:3]
    P = r["pack"]
    rows = []
    a, b = counts(orig), counts(P)
    for k in a:
        rows.append((k, a[k], b[k], a[k] == b[k]))
    diffs = []
    for sect in ("contents", "reward_rules", "claims", "investments", "currencies", "items"):
        for k in sorted(set(orig[sect]) | set(P[sect])):
            x, y = orig[sect].get(k), P[sect].get(k)
            if x is None or y is None:
                diffs.append(f"{sect}.{k}: {'엑셀에 없음' if y is None else '원본에 없음'}")
                continue
            for f in ("grant", "items", "cost", "requires", "unlock", "when", "minutes", "effects", "grants_on"):
                if f in x or f in y:
                    if json.dumps(x.get(f), sort_keys=True) != json.dumps(y.get(f), sort_keys=True):
                        diffs.append(f"{sect}.{k}.{f}")
    # 같은 정산 규칙(fixed_point)·같은 표본에서 지급·소비 원장이 같아야 한다(정산 규칙 변경분은 test_roadmap39가 따로 설명)
    led = []
    for i in range(n):
        same = ledger(orig, "fixed_point", i) == ledger(P, "fixed_point", i)
        led.append((i, same))
    return rows, diffs, led


def main():
    rows, diffs, led = reconcile()
    print("| 항목 | 원본 JSON | 엑셀 기준판 | 일치 |\n|---|---:|---:|---|")
    for k, a, b, ok in rows:
        print(f"| {k} | {a} | {b} | {'예' if ok else '**아니오**'} |")
    print(f"\n필드 차이 {len(diffs)}건" + ("" if not diffs else ": " + ", ".join(diffs[:30])))
    print("같은 표본 지급·소비 원장(novice_25 · 시드 4101 · 표본 0~2): " + ", ".join(f"#{i} {'같음' if s else '다름'}" for i, s in led))
    bad = [r for r in rows if not r[3]] or diffs or [x for x in led if not x[1]]
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
