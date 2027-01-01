from pathlib import Path
import json, pandas as pd
from pypinyin import lazy_pinyin, Style
BASE=Path(__file__).resolve().parent
ROOT=BASE/"market"
data={"meta":json.loads((ROOT/"rank_metadata.json").read_text()),"metrics":json.loads((ROOT/"market_model_metrics.json").read_text()),"history":json.loads((ROOT/"historical_metadata.json").read_text())}
df=pd.read_csv(ROOT/"market_rank.csv",dtype={"code":str})
df["pinyin"]=df.name.fillna("").map(lambda x:"".join(lazy_pinyin(str(x))))
df["initials"]=df.name.fillna("").map(lambda x:"".join(lazy_pinyin(str(x),style=Style.FIRST_LETTER)))
data["rows"]=json.loads(df[["rank","code","pinyin","initials","symbol","name","exchange","raw_close","r20","r60","model_score","min_lot_cost","research_eligible"]].to_json(orient="records",force_ascii=False))
out=BASE/"market_dashboard.html"
tmp=out.with_suffix(".tmp")
tmp.write_text((BASE/"market_dashboard_template.html").read_text(encoding="utf-8-sig").replace("__DATA__",json.dumps(data,ensure_ascii=False,allow_nan=False).replace("<","\\u003c")),encoding="utf-8")
tmp.replace(out)
print("Market dashboard generated:",data["meta"])


