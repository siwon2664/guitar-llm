"""Yamaha (usa.yamaha.com) 기타·베이스 스펙 수집.

Yamaha는 시리즈마다 specs.html 한 페이지에 여러 모델 스펙이 표 하나로 나란히 있음
(열 = 모델, 행 = 항목). 카테고리 → 시리즈 → specs.html 순서로 받는다.

robots.txt: Crawl-delay 10초 → PoliteSession이 자동으로 10초 이상 쉼.
이용약관: 개인·비상업 이용만 허용 → 이 데이터도 개인 학습용으로만.

사용:  python yamaha_crawl.py            (raw_html/yamaha 캐시 사용, data/specs_yamaha.csv 생성)
"""
# 이 파일은 crawler/collectors/ 안에 있음 → crawler/ 를 import 경로에 넣고, 상대 경로(data/, saved_html/ …)는 crawler/ 기준으로 맞춤
import os as _os, sys as _sys
from pathlib import Path as _Path
CRAWLER_DIR = _Path(__file__).resolve().parents[1]
_sys.path.insert(0, str(CRAWLER_DIR))
import csv
import datetime as dt
import hashlib
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

import spec_crawler as sc

sc.BRANDS["yamaha"] = {
    "name": "Yamaha", "base": "https://usa.yamaha.com",
    "url_keywords": [], "url_exclude": [], "other_brands": [],
    "model_re": r"(?!)", "url_model_re": None, "spec_css": None,
}
sc.set_brand("yamaha")

ROOT = "https://usa.yamaha.com/musical-instruments/guitars-basses-amps/products/"
CATEGORIES = {
    "electric-guitars": "Electric", "electric-basses": "Bass",
    "acoustic-guitars": "Acoustic", "classical-nylon-guitars": "Classical",
    "silent-guitar": "Silent Guitar",
}


def fetch(sess, url):
    cache = sc.RAW_DIR / (hashlib.md5(url.encode()).hexdigest() + ".html")
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    html = sess.get(url)
    cache.write_text(html, encoding="utf-8")
    return html


def series_links(html, cat):
    s = BeautifulSoup(html, "html.parser")
    out = []
    for a in s.find_all("a", href=True):
        h = a["href"].split("#")[0]
        m = re.search(rf"/products/{cat}/([a-z0-9-]+)/(?:index\.html)?$", h)
        if m and urljoin(ROOT, h) not in out:
            out.append(urljoin(ROOT, h))
    return out


def parse_specs(html):
    """표 → [(모델명, {label: value})]"""
    s = BeautifulSoup(html, "html.parser")
    t = s.select_one("table.js-table-spec-table") or s.find("table")
    if not t:
        return []
    rows = t.find_all("tr")
    head = [c.get_text(" ", strip=True).replace("delete item", "").strip() for c in rows[0].find_all(["th", "td"])]
    models = [h for h in head if h]
    n = len(models)
    data = [dict() for _ in models]
    for tr in rows[1:]:
        # 표 HTML이 행 안에 행이 들어간 형태라 바로 아래 셀만 읽음
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"], recursive=False)]
        if len(cells) < n + 1:
            continue
        label, vals = cells[-n - 1], cells[-n:]   # 앞쪽 섹션 칸(General/Body...)은 버림
        for i, v in enumerate(vals):
            if v and v not in ("-", "—"):
                data[i][label] = v
    return list(zip(models, data))


SPLIT = {  # '42/52.4 mm' 같은 두 값 항목 → 두 필드로
    "neck_width_at_0_fret_12th_fret": ("nut_width", "neck_width_12th"),
    "thickness_at_1st_fret_12th_fret": ("neck_depth_1st", "neck_depth_12th"),
}


def to_rows(model, specs, series, gtype, url, today):
    out = {}
    for label, value in specs.items():
        f = sc.to_field(label)
        f = re.sub(r"_+", "_", f)
        if re.match(r"neck_width_(at_)?(0|nut)", f):
            f = "neck_width_at_0_fret_12th_fret"
        if re.match(r"thickness_(at_)?1st", f):
            f = "thickness_at_1st_fret_12th_fret"
        if f in SPLIT:
            m = re.match(r"\s*([\d.]+)\s*/\s*([\d.]+)\s*mm", value)
            if m:
                out[SPLIT[f][0]] = m.group(1) + " mm"
                out[SPLIT[f][1]] = m.group(2) + " mm"
                continue
        if f in sc.SKIP_LABELS or not value:
            continue
        out.setdefault(f, sc.clean(value))
    p = {"name": model, "model_number": model, "series": series, "specs": out, "url": url}
    rows = sc.product_to_rows(p, today)
    for r in rows:
        r["guitar_type"] = gtype
    return rows


def main():
    sc.MM_FIELDS.update({"neck_width_12th", "neck_depth_1st", "neck_depth_12th"})
    sc.RAW_DIR.mkdir(parents=True, exist_ok=True)
    sess = sc.PoliteSession()
    today = dt.date.today().isoformat()
    all_rows, seen = [], set()
    for cat, gtype in CATEGORIES.items():
        try:
            links = series_links(fetch(sess, ROOT + cat + "/"), cat)
        except Exception as e:
            sc.log(f"{cat} 실패: {e}")
            continue
        sc.log(f"{cat}: 시리즈 {len(links)}개")
        queue = list(links)
        while queue:
            link = queue.pop(0)
            url = link.rstrip("/") + "/specs.html"
            try:
                models = parse_specs(fetch(sess, url))
            except Exception as e:
                sc.log(f"  실패 {url}: {e}")
                continue
            series = link.rstrip("/").split("/")[-1]
            if not models:   # FG 시리즈처럼 하위 시리즈(fg-800, fg-9...)로 나뉜 경우
                sub = [urljoin(ROOT, a["href"].split("#")[0]) for a in
                       BeautifulSoup(fetch(sess, link), "html.parser").find_all("a", href=True)
                       if re.search(rf"{re.escape(link.split('.com')[-1].rstrip('/'))}/[a-z0-9-]+/?(#.*)?$", a["href"])]
                sub = [x for x in dict.fromkeys(sub) if x not in queue]
                if sub:
                    sc.log(f"  {series}: 하위 시리즈 {len(sub)}개")
                    queue = sub + queue
                    continue
            for model, specs in models:
                key = (model, series)
                if key in seen or len(specs) < 5:
                    continue
                seen.add(key)
                all_rows += to_rows(model, specs, series, gtype, url, today)
            sc.log(f"  {series}: 모델 {len(models)}개")
    fields = sc.FIELDS + ["guitar_type"]
    with open(sc.OUT_CSV, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(all_rows)
    sc.log(f"끝. 모델 {len(seen)}개, {len(all_rows)}행 → {sc.OUT_CSV}")


if __name__ == "__main__":
    main()
