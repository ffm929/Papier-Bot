"""
News-Bot EURUSD – alle wichtigen Termine (USD + EUR), Minutendaten BlackBull-MT5.

Je Termin (Zeitpunkt T in MT5-Serverzeit; mehrere Zahlen zur selben Zeit = ein Termin):
  - Ueberraschungs-Score (wie news_surprise_backtest.py), Vorzeichen so, dass Score > 0 = EURUSD faellt
    (US staerker als erwartet bzw. EU schwaecher). Arbeitslosenquote/Antraege umgekehrt.
  - Bewegung erste Minute, nach 15 und 60 Minuten.
  - Momentum: Richtung der ersten Minute, Einstieg Eroeffnung T+1 bzw. T+5, Ausstieg Schluss T+60.
  - Fade: Gegenrichtung der ersten 5 Minuten, Einstieg T+5, Ausstieg T+60.
  - Ueberraschungs-Trade: Richtung laut Score (nur |Score| >= 1), Einstieg T+1, Ausstieg T+60.
  Kosten je Trade 1,5 Pips (Spread + Slippage, News).
Training 2020-07..2023-12, blind 2024-01..2026-11.
Aufruf: python news_alle_m1.py EURUSD_M1.csv news_kalender_alle.csv
"""
import sys
import numpy as np
import pandas as pd

PIP = 0.0001
KOSTEN = 1.5
PRIO = ['FED_ZINS', 'EZB_ZINS', 'NFP', 'CORE_CPI_MM', 'CORE_PCE_MM', 'RETAIL_MM', 'PPI_MM', 'GDP_QQ', 'ISM_MFG',
        'ISM_SERV', 'JOLTS', 'ADP', 'EZ_HVPI_YY', 'DE_VPI_MM', 'CLAIMS', 'CPI_MM', 'AHE_MM', 'UNR', 'CORE_RETAIL_MM']
# Gewicht im Score; Vorzeichen: + = staerker als erwartet -> EURUSD runter
GEW = {'NFP': 1, 'AHE_MM': .5, 'UNR': -.5, 'CORE_CPI_MM': 1, 'CPI_MM': .5, 'CORE_PCE_MM': 1, 'RETAIL_MM': 1,
       'CORE_RETAIL_MM': .5, 'PPI_MM': 1, 'GDP_QQ': 1, 'ISM_MFG': 1, 'ISM_SERV': 1, 'JOLTS': 1, 'ADP': 1,
       'CLAIMS': -.5, 'FED_ZINS': 1, 'EZB_ZINS': -1, 'EZ_HVPI_YY': -1, 'DE_VPI_MM': -1}
MIND = {'NFP': 10, 'ADP': 10, 'CLAIMS': 5, 'JOLTS': .1}


def lade_kurse(p):
    df = pd.read_csv(p, sep="\t")
    df.columns = [c.strip("<>").lower() for c in df.columns]
    df["t"] = pd.to_datetime(df["date"] + " " + df["time"], format="%Y.%m.%d %H:%M:%S")
    return df[["t", "open", "high", "low", "close"]].set_index("t").sort_index()


def termine(kal):
    kal = kal.sort_values("server").copy()
    kal["ueb"] = kal["ist"] - kal["erwartung"]
    kal["z"] = 0.0
    for r, g in kal.groupby("reihe"):
        sk = g["ueb"].abs().shift(1).rolling(24, min_periods=8).median()
        sk = sk.fillna(g["ueb"].abs().shift(1).expanding().median())
        mind = MIND.get(r, .1 if r not in ('FED_ZINS', 'EZB_ZINS') else .25)
        kal.loc[g.index, "z"] = (g["ueb"] / sk.clip(lower=mind)).fillna(0)
        if r in ('FED_ZINS', 'EZB_ZINS'):
            kal.loc[g.index, "z"] = g["ueb"] / .25
    rows = []
    for t, g in kal.groupby("server"):
        typ = min(g.reihe, key=lambda r: PRIO.index(r))
        score = sum(GEW[r] * z for r, z in zip(g.reihe, g.z) if not (typ != 'CLAIMS' and r == 'CLAIMS'))
        rows.append({"typ": typ, "server": t, "score": score, "reihen": "+".join(sorted(g.reihe))})
    return pd.DataFrame(rows)


def main(kp, kalp):
    df = lade_kurse(kp)
    kal = pd.read_csv(kalp, parse_dates=["server"])
    te = termine(kal)
    te = te[(te.server >= "2020-07-01") & (te.server <= df.index[-1] - pd.Timedelta(hours=2))]
    c = df["close"]
    o = df["open"]
    out = []
    for _, r in te.iterrows():
        T = r.server
        need = [T - pd.Timedelta(minutes=1), T, T + pd.Timedelta(minutes=1), T + pd.Timedelta(minutes=5),
                T + pd.Timedelta(minutes=4), T + pd.Timedelta(minutes=15), T + pd.Timedelta(minutes=60)]
        if not all(x in df.index for x in need):
            continue
        vor = c[need[0]]
        m1 = c[T] - vor
        m5 = c[need[4]] - vor
        d1 = np.sign(m1) or 1
        d5 = np.sign(m5) or 1
        e1, e5, x60 = o[need[2]], o[need[3]], c[need[6]]
        rs = -1 if r.score > 0 else (1 if r.score < 0 else 0)
        out.append({
            "typ": r.typ, "server": T, "score": round(r.score, 2),
            "abs1": abs(m1) / PIP, "abs15": abs(c[need[5]] - vor) / PIP, "abs60": abs(x60 - vor) / PIP,
            "mom1": (x60 - e1) * d1 / PIP - KOSTEN, "mom5": (x60 - e5) * d5 / PIP - KOSTEN,
            "fade5": -(x60 - e5) * d5 / PIP - KOSTEN,
            "ueb_richtig": float(np.sign(m1) == rs) if rs else np.nan,
            "ueb_trade": ((x60 - e1) * rs / PIP - KOSTEN) if (rs and abs(r.score) >= 1) else np.nan,
            "blind": T >= pd.Timestamp("2024-01-01")})
    f = pd.DataFrame(out)
    f.to_csv("news_alle_m1.csv", index=False)
    pd.set_option("display.width", 250)

    def agg(g):
        tr, bl = g[~g.blind], g[g.blind]
        u = g.dropna(subset=["ueb_trade"])
        return pd.Series({
            "n": len(g), "Pips_1min": g.abs1.mean(), "Pips_15min": g.abs15.mean(), "Pips_60min": g.abs60.mean(),
            "Ueb_richtig_%": g.ueb_richtig.mean() * 100,
            "Mom1_tr": tr.mom1.mean(), "Mom1_bl": bl.mom1.mean(),
            "Mom5_tr": tr.mom5.mean(), "Mom5_bl": bl.mom5.mean(),
            "Fade5_tr": tr.fade5.mean(), "Fade5_bl": bl.fade5.mean(),
            "UebTr_n": len(u), "UebTr_tr": u[~u.blind].ueb_trade.mean(), "UebTr_bl": u[u.blind].ueb_trade.mean()})
    t = f.groupby("typ").apply(agg).sort_values("Pips_1min", ascending=False).round(1)
    print("Alle Pips nach 1,5 Pips Kosten; tr = 2020-07..2023-12, bl = blind 2024..2026; Mom = mit der ersten Bewegung, "
          "Fade = dagegen, UebTr = Richtung laut Ueberraschung (|Score|>=1), alles bis 60 Min nach dem Termin")
    print(t.to_string())
    print("\nAlle Termine zusammen:")
    print(agg(f).round(2).to_string())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
