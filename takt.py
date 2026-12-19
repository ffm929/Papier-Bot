#!/usr/bin/env python3
"""Takt: zuverlässiger Zeitplan für alle Bots (GitHub-Cron verschluckt/verspätet Läufe).
Läuft als Schleife in .github/workflows/takt.yml (max. ~5 h 45 min), startet die Workflows
per workflow_dispatch zur exakten Minute und startet sich am Ende selbst neu.
Zeiten in UTC (wie die früheren cron-Einträge). Nur Standardbibliothek."""
import json, os, time, urllib.request
from datetime import datetime, timezone

REPO = os.environ.get("GITHUB_REPOSITORY", "ffm929/Papier-Bot")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
LAUFZEIT = int(os.environ.get("TAKT_LAUFZEIT_MIN", "345")) * 60
WT = range(0, 5)          # Mo-Fr (weekday 0-4)
ALLE = range(0, 7)


def plan(n):
    """Liste (workflow-datei, inputs) für die Minute n (UTC)."""
    wd, h, m = n.weekday(), n.hour, n.minute
    out = []
    # sniper_eurusd.yml ab 11.12.2026 ersetzt durch den EA EURUSD_Sniper_Melder (BlackBull-Kurse, MetaTrader-VPS).
    # Laeuft nur noch bis heute 21:30 Berlin, damit das offene Signal vom 11.12. (Sell Limit 1.08671) zu Ende gemeldet wird.
    if wd in WT and 5 <= h <= 20 and m in (4, 19, 34, 49) and n < datetime(2026, 12, 11, 20, 40, tzinfo=timezone.utc):
        out.append(("sniper_eurusd.yml", {"immer": "0"}))
    # smc.yml (alter SMC-Alarm 4H-OB + 15m-CHoCH) am 03.12.2026 auf Nomans Wunsch abgeschaltet, ersetzt durch vp_smc.yml
    if m % 5 == 1:
        out.append(("markt_bot.yml", {"immer": "0"}))   # BTC Markt-Bot, alle 5 Min, 7 Tage
    # vp_smc.yml (VP+SMC EURUSD) am 14.12.2026 auf Nomans Wunsch abgeschaltet - nur noch Sniper-Melder (EA)
    # nas100_ibs.yml (NAS100 + S&P500 IBS-Signal) am 10.12.2026 auf Nomans Wunsch abgeschaltet
    if wd in (6, 0, 1, 2, 3, 4) and (h, m) == (4, 40):
        out.append(("news_update.yml", {}))
    # schatten_carry_sentiment.yml (Schatten-Test Carry + Masse) am 19.12.2026 auf Nomans Wunsch abgeschaltet
    if wd in WT and (h, m) == (22, 20):
        out.append(("eurgbp_signal.yml", {}))
    # main.yml (Papier-Signale MA 50/200, 13 Maerkte inkl. NAS100) am 16.12.2026 auf Nomans Wunsch abgeschaltet
    # hl_btc.yml (BTC-Momentum 84 Tage, Hyperliquid) am 10.12.2026 auf Nomans Wunsch abgeschaltet: nur noch kurzfristige Trades (Markt-Bot)
    if wd in WT and (h, m) in {(13, 35), (14, 35), (21, 5)}:
        out.append(("schatten_news.yml", {}))   # News-Schatten PCE/BIP (Einstieg 09:30 NY, Ausstieg 15:55 NY)
    if wd in WT and (h, m) == (22, 25):
        out.append(("schatten_usdjpy.yml", {"immer": "0"}))
    if wd in ALLE and (h, m) == (22, 35):
        out.append(("hl_eth.yml", {"immer": "0"}))
    if (wd in WT and h in (1, 7, 13, 19) and m == 23) or (wd == 5 and (h, m) == (7, 23)):
        out.append(("gc_schatten.yml", {}))
    if wd == 6 and (h, m) == (19, 3):
        out.append(("markt_auswertung.yml", {}))      # Markt-Bot Wochen-Auswertung, sonntags 20:03 Berlin (seit 10.12.2026)
    if wd == 5 and (h, m) == (6, 17):
        out.append(("daten_yahoo.yml", {}))
    if wd == 5 and (h, m) == (6, 41):
        out.append(("gold_forschung.yml", {}))
    return out


def dispatch(wf, inputs):
    url = "https://api.github.com/repos/%s/actions/workflows/%s/dispatches" % (REPO, wf)
    body = json.dumps({"ref": "main", "inputs": inputs}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "takt"})
    for versuch in range(3):
        try:
            urllib.request.urlopen(req, timeout=30)
            print(datetime.now(timezone.utc).strftime("%H:%M:%S"), "gestartet:", wf, flush=True)
            return
        except Exception as e:
            print("Fehler", wf, e, flush=True)
            time.sleep(10)


def main():
    start = time.time()
    erledigt = set()
    while time.time() - start < LAUFZEIT:
        n = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        for wf, inp in plan(n):
            key = (wf, n.isoformat())
            if key not in erledigt:
                erledigt.add(key)
                dispatch(wf, inp)
        time.sleep(20)
    dispatch("takt.yml", {})      # Kette fortsetzen


if __name__ == "__main__":
    main()
