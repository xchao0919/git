"""QuantLab archived trade-sequence conformance test: identical archived intent quantities,
raw BaoStock prices, same fee assumptions, Python ledger arithmetic vs Talyx native Rust.
Not a fresh strategy test or a change to live paper accounts.
"""
import csv,json,sqlite3,datetime as dt,sys,time,math
from decimal import Decimal,ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
B=Path(__file__).resolve().parents[1];T=Path(__import__('os').environ['TALYX_TERMINAL_ROOT']).expanduser().resolve();O=B/"talyx_reference";sys.path.insert(0,str(T))
from modules.quant.native.strategy_engine.market_data import build_market_data
from modules.quant.native.strategy_engine.types import EngineConfig,InstrumentSpec,CorporateAction,OrderSide
from modules.quant.native.strategy_engine.clock import ClockEngine
from modules.quant.native.strategy_engine.rules import CNStockRules
ROOT=B/"history_2008/retrain_v4/replays";prefix="2026_net10_base_10000_combined"
ledger=list(csv.DictReader((ROOT/(prefix+"_ledger.csv")).open(encoding="utf8")))
old=json.loads((ROOT/(prefix+"_result.json")).read_text(encoding="utf8"))
orders=[r for r in ledger if r["side"] in ("BUY","SELL")]
syms=sorted({r["symbol"] for r in orders});idx={s:i for i,s in enumerate(syms)}
days=[d for d in (B/"market/historical_qlib/calendars/day.txt").read_text().splitlines() if "2025-12-01"<=d<="2026-12-31"]
if days[-1]!="2026-12-31":days+=["2026-12-31"]
di={d:i for i,d in enumerate(days)};start=next(i for i,d in enumerate(days) if d>="2026-01-01")
tz=ZoneInfo("Asia/Shanghai")
def ns(d,h,m):return int(dt.datetime.combine(dt.date.fromisoformat(d),dt.time(h,m),tz).timestamp()*1e9)
def cent(x):return float(Decimal(str(x)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP))
def num(x):return float(x or 0)
open_ns=np.array([ns(d,9,30) for d in days],np.int64);close_ns=np.array([ns(d,15,0) for d in days],np.int64)
n,m=len(days),len(syms);a={k:np.full((n,m),np.nan) for k in ("open","high","low","close","volume","upper","lower")};a["volume"][:]=0
ca=[[] for _ in syms]
with sqlite3.connect((ROOT/"verified_source.sqlite").resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as c:
    for s,j in idx.items():
        raw,div=map(json.loads,c.execute("SELECT bars,dividends FROM cache WHERE symbol=? AND year=2026",(s,)).fetchone());prev=None
        ex={x["dividOperateDate"]:x for x in div if x.get("dividOperateDate") in di}
        for x in raw:
            d=x["date"]
            if d not in di:continue
            i=di[d]
            try:op,hi,lo,cl,ref,v=map(num,[x["open"],x["high"],x["low"],x["close"],x["preclose"],x["volume"]])
            except ValueError:continue
            if cl>0:a["close"][i,j]=cl
            if x["tradestatus"]!="1" or min(op,hi,lo,cl,ref,v)<=0:continue
            for k,val in [("open",op),("high",hi),("low",lo),("volume",v)]:a[k][i,j]=val
            lim=.05 if x["isST"]=="1" and d<"2026-07-06" else .10
            a["upper"][i,j]=cent(ref*(1+lim));a["lower"][i,j]=cent(ref*(1-lim))
            if d in ex:
                q=ex[d];gross=num(q.get("dividCashPsBeforeTax"));shares=num(q.get("dividStocksPs"))+num(q.get("dividReserveToStockPs"))
                ca[j].append(CorporateAction(symbol_idx=j,ex_date=d,ex_session_id=dt.date.fromisoformat(d).toordinal(),ex_time_ns=int(open_ns[i]),split_ratio=1+shares,cash_dividend=.8*gross,dividend_factor=(ref*(1+shares)/prev if prev else 1.),source="BaoStock cash/split record"))
            prev=cl
# Native price stays raw. Model QuantLab's 5bp slippage allowance, custody/transfer
# and stamp duty as equivalent cash surcharge, not statutory tax reporting.
specs=[InstrumentSpec(symbol=s,instrument_id=s,market="CN",asset_class="equity",currency="CNY",timezone="Asia/Shanghai",min_qty=100.,qty_step=100.,odd_lot_sell_only=True,odd_lot_sell_all=True,sell_after_trading_days=1,commission_rate=.0003,commission_min=5.,stamp_duty_enabled=True,tax_schedule=(("2023-08-28",None,.00051,.00101,None),),tax_currency="CNY",slippage_bps=0.,half_spread_bps=0,impact_coeff=0) for s in syms]
assert CNStockRules().commission_and_tax(specs[0],OrderSide.SELL,100,10,"2026-02-02")== (5.,1.01)
by_submit={}
for r in orders:
    i=di[r["date"]]-1;assert i>=0
    by_submit.setdefault(i,[]).append(r)
class MatchArchived:
    def on_bars(self,ctx,bars):
        for r in by_submit.get(int(ctx.bar_index),[]):
            ctx.broker.market(r["symbol"],r["side"].lower(),float(r["shares"]),tag="archived_conformance")
# Compare independent replay of exact previously recorded cash/qty with real closing marks.
py_start=time.perf_counter();cash=10000.;held={};python_curve=[["2026-01-01",cash]]
ld={}
for x in ledger:ld.setdefault(x["date"],[]).append(x)
for i,d in enumerate(days[start:],start):
    for x in ld.get(d,[]):
        s=x["symbol"];q=int(x["shares"]);p=float(x["price"]);fee=float(x["amount_or_fee"])
        if x["side"]=="BUY":cash=cent(cash-p*q-fee);held[s]=held.get(s,0)+q
        elif x["side"]=="SELL":cash=cent(cash+p*q-fee);held[s]-=q
        elif x["side"]=="DIVIDEND":cash=cent(cash+fee)
        else:raise RuntimeError("unhandled original ledger event")
        if not held.get(s,0):held.pop(s,None)
    assert cash>=0 and all(q>0 for q in held.values())
    mark=sum(a["close"][i,idx[s]]*q for s,q in held.items());assert math.isfinite(mark)
    python_curve.append([d,cent(cash+mark)])
py_sec=time.perf_counter()-py_start
md=build_market_data(specs=specs,open_times_ns=open_ns,close_times_ns=close_ns,raw_open=a["open"],raw_high=a["high"],raw_low=a["low"],raw_close=a["close"],raw_volume=a["volume"],lower_limit=a["lower"],upper_limit=a["upper"],corporate_actions=ca)
t=time.perf_counter();res=ClockEngine(md,MatchArchived(),EngineConfig(initial_capital=10000,currency="CNY",shorting="off",fill_mode="nextOpen",max_position=1.,trade_from_bar=start,exit_at_end=False)).run();rust_sec=time.perf_counter()-t
actual=[];for_audit=[]
for f in res.fills:
    side="BUY" if f.side==OrderSide.BUY else "SELL";actual.append((days[int(f.bar_idx)],f.symbol,side,int(f.qty),round(float(f.price),2)))
    for_audit.append({"date":days[int(f.bar_idx)],"symbol":f.symbol,"side":side,"qty":int(f.qty),"price":float(f.price),"equivalent_cost":float(f.fee+f.tax)})
expected=[(r["date"],r["symbol"],r["side"],int(r["shares"]),round(float(r["price"]),2)) for r in orders]
from collections import Counter
missing=list((Counter(expected)-Counter(actual)).elements());extra=list((Counter(actual)-Counter(expected)).elements())
curve=np.asarray(res.equity_curve,dtype=float)
assert len(curve)==len(days)
rust_curve=[["2026-01-01",10000.]]+[[d,float(x)] for d,x in zip(days[start:],curve[start:])]
mx=max(abs(x[1]-y[1]) for x,y in zip(python_curve,rust_curve));py_final=python_curve[-1][1];rust_final=float(res.final_equity)
# Native drawdown uses exact marks, Python official curve cents.
r=np.asarray([x[1] for x in rust_curve]);dd=float(np.min(r/np.maximum.accumulate(r)-1)*100)
presult={"status":"passed" if not missing and not extra and mx<=.5 and abs(py_final-old["equity"])<=.01 else "diagnostic_mismatch","method":"archived realized trade quantities submitted to native engine at previous close for conformance only, not new alpha or genuine predictive test","year":2026,"symbols":len(syms),"python_original_final":old["equity"],"python_arithmetic_final":py_final,"rust_final":rust_final,"final_delta":rust_final-py_final,"max_daily_equity_delta":mx,"python_original_fees":old["fees"],"rust_equivalent_cost":sum(x["equivalent_cost"] for x in for_audit),"native_fills":len(actual),"expected_fills":len(expected),"missing_fills":missing,"extra_fills":extra,"rust_drawdown_pct":dd,"python_drawdown_pct":old["drawdown_pct"],"python_arithmetic_seconds":py_sec,"rust_engine_seconds":rust_sec,"original_python_engine_runtime":"not measured from archived run; arithmetic-only timing not comparable to whole Rust engine","native_warnings":res.warnings,"python_curve":python_curve,"rust_curve":rust_curve,"rust_fills":for_audit,"note":"Same original ledger data, exact raw fills and equivalent cost schedule; native tax field includes slippage and transfer allowance here solely to match the original fee convention. Tiny differences expected from per-order cent rounding, ex-date timing, native portfolio arithmetic. Actual 2027 code untouched."}
p=O/"rust_execution_parity.json";tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps(presult,ensure_ascii=False,indent=2,default=str),encoding="utf8");tmp.replace(p)
print(json.dumps({k:v for k,v in presult.items() if k not in ("python_curve","rust_curve","rust_fills","note","method")},ensure_ascii=False,default=str),flush=True)

