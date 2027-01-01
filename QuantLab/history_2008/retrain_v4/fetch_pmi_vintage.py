from pathlib import Path
import json,re,time,calendar,datetime,requests,bs4
from concurrent.futures import ThreadPoolExecutor
p=Path(__file__).resolve().parent
sources=json.loads((p/'pmi_source_candidates.json').read_text(encoding='utf-8-sig'))
def parse(x):
 y,m=x['year'],x['month'];end=datetime.date(y,m,calendar.monthrange(y,m)[1]); lo=end-datetime.timedelta(days=3);hi=end+datetime.timedelta(days=65)
 for u in x['urls']:
  try:
   r=requests.get(u,timeout=(5,15),headers={'User-Agent':'Mozilla/5.0'});r.raise_for_status(); soup=bs4.BeautifulSoup(r.content,'html.parser')
   title=soup.title.get_text(' ',strip=True) if soup.title else ''
   text=soup.get_text(' ',strip=True); compact=re.sub(r'\s+','',text);head=re.sub(r'\s+','',title)
   if f'{y}年{m}月' not in head and f'{y}年{m}月' not in compact[:1800]:continue
   if '上海市统计局' in head:continue
   # headline nationwide manufacturing PMI only, not enterprise-size subindices
   rx=r'(?<!非)制造业(?:采购经理指数(?:[（(]PMI[）)])?|PMI)(?:指数)?(?:为|是|达到|达|回升至|升至|下降至|降至)(\d{2}(?:[.]\d+)?)%'
   val=re.search(rx,head) or re.search(rx,compact[:3500])
   if not val:continue
   v=float(val.group(1))
   if not 25<=v<=65:continue
   dates=[]
   for a,b,c in re.findall(r'(20\d{2})[/\-年](\d{1,2})[/\-月](\d{1,2})(?:日)?',text[:1800]):
    try:
     dt=datetime.date(int(a),int(b),int(c))
     if lo<=dt<=hi:dates.append(dt)
    except ValueError:pass
   # Require an explicit contemporaneous date from source text. Take latest valid candidate, conservative availability.
   if not dates:continue
   dt=max(dates)
   return {'reference':f'{y}-{m:02d}','available':str(dt),'pmi':v,'source':u,'title':title[:180],'quality':'contemporaneous official release/reprint; available no earlier than visible date'}
  except (requests.RequestException,ValueError):pass
  time.sleep(.25)
 return {'reference':f'{y}-{m:02d}','missing':True}
with ThreadPoolExecutor(max_workers=3) as ex:
 rows=[]
 for row in ex.map(parse,sources):
  rows.append(row);print(row['reference'],row.get('pmi','missing'),row.get('available',''),flush=True)
  (p/'pmi_vintage.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
summary={'stage':'complete','expected':len(sources),'verified':sum(not r.get('missing') for r in rows),'missing':[r['reference'] for r in rows if r.get('missing')],'note':'Quarter-end-month headline manufacturing PMI only. Official archived releases with visible date; no backfill of missing months or revised latest snapshot. Use only strictly after available date.'}
(p/'pmi_progress.json').write_text(json.dumps(summary,indent=2),encoding='utf8');print(summary,flush=True)

