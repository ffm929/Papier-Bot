# Gold: COT-Positionierung als Signal und als Filter fuer den Gold-Bot – 29.11.2026
# COT-Stichtag Dienstag, veroeffentlicht Freitag 15:30 New York -> nutzbar ab Freitagsschluss (bzw. ab Montag fuer den Bot).
import pandas as pd, numpy as np, warnings, sys
warnings.filterwarnings('ignore'); sys.argv = ['x']

L = pd.read_csv('daten/gold_extra/cot_legacy_gold.csv', low_memory=False)
L['t'] = pd.to_datetime(L['As of Date in Form YYYY-MM-DD'])
L = L.sort_values('t').drop_duplicates('t')
L['spec_netto'] = (L['Noncommercial Positions-Long (All)'] - L['Noncommercial Positions-Short (All)']) / L['Open Interest (All)']
D = pd.read_csv('daten/gold_extra/cot_disagg_gold.csv', low_memory=False)
D['t'] = pd.to_datetime(D['Report_Date_as_YYYY-MM-DD'])
D = D.sort_values('t').drop_duplicates('t')
D['mm_netto'] = (D['M_Money_Positions_Long_All'] - D['M_Money_Positions_Short_All']) / D['Open_Interest_All']
C = L.set_index('t')[['spec_netto']].join(D.set_index('t')[['mm_netto']], how='left')
C['verfuegbar'] = C.index + pd.Timedelta(days=3)          # Freitag der Veroeffentlichung

g = pd.read_csv('daten/yahoo/gold_f_d1.csv'); g['t'] = pd.to_datetime(g.datum); g = g.set_index('t').close.astype(float)
W = g.resample('W-FRI').last().dropna().to_frame('c')
W['r1'] = W.c.shift(-1) / W.c - 1; W['r4'] = W.c.shift(-4) / W.c - 1
for col in ('spec_netto', 'mm_netto'):
    s = C.set_index('verfuegbar')[col].reindex(W.index, method='ffill', tolerance=pd.Timedelta(days=6))
    W[col] = s
    W[col + '_z'] = (s - s.rolling(156, min_periods=52).mean()) / s.rolling(156, min_periods=52).std()
    W[col + '_d'] = s.diff()
W = W.dropna(subset=['r1'])


def tt(x):
    x = x.dropna(); return x.mean() / x.std() * np.sqrt(len(x)) if len(x) > 10 and x.std() > 0 else np.nan


print('1) COT als Signal fuer Gold (Wochenbasis, Gold-Future-Tageskurse ab 2000)')
for col in ('spec_netto_z', 'mm_netto_z', 'spec_netto_d', 'mm_netto_d'):
    for lab, sel in (('2001-2013', W.index.year <= 2013), ('2014-2026', W.index.year >= 2014)):
        X = W[sel].dropna(subset=[col])
        if len(X) < 50:
            continue
        hi, lo = X[X[col] >= X[col].quantile(0.8)], X[X[col] <= X[col].quantile(0.2)]
        # Strategie: Long wenn Wert hoch (Trend) / Short wenn niedrig; Contrarian = Vorzeichen umgekehrt
        r = pd.concat([hi.r1, -lo.r1])
        print(f'   {col:14s} {lab}: oberes 20 % -> Folgewoche {hi.r1.mean()*100:+.2f} % (4 W {hi.r4.mean()*100:+.2f} %) | '
              f'unteres 20 % -> {lo.r1.mean()*100:+.2f} % (4 W {lo.r4.mean()*100:+.2f} %) | "mit dem Strom" t {tt(r):+.2f}')

print('\n2) COT als Filter fuer den Gold-Bot (v1.06, Dukascopy 2003-2026)')
exec(open('forschung/gold_merkmale_scan.py').read().split("if __name__ == '__main__':")[0])
duka = gf.lade('xauusd'); T = trades(duka)
ts = duka.t.iloc[T.i].dt.tz_convert(None).dt.normalize().values
for col in ('spec_netto_z', 'mm_netto_z', 'spec_netto_d', 'mm_netto_d'):
    s = C.set_index('verfuegbar')[col.replace('_z', '').replace('_d', '')]
    if col.endswith('_z'):
        s = (s - s.rolling(156, min_periods=52).mean()) / s.rolling(156, min_periods=52).std()
    else:
        s = s.diff()
    v = s.reindex(pd.DatetimeIndex(ts) - pd.Timedelta(days=1), method='ffill').values * T.s.values   # in Trade-Richtung
    X = T.assign(v=v, jahr=duka.t.iloc[T.i].dt.year.values).dropna(subset=['v'])
    out = []
    for lab, sel in (('A 03-14', X.jahr <= 2014), ('B 15-26', X.jahr >= 2015)):
        Y = X[sel]
        if len(Y) < 60:
            out.append(f'{lab}: zu wenig'); continue
        q = Y.v.quantile([1/3, 2/3]).values; a, b = Y.R[Y.v >= q[1]], Y.R[Y.v <= q[0]]
        t2 = (a.mean() - b.mean()) / np.sqrt(a.var()/len(a) + b.var()/len(b))
        out.append(f'{lab}: Spekulanten schon in Richtung Ø {a.mean():+.3f} R / dagegen Ø {b.mean():+.3f} R, t {t2:+.2f}')
    print(f'   {col:14s} ' + ' | '.join(out))
