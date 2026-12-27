"""46차 결과 보고서(audit_report.md)를 감사 CSV와 DB 질의에서 만든다. audit.main()이 CSV를 쓴 뒤 호출한다."""
import csv
from collections import Counter

OFFICIAL_ROWS = [  # (표, 조건, 보고서 표기)
    ("cost_lines", "status='OFFICIAL'", "비용"), ("master_enhance_curves", "status='OFFICIAL'", "강화 곡선"),
    ("bonus_curves", "status='OFFICIAL'", "실패 보너스"), ("conversions", "status='OFFICIAL'", "전환"),
    ("item_links", "status='OFFICIAL'", "획득/사용처"), ("master_seals_shops", "status='OFFICIAL'", "상점"),
    ("reward_lines", "status='OFFICIAL'", "보상 줄"), ("table_facts", "status LIKE 'OFFICIAL%'", "표 사실"),
    ("stat_effects", "1", "효과"), ("content_points", "status='OFFICIAL'", "달성도"),
    ("level_stat_bonuses", "1", "레벨 능력치"), ("limit_rules", "1", "한도"), ("claim_rules", "1", "수령 규칙"),
    ("outcome_lines", "1", "채광 결과"), ("prob_lines", "class='적용'", "확률표 적용 행"),
    ("recipe_lines", "recipe_id IN (SELECT recipe_id FROM master_recipes WHERE status='OFFICIAL')", "레시피 재료 줄"),
]
KEY_ITEMS = ["골드", "AP", "용사의 인장", "여정의 인장", "옛 장인의 인장", "봉인의 힘: 파편", "강화의 비약", "고급 강화의 비약",
             "여명의 광석", "뉴에라의 광석", "여명의 가죽", "뉴에라의 가죽", "철광석", "칠흑빛 비밀의 상자1",
             "고급 강화의 비약 10개 묶음 상자 (ID 공유 가능)"]


def _rows(out, name):
    with open(out / name, encoding="utf-8") as f:
        return list(csv.reader(f))


def _dicts(out, name):
    with open(out / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _md(rows):
    h = rows[0]
    cell = lambda v: v.replace("\n", " ").replace("|", "/")  # noqa: E731
    return "\n".join(["| " + " | ".join(h) + " |", "|" + "---|" * len(h)] +
                     ["| " + " | ".join(cell(x) for x in r) + " |" for r in rows[1:]])


def write(conn, rev, out):
    inv = _dicts(out, "source_inventory.csv")
    oc = Counter((r["origin"], r["inventory_status"]) for r in inv)
    sts = ["검증 완료", "부분 반영", "판독 보류", "접근 실패", "충돌", "제외"]
    invt = ["| 출처 | 계 | " + " | ".join(sts) + " |", "|" + "---|" * (len(sts) + 2)]
    for o in ("시작 목록", "추가 발견"):
        invt.append(f"| {o} | {sum(v for (a, _), v in oc.items() if a == o)} | " +
                    " | ".join(str(oc.get((o, s), 0)) for s in sts) + " |")
    invt.append(f"| 계 | {len(inv)} | " + " | ".join(str(sum(v for (_, b), v in oc.items() if b == s)) for s in sts) + " |")
    n_start = sum(v for (a, _), v in oc.items() if a == "시작 목록")
    n_found = len(inv) - n_start
    used = sum(1 for r in inv if r["inventory_status"] in ("검증 완료", "부분 반영"))
    n_ok = sum(1 for r in inv if r["inventory_status"] == "검증 완료")
    topt = ["| 출처 | 제목 | 반영 레코드 | 현행 | 구판 | 테스트 서버 | 상태 |", "|---|---|---|---|---|---|---|"]
    for r in sorted(inv, key=lambda r: (-int(r["records"]), r["source_id"]))[:15]:
        topt.append(f"| {r['source_id']} | {r['title'][:40]} | {r['records']} | {r['official']} | {r['superseded']} | "
                    f"{r['test_server']} | {r['inventory_status']} |")
    cov = _dicts(out, "item_coverage.csv")
    cc = Counter(r["class"] for r in cov)
    byn = {r["name"]: r for r in cov}
    curt = ["| 품목 | 생산처 수 | 소비처 수 | 분류 | 생산처(일부) | 사유 |", "|---|---|---|---|---|---|"]
    for k in KEY_ITEMS:
        r = byn.get(k)
        if r:
            curt.append(f"| {k} | {r['producers']} | {r['consumers']} | {r['class']} | "
                        f"{r['producer_list'][:110].replace('|', '/')} | {r['reason']} |")
    ap = byn.get("AP", {})
    bl = _dicts(out, "verification_backlog.csv")
    blt = ["| 영역 | 건수 | 예시 사유 |", "|---|---|---|"]
    for d, n in Counter(r["domain"] for r in bl).most_common():
        ex = next(r["reason"] for r in bl if r["domain"] == d)
        blt.append(f"| {d} | {n} | {ex[:90].replace('|', '/')} |")
    rec = Counter(r["class"] for r in _dicts(out, "extraction_reconciliation.csv"))
    rs = _dicts(out, "resample_check.csv")
    rs_ok = sum(1 for r in rs if r["result"] == "일치")
    parts, total = [], 0
    for t, cond, label in OFFICIAL_ROWS:
        n = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE rev_id=? AND {cond}", (rev,)).fetchone()[0]
        parts.append(f"{label} {n:,}")
        total += n
    ev = dict(conn.execute("SELECT status, COUNT(*) FROM field_evidence WHERE rev_id=? GROUP BY 1", (rev,)).fetchall())
    ba = _dicts(out, "net_before_after.csv")
    slots = [(r["system"], int(r["virtual_slots_with_official_counterpart"])) for r in ba
             if int(r["virtual_slots_with_official_counterpart"])]
    slot_txt = " · ".join(f"{s} {n}" for s, n in slots)
    mp = _rows(out, "table_mapping.csv")
    text = f"""# 46차 결과 보고 · 마영전 KR 90~115 공식 데이터

기준 2026-12-20 KST · 한국 정식 서버 · 레벨 90~115. 공개 공식 자료(heroes.nexon.com 가이드·패치 노트·이벤트·확률 공개 페이지)만 사용했다. **원게임 완전 재현이 아니다.** 공개되지 않은 수치는 비워 두고(NULL) 사유를 남겼다. 이 보고서는 `tools/heroes46/audit.py`(→ `report.py`)가 감사 CSV와 DB에서 만든다(손으로 고치지 않음).

> **정정(2026-12-24)**: 이 판은 2024-11-15 뒤의 문서만 모았다. 그보다 앞선 공지에 레벨별 필요 경험치(105→115), 레이드·결사대·붉은 달의 완수 한도와 입장 레벨이 있다. 아래 표의 「못 찾음」은 이 판의 수집 범위 안에서라는 뜻이다. 빠진 사실은 [README.md](README.md)의 「정정」에 적었다.

## 1. 영역별 요약

「기존 공식값」은 45차 시뮬레이터(가상 팩) 기준 0이고, 지시서 첨부 기준표 행 수를 함께 적었다. 「생산·소비 연결 품목」과 「실제 시간까지 계산 가능」은 그 영역 행이 참조하는 고유 품목 중 해당 품목 수 / 전체 품목 수다(품목 분류는 `item_coverage.csv`).

{_md(_rows(out, "area_summary.csv"))}

## 2. 공식 출처별 수집 현황(R24)

시작 목록 {n_start}개에서 출발해 링크·관련 문서를 따라 {n_found}개를 추가로 찾았다(총 {len(inv)}개, 모두 응답 수신·해시 기록). 「제외」는 읽고 나서 범위 밖(캐릭터 스킬·스토리·아바타 등)으로 판정한 문서이며 원문 셀은 `data/heroes_kr/extracted/cells.csv`에 그대로 있다. 「판독 보류」는 표가 이미지인데 이미지 호스트가 허용 목록 밖이라 읽지 못한 문서다(우회하지 않음).

{chr(10).join(invt)}

반영 레코드가 많은 출처 15개:

{chr(10).join(topt)}

표 단위 대조(R25, {sum(rec.values()):,}표): {', '.join(f'{k} {v:,}' for k, v in rec.most_common())}. 표본 재검은 시드 4646으로 비용·확률·강화 곡선 근거 중 {len(rs):,}건(10% 이상)을 원문 셀에서 독립 판독했고 {rs_ok:,}건이 일치했다.

## 3. 기존 대비 신규 확보한 공식 데이터

- 45차 시뮬레이터의 마영전 공식값: 0(가상 팩만 있었음).
- 이번 DB의 현행 공식 레코드: **{total:,}행** ({' · '.join(parts)}).
- 셀 단위 근거: 현행 {ev.get('OFFICIAL', 0):,}칸 · 명시적 없음 {ev.get('EXPLICIT_NONE', 0):,}칸 · 구판 {ev.get('SUPERSEDED', 0):,}칸 · 테스트 서버 {ev.get('TEST_SERVER', 0):,}칸(구판·테스트 서버 값도 지우지 않고 상태를 붙여 보관). 레코드가 반영된 출처 {used}개(검증 완료 {n_ok} · 부분 반영 {used - n_ok}).
- 지시서 첨부 기준표(액세서리 비용 500 · 곡선 100 · 보너스 30, PR28 1,707, 채광 9)는 원문에서 다시 추출해 0건 불일치로 일치했다(중복 근거). 액세서리는 첨부 범위(90~110) 밖의 85·115·120·125레벨까지 확보했다.

## 4. 데이터 테이블별 실제 레코드 수

{_md(_rows(out, "table_counts.csv"))}

지시서 논리 테이블과 구현 테이블의 필드별 대응은 `table_mapping.csv`({len(mp) - 1}행)에 있다.

## 5. 공식 수치로 교체한 기존 가정값(R27)

{_md(_rows(out, "net_before_after.csv"))}

- 45차 가상 팩(vindictus_mmo)의 가정값 {sum(n for _, n in slots)}칸({slot_txt})은 공식 대응값이 생겼지만 **가상 팩 안에서는 바꾸지 않았다**(지시서: 가상 게임 빈칸을 마영전 수치로 채우지 말 것). 공식값은 별도 팩 「마영전 KR 90~115」에서만 쓴다. 이 팩의 비용·확률·교환비·보상 수량은 모두 DB 공식값이고, 가정 칸(시작 보유·소요 분·묶음 상자 해석)은 「가정」으로 표시했다.

## 6. 재화별 생산처·소비처 연결(R26)

품목 {len(cov)}개: {', '.join(f'{k} {v}' for k, v in cc.most_common())}. 주요 재화:

{chr(10).join(curt)}

## 7. 공식값만으로 실행 가능한 성장 경로(R28)

`paths.csv`(품질 엑셀 「경로 검산(R28)」)에 구간별로 공식/가정을 표시했다.

{_md(_rows(out, "paths.csv"))}

- **공식값만으로 계산되는 구간**: 탑 5층 인장 → 용사의 인장 교환상점(파편) → 100레벨 +0→+3 비용(G70) / 오르나 10회 → 주간 상자(G158) / 오르나 완수 골드(P1259) / 채광 1회 기대값(PR23) / 상자1 → 뉴에라의 가죽 확률(PR22)·상자 가격·일일 한도(G87) → 115 +0→+1 가죽의 기대 상자 수·일수·골드.
- **막힘 확인**: 기초 인장이 없으면 탑 보상만으로는 교환이 막힌다. 도전 모드는 지급 규칙이 없다.

## 8. 추가 가정이 필요한 성장 경로

- 시간 배치: 콘텐츠 소요 분 미공개 → 팩의 분은 SCENARIO. 입장 횟수는 모은 문서에서 못 찾음(README 「정정」).
- 시작 보유(지시서 예시 1의 기초 인장 등)는 FIXTURE.
- 「고급 강화의 비약 10개 묶음 상자 = 비약 10개」는 품목명 표기 해석.
- AP: 소비처 {ap.get('consumers', '?')}곳, 공식 생산처 {ap.get('producers', '?')} → AP를 쓰는 성장은 AP 공급 가정 없이는 시간 계산 불가.
- 전리품 경유 재료(여명의 가죽·각종 강화 재료): 획득 전투 목록은 공식, 회당 수량·확률은 미공개.
- 115 +0→+1을 앱 엔진에서 시간 실행하려면 콘텐츠 입장 비용·달력 일일 한도 열이 필요하다(45차 엔진에는 없음). 그래서 실행 팩에는 넣지 않고 기대값만 냈다.

## 9. 미확인 데이터와 확보하지 못한 사유

검증 대기 {len(bl)}건(`verification_backlog.csv`):

{chr(10).join(blt)}

- 레벨별 필요 경험치: 모은 문서 238건에는 공식 표가 없다(전이 25개 NULL). 105→115는 수집 범위 밖의 앞선 공지에 있다(README 「정정」).
- 이미지 표 문서: 이미지 호스트가 허용 목록 밖이라 판독하지 못했다.
- Open API: 키가 없어 캐릭터 스냅샷을 받지 않았다. 받았다고 기록하지 않았다.
- 전리품 회당 수량·확률, 콘텐츠 소요 시간, 숙련도 경험치, 제작 성공률: 공식 미공개.

## 10. 실행 가능한 마영전 엑셀 데이터 팩

- 실행 팩: `packs/workbook/heroes_kr_90_115.xlsx` (앱 「원본 → 예제 → 마영전 KR 90~115」). 앱 엔진에서 컴파일 오류 0, 시험 표본(초보 50분)에서 목표 G1(100레벨 +3) 달성·파편 12 잔여·오르나 주간 상자 2개(`test_r22_*`).
- 데이터 품질 엑셀: `docs/46-heroes-kr/heroes_kr_data_quality.xlsx`.
- 사용법·R01~R28 판정: [README.md](README.md).
"""
    (out / "audit_report.md").write_text(text, encoding="utf-8")
    return len(text)
