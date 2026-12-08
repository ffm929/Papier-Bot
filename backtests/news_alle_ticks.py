"""
News-Bot EURUSD – Tick-Analyse fuer alle Termine (ticks4/<TYP>_<DATUM>_<HHMM>.csv, MT5-Serverzeit).

Je Termin und Verzoegerung d Sekunden:
  A  Ueberraschungs-Richtung (nur Zahlen-Termine, |Score| >= 1)
  B  Preis-Richtung: Richtung der Mitte-Bewegung von T bis T+d (fuer alle, auch FOMC/EZB)
  Einstieg zum echten Ask/Bid + 0,5 Pip, Ausstieg nach 60 s bzw. 300 s zum echten Bid/Ask.
Aufruf: python news_alle_ticks.py <ticks4-Ordner> news_kalender_alle.csv
"""
import sys
import os
import glob
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from news_alle_m1 import termine  # noqa: E402

PIP = 0.0001
SLIP = 0.5 * PIP
VERZ = [1, 2, 3, 5, 10, 30]
HALT = [60, 300]


def main(ordner, kalp):
    kal = pd.read_csv(kalp, parse_dates=["server"])
    te = termine(kal).set_index("server")
    rows = []
    for f in sorted(glob.glob(os.path.join(ordner, "*.csv"))):
        name = os.path.basename(f)[:-4]
        typ, tag, hm = name.rsplit("_", 2)
        T = pd.Timestamp(f"{tag} {hm[:2]}:{hm[2:]}")
        if T not in te.index:
            continue
        score = te.loc[T, "score"]
        t = pd.read_csv(f, parse_dates=["zeit"]).sort_values("zeit")
        vor = t[t.zeit < T]
        if vor.empty or t.zeit.max() < T + pd.Timedelta(seconds=400):
            continue
        mv = (vor.bid.iloc[-1] + vor.ask.iloc[-1]) / 2
        r = {"typ": typ, "server": T, "score": round(score, 2)}
        nach = t[t.zeit <= T + pd.Timedelta(seconds=300)].iloc[-1]
        r["bew300"] = abs((nach.bid + nach.ask) / 2 - mv) / PIP
        rs = -1 if score > 0 else (1 if score < 0 else 0)
        for d in VERZ:
            e = t[t.zeit >= T + pd.Timedelta(seconds=d)]
            if e.empty:
                continue
            e = e.iloc[0]
            mitte = (e.bid + e.ask) / 2
            rp = np.sign(mitte - mv) or 0
            r[f"spread{d}"] = (e.ask - e.bid) / PIP
            for art, rich in (("ueb", rs if abs(score) >= 1 else 0), ("preis", rp)):
                if not rich:
                    continue
                ein = (e.ask + SLIP) if rich > 0 else (e.bid - SLIP)
                for h in HALT:
                    a = t[t.zeit <= e.zeit + pd.Timedelta(seconds=h)].iloc[-1]
                    aus = a.bid if rich > 0 else a.ask
                    r[f"{art}_d{d}_h{h}"] = (aus - ein) * rich / PIP
        rows.append(r)
    df = pd.DataFrame(rows)
    df.to_csv("news_alle_ticks.csv", index=False)
    df["jahr"] = df.server.dt.year
    pd.set_option("display.width", 250)
    print(f"Termine mit Ticks: {len(df)}, {df.server.min():%Y-%m} bis {df.server.max():%Y-%m}")
    for art in ("ueb", "preis"):
        print(f"\n=== {'Ueberraschungs-Richtung (|Score|>=1)' if art == 'ueb' else 'Preis-Richtung (mit der ersten Bewegung)'}"
              f" – Ø Pips nach Spread+0,5 Slippage, 60 s halten ===")
        cols = [f"{art}_d{d}_h60" for d in VERZ]
        t = df.groupby("typ")[cols].mean()
        t.columns = [f"{d}s" for d in VERZ]
        t.insert(0, "n", df.groupby("typ")[cols[2]].count())
        t["Bew_5min"] = df.groupby("typ").bew300.mean()
        print(t.round(1).sort_values("Bew_5min", ascending=False).to_string())
        print("alle:", {f"{d}s": round(df[f'{art}_d{d}_h60'].mean(), 2) for d in VERZ},
              "n =", df[f"{art}_d3_h60"].count())
        j = df.groupby("jahr")[[f"{art}_d2_h60", f"{art}_d5_h60"]].mean().round(1)
        print("nach Jahr (Einstieg 2 s / 5 s):", j.to_dict("index"))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
