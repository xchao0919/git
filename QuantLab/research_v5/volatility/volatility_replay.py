"""V5 frozen signal volatility experiment; only isolated paper historical artifacts."""
from pathlib import Path
import sys, inspect, hashlib, json, shutil, time, math, traceback, statistics
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent / "history_2008"
RUN = HERE / "runs"
SNAP = HERE.parent / "snapshots"
sys.path.insert(0, str(ROOT))
import retrain_replay_v4 as r
import pandas as pd

# Keep inherited rule functions, corporate action settlement, V4 candidate ranking and gate.
r.OUT=RUN
r.rv.v.OUT=RUN
r.OLD=SNAP
r.CONFIGS={k:{**r.rv.CONFIGS['combined'], 'atr_window':14, 'risk_fraction':0.01,
              'atr_stop_multiplier':2.0,'atr_target_multiplier':3.0,
              'atr_exit':k=='atr_bracket'} for k in ('atr_size','atr_bracket')}

class Data(r.rv.Audited):
    def __init__(self):
        super().__init__()
        self.atr_cache={}
        self.logged_in=False
    def login(self):
        super().login()
        self.logged_in=True
    def call(self,fn,**kw):
        if not self.logged_in:
            self.login()
        result=super().call(fn,**kw)
        time.sleep(.10)
        return result
    def atr(self,s,y,prev):
        key=(s,y,prev)
        if key in self.atr_cache:return self.atr_cache[key]
        def trs(bars):
            vals={}
            for day,raw in bars.items():
                if day>prev or raw.get('status')!=1:continue
                try:
                    hi,lo,pc,op,cl,vol=(float(raw[k]) for k in ('high','low','preclose','open','close','volume'))
                except (TypeError,ValueError,KeyError):continue
                if not (all(math.isfinite(x) for x in (hi,lo,pc,op,cl,vol))
                        and hi>=lo>0 and pc>0 and vol>0 and lo<=op<=hi and lo<=cl<=hi):continue
                # preclose is contemporaneous reference (adjusted for ex-right); no future adjustment factors.
                vals[day]=max(hi-lo,abs(hi-pc),abs(lo-pc))/pc
            return vals
        vals=trs(self.get(s,y)[0])
        if len(vals)<14:
            # Warm-up for newly eligible stocks or prolonged suspension.
            more=trs(self.get(s,y-1)[0]);more.update(vals);vals=more
        dates=sorted(vals)[-14:]
        ans=statistics.mean(vals[day] for day in dates) if len(dates)==14 else None
        if ans is not None and (not math.isfinite(ans) or ans<=0): ans=None
        self.atr_cache[key]=ans
        return ans

src=inspect.getsource(r.replay)
def sub(old,new):
    global src
    if src.count(old)!=1:raise RuntimeError(f'Unmatched patch count {src.count(old)}: {old[:100]}')
    src=src.replace(old,new)
sub("peak=float(cap);cool_until=-1;triggers=0;gate_days=0;cash_days=0;exposures=[]",
    "peak=float(cap);cool_until=-1;triggers=0;gate_days=0;cash_days=0;exposures=[]\n atr_pending={};atr_events=[];size_reductions=0;atr_entries=[]")
sub("  prev_equity=curve[-1][1]",
    "  prev_equity=curve[-1][1]\n  risk_exited=set()")
sub("  # Known risk/ST forces exit as soon as possible, not just at weekly rebalance.",
    """  # ATR risk only sees a valid actual *previous* close, executes at next available open.
  if cfg['atr_exit']:
   for s,p in h.items():
    if s in atr_pending or p.get('atr_track_date')!=prev or 'atr_entry' not in p:continue
    level=p['atr_track'];a=p['atr_entry']
    why='stop' if level<=1-2*a else ('target' if level>=1+3*a else None)
    if why is not None:
     pending.add(s);atr_pending[s]=why
     atr_events.append({'date':str(day.date()),'signal_close':str(prev.date()),'symbol':s,'event':why+'_signal','level':float(level),'atr':float(a)})
  # Known risk/ST forces exit as soon as possible, not just at weekly rebalance.""")
sub("   if s not in h:pending.discard(s);continue",
    "   if s not in h:pending.discard(s);atr_pending.pop(s,None);continue")
sub("   q=p['qty'];f=fee('SELL',q,price,day);cash=tick(cash+q*price-f);cost+=f;ledger.append((day,s,'SELL',q,price,f));del h[s];pending.discard(s)",
    """   q=p['qty'];f=fee('SELL',q,price,day);cash=tick(cash+q*price-f);cost+=f;ledger.append((day,s,'SELL',q,price,f));del h[s];pending.discard(s)
   if s in atr_pending:
    why=atr_pending.pop(s);risk_exited.add(s)
    atr_events.append({'date':str(day.date()),'symbol':s,'event':why+'_fill','price':float(price),'shares':int(q)})""")
sub("    if s in occupied or s in pending or len(occupied)>=3:continue",
    """    if s in risk_exited:reason['same_day_risk_rebuy_blocked']+=1;continue
    if s in occupied or s in pending or len(occupied)>=3:continue""")
sub("    q=min(int(budget//(price*100))*100,int(before['volume']*.005//100)*100)\n    while q>0 and (q*price+fee('BUY',q,price,day)>min(budget,cash)):q-=100",
    """    a=data.atr(s,y,prev)
    if a is None:reason['buy_missing_prior_ATR']+=1;continue
    size_budget=min(budget,prev_equity*cfg['risk_fraction']/(cfg['atr_stop_multiplier']*a))
    if size_budget<budget-1e-9:size_reductions+=1
    q=min(int(size_budget//(price*100))*100,int(before['volume']*.005//100)*100)
    while q>0 and (q*price+fee('BUY',q,price,day)>min(size_budget,cash)):q-=100""")
sub("    f=fee('BUY',q,price,day);cash=tick(cash-q*price-f);cost+=f;h[s]={'qty':q,'buy':day,'mark':price,'last':None,'missing':0};ledger.append((day,s,'BUY',q,price,f))",
    """    f=fee('BUY',q,price,day);cash=tick(cash-q*price-f);cost+=f;h[s]={'qty':q,'buy':day,'mark':price,'last':None,'missing':0,'atr_entry':a,'atr_track':1.,'atr_entry_date':day,'atr_track_date':None,'entry_price':price};ledger.append((day,s,'BUY',q,price,f))
    atr_entries.append({'date':str(day.date()),'prev':str(prev.date()),'symbol':s,'atr':float(a),'sizing_cap':float(size_budget),'notional':float(q*price),'estimated_stop_risk':float(q*price*2*a),'nav':float(prev_equity)})""")
sub("    if raw['status']==1:p['last']=raw['close'];p['last_day']=day",
    """    if raw['status']==1:
     p['last']=raw['close'];p['last_day']=day
     if 'atr_entry' in p:
      if p['atr_entry_date']==day:
       p['atr_track']=raw['close']/p['entry_price'];p['atr_track_date']=day
      elif raw['preclose']>0:
       # Corporate reference jumps are excluded from threshold tracking; the inherited NAV books dividends/shares separately.
       p['atr_track']*=raw['close']/raw['preclose'];p['atr_track_date']=day""")
sub(" save(base+'_result.json',result)",
    """ result.update({'atr_size_reduced_attempts':size_reductions,'atr_entries':atr_entries,'atr_events':atr_events,
                'atr_stop_signals':sum(e['event']=='stop_signal' for e in atr_events),
                'atr_target_signals':sum(e['event']=='target_signal' for e in atr_events),
                'atr_stop_fills':sum(e['event']=='stop_fill' for e in atr_events),
                'atr_target_fills':sum(e['event']=='target_fill' for e in atr_events)})
 save(base+'_result.json',result)""")
exec(compile(src,'<V5-volatility-adapter>','exec'),r.__dict__)

def hashfile(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while b:=f.read(1024*1024):h.update(b)
    return h.hexdigest()

def save_local(path,obj):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8');tmp.replace(path)

def summary(failures):
    rows=[]
    for year in sorted(r.YEARS):
        for cap in r.CAPS:
            path=ROOT/'retrain_v4'/'replays'/f'{year}_net10_base_{cap}_combined_result.json'
            base=json.loads(path.read_text(encoding='utf-8'))
            keep=('year','capital','complete','last_valid_day','equity','return_pct','drawdown_pct','fees','orders','mean_invested_pct','turnover_multiple','missing_holding_days','unresolved')
            row={k:base.get(k) for k in keep};row['strategy']='baseline_v4';rows.append(row)
            for name in r.CONFIGS:
                path=RUN/f'{year}_net10_base_{cap}_{name}_result.json'
                if not path.exists():continue
                x=json.loads(path.read_text(encoding='utf-8'))
                row={k:x.get(k) for k in keep};row['strategy']=name
                for k in ('atr_size_reduced_attempts','atr_stop_signals','atr_stop_fills','atr_target_signals','atr_target_fills'):row[k]=x.get(k,0)
                row['baseline_complete']=base['complete']
                if x['complete'] and base['complete']:
                    row['delta_return_pp']=x['return_pct']-base['return_pct']
                    row['delta_drawdown_pp']=x['drawdown_pct']-base['drawdown_pct']
                rows.append(row)
    totals={}
    for name in ('baseline_v4',*r.CONFIGS):
        valid=[x for x in rows if x['strategy']==name and x['complete']]
        comps=[x for x in valid if x.get('baseline_complete')]
        totals[name]={'complete':len(valid),'profitable':sum(x['return_pct']>0 for x in valid),
                      'mean_return_pct':statistics.mean(x['return_pct'] for x in valid) if valid else None,
                      'mean_drawdown_pct':statistics.mean(x['drawdown_pct'] for x in valid) if valid else None,
                      'mean_fees':statistics.mean(x['fees'] for x in valid) if valid else None,
                      'paired_complete':len(comps),'paired_return_improved':sum(x['delta_return_pp']>0 for x in comps),
                      'paired_drawdown_improved':sum(x['delta_drawdown_pp']>0 for x in comps),
                      'paired_mean_return_delta_pp':statistics.mean(x['delta_return_pp'] for x in comps) if comps else None,
                      'paired_mean_drawdown_delta_pp':statistics.mean(x['delta_drawdown_pp'] for x in comps) if comps else None}
    save_local(HERE/'summary.json',{'status':'done' if len(rows)==96 else 'partial','rows':rows,'totals':totals,
                                  'failures':failures,'design':r.CONFIGS,
                                  'limitations':['Historical researched years, not untouched validation; no 2026 tuning.',
                                                 'Normalized arithmetic ATR = mean(max(high-low,abs(high-preclose),abs(low-preclose))/preclose) of 14 strictly preceding valid trading sessions; no lookahead.',
                                                 'Original V4 signal/rank universe, trend, portfolio gate, board and execution constraints unchanged; sized at actual opening fill subject to previous close volatility.',
                                                 'Entry ATR fixed; stop/target measured on chain of valid previous-close returns with ex-reference jumps excluded; next open may gap or be blocked. Corporate book treatment inherited.',
                                                 'Per-entry 1% NAV estimated stop risk does not guarantee 1% losses; fees, gaps and liquidity may increase loss.']})

def main():
    # Make independent verified database copy; no simulation account touches.
    source=ROOT/'retrain_v4'/'replays'/'verified_source.sqlite'
    cache=RUN/'verified_source.sqlite'
    if not cache.exists():
        if Path(str(source)+'-wal').exists():raise RuntimeError('Source WAL present; refuse copy')
        shutil.copy2(source,cache)
        if hashfile(source)!=hashfile(cache):raise RuntimeError('Copy hash mismatch')
    save_local(HERE/'source_manifest.json',{'original_v4_replay_sha256':hashfile(ROOT/'retrain_replay_v4.py'),
                                             'copied_cache_initial_sha256':hashfile(cache),
                                             'snapshot_manifest_sha256':hashfile(SNAP/'manifest.json')})
    (HERE/'replay_adapter_source.py.txt').write_text(src,encoding='utf-8')
    failures=[]
    data=Data()
    for y in sorted(r.YEARS):
        for cap in r.CAPS:
            for name in r.CONFIGS:
                target=RUN/f'{y}_net10_base_{cap}_{name}_result.json'
                if target.exists():continue
                try:
                    x=r.replay(data,y,cap,'net10_base',name)
                    print('SAVED',y,cap,name,x['complete'],round(x['return_pct'],2),flush=True)
                except Exception as e:
                    failures.append({'year':y,'capital':cap,'strategy':name,'error':str(e)})
                    print('FAILED',y,cap,name,type(e).__name__,str(e),flush=True)
                    traceback.print_exc()
                summary(failures)
        data.mem.clear();data.atr_cache.clear()
    data.db.close()
    summary(failures)
    print('DONE',len(list(RUN.glob('*_result.json'))),'queries',data.requests,'new symbol-years',data.new,flush=True)

if __name__=='__main__':main()
