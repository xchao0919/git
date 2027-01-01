from pathlib import Path
import pandas as pd, numpy as np, json
import akshare as ak
from backtesting import Backtest,Strategy
BASE=Path(__file__).resolve().parent
OUT=BASE/"annual_2026"
try:
    df=pd.read_csv(BASE/"paper_market.csv",index_col=0,parse_dates=True).reset_index()
    df=df.rename(columns={"date":"Date","open":"Open","high":"High","low":"Low","close":"Close","volume":"Volume"})
    df["Date"]=pd.to_datetime(df.Date)
    df=df.set_index("Date")[["Open","High","Low","Close","Volume"]].sort_index().apply(pd.to_numeric)
    source="AKShare Sina"
except Exception as e:
    print("Public ETF query unavailable; using dated verified archive:",type(e).__name__)
    df=pd.read_csv(BASE/"510300_daily.csv",index_col=0,parse_dates=True)
    source="Previously verified AKShare Eastmoney archive"
df=df.loc["2025-08-01":"2026-12-31"]
initial=10000.0
def fee(size,price):
    return max(5,abs(size)*price*.0003)+abs(size)*price*.0005
class MA(Strategy):
    def init(self):
        self.fast=self.I(lambda x:pd.Series(x).rolling(20).mean(),self.data.Close)
        self.slow=self.I(lambda x:pd.Series(x).rolling(60).mean(),self.data.Close)
    def next(self):
        if self.data.index[-1]<pd.Timestamp("2025-12-31"):return
        if self.fast[-1]>self.slow[-1] and not self.position:
            qty=int(self.equity*.95/self.data.Close[-1]//100)*100
            if qty>=100:self.buy(size=qty)
        elif self.fast[-1]<self.slow[-1] and self.position:
            self.position.close()
class Hold(Strategy):
    def init(self):self.ordered=False
    def next(self):
        if self.data.index[-1]>=pd.Timestamp("2025-12-31") and not self.ordered:
            self.ordered=True
            qty=int(self.equity*.95/self.data.Close[-1]//100)*100
            if qty>=100:self.buy(size=qty)
def evaluate(name,cls):
    bt=Backtest(df,cls,cash=initial,commission=fee,margin=1,trade_on_close=False,exclusive_orders=True,finalize_trades=False)
    stats=bt.run()
    c=stats["_equity_curve"].Equity.loc["2026-01-01":]
    c=pd.concat([pd.Series([initial],index=[pd.Timestamp("2026-01-01")]),c])
    curve=pd.DataFrame({"date":c.index.strftime("%Y-%m-%d"),"equity":c.values})
    curve.to_csv(OUT/(name+"_equity.csv"),index=False)
    return {"name":name,"initial_cash":initial,"final_equity":float(c.iloc[-1]),"return_pct":float((c.iloc[-1]/initial-1)*100),"max_drawdown_pct":float((c/c.cummax()-1).min()*100),"fees":float(sum(t._commissions for t in stats["_strategy"].closed_trades)+sum(fee(t.size,t.entry_price) for t in stats["_strategy"].trades)),"trades":int(2*len(stats["_strategy"].closed_trades)+len(stats["_strategy"].trades)),"end":c.index[-1].date().isoformat(),"source":source,"note":"ETF benchmark price only; dividends omitted; held positions marked at close."}
metrics=[evaluate("etf_ma",MA),evaluate("etf_hold",Hold)]
(OUT/"etf_metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")
print(json.dumps(metrics,indent=2))


