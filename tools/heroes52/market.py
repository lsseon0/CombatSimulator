"""거래소 시세: 넥슨 Open API 「최근 1주 아이템 거래 기록 조회」를 받아 품목마다 최신 평균·최소·최대 거래가로 정리한다.

실행: NXOPEN_API_KEY=<키> PYTHONPATH=. python tools/heroes52/market.py --out webdata/market.json
     (키를 대신 넣어 주는 네트워크 안에서는 --proxy-key를 붙이고 환경변수 없이 실행한다)
- 명세: https://openapi.nexon.com/ko/game/heroes/?id=30  (GET https://open.api.nexon.com/heroes/v2/marketplace/market-history)
- 명세가 적은 것: 최근 1주만 준다, 최근 24시간에 10건 넘게 거래된 품목만 나온다, 갱신은 평균 10분 뒤, 받은 자료는 30일 안에 다시 받아야 한다
- 그래서 받은 값은 커밋하지 않는 폴더(webdata/)에만 둔다. 키는 환경변수로만 읽고 어디에도 적지 않는다
- 값이 없으면 빈칸으로 두고 까닭을 적는다. 0원이나 어림값을 넣지 않는다
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

URL = "https://open.api.nexon.com/heroes/v2/marketplace/market-history"
HEADER = "x-nxopen-api-key"
ENV = "NXOPEN_API_KEY"
# 이 원본의 성장에 드는 재료(이름은 공식 품목 표 그대로)
ITEMS = ("고급 강화의 비약", "강화의 비약", "뉴에라의 강화석", "뉴에라의 광석", "뉴에라의 가죽", "뉴에라의 옷감", "봉인의 힘: 파편", "자르딘 강철", "프리미엄 강화의 룬")
WAIT = 0.4                                             # 개발 단계 키의 한도(초당 5건 · 하루 1,000건) 아래로


def fetch(item, key, opener=urllib.request.urlopen, pages=20, wait=WAIT):
    """한 품목의 거래 기록 전부(쪽 넘김 포함). 오류는 (None, 까닭)."""
    rows, cursor = [], None
    for _ in range(pages):
        q = {"item_name": item, **({"cursor": cursor} if cursor else {})}
        req = urllib.request.Request(f"{URL}?{urllib.parse.urlencode(q)}", headers={HEADER: key, "accept": "application/json"})
        try:
            with opener(req, timeout=30) as r:
                doc = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read().decode("utf-8")).get("error") or {}
            except (ValueError, AttributeError):
                err = {}
            return None, f"HTTP {e.code} {err.get('name') or ''} {err.get('message') or ''}".strip()
        except (urllib.error.URLError, OSError, ValueError) as e:
            return None, f"연결 실패: {type(e).__name__}"
        rows += doc.get("item") or []
        cursor = doc.get("next_cursor")
        if not cursor:
            break
        time.sleep(wait)
    return rows, None


def latest(item, rows):
    """이름이 정확히 같은 줄 가운데 가장 늦게 갱신된 것. 없으면 None. 옵션이 붙은 줄(강화·인챈트)은 재료가 아니므로 쓰지 않는다."""
    own = [r for r in rows if r.get("item_name") == item and not (r.get("item_option") or {}).get("enhancement_level")
           and isinstance(r.get("average_price"), (int, float)) and r["average_price"] > 0 and r.get("date_update")]
    if not own:
        return None
    last = max(own, key=lambda r: r["date_update"])
    return {"item": item, "average": last["average_price"], "min": last.get("min_price"), "max": last.get("max_price"), "updated": last["date_update"], "records": len(own), "week_low": min(r["average_price"] for r in own), "week_high": max(r["average_price"] for r in own)}


def collect(items, key, opener=urllib.request.urlopen, wait=WAIT):
    out, miss = [], []
    for it in items:
        rows, err = fetch(it, key, opener, wait=wait)
        got = latest(it, rows) if rows else None
        if got:
            out.append(got)
        else:
            miss.append({"item": it, "why": err or ("이름이 같은 거래 기록이 없음" if rows else "최근 24시간 거래가 10건이 안 되거나 거래할 수 없는 품목")})
        time.sleep(wait)
    return {"source": URL, "prices": out, "missing": miss}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="webdata/market.json", help="저장할 파일(커밋하지 않는 폴더)")
    ap.add_argument("--item", action="append", help="품목 이름(여러 번 쓸 수 있음). 없으면 이 원본의 성장 재료")
    ap.add_argument("--proxy-key", action="store_true", help="네트워크가 키를 대신 넣어 준다")
    a = ap.parse_args(argv)
    key = os.environ.get(ENV) or ("injected-by-proxy" if a.proxy_key else "")
    if not key:
        print(f"키가 없어 시세를 받지 않았습니다. 넥슨 Open API에서 발급한 키를 환경변수 {ENV}에 넣고 다시 실행하세요.", file=sys.stderr)
        return 2
    doc = collect(a.item or ITEMS, key)
    if not doc["prices"]:
        print("받은 시세가 없습니다: " + " / ".join(f"{m['item']}({m['why']})" for m in doc["missing"]), file=sys.stderr)
        return 1
    p = Path(a.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in doc["prices"]:
        print(f"{r['item']}: 평균 {r['average']:,} (최소 {r['min']:,} · 최대 {r['max']:,}) 갱신 {r['updated']}")
    for m in doc["missing"]:
        print(f"{m['item']}: 없음 — {m['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
