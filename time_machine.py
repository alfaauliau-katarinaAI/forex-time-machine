#!/usr/bin/env python3
"""Research-only historical quote replay, Python 3.10+, no broker orders."""
import argparse
import bisect
import csv
import hashlib
import io
import itertools
import json
import math
import random
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
OUTCOMES = ("tp", "sl", "timeout")


def utc(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamps must carry a UTC offset")
    return dt.astimezone(UTC)


@dataclass(frozen=True)
class Quote:
    time: datetime
    bid: float
    ask: float

    @property
    def mid(self):
        return (self.bid + self.ask) / 2


def read_quotes(path):
    raw = Path(path).read_bytes()
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not {"time", "bid", "ask"}.issubset(rows.fieldnames or []):
        raise ValueError("CSV needs time,bid,ask")
    quotes = []
    for row in rows:
        q = Quote(utc(row["time"]), float(row["bid"]), float(row["ask"]))
        if not (math.isfinite(q.bid) and math.isfinite(q.ask) and 0 < q.bid <= q.ask):
            raise ValueError("invalid bid/ask")
        if quotes and q.time < quotes[-1].time:
            raise ValueError("timestamps not sorted")
        quotes.append(q)
    if not quotes:
        raise ValueError("empty quotes")
    return quotes, hashlib.sha256(raw).hexdigest()


class History:
    def __init__(self, quotes):
        self.quotes = quotes
        self.times = [q.time for q in quotes]

    def entry(self, at, gap):
        i = bisect.bisect_right(self.times, at) - 1
        if i < 0 or (at - self.times[i]).total_seconds() > gap:
            raise ValueError("entry quote missing or stale")
        return self.quotes[i]

    def window(self, at, seconds, gap):
        end = at + timedelta(seconds=seconds)
        entry = self.entry(at, gap)
        i = bisect.bisect_right(self.times, at)
        j = bisect.bisect_right(self.times, end)
        path = self.quotes[i:j]
        if not path or (end - path[-1].time).total_seconds() > gap:
            raise ValueError("missing end quote")
        prev = entry
        for q in path:
            if (q.time - prev.time).total_seconds() > gap:
                raise ValueError("quote gap exceeds threshold")
            prev = q
        return entry, path

    def analogs(self, at, seconds, gap, lookback_days):
        # Same UTC time of day, one nonoverlapping historical window per date.
        # Never use the current date or quotes from the future.
        for d in range(1, lookback_days + 1):
            anchor = at - timedelta(days=d)
            if anchor + timedelta(seconds=seconds) >= at:
                continue
            try:
                entry, path = self.window(anchor, seconds, gap)
            except ValueError:
                continue
            yield anchor, entry, path


def outcome(entry, path, side, stop, target, slip=0.0, commission=0.0):
    # Price-distance units, not pips; adverse slippage on entry and exit.
    sign = 1 if side == "buy" else -1
    fill = entry.ask + slip if sign == 1 else entry.bid - slip
    sl = fill - sign * stop
    tp = fill + sign * target
    for q in itertools.chain((entry,), path):
        executable = q.bid if sign == 1 else q.ask
        if sign * (executable - sl) <= 0:
            # Stop fills at executable quote, including gap and slippage.
            exit_price = executable - sign * slip
            return "sl", (sign * (exit_price - fill) - commission) / stop
        if sign * (executable - tp) >= 0:
            # Conservative limit fill: no favorable price improvement.
            return "tp", (target - slip - commission) / stop
    executable = path[-1].bid if sign == 1 else path[-1].ask
    return "timeout", (sign * (executable - fill) - slip - commission) / stop


def validate(side, stop, target, slip, commission, seconds, gap, lookback, minimum, replays):
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    if not all(math.isfinite(x) for x in (stop, target, slip, commission, gap)):
        raise ValueError("non-finite parameter")
    if min(stop, target, gap) <= 0 or min(slip, commission) < 0:
        raise ValueError("invalid distances or costs")
    if not 0 < seconds < 86400 or not 1 <= minimum <= lookback or replays < 1:
        raise ValueError("invalid horizon or sample size")


def forecast(history, at, side, stop, target, *, seconds=3600, gap=60,
             lookback=90, minimum=20, replays=10000, seed=19, slip=0.0, commission=0.0):
    validate(side, stop, target, slip, commission, seconds, gap, lookback, minimum, replays)
    current = history.entry(at, gap)
    samples = []
    for anchor, base, past in history.analogs(at, seconds, gap, lookback):
        # Preserve each contiguous historical path and its absolute spread.
        # Shift historical mid-price to the current mid; do not splice ticks.
        shift = current.mid - base.mid
        translated = [Quote(q.time, q.bid + shift, q.ask + shift) for q in past]
        if any(q.bid <= 0 for q in translated):
            continue
        samples.append((anchor, *outcome(current, translated, side, stop, target, slip, commission)))
    if len(samples) < minimum:
        raise ValueError(f"insufficient historical windows: {len(samples)}/{minimum}")
    rng = random.Random(seed)
    draws = rng.choices(samples, k=replays)
    def summary(items):
        counts = Counter(x[1] for x in items)
        return {"probabilities": {k: counts[k] / len(items) for k in OUTCOMES},
                "mean_net_R": sum(x[2] for x in items) / len(items)}
    return {"mode": "research_only", "as_of_utc": at.isoformat(), "side": side,
            "entry_bid": current.bid, "entry_ask": current.ask,
            "stop_distance": stop, "target_distance": target, "horizon_seconds": seconds,
            "max_quote_gap_seconds": gap, "lookback_days": lookback,
            "slippage_per_fill": slip, "commission_roundtrip_price_units": commission,
            "historical_windows": len(samples), "excluded_calendar_days": lookback - len(samples),
            "replays": replays, "seed": seed,
            "empirical": summary(samples), "bootstrap": summary(draws),
            "warning": "Repeated draws are not independent evidence; estimates are not guarantees."}


def evaluate(history, at, side, stop, target, **options):
    prediction = forecast(history, at, side, stop, target, **options)
    entry, path = history.window(at, options.get("seconds", 3600), options.get("gap", 60))
    actual, net_r = outcome(entry, path, side, stop, target,
                            options.get("slip", 0.0), options.get("commission", 0.0))
    p = prediction["empirical"]["probabilities"]
    prediction["evaluation"] = {"actual": actual, "actual_net_R": net_r,
                                "multiclass_brier": sum((p[k] - int(k == actual)) ** 2 for k in OUTCOMES)}
    return prediction


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("forecast", "evaluate"))
    parser.add_argument("csv")
    parser.add_argument("--as-of", required=True, help="ISO timestamp with explicit timezone")
    parser.add_argument("--side", choices=("buy", "sell"), required=True)
    parser.add_argument("--stop", type=float, required=True, help="absolute price distance")
    parser.add_argument("--target", type=float, required=True, help="absolute price distance")
    parser.add_argument("--seconds", type=int, default=3600)
    parser.add_argument("--gap", type=float, default=60)
    parser.add_argument("--lookback", type=int, default=90)
    parser.add_argument("--minimum", type=int, default=20)
    parser.add_argument("--replays", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=19)
    parser.add_argument("--slip", type=float, default=0.0)
    parser.add_argument("--commission", type=float, default=0.0)
    args = parser.parse_args()
    try:
        quotes, digest = read_quotes(args.csv)
        fn = forecast if args.mode == "forecast" else evaluate
        result = fn(History(quotes), utc(args.as_of), args.side, args.stop, args.target,
                    seconds=args.seconds, gap=args.gap, lookback=args.lookback,
                    minimum=args.minimum, replays=args.replays, seed=args.seed,
                    slip=args.slip, commission=args.commission)
        result["input_sha256"] = digest
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, f"BLOCKED: {exc}\n")


if __name__ == "__main__":
    main()
