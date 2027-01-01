"""Anonymous self-contained report of the research diagnostics."""
from pathlib import Path
import json,html,sqlite3
import pandas as pd
ROOT=Path(__file__).resolve().parent;BASE=ROOT.parent
def load(p):return json.loads((ROOT/p).read_text(encoding="utf8"))
old=json.loads((BASE/"annual_2026"/"portfolio_metrics.json").read_text())[0]
risk=load("risk_replay/portfolio_metrics.json")[0]
cand=load("candidate_replay_result.json")
low=load("low_turnover_result.json")
aware=load("risk_aware_result.json")["replay"][0]
ab=load("ablation_result.json")
walk=load("walkforward_result.json")["years"]
counts=load("collection_result.json")
research=load("final_result.json")
rows=[("原全市场",old),("原模型＋风险公告过滤",risk),("纯行情增强（周）",cand["price_only"][0]),("财报＋公告增强（周）",cand["price_plus_public"][0]),("纯行情（4周）",low["price_only"][0]),("财报＋公告（4周）",low["price_plus_public"][0]),("成本阈值候选",aware)]
abl=[("纯行情",ab["results"]["price_fixed"]["replay"][0]),("仅加财报",ab["results"]["finance_fixed"]["replay"][0]),("仅加公告",ab["results"]["announcements_fixed"]["replay"][0]),("财报＋公告",ab["results"]["combined_fixed"]["replay"][0])]
yr=[(y,walk[y][0]) for y in ["2024","2025","2026"]]
def table(xs):
 s="<table><thead><tr><th>版本</th><th>期末账面</th><th>最大回撤</th><th>交易成本</th><th>成交笔数</th><th>缺报价持仓日</th></tr></thead><tbody>"
 for name,m in xs:s+=f'<tr><td>{html.escape(name)}</td><td>¥{m["final_equity"]:,.2f}</td><td>{m["max_drawdown_pct"]:.1f}%</td><td>¥{m["fees"]:,.2f}</td><td>{m["trades"]}</td><td>{m["stale_holding_days"]}</td></tr>'
 return s+"</tbody></table>"
def bars(xs):
 ceiling=max(10000,max(m["final_equity"] for _,m in xs))*1.07
 return "".join(f'<div class="barrow"><span>{html.escape(n)}</span><div class="bartrack"><div class="bar" style="width:{min(100,m["final_equity"]/ceiling*100):.2f}%;background:{"#188266" if m["final_equity"]>=10000 else "#326c9e"}"></div><i style="left:{10000/ceiling*100:.2f}%"></i></div><strong>¥{m["final_equity"]:,.0f}</strong></div>' for n,m in xs)
series=[("原全市场",BASE/"annual_2026"/"all_market_equity.csv","#9c5966"),("退市公告过滤",ROOT/"risk_replay"/"risk_guard_equity.csv","#9b7958"),("纯行情",ROOT/"replay_price_only"/"price_only_equity.csv","#6b8fa5"),("财报＋公告",ROOT/"replay_price_plus_public"/"price_plus_public_equity.csv","#067a8c"),("ETF双均线参考（至12月30日）",BASE/"annual_2026"/"etf_ma_equity.csv","#737c8c")]
def svg_curve():
 W,H=920,330;L=60;R=895;T=18;B=282
 traces=[];lo=0;hi=15000
 s=f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="2026历史诊断净值曲线">'
 for k in range(0,15001,3000):
  y=B-(B-T)*k/hi
  s+=f'<line x1="{L}" y1="{y}" x2="{R}" y2="{y}" stroke="#dfe4ea"/><text x="{L-10}" y="{y+4}" text-anchor="end" font-size="11">{k:,}</text>'
 for name,p,c in series:
  d=pd.read_csv(p)
  col="equity" if "equity" in d.columns else next(x for x in d.columns if "equity" in x.lower())
  datecol="date" if "date" in d.columns else d.columns[0]
  dates=pd.to_datetime(d[datecol]);x=(dates-pd.Timestamp("2026-01-01")).dt.days/(pd.Timestamp("2026-12-31")-pd.Timestamp("2026-01-01")).days
  pts=" ".join(f'{L+(R-L)*a:.1f},{B-(B-T)*float(v)/hi:.1f}' for a,v in zip(x,d[col]) if pd.notna(v))
  s+=f'<polyline points="{pts}" stroke="{c}" fill="none" stroke-width="2.5" stroke-linejoin="round"/>'
  traces.append(f'<span style="color:{c}">● {html.escape(name)}</span>')
 for m in (1,3,5,7,9,11):
  t=pd.Timestamp(year=2026,month=m,day=1);x=L+(R-L)*(t-pd.Timestamp("2026-01-01")).days/364
  s+=f'<text x="{x}" y="304" font-size="12" text-anchor="middle">{m}月</text>'
 return s+"</svg><div class='legend'>"+"　".join(traces)+"</div>"
def main():
 try:
  with sqlite3.connect(ROOT/"public_events.sqlite") as c:
   categories=c.execute("SELECT type,COUNT(*) FROM announcements GROUP BY type").fetchall()
 except sqlite3.Error:categories=[]
 trans={"award":"中标","tender":"招标","risk":"风险警示","delist":"终止上市"}
 cat=" / ".join(f'{trans.get(k,k)} {v:,}' for k,v in categories)
 size=(ROOT/"public_events.sqlite").stat().st_size/1e6
 c=research["price_plus_public"]["diagnostic_2026"]
 style="""*{box-sizing:border-box}body{font-family:system-ui,'Microsoft YaHei',sans-serif;background:#f3f6fa;color:#182536;margin:0;padding:18px}main{max-width:1060px;margin:auto}h1{font-size:27px;margin:0 0 8px}h2{font-size:20px;margin-top:0}.muted{color:#5b6978;font-size:13px}.alert{background:#fff4de;border-left:4px solid #b88123;padding:13px;border-radius:8px;margin:15px 0}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.kpi,section{background:white;padding:18px;border-radius:13px;border:1px solid #dde5ef}.kpi strong{display:block;font-size:25px;color:#165b79}.kpi small{color:#526578}section{margin:14px 0;overflow:auto}table{border-collapse:collapse;width:100%;min-width:530px;font-size:14px}th,td{padding:10px;text-align:right;border-bottom:1px solid #e8edf2}td:first-child,th:first-child{text-align:left}th{background:#edf3f7;color:#4c6074}svg{width:100%;height:auto}.legend{font-size:12px;line-height:1.8}.barrow{display:grid;grid-template-columns:145px minmax(70px,1fr) 83px;align-items:center;gap:9px;font-size:13px;margin:10px 0}.bartrack{height:14px;background:#e9eef3;border-radius:6px;position:relative}.bartrack i{position:absolute;width:2px;height:19px;background:#363636;top:-2px}.bar{height:14px;border-radius:6px}.barrow strong{text-align:right}a{color:#236a8d}.note{font-size:13px;line-height:1.7;color:#526578}@media(max-width:550px){body{padding:10px}.grid{grid-template-columns:1fr 1fr}.kpi,section{padding:13px}.barrow{grid-template-columns:105px 1fr 70px;gap:5px}.kpi strong{font-size:20px}h1{font-size:23px}}"""
 out=f"""<!DOCTYPE html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QuantLab 量化优化研究</title><style>{style}</style><main><h1>QuantLab · 资讯增强与滚动验证</h1><div class="muted">2026-12-31 | 独立历史实验 · 匿名展示 · 非实时交易</div><div class="alert"><strong>研究诊断，非实盘收益。</strong> 未完整核算公司行为及实际涨跌停/盘口约束；2026已被研究，不是全新样本外检验。当前独立一万元 ETF 模拟账户和原模型均未被替换。</div><div class="grid"><div class="kpi"><strong>{counts["financial_rows"]:,}</strong><small>公开财报记录（2022–2026）</small></div><div class="kpi"><strong>{counts["events"]:,}</strong><small>关键公告索引（标题和发布时间）</small></div><div class="kpi"><strong>{size:.1f} MB</strong><small>资讯数据库文件大小</small></div></div><section><h2>一万元历史回放 · 2026</h2>{svg_curve()}<p class="note">同一旧撮合规则，新增风险过滤、价格和流动性筛选等对照；ETF 双均线参照仅至12月30日且口径不同。</p>{bars(rows)}{table(rows)}</section><section><h2>资讯消融 · 同一组参数</h2>{bars(abl)}{table(abl)}<p class="note">消融对照中所有版本采用同样的公开退市风险过滤。完整资讯增强模型排名 IC 为 {c["rank_ic"]:.3f}；前10%股票五日平均仍为 {c["top_mean"]*100:.2f}%，不是实际组合收益。招投标关键词并不等于中标金额或完整项目招标文件。</p></section><section><h2>跨年滚动验证 · 每年独立一万元</h2>{bars(yr)}{table(yr)}<p class="note">参数选择仅用前一年，拟合仅使用当年之前的数据，决策候选不按未来报价存在性筛选。由于研究流程构建于事后、标的公司行为未完整核算，所有年度仍是诊断，不是可靠实盘回报。</p></section><section><h2>数据与下一步</h2><p>财报：营收、净利润同比、ROE、利润率、报告年龄；公告：近30天中标、招标、风险警示和终止上市关键词事件计数。严格按披露/修订日期之后可见。</p><p>{html.escape(cat)}</p><p class="note">已核验四种关键词在60个月查询均完成；这不是完整市场新闻或招标数据库。财报最新修订时间为保守可用日期，不能把公告日后的修订提前使用。真实涨跌停数据源最新仅覆盖至2023-06-12，仍需补充历史ST、停牌、退市和除权除息信息。</p><p class="note">来源：<a href="https://www.cninfo.com.cn/new/fulltextSearch">巨潮资讯网</a>、<a href="https://data.eastmoney.com/">东方财富公开财报数据</a>、<a href="https://github.com/chenditc/investment_data">Qlib社区历史行情</a>。图表仅展示独立历史虚拟实验，无个人标识。</p></section></main></html>"""
 (ROOT/"optimization_report.html").write_text(out,encoding="utf-8")
 print("REPORT",len(out),"bytes",flush=True)
if __name__=="__main__":main()

