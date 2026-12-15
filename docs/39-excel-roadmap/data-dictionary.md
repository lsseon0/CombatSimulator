# 엑셀 원본 데이터 사전(39차)

이 문서는 `tools/doc_dictionary39.py`가 `growthsim/workbook.py`의 표 정의에서 만든다. 손으로 고치지 않는다.
앱은 시트 위치가 아니라 **표 ID·열 키(머리글 이름)**로 읽는다. 행 순서·정렬·필터는 결과를 바꾸지 않는다(인수 01).
회색 계산 열(`calc`)과 `…보기` 열은 사람이 읽는 표시용이고 앱이 읽지 않는다. 입력 열에 수식이 있으면 오류다.

## 기본정보 · T_info (`info`, 필수)

서식 버전·게임·데이터 버전·전투 기반 파일과 해시·부모 버전·담당·변경 이유

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 항목 | `field` | 키 | 글자 |  |  |
| 값 | `value` | 입력 | 글자 |  |  |
| 설명 | `desc` | 계산(읽지 않음) | 글자 |  |  |

## 로드맵 · T_roadmap (`roadmap`, 선택)

기획 단계는 사건(P00~P11)·ACT와 분리한다. 소개 단계를 옮겨도 실제 진입 조건은 콘텐츠 표에서만 바뀐다

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 단계 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 회차 | `cycle` | 입력 | 정수 |  |  |
| 기획 레벨 | `level` | 입력 | 글자 |  |  |
| 단계 이름 | `name` | 입력 | 글자 |  |  |
| ACT | `act` | 입력 | 정수 |  |  |
| 지역 | `region` | 입력 | 글자 | regions |  |
| 회차 내 목표 분 | `minutes` | 입력 | 수 |  |  |
| 기준 사건 | `event` | 입력 | 글자 | milestones |  |
| 의도 | `intent` | 입력 | 글자 |  |  |
| 관찰 이유 | `observe` | 입력 | 글자 |  |  |
| 달라지는 선택 | `choice` | 입력 | 글자 |  |  |
| 성장 목표(파생) | `goals_view` | 계산(읽지 않음) | 글자 |  |  |
| 소개 콘텐츠(파생) | `contents_view` | 계산(읽지 않음) | 글자 |  |  |

## 성장목표 · T_goals (`goals`, 선택)

조건 종류 목표의 조건은 「조건」 표(대상 표=goals, 칸=target)에 한 행씩

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 목표 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 로드맵 단계 | `stage` | 입력 | 글자 | roadmap |  |
| 목표 표시명 | `label` | 입력 | 글자 |  |  |
| 목표 이름 | `name` | 입력 | 글자 |  |  |
| 대상 | `scope` | 입력 | 글자 | account, character |  |
| 캐릭터 | `actor` | 입력 | 글자 | actors |  |
| 축 | `axis` | 입력 | 글자 | equipment, action, skill, camp, companion, long, training |  |
| 필수·선택 | `need` | 입력 | 글자 | required, optional |  |
| 회차 | `cycle` | 입력 | 정수 |  |  |
| 모집단 | `population` | 입력 | 글자 |  |  |
| 비교군 묶음 | `group` | 입력 | 글자 |  |  |
| 대상 그룹 | `groups` | 입력 | 목록(쉼표) |  | 쉼표로 여러 그룹. 비우면 모든 표본이 대상 |
| 목표 종류 | `target_kind` | 입력 | 글자 | stat, conditions |  |
| 능력치 | `stat` | 입력 | 글자 |  |  |
| 계통 | `lines` | 입력 | 목록(쉼표) |  |  |
| 최소 | `min` | 입력 | 수 |  |  |
| 마감 단위 | `deadline_unit` | 입력 | 글자 | play_minutes, cycle_minutes, sessions |  |
| 마감 값 | `deadline` | 입력 | 수 |  |  |
| 필요 성장 | `required` | 입력 | 목록(쉼표) | growth |  |
| 목표 달성률 | `target_rate` | 입력 | 수 |  |  |
| 허용 지연(분) | `delay_max` | 입력 | 수 |  |  |
| 잔고 하한 | `stock_min` | 입력 | 수 |  |  |
| 잔고 상한 | `stock_max` | 입력 | 수 |  |  |
| 목적 | `purpose` | 입력 | 글자 |  |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 품목 · T_items (`items`, 필수)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 품목 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |
| 분류 | `cls` | 입력 | 글자 | currency, material, progress, item |  |
| 단위 | `unit` | 입력 | 글자 |  |  |
| 생산 지역 | `origin` | 입력 | 글자 | regions |  |
| 용도 | `role` | 입력 | 글자 |  |  |
| 소비 가능 | `spendable` | 입력 | 예/아니오 |  |  |
| 보유 범위 | `scope` | 입력 | 글자 | account, character |  |
| 보유 한도 | `cap` | 입력 | 정수 |  |  |
| 첫 허용 단계 | `first_stage` | 입력 | 글자 | roadmap |  |
| 이월 | `carry` | 입력 | 글자 |  |  |
| 중복 처리 | `dup` | 입력 | 글자 |  |  |
| 주 공급처(파생) | `sources_view` | 계산(읽지 않음) | 글자 |  |  |
| 주 소비처(파생) | `uses_view` | 계산(읽지 않음) | 글자 |  |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 지역 · T_regions (`regions`, 필수)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 지역 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |

## 사건 · T_milestones (`milestones`, 필수)

도달 조건은 「조건」 표(대상 표=milestones, 칸=when)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 사건 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |
| 지역 | `region` | 입력 | 글자 | regions |  |

## 콘텐츠 · T_contents (`contents`, 필수)

진입 조건은 「조건」 표(대상 표=contents, 칸=unlock). 최소 회차는 여기서만 입력

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 콘텐츠 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |
| 유형 | `kind` | 입력 | 글자 | story, field, mission, boss, optional, endgame |  |
| 지역 | `region` | 입력 | 글자 | regions |  |
| ACT | `act` | 입력 | 정수 |  |  |
| 소개 단계 | `stage` | 입력 | 글자 | roadmap |  |
| 최소 회차 | `min_cycle` | 입력 | 정수 |  |  |
| 최대 회차 | `max_cycle` | 입력 | 정수 |  |  |
| 성공 분 | `success_min` | 입력 | 수 |  |  |
| 실패 분 | `fail_min` | 입력 | 수 |  |  |
| 전투 프로필 | `profile` | 입력 | 글자 | profiles |  |
| 회차 초기화 | `cycle_reset` | 입력 | 예/아니오 |  |  |
| 선택 콘텐츠 | `optional` | 입력 | 예/아니오 |  |  |
| 플레이 목적 | `purpose` | 입력 | 글자 |  |  |
| 보상 역할 | `reward_role` | 입력 | 글자 |  |  |
| 대체 공급처 | `alt_source` | 입력 | 글자 |  |  |
| 진입 조건(파생) | `entry_view` | 계산(읽지 않음) | 글자 |  |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 전투프로필 · T_profiles (`profiles`, 필수)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 프로필 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |
| 방해 확률 | `interrupt` | 입력 | 수 |  |  |
| 패턴 | `pattern` | 입력 | 글자 |  |  |

## 지급표 · T_rewards (`rewards`, 필수)

같은 규칙 키의 여러 행 = 한 규칙의 여러 품목. 보유품은 수량 1

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 규칙 키 | `rule` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 출처 종류 | `source` | 입력 | 글자 | content, claim, growth |  |
| 출처 키 | `source_key` | 입력 | 글자 |  |  |
| 지급 사건 | `event` | 입력 | 글자 | success, first_success, cycle_first_success, success_count_after, claim, activit |  |
| n회 | `n` | 입력 | 정수 |  |  |
| 품목 | `item` | 입력 | 글자 | items |  |
| 수량 | `qty` | 입력 | 정수 |  |  |
| 자격 활동 | `contents` | 입력 | 목록(쉼표) | contents |  |
| 수령 지역 | `region` | 입력 | 글자 | regions |  |
| 한도 | `limit` | 입력 | 글자 | cycle_first_while_owned, cycle_once |  |
| 정책 분류 | `classify` | 입력 | 글자 | plan, support, own_rule, excluded, unset |  |
| 적용 정책 | `policy` | 입력 | 글자 |  |  |
| 예외 키 | `exception` | 입력 | 글자 |  |  |
| 근거 | `basis` | 입력 | 글자 |  |  |
| 출처 이름(파생) | `source_view` | 계산(읽지 않음) | 글자 |  |  |
| 규칙 기타(JSON) | `rule_extra` | 입력 | json |  |  |

## 별도수령 · T_claims (`claims`, 선택)

수령 조건은 「조건」 표(대상 표=claims, 칸=requires), 지급 품목은 지급표(출처 종류=별도 수령)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 수령 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |
| 한도 | `limit` | 입력 | 글자 | account_once, character_once, period, cycle |  |
| 현지 수령 지역 | `site_region` | 입력 | 글자 | regions |  |
| 자격 활동 | `earn_on` | 입력 | 목록(쉼표) | contents |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 성장 · T_growth (`growth`, 필수)

조건=「조건」 표(growth/requires), 비용=「성장비용」, 능력치·액션 변형=「성장효과」

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 성장 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |
| 소유 | `scope` | 입력 | 글자 | account, character |  |
| 캐릭터 | `actor` | 입력 | 글자 | actors |  |
| 축 | `axis` | 입력 | 글자 | equipment, action, skill, camp, companion, long, training |  |
| 슬롯 | `slot` | 입력 | 글자 |  |  |
| 만드는 장비 | `makes_gear` | 입력 | 글자 | gear |  |
| 배우는 액션 | `teaches` | 입력 | 목록(쉼표) |  |  |
| 효과 설명 | `effect_text` | 입력 | 글자 |  |  |
| 관측 지표 | `metric` | 입력 | 글자 |  |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 성장비용 · T_costs (`costs`, 필수)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 성장 키 | `growth` | 키 | 글자 | growth |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 품목 | `item` | 입력 | 글자 | items |  |
| 수량 | `qty` | 입력 | 정수 |  |  |
| 성장 이름(파생) | `growth_view` | 계산(읽지 않음) | 글자 |  |  |

## 성장효과 · T_effects (`effects`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 성장 키 | `growth` | 키 | 글자 | growth |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 효과 종류 | `kind` | 입력 | 글자 | stat, mod, party, equip |  |
| 능력치 | `stat` | 입력 | 글자 |  |  |
| 계통 | `line` | 입력 | 글자 |  |  |
| 값 | `value` | 입력 | 수 |  |  |
| 장비 | `gear` | 입력 | 글자 | gear |  |
| 액션 | `action` | 입력 | 글자 |  |  |
| 변형 구분 | `mod_kind` | 입력 | 글자 |  |  |
| 변형 효과 | `effect` | 입력 | 글자 |  |  |
| 발동 | `trigger` | 입력 | 글자 |  |  |
| 허용 구간 | `window` | 입력 | 정수 |  |  |
| 자원 | `resource` | 입력 | 글자 |  |  |
| 변수 | `param` | 입력 | 글자 |  |  |
| 추가 조건 | `condition` | 입력 | 글자 |  |  |
| 동시 장착 그룹 | `group` | 입력 | 글자 |  |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 조건 · T_conditions (`conditions`, 필수)

같은 칸의 행은 모두 충족(AND). 「하나 이상」 행 아래(상위 순번)의 행은 그중 하나(OR)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 대상 표 | `owner` | 입력 | 글자 |  |  |
| 대상 키 | `owner_key` | 입력 | 글자 |  |  |
| 칸 | `field` | 입력 | 글자 |  |  |
| 순번 | `seq` | 입력 | 정수 |  |  |
| 상위 순번 | `parent` | 입력 | 정수 |  |  |
| 조건 종류 | `type` | 입력 | 글자 | cleared, earned, balance, item, invested, level, any, gear, item_level, mileston |  |
| 참조 | `ref` | 입력 | 글자 |  |  |
| 값 | `value` | 입력 | 수 |  |  |
| 설명(파생) | `view` | 계산(읽지 않음) | 글자 |  |  |

## 장비 · T_gear (`gear`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 장비 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `name` | 입력 | 글자 |  |  |
| 부위 | `slot` | 입력 | 글자 |  |  |
| 아이템 레벨 | `ilvl` | 입력 | 정수 |  |  |
| 티어 | `tier` | 입력 | 정수 |  |  |
| 능력치 | `stat` | 입력 | 글자 |  |  |
| 계통 | `line` | 입력 | 글자 |  |  |
| 값 | `value` | 입력 | 수 |  |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 레벨 · T_levels (`levels`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 레벨 | `level` | 키 | 정수 |  |  |
| 누적 경험치 | `xp` | 입력 | 정수 |  |  |

## 플레이조건 · T_cohorts (`cohorts`, 필수)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 비교군 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 이름 | `label` | 입력 | 글자 |  |  |
| 숙련도 | `profile` | 입력 | 글자 |  |  |
| 세션 분 | `session` | 입력 | 수 |  |  |

## 설정 · T_settings (`settings`, 필수)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 설정 키 | `field` | 키 | 글자 |  |  |
| 값(JSON) | `value` | 입력 | json |  |  |
| 설명 | `desc` | 계산(읽지 않음) | 글자 |  |  |

## 유형정책 · T_pol_types (`pol_types`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 유형 | `key` | 키 | 글자 | story, field, mission, boss, optional, endgame |  |
| 이름 | `name` | 입력 | 글자 |  |  |
| 목표 | `goal` | 입력 | 글자 |  |  |
| 지급 방침 | `guide` | 입력 | 글자 |  |  |
| 금지·주의 | `avoid` | 입력 | 글자 |  |  |
| 지표 | `metric` | 입력 | 글자 |  |  |
| 목표값 | `target` | 입력 | 글자 |  |  |

## 정책단계 · T_pol_stages (`pol_stages`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 단계 키 | `key` | 키 | 글자 |  |  |
| 이름 | `name` | 입력 | 글자 |  |  |
| 지역 이름 | `region` | 입력 | 글자 |  |  |
| 목표 | `goal` | 입력 | 글자 |  |  |

## 정책계획 · T_pol_plans (`pol_plans`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 계획 키 | `key` | 키 | 글자 |  |  |
| 순서 | `order` | 입력 | 정수 |  | 정렬·필터와 무관한 계산 순서(작은 수 먼저) |
| 유형 | `kind` | 입력 | 글자 | story, field, mission, boss, optional, endgame |  |
| 단계 | `region` | 입력 | 글자 |  |  |
| 목표 | `goal` | 입력 | 글자 |  |  |
| 품목 | `focus` | 입력 | 글자 | items |  |
| 지급 시점 | `when` | 입력 | 글자 | success, first_success, cycle_first_success, success_count_after, claim, activit |  |
| 최소 | `min` | 입력 | 수 |  |  |
| 최대 | `max` | 입력 | 수 |  |  |
| 금지 | `forbid` | 입력 | 예/아니오 |  |  |
| 근거 | `note` | 입력 | 글자 |  |  |
| 대상 콘텐츠 | `ids` | 입력 | 목록(쉼표) | contents |  |
| 연결 규칙 | `bindings` | 입력 | 글자 |  |  |
| 기타(JSON) | `extra` | 입력 | json |  | 표에 열이 없는 고급 설정(비우면 없음) |

## 배분계획 · T_alloc (`alloc`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 목표 묶음 | `bundle` | 입력 | 글자 |  |  |
| 구간(단계) | `segment` | 입력 | 글자 | roadmap |  |
| 품목 | `item` | 입력 | 글자 | items |  |
| 공급처 | `supplier` | 입력 | 글자 | contents |  |
| 역할 | `role` | 입력 | 글자 |  |  |
| 비중 | `weight` | 입력 | 수 |  |  |
| 고정 수량 | `fixed` | 입력 | 정수 |  |  |
| 예비량 | `reserve` | 입력 | 정수 |  |  |
| 회수할 기존 지급 | `reclaim` | 입력 | 정수 |  |  |
| 메모 | `note` | 입력 | 글자 |  |  |

## 예외변경 · T_exceptions (`exceptions`, 선택)

| 열 | 키 | 구분 | 형식 | 참조·허용값 | 설명 |
|---|---|---|---|---|---|
| 변경 키 | `key` | 키 | 글자 |  |  |
| 대상 행 | `target` | 입력 | 글자 |  |  |
| 기준 버전 | `base_version` | 입력 | 글자 |  |  |
| 전 | `before` | 입력 | 글자 |  |  |
| 후 | `after` | 입력 | 글자 |  |  |
| 허용 사유 | `reason` | 입력 | 글자 |  |  |
| 검토자 | `reviewer` | 입력 | 글자 |  |  |
| 만료일 | `expires` | 입력 | 글자 |  |  |
| 재검토 조건 | `recheck` | 입력 | 글자 |  |  |

