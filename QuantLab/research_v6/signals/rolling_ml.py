from pathlib import Path
import os,json,hashlib
for k in ('LOGNAME','USERNAME','LNAME','USER'):os.environ[k]='anonymous'
import pandas as pd,numpy as np,lightgbm as lgb
ROOT=Path(__file__).resolve().parents[2]; OUT=ROOT/'research_v6'/'signals';OUT.mkdir(exist_ok=True,parents=True)
SRC=ROOT/'history_2008'/'retrain_v4'/'training_features.parquet'
FEATURES=['r5','r20','r60','r120','vol20','vol60','liq20','trend','draw60','range20','downside60','rawvol60','beta60','fin_yoy_revenue','fin_yoy_profit','fin_roe','fin_gross_margin','fin_profit_margin','fin_age_days','event_risk_30d','event_delist_30d','event_major_contract_30d','event_earnings_forecast_30d','event_penalty_30d','event_investigation_30d','event_award_30d','idx300_r20','idx300_r60','idx300_r120','idx300_dd120','idx300_vol60']
def save(name,obj):
 p=OUT/name;t=p.with_suffix('.tmp');t.write_text(json.dumps(obj,ensure_ascii=True,indent=2,allow_nan=False),encoding='utf8');t.replace(p)
def rank(x):return x.groupby(level='datetime').rank(method='average',pct=True)
def main():
 design={'period':'2008-01-01 through 2026-12-31','training':'annual frozen fit: preceding five years, label complete before Jan 1; 2008 deterministic cold-start','model':'LightGBM fixed 64 trees, objective rank of 20-session after-cost return, blend .6 prediction pct rank + .4 defensive momentum pct rank','score':'positive top decile, no manual stock picks','features':FEATURES,'cost':'illustrative min commission 5, 3 bps, 5 bps slippage; historical stamp on label entry and exit; approximate transfer; realized costs separate','source':'V4 conservatively dated financial/events, archived price features; latest-restatement caveat; missing labels exclude non-observed endpoints; 2027 untouched'}
 save('rolling_ml_design.json',design)
 z=pd.read_parquet(SRC,columns=FEATURES+['raw_close','volume','trade_date','gross20','end20'])
 s=z.index.get_level_values('instrument');z=z.loc[s.str.match(r'^(SH60[0135]|SZ00[0123])')&z.raw_close.ge(3)&z.volume.gt(0)].copy()
 d=z.index.get_level_values('datetime');assert z.index.is_unique and (d<z.trade_date).all()
 cal=pd.DatetimeIndex(pd.read_csv(ROOT/'market'/'historical_qlib'/'calendars'/'day.txt',header=None)[0]).union(pd.DatetimeIndex(['2026-12-31']))
 assert (cal.get_indexer(z.trade_date)-cal.get_indexer(d)==1).all()
 raw=z.raw_close.astype(float);q=np.maximum(100,np.floor(3000/(raw*100))*100);v=q*raw
 td=z.trade_date;e=z.end20
 buy_stamp=np.select([td.lt('2008-04-24'),td.lt('2008-09-19')],[.003,.001],default=0)
 sell_stamp=np.select([e.lt('2008-04-24'),e.lt('2023-08-28')],[.003,.001],default=.0005)
 fb=np.maximum(5,v*.0003)/v+.0005+buy_stamp+np.where(td.lt('2022-04-29'),.00002,.00001)
 fs=np.maximum(5,v*.0003)/v+.0005+sell_stamp+np.where(e.lt('2022-04-29'),.00002,.00001)
 z['target']=((1+z.gross20)*(1-fs)/(1+fb)-1).replace([np.inf,-np.inf],np.nan).astype('float32')
 defensive=(.40*rank(z.r60)+.20*rank(z.r120)+.15*rank(z.trend)+.25*(1-rank(z.rawvol60)))
 z['defensive']=rank(defensive).astype('float32')
 parts=[];controls=[];manifest=[]
 for y in range(2008,2027):
  t0=pd.Timestamp(f'{y}-01-01');train=z.loc[(d>=pd.Timestamp(f'{y-5}-01-01'))&(d<t0)&z.end20.lt(t0)&z.target.notna()]
  decision=z.loc[z.trade_date.dt.year.eq(y)].copy()
  if len(train)<10000:
   blended=decision.defensive;method='deterministic cold start';used=[]
  else:
   assert train.end20.max()<t0
   used=[f for f in FEATURES if train[f].notna().mean()>=.15]
   yrank=train.target.groupby(level='datetime').rank(pct=True).astype('float32')-.5
   model=lgb.train(dict(objective='regression',metric='l2',num_threads=5,verbosity=-1,seed=321,deterministic=True,force_col_wise=True,learning_rate=.05,num_leaves=15,max_depth=4,min_data_in_leaf=300,lambda_l2=12.,feature_fraction=.85),lgb.Dataset(train[used],label=yrank),num_boost_round=64)
   model.save_model(str(OUT/f'rolling_ml_{y}.txt'))
   pred=pd.Series(model.predict(decision[used]),index=decision.index);blended=.60*rank(pred)+.40*decision.defensive
   method='fixed prior-only fit'
  decision['score']=rank(blended)-.9
  control=decision[['trade_date','raw_close','volume']].copy();control['score']=decision.defensive-.9
  fields=['trade_date','raw_close','volume','score']
  def ready(df):return df[fields].reset_index().rename(columns={'datetime':'signal_date'})
  a=ready(decision);b=ready(control);a=a.loc[np.isfinite(a.score)];b=b.loc[np.isfinite(b.score)]
  parts.append(a);controls.append(b)
  r={'year':y,'method':method,'training_rows':len(train),'latest_training_label':str(train.end20.max().date()) if len(train) else None,'features':used,'decision_rows':len(a),'sessions':a.trade_date.nunique(),'positive':int(a.score.gt(0).sum())}
  manifest.append(r);print(y,method,len(train),len(a),flush=True);save('rolling_ml_progress.json',manifest)
 for k,pp in [('rolling_ml_blend',parts),('defensive_momentum',controls)]:
  df=pd.concat(pp,ignore_index=True).sort_values(['trade_date','score','instrument'],ascending=[True,False,True]);assert not df.duplicated(['trade_date','instrument']).any()
  p=OUT/(k+'.parquet');tmp=p.with_suffix('.tmp');df.to_parquet(tmp,index=False);tmp.replace(p);print(k,len(df),df.trade_date.min(),df.trade_date.max(),flush=True)
 save('rolling_ml_manifest.json',{'design':design,'annual':manifest,'files':{k:hashlib.sha256((OUT/(k+'.parquet')).read_bytes()).hexdigest() for k in ['rolling_ml_blend','defensive_momentum']}})
if __name__=='__main__':main()

