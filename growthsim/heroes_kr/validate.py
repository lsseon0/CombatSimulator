"""시드 JSON 검사(표준 라이브러리). schemas/<seed>.schema.json의 필수 열·형·허용값만 본다(JSON Schema 부분집합)."""
import json
from pathlib import Path

HERE = Path(__file__).parent / "schemas"
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list,
         "null": type(None)}


def _ok_type(v, t):
    ts = t if isinstance(t, list) else [t]
    for x in ts:
        if x == "integer" and isinstance(v, bool):
            continue
        if isinstance(v, TYPES[x]):
            return True
    return False


def check(name, rows):
    p = HERE / f"{name}.schema.json"
    if not p.exists():
        return [f"{name}: 스키마 파일 없음"]
    sch = json.loads(p.read_text(encoding="utf-8"))
    item = sch["items"]
    errs = []
    if not isinstance(rows, list) or len(rows) < sch.get("minItems", 0):
        return [f"{name}: 행 수 {len(rows) if isinstance(rows, list) else '?'} < {sch.get('minItems', 0)}"]
    for i, r in enumerate(rows):
        for k in item.get("required", []):
            if k not in r:
                errs.append(f"{name}[{i}]: 필수 열 {k} 없음")
        for k, spec in item.get("properties", {}).items():
            if k not in r:
                continue
            if "type" in spec and not _ok_type(r[k], spec["type"]):
                errs.append(f"{name}[{i}].{k}: 형 {type(r[k]).__name__} ≠ {spec['type']}")
            if "enum" in spec and r[k] not in spec["enum"]:
                errs.append(f"{name}[{i}].{k}: 허용값 아님 {r[k]!r}")
            if spec.get("pattern") == "decimal" and r[k] is not None:
                try:
                    from decimal import Decimal
                    Decimal(r[k])
                except Exception:
                    errs.append(f"{name}[{i}].{k}: 십진 문자열 아님 {r[k]!r}")
    return errs


def check_all(seeds):
    errs = []
    for name in sorted(p.name[:-12] for p in HERE.glob("*.schema.json")):
        if name not in seeds:
            errs.append(f"{name}: 시드 없음")
            continue
        errs += check(name, seeds[name])
    return errs
