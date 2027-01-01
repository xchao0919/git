from pathlib import Path
import akshare as ak
import pandas as pd
import datetime as dt
base=Path(__file__).resolve().parent
out=base/"market"
out.mkdir(exist_ok=True)
parts=[]
def part(fn,market,codecol,namecol,board=None):
    try:
        d=fn()
        t=d[[codecol,namecol]].copy()
        t.columns=["code","name"]
        t["code"]=t.code.astype(str).str.strip().str.zfill(6)
        t=t[t.code.str.fullmatch(r"\d{6}")]
        t["exchange"]=market
        t["board"]=board or market
        parts.append(t)
        print(market,board,len(t),flush=True)
    except Exception as e:
        print("Unavailable",market,board,type(e).__name__,flush=True)
part(lambda:ak.stock_info_sh_name_code(symbol="主板A股"),"SH","证券代码","证券简称","Main")
part(lambda:ak.stock_info_sh_name_code(symbol="科创板"),"SH","证券代码","证券简称","STAR")
part(lambda:ak.stock_info_sz_name_code(symbol="A股列表"),"SZ","A股代码","A股简称")
part(ak.stock_info_bj_name_code,"BJ","证券代码","证券简称")
if len(parts)!=4:raise RuntimeError("Incomplete exchange listings; keeping previous verified universe")
df=pd.concat(parts,ignore_index=True)
df=df.drop_duplicates(["exchange","code"]).sort_values(["exchange","code"])
df["queried_at"]=dt.datetime.now().isoformat(timespec="seconds")
df.to_csv(out/"universe.csv",index=False,encoding="utf-8-sig")
print("Verified exchange list rows:",len(df),df.groupby("exchange").size().to_dict(),flush=True)


