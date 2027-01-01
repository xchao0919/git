"""Render only verified local historical research outputs; no personal identifiers."""
import pathlib,json,html,sqlite3,datetime,math,sys,csv
ROOT=pathlib.Path(__file__).resolve().parent; OUT=ROOT/"overnight"; BASE=ROOT.parent
PAGE=ROOT/"overnight_report.html"
def load(p,default=None):
 try:return json.loads(p.read_text(encoding="utf-8-sig"))
 except (OSError,ValueError):return default
def render():
 results=[]
 for p in sorted(OUT.glob("*_metrics.json")):
  d=load(p)
  if isinstance(d,dict) and "initial_cash" in d and "curve" in d:results.append(d)
 results.sort(key=lambda d:(d["year"],d["variant"],d["initial_cash"]))
 mdls=[]
 for p in sorted(OUT.glob("*_model_metrics.json")):
  d=load(p)
  if isinstance(d,dict):mdls.append(d)
 progress=load(OUT/"progress.json",{}) or {}
 feature=load(OUT/"feature_coverage.json",{}) or {}
 with sqlite3.connect("file:"+str((ROOT/"public_events.sqlite").as_posix())+"?mode=ro",uri=True) as db:
  fs=db.execute("SELECT COUNT(*),min(period),max(period) FROM financial").fetchone()
  anns=db.execute("SELECT COUNT(*) FROM announcements").fetchone()[0]
  coverage=db.execute("SELECT kind,COUNT(*),SUM(complete) FROM coverage GROUP BY kind").fetchall()
 year_list=sorted(set(r["year"] for r in results))
 e=html.escape
 stage=e(str(progress.get("stage","waiting_for_data")))
 updated=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
 covrows="".join("<tr><td>"+e(str(k))+"</td><td>"+str(n)+"</td><td>"+str(ok)+" / "+str(75 if k=="financial" else 228)+"</td></tr>" for k,n,ok in coverage)
 def pct(n):return f"{n:+.2f}%" if n is not None else "—"
 def cell(n):return "good" if n>0 else ("bad" if n<0 else "")
 def fmt(v):return f"{v:,.2f}"
 def modelname(v):return "行情+资讯" if v=="public" else "纯行情"
 modelrows=""
 for d in mdls:
  m=d.get("diagnostic",{}); w=d.get("best",{})
  def nfmt(x):return "—" if x is None else f"{x:.4f}"
  modelrows+=f"<tr><td>{d['year']}</td><td>{modelname(d['variant'])}</td><td>{d.get('training_rows',0):,}</td><td>{len(d.get('features',[]))}</td><td>{len(d.get('trials',[]))}</td><td>{d['validation_year']}</td><td>{nfmt(m.get('rank_ic'))}</td><td>{pct(None if m.get('top_excess') is None else 100*m['top_excess'])}</td></tr>"
 rows=""
 for d in results:
  rows+=f"<tr data-year='{d['year']}' data-variant='{d['variant']}' data-cap='{d['initial_cash']}'><td>{d['year']}</td><td>{modelname(d['variant'])}</td><td>¥{d['initial_cash']:,}</td><td>¥{fmt(d['final_equity'])}</td><td class='{cell(d['return_pct'])}'>{pct(d['return_pct'])}</td><td class='bad'>{pct(d['max_drawdown_pct'])}</td><td>¥{fmt(d['fees'])}</td><td>{d['trades']}</td><td>{d['blocked_orders']}</td><td>{d['stale_holding_days']}</td><td>{d['unmodeled_corporate_action_events']}</td></tr>"
 regrows=""
 for d in results:
  if d["initial_cash"]!=10000:continue
  rr=d.get("regime",{})
  def reg(k):return pct(rr[k]["compounded_pct"])+" / "+str(rr[k]["days"])+"日" if k in rr else "—"
  regrows+=f"<tr><td>{d['year']}</td><td>{modelname(d['variant'])}</td><td>{reg('bull')}</td><td>{reg('bear')}</td><td>{reg('sideways')}</td></tr>"
 curves=[{k:d[k] for k in ("year","variant","initial_cash","curve")} for d in results]
 # Independent price-index reference, not a tradeable fund, no fees or dividends.
 indexrows=list(csv.DictReader((ROOT/"index_regimes"/"sh000300_daily.csv").open(encoding="utf-8-sig")))
 benchmark={};sumrows=""
 for y in year_list:
  before=[r for r in indexrows if r["date"]<f"{y}-01-01"];during=[r for r in indexrows if r["date"].startswith(str(y))]
  if not before or not during:continue
  start=float(before[-1]["close"])
  benchmark[y]=(float(during[-1]["close"])/start-1)*100
  for cap in (5000,10000,15000,20000):
   curves.append({"year":y,"variant":"benchmark","initial_cash":cap,"curve":[[f"{y}-01-01",cap]]+[[r["date"],round(cap*float(r["close"])/start,2)] for r in during]})
  a=next((r for r in results if r["year"]==y and r["initial_cash"]==10000 and r["variant"]=="price"),None)
  b=next((r for r in results if r["year"]==y and r["initial_cash"]==10000 and r["variant"]=="public"),None)
  if a and b:
   av,bv=a["return_pct"],b["return_pct"];ix=benchmark[y]
   sumrows+=f"<tr><td>{y}</td><td>{pct(ix)}</td><td>{pct(av)}</td><td>{pct(bv)}</td><td class='{cell(bv-av)}'>{bv-av:+.2f} pp</td><td class='{cell(bv-ix)}'>{bv-ix:+.2f} pp</td></tr>"
 charts=json.dumps(curves,ensure_ascii=False).replace("</","<\\/")
 page=f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QuantLab · 长周期资讯研究</title><style>
:root{{--bg:#0b101b;--panel:#151e2c;--line:#283951;--muted:#93a8be;--text:#eaf3ff;--teal:#53e6bf;--blue:#71aaff;--red:#ff9ca7}}*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at top,#182d43 0,#0b101b 65%);color:var(--text);font:14px 'Microsoft YaHei',Segoe UI,sans-serif}}main{{max-width:1300px;margin:auto;padding:30px 24px}}a{{color:var(--blue);text-decoration:none}}h1{{font-size:30px;margin:10px 0}}h2{{margin:0 0 12px;font-size:18px}}p{{color:var(--muted);line-height:1.6}}header{{display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px}}.kicker{{letter-spacing:2px;color:var(--teal);font-size:11px;font-weight:bold}}.notice{{padding:14px 18px;border:1px solid #8f6530;background:#392b1f;border-radius:13px;color:#ffda9e;line-height:1.65}}.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0}}.card,.panel{{border:1px solid var(--line);border-radius:15px;background:var(--panel);padding:17px;box-shadow:0 8px 18px #0002}}.card small{{color:var(--muted)}}.val{{font-size:26px;font-weight:700;margin:8px 0}}.panel{{margin:15px 0}}.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap}}th,td{{text-align:left;padding:10px 9px;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}}th{{color:var(--muted);font-size:12px}}.good{{color:var(--teal)}}.bad{{color:var(--red)}}.filters{{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}}select{{background:#101928;border:1px solid var(--line);border-radius:7px;color:var(--text);padding:9px}}svg{{width:100%;height:300px;display:block;background:#101827;border-radius:10px}}.legend{{display:flex;flex-wrap:wrap;gap:14px;color:var(--muted);font-size:12px}}.dot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}}.foot{{font-size:12px}}@media(max-width:700px){{main{{padding:16px 12px}}.cards{{grid-template-columns:1fr 1fr}}.val{{font-size:22px}}}}
</style></head><body><main><header><div><div class="kicker">QUANTLAB / OVERNIGHT LONG-HORIZON RESEARCH</div><h1>长周期资讯增强 · 历史回放</h1><p>2008–2026 行情与公开资讯研究 · 每年独立账户 · 不交易真实资金</p></div><div><a href="../dashboard.html">模拟账户 ↗</a>　<a href="../market_dashboard.html">全市场研究 ↗</a>　<a href="../optimization_next/optimization_report.html">上一轮报告 ↗</a><p class="foot">更新时间：{updated}</p></div></header>
<div class="notice"><b>当前阶段：{stage}</b>　已完结 {len(results)} 个本金/模型/年度回放。整个实验属于历史诊断，不是实时模拟盘成绩。历史精确涨跌停、停复牌、退市清算及公司行为未完整验证；净值只作诊断，不足以支持实盘。原一万元账户保持独立。</div>
<div class="cards"><div class="card"><small>财报记录</small><div class="val">{fs[0]:,}</div><small>{fs[1]} – {fs[2]}</small></div><div class="card"><small>关键公告索引</small><div class="val">{anns:,}</div><small>关键词检索，不等于完整新闻库</small></div><div class="card"><small>已完成模型验证</small><div class="val">{len(mdls)}</div><small>每次只使用测试年前的数据训练选参</small></div><div class="card"><small>独立历史回放</small><div class="val">{len(results)} / 64</div><small>8年 × 2模型 × 4档本金</small></div></div>
<section class="panel"><h2>历史净值曲线</h2><div class="filters"><label>年度 <select id="yr"></select></label><label>虚拟本金 <select id="capital"><option>5000</option><option selected>10000</option><option>15000</option><option>20000</option></select></label></div><svg viewBox="0 0 1000 300" preserveAspectRatio="none" id="plot" role="img" aria-label="实际已完成历史净值"></svg><p class="legend"><span><i class="dot" style="background:#71aaff"></i>纯行情</span><span><i class="dot" style="background:#53e6bf"></i>行情+资讯</span><span><i class="dot" style="background:#f2c879"></i>沪深300价格指数参考</span><span>无结果不画线；每年本金重置</span></p></section>
<section class="panel"><h2>跨年份基准对照 · 一万元</h2><p>沪深300为价格指数（不含分红及交易成本，不能直接当作可成交ETF净值）；相对基准差为百分点。各年独立起始，不可相乘冒充连续账户收益。</p><div class="scroll"><table><thead><tr><th>年度</th><th>沪深300</th><th>纯行情</th><th>资讯增强</th><th>增强−纯行情</th><th>增强−指数</th></tr></thead><tbody>{sumrows}</tbody></table></div></section><section class="panel"><h2>四档本金 · 交易诊断</h2><p>考虑整手、T+1、最低手续费、滑点和保守开盘价差规则。未建模公司行为可能扭曲收益，缺报价沿用旧标记；费率为比较用统一近似。实际结果不代表市场可成交。</p><div class="filters"><select id="fy"><option value="">全部年份</option></select><select id="fv"><option value="">全部模型</option><option value="price">纯行情</option><option value="public">行情+资讯</option></select><select id="fc"><option value="">全部本金</option><option>5000</option><option>10000</option><option>15000</option><option>20000</option></select></div><div class="scroll"><table><thead><tr><th>年度</th><th>模型</th><th>本金</th><th>期末</th><th>收益</th><th>最大回撤</th><th>费用</th><th>成交</th><th>未成交</th><th>缺报价持仓日</th><th>未建模公司行为</th></tr></thead><tbody id="rows">{rows}</tbody></table></div><p class="foot">{'暂无已完成回放，训练完毕后刷新。' if not results else '所有数字来自已保存的历史模拟结果。'}</p></section>
<section class="panel"><h2>预测能力 · 跨年验证</h2><p>排序相关性及前10%相对全样本的未来5交易日平均收益差是研究指标，不是净收益；2026年已被研究过，不是全新盲测。</p><div class="scroll"><table><thead><tr><th>测试年</th><th>特征</th><th>训练行数</th><th>因子</th><th>参数组</th><th>选参年</th><th>Rank IC</th><th>前10%超额代理</th></tr></thead><tbody>{modelrows}</tbody></table></div></section>
<section class="panel"><h2>牛熊震荡分段 · 1万元</h2><p>使用沪深300此前可见的120日趋势分类；分段复合收益不是经济周期投资证明，也不是连续组合收益。</p><div class="scroll"><table><thead><tr><th>年</th><th>模型</th><th>牛市收益 / 日数</th><th>熊市收益 / 日数</th><th>震荡收益 / 日数</th></tr></thead><tbody>{regrows}</tbody></table></div></section>
<section class="panel"><h2>数据覆盖与边界</h2><div class="scroll"><table><thead><tr><th>类型</th><th>已检查范围</th><th>通过计数核对 / 目标</th></tr></thead><tbody>{covrows}</tbody></table></div><p>财报日期采用披露与更新较晚者，历史财报仍可能重述；公告按严格早于信号日的发布时间，缺失月份视为未知。宏观当前修订快照不作为预测特征。行情库截至2026-12-30，2026年末回放使用已有年末日线补充。完整招投标、新闻、真实涨跌停数据仍不具备。<a href="source_research_20261231.md">查看公开数据源核验清单</a></p></section>
<p class="foot">独立历史研究，匿名；未连接券商，不使用真实资金，不改变原模拟账户。全市场研究和历史执行分别标明，此页面为实验结果非投资建议。</p>
<script>
const C={charts};const Y=[...new Set(C.map(d=>d.year))].sort((a,b)=>b-a);const yr=document.getElementById('yr'),cap=document.getElementById('capital'),fy=document.getElementById('fy');
for(const y of Y){{yr.add(new Option(y,y));fy.add(new Option(y,y));}}if(!Y.length)yr.add(new Option('暂无结果',''));
function draw(){{const s=document.getElementById('plot'),ls=C.filter(d=>d.year==yr.value&&d.initial_cash==cap.value);if(!ls.length){{s.innerHTML='<text x="500" y="150" text-anchor="middle" fill="#93a8be" font-size="15">暂无该年度已完成回放</text>';return;}}
const vals=ls.flatMap(d=>d.curve.map(q=>q[1]));const lo=Math.min(...vals)*.98,hi=Math.max(...vals)*1.02||1;const start=Math.min(...ls.map(d=>Date.parse(d.curve[0][0]))),end=Math.max(...ls.map(d=>Date.parse(d.curve.at(-1)[0])));let g='';
for(let i=0;i<=4;i++){{let y=20+i*60,v=hi-(hi-lo)*i/4;g+='<line x1="75" y1="'+y+'" x2="980" y2="'+y+'" stroke="#283951"/><text x="8" y="'+(y+4)+'" fill="#93a8be" font-size="12">'+v.toFixed(0)+'</text>';}}
for(const d of ls){{let pts=d.curve.map(q=>(75+905*(Date.parse(q[0])-start)/(end-start||1)).toFixed(2)+','+(20+240*(hi-q[1])/(hi-lo||1)).toFixed(2)).join(' ');g+='<polyline points="'+pts+'" stroke="'+(d.variant==='public'?'#53e6bf':(d.variant==='benchmark'?'#f2c879':'#71aaff'))+'" fill="none" stroke-width="2.5" vector-effect="non-scaling-stroke"/>';}}
g+='<text x="75" y="285" fill="#93a8be" font-size="12">'+new Date(start).toISOString().slice(0,10)+'</text><text x="980" y="285" text-anchor="end" fill="#93a8be" font-size="12">'+new Date(end).toISOString().slice(0,10)+'</text>';s.innerHTML=g;}}
yr.onchange=cap.onchange=draw;draw();
function filter(){{let y=fy.value,v=document.getElementById('fv').value,c=document.getElementById('fc').value;for(const r of document.querySelectorAll('#rows tr'))r.hidden=!!((y&&r.dataset.year!==y)||(v&&r.dataset.variant!==v)||(c&&r.dataset.cap!==c));}}
fy.onchange=document.getElementById('fv').onchange=document.getElementById('fc').onchange=filter;
</script></main></body></html>"""
 temp=PAGE.with_suffix(".tmp");temp.write_text(page,encoding="utf-8");temp.replace(PAGE)
 # Preserve old visuals exactly, add a relative link to the new result.
 for p in (BASE/"dashboard.html",BASE/"dashboard_template.html",BASE/"market_dashboard.html",BASE/"market_dashboard_template.html",BASE/"optimization_next"/"optimization_report.html"):
  if not p.exists():continue
  original=p.read_text(encoding="utf-8-sig")
  if "overnight_report.html" in original:continue
  link="../history_2008/overnight_report.html" if p.parent.name=="optimization_next" else "history_2008/overnight_report.html"
  nav=f'<div style="margin:10px 0 17px;padding:10px 14px;border:1px solid #31536b;border-radius:10px"><a href="{link}" style="color:#71aaff;text-decoration:none;font-weight:bold">2008–2026 长周期资讯增强与四档本金回放 ↗</a></div>'
  # Existing dashboards have an explicit main tag; otherwise leave intact.
  if "<main>" not in original:continue
  p.write_text(original.replace("<main>","<main>"+nav,1),encoding="utf-8")
 print("report",len(results),"replays",len(mdls),"model validations",PAGE.stat().st_size,flush=True)
if __name__=="__main__":render()

