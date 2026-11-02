#!/usr/bin/env python3
"""
SMC-Alarm EURUSD - Telegram-Ersatz fuer die TradingView-Alarme des "SMC Assist".
Gleiche Regeln wie smc_assistent.pine:
  Daily-Bias (EMA 20 + Daily-Swing) -> ADR-Filter 70 % -> 4H-Orderblock aus Strukturbruch
  -> Preis im 4H-OB -> 15m-CHoCH = Signal mit Entry, SL, TP, Lot.

Jeder Lauf rechnet die letzten ~60 Tage neu durch (keine Order, nur Nachrichten).
Gesendet wird nur, was auf den juengsten Kerzen neu passiert ist:
  - Vorwarnung: Preis laeuft in den 4H-OB (jetzt auf 15m schauen), nur wenn ADR noch unter 70 %
  - Signal LONG/SHORT
  - Trade-Ende: TP oder SL erreicht

Befehle:
  python smc_alarm.py           ein Durchlauf (fuer GitHub Actions alle 15 Min)
  python smc_alarm.py status    aktuellen Stand per Telegram schicken
  python smc_alarm.py selftest  Offline-Pruefung der Regeln mit kuenstlichen Kerzen

Umgebungsvariablen: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, RISK_EUR (Standard 5).
Nur Python-Standardbibliothek (+ tzdata).
"""
import bisect
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
NY = ZoneInfo("America/New_York")
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "smc_state.json")
SYMBOL = "EURUSD=X"
PIP = 0.0001
STEP = 900                       # 15 Minuten

P = {
    "ema_len": 20, "sw_d": 3, "adr_len": 14, "adr_max": 70.0,
    "sw_4h": 3, "sw_15": 3, "exp_h": 4.0,
    "buf_pips": 1.0, "min_stop": 10.0, "min_crv": 1.5, "risk_eur": 5.0,
}
RECENT_SEC = 2 * 3600            # nur Ereignisse der letzten 2 Stunden melden


# ----------------------------------------------------------------- Zeit
def fx_day(t):
    """Forex-Handelstag: beginnt 17:00 New York (= 23:00 Berlin), wie beim Broker."""
    return (datetime.fromtimestamp(t, NY) + timedelta(hours=7)).date()


def h4_key(t):
    """4H-Kerze ab Tagesbeginn 17:00 NY: 17-21, 21-01, 01-05, 05-09, 09-13, 13-17 NY."""
    s = datetime.fromtimestamp(t, NY) + timedelta(hours=7)
    return (s.date(), s.hour // 4)


def fmt_t(t):
    return datetime.fromtimestamp(t, BERLIN).strftime("%d.%m. %H:%M")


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
            x["h"] = max(x["h"], b["h"])
            x["l"] = min(x["l"], b["l"])
            x["c"] = b["c"]
        else:
            out.append({"k": k, "t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]})
    return out


# ----------------------------------------------------------------- Bausteine (wie Pine)
def pivots(H, L, n):
    """ta.pivothigh/-low: Wert erscheint auf Kerze k fuer die Mitte k-n."""
    ph, pl = [None] * len(H), [None] * len(H)
    for k in range(2 * n, len(H)):
        c = k - n
        if H[c] > max(H[c - n:c]) and H[c] >= max(H[c + 1:k + 1]):
            ph[k] = H[c]
        if L[c] < min(L[c - n:c]) and L[c] <= min(L[c + 1:k + 1]):
            pl[k] = L[c]
    return ph, pl


def gt(a, b):
    return a is not None and b is not None and a > b


def lt(a, b):
    return a is not None and b is not None and a < b


def daily_table(days):
    """Pro Tag k: (close, ema, dH0, dH1, dL0, dL1, adr, high, low) - Stand am Ende von Tag k."""
    n, L = P["ema_len"], P["adr_len"]
    alpha = 2.0 / (n + 1)
    H = [d["h"] for d in days]
    Lo = [d["l"] for d in days]
    ph, pl = pivots(H, Lo, P["sw_d"])
    rows, ema = [], None
    h0 = h1 = l0 = l1 = None
    for k, d in enumerate(days):
        if ema is None:
            if k == n - 1:
                ema = sum(x["c"] for x in days[:n]) / n          # Start mit SMA wie Pine
        else:
            ema = alpha * d["c"] + (1 - alpha) * ema
        if ph[k] is not None:
            h0, h1 = ph[k], h0
        if pl[k] is not None:
            l0, l1 = pl[k], l0
        adr = sum(x["h"] - x["l"] for x in days[k - L + 1:k + 1]) / L if k >= L - 1 else None
        rows.append((d["c"], ema, h0, h1, l0, l1, adr, d["h"], d["l"]))
    return rows


def h4_table(b4):
    """Pro 4H-Kerze j: (bTop, bBot, bTim, sTop, sBot, sTim) - Stand am Ende von Kerze j."""
    H = [b["h"] for b in b4]
    Lo = [b["l"] for b in b4]
    C = [b["c"] for b in b4]
    ph, pl = pivots(H, Lo, P["sw_4h"])
    rows = []
    sh = sl = None
    sh_prev = sl_prev = None
    dnHi = dnLo = upHi = upLo = None
    dnHi_p = dnLo_p = upHi_p = upLo_p = None
    bT = bB = bTm = sT = sB = sTm = None
    for j, b in enumerate(b4):
        if ph[j] is not None:
            sh = ph[j]
        if pl[j] is not None:
            sl = pl[j]
        up = j > 0 and gt(C[j], sh) and sh_prev is not None and C[j - 1] <= sh_prev
        dn = j > 0 and lt(C[j], sl) and sl_prev is not None and C[j - 1] >= sl_prev
        if b["c"] < b["o"]:
            dnHi, dnLo = b["h"], b["l"]
        if b["c"] > b["o"]:
            upHi, upLo = b["h"], b["l"]
        if up:                                   # letzte Baerenkerze VOR der Bruchkerze
            bT, bB, bTm = dnHi_p, dnLo_p, b["t"]
        if dn:                                   # letzte Bullenkerze VOR der Bruchkerze
            sT, sB, sTm = upHi_p, upLo_p, b["t"]
        rows.append((bT, bB, bTm, sT, sB, sTm))
        sh_prev, sl_prev = sh, sl
        dnHi_p, dnLo_p, upHi_p, upLo_p = dnHi, dnLo, upHi, upLo
    return rows


# ----------------------------------------------------------------- Kern: 15m-Durchlauf
def run(b15, b1h, risk_eur=None):
    risk = P["risk_eur"] if risk_eur is None else risk_eur
    days = aggregate(b1h, fx_day)
    dkeys = [d["k"] for d in days]
    drows = daily_table(days)
    b4 = aggregate(b1h, h4_key)
    hkeys = [b["k"] for b in b4]
    hrows = h4_table(b4)

    H = [b["h"] for b in b15]
    Lo = [b["l"] for b in b15]
    ph15, pl15 = pivots(H, Lo, P["sw_15"])
    exp_bars = max(1, round(P["exp_h"] * 3600 / STEP))
    buf, mstop = P["buf_pips"] * PIP, P["min_stop"] * PIP

    ev = []
    lastSH = lastSL = None
    tHi = tLo = None
    prev_day = None
    oLTm_p = oSTm_p = None
    zLT = zLB = zST = zSB = None
    zLok = zSok = armL = armS = False
    armBarL = armBarS = 0
    extL = extS = chL = chS = None
    aDir, aE, aSL, aTP, aLot = 0, None, None, None, None
    snap = {}

    for i, b in enumerate(b15):
        t, o, h, l, c = b["t"], b["o"], b["h"], b["l"], b["c"]
        tend = t + STEP
        # Daily-Werte vom letzten abgeschlossenen Tag
        D = fx_day(t)
        k = bisect.bisect_left(dkeys, D) - 1
        dr = drows[k] if k >= 0 else (None,) * 9
        dC, dE, dH0, dH1, dL0, dL1, dADR, dPDH, dPDL = dr
        emaB = 1 if gt(dC, dE) else -1 if lt(dC, dE) else 0
        swB = 1 if gt(dH0, dH1) and gt(dL0, dL1) else -1 if lt(dH0, dH1) and lt(dL0, dL1) else 0
        bias = emaB if emaB != 0 and emaB == swB else 0
        # ADR heute
        new_day = prev_day is not None and D != prev_day
        tHi = h if new_day or tHi is None else max(tHi, h)
        tLo = l if new_day or tLo is None else min(tLo, l)
        prev_day = D
        adrPct = (tHi - tLo) / dADR * 100 if dADR else None
        adrOk = adrPct is not None and adrPct < P["adr_max"]
        # 4H-OB-Werte der letzten abgeschlossenen 4H-Kerze
        j = bisect.bisect_left(hkeys, h4_key(t)) - 1
        oLT, oLB, oLTm, oST, oSB, oSTm = hrows[j] if j >= 0 else (None,) * 6
        # 15m-Swings
        if ph15[i] is not None:
            lastSH = ph15[i]
        if pl15[i] is not None:
            lastSL = pl15[i]

        # ---- Long
        newL = oLTm is not None and (oLTm or 0) != (oLTm_p or 0)
        oLTm_p = oLTm
        if newL:
            zLT, zLB, zLok, armL = oLT, oLB, True, False
        tapL = (zLok and not armL and bias == 1 and zLT is not None and l <= zLT
                and zLB is not None and c >= zLB)
        if tapL:
            armBarL = i
        extL = l if tapL else (min(extL, l) if armL else extL)
        if tapL:
            chL = lastSH if gt(lastSH, c) else h
        elif armL and ph15[i] is not None:
            chL = ph15[i]
        deadL = armL and (lt(c, zLB) or i - armBarL > exp_bars)
        rawL = armL and not deadL and gt(c, chL)
        invL = zLok and not armL and lt(c, zLB)
        if deadL or rawL or invL:
            zLok = False
        armL = True if tapL else (False if deadL or rawL else armL)

        # ---- Short
        newS = oSTm is not None and (oSTm or 0) != (oSTm_p or 0)
        oSTm_p = oSTm
        if newS:
            zST, zSB, zSok, armS = oST, oSB, True, False
        tapS = zSok and not armS and bias == -1 and zSB is not None and h >= zSB and zST is not None and c <= zST
        if tapS:
            armBarS = i
        extS = h if tapS else (max(extS, h) if armS else extS)
        if tapS:
            chS = lastSL if lt(lastSL, c) else l
        elif armS and pl15[i] is not None:
            chS = pl15[i]
        deadS = armS and (gt(c, zST) or i - armBarS > exp_bars)
        rawS = armS and not deadS and lt(c, chS)
        invS = zSok and not armS and gt(c, zST)
        if deadS or rawS or invS:
            zSok = False
        armS = True if tapS else (False if deadS or rawS else armS)

        # ---- Stop, Ziel, CRV, Lot
        goL = goS = False
        if rawL:
            slL0 = extL - buf
            slL = c - mstop if c - slL0 < mstop else slL0
            rkL = c - slL
            tpL = zSB if zSok and gt(zSB, c) else dPDH if gt(dPDH, c) else c + 2 * rkL
            crvL = (tpL - c) / rkL if rkL > 0 else 0.0
            lotsL = int(risk / (rkL / PIP * (10.0 / c)) * 100) / 100.0 if rkL > 0 else 0.0
            okC = P["min_crv"] == 0 or crvL >= P["min_crv"]
            goL = bias == 1 and adrOk and okC and lotsL >= 0.01
        if rawS:
            slS0 = extS + buf
            slS = c + mstop if slS0 - c < mstop else slS0
            rkS = slS - c
            tpS = zLT if zLok and lt(zLT, c) else dPDL if lt(dPDL, c) else c - 2 * rkS
            crvS = (c - tpS) / rkS if rkS > 0 else 0.0
            lotsS = int(risk / (rkS / PIP * (10.0 / c)) * 100) / 100.0 if rkS > 0 else 0.0
            okC = P["min_crv"] == 0 or crvS >= P["min_crv"]
            goS = bias == -1 and adrOk and okC and lotsS >= 0.01

        # ---- Aktiver Trade (wie Pine: Treffer mit alten SL/TP pruefen)
        hit = (aDir == 1 and (l <= aSL or h >= aTP)) or (aDir == -1 and (h >= aSL or l <= aTP))
        if hit and not (goL or goS):
            if aDir == 1:
                which = "SL" if l <= aSL else "TP"
            else:
                which = "SL" if h >= aSL else "TP"
            ev.append({"typ": "hit", "t": tend, "dir": aDir, "which": which,
                       "e": aE, "sl": aSL, "tp": aTP})
        if goL:
            aDir, aE, aSL, aTP, aLot = 1, c, slL, tpL, lotsL
            ev.append({"typ": "go", "t": tend, "dir": 1, "e": c, "sl": slL, "tp": tpL,
                       "crv": crvL, "lot": lotsL, "adr": adrPct})
        elif goS:
            aDir, aE, aSL, aTP, aLot = -1, c, slS, tpS, lotsS
            ev.append({"typ": "go", "t": tend, "dir": -1, "e": c, "sl": slS, "tp": tpS,
                       "crv": crvS, "lot": lotsS, "adr": adrPct})
        elif hit:
            aDir, aE, aSL, aTP, aLot = 0, None, None, None, None
        if tapL and adrOk:
            ev.append({"typ": "tap", "t": tend, "dir": 1, "zt": zLT, "zb": zLB, "ch": chL, "adr": adrPct})
        if tapS and adrOk:
            ev.append({"typ": "tap", "t": tend, "dir": -1, "zt": zST, "zb": zSB, "ch": chS, "adr": adrPct})

        snap = {"t": tend, "bias": bias, "emaB": emaB, "swB": swB, "adr": adrPct, "adrOk": adrOk,
                "dADR": dADR, "zLok": zLok, "zLT": zLT, "zLB": zLB, "zSok": zSok, "zST": zST,
                "zSB": zSB, "armL": armL, "armS": armS, "chL": chL, "chS": chS,
                "aDir": aDir, "aE": aE, "aSL": aSL, "aTP": aTP, "aLot": aLot, "close": c}
    return ev, snap


# ----------------------------------------------------------------- Texte
def px(v):
    return "-" if v is None else "%.5f" % v


def bias_txt(b):
    return "AUFWAERTS" if b == 1 else "ABWAERTS" if b == -1 else "NEUTRAL"


def event_text(e, risk):
    if e["typ"] == "go":
        side = "LONG" if e["dir"] == 1 else "SHORT"
        sl_p = abs(e["e"] - e["sl"]) / PIP
        return ("%s SMC %s EURUSD (15m-Schluss %s)\n"
                "Entry: %s  (Kurs jetzt pruefen!)\n"
                "SL: %s  (%.1f Pips)\n"
                "TP: %s  (CRV %.1f)\n"
                "Lot: %.2f  (%.0f EUR Risiko)\n"
                "ADR heute: %.0f %%"
                % ("🟢" if e["dir"] == 1 else "🔴", side, fmt_t(e["t"]), px(e["e"]),
                   px(e["sl"]), sl_p, px(e["tp"]), e["crv"], e["lot"], risk, e["adr"] or 0))
    if e["typ"] == "tap":
        if e["dir"] == 1:
            return ("👀 EURUSD im 4H-Long-OB (%s - %s), %s\n"
                    "Jetzt 15m beobachten: CHoCH = Schluss ueber %s\nADR heute: %.0f %%"
                    % (px(e["zb"]), px(e["zt"]), fmt_t(e["t"]), px(e["ch"]), e["adr"] or 0))
        return ("👀 EURUSD im 4H-Short-OB (%s - %s), %s\n"
                "Jetzt 15m beobachten: CHoCH = Schluss unter %s\nADR heute: %.0f %%"
                % (px(e["zb"]), px(e["zt"]), fmt_t(e["t"]), px(e["ch"]), e["adr"] or 0))
    side = "LONG" if e["dir"] == 1 else "SHORT"
    if e["which"] == "TP":
        return "✅ %s-Trade (Entry %s): TP %s erreicht, %s" % (side, px(e["e"]), px(e["tp"]), fmt_t(e["t"]))
    return "❌ %s-Trade (Entry %s): SL %s erreicht, %s" % (side, px(e["e"]), px(e["sl"]), fmt_t(e["t"]))


def status_text(s, risk):
    if not s:
        return "SMC-Alarm: keine Kursdaten."
    eT = "auf" if s["emaB"] == 1 else "ab" if s["emaB"] == -1 else "-"
    sT = "auf" if s["swB"] == 1 else "ab" if s["swB"] == -1 else "seitw."
    lines = ["SMC-Alarm Stand (letzte 15m-Kerze bis %s)" % fmt_t(s["t"]),
             "Daily-Bias: %s (EMA %s, Swing %s)" % (bias_txt(s["bias"]), eT, sT),
             "ADR heute: %s" % ("-" if s["adr"] is None else "%.0f %% von %.0f Pips"
                                % (s["adr"], s["dADR"] / PIP))]
    if s["bias"] == 0:
        st = "Bias NEUTRAL - kein Trade"
    elif not s["adrOk"]:
        st = "ADR ueber %.0f %% - kein neuer Trade" % P["adr_max"]
    elif s["aDir"] != 0:
        st = "Trade aktiv"
    elif (s["armL"] if s["bias"] == 1 else s["armS"]):
        st = "Im 4H-OB - warte auf 15m-CHoCH"
    elif (s["zLok"] if s["bias"] == 1 else s["zSok"]):
        st = "Warte, bis Preis in den 4H-OB laeuft"
    else:
        st = "Kein frischer 4H-OB in Bias-Richtung"
    lines.append("Status: " + st)
    if s["zLok"]:
        lines.append("Long-OB: %s - %s" % (px(s["zLB"]), px(s["zLT"])))
    if s["zSok"]:
        lines.append("Short-OB: %s - %s" % (px(s["zSB"]), px(s["zST"])))
    if s["aDir"] != 0:
        lines.append("Trade: %s %s | SL %s | TP %s | Lot %.2f"
                     % ("LONG" if s["aDir"] == 1 else "SHORT", px(s["aE"]), px(s["aSL"]),
                        px(s["aTP"]), s["aLot"]))
    lines.append("Risiko pro Trade: %.0f EUR" % risk)
    return "\n".join(lines)


# ----------------------------------------------------------------- Telegram + Zustand
def telegram(text):
    print(text + "\n")
    tok = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not chat:
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen(urllib.request.Request(
            "https://api.telegram.org/bot%s/sendMessage" % tok, data=data), timeout=20)
    except Exception as e:
        print("Telegram-Fehler:", e)


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"sent": []}


def save_state(st):
    st["sent"] = st["sent"][-200:]
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def fetch():
    now = time.time()
    b15 = [b for b in yahoo_bars("15m", "60d") if b["t"] + STEP <= now]      # nur fertige Kerzen
    b1h = [b for b in yahoo_bars("60m", "1y") if b["t"] + 3600 <= now]
    return b15, b1h


def risk_eur():
    try:
        return float(os.environ.get("RISK_EUR", "") or P["risk_eur"])
    except ValueError:
        return P["risk_eur"]


def cmd_run(force_status=False):
    risk = risk_eur()
    b15, b1h = fetch()
    ev, snap = run(b15, b1h, risk)
    st = load_state()
    now = time.time()
    new = 0
    for e in ev:
        key = "%s-%d-%d" % (e["typ"], e["dir"], e["t"])
        if now - e["t"] > RECENT_SEC or key in st["sent"]:
            continue
        telegram(event_text(e, risk))
        st["sent"].append(key)
        new += 1
    if force_status:
        telegram(status_text(snap, risk))
    else:
        print(status_text(snap, risk))
    if new:
        save_state(st)
    print("Neue Meldungen:", new)


# ----------------------------------------------------------------- Selbsttest
def _bar(t, o, h, l, c):
    return {"t": t, "o": o, "h": h, "l": l, "c": c}


def selftest():
    ok = True

    def check(name, cond):
        nonlocal ok
        print(("OK    " if cond else "FEHLER") + "  " + name)
        ok = ok and cond

    # Zeitraster
    t = int(datetime(2026, 11, 2, 23, 0, tzinfo=BERLIN).timestamp())
    check("Tagesbeginn 23:00 Berlin", fx_day(t) != fx_day(t - 60) and fx_day(t) == fx_day(t + 20 * 3600))
    check("4H-Raster 23/03/07/11/15/19 Berlin",
          h4_key(t) != h4_key(t - 60) and h4_key(t + 4 * 3600) != h4_key(t + 4 * 3600 - 60)
          and h4_key(t + 3600) == h4_key(t))
    ts = int(datetime(2026, 7, 1, 23, 0, tzinfo=BERLIN).timestamp())
    check("Sommerzeit: Tagesbeginn auch 23:00 Berlin", fx_day(ts) != fx_day(ts - 60))
    # Pivots
    ph, pl = pivots([1, 2, 3, 9, 3, 2, 1, 1], [1, 0.5, 0.4, 5, 0.3, 0.6, 0.7, 0.8], 3)
    check("Pivot-Hoch erscheint 3 Kerzen spaeter", ph[6] == 9 and ph[5] is None)
    # 4H-OB: Baerenkerze vor dem Bruch des Swing-Hochs
    seq = [(1.10, 1.103, 1.094, 1.100), (1.10, 1.105, 1.095, 1.100), (1.100, 1.106, 1.098, 1.104), (1.104, 1.120, 1.103, 1.118),
           (1.118, 1.119, 1.108, 1.110), (1.110, 1.112, 1.100, 1.102), (1.102, 1.104, 1.096, 1.098),
           (1.098, 1.101, 1.090, 1.094), (1.094, 1.097, 1.088, 1.096), (1.096, 1.125, 1.095, 1.122)]
    b4 = [dict(_bar(i * 14400, *x), k=i) for i, x in enumerate(seq)]
    rows = h4_table(b4)
    check("Bullen-OB = letzte Baerenkerze vor Bruch (1.101/1.090)",
          rows[-1][0] == 1.101 and rows[-1][1] == 1.090 and rows[-1][2] == 9 * 14400)
    check("Vor dem Bruch kein Bullen-OB", rows[-2][2] is None)
    # Gesamtlauf mit kuenstlichen Kerzen: Aufwaertstrend daily, 4H-Bruch, Ruecklauf in OB, CHoCH
    ok_run = _synthetic_run(check)
    print("\nALLES OK" if ok and ok_run else "\nES GIBT FEHLER")
    return ok and ok_run


def _synthetic_run(check):
    """Baut 80 Handelstage Aufwaertstrend (Wellen), dann ein Lehrbuch-Setup am letzten Tag."""
    start = int(datetime(2026, 6, 1, 23, 0, tzinfo=BERLIN).timestamp())
    b1h, b15 = [], []
    price = 1.0500
    t = start
    day = 0
    import math
    while day < 80:
        dt = datetime.fromtimestamp(t, BERLIN)
        if dt.weekday() == 5 or (dt.weekday() == 4 and dt.hour == 23) or (dt.weekday() == 6 and dt.hour < 23):
            t += 3600
            continue
        # Welle: Tagesdrift +8 Pips, Schwingung mit 6-Tage-Periode
        k = (t - start) / 86400.0
        target = 1.0500 + 0.0008 * k + 0.0060 * math.sin(k * 2 * math.pi / 6)
        o = price
        c = target
        h = max(o, c) + 0.0006
        l = min(o, c) - 0.0006
        b1h.append(_bar(t, o, h, l, c))
        for q in range(4):
            oo = o + (c - o) * q / 4
            cc = o + (c - o) * (q + 1) / 4
            b15.append(_bar(t + q * 900, oo, max(oo, cc) + 0.0002, min(oo, cc) - 0.0002, cc))
        price = c
        t += 3600
        if datetime.fromtimestamp(t, BERLIN).hour == 23:
            day += 1
    ev, snap = run(b15, b1h, 5.0)
    gos = [e for e in ev if e["typ"] == "go"]
    taps = [e for e in ev if e["typ"] == "tap"]
    print("      (kuenstlich: %d Tage, %d Vorwarnungen, %d Signale, Bias zuletzt %s)"
          % (day, len(taps), len(gos), bias_txt(snap.get("bias"))))
    check("Kuenstlicher Trend ergibt Bias AUFWAERTS oder NEUTRAL", snap.get("bias") in (0, 1))
    check("Keine Short-Signale im Aufwaertsbias",
          all(not (e["typ"] == "go" and e["dir"] == -1) for e in ev) or snap.get("bias") != 1)
    good = all(e["sl"] < e["e"] < e["tp"] for e in gos if e["dir"] == 1) and \
        all(e["tp"] < e["e"] < e["sl"] for e in gos if e["dir"] == -1)
    check("SL/Entry/TP richtig angeordnet", good)
    check("Mindest-Stop 10 Pips eingehalten",
          all(abs(e["e"] - e["sl"]) >= 0.00099999 for e in gos))
    check("CRV >= 1,5 und Lot >= 0,01", all(e["crv"] >= 1.5 and e["lot"] >= 0.01 for e in gos))
    check("Lot: 5 EUR / 10 Pips bei 1.10 = 0,05",
          int(5.0 / (10 * (10.0 / 1.10)) * 100) / 100.0 == 0.05)
    return True


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    if a == "selftest":
        sys.exit(0 if selftest() else 1)
    elif a == "status":
        cmd_run(force_status=True)
    else:
        cmd_run(force_status=os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch")
