"""
NAS100 + S&P 500 IBS-Signal (Schluss nahe Tagestief kaufen) -> Telegram + Papier-Journal
Seit 25.11.2026 auch S&P 500 (ES=F, Journal spx500_ibs_journal.csv): gleiche Regel, Test Yahoo ^GSPC
2001-2014 Sharpe 0,70 / 2015-2026 Sharpe 1,03; Korrelation zu NAS100-IBS 0,54 -> halbe Groesse.

Regel (identisch zum EA IBS_NAS100 / Backtest BlackBull 2020-2026: 186 Trades, 68 % Treffer, PF 1,85):
  Handelstag   = ab 18:00 New York (wie der CFD-Tag bei BlackBull)
  Tageskerze   = Hoch/Tief vom Tagesbeginn bis zur 15:50-Kerze New York, Schluss = Schluss dieser Kerze
  IBS          = (Schluss - Tief) / (Hoch - Tief)
  Kauf         : IBS < 0,15 (kurz vor Kassaschluss, 21:55 deutsche Zeit)
  Verkauf      : Schluss > Vortageshoch  oder  IBS > 0,70  oder  nach 10 Handelstagen
  Nur long. Notstop-Vorschlag 5 ATR (im Backtest nie ausgeloest).
Datenquelle: Yahoo NQ=F (Nasdaq-100-Future, 5 Minuten). Der Abstand Future/CFD ist fast konstant,
der IBS ist davon unabhaengig. Yahoo liefert Futures ca. 10 Minuten verzoegert -> der Lauf um
15:45 New York nutzt die letzte verfuegbare Kerze (Stand wird in der Nachricht genannt).
Der Positionsstatus wird bei jedem Lauf aus den letzten 60 Tagen nachgerechnet (kein Speicher noetig).

Umgebungsvariablen:
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID   Pflicht fuer den Versand
  IMMER        "1" = immer Status senden (manueller Start), sonst nur bei Kauf/Verkauf
  OHNE_ZEITFENSTER "1" = Zeitfenster-Pruefung aus (zum Testen)
"""
import os, sys, csv
from datetime import datetime, timezone
import numpy as np
import pandas as pd

SYMBOL = "NQ=F"
# Maerkte: (Yahoo-Symbol, Name, Journal, Groessen-Hinweis(atr) )
MAERKTE = [
    ("NQ=F", "NAS100", "nas100_ibs_journal.csv", lambda atr: f"NAS100 0,1 Lot kaufen (≈ {atr*0.1:.0f} $ je ATR)"),
    ("ES=F", "S&P 500", "spx500_ibs_journal.csv", lambda atr: f"US500/SPX500 halb so viel Risiko wie NAS100: ca. 0,5 % des Kontos je ATR ({atr:.0f} Punkte)"),
]
NAME = "NAS100"
HINWEIS = MAERKTE[0][3]
IBS_IN, IBS_OUT, MAX_DAYS, STOP_ATR = 0.15, 0.70, 10, 5.0
TZ = "America/New_York"
JOURNAL = "nas100_ibs_journal.csv"


def lade():
    """laedt SYMBOL (wird je Markt gesetzt)"""
    import yfinance as yf
    df = yf.download(SYMBOL, period="60d", interval="5m", progress=False, auto_adjust=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
    idx = df.index if df.index.tz is not None else df.index.tz_localize("UTC")
    df.index = idx.tz_convert(TZ)
    return df


def tageskerzen(df, jetzt_ny):
    """Pro Handelstag (ab 18:00 NY) Hoch/Tief/Schluss bis einschliesslich 15:50-Kerze."""
    tag = (df.index + pd.Timedelta(hours=6)).date
    df = df.assign(tag=tag)
    zeit = df.index.hour * 60 + df.index.minute
    cut = df[zeit != 16 * 60 + 0]                                  # 16:00-16:55 gehoert nicht dazu
    cut = cut[~((cut.index.hour == 16) | ((cut.index.hour == 15) & (cut.index.minute > 50)))]
    g = cut.groupby("tag").agg(h=("high", "max"), l=("low", "min"), c=("close", "last"), letzte=("close", lambda s: s.index[-1]))
    g = g[pd.to_datetime(g.index).day_of_week < 5]
    heute = (jetzt_ny + pd.Timedelta(hours=6)).date()
    fertig = g["letzte"].apply(lambda t: t.hour == 15 and t.minute == 50)
    g["vollstaendig"] = fertig
    # fruehere unvollstaendige Tage (Feiertage, halbe Tage) weg, heute darf vorlaeufig sein
    g = g[g["vollstaendig"] | (pd.Index(g.index) == heute)]
    return g, heute


def auswerten(g):
    """Regel ueber die Historie nachrechnen. Gibt Liste der Aktionen und aktuellen Zustand zurueck."""
    h, l, c = g["h"].to_numpy(), g["l"].to_numpy(), g["c"].to_numpy()
    tr = np.maximum(h, np.r_[np.nan, c[:-1]]) - np.minimum(l, np.r_[np.nan, c[:-1]])
    tr[0] = h[0] - l[0]
    atr = pd.Series(tr).rolling(14).mean().to_numpy()
    ibs = np.where(h - l > 0, (c - l) / np.where(h - l > 0, h - l, 1), 0.5)
    pos, entry_i, aktionen = 0, None, []
    for i in range(len(c)):
        if pos == 1:
            held = i - entry_i
            grund = ("Schluss über Vortageshoch" if c[i] > h[i - 1] else
                     f"IBS {ibs[i]:.2f} > {IBS_OUT:.2f}" if ibs[i] > IBS_OUT else
                     f"Zeitstopp {held} Tage" if held >= MAX_DAYS else "")
            if grund:
                aktionen.append(dict(i=i, art="VERKAUFEN", grund=grund, preis=c[i], einstieg=c[entry_i], tage=held))
                pos = 0
        elif ibs[i] < IBS_IN and not np.isnan(atr[i]):
            pos, entry_i = 1, i
            aktionen.append(dict(i=i, art="KAUFEN", grund=f"IBS {ibs[i]:.2f}", preis=c[i], atr=atr[i]))
    return aktionen, pos, entry_i, ibs, atr


def sende(text):
    import requests
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    print(text)
    if not tok or not chat:
        print("(kein Telegram-Token gesetzt)")
        return
    r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", data={"chat_id": chat, "text": text}, timeout=30)
    print("Telegram:", r.status_code)


def schon_gemeldet(datum, aktion):
    """Wurde diese Aktion heute schon gemeldet? (mehrere Laeufe im Zeitfenster -> nur eine Nachricht)"""
    if not os.path.exists(JOURNAL):
        return False
    with open(JOURNAL, newline="", encoding="utf-8") as f:
        return any(r["datum"] == datum and r["aktion"] == aktion for r in csv.DictReader(f))


def journal(zeile):
    neu = not os.path.exists(JOURNAL)
    if not neu:
        with open(JOURNAL, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if rows and rows[-1]["datum"] == zeile["datum"] and rows[-1]["aktion"] == zeile["aktion"]:
            return
    with open(JOURNAL, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(zeile))
        if neu:
            w.writeheader()
        w.writerow(zeile)


def markt():
    jetzt_ny = pd.Timestamp(datetime.now(timezone.utc)).tz_convert(TZ)
    immer = os.environ.get("IMMER") == "1"
    minute = jetzt_ny.hour * 60 + jetzt_ny.minute
    if os.environ.get("OHNE_ZEITFENSTER") != "1" and not immer and not (15 * 60 + 45 <= minute <= 16 * 60 + 40):
        print(f"Ausserhalb des Zeitfensters ({jetzt_ny:%H:%M} New York) - nichts zu tun.")
        return
    if jetzt_ny.weekday() >= 5:
        print("Wochenende."); return

    df = lade()
    g, heute = tageskerzen(df, jetzt_ny)
    if len(g) < 20 or g.index[-1] != heute:
        msg = f"{NAME} IBS: keine Kurse für heute ({heute}) – Feiertag oder Datenproblem."
        print(msg)
        if immer:
            sende(msg)
        return
    aktionen, pos, entry_i, ibs, atr = auswerten(g)
    i = len(g) - 1
    stand = g["letzte"].iloc[-1]
    vorl = "" if g["vollstaendig"].iloc[-1] else f" (vorläufig, Kurse bis {stand:%H:%M} NY)"
    zu_spaet = minute > 16 * 60
    hinweis = "\n⚠️ Börse schon zu (GitHub hat verspätet gestartet) – nur fürs Papier-Journal." if zu_spaet else ""
    heute_akt = [a for a in aktionen if a["i"] == i]

    for a in heute_akt:
        if schon_gemeldet(str(heute), "KAUF" if a["art"] == "KAUFEN" else "VERKAUF") and not immer:
            print(f"{a['art']} für {heute} schon gemeldet – keine zweite Nachricht.")
            continue
        if a["art"] == "KAUFEN":
            stop = a["preis"] - STOP_ATR * a["atr"]
            text = (f"🟢 {NAME} IBS: KAUFEN{vorl}\n"
                    f"IBS {ibs[i]:.2f} (< {IBS_IN:.2f}) – Schluss nahe Tagestief\n"
                    f"Tag Hoch {g['h'].iloc[i]:.0f} / Tief {g['l'].iloc[i]:.0f}, Future {a['preis']:.0f}\n"
                    f"Auf dem Demokonto (nicht Gold-Konto 536494!): {HINWEIS(a['atr'])}\n"
                    f"Notstop: {STOP_ATR:.0f} ATR = {STOP_ATR*a['atr']:.0f} Punkte unter Einstieg\n"
                    f"Verkauf, wenn ein Schluss über {g['h'].iloc[i]:.0f} (Future) liegt oder IBS > {IBS_OUT:.2f}, spätestens nach {MAX_DAYS} Tagen{hinweis}")
            journal(dict(datum=str(heute), aktion="KAUF", preis=round(a["preis"], 1), ibs=round(ibs[i], 3), grund=a["grund"], punkte="", tage=""))
        else:
            pkt = a["preis"] - a["einstieg"]
            text = (f"🔴 {NAME} IBS: VERKAUFEN{vorl}\n"
                    f"Grund: {a['grund']}\n"
                    f"Einstieg {a['einstieg']:.0f} → jetzt {a['preis']:.0f} = {pkt:+.0f} Punkte nach {a['tage']} Tagen (Future){hinweis}")
            journal(dict(datum=str(heute), aktion="VERKAUF", preis=round(a["preis"], 1), ibs=round(ibs[i], 3), grund=a["grund"], punkte=round(pkt, 1), tage=a["tage"]))
        sende(text)

    if not heute_akt and immer:
        if pos == 1:
            st = f"Position offen seit {g.index[entry_i]} @ {g['c'].iloc[entry_i]:.0f} (Tag {i - entry_i}/{MAX_DAYS}), Verkauf bei Schluss > {g['h'].iloc[i]:.0f}"
        else:
            st = "keine Position"
        sende(f"{NAME} IBS Status{vorl}: IBS heute {ibs[i]:.2f} (Kauf < {IBS_IN:.2f}) | {st}")


def main():
    global SYMBOL, NAME, JOURNAL, HINWEIS
    for sym, name, jour, hinw in MAERKTE:
        SYMBOL, NAME, JOURNAL, HINWEIS = sym, name, jour, hinw
        print(f"--- {name} ({sym}) ---")
        try:
            markt()
        except Exception as e:      # ein Markt darf den anderen nicht blockieren
            print(f"Fehler bei {name}: {e}")


if __name__ == "__main__":
    main()
