# Papier-Bot

## News-Schatten PCE/BIP (`schatten_news.py`, Workflow `schatten_news.yml`, seit 08.12.2026)
Papier-Test ohne Echtgeld. An Tagen mit US-Kern-PCE bzw. US-BIP (08:30 New York, Forex-Factory-Kalender):
Richtung der ersten Stunde (08:29 -> 09:30 NY) bestimmen, um 09:30 NY bei PCE dagegen, bei BIP mit einsteigen,
um 15:55 NY aussteigen, kein Stop, 1,5 Pips Kosten. Telegram nur bei Einstieg und Ausstieg. Journal: `schatten_news_journal.csv`.
Backtest 2020-2026 (backtests/news_systeme.py): PCE +7,2 / blind +4,5 Pips, BIP +3,2 / blind +3,1 Pips je Trade -
einzige 2 von ~120 News-Kombis, die hielten, daher evtl. Zufall. Alle anderen News-Tests negativ (Projekt-Doc backtests/news-bot-eurusd.md).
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
