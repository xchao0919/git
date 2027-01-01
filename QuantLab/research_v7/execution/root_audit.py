"""Independent accounting and source-fill audit of a V6 continuous replay."""
import argparse,json,sqlite3,math,hashlib
from pathlib import Path
from collections import Counter,defaultdict
from functools import lru_cache
from decimal import Decimal,ROUND_HALF_UP
import pandas as pd
HERE=Path(__file__).resolve().parent
def tick(x):return float(Decimal(str(x)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
def fee(side,amount,d):
    stamp=.003 if d<'2008-04-24' else .001 if d<'2008-09-19' else (.0005 if d>='2023-08-28' else .001) if side=='SELL' else 0.
    transfer=.00001 if d>='2022-04-29' else .00002
    return tick(max(5,amount*.0003)+amount*(stamp+transfer+.0005))
def audit(out,cache,signals):
    result=json.loads((out/'result.json').read_text('utf8'));eq=pd.read_csv(out/'equity.csv').fillna('')
    ledger=pd.read_csv(out/'ledger.csv').fillna('')
    db=cache/'verified_source.sqlite'
    wal=Path(str(db)+'-wal')
    assert not wal.exists() or wal.stat().st_size==0,'audit requires a committed cache'
    c=sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True)
    @lru_cache(maxsize=128)
    def source(s,y):
        x=c.execute('select bars from cache where symbol=? and year=?',(s,y)).fetchone()
        return {b['date']:b for b in json.loads(x[0])} if x else {}
    df=pd.read_parquet(signals,columns=['trade_date','instrument','score']).copy()
    df['trade_date']=pd.to_datetime(df.trade_date).dt.strftime('%Y-%m-%d')
    positives=set(tuple(x) for x in df[df.score>result['config']['score_floor']][['trade_date','instrument']].itertuples(index=False,name=None))
    bydate={str(d)[:10]:x for d,x in ledger.groupby('date',sort=False)}
    cash=result['starting_capital'];hold=Counter();last_buys={};checks=Counter();errs=[]
    for row in eq.itertuples(index=False):
        d=str(row.date)[:10];orders=0;daily_risk_exits=set()
        try:
            for t in bydate.get(d,pd.DataFrame()).itertuples(index=False):
                s=t.symbol;side=t.side;qty=int(t.shares)
                if side in ('BUY','SELL'):
                    assert qty>0 and abs(t.amount-qty*t.price)<.011
                    assert t.fee==fee(side,t.amount,d)
                    bar=source(s,int(d[:4])).get(d)
                    assert bar and float(bar['open'])==t.price and bar['tradestatus']=='1' and float(bar['volume'])>0
                    assert float(bar['preclose'])>0
                    limit=.05 if bar['isST']=='1' and d<'2026-07-06' else .10
                    if side=='BUY':
                        assert bar['isST']=='0' and t.price<tick(float(bar['preclose'])*(1+limit))-.005
                        assert (d,s) in positives and qty%100==0 and s not in daily_risk_exits
                        hold[s]+=qty;cash=tick(cash-t.amount-t.fee);last_buys[s]=d
                    else:
                        assert t.price>tick(float(bar['preclose'])*(1-limit))+.005 and hold[s]>=qty and last_buys.get(s,'')!=d
                        hold[s]-=qty;cash=tick(cash+t.amount-t.fee)
                        if set(str(t.reason).split(','))-{'rebalance'}:daily_risk_exits.add(s)
                    orders+=1;checks['source_open_order_checks']+=1
                elif side=='DIVIDEND':
                    cash=tick(cash+t.amount);checks['cash_dividends']+=1
                elif side=='BONUS_LISTED':
                    hold[s]+=qty;checks['stock_bonus_listings']+=1
                elif side!='RIGHTS_WAIVED':raise AssertionError('unknown side '+side)
            assert cash>=-.01 and abs(cash-row.cash)<.011 and orders==int(row.orders)
            now=sorted(s for s,q in hold.items() if q>0)
            assert len(now)==row.positions and ','.join(now)==row.holding_codes and min(hold.values(),default=0)>=0
            checks['daily_cash_holdings']+=1
        except Exception as ex:errs.append({'date':d,'error':repr(ex)})
    assert str(eq.date.iloc[-1])[:10]==result['last_valid_day']
    if len(ledger):assert str(ledger.date.max())[:10]<=result['last_valid_day']
    assert abs(float(eq.equity.iloc[-1])-result['equity'])<.011
    assert abs(float(eq.cash.iloc[-1])-result['final_cash'])<.011
    assert {s:q for s,q in hold.items() if q>0}=={s:p['qty'] for s,p in result['final_holdings'].items()}
    assert sum(eq.orders)==result['orders']
    assert abs((eq.equity/eq.equity.cummax()-1).min()*100-result['drawdown_pct'])<1e-8
    prior=result['starting_capital'];prior_positions=0;prior_cash=prior
    for year in result['years']:
        assert abs(year['start_nav']-prior)<.011 and year['start_positions']==prior_positions and abs(year['start_cash']-prior_cash)<.011
        assert abs((year['end_nav']/year['start_nav']-1)*100-year['return_pct'])<1e-10
        prior=year['end_nav'];prior_positions=year['end_positions'];prior_cash=year['end_cash']
        checks['continuous_annual_linkage']+=1
    c.close()
    # Fixed-order cost stress; not an adaptive rerun or claim of executable rebalancing.
    stress={}
    for bps in (5,10):
        extra={str(d)[:10]:sum(tick(x*bps/10000) for x in z[z.side.isin(['BUY','SELL'])].amount)
               for d,z in ledger.groupby('date')}
        total=pd.Series([extra.get(str(d)[:10],0.) for d in eq.date]).cumsum()
        stressed=eq.equity.astype(float)-total
        cash_stress=eq.cash.astype(float)-total
        stress[str(bps)]=dict(added_cost=tick(float(total.iloc[-1])),ending_nav=tick(float(stressed.iloc[-1])),
                             return_pct=(float(stressed.iloc[-1])/result['starting_capital']-1)*100,
                             max_drawdown_pct=float((stressed/stressed.cummax()-1).min()*100),
                             minimum_adjusted_cash=tick(float(cash_stress.min())),cash_feasible_ledger=bool(cash_stress.min()>=-.01))
    data=dict(pass_=not errs,checks=dict(checks),errors=errs,complete=result['complete'],unresolved=result['unresolved'],
              fixed_order_cost_stress_bps=stress,stress_note='Same realized ledger and quantities; add fees of 5/10 bps on every buy/sell, subtract from NAV/cash. This is not a dynamic rerun or an investable claim.')
    (out/'audit.json').write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf8')
    print(json.dumps(data,ensure_ascii=False))
    assert data['pass_']
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--cache',required=True);p.add_argument('--signals',type=Path,required=True);a=p.parse_args()
    out=(HERE/a.output).resolve();cache=(HERE/a.cache).resolve()
    assert out.is_relative_to(HERE) and cache.is_relative_to(HERE)
    audit(out,cache,a.signals)
