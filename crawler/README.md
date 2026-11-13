# 기타 스펙 수집기 (개인 학습용)

제조사 공식 사이트의 기타 제품 페이지에서 **스펙 표의 "항목: 값"만** 모아 CSV로 저장해.
지원 브랜드: `fender`, `gibson`, `prs`

결과 형식은 `guitar_specs_pilot.csv`와 같고, `accessed`(수집일) 열이 하나 더 있어.

## 지키는 규칙

- robots.txt에서 막힌 경로는 요청하지 않음
- 요청 사이 6~9초 대기, 한 번 실행에 최대 50페이지 (`--max-pages`로 조절)
- 봇 차단 페이지(Cloudflare 챌린지)나 429 응답을 받으면 **우회하지 않고 즉시 멈춤**
- 설명글·이미지·가격·리뷰는 저장하지 않음
- `raw_html/`과 `data/`는 비공개로 두기 (`.gitignore`에 포함)
- 두 회사 약관 모두 **개인·비상업 용도만** 허용 → 데이터셋 공개 배포·수익화 금지

## 설치 (Windows)

```powershell
cd C:\Users\siwon\Documents\Project\guitar_llm\crawler
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 실행 순서

`--brand`는 항상 서브커맨드 **앞에** 써.

### 1) URL 목록 만들기

```powershell
python spec_crawler.py --brand gibson discover
python spec_crawler.py --brand fender discover
```

sitemap에서 기타 제품 URL을 골라 두 파일로 저장해.

- `urls_<brand>_all.txt`: 기타로 보이는 전체 목록 (보관용)
- `urls_<brand>.txt`: 실제로 수집할 목록. 다른 브랜드(Epiphone 등), 굿즈, 왼손잡이 모델, 색상만 다른 중복을 뺀 것

막히면 브라우저에서 제품 페이지 주소를 그 파일에 한 줄씩 직접 붙여넣어도 돼.

#### 목록만 다시 정리하기 (사이트 요청 없음)

```powershell
python spec_crawler.py --brand gibson refine
```

`spec_crawler.py`의 제외 단어 목록(`url_exclude`, `other_brands`)을 고친 뒤 이걸 실행하면,
sitemap을 다시 받지 않고 `urls_<brand>_all.txt`에서 수집 목록을 새로 만들어.

Gibson은 수집 순서를 **일반 라인업 → 커스텀숍 → 빈티지 실물(Certified Vintage) → MOD 컬렉션**으로 정렬해둬서,
`--max-pages`로 나눠 돌리면 중요한 모델부터 쌓여.

### 2) 스펙 수집

```powershell
python spec_crawler.py --brand gibson crawl --max-pages 20
```

- 이미 수집한 URL은 건너뛰니까 여러 번 나눠 실행해도 돼
- 받은 HTML은 `raw_html/<brand>/`에 캐시돼서, 파서를 고친 뒤 다시 돌려도 사이트에 재요청하지 않아
- 결과: `data/specs_<brand>.csv`

### 3) 차단됐을 때: 직접 저장한 HTML 파싱

1. 브라우저로 제품 페이지를 열고 `Ctrl+S` → 형식 **"웹페이지, HTML만"** 으로 `saved_html/` 폴더에 저장
2. 실행:

```powershell
python spec_crawler.py --brand fender parse-html saved_html
```

사람이 직접 연 페이지를 저장하는 거라 차단을 우회하는 게 아니야.
브랜드가 섞이지 않게 `saved_html\prs`처럼 브랜드별 폴더로 나눠줘.

### 4) sitemap이 막혔을 때: 목록 페이지에서 URL 뽑기

시리즈별 모델 목록 페이지(예: PRS의 Core, SE Series)를 브라우저로 저장한 뒤:

```powershell
python spec_crawler.py --brand prs extract-links saved_html\prs_lists
```

페이지 안의 제품 링크를 모아 `urls_<brand>.txt`에 추가해 (기존 목록과 합치고 중복 제거).
모델 페이지를 저장한 폴더에 돌려도 "이전 연식 보기" 같은 링크가 같이 모여.

## 브랜드별 상태

| 브랜드 | 사이트 접근 | 파서 검증 |
|---|---|---|
| Gibson | 제품 페이지 정상 접근 | 실제 페이지(Les Paul Standard 50s)로 검증 완료 — 33개 항목 |
| Fender | Cloudflare 봇 차단 (서버에서 막힘) | 실제 페이지로 **미검증** |
| PRS | Cloudflare 봇 차단 (서버에서 막힘, 집 PC는 미확인) | 공개된 스펙 표 형식으로 맞춤, 실제 HTML로는 **미검증** |

## PRS 참고

- robots.txt는 `/prs-optout/`만 막고 전부 허용. 이용약관 페이지는 찾지 못했어
- 모델 번호가 없어서 URL의 slug(`custom_24_2022`)를 모델 ID로 써
- `custom_24_2022`처럼 연식이 붙은 페이지는 그 연식의 이전 사양이야. `model_year` 항목에 연식이 들어가고, 현행 페이지는 `current`
- 색상은 한 페이지 안에 다 있어서 색상 중복 문제가 없어

- Gibson은 페이지의 스펙 영역(`specifications-content`)만 읽어서 가격·리뷰가 섞이지 않아
- Fender는 처음 실행할 때 로그에 `⚠ 스펙이 거의 없음`이 뜨면, 그 페이지 HTML을 저장해서 보내줘. 파서를 맞춰줄게

## Gibson 참고

- 한 모델이 색상별로 별도 제품 페이지라, `refine`이 URL 끝의 색상 단어를 떼고 모델당 1개만 남겨.
  색상 이름이 모델 단어(숫자, standard, classic 등)와 겹치면 안 합쳐지는 경우가 있어서 완벽하진 않아
- Certified Vintage는 한 대씩 다른 실물 빈티지라 합치지 않아
- robots.txt 상단 안내문에 "자동 스크래핑 불허" 문구가 결제(checkout) 맥락으로 들어 있어.
  규칙상 제품 페이지는 허용이지만, 해석이 애매하니 **적은 양을 천천히** 받는 걸 지켜줘

## 파일 구성

| 파일 | 내용 |
|---|---|
| `spec_crawler.py` | 수집기 본체 |
| `urls_gibson.txt`, `urls_fender.txt` | 수집할 제품 URL 목록 (예시 포함) |
| `requirements.txt` | 필요한 패키지 |
| `raw_html/` | 받은 HTML 캐시 (자동 생성, 공개 금지) |
| `data/specs_<brand>.csv` | 결과 (자동 생성) |
| `fender_crawler.py` | 이전 버전. 지워도 돼 |
