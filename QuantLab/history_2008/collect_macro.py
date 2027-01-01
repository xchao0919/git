"""Download public macro series as reference snapshots. Publication/vintage not established; no trading signal."""
from pathlib import Path
import json,time,inspect
import akshare as ak
ROOT=Path(__file__).resolve().parent
OUT=ROOT/"macro_reference";OUT.mkdir(exist_ok=True)
series=["macro_china_cpi","macro_china_ppi","macro_china_pmi","macro_china_gdp","macro_china_money_supply_em","macro_china_social_financing"]
summary={}
for name in series:
 try:
  f=getattr(ak,name)
  src=inspect.getsource(f)
  urls=[ln.strip() for ln in src.splitlines() if "http" in ln]
  d=f()
  if d.empty:raise RuntimeError("No rows")
  d.to_csv(OUT/(name+".csv"),index=False,encoding="utf-8-sig")
  summary[name]={"rows":len(d),"columns":list(map(str,d.columns)),"first":str(d.iloc[0].to_dict()),"last":str(d.iloc[-1].to_dict()),"provider_references":urls[:5],"publication_vintage_verified":False}
  print(name,len(d),flush=True)
 except Exception as e:
  summary[name]={"error":type(e).__name__+":"+str(e)[:160]}
  print(name,"FAILED",type(e).__name__,flush=True)
 (OUT/"metadata.json").write_text(json.dumps({"series":summary,"note":"Macro reference data obtained from public aggregator; some are revised historic values. Do not use as predictive backtest features until original release timestamps and vintages are verified. Official sources: https://data.stats.gov.cn/ ; https://www.stats.gov.cn/sj/fbrc/ ; https://www.pbc.gov.cn/."},ensure_ascii=False,indent=2),encoding="utf8")
 time.sleep(1)
print("MACRO REFERENCE COMPLETE",flush=True)

