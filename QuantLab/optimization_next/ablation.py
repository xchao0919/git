"""Feature ablation on identical parameter set, sample, and execution rules; diagnostic, no trades."""
from pathlib import Path
import os,sys,json,subprocess
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
ROOT=Path(__file__).resolve().parent;BASE=ROOT.parent
sys.path.insert(0,str(BASE))
import pandas as pd,numpy as np,lightgbm as lgb
import optimize as opt,candidate_replay as cr
def main():
 z=pd.read_pickle(ROOT/"weekly_price_sample.pkl");z,used=opt.add_events(z)
 decision=cr.add_events(pd.read_pickle(ROOT/"decision_signals.pkl"))
 cal=json.loads((BASE/"annual_2026"/"calendar.json").read_text());rev={v:k for k,v in cal["weekly_signal_map"].items()}
 ref=json.loads((ROOT/"price_plus_public_result.json").read_text())
 c=ref["winner"]["config"];rounds=max(1,int(np.median(ref["winner"]["iterations"])))
 p=dict(objective="regression",metric="l2",verbosity=-1,num_threads=5,seed=11,force_col_wise=True,feature_fraction=c["feature_fraction"],bagging_fraction=.85,bagging_freq=1,num_leaves=c["leaves"],min_data_in_leaf=c["min_leaf"],learning_rate=c["lr"],lambda_l2=c["l2"],max_depth=c["depth"])
 tr,te=opt.split(z,2026)
 results={}
 for name,features in [("price_fixed",opt.FIELDS),("finance_fixed",opt.FIELDS+[x for x in used if x.startswith("fin_")]),("announcements_fixed",opt.FIELDS+[x for x in used if x.startswith("event_")]),("combined_fixed",opt.FIELDS+used)]:
  m=lgb.train(p,lgb.Dataset(tr[features],label=opt.target(tr,c["label"])),num_boost_round=rounds)
  m.save_model(str(ROOT/(name+"_model.txt")))
  met=opt.met(te,m.predict(te[features]))
  score=m.predict(decision[features])
  frame=pd.DataFrame({"score":score,"raw_close":decision.raw_close.values,"volume":decision.volume.values,"instrument":decision.index.get_level_values("instrument"),"signal_date":decision.index.get_level_values("datetime").strftime("%Y-%m-%d")})
  frame["trade_date"]=frame.signal_date.map(rev);assert frame.trade_date.notna().all() and (frame.signal_date<frame.trade_date).all()
  sig=ROOT/(name+"_decision_signals.csv.gz");frame.to_csv(sig,index=False,compression="gzip")
  folder="replay_"+name;(ROOT/folder).mkdir(exist_ok=True)
  s=(ROOT/"price_plus_public_replay_run.py").read_text(encoding="utf-8")
  s=s.replace('/"replay_price_plus_public"','/"'+folder+'"').replace('OUT.parent/"price_plus_public_decision_signals.csv.gz"','OUT.parent/"'+sig.name+'"').replace('backtest("price_plus_public",False','backtest("'+name+'",False')
  path=ROOT/(name+"_replay_run.py");path.write_text(s,encoding="utf-8")
  py=BASE/".venv-vnpy"/"Scripts"/"python.exe"
  r=subprocess.run([str(py),"-u",str(path)],cwd=str(ROOT),timeout=600)
  if r.returncode:raise RuntimeError(name+" replay failed")
  replay=json.loads((ROOT/folder/"portfolio_metrics.json").read_text())
  results[name]={"metrics":met,"replay":replay,"features":features}
  opt.put("ablation_result.json",{"config":c,"rounds":rounds,"results":results,"note":"Same hyperparameters, chronological training and affordability/risk guard for all versions; 2026 exploratory diagnostics, approximate execution and incomplete corporate actions."})
  print("ABLATION",name,replay[0]["final_equity"],flush=True)
 print("ABLATION COMPLETE",flush=True)
if __name__=="__main__":main()

