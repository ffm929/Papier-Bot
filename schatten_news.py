"""
Schattenmodus News EURUSD (ohne Echtgeld) -> schatten_news_journal.csv (ohne Telegram seit 23.12.2026)

Zwei Regeln aus dem News-Backtest vom 08.12.2026 (backtests/news_systeme.py), die als einzige
im Training (2020-2023) UND blind (2024-2026) im Plus waren - bei ~120 getesteten Kombis evtl. Zufall,
deshalb nur Schattenmodus:
  PCE: US Kern-PCE m/m (08:30 New York). Richtung der ersten Stunde (Kurs 08:29 -> 09:30 NY) bestimmen,
       um 09:30 NY DAGEGEN einsteigen, um 15:55 NY aussteigen.        Backtest: +7,2 / blind +4,5 Pips je Trade (n 42/33)
  BIP: US BIP q/q (Advance/Prelim/Final, 08:30 NY), nur wenn zur selben Zeit kein NFP/CPI/PCE/Einzelhandel/PPI.
       Um 09:30 NY MIT der Richtung der ersten Stunde einsteigen, 15:55 NY aussteigen.  Backtest: +3,2 / blind +3,1 (n 42/23)
  Kosten 1,5 Pips je Trade. Kurse: Yahoo EURUSD=X (1 Minute). Termine: Forex-Factory-Wochenkalender.

Laeuft per takt.py: Mo-Fr 13:35 und 14:35 UTC (Einstieg, je nach Sommerzeit trifft einer 09:35 NY)
und 21:05 UTC (Ausstieg). Seit 23.12.2026 KEIN Telegram mehr (Wunsch Noman): der Workflow gibt
keinen Token mit, Meldungen landen nur im Log; Ergebnisse stehen in schatten_news_journal.csv.
"""
import os
import json
import urllib.request
from datetime import timedelta
import pandas as pd

JOURNAL = "schatten_news_journal.csv"
NY = "America/New_York"
KOSTEN = 1.5
PIP = 0.0001
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
VORRANG = ("Non-Farm Employment Change", "CPI m/m", "Core CPI m/m", "Core PCE Price Index m/m",
           "Retail Sales m/m", "Core Retail Sales m/m", "PPI m/m", "Core PPI m/m")
SPALTEN = ["datum", "regel", "termin", "bew_erste_stunde", "richtung", "einstieg_zeit", "einstieg",
           "ausstieg_zeit", "ausstieg", "pips", "status"]


def sende(text):
    import requests
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("Telegram nicht gesetzt:\n" + text)
        return
    requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", data={"chat_id": chat, "text": text}, timeout=30)


def termin_heute(heute_ny):
    """('PCE'|'BIP', Titel, Zeit NY) fuer heute 08:30 NY oder None."""
    req = urllib.request.Request(FF_URL, headers={"User-Agent": "Mozilla/5.0 (Papier-Bot)"})
    ev = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
    heute = []
    for e in ev:
        if e.get("country") != "USD":
            continue
        try:
            t = pd.Timestamp(e["date"]).tz_convert(NY)
        except Exception:
            continue
        if t.date() == heute_ny and (t.hour, t.minute) == (8, 30):
            heute.append(e.get("title", ""))
    if "Core PCE Price Index m/m" in heute and not any(x in heute for x in ("Non-Farm Employment Change", "CPI m/m")):
        return "PCE", "Core PCE Price Index m/m"
    gdp = [x for x in heute if x in ("Advance GDP q/q", "Prelim GDP q/q", "Final GDP q/q", "GDP q/q")]
    if gdp and not any(x in heute for x in VORRANG):
        return "BIP", gdp[0]
    return None


def kurse_1m():
    import yfinance as yf
    d = yf.download("EURUSD=X", period="2d", interval="1m", progress=False, auto_adjust=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d.index = (d.index.tz_convert(NY) if d.index.tz else d.index.tz_localize("UTC").tz_convert(NY))
    return d[["Open", "Close"]].dropna().sort_index()


def kurs_um(d, ts, feld="Close"):
    """Kurs der letzten Minutenkerze mit Beginn <= ts (max. 10 Min alt)."""
    x = d[d.index <= ts]
    if x.empty or ts - x.index[-1] > timedelta(minutes=10):
        return None
    return float(x[feld].iloc[-1])


def lade_journal():
    try:
        return pd.read_csv(JOURNAL, dtype=str)
    except FileNotFoundError:
        return pd.DataFrame(columns=SPALTEN)


def main():
    jetzt = pd.Timestamp.now(tz=NY)
    heute = jetzt.date()
    j = lade_journal()
    offen = j[(j.datum == str(heute)) & (j.status == "offen")]
    schon = j[j.datum == str(heute)]

    t830 = pd.Timestamp(f"{heute} 08:29", tz=NY)
    t930 = pd.Timestamp(f"{heute} 09:30", tz=NY)
    t1555 = pd.Timestamp(f"{heute} 15:55", tz=NY)

    # Ausstieg
    if not offen.empty and jetzt >= t1555 + timedelta(minutes=2):
        d = kurse_1m()
        px = kurs_um(d, t1555)
        if px is None:
            print("Kein Ausstiegskurs")
            return
        i = offen.index[0]
        r = 1 if j.at[i, "richtung"] == "Long" else -1
        pips = (px - float(j.at[i, "einstieg"])) * r / PIP - KOSTEN
        j.loc[i, ["ausstieg_zeit", "ausstieg", "pips", "status"]] = [t1555.strftime("%H:%M NY"), f"{px:.5f}",
                                                                      f"{pips:.1f}", "geschlossen"]
        j.to_csv(JOURNAL, index=False)
        zu = j[j.status == "geschlossen"].pips.astype(float)
        sende(f"News-Schatten {j.at[i, 'regel']} beendet: {j.at[i, 'richtung']} EURUSD {pips:+.1f} Pips "
              f"(nach 1,5 Pips Kosten).\nBisher {len(zu)} Trades, gesamt {zu.sum():+.1f} Pips, Ø {zu.mean():+.1f}.")
        return

    # Einstieg
    if not schon.empty or jetzt < t930 + timedelta(minutes=2) or jetzt > t930 + timedelta(minutes=90):
        print("Nichts zu tun.")
        return
    t = termin_heute(heute)
    if not t:
        print("Heute kein PCE/BIP-Termin.")
        return
    regel, titel = t
    d = kurse_1m()
    vor, nach = kurs_um(d, t830), kurs_um(d, t930 - timedelta(minutes=1))
    ein = kurs_um(d, t930, "Open")
    if None in (vor, nach, ein):
        sende(f"News-Schatten {regel}: keine Yahoo-Kurse fuer heute - Trade nicht erfasst.")
        return
    bew = (nach - vor) / PIP
    rich = 1 if bew > 0 else -1
    if regel == "PCE":
        rich = -rich
    zeile = {"datum": str(heute), "regel": regel, "termin": titel, "bew_erste_stunde": f"{bew:.1f}",
             "richtung": "Long" if rich > 0 else "Short", "einstieg_zeit": "09:30 NY", "einstieg": f"{ein:.5f}",
             "ausstieg_zeit": "", "ausstieg": "", "pips": "", "status": "offen"}
    j = pd.concat([j, pd.DataFrame([zeile])], ignore_index=True)
    j.to_csv(JOURNAL, index=False)
    berlin = t1555.tz_convert("Europe/Berlin").strftime("%H:%M")
    sende(f"News-Schatten {regel} ({titel}): erste Stunde {bew:+.1f} Pips -> "
          f"{'dagegen' if regel == 'PCE' else 'mit'}: {zeile['richtung']} EURUSD zu {ein:.5f} (Papier).\n"
          f"Ausstieg {berlin} Uhr deutscher Zeit, kein Stop.")


if __name__ == "__main__":
    main()
