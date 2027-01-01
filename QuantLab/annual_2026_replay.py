"""Chronological historical paper matching: 2026 only, fixed prior-year Qlib model."""
from pathlib import Path
import os, json, threading, math
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import numpy as np
BASE=Path(__file__).resolve().parent
OUT=BASE/"annual_2026"
RUNTIME=OUT/"replay_runtime"
(RUNTIME/".vntrader").mkdir(parents=True,exist_ok=True)
os.chdir(RUNTIME)
from vnpy.event import Event,EventEngine
from vnpy.trader.constant import Exchange,Product,Direction,Offset,OrderType
from vnpy.trader.object import ContractData,OrderRequest,TickData
from vnpy.trader.event import EVENT_TRADE,EVENT_TICK
from vnpy_paperaccount.engine import PaperEngine
TZ=ZoneInfo("Asia/Shanghai")
CASH=10000.0
def lot(sym):return 200 if sym.startswith(("SH688","SH689")) else 100
def charge(side,qty,price):
    v=qty*price
    return round(max(5,v*.0003)+v*.00001+v*.0005+(v*.0005 if side=="SELL" else 0),2)
def is_main(s):return s.startswith(("SH600","SH601","SH603","SH605","SZ000","SZ001","SZ002","SZ003"))
class Matcher:
    def __init__(self):
        self.contracts={}
        parent=self
        class LocalOnly:
            def get_contract(self,symbol):return parent.contracts.get(symbol)
            def get_all_gateway_names(self):return []
            def subscribe(self,*args):pass
            def query_history(self,*args):return []
        self.ev=EventEngine()
        self.engine=PaperEngine(LocalOnly(),self.ev)
        self.engine.positions.clear()
        self.engine.instant_trade=False
        self.engine.trade_slippage=0  # charged in the ledger
        self.received=[]
        self.done=threading.Event()
        def on_trade(e):
            self.received.append(e.data);self.done.set()
        self.ev.register(EVENT_TRADE,on_trade)
        self.ev.start()
    def contract(self,s):
        code=s[2:]
        ex={"SH":Exchange.SSE,"SZ":Exchange.SZSE,"BJ":Exchange.BSE}[s[:2]]
        vt=f"{code}.{ex.value}"
        if vt not in self.contracts:
            self.contracts[vt]=ContractData(gateway_name="HISTORICAL_REPLAY",symbol=code,exchange=ex,name=s,product=Product.EQUITY,size=1,pricetick=.01,min_volume=lot(s),net_position=True)
        return self.contracts[vt]
    def fill(self,s,side,qty,price,date):
        c=self.contract(s);self.received.clear();self.done.clear()
        req=OrderRequest(symbol=c.symbol,exchange=c.exchange,direction=Direction.LONG if side=="BUY" else Direction.SHORT,type=OrderType.MARKET,volume=qty,offset=Offset.OPEN if side=="BUY" else Offset.CLOSE,reference="HISTORICAL_ONLY")
        oid=self.engine.send_order(req,"PAPER")
        if not oid.startswith("PAPER."):raise RuntimeError("Paper order rejected")
        tick=TickData(gateway_name="HISTORICAL_REPLAY",symbol=c.symbol,exchange=c.exchange,datetime=datetime.fromisoformat(date+"T09:30:00").replace(tzinfo=TZ),last_price=price,bid_price_1=price,ask_price_1=price,bid_volume_1=qty,ask_volume_1=qty)
        self.ev.put(Event(EVENT_TICK,tick))
        if not self.done.wait(8):raise RuntimeError("Paper matching timed out")
        t=self.received[0]
        if t.gateway_name!="PAPER" or int(t.volume)!=qty or not math.isclose(t.price,price,rel_tol=1e-8):raise RuntimeError("Unexpected paper fill")
        return t
    def close(self):self.ev.stop()

def backtest(name,main_only,days,prior,mapping,book,signals):
    cash=CASH; holdings={}; ledger=[]; curve=[{"date":"2026-01-01","equity":CASH,"cash":CASH,"positions":0}]
    blocks=[]; action_count=0; stale_count=0; peak=CASH; prev_date=prior
    matcher=Matcher()
    def valid_open(symbol,current,prev,side):
        if symbol not in current.index or symbol not in prev.index:return "missing_open"
        raw=float(current.at[symbol,"raw_open"]); prevclose=float(prev.at[symbol,"raw_close"])
        if not np.isfinite(raw) or raw<=0 or prevclose<=0:return "missing_open"
        # Conservative proxy: block large opening gaps on either side because historical ST/limit book is unavailable.
        if abs(raw/prevclose-1)>=.045:return "opening_gap_guard"
        return None
    def execute(symbol,side,qty,price,date,signal_date):
        nonlocal cash
        fee=charge(side,qty,price)
        if side=="BUY":
            assert symbol not in holdings and len(holdings)<3 and qty%lot(symbol)==0
            if cash+1e-7<qty*price+fee:raise RuntimeError("Cash deficit")
        else:
            assert symbol in holdings and date>holdings[symbol]["buy_date"] and qty==holdings[symbol]["qty"]
        trade=matcher.fill(symbol,side,qty,price,date)
        if side=="BUY":
            cash=round(cash-qty*price-fee,2)
            holdings[symbol]={"qty":qty,"mark":price,"basis":price,"buy_date":date,"cost":qty*price+fee}
            pnl=None
        else:
            cash=round(cash+qty*price-fee,2)
            pnl=round(qty*price-fee-holdings[symbol]["cost"],2)
            holdings.pop(symbol)
        ledger.append({"date":date,"signal_date":signal_date,"symbol":symbol,"side":side,"shares":qty,"price":round(price,4),"fees":fee,"cash":cash,"closed_pnl":pnl})
    try:
        for date in days:
            current=book[date]
            prev=book[prev_date]
            if date in mapping:
                signal_date=mapping[date]
                assert signal_date<date and signal_date==prev_date
                equity_prior=cash+sum(h["qty"]*h["mark"] for h in holdings.values())
                budget=equity_prior*.30
                cand=signals.get(date,pd.DataFrame()).copy()
                if not cand.empty:
                    cand=cand[(cand.score>0)&(cand.raw_close>0)&(cand.volume>0)]
                    if main_only:cand=cand[cand.instrument.map(is_main)]
                    cand=cand[cand.instrument.map(lot)*cand.raw_close+5<=budget]
                    cand=cand.sort_values(["score","instrument"],ascending=[False,True])
                desired=list(cand.instrument.head(3)) if not cand.empty else []
                # Keep retained names; sell old names before purchasing new names.
                for symbol in list(holdings):
                    if symbol in desired:continue
                    why=valid_open(symbol,current,prev,"SELL")
                    if why:
                        blocks.append({"date":date,"symbol":symbol,"side":"SELL","reason":why});continue
                    execute(symbol,"SELL",holdings[symbol]["qty"],float(current.at[symbol,"raw_open"]),date,signal_date)
                for symbol in desired:
                    if symbol in holdings or len(holdings)>=3:continue
                    why=valid_open(symbol,current,prev,"BUY")
                    if why:
                        blocks.append({"date":date,"symbol":symbol,"side":"BUY","reason":why});continue
                    price=float(current.at[symbol,"raw_open"])
                    reference=float(prev.at[symbol,"raw_close"])
                    unit=lot(symbol)
                    qty=int(budget/reference//unit)*unit
                    while qty>0 and (qty*price+charge("BUY",qty,price)>cash or qty*price+charge("BUY",qty,price)>budget*1.04):qty-=unit
                    if qty<=0:
                        blocks.append({"date":date,"symbol":symbol,"side":"BUY","reason":"insufficient_cash_or_lot"});continue
                    execute(symbol,"BUY",qty,price,date,signal_date)
            for sym,h in holdings.items():
                if sym in current.index:
                    p=float(current.at[sym,"raw_close"])
                    if np.isfinite(p) and p>0:
                        h["mark"]=p
                        if sym in prev.index:
                            old=float(prev.at[sym,"adjclose"])/float(prev.at[sym,"raw_close"])
                            new=float(current.at[sym,"adjclose"])/p
                            if np.isfinite(old) and np.isfinite(new) and old>0 and abs(new/old-1)>.0005:action_count+=1
                        continue
                stale_count+=1
            equity=round(cash+sum(h["qty"]*h["mark"] for h in holdings.values()),2)
            assert cash>=-1e-6 and len(holdings)<=3
            peak=max(peak,equity)
            curve.append({"date":date,"equity":equity,"cash":cash,"positions":len(holdings)})
            prev_date=date
        c=pd.DataFrame(curve);t=pd.DataFrame(ledger,columns=["date","signal_date","symbol","side","shares","price","fees","cash","closed_pnl"])
        c.to_csv(OUT/(name+"_equity.csv"),index=False)
        t.to_csv(OUT/(name+"_trades.csv"),index=False)
        pd.DataFrame(blocks,columns=["date","symbol","side","reason"]).to_csv(OUT/(name+"_blocked.csv"),index=False)
        sells=t[t.side=="SELL"]; win=float((sells.closed_pnl>0).mean()) if len(sells) else None
        fees=float(t.fees.sum());gross=float((t.shares*t.price).sum())
        metrics={"name":name,"initial_cash":CASH,"final_equity":float(c.equity.iloc[-1]),"return_pct":float((c.equity.iloc[-1]/CASH-1)*100),"max_drawdown_pct":float((c.equity/c.equity.cummax()-1).min()*100),"fees":fees,"trades":len(t),"closed_trades":len(sells),"win_rate":win,"turnover_multiple":gross/CASH,"blocked_orders":len(blocks),"stale_holding_days":stale_count,"held_corporate_action_events_unmodeled":action_count,"ending_cash":cash,"ending_holdings":holdings}
        print(json.dumps(metrics,indent=2),flush=True)
        return metrics
    finally:matcher.close()
def main():
    c=json.loads((OUT/"calendar.json").read_text())
    bars=pd.read_csv(OUT/"daily_execution.csv.gz",dtype={"instrument":str,"datetime":str})
    book={d:x.set_index("instrument") for d,x in bars.groupby("datetime",sort=False)}
    sig=pd.read_csv(OUT/"weekly_signals.csv.gz",dtype={"trade_date":str,"instrument":str})
    signals={d:x for d,x in sig.groupby("trade_date",sort=False)}
    results=[backtest("all_market",False,c["days"],c["first_prior"],c["weekly_signal_map"],book,signals),backtest("mainboard",True,c["days"],c["first_prior"],c["weekly_signal_map"],book,signals)]
    (OUT/"portfolio_metrics.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
    print("Replay complete: 2026 only; no live orders.")
if __name__=="__main__":main()

