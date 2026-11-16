"""saved_html/<brand>/*.html (open_batch.py --to-html 결과) → data/specs_<brand>.csv

spec_crawler.py parse-html 과 같지만
- 렌더링 전에 저장된 빈 페이지, '제품 없음' 페이지, 스펙 영역이 없는 페이지는 건너뛰고 개수를 보여줌
- 원래 주소는 같은 이름의 .mhtml 맨 앞(Snapshot-Content-Location)에서 읽음
- 같은 URL을 두 번 저장한 경우 하나만 씀
끝나면: python builders/build_generic.py <brand> data  → data/<brand>_specs.xlsx
"""
import sys, glob, os, re, datetime as dt, collections
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))   # saved_html/, data/ 는 crawler/ 기준
brand = sys.argv[1]; sys.argv = ['x']   # 사용: python parse_saved.py <brand>
import spec_crawler as sc
sc.set_brand(brand)
import csv
if sc.OUT_CSV.exists():
    with sc.OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f: csv.DictWriter(f, fieldnames=sc.FIELDS).writeheader()
st = collections.Counter(); low = []; seen = set()
for h in sorted(glob.glob(f"saved_html/{brand}/*.html")):
    html = open(h, encoding='utf-8', errors='ignore').read()
    m = h[:-5] + ".mhtml"; url = ""
    if os.path.exists(m):
        head = open(m, 'rb').read(3000).decode('utf-8', 'ignore')
        mm = re.search(r'Snapshot-Content-Location:\s*(\S+)', head); url = mm.group(1) if mm else ""
    if len(html) < 5000: st['blank'] += 1; continue
    if 'products-not-found' in html[:20000] or re.search(r'<title>[^<]*not.found', html, re.I): st['notfound'] += 1; continue
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, 'html.parser')
    has = (sc.BRAND.get('pair_css') and soup.select(sc.BRAND['pair_css'][0])) or soup.select(sc.BRAND['spec_css'])
    if not has: st['nospec'] += 1; low.append((0, os.path.basename(h))); continue
    p = sc.parse_product(html, url)
    if not p["url"]: p["url"] = url
    if p["url"] in seen: st['dup'] += 1; continue
    seen.add(p["url"])
    if p["url"] and not p["model_number"] and sc.BRAND["url_model_re"]:
        mm = re.search(sc.BRAND["url_model_re"], p["url"]); p["model_number"] = mm.group(1) if mm else ""
    rows = sc.product_to_rows(p, dt.date.fromtimestamp(os.path.getmtime(h)).isoformat())
    if len(rows) < 8: low.append((len(rows), os.path.basename(h))); st['low'] += 1
    else: st['ok'] += 1
    sc.append_rows(rows)
print(brand, dict(st)); print('low:', low[:8])
