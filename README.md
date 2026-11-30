# Papier-Bot

## Sniper EURUSD (`sniper_eurusd.py`, Workflow `sniper_eurusd.yml`, seit 30.11.2026)
Alle 15 Min Mo–Fr: sucht Sniper-Einstiege auf EURUSD 15m (Yahoo EURUSD=X) mit dem Daily-Trend (EMA20).
Telegram bei neuem Signal (Limit, SL, TP, CRV, Lot für 5 € Risiko), Auslösung, Ende und Verfall.
Keine Nachtrades: Signale nur 08–19 Uhr Berlin, Limit verfällt 21:00, Trade wird 21:30 geschlossen.
Gesperrt an Fed-/EZB-Tagen, News-Tagen (`news_sperren.csv`), NFP-Freitag, 24.12.–1.1.
Ungetestete Regeln (Offline-Prüfung 16 Monate: 17 Trades, +6,6 R – Stichprobe zu klein). Journal: `sniper_journal.csv`.
## NAS100 IBS-Signal (`nas100_ibs.py`, Workflow `nas100_ibs.yml`)
Mo–Fr 15:45 New York (≈ 21:45 deutsche Zeit): IBS des Nasdaq-100 (Yahoo NQ=F, Handelstag ab 18:00 NY bis zur 15:50-Kerze).
Kauf bei IBS < 0,15, Verkauf bei Schluss > Vortageshoch oder IBS > 0,70, spätestens nach 10 Tagen, nur long.
Telegram nur bei Kauf/Verkauf (manueller Start = Status). Trades landen im Papier-Journal `nas100_ibs_journal.csv`.
Ausführung von Hand auf dem BlackBull-Demokonto (NAS100, 0,1 Lot). Backtest: siehe Projekt-Doc `backtests/nasdaq-nas100.md`.
