# 성장·보상 밸런스 시뮬레이터 (MVP)

빈딕투스: 디파잉 페이트의 공개된 성장 구조(여정 레벨 공유, 공용·전용 어빌리티, 설계도 → 캐릭터별 제작 → 숙련)를 참고한 포트폴리오용 시뮬레이터입니다. **보상 정책이 숙련도와 플레이 시간이 다른 유저에게 어떤 성장 경험을 만드는지** 비교합니다.

> **데이터 주의.** `config/default.json`의 모든 비용·확률·시간·성공률은 [docs/03-balance-baseline.md](docs/03-balance-baseline.md)의 **포트폴리오용 가설값**입니다. 디파잉 페이트의 공식 수치가 아닙니다. 공식 자료에서 확인한 규칙과 미공개 항목은 [docs/01-progression-research.md](docs/01-progression-research.md)에 따로 정리되어 있습니다.

- 기획: [01 조사](docs/01-progression-research.md) · [02 루프 사양](docs/02-growth-loop-spec.md) · [03 밸런스 기준안](docs/03-balance-baseline.md)
- 기술 스택: Python 3.10+ 표준 라이브러리만 사용합니다(외부 패키지 없음). CLI와 JSON 설정으로 동작하고, 성장·보상 비교는 브라우저 UI(아래 「브라우저 분석 UI」)로도 볼 수 있습니다.

## 빠른 실행

```bash
python3 -m growthsim scenarios                      # 시나리오·프로필 목록
python3 -m growthsim validate                       # 모든 시나리오 설정 검증
python3 -m unittest -v                              # 테스트 203개
python3 -m growthsim experiment --list              # 비교 실험 프리셋 B·C·D·P 목록
python3 -m growthsim growth validate                # 성장 팩 검증 (아래 「성장 팩」)
```

### 설정 덮어쓰기와 유효 설정 확인

적용 순서는 **기본 설정(`config/default.json`) → 시나리오 overrides → (실험 프리셋이면) 변형 overrides → `--set` 사용자 덮어쓰기**입니다. 뒤에 적용한 값이 이깁니다. 병합한 결과 전체를 스키마로 검증하므로, 오타 키나 잘못된 자료형·범위·유한성은 실행 전에 필드 경로와 함께 거절됩니다(종료 코드 2).

```bash
python3 -m growthsim config --scenario origin_alpha_cooldown --set contents.zone_boss.cooldown_after_success=1
python3 -m growthsim validate --set weapon.blueprint.craft_cost.hanner=-4   # 오류: weapon.blueprint.craft_cost.hanner: >= 0
python3 -m growthsim batch --scenarios origin_alpha_cooldown --show-config --set contents.zone_boss.cooldown_after_success=1
```

- `--set PATH=JSON` 값은 JSON으로 해석하고, JSON이 아니면 문자열로 씁니다.
- `scenarios.*`, `acquisition_experiment.*`, `default_scenario` 경로는 시나리오 병합 전 원본에 적용합니다.
- `--runs`, `--trials`, `--workers`, `--max-sessions`, `--max-successes`는 1 이상만 받습니다.

### 한 명의 진행 로그

```bash
python3 -m growthsim run --profile novice_25 --run-index 3
python3 -m growthsim run --profile expert_50 --scenario control_drop --seed 7 --json out/run.json
python3 -m growthsim run --force-rate 1             # 확정 성공 경로
python3 -m growthsim run --show-config              # 실제로 적용된 설정을 먼저 출력
python3 -m growthsim run --farming-policy expected_efficiency   # 파밍 선택 정책 바꾸기
```

로그 한 줄에는 시도 번호, 회차, 콘텐츠, 성공 여부와 성공률, 소요 시간, 누적 플레이 시간, 보상, 지출, 공격·생존 수치, 여정 레벨, 재화 잔액, 새로 도달한 마일스톤(★)이 표시됩니다. JSON 이벤트의 `choice`에는 그 시도를 고른 정책·이유·후보·부족 재화·점수가 들어 있습니다. 회차가 끝날 때마다 사용한 시간과 미사용 시간도 표시합니다(미사용 시간은 플레이 시간에 넣지 않습니다).

### 배치 실행

```bash
# 기본 시나리오(origin) × 네 프로필 × 5,000명 × 최대 10회차
python3 -m growthsim batch

# 모든 시나리오, 병렬 실행, JSON 저장 (결과는 워커 수와 무관하게 동일)
python3 -m growthsim batch --scenarios all --workers 4 --json results/batch_all.json

# 무기 획득 방식 세 가지만, 프로필 두 개
python3 -m growthsim batch --scenarios control_craft control_drop control_hybrid --profiles novice_25 expert_50

# 설정값 덮어쓰기(JSON 값): 최종 보스를 보류하고 무기부터 얻는 보조 실험
python3 -m growthsim batch --scenarios control_craft control_drop control_hybrid origin --workers 4 \
  --set policy.try_final_on_unlock=false --set policy.final_retry_every_zone_attempts=1000000
```

배치 출력 끝에는 **관측 구간 비교**가 붙습니다. 기본 관측 기간(10회차) 외에 `batch.horizons`의 구간(기본: 2회차, 누적 플레이 50분)에서 같은 표본을 잘라 다시 집계합니다.

- **회차 구간:** 시뮬레이션은 인과적이라 10회차 실행을 2회차에서 자른 결과는 2회차만 실행한 결과와 같습니다(테스트로 확인).
- **누적 플레이 시간 구간:** 25분 프로필과 50분 프로필을 같은 플레이 시간(50분)으로 비교합니다. 50분 전에 관측이 끝난 플레이어(예: 10회차를 다 써도 50분이 안 된 경우)는 `observable`에서 빠진 수로 따로 표시합니다.
- 모든 표에는 표본 수와 관측 기간을 함께 적습니다.

### 비교 실험 프리셋 (B·C·D·P)

```bash
python3 -m growthsim experiment --list
python3 -m growthsim experiment B --workers 4 --json results/experiment_B.json   # 재료 병목
python3 -m growthsim experiment C --workers 4 --json results/experiment_C.json   # 장비와 숙련
python3 -m growthsim experiment D --workers 4 --json results/experiment_D.json   # 최초 보상 역할
python3 -m growthsim experiment P --workers 4 --json results/experiment_P.json   # 파밍 정책 쌍
python3 -m growthsim experiment B --profiles novice_25 --runs 1000 --farming-policy expected_efficiency
```

프리셋은 `config/default.json`의 `experiments`에 있습니다. 변형마다 시나리오와 overrides를 정하고, 모든 변형·프로필이 같은 시드와 같은 `run_index`를 씁니다. 그래서 변형끼리 같은 플레이어를 비교합니다.

| 프리셋 | 고정 | 바꾸는 것 | 출력 |
|---|---|---|---|
| **B 재료 병목** | 제작 목표(무기 공용4·Hanner4, 숙련 보스4·Hanner2), 난도, 최초 보상 | 훈련전·구간 보스 반복 보상의 공용/보스 재료 구성 (B0 기준 구간 공용1·보스2, B1 공용0·보스3, B2 공용2·보스1, B3 훈련 공용1 + 구간 공용0·보스3) | 목표 시점의 부족 재화(병목), 부족 상태 시도 비중, 콘텐츠별 시간 비중, 다음 보스 첫 성공 |
| **C 장비와 숙련** | 성장(`growth.frozen=true`: 어빌리티·제작·숙련·스탯 장비·드롭이 생기지 않음) | 시작 장비 `growth.initial_loadout` (C0 없음, C1 무기+숙련1 공3, C2 +스탯 장비 공3·생2). 같은 장비 안에서 초보/숙련 프로필 비교 = 장비 고정·숙련 변화, 같은 프로필 안에서 C0~C2 비교 = 숙련 고정·장비 변화 | 콘텐츠별 첫 시도 성공률(모델값/표본값), 실패 소모 시간 |
| **D 최초 보상** | 구간 보스 2회 클리어 시점의 총 지급량(AP1·보스4·공용4·Hanner6·XP32). 실행 전에 맞는지 검사하고 다르면 거절 | 최초/반복 배분 (D0 기준, D1 최초 집중: 최초 공용4·Hanner4·보스4, 반복 Hanner1, D2 반복으로 이전: 최초 공용0·반복 공용2) | 첫 업그레이드, 해금→첫 클리어 간격(구간 보스, 최종 보스) |
| **P 정책 쌍** | 프로필·시드·초기 조건 | 파밍 정책(규칙 vs 기대효율) × 세 조건(원작, 알파 대기, B3) | 쌍별로 같은 플레이어의 도달 시점 비교(B가 빠름/같음/느림, 한쪽만 도달, 평균 차이) |

### 파밍 선택 정책 (`policy.farming`)

기본값은 기존 `rule`입니다. `expected_efficiency`는 `--farming-policy` 또는 `--set policy.farming="expected_efficiency"`로 고릅니다.

- **적용 범위:** 파밍 단계(최종 보스 차례가 아닐 때)에만 씁니다. 최종 보스 해금 직후 도전, 구간 보스 3시도마다 재도전, 목표 달성 후 최종 보스 우선, 회차 시간 예산은 두 정책이 같습니다.
- **점수:** `성공률 × Σ min(성공 시 보상, 부족량) ÷ (성공률 × 성공 시간 + (1 − 성공률) × 실패 시간)`. 부족 재화를 분당 얼마나 채우는지에 대한 기대값입니다.
  - 부족량을 넘는 보상(초과분)은 세지 않습니다.
  - 이미 받은 최초 보상은 빼고, 아직 받지 않았으면 넣습니다.
  - 입장할 수 없는 콘텐츠(미해금, 재입장 대기, 남은 시간 부족)와 최종 보스는 후보에서 뺍니다.
- **동점:** 기존 선호 순서(구간 보스 → 훈련전)를 따릅니다. 이유는 `efficiency:tie_rule_order`.
- **대체 규칙:** 부족 재화가 없으면(드롭 전용이라 제작 목표가 없을 때 `efficiency:drop_only_fallback`, 그 밖 `efficiency:no_shortfall_fallback`) 또는 모든 후보 점수가 0이면(`efficiency:no_useful_content_fallback`) 기존 선호 순서로 고릅니다.
- **기록:** 선택마다 이유를 세어 배치 결과의 `choice_reasons_mean`에 넣고, 단일 실행 이벤트의 `choice`에 점수까지 남깁니다.
- 재화 단위는 가중치 없이 더하고, 드롭 확률은 점수에 넣지 않습니다.

### 그림 한 장 요약

```bash
NODE_PATH=$(npm root -g) python3 tools/make_summary_chart.py   # results/experiment_{B,C,D}.json → results/summary.svg, .png
```

PNG 변환에는 Node용 Playwright가 필요합니다. 없으면 SVG만 만듭니다.

![B·C·D 실험 요약](results/summary.png)

### 획득 단위 실험 (이론값과 표본값)

```bash
python3 -m growthsim acquisition --trials 100000 --json results/acquisition.json
python3 -m growthsim acquisition --trials 1000 --max-successes 5000 --set scenarios.control_drop.overrides.weapon.direct.drop_chance=0.0001
```

표본 1회는 `--max-successes`(기본 100,000)까지 성공을 반복합니다. 상한까지 얻지 못한 시행은 미획득으로 따로 세고, 분위수가 그 구간에 걸리면 `>상한`으로 표시합니다.

### 결과 파일의 재현 정보

`--json`으로 저장한 `run`·`batch`·`acquisition`·`experiment` 결과에는 `metadata`가 붙습니다.

| 항목 | 내용 |
|---|---|
| `result_schema_version` | 결과 JSON 구조 버전(현재 `3.0`. 마일스톤 키를 역할 기반으로 바꾸면서 올림) |
| `seed`, `argv` | 시드와 실행 인자 |
| `code` | 패키지 버전, `growthsim/*.py` 내용 해시(`source_sha256`), git 커밋과 미커밋 변경 여부, Python 버전 |
| `config` | 원본 설정 전체 스냅샷(`raw_snapshot`)과 해시, `--set` 목록(`user_overrides`) |

배치 결과의 각 시나리오에는 최종 적용 설정(`effective_config`)도 들어 있습니다. 동료는 `raw_snapshot`을 설정 파일로 저장하고 같은 `--set`, 시드, `--runs`, `--max-sessions`로 실행하면 같은 결과를 얻습니다. `source_sha256`이 같으면 같은 코드입니다.

## 성장 팩: 성장 목표 달성률 검토

질문: **각 성장 단계에서 재료가 계획대로 들어오고, 그 재료를 실제로 투자해 기한 안에 목표 성능을 갖추는가?** 기존 3단 체인 시뮬레이터와 따로, 콘텐츠·보상·투자를 데이터로 정의하는 성장 팩 엔진(`growthsim/growth*.py`, `growthsim/pack.py`)을 추가했습니다. 보스 클리어율은 콘텐츠 진행을 설명하는 보조 지표로만 기록하고, 성장 달성이나 보상안 판정에는 쓰지 않습니다.

> `docs/06-content-pack-and-policy-review.md`는 저장소에 없어 docs/01~03과 이번 요청의 확정 사양을 기준으로 삼았습니다. 팩의 모든 수치는 실무 검토용 가상 기준입니다.

### 실행

```bash
python3 -m growthsim growth validate                                    # 팩 검증
python3 -m growthsim growth run --cohort novice_25 --run-index 3        # 한 명의 로그와 목표 판정
python3 -m growthsim growth run --cohort novice_25 --plan B --priority armor_first --timing reserve --claims off
python3 -m growthsim growth replay --workers 4 --json results/growth_replay.json      # 보상안 A/B/C 지급표 재생
python3 -m growthsim growth batch --workers 4 --json results/growth_batch.json        # 교차 실험(대표 배치)
python3 -m growthsim growth batch --overlay packs/overlays/eighth_content_frost_cave.json \
  --inflow A --priority weapon_first --timing immediate --workers 4                    # 여덟 번째 콘텐츠
python3 -m growthsim growth batch --set combat.stat_bonus_per_point=0.04 --runs 300   # 민감도: 투자가 성공률을 올림
```

- 적용 순서: 팩 파일(`--pack`, 기본 `packs/frontier_v1.json`) → 오버레이(`--overlay`, 여러 개 가능) → `--set`. 병합 결과 전체를 검증하고, 잘못된 참조·자료형은 필드 경로와 함께 거절합니다(종료 코드 2).
- `--json` 결과에는 팩 ID·버전·해시·전체 스냅샷, 오버레이·덮어쓰기 목록, 시드, 코드 해시와 커밋이 들어 있습니다(`result_schema_version: growth/1`).
- 대표 배치 소요 시간: 4코어 `--workers 4`에서 교차 실험 약 2분 30초, 재생 약 35초.

### 팩 구조 (`packs/frontier_v1.json`, `growth-pack/1`)

| 구역 | 내용 |
|---|---|
| `pack` | ID, 버전, 스키마, 데이터 주의 문구 |
| `currencies`, `items`, `stats` | 재화(XP·신뢰는 지출 불가), 계정 아이템(T1·T2 설계도), 능력치와 계통(공격: 무기·전용 노드, 생존: 공용 노드·방호구) |
| `contents` | 성공/실패 시간, 해금 조건(`cleared`, `earned`, `balance`, `item`, `invested`) |
| `reward_rules` | 지급 규칙 ID별 보상. `when` = `success`(반복, 순서별 `sequence` 가능) / `first_success`(반복 보상에 더해 1회) / `success_count_after`(조건 이후 n번째 성공에 1회). `plans`로 보상안에 묶음 |
| `claims` | 일회 수령(호위 보급). 계정당 1회, 조건 충족 시 수령 이벤트로 지급 |
| `investments` | 투자 ID별 범위(계정·캐릭터), 선행 조건, 비용, 효과(능력치·계통·값) |
| `goals` | 단계 ID, 대상 표본, 범위, 필수 투자 ID, 목표 능력치(계통 지정), 기한과 단위 |
| `profiles`, `cohorts`, `combat`, `observation` | 콘텐츠별 성공률(초보·숙련), 네 코호트, 성공률 모델, 관측 종료 규칙 |
| `policies`, `reward_plans`, `experiments` | 선택·투자 우선순위·투자 시점·수령 기본값, 보상안 A/B/C, 재생·교차 실험 조건 |

콘텐츠 7개와 투자 7개는 요청 사양 그대로입니다. 성공률은 사양에 없어 가상값을 정했습니다(초보 훈련 85% → 결전 40%, 숙련 97% → 65%, 팩 `profiles`).

| 목표 | 범위 | 필수 투자 | 목표 수치 | 기한 |
|---|---|---|---|---|
| G0 | 계정 | 공용 회복 노드(AP 1) | 공용 노드 생존 ≥ 1 | 누적 25분 |
| G1 | 캐릭터 | T1 제작(설계도·광석 7·Hanner 5) + T1 숙련(휘장 3·Hanner 2) | 무기 계통 공격 ≥ 2 | 누적 100분 |
| G2 | 캐릭터 | T2 제작(설계도·T1 숙련·광석 5·Hanner 5) + T2 숙련(서리핵 3·Hanner 3) | 무기 계통 공격 ≥ 4 | 누적 200분 |

방호구(생존 +2)와 전용 반격 노드(공격 +1)는 무기 계통이 아니므로 G1·G2에 합산하지 않습니다(테스트로 확인).

### 성장 달성률과 기록

- **성장 달성률 = 기한 안에 필수 투자를 모두 마치고 목표 수치도 충족한 인원 ÷ 목표에 배정된 전체 시작 인원.** 앞 단계에서 막힌 표본, 재료가 있어도 투자하지 않은 표본, 투자 후 수치가 모자란 표본도 분모에 남습니다.
- 기한은 실행 시작부터 센 누적 플레이 분이고 경계 시각을 포함합니다(정확히 100분에 완료한 숙련은 G1 달성).
- 관측은 누적 플레이가 가장 늦은 기한(200분)에 닿을 때까지 이어집니다. 보스를 먼저 잡아도 끝내지 않습니다.
- **같은 시각 처리 순서:** 보상·해금 → 수령 → 투자 가능 기록 → 투자 → 목표 판정. 투자 가능 여부는 비용 차감 직전에도 기록하므로 즉시 구매한 경우도 빠지지 않습니다.
- **표본별 기록:** 투자마다 선행 조건 충족, 투자 가능(선행 + 비용), 실제 지출·적용 시각을 따로 남기고, 목표마다 목표 수치 충족 시각과 달성 시각을 남깁니다.
- **보고서의 세 비율:** 전체 투자 가능률(가능 인원 ÷ 전체), 가능자 중 투자율(완료 ÷ 가능), 전체 성장 달성률. 표본이 「가능」하다는 것은 필수 투자 중 기한까지 끝나지 않은 첫 항목이 기한 안에 한 번이라도 투자 가능했다는 뜻입니다.
- **미달 사유:** 필수 투자 순서대로 기한 안에 끝나지 않은 첫 항목을 봅니다. 선행 조건 미충족은 선행 미해금(막은 조건을 함께 기록, 예: `T2 설계도`, `T1 숙련`), 선행은 됐지만 비용을 못 맞췄으면 재료 부족, 투자할 수 있었는데 안 했으면 투자 보류, 모두 투자했는데 목표 수치가 모자라면 투자 후 수치 미달입니다.
- **추적 중단:** 기한 전에 관측이 끝난 미달 표본(`observation.max_sessions` 초과 등)은 확인된 미달과 따로 셉니다.
- **추적 ID:** 모든 유입은 지급 규칙 ID(`R/outpost_captain/emblem_A` 등) 또는 수령 ID(`C/escort_supply`)로, 모든 지출은 투자 ID로 장부에 남습니다. 보고서는 단계 구간(0~25, 25~100, 100~200분)별 유입·지출·기한 시점 잔액과 출처별 유입을 냅니다.

### 행동 정책

- **선택(목표 지향):** 우선순위상 첫 미완료 투자와, 그 투자가 목표 소속이면 같은 목표의 남은 필수 투자를 묶어 부족 재화와 필요한 아이템을 계산합니다.
  - 지금 열린 콘텐츠로 얻을 수 없는 필요(예: 대장이 잠겨 있을 때 T1 설계도)는 해금 경로의 콘텐츠를 먼저 클리어합니다(`unlock_path`).
  - 그 밖에는 `성공률 × 부족분까지만 센 기대 보상(필요 아이템은 가중 1000) ÷ 기대 시간`이 가장 큰 콘텐츠를 고릅니다(`need:best`, 동점은 팩 순서). 수령으로 열리는 보급도 기대 보상에 넣습니다.
  - 필요가 없으면 아직 안 깬 콘텐츠를 순서대로(`explore`), 그것도 없으면 분당 XP가 큰 콘텐츠(`idle`)를 고릅니다. 콘텐츠 ID를 코드에 쓰지 않습니다.
- **투자 우선:** 무기 우선(회복 노드 → T1 제작·숙련 → T2 제작·숙련 → 방호구 → 반격 노드), 방호구 우선(회복 노드 → 방호구 → T1 … → 반격 노드).
- **투자 시점:** 즉시(우선순위대로 투자 가능한 것을 바로 산다. 앞 항목이 비싸면 뒤 항목을 먼저 살 수 있음), 유보(사면 더 높은 우선순위 항목의 비용을 못 내게 될 때 보류. 보호 대상은 선행 조건이 충족됐거나 그 사슬에 있는 항목), 보류(`hold`, 검증용).
- **호위 보급:** 기본은 수령 켬. 호위 첫 성공으로 신뢰 1을 얻은 같은 시각에 수령 이벤트로 광석 2·Hanner 2를 지급하고 신뢰는 소비하지 않습니다. 미수령 실험(`A_noclaim`)은 이 행동을 끕니다.
- **성공·시간 가정 고정:** 성공률은 프로필·콘텐츠별 고정값이고 투자로 바뀌지 않습니다(`combat.stat_bonus_per_point = 0`). 그래서 비교 결과의 차이는 재료 유입과 투자 정책에서만 나옵니다. 투자가 전투를 돕는 효과는 민감도 실행으로 따로 봅니다.

### 보상안

| 안 | 휘장 지급 | 비교 시 유의점 |
|---|---|---|
| A | 대장 성공마다 1 | 기준 |
| B | 대장 성공 순서대로 2·1·0, 이후 매번 1 | 대장 3회 성공 시점에 A와 총량이 같음(3개). 그 전까지는 앞당겨 받음 |
| C | A + 대장 첫 성공 이후 호위 성공 2회째에 1(1회) | 수급처(호위)와 총량(+1)이 함께 바뀜. 호위 일회 보급과는 별개 |

### 대표 결과

명령은 위 「실행」의 `growth replay`와 `growth batch`입니다. 네 코호트 × 안·코호트·시드별 1,000명 × 시드 3개(20261208·20261209·20261210)로, 안·코호트별 3,000명입니다. 교차 실험은 유입 4종(A, B, C, A 보급 미수령) × 투자 우선 2종 × 투자 시점 2종 = 16안입니다. 전체 결과는 [results/growth_batch.txt](results/growth_batch.txt), [results/growth_replay.txt](results/growth_replay.txt)와 `.json`에 있습니다. 메타데이터는 커밋 `b366fc3`(미커밋 변경 없음)을 가리킵니다.

**1. 지급표 재생 (같은 활동 기록).** 기준 활동 기록에서 대장 1·2·3회 성공 직후 누적 휘장은 A 1·2·3, B 2·3·3, C 1·2·4입니다(C의 +1은 대장 첫 성공 뒤 두 번째 호위 성공, 규칙 `R/supply_escort/emblem_bonus_C`). 시뮬레이션 기록 12,000개를 재생하면 B는 대장 1·2회 시점에 A보다 휘장이 많고 3회 시점에는 100% 같습니다.
- 반면 C는 A의 기록에서 한 번도 추가 지급되지 않습니다. A 정책은 대장 첫 성공 뒤 호위를 두 번 성공하는 경우가 없기 때문입니다. 지급표만으로는 C의 효과가 0으로 보이고, 행동이 바뀌어야 드러납니다(아래 교차 실험).

**2. G1(100분) 성장 달성률, 무기 우선·즉시 기준.** 숙련 코호트는 모든 안에서 99% 이상이라 차이는 초보에서만 나옵니다.

| 유입안 | 초보·25분 | 초보·50분 | 숙련·25분 | 숙련·50분 |
|---|---:|---:|---:|---:|
| A 기준 | 78.5% | 86.3% | 99.5% | 99.7% |
| B 앞당김 | 96.4% | 97.4% | 100% | 100% |
| C 호위 추가 | 84.0% | 92.7% | 99.9% | 100% |
| A 보급 미수령 | 75.7% | 83.7% | 99.3% | 99.7% |

- **미달 사유는 전부 재료 부족이고, 막힌 항목은 거의 모두 T1 숙련(휘장)입니다.** 예: A·초보·25분 미달 646명 모두 T1 숙련. 전체 투자 가능률과 성장 달성률이 같고 가능자 중 투자율은 100%입니다. 즉 재료가 모이면 바로 투자하고, 문제는 휘장 유입 속도입니다.
- 선행 미해금은 T1 설계도(대장 첫 성공 전) 88명(16안 합)뿐이고, 투자 보류·투자 후 수치 미달·추적 중단은 0명입니다.
- 시드 3개 사이의 달성률 차이는 대부분 2%p 이내입니다(표의 시드 범위).

**3. 투자 정책 교차 (초보, 보상안 A, G1).**

| | 즉시 | 유보 |
|---|---:|---:|
| 무기 우선 · 초보·25분 | 78.5% | 82.0% |
| 무기 우선 · 초보·50분 | 86.3% | 92.3% |
| 방호구 우선 · 초보·25분 | 72.9% | 72.9% |
| 방호구 우선 · 초보·50분 | 83.1% | 83.1% |

- 무기 우선·즉시는 순위가 낮은 방호구도 살 수 있으면 바로 사서(방호구 구매 P50 초보·25분 24분, 초보·50분 31분) T1 제작 재료를 먼저 씁니다. 유보는 이를 막아 초보·50분에서 G1이 6.0%p 오르고, 방호구 구매 P50이 93분으로 늦어집니다.
- 방호구 우선에서는 즉시와 유보 결과가 모든 안·코호트에서 같습니다. 방호구가 이미 첫 순위라 사면 바로 사고, 유보가 걸리는 경우(T1 제작은 되는데 방호구는 안 되는 잔액)가 표본에서 나오지 않았습니다.

**4. 보상안 차이는 행동과 맞물립니다 (A 대비 G1 %p, 초보·25분 / 초보·50분).**

| 투자 정책 | B | C | A 보급 미수령 |
|---|---|---|---|
| 무기 우선·즉시 | +17.9 / +11.1 | +5.5 / +6.4 | −2.8 / −2.6 |
| 무기 우선·유보 | +15.0 / +6.2 | +1.3 / +0.0 | −0.1 / +0.0 |
| 방호구 우선 | +22.1 / +13.9 | −0.0 / +0.6 | +0.6 / +0.2 |

- B는 총량을 늘리지 않고 휘장을 앞당기기만 했는데 모든 조합에서 가장 큰 개선입니다. 병목이 「대장 3회 성공」이기 때문입니다.
- C의 추가 휘장은 호위를 찾는 플레이어만 받습니다. 무기 우선·즉시에서는 방호구로 Hanner가 모자라 호위(Hanner 5)를 다니게 되고, 1인 평균 0.56개(초보·25분)를 받습니다. 유보에서는 0.10개, 방호구 우선에서는 0.004개(모두 초보·25분)라 효과가 거의 없습니다.
- 호위 보급 미수령은 재료가 빠듯한 무기 우선·즉시에서만 G1을 약 3%p 낮춥니다.

**5. 단계별 재료 (A · 무기 우선 · 즉시 · 초보·25분, 1인 평균 유입/지출/기한 시점 잔액).**

| 구간 | 광석 | Hanner | 휘장 | 서리핵 |
|---|---|---|---|---|
| G0 (0~25분] | 5.8 / 2.5 / 3.3 | 7.0 / 5.0 / 2.0 | 0.3 / 0 / 0.3 | 0 / 0 / 0 |
| G1 (25~100분] | 10.0 / 9.1 / 4.1 | 18.2 / 9.2 / 11.0 | 2.4 / 2.4 / 0.4 | 0.4 / 0 / 0.4 |
| G2 (100~200분] | 9.7 / 3.4 / 10.4 | 25.7 / 6.3 / 30.3 | 0.3 / 0.7 / 0 | 2.8 / 2.5 / 0.7 |

- G0 구간의 지출 대부분은 방호구(광석 3·Hanner 6)입니다. G1 기한에 Hanner는 11개가 남지만 휘장은 평균 2.75개만 들어와 숙련(3개)에 못 미치는 표본이 생깁니다.
- G2 구간은 광석·Hanner가 크게 남고 서리핵이 병목입니다. G2 미달 476명 중 466명은 T2 숙련(서리핵 부족)에서, 10명은 T2 설계도를 못 얻어 T2 제작에서 막혔습니다.

**6. 보조 지표 (판정에 쓰지 않음).** A·무기 우선·즉시에서 설원 결전 첫 성공 비율(200분까지)은 초보·25분 36.9%, 초보·50분 61.5%, 숙련·25분 90.1%, 숙련·50분 98.8%입니다. 같은 초보·25분의 G2 성장 달성률은 84.1%입니다. 보스를 못 깨도 성장을 마친 표본이 많고, 그 반대도 있습니다(테스트로 두 경우 확인).

**7. 여덟 번째 콘텐츠 (데이터만 추가).** [packs/overlays/eighth_content_frost_cave.json](packs/overlays/eighth_content_frost_cave.json)은 「얼음 동굴」(설원 추격 클리어 후 개방, 9/6분, 반복 XP 18·서리핵 2·Hanner 1, 최초 광석 3)과 프로필 성공률만 더합니다. 엔진 코드는 바꾸지 않았고, 코드에 콘텐츠 ID가 없음을 테스트로 확인합니다.
- 해금, 지급 규칙 `R/frost_cave/repeat`·`R/frost_cave/first`, 선택(서리핵이 필요할 때), 집계(콘텐츠별 시도, 보조 지표, 출처별 유입)에 그대로 반영됩니다.
- A·무기 우선·즉시의 G2 성장 달성률은 초보·25분 84.1% → 99.0%, 초보·50분 92.1% → 99.5%로 오릅니다. 서리핵 병목이 풀리기 때문입니다([results/growth_batch_frost_cave.txt](results/growth_batch_frost_cave.txt)).

### 해석 시 유의점

- G2 달성률이 G1보다 높을 수 있습니다. 목표마다 기한이 따로라, 100분까지 G1을 못 했어도 200분까지 G1·G2를 모두 마친 표본은 G2 달성으로 셉니다.
- 선택 정책은 다음 묶음의 부족분만 보는 근시안적 규칙입니다. 그래서 C처럼 「두 번 해야 받는」 보상을 계획적으로 노리지 않습니다. 다른 선택 정책을 쓰면 C의 효과가 달라질 수 있습니다.
- 성공률을 고정했으므로 방호구 우선의 생존 이득은 반영되지 않습니다. `combat.stat_bonus_per_point`로 민감도를 볼 수 있습니다.

## 신규 성장 비용·지급량 비교 (`growth compare`, `growth table`)

질문: **기준 팩을 고정한 채 신규 성장의 비용과 재화 지급량 후보를 바꾸면, 성장 목표를 기한 안에 달성하는가? 놓친다면 어떤 재화와 어떤 지급 규칙 때문인가?** 모든 수치(팩, T3 숙련, 파편 지급량, 허용 기준)는 검토용 가상 데이터이며 원작 수치가 아닙니다.

> `docs/07-live-balancing-readiness.md`는 저장소에 없어 docs/01~03, README와 이번 요청을 기준으로 삼았습니다. 운영 달력(기간 한정 지급, 리셋 일정)은 구현하지 않았습니다.

### 실행

```bash
python3 -m growthsim growth validate --overlay packs/overlays/t3_mastery.json                  # 오류: 파편 공급처 없음(경로·재화 ID 표시)
python3 -m growthsim growth validate --overlay packs/overlays/t3_mastery.json --allow-unsupplied rift_shard   # 의도적 부족 실험: 경고로 통과
python3 -m growthsim growth compare packs/compare/t3_cost_supply.json --workers 4 --json results/compare_t3.json
python3 -m growthsim growth compare packs/compare/t1_emblem_cost.json --workers 4 --json results/compare_t1.json
python3 -m growthsim growth compare packs/compare/t3_cost_supply.json --carryover rift_shard=1 hanner=30   # 기존 유저 이월 잔고
python3 -m growthsim growth table --overlay packs/overlays/t3_mastery.json --overlay packs/overlays/t3_shard_supply.json \
  --set investments.t3_mastery.cost.rift_shard=4 --base-pack packs/frontier_v1.json --format md --out results/policy_table_t3_c4_s1.md
```

- `growth compare` 한 번에 기준 후보, 비용·지급 후보, 참조(신규 성장 미도입)를 나란히 출력합니다. 내용은 성장 달성률(G0~G3, 기준 대비 %p), 기존 목표(G1·G2) 영향(참조 대비), 목표 간 달성 간격, 파밍 집중도, 재화별 장부, 해금 불일치 슬롯, 허용 기준 판정입니다.
- 대표 비교(7팩 × 4코호트 × 1,000명 × 시드 3개 × 2모드)는 4코어 `--workers 4`에서 약 3분 40초 걸립니다.
- 공통 옵션은 `--runs`, `--seeds`, `--cohorts`, `--modes fixed_activity linked`, `--acceptance FILE`, `--allow-unsupplied CUR`, `--json`입니다. JSON에는 후보별 팩 해시·스냅샷, 명세, 시드, 코드 해시가 들어갑니다.

### 비교 명세와 예시 데이터

| 파일 | 내용 |
|---|---|
| [packs/overlays/t3_mastery.json](packs/overlays/t3_mastery.json) | 신규 재화 균열 파편(`rift_shard`), T2 숙련 뒤 T3 숙련(파편 3·Hanner 8, 무기 공격 +2), 목표 G3 = 260분 안에 T3 숙련 완료 + 무기 누적 공격 +6. 단독으로는 공급처가 없어 검증에서 거절됨 |
| [packs/overlays/t3_shard_supply.json](packs/overlays/t3_shard_supply.json) | 설원 추격 성공마다 파편 지급(`R/snow_chase/rift_shard`) |
| [packs/compare/t3_cost_supply.json](packs/compare/t3_cost_supply.json) | 파편 비용 3·4·5 × 성공당 1·2 = 6후보. 기준 `c3_s1`, 참조 = T3 미도입. 정책 A·무기 우선·즉시·수령 켬, 4코호트 × 1,000 × 3시드 |
| [packs/compare/acceptance_t3.json](packs/compare/acceptance_t3.json) | 허용 기준(별도 설정). 규칙마다 지표·하한/상한·코호트·이유(`why`) |
| [packs/overlays/t1_emblem_cost4.json](packs/overlays/t1_emblem_cost4.json), [packs/compare/t1_emblem_cost.json](packs/compare/t1_emblem_cost.json), [acceptance_t1.json](packs/compare/acceptance_t1.json) | 별도 예시: T1 숙련 휘장 3 → 4 |

명세의 `candidates`는 기준 팩 위에 얹을 오버레이와 `--set`만 적습니다. 목표 수치·기한·필수 투자와 코호트는 고정 항목이라 후보가 바꾸면 실행을 거절합니다. 성장 달성률의 분모는 배정된 전체 표본입니다. 분자는 기한 안에 필수 투자를 모두 마치고 목표 수치에 도달한 표본입니다. 보스 클리어율은 판정에 쓰지 않습니다. 미달은 사유별(선행 미해금·재료 부족·보류·수치 부족)로, 관측 중단(추적 중단)은 따로 셉니다.

### 팩 검증: 해금·공급 도달성

팩을 읽을 때(모든 `growth` 명령) 보상안마다 다음을 검사하고, 실패하면 경로와 재화 ID를 붙여 거절합니다(종료 코드 2).

- **해금 순환:** 예를 들어 설원 추격과 설원 결전이 서로의 클리어를 요구하면 `해금 순환 snow_chase → snow_final → snow_chase`로 거절합니다.
- **공급처 없음:** 필수 목표의 투자 체인(선행 투자, 설계도 아이템 포함)에서 쓰는 재화가 선택 보상안으로 도달 가능한 지급처를 갖지 않으면 거절합니다. 예: `[보상안 A,B,C] goals.G3.required_investments[0]: t3_mastery ← 재화 rift_shard(균열 파편) 공급처 없음 (사용처 investments.t3_mastery.cost.rift_shard)`.
- **유한 공급 총량:** 반복 지급이 없으면 최초·조건부 1회·수령·이월 잔고의 합을 체인 비용과 비교합니다.
- **목표 수치 도달성:** 도달 가능한 투자로 얻는 최대치가 목표에 못 미치면 거절합니다.
- **조건부 지급(아이템과 재화 공통):**
  - 지급 규칙의 아이템(설계도)에도 재화와 같은 지급 조건을 적용합니다. 조건은 콘텐츠 도달, 그리고 `success_count_after`의 이후 조건(`after`)과 성공 횟수(`at_count`)입니다.
  - 이후 조건을 충족할 수 없으면 목표 ID, 막힌 아이템, 지급 규칙과 조건을 표시하고 거절합니다. 예: `goals.G2.required_investments[0]: t2_craft ← 아이템 bp_t2(T2 설계도) ← 지급 규칙 reward_rules.R/snow_chase/first(설원 추격, 조건 「신뢰 누적 2 이후 1번째 성공」) 조건 충족 불가: 재화 trust(신뢰) 공급 총량 부족(1 < 2)`.
  - 같은 규칙을 「신뢰 누적 1」로 바꾼 대조 사례는 통과하고, 실제로 설계도가 지급됩니다.
  - `after`·`at_count`는 `success_count_after`에서만 동작하므로, 다른 지급 시점에 쓰면 무시되는 대신 입력 오류로 거절합니다.
- **의도적 부족 실험:** 팩의 `validation.allow_unsupplied`([{"currency", "reason"}])나 `--allow-unsupplied CUR`, 또는 `validation.allow_unreachable_goals`로 허용합니다. 허용된 항목은 경고로 바뀌고 `validate`·`run`·`replay`·`batch`·`compare` 출력과 JSON(`validation_warnings`)에 표시됩니다([results/t3_unsupplied_run.txt](results/t3_unsupplied_run.txt), [results/t3_unsupplied_batch.txt](results/t3_unsupplied_batch.txt)).

### 두 모드: 고정 활동과 연결

| 모드 | 무엇을 고정하나 | 답하는 질문 |
|---|---|---|
| 고정 활동 `fixed_activity` | 기준 후보의 연결 실행 기록(콘텐츠·성공 여부·회차·소요 분)을 모든 후보에 그대로 적용합니다. 전투·시간을 다시 뽑지 않습니다. 후보의 지급·비용과 같은 투자 정책으로 실제 투자하고 목표를 판정합니다 | 「플레이어가 지금과 똑같이 놀 때」 바뀐 지급·비용만으로 목표를 채우는가 |
| 연결 `linked` | 시드만 같습니다. 해금·콘텐츠 선택·투자를 후보 규칙으로 다시 실행합니다 | 부족한 재화를 플레이어가 더 파밍해서 메우는가, 그 대가로 시간이 어디로 쏠리는가 |

- 기준 후보의 고정 활동 결과는 연결 결과와 같습니다(테스트로 확인). 두 모드의 차이는 후보에서만 생깁니다.
- 기록 슬롯의 콘텐츠가 후보에 없거나 후보의 해금 상태에서 잠겨 있으면 그 슬롯은 시간만 흐르고 보상을 주지 않습니다. 후보별 슬롯 수와 사유(`잠김: XP 누적 400` 등)를 집계합니다.
- `experiment_type`
  - `exogenous_supply`(기본): 지급·비용만 바꾸는 실험입니다. 후보가 콘텐츠·해금·프로필·코호트·전투·관측(활동 서명)을 바꾸면 실행을 거절합니다.
  - `linked_unlock`: 해금이 바뀌는 실험입니다. 실행은 하되 고정 활동 결과를 참고용으로 표시합니다.

### 대표 결과: T3 파편 비용 × 설원 추격 성공당 지급 ([results/compare_t3.txt](results/compare_t3.txt))

초보·25분, 1,000명 × 시드 3개 = 3,000명 (숙련 두 코호트는 연결 모드에서 6후보 모두 G3 99.8~100%). 파편 열은 1인 평균 또는 P50/P90입니다. 다른 재화와 합산하지 않습니다.

| 후보 | G3 고정 활동 | G3 연결 | G2→G3 간격 P50(분) | 설원 추격 시간 비중 | 파편 유입 평균 | G3 달성자 기말 파편 P50/P90 | G3 기한(260분) 파편 확정 부족 인원(평균 부족량) | 판정 |
|---|---|---|---|---|---|---|---|---|
| 기준 c3_s1 (3·1) | 98.7% | 98.7% | 0 | 24.1% | 2.99 | 0/0 | 0 | 탈락: G3_needs_play |
| c3_s2 (3·2) | 98.7% | 98.7% | 0 | 24.1% | 5.97 | 3/3 | 0 | 탈락: G3_needs_play, shard_surplus |
| **c4_s1 (4·1)** | 0.0% | 94.5% | 23 | 31.7% | 3.93 | 0/0 | 124 (1.00) | **합격** |
| c4_s2 (4·2) | 98.7% | 98.7% | 0 | 24.1% | 5.97 | 2/2 | 0 | 탈락: G3_needs_play |
| c5_s1 (5·1) | 0.0% | 81.5% | 52 | 38.7% | 4.75 | 0/0 | 515 (1.24) | 탈락: snow_chase_share |
| c5_s2 (5·2) | 98.7% | 98.7% | 0 | 24.1% | 5.97 | 1/1 | 0 | 탈락: G3_needs_play |
| 참조 T3 미도입 | - | - | - | 24.1% | - | - | - | - |

**판정 근거**

1. **c3_s1은 G2 파밍만으로 T3가 끝납니다.**
   - T2 숙련에는 서리핵 3개가 필요하고, 서리핵은 설원 추격에서만 반복으로 나옵니다. 그래서 G2를 마친 표본은 이미 설원 추격을 3번 성공했고 파편 3개를 갖고 있습니다.
   - T3 숙련은 G2 직후 같은 시각에 완료됩니다. 간격 P50은 0분입니다.
   - 달성률은 높지만 신규 성장이 새 플레이를 만들지 않습니다. 이를 걸러내는 기준이 `G3_needs_play`(간격 P50 ≥ 10분)입니다.
   - c3_s1 G3(98.7%)가 G2(84.1%)보다 높은 것은 기한 차이 때문입니다. G2 기한은 200분, G3 기한은 260분입니다. 남은 1.3%(40명)는 260분까지 G2 체인을 못 마친 선행 미해금입니다.
2. **성공당 2인 세 후보는 달성률이 같고 잔고만 다릅니다.**
   - c3_s2·c4_s2·c5_s2의 G3 달성률은 98.7%, 고정 활동 결과는 연결 결과와 같고, 간격은 0분입니다.
   - 서리핵 3개를 모으는 동안 파편이 6개 들어와서 비용 3·4·5를 모두 즉시 넘기기 때문입니다.
   - 차이는 달성자의 기말 파편 3·2·1개뿐입니다. 쓸 곳 없는 신규 재화가 남는 정도이고, `shard_surplus`(P90 ≤ 2)는 c3_s2만 걸러냅니다.
   - 따라서 달성률만으로는 세 후보를 구별할 수 없습니다. 공급이 비용을 얼마나 넘는지(유입 5.97 vs 지출 3/4/5)를 함께 봐야 합니다.
3. **c4_s1과 c5_s1은 두 모드의 결과가 크게 다릅니다.**
   - 고정 활동 모드에서는 G3가 0%이고 전원이 「재료 부족, 파편 1·2개」입니다. 기준 기록은 서리핵이 다 차면 설원 추격을 멈추므로 외생 공급이 3개에서 끝나기 때문입니다.
   - 연결 모드에서는 플레이어가 파편을 더 파밍합니다. G3는 94.5%·81.5%이고 간격은 23·52분입니다.
   - 그 대가로 설원 추격 시간 비중이 24.1%에서 31.7%·38.7%로 오릅니다. 용병 훈련·폐허 초소에서 들어오던 Hanner 유입은 줄어듭니다(기말 Hanner P50 40 → 38).
   - c5_s1은 초보·25분 515명(17.2%)이 평균 1.24개 모자라 기한을 놓치고, 집중도 상한 35%도 넘습니다. c4_s1은 모든 규칙을 통과합니다.
4. **기존 목표 영향은 없습니다.**
   - 모든 후보에서 G1·G2 달성률은 참조(T3 미도입)와 같습니다(최대 차이 0.0%p).
   - T3 숙련은 T2 숙련을 선행으로 요구하고, Hanner 8은 병목이 아니기 때문입니다.
5. **이월 잔고에 따라 합격 후보가 달라집니다.**
   - `--carryover rift_shard=1 hanner=30`(기존 유저가 파편 1개를 들고 시작한다고 가정, 300명 × 시드 1개)에서는 c4_s1도 G2 직후 즉시 완료되어 `G3_needs_play`에서 탈락합니다. 합격은 c5_s1로 바뀝니다([results/compare_t3_carryover.txt](results/compare_t3_carryover.txt)).
   - 신규 재화라도 사전 지급이나 이월이 있으면 비용을 한 단계 올려야 플레이 간격이 유지된다는 뜻입니다.
   - 이월 잔고는 기초 보유량입니다. 유입(`earned`)에 넣지 않으며, 기초 + 유입 − 지출 = 기말입니다(테스트로 확인).

### 별도 예시: T1 숙련 휘장 3 → 4 ([results/compare_t1.txt](results/compare_t1.txt))

| 코호트 | G1 기준(휘장 3) | G1 휘장 4: 고정 활동 | G1 휘장 4: 연결 | 초소 대장 시간 비중(연결) |
|---|---|---|---|---|
| 초보·25분 | 78.5% | 0.0% | 39.4% | 24.8% → 33.1% |
| 초보·50분 | 86.3% | 0.0% | 53.7% | 24.6% → 32.7% |
| 숙련·25분 | 99.5% | 0.0% | 91.4% | 18.7% → 25.1% |
| 숙련·50분 | 99.7% | 0.0% | 96.6% | 18.8% → 25.1% |

- 고정 활동 모드에서 0%인 이유는 기준 기록이 휘장 3개를 모으면 초소 대장을 그만두기 때문입니다.
- 연결 모드에서는 대장을 한 번 더 깨러 가지만, 초보는 기한 안에 못 마칩니다(재료 부족 1,818명/3,000명).
- 허용 기준 `G1_novice_floor`(초보 ≥ 75%)와 `captain_share`(≤ 30%)에서 탈락하고, 기준(휘장 3)만 합격합니다.
- 비용 +1이 G2에도 번집니다. 초보·25분 G2는 84.1%에서 69.4%로 떨어집니다.

### 허용 기준 (`acceptance`)

허용 기준 파일은 명세와 분리돼 있고, 같은 비교에 `--acceptance`로 다른 기준을 댈 수 있습니다. 합격 조합이 없어도 정상 결과입니다.

- 규칙 항목: `metric`, `min`/`max`, `cohorts`(전체 또는 목록), `goal`, 그리고 `content`, `currency`, `from`/`to`, `among_achieved` 중 필요한 것.
- 지표: `achievement_rate`, `achievement_delta_vs_baseline`, `achievement_delta_vs_reference`, `time_share`, `top_time_share`, `end_balance_p50`/`p90`, `shortage_rate`, `inflow_mean`, `mismatch_slots`, `goal_gap_p50`.
- 출력에는 규칙과 이유, 합격 후보, 후보별 탈락 규칙과 해당 코호트 값이 나옵니다.

**판정 규칙.** 후보마다 `verdict`를 셋 중 하나로 냅니다.

| 판정 | 조건 |
|---|---|
| 합격 `pass` | 허용 기준이 요구하는 모드(`modes`) × 코호트(규칙의 `cohorts`, `all`은 명세의 코호트 목록) × 규칙을 **모두** 평가했고, 모든 값의 가능한 범위가 기준 안 |
| 탈락 `fail` | 어떤 검사든 가능한 범위 전체가 기준 밖. 다른 검사가 누락돼도 탈락은 확정 |
| 판정 유보 `hold` | 탈락은 없지만 다음 중 하나: 모드·코호트 미실행(검사 누락), 측정 불가(예: 둘 다 달성한 표본이 없어 간격을 잴 수 없음), 관측 중단 때문에 범위가 기준을 가로지름. **검사 0건은 언제나 유보** |

- **관측 중단과 달성률:** 달성률은 확인된 달성 비율(하한)부터 관측 중단 표본이 모두 달성했다고 칠 때의 비율(상한)까지의 범위로 평가합니다. 달성률 표에도 관측 중단이 있으면 `하한~상한`으로 표시합니다. 달성률 차이 지표도 두 범위의 차로 계산합니다.
- **보스 클리어율:** 허용 기준 지표에 없습니다(테스트로 확인).
- **입력 오류:** 허용 기준이 없는 목표·코호트·모드·콘텐츠·재화를 참조하거나, 지표에 필요한 항목이 빠졌거나, 규칙이 0개면 실행 전에 종료 코드 2로 거절합니다.
- **누락 표시:** 출력 맨 위에 「허용 기준 판정 요약」을, 맨 아래에 후보별 `[검사 평가/요구 건]`과 「못 한 검사: 모드 linked 미실행 → 규칙 목록」을 표시합니다.

재현 사례(허용 기준은 linked를 요구하는데 fixed_activity·초보·25분만 실행)의 결과는 [results/compare_t3_incomplete.txt](results/compare_t3_incomplete.txt)에 있습니다. 이전에는 여섯 후보 모두 「합격」이었지만, 이제는 「합격: 없음 · 판정 유보: 6후보, 검사 0/18건」입니다.

```bash
python3 -m growthsim growth compare packs/compare/t3_cost_supply.json --runs 3 --seeds 20261208 --cohorts novice_25 --modes fixed_activity
```

### 재화별 장부

후보·코호트마다 재화 하나씩 다음을 출력합니다. 서로 다른 재화는 합산하지 않습니다.

- 기초(이월) 잔고.
- 유입·지출·기말의 평균과 P10/P50/P90.
- 목표·기한별 확정 부족 인원과 부족량 분포(평균, P50/P90).
  - 목표마다 그 기한 시점의 잔액으로 계산합니다. 분 기한은 그 분까지, 회차 기한은 그 회차 끝까지의 잔액입니다. 비교 대상은 첫 미완료 투자의 비용입니다.
  - 서로 다른 기한의 부족량은 더하지 않습니다.
  - 관측이 기한 전에 끝난 표본은 확정 부족에서 빼고 「미확정」 인원으로 따로 셉니다.
  - 전체 요약은 「고유 부족 인원」, 즉 어느 기한에서든 한 번이라도 부족했던 인원입니다.
- 지급처(규칙·수령 ID)별, 사용처(투자 ID)별 1인 평균.

### 지급 정책표 (`growth table`)

재화마다 지급 규칙·수령 한 줄씩 출력합니다. 열은 담당 티어·용도(목표의 필수 투자 체인에서 계산), 지급처, 구분(최초 / 반복 / 반복(순서별) / 조건부 1회 / 수령(계정 1회)), 조건(성공 + 해금 + 이후 조건), 회당 수량(순서별은 `2·1·0, 이후 1`), 보상안, 사용처와 비용, 기준 대비 변경입니다.

- **기준 대비 변경:** 같은 지급 규칙·수령 ID끼리 필드별로 `이전→이후`를 표시합니다. 기준은 `--base-pack`·`--base-overlay`·`--base-set`으로 지정합니다.
  - 필드: 지급처, 구분, 성공 횟수(예: C안 `성공 횟수 2회→4회`), 조건, 수량, 보상안(예: `보상안 A,C→A,B,C`).
  - 추가·삭제: 신규 지급, 신규 수령, 지급 삭제(이전: …), 수령 삭제(이전: …), 신규 재화·아이템, 사용처 투자 a→b.
- **아이템 행:** 설계도 같은 아이템도 행으로 나옵니다(회당 수량 `1개(계정 보유)`, 사용처는 그 아이템을 선행 조건으로 쓰는 투자).
- **삭제 입력:** 팩 오버레이와 `--set`은 JSON Merge Patch로 병합하므로, 값 `null`은 그 키를 삭제합니다. 예: `--set 'claims.C/escort_supply=null'`은 일회 수령을 삭제합니다.
- **CSV와 Markdown:** 같은 행·같은 열이고, Markdown은 `|`만 이스케이프합니다(테스트로 확인).
- **지급처 없음:** 지급처가 없는 재화는 「지급처 없음」 행으로 남깁니다.
- **미지원 열:** 귀속·상한·리셋은 현재 엔진이 모델링하지 않으므로 「미지원」으로 표시합니다.

예시: [results/policy_table_t3_c4_s1.md](results/policy_table_t3_c4_s1.md) (.csv), [results/policy_table_t3_c5_s2_vs_c3_s1.md](results/policy_table_t3_c5_s2_vs_c3_s1.md), [results/policy_table_t1_emblem4.md](results/policy_table_t1_emblem4.md), [results/policy_table_c4count_noclaim.md](results/policy_table_c4count_noclaim.md) (.csv, C안 호위 성공 2→4회 + 일회 수령 삭제).

```bash
python3 -m growthsim growth table --set reward_rules.R/supply_escort/emblem_bonus_C.at_count=4 \
  --set claims.C/escort_supply=null --base-pack packs/frontier_v1.json --format csv --out results/policy_table_c4count_noclaim.csv
```

### dc9ac00 대비 변경과 결과 스키마

같은 입력으로 T3 6안, T1 2안, 이월 예시, 정책표를 다시 실행했습니다.

- **수치:** 성장 달성률, 사유별 상태, 재화 장부(기초·유입·지출·기말·지급처·사용처), 집중도, 간격, 불일치 슬롯이 모두 dc9ac00과 같습니다.
- **판정:** 모든 모드·코호트를 실행한 대표 비교의 판정은 그대로입니다.
  - T3: 합격 c4_s1, 18/18건 평가.
  - T1: 합격 휘장 3, 6/6건 평가.
  - 이월 예시: 합격 c5_s1.
  - 수치와 판정이 바뀌지 않은 이유: 대표 실행에는 관측 중단이 없고, 기본·T3·T1 팩에는 조건부 아이템이 없습니다. 또 이 실행들에서는 한 표본이 두 기한 이상에서 같은 재화가 부족한 경우가 없어, 기한별 부족 인원이 이전 값과 같습니다.
- **정책표:** 바뀐 것은 세 가지입니다.
  - 아이템(설계도) 행이 추가됐습니다.
  - C안 성공 횟수가 「구분」 열에서 「조건」 열로 옮겨 갔습니다.
  - 변경 문구가 필드별 `이전→이후`로 바뀌었습니다.
- **결과 JSON 스키마 변경(`growth compare --json`, 하위 호환 아님):**

| 위치 | 이전(dc9ac00) | 이후 |
|---|---|---|
| `results.*.*.currency_stats.<재화>` | `short_count`, `short_rate`, `short_amount`(여러 기한 부족량의 **합**), `short_by_goal`(목표별 인원 수) | `short_unique_count`, `short_unique_rate`(고유 부족 인원), `short_by_goal.<목표>` = `{deadline, count, rate, amount{mean,p10,p50,p90}, censored_unconfirmed}`. `short_amount`는 삭제 |
| `acceptance.candidates.<후보>` | `pass`, `fails`, `checks` | `verdict`(pass/fail/hold), `pass`(= verdict가 pass), `fails`, `holds`, `missing`, `checks[].range`(하한·상한)·`state`(ok/fail/straddle/unmeasurable), `evaluated`, `required` |
| `acceptance` | `passed` | `passed`, `held`, `complete`, `run_modes`, `run_cohorts` |
| 성장 실행 요약 `goals.<목표>` | 관측 중단 표본에도 `short_by` | 관측 중단 표본은 `short_by_unconfirmed`(확정 부족 아님) |

`acceptance.candidates.*.pass`만 읽던 곳은 그대로 동작하지만, 이제 판정 유보도 `false`입니다. 유보와 탈락을 구분하려면 `verdict`를 읽으세요. `shortage_rate` 지표는 `goal`을 주면 그 목표 기한의 확정 부족 비율, 없으면 고유 부족 비율입니다.

## 디파잉 페이트 스타일 캠페인: 액션·수평 성장·다회차 (`vdf_campaign`, 기본)

`docs/16-simulated-game-definition.md`와 `docs/17-vdf-action-and-cycle-growth.md`가 저장소에 없어서 요청 사양대로 만들었습니다. **새 팩과 웹 UI 기본 화면은 이 디파잉 페이트 스타일 캠페인만 씁니다.** 마영전 비교 팩(`vindictus_mmo`)과 이전 팩·결과(`vdf_solo`, `frontier_v1`, `results/compare_t1·t3`, `results/styles_*`)는 이전 결과 재현용으로 그대로 두었고, 웹에서는 `[이전 결과 재현용]`으로 표시됩니다.

> **가상 데이터.** 액터 12명의 이름·대표 행동, 액션, 이정표, 다회차(NG+) 규칙과 모든 수치는 가상이며 **원작 공식 사양이 아닙니다.** 팩 `provenance`에 공식 확인 구조 규칙(수치 아님)·요청 사양·가상 수치를 나눠 적었습니다. 실시간 전투(프레임·히트박스·적 AI)는 범위 밖입니다.

### 실행

```bash
python3 tools/gen_vdf_campaign.py                                   # 팩 재생성(packs/vdf_campaign.json)
python3 -m growthsim growth validate --pack packs/vdf_campaign.json # 스키마·주 진행 조건·도달성 검증
python3 -m growthsim growth run --pack packs/vdf_campaign.json --cohort novice_50 --seed 1   # 한 명: 세션·회차·이정표·액션 요약
python3 -m growthsim growth compare packs/compare/vdf_campaign_options.json --workers 4 --json results/campaign_vdf.json > results/campaign_vdf.txt
python3 -m unittest tests.test_campaign -v                          # 캠페인 검증 테스트 18개
python3 -m growthsim serve --port 8765                              # 웹: 첫 화면이 캠페인 대표 결과
```

### 구조 (`growth-pack/3`)

`growth-pack/3`을 선언한 팩에서만 `CampaignSim`(`growthsim/campaign.py`)이 켜집니다. `growth-pack/1·2` 팩과 기존 CLI·결과 형식은 바뀌지 않습니다(전체 회귀 테스트 통과). 엔진은 액터 수·이정표 수·최대 회차를 하드코딩하지 않고 팩에서 읽습니다(테스트 `NotHardcoded`: 액터 5명·이정표 11개·최대 3회차 팩도 실행).

| 축 | 팩 키 | 내용 |
|---|---|---|
| 액터 | `actors` | 원형(`archetype`: 그룹·대표 행동)과 성장 상태를 분리. 계정 해금 권한(`actor_unlocks`)은 액터별 습득·노드·장비·로드아웃과 따로 저장. 시작 선택: 엄호검·섬격검·중격병 / 탐색·동료·보급: 장창가·쌍날객·결계술사 / 제작·상위 도전: 표식 사수·제압가·맥동술사·박자검 / 반복·선택 도전: 진지병·메아리검(장기 도전 「망각의 회랑」 또는 2회차 지역 복귀로 해금) |
| 액션 | `actions`, `builds`, `party` | 액터마다 대표 액션 1, 액티브 4(초기 1·해금 3), 대표 액션 변형 2. 액티브 2개 장착, 변형은 하나만. 액션 = 발동 기회(`trigger`) → 선행 조건(`requires`: 같은 기회에서 앞 액션이 낸 태그) → 자원·재사용 대기 → 효과 → 실패·취소(`cancelable`, 콘텐츠 `interrupt`) |
| 액션 기록 | (결과) | 미습득 · 미장착 · 기회 없음 · 기회 있었지만 미사용(선행 조건·점유·대기·자원) · 실제 사용(성공·실패·취소)을 따로 셉니다. 발동 기회는 `seed·표본·시도 번호`로 정해 액션 구성과 무관하고, 활동 기록에 함께 저장됩니다. 액션 습득·장착은 코호트 조작 숙련(`profiles.*.timing`)과 콘텐츠 성공률을 바꾸지 않습니다 |
| 성장 축 | `investments` | 장비 성장(T1·T2 무기·숙련·정련, 스탯 장비)은 같은 액션의 성능만, 액션 성장(`teaches`: 액티브·변형 습득)은 새 방어·회피·반격·연계·자원 행동을, 수평 성장(액터·동료·빌드·탐색·보급·도전 경로)은 선택지를 넓힙니다 |
| 이정표 | `milestones`, `regions` | P00 출발 → P01 첫 훈련 → P02 탐색·야영지 → P03 동료 배정 → P04 지역 보급 → P05 첫 제작 → P06 액션 변형 → P07 상위 장비 → P08 심화 액티브 → P09 결전 이후 반복 → P10 선택·장기 도전 → P11 회차 전환. 네 구역(입문·지역 제작·상위 장비·반복 엔드게임)은 지역·화면 분류이고, 해금·판정은 이정표로 합니다 |
| 주 진행 검증 | (검증) | 스토리 해금·이정표·회차 완료 조건에 `invested`·`gear`·`learned`·`equipped_action`·`learned_count`·`actor_unlocked`·`companion_assigned` 같은 성장 조건을 쓰면 팩 검증이 거절합니다. 수평 성장 완성이나 특정 액터 육성은 주 진행 조건이 아닙니다 |
| 회차 | `campaign` | 캠페인 회차는 플레이 세션·배치 표본과 다릅니다(텍스트 로그에서 「세션」과 「N회차」로 구분). 완료 자격(P11) 뒤 `start_next_cycle()`로 명시적으로 시작합니다. 계정 여정·액터·습득·노드·설계도·장비·재고는 유지, 그 회차 스토리(`cycle_reset`)와 회차 한정 보상 자격만 초기화. 계정 최초 보상은 다시 주지 않고, 회차 보상(`cycle_first_success`, 수령 `limit: "cycle"`)은 계정 + 회차 ID마다 한 번. 재고 상한(`inventory_cap`)과 회차 전환 환전(`exchange`)은 별도 비교 옵션(기본 끔) |
| 회차 정책 | `policies.actor_plans`, `defaults` | 1회차 엄호검(동료 장창가): 성장 축 개방·완주 / 2회차 표식 사수 조작(동료 엄호검): 다른 액터의 첫 실용 빌드 / 3회차 엄호검 + 동료 표식 사수: 같은 장비에서 액션·동료 조합 / 4회차 이후: 선택 도전·재화 누적. 5회차도 같은 규칙·데이터. 다음 회차는 완료 자격 + (이번 회차 목표 달성 또는 자격 충족 후 240분 체류) 때 시작(가상 정책). 평가 액터는 엄호검으로 고정(조작을 바꿔도 유지) |
| 목표 | `goals` | `cycle`(그 회차 시작 기준 `cycle_minutes` 기한)과 `actor`(평가 액터)를 갖는 회차 목표. 그 회차에 진입하지 못한 표본은 `cycle_not_entered`로 따로 셉니다 |

조작/동료: 같은 액터를 조작자와 동료로 동시에 둘 수 없고(`switch_character`·`assign_companion`이 거절), 전환은 상태를 복제하지 않습니다. 동료는 장비 공격·생존 합의 `party.companion_weight`(0.5)만큼 성공률 보정에 더하고, 동료 쪽 발동 기회(`ally_incoming`·`ally_opening`)에서 자기 액션을 씁니다.

### 결과 지표(성장 달성률은 보스 클리어율로 대신하지 않음)

- **기한 내 성장 달성률**: 전체 시작 코호트 기준과 **그 회차 실제 진입자 기준**을 따로 냅니다(`achievement_rate`, `achievement_rate_entrants`, `entrants`).
- **회차**: 회차별 진입률(전체 시작자 대비), 완료 자격률(진입자 대비), 다음 회차 실제 진입 인원.
- **이정표**: 회차별 도달률(전체/진입자)과 회차 시작 기준 P50·P90.
- **액터·빌드 / 수평 경로**: 해금률·조작/동료 사용률·습득 수, 회차별 조작·동료·빌드 분포, 선택·복귀 콘텐츠 클리어율, 인장 획득.
- **액션 사용**: 회차·역할·액터별 1인 평균 기회·사용·성공과 표본별 상태 분포.
- **재화 장부**: 회차별 진입자 평균 유입·지출·회차 말 잔액, 재고 상한 초과분, 환전량.
- 웹 「결과 비교」에서 이정표·액터·회차·재화 필터로 같은 결과를 봅니다.

### 대표 결과 (커밋 4b8c9ac, `results/campaign_vdf.json`·`.txt`, 후보·코호트별 1000명 × 시드 3개 = 3000명)

모든 수치는 가상 팩에서 나온 검토용 값입니다. 관측은 40세션까지입니다(25분 코호트 1000분, 50분 코호트 2000분). 그 전에 5회차를 완주하면 거기서 멈춥니다.

**회차 진입과 회차 목표 (기본 후보, 경로 선택 허용)** — 진입률은 전체 시작자 기준, 괄호 안은 그 회차 실제 진입자 기준 달성률입니다.

| 코호트 | 2회차 진입 | 3회차 진입 | 4회차 진입 | 5회차 진입 | C1A 1회차 완주(420분) | C2 표식 사수 실용 빌드 | C4 4회차 선택 도전 | C5 5회차 완주 |
|---|---|---|---|---|---|---|---|---|
| 초보·25분 | 100% | 98.0% | 41.5% | 0.1% | 22.2% | 66.7% | 0.1% (진입자 0.2%, 1,244명) | 0.0% (진입자 2명) |
| 숙련·25분 | 100% | 100% | 99.6% | 27.5% | 89.6% | 98.7% | 27.5% (진입자 27.6%) | 0.0% (진입자 825명, 모두 관측 중단) |
| 초보·50분 | 100% | 100% | 100% | 100% | 33.6% | 83.7% | 99.9% | 99.9% |
| 숙련·50분 | 100% | 100% | 100% | 100% | 96.2% | 99.7% | 100% | 100% |

- 25분 코호트에서는 「회차를 시작한 인원」과 「다음 회차에 실제 진입한 인원」이 크게 다릅니다. 초보·25분은 3회차 진입자의 42.3%만 3회차 완료 자격을 얻고, 4회차에 진입한 사람은 41.5%입니다. 회차 목표의 진입자 기준 달성률과 전체 시작자 기준 달성률을 따로 보는 이유입니다. 미달 내역을 보면 C4·C5의 미진입은 `cycle_not_entered`, 진입 후 관측이 끝난 경우는 관측 중단입니다.
- C3(3회차 액티브 4·변형 2·T2 숙련)은 3회차 진입자 기준 100%입니다. 기본 정책(`balanced`)으로는 1~2회차 안에 대부분 갖춰집니다. 3회차 차이는 목표보다 아래 액션 기록에서 드러납니다.
- G0(누적 150분 T1 숙련): 초보 80.5~83.1%, 숙련 99.8~99.9%.

**같은 장비·같은 발동 기회에서 액션 구성만 바꿈 (동일 활동 유지, 3회차 엄호검 조작, 1인 평균 사용(성공))**

| 코호트 | 기본(반격 변형): 가드 / 반격 / 보호 | 보호 변형: 가드 / 반격 / 보호 | 효과 |
|---|---|---|---|
| 초보·25분 | 53.4(29.4) / 29.4(16.2) / 0 | 53.4(29.4) / 0 / 29.4(16.2) | 반격타 15.6 ↔ 엄호 후속 15.7 |
| 숙련·25분 | 52.3(41.8) / 41.6(33.3) / 0 | 52.3(41.8) / 0 / 41.8(33.5) | 33.3 ↔ 33.5 |
| 초보·50분 | 56.4(31.0) / 31.0(17.0) / 0 | 56.4(31.0) / 0 / 31.0(17.1) | 17.0 ↔ 17.1 |
| 숙련·50분 | 44.1(35.3) / 35.2(28.2) / 0 | 44.1(35.3) / 0 / 35.3(28.3) | 28.2 ↔ 28.3 |

- 가드(대표 액션)의 기회·사용·성공은 두 후보가 같고, 반격·보호 사용 횟수는 가드 성공 횟수를 넘지 않습니다. 반격은 가드 성공 뒤에만 나오고, 보호 변형을 고르면 그 자리에 후속 방어 행동이 기록됩니다. 반격 쪽이 조금 적은 것은 반격에만 있는 자세 자원 비용 때문입니다.
- 동료 교체 후보(3회차부터 쌍날객): 조작 액션 기록은 기본과 같고, 동료 역할 기록만 표식 사수에서 쌍날객으로 바뀝니다.
- 액션 구성은 성공률·보상·투자를 바꾸지 않으므로, 동일 활동 유지 모드에서는 성장 달성률과 재화 장부가 세 후보 모두 같습니다. 경로 선택 허용 모드에서는 동료 교체 후보만 차이가 작게 납니다(초보·50분 C4 99.9% → 99.1%). 동료의 장비 기여가 달라져 성공률이 바뀌기 때문입니다.

**재화 장부: 재고 상한과 환전 (초보·50분, 회차 말 진입자 평균)**

| 후보 | Hanner 1→5회차 말 | 전용 재료 1→5회차 말 | 상한 초과로 버림 / 환전 |
|---|---|---|---|
| 기본 | 87.3 → 122.3 → 149.4 → 191.7 → 220.9 | 6.8 → 14.6 → 20.1 → 26.3 → 36.4 | - |
| 재고 상한 | 60.0 → 52.8 → 59.8 → 60.0 → 60.0 | 6.8 → … → 30.0 | 회차마다 Hanner 26~36 버림, 5회차 전용 재료 5.9 |
| 환전 | 87.3 → 53.3 → 52.7 → 60.7 → 59.5 | 6.8 → 21.5 → 29.8 → 39.4 → 52.6 | 2회차 전환 6.9, 이후 회차마다 2.8~3.4개 |

- 이 가상 수치에서는 Hanner가 쌓이기만 해서, 재고 상한과 환전 모두 성장 달성률을 바꾸지 않았습니다. 바뀌는 것은 4회차 이후 재화 누적뿐입니다.

### 검증

- `tests/test_campaign.py`(18개):
  - 팩 형태: 액터 12명, 액터마다 대표 1·액티브 4·변형 2, 초기 액션 2개.
  - 주 진행 검증: 스토리·이정표·회차 완료·액터 해금에 성장 조건을 쓰면 거절.
  - 반격 대 보호 변형: 같은 장비·같은 기회에서 반격은 가드 성공 뒤에만 나옵니다. 보호 변형은 반격 대신 후속 방어로 기록되고, 성장 판정은 바뀌지 않습니다.
  - 습득해도 성공률은 오르지 않습니다.
  - 발동 기회가 없는 기존 로그는 해금·장착·장부까지만 평가합니다(액션 기록 없음, 평가 안 함으로 집계).
  - 1→2→3→4→5회차 전환: 습득·투자·장비·재고·설계도·액터 해금 유지. 계정 최초 보상은 재지급하지 않고, 회차 보상은 같은 회차에서 반복 클리어해도 한 번만. 회차 보급 상자는 5회. 6회차 시작과 완료 자격 전 시작은 거절.
  - 자동 실행과 동일 활동 재생의 회차 전환·액션 기록이 일치합니다.
  - 재고 상한과 환전은 별도 옵션입니다.
  - 진입자 집계.
  - 조작/동료 배타와 상태 비복제(평가 액터 유지), 장착 규칙(2개, 중복, 변형 하나, 남의 액션, 미습득).
  - 메아리검 해금 경로.
  - 하드코딩 없음: 액터 5명·이정표 11개·최대 3회차 팩.
  - 비교 보고서 섹션, 웹 기본 연구가 캠페인이고 이전 연구는 재현용으로 남음.
- 전체 회귀: `python3 -m unittest discover -s tests` 203개 통과. 기존 엔진·`frontier_v1`·`vdf_solo`·`vindictus_mmo`·T1/T3 비교·웹 테스트를 포함합니다.
- 대량 표본 메모리: 첫 대표 실행이 메모리 부족으로 중단됐습니다. 그래서 활동 기록에는 발동 기회 대신 재생성 참조(시드·표본·시도 번호)를 저장하고, 비교 실행을 후보 × 코호트 셀마다 집계하도록 바꿨습니다. T1 비교로 결과가 이전 방식과 같음을 확인했습니다.
- 웹: Playwright로 캠페인 결과의 모든 탭(성장 달성률·이정표·회차·액터·빌드·액션 사용·수평 경로·재화 장부)과 설계·새 비교·실행 기록·두 스타일 화면을 열었고, 콘솔 오류는 없었습니다.

### 남은 가정

- 액터·액션·수치·이정표·회차 규칙은 모두 가상입니다. 동료 성공률 기여(장비 합 × 0.5), 회차 전환 체류 240분, 스토리 우선 문턱(성공률 0.35), 투자 우선순위(`balanced`), 관측 40세션도 가상 정책입니다.
- 액션의 피해량·효과는 전투 결과(성공률)에 영향을 주지 않습니다. 성공 여부는 콘텐츠 성공률로 따로 정하고, 액션은 「같은 기회에서 무엇을 했는가」만 기록합니다. 실시간 전투는 범위 밖입니다.
- 회차 목표 C3은 기본 정책에서 거의 항상 진입 시점에 충족됩니다. 3회차 비교는 액션 기록으로 봐야 합니다.
- 경로 선택 허용 모드의 액터 배치는 회차별 계획(`actor_plans`)을 따릅니다. 플레이어가 액터를 자유롭게 고르는 선택 모델은 없습니다.

## 두 성장 스타일: 디파잉 페이트 기본 팩(`vdf_solo`)과 마영전 비교 팩(`vindictus_mmo`)

`docs/14-two-style-implementation-spec.md`가 저장소에 없어서, 요청 사양의 수치를 그대로 쓰고 나머지는 가상 수치로 채웠습니다. 1차의 「입문 → 지역 제작 → 상위 장비 → 반복 엔드게임」 팩도 없어서 두 팩 모두 그 네 단계로 새로 만들었습니다. 기존 `frontier_v1`(`growth-pack/1`), CLI, 저장 결과(`results/compare_t1·t3`, 배치 결과)는 그대로이며, 새 기능은 `growth-pack/2`를 선언한 팩에서만 켜집니다.

**모든 수치는 검토용 가상 데이터입니다. 원작 수치가 아닙니다.** 팩마다 `provenance`에 세 가지를 나눠 적었습니다. 웹 UI의 「팩 … — 공식 확인 규칙과 가상 수치」 상자에도 같은 내용이 나옵니다. 목표·장비에도 각각 `basis`가 붙어 있습니다.

| 표시 | 뜻 | 예 |
|---|---|---|
| `official_rule` | 공식 자료(`docs/01`)로 확인한 **구조 규칙**. 수치는 아님 | 여정 레벨 계정 공유, 설계도는 보스 또는 특수 임무, 동료 전환 시 진행 유지, 마영전 지원 장비 |
| `requested_spec` | 이번 요청 사양으로 정한 구조·수치 | T1 광석 7·Hanner 5, 숙련 휘장 3·Hanner 2 → 무기 +2, T2 교체 후 +4, 크레딧 3·6·10, 출정 레벨 AND 스토리 |
| `virtual` | 가상 수치·가정 | 보상량, 소요 시간, 성공률, 레벨 곡선, 기한, 확률·상한 수치, 스탯 장비 비용 |

### 실행

```bash
# 팩 검증(공급 도달성 포함)
python3 -m growthsim growth validate --pack packs/vdf_solo.json
python3 -m growthsim growth validate --pack packs/vindictus_mmo.json

# 한 명 진행 로그(해금·장착·레벨·수령·투자 기록)
python3 -m growthsim growth run --pack packs/vdf_solo.json --cohort novice_25 --seed 1

# 대표 배치: 같은 목표·코호트·기한으로 고정 활동 재생과 경로 선택 허용(연결)을 모두 실행
python3 -m growthsim growth compare packs/compare/vdf_solo_options.json --workers 4 --json results/styles_vdf.json
python3 -m growthsim growth compare packs/compare/vindictus_mmo_options.json --workers 4 --json results/styles_mmo.json

# 두 스타일 직접 비교(정의가 같은 목표만)
python3 -m growthsim growth styles results/styles_vdf.json results/styles_mmo.json --json results/styles_compare.json
# 옵션 후보끼리: --candidate-a / --candidate-b
python3 -m growthsim growth styles results/styles_vdf.json results/styles_mmo.json --candidate-b chance_pity_core
```

웹 UI(`python3 -m growthsim serve`)에서는 다음을 볼 수 있습니다.

- **팩 선택:** 「결과 비교」·「성장 설계」·「새 비교」의 비교 기준 목록에 `디파잉 페이트 기본 팩`과 `마영전 비교 팩`이 추가됐습니다.
- **해금이 막힌 이유:** 후보 행을 누르면 상세 카드에 「해금이 막힌 이유(기한 시점 미충족 조건)」가 인원과 함께 나옵니다(예: `레벨 6`, `특수 임무 클리어`). 같은 카드에 단계 기록(첫 해금 → 첫 투자 가능 → 실제 투자 → 달성의 P50과 도달 비율)과 장착·강화·상한 기록이 나옵니다.
- **재화 장부:** 「재화 장부」 탭에서 재화별 기초·유입·지출·기말, 지급처·사용처, 기한별 부족 원인을 봅니다.
- **두 스타일 비교:** 상단 「두 스타일 비교」가 `results/styles_compare.json`을 보여 줍니다.
- 설계 화면에는 OR 조건, 레벨·장비·아이템 레벨 조건, 장비 생성·소모, 확률 강화, 캐릭터·주기 수령, 옵션 체크박스가 표시됩니다.

### `growth-pack/2`에 추가한 것

| 키 | 내용 |
|---|---|
| `levels` | 누적 재화(XP) → 레벨 문턱. 조건 `{"type":"level","min":n}` |
| `characters` | 첫 캐릭터가 목표 판정 대상(주 캐릭터). `share_group`은 주간 상한·선택 수령을 나눠 쓰는 묶음 |
| `slots`, `gear` | 부위와 장비(`tier`·`ilvl`·기본 효과). 부위마다 가장 센 장비를 **교체 장착**(효과를 더하지 않음). 투자의 `makes_gear`·`consumes_gear`, 효과의 `gear`(그 장비에 붙는 보너스). 조건 `gear`·`item_level` |
| 조건 `any` | OR. 조건 목록 자체는 AND |
| 규칙·수령 `limit` | 규칙: `{"period":"day|week","count","scope":"account|character|share_group"}`. 수령: `account_once`(기본)·`character_once`·`period` |
| 수령 `gear`·`choose` | 장비 지급, 선택 수령(그 시점 가장 부족한 재화를 메우는 묶음) |
| 투자 `chance` | `rate`·`pity_step`(실패마다 확률 증가)·`boost`(코어 1개 소모 시 확률 증가). 실패해도 비용은 소모 |
| `option` | 규칙·수령에 붙이면 그 옵션이 켜졌을 때만 존재. `policies.defaults.options`가 기본값(모두 끔), 비교 명세 후보의 `settings.options`로 켬 |
| 목표 `compare_key`, 대상 `gear_tier` | 두 스타일에서 같은 뜻의 목표에 같은 키. `{"type":"gear_tier","slot","min"}`은 장착 장비 단계 |
| `observation.min_minutes` | 마지막 기한 뒤에도 관측을 이어 갈 시점(최종전 이후 장기 성장·재화 흐름) |
| `policies.character_schedule` | 회차별 조작 캐릭터 전환(동료 전환 실험) |

각 표본은 단계를 따로 기록합니다: 콘텐츠 해금 시각, 설계도·재료 획득 시각, 투자 가능(선행 충족 + 비용 보유) 시각, 실제 투자 시각, 장비 첫 획득·첫 장착 시각, 레벨 도달 시각, 목표 달성 시각입니다. 투자는 모두 주 캐릭터 기준이고, 계정 범위 투자는 누가 하든 기록합니다.

### `vdf_solo`의 구조

```
입문(intro) → 지역 필드 → 광석 정찰 / 지역 보스 / 특수 임무(지역 필드 AND 레벨 3)
  설계도 bp_t1 = 지역 보스 첫 성공 OR 특수 임무 첫 성공 (계정 1회)
  서리 추격 해금 = 지역 보스 OR 특수 임무 클리어
  서리 결전(서리 추격 AND 레벨 6) → 설계도 bp_t2 → 심연 시련(반복 엔드게임)
```

- 여정 레벨·공용 노드·설계도·재화·클리어는 계정 공유입니다. 전용 노드·액티브·무기 제작·숙련·스탯 장비는 캐릭터별입니다(리시타 = 주 캐릭터, 델리아 = 동료).
- 첫 액티브는 입문 클리어 시 비용 없이 받습니다. 나머지 셋은 선행 노드 + AP + 전용 재료(`char_mat`)가 듭니다.
- T1 제작(광석 7·Hanner 5): 장착하지만 공격 0. T1 숙련(휘장 3·Hanner 2): 그 무기에 +2.
- T2 제작(T1 숙련 AND 설계도, 광석 5·Hanner 5)만으로는 공격 0이라 T1(+2)을 계속 씁니다. T2 숙련(서리핵 3·Hanner 3) 뒤 T2(+4)로 **교체**합니다. 합계는 4이고 6이 아닙니다.
- 보급 크레딧 누적 3·6·10에서 단계별 보상을 한 번씩 받습니다. 레벨 2~10 도달마다 AP 1을 받습니다.
- 스탯 장비 I·II는 광석·Hanner·심연 재화를 써서 무기와 공용 재화를 두고 경쟁합니다. 최종전 뒤 반복 엔드게임 재화는 T2 정련 1~3과 스탯 장비 II로 흘러갑니다. 관측은 누적 420분까지입니다.
- 일일·주간 제한은 기본 팩에서 끔입니다(`options.limits=false`). 켜면 특수 임무는 주 3회, 심연 시련은 일 1회만 보상합니다(가상).

### `vindictus_mmo`의 구조

```
프롤로그 → 지원 장비 수령(캐릭터마다 1회: 보급 무기·방어구·반지)
스토리 2 → NPC 퀘스트 → 숙련 시험(NPC 퀘스트 AND 레벨 4)
레이드 1(레벨 5 AND 스토리 2) → 스토리 3 → 레이드 2(레벨 8 AND 스토리 3)
무기: 보급(ilvl 10, +2) → 제작(NPC 퀘스트 AND 숙련 시험 AND 보급 무기 보유, 보급 무기 소모, +4)
      → 확정 승급(제작 무기 소모, +6) → 공격 연마 1~3 → 상위 공격 연마 1~2(공격 연마 3 = MAX 이후)
방어구: 방어 연마 1~3(부위·능력치가 달라 공격 연마와 독립)
반지: 제작(ilvl 20) → 액세서리 강화 1~3(대상 장착 액세서리 ilvl ≥ 20 검사)
```

- 옵션은 모두 따로 켭니다: `limits`(레이드 1 주 6회·레이드 2 주 5회, 장비 공유 그룹), `chance`(무기·액세서리 강화 확률), `pity`(실패마다 +10%p), `core_boost`(코어 1개 = +25%p), `weekly_choice`(주 1회 선택 수령, 공유 그룹).
- 주간 상한과 주간 선택 수령은 `share_group` 단위로 셉니다. 같은 주에 보조 캐릭터로 바꿔도 다시 받지 못합니다. 지원 장비는 캐릭터마다 한 번입니다.

### 두 스타일 비교 규칙

- 직접 비교는 `compare_key`가 같고 목표 수치(장착 장비 단계)·기한·범위·모집단이 모두 같은 목표만 합니다: `craft_weapon_equipped`(제작 무기 장착, 100분)와 `upper_weapon_equipped`(상위 무기 장착, 200분). 필수 투자는 스타일마다 다르며 결과에 함께 표시합니다.
- 나머지 목표(무기 공격 +2/+4, 액티브 4종, 스탯 장비, 연마·액세서리)는 정의가 달라 「직접 비교하지 않는 목표」로 따로 나열합니다.
- 코호트의 회차 길이가 다르면 비교를 거절합니다. 보스 클리어율은 어느 판정에도 쓰지 않습니다.

### 대표 결과 (커밋 54f7ff1, 후보·코호트별 1000명 × 시드 3개 = 3000명, 경로 선택 허용 모드)

전체 출력: [results/styles_vdf.txt](results/styles_vdf.txt), [results/styles_mmo.txt](results/styles_mmo.txt), [results/styles_compare.txt](results/styles_compare.txt). 기준 후보는 각 팩 자신의 기록을 재생하므로 고정 활동과 연결 결과가 같습니다. 옵션 후보는 고정 활동에서 같은 활동 기록에 옵션만 바꾼 효과를 봅니다.

**두 스타일 직접 비교**(기한 안 달성률, P50 분 = 첫 해금/첫 투자 가능/실제 투자/달성)

| 공통 목표 | 코호트 | vdf_solo | vindictus_mmo | B−A |
|---|---|---|---|---|
| 제작 무기 장착(≤100분) | 초보·25분 | 100.0% (34/41/41/41) | 99.7% (45/59/59/59) | −0.3%p |
| 제작 무기 장착 | 숙련·50분 | 100.0% (24/31/31/31) | 100.0% (39/47/47/47) | 0.0%p |
| 상위 무기 장착(≤200분) | 초보·25분 | 46.6% (174/174/174/180) | 64.2% (85/173/173/173) | +17.5%p |
| 상위 무기 장착 | 숙련·25분 | 93.3% | 96.5% | +3.2%p |
| 상위 무기 장착 | 초보·50분 | 52.1% (169/169/169/180) | 87.2% (78/156/156/156) | +35.1%p |
| 상위 무기 장착 | 숙련·50분 | 97.7% | 100.0% | +2.3%p |

- vdf는 T2가 「서리 결전(레벨 6) 첫 성공 → 설계도」에 묶여 **해금 자체가 늦습니다**(P50 169~174분). 해금 뒤 투자까지는 바로 이어집니다. 초보 미달의 대부분은 기한 안에 결전을 못 깬 경우입니다(`선행 미해금`).
- 마영전 팩은 승급이 레이드 1(레벨 5)에서 일찍 열리지만(78~85분), **출정 재료 6개를 모으는 데** 90분 안팎이 걸립니다. 초보·25분의 X2 미달 사유 대부분은 재료 부족입니다.

**vdf_solo 옵션**(기준 대비 %p, 고정 활동)

- 일일·주간 제한(`limits`): 초보·50분 G4(스탯 장비 II, ≤360분) 87.0% → 79.7%(−7.3%p). 심연 시련 상한으로 막힌 성공은 1인 평균 2.6회(숙련·50분 5.1회)입니다. 다른 목표는 변화가 없습니다.
- 동료 전환(3회차 델리아 조작): 델리아가 공유 재화(광석·Hanner·전용 재료)로 자기 제작·액티브를 하므로 리시타의 G3(액티브 4종)이 초보·25분 53.5% → 15.0%, 숙련·50분 100% → 0%로 떨어집니다. 광석은 초보·50분에서 739명이 T2 기한 시점에 부족합니다. 리시타의 기존 성장은 그대로 남고 계정 보상의 중복 지급은 없습니다.

**vindictus_mmo 옵션**(연결 모드, 기준 대비 %p)

| 후보 | M2 액세서리 +3 (초보·25 / 숙련·50) | M3 상위 연마 2단계 (숙련·25 / 숙련·50) | 비고 |
|---|---|---|---|
| 기준(확정·상한 없음) | 55.6% / 99.9% | 65.0% / 92.1% | |
| 주간 상한 | 55.6% / 98.9% | 64.4% / 89.3% | 초보·50 M2 −13.1%p |
| 확률 강화 | 13.6% / 53.2% | 23.0% / 47.8% | 액세서리 +3 실패율 60% |
| + 실패 보정 | 14.7% / 61.3% | 27.0% / 54.6% | |
| + 코어 부스트 | 32.6% / 91.4% | 52.5% / 83.6% | 무기 1단계 실패 0% |
| 주간 상한 + 선택 수령 | 53.6% / 99.7% | 97.4% / 91.9% | X2 초보·25 +35.6%p, M1 +74.1%p |

- 확률 강화는 실패해도 비용을 쓰므로 같은 재료로 다음 단계까지 가지 못합니다. 실패 보정만으로는 회복이 작고(+1~8%p), 코어 부스트가 대부분을 되돌립니다.
- 주간 선택 수령은 그 시점 가장 부족한 재화(대개 출정 재료)를 메워 승급·연마를 크게 앞당깁니다. 같은 공유 그룹의 보조 캐릭터로 바꿔도 같은 주에 다시 받지 못합니다(`tests/test_styles.py`).

**재화 흐름**(연결, 1인 평균 유입/지출, 기말 P50, 확정 부족 비율): vdf 초보·25분은 전용 재료 9.0/9.0/0/46%, 심연 조각 9.0/7.4/2/22%. 공용 Hanner는 103.5/33.9/70/0%로 남습니다. 마영전 초보·25분은 연마석 23.6/21.1/2/54%, 출정 재료 12.8/10.0/3/36%입니다. 병목은 vdf에서 캐릭터 전용 재료, 마영전에서 연마석과 출정 재료입니다.


### 가정과 미지원

- 가정(가상): 하루 1회차, 7회차 = 1주. 확률 강화 실패 시 하락·파괴는 없습니다. 선택 수령은 그 시점 가장 부족한 재화를 고릅니다. 장비는 「가장 센 것」을 자동 장착합니다(같으면 아이템 레벨). 동료 전환 실험에서는 델리아도 같은 우선순위로 공유 재화를 씁니다.
- `vdf_solo` 미지원: 보스 재도전 대기(Trial Recall), 탐색 상자·소모 회복품, 멀티 특수 임무 보상표, 동료 투입 시 피해 조정, 외형 커스터마이징.
- `vindictus_mmo` 미지원: 거래·경매장, 강화 파괴·하락, 세트 효과·인챈트, 피로도·입장권, 파티 매칭·레이드 인원, 국내 현행 레벨별 지급표.
- 연결(경로 선택 허용) 모드의 정책은 상한에 걸린 콘텐츠를 피해 가므로, 「상한으로 못 받은 성공」은 주로 고정 활동 재생에서 나타납니다.


## 브라우저 분석 UI

Bash·Python 설치·JSON 편집 없이 브라우저 링크 하나로 결과 조회부터 후보 비교 실행까지 합니다. 화면은 표시와 입력만 하고 **검증·실행·판정·지급표는 모두 서버의 Python 엔진**(`pack.py`, `growth_compare.py`, `growth_table.py`)이 합니다. 모든 수치는 가상 데이터이며 원작 수치가 아닙니다.

### 사용자: 접속과 클릭 순서

운영자가 알려 준 주소(예: `http://<서버 주소>:8765/`)를 엽니다.

1. **결과 비교**(첫 화면): 저장된 **디파잉 페이트 스타일 캠페인**(`vdf_campaign`) 대표 결과가 바로 열립니다. 「T3 예시」·「T1 예시」와 결과 목록의 `[이전 결과 재현용]` 항목(vdf_solo·마영전·T1·T3)은 이전 결과를 다시 보기 위해 남겨 둔 것입니다. 캠페인 결과에는 「이정표」「회차」「액터·빌드」「액션 사용」「수평 경로」 탭과 회차별 재화 장부가 추가로 나옵니다(아래 「디파잉 페이트 스타일 캠페인」).
   - 코호트·성장 목표·활동 모드를 고르면 후보별 **기한 내 성장 달성률** 막대(0~100%)가 보입니다. 「나란히」는 동일 활동 유지와 경로 선택 허용을 한 줄에 놓습니다. 빗금 구간은 관측 중단 표본(달성 여부 불명)입니다.
   - 후보 행을 누르면 투자 가능률, 달성자·분모, 달성자 P50/P90, 미달 사유, 관측 중단 사유, 보조 정보(보스 첫 성공)와 엔진 판정 상세(기준 밖 검사·못 한 검사)가 나옵니다.
   - 합격·탈락·판정 유보 배지는 엔진이 허용 기준의 전체 모드·코호트로 낸 결과 그대로입니다. 화면 필터로 다시 판정하지 않습니다.
   - 「재화 장부」 탭: 재화 하나씩 기초·유입·지출·기말과 목표 기한별 확정 부족 인원. 「지급 정책표」 탭: 후보별 표와 CSV 내려받기.
2. **성장 설계·지급 정책**: 비교 기준(T1/T3)을 고르면 왼쪽 기준안, 오른쪽 후보안이 나란히 보입니다.
   - 비용·효과·지급량·조건(보상안, 조건부 성공 횟수)을 고치고, 신규 재화·투자·지급 규칙을 등록하고, 지급 규칙·수령을 삭제·복원합니다.
   - 입력할 때마다 엔진이 검증해 오류를 해당 입력 옆에 붙입니다. 예: 신규 재화를 비용에 넣고 지급처가 없으면 그 비용 칸에 「공급처 없음」.
   - 「후보 초안 저장」은 기준 팩을 바꾸지 않고 기준안 대비 변경분만 저장합니다. 「지급 정책표」 탭에서 변경·삭제 표시와 CSV를 받습니다.
3. **새 비교**: 기준안이 첫 후보로 들어 있습니다.
   - 「기준안 복제 + 비용 수정」: 예) T1 숙련·휘장·4 → 후보 추가.
   - 「비용 × 지급량 후보 일괄 생성」: 예) T3 파편 비용 `3,4,5` × 설원 추격 성공당 `1,2` → 6개(3·1은 기준안과 같아 기준안으로 표시).
   - 「저장된 후보 초안 추가」로 설계 화면의 초안을 넣습니다.
   - 코호트·활동 모드·표본·시드를 검토합니다. 1,000명 × 시드 3개 × 전체 코호트·모드가 아니면 「빠른 확인용」 표시가 붙고, 허용 기준 검사가 빠지면 엔진이 「판정 유보」로 냅니다. 「실행」을 누릅니다.
4. **실행 기록**: 대기·실행 중·완료·실패 상태와 용도, 소요 시간, 엔진 판정 요약이 보입니다. 긴 실행은 서버 백그라운드에서 돌고, 페이지를 새로고침하거나 다시 접속해도 상태와 결과가 남습니다. 완료되면 「결과 보기」로 1번 화면에서 열립니다.

### 개발자: 서버 실행

```bash
python3 -m growthsim serve --host 0.0.0.0 --port 8765 --data-dir webdata --workers 4
```

- 표준 라이브러리 `http.server`만 씁니다. 기본 `--host 127.0.0.1`은 이 컴퓨터에서만 열립니다. 다른 사람이 쓰려면 `0.0.0.0`으로 열고 사내망·VPN이나 인증이 있는 역방향 프록시 뒤에 두세요(서버 자체에는 로그인 기능이 없습니다).
- `--data-dir`(기본 `webdata/`, git 제외)에 후보 초안(`drafts/`)과 실행 기록(`runs/<id>/` 아래 `spec.json`·`request.json`·`status.json`·`result.json`·`report.txt`)이 저장됩니다. 서버를 다시 켜면 대기·실행 중이던 실행을 다시 대기열에 넣습니다. 실행은 한 번에 하나씩, 실행마다 `--workers`개 프로세스를 씁니다.
- `result.json`은 `growth compare --json`과 같은 형식입니다. CLI로도 다시 읽을 수 있고, 같은 후보·시드면 CLI 결과와 수치가 같습니다(T1 휘장 3→4를 UI로 실행해 `results/compare_t1.json`과 48개 셀 전부 일치 확인).
- 안전장치:
  - 비교 기준은 서버 허용 목록(`campaign`(기본), `vdf`, `t1`, `t3`, `mmo`)으로만 고릅니다. 팩·오버레이 경로는 서버의 명세에서만 오고, 사용자 입력은 JSON 데이터(기준안 대비 Merge Patch)로만 팩에 합쳐집니다. 명령 실행이나 파일 경로로 쓰이지 않습니다.
  - 실행·초안 ID는 서버가 만든 12자리 16진수만 받고, 정적 파일은 정해진 세 파일만 냅니다.
  - 요청 본문 4MB, 후보 12개, 시드당 10~2,000명, 시드 5개로 제한합니다. 응답에서 서버 절대 경로는 지웁니다.
- API: `GET /api/studies`, `GET /api/results[/<id>[/policy?cand=&format=csv]]`, `POST /api/validate`, `POST /api/policy`, `POST|GET|DELETE /api/drafts`, `POST /api/grid`, `POST|GET /api/runs`, `GET /api/runs/<id>/report.txt`. 테스트는 `tests/test_web.py`.
- 한계: 성장 목표(필수 투자·목표 수치·기한)와 코호트 정의는 비교 동안 고정이라 화면에서 바꾸지 않습니다. 순서별 지급(`sequence`)은 읽기 전용으로 보여 줍니다.

## 구성

| 경로 | 역할 |
|---|---|
| `config/default.json` | 콘텐츠·보상·여정·어빌리티·무기·스탯 장비·전투식·프로필·정책·배치 설정과 시나리오 overrides |
| `growthsim/engine.py` | 계정·캐릭터 상태, 재화 장부, 전투 한 번(`attempt`), 투자, 캐릭터 전환, 선택 정책, 회차 루프 |
| `growthsim/stats.py` | 배치 실행(선택적 병렬), 도달률·P50·P90·미도달·누적 곡선·관측 구간·간격·첫 시도·병목·콘텐츠별 집계 |
| `growthsim/experiments.py` | 비교 실험 프리셋 실행, 최초/반복 보상 총량 검사, 정책 쌍 비교 |
| `growthsim/pack.py` | 성장 팩 읽기·오버레이·덮어쓰기·검증, 조건 판정 |
| `growthsim/growth.py` | 성장 팩 엔진: 해금·선택·보상·수령·투자·목표 판정, 활동 기록 재생 |
| `growthsim/growth_batch.py`, `growth_report.py` | 교차 실험·재생 배치, 성장 달성률 집계, 텍스트 출력 |
| `packs/frontier_v1.json`, `packs/overlays/` | 성장 팩과 오버레이 예시(여덟 번째 콘텐츠, T3 숙련, 파편 지급, T1 휘장 비용) |
| `growthsim/growth_compare.py`, `growth_compare_report.py` | 비용·지급 후보 비교(고정 활동·연결), 재화 장부 집계, 허용 기준 판정, 텍스트 출력 |
| `growthsim/growth_table.py` | 재화별 지급 정책표(Markdown·CSV) |
| `packs/compare/` | 비교 명세와 허용 기준 예시 |
| `packs/vdf_solo.json`, `packs/vindictus_mmo.json` | 두 성장 스타일 팩(`growth-pack/2`)과 옵션 비교 명세(`packs/compare/*_options.json`) |
| `growthsim/style_compare.py` | 두 스타일 결과에서 동등하게 정의된 목표만 직접 비교(`growth styles`) |
| `growthsim/theory.py` | 무기 획득 방식의 정확한 분포(이론값)와 엔진 표본값 |
| `growthsim/config.py` | 설정 병합(기본 → 시나리오 → 사용자)과 스키마·콘텐츠 그래프 검증 |
| `growthsim/meta.py` | 결과 JSON 재현 메타데이터 |
| `growthsim/report.py`, `cli.py` | 텍스트 출력과 명령행 |
| `growthsim/web/app.py`, `growthsim/web/static/` | 브라우저 분석 UI 서버(API·백그라운드 실행)와 화면 |
| `tests/test_engine.py` | 인수 조건 테스트 |
| `tests/test_regressions.py` | 검토 결함 회귀 테스트 |
| `tests/test_experiments.py` | 콘텐츠 ID 변경, 관측 곡선, 기대효율 정책, 성장 고정, 프리셋 테스트 |
| `tests/test_growth.py` | 성장 달성률 정의, 같은 시각 처리 순서, 호위 보급, 보상안 재생, 데이터 콘텐츠 추가 |
| `tests/test_compare.py` | 공급처 누락·해금 순환, 고정 활동 재생, 해금 불일치 슬롯, 이월 잔고·장부, 허용 기준, 정책표, CLI |
| `tests/test_web.py` | 브라우저 UI API: 공급처 누락 위치, T3 후보 6개, 실행 수명주기·판정 유보, 경로·입력 거부, 지급표 CSV |
| `tests/test_styles.py` | 두 스타일 팩: AND 누락, OR 설계도 중복 없음, 제작만 = 공격 0, T2 교체 = 4, 보급 문턱 1회, 캐릭터 전환, 아이템 레벨·연마 문턱, 주간 공유 상한·선택 수령, 확률·보정·코어, 스타일 목표 매칭 |
| `tests/test_judgement.py` | dc9ac00 검토 결함 회귀: 검사 누락 시 판정 유보, 관측 중단 범위 판정, 조건부 설계도 도달성, 기한별 부족량, 지급 변경표 |
| `tools/make_summary_chart.py` | 요약 그림 생성 |
| `results/` | 아래 대표 실행의 텍스트·JSON 결과 |

### 상태 분리

| 계정 상태 (모든 캐릭터 공유) | 캐릭터 상태 |
|---|---|
| 여정 XP·레벨, 어빌리티 포인트, 공용 어빌리티 노드, 설계도, 최초 클리어 플래그, 재화 장부(공용 재료·Hanner·보스 재료) | 전용 어빌리티 노드, 무기 제작 여부, 숙련 단계, 스탯 장비 |

### 시나리오

| 키 | 내용 | 근거 |
|---|---|---|
| `origin` (기본) | 훈련전 → 구간 보스(첫 성공 시 설계도) → 최종 보스. 무기 제작(공용 4·Hanner 4), 숙련 1단계(보스 4·Hanner 2, 공격 +3), 어빌리티 포인트는 첫 성공 보상으로만 지급 | 03 「원작 구조 반영 시나리오」 |
| `origin_supply` | `origin` + 훈련전·구간 보스 첫 성공 시 1회 보급(Hanner 3, 공용 2) | 03 「우회 경로와 보급」 |
| `origin_alpha_cooldown` | `origin` + 구간 보스 성공 후 5분 재입장 대기(대기 중 다른 전투 허용) | 03, 01 알파 Trial Recall |
| `control_craft` | 대조군: 보스 재료 2/성공, 6개로 무기 제작(공격 +3), XP 20·60·120에서 포인트 지급 | 03 앞부분 「무기 획득 방식」 |
| `control_drop` | 대조군: 무기 드롭 1/3. 제작 경로 없음(`acquisition: drop`이라 보스 재료가 쌓여도 제작하지 않음) | 같음 |
| `control_hybrid` | 대조군: 보스 재료 2/성공 + 드롭 20%, 8개로 제작. 드롭을 먼저 반영 | 같음 |

최종 보스 입장에는 무기를 요구하지 않습니다. 구간 보스 첫 성공만 있으면 들어갈 수 있습니다.

대조군의 무기 획득 방식은 `weapon.direct.acquisition`으로 명시합니다.

| 값 | 획득 경로 | 검증 규칙 |
|---|---|---|
| `craft` | 재료 제작만 | 제작 비용이 0보다 커야 하고, 드롭 확률은 0이어야 함 |
| `drop` | 드롭만 | 제작 비용은 무시하고 제작하지 않음 |
| `hybrid` | 드롭 먼저 판정, 이어서 제작 | 제작 비용이 0보다 커야 함 |

콘텐츠는 현재 엔진이 지원하는 **입문 → 파밍 → 목표의 3단 선형 체인**이어야 합니다. 순환, 시작 콘텐츠가 여럿인 구조, 분기, 도달할 수 없는 콘텐츠, 목표가 마지막이 아닌 구조는 실행 전에 거절합니다.

### 결과 지표

프로필별로 다음을 출력합니다.

- **마일스톤:** 설계도 획득, 무기 제작·획득, 숙련 1단계, 최종 보스 첫 성공. 각각에 대해 도달률, 도달자 수와 미도달자 수, 도달자 기준 P50·P90 누적 플레이 분과 회차를 냅니다.
- **미도달 사유:** 미도달자는 다시 둘로 나눕니다. ① 최종 보스를 먼저 깨서 실행이 끝난 경우(선클리어), ② 관측 기간(10회차)이 끝난 경우(기간).
- **전체 분포:** 누적 플레이 시간과 사용 회차의 P50·P90, 실패로 소모한 시간의 평균과 P90.
- **콘텐츠별 집계:** 1인 평균 시도·실패 횟수, 실패 소모 시간, 시간 비중.
- **최대 연속 무진척 시도:** 아무 진척 없이 이어진 시도의 최대 길이(P50·P90). 진척은 마일스톤 도달, 공격·생존 수치 상승, 현재 목표까지 부족한 재화 감소 중 하나를 뜻합니다.
- **검증 카운터:** 장부 오류 수와 회차 예산 위반 수(한 회차에 쓴 시간이 회차 예산을 넘은 회차 수 / 검사한 회차 수). 정상이면 0입니다. JSON에는 최대 회차 초과(`session_overruns`)와 부족 재화 기반 선택 전환 평균(`choice_shortfall_redirects`)도 기록합니다.
- **JSON 추가 항목:** 재화 획득·지출·잔액 평균, 보조 마일스톤(첫 업그레이드, 입문 첫 성공, 파밍 해금·첫 성공, 목표 해금, 스탯 장비), 해금→첫 클리어 간격, 콘텐츠별 첫 시도 성공률, 부족 재화 통계, 선택 이유 평균, 관측 구간별 집계(`horizons`).
- **콘텐츠 ID와 무관한 마일스톤:** 마일스톤 키는 콘텐츠 ID가 아니라 체인의 역할(`intro`·`farm`·`goal`)로 만듭니다(`farm_unlock`, `farm_first_clear`, `goal_unlock` 등). 콘텐츠 ID를 바꿔도 해금·첫 성공·최종 해금이 같게 집계됩니다. 표의 이름은 설정의 콘텐츠 이름을 씁니다.
- **누적 도달 곡선(`curves`):** 길이는 항상 설정한 관측 끝(`--max-sessions`)입니다. 모든 표본이 일찍 끝나도 마지막 값을 끝까지 이어 붙입니다. 회차별로 전체 도달률(`by_session`), 선클리어로 끝난 비율(`by_session_goal_first`), 아직 진행 중인 비율(`by_session_open`)을 따로 냅니다.

분위수는 최근접 순위(nearest-rank) 방식입니다. 그래서 정수 성공 횟수 분포와 그대로 비교할 수 있습니다.

## 검증 결과

`python3 -m unittest -v` 기준으로 185개 테스트(인수 조건 24 + 회귀 32 + 실험 21 + 성장 팩 30 + 비용·지급 비교 22 + 판정 결함 회귀 21 + 웹 UI 11 + 두 스타일 24)가 모두 통과합니다.

| 요구 조건 | 테스트 |
|---|---|
| 확정 성공: 훈련전 첫 성공 → 공용 어빌리티 / 구간 보스 첫 성공 → 설계도·전용 어빌리티·무기 제작 / 구간 보스 두 번째 성공 → 숙련 1단계, 타임스탬프 따로 기록 | `FixedSuccessPath` |
| 캐릭터 전환: 여정 XP·레벨·공용 어빌리티·설계도는 공유, 전용 어빌리티·제작·숙련은 분리. 두 번째 캐릭터도 같은 설계도로 따로 제작하고, 원래 캐릭터의 진행은 유지 | `CharacterSwitch` |
| 최초 보상은 재지급되지 않음, 실패 시 보상 0, 실패 시간을 콘텐츠별로 기록, 지출액과 장부 일치 | `RewardsAndFailures` |
| 최종 보스는 무기 없이 입장 가능. 재료가 겹치면 무기 제작을 우선 | `RewardsAndFailures` |
| 02 경계 예시: 보스 재료 6개 필요·첫 성공 +2·성공당 +2 → 두 번째 성공 직후 제작 / 드롭 100% → 첫 성공 직후 획득 / 병행안은 드롭 먼저, 재료 미지출 / 획득 후 드롭 판정 중단 | `SpecExamples` |
| 같은 시드로 같은 결과(단일·배치, 워커 수 무관). 보상 정책을 바꿔도 전투 판정 순서는 그대로 | `Reproducibility` |
| 시간 예산 준수, 장부 오류 0, 미도달자 표시, 알파 대기 중 훈련전 선택 | `BatchInvariants` |
| 획득 단위 실험의 이론값이 문서와 일치하고, 표본값이 이론값에 근접 | `ConfigAndTheory` |
| 음수·비정수·비유한 비용과 보상을 필드 경로와 함께 거절, 장부의 음수 지급·지출 거절 | `NegativeCost` |
| 드롭 전용은 보스 재료가 쌓여도 제작하지 않음. 확정 제작은 3번째, 병행은 4번째 성공에서 제작 | `DropOnly` |
| `--set`이 시나리오 뒤에 적용됨(알파 대기 1분), 오타 키 거절, 유효 설정 출력 | `CliOverrides` |
| 직접 `attempt()`도 대기·회차 예산·해금 규칙을 지키고, 거절 시 시간·재화·난수 상태가 그대로. 배치는 회차별 위반을 셈. 획득 실험은 별도 경로 | `EntryRules` |
| 구간 보스가 부족 재화(Hanner)를 주지 않으면 훈련전 선택. 최종 보스 재도전 차례와 시간 제한은 유지 | `ShortfallChoice` |
| 모든 제작 재화 고려, 반복 보상으로 못 얻는 재화가 있으면 제작 확정 계산 안 함, 드롭 0.01%의 P90 = 23,025, 표본 상한 초과는 미획득으로 보고 | `Theory` |
| 순환·분기·목표 위치·없는 선행 콘텐츠 거절 | `Graph` |
| 0·음수 실행 인자 거절(종료 코드 2), 배치 JSON의 메타데이터만으로 같은 결과 재현 | `RunArgsAndMetadata` |
| 콘텐츠 ID를 intro/farm/goal로 바꿔도 해금·첫 성공·최종 해금과 모든 집계가 같음 | `ContentIdChange` |
| 모든 표본이 일찍 끝나도 곡선이 관측 끝까지 이어짐, 아무도 도달하지 못한 경우, 2회차 구간 = 2회차 실행 | `ObservationCurves` |
| 기대효율: 성공률·시간 차이로 순서가 뒤집힘, 초과분 무시, 동점은 규칙 순서, 받은 최초 보상 제외, 드롭 전용 대체, 최종 보스 우선·시간 예산 유지, 선택 이유 기록, 기본값은 규칙 | `EfficiencyPolicy` |
| 성장 고정 시 투자·드롭·마일스톤이 생기지 않음 | `FrozenGrowth` |
| 모든 프리셋 실행, C 성장 고정, D 총량 일치·불일치 거절, 정책 쌍 집계, CLI | `Presets` |
| 보스 클리어·G1 미달, 보스 미완료·G1 달성, 재료 충분·투자 보류, G1 달성·G2 미달, 앞 단계 때문에 G2 선행 미해금, 기한 경계 포함, 무기 목표를 다른 공격으로 대체 불가, 비용 차감 직전 투자 가능 기록, 보스 뒤에도 관측 계속, 추적 중단 분리, 분모 유지 | `GoalDefinition` |
| 같은 시각에 보상 → 수령 → 투자 → 목표 판정 | `SameTimeOrder` |
| 호위 보급 중복 방지, 신뢰 미소비, 미수령 실험, 신뢰 없이 수령 불가 | `EscortSupply` |
| B의 2·1·0·1 순서, C는 대장 첫 성공 이후 호위만 세고 1회만, 기준 기록 지급표, 같은 기록 재생 시 휘장 외 지급 동일, 재생 배치에서 B=A(대장 3회) | `RewardPlans` |
| 여덟 번째 콘텐츠를 오버레이로 추가: 해금·보상·선택·집계, 엔진 코드에 콘텐츠 ID 없음 | `DataOnlyContent` |
| 잘못된 참조·조건 종류·지출 불가 재화·없는 투자 ID·프로필 성공률 누락을 필드 경로와 함께 거절 | `PackValidation` |
| 16안 구성, 워커 수와 무관한 결과, CLI와 JSON 메타데이터 | `BatchAndCli` |
| 공급처 없는 필수 재화를 경로·재화 ID와 함께 거절, 허용 시 경고로 통과하고 실제로 재료 부족 판정, 해금 순환 경로, 유한 공급 총량 부족, 6후보 모두 통과 | `TestSupplyValidation` |
| 기준 기록 재생 = 연결 결과(목표·장부), 같은 기록에서 후보가 실제로 T3에 투자해 공격 +6 달성, 비용 5·지급 1은 파편 2 부족 | `TestFixedActivity` |
| 잠긴 슬롯은 보상·성공 통계 없이 시간만 흐름, 사유 기록, 외생 공급 실험은 해금 변경 후보 거절·해금 연동 실험은 실행하고 참고용 표시, 목표·코호트 변경 거절 | `TestMismatch` |
| 기초 + 유입 − 지출 = 기말 = 잔액, 이월은 유입에 미포함, 지급처·사용처 합 = 유입·지출, 이월로 부족 해소, 잘못된 이월 거절 | `TestCarryover` |
| 기준 후보 고정 = 연결, 성공당 2 세 후보는 달성률 같고 기말 파편 3·2·1, 재화별 분위수, 허용 기준 합격 c4_s1·탈락 사유, 참조 대비 차이 | `TestCompareRun` |
| 정책표의 미지원 열, 신규 지급·신규 재화·수량·사용처 변경, 지급처 없음 행, CSV·Markdown | `TestPolicyTable` |
| `growth compare`(이월·JSON), `growth table`, `growth validate` 오류·허용 경고 | `TestCli` |
| 재현: linked 요구·fixed_activity만 실행 → 6후보 판정 유보(검사 0/18건, 누락 사유), 코호트 누락 → 유보(확정 실패는 탈락), CLI·JSON에 합격 없음, 관측 중단 범위가 기준을 가로지르면 유보·범위 밖이면 탈락·범위 안이면 합격, 허용 기준 입력 오류 거절, 보스 지표 없음 | `TestAcceptanceCompleteness` |
| 재현: T2 설계도를 「신뢰 누적 2 이후 첫 성공」으로 → 목표·아이템·규칙·조건과 함께 거절, 신뢰 1 대조는 통과·지급, 명시적 부족 실험은 경고·실제 선행 미해금, 다른 지급 시점의 after 거절 | `TestConditionalItemReachability` |
| 재현: 같은 재화가 세 목표에서 1개씩 부족 → 목표별 1개, 고유 인원 1(합계 3 없음), 관측 중단은 미확정, 기한별 잔액, 회차 기한 잔액 | `TestShortageByDeadline` |
| 재현: C안 성공 2→4회, 일회 수령 삭제·추가·조건 변경, 지급처·보상안·수량·규칙 삭제, 변경 없는 팩은 빈칸, CLI CSV·Markdown 같은 행 | `TestPolicyChanges` |

## 대표 실행 결과

명령: `batch --scenarios all --workers 4`. seed 20261208, 프로필당 5,000명, 최대 10회차입니다. v0.3.0에서 다시 실행했으며, 아래 「588f2a3 대비 결과 차이」 외에는 모든 기존 지표가 같습니다. 전체 결과는 [results/batch_all.txt](results/batch_all.txt)와 `.json`에 있습니다.

### 1. 획득 단위 실험: 문서 · 이론 · 표본

구간 보스 성공만 반복하고 최초 보상은 제외했을 때, 무기를 얻기까지 걸린 성공 횟수입니다. 이론값은 설정에서 정확한 분포로 계산한 값이고, 표본값은 엔진을 100,000회 실행한 결과입니다.

| 정책 | 구분 | 평균 | P50 | P90 | 5회 후 미획득 |
|---|---|---:|---:|---:|---:|
| 확정 제작 | 이론 / 표본 | 3.000 / 3.000 | 3 / 3 | 3 / 3 | 0% / 0% |
| 희귀 드롭 | 이론 / 표본 | 3.000 / 2.999 | 2 / 2 | 6 / 6 | 13.17% / 13.06% |
| 제작·드롭 병행 | 이론 / 표본 | 2.952 / 2.955 | 4 / 4 | 4 / 4 | 0% / 0% |

이론값은 docs/03 기준표(3.000·3.000·2.952, P90 3·6·4)와 일치합니다. 표본값의 차이는 표본 오차입니다.

### 2. 기본 시나리오(`origin`): 도달자 기준 P50/P90 누적 플레이 분

| 프로필 | 설계도 | 무기 제작 | 숙련 1단계 (도달률, 미도달) | 최종 보스 첫 성공 | 실패 소모 평균 |
|---|---|---|---|---|---:|
| 초보·25분 | 15/30 | 15/30 | 36/48 (71.6%, 1,419명 선클리어) | 57/87 (100%) | 19.1분 |
| 숙련·25분 | 12/17 | 12/17 | 31/36 (51.3%, 2,437명 선클리어) | 36/58 (100%) | 6.0분 |
| 초보·50분 | 15/27 | 15/27 | 32/47 (66.0%, 1,700명 선클리어) | 46/75 (100%) | 18.6분 |
| 숙련·50분 | 12/17 | 12/17 | 27/35 (41.6%, 2,919명 선클리어) | 29/47 (100%) | 6.0분 |

- 문서 수치에서는 네 프로필 모두 10회차 안에 최종 보스를 100% 깹니다. 숙련 1단계 미도달자는 모두 숙련보다 최종 보스를 먼저 깬 경우이고, 기간 내 미도달자는 0명입니다.
- 초보·25분의 콘텐츠별 시간 비중은 구간 보스 44%, 최종 보스 41%, 훈련전 15%입니다.

### 3. 무기 획득 정책 비교 (초보·25분)

**기본 정책**은 최종 보스가 열리면 바로 도전하고, 이후 구간 보스 3시도마다 다시 도전합니다. **보조 실험**은 최종 보스를 보류하고 무기부터 얻습니다. 보조 실험 전체 결과는 [results/batch_weapon_first.txt](results/batch_weapon_first.txt)에 있습니다.

| 정책 | 기본 정책: 무기 도달률 / P50·P90 | 기본 정책: 최종 보스 P50·P90 | 보조 실험: 무기 P50·P90 | 보조 실험: 최종 보스 P50·P90 |
|---|---|---|---|---|
| 확정 제작 | 61.7% / 45·69 | 60·90 | 40·60 | 64·90 |
| 희귀 드롭 | 69.4% / 30·70 | 57·94 | 32·85 | 60·111 (7명 미도달) |
| 제작·드롭 병행 | 64.8% / 44·76 | 59·93 | 41·66 | 66·102 |

**해석.** 실패와 시간 예산을 포함하면 문서의 가설과 같은 방향의 결과가 나옵니다.

- 희귀 드롭은 중앙값이 가장 빠르지만 꼬리가 가장 깁니다. 보조 실험에서 무기 P90이 85분입니다.
- 병행안은 그 꼬리를 66분으로 줄이지만, 중앙값은 확정 제작과 비슷하게 늦어집니다.
- 기본 정책에서는 많은 플레이어가 무기 없이 최종 보스를 깹니다. 그래서 무기 정책 차이가 최종 보스 도달에 미치는 영향은 P90에서 몇 분 수준으로 작습니다.

### 4. 원작 구조 변형 (초보·25분, 최종 보스 P50/P90)

| 시나리오 | 결과 |
|---|---|
| `origin` | 57/87분 (평균 54.8분) |
| `origin_supply` | 48/81분 (평균 52.6분) |
| `origin_alpha_cooldown` | 58/87분. 숙련 1단계는 36/48분에서 39/54분으로 늦어짐 |

- **보급 보상:** 공용 재료가 빨리 모여 스탯 장비 도달률이 4.8%에서 49.7%로 오릅니다. P50이 9분 줄어든 것은 과장된 수치입니다. 평균은 약 2분만 줄었고, P50은 회차 경계(49분 → 56분 사이에 값이 없음)를 넘으면서 크게 움직였습니다.
- **숙련 프로필:** 장비가 필요해지기 전에 최종 보스를 깨므로 보급 보상의 영향이 거의 없습니다.

### 5. 관측 구간: 같은 표본을 10회차 · 2회차 · 누적 50분에서 자름 (최종 보스 첫 성공)

셀 = 도달률 · 도달자 P50/P90 분 (기간 만료로 미도달한 수). 프로필당 5,000명.

| 시나리오 · 프로필 | 10회차 | 2회차 | 누적 50분 |
|---|---|---|---|
| `origin` 초보·25분 | 100% · 57/87 | 48.2% · 36/44 (2,590) | 48.2% · 36/44 (2,590) |
| `origin` 숙련·25분 | 100% · 36/58 | 84.4% · 24/43 (782) | 84.4% · 24/43 (782) |
| `origin` 초보·50분 | 100% · 46/75 | 98.3% · 46/74 (87) | 60.0% · 39/47 (1,999) |
| `origin` 숙련·50분 | 100% · 29/47 | 100% · 29/47 (1) | 92.7% · 27/44 (367) |
| `control_craft` 초보·25분 | 100% · 60/90 | 28.4% · 34/37 (3,581) | 28.4% |
| `control_drop` 초보·25분 | 100% · 57/94 | 45.4% · 35/43 (2,730) | 45.4% |
| `control_hybrid` 초보·25분 | 100% · 59/93 | 40.0% · 35/43 (3,001) | 40.0% |

- 10회차에서는 모두 100%라 구별되지 않던 차이가 짧은 구간에서 드러납니다. 2회차 안에 최종 보스를 깨는 비율은 드롭(45%) > 병행(40%) > 확정 제작(28%) 순입니다.
- 같은 50분을 플레이해도 50분 프로필(60.0%)이 25분 프로필(48.2%)보다 높습니다. 회차 끝에 남는 시간이 적어 같은 시간에 더 많이 시도하기 때문입니다.

### 6. 실험 B: 재료 병목 (초보·25분 / 숙련·25분)

셀 = 숙련 1단계 도달률 · 도달자 P50/P90 분. [results/experiment_B.txt](results/experiment_B.txt)

| 변형 | 숙련 1단계 | 목표 시점 병목 1순위 | 구간 보스 시간 비중 | 최종 보스 P50/P90 |
|---|---|---|---|---|
| B0 기준 | 71.6% 36/48 · 51.3% 31/36 | 보스 재료 | 44% · 41% | 57/87 · 36/58 |
| B1 보스 중심 | B0과 같음 | 보스 재료 | 44% · 41% | 같음 |
| B2 공용 중심 | 46.9% 63/86 · 33.0% 47/63 | 보스 재료 | 52% · 49% | 65/106 · 36/66 |
| B3 공용 희소 | 66.0% 37/55 · 41.8% 31/41 | 보스 재료, 다음 공용(초보 1,432명) | 42% · 40% | 57/87 · 36/58 |

- B1이 B0과 완전히 같은 이유: 숙련(보스 4)은 B0·B1 모두 구간 보스 2회 클리어에서 채워지고, 공용 4는 최초 보상과 훈련전으로 채워져 클리어 횟수가 바뀌지 않습니다. 보스 재료를 늘려도 정수 클리어 경계를 넘지 않으면 효과가 없습니다.
- B2는 보스 재료가 성공당 1개라 숙련까지 4회 클리어가 필요합니다. 숙련 P90이 48 → 86분으로 늘고 구간 보스 시간 비중이 8%p 오릅니다.
- B3은 병목이 공용 재료로 옮겨 가 훈련전 비중(17%)이 늘지만, 숙련 중앙값은 거의 그대로이고 꼬리만 늘어납니다(48 → 55분).

### 7. 실험 C: 장비와 숙련 (성장 고정)

[results/experiment_C.txt](results/experiment_C.txt)

| 시작 장비 | 초보·25분: 최종 보스 첫 시도 성공률(모델/표본) · 실패 소모 평균 | 숙련·25분: 같은 항목 |
|---|---|---|
| C0 없음 | 25.0% / 24.2% · 31.3분 | 50.0% / 50.0% · 9.5분 |
| C1 무기+숙련1 (공3) | 37.0% / 36.9% · 16.9분 | 62.0% / 62.7% · 5.2분 |
| C2 +스탯 장비 (공3·생2) | 45.0% / 45.4% · 11.8분 | 70.0% / 70.5% · 3.4분 |

- **장비 고정, 숙련 변화:** 같은 장비에서 숙련 프로필이 25%p 높습니다(전투식의 기준 성공률 차이).
- **숙련 고정, 장비 변화:** 장비 한 단계가 초보의 실패 시간을 약 절반으로 줄입니다. 초보 C2(45%)는 장비 없는 숙련(50%)에 가깝습니다.
- 성장이 고정되어 있어도 초보 C0은 10회차 안에 99.4%만 최종 보스를 깹니다(32명 기간 만료).

### 8. 실험 D: 최초 보상 역할 (2회 클리어 총량 동일)

[results/experiment_D.txt](results/experiment_D.txt)

| 변형 | 숙련 1단계 (초보 · 숙련) | 최종 보스 P50/P90 (초보 · 숙련) | 최종 해금→첫 클리어 P50 (초보 · 숙련) | 구간 보스 시간 비중(초보) |
|---|---|---|---|---|
| D0 기준 | 71.6% 36/48 · 51.3% 31/36 | 57/87 · 36/58 | 35 · 20분 | 44% |
| D1 최초 집중 | 100% 15/30 · 100% 12/17 | 37/66 · 24/42 | 23 · 12분 | 38% |
| D2 반복으로 이전 | D0과 같음 | 57/86 · 36/58 | 35 · 20분 | 45% |

- 첫 업그레이드(P50 4분)와 구간 보스 해금→첫 클리어(P50 8분)는 세 변형이 같습니다.
- D1은 숙련 재료를 첫 클리어에 몰아 주므로 첫 클리어 직후 숙련합니다. 최종 보스 해금 전에 공격 +3이 생겨 해금→클리어 간격이 3분의 1 이상 줄어듭니다.
- D2가 D0과 같은 이유: 공용 재료 부족분을 훈련전이 채우므로 최초 공용 2를 반복으로 옮겨도 제작 시점이 바뀌지 않습니다.

### 9. 실험 P: 파밍 정책 쌍 (규칙 vs 기대효율)

[results/experiment_P.txt](results/experiment_P.txt)

- **원작 구조, 알파 대기:** 모든 프로필·구간에서 두 정책의 결과가 플레이어 단위로 같습니다. 구간 보스가 모든 부족 재화를 주고, 재입장 대기 중에는 훈련전만 열려 있어 선택지가 갈리지 않습니다.
- **B3 공용 희소:** 공용 재료가 부족할 때 훈련전과 구간 보스가 경쟁합니다. 최종 보스 첫 성공(10회차) 비교는 다음과 같습니다.

| 프로필 | 기대효율이 빠름 / 같음 / 느림 | 평균 차이(기대효율 − 규칙) |
|---|---|---:|
| 초보·25분 | 302 / 4,406 / 292 | +0.26분 |
| 숙련·25분 | 30 / 4,944 / 26 | −0.01분 |
| 초보·50분 | 1,100 / 2,855 / 1,045 | +0.49분 |
| 숙련·50분 | 317 / 4,395 / 288 | −0.04분 |

- 기대효율 정책은 숙련 도달률을 조금 올리지만(초보·50분 64.0% → 65.8%), 최종 보스 도달은 평균으로 거의 차이가 없습니다. 기대 재화량만 보고 최종 보스 해금·재도전 시점에 미치는 영향은 보지 않기 때문입니다.

### 588f2a3 대비 결과 차이

`batch_all`, `batch_weapon_first`, `acquisition`, `run_origin_novice25`를 같은 명령으로 다시 실행해 비교했습니다.

- **바뀌지 않음:** 모든 마일스톤의 도달률·P50·P90·미도달 수, 시간·회차 분포, 콘텐츠별 집계, 재화 평균, 검증 카운터, 획득 단위 실험, 단일 실행의 시도 순서·보상.
- **키 이름:** `zone_boss_unlock` → `farm_unlock`, `zone_boss_first_clear` → `farm_first_clear`, `final_boss_unlock` → `goal_unlock`, `training_first_clear` → `intro_first_clear`. 목표 콘텐츠의 첫 성공은 `final_clear`와 같으므로 따로 기록하지 않습니다. 결과 스키마는 `3.0`입니다.
- **곡선 길이(결함 수정):** 이전에는 모든 표본이 끝난 회차에서 곡선이 끊겨 시나리오마다 길이가 2~10으로 달랐습니다. 이제 모두 10입니다.
- **추가:** 관측 구간 표, 간격, 첫 시도, 병목, 선택 이유, 단일 실행 이벤트의 `choice`.

## 가정 (문서의 빈칸을 메우기 위해 정한 사항)

1. **재화 장부는 계정 단위입니다.** 공용 재료·Hanner·보스 재료를 모든 캐릭터가 공유합니다. 문서는 재화의 소속을 정하지 않았습니다.
2. **최초 클리어 플래그도 계정 단위입니다.** 따라서 두 번째 캐릭터는 최초 보상(어빌리티 포인트, 설계도)을 다시 받지 않습니다.
3. **여정 레벨은 기록만 합니다.** XP 20·60·120 임계치로 레벨을 계산하지만, 레벨에 따른 능력치 보너스(01에서 확인된 구조, 수치는 미공개)는 반영하지 않습니다. `origin`에서는 XP 포인트 지급이 꺼져 있습니다.
4. **전투식:** 성공률 = 프로필 기준 성공률 + 4%p × (공격 + 생존)이고, 5~95% 범위로 자릅니다. 기본 공격·생존은 0입니다. `forced_rate`(확정 성공·실패)는 이 범위 제한을 무시합니다.
5. **무기 공격력:** `origin`에서는 제작이 외형만 열고 공격 +0, 숙련 1단계가 공격 +3입니다(03). 대조군에서는 무기 획득 자체가 공격 +3입니다.
6. **「재료가 겹치면 무기 제작 우선」의 해석:** 스탯 장비는 아직 하지 않은 상위 투자(제작·숙련)의 비용을 남겨 두고 살 수 있을 때만 삽니다. 예를 들어 제작 전에는 공용 재료 12개가 있어야 스탯 장비를 삽니다. 설정 `investment.reserve_for_higher_priority`로 끌 수 있습니다.
7. **대조군의 포인트 배분:** 첫 포인트는 생존, 이후 두 포인트는 공격에 씁니다(03은 첫 포인트만 생존으로 정함). 대조군에서는 Hanner, 첫 성공 어빌리티 포인트, 설계도 해금을 끄고 03 앞부분 규칙(XP 포인트)을 씁니다.
8. **선택 정책:** 매 시도마다 선호 순서를 정하고, 그중 입장 가능·대기 완료·남은 시간 충족을 모두 만족하는 첫 콘텐츠를 고릅니다.
   - 선호 순서:
     - 훈련전 첫 성공 전: 훈련전
     - 구간 보스 첫 성공 전: 구간 보스 → 훈련전
     - 최종 보스 해금 직후 1회: 최종 보스 → 구간 보스 → 훈련전
     - 목표 달성 후: 최종 보스 → 구간 보스 → 훈련전
     - 구간 보스 3시도마다: 최종 보스 → 구간 보스 → 훈련전
     - 그 밖: 구간 보스 → 훈련전
   - 3시도에는 실패도 포함합니다. 최종 보스에 도전하면 카운터를 초기화합니다.
   - 최종 보스 재도전 차례인데 남은 시간이 모자라면, 다음에 시간이 맞을 때까지 차례를 유지합니다.
   - 03의 「비용 부족으로 진전할 수 없으면 훈련전」: 파밍 단계(최종 보스 차례가 아닐 때)에는 현재 목표의 부족 재화를 계산하고, 입장 가능한 콘텐츠 중 다음 성공 보상(첫 성공이면 최초 보상 포함)에 부족 재화가 하나라도 있는 콘텐츠를 선호 순서대로 고릅니다. 그런 콘텐츠가 없으면 원래 선호 순서를 따릅니다. 기본 설정에서는 구간 보스가 모든 목표 재료를 주므로 이 전환은 한 번도 일어나지 않고, 재입장 대기 중일 때만 훈련전으로 갑니다.
   - 02의 「연속 실패 후 파밍 복귀」는 `policy.fallback_after_consecutive_fails`로 구현했지만, 03의 정책이 우선이라 기본값은 꺼 둡니다.
9. **시간 예산:** 성공·실패 소요 시간 중 긴 쪽까지 남은 시간이 있을 때만 입장합니다. 이 입장 규칙(해금·재입장 대기·남은 시간)은 정책의 콘텐츠 선택과 `Simulation.attempt()` 직접 호출에 똑같이 적용되고, 막힌 시도는 `EntryRejected`를 내며 시간·재화·난수 상태를 바꾸지 않습니다. 남은 시간은 플레이 시간에 넣지 않습니다. 재입장 대기는 회차 안의 플레이 시간으로 재고, 회차가 바뀌면 해소됩니다(회차 사이에 실제 시간이 흐른다고 가정).
10. **실행 종료:** 최종 보스를 처음 깨면 그 플레이어의 실행이 끝납니다. 그래서 숙련·무기 미도달자는 선클리어와 기간 만료로 나눠 표시합니다.
11. **중복 드롭:** 무기를 얻은 뒤에는 드롭 판정을 하지 않습니다(보상 없는 중복, 03).
12. **난수:** 플레이어마다 `"{seed}|{run_index}|combat"`, `"{seed}|{run_index}|reward"` 문자열 시드로 독립 스트림 두 개를 만듭니다.
    - 전투 판정은 강제 결과일 때도 시도마다 정확히 한 번 난수를 소비합니다.
    - 보상 정책을 바꾸면 선택 경로가 달라질 수 있으므로, 전투 결과가 같다고 보장되는 것은 같은 시도 순서일 때입니다.
13. **획득 단위 실험:** 구간 보스 최초 클리어 플래그를 미리 세워 최초 보상을 빼고, 반복 성공 보상만 셉니다(03 기준표의 조건).
    - 성공 반복은 회차·대기·시간 예산을 적용하지 않는 전용 경로 `Simulation.simulate_isolated_success()`로 처리합니다. 플레이 시간과 전투 난수는 쓰지 않습니다.
    - 이론의 제작 확정 횟수는 제작 비용의 모든 재화에 대해 「필요량 ÷ 반복 보상」의 올림 중 최댓값입니다. 반복 보상으로 얻을 수 없는 필수 재화가 있으면 제작 확정을 계산하지 않고 드롭만으로 계산합니다(드롭도 없으면 「획득 불가」).
14. **설정 수치의 자료형:** 재화·보상·XP·포인트 수량은 0 이상의 정수입니다. 시간은 0보다 큰 유한한 수, 확률과 성공률은 0~1입니다.

## 남은 제약

- 비교 실험(B·C·D·P)은 3단 콘텐츠 체인 안에서만 합니다. 성장 팩 엔진은 콘텐츠 그래프를 데이터로 받지만, 배치는 주 캐릭터 한 명만 돌립니다. 다중 캐릭터 배치는 후속 과제입니다.
- 성장 팩의 기한 단위는 누적 플레이 분과 회차를 지원합니다. 단계별 유입·지출 구간은 누적 플레이 분 기한으로만 나눕니다.
- 실험 C의 성장 고정은 어빌리티·제작·숙련·스탯 장비·드롭을 모두 막습니다. 일부만 고정하는 조합은 없습니다.
- 반복 연습에 따른 숙련 상승, 멀티플레이, 일일·주간 제한, 탐색 보상, 동료, 수평 성장은 범위 밖입니다. 스탯 장비 한 부위, 숙련 한 단계, 무기 한 종만 모델링했습니다.
- 최종 보스의 반복 보상은 없습니다. 실행은 최종 보스 첫 성공에서 끝납니다.
- 문서 수치에서는 10회차 안에 모두 최종 보스를 깹니다. 기간 내 미도달 비교는 관측 구간(2회차, 누적 50분) 표를 보세요.
- 회차 단위로 시간이 끊기기 때문에 P50·P90이 계단식으로 움직입니다. 평균과 누적 도달 곡선(JSON의 `curves`)을 함께 보는 것이 좋습니다.
- 캐릭터 전환은 엔진 API(`Simulation.switch_character`)와 테스트로만 제공합니다. 배치 정책에는 전환 시나리오가 없습니다.
- 콘텐츠 구조는 3단 선형 체인만 지원합니다. 콘텐츠를 더하거나 분기하려면 엔진의 선택 정책을 확장해야 하며, 지금은 검증 단계에서 거절합니다.
- 기본 `rule` 정책은 「부족 재화를 주는가」만 봅니다. `expected_efficiency`는 분당 기대 획득량을 보지만, 재화 종류의 가중치·드롭 확률·최종 보스 해금 시점에 대한 영향은 고려하지 않습니다.
- 비용·지급 비교의 고정 활동 모드는 기준 기록의 활동을 그대로 쓰므로, 후보가 만들 추가 파밍은 연결 모드에서만 보입니다. 두 모드를 함께 읽어야 합니다.
- 지급 정책표와 엔진은 귀속(계정/캐릭터 거래 제한)·보유 상한·주기 리셋을 모델링하지 않습니다(표에 「미지원」). 운영 달력도 없습니다.
- 공급 도달성 검사는 정적 검사입니다. 성공률 0이 아닌 콘텐츠의 반복 지급은 무한 공급으로 보므로, 기한 안에 충분한지는 시뮬레이션 결과(부족 인원)로 판단합니다.
- 허용 기준의 유보는 정보성 판정이므로 `growth compare`는 유보가 있어도 종료 코드 0입니다. 자동화에서는 JSON의 `verdict`·`complete`를 확인해야 합니다.
- 관측 중단 범위는 달성률·달성률 차이에만 적용합니다. 간격·잔고·시간 비중은 관측된 값으로 평가합니다(비교 실행은 관측 끝을 마지막 기한까지 잡으므로 대표 실행에는 관측 중단이 없습니다).
- 비교 명세의 참조(`reference`)는 기준 팩에 참조 오버레이·덮어쓰기만 적용합니다. `base.sets`에 공통 설정(예: 관측)을 넣었다면 참조에도 같은 덮어쓰기를 적어야 활동 호환 검사를 통과합니다.
- 공급 도달성 검사는 정적 검사입니다. 이후 조건이 「언젠가」 충족되는지만 보고, 기한 안에 충족되는지는 시뮬레이션의 선행 미해금 인원으로 판단합니다.
- 재현 메타데이터의 git 정보는 실행 환경에 git이 있을 때만 채워집니다. 없으면 `source_sha256`으로 코드 일치를 확인합니다.
