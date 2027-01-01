"""V6 fixed factor hypotheses; causal weekly research, no live account access."""
import json, hashlib, datetime as dt
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
SRC=ROOT/'history_2008/retrain_v4/training_features.parquet'
CAL=ROOT/'market/historical_qlib/calendars/day.txt'
DEST=ROOT/'research_v6/signals'
COLS=['datetime','instrument','trade_date','raw_close','volume','liq20','downside60','beta60','fin_roe','fin_profit_margin','fin_yoy_revenue','fin_age_days']

def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()

def main():
 # Explicit projection excludes every forward-return label/target field.
 raw=pd.read_parquet(SRC,columns=COLS).reset_index()
 raw=raw.loc[raw.trade_date.dt.year.between(2008,2026)].copy()
 assert raw.instrument.str.match(r'^(SH(600|601|603|605)|SZ(000|001|002|003))\d{3}$').all(), 'Non-mainboard candidate'
 days=pd.DatetimeIndex(pd.to_datetime(CAL.read_text().splitlines())).union(pd.DatetimeIndex(['2026-12-31']))
 assert (days.get_indexer(raw.trade_date)-days.get_indexer(raw.datetime)==1).all()
 assert not raw.duplicated(['trade_date','instrument']).any()
 d=raw.loc[raw.raw_close.ge(3)&raw.volume.gt(0)&raw.liq20.ge(.30)&np.isfinite(raw.downside60)&raw.downside60.ge(0)&np.isfinite(raw.beta60)].copy()
 g=d.groupby('datetime',sort=False)
 # Fixed economic hypothesis: reduced downside uncertainty and execution cost.
 downside=1-g.downside60.rank(pct=True,method='average')
 beta=1-d.beta60.abs().groupby(d.datetime).rank(pct=True,method='average')
 liq=g.liq20.rank(pct=True,method='average')
 defensive=.55*downside+.25*beta+.20*liq
 # Date-wise quality ranks; sparse or missing historical filings have no imputed advantages.
 quality=[];valids=[]
 for c in ['fin_roe','fin_profit_margin','fin_yoy_revenue']:
  v=d[c].where(np.isfinite(d[c])&d.fin_age_days.between(0,550))
  count=v.groupby(d.datetime).transform('count');valid=v.notna()&count.ge(20)
  rank=v.groupby(d.datetime).rank(pct=True,method='average').where(valid,.5)
  quality.append(rank);valids.append(valid)
 q=.50*quality[0]+.30*quality[1]+.20*quality[2]
 age=d.fin_age_days
 w=np.select([age.le(180),age.le(365),age.le(550)],[.40,.30,.15],default=0.)
 # Only one observed feature is not enough for the quality overlay.
 enough=sum(v.astype('int8') for v in valids)>=2
 w=np.where(enough,w,0.)
 design={'defensive_lowrisk':defensive-.5,'defensive_quality':(1-w)*defensive+w*q-.5}
 manifest={'created_at':dt.datetime.now().astimezone().isoformat(),'source':str(SRC.relative_to(ROOT)).replace('\\','/'),'source_sha256':sha(SRC),'calendar_sha256':sha(CAL),'signal_rule':'weekly existing archive, score positive above 0.5 combined rank; strictly prior session; no forward labels loaded','hypotheses':{'defensive_lowrisk':'55% inverse downside60 rank; 25% inverse absolute beta60 rank; 20% liquidity rank','defensive_quality':'same defensive score blended with 50% ROE / 30% profit margin / 20% YoY revenue ranks; weight 40/30/15/0% at statement age <=180/365/550/>550 days, only when >=2 available features and >=20 dated valid values; missing rank neutral'},'rows_before_filter':len(raw),'rows_after_filter':len(d),'years':[],'outputs':[],'limitations':['historical studied years not untouched, never choose parameters on 2027 outcomes','no true valuation ratios in archive, hypothesis is quality not value','historical financial publication/revision timestamps conservative; many filings stale; 2008 fallback','price, liquidity, and corporate actions verified separately in execution; no claims of profit','source is weekly historical candidate archive, not complete every listed security']}
 d['quality_weight']=w
 for y,x in d.groupby(d.trade_date.dt.year):
  manifest['years'].append({'year':int(y),'rows':len(x),'weeks':int(x.trade_date.nunique()),'quality_weight_positive_pct':float((x.quality_weight>0).mean()*100),'quality_weight_mean':float(x.quality_weight.mean())})
 for name,score in design.items():
  s=d[['trade_date','instrument','raw_close','datetime']].copy();s['signal_date']=s.datetime;s['score']=np.asarray(score,dtype='float32')
  assert np.isfinite(s.score).all() and s.score.between(-.5,.5).all()
  s=s[['trade_date','instrument','score','raw_close','signal_date','datetime']].sort_values(['trade_date','score','instrument'],ascending=[True,False,True],kind='stable').reset_index(drop=True)
  p=DEST/(name+'_2008_2026.parquet');tmp=p.with_suffix('.tmp');s.to_parquet(tmp,compression='snappy',index=False);tmp.replace(p)
  manifest['outputs'].append({'strategy':name,'file':p.name,'sha256':sha(p),'rows':len(s),'positive_rows':int(s.score.gt(0).sum()),'first_trade':str(s.trade_date.min().date()),'last_trade':str(s.trade_date.max().date()),'years':sorted(int(v) for v in s.trade_date.dt.year.unique())})
  print(name,len(s),int(s.score.gt(0).sum()),p,flush=True)
 (DEST/'defensive_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
if __name__=='__main__':main()
