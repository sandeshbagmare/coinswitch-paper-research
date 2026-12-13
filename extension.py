"""Exploratory result and fixed transfer test."""
from dataclasses import asdict
from bounce import Settings, replay, history, ASSETS, EXTRA, START, CUT, table, DOC, digest, json
from datetime import timedelta

FIXED=Settings(.08,.02,24)


def compare(assets, tag):
    market={a:history(a) for a in assets}
    result=dict(assets=assets, settings=asdict(FIXED),
                hashes={a:digest(v) for a,v in market.items()})
    for label,since in (("full",1),("last",(CUT-START).days)):
        stats,curve,logs,_=replay(market,FIXED,since)
        table(f"{tag}-{label}-trades.csv",logs)
        rows=[dict(day=str(START+timedelta(days=since+i//24)),strategy=value)
              for i,value in enumerate(curve) if i%24==23]
        table(f"{tag}-{label}-equity.csv",rows)
        info={"base":stats}
        for key,kw in [("double",dict(cost=.003)),("late",dict(lag=2)),
                       ("deeper",dict(margin=.005)),("combined",dict(cost=.003,lag=2,margin=.005))]:
            info[key]=replay(market,FIXED,since,**kw)[0]
        info["per_asset"]={a:replay({a:market[a]},FIXED,since)[0] for a in assets}
        info["hold"]=sum(v[-1].c/v[24*since].o*.9985/1.0015 for v in market.values())/len(assets)-1
        result[label]=info
        print(tag,label,stats,flush=True)
        print([(k,round(info[k]["net"],4)) for k in ("double","late","deeper","combined")],flush=True)
    (DOC/(tag+".json")).write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")


if __name__=="__main__":
    compare(ASSETS,"bounce")
    compare(EXTRA,"transfer")
