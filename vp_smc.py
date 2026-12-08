#!/usr/bin/env python3
"""
Volumenprofil + SMC EURUSD -> Telegram (seit 03.12.2026, Wunsch Noman: Nachricht, wenn sich ein Setup bildet).
Gleiche Regeln wie das Modul "VP + SMC" in Noman Signale (TradingView, Version 31). Nur Nachrichten, keine Order.

Ablauf (15-Minuten-Kerzen, Tag ab 17:00 New York):
  1. Zonen: POC / VAH / VAL des Vortags (50 Preisstufen, Value Area 70 %)
  2. Tagestrend wie Sniper: Schluss < EMA20 und EMA20 faellt = nur VERKAUFEN, spiegelbildlich nur KAUFEN, sonst beide
  3. Zonentest: KAUF-Zone = VAL / POC von oben / VAH von oben (Ruecktest), VERKAUF-Zone spiegelbildlich
     -> (Nachricht "Setup gebildet" seit 04.12.2026 aus, mit SETUP_MELDEN=1 wieder an), jede Zone hoechstens einmal pro Tag (wartet bis zu 12 Kerzen = 3 Std. auf den CHoCH)
  4. CHoCH (Pivot 3/3) in Trendrichtung -> Nachricht "KAUFEN" / "VERKAUFEN" mit Einstieg, SL, TP, Lots
     Stop hinter dem Docht des Zonentests + 0,1 ATR (Runde-Zahlen-Regel), Ziel 1 = POC bzw. VAH/VAL, beim Ruecktest 2R,
     Mindest-CRV 1,5, Mindest-Stop 10 Pips
     Nur in der London- oder New-York-Session (seit 08.12.2026, Wunsch Noman): Signal-Kerze 08:00-17:00 London-Zeit
     oder 08:00-17:00 New-York-Zeit (= etwa 09:00-23:00 Berlin, Sommer-/Winterzeit automatisch); Asien-Session nicht.
  5. Papier-Trade bis Ziel 1 oder Stop -> Nachricht + Zeile in vp_smc_journal.csv (ein Trade gleichzeitig)

WICHTIG: Yahoo liefert fuer Forex kein Volumen -> Profil nach Zeit (jede Kerze zaehlt gleich). Rund 2/3 der Signale
stimmen mit dem Tick-Volumen-Profil auf TradingView ueberein (Test 03.12.2026, BlackBull 2020-2026).
Backtest BlackBull M15 07/2020-11/2026 (backtests/vp-smc-noman-signale.md im Claude-Projekt): mit 10-Pips-Mindest-Stop
EURUSD 440 Trades, +3,5 R (t 0,1) bzw. Zeit-Profil -8,4 R -> KEIN Vorteil nachgewiesen. Papier-Journal entscheidet.

Befehle:
  python vp_smc.py          ein Durchlauf (GitHub Actions, alle 15 Min ueber takt.py)
  python vp_smc.py status   Stand per Telegram schicken
Umgebungsvariablen: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, RISK_EUR (Standard 5).
Nur Python-Standardbibliothek (+ tzdata).
"""
import csv
import json
import math
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from sniper_eurusd import yahoo_bars, aggregate, trend, fx_day, bt, telegram

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "vp_smc_state.json")
JOURNAL = os.path.join(HERE, "vp_smc_journal.csv")
PIP = 0.0001
P = dict(bins=50, va=0.70, swing=3, only_choch=True, touch_n=12, tol_atr=0.2, use_poc=True,
         min_rr=1.5, sl_buf=0.1, use_bias=True, rnd=True, min_stop=10.0)
LONDON, NEWYORK = ZoneInfo("Europe/London"), ZoneInfo("America/New_York")
SESSIONS = ((LONDON, 8, 17), (NEWYORK, 8, 17))          # (Zeitzone, von Stunde, bis Stunde) Ortszeit


def in_session(t):
    """True, wenn der Zeitpunkt t (Unix-Sekunden) in der London- oder New-York-Session liegt."""
    for tz, a, e in SESSIONS:
        lt = datetime.fromtimestamp(t, tz)
        if lt.weekday() < 5 and a <= lt.hour < e:
            return True
    return False


ZNAME_L = {0: "VAL", 1: "POC (von oben)", 2: "VAH (Ruecktest von oben)"}
ZNAME_S = {0: "VAH", 1: "POC (von unten)", 2: "VAL (Ruecktest von unten)"}


def profile(hs, ls, vs, n, va):
    hi, lo = max(hs), min(ls)
    step = (hi - lo) / n
    if step <= 0:
        return None
    bins = [0.0] * n
    for h, l, v in zip(hs, ls, vs):
        b0 = max(0, min(n - 1, int(math.floor((l - lo) / step))))
        b1 = max(0, min(n - 1, int(math.floor((h - lo) / step))))
        for b in range(b0, b1 + 1):
            bins[b] += v / (b1 - b0 + 1)
    poc = bins.index(max(bins))
    tot = sum(bins)
    acc = bins[poc]
    up = dn = poc
    while acc < tot * va and (up < n - 1 or dn > 0):
        vu = bins[up + 1] if up < n - 1 else -1.0
        vd = bins[dn - 1] if dn > 0 else -1.0
        if vu >= vd:
            up += 1; acc += vu
        else:
            dn -= 1; acc += vd
    return lo + (poc + 0.5) * step, lo + (up + 1) * step, lo + dn * step


def rnd_sl(sl, d):
    g = 50 * PIP
    r = round(sl / g) * g
    if P["rnd"] and abs(sl - r) <= 6 * PIP:
        return r + 10 * PIP if d == -1 else r - 10 * PIP
    return sl


def run(b, days):
    """Rechnet alle 15m-Kerzen durch. Gibt Ereignisse [(bar_t, art, info)] und den letzten Zustand zurueck."""
    n = len(b)
    h = [x["h"] for x in b]; l = [x["l"] for x in b]; c = [x["c"] for x in b]
    dk = [fx_day(x["t"]) for x in b]
    # ATR 14 (Wilder)
    trs = [h[i] - l[i] if i == 0 else max(h[i], c[i - 1]) - min(l[i], c[i - 1]) for i in range(n)]
    atr = [None] * n; s = None
    for i in range(13, n):
        s = sum(trs[i - 13:i + 1]) / 14 if s is None else s + (trs[i] - s) / 14
        atr[i] = s
    bias_cache = {}

    def bias(day):
        if day not in bias_cache:
            bias_cache[day] = trend([d for d in days if d["k"] < day])[0]
        return bias_cache[day]

    sw = P["swing"]
    AH, AL = [], []
    poc = vah = val = None
    lTb = sTb = None; lLow = sHigh = lZone = sZone = None; lType = sType = 0
    swHi = swLo = None; tr_ = 0
    ev = []
    trade = None
    gemeldet = set()                  # jede Zone nur einmal pro Tag melden
    for i in range(n):
        if i > 0 and dk[i] != dk[i - 1]:
            if AH:
                r = profile(AH, AL, [1.0] * len(AH), P["bins"], P["va"])
                if r:
                    poc, vah, val = r
                    ev.append((b[i]["t"], "profil", dict(poc=poc, vah=vah, val=val)))
            AH, AL = [], []; lTb = sTb = None
        AH.append(h[i]); AL.append(l[i])
        # offener Papier-Trade
        if trade and i > trade["i"]:
            d = trade["dir"]
            if (l[i] <= trade["sl"]) if d == 1 else (h[i] >= trade["sl"]):
                trade.update(exit=trade["sl"], grund="SL", t_exit=b[i]["t"])
            elif (h[i] >= trade["tp"]) if d == 1 else (l[i] <= trade["tp"]):
                trade.update(exit=trade["tp"], grund="TP", t_exit=b[i]["t"])
            if "exit" in trade:
                trade["R"] = round((trade["exit"] - trade["en"]) * d / abs(trade["en"] - trade["sl"]), 2)
                ev.append((b[i]["t"], "zu", dict(trade)))
                trade = None
        j = i - sw
        if j - sw >= 0:
            if h[j] > max(h[j - sw:j]) and h[j] >= max(h[j + 1:i + 1]): swHi = h[j]
            if l[j] < min(l[j - sw:j]) and l[j] <= min(l[j + 1:i + 1]): swLo = l[j]
        bullBrk = swHi is not None and c[i] > swHi and c[i - 1] <= swHi
        bearBrk = swLo is not None and c[i] < swLo and c[i - 1] >= swLo
        bullSig = bullBrk and (not P["only_choch"] or tr_ <= 0)
        bearSig = bearBrk and (not P["only_choch"] or tr_ >= 0)
        if bullBrk: tr_ = 1; swHi = None
        if bearBrk: tr_ = -1; swLo = None
        a = atr[i]
        if a is None or poc is None:
            continue
        tol = a * P["tol_atr"]
        tb = bias(dk[i])
        lValHit = l[i] <= val + tol and c[i] >= val - tol
        lPocHit = P["use_poc"] and l[i] <= poc + tol and c[i] >= poc
        lVahHit = l[i] <= vah + tol and c[i] >= vah
        sVahHit = h[i] >= vah - tol and c[i] <= vah + tol
        sPocHit = P["use_poc"] and h[i] >= poc - tol and c[i] <= poc
        sValHit = h[i] >= val - tol and c[i] <= val
        if lValHit or lPocHit or lVahHit:
            neu = lTb is None or i - lTb > P["touch_n"]
            lLow = l[i] if neu else min(lLow, l[i])
            lTb = i; lType = 0 if lValHit else 1 if lPocHit else 2
            lZone = val if lType == 0 else poc if lType == 1 else vah
            if neu and (not P["use_bias"] or tb >= 0) and (dk[i], 1, lType) not in gemeldet:
                gemeldet.add((dk[i], 1, lType))
                ev.append((b[i]["t"], "setup", dict(dir=1, zone=ZNAME_L[lType], lvl=lZone, bias=tb)))
        elif lTb is not None:
            lLow = min(lLow, l[i])
            if c[i] < lZone - tol or i - lTb > P["touch_n"]: lTb = None
        if sVahHit or sPocHit or sValHit:
            neu = sTb is None or i - sTb > P["touch_n"]
            sHigh = h[i] if neu else max(sHigh, h[i])
            sTb = i; sType = 0 if sVahHit else 1 if sPocHit else 2
            sZone = vah if sType == 0 else poc if sType == 1 else val
            if neu and (not P["use_bias"] or tb <= 0) and (dk[i], -1, sType) not in gemeldet:
                gemeldet.add((dk[i], -1, sType))
                ev.append((b[i]["t"], "setup", dict(dir=-1, zone=ZNAME_S[sType], lvl=sZone, bias=tb)))
        elif sTb is not None:
            sHigh = max(sHigh, h[i])
            if c[i] > sZone + tol or i - sTb > P["touch_n"]: sTb = None
        for d, sig, tbx in ((1, bullSig, lTb), (-1, bearSig, sTb)):
            if not sig or tbx is None or (P["use_bias"] and tb * d < 0):
                continue
            if not in_session(b[i]["t"] + 900):          # Kerzenschluss muss in London/New York liegen
                continue
            en = c[i]
            if d == 1:
                sl = rnd_sl(lLow - a * P["sl_buf"], 1)
                tp1 = poc if lType == 0 else vah if lType == 1 else en + max(2.0, P["min_rr"]) * (en - sl)
                zone = ZNAME_L[lType]
            else:
                sl = rnd_sl(sHigh + a * P["sl_buf"], -1)
                tp1 = poc if sType == 0 else val if sType == 1 else en - max(2.0, P["min_rr"]) * (sl - en)
                zone = ZNAME_S[sType]
            risk = (en - sl) * d
            rr = (tp1 - en) * d / risk if risk > 0 else 0
            if (tp1 - en) * d > 0 and rr >= P["min_rr"] and risk >= P["min_stop"] * PIP:
                info = dict(i=i, t=b[i]["t"], dir=d, en=en, sl=sl, tp=tp1, crv=round(rr, 1), zone=zone, bias=tb)
                ev.append((b[i]["t"], "signal", dict(info, papier=trade is None)))
                if trade is None:
                    trade = dict(info)
                if d == 1: lTb = None
                else: sTb = None
    zust = dict(poc=poc, vah=vah, val=val, warte_l=lTb is not None, warte_s=sTb is not None, trade=trade,
                bias=bias(dk[-1]) if n else 0, kurs=c[-1] if n else None)
    return ev, zust


def f5(x):
    return "%.5f" % x


def lots(en, sl, risk_eur):
    pips = abs(en - sl) / PIP
    return max(0.01, round(risk_eur / (pips * 10.0), 2)), pips


def text(t, art, x, risk_eur):
    zeit = bt(t + 900).strftime("%d.%m. %H:%M")
    trd = {-1: "abwaerts", 1: "aufwaerts", 0: "unklar"}
    if art == "setup":
        return ("EURUSD VP+SMC – Setup gebildet (%s)\n%s-Zone getestet: %s %s\nTagestrend %s. Warte auf 15m-CHoCH (max. 3 Std.) – noch NICHT einsteigen."
                % (zeit, "KAUF" if x["dir"] == 1 else "VERKAUF", x["zone"], f5(x["lvl"]), trd[x["bias"]]))
    if art == "signal":
        lt, pips = lots(x["en"], x["sl"], risk_eur)
        return ("EURUSD VP+SMC – %s (%s)\nEinstieg ~%s | SL %s (%.1f Pips) | TP %s | CRV %.1f\nZone: %s | Lots ~%.2f (%.0f EUR Risiko)%s\nPapier-Signal, Strategie ohne nachgewiesenen Vorteil."
                % ("KAUFEN" if x["dir"] == 1 else "VERKAUFEN", zeit, f5(x["en"]), f5(x["sl"]), pips, f5(x["tp"]), x["crv"],
                   x["zone"], lt, risk_eur, "" if x["papier"] else "\n(Papier-Trade laeuft noch, nicht im Journal)"))
    if art == "zu":
        return ("EURUSD VP+SMC – %s %s (%s)\n%s → %s: %+.2f R"
                % ("Ziel erreicht" if x["grund"] == "TP" else "Stop", "KAUF" if x["dir"] == 1 else "VERKAUF", zeit,
                   f5(x["en"]), f5(x["exit"]), x["R"]))
    return ""


def journal(x):
    neu = not os.path.exists(JOURNAL)
    with open(JOURNAL, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if neu:
            w.writerow(["einstieg_berlin", "richtung", "zone", "einstieg", "sl", "tp", "ausstieg_berlin", "ausstieg", "grund", "r"])
        w.writerow([bt(x["t"] + 900).strftime("%Y-%m-%d %H:%M"), "KAUF" if x["dir"] == 1 else "VERKAUF", x["zone"],
                    f5(x["en"]), f5(x["sl"]), f5(x["tp"]), bt(x["t_exit"] + 900).strftime("%Y-%m-%d %H:%M"), f5(x["exit"]), x["grund"], x["R"]])


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def main(force_status=False):
    risk_eur = float(os.environ.get("RISK_EUR", "5"))
    b15 = yahoo_bars("15m", "10d")
    b1h = yahoo_bars("60m", "90d")
    now = time.time()
    b15 = [x for x in b15 if x["t"] + 900 <= now]
    days = [d for d in aggregate(b1h, fx_day) if d["k"] < fx_day(now) and d["k"].weekday() < 5]
    ev, z = run(b15, days)
    st = load_state()
    last = st.get("last_t")
    if last is None:                       # erster Lauf: keine alten Ereignisse nachschicken
        last = b15[-1]["t"]
        print("Erster Lauf - Startpunkt gesetzt.")
    for t, art, x in ev:
        if t <= last or art == "profil":
            continue
        if art == "setup" and os.environ.get("SETUP_MELDEN", "0") != "1":
            continue                       # seit 04.12.2026: nur noch KAUFEN/VERKAUFEN + Ergebnis (Wunsch Noman)
        telegram(text(t, art, x, risk_eur))
        if art == "zu":
            journal(x)
    st["last_t"] = b15[-1]["t"]
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    if force_status:
        tr = z["trade"]
        msg = ("EURUSD VP+SMC – Status %s\nKurs %s | Tagestrend: %s\nVortag: POC %s | VAH %s | VAL %s\n%s\n%s"
               % (bt(now).strftime("%d.%m. %H:%M"), f5(z["kurs"]), {-1: "abwaerts – nur VERKAUFEN", 1: "aufwaerts – nur KAUFEN", 0: "unklar – beide Richtungen"}[z["bias"]],
                  f5(z["poc"]), f5(z["vah"]), f5(z["val"]),
                  "Wartet auf CHoCH: " + ("KAUF " if z["warte_l"] else "") + ("VERKAUF" if z["warte_s"] else "") if (z["warte_l"] or z["warte_s"]) else "Kein Setup offen.",
                  ("Papier-Trade: %s %s, SL %s, TP %s" % ("KAUF" if tr["dir"] == 1 else "VERKAUF", f5(tr["en"]), f5(tr["sl"]), f5(tr["tp"]))) if tr else "Kein Papier-Trade offen."))
        telegram(msg)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(force_status=bool(a and a[0] == "status") or os.environ.get("IMMER") == "1")
