"""Harden ATR validity, rerun once using isolated cached source, compare all results."""
from pathlib import Path
import math, json, shutil, hashlib
import volatility_replay as v
import pandas as pd

P=v.HERE
class Fake:
    atr=v.Data.atr
    def __init__(self,bars,prior=None):
        self.atr_cache={}
        self.bars=bars
        self.prior=prior or {}
    def get(self,s,y):return (self.bars if y==2026 else self.prior),[]

def close(a,b):assert a is not None and abs(a-b)<1e-12,(a,b)
dates=list(pd.date_range('2026-01-02',periods=20))
def bar(**kwargs):
    return dict(high=10.5,low=9.5,preclose=10,open=10,close=10,volume=10000,status=1)|kwargs
def calc(bars,prior=None,prev=dates[13]):return Fake(bars,prior).atr('X',2026,prev)
good={d:bar() for d in dates[:14]}
close(calc(good),.1)
assert calc(dict(list(good.items())[:13])) is None
assert calc(dict(list(good.items())[:13])|{dates[14]:bar()}) is None
for bad in (bar(status=0,high=100),bar(volume=0),bar(open=11),bar(close=9),bar(preclose=float('nan')),bar(preclose=0),bar(high=float('inf'))):
    x=good|{dates[13]:bad}
    assert calc(x) is None
    close(calc(x,{pd.Timestamp('2025-12-31'):bar()}),.1)
close(calc(good|{dates[13]:bar(preclose=5,high=5.25,low=4.75,open=5,close=5)}),.1)
print('SYNTHETIC ALL PASS',flush=True)
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
old=P/'runs'
run=P/'recheck_runs'
run.mkdir(exist_ok=True)
cache=run/'verified_source.sqlite'
if not cache.exists():
    wal=Path(str(old/'verified_source.sqlite')+'-wal'); assert not wal.exists() or wal.stat().st_size==0
    shutil.copy2(old/'verified_source.sqlite',cache)
    assert digest(cache)==digest(old/'verified_source.sqlite')
v.r.OUT=run;v.r.rv.v.OUT=run
class Offline(v.Data):
    def call(self,fn,**kw):raise RuntimeError('Offline verification unexpectedly missing cache')
data=Offline()
different=[]
n=0
for y in sorted(v.r.YEARS):
    for cap in v.r.CAPS:
        for name in v.r.CONFIGS:
            result=v.r.replay(data,y,cap,'net10_base',name)
            base=f'{y}_net10_base_{cap}_{name}'
            assert result['complete']
            for suffix in ('_result.json','_equity.csv','_ledger.csv'):
                p=base+suffix
                if digest(old/p)!=digest(run/p):different.append(p)
                n+=1
            print('RECHECK',y,cap,name,result['return_pct'],flush=True)
    data.mem.clear();data.atr_cache.clear()
data.db.close()
out={'synthetic_tests':'passed','compared_files':n,'differences':different,'network_queries':data.requests,'pass':n==192 and not different}
(P/'hardening_verification.json').write_text(json.dumps(out,indent=2),encoding='utf8')
print('FINAL',json.dumps(out),flush=True)
assert out['pass']
