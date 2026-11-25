"""Tageskurse von Yahoo fuer Portfolio- und Strategie-Forschung -> daten/yahoo/<name>_d1.csv
(Claude erreicht Yahoo nicht direkt, deshalb ueber GitHub Actions.) Handelt nichts, sendet nichts."""
import os
import pandas as pd
import yfinance as yf

SYM = {"ndx": "^NDX", "nq_f": "NQ=F", "spx": "^GSPC", "gold_f": "GC=F", "silber_f": "SI=F", "oel_f": "CL=F",
       "dax": "^GDAXI", "rut": "^RUT", "dji": "^DJI", "ftse": "^FTSE", "n225": "^N225", "stoxx50": "^STOXX50E", "rty_f": "RTY=F", "ym_f": "YM=F", "btc": "BTC-USD", "eurusd": "EURUSD=X", "usdjpy": "JPY=X", "us10y": "^TNX", "vix": "^VIX"}

os.makedirs("daten/yahoo", exist_ok=True)
for name, s in SYM.items():
    try:
        d = yf.download(s, period="max", interval="1d", progress=False, auto_adjust=False)
        if isinstance(d.columns, pd.MultiIndex):
            d.columns = d.columns.get_level_values(0)
        d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
        d.index.name = "datum"
        d.to_csv(f"daten/yahoo/{name}_d1.csv")
        print(name, s, len(d), d.index[0].date(), "->", d.index[-1].date())
    except Exception as e:
        print("Fehler", name, s, e)

# Stundenkerzen (Yahoo liefert 60m nur ~730 Tage): echtes Boersenvolumen Gold-Future fuer den Volumen-Vergleich
for name, s in {"gold_f": "GC=F"}.items():
    try:
        d = yf.download(s, period="730d", interval="60m", progress=False, auto_adjust=False)
        if isinstance(d.columns, pd.MultiIndex):
            d.columns = d.columns.get_level_values(0)
        d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
        d.index = pd.to_datetime(d.index, utc=True)
        d.index.name = "zeit_utc"
        neu = f"daten/yahoo/{name}_h1.csv"
        if os.path.exists(neu):   # alte Stunden behalten, damit die Historie waechst
            alt = pd.read_csv(neu, index_col=0, parse_dates=True)
            alt.index = pd.to_datetime(alt.index, utc=True)
            d = pd.concat([alt[~alt.index.isin(d.index)], d]).sort_index()
        d.to_csv(neu)
        print(name, "60m", len(d), d.index[0], "->", d.index[-1])
    except Exception as e:
        print("Fehler 60m", name, s, e)
