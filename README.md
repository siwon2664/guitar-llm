# guitar_llm — 기타 스펙 AI 개인 프로젝트

기타 제조사 공식 사이트의 스펙만 모아 RAG 데이터셋을 만드는 개인·비상업 학습 프로젝트.

- `crawler/` 수집·파싱 코드와 브랜드별 URL 목록 (자세한 사용법은 `crawler/README.md`)
- `brands.md` 브랜드별 robots.txt·이용약관 조사 결과와 수집 방식
- `sources.md` 출처 정리

## 데이터는 여기 없음
수집한 스펙 데이터(csv/xlsx)는 각 사이트 약관상 재배포하지 않기 위해 이 저장소에서 제외했고,
구글 드라이브 `guitar_llm (AI 갠프 백업)` 폴더에 날짜별 zip으로 보관한다.
새 컴퓨터에서는 그 zip의 `data/` 폴더를 `crawler/data/`에, 엑셀은 프로젝트 루트에 풀면 된다.

## 새 컴퓨터 세팅
```
git clone https://github.com/siwon2664/guitar-llm.git
cd guitar-llm/crawler
python -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## 수집 현황 (2026-11-13)
| 방식 | 브랜드 |
|---|---|
| 브라우저 직접 저장(.mhtml) → `spec_crawler.py parse-html` | Fender, Gibson, PRS |
| 크롤링 (`spec_crawler.py crawl`, `yamaha_crawl.py`, `boutique_crawl.py`) | Suhr, Yamaha, Taylor, James Tyler, Don Grosh, Chapman |
| 브라우저 직접 저장 → `parse-html` → `build_generic.py` (2026-11-14) | Charvel 101, Jackson 240, Music Man 58, Schecter 351 |
| 일부만 수집, 나머지 다시 저장 필요 | Epiphone 88/304, Gretsch 2/183 — `open_batch.py --auto --load-wait 12` 로 다시 저장 |
