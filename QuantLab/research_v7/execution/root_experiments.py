from pathlib import Path
import json,hashlib,sqlite3,sys,shutil,traceback
import pandas as pd
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent.parent;V6=ROOT/'research_v6'/'execution'
import root_engine as eng
from root_audit import audit
SIG=ROOT/'research_v6'/'signals'/'defensive_quality_2008_2026.parquet'
ENSEMBLE=HERE.parent/'signals'/'defensive_ml_equalweight_2008_2026.parquet'
CACHE=HERE/'root_cache'
DESIGN={'hypotheses':{'dual_index':'V6 quality ranking, require prior close above corresponding 120-day moving average for BOTH CSI300 and CSI500; a broad-market regime filter; no tuning','equalweight':'50/50 independently computed defensive quality and annual rolling ML rank, predeclared by signal manifest; V6 regime/execution unchanged'},'common':{'capital':10000,'weeks':4,'buffer':20,'max_positions':3,'weight':.2,'trend_window':120,'drawdown_stop':.15,'cooldown':20},'period':'2008-01-01..2026-12-31, continuously linked','status':'predeclared research only, both outcomes reported; 2027 frozen','source':'V6 verified engine copied; public prices, read-only V6 caches seeded in isolated V7 cache'}
def seed():
 CACHE.mkdir(exist_ok=True)
 p=CACHE/'verified_source.sqlite'
 if p.exists():return
 with sqlite3.connect((V6/'cache_quality'/'verified_source.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(p) as dest:src.backup(dest)
 with sqlite3.connect((V6/'cache_ml'/'verified_source.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(p) as dest:
  before=dest.execute('select count(*) from cache').fetchone()[0];added=0;conflicts=0
  for s,y,b,d in src.execute('select symbol,year,bars,dividends from cache'):
   prev=dest.execute('select bars,dividends from cache where symbol=? and year=?',(s,y)).fetchone()
   if prev:
    if prev!=(b,d):conflicts+=1
   else:dest.execute('insert into cache values(?,?,?,?)',(s,y,b,d));added+=1
  after=dest.execute('select count(*) from cache').fetchone()[0];assert after==before+added
  dest.commit()
 eng.json_write(CACHE/'seed_manifest.json',{'quality_rows':before,'ml_new_rows':added,'duplicate_different_raw_rows':conflicts,'total':after,'policy':'existing quality cache retains duplicates; independent new queries if missing'})
def run(name,signal,trend):
 out=HERE/name;out.mkdir(exist_ok=True)
 if (out/'result.json').exists():return
 data=eng.Source(CACHE,max_new=600)
 try:
  cfg=eng.Config(**{k:v for k,v in DESIGN['common'].items() if k!='capital'})
  df=pd.read_parquet(signal)
  def pulse(x):eng.json_write(out/'progress.json',x);print(name,json.dumps(x),flush=True)
  result,equity,ledger,entries,events=eng.replay(data,df,cfg,10000,trend=trend,progress=pulse)
  result['signal_file_sha256']=eng.sha256(signal);result['hypothesis']=DESIGN['hypotheses'][name]
  equity.to_csv(out/'equity.csv',index=False);ledger.to_csv(out/'ledger.csv',index=False);pd.DataFrame(result['years']).to_csv(out/'annual.csv',index=False)
  eng.json_write(out/'atr_entries.json',entries);eng.json_write(out/'atr_events.json',events);eng.json_write(out/'result.json',result)
  pulse(dict(status='complete' if result['complete'] else 'unresolved',equity=result['equity'],return_pct=result['return_pct'],last_valid_day=result['last_valid_day'],unresolved=result['unresolved']))
 finally:data.finish()
 audit(out,CACHE,signal);print(name,'AUDIT PASS',flush=True)
def main():
 if not (HERE/'root_predeclared.json').exists():eng.json_write(HERE/'root_predeclared.json',DESIGN)
 seed()
 p=ROOT/'history_2008'/'index_regimes'
 a=pd.read_csv(p/'sh000300_daily.csv',parse_dates=['date']).set_index('date')
 b=pd.read_csv(p/'sh000905_daily.csv',parse_dates=['date']).set_index('date')
 j=a[['close','ma120']].join(b[['close','ma120']],lsuffix='_large',rsuffix='_mid',how='inner')
 assert len(j)==4618 and j.index.is_unique
 trend=((j.close_large>j.ma120_large)&(j.close_mid>j.ma120_mid)).to_dict()
 run('dual_index',SIG,trend)
 run('equalweight',ENSEMBLE,None)
if __name__=='__main__':main()

