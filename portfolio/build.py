#!/usr/bin/env python3
"""제출용 웹 데모의 데이터를 만든다: 52차 비교표·보고서·원본 엑셀 → site/data/demo.json(성장 흐름 비교),
경로 A 원본·근거표·53차 경로 결과 → site/data/enhance.json, path.json(강화 설계). 강화 설계 화면 파일은 본편의 것을 그대로 복사한다.

    python portfolio/build.py            데이터를 새로 만든다(원본이 커밋된 상태여야 한다)
    python portfolio/build.py --check    원본에서 다시 만들어 지금 파일과 한 글자까지 같은지 본다(파일을 바꾸지 않는다)
    python portfolio/build.py --out DIR  site의 허용 목록 파일만 DIR에 복사한다(배포에 쓰는 폴더)

- 숫자는 모두 원본 표에서 읽는다. labels.json(쉬운 이름)에는 결과 숫자를 적지 못한다.
- 열은 4행 머리글의 이름으로 찾는다. 열·시트가 없거나, 겹친 행의 값이 다르거나, 사람 수가 맞지 않으면 까닭을 말하고 멈춘다.
  멈추면 이전에 만든 파일은 그대로 남는다(임시 파일에 다 쓴 뒤 바꾼다).
- 표본별 기록·원본 데이터베이스·작업 메모·인증 정보는 읽지도 내보내지도 않는다. 읽는 파일은 SOURCES가 전부다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from growthsim.journey import REASONS          # noqa: E402  멈춘 까닭의 정의는 원본 도구의 문장을 그대로 쓴다
from growthsim import enhance, enhance_path, wbrun      # noqa: E402  강화 설계의 처음 값은 본편과 같은 함수로 만든다
from growthsim.xlsx import read_book           # noqa: E402

DOC = "docs/52-money-flow"
PACK = {"A": "packs/workbook/heroes_kr_route_a_52.xlsx", "B": "packs/workbook/heroes_kr_route_b_52.xlsx", "C": "packs/workbook/heroes_kr_route_c_52.xlsx"}
SOURCES = [f"{DOC}/comparison.xlsx", f"{DOC}/report.md", f"{DOC}/README.md", *PACK.values()]
ENH = {"guide": "packs/enhance/heroes_kr.json", "path": "docs/53-enhance-design/path.json"}
UI = {"enhance_ui.js": "growthsim/web/static/enhance_ui.js", "enhance_ui.css": "growthsim/web/static/enhance_ui.css"}      # 본편과 데모가 같은 화면을 쓴다
SOURCES += [*ENH.values(), *UI.values()]
SITE = HERE / "site"
# 배포하는 파일은 이것뿐이다. 여기에 없는 파일이 site에 있으면 멈춘다.
ALLOW = ["index.html", "design.css", "design.js", "enhance_ui.js", "enhance_ui.css", "enhance_calc.js", "data/enhance.json", "data/path.json",
         "flow.html", "style.css", "model.js", "app.js", "icon.svg", "data/demo.json", "data/build.json",
         "fonts/title.woff2", "fonts/text.woff2", "fonts/OFL-title.txt", "fonts/OFL-text.txt"]
NEVER = "미도달"
FIELDS = ["n", "done", "ontime", "mean", "p50", "p90", "p95", "miss", "prev50", "prev90", "idle50", "idle90", "idlemax", "why", "dmean", "d50", "d90"]
COLUMN = {"n": "표본", "done": "달성", "ontime": "기한 내 달성률", "mean": "달성자 평균", "p50": "P50", "p90": "P90", "p95": "P95", "miss": "미달",
          "prev50": "직전 뒤 P50", "prev90": "직전 뒤 P90", "idle50": "무투자 P50", "idle90": "무투자 P90", "idlemax": "무투자 최대", "why": "멈춘 까닭",
          "dmean": "경과일 평균(달성자)", "d50": "경과일 P50", "d90": "경과일 P90"}
ELIXIR = "고급 강화의 비약"
HELD = "시작할 때 가진 것"
BOUND = "(캐릭터 귀속)"                            # 두 지갑 가운데 귀속 쪽. 원본 표의 생산처는 두 지갑을 합쳐 적는다


class BuildError(Exception):
    pass


def need(ok, why):
    if not ok:
        raise BuildError(why)


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Book:
    """시트를 4행 머리글의 이름으로 읽는다. 없는 시트·없는 열은 오류다."""

    def __init__(self, path, data):
        self.path, self.book, self._t = path, read_book(data), {}

    def rows(self, sheet, cols):
        need(sheet in self.book.sheets, f"{self.path}: 「{sheet}」 시트가 없습니다")
        if sheet not in self._t:
            s = self.book.sheets[sheet]
            head = {}
            for c in range(s.max_col() + 1):
                x = s.get(4, c)
                if x is not None and x.value not in (None, ""):
                    need(str(x.value) not in head, f"{self.path}: 「{sheet}」 4행에 「{x.value}」 열이 두 번 있습니다")
                    head[str(x.value)] = c
            out = []
            for r in range(5, s.max_row() + 1):
                row = {k: (s.get(r, c).value if s.get(r, c) else None) for k, c in head.items()}
                if any(v not in (None, "") for v in row.values()):
                    out.append(row)
            self._t[sheet] = (head, out)
        head, out = self._t[sheet]
        lost = [c for c in cols if c not in head]
        need(not lost, f"{self.path}: 「{sheet}」 시트에 {', '.join(lost)} 열이 없습니다(4행 머리글을 확인하세요)")
        need(out, f"{self.path}: 「{sheet}」 시트가 비어 있습니다")
        return out


def num(v, where):
    """숫자, 「미도달」, 빈칸(None)만 받는다. 0은 0으로 남는다."""
    if v is None or v == "":
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        need(v == NEVER, f"{where}: 숫자도 「미도달」도 아닌 값 {v!r}")
        return NEVER
    need(math.isfinite(v), f"{where}: 셀 수 없는 숫자 {v!r}")
    return int(v) if float(v).is_integer() else round(float(v), 6)


def route_of(v):
    m = re.match(r"경로 ([A-Z])\b", str(v))
    need(m, f"경로 이름을 읽을 수 없습니다: {v!r}")
    return m.group(1)


# ───────────────────────── 성장 순서표

def grid(cmp_, labels, wb):
    rows = cmp_.rows("성장순서표", ["경로", "조건", "하루 접속", "순서", "성장 목표", "성장 조건", "목표 분", *COLUMN.values()])
    goals, cells, same = defaultdict(OrderedDict), {}, 0
    for r in rows:
        R, c, h, no = route_of(r["경로"]), str(r["조건"]), str(r["하루 접속"]), num(r["순서"], "순서")
        at = f"성장순서표 {R}·{c}·{h}·{no}"
        need(R in labels["routes"], f"{at}: labels.json에 없는 경로")
        need(c in labels["conditions"], f"{at}: labels.json에 없는 조건")
        need(h in labels["minutes"], f"{at}: labels.json에 없는 하루 접속")
        g = (str(r["성장 목표"]), str(r["성장 조건"]), num(r["목표 분"], at))
        need(goals[R].setdefault(no, g) == g, f"{at}: 같은 순서의 목표가 조건마다 다릅니다")
        v = [None if f == "why" else num(r[COLUMN[f]], f"{at} {COLUMN[f]}") for f in FIELDS]
        v[FIELDS.index("why")] = why_of(r["멈춘 까닭"], at)
        k = (R, c, h)
        if no in cells.setdefault(k, OrderedDict()):
            need(cells[k][no] == v, f"{at}: 겹친 행의 값이 서로 다릅니다")          # 기준 조건은 두 실행에 함께 들어 있다
            same += 1
            continue
        check_row(dict(zip(FIELDS, v)), at)
        cells[k][no] = v
    for (R, c, h), t in cells.items():
        need(list(t) and set(t) == set(goals[R]), f"성장순서표 {R}·{c}·{h}: 빠진 목표 {sorted(set(goals[R]) - set(t))}")
    for R in goals:
        goals[R] = OrderedDict(sorted(goals[R].items()))
    sess = {R: {str(r["비교군 키"]): num(r["세션 분"], "플레이조건") for r in wb[R].rows("플레이조건", ["비교군 키", "세션 분"])} for R in wb}
    return goals, cells, {"read": len(rows), "same": same, "kept": sum(len(t) for t in cells.values())}, sess


def why_of(v, at):
    if v in (None, ""):
        return None
    out, names = [], {n: k for k, (n, _d) in REASONS.items()}
    for part in str(v).split(" · "):
        m = re.fullmatch(r"(.+) (\d+)%", part)
        need(m and (m.group(1) in names or m.group(1) == "진단 없음"), f"{at}: 멈춘 까닭을 읽을 수 없습니다: {v!r}")
        out.append([m.group(1), int(m.group(2))])
    return out


def check_row(r, at):
    n, done = r["n"], r["done"]
    need(n and done is not None and r["miss"] is not None and done + r["miss"] == n, f"{at}: 달성 {done} + 미달 {r['miss']} ≠ 표본 {n}")
    need(r["ontime"] is not None and 0 <= r["ontime"] <= 1, f"{at}: 기한 내 달성률 {r['ontime']}은 0~1이어야 합니다")
    need(round(r["ontime"] * n) <= done, f"{at}: 기한 내 달성 인원이 달성 인원보다 많습니다")
    for q, k in ((50, "p50"), (90, "p90"), (95, "p95"), (50, "d50"), (90, "d90")):
        v = r[k]
        need(v is not None, f"{at}: {k}가 비어 있습니다")
        need((v != NEVER) == (done >= n * q / 100), f"{at}: 달성 {done}/{n}명인데 {k}={v}")
    for a, b in (("p50", "p90"), ("p90", "p95"), ("d50", "d90"), ("idle50", "idle90"), ("idle90", "idlemax")):
        if isinstance(r[a], (int, float)) and isinstance(r[b], (int, float)):
            need(r[a] <= r[b], f"{at}: {a} {r[a]} > {b} {r[b]}")
    need((r["mean"] is None) == (done == 0) and (r["dmean"] is None) == (done == 0), f"{at}: 달성자가 {done}명인데 달성자 평균이 {r['mean']}")
    need((r["prev50"] is None) == (r["prev90"] is None), f"{at}: 직전 뒤 시간이 한쪽만 있습니다")


def cross(cmp_, cells, goals):
    """조건비교 표와 성장순서표의 같은 칸이 같은지 본다(두 표를 함께 쓰므로)."""
    n = 0
    for r in cmp_.rows("조건비교", ["경로", "조건", "목표", "표본", "달성", "기한 내 달성", "P50", "P90", "P95", "경과일 P50", "경과일 P90"]):
        R, c = route_of(r["경로"]), str(r["조건"])
        hit = [no for no, g in goals[R].items() if g[0] == r["목표"]]
        need(hit, f"조건비교 {R}·{c}: 「{r['목표']}」 목표가 성장순서표에 없습니다")
        v = dict(zip(FIELDS, cells[(R, c, "base_120")][hit[-1]]))
        for col, f in (("표본", "n"), ("달성", "done"), ("P50", "p50"), ("P90", "p90"), ("P95", "p95"), ("경과일 P50", "d50"), ("경과일 P90", "d90")):
            need(num(r[col], col) == v[f], f"조건비교 {R}·{c}·{r['목표']} {col}: {r[col]} ≠ 성장순서표 {v[f]}")
        need(num(r["기한 내 달성"], "기한 내 달성") == round(v["ontime"] * v["n"]), f"조건비교 {R}·{c}·{r['목표']}: 기한 내 달성이 다릅니다")
        n += 1
    return n


# ───────────────────────── 조건

def changes_of(cmp_, labels, core):
    say = labels["change_words"]
    raw, out = defaultdict(list), {}
    for r in cmp_.rows("조건이력", ["경로", "조건", "이름", "바뀐 항목", "전", "후"]):
        raw[(route_of(r["경로"]), str(r["조건"]))].append((str(r["바뀐 항목"] or "-"), r["전"], r["후"]))
    for k, rows in raw.items():
        got, mins, ease, until = OrderedDict(), {}, {}, {}
        for what, a, b in rows:
            p = what.split(" · ")
            if what == "-":
                continue
            if p[0].startswith("가정 「") and p[1] == "콘텐츠 소요 분":
                if p[-1] == "실패":
                    continue
                m = re.match(r"가정 「(\d+레벨 .*?레이드)", p[0])
                need(m, f"조건이력 {k}: 읽을 수 없는 항목 {what!r}")
                mins[p[2]] = num(float(b), what)
                put(got, m.group(1) + " 한 판", f"{num(float(a), what):g}분", f"{num(float(b), what):g}분")
            elif p[0] == "귀속 비율":
                put(got, "레이드 골드의 귀속 비율", f"{num(float(a), what):g}%", f"{num(float(b), what):g}%")
            elif p[0] == "설정 변경":
                need(p[1] in say and str(a) in say and str(b) in say, f"labels.json change_words에 없는 말: {p[1]!r} {a!r} {b!r}")
                put(got, say[p[1]], say[str(a)], say[str(b)])
            elif p[0] in ("지급 활성", "지급 기간"):
                m = re.match(r"(.*?)(\d+)회 (?:완료|완수)$", p[1])
                if m:
                    ease.setdefault(m.group(1).strip(), {})[p[0]] = m.group(2)
                    if p[0] == "지급 기간":
                        until[m.group(1).strip()] = str(b).lstrip("~")
                elif "허가증" in p[1]:
                    q = re.search(r"하루 (\d+)장", p[1])
                    need(q, f"조건이력 {k}: 허가증 장수를 읽을 수 없습니다 {what!r}")
                    put(got, "길드 출정 허가증", "없음", f"하루 {q.group(1)}장")
                else:
                    need(p[-1] == ELIXIR and p[2] == "매 성공", f"조건이력 {k}: 처음 보는 지급 {what!r}")
                    put(got, f"레이드에서 {ELIXIR}이 나올 확률", "처음 확률", f"{core}배")
            else:
                raise BuildError(f"조건이력 {k}: 처음 보는 항목 {what!r}")
        for name, e in ease.items():
            need(set(e) == {"지급 활성", "지급 기간"}, f"조건이력 {k}: 「{name}」의 앞뒤 횟수가 짝이 맞지 않습니다")
            put(got, name, f"{e['지급 기간']}회", f"{e['지급 활성']}회({until[name]}부터)")
        out[k] = {"list": [[w, a, b, n] for (w, a, b), n in got.items()], "minutes": mins,
                  "permit": next((int(re.search(r"\d+", b).group()) for (w, _a, b) in got if w == "길드 출정 허가증"), 0),
                  "coupon": any("쿠폰" in str(b) for (_w, _a, b) in rows)}
    return out


def put(d, *k):
    d[k] = d.get(k, 0) + 1


def tag_of(rules, ev, assume):
    """근거 표시: 규칙 하나라도 가정·미확인이면 「가정」, 이용자 글이면 「이용자 글」, 모두 공식이면 「공식 규칙」."""
    s = {ev[k]["status"] for k in rules}
    return "가정" if assume or s & {"가정", "미확인"} else "이용자 글" if "커뮤니티" in s else "공식 규칙"


# ───────────────────────── 재화

def flows(cmp_):
    out = defaultdict(OrderedDict)
    for r in cmp_.rows("재화흐름", ["경로", "재화", "필요한 양", "한 번 받는 양", "횟수를 다 채운 한 주", "접속 시간 안 한 주", "채우는 날", "관측 목표까지 필요한 양",
                                "관측 목표까지 채우는 날", "쓰임", "상한"]):
        R = route_of(r["경로"])
        n = lambda c: num(r[c], f"재화흐름 {R}·{r['재화']} {c}")
        need(r["재화"] not in out[R], f"재화흐름 {R}: 「{r['재화']}」가 두 번 있습니다")
        out[R][str(r["재화"])] = {"need": n("필요한 양"), "once": n("한 번 받는 양"), "week": n("접속 시간 안 한 주"), "weekall": n("횟수를 다 채운 한 주"), "days": n("채우는 날"),
                                "aim": n("관측 목표까지 필요한 양"), "aimdays": n("관측 목표까지 채우는 날"), "cap": r["상한"], "src": [], "sink": [], "terms": {}, "cost": {}}
    for r in cmp_.rows("생산소비처", ["경로", "재화", "구분", "묶음·성장", "한 번", "한 주", "드는 양", "내용"]):
        R, it = route_of(r["경로"]), str(r["재화"])
        need(it in out[R], f"생산소비처 {R}: 「{it}」가 재화흐름 표에 없습니다")
        n = lambda c: num(r[c], f"생산소비처 {R}·{it} {c}")
        if r["구분"] == "나오는 곳":
            trade = str(r["내용"]).startswith("교환·상자(")
            out[R][it]["src"].append({"g": str(r["묶음·성장"]), "once": n("한 번"), "week": n("한 주"), "trade": trade,
                                      "names": [str(r["묶음·성장"])] if trade else str(r["내용"]).split(", ")})
        else:
            need(r["구분"] == "드는 곳", f"생산소비처 {R}·{it}: 구분 {r['구분']!r}")
            out[R][it]["sink"].append({"g": str(r["묶음·성장"]), "q": n("드는 양"), "per": str(r["내용"])})
    return out


def deals(md, routes):
    """보고서의 「실제로 오간 재화」 표(하루 120분, 1인 평균)."""
    m = re.search(r"^## 실제로 오간 재화\(시뮬레이션, 하루 120분, 1인 평균\)\n(.*?)(?=^## |\Z)", md, re.S | re.M)
    need(m, "report.md: 「실제로 오간 재화」 절이 없습니다")
    out = {}
    for h, body in re.findall(r"^### (경로 .+?)\n(.*?)(?=^### |\Z)", m.group(1), re.S | re.M):
        R, c = route_of(h), re.search(r" · (\w+) ", h + " ").group(1)
        lines = [x for x in body.splitlines() if x.startswith("|")]
        head = [x.strip() for x in lines[0].strip("|").split("|")]
        need(head == ["품목", "받은 양", "받은 곳", "쓴 양", "쓴 곳", "끝 재고"], f"report.md {h}: 표 머리글이 다릅니다 {head}")
        t = OrderedDict()
        for ln in lines[2:]:
            nm, a, frm, b, to, end = [x.strip() for x in ln.strip().strip("|").split("|")]
            d = {"in": amount(a), "out": amount(b), "end": amount(end)}
            d["from"], d["fromrest"] = parts(frm, d["in"], f"{h} {nm} 받은 곳")
            d["to"], d["torest"] = parts(to, d["out"], f"{h} {nm} 쓴 곳")
            need(nm not in t, f"report.md {h}: 「{nm}」이 두 번 있습니다")
            t[nm] = d
        need(t, f"report.md {h}: 표가 비어 있습니다")
        need(R in routes and (R, c) not in out, f"report.md {h}: 경로·조건을 알 수 없거나 겹칩니다")
        out[(R, c)] = t
    need(out, "report.md: 실제 거래 표가 하나도 없습니다")
    return out


def amount(s):
    need(re.fullmatch(r"[\d,]+(\.\d+)?", s), f"report.md: 숫자가 아닌 양 {s!r}")
    return num(float(s.replace(",", "")), "report.md")


def parts(cell, total, at):
    out, rest = [], None
    if cell != "-":
        for p in cell.split("<br>"):
            nm, q = p.rsplit(" ", 1)
            m = re.fullmatch(r"그 밖 (\d+)곳", nm)
            if m:
                rest = [int(m.group(1)), amount(q)]
            else:
                out.append([nm, amount(q)])
    s = sum(q for _n, q in out) + (rest[1] if rest else 0)
    need(abs(s - total) <= 0.051 * (len(out) + 2), f"report.md {at}: 나눠 적은 합 {s:.1f} ≠ 전체 {total}")
    return out, rest


def group_from(d, src):
    """받은 곳을 원본 표의 묶음으로 모은다. 묶음의 합은 그 묶음의 모든 곳을 알 때만 적는다.

    「그 밖 N곳」은 이름이 적히지 않은 곳이 정확히 N곳이고 모두 한 묶음일 때만 그 묶음으로 본다. 아니면 이름이 적힌 곳을 하나씩 둔다."""
    where = {n: s["g"] for s in src if s["g"] != HELD for n in s["names"]}
    got, rest, left = dict(d["from"]), d["fromrest"], []
    if rest:
        miss = [n for n in where if n not in got]
        if len(miss) == rest[0] and len({where[n] for n in miss}) == 1 and all(n in where for n in got):
            left, tail, rest = miss, rest[1], None
    out, done = [], set()
    for n, q in d["from"]:
        g = where.get(n)
        mine = [x for x in where if where[x] == g] if g else []
        if g and (d["fromrest"] is None or all(x in got or x in left for x in mine)):
            if g not in done:
                done.add(g)
                out.append({"g": g, "q": round(sum(got.get(x, 0) for x in mine) + (tail if set(mine) & set(left) else 0), 1),
                            "names": [[x, got[x]] for x in mine if x in got], **({"rest": [[x for x in mine if x in left], tail]} if set(mine) & set(left) else {})})
        else:
            out.append({"g": n, "q": q, "names": [[n, q]], "of": g})
    if left and where[left[0]] not in done:
        out.append({"g": where[left[0]], "q": tail, "names": [], "rest": [left, tail]})
    return {"groups": sorted(out, key=lambda g: -g["q"]), "rest": rest}


def base_item(name, fl):
    """귀속 지갑의 재화는 원본 표에서 합쳐 적은 이름으로 찾는다."""
    b = name.removesuffix(BOUND)
    return name if name in fl else b if b in fl else None


def terms(R, wb, fl, deal, doc_url):
    """받는 조건(지급표: 언제·몇 개·확률)과 쓰는 조건(성장비용·성장단계: 시도마다 몇 개·성공 확률)을 이름으로 잇는다."""
    items = {str(r["품목 키"]): str(r["이름"]) for r in wb.rows("품목", ["품목 키", "이름"])}
    names = defaultdict(set)
    for it, f in fl.items():
        names[it] |= {n for s in f["src"] for n in s["names"]}
    for (r, _c), t in deal.items():
        if r == R:
            for it, d in t.items():
                if base_item(it, fl):
                    names[base_item(it, fl)] |= {n for n, _q in d["from"]}
    for r in wb.rows("지급표", ["지급 사건", "n회", "품목", "수량", "근거", "출처 이름(파생)", "지급 확률", "규칙 기타(JSON)"]):
        if json.loads(r["규칙 기타(JSON)"] or "{}").get("off"):         # 기준 조건에서 꺼 둔 지급(코어 부스트 몫 등)
            continue
        it, src = items.get(str(r["품목"])), r["출처 이름(파생)"]
        if it in fl and src in names[it]:
            p = 1 if r["지급 확률"] in (None, "") else num(r["지급 확률"], "지급 확률")
            basis = str(r["근거"] or "")
            fl[it]["terms"].setdefault(src, []).append({"when": str(r["지급 사건"]), "nth": num(r["n회"], "n회"), "q": num(r["수량"], "수량"), "p": p,
                                                        "guess": "가정" in basis, "docs": docs_in(basis, doc_url)})
    chance = {(str(r["대상 키"]), str(r["단계"])): (num(r["성공 확률"], "성공 확률") if "성공 확률" in r else None, r.get("실패 결과"), r.get("연속 실패 뒤 성공 확률"), docs_in(str(r["메모"] or ""), doc_url))
              for r in wb.rows("성장단계", ["대상 키", "단계", "메모"])}
    for r in wb.rows("성장비용", ["성장 키", "품목", "수량", "성장 이름(파생)", "단계"]):
        it = items.get(str(r["품목"]))
        if it in fl and r["성장 이름(파생)"]:
            p, bad, streak, docs = chance.get((str(r["성장 키"]), str(r["단계"])), (None, None, None, []))
            fl[it]["cost"][str(r["성장 이름(파생)"])] = {"q": num(r["수량"], "성장비용 수량"), "p": p, "fail": None if bad in (None, "") else str(bad), "docs": docs,
                                                    "streak": [float(x) for x in str(streak).split(",")] if streak not in (None, "") else None}


def docs_in(text, doc_url):
    seen = OrderedDict((c, 1) for c in re.findall(r"(?<![A-Za-z0-9])([GPN]\d{2,5})(?![0-9])", text))
    return [c for c in seen if doc_url(c)]


def doc_urls(cmp_, wb):
    """문서 번호 → 공식 주소. 근거표에 적힌 주소만 쓰고, 같은 갈래의 문서가 모두 같은 꼴일 때만 번호로 주소를 만든다."""
    known, shape = {}, defaultdict(set)
    for r in cmp_.rows("규칙근거", ["문서", "출처"]):
        if r["문서"] and r["출처"]:
            known[str(r["문서"])] = str(r["출처"])
    for k, u in known.items():
        m = re.fullmatch(r"([GPN])(\d+)", k)
        if m:
            need(u.endswith("postno=" + m.group(2)), f"규칙근거 {k}: 문서 번호와 주소가 다릅니다 {u}")
            shape[m.group(1)].add(u[:-len(m.group(2))])

    def url(code):
        if code in known:
            return known[code]
        s = shape.get(code[0], set())
        return next(iter(s)) + code[1:] if len(s) == 1 else None
    return url


# ───────────────────────── 하루 한 바퀴·달력

def raids(R, wb, f, changes, conds):
    """비약을 주는 레이드의 하루 횟수와 한 판 시간(원본 표와 조건이력에서 셈한 규칙 값이고 시뮬레이션 평균이 아니다)."""
    mins = {str(r["이름"]): (str(r["콘텐츠 키"]), num(r["성공 분"], "성공 분")) for r in wb.rows("콘텐츠", ["콘텐츠 키", "이름", "성공 분"])}
    runs = {str(r["콘텐츠"]): (num(r["성공 횟수"], "성공 횟수"), str(r["기간"])) for r in wb.rows("출정횟수", ["콘텐츠", "성공 횟수", "기간"])}
    out = []
    for s in f["src"]:
        for n in s["names"]:
            if n in mins and mins[n][0] in runs:
                k, m = mins[n]
                times, per = runs[k]
                need(per == "하루", f"경로 {R} {n}: 출정 횟수 기간 {per!r}")
                out.append({"n": n, "g": s["g"], "times": times, "min": {i: changes[(R, c)]["minutes"].get(n, m) for c, i in conds.items()}})
    need(out, f"경로 {R}: 비약을 주는 레이드를 찾지 못했습니다")
    return sorted(out, key=lambda x: (x["g"], x["n"]))


def setting(wb, key):
    for r in wb.rows("설정", ["설정 키", "값(JSON)"]):
        if r["설정 키"] == key:
            return json.loads(r["값(JSON)"])
    raise BuildError(f"{wb.path}: 설정 {key}가 없습니다")


# ───────────────────────── 묶기

def assemble(data):
    labels = json.loads((HERE / "labels.json").read_text(encoding="utf-8"))
    no_numbers(labels)
    cmp_ = Book(SOURCES[0], data[SOURCES[0]])
    md, readme = data[SOURCES[1]].decode("utf-8"), data[SOURCES[2]].decode("utf-8")
    wb = {R: Book(p, data[p]) for R, p in PACK.items()}
    goals, cells, count, sess = grid(cmp_, labels, wb)
    crossed = cross(cmp_, cells, goals)
    need(set(goals) == set(PACK) == set(labels["routes"]), f"경로가 다릅니다: {sorted(goals)}")
    doc_url = doc_urls(cmp_, wb)
    ev = OrderedDict()
    for r in cmp_.rows("규칙근거", ["키", "규칙", "문서", "근거값", "단위", "상태", "사유·필요한 것", "출처"]):
        ev[str(r["키"])] = {"rule": str(r["규칙"]), "status": str(r["상태"]), "doc": r["문서"], "url": r["출처"], "value": r["근거값"], "off": all(r[f"단계({R})"] in (None, "실행에 쓰지 않음") for R in "ABC")}
    status = Counter(e["status"] for e in ev.values())
    need(set(status) <= {"공식", "커뮤니티", "가정", "미확인"}, f"규칙근거의 상태 {sorted(status)}")
    core = re.fullmatch(r"\d+ / (\d+)", str(ev["core_boost"]["value"]))
    need(core, "규칙근거 core_boost의 배율을 읽을 수 없습니다")
    changes, fl, dl = changes_of(cmp_, labels, core.group(1)), flows(cmp_), deals(md, goals)

    basis = re.search(r"기준일은 .*?(\d{4}-\d{2}-\d{2})", readme)
    need(basis, "README.md: 기준일을 찾지 못했습니다")
    seen = {}
    for R in PACK:                                          # 보고서가 이 원본 파일로 만든 것인지: 파일 해시 앞부분과 관측 일수를 대조한다
        m = re.search(rf"^\| 경로 {R}\(.*?\) 원본 \| (\S+) · `([0-9a-f]+)` · 관측 (\d+)일 \|$", md, re.M)
        need(m and PACK[R].endswith(m.group(1)), f"report.md: 경로 {R}의 원본 줄이 없습니다")
        need(sha(data[PACK[R]]).startswith(m.group(2)), f"경로 {R}: 보고서를 만든 원본({m.group(2)})과 지금 파일이 다릅니다")
        seen[R] = int(m.group(3))

    routes = []
    for R, L in labels["routes"].items():
        conds = [c for c in labels["conditions"] if any(k[:2] == (R, c) for k in cells)]
        base = [c for c in conds if labels["conditions"][c].get("base")]
        need(len(base) == 1, f"경로 {R}: 기준 조건이 {len(base)}개입니다")
        need(set(labels["conditions"][c]["id"] for c in conds).__len__() == len(conds), f"경로 {R}: 조건 id가 겹칩니다")
        terms(R, wb[R], fl[R], dl, doc_url)
        clock = setting(wb[R], "calendar.clock")
        need(clock["on"] and clock["start_date"] == basis.group(1), f"경로 {R}: 시작 날짜 {clock['start_date']} ≠ 기준일 {basis.group(1)}")
        names = Counter(g[0] for g in goals[R].values())
        items = OrderedDict()
        for it, f in fl[R].items():
            items[it] = {k: v for k, v in f.items() if v not in (None, {}, [])} | {"src": f["src"], "sink": f["sink"]}
        hero = [no for no, g in goals[R].items() if g[0] == L["hero"]]
        need(hero, f"경로 {R}: 대표 목표 「{L['hero']}」이 없습니다")
        full = str(wb[R].rows("기본정보", ["항목", "값"]) and next(r["값"] for r in wb[R].rows("기본정보", ["항목", "값"]) if r["항목"] == "title"))
        start = re.search(r"경로 \w: ?(.*?)\)", full)
        need(start, f"경로 {R}: 시작 조건을 읽을 수 없습니다 {full!r}")
        routes.append({
            "id": L["id"], "name": L["name"], "from": start.group(1), "about": L["start"], "why": L["why"], "hero": hero[-1], "days": seen[R],
            "clock": {"start": clock["start_date"], "login": clock["start_minute"], "reset": clock["reset_minute"], "weekday": clock["week_day"]},
            "goals": [{"no": no, "name": g[0], "short": re.sub(r"^\d+레벨 (?=\S)", "", g[0]), "cond": g[1], "plan": g[2], "twin": names[g[0]] > 1} for no, g in goals[R].items()],
            "conds": [cond_of(R, c, labels, ev, changes, cells, sess) for c in conds],
            "raids": raids(R, wb[R], fl[R][ELIXIR], changes, {c: labels["conditions"][c]["id"] for c in conds}),
            "items": items,
            "deals": {labels["conditions"][c]["id"]: {it: {**{k: d[k] for k in ("in", "out", "end", "to", "torest")}, "of": base_item(it, fl[R]), "by": group_from(d, fl[R][base_item(it, fl[R])]["src"] if base_item(it, fl[R]) else [])} for it, d in t.items()}
                      for (r, c), t in dl.items() if r == R}})
    combos = [{"route": labels["routes"][R]["id"], "cond": labels["conditions"][c]["id"], "minutes": sess[R][h], "rows": [t[no] for no in goals[R]]} for (R, c, h), t in cells.items()]
    need(len({(x["route"], x["cond"], x["minutes"]) for x in combos}) == len(combos), "경로·조건·하루 접속 조합이 겹칩니다")
    samples = {r[FIELDS.index("n")] for x in combos for r in x["rows"]}
    need(len(samples) == 1, f"표본 수가 조합마다 다릅니다 {samples}")
    order = {r["id"]: i for i, r in enumerate(routes)}
    combos.sort(key=lambda x: (order[x["route"]], [c["id"] for c in routes[order[x["route"]]]["conds"]].index(x["cond"]), x["minutes"]))
    rules = sorted({k for c in labels["conditions"].values() for k in c["rules"]} | {k for v in labels["sources"].values() for k in v} | set(labels["methods"]), key=list(ev).index)
    codes = sorted({d for r in routes for f in r["items"].values() for x in [*[z for v in f.get("terms", {}).values() for z in v], *f.get("cost", {}).values()] for d in x["docs"]})
    demo = {
        "basis": basis.group(1), "samples": samples.pop(), "never": NEVER, "fields": FIELDS,
        "minutes": sorted({(m, labels["minutes"][h]) for R in sess for h, m in sess[R].items()}),
        "reasons": {n: d for n, d in REASONS.values()}, "status": dict(status), "rules": {k: ev[k] for k in rules}, "docs": {c: doc_url(c) for c in codes},
        "methods": labels["methods"], "sources": labels["sources"], "time_ask": labels["time_ask"], "elixir": {"item": ELIXIR, "box": box_of(fl, labels)},
        "cases": [case_of(c, labels, goals, cells, sess) for c in labels["cases"]], "routes": routes, "combos": combos}
    finite(demo, "demo")
    counts = {"성장순서표 행": count["read"], "기준 조건이 겹친 같은 행": count["same"], "쓴 행": count["kept"], "경로×조건": len({k[:2] for k in cells}), "경로×조건×하루 접속": len(cells),
              "조건비교와 대조한 칸": crossed, "실제 거래 표": len(dl), "규칙 근거": len(ev), "목표": {labels["routes"][R]["id"]: len(g) for R, g in goals.items()}}
    return demo, counts


def cond_of(R, c, labels, ev, changes, cells, sess):
    L = labels["conditions"][c]
    lost = [k for k in L["rules"] if k not in ev]
    need(not lost, f"labels.json 조건 {c}: 규칙근거에 없는 규칙 {lost}")
    ch = changes.get((R, c))
    need(ch is not None, f"조건이력에 {R}·{c}가 없습니다")
    need(bool(ch["list"]) != bool(L.get("base")), f"조건 {R}·{c}: 기준 조건에만 바뀐 항목이 없어야 합니다")
    out = {"id": L["id"], "key": c, "name": L["name"], "ask": L.get("ask"), "desc": L["desc"], "base": bool(L.get("base")), "tag": "기준" if L.get("base") else tag_of(L["rules"], ev, L.get("assume")),
           "rules": L["rules"], "changes": ch["list"], "permit": ch["permit"], "coupon": ch["coupon"], "minutes": sorted(sess[R][h] for (r, k, h) in cells if (r, k) == (R, c))}
    if L["id"] == "all":
        out["desc"] += " " + labels["all_extra"][R]
    return out


def case_of(c, labels, goals, cells, sess):
    R = c["route"]
    no = [n for n, g in goals[R].items() if g[0] == c["goal"]]
    need(no, f"사례 {c['id']}: 목표 「{c['goal']}」이 없습니다")
    out = {"id": c["id"], "name": c["name"], "route": labels["routes"][R]["id"], "by": c["by"], "base": labels["conditions"][c["base"]]["id"], "goal": no[-1], "slow": c["slow"]}
    if c["by"] == "condition":
        for k in (c["base"], c["comp"]):
            need((R, k, c["minutes"]) in cells, f"사례 {c['id']}: {R}·{k}·{c['minutes']} 결과가 없습니다")
        out |= {"minutes": sess[R][c["minutes"]], "comp": labels["conditions"][c["comp"]]["id"]}
    return out


def box_of(fl, labels):
    """비약을 주는 상자: 「… 개봉」이라는 생산처와 이름이 이어지는 재화. 상자가 들어오는 조건과 한 주 개수까지 함께 낸다."""
    out = {}
    for R, items in fl.items():
        opens = [s for s in items[ELIXIR]["src"] if s["trade"] and s["g"].endswith(" 개봉")]
        need(len(opens) == 1, f"경로 {R}: 비약 상자 생산처가 {len(opens)}개입니다")
        nm = opens[0]["g"].removesuffix(" 개봉")
        hit = [k for k in items if k == nm or k.startswith(nm + " (")]
        need(len(hit) == 1 and len(items[hit[0]]["src"]) == 1, f"경로 {R}: 「{nm}」 재화를 하나로 정할 수 없습니다")
        b = items[hit[0]]["src"][0]
        need(b["week"] and opens[0]["week"] % b["week"] == 0, f"경로 {R}: 상자와 비약의 한 주 개수가 맞지 않습니다")
        out[labels["routes"][R]["id"]] = {"name": nm, "open": opens[0]["g"], "why": b["names"], "week": b["week"], "gives": int(opens[0]["week"] / b["week"])}
    return out


def no_numbers(labels):
    """쉬운 이름에 결과 숫자를 적지 못하게 한다. 원본에서 찾는 데 쓰는 칸(키·목표 이름)만 예외다."""
    skip = {"hero", "goal", "rules", "minutes", "base", "comp", "route", "sources", "methods"}

    def walk(v, path):
        if isinstance(v, dict):
            for k, x in v.items():
                if k not in skip:
                    walk(x, path + [k])
        elif isinstance(v, list):
            for x in v:
                walk(x, path)
        elif isinstance(v, str):
            need(not re.search(r"\d", v), f"labels.json {'/'.join(path)}: 숫자는 적을 수 없습니다 「{v}」")
    walk(labels, [])


def finite(v, path):
    if isinstance(v, dict):
        for k, x in v.items():
            finite(x, f"{path}.{k}")
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            finite(x, f"{path}[{i}]")
    elif isinstance(v, float):
        need(math.isfinite(v), f"{path}: 셀 수 없는 숫자")


def dump(v, indent=None):
    return (json.dumps(v, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":")) + "\n").encode("utf-8")


# ───────────────────────── 실행

def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, check=True).stdout


def read_sources():
    out = {}
    for p in SOURCES:
        need((ROOT / p).is_file(), f"원본이 없습니다: {p}")
        out[p] = (ROOT / p).read_bytes()
    return out


def design_files(data):
    """강화 설계 화면이 읽는 파일 {이름: 내용}. 처음 값은 본편 API와 같은 함수(enhance_path.base_doc)가 만들고, 경로 결과는 같은 원본으로 돌린 것만 받는다."""
    res = wbrun.compile_source(data[PACK["A"]])
    need(res.get("pack"), f"{PACK['A']}: 검증 오류가 있는 원본입니다")
    ex = next(x for x in wbrun.EXAMPLES if x[1] == Path(PACK["A"]).name)
    guide = json.loads(data[ENH["guide"]])
    need(guide == enhance_path.guide_of(res["info"].get("game")), f"{ENH['guide']}: 이 원본이 쓰는 근거표가 아닙니다")
    base = enhance_path.base_doc(res["pack"], {"id": f"ex-{ex[0]}", "name": ex[1], "label": ex[2], "sha": sha(data[PACK["A"]])}, res["info"].get("game"))
    base.update(shorts=enhance.SHORTS, metrics=enhance.METRICS)
    path = json.loads(data[ENH["path"]])
    need(path["sha"] == base["source"]["sha"], f"{ENH['path']}: 지금 원본이 아닌 원본으로 돌린 결과입니다. tools/heroes53을 다시 돌리세요")
    have = {p["key"] for r in path["runs"] for p in r["plans"]}
    lost = [p["name"] for p in base["design"]["plans"] if enhance.path_key(base["design"], p) not in have]
    need(not lost, f"{ENH['path']}: 처음 놓이는 안의 경로 결과가 없습니다: {', '.join(lost)}")
    finite(path, "path")
    return {"data/enhance.json": dump(base), "data/path.json": data[ENH["path"]], **{k: data[p] for k, p in UI.items()}}


def record(data, demo_bytes, counts, commit):
    return {"설명": "이 데모의 숫자를 만든 원본. 커밋의 파일을 읽어 같은 해시가 나오면 같은 원본이다.",
            "저장소": "https://github.com/lsseon0/combatsimulator", "커밋": commit, "원본": [{"파일": p, "sha256": sha(b), "크기": len(b)} for p, b in data.items()],
            "세어 본 것": counts, "결과": {"파일": "data/demo.json", "sha256": sha(demo_bytes), "크기": len(demo_bytes)}}


def site_files(site=SITE):
    return sorted(p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file())


def check_site(site=SITE):
    have = site_files(site)
    extra, lost = sorted(set(have) - set(ALLOW)), sorted(set(ALLOW) - set(have))
    need(not extra, f"배포 폴더에 허용 목록에 없는 파일이 있습니다: {', '.join(extra)}")
    need(not lost, f"배포 폴더에 빠진 파일이 있습니다: {', '.join(lost)}")


def write(path, b):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(b)
    tmp.replace(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="다시 만들어 지금 파일과 같은지만 본다")
    ap.add_argument("--out", help="허용 목록 파일만 이 폴더에 복사한다(비어 있거나 없는 폴더)")
    a = ap.parse_args(argv)
    try:
        data = read_sources()
        demo, counts = assemble(data)
        db, rec, made = dump(demo), SITE / "data" / "build.json", design_files(data)
        if a.check or a.out:
            need(rec.is_file(), "data/build.json이 없습니다. 먼저 python portfolio/build.py를 실행하세요")
            old = json.loads(rec.read_text(encoding="utf-8"))
            need((SITE / "data" / "demo.json").read_bytes() == db, "data/demo.json이 원본에서 다시 만든 결과와 다릅니다. python portfolio/build.py로 다시 만드세요")
            need(rec.read_bytes() == dump(record(data, db, counts, old["커밋"]), 1), "data/build.json이 원본과 맞지 않습니다")
            for f, b in made.items():
                need((SITE / f).is_file() and (SITE / f).read_bytes() == b, f"{f}: 원본에서 다시 만든 결과와 다릅니다. python portfolio/build.py로 다시 만드세요")
            check_site()
        else:
            head = git("rev-parse", "HEAD").decode().strip()
            for p, b in data.items():                       # 기록에 적는 커밋에 정말 이 파일들이 들어 있어야 한다
                need(git("show", f"{head}:{p}") == b, f"{p}: 커밋하지 않은 변경이 있습니다. 원본을 커밋한 뒤 만드세요")
            if rec.is_file():                               # 원본이 그대로면 처음 만든 커밋을 유지한다(화면만 고친 커밋마다 기록이 바뀌지 않게)
                old = json.loads(rec.read_text(encoding="utf-8"))
                if [x["sha256"] for x in old["원본"]] == [sha(b) for b in data.values()]:
                    head = old["커밋"]
            write(SITE / "data" / "demo.json", db)
            for f, b in made.items():
                write(SITE / f, b)
            write(rec, dump(record(data, db, counts, head), 1))
        if a.out:
            out = Path(a.out)
            need(not out.exists() or not any(out.iterdir()), f"{out}: 비어 있지 않은 폴더입니다")
            for f in ALLOW:
                (out / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(SITE / f, out / f)
    except (BuildError, OSError, KeyError, ValueError, subprocess.CalledProcessError) as e:
        print(f"멈춤: {e}", file=sys.stderr)
        return 1
    print(f"{'확인' if a.check else '완료'}: 조합 {counts['경로×조건×하루 접속']}개 · 행 {counts['쓴 행']}개(겹친 같은 행 {counts['기준 조건이 겹친 같은 행']}개 제외) · demo.json {len(db):,}바이트")
    return 0


if __name__ == "__main__":
    sys.exit(main())
