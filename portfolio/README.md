# 제출용 웹 데모

채용 담당자가 설치 없이 링크 하나로 52차 결과를 살펴보는 정적 화면이다. 미리 계산한 결과만 보여 주고, 화면에서 새로 시뮬레이션하지 않는다.
기존 도구 화면·엑셀·실험은 바꾸지 않는다.

## 폴더

| 파일 | 하는 일 |
|---|---|
| `build.py` | `docs/52-money-flow/`의 결과 엑셀·보고서와 원본 엑셀 3개를 읽어 공개할 집계값만 `site/data/demo.json`으로 만든다. 원본 해시와 커밋은 `site/data/build.json`에 남긴다 |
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
38개 조합을 브라우저에서 모두 열어 화면 글자를 원본 값과 비교한다.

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
