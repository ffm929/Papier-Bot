"""
Wyckoff Spring / Upthrust Backtest auf EURUSD (1h-Kerzen, Daten von Yahoo Finance)

Logik:
  1. Range: Hoch/Tief der letzten RANGE_LEN Kerzen. Gilt als Seitwaertsphase,
     wenn die Breite zwischen MIN_W und MAX_W mal ATR(100) liegt.
  2. Spring (Long): Kurs sticht unter das Range-Tief (Fake-Breakout), max.
     MAX_DEPTH der Range-Breite tief, und schliesst innerhalb von RECLAIM Kerzen
     wieder in der Range.  Upthrust (Short) = spiegelverkehrt am Range-Hoch.
  3. Einstieg: Eroeffnung der naechsten Kerze.
     SL: hinter dem Sweep-Extrem + Puffer.  TP: Gegenseite der Range (oder CRV).
  4. Risiko 1 % pro Trade, Spread 1 Pip, keine Positionen ueber Nacht
     (alles schliesst um 22:00 Berlin), Einstiege nur 08-20 Uhr Berlin.
  Treffen SL und TP in derselben Kerze, wird konservativ der SL gezaehlt.

Ergebnis: Ausgabe im Log, trades.csv, equity.png und (falls Secrets gesetzt)
Nachricht + Bild per Telegram.
"""

import os
import sys
import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

TZ = "Europe/Berlin"
PIP = 0.0001

BASE = dict(
    range_len=24,       # Kerzen fuer die Range (24 x 1h = 1 Tag)
    min_w=1.5,          # Range-Breite min. (x ATR)
    max_w=4.0,          # Range-Breite max. (x ATR)
    min_sweep=0.1,      # Sweep min. (x ATR) unter/ueber die Range
    max_depth=0.5,      # Sweep max. Tiefe (Anteil der Range-Breite)
    reclaim=3,          # max. Kerzen bis Rueckkehr in die Range
    sl_buf_pips=1.0,    # SL-Puffer hinter dem Sweep
    tp_mode="gegenseite",  # "gegenseite" oder "crv"
    rr=2.0,             # CRV, falls tp_mode == "crv"
    min_rr=1.0,         # Mindest-CRV, sonst kein Trade
    risk_pct=1.0,       # Risiko pro Trade in %
    spread_pips=1.0,    # Kosten pro Trade (Hin + Rueck)
    sess_start=8,       # Einstiege ab (Stunde Berlin)
    sess_end=20,        # Einstiege bis (Stunde Berlin, exklusiv)
    close_hour=22,      # alles schliessen ab (Stunde Berlin)
    max_per_day=2,
    use_long=True,
    use_short=True,
)

VARIANTS = [
    ("Basis (Ziel = Gegenseite)", {}),
    ("Ziel = CRV 2", dict(tp_mode="crv", rr=2.0)),
    ("Nur sofortige Rueckkehr", dict(reclaim=0)),
    ("Nur Spring (Long)", dict(use_short=False)),
    ("Nur Upthrust (Short)", dict(use_long=False)),
]


# ---------------------------------------------------------------- Daten
def load_yahoo():
    import yfinance as yf
    start = (datetime.now(timezone.utc) - timedelta(days=725)).strftime("%Y-%m-%d")
    df = yf.Ticker("EURUSD=X").history(start=start, interval="1h", auto_adjust=False)
    if df is None or df.empty:
        df = yf.Ticker("EURUSD=X").history(period="1y", interval="1h", auto_adjust=False)
    if df is None or df.empty:
        sys.exit("Keine Daten von Yahoo erhalten.")
    df = df[["Open", "High", "Low", "Close"]].rename(columns=str.lower)
    return df


def prepare(df):
    df = df.copy()
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    df.index = df.index.tz_convert(TZ)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna()
    # kaputte Kerzen entfernen
    df = df[(df["high"] >= df["low"]) & (df["high"] > 0)]
    return df


# ---------------------------------------------------------------- Backtest
def backtest(df, p):
    o = df["open"].to_numpy()
    h = df["high"].to_numpy()
    l = df["low"].to_numpy()
    c = df["close"].to_numpy()
    idx = df.index
    hours = idx.hour.to_numpy()
    dates = np.array([t.date() for t in idx])
    n = len(df)

    tr = np.maximum(h - l, np.maximum(np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))))
    tr[0] = h[0] - l[0]
    atr = pd.Series(tr).ewm(alpha=1 / 100, adjust=False).mean().to_numpy().copy()
    atr[:100] = np.nan

    L = p["range_len"]
    rh = pd.Series(h).rolling(L).max().shift(1).to_numpy()
    rl = pd.Series(l).rolling(L).min().shift(1).to_numpy()

    trades = []
    pos = None          # offene Position
    pending = None      # Signal -> Einstieg an naechster Eroeffnung
    trades_today = {}

    # Zustand Spring (Long) / Upthrust (Short)
    ls = dict(state=0, hi=np.nan, lo=np.nan, ext=np.nan, bar=-1)
    ss = dict(state=0, hi=np.nan, lo=np.nan, ext=np.nan, bar=-1)

    for i in range(n):
        # 1) Einstieg aus Signal der Vorkerze
        if pending is not None and pos is None:
            sig = pending
            pending = None
            entry = o[i]
            if hours[i] < p["close_hour"] and dates[i] == sig["date"]:
                if sig["dir"] == 1:
                    risk = entry - sig["sl"]
                    reward = sig["tp"] - entry
                else:
                    risk = sig["sl"] - entry
                    reward = entry - sig["tp"]
                if risk > 0 and reward >= p["min_rr"] * risk:
                    pos = dict(dir=sig["dir"], entry=entry, sl=sig["sl"], tp=sig["tp"],
                               risk=risk, t_in=idx[i], kind=sig["kind"])
                    trades_today[dates[i]] = trades_today.get(dates[i], 0) + 1
        pending = None

        # 2) Position verwalten
        if pos is not None:
            exit_px, reason = None, None
            if hours[i] >= p["close_hour"] or dates[i] != pos["t_in"].date():
                exit_px, reason = o[i], "Tagesende"
            elif pos["dir"] == 1:
                if l[i] <= pos["sl"]:
                    exit_px, reason = min(o[i], pos["sl"]), "SL"
                elif h[i] >= pos["tp"]:
                    exit_px, reason = max(o[i], pos["tp"]), "TP"
            else:
                if h[i] >= pos["sl"]:
                    exit_px, reason = max(o[i], pos["sl"]), "SL"
                elif l[i] <= pos["tp"]:
                    exit_px, reason = min(o[i], pos["tp"]), "TP"
            if exit_px is not None:
                gross_r = (exit_px - pos["entry"]) * pos["dir"] / pos["risk"]
                cost_r = p["spread_pips"] * PIP / pos["risk"]
                trades.append(dict(
                    typ=pos["kind"], einstieg_zeit=pos["t_in"], ausstieg_zeit=idx[i],
                    einstieg=round(pos["entry"], 5), sl=round(pos["sl"], 5), tp=round(pos["tp"], 5),
                    ausstieg=round(exit_px, 5), grund=reason,
                    sl_pips=round(pos["risk"] / PIP, 1), r=gross_r - cost_r))
                pos = None

        if math.isnan(atr[i - 1] if i > 0 else np.nan) or math.isnan(rh[i]):
            continue
        a = atr[i - 1]
        w = rh[i] - rl[i]
        range_ok = p["min_w"] * a <= w <= p["max_w"] * a

        long_sig = False
        short_sig = False

        # ---- Spring (Long)
        if ls["state"] == 1:
            ls["ext"] = min(ls["ext"], l[i])
            too_deep = (ls["lo"] - ls["ext"]) > p["max_depth"] * (ls["hi"] - ls["lo"])
            if too_deep or i - ls["bar"] > p["reclaim"]:
                ls["state"] = 0
            elif c[i] > ls["lo"]:
                long_sig = True
                ls["state"] = 0
        if ls["state"] == 0 and not long_sig and range_ok and l[i] < rl[i] - p["min_sweep"] * a:
            if (rl[i] - l[i]) <= p["max_depth"] * w:
                ls.update(hi=rh[i], lo=rl[i], ext=l[i], bar=i)
                if c[i] > rl[i]:
                    long_sig = True
                elif p["reclaim"] > 0:
                    ls["state"] = 1

        # ---- Upthrust (Short)
        if ss["state"] == 1:
            ss["ext"] = max(ss["ext"], h[i])
            too_deep = (ss["ext"] - ss["hi"]) > p["max_depth"] * (ss["hi"] - ss["lo"])
            if too_deep or i - ss["bar"] > p["reclaim"]:
                ss["state"] = 0
            elif c[i] < ss["hi"]:
                short_sig = True
                ss["state"] = 0
        if ss["state"] == 0 and not short_sig and range_ok and h[i] > rh[i] + p["min_sweep"] * a:
            if (h[i] - rh[i]) <= p["max_depth"] * w:
                ss.update(hi=rh[i], lo=rl[i], ext=h[i], bar=i)
                if c[i] < rh[i]:
                    short_sig = True
                elif p["reclaim"] > 0:
                    ss["state"] = 1

        # 3) Signal -> Einstieg naechste Kerze
        can = (pos is None and p["sess_start"] <= hours[i] < p["sess_end"]
               and trades_today.get(dates[i], 0) < p["max_per_day"])
        if not can:
            continue
        buf = p["sl_buf_pips"] * PIP
        if long_sig and p["use_long"] and not short_sig:
            sl = ls["ext"] - buf
            risk = c[i] - sl
            tp = ls["hi"] if p["tp_mode"] == "gegenseite" else c[i] + p["rr"] * risk
            pending = dict(dir=1, sl=sl, tp=tp, date=dates[i], kind="Spring")
        elif short_sig and p["use_short"] and not long_sig:
            sl = ss["ext"] + buf
            risk = sl - c[i]
            tp = ss["lo"] if p["tp_mode"] == "gegenseite" else c[i] - p["rr"] * risk
            pending = dict(dir=-1, sl=sl, tp=tp, date=dates[i], kind="Upthrust")

    return pd.DataFrame(trades)


# ---------------------------------------------------------------- Auswertung
def stats(tr, p, start_cap=10000.0):
    if tr.empty:
        return dict(n=0), pd.Series(dtype=float)
    eq = [start_cap]
    for r in tr["r"]:
        eq.append(eq[-1] * (1 + p["risk_pct"] / 100 * r))
    eq = pd.Series(eq[1:], index=tr["ausstieg_zeit"])
    peak = eq.cummax()
    dd = ((eq - peak) / peak).min() * 100
    wins = tr[tr["r"] > 0]["r"].sum()
    losses = -tr[tr["r"] <= 0]["r"].sum()
    return dict(
        n=len(tr),
        winrate=(tr["r"] > 0).mean() * 100,
        avg_r=tr["r"].mean(),
        sum_r=tr["r"].sum(),
        pf=wins / losses if losses > 0 else float("inf"),
        net=(eq.iloc[-1] / start_cap - 1) * 100,
        dd=dd,
    ), eq


def fmt(name, s):
    if s["n"] == 0:
        return f"{name}: keine Trades"
    return (f"{name}\n"
            f"  Trades {s['n']} | Treffer {s['winrate']:.0f} % | Ø {s['avg_r']:+.2f} R\n"
            f"  Summe {s['sum_r']:+.1f} R | PF {s['pf']:.2f} | Netto {s['net']:+.1f} % | Max-DD {s['dd']:.1f} %")


def make_chart(eq, title, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=120)
    ax.plot(eq.index, eq.values, color="#1D9E75", linewidth=1.6)
    ax.axhline(10000, color="#888780", linewidth=0.8, linestyle="--")
    ax.set_title(title, fontsize=11)
    ax.set_ylabel("Konto (Start 10.000)")
    ax.grid(alpha=0.25)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def telegram(text, photo=None):
    token = os.getenv("TELEGRAM_TOKEN")
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("(Telegram-Secrets fehlen – nur Log-Ausgabe)")
        return
    import requests
    base = f"https://api.telegram.org/bot{token}"
    requests.post(f"{base}/sendMessage", data=dict(chat_id=chat, text=text), timeout=30)
    if photo and os.path.exists(photo):
        with open(photo, "rb") as f:
            requests.post(f"{base}/sendPhoto", data=dict(chat_id=chat), files=dict(photo=f), timeout=60)


def main():
    if len(sys.argv) > 1:          # lokaler Test: python wyckoff_backtest.py daten.csv
        df = pd.read_csv(sys.argv[1], index_col=0, parse_dates=True)
    else:
        df = load_yahoo()
    df = prepare(df)
    zeitraum = f"{df.index[0]:%d.%m.%Y} – {df.index[-1]:%d.%m.%Y}"

    lines = [f"Wyckoff Spring/Upthrust – EURUSD 1h", f"Zeitraum: {zeitraum} ({len(df)} Kerzen)", ""]
    base_tr, base_eq = None, None
    for name, change in VARIANTS:
        p = {**BASE, **change}
        tr = backtest(df, p)
        s, eq = stats(tr, p)
        lines.append(fmt(name, s))
        if base_tr is None:
            base_tr, base_eq, base_p = tr, eq, p

    if base_tr is not None and not base_tr.empty:
        base_tr = base_tr.copy()
        base_tr["jahr"] = base_tr["einstieg_zeit"].apply(lambda t: t.year)
        lines += ["", "Basis pro Jahr:"]
        for y, g in base_tr.groupby("jahr"):
            lines.append(f"  {y}: {len(g)} Trades | Treffer {(g['r'] > 0).mean() * 100:.0f} % | {g['r'].sum():+.1f} R")
        lines += ["", "Ausstiege Basis: " + ", ".join(f"{k} {v}" for k, v in base_tr["grund"].value_counts().items())]
        out = base_tr.copy()
        out["einstieg_zeit"] = out["einstieg_zeit"].astype(str)
        out["ausstieg_zeit"] = out["ausstieg_zeit"].astype(str)
        out["r"] = out["r"].round(2)
        out.to_csv("trades.csv", index=False)
        make_chart(base_eq, "Wyckoff Spring/Upthrust EURUSD 1h – Basis (1 % Risiko)", "equity.png")

    lines += ["", "Kosten: 1 Pip Spread je Trade. SL+TP in einer Kerze = SL gezaehlt."]
    text = "\n".join(lines)
    print(text)
    telegram(text, "equity.png")


if __name__ == "__main__":
    main()
