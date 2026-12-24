#!/usr/bin/env python3
"""
Markt-Bot BTC -> Telegram (seit 06.12.2026, Wunsch Noman: ein Bot, der alle Infos zusammenfasst und nur meldet,
wenn KAUFEN oder VERKAUFEN gilt). Laeuft alle 5 Minuten ueber takt.py, schreibt nur \"BTC: KAUFEN\" / \"BTC: VERKAUFEN\" bei neuem Signal und
\"BTC: Position schliessen\", wenn der Papier-Trade Ziel oder Stop erreicht (Details nur im Log). Keine Order, nur Nachrichten.

Bausteine (je Punkte, Summe = Score):
  T  Trend          Tagesschluss vs. vor 84 Tagen (+-1) und 4H-EMA20 vs. EMA50 (+-1)
  F  Funding/OI     Hyperliquid: Funding stark negativ = Short-Squeeze-Futter (+1), stark positiv (-1);
                    OI steigt + Kurs faellt = neue Shorts (-1), OI steigt + Kurs steigt = neue Longs (+1)
  O  Orderbuch      Druck wie Coinglass 'Orderbook Pressure' (seit 07.12.): Kaeuferanteil +-1/2/5 % gewichtet 50/30/20,
                    Coinbase Spot + OKX + Hyperliquid: > 60 % (+1), < 40 % (-1); sonst Verschiebung >= 10 Punkte in 1 h (+-1)
  L  Liquidationen  OKX, letzte Stunde: Shorts liquidiert >> Longs (+1, Squeeze laeuft), umgekehrt (-1)
  S  Stimmung       Fear & Greed <= 15 (+1, extreme Angst), >= 80 (-1, extreme Gier)
  I  Institutionen  News der letzten 12 h (CoinDesk, Cointelegraph, Decrypt): Verkauf/Abfluss bei
                    BlackRock/ETF/Strategy/Saylor/Regierungen/Minern (-), Kauf/Zufluss (+), max. +-2;
                    dazu Druck-Faktor: Kurs > 25 % unter Strategys Einstand (75.424 $) und Verkaufs-News = -1 extra
  M  Makro          Fed-Zinserhoehung/heisse Inflation (-), Zinssenkung (+) aus den News, max. +-1
  -- seit 07.12.2026 (Wunsch Noman: der Bot soll dieselben Daten sehen wie er auf Coinglass) --
  C  Spot/Perp-CVD  OKX Taker-Volumen letzte Stunde: Kurs steigt, aber Spot verkauft netto und nur Perps kaufen
                    = hohler Anstieg (-1); Kurs faellt, Spot kauft, Perps verkaufen = Spot faengt auf (+1);
                    beide Maerkte deutlich in dieselbe Richtung = echter Fluss (+-1)
  W  Waende         Grosse Orders (Coinbase Spot, OKX Perp, Hyperliquid) alle 5 Min gemerkt, mit Alter und
                    Spoof-Filter (seit 07.12.): gefressen / kurz vor Beruehrung weggezogen (Spoof) / alt weggezogen
                    zaehlen, junge oder mitwandernde Waende nicht; netto >= 10 Mio $ in 30 Min -> +-1.
                    Junge Waende (< 15 Min) zaehlen auch beim Orderbuch-Druck nicht mit.
  H  Liq-Cluster    Geschaetzte Liquidations-Heatmap aus OKX-OI-Zuwachs je Stunde (Hebel-Mix 10/25/50/100x):
                    Short-Liquidationen ueber dem Kurs (+-3 %) >= 1,5 x Long-Liquidationen darunter = Magnet hoch (+1),
                    umgekehrt (-1). Grobe Schaetzung, keine echte Coinglass-Heatmap.
  P  Max Pain       Deribit-Optionen, naechster Verfall: liegt er < 36 h entfernt und der Kurs > 1,5 % vom
                    Max-Pain-Preis weg, zieht es Richtung Max Pain (+-1)
  E  ETF-Fluesse    US-Spot-ETFs (Farside), letzter Handelstag: Abfluss <= -300 Mio $ (-1), Zufluss >= +300 Mio $ (+1)
Signal (seit 07.12.: 12 Bausteine): Score >= +5 KAUFEN, <= -5 VERKAUFEN (mindestens 3 Bausteine in
Signalrichtung), sonst nichts. Danach Qualitaetsfilter (veto): nie gegen den Trend, hoechstens ein Fluss-Baustein
(Funding/OI, Orderbuch, Liquidationen, Spot/Perp, Waende, Liq-Cluster) dagegen, keine echte Wand
(>= 30 Min, >= 10 Mio $) zwischen Einstieg und 1R. Verworfene Signale in markt_state.json.
Sperre: Fed-Tag ab 18 Uhr bis Folgetag 02 Uhr Berlin -> kein neues Signal.
Papier-Trade: Einstieg Kurs, Stop 1,5 x ATR(14, 1h) jenseits, Ziel 2R; ein Trade gleichzeitig; neues Signal
erst nach Ende des alten.
Ziel vor Wand (seit 10.12.2026): steht eine echte Wand (>= 30 Min, >= 5 Mio $) hoechstens 0,3 R vor einem Ziel
(1R-Teilgewinn oder 2R), wird das Ziel knapp davor gelegt - jeden Lauf neu, Wand weg = Originalziel zurueck,
nie weiter weg. Aus mit Variable ZIEL_WAND=0. Journal: bester Kurs, Originalziel erreicht?, verpasst um $,
runde Zahl am Wendepunkt, Wand kurz vor dem Ziel -> Auswertung, ob Ziele oft knapp verpasst werden. Journal markt_journal.csv, jede Messung in markt_log.csv (fuer die Auswertung).
Wochen-Auswertung (seit 10.12.2026, Wunsch Noman): markt_auswertung.py schickt sonntags per Telegram Trades, Trefferquote,
R und welche Bausteine bei Gewinnern/Verlierern dafuer waren. Aendert keine Regeln - das entscheidet Noman.

UNGETESTET: Die Einzelbausteine hatten in frueheren Tests allein keinen Vorteil (Liquiditaet, Funding, Fear&Greed).
Das Papier-Journal entscheidet. Kursquelle Hyperliquid BTC-Perp.
Automatisch handeln (seit 07.12.): hl_markt.py, nur in einer eigenen Hyperliquid-Wallet (Secrets HL2_*).
Stop-Karte (seit 16.12.2026, nur beobachten): echte Stops, TPs und Liquidationspreise der Wale + 450 aktivsten
Hyperliquid-Trader, 40 Wallets pro Lauf, stuendlich -> markt_stops.csv. Kaskaden-Druck (seit 16.12.2026, nur beobachten):
Stops/Liquidationen im naechsten 1 % / Gegenorders im Orderbuch; Nachpruefung je Stop-Haufen -> markt_kaskaden.csv, pro Trade Filter "stops" (mit/gegen/neutral) fuer die Wochen-Auswertung.
Trendfilter (seit 17.12.2026, Wunsch Noman: nur Trends handeln, keine Stoesse, die in Seitwaerts kippen):
Signal nur, wenn 84T und 4H beide in Signalrichtung zeigen, ADX(14, 1h) >= 25 oder Choppiness <= 40 und der OI
in der letzten Stunde nicht > 1 % gefallen ist. Blockierte Signale laufen als Schatten-Trade -> markt_trendfilter.csv
(Wochen-Auswertung vergleicht). Variable TREND_FILTER=0 = nur beobachten statt blockieren.
Ziel-Schatten (seit 18.12.2026, Wunsch Noman, nur beobachten): beim Trade zusaetzlich gemerkt, wo das Ziel laege,
wenn man es knapp vor einen alten Umkehrpunkt (Swing-Tief/-Hoch der letzten 7 Tage mit >= 1 % Reaktion) oder eine
runde 500er-Zahl zieht (hoechstens 0,3 R vor dem Ziel). Ergebnis je Variante -> markt_ziel_schatten.csv, Vergleich
in der Wochen-Auswertung. Echte Ziele bleiben unveraendert.
Einstiegs-Zone (seit 18.12.2026, nur beobachten): pro Trade Filter "level" (alter Umkehrpunkt <= 0,5 R vor dem
Einstieg) und "abpraller" (Abpraller in der Zone um den Einstieg, letzte 24 h) -> Vergleich in der Wochen-Auswertung.
Retest-Schatten (seit 18.12.2026, Wunsch Noman, nur beobachten): bei jedem Signal zusaetzlich ein Limit-Einstieg
1/3 R weiter gegen die Richtung (gleicher Stop/Ziel, 12 h Frist) -> markt_retest_schatten.csv. Wochen-Auswertung
vergleicht: sofort einsteigen / immer auf Retest warten / nur an einer Abprall-Zone warten.
Dazu Volumen im Ruecksetzer (Hyperliquid 5-Min-Kerzen gegen die Richtung vs. Ø der 24 h davor): leise < 0,8x,
laut > 1,2x -> Vergleich, ob leise Ruecksetzer die besseren Retest-Einstiege sind.
Spuren grosser Player (seit 18.12.2026, Wunsch Noman, nur beobachten): Coinbase-Praemie (Coinbase BTC-USD vs.
OKX BTC-USDC, Ø 1 h) und Absorption (viel Taker-Verkauf/-Kauf bei >= 1,2x Volumen, Kurs bewegt sich kaum) ->
stuendlich markt_spuren.csv, pro Trade Filter "cb" und "absorption" (mit/gegen) fuer die Wochen-Auswertung.
Bounce-Gefahr L14 (seit 19.12.2026, aus Nomans Tagesrueckblick, nur beobachten): Trend -2, F&G <= 10, 4h-CVD
dreht binnen 1 h von negativ auf positiv -> Filter "bounce" beim Einstieg + Schatten-Ausstieg im offenen Trade
(markt_bounce_schatten.csv), Vergleich in der Wochen-Auswertung. Gespiegelt fuer Longs.
Stop-Abstand-Schatten (seit 19.12.2026, Wunsch Noman, nur beobachten): je Signal 9 Varianten Stop 1,0/1,5/2,0 ATR
x Ziel 1,5/2/3 R -> markt_stop_schatten.csv, Vergleich (Trefferquote, Summe R) in der Wochen-Auswertung.
Haufen-Stop-Schatten (seit 21.12.2026, Wunsch Noman, nur beobachten): Liegt der groesste Stop-Haufen (Stop-Karte,
>= 3 Mio $) an oder hinter unserem Stop, Schatten-Stop 0,1 % hinter den Haufen (max. 2 R), gleiches Ziel und
gleiches $-Risiko -> markt_haufen_schatten.csv, Vergleich mit dem echten Stop in der Wochen-Auswertung.
Dazu Variante "Wand": Stop knapp hinter die erste echte Gegen-Wand (Short: Verkaufswand darueber) 0,3-2 R vom Einstieg.
Teilverkauf-Schatten (seit 21.12.2026, Wunsch Noman): je Signal halb (1R/2R, echt) vs. drittel (0,7/1,4/2R) vs. ganz (2R),
nach dem ersten Teilziel Stop auf Einstieg -> markt_teil_schatten.csv (alte Trades einmalig nachgetragen).
Befehle: python markt_bot.py | python markt_bot.py status | python markt_bot.py selftest
Nur Standardbibliothek.
"""
import csv
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
HERE = os.path.dirname(os.path.abspath(__file__))
DATEN = os.environ.get("MARKT_DIR", HERE)     # GitHub: eigener Branch "markt-daten", damit main nicht alle 5 Min einen Commit bekommt
STATE = os.path.join(DATEN, "markt_state.json")
JOURNAL = os.path.join(DATEN, "markt_journal.csv")
LOG = os.path.join(DATEN, "markt_log.csv")
HL = "https://api.hyperliquid.xyz/info"
STRATEGY_EINSTAND = 75424.0
FED = {"2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
       "2027-10-27", "2027-11-17"}
SCHWELLE = 5
MIN_BAUSTEINE = 3
HEBEL = {10: 0.3, 25: 0.3, 50: 0.25, 100: 0.15}   # angenommene Verteilung neuer Positionen
RSS = ["https://www.coindesk.com/arc/outboundfeeds/rss/", "https://cointelegraph.com/rss", "https://decrypt.co/feed"]
INST = r"(blackrock|ibit|etf|strategy|saylor|microstrategy|fidelity|grayscale|government|mt\.? ?gox|miner|whale|treasur|tesla|bitmine|metaplanet)"
NEG = r"(sell|sold|selling|dump|outflow|redemption|liquidat|offload|unload|transfer.{0,20}exchange|capitulat)"
POS = r"(buy|bought|buying|purchas|acquir|inflow|accumulat|adds? .{0,15}(btc|bitcoin))"
MAKRO_NEG = r"(rate hike|hikes? rates|hiking rates|raise[sd]? rates|hawkish|hot(ter)? inflation|cpi (beats|hotter|rises))"
MAKRO_POS = r"(rate cut|cuts rates|dovish|cooling inflation|cpi (cools|falls|misses))"


# ------------------------------------------------------------------ Netz
def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 markt-bot"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def hl(body):
    for v in range(3):
        try:
            req = urllib.request.Request(HL, json.dumps(body).encode(), {"Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=20).read())
        except Exception as e:
            err = e
            time.sleep(2 + 2 * v)
    raise err


def hl_kurz(body):
    """Wie hl(), aber nur ein zweiter Versuch nach 1 s (Stop-Karte: viele Abfragen, bei 429 lieber abbrechen)."""
    for v in range(2):
        try:
            req = urllib.request.Request(HL, json.dumps(body).encode(), {"Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=15).read())
        except Exception as e:
            err = e
            time.sleep(1)
    raise err


def kerzen(interval, tage):
    end = int(time.time() * 1000)
    k = hl({"type": "candleSnapshot", "req": {"coin": "BTC", "interval": interval, "startTime": end - tage * 86400000, "endTime": end}})
    return [{"t": int(x["t"]) // 1000, "o": float(x["o"]), "h": float(x["h"]), "l": float(x["l"]), "c": float(x["c"]),
             "v": float(x.get("v") or 0)} for x in k]


def zahl(x, nk=0, vz=False):
    """Deutsche Schreibweise: 49756 -> '49.756', 8.02 -> '8,02' (Wunsch Noman 10.12.: Tausenderpunkt in Telegram)."""
    s = format(x, ("+" if vz else "") + ",." + str(nk) + "f")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def telegram(msg):
    print(msg + "\n")
    tok, chat = os.environ.get("TELEGRAM_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not chat:
        return
    try:
        data = urllib.parse.urlencode({"chat_id": chat, "text": msg}).encode()
        urllib.request.urlopen(urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % tok, data=data), timeout=20)
    except Exception as e:
        print("Telegram-Fehler:", e)


# ------------------------------------------------------------------ Bausteine
def ema(vals, n):
    a, e = 2 / (n + 1), vals[0]
    for v in vals:
        e = a * v + (1 - a) * e
    return e


def atr(b, n=14):
    tr = [max(b[i]["h"], b[i - 1]["c"]) - min(b[i]["l"], b[i - 1]["c"]) for i in range(1, len(b))]
    return sum(tr[-n:]) / min(n, len(tr)) if tr else 0


WALE_URL = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
WALE_N = 30
STOP_N = 450                   # Stop-Karte: zusaetzlich die 450 aktivsten Trader (Wochenvolumen, Konto >= 10.000 $)
STOP_BATCH = 40                # Stop-Karte: so viele Wallets pro Lauf (alle 5 Min) -> Liste in ~1 h einmal durch
STOP_STUFE = 250               # Stop-Karte: Preise in 250-$-Stufen zusammenfassen
STOPS_LOG = os.path.join(DATEN, "markt_stops.csv")


def wale_update(st, now):
    """Seit 15.12.2026 (Wunsch Noman, nur Hyperliquid-Daten): grosse, erfolgreiche Hyperliquid-Wallets.
    Liste 1x am Tag aus der Hyperliquid-Rangliste (Kontowert >= 100.000 $, Monat und Gesamt im Plus, Top 30 nach
    Monatsgewinn), ihre BTC-Positionen 1x pro Stunde. NUR beobachten - zaehlt nicht zur Punktzahl."""
    if (now - float(st.get("wale_liste_t") or 0) > 86400 or not st.get("wale_liste")
            or st.get("stop_n") != STOP_N):
        rows = json.loads(get(WALE_URL, timeout=60)).get("leaderboardRows", [])
        gut, gross = [], []
        for x in rows:
            w = {k: v for k, v in x.get("windowPerformances", [])}
            try:
                av = float(x.get("accountValue") or 0)
                mon, alle = float(w["month"]["pnl"]), float(w["allTime"]["pnl"])
            except (KeyError, TypeError, ValueError):
                continue
            if av >= 100000 and mon > 0 and alle > 0:
                gut.append((mon, x["ethAddress"]))
            try:
                vlm = float(w["week"]["vlm"])
            except (KeyError, TypeError, ValueError):
                vlm = 0.0
            if av >= 10000:
                gross.append((vlm, av, x["ethAddress"]))   # ohne Volumen-Angabe zaehlt die Kontogroesse
        st["wale_liste"] = [a for _, a in sorted(gut, reverse=True)[:WALE_N]]
        # seit 16.12.2026: fuer die Stop-Karte zusaetzlich die aktivsten Trader (Wochenvolumen, egal ob im Plus)
        st["stop_liste"] = [a for _, _, a in sorted(gross, reverse=True)[:STOP_N]]
        st["stop_n"] = STOP_N
        st["wale_liste_t"] = now
        print("Wale: neue Liste, %d Wallets (aus %d), Stop-Karte %d aktive Trader" % (
            len(st["wale_liste"]), len(rows), len(st["stop_liste"])))
    if now - float((st.get("wale") or {}).get("t") or 0) < 3300:
        return st["wale"]
    lang = kurz = 0.0
    nl = ns = 0
    for a in st["wale_liste"]:
        try:
            cs = hl({"type": "clearinghouseState", "user": a})
        except Exception:
            continue
        for ap in cs.get("assetPositions", []):
            p = ap.get("position", {})
            if p.get("coin") == "BTC":
                wert = float(p.get("positionValue") or 0)
                if float(p.get("szi") or 0) > 0:
                    lang += wert; nl += 1
                elif float(p.get("szi") or 0) < 0:
                    kurz += wert; ns += 1
        time.sleep(0.2)
    ges = lang + kurz
    quote = (lang - kurz) / ges if ges else 0.0
    st["wale"] = {"t": now, "long_usd": lang, "short_usd": kurz, "n_long": nl, "n_short": ns, "quote": quote,
                  "seite": "long" if quote > 0.2 else ("short" if quote < -0.2 else "neutral")}
    return st["wale"]


def stop_karte(st, now, kurs):
    """Seit 16.12.2026 (Wunsch Noman: sehen, wo Kaeufer und Verkaeufer ihre Stops haben). Bei Hyperliquid ist
    alles oeffentlich: fuer die 30 Wale und die ~450 aktivsten Trader der Rangliste (Wochenvolumen, Konto
    >= 10.000 $) die BTC-Position mit Liquidationspreis und die offenen Stop-/TP-Orders abfragen.
    Jeder Lauf (alle 5 Min) fragt 40 Wallets ab -> nach ~1 h ist die Liste einmal durch; die Karte nutzt
    alle Wallets, die hoechstens 2 h alt sind. (Erster Versuch nur mit den groessten Konten: dort gab es
    keine sichtbaren Stops und keine Liquidationen in Kursnaehe.) Ergebnis in 250-$-Stufen:
      long_stop / long_liq   unter dem Kurs - werden sie getroffen, wird VERKAUFT (Treibstoff nach unten)
      short_stop / short_liq ueber dem Kurs - werden sie getroffen, wird GEKAUFT (Treibstoff nach oben)
      tp_verkauf / tp_kauf   Gewinnmitnahmen (Bremse)
    NUR beobachten - zaehlt nicht zur Punktzahl, blockiert nichts. Echte Daten, aber nur ein Ausschnitt
    (eine Boerse, einige hundert Wallets; viele Haendler setzen Stops gar nicht sichtbar)."""
    pool = list(dict.fromkeys((st.get("wale_liste") or []) + (st.get("stop_liste") or [])))
    if not pool:
        return st.get("stops")
    daten = st.get("stop_wallets") or {}
    i = int(st.get("stop_cursor") or 0) % len(pool)
    fehler = abgefragt = 0
    for _ in range(min(STOP_BATCH, len(pool))):
        a = pool[i]
        eintraege, szi = [], 0.0
        try:
            cs = hl_kurz({"type": "clearinghouseState", "user": a})
        except Exception:
            fehler += 1
            if fehler >= 3:                     # Hyperliquid bremst (429) -> beim naechsten Lauf hier weiter
                break
            i = (i + 1) % len(pool)
            continue
        for ap in cs.get("assetPositions", []):
            p = ap.get("position", {})
            if p.get("coin") != "BTC":
                continue
            szi = float(p.get("szi") or 0)
            liq = float(p.get("liquidationPx") or 0)
            if liq:
                eintraege.append([round(liq), round(float(p.get("positionValue") or 0)), "long_liq" if szi > 0 else "short_liq"])
        time.sleep(0.15)
        if szi:                                 # Stop-/TP-Orders gibt es praktisch nur mit offener Position
            try:
                for o in hl_kurz({"type": "frontendOpenOrders", "user": a}):
                    if o.get("coin") != "BTC" or not o.get("isTrigger"):
                        continue
                    px_ = float(o.get("triggerPx") or 0)
                    menge = float(o.get("sz") or 0) or (abs(szi) if o.get("isPositionTpsl") else 0)
                    verkauf = o.get("side") == "A"
                    typ = str(o.get("orderType", ""))
                    if typ.startswith("Stop"):
                        art = "long_stop" if verkauf else "short_stop"
                    elif typ.startswith("Take Profit"):
                        art = "tp_verkauf" if verkauf else "tp_kauf"
                    else:
                        continue
                    if px_ and menge:
                        eintraege.append([round(px_), round(menge * px_), art])
            except Exception:
                fehler += 1
            time.sleep(0.3)
        daten[a] = [round(now), int(szi != 0), eintraege]
        abgefragt += 1
        i = (i + 1) % len(pool)
    st["stop_cursor"] = i
    # nur aktuelle Wallets behalten (<= 2 h), Karte daraus bauen
    daten = {a: v for a, v in daten.items() if now - v[0] <= 7200 and a in pool}
    st["stop_wallets"] = daten
    stufen, n_btc, n_orders = {}, 0, 0
    for _, mit_btc, eintraege in daten.values():
        n_btc += mit_btc
        for preis, usd, art in eintraege:
            if abs(preis - kurs) / kurs > 0.10 or usd <= 0:      # nur +-10 % um den Kurs
                continue
            n_orders += art.endswith("_stop") or art.startswith("tp_")
            s_ = str(int(preis // STOP_STUFE * STOP_STUFE))
            stufen.setdefault(s_, {})
            stufen[s_][art] = stufen[s_].get(art, 0) + usd
    st["stops"] = {"t": now, "kurs": kurs, "wallets": len(daten), "pool": len(pool), "mit_btc": n_btc,
                   "orders": n_orders, "stufen": dict(sorted(stufen.items(), key=lambda kv: int(kv[0])))}
    if fehler:
        print("Stop-Karte: %d Abfragefehler (Hyperliquid bremst?), %d Wallets abgefragt" % (fehler, abgefragt))
    z = stops_um(st, kurs, 0.03)
    if z and datetime.utcfromtimestamp(now).minute < 5:          # stuendlich protokollieren
        anhaengen(STOPS_LOG, ["zeit_utc", "kurs", "wallets", "mit_btc", "stop_orders", "stops_oben", "liq_oben",
                              "stops_unten", "liq_unten", "tp_oben", "tp_unten", "groesster_oben", "groesster_unten"],
                  [datetime.utcfromtimestamp(now).strftime("%Y-%m-%d %H:%M"), round(kurs), len(daten),
                   n_btc, n_orders, round(z["short_stop"]), round(z["short_liq"]), round(z["long_stop"]),
                   round(z["long_liq"]), round(z["tp_verkauf"]), round(z["tp_kauf"]),
                   "%d:%d" % z["top_oben"] if z["top_oben"] else "", "%d:%d" % z["top_unten"] if z["top_unten"] else ""])
    return st["stops"]


def stops_um(st, kurs, pct=0.03):
    """Stop-Karte relativ zum aktuellen Kurs: Summen in $ innerhalb +-pct und die groesste Stufe je Seite
    (nur Treibstoff: oben Short-Stops + Short-Liquidationen, unten Long-Stops + Long-Liquidationen)."""
    k = st.get("stops") or {}
    if not k.get("stufen"):
        return None
    z = {a: 0.0 for a in ("long_stop", "long_liq", "short_stop", "short_liq", "tp_verkauf", "tp_kauf")}
    oben, unten = {}, {}
    for s, d in k["stufen"].items():
        s = int(s)
        mitte = s + STOP_STUFE / 2
        if abs(mitte - kurs) / kurs > pct:
            continue
        for a, v in d.items():
            if a in ("short_stop", "short_liq", "tp_verkauf") and mitte > kurs:
                z[a] += v
            elif a in ("long_stop", "long_liq", "tp_kauf") and mitte < kurs:
                z[a] += v
        if mitte > kurs:
            oben[s] = d.get("short_stop", 0) + d.get("short_liq", 0)
        else:
            unten[s] = d.get("long_stop", 0) + d.get("long_liq", 0)
    z["oben"] = z["short_stop"] + z["short_liq"]
    z["unten"] = z["long_stop"] + z["long_liq"]
    z["top_oben"] = max(((s, v) for s, v in oben.items() if v > 0), key=lambda x: x[1], default=None)
    z["top_unten"] = max(((s, v) for s, v in unten.items() if v > 0), key=lambda x: x[1], default=None)
    return z


def stops_text(st, kurs):
    z = stops_um(st, kurs)
    if not z:
        return "keine Daten"
    k = st["stops"]
    mio = lambda x: zahl(x / 1e6, 1) + " Mio $"
    t = "±3 %%: oben %s (Short-Stops %s, Liq %s), unten %s (Long-Stops %s, Liq %s)" % (
        mio(z["oben"]), mio(z["short_stop"]), mio(z["short_liq"]), mio(z["unten"]), mio(z["long_stop"]), mio(z["long_liq"]))
    if z["top_oben"]:
        t += "; größter Haufen oben %s–%s $ (%s)" % (zahl(z["top_oben"][0]), zahl(z["top_oben"][0] + STOP_STUFE), mio(z["top_oben"][1]))
    if z["top_unten"]:
        t += "; unten %s–%s $ (%s)" % (zahl(z["top_unten"][0]), zahl(z["top_unten"][0] + STOP_STUFE), mio(z["top_unten"][1]))
    return t + "; %d von %d Wallets, %d mit BTC, %d Stop/TP-Orders" % (
        k.get("wallets", 0), k.get("pool", 0), k.get("mit_btc", 0), k.get("orders", 0))


KASKADEN_LOG = os.path.join(DATEN, "markt_kaskaden.csv")


def kaskaden_beobachtung(st, kurs, now, m5):
    """Seit 16.12.2026 (Wunsch Noman: Stops loesen eine Kettenreaktion aus - Stops -> Verkauf -> Liquidationen ->
    weiterer Verkauf). Kaskaden-Druck = Treibstoff (Stops + Liquidationen aus der Stop-Karte) im naechsten 1 %
    geteilt durch die Gegenorders im Orderbuch im selben 1 % (Coinbase + OKX + Hyperliquid):
      unten: Long-Stops/-Liquidationen unter dem Kurs / Kaufauftraege bis -1 %
      oben:  Short-Stops/-Liquidationen ueber dem Kurs / Verkaufsauftraege bis +1 %
    Hoch = wenig Gegenwehr -> Kaskade wahrscheinlicher; niedrig = Stops werden eher aufgefangen (Stop-Hunt + Umkehr).
    Achtung: Treibstoff nur aus ~480 Hyperliquid-Wallets, Orderbuch aus 3 Boersen -> nur relativ vergleichbar.
    Zusaetzlich Nachpruefung: der groesste Stop-Haufen je Seite (+-1,5 %, >= 1 Mio $) wird gemerkt. Erreicht der
    Kurs ihn (innerhalb 6 h), wird 1 h spaeter in markt_kaskaden.csv notiert, was passiert ist:
      Kaskade = Kurs lief >= 0,5 % weiter und blieb dahinter; Umkehr = Kurs 1 h spaeter >= 0,3 % zurueck; sonst unklar.
    NUR beobachten - zaehlt nicht zur Punktzahl, blockiert nichts."""
    k = st.get("stops") or {}
    if not k.get("stufen") or now - float(k.get("t") or 0) > 7200:
        return None
    bk = buecher(kurs)
    bids = sum(u for _, s_, px, u in bk if s_ == "bid" and kurs * 0.99 <= px <= kurs)
    asks = sum(u for _, s_, px, u in bk if s_ == "ask" and kurs <= px <= kurs * 1.01)
    halb = STOP_STUFE / 2
    unten, oben = {}, {}
    for s_, d in k["stufen"].items():
        s_ = int(s_)
        mitte = s_ + halb
        if kurs * 0.985 <= mitte < kurs:
            v = d.get("long_stop", 0) + d.get("long_liq", 0)
            if v:
                unten[s_] = v
        elif kurs < mitte <= kurs * 1.015:
            v = d.get("short_stop", 0) + d.get("short_liq", 0)
            if v:
                oben[s_] = v
    f_u = sum(v for s_, v in unten.items() if s_ + halb >= kurs * 0.99)
    f_o = sum(v for s_, v in oben.items() if s_ + halb <= kurs * 1.01)
    du = f_u / bids if bids else None
    do = f_o / asks if asks else None
    st["kaskade"] = {"t": now, "kurs": kurs, "unten": du, "oben": do, "fuel_unten": round(f_u), "fuel_oben": round(f_o),
                     "kauf_1pct": round(bids), "verkauf_1pct": round(asks)}
    # Haufen merken
    beob = st.get("kaskaden_watch") or []
    for seite, stf, druck, tiefe in (("unten", unten, du, bids), ("oben", oben, do, asks)):
        if not stf:
            continue
        s_, v = max(stf.items(), key=lambda x: x[1])
        if v < 1e6 or any(w["seite"] == seite and w["stufe"] == s_ for w in beob):
            continue
        beob.append({"t": round(now), "seite": seite, "stufe": s_, "fuel": round(v), "kurs": round(kurs),
                     "druck": round(druck, 3) if druck is not None else None, "tiefe": round(tiefe)})
    # erreicht? / 1 h danach auswerten
    rest = []
    for w in beob:
        mitte = w["stufe"] + halb
        d = -1 if w["seite"] == "unten" else 1
        if not w.get("t_touch"):
            for c in m5:
                if c["t"] >= w["t"] - 300 and ((d == -1 and c["l"] <= mitte) or (d == 1 and c["h"] >= mitte)):
                    w["t_touch"] = c["t"]
                    break
            if not w.get("t_touch"):
                if now - w["t"] < 6 * 3600:
                    rest.append(w)              # noch nicht erreicht, weiter beobachten (sonst verfallen)
                continue
        if now < w["t_touch"] + 3600 + 300:
            rest.append(w)
            continue
        fen = [c for c in m5 if w["t_touch"] <= c["t"] < w["t_touch"] + 3600]
        if not fen:
            continue
        weiter = max(((mitte - c["l"]) if d == -1 else (c["h"] - mitte)) for c in fen) / mitte * 100
        schluss = (fen[-1]["c"] - mitte) / mitte * 100 * d          # > 0: hinter dem Haufen, < 0: zurueck
        ergebnis = "Kaskade" if weiter >= 0.5 and schluss > 0 else ("Umkehr" if schluss <= -0.3 else "unklar")
        anhaengen(KASKADEN_LOG, ["gemerkt_utc", "erreicht_utc", "seite", "haufen_von", "haufen_bis", "treibstoff_usd",
                                 "gegenorders_1pct_usd", "kaskaden_druck", "kurs_gemerkt", "weiter_max_pct",
                                 "nach_1h_pct", "ergebnis"],
                  [datetime.utcfromtimestamp(w["t"]).strftime("%Y-%m-%d %H:%M"),
                   datetime.utcfromtimestamp(w["t_touch"]).strftime("%Y-%m-%d %H:%M"), w["seite"], w["stufe"],
                   w["stufe"] + STOP_STUFE, w["fuel"], w["tiefe"], w["druck"], w["kurs"], round(weiter, 2),
                   round(schluss, 2), ergebnis])
        print("Kaskaden-Nachpruefung: Haufen %s %d -> %s (weiter %.2f %%, nach 1 h %+.2f %%)" % (
            w["seite"], w["stufe"], ergebnis, weiter, schluss))
    st["kaskaden_watch"] = rest[-20:]
    return st["kaskade"]


def kaskade_text(st):
    k = st.get("kaskade") or {}
    if not k:
        return "keine Daten (Stop-Karte noch leer)"
    mio = lambda x: zahl(x / 1e6, 1) + " Mio $"
    f = lambda x: "–" if x is None else zahl(x, 2)
    return "unten %s (Stops/Liq %s vs. Käufe %s im 1 %%), oben %s (Stops/Liq %s vs. Verkäufe %s); %d Haufen beobachtet" % (
        f(k.get("unten")), mio(k["fuel_unten"]), mio(k["kauf_1pct"]), f(k.get("oben")), mio(k["fuel_oben"]),
        mio(k["verkauf_1pct"]), len(st.get("kaskaden_watch") or []))


def beobachtungs_filter(st, sig, h1, now):
    """Seit 15.12.2026 (Wunsch Noman): drei Filter NUR beobachten - blockieren nichts, werden pro Trade
    gespeichert und in der Wochen-Auswertung verglichen (Trades mit vs. ohne Merkmal).
      wochenende: Einstieg Sa/So (Berlin) - wenig Volumen
      vola: ATR(14, 1h) jetzt vs. Median der ATR der letzten ~12 Tage: ruhig < 0,7x, wild > 1,5x, sonst normal
      funding_gegen: Funding stark gegen die Trade-Richtung (Long bei > 0,004 %/h, Short bei < -0,002 %/h)"""
    from zoneinfo import ZoneInfo
    wd = datetime.fromtimestamp(now, ZoneInfo("Europe/Berlin")).weekday()
    werte = [atr(h1[:i]) for i in range(30, len(h1) + 1, 6)]
    werte = sorted(w for w in werte if w > 0)
    med = werte[len(werte) // 2] if werte else 0
    jetzt = atr(h1)
    vola = "normal"
    if med:
        vola = "ruhig" if jetzt < 0.7 * med else ("wild" if jetzt > 1.5 * med else "normal")
    f = st.get("_funding")
    fg = int(f is not None and ((sig == 1 and f > 0.00004) or (sig == -1 and f < -0.00002)))
    out = {"wochenende": int(wd >= 5), "vola": vola, "funding_gegen": fg,
           "uhrzeit": "nacht" if datetime.fromtimestamp(now, ZoneInfo("Europe/Berlin")).hour < 8 else "tag"}  # seit 19.12.2026
    wl = st.get("wale") or {}
    if wl and now - float(wl.get("t") or 0) < 7200:          # Wale (seit 15.12.): mit / gegen / neutral
        s_ = wl.get("seite")
        out["wale"] = "neutral" if s_ == "neutral" else ("mit" if (s_ == "long") == (sig == 1) else "gegen")
    # Stop-Karte (seit 16.12.): liegen in Trade-Richtung (+-3 %) deutlich mehr Stops/Liquidationen als dagegen?
    # mit = mind. 1,5x so viel Treibstoff in Trade-Richtung, gegen = umgekehrt, sonst neutral
    sk = st.get("stops") or {}
    z = stops_um(st, h1[-1]["c"]) if sk and now - float(sk.get("t") or 0) < 7200 else None
    if z and (z["oben"] + z["unten"]) > 0:
        dafuer, dagegen = (z["oben"], z["unten"]) if sig == 1 else (z["unten"], z["oben"])
        out["stops"] = "mit" if dafuer >= 1.5 * dagegen else ("gegen" if dagegen >= 1.5 * dafuer else "neutral")
    # Kaskaden-Druck (seit 16.12.): Treibstoff je Gegenorder in Trade-Richtung vs. dagegen
    kd = st.get("kaskade") or {}
    if kd and now - float(kd.get("t") or 0) < 900 and kd.get("unten") is not None and kd.get("oben") is not None:
        dafuer, dagegen = (kd["oben"], kd["unten"]) if sig == 1 else (kd["unten"], kd["oben"])
        if dafuer + dagegen > 0:
            out["kaskade"] = "mit" if dafuer >= 1.5 * dagegen else ("gegen" if dagegen >= 1.5 * dafuer else "neutral")
    bo = st.get("bounce") or {}                           # Bounce-Gefahr L14 (seit 19.12.2026)
    if "aktiv" in bo:
        out["bounce"] = "ja" if bo.get("aktiv") and bo.get("dir") == -sig else "nein"
    sp = st.get("spuren") or {}                           # Coinbase-Praemie + Absorption (seit 18.12.2026)
    if "cb_pct" in sp and now - float(sp.get("cb_t") or 0) < 900:
        c = sp["cb_pct"] * sig                            # > 0: Coinbase-Fluss in Trade-Richtung
        out["cb"] = "mit" if c >= CB_SCHWELLE else ("gegen" if c <= -CB_SCHWELLE else "neutral")
    if sp.get("abs") and now - float(sp.get("abs_t") or 0) < 900:
        a_ = sp["abs"]
        out["absorption"] = "keine" if a_ == "keine" else (
            "mit" if (a_ == "verkauf_geschluckt") == (sig == 1) else "gegen")
    return out


def baustein_trend(d1, h4):
    p, info = 0, []
    if len(d1) > 86:
        ref = d1[-85]["c"]                      # Schluss vor 84 Tagen (letzte Kerze laeuft noch)
        p += 1 if d1[-2]["c"] > ref else -1
        info.append("84T %s" % ("auf" if d1[-2]["c"] > ref else "ab"))
    if len(h4) > 60:
        closes = [x["c"] for x in h4[:-1]]
        e20, e50 = ema(closes, 20), ema(closes, 50)
        p += 1 if e20 > e50 else -1
        info.append("4H %s" % ("auf" if e20 > e50 else "ab"))
    return p, " / ".join(info)


def baustein_funding(st, kurs):
    meta, ctx = hl({"type": "metaAndAssetCtxs"})
    i = [u["name"] for u in meta["universe"]].index("BTC")
    c = ctx[i]
    funding = float(c["funding"])               # pro Stunde
    st["_funding"] = funding                    # fuer die Beobachtungs-Filter (seit 15.12.2026)
    oi = float(c["openInterest"])
    p, info = 0, ["Funding %.4f %%/h" % (funding * 100)]
    if funding < -0.00002:
        p += 1; info.append("Shorts zahlen")
    elif funding > 0.00004:
        p -= 1; info.append("Longs zahlen viel")
    hist = [h for h in st.get("oi_hist", []) if h[0] > time.time() - 7200]
    alt = [h for h in hist if h[0] <= time.time() - 3300]
    st["_doi"] = None                           # OI-Aenderung ~1 h, fuer den Trendfilter (seit 17.12.2026)
    if alt:
        t0, oi0, k0 = alt[-1]
        doi, dk = (oi - oi0) / oi0, (kurs - k0) / k0
        st["_doi"] = doi
        if doi > 0.01 and dk < -0.003:
            p -= 1; info.append("neue Shorts (OI +%.1f %%)" % (doi * 100))
        elif doi > 0.01 and dk > 0.003:
            p += 1; info.append("neue Longs (OI +%.1f %%)" % (doi * 100))
        elif doi < -0.01:
            info.append("Positionen schliessen (OI %.1f %%)" % (doi * 100))
    hist.append([time.time(), oi, kurs])
    st["oi_hist"] = hist[-40:]
    return max(-2, min(2, p)), ", ".join(info)


def okx(pfad):
    j = json.loads(get("https://www.okx.com" + pfad))
    if j.get("code") != "0":
        raise RuntimeError(j.get("msg"))
    return j["data"]


_TAKER = {}


def taker(typ, period):
    """OKX Taker-Volumen [ts, sell, buy] (neueste zuerst), einmal pro Lauf je Typ/Periode zwischengespeichert
    (seit 19.12.2026: mehrere Bausteine brauchen dieselben Daten, sonst HTTP 429 bei OKX). Bei 429 einmal warten."""
    k = (typ, period)
    if k not in _TAKER:
        pfad = "/api/v5/rubik/stat/taker-volume?ccy=BTC&instType=%s&period=%s" % (typ, period)
        try:
            _TAKER[k] = okx(pfad)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(2.5)
            _TAKER[k] = okx(pfad)
    return _TAKER[k]


_BUECHER = {}


def buecher(kurs):
    """Alle Orders bis +-5 % um den Kurs, einmal pro Lauf: Liste (boerse, seite, preis, usd).
    Coinbase Spot (echte BTC), OKX Perp (books-full, 5000 Stufen), Hyperliquid Perp (100-$-Stufen)."""
    if "liste" in _BUECHER:
        return _BUECHER["liste"]
    out = []
    def add(bo, seite, px, usd):
        if abs(px - kurs) / kurs <= 0.05:
            out.append((bo, seite, px, usd))
    try:
        d = okx("/api/v5/market/books-full?instId=BTC-USDT-SWAP&sz=5000")[0]
        for px, sz, *_ in d["bids"]:
            add("OKX", "bid", float(px), float(px) * float(sz) * 0.01)      # 1 Kontrakt = 0,01 BTC
        for px, sz, *_ in d["asks"]:
            add("OKX", "ask", float(px), float(px) * float(sz) * 0.01)
    except Exception as e:
        print("Buch OKX:", e)
    try:
        d = json.loads(get("https://api.exchange.coinbase.com/products/BTC-USD/book?level=2", timeout=30))
        for px, sz, *_ in d["bids"]:
            add("Coinbase", "bid", float(px), float(px) * float(sz))
        for px, sz, *_ in d["asks"]:
            add("Coinbase", "ask", float(px), float(px) * float(sz))
    except Exception as e:
        print("Buch Coinbase:", e)
    try:
        b = hl({"type": "l2Book", "coin": "BTC", "nSigFigs": 3})
        for i, seite in ((0, "bid"), (1, "ask")):
            for lv in b["levels"][i]:
                add("HL", seite, float(lv["px"]), float(lv["px"]) * float(lv["sz"]))
    except Exception as e:
        print("Buch HL:", e)
    _BUECHER["liste"] = out
    return out


def baustein_orderbuch(st, kurs):
    """Orderbuch-Druck wie Coinglass 'Orderbook Pressure': Kaeuferanteil in +-1/2/5 % (gewichtet 50/30/20)
    plus Verschiebung gegenueber vor ~1 h. Ein Baustein, max +-1 (Waende zaehlen separat)."""
    alle = buecher(kurs)
    if not alle:
        return 0, "Orderbuch nicht verfuegbar"
    raus = sum(u for bo, s_, px, u in alle if (bo, s_, int(px // 50) * 50) in _JUNGE_WAENDE)
    alle = [x for x in alle if (x[0], x[1], int(x[2] // 50) * 50) not in _JUNGE_WAENDE]   # Spoof-Filter
    anteile = {}
    for band in (0.01, 0.02, 0.05):
        bid = sum(u for _, s_, px, u in alle if s_ == "bid" and px >= kurs * (1 - band))
        ask = sum(u for _, s_, px, u in alle if s_ == "ask" and px <= kurs * (1 + band))
        anteile[band] = bid / (bid + ask) if bid + ask else 0.5
    w = 0.5 * anteile[0.01] + 0.3 * anteile[0.02] + 0.2 * anteile[0.05]
    now = time.time()
    hist = [h for h in st.get("ob_hist", []) if h[0] > now - 7200]
    alt = [h for h in hist if h[0] <= now - 3300]
    d = w - alt[-1][1] if alt else 0.0
    hist.append([now, round(w, 4)])
    st["ob_hist"] = hist[-30:]
    p = 1 if w > 0.6 else -1 if w < 0.4 else 0
    if p == 0 and d >= 0.10 and w >= 0.5:
        p = 1
    elif p == 0 and d <= -0.10 and w <= 0.5:
        p = -1
    quellen = "+".join(sorted({x[0] for x in alle}))
    return p, "Kaeufer %.0f %% gewichtet (1 %%: %.0f / 2 %%: %.0f / 5 %%: %.0f), vor 1 h %s (%s)%s" % (
        w * 100, anteile[0.01] * 100, anteile[0.02] * 100, anteile[0.05] * 100,
        ("%+.0f Punkte" % (d * 100)) if alt else "noch keine Messung", quellen,
        "; %.0f Mio $ junge Waende (< 15 Min) nicht mitgezaehlt" % (raus / 1e6) if raus else "")


def baustein_liquidationen():
    try:
        j = json.loads(get("https://www.okx.com/api/v5/public/liquidation-orders?instType=SWAP&uly=BTC-USDT&state=filled&limit=100"))
        lng = sht = 0.0
        grenze = (time.time() - 3600) * 1000
        for row in j.get("data", []):
            for d in row.get("details", []):
                if int(d["ts"]) < grenze:
                    continue
                usd = float(d["sz"]) * 0.01 * float(d["bkPx"])
                if d.get("posSide") == "long" or d.get("side") == "sell":
                    lng += usd
                else:
                    sht += usd
        info = "1h OKX: Longs %.1f Mio / Shorts %.1f Mio $" % (lng / 1e6, sht / 1e6)
        if sht > 2 * lng and sht > 1e6:
            return 1, info + " (Squeeze nach oben)"
        if lng > 2 * sht and lng > 1e6:
            return -1, info + " (Longs fliegen raus)"
        return 0, info
    except Exception as e:
        return 0, "Liquidationen nicht verfuegbar (%s)" % type(e).__name__


def baustein_stimmung():
    try:
        j = json.loads(get("https://api.alternative.me/fng/?limit=1"))
        v = int(j["data"][0]["value"])
        return (1 if v <= 15 else -1 if v >= 80 else 0), "Fear & Greed %d" % v
    except Exception as e:
        return 0, "Fear & Greed nicht verfuegbar"


def news(stunden=12):
    out = []
    grenze = time.time() - stunden * 3600
    for url in RSS:
        try:
            root = ET.fromstring(get(url))
            for it in root.iter("item"):
                titel = (it.findtext("title") or "").strip()
                desc = re.sub("<[^>]+>", " ", it.findtext("description") or "")[:300]
                pd_ = it.findtext("pubDate") or ""
                try:
                    ts = datetime.strptime(pd_[:25], "%a, %d %b %Y %H:%M:%S").timestamp()
                except Exception:
                    ts = time.time()
                if ts >= grenze:
                    out.append((titel, desc))
        except Exception as e:
            print("RSS", url, e)
    return out


def baustein_institutionen(items, kurs):
    neg = pos = 0
    beispiele = []
    for titel, desc in items:
        t = (titel + " " + desc).lower()
        if not re.search(INST, t) or not re.search(r"(bitcoin|btc|crypto)", t):
            continue
        n, p = bool(re.search(NEG, t)), bool(re.search(POS, t))
        if n and not p:
            neg += 1; beispiele.append("- " + titel[:90])
        elif p and not n:
            pos += 1; beispiele.append("+ " + titel[:90])
    p = max(-2, min(2, pos - neg))
    druck = kurs < STRATEGY_EINSTAND * 0.75
    if druck and neg > 0:
        p = max(-2, p - 1)
    info = "News 12h (%d Artikel): %d Verkauf/Abfluss, %d Kauf/Zufluss" % (len(items), neg, pos)
    if druck:
        info += "; Kurs %.0f %% unter Strategy-Einstand" % ((1 - kurs / STRATEGY_EINSTAND) * 100)
    return p, info, beispiele[:3]


def baustein_makro(items):
    n = sum(1 for ti, de in items if re.search(MAKRO_NEG, (ti + " " + de).lower()))
    p = sum(1 for ti, de in items if re.search(MAKRO_POS, (ti + " " + de).lower()))
    v = 1 if p > n else -1 if n > p else 0
    return v, "Makro-News: %d straffer / %d lockerer" % (n, p)



def baustein_cvd(h1):
    """Spot- gegen Perp-Taker-Fluss der letzten Stunde (OKX)."""
    sp = taker("SPOT", "5m")[:12]       # [ts, sell, buy]
    pe = taker("CONTRACTS", "5m")[:12]
    ss, sb = sum(float(x[1]) for x in sp), sum(float(x[2]) for x in sp)
    ps, pb = sum(float(x[1]) for x in pe), sum(float(x[2]) for x in pe)
    spot = (sb - ss) / (sb + ss) if sb + ss else 0
    perp = (pb - ps) / (pb + ps) if pb + ps else 0
    dk = (h1[-1]["c"] - h1[-2]["o"]) / h1[-2]["o"] if len(h1) > 1 else 0
    p, art = 0, "gemischt"
    if dk > 0.005 and spot < -0.03 and perp > 0:
        p, art = -1, "Anstieg nur durch Perps, Spot verkauft (hohl)"
    elif dk < -0.005 and spot > 0.03 and perp < 0:
        p, art = 1, "Abverkauf durch Perps, Spot kauft auf"
    elif spot > 0.05 and perp > 0.05:
        p, art = 1, "Spot und Perps kaufen"
    elif spot < -0.05 and perp < -0.05:
        p, art = -1, "Spot und Perps verkaufen"
    return p, "1h OKX: Spot %+.0f %% / Perp %+.0f %% netto, Kurs %+.1f %% -> %s" % (spot * 100, perp * 100, dk * 100, art)


def waende_jetzt(kurs):
    """Grosse Orders je 50-$-Stufe innerhalb +-3 %: {(boerse, seite, stufe): usd}."""
    roh = {}
    for bo, seite, px, usd in buecher(kurs):
        if abs(px - kurs) / kurs <= 0.03:
            k = (bo, seite, int(px // 50) * 50)
            roh[k] = roh.get(k, 0) + usd
    waende = {}
    for bo in ("OKX", "Coinbase", "HL"):
        werte = sorted(v for (b_, s_, p_), v in roh.items() if b_ == bo)
        if not werte:
            continue
        median = werte[len(werte) // 2]
        for k, v in roh.items():
            if k[0] == bo and v >= max(2e6, 4 * median):
                waende[k] = v
    return waende


_JUNGE_WAENDE = set()          # Waende < 15 Min alt: zaehlen beim Orderbuch-Druck nicht mit (Spoof-Filter)
_ECHTE_WAENDE = {}             # Waende >= 30 Min alt: {(boerse, seite, stufe): usd} -> Platz-Pruefung beim Signal
FLUSS = ("Funding/OI", "Orderbuch", "Liquidationen", "Spot/Perp", "Waende", "Liq-Cluster")


def veto(sig, teile, kurs, r_abstand):
    """Qualitaetsfilter (seit 07.12., Wunsch Noman: nur die guten Setups, schlechte konsequent rausschmeissen).
    Gibt Grund zurueck, wenn das Signal verworfen wird, sonst ''."""
    if teile.get("Trend", (0,))[0] * sig < 0:
        return "gegen den Trend"
    mit = [k for k in FLUSS if k in teile and teile[k][0] * sig > 0]
    gegen = [k for k in FLUSS if k in teile and teile[k][0] * sig < 0]
    # Regel "mindestens ein Fluss-Baustein dafuer" am 07.12. auf Wunsch Noman wieder entfernt (mehr Trades;
    # das erste Signal 07.12. 10:41, +2R, haette sie verworfen)
    if len(gegen) >= 2:
        return "Fluss widerspricht (%s)" % ", ".join(gegen)
    seite = "bid" if sig < 0 else "ask"            # Short: echte Kaufwand im Weg nach unten, Long: Verkaufswand
    im_weg = [(k[2], v) for k, v in _ECHTE_WAENDE.items()
              if k[1] == seite and v >= 10e6 and 0 < (kurs - k[2]) * sig * -1 < r_abstand]
    if im_weg:
        st_, usd = sorted(im_weg, key=lambda x: abs(x[0] - kurs))[0]
        return "echte Wand %d (%.0f Mio $) liegt vor 1R im Weg" % (st_, usd / 1e6)
    return ""


# ------------------------------------------------------------------ Trendfilter (seit 17.12.2026)
# Wunsch Noman: Bewegungen mit viel Volumen halten oft nicht und laufen in eine Seitwaertsphase -> der Bot soll
# gezielt nur Trends handeln. Drei Bedingungen, alle muessen passen:
#   1. Trend voll: 84-Tage-Trend UND 4H-EMA20/50 zeigen beide in Signalrichtung (Baustein Trend = +-2)
#   2. Kein Seitwaertsmarkt: ADX(14, 1h) >= 25 ODER Choppiness(14, 1h) <= 40
#   3. Frisches Geld: Open Interest ist in der letzten Stunde nicht um mehr als 1 % gefallen
#      (faellt der OI, schliessen nur Positionen/Liquidationen - solche Stoesse verpuffen oft)
# TREND_FILTER=1 (Standard): blockiert. TREND_FILTER=0: nur beobachten (Journal-Spalte filter: trendfilter=...).
# Blockierte Signale laufen als Schatten-Trade weiter (gleicher Stop/Ziel) -> markt_trendfilter.csv, damit die
# Wochen-Auswertung zeigt, ob der Filter eher Verlierer oder Gewinner aussortiert.
TREND_FILTER = os.environ.get("TREND_FILTER", "1") != "0"
ADX_MIN = 25
CHOP_MAX = 40
OI_FALL = -0.01
TF_JOURNAL = os.path.join(DATEN, "markt_trendfilter.csv")


def adx(b, n=14):
    """ADX nach Wilder aus abgeschlossenen Kerzen."""
    if len(b) < 2 * n + 2:
        return 0.0
    tr, pdm, mdm = [], [], []
    for i in range(1, len(b)):
        hoch, tief = b[i]["h"] - b[i - 1]["h"], b[i - 1]["l"] - b[i]["l"]
        pdm.append(hoch if hoch > tief and hoch > 0 else 0.0)
        mdm.append(tief if tief > hoch and tief > 0 else 0.0)
        tr.append(max(b[i]["h"], b[i - 1]["c"]) - min(b[i]["l"], b[i - 1]["c"]))
    s_tr, s_p, s_m = sum(tr[:n]), sum(pdm[:n]), sum(mdm[:n])
    dx = []
    for i in range(n, len(tr) + 1):
        if i > n:
            s_tr += tr[i - 1] - s_tr / n
            s_p += pdm[i - 1] - s_p / n
            s_m += mdm[i - 1] - s_m / n
        if s_tr <= 0:
            dx.append(0.0)
            continue
        pdi, mdi = 100 * s_p / s_tr, 100 * s_m / s_tr
        dx.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi > 0 else 0.0)
    a = sum(dx[:n]) / n
    for x in dx[n:]:
        a = (a * (n - 1) + x) / n
    return a


def chop(b, n=14):
    """Choppiness Index: ~100 = reines Seitwaerts, niedrig = gerichtete Bewegung (< 38,2 klar trendig)."""
    if len(b) < n + 1:
        return 100.0
    w = b[-n - 1:]
    tr = sum(max(w[i]["h"], w[i - 1]["c"]) - min(w[i]["l"], w[i - 1]["c"]) for i in range(1, len(w)))
    spanne = max(x["h"] for x in w[1:]) - min(x["l"] for x in w[1:])
    if spanne <= 0 or tr <= 0:
        return 100.0
    return 100 * math.log10(tr / spanne) / math.log10(n)


def trend_werte(h1, st):
    fertig = h1[:-1]                               # letzte Stundenkerze laeuft noch
    return {"adx": adx(fertig), "chop": chop(fertig), "doi": st.get("_doi")}


def trend_grund(sig, teile, w):
    """Gibt (Text, Kurzcode) zurueck, wenn das Signal kein sauberer Trend ist, sonst ('', 'ok')."""
    texte, codes = [], []
    if teile.get("Trend", (0,))[0] * sig < 2:
        texte.append("Trend nicht voll (84T und 4H muessen beide %s zeigen)" % ("auf" if sig == 1 else "ab"))
        codes.append("trend_halb")
    if w["adx"] < ADX_MIN and w["chop"] > CHOP_MAX:
        texte.append("Seitwaerts (ADX %.0f < %d, Choppiness %.0f > %d)" % (w["adx"], ADX_MIN, w["chop"], CHOP_MAX))
        codes.append("seitwaerts")
    if w["doi"] is not None and w["doi"] < OI_FALL:
        texte.append("OI faellt %.1f %% in 1 h (nur Schliessungen)" % (w["doi"] * 100))
        codes.append("oi_faellt")
    return "; ".join(texte), ("+".join(codes) or "ok")


def trend_text(w):
    oi = "OI 1h %+.1f %%" % (w["doi"] * 100) if w["doi"] is not None else "OI 1h noch keine Daten"
    return "ADX %.0f (ab %d) · Choppiness %.0f (bis %d) · %s · %s" % (
        w["adx"], ADX_MIN, w["chop"], CHOP_MAX, oi, "blockiert" if TREND_FILTER else "nur beobachten")


def schatten_pruefen(st, h1, kurs, now):
    """Vom Trendfilter blockiertes Signal wie einen Papier-Trade zu Ende verfolgen (keine Order, kein Telegram)."""
    s_ = st.get("tf_schatten")
    if not s_:
        return
    seit = [x for x in h1 if x["t"] >= s_["t"]]
    hi = max([x["h"] for x in seit] + [kurs]); lo = min([x["l"] for x in seit] + [kurs])
    d = s_["dir"]
    stop_hit = lo <= s_["sl"] if d == 1 else hi >= s_["sl"]
    ziel_hit = hi >= s_["tp"] if d == 1 else lo <= s_["tp"]
    if not (stop_hit or ziel_hit):
        return
    ex = s_["sl"] if stop_hit else s_["tp"]
    r = (ex - s_["en"]) * d / abs(s_["en"] - s_["sl"])
    anhaengen(TF_JOURNAL, ["einstieg", "richtung", "score", "kurs_ein", "sl", "tp", "ausstieg", "kurs_aus", "grund", "r",
                           "blockiert_weil", "adx", "chop", "oi_1h_pct"],
              [zeit(s_["t"]), "KAUF" if d == 1 else "VERKAUF", s_["score"], round(s_["en"]), round(s_["sl"]), round(s_["tp"]),
               zeit(now), round(ex), "Stop" if stop_hit else "Ziel", round(r, 2),
               s_["code"], round(s_["adx"]), round(s_["chop"]), "" if s_["doi"] is None else round(s_["doi"] * 100, 2)])
    print("Trendfilter-Schatten beendet: %s %+.2f R (blockiert: %s)" % ("Ziel" if ziel_hit else "Stop", r, s_["code"]))
    st["tf_schatten"] = None


def baustein_waende(st, kurs, m5):
    """Wand-Ereignisse mit Spoof-Filter (seit 07.12., Wunsch Noman: gespoofte Waende erkennen).
    Jede Wand bekommt ein Alter (seit wann sie steht). Bewertung beim Verschwinden:
      - gefressen (Kurs hat sie erreicht), Wand >= 10 Min alt        -> echt, Gewicht 1,0
      - kurz vor Beruehrung weggezogen (Kurs < 0,5 % entfernt)       -> Spoof: die Wand war nie zum Handeln da,
        Gewicht 0,75 (Fake-Verkaufswand weg = gut fuer Kaeufer, Fake-Kaufwand weg = schlecht)
      - weit weg weggezogen und >= 30 Min alt                         -> Gewicht 0,5
      - jung (< 30 Min) weit weg weggezogen                           -> Rauschen, zaehlt nicht
      - mitgewandert (gleich grosse Wand derselben Boerse/Seite taucht <= 300 $ daneben neu auf)
                                                                      -> Spoof, zaehlt nicht, wird gezaehlt
    Naechste Waende im Info-Text nur, wenn sie >= 30 Min stehen ("echt")."""
    jetzt = waende_jetzt(kurs)
    now = time.time()
    alt = {}
    for k, v in st.get("waende3", {}).items():
        bo, seite, stufe = k.split("|")
        alt[(bo, seite, int(stufe))] = v                 # [usd, seit]
    t_alt = st.get("waende3_t", 0)
    seit = [x for x in m5 if x["t"] + 300 > t_alt] or m5[-2:]
    hi, lo = max(x["h"] for x in seit), min(x["l"] for x in seit)
    ev = [e for e in st.get("wand_events", []) if e[0] > now - 1800 and len(e) >= 7]
    gueltig = alt and now - t_alt < 900
    neu_hier = {k: v for k, v in jetzt.items() if k not in alt}
    for (bo, seite, stufe), (usd, t0) in (alt.items() if gueltig else []):
        if jetzt.get((bo, seite, stufe), 0) >= 0.4 * usd:
            continue
        alter = (now - t0) / 60
        erreicht = hi >= stufe if seite == "ask" else lo <= stufe + 50
        wander = any(k[0] == bo and k[1] == seite and abs(k[2] - stufe) <= 300 and 0.6 * usd <= v <= 1.6 * usd
                     for k, v in neu_hier.items())
        if erreicht:
            art, w = ("gefressen", 1.0) if alter >= 10 else ("gefressen-jung", 0.5)
        elif wander:
            art, w = "mitgewandert", 0.0
        elif abs(stufe - kurs) / kurs < 0.005 and alter >= 10:
            art, w = "spoof", 0.75
        elif alter >= 30:
            art, w = "weggezogen", 0.5
        else:
            art, w = "jung-weg", 0.0
        ev.append([now, bo, seite, stufe, round(usd), art, w])
    neu_st = {}
    for k, v in jetzt.items():
        t0 = alt[k][1] if (gueltig and k in alt) else now
        neu_st["%s|%s|%d" % k] = [round(v), round(t0)]
    st["waende3"], st["waende3_t"] = neu_st, now
    st["wand_events"] = ev[-80:]
    _JUNGE_WAENDE.clear()
    _JUNGE_WAENDE.update(k for k in jetzt if now - (alt[k][1] if (gueltig and k in alt) else now) < 900)
    netto, zaehl = 0.0, {}
    for _, bo, seite, stufe, usd, art, w in ev:
        netto += usd * w if seite == "ask" else -usd * w      # Verkaufswand weg = gut fuer Kaeufer, Kaufwand weg = schlecht
        zaehl[art] = zaehl.get(art, 0) + 1
    p = 1 if netto >= 10e6 else -1 if netto <= -10e6 else 0
    echt = {k: v for k, v in jetzt.items() if now - (alt[k][1] if (gueltig and k in alt) else now) >= 1800}
    _ECHTE_WAENDE.clear(); _ECHTE_WAENDE.update(echt)
    ueber = sorted([(k[2], v, k[0]) for k, v in echt.items() if k[1] == "ask" and k[2] > kurs])[:1]
    unter = sorted([(k[2], v, k[0]) for k, v in echt.items() if k[1] == "bid" and k[2] < kurs], reverse=True)[:1]
    info = "30 Min: %s; netto %+.0f Mio $; %d von %d Waenden stehen >= 30 Min" % (
        ", ".join("%s %d" % kv for kv in sorted(zaehl.items())) or "keine Wand-Ereignisse", netto / 1e6, len(echt), len(jetzt))
    if ueber:
        info += "; echte Verkaufswand %d (%.0f Mio, %s)" % (ueber[0][0], ueber[0][1] / 1e6, ueber[0][2])
    if unter:
        info += "; echte Kaufwand %d (%.0f Mio, %s)" % (unter[0][0], unter[0][1] / 1e6, unter[0][2])
    return p, info


ZIEL_WAND = os.environ.get("ZIEL_WAND", "1") != "0"   # 0 = Ziele nie vorziehen, nur protokollieren
ZIEL_WAND_MIN = 5e6            # echte Wand (>= 30 Min) ab 5 Mio $ (alle Boersen auf derselben 50-$-Stufe zusammen)
ZIEL_FENSTER = 0.3             # nur Waende hoechstens 0,3 R vor dem Ziel -> Ziel nie unter 0,7 R (1R) / 1,7 R (2R)


def ziel_vor_wand(d, kurs, ziel, r):
    """Ziel vor eine echte Wand ziehen (seit 10.12.2026, Wunsch Noman: Short drehte 10.12. bei 47.478, knapp
    100 $ vor dem Ziel 47.381). Liegt eine Wand, die >= 30 Min steht und >= 5 Mio $ hat, zwischen Kurs und Ziel
    und hoechstens 0,3 R vor dem Ziel, wird das Ziel knapp davor gelegt (0,05 % Puffer). Das Ziel rueckt nur
    naeher, nie weiter weg. r = Stop-Abstand (1R) in $. Gibt (ziel, grund) zurueck; grund '' = unveraendert.
    Runde Zahlen verschieben das Ziel NICHT (Gold-Test: dort kein haeufigeres Abprallen) - sie landen nur im Journal."""
    if not ZIEL_WAND or not ziel or r <= 0:
        return ziel, ""
    seite = "bid" if d < 0 else "ask"             # Short: Kaufwand bremst den Fall, Long: Verkaufswand den Anstieg
    stufen = {}
    for (bo, s_, stufe), usd in _ECHTE_WAENDE.items():
        if s_ == seite:
            stufen[stufe] = stufen.get(stufe, 0) + usd
    puffer = max(25.0, kurs * 0.0005)
    beste = None
    for stufe, usd in stufen.items():
        if usd < ZIEL_WAND_MIN:
            continue
        kante = stufe + 50 if d < 0 else stufe       # die Seite der Wand, die der Kurs zuerst erreicht
        vor = (ziel - kante) * d                     # > 0: Wand liegt vor dem Ziel
        if 0 < vor <= ZIEL_FENSTER * r and (kante - kurs) * d > puffer:
            if beste is None or vor > beste[0]:      # die erste Wand auf dem Weg zaehlt
                beste = (vor, kante, stufe, usd)
    if not beste:
        return ziel, ""
    _, kante, stufe, usd = beste
    return kante - d * puffer, "echter %s bei %s $, %.0f Mio $ groß" % ("Kaufwand" if d < 0 else "Verkaufswand", zahl(stufe), usd / 1e6)


ZIEL_LEVEL_DATEI = os.path.join(DATEN, "markt_ziel_schatten.csv")
LEVEL_TAGE = 7                 # Umkehrpunkte der letzten 7 Tage vor dem Einstieg
LEVEL_SEITE = 3                # Swing-Tief/-Hoch: tiefer/hoeher als je 3 Stundenkerzen davor und danach
LEVEL_REAKTION = 0.01          # danach mind. 1 % Gegenbewegung innerhalb von 12 Stunden, sonst kein echter Umkehrpunkt


def umkehrpunkte(h1, d, bis):
    """Alte Umkehrpunkte vor dem Einstieg (Zeit < bis). Short (d=-1): Swing-Tiefs (dort lagen Kaeufer),
    Long (d=1): Swing-Hochs (dort lagen Verkaeufer). Gibt [(preis, zeit)] zurueck."""
    k = [x for x in h1 if bis - LEVEL_TAGE * 86400 <= x["t"] and x["t"] + 3600 <= bis]   # nur fertige Kerzen vor dem Einstieg
    out = []
    for i in range(LEVEL_SEITE, len(k) - LEVEL_SEITE):
        nb = k[i - LEVEL_SEITE:i] + k[i + 1:i + 1 + LEVEL_SEITE]
        danach = k[i + 1:i + 13]
        if d < 0:
            p = k[i]["l"]
            if all(p < x["l"] for x in nb) and max(x["h"] for x in danach) >= p * (1 + LEVEL_REAKTION):
                out.append((p, k[i]["t"]))
        else:
            p = k[i]["h"]
            if all(p > x["h"] for x in nb) and min(x["l"] for x in danach) <= p * (1 - LEVEL_REAKTION):
                out.append((p, k[i]["t"]))
    return out


def ziel_vor_level(d, kurs, ziel, r, punkte):
    """NUR SCHATTEN (seit 18.12.2026, Wunsch Noman: Short drehte 17./18.12. ca. 60 $ vor dem Ziel 44.467).
    Liegt ein alter Umkehrpunkt hoechstens 0,3 R vor dem Ziel, Ziel knapp davor (gleiche Regel wie bei Waenden).
    punkte = [(preis, text)]. Gibt (ziel, grund) zurueck; grund '' = unveraendert."""
    if not ziel or r <= 0:
        return ziel, ""
    puffer = max(25.0, kurs * 0.0005)
    beste = None
    for p, txt in punkte:
        vor = (ziel - p) * d                          # > 0: Punkt liegt vor dem Ziel
        if 0 < vor <= ZIEL_FENSTER * r and (p - kurs) * d > puffer:
            if beste is None or vor > beste[0]:       # der erste Punkt auf dem Weg zaehlt
                beste = (vor, p, txt)
    if not beste:
        return ziel, ""
    return beste[1] - d * puffer, "%s %s" % (beste[2], zahl(beste[1]))


def ziel_schatten_planen(tr):
    """Beim ersten Lauf eines Trades: alternative Ziele (Umkehrpunkt / runde 500er-Zahl) aus Kerzen VOR dem Einstieg."""
    f = tr.setdefault("filter", {})
    if "ziel_level" in tr and "level" in f:
        return
    d, R = tr["dir"], abs(tr["en"] - tr["sl"])
    h1 = kerzen("1h", LEVEL_TAGE + 2)
    if "level" not in f:                       # Einstiegs-Zone (seit 18.12.2026, nur beobachten)
        f.update(einstieg_zone(d, tr["en"], R, tr["t"], h1))
        print("Einstiegs-Zone: " + " ".join("%s=%s" % kv for kv in f.items() if kv[0] in ("level", "level_r", "abpraller")))
    if "ziel_level" in tr:
        return
    pk = [(p, "Umkehrpunkt %s" % zeit(t)) for p, t in umkehrpunkte(h1, d, tr["t"])]
    lo = min(tr["en"], tr["tp_orig"]); hi = max(tr["en"], tr["tp_orig"])
    rund = [(z, "runde Zahl") for z in range(int(lo // 500) * 500, int(hi) + 501, 500)]
    tr["ziel_level"], tr["ziel_level_grund"] = ziel_vor_level(d, tr["en"], tr["tp_orig"], R, pk)
    tr["ziel_rund"], tr["ziel_rund_grund"] = ziel_vor_level(d, tr["en"], tr["tp_orig"], R, rund)
    tr["ziel_beide"], tr["ziel_beide_grund"] = ziel_vor_level(d, tr["en"], tr["tp_orig"], R, pk + rund)
    print("Ziel-Schatten: original %.0f | Umkehrpunkt %.0f %s | rund %.0f %s" % (
        tr["tp_orig"], tr["ziel_level"], tr["ziel_level_grund"], tr["ziel_rund"], tr["ziel_rund_grund"]))


def einstieg_zone(d, kurs, R, bis, h1):
    """NUR BEOBACHTEN (seit 18.12.2026, Wunsch Noman: Short 18.12. 04:26 bei 44.470 genau dort eroeffnet, wo der
    Preis in der Nacht mehrmals abgeprallt war). Zwei Merkmale, blockieren nichts:
      level:     alter Umkehrpunkt (7 Tage, >= 1 % Reaktion) in Trade-Richtung hoechstens 0,5 R vor dem Einstieg
                 oder knapp dahinter (bis 0,15 R) -> ja/nein; level_r = Abstand des naechsten Punkts in R
      abpraller: Stundenkerzen der letzten 24 h vor dem Einstieg, die in die Zone um den Einstieg liefen
                 (Short: Tief zwischen -0,3 R und +0,15 R um den Kurs) und deutlich zurueckgewiesen wurden
                 (Schluss >= 0,2 % und >= 25 % der Kerzenspanne vom Extrem weg)"""
    out = {}
    ab = [(p - kurs) * d for p, _ in umkehrpunkte(h1, d, bis)]
    ab = [x for x in ab if x >= -0.15 * R]
    if ab:
        n = min(ab, key=abs)
        out["level"] = "ja" if n <= 0.5 * R else "nein"
        out["level_r"] = round(n / R, 2)
    else:
        out["level"] = "nein"
    zahl_ = 0
    for x in h1:
        if not (bis - 86400 <= x["t"] and x["t"] + 3600 <= bis):
            continue
        spanne = max(x["h"] - x["l"], 1e-9)
        if d < 0:
            in_zone = kurs - 0.3 * R <= x["l"] <= kurs + 0.15 * R
            weg = x["c"] - x["l"]
        else:
            in_zone = kurs - 0.15 * R <= x["h"] <= kurs + 0.3 * R
            weg = x["h"] - x["c"]
        if in_zone and weg >= 0.002 * kurs and weg >= 0.25 * spanne:
            zahl_ += 1
    out["abpraller"] = zahl_
    return out


def ziel_schatten_abschluss(tr, r_echt, now):
    """Beim Trade-Ende: was haetten die alternativen Ziele gebracht? Erreicht = bester Kurs kam bis dorthin.
    Grob: innerhalb einer Stundenkerze ist die Reihenfolge Stop/Ziel unbekannt (wie beim Papier-Trade selbst)."""
    if "ziel_level" not in tr:
        return
    d, R = tr["dir"], abs(tr["en"] - tr["sl"])
    zeile = [zeit(tr["t"]), zeit(now), "KAUF" if d == 1 else "VERKAUF", round(tr["en"]), round(tr["sl"]),
             round(tr["tp_orig"]), round(tr["best"]), round(r_echt, 2)]
    for f in ("ziel_level", "ziel_rund", "ziel_beide"):
        z = tr[f]
        hit = (tr["best"] - z) * d >= 0
        r = (z - tr["en"]) * d / R if hit else r_echt
        # echter Trade ging ins Ziel, Schatten-Ziel liegt naeher -> Schatten verschenkt etwas, aber auch erreicht
        zeile += [round(z), tr[f + "_grund"], "ja" if hit else "nein", round(r, 2)]
    anhaengen(ZIEL_LEVEL_DATEI,
              ["einstieg", "ausstieg", "richtung", "kurs_ein", "sl", "tp_original", "bester_kurs", "r_echt",
               "ziel_umkehr", "grund_umkehr", "erreicht_umkehr", "r_umkehr",
               "ziel_rund", "grund_rund", "erreicht_rund", "r_rund",
               "ziel_beide", "grund_beide", "erreicht_beide", "r_beide"], zeile)


RETEST_DATEI = os.path.join(DATEN, "markt_retest_schatten.csv")
RETEST_R = 1 / 3               # Schatten-Einstieg 1/3 R gegen die Signalrichtung (Short: hoeher, Long: tiefer)
RETEST_FRIST = 12 * 3600       # so lange wird auf den Ruecksetzer gewartet


def retest_anlegen(st, d, kurs, sl, tp, now):
    """NUR SCHATTEN (seit 18.12.2026, Wunsch Noman: Short 04:26 sofort an der Abprall-Zone eroeffnet - warum nicht
    auf einen Retest warten?). Bei jedem echten Signal: Limit-Einstieg 1/3 R weiter gegen die Richtung, gleicher
    Stop, gleiches Ziel -> engerer Stop, besseres CRV. Gemessen in eigenem R (gleiches $-Risiko je Trade)."""
    R = abs(kurs - sl)
    s_ = {"t": now, "dir": d, "en": kurs, "sl": sl, "tp": tp, "preis": kurs - d * RETEST_R * R, "status": "wartet",
          "bis": now, "rueck": 0.0, "level": "", "abpraller": ""}
    try:
        z = einstieg_zone(d, kurs, R, now, kerzen("1h", LEVEL_TAGE + 2))
        s_["level"], s_["abpraller"] = z.get("level", ""), z.get("abpraller", "")
    except Exception as e:
        print("Retest-Schatten Zone: %s: %s" % (type(e).__name__, str(e)[:80]))
    st.setdefault("retest", []).append(s_)
    print("Retest-Schatten: wartet auf %.0f (Stop %.0f, Ziel %.0f)" % (s_["preis"], sl, tp))


def retest_pruefen(st, m5, now):
    """Jeder Lauf: offene Retest-Schatten mit fertigen 5-Min-Kerzen weiterfuehren. Konservativ: Fuellung und
    Ziel in derselben Kerze = keine Fuellung; Stop und Ziel in derselben Kerze = Stop."""
    liste = st.get("retest") or []
    rest = []
    for s_ in liste:
        d, R = s_["dir"], abs(s_["en"] - s_["sl"])
        if s_.get("vol_basis") is None:                  # Volumen-Basis: Ø 5-Min-Volumen der 24 h vor dem Signal
            vb = [x.get("v", 0) for x in m5 if s_["t"] - 86400 <= x["t"] < s_["t"]]
            s_["vol_basis"] = sum(vb) / len(vb) if vb else 0
        ende = None
        for x in m5:
            if x["t"] < s_["bis"] or x["t"] + 300 > now:
                continue
            s_["bis"] = x["t"] + 300
            gegen = x["h"] if d < 0 else x["l"]           # Kurs gegen die Richtung (Short: Hoch)
            fuer = x["l"] if d < 0 else x["h"]
            if s_["status"] == "wartet":
                s_["rueck"] = max(s_["rueck"], (gegen - s_["en"]) * -d / R)
                if (x["c"] - x["o"]) * d < 0:                # Kerze gegen die Signalrichtung = Ruecksetzer-Kerze
                    s_["vol_sum"] = s_.get("vol_sum", 0) + x.get("v", 0)
                    s_["vol_n"] = s_.get("vol_n", 0) + 1
                gefuellt = (gegen - s_["preis"]) * d <= 0
                ziel = (fuer - s_["tp"]) * d >= 0
                if ziel and not gefuellt:
                    ende = ("Ziel ohne Retest", 0.0); break
                if ziel and gefuellt:
                    ende = ("unklar (Retest+Ziel in 5 Min)", 0.0); break
                if x["t"] > s_["t"] + RETEST_FRIST:
                    ende = ("kein Retest in 12 h", 0.0); break
                if gefuellt:
                    s_["status"], s_["t_fill"] = "offen", x["t"]
                    if (gegen - s_["sl"]) * d <= 0:
                        ende = ("Stop", -1.0); break
                continue
            if (gegen - s_["sl"]) * d <= 0:
                ende = ("Stop", -1.0); break
            if (fuer - s_["tp"]) * d >= 0:
                ende = ("Ziel", (s_["tp"] - s_["preis"]) * d / abs(s_["preis"] - s_["sl"])); break
        if not ende:
            rest.append(s_)
            continue
        vb, vn = s_.get("vol_basis") or 0, s_.get("vol_n") or 0
        vol = round(s_["vol_sum"] / vn / vb, 2) if vb and vn else ""
        anhaengen(RETEST_DATEI, ["einstieg", "ende", "richtung", "kurs_signal", "retest_preis", "sl", "tp", "gefuellt",
                                 "ergebnis", "r_retest", "max_ruecksetzer_r", "level", "abpraller", "vol_ruecksetzer"],
                  [zeit(s_["t"]), zeit(now), "KAUF" if d == 1 else "VERKAUF", round(s_["en"]), round(s_["preis"]),
                   round(s_["sl"]), round(s_["tp"]), "ja" if s_["status"] == "offen" else "nein", ende[0],
                   round(ende[1], 2), round(s_["rueck"], 2), s_["level"], s_["abpraller"], vol])
        print("Retest-Schatten beendet: %s %+.2f R" % ende)
        st.setdefault("retest_fertig", []).append({"t": s_["t"], "ergebnis": ende[0], "r": round(ende[1], 2),
                                                   "preis": s_["preis"], "gefuellt": s_["status"] == "offen"})
        st["retest_fertig"] = st["retest_fertig"][-20:]
    st["retest"] = rest


SPUREN_DATEI = os.path.join(DATEN, "markt_spuren.csv")
CB_SCHWELLE = 0.03             # Coinbase-Praemie (Ø 1 h) ab +-0,03 % = deutlich
ABS_IMB = 0.08                 # Absorption: Taker-Ungleichgewicht (Spot + Perp, OKX, 1 h) ab 8 % ...
ABS_VOL = 1.2                  # ... bei mind. 1,2x normalem Stundenvolumen ...
ABS_KURS = 0.002               # ... und der Kurs hat sich hoechstens 0,2 % in diese Richtung bewegt


def institutionen_spuren(st, m5, now):
    """NUR BEOBACHTEN (seit 18.12.2026, Wunsch Noman: Spuren grosser Player erkennen).
      Coinbase-Praemie: Coinbase BTC-USD gegen OKX BTC-USDC in %, Ø der letzten Stunde (US-Institutionen kaufen
        meist ueber Coinbase: Praemie > 0 = sie kaufen, < 0 = sie verkaufen).
      Absorption: in der letzten Stunde viel aggressiver Verkauf (bzw. Kauf), deutlich mehr Volumen als normal,
        aber der Kurs faellt (steigt) kaum -> jemand Grosses schluckt die Orders, oft Zeichen fuer eine Umkehr.
        verkauf_geschluckt = Kaeufer halten dagegen (bullish), kauf_geschluckt = Verkaeufer halten dagegen (bearish)."""
    sp = st.setdefault("spuren", {})
    try:
        cb = float(json.loads(get("https://api.exchange.coinbase.com/products/BTC-USD/ticker"))["price"])
        ox = float(okx("/api/v5/market/ticker?instId=BTC-USDC")[0]["last"])
        pr = (cb - ox) / ox * 100
        hist = [x for x in sp.get("cb_hist", []) if now - x[0] <= 3600] + [[now, pr]]
        sp["cb_hist"] = hist
        sp["cb_pct"], sp["cb_jetzt"], sp["cb_t"] = sum(x[1] for x in hist) / len(hist), pr, now
    except Exception as e:
        print("Coinbase-Praemie nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:80]))
    try:
        sb = ss = 0.0
        for typ in ("SPOT", "CONTRACTS"):
            for x in taker(typ, "5m")[:12]:
                ss += float(x[1]); sb += float(x[2])
        std = []
        for typ in ("SPOT", "CONTRACTS"):
            for i, x in enumerate(taker(typ, "1H")[1:25]):
                while len(std) <= i:
                    std.append(0.0)
                std[i] += float(x[1]) + float(x[2])
        normal = sum(std) / len(std) if std else 0
        fertig = [x for x in m5 if x["t"] + 300 <= now]
        dk = (fertig[-1]["c"] - fertig[-13]["c"]) / fertig[-13]["c"] if len(fertig) >= 13 else 0
        imb = (sb - ss) / (sb + ss) if sb + ss else 0
        volx = (sb + ss) / normal if normal else 0
        lab = "keine"
        if imb <= -ABS_IMB and volx >= ABS_VOL and dk >= -ABS_KURS:
            lab = "verkauf_geschluckt"
        elif imb >= ABS_IMB and volx >= ABS_VOL and dk <= ABS_KURS:
            lab = "kauf_geschluckt"
        sp.update({"abs": lab, "abs_imb": round(imb, 3), "abs_volx": round(volx, 2), "abs_dk": round(dk, 4), "abs_t": now})
    except Exception as e:
        print("Absorption nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:80]))
    if datetime.utcfromtimestamp(now).minute < 5:          # stuendlich protokollieren
        anhaengen(SPUREN_DATEI, ["zeit_utc", "kurs", "cb_praemie_pct", "cb_praemie_1h_pct", "absorption",
                                 "taker_ungleichgewicht", "volumen_x", "kurs_1h_pct"],
                  [datetime.utcfromtimestamp(now).strftime("%Y-%m-%d %H:%M"), round(m5[-1]["c"]) if m5 else "",
                   round(sp.get("cb_jetzt", 0), 4), round(sp.get("cb_pct", 0), 4), sp.get("abs", ""),
                   sp.get("abs_imb", ""), sp.get("abs_volx", ""), round(sp.get("abs_dk", 0) * 100, 2)])


def spuren_text(st):
    sp = st.get("spuren") or {}
    return "Coinbase-Praemie %s %% (1h Ø %s %%) | Absorption: %s (Taker %+.0f %%, Volumen %.1fx, Kurs %+.2f %%)" % (
        "%+.3f" % sp["cb_jetzt"] if "cb_jetzt" in sp else "?", "%+.3f" % sp["cb_pct"] if "cb_pct" in sp else "?",
        sp.get("abs", "?"), sp.get("abs_imb", 0) * 100, sp.get("abs_volx", 0), sp.get("abs_dk", 0) * 100)


def trade_auswertung(st, t_ein):
    """Kurze Auswertung fuer die Telegram-Meldung 'Position geschlossen' (seit 18.12.2026, Wunsch Noman).
    Nur zum Mitlesen - Regeln aendern sich nur nach der Sonntags-Auswertung."""
    tr = None
    for k in ("trade", "letzter_trade"):
        x = st.get(k)
        if x and abs(float(x.get("t", 0)) - float(t_ein)) < 900:
            tr = x
            break
    if not tr:
        return ""
    d, R = tr["dir"], abs(tr["en"] - tr["sl"])
    z = ["📋 Auswertung (nur zum Mitlesen)"]
    if tr.get("best") is not None and R:
        z.append("Weitester Kurs Richtung Ziel: %s $ (%s R)" % (zahl(tr["best"]), zahl((tr["best"] - tr["en"]) * d / R, 2, vz=True)))
    f = tr.get("filter") or {}
    if "level" in f:
        z.append("Einstieg an altem Umkehrpunkt: %s · Abpraller 24 h: %s" % (f["level"], f.get("abpraller", "?")))
    namen = (("wale", "Wale"), ("stops", "Stops"), ("kaskade", "Kaskade"), ("cb", "Coinbase-Prämie"),
             ("absorption", "Absorption"), ("vola", "Vola"), ("uhrzeit", "Uhrzeit"))
    teile_ = ["%s: %s" % (n, f[k]) for k, n in namen if k in f]
    if "funding_gegen" in f:
        teile_.append("Funding gegen: %s" % ("ja" if str(f["funding_gegen"]) == "1" else "nein"))
    if teile_:
        z.append(" · ".join(teile_))
    for k, n in (("ziel_level", "Ziel vor Umkehrpunkt"), ("ziel_rund", "Ziel vor runder Zahl")):
        if k in tr:
            if not tr.get(k + "_grund"):
                z.append("%s: nichts kurz vor dem Ziel" % n)
            else:
                hit = (tr.get("best", tr["en"]) - tr[k]) * d >= 0
                z.append("%s: %s $ (%s) – %s" % (n, zahl(tr[k]), tr[k + "_grund"], "erreicht" if hit else "nicht erreicht"))
    if "bounce" in f or "bounce_exit" in tr:
        bx = tr.get("bounce_exit")
        z.append("Bounce-Signal L14: %s" % (("ausgelöst %s bei %s $ – Schließen hätte %s R gebracht" % (
            zeit(bx[0]), zahl(bx[1]), zahl(bx[2], 2, vz=True))) if bx else "nicht ausgelöst"))
    rt = None
    for x in st.get("retest") or []:
        if abs(x["t"] - tr["t"]) < 900:
            rt = x
    if rt:
        z.append("Retest (1/3 R) bei %s $: %s" % (zahl(rt["preis"]), "gefüllt, läuft noch" if rt["status"] == "offen" else "wartet noch"))
    else:
        for x in st.get("retest_fertig") or []:
            if abs(x["t"] - tr["t"]) < 900:
                rt = x
        if rt:
            z.append("Retest (1/3 R) bei %s $: %s (%s R)" % (zahl(rt["preis"]), rt["ergebnis"], zahl(rt["r"], 2, vz=True)))
    return "\n".join(z)


BOUNCE_DATEI = os.path.join(DATEN, "markt_bounce_schatten.csv")
BOUNCE_FNG = 10                # L14: Fear & Greed hoechstens 10 (gespiegelt fuer Longs: mindestens 90)


def bounce_l14(st, trend_p, fng, now):
    """NUR BEOBACHTEN (seit 19.12.2026, Lektion L14 aus Nomans Tagesrueckblick; Short 18.12. 04:26 wurde im
    Squeeze ausgestoppt). Bounce-Gefahr gegen Shorts: Trend klar abwaerts (Trend-Baustein -2), Fear & Greed <= 10
    und der 4h-CVD (OKX Spot + Perp, Taker Kauf - Verkauf) war in der letzten Stunde negativ und ist jetzt positiv.
    Gilt, bis der 1h-CVD wieder negativ wird (hoechstens 24 h). Gespiegelt fuer Longs (Trend +2, F&G >= 90).
    st["bounce"] = {"aktiv", "dir" (+1 = Bounce nach oben, gefaehrlich fuer Shorts), "seit", "kurs"}"""
    buckets = None
    for typ in ("SPOT", "CONTRACTS"):
        dat = taker(typ, "5m")
        netto = [float(x[2]) - float(x[1]) for x in dat]          # neueste zuerst
        buckets = netto if buckets is None else [a_ + b_ for a_, b_ in zip(buckets, netto)]
    cvd1h = sum(buckets[:12])
    cvd4h = sum(buckets[:48]) if len(buckets) >= 48 else None
    hist = [x for x in st.get("cvd_hist", []) if now - x[0] <= 7200]
    if cvd4h is not None:
        hist.append([now, cvd4h])
    st["cvd_hist"] = hist
    vorher = [x[1] for x in hist if 0 < now - x[0] <= 3900]
    if len(buckets) >= 60:
        vorher.append(sum(buckets[12:60]))                        # 4h-CVD von vor einer Stunde
    b = st.get("bounce") or {"aktiv": False}
    if b.get("aktiv"):
        zurueck = cvd1h * b["dir"] < 0                            # 1h-CVD wieder in Trend-Richtung
        if zurueck or now - b["seit"] > 86400:
            b = {"aktiv": False, "ende": now}
    if not b.get("aktiv") and cvd4h is not None and fng is not None:
        for dir_, trend_ok, fng_ok in ((1, trend_p <= -2, fng <= BOUNCE_FNG), (-1, trend_p >= 2, fng >= 100 - BOUNCE_FNG)):
            war = any(v * dir_ < 0 for v in vorher)
            if trend_ok and fng_ok and war and cvd4h * dir_ > 0:
                b = {"aktiv": True, "dir": dir_, "seit": now, "kurs": st.get("_kurs")}
                break
    st["bounce"] = b
    return "Bounce-Gefahr L14: %s (4h-CVD %+.0f, 1h-CVD %+.0f, F&G %s, Trend %+d)" % (
        ("AKTIV gegen %s seit %s" % ("Shorts" if b["dir"] == 1 else "Longs", zeit(b["seit"]))) if b.get("aktiv") else "nein",
        cvd4h if cvd4h is not None else 0, cvd1h, fng, trend_p)


STOP_DATEI = os.path.join(DATEN, "markt_stop_schatten.csv")
STOP_ATR = (1.0, 1.5, 2.0)     # Stop-Abstand in ATR(14, 1h); 1,5 = echter Bot
ZIEL_R = (1.5, 2.0, 3.0)       # Ziel in R der jeweiligen Variante; 2,0 = echter Bot
STOP_FRIST = 7 * 86400         # nach 7 Tagen ohne Stop/Ziel: zum letzten Kurs schliessen


def stop_schatten_anlegen(st, d, kurs, a, now):
    """NUR SCHATTEN (seit 19.12.2026, Wunsch Noman: Stop so setzen, dass Chance-Risiko und Trefferquote
    moeglichst hoch bleiben). Bei jedem Signal 9 Varianten: Stop 1,0 / 1,5 / 2,0 ATR x Ziel 1,5 / 2 / 3 R,
    gleicher Einstieg. Ergebnis je Variante in ihrem eigenen R (gleiches $-Risiko je Trade)."""
    v = {}
    for k in STOP_ATR:
        for m in ZIEL_R:
            v["%.1f/%.1f" % (k, m)] = {"sl": kurs - d * k * a, "tp": kurs + d * m * k * a, "m": m, "ende": None}
    st.setdefault("stop_schatten", []).append({"t": now, "dir": d, "en": kurs, "atr": a, "bis": now, "v": v})


def stop_schatten_pruefen(st, m5, now):
    rest = []
    for s_ in st.get("stop_schatten") or []:
        d = s_["dir"]
        for x in m5:
            if x["t"] < s_["bis"] or x["t"] + 300 > now:
                continue
            s_["bis"] = x["t"] + 300
            gegen = x["h"] if d < 0 else x["l"]
            fuer = x["l"] if d < 0 else x["h"]
            for k, v in s_["v"].items():
                if v["ende"] is not None:
                    continue
                if x["t"] > s_["t"] + STOP_FRIST:                 # 7 Tage ohne Stop/Ziel: zum Kurs von damals
                    v["ende"] = ["Frist", round((x["o"] - s_["en"]) * d / abs(s_["en"] - v["sl"]), 2), x["t"]]
                    continue
                if (gegen - v["sl"]) * d <= 0:                    # Stop zuerst (konservativ)
                    v["ende"] = ["Stop", -1.0, x["t"]]
                elif (fuer - v["tp"]) * d >= 0:
                    v["ende"] = ["Ziel", v["m"], x["t"]]
        offen = [v for v in s_["v"].values() if v["ende"] is None]
        if offen:
            rest.append(s_)
            continue
        keys = sorted(s_["v"])
        anhaengen(STOP_DATEI, ["einstieg", "richtung", "kurs", "atr"] + ["r_" + k for k in keys] + ["dauer_h_" + k for k in keys],
                  [zeit(s_["t"]), "KAUF" if d == 1 else "VERKAUF", round(s_["en"]), round(s_["atr"])]
                  + [s_["v"][k]["ende"][1] for k in keys]
                  + [round((s_["v"][k]["ende"][2] - s_["t"]) / 3600, 1) for k in keys])
        print("Stop-Schatten beendet: " + " ".join("%s %+.1f" % (k, s_["v"][k]["ende"][1]) for k in keys))
    st["stop_schatten"] = rest


def stop_schatten_nachtragen(st, now):
    """Einmalig (19.12.2026): Stop-Abstand-Schatten fuer die bisherigen Papier-Trades aus den Journalen nachtragen
    (ATR = Stop-Abstand / 1,5), mit 5-Min-Kerzen der letzten 16 Tage (Hyperliquid liefert max. 5000)."""
    if st.get("stop_schatten_nachgetragen"):
        return
    import glob
    gesehen = set()
    for pfad in sorted(glob.glob(os.path.join(DATEN, "markt_journal*.csv"))):
        with open(pfad, encoding="utf-8") as f:
            for z in csv.DictReader(f):
                try:
                    t = datetime.strptime("2026 " + z["einstieg"], "%Y %d.%m. %H:%M").replace(tzinfo=BERLIN).timestamp()
                    en, sl = float(z["kurs_ein"]), float(z["sl"])
                except (KeyError, ValueError):
                    continue
                if t in gesehen or now - t > 15 * 86400:
                    continue
                gesehen.add(t)
                stop_schatten_anlegen(st, 1 if z["richtung"] == "KAUF" else -1, en, abs(en - sl) / 1.5, t)
    st["stop_schatten"] = sorted(st.get("stop_schatten") or [], key=lambda x: x["t"])
    stop_schatten_pruefen(st, kerzen("5m", 16), now)
    st["stop_schatten_nachgetragen"] = 1
    print("Stop-Schatten: %d alte Trades nachgetragen" % len(gesehen))


HAUFEN_DATEI = os.path.join(DATEN, "markt_haufen_schatten.csv")
HAUFEN_MIN = 3e6               # Stop-Haufen zaehlt ab 3 Mio $ (Stops + Liquidationen einer 250-$-Stufe)


def haufen_stop(st, d, kurs, sl, now):
    """Stop hinter den naechsten grossen Stop-Haufen legen (seit 21.12.2026, Wunsch Noman: der Preis holt sich die
    Stops der anderen und nimmt unseren Stop kurz davor mit, bevor er dreht). Gesucht wird in der Stop-Karte
    (Hyperliquid-Wallets) auf der Seite gegen den Trade bis 2 R vom Einstieg die groesste Stufe >= 3 Mio $.
    Reicht sie bis auf 0,25 R an unseren Stop heran oder darueber hinaus, kommt der Schatten-Stop 0,1 % hinter
    ihr Ende. Nie enger als der echte Stop, hoechstens 2 R. Gibt (stop, text) zurueck."""
    k = st.get("stops") or {}
    if not k.get("stufen") or now - float(k.get("t") or 0) > 7200:
        return sl, "keine Stop-Karte"
    R = abs(kurs - sl)
    beste = None
    for s_, v in k["stufen"].items():
        s_ = int(s_)
        lo, hi = s_, s_ + STOP_STUFE
        if d < 0:
            menge = v.get("short_stop", 0) + v.get("short_liq", 0)
            innen = lo > kurs and lo <= kurs + 2 * R
            nah = hi >= sl - 0.25 * R
        else:
            menge = v.get("long_stop", 0) + v.get("long_liq", 0)
            innen = hi < kurs and hi >= kurs - 2 * R
            nah = lo <= sl + 0.25 * R
        if innen and nah and menge >= HAUFEN_MIN and (beste is None or menge > beste[2]):
            beste = (lo, hi, menge)
    if not beste:
        return sl, "kein Haufen am Stop"
    lo, hi, menge = beste
    neu = hi * 1.001 if d < 0 else lo * 0.999
    if (neu - sl) * -d <= 0:                                 # wuerde enger -> echten Stop behalten
        return sl, "Haufen schon vor dem Stop"
    if abs(neu - kurs) > 2 * R:
        neu = kurs - d * 2 * R
    return neu, "%s–%s $ (%.0f Mio $)" % (zahl(lo), zahl(hi), menge / 1e6)


def wand_stop(d, kurs, sl):
    """Stop knapp hinter die erste echte Gegen-Wand (seit 21.12.2026, Wunsch Noman): Short -> Verkaufswand ueber dem
    Kurs, Long -> Kaufwand darunter (>= 30 Min alt, >= 5 Mio $ ueber alle Boersen je 50-$-Stufe). Die Wand muss der
    Preis erst abarbeiten, bevor er den Stop erreicht. Gesucht 0,3-2 R vom Einstieg; kann enger ODER weiter als der
    echte Stop liegen. Gibt (stop, text) zurueck."""
    R = abs(kurs - sl)
    seite = "ask" if d < 0 else "bid"
    stufen = {}
    for (bo, s_, stufe), usd in _ECHTE_WAENDE.items():
        if s_ == seite:
            stufen[stufe] = stufen.get(stufe, 0) + usd
    beste = None
    for stufe, usd in stufen.items():
        ab = (stufe - kurs) * -d if d < 0 else (kurs - (stufe + 50))
        if usd >= ZIEL_WAND_MIN and 0.3 * R <= ab <= 2 * R and (beste is None or ab < beste[0]):
            beste = (ab, stufe, usd)
    if not beste:
        return sl, "keine Wand"
    _, stufe, usd = beste
    neu = (stufe + 50) * 1.001 if d < 0 else stufe * 0.999
    return neu, "%s $-Wand %.0f Mio $" % (zahl(stufe), usd / 1e6)


def haufen_anlegen(st, d, kurs, sl, tp, now, nachgetragen=False):
    neu, txt = haufen_stop(st, d, kurs, sl, now)
    w_neu, w_txt = wand_stop(d, kurs, sl)
    st.setdefault("haufen_schatten", []).append({"t": now, "dir": d, "en": kurs, "tp": tp, "bis": now, "txt": txt,
                                                 "wand_txt": w_txt, "nachgetragen": nachgetragen,
                                                 "v": {"echt": {"sl": sl, "ende": None}, "haufen": {"sl": neu, "ende": None},
                                                       "wand": {"sl": w_neu, "ende": None}}})
    print("Haufen-Schatten: Stop echt %.0f, hinter Haufen %.0f (%s), hinter Wand %.0f (%s)" % (sl, neu, txt, w_neu, w_txt))


def haufen_pruefen(st, m5, now):
    """Gleiche Kerzen fuer echten Stop und Haufen-Stop, gleiches Ziel. Stop vor Ziel in derselben Kerze."""
    rest = []
    for s_ in st.get("haufen_schatten") or []:
        d = s_["dir"]
        for x in m5:
            if x["t"] < s_["bis"] or x["t"] + 300 > now:
                continue
            s_["bis"] = x["t"] + 300
            gegen = x["h"] if d < 0 else x["l"]
            fuer = x["l"] if d < 0 else x["h"]
            for v in s_["v"].values():
                if v["ende"] is not None:
                    continue
                r_ = abs(s_["en"] - v["sl"])
                if x["t"] > s_["t"] + STOP_FRIST:
                    v["ende"] = ["Frist", round((x["o"] - s_["en"]) * d / r_, 2)]
                elif (gegen - v["sl"]) * d <= 0:
                    v["ende"] = ["Stop", -1.0]
                elif (fuer - s_["tp"]) * d >= 0:
                    v["ende"] = ["Ziel", round((s_["tp"] - s_["en"]) * d / r_, 2)]
        if any(v["ende"] is None for v in s_["v"].values()):
            rest.append(s_)
            continue
        e, h_ = s_["v"]["echt"], s_["v"]["haufen"]
        w_ = s_["v"].get("wand") or {"sl": e["sl"], "ende": e["ende"]}
        anhaengen(HAUFEN_DATEI, ["einstieg", "richtung", "kurs", "tp", "sl_echt", "sl_haufen", "haufen", "verschoben",
                                 "ergebnis_echt", "r_echt", "ergebnis_haufen", "r_haufen",
                                 "sl_wand", "wand", "wand_verschoben", "ergebnis_wand", "r_wand", "nachgetragen"],
                  [zeit(s_["t"]), "KAUF" if d == 1 else "VERKAUF", round(s_["en"]), round(s_["tp"]), round(e["sl"]),
                   round(h_["sl"]), s_["txt"], "ja" if abs(h_["sl"] - e["sl"]) >= 1 else "nein",
                   e["ende"][0], e["ende"][1], h_["ende"][0], h_["ende"][1],
                   round(w_["sl"]), s_.get("wand_txt", ""), "ja" if abs(w_["sl"] - e["sl"]) >= 1 else "nein",
                   w_["ende"][0], w_["ende"][1], "ja" if s_.get("nachgetragen") else ""])
        print("Haufen-Schatten beendet: echt %s %+.2f R | hinter Haufen %s %+.2f R | hinter Wand %s %+.2f R" % (
            e["ende"][0], e["ende"][1], h_["ende"][0], h_["ende"][1], w_["ende"][0], w_["ende"][1]))
    st["haufen_schatten"] = rest


TEIL_DATEI = os.path.join(DATEN, "markt_teil_schatten.csv")
TEIL_PLAENE = {                # (Anteil, Ziel in R); nach dem ersten Teilziel Stop auf Einstieg
    "halb": ([(0.5, 1.0), (0.5, 2.0)], True),            # = echter Hyperliquid-Plan
    "drittel": ([(1 / 3, 0.7), (1 / 3, 1.4), (1 / 3, 2.0)], True),
    "ganz": ([(1.0, 2.0)], False),                       # = Papier-Trade ohne Teilverkauf
}


def teil_anlegen(st, d, kurs, sl, now):
    """NUR SCHATTEN (seit 21.12.2026, Wunsch Noman: drei Teilverkaeufe statt zwei). Gleicher Einstieg/Stop,
    drei Ausstiegsplaene auf denselben 5-Min-Kerzen; Ergebnis in R (Stop zuerst, wenn beides in einer Kerze)."""
    st.setdefault("teil_schatten", []).append({
        "t": now, "dir": d, "en": kurs, "R": abs(kurs - sl), "bis": now,
        "v": {k: {"sl": sl, "beine": [list(b) for b in beine], "be": be, "r": 0.0, "ende": None}
              for k, (beine, be) in TEIL_PLAENE.items()}})


def teil_pruefen(st, m5, now):
    rest = []
    for s_ in st.get("teil_schatten") or []:
        d, en, R = s_["dir"], s_["en"], s_["R"]
        for x in m5:
            if x["t"] < s_["bis"] or x["t"] + 300 > now:
                continue
            s_["bis"] = x["t"] + 300
            gegen = x["h"] if d < 0 else x["l"]
            fuer = x["l"] if d < 0 else x["h"]
            for v in s_["v"].values():
                if v["ende"] is not None:
                    continue
                offen = sum(b[0] for b in v["beine"])
                if x["t"] > s_["t"] + STOP_FRIST:
                    v["r"] += offen * (x["o"] - en) * d / R; v["ende"] = "Frist"; continue
                if (gegen - v["sl"]) * d <= 0:                    # Stop (oder Einstieg nach Teilziel) zuerst
                    v["r"] += offen * (v["sl"] - en) * d / R
                    v["ende"] = "Stop" if abs(v["sl"] - en) > 1 else "Einstieg"; continue
                while v["beine"] and (fuer - (en + d * v["beine"][0][1] * R)) * d >= 0:
                    anteil, ziel_r = v["beine"].pop(0)
                    v["r"] += anteil * ziel_r
                    if v["be"]:
                        v["sl"] = en
                if not v["beine"]:
                    v["ende"] = "Ziel"
        if any(v["ende"] is None for v in s_["v"].values()):
            rest.append(s_)
            continue
        keys = list(TEIL_PLAENE)
        anhaengen(TEIL_DATEI, ["einstieg", "richtung", "kurs"] + ["r_" + k for k in keys] + ["ende_" + k for k in keys],
                  [zeit(s_["t"]), "KAUF" if d == 1 else "VERKAUF", round(en)]
                  + [round(s_["v"][k]["r"], 2) for k in keys] + [s_["v"][k]["ende"] for k in keys])
        print("Teil-Schatten beendet: " + " ".join("%s %+.2f R" % (k, s_["v"][k]["r"]) for k in keys))
    st["teil_schatten"] = rest


def teil_nachtragen(st, now):
    """Einmalig (21.12.2026): bisherige Trades der letzten 15 Tage aus den Journalen + offener Trade."""
    if st.get("teil_nachgetragen"):
        return
    import glob
    gesehen = set()
    for pfad in sorted(glob.glob(os.path.join(DATEN, "markt_journal*.csv"))):
        with open(pfad, encoding="utf-8") as f:
            for z in csv.DictReader(f):
                try:
                    t = datetime.strptime("2026 " + z["einstieg"], "%Y %d.%m. %H:%M").replace(tzinfo=BERLIN).timestamp()
                    en, sl = float(z["kurs_ein"]), float(z["sl"])
                except (KeyError, ValueError):
                    continue
                if t in gesehen or now - t > 15 * 86400:
                    continue
                gesehen.add(t)
                teil_anlegen(st, 1 if z["richtung"] == "KAUF" else -1, en, sl, t)
    tr = st.get("trade")
    if tr and not tr.get("teil"):
        teil_anlegen(st, tr["dir"], tr["en"], tr["sl"], tr["t"]); tr["teil"] = 1
    st["teil_schatten"] = sorted(st.get("teil_schatten") or [], key=lambda x: x["t"])
    teil_pruefen(st, kerzen("5m", 16), now)
    st["teil_nachgetragen"] = 1
    print("Teil-Schatten: %d alte Trades nachgetragen" % len(gesehen))


NACH_DATEI = os.path.join(DATEN, "markt_nachlegen_schatten.csv")
NACH_PLAENE = {"0.5/0.5": 0.5, "0.5/1": 1.0, "0.5/rest": None}   # Stop 0,5 R; Ziel in R des Haupttrades (None = dessen Restziel)
NACH_KOSTEN = 0.001            # 0,1 % vom Kurs je Nachkauf (Gebuehren + Slippage)


def nachlegen_signal(st, tr, sig, sperre, kurs, score, now):
    """NUR SCHATTEN (seit 23.12.2026, Wunsch Noman: nach dem Teilgewinn nochmal nachlegen, aber nur unter
    strengeren Bedingungen). Variante "signal": Der Haupttrade hat 1R erreicht (Teilgewinn) UND ein neues Signal
    in Trade-Richtung besteht alle Filter (Score >= +-5, Veto, Trendfilter = voller Trend), keine Fed-Sperre.
    Hoechstens ein Nachkauf je Haupttrade und Variante. Stop 0,5 R (R = Stop-Abstand des Haupttrades), Ziele
    0,5 R / 1 R / Restziel des Haupttrades. Ergebnis in R des Nachkaufs (1 = sein Stop-Abstand), nach Kosten."""
    if not tr or tr.get("nachgelegt") or sig != tr["dir"] or sperre:
        return
    if _nach_teilgewinn(tr):
        tr["nachgelegt"] = 1
        _nachlegen_anlegen(st, tr, kurs, score, now, "signal")


def nachlegen_fluss(st, tr, teile, sperre, kurs, score, now):
    """NUR SCHATTEN, Variante "spot_perp" (seit 23.12.2026, Wunsch Noman): nach dem Teilgewinn nachlegen, wenn
    Spot UND Perps in der letzten Stunde beide deutlich in Trade-Richtung handeln (je > 5 % netto), auch wenn der
    4H-Trend dagegen zeigt. Der Gesamttrend darf nicht gegen den Trade stehen (84T in Richtung), Veto muss passen."""
    if not tr or tr.get("nachgelegt_fluss") or sperre:
        return
    d = tr["dir"]
    if "Spot und Perps %s" % ("kaufen" if d == 1 else "verkaufen") not in teile.get("Spot/Perp", (0, ""))[1]:
        return
    if teile.get("Trend", (0,))[0] * d < 0 or not _nach_teilgewinn(tr):
        return
    if veto(d, teile, kurs, abs(tr["en"] - tr["sl"])):
        return
    tr["nachgelegt_fluss"] = 1
    _nachlegen_anlegen(st, tr, kurs, score, now, "spot_perp")


def _nach_teilgewinn(tr):
    return (tr.get("best", tr["en"]) - tr["en"]) * tr["dir"] >= abs(tr["en"] - tr["sl"])   # 1R erreicht


def _nachlegen_anlegen(st, tr, kurs, score, now, art):
    d, R = tr["dir"], abs(tr["en"] - tr["sl"])
    risk = 0.5 * R
    v = {}
    for k, zr in NACH_PLAENE.items():
        tp = tr["tp_orig"] if zr is None else kurs + d * zr * R
        if (tp - kurs) * d > 0:                                     # Restziel liegt noch vor dem Kurs
            v[k] = {"tp": tp, "r": None, "ende": None}
    if not v:
        return
    st.setdefault("nachlegen_schatten", []).append({"t": now, "dir": d, "en": kurs, "sl": kurs - d * risk, "art": art,
                                                     "risk": risk, "score": score, "t_haupt": tr["t"], "bis": now, "v": v})
    print("Nachlegen-Schatten (%s): %s bei %.0f, Stop %.0f, Ziele %s" % (
        art, "KAUF" if d == 1 else "VERKAUF", kurs, kurs - d * risk, " / ".join("%.0f" % x["tp"] for x in v.values())))


def nachlegen_pruefen(st, m5, now):
    rest = []
    for s_ in st.get("nachlegen_schatten") or []:
        d, en, risk = s_["dir"], s_["en"], s_["risk"]
        kosten = en * NACH_KOSTEN / risk
        for x in m5:
            if x["t"] < s_["bis"] or x["t"] + 300 > now:
                continue
            s_["bis"] = x["t"] + 300
            gegen = x["h"] if d < 0 else x["l"]
            fuer = x["l"] if d < 0 else x["h"]
            for v in s_["v"].values():
                if v["ende"] is not None:
                    continue
                if x["t"] > s_["t"] + STOP_FRIST:
                    v["r"], v["ende"] = (x["o"] - en) * d / risk - kosten, "Frist"
                elif (gegen - s_["sl"]) * d <= 0:                   # Stop zuerst, wenn beides in einer Kerze
                    v["r"], v["ende"] = -1.0 - kosten, "Stop"
                elif (fuer - v["tp"]) * d >= 0:
                    v["r"], v["ende"] = (v["tp"] - en) * d / risk - kosten, "Ziel"
        if any(v["ende"] is None for v in s_["v"].values()):
            rest.append(s_)
            continue
        keys = list(NACH_PLAENE)
        anhaengen(NACH_DATEI, ["einstieg", "art", "richtung", "kurs", "score", "haupt_einstieg", "risiko_usd"]
                  + ["r_" + k for k in keys] + ["ende_" + k for k in keys],
                  [zeit(s_["t"]), s_.get("art", "signal"), "KAUF" if d == 1 else "VERKAUF", round(en), s_["score"],
                   zeit(s_["t_haupt"]), round(risk)]
                  + [round(s_["v"][k]["r"], 2) if k in s_["v"] else "" for k in keys]
                  + [s_["v"][k]["ende"] if k in s_["v"] else "" for k in keys])
        print("Nachlegen-Schatten beendet: " + " ".join("%s %+.2f R" % (k, v["r"]) for k, v in s_["v"].items()))
    st["nachlegen_schatten"] = rest


FRUEH_DATEI = os.path.join(DATEN, "markt_frueh_schatten.csv")
FRUEH_SCORE = 3                # ab Score +-3 (statt +-5)
FRUEH_ZIELE = (1.0, 1.5, 2.0)  # Ziel in R; Stop 1,5 ATR wie beim echten Bot
FRUEH_PAUSE = 6 * 3600         # gleiche Richtung fruehestens 6 h nach dem letzten Frueh-Einstieg


def frueh_anlegen(st, teile, score, kurs, a, sperre, now):
    """NUR SCHATTEN (seit 24.12.2026, Wunsch Noman: Umschwung/Squeeze frueher erkennen als mit Score 5).
    Ausloeser OHNE Trendfilter: Score >= +3 (bzw. <= -3), Perps 1h netto > +3 % (bzw. < -3 %) und mindestens doppelt
    so viele geschaetzte Liquidationen in Trade-Richtung (OKX, +-3 %: fuer Long Shorts darueber) wie auf der Gegenseite.
    Hoechstens ein offener Frueh-Schatten. Stop 1,5 ATR, Ziele 1 / 1,5 / 2 R. Ergebnis in R nach Kosten. Aendert nichts."""
    if st.get("frueh_schatten") or sperre or abs(score) < FRUEH_SCORE or not a:
        return
    d = 1 if score > 0 else -1
    if now - (st.get("frueh_letzt") or {}).get(str(d), 0) < FRUEH_PAUSE:
        return
    mp = re.search(r"Perp ([+-]?\d+(?:\.\d+)?) %", teile.get("Spot/Perp", (0, ""))[1])
    ml = re.search(r"Shorts darueber (\d+(?:\.\d+)?) Mio / Longs darunter (\d+(?:\.\d+)?) Mio", teile.get("Liq-Cluster", (0, ""))[1])
    if not mp or not ml:
        return
    perp, oben, unten = float(mp.group(1)), float(ml.group(1)), float(ml.group(2))
    vor, gegen = (oben, unten) if d == 1 else (unten, oben)
    if perp * d <= 3 or vor < 2 * max(gegen, 0.1):
        return
    R = 1.5 * a
    st["frueh_schatten"] = {"t": now, "dir": d, "en": kurs, "sl": kurs - d * R, "risk": R, "score": score, "perp": perp,
                            "vor": vor, "gegen": gegen, "trend": teile.get("Trend", (0, ""))[1], "bis": now,
                            "v": {"%.1f" % z: {"tp": kurs + d * z * R, "r": None, "ende": None} for z in FRUEH_ZIELE}}
    st.setdefault("frueh_letzt", {})[str(d)] = now
    print("Frueh-Schatten: %s bei %.0f (Score %+d, Perp %+.0f %%, Liq %.0f vs %.0f Mio), Stop %.0f" % (
        "KAUF" if d == 1 else "VERKAUF", kurs, score, perp, vor, gegen, kurs - d * R))


FRUEH2_DATEI = os.path.join(DATEN, "markt_frueh2_schatten.csv")


def frueh2_anlegen(st, tr, teile, score, kurs, h1, a, sperre, now):
    """NUR SCHATTEN, Variante 2 (seit 24.12.2026, Wunsch Noman nach Auswertung der 13 Shorts): Einstieg schon bei
    Score >= +3 / <= -3, aber NUR wenn der Kurs in den 6 Stunden davor noch nicht stark in Trade-Richtung gelaufen ist
    (weniger als 1 R = 1,5 ATR). Grund: Kam -3 erst nach einem grossen Abverkauf, folgte meist zuerst der Bounce.
    Kein offener echter Trade, Trend nicht dagegen, keine Fed-Sperre, gleiche Richtung fruehestens nach 6 h.
    Stop 1,5 ATR, Ziele 1 / 1,5 / 2 R, Ergebnis in R nach Kosten. Aendert nichts."""
    if tr or st.get("frueh2_schatten") or sperre or abs(score) < FRUEH_SCORE or not a:
        return
    d = 1 if score > 0 else -1
    if teile.get("Trend", (0,))[0] * d < 0:
        return
    if now - (st.get("frueh2_letzt") or {}).get(str(d), 0) < FRUEH_PAUSE:
        return
    fertig = [x for x in h1 if x["t"] + 3600 <= now]
    if len(fertig) < 7:
        return
    R = 1.5 * a
    vorher = (kurs - fertig[-7]["c"]) * d                  # in den 6 h davor schon gelaufen (in Trade-Richtung)
    if vorher >= R:
        return
    st["frueh2_schatten"] = {"t": now, "dir": d, "en": kurs, "sl": kurs - d * R, "risk": R, "score": score, "bis": now,
                             "extra": {"vorher_6h_r": round(vorher / R, 2), "trend": teile.get("Trend", (0, ""))[1]},
                             "v": {"%.1f" % z: {"tp": kurs + d * z * R, "r": None, "ende": None} for z in FRUEH_ZIELE}}
    st.setdefault("frueh2_letzt", {})[str(d)] = now
    print("Frueh2-Schatten: %s bei %.0f (Score %+d, 6 h vorher %+.2f R), Stop %.0f" % (
        "KAUF" if d == 1 else "VERKAUF", kurs, score, vorher / R, kurs - d * R))


ZWISCHEN_DATEI = os.path.join(DATEN, "markt_zwischen_schatten.csv")
ZWISCHEN_CHOP = 55             # Zwischenzone: Choppiness ueber 40 (sonst kein Block), aber hoechstens 55


def zwischen_anlegen(st, tr, sig, tf_code, tw, kurs, a, sperre, score, now):
    """NUR SCHATTEN (seit 24.12.2026, Wunsch Noman: Seitwaertsphasen nicht ganz aussetzen, sondern mit kleinerem
    Einsatz handeln). Ausloeser: ein Signal wird vom Trendfilter NUR wegen "seitwaerts" gesperrt (voller Trend, OI ok),
    und die Choppiness liegt in der Zwischenzone (40 < Chop <= 55, ADX < 25). Kein offener echter Trade, keine
    Fed-Sperre, hoechstens ein offener Zwischen-Schatten. Stop 1,5 ATR, Ziele 1 / 1,5 / 2 R, Ergebnis in R nach Kosten;
    die Auswertung rechnet es mit HALBEM Risiko (0,5 x R) aufs Konto um. Aendert nichts."""
    if tr or sperre or tf_code != "seitwaerts" or st.get("zwischen_schatten") or not a or tw.get("chop") is None:
        return
    if tw["chop"] > ZWISCHEN_CHOP:
        return
    d, R = sig, 1.5 * a
    st["zwischen_schatten"] = {"t": now, "dir": d, "en": kurs, "sl": kurs - d * R, "risk": R, "score": score, "bis": now,
                               "extra": {"adx": round(tw["adx"]), "chop": round(tw["chop"])},
                               "v": {"%.1f" % z: {"tp": kurs + d * z * R, "r": None, "ende": None} for z in FRUEH_ZIELE}}
    print("Zwischen-Schatten: %s bei %.0f (ADX %.0f, Chop %.0f), Stop %.0f, halbes Risiko" % (
        "KAUF" if d == 1 else "VERKAUF", kurs, tw["adx"], tw["chop"], kurs - d * R))


WENDE_DATEI = os.path.join(DATEN, "markt_wende_schatten.csv")


def wende_anlegen(st, teile, score, kurs, d1, h4, a, sperre, now):
    """NUR SCHATTEN (seit 24.12.2026, Wunsch Noman: die Wende erkennen, bevor der 84-Tage-Trend dreht; der dreht
    erst Wochen nach dem Boden). Ausloeser: Score >= +5 (bzw. <= -5), 84T-Trend DAGEGEN, aber 4H (EMA20 > EMA50)
    UND Tag (letzter Tagesschluss ueber EMA20 der Tageskerzen) in Signalrichtung; Veto (Fluss, Wand im Weg) muss
    passen; keine Fed-Sperre. Hoechstens ein offener Wende-Schatten, gleiche Richtung fruehestens nach 6 h.
    Stop 1,5 ATR wie echter Bot, Ziele 1 / 1,5 / 2 R, Ergebnis in R nach Kosten. Aendert nichts."""
    if st.get("wende_schatten") or sperre or abs(score) < SCHWELLE or not a or len(d1) < 90 or len(h4) < 60:
        return
    d = 1 if score > 0 else -1
    if now - (st.get("wende_letzt") or {}).get(str(d), 0) < FRUEH_PAUSE:
        return
    t84 = 1 if d1[-2]["c"] > d1[-85]["c"] else -1
    if t84 * d >= 0:                                        # 84T in Richtung = normaler Bot-Fall
        return
    hc = [x["c"] for x in h4[:-1]]
    dc = [x["c"] for x in d1[:-1]]
    e20d = ema(dc, 20)
    if (1 if ema(hc, 20) > ema(hc, 50) else -1) != d or (1 if dc[-1] > e20d else -1) != d:
        return
    if veto(d, teile, kurs, 1.5 * a):
        return
    R = 1.5 * a
    st["wende_schatten"] = {"t": now, "dir": d, "en": kurs, "sl": kurs - d * R, "risk": R, "score": score, "bis": now,
                            "extra": {"tag_schluss": round(dc[-1]), "tag_ema20": round(e20d), "trend": teile.get("Trend", (0, ""))[1]},
                            "v": {"%.1f" % z: {"tp": kurs + d * z * R, "r": None, "ende": None} for z in FRUEH_ZIELE}}
    st.setdefault("wende_letzt", {})[str(d)] = now
    print("Wende-Schatten: %s bei %.0f (Score %+d, 84T dagegen, 4H + Tag dafuer), Stop %.0f" % (
        "KAUF" if d == 1 else "VERKAUF", kurs, score, kurs - d * R))


def frueh_pruefen(st, m5, now, key="frueh_schatten", datei=None):
    datei = datei or FRUEH_DATEI
    s_ = st.get(key)
    if not s_:
        return
    d, en, risk = s_["dir"], s_["en"], s_["risk"]
    kosten = en * NACH_KOSTEN / risk
    for x in m5:
        if x["t"] < s_["bis"] or x["t"] + 300 > now:
            continue
        s_["bis"] = x["t"] + 300
        gegen = x["h"] if d < 0 else x["l"]
        fuer = x["l"] if d < 0 else x["h"]
        for v in s_["v"].values():
            if v["ende"] is not None:
                continue
            if x["t"] > s_["t"] + STOP_FRIST:
                v["r"], v["ende"] = (x["o"] - en) * d / risk - kosten, "Frist"
            elif (gegen - s_["sl"]) * d <= 0:                     # Stop zuerst, wenn beides in einer Kerze
                v["r"], v["ende"] = -1.0 - kosten, "Stop"
            elif (fuer - v["tp"]) * d >= 0:
                v["r"], v["ende"] = (v["tp"] - en) * d / risk - kosten, "Ziel"
    if any(v["ende"] is None for v in s_["v"].values()):
        return
    keys = ["%.1f" % z for z in FRUEH_ZIELE]
    extra = s_.get("extra") or {"perp_pct": s_.get("perp"), "liq_vor_mio": s_.get("vor"), "liq_gegen_mio": s_.get("gegen"),
                                "trend": s_.get("trend")}
    anhaengen(datei, ["einstieg", "richtung", "kurs", "score"] + list(extra) + ["r_" + k for k in keys] + ["ende_" + k for k in keys],
              [zeit(s_["t"]), "KAUF" if d == 1 else "VERKAUF", round(en), s_["score"]] + list(extra.values())
              + [round(s_["v"][k]["r"], 2) for k in keys] + [s_["v"][k]["ende"] for k in keys])
    print("%s beendet: " % key + " ".join("%sR %+.2f" % (k, s_["v"][k]["r"]) for k in keys))
    st[key] = None


SCORE_DATEI = os.path.join(DATEN, "markt_score.json")


def score_veroeffentlichen(st, now, kurs, score, sig, teile, verworfen, tf_text, tw, sperre, tr):
    """Seit 21.12.2026 (Wunsch Noman: der Claude-Bot auf dem VPS soll den Score des Markt-Bots als Orientierung
    sehen). Jeder Lauf schreibt markt_score.json auf den oeffentlichen Branch markt-daten, lesbar ohne Schluessel:
    https://raw.githubusercontent.com/ffm929/Papier-Bot/markt-daten/markt_score.json
    Nur Information - der Claude-Bot entscheidet selbst."""
    sp, bo = st.get("spuren") or {}, st.get("bounce") or {}
    richtung = "VERKAUFEN" if score <= -SCHWELLE else ("KAUFEN" if score >= SCHWELLE else "neutral")
    daten = {
        "zeit_utc": datetime.utcfromtimestamp(now).strftime("%Y-%m-%d %H:%M"),
        "kurs": round(kurs),
        "score": score,
        "schwelle": SCHWELLE,
        "score_richtung": richtung,
        "signal": {1: "KAUFEN", -1: "VERKAUFEN"}.get(sig, "keins"),
        "verworfen_weil": verworfen or (("Trendfilter: " + tf_text) if tf_text else ""),
        "sperre": sperre or "",
        "trend": {"adx_1h": round(tw.get("adx", 0)), "choppiness": round(tw.get("chop", 0)),
                  "oi_1h_pct": None if tw.get("doi") is None else round(tw["doi"] * 100, 2)},
        "bausteine": {k: {"punkte": v[0], "info": v[1]} for k, v in teile.items()},
        "coinbase_praemie_1h_pct": None if "cb_pct" not in sp else round(sp["cb_pct"], 3),
        "absorption": sp.get("abs"),
        "bounce_gefahr_l14": ("gegen Shorts" if bo.get("dir") == 1 else "gegen Longs") if bo.get("aktiv") else "nein",
        "offener_trade": None if not tr else {"richtung": "LONG" if tr["dir"] == 1 else "SHORT", "einstieg": round(tr["en"]),
                                               "stop": round(tr["sl"]), "ziel": round(tr["tp"])},
        "hinweis": "Markt-Bot (feste Regeln, Trendfolge). Score <= -5 = VERKAUFEN, >= +5 = KAUFEN. Nur Orientierung.",
    }
    with open(SCORE_DATEI, "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, indent=1)


def runde_zahl(kurs):
    """Naechste runde Zahl (500er) zum Wendepunkt und Abstand - nur fuers Journal."""
    z = int(round(kurs / 500.0)) * 500
    return "%d (%d $)" % (z, abs(kurs - z))


def baustein_liq_cluster(kurs):
    """Grobe Liquidations-Heatmap aus OKX: OI-Zuwachs je Stunde -> neue Positionen -> Liquidationspreise."""
    oi = {int(x[0]): float(x[1]) for x in okx("/api/v5/rubik/stat/contracts/open-interest-volume?ccy=BTC&period=1H")}
    tk = {int(x[0]): (float(x[1]), float(x[2])) for x in taker("CONTRACTS", "1H")}
    kz = []
    nach = ""
    for _ in range(3):                                   # 300 Stunden Kerzen (~12 Tage)
        d = okx("/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=1H&limit=100" + nach)
        if not d:
            break
        kz += d
        nach = "&after=%s" % d[-1][0]
    kz = sorted({int(x[0]): (float(x[2]), float(x[3]), float(x[4])) for x in kz}.items())
    longs, shorts = {}, {}                               # Liquidationspreis -> USD
    vorher = None
    for t, (h, l, c) in kz:
        # vorhandene Cluster abarbeiten, die diese Stunde erreicht hat
        for px in [p_ for p_ in longs if p_ >= l]:
            del longs[px]
        for px in [p_ for p_ in shorts if p_ <= h]:
            del shorts[px]
        if t in oi and vorher in oi:
            d_oi = oi[t] - oi[vorher]
            if d_oi > 0:
                s_, b_ = tk.get(t, (1, 1))
                anteil_long = b_ / (b_ + s_) if b_ + s_ else 0.5
                for lev, w in HEBEL.items():
                    lp = int(c * (1 - 1 / lev) // 100) * 100
                    sp = int(c * (1 + 1 / lev) // 100) * 100
                    longs[lp] = longs.get(lp, 0) + d_oi * anteil_long * w
                    shorts[sp] = shorts.get(sp, 0) + d_oi * (1 - anteil_long) * w
            elif d_oi < 0 and oi[vorher] > 0:
                f = max(0.0, 1 + d_oi / oi[vorher])      # Positionen geschlossen: alles anteilig kleiner
                longs = {k: v * f for k, v in longs.items()}
                shorts = {k: v * f for k, v in shorts.items()}
        vorher = t
    unten = sum(v for k, v in longs.items() if kurs * 0.97 <= k < kurs)
    oben = sum(v for k, v in shorts.items() if kurs < k <= kurs * 1.03)
    gl = max(((v, k) for k, v in longs.items() if kurs * 0.95 <= k < kurs), default=(0, 0))
    gs = max(((v, k) for k, v in shorts.items() if kurs < k <= kurs * 1.05), default=(0, 0))
    p = 0
    if oben + unten > 0:
        if oben >= 1.5 * unten:
            p = 1
        elif unten >= 1.5 * oben:
            p = -1
    return p, "geschaetzt (OKX): Shorts darueber %.0f Mio / Longs darunter %.0f Mio $ (+-3 %%); groesste Cluster %d (Short) / %d (Long)" % (
        oben / 1e6, unten / 1e6, gs[1], gl[1])


def max_pain(kurs):
    j = json.loads(get("https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency=BTC&kind=option", timeout=30))["result"]
    verf = {}
    for o in j:
        try:
            _, dat, strike, typ = o["instrument_name"].split("-")
            ts = datetime.strptime(dat, "%d%b%y").replace(hour=8, tzinfo=ZoneInfo("UTC")).timestamp()
        except Exception:
            continue
        if ts > time.time():
            verf.setdefault(ts, []).append((float(strike), typ, float(o.get("open_interest") or 0)))
    if not verf:
        raise RuntimeError("keine Optionen")
    ts = min(verf)
    opts = verf[ts]
    strikes = sorted({s for s, _, _ in opts})
    def schmerz(k):
        return sum(oi * max(0, k - s) if t == "C" else oi * max(0, s - k) for s, t, oi in opts)
    mp = min(strikes, key=schmerz)
    return mp, ts, sum(oi for _, _, oi in opts)


def baustein_maxpain(kurs):
    mp, ts, oi = max_pain(kurs)
    std = (ts - time.time()) / 3600
    d = (kurs - mp) / mp
    p = 0
    if std <= 36 and abs(d) > 0.015:
        p = -1 if d > 0 else 1
    return p, "Max Pain %d (Verfall %s, in %.0f h, OI %.0f BTC), Kurs %+.1f %% davon" % (mp, zeit(ts), std, oi, d * 100)


def baustein_etf():
    t = get("https://farside.co.uk/btc/", timeout=30).decode("utf-8", "replace")
    tage = []
    for zeile in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
        zellen = [re.sub(r"<[^>]+>|&nbsp;", " ", z).strip() for z in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", zeile, re.S)]
        if len(zellen) < 3 or not re.match(r"^\d{2} \w{3} \d{4}$", zellen[0]):
            continue
        tot = zellen[-1].replace(",", "")
        m = re.match(r"^\((\d+(?:\.\d+)?)\)$", tot)
        try:
            wert = -float(m.group(1)) if m else float(tot)
        except ValueError:
            continue
        tage.append((zellen[0], wert))
    if not tage:
        raise RuntimeError("keine ETF-Zeilen")
    dat, wert = tage[-1]
    p = -1 if wert <= -300 else 1 if wert >= 300 else 0
    drei = sum(w for _, w in tage[-3:])
    return p, "US-Spot-ETFs %s: %+.0f Mio $ (3 Tage %+.0f Mio $)" % (dat, wert, drei)


def hl_markt_aktiv():
    return bool(os.environ.get("HL2_SECRET_KEY", "").strip() and os.environ.get("HL2_ACCOUNT_ADDRESS", "").strip())


def cpi_sperre(now):
    """Seit 15.12.2026 (Wunsch Noman): 1 h vor bis 2 h nach US-CPI/PCE keine neuen Trades.
    Termine aus news_sperren.csv (Zeilen 'BTC', taeglich von news_update.py aus dem Forex-Factory-Kalender)."""
    import csv
    import re
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "news_sperren.csv"), encoding="utf-8") as f:
            zeilen = [z for z in csv.DictReader(f) if z.get("paar") == "BTC"]
    except FileNotFoundError:
        return ""
    for z in zeilen:
        m = re.search(r"\((\d\d)\.(\d\d)\. (\d\d):(\d\d) UTC\)", z.get("grund", ""))
        if not m:
            continue
        jahr = int(z["datum"][:4])
        try:
            t = datetime(jahr, int(m.group(2)), int(m.group(1)), int(m.group(3)), int(m.group(4)),
                         tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if t - 3600 <= now <= t + 7200:
            return "US-Inflationsdaten (%s)" % z["grund"]
    return ""


def gesperrt(now):
    cs = cpi_sperre(now)
    if cs:
        return cs
    b = datetime.fromtimestamp(now, BERLIN)
    heute, gestern = b.strftime("%Y-%m-%d"), (b - timedelta(days=1)).strftime("%Y-%m-%d")
    if heute in FED and b.hour >= 18:
        return "Fed-Entscheid heute"
    if gestern in FED and b.hour < 2:
        return "Fed-Entscheid gestern Abend"
    return ""


# ------------------------------------------------------------------ Zustand / Journal
def lade():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def speichere(st):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def anhaengen(pfad, kopf, zeile):
    if os.path.exists(pfad):
        with open(pfad, encoding="utf-8") as f:
            alt = f.readline().strip()
        if alt != ",".join(kopf):                  # neue Spalten -> alte Datei beiseitelegen
            os.replace(pfad, pfad.replace(".csv", "_bis_%s.csv" % datetime.now(BERLIN).strftime("%Y%m%d%H%M")))
    neu = not os.path.exists(pfad)
    with open(pfad, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if neu:
            w.writerow(kopf)
        w.writerow(zeile)


def zeit(ts):
    return datetime.fromtimestamp(ts, BERLIN).strftime("%d.%m. %H:%M")


# ------------------------------------------------------------------ Lauf
def lauf(status=False):
    now = time.time()
    _TAKER.clear()
    st = lade()
    h1 = kerzen("1h", 4)
    h4 = kerzen("4h", 20)
    d1 = kerzen("1d", 100)
    kurs = h1[-1]["c"]
    hoch, tief = h1[-1]["h"], h1[-1]["l"]
    # offener Papier-Trade pruefen (seit letztem Lauf: Hoch/Tief der letzten Stundenkerzen)
    tr = st.get("trade")
    if tr:
        seit = [x for x in h1 if x["t"] >= tr["t"]]   # nur Stundenkerzen, die nach dem Einstieg begonnen haben
        hi = max([x["h"] for x in seit] + [kurs]); lo = min([x["l"] for x in seit] + [kurs])
        d = tr["dir"]
        stop_hit = lo <= tr["sl"] if d == 1 else hi >= tr["sl"]
        ziel_hit = hi >= tr["tp"] if d == 1 else lo <= tr["tp"]
        tr.setdefault("tp_orig", tr["tp"])
        tr["best"] = max(hi, tr.get("best", hi)) if d == 1 else min(lo, tr.get("best", lo))   # weitester Kurs Richtung Ziel
        b_ = st.get("bounce") or {}                # Schatten-Ausstieg L14 (seit 19.12.2026): Bounce gegen den Trade
        if b_.get("aktiv") and b_.get("dir") == -d and "bounce_exit" not in tr:
            R_ = abs(tr["en"] - tr["sl"])
            tr["bounce_exit"] = [now, kurs, round(max(-1.0, (kurs - tr["en"]) * d / R_), 2)]
            print("Bounce-Schatten: haette bei %.0f geschlossen (%+.2f R)" % (kurs, tr["bounce_exit"][2]))
        try:                                      # Ziel-Schatten (seit 18.12.2026, nur beobachten)
            ziel_schatten_planen(tr)
        except Exception as e:
            print("Ziel-Schatten nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:100]))
        if stop_hit or ziel_hit:
            ex = tr["sl"] if stop_hit else tr["tp"]
            R = abs(tr["en"] - tr["sl"])
            r = (ex - tr["en"]) * d / R
            grund = "Stop" if stop_hit else "Ziel"
            if not hl_markt_aktiv():              # mit Wallet meldet hl_markt.py das echte Ergebnis selbst
                telegram("BTC: Position schliessen")   # Wunsch Noman 06.12.: nur die Anweisung, sonst nichts
            print("Papier-Trade beendet: %s %s %.0f -> %.0f, %+.2f R" % (grund, "KAUF" if d == 1 else "VERKAUF", tr["en"], ex, r))
            # Auswertung "Ziel knapp verpasst" (seit 10.12.): wie weit kam der Kurs, haette das alte Ziel gereicht,
            # lag eine runde Zahl / echte Wand kurz davor? Erst wenn sich das haeuft, Regel verschaerfen.
            best_r = (tr["best"] - tr["en"]) * d / R
            orig_hit = (tr["best"] - tr["tp_orig"]) * d >= 0
            anhaengen(JOURNAL, ["einstieg", "richtung", "score", "kurs_ein", "sl", "tp", "ausstieg", "kurs_aus", "grund", "r",
                                "tp_original", "ziel_vorgezogen", "bester_kurs", "bester_r", "original_erreicht",
                                "verpasst_um_usd", "runde_zahl_wendepunkt", "wand_kurz_vor_ziel", "bausteine", "filter"],
                      [zeit(tr["t"]), "KAUF" if d == 1 else "VERKAUF", tr["score"], round(tr["en"]), round(tr["sl"]), round(tr["tp"]),
                       zeit(now), round(ex), grund, round(r, 2),
                       round(tr["tp_orig"]), tr.get("vorgezogen", ""), round(tr["best"]), round(best_r, 2),
                       "ja" if orig_hit else "nein", "" if orig_hit else round((tr["tp_orig"] - tr["best"]) * d),
                       runde_zahl(tr["best"]) if not orig_hit else "", tr.get("wand_nah", ""),
                       " ".join("%s=%+d" % (k.replace(" ", "_"), v) for k, v in tr.get("bausteine", {}).items()),
                       " ".join("%s=%s" % (k, v) for k, v in tr.get("filter", {}).items())])
            st["letzter_trade"] = dict(tr, r=round(r, 2), ex=ex, grund=grund, t_aus=now)   # fuer die Trade-Auswertung
            try:                                  # Bounce-Schatten L14 (seit 19.12.2026)
                bx = tr.get("bounce_exit")
                anhaengen(BOUNCE_DATEI, ["einstieg", "ausstieg", "richtung", "r_echt", "bounce_ausstieg", "zeit", "kurs",
                                         "r_bounce", "bounce_beim_einstieg"],
                          [zeit(tr["t"]), zeit(now), "KAUF" if d == 1 else "VERKAUF", round(r, 2), "ja" if bx else "nein",
                           zeit(bx[0]) if bx else "", round(bx[1]) if bx else "", bx[2] if bx else round(r, 2),
                           (tr.get("filter") or {}).get("bounce", "")])
            except Exception as e:
                print("Bounce-Schatten: %s: %s" % (type(e).__name__, str(e)[:100]))
            try:
                ziel_schatten_abschluss(tr, r, now)
            except Exception as e:
                print("Ziel-Schatten-Abschluss: %s: %s" % (type(e).__name__, str(e)[:100]))
            st["trade"] = None
            tr = None
    try:
        schatten_pruefen(st, h1, kurs, now)              # vom Trendfilter blockierte Signale (seit 17.12.2026)
    except Exception as e:
        print("Trendfilter-Schatten: %s: %s" % (type(e).__name__, str(e)[:100]))
    # echte Position in der getrennten Hyperliquid-Wallet (hl_markt.py) absichern
    hl_info = ""
    if hl_markt_aktiv():
        import hl_markt
        hl_info = hl_markt.pruefen(st, telegram, trade_auswertung)
    try:                                                  # grosse Hyperliquid-Wallets (seit 15.12., nur beobachten)
        wl = wale_update(st, now)
        print("Wale: %d long (%.1f Mio $) / %d short (%.1f Mio $) -> %s" % (
            wl["n_long"], wl["long_usd"] / 1e6, wl["n_short"], wl["short_usd"] / 1e6, wl["seite"]))
    except Exception as e:
        print("Wale nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:100]))
    # Bausteine
    teile = {}
    teile["Trend"] = baustein_trend(d1, h4)
    try:
        teile["Funding/OI"] = baustein_funding(st, kurs)
    except Exception as e:
        teile["Funding/OI"] = (0, "nicht verfuegbar")
    m5 = None
    try:                                                  # zuerst Waende (Alter/Spoof), dann Orderbuch-Druck ohne junge Waende
        m5 = kerzen("5m", 1)
        waende = baustein_waende(st, kurs, m5)
    except Exception as e:
        waende = (0, "nicht verfuegbar (%s: %s)" % (type(e).__name__, str(e)[:80]))
    teile["Orderbuch"] = baustein_orderbuch(st, kurs)
    teile["Liquidationen"] = baustein_liquidationen()
    teile["Stimmung"] = baustein_stimmung()
    items = news()
    pi, ii, beispiele = baustein_institutionen(items, kurs)
    teile["Institutionen"] = (pi, ii)
    teile["Makro"] = baustein_makro(items)
    for name, fn in (("Spot/Perp", lambda: baustein_cvd(h1)),
                     ("Waende", lambda: waende),
                     ("Liq-Cluster", lambda: baustein_liq_cluster(kurs)),
                     ("Max Pain", lambda: baustein_maxpain(kurs)),
                     ("ETF", baustein_etf)):
        try:
            teile[name] = fn()
        except Exception as e:
            teile[name] = (0, "nicht verfuegbar (%s: %s)" % (type(e).__name__, str(e)[:80]))
    try:                                                  # Retest-Schatten (seit 18.12.2026, nur beobachten)
        if tr and not tr.get("retest"):                   # offener Trade von vorher: einmal nachtragen
            retest_anlegen(st, tr["dir"], tr["en"], tr["sl"], tr["tp_orig"], tr["t"])
            tr["retest"] = 1
        retest_pruefen(st, m5 or kerzen("5m", 1), now)
        stop_schatten_nachtragen(st, now)
        stop_schatten_pruefen(st, m5 or kerzen("5m", 1), now)     # Stop-Abstand-Schatten (seit 19.12.2026)
        if tr and not tr.get("haufen"):                   # Haufen-Stop-Schatten (seit 21.12.2026): offenen Trade nachtragen
            haufen_anlegen(st, tr["dir"], tr["en"], tr["sl"], tr["tp_orig"], tr["t"], nachgetragen=True)
            tr["haufen"] = 1
        haufen_pruefen(st, m5 or kerzen("5m", 1), now)
        teil_nachtragen(st, now)                          # Drei-Teilverkaeufe-Schatten (seit 21.12.2026)
        teil_pruefen(st, m5 or kerzen("5m", 1), now)
        nachlegen_pruefen(st, m5 or kerzen("5m", 1), now)      # Nachlegen-Schatten (seit 23.12.2026)
        frueh_pruefen(st, m5 or kerzen("5m", 1), now)          # Frueh-Schatten (seit 24.12.2026)
        frueh_pruefen(st, m5 or kerzen("5m", 1), now, "frueh2_schatten", FRUEH2_DATEI)
        frueh_pruefen(st, m5 or kerzen("5m", 1), now, "wende_schatten", WENDE_DATEI)   # Wende-Schatten (seit 24.12.2026)
        frueh_pruefen(st, m5 or kerzen("5m", 1), now, "zwischen_schatten", ZWISCHEN_DATEI)  # Zwischenzone (seit 24.12.2026)
    except Exception as e:
        print("Retest-Schatten: %s: %s" % (type(e).__name__, str(e)[:100]))
    # offener Trade: Ziel vor echte Wand ziehen (Papier + Hyperliquid), Waende kurz vor dem Ziel fuers Journal merken
    if tr:
        R = abs(tr["en"] - tr["sl"])
        neu, warum = ziel_vor_wand(tr["dir"], kurs, tr["tp_orig"], R)
        if warum and abs(neu - tr["tp"]) >= 10:
            tr["tp"], tr["vorgezogen"] = neu, "%d vor %s" % (round(neu), warum)
            print("Papier-Ziel vorgezogen auf %.0f (%s)" % (neu, warum))
        seite = "bid" if tr["dir"] < 0 else "ask"
        nah = [(k[2], v) for k, v in _ECHTE_WAENDE.items()
               if k[1] == seite and 0 <= (tr["tp_orig"] - k[2]) * tr["dir"] <= 0.3 * R + 50]
        if nah:
            st_, usd = max(nah, key=lambda x: x[1])
            tr["wand_nah"] = "%d (%.0f Mio $)" % (st_, usd / 1e6)
    if hl_markt_aktiv():
        import hl_markt
        x = hl_markt.ziele_pruefen(st, kurs, ziel_vor_wand, telegram)
        if x:
            hl_info = (hl_info + " | " if hl_info else "") + x
    try:                                                  # Coinbase-Praemie + Absorption (seit 18.12., nur beobachten)
        institutionen_spuren(st, m5 or kerzen("5m", 1), now)
        print("Spuren: " + spuren_text(st))
    except Exception as e:
        print("Spuren nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:100]))
    try:                                                  # Bounce-Gefahr L14 (seit 19.12., nur beobachten)
        mf = re.search(r"Fear & Greed (\d+)", teile["Stimmung"][1])
        st["_kurs"] = kurs
        print(bounce_l14(st, teile["Trend"][0], int(mf.group(1)) if mf else None, now))
    except Exception as e:
        print("Bounce L14 nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:100]))
    try:                                                  # Kaskaden-Druck (seit 16.12., nur beobachten)
        kaskaden_beobachtung(st, kurs, now, m5 or kerzen("5m", 1))
        print("Kaskaden-Druck: " + kaskade_text(st))
    except Exception as e:
        print("Kaskaden-Druck nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:100]))
    score = sum(v[0] for v in teile.values())
    pro = sum(1 for v in teile.values() if v[0] > 0)
    contra = sum(1 for v in teile.values() if v[0] < 0)
    sperre = gesperrt(now)
    sig = 0
    if score >= SCHWELLE and pro >= MIN_BAUSTEINE:
        sig = 1
    elif score <= -SCHWELLE and contra >= MIN_BAUSTEINE:
        sig = -1
    verworfen = ""
    if sig:
        verworfen = veto(sig, teile, kurs, 1.5 * atr(h1))
        if verworfen:
            print("Signal %s VERWORFEN: %s" % ("KAUFEN" if sig == 1 else "VERKAUFEN", verworfen))
            st.setdefault("verworfen", []).append([round(now), sig, score, verworfen])
            st["verworfen"] = st["verworfen"][-50:]
            sig = 0
    tw = trend_werte(h1, st)
    tf_text, tf_code = trend_grund(sig, teile, tw) if sig else ("", "ok")
    if sig and tf_text and TREND_FILTER:
        print("Signal %s VERWORFEN (Trendfilter): %s" % ("KAUFEN" if sig == 1 else "VERKAUFEN", tf_text))
        st.setdefault("verworfen", []).append([round(now), sig, score, "Trendfilter: " + tf_text])
        st["verworfen"] = st["verworfen"][-50:]
        if not tr and not sperre and not st.get("tf_schatten"):
            a = atr(h1)
            st["tf_schatten"] = {"t": now, "dir": sig, "en": kurs, "sl": kurs - sig * 1.5 * a, "tp": kurs + sig * 3.0 * a,
                                 "score": score, "code": tf_code, "adx": tw["adx"], "chop": tw["chop"], "doi": tw["doi"]}
        try:                                              # Zwischenzone-Schatten (seit 24.12.2026)
            zwischen_anlegen(st, tr, sig, tf_code, tw, kurs, atr(h1), sperre, score, now)
        except Exception as e:
            print("Zwischen-Schatten: %s: %s" % (type(e).__name__, str(e)[:100]))
        sig = 0
    try:                                                  # Nachlegen-Schatten (seit 23.12.2026, nur beobachten)
        nachlegen_signal(st, tr, sig, sperre, kurs, score, now)
        nachlegen_fluss(st, tr, teile, sperre, kurs, score, now)   # Variante Spot+Perp (auch gegen 4H-Trend)
        frueh_anlegen(st, teile, score, kurs, atr(h1), sperre, now)  # Frueh-Schatten ab Score 3 (seit 24.12.2026)
        frueh2_anlegen(st, tr, teile, score, kurs, h1, atr(h1), sperre, now)  # Variante 2: nur wenn noch nicht gelaufen
        wende_anlegen(st, teile, score, kurs, d1, h4, atr(h1), sperre, now)    # Wende: 4H + Tag dafuer, 84T dagegen
    except Exception as e:
        print("Nachlegen-Schatten: %s: %s" % (type(e).__name__, str(e)[:100]))
    try:                                                  # Score fuer den Claude-Bot (seit 21.12.2026)
        score_veroeffentlichen(st, now, kurs, score, sig, teile, verworfen, tf_text, tw, sperre, tr)
    except Exception as e:
        print("markt_score.json: %s: %s" % (type(e).__name__, str(e)[:100]))
    if datetime.utcfromtimestamp(now).minute < 5 or sig:   # Messung stuendlich protokollieren (und bei Signal)
      anhaengen(LOG, ["zeit_utc", "kurs", "score"] + list(teile.keys()),
              [datetime.utcfromtimestamp(now).strftime("%Y-%m-%d %H:%M"), round(kurs), score] + [v[0] for v in teile.values()])
    zeilen = "\n".join("%s %+d · %s" % (k, v[0], v[1]) for k, v in teile.items())
    if sig and not tr and not sperre:
        a = atr(h1)
        sl = kurs - sig * 1.5 * a
        tp_orig = kurs + sig * 3.0 * a
        tp, warum = ziel_vor_wand(sig, kurs, tp_orig, 1.5 * a)
        if warum:
            print("Ziel vorgezogen: %.0f statt %.0f (%s)" % (tp, tp_orig, warum))
        st["trade"] = {"t": now, "dir": sig, "en": kurs, "sl": sl, "tp": tp, "tp_orig": tp_orig, "score": score,
                       "vorgezogen": ("%d vor %s" % (round(tp), warum)) if warum else "",
                       "bausteine": {k: v[0] for k, v in teile.items()},   # seit 10.12.: fuer die Wochen-Auswertung
                       "filter": dict(beobachtungs_filter(st, sig, h1, now),  # seit 15.12.: nur beobachten
                                      trendfilter=tf_code, adx=round(tw["adx"]), chop=round(tw["chop"]))}
        try:
            retest_anlegen(st, sig, kurs, sl, tp_orig, now)
            st["trade"]["retest"] = 1
        except Exception as e:
            print("Retest-Schatten anlegen: %s: %s" % (type(e).__name__, str(e)[:100]))
        try:
            stop_schatten_anlegen(st, sig, kurs, a, now)
        except Exception as e:
            print("Stop-Schatten anlegen: %s: %s" % (type(e).__name__, str(e)[:100]))
        try:
            haufen_anlegen(st, sig, kurs, sl, tp_orig, now)
            st["trade"]["haufen"] = 1
        except Exception as e:
            print("Haufen-Schatten anlegen: %s: %s" % (type(e).__name__, str(e)[:100]))
        try:
            teil_anlegen(st, sig, kurs, sl, now)
            st["trade"]["teil"] = 1
        except Exception as e:
            print("Teil-Schatten anlegen: %s: %s" % (type(e).__name__, str(e)[:100]))
        zusatz = ""
        if hl_markt_aktiv():                     # seit 07.12.: automatisch in der getrennten Wallet handeln
            import hl_markt
            hl_info, details = hl_markt.ausfuehren(sig, sl, tp_orig, st, telegram, ziel_vor_wand)
            if details:
                zusatz = " – automatisch eröffnet\n\n" + details      # Wunsch Noman 07.12.: Einsatz/Ziele dazu
        telegram("%s BTC: %s%s" % ("🟢" if sig == 1 else "🔴", "KAUFEN" if sig == 1 else "VERKAUFEN", zusatz))   # ohne Wallet: nur die Anweisung
        print("Signal %s | Kurs %.0f | Stop %.0f | Ziel %.0f | Score %+d" % ("KAUFEN" if sig == 1 else "VERKAUFEN", kurs, sl, tp, score))
        print(zeilen)
        with open(os.path.join(DATEN, "markt_letztes_signal.txt"), "w", encoding="utf-8") as f:
            f.write("%s  %s  Kurs %.0f  Stop %.0f  Ziel %.0f  Score %+d\n%s\n" % (
                zeit(now), "KAUFEN" if sig == 1 else "VERKAUFEN", kurs, sl, tp, score, zeilen))
    else:
        print("Kein neues Signal. Score %+d%s%s" % (score, " | Sperre: " + sperre if sperre else "", " | Trade offen" if tr else ""))
        print(zeilen)
    print("Trendfilter: " + trend_text(tw))
    if hl_info:
        print(hl_info)
    # Stop-Karte (seit 16.12., nur beobachten) erst nach Signal/Ausfuehrung: ihre vielen Hyperliquid-Abfragen
    # sollen keinen Trade ausbremsen (429). Signal und Kaskaden-Druck nutzen die Karte vom letzten Lauf (<= 5 Min alt).
    try:
        stop_karte(st, now, kurs)
        print("Stop-Karte: " + stops_text(st, kurs))
    except Exception as e:
        print("Stop-Karte nicht verfuegbar: %s: %s" % (type(e).__name__, str(e)[:100]))
    if status:
        telegram("📊 BTC Markt-Bot – Status %s\nKurs %s $ | Score %+d (Signal ab ±%d)%s\nTrendfilter: %s\n%s\n\n%s\n\nStop-Karte (nur Info): %s" % (
            zeit(now), zahl(kurs), score, SCHWELLE, "\nSperre: " + sperre if sperre else "", trend_text(tw),
            ("Papier-Trade offen: %s %s $, Stop %s $, Ziel %s $" % ("KAUF" if tr["dir"] == 1 else "VERKAUF", zahl(tr["en"]), zahl(tr["sl"]), zahl(tr["tp"]))) if tr else "Kein Papier-Trade offen.",
            zeilen, stops_text(st, kurs) + "\nKaskaden-Druck: " + kaskade_text(st)))
    st["letzter_lauf"] = now
    speichere(st)


def selftest():
    items = [("BlackRock's IBIT sees record outflow as bitcoin slides", ""),
             ("Strategy buys another 2,000 bitcoin", ""),
             ("US government transfers seized bitcoin to exchange", ""),
             ("Fed expected to hike rates next week", "")]
    print(baustein_institutionen(items, 46000))
    print(baustein_makro(items))
    b = [{"t": i, "o": 1, "h": 2 + i % 3, "l": 1, "c": 1.5 + i % 2} for i in range(30)]
    print("ATR", atr(b))
    print("Sperre 09.12. 19:00:", gesperrt(datetime(2026, 12, 9, 19, tzinfo=BERLIN).timestamp()))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "selftest":
        selftest()
    else:
        lauf(status=bool(a and a[0] == "status") or os.environ.get("IMMER") == "1")
