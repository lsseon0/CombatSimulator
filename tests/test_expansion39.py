"""39차 확장판 데이터 시험: 규모, 신규 재료의 공급·사용처, 96개 콘텐츠의 진입·지급, 빌드 24개(자격·구매·장착·기회·발동).

엑셀 원본(packs/workbook/last_light_expansion_39.xlsx)을 앱과 같은 경로(wbrun.compile_source)로 읽는다.
기대값(규모 수치)은 지시서 39차 §3에서 왔다. 엔진 결과는 공개 경로(GrowthSim.attempt·invest)로만 만든다."""
import copy
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from growthsim import wbrun as W  # noqa: E402
from growthsim.growth import GrowthSim  # noqa: E402
from growthsim.pack import variant_settings  # noqa: E402

import reconcile39  # noqa: E402
import verify_builds39 as VB  # noqa: E402

EXP = ROOT / "packs" / "workbook" / "last_light_expansion_39.xlsx"
_C = {}


def pack():
    if "p" not in _C:
        r = W.compile_source(EXP.read_bytes())
        assert not r["errors"], r["errors"][:3]
        _C["r"], _C["p"] = r, r["pack"]
    return _C["p"]


class Scale(unittest.TestCase):
    def test_scale_matches_spec(self):
        pack()
        s = _C["r"]["summary"]
        self.assertEqual(s["contents"], 96)
        self.assertEqual(s["kinds"], {"story": 19, "field": 20, "mission": 22, "boss": 12, "optional": 15, "endgame": 8})
        self.assertEqual(s["regions"], 4)
        self.assertEqual(s["items"], 24)
        self.assertGreaterEqual(s["growth"], 161)
        self.assertGreaterEqual(s["roadmap_stages"], 96)
        self.assertEqual(s["actors"], 12)
        self.assertGreaterEqual(s["builds"], 24)
        acts = {c.get("act") for c in pack()["contents"].values()}
        self.assertEqual(acts, set(range(1, 13)))

    def test_growth_kinds_present(self):
        inv = pack()["investments"]
        combos = [i for i in inv if ".combo" in i or ".mod." in i]
        self.assertGreaterEqual(len(combos), 36, "연계기·조건부 효과")
        self.assertEqual(len([i for i in inv if i.startswith("camp39_")]), 4, "야영지 설비")
        self.assertEqual(len([i for i in inv if i.startswith("ally39_")]), 4, "동료 지시")
        self.assertEqual(len([i for i in inv if i.startswith("long39_")]), 4, "장기 성장")

    def test_new_materials_have_two_sources_and_two_uses(self):
        """신규 재료마다 반복 공급처 2곳 이상·경쟁 사용처 2곳 이상. 보유품은 소비하지 않는다."""
        P = pack()
        import json
        base_cur = set(json.loads((ROOT / "packs" / "last_light.json").read_text(encoding="utf-8"))["currencies"])
        rep = Counter()
        for rid, r in P["reward_rules"].items():
            if r.get("when") == "success":
                for it in r.get("grant", {}):
                    rep[(it, r["content"])] += 1
        uses = Counter()
        for iid, inv in P["investments"].items():
            for it in inv.get("cost", {}):
                uses[it] += 1
        new = [c for c in P["currencies"] if c not in base_cur]
        self.assertGreaterEqual(len(new), 4)
        for it in new:
            srcs = {c for (i, c) in rep if i == it}
            self.assertGreaterEqual(len(srcs), 2, f"{it} 반복 공급처 {srcs}")
            self.assertGreaterEqual(uses[it], 2, f"{it} 사용처 {uses[it]}")
        for it in P["items"]:
            self.assertEqual(uses[it], 0, f"보유품 {it}을(를) 비용으로 소비함")


class Migration(unittest.TestCase):
    def test_base_workbook_matches_original_pack(self):
        """이관 대사: 43개·16종·지급 규칙 75·직접 지급 145·별도 수령 13·투자 효과 지급 3·성장 113·비용 228, 같은 표본 원장 같음."""
        rows, diffs, led = reconcile39.reconcile(n=2)
        got = {k: b for k, _a, b, _ok in rows}
        self.assertEqual(got, {"콘텐츠": 43, "품목(재화+보유품)": 16, "지급 규칙": 75, "직접 지급 행": 145, "별도 수령": 13,
                               "투자 효과 지급": 3, "성장": 113, "비용 행": 228})
        self.assertTrue(all(ok for *_x, ok in rows))
        self.assertEqual(diffs, [])
        self.assertTrue(all(same for _i, same in led))

    def test_non_plan_rows_are_classified(self):
        """기준판 직접 지급 145행 = 계획 적용 43 + 나머지 102(보조 지급 허용·독립 기준 필요). 미지정 0."""
        r = W.compile_source((ROOT / "packs" / "workbook" / "last_light_base_39.xlsx").read_bytes())
        c = Counter(v.get("classify") for d in r["roadmap"]["reward_meta"].values() for v in d.values())
        self.assertEqual(sum(c.values()), 145)
        self.assertEqual(c["plan"], 43)
        self.assertEqual(c["support"] + c["own_rule"] + c.get("excluded", 0), 102)
        self.assertNotIn(None, c)


class EveryContent(unittest.TestCase):
    def test_every_content_reachable_and_pays_its_success_rule(self):
        """96개 모두: 해금 조건이 실제 표본에서 열리거나(진입) 잠긴 이유가 있고, 성공하면 그 콘텐츠의 매 성공 규칙대로 받는다."""
        P = pack()
        st = variant_settings(P, settle="fixed_point")
        opened = set()
        for i in range(2):
            sim = GrowthSim(P, "expert_50", st, seed=4101, run_index=i).run()
            opened |= set(sim.unlocked)
        never = sorted(set(P["contents"]) - opened)
        self.assertLessEqual(len(never), 12, f"두 표본에서 한 번도 열리지 않은 콘텐츠: {never}")
        rules = {}
        for rid, r in P["reward_rules"].items():
            if r.get("when") == "success" and not r.get("requires"):
                rules.setdefault(r["content"], Counter()).update(r.get("grant", {}))
        self.assertEqual(len([c for c in P["contents"] if c in rules or any(
            r["content"] == c for r in P["reward_rules"].values())]), 96, "지급 규칙이 없는 콘텐츠")
        base = GrowthSim(P, "expert_50", st, seed=4101, run_index=0).run()
        for c in P["contents"]:
            if c not in rules:
                continue
            sim = copy.deepcopy(base)
            sim.unlocked.setdefault(c, sim.play)
            n = len(sim.ledger_in)
            sim.attempt(c, success=True)
            got = Counter()
            for (_t, _s, src, cur, q) in sim.ledger_in[n:]:
                if src == f"R/{c}/repeat" or (src.startswith(f"R/{c}/") and src.endswith("repeat")):
                    got[cur] += q
            for cur, q in rules[c].items():
                self.assertGreaterEqual(got[cur], q, f"{c}: 매 성공 {cur} {q} 기대, 받은 것 {dict(got)}")


class Builds(unittest.TestCase):
    def test_every_build_reaches_fire(self):
        """12명 × 빌드 2개: 자격 → 구매 → 장착 → 변형 발동 기회 → 실제 발동. 다른 변형은 미장착으로 남는다."""
        P = pack()
        res = VB.check_all(P)
        self.assertEqual(len(res), 24)
        bad = [(x["build"], x["stage"], x["why"]) for x in res if x["stage"] != "ok"]
        self.assertEqual(bad, [])
        for x in res:
            self.assertGreater(x["other_not_equipped"], 0, x["build"])
        # 같은 캐릭터의 두 빌드는 장착 변형이 다르다(복제 아님)
        by = {}
        for x in res:
            by.setdefault(x["actor"], set()).add(x["variant"])
        self.assertTrue(all(len(v) == 2 for v in by.values()), by)

    def test_resource_costs_are_payable(self):
        """자원을 쓰는 액션은 그 자원이 시작·재생·획득 중 하나로 실제로 찬다(영원히 못 쓰는 액션 금지)."""
        P = pack()
        for a, ad in P["actors"].items():
            for r, d in (ad.get("resources") or {}).items():
                need = max([x.get("cost", {}).get(r, 0) for x in P["actions"].values() if x["actor"] == a] or [0])
                if not need:
                    continue
                fill = d.get("start", 0) > 0 or d.get("regen", 0) > 0 or any(
                    x.get("gain", {}).get(r) for x in P["actions"].values() if x["actor"] == a)
                self.assertTrue(fill and d["max"] >= need, f"{a}.{r}: 최대 {d['max']} · 필요 {need} · 채우는 경로 없음")


if __name__ == "__main__":
    unittest.main()
