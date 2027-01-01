"""V6 frozen-result robustness diagnostics. No optimization, orders or new predictions."""
import csv, hashlib, json, math
from pathlib import Path
import numpy as np
import pandas as pd
BASE=Path(__file__).resolve().parents[2]
V6=BASE/"research_v6"/"execution"
OUT=Path(__file__).resolve().parent
VARS={"lowrisk":"lowrisk_verified","ml":"ml_verified","momentum":"momentum_recheck","quality":"quality_verified"}
BLOCKS=[(2008,2014),(2015,2019),(2020,2026)]
def read_json(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for c in iter(lambda:f.read(1024*1024),b""):h.update(c)
    return h.hexdigest()
def nav_return(s):return (float(s.iloc[-1])/float(s.iloc[0])-1)*100
def mdd(s):return float(((s/s.cummax()-1)*100).min())
def chain(returns):return float((np.prod(1+np.asarray(returns,dtype=float)/100)-1)*100)
def annual_roll(ret,years):
    rows=[]
    for y in range(2008,2026-years+2):
        r=ret.loc[y:y+years-1]
        assert len(r)==years
        rows.append(dict(start_year=y,end_year=y+years-1,return_pct=chain(r),cagr_pct=((1+chain(r)/100)**(1/years)-1)*100))
    return rows
def block_nav(series,start,end):
    first=series.loc[series.index.year<start].iloc[-1]
    s=series.loc[(series.index.year>=start)&(series.index.year<=end)]
    return pd.concat([pd.Series([first],index=[pd.Timestamp(f"{start-1}-12-31")]),s])
def stats(x):
    return dict(n=len(x),positive=sum(v["return_pct"]>0 for v in x),negative=sum(v["return_pct"]<0 for v in x),zero=sum(v["return_pct"]==0 for v in x),min_pct=min(v["return_pct"] for v in x),max_pct=max(v["return_pct"] for v in x),median_pct=float(np.median([v["return_pct"] for v in x])))
def benchmark():
    p=BASE/"history_2008"/"index_regimes"/"sh000300_daily.csv"
    d=pd.read_csv(p,parse_dates=["date"]).set_index("date").sort_index()
    root=BASE/"market"/"historical_qlib"
    cal=(root/"calendars/day.txt").read_text().splitlines()
    px=np.fromfile(root/"features/sh000300/close.day.bin",dtype="<f4")
    factor=np.fromfile(root/"features/sh000300/factor.day.bin",dtype="<f4")
    asof=max(x for x in cal if x<"2008-01-01")
    i=cal.index(asof)
    before=float(px[i-int(px[0])+1]/factor[i-int(factor[0])+1])
    assert before>0
    s=pd.concat([pd.Series([10000.],index=[pd.Timestamp("2007-12-31")]),d.close/before*10000])
    assert len(s)==4619
    ret={y:nav_return(block_nav(s,y,y)) for y in range(2008,2027)}
    return s,pd.Series(ret),dict(preperiod_last_available_date=asof,unadjusted_close=before,method="CSI300 price index, no dividends or trading costs, normalized by actual last available 2007-12-28 close, not investable",ending=float(s.iloc[-1]),return_pct=nav_return(s),drawdown_pct=mdd(s),cagr_pct=((s.iloc[-1]/10000)**(1/19)-1)*100),[p,root/"calendars/day.txt",root/"features/sh000300/close.day.bin",root/"features/sh000300/factor.day.bin"]
def main():
    bm,bmret,bmeta,bpaths=benchmark()
    groups=[];blocks=[];rolls=[];years=[]
    files={str(p.relative_to(BASE)):sha(p) for p in bpaths}
    for key,sub in VARS.items():
        p=V6/sub
        aps=[p/x for x in ("annual.csv","equity.csv","ledger.csv","audit.json","result.json")]
        files.update({str(q.relative_to(BASE)):sha(q) for q in aps})
        annual=pd.read_csv(aps[0]).set_index("year")
        equity=pd.read_csv(aps[1],parse_dates=["date"]).set_index("date").sort_index()
        ledger=pd.read_csv(aps[2],parse_dates=["date"])
        audit=read_json(aps[3]);res=read_json(aps[4])
        assert res["complete"] and audit["complete"] and audit["pass_"] and len(annual)==19 and len(equity)==4619
        assert equity.index.equals(bm.index),key
        assert annual.index.tolist()==list(range(2008,2027))
        assert math.isclose(float(annual.start_nav.iloc[0]),10000.)
        assert np.array_equal(annual.start_nav.values[1:],annual.end_nav.values[:-1])
        ret=annual.return_pct
        assert math.isclose(chain(ret),res["return_pct"],abs_tol=1e-8)
        assert math.isclose(nav_return(equity.equity),res["return_pct"],abs_tol=1e-8)
        assert math.isclose(mdd(equity.equity),res["drawdown_pct"],abs_tol=1e-8)
        e=equity.iloc[1:]
        observed_cash=int(e.positions.eq(0).sum())
        assert observed_cash==res["cash_days"],(key,observed_cash,res["cash_days"])
        trades=ledger.loc[ledger.side.isin(["BUY","SELL"])].copy()
        assert len(trades)==res["orders"]
        assert math.isclose(float(trades.fee.sum()),res["fees"],abs_tol=.011)
        for year,r in ret.items():
            xx=block_nav(equity.equity,year,year)
            assert math.isclose(nav_return(xx),r,abs_tol=1e-7)
            q=e[e.index.year==year]
            a=annual.loc[year]
            years.append(dict(variant=key,year=int(year),return_pct=float(r),start_nav=float(a.start_nav),end_nav=float(a.end_nav),max_drawdown_pct=mdd(xx),benchmark_return_pct=float(bmret.loc[year]),cash_days=int(q.positions.eq(0).sum()),sessions=len(q),fees=float(a.fees),orders=int(a.orders)))
        block_result=[]
        for start,end in BLOCKS:
            s=block_nav(equity.equity,start,end);b=block_nav(bm,start,end)
            eblock=e.loc[(e.index.year>=start)&(e.index.year<=end)]
            ar=annual.loc[start:end]
            r=dict(variant=key,start_year=start,end_year=end,start_nav=float(s.iloc[0]),end_nav=float(s.iloc[-1]),return_pct=nav_return(s),cagr_pct=((s.iloc[-1]/s.iloc[0])**(1/(end-start+1))-1)*100,max_drawdown_pct=mdd(s),benchmark_return_pct=nav_return(b),benchmark_drawdown_pct=mdd(b),cash_days=int(eblock.positions.eq(0).sum()),sessions=len(eblock),cash_pct=float(eblock.positions.eq(0).mean()*100),fees=float(ar.fees.sum()),orders=int(ar.orders.sum()))
            block_result.append(r);blocks.append(r)
        roll_results={}
        for h in (3,5):
            sr=annual_roll(ret,h);br=annual_roll(bmret,h)
            for q,b in zip(sr,br):
                q.update(variant=key,years=h,benchmark_return_pct=b["return_pct"])
                rolls.append(q)
            roll_results[str(h)]=stats(sr)
        no2015=chain(ret.drop(2015))
        leave=[dict(omitted_year=int(y),observed_return_pct=chain(ret.drop(y))) for y in ret.index]
        worst=min(leave,key=lambda z:z["observed_return_pct"])
        stress=audit["fixed_order_cost_stress_bps"]
        assert "cash_feasible_ledger" in stress["10"]
        gate_checks={
            "complete_audit":bool(res["complete"] and audit["pass_"]),
            "positive_full_return":res["return_pct"]>0,
            "positive_10bp_stress_cash_feasible":stress["10"]["return_pct"]>0 and stress["10"]["cash_feasible_ledger"],
            "drawdown_le_25pct":res["drawdown_pct"]>=-25,
            "blocks_positive_majority":sum(x["return_pct"]>0 for x in block_result)>=2,
            "no_block_loss_over_15pct":min(x["return_pct"] for x in block_result)>=-15,
            "rolling3_and_5_positive_majority":all(v["positive"]>v["n"]/2 for v in roll_results.values()),
            "exclude_2015_observed_return_positive":no2015>0}
        group=dict(variant=key,source_directory=sub,ending_nav=float(res["equity"]),return_pct=float(res["return_pct"]),cagr_pct=float(res["cagr_pct"]),full_max_drawdown_pct=float(res["drawdown_pct"]),fees=float(res["fees"]),orders=int(res["orders"]),cash_days=observed_cash,sessions=len(e),cash_pct=observed_cash/len(e)*100,annual_positive=int((ret>0).sum()),annual_zero=int((ret==0).sum()),annual_negative=int((ret<0).sum()),year2015_return_pct=float(ret.loc[2015]),observed_excluding_2015_return_pct=no2015,leave_one_year_out_worst=worst,rolling=roll_results,fee_stress=stress,blocks=block_result,v7_like_historical_gates=gate_checks,v7_like_gates_all_observable=all(gate_checks.values()))
        groups.append(group)
    result={"method":"Read-only V6 frozen equity, annual, ledger and audited fee stress diagnostics. No parameter changes, trades or counterfactual strategy rerun. Fixed V7 criteria saved before V7 inspection; V6 diagnostic gate application cannot prove prospective generalization. Leave-one-year and 2015 omission multiply only observed annual factors; actual capital, positions, and fee decisions across boundaries depend on omitted history, so this is not a tradable counterfactual. No bootstrap reported: 19 annual observations and shared historical selection make resampled confidence intervals misleading.","benchmark":bmeta,"benchmark_annual_returns":bmret.to_dict(),"groups":groups,"source_sha256":files}
    for n,obj in [("v6_robustness_report.json",result)]:
        (OUT/n).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    for n,obj in [("v6_block_results.csv",blocks),("v6_rolling_results.csv",rolls),("v6_annual_results.csv",years)]:
        pd.DataFrame(obj).to_csv(OUT/n,index=False,encoding="utf-8-sig")
    print("benchmark",bmeta)
    for g in groups:
        print(json.dumps({k:v for k,v in g.items() if k in ["variant","ending_nav","return_pct","cagr_pct","full_max_drawdown_pct","fees","cash_pct","year2015_return_pct","observed_excluding_2015_return_pct","leave_one_year_out_worst","rolling","v7_like_historical_gates"]},ensure_ascii=False))
        print("blocks",[(x["start_year"],x["end_year"],round(x["return_pct"],2),round(x["benchmark_return_pct"],2),round(x["max_drawdown_pct"],2),round(x["cash_pct"],2)) for x in g["blocks"]],"10bps",g["fee_stress"]["10"]["return_pct"])
if __name__=="__main__":main()

