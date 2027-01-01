"""Read public per-session price limits for replay days; explicit verified daily coverage."""
from pathlib import Path
import time,json,sqlite3,requests,re
ROOT=Path(__file__).resolve().parent;BASE=ROOT.parent
URL="https://www.dolthub.com/api/v1alpha1/chenditc/investment_data/master"
C=sqlite3.connect(ROOT/"price_limits.sqlite",timeout=30)
C.execute("PRAGMA journal_mode=WAL")
C.execute("CREATE TABLE IF NOT EXISTS limits(tradedate TEXT,symbol TEXT,pre_close REAL,up_limit REAL,down_limit REAL,PRIMARY KEY(tradedate,symbol))")
C.execute("CREATE TABLE IF NOT EXISTS coverage(tradedate TEXT PRIMARY KEY,expected INTEGER,stored INTEGER,complete INTEGER,reason TEXT)")
C.commit()
S=requests.Session()
def query(q):
 r=S.get(URL,params={"q":q},timeout=(10,25));r.raise_for_status()
 j=r.json()
 if j.get("query_execution_status")!="Success":raise ValueError("source SQL failed")
 return j["rows"]
def number(x):
 try:return float(x)
 except (ValueError,TypeError):return None
def main():
 days=list(json.loads((BASE/"annual_2026"/"calendar.json").read_text())["weekly_signal_map"])
 deadline=time.monotonic()+25*60
 for n,d in enumerate(days,1):
  if time.monotonic()>deadline:break
  rows=[];total=0
  try:
   total=int(query("SELECT COUNT(*) AS n FROM final_a_stock_limit WHERE tradedate='"+d+"'")[0]["n"])
   if not total:raise ValueError("No price limits")
   last=""
   time.sleep(.55)
   while len(rows)<total:
    batch=query(f"SELECT tradedate,symbol,pre_close,up_limit,down_limit FROM final_a_stock_limit WHERE tradedate='{d}' AND symbol > '{last}' ORDER BY symbol LIMIT 1000")
    if not batch:raise ValueError("Empty page")
    newlast=batch[-1]["symbol"]
    if not re.fullmatch(r"[A-Z0-9]{1,16}",newlast) or newlast<=last:raise ValueError("Invalid cursor")
    rows.extend(batch);last=newlast
    if len(rows)>total:raise ValueError("Unexpected row count")
    time.sleep(.55)
   if len({r["symbol"] for r in rows})!=total or any(r["tradedate"]!=d for r in rows):raise ValueError("Coverage mismatch")
   data=[(r["tradedate"],r["symbol"],number(r["pre_close"]),number(r["up_limit"]),number(r["down_limit"])) for r in rows]
   with C:
    C.executemany("INSERT OR REPLACE INTO limits VALUES (?,?,?,?,?)",data)
    C.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?)",(d,total,len(data),1,""))
   print("LIMIT",n,len(days),d,total,flush=True)
  except Exception as e:
   with C:C.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?)",(d,total,len(rows),0,type(e).__name__))
   print("LIMIT missing",d,type(e).__name__,flush=True)
   time.sleep(3)
 print("LIMIT COLLECTION DONE",flush=True)
 summary={"dates_expected":len(days),"dates_complete":C.execute("SELECT COUNT(*) FROM coverage WHERE complete=1").fetchone()[0],"rows":C.execute("SELECT COUNT(*) FROM limits").fetchone()[0],"provider":URL,"note":"Community data; actual limit prices, not actual open liquidity. Missing or invalid limit records block fills."}
 (ROOT/"limit_collection_result.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
if __name__=="__main__":main()

