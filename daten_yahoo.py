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
