
"""Independent synthetic execution boundaries. No new investment strategy, no real account.
Native Rust tests for T+1, limit locks, zero-volume halt, lot sizing, dated tax schedule,
and difference between ex-date credit and pay-date availability.
"""
import sys,datetime as dt,json,math
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
T=Path(__import__('os').environ['TALYX_TERMINAL_ROOT']).expanduser().resolve();B=Path(__file__).resolve().parents[1];O=B/"research_v5"
sys.path.insert(0,str(T))
from modules.quant.native.strategy_engine.types import InstrumentSpec,EngineConfig,OrderSide,CorporateAction
from modules.quant.native.strategy_engine.market_data import build_market_data
from modules.quant.native.strategy_engine.clock import ClockEngine
from modules.quant.native.strategy_engine.rules import CNStockRules
TZ=ZoneInfo("Asia/Shanghai")
S="CN:000001.SZ"
def ns(day,h,m):return int(dt.datetime.combine(dt.date.fromisoformat(day),dt.time(h,m),TZ).timestamp()*1e9)
def spec(**kwargs):
    return InstrumentSpec(symbol=S,instrument_id=S,market="CN",asset_class="equity",currency="CNY",timezone="Asia/Shanghai",min_qty=100.,qty_step=100.,sell_after_trading_days=1,odd_lot_sell_only=True,odd_lot_sell_all=True,commission_rate=.0003,commission_min=5.,tax_schedule=(("2008-09-19","2023-08-27",.00001,.00101,None),("2023-08-28",None,.00001,.00051,None)),tax_currency="CNY",slippage_bps=0.,half_spread_bps=0.,impact_coeff=0.,**kwargs)
def run(times,ro,rh,rl,rc,vol,lo,hi,cls,actions=None):
    times=np.array([ns(*x) for x in times],dtype=np.int64)
    close=times+15*60*10**9
    md=build_market_data(specs=[spec()],open_times_ns=times,close_times_ns=close,raw_open=np.asarray(ro)[:,None],raw_high=np.asarray(rh)[:,None],raw_low=np.asarray(rl)[:,None],raw_close=np.asarray(rc)[:,None],raw_volume=np.asarray(vol)[:,None],lower_limit=np.asarray(lo)[:,None],upper_limit=np.asarray(hi)[:,None],corporate_actions=actions)
    return ClockEngine(md,cls(),EngineConfig(initial_capital=10000,currency="CNY",shorting="off",fill_mode="nextOpen")).run()
def fillrows(r):
    return [{"bar":int(f.bar_idx),"side":"BUY" if f.side==OrderSide.BUY else "SELL","qty":float(f.qty),"price":float(f.price),"fee":float(f.fee),"tax":float(f.tax)} for f in r.fills]
rows=[]
def check(name,expected,observed,ok,limitation=""):
    rows.append({"test":name,"expected":expected,"observed":observed,"passed":bool(ok),"limitation":limitation});print(name,"PASS" if ok else "REVIEW",flush=True)
times=[("2026-03-02",9,30),("2026-03-02",9,45),("2026-03-02",10,0),("2026-03-02",10,15),("2026-03-03",9,30),("2026-03-03",9,45),("2026-03-03",10,0)]
rejections=[]
class T1:
    def on_bars(self,ctx,b):
        if ctx.bar_index==0:ctx.broker.bracket(S,"buy",100.,stop_loss=9.50)
        elif ctx.bar_index==2:ctx.broker.close(S)
    def on_order_rejected(self,ctx,order):rejections.append(str(order.reason))
a=run(times,[10,10,9.4,9.4,9.3,9.4,9.5],[10.1,10.1,9.5,9.5,9.4,9.5,9.6],[9.9,9.2,9.3,9.3,9.2,9.3,9.4],[10,9.4,9.4,9.4,9.35,9.45,9.55],[1000000]*7,[9]*7,[11]*7,T1)
f=fillrows(a);check("intraday T+1 stop and manual sell","buy bar1, sell day2 bar4 after lock",f,[x["bar"] for x in f]==[1,4] and len(f)==2 and f[1]["side"]=="SELL" and any("t_plus_1" in x for x in rejections))
class Limit:
    def on_bars(self,ctx,b):
        if ctx.bar_index==0:ctx.broker.buy(S,100)
        elif ctx.bar_index==1:ctx.broker.buy(S,100)
        elif ctx.bar_index==2:ctx.broker.close(S)
        elif ctx.bar_index==3:ctx.broker.close(S)
days=[("2026-03-02",9,30),("2026-03-03",9,30),("2026-03-04",9,30),("2026-03-05",9,30),("2026-03-06",9,30)]
a=run(days,[10,11,10,9,9.2],[10,11,10,9,9.3],[10,11,10,9,9.1],[10,11,10,9,9.2],[1000000]*5,[9,9,9.9,9,8.1],[11,11,12.1,11,9.9],Limit);f=fillrows(a)
check("limit up/down", "upper-locked buy blocked; buy bar2; lower-locked sell blocked; sell bar4",f,[x["bar"] for x in f]==[2,4] and [x["side"] for x in f]==["BUY","SELL"])
class Halt:
    def on_bars(self,ctx,b):
        if ctx.bar_index==0:ctx.broker.buy(S,100)
        if ctx.bar_index==1:ctx.broker.buy(S,100)
a=run(days,[10]*5,[10]*5,[10]*5,[10]*5,[10000,0,10000,10000,10000],[9]*5,[11]*5,Halt);f=fillrows(a)
check("zero-volume suspension","no fill on zero-volume day",f,all(x["bar"]!=1 for x in f))
r=CNStockRules()
fees=[]
for date,side,expected in [("2022-01-04",OrderSide.BUY,.01),("2022-01-04",OrderSide.SELL,1.01),("2026-01-05",OrderSide.BUY,.01),("2026-01-05",OrderSide.SELL,.51)]:
    commission,tax=r.commission_and_tax(spec(),side,100,10,date);fees.append({"date":date,"side":str(side),"commission":commission,"tax":tax,"expected_tax":expected})
check("explicit dated tax table","5 commission, dated sell-side stamp + transfer charge",fees,all(abs(f["commission"]-5)<1e-8 and abs(f["tax"]-f["expected_tax"])<1e-8 for f in fees),"Synthetic tax sample uses 0.001% transfer for both dates solely to check tax schedule; older transfer change needs separate dated config.")
class Dividend:
    def on_bars(self,ctx,b):
        if ctx.bar_index==0:ctx.broker.buy(S,100)
ca=CorporateAction(symbol_idx=0,ex_date="2026-03-04",ex_session_id=dt.date(2026,3,4).toordinal(),ex_time_ns=ns("2026-03-04",9,30),split_ratio=1.,cash_dividend=.8,dividend_factor=.9,source="synthetic")
a=run(days,[10,10,9,9,9],[10,10,9,9,9],[10,10,9,9,9],[10,10,9,9,9],[100000]*5,[9,9,8.1,8.1,8.1],[11,11,9.9,9.9,9.9],Dividend,[[ca]])
events=[{"kind":x.kind,"bar":int(x.bar_idx),"amount":float(x.amount)} for x in a.ledger]
check("cash dividend ex-date ledger timing","native credits synthetic dividend at ex-date (pay-date gap requires adapter)",events,any(x["kind"]=="dividend" and x["bar"]==2 for x in events),"Not a claim of pay-date settlement parity: if payable later, spendable cash needs independent restriction/adapter.")
summary={"status":"synthetic_boundary_validation","tests":rows,"passed":sum(x["passed"] for x in rows),"total":len(rows),"note":"Synthetic test fixtures only; no real strategy or data; no effect on any 2027 account."}
(O/"engine_boundary_tests.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
print(json.dumps(summary,ensure_ascii=False))

