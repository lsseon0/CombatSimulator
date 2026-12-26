"""화면 글꼴을 쓰는 글자만 남겨 만든다(개발용). fonttools·brotli가 있어야 한다. 결과(woff2)는 저장소에 둔다.

    python portfolio/fonts.py <Hahmlet 원본.ttf> <NotoSansKR 원본.ttf>

담은 글자와 파일 해시는 fonts.json에 남긴다. 글자를 바꾼 뒤 tests/test_portfolio.py가 「글꼴에 없는 글자」로 실패하면 다시 돌린다.
"""
import hashlib
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE / "site"


def chars() -> str:
    text = "".join((SITE / n).read_text(encoding="utf-8") for n in ("index.html", "design.js", "enhance_ui.js", "enhance_calc.js", "data/enhance.json", "data/path.json", "flow.html", "app.js", "model.js", "data/demo.json", "style.css"))
    return "".join(sorted({c for c in text if ord(c) >= 32} | set(map(chr, range(32, 127)))))


def main(argv):
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    rec = {}
    for src, name in zip(argv, ("title", "text"), strict=True):
        f = TTFont(src)
        s = subset.Subsetter(subset.Options(layout_features=["kern", "tnum", "ccmp", "locl", "mark", "mkmk"], notdef_outline=True))
        s.populate(text=chars())
        s.subset(f)
        mid = io.BytesIO()
        f.save(mid)
        f = instancer.instantiateVariableFont(TTFont(mid), {"wght": (400, 800)})
        f.flavor = "woff2"
        out = SITE / "fonts" / f"{name}.woff2"
        f.save(out)
        print(out.name, f"{out.stat().st_size:,}바이트", len(f.getBestCmap()), "글자")
        rec[f"{name}.woff2"] = {"sha256": hashlib.sha256(out.read_bytes()).hexdigest(), "글자": "".join(chr(c) for c in sorted(f.getBestCmap()))}
    (HERE / "fonts.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
