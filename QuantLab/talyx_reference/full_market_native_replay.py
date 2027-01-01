# Actual Talyx native matching replay of targets selected by its official momentum preset.
# No hand-picked symbols, no real account, no strategy parameter optimization.
import sys,json,sqlite3,datetime as dt,re,time,math,csv
from pathlib import Path
from zoneinfo import ZoneInfo
from decimal import Decimal,ROUND_HALF_UP
import numpy as np
BASE=Path(__file__).resolve().parents[1];T=Path(__import__('os').environ['TALYX_TERMINAL_ROOT']).expanduser().resolve();O=BASE/"talyx_reference";sys.path.insert(0,str(T))
from modules.quant.native.strategy_engine.market_data import build_market_data
from modules.quant.native.strategy_engine.types import EngineConfig,InstrumentSpec,CorporateAction,OrderSide
from modules.quant.native.strategy_engine.clock import ClockEngine
from modules.quant.native.strategy_engine.native_bridge import load_rust_engine
TZ=ZoneInfo("Asia/Shanghai")
sigs=json.loads((O/"full_market_signals.json").read_text(encoding="utf8"))
syms=sigs["selected"];sig={x["date"]:x for x in sigs["signals"]};H=BASE/"market/historical_qlib"
days=[d for d in (H/"calendars/day.txt").read_text().splitlines() if "2025-12-01"<=d<="2026-12-31"]
if days[-1]!="2026-12-31":days+=["2026-12-31"]
di={d:i for i,d in enumerate(days)};start=next(i for i,d in enumerate(days) if d>="2026-01-01")
def ns(d,h,m):return int(dt.datetime.combine(dt.date.fromisoformat(d),dt.time(h,m),TZ).timestamp()*1e9)
opens=np.array([ns(d,9,30) for d in days],np.int64);closes=np.array([ns(d,15,0) for d in days],np.int64)
def num(x):return float(x or 0)
def rnd(x):return float(Decimal(str(x)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP))
n,m=len(days),len(syms)
bars={k:np.full((n,m),np.nan) for k in ("open","high","low","close","volume","upper","lower")}
bars["volume"][:]=0
actions=[[] for _ in syms];st=np.full((n,m),-1,np.int8);source_unknown=[];complex_events=[];st_halt=0
idx={s:i for i,s in enumerate(syms)}
with sqlite3.connect((O/"talyx_verified_2026.sqlite").resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as c:
    rows={s:(json.loads(b),json.loads(d)) for s,b,d in c.execute("SELECT symbol,bars,dividends FROM cache")}
assert set(syms)==set(rows)
for s,k in idx.items():
    raw,div=rows[s];ex={x["dividOperateDate"]:x for x in div if x.get("dividOperateDate") in di}
    prev=None;unresolved=False
    for b in raw:
        d=b["date"]
        if d not in di:continue
        i=di[d]
        try:
            p,o,h,l,ref,v=map(num,[b["close"],b["open"],b["high"],b["low"],b["preclose"],b["volume"]])
            st[i,k]=int(b["isST"]) if b["isST"] in ("0","1") else -1
            if p<=0 or o<=0 or h<max(o,p)-.005 or l>min(o,p)+.005 or ref<=0:continue
            bars["close"][i,k]=p
            if b["tradestatus"]!="1" or v<=0:st_halt+=1;continue
            if prev and abs(ref-prev)>.011 and d not in ex:
                source_unknown.append((s,d,prev,ref));unresolved=True
            if d in ex:
                z=ex[d];gross=num(z.get("dividCashPsBeforeTax"));share=num(z.get("dividStocksPs"))+num(z.get("dividReserveToStockPs"))
                expected=(prev-gross)/(1+share) if prev else ref
                if prev and abs(ref-expected)>max(.03,ref*.005):
                    source_unknown.append((s,d,expected,ref));unresolved=True
                if share>0 or (gross>0 and z.get("dividPayDate")!=d):complex_events.append((s,d,share,z.get("dividPayDate"),z.get("dividStockMarketDate")))
                actions[k].append(CorporateAction(symbol_idx=k,ex_date=d,ex_session_id=dt.date.fromisoformat(d).toordinal(),ex_time_ns=int(opens[i]),split_ratio=1+share,cash_dividend=.8*gross,dividend_factor=(ref*(1+share)/prev if prev else 1.),source="BaoStock verified disclosed action"))
            lim=.05 if st[i,k]==1 and d<"2026-07-06" else .10
            lo,up=rnd(ref*(1-lim)),rnd(ref*(1+lim))
            if min(o,h,l,p)<lo-.015 or max(o,h,l,p)>up+.015:unresolved=True;source_unknown.append((s,d,"limit_reference",ref))
            # Preserve quote for valuation; suppress new execution on suspicious or non-normal-status rows.
            bars["open"][i,k]=o;bars["high"][i,k]=h;bars["low"][i,k]=l
            bars["lower"][i,k]=lo;bars["upper"][i,k]=up
            bars["volume"][i,k]=0 if unresolved or st[i,k]!=0 else v
            prev=p
        except (ValueError,TypeError,KeyError):continue
specs=[InstrumentSpec(symbol=s,instrument_id=s,market="CN",asset_class="equity",currency="CNY",timezone="Asia/Shanghai",min_qty=100.,qty_step=100.,odd_lot_sell_only=True,odd_lot_sell_all=True,sell_after_trading_days=1,commission_rate=.0003,commission_min=5.,stamp_duty_enabled=True,tax_schedule=(("2023-08-28",None,.00001,.00051,None),),tax_currency="CNY",slippage_bps=5.,half_spread_bps=0,impact_coeff=0,leverage=1.) for s in syms]
# Prior risk announcements are public and applied as identical no-new-buy safeguards;
# disallowed targets are retained as cash; no replacements are hand-selected.
with sqlite3.connect((BASE/"history_2008/public_events.sqlite").resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as c:
    news={}
    for code,day in c.execute("SELECT DISTINCT a.code,a.available FROM announcements a JOIN event_tags t ON a.id=t.id WHERE a.available >= '2025-10-01' AND a.available <= '2026-12-31' AND t.kind IN ('risk','delist')"):
        news.setdefault(code,[]).append(day)
blocked=[]
class Replay:
    def on_bars(self,ctx,b):
        i=int(ctx.bar_index);d=days[i]
        if d not in sig or i+1>=len(days):return
        intent=sig[d]["weights"];targets={}
        for s,w in intent.items():
            k=idx[s];risk=any(str(dt.date.fromisoformat(d)-dt.timedelta(days=90))<=x<=d for x in news.get(s[3:9],[]))
            if s not in b or bars["volume"][i,k]<=0 or risk or st[i,k]!=0:
                blocked.append([d,s,"risk_or_unverified_prior_bar"]);continue
            targets[s]=w
        # No substitute selection. Close only prior positions excluded by official rankings/guard.
        for s in syms:
            if ctx.portfolio.position_qty(s)>0 and s not in targets:targets[s]=0.
        if targets:ctx.broker.rebalance_weights(targets,tag="talyx_momentum_captured")
md=build_market_data(specs=specs,open_times_ns=opens,close_times_ns=closes,raw_open=bars["open"],raw_high=bars["high"],raw_low=bars["low"],raw_close=bars["close"],raw_volume=bars["volume"],lower_limit=bars["lower"],upper_limit=bars["upper"],corporate_actions=actions)
t=time.perf_counter()
res=ClockEngine(md,Replay(),EngineConfig(initial_capital=10000,currency="CNY",shorting="off",max_position=1.,fill_mode="nextOpen",trade_from_bar=start,exit_at_end=False)).run()
elapsed=time.perf_counter()-t
curve=np.asarray(res.equity_curve,dtype=float);print("Equity curve len",len(curve),"days",len(days),"final",res.final_equity,"fills",len(res.fills),"warnings",len(res.warnings),flush=True)
if len(curve)!=len(days):raise ValueError("curve timeline mismatch")
fills=[];held={};unverified_fills=[];violations=[]
for f in res.fills:
    k=idx[f.symbol];i=int(f.bar_idx);side="BUY" if f.side==OrderSide.BUY else "SELL";d=days[i];qty=float(f.qty)
    if side=="BUY":
        old=held.get(f.symbol,[0,None]);held[f.symbol]=[old[0]+qty,d]
    elif f.symbol in held:
        if held[f.symbol][1]==d:violations.append((f.symbol,d,"same-day sale"))
        held[f.symbol][0]-=qty
    if bars["volume"][i,k]<=0 or not np.isfinite(bars["open"][i,k]):unverified_fills.append((f.symbol,d,side))
    fills.append({"date":d,"symbol":f.symbol,"side":side,"qty":qty,"price":float(f.price),"base_price":float(f.base_price),"fee":float(f.fee),"tax":float(f.tax),"friction":float(abs(f.price-f.base_price)*qty)})
if violations or unverified_fills:print("WARNING execution audit",violations[:3],unverified_fills[:3],flush=True)
# NAV only from the 2026 period; pre-trade warmup excluded.
eq=np.concatenate(([10000.],curve[start:]));dd=float(np.min(eq/np.maximum.accumulate(eq)-1)*100)
fees=float(sum(f["fee"]+f["tax"]+f["friction"] for f in fills))
def simple(o):
 if isinstance(o,np.generic):return o.item()
 if isinstance(o,np.ndarray):return o.tolist()
 return str(o)
holding_unknown=[]
if res.holdings_daily is not None:
 h=np.asarray(res.holdings_daily)
 print("Holdings daily shape",h.shape,"daily session ids len",len(res.daily_session_ids) if res.daily_session_ids is not None else None,flush=True)
 # date-keyed checks where output timeline maps exactly
 if res.daily_session_ids is not None and len(res.daily_session_ids)==len(h):
  dmap={str(dt.date.fromordinal(int(d))):j for j,d in enumerate(res.daily_session_ids) if 700000<int(d)<900000}
  for s,d,*rest in source_unknown:
   k=idx[s];j=dmap.get(d)
   if j is not None and abs(h[j,k])>0:holding_unknown.append([s,d,"unexplained reference while held"])
out={"status":"diagnostic","strategy":"Talyx official Cross-Sectional Momentum, default signals captured on all mainboard; native execution via fixed intent replay","universe":sigs["universe_size"],"rank_decisions":len(sigs["signals"]),"selected_count":len(syms),"verified_sources":len(rows),"final_equity":float(res.final_equity),"return_pct":100*(float(res.final_equity)/10000-1),"drawdown_pct":dd,"fills":len(fills),"estimated_total_costs":fees,"engine_seconds":elapsed,"unverified_fills":unverified_fills,"t1_violations":violations,"source_unknown":source_unknown,"holding_unknown":holding_unknown,"complex_events":complex_events,"risk_blocks":blocked,"native_warnings":res.warnings,"native_costs":res.costs,"curve":[["2026-01-01",10000.]]+[[d,float(x)] for d,x in zip(days[start:],curve[start:])],"ledger":fills,"note":"Not a fresh out-of-sample year; price-limit approximation from actual preclose/ST, suspended and uncertain symbols blocked, conservative 20% dividend tax scenario, native actions credit at ex-date and split there, no full queue simulation. 12-stock preliminary input explicitly not used."}
p=O/"full_market_native_replay.json";tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps(out,ensure_ascii=False,indent=2,default=simple),encoding="utf8");tmp.replace(p)
print(json.dumps({k:out[k] for k in ("final_equity","return_pct","drawdown_pct","fills","estimated_total_costs","engine_seconds","unverified_fills","t1_violations","holding_unknown")},default=simple),flush=True)

