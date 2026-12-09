"""
News-Bot EURUSD – Ueberraschungs-Backtest NFP + CPI.

Schritt 1  Ueberraschung messen
  Ueberraschung = Ist - Erwartung, normiert mit der typischen Ueberraschung der
  vorherigen 24 Termine (Median der absoluten Abweichung, nur Vergangenheit -> kein Blick in die Zukunft).
  NFP-Score = z(Jobs) + 0,5*z(Stundenlohn) - 0,5*z(Arbeitslosenquote)
  CPI-Score = z(Kern-CPI m/m) + 0,5*z(CPI m/m)
  Score > 0 = US-Zahl staerker als erwartet = USD stark = EURUSD faellt.

Schritt 2  Reaktion messen
  Pips von 15:29-Schluss (MT5-Serverzeit, = 08:29 New York) bis 15:30, 15:31, 15:35, 15:45, 16:00, 16:30,
  in Richtung der Ueberraschung gezaehlt. Getrennt nach Groesse der Ueberraschung.

Schritt 3  Handelsregeln (in Richtung der Ueberraschung, nur wenn |Score| >= Schwelle)
  A  Markt 15:31 (1 Minute Verzoegerung fuer den Kalender-Feed)
  B  Rueckl. 38: Limit beim Ruecklauf von 38 % der Bewegung 15:29->15:30, gueltig 15:31-15:35
  C  Rueckl. 50: wie B mit 50 %
  Stop/Ziel: S20/T60 (wie FOMC-Bot)  oder  Stop hinter dem Extrem der Gegenrichtung 15:30 + 2 Pips, Ziel 2R
  Zeitausstieg nach 60 Minuten.
  Kosten: Spread der Einstiegskerze; Markt +1,0 Pip Slippage, Limit 0; Stop +0,5 Pip.

Walk-Forward: Schwelle/Variante nur auf 2020-07..2023-12 waehlen, 2024-01..2026-11 blind.
Aufruf: python news_surprise_backtest.py EURUSD_M1.csv news_kalender_usd.csv
"""
import sys
import itertools
import numpy as np
import pandas as pd

PIP = 0.0001
GEWICHTE = {"NFP": {"NFP": 1.0, "AHE_MM": 0.5, "UNR": -0.5},
            "CPI": {"CORE_CPI_MM": 1.0, "CPI_MM": 0.5}}
FENSTER_Z = 24
HORIZONTE = [0, 1, 5, 15, 30, 60]  # Minuten nach 15:30 (0 = Schluss der 15:30-Kerze)


def lade_kurse(pfad):
    df = pd.read_csv(pfad, sep="\t")
    df.columns = [c.strip("<>").lower() for c in df.columns]
    df["t"] = pd.to_datetime(df["date"] + " " + df["time"], format="%Y.%m.%d %H:%M:%S")
    return df[["t", "open", "high", "low", "close", "spread"]].set_index("t").sort_index()


def scores(kal):
    kal = kal.sort_values("datum").copy()
    kal["ueb"] = kal["ist"] - kal["erwartung"]
    kal["z"] = np.nan
    for r, g in kal.groupby("reihe"):
        skala = g["ueb"].abs().shift(1).rolling(FENSTER_Z, min_periods=8).median()
        # Fallback fuer die ersten Termine: Median ueber alle bis dahin bekannten
        skala = skala.fillna(g["ueb"].abs().shift(1).expanding().median())
        # Mindestskala: eine Rundungsstufe (0,1 % bzw. 10K Jobs)
        mind = 10.0 if r == "NFP" else 0.1
        kal.loc[g.index, "z"] = g["ueb"] / skala.clip(lower=mind)
    out = []
    for ev, w in GEWICHTE.items():
        piv = kal[kal.reihe.isin(w)].pivot_table(index="datum", columns="reihe", values="z")
        piv = piv.dropna(subset=[list(w)[0]])
        s = sum(piv[c].fillna(0) * f for c, f in w.items())
        out.append(pd.DataFrame({"event": ev, "datum": piv.index, "score": s.values,
                                 "z_haupt": piv[list(w)[0]].values}))
    return pd.concat(out).dropna(subset=["score"])


def reaktion(x, tag, rich):
    vor = x.loc[f"{tag} 15:29", "close"]
    erg = {}
    for h in HORIZONTE:
        t = pd.Timestamp(f"{tag} 15:30") + pd.Timedelta(minutes=h)
        if t in x.index:
            erg[f"p{h}"] = round((x.loc[t, "close"] - vor) * rich / PIP, 1)
    return erg


def simuliere(x, tag, rich, einstieg, stopart):
    vor = x.loc[f"{tag} 15:29", "close"]
    k30 = x.loc[f"{tag} 15:30"]
    bew = (k30.close - vor) * rich  # Bewegung in Ueberraschungsrichtung
    t_start = pd.Timestamp(f"{tag} 15:31")
    if t_start not in x.index:
        return None
    spread = x.loc[t_start, "spread"] * 0.00001
    if einstieg == "Markt":
        ein = x.loc[t_start, "open"] + rich * (spread + 1.0 * PIP)
        t_ein = t_start
    else:
        if bew < 3 * PIP:  # keine klare erste Bewegung -> kein Ruecklauf moeglich
            return None
        anteil = 0.382 if einstieg == "Rueckl38" else 0.5
        limit = k30.close - rich * anteil * bew
        t_ein = None
        for t, b in x.loc[t_start:t_start + pd.Timedelta(minutes=4)].iterrows():
            if (rich < 0 and b.high >= limit) or (rich > 0 and b.low <= limit):
                t_ein = t
                break
        if t_ein is None:
            return None
        ein = limit + rich * spread
    if stopart == "S20T60":
        sl, tp = ein - rich * 20 * PIP, ein + rich * 60 * PIP
    else:
        ext = k30.low if rich > 0 else k30.high
        sl = min(ext, vor) - 2 * PIP if rich > 0 else max(ext, vor) + 2 * PIP
        risiko = (ein - sl) * rich
        if risiko < 3 * PIP:
            return None
        tp = ein + rich * 2 * risiko
    risiko = (ein - sl) * rich
    weg = x.loc[t_ein:t_ein + pd.Timedelta(minutes=59)]
    aus, grund = weg["close"].iloc[-1], "Zeit"
    for i, (t, b) in enumerate(weg.iterrows()):
        # Limit-Einstiegskerze: Stop/Ziel erst ab der Folgekerze pruefen ausser Stop klar getroffen
        if (rich > 0 and b.low <= sl) or (rich < 0 and b.high >= sl):
            gap = (rich > 0 and b.open < sl) or (rich < 0 and b.open > sl)
            aus, grund = (b.open if gap and i > 0 else sl) - rich * 0.5 * PIP, "Stop"
            break
        if i > 0 and ((rich > 0 and b.high >= tp) or (rich < 0 and b.low <= tp)):
            aus, grund = tp, "Ziel"
            break
    pips = (aus - ein) * rich / PIP
    return {"pips": round(pips, 1), "r": round(pips / (risiko / PIP), 3), "risiko": round(risiko / PIP, 1),
            "grund": grund}


def kennz(t):
    if len(t) == 0:
        return {"n": 0, "pips_avg": np.nan, "pips_sum": 0, "r_avg": np.nan, "treffer": np.nan, "t": np.nan}
    p = t["pips"]
    tw = p.mean() / (p.std(ddof=1) / np.sqrt(len(p))) if len(p) > 2 and p.std() > 0 else np.nan
    return {"n": len(p), "pips_avg": round(p.mean(), 1), "pips_sum": round(p.sum()), "r_avg": round(t["r"].mean(), 2),
            "treffer": round((p > 0).mean() * 100), "t": round(tw, 2)}


def main(kurs_pfad, kal_pfad):
    df = lade_kurse(kurs_pfad)
    kal = pd.read_csv(kal_pfad, parse_dates=["datum"])
    sc = scores(kal)
    sc = sc[(sc.datum >= "2020-07-01") & (sc.datum <= df.index[-1])]

    reak, trades = [], []
    for _, s in sc.iterrows():
        tag = s.datum.strftime("%Y-%m-%d")
        x = df.loc[f"{tag} 15:00":f"{tag} 17:00"]
        if pd.Timestamp(f"{tag} 15:29") not in x.index or pd.Timestamp(f"{tag} 15:30") not in x.index:
            continue
        rich = -1 if s.score > 0 else 1  # USD stark -> EURUSD short
        if s.score == 0:
            rich = 0
        r = {"event": s.event, "tag": tag, "score": round(s.score, 2), "rich": rich}
        if rich:
            r.update(reaktion(x, tag, rich))
        reak.append(r)
        if rich == 0:
            continue
        for ein, st in itertools.product(["Markt", "Rueckl38", "Rueckl50"], ["S20T60", "Extrem2R"]):
            tr = simuliere(x, tag, rich, ein, st)
            if tr:
                tr.update(event=s.event, tag=tag, score=round(s.score, 2), einstieg=ein, stop=st)
                trades.append(tr)

    re = pd.DataFrame(reak)
    re["groesse"] = pd.cut(re.score.abs(), [-0.01, 0.5, 1.0, 2.0, 99], labels=["<0,5", "0,5-1", "1-2", ">2"])
    re.to_csv("news_reaktion.csv", index=False)
    pd.set_option("display.width", 220)
    print("=== Reaktion in Pips (in Richtung der Ueberraschung), Durchschnitt | Anteil richtige Richtung ===")
    cols = [f"p{h}" for h in HORIZONTE]
    for ev, g in re[re.rich != 0].groupby("event"):
        print(f"\n{ev}  (n={len(g)}, Korrelation Score vs. Pips 15:30: "
              f"{np.corrcoef(g.score.abs(), g.p0)[0, 1]:.2f})")
        tab = g.groupby("groesse", observed=True)[cols].mean().round(1)
        tab["n"] = g.groupby("groesse", observed=True).size()
        tab["richtig_%_p0"] = g.groupby("groesse", observed=True)["p0"].apply(lambda v: round((v > 0).mean() * 100))
        tab["richtig_%_p60"] = g.groupby("groesse", observed=True)["p60"].apply(lambda v: round((v > 0).mean() * 100))
        print(tab.to_string())
        nach = (g["p60"] - g["p1"])
        print(f"  Bewegung NACH Minute 1 (15:31->16:30) in Ueberraschungsrichtung: Ø {nach.mean():.1f} Pips, "
              f"positiv in {(nach > 0).mean() * 100:.0f} %")

    t = pd.DataFrame(trades)
    t["blind"] = t["tag"] >= "2024-01-01"
    t.to_csv("news_trades.csv", index=False)
    zeilen = []
    for (ev, ein, st), g in t.groupby(["event", "einstieg", "stop"]):
        for schw in [0.0, 0.5, 1.0, 1.5, 2.0]:
            h = g[g.score.abs() >= schw]
            tr, bl = kennz(h[~h.blind]), kennz(h[h.blind])
            zeilen.append({"event": ev, "einstieg": ein, "stop": st, "schwelle": schw,
                           **{f"tr_{k}": v for k, v in tr.items() if k in ("n", "pips_avg", "t")},
                           **{f"bl_{k}": v for k, v in bl.items()}})
    b = pd.DataFrame(zeilen)
    b.to_csv("news_varianten.csv", index=False)
    print("\n=== Alle Varianten (tr = 2020-07..2023-12, bl = blind 2024-01..2026-11) ===")
    print(b.to_string(index=False))
    print("\n=== Walk-Forward: beste Variante je Ereignis nur nach Trainingszeit (mind. 10 Trades) ===")
    for ev, g in b[b.tr_n >= 10].groupby("event"):
        w = g.sort_values("tr_pips_avg", ascending=False).iloc[0]
        print(f"{ev}: {w.einstieg} {w.stop} Schwelle {w.schwelle} | Training Ø {w.tr_pips_avg} Pips (n={w.tr_n}, t={w.tr_t})"
              f" | blind Ø {w.bl_pips_avg} Pips, Summe {w.bl_pips_sum}, n={w.bl_n}, Treffer {w.bl_treffer} %, t={w.bl_t}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
