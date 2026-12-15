"""
News-Sperren aktualisieren (fuer sniper_eurusd.py).

Holt den Wirtschaftskalender (Forex Factory, diese + naechste Woche) und traegt jede
High-Impact-Nachricht fuer EUR oder USD als Sperrtag in news_sperren.csv ein
(Spalten: paar, datum (Berliner Datum), grund). Alte Eintraege (> 30 Tage) werden entfernt.
Laeuft taeglich per GitHub Actions (.github/workflows/news_update.yml). Nur Standardbibliothek.
"""
import csv
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
DATEI = os.path.join(HERE, "news_sperren.csv")
BERLIN = ZoneInfo("Europe/Berlin")
URLS = ["https://nfs.faireconomy.media/ff_calendar_thisweek.json",
        "https://nfs.faireconomy.media/ff_calendar_nextweek.json"]
PAARE = {"EURUSD": ("EUR", "USD")}
# Seit 15.12.2026 (Wunsch Noman): US-Inflationsdaten (CPI, PCE) zusaetzlich als Zeile "BTC" - der Markt-Bot
# eroeffnet 1 h vor bis 2 h nach der Veroeffentlichung keine neuen Trades (Uhrzeit steht im Grund, in UTC).
BTC_SPERRE = ("CPI", "PCE")


def lade_events():
    events, fehler = [], 0
    for url in URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Papier-Bot)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                events += json.loads(r.read().decode("utf-8"))
        except Exception as e:  # naechste Woche ist am Wochenanfang oft noch nicht da
            fehler += 1
            print(f"Kalender nicht erreichbar: {url} ({e})")
    return events, fehler


def main():
    alt = []
    try:
        with open(DATEI, encoding="utf-8") as f:
            alt = list(csv.DictReader(f))
    except FileNotFoundError:
        pass

    events, fehler = lade_events()
    neu = []
    for e in events:
        hoch = str(e.get("impact", "")).lower() == "high"
        if not hoch and not (e.get("country") == "USD" and any(k in str(e.get("title", "")) for k in BTC_SPERRE)):
            continue
        try:
            t = datetime.fromisoformat(str(e.get("date"))).astimezone(timezone.utc)
        except ValueError:
            continue
        titel = str(e.get("title", ""))
        if e.get("country") == "USD" and any(k in titel for k in BTC_SPERRE):
            neu.append({"paar": "BTC", "datum": t.astimezone(BERLIN).strftime("%Y-%m-%d"),
                        "grund": f"USD {titel} ({t.strftime('%d.%m. %H:%M')} UTC)"})
        for paar, waehrungen in PAARE.items():
            if hoch and e.get("country") in waehrungen:
                neu.append({"paar": paar, "datum": t.astimezone(BERLIN).strftime("%Y-%m-%d"),
                            "grund": f"{e.get('country')} {e.get('title')} ({t.strftime('%d.%m. %H:%M')} UTC)"})

    grenze = (datetime.now(BERLIN) - timedelta(days=30)).strftime("%Y-%m-%d")
    zeilen, gesehen = [], set()
    for r in alt + neu:
        key = (r["paar"], r["datum"], r["grund"])
        if r["datum"] >= grenze and key not in gesehen:
            gesehen.add(key)
            zeilen.append(r)
    zeilen.sort(key=lambda r: (r["datum"], r["paar"], r["grund"]))

    with open(DATEI, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["paar", "datum", "grund"])
        w.writeheader()
        w.writerows(zeilen)
    print(f"{len(events)} Termine geladen, {len(neu)} High-Impact EUR/USD, {len(zeilen)} Sperren in der Datei")
    if fehler == len(URLS):
        raise SystemExit("Wirtschaftskalender komplett nicht erreichbar - Sperren nicht aktualisiert")


if __name__ == "__main__":
    main()
