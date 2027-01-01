"""100 independent model trials on historical A-share data. No trading."""
import os, sys, time, json, traceback
from pathlib import Path
for k in ("LOGNAME","USER","LNAME","USERNAME"): os.environ[k]="anonymous"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import market_rank as mr
import numpy as np, pandas as pd, lightgbm as lgb, qlib
OUT=Path(__file__).resolve().parent
N=100
def atomic_json(name, data):
    p=OUT/name
    tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(p)
def status(stage, completed=0, **kw):
    atomic_json("progress.json",dict(stage=stage,completed=completed,total=N,**kw))
def evaluate(frame, predictions):
    d=pd.DataFrame({"actual":frame["label"].to_numpy(),"score":predictions,"date":frame.index.get_level_values("datetime")})
    d["actual_rank"]=d.groupby("date").actual.rank()
    d["score_rank"]=d.groupby("date").score.rank()
    ic=d.groupby("date")[["actual_rank","score_rank"]].corr().iloc[::2,1].mean()
    d["pct"]=d.groupby("date").score.rank(pct=True)
    avg=d.groupby("date").actual.mean().mean()
    top=d.loc[d.pct>=.9].groupby("date").actual.mean().mean()
    return dict(rank_ic=float(ic),top10_mean_next5=float(top),all_mean_next5=float(avg),top10_excess=float(top-avg),rows=len(d),days=int(d.date.nunique()))
def main():
    status("loading")
    qlib.init(provider_uri=str(mr.HISTORY),kernels=2)
    _,bars=mr.load(True)
    f,y,_=mr.make_features(bars)
    del bars
    f=f.assign(label=y).dropna()
    dt=f.index.get_level_values("datetime")
    dates=pd.Index(dt.unique()).sort_values()
    sampled=dates[::5]
    train=f.loc[(dt>="2024-01-01")&(dt<="2024-12-20")&dt.isin(sampled)]
    valid=f.loc[(dt>="2025-01-01")&(dt<="2025-12-20")&dt.isin(sampled)]
    test=f.loc[(dt>="2026-01-01")&(dt<="2026-12-31")]
    del f
    X=train[mr.FEATURES]; Y=train.label
    XV=valid[mr.FEATURES]; YV=valid.label
    rng=np.random.default_rng(20261231)
    base=dict(num_leaves=16,min_data_in_leaf=120,learning_rate=.04,feature_fraction=1.,bagging_fraction=1.,lambda_l2=0.,max_depth=-1)
    configs=[base]
    seen={tuple(base.values())}
    while len(configs)<N:
        c=dict(num_leaves=int(rng.choice([7,12,16,24,32,48,64])),min_data_in_leaf=int(rng.choice([80,120,220,400,700])),learning_rate=float(rng.choice([.015,.025,.04,.06,.08])),feature_fraction=float(rng.choice([.72,.85,1.])),bagging_fraction=float(rng.choice([.75,.9,1.])),lambda_l2=float(rng.choice([0.,.1,1.,5.,15.])),max_depth=int(rng.choice([-1,3,4,5,6,8])))
        if tuple(c.values()) not in seen: configs.append(c);seen.add(tuple(c.values()))
    atomic_json("config.json",dict(trials=N,features=mr.FEATURES,train_period="2024",validation_period="2025",diagnostic_period="2026 already viewed; not fresh holdout",selection="2025 mean rank IC",configs=configs))
    best=-np.inf; best_n=None
    records=[]
    start=time.time()
    for n,c in enumerate(configs,1):
        t=time.time()
        params=dict(objective="regression",metric="l2",verbosity=-1,num_threads=4,seed=7,bagging_freq=1,feature_pre_filter=False,force_col_wise=True,**c)
        tr=lgb.Dataset(X,label=Y,free_raw_data=False)
        va=lgb.Dataset(XV,label=YV,reference=tr,free_raw_data=False)
        model=lgb.train(params,tr,num_boost_round=150,valid_sets=[va],callbacks=[lgb.early_stopping(12,verbose=False)])
        m=evaluate(valid,model.predict(XV,num_iteration=model.best_iteration))
        record=dict(trial=n,boosting_iterations=model.best_iteration,seconds=round(time.time()-t,2),**c,**m)
        records.append(record)
        if m["rank_ic"]>best:
            best=m["rank_ic"];best_n=n
            model.save_model(str(OUT/"best_model.txt"))
        p=OUT/"trials.tmp"
        pd.DataFrame(records).to_csv(p,index=False)
        p.replace(OUT/"trials.csv")
        status("training",n,best_trial=best_n,best_validation_rank_ic=best,elapsed_seconds=round(time.time()-start,1),last_trial_seconds=record["seconds"])
        print(f"Trial {n}/{N}: validation IC={m['rank_ic']:.6f}; best={best:.6f}",flush=True)
    status("evaluating",N,best_trial=best_n,best_validation_rank_ic=best)
    winner=lgb.Booster(model_file=str(OUT/"best_model.txt"))
    baseline=lgb.Booster(model_file=str(mr.ROOT/"market_lgb.txt"))
    result={"trials":N,"selected_trial":best_n,"selection":"2025 mean rank IC; no 2026 selection","best_validation":records[best_n-1],"baseline_2025":evaluate(valid,baseline.predict(XV)),"winner_2026_diagnostic":evaluate(test,winner.predict(test[mr.FEATURES])),"original_2026_diagnostic":evaluate(test,baseline.predict(test[mr.FEATURES])),"note":"Forward return statistics are not executable returns; no fees/fills; 2026 has already been examined; no paper or real orders."}
    atomic_json("result.json",result)
    status("complete",N,best_trial=best_n,best_validation_rank_ic=best)
if __name__=="__main__":
    try: main()
    except Exception as e:
        status("error",error=type(e).__name__+": "+str(e))
        traceback.print_exc()
        raise

