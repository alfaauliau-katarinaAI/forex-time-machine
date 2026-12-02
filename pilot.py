"""Independent XAUUSD pilot using Dukascopy public historical quotes."""
import csv
import json
import lzma
import struct
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError
from time_machine import History, Quote, evaluate, OUTCOMES

UTC = timezone.utc
RECORD = struct.Struct(">3I2f")
START = datetime(2026, 9, 1, 9, tzinfo=UTC)
DAYS = 75

def download(hour):
    url = ("https://datafeed.dukascopy.com/datafeed/XAUUSD/"
           f"{hour.year}/{hour.month-1:02d}/{hour.day:02d}/{hour.hour:02d}h_ticks.bi5")
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent":"ForexTimeMachine/1.0"}), timeout=20) as response:
                blob = response.read()
            if not blob:
                return []
            data = lzma.decompress(blob)
            if len(data) % RECORD.size:
                raise ValueError("invalid tick record length")
            out = []
            prev = -1
            for ms, ask, bid, av, bv in RECORD.iter_unpack(data):
                if not prev <= ms < 3600000 or not 0 < bid <= ask:
                    raise ValueError("invalid timestamp or quote")
                prev = ms
                out.append(Quote(hour + timedelta(milliseconds=ms), bid/1000, ask/1000))
            return out
        except HTTPError as e:
            if e.code == 404:
                return []
            if attempt == 2:
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)

def main():
    rows, days, missing = [], [], []
    for i in range(DAYS):
        at = START + timedelta(days=i)
        if at.weekday() >= 5:
            continue
        prev = download(at - timedelta(hours=1))
        current = download(at)
        if not prev or not current:
            missing.append(at.date().isoformat())
            continue
        rows.extend(q for q in prev if q.time >= at-timedelta(seconds=60))
        rows.extend(current)
        days.append(at)
        print(at.date(), len(current), flush=True)
    h = History(rows)
    if len(days) < 40:
        raise RuntimeError("insufficient usable historical dates")
    # Fixed final ten available dates; all predictors use earlier dates only.
    results, blocked = [], []
    for at in days[-10:]:
        for side in ("buy", "sell"):
            try:
                results.append(evaluate(h,at,side,5,10,seconds=3600,gap=60,
                                        lookback=60,minimum=20,replays=10000,
                                        slip=0.05,commission=0.10))
            except ValueError as exc:
                blocked.append({"time":at.isoformat(),"side":side,"reason":str(exc)})
    if len(results) < 16:
        raise RuntimeError(f"too few evaluation cases: {len(results)}; {blocked}")
    summary = {}
    for side in ("buy","sell"):
        subset = [r for r in results if r["side"] == side]
        if not subset:
            raise RuntimeError("missing side")
        n = len(subset)
        summary[side] = {
            "n": n,
            "mean_brier": sum(r["evaluation"]["multiclass_brier"] for r in subset)/n,
            "uniform_baseline_brier": 2/3,
            "mean_actual_net_R": sum(r["evaluation"]["actual_net_R"] for r in subset)/n,
            "actual_frequencies": {k:sum(r["evaluation"]["actual"]==k for r in subset)/n for k in OUTCOMES}}
    report = {"source":"Dukascopy XAUUSD historical bid/ask, not MT5 broker data",
              "period_start":START.isoformat(),"calendar_days":DAYS,"tick_count":len(rows),
              "usable_days":len(days),"missing_days":missing,"blocked":blocked,
              "summary":summary,"cases":results,
              "limitations":"Small pilot; paired BUY/SELL are dependent; assumed costs; no trading edge claim."}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/pilot.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__ == "__main__":
    main()
