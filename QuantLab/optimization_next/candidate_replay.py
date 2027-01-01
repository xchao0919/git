"""Rebuild actual weekly decision-time signals; do not select rows using future-label availability."""
import time,sys,os,json,sqlite3,subprocess
from pathlib import Path
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
OUT=Path(__file__).resolve().parent
BASE=OUT.parent
sys.path.insert(0,str(BASE))
import numpy as np,pandas as pd,qlib,lightgbm as lgb
from qlib.data import D
import market_rank as mr
import optimize as opt
def signal_frame():
 qlib.init(provider_uri=str(mr.HISTORY),kernels=2)
 file=BASE/"annual_2026"/"calendar.json"
 cal=json.loads(file.read_text())
 reverse={v:k for k,v in cal["weekly_signal_map"].items()}
 target_dates=pd.DatetimeIndex(list(reverse))
 syms=sorted(set(pd.read_csv(mr.HISTORY/"instruments"/"all.txt",sep="\t",header=None)[0]))
 chunks=[]
 # Identical past-only features to the training routine, no future shifts or label screens.
 for i in range(0,len(syms),500):
  d=D.features(syms[i:i+500],["$adjclose","$close","$open","$high","$low","$factor","$volume","$amount"],start_time="2025-01-01",end_time="2026-12-30",freq="day",disk_cache=0).sort_index()
  d.columns=["p","nc","no","nh","nl","factor","nv","amount"]
  d=d.astype("float32");d["raw_close"]=d.nc/d.factor;d["volume"]=d.nv*d.factor
  g=d.groupby(level="instrument",sort=False)
  f=pd.DataFrame(index=d.index)
  for n in (1,5,10,20,60,120):f["r"+str(n)]=g.p.pct_change(n,fill_method=None)
  for n in (20,60):f["vol"+str(n)]=f.r1.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(n,min_periods=n).std())
  av=g.volume.transform(lambda x:x.rolling(20,min_periods=20).mean())
  f["vrel"]=d.volume/av.replace(0,np.nan)
  f["relative_volume5"]=g.volume.transform(lambda x:x.rolling(5,min_periods=5).mean())/av.replace(0,np.nan)
  f["liq"]=np.log1p(d.amount.clip(lower=0)); f["liq20"]=f.liq.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(20,min_periods=20).mean())
  f["trend"]=d.p/g.p.transform(lambda x:x.rolling(60,min_periods=60).mean())-1
  rng=(d.nh-d.nl)/d.nc.replace(0,np.nan)
  f["range20"]=rng.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(20,min_periods=20).mean())
  f["draw60"]=d.p/g.p.transform(lambda x:x.rolling(60,min_periods=60).max())-1
  f["gap"]=d.no/g.nc.shift(1)-1
  f["raw_close"]=d.raw_close; f["volume"]=d.volume
  f=f.replace([np.inf,-np.inf],np.nan)
  f=f.loc[f.index.get_level_values("datetime").isin(target_dates)&f[opt.BASE].notna().all(axis=1)&f.raw_close.gt(0)&f.volume.gt(0)]
  chunks.append(f)
  print("DECISION SIGNALS",min(i+500,len(syms)),len(syms),flush=True)
 z=pd.concat(chunks).sort_index()
 z[opt.FIELDS]=z[opt.FIELDS].groupby(level="datetime",sort=False).rank(pct=True).astype("float32")
 inst=z.index.get_level_values("instrument")
 lot=np.where(inst.str.startswith(("SH688","SH689")),200,100)
 z=z.loc[(z.raw_close>=3)&(z.raw_close*lot<=3250)&(z.liq20>=.30)].copy()
 z.to_pickle(OUT/"decision_signals.pkl")
 return z,reverse
def add_events(z):
 # Reuse the exact point-in-time feature transformation, but omit research-label coverage reporting.
 import inspect
 source=inspect.getsource(opt.add_events).split(" cov={}",1)[0]
 if "return x" in source:raise RuntimeError("Unexpected transform source")
 scope=vars(opt).copy()
 exec(source+"\n return x,feats\n",scope)
 return scope["add_events"](z)[0]
def run_replay(prefix,z,reverse,meta):
 model=lgb.Booster(model_file=str(OUT/(prefix+"_model.txt")))
 features=meta["features"]
 score=model.predict(z[features])
 frame=pd.DataFrame({"score":score,"raw_close":z.raw_close.to_numpy(),"volume":z.volume.to_numpy(),"instrument":z.index.get_level_values("instrument"),"signal_date":z.index.get_level_values("datetime").strftime("%Y-%m-%d")})
 frame["trade_date"]=frame.signal_date.map(reverse)
 assert frame.trade_date.notna().all()
 assert (frame.signal_date<frame.trade_date).all()
 sig=OUT/(prefix+"_decision_signals.csv.gz")
 frame.to_csv(sig,index=False,compression="gzip")
 original=(OUT/"risk_replay_run.py").read_text(encoding="utf-8")
 newdir="replay_"+prefix
 (OUT/newdir).mkdir(exist_ok=True)
 s=original.replace('/"risk_replay"','/"'+newdir+'"').replace('DATA/"weekly_signals.csv.gz"','OUT.parent/"'+sig.name+'"').replace('backtest("risk_guard",False','backtest("'+prefix+'",False')
 p=OUT/(prefix+"_replay_run.py")
 p.write_text(s,encoding="utf-8")
 py=BASE/".venv-vnpy"/"Scripts"/"python.exe"
 print("REPLAY",prefix,len(frame),"decision-time candidates",flush=True)
 r=subprocess.run([str(py),"-u",str(p)],cwd=str(OUT),timeout=600)
 if r.returncode:raise RuntimeError("Candidate replay failed: "+prefix)
 return json.loads((OUT/newdir/"portfolio_metrics.json").read_text())
def main():
 z,reverse=signal_frame()
 # Fixed price model can run once risk source/guard is ready.
 deadline=time.monotonic()+39*60
 while not (OUT/"risk_replay_run.py").exists() or not (OUT/"price_only_result.json").exists():
  if time.monotonic()>deadline:raise TimeoutError("Waiting for price model or risk guard")
  time.sleep(10)
 results={}
 meta=json.loads((OUT/"price_only_result.json").read_text())
 results["price_only"]=run_replay("price_only",z,reverse,meta)
 (OUT/"candidate_replay_result.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
 while not (OUT/"final_result.json").exists():
  if time.monotonic()>deadline:raise TimeoutError("Waiting for public feature model")
  time.sleep(20)
 meta=json.loads((OUT/"final_result.json").read_text())["price_plus_public"]
 if "features" in meta:
  x=add_events(z)
  results["price_plus_public"]=run_replay("price_plus_public",x,reverse,meta)
 else:results["price_plus_public"]={"note":"No comparable public-data model"}
 results["note"]="Chronological 2026 diagnostic only; same original execution logic, with risk guard and common price/liquidity screen; corporate action accounting incomplete and stale price marks remain. No real or paper account changed."
 (OUT/"candidate_replay_result.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
 print("CANDIDATE REPLAY COMPLETE",flush=True)
if __name__=="__main__":main()

