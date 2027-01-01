from pathlib import Path
from datetime import datetime
import pandas as pd
import json
BASE=Path(__file__).resolve().parent
a=json.loads((BASE/"paper"/"account.json").read_text(encoding="utf-8"))
eq=pd.read_csv(BASE/"equity.csv",index_col=0,parse_dates=True).Equity
df=pd.read_csv(BASE/"510300_daily.csv",index_col=0,parse_dates=True).reindex(eq.index)
p=float(df.iloc[61].Open)
shares=int(10000*.95/float(df.iloc[60].Close)//100)*100
while shares*p+max(5,shares*p*.0003)+shares*p*.0005>10000:shares-=100
cash=10000-shares*p-max(5,shares*p*.0003)-shares*p*.0005
hold=pd.Series(10000.,index=eq.index)
hold.iloc[61:]=cash+shares*df.Close.iloc[61:]
def dd(s):return float((s/s.cummax()-1).min()*100)
def points(s):return [[x.strftime("%Y-%m-%d"),round(float(y),2)] for x,y in s.items()]
m=pd.read_csv(BASE/"qlib_metrics.csv",index_col=0).value.to_dict()
pred=pd.read_csv(BASE/"qlib_predictions.csv")
paper=a.get("history") or [{"date":a["asof"],"equity":a["equity"]}]
data={"account":a,"metrics":m,"naiveAccuracy":float((pred.actual>0).mean()),
"paper":[[x["date"],x["equity"]] for x in paper],"back":points(eq),"hold":points(hold),
"comparison":[{"name":"20/60 日均线","final":float(eq.iloc[-1]),"ret":float((eq.iloc[-1]/10000-1)*100),"dd":dd(eq),"kind":"规则策略"},
{"name":"被动持有参考","final":float(hold.iloc[-1]),"ret":float((hold.iloc[-1]/10000-1)*100),"dd":dd(hold),"kind":"基准对照"}]}
template=(BASE/"dashboard_template.html").read_text(encoding="utf-8-sig")
out=BASE/"dashboard.html"
tmp=out.with_suffix(".tmp")
tmp.write_text(template.replace("__DATA__",json.dumps(data,ensure_ascii=False,allow_nan=False).replace("<","\\u003c")),encoding="utf-8")
tmp.replace(out)
print("Dashboard generated; historical comparison:",data["comparison"])

