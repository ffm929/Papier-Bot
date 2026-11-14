"""Einmaliger Wochenend-Scan (veraendert NICHT den Scanner-Stand): alle S&P-500-Aktien zum letzten Schlusskurs.

1) Long-Signale nach der getesteten Regel (IBS < 0,2, Schluss > SMA200), Rangliste staerkster Trend zuerst,
   KO-Schwellen fuer Hebel 5 und 10, Warnung bei Quartalszahlen in den naechsten 10 Tagen.
2) Marktlage: Anteil der Aktien ueber ihrer SMA200 (Breite).
3) Aktien, die gerade unter die SMA200 gefallen sind (fuer den Scanner gesperrt).
Shorts werden bewusst nicht vorgeschlagen: in allen Tests (Tag & Intraday) im Minus.
"""
import csv
import io
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

SP500_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


def sp500():
    txt = urllib.request.urlopen(urllib.request.Request(SP500_CSV, headers={"User-Agent": "Mozilla/5.0"}),
                                 timeout=30).read().decode()
    return sorted({r["Symbol"].strip().replace(".", "-") for r in csv.DictReader(io.StringIO(txt)) if r.get("Symbol")})


def load_all(tickers):
    import yfinance as yf
    out = {}
    for k in range(0, len(tickers), 50):
        chunk = tickers[k:k + 50]
        for attempt in range(3):
            try:
                d = yf.download(chunk, period="2y", interval="1d", auto_adjust=True, progress=False,
                                group_by="ticker", threads=True)
                break
            except Exception as e:
                print("Yahoo-Fehler", e, flush=True)
                time.sleep(5 + 10 * attempt)
        else:
            continue
        for t in chunk:
            try:
                x = d[t].rename(columns=str.lower)[["high", "low", "close"]].dropna()
                x.index = pd.to_datetime(x.index).tz_localize(None).normalize()
                if len(x) >= 220:
                    out[t] = x
            except Exception:
                pass
        time.sleep(2)
    return out


def complete_only(d):
    ny = datetime.now(timezone.utc).astimezone(ZoneInfo("America/New_York"))
    last = d.index[-1].date()
    done = last < ny.date() or (last == ny.date() and ny.hour * 60 + ny.minute >= 16 * 60 + 10)
    return d if done else d.iloc[:-1]


def earnings_soon(t, last_day, days=10):
    try:
        import yfinance as yf
        cal = yf.Ticker(t).calendar
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        for dt in dates or []:
            dt = pd.Timestamp(dt).normalize()
            if last_day < dt <= last_day + timedelta(days=days):
                return dt
    except Exception:
        pass
    return None


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print(text)
        return
    for md in (True, False):
        body = {"chat_id": chat, "text": text if md else text.replace("*", "")}
        if md:
            body["parse_mode"] = "Markdown"
        req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=30).read()
            return
        except Exception as e:
            print("Telegram-Fehler:", e)


def main():
    tick = sp500()
    raw = load_all(tick)
    rows = []
    for t, d in raw.items():
        d = complete_only(d)
        if len(d) < 220:
            continue
        h, l, c = d["high"].values, d["low"].values, d["close"].values
        sma = pd.Series(c).rolling(200).mean().values
        rng = h[-1] - l[-1]
        ibs = (c[-1] - l[-1]) / rng if rng > 0 else 0.5
        rows.append(dict(t=t, day=d.index[-1], c=c[-1], ibs=ibs, trend=c[-1] / sma[-1] - 1,
                         was_above=c[-6] > sma[-6], chg=c[-1] / c[-2] - 1))
    R = pd.DataFrame(rows)
    day = R["day"].max()
    R = R[R["day"] == day]
    above = (R["trend"] > 0).mean() * 100
    sig = R[(R["ibs"] < 0.2) & (R["trend"] > 0)].sort_values("trend", ascending=False)
    broke = R[(R["trend"] < 0) & R["was_above"]].sort_values("trend")
    L = [f"🔍 *Wochen-Scan S&P 500* – Schluss {day:%d.%m.%Y} · {len(R)} Aktien",
         f"Marktbreite: {above:.0f} % der Aktien über ihrer 200-Tage-Linie", ""]
    if sig.empty:
        L.append("Keine Long-Signale nach der getesteten Regel.")
    else:
        L.append(f"*Long-Signale (IBS < 0,2, über SMA200): {len(sig)}* – Rangliste stärkster Trend zuerst")
        for k, r in enumerate(sig.itertuples()):
            if k >= 12:
                L.append(f"… und {len(sig) - 12} weitere")
                break
            er = earnings_soon(r.t, day) if k < 12 else None
            warn = f" ⚠️ Zahlen {er:%d.%m.}" if er is not None else ""
            top = "⭐ " if k < 3 else ""
            L.append(f"{top}*{r.t}* {r.c:,.2f} ({r.chg * 100:+.1f} %) · IBS {r.ibs:.2f} · Trend +{r.trend * 100:.0f} %{warn}\n"
                     f"   KO 5x ~{r.c * 0.8:,.2f} · 10x ~{r.c * 0.9:,.2f}")
        L.append("⭐ = die 3, die der Scanner nehmen würde.")
    if not broke.empty:
        L += ["", f"*Gerade unter die 200-Tage-Linie gefallen* (für Long gesperrt): {len(broke)} – z. B. " +
              ", ".join(broke["t"].head(12))]
    L += ["", "Wichtig: Getestet ist Kauf am Signal-Abend (22:20–23:00). Wer erst Montag kauft, weicht davon ab – "
              "ein Teil des Vorteils entsteht schon über Nacht. Am sichersten: Montagabend auf die Scanner-Meldung warten.",
          "Short: kein Vorschlag – in allen Tests auf Aktien im Minus. ⚠️ = Quartalszahlen in den nächsten 10 Tagen "
          "(großes Sprungrisiko für Knock-outs)."]
    telegram("\n".join(L))


if __name__ == "__main__":
    main()
