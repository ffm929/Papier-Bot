"""
Schattentest „Gold-Bot mit echtem Future-Volumen“ (seit 26.11.2026)

Rechnet die Regeln des Gold-Bots (Gold_RVOL_Breakout v1.06, siehe gold_forschung.bot_trades)
auf dem Gold-Future GC=F (Yahoo, 60 min, Preis UND echtes Boersenvolumen) und schreibt alle
Trades ab START ins Journal forschung/gc_schatten_journal.csv.

Zweck: vorwaerts pruefen, ob echtes Boersenvolumen bessere/mehr Signale liefert als das
BlackBull-Tick-Volumen des Live-Bots (Backtest 08/2024-11/2026: 312 statt 165 Trades,
gleiche Qualitaet je Trade). Handelt nichts, sendet nichts. Der Live-Bot bleibt unveraendert.

Jeder Lauf rechnet die letzten ~60 Tage neu (Yahoo-Fenster) und fuehrt das Journal fort:
abgeschlossene Trades bleiben stehen, offene/neue werden aktualisiert. Deshalb schaden
verspaetete oder ausgefallene GitHub-Laeufe nicht.
Hinweis: Yahoo-Futurekurse sind ~10 min verzoegert; der Schattentest bucht wie der Backtest
zur Eroeffnung der Folgekerze (Verzoegerungskosten sind hier NICHT enthalten).
"""
import importlib.util
import os

import pandas as pd
import yfinance as yf

START = pd.Timestamp("2026-11-26", tz="UTC")
JOURNAL = "forschung/gc_schatten_journal.csv"

spec = importlib.util.spec_from_file_location("gf", "gold_forschung.py")
gf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gf)


def lade_gc():
    d = yf.download("GC=F", period="60d", interval="60m", progress=False, auto_adjust=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
    d.index = pd.to_datetime(d.index, utc=True)
    d = d[d.volume > 0]
    # die laufende (unfertige) Stunde weglassen
    jetzt = pd.Timestamp.now(tz="UTC").floor("h")
    d = d[d.index < jetzt]
    d = d.reset_index().rename(columns={d.index.name or "index": "t"})
    d.columns = ["t"] + list(d.columns[1:])
    return d


def main():
    d = lade_gc()
    print("GC=F 60m:", len(d), "Kerzen", d.t.iloc[0], "->", d.t.iloc[-1])
    T = gf.bot_trades(d)
    T = T[T.t >= START].copy()
    T["richtung"] = T.dir.map({1: "LONG", -1: "SHORT"})
    T["signal_utc"] = T.t.dt.strftime("%Y-%m-%d %H:%M")
    neu = T[["signal_utc", "richtung", "einstieg", "atr", "art", "R", "offen"]].copy()
    neu["einstieg"] = neu.einstieg.round(2)
    neu["atr"] = neu.atr.round(2)
    neu["R"] = neu.R.round(3)

    os.makedirs("forschung", exist_ok=True)
    if os.path.exists(JOURNAL):
        alt = pd.read_csv(JOURNAL)
        # abgeschlossene alte Trades, die nicht mehr im 60-Tage-Fenster neu berechnet werden, behalten
        fenster_start = (d.t.iloc[0] + pd.Timedelta(days=25)).strftime("%Y-%m-%d %H:%M")
        behalten = alt[(alt.signal_utc < fenster_start) & (alt.offen.astype(str) == "False")]
        neu = neu[neu.signal_utc >= fenster_start]
        journal = pd.concat([behalten, neu]).drop_duplicates("signal_utc", keep="last").sort_values("signal_utc")
    else:
        journal = neu
    journal.to_csv(JOURNAL, index=False)

    fertig = journal[journal.offen.astype(str) == "False"]
    print(f"Journal: {len(journal)} Trades ({len(fertig)} abgeschlossen)", end="")
    if len(fertig):
        print(f", Treffer {(fertig.R > 0).mean() * 100:.0f} %, Summe {fertig.R.sum():+.2f} R")
    else:
        print()
    print(journal.tail(5).to_string(index=False))


if __name__ == "__main__":
    main()
