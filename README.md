# Papier-Bot
## NAS100 IBS-Signal (`nas100_ibs.py`, Workflow `nas100_ibs.yml`)
Mo–Fr 15:45 New York (≈ 21:45 deutsche Zeit): IBS des Nasdaq-100 (Yahoo NQ=F, Handelstag ab 18:00 NY bis zur 15:50-Kerze).
Kauf bei IBS < 0,15, Verkauf bei Schluss > Vortageshoch oder IBS > 0,70, spätestens nach 10 Tagen, nur long.
Telegram nur bei Kauf/Verkauf (manueller Start = Status). Trades landen im Papier-Journal `nas100_ibs_journal.csv`.
Ausführung von Hand auf dem BlackBull-Demokonto (NAS100, 0,1 Lot). Backtest: siehe Projekt-Doc `backtests/nasdaq-nas100.md`.
