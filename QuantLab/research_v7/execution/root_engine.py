"""V6 continuous historical A-share paper replay (never a broker order).

Chronological next-open execution; no annual resets. Input must be frozen prior-session scores.
"""
from __future__ import annotations
from pathlib import Path
import argparse, bisect, copy, hashlib, json, math, shutil, sqlite3, sys, time, traceback, statistics
from dataclasses import dataclass, field, asdict
from collections import Counter
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parent
BASE=HERE.parent.parent
HISTORY=BASE/'history_2008'
sys.path.insert(0,str(HISTORY))
import execution_v2 as legacy
import risk_turnover_v3 as rv
from decimal import Decimal, ROUND_HALF_UP
CAL=legacy.CAL
START=legacy.START
BASE_TREND=rv.TREND
tick=legacy.tick
board=legacy.board
fill_price=legacy.fill_price

def safe_output(p):
    p=Path(p)
    p=(HERE/p).resolve() if not p.is_absolute() else p.resolve()
    if not p.is_relative_to(HERE) or p==HERE:raise ValueError('Output must be a subfolder of V6 execution')
    return p

def json_write(p,obj):
    tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8');tmp.replace(p)
def sha256(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while b:=f.read(1024*1024):h.update(b)
    return h.hexdigest()

def fee(side,q,price,day):
    # MOF 2008 regime changes; 2023 stamp reduction. Transfer fees before
    # 2015-08-01 approximate turnover scenario; commissions/slippage modeled.
    day=pd.Timestamp(day);value=q*price
    if day<pd.Timestamp('2008-04-24'):stamp=.003
    elif day<pd.Timestamp('2008-09-19'):stamp=.001
    elif side=='SELL':stamp=.0005 if day>=pd.Timestamp('2023-08-28') else .001
    else:stamp=0.
    transfer=.00001 if day>=pd.Timestamp('2022-04-29') else .00002
    return tick(max(5,value*.0003)+value*(stamp+transfer+.0005))

def tr_fraction(raw):
    if raw.get('status')!=1:return None
    try:
        hi,lo,pc,op,cl,vol=(float(raw[k]) for k in ('high','low','preclose','open','close','volume'))
    except (TypeError,ValueError,KeyError):return None
    if not (all(math.isfinite(x) for x in (hi,lo,pc,op,cl,vol)) and hi>=lo>0 and pc>0
            and vol>0 and lo<=op<=hi and lo<=cl<=hi):return None
    return max(hi-lo,abs(hi-pc),abs(lo-pc))/pc

class Source(rv.Audited):
    """Isolated SQLite source (cached, validated BaoStock). Only this cache can be extended."""
    def __init__(self,cache_dir,offline=False,max_new=10000):
        self.cache_dir=Path(cache_dir);self.cache_dir.mkdir(exist_ok=True)
        legacy.OUT=self.cache_dir
        target=self.cache_dir/'verified_source.sqlite'
        if not target.exists():
            src=BASE/'research_v5'/'volatility'/'runs'/'verified_source.sqlite'
            if not src.exists():src=HISTORY/'retrain_v4'/'replays'/'verified_source.sqlite'
            # SQLite consistent snapshot, no writes to the source.
            with sqlite3.connect('file:'+src.as_posix()+'?mode=ro',uri=True) as old:
                with sqlite3.connect(target) as new:old.backup(new)
            json_write(self.cache_dir/'seed_manifest.json',{'source':'V5 audited cache if available, otherwise V4 audited cache',
                                                         'seed_bytes':target.stat().st_size,'seed_sha256':sha256(target)})
        super().__init__()
        self.atr_cache={};self.logged_in=False;self.offline=offline;self.max_new=max_new
        self.day_actions={};self.max_loaded_year=2026;self.correction_events={};self.special_corrections={}
    def login(self):
        super().login();self.logged_in=True
    def call(self,fn,**kw):
        if self.offline:raise ReplayUnresolved('','offline source cache missing required data')
        if self.new>=self.max_new:raise ReplayUnresolved('','bounded source-download limit reached')
        if not self.logged_in:self.login()
        result=super().call(fn,**kw)
        time.sleep(.10)
        return result
    def bars(self,s,y):return self.get(s,y)[0]
    def actions_for_record(self,s,day):
        # Registration may precede the ex year, especially across December/January.
        # Future corporate records are used only for accounting when the actual record date is reached.
        y=day.year;key=(s,y)
        if key not in self.day_actions:
            actions=[]
            for ay in (y,y+1):
                if ay>self.max_loaded_year:continue
                for a in self.get(s,ay)[1]:
                    if a['reg'] is not None and a['reg'].year==y:
                        a=dict(a);a['key']=(ay,a['id']);actions.append(a)
            # BaoStock may include both a draft and approved copy of one event.
            # No numerical tolerance or price-based choice: identical economic fields,
            # identical plan announcement, exactly one draft and one approved actual plan.
            # Officially corroborated ICBC and BOC examples are recorded separately.
            grouped={}
            for a in actions:
                event=(a['reg'],a['ex'],a['pay'],a['list'],a['cash'],a['shares'])
                grouped.setdefault(event,[]).append(a)
            filtered=[]
            for event,items in grouped.items():
                if len(items)!=2 or not (event[4]>0 or event[5]>0):
                    filtered.extend(items);continue
                try:
                    paired=[]
                    for a in items:
                        ay,aid=a['key']
                        raw=json.loads(self.db.execute('select dividends from cache where symbol=? and year=?',(s,ay)).fetchone()[0])[aid]
                        if raw.get('code')!=s[:2].lower()+'.'+s[2:]:raise ValueError('source identity')
                        paired.append((a,raw))
                    draft=[(a,b) for a,b in paired if not b.get('dividAgmPumDate') and not b.get('dividPlanDate')]
                    approved=[(a,b) for a,b in paired if b.get('dividAgmPumDate') and b.get('dividPlanDate')]
                    plan_dates={b.get('dividPlanAnnounceDate') for _,b in paired}
                    if len(draft)==1 and len(approved)==1 and len(plan_dates)==1 and next(iter(plan_dates)):
                        keep,approved_raw=approved[0];drop,draft_raw=draft[0]
                        filtered.append(keep)
                        correction_key=s,str(event[0].date()),str(event[1].date()),str(event[2].date()) if event[2] is not None else None,event[4],event[5]
                        self.correction_events[correction_key]=dict(symbol=s,record=correction_key[1],ex=correction_key[2],pay=correction_key[3],
                            cash=event[4],shares=event[5],draft_id=drop['key'],approved_id=keep['key'],plan_announcement=next(iter(plan_dates)),
                            approved_agm=approved_raw['dividAgmPumDate'],approved_plan_date=approved_raw['dividPlanDate'],
                            reason='Two exact source economic events, one preliminary and one approved. Retained approved only; subsequent ex-reference reconciliation still mandatory.')
                        continue
                except (KeyError,IndexError,TypeError,ValueError):
                    pass
                filtered.extend(items)
            actions=filtered
            # Issuer announcement 2017-028 / 2017-07-10: the retail A-share
            # distribution is .725, whereas .65 applies to specified strategic
            # holders. The published exchange reference is .71307.
            if s=='SH600900' and y==2017:
                exact=[a for a in actions if a['reg']==pd.Timestamp('2017-07-13') and a['ex']==pd.Timestamp('2017-07-14')
                       and a['pay']==pd.Timestamp('2017-07-14') and a['list'] is None and abs(a['cash']-.65)<1e-10 and a['shares']==0]
                if len(exact)==1:
                    a=exact[0];a['cash']=.725;a['reference_cash']=.71307
                    self.special_corrections[(s,'2017-07-14')]=dict(symbol=s,record='2017-07-13',ex='2017-07-14',pay='2017-07-14',
                       raw_cash=.65,ordinary_cash=.725,exchange_reference_deduction=.71307,
                       source='https://static.cninfo.com.cn/finalpage/2017-07-10/1203690729.PDF#page=1',
                       reason='Differential distribution: public shareholders vs named strategic holders.')
                elif len(exact)>1:raise ReplayUnresolved(s,'unexpected duplicate differential dividend record')
            self.day_actions[key]={d:[a for a in actions if a['reg']==d] for d in set(a['reg'] for a in actions)}
        return self.day_actions[key].get(day,[])
    def atr(self,s,prev,y):
        key=s,prev,y
        if key in self.atr_cache:return self.atr_cache[key]
        vals={}
        for yr in (y,y-1):
            for d,b in self.bars(s,yr).items():
                if d>prev or d in vals:continue
                tr=tr_fraction(b)
                if tr is not None:vals[d]=tr
            if len(vals)>=14:break
        days=sorted(vals)[-14:]
        out=statistics.mean(vals[d] for d in days) if len(days)==14 else None
        if out is not None and (not math.isfinite(out) or out<=0):out=None
        self.atr_cache[key]=out
        return out
    def reset_memory(self):
        self.mem.clear();self.atr_cache.clear();self.day_actions.clear()
    def finish(self):
        self.db.commit();self.db.close()
        if self.logged_in:legacy.bs.logout()

class ReplayUnresolved(Exception):
    def __init__(self,symbol,reason):
        super().__init__(reason);self.symbol=symbol;self.reason=reason

@dataclass
class Config:
    weeks:int=2
    phase:int=0
    buffer:int=10
    weight:float=.20
    trend:bool=True
    trend_window:int=120
    drawdown_stop:float=.15
    cooldown:int=20
    atr_size:bool=False
    atr_bracket:bool=False
    max_positions:int=3
    score_floor:float=0.
    atr_risk:float=.01
    stop_mult:float=2.
    target_mult:float=3.
    prior_volume_fraction:float=.005
    def validate(self):
        if not (self.weeks>=1 and 0<=self.phase<self.weeks and self.max_positions>=1 and self.buffer>=0
                and 0<self.weight<=1 and 0<=self.drawdown_stop<1 and self.cooldown>=1 and self.trend_window>=1
                and 0<self.atr_risk<=1 and self.stop_mult>0 and self.target_mult>0 and 0<self.prior_volume_fraction<=1):
            raise ValueError('invalid strategy config')
        if self.buffer and self.buffer<self.max_positions:raise ValueError('buffer smaller than max_positions')
        if self.atr_bracket:self.atr_size=True

@dataclass
class State:
    cash:float
    holdings:dict=field(default_factory=dict)
    pending:dict=field(default_factory=dict) # symbol -> set of exit reasons
    desired:list=field(default_factory=list)
    entitlements:list=field(default_factory=list)
    recorded:set=field(default_factory=set)
    peak:float=0.
    cool_until:int=-1
    cost:float=0.
    corporate_actions:int=0
    missing:int=0
    gates:int=0
    cash_days:int=0
    risk_triggers:int=0
    candidate_checks:int=0
    mark_disagreements:int=0
    reason:Counter=field(default_factory=Counter)
    def value(self):
        return self.cash+sum(p['qty']*p['mark'] for p in self.holdings.values())+sum(e['cash_due']+e['shares_due']*e['mark'] for e in self.entitlements if e['active'])
    def queue(self,s,why):self.pending.setdefault(s,set()).add(why)

def names_of_days(c):return {day:c[i-1] for i,day in enumerate(c) if i}
def prepare_signals(df,calendar,begin,end,config):
    needed={'trade_date','instrument','score','raw_close'}
    if not needed.issubset(df.columns):raise ValueError('Missing columns: '+str(needed-set(df.columns)))
    df=df[list(needed)+(['signal_date'] if 'signal_date' in df else [])].copy()
    df['trade_date']=pd.to_datetime(df['trade_date'],errors='raise')
    if df['trade_date'].isna().any() or (df['trade_date']!=df['trade_date'].dt.normalize()).any():raise ValueError('Invalid trade_date')
    df=df[df.trade_date.between(begin,end)].copy()
    prev=names_of_days(calendar)
    if not df.trade_date.isin(prev).all():raise ValueError('trade_date is not a valid exchange session with prior history')
    if 'signal_date' in df:
        df['signal_date']=pd.to_datetime(df.signal_date,errors='raise')
        if df.signal_date.isna().any() or not (df.signal_date==df.trade_date.map(prev)).all():raise ValueError('signal_date must equal immediately preceding exchange session')
    if df[['trade_date','instrument']].duplicated().any():raise ValueError('duplicate stock/session signals')
    if not df.instrument.astype(str).str.fullmatch(r'(SH|SZ|BJ)\d{6}').all():raise ValueError('invalid security identifier')
    for k in ('score','raw_close'):
        df[k]=pd.to_numeric(df[k],errors='raise')
        if not np.isfinite(df[k]).all():raise ValueError('nonfinite '+k)
    if not (df.raw_close>0).all():raise ValueError('nonpositive raw_close')
    if df.empty:raise ValueError('No supplied signal rows in requested interval')
    # Anchor rebalance cadence to entire supplied chronology; no annual phase reset.
    groups={d:x.sort_values(['score','instrument'],ascending=[False,True],kind='stable')
            for i,(d,x) in enumerate(df.groupby('trade_date',sort=True)) if i%config.weeks==config.phase}
    return groups,dict(total_rows=len(df),total_signal_sessions=int(df.trade_date.nunique()),
                       scheduled_rebalance_sessions=len(groups),validated_signal_date=('signal_date' in df))

def market_risk(s,day):
    # same public-event scope as V4; lack of historical coverage is a separate entry reason.
    if not event_coverage(day):return 'coverage_unknown'
    dates=RISK_DATES.get(s[-6:],())
    a=bisect.bisect_left(dates,day-pd.Timedelta(days=90));z=bisect.bisect_left(dates,day)
    return 'public_risk' if z>a else None
RISK_DATES={s:tuple(sorted(x for x,_ in items)) for s,items in legacy.EVENTS.items()}
from functools import lru_cache
@lru_cache(maxsize=10000)
def event_coverage(day):
    months=pd.period_range(day-pd.Timedelta(days=90),day-pd.Timedelta(days=1),freq='M')
    return all((k,str(m)) in legacy.GOOD for m in months for k in ('risk','delist'))

def valid_prior(raw):
    return raw is not None and raw['status']==1 and raw['st']==0 and tr_fraction(raw) is not None

def initial_row(begin,cap):return dict(date=begin-pd.Timedelta(days=1),equity=float(cap),cash=float(cap),positions=0,
                                     cash_due=0.,shares_due=0.,fees=0.,orders=0,holding_codes='')

def compute_years(curve,ledger,begin,end,complete):
    x=pd.DataFrame(curve);last=float(x.equity.iloc[0]);out=[]
    for year in range(begin.year,end.year+1):
        y=x[(x.date.dt.year==year)&(x.date>=begin)]
        if y.empty:continue
        yy=pd.concat([pd.Series([last]),y.equity],ignore_index=True)
        ly=[r for r in ledger if r['date'].year==year]
        last_row=y.iloc[-1]
        entry=x[x.date<y.date.iloc[0]].iloc[-1]
        out.append(dict(year=year,first_day=str(y.date.iloc[0].date()),last_day=str(y.date.iloc[-1].date()),start_nav=last,end_nav=float(last_row.equity),
                        return_pct=(float(last_row.equity)/last-1)*100,drawdown_pct=float((yy/yy.cummax()-1).min()*100),
                        fees=tick(sum(r['fee'] for r in ly)),orders=sum(r['side'] in ('BUY','SELL') for r in ly),
                        start_positions=int(entry.positions),end_positions=int(last_row.positions),start_cash=float(entry.cash),end_cash=float(last_row.cash),
                        start_holding_codes=entry.holding_codes,end_holding_codes=last_row.holding_codes,
                        complete=bool(complete or year<end.year)))
        last=float(last_row.equity)
    return out

def replay(data,signals,config,capital=10000,begin='2008-01-01',end='2026-12-31',calendar=CAL,trend=None,risk_fn=market_risk,starts=START,progress=None):
    config.validate()
    begin=pd.Timestamp(begin);end=pd.Timestamp(end);calendar=pd.DatetimeIndex(calendar).sort_values().unique()
    if begin>end or not (math.isfinite(capital) and capital>0):raise ValueError('bad interval/capital')
    prev_map=names_of_days(calendar)
    days=calendar[(calendar>=begin)&(calendar<=end)]
    if len(days)==0 or days[0] not in prev_map:raise ValueError('missing simulation calendar/warmup')
    sig,meta=prepare_signals(signals,calendar,begin,end,config)
    if trend is None:
        index=rv.IDX['close'];trend=(index>rv.IDX['ma120']).to_dict() if config.trend_window==120 and 'ma120' in rv.IDX else (index>index.rolling(config.trend_window,min_periods=config.trend_window).mean()).to_dict()
    state=State(cash=float(capital),peak=float(capital));curve=[initial_row(begin,capital)];ledger=[];entries=[];events=[]
    unresolved=None;cur_year=None;signal_stats=Counter()
    for i,day in enumerate(days):
        prev=prev_map[day];year=day.year
        if year!=cur_year:
            data.reset_memory();cur_year=year
        # Each session is a transaction: commit only after validating quotes and corporate accounting.
        st=copy.deepcopy(state);daily=[];daily_entries=[];daily_events=[]
        def b(s,d):
            try:return data.bars(s,d.year).get(d)
            except ReplayUnresolved as e:raise ReplayUnresolved(e.symbol or s,e.reason)
        def fail(s,why):raise ReplayUnresolved(s,why)
        def add(s,side,qty,price=0.,fee_=0.,amount=0.,reason=''):
            daily.append(dict(date=day,symbol=s,side=side,shares=int(qty),price=float(price),fee=float(fee_),amount=float(amount),reason=reason))
        try:
            nav=curve[-1]['equity']
            if i==st.cool_until:st.peak=nav
            st.peak=max(st.peak,nav)
            if config.drawdown_stop and i>=st.cool_until and nav/st.peak-1<=-config.drawdown_stop:
                st.cool_until=i+config.cooldown;st.risk_triggers+=1
            gate=(not config.trend or bool(trend.get(prev,False))) and i>=st.cool_until
            if not gate:
                st.gates+=1
                for s in st.holdings:st.queue(s,'market_gate')
            # Book only actual settled corporate events. Inert future entitlements are not NAV.
            for e in st.entitlements:
                if not e['active'] and e['ex']<=day:
                    e['active']=True;st.corporate_actions+=1
                if not e['active']:continue
                if e['cash_due'] and e['pay'] is not None and day>=e['pay']:
                    st.cash=tick(st.cash+e['cash_due']);add(e['symbol'],'DIVIDEND',0,amount=e['cash_due'])
                    e['cash_due']=0.
                if e['shares_due'] and e['list'] is not None and day>=e['list']:
                    s=e['symbol'];pos=st.holdings.setdefault(s,{'qty':0,'buy':day-pd.Timedelta(days=1),'mark':e['mark'],'last':None,'missing':0})
                    pos['qty']+=e['shares_due'];add(s,'BONUS_LISTED',e['shares_due'])
                    e['shares_due']=0
                    if s not in st.desired:st.queue(s,'corporate_residual')
            # Verify ex-right reference against actually earned and recorded corporate entitlements.
            for s,pos in st.holdings.items():
                raw=b(s,day)
                if raw is None or raw['close']<=0:
                    pos['missing']+=1;st.missing+=1
                    if pos['missing']>20:fail(s,'missing quote >20 sessions; possible delisting')
                    continue
                pos['missing']=0
                last=pos.get('last')
                if raw['status']==1 and last is not None and raw['preclose']>0 and abs(raw['preclose']-last)>.011:
                    matching=[e for e in st.entitlements if e['symbol']==s and pos['last_day']<e['ex']<=day]
                    if not matching:
                        # Preserve previously verified optional rights issue accounting, not a stock selection.
                        if s=='SZ000088' and day==pd.Timestamp('2020-08-19'):
                            ratio=306961747/1942200000;exref=(last+3.86*ratio)/(1+ratio)
                            if abs(raw['preclose']-exref)<=.025:
                                st.corporate_actions+=1;add(s,'RIGHTS_WAIVED',0);continue
                        fail(s,'unexplained ex-right reference; no verified distribution')
                    exref=last
                    for d in sorted({e['ex'] for e in matching}):
                        group=[e for e in matching if e['ex']==d]
                        exref=(exref-sum(e.get('reference_cash_per_share',e['gross_per_share']) for e in group))/(1+sum(e['ratio'] for e in group))
                    if abs(raw['preclose']-exref)>max(.025,abs(exref)*.001):fail(s,'ex-right reference does not reconcile with disclosed dividend')
            budget=nav*config.weight
            if day in sig and gate:
                signal_stats['gate_open_rebalance']+=1
                st.desired=[];prelim=[]
                for row in sig[day].itertuples(index=False):
                    if row.score<=config.score_floor:break
                    s=row.instrument
                    if board(s)!='main':st.reason['nonmain_board']+=1;continue
                    listed=starts.get(s)
                    if listed is None or (prev-listed).days<35:st.reason['listing_unverified_or_new']+=1;continue
                    why=risk_fn(s,day)
                    if why:st.reason['entry_'+str(why)]+=1;continue
                    if row.raw_close*100+5>budget and not(config.buffer and s in st.holdings):
                        st.reason['initial_unaffordable']+=1;continue
                    prelim.append((s,float(row.raw_close)))
                    if config.buffer and len(prelim)>=config.buffer:break
                    if not config.buffer:
                        prior=b(s,prev);st.candidate_checks+=1
                        if prior is None:st.reason['prior_missing_verified_source']+=1;continue
                        if not valid_prior(prior):st.reason['prior_untradeable_or_invalid']+=1;continue
                        if prior['close']*100+5>budget:st.reason['verified_unaffordable']+=1;continue
                        if abs(prior['close']/row.raw_close-1)>.01:st.mark_disagreements+=1
                        st.desired.append(s)
                        if len(st.desired)==config.max_positions:break
                if config.buffer:
                    for s,ref in prelim:
                        if s not in st.holdings or s in st.pending:continue
                        prior=b(s,prev);st.candidate_checks+=1
                        if prior is None:st.reason['incumbent_prior_missing_verified_source']+=1;continue
                        if valid_prior(prior):
                            if abs(prior['close']/ref-1)>.01:st.mark_disagreements+=1
                            st.desired.append(s)
                        if len(st.desired)>=config.max_positions:break
                    for s,ref in prelim:
                        if len(st.desired)>=config.max_positions:break
                        if s in st.desired or s in st.pending:continue
                        prior=b(s,prev);st.candidate_checks+=1
                        if prior is None:st.reason['prior_missing_verified_source']+=1;continue
                        if not valid_prior(prior):st.reason['prior_untradeable_or_invalid']+=1;continue
                        if prior['close']*100+5>budget:st.reason['verified_unaffordable']+=1;continue
                        if abs(prior['close']/ref-1)>.01:st.mark_disagreements+=1
                        st.desired.append(s)
                if not st.desired:signal_stats['no_eligible_ranked_selection']+=1
                for s in st.holdings:
                    if s not in st.desired:st.queue(s,'rebalance')
            elif day in sig:
                signal_stats['gate_closed_rebalance']+=1
            # Stops use only last completed close and entry ATR. No same-day risk-exit re-entry.
            for s,pos in st.holdings.items():
                raw=b(s,day);why=risk_fn(s,day)
                if why:st.queue(s,str(why))
                if raw is not None and raw['st']==1:st.queue(s,'ST')
                if config.atr_bracket and pos.get('atr_track_date')==prev and 'atr_entry' in pos:
                    a=pos['atr_entry'];level=pos['atr_track']
                    why='atr_stop' if level<=1-config.stop_mult*a else ('atr_target' if level>=1+config.target_mult*a else None)
                    if why and why not in st.pending.get(s,()):
                        st.queue(s,why);daily_events.append(dict(date=str(day.date()),signal_close=str(prev.date()),symbol=s,event=why+'_signal',level=level,atr=a))
            risk_exited=set()
            for s in sorted(st.pending):
                if s not in st.holdings:st.pending.pop(s);continue
                pos=st.holdings[s]
                if day<=pos['buy']:st.reason['T1']+=1;continue
                price,why=fill_price(b(s,day),s,day,'SELL')
                if price is None:st.reason['sell_'+why]+=1;continue
                q=pos['qty'];f=fee('SELL',q,price,day)
                st.cash=tick(st.cash+q*price-f);st.cost=tick(st.cost+f)
                reasons=st.pending.pop(s);add(s,'SELL',q,price,f,q*price,','.join(sorted(reasons)))
                if reasons-{'rebalance'}:risk_exited.add(s)
                for why in reasons&{'atr_stop','atr_target'}:
                    daily_events.append(dict(date=str(day.date()),symbol=s,event=why+'_fill',price=price,shares=q))
                del st.holdings[s]
            if day in sig and gate:
                for s in st.desired:
                    occupied=set(st.holdings)|{e['symbol'] for e in st.entitlements if e['shares_due']>0}
                    if s in risk_exited:st.reason['same_day_risk_rebuy_blocked']+=1;continue
                    if s in occupied or s in st.pending or len(occupied)>=config.max_positions:continue
                    price,why=fill_price(b(s,day),s,day,'BUY')
                    if price is None:st.reason['buy_'+why]+=1;continue
                    before=b(s,prev)
                    if not valid_prior(before):st.reason['buy_unverified_prior']+=1;continue
                    # Previous-session liquidity only; open-price affordability, no leverage.
                    size_budget=budget;atr=None
                    if config.atr_size:
                        atr=data.atr(s,prev,year)
                        if atr is None:st.reason['buy_missing_prior_ATR']+=1;continue
                        size_budget=min(budget,nav*config.atr_risk/(config.stop_mult*atr))
                    q=min(int(size_budget//(price*100))*100,int(before['volume']*config.prior_volume_fraction//100)*100)
                    while q>0 and q*price+fee('BUY',q,price,day)>min(size_budget,st.cash):q-=100
                    if q<=0:st.reason['buy_cash_or_lot']+=1;continue
                    f=fee('BUY',q,price,day);st.cash=tick(st.cash-q*price-f);st.cost=tick(st.cost+f)
                    p={'qty':q,'buy':day,'mark':price,'last':None,'missing':0}
                    if atr is not None:p.update(atr_entry=atr,atr_track=1.,atr_entry_date=day,atr_track_date=None,entry_price=price)
                    st.holdings[s]=p
                    add(s,'BUY',q,price,f,q*price,'ranked_signal')
                    daily_entries.append(dict(date=str(day.date()),prev=str(prev.date()),symbol=s,notional=q*price,nav=nav,atr=atr,size_budget=size_budget))
            # Market close only: update NAV marks, examine earned actual record-date distributions.
            for s,p in st.holdings.items():
                raw=b(s,day)
                if raw is not None and raw['close']>0:
                    p['mark']=raw['close']
                    if raw['status']==1:
                        p['last']=raw['close'];p['last_day']=day
                        if 'atr_entry' in p:
                            if p['atr_entry_date']==day:
                                p['atr_track']=raw['close']/p['entry_price'];p['atr_track_date']=day
                            elif raw['preclose']>0:
                                p['atr_track']*=raw['close']/raw['preclose'];p['atr_track_date']=day
                for a in data.actions_for_record(s,day):
                    k=(s,a['key'])
                    if k in st.recorded:continue
                    if a['cash']<0 or a['shares']<0 or a['ex']<=day or (a['cash'] and (a['pay'] is None or a['pay']<a['ex'])) or (a['shares'] and (a['list'] is None or a['list']<a['ex'])):
                        fail(s,'corporate action missing or invalid settlement fields')
                    qty=p['qty']*a['shares']
                    if abs(qty-round(qty))>1e-5:fail(s,'fractional share entitlement requires actual settlement')
                    st.entitlements.append(dict(symbol=s,ex=a['ex'],pay=a['pay'],list=a['list'],cash_due=tick(p['qty']*a['cash']*.8),
                        shares_due=int(round(qty)),gross_per_share=a['cash'],reference_cash_per_share=a.get('reference_cash',a['cash']),ratio=a['shares'],mark=p['mark'],active=False))
                    st.recorded.add(k)
            for e in st.entitlements:
                if not e['shares_due']:continue
                raw=b(e['symbol'],day)
                if raw is not None and raw['close']>0:e['mark']=raw['close']
            if st.cash<-.01 or not all(p['qty']>0 for p in st.holdings.values()):fail('','negative cash or holdings')
            if not st.holdings:st.cash_days+=1
            row=dict(date=day,equity=tick(st.value()),cash=st.cash,positions=len(st.holdings),
                     cash_due=tick(sum(e['cash_due'] for e in st.entitlements if e['active'])),
                     shares_due=tick(sum(e['shares_due']*e['mark'] for e in st.entitlements if e['active'])),
                     fees=st.cost,orders=len([x for x in daily if x['side'] in ('BUY','SELL')]),
                     holding_codes=','.join(sorted(st.holdings)))
            state=st;curve.append(row);ledger.extend(daily);entries.extend(daily_entries);events.extend(daily_events)
        except Exception as ex:
            unresolved=dict(date=str(day.date()),symbol=getattr(ex,'symbol',''),reason=str(ex),kind=type(ex).__name__,
                            note='Unresolved session rolled back; reported equity is prior validated close.')
            # Record a data-source stop as distinct from cash-only no-eligible sessions.
            if not isinstance(ex,ReplayUnresolved):unresolved['exception']=traceback.format_exc(limit=5)
            break
        if progress and ((i+1)%21==0 or day==days[-1] or (i and days[i-1].year!=year)):
            progress(dict(day=str(day.date()),processed=i+1,total_sessions=len(days),cash=state.cash,equity=curve[-1]['equity'],positions=len(state.holdings),
                          source_new=getattr(data,'new',0),requests=getattr(data,'requests',0),orders=sum(x['orders'] for x in curve)))
    equity=pd.DataFrame(curve)
    complete=unresolved is None and equity.date.iloc[-1]==days[-1]
    annual=compute_years(curve,ledger,begin,end,complete)
    if not complete:
        for a in annual:
            if a['year']==equity.date.iloc[-1].year:
                # If failure was in next year, prior year may have completed.
                a['complete']=bool(equity.date.iloc[-1]==calendar[(calendar.year==a['year'])&(calendar<=end)][-1])
    total=float(equity.equity.iloc[-1]);ny=max((equity.date.iloc[-1]-begin).days/365.2425,0.)
    result=dict(complete=bool(complete),unresolved=unresolved,start=str(begin.date()),end=str(end.date()),last_valid_day=str(equity.date.iloc[-1].date()),starting_capital=capital,
                equity=total,return_pct=(total/capital-1)*100,cagr_pct=((total/capital)**(1/ny)-1)*100 if ny>0 and total>0 else None,
                drawdown_pct=float((equity.equity/equity.equity.cummax()-1).min()*100),fees=state.cost,orders=int(equity.orders.sum()),
                corporate_actions=state.corporate_actions,missing_holding_days=state.missing,cash_days=state.cash_days,gate_days=state.gates,
                risk_triggers=state.risk_triggers,candidate_checks=state.candidate_checks,prior_price_disagreements=state.mark_disagreements,
                blocked=dict(state.reason),signal_stats=dict(signal_stats),signal_meta=meta,
                final_cash=state.cash,final_holdings={s:dict(qty=int(p['qty']),mark=float(p['mark']),buy=str(p['buy'].date())) for s,p in state.holdings.items()},
                unsettled_entitlements=[{k:str(v.date()) if isinstance(v,pd.Timestamp) else v for k,v in e.items()} for e in state.entitlements if e['cash_due'] or e['shares_due']],
                config=asdict(config),years=annual,source_new=getattr(data,'new',0),source_requests=getattr(data,'requests',0),source_duplicate_corrections=list(getattr(data,'correction_events',{}).values()),source_special_corrections=list(getattr(data,'special_corrections',{}).values()),
                limitations=['No annual reset; all NAV and holdings carry through year boundaries. No broker connection.',
                             'Historical execution approximates opening queue/priority from actual unadjusted open and regulatory limits; no quote-level auction verification.',
                             'Historical stamp duty regimes for 2008 and 2023; pre-2015 transfer fee approximate; fixed brokerage and slippage assumptions; conservative flat 20% dividend haircut.',
                             'Corporate distributions only from verified registration dates and settlement fields; unresolved actions halt replay.',
                             'Signal causality validated by adjacent-session date when supplied, but upstream model provenance must separately verify no future leakage.',
                             'Missing source explicitly halts or blocks entry; suspended holdings carry verified prior marks, no quote fabrication.',
                             'Project-ranked mainboard equities only; early public-event coverage gaps prevent risk-unverified entries.'])
    return result,equity,pd.DataFrame(ledger,columns=['date','symbol','side','shares','price','fee','amount','reason']),entries,events

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--signals',type=Path,required=True);ap.add_argument('--output',required=True)
    ap.add_argument('--cache',default='cache');ap.add_argument('--capital',type=float,default=10000);ap.add_argument('--begin',default='2008-01-01');ap.add_argument('--end',default='2026-12-31')
    ap.add_argument('--weeks',type=int,default=2);ap.add_argument('--phase',type=int,default=0);ap.add_argument('--buffer',type=int,default=10)
    ap.add_argument('--weight',type=float,default=.20);ap.add_argument('--trend',action=argparse.BooleanOptionalAction,default=True)
    ap.add_argument('--trend-window',type=int,default=120);ap.add_argument('--drawdown-stop',type=float,default=.15);ap.add_argument('--cooldown',type=int,default=20)
    ap.add_argument('--atr-size',action='store_true');ap.add_argument('--atr-bracket',action='store_true');ap.add_argument('--max-positions',type=int,default=3)
    ap.add_argument('--score-floor',type=float,default=0.);ap.add_argument('--offline',action='store_true');ap.add_argument('--max-new',type=int,default=10000)
    args=ap.parse_args()
    cfg=Config(**{k:v for k,v in vars(args).items() if k in Config.__dataclass_fields__})
    out=safe_output(args.output);out.mkdir(parents=True,exist_ok=True)
    if (out/'result.json').exists():raise RuntimeError('Existing result; choose new output directory')
    data=Source(safe_output(args.cache),offline=args.offline,max_new=args.max_new)
    try:
        df=pd.read_parquet(args.signals)
        def pulse(x):json_write(out/'progress.json',x);print(json.dumps(x,ensure_ascii=False),flush=True)
        result,equity,ledger,entries,events=replay(data,df,cfg,args.capital,args.begin,args.end,progress=pulse)
        result['signal_file_sha256']=sha256(args.signals)
        equity.to_csv(out/'equity.csv',index=False);ledger.to_csv(out/'ledger.csv',index=False)
        pd.DataFrame(result['years']).to_csv(out/'annual.csv',index=False)
        json_write(out/'atr_entries.json',entries);json_write(out/'atr_events.json',events);json_write(out/'result.json',result)
        pulse(dict(status='complete' if result['complete'] else 'unresolved',equity=result['equity'],return_pct=result['return_pct'],last_valid_day=result['last_valid_day'],unresolved=result['unresolved']))
        return 0 if result['complete'] else 2
    finally:data.finish()
if __name__=='__main__':raise SystemExit(main())
