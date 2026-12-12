"""저장된 비교 결과 JSON(growth compare --json · 웹 실행 result.json)에서 텍스트 보고서를 다시 만든다.

python3 tools/compare_report.py results/campaign_training_nopass.json > report.txt
(웹 실행의 report.txt·CLI 출력과 같은 growth_compare_report.format_compare를 쓴다. 입력 파일은 읽기만 한다.)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from growthsim.growth_compare_report import format_compare  # noqa: E402


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    doc = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    sys.stdout.buffer.write(format_compare(doc).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
