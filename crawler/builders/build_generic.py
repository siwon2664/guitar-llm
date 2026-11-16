"""data/specs_<brand>.csv → <brand>_specs.xlsx (models / specs / about) — Taylor·Yamaha·부티크 공용.

사용: python builders/build_generic.py <brand> <출력폴더>
"""
# 이 파일은 crawler/builders/ 안에 있음 → crawler/ 를 import 경로에 넣고, 상대 경로(data/, saved_html/ …)는 crawler/ 기준으로 맞춤
import os as _os, sys as _sys
from pathlib import Path as _Path
CRAWLER_DIR = _Path(__file__).resolve().parents[1]
_sys.path.insert(0, str(CRAWLER_DIR))
_os.chdir(CRAWLER_DIR)   # data/specs_*.csv 등을 crawler/ 기준으로 읽음
import csv
import collections
import re
import sys

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import spec_crawler as sc

INFO = {
    "taylor": ("Taylor", "taylorguitars.com 모델 페이지 (사이트맵의 /guitars/acoustic|electric/...)",
               "robots.txt를 지키며 6~9초 간격으로 수집, 스펙 표(div.spec-info)만 추출",
               "같은 모델의 연식·한정판 페이지가 따로 있어 모델명에 (2020) 등이 붙을 수 있음. 스펙이 8개 미만인 옛 페이지는 제외"),
    "yamaha": ("Yamaha", "usa.yamaha.com 시리즈별 specs.html (일렉·베이스·어쿠스틱·클래식·사일런트)",
               "robots.txt의 Crawl-delay 10초를 지키며 수집. 한 표에 여러 모델이 나란히 있는 구조",
               "이용약관: 개인·비상업 이용만 허용"),
    "tyler": ("James Tyler", "tylerguitars.com 모델 페이지", "robots.txt를 지키며 6~9초 간격으로 수집",
              "사이트에 스케일·너트 폭 같은 치수가 없음(모델별 옵션 위주). *_optional 필드는 주문 옵션"),
    "grosh": ("Don Grosh", "groshguitars.com 모델 페이지 'Standard Specifications'", "robots.txt를 지키며 6~9초 간격으로 수집",
              "기본 사양만 수집 (Custom Options 이하 제외)"),
    "chapman": ("Chapman", "chapmanguitars.com 모델 페이지", "robots.txt를 지키며 6~9초 간격으로 수집",
                "넥 두께는 프렛 높이 포함 값(사이트 표기)"),
    "charvel": ("Charvel", "charvel.com 제품 페이지 (sitemap.xml에서 모델당 1개 색상)",
                "브라우저로 직접 저장한 페이지(.mhtml)에서 스펙 표(th.spec-name)만 추출",
                "이용약관: 개인·비상업 정보 용도만. 단종돼 '제품 없음'이 뜬 페이지는 제외"),
    "gretsch": ("Gretsch", "gretschguitars.com 제품 페이지 (sitemap.xml에서 모델당 1개 색상)",
                "브라우저로 직접 저장한 페이지에서 스펙 표만 추출 (Charvel과 같은 FMIC 템플릿)",
                "사용자 크롬에는 빈 페이지가 와서 대부분 앱 내장 브라우저로 스펙 영역만 다시 받음. 단종(제품 없음) 페이지는 제외"),
    "jackson": ("Jackson", "jacksonguitars.com 제품 페이지 (Shopify)",
                "브라우저로 직접 저장한 페이지에서 스펙 영역(.product-specs-lists)만 추출",
                "이용약관: 펜더와 같음(개인·비상업). 스펙 영역이 없는 페이지는 제외"),
    "musicman": ("Ernie Ball Music Man", "music-man.com 모델 페이지 (/instruments/guitars|basses/<모델>)",
                 "브라우저로 직접 저장한 페이지에서 스펙 표(table.mm-instrument__spec-table)만 추출",
                 "모델 페이지 하나에 여러 마감이 함께 적혀 있음. 넥 폭은 너트 기준"),
    "epiphone": ("Epiphone", "gibson.com/products/epiphone-* (epiphone.com은 gibson.com으로 이전)",
                 "브라우저로 직접 저장한 페이지에서 스펙 영역만 추출 (Gibson과 같은 템플릿)",
                 "스펙 영역 없이 저장된 페이지는 앱 내장 브라우저로 스펙 영역만 다시 받음"),
    "schecter": ("Schecter", "schecterguitars.com 제품 페이지 (카테고리 페이지에서 링크 수집)",
                 "Crawl-delay 20초에 맞춰 링크 수집 → 브라우저로 직접 저장한 페이지에서 스펙 항목만 추출",
                 "이용약관: 개인 용도만. 렌더링 전에 저장된 페이지는 로딩 대기를 늘려 다시 저장"),
}
RANGE = {"scale_length": (500, 950), "nut_width": (25, 70), "fingerboard_radius": (150, 1000),
         "neck_depth_1st": (15, 28), "neck_depth_12th": (16, 30)}


def series_of(brand, r):
    slug = r["model_number"]
    if brand == "taylor":
        KW = [(r"gs-mini", "GS Mini"), (r"builders?-edition", "Builder's Edition"), (r"gold-label", "Gold Label"),
              (r"academy", "Academy"), (r"t5z", "T5z"), (r"t3", "T3"), (r"(^|-)(baby|bt|bbt)", "Baby Taylor"), (r"^be\d", "Builder's Edition"), (r"signature", "Artist Signature"),
              (r"(^|-)k\d\d", "Koa Series"), (r"(^|-)ps\d", "Presentation Series"), (r"(^|-)ad\d", "American Dream"),
              (r"(^|-)gt", "GT"), (r"(^|-)gte?(-|$)", "GT"), (r"legacy", "Legacy")]
        for pat, ser in KW:
            if re.search(pat, slug):
                return ser
        m = re.search(r"(?:^|-)(\d)\d\d", slug)
        return f"{m.group(1)}00 Series" if m else "Other"
    if brand == "yamaha":
        return r.get("series") or ""
    if brand in ("charvel", "gretsch", "jackson"):
        return r.get("series") or ""
    return ""


def gtype(brand, r):
    if r.get("guitar_type"):
        return r["guitar_type"]
    u = r["source_url"].lower()
    if "bass" in u or "/basses/" in u:
        return "Bass"
    if brand == "gretsch" and re.search(r"/gear/build/(acoustic|folk-and-bluegrass)/", u):
        return "Acoustic"
    if brand == "schecter":
        slug = u.rsplit("/", 1)[-1]
        if re.search(r"acoustic|orleans", slug):
            return "Acoustic"
        if re.search(r"^(stiletto|riot|model-t|j-[45]|p-[45]|cv-[45]|mvp|devil-4|ultra-(5-)?bass|stargazer[45]|stargazer12-bass|c-[45]-|"
                     r"sls-(elite|evil-twin)-[45]|reaper-[45]$|omen-extreme-[45]$|omen-elite-5|hellraiser-extreme-[45]|corsair-bass)", slug):
            return "Bass"
    if brand == "epiphone" and re.search(r"j-45|j-200|sj-200|hummingbird|dove|masterbilt|songmaker|ft-|pr-|el-capitan|l-00|aj-|ej-|texan|frontier|starling|acoustic", u):
        return "Acoustic"
    if brand == "taylor":
        return "Electric" if "/electric/" in u else "Acoustic"
    return "Electric"


def main(brand, out):
    sc.MM_FIELDS.update({"neck_width_12th", "neck_depth_1st", "neck_depth_12th"})
    name, src, how, note = INFO[brand]
    rs = list(csv.DictReader(open(f"data/specs_{brand}.csv", encoding="utf-8-sig")))
    key = lambda r: (r["source_url"], r["model"])   # Yamaha는 한 URL에 여러 모델
    cnt = collections.Counter(key(r) for r in rs)
    keep = {k for k, n in cnt.items() if n >= 8}
    rs = [r for r in rs if key(r) in keep and not r["source_url"].rstrip("/").endswith("/browse")]
    suspect = 0
    REN = {"top_material": "body_top", "back_material": "body_back", "side_material": "body_sides",
           "top_wood": "body_top", "back_side_wood": "body_back", "body_shape_name": "body_shape"}
    for r in rs:
        r["field"] = REN.get(r["field"], r["field"])
        r["brand"] = name
        r["series"] = series_of(brand, r)
        r["guitar_type"] = gtype(brand, r)
        r["value_mm"] = sc.value_to_mm(r["field"], r["value_raw"]) or r["value_mm"]
        if brand == "musicman":
            r["model"] = re.split(r"\s+[–-]\s+", r["model"])[0].strip()   # 'DarkRay II – Black, ... | Basses' → 'DarkRay II'
            if r["field"] == "nut_width":   # '1-5/8" (41.3 mm) at nut 2-9/16" (65.1 mm) at last fret' → 너트 값만
                head = re.split(r"at (?:the )?nut", r["value_raw"], flags=re.I)[0]
                r["value_mm"] = sc.value_to_mm("nut_width", head)
        r["note"] = ""
        if r["field"] in RANGE and r["value_mm"]:
            lo, hi = RANGE[r["field"]]
            try:
                bad = any(not lo <= float(x) <= hi for x in r["value_mm"].split("-"))
            except ValueError:
                bad = True
            if bad:
                r["note"] = "범위 밖 수치 — mm 환산 생략"; r["value_mm"] = ""; suspect += 1
    have = {(r["source_url"], r["model"]) for r in rs if r["field"] == "number_of_frets"}
    for r in list(rs):   # '24 Jumbo', '22 - High profile ...' → 프렛 수 따로 (Music Man·Schecter)
        if r["field"] == "fret_size" and (r["source_url"], r["model"]) not in have:
            m = re.match(r"\s*(\d{2})\b", r["value_raw"])
            if m:
                rs.append(dict(r, field="number_of_frets", value_raw=m.group(1), value_mm="", note="프렛 항목에서 숫자만 분리"))
                have.add((r["source_url"], r["model"]))
    F = ["brand", "series", "guitar_type", "model", "model_number", "category", "field", "value_raw", "value_mm",
         "note", "source_type", "source_url", "accessed"]
    rs.sort(key=lambda r: (r["guitar_type"], r["series"], r["model"], r["category"], r["field"]))
    with open(f"{out}/specs_{brand}.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=F, extrasaction="ignore"); w.writeheader(); w.writerows(rs)
    models = collections.OrderedDict()
    for r in rs:
        d = models.setdefault(key(r), {"model": r["model"], "series": r["series"], "type": r["guitar_type"],
                                                "model_number": r["model_number"], "url": r["source_url"]})
        d.setdefault(r["field"], r["value_raw"])
        if r["value_mm"]:
            d.setdefault(r["field"] + "_mm", r["value_mm"])
    cols = [("model", "모델"), ("series", "시리즈"), ("type", "종류"), ("model_number", "모델 ID"),
            ("body_shape", "바디 셰이프"), ("scale_length_mm", "스케일(mm)"), ("nut_width_mm", "너트 폭(mm)"),
            ("fingerboard_radius_mm", "지판 곡률(mm)"), ("neck_depth_1st_mm", "넥 두께 1F(mm)"),
            ("neck_depth_12th_mm", "넥 두께 12F(mm)"), ("number_of_frets", "프렛 수"), ("fret_size", "프렛"),
            ("neck_shape", "넥 셰이프"), ("body_material", "바디"), ("body_top", "탑"), ("body_back", "백"),
            ("body_sides", "사이드"), ("neck_material", "넥"), ("fingerboard_material", "지판"),
            ("nut_material", "너트 재질"), ("bracing_system", "브레이싱"), ("bridge_pickup", "브릿지 픽업"),
            ("middle_pickup", "미들 픽업"), ("neck_pickup", "넥 픽업"), ("pickup_configuration", "픽업 구성"),
            ("electronics", "일렉트로닉스"), ("controls", "컨트롤"), ("bridge", "브릿지"),
            ("tuning_machines", "튜너"), ("url", "출처")]
    cols = [c for c in cols if c[0] in ("model", "url") or any(c[0] in d for d in models.values())]
    wb = Workbook(); ws = wb.active; ws.title = "models"
    ws.append([c[1] for c in cols])
    for d in models.values():
        row = []
        for k, _ in cols:
            v = d.get(k, "")
            if k.endswith("_mm") or k == "number_of_frets":
                try: v = float(v)
                except (TypeError, ValueError): pass
            row.append(v)
        ws.append(row); ws.cell(ws.max_row, len(cols)).hyperlink = d["url"]
    style(ws, [40] + [14] * (len(cols) - 2) + [60])
    ws2 = wb.create_sheet("specs"); ws2.append(F)
    for r in rs:
        v = r["value_mm"]
        try: v = float(v)
        except ValueError: pass
        ws2.append([v if k == "value_mm" else r[k] for k in F])
    style(ws2, [10, 14, 10, 40, 18, 12, 24, 40, 10, 24, 10, 60, 11])
    ws3 = wb.create_sheet("about")
    tcnt = collections.Counter(d["type"] for d in models.values())
    for l in [["항목", "내용"], ["출처", src], ["수집 방법", how], ["수집일", rs[0]["accessed"] if rs else ""],
              ["범위", f"모델 {len(models)}개 (" + ", ".join(f"{k} {v}" for k, v in tcnt.most_common()) + ")"],
              ["참고", note], ["수치 이상", f"범위 밖 수치 {suspect}건 (mm 비움)"],
              ["단위", "value_raw는 사이트 원문, value_mm은 mm 환산"], ["용도", "개인·비상업 학습용. 복제·재배포 금지"]]:
        ws3.append(l)
    style(ws3, [12, 110], freeze=None)
    wb.save(f"{out}/{brand}_specs.xlsx")
    print(brand, len(models), "models", len(rs), "rows", dict(tcnt), "suspect", suspect)


def style(ws, widths, freeze="B2"):
    for c in ws[1]:
        c.font = Font(name="Arial", bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="305496")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for row in ws.iter_rows(min_row=2):
        for c in row: c.font = Font(name="Arial", size=10)
    for i, w in enumerate(widths, 1): ws.column_dimensions[get_column_letter(i)].width = w
    if freeze: ws.freeze_panes = freeze; ws.auto_filter.ref = ws.dimensions


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ".")
