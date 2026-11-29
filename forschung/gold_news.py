# Gold: Ereignisstudie Wirtschaftsnachrichten (Dukascopy H1 2003-2026, Gegenprobe BlackBull 2020-2026) – 29.11.2026
# Je Termin-Typ: Volatilitaet, Drift davor, Reaktion folgen/faden, Tag danach, Tagesrendite.
import pandas as pd, numpy as np, warnings, sys, os
warnings.filterwarnings('ignore'); sys.argv = ['x']
import gold_forschung as gf

ET = 'America/New_York'


def termine():
    T = []
    f = 'daten/gold_extra/termine_fomc.csv'
    if os.path.exists(f):
        for d in pd.read_csv(f, dtype=str).datum:
            dt = pd.Timestamp(d)
            T.append(('FOMC', dt + pd.Timedelta(hours=14, minutes=15 if dt.year < 2013 else 0)))
    f = 'daten/gold_extra/termine_alfred.csv'
    zeiten = {'NFP': (8, 30), 'CPI': (8, 30), 'PPI': (8, 30), 'Arbeitslosenantraege': (8, 30), 'Einzelhandel': (8, 30),
              'BIP': (8, 30), 'PCE': (8, 30), 'ISM': (10, 0), 'Industrieproduktion': (9, 15)}
    alfred = set()
    if os.path.exists(f):
        for typ, d in pd.read_csv(f, dtype=str).itertuples(index=False):
            dt = pd.Timestamp(d)
            if dt.dayofweek < 5:
                hh, mm = zeiten[typ]; T.append((typ, dt + pd.Timedelta(hours=hh, minutes=mm))); alfred.add(typ)
    # Regelbasierte Ersatz-Termine, falls ALFRED fehlt
    tage = pd.bdate_range('2003-01-01', '2026-11-30')
    if 'Arbeitslosenantraege' not in alfred:
        T += [('Arbeitslosenantraege', d + pd.Timedelta(hours=8, minutes=30)) for d in tage if d.dayofweek == 3]
    if 'NFP' not in alfred:
        erste_fr = pd.Series(tage[tage.dayofweek == 4]).groupby(lambda i: 0).apply(lambda s: s)  # Platzhalter
        fr = tage[tage.dayofweek == 4]; fr = pd.Series(fr, index=fr).groupby(fr.to_period('M')).first()
        T += [('NFP (1. Freitag, genaehert)', d + pd.Timedelta(hours=8, minutes=30)) for d in fr]
    if 'ISM' not in alfred:
        e = pd.Series(tage, index=tage).groupby(tage.to_period('M')).first()
        T += [('ISM (1. Werktag, genaehert)', d + pd.Timedelta(hours=10)) for d in e]
    E = pd.DataFrame(T, columns=['typ', 'et'])
    E['utc'] = E.et.dt.tz_localize(ET, nonexistent='shift_forward', ambiguous='NaT').dt.tz_convert('UTC')
    E['bar'] = E.utc.dt.floor('h')
    return E.dropna()


def studie(d, E, kosten=0.20, teile=(('A 03-14', 2003, 2014), ('B 15-26', 2015, 2026))):
    d = d.set_index('t'); c = d.close; o = d.open
    r = np.log(c).diff()
    absr = r.abs(); medh = absr.groupby(absr.index.hour).transform(lambda s: s.rolling(500, min_periods=100).median())
    idx = d.index; pos = pd.Series(np.arange(len(idx)), index=idx)
    zeilen = []
    for typ, g in E.groupby('typ'):
        rows = []
        for b in g.bar:
            if b not in pos.index:
                continue
            i = pos[b]
            if i < 30 or i + 30 >= len(idx):
                continue
            ev = np.log(c.iloc[i] / o.iloc[i])                       # Reaktion in der Termin-Stunde
            s = np.sign(ev)
            rows.append(dict(jahr=b.year, vol=absr.iloc[i] / medh.iloc[i] if medh.iloc[i] > 0 else np.nan,
                             vorher=np.log(c.iloc[i - 1] / c.iloc[i - 25]),
                             folge4=s * np.log(c.iloc[i + 4] / c.iloc[i]) - kosten / c.iloc[i],
                             folge24=s * np.log(c.iloc[i + 24] / c.iloc[i]) - kosten / c.iloc[i],
                             tag=np.log(c.iloc[i + 8] / c.iloc[i - 16]),
                             danach=np.log(c.iloc[min(i + 48, len(c) - 1)] / c.iloc[i + 24])))
        R = pd.DataFrame(rows)
        if len(R) < 30:
            continue
        z = {'Termin': typ, 'n': len(R)}
        for lab, j0, j1 in teile:
            X = R[(R.jahr >= j0) & (R.jahr <= j1)]
            if len(X) < 20:
                continue
            tt = lambda x: x.mean() / x.std() * np.sqrt(len(x)) if x.std() > 0 else np.nan
            z[f'{lab} Vol x'] = X.vol.median()
            z[f'{lab} vorher bp (t)'] = f'{X.vorher.mean()*1e4:+.0f} ({tt(X.vorher):+.1f})'
            z[f'{lab} folgen 4h bp (t)'] = f'{X.folge4.mean()*1e4:+.0f} ({tt(X.folge4):+.1f})'
            z[f'{lab} folgen 24h bp (t)'] = f'{X.folge24.mean()*1e4:+.0f} ({tt(X.folge24):+.1f})'
            z[f'{lab} Tag bp (t)'] = f'{X.tag.mean()*1e4:+.0f} ({tt(X.tag):+.1f})'
            z[f'{lab} Folgetag bp (t)'] = f'{X.danach.mean()*1e4:+.0f} ({tt(X.danach):+.1f})'
        zeilen.append(z)
    return pd.DataFrame(zeilen)


if __name__ == '__main__':
    E = termine()
    print('Termine:', E.groupby('typ').size().to_dict())
    pd.set_option('display.width', 300); pd.set_option('display.max_columns', 30)
    duka = gf.lade('xauusd')
    S = studie(duka, E)
    for lab in ('A 03-14', 'B 15-26'):
        cols = ['Termin', 'n'] + [c for c in S.columns if c.startswith(lab)]
        print(f'\n=== Dukascopy {lab} ===  (Vol x = Bewegung der Termin-Stunde / normale Stunde; "folgen" = Richtung der Termin-Stunde, nach 0,20 $ Kosten)')
        print(S[cols].to_string(index=False))
    bb = gf.lade_bb('xauusd')
    S2 = studie(bb, E, teile=(('C 20-26', 2020, 2026),))
    print('\n=== BlackBull 2020-26 (Gegenprobe) ===')
    print(S2.to_string(index=False))
