"""
News-Bot EURUSD – Tick-Analyse: wie viel Bewegung ist nach X Sekunden noch uebrig?

Eingang: ticks3/<EVENT>_<DATUM>.csv (zeit in MT5-Serverzeit, bid, ask) aus ticks_holen.py,
         news_kalender_usd.csv + Score-Berechnung aus news_surprise_backtest.py.
Meldung 08:30 New York = 15:30 Serverzeit.

Je Termin und Verzoegerung d (Sekunden nach der Meldung):
  Einstieg zum Ask (Kauf) bzw. Bid (Verkauf) am ersten Tick ab Meldung + d, in Ueberraschungsrichtung,
  dazu Slippage-Annahme 0,5 Pip.
  Ausstieg zum Bid/Ask nach H = 30 s, 60 s, 120 s, 300 s.
  Ergebnis in Pips nach Spread. Ausserdem Spread im Moment des Einstiegs.
Aufruf: python news_tick_analyse.py <ordner ticks2> news_kalender_usd.csv
"""
import sys
import os
import glob
import numpy as np
import pandas as pd
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from news_surprise_backtest import scores  # noqa: E402

PIP = 0.0001
NY = ZoneInfo("America/New_York")
VERZ = [0, 1, 2, 3, 5, 10, 20, 30, 60]
HALTEN = [30, 60, 120, 300]
SLIP = 0.5 * PIP


def meldung_utc(tag):
    # MT5-Serverzeit (NY-Close-Zeitzone): 08:30 New York ist ganzjaehrig 15:30
    return pd.Timestamp(f"{tag} 15:30")


def main(ordner, kal_pfad):
    kal = pd.read_csv(kal_pfad, parse_dates=["datum"])
    sc = scores(kal)
    sc["tag"] = sc.datum.dt.strftime("%Y-%m-%d")
    sc = sc.set_index(["event", "tag"])
    zeilen = []
    for f in sorted(glob.glob(os.path.join(ordner, "*.csv"))):
        ev, tag = os.path.basename(f)[:-4].split("_")
        if (ev, tag) not in sc.index:
            continue
        s = sc.loc[(ev, tag), "score"]
        if s == 0:
            continue
        rich = -1 if s > 0 else 1
        t = pd.read_csv(f, parse_dates=["zeit"]).sort_values("zeit")
        m = meldung_utc(tag)
        vor = t[t.zeit < m]
        if vor.empty or t.zeit.max() < m + pd.Timedelta(seconds=300):
            continue
        mitte_vor = (vor.bid.iloc[-1] + vor.ask.iloc[-1]) / 2
        spread_vor = (vor.ask.iloc[-1] - vor.bid.iloc[-1]) / PIP
        r = {"event": ev, "tag": tag, "score": round(s, 2), "spread_vor": round(spread_vor, 1)}
        # Gesamtbewegung (Mitte) bis 300 s
        nach = t[t.zeit <= m + pd.Timedelta(seconds=300)].iloc[-1]
        r["bew_300s"] = round(((nach.bid + nach.ask) / 2 - mitte_vor) * rich / PIP, 1)
        for d in VERZ:
            e = t[t.zeit >= m + pd.Timedelta(seconds=d)]
            if e.empty:
                continue
            e = e.iloc[0]
            ein = (e.ask + SLIP) if rich > 0 else (e.bid - SLIP)
            r[f"spread_{d}s"] = round((e.ask - e.bid) / PIP, 1)
            r[f"schon_{d}s"] = round(((e.bid + e.ask) / 2 - mitte_vor) * rich / PIP, 1)
            for h in HALTEN:
                a = t[t.zeit <= e.zeit + pd.Timedelta(seconds=h)].iloc[-1]
                aus = a.bid if rich > 0 else a.ask
                r[f"d{d}_h{h}"] = round((aus - ein) * rich / PIP, 1)
        zeilen.append(r)
    df = pd.DataFrame(zeilen)
    df.to_csv("news_tick_ergebnis.csv", index=False)
    pd.set_option("display.width", 220)
    print(f"Termine mit Ticks: {len(df)}  (NFP {sum(df.event == 'NFP')}, CPI {sum(df.event == 'CPI')}), "
          f"{df.tag.min()} bis {df.tag.max()}")
    for name, g in [("alle", df), ("|Score|>=1", df[df.score.abs() >= 1]), ("|Score|>=1.5", df[df.score.abs() >= 1.5])]:
        print(f"\n=== {name}: n={len(g)}, Bewegung bis 5 Min Ø {g.bew_300s.mean():.1f} Pips ===")
        tab = []
        for d in VERZ:
            z = {"verz_s": d, "schon_gelaufen": round(g[f"schon_{d}s"].mean(), 1),
                 "spread": round(g[f"spread_{d}s"].median(), 1)}
            for h in HALTEN:
                v = g[f"d{d}_h{h}"].dropna()
                z[f"Ø_{h}s"] = round(v.mean(), 1)
                z[f"tr_{h}s"] = f"{(v > 0).mean() * 100:.0f}%"
            tab.append(z)
        print(pd.DataFrame(tab).to_string(index=False))
        for ev, gg in g.groupby("event"):
            print(f"  {ev}: n={len(gg)}, Ø Pips Einstieg 2 s / halten 60 s: {gg['d2_h60'].mean():.1f}, "
                  f"Einstieg 5 s / 60 s: {gg['d5_h60'].mean():.1f}, Einstieg 10 s / 60 s: {gg['d10_h60'].mean():.1f}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
