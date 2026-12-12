"""재화 흐름 편집기: 주기 미리보기 계산(flow/1).

기획자가 「콘텐츠 → 아이템(지급) → 콘텐츠(소모)」를 직접 연결하고, 시간에 따라 재고가 어떻게 변하는지 보는 도구다.
실제 플레이 시뮬레이션(행동 선택·성공 확률·보상 규칙)이 아니다. 화면과 결과에 「주기 미리보기」로 표시한다.

문서(flow/1)
- items: {id, name, kind(currency 공용 재화 · material 지역 재료 · progress 진행 지표), origin(지역 재료만), start(시작 재고)}
- contents: {id, name, type, region, schedule}. schedule = {"mode": "every", "every": N}(N분마다, 첫 실행 N분)
  · {"mode": "once", "at": T}(T분에 한 번) · null(주기 설정 필요 → 계산하지 않음).
- links: {id, content, item, dir: "grant"(지급) | "spend"(소모), qty: 회당 수량}. 지급·소모를 명시적으로 저장한다.
- order: 같은 시각에 재고를 나눠 쓰는 소비 콘텐츠의 정산 순서(저장된다 → 다시 열어도 같은 순서).
- horizon: 조회 기간(분). unlocks: 기존 팩에서 가져온 누적 획득·보유 해금 조건(표시만 하고 계산하지 않는다).

계산 규칙
- 0분에는 시작 재고만 있다. N분마다의 첫 실행은 N분이고, 조회 기간 끝 시각의 거래도 포함한다.
- 같은 시각: 순수 생산(소모 없는 콘텐츠)을 먼저 지급하고, 소모가 있는 콘텐츠를 order 순서로 정산한다.
- 소모 콘텐츠는 필요한 재료 중 하나라도 모자라면 그 회차 전체를 건너뛴다(부분 차감·결과 지급 없음). 부족 수량을
  기록하고 다음 예정 시각에 다시 시도한다.
- 소모가 필요한 종류(제작·구매·강화·소모)인데 소모선이 없으면 「입력 미완성」으로 실행하지 않는다(무료 제작 방지).
- 그래프·요약·시점별 상세는 모두 같은 거래 기록(ledger)과 건너뜀 기록(skips)에서 계산한다.
"""
from __future__ import annotations

import re

FORMAT = "flow/1"
KINDS = {"currency": "공용 재화", "material": "지역 재료", "progress": "진행 지표"}
# 종류: (이름, 소모선이 있어야 실행하는가)
TYPES = {
    "gather": ("채집", False), "battle": ("전투", False), "quest": ("임무", False),
    "craft": ("제작", True), "shop": ("구매", True), "upgrade": ("강화", True), "sink": ("소모", True),
}
STATUS = {"ok": "실행", "needs_schedule": "주기 설정 필요", "incomplete": "입력 미완성", "no_links": "연결 없음"}
ID_RE = re.compile(r"^[A-Za-z0-9_.:\-/]{1,80}$")
MAX_TIME = 100_000          # 분
MAX_QTY = 1_000_000
MAX_EVENTS = 200_000        # 실행 회차 합계 상한(브라우저 즉시 갱신용)
LIMITS = {"items": 500, "contents": 1000, "links": 4000}
PREVIEW_LABEL = "주기 미리보기"
PREVIEW_NOTE = ("주기 미리보기: 정해 둔 주기마다 지급·소모를 그대로 적용한 재고 계산입니다. 실제 플레이 시뮬레이션은 "
                "기존 행동 선택과 성공 보상 규칙을 그대로 씁니다.")


class FlowError(ValueError):
    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("\n".join(self.errors))


def _int(v, lo, hi, where, errs):
    if isinstance(v, bool) or not isinstance(v, int):
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        else:
            errs.append(f"{where}: 정수여야 합니다")
            return None
    if not lo <= v <= hi:
        errs.append(f"{where}: {lo}~{hi} 사이여야 합니다")
        return None
    return v


def _name(v, where, errs):
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= 60:
        errs.append(f"{where}: 이름은 1~60자")
        return None
    return v.strip()


def _id(v, where, errs, seen):
    if not isinstance(v, str) or not ID_RE.match(v):
        errs.append(f"{where}: ID는 영문·숫자·_.:-/ 1~80자")
        return None
    if v in seen:
        errs.append(f"{where}: 같은 ID가 두 번 있습니다({v})")
        return None
    seen.add(v)
    return v


def normalize(doc):
    """문서 검사·정리. 잘못된 입력은 FlowError(줄 단위 메시지). 반환: 정리된 새 문서."""
    if not isinstance(doc, dict):
        raise FlowError(["흐름 문서가 객체가 아닙니다"])
    errs = []
    if doc.get("format", FORMAT) != FORMAT:
        errs.append(f"format: {FORMAT}만 읽습니다")
    out = {"format": FORMAT, "name": _name(doc.get("name") or "새 흐름", "name", errs) or "새 흐름"}
    out["horizon"] = _int(doc.get("horizon", 60), 1, MAX_TIME, "horizon(조회 기간)", errs) or 60
    regions = doc.get("regions") or {}
    if not isinstance(regions, dict):
        errs.append("regions: 객체여야 합니다")
        regions = {}
    out["regions"] = {str(k): str(v)[:60] for k, v in regions.items() if isinstance(k, str) and ID_RE.match(k)}
    for key in ("items", "contents", "links"):
        if not isinstance(doc.get(key, []), list):
            errs.append(f"{key}: 목록이어야 합니다")
        elif len(doc.get(key, [])) > LIMITS[key]:
            errs.append(f"{key}: 최대 {LIMITS[key]}개")
    if errs:
        raise FlowError(errs)

    items, seen = [], set()
    for i, it in enumerate(doc.get("items") or []):
        w = f"items[{i}]"
        if not isinstance(it, dict):
            errs.append(f"{w}: 객체여야 합니다")
            continue
        iid = _id(it.get("id"), w, errs, seen)
        kind = it.get("kind", "currency")
        if kind not in KINDS:
            errs.append(f"{w}.kind: {', '.join(KINDS)} 중 하나")
        origin = it.get("origin") if kind == "material" else None
        if origin is not None and (not isinstance(origin, str) or not ID_RE.match(origin)):
            errs.append(f"{w}.origin: 지역 ID")
            origin = None
        x = {"id": iid, "name": _name(it.get("name"), f"{w}.name", errs), "kind": kind, "origin": origin,
             "start": _int(it.get("start", 0), 0, 10 ** 9, f"{w}.start(시작 재고)", errs) or 0}
        if it.get("source"):
            x["source"] = str(it["source"])[:120]
        items.append(x)
    item_ids = {x["id"] for x in items}

    contents, seen = [], set()
    for i, c in enumerate(doc.get("contents") or []):
        w = f"contents[{i}]"
        if not isinstance(c, dict):
            errs.append(f"{w}: 객체여야 합니다")
            continue
        cid = _id(c.get("id"), w, errs, seen)
        t = c.get("type", "gather")
        if t not in TYPES:
            errs.append(f"{w}.type: {', '.join(TYPES)} 중 하나")
        sch = c.get("schedule")
        if sch is not None:
            if not isinstance(sch, dict) or sch.get("mode") not in ("every", "once"):
                errs.append(f"{w}.schedule: {{mode: every, every: N}} 또는 {{mode: once, at: T}} 또는 null")
                sch = None
            elif sch["mode"] == "every":
                n = _int(sch.get("every"), 1, MAX_TIME, f"{w}.schedule.every(분)", errs)
                sch = {"mode": "every", "every": n} if n else None
            else:
                a = _int(sch.get("at"), 1, MAX_TIME, f"{w}.schedule.at(분, 0분은 시작 재고만)", errs)
                sch = {"mode": "once", "at": a} if a else None
        region = c.get("region")
        if region is not None and (not isinstance(region, str) or not ID_RE.match(region)):
            errs.append(f"{w}.region: 지역 ID")
            region = None
        x = {"id": cid, "name": _name(c.get("name"), f"{w}.name", errs), "type": t, "region": region, "schedule": sch}
        for k in ("source", "note"):
            if c.get(k):
                x[k] = str(c[k])[:200]
        contents.append(x)
    content_ids = {x["id"] for x in contents}

    links, seen = [], set()
    for i, l in enumerate(doc.get("links") or []):
        w = f"links[{i}]"
        if not isinstance(l, dict):
            errs.append(f"{w}: 객체여야 합니다")
            continue
        lid = _id(l.get("id"), w, errs, seen)
        if l.get("content") not in content_ids:
            errs.append(f"{w}.content: 없는 콘텐츠({l.get('content')})")
        if l.get("item") not in item_ids:
            errs.append(f"{w}.item: 없는 아이템({l.get('item')})")
        if l.get("dir") not in ("grant", "spend"):
            errs.append(f"{w}.dir: grant(지급) 또는 spend(소모)")
        x = {"id": lid, "content": l.get("content"), "item": l.get("item"), "dir": l.get("dir"),
             "qty": _int(l.get("qty"), 1, MAX_QTY, f"{w}.qty(회당 수량)", errs)}
        if l.get("source"):
            x["source"] = str(l["source"])[:200]
        links.append(x)

    order = [c for c in (doc.get("order") or []) if isinstance(c, str) and c in content_ids]
    order = list(dict.fromkeys(order)) + [c["id"] for c in contents if c["id"] not in order]
    unlocks = []
    for u in doc.get("unlocks") or []:
        if isinstance(u, dict) and u.get("item") in item_ids and u.get("content") in content_ids:
            unlocks.append({"item": u["item"], "content": u["content"], "label": str(u.get("label") or "해금 조건")[:60]})
    if errs:
        raise FlowError(errs)
    out.update(items=items, contents=contents, links=links, order=order, unlocks=unlocks)
    for k in ("study", "source"):
        if isinstance(doc.get(k), str):
            out[k] = doc[k][:120]
    return out


def content_status(c, links):
    """콘텐츠 상태: ok · needs_schedule(주기 없음) · incomplete(소모 필요 종류인데 소모선 없음) · no_links."""
    mine = [l for l in links if l["content"] == c["id"]]
    if TYPES[c["type"]][1] and not any(l["dir"] == "spend" for l in mine):
        return "incomplete"                                 # 마지막 비용선을 해제한 제작: 무료 제작을 막는다
    if not mine:
        return "no_links"
    if c["schedule"] is None:
        return "needs_schedule"
    return "ok"


def _times(sch, horizon):
    if sch["mode"] == "once":
        return [sch["at"]] if sch["at"] <= horizon else []
    return list(range(sch["every"], horizon + 1, sch["every"]))


def preview(doc):
    """주기 미리보기. 반환: 정리된 문서·콘텐츠 상태·거래 기록·건너뜀·아이템별 요약/계단 잔고/시점별 상세."""
    d = normalize(doc)
    H = d["horizon"]
    items = {x["id"]: x for x in d["items"]}
    links = d["links"]
    status = {c["id"]: content_status(c, links) for c in d["contents"]}
    by_c = {}
    for l in links:
        by_c.setdefault(l["content"], []).append(l)
    runnable = [c for c in d["contents"] if status[c["id"]] == "ok"]
    n_events = sum(len(_times(c["schedule"], H)) for c in runnable)
    if n_events > MAX_EVENTS:
        raise FlowError([f"실행 회차가 너무 많습니다({n_events}회 > {MAX_EVENTS}). 조회 기간을 줄이거나 주기를 늘리세요."])
    producers = [c["id"] for c in runnable if not any(l["dir"] == "spend" for l in by_c[c["id"]])]
    rank = {cid: i for i, cid in enumerate(d["order"])}
    consumers = sorted([c["id"] for c in runnable if c["id"] not in producers], key=rank.get)
    when = {}
    for c in runnable:
        for t in _times(c["schedule"], H):
            when.setdefault(t, set()).add(c["id"])

    bal = {i: items[i]["start"] for i in items}
    ledger, skips, runs = [], [], []
    seq = 0
    for t in sorted(when):
        due = when[t]
        for phase, ids in (("produce", producers), ("consume", consumers)):
            for cid in ids:
                if cid not in due:
                    continue
                ls = by_c[cid]
                need = {}
                for l in ls:
                    if l["dir"] == "spend":
                        need[l["item"]] = need.get(l["item"], 0) + l["qty"]
                short = [{"item": i, "need": n, "have": bal[i], "short": max(0, n - bal[i])} for i, n in need.items()]
                if any(s["short"] > 0 for s in short):
                    skips.append({"t": t, "content": cid, "needs": short})
                    runs.append({"t": t, "content": cid, "phase": phase, "ok": False})
                    continue
                runs.append({"t": t, "content": cid, "phase": phase, "ok": True})
                for kind in ("spend", "grant"):                 # 소모 먼저, 그다음 결과물 지급
                    for l in ls:
                        if l["dir"] != kind:
                            continue
                        before = bal[l["item"]]
                        delta = l["qty"] if kind == "grant" else -l["qty"]
                        bal[l["item"]] = before + delta
                        seq += 1
                        ledger.append({"seq": seq, "t": t, "content": cid, "link": l["id"], "item": l["item"],
                                       "kind": kind, "delta": delta, "before": before, "after": bal[l["item"]]})
    return {"label": PREVIEW_LABEL, "note": PREVIEW_NOTE, "doc": d, "horizon": H,
            "status": status, "settle": {"producers": producers, "consumers": consumers},
            "ledger": ledger, "skips": skips, "runs": runs, "items": summarize(d, ledger, skips)}


def summarize(d, ledger, skips):
    """아이템별 요약·계단 잔고·시점별 상세. 모두 거래 기록과 건너뜀 기록에서만 계산한다."""
    out = {}
    for it in d["items"]:
        iid = it["id"]
        rows = [r for r in ledger if r["item"] == iid]
        sk = [s for s in skips if any(n["item"] == iid for n in s["needs"])]
        times = sorted({r["t"] for r in rows} | {s["t"] for s in sk})
        bal = it["start"]
        steps, timeline = [[0, bal]], []
        for t in times:
            rt = [r for r in rows if r["t"] == t]
            before = bal
            g = sum(r["delta"] for r in rt if r["kind"] == "grant")
            s = -sum(r["delta"] for r in rt if r["kind"] == "spend")
            bal = before + g - s
            if rt:
                steps.append([t, bal])
            timeline.append({"t": t, "before": before, "grant": g, "spend": s, "after": bal,
                             "rows": [r["seq"] for r in rt],
                             "skips": [{"content": x["content"], **next(n for n in x["needs"] if n["item"] == iid),
                                        "needs": x["needs"]} for x in sk if x["t"] == t]})
        produced = sum(r["delta"] for r in rows if r["kind"] == "grant")
        consumed = -sum(r["delta"] for r in rows if r["kind"] == "spend")
        out[iid] = {"start": it["start"], "produced": produced, "consumed": consumed, "end": it["start"] + produced - consumed,
                    "steps": steps, "timeline": timeline, "skips": len(sk),
                    "short_total": sum(t["short"] for x in timeline for t in x["skips"])}
    return out


# ------------------------------------------------------------------ 기존 팩에서 가져오기

def from_pack(pack, study=None):
    """기존 성장 팩을 흐름 문서로 읽는다.

    - 재화 → 아이템(공용 재화·지역 재료·진행 지표, 원산지), 시작 재고 0.
    - 활동 → 콘텐츠(전투), 반복 지급 규칙(성공마다) → 지급선. 첫 성공·순차·조건부 지급은 반복이 아니므로 가져오지 않고
      콘텐츠 메모에 남긴다.
    - 투자(성장) → 콘텐츠(강화), 비용 → 소모선.
    - 재화 → 활동 해금(누적 획득·보유 조건)은 반복 비용이 아니다: unlocks(표시만)로 둔다.
    - 기존 팩에는 주기가 없으므로 모든 콘텐츠는 「주기 설정 필요」로 시작한다.
    """
    from . import resources
    regions = {k: (v or {}).get("name", k) for k, v in (pack.get("regions") or {}).items()}
    curs = pack.get("currencies") or {}
    items = [{"id": c, "name": v.get("name", c), "kind": resources.kind_of(pack, c),
              "origin": resources.origin_of(pack, c), "start": 0, "source": f"currencies.{c}"} for c, v in curs.items()]
    contents, links, unlocks = [], [], []
    notes = {}
    for rid, r in (pack.get("reward_rules") or {}).items():
        cid = r.get("content")
        if r.get("when", "success") != "success" or r.get("sequence") or r.get("requires"):
            notes.setdefault(cid, []).append(rid)
            continue
        for cur, n in (r.get("grant") or {}).items():
            if cur in curs and isinstance(n, int) and n > 0:
                links.append({"id": f"g:{rid}:{cur}", "content": f"c:{cid}", "item": cur, "dir": "grant", "qty": n,
                              "source": f"reward_rules.{rid}.grant.{cur}"})
    for cid, c in (pack.get("contents") or {}).items():
        x = {"id": f"c:{cid}", "name": c.get("name", cid)[:60], "type": "battle", "region": c.get("region"),
             "schedule": None, "source": f"contents.{cid}"}
        if notes.get(cid):
            x["note"] = "반복이 아닌 지급(첫 성공·순차·조건부)은 미리보기에 넣지 않음: " + ", ".join(notes[cid])
        contents.append(x)
        for u in _flat(c.get("unlock")):
            if u.get("type") in ("earned", "balance") and u.get("currency") in curs:
                unlocks.append({"item": u["currency"], "content": f"c:{cid}",
                                "label": f"{'누적 획득' if u['type'] == 'earned' else '보유'} {u.get('min')} 해금"})
    for iid, inv in (pack.get("investments") or {}).items():
        cost = {k: v for k, v in (inv.get("cost") or {}).items() if k in curs and isinstance(v, int) and v > 0}
        if not cost:
            continue
        contents.append({"id": f"i:{iid}", "name": inv.get("name", iid)[:60], "type": "upgrade", "region": None,
                         "schedule": None, "source": f"investments.{iid}"})
        for cur, n in cost.items():
            links.append({"id": f"s:{iid}:{cur}", "content": f"i:{iid}", "item": cur, "dir": "spend", "qty": n,
                          "source": f"investments.{iid}.cost.{cur}"})
    doc = {"format": FORMAT, "name": f"{(pack.get('meta') or {}).get('name') or pack.get('id') or study or '기존 팩'}"[:60],
           "horizon": 120, "regions": regions, "items": items, "contents": contents, "links": links, "unlocks": unlocks,
           "study": study, "source": f"pack:{pack.get('id') or study}"}
    return normalize(doc)


WHEN_TEXT = {"first_success": "첫 성공", "cycle_first_success": "회차 첫 성공", "success": "성공마다", "fail": "실패마다"}


def catalog(pack, study=None):
    """표에서 찾기용: 흐름 문서(from_pack)와, 반복 흐름으로 바꾸지 않는 규칙의 이유·실제 플레이 시간.

    첫 성공·회차 첫 성공·순차·조건부 지급, 성장 보유 중 지급, 별도 수령, 보유 조건(설계도·교본)은 일정한 주기의 지급·소모가
    아니므로 문서에 넣지 않고 excluded에 이유와 함께 남긴다."""
    doc = from_pack(pack, study)
    curs = pack.get("currencies") or {}
    items = pack.get("items") or {}
    nm = lambda c: (curs.get(c) or {}).get("name", c)
    excluded, info = {}, {}
    for rid, r in (pack.get("reward_rules") or {}).items():
        cid = r.get("content")
        when = r.get("when", "success")
        if when == "success" and not r.get("sequence") and not r.get("requires"):
            continue
        why = ("정해진 순서대로 바뀌는 보상이라 일정한 주기로 나타낼 수 없어요" if r.get("sequence") else
               "조건을 채웠을 때만 주는 보상이라 반복 지급으로 바꾸지 않아요" if r.get("requires") else
               f"{WHEN_TEXT.get(when, when)}에만 주는 보상이라 반복 지급으로 바꾸지 않아요")
        excluded.setdefault(f"c:{cid}", []).append({
            "rule": rid, "when": WHEN_TEXT.get(when, when), "reason": why,
            "grant": {nm(c): n for c, n in (r.get("grant") or {}).items() if c in curs},
            "items": [(items.get(i) or {}).get("name", i) for i in r.get("items") or []]})
    for iid, inv in (pack.get("investments") or {}).items():
        for cg in inv.get("grants_on") or []:
            for cid in cg.get("contents") or []:
                excluded.setdefault(f"c:{cid}", []).append({
                    "rule": f"investments.{iid}.grants_on", "when": "성장 보유 중",
                    "reason": f"성장 「{inv.get('name', iid)}」 보유 중에만 받는 보상이라 반복 지급으로 바꾸지 않아요",
                    "grant": {nm(c): n for c, n in (cg.get("grant") or {}).items() if c in curs}, "items": []})
        held = [(items.get(x.get("item")) or {}).get("name", x.get("item")) for x in _flat(inv.get("requires"))
                if x.get("type") == "item"]
        if held:
            excluded.setdefault(f"i:{iid}", []).append({
                "rule": f"investments.{iid}.requires", "when": "보유 조건", "grant": {}, "items": held,
                "reason": "가지고 있어야 하는 것이라 소모선으로 만들지 않아요(써서 없어지지 않아요)"})
    regions = {k: (v or {}).get("name", k) for k, v in (pack.get("regions") or {}).items()}
    for cid, c in (pack.get("contents") or {}).items():
        info[f"c:{cid}"] = {"minutes": c.get("minutes"), "region": regions.get(c.get("region")), "kind": c.get("kind")}
    claims = [{"id": k, "name": c.get("name", k), "grant": {nm(x): n for x, n in (c.get("grant") or {}).items() if x in curs},
               "reason": "따로 받는 보상(레벨·보급)이라 반복 지급으로 바꾸지 않아요"}
              for k, c in (pack.get("claims") or {}).items()]
    return {"doc": doc, "excluded": excluded, "info": info, "claims": claims}


def _flat(conds):
    for c in conds or []:
        if isinstance(c, dict) and c.get("type") == "any":
            yield from _flat(c.get("of"))
        elif isinstance(c, dict):
            yield c


def empty(name="새 흐름"):
    return {"format": FORMAT, "name": name, "horizon": 30, "regions": {}, "items": [], "contents": [], "links": [],
            "order": [], "unlocks": []}

