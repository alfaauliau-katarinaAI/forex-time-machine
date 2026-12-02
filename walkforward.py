"""Fixed walk-forward comparison of time-only and market-state analogs."""
import bisect
import gzip
import hashlib
import json
import math
import random
import statistics as st
import time
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import URLError
from dataclasses import dataclass
from time_machine import Quote, outcome, OUTCOMES

UTC=timezone.utc
SOURCE="https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-2026/main/data/tick/"
FIRST=date(2026,1,1)
TEST_START=date(2026,5,1)
LAST=date(2026,11,11)
K=20
LOOKBACK=120
STOP,TARGET=5.0,10.0
SLIP,COMMISSION=0.05,0.10
REPLAYS=10000


@dataclass
class Day:
    date: date
    entry: Quote
    path: list
    features: tuple


def features(prices, spread):
    diffs=[b-a for a,b in zip(prices,prices[1:])]
    vol=math.sqrt(sum(x*x for x in diffs))
    move=prices[-1]-prices[0]
    return (move/max(vol,0.01), math.log1p(vol), move/max(sum(map(abs,diffs)),0.01), math.log1p(spread))


def day_record(d, rows):
    at=datetime(d.year,d.month,d.day,9,tzinfo=UTC)
    times=[q.time for q in rows]
    j=bisect.bisect_right(times,at)
    if j==0 or at-rows[j-1].time>timedelta(seconds=60):
        raise ValueError("stale entry")
    prices=[]
    for minute in range(30,-1,-1):
        t=at-timedelta(minutes=minute)
        i=bisect.bisect_right(times,t)-1
        if i<0 or t-rows[i].time>timedelta(seconds=60):
            raise ValueError("missing pre-entry quote")
        prices.append(rows[i].mid)
    entry=rows[j-1]
    path=rows[j:]
    if not path or at+timedelta(hours=1)-path[-1].time>timedelta(seconds=60):
        raise ValueError("missing end quote")
    if any((b.time-a.time).total_seconds()>60 for a,b in zip([entry]+path,path)):
        raise ValueError("future quote gap")
    return Day(d,entry,path,features(prices,entry.ask-entry.bid))


def neighbors(current, past, k=K):
    if any(x.date>=current.date for x in past):
        raise ValueError("future data in analog pool")
    cols=list(zip(*(x.features for x in past)))
    scales=[max(st.median(abs(v-st.median(c)) for v in c)*1.4826,0.05) for c in cols]
    def distance(x):
        return sum(((a-b)/s)**2 for a,b,s in zip(x.features,current.features,scales))
    return sorted(past,key=lambda x:(distance(x),x.date))[:k]


def translated_outcome(current, historical, side):
    # Equivalent to shifting historical path to current mid, without allocating ticks.
    shift=historical.entry.mid-current.entry.mid
    entry=Quote(historical.entry.time,current.entry.bid+shift,current.entry.ask+shift)
    return outcome(entry,historical.path,side,STOP,TARGET,SLIP,COMMISSION)


def summarize(samples, actual, seed):
    p={k:sum(o==k for o,r in samples)/len(samples) for k in OUTCOMES}
    draws=random.Random(seed).choices(samples,k=REPLAYS)
    return {"probabilities":p,"expected_R":st.mean(r for o,r in samples),
            "bootstrap_probabilities":{k:sum(o==k for o,r in draws)/REPLAYS for k in OUTCOMES},
            "brier":sum((p[k]-int(k==actual))**2 for k in OUTCOMES)}


def load_week(week, year=2026, source=SOURCE, first=FIRST, last=LAST):
    name=f"XAUUSD_{year}_w{week:02d}.csv.gz"
    for attempt in range(3):
        try:
            with urlopen(Request(source+name,headers={"User-Agent":"ForexTimeMachine/2.0"}),timeout=90) as response:
                blob=response.read(60_000_001)
            if not blob or len(blob)>60_000_000:
                raise ValueError("bad archive size")
            break
        except (URLError,TimeoutError):
            if attempt==2: raise
            time.sleep(2**attempt)
    records,blocked=[],[]
    active=None
    rows=[]
    count=0
    def flush():
        if rows:
            try: records.append(day_record(active,rows))
            except ValueError as e: blocked.append({"date":str(active),"reason":str(e)})
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
        if stream.readline().decode("ascii").strip()!="timestamp,ask,bid,ask_volume,bid_volume":
            raise ValueError("unexpected archive schema")
        for line in stream:
            if not b"08:29:00"<=line[11:19]<=b"10:00:00": continue
            ts,ask,bid,_,_=line.decode("ascii").strip().split(",")
            dt=datetime.fromisoformat(ts).replace(tzinfo=UTC)
            d=dt.date()
            if not first<=d<=last or d.weekday()>=5 or (dt.hour==10 and dt.microsecond): continue
            b,a=float(bid),float(ask)
            if not (math.isfinite(b) and math.isfinite(a) and 0<b<=a):
                raise ValueError("invalid bid ask")
            if d!=active:
                flush()
                rows=[]
                active=d
            if rows and dt<rows[-1].time: raise ValueError("out of order")
            rows.append(Quote(dt,b,a))
            count+=1
        flush()
    return records,blocked,{"file":name,"sha256":hashlib.sha256(blob).hexdigest(),"ticks":count}


def run():
    days,blocked,inventory=[],[],[]
    for week in range(1,46):
        rec,skip,info=load_week(week)
        days.extend(rec);blocked.extend(skip);inventory.append(info)
        print(info["file"],info["ticks"],len(rec),flush=True)
    if len({d.date for d in days})!=len(days): raise ValueError("duplicate dates")
    days.sort(key=lambda x:x.date)
    cases=[]
    for current in days:
        if current.date<TEST_START: continue
        past=[d for d in days if 0<(current.date-d.date).days<=LOOKBACK]
        if len(past)<30:
            blocked.append({"date":str(current.date),"reason":"insufficient training dates"})
            continue
        near=neighbors(current,past)
        daily={"date":str(current.date),"training_days":len(past),"matched_days":len(near),"sides":{}}
        for side in ("buy","sell"):
            actual,r=outcome(current.entry,current.path,side,STOP,TARGET,SLIP,COMMISSION)
            replay={d.date:translated_outcome(current,d,side) for d in past}
            base=summarize(list(replay.values()),actual,19)
            match=summarize([replay[d.date] for d in near],actual,19)
            daily["sides"][side]={"actual":actual,"actual_R":r,"baseline":base,"matched":match}
        chosen=max(("buy","sell"),key=lambda s:daily["sides"][s]["matched"]["expected_R"])
        daily["decision"]=chosen if daily["sides"][chosen]["matched"]["expected_R"]>0.15 else "wait"
        cases.append(daily)
    n=len(cases)
    if not n: raise ValueError("no evaluation cases")
    summary={}
    for side in ("buy","sell"):
        records=[x["sides"][side] for x in cases]
        summary[side]={"n":n,"baseline_brier":st.mean(x["baseline"]["brier"] for x in records),
                       "matched_brier":st.mean(x["matched"]["brier"] for x in records),
                       "uniform_brier":2/3,"always_trade_mean_R":st.mean(x["actual_R"] for x in records)}
    selected=[x["sides"][x["decision"]]["actual_R"] for x in cases if x["decision"]!="wait"]
    summary["filter"]={"trades":len(selected),"wait":n-len(selected),"coverage":len(selected)/n,
                       "total_R":sum(selected),"mean_R_per_day":sum(selected)/n,
                       "mean_R_per_trade":st.mean(selected) if selected else None}
    report={"status":"COMPLETE" if n>=100 else "INSUFFICIENT_TEST_DAYS","source":SOURCE,
            "test_start":str(TEST_START),"test_end":str(LAST),"evaluation_days":n,
            "retained_ticks":sum(x["ticks"] for x in inventory),"inventory":inventory,"blocked":blocked,
            "settings":{"lookback_days":LOOKBACK,"neighbors":K,"stop_usd":STOP,"target_usd":TARGET,
                        "slip_per_fill_usd":SLIP,"commission_usd":COMMISSION,"replays":REPLAYS,
                        "entry_utc":"09:00","horizon_minutes":60,"wait_threshold_R":0.15},
            "summary":summary,"cases":cases,
            "limitations":"Exploratory comparison, prior pilot overlaps this period, no untouched final validation. Feed and costs not broker-specific. WAIT is not a calibrated confidence guarantee."}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/walkforward.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps({k:report[k] for k in ("status","evaluation_days","retained_ticks","summary")},indent=2),flush=True)
    if n<100: raise ValueError("fewer than 100 evaluation days")


if __name__=="__main__":
    run()
