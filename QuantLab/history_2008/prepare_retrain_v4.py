"""Create independent point-in-time label and industry dataset. No real trades."""
import pathlib,sys,os,json,time,argparse,sqlite3
from pathlib import Path
import numpy as np,pandas as pd
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
OUT=ROOT/'retrain_v4';OUT.mkdir(exist_ok=True)
OLD=ROOT/'overnight'
def save(name,obj):
 p=OUT/name;t=p.with_suffix('.tmp');t.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8');t.replace(p)
def labels():
 import qlib
 from qlib.data import D
 from execution_v2 import board
 archive=BASE/'market'/'historical_qlib'
 cal=pd.DatetimeIndex(pd.read_csv(archive/'calendars'/'day.txt',header=None)[0])
 idx=pd.read_csv(ROOT/'index_regimes'/'sh000300_daily.csv',parse_dates=['date']).set_index('date').sort_index().close.pct_change()
 z=pd.read_parquet(OLD/'weekly_price.parquet',columns=['raw_close','trade_date'])
 z=z.loc[z.index.get_level_values('instrument').map(board)=='main']
 syms=sorted(z.index.get_level_values('instrument').unique());qlib.init(provider_uri=str(archive),kernels=2)
 parts=[]
 for i in range(0,len(syms),200):
  d=D.features(syms[i:i+200],['$open','$factor','$volume','$adjclose'],start_time='2006-01-01',end_time='2026-12-30',freq='day',disk_cache=0).sort_index()
  d.columns=['adjopen','factor','volume','adjclose']
  dates=d.index.get_level_values('datetime'); seq=pd.Series(cal.get_indexer(dates),index=d.index)
  g=d.groupby(level='instrument',sort=False);sg=seq.groupby(level='instrument',sort=False)
  entry=g.adjopen.shift(-1);v1=g.volume.shift(-1)
  dp=pd.DataFrame(index=d.index);dt=pd.Series(dates,index=d.index);dtg=dt.groupby(level='instrument',sort=False)
  for h in (10,20):
   exit=g.adjopen.shift(-(h+1));ve=g.volume.shift(-(h+1))
   ok=(sg.shift(-1)-seq==1)&(sg.shift(-(h+1))-seq==h+1)&entry.gt(0)&exit.gt(0)&v1.gt(0)&ve.gt(0)
   dp[f'gross{h}']=(exit/entry-1).where(ok).astype('float32')
   dp[f'end{h}']=dtg.shift(-(h+1)).where(ok)
  ret=g.adjclose.pct_change(fill_method=None);down=ret.clip(upper=0).pow(2)
  dp['downside60']=down.groupby(level='instrument',sort=False).transform(lambda s:s.rolling(60,min_periods=40).mean()).pow(.5).astype('float32')
  dp['rawvol60']=ret.groupby(level='instrument',sort=False).transform(lambda s:s.rolling(60,min_periods=40).std()).astype('float32')
  # Market beta via 60-day rolling cross-product, only past/at close observations.
  m=pd.Series(idx.reindex(dates).to_numpy(),index=d.index); group=lambda s:s.groupby(level='instrument',sort=False).transform(lambda v:v.rolling(60,min_periods=40).mean())
  mu=group(ret);mm=group(m);cov=group(ret*m)-mu*mm;var=group(m*m)-mm*mm
  dp['beta60']=(cov/var.where(var>1e-10)).astype('float32')
  dp=dp.reindex(z.index[z.index.get_level_values('instrument').isin(syms[i:i+200])])
  parts.append(dp);print('labels',min(i+200,len(syms)),len(syms),len(dp),flush=True)
  save('label_progress.json',{'stage':'building','symbols':min(i+200,len(syms)),'total':len(syms)})
 result=pd.concat(parts).sort_index();assert result.index.is_unique and len(result)==len(z)
 result.to_parquet(OUT/'labels.parquet',compression='snappy')
 save('label_progress.json',{'stage':'complete','weekly_rows':len(result),'gross10_available':int(result.gross10.notna().sum()),'gross20_available':int(result.gross20.notna().sum()),'note':'next adjusted open to after 10/20 sessions adjusted open, labels missing when endpoint not tradeable; execution separately verified using raw prices, theoretical not actual net fills'})
def industry():
 import baostock as bs
 from datetime import date
 periods=pd.period_range('2007Q4','2026Q3',freq='Q')
 db=sqlite3.connect(OUT/'industry_history.sqlite')
 db.execute('pragma journal_mode=WAL');db.execute('create table if not exists industry(snapshot text,symbol text,update_date text,industry text,classification text,primary key(snapshot,symbol))');db.execute('create table if not exists coverage(snapshot text primary key,rows int,valid int,status text)');db.commit()
 r=bs.login()
 if r.error_code!='0':raise RuntimeError(r.error_code)
 try:
  for q in periods:
   snap=str(q.end_time.date());existing=db.execute('select status from coverage where snapshot=?',(snap,)).fetchone()
   if existing and existing[0]=='complete':continue
   # Direct public as-of-date API; consume paginated rows, avoid old pandas.append API.
   try:
    r=bs.query_stock_industry(date=snap);a=[]
    while r.error_code=='0' and r.next():a.append(r.get_row_data())
    if r.error_code!='0':raise RuntimeError(r.error_code)
    if not a or r.fields!=['updateDate','code','code_name','industry','industryClassification']:raise ValueError('empty or unknown schema')
    rows=[]
    for updated,code,name,sector,scheme in a:
     if updated>snap:continue
     if code.startswith(('sh.','sz.')) and len(code)==9 and sector and scheme:
      rows.append((snap,code[:2].upper()+code[3:],updated,sector,scheme))
    if len({x[1] for x in rows})!=len(rows):raise ValueError('duplicate symbol in snapshot')
    if len(rows)<500:raise ValueError('too few historical industry classifications')
    with db:
     db.executemany('insert or replace into industry values(?,?,?,?,?)',rows)
     db.execute('insert or replace into coverage values(?,?,?,?)',(snap,len(a),len(rows),'complete'))
    print('industry',snap,len(rows),len(a),flush=True)
   except Exception as e:
    with db:db.execute('insert or replace into coverage values(?,?,?,?)',(snap,0,0,'missing'))
    print('industry missing',snap,type(e).__name__,flush=True);time.sleep(3)
   save('industry_progress.json',{'stage':'collecting','snapshots':db.execute("select count(*) from coverage where status='complete'").fetchone()[0],'rows':db.execute('select count(*) from industry').fetchone()[0]})
   time.sleep(.2)
  save('industry_progress.json',{'stage':'complete','expected':len(periods),'snapshots':db.execute("select count(*) from coverage where status='complete'").fetchone()[0],'rows':db.execute('select count(*) from industry').fetchone()[0],'note':'historical quarter-end query; use strictly after query date and reported updateDate; missing classifications not backfilled with later data'})
 finally:db.close();bs.logout()
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('step',choices=['labels','industry']);args=ap.parse_args();(labels if args.step=='labels' else industry)()

