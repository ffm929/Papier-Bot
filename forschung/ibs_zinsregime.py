"""Wochenidee 28.11.2026 (Portfolio-Steuerung): Zins-Regime fuer den IBS-Baustein.

Logik: Dip-Kaeufe (IBS) leben von Liquiditaet und "Buy the dip"-Mentalitaet.
In Phasen steigender Zinsen (2022) koennten Ruecksetzer eher Trend als Uebertreibung sein.
Frage: Ist IBS (NDX, S&P) je Trade schwaecher, wenn die 10-j. US-Rendite steigt?
Wenn ja und stabil: Groesse in diesen Phasen halbieren/aussetzen.

Daten: Yahoo ^NDX, ^GSPC, ^TNX (Tageskerzen). TNX vom VORTAG (kein Blick in die Zukunft).
Regel IBS wie live: Kauf Schluss bei IBS < 0,15; Verkauf Schluss > Vortageshoch oder IBS > 0,70,
spaetestens nach 10 Tagen. Ergebnis in ATR(14) beim Einstieg, Kosten 0,05 ATR je Trade.
Auswahl A = 2001-2014, blind B = 2015-2026. 3 Regime-Varianten (vorher festgelegt):
  V1  TNX ueber SMA200 (Zinstrend steigend)
  V2  TNX-Aenderung 20 Tage im oberen Drittel (Grenze aus A)
  V3  Zins-Schock: TNX +0,20 Prozentpunkte in 5 Tagen
Kandidat nur, wenn gleiche Richtung in A und B fuer beide Maerkte und |t| > 2 in A und B.
Aufruf: python3 forschung/ibs_zinsregime.py
"""
import numpy as np
import pandas as pd

D = "daten/yahoo/"


def lade(f):
    d = pd.read_csv(D + f, parse_dates=["datum"]).set_index("datum").sort_index()
    return d[~d.index.duplicated()]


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
            out.append(dict(datum=d.index[i], r=(c[j] - e) / atr[i] - 0.05, tage=j - i))
            i = j + 1
        else:
            i += 1
    return pd.DataFrame(out).set_index("datum")


def tstat(a, b):
    if len(a) < 5 or len(b) < 5:
        return np.nan
    return (a.mean() - b.mean()) / np.sqrt(a.var() / len(a) + b.var() / len(b))


tnx = lade("us10y_d1.csv").close
tnx = tnx[(tnx > 0.3) & (tnx < 20)]  # Datenfehler raus
# Plausibilitaetscheck Tagesspruenge
spr = tnx.diff().abs()
print(f"TNX: {tnx.index[0].date()}-{tnx.index[-1].date()}, Tagesspruenge > 0,5 Pkt: {(spr > 0.5).sum()}")
v = pd.DataFrame({"tnx": tnx})
v["v1"] = v.tnx > v.tnx.rolling(200).mean()
v["d20"] = v.tnx.diff(20)
v["v3"] = v.tnx.diff(5) > 0.20
v = v.shift(1)  # Vortag

ergeb = []
for name, f in [("NDX", "ndx_d1.csv"), ("S&P", "spx_d1.csv")]:
    t = ibs_trades(lade(f))
    t = t[t.index >= "2001-01-01"].join(v, how="left")
    A, B = t[t.index < "2015-01-01"], t[t.index >= "2015-01-01"]
    grenze = A.d20.quantile(2 / 3)
    t["v2"] = t.d20 > grenze
    A, B = t[t.index < "2015-01-01"], t[t.index >= "2015-01-01"]
    print(f"\n{name}: A {len(A)} Tr. Ø {A.r.mean():+.3f} ATR, Treffer {(A.r>0).mean():.0%} | "
          f"B {len(B)} Tr. Ø {B.r.mean():+.3f}, Treffer {(B.r>0).mean():.0%} | V2-Grenze {grenze:+.2f} Pkt")
    for k, txt in [("v1", "TNX > SMA200"), ("v2", "TNX 20T oberes Drittel"), ("v3", "Zins-Schock +0,2/5T")]:
        z = []
        for lab, X in [("A", A), ("B", B)]:
            m = X[k].astype(bool)
            mit, ohne = X.r[m], X.r[~m]
            ts = tstat(mit, ohne)
            z.append(f"{lab}: mit {len(mit)} Ø {mit.mean():+.3f} / ohne {len(ohne)} Ø {ohne.mean():+.3f} t {ts:+.2f}")
            ergeb.append((name, k, lab, ts))
        print(f"  {txt:24s} " + " | ".join(z))
    # Steuerung: Trades im Regime aussetzen bzw. halbe Groesse -> Sharpe je Trade-Folge (vereinfachte Jahres-Sharpe)
    for k in ["v1", "v2", "v3"]:
        s = []
        for lab, X in [("A", A), ("B", B)]:
            m = X[k].astype(bool)
            voll = X.r.groupby(X.index.to_period("M")).sum()
            halb = (X.r * np.where(m, 0.5, 1.0)).groupby(X.index.to_period("M")).sum()
            # Monate ohne Trade als 0 auffuellen
            idx = pd.period_range(X.index[0].to_period("M"), X.index[-1].to_period("M"), freq="M")
            voll, halb = voll.reindex(idx, fill_value=0), halb.reindex(idx, fill_value=0)
            sh = lambda x: x.mean() / x.std() * np.sqrt(12)
            s.append(f"{lab} Sharpe voll {sh(voll):.2f} / halb im Regime {sh(halb):.2f}")
        print(f"    Steuerung {k}: " + " | ".join(s))

print("\nKandidaten (gleiche Richtung ueberall, |t| > 2 in A und B je Markt):")
e = pd.DataFrame(ergeb, columns=["markt", "v", "abschnitt", "t"])
for k, g in e.groupby("v"):
    gleich = (np.sign(g.t) == np.sign(g.t.iloc[0])).all()
    stark = (g.t.abs() > 2).all()
    print(f"  {k}: t = {', '.join(f'{x:+.2f}' for x in g.t)} -> {'KANDIDAT' if gleich and stark else 'nein'}")
