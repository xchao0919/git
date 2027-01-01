from pathlib import Path
import json,math,html,os
import pandas as pd,numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent; E=HERE/'execution'; V6=ROOT/'research_v6'/'execution'
PORTS={'quality':(V6/'quality_verified','V6 财务质量'), 'lowrisk':(V6/'lowrisk_verified','V6 低波动'),
       'atr_size':(E/'atr_size','ATR 仓位'), 'atr_bracket':(E/'atr_bracket','ATR 止盈止损'),
       'dual_index':(E/'dual_index','双指数趋势'), 'equalweight':(E/'equalweight','质量+ML 等权')}
def ro(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def chain(q):return float((np.prod(1+np.array(q,dtype=float)/100)-1)*100)
def pct(x):return '—' if x is None else f'{x:+.2f}%'
def summarize():
 rows=[];curves={}
 for n,(p,name) in PORTS.items():
  if not (p/'result.json').exists() or not (p/'audit.json').exists():continue
  r=ro(p/'result.json');a=ro(p/'audit.json')
  if not isinstance(a,dict):continue
  d=pd.read_csv(p/'equity.csv',parse_dates=['date']);y=pd.read_csv(p/'annual.csv').set_index('year')
  assert abs(d.equity.iloc[-1]-r['equity'])<.011
  full=bool(r['complete'] and a['pass_'] and len(d)==4619 and len(y)==19 and d.date.iloc[-1]==pd.Timestamp('2026-12-31'))
  if not full:
   rows.append({'id':n,'label':name,'complete':False,'last_valid_day':r['last_valid_day'],'unresolved':r['unresolved']});continue
  ret=y.return_pct;assert abs(chain(ret)-r['return_pct'])<1e-7
  assert np.array_equal(y.start_nav.values[1:],y.end_nav.values[:-1])
  periods=[chain(ret.loc[a:b]) for a,b in [(2008,2014),(2015,2019),(2020,2026)]]
  roll={str(k):[chain(ret.loc[i:i+k-1]) for i in range(2008,2027-k+1)] for k in [3,5]}
  stress=a['fixed_order_cost_stress_bps']['10']
  checks={'完整审计':full,'累计及年化盈利':r['return_pct']>0 and r['cagr_pct']>0,'额外10bps后盈利且现金非负':stress['return_pct']>0 and stress['cash_feasible_ledger'],'回撤不超过25%且不劣于质量基线':r['drawdown_pct']>=-25 and r['drawdown_pct']>=ro(V6/'quality_verified'/'result.json')['drawdown_pct']-1e-8,'至少两个阶段盈利':sum(x>0 for x in periods)>=2,'各阶段亏损不超过15%':min(periods)>=-15,'3年和5年滚动窗口过半盈利':all(sum(x>0 for x in q)>len(q)/2 for q in roll.values()),'去除2015观察收益仍正':chain(ret.drop(2015))>0}
  rows.append(dict(id=n,label=name,complete=full,equity=r['equity'],return_pct=r['return_pct'],cagr_pct=r['cagr_pct'],drawdown_pct=r['drawdown_pct'],fees=r['fees'],orders=r['orders'],cash_days=r['cash_days'],cash_pct=r['cash_days']/4618*100,year2026=float(ret.loc[2026]),year2015=float(ret.loc[2015]),without2015=chain(ret.drop(2015)),block_returns=periods,roll3_positive=sum(x>0 for x in roll['3']),roll5_positive=sum(x>0 for x in roll['5']),stress10=stress['return_pct'],stress_cash_feasible=stress['cash_feasible_ledger'],checks=checks,passes=all(checks.values()),annual={str(k):float(v) for k,v in ret.items()}))
  curves[n]=d
 return rows,curves
def render():
 rows,curves=summarize(); bm=ro(HERE/'robustness'/'v6_robustness_report.json')['benchmark']
 data={'version':'V7','benchmark':bm,'scope':'2008-2026 continuous paper; predeclared historical robustness gate, not prospective evidence; V6 quality as matched baseline','rows':rows,'admission_criteria':ro(HERE/'robustness'/'v7_fixed_admission_criteria.json')}
 (HERE/'robustness'/'v7_comparison.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
 good=[r for r in rows if r['complete']]; others=[r for r in rows if not r['complete']]
 bg='#101827';fg='#eaf0fb';colors={'quality':'#eab66d','lowrisk':'#51cbad','atr_size':'#7dbcff','atr_bracket':'#b89bfa','dual_index':'#f48d94','equalweight':'#f7d78e'}
 for f in [Path(os.environ.get('QUANTLAB_FONT',''))]:
  if f.is_file():font_manager.fontManager.addfont(str(f));plt.rcParams['font.family']=font_manager.FontProperties(fname=str(f)).get_name()
 plt.rcParams['axes.unicode_minus']=False
 fig,axes=plt.subplots(3,1,figsize=(11,13),gridspec_kw={'height_ratios':[1.7,1.25,1.25]});fig.patch.set_facecolor(bg)
 for ax in axes:
  ax.set_facecolor(bg);ax.grid(alpha=.17,color='#879bb6');ax.tick_params(colors=fg)
  for sp in ax.spines.values():sp.set_color('#3e536f')
 ax=axes[0]
 for r in good:
  x=curves[r['id']];ax.plot(x.date,x.equity/10000,label=r['label'],color=colors[r['id']],lw=1.7)
 ax.set_title('V7｜连续账户净值对照（同为1万元虚拟本金）',loc='left',color=fg,fontsize=16);ax.axhline(1,ls=':',color=fg,alpha=.5);ax.legend(ncol=2,labelcolor=fg,facecolor=bg,fontsize=9)
 ax=axes[1];w=.8/max(1,len(good))
 for i,r in enumerate(good):ax.bar(np.arange(3)+(i-(len(good)-1)/2)*w,r['block_returns'],w,color=colors[r['id']],label=r['label'])
 ax.axhline(0,color=fg,lw=.7);ax.set_xticks(range(3),['2008–2014','2015–2019','2020–2026']);ax.set_title('三段历史收益｜检验是否依赖某段牛市',loc='left',color=fg,fontsize=15);ax.set_ylabel('累计收益 %',color=fg)
 ax=axes[2];v=[r['without2015'] for r in good];ax.barh([r['label'] for r in good],v,color=[colors[r['id']] for r in good]);ax.axvline(0,color=fg,lw=.8)
 for i,x in enumerate(v):ax.text(x,i,f' {x:+.1f}%',ha='left' if x>=0 else 'right',va='center',color=fg)
 ax.set_xlim(min([0]+v)-12,max([0]+v)+14);ax.set_title('去除2015年收益因子的敏感性（非重新交易）',loc='left',color=fg,fontsize=14)
 fig.text(.05,.02,'历史已被研究，不是新的盲测；2027年策略与模拟账户保持不变。',color='#abbaD1',fontsize=10);fig.tight_layout(rect=(.03,.05,.98,.98));fig.savefig(HERE/'QuantLab_V7_Phone.png',dpi=150,facecolor=bg);plt.close(fig)
 import base64
 img=base64.b64encode((HERE/'QuantLab_V7_Phone.png').read_bytes()).decode()
 trs=[]
 for r in good:
  trs.append(f"<tr><td>{r['label']}</td><td>{r['equity']:,.2f}</td><td>{pct(r['return_pct'])}</td><td>{pct(r['cagr_pct'])}</td><td>{pct(r['drawdown_pct'])}</td><td>{r['fees']:,.2f}</td><td>{r['orders']}</td><td>{pct(r['year2026'])}</td><td>{pct(r['stress10'])}</td><td>{'通过' if r['passes'] else '未通过'}</td></tr>")
 bs=''.join(f"<tr><td>{r['label']}</td>"+''.join(f"<td>{pct(x)}</td>" for x in r['block_returns'])+f"<td>{pct(r['without2015'])}</td><td>{r['roll3_positive']}/17</td><td>{r['roll5_positive']}/15</td><td>{r['cash_pct']:.1f}%</td><td>{html.escape('；'.join(k for k,v in r['checks'].items() if not v) or '全通过')}</td></tr>" for r in good)
 failed=''.join(f"<p>{r['label']}：未完整，{r['last_valid_day']}，{html.escape(str(r['unresolved']))}</p>" for r in others)
 page=f"""<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>QuantLab · V7 稳健性研究</title><style>body{{margin:auto;background:#101827;color:#eaf0fb;max-width:1200px;padding:18px;font:15px system-ui,'Microsoft YaHei'}}section{{border:1px solid #40546c;background:#172333;padding:15px;border-radius:12px;margin:12px 0}}p{{color:#adbed1;line-height:1.65}}.scroll{{overflow:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap}}th,td{{text-align:left;padding:9px;border-bottom:1px solid #42546a}}img{{width:100%;max-width:900px}}</style><h1>QuantLab · V7 跨周期稳健性研究</h1><p>2008—2026连续模拟 · 固定四种新假设 · 不挑选历史最优参数 · 2027冻结模型及账户不变</p><section><h2>研究规则</h2><p>保留 V6 财务质量／低波动两个参考。新方案一：按14个有效交易日的真实波幅估计风险预算，单股最大20%净值；二：另加入入场波幅2倍止损、3倍止盈（前收盘触发、后续可成交日开盘成交）；三：前一日沪深300、中证500均高于各自120日均线；四：质量与逐年滚动机器学习排名50/50，缺失中性处理。四周调仓、排名缓冲20、最多3只，不能当天卖新购股份。不根据全区间成绩重新调参。</p><p>预先设定研究准入：全部19年完成和审计、额外10bps每笔后仍盈利且现金非负、最大回撤≤25%且不劣于V6质量基线、至少2段盈利且无一段亏损超过15%、3/5年滚动窗口过半盈利、剔除2015观察收益仍为正。满足也只允许进一步前瞻模拟研究，不自动部署。历史年份已被反复研究，非全新的样本外。</p></section><section><h2>完整结果（同本金）</h2><div class='scroll'><table><tr><th>方法</th><th>资产</th><th>累计</th><th>年化</th><th>最大回撤</th><th>费用</th><th>订单</th><th>2026</th><th>额外10bps</th><th>研究门槛</th></tr>{''.join(trs)}</table></div>{failed}<p>额外成本测试固定原订单与数量，并非按新成本动态重新交易；指数为非可交易价格参照，2007-12-28最后收盘归一，区间累计{pct(bm['return_pct'])}、最大回撤{pct(bm['drawdown_pct'])}，不含股息。</p></section><section><h2>不依赖单一行情的检查</h2><div class='scroll'><table><tr><th>方法</th><th>2008–14</th><th>2015–19</th><th>2020–26</th><th>剔除2015观察值</th><th>3年滚动盈利</th><th>5年滚动盈利</th><th>空仓</th><th>门槛未达项</th></tr>{bs}</table></div><p>剔除2015仅将实际观察到的年度收益相乘时移掉该年因子，不能视为将2015跳过后真实可执行账户。滚动窗口相互重叠，不能当独立样本。</p><img src='data:image/png;base64,{img}' alt='V7稳健性图'></section><p>仅供历史研究，真实成交、财报修订、公司行为、早期费用与历史覆盖仍有局限。未连接券商，不能保证收益。</p></html>"""
 (HERE/'research_report.html').write_text(page,encoding='utf8')
 print([(r['id'],r.get('return_pct'),r.get('block_returns'),r.get('without2015'),r.get('passes'),[k for k,v in r.get('checks',{}).items() if not v]) for r in rows],flush=True)
if __name__=='__main__':render()

