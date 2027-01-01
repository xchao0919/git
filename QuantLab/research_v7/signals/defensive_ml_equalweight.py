"""V7 independent fixed conservative ensemble; no model refit, no forward data, no live accounts."""
import datetime as dt,hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
BASE=Path(__file__).resolve().parents[2];SRC=BASE/'research_v6/signals';OUT=BASE/'research_v7/signals'
QUALITY=SRC/'defensive_quality_2008_2026.parquet';ML=SRC/'rolling_ml_blend.parquet';CAL=BASE/'market/historical_qlib/calendars/day.txt'
KEY=['trade_date','instrument'];COLS=KEY+['score','raw_close','signal_date']

def hashfile(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()

def inp(path):
 x=pd.read_parquet(path,columns=COLS)
 assert x[KEY].notna().all().all() and not x.duplicated(KEY).any()
 assert np.isfinite(x['score']).all() and np.isfinite(x.raw_close).all() and x.raw_close.gt(0).all()
 assert x.trade_date.dt.year.between(2008,2026).all()
 x['own_rank']=x.groupby('trade_date',sort=False).score.rank(pct=True,method='average')
 return x

def main():
 a,b=inp(QUALITY),inp(ML);x=a.merge(b,on=KEY,how='outer',suffixes=('_def','_ml'),indicator=True,validate='one_to_one')
 both=x._merge.eq('both');left=x._merge.eq('left_only');right=x._merge.eq('right_only');cold=x.trade_date.dt.year.eq(2008)
 assert x.loc[both,'raw_close_def'].eq(x.loc[both,'raw_close_ml']).all()
 assert x.loc[both,'signal_date_def'].eq(x.loc[both,'signal_date_ml']).all()
 # Common-universe ranks comparable between engines; unmatched rows use own-universe ranks with the missing component neutral.
 for role in ('def','ml'):
  x[role+'_rank']=x['own_rank_'+role]
  x.loc[both&~cold,role+'_rank']=x.loc[both&~cold].groupby('trade_date',sort=False)['score_'+role].rank(pct=True,method='average')
 comb=(x.def_rank.fillna(.5)+x.ml_rank.fillna(.5))*.5-.5
 # 2008 ML cold-start is not a trained model. Use known defensive rank, and use 50%-weight cold-start only when defensive absent.
 comb.loc[cold&~right]=x.loc[cold&~right,'def_rank']-.5
 comb.loc[cold&right]=(x.loc[cold&right,'ml_rank']-.5)*.5
 x['score']=comb.astype('float32')
 x['raw_close']=x.raw_close_def.combine_first(x.raw_close_ml).astype('float32')
 x['signal_date']=x.signal_date_def.combine_first(x.signal_date_ml);x['datetime']=x.signal_date
 x['component_coverage']=np.select([cold&~right,cold&right,both,left,right],['2008_defensive','2008_coldstart_only','both','defensive_only','ml_only'],default='unexpected')
 x['defensive_original_score']=x.score_def.astype('float32');x['ml_original_score']=x.score_ml.astype('float32')
 x['defensive_rank']=x.def_rank.astype('float32');x['ml_rank']=x.ml_rank.astype('float32')
 cal=pd.DatetimeIndex(pd.to_datetime(CAL.read_text().splitlines())).union(pd.DatetimeIndex(['2026-12-31']))
 t=cal.get_indexer(x.trade_date);s=cal.get_indexer(x.signal_date)
 assert (s>=0).all() and (t>=0).all() and (t-s==1).all()
 assert not x.duplicated(KEY).any() and x.score.between(-.5,.5).all() and np.isfinite(x.score).all()
 assert not x.component_coverage.eq('unexpected').any()
 assert x.instrument.str.match(r'^(SH(600|601|603|605)|SZ(000|001|002|003))\d{3}$').all()
 keep=KEY+['score','raw_close','signal_date','datetime','defensive_rank','ml_rank','defensive_original_score','ml_original_score','component_coverage']
 out=x[keep].sort_values(['trade_date','score','instrument'],ascending=[True,False,True],kind='stable').reset_index(drop=True)
 p=OUT/'defensive_ml_equalweight_2008_2026.parquet';tmp=p.with_suffix('.tmp');out.to_parquet(tmp,compression='snappy',index=False);tmp.replace(p)
 rows=[]
 for year,g in out.groupby(out.trade_date.dt.year):
  rows.append({'year':int(year),'rows':len(g),'weeks':int(g.trade_date.nunique()),'positive_rows':int(g.score.gt(0).sum()),'components':{str(k):int(v) for k,v in g.component_coverage.value_counts().to_dict().items()}})
 manifest={'family':'defensive_ml_equalweight','created_at':dt.datetime.now().astimezone().isoformat(),'design_fixed':'No future labels loaded or model refitting; 50/50 cross-sectional ranks of frozen V6 quality and yearly rolling ML, common universe for paired ranks and own universe single-factor ranks; absent component neutral .5. Score centered at .5. For 2008 cold-start, use defensive when available and 50%-weighted deterministic cold-start only where defensive absent. All positive rows eligible subject to existing project filters; no manual symbol choices.','inputs':[{ 'file':str(f.relative_to(BASE).as_posix()),'sha256':hashfile(f)} for f in [QUALITY,ML,CAL,SRC/'rolling_ml_design.json',SRC/'defensive_manifest.json']], 'output':{'file':p.name,'sha256':hashfile(p),'rows':len(out),'positive_rows':int(out.score.gt(0).sum()),'first_trade':str(out.trade_date.min().date()),'last_trade':str(out.trade_date.max().date()),'common_price_disagreement_count':int(x.loc[both,'raw_close_def'].ne(x.loc[both,'raw_close_ml']).sum()),'common_signal_date_disagreement_count':int(x.loc[both,'signal_date_def'].ne(x.loc[both,'signal_date_ml']).sum()),'duplicate_keys':0,'nonadjacent_sessions':0},'coverage_by_year':rows,'limitations':['All 2008–2026 generations previously studied; this is fixed retrospective hypothesis, not clean blind sample.','Input family correlation possible (shared volatility/liquidity features), not independent votes in statistical sense.','Conservative revision dates/statement gaps remain; no newly sourced full valuation or event history.','Does not prove real fills or profitability. Existing execution framework determines trades; 2027 untouched.']}
 (OUT/'defensive_ml_equalweight_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
 print(json.dumps(manifest['output']),flush=True)
 print(out.component_coverage.value_counts().to_string(),flush=True)
if __name__=='__main__':main()
