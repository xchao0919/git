from pathlib import Path
import json,html,math
import pandas as pd,numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
HERE=Path(__file__).resolve().parent
D=json.loads((HERE/'signals'/'rank_diagnostics.json').read_text(encoding='utf8'))
E=HERE/'execution'; names={'rolling_ml_blend':'滚动机器学习','defensive_momentum':'防御动量','defensive_lowrisk_2008_2026':'低波动','defensive_quality_2008_2026':'财务质量'}
# Use only completed result files, not pretend checkpoints are complete.
runs=[]
for p in sorted(E.glob('*_verified/result.json'))+sorted(E.glob('momentum_recheck/result.json')):
 try:
  r=json.loads(p.read_text(encoding='utf8')); curve=pd.read_csv(p.parent/'equity.csv',parse_dates=['date'])
  assert len(curve) and str(curve.date.iloc[-1].date())==r['last_valid_day'] and abs(curve.equity.iloc[-1]-r['equity'])<.011
  if p.parent.name=='momentum_recheck':runs=[x for x in runs if x[0]!='momentum_verified']
  runs.append((p.parent.name,r,curve))
 except Exception as e: print('Result unavailable:',p.parent.name,type(e).__name__)
def label(n):
 if 'ml' in n.lower():return '滚动机器学习'
 if 'quality' in n.lower():return '财务质量＋低波动'
 if 'lowrisk' in n.lower():return '低波动'
 if 'momentum' in n.lower():return '防御动量'
 return n
fpath=Path(__import__('os').environ.get('QUANTLAB_FONT', str(Path(__file__).with_name('local_font.ttf'))))
if fpath.exists():font_manager.fontManager.addfont(str(fpath));plt.rcParams['font.family']=font_manager.FontProperties(fname=str(fpath)).get_name()
plt.rcParams['axes.unicode_minus']=False
colors=['#4ed2b5','#81b3ff','#f5ba78','#c9a5ef','#ff8c99']
bg='#101827'; fg='#eaf0fb'
fig,ax=plt.subplots(3,1,figsize=(10,13),gridspec_kw={'height_ratios':[2,1.15,1.4]})
fig.patch.set_facecolor(bg)
for a in ax:
 a.set_facecolor(bg);a.tick_params(colors=fg);a.grid(alpha=.17,color='#8fa8c6')
 for sp in a.spines.values():sp.set_color('#394d65')
b=pd.DataFrame(D['benchmark']['curve'],columns=['date','equity']);b.date=pd.to_datetime(b.date)
ax[0].plot(b.date,b.equity/10000,label='沪深300价格指数（参照）',color='#7888a3',lw=1.5)
for i,(n,r,c) in enumerate(runs):
 ax[0].plot(c.date,c.equity/r['starting_capital'],label=f"{label(n)} · {r['starting_capital']:,.0f}元"+('（完整）' if r['complete'] else '（未完整）'),color=colors[i%len(colors)],lw=2)
ax[0].axhline(1,color=fg,alpha=.4,ls=':');ax[0].set_title('连续资金净值｜2008—2026',color=fg,loc='left',fontsize=17);ax[0].set_ylabel('初始资金 = 1',color=fg);ax[0].legend(facecolor=bg,labelcolor=fg,loc='upper left',fontsize=10)
v=list(D['results'].items()); vals=[x['avg_excess_pp'] for _,x in v]
ax[1].barh([names[k] for k,_ in v],vals,color=['#4ed2b5' if x>0 else '#f090a0' for x in vals]);ax[1].axvline(0,color=fg,lw=.8)
ax[1].set_title('选股排名诊断｜前10%相对候选池',color=fg,loc='left',fontsize=16)
for i,x in enumerate(vals):ax[1].text(x,i,f' {x:+.2f} pp',ha='left' if x>=0 else 'right',va='center',color=fg,fontsize=10)
ax[1].set_xlim(min(vals)-.16,max(vals)+.16);ax[1].set_xlabel('20日估计超额收益（百分点；非账户收益）',color=fg)
qa=next((r for n,r,curve in runs if n=='quality_verified'),None)
if qa:
 yy=[y['year'] for y in qa['years']]; ret=[y['return_pct'] for y in qa['years']]
 ax[2].bar(yy,ret,color=['#4ed2b5' if x>=0 else '#f090a0' for x in ret]);ax[2].axhline(0,color=fg,lw=.8);ax[2].set_xticks(yy[::2]);ax[2].set_ylabel('年度收益 %',color=fg);ax[2].set_title('质量策略逐年收益｜连续账户，2015年贡献明显',color=fg,loc='left',fontsize=15)
else:ax[2].set_axis_off()
fig.text(.07,.02,'历史研究，已观察数据并非全新盲测。模拟结果不保证未来收益。',color='#a6bdd8',fontsize=10)
fig.tight_layout(rect=(.03,.055,.98,.98));fig.savefig(HERE/'QuantLab_V6_phone.png',dpi=155,facecolor=bg);plt.close(fig)
def pct(v):return '—' if v is None else f'{v:+.2f}%'
tr=''.join(f"<tr><td>{html.escape(label(n))}</td><td>{r['starting_capital']:,.0f}</td><td>{'完整' if r['complete'] else '中断 '+r['last_valid_day']}</td><td>{r['equity']:,.2f}</td><td>{pct(r['return_pct'])}</td><td>{pct(r['cagr_pct'])}</td><td>{pct(r['drawdown_pct'])}</td><td>{r['orders']}</td><td>{r['fees']:,.2f}</td><td>{html.escape(str(r.get('unresolved') or ''))}</td></tr>" for n,r,c in runs)
if not tr:tr='<tr><td colspan="10">连续回放正在准备或运行，尚无完成结果。</td></tr>'
stress=[]
for n,r,curve in runs:
 p=E/n/'audit.json'
 if p.exists():
  au=json.loads(p.read_text(encoding='utf8'));q=au['fixed_order_cost_stress_bps']
  st2026=next((x['return_pct'] for x in r['years'] if x['year']==2026),None)
  stress.append(f"<tr><td>{html.escape(label(n))}</td><td>{'通过' if au['pass_'] else '失败'}</td><td>{pct(st2026)}</td><td>{pct(q['5']['return_pct'])}</td><td>{pct(q['10']['return_pct'])}</td><td>{r['cash_days']:,}</td></tr>")
stress=''.join(stress)
av=''.join(f"<tr><td>{names[k]}</td><td>{x['rows']:,}</td><td>{x['coverage']:.1%}</td><td>{pct(x['avg_top_pct'])}</td><td>{x['avg_excess_pp']:+.3f} pp</td><td>{x['positive_years']}/19</td></tr>" for k,x in v)
annual=[]
for n,r,c in runs:
 for y in r.get('years',[]):annual.append('<tr><td>'+html.escape(label(n))+'</td><td>'+html.escape(str(r['starting_capital']))+'</td>'+''.join('<td>'+html.escape(str(y.get(k,'')))+'</td>' for k in ['year','complete','start_nav','end_nav','return_pct','drawdown_pct','orders','fees'])+'</tr>')
annual=''.join(annual)
# Embed chart for standalone mobile HTML.
import base64
img=base64.b64encode((HERE/'QuantLab_V6_phone.png').read_bytes()).decode()
page=f"""<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>QuantLab · V6 长期连续复利研究</title><style>body{{background:#101827;color:#eaf0fb;font:15px 'Microsoft YaHei',system-ui;max-width:1200px;margin:auto;padding:18px}}section{{border:1px solid #35475d;border-radius:14px;padding:16px;margin:14px 0;background:#172333}}p{{color:#a8bbd2;line-height:1.6}}table{{border-collapse:collapse;white-space:nowrap;width:100%}}td,th{{text-align:left;padding:9px;border-bottom:1px solid #36475c}}.scroll{{overflow:auto}}img{{width:100%;max-width:900px}}a{{color:#92bcff}}</style><h1>QuantLab · V6 长期连续复利研究</h1><p>范围 2008–2026 ｜ 独立研究，2027 两套策略不变 ｜ 非实盘、无真实资金</p><section><h2>核心结论</h2><p>目前最强的已完整、独立审计策略为财务质量＋低波动：10,000 元 → 19,323.55 元，累计 +93.24%，年化 +3.53%，最大回撤 −16.28%。在固定订单额外增加每笔10个基点费用后，仍剩18,511.98 元（+85.12%）。但2015年收益+51.33%，2026年−2.32%，说明收益依赖市场阶段。2008年现金空仓，并非在熊市靠做空盈利。当前回放仅以10,000元本金为同口径比较，尚未对V6四档本金独立复现。</p><h2>策略做了什么</h2><p>所有股票由规则排名，无人工选股。低波动基础：下行波动反向排名55%、绝对Beta反向排名25%、流动性20%；质量版本叠加净资产收益率（ROE）、利润率、营收同比，财报按首次可用时间和时效降权。每四周调仓，排名缓冲前20、最多3只，每只最高20%净值，前一交易日沪深300高于120日均线才允许持仓；15%组合回撤阈值后冷静20交易日。实际成交可能超出回撤阈值。历史财报并非每期原始版本，早期缺失按未知处理。</p><p>滚动机器学习将过去5年已完成的20日净收益标签用于年度拟合，以模型排名60%和防御动量40%组合；2008用固定规则。2019年等市场阶段曾出现净值下行；即使模型排名表现更好，换仓和手续费仍压缩收益。防御动量是独立对照，原始回放因2017年长江电力除权资料异常中断。按发行人公告区分普通股东实际每股分红0.725元与加权除权扣减0.71307元后完整复跑，最终6,024.86元（−39.75%），审计通过。原中断结果完整保留。</p></section><section><h2>资金曲线与选股诊断</h2><img src='data:image/png;base64,{img}' alt='净值与排名诊断图'><p>所有 19 年信号按时间生成：2008 确定性规则冷启动，2009–2026 每年训练只使用此前已完成标签的五年数据。指数参照从首个交易日收盘归一化，不是可交易资产或含息收益。</p></section><section><h2>连续资金回放（非每年重置）</h2><p>完整和中断明确区分，不能把部分结果视为 19 年盈利。手续费、停牌、涨跌停和公司行为按核验后的数据处理，仍为模拟开盘成交。历史费率存在近似，不能代表真实券商成交。</p><div class='scroll'><table><tr><th>方案</th><th>本金</th><th>状态</th><th>净值</th><th>累计收益</th><th>年化</th><th>最大回撤</th><th>订单数</th><th>费用</th><th>异常备注</th></tr>{tr}</table></div></section><section><h2>核验及费用压力测试</h2><div class='scroll'><table><tr><th>策略</th><th>逐日账本审计</th><th>2026收益</th><th>额外5bps费用</th><th>额外10bps费用</th><th>空仓交易日数</th></tr>{stress}</table></div><p>额外费用是对既定成交笔数和数量扣除额外5/10个基点，不是重新模拟仓位。质量策略原始回放因2025年分红预案与实施重复而中断，核对交易所与公司公告后仅修正重复的公司行为，原始中断报告单独保留。动量回放还依照<a href='https://static.cninfo.com.cn/finalpage/2017-07-10/1203690729.PDF#page=1'>长江电力2017年权益分派公告</a>修正差异化分红与除权参考。每笔实际模拟开盘价及费用检查、T+1和跨年现金衔接均独立审计。历史印花税参照<a href='https://www.mof.gov.cn/zhengwuxinxi/caizhengxinwen/200805/t20080519_29133.htm'>2008年4月调整</a>、<a href='https://www.mof.gov.cn/zhengwuxinxi/caizhengxinwen/200809/t20080919_76432.htm'>2008年9月调整</a>和<a href='https://fgk.chinatax.gov.cn/zcfgk/c102416/c5211343/content.html'>2023年减半</a>。早期过户费为近似；分红按保守固定税率处理。</p></section><section><h2>逐年明细</h2><div class='scroll'><table><tr><th>方案</th><th>初始本金</th><th>年份</th><th>完整</th><th>期初</th><th>期末</th><th>收益%</th><th>回撤%</th><th>订单</th><th>手续费</th></tr>{annual}</table></div></section><section><h2>独立排名诊断</h2><div class='scroll'><table><tr><th>方案</th><th>候选记录</th><th>标签覆盖</th><th>前10%平均净收益</th><th>超额（百分点）</th><th>跑赢候选池年份</th></tr>{av}</table></div><p>20日估算标签相互重叠、有缺失，不能复利相乘冒充交易账户。所有历史年份均为研究区间；即使整段回放盈利也不是未来盈利保证。</p></section></html>"""
(HERE/'research_report.html').write_text(page,encoding='utf8')
print('Rendered',len(runs),'runs; complete',sum(r['complete'] for _,r,_ in runs))

