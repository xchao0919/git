"""Fixed model; chronological 2026 signal and execution data. No live orders."""
import os
for k in ("LOGNAME","USER","LNAME","USERNAME"):os.environ[k]="anonymous"
from pathlib import Path
import sqlite3,json
import pandas as pd, numpy as np
import qlib
from qlib.data import D
import lightgbm as lgb
from market_rank import make_features,FEATURES
BASE=Path(__file__).resolve().parent
ROOT=BASE/"market"
OUT=BASE/"annual_2026"
H=ROOT/"historical_qlib"
def main():
    OUT.mkdir(exist_ok=True)
    qlib.init(provider_uri=str(H),kernels=2)
    archive=pd.read_csv(H/"instruments"/"all.txt",sep="\t",header=None,names=["symbol","start","end"])
    # Use historical instruments, not the present-day list. Data outside listing intervals are missing.
    symbols=sorted(set(archive.symbol))
    fields=["$adjclose","$close","$open","$factor","$volume","$amount"]
    parts=[]
    for i in range(0,len(symbols),700):
        d=D.features(symbols[i:i+700],fields,start_time="2025-08-01",end_time="2026-12-30",freq="day",disk_cache=0)
        d.columns=["adjclose","nc","no","factor","nv","amount"]
        d["raw_close"]=d.nc/d.factor;d["raw_open"]=d.no/d.factor;d["volume"]=d.nv*d.factor
        parts.append(d[["adjclose","raw_close","raw_open","volume","amount"]].astype("float32"))
        print("2026 data read:",min(i+700,len(symbols)),"/",len(symbols),flush=True)
    bars=pd.concat(parts)
    with sqlite3.connect(ROOT/"daily_increment.sqlite") as db:
        new=pd.read_sql_query("SELECT symbol AS instrument,tradedate AS datetime,adjclose,close AS raw_close,open AS raw_open,volume,amount FROM daily WHERE tradedate='2026-12-31'",db)
    if new.empty:raise RuntimeError("Missing final trading day: 2026-12-31")
    new.datetime=pd.to_datetime(new.datetime)
    new=new.set_index(["instrument","datetime"]).astype("float32")
    bars=pd.concat([bars,new]);bars=bars[~bars.index.duplicated(keep="last")].sort_index()
    f,_,_=make_features(bars)
    days=pd.Index(bars.index.get_level_values("datetime").unique()).sort_values()
    test=days[(days>="2026-01-01")&(days<="2026-12-31")]
    if test[-1]!=pd.Timestamp("2026-12-31"):raise RuntimeError("Incomplete end date")
    # Signal only from the prior trading day; trade on first session of each calendar week.
    weeks=test.to_series().dt.to_period("W-SUN")
    first=test[~weeks.duplicated().values]
    prev={d:days[days.get_loc(d)-1] for d in first}
    signal_days=set(prev.values())
    signal=f[f.index.get_level_values("datetime").isin(signal_days)]
    mdl=lgb.Booster(model_file=str(ROOT/"market_lgb.txt"))
    score=pd.Series(mdl.predict(signal[FEATURES].values),index=signal.index,name="score")
    out=pd.concat([score,bars.raw_close.reindex(score.index),bars.volume.reindex(score.index)],axis=1).dropna()
    out["signal_date"]=out.index.get_level_values("datetime")
    mapping={d:s.strftime("%Y-%m-%d") for d,s in prev.items()}
    reverse={v:k.strftime("%Y-%m-%d") for k,v in mapping.items()}
    # mapping generated without price observations from the trade date.
    out["trade_date"]=out.signal_date.dt.strftime("%Y-%m-%d").map(reverse)
    out=out.reset_index().drop(columns=["datetime"])
    out.to_csv(OUT/"weekly_signals.csv.gz",index=False,compression="gzip")
    first_prior=prev[first[0]]
    daily=bars[(bars.index.get_level_values("datetime")>=first_prior)&(bars.index.get_level_values("datetime")<=test[-1])].dropna(subset=["raw_close"])
    daily= daily[daily.raw_close.gt(0)]
    daily.to_csv(OUT/"daily_execution.csv.gz",compression="gzip")
    (OUT/"calendar.json").write_text(json.dumps({"days":[x.strftime("%Y-%m-%d") for x in test],"first_prior":first_prior.strftime("%Y-%m-%d"),"weekly_signal_map":{d.strftime("%Y-%m-%d"):s.strftime("%Y-%m-%d") for d,s in prev.items()}},indent=2),encoding="utf-8")
    print("Saved",len(test),"sessions,",len(out),"weekly scores,",len(daily),"day-symbol bars",flush=True)
if __name__=="__main__":main()

