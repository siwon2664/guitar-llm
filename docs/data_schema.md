# 데이터 형식

수집 결과는 브랜드별 `crawler/data/specs_<brand>.csv` 하나씩이다 (UTF-8 with BOM, 엑셀에서 바로 열림).
**long format**: 한 행 = 한 모델의 한 항목. 모델 하나가 보통 25~45행이다.

## 컬럼

| 컬럼 | 설명 | 예 |
|---|---|---|
| `brand` | 브랜드 | `Fender` |
| `sub_brand` | (Fender만) 같은 사이트에서 파는 하위 브랜드 | `Squier` |
| `series` | 시리즈·라인. 사이트 표기 또는 모델 ID에서 추정 | `Player II`, `800 Series` |
| `guitar_type` | `Electric` / `Acoustic` / `Bass` / `Classical` 등 | `Electric` |
| `model` | 모델명 (페이지 제목 기준) | `Player II Stratocaster` |
| `model_number` | 제조사 모델 번호, 없으면 URL slug | `0140512530` |
| `category` | 항목 분류: `body`, `neck`, `electronics`, `hardware`, `strings`, `other` | `neck` |
| `field` | 통일한 항목명 (snake_case) | `nut_width` |
| `value_raw` | 사이트 원문 그대로 | `1.650" (42 mm)` |
| `value_mm` | 길이 항목이면 mm로 환산, 범위면 `a-b` | `42` |
| `option` | (Suhr) 원문에 선택지가 있으면 `Y` | `Y` |
| `note` | 가공 메모 (범위 밖 수치로 mm 생략 등) | |
| `source_type` | 출처 종류 | `official_site` |
| `source_url` | 원래 페이지 주소 | |
| `accessed` | 수집일 | `2026-11-12` |

## 주요 항목명

| field | 뜻 | mm 환산 |
|---|---|---|
| `scale_length` | 스케일 | ✅ |
| `nut_width` | 너트 폭 | ✅ |
| `fingerboard_radius` | 지판 곡률 (컴파운드면 `a-b`) | ✅ |
| `neck_depth_1st`, `neck_depth_12th` | 1·12프렛 넥 두께 | ✅ |
| `neck_shape` | 넥 셰이프 | |
| `number_of_frets`, `fret_size` | 프렛 수, 프렛 규격 | |
| `body_material`, `body_top`, `body_back`, `body_sides` | 바디 재질 | |
| `neck_material`, `fingerboard_material`, `nut_material` | 넥·지판·너트 재질 | |
| `bridge_pickup`, `middle_pickup`, `neck_pickup`, `pickup_configuration` | 픽업 | |
| `controls`, `switching` | 컨트롤, 스위치 | |
| `bridge`, `tuning_machines`, `hardware_finish` | 하드웨어 | |

항목명 통일 규칙은 `crawler/spec_crawler.py`의 `FIELD_ALIASES`(동의어 → 표준명)와 `CATEGORY_MAP`(항목 → 분류)에 있다.

## 단위 변환 규칙

- mm 표기가 같이 있으면 mm 값을 그대로 쓴다.
- 인치 표기: `25.5"`, `25-1/2"`, `1 11/16"`, `.104"` → mm (×25.4)
- 범위·컴파운드: `9.5"-14"` → `241.3-355.6`
- 범위 점검(mm): 스케일 500–900, 너트 폭 25–60, 지판 곡률 150–1000, 넥 두께 15–30. 벗어나면 `value_mm`을 비우고 `note`에 표시한다.

## 엑셀 (`exports/<brand>_specs.xlsx`)

`crawler/builders/`가 csv로 만드는 보기용 파일.

- `models`: 모델 1행, 주요 항목을 열로 펼친 표
- `specs`: csv와 같은 long format
- `about`: 출처, 수집 방법, 수집일, 범위, 주의사항
