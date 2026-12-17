#!/usr/bin/env python3
"""
Status-Bot fuer den Live-Agenten auf dem Hetzner-VPS (seit 17.12.2026, Wunsch Noman:
"/status" in Telegram schreiben und sehen, wie der Trade gerade laeuft).

Laeuft als eigener Dienst (status-bot.service) NEBEN dem Live-Agenten und aendert nichts am Handel:
  - liest nur die Telegram-Nachrichten an den Bot (getUpdates) und antwortet
  - fragt bei Hyperliquid nur oeffentliche Daten zur Wallet-Adresse ab (kein privater Schluessel noetig)
  - antwortet nur im eigenen Chat (TELEGRAM_CHAT_ID), alle anderen werden ignoriert

Befehle: /status  /trades  /hilfe
Einstellungen kommen aus der .env des Live-Agenten (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
HL_ACCOUNT_ADDRESS, HL_TESTNET). Nur Standardbibliothek.
Test ohne Telegram:  python3 status_bot.py test
"""
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

HIER = os.path.dirname(os.path.abspath(__file__))
ENV = os.environ.get("STATUS_ENV", os.path.join(HIER, ".env"))
OFFSET_DATEI = os.path.join(HIER, "data", "status_bot_offset.json")
BERLIN = ZoneInfo("Europe/Berlin")


def lade_env(pfad):
    werte = {}
    try:
        with open(pfad, encoding="utf-8") as f:
            for zeile in f:
                zeile = zeile.strip()
                if not zeile or zeile.startswith("#") or "=" not in zeile:
                    continue
                k, v = zeile.split("=", 1)
                v = v.split(" #", 1)[0].strip().strip('"').strip("'")
                werte[k.strip()] = v
    except FileNotFoundError:
        pass
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "HL_ACCOUNT_ADDRESS", "HL_TESTNET"):
        if os.environ.get(k):
            werte[k] = os.environ[k]
    return werte


CFG = lade_env(ENV)
TOKEN = CFG.get("TELEGRAM_BOT_TOKEN", "")
CHAT = str(CFG.get("TELEGRAM_CHAT_ID", "")).strip()
ADRESSE = CFG.get("HL_ACCOUNT_ADDRESS", "").strip()
TESTNET = CFG.get("HL_TESTNET", "").strip().lower() in ("1", "true", "yes", "ja")
HL = "https://api.hyperliquid-testnet.xyz/info" if TESTNET else "https://api.hyperliquid.xyz/info"


# ------------------------------------------------------------------ Helfer
def post(url, daten, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(daten).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def hl(body):
    return post(HL, body)


def tg(methode, daten, timeout=40):
    return post("https://api.telegram.org/bot%s/%s" % (TOKEN, methode), daten, timeout)


def zahl(x, nk=0, vz=False):
    """Deutsche Schreibweise: 43737 -> '43.737', 2.5 -> '2,50'."""
    s = format(float(x), ("+" if vz else "") + ",." + str(nk) + "f")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def preis(x):
    x = float(x)
    return zahl(x, 0 if x >= 1000 else (2 if x >= 1 else 5)) + " $"


def menge(x):
    return ("%.6f" % abs(float(x))).rstrip("0").rstrip(".").replace(".", ",")


def jetzt_text():
    return datetime.now(BERLIN).strftime("%d.%m. %H:%M")


# ------------------------------------------------------------------ Status
def status_text():
    if not ADRESSE:
        return "⚠️ In der .env fehlt HL_ACCOUNT_ADDRESS – ich weiss nicht, welche Wallet ich anzeigen soll."
    ch = hl({"type": "clearinghouseState", "user": ADRESSE})
    orders = hl({"type": "frontendOpenOrders", "user": ADRESSE})
    mids = hl({"type": "allMids"})
    try:
        spot = hl({"type": "spotClearinghouseState", "user": ADRESSE})
        usdc_spot = sum(float(b["total"]) for b in spot.get("balances", []) if b.get("coin") == "USDC")
    except Exception:
        usdc_spot = 0.0

    z = ["📊 Status %s%s" % (jetzt_text(), " (Testnet)" if TESTNET else "")]
    positionen = [p["position"] for p in ch.get("assetPositions", []) if float(p["position"].get("szi") or 0) != 0]
    if not positionen:
        z.append("Keine offene Position.")
    for p in positionen:
        coin, szi = p["coin"], float(p["szi"])
        long_ = szi > 0
        ein = float(p["entryPx"])
        kurs = float(mids.get(coin, ein))
        pnl = float(p.get("unrealizedPnl") or 0)
        marge = float(p.get("marginUsed") or 0)
        hebel = (p.get("leverage") or {}).get("value")
        z.append("")
        z.append("%s %s %s %s @ %s" % ("🟢" if long_ else "🔴", coin, "LONG" if long_ else "SHORT", menge(szi), preis(ein)))
        z.append("Jetzt %s | %s %s $ (%s %% auf die Margin)" % (
            preis(kurs), "📈" if pnl >= 0 else "📉", zahl(pnl, 2, vz=True), zahl(pnl / marge * 100 if marge else 0, 1, vz=True)))
        stops, ziele = [], []
        for o in orders:
            if o.get("coin") != coin or not o.get("isTrigger"):
                continue
            tp = float(o.get("triggerPx") or 0)
            typ = (o.get("orderType") or "").lower()
            if "take profit" in typ:
                ziele.append(tp)
            elif "stop" in typ:
                stops.append(tp)
            else:                                   # unbekannter Typ: nach Lage zum Einstieg einordnen
                (ziele if (tp > ein) == long_ else stops).append(tp)
        if stops:
            s = stops[0]
            abstand = (kurs - s) / kurs * 100 if long_ else (s - kurs) / kurs * 100
            risiko = abs(s - ein) * abs(szi)
            z.append("Stop %s (noch %s %% entfernt, Verlust bei Stop ca. %s $)" % (preis(s), zahl(abstand, 2), zahl(risiko, 2)))
        else:
            z.append("⚠️ Kein Stop bei Hyperliquid hinterlegt")
        if ziele:
            g = ziele[0]
            z.append("Ziel %s (noch %s %% entfernt)" % (preis(g), zahl(abs(g - kurs) / kurs * 100, 2)))
        liq = p.get("liquidationPx")
        z.append("Liquidation %s | Hebel %sx | Margin %s $" % (preis(liq) if liq else "–", hebel or "?", zahl(marge, 2)))

    ms = ch.get("marginSummary", {})
    konto = float(ms.get("accountValue") or 0)
    frei = float(ch.get("withdrawable") or 0)
    z.append("")
    if usdc_spot > 0.005:                         # Hyperliquid-Einheitskonto: Geld liegt als Spot-USDC und deckt die Perps
        z.append("💰 Guthaben %s $ USDC | in Perps gebunden/bewertet %s $ | frei %s $" % (zahl(usdc_spot, 2), zahl(konto, 2), zahl(frei, 2)))
    else:
        z.append("💰 Konto %s $ | frei %s $" % (zahl(konto, 2), zahl(frei, 2)))
    # Ergebnis heute (geschlossene Trades seit 00:00 deutscher Zeit)
    start = datetime.now(BERLIN).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        fills = hl({"type": "userFillsByTime", "user": ADRESSE, "startTime": int(start.timestamp() * 1000)})
        zu = [f for f in fills if float(f.get("closedPnl") or 0) != 0]
        netto = sum(float(f.get("closedPnl") or 0) - float(f.get("fee") or 0) for f in fills)
        z.append("Heute: %d Ausfuehrungen, %d davon geschlossen, Ergebnis nach Gebuehren %s $" % (len(fills), len(zu), zahl(netto, 2, vz=True)))
    except Exception as e:
        z.append("(Trades von heute nicht lesbar: %s)" % type(e).__name__)
    return "\n".join(z)


def trades_text(n=8):
    if not ADRESSE:
        return "⚠️ In der .env fehlt HL_ACCOUNT_ADDRESS."
    seit = int((time.time() - 14 * 86400) * 1000)
    fills = hl({"type": "userFillsByTime", "user": ADRESSE, "startTime": seit})
    fills = sorted(fills, key=lambda f: f["time"])[-n:]
    if not fills:
        return "Keine Ausfuehrungen in den letzten 14 Tagen."
    z = ["🧾 Letzte %d Ausfuehrungen (14 Tage)" % len(fills)]
    for f in fills:
        t = datetime.fromtimestamp(f["time"] / 1000, BERLIN).strftime("%d.%m. %H:%M")
        pnl = float(f.get("closedPnl") or 0)
        art = {"Open Long": "Long eröffnet", "Open Short": "Short eröffnet", "Close Long": "Long geschlossen",
               "Close Short": "Short geschlossen"}.get(f.get("dir"), f.get("dir") or ("Kauf" if f.get("side") == "B" else "Verkauf"))
        z.append("%s %s %s %s @ %s%s" % (t, art, f["coin"],
                                         menge(f["sz"]), preis(f["px"]), (" | %s $" % zahl(pnl, 2, vz=True)) if pnl else ""))
    return "\n".join(z)


HILFE = ("🤖 Befehle:\n"
         "/status – offene Position, Gewinn/Verlust, Stop, Ziel, Konto\n"
         "/trades – die letzten Ausfuehrungen\n"
         "/hilfe – diese Liste")


def antwort(text):
    befehl = (text or "").strip().split()[0].lower().split("@")[0] if (text or "").strip() else ""
    try:
        if befehl in ("/status", "status", "/s"):
            return status_text()
        if befehl in ("/trades", "trades"):
            return trades_text()
        if befehl in ("/hilfe", "/help", "/start", "hilfe"):
            return HILFE
    except Exception as e:
        return "❌ Abfrage fehlgeschlagen (%s: %s). Versuch es gleich nochmal." % (type(e).__name__, str(e)[:120])
    return None                                   # andere Nachrichten: keine Antwort


# ------------------------------------------------------------------ Schleife
def lade_offset():
    try:
        with open(OFFSET_DATEI) as f:
            return int(json.load(f)["offset"])
    except Exception:
        return 0


def speichere_offset(o):
    os.makedirs(os.path.dirname(OFFSET_DATEI), exist_ok=True)
    with open(OFFSET_DATEI, "w") as f:
        json.dump({"offset": o}, f)


def schleife():
    if not TOKEN or not CHAT:
        sys.exit("TELEGRAM_BOT_TOKEN oder TELEGRAM_CHAT_ID fehlt in %s" % ENV)
    offset = lade_offset()
    print("Status-Bot laeuft (%s, Wallet %s...%s)" % ("Testnet" if TESTNET else "Mainnet", ADRESSE[:6], ADRESSE[-4:]), flush=True)
    while True:
        try:
            r = tg("getUpdates", {"offset": offset, "timeout": 30, "allowed_updates": ["message"]}, timeout=45)
            for u in r.get("result", []):
                offset = u["update_id"] + 1
                speichere_offset(offset)
                m = u.get("message") or {}
                if str((m.get("chat") or {}).get("id")) != CHAT:
                    continue                      # fremde Chats ignorieren
                if time.time() - float(m.get("date") or 0) > 300:
                    continue                      # alte Nachrichten (vor dem Start) nicht beantworten
                text = antwort(m.get("text"))
                if text:
                    tg("sendMessage", {"chat_id": CHAT, "text": text, "disable_web_page_preview": True}, timeout=20)
                    print("%s beantwortet: %s" % (jetzt_text(), (m.get("text") or "")[:20]), flush=True)
        except Exception as e:
            print("Fehler: %s: %s" % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(10)


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1] == "test":
        print(status_text())
        print()
        print(trades_text())
    else:
        schleife()
