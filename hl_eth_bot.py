"""
Hyperliquid-Bot fuer ETH Momentum (28 Tage, Freitagsentscheidung 22:00 UTC, Notfall-Stop 3 ATR).
Kopie von hl_btc_bot.py mit eigenen Einstellungen und eigener Statusdatei (hl_eth_status.json).

Backtest (Yahoo-Tageskerzen 2017-2026, Kosten 0,05 % je Wechsel + 4 % p.a.): Long/Short 28 Tage
Sharpe 0,89 (bis 05/2021) / 0,93 (ab 06/2021), 8/10 Jahre positiv; mit 3-ATR-Stop 1,16 / 1,06.
Korrelation zu BTC-84: 0,34. Siehe Projekt-Doc backtests/momentum-weitere-maerkte.md.

Sicherheit:
  - HL_ETH_AKTIV muss "1" sein, sonst ruht der Bot (Standard 0).
  - Gleiches Hyperliquid-Konto wie der ETH-Bot (Cross-Margin): Deckel = Hebel x Konto MINUS der
    Positionsgroesse aller anderen Coins, damit BTC + ETH zusammen den Hebel nicht ueberschreiten.

Umgebungsvariablen (zusaetzlich zu HL_SECRET_KEY, HL_ACCOUNT_ADDRESS, HL_NETZ):
  HL_ETH_AKTIV        "1" = Bot handelt, sonst ruht er
  HL_ETH_RISIKO_PCT   % vom Kontostand, den ein Notfall-Stop kosten darf (Standard 10)
  HL_ETH_GROESSE      feste Groesse in ETH statt Risiko-Rechnung (Standard 0 = aus)
  HL_HEBEL            Hebel (cross), Standard 5 (gleich wie ETH-Bot)
  HL_TROCKEN          "1" = nichts senden, nur anzeigen was passieren wuerde
"""
import json
import math
import os
import sys

import pandas as pd

import schatten_usdjpy as su
from schatten_usdjpy import lade, sende

COIN = "ETH"
LOOKBACK_TAGE = 28
ETH_START = pd.Timestamp(os.environ.get("HL_ETH_START", "2026-11-27"), tz="UTC")   # erstes Freitagssignal
AKTIV = os.environ.get("HL_ETH_AKTIV", "0") == "1"
# Nur bei manuellem Start mit Haken "aufstocken": offene Position auf die Soll-Groesse (Risiko % bis zum
# bestehenden Stop, aktueller Kontowert) nachkaufen. Nie verkleinern, nie gegen das Signal, nie ohne Stop.
AUFSTOCKEN = os.environ.get("HL_AUFSTOCKEN", "false").lower() == "true"
STATUS_DATEI = os.environ.get("HL_ETH_STATUS_DATEI", "hl_eth_status.json")
NETZ = os.environ.get("HL_NETZ", "testnet").strip().lower()
GROESSE = float(os.environ.get("HL_ETH_GROESSE", "0") or 0)   # >0 = feste Groesse, 0 = nach Risiko
RISIKO = float(os.environ.get("HL_ETH_RISIKO_PCT", "10"))           # % vom Konto, den ein Stop kosten darf
HEBEL = int(os.environ.get("HL_HEBEL", "5"))                  # zugleich Obergrenze: Position <= Hebel x Konto
TROCKEN = os.environ.get("HL_TROCKEN", "0") == "1"
IMMER = os.environ.get("HL_IMMER", "0") == "1"
SLIPPAGE = 0.01                 # 1 % fuer Market-Orders
STOP_LIMIT_ABSTAND = 0.10       # Stop-Market: schlechtester Fuellkurs 10 % hinter dem Trigger


def px(x):
    """ETH-Preise bei Hyperliquid: max. 5 signifikante Stellen und max. 2 Nachkommastellen (6 - szDecimals 4)."""
    if x <= 0:
        return 0.0
    stellen = max(0, min(2, 5 - int(math.floor(math.log10(abs(x)))) - 1))
    return round(x, stellen)


def sz(x):
    return math.floor(abs(x) * 1e4 + 1e-6) / 1e4          # ETH: 4 Nachkommastellen


def eth_momentum(he, now):
    """Signal wie BTC-Momentum, aber 28 Tage Rueckblick und Start am ETH_START (gleiche Stop-Logik 3 ATR)."""
    alt = (su.START, su.BTC_LOOKBACK_TAGE)
    su.START, su.BTC_LOOKBACK_TAGE = ETH_START, LOOKBACK_TAGE
    try:
        return su.btc_momentum(he, now, 1.0)
    finally:
        su.START, su.BTC_LOOKBACK_TAGE = alt


def lade_status():
    try:
        with open(STATUS_DATEI) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def speichere_status(s):
    with open(STATUS_DATEI, "w") as f:
        json.dump(s, f, indent=2, ensure_ascii=False)


def pruefe(resp, was):
    """Antwort von Hyperliquid pruefen, Fehler als Exception."""
    if not isinstance(resp, dict) or resp.get("status") != "ok":
        raise RuntimeError(f"{was}: {resp}")
    data = (resp.get("response") or {}).get("data") or {}
    for st in data.get("statuses", []):
        if isinstance(st, dict) and "error" in st:
            raise RuntimeError(f"{was}: {st['error']}")
    return resp


class Hyperliquid:
    def __init__(self):
        key, addr = os.environ.get("HL_SECRET_KEY"), os.environ.get("HL_ACCOUNT_ADDRESS")
        if not key or not addr:
            print("HL_SECRET_KEY / HL_ACCOUNT_ADDRESS noch nicht eingetragen - Bot ruht.")
            raise SystemExit(0)
        from eth_account import Account
        from hyperliquid.exchange import Exchange
        from hyperliquid.info import Info
        from hyperliquid.utils import constants

        k = key.strip().lower().removeprefix("0x")
        if len(k) != 64:
            msg = (f"HL_SECRET_KEY hat {len(k)} statt 64 Zeichen. "
                   + ("Das ist eine Adresse, nicht der private Schluessel." if len(k) == 40 else "Bitte pruefen."))
            sende("🤖 Hyperliquid ETH-Bot: ❌ " + msg)
            raise SystemExit(msg)
        key = "0x" + k
        if NETZ not in ("testnet", "mainnet"):
            raise SystemExit(f"HL_NETZ muss testnet oder mainnet sein, nicht {NETZ!r}")
        url = constants.MAINNET_API_URL if NETZ == "mainnet" else constants.TESTNET_API_URL
        self.addr = addr
        self.info = Info(url, skip_ws=True)
        self.ex = Exchange(Account.from_key(key), url, account_address=addr)

    def position(self):
        """ETH-Position in ETH (positiv = Long, negativ = Short)."""
        st = self.info.user_state(self.addr)
        for ap in st.get("assetPositions", []):
            p = ap.get("position", {})
            if p.get("coin") == COIN:
                return float(p.get("szi", 0)), st
        return 0.0, st

    def spot_usdc(self):
        """Freie USDC im Spot-Guthaben. Seit 29.11.2026 bekannt: Einzahlungen ueber die Base-App landen dort und
        zaehlen bei Hyperliquid als Sicherheit (Unified Account), stehen aber NICHT im Perps-accountValue."""
        try:
            for b in self.info.spot_user_state(self.addr).get("balances", []):
                if b.get("coin") == "USDC":
                    return max(0.0, float(b.get("total", 0)) - float(b.get("hold", 0)))
        except Exception as e:
            print("Spot-Guthaben nicht lesbar:", e)
        return 0.0

    def konto(self):
        """Gesamtwert = Perps-Kontowert + freie Spot-USDC."""
        st = self.info.user_state(self.addr)
        return float(st.get("marginSummary", {}).get("accountValue", 0)) + self.spot_usdc()

    def freie_margin(self):
        """Kontowert minus bereits gebundene Margin (Cross) = was fuer eine neue Position frei ist."""
        st = self.info.user_state(self.addr)
        ms = st.get("crossMarginSummary") or st.get("marginSummary", {})
        return max(0.0, float(ms.get("accountValue", 0)) - float(ms.get("totalMarginUsed", 0))) + self.spot_usdc()

    def andere_positionen(self):
        """Positionswert (USD) aller anderen Coins auf dem Konto (z. B. ETH-Bot)."""
        st = self.info.user_state(self.addr)
        return sum(abs(float(ap["position"].get("positionValue") or 0)) for ap in st.get("assetPositions", [])
                   if ap.get("position", {}).get("coin") != COIN)

    def stop_orders(self):
        return [o for o in self.info.frontend_open_orders(self.addr)
                if o.get("coin") == COIN and o.get("isTrigger") and o.get("reduceOnly")
                and str(o.get("orderType", "")).startswith("Stop")]      # Take-Profit-Orders bleiben unberuehrt

    def kurs(self):
        return float(self.info.all_mids()[COIN])

    def hebel(self):
        return pruefe(self.ex.update_leverage(HEBEL, COIN, is_cross=True), "Hebel setzen")

    def schliessen(self):
        return pruefe(self.ex.market_close(COIN, slippage=SLIPPAGE), "Position schliessen")

    def eroeffnen(self, richtung, menge):
        return pruefe(self.ex.market_open(COIN, richtung > 0, sz(menge), None, SLIPPAGE), "Position eroeffnen")

    def storno(self, oid):
        return pruefe(self.ex.cancel(COIN, oid), "Stop loeschen")

    def stop(self, richtung, menge, trigger):
        # Long schuetzen = verkaufen unter dem Kurs, Short schuetzen = kaufen ueber dem Kurs
        kaufen = richtung < 0
        limit = trigger * (1 + STOP_LIMIT_ABSTAND if kaufen else 1 - STOP_LIMIT_ABSTAND)
        typ = {"trigger": {"triggerPx": px(trigger), "isMarket": True, "tpsl": "sl"}}
        return pruefe(self.ex.order(COIN, kaufen, sz(menge), px(limit), typ, reduce_only=True), "Stop setzen")


def groesse(konto, kurs, stop, andere=0.0, frei=None):
    """ETH-Menge: Verlust bis Stop = RISIKO % vom Konto, hoechstens 90 % von (Hebel x Konto - andere Positionen)."""
    deckel = max(0.0, 0.9 * HEBEL * konto - andere) / kurs
    if frei is not None:                       # nicht mehr als die freie Margin erlaubt (andere Coins binden Margin)
        deckel = min(deckel, 0.85 * HEBEL * frei / kurs)
    if GROESSE > 0:
        return sz(min(GROESSE, deckel)), "fest" if GROESSE <= deckel else f"fest, gedeckelt auf {HEBEL}x Hebel"
    abstand = abs(kurs - stop)
    menge = konto * RISIKO / 100 / abstand if abstand > 0 else 0
    grund = f"{RISIKO:g} % Risiko"
    if menge > deckel:
        menge, grund = deckel, f"Deckel {HEBEL}x Hebel"
    return sz(menge), grund


def richtung_txt(r):
    return {1: "LONG", -1: "SHORT", 0: "keine Position"}[r]


def plan(signal, hl_pos, status):
    """Entscheidet, was zu tun ist. Reine Logik, ohne Hyperliquid (testbar).

    signal: dict(pos, wechsel (ISO-Zeit des Freitagssignals), stop)
    hl_pos: aktuelle Position bei Hyperliquid in ETH
    status: gespeicherter Merker {"signal": ISO-Zeit, "stop": Kurs, "richtung": +-1}
    Rueckgabe: dict(aktion, ziel, stop, hinweis)
      aktion: "nichts" | "eroeffnen" | "drehen" | "schliessen" | "uebernehmen"
    """
    ist = 0 if abs(hl_pos) < 1e-9 else (1 if hl_pos > 0 else -1)
    neu = signal["wechsel"] is not None and signal["wechsel"] != status.get("signal")

    if neu and signal["pos"] != 0:
        ziel, stop = signal["pos"], signal["stop"]
        if ist == ziel:
            return dict(aktion="uebernehmen", ziel=ziel, stop=stop,
                        hinweis=f"{richtung_txt(ziel)} war schon offen, wird uebernommen (Groesse bleibt)")
        return dict(aktion="drehen" if ist else "eroeffnen", ziel=ziel, stop=stop,
                    hinweis=f"Neues Freitagssignal: {richtung_txt(ziel)}")

    # Signal bereits ausgefuehrt (oder Bot-Signal ist "gestoppt")
    ziel = status.get("richtung", 0) if status.get("signal") else signal["pos"]
    stop = status.get("stop") if status.get("signal") else signal["stop"]
    if ist == 0:
        if status.get("signal") and status.get("richtung"):
            return dict(aktion="nichts", ziel=0, stop=None,
                        hinweis="Position ist zu (Stop ausgeloest oder von Hand geschlossen). "
                                "Neu-Einstieg erst beim naechsten Freitagssignal.")
        return dict(aktion="nichts", ziel=0, stop=None, hinweis="Keine Position, kein neues Signal.")
    if ziel and ist != ziel:
        return dict(aktion="nichts", ziel=ist, stop=None,
                    hinweis=f"ACHTUNG: Hyperliquid ist {richtung_txt(ist)}, Signal sagt {richtung_txt(ziel)}. "
                            "Bot fasst nichts an - bitte von Hand pruefen.")
    return dict(aktion="nichts", ziel=ist, stop=stop, hinweis=f"{richtung_txt(ist)} halten.")


def main():
    now = pd.Timestamp.now(tz="UTC")
    if not AKTIV:
        print("HL_ETH_AKTIV ist nicht 1 - ETH-Bot ruht.")
        return 0
    he = lade("ETH-USD", "120d")
    _, pos, wechsel, info = eth_momentum(he, now)
    signal = {"pos": pos, "wechsel": wechsel.isoformat() if wechsel is not None else None, "stop": info["stop"]}
    # Nach einem Bot-internen Stop ist pos 0 und stop None; der Freitagszeitpunkt bleibt gleich.

    status = lade_status()
    netz = "TESTNET" if NETZ == "testnet" else "ECHTGELD"
    zeilen, gemacht = [f"🤖 Hyperliquid ETH-Bot ({netz}{', Trockenlauf' if TROCKEN else ''})"], False

    hl = Hyperliquid()
    hl_pos, _ = hl.position()
    p = plan(signal, hl_pos, status)
    zeilen.append(p["hinweis"])
    print("Signal:", signal, "| HL-Position:", hl_pos, "| Status:", status, "| Plan:", p)

    try:
        if p["aktion"] in ("eroeffnen", "drehen"):
            if p["stop"] is None:
                raise RuntimeError("Kein Stop-Kurs berechnet (zu wenig ATR-Daten) - eroeffne nicht ohne Stop.")
            if not TROCKEN:
                for o in hl.stop_orders():
                    hl.storno(o["oid"])
                if p["aktion"] == "drehen":
                    hl.schliessen()
                hl.hebel()
            kurs, konto = hl.kurs(), hl.konto()
            menge, grund = groesse(konto, kurs, p["stop"], hl.andere_positionen(), hl.freie_margin())
            if menge * kurs < 11:
                raise RuntimeError(f"Position waere nur {menge * kurs:.0f} $ (Minimum 10 $) - Konto {konto:.0f} $, davon frei "
                                   f"{hl.freie_margin():.0f} $ Margin (Rest gebunden durch andere Positionen). Mehr einzahlen oder warten.")
            if not TROCKEN:
                hl.eroeffnen(p["ziel"], menge)
            verlust = menge * abs(kurs - p["stop"])
            zeilen.append(f"{'Wuerde' if TROCKEN else '✅'} {richtung_txt(p['ziel'])} {menge:g} ETH eroeffnen"
                          f" (~{menge * kurs:,.0f} $, Kurs {kurs:,.0f} $, {grund})\n"
                          f"Konto {konto:,.0f} $ | Verlust bei Stop ca. {verlust:,.0f} $ ({verlust / konto * 100:.0f} %)")
            gemacht = True
        if AUFSTOCKEN and p["aktion"] == "nichts" and p["stop"] is not None and p["ziel"] != 0 \
                and p["ziel"] == signal["pos"] and abs(hl_pos) > 1e-9:
            kurs, konto = hl.kurs(), hl.konto()
            if (p["ziel"] < 0 and kurs >= p["stop"]) or (p["ziel"] > 0 and kurs <= p["stop"]):
                raise RuntimeError("Kurs liegt schon jenseits des Stops - kein Aufstocken.")
            soll, grund = groesse(konto, kurs, p["stop"], hl.andere_positionen(), hl.freie_margin() + abs(hl_pos) * kurs / HEBEL)
            dazu = sz(soll - abs(hl_pos))
            if dazu * kurs < 11:
                zeilen.append(f"Aufstocken nicht noetig: Ist {abs(hl_pos):g} ETH, Soll {soll:g} ETH ({grund}).")
            else:
                if not TROCKEN:
                    hl.eroeffnen(p["ziel"], dazu)
                gesamt = abs(hl_pos) + dazu
                verlust = gesamt * abs(kurs - p["stop"])
                zeilen.append(f"{'Wuerde' if TROCKEN else '✅'} aufstocken: +{dazu:g} ETH {richtung_txt(p['ziel'])} "
                              f"(~{dazu * kurs:,.0f} $, Kurs {kurs:,.2f} $) -> gesamt {gesamt:g} ETH, {grund}\n"
                              f"Konto {konto:,.0f} $ | Verlust bei Stop ca. {verlust:,.0f} $ ({verlust / konto * 100:.0f} %)")
                gemacht = True
        if p["aktion"] in ("eroeffnen", "drehen", "uebernehmen") and not TROCKEN:
            status = {"signal": signal["wechsel"], "richtung": p["ziel"], "stop": p["stop"]}
            speichere_status(status)
            gemacht = True

        # Stop pruefen/setzen
        if not TROCKEN:
            hl_pos, _ = hl.position()
        elif p["aktion"] in ("eroeffnen", "drehen"):
            hl_pos = p["ziel"] * GROESSE
        if abs(hl_pos) > 1e-9 and p["stop"] is not None:
            r = 1 if hl_pos > 0 else -1
            orders = hl.stop_orders() if not TROCKEN else []
            passt = [o for o in orders if abs(float(o.get("triggerPx", 0)) - px(p["stop"])) < 0.05
                     and abs(float(o.get("sz", 0)) - sz(hl_pos)) < 1e-6]
            if not passt:
                if not TROCKEN:
                    for o in orders:
                        hl.storno(o["oid"])
                    hl.stop(r, hl_pos, p["stop"])
                zeilen.append(f"{'Wuerde' if TROCKEN else '✅'} Notfall-Stop {px(p['stop']):,.2f} $ setzen "
                              f"({sz(hl_pos):g} ETH, reduce-only)")
                gemacht = True
            else:
                zeilen.append(f"Stop liegt bei {px(p['stop']):,.2f} $ ✔️")
        elif abs(hl_pos) > 1e-9:
            zeilen.append("⚠️ Position offen, aber kein Stop-Kurs bekannt - bitte Stop von Hand setzen.")
            gemacht = True
        if "ACHTUNG" in p["hinweis"] or ("zu (Stop" in p["hinweis"] and status.get("gemeldet") != status.get("signal")):
            gemacht = True
            if "zu (Stop" in p["hinweis"] and not TROCKEN:
                status["gemeldet"] = status.get("signal")
                speichere_status(status)
    except Exception as e:
        zeilen.append(f"❌ Fehler: {e}")
        sende("\n".join(zeilen))
        raise

    if not TROCKEN:     # taegliche Uebersicht
        try:
            pos, st = hl.position()
            ap = next((a["position"] for a in st.get("assetPositions", []) if a["position"].get("coin") == COIN), None)
            konto = float(st.get("marginSummary", {}).get("accountValue", 0)) + hl.spot_usdc()
            if ap:
                upnl = float(ap.get("unrealizedPnl") or 0)
                zeilen.append(f"Position: {'SHORT' if float(ap['szi']) < 0 else 'LONG'} {abs(float(ap['szi'])):g} ETH "
                              f"@ {float(ap['entryPx']):,.0f} $ | jetzt {hl.kurs():,.0f} $\n"
                              f"{'📈' if upnl >= 0 else '📉'} Buchergebnis {upnl:+,.2f} $ | Konto {konto:,.2f} $\n"
                              f"Liquidation {float(ap.get('liquidationPx') or 0):,.0f} $")
            else:
                zeilen.append(f"Keine offene Position | Konto {konto:,.2f} $")
            od = [o for o in hl.info.frontend_open_orders(hl.addr) if o.get("coin") == COIN]
            zeilen.append(f"Offene ETH-Orders: {len(od)}")
            for o in od:
                zeilen.append(f"• {o.get('orderType')} {'Kauf' if o.get('side') == 'B' else 'Verkauf'} "
                              f"{o.get('sz')} ETH, Trigger {float(o.get('triggerPx') or 0):,.2f} $")
        except Exception as e:
            zeilen.append(f"(Uebersicht nicht lesbar: {e})")
    text = "\n".join(zeilen)
    print(text)
    sende(text)          # jeden Abend eine Nachricht mit Stand


if __name__ == "__main__":
    sys.exit(main())
