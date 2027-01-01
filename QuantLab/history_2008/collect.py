"""Resumable public information archive from 2008; direct sources, no PII or trading."""
import json, time, re, html, sqlite3, sys
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parent
PREV=ROOT.parent/"optimization_next"/"public_events.sqlite"
TZ=ZoneInfo("Asia/Shanghai")
CN="https://www.cninfo.com.cn/new/hisAnnouncement/query";EM="https://datacenter-web.eastmoney.com/api/data/v1/get"
HEAD={"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/new/fulltextSearch","Origin":"https://www.cninfo.com.cn"}
DEADLINE=time.monotonic()+85*60
BASIC=[("\u4e2d\u6807","award"),("\u62db\u6807","tender"),("\u98ce\u9669\u8b66\u793a","risk"),("\u7ec8\u6b62\u4e0a\u5e02","delist")]
EXTRA=[("\u91cd\u5927\u5408\u540c","major_contract"),("\u4e1a\u7ee9\u9884\u544a","earnings_forecast"),("\u7acb\u6848","investigation"),("\u884c\u653f\u5904\u7f5a","penalty"),("\u91cd\u5927\u8d44\u4ea7\u91cd\u7ec4","restructuring"),("\u5206\u7ea2","dividend"),("\u505c\u724c","suspension")]
def db():
 c=sqlite3.connect(ROOT/"public_events.sqlite",timeout=30)
 c.execute("PRAGMA journal_mode=WAL")
 return c
def init():
 p=ROOT/"public_events.sqlite"
 if not p.exists():
  src=sqlite3.connect(f"file:{PREV.as_posix()}?mode=ro",uri=True)
  dst=sqlite3.connect(p)
  src.backup(dst);dst.close();src.close()
 with db() as c:
  c.execute("CREATE TABLE IF NOT EXISTS event_tags(id TEXT,kind TEXT,PRIMARY KEY(id,kind))")
  c.execute("INSERT OR IGNORE INTO event_tags SELECT id,type FROM announcements")
  c.execute("CREATE INDEX IF NOT EXISTS event_date_idx ON announcements(available,code)")
  c.execute("CREATE INDEX IF NOT EXISTS event_tag_kind_idx ON event_tags(kind,id)")
def request(s, method, url, **kw):
 for i in range(2):
  if time.monotonic()>DEADLINE:raise TimeoutError("bounded run")
  try:
   r=s.request(method,url,timeout=(8,22),**kw)
   # Back off on explicit rate limitation; do not bypass.
   if r.status_code==429:
    time.sleep(30)
   r.raise_for_status()
   j=r.json()
   time.sleep(.65)
   return j
  except (requests.RequestException,ValueError):
   if i==1:raise
   time.sleep(3)
def done(kind,scope):
 with db() as c:return c.execute("SELECT complete FROM coverage WHERE kind=? AND scope=?",(kind,scope)).fetchone()==(1,)
def coverage(kind,scope,ok,expected,stored,reason=""):
 with db() as c:c.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?)",(kind,scope,int(ok),expected,stored,reason[:200]))
def financial():
 s=requests.Session()
 periods=[f"{y}-{q}" for y in range(2008,2022) for q in ("03-31","06-30","09-30","12-31")]
 for period in periods:
  if time.monotonic()>DEADLINE:return
  if done("financial",period):continue
  rows=[];expected=0
  try:
   page=1
   while True:
    j=request(s,"get",EM,params={"reportName":"RPT_LICO_FN_CPD","columns":"SECURITY_CODE,SECUCODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE,TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,YSTZ,SJLTZ,WEIGHTAVG_ROE,XSMLL","pageSize":500,"pageNumber":page,"filter":f"(REPORTDATE='{period}')","sortColumns":"SECURITY_CODE","sortTypes":"1","source":"WEB","client":"WEB"})
    r=j.get("result")
    if not j.get("success") or not r:raise ValueError("missing financial result")
    expected=int(r["count"]);pages=int(r["pages"]);batch=r["data"]
    if not batch:raise ValueError("empty financial page")
    rows.extend(batch)
    if page>=pages:break
    if page>=100:raise ValueError("page limit")
    page+=1
   if len(rows)!=expected or len({str(r.get("SECUCODE")) for r in rows})!=expected:raise ValueError("count or uniqueness")
   out=[]
   for x in rows:
    p=str(x.get("SECUCODE","")).split(".")
    if len(p)!=2 or p[1] not in ("SH","SZ","BJ"):continue
    notice=str(x.get("NOTICE_DATE") or "")[:10];update=str(x.get("UPDATE_DATE") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",notice) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",update):continue
    available=max(notice,update)
    if available<period:continue
    out.append((p[1]+p[0],period,notice,update,available,x.get("TOTAL_OPERATE_INCOME"),x.get("PARENT_NETPROFIT"),x.get("YSTZ"),x.get("SJLTZ"),x.get("WEIGHTAVG_ROE"),x.get("XSMLL"),EM))
   with db() as c:c.executemany("INSERT OR REPLACE INTO financial VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",out)
   coverage("financial",period,True,expected,len(out));print("FIN",period,len(out),flush=True)
  except Exception as e:
   coverage("financial",period,False,expected,len(rows),type(e).__name__+":"+str(e))
   print("FIN MISSING",period,type(e).__name__,flush=True)
   if isinstance(e,requests.RequestException):time.sleep(8)
def fetch_ann_range(s,start,end,word):
 # A bounded date partition avoids requesting more than the internal 80-page cap.
 # The original month's count and disjoint subrange counts must reconcile exactly.
 rows=[];page=1;expected=None
 while True:
  j=request(s,"post",CN,data={"pageNum":page,"pageSize":30,"column":"szse","tabName":"fulltext","plate":"","stock":"","searchkey":word,"secid":"","category":"","trade":"","seDate":start.strftime("%Y-%m-%d")+"~"+end.strftime("%Y-%m-%d"),"sortName":"time","sortType":"desc","isHLtitle":"true"},headers=HEAD)
  if "totalAnnouncement" not in j:raise ValueError("response lacks count")
  count=int(j["totalAnnouncement"]);batch=j.get("announcements") or []
  if expected is None:
   expected=count
   if expected>30*80:
    if start>=end:raise ValueError("daily scope exceeds bounded pagination")
    middle=start+timedelta(days=(end-start).days//2)
    a,na=fetch_ann_range(s,start,middle,word)
    b,nb=fetch_ann_range(s,middle+timedelta(days=1),end,word)
    if na+nb!=expected:raise ValueError("partition count mismatch")
    return a+b,expected
  elif expected!=count:raise ValueError("coverage count changed")
  rows.extend(batch)
  if len(rows)>=expected:break
  if not batch or page>=80:raise ValueError("incomplete bounded pagination")
  page+=1
 if len(rows)!=expected:raise ValueError("range row count mismatch")
 return rows,expected
def announcement_month(s,year,month,word,kind):
 scope=f"{year}-{month:02}"
 if done(kind,scope):return
 start=datetime(year,month,1)
 end=(datetime(year+1,1,1) if month==12 else datetime(year,month+1,1))-timedelta(days=1)
 rows=[];expected=0
 try:
  rows,expected=fetch_ann_range(s,start,end,word)
  distinct={(str(x.get("announcementId")),str(x.get("secCode"))):x for x in rows}
  if len(distinct)!=expected:raise ValueError("coverage count mismatch")
  out=[]
  for x in distinct.values():
   code=str(x.get("secCode",""))
   if not re.fullmatch(r"\d{6}",code):continue
   title=html.unescape(re.sub(r"<[^>]+>","",x.get("announcementTitle","")))
   when=datetime.fromtimestamp(float(x["announcementTime"])/1000,TZ)
   if not start.date()<=when.date()<=end.date() or word not in title:continue
   id=str(x["announcementId"])+":"+code
   url="https://static.cninfo.com.cn/"+str(x.get("adjunctUrl","")).lstrip("/")
   out.append((id,code,when.isoformat(),when.date().isoformat(),title,kind,url))
  with db() as c:
   c.executemany("""INSERT INTO announcements VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",out)
   c.executemany("INSERT OR IGNORE INTO event_tags VALUES (?,?)",[(x[0],kind) for x in out])
  coverage(kind,scope,True,expected,len(out));print("EVENT",kind,scope,len(out),flush=True)
 except Exception as e:
  coverage(kind,scope,False,expected,len(rows),type(e).__name__+":"+str(e))
  print("EVENT MISSING",kind,scope,type(e).__name__,flush=True)
  if isinstance(e,requests.RequestException):time.sleep(5)
def announcement():
 s=requests.Session()
 # Complete four previously tested categories across earlier years first.
 for y in range(2008,2022):
  for word,kind in BASIC:
   for month in range(1,13):
    if time.monotonic()>DEADLINE:return
    announcement_month(s,y,month,word,kind)
 # Important additional events, prioritized before lower-value broad coverage.
 for word,kind in EXTRA:
  for y in range(2008,2027):
   for month in range(1,13):
    if time.monotonic()>DEADLINE:return
    announcement_month(s,y,month,word,kind)
def report():
 with db() as c:
  stats={"financial_rows":c.execute("SELECT COUNT(*) FROM financial").fetchone()[0],"announcement_rows":c.execute("SELECT COUNT(*) FROM announcements").fetchone()[0],"event_tags":c.execute("SELECT COUNT(*) FROM event_tags").fetchone()[0],"coverage":c.execute("SELECT kind,COUNT(*),SUM(complete) FROM coverage GROUP BY kind").fetchall(),"financial_by_year":c.execute("SELECT substr(period,1,4),COUNT(*),COUNT(DISTINCT period) FROM financial GROUP BY 1").fetchall(),"announcements_by_year":c.execute("SELECT substr(available,1,4),COUNT(*) FROM announcements GROUP BY 1").fetchall(),"note":"Historic issuer titles and timestamps; CNINFO keyword results not full news/tender registry. Financial availability max(notice,update) conservative; latest-restated data not original vintage. Each completed scope verified by API counts; scope failures remain missing."}
 p=ROOT/"collection_result.json";tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps(stats,indent=2,ensure_ascii=False),encoding="utf8");tmp.replace(p)
 return stats
def main():
 init()
 with ThreadPoolExecutor(max_workers=2) as ex:
  a=ex.submit(financial);b=ex.submit(announcement)
  while not (a.done() and b.done()):
   report()
   time.sleep(15)
  a.result();b.result()
 stats=report()
 print("COLLECTION STOPPED",stats,flush=True)
if __name__=="__main__":main()

