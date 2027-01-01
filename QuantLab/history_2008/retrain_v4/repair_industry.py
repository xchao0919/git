from pathlib import Path
import sqlite3,json,time,shutil
import baostock as b
p=Path(__file__).resolve().parent
src=p/'industry_history.sqlite';dst=p/'industry_repaired.sqlite'
if not dst.exists():
 assert not (p/'industry_history.sqlite-wal').exists()
 shutil.copy2(src,dst)
c=sqlite3.connect(dst)
missing=[x[0] for x in c.execute("select snapshot from coverage where status!='complete' order by snapshot")]
for snap in missing:
 for i in range(2):
  try:
   l=b.login()
   if l.error_code!='0':raise RuntimeError(l.error_code)
   r=b.query_stock_industry(date=snap);a=[]
   while r.error_code=='0' and r.next():a.append(r.get_row_data())
   if r.error_code!='0':raise RuntimeError(r.error_code)
   rows=[(snap,x[1][:2].upper()+x[1][3:],x[0],x[3],x[4]) for x in a if x[0]<=snap and x[1].startswith(('sh.','sz.')) and x[3] and x[4]]
   if len(rows)<500 or len({x[1] for x in rows})!=len(rows):raise ValueError('coverage or date')
   with c:
    c.executemany('insert or replace into industry values(?,?,?,?,?)',rows)
    c.execute("insert or replace into coverage values(?,?,?,?)",(snap,len(a),len(rows),'complete'))
   print('repaired',snap,len(rows),flush=True);break
  except Exception as e:print('try failed',snap,type(e).__name__,flush=True);time.sleep(3)
  finally:
   try:b.logout()
   except Exception:pass
 n=c.execute("select count(*) from coverage where status='complete'").fetchone()[0]
 (p/'industry_repair_progress.json').write_text(json.dumps({'stage':'retrying','snapshots':n,'rows':c.execute('select count(*) from industry').fetchone()[0]}),encoding='utf8')
n=c.execute("select count(*) from coverage where status='complete'").fetchone()[0];rows=c.execute('select count(*) from industry').fetchone()[0];remaining=[x[0] for x in c.execute("select snapshot from coverage where status!='complete'")]
result={'stage':'complete','snapshots':n,'rows':rows,'remaining':remaining}
(p/'industry_repair_progress.json').write_text(json.dumps(result),encoding='utf8');print(result,flush=True);c.close()

