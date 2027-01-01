import json,sqlite3,time,baostock as bs
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];ROOT=BASE/"talyx_reference"
signals=json.loads((ROOT/"full_market_signals.json").read_text(encoding="utf8"));syms=signals["selected"]
src=sqlite3.connect((BASE/"history_2008/execution_v2/verified_source.sqlite").resolve().as_uri()+"?mode=ro&immutable=1",uri=True)
dst=sqlite3.connect(ROOT/"talyx_verified_2026.sqlite")
dst.execute("CREATE TABLE IF NOT EXISTS cache(symbol TEXT PRIMARY KEY,bars TEXT,dividends TEXT,origin TEXT)")
dst.commit()
def rows(r):
 a=[]
 while r.error_code=="0" and r.next():a.append(dict(zip(r.fields,r.get_row_data())))
 if r.error_code!="0":raise RuntimeError(r.error_code)
 time.sleep(.25)
 return a
login=False;used=new=failed=0
try:
 for i,s in enumerate(syms,1):
  if dst.execute("SELECT 1 FROM cache WHERE symbol=?",(s,)).fetchone():continue
  code=s[-2:].lower()+"."+s[3:9];prior=s[-2:]+s[3:9]
  raw=src.execute("SELECT bars,dividends FROM cache WHERE symbol=? AND year=2026",(prior,)).fetchone()
  if raw:b,d=map(json.loads,raw);origin="verified QuantLab BaoStock cache";used+=1
  else:
   try:
    if not login:
     r=bs.login()
     if r.error_code!="0":raise RuntimeError(r.error_code)
     login=True
    b=rows(bs.query_history_k_data_plus(code,"date,code,open,high,low,close,preclose,volume,tradestatus,isST",start_date="2025-12-01",end_date="2026-12-31",frequency="d",adjustflag="3"))
    d=rows(bs.query_dividend_data(code,year="2026",yearType="operate"));origin="BaoStock direct";new+=1
   except Exception as exc:
    failed+=1;print("SOURCE MISSING",s,type(exc).__name__,flush=True);time.sleep(2);continue
  if not all(x["code"]==code for x in b+d) or len({x["date"] for x in b})!=len(b):
   failed+=1;print("INVALID",s,flush=True);continue
  dst.execute("INSERT INTO cache VALUES(?,?,?,?)",(s,json.dumps(b),json.dumps(d),origin));dst.commit()
  if i%10==0 or i==len(syms):print("Verified",i,"/",len(syms),"cached",used,"new",new,"missing",failed,flush=True)
finally:
 if login:bs.logout()
 src.close()
 n=dst.execute("SELECT COUNT(*) FROM cache").fetchone()[0];dst.close()
 print("Collected",n,"/",len(syms),"distinct program-selected stocks",flush=True)

