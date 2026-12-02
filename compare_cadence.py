"""Compare M1, M3, M5 cadence on identical data and paper risk settings."""
import bisect
import gzip
import hashlib
import io
import json
import math
import random
import statistics as st
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError
from walkforward import Day, features, neighbors
from time_machine import Quote, OUTCOMES

UTC=timezone.utc
SOURCE="https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-2025/main/data/tick/"
FIRST=date(2025,7,1)
TEST=date(2025,9,15)
LAST=date(2025,9,30)
SLOTS=range(60)  # load every minute once
HORIZON=30
K=20
REPLAYS=10000
INITIAL=300.0
RISK=3.0
MAX_DD=15.0
DAILY_LOSS=6.0
SLIP=0.05
COMMISSION=0.10
GRID=((2.0,1.5),(2.0,2.0),(4.0,1.5),(4.0,2.0))
MIN_SCORE=0.10

def records_for_day(d,rows):
    times=[q.time for q in rows]
    start=datetime(d.year,d.month,d.day,9,tzinfo=UTC)
    result={}
    for slot in SLOTS:
        at=start+timedelta(minutes=slot)
        end=at+timedelta(minutes=HORIZON)
        def quote_before(t):
            i=bisect.bisect_right(times,t)-1
            if i<0 or (t-times[i]).total_seconds()>60:
                raise ValueError("missing quote")
            return rows[i]
        try:
            pre=[quote_before(at-timedelta(minutes=m)).mid for m in range(30,-1,-1)]
            entry=quote_before(at)
            path=rows[bisect.bisect_right(times,at):bisect.bisect_right(times,end)]
            if not path or (end-path[-1].time).total_seconds()>60:
                continue
            if any((b.time-a.time).total_seconds()>60 for a,b in zip([entry]+path,path)):
                continue
            result[slot]=Day(d,entry,path,features(pre,entry.ask-entry.bid))
        except ValueError:
            continue
    return result

def load_week(week):
    name=f"XAUUSD_2025_w{week:02d}.csv.gz"
    for attempt in range(3):
        try:
            with urlopen(Request(SOURCE+name,headers={"User-Agent":"ForexTimeMachine/4.0"}),timeout=90) as response:
                blob=response.read(60_000_001)
            if not blob or len(blob)>60_000_000: raise ValueError("archive size")
            break
        except (URLError,TimeoutError):
            if attempt==2: raise
            time.sleep(2**attempt)
    days={}; rows=[]; active=None; count=0
    def flush():
        if rows: days[active]=records_for_day(active,rows)
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
        if stream.readline().decode("ascii").strip()!="timestamp,ask,bid,ask_volume,bid_volume":
            raise ValueError("schema")
        for line in stream:
            if not b"08:29:00"<=line[11:19]<=b"10:29:00": continue
            ts,ask,bid,_,_=line.decode("ascii").strip().split(",")
            dt=datetime.fromisoformat(ts).replace(tzinfo=UTC)
            d=dt.date()
            if not FIRST<=d<=LAST or d.weekday()>=5: continue
            b,a=float(bid),float(ask)
            if not (math.isfinite(b) and math.isfinite(a) and 0<b<=a): raise ValueError("quote")
            if d!=active:
                flush(); rows=[]; active=d
            if rows and dt<rows[-1].time: raise ValueError("quote order")
            rows.append(Quote(dt,b,a));count+=1
        flush()
    return days,{"file":name,"sha256":hashlib.sha256(blob).hexdigest(),"ticks":count}

def trade(entry,path,side,stop,target):
    sign=1 if side=="buy" else -1
    fill=entry.ask+SLIP if sign==1 else entry.bid-SLIP
    def executable(q): return q.bid if sign==1 else q.ask
    for q in (entry,*path):
        move=sign*(executable(q)-fill)
        if move<=-stop: return "sl",(move-SLIP-COMMISSION)/stop,q.time
        if move>=target: return "tp",(target-SLIP-COMMISSION)/stop,q.time
    q=path[-1]
    return "timeout",(sign*(executable(q)-fill)-SLIP-COMMISSION)/stop,q.time

def candidate(current,near,side,stop,target):
    rs=[]; tags=[]
    for old in near:
        # Translate the historical entry while preserving historical path/spread.
        shift=old.entry.mid-current.entry.mid
        entry=Quote(old.entry.time,current.entry.bid+shift,current.entry.ask+shift)
        tag,r,_=trade(entry,old.path,side,stop,target)
        rs.append(r);tags.append(tag)
    mu=st.mean(rs)
    score=mu-0.5*st.stdev(rs)/math.sqrt(len(rs))
    # Resample historical path outcomes; empirical score avoids Monte Carlo ranking noise.
    draws=random.Random(19).choices(tags,k=REPLAYS)
    return {"side":side,"stop":stop,"target":target,"expected_R":mu,"score":score,
            "probabilities":{k:tags.count(k)/len(tags) for k in OUTCOMES},
            "bootstrap_probabilities":{k:draws.count(k)/REPLAYS for k in OUTCOMES}}

def select(current,past):
    near=neighbors(current,past,K)
    candidates=[]
    for stop,rr in GRID:
        if stop<2.5*(current.entry.ask-current.entry.bid): continue
        for side in ("buy","sell"):
            candidates.append(candidate(current,near,side,stop,stop*rr))
    return max(candidates,key=lambda x:x["score"],default=None),len(candidates)

def load_data():
    days={};inventory=[]
    for week in range(26,40):
        block,info=load_week(week)
        if set(days)&set(block): raise ValueError("duplicate dates")
        days.update(block);inventory.append(info)
        print(info["file"],info["ticks"],len(block),flush=True)
    return days,inventory

def evaluate_cadence(days,inventory,interval):
    equity=peak=INITIAL;dd=0;halted=False;cases=[];n_days=0
    counts={"scans":0,"evaluated":0,"candidates":0,"wait":0,"blocked":0,"trades":0}
    for d in sorted(days):
        if d<TEST:continue
        n_days+=1; day_start=equity; free_at=None; ntrades=0
        for slot in range(0,60,interval):
            counts["scans"]+=1
            current=days[d].get(slot)
            if current is None:
                counts["blocked"]+=1;continue
            at=datetime(d.year,d.month,d.day,9,tzinfo=UTC)+timedelta(minutes=slot)
            if halted or ntrades>=3 or day_start-equity>=DAILY_LOSS or (free_at and at<=free_at):
                counts["blocked"]+=1;continue
            past=[days[p][slot] for p in sorted(days) if 0<(d-p).days<=90 and slot in days[p]]
            if len(past)<30:
                counts["blocked"]+=1;continue
            best,n=select(current,past)
            counts["evaluated"]+=1;counts["candidates"]+=n
            if best is None or best["score"]<=MIN_SCORE:
                counts["wait"]+=1;continue
            tag,r,exit_time=trade(current.entry,current.path,best["side"],best["stop"],best["target"])
            # Hold until horizon even if exit earlier, avoiding overlapping trades/data leakage.
            free_at=at+timedelta(minutes=HORIZON)
            equity+=RISK*r;peak=max(peak,equity);dd=max(dd,peak-equity)
            ntrades+=1;counts["trades"]+=1
            if peak-equity>=MAX_DD or INITIAL-equity>=MAX_DD: halted=True
            cases.append({"time":at.isoformat(),"selection":best,"actual":tag,"net_R":r,
                          "exit_quote_time":exit_time.isoformat(),"equity_USC":equity})
    summary={"test_days":n_days,**counts,"initial_USC":INITIAL,"final_USC":equity,
             "net_USC":equity-INITIAL,"drawdown_USC":dd,"halted":halted,
             "win_rate":sum(x["net_R"]>0 for x in cases)/len(cases) if cases else None,
             "mean_net_R":st.mean(x["net_R"] for x in cases) if cases else None,
             "ticks":sum(x["ticks"] for x in inventory)}
    report={"summary":summary,"cases":cases,"inventory":inventory,
            "settings":{"test_from":str(TEST),"test_to":str(LAST),"scan_utc":"09:00-09:59 UTC","interval_minutes":interval,
                        "horizon_minutes":HORIZON,"grid":GRID,"replays":REPLAYS,"score_threshold":MIN_SCORE,
                        "risk_USC":RISK,"max_dd_USC":MAX_DD,"daily_loss_USC":DAILY_LOSS},
            "limitations":"Short exploratory paper test, one hour of daily scanning, fixed assumed costs, fractional exposure not verified against broker lot or margin. Stops may gap beyond planned risk. Repeated resampling is not independent evidence."}
    if n_days<8: raise ValueError("too few test days")
    return report

def run():
    days,inventory=load_data()
    comparison={}
    for interval in (1,3,5):
        comparison[f"M{interval}"]=evaluate_cadence(days,inventory,interval)
        print(f"M{interval}",json.dumps(comparison[f"M{interval}"]["summary"]),flush=True)
    Path("reports").mkdir(exist_ok=True)
    Path("reports/cadence.json").write_text(json.dumps(comparison,indent=2,allow_nan=False))
    print("COMPARISON",json.dumps({k:v["summary"] for k,v in comparison.items()}),flush=True)

if __name__=="__main__":run()
