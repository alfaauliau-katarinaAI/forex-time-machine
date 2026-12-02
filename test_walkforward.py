import unittest
from datetime import date, datetime, timezone, timedelta
from walkforward import Day, features, neighbors, translated_outcome, summarize
from time_machine import Quote, outcome

def day(d, f, price=100):
    t=datetime(2026,1,d,9,tzinfo=timezone.utc)
    return Day(t.date(),Quote(t,price,price+0.2),[Quote(t+timedelta(seconds=1),price+12,price+12.2)],f)

class WalkForwardTests(unittest.TestCase):
    def test_nearest_and_no_future(self):
        now=day(4,(1,1,1,1))
        pool=[day(1,(5,5,5,5)),day(2,(1,1,1,1)),day(3,(0,0,0,0))]
        self.assertEqual(neighbors(now,pool,1)[0].date,date(2026,1,2))
        with self.assertRaises(ValueError):
            neighbors(now,pool+[day(5,(1,1,1,1))])
    def test_features_direction(self):
        self.assertGreater(features([100,101,102],0.2)[0],0)
        self.assertLess(features([102,101,100],0.2)[0],0)
        self.assertEqual(features([100,100,100],0.2)[0],0)
    def test_translation(self):
        a=day(3,(0,0,0,0),200)
        b=day(1,(0,0,0,0),100)
        for side in ("buy","sell"):
            x=translated_outcome(a,b,side)
            y=outcome(a.entry,a.path,side,5,10,0.05,0.10)
            self.assertEqual(x[0],y[0])
            self.assertAlmostEqual(x[1],y[1])
    def test_probability_and_reproducibility(self):
        s=[("tp",1.97),("sl",-1.1),("timeout",0)]
        x=summarize(s,"tp",19)
        self.assertEqual(x,summarize(s,"tp",19))
        self.assertAlmostEqual(sum(x["probabilities"].values()),1)
        self.assertAlmostEqual(x["brier"],2/3)
