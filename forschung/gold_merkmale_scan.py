# Gold-Bot v1.06: breiter Merkmals-Scan (neue Dimensionen) – 29.11.2026
# Trades: v1.06-Regeln, Sofort-Einstieg. Daten: Dukascopy 2003–2026 (A = 2003–2014, B = 2015–2026), Gegenprobe BlackBull 2020–2026 (C).
# Merkmale nur aus Informationen, die zum Signalzeitpunkt bekannt sind (Tagesdaten: letzter ABGESCHLOSSENER Tag).
import pandas as pd, numpy as np, warnings, sys
warnings.filterwarnings('ignore')
sys.argv = ['x']
exec(open('forschung/gold_ausstieg.py').read().split('def sim(')[0])          # gf, vorbereiten
src = open('forschung/sniper_multi.py').read()
SL, TP, ZEIT, F, K, COST = 1.5, 4.0, 24, 1/3, 2.5, 0.20
exec('def trade' + src.split('def trade')[1].split('def lauf')[0])


def tages(name):
    d = pd.read_csv(f'daten/yahoo/{name}_d1.csv'); d['t'] = pd.to_datetime(d.datum).dt.tz_localize('UTC')
    return d.set_index('t').close.astype(float).dropna()


Y = {k: tages(v) for k, v in dict(vix='vix', spx='spx', silber='silber_f', oel='oel_f', zins='us10y', jpy='usdjpy', btc='btc').items()}


def trades(d):
    P = vorbereiten(d); sig = P['sig']; n = len(sig); out = []; frei = 0
    for i in range(220, n - 30):
        if not sig[i] or i < frei:
            continue
        r = trade(P, i, 0, 1, 'fest')
        if r is None:
            continue
        j, R = r; frei = j + 1
        out.append((i, int(sig[i]), float(np.ravel(R)[0])))
    return pd.DataFrame(out, columns=['i', 's', 'R'])


def merkmale(d, T):
    h, l, c, o, v = (d[k].values for k in ('high', 'low', 'close', 'open', 'volume'))
    t = d.t; pc = np.r_[c[0], c[:-1]]
    atr = pd.Series(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))).rolling(14).mean().values
    sma = pd.Series(c).rolling(200).mean().values
    ath = pd.Series(h).cummax().shift(1).values                       # Allzeithoch bis zur Vorkerze
    med = d.groupby(t.dt.hour).volume.transform(lambda s: s.rolling(20).median().shift(1)).values
    rv = v / med
    tag = t.dt.floor('D')
    D = d.assign(tag=tag).groupby('tag').agg(o=('open', 'first'), h=('high', 'max'), l=('low', 'min'), c=('close', 'last'))
    dclose = D.c.shift(1); drng = (D.h - D.l).shift(1)                # Vortag
    datr = (D.h - D.l).rolling(14).mean().shift(1)
    dopen = tag.map(D.o).values
    # Handelstage im Monat
    tage = pd.Series(D.index); mon = tage.dt.to_period('M')
    nr = tage.groupby(mon).cumcount().values; anz = tage.groupby(mon).transform('count').values
    tnr = pd.Series(nr, index=D.index); tvon_ende = pd.Series(anz - nr - 1, index=D.index)
    R = []
    for i, s, r in T.itertuples(index=False):
        ti = t.iloc[i]; dk = ti.floor('D'); m = {}
        m['s'] = s; m['R'] = r; m['jahr'] = ti.year
        # --- Zeit / Kalender ---
        m['Monatsanfang (1.–3. Handelstag)'] = tnr.get(dk, 99) <= 2
        m['Monatsende (letzte 3 Handelstage)'] = tvon_ende.get(dk, 99) <= 2
        m['Quartalsende (letzte 5 Tage Mär/Jun/Sep/Dez)'] = ti.month in (3, 6, 9, 12) and tvon_ende.get(dk, 99) <= 4
        m['GC-Rollphase (letzte 7 Tage Jan/Mär/Mai/Jul/Sep/Nov)'] = ti.month in (1, 3, 5, 7, 9, 11) and tvon_ende.get(dk, 99) <= 6
        m['Montag'] = ti.dayofweek == 0
        m['Freitag'] = ti.dayofweek == 4
        m['Zeitumstellungs-Lücke US/EU'] = ((ti.month == 3 and 8 <= ti.day <= 31 and not (ti.day >= 25 and ti.dayofweek == 6)) or
                                             (ti.month == 10 and ti.day >= 25) or (ti.month == 11 and ti.day <= 7)) and ti.year >= 2007
        # --- Zustand Gold ---
        m['nahe Allzeithoch (< 2 %)'] = c[i] >= 0.98 * ath[i]
        m['neues Allzeithoch (Long-Ausbruch darüber)'] = s == 1 and c[i] > ath[i]
        m['> 20 % unter Allzeithoch'] = c[i] < 0.8 * ath[i]
        m['Abstand SMA200 in Richtung (ATR)'] = s * (c[i] - sma[i]) / atr[i]
        m['5-Tage-Rendite in Richtung'] = s * (c[i] / c[max(0, i - 120)] - 1)
        m['20-Tage-Rendite in Richtung'] = s * (c[i] / c[max(0, i - 480)] - 1)
        m['Schlusslage Signalkerze (1 = am Extrem)'] = ((c[i] - l[i]) / (h[i] - l[i]) if s == 1 else (h[i] - c[i]) / (h[i] - l[i])) if h[i] > l[i] else np.nan
        m['Gegendocht Signalkerze (Anteil)'] = ((h[i] - c[i]) if s == 1 else (c[i] - l[i])) / (h[i] - l[i]) if h[i] > l[i] else np.nan
        m['Abstand Tageseröffnung in Richtung (ATR)'] = s * (c[i] - dopen[i]) / atr[i]
        m['Vortagesspanne / Tages-ATR'] = drng.get(dk, np.nan) / datr.get(dk, np.nan)
        m['Vortag in Richtung'] = s * (dclose.get(dk, np.nan) / D.c.shift(2).get(dk, np.nan) - 1)
        m['Volumenaufbau (Ø RVOL 3 Vorkerzen)'] = np.nanmean(rv[i - 3:i])
        m['RVOL Signalkerze'] = rv[i]
        m['Volumen fällt vor Ausbruch (RVOL Vorkerze < 0,8)'] = rv[i - 1] < 0.8
        # --- Cross-Asset (Vortag) ---
        def last(x, k=0):
            z = x[x.index < dk]
            return z.iloc[-1 - k] if len(z) > k else np.nan
        m['VIX > 20'] = last(Y['vix']) > 20
        m['VIX 5-Tage-Änderung in Richtung'] = s * (last(Y['vix']) / last(Y['vix'], 5) - 1)
        m['S&P Vortag in Richtung'] = s * (last(Y['spx']) / last(Y['spx'], 1) - 1)
        m['S&P über SMA200'] = last(Y['spx']) > Y['spx'][Y['spx'].index < dk].tail(200).mean()
        m['Silber 5 Tage stärker als Gold (in Richtung)'] = s * ((last(Y['silber']) / last(Y['silber'], 5) - 1) - (c[i] / c[max(0, i - 120)] - 1))
        m['Gold/Silber-Ratio z (1 J.) in Richtung'] = np.nan
        gsr = None
        m['Öl 5 Tage in Richtung'] = s * (last(Y['oel']) / last(Y['oel'], 5) - 1)
        m['US10Y 5 Tage in Richtung'] = s * (last(Y['zins']) - last(Y['zins'], 5))
        m['USDJPY 5 Tage in Richtung'] = s * (last(Y['jpy']) / last(Y['jpy'], 5) - 1)
        m['BTC 20 Tage in Richtung'] = s * (last(Y['btc']) / last(Y['btc'], 20) - 1) if dk.year >= 2015 else np.nan
        R.append(m)
    X = pd.DataFrame(R)
    # Gold/Silber-Ratio (Tagesbasis) separat
    g_d = D.c; sil = Y['silber'].reindex(g_d.index, method='ffill'); ratio = (g_d / sil)
    z = ((ratio - ratio.rolling(250).mean()) / ratio.rolling(250).std()).shift(1)
    X['Gold/Silber-Ratio z (1 J.) in Richtung'] = [s * z.get(t.iloc[i].floor('D'), np.nan) for i, s in zip(T.i, T.s)]
    return X


def tt(a, b):
    if len(a) < 15 or len(b) < 15:
        return np.nan
    return (a.mean() - b.mean()) / np.sqrt(a.var() / len(a) + b.var() / len(b))


def auswerten(X, teile):
    zeilen = []
    for col in X.columns:
        if col in ('s', 'R', 'jahr'):
            continue
        z = {'Merkmal': col}
        for lab, sel in teile:
            Y_ = X[sel(X)].dropna(subset=[col])
            if Y_[col].dtype == bool:
                a, b = Y_.R[Y_[col]], Y_.R[~Y_[col]]; z[f'{lab} n'] = int(Y_[col].sum())
            else:
                q = Y_[col].quantile([1 / 3, 2 / 3]).values
                a, b = Y_.R[Y_[col] >= q[1]], Y_.R[Y_[col] <= q[0]]; z[f'{lab} n'] = len(a)
            z[f'{lab} mit'] = a.mean(); z[f'{lab} ohne'] = b.mean(); z[f'{lab} t'] = tt(a, b)
        zeilen.append(z)
    return pd.DataFrame(zeilen)


if __name__ == '__main__':
    duka = gf.lade('xauusd'); bb = gf.lade_bb('xauusd')
    Td, Tb = trades(duka), trades(bb)
    Xd, Xb = merkmale(duka, Td), merkmale(bb, Tb)
    print(f'Trades Dukascopy {len(Xd)} (Ø {Xd.R.mean():+.3f} R), BlackBull {len(Xb)} (Ø {Xb.R.mean():+.3f} R)')
    E = auswerten(Xd, [('A', lambda x: x.jahr <= 2014), ('B', lambda x: x.jahr >= 2015)])
    Eb = auswerten(Xb, [('C', lambda x: x.jahr >= 2020)])
    E = E.merge(Eb, on='Merkmal')
    E['gleich'] = (np.sign(E['A t']) == np.sign(E['B t'])) & (np.sign(E['B t']) == np.sign(E['C t']))
    pd.set_option('display.width', 250); pd.set_option('display.max_rows', 100)
    cols = ['Merkmal', 'A n', 'A mit', 'A ohne', 'A t', 'B n', 'B mit', 'B ohne', 'B t', 'C n', 'C mit', 'C ohne', 'C t', 'gleich']
    print(E[cols].round(2).sort_values('B t').to_string(index=False))
    E.to_csv('/home/claude/mtf/gold_merkmale_scan.csv', index=False)
    print('\nKandidaten (|t| >= 2 in A UND B, gleiche Richtung, C gleiche Richtung):')
    k = E[(E['A t'].abs() >= 2) & (E['B t'].abs() >= 2) & E.gleich]
    print(k[cols].round(2).to_string(index=False) if len(k) else 'keine')
