"""Backtest belegter Tagesregeln fuer Aktien-Indizes und Krypto.

Regeln (vorab festgelegt aus der Literatur, NICHT optimiert):
Indizes (NAS100, US500), Tageskerzen wie bei BlackBull (Tag endet 17:00 New York):
  IBS  : Kauf zum Schluss, wenn IBS < 0,2 und Schluss > SMA200.
         Ausstieg zum Schluss, wenn Schluss > Hoch des Vortags, spaetestens nach 10 Tagen.
  RSI2 : Kauf zum Schluss, wenn RSI(2) < 10 und Schluss > SMA200.
         Ausstieg zum Schluss, wenn Schluss > SMA5, spaetestens nach 10 Tagen.
  TOM  : Kauf zum Schluss des vorletzten Handelstags im Monat,
         Verkauf zum Schluss des 3. Handelstags im neuen Monat.
Krypto (BTC, ETH), Tageskerzen UTC:
  HT10 / HT20: Long fuer den naechsten Tag, wenn der Schluss auf einem neuen
         10- bzw. 20-Tage-Hoch ODER -Tief liegt, sonst flat (Quantpedia).
         Studie endet Feb. 2022 -> ab 2022 echter Test.

Kosten: Spread pro Trade, Finanzierung (Swap) pro Kalendernacht.
Vergleich: Zufall (gleiche Haltedauern, zufaellige Einstiege) und Kaufen & Halten.
Ergebnis in % vom Positionswert (ohne Hebel) und in EUR je 1.000 EUR Positionswert.

Aufruf: python aktien_krypto_backtest.py           (Daten laden, testen, Telegram)
        python aktien_krypto_backtest.py selbsttest (synthetische Daten)
"""
import glob
import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile

import numpy as np
import pandas as pd

N_RANDOM = 1000
POS_EUR = 1000.0

MARKETS = {
    "NAS100": dict(src="duka", sym="usatechidxusd", start="2013-01-01", spread=2.0, spread_rel=0.0, swap=0.05,
                   rules=["IBS", "RSI2", "TOM"]),
    "US500": dict(src="duka", sym="usa500idxusd", start="2013-01-01", spread=0.5, spread_rel=0.0, swap=0.05,
                  rules=["IBS", "RSI2", "TOM"]),
    "BTC": dict(src="binance", sym="BTCUSDT", start="2018-01-01", spread=0.0, spread_rel=0.0005, swap=0.154,
                rules=["HT10", "HT20"], split="2022-02-04"),
    "ETH": dict(src="binance", sym="ETHUSDT", start="2018-01-01", spread=0.0, spread_rel=0.0008, swap=0.154,
                rules=["HT10", "HT20"], split="2022-02-04"),
}
END = "2025-12-31"


# ---------------------------------------------------------------- Daten
def load_dukascopy(sym, start):
    out = os.path.join("data_d", sym)
    os.makedirs(out, exist_ok=True)
    # Fruehestes verfuegbares Startdatum suchen (Index-Daten beginnen je nach Instrument spaeter)
    for st in [start, "2015-01-01", "2016-01-01", "2017-01-01", "2018-01-01", "2019-01-01", "2020-01-01"]:
        if glob.glob(os.path.join(out, "*.csv")):
            break
        if st < start:
            continue
        cmd = ["npx", "-y", "dukascopy-node", "-i", sym, "-from", st, "-to", END,
               "-t", "h1", "-f", "csv", "-dir", out, "-r", "5"]
        print(" ".join(cmd), flush=True)
        p = subprocess.run(cmd, timeout=3000, capture_output=True, text=True)
        if p.returncode != 0:
            print("Start", st, "fehlgeschlagen:", (p.stdout + p.stderr)[-500:], flush=True)
            for f in glob.glob(os.path.join(out, "*")):
                os.remove(f)
    files = glob.glob(os.path.join(out, "*.csv"))
    if not files:
        raise RuntimeError("Dukascopy-Download fuer alle Startdaten fehlgeschlagen")
    df = pd.read_csv(files[0])
    df.columns = [c.strip().lower() for c in df.columns]
    ts = pd.to_datetime(pd.to_numeric(df["timestamp"]), unit="ms", utc=True)
    h = pd.DataFrame({"ts": ts, "open": df["open"], "high": df["high"], "low": df["low"], "close": df["close"]})
    h = h[(h["high"] > h["low"]) | (h["open"] != h["close"])]  # flache Stunden (Wochenende) raus
    # Handelstag wie beim Broker: endet 17:00 New York
    day = (h["ts"].dt.tz_convert("America/New_York").dt.tz_localize(None) + pd.Timedelta(hours=7)).dt.floor("D")
    d = h.groupby(day).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"))
    d = d[d.index.dayofweek < 5]
    return d


def load_binance(sym, start):
    parts = []
    for p in pd.period_range(start[:7], END[:7], freq="M"):
        url = f"https://data.binance.vision/data/spot/monthly/klines/{sym}/1d/{sym}-1d-{p.year}-{p.month:02d}.zip"
        raw = None
        for _ in range(3):
            try:
                raw = urllib.request.urlopen(url, timeout=60).read()
                break
            except Exception as e:  # noqa
                print("Versuch fehlgeschlagen:", url, e, flush=True)
        if raw is None:
            continue
        z = zipfile.ZipFile(io.BytesIO(raw))
        d = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), header=None)
        d = d.iloc[:, :5].apply(pd.to_numeric, errors="coerce").dropna()
        d.columns = ["ts", "open", "high", "low", "close"]
        t = d["ts"].astype("int64")
        t = np.where(t > 1e14, t // 1000, t)
        d.index = pd.to_datetime(t, unit="ms").normalize()
        parts.append(d[["open", "high", "low", "close"]])
    if not parts:
        raise RuntimeError("keine Binance-Daten")
    d = pd.concat(parts)
    return d[~d.index.duplicated()].sort_index()


# ---------------------------------------------------------------- Regeln
def rsi(c, n):
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.where(d > 0, d, 0.0)).ewm(alpha=1 / n, adjust=False).mean().values
    dn = pd.Series(np.where(d < 0, -d, 0.0)).ewm(alpha=1 / n, adjust=False).mean().values
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = up / dn
    return np.where(dn == 0, 100.0, 100 - 100 / (1 + rs))


def trades_index(D, rule):
    """Liste von (Einstiegs-Index, Ausstiegs-Index), Ein-/Ausstieg jeweils zum Tagesschluss."""
    o, h, l, c = (D[k].values for k in ["open", "high", "low", "close"])
    N = len(c)
    sma200 = pd.Series(c).rolling(200).mean().values
    sma5 = pd.Series(c).rolling(5).mean().values
    r2 = rsi(c, 2)
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    out = []
    if rule in ("IBS", "RSI2"):
        i = 200
        while i < N - 1:
            if rule == "IBS":
                sig = ibs[i] < 0.2 and c[i] > sma200[i]
            else:
                sig = r2[i] < 10 and c[i] > sma200[i]
            if not sig:
                i += 1
                continue
            j = i + 1
            while j < N - 1:
                if rule == "IBS" and c[j] > h[j - 1]:
                    break
                if rule == "RSI2" and c[j] > sma5[j]:
                    break
                if j - i >= 10:
                    break
                j += 1
            out.append((i, j))
            i = j + 1  # erst am Tag nach dem Ausstieg neu pruefen
    elif rule == "TOM":
        idx = D.index
        ym = idx.year * 12 + idx.month
        pos_in_month = pd.Series(1, index=idx).groupby(ym).cumsum().values  # 1 = erster Handelstag
        last_of_month = np.r_[ym[1:] != ym[:-1], True]
        for i in range(N - 1):
            # vorletzter Handelstag: naechster Tag ist der letzte des Monats
            if i + 1 < N and last_of_month[i + 1] and not last_of_month[i]:
                # Ausstieg: 3. Handelstag des Folgemonats
                for j in range(i + 2, min(N, i + 10)):
                    if pos_in_month[j] == 3 and ym[j] != ym[i]:
                        out.append((i, j))
                        break
    return out


def trades_crypto(D, rule):
    n = 10 if rule == "HT10" else 20
    c = D["close"].values
    mx = pd.Series(c).rolling(n).max().values
    mn = pd.Series(c).rolling(n).min().values
    sig = (c >= mx) | (c <= mn)
    sig[:n] = False
    out = []
    i = n
    N = len(c)
    while i < N - 1:
        if sig[i]:
            j = i + 1
            while j < N - 1 and sig[j]:
                j += 1
            out.append((i, j))  # gehalten, solange Signal besteht; Ausstieg zum Schluss des ersten Tages ohne Signal
            i = j
        else:
            i += 1
    return out


# ---------------------------------------------------------------- Bewertung
def trade_return(D, i, j, m):
    c = D["close"].values
    e, x = c[i], c[j]
    nights = (D.index[j] - D.index[i]).days
    cost = (m["spread"] + m["spread_rel"] * e) / e
    return x / e - 1 - cost - m["swap"] / 365.0 * nights


def stats(D, T, m):
    if not T:
        return None
    r = np.array([trade_return(D, i, j, m) for i, j in T])
    held = np.array([j - i for i, j in T])
    curve = np.cumsum(r)
    dd = float((np.maximum.accumulate(np.r_[0, curve]) - np.r_[0, curve]).max())
    w, lo = r[r > 0].sum(), -r[r < 0].sum()
    c = D["close"].values
    bh = c[-1] / c[T[0][0]] - 1
    return dict(n=len(r), win=(r > 0).mean() * 100, tot=r.sum() * 100, pf=(w / lo if lo > 0 else 99.0),
                dd=dd * 100, expo=held.sum() / (len(c) - T[0][0]) * 100, bh=bh * 100, r=r, held=held)


def random_pct(D, T, m, real_total, rng, lo=None):
    c = D["close"].values
    N = len(c)
    held = [j - i for i, j in T]
    lo = T[0][0] if lo is None else lo
    tot = np.zeros(N_RANDOM)
    idx = D.index
    for k in range(N_RANDOM):
        s = 0.0
        for hd in held:
            i = int(rng.integers(lo, N - hd))
            j = i + hd
            nights = (idx[j] - idx[i]).days
            s += c[j] / c[i] - 1 - (m["spread"] + m["spread_rel"] * c[i]) / c[i] - m["swap"] / 365.0 * nights
        tot[k] = s * 100
    return float((tot >= real_total).mean() * 100), float(tot.mean())


def evaluate(name, D, m, rng):
    res = []
    for rule in m["rules"]:
        T = trades_crypto(D, rule) if rule.startswith("HT") else trades_index(D, rule)
        s = stats(D, T, m)
        if s is None:
            res.append(dict(markt=name, regel=rule, n=0))
            continue
        pct, rmean = random_pct(D, T, m, s["tot"], rng)
        yrs = pd.Series(s["r"] * 100, index=D.index[[i for i, _ in T]]).groupby(lambda t: t.year).sum()
        # Haelften bzw. Studienende als Trennung
        split = pd.Timestamp(m.get("split", "2020-01-01"))
        ent = D.index[[i for i, _ in T]]
        a, b = s["r"][ent < split].sum() * 100, s["r"][ent >= split].sum() * 100
        # Zufallsvergleich nur fuer den Zeitraum ab der Trennung (der eigentliche Test)
        T2 = [t for t, e in zip(T, ent) if e >= split]
        pct2, rmean2, bh2 = float("nan"), float("nan"), float("nan")
        if T2:
            lo2 = int(np.searchsorted(D.index.values, np.datetime64(split)))
            pct2, rmean2 = random_pct(D, T2, m, b, rng, lo=lo2)
            bh2 = (D["close"].values[-1] / D["close"].values[lo2] - 1) * 100
        res.append(dict(markt=name, regel=rule, von=str(D.index[T[0][0]].date()), bis=str(D.index[-1].date()),
                        n=s["n"], win=s["win"], tot=s["tot"], pf=s["pf"], dd=s["dd"], expo=s["expo"], bh=s["bh"],
                        zufall=pct, zufall_mittel=rmean, vor=a, nach=b, split=str(split.date()),
                        n_nach=len(T2), zufall_nach=pct2, zufall_mittel_nach=rmean2, bh_nach=bh2,
                        jahre={int(k): round(float(v), 1) for k, v in yrs.items()}))
    return res


NAMES = {"IBS": "IBS-Rücksetzer", "RSI2": "RSI(2)-Rücksetzer", "TOM": "Monatswechsel",
         "HT10": "10-Tage-Hoch/Tief", "HT20": "20-Tage-Hoch/Tief"}


def fmt(r):
    if r["n"] == 0:
        return f"*{r['markt']} {NAMES[r['regel']]}*: keine Trades"
    eur = r["tot"] / 100 * POS_EUR
    neg = sum(1 for v in r["jahre"].values() if v < 0)
    return (f"*{r['markt']} – {NAMES[r['regel']]}* ({r['von'][:4]}–{r['bis'][:4]})\n"
            f"Trades {r['n']} · Treffer {r['win']:.0f} % · PF {r['pf']:.2f} · im Markt {r['expo']:.0f} % der Tage\n"
            f"Summe {r['tot']:+.1f} % = {eur:+,.0f} € je 1.000 € Position · größter Rückgang {r['dd']:.0f} %\n"
            f"vor {r['split'][:4]}: {r['vor']:+.1f} % · ab {r['split'][:4]}: {r['nach']:+.1f} % · Verlustjahre {neg}/{len(r['jahre'])}\n"
            f"Gesamt: Kaufen & Halten {r['bh']:+.0f} % · Zufall Ø {r['zufall_mittel']:+.1f} % · Zufall besser in {r['zufall']:.0f} %\n"
            f"👉 Nur ab {r['split'][:4]} ({r['n_nach']} Trades): {r['nach']:+.1f} % · Zufall Ø {r['zufall_mittel_nach']:+.1f} % · "
            f"Zufall besser in {r['zufall_nach']:.0f} % · Kaufen & Halten {r['bh_nach']:+.0f} %")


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
    idx = pd.bdate_range("2013-01-01", periods=n) if weekdays else pd.date_range("2018-01-01", periods=n)
    r = rng.normal(0.0003, vol, n)
    c = start * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, vol / 4, n))
    hi = np.maximum(o, c) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    return pd.DataFrame({"open": o, "high": hi, "low": lo, "close": c}, index=idx)


def main():
    rng = np.random.default_rng(7)
    results, errors = [], []
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    global N_RANDOM
    if test:
        N_RANDOM = 100
    for name, m in MARKETS.items():
        try:
            print("==>", name, flush=True)
            if test:
                D = synthetic(3000, 5000 if m["src"] == "duka" else 10000, 0.012 if m["src"] == "duka" else 0.04,
                              len(name), weekdays=m["src"] == "duka")
            else:
                D = load_dukascopy(m["sym"], m["start"]) if m["src"] == "duka" else load_binance(m["sym"], m["start"])
            print(name, len(D), "Tage", D.index[0].date(), D.index[-1].date(), flush=True)
            results += evaluate(name, D, m, rng)
        except Exception as e:
            errors.append(f"{name}: {e}")
            print("FEHLER", name, e, flush=True)
    text = "📊 *Aktien & Krypto – Tagesregeln aus der Forschung*\n\n" + "\n\n".join(fmt(r) for r in results)
    if errors:
        text += "\n\n⚠️ Fehler: " + "; ".join(errors)
    text += ("\n\nKosten: Spread + Finanzierung je Nacht (Indizes ~5 % p.a., Krypto 15,4 % p.a.). "
             "Zufall besser in X % = zufällige Einstiege mit gleichen Haltedauern waren so oft mindestens gleich gut. "
             "Unter 5 % = echter Hinweis.")
    print(text)
    with open("aktien_krypto_ergebnis.json", "w") as f:
        json.dump(results, f, indent=1, default=str)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
