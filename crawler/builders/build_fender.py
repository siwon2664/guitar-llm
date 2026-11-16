# 이 파일은 crawler/builders/ 안에 있음 → crawler/ 를 import 경로에 넣고, 상대 경로(data/, saved_html/ …)는 crawler/ 기준으로 맞춤
import os as _os, sys as _sys
from pathlib import Path as _Path
CRAWLER_DIR = _Path(__file__).resolve().parents[1]
_sys.path.insert(0, str(CRAWLER_DIR))
_os.chdir(CRAWLER_DIR)   # data/specs_*.csv 등을 crawler/ 기준으로 읽음
import csv, collections
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
OUT='./'   # 결과 저장 폴더
rs=list(csv.DictReader(open('data/specs_fender.csv',encoding='utf-8-sig')))
by=collections.defaultdict(dict)
for r in rs: by[r['source_url']][r['field']]=r
RANGE={'scale_length':(500,900),'nut_width':(25,55),'fingerboard_radius':(150,700)}
suspect=[]
for r in rs:
    r['note']=''
    if r['field'] in RANGE and r['value_mm']:
        lo,hi=RANGE[r['field']]
        if any(not lo<=float(x)<=hi for x in r['value_mm'].split('-')):
            r['note']='사이트 원문 수치 이상 — mm 환산 생략'; r['value_mm']=''; suspect.append((r['model'],r['field'],r['value_raw']))
import json  # Squier 제품도 intl.fender.com에서 팔림 → Shopify vendor 값 사용
VEND={'https://intl.fender.com/products/'+x['handle']:x['vendor'] for x in json.load(open('saved_html/fender_lists/products.json'))['products']}
def brandline_u(u): return VEND.get(u,'Fender')
info={}
for u,f in by.items():
    m=next(iter(f.values()))['model']
    info[u]=(brandline_u(u), f.get('orientation',{}).get('value_raw',''), 'Y' if 'limited edition' in m.lower() else '')
for r in rs: r['sub_brand'],r['orientation'],r['limited']=info[r['source_url']]
F=['brand','sub_brand','series','model','model_number','category','field','value_raw','value_mm','note','source_type','source_url','accessed']
rs.sort(key=lambda r:(r['sub_brand']!='Fender',r['series'],r['model'],r['category'],r['field']))
with open(OUT+'specs_fender.csv','w',encoding='utf-8-sig',newline='') as fh:
    w=csv.DictWriter(fh,fieldnames=F,extrasaction='ignore'); w.writeheader(); w.writerows(rs)
models=collections.OrderedDict()
for r in rs:
    d=models.setdefault(r['source_url'],{'model':r['model'],'sub_brand':r['sub_brand'],'series':r['series'],'model_number':r['model_number'],
        'orientation':r['orientation'],'limited':r['limited'],'url':r['source_url']})
    if r['field']!='series': d[r['field']]=r['value_raw']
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
cols=[('model','모델'),('sub_brand','브랜드'),('series','시리즈'),('model_number','모델 번호'),('orientation','방향'),('limited','한정판'),
 ('body_shape','바디 셰이프'),('scale_length_mm','스케일(mm)'),('nut_width_mm','너트 폭(mm)'),('fingerboard_radius_mm','지판 곡률(mm)'),
 ('number_of_frets','프렛 수'),('fret_size','프렛'),('neck_shape','넥 셰이프'),('body_material','바디'),('body_finish','바디 피니시'),
 ('neck_material','넥'),('neck_finish','넥 피니시'),('fingerboard_material','지판'),('nut_material','너트 재질'),('truss_rod','트러스로드'),
 ('bridge_pickup','브릿지 픽업'),('middle_pickup','미들 픽업'),('neck_pickup','넥 픽업'),('switching','스위칭'),('controls','컨트롤'),
 ('bridge','브릿지'),('hardware_finish','하드웨어 마감'),('pickguard','픽가드'),('strings','기본 스트링'),('color','컬러'),('url','출처')]
ws.append([c[1] for c in cols])
for d in models.values():
    ws.append([num(d.get(k,'')) if k.endswith('_mm') or k=='number_of_frets' else d.get(k,'') for k,_ in cols])
    ws.cell(ws.max_row,len(cols)).hyperlink=d['url']
style(ws,[44,9,22,13,11,7,14,10,11,12,7,13,16,16,18,14,22,16,14,20,24,24,24,30,30,30,13,18,30,18,55])
ws2=wb.create_sheet('specs'); ws2.append(F)
for r in rs: ws2.append([num(r[k]) if k=='value_mm' else r[k] for k in F])
style(ws2,[8,9,22,44,13,12,22,40,10,24,10,55,11])
ws3=wb.create_sheet('about')
cnt=collections.Counter(d['sub_brand'] for d in models.values())
lh=sum(1 for d in models.values() if d['orientation'].lower().startswith('left'))
lim=sum(1 for d in models.values() if d['limited'])
for line_ in [['항목','내용'],['출처','Fender 국제 사이트 제품 페이지 (intl.fender.com/products/...)'],
  ['수집 방법','products.json으로 만든 URL 목록 238개를 브라우저에서 .mhtml(웹페이지, 단일 파일)로 직접 저장 → spec_crawler.py parse-html로 추출'],
  ['수집일','2026-11-11'],
  ['범위',f'일렉 기타 {len(models)}개 (목록 238개 중 Mod Shop 커스터마이저 6개는 홈으로 리다이렉트돼 제외, 2개 미저장)'],
  ['구성',f'Fender {cnt["Fender"]}개, Squier {cnt["Squier"]}개 (Squier도 같은 사이트에서 판매) / 왼손잡이 {lh}개, 한정판 {lim}개 포함'],
  ['참고','한 제품 페이지는 대표 컬러 1개 기준. 대부분 페이지에 튜너 항목이 없음(사이트 원문 그대로)'],
  ['수치 이상',f'범위 밖 수치 {len(suspect)}건'],
  ['단위','value_raw는 사이트 원문(in + mm 병기), value_mm은 mm'],['용도','개인·비상업 학습용. 복제·재배포 금지 (Fender 약관)']]:
    ws3.append(line_)
style(ws3,[12,100],freeze=None)
wb.save(OUT+'fender_specs.xlsx')
print(len(models),'models',len(rs),'rows',cnt,'LH',lh,'LTD',lim,'suspect',suspect)
print(collections.Counter(d['series'] for d in models.values() if d['sub_brand']=='Squier'))
