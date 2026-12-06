#!/usr/bin/env python3
"""
Markt-Bot BTC -> Telegram (seit 06.12.2026, Wunsch Noman: ein Bot, der alle Infos zusammenfasst und nur meldet,
wenn KAUFEN oder VERKAUFEN gilt). Laeuft alle 5 Minuten ueber takt.py, schreibt nur bei neuem Signal und
wenn der Papier-Trade Ziel oder Stop erreicht. Keine Order, nur Nachrichten.

Bausteine (je Punkte, Summe = Score):
  T  Trend          Tagesschluss vs. vor 84 Tagen (+-1) und 4H-EMA20 vs. EMA50 (+-1)
  F  Funding/OI     Hyperliquid: Funding stark negativ = Short-Squeeze-Futter (+1), stark positiv (-1);
                    OI steigt + Kurs faellt = neue Shorts (-1), OI steigt + Kurs steigt = neue Longs (+1)
  O  Orderbuch      Wand-Ungleichgewicht +-2 % um den Kurs (Hyperliquid + OKX): Kaeufer > 60 % (+1), < 40 % (-1)
  L  Liquidationen  OKX, letzte Stunde: Shorts liquidiert >> Longs (+1, Squeeze laeuft), umgekehrt (-1)
  S  Stimmung       Fear & Greed <= 15 (+1, extreme Angst), >= 80 (-1, extreme Gier)
  I  Institutionen  News der letzten 12 h (CoinDesk, Cointelegraph, Decrypt): Verkauf/Abfluss bei
                    BlackRock/ETF/Strategy/Saylor/Regierungen/Minern (-), Kauf/Zufluss (+), max. +-2;
                    dazu Druck-Faktor: Kurs > 25 % unter Strategys Einstand (75.424 $) und Verkaufs-News = -1 extra
  M  Makro          Fed-Zinserhoehung/heisse Inflation (-), Zinssenkung (+) aus den News, max. +-1
Signal: Score >= +4 KAUFEN, <= -4 VERKAUFEN (mindestens 2 Bausteine in Signalrichtung), sonst nichts.
Sperre: Fed-Tag ab 18 Uhr bis Folgetag 02 Uhr Berlin -> kein neues Signal.
Papier-Trade: Einstieg Kurs, Stop 1,5 x ATR(14, 1h) jenseits, Ziel 2R; ein Trade gleichzeitig; neues Signal
erst nach Ende des alten. Journal markt_journal.csv, jede Messung in markt_log.csv (fuer die Auswertung).

UNGETESTET: Die Einzelbausteine hatten in frueheren Tests allein keinen Vorteil (Liquiditaet, Funding, Fear&Greed).
Das Papier-Journal entscheidet. Kursquelle Hyperliquid BTC-Perp.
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
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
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
SCHWELLE = 4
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


def kerzen(interval, tage):
    end = int(time.time() * 1000)
    k = hl({"type": "candleSnapshot", "req": {"coin": "BTC", "interval": interval, "startTime": end - tage * 86400000, "endTime": end}})
    return [{"t": int(x["t"]) // 1000, "o": float(x["o"]), "h": float(x["h"]), "l": float(x["l"]), "c": float(x["c"])} for x in k]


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
    oi = float(c["openInterest"])
    p, info = 0, ["Funding %.4f %%/h" % (funding * 100)]
    if funding < -0.00002:
        p += 1; info.append("Shorts zahlen")
    elif funding > 0.00004:
        p -= 1; info.append("Longs zahlen viel")
    hist = [h for h in st.get("oi_hist", []) if h[0] > time.time() - 7200]
    alt = [h for h in hist if h[0] <= time.time() - 3300]
    if alt:
        t0, oi0, k0 = alt[-1]
        doi, dk = (oi - oi0) / oi0, (kurs - k0) / k0
        if doi > 0.01 and dk < -0.003:
            p -= 1; info.append("neue Shorts (OI +%.1f %%)" % (doi * 100))
        elif doi > 0.01 and dk > 0.003:
            p += 1; info.append("neue Longs (OI +%.1f %%)" % (doi * 100))
        elif doi < -0.01:
            info.append("Positionen schliessen (OI %.1f %%)" % (doi * 100))
    hist.append([time.time(), oi, kurs])
    st["oi_hist"] = hist[-40:]
    return max(-2, min(2, p)), ", ".join(info)


def baustein_orderbuch(kurs):
    bid = ask = 0.0
    quellen = []
    try:
        b = hl({"type": "l2Book", "coin": "BTC", "nSigFigs": 3})
        for lv in b["levels"][0]:
            px, sz = float(lv["px"]), float(lv["sz"])
            if px >= kurs * 0.98:
                bid += px * sz
        for lv in b["levels"][1]:
            px, sz = float(lv["px"]), float(lv["sz"])
            if px <= kurs * 1.02:
                ask += px * sz
        quellen.append("HL")
    except Exception as e:
        print("Orderbuch HL:", e)
    try:
        j = json.loads(get("https://www.okx.com/api/v5/market/books?instId=BTC-USDT-SWAP&sz=400"))
        d = j["data"][0]
        for px, sz, *_ in d["bids"]:
            px = float(px)
            if px >= kurs * 0.98:
                bid += px * float(sz) * 0.01   # 1 Kontrakt = 0,01 BTC
        for px, sz, *_ in d["asks"]:
            px = float(px)
            if px <= kurs * 1.02:
                ask += px * float(sz) * 0.01
        quellen.append("OKX")
    except Exception as e:
        print("Orderbuch OKX:", e)
    if bid + ask <= 0:
        return 0, "Orderbuch nicht verfuegbar"
    anteil = bid / (bid + ask)
    p = 1 if anteil > 0.6 else -1 if anteil < 0.4 else 0
    return p, "Kaeufer %.0f %% / Verkaeufer %.0f %% (%s, +-2 %%)" % (anteil * 100, (1 - anteil) * 100, "+".join(quellen))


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


def gesperrt(now):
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
        if stop_hit or ziel_hit:
            ex = tr["sl"] if stop_hit else tr["tp"]
            r = (ex - tr["en"]) * d / abs(tr["en"] - tr["sl"])
            grund = "Stop" if stop_hit else "Ziel"
            telegram("BTC Markt-Bot – %s erreicht (%s)\n%s %.0f → %.0f: %+.2f R\nPapier-Trade beendet." % (
                grund, zeit(now), "KAUF" if d == 1 else "VERKAUF", tr["en"], ex, r))
            anhaengen(JOURNAL, ["einstieg", "richtung", "score", "kurs_ein", "sl", "tp", "ausstieg", "kurs_aus", "grund", "r"],
                      [zeit(tr["t"]), "KAUF" if d == 1 else "VERKAUF", tr["score"], round(tr["en"]), round(tr["sl"]), round(tr["tp"]),
                       zeit(now), round(ex), grund, round(r, 2)])
            st["trade"] = None
            tr = None
    # Bausteine
    teile = {}
    teile["Trend"] = baustein_trend(d1, h4)
    try:
        teile["Funding/OI"] = baustein_funding(st, kurs)
    except Exception as e:
        teile["Funding/OI"] = (0, "nicht verfuegbar")
    teile["Orderbuch"] = baustein_orderbuch(kurs)
    teile["Liquidationen"] = baustein_liquidationen()
    teile["Stimmung"] = baustein_stimmung()
    items = news()
    pi, ii, beispiele = baustein_institutionen(items, kurs)
    teile["Institutionen"] = (pi, ii)
    teile["Makro"] = baustein_makro(items)
    score = sum(v[0] for v in teile.values())
    pro = sum(1 for v in teile.values() if v[0] > 0)
    contra = sum(1 for v in teile.values() if v[0] < 0)
    sperre = gesperrt(now)
    sig = 0
    if score >= SCHWELLE and pro >= 2:
        sig = 1
    elif score <= -SCHWELLE and contra >= 2:
        sig = -1
    if datetime.utcfromtimestamp(now).minute < 5 or sig:   # Messung stuendlich protokollieren (und bei Signal)
      anhaengen(LOG, ["zeit_utc", "kurs", "score"] + list(teile.keys()),
              [datetime.utcfromtimestamp(now).strftime("%Y-%m-%d %H:%M"), round(kurs), score] + [v[0] for v in teile.values()])
    zeilen = "\n".join("%s %+d · %s" % (k, v[0], v[1]) for k, v in teile.items())
    if sig and not tr and not sperre:
        a = atr(h1)
        sl = kurs - sig * 1.5 * a
        tp = kurs + sig * 3.0 * a
        st["trade"] = {"t": now, "dir": sig, "en": kurs, "sl": sl, "tp": tp, "score": score}
        msg = ("BTC Markt-Bot – %s (%s)\nKurs ~%.0f | Stop %.0f | Ziel %.0f (CRV 2)\nScore %+d (%d dafür, %d dagegen)\n\n%s" % (
            "KAUFEN" if sig == 1 else "VERKAUFEN", zeit(now), kurs, sl, tp, score, pro if sig == 1 else contra,
            contra if sig == 1 else pro, zeilen))
        if beispiele:
            msg += "\n\nInstitutionen-News:\n" + "\n".join(beispiele)
        msg += "\n\nPapier-Signal, ungetestet – nur mit festem Stop handeln."
        telegram(msg)
    else:
        print("Kein neues Signal. Score %+d%s%s" % (score, " | Sperre: " + sperre if sperre else "", " | Trade offen" if tr else ""))
        print(zeilen)
    if status:
        telegram("BTC Markt-Bot – Status %s\nKurs %.0f | Score %+d (Signal ab +-%d)%s\n%s\n\n%s" % (
            zeit(now), kurs, score, SCHWELLE, "\nSperre: " + sperre if sperre else "",
            ("Papier-Trade offen: %s %.0f, Stop %.0f, Ziel %.0f" % ("KAUF" if tr["dir"] == 1 else "VERKAUF", tr["en"], tr["sl"], tr["tp"])) if tr else "Kein Papier-Trade offen.",
            zeilen))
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
