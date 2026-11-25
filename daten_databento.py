"""Gold-Future GC (CME/COMEX) Stundenkerzen mit echtem Boersenvolumen von Databento.
Fortlaufender Kontrakt GC.v.0 (jeweils der Kontrakt mit dem hoechsten Volumen).
Prueft vorher die Kosten (Abbruch ueber MAX_USD). Ergebnis: daten/databento/gc_h1.csv (UTC).
API-Schluessel kommt aus dem GitHub-Secret DATABENTO_API_KEY. Handelt nichts, sendet nichts."""
import os
import sys

import databento as db
import pandas as pd

MAX_USD = 5.0
START = "2010-06-07"
ENDE = (pd.Timestamp.utcnow().normalize() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")

schluessel = os.environ.get("DATABENTO_API_KEY", "")
# Pruefung ohne den Schluessel anzuzeigen
print(f"Schluessel-Pruefung: Laenge {len(schluessel)}, beginnt mit 'db-': {schluessel.strip().startswith('db-')}, "
      f"Leerzeichen/Zeilenumbruch am Rand: {schluessel != schluessel.strip()}, Leerzeichen innen: {' ' in schluessel.strip()}")
schluessel = schluessel.strip()
if not schluessel:
    sys.exit("Kein Schluessel im Secret DATABENTO_API_KEY gefunden")
client = db.Historical(schluessel)
abfrage = dict(dataset="GLBX.MDP3", schema="ohlcv-1h", symbols=["GC.v.0"], stype_in="continuous",
               start=START, end=ENDE)
kosten = client.metadata.get_cost(**abfrage)
print(f"Kosten laut Databento: {kosten:.4f} USD ({START} bis {ENDE})")
if kosten > MAX_USD:
    sys.exit(f"Abbruch: Kosten {kosten:.2f} USD > {MAX_USD} USD")

df = client.timeseries.get_range(**abfrage).to_df()
df = df.reset_index()[["ts_event", "open", "high", "low", "close", "volume"]]
df["ts_event"] = pd.to_datetime(df.ts_event, utc=True)
os.makedirs("daten/databento", exist_ok=True)
df.to_csv("daten/databento/gc_h1.csv", index=False)
print(len(df), "Stunden", df.ts_event.iloc[0], "->", df.ts_event.iloc[-1])
