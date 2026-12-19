"""Wochenidee 19.12.2026 (c, Portfolio-Steuerung): Baustein-Momentum.

Logik: Strategien haben Phasen (Regime, Marktteilnehmer, Volatilitaet). Wenn eine Strategie
selbst eine "Trendpersistenz" hat, waere es sinnvoll, einen Baustein mit negativer eigener
Vorgeschichte (letzte 6/12 Monate) mit halbem Risiko zu fahren ("Strategie-Momentum").
Gegenthese: Rueckgaenge sind Zufall, Halbieren verpasst die Erholung.

Bausteine (Monatssummen in R bzw. ATR-Einheiten):
  Gold  = v1.06-Backtest-Trades auf Dukascopy (forschung/bot_trades_backtest.csv, R je Trade)
  NAS   = IBS auf Yahoo ^NDX (wie ibs_zinsregime.py, Ergebnis in ATR, Kosten 0,05 ATR)
  SPX   = IBS auf Yahoo ^GSPC
  BTC   = 84-Tage-Momentum long/short auf Yahoo BTC (Tagesrendite x Vorzeichen der 84-T-Rendite
          vom Vortag, geteilt durch 60-T-Vola vom Vortag)
Regeln (vorher festgelegt, 2 Varianten): Summe der letzten L Monate (L = 6 / 12) < 0
  -> naechster Monat halbes Gewicht. Gemessen: Ø naechster Monat "nach negativ" vs "nach positiv".
Abschnitte: Gold A 2003-19 / B 2020-26, IBS A 2001-14 / B 2015-26, BTC A 2015-20 / B 2021-26.
Kandidat nur, wenn bei allen Bausteinen "nach negativ" schlechter ist, |t| > 2 in A und B.
Portfolio: gleiche Risikogewichte (Monats-Std je Baustein aus Abschnitt A), 2015-2026.
Aufruf im Repo-Root: python3 forschung/baustein_momentum.py
"""

import numpy as np
import pandas as pd

D = "daten/yahoo/"


def lade(f):
    d = pd.read_csv(D + f, parse_dates=["datum"]).set_index("datum").sort_index()
    d = d[~d.index.duplicated()]
    return d[(d.high >= d.low) & (d.close > 0)]


def ibs_trades(d):
    h, l, c = d.high.values, d.low.values, d.close.values
    rng = np.where(h - l > 0, h - l, np.nan)
    ibs = (c - l) / rng
    tr = np.maximum(h - l, np.maximum(abs(h - np.roll(c, 1)), abs(l - np.roll(c, 1))))
    atr = pd.Series(tr, index=d.index).rolling(14).mean().values
    out, i, n = [], 15, len(d)
    while i < n - 1:
        if ibs[i] < 0.15 and atr[i] > 0:
            e, j = c[i], i + 1
            while j < n:
                if c[j] > h[j - 1] or ibs[j] > 0.70 or j - i >= 10:
                    break
                j += 1
            if j >= n:
                break
            out.append(dict(datum=d.index[j], r=(c[j] - e) / atr[i] - 0.05))
            i = j + 1
        else:
            i += 1
    return pd.DataFrame(out).set_index("datum").r


def monat(s):
    s.index = pd.to_datetime(s.index, utc=True).tz_convert(None)
    return s.resample("ME").sum()


g = pd.read_csv("forschung/bot_trades_backtest.csv", parse_dates=["t"])
g = g[~g.offen]
gold = monat(g.set_index("t").R)
nas = monat(ibs_trades(lade("ndx_d1.csv")))
spx = monat(ibs_trades(lade("spx_d1.csv")))
b = lade("btc_d1.csv").close
r = b.pct_change()
sig = np.sign(b / b.shift(84) - 1).shift(1)
vol = r.rolling(60).std().shift(1)
btc = monat((sig * r / vol).dropna())

B = {"Gold": (gold, "2003", "2019", "2020", "2026"),
     "NAS": (nas, "2001", "2014", "2015", "2026"),
     "SPX": (spx, "2001", "2014", "2015", "2026"),
     "BTC": (btc, "2015", "2020", "2021", "2026")}


def tstat(a, b):
    return (a.mean() - b.mean()) / np.sqrt(a.var() / len(a) + b.var() / len(b))


print("Ø naechster Monat nach negativer / positiver Vorgeschichte (t = neg - pos)")
for L in (6, 12):
    print(f"\n--- Rueckblick {L} Monate ---")
    for name, (m, a0, a1, b0, b1) in B.items():
        vor = m.rolling(L).sum().shift(1)
        zeile = []
        for p0, p1 in ((a0, a1), (b0, b1)):
            x, v = m[p0:p1], vor[p0:p1]
            neg, pos = x[v < 0], x[v >= 0]
            zeile.append(f"{p0}-{p1}: neg {len(neg):3d} M Ø {neg.mean():+.3f} | pos {len(pos):3d} M Ø {pos.mean():+.3f} | t {tstat(neg, pos):+.2f}")
        print(f"{name:5s} " + "  ||  ".join(zeile))

# Portfolio 2015-2026, gleiche Risikogewichte (Std aus Abschnitt A)
df = pd.DataFrame({k: v[0] for k, v in B.items()}).fillna(0)
w = {k: 1 / B[k][0][B[k][1]:B[k][2]].std() for k in B}
print("\nPortfolio 2015-2026 (gleiches Risiko, Monatswerte, Sharpe annualisiert, Rueckgang in Monats-Std-Einheiten)")
for L in (None, 6, 12):
    teile = []
    for k in B:
        m = df[k] * w[k]
        if L:
            vor = df[k].rolling(L).sum().shift(1)
            m = m * np.where(vor < 0, 0.5, 1.0)
        teile.append(m)
    p = pd.concat(teile, axis=1).sum(axis=1)["2015":"2026"]
    eq = p.cumsum()
    dd = (eq - eq.cummax()).min()
    print(f"{'ohne Steuerung' if L is None else f'halb nach {L} M negativ':24s} Ø {p.mean():+.3f}/M  Sharpe {p.mean() / p.std() * np.sqrt(12):.2f}  "
          f"Rueckgang {dd:.2f}  Rendite/Rueckgang {p.sum() / -dd:.1f}")
