"""Replay V4 frozen-year predictions under identical V3 combined risk controls."""
import pathlib,sys,os,math,sqlite3,json,time,argparse,html,statistics,shutil
from pathlib import Path
from collections import Counter
import pandas as pd,numpy as np
import risk_turnover_v3 as rv
ROOT=rv.ROOT;BASE=rv.BASE;OLD=ROOT/'retrain_v4';V3=ROOT/'risk_turnover_v3';OUT=OLD/'replays'
OUT.mkdir(exist_ok=True);rv.v.OUT=OUT
CAL=rv.CAL;START=rv.START;CAPS=rv.CAPS;YEARS=[2026,2025,2024,2022,2020,2018,2015,2012]
tick=rv.tick;fee=rv.fee;board=rv.board;fill_price=rv.fill_price;risk=rv.risk
save=rv.v.save;TREND=rv.TREND;CONFIGS={'combined':rv.CONFIGS['combined']}
def progress(stage,**kw):rv.v.progress(stage=stage,**kw)
VARS=['net10_base','net10_cycle','net20_base','net20_cycle']
LABELS={'old':'旧5日模型+组合风控','net10_base':'10日净收益·基础','net10_cycle':'10日净收益·周期行业风险','net20_base':'20日净收益·基础','net20_cycle':'20日净收益·周期行业风险'}
def setup():
 d=OUT/'verified_source.sqlite'
 if not d.exists():
  assert not (V3/'verified_source.sqlite-wal').exists()
  shutil.copy2(V3/'verified_source.sqlite',d)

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
 old=json.loads((V3/(f'{y}_public_{cap}_combined_result.json')).read_text(encoding='utf-8'))
 result={'year':y,'variant':variant,'capital':cap,'last_valid_day':str(frame.date.iloc[-1].date()),'complete':unresolved is None,'unresolved':unresolved,'equity':float(frame.equity.iloc[-1]),'return_pct':float((frame.equity.iloc[-1]/cap-1)*100),'drawdown_pct':float((frame.equity/frame.equity.cummax()-1).min()*100),'fees':tick(cost),'orders':sum(r[2] in ('BUY','SELL') for r in ledger),'corporate_actions':corp,'missing_holding_days':stale,'blocked':dict(reason),'prior_price_disagreements':mark_discrepancies,'candidate_checks':lookup,'old_return':old['return_pct'],'strategy':name,'config':cfg,'risk_triggers':triggers,'gate_days':gate_days,'cash_days':cash_days,'mean_invested_pct':float(np.mean(exposures)*100) if exposures else 0.,'turnover_multiple':sum(q*price for _,_,side,q,price,_ in ledger if side in ('BUY','SELL'))/cap,'old_drawdown':old['drawdown_pct'],'old_fees':old['fees'],'old_orders':old['orders'],'curve':[[str(d.date()),float(v)] for d,v in frame[['date','equity']].itertuples(index=False,name=None)]}
 save(base+'_result.json',result)
 return result




def report():
 out=OLD
 rows=[json.loads(p.read_text(encoding='utf8')) for p in OUT.glob('*_result.json')]
 base=[json.loads((V3/f'{y}_public_{c}_combined_result.json').read_text(encoding='utf8')) for y in YEARS for c in CAPS]
 for r in base:r['variant']='old'
 rows.sort(key=lambda r:(-r['year'],r['capital'],r['variant']))
 groups=base+rows
 def fmt(v):return '—' if v is None else f'{v:+.2f}%'
 def avg(q,k):return None if not q else statistics.mean(r[k] for r in q)
 rows_table=''.join(f"<tr><td>{r['year']}</td><td>{r['capital']:,}</td><td>{LABELS[r['variant']]}</td><td>{'全年完成' if r['complete'] else '提前停止 '+html.escape(str(r['unresolved']))}</td><td>{r['equity']:,.2f}</td><td>{fmt(r['return_pct'])}</td><td>{fmt(r['drawdown_pct'])}</td><td>{r['fees']:,.2f}</td><td>{r['orders']}</td></tr>" for r in groups)
 summary=''
 for name in ['old']+VARS:
  q=[r for r in groups if r['variant']==name and r['complete']]
  v=[r for r in q if r['capital']==10000 and r['year']<2026]
  objective=None if len(v)!=7 else avg(v,'return_pct')+.6*avg(v,'drawdown_pct')
  summary+=f"<tr><td>{LABELS[name]}</td><td>{len(q)}/32</td><td>{sum(r['return_pct']>0 for r in q)}/{len(q)}</td><td>{fmt(avg(q,'return_pct'))}</td><td>{fmt(avg(q,'drawdown_pct'))}</td><td>{fmt(objective)}</td></tr>"
 models=[json.loads(f.read_text(encoding='utf8')) for f in OLD.glob('*_metrics.json') if 'net' in f.name]
 mrows=''
 for m in sorted(models,key=lambda x:(x['year'],x['model']),reverse=True):
  z=m.get('test_diagnostic',{});n=lambda a:'—' if a is None else f'{a:.4f}'
  mrows+=f"<tr><td>{m['year']}</td><td>{LABELS[m['model']]}</td><td>{m['training_rows']:,}</td><td>{len(m['features'])}</td><td>{n(z.get('rank_ic'))}</td><td>{fmt(None if z.get('top_mean') is None else 100*z['top_mean'])}</td></tr>"
 curves=json.dumps([{'y':r['year'],'c':r['capital'],'s':r['variant'],'curve':r['curve']} for r in groups],ensure_ascii=False,separators=(',',':')).replace('</','<\\/')
 manifest=json.loads((OLD/'feature_manifest.json').read_text(encoding='utf8'))
 page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QuantLab | 中期净收益模型</title><style>body{background:#0b101b;color:#eaf3ff;font:14px "Microsoft YaHei",sans-serif;padding:22px;margin:auto;max-width:1320px}section{padding:16px;background:#151e2c;border:1px solid #283951;border-radius:14px;margin:16px 0}p{color:#afc0d2;line-height:1.7}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}td,th{text-align:left;padding:10px;border-bottom:1px solid #283951}select{padding:8px;background:#192538;color:white}svg{width:100%;height:auto;background:#101827}a{color:#71aaff}</style><h1>QuantLab · 中期净收益与周期行业模型</h1><p>10/20交易日目标 · 8个年份 × 4档本金 × 4个模型 · 旧组合风控为基线，全部规则固定且不接真实资金</p><section><b>数据边界：</b>"""+f"训练候选{manifest['rows']:,}条；行业{manifest['industry_snapshots']}个历史季度快照；{manifest['pmi_verified']}期带可见日期的官方PMI；缺失未补造。标签为下一交易日复权开盘至10/20交易日后的估计净收益，成本假设非真实券商费用。使用历史前序年份训练、前一年验证选择超参数。2026已被研究，不能视作全新盲测。"+"""</section><section><h2>跨年汇总</h2><p>同一组合风控规则（隔周、排名缓冲、趋势门控、15%回撤冷静期、单股新买20%预算）。已保存 """+str(len(rows))+"""/128 组。最后一列是预先定义的万元组2012–2025平均收益加0.6倍平均最大回撤；仅用于确定2027独立模拟候选，2026不参与选择。</p><div class="scroll"><table><thead><tr><th>模型</th><th>完整组</th><th>盈利组</th><th>平均收益</th><th>平均回撤</th><th>候选选择分</th></tr></thead><tbody>"""+summary+"""</tbody></table></div></section><section><h2>净值对照</h2><select id="y"></select><select id="c"><option>5000</option><option selected>10000</option><option>15000</option><option>20000</option></select><svg id="plot" viewBox="0 0 900 290"></svg><p id="legend"></p></section><section><h2>模型训练与样本外诊断</h2><div class="scroll"><table><thead><tr><th>测试年</th><th>模型</th><th>训练行数</th><th>特征数</th><th>排名IC</th><th>高分前10%实际中期净收益估计</th></tr></thead><tbody>"""+mrows+"""</tbody></table></div></section><section><h2>逐组独立历史回放</h2><div class="scroll"><table><thead><tr><th>年</th><th>本金</th><th>模型</th><th>状态</th><th>期末净值</th><th>收益</th><th>回撤</th><th>费用</th><th>订单</th></tr></thead><tbody>"""+rows_table+"""</tbody></table></div></section><p>数据来源为已核验的历史行情、BaoStock公开行业分类及同期发布档案；真实盘口排队、历史财报版本和未预见公司行为不保证覆盖；提前停止不能视作全年。<a href="../risk_turnover_v3/risk_turnover_report.html">上一轮报告</a></p><script>const C="""+curves+""";const labels="""+json.dumps(LABELS,ensure_ascii=False)+""";const colors={old:'#7892B3',net10_base:'#EEBD72',net10_cycle:'#5DD2AA',net20_base:'#BC9BF5',net20_cycle:'#71AAFF'};const y=document.getElementById('y'),c=document.getElementById('c');for(const a of [...new Set(C.map(r=>r.y))].sort((a,b)=>b-a))y.add(new Option(a,a));function draw(){let ls=C.filter(r=>r.y==y.value&&r.c==c.value),s=document.getElementById('plot');if(!ls.length){s.innerHTML='';return}let all=ls.flatMap(r=>r.curve.map(q=>q[1])),lo=Math.min(...all)*.98,hi=Math.max(...all)*1.02,t0=Date.parse(y.value+'-01-01'),t1=Date.parse(y.value+'-12-31'),g='';for(let i=0;i<5;i++){let z=20+55*i;g+='<line stroke="#29384D" x1="65" x2="885" y1="'+z+'" y2="'+z+'"/><text x="5" y="'+(z+4)+'" fill="#9fb1c6" font-size="12">'+(hi-(hi-lo)*i/4).toFixed(0)+'</text>'}for(let r of ls){let pts=r.curve.map(q=>(65+820*(Date.parse(q[0])-t0)/(t1-t0))+','+(20+220*(hi-q[1])/(hi-lo||1))).join(' ');g+='<polyline points="'+pts+'" stroke="'+colors[r.s]+'" stroke-width="2.2" fill="none"/>'}s.innerHTML=g;document.getElementById('legend').innerHTML=ls.map(r=>'<span style="color:'+colors[r.s]+'">● '+labels[r.s]+'</span>').join('　')}y.onchange=c.onchange=draw;draw();</script></html>"""
 target=OLD/'retrain_report.html';tmp=target.with_suffix('.tmp');tmp.write_text(page,encoding='utf8');tmp.replace(target)
 orig=V3/'risk_turnover_report.html';t=orig.read_text(encoding='utf8')
 if '../retrain_v4/retrain_report.html' not in t:
  t=t.replace('<h1>','<p><a href="../retrain_v4/retrain_report.html">中期净收益模型与周期行业重训 ↗</a></p><h1>',1);tmp=orig.with_suffix('.tmp');tmp.write_text(t,encoding='utf8');tmp.replace(orig)
def select_candidate():
 # Fixed risk-adjusted score; prior 7 years ONLY, $10k. If incomplete candidate, not eligible.
 rows=[json.loads(p.read_text(encoding='utf8')) for p in OUT.glob('*_result.json')]
 base=[json.loads((V3/f'{y}_public_10000_combined_result.json').read_text(encoding='utf8')) for y in YEARS if y<2026]
 for r in base:r['variant']='old'
 scores=[]
 for name in ['old']+VARS:
  q=[r for r in base+rows if r['variant']==name and r['capital']==10000 and r['year']<2026 and r['complete']]
  if len(q)!=7:continue
  avg=statistics.mean(r['return_pct'] for r in q);dd=statistics.mean(r['drawdown_pct'] for r in q);scores.append({'model':name,'years':len(q),'mean_return_pct':avg,'mean_drawdown_pct':dd,'score':avg+.6*dd})
 assert scores
 winner=max(scores,key=lambda x:x['score'])
 (OLD/'candidate_selection.json').write_text(json.dumps({'winner':winner,'scores':scores,'basis':'2012–2025 completed independent 10000 accounts; fixed mean return + 0.6 * mean drawdown; 2026 excluded from candidate choice; not fresh holdout','status':'research candidate only; forward 2027 implementation must be tested'},indent=2),encoding='utf8')
def main():
 deadline=time.monotonic()+5*60*60
 while True:
  try:state=json.loads((OLD/'progress.json').read_text(encoding='utf8')).get('stage')
  except Exception:state='unknown'
  if state=='models_complete':break
  if state=='stopped' or time.monotonic()>deadline:progress('waiting_stopped',training_stage=state);return
  progress('waiting_for_models',training_stage=state);time.sleep(45)
 setup();data=rv.Audited();data.login()
 try:
  for y in YEARS:
   for variant in VARS:
    for cap in CAPS:
     p=OUT/f'{y}_{variant}_{cap}_combined_result.json'
     if p.exists():continue
     progress('replaying',year=y,model=variant,capital=cap,count=len(list(OUT.glob('*_result.json'))))
     r=replay(data,y,cap,variant,'combined');print('saved',y,cap,variant,r['return_pct'],r['complete'],flush=True)
    report()
  progress('complete',results=len(list(OUT.glob('*_result.json'))));report();select_candidate()
 except Exception as e:
  progress('stopped',error=type(e).__name__,message=str(e)[:250]);report();raise
 finally:data.close()
if __name__=='__main__':main()
