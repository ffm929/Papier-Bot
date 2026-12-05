"""MAE/MFE aller v1.06-Trades (monatliche Trade-Analyse, 2b(b)).
Datenquellen: BlackBull-MT5 (daten/blackbull), Yahoo GC-Future H1 (daten/yahoo/gold_f_h1.csv, ab 07/2024),
optional Dukascopy (daten/duka) und Databento GC (daten/databento/gc_h1.csv), wenn lokal vorhanden.
MAE/MFE in R (1 R = 1,5 ATR), gemessen (a) während des echten Trades bis zum Ausstieg und
(b) über volle 24 Std. ab Einstieg (ohne Ausstieg) – zeigt, was nach dem Stop noch passiert wäre.
Aufruf im Repo-Root: python3 forschung/mae_mfe.py"""
import os, glob, numpy as np, pandas as pd, importlib.util, warnings; warnings.filterwarnings('ignore')
spec = importlib.util.spec_from_file_location('gf', 'gold_forschung.py'); gf = importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)

def lade_yahoo_gc():
    d = pd.read_csv('daten/yahoo/gold_f_h1.csv'); d['t'] = pd.to_datetime(d.zeit_utc, utc=True)
    return d[d.volume > 0].reset_index(drop=True)

def lade_databento():
    p = 'daten/databento/gc_h1.csv'
    if not os.path.exists(p): return None
    d = pd.read_csv(p); col = [c for c in d.columns if 'ts' in c or 'zeit' in c or c == 't'][0]
    d['t'] = pd.to_datetime(d[col], utc=True); return d[d.volume > 0].reset_index(drop=True)

def mae_mfe(d, T):
    h, l, o = d.high.values, d.low.values, d.open.values; t = d.t.values; rows = []
    for r in T[~T.offen].itertuples():
        i, s, e, a = r.i, r.dir, r.einstieg, r.atr; R1 = 1.5 * a; t0 = t[i + 1]
        mfe24 = mae24 = 0.0; tmfe = 0
        for j in range(i + 1, len(d)):
            std = (t[j] - t0) / np.timedelta64(1, 'h')
            if std >= 24: break
            fav = ((h[j] - e) if s == 1 else (e - l[j])) / R1; adv = ((e - l[j]) if s == 1 else (h[j] - e)) / R1
            if fav > mfe24: mfe24, tmfe = fav, std
            mae24 = max(mae24, adv)
        rows.append(dict(t=r.t, dir=s, R=r.R, art=r.art, mfe24=mfe24, mae24=mae24, std_mfe=tmfe, jahr=r.jahr))
    return pd.DataFrame(rows)

def trade_pfad(d, T):
    """MAE/MFE nur bis zum echten Ausstieg (Stop/Ziel/Zeitstopp nach v1.06-Logik)"""
    h, l, o = d.high.values, d.low.values, d.open.values; t = d.t.values; out = []
    for r in T[~T.offen].itertuples():
        i, s, e, a = r.i, r.dir, r.einstieg, r.atr; R1 = 1.5 * a; t0 = t[i + 1]
        sl = e - s * R1; part = False; mfe = mae = 0.0
        for j in range(i + 1, len(d)):
            if (t[j] - t0) / np.timedelta64(1, 'h') >= 24: break
            fav = ((h[j] - e) if s == 1 else (e - l[j])) / R1; adv = ((e - l[j]) if s == 1 else (h[j] - e)) / R1
            stop = e if part else sl
            hit_stop = (s == 1 and l[j] <= stop) or (s == -1 and h[j] >= stop)
            mae = max(mae, adv)
            if hit_stop: break
            mfe = max(mfe, fav)
            if not part and fav >= 2.5 / 1.5: part = True
            if fav >= 4 / 1.5: break
        out.append(dict(mfe=mfe, mae=min(mae, 1.0)))
    return pd.DataFrame(out)

def auswertung(name, d):
    T = gf.bot_trades(d); M = mae_mfe(d, T); P = trade_pfad(d, T); M = pd.concat([M, P], axis=1)
    M.to_csv(f'forschung/mae_mfe_{name}.csv', index=False)
    W, L = M[M.R > 0], M[M.R <= 0]; S = M[M.art == 'Stop']
    print(f'\n=== {name}: {len(M)} Trades {M.t.min():%Y-%m}–{M.t.max():%Y-%m}, Treffer {100*(M.R>0).mean():.0f} %, Ø R {M.R.mean():+.3f}')
    q = lambda x: ' / '.join(f'{v:.2f}' for v in x.quantile([.25, .5, .75]))
    print(f'MFE im Trade (R) Q25/Med/Q75: alle {q(M.mfe)} | Gewinner {q(W.mfe)} | Verlierer {q(L.mfe)}')
    print(f'MAE im Trade (R) Q25/Med/Q75: alle {q(M.mae)} | Gewinner {q(W.mae)} | Verlierer {q(L.mae)}')
    print('Anteil Trades, die im Trade mind. x R Gewinn zeigten:', ', '.join(f'{x}R {100*(M.mfe>=x).mean():.0f} %' for x in (0.5, 1.0, 1.33, 1.67, 2.0, 2.67)))
    print(f'Stop-Trades ({len(S)}): vorher ≥ +0,5 R gesehen {100*(S.mfe>=.5).mean():.0f} %, ≥ +1 R {100*(S.mfe>=1).mean():.0f} %')
    print(f'Stop-Trades: in 24 h danach doch ≥ +1,67 R (Teilziel) erreicht {100*(S.mfe24>=2.5/1.5).mean():.0f} %, ≥ +2,67 R (Ziel) {100*(S.mfe24>=4/1.5).mean():.0f} %')
    print(f'Gewinner (R>0, {len(W)}): MAE < 0,33 R {100*(W.mae<1/3).mean():.0f} %, < 0,5 R {100*(W.mae<.5).mean():.0f} %, < 0,67 R {100*(W.mae<2/3).mean():.0f} %')
    print(f'Stunde des 24-h-MFE (Median): alle {M.std_mfe.median():.0f} h, Gewinner {W.std_mfe.median():.0f} h')
    print('Ergebnisarten:', M.art.value_counts().to_dict())
    zs = M[M.art == 'Zeitstopp']
    if len(zs): print(f'Zeitstopp ({len(zs)}): Ø R {zs.R.mean():+.3f}, MFE Median {zs.mfe.median():.2f} R')
    return M

if __name__ == '__main__':
    ds = {'blackbull': gf.lade_bb('xauusd'), 'yahoo_gc': lade_yahoo_gc()}
    if glob.glob('daten/duka/xauusd_h1_*.csv'): ds['dukascopy'] = gf.lade('xauusd')
    db = lade_databento()
    if db is not None: ds['databento_gc'] = db
    print('Datenquellen:', ', '.join(ds), '(Dukascopy/Databento nur, wenn lokal vorhanden)')
    for k, d in ds.items(): auswertung(k, d)
