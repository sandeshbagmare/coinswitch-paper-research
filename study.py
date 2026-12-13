"""Rank validation folds before evaluating the selected rule."""
from datetime import date, timedelta
import csv
import json
from math import prod
from pathlib import Path
from statistics import median
from dataclasses import asdict
from market import ASSETS, START, END, WARM, binance, digest, Bar, validate
from engine import candidates, Rule, COST, indicators, simulate

CUT = date(2025, 12, 1)
FOLDS = [date(2022+i//2+(i%2), 12 if i%2==0 else 6, 1) for i in range(7)]
DOC = Path("docs")


def load():
    data = {}
    folder = Path(".cache")
    folder.mkdir(exist_ok=True)
    start = START-timedelta(days=WARM)
    for a in ASSETS:
        path = folder / (a+".json")
        if path.exists():
            rows = json.loads(path.read_text())
            bars = validate([Bar(date.fromisoformat(d), *v) for d,*v in rows], start, END)
        else:
            bars = binance(a, start, END)
            path.write_text(json.dumps(bars, default=str))
        data[a] = (bars, indicators(bars))
    return data


def evaluate(data, rule):
    def folds(cost):
        return [simulate(data, a, b, rule, cost)[0] for a,b in zip(FOLDS, FOLDS[1:])]
    base = folds(COST)
    stress = prod(1+x["net"] for x in folds(2*COST))-1
    gains = [x["net"] for x in base]
    n = sum(x["trades"] for x in base)
    rate = sum(x["wins"] for x in base)/n if n else 0
    score = median(gains)-max(x["drawdown"] for x in base)/2
    good = sum(x>0 for x in gains)
    tier = 3 if n < 30 else 2 if rate < .70 else 1 if stress <= 0 or good < 4 else 0
    return dict(rule=rule.name, tier=tier, score=score, trades=n, win_rate=rate,
                profitable_folds=good, double_net=stress,
                **{str(day):gain for day,gain in zip(FOLDS,gains)})


def ranking(data):
    rows = [evaluate(data, r) for r in candidates()]
    return sorted(rows, key=lambda x:(x["tier"], -x["score"], x["trades"], x["rule"]))


def table(file, rows):
    with (DOC/file).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def period(data, rule, start, tag):
    stats, eq, logs, _ = simulate(data, start, END, rule)
    hold, ref, _, _ = simulate(data, start, END, Rule("hold"))
    stress = {key:simulate(data, start, END, rule, **opts)[0]
              for key,opts in [("double", dict(cost=COST*2)), ("late", dict(delay=1)),
                               ("deeper", dict(penetration=.005)),
                               ("combined", dict(cost=COST*2, delay=1, penetration=.005))]}
    table(tag+"-trades.csv", logs)
    table(tag+"-equity.csv", [dict(day=str(start+timedelta(days=i)), strategy=a, hold=b)
                              for i,(a,b) in enumerate(zip(eq,ref))])
    return dict(start=str(start), last=str(END-timedelta(days=1)),
                base=stats, hold=hold, **stress)


def checks(selected, report):
    b,h = report["base"],report["hold"]
    return dict(validation=selected["tier"]==0, profitable=b["net"]>0,
                double=report["double"]["net"]>0, delayed=report["late"]["net"]>0,
                drawdown=b["drawdown"]<=.2, sample=b["trades"]>=12,
                majority=b["win_rate"]>=.7,
                payoff=(b["profit_factor"] or 0)>=1.2 or b["wins"]==b["trades"]>0,
                relative=b["net"]>h["net"] or b["drawdown"]<=h["drawdown"]*2/3)


def main():
    DOC.mkdir(exist_ok=True)
    data = load()
    rows = ranking(data)
    table("validation.csv",rows)
    selected = rows[0]
    rule = next(r for r in candidates() if r.name == selected["rule"])
    print("Qualified",sum(x["tier"]==0 for x in rows),selected,flush=True)
    test = period(data,rule,CUT,"test")
    result = dict(source_hash={a:digest(v[0]) for a,v in data.items()},
                  rule=asdict(rule), selected=selected, count=len(rows),
                  qualified=sum(x["tier"]==0 for x in rows), checks=checks(selected,test),
                  test=test, full=period(data,rule,START,"full"))
    (DOC/"results.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")
    print(result["checks"],test["base"],result["full"]["base"])
    for k,v in test.items():
        if isinstance(v,dict):
            print(k,v["net"],v["drawdown"],v["trades"],v["win_rate"])


if __name__ == "__main__":
    main()
