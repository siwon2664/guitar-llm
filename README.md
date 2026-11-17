# guitar-llm — 기타 스펙 Q&A AI (개인 프로젝트)

> Collects official guitar specs from 15 manufacturers (≈2,500 models) and answers spec questions with a local RAG pipeline (BGE-M3 + Qwen). Personal, non-commercial study project.

기타 제조사 **공식 사이트의 스펙만** 모아 정규화하고, 로컬 RAG(검색 증강 생성)로
"Player II Stratocaster 너트 폭은?", "넥 두께 21mm 이하인 HSS 스트랫" 같은 질문에 **원문 근거와 함께 정확한 숫자로** 답하는 AI를 만든다.

## 현황 (2026-11-17)

| 단계 | 상태 |
|---|---|
| 데이터 수집 | ✅ 15개 브랜드 · 2,511개 모델 · 약 8만 행 |
| 정규화 (항목명 통일, 인치→mm) | ✅ |
| RAG (임베딩 검색 + SQL + Qwen) | ✅ 기본 버전 — [`rag/`](rag/README.md) |
| 성능 평가 | 🔄 1단계(검색) 완료: Recall@5 99.7%, Hit@1 95.7% — [`docs/evaluation.md`](docs/evaluation.md) |

| 브랜드 | 모델 수 | 수집 방식 |
|---|---:|---|
| Fender | 230 | 브라우저 저장(.mhtml) → 파싱 |
| Gibson | 243 | 브라우저 저장(.mhtml) → 파싱 |
| PRS | 99 | 브라우저 저장 → 파싱 |
| Epiphone | 299 | 브라우저 저장 + 앱 내장 브라우저로 스펙 영역 재수집 |
| Gretsch | 172 | 브라우저 저장 + 앱 내장 브라우저로 스펙 영역 재수집 |
| Jackson | 247 | 브라우저 저장 → 파싱 |
| Charvel | 101 | 브라우저 저장 → 파싱 |
| Schecter | 351 | 브라우저 저장 → 파싱 |
| Music Man | 59 | 브라우저 저장 → 파싱 |
| Suhr | 61 | 크롤링 (robots.txt 준수, 6~9초 간격) |
| Yamaha | 212 | 크롤링 (Crawl-delay 10초) |
| Taylor | 362 | 크롤링 |
| James Tyler | 21 | 크롤링 |
| Don Grosh | 23 | 크롤링 |
| Chapman | 31 | 크롤링 |

브랜드별 robots.txt·이용약관 조사와 수집 방식을 정한 근거는 [`docs/brands.md`](docs/brands.md)에 있다.

## 동작 구조

```
 제조사 공식 사이트
        │  ① 수집: robots.txt 허용 + 약관상 문제없는 곳만 크롤링,
        │          봇 차단 사이트는 브라우저로 직접 저장한 페이지만 파싱
        ▼
 crawler/  ── spec_crawler.py (브랜드별 스펙 영역 파서)
        │  ② 정규화: 항목명 통일(FIELD_ALIASES), 분수 인치 → mm, 이상치 표시
        ▼
 data/specs_<brand>.csv   (long format: 모델 × 항목 1행)
        │  ③ RAG
        ▼
 모델 단위 문서 ─ BGE-M3 임베딩(의미+키워드 하이브리드 검색)
 SQLite        ─ "너트 폭 43mm 이상" 같은 숫자 조건 조회
        ▼
 Qwen (로컬, RTX 3060 12GB) ─ 검색된 스펙만 근거로 답변
```

## 데이터 수집 원칙

- **robots.txt를 지킨다.** 막힌 경로는 요청하지 않고, `Crawl-delay`가 있으면 그 이상 쉰다.
- **이용약관이 로봇·스크래퍼를 금지한 사이트는 크롤링하지 않는다.** (ESP, Ibanez, Martin, Fodera)
- **봇 차단(Cloudflare, 429)을 우회하지 않는다.** 차단되면 멈추고, 사람이 브라우저로 연 페이지를 저장해서 파싱한다.
- **스펙 항목만 저장한다.** 설명문·이미지·가격·리뷰는 저장하지 않는다.
- **데이터는 재배포하지 않는다.** 수집 데이터(csv/xlsx)와 원본 HTML은 이 저장소에 포함하지 않는다.

## 폴더 구조

```
guitar-llm/
├── README.md
├── requirements.txt
├── docs/
│   ├── brands.md         브랜드별 robots.txt·약관 조사와 수집 방식
│   ├── sources.md        출처
│   ├── data_schema.md    CSV 컬럼·항목명·단위 규칙
│   ├── evaluation.md     성능 평가 기록 (버전별 점수와 분석)
│   └── decisions.md      설계 결정 기록 (왜 RAG인지, 왜 BGE-M3인지 …)
├── crawler/
│   ├── spec_crawler.py   수집기 본체: 브랜드 설정, 파서, 단위 변환, 크롤링/파싱 명령
│   ├── parse_saved.py    브라우저로 저장한 페이지 일괄 파싱
│   ├── collectors/       사이트 구조가 특이한 브랜드용 수집기 (Yamaha, 부티크)
│   ├── builders/         csv → 브랜드별 엑셀(models/specs/about) 생성
│   ├── tools/            저장 보조(open_batch), 누락 점검(check_missing)
│   └── urls/             브랜드별 수집 대상 URL 목록
├── rag/                  임베딩·검색·답변, 평가 (eval_retrieval.py, eval/history.csv)
└── scripts/
    └── setup_home.ps1    새 PC 세팅 (가상환경 + 패키지 + 데이터 복원)
```

로컬에만 있고 저장소에는 올라가지 않는 폴더: `crawler/data/`(수집 결과), `crawler/saved_html/`·`raw_html/`·`browser_raw/`(원본 페이지), `exports/`(엑셀), `references/`(카탈로그 PDF), `backups/`.

## 실행

```powershell
git clone https://github.com/siwon2664/guitar-llm.git
cd guitar-llm
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

새 Windows PC라면 `scripts\setup_home.ps1` 한 번으로 가상환경, 패키지, 구글 드라이브 백업 데이터 복원까지 끝난다.

수집·파싱·엑셀 생성 명령은 [`crawler/README.md`](crawler/README.md), 질문하기와 평가는 [`rag/README.md`](rag/README.md) 참고.

## 어려웠던 점

- **브랜드마다 다른 스펙 표기.** `Neck Wood` / `Neck Material` / `Neck`, `Fretboard` / `Fingerboard` 같은 동의어를 항목 사전(`FIELD_ALIASES`)으로 통일했다.
- **단위 변환.** `25-1/2"`, `1 11/16"`, `.104"`, `9"-12" Compound`, `42/52.4 mm` 같은 표기를 모두 mm로 바꾸고, 범위를 벗어난 값(사이트 오기)은 비우고 표시했다.
- **봇 차단 사이트.** 우회하지 않고, 브라우저로 직접 저장한 `.mhtml`에서 원래 주소(`Snapshot-Content-Location`)를 읽어 파싱하는 경로를 만들었다.
- **한 페이지에 여러 모델 / 한 모델에 여러 페이지.** Yamaha는 표 하나에 모델이 나란히 있고, Gibson은 색상별로 페이지가 나뉘어 있어 각각 맞춰 처리했다.

## 라이선스

코드는 MIT. 수집 데이터는 각 제조사 소유이며 이 저장소에 포함하지 않는다.
