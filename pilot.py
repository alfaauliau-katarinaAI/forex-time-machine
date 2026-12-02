"""Independent XAUUSD pilot using archived Dukascopy tick data."""
import csv
import gzip
import hashlib
import json
import math
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError
from time_machine import History, Quote, evaluate, OUTCOMES

UTC = timezone.utc
START = datetime(2026, 9, 1, 9, tzinfo=UTC)
DAYS = 72  # archive coverage confirmed through Nov 11 inclusive
SOURCE = "https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-2026/main/data/tick/"
WEEKS = range(35, 46)


def archive_week(week):
    name = f"XAUUSD_2026_w{week:02d}.csv.gz"
    for attempt in range(3):
        try:
            with urlopen(Request(SOURCE + name, headers={"User-Agent":"ForexTimeMachine/1.0"}), timeout=60) as response:
                blob = response.read(60_000_001)
            if not blob or len(blob) > 60_000_000:
                raise ValueError("empty or oversized archive")
            break
        except (HTTPError, URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    rows = []
    # Filter at byte level first, retaining full tick resolution in the tested window.
    with tempfile.TemporaryFile() as f:
        f.write(blob)
        f.seek(0)
        with gzip.GzipFile(fileobj=f) as stream:
            header = stream.readline().decode("ascii").strip().split(",")
            if header != ["timestamp","ask","bid","ask_volume","bid_volume"]:
                raise ValueError(f"unexpected archive schema: {header}")
            for line in stream:
                clock = line[11:19]
                if not b"08:59:00" <= clock <= b"10:00:00":
                    continue
                ts, ask, bid, _, _ = line.decode("ascii").strip().split(",")
                dt = datetime.fromisoformat(ts).replace(tzinfo=UTC)
                if not START.date() <= dt.date() < (START + timedelta(days=DAYS)).date() or dt.weekday() >= 5:
                    continue
                if dt.hour == 10 and dt.microsecond:
                    continue
                b, a = float(bid), float(ask)
                if not (math.isfinite(b) and math.isfinite(a) and 0 < b <= a):
                    raise ValueError("invalid archived bid/ask")
                if rows and dt < rows[-1].time:
                    raise ValueError("archive ticks out of order")
                rows.append(Quote(dt,b,a))
    return rows, {"name":name,"url":SOURCE+name,"sha256":hashlib.sha256(blob).hexdigest(),
                  "compressed_bytes":len(blob),"retained_ticks":len(rows)}


def main():
    rows, inventory = [], []
    for week in WEEKS:
        quotes, info = archive_week(week)
        if rows and quotes and quotes[0].time < rows[-1].time:
            raise ValueError("overlapping archive weeks")
        rows.extend(quotes)
        inventory.append(info)
        print(info["name"],len(quotes),flush=True)
    h = History(rows)
    days = [START+timedelta(days=i) for i in range(DAYS) if (START+timedelta(days=i)).weekday()<5]
    results, blocked = [], []
    for at in days[-10:]:
        for side in ("buy", "sell"):
            try:
                results.append(evaluate(h,at,side,5,10,seconds=3600,gap=60,
                                        lookback=60,minimum=20,replays=10000,
                                        slip=0.05,commission=0.10))
            except ValueError as exc:
                blocked.append({"time":at.isoformat(),"side":side,"reason":str(exc)})
    summary = {}
    for side in ("buy","sell"):
        subset = [r for r in results if r["side"] == side]
        n = len(subset)
        if not n:
            continue
        summary[side] = {
            "n": n,
            "mean_brier": sum(r["evaluation"]["multiclass_brier"] for r in subset)/n,
            "uniform_baseline_brier": 2/3,
            "mean_actual_net_R": sum(r["evaluation"]["actual_net_R"] for r in subset)/n,
            "actual_frequencies": {k:sum(r["evaluation"]["actual"]==k for r in subset)/n for k in OUTCOMES}}
    report = {"source":"Touhid-HZ/xauusd-tick-data-2026, archived Dukascopy, not MT5 broker data",
              "period_start":START.isoformat(),"calendar_days":DAYS,"tick_count":len(rows),
              "archive_inventory":inventory,"blocked":blocked,"summary":summary,"cases":results,
              "status":"PILOT_COMPLETE" if len(results)>=16 else "INSUFFICIENT_DATA",
              "limitations":"Small pilot; paired BUY/SELL dependent; assumed costs; no edge claim."}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/pilot.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(summary,indent=2),flush=True)
    if len(results)<16:
        raise RuntimeError(f"too few evaluation cases: {len(results)}; {blocked}")

if __name__ == "__main__":
    main()
