"""Strategie-Werkzeugkasten: Long- und Short-Einstiege fuer kurze Knock-out-Trades auf Top-Aktien und Krypto.
(Erweitert: zusaetzlich Ueberhitzung-Short und Ausbruch Long/Short, siehe RULES.)

Regeln (vorab festgelegt, identisch zum Index-Test, nicht optimiert):
  IBS : Kauf zum Schluss, wenn IBS < 0,2 und Schluss > SMA200;
        raus zum Schluss, wenn Schluss > Hoch des Vortags, spaetestens nach 10 Tagen.
  RSI2: Kauf zum Schluss, wenn RSI(2) < 10 und Schluss > SMA200;
        raus zum Schluss, wenn Schluss > SMA5, spaetestens nach 10 Tagen.

Bewertung:
  1) Timing-Vorteil ohne Hebel (% vom Basiswert) gegen Zufall mit gleichen Haltedauern,
     gesamt und nur ab 2020; alle Aktien zusammen und einzeln.
  2) Knock-out-Simulation Hebel 5 und 10: KO-Schwelle = Einstieg * (1 - 1/Hebel);
     wird sie waehrend des Trades beruehrt -> Totalverlust des Einsatzes.
     Finanzierung 7 % p.a. vom Basiswert, Spread 1 % (Aktien) bzw. 2 % (Krypto) des Einsatzes.
Daten: Yahoo Finance (Fallback Stooq) fuer Aktien, Binance fuer Krypto.

Achtung: Die Liste sind die HEUTE groessten Aktien (Ueberlebenden-Effekt). Der Zufallsvergleich
auf denselben Aktien gleicht das fuer die Frage "hilft das Timing?" weitgehend aus.
"""
import io
import json
import os
import sys
import time
import urllib.request
import zipfile

import numpy as np
import pandas as pd

STOCKS = ["NVDA", "MSFT", "AAPL", "GOOGL", "AMZN", "META", "AVGO", "TSLA", "BRK-B", "JPM"]
CRYPTO = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
START_STOCK, START_CRYPTO, END = "2012-01-01", "2018-01-01", "2025-12-31"
SPLIT = pd.Timestamp("2020-01-01")
N_RANDOM = 1000
MAX_DAYS = 10
COST_NOTIONAL = {"stock": 0.0005, "crypto": 0.0005}  # Spread pro Trade ohne Hebel
FIN_PA = 0.07  # Haltekosten je Kalendernacht, Long und Short gleich (vorsichtig)
KO_SPREAD = {"stock": 0.01, "crypto": 0.02}
LEVERAGES = [5, 10]


# ---------------------------------------------------------------- Daten
def load_yahoo(t):
    import yfinance as yf
    for k in range(3):
        try:
            d = yf.download(t, start=START_STOCK, end=END, auto_adjust=True, progress=False, threads=False)
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            d = d.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
            if len(d) > 500:
                d.index = pd.to_datetime(d.index).tz_localize(None)
                return d
        except Exception as e:
            print("Yahoo-Fehler", t, e, flush=True)
        time.sleep(3 + 5 * k)
    raise RuntimeError("Yahoo leer")


def load_stooq(t):
    url = f"https://stooq.com/q/d/l/?s={t.lower().replace('-', '.')}.us&i=d"
    raw = urllib.request.urlopen(url, timeout=60).read()
    d = pd.read_csv(io.BytesIO(raw))
    d.columns = [c.lower() for c in d.columns]
    d["date"] = pd.to_datetime(d["date"])
    d = d.set_index("date")[["open", "high", "low", "close"]].dropna()
    d = d[(d.index >= START_STOCK) & (d.index <= END)]
    if len(d) < 500:
        raise RuntimeError("Stooq leer")
    return d


def load_stock(t):
    try:
        return load_yahoo(t), "Yahoo"
    except Exception as e:
        print("Yahoo fehlgeschlagen, versuche Stooq:", t, e, flush=True)
        return load_stooq(t), "Stooq"


def load_binance(sym):
    parts = []
    for p in pd.period_range(START_CRYPTO[:7], END[:7], freq="M"):
        url = f"https://data.binance.vision/data/spot/monthly/klines/{sym}/1d/{sym}-1d-{p.year}-{p.month:02d}.zip"
        for _ in range(3):
            try:
                raw = urllib.request.urlopen(url, timeout=60).read()
                z = zipfile.ZipFile(io.BytesIO(raw))
                d = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), header=None)
                d = d.iloc[:, :5].apply(pd.to_numeric, errors="coerce").dropna()
                d.columns = ["ts", "open", "high", "low", "close"]
                t = d["ts"].astype("int64")
                t = np.where(t > 1e14, t // 1000, t)
                d.index = pd.to_datetime(t, unit="ms").normalize()
                parts.append(d[["open", "high", "low", "close"]])
                break
            except Exception as e:  # noqa
                print("Binance-Fehler", url, e, flush=True)
    d = pd.concat(parts)
    return d[~d.index.duplicated()].sort_index()


# ---------------------------------------------------------------- Regeln
def rsi(c, n):
    dlt = np.diff(c, prepend=c[0])
    up = pd.Series(np.where(dlt > 0, dlt, 0.0)).ewm(alpha=1 / n, adjust=False).mean().values
    dn = pd.Series(np.where(dlt < 0, -dlt, 0.0)).ewm(alpha=1 / n, adjust=False).mean().values
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = up / dn
    return np.where(dn == 0, 100.0, 100 - 100 / (1 + rs))


RULES = [
    # (Kuerzel, Name, Richtung)
    ("IBS_L", "Rücksetzer Long (IBS)", 1),
    ("RSI2_L", "Rücksetzer Long (RSI2)", 1),
    ("IBS_S", "Überhitzung Short (IBS)", -1),
    ("RSI2_S", "Überhitzung Short (RSI2)", -1),
    ("BO_L", "Ausbruch Long (20-Tage-Hoch)", 1),
    ("BO_S", "Ausbruch Short (20-Tage-Tief)", -1),
]


def trades(D, rule):
    """Liste (i, j): Einstieg und Ausstieg jeweils zum Tagesschluss.
    Ruecksetzer/Ueberhitzung: Ausstieg bei Gegenbewegung, spaetestens nach 10 Tagen.
    Ausbruch: Ausstieg bei 10-Tage-Gegenextrem, spaetestens nach 20 Tagen."""
    h, l, c = D["high"].values, D["low"].values, D["close"].values
    N = len(c)
    sma200 = pd.Series(c).rolling(200).mean().values
    sma5 = pd.Series(c).rolling(5).mean().values
    r2 = rsi(c, 2)
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    hh20 = pd.Series(h).rolling(20).max().shift(1).values  # Hoch der 20 Tage davor
    ll20 = pd.Series(l).rolling(20).min().shift(1).values
    ll10 = pd.Series(l).rolling(10).min().shift(1).values
    hh10 = pd.Series(h).rolling(10).max().shift(1).values
    out, i = [], 200
    while i < N - 1:
        up, dn = c[i] > sma200[i], c[i] < sma200[i]
        sig = {"IBS_L": ibs[i] < 0.2 and up, "RSI2_L": r2[i] < 10 and up,
               "IBS_S": ibs[i] > 0.8 and dn, "RSI2_S": r2[i] > 90 and dn,
               "BO_L": c[i] > hh20[i] and up, "BO_S": c[i] < ll20[i] and dn}[rule]
        if not sig:
            i += 1
            continue
        maxd = 20 if rule.startswith("BO") else MAX_DAYS
        j = i + 1
        while j < N - 1:
            ex = {"IBS_L": c[j] > h[j - 1], "RSI2_L": c[j] > sma5[j],
                  "IBS_S": c[j] < l[j - 1], "RSI2_S": c[j] < sma5[j],
                  "BO_L": c[j] < ll10[j], "BO_S": c[j] > hh10[j]}[rule]
            if ex or j - i >= maxd:
                break
            j += 1
        out.append((i, j))
        i = j + 1
    return out


def ret_notional(D, i, j, kind, d):
    c = D["close"].values
    nights = (D.index[j] - D.index[i]).days
    return d * (c[j] / c[i] - 1) - COST_NOTIONAL[kind] - FIN_PA / 365 * nights


def ret_ko(D, i, j, kind, lev, d):
    c, h, l = D["close"].values, D["high"].values, D["low"].values
    if d == 1:
        hit = (l[i + 1:j + 1] <= c[i] * (1 - 1 / lev)).any()
    else:
        hit = (h[i + 1:j + 1] >= c[i] * (1 + 1 / lev)).any()
    if hit:
        return -1.0, True
    nights = (D.index[j] - D.index[i]).days
    r = lev * (d * (c[j] / c[i] - 1) - FIN_PA / 365 * nights) - KO_SPREAD[kind]
    return max(r, -1.0), False


def random_totals(D, T, kind, lo, rng, d):
    """Summe zufaelliger Trades (gleiche Haltedauern, Einstieg ab Index lo) fuer N_RANDOM Laeufe."""
    c = D["close"].values
    N = len(c)
    held = np.array([j - i for i, j in T])
    out = np.zeros(N_RANDOM)
    if len(held) == 0:
        return out
    idx_days = D.index.values.astype("datetime64[D]").astype(np.int64)
    for k in range(N_RANDOM):
        starts = rng.integers(lo, N - held)
        ends = starts + held
        nights = idx_days[ends] - idx_days[starts]
        out[k] = (d * (c[ends] / c[starts] - 1) - COST_NOTIONAL[kind] - FIN_PA / 365 * nights).sum()
    return out


def analyse(name, D, kind, rule, rng, d):
    T = trades(D, rule)
    if not T:
        return None
    ent = D.index[[i for i, _ in T]]
    r = np.array([ret_notional(D, i, j, kind, d) for i, j in T])
    lo_all = 200
    lo_split = max(200, int(np.searchsorted(D.index.values, np.datetime64(SPLIT))))
    T2 = [t for t, e in zip(T, ent) if e >= SPLIT]
    res = dict(name=name, kind=kind, rule=rule, n=len(T), r=r, ent=ent,
               rand_all=random_totals(D, T, kind, lo_all, rng, d),
               rand_split=random_totals(D, T2, kind, lo_split, rng, d),
               n_split=len(T2), r_split=r[ent >= SPLIT])
    for lev in LEVERAGES:
        ko = [ret_ko(D, i, j, kind, lev, d) for i, j in T]
        res[f"ko{lev}"] = np.array([x for x, _ in ko])
        res[f"kocnt{lev}"] = int(sum(1 for _, k in ko if k))
    return res


def pf(r):
    w, lo = r[r > 0].sum(), -r[r < 0].sum()
    return w / lo if lo > 0 else 99.0


def pct_better(rand, real):
    return float((rand >= real).mean() * 100)


def summary_block(title, items):
    r = np.concatenate([x["r"] for x in items])
    rs = np.concatenate([x["r_split"] for x in items])
    ra = sum(x["rand_all"] for x in items)
    rsp = sum(x["rand_split"] for x in items)
    lines = [f"*{title}*",
             f"Trades {len(r)} · Treffer {(r > 0).mean() * 100:.0f} % · PF {pf(r):.2f} · Ø {r.mean() * 100:+.2f} % je Trade",
             f"Gesamt: Zufall besser in {pct_better(ra, r.sum()):.0f} %",
             f"👉 Ab 2020 ({len(rs)} Trades): Ø {rs.mean() * 100 if len(rs) else 0:+.2f} % je Trade · "
             f"Zufall Ø {rsp.mean() / max(len(rs), 1) * 100:+.2f} % · Zufall besser in {pct_better(rsp, rs.sum()):.0f} %"]
    for lev in LEVERAGES:
        k = np.concatenate([x[f"ko{lev}"] for x in items])
        kc = sum(x[f"kocnt{lev}"] for x in items)
        lines.append(f"Knock-out Hebel {lev}: Ø {k.mean() * 100:+.1f} % vom Einsatz je Trade · Treffer {(k > 0).mean() * 100:.0f} % · "
                     f"ausgeknockt {kc}× ({kc / len(k) * 100:.1f} %)")
    return "\n".join(lines)


def per_name_line(items):
    """Eine Zeile: je Markt 'Zufall besser ab 2020' in %."""
    parts = [f"{x['name']} {pct_better(x['rand_split'], x['r_split'].sum()):.0f}" for x in items]
    return "Zufall besser ab 2020 je Markt (%): " + " · ".join(parts)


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


def synthetic(n, start, vol, seed, weekdays=True):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2012-01-02", periods=n) if weekdays else pd.date_range("2018-01-01", periods=n)
    c = start * np.exp(np.cumsum(rng.normal(0.0004, vol, n)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, vol / 4, n))
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, vol / 2, n))),
                         "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, vol / 2, n))), "close": c}, index=idx)


def main():
    global N_RANDOM
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    if test:
        N_RANDOM = 100
    rng = np.random.default_rng(11)
    data, errors, src = {}, [], {}
    for k, t in enumerate(STOCKS):
        try:
            if test:
                data[t], src[t] = (synthetic(3500, 100, 0.02, k), "Test")
            else:
                data[t], src[t] = load_stock(t)
                time.sleep(1)
            print(t, len(data[t]), src[t], flush=True)
        except Exception as e:
            errors.append(f"{t}: {e}")
    for name, sym in CRYPTO.items():
        try:
            data[name] = synthetic(2900, 10000, 0.04, len(name), False) if test else load_binance(sym)
            print(name, len(data[name]), flush=True)
        except Exception as e:
            errors.append(f"{name}: {e}")
    out = ["🎯 *Strategie-Werkzeugkasten: Long & Short auf Top-Aktien + Krypto* (Tageskerzen)"]
    for rule, rname, d in RULES:
        st = [a for a in (analyse(t, data[t], "stock", rule, rng, d) for t in STOCKS if t in data) if a]
        cr = [a for a in (analyse(n, data[n], "crypto", rule, rng, d) for n in CRYPTO if n in data) if a]
        if st:
            out.append(summary_block(f"{rname} – {len(st)} Top-Aktien", st) + "\n" + per_name_line(st))
        if cr:
            out.append(summary_block(f"{rname} – BTC + ETH", cr) + "\n" + per_name_line(cr))
    if errors:
        out.append("⚠️ Fehler: " + "; ".join(errors))
    out.append("12 Tests (6 Regeln × Aktien/Krypto): Ein Treffer unter 5 % kann auch Zufall sein. Ø je Trade = ohne Hebel nach Kosten. Zufall besser in X % = zufällige Einstiege mit gleicher Haltedauer "
               "waren so oft mindestens gleich gut (unter 5 % = echter Hinweis). Knock-out: Schwelle 20 % (Hebel 5) bzw. "
               "10 % (Hebel 10) gegen die Position, berührt = Totalverlust.")
    text = "\n\n".join(out)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
