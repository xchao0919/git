"""Independent BaoStock-backed historical replay; never a broker order."""
from pathlib import Path
import os, sys, sqlite3, json, time, math, re, bisect, argparse, html
from decimal import Decimal, ROUND_HALF_UP
from collections import Counter
import pandas as pd
import numpy as np
import baostock as bs
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
OLD=ROOT/'overnight'
OUT=ROOT/'execution_v2'
OUT.mkdir(exist_ok=True)
YEARS=[2026,2025,2024,2022,2020,2018,2015,2012]
CAPS=[5000,10000,15000,20000]
FIELDS='date,code,open,high,low,close,preclose,volume,tradestatus,isST'
CAL=pd.DatetimeIndex(pd.read_csv(BASE/'market'/'historical_qlib'/'calendars'/'day.txt',header=None)[0])
CAL=CAL.union(pd.DatetimeIndex([pd.Timestamp('2026-12-31')]))
archive=pd.read_csv(BASE/'market'/'historical_qlib'/'instruments'/'all.txt',sep='\t',header=None,names=['sym','start','end'])
START=pd.to_datetime(archive.groupby('sym').start.min()).to_dict()
def tick(x):return float(Decimal(str(x)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
def fee(side,q,p,date):
 v=q*p
 # Broker commission and slippage are explicitly scenario assumptions; stamp duty historical.
 stamp=(.0005 if date>=pd.Timestamp('2023-08-28') else .001) if side=='SELL' else 0
 transfer=.00001 if date>=pd.Timestamp('2022-04-29') else .00002
 return tick(max(5,v*.0003)+v*(stamp+transfer+.0005))
def board(s):
 if s.startswith(('SH600','SH601','SH603','SH605','SZ000','SZ001','SZ002','SZ003')):return 'main'
 if s.startswith(('SZ300','SZ301')):return 'gem'
 if s.startswith(('SH688','SH689')):return 'star'
 return 'unsupported'
def limit(s,day,st):
 b=board(s)
 if b=='star' or (b=='gem' and day>=pd.Timestamp('2020-08-24')):return .20
 return .05 if st and day<pd.Timestamp('2026-07-06') else .10
def round_lot(s):return 200 if board(s)=='star' else 100
def fill_price(b,s,day,side):
 if b is None:return None,'missing_bar'
 if b['status']!=1:return None,'suspension'
 if b['st'] not in (0,1):return None,'unknown_ST'
 if side=='BUY' and b['st']==1:return None,'ST'
 p=b['open'];ref=b['preclose']
 if min(p,ref,b['volume'])<=0:return None,'no_open_trade'
 lim=limit(s,day,b['st']);up=tick(ref*(1+lim));down=tick(ref*(1-lim))
 if p<down-.005 or p>up+.005:return None,'special_or_price_mismatch'
 if side=='BUY' and p>=up-.005:return None,'upper_limit'
 if side=='SELL' and p<=down+.005:return None,'lower_limit'
 return p,''
def save(name,obj):
 p=OUT/name;t=p.with_suffix('.tmp');t.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8');t.replace(p)
def progress(**kw):
 save('progress.json',{'time':pd.Timestamp.now().isoformat(),**kw});print(kw,flush=True)
def number(x,default=0.):
 try:
  n=float(x);return n if math.isfinite(n) else default
 except (TypeError,ValueError):return default
def dateval(x):
 try:return pd.Timestamp(x) if re.fullmatch(r'\d{4}-\d{2}-\d{2}',str(x)) else None
 except ValueError:return None
class Data:
 def __init__(self):
  self.db=sqlite3.connect(OUT/'verified_source.sqlite');self.db.execute('pragma journal_mode=WAL')
  self.db.execute('create table if not exists cache(symbol text,year int,bars text,dividends text,primary key(symbol,year))')
  self.mem={};self.requests=0;self.new=0
 def login(self):
  r=bs.login()
  if r.error_code!='0':raise RuntimeError('BaoStock login '+str(r.error_code))
 def call(self,fn,**kwargs):
  for i in range(2):
   try:
    self.requests+=1
    r=fn(**kwargs)
    if r.error_code!='0':raise RuntimeError('BaoStock query '+str(r.error_code))
    out=r.get_data()
    if r.error_code!='0':raise RuntimeError('BaoStock retrieval '+str(r.error_code))
    time.sleep(.16)
    return out.to_dict('records')
   except Exception:
    if i:raise
    time.sleep(2);self.login()
 def get(self,s,y):
  key=(s,y)
  if key in self.mem:return self.mem[key]
  old=self.db.execute('select bars,dividends from cache where symbol=? and year=?',key).fetchone()
  if old:raw,div=map(json.loads,old)
  else:
   code=s[:2].lower()+'.'+s[2:]
   # One preceding trading day/registration window; chronological use enforced below.
   raw=self.call(bs.query_history_k_data_plus,code=code,fields=FIELDS,start_date=f'{y-1}-12-01',end_date=f'{y}-12-31',frequency='d',adjustflag='3')
   div=self.call(bs.query_dividend_data,code=code,year=str(y),yearType='operate')
   # Validate source row identity and price semantics before caching.
   if any(x.get('code')!=code for x in raw+div):raise ValueError('wrong source symbol')
   if len({x.get('date') for x in raw})!=len(raw):raise ValueError('duplicate dates')
   with self.db:self.db.execute('insert or replace into cache values(?,?,?,?)',(s,y,json.dumps(raw),json.dumps(div)))
   self.new+=1
   if self.new%25==0:print('source cached',self.new,'symbol-years; requests',self.requests,flush=True)
  bars={}
  for x in raw:
   d=dateval(x.get('date'))
   if d is None:continue
   b={k:number(x.get(k)) for k in ('open','high','low','close','preclose','volume')}
   b['status']=int(number(x.get('tradestatus'),-1));b['st']=int(number(x.get('isST'),-1))
   if b['status']==1 and (b['close']<=0 or b['open']<=0 or b['high']<max(b['open'],b['close'])-.01 or b['low']>min(b['open'],b['close'])+.01):
    b['status']=-1
   bars[d]=b
  actions=[]
  for i,x in enumerate(div):
   ex=dateval(x.get('dividOperateDate'));reg=dateval(x.get('dividRegistDate'))
   if ex is None or ex.year!=y:continue
   cash=number(x.get('dividCashPsBeforeTax'));shares=number(x.get('dividStocksPs'))+number(x.get('dividReserveToStockPs'))
   actions.append({'id':i,'reg':reg,'ex':ex,'pay':dateval(x.get('dividPayDate')),'list':dateval(x.get('dividStockMarketDate')),'cash':cash,'shares':shares})
  self.mem[key]=(bars,actions);return self.mem[key]
 def close(self):self.db.close();bs.logout()
def risk_history():
 with sqlite3.connect('file:'+str((ROOT/'public_events.sqlite').as_posix())+'?mode=ro',uri=True) as c:
  a=c.execute("SELECT code,available,title FROM announcements WHERE id IN (SELECT id FROM event_tags WHERE kind IN ('risk','delist')) ORDER BY available,id").fetchall()
  good=set(c.execute("SELECT kind,scope FROM coverage WHERE complete=1").fetchall())
 events={}
 for code,d,t in a:
  if d and t:events.setdefault(code,[]).append((pd.Timestamp(d),t))
 return events,good
EVENTS,GOOD=risk_history()
def risk(s,d):
 # Only events disclosed before this session. Source keywords not a definitive exchange ST record.
 w=EVENTS.get(s[-6:],[])
 recent=[(x,t) for x,t in w if d-pd.Timedelta(days=90)<=x<d]
 months=pd.period_range(d-pd.Timedelta(days=90),d-pd.Timedelta(days=1),freq='M')
 if not all((k,str(m)) in GOOD for m in months for k in ('risk','delist')):return True
 # Avoid purchasing on a recent risk warning. Prior notices are not a complete official status record.
 return bool(recent)
def replay(data,y,cap,variant):
 sig=pd.read_parquet(OLD/f'{y}_{variant}_signals.parquet')
 sig={d:x.sort_values(['score','instrument'],ascending=[False,True],kind='stable') for d,x in sig.groupby('trade_date')}
 days=CAL[CAL.year==y]; cash=float(cap);h={};desired=[];pending=set();entitlements=[];recorded=set()
 ledger=[];curve=[(pd.Timestamp(f'{y}-01-01'),cash,cash,0)];reason=Counter();corp=0;cost=0.;stale=0;mark_discrepancies=0;lookup=0;unresolved=None
 def b(s,d):return data.get(s,y)[0].get(d)
 def value():return cash+sum(p['qty']*p['mark'] for p in h.values())+sum(e['cash_due']+e['shares_due']*e['mark'] for e in entitlements if e['active'])
 def stop(d,s,msg):
  return {'date':str(d.date()),'symbol':s,'reason':msg}
 for day in days:
  prev=CAL[CAL.get_loc(day)-1]
  # Corporate actions already earned at record date: cash only usable on pay date; shares only saleable on listing date.
  for e in entitlements:
   if not e['active'] and e['ex']==day:e['active']=True;corp+=1
   if not e['active']:continue
   if e['cash_due'] and e['pay'] is not None and day>=e['pay']:
    cash=tick(cash+e['cash_due']);ledger.append((day,e['symbol'],'DIVIDEND',0,0,e['cash_due']));e['cash_due']=0.
   if e['shares_due'] and e['list'] is not None and day>=e['list']:
    ss=e['symbol'];p=h.setdefault(ss,{'qty':0,'buy':day,'mark':e['mark'],'last':None,'missing':0})
    p['qty']+=e['shares_due'];p['buy']=day;e['shares_due']=0
  # Audit previous last close vs disclosed ex-right preclose; halt instead of fabricating shares/cash.
  for s,p in list(h.items()):
   raw=b(s,day)
   if raw is None or raw['close']<=0:
    p['missing']+=1;stale+=1
    if p['missing']>20:unresolved=stop(day,s,'missing quote >20 sessions; possible delisting');break
    continue
   p['missing']=0
   last=p.get('last')
   if raw['status']==1 and last is not None and raw['preclose']>0 and abs(raw['preclose']-last)>.011:
    matching=[e for e in entitlements if e['symbol']==s and e['ex']==day]
    if not matching:
     unresolved=stop(day,s,'unexplained ex-right preclose; no verified distribution record');break
    gross=sum(e['gross_per_share'] for e in matching);ratio=sum(e['ratio'] for e in matching)
    exref=(last-gross)/(1+ratio)
    if abs(raw['preclose']-exref)>max(.025,abs(exref)*.001):
     unresolved=stop(day,s,'ex-right reference does not reconcile with disclosed dividend');break
  if unresolved:break
  # Weekly decisions from prior-day scores only; assume mainboard access unless separately tested.
  budget=curve[-1][1]*.30
  if day in sig:
   desired=[]
   for r in sig[day].itertuples(index=False):
    if r.score<=0:break
    s=r.instrument
    if board(s)!='main':continue
    start=START.get(s)
    if start is None or (prev-start).days<35 or risk(s,day):continue
    # Not selecting using today's opening or full-day data. Initial cheap screen from frozen signal.
    if r.raw_close*100+5>budget:continue
    before=b(s,prev);lookup+=1
    if before is None or before['status']!=1 or before['st']!=0 or before['close']*100+5>budget:continue
    if abs(before['close']/max(float(r.raw_close),.01)-1)>.01:mark_discrepancies+=1
    desired.append(s)
    if len(desired)==3:break
   pending.update(s for s in h if s not in desired)
  # Known risk/ST forces exit as soon as possible, not just at weekly rebalance.
  for s in h:
   raw=b(s,day)
   if risk(s,day) or (raw is not None and raw['st']==1):pending.add(s)
  for s in list(sorted(pending)):
   if s not in h:pending.discard(s);continue
   p=h[s]
   if day<=p['buy']:reason['T1']+=1;continue
   price,why=fill_price(b(s,day),s,day,'SELL')
   if price is None:reason['sell_'+why]+=1;continue
   q=p['qty'];f=fee('SELL',q,price,day);cash=tick(cash+q*price-f);cost+=f;ledger.append((day,s,'SELL',q,price,f));del h[s];pending.discard(s)
  if day in sig:
   for s in desired:
    occupied=set(h)|{e['symbol'] for e in entitlements if e['shares_due']>0}
    if s in occupied or s in pending or len(occupied)>=3:continue
    price,why=fill_price(b(s,day),s,day,'BUY')
    if price is None:reason['buy_'+why]+=1;continue
    before=b(s,prev)
    if before is None:reason['buy_missing_prior']+=1;continue
    # Size using prior volume, not current full-day liquidity; no leverage.
    q=min(int(budget//(price*100))*100,int(before['volume']*.005//100)*100)
    while q>0 and (q*price+fee('BUY',q,price,day)>min(budget,cash)):q-=100
    if q<=0:reason['buy_cash_or_lot']+=1;continue
    f=fee('BUY',q,price,day);cash=tick(cash-q*price-f);cost+=f;h[s]={'qty':q,'buy':day,'mark':price,'last':None,'missing':0};ledger.append((day,s,'BUY',q,price,f))
  # Track marks and record-date entitlements using actual position at end of this session.
  for s,p in h.items():
   raw=b(s,day)
   if raw is not None and raw['close']>0:
    p['mark']=raw['close']
    if raw['status']==1:p['last']=raw['close']
   for a in data.get(s,y)[1]:
    if a['reg']!=day or (s,a['id']) in recorded:continue
    if a['cash']<0 or a['shares']<0 or (a['cash'] and (a['pay'] is None or a['pay']<a['ex'])) or (a['shares'] and (a['list'] is None or a['list']<a['ex'])):
     unresolved=stop(day,s,'corporate action missing settlement fields');break
    qty=p['qty']*a['shares']
    if abs(qty-round(qty))>1e-5:
     unresolved=stop(day,s,'fractional stock entitlement requires actual settlement');break
    if a['ex']<=day:
     unresolved=stop(day,s,'invalid record/ex-date order');break
    # Conservative flat 20% dividend tax haircut, explicitly an assumption (not historical tax calculation).
    e=dict(symbol=s,ex=a['ex'],pay=a['pay'],list=a['list'],cash_due=tick(p['qty']*a['cash']*.8),shares_due=int(round(qty)),gross_per_share=a['cash'],ratio=a['shares'],mark=p['mark'],active=False)
    entitlements.append(e);recorded.add((s,a['id']))
   if unresolved:break
  if unresolved:break
  for e in entitlements:
   raw=b(e['symbol'],day)
   if raw is not None and raw['close']>0:e['mark']=raw['close']
  assert cash>=-.01 and all(p['qty']>0 for p in h.values())
  curve.append((day,tick(value()),cash,len(h)))
 frame=pd.DataFrame(curve,columns=['date','equity','cash','positions'])
 base=f'{y}_{variant}_{cap}'
 frame.to_csv(OUT/(base+'_equity.csv'),index=False)
 pd.DataFrame(ledger,columns=['date','symbol','side','shares','price','amount_or_fee']).to_csv(OUT/(base+'_ledger.csv'),index=False)
 old=json.loads((OLD/(base+'_metrics.json')).read_text(encoding='utf-8'))
 result={'year':y,'variant':variant,'capital':cap,'last_valid_day':str(frame.date.iloc[-1].date()),'complete':unresolved is None,'unresolved':unresolved,'equity':float(frame.equity.iloc[-1]),'return_pct':float((frame.equity.iloc[-1]/cap-1)*100),'drawdown_pct':float((frame.equity/frame.equity.cummax()-1).min()*100),'fees':tick(cost),'orders':sum(r[2] in ('BUY','SELL') for r in ledger),'corporate_actions':corp,'missing_holding_days':stale,'blocked':dict(reason),'prior_price_disagreements':mark_discrepancies,'candidate_checks':lookup,'old_return':old['return_pct'],'curve':[[str(d.date()),float(v)] for d,v in frame[['date','equity']].itertuples(index=False,name=None)]}
 save(base+'_result.json',result)
 return result
def report():
 rows=[json.loads(p.read_text(encoding='utf-8')) for p in OUT.glob('*_result.json')]
 rows.sort(key=lambda x:(-x['year'],x['variant'],x['capital']))
 meta=json.loads((OUT/'progress.json').read_text(encoding='utf-8')) if (OUT/'progress.json').exists() else {}
 # All labels and presentation are anonymous.
 tr=''.join(f"<tr><td>{r['year']}</td><td>{'行情+资讯' if r['variant']=='public' else '纯行情'}</td><td>{r['capital']:,}</td><td>{r['last_valid_day']}</td><td>{'全年完成' if r['complete'] else '提前停止'}</td><td>{r['equity']:,.2f}</td><td>{r['return_pct']:+.2f}%</td><td>{r['drawdown_pct']:+.2f}%</td><td>{r['fees']:,.2f}</td><td>{r['orders']}</td><td>{r['corporate_actions']}</td><td>{r['old_return']:+.2f}%</td><td>{html.escape(str(r['unresolved'] or '—'))}</td></tr>" for r in rows)
 charts=json.dumps([{'year':r['year'],'variant':r['variant'],'capital':r['capital'],'curve':r['curve'],'complete':r['complete']} for r in rows],ensure_ascii=False).replace('</','<\\/')
 page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QuantLab | 成交修正</title><style>body{background:#0b101b;color:#eaf3ff;font:14px "Microsoft YaHei",sans-serif;padding:24px;margin:auto;max-width:1320px}h1{font-size:28px}p{line-height:1.7;color:#9fb1c6}section{padding:18px;background:#151e2c;border:1px solid #283951;border-radius:14px;margin:16px 0}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}td,th{padding:10px;text-align:left;border-bottom:1px solid #283951}a{color:#71aaff}select{padding:8px;color:#eaf3ff;background:#172334}svg{width:100%;height:auto;background:#101827}</style><h1>QuantLab · 成交与公司行为校正</h1><p>固定原模型评分，独立历史复盘；不接入证券账户。旧报告保留，新的诊断使用 BaoStock 沪深主板不复权行情、实际前收盘价、ST、停牌状态及分红送转字段。不把北交所和创业板/科创板权限假设为已开通。</p><section><b>注意：</b>开盘是否能成交仍是保守日线估计：按照历史交易规则计算涨跌停价，无法验证真实盘口排队。分红按公开登记/除权/到账时间处理，20%税款折减仅为保守假设；手续费与滑点亦为模型假设。未核对公司行为或缺报价时停止该账户，提前停止的净值不是全年收益。财报历史版本、实际涨跌停档位与完整退市清算仍未验证。旧版为全市场，不能把宇宙差异和收益差异完全归因于修复。</section><section><h2>复盘状态</h2><p>'''+html.escape(str(meta.get('stage','preparing')))+f" · 已保存 {len(rows)} 组 / 64组</p><label>年份 <select id='y'></select></label> <label>本金 <select id='c'><option>5000</option><option selected>10000</option><option>15000</option><option>20000</option></select></label><svg id='plot' viewBox='0 0 900 280'></svg><p>蓝线：纯行情；绿线：资讯增强。提前结束的线仅显示已核算区间。</p></section><section><h2>逐组结果</h2><div class='scroll'><table><thead><tr><th>年</th><th>模型</th><th>本金</th><th>有效截止</th><th>状态</th><th>净值</th><th>收益</th><th>回撤</th><th>费用</th><th>订单</th><th>公司行为</th><th>旧全市场全年收益</th><th>未解决事项</th></tr></thead><tbody>{tr}</tbody></table></div></section><p><a href='../overnight_report.html'>原长周期报告</a></p>"+'''
<script>const C='''+charts+''';const y=document.getElementById('y'),c=document.getElementById('c');for(const a of [...new Set(C.map(r=>r.year))])y.add(new Option(a,a));function plot(){const ls=C.filter(r=>r.year==y.value&&r.capital==c.value),s=document.getElementById('plot');if(!ls.length){s.innerHTML='';return}const all=ls.flatMap(r=>r.curve.map(q=>q[1])),lo=Math.min(...all)*.98,hi=Math.max(...all)*1.02,t0=Date.parse(y.value+'-01-01'),t1=Date.parse(y.value+'-12-31');let g='';for(let i=0;i<5;i++){let z=20+55*i;g+='<line stroke="#283951" x1="65" x2="885" y1="'+z+'" y2="'+z+'"/><text x="5" y="'+(z+4)+'" fill="#9fb1c6" font-size="12">'+(hi-(hi-lo)*i/4).toFixed(0)+'</text>'}for(const r of ls){let p=r.curve.map(q=>(65+820*(Date.parse(q[0])-t0)/(t1-t0))+','+(20+220*(hi-q[1])/(hi-lo||1))).join(' ');g+='<polyline points="'+p+'" stroke="'+(r.variant==='public'?'#53e6bf':'#71aaff')+'" stroke-width="2.5" fill="none"/>'}s.innerHTML=g}y.onchange=c.onchange=plot;plot();</script></html>'''
 p=OUT/'execution_report.html';temp=p.with_suffix('.tmp');temp.write_text(page,encoding='utf-8');temp.replace(p)
 # Link only, preserve existing results, do not edit the live account.
 orig=ROOT/'overnight_report.html'
 if orig.exists():
  text=orig.read_text(encoding='utf-8')
  if 'execution_v2/execution_report.html' not in text:
   text=text.replace('<main>','<main><p><a href="execution_v2/execution_report.html">成交与公司行为修正（新版诊断） ↗</a></p>',1)
   temp=orig.with_suffix('.tmp');temp.write_text(text,encoding='utf-8');temp.replace(orig)
def selftest():
 d=pd.Timestamp('2026-07-07');b={'status':1,'st':0,'open':11.,'preclose':10.,'volume':10000}
 assert fill_price(b,'SH600001',d,'BUY')[0] is None
 assert fill_price(b,'SH600001',d,'SELL')[0]==11
 b['open']=9.
 assert fill_price(b,'SH600001',d,'SELL')[0] is None
 assert fill_price(b,'SH600001',d,'BUY')[0]==9
 b['status']=0;assert fill_price(b,'SH600001',d,'BUY')[0] is None
 assert limit('SH600001',pd.Timestamp('2026-07-03'),1)==.05
 assert limit('SH600001',d,1)==.10
 assert fee('SELL',1000,10,pd.Timestamp('2022-01-01'))>fee('SELL',1000,10,d)
 print('unit tests passed',flush=True)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--year',type=int,nargs='+',default=YEARS);ap.add_argument('--test',action='store_true');ap.add_argument('--one',action='store_true');args=ap.parse_args()
 selftest()
 if args.test:return
 data=Data();data.login()
 try:
  for y in args.year:
   for variant in ('public','price'):
    for cap in (10000,5000,15000,20000):
     name=f'{y}_{variant}_{cap}_result.json'
     if (OUT/name).exists():continue
     progress(stage='replaying',year=y,variant=variant,capital=cap,source_cached=data.db.execute('select count(*) from cache').fetchone()[0]);report()
     r=replay(data,y,cap,variant)
     progress(stage='result_saved',year=y,variant=variant,capital=cap,complete=r['complete'],return_pct=r['return_pct']);report()
     if args.one:return
  progress(stage='complete',results=len(list(OUT.glob('*_result.json'))));report()
 except Exception as e:
  progress(stage='stopped',error=type(e).__name__,message=str(e)[:180]);report();raise
 finally:data.close()
if __name__=='__main__':main()

