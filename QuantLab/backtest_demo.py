from pathlib import Path
import argparse
import pandas as pd
import akshare as ak
from backtesting import Backtest, Strategy

BASE=Path(__file__).parent
CASH=10000
SYMBOL="510300"
START="20200101"
END="20261230"
def ma(values,n):
    return pd.Series(values).rolling(n).mean()
def commission(size,price):
    return max(5.,abs(size)*price*0.0003)+abs(size)*price*0.0005
def get_data(refresh=False):
    cache=BASE/"510300_daily.csv"
    if cache.exists() and not refresh:
        return pd.read_csv(cache,index_col=0,parse_dates=True)
    try:
        df=ak.fund_etf_hist_em(symbol=SYMBOL,period="daily",start_date=START,end_date=END,adjust="")
        df=df.rename(columns={"日期":"Date","开盘":"Open","最高":"High","最低":"Low","收盘":"Close","成交量":"Volume"})
        df=df[["Date","Open","High","Low","Close","Volume"]]
        print("Data source: AKShare Eastmoney")
    except Exception as e:
        print("Eastmoney unavailable:",type(e).__name__, "trying Sina")
        df=ak.fund_etf_hist_sina(symbol="sh"+SYMBOL).rename(columns={"date":"Date","open":"Open","high":"High","low":"Low","close":"Close","volume":"Volume"})
        df=df[["Date","Open","High","Low","Close","Volume"]]
        print("Data source: AKShare Sina")
    df["Date"]=pd.to_datetime(df["Date"])
    df=df.set_index("Date").sort_index().loc["2020-01-01":"2026-12-30"]
    df=df.apply(pd.to_numeric,errors="raise").dropna()
    if len(df)<900 or not df.index.is_unique or (df[["Open","High","Low","Close"]]<=0).any().any():
        raise ValueError("Incomplete or invalid historical data")
    df.to_csv(cache)
    return df

class MovingAverage(Strategy):
    def init(self):
        self.fast=self.I(ma,self.data.Close,20)
        self.slow=self.I(ma,self.data.Close,60)
    def next(self):
        if self.fast[-1]>self.slow[-1] and not self.position:
            units=int(self.equity*0.95/self.data.Close[-1]//100)*100
            if units>=100:
                self.buy(size=units)
        elif self.fast[-1]<self.slow[-1] and self.position:
            self.position.close()

def main():
    args=argparse.ArgumentParser()
    args.add_argument("--refresh",action="store_true")
    opts=args.parse_args()
    df=get_data(opts.refresh)
    print("Data:",len(df),df.index.min().date(),df.index.max().date())
    b=Backtest(df,MovingAverage,cash=CASH,commission=commission,margin=1,trade_on_close=False,exclusive_orders=True,finalize_trades=False)
    stats=b.run()
    print(stats)
    stats.drop(["_strategy","_equity_curve","_trades"]).to_csv(BASE/"summary.csv",header=["value"])
    stats["_trades"].to_csv(BASE/"trades.csv",index=False)
    stats["_equity_curve"].to_csv(BASE/"equity.csv")
    b.plot(filename=str(BASE/"report.html"),open_browser=False)
    print("Output: summary.csv trades.csv equity.csv report.html")

if __name__=="__main__":
    main()

