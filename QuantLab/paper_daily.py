"""Local paper account only: public completed daily bars, no broker gateway."""
from pathlib import Path
import json, os, sys, subprocess, threading, time, argparse
from datetime import datetime
from zoneinfo import ZoneInfo

BASE=Path(__file__).resolve().parent
SYMBOL="510300"
TZ=ZoneInfo("Asia/Shanghai")
def setup(verify):
    directory=BASE/("paper_test" if verify else "paper")
    (directory/".vntrader").mkdir(parents=True,exist_ok=True)
    os.chdir(directory)
    return directory

def fee(q,p):
    return round(max(5, q*p*0.0003)+q*p*0.0005,2)

def run():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    work=setup(args.verify)
    import pandas as pd
    from vnpy.event import Event, EventEngine
    from vnpy.trader.constant import Exchange, Product, Direction, Offset, OrderType
    from vnpy.trader.object import ContractData, OrderRequest, TickData
    from vnpy.trader.event import EVENT_TRADE, EVENT_TICK
    from vnpy_paperaccount.engine import PaperEngine

    # Deliberately no broker gateway or credentials.
    contract=ContractData(gateway_name="PUBLIC_DAILY", symbol=SYMBOL, exchange=Exchange.SSE,
        name="CSI 300 ETF", product=Product.ETF, size=1, pricetick=0.001,
        min_volume=100, net_position=True)
    class LocalOnly:
        def get_contract(self,symbol):
            return contract if symbol==contract.vt_symbol else None
        def get_all_gateway_names(self):
            return []
        def subscribe(self,*args):
            pass
        def query_history(self,*args):
            return []
    event=EventEngine()
    engine=PaperEngine(LocalOnly(), event)
    engine.positions.clear()  # the atomic virtual ledger below is authoritative
    engine.instant_trade=False
    engine.trade_slippage=0   # assumed slippage charged in cash ledger
    received=[]
    done=threading.Event()
    def on_trade(e):
        received.append(e.data)
        done.set()
    event.register(EVENT_TRADE,on_trade)
    event.start()

    def match(side,qty,price,day):
        if qty<=0 or qty%100 or price<=0:
            raise ValueError("Invalid paper order")
        done.clear()
        received.clear()
        request=OrderRequest(symbol=SYMBOL,exchange=Exchange.SSE,
            direction=Direction.LONG if side=="BUY" else Direction.SHORT,
            type=OrderType.MARKET,volume=qty,
            offset=Offset.OPEN if side=="BUY" else Offset.CLOSE, reference="LOCAL_PAPER_ONLY")
        order=engine.send_order(request,"PAPER")
        if not order.startswith("PAPER."):
            raise RuntimeError("Paper order rejected")
        tick=TickData(gateway_name="PUBLIC_DAILY",symbol=SYMBOL,exchange=Exchange.SSE,
            datetime=datetime.fromisoformat(day+"T09:30:00").replace(tzinfo=TZ),
            last_price=price,ask_price_1=price,bid_price_1=price,
            ask_volume_1=qty,bid_volume_1=qty)
        event.put(Event(EVENT_TICK,tick))
        if not done.wait(8):
            raise RuntimeError("No simulated fill; ledger unchanged")
        trade=received[0]
        if trade.gateway_name!="PAPER" or int(trade.volume)!=qty or abs(trade.price-price)>1e-8:
            raise RuntimeError("Unexpected simulated fill")
        return trade

    try:
        if args.verify:
            buy=match("BUY",100,4.0,"2026-12-29")
            sell=match("SELL",100,4.1,"2026-12-30")
            assert engine.get_position(contract.vt_symbol,Direction.NET).volume==0
            print("PASS: official vn.py PaperAccount simulated buy and sell; no broker connection.")
            print("Test prices synthetic, actual account untouched.", buy.vt_tradeid,sell.vt_tradeid)
            return
        subprocess.run([str(BASE/".venv"/"Scripts"/"python.exe"),str(BASE/"refresh_market.py")],check=True,timeout=90)
        df=pd.read_csv(BASE/"paper_market.csv",index_col=0,parse_dates=True)
        df["fast"]=df.Close.rolling(20).mean()
        df["slow"]=df.Close.rolling(60).mean()
        def signal(row):
            return "LONG" if row.fast>row.slow else "FLAT"
        path=work/"account.json"
        today=df.index[-1].date().isoformat()
        if path.exists():
            state=json.loads(path.read_text(encoding="utf-8"))
        else:
            # Start NOW; never retrospectively buy before account inception.
            row=df.iloc[-1]
            state={"mode":"LOCAL_PAPER_DAILY","symbol":SYMBOL,"initial_cash":10000.0,"cash":10000.0,"shares":0,
                "cost_basis":0.0,"asof":today,"signal":signal(row),"close":float(row.Close),"trades":[],
                "equity":10000.0,"started_at":datetime.now(TZ).isoformat()}
        state.setdefault("history",[{"date":state["asof"],"equity":state["equity"]}])
        pos=engine.get_position(contract.vt_symbol,Direction.NET)
        pos.volume=state["shares"]; pos.price=state["cost_basis"]
        # Only a previously saved signal can drive the next session's fill.
        # If several sessions elapsed, skip missed days rather than fabricate a live trade.
        unseen=df[df.index>pd.Timestamp(state["asof"])]
        if len(unseen)>1:
            state["skipped_sessions"]=state.get("skipped_sessions",0)+len(unseen)
            state["asof"]=today
            state["signal"]=signal(df.iloc[-1]); state["close"]=float(df.iloc[-1].Close); state["equity"]=round(state["cash"]+state["shares"]*state["close"],2)
            unseen=unseen.iloc[0:0]
        for day,row in unseen.iterrows():
            date=day.date().isoformat()
            price=float(row.Open)
            s=state["signal"]
            qty=0; side=None
            if date<=state["started_at"][:10]:
                pass  # never generate fills dated before account inception
            elif s=="LONG" and state["shares"]==0:
                qty=int(state["cash"]*0.95/state["close"]//100)*100
                while qty>0 and qty*price+fee(qty,price)>state["cash"]:
                    qty-=100
                if qty>0: side="BUY"
            elif s=="FLAT" and state["shares"]>0:
                qty=state["shares"]; side="SELL"
            if side:
                trade=match(side,qty,price,date)
                charge=fee(qty,trade.price)
                if side=="BUY":
                    state["cash"]=round(state["cash"]-qty*trade.price-charge,2)
                    state["shares"]=qty
                    state["cost_basis"]=trade.price
                else:
                    state["cash"]=round(state["cash"]+qty*trade.price-charge,2)
                    state["shares"]=0
                    state["cost_basis"]=0
                state["trades"].append({"market_date":date,"recorded_at":datetime.now(TZ).isoformat(),"side":side,"shares":qty,
                    "simulated_price":trade.price,"assumed_cost":charge,"paper_trade_id":trade.vt_tradeid,
                    "price_source":"completed daily bar open, not live orderbook"})
            state["asof"]=date
            state["close"]=float(row.Close)
            state["signal"]=signal(row)
            state["equity"]=round(state["cash"]+state["shares"]*state["close"],2)
        state["last_checked_at"]=datetime.now(TZ).isoformat()
        history=state.setdefault("history",[])
        point={"date":state["asof"],"equity":state["equity"]}
        if not history or history[-1]["date"]!=point["date"]:
            history.append(point)
        else:
            history[-1]=point
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
        tmp.replace(path)
        print(json.dumps({k:v for k,v in state.items() if k!="trades"},indent=2))
        print("Paper trades:",len(state["trades"]))
        if (BASE/"dashboard.py").exists():
            subprocess.run([str(BASE/".venv"/"Scripts"/"python.exe"),str(BASE/"dashboard.py")],check=True,timeout=30)
        print("Daily simulator only; next signal is pending until next completed trading session is observed.")
    finally:
        event.stop()
if __name__=="__main__":
    run()





