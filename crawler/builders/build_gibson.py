# 이 파일은 crawler/builders/ 안에 있음 → crawler/ 를 import 경로에 넣고, 상대 경로(data/, saved_html/ …)는 crawler/ 기준으로 맞춤
import os as _os, sys as _sys
from pathlib import Path as _Path
CRAWLER_DIR = _Path(__file__).resolve().parents[1]
_sys.path.insert(0, str(CRAWLER_DIR))
_os.chdir(CRAWLER_DIR)   # data/specs_*.csv 등을 crawler/ 기준으로 읽음
import csv, collections, re
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
rs=list(csv.DictReader(open('data/specs_gibson.csv',encoding='utf-8-sig')))
by=collections.defaultdict(dict)
for r in rs: by[r['source_url']][r['field']]=r
KEY={'scale_length','body_shape','body_top','bridge','tuning_machines','neck_material','bridge_pickup'}
keep={u for u,f in by.items() if f.keys()&KEY and not next(iter(f.values()))['model'].lower().startswith('epiphone')}
rs=[r for r in rs if r['source_url'] in keep]
RANGE={'scale_length':(500,900),'nut_width':(25,55),'fingerboard_radius':(150,700),'end_of_board_width':(45,75),
       'neck_width_at_body':(45,75)}
suspect=[]
for r in rs:
    r['note']=''
    if r['field'] in RANGE and r['value_mm']:
        lo,hi=RANGE[r['field']]
        if any(not lo<=float(x)<=hi for x in r['value_mm'].split('-')):
            r['note']='사이트 원문 수치 이상 — mm 환산 생략'; r['value_mm']=''; suspect.append((r['model'],r['field'],r['value_raw']))
def line(name):
    n=name.lower()
    if 'certified vintage' in n: return 'Certified Vintage'
    if 'mod collection' in n: return 'Mod Collection'
    if n.startswith('gibson custom'): return 'Custom Shop'
    return 'Gibson USA'
def gtype(f,name):
    n=name.lower()
    sm=f.get('scale_length',{}).get('value_mm') or ''
    if 'bass' in n or 'thunderbird' in n or (sm and float(sm.split('-')[0])>760): return 'Bass'
    if f.keys() & {'under_saddle_pickup','preamp'} or ('bracing' in f and 'bridge_pickup' not in f): return 'Acoustic'
    return 'Electric'
info={u:(line(next(iter(by[u].values()))['model']), gtype(by[u],next(iter(by[u].values()))['model'])) for u in keep}
for r in rs: r['series'],r['guitar_type']=info[r['source_url']]
F=['brand','series','guitar_type','model','model_number','category','field','value_raw','value_mm','note','source_type','source_url','accessed']
order={'Gibson USA':0,'Custom Shop':1,'Mod Collection':2,'Certified Vintage':3}
rs.sort(key=lambda r:(order[r['series']],r['guitar_type'],r['model'],r['category'],r['field']))
with open('specs_gibson_out.csv','w',encoding='utf-8-sig',newline='') as fh:
    w=csv.DictWriter(fh,fieldnames=F,extrasaction='ignore'); w.writeheader(); w.writerows(rs)
models=collections.OrderedDict()
for r in rs:
    d=models.setdefault(r['source_url'],{'model':r['model'],'series':r['series'],'type':r['guitar_type'],'model_number':r['model_number'],'url':r['source_url']})
    d[r['field']]=r['value_raw']
    if r['value_mm']: d[r['field']+'_mm']=r['value_mm']
def num(v):
    try: return float(v)
    except: return v
def style(ws,widths,freeze='C2'):
    for c in ws[1]:
        c.font=Font(name='Arial',bold=True,color='FFFFFF'); c.fill=PatternFill('solid',fgColor='305496'); c.alignment=Alignment(vertical='center',wrap_text=True)
    for row in ws.iter_rows(min_row=2):
        for c in row: c.font=Font(name='Arial',size=10)
    for i,w in enumerate(widths,1): ws.column_dimensions[get_column_letter(i)].width=w
    if freeze: ws.freeze_panes=freeze; ws.auto_filter.ref=ws.dimensions
wb=Workbook(); ws=wb.active; ws.title='models'
cols=[('model','모델'),('series','라인'),('type','종류'),('model_number','모델 번호'),('scale_length_mm','스케일(mm)'),('nut_width_mm','너트 폭(mm)'),
 ('fingerboard_radius_mm','지판 곡률(mm)'),('end_of_board_width_mm','끝 지판 폭(mm)'),('number_of_frets','프렛 수'),('fret_size','프렛'),('neck_shape','넥 셰이프'),
 ('body_material','바디'),('body_top','탑'),('body_back','백'),('weight_relief','웨이트 릴리프'),('neck_material','넥'),('fingerboard_material','지판'),('neck_joint','넥 결합'),
 ('nut_material','너트 재질'),('bridge','브릿지'),('tailpiece','테일피스'),('tuning_machines','튜너'),('bridge_pickup','브릿지 픽업'),('neck_pickup','넥 픽업'),
 ('under_saddle_pickup','어쿠스틱 픽업'),('controls','컨트롤'),('body_finish','피니시'),('url','출처')]
ws.append([c[1] for c in cols])
for d in models.values():
    ws.append([num(d.get(k,'')) if k.endswith('_mm') or k=='number_of_frets' else d.get(k,'') for k,_ in cols])
    ws.cell(ws.max_row,len(cols)).hyperlink=d['url']
style(ws,[44,15,9,15,10,11,12,13,7,12,16,16,20,16,12,14,14,16,12,26,20,24,20,20,18,32,22,55])
ws2=wb.create_sheet('specs'); ws2.append(F)
for r in rs: ws2.append([num(r[k]) if k=='value_mm' else r[k] for k in F])
style(ws2,[8,15,9,44,15,12,22,40,10,24,10,55,11])
ws3=wb.create_sheet('about')
cnt=collections.Counter((d['series'],d['type']) for d in models.values())
for line_ in [['항목','내용'],['출처','Gibson 공식 사이트 제품 페이지 (gibson.com/products/...)'],
  ['수집 방법','브라우저에서 직접 저장한 .mhtml(웹페이지, 단일 파일)을 spec_crawler.py parse-html로 추출'],['수집일','2026-11-11'],
  ['범위',f'일반 라인업 목록 270개 중 기타 {len(models)}개 (액세서리·굿즈 26개, Epiphone 1개 제외)'],
  ['구성',', '.join(f'{a} {b} {n}' for (a,b),n in sorted(cnt.items()))],
  ['참고','단종 모델 페이지 일부는 Gibson이 참고용으로 남긴 것이라 넥 스펙이 비어 있음'],
  ['수치 이상',f'사이트 원문이 명백히 틀린 값 {len(suspect)}건은 원문만 남기고 mm 환산을 비움 (specs 시트 note 열)'],
  ['단위','value_raw는 사이트 원문(mm / in 병기), value_mm은 mm'],['용도','개인·비상업 학습용. 복제·재배포 금지 (Gibson 약관)']]:
    ws3.append(line_)
style(ws3,[12,100],freeze=None)
wb.save('gibson_specs.xlsx')
print(len(models),'models',len(rs),'rows'); print(sorted(cnt.items())); print('suspect',suspect)
