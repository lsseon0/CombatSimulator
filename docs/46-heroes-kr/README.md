# 46차 · 마영전 KR 90~115 공식 데이터 팩

기준: 2026-12-20 KST, 한국 정식 서버, 레벨 90~115(상태 26 · 전이 25). 원게임 완전 재현이 아니다. 공개된 공식 자료만 정형화했고, 공개되지 않은 수치는 비워 두고 사유를 붙였다. 결과 보고는 [audit_report.md](audit_report.md)에 있다.

## 정정(2026-12-24, 49차 조사)

이 판은 패치 노트를 [P1145](https://heroes.nexon.com/news/update/View?page=1&postno=1145)(2024-11-15)부터만 모았다. 그래서 아래 공식 사실이 빠졌고, 「레벨별 필요 경험치 공식 표 미공개」 「입장 횟수 미공개」라고 쓴 것은 틀렸다. 이 판의 DB·실행 팩은 당시 수집 기록으로 그대로 두고, 48차 첫 회차 원본(48.1)에만 넣었다(`tools/heroes48/official.py`).

| 빠진 사실 | 공식 값 | 근거 |
|---|---|---|
| 레벨별 필요 경험치 | 105→106 85,529,930 … 114→115 90,848,983(전이 10개) | [P971](https://heroes.nexon.com/news/update/View?page=1&postno=971) · [P1055](https://heroes.nexon.com/news/update/View?page=1&postno=1055) |
| 전투 1회 경험치 | 붉은 달의 기운 16,000,000 · 결사대 4종 21,400,000 | [P1144](https://heroes.nexon.com/news/update/View?page=1&postno=1144) · [P1114](https://heroes.nexon.com/news/update/View?page=1&postno=1114) |
| 입장 레벨 | 붉은 달의 기운 110 · 미혹의 탑 100 | [P1114](https://heroes.nexon.com/news/update/View?page=1&postno=1114) · [P931](https://heroes.nexon.com/news/update/View?page=1&postno=931) |
| 완수 한도 | 110·115레벨 레이드 9종 각각 하루 1회 · 결사대 주 2회 | [P971](https://heroes.nexon.com/news/update/View?page=1&postno=971) 등 9건 · [P1001](https://heroes.nexon.com/news/update/View?page=1&postno=1001) |
| 붉은 달의 기운 완수 한도 | 하루 1회(모은 문서 안에 있었지만 표가 아니라 문장이라 빠졌다) | [P1181](https://heroes.nexon.com/news/update/View?page=1&postno=1181) |
| 레벨 달성 보상 | 95·100·105·110레벨 (105·110·115레벨 귀속 골드 200만은 [P1261](https://heroes.nexon.com/news/update/View?page=1&postno=1261)) | [P1144](https://heroes.nexon.com/news/update/View?page=1&postno=1144) |
| 선택 상자의 재료 수량 | 레이드 일일 미션 10개·20개, 붉은 달 주간 미션 20개 | [P1114](https://heroes.nexon.com/news/update/View?page=1&postno=1114) · [P1181](https://heroes.nexon.com/news/update/View?page=1&postno=1181) |
| 주간 레이드 미션의 여정의 인장 | 아르드리 10회 6개 · 오르나 10회 12개 | [P1254](https://heroes.nexon.com/news/update/View?page=1&postno=1254) |
| 액세서리 제작 재료 | 어둠의 허리띠 · 어둠 속 달빛 등 | [P998](https://heroes.nexon.com/news/update/View?page=1&postno=998) · [P1097](https://heroes.nexon.com/news/update/View?page=1&postno=1097) 등 |

90→105 필요 경험치와 레이드 1회 경험치는 더 넓힌 조사(패치 노트 953건)에서도 찾지 못했다.

## 무엇이 어디에 있나

| 구분 | 위치 | 직접 고치나 |
|---|---|---|
| 공식 원문 셀(253개 문서 · 표 1,704개 · 셀 44,667개) | `data/heroes_kr/extracted/*.csv` | 아니오(수집기 출력) |
| 정규화 시드(대표 데이터) | `data/heroes_kr/seeds/*.json` | 아니오(`tools/heroes46/normalize.py` 출력) |
| 고정 입력·실험 가정 | `data/heroes_kr/scenarios/fixtures.json` | 예(FIXTURE·SCENARIO만) |
| DB 스키마·이전 규칙 | `growthsim/heroes_kr/schema.sql`, `migrations/README.md` | 예(판 올림) |
| 실행 팩(앱에서 열기) | `packs/workbook/heroes_kr_90_115.xlsx` (+ `combat_heroes_kr_46.json`) | 아니오(`tools/heroes46/build_pack.py` 출력) |
| 데이터 품질 엑셀 | `docs/46-heroes-kr/heroes_kr_data_quality.xlsx` | 아니오(`tools/heroes46/audit.py` 출력) |
| 감사 CSV | `docs/46-heroes-kr/*.csv` | 아니오(같은 도구 출력) |

생성물은 모두 결정적이다. `tests/test_heroes46.py::test_generated_outputs_match_generators`가 임시 폴더에서 다시 만들어 커밋본과 바이트 단위로 비교한다(손으로 고친 생성물은 시험이 실패한다).

```bash
PYTHONPATH=. python tools/heroes46/normalize.py      # 추출본 → 시드
PYTHONPATH=. python tools/heroes46/build_pack.py     # 시드 → DB(메모리) → 실행 팩
PYTHONPATH=. python tools/heroes46/audit.py          # 감사 CSV · 품질 엑셀
PYTHONPATH=. python -m unittest tests.test_heroes46
```

원문 HTML은 `webdata/heroes46/raw/`(커밋 안 함)에만 둔다. 생성된 SQLite 파일도 커밋하지 않는다(시험·도구는 메모리 DB를 쓴다).

## 흐름

공식 페이지(heroes.nexon.com) → `fetch.py`(순차·캐시) → `build_cells.py`(병합·취소선·색까지 셀 단위) → `normalize.py`·`patchtables.py`(표 종류 판별·파서) → 시드 → `db.py`(판 단위 적재, 실패 시 전체 롤백, `foreign_keys` 켬) → `ledger.py`(원자 거래 원장) / `build_pack.py`(45차 엔진용 엑셀) → `audit.py`.

- 패치 노트: 최신 정식 노트 = 현행(OFFICIAL), 이전 = SUPERSEDED, 테스트 서버 노트 = TEST_SERVER(공식 아님). 표 안 취소선 값은 SUPERSEDED.
- 상태값: OFFICIAL / SUPERSEDED / TEST_SERVER / UNVERIFIED(값 NULL) / EXPLICIT_NONE(공식 문서가 「없음」이라고 명시한 0) / NOT_APPLICABLE / QTY_PROB_UNVERIFIED(목록만 공개) / DRAW_UNVERIFIED / PROB_UNVERIFIED.
- 미확인 값은 기본 0이나 100%로 채우지 않는다. 그 값을 쓰는 계산만 `Blocked`가 되고 나머지는 계속 돈다(R03).
- 가정은 `fixtures.json`의 FIXTURE(지시서 검산 입력)·SCENARIO(실험 가정)에만 있다. 팩의 가정 칸은 「가정」으로 표시된다.

## 실행 팩(앱 「원본」에서 열기)

「원본 → 예제」 목록의 **마영전 KR 90~115** 가 이 팩이다. 가상 팩(vindictus_mmo 등)과 섞지 않는다(시험 R23).

- 들어간 것(모두 DB 공식값): 100레벨 액세서리 +0→+3(G70 비용·N7527 확률), 미혹의 탑 보통 5층 용사의 인장 15(G136), 용사의 인장 교환상점 파편 15 = 인장 20(G100), 오르나 레이드 10회 → 고급 강화의 비약 10개 묶음 상자 2(G158), 오르나 완수 골드 131,700(P1259 표30).
- 가정으로 표시된 것: 시작 보유(지시서 예시 1), 콘텐츠 소요 분, 「10개 묶음 상자 = 비약 10개」 해석.
- 빠진 것과 사유(팩 생성 시 출력): 90·105·110 액세서리(검산 대상 장착 부위 아님), 100레벨 +3→+4(여명의 가죽 생산처가 팩 범위 밖), 115레벨 +0→+1(뉴에라의 가죽 공식 생산처가 확률 상자뿐 → 45차 엔진에 입장 비용·달력 일일 한도 열이 없어 무비용·무제한 구매로 왜곡되므로 넣지 않음. 기대값은 `paths.csv`).

## 지시서 논리 테이블 대응

`table_mapping.csv`(품질 엑셀 「논리 테이블 대응」 시트)에 56행으로 적었다. 구현 열이 실제 스키마에 있는지 시험이 검사한다(53행 열 확인 · 3행은 메모리 원장 또는 미구현으로 사유 기재).

## R01~R28 판정

| ID | 판정 | 근거(시험·산출물) |
|---|---|---|
| R01 DB | 통과 | `test_r01_*`: 빈 DB 설치·같은 판 2회 적재(판 1개)·오류 판 전체 롤백 |
| R02 출처 우선 | 통과 | `test_r02_*`: 현행 정식 노트 > 구판, 테스트 서버는 공식 아님, 충돌 0 |
| R03 결측 | 통과 | `test_r03_*`: XP 25행 NULL, 115 +20·실패 보너스 미공개 → 해당 계산만 Blocked |
| R04 레벨 | 통과 | `test_r04_*`: 상태 26 · 전이 25 |
| R05 영웅의 길 | 통과 | `test_r05_*`: 시즌3 완료 120레벨, 115까지 보상 0 |
| R06 보급 | 통과 | `test_r06_*`: 중복 지급 0, 근거 G49(2025-12-18 가이드) |
| R07 액세서리 원가 | 통과 | `test_r07_*`: 100전이 500행, 115 +1 = 16,000·15·3·1·5 |
| R08~R10 검산 A~D | 통과 | `test_r08~r10b`: A +3·인장 24 / B +2·광석 1 또는 인장 14 부족 / C·D +2·골드 1·AP 1 부족 / B2는 SCENARIO로 분리 |
| R11 실패 보너스 | 통과 | `test_r11_*`: +18→19 10% · +19→20 5%, 실패 시 단계 유지·실패당 +2%, 10회 실패 시 확정, 성공 시 초기화, 같은 요청 중복 차감 없음 |
| R12 장비 프리셋 | 보류 | 프리셋·소켓 규칙 공식 표 미확보. 접두/접미 동시 규칙은 문장만 있음 |
| R13 결사대 | 통과 | `test_r13_*`: 생명력 3,000 · 파괴력 900 |
| R14 전문기술 공유 | 부분 | 등급 구간(G118)·보너스 목표 65행(P1266)은 적재. 계정·캐릭터 공유 그룹 전환 시험은 공식 공유 규칙 표가 없어 보류 |
| R15 주기 | 통과 | `test_r15_*`: 일 09:00·목요일·월초, 월말·연말·윤일, 상점 일일 한도 |
| R16 수령 | 통과 | `test_r16_*`: 기간 미션 만료 vs 주간 레이드 이전 주 선택, 공유 요청 1회 지급 |
| R17 인장·상자 | 통과 | `test_r17_*`: 99,990+분해 → 보유 99,999·우편 29, 고정 구성 상자와 확률표 분리 |
| R18 도약 | 통과 | `test_r18_*`: 종료 시각, AP 캡슐 ≠ AP |
| R19 스냅샷 | 부분 | `test_r19_offline_no_keys`: 네트워크 차단·환경변수 없음에서 적재·재생. Open API 키가 없어 실제 스냅샷 수집·ocid 시험은 하지 않음(응답을 받았다고 쓰지 않음) |
| R20 정책 | 부분 | `test_r20_*`: 실험 정책만 바꾼 복사본에서 공식 사실 해시·원장 동일. 웹·엑셀 동시 편집 충돌 보호는 45차 시험이 담당 |
| R21 실험 복사 | 통과 | `test_r21_*`: 변경 1개 복사본(B → B2) |
| R22 통합 | 통과 | `test_r22_*`: 앱 엔진에서 팩 컴파일·실행, G1 달성, 파편 12, 상자 2, 골드 = 131,700×회수 |
| R23 45차 유지 | 통과 | `test_r23_*` + 전체 `unittest discover` |
| R24 조사 원장 | 통과 | `source_inventory.csv` 253행 100% 상태 기록 |
| R25 원문 대조 | 통과 | `extraction_reconciliation.csv` 1,704표, `resample_check.csv` 530/5,293(10%) 전부 일치 + 시험이 셀 재판독 |
| R26 경로 대조 | 통과 | `item_coverage.csv` 794품목 4분류(분자/분모는 `area_summary.csv`) |
| R27 순증 대조 | 통과 | `net_before_after.csv`, `area_summary.csv` |
| R28 실행 대조 | 통과 | `paths.csv`(품질 엑셀 「경로 검산(R28)」): 세 경로·부스트 예외·연마·정령, 구간별 공식/가정 표시 |

## 고친 결함(재현 시험 포함)

- `growthsim/workbook.py`: 투자(growth) 보상으로만 지급되는 품목을 「지급처 없음」으로 막던 결함, 「N번째 성공 후」 보상이 `n`을 잃던 결함 — `Workbook46Regression` 2건(이전 코드에서 컴파일 실패 재현).
- 상점 이름이 표 바로 위 안내문(': 주간 구매 제한…')으로 잡히던 추출 결함 — `test_shop_name_not_taken_from_note_line`.
- 정형 열이 없는 시드 5종(보급·아인라허 타이틀·미션 갱신·전문기술 등급·코어 부스트)이 DB에 행으로 없던 문제 → `table_facts` 적재 — `test_every_seed_row_is_queryable_in_db`.

## CI 기록

- 76cc935: push 실행 통과, pull_request 실행에서 화면 시험 `econ42`의 「[E-STATE] 원래 원본으로 돌아오면 그 원본의 마지막 결과」 1건 실패(로컬 `--release` 728건 통과). 원인: 다른 원본에서 연 결과 화면에도 `#ec-table`이 이미 있어, 원본을 되돌린 뒤 `#ec-table`을 기다리는 단계가 다시 그리기 전에 끝나 직전 경고(`#ec-othersrc`)를 읽을 수 있었다(45차 관측 시각 경쟁 조건과 같은 유형). 수정: 결과 정보 영역에 지금 고른 원본(`data-cur-src`)을 달고, 시험은 그 값이 바뀐 뒤 읽는다. 단언은 바꾸지 않았다.
