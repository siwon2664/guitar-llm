# crawler/ — 기타 스펙 수집기

제조사 공식 사이트의 기타 제품 페이지에서 **스펙 표의 "항목: 값"만** 뽑아 `data/specs_<brand>.csv`로 저장한다.
CSV 형식은 [`docs/data_schema.md`](../docs/data_schema.md), 브랜드별 수집 방식은 [`docs/brands.md`](../docs/brands.md) 참고.

모든 명령은 **`crawler/` 폴더에서** 실행한다. `--brand`는 항상 서브커맨드 **앞에** 쓴다.

```powershell
cd crawler
```

## 파일

| 경로 | 내용 |
|---|---|
| `spec_crawler.py` | 본체. 브랜드 설정(`BRANDS`), 스펙 파서, 항목명 통일, 단위 변환, `discover`/`refine`/`crawl`/`parse-html`/`extract-links` 명령 |
| `parse_saved.py` | 브라우저로 저장한 페이지를 일괄 파싱 (빈 페이지·'제품 없음'·중복 건너뜀) |
| `collectors/yamaha_crawl.py` | Yamaha: 시리즈별 `specs.html` 한 표에 여러 모델 |
| `collectors/boutique_crawl.py` | James Tyler, Don Grosh, Chapman: 본문 글 형식 스펙 |
| `builders/build_generic.py` | csv → 엑셀 (Taylor, Yamaha, 부티크, Charvel, Jackson, Schecter 등) |
| `builders/build_fender.py`, `build_gibson.py`, `build_suhr.py` | 브랜드 전용 엑셀 빌더 |
| `tools/open_batch.py` | URL 목록을 브라우저 탭으로 열고 저장을 돕는 도구 (봇 차단 사이트용) |
| `tools/check_missing.py` | URL 목록과 저장한 파일을 대조 (누락·중복·잘린 파일) |
| `urls/urls_<brand>.txt` | 수집 대상 URL 목록 |

자동 생성되고 저장소에 올라가지 않는 폴더: `data/`, `raw_html/`(크롤링 캐시), `saved_html/`(브라우저 저장본), `browser_raw/`.

## 지키는 규칙

- robots.txt에서 막힌 경로는 요청하지 않고, `Crawl-delay`가 있으면 그 이상 쉰다 (기본 6~9초).
- 봇 차단 페이지(Cloudflare 챌린지)나 429를 받으면 **우회하지 않고 멈춘다.**
- 스펙 항목만 저장한다. 설명글·이미지·가격·리뷰는 저장하지 않는다.

## 1. 크롤링이 되는 사이트

```powershell
python spec_crawler.py --brand suhr discover          # sitemap → urls/urls_suhr.txt
python spec_crawler.py --brand suhr crawl --max-pages 100
python collectors/yamaha_crawl.py
python collectors/boutique_crawl.py tyler             # tyler | grosh | chapman
```

- 이미 수집한 URL은 건너뛰어서 여러 번 나눠 실행해도 된다.
- 받은 HTML은 `raw_html/<brand>/`에 캐시돼서, 파서를 고친 뒤 다시 돌려도 사이트에 재요청하지 않는다.
- `refine`: `spec_crawler.py`의 제외 단어를 고친 뒤 sitemap을 다시 받지 않고 `urls_<brand>_all.txt`에서 목록만 다시 만든다.

## 2. 봇 차단 사이트: 브라우저로 저장해서 파싱

```powershell
python tools/open_batch.py --brand jackson            # 탭을 10개씩 열어줌 → Ctrl+S "웹페이지, 단일 파일"(.mhtml)
python tools/open_batch.py --brand jackson --status   # 진행 상황
python tools/check_missing.py --brand jackson         # 누락·중복 확인
python tools/open_batch.py --brand jackson --to-html  # .mhtml → .html
python parse_saved.py jackson                          # → data/specs_jackson.csv
```

`saved_html/<brand>/`에 브랜드별로 나눠 저장한다. 사람이 직접 연 페이지를 저장하는 거라 차단을 우회하는 게 아니다.

시리즈 목록 페이지를 저장해 뒀다면, 거기서 제품 링크를 모아 URL 목록에 더할 수 있다.

```powershell
python spec_crawler.py --brand prs extract-links saved_html\prs_lists
```

## 3. 엑셀 만들기

```powershell
python builders/build_generic.py taylor ..\exports    # 출력 폴더는 crawler\ 기준 경로
python builders/build_suhr.py ..\exports
```

## 브랜드별 메모

- **Gibson**: 한 모델이 색상별로 별도 페이지라 `refine`이 URL 끝 색상 단어를 떼서 모델당 1개만 남긴다. Certified Vintage는 실물마다 달라서 합치지 않는다.
- **Fender**: Squier 제품도 같은 사이트에서 팔아서, `products.json`의 vendor로 하위 브랜드를 나눈다. Mod Shop 커스터마이저 페이지는 스펙 표가 없어 제외.
- **PRS**: 모델 번호가 없어 URL slug(`custom_24_2022`)를 모델 ID로 쓴다. 연식이 붙은 페이지는 그 연식 사양.
- **Suhr**: 한 항목에 "A or B" 선택지가 있으면 `option=Y`. 넥 셰이프 표기에서 1·12프렛 두께를 따로 뽑는다.
- **Yamaha**: 표 HTML이 행 안에 행이 들어간 형태라 바로 아래 셀만 읽는다. FG 시리즈는 하위 시리즈로 한 번 더 들어간다.
- **Epiphone, Gretsch**: 사용자 크롬에서 저장하면 스펙 영역이 빈 채로 저장돼서, 앱 내장 브라우저로 스펙 영역만 다시 모았다 (`browser_raw/`).
