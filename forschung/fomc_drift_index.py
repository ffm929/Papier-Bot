#!/usr/bin/env python3
"""Idee 12.12.2026 (b, neue unabhängige Strategie): Pre-FOMC-Drift bei US-Aktienindizes
(Lucca & Moench 2015: Aktien steigen vor dem Zinsentscheid). Daten: Yahoo ^NDX/^GSPC Tageskerzen,
FOMC-Termine daten/gold_extra/termine_fomc.csv (nur 2011–2026 vorhanden).
3 vorab festgelegte Varianten, long, Kosten 0,02 % je Trade, Vergleich = alle übrigen Tage/Zeiträume
gleicher Länge (Rendite über der normalen Drift). Hälften A 2011–2018 / B 2019–2026. Nichts optimiert.
  V1: Schluss Vortag -> Schluss FOMC-Tag
  V2: Eröffnung FOMC-Tag -> Schluss FOMC-Tag
  V3: Schluss 2 Tage vorher -> Schluss Vortag (reine Drift davor, ohne Entscheid)
"""
import pandas as pd, numpy as np
from scipy import stats

KOST = 0.0002
fomc = pd.to_datetime(pd.read_csv("daten/gold_extra/termine_fomc.csv", dtype=str)["datum"], format="%Y%m%d")
zeilen = []
for name, f in [("NDX", "daten/yahoo/ndx_d1.csv"), ("S&P", "daten/yahoo/spx_d1.csv")]:
    d = pd.read_csv(f, parse_dates=["datum"]).set_index("datum").sort_index()
    d = d[d.index >= "2010-06-01"]
    c, o = d["close"], d["open"]
    r = {"V1": c / c.shift(1) - 1, "V2": c / o - 1, "V3": c.shift(1) / c.shift(2) - 1}
    ist = d.index.isin(fomc)
    for v, ret in r.items():
        for teil, (a, b) in {"A 2011–18": ("2011", "2018"), "B 2019–26": ("2019", "2026")}.items():
            m = (d.index.year >= int(a)) & (d.index.year <= int(b))
            x = ret[ist & m].dropna() - KOST
            y = ret[~ist & m].dropna()
            t = stats.ttest_ind(x, y, equal_var=False).statistic
            zeilen.append(dict(markt=name, variante=v, teil=teil, n=len(x), fomc_bp=round(x.mean()*1e4, 1),
                               normal_bp=round(y.mean()*1e4, 1), treffer=f"{(x>0).mean():.0%}", t=round(t, 2)))
    print(name, "FOMC-Tage gefunden:", ist.sum(), "von", len(fomc))
df = pd.DataFrame(zeilen)
print(df.to_markdown(index=False))
