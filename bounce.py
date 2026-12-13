"""Rest a buy limit each day. No exit target until the following hour."""
from datetime import datetime, timezone
from math import sqrt
from dataclasses import dataclass
from hourly import HOUR,history,EXTRA
from market import START,END,DAY,ASSETS,millis,digest
from engine import CAPITAL,COST
from study import CUT,table,DOC
import json

MISSING = 1679662800000


@dataclass(frozen=True)
class Settings:
    drop: float
    take: float
    hours: int


def stamp(ms):
    return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat(timespec="minutes")


def replay(market, cfg, since, cost=COST, margin=.001, lag=1, finish=True, capital=CAPITAL):
    n = len(next(iter(market.values())))
    start = 24*since
    if not (0 < start < n and 0<=cost<1 and 0 < capital < float("inf")):
        raise ValueError("Invalid window, cost or balance")
    initial = capital/len(market)
    curve = [0.]*(n-start)
    logs, positions = [],{}
    for asset,bars in market.items():
        if len(bars)!=n:
            raise ValueError("Unaligned series")
        cash, qty = initial,0.
        for i in range(start,n):
            b = bars[i]
            if i%24 == 0:
                bid = bars[i-1].c*(1-cfg.drop)
                active = not qty
            reason = None
            if b.day!=MISSING:
                if qty:
                    if i-entered>=cfg.hours:
                        price,reason=b.o,"timeout"
                    elif i-entered>=lag and b.h>=target*(1+margin):
                        price,reason=target,"target"
                elif active and b.l<=bid*(1-margin):
                    stake=cash*.5
                    qty=stake/(bid*(1+cost))
                    cash-=stake
                    entered,entry,target=i,bid,bid*(1+cfg.take)
                    active=False
            if qty and not reason and finish and i==n-1:
                price,reason=b.c,"forced"
            if reason:
                proceeds=price*qty*(1-cost)
                logs.append(dict(asset=asset,opened=stamp(bars[entered].day),
                                 closed=stamp(b.day),entry=entry,exit=price,quantity=qty,
                                 costs=qty*(entry+price)*cost,pnl=proceeds-stake,reason=reason))
                cash+=proceeds
                qty=0.
            curve[i-start]+=cash+qty*b.c
        positions[asset]=dict(cash=cash,quantity=qty,entry=entry if qty else None,
                              target=target if qty else None,
                              expiry=stamp(bars[entered].day+cfg.hours*HOUR) if qty else None,
                              bid=None if qty else bars[-1].c*(1-cfg.drop))
    logs.sort(key=lambda x:(x["closed"],x["asset"]))
    peak,dd=capital,0
    for x in curve:
        peak=max(peak,x)
        dd=max(dd,1-x/peak)
    gains=[t["pnl"] for t in logs if t["pnl"]>0]
    losses=[t["pnl"] for t in logs if t["pnl"]<=0]
    count=len(logs)
    p=len(gains)/count if count else 0
    z=1.96
    interval=[(p+z*z/(2*count)+sign*z*sqrt(p*(1-p)/count+z*z/(4*count**2)))/
              (1+z*z/count) for sign in (-1,1)] if count else None
    stats=dict(net=curve[-1]/capital-1,drawdown=dd,trades=count,wins=len(gains),
               win_rate=p,interval=interval,profit_factor=sum(gains)/-sum(losses) if sum(losses) else None,
               avg_win=sum(gains)/max(len(gains),1),avg_loss=sum(losses)/max(len(losses),1),
               worst_loss=min(losses,default=0),forced=sum(t["reason"]=="forced" for t in logs),
               costs=sum(t["costs"] for t in logs))
    return stats,curve,logs,positions


def scan(market):
    rows=[]
    for drop in (.04,.05,.06,.07,.08,.1,.12):
        for take in (.015,.02,.025,.03,.04):
            for hours in (12,24,48,72):
                cfg=Settings(drop,take,hours)
                row=dict(drop=drop,take=take,hours=hours)
                for tag,since in (("all",1),("last",(CUT-START).days)):
                    s=replay(market,cfg,since)[0]
                    row.update({tag+"_"+k:s[k] for k in ("net","drawdown","trades","win_rate")})
                rows.append(row)
    return rows


if __name__=="__main__":
    rows=scan({a:history(a) for a in ASSETS})
    table("exploration.csv",rows)
    for r in sorted(rows,key=lambda r:r["all_net"],reverse=True):
        if min(r["last_net"],r["all_net"])>0 and min(r["all_win_rate"],r["last_win_rate"])>=.7 and r["last_trades"]>=12:
            print(*[round(v,4) for v in r.values()])
