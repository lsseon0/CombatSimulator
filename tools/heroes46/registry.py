"""46차 공식 문서 등록부: 출발 목록(sources_to_check.csv) + 링크 추적으로 새로 찾은 문서(discovered_sources.csv)."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OFFICIAL = ROOT / "data/heroes_kr/official"

TYPE_BY_PREFIX = [("PR", "OFFICIAL_NOTICE"), ("G", "OFFICIAL_GUIDE"), ("P", "PATCH_NOTE"), ("N", "OFFICIAL_NOTICE"),
                  ("E", "OFFICIAL_EVENT"), ("A", "OFFICIAL_API_SPEC"), ("PROMO", "OFFICIAL_EVENT"),
                  ("PROB", "OFFICIAL_NOTICE")]


def source_type(sid):
    for pre, t in sorted(TYPE_BY_PREFIX, key=lambda x: -len(x[0])):
        if sid.startswith(pre):
            return t
    return "OFFICIAL_NOTICE"


def _read(p):
    if not p.exists():
        return []
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def documents():
    """[{id,url,label,origin,priority,found_from,source_type}] — 출발 목록 먼저, 신규 발견은 뒤."""
    out, seen = [], set()
    for r in _read(OFFICIAL / "sources_to_check.csv"):
        out.append({"id": r["id"], "url": r["url"], "label": r["label"], "origin": "starting_list",
                    "priority": r["priority"], "found_from": "", "source_type": source_type(r["id"]),
                    "precheck": r["precheck"], "target": r["target"]})
        seen.add(r["id"])
    for r in _read(OFFICIAL / "discovered_sources.csv"):
        if r["id"] in seen:
            continue
        out.append({"id": r["id"], "url": r["url"], "label": r.get("label", ""), "origin": "discovered",
                    "priority": r.get("priority", ""), "found_from": r.get("found_from", ""),
                    "source_type": r.get("source_type") or source_type(r["id"]), "precheck": "",
                    "target": r.get("target", "")})
        seen.add(r["id"])
    return out
