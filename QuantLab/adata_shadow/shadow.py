"""Independent read-only AData shadow collector. No trading or production writes."""
from __future__ import annotations
import argparse, csv, datetime as dt, hashlib, json, logging, math, os, re, sqlite3, struct, subprocess, sys, tempfile, time
from pathlib import Path
from contextlib import closing
from zoneinfo import ZoneInfo
from importlib.metadata import version
HERE=Path(__file__).resolve().parent
TZ=ZoneInfo("Asia/Shanghai")
CONTROLS=("SZ000001","SH600519","SZ300750")
CODE=re.compile(r"^(SH|SZ|BJ)[0-9]{6}$")
PRICE_FIELDS=("open","high","low","close")
FIELDS=("open","high","low","close","pre_close","volume","amount")
def now():return dt.datetime.now(TZ)
def stamp(x):return x.isoformat(timespec="seconds")
def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError):return None
def atomic(path, data):
    path=path.resolve()
    if not path.is_relative_to(HERE):raise ValueError("Writes outside shadow forbidden")
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        json.dump(data,f,ensure_ascii=True,allow_nan=False,indent=2)
    tmp.replace(path)
def universe(path,n):
    groups={}
    with path.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            s=(r["exchange"]+r["code"]).upper()
            if CODE.fullmatch(s):groups.setdefault((r["board"],"CHINEXT" if s.startswith(("SZ300","SZ301")) else "OTHER"),set()).add(s)
    return sorted({s for g in groups.values() for s in sorted(g,key=lambda x:hashlib.sha256(("adata-shadow-v1:"+x).encode()).hexdigest())[:n]})
def clean_daily(rows,symbol,start,end,received):
    good={}; rejected={}; duplicates=set()
    for r in rows:
        d=str(r.get("trade_date",""))[:10]
        if str(r.get("stock_code"))!=symbol[2:] or not start<=d<=end:
            rejected["identity_or_date"]=rejected.get("identity_or_date",0)+1;continue
        try:dt.date.fromisoformat(d)
        except ValueError: rejected["date_format"]=rejected.get("date_format",0)+1;continue
        if d in duplicates or d in good:
            good.pop(d,None);duplicates.add(d);continue
        v={k:num(r.get(k)) for k in FIELDS}
        if any(v[k] is None or v[k]<=0 for k in PRICE_FIELDS):
            rejected["price"]=rejected.get("price",0)+1;continue
        if v["high"]<max(v["open"],v["close"],v["low"])-0.011 or v["low"]>min(v["open"],v["close"],v["high"])+0.011:
            rejected["ohlc"]=rejected.get("ohlc",0)+1;continue
        if any(v[k] is None or v[k]<0 for k in ("volume","amount")):
            rejected["size"]=rejected.get("size",0)+1;continue
        good[d]={"symbol":symbol,"trade_date":d,**v,"provider":"EastMoney","api":"stock.market.get_market","adjustment":"none","received_at":received,"source_event_at":None,"usable_for_historical_model":False}
    if duplicates:rejected["duplicate_dates"]=len(duplicates)
    return list(good.values()),rejected
def volume_plausible(r):
    # Broad diagnostic only: for an ordinary traded equity, implied VWAP should not
    # differ from current price by orders of magnitude. Never infer a conversion.
    v,a,p=(num(r.get(k)) for k in ("volume","amount","price"))
    if v is None or a is None or p is None or p<=0:return None
    if v==0 and a==0:return None
    if v<=0 or a<=0:return False
    return 0.1 <= a/v/p <= 10
def clean_quotes(rows,symbols,received,provider):
    wanted={x[2:]:x for x in symbols}; good={};duplicates=set();bad=0
    for r in rows:
        code=str(r.get("stock_code",""))
        v={k:num(r.get(k)) for k in ("price","change","change_pct","volume","amount")}
        if code not in wanted or any(v[k] is None for k in v) or v["price"]<=0 or min(v["volume"],v["amount"])<0:
            bad+=1;continue
        if code in good or code in duplicates:
            good.pop(code,None);duplicates.add(code);continue
        good[code]={"symbol":wanted[code],**v,"provider":provider,"api":"list_market_current","received_at":received,"source_event_at":None,"fresh":None,"execution_eligible":False,"volume_amount_plausible":volume_plausible(v)}
    return list(good.values()),{"invalid_rows":bad,"duplicate_codes":len(duplicates),"missing":sorted(set(symbols)-{r["symbol"] for r in good.values()})}
def financial_rows(rows,symbol,received):
    result=[]; rejected=0
    for r in rows:
        try:
            if str(r.get("stock_code"))!=symbol[2:]:raise ValueError()
            notice=dt.date.fromisoformat(str(r["notice_date"])[:10])
            period=dt.date.fromisoformat(str(r["report_date"])[:10])
            if notice<period or notice>dt.datetime.fromisoformat(received).date():raise ValueError()
        except (KeyError,ValueError,TypeError):
            rejected+=1;continue
        # Date-only notices do not establish publication hour or historical revision vintage.
        result.append({"symbol":symbol,"period_end":str(period),"notice_date":str(notice),"received_at":received,"not_before_date":str(notice+dt.timedelta(days=1)),"provider":"EastMoney","revision_history_verified":False,"usable_for_historical_model":False,**{k:num(r.get(k)) for k in ("total_rev","net_profit_attr_sh","roe_wtd","gross_margin","asset_liab_ratio")}})
    return result,rejected
def compare_local(rows,db):
    report={"comparisons":[],"missing":[],"price_disagreements":[]}
    if not db.exists():return {**report,"status":"missing_reference"}
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        for r in rows:
            q=c.execute("SELECT open,high,low,close,volume,amount FROM daily WHERE tradedate=? AND symbol=?",(r["trade_date"],r["symbol"])).fetchone()
            if not q:
                report["missing"].append([r["symbol"],r["trade_date"]]);continue
            diff={k:round(r[k]-v,6) for k,v in zip(PRICE_FIELDS,q[:4]) if v is not None}
            reasons=[k for k,v in diff.items() if abs(v)>0.011]
            if len(diff)!=4:reasons.append("missing_ohlc")
            rec={"symbol":r["symbol"],"trade_date":r["trade_date"],"price_diff":diff,"price_match":not reasons,
                "volume_ratio_unverified_units":r["volume"]/q[4] if q[4] else None,
                "amount_ratio_unverified_units":r["amount"]/q[5] if q[5] else None}
            report["comparisons"].append(rec)
            if reasons:report["price_disagreements"].append([r["symbol"],r["trade_date"],reasons])
    report["status"]="compared" if report["comparisons"] else "no_overlapping_rows"
    return report
def compare_archival(rows,root):
    base=root/"market"/"historical_qlib"
    cal=base/"calendars"/"day.txt"
    days={d.strip():i for i,d in enumerate(cal.read_text(encoding="utf-8").splitlines())} if cal.exists() else {}
    def qvalue(s,k,d):
        p=base/"features"/s.lower()/(k+".day.bin")
        if d not in days or not p.exists():return None
        with p.open("rb") as f:
            offset=struct.unpack("<f",f.read(4))[0]
            if not math.isfinite(offset) or offset<0 or int(offset)!=offset:return None
            index=days[d]-int(offset)
            if index<0:return None
            f.seek(4+4*index);raw=f.read(4)
            return num(struct.unpack("<f",raw)[0]) if len(raw)==4 else None
    qreport=[]
    for r in rows:
        s,d=r["symbol"],r["trade_date"]
        factor=qvalue(s,"factor",d)
        vals={k:qvalue(s,k,d) for k in PRICE_FIELDS}
        if not factor or any(v is None for v in vals.values()):continue
        # Same raw reconstruction as existing QuantLab forward_daily.py.
        diff={k:round(r[k]-vals[k]/factor,6) for k in PRICE_FIELDS}
        qreport.append({"symbol":s,"trade_date":d,"price_diff":diff,"price_match":all(abs(v)<=.011 for v in diff.values())})
    bpath=root/"history_2008"/"execution_v2"/"verified_source.sqlite"
    breport=[]; cache={}
    if bpath.exists():
        with closing(sqlite3.connect(bpath.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)) as c:
            c.execute("PRAGMA query_only=ON")
            for r in rows:
                s,d=r["symbol"],r["trade_date"];key=(s,int(d[:4]))
                if key not in cache:
                    raw=c.execute("SELECT bars FROM cache WHERE symbol=? AND year=?",key).fetchone()
                    cache[key]={str(x["date"]):x for x in json.loads(raw[0])} if raw else {}
                q=cache[key].get(d)
                if not q:continue
                vs={k:num(q.get(k)) for k in PRICE_FIELDS}
                if any(v is None for v in vs.values()):continue
                diff={k:round(r[k]-vs[k],6) for k in PRICE_FIELDS}
                breport.append({"symbol":s,"trade_date":d,"price_diff":diff,"price_match":all(abs(v)<=.011 for v in diff.values()),"tradestatus":q.get("tradestatus"),"isST":q.get("isST"),"volume_diff":r["volume"]-num(q["volume"]) if num(q.get("volume")) is not None else None})
    return {"qlib":{"compared":len(qreport),"disagreed":sum(not r["price_match"] for r in qreport),"rows":qreport},
            "baostock_cache":{"compared":len(breport),"disagreed":sum(not r["price_match"] for r in breport),"rows":breport}}
def compare_quotes(rows):
    by={}
    for r in rows:by.setdefault(r["symbol"],{})[r["provider"]]=r
    joined=[]
    for s,v in by.items():
        if {"sina","tencent"}<=set(v):
            a,b=v["sina"],v["tencent"]
            joined.append({"symbol":s,"price_difference":round(a["price"]-b["price"],6),
                           "price_match":abs(a["price"]-b["price"])<=.011,
                           "volume_diff":a["volume"]-b["volume"],"amount_diff":a["amount"]-b["amount"],
                           "sina_volume_plausible":volume_plausible(a),"tencent_volume_plausible":volume_plausible(b),
                           "volume_ratio_tencent_over_sina":b["volume"]/a["volume"] if a["volume"] else None,
                           "simultaneous_source_time_verified":False})
    return {"compared":len(joined),"disagreed":sum(not r["price_match"] for r in joined),"volume_unit_suspects":sum(r["sina_volume_plausible"] is False or r["tencent_volume_plausible"] is False for r in joined),"rows":joined}
def worker(args):
    import adata
    warnings=[]
    class SafeHandler(logging.Handler):
        def emit(self, record):
            if record.levelno>=logging.WARNING:
                warnings.append(record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else "SDKWarning")
    logger=logging.getLogger("adata")
    logger.addHandler(SafeHandler())
    logger.setLevel(logging.WARNING)
    logger.propagate=False
    m=adata.stock.market
    codes=args.symbols.split(",")
    if args.kind=="daily":
        frame=m.get_market(stock_code=codes[0][2:],start_date=args.start,end_date=args.end,k_type=1,adjust_type=0)
    elif args.kind=="sina":
        frame=m.sina_market.list_market_current(code_list=[s[2:] for s in codes])
    elif args.kind=="tencent":
        frame=m.qq_market.list_market_current(code_list=[s[2:] for s in codes])
    elif args.kind=="finance":
        frame=adata.stock.finance.get_core_index(stock_code=codes[0][2:])
    else:raise ValueError("Unsupported source")
    print("SHADOW_JSON:"+frame.to_json(orient="records",force_ascii=True))
    print("SHADOW_DIAGNOSTICS:"+json.dumps(warnings))
def request(kind,symbols,start,end,timeout=45):
    t=now();begin=time.monotonic()
    cmd=[sys.executable,"-B",str(Path(__file__).resolve()),"_fetch",kind,",".join(symbols),start,end]
    warnings=[]
    try:
        p=subprocess.run(cmd,cwd=HERE,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=timeout)
        data=[l[12:] for l in p.stdout.splitlines() if l.startswith("SHADOW_JSON:")]
        if p.returncode!=0 or not data:raise RuntimeError("worker_failure")
        rows=json.loads(data[-1])
        notices=[l.split(":",1)[1] for l in p.stdout.splitlines() if l.startswith("SHADOW_DIAGNOSTICS:")]
        if notices:warnings=json.loads(notices[-1])
        if not isinstance(rows,list):raise ValueError("worker_schema")
        err=None
    except (subprocess.TimeoutExpired,RuntimeError,ValueError) as e:
        rows=[];err=type(e).__name__
    received=stamp(now())
    return rows,{"kind":kind,"requested":symbols,"started_at":stamp(t),"received_at":received,"elapsed_s":round(time.monotonic()-begin,2),"rows":len(rows),"status":("error" if err else "ok" if rows else "empty_not_market_evidence"),"error":err,"sdk_warning_types":warnings}
def collect(a):
    root=Path(a.reference_root).resolve()
    sample=[] if a.controls_only else universe(root/"market"/"universe.csv",a.sample_per_board)
    symbols=sorted(set(sample)|set(CONTROLS))
    if not symbols:raise ValueError("Empty test universe")
    if len(symbols)>50:raise ValueError("Sample exceeds cap")
    start,end=a.start,a.end
    if dt.date.fromisoformat(start)>dt.date.fromisoformat(end) or dt.date.fromisoformat(end)>=now().date():raise ValueError("completed historical dates only")
    if (dt.date.fromisoformat(end)-dt.date.fromisoformat(start)).days>31:raise ValueError("max history window 31d")
    report={"schema":1,"purpose":"read_only_shadow_not_trading","adata_version":version("adata"),
            "created_at":stamp(now()),"selection":"deterministic stratified QA sample, not stock selection","symbols":symbols,"stratified_sample":sample,"positive_controls":list(CONTROLS),"daily":[],"quotes":[],"finance":[],"requests":[],"validation":{}}
    consecutive_failures=0
    for s in list(CONTROLS)+[s for s in symbols if s not in CONTROLS]:
        if consecutive_failures>=3:
            report["requests"].append({"kind":"daily","requested":[s],"status":"skipped_circuit_breaker","rows":0,"valid_rows":0});continue
        rows,r=request("daily",[s],start,end)
        valid,issues=clean_daily(rows,s,start,end,r["received_at"])
        report["requests"].append({**r,"validation_issues":issues,"valid_rows":len(valid)})
        report["daily"].extend(valid)
        consecutive_failures=0 if valid else consecutive_failures+1
        time.sleep(.6)
    for src in ("sina","tencent"):
        rows,r=request(src,symbols,start,end)
        valid,issues=clean_quotes(rows,symbols,r["received_at"],src)
        report["requests"].append({**r,"validation_issues":issues,"valid_rows":len(valid)})
        report["quotes"].extend(valid)
        time.sleep(.3)
    # Representative finance schema sample only, never historical backfill.
    s="SZ000001"
    rows,r=request("finance",[s],start,end,timeout=60)
    valid,bad=financial_rows(rows,s,r["received_at"])
    report["requests"].append({**r,"invalid_rows":bad,"valid_rows":len(valid)})
    report["finance"].extend(valid)
    report["validation"]["local_daily"]=compare_local(report["daily"],root/"market"/"daily_increment.sqlite")
    report["validation"]["archival"]=compare_archival(report["daily"],root)
    report["validation"]["quote_agreement"]=compare_quotes(report["quotes"])
    report["validation"]["live_execution_validated"]=False
    report["validation"]["source_timestamp_warning"]="Quote SDK lacks event timestamp; daily midnight timestamp is date encoding, not publication evidence; no live execution eligibility."
    report["validation"]["data_quality_only"]=True
    path=HERE/"reports"/("shadow_"+now().strftime("%Y%m%d_%H%M%S")+".json")
    atomic(path,report)
    summary={"report":path.name,"daily_valid":len(report["daily"]),"quotes_valid":len(report["quotes"]),"finance_valid":len(report["finance"]),"request_statuses":{s:sum(r["status"]==s for r in report["requests"]) for s in ("ok","error","empty_not_market_evidence","skipped_circuit_breaker")},"ohlc_compared":len(report["validation"]["local_daily"]["comparisons"]),"ohlc_disagreements":len(report["validation"]["local_daily"]["price_disagreements"]),"qlib_compared":report["validation"]["archival"]["qlib"]["compared"],"qlib_disagreements":report["validation"]["archival"]["qlib"]["disagreed"],
             "baostock_compared":report["validation"]["archival"]["baostock_cache"]["compared"],"baostock_disagreements":report["validation"]["archival"]["baostock_cache"]["disagreed"],
             "quote_price_compared":report["validation"]["quote_agreement"]["compared"],"quote_price_disagreements":report["validation"]["quote_agreement"]["disagreed"],"execution_validated":False}
    atomic(HERE/"reports"/"latest_summary.json",summary)
    print(json.dumps(summary,ensure_ascii=True))
def main():
    p=argparse.ArgumentParser(description=__doc__);sp=p.add_subparsers(dest="cmd",required=True)
    f=sp.add_parser("_fetch");f.add_argument("kind");f.add_argument("symbols");f.add_argument("start");f.add_argument("end")
    c=sp.add_parser("collect");c.add_argument("--reference-root",default=str(HERE.parent));c.add_argument("--sample-per-board",type=int,choices=range(1,6),default=2);c.add_argument("--controls-only",action="store_true");c.add_argument("--start",required=True);c.add_argument("--end",required=True)
    a=p.parse_args()
    if a.cmd=="_fetch":worker(a)
    else:collect(a)
if __name__=="__main__":main()
