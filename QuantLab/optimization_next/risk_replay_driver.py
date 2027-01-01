"""Build and execute an isolated fixed-score risk-notice replay."""
from pathlib import Path
import os,sys,time,sqlite3,json,subprocess
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
OUT=ROOT/"risk_replay"
OUT.mkdir(exist_ok=True)
# Wait for complete 2025/2026 point-in-time risk keyword windows; then run.
deadline=time.monotonic()+25*60
while time.monotonic()<deadline:
 try:
  with sqlite3.connect(ROOT/"public_events.sqlite") as db:
   coverage=db.execute("SELECT COUNT(*) FROM coverage WHERE kind IN ('risk','delist') AND scope BETWEEN '2025-09' AND '2026-12' AND complete=1").fetchone()[0]
  if coverage==32:break
 except sqlite3.Error: pass
 time.sleep(15)
original=(BASE/"annual_2026_replay.py").read_text(encoding="utf-8")
s=original.replace('BASE=Path(__file__).resolve().parent\nOUT=BASE/"annual_2026"', 'BASE=Path(__file__).resolve().parent.parent\nOUT=Path(__file__).resolve().parent/"risk_replay"\nDATA=BASE/"annual_2026"')
s=s.replace('import pandas as pd', 'import sqlite3, re\nimport pandas as pd')
guard='''
def load_risk():
    index={}
    with sqlite3.connect(OUT.parent/"public_events.sqlite") as c:
        good={(r[0],r[1]) for r in c.execute("SELECT kind,scope FROM coverage WHERE complete=1 AND kind IN ('risk','delist')")}
        rows=c.execute("SELECT code,available,title,url FROM announcements WHERE type IN ('risk','delist')").fetchall()
    for code,day,title,url in rows:
        # Conservative, narrowly defined negative-risk notice, not a reconstructed official ST history.
        if ("可能被终止上市" in title or ("退市风险警示" in title and any(k in title for k in ("实施","叠加","可能","继续")))) and not ("撤销" in title and "继续" not in title):
            index.setdefault(code,[]).append((pd.Timestamp(day),title,url))
    return index,good
RISK_INDEX,RISK_COVERAGE=load_risk()
RISK_BLOCKS=[]
def risk_veto(sym,signal_date):
    d=pd.Timestamp(signal_date)
    early=d-pd.Timedelta(days=90)
    months=pd.period_range(early,d-pd.Timedelta(days=1),freq="M")
    if not all((kind,str(m)) in RISK_COVERAGE for kind in ("risk","delist") for m in months):
        return None,"unknown_coverage"
    hits=[r for r in RISK_INDEX.get(sym[2:],[]) if early<=r[0]<d]
    if not hits:return False,None
    hit=max(hits,key=lambda r:r[0])
    return True,hit
'''
s=s.replace('def backtest(name,main_only,days,prior,mapping,book,signals):',guard+'\ndef backtest(name,main_only,days,prior,mapping,book,signals):')
# Allow existing positions to be managed, perform only a candidate exclusion, later sell fills still constrained.
old='cand=cand.sort_values(["score","instrument"],ascending=[False,True])'
new='''cand=cand.sort_values(["score","instrument"],ascending=[False,True])
                    kept=[]
                    for j,row in cand.iterrows():
                        veto,evidence=risk_veto(row.instrument,signal_date)
                        if veto is False:
                            kept.append(j)
                        elif veto is True:
                            RISK_BLOCKS.append({"signal_date":signal_date,"trade_date":date,"symbol":row.instrument,"published":evidence[0].date().isoformat(),"title":evidence[1],"url":evidence[2]})
                        else:
                            RISK_BLOCKS.append({"signal_date":signal_date,"trade_date":date,"symbol":row.instrument,"published":"","title":"unknown_coverage","url":""})
                        if len(kept)>=3:break
                    cand=cand.loc[kept]'''
assert old in s
s=s.replace(old,new)
s=s.replace('(OUT/"calendar.json")','(DATA/"calendar.json")').replace('OUT/"daily_execution.csv.gz"','DATA/"daily_execution.csv.gz"').replace('OUT/"weekly_signals.csv.gz"','DATA/"weekly_signals.csv.gz"')
s=s.replace('results=[backtest("all_market",False,c["days"],c["first_prior"],c["weekly_signal_map"],book,signals),backtest("mainboard",True,c["days"],c["first_prior"],c["weekly_signal_map"],book,signals)]','results=[backtest("risk_guard",False,c["days"],c["first_prior"],c["weekly_signal_map"],book,signals)]\n    pd.DataFrame(RISK_BLOCKS).to_csv(OUT/"risk_blocks.csv",index=False,encoding="utf-8-sig")')
s=s.replace('print("Replay complete: 2026 only; no live orders.")','print("Risk guard diagnostic complete; no live orders.")')
p=ROOT/"risk_replay_run.py"
p.write_text(s,encoding="utf-8")
# Separate vnpy runtime and output; never touch original replay.
py=BASE/".venv-vnpy"/"Scripts"/"python.exe"
r=subprocess.run([str(py),"-u",str(p)],cwd=str(ROOT),timeout=600)
sys.exit(r.returncode)

