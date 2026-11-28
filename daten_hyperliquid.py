"""Holt Funding-Historie (stuendlich) und Tageskerzen von Hyperliquid -> daten/hyperliquid/. Handelt nichts, sendet nichts."""
import json, os, time, urllib.request
import pandas as pd
URL = "https://api.hyperliquid.xyz/info"
COINS = ["BTC", "ETH", "SOL", "XRP", "DOGE", "HYPE", "AVAX", "LINK", "BNB", "SUI"]
START = int(pd.Timestamp("2023-05-01", tz="UTC").timestamp() * 1000)
os.makedirs("daten/hyperliquid", exist_ok=True)


def post(body):
    for versuch in range(5):
        try:
            req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=30).read())
        except Exception as e:
            time.sleep(2 + 3 * versuch)
    raise RuntimeError(f"keine Antwort fuer {body}")


for c in COINS:
    rows, t = [], START
    while True:
        r = post({"type": "fundingHistory", "coin": c, "startTime": t})
        if not r:
            break
        rows += r
        neu = max(int(x["time"]) for x in r)
        if neu <= t or len(r) < 2:
            break
        t = neu + 1
        time.sleep(0.3)
    f = pd.DataFrame(rows)
    if len(f):
        f["time"] = pd.to_datetime(f["time"].astype("int64"), unit="ms", utc=True)
        f = f.drop_duplicates("time").sort_values("time")[["time", "fundingRate", "premium"]]
        f.to_csv(f"daten/hyperliquid/{c}_funding.csv", index=False)
    k = post({"type": "candleSnapshot", "req": {"coin": c, "interval": "1d", "startTime": START,
                                                 "endTime": int(time.time() * 1000)}})
    d = pd.DataFrame(k)
    if len(d):
        d = pd.DataFrame({"time": pd.to_datetime(d["t"].astype("int64"), unit="ms", utc=True),
                          "open": d["o"].astype(float), "high": d["h"].astype(float), "low": d["l"].astype(float),
                          "close": d["c"].astype(float), "volume": d["v"].astype(float)})
        d.to_csv(f"daten/hyperliquid/{c}_d1.csv", index=False)
    print(c, "Funding", len(f), "Tageskerzen", len(d))
