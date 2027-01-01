from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import json, re, sqlite3, requests, time
import pandas as pd
BASE=Path(__file__).resolve().parent
ROOT=BASE/"market"
URL="https://www.dolthub.com/api/v1alpha1/chenditc/investment_data/master"
HISTORY=json.loads((ROOT/"historical_metadata.json").read_text(encoding="utf-8"))
def query(q):
    r=requests.get(URL,params={"q":q},timeout=(12,35))
    r.raise_for_status()
    j=r.json()
    if j.get("query_execution_status")!="Success":raise RuntimeError(j.get("query_execution_message","Query failed"))
    return j["rows"]
def main():
    now=datetime.now(ZoneInfo("Asia/Shanghai"))
    date=now.date().isoformat()
    if now.weekday()>=5 or (now.hour,now.minute)<(17,0):
        print("Not a completed weekday session; no update.");return
    if date<=HISTORY["calendar_end"]:
        print("Date already in archival coverage.");return
    db=sqlite3.connect(ROOT/"daily_increment.sqlite")
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS daily(tradedate TEXT, symbol TEXT, open REAL, high REAL, low REAL, close REAL, adjclose REAL, volume REAL, amount REAL, PRIMARY KEY(tradedate,symbol))")
        db.execute("CREATE TABLE IF NOT EXISTS verified_day(tradedate TEXT PRIMARY KEY, expected INTEGER, stored INTEGER, retrieved_at TEXT)")
        existing=db.execute("SELECT stored FROM verified_day WHERE tradedate=?",(date,)).fetchone()
    if existing:
        print("Already verified:",date,existing[0]);db.close();return
    total=int(query("SELECT COUNT(*) AS n FROM final_a_stock_eod_price WHERE tradedate='"+date+"'")[0]["n"])
    if total<4000:
        print("Not enough completed market rows; no data written:",date,total);db.close();return
    rows=[];last=""
    while len(rows)<total:
        q="SELECT tradedate,symbol,open,high,low,close,adjclose,volume,amount FROM final_a_stock_eod_price WHERE tradedate='"+date+"' AND symbol > '"+last+"' ORDER BY symbol LIMIT 1000"
        batch=query(q)
        if not batch:raise RuntimeError("Incomplete batch")
        newlast=batch[-1]["symbol"]
        if not re.fullmatch(r"[A-Z0-9]{1,16}",newlast) or newlast<=last:raise RuntimeError("Invalid cursor")
        rows.extend(batch);last=newlast
        if len(rows)>total:raise RuntimeError("Unexpected row count")
        print("Incremental rows",len(rows),"/",total,flush=True)
        time.sleep(0.45)
    frame=pd.DataFrame(rows)
    if len(frame)!=total or not frame.symbol.is_unique or set(frame.tradedate)!={date}:
        raise RuntimeError("Coverage validation failed")
    for col in ["open","high","low","close","adjclose","volume","amount"]:
        frame[col]=pd.to_numeric(frame[col],errors="coerce")
    if frame.close.isna().any() or (frame.close<=0).any():raise RuntimeError("Invalid close prices")
    records=[tuple(None if pd.isna(v) else v for v in row) for row in frame[["tradedate","symbol","open","high","low","close","adjclose","volume","amount"]].itertuples(index=False,name=None)]
    with db:
        db.executemany("INSERT INTO daily VALUES (?,?,?,?,?,?,?,?,?)",records)
        db.execute("INSERT INTO verified_day VALUES(?,?,?,?)",(date,total,len(frame),now.isoformat()))
    db.close()
    print("Verified completed market daily data:",date,len(frame))
if __name__=="__main__":main()

