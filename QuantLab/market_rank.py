"""Cross-sectional A-share research. Public data; no orders or personal identity."""
import os
for key in ("LOGNAME","USER","LNAME","USERNAME"):
    os.environ[key]="anonymous"
os.environ["MLFLOW_ALLOW_FILE_STORE"]="true"
from pathlib import Path
import argparse, json, sqlite3
import pandas as pd
import numpy as np
import qlib
from qlib.data import D
from qlib.data.dataset import DatasetH
from qlib.data.dataset.handler import DataHandlerLP
from qlib.contrib.model.gbdt import LGBModel
from qlib.workflow import R
import lightgbm as lgb
BASE=Path(__file__).resolve().parent
ROOT=BASE/"market"
HISTORY=ROOT/"historical_qlib"
FEATURES=["r5","r20","r60","vol20","vrel","liq","trend"]
def load(train):
    uni=pd.read_csv(ROOT/"universe.csv",dtype={"code":str})
    uni["symbol"]=uni.exchange+uni.code
    archive=pd.read_csv(HISTORY/"instruments"/"all.txt",sep="\t",header=None,names=["symbol","start","end"])
    symbols=sorted(set(archive.symbol) if train else set(archive.symbol)&set(uni.symbol))
    meta=json.loads((ROOT/"historical_metadata.json").read_text())
    start="2023-09-01" if train else (pd.Timestamp(meta["calendar_end"])-pd.Timedelta(days=150)).date().isoformat()
    fields=["$adjclose","$close","$factor","$volume","$amount"]
    print("Reading Qlib archive:",len(symbols),"symbols",start,meta["calendar_end"],flush=True)
    # Retrieve in bounded blocks; Qlib provider reads local binary data only.
    pieces=[]
    for i in range(0,len(symbols),600):
        d=D.features(symbols[i:i+600],fields,start_time=start,end_time=meta["calendar_end"],freq="day",disk_cache=0)
        d.columns=["adjclose","normalized_close","factor","normalized_volume","amount"]
        d["raw_close"]=d.normalized_close/d.factor
        d["volume"]=d.normalized_volume*d.factor
        pieces.append(d[["adjclose","raw_close","volume","amount"]].astype("float32"))
        print("Read instruments",min(i+600,len(symbols)),flush=True)
    bars=pd.concat(pieces)
    if (ROOT/"daily_increment.sqlite").exists():
        with sqlite3.connect(ROOT/"daily_increment.sqlite") as db:
            new=pd.read_sql_query("SELECT symbol AS instrument,tradedate AS datetime,adjclose,close AS raw_close,volume,amount FROM daily WHERE tradedate > ?",db,params=(meta["calendar_end"],))
        if not new.empty:
            new.datetime=pd.to_datetime(new.datetime)
            new=new.set_index(["instrument","datetime"]).astype("float32")
            bars=pd.concat([bars,new])
    bars=bars[~bars.index.duplicated(keep="last")].sort_index()
    return uni,bars
def make_features(bars):
    g=bars.groupby(level="instrument",sort=False)
    p=bars.adjclose
    f=pd.DataFrame(index=bars.index)
    for n in (5,20,60):f["r"+str(n)]=g.adjclose.pct_change(n,fill_method=None)
    daily=g.adjclose.pct_change(fill_method=None)
    f["vol20"]=daily.groupby(level="instrument",sort=False).transform(lambda x:x.rolling(20,min_periods=20).std())
    av=g.volume.transform(lambda x:x.rolling(20,min_periods=20).mean())
    f["vrel"]=bars.volume/av.replace(0,np.nan)
    f["liq"]=np.log1p(bars.amount.clip(lower=0))
    f["trend"]=p/g.adjclose.transform(lambda x:x.rolling(60,min_periods=60).mean())-1
    f=f.replace([np.inf,-np.inf],np.nan)
    label=g.adjclose.shift(-5)/p-1
    # Reject training labels that cross missing calendar sessions.
    dates=pd.Index(bars.index.get_level_values("datetime").unique()).sort_values()
    seq=pd.Series(np.arange(len(dates)),index=dates)
    current=pd.Series(bars.index.get_level_values("datetime").map(seq),index=bars.index)
    future=current.groupby(level="instrument",sort=False).shift(-5)
    label=label.where((future-current)==5)
    eligible=f.notna().all(axis=1)&bars.raw_close.gt(0)&bars.volume.gt(0)
    f=f.loc[eligible]
    raw=f[["r20","r60","vol20"]].copy()
    f=f.groupby(level="datetime",sort=False).rank(pct=True).astype("float32")
    return f,label.reindex(f.index),raw
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--train",action="store_true")
    args=ap.parse_args()
    os.chdir(BASE)
    qlib.init(provider_uri=str(HISTORY),kernels=2,exp_manager={"class":"MLflowExpManager","module_path":"qlib.workflow.expm","kwargs":{"uri":(ROOT/"model_runs").as_uri(),"default_exp_name":"MarketResearch"}})
    uni,bars=load(args.train)
    f,label,raw=make_features(bars)
    latest=bars.index.get_level_values("datetime").max()
    if args.train:
        print("Building chronological research sample",flush=True)
        # Train only on dates fixed in advance; every fifth session avoids overlapping forward labels in train/validation.
        dates=pd.Index(f.index.get_level_values("datetime").unique()).sort_values()
        sample_dates=dates[::5]
        dt=f.index.get_level_values("datetime")
        use=((dt.isin(sample_dates))&(dt<pd.Timestamp("2026-01-01")))|(dt>=pd.Timestamp("2026-01-01"))
        ds=pd.concat({"feature":f.loc[use],"label":label.loc[use].rename("next5").to_frame()},axis=1).dropna()
        ds=ds.swaplevel().sort_index()
        dataset=DatasetH(handler=DataHandlerLP.from_df(ds),segments={"train":("2024-01-01","2024-12-20"),"valid":("2025-01-01","2025-12-20"),"test":("2026-01-01","2026-12-31")})
        model=LGBModel(num_boost_round=100,early_stopping_rounds=10,num_threads=4,seed=7,num_leaves=16,min_data_in_leaf=120,learning_rate=.04,verbosity=-1)
        with R.start(experiment_name="anonymous_market_research"):
            model.fit(dataset,verbose_eval=20)
            pred=model.predict(dataset)
        true=dataset.prepare("test",col_set="label").iloc[:,0]
        pair=pd.concat([pred.rename("score"),true.rename("actual")],axis=1).dropna()
        perday=pair.groupby(level="datetime").apply(lambda x:x.score.corr(x.actual,method="spearman") if len(x)>20 else np.nan)
        model.model.save_model(str(ROOT/"market_lgb.txt"))
        scores=pair.groupby(level="datetime").apply(lambda d:pd.Series({"top10_next5":d.nlargest(max(1,len(d)//10),"score").actual.mean(),"all_next5":d.actual.mean()}))
        metrics={"test_rows":len(pair),"test_days":len(perday),"mean_rank_ic":float(perday.mean()),"direction_accuracy":float((np.sign(pair.score)==np.sign(pair.actual)).mean()),"top10_mean_next5":float(scores.top10_next5.mean()),"all_mean_next5":float(scores.all_next5.mean()),"model":"Qlib LightGBM","train_period":"2024","validation_period":"2025","test_period":"2026","note":"Research scores; non-executable forward returns, no costs or fills."}
        (ROOT/"market_model_metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")
        print("OOS:",metrics,flush=True)
    model=lgb.Booster(model_file=str(ROOT/"market_lgb.txt"))
    today=f.xs(latest,level="datetime")
    score=pd.Series(model.predict(today[FEATURES].values),index=today.index,name="model_score")
    rows=bars.xs(latest,level="datetime")[["raw_close","volume","amount"]]
    out=uni.merge(rows,left_on="symbol",right_index=True,how="left").merge(raw.xs(latest,level="datetime"),left_on="symbol",right_index=True,how="left").merge(score,left_on="symbol",right_index=True,how="left")
    out["min_lot"]=np.where(out.board.eq("STAR"),200,100)
    out["min_lot_cost"]=out.min_lot*out.raw_close
    out["research_eligible"]=out.model_score.notna()&out.volume.gt(0)&out.min_lot_cost.le(9500)&~out.name.str.contains("ST|退",case=False,regex=True,na=False)
    out["rank"]=out.model_score.where(out.research_eligible).rank(ascending=False,method="first")
    out["date"]=latest.date().isoformat()
    out=out.sort_values(["research_eligible","model_score"],ascending=[False,False],na_position="last")
    out.to_csv(ROOT/"market_rank.csv",index=False,encoding="utf-8-sig")
    met={"asof":latest.date().isoformat(),"universe":len(out),"with_daily":int(out.raw_close.notna().sum()),"rankable":int(out.model_score.notna().sum()),"educational_eligible":int(out.research_eligible.sum()),"exchange_coverage":out.groupby("exchange").raw_close.count().to_dict(),"listed":out.groupby("exchange").size().to_dict()}
    (ROOT/"rank_metadata.json").write_text(json.dumps(met,indent=2),encoding="utf-8")
    print("Ranking:",met,flush=True)
if __name__=="__main__":main()

