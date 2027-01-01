from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import akshare as ak
import pandas as pd

base=Path(__file__).resolve().parent
now=datetime.now(ZoneInfo("Asia/Shanghai"))
df=ak.fund_etf_hist_sina(symbol="sh510300")
df=df.rename(columns={"date":"Date","open":"Open","high":"High","low":"Low","close":"Close","volume":"Volume"})
df=df[["Date","Open","High","Low","Close","Volume"]]
df["Date"]=pd.to_datetime(df["Date"])
df=df.set_index("Date").sort_index().apply(pd.to_numeric,errors="raise")
df=df.loc["2020-01-01":]; df=df[df.index.date<=now.date()]
if (now.hour,now.minute)<(15,30):
    df=df[df.index.date<now.date()]
if len(df)<100 or not df.index.is_unique or df.isna().any().any() or (df[["Open","High","Low","Close"]]<=0).any().any():
    raise RuntimeError("Invalid market data: no simulated orders executed")
out=base/"paper_market.csv"
tmp=out.with_suffix(".tmp")
df.to_csv(tmp)
tmp.replace(out)
print("Public AKShare Sina daily bars:",len(df),"latest completed date:",df.index[-1].date())


