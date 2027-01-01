"""Deterministic fixtures for continuous execution; no live data or user account."""
from pathlib import Path
import pandas as pd
from continuous_replay import Config, Source, replay, fee, ReplayUnresolved, json_write
D=pd.Timestamp
cal=pd.DatetimeIndex([D(s) for s in ('2019-12-27','2019-12-30','2019-12-31','2020-01-02','2020-01-03','2020-01-06')])
a,b='SH600001','SH600002'
def bar(o=10,c=10,pc=10,status=1,volume=10000000,st=0):
    return dict(open=o,close=c,preclose=pc,high=max(o,c)+.05,low=min(o,c)-.05,status=status,volume=volume,st=st)
class FakeSource:
    actions_for_record=Source.actions_for_record
    def __init__(self,missing=False,raise_source=False):
        self.rows={a:{cal[0]:bar(),cal[1]:bar(),cal[2]:bar(10,11,10),cal[3]:bar(9.55,9.55,9.55),
                      cal[4]:bar(9.55,9.55,9.55),cal[5]:bar(9.55,9.55,9.55)},
                   b:{day:bar(6,6,6) for day in cal}}
        if missing:del self.rows[a][cal[0]]
        self.action={'id':4,'reg':cal[2],'ex':cal[3],'pay':cal[4],'list':cal[4],'cash':.5,'shares':.1}
        self.day_actions={};self.max_loaded_year=2020;self.new=0;self.requests=0;self.raise_source=raise_source
    def get(self,s,y):
        return {day:r for day,r in self.rows[s].items() if day.year==y},[self.action] if s==a and y==2020 else []
    def bars(self,s,y):
        if self.raise_source:raise ReplayUnresolved(s,'source request failed')
        return self.get(s,y)[0]
    def reset_memory(self):self.day_actions.clear()
sig=pd.DataFrame([dict(trade_date=cal[1],signal_date=cal[0],instrument=a,score=1.,raw_close=10.),
                  dict(trade_date=cal[4],signal_date=cal[3],instrument=b,score=1.,raw_close=6.)])
cfg=Config(weeks=1,buffer=0,weight=.30,trend=False,drawdown_stop=0,max_positions=1)
def run(src,df=sig):
    return replay(src,df,cfg,10000,cal[1],cal[-1],cal,risk_fn=lambda s,d:None,starts={a:D('2000-01-01'),b:D('2000-01-01')})
r,eq,l,_,_=run(FakeSource())
assert r['complete'],r
assert len(r['years'])==2 and r['years'][0]['end_positions']==1
assert r['years'][1]['start_positions']==1 and r['years'][0]['end_nav']==r['years'][1]['start_nav']
assert r['years'][0]['end_cash']==r['years'][1]['start_cash']
assert r['years'][1]['start_holding_codes']==a
assert l[l.side=='BUY'].shares.tolist()==[200,500],l
assert l[l.side=='SELL'].shares.tolist()==[220],l
assert l[l.side=='DIVIDEND'].amount.tolist()==[80.],l
assert l[l.side=='BONUS_LISTED'].shares.tolist()==[20],l
assert not (l[(l.side=='BUY')&(l.symbol==a)].date.iloc[0]==l[l.side=='SELL'].date.iloc[0])
assert (eq.cash>=0).all()
r2,eq2,l2,_,_=run(FakeSource(raise_source=True))
assert not r2['complete'] and r2['unresolved']['symbol']==a and 'source request failed' in r2['unresolved']['reason']
assert eq2.equity.tolist()==[10000.] and l2.empty
r_missing,eq_missing,l_missing,_,_=run(FakeSource(missing=True))
assert r_missing['complete'] and r_missing['blocked']['prior_missing_verified_source']==1
assert not (l_missing.symbol==a).any()
# A valid rank file with no positive selection is genuine cash, not missing source.
n=sig.copy();n['score']=-1
r3,eq3,l3,_,_=run(FakeSource(missing=True),n)
assert r3['complete'] and r3['equity']==10000. and r3['orders']==0 and r3['signal_stats']['no_eligible_ranked_selection']==2
# Same-day/future decision dates are prohibited, not silently corrected.
bad=sig.copy();bad.loc[0,'signal_date']=bad.loc[0,'trade_date']
try:run(FakeSource(),bad);raise AssertionError('same-session leakage accepted')
except ValueError as ex:assert 'signal_date' in str(ex)
# Historical stamp duties both sides then sell only.
assert fee('BUY',1000,10,D('2008-04-23'))==40.2
assert fee('BUY',1000,10,D('2008-04-24'))==20.2
assert fee('BUY',1000,10,D('2008-09-19'))==10.2
assert fee('SELL',1000,10,D('2008-09-19'))==20.2
assert fee('SELL',1000,10,D('2023-08-28'))==15.1
# Exact two-record dedupe requires source metadata distinguishing preliminary vs approved.
import json
class MockDB:
    def __init__(self,raw):self.raw=raw
    def execute(self,*args):return self
    def fetchone(self):return (json.dumps(self.raw),)
class DuplicateSource(FakeSource):
    def __init__(self,ambiguous=False):
        super().__init__();self.correction_events={}
        draft=dict(code='sh.600001',dividAgmPumDate='',dividPlanDate='',dividPlanAnnounceDate='2019-08-30')
        approved=dict(draft,dividAgmPumDate='2019-12-02',dividPlanDate='2019-12-20')
        if ambiguous:draft=dict(approved)
        self.db=MockDB([draft,approved])
    def get(self,s,y):
        bars,actions=super().get(s,y)
        return bars,[dict(self.action,id=0),dict(self.action,id=1)] if actions else []
dup=DuplicateSource()
assert len(dup.actions_for_record(a,cal[2]))==1 and len(dup.correction_events)==1
r4,eq4,l4,_,_=run(dup)
assert r4['complete'] and r4['equity']==r['equity']
ambiguous=DuplicateSource(ambiguous=True)
assert len(ambiguous.actions_for_record(a,cal[2]))==2 and not ambiguous.correction_events
print(r['years']);print(l.to_string(index=False));print('ALL SYNTHETIC TESTS PASS')
json_write(Path(__file__).resolve().parent/'synthetic_test.json',dict(pass_=True,tests=['continuous cross-year holdings, cash and NAV','cross-year dividends and shares','T+1 and nonnegative cash','missing-source rollback vs valid cash','same-session signal rejection','historical stamp fees','exact preliminary/approved duplicate; ambiguous pair not deduped'],equity=r['equity'],years=r['years']))
