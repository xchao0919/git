"""Independent ATR causality and risk-budget audit for V7 fixed variants."""
import argparse,json,math,sqlite3,statistics,hashlib
from pathlib import Path
from functools import lru_cache
from collections import Counter
import pandas as pd
HERE=Path(__file__).resolve().parent
BASE=HERE.parent.parent
def audit(output,cache):
    out=(HERE/output).resolve();cache=(HERE/cache).resolve()
    assert out.is_relative_to(HERE) and cache.is_relative_to(HERE)
    r=json.loads((out/'result.json').read_text('utf8'))
    entries=json.loads((out/'atr_entries.json').read_text('utf8'))
    events=json.loads((out/'atr_events.json').read_text('utf8'))
    ledger=pd.read_csv(out/'ledger.csv').fillna('')
    cal=sorted(set((BASE/'market'/'historical_qlib'/'calendars'/'day.txt').read_text().splitlines()+['2026-12-31']))
    prior={d:p for p,d in zip(cal,cal[1:])}
    db=cache/'verified_source.sqlite';wal=Path(str(db)+'-wal')
    assert not wal.exists() or wal.stat().st_size==0
    c=sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True)
    @lru_cache(maxsize=128)
    def source(s,y):
        row=c.execute('select bars from cache where symbol=? and year=?',(s,y)).fetchone()
        return {b['date']:b for b in json.loads(row[0])} if row else {}
    def atr(s,y,prev):
        vals={}
        for yr in (y,y-1):
            for d,raw in source(s,yr).items():
                if d>prev or d in vals or raw['tradestatus']!='1':continue
                try:hi,lo,pc,op,cl,vol=map(float,(raw['high'],raw['low'],raw['preclose'],raw['open'],raw['close'],raw['volume']))
                except ValueError:continue
                if not (all(math.isfinite(x) for x in (hi,lo,pc,op,cl,vol)) and hi>=lo>0 and pc>0 and vol>0 and lo<=op<=hi and lo<=cl<=hi):continue
                vals[d]=max(hi-lo,abs(hi-pc),abs(lo-pc))/pc
            if len(vals)>=14:break
        assert len(vals)>=14
        return statistics.mean(vals[d] for d in sorted(vals)[-14:])
    checks=Counter();errors=[]
    buys={(x.date,x.symbol):x for x in ledger[ledger.side=='BUY'].itertuples(index=False)}
    for e in entries:
        try:
            s,d,prev=e['symbol'],e['date'],e['prev'];a=e['atr'];nav=e['nav'];notional=e['notional']
            assert prev==prior[d] and abs(atr(s,int(d[:4]),prev)-a)<1e-10
            lim=min(nav*.2,nav*.01/(2*a))
            assert abs(lim-e['size_budget'])<1e-8
            assert notional<=lim+1e-8 and notional*2*a<=nav*.01+1e-8
            assert (d,s) in buys and abs(float(buys[d,s].amount)-notional)<.011
            checks['prior_14_session_recalculation']+=1
            if lim<nav*.2-1e-9:checks['reduced_entry_cap']+=1
        except Exception as ex:errors.append({'entry':e,'error':repr(ex)})
    assert len(entries)==len(buys)
    outstanding=set()
    for e in events:
        try:
            typ=e['event'];s=e['symbol'];d=e['date']
            if typ.endswith('_signal'):
                assert e['signal_close']==prior[d]
                a=e['atr'];lev=e['level'];start=max(dd for dd,ss in buys if ss==s and dd<=e['signal_close'])
                start_price=buys[start,s].price
                entry=next(x for x in entries if x['symbol']==s and x['date']==start)
                assert abs(a-entry['atr'])<1e-10
                level=None;last=None
                for session in cal[cal.index(start):cal.index(e['signal_close'])+1]:
                    raw=source(s,int(session[:4])).get(session)
                    if not raw or raw['tradestatus']!='1':continue
                    try:hi,lo,pc,op,cl=map(float,(raw['high'],raw['low'],raw['preclose'],raw['open'],raw['close']))
                    except ValueError:continue
                    if min(op,cl)<=0 or hi<max(op,cl)-.01 or lo>min(op,cl)+.01:continue
                    if session==start:level=cl/start_price
                    else:
                        assert level is not None and pc>0
                        if last is not None and abs(pc-last)>.011:checks['ex_reference_jump_excluded']+=1
                        level*=cl/pc
                    last=cl
                assert level is not None and abs(level-lev)<1e-10
                assert lev<=1-2*a+1e-10 if typ=='atr_stop_signal' else lev>=1+3*a-1e-10
                outstanding.add((s,typ[:-7]));checks['audited_bracket_signals']+=1
            else:
                assert (s,typ[:-5]) in outstanding
                outstanding.remove((s,typ[:-5]))
                assert (d,s) not in buys
                assert len(ledger[(ledger.date==d)&(ledger.symbol==s)&(ledger.side=='SELL')])==1
                checks['audited_bracket_fills']+=1
        except Exception as ex:errors.append({'event':e,'error':repr(ex)})
    c.close()
    outjson={'pass':not errors,'checks':dict(checks),'errors':errors,'complete':r['complete'],'unresolved':r['unresolved'],
             'note':'Strict 14 prior valid sessions; exact position-risk and chronological bracket checks. Entry risk is an estimate; opening gaps, costs and failed exits may increase losses.'}
    (out/'atr_risk_audit.json').write_text(json.dumps(outjson,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(outjson,ensure_ascii=False));assert outjson['pass']
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--output',required=True);ap.add_argument('--cache',default='atr_cache');a=ap.parse_args();audit(a.output,a.cache)
