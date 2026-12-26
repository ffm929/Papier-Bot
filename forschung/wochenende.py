"""Idee 26.12.2026 (a, Gold-Bot): Wochenend-Risiko.
Logik: Der EA zählt den Zeitstopp in H1-Kerzen (24 Kerzen) – ein Signal am Freitag hält deshalb übers Wochenende.
Die Wochenendlücke (Montag-Eröffnung) ist reines Lückenrisiko ohne Ausbruchs-Dynamik; ein Stop kann darüber hinweg
gerissen werden. Hypothese: Positionen vor dem Wochenende zu schließen (oder freitags spät nicht mehr einzusteigen)
senkt das Risiko ohne Ertrag zu kosten – oder kostet Ertrag, wenn Gold-Trends übers Wochenende weiterlaufen.
Vorab festgelegt, nicht optimiert – 2 Varianten:
  V1 Freitagsschluss: offene Position wird zum Schluss der letzten Kerze vor der Wochenendlücke geschlossen.
  V2 Kein Einstieg, wenn die Einstiegskerze Freitag ≥ 12:00 UTC ist (Signal verfällt).
Basis = v1.06 mit Zeitstopp 24 H1-KERZEN (wie EA), Stop 1,5 ATR, Teil 33 % @ 2,5 ATR, danach Stop auf Einstieg,
Ziel 4 ATR, Kosten 0,20 $, eine Position. Konservativ: Stop vor Ziel in derselben Kerze; Lücke über Stop → Füllung
zur Eröffnung (Slippage zählt).
Aufruf im Repo-Root: python3 forschung/wochenende.py (nutzt Dukascopy/Databento automatisch, wenn lokal vorhanden)."""
import glob, numpy as np, pandas as pd, importlib.util, warnings; warnings.filterwarnings('ignore')
spec = importlib.util.spec_from_file_location('gf', 'gold_forschung.py'); gf = importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)
spec2 = importlib.util.spec_from_file_location('mm', 'forschung/mae_mfe.py'); mm = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(mm)
spec3 = importlib.util.spec_from_file_location('ga', 'forschung/gold_ausstieg.py'); ga = importlib.util.module_from_spec(spec3); spec3.loader.exec_module(ga)

F = 1 / 3

def trade(h, l, o, c, wochenende_vor, s, k, a, n, freitag_zu):
    """Trade ab Eröffnung Kerze k. Rückgabe (R vor Kosten, Ausstiegsindex, übers_Wochenende_gehalten)."""
    e = o[k]; r1 = 1.5 * a; sl, tp, pt = e - s * r1, e + s * 4 * a, e + s * 2.5 * a; part = False; we = False
    for j in range(k, n):
        if j - k >= 24:   # Zeitstopp nach 24 Kerzen: Eröffnung der 25.
            rest = (o[j] - e) * s / r1; return ((F * 2.5 / 1.5 + (1 - F) * rest) if part else rest), j, we
        stop = e if part else sl
        # Lücke über den Stop (z. B. Montag-Eröffnung) → Füllung zur Eröffnung
        if (s == 1 and o[j] <= stop) or (s == -1 and o[j] >= stop):
            rest = (o[j] - e) * s / r1; return ((F * 2.5 / 1.5 + (1 - F) * rest) if part else rest), j, we
        if (s == 1 and l[j] <= stop) or (s == -1 and h[j] >= stop):
            rest = (stop - e) * s / r1; return ((F * 2.5 / 1.5 + (1 - F) * rest) if part else rest), j, we
        if not part and ((s == 1 and h[j] >= pt) or (s == -1 and l[j] <= pt)): part = True
        if (s == 1 and h[j] >= tp) or (s == -1 and l[j] <= tp):
            return ((F * 2.5 / 1.5 + (1 - F) * 4 / 1.5) if part else 4 / 1.5), j, we
        if wochenende_vor[j]:
            if freitag_zu:
                rest = (c[j] - e) * s / r1; return ((F * 2.5 / 1.5 + (1 - F) * rest) if part else rest), j + 1, True
            we = True
    return None, n - 1, we

def lauf(d, variante):
    P = ga.vorbereiten(d); sig, atr, h, l, o, t = P['sig'], P['atr'], P['h'], P['l'], P['o'], P['t']
    c = d.close.values; n = len(d); ts = pd.to_datetime(t, utc=True)
    luecke = np.r_[(np.diff(t) / np.timedelta64(1, 'h')) > 24, False]
    wochenende_vor = luecke & (ts.dayofweek.values == 4)
    fr_spaet = (ts.dayofweek.values == 4) & (ts.hour.values >= 12)
    out = []; i = 220
    while i < n - 1:
        s = sig[i]
        if not s: i += 1; continue
        if variante == 'V2' and fr_spaet[i + 1]: i += 1; continue
        a = atr[i]; R, j, we = trade(h, l, o, c, wochenende_vor, s, i + 1, a, n, variante == 'V1')
        if R is None: break
        out.append(dict(t=ts[i], R=R - 0.20 / (1.5 * a), we=we)); i = max(j, i + 1)
    return pd.DataFrame(out)

def kz(R):
    R = np.asarray(R); cum = np.cumsum(R)
    return dict(n=len(R), treff=(R > 0).mean() * 100, oR=R.mean(), summe=R.sum(),
                t=R.mean() / R.std() * np.sqrt(len(R)) if len(R) > 2 else np.nan, dd=(cum - np.maximum.accumulate(cum)).min())

if __name__ == '__main__':
    ds = {'blackbull': gf.lade_bb('xauusd'), 'yahoo_gc': mm.lade_yahoo_gc()}
    if glob.glob('daten/duka/xauusd_h1_*.csv'): ds['dukascopy'] = gf.lade('xauusd')
    db = mm.lade_databento()
    if db is not None: ds['databento_gc'] = db
    abschn = {'blackbull': [(2020, 2022), (2023, 2026)], 'yahoo_gc': [(2024, 2026)],
              'dukascopy': [(2003, 2019), (2020, 2026)], 'databento_gc': [(2010, 2019), (2020, 2026)]}
    zeilen = []
    for name, d in ds.items():
        T = {v: lauf(d, v) for v in ('Basis', 'V1', 'V2')}
        for a, b in abschn[name]:
            sel = {v: x[(x.t.dt.year >= a) & (x.t.dt.year <= b)] for v, x in T.items()}
            B = sel['Basis']; we = B[B.we]
            # gepaart: Basis-Trades, die übers Wochenende gingen, gegen dieselben Signale in V1
            m = we.merge(sel['V1'][['t', 'R']], on='t', suffixes=('', '_v1'))
            diff = m.R_v1 - m.R
            z = dict(daten=name, abschnitt=f'{a}-{b}')
            for v in ('Basis', 'V1', 'V2'):
                k = kz(sel[v].R); z.update({f'{v}_n': k['n'], f'{v}_oR': k['oR'], f'{v}_sum': k['summe'], f'{v}_t': k['t'], f'{v}_dd': k['dd']})
            z.update(we_n=len(we), we_oR=we.R.mean(), we_v1_oR=m.R_v1.mean(), diff_oR=diff.mean(),
                     diff_t=diff.mean() / diff.std() * np.sqrt(len(diff)) if len(diff) > 2 else np.nan)
            zeilen.append(z)
    E = pd.DataFrame(zeilen); pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40)
    print(E.round(3).to_string(index=False))
