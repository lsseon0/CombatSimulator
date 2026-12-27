"""46차 마영전 공식 공개 자료 수집기(표준 라이브러리만).

- 공개 게시물만 순차로 받는다(요청 사이 최소 간격 DELAY초). 로그인·우회·비공개 경로는 쓰지 않는다.
- 원문은 로컬 캐시(webdata/heroes46/raw, 커밋 안 함)에만 둔다. 같은 URL은 캐시를 쓴다(--refresh로 다시 받음).
- 요청마다 fetch_log.jsonl에 URL·최종 URL·상태·크기·SHA-256·시각을 남긴다. 실패는 재시도(지수 대기) 후 실패로 기록한다.
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path(os.environ.get("HEROES46_CACHE", ROOT / "webdata" / "heroes46"))
RAW = CACHE / "raw"
LOG = CACHE / "fetch_log.jsonl"
DELAY = float(os.environ.get("HEROES46_DELAY", "1.5"))
UA = "CombatSimulator-research/46 (public guide reader; sequential, cached)"
_last = [0.0]


def key_of(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]


def cached(url):
    p = RAW / f"{key_of(url)}.bin"
    m = RAW / f"{key_of(url)}.json"
    if p.exists() and m.exists():
        return p.read_bytes(), json.loads(m.read_text(encoding="utf-8"))
    return None, None


def fetch(url, refresh=False, tries=4):
    """(bytes 또는 None, 메타). 메타: url, final_url, status, sha256, size, fetched_at, error, from_cache."""
    if not refresh:
        b, m = cached(url)
        if b is not None:
            return b, dict(m, from_cache=True)
    RAW.mkdir(parents=True, exist_ok=True)
    err = None
    for i in range(tries):
        wait = DELAY - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read()
                meta = {"url": url, "final_url": r.geturl(), "status": r.status, "size": len(body),
                        "sha256": hashlib.sha256(body).hexdigest(), "content_type": r.headers.get("Content-Type"),
                        "last_modified": r.headers.get("Last-Modified"),
                        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "error": None}
                (RAW / f"{key_of(url)}.bin").write_bytes(body)
                (RAW / f"{key_of(url)}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
                _log(dict(meta, attempt=i + 1))
                return body, dict(meta, from_cache=False)
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}"
            if e.code in (400, 401, 403, 404, 410):
                break
        except Exception as e:  # noqa: BLE001 — 네트워크 오류는 기록 후 재시도
            err = f"{type(e).__name__}: {e}"
        time.sleep(min(30, 2 ** (i + 1)))
    meta = {"url": url, "final_url": None, "status": None, "size": 0, "sha256": None,
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "error": err}
    _log(dict(meta, attempt=tries))
    return None, dict(meta, from_cache=False)


def _log(rec):
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def text(url, refresh=False):
    b, m = fetch(url, refresh)
    return (b.decode("utf-8", errors="replace") if b is not None else None), m


if __name__ == "__main__":
    for u in sys.argv[1:]:
        b, m = fetch(u)
        print(m["status"], m["size"], m["sha256"], u, m.get("error") or "")
