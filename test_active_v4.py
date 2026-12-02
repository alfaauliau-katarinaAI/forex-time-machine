import unittest
from datetime import date,datetime,timedelta,timezone
from time_machine import Quote
from walkforward import Day
from active_v4 import trade,candidate,select,records_for_day

class ActiveTests(unittest.TestCase):
    def test_trade_gap(self):
        t=datetime(2025,9,15,9,tzinfo=timezone.utc)
        q=Quote(t,100,100.2)
        tag,r,exit_t=trade(q,[Quote(t+timedelta(seconds=1),97,97.2)],"buy",2,4)
        self.assertEqual(tag,"sl")
        self.assertLess(r,-1)
        self.assertEqual(exit_t,t+timedelta(seconds=1))
    def test_select_blocks_future(self):
        t=datetime(2025,9,15,9,tzinfo=timezone.utc)
        q=Quote(t,100,100.2)
        d=Day(t.date(),q,[Quote(t+timedelta(seconds=1),105,105.2)],(1,1,1,1))
        with self.assertRaises(ValueError): select(d,[d])
    def test_candidate_repeatable(self):
        t=datetime(2025,9,15,9,tzinfo=timezone.utc)
        def d(i):
            a=t-timedelta(days=i)
            return Day(a.date(),Quote(a,100,100.2),[Quote(a+timedelta(seconds=1),105,105.2)],(1,1,1,1))
        near=[d(i) for i in range(1,21)]
        x=candidate(d(0),near,"buy",2,4)
        self.assertEqual(x,candidate(d(0),near,"buy",2,4))
        self.assertEqual(x["bootstrap_probabilities"]["tp"],1)
