"""
EUR/GBP Tageschart Mean-Reversion-Signal (Bollinger 50 / 1,5) -> Telegram

Regel (identisch zum Backtest 2018-2025):
  Tageskerze = Forex-Tag, endet 17:00 New York (23:00 Berlin, im Sommer 22:00)
  Z = (Schluss - SMA50) / StdAbw50   (StdAbw wie TradingView: Population)
  Long : Z faellt unter -1,5 (vorher darueber)   -> Kauf am naechsten Handelstag
  Short: Z steigt ueber +1,5 (vorher darunter)    -> Verkauf am naechsten Handelstag
  Schliessen: Z wieder auf der Mittellinie (0) | Z jenseits 3,5 | nach 20 Tageskerzen
Der Positionsstatus wird bei jedem Lauf aus der Kurshistorie nachgerechnet
(kein Speicher noetig, max. Haltedauer 20 Tage).

Umgebungsvariablen (GitHub Secrets):
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID   Pflicht fuer den Versand
  KONTO_EUR    Kontostand in EUR (Standard 1000)
  RISIKO_PCT   Risiko pro Trade in % (Standard 1)
  STATUS_TAEGLICH  "1" = jeden Abend Status senden, sonst nur bei Signalen
"""
import os, math, sys
import numpy as np
import pandas as pd

SYMBOL = "EURGBP=X"
LOOKBACK, Z_IN, Z_OUT, Z_STOP, MAX_BARS = 50, 1.5, 0.0, 3.5, 20


def daily_from_hourly(h, now_utc, ny_close=True, fixed_utc_hour=22):
    """Stundenkerzen (UTC-Index, Spalten o/h/l/c) -> abgeschlossene Forex-Tageskerzen."""
    h = h.sort_index()
    if ny_close:
        # Handelstag = Datum nach 17:00 New York (+7 h verschoben)
        day = (h.index.tz_convert("America/New_York") + pd.Timedelta(hours=7)).date
        end = pd.to_datetime(pd.Series(day).astype(str)).dt.tz_localize("America/New_York") + pd.Timedelta(hours=17)
    else:
        day = (h.index + pd.Timedelta(hours=24 - fixed_utc_hour)).date
        end = pd.to_datetime(pd.Series(day).astype(str)).dt.tz_localize("UTC") + pd.Timedelta(hours=fixed_utc_hour)
    h = h.assign(day=list(day), end=list(end.dt.tz_convert("UTC")))
    d = h.groupby("day").agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), end=("end", "first"))
    d = d[d["end"] <= now_utc]                       # nur abgeschlossene Tage
    d = d[pd.to_datetime(d.index).weekday < 5]       # Sonntagsfetzen gehoeren zum Montag (durch +7h bereits so)
    return d


def evaluate(d):
    """Rechnet die Regel ueber die Historie nach. Gibt Status + Auftrag fuer den naechsten Handelstag zurueck."""
    c = d["c"].to_numpy()
    s = pd.Series(c)
    mean = s.rolling(LOOKBACK).mean().to_numpy()
    sd = s.rolling(LOOKBACK).std(ddof=0).to_numpy()
    z = np.where(sd > 0, (c - mean) / np.where(sd > 0, sd, 1), 0.0)
    pos, entry_i, pending, log = 0, None, None, []
    for i in range(len(c)):
        if pending is not None:                       # Ausfuehrung zum Tagesbeginn i
            kind, why = pending
            if kind in ("L", "S") and pos == 0:
                pos, entry_i = (1 if kind == "L" else -1), i
                log.append((d.index[i], "ENTRY", pos))
            elif kind == "X" and pos != 0:
                log.append((d.index[i], "EXIT", why)); pos = 0
            pending = None
        if i < LOOKBACK:
            continue
        long_sig = z[i] < -Z_IN and z[i - 1] >= -Z_IN
        short_sig = z[i] > Z_IN and z[i - 1] <= Z_IN
        if pos == 0:
            if long_sig: pending = ("L", "")
            elif short_sig: pending = ("S", "")
        else:
            zz, held = z[i] * pos, i - entry_i
            if zz >= -Z_OUT: pending = ("X", "Ziel erreicht (Mittellinie)")
            elif zz <= -Z_STOP: pending = ("X", "Notbremse (Z jenseits 3,5)")
            elif held >= MAX_BARS: pending = ("X", "Zeitlimit 20 Tage")
    i = len(c) - 1
    return {"datum": d.index[i], "close": c[i], "sma": mean[i], "sd": sd[i], "z": z[i],
            "pos": pos, "tage": (i - entry_i) if pos else 0, "auftrag": pending, "log": log}


def lotgroesse(close, stop, konto, risiko_pct):
    dist = abs(close - stop)                          # in GBP je EUR
    verlust_pro_lot_eur = 100000 * dist / close       # 1 Lot = 100.000 EUR, Verlust in GBP -> EUR
    lots = konto * risiko_pct / 100 / verlust_pro_lot_eur
    return math.floor(lots * 100) / 100, dist / 0.0001


def nachricht(r, konto, risiko_pct, immer):
    f = lambda x: f"{x:.5f}"
    kopf = f"EUR/GBP Tagesschluss {r['datum']}\nSchluss {f(r['close'])} | Z = {r['z']:+.2f}\n"
    a = r["auftrag"]
    if a and a[0] in ("L", "S"):
        long = a[0] == "L"
        stop = r["sma"] - Z_STOP * r["sd"] if long else r["sma"] + Z_STOP * r["sd"]
        lots, pips = lotgroesse(r["close"], stop, konto, risiko_pct)
        lot_txt = f"{lots:.2f} Lot" if lots >= 0.01 else "unter 0,01 Lot -> Konto zu klein fuer 1 % Risiko, 0,01 waere mehr Risiko"
        return (kopf + ("\n🟢 KAUFEN (Long)" if long else "\n🔴 VERKAUFEN (Short)") +
                "\nEinstieg: naechster Handelstag, am besten ab ca. 9 Uhr (Spread pruefen)" +
                f"\nStop-Loss: {f(stop)} (~{pips:.0f} Pips)" +
                f"\nZiel: Mittellinie, aktuell {f(r['sma'])} (wandert mit, Ausstieg kommt per Nachricht)" +
                f"\nLotgroesse bei {risiko_pct:g} % von {konto:g} €: {lot_txt}")
    if a and a[0] == "X":
        return kopf + f"\n⚪ POSITION SCHLIESSEN\nGrund: {a[1]}\nAm naechsten Handelstag schliessen."
    if immer:
        if r["pos"]:
            return kopf + f"\nPosition {'Long' if r['pos'] > 0 else 'Short'} offen seit {r['tage']} Tagen. Mittellinie {f(r['sma'])}. Nichts tun."
        return kopf + "\nKein Signal. Nichts tun."
    return None


def lade_stunden():
    import yfinance as yf
    df = yf.download(SYMBOL, period="300d", interval="1h", progress=False, auto_adjust=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c"})[["o", "h", "l", "c"]].dropna()
    df.index = df.index.tz_convert("UTC") if df.index.tz else df.index.tz_localize("UTC")
    return df


def sende(text):
    import requests
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("Kein TELEGRAM_TOKEN/TELEGRAM_CHAT_ID gesetzt - nur Ausgabe:\n" + text); return
    r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", data={"chat_id": chat, "text": text}, timeout=30)
    r.raise_for_status()


def main():
    konto = float(os.environ.get("KONTO_EUR", "1000"))
    risiko = float(os.environ.get("RISIKO_PCT", "1"))
    immer = os.environ.get("STATUS_TAEGLICH", "0") == "1"
    d = daily_from_hourly(lade_stunden(), pd.Timestamp.now(tz="UTC"))
    if len(d) < LOOKBACK + MAX_BARS + 5:
        sende(f"EUR/GBP-Bot: zu wenig Daten ({len(d)} Tage)"); sys.exit(1)
    text = nachricht(evaluate(d), konto, risiko, immer)
    if text:
        sende(text)
    else:
        print("Kein Signal.")


if __name__ == "__main__":
    main()
