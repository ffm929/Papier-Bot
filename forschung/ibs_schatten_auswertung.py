"""Wöchentliche Auswertung des IBS-Schattentests (nas100_ibs_journal.csv, spx500_ibs_journal.csv; Kurse = Future).
Kosten: NAS 3 Punkte + 2 je Haltetag, S&P 0,7 + 0,5 je Haltetag. „Zusammen“ in % vom Einstiegspreis.
Nomans Regel: ≥ 20 abgeschlossene Trades UND PF > 1,2 nach Kosten. Aufruf im Repo-Root."""
import pandas as pd, numpy as np
KOST = {'NAS100': (3.0, 2.0, 'nas100_ibs_journal.csv'), 'S&P 500': (0.7, 0.5, 'spx500_ibs_journal.csv')}

def trades(datei, fix, tag):
    j = pd.read_csv(datei); out = []; offen = None
    for r in j.itertuples():
        if r.aktion == 'KAUF': offen = r
        elif r.aktion == 'VERKAUF' and offen is not None:
            tage = r.tage if pd.notna(r.tage) else np.busday_count(offen.datum, r.datum)
            brutto = r.preis - offen.preis; netto = brutto - fix - tag * tage
            out.append(dict(ein=offen.datum, aus=r.datum, einst=offen.preis, brutto=brutto, netto=netto, tage=tage,
                            pct_b=100 * brutto / offen.preis, pct_n=100 * netto / offen.preis)); offen = None
    return pd.DataFrame(out, columns=['ein', 'aus', 'einst', 'brutto', 'netto', 'tage', 'pct_b', 'pct_n']), offen

def pf(x):
    g, v = x[x > 0].sum(), -x[x < 0].sum()
    return np.inf if v == 0 and g > 0 else (g / v if v > 0 else float('nan'))

def zeile(name, T, sp_b, sp_n):
    if T.empty: return f'{name}: 0 abgeschlossene Trades'
    return (f'{name}: {len(T)} Trades, Treffer {100*(T[sp_b]>0).mean():.0f} % (nach Kosten {100*(T[sp_n]>0).mean():.0f} %), '
            f'PF {pf(T[sp_b]):.2f} / nach Kosten {pf(T[sp_n]):.2f}, Ø Haltedauer {T.tage.mean():.1f} Tage')

if __name__ == '__main__':
    alle = []
    for name, (fix, tag, datei) in KOST.items():
        T, offen = trades(datei, fix, tag); alle.append(T)
        print(zeile(name, T, 'brutto', 'netto'))
        if offen is not None: print(f'  offen: KAUF {offen.datum} @ {offen.preis} (IBS {offen.ibs})')
    Z = pd.concat(alle)
    print(zeile('Zusammen (%)', Z, 'pct_b', 'pct_n'))
    ok = len(Z) >= 20 and pf(Z.pct_n) > 1.2
    print('Regel ≥ 20 Trades & PF > 1,2 nach Kosten:', 'ERFÜLLT' if ok else f'nicht erfüllt ({len(Z)}/20 Trades)')
