"""48차 첫 회차 성장 템포: 저장된 표본 기록(거래 원장·상태 전이·활동)만으로 챕터별 목표 달성 시각·시점 성장 수준·수지·원인을 집계한다.

계산 계약
- 평가만 한다. 플레이어 행동·재화 흐름을 바꾸지 않는다(기준을 고치면 같은 표본을 다시 평가한다).
- 분모 N = 시작 배정 전체. 챕터에 못 들어간 표본, 기한 안에 못 이룬 표본도 N에 남는다. 진입자 기준 값은 따로 준다.
- 분위 시간 = 누적 달성자 수가 ceil(q×N)에 처음 도달한 분. 닿지 못하면 「기간 내 미도달」(None). 달성자끼리의 분위를 쓰지 않는다.
- 평균은 전원 달성일 때만 전체 평균. 아니면 달성자 평균과 n/N을 함께 준다(미달을 0이나 마지막 분으로 채우지 않는다).
- 복수 필수 목표는 같은 표본에서 모두 동시에 충족한 첫 시각을 쓴다(개별 P90의 합·최댓값이 아니다).
- 같은 분에 일어난 일은 거래 순번대로 본다(+7 직후 하락이면 최초 달성은 있고 현재 보유는 아니다).
- 시간 축 3개: play 누적 플레이 분(대기 제외) · clock 누적 접속 분(대기 포함, 원장의 분) · day 달력 경과일.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter, OrderedDict, defaultdict
from datetime import timedelta

from . import econ as E
from .economy_rules import clock_of, in_term, in_tries
from .pack import describe, level_need

CALC = "tempo-6"            # 52차(6): 켠 강화 방식이 시도에 넣는 쿠폰·보조재를 「쓸 곳 없는 재고」로 세지 않는다. 시각·분위수·수지·막힌 까닭은 5와 같다
EPS = 1e-6
BASES = OrderedDict([("play", "누적 플레이 분"), ("clock", "누적 접속 분(대기 포함)"), ("day", "경과일")])
QS = (("p50", 0.5), ("p90", 0.9), ("p95", 0.95))
CAUSES = OrderedDict([
    ("prereq", "선행 조건 미충족"), ("supply", "공급 부족"), ("compete", "선택 소비"), ("limit", "입장 한도"), ("fail", "강화 실패"),
    ("stop", "투자 정책상 보류"), ("nodata", "데이터 누락(획득처 없음)"), ("obs", "관측 기간 부족"), ("order", "같은 시각 처리 순서"),
    ("gate", "입장 능력치 부족"), ("wallet", "귀속 골드로 살 수 없음")])       # 51차: 능력치 입장 조건·지갑이 있는 원본에서만 나온다
STATES = OrderedDict([("in_time", "기한 내 달성"), ("late", "기한 뒤 달성"), ("cycle_end", "첫 회차 종료까지 미달"),
                      ("window", "관측 기간 부족"), ("tech", "기술적 중단")])
NONE, GONE = "none", "gone"            # 미보유 / 상위 장비로 교체되어 사라짐


# ---------------------------------------------------------------- 분위수·평균(단독 시험 대상)
def rank(q, n):
    """누적 달성자 수가 처음 닿아야 하는 인원 = ceil(q×N)."""
    return max(1, int(math.ceil(q * n - 1e-9)))


def time_stats(times, n, lost=()):
    """달성 시각 목록(달성자만), 시작 배정 N, 중도 관측 손실 표본의 마지막 관측 시각들 → 평균·P50·P90·P95.

    lost = 달성하지 못한 채 관측이 끝난(또는 기술적으로 멈춘) 표본의 마지막 관측 시각. 그 표본이 관측이 끝난 직후 달성했다고
    보아도 분위 시각이 그대로면 확정, 달라지면 「판정 유보」(held)로 표시한다."""
    ts = sorted(times)
    out = {"n": n, "achieved": len(ts), "full": bool(n) and len(ts) == n,
           "mean": (sum(ts) / len(ts)) if ts else None, "lost": len(lost), "min": ts[0] if ts else None,
           "max": ts[-1] if ts else None}
    early = sorted(ts + sorted(lost)) if lost else None
    for k, q in QS:
        r = rank(q, n) if n else 0
        v = ts[r - 1] if r and len(ts) >= r else None
        out[k] = v
        if lost and v is not None:
            out[k + "_held"] = early[r - 1] < v - EPS
    return out


def cum_curve(times):
    """누적 달성 곡선 [[시각, 누적 인원]] (같은 시각은 한 점)."""
    out = []
    for i, t in enumerate(sorted(times), 1):
        if out and abs(out[-1][0] - t) <= EPS:
            out[-1][1] = i
        else:
            out.append([round(t, 4), i])
    return out


def value_stats(counts):
    """성장치 분포 {값: 표본 수} → 평균(보유자)·P10·P50·P90. 미보유는 가장 낮은 값으로 줄 세우고, 교체되어 사라진 표본은 뺀다."""
    num = sorted((float(v), c) for v, c in counts.items() if v not in (NONE, GONE))
    none, gone = counts.get(NONE, 0), counts.get(GONE, 0)
    n = sum(c for _v, c in num)
    tot = n + none
    out = {"n": n, "none": none, "gone": gone, "mean": (sum(v * c for v, c in num) / n) if n else None}
    for k, q in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9)):
        out[k] = None
        if tot:
            r, acc = rank(q, tot), none
            if r <= none:
                out[k] = NONE
                continue
            for v, c in num:
                acc += c
                if acc >= r:
                    out[k] = v
                    break
    return out


def satisfied(value, op, ref):
    if value is None or value in (NONE, GONE) or ref is None:
        return False
    if op == "le":
        return value <= ref + EPS
    if op == "eq":
        return abs(value - ref) <= EPS
    return value >= ref - EPS


# ---------------------------------------------------------------- 평가 규격
def spec_of(tempo, pack):
    """엑셀의 챕터·성장 기준 → 평가 규격(기준 순서, 챕터 번호, 묶음). 실행 팩은 이름·적용 여부 확인에만 쓴다."""
    chapters = [dict(c) for c in tempo.get("chapters") or []]
    pos = {c["key"]: i for i, c in enumerate(chapters)}
    ix = index_of(pack)
    actors = list((pack.get("actors") or {}))
    events = {m["id"] for m in pack.get("milestones") or []}
    crit = []
    for c in tempo.get("criteria") or []:
        if c.get("chapter") not in pos:
            continue
        d = dict(c, ch=pos[c["chapter"]], char=None if c.get("scope") == "account" else
                 (c.get("actor") or (actors[0] if len(actors) == 1 else None)))
        d["unset"] = c.get("value") is None
        d["off"] = c["kind"] == "target" and c["measure"] not in ix["targets"] or \
            c["kind"] == "once" and c["measure"] not in pack["investments"] or \
            c["kind"] == "event" and c["measure"] not in events          # 51차: 꺼진 성장의 단계를 보던 사건은 이 조건에 없다
        crit.append(d)
    crit.sort(key=lambda d: (d["ch"], d["order"]))
    comps = []
    for i, ch in enumerate(chapters):
        req = [j for j, c in enumerate(crit) if c["ch"] == i and c["need"] == "required" and not c["unset"] and not c["off"]]
        groups = OrderedDict()
        for j in req:
            if crit[j].get("bundle"):
                groups.setdefault(crit[j]["bundle"], []).append(j)
        for nm, mem in groups.items():
            if len(mem) > 1 and mem != req:
                comps.append(_comp(f"{ch['key']}:{nm}", nm, i, mem, crit, False))
        if req:
            comps.append(_comp(f"{ch['key']}:*", "필수 기준 전체", i, req, crit, True))
    from . import journey as J
    return {"chapters": chapters, "criteria": crit, "comps": comps, "steps": J.order_of(crit)}


def _same(vals):
    vs = set(vals)
    return vals[0] if len(vs) == 1 else None


def _comp(key, name, ch, mem, crit, whole):
    plans = [crit[j].get("plan") for j in mem]
    return {"key": key, "name": name, "ch": ch, "members": mem, "whole": whole,
            "plan": max(plans) if all(p is not None for p in plans) else None,
            "rate": _same([crit[j].get("rate") for j in mem]), "p90_max": _same([crit[j].get("p90_max") for j in mem]),
            "p95_max": _same([crit[j].get("p95_max") for j in mem])}


def _reserve_order(pack):
    """비용을 남겨 두고 투자하는 정책(투자 시점 reserve)이면 투자 순서, 아니면 빈 목록."""
    d = pack["policies"].get("defaults") or {}
    if d.get("timing") != "reserve":
        return []
    return list((pack["policies"].get("investment_priority") or {}).get(d.get("priority")) or [])


def index_of(pack):
    """팩에서 성장 대상·장비 제작·품목 분류·획득처 조회표를 만든다(대상 키·장비 키는 데이터에서만 읽는다)."""
    from . import journey as J
    inv = pack["investments"]
    targets, of, makes = OrderedDict(), {}, {}
    for iid, d in inv.items():
        tk, s = d.get("growth_target"), d.get("growth_stage")
        if d.get("makes_gear"):
            makes.setdefault(d["makes_gear"], iid)
        if tk is None:
            continue
        of[iid] = (tk, int(s))
        t = targets.setdefault(tk, {"stages": {}, "gear": None, "name": None})
        t["stages"][int(s)] = iid
        for c in d.get("requires") or []:
            if c.get("type") == "gear" and c.get("gear") != d.get("consumes_gear"):
                t["gear"] = c["gear"]
    for t in targets.values():
        t["start"] = min(t["stages"]) - 1
        t["max"] = max(t["stages"])
    cur = pack["currencies"]
    prog = {k for k, v in cur.items() if v.get("kind") == "progress"}
    lv = (pack.get("levels") or {}).get("currency")
    if lv:
        prog.add(lv)
    rules = defaultdict(list)                 # 품목 → 이 품목을 주는 (지급 규칙, 콘텐츠, 한도)
    for rid, r in pack["reward_rules"].items():
        its = set(r.get("grant") or {})
        for d in r.get("draws") or []:
            its |= set(d.get("grant") or {})
        for it in its:
            rules[it].append((rid, r["content"], r.get("limit")))
    convs = defaultdict(list)
    for ck, c in (pack.get("conversions") or {}).items():
        if c.get("trigger") == "off":
            continue
        its = set(c.get("outputs") or {})
        for d in c.get("draws") or []:
            its |= set(d.get("grant") or {})
        for it in its:
            convs[it].append((ck, c.get("limit")))
    shut = {k for k, c in pack["contents"].items() if any(u.get("type") == "cycle" and (u.get("min") or 0) >= 999 for u in c.get("unlock") or [])}
    claims = defaultdict(list)                # 품목 → 이 품목을 주는 수령(임무·미션·달성 보상). 꺼 둔 콘텐츠를 이겨야 하는 것은 뺀다
    for cid, c in (pack.get("claims") or {}).items():
        if not any(q.get("type") == "cleared" and q.get("content") in shut for q in c.get("requires") or []):
            for it in set(c.get("grant") or {}).union(*(c.get("choose") or [])):
                claims[it].append(cid)
    return {"targets": targets, "of": of, "makes": makes, "progress": prog, "level_cur": lv, "rules": rules, "convs": convs, "claims": claims,
            "stops": set(pack["policies"].get("invest_stops") or []), "spends": _spends(pack),
            "reserve": _reserve_order(pack), "clock": clock_of(pack), "alias": _alias(pack), "gates": _gates(pack),
            "off_content": shut,
            "journey": J.index_of(pack),
            "days_per_week": int((pack.get("calendar") or {}).get("days_per_week") or 7),
            "per_day": int((pack.get("calendar") or {}).get("sessions_per_day") or 1)}


def _alias(pack):
    """귀속 재화 → 함께 쓰는 일반 재화. 비용·부족을 볼 때 두 지갑을 합쳐 센다(원장은 지갑마다 따로 남는다)."""
    w = pack.get("wallets")
    return {w["bound"]: w["free"]} if w and w.get("on", True) is not False else {}


def _gates(pack):
    """콘텐츠 → [(능력치, 최소)] 판정에 쓰는 줄만. 판정을 끈 실행이면 비어 있다."""
    if pack["policies"].get("entry_gate", True) is False:
        return {}
    return {c: g for c, d in pack["contents"].items() if (g := [(e["stat"], e["min"]) for e in d.get("entry") or [] if e.get("use", True)])}


# ---------------------------------------------------------------- 표본 하나의 시간·상태
class Line:
    """표본 기록 → 시간 축과 상태 전이 순서. 사건 목록 ev = [(거래 순번, 접속 분, 플레이 분, 일, 종류, 캐릭터, 대상, 부가)]."""

    def __init__(self, rec, pack, ix):
        self.rec, self.pack, self.ix, self._claimed = rec, pack, ix, None
        acts = rec.get("acts") or []
        self.acts = acts
        self.a_end, self.a_cum, tot = [], [], 0.0
        for a in acts:
            tot += a[1]
            self.a_end.append(round(a[0] + a[1], 4))
            self.a_cum.append(tot)
        self.ses = rec.get("ses") or [0.0]
        pos = (rec.get("rules") or {}).get("ses_pos") or []    # 51차: 접속마다 시작할 때의 [원장 줄 수, 상태 전이 수]
        self.tx_pos, self.gl_pos = [x[0] for x in pos], [x[1] for x in pos]
        end = rec.get("end") or {}
        self.clock_end = float(end.get("actual") if end.get("actual") is not None else rec.get("play") or 0.0)
        self.reason = end.get("reason")
        cut = rec.get("cut")
        self.cut_play = max(0.0, self.clock_end - cut["start"]) if cut and cut.get("start") is not None else 0.0
        self.play_end = tot + self.cut_play
        self.day_end = self.day(self.clock_end)
        ev = []
        lc = ix["level_cur"]
        if lc:
            lv0, acc = (pack["levels"].get("base", 1)), 0
            th = pack["levels"]["thresholds"]
            k = 0
            for n, (t, kind, _s, cur, q, a, _cy) in enumerate(rec["tx"], 1):
                if kind == 0 and cur == lc:
                    acc += q
                    while k < len(th) and acc >= th[k]:
                        k += 1
                        ev.append((n, 0, float(t), "level", a, lv0 + k, None, self.day_tx(n - 1, t)))
        for j, g in enumerate(rec.get("glog") or []):
            day = self.day(g[1]) if not pos else (max(1, bisect_right(self.gl_pos, j)) - 1) // ix["per_day"] + 1
            ev.append((g[0], j + 1, float(g[1]), g[3], g[2], g[4], g[5], day))
        ev.sort(key=lambda x: (x[0], x[1]))
        self.ev = [(p, c, self.play(c), day, kind, a, key, ex) for (p, _j, c, kind, a, key, ex, day) in ev]
        self.events = {}
        for j, e in enumerate(self.ev):
            if e[4] == "event" and e[6] not in self.events:
                self.events[e[6]] = j

    def play(self, clock):
        """접속 분 → 대기를 뺀 누적 플레이 분(그 시각까지 끝난 활동의 소요 분 합)."""
        i = bisect_right(self.a_end, clock + 1e-4)
        return self.a_cum[i - 1] if i else 0.0

    def day(self, clock):
        """접속 분 → 경과일(1일차부터). 활동이 끝난 순간이면 그 활동의 접속일."""
        i = bisect_right(self.a_end, clock + 1e-4)
        if i and abs(self.a_end[i - 1] - clock) <= 1e-3:
            s = self.acts[i - 1][5]
        else:
            s = max(1, bisect_right(self.ses, clock + 1e-4))
        return (int(s) - 1) // self.ix["per_day"] + 1

    def ses_tx(self, n):
        """원장 n번째 줄(0부터)이 일어난 접속 번호. 접속하자마자 받은 줄은 전날의 끝과 분이 같아도 새 접속에 속한다."""
        return max(1, bisect_right(self.tx_pos, n)) if self.tx_pos else None

    def claimed(self):
        """수령 키 → 받은 원장 줄 [(줄 번호, 접속 분)]. 막힌 까닭을 볼 때만 쓰므로 처음 물을 때 만든다."""
        if self._claimed is None:
            self._claimed, cl = {}, self.pack.get("claims") or {}
            for i, (t, k, src, *_rest) in enumerate(self.rec["tx"]):
                if k == 0 and src in cl:
                    self._claimed.setdefault(src, []).append((i, t))
        return self._claimed

    def day_tx(self, n, clock):
        s = self.ses_tx(n)
        return self.day(clock) if s is None else (s - 1) // self.ix["per_day"] + 1

    def wall(self, clock, ses):
        """접속 분과 접속 번호 → 실제 시각(시작 날짜 0시부터 센 분). 실제 시각 달력이 있는 원본에서만 쓴다."""
        return self.ix["clock"].wall(ses, clock - self.ses[min(ses, len(self.ses)) - 1])

    def at(self, j):
        e = self.ev[j]
        return [round(e[2], 4), round(e[1], 4), e[3]]

    def tracks(self, wants):
        """측정 대상별 값 변화 {(종류, 대상, 캐릭터): [(사건 순번, 값)]}. 값: 수 / NONE 미보유 / GONE 상위 교체로 사라짐."""
        ix, out, by = self.ix, {}, defaultdict(list)
        for key in wants:
            kind, m, char = key
            if kind == "target":
                t = ix["targets"].get(m)
                v = None if t is None else (NONE if t["gear"] else float(t["start"]))
                out[key] = [(-1, v)]
                if t is None:
                    continue
                for iid in t["stages"].values():
                    by[("inv", iid)].append(key)
                if t["gear"]:
                    by[("gear", t["gear"])].append(key)
            elif kind == "once":
                out[key] = [(-1, NONE)]
                by[("inv", m)].append(key)
            elif kind == "event":
                out[key] = [(-1, 0.0)]
                by[("event", m)].append(key)
            else:
                out[key] = [(-1, float((self.pack.get("levels") or {}).get("base", 1)))]
                by[("level", None)].append(key)

        def put(key, j, v):
            tr = out[key]
            if tr[-1][1] != v:
                tr.append((j, v))
        for j, (_p, _c, _pl, _d, kind, a, k, ex) in enumerate(self.ev):
            if kind == "ok":
                who = ex if isinstance(ex, str) else a
                for key in by.get(("inv", k), ()):
                    if key[2] in (None, who):
                        put(key, j, float(ix["of"][k][1]) if key[0] == "target" else 1.0)
            elif kind in ("fail", "reset"):
                for u in ex or []:
                    for key in by.get(("inv", u), ()):
                        if key[2] in (None, a):
                            if key[0] == "once":
                                put(key, j, NONE)
                            else:
                                s = float(ix["of"][u][1]) - 1
                                now = out[key][-1][1]
                                if now not in (NONE, GONE) and s < now:
                                    put(key, j, s)
            elif kind in ("gear", "ungear"):
                for key in by.get(("gear", k), ()):
                    if key[2] in (None, a):
                        put(key, j, float(ix["targets"][key[1]]["start"]) if kind == "gear" else GONE)
            elif kind == "event":
                for key in by.get(("event", k), ()):
                    put(key, j, 1.0)
            elif kind == "level":
                for key in by.get(("level", None), ()):
                    put(key, j, float(k))
        return out


def _value_at(track, j):
    """사건 순번 j까지 반영한 값."""
    lo, hi = 0, len(track)
    while lo < hi:
        mid = (lo + hi) // 2
        if track[mid][0] <= j:
            lo = mid + 1
        else:
            hi = mid
    return track[lo - 1][1]


class Snap:
    """한 시점(사건 순번 j, 거래 순번 pos까지)의 보유·성장·진행 상태. 원인 진단과 비용 계산에 쓴다."""

    def __init__(self, line, clock, j, pos):
        self.line, self.clock, self.j, self.pos = line, clock, j, pos
        self.play, self.day = line.play(clock), line.day(clock)
        self.ses = max(line.ses_tx(pos - 1) if pos else 1, int(line.acts[k - 1][5]) if (k := bisect_right(line.a_end, clock + 1e-4)) else 1) if line.tx_pos else None
        self.bal = Counter(line.rec.get("open") or {})
        self.earned = Counter()
        for (t, k, src, cur, q, _a, _cy) in line.rec["tx"][:pos]:
            if k == 0:
                self.bal[cur] += q
                if not E.is_conv(line.pack, src):
                    self.earned[cur] += q
            else:
                self.bal[cur] -= q
        self.raw = Counter(self.bal)                          # 지갑마다의 잔고
        for b, f in line.ix["alias"].items():
            self.bal[f] += self.bal.pop(b, 0)
            self.earned[f] += self.earned.pop(b, 0)
        self.done, self.gear, self.lost, self.events, self.worn = set(), set(), set(), set(), {}
        for (_p, _c, _pl, _d, kind, _a, key, ex) in line.ev[:j + 1]:
            if kind == "ok":
                self.done.add(key)
            elif kind in ("fail", "reset"):
                self.done -= set(ex or [])
            elif kind == "gear":
                self.gear.add(key)
            elif kind == "ungear":
                self.gear.discard(key)
                self.lost.add(key)
            elif kind == "event":
                self.events.add(key)
            elif kind == "equip":
                self.worn[ex] = key
        self.cleared = {a[2] for a, e in zip(line.acts, line.a_end) if a[3] and e <= clock + 1e-4}

    def stat(self, st):
        """장착한 장비의 기본값 + 그 장비에 붙은(또는 장비와 무관한) 끝난 성장의 효과 합."""
        pack, on = self.line.pack, set(self.worn.values())
        return sum(e["value"] for g in on for e in (pack.get("gear") or {}).get(g, {}).get("effects") or [] if e["stat"] == st) + \
            sum(e["value"] for i in self.done if i in pack["investments"] for e in pack["investments"][i].get("effects") or []
                if e.get("stat") == st and (e.get("gear") is None or e["gear"] in on))

    def met(self, c):
        t = c["type"]
        if t == "level":
            return self.earned[self.line.ix["level_cur"]] >= level_need(self.line.pack, c["min"])
        if t == "cleared":
            return c["content"] in self.cleared
        if t == "gear":
            return c["gear"] in self.gear
        if t == "invested":
            return c["investment"] in self.done
        if t == "milestone":
            return c["milestone"] in self.events
        if t == "earned":
            return self.earned[c["currency"]] >= c["min"]
        if t == "balance":
            return self.bal[c["currency"]] >= c["min"]
        if t == "play_minutes":
            return self.clock >= c["min"] - EPS
        if t == "any":
            return any(self.met(x) for x in c.get("of") or [])
        if t == "cycle":
            return (c.get("min") or 1) <= 1
        return True


def steps_to(snap, kind, m, value):
    """현재 상태에서 기준까지 남은 투자 목록(필요한 장비 제작 포함, 순서대로). 이미 충족하면 빈 목록, 갈 수 없으면 None."""
    ix, inv = snap.line.ix, snap.line.pack["investments"]
    out, seen = [], set()

    def gear(g):
        if g in snap.gear or g in seen:
            return True
        seen.add(g)
        iid = ix["makes"].get(g)
        if iid is None or g in snap.lost:
            return False
        use = inv[iid].get("consumes_gear")
        if use and not gear(use):
            return False
        out.append(iid)
        return True
    if kind == "once":
        return [] if m in snap.done else [m]
    t = ix["targets"].get(m)
    if t is None:
        return None
    if kind != "target" or value is None:
        return None
    fresh = bool(t["gear"]) and t["gear"] not in snap.gear
    if t["gear"] and not gear(t["gear"]):
        return None
    for s in range(t["start"] + 1, int(value) + 1):
        iid = t["stages"].get(s)
        if iid is None:
            return None
        if fresh or iid not in snap.done:
            if inv[iid].get("consumes_gear") and not gear(inv[iid]["consumes_gear"]):
                return None
            out.append(iid)
    return out


def cost_of(pack, iids):
    c = Counter()
    for i in iids or []:
        c.update({k: v for k, v in (pack["investments"][i].get("cost") or {}).items() if v})
    return c


# ---------------------------------------------------------------- 원인 진단(표본 하나, 한 시점)
def diagnose(snap, since, required, crit):
    """기준을 못 이룬 표본의 다음 투자 조건에서 원인을 고른다. 여러 개일 수 있다(중복 허용).
    since = 비교 구간의 시작 (거래 순번, 접속 분). required = 필수 기준이 쓰는 대상 집합(나머지 소비는 선택 소비).
    반환 [(원인, 설명, 품목 또는 None, 부족량 또는 None)]"""
    line, pack, ix = snap.line, snap.line.pack, snap.line.ix
    out, seen = [], set()
    if crit["kind"] == "level":
        return [("prereq", f"레벨 {crit['value']:g}", ix["level_cur"], None)]
    if crit["kind"] == "event":
        m = next((x for x in pack.get("milestones") or [] if x["id"] == crit["measure"]), None)
        todo = [("cond", c) for c in (m or {}).get("when") or []]
    else:
        st = steps_to(snap, crit["kind"], crit["measure"], crit["value"])
        if st is None:
            g = (ix["targets"].get(crit["measure"]) or {}).get("gear")
            return [("prereq", "이미 상위 장비로 교체해 이 장비는 더 키울 수 없음" if g in snap.lost else
                     "필요한 장비가 없고 만들 길도 없음", None, None)]
        if not st:
            return [("order", "조건은 갖춤(같은 시각 정산 순서)", None, None)]
        todo = [("inv", st[0])]
    names = {k: v["name"] for k, v in pack["currencies"].items()}
    spent = None
    guard = 0
    while todo and guard < 60:
        guard += 1
        kind, x = todo.pop()
        if kind == "cond":
            if snap.met(x):
                continue
            t = x["type"]
            if t == "level":
                need = level_need(pack, x["min"]) - snap.earned[ix["level_cur"]]
                out.append(("prereq", describe(x, pack), ix["level_cur"], need))
            elif t == "cleared":
                c = x["content"]
                un = [u for u in pack["contents"][c].get("unlock") or [] if not snap.met(u)]
                gap = [] if un else [(st, n - snap.stat(st)) for st, n in ix["gates"].get(c, ()) if snap.stat(st) < n]
                if un and c not in seen:
                    seen.add(c)
                    todo += [("cond", u) for u in un]
                elif gap and c not in seen:
                    # 해금은 됐지만 능력치가 모자라다: 그 능력치를 올릴 다음 투자의 부족을 이어서 본다
                    seen.add(c)
                    nm = ", ".join((pack["stats"][st].get("name") or st) for st, _n in gap)
                    out.append(("gate", f"{pack['contents'][c]['name']} 입장 {nm}", None, max(n for _s, n in gap)))
                    todo += [("inv", i) for i in _raisers(snap, {st for st, _n in gap})[:1]]
                elif c not in seen or not un:
                    out.append(("prereq", f"{pack['contents'][c]['name']} 미완료", None, None))
            elif t == "gear":
                i = ix["makes"].get(x["gear"])
                todo.append(("inv", i)) if i else out.append(("prereq", describe(x, pack), None, None))
            elif t == "invested":
                todo.append(("inv", x["investment"]))
            elif t == "milestone":
                m = next((q for q in pack.get("milestones") or [] if q["id"] == x["milestone"]), None)
                todo += [("cond", c) for c in (m or {}).get("when") or []]
            else:
                out.append(("prereq", describe(x, pack), None, None))
            continue
        iid = x
        if iid in seen or iid in snap.done:
            continue
        seen.add(iid)
        inv = pack["investments"][iid]
        if iid in ix["stops"]:
            out.append(("stop", f"{inv['name']}은(는) 행동 목표 단계 밖", None, None))
            continue
        un = [c for c in inv.get("requires") or [] if not snap.met(c)]
        if un:
            # 같은 대상의 앞 단계가 먼저면 그 단계의 부족을 본다
            todo += [("cond", c) for c in un]
            continue
        lack = {c: n - snap.bal[c] for c, n in (inv.get("cost") or {}).items() if n > snap.bal[c]}
        if not lack:
            held = _held(snap, iid)
            out += [("stop", f"{names[c]} → {who} 몫으로 남겨 둠", c, n) for c, n, who in held] or \
                [("order", f"{inv['name']} 결제 가능(같은 시각 정산 순서)", None, None)]
            continue
        if spent is None:
            spent = _spend_since(snap, since, required)
        for cur, n in lack.items():
            src = [r for r in ix["rules"].get(cur, ()) if r[1] not in ix["off_content"]]
            if not src and not ix["convs"].get(cur) and not ix["claims"].get(cur):
                out.append(("nodata", names[cur], cur, n))
                continue
            out.append(("supply", names[cur], cur, n))
            if _free_only(snap, cur):
                out.append(("wallet", names[cur], cur, n))
            opt, failed = spent
            if opt[cur] and sum(opt[cur].values()) >= n:
                who = max(opt[cur].items(), key=lambda kv: (kv[1], kv[0]))[0]
                out.append(("compete", f"{names[cur]} ← {who}", cur, sum(opt[cur].values())))
            if failed[cur] >= n:
                out.append(("fail", names[cur], cur, failed[cur]))
            if _exhausted(snap, cur):
                out.append(("limit", names[cur], cur, n))
    return out


def _raisers(snap, stats):
    """지금 입은 장비에 붙어 이 능력치를 올리는, 아직 안 했고 할 단계인 투자(투자 순서대로)."""
    pack, ix, on = snap.line.pack, snap.line.ix, set(snap.worn.values())
    order = ix["reserve"] or list(pack["investments"])
    return [i for i in order if i in pack["investments"] and i not in snap.done and i not in ix["stops"] and
            any(e.get("stat") in stats and (e.get("gear") is None or e["gear"] in on) for e in pack["investments"][i].get("effects") or [])]


def _free_only(snap, cur):
    """그 품목을 사는 길이 있고 두 지갑을 합치면 살 수 있지만, 일반 재화만으로는 모자라 막혔는가."""
    pack = snap.line.pack
    for ck, _lim in snap.line.ix["convs"].get(cur, ()):
        c = pack["conversions"][ck]
        if c.get("pay") == "free" and all(snap.bal[x] >= q for x, q in c["inputs"].items()) and any(snap.raw[x] < q for x, q in c["inputs"].items()):
            return True
    return False


def _held(snap, iid):
    """값은 치를 수 있지만 앞 순서 성장의 비용을 남기려고 미룬 투자인가: [(품목, 더 모아야 하는 양, 그 몫이 가장 큰 성장 대상의 다음 투자)].
    앞 순서 = 투자 순서에서 먼저이고, 아직 안 했고, 할 단계이며, 앞 단계 말고는 조건을 갖춘 투자(엔진의 비용 보호 규칙과 같다)."""
    pack, ix = snap.line.pack, snap.line.ix
    if iid not in ix["reserve"]:
        return []
    inv, prot, keep, first = pack["investments"], set(), defaultdict(Counter), {}
    for h in ix["reserve"]:
        if h == iid:
            break
        if h in snap.done or h in ix["stops"]:
            continue
        if all(c["type"] == "invested" and c["investment"] in prot for c in inv[h].get("requires") or [] if not snap.met(c)):
            prot.add(h)
            t = ix["of"].get(h, (h,))[0]
            first.setdefault(t, inv[h]["name"])
            for c, n in (inv[h].get("cost") or {}).items():
                keep[c][t] += n
    out = []
    for c, n in (inv[iid].get("cost") or {}).items():
        need = sum(keep[c].values()) + n - snap.bal[c]
        if n > 0 and keep[c] and need > 0:
            out.append((c, need, first[max(keep[c].items(), key=lambda kv: kv[1])[0]]))
    return out


def _spend_since(snap, since, required):
    """구간 시작 뒤의 선택 소비 {품목: {소비처: 수량}}와 실패로 쓴 양."""
    pack, ix = snap.line.pack, snap.line.ix
    opt, failed = defaultdict(Counter), Counter()
    bad = Counter()
    for (p, c, _pl, _d, kind, _a, key, _ex) in snap.line.ev[:snap.j + 1]:
        if kind == "fail" and p > since[0]:
            bad[key] += 1
    for (t, k, src, cur, q, _a, _cy) in snap.line.rec["tx"][since[0]:snap.pos]:
        if k != 1 or src not in pack["investments"]:
            continue
        tk = ix["of"].get(src, (src,))[0]
        if tk not in required:
            cur = ix["alias"].get(cur, cur)
            opt[cur][pack["investments"][src].get("category") or pack["investments"][src]["name"]] += q
    for iid, n in bad.items():
        for cur, q in (pack["investments"][iid].get("cost") or {}).items():
            failed[cur] += q * n
    return opt, failed


def _exhausted(snap, cur):
    """그 품목을 주는 열린 활동·변환이 모두 이번 기간 한도(하루·주)를 다 썼는가."""
    return _source_state(snap, cur, frozenset()) == "capped"


def _source_state(snap, cur, seen):
    """그 품목을 지금 더 얻을 수 있는가: open 이번 기간에 더 얻을 길이 있음 / capped 열린 길이 모두 기간 한도를 다 씀 / none 열린 길이 없음.
    49차: 변환(교환·개봉)은 넣을 재료까지 거슬러 본다. 재료를 더 얻을 수 없으면 교환 횟수가 남아도 열린 길이 아니다.
    52차: 임무·미션 보상(수령)도 길로 센다. 빼면 임무만 주는 재료가 「획득처 없음」이 된다."""
    line, pack, ix = snap.line, snap.line.pack, snap.line.ix
    out, kinds = "none", ("day", "week", "month", "none") if ix["clock"] else ("day", "week")
    for (rid, c, lim) in ix["rules"].get(cur, ()):
        if c in ix["off_content"] or any(not snap.met(u) for u in pack["contents"][c].get("unlock") or []):
            continue
        if pack["reward_rules"][rid].get("when") in ("first_success", "cycle_first_success"):
            if c not in snap.cleared:
                return "open"
            continue
        if not lim or lim.get("period") not in kinds:
            return "open"
        n = sum(1 for a, e in zip(line.acts, line.a_end) if a[2] == c and a[3] and e <= snap.clock + 1e-4 and _in(line, e, int(a[5]), snap, lim))
        if n < lim["count"] and not _cap_full(snap, lim):
            return "open"
        out = "capped"
    for cid in ix["claims"].get(cur, ()):
        st = _claim_state(snap, cid)
        if st == "open":
            return "open"
        out = "capped" if st == "capped" else out
    for ck, lim in ix["convs"].get(cur, ()):
        if ck in seen:
            continue
        if lim and lim.get("period") in kinds:
            one, each = next(iter(pack["conversions"][ck]["inputs"].items()))
            if one in ix["alias"].values():                              # 지갑이 둘이면 한 번의 결제가 두 줄일 수 있어 합계로 센다
                pay = {one} | {b for b, f in ix["alias"].items() if f == one}
                n = sum(q for i, (t, k, s, x, q, _a, _cy) in enumerate(line.rec["tx"][:snap.pos]) if s == ck and k == 1 and x in pay and
                        _in(line, t, line.ses_tx(i), snap, lim)) // each
            else:                                                        # 실행 1회 = 첫 재료의 지출 거래 한 줄
                n = sum(1 for i, (t, k, s, x, _q, _a, _cy) in enumerate(line.rec["tx"][:snap.pos]) if s == ck and k == 1 and x == one and
                        _in(line, t, line.ses_tx(i), snap, lim))
            if n >= lim["count"]:
                out = "capped"
                continue
        st = {_source_state(snap, x, seen | {ck}) for x, q in pack["conversions"][ck]["inputs"].items() if snap.bal[x] < q}
        if not st - {"open"}:
            return "open"
        if "none" not in st:
            out = "capped"
    return out


def _claim_state(snap, cid):
    """수령 하나를 지금 더 받을 수 있는가: open 조건을 채우면 이번 기간에 받는다 / capped 한 번 받는 보상이거나 이번 기간 몫을 이미 받았다 / none 지금은 길이 아니다
    (주는 기간 밖, 바로 앞 기간에 부여 조건이나 횟수를 못 채움)."""
    line, pack = snap.line, snap.line.pack
    c, per = pack["claims"][cid], None
    if c.get("limit") == "period":
        per = c["period"]
    now = _number(line, snap.clock, snap.ses, per or "day")
    clock = line.ix["clock"]
    if c.get("valid") and clock:
        day = clock.start + timedelta(days=clock.day(line.wall(snap.clock, snap.ses)))
        if not in_term(c["valid"], day.isoformat()):
            return "none"
    same = {k for k, x in pack["claims"].items() if c.get("pick") and x.get("pick") == c["pick"]} | {cid}
    if any(i < snap.pos and (not per or _number(line, t, line.ses_tx(i), per) == now) for x in same for i, t in line.claimed().get(x, ())):
        return "capped"
    m = c.get("mission")
    if m and per:
        won = Counter(a[2] for a, e in zip(line.acts, line.a_end) if a[3] and e <= snap.clock + 1e-4 and _number(line, e, int(a[5]), per) == now - 1)
        prev = m.get("prev") or {}
        if prev.get("any") and not any(won[x] for x in prev["any"]) or any(won[x] for x in prev.get("none") or []):
            return "none"
        if m.get("of") == "prev" and sum(won[x] for x in m["contents"]) < m["count"]:
            return "none"
    return "open"


def _number(line, t, ses, per):
    """시각 t가 든 기간(하루·주·월)의 번호. 실제 시각 달력이 있으면 09시·목요일 같은 경계로 센다."""
    if line.ix["clock"]:
        return line.ix["clock"].number(per, line.wall(t, ses))
    d, wk = line.day(t) - 1, line.ix["days_per_week"]
    return d if per == "day" else d // wk


def _in(line, t, ses, snap, lim):
    """시각 t가 이 시점과 같은 기간(하루·주·월·평생)에 드는가. 실제 시각 달력이 있으면 09시·목요일 같은 경계로 센다."""
    return lim["period"] == "none" or _number(line, t, ses, lim["period"]) == _number(line, snap.clock, snap.ses, lim["period"])


def _cap_full(snap, lim):
    """여러 전투가 함께 쓰는 지급 상한(하루 인장 등)을 이번 기간에 다 채웠는가."""
    cap = lim.get("cap")
    if not cap:
        return False
    line = snap.line
    rules = {rid for rid, r in line.pack["reward_rules"].items() if ((r.get("limit") or {}).get("cap") or {}).get("group") == cap["group"]}
    if cap.get("unit") == "clear":                                     # 완수로 세는 한도(코어 부스트): 그 묶음이 붙은 전투의 완수 수
        on = {line.pack["reward_rules"][r]["content"] for r in rules}
        return sum(1 for a, e in zip(line.acts, line.a_end) if a[2] in on and a[3] and e <= snap.clock + 1e-4
                   and _in(line, e, int(a[5]), snap, cap)) >= cap["count"]
    got = sum(q for i, (t, k, s, _x, q, _a, _cy) in enumerate(line.rec["tx"][:snap.pos]) if k == 0 and s in rules and _in(line, t, line.ses_tx(i), snap, cap))
    return got >= cap["count"]


# ---------------------------------------------------------------- 표본 하나의 평가
FLOWS = ("received", "ex_in", "refund", "spent", "ex_out", "other_out", "expired")


def sample_eval(rec, spec, pack, ix, grid=()):
    """표본 기록 하나 → 작은 평가 결과(분위수를 내기 위한 표본별 값). rec에 error가 있으면 기술적 중단으로 센다."""
    if rec.get("error"):
        return {"i": rec.get("idx"), "tech": True, "error": rec["error"]}
    L = Line(rec, pack, ix)
    chs, crit = spec["chapters"], spec["criteria"]
    ntx = len(rec["tx"])
    nev = len(L.ev)
    last = L.events.get(chs[-1]["exit"]) if chs else None
    fin = last is not None
    jend = last if fin else nev - 1                       # 첫 회차 종료 뒤의 일은 세지 않는다
    while fin and jend + 1 < nev and L.ev[jend + 1][0] == L.ev[last][0] and L.ev[jend + 1][4] == "event":
        jend += 1                                         # 51차: 끝난 바로 그 순간에 함께 일어난 사건(같은 조건을 보는 다른 목표)까지는 센다
    # 1) 챕터 경계(실제 사건)
    bounds = []
    for i, ch in enumerate(chs):
        a = -1 if (i == 0 and not ch.get("enter")) else L.events.get(ch.get("enter"))
        b = L.events.get(ch.get("exit"))
        bounds.append((a, b if a is not None and b is not None and b >= a else None))

    def when(j):
        return None if j is None else ([0.0, 0.0, 1] if j < 0 else L.at(j))
    out = {"i": rec.get("idx"), "fin": fin, "reason": L.reason,
           "end": [round(L.play_end, 4), round(L.clock_end, 4), L.day_end],
           "ch": [[when(a), when(b)] for a, b in bounds]}
    # 2) 기준별 최초 충족·동시 충족
    wants = OrderedDict.fromkeys((c["kind"], c["measure"], c["char"]) for c in crit)
    tr = L.tracks(wants)
    firsts, sats = [], []
    for c in crit:
        t = tr[(c["kind"], c["measure"], c["char"])]
        s = [(j, satisfied(v, c["op"], c["value"])) for j, v in t if j <= jend]
        sats.append(s)
        firsts.append(None if c["unset"] or c["off"] else next((j for j, ok in s if ok), None))
    comps = []
    for m in spec["comps"]:
        marks = sorted((j, i, ok) for i in m["members"] for j, ok in sats[i])
        now, first, k = {}, None, 0
        while k < len(marks):
            j = marks[k][0]
            while k < len(marks) and marks[k][0] == j:
                now[marks[k][1]] = marks[k][2]
                k += 1
            if len(now) == len(m["members"]) and all(now.values()):
                first = j
                break
        comps.append(first)
    # 3) 계획 시각·챕터 종료 시점 상태
    end_play = L.play_end if not fin else L.ev[last][2]
    pl = [e[2] for e in L.ev[:jend + 1]]

    def j_at(T):
        return bisect_right(pl, T + EPS) - 1

    def seen(T):
        """그 분을 실제로 관측했는가: ok / ended 이미 첫 회차 종료 / unobs 관측이 먼저 끝남"""
        if T <= end_play + EPS:
            return "ok"
        return "ended" if fin else "unobs"
    C = []
    for i, c in enumerate(crit):
        a, b = bounds[c["ch"]]
        t = tr[(c["kind"], c["measure"], c["char"])]
        f = firsts[i]
        row = {"first": when(f), "pre": f is not None and a is not None and f <= a and a >= 0, "ent": a is not None}
        T = c.get("plan")
        if T is not None:
            sv = seen(T)
            if sv == "ok":
                j = j_at(T)
                v = _value_at(t, j)
                row["plan"] = [v, satisfied(v, c["op"], c["value"]), a is not None and a <= j]
            else:
                row["plan"] = sv
        if b is not None:
            v = _value_at(t, b)
            row["exit"] = [v, satisfied(v, c["op"], c["value"])]
        C.append(row)
    out["cr"] = C
    out["cp"] = []
    for m, f in zip(spec["comps"], comps):
        a, b = bounds[m["ch"]]
        row = {"first": when(f), "pre": f is not None and a is not None and f <= a and a >= 0, "ent": a is not None}
        if m["plan"] is not None:
            sv = seen(m["plan"])
            row["plan"] = sv if sv != "ok" else all(C[i]["plan"][1] for i in m["members"] if isinstance(C[i].get("plan"), list))
        if b is not None:
            row["exit"] = all(C[i]["exit"][1] for i in m["members"])
        out["cp"].append(row)
    # 4) 시간에 따른 성장 수준(격자)
    if grid:
        g = {}
        js = [(j_at(T) if seen(T) == "ok" else seen(T)) for T in grid]
        for key in wants:
            t = tr[key]
            g["|".join(str(x) for x in key)] = [_value_at(t, j) if isinstance(j, int) else j for j in js]
        out["grid"] = g
    # 5) 챕터별 수지·계획 시각별 수지
    out["led"], out["pled"] = _ledgers(L, spec, bounds, ntx if not fin else L.ev[jend][0], seen)
    # 6) 성장 경험·공백·반복·사용 기회·과속
    out["gr"] = _growth(L, bounds, jend, end_play)
    out["ov"] = _overspeed(L, spec, bounds, firsts, jend)
    # 7) 미달 원인(계획 시각 기준)과 선택 투자 지연 후보
    req_t = [set() for _ in chs]
    for c in crit:
        if c["need"] == "required":
            for k in range(c["ch"], len(chs)):
                req_t[k] |= _targets_of(c, ix, pack)
    out["why"], out["chain"] = _why(L, spec, bounds, firsts, req_t, seen, jend)
    out["delay"] = _delay(L, spec, bounds, firsts, req_t, jend)
    # 8) 성장 순서표: 직전 목표 이후 시간 · 무투자 구간 · 막힌 까닭 · 구간 수지 · 규칙 발동 수
    from . import journey as J
    mine, out["jr"] = J.sample(L, spec, firsts, req_t, jend, end_play, ix["journey"])
    out.update(mine, gt=J.gate_rows(L))
    return out


def _targets_of(c, ix, pack):
    """기준이 필요로 하는 성장 대상(장비를 만들려면 필요한 제작 대상까지)."""
    out, todo = set(), []
    if c["kind"] == "target":
        out.add(c["measure"])
        t = ix["targets"].get(c["measure"])
        if t:
            todo += [t["gear"]] + [pack["investments"][i].get("consumes_gear") for i in t["stages"].values()]
    elif c["kind"] == "once":
        out.add(c["measure"])
    done = set()
    while todo:
        g = todo.pop()
        if not g or g in done:
            continue
        done.add(g)
        iid = ix["makes"].get(g)
        if iid:
            out.add(ix["of"].get(iid, (iid,))[0])
            todo.append(pack["investments"][iid].get("consumes_gear"))
    return out


def _ledgers(L, spec, bounds, stop, seen):
    """거래를 한 번씩만 실제 챕터에 나눠 담는다(경계 = 사건이 일어난 거래 순번). 계획 시각별 누적 수지는 따로 센다."""
    pack = L.pack
    cuts = []                                              # (거래 순번, 챕터 번호) — 챕터 순서가 거꾸로 가지 않는다
    for i, (a, _b) in enumerate(bounds):
        if a is not None:
            p = 0 if a < 0 else L.ev[a][0]
            if not cuts or (i > cuts[-1][1] and p >= cuts[-1][0]):
                cuts.append((p, i))
    bal = Counter(L.rec.get("open") or {})
    led = {}
    ovf = defaultdict(Counter)
    k, cur_ch, agg, openb = 0, None, None, None

    def close():
        rows = {}
        for it in set(agg) | {x for x, v in openb.items() if v} | {x for x, v in bal.items() if v}:
            f = agg.get(it) or {}
            rows[it] = [openb.get(it, 0)] + [f.get(x, 0) for x in FLOWS] + [bal[it]]
        led[cur_ch] = rows
    plans = sorted({c["plan"] for c in spec["chapters"] if c.get("plan") is not None})
    pled, pi = {}, 0
    tot = defaultdict(Counter)
    tx = L.rec["tx"]
    src_in, src_out = defaultdict(Counter), defaultdict(Counter)
    for n in range(stop + 1):
        while k < len(cuts) and cuts[k][0] <= n:
            if cur_ch is not None:
                close()
            cur_ch, agg, openb = cuts[k][1], defaultdict(Counter), Counter(bal)
            k += 1
        play = L.play(tx[n][0]) if n < stop and n < len(tx) else None
        while pi < len(plans) and (play is None or play > plans[pi] + EPS):
            if seen(plans[pi]) == "ok":
                pled[str(plans[pi])] = {it: [Lopen(L, it)] + [tot[it].get(x, 0) for x in FLOWS] + [bal[it]]
                                        for it in set(tot) | {x for x, v in bal.items() if v}}
            pi += 1
        if n >= stop or n >= len(tx):
            break
        (_t, kd, src, cur, q, _a, _cy) = tx[n]
        f = E._kind(pack, kd, src)
        f = "spent" if f in ("spent_exist", "spent_new") else f
        bal[cur] += q if kd == 0 else -q
        tot[cur][f] += q
        if agg is not None:
            agg[cur][f] += q
            nm = src
            if kd == 0:
                src_in[(cur_ch, cur)][nm] += q
            else:
                src_out[(cur_ch, cur)][nm] += q
    if cur_ch is not None:
        close()
    for (t, cur, q) in L.rec.get("ovf") or []:
        ovf[cur]["overflow"] += q
    return ({str(c): {"rows": rows, "in": {it: dict(src_in[(c, it)]) for it in rows if (c, it) in src_in},
                      "out": {it: dict(src_out[(c, it)]) for it in rows if (c, it) in src_out}} for c, rows in led.items()}, pled)


def Lopen(L, it):
    return (L.rec.get("open") or {}).get(it, 0)


def _growth(L, bounds, jend, end_play):
    """성장 단계 수·성장 시점 수·무료/직접/교체/복구·공백·반복 비중·무보상 연속·다음 사용 기회. 챕터별 + 전체."""
    pack, ix = L.pack, L.ix
    kinds, moments = [], OrderedDict()                     # moments: 접속 분 → [사건 순번, 플레이 분, 일, 새 단계 수]
    best = {}
    for j, (p, c, pl, d, kind, a, key, ex) in enumerate(L.ev[:jend + 1]):
        if kind == "gear" and ex not in pack["investments"]:
            kinds.append((j, "free"))
        elif kind == "ungear":
            for tk, t in ix["targets"].items():
                if t["gear"] == key:
                    best.pop((tk, a), None)
        elif kind == "ok":
            inv = pack["investments"][key]
            tk, s = ix["of"].get(key, (key, 1))
            if not any((inv.get("cost") or {}).values()):
                k2 = "free"
            elif inv.get("consumes_gear"):
                k2 = "swap"
            elif s <= best.get((tk, a), -1):
                k2 = "recover"
            else:
                k2 = "direct"
            best[(tk, a)] = max(best.get((tk, a), -1), s)
            kinds.append((j, k2))
            if k2 in ("direct", "swap"):
                m = moments.setdefault(round(c, 4), [j, pl, d, 0])
                m[3] += 1
    fails = [j for j, e in enumerate(L.ev[:jend + 1]) if e[4] == "fail"]
    mm = list(moments.items())
    # 활동별: 반복 여부(이미 이긴 적 있는 콘텐츠), 무보상(진행 지표 말고 받은 것이 없음)
    seen, acts = set(), []
    for n, a in enumerate(L.acts):
        nxt = L.acts[n + 1][4] if n + 1 < len(L.acts) else len(L.rec["tx"])
        got = any(k == 0 and cur not in ix["progress"] and not E.is_conv(pack, src)
                  for (_t, k, src, cur, _q, _a, _cy) in L.rec["tx"][a[4]:nxt])
        acts.append((a[4], a[1], a[2] in seen, got, L.a_end[n], a[0], a[2], a[5]))
        if a[3]:
            seen.add(a[2])
    # 성장 직후 다음 사용 기회: 그 뒤 처음 시작하는 전투(보상 수령만 하는 활동 제외)
    combat = [(x[5], x[7]) for x in acts if pack["contents"][x[6]].get("kind") != "mission"]
    starts = [c for c, _s in combat]

    def segment(ja, jb, p0, p1, d0, d1, ended):
        ks = Counter(k for j, k in kinds if ja < j <= jb)
        ms = [(c, m) for c, m in mm if ja < m[0] <= jb]
        pts = [(p0, d0)] + [(m[1], m[2]) for _c, m in ms] + [(p1, d1)]
        gaps = [(b[0] - a[0], b[1] - a[1], a[0]) for a, b in zip(pts, pts[1:])]
        g = max(gaps, key=lambda x: (x[0], x[1]))
        lo = 0 if ja < 0 else L.ev[ja][0]
        hi = L.ev[jb][0] if jb >= 0 else 0
        run = longest = 0
        rep = tot = 0.0
        for (pos, dur, again, got, *_r) in acts:
            if not lo <= pos < max(hi, lo) and not (not ended and pos >= lo):
                continue
            tot += dur
            rep += dur if again else 0.0
            run = 0 if got else run + 1
            longest = max(longest, run)
        use, wait = 0, []
        for c, m in ms:
            i = bisect_right(starts, c - 1e-4)
            if i < len(starts) and starts[i] <= L.clock_end:
                use += 1
                wait.append(round(starts[i] - c, 2))
        return {"steps": ks["direct"] + ks["swap"], "direct": ks["direct"], "swap": ks["swap"], "free": ks["free"],
                "recover": ks["recover"], "fail": sum(1 for j in fails if ja < j <= jb), "moments": len(ms),
                "first": round(ms[0][1][1] - p0, 4) if ms else None, "gap": round(g[0], 4), "gap_day": g[1], "gap_at": round(g[2], 4),
                "len": round(p1 - p0, 4), "days": d1 - d0, "repeat": round(rep, 4), "active": round(tot, 4), "noreward": longest,
                "burst": max([m[3] for _c, m in ms] or [0]), "use": use, "wait": max(wait) if wait else None, "open": not ended}
    dend = L.day(L.clock_end) if jend == len(L.ev) - 1 and L.reason != "cycle_complete" else (L.ev[jend][3] if jend >= 0 else 1)
    fin = bounds and bounds[-1][1] is not None
    out = {"all": segment(-1, jend, 0.0, end_play, 1, dend, bool(fin)), "mo": [[round(m[1], 2), m[3]] for _c, m in mm]}
    for i, (a, b) in enumerate(bounds):
        if a is None:
            continue
        p0, d0 = (0.0, 1) if a < 0 else (L.ev[a][2], L.ev[a][3])
        if b is not None:
            out[str(i)] = segment(a, b, p0, L.ev[b][2], d0, L.ev[b][3], True)
        else:
            out[str(i)] = segment(a, jend, p0, end_play, d0, dend, False)
    return out


def _spends(pack):
    """품목이 쓰이는 표: (투자마다 드는 품목과 막는 장비, 끄지 않은 변환마다 나오는 품목과 넣는 품목). 강화 방식이 시도에 넣는 것도 그 투자에 든다."""
    tries = defaultdict(set)
    for cur, by in in_tries(pack).items():
        for iid in by:
            tries[iid].add(cur)
    inv = [(iid, {c["gear"] for c in d.get("requires") or [] if c.get("type") == "gear"}, {k for k, v in (d.get("cost") or {}).items() if v} | tries[iid])
           for iid, d in pack["investments"].items()]
    convs = []
    for c in (pack.get("conversions") or {}).values():
        if c.get("trigger") == "off":
            continue
        outs = set(c.get("outputs") or {})
        for d in c.get("draws") or []:
            outs.update(d.get("grant") or {})
        convs.append((outs, set(c.get("inputs") or {})))
    return inv, convs


def _uses_left(snap):
    """앞으로 쓸 곳이 남은 품목(아직 안 한 투자의 비용 · 켠 강화 방식이 시도에 넣는 것 + 그 재료를 만드는 변환의 입력)."""
    ix = snap.line.ix
    inv, convs = ix["spends"]
    gone, need = snap.lost - snap.gear, set()
    for iid, gears, cost in inv:
        if iid not in snap.done and iid not in ix["stops"] and not gears & gone:
            need |= cost
    grew = True
    while grew:
        grew = False
        for outs, ins in convs:
            if not outs.isdisjoint(need) and not ins <= need:
                need |= ins
                grew = True
    return need


def _overspeed(L, spec, bounds, firsts, jend):
    """챕터가 끝난 순간: 다음 챕터 필수 투자를 이미 끝냈는가, 비용을 이미 다 갖고 있는가, 쓸 곳이 없는 재고."""
    out = {}
    crit = spec["criteria"]
    for i, (_a, b) in enumerate(bounds):
        if b is None:
            continue
        snap = Snap(L, L.ev[b][1], b, L.ev[b][0])
        row = {}
        left = _uses_left(snap)
        row["idle"] = {it: q for it, q in snap.bal.items() if q > 0 and it not in left and it not in L.ix["progress"]
                       and L.pack["currencies"][it].get("spendable") is not False}
        nx = [(k, c) for k, c in enumerate(crit) if c["ch"] == i + 1 and c["need"] == "required" and not c["unset"] and not c["off"]]
        if nx:
            row["done"] = all(firsts[k] is not None and firsts[k] <= b for k, _c in nx)
            cost, ok = Counter(), True
            for _k, c in nx:
                st = steps_to(snap, c["kind"], c["measure"], c["value"]) if c["kind"] in ("target", "once") else []
                if st is None:
                    ok = False
                    break
                cost.update(cost_of(L.pack, st))
            row["paid"] = bool(ok and not row["done"] and cost and all(snap.bal[k] >= v for k, v in cost.items()))
        out[str(i)] = row
    return out


def _since(L, bounds, j):
    """그 시점에 마지막으로 들어간 챕터의 진입 거래 순번·접속 분."""
    best = (0, 0.0)
    for a, _b in bounds:
        if a is not None and 0 <= a <= j:
            best = max(best, (L.ev[a][0], L.ev[a][1]))
    return best


def _chain(L, snap, c, req, p0, p1):
    """필요 비용 → 당시 보유 → 부족 → 구간에서 받은 곳·쓴 곳. 반환 {품목: [필요, 보유, {획득처: 수량}, {소비처: 수량}, 선택 소비량]}"""
    pack, ix = L.pack, L.ix
    if c["kind"] not in ("target", "once"):
        return {}
    cost = cost_of(pack, steps_to(snap, c["kind"], c["measure"], c["value"]) or [])
    out = {k: [v, max(0, snap.bal[k]), Counter(), Counter(), 0] for k, v in cost.items()}
    if not out:
        return {}
    for (_t, k, src, cur, q, _a, _cy) in L.rec["tx"][p0:p1]:
        cur = ix["alias"].get(cur, cur)
        if cur not in out:
            continue
        out[cur][3 if k else 2][src] += q
        if k and src in pack["investments"] and ix["of"].get(src, (src,))[0] not in req:
            out[cur][4] += q
    return {k: [a, b, dict(x), dict(y), z] for k, (a, b, x, y, z) in out.items()}


def _trigger(L, cost, p0, p1):
    """기준을 처음 이룬 순간 직전에 마지막으로 들어온 필요 재료(품목, 출처). 달성 시각을 정한 유입을 보인다."""
    tx, al = L.rec["tx"], L.ix["alias"]
    for n in range(min(p1, len(tx)) - 1, p0 - 1, -1):
        if tx[n][1] == 0 and al.get(tx[n][3], tx[n][3]) in cost:
            return [al.get(tx[n][3], tx[n][3]), tx[n][2]]
    return None


def _why(L, spec, bounds, firsts, req_t, seen, jend):
    out, snaps, chain = {}, {}, {}
    # 챕터 진입 시점: 기준에 못 미친 채 들어온 표본이 무엇이 얼마나 모자랐고, 이룰 때까지 어디서 받고 어디에 썼는가
    ent = {}
    for i, c in enumerate(spec["criteria"]):
        a, _b = bounds[c["ch"]]
        f = firsts[i]
        if a is None or c["unset"] or c["off"] or (f is not None and f <= a):
            continue
        if c["ch"] not in ent:
            clock, p0 = (0.0, 0) if a < 0 else (L.ev[a][1], L.ev[a][0])
            ent[c["ch"]] = (Snap(L, clock, a, p0), p0)
        snap, p0 = ent[c["ch"]]
        p1 = L.ev[f if f is not None else jend][0] if jend >= 0 else 0
        ch = _chain(L, snap, c, req_t[c["ch"]], p0, p1)
        if ch:
            chain[f"e{i}"] = {"items": ch, "last": _trigger(L, ch, p0, p1) if f is not None else None}
    pl = [e[2] for e in L.ev[:jend + 1]]
    for i, c in enumerate(spec["criteria"]):
        T = c.get("plan")
        if c["unset"] or c["off"] or T is None:
            continue
        f = firsts[i]
        if f is not None and (f < 0 or L.ev[f][2] <= T + EPS):
            continue
        sv = seen(T)
        if sv == "unobs":
            out[str(i)] = [["obs", "관측이 먼저 끝남", None, None]]
            continue
        if sv == "ended":
            T = L.ev[jend][2]
        if T not in snaps:
            j = bisect_right(pl, T + EPS) - 1
            k = bisect_right(L.a_cum, T + EPS)
            clock = L.a_end[k - 1] if k else 0.0
            pos = L.acts[k][4] if k < len(L.acts) else len(L.rec["tx"])
            if j >= 0:
                clock, pos = max(clock, L.ev[j][1]), max(pos, L.ev[j][0])
            snaps[T] = Snap(L, clock, j, pos)
        snap = snaps[T]
        ch = max([k for k, (a, _b) in enumerate(bounds) if a is not None and a <= snap.j] or [0])
        since = _since(L, bounds, snap.j)
        w = diagnose(snap, since, req_t[max(ch, c["ch"])], c)
        out[str(i)] = [list(x) for x in w]
        ch2 = _chain(L, snap, c, req_t[max(ch, c["ch"])], since[0], snap.pos)
        if ch2:
            chain[f"p{i}"] = {"items": ch2, "last": None}
    return out, chain


def _delay(L, spec, bounds, firsts, req_t, jend):
    """선택 투자가 필수 기준을 늦춘 시간의 추정(후보). 품목마다 (선택 소비량 중 필수에 모자랐던 만큼) ÷ (그 구간의 분당 생산량).
    상관에서 나온 값이라 확인은 한 변수만 바꾼 재실행으로 한다."""
    out = {}
    pack, ix = L.pack, L.ix
    for i, c in enumerate(spec["criteria"]):
        a, _b = bounds[c["ch"]]
        if c["need"] != "required" or c["unset"] or c["off"] or a is None or c["kind"] not in ("target", "once"):
            continue
        f = firsts[i]
        j1 = f if f is not None else jend
        if j1 <= a:
            continue
        clock0, p0 = (0.0, 0) if a < 0 else (L.ev[a][1], L.ev[a][0])
        s0 = Snap(L, clock0, a, p0)
        cost = cost_of(pack, steps_to(s0, c["kind"], c["measure"], c["value"]) or [])
        mins = L.ev[j1][2] - s0.play
        if not cost or mins <= EPS:
            continue
        opt, prod = defaultdict(Counter), Counter()
        for (_t, k, src, cur, q, _a, _cy) in L.rec["tx"][p0:L.ev[j1][0]]:
            cur = ix["alias"].get(cur, cur)
            if cur not in cost:
                continue
            if k == 0:
                prod[cur] += q
            elif src in pack["investments"] and ix["of"].get(src, (src,))[0] not in req_t[c["ch"]]:
                opt[cur][pack["investments"][src].get("category") or pack["investments"][src]["name"]] += q
        best = None
        for cur, n in cost.items():
            lack = n - s0.bal[cur]
            o = sum(opt[cur].values())
            if lack > 0 and o > 0 and prod[cur] > 0:
                d = min(o, lack) / (prod[cur] / mins)
                d = min(d, mins)
                if best is None or d > best[0]:
                    best = (d, cur, max(opt[cur].items(), key=lambda kv: (kv[1], kv[0]))[0])
        if best:
            out[str(i)] = [round(best[0], 2), best[1], best[2]]
    return out


# ---------------------------------------------------------------- 묶음(분할 실행) 합치기: 표본별 값을 모으고 수지는 합으로 접는다
def new_acc():
    from . import journey as J
    return {"rows": [], "grid": {}, "led": {}, "pled": {}, "idle": {}, "chain": {}, "bad": 0, "jr": J.new_acc()}


def fold(acc, x):
    """표본 평가 하나를 더한다. 분위수에 쓰는 값은 표본별로 남기고(묶음 분위수를 평균 내지 않는다) 수지는 합계로 접는다."""
    from . import journey as J
    x = dict(x)
    if x.get("jr"):
        J.fold(acc["jr"], x["jr"])
    x.pop("jr", None)
    for k, vs in (x.pop("grid", None) or {}).items():
        cs = acc["grid"].setdefault(k, [Counter() for _ in vs])
        for c, v in zip(cs, vs):
            c[v] += 1
    for ch, d in (x.pop("led", None) or {}).items():
        a = acc["led"].setdefault(ch, {"n": 0, "rows": {}, "in": {}, "out": {}})
        a["n"] += 1
        for it, r in d["rows"].items():
            if r[0] + r[1] + r[2] + r[3] - r[4] - r[5] - r[6] - r[7] != r[8]:
                acc["bad"] += 1
            s = a["rows"].setdefault(it, [0] * 9)
            for i, v in enumerate(r):
                s[i] += v
        for side in ("in", "out"):
            for it, src in d[side].items():
                a[side].setdefault(it, Counter()).update(src)
    for T, rows in (x.pop("pled", None) or {}).items():
        a = acc["pled"].setdefault(T, {"n": 0, "rows": {}})
        a["n"] += 1
        for it, r in rows.items():
            s = a["rows"].setdefault(it, [0] * 9)
            for i, v in enumerate(r):
                s[i] += v
    for ch, d in (x.get("ov") or {}).items():
        for it, q in (d.pop("idle", None) or {}).items():
            s = acc["idle"].setdefault(ch, {}).setdefault(it, [0, 0])
            s[0] += 1
            s[1] += q
    for k, d in (x.pop("chain", None) or {}).items():
        a = acc["chain"].setdefault(k, {"n": 0, "items": {}, "last": Counter()})
        a["n"] += 1
        if d["last"]:
            a["last"][tuple(d["last"])] += 1
        for it, (need, have, src, sink, opt) in d["items"].items():
            s = a["items"].setdefault(it, {"n": 0, "short_n": 0, "need": 0, "have": 0, "short": 0, "opt": 0, "in": Counter(), "out": Counter()})
            s["n"] += 1
            s["need"] += need
            s["have"] += have
            s["short"] += max(0, need - have)
            s["short_n"] += need > have
            s["opt"] += opt
            s["in"].update(src)
            s["out"].update(sink)
    acc["rows"].append(x)
    return acc


def merge(a, b):
    from . import journey as J
    a["rows"] += b["rows"]
    a["bad"] += b["bad"]
    J.merge(a["jr"], b["jr"])
    for k, cs in b["grid"].items():
        if k in a["grid"]:
            for c, d in zip(a["grid"][k], cs):
                c.update(d)
        else:
            a["grid"][k] = cs
    for name in ("led", "pled"):
        for ch, d in b[name].items():
            if ch not in a[name]:
                a[name][ch] = d
                continue
            t = a[name][ch]
            t["n"] += d["n"]
            for it, r in d["rows"].items():
                s = t["rows"].setdefault(it, [0] * 9)
                for i, v in enumerate(r):
                    s[i] += v
            for side in ("in", "out"):
                for it, src in (d.get(side) or {}).items():
                    t[side].setdefault(it, Counter()).update(src)
    for k, d in b["chain"].items():
        if k not in a["chain"]:
            a["chain"][k] = d
            continue
        t = a["chain"][k]
        t["n"] += d["n"]
        t["last"].update(d["last"])
        for it, r in d["items"].items():
            if it not in t["items"]:
                t["items"][it] = r
                continue
            s = t["items"][it]
            for f, v in r.items():
                if isinstance(v, Counter):
                    s[f].update(v)
                else:
                    s[f] += v
    for ch, d in b["idle"].items():
        for it, (n, q) in d.items():
            s = a["idle"].setdefault(ch, {}).setdefault(it, [0, 0])
            s[0] += n
            s[1] += q
    return a


def evaluate(recs, spec, pack, grid=(), ix=None):
    """표본 기록들 → 합친 평가 자료(acc). 어떤 크기로 나눠 돌려도 merge한 결과가 같다."""
    ix = ix or index_of(pack)
    acc = new_acc()
    for r in recs:
        fold(acc, sample_eval(r, spec, pack, ix, grid))
    return acc


def grid_of(spec, horizon, step=20):
    """성장 수준 곡선의 시각 격자(플레이 분). 관측 종료까지 20분 간격(관측이 아주 길면 넓힌다) + 계획 시각."""
    if not horizon:
        return []
    step = max(step, int(math.ceil(horizon / 540.0 / 10.0)) * 10)
    ts = {float(t) for t in range(0, int(horizon) + 1, step)}
    ts |= {float(c["plan"]) for c in spec["chapters"] if c.get("plan") is not None and c["plan"] <= horizon}
    return sorted(ts)


# ---------------------------------------------------------------- 표본 값 → 분포(분모 N = 시작 배정 전체)
def _state(row, x):
    """기준 하나의 최종 상태: 기한 내 달성 / 기한 뒤 달성 / 첫 회차 종료까지 미달 / 관측 기간 부족 / 기술적 중단."""
    if row is None:
        return "tech"
    f = row["first"]
    if f is not None:
        return "late" if x is not None and f[0] > x + EPS else "in_time"
    return None


def summarize(acc, spec, pack):
    """합친 평가 자료 → 화면·엑셀·보고서가 함께 쓰는 결과 하나."""
    from . import journey as J
    rows = sorted(acc["rows"], key=lambda r: (r["i"] is None, r["i"]))
    n = len(rows)
    ids = [r["i"] for r in rows]
    if len(set(ids)) != n:
        raise ValueError("같은 표본 번호가 두 번 들어 있습니다(표본 재사용 금지)")
    ok = [r for r in rows if not r.get("tech")]
    ends = Counter("첫 회차 완료" if r["fin"] else "관측 종료" for r in ok)
    if n - len(ok):
        ends["기술적 중단"] = n - len(ok)
    names = {k: v["name"] for k, v in pack["currencies"].items()}

    def times(get, plan=None):
        """get(row) → 최초 시각 [play, clock, day] 또는 None. 시간 축 3개의 통계 + 상태별 인원."""
        out = {}
        for b, base in enumerate(BASES):
            ts = [get(r)[b] for r in ok if get(r) is not None]
            lost = [r["end"][b] for r in ok if get(r) is None and not r["fin"]] + [0.0] * (n - len(ok))
            out[base] = time_stats(ts, n, lost)
        st = Counter()
        for r in rows:
            if r.get("tech"):
                st["tech"] += 1
                continue
            f = get(r)
            if f is not None:
                st["late" if plan is not None and f[0] > plan + EPS else "in_time"] += 1
            else:
                st["cycle_end" if r["fin"] else "window"] += 1
        return out, {k: st.get(k, 0) for k in STATES}

    def seg_stats(get, ch):
        """실제 챕터 진입부터의 시간. 분모 = 진입자. 진입 전에 이미 이룬 표본은 0분으로 두고 선달성 수를 따로 준다."""
        ts, lost, ent, pre = [], [], 0, 0
        for r in ok:
            a = r["ch"][ch][0]
            if a is None:
                continue
            ent += 1
            f = get(r)
            if f is None:
                if not r["fin"]:
                    lost.append(max(0.0, r["end"][0] - a[0]))
            else:
                p = f[0] <= a[0] + EPS and a[0] > 0
                pre += p
                ts.append(max(0.0, f[0] - a[0]))
        return dict(time_stats(ts, ent, lost), pre=pre)

    def judge(d, plan, rate, p90m, p95m, tm):
        """기획 목표와 비교. 허용선이 비면 미설정, 관측이 모자라면 판정 유보."""
        t = tm["play"]
        out = {"rate": None, "p90": None, "p95": None}
        if plan is not None and rate is not None and n:
            a, b = d["by_plan"] / n, (d["by_plan"] + d["by_plan_unobs"]) / n
            out["rate"] = "ok" if a >= rate - 1e-9 else "hold" if b >= rate - 1e-9 else "miss"
        for k, lim in (("p90", p90m), ("p95", p95m)):
            if lim is None:
                continue
            v = t[k]
            out[k] = "ok" if v is not None and v <= lim + EPS else \
                "hold" if v is None and t["achieved"] + t["lost"] >= rank(dict(QS)[k], n) and t["lost"] else "miss"
        return out

    def by_plan(get, plan):
        if plan is None:
            return {"by_plan": None, "by_plan_unobs": None}
        a = sum(1 for r in ok if get(r) is not None and get(r)[0] <= plan + EPS)
        u = sum(1 for r in rows if r.get("tech") or (get(r) is None and not r["fin"] and r["end"][0] < plan - EPS))
        return {"by_plan": a, "by_plan_unobs": u}
    out_c = []
    for i, c in enumerate(spec["criteria"]):
        def get(r, i=i):
            return r["cr"][i]["first"]
        d = {k: c.get(k) for k in ("key", "name", "chapter", "ch", "need", "axis", "unit", "op", "value", "plan", "rate", "p90_max",
                                   "p95_max", "bundle", "basis", "cell", "kind", "measure", "target_name", "char", "unset", "off")}
        if c["unset"] or c["off"]:
            out_c.append(dict(d, n=n, skip="기준 미설정" if c["unset"] else "이 조건에서 꺼진 성장(해당 없음)"))
            continue
        tm, st = times(get, c.get("plan"))
        d.update(n=n, time=tm, state=st, seg=seg_stats(get, c["ch"]), **by_plan(get, c.get("plan")))
        d["pre"] = d["seg"]["pre"]
        plan_c, exit_c, pc = Counter(), Counter(), Counter()
        for r in ok:
            x = r["cr"][i]
            p = x.get("plan")
            if isinstance(p, list):
                pc["obs"] += 1
                plan_c[p[0]] += 1
                pc["hold"] += p[1]
                pc["not_entered"] += not p[2]
            elif p:
                pc[p] += 1
            if "exit" in x:
                exit_c[x["exit"][0]] += 1
                pc["exit"] += 1
                pc["exit_hold"] += x["exit"][1]
        if c.get("plan") is not None:
            d["at_plan"] = dict(value_stats(plan_c), obs=pc["obs"], hold=pc["hold"], not_entered=pc["not_entered"],
                                ended=pc["ended"], unobs=pc["unobs"] + (n - len(ok)))
        d["at_exit"] = dict(value_stats(exit_c), obs=pc["exit"], hold=pc["exit_hold"])
        d["judge"] = judge(d, c.get("plan"), c.get("rate"), c.get("p90_max"), c.get("p95_max"), tm)
        d["why"] = _causes(ok, i, names)
        dl = sorted(r["delay"][str(i)][0] for r in ok if str(i) in (r.get("delay") or {}))
        if dl:
            who = Counter((r["delay"][str(i)][1], r["delay"][str(i)][2]) for r in ok if str(i) in r["delay"])
            (it, w), _k = max(who.items(), key=lambda kv: (kv[1], kv[0]))
            d["delay"] = {"n": len(dl), "p50": dl[rank(0.5, len(dl)) - 1], "p90": dl[rank(0.9, len(dl)) - 1], "item": it,
                          "item_name": names[it], "sink": w}
        out_c.append(d)
    comps = []
    for i, m in enumerate(spec["comps"]):
        def get(r, i=i):
            return r["cp"][i]["first"]
        tm, st = times(get, m["plan"])
        d = dict(m, n=n, time=tm, state=st, seg=seg_stats(get, m["ch"]), **by_plan(get, m["plan"]))
        d["pre"] = d["seg"]["pre"]
        d["hold"] = sum(1 for r in ok if r["cp"][i].get("plan") is True) if m["plan"] is not None else None
        d["judge"] = judge(d, m["plan"], m["rate"], m["p90_max"], m["p95_max"], tm)
        comps.append(d)
    chapters = []
    for i, ch in enumerate(spec["chapters"]):
        def get(r, i=i):
            return r["ch"][i][1]
        tm, st = times(get, ch.get("plan"))
        ent = [r["ch"][i][0] for r in ok if r["ch"][i][0] is not None]
        d = {k: ch.get(k) for k in ("key", "order", "name", "cycle", "act", "act_name", "level", "plan", "win_from", "win_to", "intent",
                                    "activities", "enter_name", "exit_name", "cell", "basis")}
        d.update(n=n, entered=len(ent), exited=tm["play"]["achieved"], time=tm, state=st, **by_plan(get, ch.get("plan")))
        seg = [r["ch"][i][1][0] - r["ch"][i][0][0] for r in ok if r["ch"][i][0] is not None and r["ch"][i][1] is not None]
        d["length"] = time_stats(seg, len(ent), [max(0.0, r["end"][0] - r["ch"][i][0][0]) for r in ok
                                                 if r["ch"][i][0] is not None and r["ch"][i][1] is None and not r["fin"]])
        d["pace"] = pace(tm["play"], ch.get("win_from"), ch.get("win_to"), n)
        d["comp"] = next((x["key"] for x in spec["comps"] if x["ch"] == i and x["whole"]), None)
        chapters.append(d)
    return {"calc": CALC, "n": n, "ends": dict(ends), "bad": acc["bad"], "chapters": chapters, "criteria": out_c, "comps": comps,
            "steps": J.summarize(rows, spec, pack, out_c), "growth": _growth_sum(ok, len(spec["chapters"])), "over": _over_sum(ok, acc, spec, names),
            "waits": _dist([r["end"][1] - r["end"][0] for r in ok if r["fin"]]),
            "finish": times(lambda r: r["ch"][-1][1] if r["ch"] else None)[0] if spec["chapters"] else None}


def pace(t, lo, hi, n):
    """실제 챕터 종료의 중앙값(P50)과 허용 시간대. 빠름·범위 안·지연 / 절반이 못 끝내면 미달, 관측이 모자라면 미관측."""
    if t["p50"] is None:
        return "unobs" if t["achieved"] + t["lost"] >= rank(0.5, n) and t["lost"] else "miss"
    if lo is None and hi is None:
        return "unset"
    if lo is not None and t["p50"] < lo - EPS:
        return "fast"
    if hi is not None and t["p50"] > hi + EPS:
        return "slow"
    return "in"


def _causes(ok, i, names):
    """계획 시각에 못 이룬 표본의 원인. 한 표본에 여러 원인이 있을 수 있다(비율 합이 100%를 넘을 수 있음)."""
    code, det, items = Counter(), Counter(), {}
    late = 0
    for r in ok:
        w = (r.get("why") or {}).get(str(i))
        if not w:
            continue
        late += 1
        code.update({x[0] for x in w})
        det.update({(x[0], x[1], x[2]) for x in w})
        for c, _t, it, q in {tuple(x) for x in w}:
            if it is not None and q is not None and c in ("supply", "prereq", "nodata"):
                s = items.setdefault(it, [0, 0])
                s[0] += 1
                s[1] += q
    if not late:
        return None
    top = sorted(det.items(), key=lambda kv: (-kv[1], list(CAUSES).index(kv[0][0]), str(kv[0][1])))
    return {"late": late, "codes": [[c, code[c]] for c in CAUSES if code[c]],
            "top": [{"code": c, "text": t, "item": it, "n": k} for (c, t, it), k in top[:8]],
            "items": [{"item": it, "name": names[it], "n": s[0], "short": round(s[1] / s[0], 2)}
                      for it, s in sorted(items.items(), key=lambda kv: (-kv[1][0], kv[0]))]}


def _dist(vals, qs=(("p50", 0.5), ("p90", 0.9), ("p95", 0.95))):
    vs = sorted(v for v in vals if v is not None)
    if not vs:
        return {"n": 0, "mean": None, **{k: None for k, _q in qs}}
    return {"n": len(vs), "mean": round(sum(vs) / len(vs), 4), **{k: vs[rank(q, len(vs)) - 1] for k, q in qs}}


def _growth_sum(ok, nch):
    out = {}
    for k in ["all"] + [str(i) for i in range(nch)]:
        gs = [r["gr"][k] for r in ok if k in r["gr"]]
        if not gs:
            continue
        act = sum(g["active"] for g in gs)
        mom = sum(g["moments"] for g in gs)
        out[k] = {"n": len(gs), "open": sum(g["open"] for g in gs), "zero": sum(1 for g in gs if not g["moments"]),
                  **{x: _dist([g[x] for g in gs]) for x in ("steps", "moments", "free", "direct", "swap", "recover", "fail", "gap",
                                                           "gap_day", "first", "noreward", "burst", "len", "days", "wait")},
                  "gap_at": _dist([g["gap_at"] for g in gs])["p50"],
                  "repeat": round(sum(g["repeat"] for g in gs) / act, 4) if act else None,
                  "use": round(sum(g["use"] for g in gs) / mom, 4) if mom else None,
                  "burst_share": _dist([g["burst"] / g["steps"] for g in gs if g["steps"]])}
    return out


def _over_sum(ok, acc, spec, names):
    out = {}
    for i in range(len(spec["chapters"])):
        xs = [r["ov"][str(i)] for r in ok if str(i) in (r.get("ov") or {})]
        if not xs:
            continue
        nx = [x for x in xs if "done" in x]
        idle = sorted((acc["idle"].get(str(i)) or {}).items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
        out[str(i)] = {"n": len(xs), "next_n": len(nx), "done": sum(x["done"] for x in nx), "paid": sum(x["paid"] for x in nx),
                       "idle": [{"item": it, "name": names[it], "n": n, "mean": round(q / n, 2)} for it, (n, q) in idle[:12]]}
    return out


def ledger_doc(acc, spec, pack, ch=None, top=6):
    """챕터별 품목 수지(진입 표본 평균)와 주요 획득처·소비처. 기초 + 생산 + 교환 유입 + 조정 − 성장 소비 − 교환 지출 − 기타 − 만료 = 기말."""
    names = {k: v["name"] for k, v in pack["currencies"].items()}
    label = _source_namer(pack)
    out = {}
    for k in sorted(acc["led"], key=int):
        if ch is not None and int(k) != ch:
            continue
        d = acc["led"][k]
        n = d["n"]
        rows = []
        for it, r in d["rows"].items():
            m = [round(v / n, 4) for v in r]
            f = dict(zip(FLOWS, m[1:8]))

            def big(side):
                g = Counter()
                for s, q in (d[side].get(it) or {}).items():
                    g[label(s)] += q
                return [{"name": s, "mean": round(q / n, 4)} for s, q in sorted(g.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]
            rows.append(dict({"item": it, "name": names[it], "opening": m[0], "closing": m[8]}, **f, src=big("in"), sink=big("out"),
                             check=sum([r[0], r[1], r[2], r[3], -r[4], -r[5], -r[6], -r[7]]) == r[8]))
        order = {c: i for i, c in enumerate(pack["currencies"])}
        rows.sort(key=lambda x: order[x["item"]])
        out[k] = {"n": n, "rows": rows}
    return out


def _source_namer(pack):
    """원장 출처 키 → 화면 이름(활동·투자·교환·수령). 키를 그대로 보이지 않는다."""
    inv, cv, cont, cl = pack["investments"], pack.get("conversions") or {}, pack["contents"], pack.get("claims") or {}
    rules = pack["reward_rules"]

    def f(s):
        if s in inv:
            return inv[s]["name"]
        if s in cv:
            return cv[s]["name"]
        if s in rules:
            return cont[rules[s]["content"]]["name"]
        if s in cl:
            return cl[s]["name"]
        if s in cont:
            return cont[s]["name"]
        p = str(s).split("/")
        return cont[p[1]]["name"] if len(p) > 1 and p[1] in cont else E.SPECIAL.get(s) or E.run_name(pack, s) or str(s)
    return f


def plan_ledger(acc, spec, pack):
    """계획 시각까지의 누적 수지(그 분을 관측한 표본 평균). 이미 첫 회차를 끝낸 표본은 값을 늘여 쓰지 않는다."""
    names = {k: v["name"] for k, v in pack["currencies"].items()}
    out = []
    for T in sorted(acc["pled"], key=float):
        d = acc["pled"][T]
        out.append({"plan": float(T), "n": d["n"],
                    "rows": [dict({"item": it, "name": names[it], "opening": r[0] / d["n"], "closing": r[8] / d["n"]},
                                  **{f: r[i + 1] / d["n"] for i, f in enumerate(FLOWS)}) for it, r in d["rows"].items()]})
    return out


def band(acc, grid, crit):
    """성장 수준의 시간 변화: 각 시각의 P10·P50·P90(그 시각을 관측한 표본), 관측 수."""
    key = "|".join(str(x) for x in (crit["kind"], crit["measure"], crit["char"]))
    out = []
    for T, c in zip(grid, acc["grid"].get(key) or []):
        c = Counter({v: k for v, k in c.items() if v is not None})
        ended, un = c.pop("ended", 0), c.pop("unobs", 0)
        if not sum(c.values()):
            break                                         # 이 시각을 관측한 표본이 하나도 없다(값을 늘여 그리지 않는다)
        out.append(dict(value_stats(c), t=T, ended=ended, unobs=un))
    return out


# ---------------------------------------------------------------- 변경 전후(같은 표본 쌍)
def compare(rows_a, rows_b, spec_a, spec_b):
    """같은 표본 번호끼리 짝지어 차이를 센다. 한쪽만 달성한 표본을 빼고 평균 내지 않도록 네 갈래 인원을 함께 준다."""
    A = {r["i"]: r for r in rows_a}
    B = {r["i"]: r for r in rows_b}
    ids = sorted(set(A) & set(B))
    out = {"pairs": len(ids), "only_a": len(set(A) - set(B)), "only_b": len(set(B) - set(A)), "criteria": [], "chapters": [], "comps": []}

    def pair(ga, gb):
        both, days, c = [], [], Counter()
        for i in ids:
            a = None if A[i].get("tech") else ga(A[i])
            b = None if B[i].get("tech") else gb(B[i])
            if a is not None and b is not None:
                both.append(b[0] - a[0])
                days.append(b[2] - a[2])                  # 경과일은 플레이 분과 반대로 움직일 수 있다(대기하던 날을 채워 논 경우)
                c["faster" if b[0] < a[0] - EPS else "slower" if b[0] > a[0] + EPS else "same"] += 1
            else:
                c["only_a" if a is not None else "only_b" if b is not None else "neither"] += 1
        d = _dist(both)
        return {"both": len(both), "mean": d["mean"], "p50": d["p50"], "day": _dist(days)["mean"],
                "day_faster": sum(1 for x in days if x < 0), "day_slower": sum(1 for x in days if x > 0),
                **{k: c[k] for k in ("faster", "slower", "same", "only_a", "only_b", "neither")}}
    kb = {c["key"]: i for i, c in enumerate(spec_b["criteria"])}
    for i, c in enumerate(spec_a["criteria"]):
        j = kb.get(c["key"])
        if j is not None and not (c["unset"] or c["off"] or spec_b["criteria"][j]["off"]):
            out["criteria"].append(dict(key=c["key"], **pair(lambda r: r["cr"][i]["first"], lambda r: r["cr"][j]["first"])))
    km = {m["key"]: i for i, m in enumerate(spec_b["comps"])}
    for i, m in enumerate(spec_a["comps"]):
        j = km.get(m["key"])
        if j is not None:
            out["comps"].append(dict(key=m["key"], **pair(lambda r: r["cp"][i]["first"], lambda r: r["cp"][j]["first"])))
    for i, c in enumerate(spec_a["chapters"]):
        out["chapters"].append(dict(key=c["key"], **pair(lambda r: r["ch"][i][1], lambda r: r["ch"][i][1])))
    return out


def first_diff(ra, rb, pack, ix):
    """두 조건의 같은 표본에서 거래가 처음 달라지는 분(플레이). 끝까지 같으면 None. 그 앞까지는 모든 뽑기·거래가 같다."""
    if ra.get("error") or rb.get("error"):
        return None
    for n, (x, y) in enumerate(zip(ra["tx"], rb["tx"])):
        if list(x) != list(y):
            return round(min(Line(ra, pack, ix).play(x[0]), Line(rb, pack, ix).play(y[0])), 4)
    if len(ra["tx"]) == len(rb["tx"]):
        return None
    r, n = (ra, len(rb["tx"])) if len(ra["tx"]) > len(rb["tx"]) else (rb, len(ra["tx"]))
    return round(Line(r, pack, ix).play(r["tx"][n][0]), 4)


def chain_doc(acc, spec, pack, top=5):
    """기준마다 「필요 비용 → 당시 보유 → 부족 → 받은 곳·쓴 곳」(표본 평균). entry = 챕터 진입 시점(기준에 못 미친 채 들어온 표본),
    plan = 계획 시각(그때까지 못 이룬 표본). 한 표본에서 여러 품목이 함께 모자랄 수 있다(비율 중복)."""
    names = {k: v["name"] for k, v in pack["currencies"].items()}
    label = _source_namer(pack)
    out = {}

    def tops(c, n):
        g = Counter()
        for s, q in c.items():
            g[label(s)] += q
        return [{"name": s, "mean": round(q / n, 4)} for s, q in sorted(g.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]
    for i, c in enumerate(spec["criteria"]):
        d = {}
        for k, nm in (("e", "entry"), ("p", "plan")):
            a = acc["chain"].get(f"{k}{i}")
            if not a:
                continue
            items = []
            for it, s in a["items"].items():
                items.append({"item": it, "name": names[it], "n": s["n"], "short_n": s["short_n"], "need": round(s["need"] / s["n"], 4),
                              "have": round(s["have"] / s["n"], 4), "short": round(s["short"] / s["n"], 4), "opt": round(s["opt"] / s["n"], 4),
                              "in": tops(s["in"], s["n"]), "out": tops(s["out"], s["n"])})
            items.sort(key=lambda x: (-x["short_n"], x["name"]))
            last = Counter()
            for (it, src), n in a["last"].items():
                last[(names[it], label(src))] += n
            d[nm] = {"n": a["n"], "items": items, "last": [{"name": x, "source": y, "n": n} for (x, y), n in
                                                           sorted(last.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]}
        out[c["key"]] = d
    return out


def cell_doc(acc, spec, pack, grid):
    """조건 × 플레이 유형 하나의 결과 문서(화면·엑셀·보고서가 모두 이것만 읽는다). 표본별 값(rows)을 남겨 같은 표본 쌍을 비교한다."""
    from . import journey as J
    sm = summarize(acc, spec, pack)
    curves, bands = {}, {}
    ok = [r for r in acc["rows"] if not r.get("tech")]
    for i, c in enumerate(spec["criteria"]):
        if c["unset"] or c["off"]:
            continue
        curves[c["key"]] = {b: cum_curve([r["cr"][i]["first"][k] for r in ok if r["cr"][i]["first"] is not None]) for k, b in enumerate(BASES)}
        bands[c["key"]] = band(acc, grid, c)
    for i, m in enumerate(spec["comps"]):
        curves[m["key"]] = {b: cum_curve([r["cp"][i]["first"][k] for r in ok if r["cp"][i]["first"] is not None]) for k, b in enumerate(BASES)}
    return {"summary": sm, "curves": curves, "bands": bands, "ledger": ledger_doc(acc, spec, pack), "plan_ledger": plan_ledger(acc, spec, pack),
            "chain": chain_doc(acc, spec, pack), "flow": J.flow_doc(acc["jr"], spec, pack), "fires": acc["jr"]["fires"], "timeline": timeline(ok), "rows": sorted(acc["rows"], key=lambda r: r["i"]), "grid": list(grid)}


def timeline(ok):
    """성장 공백 타임라인: 첫 회차를 끝낸(또는 관측이 끝난) 시각으로 줄 세워 P50·P90·가장 늦은 표본의 성장 시점과 최장 공백."""
    xs = sorted(ok, key=lambda r: (r["end"][0], r["i"]))
    out = []
    for nm, q in (("중앙(P50) 표본", 0.5), ("늦은(P90) 표본", 0.9), ("가장 늦은 표본", 1.0)):
        if not xs:
            break
        r = xs[rank(q, len(xs)) - 1]
        g = r["gr"]["all"]
        out.append({"name": nm, "idx": r["i"], "end": r["end"][0], "fin": r["fin"], "moments": r["gr"]["mo"], "gap": g["gap"],
                    "gap_at": g["gap_at"], "gap_day": g["gap_day"], "chapters": [[c[0][0] if c[0] else None, c[1][0] if c[1] else None] for c in r["ch"]]})
    return out


# ---------------------------------------------------------------- 실플레이 테스트에서 대조할 질문
def playtest(sm, top=3):
    """수치로 약해질 수 있다고 보이는 구간과, 실제 플레이 테스트에서 확인할 질문. 재미·체감은 여기서 판정하지 않는다."""
    gs = []
    for i, c in enumerate(sm["chapters"]):
        g = sm["growth"].get(str(i))
        if g and g["gap"]["p90"] is not None:
            gs.append((g["gap"]["p90"], i, c, g))
    gs.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for gap, i, c, g in gs[:top]:
        out.append({"ch": c["key"], "name": c["name"], "gap_p50": g["gap"]["p50"], "gap_p90": gap, "gap_day": g["gap_day"]["p90"],
                    "repeat": g["repeat"], "noreward": g["noreward"]["p90"], "zero": g["zero"], "n": g["n"],
                    "questions": [f"「{c['name']}」에서 새 성장이 없는 {gap:g}분 안에 그만둔 사람은 몇 명이고, 몇 분째인가?",
                                  "그 구간 중간에 「다음에 무엇을 얻으면 무엇을 키울 수 있는가」를 물었을 때 맞게 답한 비율은?",
                                  "그 구간 뒤 첫 성장을 한 다음 전투에서 새 장비·랭크 효과를 실제로 써 봤는가?",
                                  "실패하거나 재료가 모자랐을 때 다시 도전하겠다고 답한 비율은?"]})
    return out
