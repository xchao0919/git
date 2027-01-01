"""Compare four independent virtual capital sizes, fixed strategy then size-adapted training."""
from pathlib import Path
import time,os,sys,inspect,json,subprocess
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
ROOT=Path(__file__).resolve().parent;BASE=ROOT.parent;OUT=ROOT/"capital_compare"
OUT.mkdir(exist_ok=True)
sys.path.insert(0,str(BASE))
import pandas as pd,numpy as np,lightgbm as lgb
import optimize as opt,candidate_replay as cr
CAPS=(5000,10000,15000,20000)
REF=json.loads((ROOT/"price_plus_public_result.json").read_text())
FEATURES=REF["features"]
def save(name,data):
 (OUT/name).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf8")
def simulate(cap,name,sig):
 folder=OUT/name;folder.mkdir(exist_ok=True)
 s=(ROOT/"price_plus_public_replay_run.py").read_text(encoding="utf8")
 s=s.replace('/"replay_price_plus_public"','/"capital_compare"/"'+name+'"')
 s=s.replace('OUT.parent/"public_events.sqlite"','OUT.parent.parent/"public_events.sqlite"')
 s=s.replace('OUT.parent/"price_plus_public_decision_signals.csv.gz"', 'OUT.parent.parent/"price_plus_public_decision_signals.csv.gz"' if sig==ROOT/"price_plus_public_decision_signals.csv.gz" else 'OUT.parent/"'+sig.name+'"')
 s=s.replace("CASH=10000.0",f"CASH={float(cap)}")
 s=s.replace('backtest("price_plus_public",False','backtest("'+name+'",False')
 path=ROOT/(name+"_run.py");path.write_text(s,encoding="utf8")
 py=BASE/".venv-vnpy"/"Scripts"/"python.exe"
 r=subprocess.run([str(py),"-u",str(path)],cwd=str(ROOT),timeout=600)
 if r.returncode:raise RuntimeError(name+" replay failed")
 m=json.loads((folder/"portfolio_metrics.json").read_text())[0]
 assert m["initial_cash"]==cap
 print("CAPITAL",name,cap,m["final_equity"],m["fees"],flush=True)
 return m
def lotcost(z):
 return z.raw_close*np.where(z.index.get_level_values("instrument").str.startswith(("SH688","SH689")),200,100)
def expanded():
 # Recompute ranks using the original feature methods. Only broaden affordability screen.
 # Do not touch the original feature cache or original model.
 src=inspect.getsource(opt.build).replace("z.raw_close*lot<=3250","z.raw_close*lot<=6500")
 src=src.replace('OUT/"weekly_price_sample.pkl"','CAPOUT/"weekly_price_sample_expanded.pkl"')
 # Suppress original status file overwrites: progress targets only this experiment.
 scope=vars(opt).copy();scope.update(CAPOUT=OUT,progress=lambda stage,**kw:save("progress.json",dict(stage=stage,**kw)))
 exec(src,scope)
 z=scope["build"]()
 src=inspect.getsource(cr.signal_frame).replace("z.raw_close*lot<=3250","z.raw_close*lot<=6500").replace('OUT/"decision_signals.pkl"','CAPOUT/"decision_signals_expanded.pkl"')
 scope=vars(cr).copy();scope.update(CAPOUT=OUT);exec(src,scope)
 x,reverse=scope["signal_frame"]()
 return cr.add_events(z),cr.add_events(x),reverse
def adapt(cap,z,x,rev):
 # Same model configuration, each training set restricted to its initial capital's affordable universe.
 a=z.loc[lotcost(z)<=cap*.325]
 b=x.loc[lotcost(x)<=cap*.325]
 tr,va=opt.split(a,2025)
 c=REF["winner"]["config"]
 m=opt.model_fit(tr,va,FEATURES,c)
 rounds=m.best_iteration
 params=dict(objective="regression",metric="l2",verbosity=-1,num_threads=5,seed=11,force_col_wise=True,feature_fraction=c["feature_fraction"],bagging_fraction=.85,bagging_freq=1,num_leaves=c["leaves"],min_data_in_leaf=c["min_leaf"],learning_rate=c["lr"],lambda_l2=c["l2"],max_depth=c["depth"])
 tr,te=opt.split(a,2026)
 model=lgb.train(params,lgb.Dataset(tr[FEATURES],label=opt.target(tr,c["label"])),num_boost_round=max(1,rounds))
 name=f"adapted_{cap}"
 model.save_model(str(OUT/(name+"_model.txt")))
 score=model.predict(b[FEATURES])
 frame=pd.DataFrame({"score":score,"raw_close":b.raw_close.values,"volume":b.volume.values,"instrument":b.index.get_level_values("instrument"),"signal_date":b.index.get_level_values("datetime").strftime("%Y-%m-%d")})
 frame["trade_date"]=frame.signal_date.map(rev);assert frame.trade_date.notna().all() and (frame.signal_date<frame.trade_date).all()
 sig=OUT/(name+"_signals.csv.gz");frame.to_csv(sig,index=False,compression="gzip")
 return {"model_training_rows":len(tr),"research_test":opt.met(te,model.predict(te[FEATURES])),"decision_rows":len(frame),"replay":simulate(cap,name,sig)}
def main():
 result={"fixed":{},"adapted":{},"note":"All capital amounts are independent virtual accounts; maximum three stocks, lot size, same weekly rebalance, transaction cost, risk filter, 2026 diagnostic. Fixed comparison retains original 3250 initial lot screen for all. Adapted models use initial-capital lot screen up to 32.5% before the replay dynamic 30% budget; no future prices used in decisions; true limit data and corporate action accounting incomplete."}
 for cap in CAPS:
  result["fixed"][str(cap)]=simulate(cap,f"fixed_{cap}",ROOT/"price_plus_public_decision_signals.csv.gz")
  save("capital_results.json",result);save("progress.json",{"stage":"fixed","completed":len(result["fixed"]),"total":4})
 print("FIXED CAPITAL COMPLETE",flush=True)
 z,x,rev=expanded()
 for cap in CAPS:
  result["adapted"][str(cap)]=adapt(cap,z,x,rev)
  save("capital_results.json",result);save("progress.json",{"stage":"adapted","completed":len(result["adapted"]),"total":4})
 save("progress.json",{"stage":"complete","completed":8,"total":8})
 print("CAPITAL COMPARISON COMPLETE",flush=True)
if __name__=="__main__":main()

