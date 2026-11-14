"""Short-Test: gespiegelte IBS-Regel auf dem S&P 500 (2016-2025), im Vergleich zur Long-Regel.

Long (Referenz): IBS < 0,2 und Schluss > SMA200; raus bei Schluss > Vortageshoch, max. 10 Tage; staerkster Aufwaertstrend zuerst.
Short S1: IBS > 0,8 und Schluss < SMA200; raus bei Schluss < Vortagestief, max. 10 Tage; staerkster Abwaertstrend zuerst.
Short S2: wie S1, aber ohne Trendfilter (jede Aktie mit Schluss nahe Tageshoch).
Short S3: wie S1, aber nur wenn auch der Gesamtmarkt (SPY) unter seiner SMA200 liegt (Baerenmarkt-Filter).
Je Variante: max. 3 neu/Tag, 5 offen. Knock-out ueber Tageshochs (Short) bzw. -tiefs (Long).
Kosten: Spread 0,05 % x2, Haltekosten Long 7 % p.a., Short 5 % p.a., Gebuehr 2 EUR je Trade, Einsatz 500 EUR.
Pruefung: Zufallsauswahl aus denselben Tagessignalen (200 Laeufe), Jahre einzeln, 2016-20 vs. 2021-25.
"""
import csv
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

START, END = "2015-01-01T00:00:00Z", "2025-12-31T23:59:59Z"
P1_END = pd.Timestamp("2021-01-01")
SPREAD_U, FEE, MAXH, STAKE = 0.0005, 2.0, 10, 500.0
FIN = {1: 0.07, -1: 0.05}
MAX_NEW, MAX_OPEN, N_RANDOM = 3, 5, 200
SP500_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


def sp500():
    txt = urllib.request.urlopen(urllib.request.Request(SP500_CSV, headers={"User-Agent": "Mozilla/5.0"}),
                                 timeout=30).read().decode()
    return sorted({r["Symbol"].strip() for r in csv.DictReader(io.StringIO(txt)) if r.get("Symbol")})


class RateLimit:
    def __init__(self, per_min=180):
        self.per_min, self.lock, self.ts = per_min, threading.Lock(), deque()

    def wait(self):
        while True:
            with self.lock:
                now = time.time()
                while self.ts and now - self.ts[0] > 60:
                    self.ts.popleft()
                if len(self.ts) < self.per_min:
                    self.ts.append(now)
                    return
                pause = 60 - (now - self.ts[0]) + 0.05
            time.sleep(max(0.05, pause))


RL = RateLimit()


def fetch(sym):
    key, sec = os.environ["ALPACA_KEY"], os.environ["ALPACA_SECRET"]
    rows, tok = [], None
    while True:
        q = dict(timeframe="1Day", start=START, end=END, limit=10000, adjustment="all", feed="sip")
        if tok:
            q["page_token"] = tok
        url = f"https://data.alpaca.markets/v2/stocks/{urllib.parse.quote(sym)}/bars?" + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec})
        js = None
        for attempt in range(6):
            RL.wait()
            try:
                js = json.loads(urllib.request.urlopen(req, timeout=60).read())
                break
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise RuntimeError(f"Alpaca-Schlüssel abgelehnt ({e.code})")
                if e.code in (400, 404, 422):
                    return None
                time.sleep(5 * (attempt + 1))
            except Exception:
                time.sleep(5 * (attempt + 1))
        if js is None:
            break
        rows += [(b["t"][:10], b["h"], b["l"], b["c"]) for b in js.get("bars") or []]
        tok = js.get("next_page_token")
        if not tok:
            break
    if len(rows) < 260:
        return None
    D = pd.DataFrame(rows, columns=["d", "h", "l", "c"]).drop_duplicates("d").set_index("d")
    D.index = pd.to_datetime(D.index)
    return D


def gen(sym, D, side, trend_filter):
    """side=1 Long, -1 Short. trend_filter: True = Long nur ueber / Short nur unter SMA200."""
    h, l, c = D["h"].values, D["l"].values, D["c"].values
    days = D.index.values.astype("datetime64[D]").astype(np.int64)
    sma = pd.Series(c).rolling(200).mean().values
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    out, i, N = [], 200, len(c)
    while i < N - 1:
        if side == 1:
            ok = ibs[i] < 0.2 and (c[i] > sma[i] or not trend_filter)
        else:
            ok = ibs[i] > 0.8 and (c[i] < sma[i] or not trend_filter)
        if not ok:
            i += 1
            continue
        j = i + 1
        while j < N - 1:
            done = (c[j] > h[j - 1]) if side == 1 else (c[j] < l[j - 1])
            if done or j - i >= MAXH:
                break
            j += 1
        done = (c[j] > h[j - 1]) if side == 1 else (c[j] < l[j - 1])
        if not (done or j - i >= MAXH):
            break
        r = side * (c[j] / c[i] - 1)
        adv = (1 - l[i + 1:j + 1].min() / c[i]) if side == 1 else (h[i + 1:j + 1].max() / c[i] - 1)
        strength = side * (c[i] / sma[i] - 1)       # Long: Abstand ueber SMA, Short: Abstand unter SMA
        out.append((sym, int(days[i]), int(days[j]), float(strength), float(r), int(days[j] - days[i]), float(adv)))
        i = j + 1
    return out


def pick(T, rng=None):
    T = T.sort_values(["e", "trend"], ascending=[True, False]).reset_index(drop=True)
    e, x = T["e"].values, T["x"].values
    starts = np.r_[0, np.flatnonzero(np.diff(e)) + 1, len(T)]
    open_x, taken = [], []
    for s, f in zip(starts[:-1], starts[1:]):
        d = e[s]
        open_x = [v for v in open_x if v > d]
        free = min(MAX_NEW, MAX_OPEN - len(open_x))
        if free <= 0:
            continue
        idx = np.arange(s, f)
        sel = idx[:free] if rng is None else rng.permutation(idx)[:free]
        taken.extend(sel)
        open_x.extend(x[sel])
    return T, np.array(taken, dtype=int)


def lev(r, n, adv, L, fin):
    return np.where(adv >= 1.0 / L, -1.0, np.maximum(-1.0, L * (r - 2 * SPREAD_U - fin / 365 * n)))


def max_dd(v):
    cum = np.cumsum(v)
    return float((np.maximum.accumulate(np.r_[0, cum])[1:] - cum).max()) if len(v) else 0.0


def evaluate(name, T, side, rng):
    if T.empty:
        return f"*{name}*: keine Signale", None
    fin = FIN[side]
    T, sel = pick(T)
    C = T.iloc[sel].sort_values("x")
    u_all = T["r"].values - 2 * SPREAD_U - fin / 365 * T["n"].values
    u = C["r"].values - 2 * SPREAD_U - fin / 365 * C["n"].values
    p1d = int(np.datetime64(P1_END, "D").astype(np.int64))
    p1 = C["e"].values < p1d
    yrs = max(0.5, (C["e"].max() - C["e"].min()) / 365.25)
    tpy = len(C) / yrs
    rnd = np.array([u_all[pick(T, rng)[1]].mean() for _ in range(N_RANDOM)])
    better = (rnd >= u.mean()).mean() * 100
    year = pd.to_datetime(C["e"].values, unit="D").year
    ytxt = " · ".join(f"{y % 100:02d} {u[year == y].mean() * 100:+.2f}" for y in sorted(set(year)))
    lines = [f"*{name}* – {len(T)} Signale · {len(C)} Trades (~{tpy:.0f}/Jahr)",
             f"Ohne Hebel Ø {u.mean() * 100:+.2f} % (16–20 {u[p1].mean() * 100:+.2f} | 21–25 {u[~p1].mean() * 100:+.2f}) · "
             f"Treffer {(u > 0).mean() * 100:.0f} % · Zufallsauswahl besser {better:.0f} %",
             f"Jahre: {ytxt}"]
    for L in (5, 10):
        v = lev(C["r"].values, C["n"].values, C["adv"].values, L, fin)
        g = STAKE * v.sum() / yrs - FEE * tpy
        lines.append(f"{L}x: Ø {v.mean() * 100:+.1f} % · KO {(C['adv'].values >= 1 / L).mean() * 100:.1f} % · "
                     f"{g:+,.0f} €/Jahr · DD {STAKE * max_dd(v):,.0f} € (500 €/Trade)".replace(",", "."))
    return "\n".join(lines), u.mean()


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("(kein Telegram)")
        return
    chunks, cur = [], ""
    for block in text.split("\n\n"):
        if len(cur) + len(block) > 3500:
            chunks.append(cur)
            cur = ""
        cur += block + "\n\n"
    chunks.append(cur)
    for ch in chunks:
        for md in (True, False):
            body = {"chat_id": chat, "text": ch if md else ch.replace("*", "")}
            if md:
                body["parse_mode"] = "Markdown"
            req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
                                         data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            try:
                urllib.request.urlopen(req, timeout=30).read()
                break
            except Exception as e:
                print("Telegram-Fehler:", e)


def synthetic(seed, n=2700, drift=0.0003):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-02", periods=n)
    c = 50 * np.exp(np.cumsum(rng.normal(drift, 0.018, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"h": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.007, n))),
                         "l": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.007, n))), "c": c}, index=idx)


def main():
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    rng = np.random.default_rng(9)
    data = {}
    if test:
        global N_RANDOM
        N_RANDOM = 30
        data = {f"T{k}": synthetic(k, drift=0.0004 if k % 3 else -0.0004) for k in range(60)}
        data["SPY"] = synthetic(999)
    else:
        if not os.environ.get("ALPACA_KEY") or not os.environ.get("ALPACA_SECRET"):
            telegram("❌ Short-Test: Secrets ALPACA_KEY / ALPACA_SECRET fehlen.")
            sys.exit(1)
        tick = sp500() + ["SPY"]
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = {ex.submit(fetch, s): s for s in tick}
            for f in as_completed(futs):
                try:
                    D = f.result()
                except RuntimeError as e:
                    telegram(f"❌ Short-Test abgebrochen: {e}")
                    raise
                except Exception:
                    continue
                if D is not None:
                    data[futs[f]] = D
    spy = data.pop("SPY", None)
    bear = set()
    if spy is not None:
        s = spy["c"].rolling(200).mean()
        bear = set(spy.index[(spy["c"] < s).values].values.astype("datetime64[D]").astype(np.int64))
    cols = ["sym", "e", "x", "trend", "r", "n", "adv"]
    L = pd.DataFrame([t for s, D in data.items() for t in gen(s, D, 1, True)], columns=cols)
    S1 = pd.DataFrame([t for s, D in data.items() for t in gen(s, D, -1, True)], columns=cols)
    S2 = pd.DataFrame([t for s, D in data.items() for t in gen(s, D, -1, False)], columns=cols)
    S3 = S1[S1["e"].isin(bear)]
    out = [f"⚖️ *Long vs. Short – IBS-Regel gespiegelt* – {len(data)} S&P-500-Aktien, 2016–2025\n"
           f"Je max. 3 neu/Tag, 5 offen. Spread ×2, Gebühr 2 €. Markt (SPY) unter SMA200 an "
           f"{len(bear)} Tagen."]
    res = {}
    for name, T, side in (("Long (Referenz, wie Scanner)", L, 1), ("Short S1 – unter SMA200, Schluss nahe Hoch", S1, -1),
                          ("Short S2 – ohne Trendfilter", S2, -1), ("Short S3 – S1 nur bei Markt unter SMA200", S3, -1)):
        txt, m = evaluate(name, T, side, rng)
        out.append(txt)
        res[name] = m
    out.append("Lesehilfe: Zufallsauswahl besser < 10 % = die Rangliste bringt echten Vorteil. "
               "Ein Short lohnt sich nur, wenn Ø ohne Hebel in BEIDEN Zeiträumen deutlich über 0 liegt.")
    text = "\n\n".join(out)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
