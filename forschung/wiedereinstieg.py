"""Hypothese aus MAE/MFE 05.12.2026: ~19 % der Stop-Trades erreichen innerhalb der 24 h doch noch das Teilziel
(Ausschüttel-Bewegung). Regel (fest, vorab definiert, nicht optimiert – 1 Variante):
Nach einem vollen Stop (−1 R) EIN Wiedereinstieg, wenn innerhalb der ursprünglichen 24 h ab Einstieg
eine H1-Kerze wieder jenseits des ursprünglichen Einstiegskurses schließt (long: Close > e).
Einstieg Eröffnung der Folgekerze, Stop 1,5 ATR (ATR des Signals), Teil 33 % bei +2,5 ATR, danach Stop auf Einstieg,
Ziel 4 ATR, Zeitstopp 24 h, Kosten 0,20 $. Bewertung: Wiedereinstiegs-Trades allein (Ø R, t) und Bot + Wiedereinstieg
(Wiedereinstieg blockiert neue Signale, solange offen).
Aufruf im Repo-Root: python3 forschung/wiedereinstieg.py  (nutzt Dukascopy/Databento automatisch, wenn lokal vorhanden)"""
import glob, numpy as np, pandas as pd, importlib.util, warnings; warnings.filterwarnings('ignore')
spec = importlib.util.spec_from_file_location('gf', 'gold_forschung.py'); gf = importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)
spec2 = importlib.util.spec_from_file_location('mm', 'forschung/mae_mfe.py'); mm = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(mm)
spec3 = importlib.util.spec_from_file_location('ga', 'forschung/gold_ausstieg.py'); ga = importlib.util.module_from_spec(spec3); spec3.loader.exec_module(ga)

def trade(h, l, o, t, s, k, a, n):
    """Trade ab Eröffnung Kerze k; liefert (R vor Kosten, Ausstiegsindex, Art)"""
    e = o[k]; r1 = 1.5 * a; sl, tp, pt = e - s * r1, e + s * 4 * a, e + s * 2.5 * a; t0 = t[k]; part = False; f = 1/3
    for j in range(k, n):
        if (t[j] - t0) / np.timedelta64(1, 'h') >= 24:
            rest = (o[j] - e) * s / r1; return ((f * 2.5 / 1.5 + (1 - f) * rest) if part else rest), j, 'Zeitstopp'
        stop = e if part else sl
        if (s == 1 and l[j] <= stop) or (s == -1 and h[j] >= stop):
            return ((f * 2.5 / 1.5) if part else -1.0), j, ('Teil + Einstieg' if part else 'Stop')
        if not part and ((s == 1 and h[j] >= pt) or (s == -1 and l[j] <= pt)): part = True
        if (s == 1 and h[j] >= tp) or (s == -1 and l[j] <= tp):
            return ((f * 2.5 / 1.5 + (1 - f) * 4 / 1.5) if part else 4 / 1.5), j, 'Ziel'
    return None, n - 1, 'offen'

def lauf(d, wieder=True):
    P = ga.vorbereiten(d); sig, atr = P['sig'], P['atr']; h, l, o = P['h'], P['l'], P['o']; c = d.close.values; t = P['t']
    n = len(d); i = 220; out = []
    while i < n - 1:
        s = sig[i]
        if not s: i += 1; continue
        a = atr[i]; e = o[i + 1]; R, j, art = trade(h, l, o, t, s, i + 1, a, n)
        if R is None: break
        out.append(dict(t=t[i], typ='Bot', R=R - 0.20 / (1.5 * a)))
        if wieder and art == 'Stop':
            t0 = t[i + 1]
            for m in range(j, n - 1):   # Schluss der Stop-Kerze zählt schon
                if (t[m] - t0) / np.timedelta64(1, 'h') >= 24: break
                if (s == 1 and c[m] > e) or (s == -1 and c[m] < e):
                    R2, j2, art2 = trade(h, l, o, t, s, m + 1, a, n)
                    if R2 is not None:
                        out.append(dict(t=t[m], typ='Wieder', R=R2 - 0.20 / (1.5 * a))); j = j2
                    break
        i = j + 1
    T = pd.DataFrame(out); T['jahr'] = pd.to_datetime(T.t).dt.year; return T

def kz(R):
    R = np.asarray(R); 
    if len(R) < 2: return f'{len(R)} Tr.'
    cum = np.cumsum(R); dd = (cum - np.maximum.accumulate(cum)).min()
    return f'{len(R)} Tr., Treffer {100*(R>0).mean():.0f} %, Ø {R.mean():+.3f} R, Σ {R.sum():+.1f} R, t {R.mean()/R.std(ddof=1)*np.sqrt(len(R)):+.2f}, DD {dd:.1f} R'

if __name__ == '__main__':
    ds = {'BlackBull': gf.lade_bb('xauusd'), 'Yahoo-GC': mm.lade_yahoo_gc()}
    if glob.glob('daten/duka/xauusd_h1_*.csv'): ds['Dukascopy'] = gf.lade('xauusd')
    db = mm.lade_databento()
    if db is not None: ds['Databento-GC'] = db
    abschnitte = {'BlackBull': [(2020, 2022), (2023, 2026)], 'Yahoo-GC': [(2024, 2026)],
                  'Dukascopy': [(2003, 2019), (2020, 2026)], 'Databento-GC': [(2010, 2019), (2020, 2026)]}
    for k, d in ds.items():
        B = lauf(d, False); W = lauf(d, True)
        for a, b in abschnitte[k]:
            sel = lambda T: T[(T.jahr >= a) & (T.jahr <= b)]
            print(f'\n{k} {a}–{b}')
            print('  v1.06 allein      :', kz(sel(B).R))
            print('  nur Wiedereinstiege:', kz(sel(W)[sel(W).typ == "Wieder"].R))
            print('  v1.06 + Wieder    :', kz(sel(W).R))
