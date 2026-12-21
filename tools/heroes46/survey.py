"""캐시된 원문만 읽어 문서별 개요(제목·기준일 문구·표·이미지·공식 링크)를 낸다(네트워크 요청 없음)."""
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.heroes46.fetch import cached  # noqa: E402
from tools.heroes46.extract import parse  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATE_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일[^\n]{0,12}기준")


def doc_link_ids(links):
    out = set()
    for l in links:
        m = re.search(r"guide/view\?postno=(\d+)", l)
        if m:
            out.add("G" + m.group(1))
        m = re.search(r"NoticePopup\?no=(\d+)", l, re.I)
        if m:
            out.add("PR" + m.group(1) if int(m.group(1)) < 60 else "E" + m.group(1))
        m = re.search(r"news/update/[Vv]iew\?.*postno=(\d+)", l)
        if m:
            out.add("P" + m.group(1))
        m = re.search(r"(?:notice/view\?postno=|postview\?b=4&n=)(\d+)", l)
        if m:
            out.add("N" + m.group(1))
        m = re.search(r"news/events?/view\?.*postno=(\d+)", l, re.I)
        if m:
            out.add("EV" + m.group(1))
    return out


def survey(rows):
    res = []
    for r in rows:
        b, m = cached(r["url"])
        if b is None:
            res.append({"id": r["id"], "fetched": False})
            continue
        d = parse(b.decode("utf-8", errors="replace"))
        body = "\n".join(p["text"] for p in d["paragraphs"]) + "\n" + "\n".join(
            (c or {}).get("text", "") for t in d["tables"] for row in t["grid"] for c in row if c)
        dm = DATE_RE.search(body)
        imgs = [i for i in d["images"] if "uploads/bbs" in i["src"]]
        res.append({"id": r["id"], "fetched": True, "sha256": m["sha256"], "title": d["title"],
                    "basis_date": "-".join(dm.groups()) if dm else None, "tables": len(d["tables"]),
                    "tr": sum(t["tr_count"] for t in d["tables"]), "images": len(imgs),
                    "links": sorted(doc_link_ids(d["links"]))})
    return res


if __name__ == "__main__":
    rows = list(csv.DictReader(open(ROOT / "data/heroes_kr/official/sources_to_check.csv", encoding="utf-8-sig")))
    for x in survey(rows):
        print(json.dumps(x, ensure_ascii=False))
