from pathlib import Path
import pandas as pd,numpy as np,json
ROOT=Path(__file__).resolve().parents[2]; PT=ROOT/'research_v6'/'signals'
src=ROOT/'history_2008'/'retrain_v4'/'training_features.parquet'
z=pd.read_parquet(src,columns=['net20','gross20','raw_close','trade_date','end20']).reset_index().rename(columns={'datetime':'signal_date'})
# Correct 2008 stamp duty for all rank diagnostics; approximate transfer/commission.
v=np.maximum(100,np.floor(3000/(z.raw_close*100))*100)*z.raw_close
td=z.trade_date;e=z.end20
fb=np.maximum(5,v*.0003)/v+.0005+np.select([td.lt('2008-04-24'),td.lt('2008-09-19')],[.003,.001],default=0)+np.where(td.lt('2022-04-29'),.00002,.00001)
fs=np.maximum(5,v*.0003)/v+.0005+np.select([e.lt('2008-04-24'),e.lt('2023-08-28')],[.003,.001],default=.0005)+np.where(e.lt('2022-04-29'),.00002,.00001)
z['adj_net20']=((1+z.gross20)*(1-fs)/(1+fb)-1).replace([np.inf,-np.inf],np.nan)
z=z[['instrument','signal_date','trade_date','adj_net20','end20']]
results={}
for n in ['rolling_ml_blend','defensive_momentum','defensive_lowrisk_2008_2026','defensive_quality_2008_2026']:
 a=pd.read_parquet(PT/(n+'.parquet'),columns=['instrument','signal_date','trade_date','score'])
 a=a.merge(z,on=['instrument','signal_date','trade_date'],how='left',validate='one_to_one')
 a['pct_rank']=a.groupby('trade_date').score.rank(pct=True,method='average')
 # Selection independent of outcome availability; censor unavailable/missing endpoints only for evaluation, explicitly report.
 a.loc[a.end20.gt('2026-12-31'),'adj_net20']=np.nan
 t=a[a.pct_rank.gt(.9)]
 rt=t.groupby('trade_date').adj_net20.mean()
 ra=a.groupby('trade_date').adj_net20.mean()
 excess=(rt-ra).dropna()
 yr=[]
 for y in range(2008,2027):
  p=excess[excess.index.year==y];q=rt[rt.index.year==y];r=ra[ra.index.year==y]
  yr.append(dict(year=y,weeks=len(p),top_pct=float(q.mean()*100),all_pct=float(r.mean()*100),excess_pp=float(p.mean()*100)))
 results[n]=dict(rows=len(a),coverage=float(a.adj_net20.notna().mean()),top_coverage=float(t.adj_net20.notna().mean()),avg_top_pct=float(rt.mean()*100),avg_all_pct=float(ra.mean()*100),avg_excess_pp=float(excess.mean()*100),positive_years=sum(x['excess_pp']>0 for x in yr),annual=yr)
 print(n,results[n]['avg_excess_pp'],results[n]['positive_years'],flush=True)
idx=pd.read_csv(ROOT/'history_2008'/'index_regimes'/'sh000300_daily.csv',parse_dates=['date']).set_index('date').sort_index().close
idx=idx.loc['2008':'2026'];assert len(idx)==4618
nav=10000*idx/idx.iloc[0];dd=(nav/nav.cummax()-1).min()*100
benchmark=dict(initial=10000,final=float(nav.iloc[-1]),return_pct=float((nav.iloc[-1]/10000-1)*100),drawdown_pct=float(dd),days=len(nav),note='CSI300 price index only, normalized first 2008 trading-day close (not investable/fill or total return)',curve=[[str(d.date()),float(v)] for d,v in nav.items()])
out={'diagnostic':'Overlapping future 20 session labels for rank assessment only, no continuous balance, execution, T+1, or actual portfolio returns. All 2008-2026 years already research and labels with missing endpoints censored; not untouched holdout. Reference index is non-investable price benchmark.', 'results':results,'benchmark':benchmark}
(PT/'rank_diagnostics.json').write_text(json.dumps(out,indent=2,allow_nan=False),encoding='utf8')
print('benchmark',benchmark['return_pct'],dd)

