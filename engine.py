"""Deterministic cash-only engine. One independent balance per instrument."""
from dataclasses import dataclass
from statistics import fmean, pstdev
from math import sqrt

CAPITAL = 10000
COST = 0.0015
FAMILIES = ("pullback", "reversal", "rebound", "breakout", "trend", "dip", "momentum")


@dataclass(frozen=True)
class Rule:
    family: str
    target: float = 0
    days: int = 0

    @property
    def name(self):
        return (f"{self.family}-{round(self.target*10000)}-{self.days}"
                if self.target else self.family)


def candidates():
    for family in FAMILIES:
        yield Rule(family)
        for target in (.015, .02, .03, .04):
            for days in (3, 6, 10):
                yield Rule(family, target, days)


def indicators(bars):
    """Per close, store (entry, exit, max holding days) by family."""
    out, close = [], []
    up = down = 0.
    for i, bar in enumerate(bars):
        c = bar.c
        if i:
            d = c - close[-1]
            up = (up + max(0, d))/2
            down = (down + max(0, -d))/2
        close.append(c)
        if i < 199:
            out.append({})
            continue
        rsi = 100*up/(up+down) if up+down else 50
        a, b, m, n, z = (fmean(close[-k:]) for k in (5, 20, 50, 100, 200))
        out.append({
            "pullback": (c > z and c <= .95*close[-4], c >= a or c < z, 7),
            "reversal": (c > n and rsi <= 10, rsi >= 70 or c < n, 5),
            "rebound": (m > z and c < b-2*pstdev(close[-20:]), c >= b or m <= z, 10),
            "breakout": (c > max(x.h for x in bars[i-55:i]),
                         c < min(x.l for x in bars[i-20:i]), 0),
            "trend": (b > 1.01*n, b < .99*n, 0),
            "dip": (c > z and c < close[-2], c >= a or c < z, 6),
            "momentum": (c > b and c > close[-11], c < b, 10),
            "hold": (True, False, 0),
        })
    return out


def simulate(data, start, end, rule, cost=COST, delay=0, finish=True,
             capital=CAPITAL, penetration=.001):
    if not (0 <= cost < 1 and 0 < capital < float("inf") and start < end):
        raise ValueError("Invalid simulation settings")
    initial = capital/len(data)
    logs, curves, positions = [], {}, {}
    for asset, (bars, signals) in data.items():
        begin = (start-bars[0].day).days
        stop = (end-bars[0].day).days
        if begin < 200 or stop > len(bars):
            raise ValueError("Insufficient history")
        cash, qty, due = initial, 0., None
        curves[asset] = []
        for i in range(begin, stop):
            bar = bars[i]
            buy, sell, age = signals[i-1][rule.family]
            if due is None:
                if not qty and buy:
                    due = i+delay
                elif qty:
                    timed = rule.days or age
                    if (not rule.target and sell) or (timed and i-entered >= timed):
                        due = i+delay
            reason = None
            if due == i:
                due = None
                if qty:
                    price, reason = bar.o, "open"
                else:
                    entered, entry = i, bar.o
                    stake = cash if rule.family == "hold" else cash*.5
                    qty = stake/(entry*(1+cost))
                    cash -= stake
            if qty and not reason:
                target = entry*(1+rule.target)
                if rule.target and bar.h >= target*(1+penetration):
                    price, reason = target, "target"
                elif finish and i == stop-1:
                    price, reason = bar.c, "forced"
            if reason:
                proceeds = qty*price*(1-cost)
                logs.append(dict(asset=asset, opened=str(bars[entered].day),
                                 closed=str(bar.day), entry=entry, exit=price,
                                 quantity=qty, costs=qty*(entry+price)*cost,
                                 pnl=proceeds-stake, reason=reason))
                cash += proceeds
                qty, due = 0., None
            curves[asset].append(cash+qty*bar.c)
        last = stop-1
        buy, sell, age = signals[last][rule.family]
        timed = rule.days or age
        close = qty and ((timed and stop-entered >= timed) or (not rule.target and sell))
        positions[asset] = dict(cash=cash, quantity=qty, entry=entry if qty else None,
                                next_open=("exit" if close else "hold") if qty else
                                ("enter" if buy else "cash"),
                                target=entry*(1+rule.target) if qty and rule.target else None)
    equity = list(map(sum, zip(*curves.values())))
    peak, dd = capital, 0
    for value in equity:
        peak = max(peak, value)
        dd = max(dd, 1-value/peak)
    logs.sort(key=lambda t: (t["closed"], t["asset"]))
    wins = [t["pnl"] for t in logs if t["pnl"] > 0]
    losses = [t["pnl"] for t in logs if t["pnl"] <= 0]
    n = len(logs)
    p = len(wins)/n if n else 0
    z = 1.96
    width = z*sqrt(p*(1-p)/n+z*z/(4*n*n)) if n else 0
    interval = [(p+z*z/(2*n)+s*width)/(1+z*z/n) for s in (-1, 1)] if n else None
    stats = dict(net=equity[-1]/capital-1, drawdown=dd, trades=n, wins=len(wins),
                 win_rate=p, interval=interval, profit_factor=sum(wins)/-sum(losses)
                 if sum(losses) else None, avg_win=fmean(wins) if wins else 0,
                 avg_loss=fmean(losses) if losses else 0,
                 worst_loss=min(losses, default=0), costs=sum(t["costs"] for t in logs),
                 forced=sum(t["reason"] == "forced" for t in logs),
                 assets={k:v[-1]/initial-1 for k,v in curves.items()})
    return stats, equity, logs, positions
