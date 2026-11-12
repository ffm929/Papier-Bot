"""Hebel-Backtest 10x-50x: kurze Long-Strategien auf Nasdaq-100-Aktien mit Knock-outs.

Ziel: herausfinden, welche kurze Strategie mit welchem Hebel (10, 15, 20, 30, 50) am besten ist.

Strategien (alle Long, nur Aktien ueber ihrer SMA200):
 1) IBS bis Erholung   : Kauf Schluss bei IBS < 0,2; raus Schluss > Vortageshoch, max 10 Tage (wie Scanner)
 2) IBS 1 Tag          : gleiches Signal, raus naechster Schluss
 3) IBS ueber Nacht    : gleiches Signal, raus naechste Eroeffnung (15:30 Uhr Berlin)
 4) Ueber Nacht Trend  : jeden Tag Kauf Schluss, raus naechste Eroeffnung
 5) Gap-down Kauf      : Eroeffnung >= 1 % unter Vortagesschluss -> Kauf Eroeffnung, raus Schluss

Knock-out-Modell: Schwelle 1/Hebel unter Einstieg (Hebel 10 = 10 %, Hebel 50 = 2 %).
 - Wird die Schwelle im Haltezeitraum vom Tagestief (bzw. bei Uebernacht von der Eroeffnung)
   beruehrt -> Totalverlust des Einsatzes.
 - Sonst: Ergebnis = Hebel x (Kursveraenderung - Spread - Haltekosten), mind. -100 %.
Kosten: Spread 0,05 % vom Basiswert je Trade (wirkt mit Hebel!), Haltekosten 7 % p.a. je Nacht.

Pruefung:
 a) Zeitpunkt-Vorteil ohne Hebel gegen Zufall (gleiche Aktie, gleiche Haltedauer, zufaellige Tage
    ueber SMA200), getrennt 2012-2019 und 2020-2025.
 b) Wie im Scanner: max. 3 neue Trades pro Tag, max. 5 offen, staerkster Trend zuerst.
    Ergebnis je Hebel: Ø je Trade vom Einsatz, KO-Quote, Ergebnis pro Jahr und groesster
    Rueckgang in "Einsaetzen" (fester Einsatz je Trade, z. B. 50 EUR).
 c) Beste Kombination: Zufall in BEIDEN Zeitraeumen < 10 % besser UND mit Hebel in beiden
    Zeitraeumen im Plus -> hoechstes Ergebnis pro Jahr.
Achtung: heutige Nasdaq-100-Mitglieder = Ueberlebende. Uebernacht-KO nur ueber die Eroeffnung
gemessen; vor-/nachboersliche Kurse koennen je nach Emittent frueher ausknocken.
"""
import json
import os
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

START, END = "2012-01-01", "2025-12-31"
P1_END = pd.Timestamp("2020-01-01")
LEVS = [10, 15, 20, 30, 50]
SPREAD_U, FIN_PA = 0.0005, 0.07
GAP = 0.01
N_RANDOM = 300
MAX_NEW, MAX_OPEN = 3, 5
PASS = 10.0
MAXH = 10

TICKERS = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
           "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
           "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
           "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
           "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()

STRATS = [("ibs_erh", "IBS bis Erholung"), ("ibs_1t", "IBS 1 Tag"), ("ibs_nacht", "IBS über Nacht"),
          ("nacht", "Über Nacht im Trend"), ("gap", "Gap-down Kauf")]


def load_all(tickers):
    import yfinance as yf
    out = {}
    for k in range(0, len(tickers), 25):
        chunk = tickers[k:k + 25]
        for attempt in range(3):
            try:
                d = yf.download(chunk, start=START, end=END, auto_adjust=True, progress=False,
                                group_by="ticker", threads=True)
                break
            except Exception as e:
                print("Yahoo-Fehler", e, flush=True)
                time.sleep(5 + 10 * attempt)
        else:
            continue
        for t in chunk:
            try:
                x = d[t] if isinstance(d.columns, pd.MultiIndex) else d
                x = x.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
                x = x[(x > 0).all(axis=1)]
                x.index = pd.to_datetime(x.index).tz_localize(None)
                if len(x) >= 450:
                    out[t] = x
            except Exception:
                pass
        time.sleep(2)
    return out


# ---------------------------------------------------------------- Bausteine je Aktie
class Stock:
    def __init__(self, D):
        self.idx = D.index
        self.o, self.h, self.l, self.c = (D[k].values.astype(float) for k in ("open", "high", "low", "close"))
        self.N = len(self.c)
        self.days = D.index.values.astype("datetime64[D]").astype(np.int64)
        self.sma = pd.Series(self.c).rolling(200).mean().values
        rng = self.h - self.l
        self.ibs = np.where(rng > 0, (self.c - self.l) / np.where(rng > 0, rng, 1), 0.5)
        self.trend = self.c / self.sma - 1
        self.up = np.nan_to_num(self.c > self.sma, nan=False) & ~np.isnan(self.sma)
        # ML[h][i] = tiefstes Tief von Tag i+1 bis i+h
        L = pd.Series(self.l)
        self.ML = {h: L.rolling(h).min().shift(-h).values for h in range(1, MAXH + 1)}
        self.split = int(np.searchsorted(self.idx.values, np.datetime64(P1_END)))

    # Kennzahlen eines Trades: (Rendite, groesster Rueckgang gegen uns, Naechte)
    def cc(self, i, hh):
        j = i + hh
        ml = np.empty(len(i))
        for h in np.unique(hh):
            m = hh == h
            ml[m] = self.ML[int(h)][i[m]]
        return self.c[j] / self.c[i] - 1, ml / self.c[i] - 1, self.days[j] - self.days[i]

    def co(self, i):
        r = self.o[i + 1] / self.c[i] - 1
        return r, np.minimum(r, 0), self.days[i + 1] - self.days[i]

    def oc(self, i):
        return self.c[i] / self.o[i] - 1, self.l[i] / self.o[i] - 1, np.zeros(len(i), dtype=np.int64)


def signals(S, key):
    """Liefert (Einstiegsindex, Art, Haltedauer, Ausstiegsindex, Trendwert)."""
    N, last = S.N, S.N - 1
    base = S.up.copy()
    base[:200] = False
    if key == "ibs_erh":
        out, i = [], 200
        while i < last - MAXH:
            if not (base[i] and S.ibs[i] < 0.2):
                i += 1
                continue
            j = i + 1
            while j < last and not (S.c[j] > S.h[j - 1] or j - i >= MAXH):
                j += 1
            out.append((i, j - i))
            i = j + 1
        i = np.array([x[0] for x in out], dtype=int)
        hh = np.array([x[1] for x in out], dtype=int)
        return i, "CC", hh, i + hh, S.trend[i]
    if key in ("ibs_1t", "ibs_nacht", "nacht"):
        m = base & (S.ibs < 0.2) if key != "nacht" else base.copy()
        m[last - MAXH:] = False
        i = np.flatnonzero(m)
        hh = np.ones(len(i), dtype=int)
        return i, ("CC" if key == "ibs_1t" else "CO"), hh, i + 1, S.trend[i]
    if key == "gap":
        m = np.zeros(N, bool)
        m[201:last - MAXH] = base[200:last - MAXH - 1] & (S.o[201:last - MAXH] <= S.c[200:last - MAXH - 1] * (1 - GAP))
        i = np.flatnonzero(m)
        return i, "OC", np.zeros(len(i), dtype=int), i, S.trend[i - 1]
    raise ValueError(key)


def measure(S, kind, i, hh):
    if kind == "CC":
        return S.cc(i, hh)
    if kind == "CO":
        return S.co(i)
    return S.oc(i)


def net_u(r, nights):
    return r - SPREAD_U - FIN_PA / 365 * nights


def lev(r, mae, nights, L):
    res = np.maximum(-1.0, L * net_u(r, nights))
    return np.where(mae <= -1.0 / L, -1.0, res)


def random_totals(S, key, kind, i, hh, rng):
    """Zufallseinstiege (Tage ueber SMA200) je Zeitraum, gleiche Haltedauern. Summe ohne Hebel."""
    last = S.N - 1
    elig = np.flatnonzero(S.up[:last - MAXH]) if key != "gap" else np.flatnonzero(S.up[:last - MAXH - 1]) + 1
    elig = elig[elig >= (201 if key == "gap" else 200)]
    out = {}
    for p, (lo, hi) in {"p1": (0, S.split), "p2": (S.split, S.N)}.items():
        mi = (i >= lo) & (i < hi)
        e = elig[(elig >= lo) & (elig < hi)]
        if mi.sum() == 0 or len(e) < 20:
            out[p] = np.zeros(N_RANDOM)
            continue
        s = rng.choice(e, size=(N_RANDOM, int(mi.sum())))
        h = np.broadcast_to(hh[mi], s.shape)
        r, _, nights = measure(S, kind, s.ravel(), h.ravel())
        out[p] = net_u(r, nights).reshape(s.shape).sum(axis=1)
    return out


# ---------------------------------------------------------------- Rangliste wie im Scanner
def capped(df):
    df = df.sort_values(["e", "trend"], ascending=[True, False])
    open_x, keep = [], []
    for d, g in df.groupby("e", sort=True):
        open_x = [x for x in open_x if x > d]
        free = min(MAX_NEW, MAX_OPEN - len(open_x))
        if free <= 0:
            continue
        g = g.iloc[:free]
        keep.append(g)
        open_x += list(g["x"])
    return pd.concat(keep) if keep else df.iloc[:0]


def pf(r):
    w, lo = r[r > 0].sum(), -r[r < 0].sum()
    return w / lo if lo > 0 else 99.0


def max_dd(r):
    cum = np.cumsum(r)
    return float((np.maximum.accumulate(np.r_[0, cum])[1:] - cum).max()) if len(r) else 0.0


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


def synthetic(n, seed):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2012-01-02", periods=n)
    c = 50 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, 0.006, n))
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n))),
                         "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n))), "close": c}, index=idx)


def main():
    global N_RANDOM
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    rng = np.random.default_rng(7)
    if test:
        N_RANDOM = 100
        data = {f"T{k}": synthetic(3500, k) for k in range(25)}
    else:
        data = load_all(TICKERS)
    print(len(data), "Aktien mit Daten", flush=True)

    pool = {k: [] for k, _ in STRATS}
    rand = {k: {"p1": np.zeros(N_RANDOM), "p2": np.zeros(N_RANDOM)} for k, _ in STRATS}
    for t, D in data.items():
        S = Stock(D)
        for key, _ in STRATS:
            i, kind, hh, j, tr = signals(S, key)
            if len(i) == 0:
                continue
            r, mae, nights = measure(S, kind, i, hh)
            ok = ~(np.isnan(r) | np.isnan(mae))
            i, hh, j, tr, r, mae, nights = i[ok], hh[ok], j[ok], tr[ok], r[ok], mae[ok], nights[ok]
            pool[key].append(pd.DataFrame(dict(t=t, e=S.idx[i], x=S.idx[j], trend=tr, r=r, mae=mae, n=nights)))
            rt = random_totals(S, key, kind, i, hh, rng)
            rand[key]["p1"] += rt["p1"]
            rand[key]["p2"] += rt["p2"]

    out = [f"⚡ *Hebel-Test 10x–50x: kurze Long-Strategien* – {len(data)} Nasdaq-100-Aktien, 2012–2025",
           "Werte mit Hebel = % vom Einsatz je Trade. KO = Anteil ausgeknockter Trades. "
           "/Jahr und DD in Einsätzen (fester Einsatz je Trade). Rangliste: max. 3 neu/Tag, max. 5 offen."]
    best = []
    for key, name in STRATS:
        if not pool[key]:
            out.append(f"*{name}*: keine Signale")
            continue
        df = pd.concat(pool[key], ignore_index=True)
        u = net_u(df["r"].values, df["n"].values)
        p1m, p2m = (df["e"] < P1_END).values, (df["e"] >= P1_END).values
        b1 = float((rand[key]["p1"] >= u[p1m].sum()).mean() * 100) if p1m.any() else float("nan")
        b2 = float((rand[key]["p2"] >= u[p2m].sum()).mean() * 100) if p2m.any() else float("nan")
        cap = capped(df)
        yrs = max(0.5, (cap["e"].max() - cap["e"].min()).days / 365.25)
        c1 = (cap["e"] < P1_END).values
        lines = [f"*{name}*",
                 f"Alle Signale: {len(df)} · ohne Hebel Ø {u.mean() * 100:+.3f} % · "
                 f"Zufall besser 2012–19 {b1:.0f} % · 2020–25 {b2:.0f} %",
                 f"Mit Rangliste: {len(cap)} Trades (~{len(cap) / yrs:.0f}/Jahr)"]
        for L in LEVS:
            v = lev(cap["r"].values, cap["mae"].values, cap["n"].values, L)
            ko = (cap["mae"].values <= -1.0 / L)
            v1, v2 = v[c1], v[~c1]
            per_year = v.sum() / yrs
            lines.append(f"{L}x: Ø {v.mean() * 100:+.1f} % · KO {ko.mean() * 100:.1f} % · Treffer {(v > 0).mean() * 100:.0f} % · "
                         f"PF {pf(v):.2f} · /Jahr {per_year:+.1f} · DD {max_dd(v):.1f} · "
                         f"19|25: {v1.mean() * 100 if len(v1) else 0:+.1f}|{v2.mean() * 100 if len(v2) else 0:+.1f} %")
            if b1 < PASS and b2 < PASS and len(v1) and len(v2) and v1.mean() > 0 and v2.mean() > 0:
                best.append((per_year, name, L, v.mean(), ko.mean(), max_dd(v)))
        out.append("\n".join(lines))

    if best:
        best.sort(reverse=True)
        top = "\n".join(f"{k + 1}. {n} mit {L}x: {py:+.1f} Einsätze/Jahr · Ø {m * 100:+.1f} % · KO {ko * 100:.1f} % · DD {dd:.1f}"
                        for k, (py, n, L, m, ko, dd) in enumerate(best[:5]))
        out.append("🏆 *Beste Kombinationen* (Zufall in beiden Zeiträumen < 10 %, mit Hebel in beiden im Plus)\n" + top)
    else:
        out.append("🏆 *Beste Kombination:* keine – keine Strategie besteht mit Hebel ≥ 10 in beiden Zeiträumen.")
    out.append("Hinweis: Übernacht-KO nur über die Eröffnung geprüft (vor-/nachbörslich kann früher ausknocken → dort optimistisch). "
               "Ordergebühr 1 € je Order nicht enthalten. Heutige Mitglieder = Überlebende.")
    text = "\n\n".join(out)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
