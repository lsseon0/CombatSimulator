"""정책 판정·재화 지표를 내보내는 경로의 단일 등록부(38차 §5-7).

서버의 모든 API 경로는 여기 둘 중 하나로 등록한다.
- METRIC: 지급 판정·성장 결과·재화(유입·소비·잔고·이월) 수치를 계산하거나 내보내는 경로.
  공통 계산 함수(via), 그 경로를 부르는 화면(screens), 그 경로를 실제로 검증하는 시험(tests: (파일, 시험 안의 표식))을 적는다.
- OTHER: 판정·지표를 내지 않는 경로(목록·저장·입력 재현 등)와 그 이유.
- STATIC: 서버 없이 수치를 보이는 정적 화면(제출용 웹 데모). 폴더마다 만드는 함수·읽는 원본·시험을 적는다.

tests/test_consumer_registry.py와 tools/verify_policy.py가 app.py의 실제 경로 목록과 화면(static/*.js)의 호출을
이 등록부와 대조한다. 등록되지 않은 경로·화면 호출, 없는 시험 파일·표식이 있으면 실패한다.
새 화면·API·출력 경로가 지급·성장·이월을 보이면 여기에 등록하고 정상·편집 후·실패 후·재시작 시험을 붙인다.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 경로 템플릿: <id>(문서·계획·묶음 ID), <rid>(run:… 또는 example:…), <run>(실행 ID) — 정규식 그룹을 정규화한 것
METRIC = {
    # 53차 강화 설계: 확률·비용의 정확한 분포(enhance)와 성장 경로 적용·시도 원장(enhance_path). 저장된 거래를 세고 화면에서는 셈하지 않는다
    "/api/enhance/calc": {"via": "enhance.evaluate", "screens": ["enhance.js"],
        "tests": [("tests/test_enhance_path.py", "test_calc_and_edit"), ("tests/browser/enhance53.js", "[E53-FIRST]"), ("tests/browser/enhance_steps.js", "[E53-VIRTUAL]")]},
    "/api/enhance/open": {"via": "enhance.evaluate(저장한 설계 문서)", "screens": ["enhance.js"],
        "tests": [("tests/test_enhance_path.py", "test_save_versions_conflict_and_restart"), ("tests/browser/enhance53.js", "[E53-SAVE]"), ("tests/browser/enhance53.js", "[E53-RESTART]")]},
    "/api/enhance/path": {"via": "enhance_path.path_doc(저장된 표본의 거래 → 적용·수지) · tempo.summary(목표 시간)", "screens": ["enhance.js"],
        "tests": [("tests/test_enhance_path.py", "test_path_counts_match_the_stored_records"), ("tests/browser/enhance53.js", "[E53-PATH]"), ("tests/browser/enhance53.js", "[E53-SWAP]")]},
    "/api/enhance/attempts": {"via": "enhance_path.attempts(시도 앞뒤 보유 · 제작 · 결제) · econ.identity", "screens": ["enhance.js"],
        "tests": [("tests/test_enhance_path.py", "test_attempt_receipts_from_the_ledger"), ("tests/browser/enhance53.js", "[E53-LEDGER]")]},
    "/api/enhance/export.xlsx": {"via": "enhance.evaluate · enhance_path.path_doc", "screens": ["enhance.js"],
        "tests": [("tests/test_enhance_path.py", "test_export_matches_the_screen"), ("tests/browser/enhance53.js", "[E53-XLSX]")]},
    # 39차 엑셀 원본 · 성장 로드맵: 표본 기록 → wbrun.aggregate 하나로 목표·콘텐츠·품목·검토선을 낸다
    "/api/roadmap/result": {"via": "wbrun.aggregate · wbrun.review_lines", "screens": ["roadmap.js"],
                            "tests": [("tests/test_roadmap_web39.py", ".result("), ("tests/browser/roadmap39.js", "[R-RESULT]")]},
    "/api/roadmap/compare": {"via": "wbrun.compare(aggregate 두 개)", "screens": ["roadmap.js"],
                             "tests": [("tests/test_roadmap_web39.py", ".compare("), ("tests/browser/roadmap39.js", "[R-COMPARE]")]},
    "/api/roadmap/content": {"via": "wbrun.aggregate(콘텐츠) · 컴파일 셀 위치", "screens": ["roadmap.js"],
                             "tests": [("tests/test_roadmap_web39.py", ".content("), ("tests/browser/roadmap39.js", "[R-CONTENT]")]},
    "/api/roadmap/item": {"via": "wbrun.aggregate(품목·장부) · 컴파일 셀 위치", "screens": ["roadmap.js"],
                          "tests": [("tests/test_roadmap_web39.py", ".item("), ("tests/browser/roadmap39.js", "[R-ITEM]")]},
    "/api/roadmap/policy": {"via": "reward_policy.evaluate(컴파일 policy_check) — 지급 행마다 정책 판정·셀",
                            "screens": ["roadmap.js"],
                            "tests": [("tests/test_policy_api40.py", ".policy("), ("tests/browser/roadmap39.js", "[R-POLICY]")]},
    "/api/roadmap/plan": {"via": "roadmap_plan.plan · roadmap_plan.sample_plan(표본 재고 → 부족량 → 배분)",
                          "screens": ["roadmap.js"],
                          "tests": [("tests/test_plan40.py", ".plan("), ("tests/browser/roadmap39.js", "[R-PLAN]")]},
    "/api/roadmap/growth": {"via": "wbrun.growth_series · wbrun.growth_point(소유자×투자 사건 → 장부 lin/lout → 비용·지급 칸)",
                            "screens": ["roadmap.js"],
                            "tests": [("tests/test_growth_api40.py", ".growth("), ("tests/browser/roadmap39.js", "[R-GROWTH]")]},
    "/api/roadmap/check": {"via": "roadmap.replay · roadmap.deficit · roadmap.two_step_search", "screens": ["roadmap.js"],
                           "tests": [("tests/test_roadmap_web39.py", ".check("), ("tests/browser/roadmap39.js", "[R-CHECK]")]},
    "/api/roadmap/bundle": {"via": "roadmap_api.result(고정 결과 해시)", "screens": ["roadmap.js"],
                            "tests": [("tests/test_roadmap_web39.py", "bundle_create("), ("tests/browser/roadmap39.js", "[R-BUNDLE]")]},
    "/api/roadmap/bundle/<id>": {"via": "roadmap_api.bundle_get(다시 열기 재현 확인)", "screens": ["roadmap.js", "archive.js"],
                                 "tests": [("tests/test_roadmap_web39.py", "bundle_get("), ("tests/browser/roadmap39.js", "/api/roadmap/bundle/")]},
    # 41차 경제 실험: 표본 원장(tx) → econ.summarize·flow·growth_summary·roadmap·ledger_rows 하나로 화면·내보내기
    # 45차 원본 보상 정책: 웹 판과 엑셀이 같은 판정(정책 반영 xlsx → compile_source → reward_policy.evaluate)
    "/api/srcpolicy/view": {"via": "srcpolicy_api.judge → wbrun.compile_source · reward_policy.evaluate", "screens": ["source.js"],
                            "tests": [("tests/test_srcpolicy45.py", ".view(")]},
    "/api/econ/plan": {"via": "econ.resolve · econ_api.policy_verdicts(reward_policy.evaluate, 조건별 수량)",
                       "screens": ["econ.js"], "tests": [("tests/test_srcpolicy45.py", ".plan("),
                                                         ("tests/test_cleanup45.py", ".plan(")]},
    "/api/econ/result": {"via": "econ.summarize · econ.table_rows · econ.flow(표본 원장)", "screens": ["econ.js"],
                         "tests": [("tests/test_econ41_web.py", ".result("), ("tests/browser/econ41.js", "[E-TABLE]")]},
    "/api/econ/growth": {"via": "econ.growth_summary(원장 + 단계 투자 기록)", "screens": ["econ.js"],
                         "tests": [("tests/test_econ41_web.py", ".growth("), ("tests/browser/econ41.js", "[E-GROWTH]")]},
    # 47차: 성장 정지·부족(정지 시각·품목·부족량·단계) — 엑셀 「성장정지부족」 시트와 같은 econ.stalls
    "/api/econ/stalls": {"via": "econ.stalls(표본 원장 · 강화 되돌림 기록)", "screens": ["econ.js"],
                         "tests": [("tests/test_heroes47.py", ".stalls("), ("tests/browser/heroes47.js", "[H47-STALL]")]},
    # 52차: 재화마다 나오는 곳·드는 곳과 콘텐츠별 재화 정책 판정(원본 표로 셈한 최대치 · 시뮬레이션 값과 섞지 않음)
    "/api/econ/flow": {"via": "flowplan.view(컴파일된 원본 · 엑셀 「재화정책」 표)", "screens": ["source.js"],
                       "tests": [("tests/test_heroes52.py", ".flow("), ("tests/browser/heroes52.js", "[H52-FLOW]")]},
    "/api/econ/roadmap": {"via": "econ.roadmap(원장 구간 집계)", "screens": ["econ.js"],
                          "tests": [("tests/test_econ41_web.py", ".roadmap("), ("tests/browser/econ41.js", "[E-ROAD]")]},
    "/api/econ/ledger": {"via": "econ.ledger_rows · econ.identity · econ.audit", "screens": ["econ.js"],
                         "tests": [("tests/test_econ41_web.py", ".ledger("), ("tests/browser/econ41.js", "[E-LEDGER]")]},
    # 42차: 소비처 단계 드릴(단계·품목·시각까지 전 표본, 미결제 표본도 분모)
    "/api/econ/sink": {"via": "econ.sink_stage(표본 원장의 결제 거래)", "screens": ["econ.js"],
                       "tests": [("tests/test_econ42_web.py", ".sink("), ("tests/browser/econ42.js", "[E-SINK]")]},
    "/api/econ/export.csv": {"via": "econ.results_csv · econ.ledger_csv(같은 table_rows·ledger_rows)", "screens": ["econ.js"],
                             "tests": [("tests/test_econ41_web.py", "export_csv(")]},
    "/api/econ/export.xlsx": {"via": "econ.export_xlsx(같은 table_rows·growth_summary)", "screens": ["econ.js"],
                              "tests": [("tests/test_econ41_web.py", "export_xlsx(")]},
    # 48차: 첫 회차 성장 템포 — 표본 기록 → tempo.evaluate·cell_doc 하나로 화면·구간·엑셀을 낸다
    "/api/tempo/plan": {"via": "econ.build(조건별 바뀐 값) · tempo_run.behaviour", "screens": ["econ.js"],
                        "tests": [("tests/test_tempo48.py", ".plan("), ("tests/browser/tempo48.js", "[T48-PLAN]")]},
    "/api/tempo/result": {"via": "tempo.summarize · tempo.compare(저장된 칸 문서)", "screens": ["econ.js"],
                          "tests": [("tests/test_tempo48.py", ".result("), ("tests/browser/tempo48.js", "[T48-FLOW]")]},
    "/api/tempo/segment": {"via": "tempo.cell_doc(곡선·수지·필요 비용·원인)", "screens": ["econ.js"],
                           "tests": [("tests/test_tempo48.py", ".segment("), ("tests/browser/tempo48.js", "[T48-SEG]")]},
    # 51차: 성장 순서표 한 줄 — 같은 칸 문서의 journey 집계(직전 목표부터의 수지·교환 양쪽·무투자 구간·막힌 까닭)
    "/api/tempo/step": {"via": "tempo.cell_doc(steps·flow·curves) · journey.summarize", "screens": ["econ.js"],
                        "tests": [("tests/test_heroes51.py", ".step("), ("tests/browser/heroes51.js", "[H51-STEP]")]},
    "/api/tempo/ledger": {"via": "econ.ledger_rows · econ.identity · tempo.Line(저장된 표본)", "screens": ["econ.js"],
                          "tests": [("tests/test_tempo48.py", ".ledger("), ("tests/browser/tempo48.js", "[T48-LEDGER]")]},
    "/api/tempo/export.xlsx": {"via": "tempo_xlsx.export_xlsx(같은 칸 문서)", "screens": ["econ.js"],
                               "tests": [("tests/test_tempo48.py", ".export("), ("tests/browser/tempo48.js", "[T48-XLSX]")]},
    "/api/content-policy/guide": {"via": "content_policy.guide", "screens": ["policy.js"],
                                  "tests": [("tests/test_content_policy.py", ".guide("), ("tests/test_policy_integrity.py", ".guide("),
                                            ("tests/browser/policy_integrity.js", "[B02]")]},
    "/api/content-policy/overview": {"via": "content_policy.overview", "screens": ["policy.js"],
                                     "tests": [("tests/test_content_policy.py", ".overview("), ("tests/test_policy_integrity.py", ".overview(")]},
    "/api/content-policy/impact": {"via": "content_policy.overview(전후 비교)", "screens": ["policy.js"],
                                   "tests": [("tests/test_content_policy.py", ".impact("), ("tests/browser/policy_integrity.js", "#pol-impact-btn")]},
    "/api/content-policy/qplan": {"via": "content_policy.apply_quantities(검증)", "screens": ["policy.js"],
                                  "tests": [("tests/test_policy_integrity.py", "save_qplan("), ("tests/browser/policy_integrity.js", "[B03]")]},
    "/api/content-policy/draft": {"via": "content_policy.apply_quantities", "screens": ["policy.js"],
                                  "tests": [("tests/test_policy_integrity.py", "make_draft(")]},
    "/api/content-policy/compare": {"via": "app.create_run(동결 입력)", "screens": ["policy.js"],
                                    "tests": [("tests/test_policy_integrity.py", ".compare(")]},
    "/api/content-policy/compare-result": {"via": "review.Rec.totals · policy_api._evaluate", "screens": ["policy.js"],
                                           "tests": [("tests/test_policy_integrity.py", "compare_result("),
                                                     ("tests/browser/policy_integrity.js", "/api/content-policy/compare-result")]},
    "/api/content-policy/state": {"via": "policy_api._freeze_bundle · _run_summary", "screens": ["policy.js"],
                                  "tests": [("tests/test_policy_integrity.py", "set_state(")]},
    "/api/content-policy/export": {"via": "content_policy.payout_rows · policy_api._export_bundle", "screens": ["policy.js"],
                                   "tests": [("tests/test_policy_integrity.py", ".export("), ("tests/browser/policy_integrity.js", "#bx-csv")]},
    "/api/content-policy/bundle/<id>": {"via": "policy_api._bundle_json", "screens": [],
                                        "tests": [("tests/browser/policy_integrity.js", "/api/content-policy/bundle/")]},
    "/api/content-policy/import": {"via": "content_policy.validate · _hash_body", "screens": ["policy.js"],
                                   "tests": [("tests/test_policy_integrity.py", "import_doc(")]},
    "/api/content-policy/run/<run>": {"via": "policy_api.run_policy(실행 당시 정책)", "screens": [],
                                      "tests": [("tests/test_policy_integrity.py", "run_policy(")]},
    "/api/review/evaluate": {"via": "review.evaluate", "screens": ["review.js"],
                             "tests": [("tests/test_review.py", ".evaluate("), ("tests/test_review36.py", ".evaluate(")]},
    "/api/review/wallet": {"via": "review.Rec.totals", "screens": ["review.js"],
                           "tests": [("tests/test_review35.py", ".wallet("), ("tests/test_review36.py", ".wallet(")]},
    "/api/review/wallet_detail": {"via": "review.Rec.totals", "screens": ["review.js"],
                                  "tests": [("tests/test_review35.py", "wallet_detail("), ("tests/test_review36.py", "wallet_detail(")]},
    "/api/review/growth_report": {"via": "review.evaluate · Rec", "screens": ["review.js"],
                                  "tests": [("tests/test_review36.py", "growth_report(")]},
    "/api/review/cost_history": {"via": "review.Rec", "screens": ["review.js"],
                                 "tests": [("tests/test_review35.py", "cost_history(")]},
    "/api/review/check": {"via": "review.evaluate(기준 검사)", "screens": ["review.js"],
                          "tests": [("tests/test_review.py", ".check(")]},
    "/api/review/price": {"via": "review 가격 탐색(evaluate 재사용)", "screens": ["review.js"],
                          "tests": [("tests/browser/review_scenario.js", "#rv-price-open")]},
    "/api/review/actions": {"via": "review 행동 깔때기", "screens": ["review.js"],
                            "tests": [("tests/browser/review_scenario.js", "rv-act")]},
    "/api/review/export.csv": {"via": "review.export_rows → evaluate", "screens": ["review.js"],
                               "tests": [("tests/test_review36.py", ".export_rows(")]},
    "/api/results/<rid>": {"via": "app.doc(저장된 집계)", "screens": ["app.js", "map.js", "review.js", "archive.js"],
                           "tests": [("tests/test_web.py", "/api/results/example:t3")]},
    "/api/results/<rid>/series": {"via": "app.series(원장 시계열)", "screens": ["app.js", "map.js"],
                                  "tests": [("tests/test_graph_editor.py", ".series(")]},
    "/api/results/<rid>/cell": {"via": "app.cell", "screens": ["app.js"],
                                "tests": [("tests/test_workbench.py", "/cell")]},
    "/api/results/<rid>/entity": {"via": "app.entity", "screens": ["app.js"],
                                  "tests": [("tests/test_workbench.py", "entity")]},
    "/api/results/<rid>/policy": {"via": "app.result_policy → payout 표", "screens": ["app.js", "map.js"],
                                  "tests": [("tests/test_consumer_registry.py", "result_policy(")]},
    "/api/results/<rid>/compare.csv": {"via": "app.compare_csv", "screens": ["app.js", "archive.js"],
                                       "tests": [("tests/test_workbench.py", "compare.csv")]},
    "/api/payout-result": {"via": "app.payout_result(원장)", "screens": ["payout.js", "app.js", "map.js"],
                           "tests": [("tests/test_payout.py", "payout_result")]},
    "/api/payout/<id>": {"via": "app.payout_get(분석)", "screens": ["payout.js", "archive.js"],
                         "tests": [("tests/test_payout.py", "payout_get(")]},
    "/api/payout/<id>/run": {"via": "app.payout_run", "screens": ["payout.js"],
                             "tests": [("tests/test_payout.py", ".payout_run(")]},
    "/api/policy": {"via": "app.policy → 지급 내역 표", "screens": ["app.js", "map.js"],
                    "tests": [("tests/browser/policy_scenario.js", "#policy-table"), ("tests/test_web.py", "/api/policy")]},
    "/api/quick": {"via": "app.quick(빠른 비교 집계)", "screens": ["map.js", "flow.js"],
                   "tests": [("tests/test_graph_editor.py", ".quick(")]},
    "/api/grid": {"via": "app.grid", "screens": ["app.js"],
                  "tests": [("tests/test_web.py", "/api/grid")]},
    "/api/runs/<id>/report.txt": {"via": "report(저장된 집계)", "screens": ["app.js", "archive.js"],
                                  "tests": [("tests/test_web.py", "report.txt")]},
}

OTHER = {
    "/api/enhance/base": "강화 설계의 처음 입력(원본의 확률·비용, 근거표), 저장·실행 목록",
    "/api/enhance/save": "설계 문서 저장(판 충돌 409 · 요청 키 1회)",
    "/api/enhance/apply": "설계안을 새 엑셀 원본의 실험 조건으로 적고 실행을 건다(결과는 /api/enhance/path)",
    "/api/enhance/runs": "이 원본에서 시작한 실행의 상태와 설정 열쇠",
    "/api/roadmap/sources": "엑셀 원본 목록(예시·올린 파일)", "/api/roadmap/source": "원본 검증 결과(오류 칸·규모, 시뮬레이션 수치 없음)",
    "/api/roadmap/upload": "엑셀 원본 올리기(내용 해시로 보관·검증)", "/api/roadmap/file/<id>.xlsx": "원본 엑셀 내려받기(바이트 그대로)",
    "/api/roadmap/job": "실행 진행률", "/api/roadmap/cancel": "실행 취소", "/api/roadmap/run": "실행 요청(입력 고정·요청 키)",
    "/api/roadmap/bundles": "검토 묶음 목록(이름·시각만)",
    "/api/roadmap/diff": "두 엑셀 원본의 입력 차이(표·행·칸, 시뮬레이션 수치 없음)",
    "/api/econ/status": "원본 자료 상태(생성기가 만든 공식 DB 행별 상태·실행 여부·제외 사유·성장 시스템 검토·공식 비용 검산, 시뮬레이션 수치 없음)",
    "/api/econ/overview": "경제 구조(엑셀 원본 입력: 콘텐츠·품목·성장 단계·비용, 시뮬레이션 수치 없음)",
    "/api/econ/run": "실험 실행 요청(입력 고정·요청 키)",
    "/api/srcpolicy/history": "원본 정책 판 목록·상태·기록(수치 없음)",
    "/api/srcpolicy/export.xlsx": "편집 가능한 정책 엑셀 내려받기(원본 바이트에 정책 칸만 고침, 판 정보 포함)",
    "/api/srcpolicy/save": "원본 정책 웹 편집 → 새 판(기준 판 확인·409)", "/api/srcpolicy/state": "검토 요청·철회·승인",
    "/api/srcpolicy/import/preview": "엑셀·웹 정책 문서 3자 비교(기준·웹·엑셀 값, 판정 없음)",
    "/api/srcpolicy/import/apply": "고른 변경만 새 판으로(충돌 선택 필수·409)",
    "/api/tempo/overview": "첫 회차 기준표(엑셀 입력: 챕터·성장 기준·조건·유형, 시뮬레이션 수치 없음)과 실행 목록",
    "/api/tempo/runs": "첫 회차 실행 목록(이름·상태·시각, 수치 없음)", "/api/tempo/run": "첫 회차 실행 요청(입력 고정·요청 키·대기열)",
    "/api/tempo/job": "첫 회차 실행 진행률·상태", "/api/tempo/cancel": "첫 회차 실행 취소",
    "/api/tempo/row": "결과의 거래 출처·성장 단계·목표가 적힌 원본 엑셀 행(입력 값 그대로, 시뮬레이션 수치 없음)",
    "/api/tempo/criteria": "성장 기준 칸 고치기 → 새 원본(원본 해시 확인·409, 수치 없음)",
    "/api/econ/job": "실험 진행률·상태", "/api/econ/cancel": "실험 취소",
    "/api/econ/jobs": "실험 기록 목록(저장 폴더의 결과 파일에서 다시 만든 이름·상태·시각, 수치 없음)",
    "/api/health": "상태 확인", "/api/studies": "게임 목록", "/api/studies/<id>": "게임 데이터(원본 팩)", "/api/styles": "플레이 성향 목록",
    "/api/players": "캐릭터 목록", "/api/validate": "팩 검증(판정·지표 없음)", "/api/projects": "작업 목록",
    "/api/drafts": "변경안 목록·저장", "/api/drafts/<id>": "변경안 하나", "/api/flows": "흐름 문서", "/api/flows/<id>": "흐름 문서 하나",
    "/api/flow/catalog": "흐름 편집 카탈로그", "/api/flow/import": "흐름 가져오기", "/api/flow/meta": "흐름 메타", "/api/flow/preview": "흐름 미리보기(팩 변환)",
    "/api/graph": "그래프 편집 → 패치", "/api/graph/delete": "그래프 삭제", "/api/origin-check": "출처 연결 검사",
    "/api/runs": "실행 목록·생성(입력)", "/api/runs/preview": "실행 입력 미리보기", "/api/runs/<id>": "실행 상태",
    "/api/runs/<id>/rerun": "같은 입력으로 다시 실행", "/api/runs/<id>/cancel": "실행 취소",
    "/api/results": "결과 목록", "/api/results/<rid>/pack": "실행 당시 팩(입력)", "/api/results/<rid>/bundle.json": "입력 재현 묶음(판정·지표 없음)",
    "/api/payout": "지급 정책 비교 목록·생성", "/api/payout/op": "지급 정책 편집 연산", "/api/payout/table": "지급표 편집 입력",
    "/api/payout/example": "지급 정책 예시 입력", "/api/payout/<id>/decision": "결정 기록(사람 입력)",
    "/api/review/criteria": "기준 목록·저장", "/api/review/criteria/<id>": "기준 하나", "/api/review/criteria/<id>/copy": "기준 사본",
    "/api/review/examples": "기준 예시", "/api/review/runs": "검토할 실행 목록", "/api/review/from_goal": "게임 목표 → 기준 초안",
    "/api/review/design_project": "작업 연결", "/api/review/apply_growth": "새 성장을 변경안으로(입력)", "/api/review/changes": "변경 이력",
    "/api/review/example_run": "예시 실행 시작(입력)",
    "/api/content-policy/docs": "정책 문서 목록", "/api/content-policy/doc": "정책 문서 저장", "/api/content-policy/doc/<id>": "정책 문서(판·경고)",
    "/api/content-policy/blank": "첫 정책 시작본", "/api/content-policy/diff/<id>": "두 판의 문서 차이", "/api/content-policy/qplans": "수량 계획 목록",
    "/api/content-policy/qplan/<id>": "수량 계획 하나(입력)",
}


def _norm_py(pat):
    p = pat.replace(r"\.", ".")
    p = p.replace(r"((?:example|run):\w+)", "<rid>").replace(r"(?:run:)?([a-f0-9]{12})", "<run>")
    p = re.sub(r"\(\[\\w\\-\]\+\)|\(\\w\+\)", "<id>", p)
    return p


def app_routes(src=None):
    """app.py에 실제로 있는 API 경로(정규화한 템플릿)."""
    src = src if src is not None else (ROOT / "growthsim" / "web" / "app.py").read_text(encoding="utf-8")
    out = set(re.findall(r'path == "(/api/[^"]+)"', src))
    out |= {_norm_py(m) for m in re.findall(r'fullmatch\(r"(/api/[^"]+)"', src)}
    out |= set(re.findall(r'"(/api/content-policy/[a-z\-]+)": cpa\.', src))
    return out


def _tmpl_re(t):
    return re.compile("^" + re.sub(r"<\w+>", "[^/]+", re.escape(t).replace(r"\<", "<").replace(r"\>", ">")) + "$")


def screen_calls(static_dir=None):
    """화면 스크립트가 부르는 API 경로: {(파일, 정규화 경로)}. ${…}는 <x>로 바꾸고 ?질의는 뗀다."""
    static_dir = Path(static_dir or ROOT / "growthsim" / "web" / "static")
    out = set()
    for f in sorted(static_dir.glob("*.js")):
        t = f.read_text(encoding="utf-8")
        for m in re.finditer(r"/api/[A-Za-z0-9_.:/\-]*(?:\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}[A-Za-z0-9_.:/\-]*)*", t):
            raw = m.group(0)
            # `${sid ? `?study=…` : ''}`처럼 질의만 붙이는 치환은 경로가 아니다
            s = re.sub(r"\$\{[^{}]*\?\s*`\?[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "", raw)
            s = re.sub(r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "X", s)
            out.add((f.name, s))
    return out


def match_route(path, routes):
    for r in routes:
        if r == path or _tmpl_re(r).match(path):
            return r
    return None


# 서버 경로가 아닌 출력: 저장된 결과 엑셀에서 뽑은 집계값을 정적 화면으로 보인다
STATIC = {
    "portfolio/site": {"via": "portfolio/build.py assemble(52차 결과 엑셀·보고서 읽기)", "files": ["app.js", "model.js", "data/demo.json", "data/build.json", "design.js", "enhance_ui.js", "enhance_calc.js", "data/enhance.json", "data/path.json"],
                       "tests": [("tests/test_portfolio.py", "test_every_row_equals_workbook"), ("tests/test_portfolio.py", "test_edited_source_fails_check"),
                                 ("tests/test_portfolio.py", "test_broken_source_keeps_files"), ("tests/browser/portfolio.js", "[D-ALL]"),
                                 ("tests/browser/portfolio.js", "[D-RELOAD]"), ("tests/browser/portfolio.js", "[D-FAIL]"),
                                 # 53차 강화 설계: 본편과 같은 화면(enhance_ui.js) · 브라우저 안 계산(enhance_calc.js) · 미리 돌린 경로 결과(path.json)
                                 ("tests/test_enhance.py", "test_against_enumeration_python_and_browser"), ("tests/test_portfolio.py", "test_design_page_uses_the_same_screen_and_values_as_the_tool"),
                                 ("tests/test_portfolio.py", "test_stale_path_result_is_refused"), ("tests/browser/portfolio_enhance.js", "[E53-WEB-PATH]"),
                                 ("tests/browser/portfolio_enhance.js", "[E53-WEB-SHARE]"), ("tests/browser/portfolio_enhance.js", "[E53-WEB-FAIL]")]},
}


def audit(root=None):
    """등록부와 실제 경로·화면·시험을 대조한다. 문제 목록(빈 목록이면 통과)."""
    root = Path(root or ROOT)
    probs = []
    routes = app_routes((root / "growthsim" / "web" / "app.py").read_text(encoding="utf-8"))
    reg = set(METRIC) | set(OTHER)
    dup = set(METRIC) & set(OTHER)
    for r in sorted(dup):
        probs.append(f"중복 등록: {r}")
    for r in sorted(routes - reg):
        probs.append(f"미등록 경로: {r}")
    for r in sorted(reg - routes):
        probs.append(f"없는 경로 등록: {r}")
    for f, p in sorted(screen_calls(root / "growthsim" / "web" / "static")):
        if p.rstrip("/") in ("/api", "/api/content-policy", "/api/results", "/api/payout", "/api/review/criteria", "/api/review"):
            continue                                  # 공통 도우미가 앞부분만 쓰는 경우(실제 경로는 아래에서 따로 잡힌다)
        r = match_route(p, routes)
        if not r:
            probs.append(f"화면 호출이 서버 경로와 맞지 않음: {f} {p}")
        elif r in METRIC and f not in METRIC[r]["screens"]:
            probs.append(f"판정·지표 경로를 부르는 화면 미등록: {r} ← {f}")
    for d, v in STATIC.items():
        probs += [f"정적 화면 파일 없음: {d}/{f}" for f in v["files"] if not (root / d / f).is_file()]
    for p in sorted(root.glob("*/site/index.html")):
        d = p.parent.relative_to(root).as_posix()
        if d not in STATIC:
            probs.append(f"미등록 정적 화면: {d}")
    for r, v in {**METRIC, **STATIC}.items():
        if not v.get("via"):
            probs.append(f"공통 계산 함수 없음: {r}")
        if not v.get("tests"):
            probs.append(f"검증 시험 없음: {r}")
        for fn, probe in v.get("tests", []):
            fp = root / fn
            if not fp.exists():
                probs.append(f"시험 파일 없음: {r} → {fn}")
            elif probe not in fp.read_text(encoding="utf-8"):
                probs.append(f"시험이 경로를 쓰지 않음: {r} → {fn} ({probe})")
    return probs
