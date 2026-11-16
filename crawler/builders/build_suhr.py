"""data/specs_suhr.csv → suhr_specs.xlsx (models / specs / about)"""
# 이 파일은 crawler/builders/ 안에 있음 → crawler/ 를 import 경로에 넣고, 상대 경로(data/, saved_html/ …)는 crawler/ 기준으로 맞춤
import os as _os, sys as _sys
from pathlib import Path as _Path
CRAWLER_DIR = _Path(__file__).resolve().parents[1]
_sys.path.insert(0, str(CRAWLER_DIR))
_os.chdir(CRAWLER_DIR)   # data/specs_*.csv 등을 crawler/ 기준으로 읽음
import csv, collections, re, sys
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
OUT = sys.argv[1] if len(sys.argv) > 1 else '.'
rs = list(csv.DictReader(open('data/specs_suhr.csv', encoding='utf-8-sig')))
ARTISTS = ['andre-nieri', 'andy-wood', 'benji-madden', 'ian-thornley', 'james-ivanyi', 'john-suhr', 'mateus-asato',
           'pete-thorn', 'reb-beach', 'scott-henderson', 'tim-stewart']
def slug(u): return u.rstrip('/').split('/')[-1]
def line(u):
    s = slug(u)
    if 'archived-instruments' in u: return 'Archived'
    if any(s.startswith(a) for a in ARTISTS): return 'Artist Signature'
    if s.startswith('classic') or s.startswith('alt-t'): return 'Classic'
    if s.startswith('modern'): return 'Modern'
    if s.startswith('standard'): return 'Standard'
    if s.startswith('oso'): return 'Oso'
    return 'Other'
def gtype(u): return 'Bass' if re.match(r'classic-(j|p)(-|$)', slug(u)) else 'Electric'
for r in rs:
    r['series'] = line(r['source_url']); r['guitar_type'] = gtype(r['source_url'])
    r['option'] = 'Y' if re.search(r'\bor\b', r['value_raw']) else ''
    r['note'] = ''
    if r['field'] == 'fingerboard_radius' and not r['value_mm'] and re.fullmatch(r'[\d.]+', r['value_raw'].strip()):
        r['value_mm'] = f"{float(r['value_raw']) * 25.4:.1f}"; r['note'] = '단위 표기 없음 — 인치로 보고 환산'
# 넥 셰이프에 적힌 두께(1프렛-12프렛, 인치) → 별도 필드
extra = []
for r in rs:
    if r['field'] == 'neck_shape':
        m = re.search(r'(\.\d{3})"?\s*-\s*(\.\d{3})', r['value_raw'])
        if m:
            for f, v in (('neck_depth_1st', m.group(1)), ('neck_depth_12th', m.group(2))):
                e = dict(r); e.update(field=f, value_raw=v + '"', value_mm=f"{float(v) * 25.4:.1f}", option='',
                                      note='넥 셰이프 표기에서 분리'); extra.append(e)
rs += extra
F = ['brand', 'series', 'guitar_type', 'model', 'model_number', 'category', 'field', 'value_raw', 'value_mm',
     'option', 'note', 'source_type', 'source_url', 'accessed']
order = {'Classic': 0, 'Modern': 1, 'Standard': 2, 'Oso': 3, 'Artist Signature': 4, 'Archived': 5, 'Other': 6}
rs.sort(key=lambda r: (order[r['series']], r['guitar_type'], r['model'], r['category'], r['field']))
with open(f'{OUT}/specs_suhr.csv', 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.DictWriter(fh, fieldnames=F, extrasaction='ignore'); w.writeheader(); w.writerows(rs)
models = collections.OrderedDict()
for r in rs:
    d = models.setdefault(r['source_url'], {'model': r['model'], 'series': r['series'], 'type': r['guitar_type'],
                                            'model_number': r['model_number'], 'url': r['source_url'], 'opts': []})
    d[r['field']] = r['value_raw']
    if r['value_mm']: d[r['field'] + '_mm'] = r['value_mm']
    if r['option']: d['opts'].append(r['field'])
def num(v):
    try: return float(v)
    except: return v
def style(ws, widths, freeze='C2'):
    for c in ws[1]:
        c.font = Font(name='Arial', bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='305496')
        c.alignment = Alignment(vertical='center', wrap_text=True)
    for row in ws.iter_rows(min_row=2):
        for c in row: c.font = Font(name='Arial', size=10)
    for i, w in enumerate(widths, 1): ws.column_dimensions[get_column_letter(i)].width = w
    if freeze: ws.freeze_panes = freeze; ws.auto_filter.ref = ws.dimensions
wb = Workbook(); ws = wb.active; ws.title = 'models'
cols = [('model', '모델'), ('series', '라인'), ('type', '종류'), ('body_shape', '바디 셰이프'), ('nut_width_mm', '너트 폭(mm)'),
        ('fingerboard_radius_mm', '지판 곡률(mm)'), ('neck_depth_1st_mm', '넥 두께 1F(mm)'), ('neck_depth_12th_mm', '넥 두께 12F(mm)'),
        ('neck_shape', '넥 셰이프'), ('fret_size', '프렛'), ('body_material', '바디'), ('body_top', '탑'), ('neck_material', '넥'),
        ('fingerboard_material', '지판'), ('nut_material', '너트 재질'), ('bridge_pickup', '브릿지 픽업'), ('middle_pickup', '미들 픽업'),
        ('neck_pickup', '넥 픽업'), ('sscii', 'SSCII'), ('bridge', '브릿지'), ('tuning_machines', '튜너'), ('hardware_finish', '하드웨어 색'),
        ('body_finish', '바디 피니시'), ('neck_finish', '넥 피니시'), ('opts', '옵션 있는 항목'), ('url', '출처')]
ws.append([c[1] for c in cols])
for d in models.values():
    ws.append([', '.join(d['opts']) if k == 'opts' else (num(d.get(k, '')) if k.endswith('_mm') else d.get(k, '')) for k, _ in cols])
    ws.cell(ws.max_row, len(cols)).hyperlink = d['url']
style(ws, [34, 15, 9, 14, 10, 12, 11, 11, 28, 30, 20, 18, 18, 22, 14, 28, 22, 28, 10, 30, 18, 12, 18, 18, 30, 60])
ws2 = wb.create_sheet('specs'); ws2.append(F)
for r in rs: ws2.append([num(r[k]) if k == 'value_mm' else r[k] for k in F])
style(ws2, [8, 15, 9, 34, 22, 12, 22, 40, 10, 7, 24, 10, 60, 11])
ws3 = wb.create_sheet('about')
cnt = collections.Counter((d['series'], d['type']) for d in models.values())
nopt = sum(1 for d in models.values() if d['opts'])
for l in [['항목', '내용'], ['출처', 'Suhr 공식 사이트 모델 페이지 (suhr.com/instruments/..., 단종: /product-archive/archived-instruments/...)'],
          ['수집 방법', 'wp-sitemap의 모델 페이지 62개를 robots.txt를 지키며 6~9초 간격으로 받아 spec_crawler.py로 스펙 표만 추출'],
          ['수집일', '2026-11-12'],
          ['범위', f'{len(models)}개 (Suhr Select 2017 단종 페이지는 스펙 표가 없어 제외). 커스텀 오더 옵션은 미포함'],
          ['구성', ', '.join(f'{a} {b} {n}' for (a, b), n in sorted(cnt.items(), key=lambda x: order[x[0][0]]))],
          ['옵션 표기', f'한 모델에 "A or B"로 선택지가 적힌 항목은 option=Y ({nopt}개 모델). 원문 그대로 둠'],
          ['스케일', '사이트에 스케일 길이가 거의 안 적혀 있음(2개 모델만). 임의로 채우지 않음'],
          ['넥 두께', '넥 셰이프 표기(.800"-.880" 등)에서 1프렛·12프렛 두께를 분리해 neck_depth_1st/12th로 추가'],
          ['단위', 'value_raw는 사이트 원문(인치), value_mm은 mm 환산'],
          ['용도', '개인·비상업 학습용. 복제·재배포 금지']]:
    ws3.append(l)
style(ws3, [12, 100], freeze=None)
wb.save(f'{OUT}/suhr_specs.xlsx')
print(len(models), 'models', len(rs), 'rows', sorted(cnt.items()), 'options', nopt)
