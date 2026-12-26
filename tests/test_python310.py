"""51차: 안내대로 Python 3.10·3.11에서도 켜져야 한다(README·Start-EconomySimulator.cmd가 약속하는 최소 버전).

3.12부터는 f-문자열의 중괄호 안에 역슬래시나 바깥과 같은 따옴표를 써도 되지만, 3.10·3.11에서는 파일을 읽는 순간 SyntaxError가 난다.
시험을 돌리는 파이썬이 3.12 이상이면 토큰을 보고 찾고, 그보다 낮으면 그대로 컴파일해 본다."""
import ast
import io
import sys
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def newer_fstrings(src):
    """3.12 이전 문법에 어긋나는 f-문자열 표현식의 줄 번호."""
    if sys.version_info < (3, 12):
        compile(src, "<src>", "exec")
        return []
    out, quotes = [], []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type == tokenize.FSTRING_END:
            quotes.pop()
            continue
        if t.type not in (tokenize.FSTRING_START, tokenize.STRING, tokenize.COMMENT):
            continue
        q = t.string.lstrip("rRbBfFuU")
        if quotes and (t.type == tokenize.COMMENT or "\\" in t.string or quotes[-1] in q):
            out.append(t.start[0])
        if t.type == tokenize.FSTRING_START:
            quotes.append(q)
    return out


class MinimumPython(unittest.TestCase):
    def test_finder(self):
        if sys.version_info >= (3, 12):
            self.assertEqual(newer_fstrings("a = f'{\"\\\"\"}'\n"), [1])        # f'{"\""}'
            self.assertEqual(newer_fstrings("a = f'{b['c']}'\n"), [1])          # f'{b['c']}'
        self.assertEqual(newer_fstrings("a = f'{b[\"c\"]}\\n' + f'''{d['e']}'''\n"), [])

    def test_product_code_parses_on_310(self):
        files = sorted((ROOT / "growthsim").rglob("*.py"))
        self.assertGreater(len(files), 30)
        bad = {}
        for p in files:
            src = p.read_text(encoding="utf-8")
            ast.parse(src, feature_version=(3, 10))
            if lines := newer_fstrings(src):
                bad[p.name] = lines
        self.assertEqual(bad, {})


if __name__ == "__main__":
    unittest.main()
