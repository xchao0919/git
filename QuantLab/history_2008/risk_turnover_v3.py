"""Frozen-rank low-turnover and drawdown experiments, no live orders."""
import pathlib,sys,os,math,sqlite3,json,time,argparse,html,statistics,shutil
from pathlib import Path
from collections import Counter
import pandas as pd,numpy as np
import execution_v2 as v
ROOT=v.ROOT;BASE=v.BASE;OLD=v.OLD;EXEC=ROOT/'execution_v2';OUT=ROOT/'risk_turnover_v3'
OUT.mkdir(exist_ok=True);v.OUT=OUT
CAL=v.CAL;START=v.START;YEARS=v.YEARS;CAPS=v.CAPS
tick=v.tick;fee=v.fee;board=v.board;fill_price=v.fill_price;risk=v.risk;save=v.save;progress=v.progress
IDX=pd.read_csv(ROOT/'index_regimes'/'sh000300_daily.csv',parse_dates=['date']).set_index('date').sort_index()
TREND=(IDX['close']>IDX['close'].rolling(120,min_periods=120).mean()).to_dict()
CONFIGS={
 'base':      dict(weeks=1,buffer=0,trend=False,stop=0.,weight=.30),
 'fortnight': dict(weeks=2,buffer=0,trend=False,stop=0.,weight=.30),
 'fourweek':  dict(weeks=4,buffer=0,trend=False,stop=0.,weight=.30),
 'fortnight_shift': dict(weeks=2,phase=1,buffer=0,trend=False,stop=0.,weight=.30),
 'buffer10':  dict(weeks=1,buffer=10,trend=False,stop=0.,weight=.30),
 'trend120':  dict(weeks=1,buffer=0,trend=True, stop=0.,weight=.30),
 'stop15':    dict(weeks=1,buffer=0,trend=False,stop=.15,weight=.30),
 'combined':  dict(weeks=2,buffer=10,trend=True,stop=.15,weight=.20),
 'fourweek_shift1': dict(weeks=4,phase=1,buffer=0,trend=False,stop=0.,weight=.30),
 'fourweek_shift2': dict(weeks=4,phase=2,buffer=0,trend=False,stop=0.,weight=.30),
 'fourweek_shift3': dict(weeks=4,phase=3,buffer=0,trend=False,stop=0.,weight=.30),

}
LABELS={'base':'原修正版（每周）','fortnight':'隔周调仓','fourweek':'四周调仓','fortnight_shift':'隔周调仓（错后一周）','buffer10':'排名前十缓冲','trend120':'指数120日趋势门槛','stop15':'15%回撤后20交易日冷静期','combined':'组合控制','fourweek_shift1':'四周调仓（错后1周）','fourweek_shift2':'四周调仓（错后2周）','fourweek_shift3':'四周调仓（错后3周）'}
ORDER=list(CONFIGS)[1:]
# Keep the previous source cache immutable. Copy once and extend only this experiment's cache.
def initialize():
 target=OUT/'verified_source.sqlite'
 if not target.exists():
  assert not (EXEC/'verified_source.sqlite-wal').exists()
  shutil.copy2(EXEC/'verified_source.sqlite',target)
 save('experiment_design.json',{'frozen_scores':True,'variant':'public','years':YEARS,'capital':CAPS,'rules':CONFIGS,'selection':'seven fixed configurations; after observing original four-week result, three other phase offsets added as exploratory sensitivity, all offsets reported; 2026 already studied','calendar_gate':'previous-session close versus trailing 120-session mean','baseline':'execution_v2 corrected public model','source':'BaoStock and issuer 2024-045 correction'})
class Audited(v.Data):
 def get(self,s,y):
  bars,actions=super().get(s,y)
  if s=='SH600094' and y==2024 and not any(str(a['ex'].date())=='2024-09-11' for a in actions):
   a={'id':1000000,'reg':pd.Timestamp('2024-09-10'),'ex':pd.Timestamp('2024-09-11'),'pay':pd.Timestamp('2024-09-11'),'list':None,'cash':.03,'shares':0.};return bars,actions+[a]
  return bars,actions

def replay(data,y,cap,variant,name):
 cfg=CONFIGS[name]
 sig=pd.read_parquet(OLD/f'{y}_{variant}_signals.parquet')
 sig={d:x.sort_values(['score','instrument'],ascending=[False,True],kind='stable') for d,x in sig.groupby('trade_date')}
 # Predeclared frequency anchored in calendar week ordinal, not realized return.
 sig={d:x for i,(d,x) in enumerate(sorted(sig.items())) if i%cfg['weeks']==cfg.get('phase',0)}
 days=CAL[CAL.year==y]; cash=float(cap);h={};desired=[];pending=set();entitlements=[];recorded=set()
 peak=float(cap);cool_until=-1;triggers=0;gate_days=0;cash_days=0;exposures=[]
 ledger=[];curve=[(pd.Timestamp(f'{y}-01-01'),cash,cash,0)];reason=Counter();corp=0;cost=0.;stale=0;mark_discrepancies=0;lookup=0;unresolved=None
 def b(s,d):return data.get(s,y)[0].get(d)
 def value():return cash+sum(p['qty']*p['mark'] for p in h.values())+sum(e['cash_due']+e['shares_due']*e['mark'] for e in entitlements if e['active'])
 def stop(d,s,msg):
  return {'date':str(d.date()),'symbol':s,'reason':msg}
 for day_i, day in enumerate(days):
  prev=CAL[CAL.get_loc(day)-1]
  prev_equity=curve[-1][1]
  if day_i==cool_until:peak=prev_equity
  peak=max(peak,prev_equity)
  if cfg['stop'] and day_i>=cool_until and prev_equity/peak-1<=-cfg['stop']:
   cool_until=day_i+20;triggers+=1
  # Decision uses the index at previous close; absent/not ready => no entry.
  trend_ok=not cfg['trend'] or bool(TREND.get(prev,False))
  gate=trend_ok and day_i>=cool_until
  if not gate:gate_days+=1;pending.update(h)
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
    matching=[e for e in entitlements if e['symbol']==s and p.get('last_day',day-pd.Timedelta(days=1))<e['ex']<=day]
    if not matching:
     # Verified 2020 Yantian Port rights issuance, optional subscription waived.
     if s=='SZ000088' and day==pd.Timestamp('2020-08-19'):
      ratio=306961747/1942200000
      exref=(last+3.86*ratio)/(1+ratio)
      if abs(raw['preclose']-exref)<=.025:
       corp+=1;ledger.append((day,s,'RIGHTS_WAIVED',0,0,0.));continue
     unresolved=stop(day,s,'unexplained ex-right preclose; no verified distribution record');break
    exref=last
    for ex in sorted({e['ex'] for e in matching}):
     events=[e for e in matching if e['ex']==ex]
     gross=sum(e['gross_per_share'] for e in events);ratio=sum(e['ratio'] for e in events)
     exref=(exref-gross)/(1+ratio)
    if abs(raw['preclose']-exref)>max(.025,abs(exref)*.001):
     unresolved=stop(day,s,'ex-right reference does not reconcile with disclosed dividend');break
  if unresolved:break
  # Weekly decisions from prior-day scores only; assume mainboard access unless separately tested.
  budget=prev_equity*cfg['weight']
  if day in sig and gate:
   desired=[];prelim=[]
   for r in sig[day].itertuples(index=False):
    if r.score<=0:break
    s=r.instrument
    if board(s)!='main':continue
    start=START.get(s)
    if start is None or (prev-start).days<35 or risk(s,day):continue
    # Not selecting using today's opening or full-day data. Initial cheap screen from frozen signal.
    if r.raw_close*100+5>budget and (not cfg['buffer'] or s not in h):continue
    prelim.append(s)
    if cfg['buffer']:
     # Rank-buffer retention uses prior score and prior-day eligibility only.
     if len(prelim)>=cfg['buffer']:break
     continue
    before=b(s,prev);lookup+=1
    if before is None or before['status']!=1 or before['st']!=0 or before['close']*100+5>budget:continue
    if abs(before['close']/max(float(r.raw_close),.01)-1)>.01:mark_discrepancies+=1
    desired.append(s)
    if len(desired)==3:break
   if cfg['buffer']:
    # Avoid churn: retain eligible incumbents among preliminary top ten.
    for s in prelim:
     if s not in h or s in pending:continue
     prior=b(s,prev);lookup+=1
     if prior is not None and prior['status']==1 and prior['st']==0:desired.append(s)
     if len(desired)==3:break
    # Fill vacancies from the same ranking buffer, never future opening price.
    for s in prelim:
     if len(desired)==3:break
     if s in desired or s in pending:continue
     prior=b(s,prev);lookup+=1
     if prior is None or prior['status']!=1 or prior['st']!=0 or prior['close']*100+5>budget:continue
     desired.append(s)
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
  if day in sig and gate:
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
    if raw['status']==1:p['last']=raw['close'];p['last_day']=day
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
  if not h:cash_days+=1
  exposures.append(1-cash/max(value(),.01))
 frame=pd.DataFrame(curve,columns=['date','equity','cash','positions'])
 base=f'{y}_{variant}_{cap}_{name}'
 frame.to_csv(OUT/(base+'_equity.csv'),index=False)
 pd.DataFrame(ledger,columns=['date','symbol','side','shares','price','amount_or_fee']).to_csv(OUT/(base+'_ledger.csv'),index=False)
 old=json.loads((EXEC/(f'{y}_{variant}_{cap}_result.json')).read_text(encoding='utf-8'))
 result={'year':y,'variant':variant,'capital':cap,'last_valid_day':str(frame.date.iloc[-1].date()),'complete':unresolved is None,'unresolved':unresolved,'equity':float(frame.equity.iloc[-1]),'return_pct':float((frame.equity.iloc[-1]/cap-1)*100),'drawdown_pct':float((frame.equity/frame.equity.cummax()-1).min()*100),'fees':tick(cost),'orders':sum(r[2] in ('BUY','SELL') for r in ledger),'corporate_actions':corp,'missing_holding_days':stale,'blocked':dict(reason),'prior_price_disagreements':mark_discrepancies,'candidate_checks':lookup,'old_return':old['return_pct'],'strategy':name,'config':cfg,'risk_triggers':triggers,'gate_days':gate_days,'cash_days':cash_days,'mean_invested_pct':float(np.mean(exposures)*100) if exposures else 0.,'turnover_multiple':sum(q*price for _,_,side,q,price,_ in ledger if side in ('BUY','SELL'))/cap,'old_drawdown':old['drawdown_pct'],'old_fees':old['fees'],'old_orders':old['orders'],'curve':[[str(d.date()),float(v)] for d,v in frame[['date','equity']].itertuples(index=False,name=None)]}
 save(base+'_result.json',result)
 return result


def report():
 base=[json.loads((EXEC/f'{y}_public_{c}_result.json').read_text(encoding='utf-8')) for y in YEARS for c in CAPS]
 rows=[json.loads(p.read_text(encoding='utf-8')) for p in OUT.glob('*_public_*_result.json') if not p.name.endswith('_base_result.json')]
 rows.sort(key=lambda r:(r['year'],r['capital'],r['strategy']),reverse=True)
 base_map={(r['year'],r['capital']):r for r in base}
 for r in base:
  r['strategy']='base';r['old_return']=r['return_pct'];r['old_drawdown']=r['drawdown_pct'];r['old_orders']=r['orders'];r['old_fees']=r['fees']
 def mean(a):return statistics.mean(a) if a else 0
 def fmt(v):return f'{v:+.2f}%'
 def group(name):
  rs=[r for r in rows if r['strategy']==name];q=[r for r in rs if r['complete']]
  bs=[base_map[r['year'],r['capital']] for r in q]
  return (f"<tr><td>{LABELS[name]}</td><td>{len(q)}/{32}</td><td>{sum(r['return_pct']>0 for r in q)}/{len(q)}</td><td>{fmt(mean([r['return_pct'] for r in q])) if q else '—'}</td><td>{fmt(mean([r['return_pct']-b['return_pct'] for r,b in zip(q,bs)])) if q else '—'}</td><td>{fmt(mean([r['drawdown_pct'] for r in q])) if q else '—'}</td><td>{mean([r['fees'] for r in q]):,.0f}</td><td>{mean([r['orders'] for r in q]):.1f}</td><td>{mean([r['cash_days'] for r in q]):.1f}</td></tr>")
 summary=f"<tr><td>{LABELS['base']}</td><td>32/32</td><td>{sum(r['return_pct']>0 for r in base)}/32</td><td>{fmt(mean([r['return_pct'] for r in base]))}</td><td>—</td><td>{fmt(mean([r['drawdown_pct'] for r in base]))}</td><td>{mean([r['fees'] for r in base]):,.0f}</td><td>{mean([r['orders'] for r in base]):.1f}</td><td>—</td></tr>"+''.join(group(n) for n in ORDER)
 tr=''.join(f"<tr data-y='{r['year']}' data-c='{r['capital']}'><td>{r['year']}</td><td>{r['capital']:,}</td><td>{LABELS[r['strategy']]}</td><td>{'全年完成' if r['complete'] else '提前停止 '+html.escape(str(r.get('unresolved')))}</td><td>{r['equity']:,.2f}</td><td>{fmt(r['return_pct'])}</td><td>{fmt(r['drawdown_pct'])}</td><td>{r['fees']:,.2f}</td><td>{r['orders']}</td><td>{r.get('cash_days','—')}</td><td>{r.get('risk_triggers','—')}</td><td>{r.get('corporate_actions','—')}</td></tr>" for r in base+rows)
 charts=json.dumps([{'y':r['year'],'c':r['capital'],'s':r['strategy'],'curve':r['curve'],'complete':r['complete']} for r in base+rows],ensure_ascii=False).replace('</','<\\/')
 for y in YEARS:
  ix=IDX.loc[IDX.index.year==y,'close'];prior=IDX.loc[IDX.index<pd.Timestamp(f'{y}-01-01'),'close']
  if len(ix) and len(prior):
   for c in CAPS:
    pass
 status=json.loads((OUT/'progress.json').read_text(encoding='utf-8')) if (OUT/'progress.json').exists() else {}
 page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QuantLab | 换手与风险控制</title><style>body{background:#0b101b;color:#eaf3ff;font:14px "Microsoft YaHei",Arial,sans-serif;padding:20px;margin:auto;max-width:1300px}section{padding:16px;background:#151e2c;border:1px solid #283951;border-radius:14px;margin:16px 0}p{line-height:1.65;color:#a6b9ce}table{border-collapse:collapse;width:100%;white-space:nowrap}td,th{padding:10px;text-align:left;border-bottom:1px solid #283951}select{background:#101928;color:#eaf3ff;padding:8px;margin:6px}svg{width:100%;height:auto;background:#101827}a{color:#71aaff}.scroll{overflow:auto}.warn{color:#ffcf8d}label{display:inline-block}h1{font-size:27px}</style><h1>QuantLab · 换手与回撤控制</h1><p>固定资讯增强模型 · 沪深主板 · 8个独立年份 × 4档本金 × 7项预先设定规则 + 3项四周调仓起点敏感性补充</p><section class="warn">仅历史模拟；2012–2026回放年份已经参与研究，不是新的盲测。未调参挑选2026，也未更换模型。成交价格按BaoStock原始日线保守估计，真实盘口队列、历史财报版本、费用及税率假设等偏差仍存在。最大回撤控制不保证止损价成交；如果缺少公司行为依据，单组提前停止而非造数据。</section><section><h2>预设实验</h2><p>原版每周最多3股，每股预算30%；隔周/四周版本只在固定时间调仓，另测试错后一周的隔周版本，避免日历起点碰巧有利；排名前十缓冲避免刚跌出前3就卖；趋势门槛使用前一日沪深300收盘相对过去120个交易日均线，关闭时尝试退出；15%回撤门槛以最近高点为准，在前日收盘触发后尝试清仓，暂停20个交易日再重启高点；组合采用隔周、缓冲、趋势、冷静期和每股新买20%预算。停牌、ST和风险退出均保留。</p><p>进度："""+str(len(rows))+"/320 · "+html.escape(str(status.get('stage','pending')))+"""</p><div class="scroll"><table><thead><tr><th>方案</th><th>完整回放</th><th>盈利/完整</th><th>平均收益</th><th>相对相同组基线(百分点)</th><th>平均最大回撤</th><th>平均成本 ¥</th><th>平均订单</th><th>平均空仓日</th></tr></thead><tbody>"""+summary+"""</tbody></table></div><p>四周调仓最初起点结果已观察后，再追加另外三种日历起点，对优势进行压力测试；这96组是补充诊断，并非预先登记或新盲测。不同年份和不同本金是独立账户，不可加总成18年复利；均值只对已完成组计算，部分中止的组不参与均值。比较基线用与该方案相同的完整组，避免区间不一致。</p></section><section><h2>净值趋势 · 同本金对照</h2><label>年 <select id="y"></select></label><label>本金 <select id="c"><option>5000</option><option selected>10000</option><option>15000</option><option>20000</option></select></label><svg id="plot" viewBox="0 0 900 300"></svg><p id="legend"></p></section><section><h2>逐组详情</h2><div class="scroll"><table><thead><tr><th>年</th><th>本金</th><th>策略</th><th>状态</th><th>净值</th><th>收益</th><th>回撤</th><th>费用</th><th>订单</th><th>空仓日</th><th>回撤触发</th><th>公司行为</th></tr></thead><tbody id="rows">"""+tr+"""</tbody></table></div></section><p><a href="../execution_v2/execution_report.html">上轮成交修正版报告</a></p><script>const C="""+charts+""";const labels="""+json.dumps(LABELS,ensure_ascii=False)+""";const colors={base:'#777',fortnight:'#71aaff',fortnight_shift:'#ec9a5f',fourweek:'#a0a3f5',buffer10:'#d4bb65',trend120:'#53e6bf',stop15:'#ff9ca7',combined:'#eee',fourweek_shift1:'#ebbfec',fourweek_shift2:'#8da0bb',fourweek_shift3:'#ffad6b'};const y=document.getElementById('y'),c=document.getElementById('c');for(const a of [...new Set(C.map(r=>r.y))].sort((a,b)=>b-a))y.add(new Option(a,a));function plot(){const ls=C.filter(r=>r.y==y.value&&r.c==c.value),s=document.getElementById('plot');if(!ls.length){s.innerHTML='';return}const all=ls.flatMap(r=>r.curve.map(q=>q[1])),lo=Math.min(...all)*.98,hi=Math.max(...all)*1.02,t0=Date.parse(y.value+'-01-01'),t1=Date.parse(y.value+'-12-31');let g='';for(let i=0;i<5;i++){let z=20+60*i;g+='<line stroke="#283951" x1="65" x2="885" y1="'+z+'" y2="'+z+'"/><text x="5" y="'+(z+4)+'" fill="#9fb1c6" font-size="12">'+(hi-(hi-lo)*i/4).toFixed(0)+'</text>'}for(const r of ls){let p=r.curve.map(q=>(65+820*(Date.parse(q[0])-t0)/(t1-t0))+','+(20+240*(hi-q[1])/(hi-lo||1))).join(' ');g+='<polyline points="'+p+'" stroke="'+colors[r.s]+'" stroke-width="2.2" fill="none"/>'}s.innerHTML=g;document.getElementById('legend').innerHTML=ls.map(r=>'<span style="color:'+colors[r.s]+'">● '+labels[r.s]+'</span>').join('　');for(const r of document.querySelectorAll('#rows tr'))r.hidden=r.dataset.y!=y.value||r.dataset.c!=c.value}y.onchange=c.onchange=plot;plot();</script></html>"""
 p=OUT/'risk_turnover_report.html';tmp=p.with_suffix('.tmp');tmp.write_text(page,encoding='utf-8');tmp.replace(p)
 orig=EXEC/'execution_report.html';text=orig.read_text(encoding='utf-8')
 if '../risk_turnover_v3/risk_turnover_report.html' not in text:
  text=text.replace('<h1>','<p><a href="../risk_turnover_v3/risk_turnover_report.html">低换手与回撤控制实验 ↗</a></p><h1>',1)
  tmp=orig.with_suffix('.tmp');tmp.write_text(text,encoding='utf-8');tmp.replace(orig)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--smoke',action='store_true');ap.add_argument('--year',nargs='+',type=int,default=YEARS);args=ap.parse_args()
 v.selftest();initialize();data=Audited();data.login()
 try:
  if args.smoke:
   r=replay(data,2026,10000,'public','base')
   assert r['complete'] and abs(r['return_pct']-r['old_return'])<1e-7 and abs(r['fees']-r['old_fees'])<.011 and r['orders']==r['old_orders'],r
   print('original baseline reproduced',r['equity'],r['fees'],r['orders'],flush=True);return
  for y in args.year:
   for name in ORDER:
    for cap in (10000,5000,15000,20000):
     path=OUT/f'{y}_public_{cap}_{name}_result.json'
     if path.exists():continue
     progress(stage='replaying',year=y,strategy=name,capital=cap,count=len(list(OUT.glob('*_result.json')))-1)
     r=replay(data,y,cap,'public',name)
     print('saved',y,name,cap,r['return_pct'],r['complete'],flush=True)
    report()
  progress(stage='complete',results=len([p for p in OUT.glob('*_result.json') if not p.name.endswith('_base_result.json')]));report()
 except Exception as e:
  progress(stage='stopped',error=type(e).__name__,message=str(e)[:180]);report();raise
 finally:data.close()
if __name__=='__main__':main()
