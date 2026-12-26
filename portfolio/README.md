# 제출용 웹 데모

설치 없이 여는 정적 화면 두 장이다. 서버가 없고, 입력한 값은 이 브라우저에만 남는다.

- **강화 설계**(`index.html`, 첫 화면): 본편의 「강화 설계」와 같은 화면이다. 확률·비용·보정값을 고치면 브라우저가 바로 다시 계산한다. 1,000명 성장 경로 결과는 미리 돌린 설정과 똑같을 때만 붙고, 값을 바꾸면 「단계 계산 완료 / 성장 경로 미실행」이 된다.
- **성장 흐름 비교**(`flow.html`): 52차 결과를 미리 계산한 값으로 살펴본다. 예전 주소(`#raid`, `#stone`, `#time`, `#route=…`)로 들어오면 이 화면으로 넘어간다.

기존 도구 화면·엑셀·실험은 바꾸지 않는다.

## 폴더

| 파일 | 하는 일 |
|---|---|
| `build.py` | `docs/52-money-flow/`의 결과 엑셀·보고서와 원본 엑셀 3개를 읽어 공개할 집계값만 `site/data/demo.json`으로 만든다. 원본 해시와 커밋은 `site/data/build.json`에 남긴다 |
| `build.py`(강화) | 본편 `/api/enhance/base`와 같은 처음 입력을 `site/data/enhance.json`으로, `docs/53-enhance-design/path.json`을 그대로 `site/data/path.json`으로 옮기고, 본편 화면 파일 `enhance_ui.js`·`enhance_ui.css`를 복사한다. 원본 해시나 처음 안의 경로 결과가 맞지 않으면 멈춘다 |
| `site/enhance_calc.js` | 브라우저 안의 단계 계산. 본편의 `growthsim/enhance.py`와 같은 식이며 시험이 둘을 대조한다 |
| `labels.json` | 조건과 재화의 쉬운 이름, 질문 문장. 결과 숫자를 적으면 빌드가 멈춘다 |
| `site/` | 배포할 폴더. `build.py`의 `ALLOW`에 적은 파일만 있어야 한다 |
| `fonts.py`, `fonts.json` | 화면에 쓰는 글자만 담은 글꼴을 만드는 개발용 스크립트와 그 기록 |

## 만들고 확인하기

```bash
python portfolio/build.py
```

```bash
python portfolio/build.py --check
```

```bash
python -m http.server 8800 --directory portfolio/site
```

브라우저에서 `http://127.0.0.1:8800/`을 연다. 파일을 직접 두 번 눌러 열면 브라우저가 자료 읽기를 막는다.

시험은 `python -m unittest tests.test_portfolio`로 돌린다. 원본 엑셀을 다른 읽기 도구(openpyxl)로 따로 읽어 621행을 대조하고,
38개 조합을 브라우저에서 모두 열어 화면 글자를 원본 값과 비교한다. 강화 설계는 본편과 같은 동선(`tests/browser/enhance_steps.js`)을 손으로 적은 값으로 확인한다.

`enhance_ui.js`·`enhance_ui.css`와 `data/`의 파일은 여기서 고치지 않는다. 본편 파일을 고친 뒤 `build.py`를 다시 돌린다.

화면 문구를 바꿔 「글꼴에 없는 글자」 시험이 실패하면 `fonts.py`를 다시 돌린다.
글꼴 원본은 Hahmlet과 Noto Sans KR(둘 다 SIL Open Font License)이며 허락서를 `site/fonts/`에 함께 둔다.

## 배포

`.github/workflows/portfolio-pages.yml`은 사람이 직접 실행할 때만 돈다. 저장소 주인이 한 번 해야 하는 일은 두 가지다.

1. 이 브랜치를 기본 브랜치(`main`)에 병합한다. GitHub는 기본 브랜치에 있는 수동 워크플로만 실행 단추를 보여 준다.
2. 저장소의 Settings > Pages > Source를 「GitHub Actions」로 바꾼다.

그다음 Actions > portfolio-pages > Run workflow를 누르면 원본 대조를 마친 허용 목록 파일만 올라간다. 주소는 실행 결과의 `deploy` 칸에 나온다.

## 화면에서 지키는 것

- 차이는 두 중앙값의 차이다. 개인별로 아낀 시간의 평균이 아니다.
- 실제 거래량은 보고서에 표가 있는 조건에만 보인다. 다른 조건은 「기준안 120분의 수급 구조」라고 적고 기준안 숫자를 옮겨 적지 않는다.
- 시작 조건(일반 육성·영웅의 길 완료·영웅의 도약)끼리는 빠르기를 비교하지 않는다.
- 미도달, 집계 없음, 0을 따로 적는다. 경과일 P95는 원본에 없어 보이지 않는다.
