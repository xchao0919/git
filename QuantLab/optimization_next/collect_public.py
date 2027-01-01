"""Compact public financial statement and issuer event collector. No PII or trading."""
import json, time, re, html, sqlite3, sys, os
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parent
TZ=ZoneInfo("Asia/Shanghai")
CN="https://www.cninfo.com.cn/new/hisAnnouncement/query"
EM="https://datacenter-web.eastmoney.com/api/data/v1/get"
HEAD={"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/new/fulltextSearch","Origin":"https://www.cninfo.com.cn"}
DEADLINE=time.monotonic()+32*60
def db():
 c=sqlite3.connect(ROOT/"public_events.sqlite",timeout=30)
 c.execute("PRAGMA journal_mode=WAL")
 return c
def init():
 with db() as c:
  c.executescript("""CREATE TABLE IF NOT EXISTS financial(symbol TEXT,period TEXT,notice TEXT,updated TEXT,available TEXT,revenue REAL,profit REAL,yoy_revenue REAL,yoy_profit REAL,roe REAL,gross_margin REAL,source TEXT,PRIMARY KEY(symbol,period));
  CREATE TABLE IF NOT EXISTS announcements(id TEXT PRIMARY KEY,code TEXT,published TEXT,available TEXT,title TEXT,type TEXT,url TEXT);
  CREATE TABLE IF NOT EXISTS coverage(kind TEXT,scope TEXT,complete INTEGER,expected INTEGER,stored INTEGER,reason TEXT,PRIMARY KEY(kind,scope));""")
def request(s, method, url, **kw):
 for i in range(2):
  try:
   r=s.request(method,url,timeout=(8,18),**kw)
   r.raise_for_status()
   return r.json()
  except (requests.RequestException,ValueError):
   if i==1: raise
   time.sleep(2)
def coverage(kind,scope,ok,expected,stored,reason=""):
 with db() as c:c.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?)",(kind,scope,int(ok),expected,stored,reason[:200]))
def financial():
 s=requests.Session()
 # Newest Q3 first, then remaining quarter periods; each full period atomic.
 periods=[f"{y}-09-30" for y in range(2022,2027)]
 periods += [f"{y}-{q}" for y in range(2022,2027) for q in ["03-31","06-30","12-31"] if not (y==2026 and q=="12-31")]
 for period in periods:
  if time.monotonic()>DEADLINE:return
  rows=[]; expected=0
  try:
   page=1
   while True:
    j=request(s,"get",EM,params={"reportName":"RPT_LICO_FN_CPD","columns":"SECURITY_CODE,SECUCODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE,TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,YSTZ,SJLTZ,WEIGHTAVG_ROE,XSMLL","pageSize":500,"pageNumber":page,"filter":f"(REPORTDATE='{period}')","sortColumns":"SECURITY_CODE","sortTypes":"1","source":"WEB","client":"WEB"})
    r=j.get("result")
    if not j.get("success") or not r: raise ValueError("missing financial result")
    expected=int(r["count"]); pages=int(r["pages"])
    batch=r["data"]
    if not batch: raise ValueError("empty page")
    rows.extend(batch)
    if page>=pages:break
    if page>=100 or time.monotonic()>DEADLINE:raise TimeoutError("bounded collection")
    page+=1;time.sleep(.6)
   distinct={str(x.get("SECUCODE")):x for x in rows}
   if len(rows)!=expected or len(distinct)!=expected:raise ValueError("row count or duplicates mismatch")
   out=[]
   for x in rows:
    parts=str(x.get("SECUCODE","")).split(".")
    if len(parts)!=2 or parts[1] not in ("SH","SZ","BJ"):continue
    notice=str(x.get("NOTICE_DATE") or "")[:10]; update=str(x.get("UPDATE_DATE") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",notice):continue
    # Latest available revision date, conservative; no hindsight restatement.
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",update):continue
    available=max(notice,update)
    if available<period:continue
    out.append((parts[1]+parts[0],period,notice,update,available,x.get("TOTAL_OPERATE_INCOME"),x.get("PARENT_NETPROFIT"),x.get("YSTZ"),x.get("SJLTZ"),x.get("WEIGHTAVG_ROE"),x.get("XSMLL"),EM))
   with db() as c:c.executemany("INSERT OR REPLACE INTO financial VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",out)
   coverage("financial",period,True,expected,len(out))
   print("FIN",period,"financial A-share rows",len(out),flush=True)
  except Exception as e:
   coverage("financial",period,False,expected,len(rows),type(e).__name__)
   print("FIN missing",period,type(e).__name__,flush=True)
   if isinstance(e,requests.RequestException):time.sleep(5)
def announcements():
 s=requests.Session()
 # Scope: listed-company disclosures containing specific title keywords. Not all news or all tenders.
 keywords=[("\u4e2d\u6807","award"),("\u62db\u6807","tender"),("\u98ce\u9669\u8b66\u793a","risk"),("\u7ec8\u6b62\u4e0a\u5e02","delist")]
 # Prefer full years in chronological blocks, newest year first for pilot.
 for y in [2026,2025,2024,2023,2022]:
  for word,kind in keywords:
   for month in range(1,13):
    if time.monotonic()>DEADLINE:return
    start=datetime(y,month,1)
    end=(datetime(y+1,1,1) if month==12 else datetime(y,month+1,1))-timedelta(days=1)
    scope=f"{y}-{month:02}"
    rows=[]; expected=0
    try:
     page=1
     while True:
      j=request(s,"post",CN,data={"pageNum":page,"pageSize":30,"column":"szse","tabName":"fulltext","plate":"","stock":"","searchkey":word,"secid":"","category":"","trade":"","seDate":start.strftime("%Y-%m-%d")+"~"+end.strftime("%Y-%m-%d"),"sortName":"time","sortType":"desc","isHLtitle":"true"},headers=HEAD)
      expected=int(j.get("totalAnnouncement",0))
      batch=j.get("announcements") or []
      rows.extend(batch)
      if len(rows)>=expected:break
      if not batch or page>=50 or time.monotonic()>DEADLINE:raise ValueError("incomplete announcement pages")
      page+=1;time.sleep(.65)
     distinct={(str(x.get("announcementId")),str(x.get("secCode"))):x for x in rows}
     if len(distinct)!=expected:raise ValueError("announcement coverage mismatch")
     out=[]
     for x in distinct.values():
      code=str(x.get("secCode",""))
      if not re.fullmatch(r"\d{6}",code):continue
      title=html.unescape(re.sub(r"<[^>]+>","",x.get("announcementTitle","")))
      when=datetime.fromtimestamp(float(x["announcementTime"])/1000,TZ)
      if not start.date()<=when.date()<=end.date():continue
      if word not in title:continue
      # Prioritize risk/mixed classification conservatively. Date-only/after close same handling: next trading session.
      id=str(x["announcementId"])+":"+code
      url="https://static.cninfo.com.cn/"+str(x.get("adjunctUrl","")).lstrip("/")
      out.append((id,code,when.isoformat(),when.date().isoformat(),title,kind,url))
     with db() as c:c.executemany("""INSERT INTO announcements VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET type=CASE WHEN announcements.type IN ('risk','delist') THEN announcements.type WHEN excluded.type IN ('risk','delist') THEN excluded.type WHEN announcements.type='award' THEN 'award' ELSE excluded.type END""",out)
     coverage(kind,scope,True,expected,len(out))
     print("EVENT",kind,scope,len(out),flush=True)
    except Exception as e:
     coverage(kind,scope,False,expected,len(rows),type(e).__name__)
     print("EVENT missing",kind,scope,type(e).__name__,flush=True)
     if isinstance(e,requests.RequestException):time.sleep(5)
def main():
 init()
 with ThreadPoolExecutor(max_workers=2) as ex:
  f=ex.submit(financial); a=ex.submit(announcements)
  f.result();a.result()
 with db() as c:
  stats={"financial_rows":c.execute("SELECT COUNT(*) FROM financial").fetchone()[0],"events":c.execute("SELECT COUNT(*) FROM announcements").fetchone()[0],"coverage":c.execute("SELECT kind,COUNT(*),SUM(complete) FROM coverage GROUP BY kind").fetchall()}
 (ROOT/"collection_result.json").write_text(json.dumps(stats,indent=2),encoding="utf8")
 print(stats,flush=True)
if __name__=="__main__":main()

