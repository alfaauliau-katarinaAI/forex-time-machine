# Forex Time Machine

Research-only prototype, independent of Katarina AI. Python 3.10+; standard library only. Inspired by [Jake Schincariol's Day Trader Skill](https://github.com/Jakeschincariol/day-trader-skill); separate implementation, not a fork.

## Quick start

Provide a private CSV for ONE broker symbol (e.g. XAUUSD), sorted by timestamp, with time,bid,ask. Timestamps must have explicit timezone offsets. Example format only:

    time,bid,ask
    2026-12-01T09:00:00Z,2000.00,2000.20

Run tests:

    python -m unittest -v

Forecast (replace example timestamp, distances and data with actual inputs):

    python time_machine.py forecast data/ticks.csv --as-of 2026-12-01T09:00:00Z --side buy --stop 5 --target 10 --seconds 3600 --replays 10000

Use evaluate instead of forecast to compare with the subsequent quote path and calculate multiclass Brier score. Run BUY and SELL separately. Distances and slippage are absolute price units, not pips. Commission is round-trip cost converted to price units per unit of exposure. Set actual broker costs; zero defaults are not evidence of profitability.

## Method and limitations

- Select contiguous historical windows at the same UTC time on earlier days. Translate midpoint to the current quote while preserving absolute historical spread.
- Default 90 calendar days of history, at least 20 valid windows; reject stale quotes and excessive gaps.
- Report empirical TP/SL/timeout probabilities and net R, plus 10,000 seeded resamples with replacement. Resampling does not create new independent market evidence.
- Stop gaps may exceed planned risk. No order execution. No automatic broker connection or real-data validation yet.
- Same UTC time does not automatically account for DST, regime shifts or economic news. No claim of calibrated predictive accuracy. Validate on unseen periods against baseline models before interpreting as a trading edge.

Keep broker data and credentials out of this public repository. Katarina AI and Stage 0 are out of scope.
