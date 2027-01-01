"""V4 rolling 10/20-session net-return training; separate source, no real account."""
from pathlib import Path
import os,sys,json,time,sqlite3,math,statistics,shutil,html,traceback
for k in ('LOGNAME','USER','LNAME','USERNAME'):os.environ[k]='anonymous'
import pandas as pd,numpy as np,lightgbm as lgb
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
OUT=ROOT/'retrain_v4';OUT.mkdir(exist_ok=True)
OLD=ROOT/'overnight';V3=ROOT/'risk_turnover_v3'
import overnight_train as ot
ot.OUT=OUT
ot.check=lambda:None
import risk_turnover_v3 as rv
rv.OUT=OUT/'replays';rv.OUT.mkdir(exist_ok=True);rv.v.OUT=rv.OUT
VARS={'net10_base':(10,False),'net10_cycle':(10,True),'net20_base':(20,False),'net20_cycle':(20,True)}
YEARS=[2012,2015,2018,2020,2022,2024,2025,2026]
CAPS=[5000,10000,15000,20000]
PARAMS=[dict(num_leaves=12,max_depth=4,min_data_in_leaf=300,learning_rate=.04,lambda_l2=10.,feature_fraction=.8),dict(num_leaves=24,max_depth=5,min_data_in_leaf=400,learning_rate=.03,lambda_l2=14.,feature_fraction=.75),dict(num_leaves=8,max_depth=3,min_data_in_leaf=200,learning_rate=.05,lambda_l2=9.,feature_fraction=.9)]
RISK=['rawvol60','downside60','beta60']
SECTOR=['sector_m20','sector_m60','sector_relative20','sector_relative60','sector_vol60','sector_count']
MARKET=['idx300_r20','idx300_r60','idx300_r120','idx300_dd120','idx300_vol60','idx500_rel20','idx500_rel60']
MACRO=['pmi_level','pmi_change','pmi_age']
def save(name,obj):
 p=OUT/name;t=p.with_suffix('.tmp');t.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8');t.replace(p)
def progress(stage,**kw):
 save('progress.json',{'stage':stage,'time':pd.Timestamp.now().isoformat(),**kw});print(stage,kw,flush=True)
def prepare():
 target=OUT/'training_features.parquet'
 cols=OUT/'feature_manifest.json'
 if target.exists() and cols.exists():
  return pd.read_parquet(target),json.loads(cols.read_text(encoding='utf8'))
 z=pd.read_parquet(OLD/'weekly_price.parquet')
 label=pd.read_parquet(OUT/'labels.parquet')
 z=z.reindex(label.index);assert z.index.is_unique and len(z)==len(label)
 for c in label:z[c]=label[c]
 del label
 fs,ev,cv=ot.load_events();z,public,ev=ot.merge_public(z,fs,ev,cv);del fs,ev,cv
 # Freeze target costs at signal time (representative ¥3000 gross allocation, full 100-share lots).
 raw=z.raw_close.astype(float);q=np.maximum(100,np.floor(3000/(raw*100))*100);value=q*raw
 dates=z.index.get_level_values('datetime')
 stamp=np.where(dates>=pd.Timestamp('2023-08-28'),.0005,.001)
 transfer=np.where(dates>=pd.Timestamp('2022-04-29'),.00001,.00002)
 fbuy=np.maximum(5,value*.0003)/value+transfer+.0005;fsell=fbuy+stamp
 z['cost_proxy']=(fbuy+fsell).astype('float32')
 for h in (10,20):z[f'net{h}']=((1+z[f'gross{h}'])*(1-fsell)/(1+fbuy)-1).astype('float32')
 # Historical industry membership: use only most recent scheduled quarter snapshot strictly before date.
 with sqlite3.connect('file:'+str((OUT/'industry_history.sqlite').as_posix())+'?mode=ro&immutable=1',uri=True) as c:
  sect=pd.read_sql_query('select * from industry',c)
  snapshots=pd.read_sql_query('select * from coverage',c)
 assert (sect.update_date<=sect.snapshot).all()
 # Do not pool industries across taxonomy schemes; calculate same-date relative strength only.
 s=z.reset_index();s['snapshot']=(s.datetime.dt.to_period('Q')-1).dt.end_time.dt.strftime('%Y-%m-%d')
 sect.rename(columns={'symbol':'instrument'},inplace=True)
 s=s.merge(sect[['snapshot','instrument','industry','classification']],on=['snapshot','instrument'],how='left',validate='many_to_one',sort=False)
 keys=['datetime','classification','industry'];g=s.groupby(keys,sort=False,observed=True)
 s['sector_count']=g.r20.transform('count').astype('float32')
 s['sector_m20']=g.r20.transform('median');s['sector_m60']=g.r60.transform('median');s['sector_vol60']=g.vol60.transform('median')
 s['sector_relative20']=s.r20-s.sector_m20;s['sector_relative60']=s.r60-s.sector_m60
 s.loc[s.sector_count.lt(8),SECTOR]=np.nan
 for c in SECTOR:s[c]=s[c].astype('float32')
 s=s.drop(columns=['snapshot','industry','classification'])
 # Market regime factors only from exchange index closes available at decision date.
 idx=pd.read_csv(ROOT/'index_regimes'/'sh000300_daily.csv',parse_dates=['date']).set_index('date').sort_index().close
 ix5=pd.read_csv(ROOT/'index_regimes'/'sh000905_daily.csv',parse_dates=['date']).set_index('date').sort_index().close
 market=pd.DataFrame(index=idx.index)
 for n in (20,60,120):market[f'idx300_r{n}']=idx.pct_change(n,fill_method=None)
 market['idx300_dd120']=idx/idx.rolling(120,min_periods=120).max()-1
 market['idx300_vol60']=idx.pct_change(fill_method=None).rolling(60,min_periods=60).std()
 for n in (20,60):market[f'idx500_rel{n}']=ix5.pct_change(n,fill_method=None)-market[f'idx300_r{n}']
 s=s.merge(market.reset_index().rename(columns={'date':'datetime'}),on='datetime',how='left',validate='many_to_one')
 # PMI vintage uses only contemporaneous archived official releases, strictly before decision date.
 pmi=pd.DataFrame([r for r in json.loads((OUT/'pmi_vintage.json').read_text(encoding='utf8')) if not r.get('missing')])
 pmi['available']=pd.to_datetime(pmi.available);pmi=pmi.sort_values('available').drop_duplicates('available',keep='last')
 pmi['pmi_level']=pmi.pmi-50;pmi['pmi_change']=pmi.pmi.diff()
 s=pd.merge_asof(s.sort_values('datetime'),pmi[['available','pmi_level','pmi_change']],left_on='datetime',right_on='available',direction='backward',allow_exact_matches=False)
 s['pmi_age']=(s.datetime-s.available).dt.days
 assert (s.loc[s.available.notna(),'available']<s.loc[s.available.notna(),'datetime']).all()
 s.loc[s.pmi_age.gt(150),MACRO]=np.nan
 s=s.drop(columns=['available'])
 z=s.set_index(['instrument','datetime']).sort_index();del s
 manifest={'base':list(ot.PRICE)+public+['cost_proxy'],'added':RISK+SECTOR+MARKET+MACRO,'rows':len(z),'industry_snapshots':int((snapshots.status=='complete').sum()),'industry_rows':len(sect),'pmi_verified':len(pmi),'coverage':{c:float(z[c].notna().mean()) for c in RISK+SECTOR+MARKET+MACRO},'label_coverage':{f'net{h}':int(z[f'net{h}'].notna().sum()) for h in (10,20)},'cost':'representative round lots around RMB3000; min commission 5, approximate transfer/slippage, historical stamp duty; labels adjusted-open estimates, execution tested separately','macro':'quarter-end-month official PMI contemporaneous dated archive, max age 150d; no revised current-vintage GDP or PMI backfill; gaps missing','sector':'point-in-time prior quarter, taxonomy-qualified, peer group >=8'}
 for c in manifest['base']+manifest['added']+['net10','net20']:z[c]=pd.to_numeric(z[c],errors='coerce').replace([np.inf,-np.inf],np.nan).astype('float32')
 temp=target.with_suffix('.tmp');z.to_parquet(temp,compression='snappy');temp.replace(target);save('feature_manifest.json',manifest)
 progress('features_ready',rows=len(z),industry_snapshots=manifest['industry_snapshots'],pmi_verified=manifest['pmi_verified'])
 return z,manifest
def measure(z,pr,h):
 a=pd.DataFrame({'date':z.index.get_level_values('datetime'),'actual':z[f'net{h}'].values,'score':pr})
 a['pred_rank']=a.groupby('date').score.rank(pct=True,method='first')
 a['actual_rank']=a.groupby('date').actual.rank(pct=True)
 ic=a.groupby('date')[['pred_rank','actual_rank']].corr().iloc[::2,1]
 top=a[a.pred_rank>=.90].groupby('date').actual.mean()
 allr=a.groupby('date').actual.mean();ex=(top-allr).dropna()
 def n(x):return float(x) if np.isfinite(x) else None
 return {'rank_ic':n(ic.mean()),'top_mean':n(top.mean()),'all_mean':n(allr.mean()),'top_excess':n(ex.mean()),'top_std':n(top.std()),'objective':n(top.mean()-.25*top.std()),'rows':int(len(a)),'weeks':int(len(top))}
def cuts(z,h,y):
 d=z.index.get_level_values('datetime');end=z[f'end{h}'];valid=z[f'net{h}'].notna()
 split=pd.Timestamp(f'{y-1}-01-01');finish=pd.Timestamp(f'{y}-01-01')
 tr=z.loc[(d>=pd.Timestamp(f'{max(2008,y-7)}-01-01'))&(d<split)&(end<split)&valid]
 va=z.loc[(d>=split)&(d<finish)&(end<finish)&valid]
 full=z.loc[(d>=pd.Timestamp(f'{max(2008,y-6)}-01-01'))&(d<finish)&(end<finish)&valid]
 assert len(tr)>1000 and len(va)>1000 and tr[f'end{h}'].max()<split and va[f'end{h}'].max()<finish and full[f'end{h}'].max()<finish
 return tr,va,full
def fit(z,manifest,y,name,predict=True):
 h,add=VARS[name];mp=OUT/f'{y}_{name}_model.txt'; metp=OUT/f'{y}_{name}_metrics.json';sigp=OUT/f'{y}_{name}_signals.parquet'
 if mp.exists() and metp.exists() and (not predict or sigp.exists()):return
 tr,va,full=cuts(z,h,y)
 features=manifest['base']+(manifest['added'] if add else [])
 use=[c for c in features if c in manifest['base'] or min(tr[c].notna().mean(),va[c].notna().mean())>=.15]
 common=dict(objective='regression',metric='l2',verbosity=-1,num_threads=5,seed=37,force_col_wise=True,bagging_fraction=.85,bagging_freq=1)
 # Only validation year chooses model; test-year results cannot affect this fit.
 trials=[]
 for i,param in enumerate(PARAMS):
  train=lgb.Dataset(tr[use],label=tr[f'net{h}'].clip(-.35,.35));valid=lgb.Dataset(va[use],label=va[f'net{h}'].clip(-.35,.35),reference=train)
  mdl=lgb.train({**common,**param},train,num_boost_round=150,valid_sets=[valid],callbacks=[lgb.early_stopping(15,verbose=False)])
  metric=measure(va,mdl.predict(va[use]),h);trials.append({'parameters':param,'iterations':int(mdl.best_iteration),'metrics':metric})
  progress('training',year=y,model=name,trial=i+1,trials=3,validation=metric)
  del train,valid,mdl
 best=max(trials,key=lambda a: -math.inf if a['metrics']['objective'] is None else a['metrics']['objective'])
 model=lgb.train({**common,**best['parameters']},lgb.Dataset(full[use],label=full[f'net{h}'].clip(-.35,.35)),num_boost_round=max(1,best['iterations']))
 model.save_model(str(mp))
 result={'year':y,'model':name,'horizon':h,'features':use,'training_rows':len(full),'train_label_max':str(full[f'end{h}'].max().date()),'validation_year':y-1,'trials':trials,'best':best}
 if predict:
  # Only decision rows with trade_date in y. Forward outcome is for diagnostics only.
  decision=z.loc[z.trade_date.dt.year.eq(y)].copy()
  decision['score']=model.predict(decision[use])
  sig=decision[['trade_date','raw_close','volume','score']].reset_index()
  sig.to_parquet(sigp,index=False)
  diag=decision.loc[decision[f'net{h}'].notna() & decision[f'end{h}'].lt(pd.Timestamp(f'{y+1}-01-01'))]
  result['test_diagnostic']=measure(diag,diag.score.to_numpy(),h)
 save(metp.name,result)
def main():
 # Supervisor started while preparation jobs running. Wait for verified completion or bounded pause.
 deadline=time.monotonic()+90*60
 while True:
  states={}
  for s in ('label','industry','pmi'):
   p=OUT/f'{s}_progress.json'
   try:states[s]=json.loads(p.read_text(encoding='utf8')).get('stage')
   except Exception:states[s]='missing'
  if all(x=='complete' for x in states.values()):break
  if time.monotonic()>deadline:progress('stopped',reason='prep deadline',states=states);return
  progress('waiting_for_preparation',states=states);time.sleep(30)
 try:
  z,manifest=prepare()
  for y in YEARS:
   for name in VARS:fit(z,manifest,y,name)
  # 2027 candidate models trained using labels available before 2027; no 2027 data yet.
  for name in VARS:fit(z,manifest,2027,name,predict=False)
  progress('models_complete',models=36,validation_trials=108)
 except Exception as e:
  progress('stopped',error=type(e).__name__,message=str(e)[:300]);raise
if __name__=='__main__':main()

