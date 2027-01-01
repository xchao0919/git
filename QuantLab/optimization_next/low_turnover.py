"""Fixed 4-week rebalance comparison, weekly disclosed risk check. Diagnostic only."""
import os,time,subprocess,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
deadline=time.monotonic()+43*60
def run(prefix):
 source=ROOT/(prefix+"_replay_run.py")
 while not source.exists():
  if time.monotonic()>deadline: return {"note":"candidate unavailable"}
  if (ROOT/"final_result.json").exists() and prefix=="price_plus_public":
   if "features" not in json.loads((ROOT/"final_result.json").read_text())["price_plus_public"]:return {"note":"No event candidate"}
  time.sleep(12)
 s=source.read_text(encoding="utf-8")
 name=prefix+"_low_turnover"
 outdir="replay_"+name
 (ROOT/outdir).mkdir(exist_ok=True)
 s=s.replace('/"replay_'+prefix+'"','/"'+outdir+'"').replace('backtest("'+prefix+'",False','backtest("'+name+'",False')
 # Fixed four-week schedule and weekly sell-only risk notice check, not fitted on 2026.
 s=s.replace('matcher=Matcher()','matcher=Matcher()\n    rebalance_dates=set(list(mapping)[::4])')
 original='desired=list(cand.instrument.head(3)) if not cand.empty else []'
 assert original in s
 s=s.replace(original,original+'\n                if date not in rebalance_dates:\n                    desired=[sym for sym in holdings if risk_veto(sym,signal_date)[0] is not True]')
 p=ROOT/(name+"_run.py")
 p.write_text(s,encoding="utf-8")
 py=BASE/".venv-vnpy"/"Scripts"/"python.exe"
 r=subprocess.run([str(py),"-u",str(p)],cwd=str(ROOT),timeout=600)
 if r.returncode:raise RuntimeError(name+" failed")
 return json.loads((ROOT/outdir/"portfolio_metrics.json").read_text())
def main():
 result={}
 for x in ["price_only","price_plus_public"]:
  result[x]=run(x)
  (ROOT/"low_turnover_result.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
 print("LOW TURNOVER COMPARISON COMPLETE",flush=True)
if __name__=="__main__":main()

