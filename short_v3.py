"""Time Machine v3: fixed short retrospective holdout, cent-account paper model."""
from datetime import date
import json
import math
import statistics as st
from pathlib import Path
from walkforward import load_week, neighbors, summarize
from time_machine import Quote, outcome

SOURCE="https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-2025/main/data/tick/"
FIRST=date(2025,10,1)
TEST=date(2025,12,1)
LAST=date(2025,12,31)
SLIP=0.05
COMMISSION=0.10
INITIAL=300.0
RISK=3.0
MAX_LOSS=15.0

def vol(day):
    return max(0.1, math.expm1(day.features[1]))

def distances(day):
    stop=max(2.0,min(6.0,1.5*vol(day)),3*(day.entry.ask-day.entry.bid))
    return stop,2*stop

def replay(current,old,side,stop,target):
    scale=max(0.5,min(2.0,vol(current)/vol(old)))
    path=[]
    for q in old.path:
        mid=current.entry.mid+(q.mid-old.entry.mid)*scale
        spread=q.ask-q.bid
        path.append(Quote(q.time,mid-spread/2,mid+spread/2))
    return outcome(current.entry,path,side,stop,target,SLIP,COMMISSION)

def decision(current,past):
    stop,target=distances(current)
    near=neighbors(current,past,20)
    options={}
    for side in ("buy","sell"):
        samples=[replay(current,d,side,stop,target) for d in near]
        rs=[r for _,r in samples]
        mean=st.mean(rs)
        # Conservative heuristic, not a calibrated confidence interval.
        lower=mean-1.28*st.stdev(rs)/math.sqrt(len(rs))
        aligned=current.features[0]*(1 if side=="buy" else -1)>0.25
        options[side]={"samples":samples,"mean":mean,"lower":lower,"aligned":aligned}
    best=max(options,key=lambda s:options[s]["lower"])
    v=options[best]
    return best if v["lower"]>0.10 and v["aligned"] else "wait",options,stop,target

def run():
    days,inventory,blocked=[],[],[]
    for week in range(40,54):
        rec,skip,info=load_week(week,year=2025,source=SOURCE,first=FIRST,last=LAST)
        days+=rec; inventory.append(info); blocked+=skip
        print(info["file"],info["ticks"],len(rec),flush=True)
    days.sort(key=lambda d:d.date)
    if len({d.date for d in days})!=len(days): raise ValueError("duplicate date")
    equity=INITIAL; peak=INITIAL; dd=0; cases=[]
    halted=False
    for d in days:
        if d.date<TEST: continue
        past=[x for x in days if 0<(d.date-x.date).days<=90]
        if len(past)<30:
            blocked.append({"date":str(d.date),"reason":"insufficient past dates"})
            continue
        side,opts,stop,target=decision(d,past)
        row={"date":str(d.date),"signal":side,"stop_usd":stop,"target_usd":target,
             "decision":"wait" if halted else side,"sides":{}}
        for s in ("buy","sell"):
            actual,r=outcome(d.entry,d.path,s,stop,target,SLIP,COMMISSION)
            old=opts[s]
            row["sides"][s]={"actual":actual,"actual_R":r,"estimate":summarize(old["samples"],actual,19),
                            "lower_heuristic":old["lower"],"aligned":old["aligned"]}
        if row["decision"]!="wait":
            equity+=RISK*row["sides"][side]["actual_R"]
            peak=max(peak,equity);dd=max(dd,peak-equity)
            if INITIAL-equity>=MAX_LOSS or peak-equity>=MAX_LOSS: halted=True
        row["paper_equity_USC"]=equity
        cases.append(row)
    trades=[x for x in cases if x["decision"]!="wait"]
    n=len(cases)
    summary={"test_days":n,"trades":len(trades),"wait":n-len(trades),
             "initial_paper_USC":INITIAL,"final_paper_USC":equity,"max_drawdown_USC":dd,
             "total_R":sum(x["sides"][x["decision"]]["actual_R"] for x in trades),
             "risk_stop_triggered":halted,
             "tick_count":sum(x["ticks"] for x in inventory)}
    report={"summary":summary,"cases":cases,"source":SOURCE,"inventory":inventory,"blocked":blocked,
            "limits":"Fixed retrospective December 2025 holdout, small sample, synthetic fractional exposure at 3 USC per R. No broker volume or margin feasibility verified. Stops may gap. No live trading."}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/short-v3.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(summary,indent=2),flush=True)
    if n<15: raise ValueError("insufficient validation days")

if __name__=="__main__":
    run()
