# 지급 정책표

팩 frontier 1.0.0+t3+shard · 기준 1.0.0. 가상 검토 데이터(원작 수치 아님). 귀속·상한·리셋은 현재 엔진 미지원.

| 재화 ID | 재화 | 담당 티어·용도 | 지급 규칙·수령 ID | 지급처 | 구분 | 조건 | 회당 수량 | 보상안 | 사용처(투자 ID 비용) | 기준 대비 변경 | 귀속 | 상한 | 리셋 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| xp | XP | 조건·기록용(지출 불가) | R/merc_training/repeat | 용병 훈련 | 반복 | 용병 훈련 성공 | 12 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| xp | XP | 조건·기록용(지출 불가) | R/ruined_outpost/repeat | 폐허 초소 | 반복 | 폐허 초소 성공; 해금: 용병 훈련 클리어 | 20 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| xp | XP | 조건·기록용(지출 불가) | R/ore_scout/repeat | 광맥 정찰 | 반복 | 광맥 정찰 성공; 해금: 폐허 초소 클리어 | 14 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| xp | XP | 조건·기록용(지출 불가) | R/supply_escort/repeat | 보급로 호위 | 반복 | 보급로 호위 성공; 해금: 폐허 초소 클리어 | 14 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| xp | XP | 조건·기록용(지출 불가) | R/outpost_captain/repeat | 초소 대장 | 반복 | 초소 대장 성공; 해금: 폐허 초소 클리어 | 25 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| xp | XP | 조건·기록용(지출 불가) | R/snow_chase/repeat | 설원 추격 | 반복 | 설원 추격 성공; 해금: 초소 대장 클리어 | 30 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| xp | XP | 조건·기록용(지출 불가) | R/snow_final/repeat | 설원 결전 | 반복 | 설원 결전 성공; 해금: 설원 추격 클리어; 해금: XP 누적 100 | 35 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| ap | AP | G0·목표 외 / 공용 회복 노드, 전용 반격 노드 | R/merc_training/first | 용병 훈련 | 최초 | 용병 훈련 성공 | 1 | 전체 | node_recovery 1 (공용 회복 노드); node_counter 1 (전용 반격 노드) |  | 미지원 | 미지원 | 미지원 |
| ap | AP | G0·목표 외 / 공용 회복 노드, 전용 반격 노드 | R/outpost_captain/first | 초소 대장 | 최초 | 초소 대장 성공; 해금: 폐허 초소 클리어 | 1 | 전체 | node_recovery 1 (공용 회복 노드); node_counter 1 (전용 반격 노드) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | R/merc_training/repeat | 용병 훈련 | 반복 | 용병 훈련 성공 | 1 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | R/ruined_outpost/repeat | 폐허 초소 | 반복 | 폐허 초소 성공; 해금: 용병 훈련 클리어 | 2 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | R/ruined_outpost/first | 폐허 초소 | 최초 | 폐허 초소 성공; 해금: 용병 훈련 클리어 | 2 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | R/ore_scout/repeat | 광맥 정찰 | 반복 | 광맥 정찰 성공; 해금: 폐허 초소 클리어 | 4 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | R/supply_escort/repeat | 보급로 호위 | 반복 | 보급로 호위 성공; 해금: 폐허 초소 클리어 | 1 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | R/outpost_captain/repeat | 초소 대장 | 반복 | 초소 대장 성공; 해금: 폐허 초소 클리어 | 1 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | R/snow_chase/repeat | 설원 추격 | 반복 | 설원 추격 성공; 해금: 초소 대장 클리어 | 1 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| ore | 광석 | G1·G2·목표 외 / T1 제작, T2 제작, 방호구 | C/escort_supply | 호위 일회 보급 | 수령(계정 1회) | 폐허 초소 클리어; 신뢰 보유 1 | 2 | 전체 | t1_craft 7 (T1 제작); t2_craft 5 (T2 제작); armor 3 (방호구) |  | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | R/merc_training/repeat | 용병 훈련 | 반복 | 용병 훈련 성공 | 2 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | R/ruined_outpost/repeat | 폐허 초소 | 반복 | 폐허 초소 성공; 해금: 용병 훈련 클리어 | 3 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | R/ore_scout/repeat | 광맥 정찰 | 반복 | 광맥 정찰 성공; 해금: 폐허 초소 클리어 | 2 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | R/supply_escort/repeat | 보급로 호위 | 반복 | 보급로 호위 성공; 해금: 폐허 초소 클리어 | 5 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | R/outpost_captain/repeat | 초소 대장 | 반복 | 초소 대장 성공; 해금: 폐허 초소 클리어 | 3 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | R/snow_chase/repeat | 설원 추격 | 반복 | 설원 추격 성공; 해금: 초소 대장 클리어 | 4 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | R/snow_final/repeat | 설원 결전 | 반복 | 설원 결전 성공; 해금: 설원 추격 클리어; 해금: XP 누적 100 | 4 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| hanner | Hanner | G1·G2·G3·목표 외 / T1 제작, T1 숙련, T2 제작, T2 숙련, 방호구, T3 숙련 | C/escort_supply | 호위 일회 보급 | 수령(계정 1회) | 폐허 초소 클리어; 신뢰 보유 1 | 2 | 전체 | t1_craft 5 (T1 제작); t1_mastery 2 (T1 숙련); t2_craft 5 (T2 제작); t2_mastery 3 (T2 숙련); armor 6 (방호구); t3_mastery 8 (T3 숙련) | 사용처 t3_mastery 없음→8 | 미지원 | 미지원 | 미지원 |
| emblem | 휘장 | G1 / T1 숙련 | R/outpost_captain/emblem_A | 초소 대장 | 반복 | 초소 대장 성공; 해금: 폐허 초소 클리어 | 1 | A,C | t1_mastery 3 (T1 숙련) |  | 미지원 | 미지원 | 미지원 |
| emblem | 휘장 | G1 / T1 숙련 | R/outpost_captain/emblem_B | 초소 대장 | 반복(순서별) | 초소 대장 성공; 해금: 폐허 초소 클리어 | 2·1·0, 이후 1 | B | t1_mastery 3 (T1 숙련) |  | 미지원 | 미지원 | 미지원 |
| emblem | 휘장 | G1 / T1 숙련 | R/supply_escort/emblem_bonus_C | 보급로 호위 | 조건부 1회 | 보급로 호위 성공; 해금: 폐허 초소 클리어; 이후 조건: 초소 대장 클리어; 조건 충족 후 2번째 성공에 1회 | 1 | C | t1_mastery 3 (T1 숙련) |  | 미지원 | 미지원 | 미지원 |
| frostcore | 서리핵 | G2 / T2 숙련 | R/snow_chase/repeat | 설원 추격 | 반복 | 설원 추격 성공; 해금: 초소 대장 클리어 | 1 | 전체 | t2_mastery 3 (T2 숙련) |  | 미지원 | 미지원 | 미지원 |
| frostcore | 서리핵 | G2 / T2 숙련 | R/snow_final/repeat | 설원 결전 | 반복 | 설원 결전 성공; 해금: 설원 추격 클리어; 해금: XP 누적 100 | 1 | 전체 | t2_mastery 3 (T2 숙련) |  | 미지원 | 미지원 | 미지원 |
| trust | 신뢰 | 조건·기록용(지출 불가) | R/supply_escort/first | 보급로 호위 | 최초 | 보급로 호위 성공; 해금: 폐허 초소 클리어 | 1 | 전체 |  |  | 미지원 | 미지원 | 미지원 |
| rift_shard | 균열 파편 | G3 · T3 숙련 전용(신규 재화) | R/snow_chase/rift_shard | 설원 추격 | 반복 | 설원 추격 성공; 해금: 초소 대장 클리어 | 1 | 전체 | t3_mastery 4 (T3 숙련) | 신규 지급; 신규 재화 | 미지원 | 미지원 | 미지원 |
| bp_t1 | T1 설계도 | 아이템(설계도 등) | R/outpost_captain/first | 초소 대장 | 최초 | 초소 대장 성공; 해금: 폐허 초소 클리어 | 1개(계정 보유) | 전체 | t1_craft 선행 조건 (T1 제작) |  | 미지원 | 미지원 | 미지원 |
| bp_t2 | T2 설계도 | 아이템(설계도 등) | R/snow_chase/first | 설원 추격 | 최초 | 설원 추격 성공; 해금: 초소 대장 클리어 | 1개(계정 보유) | 전체 | t2_craft 선행 조건 (T2 제작) |  | 미지원 | 미지원 | 미지원 |
