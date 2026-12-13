"""Daily UTC prices. Abort on incomplete, unordered or malformed histories."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from math import isfinite
from typing import NamedTuple
from urllib.parse import urlencode, unquote_plus
from urllib.request import urlopen, Request, build_opener, HTTPRedirectHandler
import json
import os
import time

DAY = 86400000
ASSETS = ("BTC", "ETH")
START = date(2021, 12, 1)
END = date(2026, 12, 1)
WARM = 210


class Bar(NamedTuple):
    day: date
    o: float
    h: float
    l: float
    c: float


def millis(day):
    return (day - date(1970, 1, 1)).days * DAY


def utc_today():
    return datetime.now(timezone.utc).date()


def validate(bars, start, end):
    if len(bars) != (end - start).days or end > utc_today() or not bars:
        raise ValueError("Need a complete range of closed days")
    for i, b in enumerate(bars):
        if b.day != start + timedelta(days=i):
            raise ValueError(f"Duplicate, gap or out of order at {b.day}")
        if not (all(isfinite(v) for v in b[1:]) and
                0 < b.l <= min(b.o, b.c) <= max(b.o, b.c) <= b.h):
            raise ValueError(f"Bad OHLC at {b.day}")
    return bars


def digest(bars):
    data = json.dumps(bars, default=str, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()


def bar(ts, values):
    if ts % DAY:
        raise ValueError("Expected UTC midnight")
    return Bar(date(1970, 1, 1) + timedelta(days=ts // DAY), *map(float, values))


def binance(asset, start, end):
    result = []
    for t in range(millis(start), millis(end), DAY * 1000):
        params = dict(symbol=asset+"USDT", interval="1d", startTime=t,
                      endTime=min(millis(end), t+1000*DAY)-1, limit=1000)
        with urlopen("https://api.binance.com/api/v3/klines?" + urlencode(params),
                     timeout=40) as response:
            rows = json.load(response)
        for row in rows:
            if row[6] != row[0]+DAY-1:
                raise ValueError("Unexpected candle duration")
            result.append(bar(row[0], row[1:5]))
    return validate(result, start, end)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def signed_request(params):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    path = "/trade/api/v2/candles?" + urlencode(params)
    epoch = str(time.time_ns() // 1_000_000)
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(os.environ["CS_SECRET"]))
    sig = key.sign(("GET" + unquote_plus(path) + epoch).encode()).hex()
    return Request("https://coinswitch.co" + path, headers={
        "X-AUTH-APIKEY": os.environ["CS_KEY"], "X-AUTH-EPOCH": epoch,
        "X-AUTH-SIGNATURE": sig, "Content-Type": "application/json"})


def coinswitch(asset, start, end):
    """Authenticated GET only. No account access or orders."""
    result = []
    symbol = asset + "/USDT"
    for t in range(millis(start), millis(end), DAY*90):
        stop = min(t + 90*DAY, millis(end))
        req = signed_request(dict(exchange="c2c1", symbol=symbol, interval=1440,
                                  start_time=t, end_time=stop-1))
        with build_opener(NoRedirect()).open(req, timeout=30) as response:
            rows = json.load(response)["data"]
        for row in rows:
            ts = int(row["start_time"])
            if (row["symbol"] != symbol or int(row["interval"]) != 1440 or
                    not t <= ts < stop or int(row["close_time"])-ts not in (DAY, DAY-1)):
                raise ValueError("Unexpected CoinSwitch bar")
            result.append(bar(ts, [row[k] for k in "ohlc"]))
    return validate(sorted(result), start, end)
