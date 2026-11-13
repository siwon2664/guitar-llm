# 브랜드별 수집 가능성 정리

조사일: 2026-11-10 (2026-11-13 갱신) · 기준: 공식 사이트의 robots.txt, AI 관련 정책 파일, 서버에서의 접근 여부, 이용약관

## 요약

| 구분 | 브랜드 |
|---|---|
| 수집 완료 — 직접 저장 | Fender, Gibson, PRS |
| 수집 완료 — 크롤링 | Suhr, Yamaha, Taylor, James Tyler, Don Grosh, Chapman |
| 직접 저장 필요 (봇 차단 또는 스펙이 JS로 로드) | Jackson, Charvel, Gretsch, Music Man, Epiphone(gibson.com) |
| 약관상 자동 수집 금지 → 크롤링 안 함 | ESP, Ibanez, Martin, Fodera |
| 페이지에 스펙 표 없음 | LSL, Luxxtone, Xotic (설명문·이미지 위주) |
| 확인 불가 | Schecter (JS 전용 사이트 — 약관·스펙 모두 서버에서 안 보임) |
| 제외 권장 | Zemaitis |
| 보류 (직접 확인 필요) | Mayones, SAITO |

### 2026-11-13 추가 조사
| 브랜드 | 사이트 | robots.txt | 이용약관 | 결과 |
|---|---|---|---|---|
| Jackson | jacksonguitars.com (Shopify, 펜더 계열) | 전부 허용 | 펜더와 같음: 개인·비상업 | 스펙이 JS로 로드돼 서버 HTML에 없음 → 브라우저 저장 필요 (`urls_jackson.txt` 251개) |
| ESP / LTD | espguitars.com | Crawl-delay 10 | "data mining, spiders, robots" 금지 | 크롤링 안 함 |
| Ibanez | ibanez.com | 없음 | "robot, spider, or scraper" 금지 | 크롤링 안 함 |
| Martin | martinguitar.com | 허용 | "robot, scraper or other automated device" 금지 | 크롤링 안 함 |
| Fodera | fodera.com (Shopify) | 허용 | Shopify 기본 약관에 "spider, crawl, or scrape" 금지 | 크롤링 안 함 |
| Yamaha | usa.yamaha.com | Crawl-delay 10 | 개인·비상업만 | 크롤링 완료 (10초 간격) |
| Taylor | taylorguitars.com | 허용 | 스크래핑 금지 조항 없음 (HTML/디자인 복제만 금지) | 크롤링 완료 |
| Tyler, Grosh, Chapman | Squarespace | 기본값 (AI 봇도 일반 규칙과 동일) | 약관 페이지 없음 | 크롤링 완료 |
| Charvel, Gretsch, Music Man | | | | 서버 접속 403 (봇 차단) |

## 상세

| 브랜드 | 공식 사이트 | 플랫폼 | robots.txt / AI 정책 | 상태·메모 |
|---|---|---|---|---|
| Fender | fender.com | Shopify | 제품 페이지 허용 | 약관: 개인·비상업만. Cloudflare 봇 차단 → parse-html 모드 |
| Gibson | gibson.com | Shopify | 제품 페이지 허용, 상단 안내문에 "자동 스크래핑 불허"(결제 맥락) | 약관: 개인·비상업, 복제·재배포 금지. 집 PC에서 429 → 천천히 |
| PRS | prsguitars.com | 자체 | `/prs-optout/`만 막음 | 연식별 이전 모델 페이지 있음. Cloudflare(서버) |
| Suhr | suhr.com | WordPress | 관리자·업로드 폴더만 막음 | sitemap 있음 (`wp-sitemap.xml`) |
| Schecter | schecterguitars.com | 자체 | 전부 허용, **Crawl-delay 20초** | 모델 수 많음 → 20초 간격이면 오래 걸림 |
| James Tyler | tylerguitars.com | Squarespace | 기본 설정, AI 봇 별도 차단 없음 | 부티크 — 모델 수 적음 |
| Don Grosh | groshguitars.com | Squarespace | 기본 설정, AI 봇 별도 차단 없음 | 부티크 — 모델 수 적음 |
| LSL | lslinstruments.com | Squarespace | 기본 설정, AI 봇 별도 차단 없음 | 부티크 — 모델 수 적음 |
| Luxxtone | luxxtoneguitars.com | Squarespace | 기본 설정, AI 봇 별도 차단 없음 | 부티크 — 모델 수 적음 |
| Chapman | chapmanguitars.com | Squarespace | 기본 설정, AI 봇 별도 차단 없음 | |
| Xotic | xotic.us | WordPress | robots.txt 없음 | 이펙터 회사 겸업 — 기타는 XSC/XTC 시리즈. 스펙이 Specs 표로 있음 |
| Fodera | fodera.com | Shopify | 제품 페이지 허용 | **베이스 전문** 브랜드 |
| Zemaitis | zemaitisguitars.com | 자체 | `llms.txt`에 **`Disallow-Training: /`** | AI 학습 사용을 명시적으로 거부 → 제외 권장 |
| Mayones | mayones.com | ? | AI 도구의 robots.txt 조회가 거절됨 | 규칙 원문 미확인. 브라우저로 robots.txt 직접 확인 필요 |
| SAITO | saitoguitars.com (추정) | ? | AI 도구의 접근이 robots.txt로 거절됨 | 공식 사이트 주소·규칙 미확인 |

## 진행 제안

1. **부티크 브랜드(Tyler, Grosh, LSL, Luxxtone, Xotic 등)는 모델이 10~30개 수준**이라
   크롤러를 브랜드마다 맞추는 것보다 페이지를 저장해서 `parse-html`로 처리하거나
   직접 표로 입력하는 게 더 빠를 수 있음
2. **Suhr, Schecter는 모델 수가 많아서** 크롤러 설정을 추가할 가치가 있음
3. Zemaitis는 AI 학습 거부를 명시했으니 데이터에 넣지 않음
4. Mayones, SAITO는 브라우저로 `사이트주소/robots.txt`를 열어 AI 봇 차단 여부를 확인한 뒤 결정
