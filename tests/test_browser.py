"""웹 화면 회귀: 사용자가 여는 index.html에서 스크립트를 전부 로드한 상태를 검사한다.

- 정적 검사: index.html이 읽는 스크립트들의 최상위 함수·변수 이름이 서로 겹치지 않는다(겹치면 나중 파일이 덮어씀).
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "growthsim" / "web" / "static"
DECL = re.compile(r"^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)|^(?:const|let|var)\s+([A-Za-z_$][\w$]*)", re.M)


def scripts():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return re.findall(r'<script src="/static/([\w.]+)"', html)


class ScriptGlobals(unittest.TestCase):
    def test_index_loads_all_screens(self):
        self.assertEqual(scripts(), ["app.js", "map.js", "payout.js", "flow.js"])

    def test_no_top_level_name_collisions(self):
        seen = {}
        dup = []
        for f in scripts():
            for m in DECL.finditer((STATIC / f).read_text(encoding="utf-8")):
                name = m.group(1) or m.group(2)
                if name in seen and seen[name] != f:
                    dup.append(f"{name}: {seen[name]} · {f}")
                seen.setdefault(name, f)
        self.assertEqual(dup, [], "다른 화면 스크립트와 같은 최상위 이름(나중 파일이 덮어씀)")

    def test_flow_editor_is_isolated(self):
        src = (STATIC / "flow.js").read_text(encoding="utf-8")
        self.assertIn("(() => {", src)
        self.assertTrue(src.rstrip().endswith("})();"))
        self.assertIn("window.viewFlow = viewFlow;", src)


if __name__ == "__main__":
    unittest.main()
