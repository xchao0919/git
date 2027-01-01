"""Immutable research snapshots; no forward account access or order writes."""
from pathlib import Path
import hashlib,json,shutil,datetime as dt
import pandas as pd
BASE=Path(__file__).resolve().parents[2];ROOT=BASE/"research_v5"/"snapshots";V4=BASE/"history_2008"/"retrain_v4"
YEARS=[2012,2015,2018,2020,2022,2024,2025,2026]
def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(1048576),b""):h.update(chunk)
    return h.hexdigest()
def verify():
    m=json.loads((ROOT/"manifest.json").read_text(encoding="utf8"))
    for row in m["signals"]:
        p=ROOT/row["file"];assert digest(p)==row["sha256"]
        d=pd.read_parquet(p,columns=["datetime","trade_date","instrument","score"])
        assert len(d)==row["rows"] and (d.datetime<d.trade_date).all() and not d.duplicated(["instrument","trade_date"]).any()
    for row in m["reference_inputs"]:
        assert digest(BASE/row["path"])==row["sha256"],"Referenced input changed: "+row["path"]
    print("Verified immutable signal files:",len(m["signals"]),"rows:",sum(x["rows"] for x in m["signals"]))
def create():
    if (ROOT/"manifest.json").exists():verify();return
    sig=[]
    for y in YEARS:
        path=V4/f"{y}_net10_base_signals.parquet";local=ROOT/path.name
        d=pd.read_parquet(path)
        assert (d.datetime<d.trade_date).all() and d.trade_date.dt.year.eq(y).all() and not d.duplicated(["instrument","trade_date"]).any()
        shutil.copy2(path,local)
        assert digest(local)==digest(path)
        sig.append({"year":y,"file":local.name,"sha256":digest(local),"rows":len(d),"signal_first":str(d.datetime.min().date()),"signal_last":str(d.datetime.max().date()),"execution_first":str(d.trade_date.min().date()),"execution_last":str(d.trade_date.max().date()),"model_sha256":digest(V4/f"{y}_net10_base_model.txt")})
    refs=[BASE/"history_2008/retrain_replay_v4.py",BASE/"history_2008/risk_turnover_v3.py",BASE/"history_2008/execution_v2.py",BASE/"history_2008/index_regimes/sh000300_daily.csv",BASE/"history_2008/public_events.sqlite",V4/"replays/verified_source.sqlite",BASE/"market/historical_qlib/calendars/day.txt"]
    m={"schema":"quantlab-research-snapshot-v1","created_at":dt.datetime.now().astimezone().isoformat(),"signals":sig,"reference_inputs":[{"path":x.relative_to(BASE).as_posix(),"sha256":digest(x),"size":x.stat().st_size} for x in refs],"rules":{"model":"net10_base historical yearly V4 model only","base":"V4 combined risk rules","variants":["ATR size","ATR size plus close-trigger exit"],"atr":"14 prior valid daily normalized true ranges; no future data", "risk_budget":.01,"max_weight":.2,"stop_multiple":2,"target_multiple":3,"funds":[5000,10000,15000,20000],"historical_diagnostic":True,"select_stocks":"existing independent QuantLab ranks/rules only","future_accounts_unchanged":True}}
    tmp=ROOT/"manifest.tmp";tmp.write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding="utf8");tmp.replace(ROOT/"manifest.json");verify()
if __name__=="__main__":create()

