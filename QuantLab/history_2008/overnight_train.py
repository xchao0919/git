"""Long-horizon research, separate from the live/ETF paper ledger. No real orders."""
import os,sys,time,json,sqlite3,math,html,argparse
from pathlib import Path
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
OUT=ROOT/"overnight"
OUT.mkdir(exist_ok=True)
sys.path.insert(0,str(BASE))
sys.path.insert(0,str(BASE/"optimization_next"))
import numpy as np,pandas as pd,lightgbm as lgb,qlib
from qlib.data import D
import market_rank as mr
import optimize as opt
CAL=pd.DatetimeIndex(pd.read_csv(mr.HISTORY/"calendars"/"day.txt",header=None)[0].astype(str))
SYMS=sorted(set(pd.read_csv(mr.HISTORY/"instruments"/"all.txt",sep="\t",header=None)[0].astype(str)))
PRICE=opt.FIELDS
BASIC=opt.BASE
YEARS=[2012,2015,2018,2020,2022,2024,2025,2026]
KINDS=["award","tender","risk","delist","major_contract","earnings_forecast","investigation","penalty","restructuring","dividend","suspension"]
CAPITALS=[5000,10000,15000,20000]
FIRST=CAL[~CAL.to_period("W-SUN").duplicated()]
TRADE_MAP={CAL[CAL.get_loc(d)-1]:d for d in FIRST if CAL.get_loc(d)>0 and d.year>=2008}
SIGNAL_SET=pd.DatetimeIndex(list(TRADE_MAP))
DEADLINE=pd.Timestamp("2027-01-01 09:40:00")
def now():return pd.Timestamp.now()
def check():
 if now()>DEADLINE:raise TimeoutError("Overnight deadline reached; completed checkpoints preserved")
def save(name,obj):
 p=OUT/name;t=p.with_suffix(".tmp")
 t.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8");t.replace(p)
def prog(stage,**kwargs):
 save("progress.json",{"stage":stage,"checked":now().isoformat(),**kwargs})
 print(stage,kwargs,flush=True)
def provider():
 qlib.init(provider_uri=str(mr.HISTORY),kernels=2)
def blocks(start,end,batch=200,symbols=SYMS):
 for i in range(0,len(symbols),batch):
  check()
  d=D.features(symbols[i:i+batch],["$adjclose","$close","$open","$high","$low","$factor","$volume","$amount"],start_time=str(start),end_time=str(end),freq="day",disk_cache=0).sort_index()
  if d.empty:continue
  d.columns=["p","nc","no","nh","nl","factor","nv","amount"]
  d=d.astype("float32");d["raw_close"]=d.nc/d.factor;d["raw_open"]=d.no/d.factor;d["volume"]=d.nv*d.factor
  yield i,d
def build_price():
 path=OUT/"weekly_price.parquet"
 if path.exists():return pd.read_parquet(path)
 provider();parts=[]
 for i,d in blocks("2006-01-01","2026-12-30"):
  g=d.groupby(level="instrument",sort=False);f=pd.DataFrame(index=d.index)
  for n in (1,5,10,20,60,120):f["r"+str(n)]=g.p.pct_change(n,fill_method=None)
  for n in (20,60):f["vol"+str(n)]=f.r1.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(n,min_periods=n).std())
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
  dates=d.index.get_level_values("datetime")
  seq=pd.Series(CAL.get_indexer(dates),index=d.index)
  future=seq.groupby(level="instrument",sort=False).shift(-5)
  f["label"]=(g.p.shift(-5)/d.p-1).where((future-seq)==5)
  f["target_date"]=pd.Series(dates,index=d.index).groupby(level="instrument",sort=False).shift(-5)
  f["raw_close"]=d.raw_close;f["volume"]=d.volume
  f=f.replace([np.inf,-np.inf],np.nan)
  # Decision candidates do not depend on availability of forward-return label.
  f=f.loc[dates.isin(SIGNAL_SET)&f[BASIC].notna().all(axis=1)&f.raw_close.gt(0)&f.volume.gt(0)].copy()
  for col in PRICE+["label","raw_close","volume"]:f[col]=f[col].astype("float32")
  parts.append(f);prog("price_features",instruments=min(i+200,len(SYMS)),total=len(SYMS),weekly_rows=sum(len(x) for x in parts))
 z=pd.concat(parts).sort_index();del parts
 z[PRICE]=z[PRICE].groupby(level="datetime",sort=False).rank(pct=True).astype("float32")
 z=z.loc[z.raw_close.ge(3)&z.liq20.ge(.30)].copy()
 z["trade_date"]=pd.Series(z.index.get_level_values("datetime"),index=z.index).map(TRADE_MAP)
 assert z.trade_date.notna().all() and (z.trade_date.to_numpy()>z.index.get_level_values("datetime").to_numpy()).all()
 tmp=path.with_suffix(".tmp");z.to_parquet(tmp,compression="snappy");tmp.replace(path)
 prog("price_ready",rows=len(z),dates=z.index.get_level_values("datetime").nunique(),earliest=str(z.index.get_level_values("datetime").min()),latest=str(z.index.get_level_values("datetime").max()))
 return z
def load_events():
 with sqlite3.connect("file:"+str((ROOT/"public_events.sqlite").as_posix())+"?mode=ro",uri=True) as c:
  fs=pd.read_sql_query("SELECT * FROM financial",c)
  ev=pd.read_sql_query("SELECT a.code,a.available,t.kind FROM announcements a JOIN event_tags t ON a.id=t.id",c,dtype={"code":str})
  cv=pd.read_sql_query("SELECT * FROM coverage",c)
 return fs,ev,cv
def merge_public(z,fs,ev,cv):
 f=fs.copy();f["available"]=pd.to_datetime(f.available,errors="coerce");f["period"]=pd.to_datetime(f.period,errors="coerce")
 f=f.dropna(subset=["available","period"]).sort_values(["symbol","available","period"])
 f=f.loc[f.period.eq(f.groupby("symbol").period.cummax())].rename(columns={"symbol":"instrument","yoy_revenue":"fin_yoy_revenue","yoy_profit":"fin_yoy_profit","roe":"fin_roe","gross_margin":"fin_gross_margin"})
 f["fin_profit_margin"]=f.profit/f.revenue.replace(0,np.nan)
 ff=["fin_yoy_revenue","fin_yoy_profit","fin_roe","fin_gross_margin","fin_profit_margin","fin_age_days"]
 f=f.sort_values(["available","instrument","period"]).drop_duplicates(["instrument","available"],keep="last")
 x=z.reset_index()
 x=pd.merge_asof(x.sort_values(["datetime","instrument"]),f[["instrument","available","period"]+ff[:-1]],left_on="datetime",right_on="available",by="instrument",direction="backward",allow_exact_matches=False)
 x["fin_age_days"]=(x.datetime-x.period).dt.days
 x.loc[(x.fin_age_days>550)|(x.fin_age_days<0),ff]=np.nan
 x=x.drop(columns=["available","period"])
 x["code"]=x.instrument.str[-6:]
 ev=ev.copy();ev["available"]=pd.to_datetime(ev.available,errors="coerce");ev=ev.dropna(subset=["available"])
 dates=pd.DatetimeIndex(x.datetime.unique())
 by_code=x.groupby("code",sort=False).indices
 counts_features=[]
 for typ in KINDS:
  check();col="event_"+typ+"_30d";counts_features.append(col)
  good=set(cv.loc[(cv.kind==typ)&(cv.complete==1),"scope"])
  complete={d:all(str(m) in good for m in pd.period_range(d-pd.Timedelta(days=30),d-pd.Timedelta(days=1),freq="M")) for d in dates}
  groups=ev.loc[ev.kind==typ].groupby("code").available.apply(lambda v:np.sort(v.to_numpy(dtype="datetime64[ns]")))
  counts=np.full(len(x),np.nan,dtype="float32")
  valid=x.datetime.map(complete).to_numpy()
  for code,idx in by_code.items():
   dt=x.datetime.iloc[idx].to_numpy(dtype="datetime64[ns]")
   arr=groups.get(code,np.array([],dtype="datetime64[ns]"))
   n=np.searchsorted(arr,dt,side="left")-np.searchsorted(arr,dt-np.timedelta64(30,"D"),side="left")
   counts[idx]=np.where(valid[idx],n,np.nan)
  x[col]=counts;prog("public_features",feature=col,valid_fraction=float(np.isfinite(counts).mean()))
 allf=ff+counts_features
 for c in allf:x[c]=pd.to_numeric(x[c],errors="coerce").replace([np.inf,-np.inf],np.nan).astype("float32")
 x=x.drop(columns=["code"]).set_index(["instrument","datetime"]).sort_index()
 cover={str(y):{c:float(x.loc[x.index.get_level_values("datetime").year==y,c].notna().mean()) for c in allf} for y in range(2008,2027)}
 save("feature_coverage.json",{"financial_rows":len(fs),"event_tags":len(ev),"monthly_coverage":cv.groupby("kind").complete.agg(["count","sum"]).reset_index().to_dict("records"),"by_year":cover,"point_in_time":"strictly prior date, finance max disclosure/update, missing scopes unknown; current-vintage macro excluded"})
 return x,allf,ev
def subset(z,y,lookback):
 d=z.index.get_level_values("datetime")
 first=pd.Timestamp(f"{y-lookback}-01-01");stop=pd.Timestamp(f"{y}-01-01")
 return z.loc[(d>=first)&(d<stop)&(z.target_date<stop)&z.label.notna()]
def labeled_year(z,y):
 d=z.index.get_level_values("datetime")
 return z.loc[(d.year==y)&(z.target_date<=pd.Timestamp(f"{y}-12-31"))&z.label.notna()]
CONFIGS=[
 dict(label="rank",leaves=16,min_leaf=250,lr=.04,l2=8.,depth=4,feature_fraction=.85),
 dict(label="excess",leaves=24,min_leaf=300,lr=.035,l2=12.,depth=5,feature_fraction=.85),
 dict(label="raw",leaves=8,min_leaf=400,lr=.05,l2=8.,depth=3,feature_fraction=.8),
 dict(label="rank",leaves=32,min_leaf=150,lr=.025,l2=15.,depth=5,feature_fraction=.7)
]
def fit(z,year,features,name):
 tr=subset(z,year-1,5);va=labeled_year(z,year-1)
 assert len(tr)>10000 and len(va)>1000
 use=[f for f in features if f in PRICE or min(tr[f].notna().mean(),va[f].notna().mean())>=.25]
 trials=[]
 for i,c in enumerate(CONFIGS,1):
  check();m=opt.model_fit(tr,va,use,c)
  me=opt.met(va,m.predict(va[use]));obj=me["top_excess"]
  if obj is None:continue
  trials.append({"trial":i,"config":c,"iterations":int(m.best_iteration),"validation":me,"objective":obj})
  save(f"{year}_{name}_trials.json",trials);prog("training",year=year,model=name,trial=i,total=len(CONFIGS),validation_year=year-1)
 best=max(trials,key=lambda r:r["objective"]);c=best["config"]
 tr=subset(z,year,6)
 params=dict(objective="regression",metric="l2",verbosity=-1,num_threads=5,seed=11,force_col_wise=True,feature_fraction=c["feature_fraction"],bagging_fraction=.85,bagging_freq=1,num_leaves=c["leaves"],min_data_in_leaf=c["min_leaf"],learning_rate=c["lr"],lambda_l2=c["l2"],max_depth=c["depth"])
 model=lgb.train(params,lgb.Dataset(tr[use],label=opt.target(tr,c["label"])),num_boost_round=max(1,best["iterations"]))
 model.save_model(str(OUT/f"{year}_{name}_model.txt"))
 diag=labeled_year(z,year);me=opt.met(diag,model.predict(diag[use]))
 decision=z.loc[z.trade_date.dt.year.eq(year)].copy()
 dp=decision[["trade_date","raw_close","volume"]].copy();dp["score"]=model.predict(decision[use]);dp=dp.reset_index()
 save(f"{year}_{name}_model_metrics.json",{"year":year,"variant":name,"training_rows":len(tr),"validation_year":year-1,"trials":trials,"best":best,"features":use,"diagnostic":me,"decision_rows":len(dp)})
 dp.to_parquet(OUT/f"{year}_{name}_signals.parquet",index=False)
 return dp
def risk_data(ev,cv):
 good={(k,s) for k,s in cv.loc[cv.complete==1,["kind","scope"]].itertuples(index=False,name=None)}
 events=ev[ev.kind.isin(["risk","delist"])].groupby("code").available.apply(lambda v:np.sort(v.dropna().to_numpy(dtype="datetime64[ns]"))).to_dict()
 return events,good
def safe_risk(code,day,events,good):
 start=day-pd.Timedelta(days=90)
 if not all((k,str(m)) in good for k in ("risk","delist") for m in pd.period_range(start,day-pd.Timedelta(days=1),freq="M")):return False
 a=events.get(code,np.array([],dtype="datetime64[ns]"))
 return np.searchsorted(a,np.datetime64(day),side="left")==np.searchsorted(a,np.datetime64(start),side="left")
def daily(year):
 path=OUT/f"{year}_daily.parquet"
 if path.exists():return pd.read_parquet(path)
 days=CAL[CAL.year==year];prior=CAL[CAL.get_loc(days[0])-1]
 # For 2026 use the already verified annual replay source including Dec 31.
 if year==2026:
  d=pd.read_csv(BASE/"annual_2026"/"daily_execution.csv.gz",parse_dates=["datetime"])
  d["factor"]=d.adjclose/d.raw_close.replace(0,np.nan)
  d=d[["instrument","datetime","raw_close","raw_open","volume","factor"]].drop_duplicates(["instrument","datetime"])
 else:
  parts=[]
  for i,d in blocks(prior.date(),days[-1].date(),400):
   keep=d[["raw_close","raw_open","volume","factor"]].loc[d.raw_close.gt(0)].reset_index()
   parts.append(keep)
  d=pd.concat(parts,ignore_index=True)
 d.to_parquet(path,index=False,compression="snappy")
 return d
def fee(side,qty,p):
 v=float(qty*p);return round(max(5.,v*.0003)+v*.00001+v*.0005+(v*.0005 if side=="SELL" else 0.),2)
def lot(s):return 200 if s.startswith(("SH688","SH689")) else 100
def replay(year,cap,variant,signals,book,days,events,good):
 holdings={};cash=float(cap);ledger=[];curve=[];borders=0;stale=0;actions=0;costs=0.;gross=0.;peak=cash;last=None;daily_regimes={}
 sig={d:x.sort_values(["score","instrument"],ascending=[False,True],kind="stable") for d,x in signals.groupby("trade_date")}
 # Independent per-year account; no future information in affordability/eligibility selection.
 for date in days:
  check()
  cur=book[date];prev=book.get(last);last=date
  if date.year!=year:continue
  if date in sig and prev is not None:
   budget=(cash+sum(h["qty"]*h["mark"] for h in holdings.values()))*.30
   desired=[]
   for row in sig[date].itertuples(index=False):
    if row.score<=0:break
    unit=lot(row.instrument)
    if unit*row.raw_close+5>budget or not safe_risk(row.instrument[-6:],row.datetime,events,good):continue
    desired.append(row.instrument)
    if len(desired)==3:break
   def open_price(sym):
    if sym not in prev.index or sym not in cur.index:return None
    a=float(cur.at[sym,"raw_open"]);b=float(prev.at[sym,"raw_close"]);v=float(cur.at[sym,"volume"])
    if not (np.isfinite(a) and np.isfinite(b) and np.isfinite(v) and a>0 and b>0 and v>0 and abs(a/b-1)<.045):return None
    return a
   for s in list(holdings):
    if s in desired:continue
    p=open_price(s)
    if p is None:borders+=1;continue
    h=holdings[s];assert date>h["buy"]
    q=h["qty"];f=fee("SELL",q,p);cash=round(cash+q*p-f,2);costs+=f;gross+=q*p
    ledger.append((date,s,"SELL",q,p,f));del holdings[s]
   for s in desired:
    if s in holdings or len(holdings)>=3:continue
    p=open_price(s)
    if p is None:borders+=1;continue
    unit=lot(s);q=int(budget//(p*unit))*unit
    while q>0 and (q*p+fee("BUY",q,p)>cash or q*p+fee("BUY",q,p)>budget):q-=unit
    if q<=0:borders+=1;continue
    f=fee("BUY",q,p);cash=round(cash-q*p-f,2);costs+=f;gross+=q*p
    holdings[s]={"qty":q,"buy":date,"mark":p};ledger.append((date,s,"BUY",q,p,f))
  for s,h in holdings.items():
   if s not in cur.index or not np.isfinite(cur.at[s,"raw_close"]) or cur.at[s,"raw_close"]<=0:stale+=1;continue
   h["mark"]=float(cur.at[s,"raw_close"])
   if prev is not None and s in prev.index:
    a=float(cur.at[s,"factor"]);b=float(prev.at[s,"factor"])
    if np.isfinite(a) and np.isfinite(b) and b>0 and abs(a/b-1)>.0005:actions+=1
  equity=round(cash+sum(h["qty"]*h["mark"] for h in holdings.values()),2)
  assert cash>=-.01 and len(holdings)<=3
  peak=max(peak,equity);curve.append((date,equity,cash,len(holdings)))
 if not curve:raise ValueError("No replay days")
 frame=pd.DataFrame(curve,columns=["date","equity","cash","positions"])
 frame=pd.concat([pd.DataFrame([{"date":pd.Timestamp(f"{year}-01-01"),"equity":cap,"cash":cap,"positions":0}]),frame],ignore_index=True)
 base=f"{year}_{variant}_{cap}"
 frame.to_csv(OUT/(base+"_equity.csv"),index=False)
 pd.DataFrame(ledger,columns=["date","symbol","side","shares","price","fee"]).to_csv(OUT/(base+"_trades.csv"),index=False)
 ix=pd.read_csv(ROOT/"index_regimes"/"sh000300_daily.csv",parse_dates=["date"]).set_index("date").regime.shift(1)
 ds=frame.set_index("date").equity.pct_change().dropna()
 regime={str(k):{"days":int(len(v)),"compounded_pct":float((np.prod(1+v)-1)*100)} for k,v in ds.groupby(ix.reindex(ds.index))}
 result={"year":year,"variant":variant,"initial_cash":cap,"final_equity":float(frame.equity.iloc[-1]),"return_pct":float((frame.equity.iloc[-1]/cap-1)*100),"max_drawdown_pct":float((frame.equity/frame.equity.cummax()-1).min()*100),"fees":round(costs,2),"trades":len(ledger),"gross_turnover_multiple":gross/cap,"blocked_orders":borders,"stale_holding_days":stale,"unmodeled_corporate_action_events":actions,"regime":regime,"curve":[[str(d.date()),float(v)] for d,v in frame[["date","equity"]].itertuples(index=False,name=None)]}
 save(base+"_metrics.json",result)
 return result
def run():
 z=build_price()
 if "--prepare" in sys.argv:return
 fs,ev,cv=load_events()
 z,ef,ev=merge_public(z,fs,ev,cv)
 events,good=risk_data(ev,cv)
 provider()
 for y in YEARS:
  check()
  if all((OUT/f"{y}_{variant}_{cap}_metrics.json").exists() for variant in ("price","public") for cap in CAPITALS):
   prog("year_cached",year=y);continue
  # Research on all qualified shares; four simulations use common eligibility and execution rules.
  signals={}
  for variant,feat in (("price",PRICE),("public",PRICE+ef)):
   p=OUT/f"{y}_{variant}_signals.parquet"
   signals[variant]=pd.read_parquet(p) if p.exists() else fit(z,y,feat,variant)
  bars=daily(y)
  dates=sorted(pd.to_datetime(bars.datetime.unique()))
  book={pd.Timestamp(d):x.set_index("instrument") for d,x in bars.groupby("datetime",sort=False)}
  for variant in signals:
   for cap in CAPITALS:
    p=OUT/f"{y}_{variant}_{cap}_metrics.json"
    if not p.exists():
     rs=replay(y,cap,variant,signals[variant],book,dates,events,good)
     prog("replay",year=y,variant=variant,capital=cap,return_pct=round(rs["return_pct"],2))
  del bars,book
  prog("year_done",year=y)
 prog("complete",years=YEARS)
if __name__=="__main__":
 try:run()
 except Exception as ex:
  prog("stopped",error=type(ex).__name__,message=str(ex))
  raise

