"""Risk-aware and cost-aware candidate: validation 2024/25; 2026 diagnostic, no real trades."""
from pathlib import Path
import os,sys,time,json,subprocess
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
OUT=Path(__file__).resolve().parent
BASE=OUT.parent
sys.path.insert(0,str(BASE))
import pandas as pd,numpy as np,lightgbm as lgb
import optimize as opt
import candidate_replay as replay
COST=.005
def fit(tr,va,features):
 params=dict(verbosity=-1,num_threads=5,seed=17,force_col_wise=True,num_leaves=16,max_depth=4,min_data_in_leaf=250,lambda_l2=10,learning_rate=.04,feature_fraction=.85,bagging_fraction=.85,bagging_freq=1)
 res=[]
 for kind,p,yt,yv in [
  ("return",dict(objective="regression",metric="l2"),tr.label.clip(-.2,.2),va.label.clip(-.2,.2)),
  ("risk",dict(objective="binary",metric="binary_logloss"),(tr.label<-.05).astype(int),(va.label<-.05).astype(int))]:
  a=lgb.Dataset(tr[features],label=yt);b=lgb.Dataset(va[features],label=yv,reference=a)
  m=lgb.train(dict(params,**p),a,num_boost_round=140,valid_sets=[b],callbacks=[lgb.early_stopping(12,verbose=False)])
  res.append(m)
 return res
def validate(va,pr,prob,penalty,threshold):
 # Simplified labeled-week research proxy: same fixed 3-slot capacity, cash earns zero.
 # Missing future quotes excluded from these research samples; annual execution replay separately avoids that filter.
 d=pd.DataFrame({"date":va.index.get_level_values("datetime"),"label":va.label.to_numpy(),"score":pr-penalty*prob-threshold})
 a=d[d.score>0].sort_values(["date","score"],ascending=[True,False]).groupby("date",sort=False).head(3)
 per=(a.assign(net=a.label-COST).groupby("date").net.sum()/3).reindex(pd.DatetimeIndex(d.date.unique()),fill_value=0)
 return {"mean_week_proxy":float(per.mean()),"worst_week_proxy":float(per.min()),"nonempty_weeks":int((a.groupby("date").size()>0).sum()),"weeks":len(per),"avg_positions":float(len(a)/len(per))}
def main():
 z=pd.read_pickle(OUT/"weekly_price_sample.pkl")
 z,_=opt.add_events(z)
 features=json.loads((OUT/"price_plus_public_result.json").read_text())["features"]
 folds=[];iters=[]
 for year in (2024,2025):
  tr,va=opt.split(z,year)
  r,p=fit(tr,va,features)
  folds.append((year,va,r.predict(va[features]),p.predict(va[features])))
  iters.append([r.best_iteration,p.best_iteration])
 records=[]
 for penalty in [.0,.015,.03,.05,.075]:
  for threshold in [.005,.010,.015,.02,.03]:
   vals=[validate(va,pr,prob,penalty,threshold) for year,va,pr,prob in folds]
   avg=[x["mean_week_proxy"] for x in vals]
   objective=float(np.mean(avg)-.5*np.std(avg))
   records.append(dict(penalty=penalty,threshold=threshold,objective=objective,validation_2024=vals[0],validation_2025=vals[1]))
 winner=max(records,key=lambda d:d["objective"])
 opt.put("risk_aware_validation.json",{"records":records,"winner":winner,"proxy":"5-day labeled weekly return minus 0.5% assumed round-trip, fixed 3 equal slots; skipped slots cash; no executable returns"})
 tr,te=opt.split(z,2026)
 params=dict(verbosity=-1,num_threads=5,seed=17,force_col_wise=True,num_leaves=16,max_depth=4,min_data_in_leaf=250,lambda_l2=10,learning_rate=.04,feature_fraction=.85,bagging_fraction=.85,bagging_freq=1)
 reg=lgb.train(dict(params,objective="regression",metric="l2"),lgb.Dataset(tr[features],label=tr.label.clip(-.2,.2)),num_boost_round=max(1,int(np.median([x[0] for x in iters]))))
 risk=lgb.train(dict(params,objective="binary",metric="binary_logloss"),lgb.Dataset(tr[features],label=(tr.label<-.05).astype(int)),num_boost_round=max(1,int(np.median([x[1] for x in iters]))))
 reg.save_model(str(OUT/"risk_aware_return_model.txt"));risk.save_model(str(OUT/"risk_aware_downside_model.txt"))
 diag=validate(te,reg.predict(te[features]),risk.predict(te[features]),winner["penalty"],winner["threshold"])
 opt.put("risk_aware_research.json",{"selected":winner,"diagnostic_2026":diag,"features":features})
 print("Risk-aware selected",winner,"diagnostic",diag,flush=True)
 # Use prior-day decision features, without any future-label existence screening.
 x=pd.read_pickle(OUT/"decision_signals.pkl");x=replay.add_events(x)
 model_score=reg.predict(x[features])-winner["penalty"]*risk.predict(x[features])-winner["threshold"]
 cal=json.loads((BASE/"annual_2026"/"calendar.json").read_text());reverse={v:k for k,v in cal["weekly_signal_map"].items()}
 frame=pd.DataFrame({"score":model_score,"raw_close":x.raw_close.to_numpy(),"volume":x.volume.to_numpy(),"instrument":x.index.get_level_values("instrument"),"signal_date":x.index.get_level_values("datetime").strftime("%Y-%m-%d")})
 frame["trade_date"]=frame.signal_date.map(reverse)
 assert frame.trade_date.notna().all() and (frame.signal_date<frame.trade_date).all()
 sig=OUT/"risk_aware_decision_signals.csv.gz";frame.to_csv(sig,index=False,compression="gzip")
 template=(OUT/"price_plus_public_replay_run.py").read_text(encoding="utf-8")
 s=template.replace('/"replay_price_plus_public"','/"replay_risk_aware"').replace('OUT.parent/"price_plus_public_decision_signals.csv.gz"','OUT.parent/"risk_aware_decision_signals.csv.gz"').replace('backtest("price_plus_public",False','backtest("risk_aware",False')
 (OUT/"replay_risk_aware").mkdir(exist_ok=True)
 p=OUT/"risk_aware_replay_run.py";p.write_text(s,encoding="utf-8")
 py=BASE/".venv-vnpy"/"Scripts"/"python.exe"
 r=subprocess.run([str(py),"-u",str(p)],cwd=str(OUT),timeout=600)
 if r.returncode:raise RuntimeError("Risk-aware replay failed")
 result=json.loads((OUT/"replay_risk_aware"/"portfolio_metrics.json").read_text())
 opt.put("risk_aware_result.json",{"research":diag,"validation_choice":winner,"replay":result,"note":"2026 diagnostic, not fresh holdout; company action treatment incomplete; no real trades."})
 print("RISK AWARE COMPLETE",flush=True)
if __name__=="__main__":main()

