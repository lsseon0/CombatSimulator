"""캐시 원문을 사람이 읽을 수 있는 표 텍스트로 출력한다(검토용, 네트워크 없음)."""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.heroes46.fetch import cached  # noqa: E402
from tools.heroes46.extract import parse  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def url_of(sid):
    for r in csv.DictReader(open(ROOT / "data/heroes_kr/official/sources_to_check.csv", encoding="utf-8-sig")):
        if r["id"] == sid:
            return r["url"]
    if sid.startswith("G"):
        return f"https://heroes.nexon.com/guide/view?postno={sid[1:]}"
    if sid.startswith("PR"):
        return f"https://heroes.nexon.com/Common/NoticePopup?no={sid[2:]}"
    if sid.startswith("P"):
        return f"https://heroes.nexon.com/news/update/View?page=1&postno={sid[1:]}"
    if sid.startswith("N"):
        return f"https://heroes.nexon.com/news/notice/view?postno={sid[1:]}&bbsno=4"
    return sid


def body_start(paras):
    for i, p in enumerate(paras):
        if p["text"] in ("링크복사",):
            return i + 3
    return 0


def render(sid):
    b, m = cached(url_of(sid))
    if b is None:
        return f"# {sid} not cached\n"
    d = parse(b.decode("utf-8", errors="replace"))
    out = [f"# {sid} sha={m['sha256'][:12]}"]
    for p in d["paragraphs"][body_start(d["paragraphs"]):]:
        flag = "~~" if p["strike"] else ""
        out.append(f"P {flag}{p['text']}")
    for t in d["tables"]:
        out.append(f"\n## T{t['ordinal']} rows={len(t['grid'])}")
        for row in t["grid"]:
            cells = []
            for c in row:
                if c is None:
                    cells.append("·")
                    continue
                s = c["live"] if not c["copy"] else "^"
                if c["struck"]:
                    s += f"[~{c['struck']}~]"
                if c["colors"]:
                    s += "{" + ",".join(c["colors"]) + "}"
                cells.append(s)
            out.append(" | ".join(cells))
    for i in d["images"]:
        if "uploads" in i["src"]:
            out.append(f"IMG {'T' if i['in_table'] else ''} {i['alt']} {i['src']}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    for sid in sys.argv[1:]:
        sys.stdout.write(render(sid))
