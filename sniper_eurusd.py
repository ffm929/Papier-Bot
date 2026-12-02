#!/usr/bin/env python3
"""
Sniper-Entries EURUSD -> Telegram (seit 30.11.2026, Wunsch Noman: "jeden Tag nach gueltigen Sniper-Entries suchen").
Nur Signale, keine Order. Ungetestete Regeln von Claude (Noman wollte direkt starten, ohne Backtest).

Regeln v1
  1. Trend (Tageskerzen, Tag ab 17:00 New York, nur abgeschlossene Tage):
       Short nur wenn Schluss < EMA20 und EMA20 faellt (unter dem Wert von vor 5 Tagen), Long spiegelbildlich.
  2. Zone (15 Minuten): letztes bestaetigtes Swinghoch (Pivot 3/3) der letzten 72 h, von dem ein Impuls ausging:
       - Impuls >= max(25 Pips, 0,5 x ADR14) bis zum tiefsten Punkt danach
       - der Impuls hat das Tief der 12 Kerzen vor dem Swinghoch gebrochen (Strukturbruch)
       - seitdem kein Kurs mehr bis zum Einstieg (Zone unberuehrt)
  3. Order (Sniper = enger Stop an der Zonenkante):
       halbe Stopbreite h = max(6 Pips, 1 x ATR14 auf 15m)
       Sell Limit = Swinghoch - h, SL = Swinghoch + h, TP = Impuls-Tief + 2 Pips, nur wenn CRV >= 2
       Kurs muss beim Senden mindestens 3 Pips vom Einstieg entfernt sein.
  4. Zeiten (Noman: nicht mehr nachts traden):
       neue Signale nur 08:00-19:00 Berlin (Freitag bis 16:00), offene Limits verfallen um 21:00 Berlin,
       laufende Trades werden um 21:30 Berlin zum Kurs geschlossen (keine Position ueber Nacht).
       Keine Signale an Fed-/EZB-Tagen, an Tagen in news_sperren.csv (EURUSD) und vom 24.12. bis 1.1.
  5. Hoechstens ein offenes Signal bzw. ein Trade gleichzeitig.

Offline-Pruefung (BlackBull M5 07/2025-11/2026, 30.11.2026): erste Fassung (h = 4 Pips, CRV >= 3) 38 Trades,
3 TP / 30 SL, -11,6 R -> verworfen. Diese Fassung: 17 Trades, 4 TP / 8 SL / 5 Tagesende, +6,6 R (Ø +0,39 R).
Beste von 5 Varianten auf nur 16 Monaten -> KEIN Nachweis, Stichprobe winzig. Journal entscheidet.

Lotgroesse: RISK_EUR (Standard 5 EUR), 1 Pip bei 0,01 Lot = 0,10 USD.
Befehle:
  python sniper_eurusd.py          ein Durchlauf (GitHub Actions)
  python sniper_eurusd.py status   Stand per Telegram schicken
  python sniper_eurusd.py replay DATEI_M5.csv   Offline-Durchlauf mit BlackBull-M5-Export (Pruefung der Logik)
Nur Python-Standardbibliothek (+ tzdata).
"""
import csv
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
NY = ZoneInfo("America/New_York")
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "sniper_state.json")
JOURNAL = os.path.join(HERE, "sniper_journal.csv")
NEWS = os.path.join(HERE, "news_sperren.csv")
SYMBOL = "EURUSD=X"
PIP = 0.0001

P = {"ema": 20, "piv": 3, "look_h": 72, "imp_min": 25.0, "imp_adr": 0.5, "bos_n": 12,
     "half_min": 6.0, "half_atr": 1.0, "tp_buf": 2.0, "min_crv": 2.0, "min_dist": 3.0,
     "rund": True, "rund_zone": 6.0, "rund_sl": 10.0, "rund_tp": 2.0,
     "start_h": 8, "end_h": 19, "fri_end_h": 16, "cancel_h": 21, "close_h": 21, "close_m": 30}

FED = {"2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
       "2027-10-27", "2027-11-17", "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29",
       "2026-09-16", "2026-10-28", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10"}
EZB = {"2026-12-17", "2027-02-04", "2027-03-18", "2027-04-29", "2027-06-10", "2027-07-22", "2027-09-09",
       "2027-10-28", "2027-12-16", "2026-02-05", "2026-03-19", "2026-04-30", "2026-06-11", "2026-07-23",
       "2026-09-10", "2026-10-29", "2025-09-11", "2025-10-30", "2025-12-18"}


# ----------------------------------------------------------------- Zeit / Sperren
def bt(t):
    return datetime.fromtimestamp(t, BERLIN)


def fx_day(t):
    return (datetime.fromtimestamp(t, NY) + timedelta(hours=7)).date()


def news_days():
    out = {}
    try:
        with open(NEWS, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("paar") == "EURUSD":
                    out.setdefault(r["datum"], r.get("grund", "News"))
    except FileNotFoundError:
        pass
    return out


NEWS_DAYS = news_days()


def sperre(t):
    d = bt(t)
    k = d.strftime("%Y-%m-%d")
    if k in FED:
        return "Fed-Zinsentscheid"
    if k in EZB:
        return "EZB-Zinsentscheid"
    if (d.month == 12 and d.day >= 24) or (d.month == 1 and d.day == 1):
        return "Feiertage"
    if k in NEWS_DAYS:
        return NEWS_DAYS[k]
    if d.weekday() == 4 and d.day <= 7:
        return "NFP-Freitag"
    return ""


def signal_zeit(t):
    d = bt(t)
    if d.weekday() >= 5:
        return False
    end = P["fri_end_h"] if d.weekday() == 4 else P["end_h"]
    return P["start_h"] <= d.hour < end


def cancel_ts(t):
    d = bt(t)
    return int(d.replace(hour=P["cancel_h"], minute=0, second=0, microsecond=0).timestamp())


def close_ts(t):
    d = bt(t)
    return int(d.replace(hour=P["close_h"], minute=P["close_m"], second=0, microsecond=0).timestamp())


# ----------------------------------------------------------------- Daten
def http_get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def yahoo_bars(interval, rng):
    res, err = None, None
    for attempt in range(4):
        host = "query1" if attempt % 2 == 0 else "query2"
        url = ("https://%s.finance.yahoo.com/v8/finance/chart/%s?interval=%s&range=%s"
               % (host, urllib.parse.quote(SYMBOL), interval, rng))
        try:
            res = http_get_json(url)["chart"]["result"][0]
            break
        except Exception as e:
            err = e
            time.sleep(3 * (attempt + 1))
    if res is None:
        raise err
    q = res["indicators"]["quote"][0]
    out = []
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        if None in (o, h, l, c):
            continue
        out.append({"t": int(t), "o": o, "h": h, "l": l, "c": c})
    return out


def aggregate(bars, keyf):
    out = []
    for b in bars:
        k = keyf(b["t"])
        if out and out[-1]["k"] == k:
            x = out[-1]
            x["h"] = max(x["h"], b["h"]); x["l"] = min(x["l"], b["l"]); x["c"] = b["c"]
        else:
            out.append({"k": k, "t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]})
    return out


# ----------------------------------------------------------------- Regeln
def trend(days):
    """days: abgeschlossene Tageskerzen. -1 Short, +1 Long, 0 nichts."""
    if len(days) < P["ema"] + 6:
        return 0, None
    a = 2 / (P["ema"] + 1)
    ema = []
    e = days[0]["c"]
    for d in days:
        e = a * d["c"] + (1 - a) * e
        ema.append(e)
    c = days[-1]["c"]
    if c < ema[-1] and ema[-1] < ema[-6]:
        return -1, ema[-1]
    if c > ema[-1] and ema[-1] > ema[-6]:
        return 1, ema[-1]
    return 0, ema[-1]


def adr(days, n=14):
    x = [d["h"] - d["l"] for d in days[-n:]]
    return sum(x) / len(x) if x else None


def atr15(b, n=14):
    tr = []
    for i in range(max(1, len(b) - n), len(b)):
        tr.append(max(b[i]["h"], b[i - 1]["c"]) - min(b[i]["l"], b[i - 1]["c"]))
    return sum(tr) / len(tr) if tr else 0



def rund_anpassen(d, entry, sl, tp):
    """Runde Zahlen (Test 02.12.2026, 10 Paare M15: an xx00/xx50 bricht der Kurs oefter durch, Stops liegen knapp dahinter).
    Stop, der hoechstens 6 Pips an einer runden Zahl liegt -> 10 Pips hinter die runde Zahl.
    Ziel, das nur knapp (<= 6 Pips) jenseits einer runden Zahl liegt -> 2 Pips davor."""
    if not P["rund"]:
        return sl, tp
    g = 50 * PIP
    r = round(sl / g) * g
    if abs(sl - r) <= P["rund_zone"] * PIP:
        sl = r + P["rund_sl"] * PIP if d == -1 else r - P["rund_sl"] * PIP
    r = round(tp / g) * g
    if d == -1 and tp < r and r - tp <= P["rund_zone"] * PIP:
        tp = r + P["rund_tp"] * PIP
    elif d == 1 and tp > r and tp - r <= P["rund_zone"] * PIP:
        tp = r - P["rund_tp"] * PIP
    return sl, tp

def setup(b15, days):
    """Sucht den Sniper-Einstieg auf den 15m-Kerzen b15 (letzte = zuletzt abgeschlossene). None oder dict."""
    d, ema = trend(days)
    if d == 0 or len(b15) < 60:
        return None
    a = adr(days)
    n = P["piv"]
    now_t = b15[-1]["t"]
    imp_min = max(P["imp_min"] * PIP, P["imp_adr"] * a)
    half = max(P["half_min"] * PIP, P["half_atr"] * atr15(b15))
    last = len(b15) - 1
    price = b15[-1]["c"]
    # von hinten: juengster bestaetigter Pivot zuerst
    for p in range(last - n, max(n + P["bos_n"], 0), -1):
        if now_t - b15[p]["t"] > P["look_h"] * 3600:
            break
        win = b15[p - n:p + n + 1]
        if d == -1:
            hp = b15[p]["h"]
            if hp != max(x["h"] for x in win) or sum(1 for x in win if x["h"] == hp) > 1:
                continue
            after = b15[p + 1:]
            low = min(x["l"] for x in after)
            if hp - low < imp_min:
                continue
            if low >= min(x["l"] for x in b15[p - P["bos_n"]:p]):
                continue
            entry, sl = hp - half, hp + half
            if max(x["h"] for x in after) >= entry:
                continue          # Zone schon beruehrt
            tp = low + P["tp_buf"] * PIP
            if entry - price < P["min_dist"] * PIP:
                continue
        else:
            lp = b15[p]["l"]
            if lp != min(x["l"] for x in win) or sum(1 for x in win if x["l"] == lp) > 1:
                continue
            after = b15[p + 1:]
            high = max(x["h"] for x in after)
            if high - lp < imp_min:
                continue
            if high <= max(x["h"] for x in b15[p - P["bos_n"]:p]):
                continue
            entry, sl = lp + half, lp - half
            if min(x["l"] for x in after) <= entry:
                continue
            tp = high - P["tp_buf"] * PIP
            if price - entry < P["min_dist"] * PIP:
                continue
        sl_roh, tp_roh = sl, tp
        sl, tp = rund_anpassen(d, entry, sl, tp)
        if (tp - entry) * d <= 0:
            continue
        crv = abs(tp - entry) / abs(entry - sl)
        if crv < P["min_crv"]:
            continue
        return {"id": "%s_%d_%s" % ("S" if d == -1 else "L", b15[p]["t"], bt(now_t).strftime("%Y%m%d")),
                "dir": d, "entry": round(entry, 5), "sl": round(sl, 5), "tp": round(tp, 5),
                "crv": round(crv, 1), "stop_pips": round(abs(entry - sl) / PIP, 1),
                "sl_roh": round(sl_roh, 5), "tp_roh": round(tp_roh, 5),
                "zone_t": b15[p]["t"], "created": now_t, "cancel": cancel_ts(now_t), "close": close_ts(now_t),
                "status": "offen", "last_t": now_t, "ema": round(ema, 5), "adr_pips": round(a / PIP)}
    return None


def lots(s, price, risk):
    per001 = 0.10 / price               # EUR je Pip bei 0,01 Lot
    return max(0.01, math.floor(risk / (s["stop_pips"] * per001)) / 100)


# ----------------------------------------------------------------- Ablauf
def step(st, b15, days, risk, final_t=None):
    """Ein Durchlauf. Gibt Liste von (art, setup) zurueck."""
    ev = []
    now_t = b15[-1]["t"] + 900     # Ende der letzten abgeschlossenen Kerze
    for s in st["setups"].values():
        if s["status"] not in ("offen", "aktiv"):
            continue
        for b in b15:
            if b["t"] <= s["last_t"]:
                continue
            bend = b["t"] + 900
            if s["status"] == "offen":
                if b["t"] >= s["cancel"]:
                    s["status"] = "verfallen"; ev.append(("verfallen", s)); break
                hit = b["h"] >= s["entry"] if s["dir"] == -1 else b["l"] <= s["entry"]
                if hit:
                    s["status"] = "aktiv"; s["fill_t"] = b["t"]; ev.append(("ausgeloest", s))
            if s["status"] == "aktiv":
                if b["t"] >= s["close"]:
                    s["status"] = "zu"; s["exit"] = b["o"]; s["grund"] = "Tagesende 21:30"; s["exit_t"] = b["t"]
                else:
                    sl_hit = b["h"] >= s["sl"] if s["dir"] == -1 else b["l"] <= s["sl"]
                    tp_hit = b["l"] <= s["tp"] if s["dir"] == -1 else b["h"] >= s["tp"]
                    if sl_hit:
                        s["status"] = "zu"; s["exit"] = s["sl"]; s["grund"] = "SL"; s["exit_t"] = b["t"]
                    elif tp_hit:
                        s["status"] = "zu"; s["exit"] = s["tp"]; s["grund"] = "TP"; s["exit_t"] = b["t"]
                if s["status"] == "zu":
                    s["R"] = round((s["exit"] - s["entry"]) * s["dir"] / abs(s["entry"] - s["sl"]), 2)
                    ev.append(("geschlossen", s)); break
            s["last_t"] = b["t"]
    busy = any(s["status"] in ("offen", "aktiv") for s in st["setups"].values())
    if not busy and signal_zeit(now_t) and not sperre(now_t):
        s = setup(b15, days)
        if s and s["id"] not in st["setups"] and not any(x.get("zone_t") == s["zone_t"] and x["dir"] == s["dir"]
                                                       and x["status"] == "zu" for x in st["setups"].values()):
            s["lots"] = lots(s, b15[-1]["c"], risk)
            st["setups"][s["id"]] = s
            ev.append(("neu", s))
    return ev


def text(art, s, risk):
    r = "SHORT" if s["dir"] == -1 else "LONG"
    o = "Sell Limit" if s["dir"] == -1 else "Buy Limit"
    if art == "neu":
        return ("🎯 EURUSD Sniper %s\n%s %.5f\nSL %.5f (%.1f Pips)\nTP %.5f\nCRV %.1f\nLot %.2f (≈ %.0f € Risiko)\n"
                "Gültig bis heute 21:00 – danach Order löschen. Trade spätestens 21:30 schließen.\n"
                "Trend: Daily unter/über EMA20 (%.5f), ADR %d Pips. Ungetestete Regeln – Spaßkonto."
                % (r, o, s["entry"], s["sl"], s["stop_pips"], s["tp"], s["crv"], s["lots"], risk, s["ema"], s["adr_pips"]))
    if art == "ausgeloest":
        return "✅ EURUSD Sniper %s ausgelöst bei %.5f (%s). SL %.5f, TP %.5f." % (r, s["entry"], bt(s["fill_t"]).strftime("%H:%M"), s["sl"], s["tp"])
    if art == "verfallen":
        return "⌛ EURUSD Sniper %s %.5f nicht ausgelöst – Order jetzt löschen (21:00)." % (r, s["entry"])
    if art == "geschlossen":
        return "%s EURUSD Sniper %s zu: %s bei %.5f → %+.2f R" % ("🟢" if s["R"] > 0 else "🔴", r, s["grund"], s["exit"], s["R"])
    return art


def journal(s):
    neu = not os.path.exists(JOURNAL)
    with open(JOURNAL, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if neu:
            w.writerow(["datum", "richtung", "entry", "sl", "tp", "lots", "ausgeloest", "exit", "grund", "R"])
        w.writerow([bt(s["created"]).strftime("%Y-%m-%d %H:%M"), "Short" if s["dir"] == -1 else "Long", s["entry"], s["sl"],
                    s["tp"], s.get("lots", ""), bt(s["fill_t"]).strftime("%H:%M") if s.get("fill_t") else "",
                    s.get("exit", ""), s.get("grund", "verfallen"), s.get("R", "")])


def telegram(msg):
    print(msg + "\n")
    tok = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not chat:
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": msg}).encode()
    try:
        urllib.request.urlopen(urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % tok, data=data), timeout=20)
    except Exception as e:
        print("Telegram-Fehler:", e)


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"setups": {}}


def save_state(st):
    # nur die letzten 30 Eintraege behalten
    items = sorted(st["setups"].items(), key=lambda kv: kv[1]["created"])[-30:]
    st["setups"] = dict(items)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def live(force_status=False):
    risk = float(os.environ.get("RISK_EUR", "5"))
    b15 = yahoo_bars("15m", "10d")
    b1h = yahoo_bars("60m", "90d")
    now = time.time()
    b15 = [b for b in b15 if b["t"] + 900 <= now]          # nur abgeschlossene Kerzen
    days = aggregate(b1h, fx_day)
    days = [d for d in days if d["k"] < fx_day(now)]          # nur abgeschlossene Tage
    days = [d for d in days if d["k"].weekday() < 5]
    st = load_state()
    ev = step(st, b15, days, risk)
    for art, s in ev:
        print("Telegram:", art, s.get("id"))
        telegram(text(art, s, risk))
        if art in ("geschlossen", "verfallen"):
            journal(s)
    if force_status:
        d, ema = trend(days)
        offen = [s for s in st["setups"].values() if s["status"] in ("offen", "aktiv")]
        sp = sperre(now)
        msg = ("EURUSD Sniper – Status %s\nKurs %.5f | Trend: %s (EMA20 %.5f)\n%s\n%s"
               % (bt(now).strftime("%d.%m. %H:%M"), b15[-1]["c"], {-1: "nur Short", 1: "nur Long", 0: "kein klarer Trend"}[d],
                  ema or 0, ("Heute gesperrt: " + sp) if sp else "Keine Sperre heute",
                  "\n".join(text("neu", s, risk).split("\n")[0] + " %.5f (%s)" % (s["entry"], s["status"]) for s in offen) or "Kein offenes Signal."))
        telegram(msg)
    save_state(st)


# ----------------------------------------------------------------- Offline-Durchlauf
def replay(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        r = csv.reader(f, delimiter="\t")
        next(r)
        for x in r:
            dt = datetime.strptime(x[0] + " " + x[1], "%Y.%m.%d %H:%M:%S")
            t_ny = (dt - timedelta(hours=7)).replace(tzinfo=NY)
            rows.append({"t": int(t_ny.timestamp()), "o": float(x[2]), "h": float(x[3]), "l": float(x[4]), "c": float(x[5])})
    b15 = aggregate(rows, lambda t: t // 900)
    for b in b15:
        b["t"] = b["k"] * 900
    b1h = aggregate(rows, lambda t: t // 3600)
    days_all = [d for d in aggregate(b1h, fx_day) if d["k"].weekday() < 5]
    st = {"setups": {}}
    out = []
    j = 0
    for i in range(200, len(b15)):
        t = b15[i]["t"]
        k = fx_day(t)
        while j < len(days_all) and days_all[j]["k"] < k:
            j += 1
        days = days_all[:j]
        win = b15[max(0, i - 400):i + 1]
        for art, s in step(st, win, days, 5.0):
            if art in ("geschlossen", "verfallen"):
                out.append(s)
    zu = [s for s in out if s["status"] == "zu"]
    R = [s["R"] for s in zu]
    print("Signale:", len(out), "| ausgelöst:", len(zu), "| verfallen:", len(out) - len(zu))
    if R:
        print("Treffer TP: %d, SL: %d, Tagesende: %d | Summe %.1f R | Ø %.2f R" % (
            sum(1 for s in zu if s["grund"] == "TP"), sum(1 for s in zu if s["grund"] == "SL"),
            sum(1 for s in zu if s["grund"].startswith("Tag")), sum(R), sum(R) / len(R)))
    for s in out[-8:]:
        print(bt(s["created"]).strftime("%d.%m.%y %H:%M"), "S" if s["dir"] == -1 else "L", s["entry"], s["sl"], s["tp"], s["crv"], s["status"], s.get("grund", ""), s.get("R", ""))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "replay":
        replay(a[1])
    else:
        live(force_status=bool(a and a[0] == "status") or os.environ.get("IMMER") == "1")
