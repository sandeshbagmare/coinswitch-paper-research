"""Reconcile hourly public archives to daily REST history before use."""
import io
import csv
import json
import time
import zipfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import date,timedelta
from urllib.request import urlopen
from market import START,END,WARM,DAY,Bar,binance,millis,validate,digest

EXTRA = ("SOL","XRP","DOGE","ADA")
HOUR = DAY//24


def fetch(pair):
    symbol, month = pair
    path = Path(".cache") / f"{symbol}-{month}.zip"
    url = ("https://data.binance.vision/data/spot/monthly/klines/"
           f"{symbol}USDT/1h/{symbol}USDT-1h-{month}.zip")
    for attempt in range(3):
        try:
            if not path.exists():
                with urlopen(url, timeout=25) as f:
                    raw = f.read()
            else:
                raw = path.read_bytes()
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                content = z.read(z.namelist()[0]).decode()
            if not path.exists():
                path.write_bytes(raw)
            return list(csv.reader(content.splitlines()))
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def history(asset):
    folder = Path(".cache")
    folder.mkdir(exist_ok=True)
    file = folder/(asset+".json")
    start = START-timedelta(days=WARM)
    if not file.exists():
        file.write_text(json.dumps(binance(asset,start,END),default=str))
    daily = validate([Bar(date.fromisoformat(d),*v) for d,*v in json.loads(file.read_text())],
                     start, END)[WARM:]
    months = sorted({str(b.day)[:7] for b in daily})
    bars = []
    with ThreadPoolExecutor(3) as pool:
        for chunk in pool.map(fetch,[(asset,m) for m in months]):
            for row in chunk:
                t = int(row[0])
                if t >= 10**15:
                    t //= 1000
                if t == 1679666400000 and len(bars) and bars[-1].day==t-2*HOUR:
                    bars.append(Bar(t-HOUR,*([bars[-1].c]*4)))  # missing 13:00 UTC, no fills
                if t != millis(START)+len(bars)*HOUR:
                    raise ValueError(f"Gap in {asset} at {t}")
                bars.append(Bar(t,*map(float,row[1:5])))
    if len(bars) != 24*len(daily):
        raise ValueError("Wrong hour count")
    for i,b in enumerate(daily):
        day = bars[i*24:i*24+24]
        if (day[0].o,max(x.h for x in day),min(x.l for x in day),day[-1].c)!=b[1:]:
            raise ValueError(f"Daily mismatch {asset} {b.day} {b} {day[0]} {day[-1]}")
    return bars


if __name__=="__main__":
    for symbol in ("BTC","ETH"):
        data=history(symbol)
        print(symbol,len(data),digest(data),flush=True)
