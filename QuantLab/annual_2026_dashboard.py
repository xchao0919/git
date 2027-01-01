from pathlib import Path
import pandas as pd,json
BASE=Path(__file__).resolve().parent
OUT=BASE/"annual_2026"
metrics=json.loads((OUT/"portfolio_metrics.json").read_text())+json.loads((OUT/"etf_metrics.json").read_text())
curves={}; monthly={}
for m in metrics:
    k=m["name"];df=pd.read_csv(OUT/(k+"_equity.csv"))
    curves[k]=[[str(r.date),round(float(r.equity),2)] for r in df.itertuples()]
    df["date"]=pd.to_datetime(df.date)
    month=df.groupby(df.date.dt.month).equity.last()
    prev=10000.; vals=[]
    for i in range(1,13):
        if i in month.index:
            v=float(month.loc[i]);vals.append(round((v/prev-1)*100,4));prev=v
        else:vals.append(None)
    monthly[k]=vals
trades={k:json.loads(pd.read_csv(OUT/(k+"_trades.csv")).to_json(orient="records")) for k in ("all_market","mainboard")}
data={"metrics":metrics,"curves":curves,"monthly":monthly,"trades":trades}
template=(BASE/"annual_2026_dashboard_template.html").read_text(encoding="utf-8-sig")
dst=BASE/"annual_2026_dashboard.html"
tmp=dst.with_suffix(".tmp")
tmp.write_text(template.replace("__DATA__",json.dumps(data,ensure_ascii=False,allow_nan=False).replace("<","\\u003c")),encoding="utf-8")
tmp.replace(dst)
print("Annual report created. End assets:",[(m["name"],round(m["final_equity"],2)) for m in metrics])

