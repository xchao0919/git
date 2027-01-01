
"""Replay archived V4 realized order intent through Talyx native Rust only.
Reads immutable cache and archived curves; never selects stocks or changes paper accounts.
"""
import argparse,csv,json,sqlite3,datetime as dt,sys,time,math
from collections import Counter,defaultdict
from decimal import Decimal,ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
B=Path(__file__).resolve().parents[2];T=Path(__import__('os').environ['TALYX_TERMINAL_ROOT']).expanduser().resolve()
ROOT=B/"history_2008/retrain_v4/replays";O=Path(__file__).resolve().parent
sys.path.insert(0,str(T))
from modules.quant.native.strategy_engine.market_data import build_market_data
from modules.quant.native.strategy_engine.types import EngineConfig,InstrumentSpec,CorporateAction,OrderSide
from modules.quant.native.strategy_engine.clock import ClockEngine
from modules.quant.native.strategy_engine.rules import CNStockRules
YEARS=[2012,2015,2018,2020,2022,2024,2025,2026]
TAX=(("1900-01-01","2022-04-28",.00052,.00152,None),
     ("2022-04-29","2023-08-27",.00051,.00151,None),
     ("2023-08-28",None,.00051,.00101,None))
TZ=ZoneInfo("Asia/Shanghai")
def ns(d,h,m):return int(dt.datetime.combine(dt.date.fromisoformat(d),dt.time(h,m),TZ).timestamp()*1e9)
def cent(x):return float(Decimal(str(x)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP))
def num(x):return float(x or 0)
def spec(s):
    # Equivalent replay cost: 5bp slippage allowance + transfer fee + dated stamp duty.
    # The native's tax bucket includes non-tax costs solely for conformance.
    return InstrumentSpec(symbol=s,instrument_id=s,market="CN",asset_class="equity",currency="CNY",timezone="Asia/Shanghai",min_qty=100.,qty_step=100.,odd_lot_sell_only=True,odd_lot_sell_all=True,sell_after_trading_days=1,commission_rate=.0003,commission_min=5.,stamp_duty_enabled=True,tax_schedule=TAX,tax_currency="CNY",slippage_bps=0.,half_spread_bps=0,impact_coeff=0)
def fee_validation():
    out=[]
    for date,buy,sell in [("2012-01-01",.52,1.52),("2022-04-28",.52,1.52),("2022-04-29",.51,1.51),("2023-08-27",.51,1.51),("2023-08-28",.51,1.01),("2026-01-01",.51,1.01)]:
        for side,amount in [(OrderSide.BUY,buy),(OrderSide.SELL,sell)]:
            x=CNStockRules().commission_and_tax(spec("SH600000"),side,100,10,date)
            assert math.isclose(x[0],5.) and math.isclose(x[1],amount),(date,side,x,amount)
            out.append(dict(date=date,side=str(side),commission=x[0],equivalent_surcharge=x[1]))
    return out
def replay(year,cache,cal,capital=10000):
    prefix=f"{year}_net10_base_{capital}_combined"
    ledger=list(csv.DictReader((ROOT/(prefix+"_ledger.csv")).open(encoding="utf8")))
    old=json.loads((ROOT/(prefix+"_result.json")).read_text(encoding="utf8"))
    assert old["complete"],"incomplete original replay"
    baseline=old["curve"];orders=[r for r in ledger if r["side"] in ("BUY","SELL")]
    active=sorted({r["symbol"] for r in orders})
    # Native market data needs a real instrument even for archived cash-only groups.
    syms=active or [cache.execute("SELECT symbol FROM cache WHERE year=? ORDER BY symbol LIMIT 1",(year,)).fetchone()[0]]
    idx={s:i for i,s in enumerate(syms)}
    days=[d for d in cal if f"{year-1}-12-01"<=d<f"{year}-01-01"]+[x[0] for x in baseline[1:]]
    di={d:i for i,d in enumerate(days)};start=len(days)-len(baseline)+1
    assert start>0 and len(di)==len(days)
    open_ns=np.array([ns(d,9,30) for d in days],np.int64);close_ns=np.array([ns(d,15,0) for d in days],np.int64)
    n,m=len(days),len(syms);a={k:np.full((n,m),np.nan) for k in ("open","high","low","close","volume","upper","lower")};a["volume"][:]=0
    ca=[[] for _ in syms];event_audit=[];issues=[]
    by_symbol=defaultdict(list)
    for x in ledger:by_symbol[x["symbol"]].append(x)
    def recorded_hold(symbol,before):
        # valid for cash-only actions; any stock distributions are flagged independently.
        return sum((int(r["shares"])*(1 if r["side"]=="BUY" else -1)) for r in by_symbol[symbol] if r["side"] in ("BUY","SELL") and r["date"]<before)
    for s,j in idx.items():
        row=cache.execute("SELECT bars,dividends FROM cache WHERE symbol=? AND year=?",(s,year)).fetchone()
        if row is None: raise RuntimeError(f"missing cache {s} {year}")
        raw,div=map(json.loads,row);prev=None
        ex=defaultdict(list)
        for x in div:
            if x.get("dividOperateDate") in di:ex[x["dividOperateDate"]].append(x)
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
            for q in ex.get(d,[]):
                gross=num(q.get("dividCashPsBeforeTax"));shares=num(q.get("dividStocksPs"))+num(q.get("dividReserveToStockPs"))
                reg=q.get("dividRegistDate");pay=q.get("dividPayDate");listing=q.get("dividStockMarketDate")
                if s in active and recorded_hold(s,d)>0:
                    event_audit.append(dict(symbol=s,ex=d,registration=reg,payment=pay,stock_listing=listing,cash_per_share=.8*gross,stock_per_share=shares,prior_recorded_position=recorded_hold(s,d)))
                    if gross and pay!=d:issues.append(f"{s} {d}: native ex-date cash differs from archived pay date {pay}")
                    if shares and listing!=d:issues.append(f"{s} {d}: native ex-date share credit differs from archived list date {listing}")
                    if shares:issues.append(f"{s} {d}: stock dividend/bonus settlement needs entitlement and lot-rounding fixture")
                    if reg and recorded_hold(s,(dt.date.fromisoformat(reg)+dt.timedelta(days=1)).isoformat())!=recorded_hold(s,d):
                        issues.append(f"{s} {d}: registration and prior-close positions differ")
                ca[j].append(CorporateAction(symbol_idx=j,ex_date=d,ex_session_id=dt.date.fromisoformat(d).toordinal(),ex_time_ns=int(open_ns[i]),split_ratio=1+shares,cash_dividend=.8*gross,dividend_factor=(ref*(1+shares)/prev if prev else 1.),source="BaoStock cash/split record"))
            prev=cl
        # Record ex dates omitted by a halted/missing raw bar, not silently discard a held event.
        for d,events in ex.items():
            if recorded_hold(s,d)>0 and not np.isfinite(a["open"][di[d],j]):
                issues.append(f"{s} {d}: held ex-date corporate action on missing/non-tradable bar")
    for x in ledger:
        if x["side"] not in ("BUY","SELL","DIVIDEND"):
            issues.append(f"{x['date']} {x['symbol']}: unsupported archive event {x['side']}")
    by_submit=defaultdict(list)
    for r in orders:by_submit[di[r["date"]]-1].append(r)
    class MatchArchived:
        def on_bars(self,ctx,bars):
            # All prior intents targeted this session open. Cancel any unfilled remainder
            # here at intended-session close before issuing subsequent archived intents.
            # Never roll a missed historical fill, and do not synthesize risk-exit reissue.
            ctx.broker.cancel_all(reason="archived_intent_expired")
            for r in by_submit.get(int(ctx.bar_index),[]):
                ctx.broker.market(r["symbol"],r["side"].lower(),float(r["shares"]),tag="archived_conformance")
     # Previous December session is included to submit the first trading-day intent; no earlier orders exist.
    md=build_market_data(specs=[spec(s) for s in syms],open_times_ns=open_ns,close_times_ns=close_ns,raw_open=a["open"],raw_high=a["high"],raw_low=a["low"],raw_close=a["close"],raw_volume=a["volume"],lower_limit=a["lower"],upper_limit=a["upper"],corporate_actions=ca)
    t=time.perf_counter()
    res=ClockEngine(md,MatchArchived(),EngineConfig(initial_capital=capital,currency="CNY",shorting="off",fill_mode="nextOpen",max_position=1.,trade_from_bar=start-1,exit_at_end=False)).run()
    rust_sec=time.perf_counter()-t
    expected=[];actual=[];fa=[];invalid_fill_bars=[]
    for r in orders:expected.append((r["date"],r["symbol"],r["side"],int(r["shares"]),round(float(r["price"]),2)))
    for f in res.fills:
        side="BUY" if f.side==OrderSide.BUY else "SELL"
        key=(days[int(f.bar_idx)],f.symbol,side,int(f.qty),round(float(f.price),2))
        if not np.isfinite(a["open"][int(f.bar_idx),idx[f.symbol]]) or a["volume"][int(f.bar_idx),idx[f.symbol]]<=0:
            invalid_fill_bars.append(key)
        actual.append(key);fa.append(dict(date=key[0],symbol=key[1],side=side,qty=key[3],price=float(f.price),equivalent_cost=float(f.fee+f.tax)))
    missing=list((Counter(expected)-Counter(actual)).elements());extra=list((Counter(actual)-Counter(expected)).elements())
    curve=np.asarray(res.equity_curve,dtype=float)
    assert len(curve)==len(days)
    rust_curve=[[baseline[0][0],float(capital)]]+[[d,float(x)] for d,x in zip(days[start:],curve[start:])]
    assert [x[0] for x in baseline]==[x[0] for x in rust_curve]
    diff=[round(y[1]-x[1],8) for x,y in zip(baseline,rust_curve)]
    maxdelta=max(map(abs,diff))
    fee_actual=sum(x["equivalent_cost"] for x in fa)
    fee_delta=fee_actual-old["fees"]
    # Per-fill exact fee rounding at cents; native stores unrounded. Check individual costs by multiset.
    exfee=Counter((*k,cent(float(r["amount_or_fee"]))) for k,r in zip(expected,orders))
    acfee=Counter((*k,cent(f["equivalent_cost"])) for k,f in zip(actual,fa))
    fee_mismatch=list((exfee-acfee).elements())
    if missing or extra:issues.append("native historical realized fill sequence mismatch (intent may have deferred; no shifted fill accepted)")
    if invalid_fill_bars:issues.append("native fill on non-tradable or zero-volume bar")
    if fee_mismatch and not (missing or extra):issues.append("rounded per-fill equivalent costs differ")
    if not all(math.isfinite(x[1]) for x in rust_curve):issues.append("non-finite native equity")
    if maxdelta>.5:issues.append("NAV mismatch exceeds CNY 0.50 tolerable accumulated cent rounding")
    status="incompatible" if issues else ("cash_only" if not orders else "passed")
    dd=np.asarray([x[1] for x in rust_curve]);dd=float(np.min(dd/np.maximum.accumulate(dd)-1)*100)
    return dict(year=year,status=status,reason="; ".join(issues),symbols=len(active),market_data_symbols=len(syms),expected_fills=len(expected),native_fills=len(actual),
        missing_fills=missing,extra_fills=extra,invalid_fill_bars=invalid_fill_bars,sequence_order_matches=expected==actual,fee_mismatch=fee_mismatch,
        original_final=old["equity"],rust_final=float(res.final_equity),final_delta=float(res.final_equity)-old["equity"],max_daily_equity_delta=maxdelta,
        first_material_nav_mismatch=next((dict(date=baseline[i][0],delta=d) for i,d in enumerate(diff) if abs(d)>.5),None),
        original_fees=old["fees"],native_equivalent_cost=fee_actual,fee_delta=fee_delta,original_drawdown_pct=old["drawdown_pct"],rust_drawdown_pct=dd,
        original_corporate_actions=old["corporate_actions"],held_cash_and_stock_action_audit=event_audit,original_ledger_event_types=dict(Counter(x["side"] for x in ledger)),
        native_engine_seconds=rust_sec,native_warnings=res.warnings,original_curve=baseline,rust_curve=rust_curve,rust_fills=fa)
def main():
    p=argparse.ArgumentParser();p.add_argument("--years",nargs="+",type=int,default=YEARS);args=p.parse_args()
    tests=fee_validation();cal=(B/"market/historical_qlib/calendars/day.txt").read_text().splitlines()
    rows=[]
    with sqlite3.connect((ROOT/"verified_source.sqlite").resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as cache:
        for year in args.years:
            try:r=replay(year,cache,cal)
            except Exception as e:r=dict(year=year,status="error",reason=f"{type(e).__name__}: {e}")
            rows.append(r)
            print(json.dumps({k:v for k,v in r.items() if k in ["year","status","reason","expected_fills","native_fills","original_final","rust_final","max_daily_equity_delta","first_material_nav_mismatch","fee_delta","sequence_order_matches"]},ensure_ascii=False),flush=True)
    result=dict(method="Archived V4 net10_base combined 10000 virtual realized orders through Talyx Rust clock; exact fills and daily NAV compared against original V4 ledger and curve. No strategy-signal or live-account changes.",fee_boundaries=tests,groups=rows,limitations=["Cash-only years test only absence of fills and cash NAV, not execution.","Historical execution prices are reconstructed daily bars, not actual queueing. Cancel any remaining archived intent at intended-session close; never roll a missed fill.","Native applies corporate actions on ex-date; entitlement, rights, listing and payment dates separately audited; incompatibility rather than forced matches.","Native unrounded costs vs archived per-order cent rounding; no speed comparison against original strategy runtime."],counts=dict(Counter(x["status"] for x in rows)))
    out=O/"rust_multiyear_report.json"; out.with_suffix(".tmp").write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf8");out.with_suffix(".tmp").replace(out)
    fields=["year","status","reason","symbols","expected_fills","native_fills","sequence_order_matches","original_final","rust_final","final_delta","max_daily_equity_delta","original_fees","native_equivalent_cost","fee_delta","original_corporate_actions","native_engine_seconds"]
    with (O/"rust_multiyear_summary.csv").open("w",encoding="utf-8-sig",newline="") as f:
         w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");w.writeheader();w.writerows(rows)
if __name__=="__main__":main()

