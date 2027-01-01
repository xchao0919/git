"""Market regimes using point-in-time past index prices only."""
import time,json
from pathlib import Path
import pandas as pd, numpy as np, akshare as ak
ROOT=Path(__file__).resolve().parent;OUT=ROOT/"index_regimes";OUT.mkdir(exist_ok=True)
meta={}
for sym in ["sh000001","sh000300","sh000905"]:
 try:
  x=ak.index_zh_daily_sina(symbol=sym)
  x["date"]=pd.to_datetime(x["date"]);x=x.sort_values("date").drop_duplicates("date").set_index("date")
  x=x.loc[(x.index>="2007-01-01")&(x.index<="2026-12-31")].copy()
  if x.empty:raise ValueError("No period data")
  x["r60"]=x.close.pct_change(60,fill_method=None);x["r120"]=x.close.pct_change(120,fill_method=None)
  x["ma120"]=x.close.rolling(120).mean()
  x["drawdown120"]=x.close/x.close.rolling(120).max()-1
  x["vol60"]=x.close.pct_change(fill_method=None).rolling(60).std()*np.sqrt(252)
  # Predetermined thresholds, no hindsight or future trend. Regime at current close, usable next session.
  bull=(x.close>x.ma120)&(x.r120>.08)
  bear=(x.close<x.ma120)&(x.r120<-.08)
  x["regime"]=np.select([x.r120.isna(),bull,bear],["unknown","bull","bear"],default="sideways")
  x.loc[x.index>="2008-01-01"].to_csv(OUT/(sym+"_daily.csv"),encoding="utf-8-sig")
  w=x.loc[x.index>="2008-01-01"]
  grp=w.groupby(w.index.year).agg(first_close=("close","first"),end_close=("close","last"),sessions=("close","size"))
  grp["year_return_pct"]=w.close.resample("YE").last().pct_change().values*100
  prior=x.loc[x.index<"2008-01-01","close"]
  if len(prior):grp.loc[2008,"year_return_pct"]=(grp.loc[2008,"end_close"]/prior.iloc[-1]-1)*100
  for k in ["bull","bear","sideways","unknown"]:grp[k+"_sessions"]=w.regime.eq(k).groupby(w.index.year).sum()
  grp.to_csv(OUT/(sym+"_annual.csv"),encoding="utf-8-sig")
  meta[sym]={"first":str(w.index.min().date()),"last":str(w.index.max().date()),"rows":int(len(w)),"regime_counts":w.regime.value_counts().to_dict(),"source":"AKShare index_zh_daily_sina / Sina public index quotes"}
  print("INDEX",sym,meta[sym],flush=True)
 except Exception as e:meta[sym]={"error":type(e).__name__+":"+str(e)[:150]};print("INDEX ERROR",sym,type(e).__name__,flush=True)
 (OUT/"metadata.json").write_text(json.dumps({"indices":meta,"regime_definition":"120-session return >8% and close above MA120 = bull; < -8% and close below MA120 = bear; else sideways. Known at close, eligible next session; fixed rule, not ex post regimes. Market trend is not equivalent to macro economic cycle. Index price not dividend total return."},indent=2,ensure_ascii=False),encoding="utf8")
 time.sleep(1)
print("INDEX REGIME COMPLETE",flush=True)

