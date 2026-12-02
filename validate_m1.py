"""Frozen M1 settings on separate earlier dates; retrospective paper test."""
import json
from datetime import date
from pathlib import Path
import compare_cadence as c

def run():
    c.FIRST=date(2025,1,1)
    c.TEST=date(2025,4,1)
    c.LAST=date(2025,6,30)
    days={};inventory=[]
    for week in range(1,27):
        block,info=c.load_week(week)
        if set(days)&set(block): raise ValueError("duplicate dates")
        days.update(block);inventory.append(info)
        print(info["file"],info["ticks"],len(block),flush=True)
    report=c.evaluate_cadence(days,inventory,1)
    report["limitations"] += " Separate historical test period, not live or prospective. Drawdown is on closed-trade balances, not intratrade equity."
    s=report["summary"]
    if s["test_days"]<50: raise ValueError("insufficient dates")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m1-validation.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print("M1_VALIDATION",json.dumps(s),flush=True)

if __name__=="__main__":run()
