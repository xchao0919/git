"""Chronological model research; independent sandbox, no trades or modifications to existing account."""
import os,sys,time,json,sqlite3,traceback
from pathlib import Path
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(OUT.parent))
import numpy as np,pandas as pd,lightgbm as lgb,qlib
from qlib.data import D
import market_rank as mr
BASE=mr.FEATURES
EXTRA=["r1","r10","r120","vol60","liq20","range20","draw60","gap","relative_volume5"]
FIELDS=BASE+EXTRA
START=time.monotonic()
LIMIT=55*60
def put(name,data):
 p=OUT/name;t=p.with_suffix(".tmp")
 t.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8");t.replace(p)
def progress(stage,**kw):
 put("progress.json",{"stage":stage,"elapsed_seconds":round(time.monotonic()-START,1),**kw})
def build():
 qlib.init(provider_uri=str(mr.HISTORY),kernels=2)
 archive=pd.read_csv(mr.HISTORY/"instruments"/"all.txt",sep="\t",header=None,names=["symbol","start","end"])
 syms=sorted(set(archive.symbol))
 cal=pd.DatetimeIndex(pd.read_csv(mr.HISTORY/"calendars"/"day.txt",header=None)[0].astype(str))
 cal=cal[(cal>=pd.Timestamp("2021-06-01"))&(cal<=pd.Timestamp("2026-12-30"))]
 sample=cal[::5]
 parts=[]
 for i in range(0,len(syms),500):
  d=D.features(syms[i:i+500],["$adjclose","$close","$open","$high","$low","$factor","$volume","$amount"],start_time="2021-06-01",end_time="2026-12-30",freq="day",disk_cache=0).sort_index()
  d.columns=["p","nc","no","nh","nl","factor","nv","amount"]
  d=d.astype("float32")
  d["raw_close"]=d.nc/d.factor; d["volume"]=d.nv*d.factor
  g=d.groupby(level="instrument",sort=False)
  f=pd.DataFrame(index=d.index)
  for n in (1,5,10,20,60,120):f["r"+str(n)]=g.p.pct_change(n,fill_method=None)
  daily=f.r1
  for n in (20,60):
   f["vol"+str(n)]=daily.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(n,min_periods=n).std())
  av=g.volume.transform(lambda x:x.rolling(20,min_periods=20).mean())
  f["vrel"]=d.volume/av.replace(0,np.nan)
  f["relative_volume5"]=g.volume.transform(lambda x:x.rolling(5,min_periods=5).mean())/av.replace(0,np.nan)
  f["liq"]=np.log1p(d.amount.clip(lower=0))
  f["liq20"]=f.liq.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(20,min_periods=20).mean())
  f["trend"]=d.p/g.p.transform(lambda x:x.rolling(60,min_periods=60).mean())-1
  rng=(d.nh-d.nl)/d.nc.replace(0,np.nan)
  f["range20"]=rng.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(20,min_periods=20).mean())
  f["draw60"]=d.p/g.p.transform(lambda x:x.rolling(60,min_periods=60).max())-1
  f["gap"]=d.no/g.nc.shift(1)-1
  # Strict 5 trading sessions; labels never cross missing calendar rows.
  dates=d.index.get_level_values("datetime")
  seq=pd.Series(cal.get_indexer(dates),index=d.index)
  future=seq.groupby(level="instrument",sort=False).shift(-5)
  f["label"]=(g.p.shift(-5)/d.p-1).where((future-seq)==5)
  f["target_date"]=pd.Series(dates,index=d.index).groupby(level="instrument",sort=False).shift(-5)
  f["raw_close"]=d.raw_close; f["volume"]=d.volume
  f=f.replace([np.inf,-np.inf],np.nan)
  f=f.loc[dates.isin(sample)&f[BASE].notna().all(axis=1)&f.raw_close.gt(0)&f.volume.gt(0)]
  parts.append(f)
  progress("building_features",instruments=min(i+500,len(syms)),total_instruments=len(syms))
  print("FEATURE",min(i+500,len(syms)),len(syms),flush=True)
 z=pd.concat(parts).sort_index()
 # Use full point-in-time cross section for rank transforms before common affordability screen.
 z[FIELDS]=z[FIELDS].groupby(level="datetime",sort=False).rank(pct=True).astype("float32")
 inst=z.index.get_level_values("instrument")
 lot=np.where(inst.str.startswith("SH688"),200,100)
 # Price and liquidity filter uses only information at the signal date. Not a verified historical ST rule.
 z=z.loc[(z.raw_close>=3)&(z.raw_close*lot<=3250)&(z.liq20>=.30)].copy()
 z=z.dropna(subset=["label","target_date"])
 z=z.loc[(z.index.get_level_values("datetime")>="2022-01-01") & (z.target_date<=pd.Timestamp("2026-12-31"))].copy()
 z.to_pickle(OUT/"weekly_price_sample.pkl")
 print("SAMPLE",len(z),"dates",z.index.get_level_values("datetime").nunique(),flush=True)
 return z
def nz(v):return float(v) if np.isfinite(v) else None
def met(z,score):
 a=pd.DataFrame({"date":z.index.get_level_values("datetime"),"actual":z.label.values,"score":score})
 a["actual_rank"]=a.groupby("date").actual.rank()
 a["score_rank"]=a.groupby("date").score.rank()
 ic=a.groupby("date")[["actual_rank","score_rank"]].corr().iloc[::2,1]
 a["pct"]=a.groupby("date").score.rank(pct=True,method="first")
 allr=a.groupby("date").actual.mean()
 top=a.loc[a.pct>=.9].groupby("date").actual.mean()
 ex=(top-allr).dropna()
 return {"rank_ic":nz(ic.mean()),"top_mean":nz(top.mean()),"all_mean":nz(allr.mean()),"top_excess":nz(ex.mean()),"positive_excess_fraction":nz((ex>0).mean()),"weeks":int(len(ex)),"rows":int(len(a))}
def target(z,mode):
 y=z.label
 if mode=="rank":return y.groupby(level="datetime").rank(pct=True)-.5
 if mode=="excess":return (y-y.groupby(level="datetime").transform("mean")).clip(-.20,.20)
 return y.clip(-.20,.20)
def split(z,year):
 dates=z.index.get_level_values("datetime")
 train=z.loc[(dates<pd.Timestamp(f"{year}-01-01"))&(z.target_date<pd.Timestamp(f"{year}-01-01"))]
 val=z.loc[(dates>=pd.Timestamp(f"{year}-01-01"))&(dates<=pd.Timestamp(f"{year}-12-31"))&(z.target_date<=pd.Timestamp(f"{year}-12-31"))]
 return train,val
def model_fit(train,valid,features,c):
 p=dict(objective="regression",metric="l2",verbosity=-1,num_threads=5,seed=11,force_col_wise=True,feature_fraction=c["feature_fraction"],bagging_fraction=.85,bagging_freq=1,num_leaves=c["leaves"],min_data_in_leaf=c["min_leaf"],learning_rate=c["lr"],lambda_l2=c["l2"],max_depth=c["depth"])
 a=lgb.Dataset(train[features],label=target(train,c["label"]))
 b=lgb.Dataset(valid[features],label=target(valid,c["label"]),reference=a)
 return lgb.train(p,a,num_boost_round=100,valid_sets=[b],callbacks=[lgb.early_stopping(10,verbose=False)])
def choose(z,features,prefix,n):
 rng=np.random.default_rng(42)
 records=[];best=-1e9;winner=None
 configs=[dict(label="rank",leaves=16,min_leaf=200,lr=.04,l2=5.,depth=4,feature_fraction=.85)]
 while len(configs)<n:
  configs.append(dict(label=str(rng.choice(["rank","raw","excess"])),leaves=int(rng.choice([8,16,24,32,48])),min_leaf=int(rng.choice([100,200,400,800])),lr=float(rng.choice([.025,.04,.07])),l2=float(rng.choice([1.,5.,15.])),depth=int(rng.choice([3,4,5,6])),feature_fraction=float(rng.choice([.7,.85,1.]))))
 for i,c in enumerate(configs,1):
  if time.monotonic()-START>LIMIT-240:break
  vals=[]; rounds=[]
  for year in (2024,2025):
   tr,va=split(z,year)
   m=model_fit(tr,va,features,c)
   vals.append(met(va,m.predict(va[features])));rounds.append(m.best_iteration)
  # Optimize economically relevant research proxy, penalty for bad year; no 2026 selection.
  excess=[v["top_excess"] for v in vals]
  objective=float(np.mean(excess)-.5*np.std(excess))
  rec={"trial":i,"config":c,"validation_2024":vals[0],"validation_2025":vals[1],"objective":objective,"iterations":rounds}
  records.append(rec);put(prefix+"_trials.json",records)
  if objective>best:best=objective;winner=rec
  progress(prefix+"_training",completed=i,total=len(configs),best_trial=winner["trial"],best_validation_objective=best)
  print(prefix,i,"/",len(configs),"objective",round(objective,6),"best",round(best,6),flush=True)
 if winner is None:raise RuntimeError("No training trials completed")
 # Freeze selected config and median iterations (no 2026 labels in training or early stopping).
 c=winner["config"];tr,te=split(z,2026)
 params=dict(objective="regression",metric="l2",verbosity=-1,num_threads=5,seed=11,force_col_wise=True,feature_fraction=c["feature_fraction"],bagging_fraction=.85,bagging_freq=1,num_leaves=c["leaves"],min_data_in_leaf=c["min_leaf"],learning_rate=c["lr"],lambda_l2=c["l2"],max_depth=c["depth"])
 m=lgb.train(params,lgb.Dataset(tr[features],label=target(tr,c["label"])),num_boost_round=max(1,int(np.median(winner["iterations"]))))
 m.save_model(str(OUT/(prefix+"_model.txt")))
 result={"completed_trials":len(records),"winner":winner,"diagnostic_2026":met(te,m.predict(te[features])),"features":features,"note":"Weekly research proxy; not actual fills or net returns. 2026 is previously examined, not a fresh holdout."}
 put(prefix+"_result.json",result)
 return result
def add_events(z):
 with sqlite3.connect(OUT/"public_events.sqlite") as db:
  fs=pd.read_sql_query("SELECT * FROM financial",db)
  ev=pd.read_sql_query("SELECT * FROM announcements",db)
  cv=pd.read_sql_query("SELECT * FROM coverage",db)
 x=z.reset_index()
 x["code"]=x.instrument.str[-6:]
 ffeatures=["fin_yoy_revenue","fin_yoy_profit","fin_roe","fin_gross_margin","fin_profit_margin","fin_age_days"]
 efeats=[]
 if len(fs):
  fs["available"]=pd.to_datetime(fs.available);fs["period"]=pd.to_datetime(fs.period)
  fs=fs.sort_values(["symbol","available","period"])
  fs=fs.loc[fs.period.eq(fs.groupby("symbol").period.cummax())].copy()
  fs=fs.rename(columns={"symbol":"instrument","yoy_revenue":"fin_yoy_revenue","yoy_profit":"fin_yoy_profit","roe":"fin_roe","gross_margin":"fin_gross_margin"})
  fs["fin_profit_margin"]=fs.profit/fs.revenue.replace(0,np.nan)
  fs=fs.sort_values(["available","instrument","period"]).drop_duplicates(["instrument","available"],keep="last")
  x=pd.merge_asof(x.sort_values(["datetime","instrument"]),fs[["instrument","available","period"]+ffeatures[:-1]],left_on="datetime",right_on="available",by="instrument",direction="backward",allow_exact_matches=False)
  x["fin_age_days"]=(x.datetime-x.period).dt.days
  x.loc[x.fin_age_days>550,ffeatures]=np.nan
  x=x.drop(columns=["available","period"])
 else:
  for c in ffeatures:x[c]=np.nan
 if len(ev):
  ev["available"]=pd.to_datetime(ev.available)
 else:ev=pd.DataFrame(columns=["code","available","type"])
 # Coverage must be complete across the entire 30-day observation window; absent coverage means unknown, not zero.
 for typ in ["award","tender","risk","delist"]:
  col="event_"+typ+"_30d";efeats.append(col)
  good=set(cv.loc[(cv.kind==typ)&(cv.complete==1),"scope"])
  dates=pd.DatetimeIndex(x.datetime.unique())
  complete={d:all(str(m) in good for m in pd.period_range(d-pd.Timedelta(days=30),d-pd.Timedelta(days=1),freq="M")) for d in dates}
  counts=np.full(len(x),np.nan)
  groups=ev.loc[ev.type==typ].groupby("code").available.apply(lambda v:np.sort(v.to_numpy(dtype="datetime64[ns]"))) if len(ev) else {}
  for code,indices in x.groupby("code",sort=False).indices.items():
   d=x.datetime.iloc[indices].to_numpy(dtype="datetime64[ns]")
   arr=groups.get(code,np.array([],dtype="datetime64[ns]"))
   n=np.searchsorted(arr,d,side="left")-np.searchsorted(arr,d-np.timedelta64(30,"D"),side="left")
   goodrows=np.array([complete[pd.Timestamp(v)] for v in d])
   counts[indices]=np.where(goodrows,n,np.nan)
  x[col]=counts
 x=x.set_index(["instrument","datetime"]).sort_index().drop(columns=["code"])
 feats=ffeatures+efeats
 for c in feats: x[c]=pd.to_numeric(x[c],errors="coerce").replace([np.inf,-np.inf],np.nan).astype("float32")
 cov={}
 for year in (2024,2025,2026):
  m=x.index.get_level_values("datetime").year==year
  cov[str(year)]={c:float(x.loc[m,c].notna().mean()) for c in feats}
 # Need real coverage across both validation years, not only recent news.
 usable=[c for c in feats if min(cov[str(y)][c] for y in (2024,2025,2026))>=.25]
 put("feature_coverage.json",{"financial_rows":len(fs),"announcement_rows":len(ev),"coverage":cov,"used_features":usable,"disclosure_availability":"strictly before signal date; latest financial revision timestamp; incomplete keyword coverage unknown","limitations":"CNINFO keyword disclosures, not full news or tender registry; financial aggregates may be revised."})
 return x,usable
def main():
 progress("loading")
 z=build()
 _,te=split(z,2026)
 baseline=lgb.Booster(model_file=str(mr.ROOT/"market_lgb.txt"))
 old=lgb.Booster(model_file=str(mr.BASE/"training_100"/"best_model.txt"))
 put("comparators.json",{"original_on_common_screen":met(te,baseline.predict(te[BASE])),"previous_100_winner_on_common_screen":met(te,old.predict(te[BASE])),"simple_momentum":met(te,te.r60),"simple_reversal":met(te,-te.r5),"universe_note":"Common price >=3; min_lot cost <=3250; 20-day liquidity rank >=30%; labels with missing future sessions excluded."})
 price=choose(z,FIELDS,"price_only",32)
 progress("waiting_for_public_data",price_only_trials=price["completed_trials"])
 # Wait for the bounded collector, but allow enough time for a second training comparison.
 while not (OUT/"collection_result.json").exists() and time.monotonic()-START<34*60:
  time.sleep(20)
 x,features=add_events(z)
 if features:
  event=choose(x,FIELDS+features,"price_plus_public",24)
 else:
  event={"note":"Insufficient historical financial/announcement coverage to compare fairly. No event model claimed."}
 put("final_result.json",{"price_only":price,"price_plus_public":event,"coverage":json.loads((OUT/"feature_coverage.json").read_text()),"comparators":json.loads((OUT/"comparators.json").read_text()),"status":"Research only; no orders. Keep prior paper account and historical diagnostic."})
 progress("complete")
if __name__=="__main__":
 try:main()
 except Exception as e:
  progress("error",error=type(e).__name__+": "+str(e))
  traceback.print_exc()
  raise

