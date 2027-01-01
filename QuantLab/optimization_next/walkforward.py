"""Earlier-year walk-forward parameter selection and independent one-year virtual replays."""
import os,sys,time,json,inspect,subprocess
from pathlib import Path
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
ROOT=Path(__file__).resolve().parent;BASE=ROOT.parent
sys.path.insert(0,str(BASE))
import numpy as np,pandas as pd,lightgbm as lgb
import optimize as opt,candidate_replay as cr,market_rank as mr
MAX=35*60;START=time.monotonic()
FEATURES=json.loads((ROOT/"price_plus_public_result.json").read_text())["features"]
def metric_top3(va,pred):
 d=pd.DataFrame({"date":va.index.get_level_values("datetime"),"actual":va.label.to_numpy(),"score":pred})
 a=d.sort_values(["date","score"],ascending=[True,False]).groupby("date",sort=False).head(3)
 return float(a.groupby("date").actual.mean().mean()-d.groupby("date").actual.mean().mean())
def fit(year,z):
 # Configuration selection only on prior calendar year, no current-year labels.
 tr,va=opt.split(z,year-1)
 rng=np.random.default_rng(133)
 configs=[dict(label="excess",leaves=16,min_leaf=200,lr=.04,l2=5.,depth=4,feature_fraction=.85)]
 for i in range(11):
  configs.append(dict(label=str(rng.choice(["raw","excess"])),leaves=int(rng.choice([8,16,24,32])),min_leaf=int(rng.choice([150,300,600])),lr=float(rng.choice([.025,.04,.07])),l2=float(rng.choice([5.,10.,15.])),depth=int(rng.choice([3,4,5])),feature_fraction=float(rng.choice([.7,.85,1.]))))
 records=[]
 for i,c in enumerate(configs,1):
  m=opt.model_fit(tr,va,FEATURES,c);p=m.predict(va[FEATURES])
  me=opt.met(va,p);t3=metric_top3(va,p)
  obj=.6*t3+.4*me["top_excess"]
  records.append(dict(trial=i,config=c,iterations=m.best_iteration,objective=obj,top3_excess_proxy=t3,metrics=me))
  print("WALK",year,"prior validation",year-1,"trial",i,obj,flush=True)
 best=max(records,key=lambda r:r["objective"]);c=best["config"]
 tr,te=opt.split(z,year)
 params=dict(objective="regression",metric="l2",verbosity=-1,num_threads=5,seed=11,force_col_wise=True,feature_fraction=c["feature_fraction"],bagging_fraction=.85,bagging_freq=1,num_leaves=c["leaves"],min_data_in_leaf=c["min_leaf"],learning_rate=c["lr"],lambda_l2=c["l2"],max_depth=c["depth"])
 m=lgb.train(params,lgb.Dataset(tr[FEATURES],label=opt.target(tr,c["label"])),num_boost_round=max(1,best["iterations"]))
 m.save_model(str(ROOT/f"walkforward_{year}_model.txt"))
 opt.put(f"walkforward_{year}_training.json",{"prior_validation_year":year-1,"selection":best,"trials":records,"diagnostic":opt.met(te,m.predict(te[FEATURES]))})
 return m
def build_year(year):
 ydir=ROOT/f"walkforward_{year}";ydir.mkdir(exist_ok=True)
 if year==2026:
  z=pd.read_pickle(ROOT/"decision_signals.pkl")
  data=BASE/"annual_2026"
  mapping=json.loads((data/"calendar.json").read_text())["weekly_signal_map"]
  return z,{v:k for k,v in mapping.items()},data
 days=pd.DatetimeIndex(pd.read_csv(mr.HISTORY/"calendars"/"day.txt",header=None)[0].astype(str))
 test=days[(days.year==year)]
 first=test[~test.to_series().dt.to_period("W-SUN").duplicated().values]
 mapping={d.strftime("%Y-%m-%d"):days[days.get_loc(d)-1].strftime("%Y-%m-%d") for d in first}
 first_prior=next(iter(mapping.values()))
 (ydir/"calendar.json").write_text(json.dumps({"days":[d.strftime("%Y-%m-%d") for d in test],"first_prior":first_prior,"weekly_signal_map":mapping},indent=2),encoding="utf-8")
 src=inspect.getsource(cr.signal_frame)
 assert 'file=BASE/"annual_2026"/"calendar.json"' in src
 src=src.replace('file=BASE/"annual_2026"/"calendar.json"','file=ydir/"calendar.json"')
 src=src.replace('start_time="2025-01-01",end_time="2026-12-30"',f'start_time="{year-1}-01-01",end_time="{test[-1].date().isoformat()}"')
 src=src.replace("chunks=[]","chunks=[];daily=[]")
 src=src.replace('g=d.groupby(level="instrument",sort=False)','''d["raw_open"]=d.no/d.factor
  dt=d.index.get_level_values("datetime")
  bars=d.loc[dt>=pd.Timestamp(first_prior),["p","raw_close","raw_open","volume","amount"]].rename(columns={"p":"adjclose"}).dropna(subset=["raw_close"])
  daily.append(bars.loc[bars.raw_close.gt(0)])
  g=d.groupby(level="instrument",sort=False)''')
 src=src.replace('z.to_pickle(OUT/"decision_signals.pkl")','z.to_pickle(ydir/"decision_signals.pkl")\n pd.concat(daily).to_csv(ydir/"daily_execution.csv.gz",compression="gzip")')
 scope=vars(cr).copy();scope.update(ydir=ydir,first_prior=first_prior)
 exec(src,scope)
 z,rev=scope["signal_frame"]()
 return z,rev,ydir
def run(year,z,rev,data,mdl):
 ydir=ROOT/f"walkforward_{year}"
 x=cr.add_events(z)
 score=mdl.predict(x[FEATURES])
 frame=pd.DataFrame({"score":score,"raw_close":x.raw_close.values,"volume":x.volume.values,"instrument":x.index.get_level_values("instrument"),"signal_date":x.index.get_level_values("datetime").strftime("%Y-%m-%d")})
 frame["trade_date"]=frame.signal_date.map(rev);assert frame.trade_date.notna().all() and (frame.signal_date<frame.trade_date).all()
 frame.to_csv(ydir/"weekly_signals.csv.gz",index=False,compression="gzip")
 src=(ROOT/"risk_replay_run.py").read_text(encoding="utf-8")
 src=src.replace('/"risk_replay"','/f"walkforward_{year}"').replace('f"walkforward_{year}"',f'"walkforward_{year}"')
 src=src.replace('DATA=BASE/"annual_2026"','DATA=OUT' if year!=2026 else 'DATA=BASE/"annual_2026"')
 src=src.replace('DATA/"weekly_signals.csv.gz"','OUT/"weekly_signals.csv.gz"').replace('backtest("risk_guard",False',f'backtest("walkforward_{year}",False').replace('"2026-01-01"',f'"{year}-01-01"')
 p=ROOT/f"walkforward_{year}_run.py";p.write_text(src,encoding="utf-8")
 py=BASE/".venv-vnpy"/"Scripts"/"python.exe"
 r=subprocess.run([str(py),"-u",str(p)],cwd=str(ROOT),timeout=600)
 if r.returncode:raise RuntimeError(f"{year} replay failed")
 return json.loads((ydir/"portfolio_metrics.json").read_text())
def main():
 z=pd.read_pickle(ROOT/"weekly_price_sample.pkl");z,_=opt.add_events(z)
 result={}
 for year in (2024,2025,2026):
  if time.monotonic()-START>MAX:break
  m=fit(year,z);sig,rev,data=build_year(year)
  result[str(year)]=run(year,sig,rev,data,m)
  opt.put("walkforward_result.json",{"years":result,"note":"Separate virtual 10,000-unit yearly accounts. Each model chooses parameters only on prior year and uses earlier labels; 2026 previously examined, study not untouched. Weekly data samples drop unavailable future labels for model validation; decision-time universe generated without that screen. Same approximate opening guard and unmodeled corporate actions."})
 print("WALKFORWARD COMPLETE",flush=True)
if __name__=="__main__":main()

