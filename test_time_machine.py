import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time_machine import History, Quote, forecast, evaluate, outcome, read_quotes, utc

AT = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)

def fixture(future=True):
    rows = []
    for d in range(30, -1, -1):
        start = AT - timedelta(days=d)
        moves = (0, 0.7, 1.5) if d % 3 == 0 else (0, -0.7, -1.5) if d % 3 == 1 else (0, 0.1, 0.2)
        for i, move in enumerate(moves):
            if d == 0 and i and not future:
                continue
            rows.append(Quote(start + timedelta(seconds=i*30), 2000+move, 2000.1+move))
    return History(rows)

OPT = dict(seconds=60, gap=30, lookback=30, minimum=20, replays=10000)

class ReplayTests(unittest.TestCase):
    def test_reproducible_and_balanced(self):
        a = forecast(fixture(), AT, "buy", 1, 1, **OPT)
        self.assertEqual(a, forecast(fixture(), AT, "buy", 1, 1, **OPT))
        self.assertEqual(a["historical_windows"], 30)
        self.assertEqual(a["replays"], 10000)
        self.assertEqual(a["empirical"]["probabilities"], dict.fromkeys(("tp","sl","timeout"),1/3))
        self.assertAlmostEqual(sum(a["bootstrap"]["probabilities"].values()), 1)

    def test_no_lookahead(self):
        self.assertEqual(forecast(fixture(), AT, "buy", 1, 1, **OPT),
                         forecast(fixture(False), AT, "buy", 1, 1, **OPT))

    def test_both_sides_and_brier(self):
        for side, actual in (("buy","tp"),("sell","sl")):
            a = evaluate(fixture(), AT, side, 1, 1, **OPT)
            self.assertEqual(a["evaluation"]["actual"], actual)
            self.assertAlmostEqual(a["evaluation"]["multiclass_brier"], 2/3)

    def test_stop_gap_and_costs(self):
        entry=Quote(AT,100,100.2)
        path=[Quote(AT+timedelta(seconds=1),98,98.2)]
        tag,r=outcome(entry,path,"buy",1,2,0.1,0.1)
        self.assertEqual(tag,"sl")
        self.assertAlmostEqual(r,-2.5)
        self.assertEqual(outcome(entry,path,"buy",0.1,2)[0],"sl")

    def test_no_data_and_gap(self):
        with self.assertRaisesRegex(ValueError,"insufficient"):
            forecast(fixture(), AT, "buy", 1, 1, **{**OPT,"gap":10})
        with self.assertRaisesRegex(ValueError,"missing end"):
            evaluate(fixture(False),AT,"buy",1,1,**OPT)

    def test_csv_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/"ticks.csv"
            p.write_text("time,bid,ask\n2026-12-01T09:00:00Z,100,101\n", encoding="utf-8")
            q,digest=read_quotes(p)
            self.assertEqual(len(digest),64)
            self.assertEqual(q[0].time,AT)
            p.write_text("time,bid,ask\n2026-12-01T09:00:00Z,101,100\n", encoding="utf-8")
            with self.assertRaises(ValueError): read_quotes(p)
        with self.assertRaises(ValueError): utc("2026-12-01T09:00:00")

if __name__=="__main__":
    unittest.main()
