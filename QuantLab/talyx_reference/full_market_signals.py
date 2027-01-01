
"""Talyx native momentum preset produces its own full-mainboard candidate decisions;
capture intended target weights, no order or actual portfolio mutation during signal generation.
Execution verification is a separate stage on the algorithm-selected codes.
"""
import sys,os,json,sqlite3,datetime as dt,math,time,re
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
TALYX=Path(__import__('os').environ['TALYX_TERMINAL_ROOT']).expanduser().resolve();BASE=Path(__file__).resolve().parents[1];OUT=BASE/"talyx_reference"
sys.path.insert(0,str(TALYX))
from modules.quant.native.strategy_presets import PRESETS
from modules.quant.native.strategy_engine.loader import instantiate_strategy_from_source
from modules.quant.native.strategy_engine.market_data import build_market_data
from modules.quant.native.strategy_engine.types import EngineConfig,InstrumentSpec
from modules.quant.native.strategy_engine.clock import ClockEngine
from modules.quant.native.strategy_engine.native_bridge import load_rust_engine
MAIN=re.compile(r"^(SH60[0135]|SZ00[0123])\d{3}$")
H=BASE/"market/historical_qlib";TZ=ZoneInfo("Asia/Shanghai")
calendar=(H/"calendars/day.txt").read_text().splitlines();start=calendar.index("2025-09-01");days=[d for d in calendar[start:] if d<="2026-12-31"]
with sqlite3.connect((BASE/"market/daily_increment.sqlite").resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as c:
    verified=c.execute("SELECT expected,stored FROM verified_day WHERE tradedate='2026-12-31'").fetchone()
    assert verified and verified[0]==verified[1] and verified[1]>4000
    incr={r[0].upper():r[1:] for r in c.execute("SELECT symbol,adjclose,close,volume FROM daily WHERE tradedate='2026-12-31'")}
if days[-1]<"2026-12-31":days.append("2026-12-31")
ranges={}
for ln in (H/"instruments/all.txt").read_text().splitlines():
    s,begin,end=ln.split()
    if MAIN.fullmatch(s) and begin<="2026-12-31" and end>="2025-09-01":ranges.setdefault(s,[]).append((begin,end))
symbols=sorted(ranges)
# Include newly listed 2026-12-31 only if archive includes them; one observation cannot satisfy 20-day warmup.
print("Universe all historical mainboard symbols in window:",len(symbols),flush=True)
n,m=len(days),len(symbols)
px=np.full((n,m),np.nan,dtype=np.float64);vol=np.zeros((n,m),dtype=np.float64)
def take(s,field):
    p=H/"features"/s.lower()/(field+".day.bin")
    if not p.exists():return np.full(n,np.nan)
    f=np.fromfile(p,dtype="<f4")
    z=np.full(n,np.nan);offset=int(f[0]);a=max(start,offset);b=min(start+len(days)-(1 if days[-1]>calendar[-1] else 0),offset+len(f)-1)
    if b>a:z[a-start:b-start]=f[1+a-offset:1+b-offset]
    return z
for k,s in enumerate(symbols):
    adj=take(s,"adjclose");factor=take(s,"factor");v=take(s,"volume")
    valid=np.array([any(a<=d<=b for a,b in ranges[s]) for d in days])
    rawv=v*factor
    if s in incr and days[-1]=="2026-12-31":
        a,r,vv=incr[s]
        if a and r and vv and min(a,r,vv)>0 and any(a0<=days[-1]<=b0 or b0==calendar[-1] for a0,b0 in ranges[s]):
            adj[-1]=a;rawv[-1]=vv;valid[-1]=True
    usable=valid&np.isfinite(adj)&(adj>0)&np.isfinite(rawv)&(rawv>0)
    px[usable,k]=adj[usable];vol[usable,k]=rawv[usable]
print("Symbol/day cells valid:",int(np.isfinite(px).sum()),"calendar",days[0],days[-1],flush=True)
# Causal adjusted series only for signals. No actual order execution; synthetic OHLC=close explicitly unused for momentum.
def ns(d,h,m):return int(dt.datetime.combine(dt.date.fromisoformat(d),dt.time(h,m),TZ).timestamp()*1e9)
opens=np.array([ns(d,9,30) for d in days],np.int64);closes=np.array([ns(d,15,0) for d in days],np.int64)
ids=["CN:"+s[2:]+"."+s[:2] for s in symbols]
specs=[InstrumentSpec(symbol=s,instrument_id=s,market="CN",asset_class="equity",currency="CNY",timezone="Asia/Shanghai",min_qty=100,qty_step=100,sell_after_trading_days=1) for s in ids]
md=build_market_data(specs=specs,open_times_ns=opens,close_times_ns=closes,raw_open=px,raw_high=px,raw_low=px,raw_close=px,raw_volume=vol)
params={} # exact official preset defaults: 20 bars, 5 names, every 5 bars, 95% total
preset=instantiate_strategy_from_source(PRESETS["strategy_momentum"]["source"],params)
captures=[]
class BrokerCapture:
    def __init__(self,ctx):self.ctx=ctx
    def rebalance_weights(self,targets,**kwargs):
        i=int(self.ctx.bar_index)
        if days[i]>="2026-01-01":
            targets={s:float(v) for s,v in targets.items() if v>0}
            captures.append({"date":days[i],"next_session":days[i+1] if i+1<len(days) else None,"weights":targets})
class ContextProxy:
    def __init__(self,ctx):self.ctx=ctx;self.broker=BrokerCapture(ctx)
    def __getattr__(self,k):return getattr(self.ctx,k)
class Capture:
    def on_start(self,ctx):preset.on_start(ctx)
    def on_bars(self,ctx,bars):preset.on_bars(ContextProxy(ctx),bars)
a=time.perf_counter();result=ClockEngine(md,Capture(),EngineConfig(initial_capital=10000,currency="CNY",shorting="off",fill_mode="nextOpen")).run();elapsed=time.perf_counter()-a
assert len(result.fills)==0 and not result.bankrupt
assert len(captures)>35 and all(len(x["weights"])<=5 for x in captures)
touched=sorted({s for x in captures for s in x["weights"]})
print("Talyx official preset decisions",len(captures),"algorithm-selected distinct stocks",len(touched),"seconds",round(elapsed,2),flush=True)
out={"status":"signals_only","engine":"Talyx native Rust and actual unmodified momentum preset, captured order intents","preset":"strategy_momentum","params":"official defaults","warmup_start":days[0],"from":"2026-01-01","to":"2026-12-31","universe_size":len(symbols),"universe_rule":"all historical SH/SZ mainboard symbols with listing coverage, no current survivor list or manual stock basket; same execution domain as QuantLab","calendar_days":len(days),"valid_cells":int(np.isfinite(px).sum()),"seconds":elapsed,"signals":captures,"selected":touched,"note":"Adjusted daily closes used only for ranking, OHLC not executable. Separate raw execution data audit required; no returns inferred here."}
p=OUT/"full_market_signals.json";tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8");tmp.replace(p)

