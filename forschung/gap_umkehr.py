"""Idee 02.01.2027 (b, neue unabhängige Strategie): Eröffnungslücken-Umkehr Aktienindizes.
Logik: Große Über-Nacht-Lücken (News, Futures-Handel in dünnen Stunden) werden in der Kassa-Sitzung
teilweise wieder abgebaut ("Tug of War" Nacht vs. Tag, Lou/Polk/Skouras 2019). Kein Über-Nacht-Risiko,
daher eher unabhängig vom IBS-Signal (das über Nacht hält).
Regeln (vorab festgelegt, nichts optimiert):
  Lücke = Eröffnung / Vortagesschluss − 1, gemessen in ATR14 (Tagesspannen bis Vortag, in %).
  LONG  zur Eröffnung, wenn Lücke ≤ −k ATR, raus zum Schluss desselben Tages.
  SHORT zur Eröffnung, wenn Lücke ≥ +k ATR, raus zum Schluss.
  k = 0,5 und 1,0 → 2 Richtungen × 2 Schwellen = 4 Varianten je Markt.
  Kosten 0,02 % je Trade. Bewertet wird Trade-Rendite minus normaler Eröffnung→Schluss-Drift
  (Mittel aller übrigen Tage im selben Abschnitt), t aus Welch-Test.
Daten Yahoo (Eröffnungskurse erst ab Jahr X brauchbar, vorher = Vortagesschluss):
  NDX A 2001–14 / B 2015–26, DAX A 2000–14 / B 2015–26, S&P 500 nur 2016–26 (16–20 / 21–26, nur Hinweis).
Aufruf im Repo-Root: python3 forschung/gap_umkehr.py"""
import numpy as np, pandas as pd

KOST = 0.0002
MAERKTE = {'NDX': ('ndx', [('A 2001–14', 2001, 2014), ('B 2015–26', 2015, 2026)]),
           'DAX': ('dax', [('A 2000–14', 2000, 2014), ('B 2015–26', 2015, 2026)]),
           'S&P': ('spx', [('A 2016–20', 2016, 2020), ('B 2021–26', 2021, 2026)])}

def lade(f):
    d = pd.read_csv(f'daten/yahoo/{f}_d1.csv'); d['t'] = pd.to_datetime(d.datum); d = d.dropna().reset_index(drop=True)
    d['pc'] = d.close.shift()
    tr = pd.concat([d.high - d.low, (d.high - d.pc).abs(), (d.low - d.pc).abs()], axis=1).max(axis=1) / d.pc
    d['atr'] = tr.rolling(14).mean().shift()          # nur bis Vortag
    d['gap'] = (d.open / d.pc - 1) / d.atr
    d['oc'] = d.close / d.open - 1
    d['jahr'] = d.t.dt.year
    return d.dropna().reset_index(drop=True)

def welch(a, b):
    if len(a) < 5: return np.nan
    return (a.mean() - b.mean()) / np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))

zeilen = []; trades_ndx = {}
for name, (f, abschn) in MAERKTE.items():
    d = lade(f)
    for lab, j0, j1 in abschn:
        x = d[(d.jahr >= j0) & (d.jahr <= j1)]
        for k in (0.5, 1.0):
            for richtung, maske, s in (('LONG nach Abwärtslücke', x.gap <= -k, 1), ('SHORT nach Aufwärtslücke', x.gap >= k, -1)):
                r = s * x.oc[maske] - KOST
                rest = s * x.oc[~maske]
                zeilen.append(dict(markt=name, abschnitt=lab, k=k, regel=richtung, n=len(r), n_jahr=round(len(r) / (j1 - j0 + 1), 1),
                                   treffer=round((r > 0).mean() * 100), o_bp=round(r.mean() * 1e4, 1),
                                   drift_bp=round(rest.mean() * 1e4, 1), t=round(welch(r + KOST, rest), 2),
                                   t_abs=round(r.mean() / r.std(ddof=1) * np.sqrt(len(r)), 2) if len(r) > 2 else np.nan,
                                   pf=round(r[r > 0].sum() / -r[r < 0].sum(), 2) if (r < 0).any() else np.nan))
                if name == 'NDX' and k == 0.5 and s == 1: trades_ndx[lab] = x[maske]
    # Lücken-Folgetag nach Größe (Beschreibung): Eröffnung→Schluss je Lücken-Quintil
E = pd.DataFrame(zeilen)
pd.set_option('display.width', 200)
print(E.to_string(index=False))

# Gegenprobe Kassa-Fortsetzung: Anteil der Lücke, der im Tagesverlauf geschlossen wird (NDX, k=0,5 long)
for lab, x in trades_ndx.items():
    zu = (x.high >= x.pc).mean()
    print(f'NDX {lab}: Abwärtslücken ≥ 0,5 ATR {len(x)}, am selben Tag geschlossen (Hoch ≥ Vortagesschluss) {zu*100:.0f} %')
E.to_csv('forschung/gap_umkehr_ergebnis.csv', index=False)
