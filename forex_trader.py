#!/usr/bin/env python3
"""
Forex-Trader (EURUSD) - SMC: Key-Level-Sweep (PDH/PDL, Asia) + CHoCH
Forex-Umbau der Idee aus "day-trader-skill": gleiche Regeln wie das Pine Script
"SMC KL", aber mit Time Machine (Monte Carlo), Lotgroesse und Telegram-Alarmen.

Befehle:
  python forex_trader.py backtest     Historie (~60 Tage 5m) + Time Machine
  python forex_trader.py live         Live-Alarme per Telegram (prueft jede Minute)
  python forex_trader.py size 8.5     Lotgroesse fuer 8,5 Pip Stop
  python forex_trader.py multi        Gleiche Regeln auf 10 Paaren (Beweis-Test)
  python forex_trader.py ob           4h/1h-Bias + OB, 15m-CHoCH auf EURUSD
  python forex_trader.py obmulti      4h/1h-Bias + OB, 15m-CHoCH auf 10 Paaren
  python forex_trader.py getdata eurusd   HistData-1-Min-Daten 2017-2025 laden (pip install histdata)
  python forex_trader.py hist         OB-Strategie auf Daten 2017-2025 (Ordner data/)
  python forex_trader.py hist EURUSD  nur ein Paar
  python forex_trader.py walkforward 2013-2016 zufall=100   Neuland-Pruefung des Verfahrens
  python forex_trader.py papier wahl  Regel fuer dieses Jahr waehlen + einfrieren (Walk-Forward)
  python forex_trader.py papier       Papier-Signale per Telegram (laeuft dauerhaft)
  python forex_trader.py papier einmal  Ein Durchlauf (holt verpasste Tage nach)
  python forex_trader.py papier stand   Journal + Bewertung
  python forex_trader.py walkforward  Rollierend: 3 Jahre Auswahl, 1 Jahr blind (2020-2025) gegen Zufallsketten
  python forex_trader.py scan         Grosstest: ~144 Regeln (inkl. CRV 1/2/3) gegen gleich viele Zufallsregeln
  python forex_trader.py runde2       Indizes + Gold: I1 Ruecksetzer, I2 Trendfolge, I3 Opening-Range-Breakout
  python forex_trader.py getdata spxusd nsxusd grxeur xauusd   Daten fuer Runde 2 laden
  python forex_trader.py ideen        H1 Tageszeit-Effekt + H2 Umkehr nach Extremtag (Neuland nur nach Bestehen)
  python forex_trader.py getdata 2010-2016 eurusd ...   aeltere Jahre laden
  python forex_trader.py check        Vorab festgelegte Aenderungen A/B an der 1h-OB-Strategie pruefen
  python forex_trader.py diagnose     Fehleranalyse 1h-OB, nur 2017-2021 (diagnose 4h fuer 4h)
  python forex_trader.py trend        Trendfolge Tageschart (20/10-Tage-Kanal) 2017-2025
  python forex_trader.py oblive       Papier-Forward-Test (1h-Variante, 10 Paare, Telegram)
  python forex_trader.py journal      Auswertung des Papier-Journals
  python forex_trader.py telegramtest Telegram-Verbindung pruefen
  python forex_trader.py selftest     Offline-Test mit kuenstlichen Kerzen

Es werden KEINE Orders platziert. Nur Analyse und Alarme.
Nur Python-Standardbibliothek (auf Android ggf. zusaetzlich: pip install tzdata).
"""
import bisect
import json
import math
import os
import random
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
LONDON = ZoneInfo("Europe/London")
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
STATE_PATH = os.path.join(HERE, "state.json")

DEFAULTS = {
    "symbol": "EURUSD=X",
    "pip": 0.0001,
    "pivot_len": 3,
    "max_bars_sweep_to_choch": 24,
    "reclaim_bars": 3,
    "use_pd": True,
    "use_asia": True,
    "asia_start": "01:00",
    "asia_end": "08:00",
    "stop_buffer_pips": 1.0,
    "min_stop_pips": 3.0,
    "max_stop_pips": 25.0,
    "target_r": 2.0,
    "entry_start": "08:00",
    "entry_end": "17:00",
    "flat_time": "21:45",
    "max_trades_per_day": 2,
    "use_bias": True,
    "bias_ema_len": 50,
    "spread_pips": 1.0,
    "account_balance": 1000.0,
    "account_currency": "USD",
    "risk_pct": 1.0,
    "leverage": 500,
    "mc_runs": 10000,
    "mc_trades": 50,
    "mc_seed": 19,
    "news_window_min": 30,
    "telegram_token": "",
    "telegram_chat_id": "",
}


# ----------------------------------------------------------------- Konfig
def load_config():
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    # Umgebungsvariablen (z. B. GitHub-Secrets) haben Vorrang
    env = {"TELEGRAM_TOKEN": ("telegram_token", str), "TELEGRAM_CHAT_ID": ("telegram_chat_id", str),
           "ACCOUNT_BALANCE": ("account_balance", float), "ACCOUNT_CURRENCY": ("account_currency", str)}
    for var, (key, typ) in env.items():
        val = os.environ.get(var, "").strip()
        if val:
            cfg[key] = typ(val)
    return cfg


def hhmm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# ----------------------------------------------------------------- Daten
def http_get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def yahoo_bars(symbol, interval, rng):
    res, last_err = None, None
    for attempt in range(4):                      # Wiederholen + zweiter Yahoo-Server bei Stoerungen
        host = "query1" if attempt % 2 == 0 else "query2"
        url = ("https://" + host + ".finance.yahoo.com/v8/finance/chart/"
               + urllib.parse.quote(symbol)
               + "?interval=" + interval + "&range=" + rng)
        try:
            res = http_get_json(url)["chart"]["result"][0]
            break
        except Exception as e:
            last_err = e
            time.sleep(3 * (attempt + 1))
    if res is None:
        raise last_err
    q = res["indicators"]["quote"][0]
    bars = []
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        if None in (o, h, l, c):
            continue
        bars.append({"t": int(t), "o": o, "h": h, "l": l, "c": c})
    return bars


def build_ema_lookup(daily, length):
    """EMA der Tagesschlusskurse. Fuer einen Handelstag D zaehlt nur die EMA
    der Tage VOR D (wie ta.ema(close, n)[1] im Pine Script)."""
    alpha = 2.0 / (length + 1)
    dates, vals, ema = [], [], None
    for b in daily:
        ema = b["c"] if ema is None else alpha * b["c"] + (1 - alpha) * ema
        d = datetime.fromtimestamp(b["t"], LONDON).date()
        if dates and dates[-1] == d:
            vals[-1] = ema
        else:
            dates.append(d)
            vals.append(ema)

    def lookup(d):
        i = bisect.bisect_left(dates, d) - 1
        return vals[i] if i >= 0 else None

    return lookup


def load_market(cfg, rng="60d"):
    bars = yahoo_bars(cfg["symbol"], "5m", rng)
    now = time.time()
    bars = [b for b in bars if b["t"] + 300 <= now]          # nur fertige Kerzen
    daily = yahoo_bars(cfg["symbol"], "1d", "2y")
    return bars, build_ema_lookup(daily, cfg["bias_ema_len"])


# ----------------------------------------------------------------- Regeln
def run_engine(bars, ema_for_date, cfg):
    """Identische Logik wie das Pine Script "SMC KL".
    Pro Kerze: 1) offene Position (SL/TP in der Kerze, sonst Session-Ende zum
    Schlusskurs)  2) Key-Level (PDH/PDL, Asia-High/-Low)  3) bestaetigte Swings
    4) Key-Level durchstochen -> Reclaim -> scharf  5) CHoCH  6) Einstieg."""
    L = cfg["pivot_len"]
    pip = cfg["pip"]
    max_bars = cfg["max_bars_sweep_to_choch"]
    reclaim = cfg["reclaim_bars"]
    es, ee, ft = hhmm(cfg["entry_start"]), hhmm(cfg["entry_end"]), hhmm(cfg["flat_time"])
    a_s, a_e = hhmm(cfg["asia_start"]), hhmm(cfg["asia_end"])
    H = [b["h"] for b in bars]
    Lo = [b["l"] for b in bars]

    last_sh = last_sl = None
    day_hi = day_lo = None
    lvl_pdh = lvl_pdl = lvl_ah = lvl_al = None
    a_hi = a_lo = None
    prev_fx = None
    prev_in_asia = False
    pendL = armL = pendS = armS = False
    pLvlL = pExtL = pLvlS = pExtS = None
    pBarL = pBarS = 0
    swL = extL = chL = swS = extS = chS = None
    armBarL = armBarS = 0
    pos = None
    trades, signals = [], []
    cur_day, trades_today = None, 0

    for i, b in enumerate(bars):
        dt = datetime.fromtimestamp(b["t"], BERLIN)
        mins = dt.hour * 60 + dt.minute
        if dt.date() != cur_day:
            cur_day, trades_today = dt.date(), 0
        in_entry = es <= mins < ee
        in_flat = mins >= ft
        in_asia = a_s <= mins < a_e
        fx = datetime.fromtimestamp(b["t"] + 3600, BERLIN).day   # Forex-Tag ab 23:00 Berlin
        new_day = fx != prev_fx
        prev_fx = fx

        # 1) offene Position
        if pos is not None:
            d = pos["dir"]
            px = reason = None
            if d == 1:
                if b["o"] <= pos["sl"]:
                    px, reason = b["o"], "SL"
                elif b["o"] >= pos["tp"]:
                    px, reason = b["o"], "TP"
                elif b["l"] <= pos["sl"]:          # beides in einer Kerze -> Stop (vorsichtig)
                    px, reason = pos["sl"], "SL"
                elif b["h"] >= pos["tp"]:
                    px, reason = pos["tp"], "TP"
            else:
                if b["o"] >= pos["sl"]:
                    px, reason = b["o"], "SL"
                elif b["o"] <= pos["tp"]:
                    px, reason = b["o"], "TP"
                elif b["h"] >= pos["sl"]:
                    px, reason = pos["sl"], "SL"
                elif b["l"] <= pos["tp"]:
                    px, reason = pos["tp"], "TP"
            if reason is None and in_flat:
                px, reason = b["c"], "EOD"
            if reason:
                gross = (px - pos["entry"]) * d / pos["dist"]
                r = gross - cfg["spread_pips"] * pip / pos["dist"]
                trades.append(dict(pos, exit=px, exit_t=b["t"], reason=reason, r=r))
                pos = None

        # 2) Key-Level
        prev_hi, prev_lo = day_hi, day_lo
        day_hi = b["h"] if new_day else max(day_hi, b["h"])
        day_lo = b["l"] if new_day else min(day_lo, b["l"])
        if new_day:
            lvl_pdh = prev_hi if cfg["use_pd"] else None
            lvl_pdl = prev_lo if cfg["use_pd"] else None
        asia_start = in_asia and not prev_in_asia
        asia_end = (not in_asia) and prev_in_asia
        a_hi = b["h"] if asia_start else (max(a_hi, b["h"]) if in_asia else a_hi)
        a_lo = b["l"] if asia_start else (min(a_lo, b["l"]) if in_asia else a_lo)
        if new_day:
            lvl_ah = lvl_al = None
        elif asia_end and cfg["use_asia"]:
            lvl_ah, lvl_al = a_hi, a_lo
        prev_in_asia = in_asia

        # 3) bestaetigte Swings (Pivot L Kerzen zurueck) - fuer den CHoCH
        c = i - L
        if c - L >= 0:
            if H[c] > max(H[c - L:c]) and H[c] >= max(H[c + 1:i + 1]):
                last_sh = H[c]
            if Lo[c] < min(Lo[c - L:c]) and Lo[c] <= min(Lo[c + 1:i + 1]):
                last_sl = Lo[c]

        # 4) Long: Low-Level durchstochen -> Schluss zurueck darueber (Reclaim)
        bPDL = lvl_pdl is not None and b["l"] < lvl_pdl
        bAL = lvl_al is not None and b["l"] < lvl_al
        breachL = bPDL or bAL
        brL = min(lvl_pdl, lvl_al) if (bPDL and bAL) else (lvl_pdl if bPDL else lvl_al)
        if bPDL:
            lvl_pdl = None
        if bAL:
            lvl_al = None
        newPendL = breachL and not pendL and not armL
        oldArmL = armL
        if newPendL:
            pLvlL, pBarL, pExtL = brL, i, b["l"]
        elif pendL:
            pExtL = min(pExtL, b["l"])
        pendNowL = pendL or newPendL
        reclL = pendNowL and b["c"] > pLvlL
        doArmL = reclL and last_sh is not None and last_sh > b["c"]
        timeoutL = pendNowL and not reclL and i - pBarL >= reclaim
        pendL = False if (reclL or timeoutL) else pendNowL
        killL = oldArmL and (b["c"] < swL or i - armBarL > max_bars)
        if doArmL:
            extL, swL, chL, armBarL = pExtL, pLvlL, last_sh, i
        elif oldArmL:
            extL = min(extL, b["l"])
        armL = True if doArmL else (False if killL else armL)

        #    Short: High-Level durchstochen -> Schluss zurueck darunter
        bPDH = lvl_pdh is not None and b["h"] > lvl_pdh
        bAH = lvl_ah is not None and b["h"] > lvl_ah
        breachS = bPDH or bAH
        brS = max(lvl_pdh, lvl_ah) if (bPDH and bAH) else (lvl_pdh if bPDH else lvl_ah)
        if bPDH:
            lvl_pdh = None
        if bAH:
            lvl_ah = None
        newPendS = breachS and not pendS and not armS
        oldArmS = armS
        if newPendS:
            pLvlS, pBarS, pExtS = brS, i, b["h"]
        elif pendS:
            pExtS = max(pExtS, b["h"])
        pendNowS = pendS or newPendS
        reclS = pendNowS and b["c"] < pLvlS
        doArmS = reclS and last_sl is not None and last_sl < b["c"]
        timeoutS = pendNowS and not reclS and i - pBarS >= reclaim
        pendS = False if (reclS or timeoutS) else pendNowS
        killS = oldArmS and (b["c"] > swS or i - armBarS > max_bars)
        if doArmS:
            extS, swS, chS, armBarS = pExtS, pLvlS, last_sl, i
        elif oldArmS:
            extS = max(extS, b["h"])
        armS = True if doArmS else (False if killS else armS)

        # 5) CHoCH
        sigL = armL and b["c"] > chL
        sigS = armS and b["c"] < chS
        if sigL:
            armL = False
        if sigS:
            armS = False
        if sigL and sigS:
            sigL = sigS = False

        # 6) Einstieg
        for is_sig, d, ext in ((sigL, 1, extL), (sigS, -1, extS)):
            if not is_sig:
                continue
            sl = ext - d * cfg["stop_buffer_pips"] * pip
            dist = (b["c"] - sl) * d
            stop_pips = dist / pip
            tp = b["c"] + d * cfg["target_r"] * dist
            ema = ema_for_date(dt.date())
            bias_ok = (not cfg["use_bias"]) or (ema is not None and (b["c"] - ema) * d > 0)
            why = None
            if not in_entry:
                why = "ausserhalb Einstiegsfenster"
            elif pos is not None:
                why = "Position offen"
            elif trades_today >= cfg["max_trades_per_day"]:
                why = "Tageslimit"
            elif not bias_ok:
                why = "gegen Daily-Bias"
            elif not (cfg["min_stop_pips"] <= stop_pips <= cfg["max_stop_pips"]):
                why = "Stop %.1f Pips ausserhalb Limit" % stop_pips
            sig = dict(t=b["t"], dir=d, entry=b["c"], sl=sl, tp=tp, dist=dist,
                       stop_pips=stop_pips, taken=why is None, why=why)
            signals.append(sig)
            if why is None:
                pos = dict(t=b["t"], dir=d, entry=b["c"], sl=sl, tp=tp, dist=dist,
                           stop_pips=stop_pips)
                trades_today += 1
    return signals, trades


# ----------------------------------------------------------------- Auswertung
def stats(trades):
    n = len(trades)
    s = dict(n=n, tp=0, sl=0, eod=0, wins=0, avg_r=0.0, pf=None, max_dd=0.0, max_streak=0)
    if n == 0:
        return s
    gw = gl = cum = peak = 0.0
    streak = 0
    for t in trades:
        key = t["reason"].lower()
        s[key] = s.get(key, 0) + 1
        r = t["r"]
        if r > 0:
            s["wins"] += 1
            gw += r
            streak = 0
        else:
            gl -= r
            streak += 1
            s["max_streak"] = max(s["max_streak"], streak)
        cum += r
        peak = max(peak, cum)
        s["max_dd"] = max(s["max_dd"], peak - cum)
    s["avg_r"] = cum / n
    s["pf"] = gw / gl if gl > 0 else float("inf")
    return s


def verdict(s):
    if s["n"] < 30:
        return "Zu wenig Trades fuer ein Urteil"
    if s["avg_r"] > 0.15:
        return "Vorteil erkennbar"
    if s["avg_r"] > 0:
        return "Knapp positiv - Muenzwurf-Naehe"
    return "Kein Vorteil"


def pct(a, n):
    return "%.1f %%" % (100.0 * a / n) if n else "-"


def monte_carlo(rs, cfg):
    """Zieht die naechsten N Trades zufaellig (mit Zuruecklegen) aus deinen
    echten Ergebnissen - 10.000 Mal."""
    if len(rs) < 5:
        return None
    rnd = random.Random(cfg["mc_seed"])
    runs, k = cfg["mc_runs"], cfg["mc_trades"]
    finals, dds, streak5, neg = [], [], 0, 0
    for _ in range(runs):
        cum = peak = dd = 0.0
        st = best = 0
        for _ in range(k):
            r = rs[rnd.randrange(len(rs))]
            cum += r
            peak = max(peak, cum)
            dd = max(dd, peak - cum)
            st = st + 1 if r <= 0 else 0
            best = max(best, st)
        finals.append(cum)
        dds.append(dd)
        streak5 += best >= 5
        neg += cum < 0
    finals.sort()
    dds.sort()
    q = lambda arr, p: arr[min(len(arr) - 1, int(p * len(arr)))]
    return dict(k=k, runs=runs, p5=q(finals, 0.05), med=q(finals, 0.5), p95=q(finals, 0.95),
                dd_med=q(dds, 0.5), dd_95=q(dds, 0.95), p_neg=neg / runs, p_streak5=streak5 / runs)


def format_report(s, mc, cfg, title):
    rp = cfg["risk_pct"]
    out = [title,
           "Trades: %d" % s["n"],
           "Ziel zuerst: %d (%s) | Stop zuerst: %d (%s) | Session-Ende: %d (%s)" % (
               s["tp"], pct(s["tp"], s["n"]), s["sl"], pct(s["sl"], s["n"]),
               s["eod"], pct(s["eod"], s["n"]))]
    if s["n"]:
        pf = "inf" if s["pf"] == float("inf") else "%.2f" % s["pf"]
        out += ["Trefferquote: %s | Erwartung: %+.2f R pro Trade | Profit-Faktor: %s" % (
                    pct(s["wins"], s["n"]), s["avg_r"], pf),
                "Max. Drawdown: %.1f R | Max. Verlustserie: %d" % (s["max_dd"], s["max_streak"])]
    out.append("Urteil: " + verdict(s))
    if mc:
        out += ["",
                "Time Machine - %d Simulationen der naechsten %d Trades (%.1f %% Risiko):" % (
                    mc["runs"], mc["k"], rp),
                "  Ergebnis: schlecht %+.1f R | typisch %+.1f R | gut %+.1f R" % (
                    mc["p5"], mc["med"], mc["p95"]),
                "  = ca. %+.0f %% / %+.0f %% / %+.0f %% Konto" % (
                    mc["p5"] * rp, mc["med"] * rp, mc["p95"] * rp),
                "  Drawdown: typisch %.1f R, schlimmster Fall (95 %%) %.1f R" % (
                    mc["dd_med"], mc["dd_95"]),
                "  Chance im Minus zu enden: %.0f %% | 5+ Verluste am Stueck: %.0f %%" % (
                    mc["p_neg"] * 100, mc["p_streak5"] * 100)]
    return "\n".join(out)


# ----------------------------------------------------------------- Lotgroesse
def lot_size(stop_pips, cfg, price, eurusd=None):
    """Fuer Paare mit USD als Kurswaehrung (EURUSD, GBPUSD, AUDUSD, NZDUSD).
    EUR-Konto: Pip-Wert und Margin werden mit dem EURUSD-Kurs umgerechnet."""
    risk_cash = cfg["account_balance"] * cfg["risk_pct"] / 100.0
    usd = cfg["account_currency"].upper() == "USD"
    eurusd = eurusd or price
    pip_val = 10.0 if usd else 10.0 / eurusd            # Wert von 1 Pip bei 1,00 Lot in Kontowaehrung
    lots = math.floor(risk_cash / (stop_pips * pip_val) * 100 + 1e-9) / 100.0
    margin = lots * 100000 * price / (1.0 if usd else eurusd) / cfg["leverage"]
    return dict(lots=lots, risk_cash=risk_cash, real_risk=lots * stop_pips * pip_val,
                margin=margin, cur=cfg["account_currency"].upper())


def format_lots(ls):
    if ls["lots"] < 0.01:
        return "Lotgroesse: unter 0,01 - Stop zu weit fuer 1 %% Risiko (Budget %.2f %s)" % (
            ls["risk_cash"], ls["cur"])
    return "Lotgroesse: %.2f Lot | Risiko %.2f %s (Budget %.2f) | Margin ca. %.2f %s" % (
        ls["lots"], ls["real_risk"], ls["cur"], ls["risk_cash"], ls["margin"], ls["cur"])


# ----------------------------------------------------------------- News & Telegram
def news_near(t_epoch, cfg):
    try:
        events = http_get_json("https://nfs.faireconomy.media/ff_calendar_thisweek.json")
    except Exception:
        return None
    hits = []
    for e in events:
        if e.get("impact") != "High" or e.get("country") not in ("USD", "EUR"):
            continue
        try:
            et = datetime.fromisoformat(e["date"])
        except Exception:
            continue
        if abs(et.timestamp() - t_epoch) <= cfg["news_window_min"] * 60:
            hits.append("%s %s %s" % (et.astimezone(BERLIN).strftime("%H:%M"),
                                      e["country"], e.get("title", "")))
    return hits


def telegram(cfg, text):
    print(text + "\n")
    if not cfg["telegram_token"] or not cfg["telegram_chat_id"]:
        return
    data = urllib.parse.urlencode({"chat_id": cfg["telegram_chat_id"], "text": text}).encode()
    url = "https://api.telegram.org/bot%s/sendMessage" % cfg["telegram_token"]
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=20)
    except Exception as e:
        print("Telegram-Fehler:", e)


# ----------------------------------------------------------------- Befehle
def cmd_backtest(cfg):
    bars, ema = load_market(cfg)
    first = datetime.fromtimestamp(bars[0]["t"], BERLIN).strftime("%d.%m.%Y")
    last = datetime.fromtimestamp(bars[-1]["t"], BERLIN).strftime("%d.%m.%Y %H:%M")
    _, trades = run_engine(bars, ema, cfg)
    s = stats(trades)
    mc = monte_carlo([t["r"] for t in trades], cfg)
    print(format_report(s, mc, cfg, "EURUSD 5m | SMC Key-Level-Sweep + CHoCH | %s - %s" % (first, last)))
    for d, name in ((1, "Long"), (-1, "Short")):
        sd = stats([t for t in trades if t["dir"] == d])
        print("%s: %d Trades, Trefferquote %s, Erwartung %+.2f R" % (
            name, sd["n"], pct(sd["wins"], sd["n"]), sd["avg_r"]))
    print("\nHinweis: Yahoo-Daten sind Richtwerte, nicht der BlackBull-Feed.")


def market_closed(now_b):
    wd, m = now_b.weekday(), now_b.hour * 60 + now_b.minute
    return wd == 5 or (wd == 6 and m < 23 * 60) or (wd == 4 and m >= 23 * 60)


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"sent": [], "eod_sent": "", "signal_days": []}


def save_state(st):
    st["sent"] = st["sent"][-200:]
    st["signal_days"] = st["signal_days"][-30:]
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f)


def cmd_live(cfg):
    st = load_state()
    report = None
    last_bt = 0.0
    telegram(cfg, "Forex-Trader gestartet: EURUSD 5m, SMC Key-Level-Sweep + CHoCH. Nur Alarme, keine Orders.")
    while True:
        try:
            now = time.time()
            nb = datetime.now(BERLIN)
            if market_closed(nb):
                time.sleep(600)
                continue
            if now - last_bt > 6 * 3600:
                bars60, ema = load_market(cfg)
                _, tr = run_engine(bars60, ema, cfg)
                s = stats(tr)
                report = (s, monte_carlo([t["r"] for t in tr], cfg))
                last_bt = now
            bars = [b for b in yahoo_bars(cfg["symbol"], "5m", "5d") if b["t"] + 300 <= now]
            if bars:
                signals, _ = run_engine(bars, ema, cfg)
                for sg in signals:
                    key = "%d_%d" % (sg["t"], sg["dir"])
                    if sg["t"] != bars[-1]["t"] or not sg["taken"] or key in st["sent"]:
                        continue
                    side = "LONG" if sg["dir"] == 1 else "SHORT"
                    tb = datetime.fromtimestamp(sg["t"] + 300, BERLIN).strftime("%H:%M")
                    lines = ["EURUSD %s (CHoCH nach Key-Level-Sweep, Kerze bis %s)" % (side, tb),
                             "Entry %.5f | SL %.5f | TP %.5f (%.1fR)" % (
                                 sg["entry"], sg["sl"], sg["tp"], cfg["target_r"]),
                             "Stop: %.1f Pips" % sg["stop_pips"],
                             format_lots(lot_size(sg["stop_pips"], cfg, sg["entry"]))]
                    news = news_near(sg["t"], cfg)
                    if news is None:
                        lines.append("News: Kalender nicht erreichbar - selbst pruefen!")
                    elif news:
                        lines.append("ACHTUNG News +-%d min: %s" % (
                            cfg["news_window_min"], "; ".join(news)))
                    if report:
                        s, mc = report
                        lines.append("Historie: %d Trades, Treffer %s, Erwartung %+.2f R - %s" % (
                            s["n"], pct(s["wins"], s["n"]), s["avg_r"], verdict(s)))
                        if mc:
                            lines.append("Naechste %d Trades: typisch %+.1f R, Minus-Chance %.0f %%" % (
                                mc["k"], mc["med"], mc["p_neg"] * 100))
                    lines.append("Spaetestens %s Uhr schliessen. Du entscheidest." % cfg["flat_time"])
                    telegram(cfg, "\n".join(lines))
                    st["sent"].append(key)
                    st["signal_days"].append(nb.date().isoformat())
                    save_state(st)
            today = nb.date().isoformat()
            if (nb.hour * 60 + nb.minute >= hhmm(cfg["flat_time"]) and st["eod_sent"] != today
                    and today in st["signal_days"]):
                telegram(cfg, "%s Uhr: Alle EURUSD-Positionen schliessen - kein Trade ueber Nacht."
                         % cfg["flat_time"])
                st["eod_sent"] = today
                save_state(st)
        except Exception as e:
            print(datetime.now(BERLIN).strftime("%H:%M:%S"), "Fehler:", e)
        time.sleep(60)


def cmd_size(cfg, args):
    if not args:
        print("Beispiel: python forex_trader.py size 8.5   (optional Preis: size 8.5 1.0850)")
        return
    stop = float(args[0].replace(",", "."))
    if len(args) > 1:
        price = float(args[1].replace(",", "."))
    else:
        try:
            price = yahoo_bars(cfg["symbol"], "5m", "1d")[-1]["c"]
        except Exception:
            print("Kurs nicht abrufbar - bitte mitgeben: size %s 1.0850" % args[0])
            return
    print("Stop %.1f Pips @ %.5f -> %s" % (stop, price, format_lots(lot_size(stop, cfg, price))))


# ----------------------------------------------------------------- Mehrere Paare
# Spreads sind GESCHAETZTE Standardkonto-Spreads in Pips (kein BlackBull-Wert).
PAIRS = [
    ("EURUSD", ["EURUSD=X"], 0.0001, 1.0),
    ("GBPUSD", ["GBPUSD=X"], 0.0001, 1.3),
    ("AUDUSD", ["AUDUSD=X"], 0.0001, 1.2),
    ("NZDUSD", ["NZDUSD=X"], 0.0001, 1.5),
    ("USDCHF", ["CHF=X", "USDCHF=X"], 0.0001, 1.5),
    ("USDCAD", ["CAD=X", "USDCAD=X"], 0.0001, 1.5),
    ("EURGBP", ["EURGBP=X"], 0.0001, 1.3),
    ("USDJPY", ["JPY=X", "USDJPY=X"], 0.01, 1.2),
    ("EURJPY", ["EURJPY=X"], 0.01, 1.6),
    ("GBPJPY", ["GBPJPY=X"], 0.01, 2.2),
]


def _load_pair(symbols, cfg):
    last_err = None
    for sym in symbols:
        try:
            return load_market(dict(cfg, symbol=sym))
        except Exception as e:
            last_err = e
    raise last_err


def bootstrap_ci(rs, runs=5000, seed=19):
    """90-%-Spanne des durchschnittlichen R (Bootstrap)."""
    if len(rs) < 2:
        return None
    rnd = random.Random(seed)
    n = len(rs)
    means = sorted(sum(rs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(runs))
    return means[int(0.05 * runs)], means[int(0.95 * runs)]


def cmd_multi(cfg):
    print("Gleiche Regeln auf %d Paaren, je ~60 Tage 5m (Yahoo). Laedt..." % len(PAIRS))
    data = {}
    for name, syms, pip, spread in PAIRS:
        try:
            data[name] = (_load_pair(syms, cfg), pip, spread)
            print("  %s ok" % name)
        except Exception as e:
            print("  %s FEHLER: %s" % (name, e))
        time.sleep(1)
    for title, bias in (("MIT Daily-Bias", True), ("OHNE Daily-Bias", False)):
        print("\n=== %s ===" % title)
        print("Paar    Signale Trades  Treffer  Erwartung")
        pooled, pos_pairs, traded_pairs = [], 0, 0
        for name, ((bars, ema), pip, spread) in data.items():
            c = dict(cfg, pip=pip, spread_pips=spread, use_bias=bias)
            sig, tr = run_engine(bars, ema, c)
            s = stats(tr)
            pooled += [t["r"] for t in tr]
            if s["n"]:
                traded_pairs += 1
                pos_pairs += s["avg_r"] > 0
            print("%-7s %7d %6d  %7s  %+.2f R" % (name, len(sig), s["n"], pct(s["wins"], s["n"]), s["avg_r"]))
        n = len(pooled)
        if not n:
            print("Keine Trades.")
            continue
        wins = sum(1 for r in pooled if r > 0)
        gw = sum(r for r in pooled if r > 0)
        gl = -sum(r for r in pooled if r <= 0)
        avg = sum(pooled) / n
        ci = bootstrap_ci(pooled)
        print("GESAMT: %d Trades | Treffer %s | Erwartung %+.2f R | Profit-Faktor %s" % (
            n, pct(wins, n), avg, "%.2f" % (gw / gl) if gl > 0 else "inf"))
        if ci:
            print("90-%%-Spanne der Erwartung: %+.2f bis %+.2f R" % ci)
        print("Paare im Plus: %d von %d" % (pos_pairs, traded_pairs))
        edge = n >= 30 and avg > 0.15 and ci and ci[0] > 0 and pos_pairs * 2 > traded_pairs
        if n < 30:
            v = "Zu wenig Trades - kein Urteil moeglich"
        elif edge:
            v = "VORTEIL: positiv, Spanne ueber 0, Mehrheit der Paare im Plus"
        else:
            v = "KEIN belastbarer Vorteil"
        print("Urteil: " + v)
    print("\nVorab festgelegte Regel fuer 'Vorteil': mind. 30 Trades, Erwartung > +0,15 R,")
    print("untere Grenze der 90-%-Spanne > 0 und mehr als die Haelfte der Paare im Plus.")
    print("Spreads je Paar sind geschaetzt. Yahoo-Daten sind Richtwerte.")


# ----------------------------------------------------------------- 4h-Orderblock + 5m-CHoCH
OB_DEFAULTS = {
    "ob_pivot_len": 3,          # Swing-Laenge auf 4h
    "ob_keep": 5,               # aktive OBs je Richtung (auch als Ziel-Zonen)
    "daily_ema_len": 20,
    "daily_pivot_len": 2,
    "adr_len": 14,
    "adr_max": 0.70,            # kein Trade ab 70 % verbrauchter ADR
    "ob_max_stop_pips": 100.0,
    "htf_hours": 4,             # Bias + OB auf 4h (oder 1h)
    "htf_ema_len": 20,          # EMA 20 auf dem hoeheren Timeframe
    "htf_use_ema": True,
    "entry_interval": "15m",    # CHoCH-Einstieg auf 15 Minuten
    "ob_max_bars": 16,          # max. 15m-Kerzen vom OB-Antippen bis CHoCH (4 Std.)
}


def build_daily_lookup(daily, ema_len, adr_len, piv):
    """Pro Handelstag D: (EMA, Swing-Bias, ADR) aus den Tagen VOR D."""
    alpha = 2.0 / (ema_len + 1)
    dates, vals = [], []
    ema = None
    sh = sl = None
    bias = 0
    H = [b["h"] for b in daily]
    Lo = [b["l"] for b in daily]
    for k, b in enumerate(daily):
        ema = b["c"] if ema is None else alpha * b["c"] + (1 - alpha) * ema
        c = k - piv
        if c - piv >= 0:
            if H[c] > max(H[c - piv:c]) and H[c] >= max(H[c + 1:k + 1]):
                sh = H[c]
            if Lo[c] < min(Lo[c - piv:c]) and Lo[c] <= min(Lo[c + 1:k + 1]):
                sl = Lo[c]
        if sh is not None and b["c"] > sh:
            bias, sh = 1, None
        elif sl is not None and b["c"] < sl:
            bias, sl = -1, None
        rng = [daily[j]["h"] - daily[j]["l"] for j in range(max(0, k - adr_len + 1), k + 1)]
        adr = sum(rng) / len(rng)
        d = datetime.fromtimestamp(b["t"], LONDON).date()
        if dates and dates[-1] == d:
            vals[-1] = (ema, bias, adr)
        else:
            dates.append(d)
            vals.append((ema, bias, adr))

    def lookup(d):
        i = bisect.bisect_left(dates, d) - 1
        return vals[i] if i >= 0 else None

    return lookup


def load_market_ob(cfg, rng="60d"):
    c = dict(OB_DEFAULTS, **cfg)
    step = 900 if c["entry_interval"] == "15m" else 300
    bars = yahoo_bars(c["symbol"], c["entry_interval"], rng)
    now = time.time()
    bars = [b for b in bars if b["t"] + step <= now]
    daily = yahoo_bars(c["symbol"], "1d", "2y")
    return bars, build_daily_lookup(daily, c["daily_ema_len"], c["adr_len"], c["daily_pivot_len"])


def bucket_htf(t, hours):
    """HTF-Kerzen ab Forex-Tagesbeginn 23:00 Berlin (4h: 23-03, 03-07, 07-11, 11-15, 15-19, 19-23)."""
    dt = datetime.fromtimestamp(t, BERLIN)
    fx = datetime.fromtimestamp(t + 3600, BERLIN).date()
    return fx, ((dt.hour - 23) % 24) // hours


def run_engine_ob(bars, daily_for_date, cfg):
    """HTF (4h/1h): Bias = Schluss vs. EMA 20 UND letzter Strukturbruch; OB aus dem Bruch.
    Einstieg (15m): Preis tippt HTF-OB an -> CHoCH -> Einstieg zum Schluss.
    Stop hinter dem 15m-OB, der den CHoCH ausgeloest hat (tiefstes Tief zwischen gebrochenem
    15m-Swing und CHoCH); Ziel = naechste gegensaetzliche, unberuehrte HTF-Zone; kein Trade ab ADR-Limit."""
    cfg = dict(OB_DEFAULTS, **cfg)
    L = cfg["pivot_len"]
    L4 = cfg["ob_pivot_len"]
    pip = cfg["pip"]
    max_bars = cfg["ob_max_bars"]
    hh = cfg["htf_hours"]
    alpha = 2.0 / (cfg["htf_ema_len"] + 1)
    es, ee, ft = hhmm(cfg["entry_start"]), hhmm(cfg["entry_end"]), hhmm(cfg["flat_time"])
    H = [b["h"] for b in bars]
    Lo = [b["l"] for b in bars]

    htf_ema = None
    htf_close = None
    htf_bias = 0                          # +1 nach bullischem, -1 nach baerischem HTF-Bruch
    H4, L4s, C4 = [], [], []
    cur_key, cur4 = None, None
    sh4 = sl4 = None                      # (Wert, Index) ungebrochener 4h-Swing
    ph4, pl4 = [], []                     # bestaetigte 4h-Swings (fuer Ziele)
    obs_bull, obs_bear = [], []

    last_sh = last_sl = None
    last_sh_i = last_sl_i = 0
    chIdxL = chIdxS = 0
    day_hi = day_lo = None
    prev_fx = None
    armL = armS = False
    obL = obS = None
    chL = chS = None
    armBarL = armBarS = 0
    pos = None
    trades, signals = [], []
    cur_day, trades_today = None, 0

    for i, b in enumerate(bars):
        dt = datetime.fromtimestamp(b["t"], BERLIN)
        mins = dt.hour * 60 + dt.minute
        if dt.date() != cur_day:
            cur_day, trades_today = dt.date(), 0
        in_entry = es <= mins < ee
        in_flat = mins >= ft
        fx = datetime.fromtimestamp(b["t"] + 3600, BERLIN).day
        new_day = fx != prev_fx
        prev_fx = fx

        # 4h-Kerze abschliessen, sobald die naechste beginnt (kein Blick in die Zukunft)
        key = bucket_htf(b["t"], hh)
        if key != cur_key:
            if cur4 is not None:
                H4.append(cur4["h"]); L4s.append(cur4["l"]); C4.append(cur4["c"])
                htf_close = cur4["c"]
                htf_ema = htf_close if htf_ema is None else alpha * htf_close + (1 - alpha) * htf_ema
                j = len(H4) - 1
                c = j - L4
                if c - L4 >= 0:
                    if H4[c] > max(H4[c - L4:c]) and H4[c] >= max(H4[c + 1:j + 1]):
                        sh4 = (H4[c], c)
                        ph4.append(H4[c])
                    if L4s[c] < min(L4s[c - L4:c]) and L4s[c] <= min(L4s[c + 1:j + 1]):
                        sl4 = (L4s[c], c)
                        pl4.append(L4s[c])
                if sh4 is not None and C4[j] > sh4[0]:          # bullischer 4h-Bruch
                    k = min(range(sh4[1], j), key=lambda x: L4s[x])
                    obs_bull = (obs_bull + [dict(top=H4[k], bot=L4s[k], ext=max(H4[k:j + 1]))])[-cfg["ob_keep"]:]
                    sh4 = None
                    htf_bias = 1
                if sl4 is not None and C4[j] < sl4[0]:          # baerischer 4h-Bruch
                    k = max(range(sl4[1], j), key=lambda x: H4[x])
                    obs_bear = (obs_bear + [dict(top=H4[k], bot=L4s[k], ext=min(L4s[k:j + 1]))])[-cfg["ob_keep"]:]
                    sl4 = None
                    htf_bias = -1
            cur_key, cur4 = key, dict(h=b["h"], l=b["l"], c=b["c"])
        else:
            cur4["h"] = max(cur4["h"], b["h"]); cur4["l"] = min(cur4["l"], b["l"]); cur4["c"] = b["c"]

        # 1) offene Position
        if pos is not None:
            d = pos["dir"]
            fav = (b["h"] - pos["entry"]) if d == 1 else (pos["entry"] - b["l"])
            pos["mfe"] = max(pos.get("mfe", 0.0), fav / pos["dist"])
            px = reason = None
            if d == 1:
                if b["o"] <= pos["sl"]:
                    px, reason = b["o"], "SL"
                elif b["o"] >= pos["tp"]:
                    px, reason = b["o"], "TP"
                elif b["l"] <= pos["sl"]:
                    px, reason = pos["sl"], "SL"
                elif b["h"] >= pos["tp"]:
                    px, reason = pos["tp"], "TP"
            else:
                if b["o"] >= pos["sl"]:
                    px, reason = b["o"], "SL"
                elif b["o"] <= pos["tp"]:
                    px, reason = b["o"], "TP"
                elif b["h"] >= pos["sl"]:
                    px, reason = pos["sl"], "SL"
                elif b["l"] <= pos["tp"]:
                    px, reason = pos["tp"], "TP"
            if reason is None and in_flat:
                px, reason = b["c"], "EOD"
            if reason:
                gross = (px - pos["entry"]) * d / pos["dist"]
                r = gross - cfg["spread_pips"] * pip / pos["dist"]
                trades.append(dict(pos, exit=px, exit_t=b["t"], reason=reason, r=r))
                pos = None

        # Tagesrange fuer ADR
        day_hi = b["h"] if new_day else max(day_hi, b["h"])
        day_lo = b["l"] if new_day else min(day_lo, b["l"])

        # 5m-Swings fuer den CHoCH
        c = i - L
        if c - L >= 0:
            if H[c] > max(H[c - L:c]) and H[c] >= max(H[c + 1:i + 1]):
                last_sh, last_sh_i = H[c], c
            if Lo[c] < min(Lo[c - L:c]) and Lo[c] <= min(Lo[c + 1:i + 1]):
                last_sl, last_sl_i = Lo[c], c

        # OB ungueltig, wenn eine Kerze dahinter schliesst
        obs_bull = [o for o in obs_bull if b["c"] >= o["bot"]]
        obs_bear = [o for o in obs_bear if b["c"] <= o["top"]]
        for o in obs_bull:                       # Impuls-Hoch seit dem Bruch = spaeteres Ziel
            o["ext"] = max(o["ext"], b["h"])
        for o in obs_bear:
            o["ext"] = min(o["ext"], b["l"])

        # Long: OB angetippt -> auf CHoCH warten
        was = armL
        if armL and (b["c"] < obL["bot"] or i - armBarL > max_bars):
            armL = False
        if not was:
            taps = [o for o in obs_bull if b["l"] <= o["top"]]
            if taps:
                for o in taps:
                    obs_bull.remove(o)                   # OB gilt nach dem ersten Antippen als benutzt
                if last_sh is not None and last_sh > b["c"]:
                    armL, obL, chL, chIdxL, armBarL = True, taps[-1], last_sh, last_sh_i, i
        # Short
        was = armS
        if armS and (b["c"] > obS["top"] or i - armBarS > max_bars):
            armS = False
        if not was:
            taps = [o for o in obs_bear if b["h"] >= o["bot"]]
            if taps:
                for o in taps:
                    obs_bear.remove(o)
                if last_sl is not None and last_sl < b["c"]:
                    armS, obS, chS, chIdxS, armBarS = True, taps[-1], last_sl, last_sl_i, i

        sigL = armL and b["c"] > chL
        sigS = armS and b["c"] < chS
        if sigL:
            armL = False
        if sigS:
            armS = False
        if sigL and sigS:
            sigL = sigS = False

        for is_sig, d, ob in ((sigL, 1, obL), (sigS, -1, obS)):
            if not is_sig:
                continue
            entry = b["c"]
            if d == 1:                           # 15m-OB: tiefstes Tief vom gebrochenen Swing bis zum CHoCH
                sl = min(Lo[chIdxL:i + 1]) - cfg["stop_buffer_pips"] * pip
            else:
                sl = max(H[chIdxS:i + 1]) + cfg["stop_buffer_pips"] * pip
            dist = (entry - sl) * d
            stop_pips = dist / pip
            if d == 1:                           # Ziel: naechste gegensaetzliche HTF-Zone
                zs = [o["bot"] for o in obs_bear if o["bot"] > entry]
                tp = min(zs) if zs else None
            else:
                zs = [o["top"] for o in obs_bull if o["top"] < entry]
                tp = max(zs) if zs else None
            dl = daily_for_date(dt.date())
            why = None
            if not in_entry:
                why = "ausserhalb Einstiegsfenster"
            elif pos is not None:
                why = "Position offen"
            elif trades_today >= cfg["max_trades_per_day"]:
                why = "Tageslimit"
            elif htf_ema is None or htf_bias != d or (cfg["htf_use_ema"] and (htf_close - htf_ema) * d <= 0):
                why = "gegen HTF-Bias (EMA + Struktur)"
            elif dl is None or dl[2] <= 0 or (day_hi - day_lo) / dl[2] >= cfg["adr_max"]:
                why = "ADR-Limit erreicht"
            elif tp is None:
                why = "keine HTF-Zone als Ziel"
            elif not (cfg["min_stop_pips"] <= stop_pips <= cfg["ob_max_stop_pips"]):
                why = "Stop %.1f Pips ausserhalb Limit" % stop_pips
            if why is None and cfg.get("tp_mode") == "fixed":        # Variante: festes Ziel in R
                tp = entry + d * cfg["tp_r"] * dist
            rr = (tp - entry) * d / dist if (tp is not None and dist > 0) else None
            signals.append(dict(t=b["t"], dir=d, entry=entry, sl=sl, tp=tp, dist=dist,
                                stop_pips=stop_pips, rr=rr, taken=why is None, why=why))
            if why is None:
                pos = dict(t=b["t"], dir=d, entry=entry, sl=sl, tp=tp, dist=dist,
                           stop_pips=stop_pips, rr=rr, mfe=0.0, spread_r=cfg["spread_pips"] * pip / dist)
                trades_today += 1
    return signals, trades


def cmd_ob(cfg):
    from collections import Counter
    cfg = dict(OB_DEFAULTS, **cfg)
    bars, dl = load_market_ob(cfg)
    first = datetime.fromtimestamp(bars[0]["t"], BERLIN).strftime("%d.%m.%Y")
    last = datetime.fromtimestamp(bars[-1]["t"], BERLIN).strftime("%d.%m.%Y %H:%M")
    for hh in (4, 1):
        c = dict(cfg, htf_hours=hh)
        sig, tr = run_engine_ob(bars, dl, c)
        s = stats(tr)
        print("\n=== EURUSD | %dh-Bias + %dh-OB, 15m-CHoCH | %s - %s ===" % (hh, hh, first, last))
        print(format_report(s, monte_carlo([t["r"] for t in tr], c), c, "").lstrip("\n"))
        rrs = [t["rr"] for t in tr if t.get("rr")]
        if rrs:
            print("Durchschnittliches Chance-Risiko (Ziel/Stop): %.2f" % (sum(rrs) / len(rrs)))
        print("CHoCH-Signale nach OB-Antippen: %d" % len(sig))
        for k, v in Counter(x["why"] or "GENOMMEN" for x in sig).most_common():
            print("  %s: %d" % (k, v))


def cmd_obmulti(cfg):
    cfg = dict(OB_DEFAULTS, **cfg)
    print("HTF-Bias + OB, 15m-CHoCH auf %d Paaren, je ~60 Tage (Yahoo). Laedt..." % len(PAIRS))
    data = {}
    for name, syms, pip, spread in PAIRS:
        err = None
        for sym in syms:
            try:
                data[name] = (load_market_ob(dict(cfg, symbol=sym)), pip, spread)
                print("  %s ok" % name)
                break
            except Exception as e:
                err = e
        if name not in data:
            print("  %s FEHLER: %s" % (name, err))
        time.sleep(1)
    for hh in (4, 1):
        pooled, pos_pairs, traded_pairs, rrs, rows = [], 0, 0, [], []
        for name, ((bars, dl), pip, spread) in data.items():
            sig, tr = run_engine_ob(bars, dl, dict(cfg, pip=pip, spread_pips=spread, htf_hours=hh))
            s = stats(tr)
            pooled += [t["r"] for t in tr]
            rrs += [t["rr"] for t in tr if t.get("rr")]
            if s["n"]:
                traded_pairs += 1
                pos_pairs += s["avg_r"] > 0
            rows.append("%-7s %7d %6d  %7s  %+.2f R" % (name, len(sig), s["n"], pct(s["wins"], s["n"]), s["avg_r"]))
        print("\n=== %dh-Bias + %dh-OB, 15m-CHoCH ===" % (hh, hh))
        print("Paar    Signale Trades  Treffer  Erwartung")
        print("\n".join(rows))
        n = len(pooled)
        if not n:
            print("Keine Trades.")
            continue
        wins = sum(1 for r in pooled if r > 0)
        gw = sum(r for r in pooled if r > 0)
        gl = -sum(r for r in pooled if r <= 0)
        avg = sum(pooled) / n
        ci = bootstrap_ci(pooled)
        print("GESAMT: %d Trades | Treffer %s | Erwartung %+.2f R | Profit-Faktor %s" % (
            n, pct(wins, n), avg, "%.2f" % (gw / gl) if gl > 0 else "inf"))
        if rrs:
            print("Durchschnittliches Chance-Risiko (Ziel/Stop): %.2f" % (sum(rrs) / len(rrs)))
        if ci:
            print("90-%%-Spanne der Erwartung: %+.2f bis %+.2f R" % ci)
        print("Paare im Plus: %d von %d" % (pos_pairs, traded_pairs))
        if n < 30:
            v = "Zu wenig Trades - kein Urteil moeglich"
        elif avg > 0.15 and ci and ci[0] > 0 and pos_pairs * 2 > traded_pairs:
            v = "VORTEIL: positiv, Spanne ueber 0, Mehrheit der Paare im Plus"
        else:
            v = "KEIN belastbarer Vorteil"
        print("Urteil: " + v)
    print("\nRegel fuer 'Vorteil' wie vorher: mind. 30 Trades, Erwartung > +0,15 R,")
    print("untere Grenze der 90-%-Spanne > 0, mehr als die Haelfte der Paare im Plus.")


def _expand4h(spec, o, start_t, step=900, segs=(5, 5, 6)):
    """Eine 4h-Kerze (h, l, c) als 16 Fuenfzehn-Minuten-Kerzen: o -> Extrem -> Extrem -> c."""
    h, l, c = spec
    pts = [o, l, h, c] if c >= o else [o, h, l, c]
    bars, t, prev = [], start_t, o
    for seg in range(3):
        a, z = pts[seg], pts[seg + 1]
        for k in range(1, segs[seg] + 1):
            p = a + (z - a) * k / segs[seg]
            bars.append({"t": t, "o": prev, "h": max(prev, p), "l": min(prev, p), "c": p})
            prev, t = p, t + step
    return bars, prev, t


def selftest_ob(check):
    prefix = [(1.1110, 1.1090, 1.1100), (1.1105, 1.1085, 1.1090), (1.1095, 1.1075, 1.1080),
              (1.1085, 1.1060, 1.1070), (1.1090, 1.1065, 1.1085), (1.1098, 1.1078, 1.1090),
              (1.1092, 1.1070, 1.1075), (1.1080, 1.1050, 1.1055), (1.1058, 1.1010, 1.1015),
              (1.1020, 1.0998, 1.1000)]           # baerischer 4h-Bruch -> Zone 1.1078-1.1098
    specs = [(1.1010, 1.0995, 1.1005), (1.1020, 1.1003, 1.1015), (1.1030, 1.1012, 1.1025),
             (1.1060, 1.1020, 1.1040), (1.1045, 1.1010, 1.1015), (1.1020, 1.0990, 1.1000),
             (1.1030, 1.0995, 1.1025), (1.1050, 1.1020, 1.1045), (1.1075, 1.1040, 1.1070),
             (1.1072, 1.1030, 1.1035)]           # bullischer 4h-Bruch -> OB 1.0990-1.1020
    t = int(datetime(2026, 10, 17, 23, 0, tzinfo=BERLIN).timestamp())
    bars, o = [], 1.1100
    for sp in prefix + specs:
        bb, o, t = _expand4h(sp, o, t)
        bars += bb
    seq = [1.1033, 1.1031, 1.1029, 1.1027, 1.1026, 1.1025, 1.1029, 1.1032, 1.1028, 1.1024,
           1.1021, 1.1019, 1.1017, 1.1018, 1.1022, 1.1026, 1.1029, 1.1031, 1.1032, 1.1036,
           1.1040, 1.1044, 1.1048, 1.1052, 1.1055, 1.1058, 1.1061, 1.1065, 1.1070, 1.1074,
           1.1078] + [1.1070] * 17
    for c in seq:                                        # ab 07:00: 4h-OB antippen + 15m-CHoCH
        bars.append({"t": t, "o": o, "h": max(o, c) + 0.0001, "l": min(o, c) - 0.0001, "c": c})
        o, t = c, t + 900
    cfg = dict(DEFAULTS, htf_use_ema=False)
    good = lambda d: (None, 0, 0.0200)
    sig, tr = run_engine_ob(bars, good, cfg)
    taken = [x for x in sig if x["taken"]]
    check("4h-OB + 15m-CHoCH -> Long", len(taken) == 1 and taken[0]["dir"] == 1)
    check("Entry 1.1036 / Stop 1.1015 hinter 15m-OB / Ziel 4h-Zone 1.1078", taken and
          abs(taken[0]["entry"] - 1.1036) < 1e-9 and abs(taken[0]["sl"] - 1.1015) < 1e-9
          and abs(taken[0]["tp"] - 1.1078) < 1e-9)
    check("Ziel erreicht, R = 42/21 - 1/21", len(tr) == 1 and tr[0]["reason"] == "TP"
          and abs(tr[0]["r"] - (2 - 1 / 21)) < 1e-6)
    mir = [{"t": x["t"], "o": 2.2 - x["o"], "h": 2.2 - x["l"], "l": 2.2 - x["h"], "c": 2.2 - x["c"]} for x in bars]
    sig, tr = run_engine_ob(mir, good, cfg)
    check("Gespiegelt -> Short mit Ziel erreicht", len(tr) == 1 and tr[0]["dir"] == -1 and tr[0]["reason"] == "TP")
    sig, tr = run_engine_ob(bars, good, dict(cfg, htf_use_ema=True, htf_ema_len=2))
    check("Bias: Kurs unter 4h-EMA -> kein Trade", not tr and sig and sig[0]["why"].startswith("gegen HTF-Bias"))
    sig, tr = run_engine_ob(bars, lambda d: (None, 0, 0.0080), cfg)
    check("ADR 59 von 80 Pips (74 %) verbraucht -> kein Trade", not tr and sig and sig[0]["why"] == "ADR-Limit erreicht")
    sig, tr = run_engine_ob(bars, good, dict(cfg, tp_mode="fixed", tp_r=1.0))
    check("Variante A: festes Ziel 1R = 1.1057, R = 1 - 1/21", len(tr) == 1 and abs(tr[0]["tp"] - 1.1057) < 1e-9
          and tr[0]["reason"] == "TP" and abs(tr[0]["r"] - (1 - 1 / 21)) < 1e-6)
    sig, tr = run_engine_ob(bars, good, dict(cfg, tp_mode="fixed", tp_r=1.0, min_stop_pips=25.0))
    check("Variante B: Stop 21 Pips < 25 -> kein Trade", not tr)
    sig, tr = run_engine_ob(bars[len(prefix) * 16:], good, cfg)
    check("Ohne Gegen-Zone -> kein Ziel, kein Trade", not tr and sig and sig[0]["why"] == "keine HTF-Zone als Ziel")

# ----------------------------------------------------------------- Forward-Test (Papier)
FWD_STATE = os.path.join(HERE, "forward_state.json")
JOURNAL = os.path.join(HERE, "journal.csv")
JOURNAL_HEAD = "entry_zeit,paar,richtung,entry,sl,tp,stop_pips,exit_zeit,exit,grund,r\n"


def fwd_load():
    try:
        with open(FWD_STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"start": int(time.time()), "sent": [], "open": {}, "eod_sent": ""}


def fwd_save(st):
    st["sent"] = st["sent"][-500:]
    with open(FWD_STATE, "w", encoding="utf-8") as f:
        json.dump(st, f)


def journal_add(pos, exit_t, exit_px, reason, r):
    new = not os.path.exists(JOURNAL)
    with open(JOURNAL, "a", encoding="utf-8") as f:
        if new:
            f.write(JOURNAL_HEAD)
        f.write("%s,%s,%s,%.5f,%.5f,%.5f,%.1f,%s,%.5f,%s,%.3f\n" % (
            datetime.fromtimestamp(pos["t"], BERLIN).strftime("%Y-%m-%d %H:%M"), pos["pair"],
            "LONG" if pos["dir"] == 1 else "SHORT", pos["entry"], pos["sl"], pos["tp"], pos["stop_pips"],
            datetime.fromtimestamp(exit_t, BERLIN).strftime("%Y-%m-%d %H:%M"), exit_px, reason, r))


def journal_read():
    rows = []
    if not os.path.exists(JOURNAL):
        return rows
    with open(JOURNAL, encoding="utf-8") as f:
        next(f, None)
        for line in f:
            p = line.strip().split(",")
            if len(p) == 11:
                rows.append({"pair": p[1], "reason": p[9], "r": float(p[10])})
    return rows


def check_paper_exit(pos, bars, cfg):
    """Gleiche Ausstiegsregeln wie im Backtest: SL/TP in der Kerze (beides -> SL), sonst Flat-Zeit."""
    ft = hhmm(cfg["flat_time"])
    d = pos["dir"]
    for b in bars:
        if b["t"] <= pos["checked"]:
            continue
        pos["checked"] = b["t"]
        dt = datetime.fromtimestamp(b["t"], BERLIN)
        px = reason = None
        if d == 1:
            if b["o"] <= pos["sl"]:
                px, reason = b["o"], "SL"
            elif b["o"] >= pos["tp"]:
                px, reason = b["o"], "TP"
            elif b["l"] <= pos["sl"]:
                px, reason = pos["sl"], "SL"
            elif b["h"] >= pos["tp"]:
                px, reason = pos["tp"], "TP"
        else:
            if b["o"] >= pos["sl"]:
                px, reason = b["o"], "SL"
            elif b["o"] <= pos["tp"]:
                px, reason = b["o"], "TP"
            elif b["h"] >= pos["sl"]:
                px, reason = pos["sl"], "SL"
            elif b["l"] <= pos["tp"]:
                px, reason = pos["tp"], "TP"
        if reason is None and dt.hour * 60 + dt.minute >= ft:
            px, reason = b["c"], "EOD"
        if reason:
            r = (px - pos["entry"]) * d / pos["dist"] - pos["spread"] * pos["pip"] / pos["dist"]
            return b["t"], px, reason, r
    return None


def cmd_oblive(cfg):
    """Papier-Forward-Test: 1h-Bias + 1h-OB, 15m-CHoCH auf 10 Paaren. Keine Orders."""
    cfg = dict(OB_DEFAULTS, **cfg)
    cfg["htf_hours"] = 1
    st = fwd_load()
    fwd_save(st)
    daily = {}
    telegram(cfg, "Forward-Test gestartet: 1h-Bias + 1h-OB, 15m-CHoCH, %d Paare. Nur Papier, keine Orders.\n"
                  "Regeln sind eingefroren. Journal: journal.csv" % len(PAIRS))
    while True:
        try:
            nb = datetime.now(BERLIN)
            if market_closed(nb):
                time.sleep(600)
                continue
            now = time.time()
            today = nb.date().isoformat()
            for name, syms, pip, spread in PAIRS:
                try:
                    bars = None
                    for sym in syms:
                        try:
                            bars = yahoo_bars(sym, "15m", "10d")
                            break
                        except Exception:
                            continue
                    if not bars:
                        continue
                    bars = [b for b in bars if b["t"] + 900 <= now]
                    if (name not in daily) or daily[name][0] != today:
                        dsym = syms[0]
                        daily[name] = (today, build_daily_lookup(yahoo_bars(dsym, "1d", "1y"),
                                       cfg["daily_ema_len"], cfg["adr_len"], cfg["daily_pivot_len"]))
                    c = dict(cfg, pip=pip, spread_pips=spread)
                    # 1) offene Papier-Position pruefen
                    pos = st["open"].get(name)
                    if pos:
                        res = check_paper_exit(pos, bars, c)
                        if res:
                            exit_t, px, reason, r = res
                            journal_add(pos, exit_t, px, reason, r)
                            del st["open"][name]
                            js = stats([{"reason": x["reason"], "r": x["r"]} for x in journal_read()])
                            telegram(cfg, "%s %s beendet: %s bei %.5f -> %+.2f R\nJournal: %d Trades, Erwartung %+.2f R" % (
                                name, "LONG" if pos["dir"] == 1 else "SHORT", reason, px, r, js["n"], js["avg_r"]))
                        fwd_save(st)
                    # 2) neues Signal auf der letzten fertigen Kerze?
                    sig, _ = run_engine_ob(bars, daily[name][1], c)
                    for sg in sig:
                        key = "%s_%d_%d" % (name, sg["t"], sg["dir"])
                        if sg["t"] != bars[-1]["t"] or key in st["sent"] or sg["t"] < st["start"]:
                            continue
                        if not (sg["taken"] or sg["why"] == "Position offen") or name in st["open"]:
                            continue
                        side = "LONG" if sg["dir"] == 1 else "SHORT"
                        lines = ["PAPIER-TRADE %s %s (15m-CHoCH nach 1h-OB)" % (name, side),
                                 "Entry %.5f | SL %.5f | TP %.5f" % (sg["entry"], sg["sl"], sg["tp"]),
                                 "Stop %.1f Pips | Chance-Risiko %.2f" % (sg["stop_pips"], sg["rr"] or 0)]
                        if name == "EURUSD":
                            lines.append(format_lots(lot_size(sg["stop_pips"], cfg, sg["entry"])))
                        news = news_near(sg["t"], cfg)
                        if news:
                            lines.append("ACHTUNG News +-%d min: %s" % (cfg["news_window_min"], "; ".join(news)))
                        lines.append("Nur notieren - Forward-Test. Spaetestens %s schliessen." % cfg["flat_time"])
                        telegram(cfg, "\n".join(lines))
                        st["sent"].append(key)
                        st["open"][name] = dict(pair=name, t=sg["t"], dir=sg["dir"], entry=sg["entry"], sl=sg["sl"],
                                                tp=sg["tp"], dist=sg["dist"], stop_pips=sg["stop_pips"],
                                                pip=pip, spread=spread, checked=sg["t"])
                        fwd_save(st)
                except Exception as e:
                    print(nb.strftime("%H:%M:%S"), name, "Fehler:", e)
                time.sleep(1)
            if nb.hour * 60 + nb.minute >= hhmm(cfg["flat_time"]) and st["eod_sent"] != today:
                if st["open"]:
                    telegram(cfg, "%s Uhr: offene Papier-Trades (%s) werden zum Schluss der Kerze beendet." % (
                        cfg["flat_time"], ", ".join(st["open"])))
                st["eod_sent"] = today
                fwd_save(st)
            print(datetime.now(BERLIN).strftime("%H:%M:%S"), "geprueft, offen:", ", ".join(st["open"]) or "-")
        except Exception as e:
            print(datetime.now(BERLIN).strftime("%H:%M:%S"), "Fehler:", e)
        # bis kurz nach dem naechsten 15-Minuten-Schluss warten
        now = time.time()
        time.sleep(max(30, 900 - (now % 900) + 20))


def cmd_journal(cfg):
    rows = journal_read()
    st = fwd_load()
    print("Forward-Test seit %s" % datetime.fromtimestamp(st["start"], BERLIN).strftime("%d.%m.%Y %H:%M"))
    if st.get("open"):
        print("Offen: " + ", ".join(st["open"]))
    if not rows:
        print("Noch keine abgeschlossenen Papier-Trades.")
        return
    s = stats(rows)
    print(format_report(s, monte_carlo([x["r"] for x in rows], cfg), cfg, "Papier-Journal (1h-OB, 15m-CHoCH)"))
    ci = bootstrap_ci([x["r"] for x in rows])
    if ci:
        print("90-%%-Spanne der Erwartung: %+.2f bis %+.2f R" % ci)
    pairs = {}
    for x in rows:
        pairs.setdefault(x["pair"], []).append(x["r"])
    for p, rs in sorted(pairs.items()):
        print("  %-7s %3d Trades  %+.2f R" % (p, len(rs), sum(rs) / len(rs)))
    print("Ziel: 30+ Trades, dann gleiche Regel wie im Backtest.")


def cmd_telegramtest(cfg):
    if not cfg["telegram_token"] or not cfg["telegram_chat_id"]:
        print("telegram_token und telegram_chat_id in config.json eintragen.")
        return
    telegram(cfg, "Test vom Forex-Trader: Telegram funktioniert.")


# ----------------------------------------------------------------- Historischer Test (Dukascopy 2017-2025)
DATA_DIR = os.path.join(HERE, "data")
HIST_SPLIT = [("Entwicklung 2017-2021", "2017-01-01", "2022-01-01"),
              ("Kontrolle 2022-2025", "2022-01-01", "2026-01-01")]


def find_csv(pair):
    """Sucht im Ordner data/ (auch Unterordner) eine CSV, deren Name mit dem Paar beginnt."""
    hits = []
    for root, _, files in os.walk(DATA_DIR):
        for fn in files:
            if fn.lower().startswith(pair.lower()) and fn.lower().endswith(".csv"):
                hits.append(os.path.join(root, fn))
    return sorted(hits, key=os.path.getsize)[-1] if hits else None


def load_csv_bars(path):
    """Dukascopy-CSV: timestamp(ms),open,high,low,close[,volume]. Wochenend-/Leerkerzen werden entfernt."""
    bars = []
    with open(path, encoding="utf-8") as f:
        head = f.readline().lower()
        has_vol = "volume" in head
        for line in f:
            p = line.strip().split(",")
            if len(p) < 5:
                continue
            ts = p[0]
            if ts.isdigit():
                t = int(ts) // 1000 if len(ts) > 10 else int(ts)
            else:
                t = int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp())
            o, h, l, c = map(float, p[1:5])
            if has_vol and len(p) > 5 and float(p[5]) == 0 and o == h == l == c:
                continue
            bars.append({"t": t, "o": o, "h": h, "l": l, "c": c})
    bars.sort(key=lambda b: b["t"])
    return bars


def daily_from_bars(bars):
    """Tageskerzen pro Forex-Tag (ab 23:00 Berlin). Zeitstempel = 12 Uhr des Forex-Tages."""
    days, cur, key = [], None, None
    for b in bars:
        d = datetime.fromtimestamp(b["t"] + 3600, BERLIN).date()
        if d != key:
            if cur:
                days.append(cur)
            key = d
            noon = int(datetime(d.year, d.month, d.day, 12, 0, tzinfo=BERLIN).timestamp())
            cur = {"t": noon, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]}
        else:
            cur["h"] = max(cur["h"], b["h"]); cur["l"] = min(cur["l"], b["l"]); cur["c"] = b["c"]
    if cur:
        days.append(cur)
    return days


def verdict_pooled(pooled, pos_pairs, traded_pairs):
    n = len(pooled)
    if n < 30:
        return False, "Zu wenig Trades - kein Urteil moeglich"
    avg = sum(pooled) / n
    ci = bootstrap_ci(pooled)
    ok = avg > 0.15 and ci and ci[0] > 0 and pos_pairs * 2 > traded_pairs
    return bool(ok), ("VORTEIL" if ok else "KEIN belastbarer Vorteil")


def print_pooled(title, per_pair):
    print("\n=== %s ===" % title)
    print("Paar    Trades  Treffer  Erwartung")
    pooled, pos_pairs, traded = [], 0, 0
    for name, tr in per_pair:
        s = stats(tr)
        pooled += [t["r"] for t in tr]
        if s["n"]:
            traded += 1
            pos_pairs += s["avg_r"] > 0
        print("%-7s %6d  %7s  %+.2f R" % (name, s["n"], pct(s["wins"], s["n"]), s["avg_r"]))
    n = len(pooled)
    if not n:
        print("Keine Trades.")
        return False
    wins = sum(1 for r in pooled if r > 0)
    gw = sum(r for r in pooled if r > 0)
    gl = -sum(r for r in pooled if r <= 0)
    ci = bootstrap_ci(pooled)
    print("GESAMT: %d Trades | Treffer %s | Erwartung %+.2f R | Profit-Faktor %s" % (
        n, pct(wins, n), sum(pooled) / n, "%.2f" % (gw / gl) if gl > 0 else "inf"))
    if ci:
        print("90-%%-Spanne: %+.2f bis %+.2f R | Paare im Plus: %d von %d" % (ci[0], ci[1], pos_pairs, traded))
    ok, txt = verdict_pooled(pooled, pos_pairs, traded)
    print("Urteil: " + txt)
    return ok


def _iter_data_files(pair):
    """Alle Dateien in data/ (rekursiv), deren Name das Paar enthaelt (.zip oder .csv)."""
    out = []
    for root, _, files in os.walk(DATA_DIR):
        for fn in files:
            u = fn.upper()
            if pair.upper() in u and (u.endswith(".ZIP") or u.endswith(".CSV")):
                out.append(os.path.join(root, fn))
    zstems = {os.path.splitext(os.path.basename(p))[0].upper() for p in out if p.upper().endswith(".ZIP")}
    return sorted(p for p in out if not (p.upper().endswith(".CSV")
                                         and os.path.splitext(os.path.basename(p))[0].upper() in zstems))


def _parse_line(line):
    """HistData: 'YYYYMMDD HHMMSS;o;h;l;c;v' (EST ohne Sommerzeit = UTC-5).
    Dukascopy: 'timestamp_ms,o,h,l,c[,v]'. Rueckgabe (t_utc, o, h, l, c) oder None."""
    line = line.strip()
    if not line:
        return None
    if ";" in line:
        p = line.split(";")
        if len(p) < 5 or len(p[0]) < 15:
            return None
        d = p[0]
        try:
            t = int(datetime(int(d[0:4]), int(d[4:6]), int(d[6:8]), int(d[9:11]), int(d[11:13]),
                             tzinfo=timezone.utc).timestamp()) + 5 * 3600
            return t, float(p[1]), float(p[2]), float(p[3]), float(p[4])
        except ValueError:
            return None
    p = line.split(",")
    if len(p) < 5 or not p[0].isdigit():
        return None
    t = int(p[0]) // 1000 if len(p[0]) > 10 else int(p[0])
    o, h, l, c = map(float, p[1:5])
    return t, o, h, l, c


def load_pair_bars(pair, step=900):
    """Liest HistData-ZIPs/CSVs (1 Min) und/oder Dukascopy-CSVs und baut 15-Minuten-Kerzen."""
    import io
    import zipfile
    buckets = {}

    def feed(lines):
        for line in lines:
            r = _parse_line(line)
            if r is None:
                continue
            t, o, h, l, c = r
            k = t - t % step
            b = buckets.get(k)
            if b is None:
                buckets[k] = {"t": k, "o": o, "h": h, "l": l, "c": c, "_last": t, "_first": t}
            else:
                if h > b["h"]:
                    b["h"] = h
                if l < b["l"]:
                    b["l"] = l
                if t >= b["_last"]:
                    b["c"], b["_last"] = c, t
                if t < b["_first"]:
                    b["o"], b["_first"] = o, t

    files = _iter_data_files(pair)
    for path in files:
        if path.upper().endswith(".ZIP"):
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    if name.upper().endswith(".CSV"):
                        with z.open(name) as f:
                            feed(io.TextIOWrapper(f, encoding="utf-8", errors="ignore"))
        else:
            with open(path, encoding="utf-8", errors="ignore") as f:
                feed(f)
    bars = []
    for k in sorted(buckets):
        b = buckets[k]
        bars.append({"t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]})
    bars, bad = clean_bars(bars)
    if bad:
        print("  %s: %d Tage mit falschem Kursniveau entfernt (z. B. %s)" % (
            pair, len(bad), ", ".join(str(d) for d in bad[:3])))
    return bars, len(files)


def clean_bars(bars, window=30, max_dev=0.35):
    """Entfernt Tage mit falschem Kursniveau (z. B. Kurse eines anderen Index in der Datei).
    1) Spruenge > 35 % von Tag zu Tag teilen die Reihe in Abschnitte; behalten wird der laengste
       Abschnitt und alles, was sich ohne Sprung daran anschliesst.
    2) Einzelne Ausreisser-Tage (> 35 % vom Median der umliegenden +-30 Tage) werden entfernt.
    Rueckgabe (bars, entfernte Tage)."""
    if not bars:
        return bars, []
    keys, closes, idx = [], [], {}
    for b in bars:
        k = datetime.fromtimestamp(b["t"] + 3600, BERLIN).date()
        if k not in idx:
            idx[k] = len(keys)
            keys.append(k)
            closes.append(b["c"])
        else:
            closes[idx[k]] = b["c"]
    n = len(closes)
    segs, st = [], 0
    for i in range(1, n):
        if closes[i - 1] > 0 and abs(closes[i] / closes[i - 1] - 1) > max_dev:
            segs.append((st, i))
            st = i
    segs.append((st, n))
    keep_seg = [False] * len(segs)
    ref = max(range(len(segs)), key=lambda j: segs[j][1] - segs[j][0])
    keep_seg[ref] = True
    last = closes[segs[ref][1] - 1]
    for j in range(ref + 1, len(segs)):
        if abs(closes[segs[j][0]] / last - 1) <= max_dev:
            keep_seg[j] = True
            last = closes[segs[j][1] - 1]
    first = closes[segs[ref][0]]
    for j in range(ref - 1, -1, -1):
        if abs(closes[segs[j][1] - 1] / first - 1) <= max_dev:
            keep_seg[j] = True
            first = closes[segs[j][0]]
    bad = set()
    for j, (x, y) in enumerate(segs):
        if not keep_seg[j]:
            bad.update(keys[x:y])
    good = [i for i in range(n) if keys[i] not in bad]
    gc = [closes[i] for i in good]
    for p, i in enumerate(good):
        lo, hi = max(0, p - window), min(len(good), p + window + 1)
        med = sorted(gc[lo:hi])[(hi - lo) // 2]
        if med > 0 and abs(closes[i] / med - 1) > max_dev:
            bad.add(keys[i])
    if not bad:
        return bars, []
    keep = [b for b in bars if datetime.fromtimestamp(b["t"] + 3600, BERLIN).date() not in bad]
    return keep, sorted(bad)


def cmd_getdata(args):
    """Laedt HistData-1-Minuten-Daten 2017-2025 nach data/ (pip install histdata)."""
    try:
        from histdata import download_hist_data as dl
        from histdata.api import Platform as P, TimeFrame as TF
    except ImportError:
        print("Zuerst installieren:  pip install histdata")
        return
    years = list(range(2017, 2026))
    rest = []
    for a in args:
        if "-" in a and a.replace("-", "").isdigit():
            y0, y1 = a.split("-")
            years = list(range(int(y0), int(y1) + 1))
        else:
            rest.append(a)
    pairs = [a.lower() for a in rest] or ["eurusd"]
    os.makedirs(DATA_DIR, exist_ok=True)
    cwd = os.getcwd()
    os.chdir(DATA_DIR)
    try:
        for pair in pairs:
            for y in years:
                try:
                    dl(year=str(y), month=None, pair=pair, platform=P.GENERIC_ASCII, time_frame=TF.ONE_MINUTE)
                    print("%s %d ok" % (pair.upper(), y))
                except Exception as e:
                    print("%s %d FEHLER: %s" % (pair.upper(), y, e))
                time.sleep(1)
    finally:
        os.chdir(cwd)
    print("Fertig. Dateien in %s" % DATA_DIR)


def cmd_hist(cfg, args):
    """OB-Strategie (4h und 1h) auf Dukascopy-15m-Daten 2017-2025, geteilt in Entwicklung + Kontrolle."""
    cfg = dict(OB_DEFAULTS, **cfg)
    only = [a.upper() for a in args]
    loaded = []
    for name, _, pip, spread in PAIRS:
        if only and name not in only:
            continue
        t0 = time.time()
        bars, nfiles = load_pair_bars(name)
        if not bars:
            continue
        dl = build_daily_lookup(daily_from_bars(bars), cfg["daily_ema_len"], cfg["adr_len"], cfg["daily_pivot_len"])
        loaded.append((name, pip, spread, bars, dl))
        print("%s: %d Kerzen %s bis %s (%.0f s)" % (name, len(bars),
              datetime.fromtimestamp(bars[0]["t"], BERLIN).strftime("%d.%m.%Y"),
              datetime.fromtimestamp(bars[-1]["t"], BERLIN).strftime("%d.%m.%Y"), time.time() - t0))
    if not loaded:
        print("Keine Daten in %s gefunden. Erst laden:  python forex_trader.py getdata eurusd" % DATA_DIR)
        return
    for hh in (4, 1):
        results = []
        for name, pip, spread, bars, dl in loaded:
            t0 = time.time()
            _, tr = run_engine_ob(bars, dl, dict(cfg, pip=pip, spread_pips=spread, htf_hours=hh))
            results.append((name, tr))
            print("  %dh %s gerechnet (%.0f s)" % (hh, name, time.time() - t0))
        oks = []
        for title, a, b in HIST_SPLIT:
            ta = int(datetime.fromisoformat(a).replace(tzinfo=BERLIN).timestamp())
            tb = int(datetime.fromisoformat(b).replace(tzinfo=BERLIN).timestamp())
            part = [(n, [t for t in tr if ta <= t["t"] < tb]) for n, tr in results]
            oks.append(print_pooled("%dh-Bias + %dh-OB, 15m-CHoCH | %s" % (hh, hh, title), part))
        print("\n>>> %dh-Variante: %s" % (hh, "BESTANDEN (in beiden Zeitraeumen)" if all(oks)
              else "NICHT bestanden - Vorteil muss in Entwicklung UND Kontrolle auftreten"))
    print("\nRegel: je Zeitraum mind. 30 Trades, Erwartung > +0,15 R, untere 90-%-Grenze > 0,")
    print("Mehrheit der Paare im Plus - und das in BEIDEN Zeitraeumen. Spreads geschaetzt.")


# ----------------------------------------------------------------- Trendfolge Tageschart (Donchian / Turtle-Stil)
TREND_DEFAULTS = {"entry_days": 20, "exit_days": 10, "atr_days": 20, "atr_stop": 2.0}


def run_trend(days, cfg, pip, spread):
    """Einstieg: Tagesschluss ueber dem 20-Tage-Hoch (long) bzw. unter dem 20-Tage-Tief (short).
    Stop: 2 x ATR(20) ab Einstieg (fest). Ausstieg: Schluss unter dem 10-Tage-Tief (long) bzw.
    ueber dem 10-Tage-Hoch (short) - oder Stop. Kosten: Spread; Swaps NICHT enthalten."""
    c = dict(TREND_DEFAULTS, **cfg)
    ne, nx, na_, k_atr = c["entry_days"], c["exit_days"], c["atr_days"], c["atr_stop"]
    trades, pos = [], None
    tr = [0.0] * len(days)
    for k in range(1, len(days)):
        b, p = days[k], days[k - 1]
        tr[k] = max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"]))
    for k in range(max(ne, na_) + 1, len(days)):
        b = days[k]
        exited = False
        if pos is not None:
            d = pos["dir"]
            px = reason = None
            if d == 1:
                if b["o"] <= pos["sl"]:
                    px, reason = b["o"], "SL"
                elif b["l"] <= pos["sl"]:
                    px, reason = pos["sl"], "SL"
                elif b["c"] < min(x["l"] for x in days[k - nx:k]):
                    px, reason = b["c"], "Kanal"
            else:
                if b["o"] >= pos["sl"]:
                    px, reason = b["o"], "SL"
                elif b["h"] >= pos["sl"]:
                    px, reason = pos["sl"], "SL"
                elif b["c"] > max(x["h"] for x in days[k - nx:k]):
                    px, reason = b["c"], "Kanal"
            if reason:
                r = (px - pos["entry"]) * d / pos["dist"] - spread * pip / pos["dist"]
                trades.append(dict(pos, exit=px, exit_t=b["t"], reason=reason, r=r, days=k - pos["k"]))
                pos, exited = None, True
        if pos is None and not exited:
            hi = max(x["h"] for x in days[k - ne:k])
            lo = min(x["l"] for x in days[k - ne:k])
            atr = sum(tr[k - na_ + 1:k + 1]) / na_
            d = 1 if b["c"] > hi else (-1 if b["c"] < lo else 0)
            if d and atr > 0:
                dist = k_atr * atr
                pos = dict(t=b["t"], k=k, dir=d, entry=b["c"], sl=b["c"] - d * dist, dist=dist)
    return trades


def cmd_trend(cfg, args):
    only = [a.upper() for a in args]
    results = []
    for name, _, pip, spread in PAIRS:
        if only and name not in only:
            continue
        bars, nf = load_pair_bars(name)
        if not bars:
            continue
        days = daily_from_bars(bars)
        tr = run_trend(days, cfg, pip, spread)
        results.append((name, tr))
        hold = sum(t["days"] for t in tr) / len(tr) if tr else 0
        print("%s: %d Tage, %d Trades, Haltedauer im Schnitt %.0f Tage" % (name, len(days), len(tr), hold))
    if not results:
        print("Keine Daten in %s. Erst laden: python forex_trader.py getdata eurusd gbpusd ..." % DATA_DIR)
        return
    oks = []
    for title, a, b in HIST_SPLIT:
        ta = int(datetime.fromisoformat(a).replace(tzinfo=BERLIN).timestamp())
        tb = int(datetime.fromisoformat(b).replace(tzinfo=BERLIN).timestamp())
        part = [(n, [t for t in tr if ta <= t["t"] < tb]) for n, tr in results]
        oks.append(print_pooled("Trendfolge 20/10-Tage, Stop 2xATR | %s" % title, part))
    print("\n>>> Trendfolge: %s" % ("BESTANDEN (in beiden Zeitraeumen)" if all(oks)
          else "NICHT bestanden - Vorteil muss in Entwicklung UND Kontrolle auftreten"))
    print("Achtung: Positionen laufen Tage/Wochen (Swing). Swap-Kosten sind NICHT eingerechnet.")


def _group_table(title, trades, keyf, order=None):
    groups = {}
    for t in trades:
        groups.setdefault(keyf(t), []).append(t)
    keys = order if order else sorted(groups)
    print("\n-- %s --" % title)
    print("%-12s %5s %8s %9s" % ("Gruppe", "n", "Treffer", "R/Trade"))
    for k in keys:
        g = groups.get(k)
        if not g:
            continue
        n = len(g)
        w = sum(1 for t in g if t["r"] > 0)
        avg = sum(t["r"] for t in g) / n
        print("%-12s %5d %8s %+8.2f%s" % (k, n, pct(w, n), avg, "" if n >= 30 else "  (unsicher)"))


def _bucket(v, edges, labels):
    for e, lab in zip(edges, labels):
        if v < e:
            return lab
    return labels[-1]


def cmd_diagnose(cfg, args):
    """Fehleranalyse der OB-Strategie - NUR Entwicklung 2017-2021. Kontrolle bleibt unberuehrt."""
    cfg = dict(OB_DEFAULTS, **cfg)
    hh = 4 if any(a.lower() in ("4h", "4") for a in args) else 1
    only = [a.upper() for a in args if a.upper() not in ("4H", "1H", "4", "1")]
    title, a, b = HIST_SPLIT[0]
    ta = int(datetime.fromisoformat(a).replace(tzinfo=BERLIN).timestamp())
    tb = int(datetime.fromisoformat(b).replace(tzinfo=BERLIN).timestamp())
    trades = []
    for name, _, pip, spread in PAIRS:
        if only and name not in only:
            continue
        bars, _ = load_pair_bars(name)
        bars = [x for x in bars if ta - 30 * 86400 <= x["t"] < tb]     # Kontrolle wird gar nicht geladen
        if not bars:
            continue
        dl = build_daily_lookup(daily_from_bars(bars), cfg["daily_ema_len"], cfg["adr_len"], cfg["daily_pivot_len"])
        _, tr = run_engine_ob(bars, dl, dict(cfg, pip=pip, spread_pips=spread, htf_hours=hh))
        for t in tr:
            if ta <= t["t"] < tb:
                t["pair"] = name
                trades.append(t)
        print("  %s: %d Trades" % (name, sum(1 for t in tr if ta <= t["t"] < tb)))
    if not trades:
        print("Keine Trades/Daten. Erst getdata ausfuehren.")
        return
    n = len(trades)
    net = sum(t["r"] for t in trades) / n
    spr = sum(t["spread_r"] for t in trades) / n
    print("\n=== Diagnose %dh-OB, 15m-CHoCH | NUR %s ===" % (hh, title))
    print("%d Trades | Treffer %s | netto %+.2f R | ohne Spread %+.2f R | Spread kostet %.2f R/Trade" % (
        n, pct(sum(1 for t in trades if t["r"] > 0), n), net, net + spr, spr))
    _group_table("Ausstiegsgrund", trades, lambda t: t["reason"], ["TP", "SL", "EOD"])
    _group_table("Einstiegsstunde (Berlin)", trades,
                 lambda t: "%02d-%02d Uhr" % (datetime.fromtimestamp(t["t"], BERLIN).hour,
                                              datetime.fromtimestamp(t["t"], BERLIN).hour + 1))
    wd = ["Mo", "Di", "Mi", "Do", "Fr"]
    _group_table("Wochentag", trades, lambda t: wd[min(datetime.fromtimestamp(t["t"], BERLIN).weekday(), 4)], wd)
    sl = ["<5 Pips", "5-10", "10-20", "20-40", "40+"]
    _group_table("Stop-Groesse", trades, lambda t: _bucket(t["stop_pips"], [5, 10, 20, 40], sl), sl)
    rl = ["RR <1", "RR 1-2", "RR 2-3", "RR 3-5", "RR 5+"]
    _group_table("Geplantes Chance-Risiko", trades, lambda t: _bucket(t["rr"] or 0, [1, 2, 3, 5], rl), rl)
    _group_table("Richtung", trades, lambda t: "Long" if t["dir"] == 1 else "Short", ["Long", "Short"])
    _group_table("Paar", trades, lambda t: t["pair"])
    losers = [t for t in trades if t["r"] <= 0]
    if losers:
        m05 = sum(1 for t in losers if t["mfe"] >= 0.5)
        m1 = sum(1 for t in losers if t["mfe"] >= 1.0)
        print("\n-- Liegen gelassene Gewinne (MFE) --")
        print("Verlierer: %d | davon vorher +0,5 R im Plus: %s | vorher +1 R: %s" % (
            len(losers), pct(m05, len(losers)), pct(m1, len(losers))))
        eod = [t for t in trades if t["reason"] == "EOD"]
        if eod:
            print("EOD-Trades: %d | im Schnitt %+.2f R | max. Buchgewinn vorher im Schnitt %+.2f R" % (
                len(eod), sum(t["r"] for t in eod) / len(eod), sum(t["mfe"] for t in eod) / len(eod)))
    print("\nWICHTIG: Bei so vielen Gruppen ist rein zufaellig immer eine gut oder schlecht.")
    print("Nur Muster mit n >= 30 UND logischer Begruendung zaehlen. Hoechstens 1-2 Aenderungen")
    print("ableiten, dann EINMAL auf 2022-2025 pruefen (Befehl kommt im naechsten Schritt).")


def _summary_lines(label, per_pair):
    pooled, pos_pairs, traded = [], 0, 0
    for _, tr in per_pair:
        s = stats(tr)
        pooled += [t["r"] for t in tr]
        if s["n"]:
            traded += 1
            pos_pairs += s["avg_r"] > 0
    n = len(pooled)
    if not n:
        print("%s: keine Trades" % label)
        return False
    wins = sum(1 for r in pooled if r > 0)
    gw = sum(r for r in pooled if r > 0)
    gl = -sum(r for r in pooled if r <= 0)
    ci = bootstrap_ci(pooled) or (0, 0)
    ok, txt = verdict_pooled(pooled, pos_pairs, traded)
    print("%s: %d Tr | %s | %+.2f R | PF %s" % (label, n, pct(wins, n), sum(pooled) / n,
                                              "%.2f" % (gw / gl) if gl > 0 else "inf"))
    print("   Spanne %+.2f..%+.2f | Paare+ %d/%d | %s" % (ci[0], ci[1], pos_pairs, traded,
                                                       "OK" if ok else "nein"))
    return ok


def cmd_check(cfg, args):
    """Vorab festgelegte Aenderungen an der 1h-OB-Strategie, je einmal Entwicklung + Kontrolle."""
    cfg = dict(OB_DEFAULTS, **cfg)
    variants = [("Basis (Ziel HTF-Zone)", {}),
                ("A: Ziel fest 1R", {"tp_mode": "fixed", "tp_r": 1.0}),
                ("B: 1R + Stop >= 20 Pips", {"tp_mode": "fixed", "tp_r": 1.0, "min_stop_pips": 20.0})]
    loaded = []
    for name, _, pip, spread in PAIRS:
        bars, _ = load_pair_bars(name)
        if not bars:
            continue
        dl = build_daily_lookup(daily_from_bars(bars), cfg["daily_ema_len"], cfg["adr_len"], cfg["daily_pivot_len"])
        loaded.append((name, pip, spread, bars, dl))
        print("  %s geladen" % name)
    if not loaded:
        print("Keine Daten. Erst getdata ausfuehren.")
        return
    spans = []
    for title, a, b in HIST_SPLIT:
        spans.append((title, int(datetime.fromisoformat(a).replace(tzinfo=BERLIN).timestamp()),
                      int(datetime.fromisoformat(b).replace(tzinfo=BERLIN).timestamp())))
    for label, extra in variants:
        res = []
        for name, pip, spread, bars, dl in loaded:
            _, tr = run_engine_ob(bars, dl, dict(cfg, pip=pip, spread_pips=spread, htf_hours=1, **extra))
            res.append((name, tr))
        print("\n=== %s ===" % label)
        oks = []
        for title, ta, tb in spans:
            part = [(n, [t for t in tr if ta <= t["t"] < tb]) for n, tr in res]
            oks.append(_summary_lines(title.split()[0], part))
        print(">>> %s" % ("BESTANDEN" if all(oks) else "nicht bestanden"))
    print("\nRegel unveraendert: je Zeitraum mind. 30 Trades, Erwartung > +0,15 R,")
    print("untere Spanne > 0, Mehrheit der Paare im Plus - in BEIDEN Zeitraeumen.")


# ----------------------------------------------------------------- Neue Hypothesen (vorab festgelegt, 24.10.2026)
HOLDOUT = ("Neuland 2010-2016", "2010-01-01", "2017-01-01")
# H1: (Paar, Fenster-Start, Fenster-Ende, Richtung)  - Zeiten Berlin
H1_WINDOWS = {
    "EURUSD": [("08:00", "13:00", -1), ("17:00", "21:45", 1)],
    "GBPUSD": [("08:00", "13:00", -1), ("17:00", "21:45", 1)],
    "USDCHF": [("08:00", "13:00", 1), ("17:00", "21:45", -1)],
    "USDJPY": [("01:00", "08:00", 1), ("17:00", "21:45", -1)],
}


def run_h1(bars, adr_for_date, windows, pip, spread):
    """Tageszeit-Effekt: Einstieg zum Open der ersten Kerze im Fenster, Ausstieg zum Close der
    letzten Kerze vor Fensterende. Notstop 0,5 x ADR(14) (= 1 R)."""
    days = {}
    for b in bars:
        dt = datetime.fromtimestamp(b["t"], BERLIN)
        if dt.weekday() > 4:
            continue
        days.setdefault(dt.date(), []).append((dt.hour * 60 + dt.minute, b))
    trades = []
    for d, rows in sorted(days.items()):
        dl = adr_for_date(d)
        if not dl or dl[2] <= 0:
            continue
        dist = 0.5 * dl[2]
        for ws, we, dr in windows:
            a, z = hhmm(ws), hhmm(we)
            seg = [b for m, b in rows if a <= m < z]
            if len(seg) < 4 or hhmm(ws) != [m for m, b in rows if a <= m < z][0]:
                continue                                   # Fenster nicht vollstaendig vorhanden
            entry = seg[0]["o"]
            sl = entry - dr * dist
            px, reason = seg[-1]["c"], "Zeit"
            for b in seg:
                if (dr == 1 and b["l"] <= sl) or (dr == -1 and b["h"] >= sl):
                    px, reason = sl, "SL"
                    break
            r = (px - entry) * dr / dist - spread * pip / dist
            trades.append(dict(t=seg[0]["t"], dir=dr, entry=entry, exit=px, reason=reason, r=r))
    return trades


def run_h2(days, pip, spread, k_atr=1.5, n_atr=14):
    """Umkehr nach extremem Tag: |Schluss - Eroeffnung| > 1,5 x ATR(14 Vortage) -> am Schluss gegen
    die Bewegung, Ausstieg naechster Tagesschluss, Stop 1 x ATR (= 1 R). Swaps NICHT enthalten."""
    tr = [0.0] * len(days)
    for k in range(1, len(days)):
        b, p = days[k], days[k - 1]
        tr[k] = max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"]))
    trades = []
    for k in range(n_atr + 1, len(days) - 1):
        b, nx = days[k], days[k + 1]
        atr = sum(tr[k - n_atr:k]) / n_atr
        move = b["c"] - b["o"]
        if atr <= 0 or abs(move) <= k_atr * atr:
            continue
        dr = -1 if move > 0 else 1
        entry, dist = b["c"], atr
        sl = entry - dr * dist
        if (dr == 1 and nx["o"] <= sl) or (dr == -1 and nx["o"] >= sl):
            px, reason = nx["o"], "SL"
        elif (dr == 1 and nx["l"] <= sl) or (dr == -1 and nx["h"] >= sl):
            px, reason = sl, "SL"
        else:
            px, reason = nx["c"], "Zeit"
        r = (px - entry) * dr / dist - spread * pip / dist
        trades.append(dict(t=b["t"], dir=dr, entry=entry, exit=px, reason=reason, r=r))
    return trades


def cmd_ideen(cfg, args):
    """H1 + H2: Entwicklung und Kontrolle; Neuland 2010-2016 wird nur nach Bestehen gezeigt."""
    loaded = []
    for name, _, pip, spread in PAIRS:
        bars, _ = load_pair_bars(name)
        if not bars:
            continue
        days = daily_from_bars(bars)
        dl = build_daily_lookup(days, 20, 14, 2)
        loaded.append((name, pip, spread, bars, days, dl))
        print("  %s geladen (%s bis %s)" % (name, datetime.fromtimestamp(bars[0]["t"], BERLIN).strftime("%Y"),
                                           datetime.fromtimestamp(bars[-1]["t"], BERLIN).strftime("%Y")))
    if not loaded:
        print("Keine Daten. Erst getdata ausfuehren.")
        return
    spans = [(t, int(datetime.fromisoformat(a).replace(tzinfo=BERLIN).timestamp()),
              int(datetime.fromisoformat(b).replace(tzinfo=BERLIN).timestamp())) for t, a, b in HIST_SPLIT + [HOLDOUT]]
    hyps = [("H1 Tageszeit-Effekt (intraday)",
             lambda n, pip, sp, bars, days, dl: run_h1(bars, dl, H1_WINDOWS[n], pip, sp) if n in H1_WINDOWS else None),
            ("H2 Umkehr nach Extremtag (1 Nacht)",
             lambda n, pip, sp, bars, days, dl: run_h2(days, pip, sp))]
    for label, fn in hyps:
        res = []
        for name, pip, spread, bars, days, dl in loaded:
            tr = fn(name, pip, spread, bars, days, dl)
            if tr is not None:
                res.append((name, tr))
        print("\n=== %s ===" % label)
        oks = []
        for title, ta, tb in spans[:2]:
            oks.append(_summary_lines(title.split()[0], [(n, [t for t in tr if ta <= t["t"] < tb]) for n, tr in res]))
        if all(oks):
            title, ta, tb = spans[2]
            part = [(n, [t for t in tr if ta <= t["t"] < tb]) for n, tr in res]
            if sum(len(p) for _, p in part):
                ok3 = _summary_lines("Neuland", part)
                print(">>> %s" % ("BESTANDEN inkl. Neuland -> Forward-Test" if ok3 else "im Neuland durchgefallen"))
            else:
                print(">>> Entwicklung+Kontrolle bestanden - jetzt 2010-2016 laden (getdata 2010-2016 ...)")
        else:
            print(">>> nicht bestanden (Neuland bleibt ungesehen)")
    print("\nRegel: je Zeitraum mind. 30 Trades, Erwartung > +0,15 R, untere Spanne > 0,")
    print("Mehrheit der Paare im Plus. Spreads geschaetzt, Swaps nicht enthalten.")


# ----------------------------------------------------------------- Runde 2: Indizes + Gold (vorab festgelegt, 24.10.2026)
NEW_YORK = ZoneInfo("America/New_York")
# (Name, HistData-Kuerzel, Spread in Preis-Einheiten (geschaetzt), Handelszeit-Zone, Eroeffnung, Schluss-Ausstieg)
MARKETS = [
    ("US500", "SPXUSD", 0.6, NEW_YORK, "09:30", "15:45"),
    ("NAS100", "NSXUSD", 2.0, NEW_YORK, "09:30", "15:45"),
    ("GER40", "GRXEUR", 2.0, BERLIN, "09:00", "17:15"),
    ("XAUUSD", "XAUUSD", 0.35, NEW_YORK, "08:20", "13:15"),
]
FIN_RATE = 0.07          # Finanzierung pro Jahr auf den Kontraktwert, je Nacht (geschaetzt, beide Richtungen)


def _fin_r(entry, dist, nights):
    return entry * FIN_RATE / 365.0 * max(0, nights) / dist


def run_dip(days, spread, n_sma=200, rsi_n=2, rsi_max=10.0, exit_sma=5, max_days=10, k_atr=2.0):
    """I1 Ruecksetzer im Aufwaertstrend (nur Long): Schluss > SMA200 und RSI(2) < 10 -> Kauf zum Schluss.
    Ausstieg: Schluss > SMA5, nach 10 Tagen, oder Stop 2 x ATR(14) (= 1 R). Spread + Finanzierung."""
    c = [d["c"] for d in days]
    tr = [0.0] * len(days)
    for k in range(1, len(days)):
        b, p = days[k], days[k - 1]
        tr[k] = max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"]))
    up = dn = None
    rsi = [50.0] * len(days)
    for k in range(1, len(days)):
        ch = c[k] - c[k - 1]
        g, l = max(ch, 0.0), max(-ch, 0.0)
        if up is None:
            up, dn = g, l
        else:
            up = (up * (rsi_n - 1) + g) / rsi_n
            dn = (dn * (rsi_n - 1) + l) / rsi_n
        rsi[k] = 100.0 if dn == 0 else 100.0 - 100.0 / (1 + up / dn)
    trades, k = [], n_sma
    while k < len(days) - 1:
        sma = sum(c[k - n_sma + 1:k + 1]) / n_sma
        if not (c[k] > sma and rsi[k] < rsi_max):
            k += 1
            continue
        entry, dist = c[k], k_atr * sum(tr[k - 13:k + 1]) / 14
        if dist <= 0:
            k += 1
            continue
        sl = entry - dist
        j, px, reason = k + 1, None, None
        while j < len(days):
            b = days[j]
            if b["o"] <= sl:
                px, reason = b["o"], "SL"
            elif b["l"] <= sl:
                px, reason = sl, "SL"
            elif b["c"] > sum(c[j - exit_sma + 1:j + 1]) / exit_sma:
                px, reason = b["c"], "SMA5"
            elif j - k >= max_days:
                px, reason = b["c"], "Zeit"
            if reason:
                break
            j += 1
        if reason is None:
            break
        nights = round((days[j]["t"] - days[k]["t"]) / 86400)
        r = (px - entry) / dist - spread / dist - _fin_r(entry, dist, nights)
        trades.append(dict(t=days[k]["t"], dir=1, entry=entry, exit=px, reason=reason, r=r))
        k = j + 1
    return trades


def run_trend_fin(days, spread):
    """I2 Trendfolge (Zeitreihen-Momentum) wie 'trend', plus Finanzierungskosten."""
    out = []
    for t in run_trend(days, {}, 1.0, spread):
        nights = round((t["exit_t"] - t["t"]) / 86400)
        t["r"] -= _fin_r(t["entry"], t["dist"], nights)
        out.append(t)
    return out


def run_orb(bars, tz, open_hhmm, exit_hhmm, spread, or_min=30):
    """I3 Opening-Range-Breakout (intraday): Range der ersten 30 Min. nach Kassa-Eroeffnung.
    Einstieg zum Schluss der ersten 15m-Kerze ausserhalb der Range, Stop = andere Range-Seite (= 1 R),
    Ausstieg zum Schluss der letzten Kerze vor der Ausstiegszeit. Ein Trade pro Tag."""
    days = {}
    for b in bars:
        dt = datetime.fromtimestamp(b["t"], tz)
        if dt.weekday() > 4:
            continue
        days.setdefault(dt.date(), []).append((dt.hour * 60 + dt.minute, b))
    o, xm = hhmm(open_hhmm), hhmm(exit_hhmm)
    trades = []
    for d, rows in sorted(days.items()):
        rng = [b for m, b in rows if o <= m < o + or_min]
        if len(rng) < max(1, or_min // 15) or rows and not any(m == o for m, _ in rows):
            continue
        hi, lo = max(b["h"] for b in rng), min(b["l"] for b in rng)
        if hi - lo <= 2 * spread:
            continue
        after = [b for m, b in rows if o + or_min <= m < xm]
        pos = None
        for b in after:
            if pos is None:
                if b["c"] > hi:
                    pos = dict(dir=1, entry=b["c"], sl=lo, t=b["t"])
                elif b["c"] < lo:
                    pos = dict(dir=-1, entry=b["c"], sl=hi, t=b["t"])
                continue
            if (pos["dir"] == 1 and b["l"] <= pos["sl"]) or (pos["dir"] == -1 and b["h"] >= pos["sl"]):
                pos["exit"], pos["reason"] = (b["o"] if (pos["dir"] == 1 and b["o"] <= pos["sl"]) or
                                              (pos["dir"] == -1 and b["o"] >= pos["sl"]) else pos["sl"]), "SL"
                break
        if pos is None:
            continue
        if "exit" not in pos:
            pos["exit"], pos["reason"] = after[-1]["c"], "Zeit"
        dist = abs(pos["entry"] - pos["sl"])
        if dist <= 0:
            continue
        pos["r"] = (pos["exit"] - pos["entry"]) * pos["dir"] / dist - spread / dist
        trades.append(pos)
    return trades


def _summary_strict(label, per_mkt):
    """Strengere Huerde fuer Runde 2: 95-%-Spanne (statt 90 %) muss ueber 0 liegen."""
    pooled, pos_m, traded = [], 0, 0
    for _, tr in per_mkt:
        if tr:
            traded += 1
            pos_m += sum(t["r"] for t in tr) / len(tr) > 0
            pooled += [t["r"] for t in tr]
    n = len(pooled)
    if not n:
        print("%s: keine Trades" % label)
        return False
    rnd = random.Random(19)
    means = sorted(sum(pooled[rnd.randrange(n)] for _ in range(n)) / n for _ in range(4000))
    lo, hi = means[int(0.025 * 4000)], means[int(0.975 * 4000)]
    avg = sum(pooled) / n
    gw = sum(r for r in pooled if r > 0)
    gl = -sum(r for r in pooled if r <= 0)
    ok = n >= 30 and avg > 0.15 and lo > 0 and pos_m * 2 > traded
    print("%s: %d Tr | %s | %+.2f R | PF %s" % (label, n, pct(sum(1 for r in pooled if r > 0), n), avg,
                                              "%.2f" % (gw / gl) if gl > 0 else "inf"))
    print("   95%%-Spanne %+.2f..%+.2f | Maerkte+ %d/%d | %s" % (lo, hi, pos_m, traded, "OK" if ok else "nein"))
    return ok


def cmd_runde2(cfg, args):
    loaded = []
    for name, code, spread, tz, op, ex in MARKETS:
        bars, _ = load_pair_bars(code)
        if not bars:
            print("  %s: keine Daten (getdata %s)" % (name, code.lower()))
            continue
        loaded.append((name, spread, tz, op, ex, bars, daily_from_bars(bars)))
        print("  %s geladen (%s bis %s)" % (name, datetime.fromtimestamp(bars[0]["t"], BERLIN).strftime("%Y"),
                                           datetime.fromtimestamp(bars[-1]["t"], BERLIN).strftime("%Y")))
    if not loaded:
        print("Keine Daten. Erst laden: python forex_trader.py getdata spxusd nsxusd grxeur xauusd")
        return
    spans = [(t, int(datetime.fromisoformat(a).replace(tzinfo=BERLIN).timestamp()),
              int(datetime.fromisoformat(b).replace(tzinfo=BERLIN).timestamp())) for t, a, b in HIST_SPLIT + [HOLDOUT]]
    hyps = [("I1 Ruecksetzer im Aufwaertstrend (Indizes, Tage)",
             lambda n, sp, tz, op, ex, bars, days: run_dip(days, sp) if n != "XAUUSD" else None),
            ("I2 Trendfolge 20/10 (alle 4, Wochen)",
             lambda n, sp, tz, op, ex, bars, days: run_trend_fin(days, sp)),
            ("I3 Opening-Range-Breakout (Indizes, intraday)",
             lambda n, sp, tz, op, ex, bars, days: run_orb(bars, tz, op, ex, sp) if n != "XAUUSD" else None)]
    for label, fn in hyps:
        res = []
        for name, sp, tz, op, ex, bars, days in loaded:
            tr = fn(name, sp, tz, op, ex, bars, days)
            if tr is not None:
                res.append((name, tr))
        print("\n=== %s ===" % label)
        for name, tr in res:
            if tr:
                print("   %-6s %4d Tr  %+.2f R" % (name, len(tr), sum(t["r"] for t in tr) / len(tr)))
        oks = []
        for title, ta, tb in spans[:2]:
            oks.append(_summary_strict(title.split()[0], [(n, [t for t in tr if ta <= t["t"] < tb]) for n, tr in res]))
        if all(oks):
            title, ta, tb = spans[2]
            part = [(n, [t for t in tr if ta <= t["t"] < tb]) for n, tr in res]
            if sum(len(p) for _, p in part):
                ok3 = _summary_strict("Neuland", part)
                print(">>> %s" % ("BESTANDEN inkl. Neuland -> Forward-Test" if ok3 else "im Neuland durchgefallen"))
            else:
                print(">>> Entwicklung+Kontrolle bestanden - jetzt 2010-2016 laden (getdata 2010-2016 ...)")
        else:
            print(">>> nicht bestanden (Neuland bleibt ungesehen)")
    print("\nStrengere Regel (Runde 2): je Zeitraum mind. 30 Trades, Erwartung > +0,15 R,")
    print("untere 95-%-Grenze > 0, Mehrheit der Maerkte im Plus. Spreads + 7 % Finanzierung geschaetzt.")


# ----------------------------------------------------------------- Grosstest mit Zufalls-Messlatte
SCAN_MARKETS = [(n, n, pip, sp, 0.02) for n, _, pip, sp in PAIRS] + [
    ("US500", "SPXUSD", 1.0, 0.6, FIN_RATE), ("NAS100", "NSXUSD", 1.0, 2.0, FIN_RATE),
    ("GER40", "GRXEUR", 1.0, 2.0, FIN_RATE), ("XAUUSD", "XAUUSD", 0.01, 35.0, FIN_RATE)]


def _sma(x, n):
    out, s_ = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s_ += v
        if i >= n:
            s_ -= x[i - n]
        if i >= n - 1:
            out[i] = s_ / n
    return out


def _indicators(days):
    c = [d["c"] for d in days]
    h = [d["h"] for d in days]
    l = [d["l"] for d in days]
    n = len(days)
    tr = [0.0] + [max(h[k] - l[k], abs(h[k] - c[k - 1]), abs(l[k] - c[k - 1])) for k in range(1, n)]
    ind = {"c": c, "h": h, "l": l, "atr": _sma(tr, 14), "sma200": _sma(c, 200)}
    for p in (5, 10, 20, 50, 100):
        ind["sma%d" % p] = _sma(c, p)
    sq = _sma([v * v for v in c], 20)
    ind["sd20"] = [None if (sq[i] is None) else max(0.0, sq[i] - ind["sma20"][i] ** 2) ** 0.5 for i in range(n)]
    for rn in (2, 14):
        up = dn = None
        r = [50.0] * n
        for k in range(1, n):
            ch = c[k] - c[k - 1]
            g, lo = max(ch, 0.0), max(-ch, 0.0)
            if up is None:
                up, dn = g, lo
            else:
                up, dn = (up * (rn - 1) + g) / rn, (dn * (rn - 1) + lo) / rn
            r[k] = 100.0 if dn == 0 else 100.0 - 100.0 / (1 + up / dn)
        ind["rsi%d" % rn] = r
    return ind


def _signals(ind, kind, a=None, b=None):
    """Einstiegssignal je Tag: +1 long, -1 short, 0 nichts (am Tagesschluss)."""
    c, n = ind["c"], len(ind["c"])
    sig = [0] * n
    for k in range(201, n):
        v = 0
        if kind == "ma":
            f, s_ = ind["sma%d" % a], ind["sma%d" % b]
            if f[k] > s_[k] and f[k - 1] <= s_[k - 1]:
                v = 1
            elif f[k] < s_[k] and f[k - 1] >= s_[k - 1]:
                v = -1
        elif kind == "donchian":
            if c[k] > max(ind["h"][k - a:k]):
                v = 1
            elif c[k] < min(ind["l"][k - a:k]):
                v = -1
        elif kind == "rsi":
            r = ind["rsi%d" % a][k]
            v = 1 if r < b else (-1 if r > 100 - b else 0)
        elif kind == "mom":
            now, prev = c[k] - c[k - a], c[k - 1] - c[k - 1 - a]
            if now > 0 >= prev:
                v = 1
            elif now < 0 <= prev:
                v = -1
        elif kind == "boll":
            m, sd = ind["sma20"][k], ind["sd20"][k]
            v = 1 if c[k] < m - 2 * sd else (-1 if c[k] > m + 2 * sd else 0)
        sig[k] = v
    return sig


def _simulate(days, ind, sig, k_atr, crv, pip, spread, fin, max_days=10, trend=False):
    c, n = ind["c"], len(days)
    trades, k = [], 201
    spread_px = spread * pip
    while k < n - 1:
        d = sig[k]
        if d and trend:
            d = d if (d == 1 and c[k] > ind["sma200"][k]) or (d == -1 and c[k] < ind["sma200"][k]) else 0
        atr = ind["atr"][k]
        if not d or not atr:
            k += 1
            continue
        entry, dist = c[k], k_atr * atr
        sl, tp = entry - d * dist, entry + d * crv * dist
        px = reason = None
        j = k + 1
        while j < n:
            b = days[j]
            if (d == 1 and b["o"] <= sl) or (d == -1 and b["o"] >= sl):
                px, reason = b["o"], "SL"
            elif (d == 1 and b["o"] >= tp) or (d == -1 and b["o"] <= tp):
                px, reason = b["o"], "TP"
            elif (d == 1 and b["l"] <= sl) or (d == -1 and b["h"] >= sl):
                px, reason = sl, "SL"
            elif (d == 1 and b["h"] >= tp) or (d == -1 and b["l"] <= tp):
                px, reason = tp, "TP"
            elif j - k >= max_days:
                px, reason = b["c"], "Zeit"
            if reason:
                break
            j += 1
        if reason is None:
            break
        nights = round((days[j]["t"] - days[k]["t"]) / 86400)
        r = (px - entry) * d / dist - spread_px / dist - entry * fin / 365.0 * nights / dist
        trades.append({"t": days[k]["t"], "r": r, "reason": reason})
        k = j + 1
    return trades


def scan_rules():
    entries = [("MA %d/%d" % (a, b), "ma", a, b) for a, b in ((5, 20), (10, 50), (20, 100), (50, 200))]
    entries += [("Ausbruch %d T" % a, "donchian", a, None) for a in (10, 20, 55)]
    entries += [("RSI2 <10/>90", "rsi", 2, 10), ("RSI14 <30/>70", "rsi", 14, 30)]
    entries += [("Momentum %d T" % a, "mom", a, None) for a in (20, 60)]
    entries += [("Bollinger 20/2", "boll", None, None)]
    rules = []
    for name, kind, a, b in entries:
        for k_atr in (1.0, 2.0):
            for crv in (1.0, 2.0, 3.0):
                for trend in (False, True):
                    rules.append(("%s | Stop %gATR | CRV %g:1%s" % (name, k_atr, crv, " | Trendfilter" if trend else ""),
                                  kind, a, b, k_atr, crv, trend))
    return rules


def cmd_scan(cfg, args):
    """Grosstest: ~144 klassische Tagesregeln + gleich viele Zufallsregeln (Messlatte) auf allen Maerkten."""
    rules = scan_rules()
    markets = []
    for name, code, pip, spread, fin in SCAN_MARKETS:
        bars, _ = load_pair_bars(code)
        if not bars:
            continue
        days = daily_from_bars(bars)
        markets.append((name, pip, spread, fin, days, _indicators(days)))
    print("%d Maerkte geladen: %s" % (len(markets), ", ".join(m[0] for m in markets)))
    if not markets:
        print("Keine Daten. Erst getdata ausfuehren.")
        return
    spans = [(t, int(datetime.fromisoformat(a).replace(tzinfo=BERLIN).timestamp()),
              int(datetime.fromisoformat(b).replace(tzinfo=BERLIN).timestamp())) for t, a, b in HIST_SPLIT + [HOLDOUT]]

    def run(rule, rnd_seed=None):
        name, kind, a, b, k_atr, crv, trend = rule
        per = []
        for mi, (mname, pip, spread, fin, days, ind) in enumerate(markets):
            if rnd_seed is None:
                sig = _signals(ind, kind, a, b)
            else:
                rg = random.Random(rnd_seed * 1000 + mi)
                sig = [(rg.choice((1, -1)) if rg.random() < 0.03 else 0) for _ in days]
            per.append((mname, _simulate(days, ind, sig, k_atr, crv, pip, spread, fin, trend=trend)))
        return per

    def part(per, span):
        _, ta, tb = span
        return [(m, [t for t in tr if ta <= t["t"] < tb]) for m, tr in per]

    def avg(per):
        rs = [t["r"] for _, tr in per for t in tr]
        return (sum(rs) / len(rs), len(rs)) if rs else (0.0, 0)

    t0 = time.time()
    real = [(r, run(r)) for r in rules]
    rand = [(r, run(r, rnd_seed=i + 1)) for i, r in enumerate(rules)]
    print("%d echte + %d Zufallsregeln gerechnet (%.0f s)" % (len(real), len(rand), time.time() - t0))

    dev_rand = sorted((avg(part(p, spans[0]))[0] for _, p in rand), reverse=True)
    bar = dev_rand[0]
    lucky = sum(1 for v in dev_rand if v > 0.15)
    print("\n=== Messlatte (nur Entwicklung 2017-2021) ===")
    print("Beste Zufallsregel: %+.2f R/Trade | Zufallsregeln ueber +0,15 R: %d von %d" % (bar, lucky, len(dev_rand)))
    scored = sorted(((avg(part(p, spans[0])), r, p) for r, p in real), key=lambda x: -x[0][0])
    above = [x for x in scored if x[0][0] > bar and x[0][1] >= 30]
    print("Echte Regeln besser als beste Zufallsregel: %d von %d" % (len(above), len(real)))
    print("\nTop 8 echte Regeln (Entwicklung | Kontrolle):")
    for (dv, dn), r, p in scored[:8]:
        kv, kn = avg(part(p, spans[1]))
        print(" %+.2f (%d) | %+.2f (%d)  %s" % (dv, dn, kv, kn, r[0]))
    survivors = []
    for (dv, dn), r, p in above:
        print("\n--- Kandidat: %s ---" % r[0])
        if _summary_strict("Kontrolle", part(p, spans[1])):
            survivors.append((r, p))
    print("\n=== Ergebnis ===")
    if not survivors:
        print("Keine Regel ist besser als Zufall UND besteht 2022-2025. Neuland bleibt ungesehen.")
    for r, p in survivors:
        print(">>> %s" % r[0])
        nl = part(p, spans[2])
        if sum(len(tr) for _, tr in nl):
            ok3 = _summary_strict("Neuland", nl)
            print("    %s" % ("BESTANDEN inkl. Neuland" if ok3 else "im Neuland durchgefallen"))
        else:
            print("    Entwicklung+Kontrolle bestanden - 2010-2016 laden (getdata 2010-2016 ...)")
        rs = [t["r"] for _, tr in p for t in tr]
        mc = monte_carlo(rs, DEFAULTS)
        if mc:
            print("    Zukunftstest (10.000 x 50 Trades): schlecht %+.1f R | typisch %+.1f R | gut %+.1f R" % (
                mc["p5"], mc["med"], mc["p95"]))
            print("    Drawdown typisch %.1f R, schlimm %.1f R | Minus-Chance %.0f %% | 5+ Verluste am Stueck %.0f %%" % (
                mc["dd_med"], mc["dd_95"], mc["p_neg"] * 100, mc["p_streak5"] * 100))
    print("\nKosten: Spreads geschaetzt, Finanzierung 2 % (Forex) bzw. 7 % (Indizes/Gold) p. a.")


# ----------------------------------------------------------------- Walk-Forward (rollierend, vorab festgelegt 24.10.2026)
WF_YEARS = list(range(2020, 2026))   # blinde Jahre
WF_WINDOW = 3                        # Auswahlfenster in Jahren
WF_MIN_N = 30                        # Mindest-Trades im Fenster
WF_RANDOM_UNIVERSES = 20


def _yts(y):
    return int(datetime(y, 1, 1, tzinfo=BERLIN).timestamp())


def wf_chain(results, years=WF_YEARS, window=WF_WINDOW, min_n=WF_MIN_N):
    """results: Liste (Regelname, Trades mit t/r/m). Pro Jahr Y: beste Regel nach Durchschnitts-R in
    [Y-window, Y) waehlen, dann nur ihre Trades aus Y (blind) uebernehmen."""
    chain, picks = [], []
    for y in years:
        a, b, c = _yts(y - window), _yts(y), _yts(y + 1)
        best = None
        for name, tr in results:
            rs = [t["r"] for t in tr if a <= t["t"] < b]
            if len(rs) < min_n:
                continue
            m = sum(rs) / len(rs)
            if best is None or m > best[0]:
                best = (m, name, tr)
        if best is None:
            continue
        blind = [t for t in best[2] if b <= t["t"] < c]
        chain += blind
        picks.append((y, best[1], best[0], (sum(t["r"] for t in blind) / len(blind)) if blind else 0.0, len(blind)))
    return chain, picks


def cmd_walkforward(cfg, args):
    """walkforward                      -> blinde Jahre 2020-2025, 20 Zufalls-Universen (Entdeckung)
    walkforward 2013-2016 zufall=100  -> Neuland-Pruefung (vorab festgelegt): echte Kette muss besser
                                          sein als 95 % der Zufallsketten UND im Plus liegen."""
    years, n_uni, neuland = WF_YEARS, WF_RANDOM_UNIVERSES, False
    for a in args:
        if a.startswith("zufall="):
            n_uni = int(a.split("=")[1])
        elif "-" in a and a.replace("-", "").isdigit():
            y0, y1 = a.split("-")
            years, neuland = list(range(int(y0), int(y1) + 1)), True
    rules = scan_rules()
    markets = []
    for name, code, pip, spread, fin in SCAN_MARKETS:
        bars, _ = load_pair_bars(code)
        if bars:
            days = daily_from_bars(bars)
            markets.append((name, pip, spread, fin, days, _indicators(days)))
    print("%d Maerkte geladen" % len(markets))
    if not markets:
        print("Keine Daten. Erst getdata ausfuehren.")
        return

    def run(rule, seed=None):
        name, kind, a, b, k_atr, crv, trend = rule
        out = []
        for mi, (mname, pip, spread, fin, days, ind) in enumerate(markets):
            if seed is None:
                sig = _signals(ind, kind, a, b)
            else:
                rg = random.Random(seed * 1000 + mi)
                sig = [(rg.choice((1, -1)) if rg.random() < 0.03 else 0) for _ in days]
            for t in _simulate(days, ind, sig, k_atr, crv, pip, spread, fin, trend=trend):
                t["m"] = mname
                out.append(t)
        return out

    t0 = time.time()
    real = [(r[0], run(r)) for r in rules]
    chain, picks = wf_chain(real, years=years)
    print("Echte Regeln gerechnet (%.0f s). Blinde Kette:" % (time.time() - t0))
    for y, name, wavg, bavg, bn in picks:
        print(" %d: %+.2f R (%d Tr) | Auswahl %+.2f R | %s" % (y, bavg, bn, wavg, name))
    if not chain:
        print("Keine blinden Trades.")
        return
    real_avg = sum(t["r"] for t in chain) / len(chain)

    rand_avgs = []
    for u in range(n_uni):
        uni = [("Zufall %d/%d" % (u, i), run(r, seed=(u + 1) * 10000 + i)) for i, r in enumerate(rules)]
        ch, _ = wf_chain(uni, years=years)
        if ch:
            rand_avgs.append(sum(t["r"] for t in ch) / len(ch))
        print("  Zufalls-Universum %d/%d: %+.2f R" % (u + 1, n_uni, rand_avgs[-1] if ch else 0.0))
    better = sum(1 for v in rand_avgs if v >= real_avg)
    p = better / len(rand_avgs) if rand_avgs else 1.0

    print("\n=== Walk-Forward %d-%d (3 Jahre Auswahl, 1 Jahr blind)%s ===" % (
        years[0], years[-1], " | NEULAND" if neuland else ""))
    per = {}
    for t in chain:
        per.setdefault(t["m"], []).append(t)
    ok_rule = _summary_strict("Blinde Kette", list(per.items()))
    print("Zufallsketten: Durchschnitt %+.2f R | beste %+.2f R | besser/gleich echt: %d von %d" % (
        sum(rand_avgs) / len(rand_avgs), max(rand_avgs), better, len(rand_avgs)))
    if neuland:
        passed = real_avg > 0 and p < 0.05
        print(">>> NEULAND %s (Regel: besser als 95 %% der Zufallsketten UND im Plus; p = %.2f)" % (
            "BESTANDEN" if passed else "NICHT bestanden", p))
    else:
        passed = ok_rule and p < 0.05
        print(">>> %s" % ("BESTANDEN: besser als 95 % der Zufallsketten und strenge Regel erfuellt" if passed
                          else "NICHT bestanden"))
    mc = monte_carlo([t["r"] for t in chain], DEFAULTS)
    if mc:
        print("Zukunftstest (10.000 x 50 Trades): schlecht %+.1f R | typisch %+.1f R | gut %+.1f R" % (
            mc["p5"], mc["med"], mc["p95"]))
        print("Drawdown typisch %.1f R, schlimm %.1f R | Minus-Chance %.0f %%" % (
            mc["dd_med"], mc["dd_95"], mc["p_neg"] * 100))


# ----------------------------------------------------------------- Papier-Signale fuer das Walk-Forward-Verfahren
PAPER_STATE = os.path.join(HERE, "papier_state.json")
PAPER_JOURNAL = os.path.join(HERE, "papier_journal.csv")
PAPER_MIN_TRADES = 30          # vorab festgelegt: Bewertung erst ab 30 Papier-Trades
PAPER_STOP_DD = 12.3           # vorab festgelegt: Abbruch bei 12,3 R Drawdown (schlimmer Fall Zukunftstest)
YAHOO_SYM = {"EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "AUDUSD": "AUDUSD=X", "NZDUSD": "NZDUSD=X",
             "USDCHF": "CHF=X", "USDCAD": "CAD=X", "EURGBP": "EURGBP=X", "USDJPY": "JPY=X",
             "EURJPY": "EURJPY=X", "GBPJPY": "GBPJPY=X", "US500": "^GSPC", "NAS100": "^NDX",
             "GER40": "^GDAXI", "XAUUSD": "GC=F"}


def paper_day(pos, days, ind, sig, k, rule, pip, spread, fin, max_days=10):
    """Verarbeitet einen abgeschlossenen Tag k - identische Logik wie _simulate.
    Rueckgabe (neue_pos, ereignis): ereignis = None | ("exit", px, grund, r) | ("entry", pos)."""
    name, kind, a, b, k_atr, crv, trend = rule
    if pos is not None:
        bb, d = days[k], pos["dir"]
        sl, tp = pos["sl"], pos["tp"]
        pos["held"] += 1
        px = reason = None
        if (d == 1 and bb["o"] <= sl) or (d == -1 and bb["o"] >= sl):
            px, reason = bb["o"], "SL"
        elif (d == 1 and bb["o"] >= tp) or (d == -1 and bb["o"] <= tp):
            px, reason = bb["o"], "TP"
        elif (d == 1 and bb["l"] <= sl) or (d == -1 and bb["h"] >= sl):
            px, reason = sl, "SL"
        elif (d == 1 and bb["h"] >= tp) or (d == -1 and bb["l"] <= tp):
            px, reason = tp, "TP"
        elif pos["held"] >= max_days:
            px, reason = bb["c"], "Zeit"
        if reason:
            nights = round((bb["t"] - pos["t"]) / 86400)
            r = ((px - pos["entry"]) * d / pos["dist"] - spread * pip / pos["dist"]
                 - pos["entry"] * fin / 365.0 * nights / pos["dist"])
            return None, ("exit", px, reason, r)
        return pos, None
    if k < 201:
        return None, None
    c = ind["c"]
    d = sig[k]
    if d and trend:
        d = d if (d == 1 and c[k] > ind["sma200"][k]) or (d == -1 and c[k] < ind["sma200"][k]) else 0
    atr = ind["atr"][k]
    if not d or not atr:
        return None, None
    dist = k_atr * atr
    newpos = {"dir": d, "entry": c[k], "sl": c[k] - d * dist, "tp": c[k] + d * crv * dist,
              "dist": dist, "t": days[k]["t"], "held": 0}
    return newpos, ("entry", newpos)


def paper_select(year):
    """Waehlt die Regel fuer `year` exakt wie im Walk-Forward (beste der 3 Vorjahre, mind. 30 Trades)."""
    rules = scan_rules()
    markets = []
    for name, code, pip, spread, fin in SCAN_MARKETS:
        bars, _ = load_pair_bars(code)
        if bars:
            days = daily_from_bars(bars)
            markets.append((name, pip, spread, fin, days, _indicators(days)))
    results = []
    for r in rules:
        out = []
        for mname, pip, spread, fin, days, ind in markets:
            for t in _simulate(days, ind, _signals(ind, r[1], r[2], r[3]), r[4], r[5], pip, spread, fin, trend=r[6]):
                t["m"] = mname
                out.append(t)
        results.append((r[0], out))
    a, b = _yts(year - WF_WINDOW), _yts(year)
    ranking = []
    for name, tr in results:
        rs = [t["r"] for t in tr if a <= t["t"] < b]
        if len(rs) >= WF_MIN_N:
            ranking.append((sum(rs) / len(rs), len(rs), name))
    ranking.sort(reverse=True)
    if not ranking:
        return None, [], [m[0] for m in markets]
    return ranking[0], ranking[:5], [m[0] for m in markets]


def paper_load():
    try:
        with open(PAPER_STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def paper_save(st):
    with open(PAPER_STATE, "w", encoding="utf-8") as f:
        json.dump(st, f)


def paper_journal_add(market, pos, exit_day, px, reason, r):
    new = not os.path.exists(PAPER_JOURNAL)
    with open(PAPER_JOURNAL, "a", encoding="utf-8") as f:
        if new:
            f.write("entry_tag,markt,richtung,entry,sl,tp,exit_tag,exit,grund,r\n")
        f.write("%s,%s,%s,%.5f,%.5f,%.5f,%s,%.5f,%s,%.3f\n" % (
            datetime.fromtimestamp(pos["t"], BERLIN).date(), market, "LONG" if pos["dir"] == 1 else "SHORT",
            pos["entry"], pos["sl"], pos["tp"], exit_day, px, reason, r))


def paper_journal_rows():
    rows = []
    if os.path.exists(PAPER_JOURNAL):
        with open(PAPER_JOURNAL, encoding="utf-8") as f:
            next(f, None)
            for line in f:
                p = line.strip().split(",")
                if len(p) == 10:
                    rows.append({"m": p[1], "reason": p[8], "r": float(p[9])})
    return rows


def paper_status_text():
    rows = paper_journal_rows()
    if not rows:
        return "Papier-Journal: noch keine abgeschlossenen Trades."
    s_ = stats(rows)
    txt = "Papier-Journal: %d Trades | Treffer %s | Erwartung %+.2f R | Summe %+.1f R | Drawdown %.1f R" % (
        s_["n"], pct(s_["wins"], s_["n"]), s_["avg_r"], s_["avg_r"] * s_["n"], s_["max_dd"])
    if s_["max_dd"] >= PAPER_STOP_DD:
        txt += "\nSTOPP-REGEL: Drawdown >= %.1f R erreicht -> Verfahren gilt als gescheitert." % PAPER_STOP_DD
    elif s_["n"] >= PAPER_MIN_TRADES:
        txt += "\nBEWERTUNG (ab %d Trades): %s" % (PAPER_MIN_TRADES,
               "bestanden (Erwartung > 0)" if s_["avg_r"] > 0 else "NICHT bestanden (Erwartung <= 0)")
    else:
        txt += "\nNoch %d Trades bis zur Bewertung." % (PAPER_MIN_TRADES - s_["n"])
    return txt


def _fx_today():
    return datetime.fromtimestamp(time.time() + 3600, BERLIN).date()


def paper_pass(cfg, st, rule, markets, quiet_history=False):
    """Ein Durchlauf: neue abgeschlossene Tage je Markt verarbeiten (holt verpasste Tage nach)."""
    spec = {n: (pip, sp, fin) for n, _, pip, sp, fin in SCAN_MARKETS}
    today = _fx_today()
    eurusd = None
    if cfg["account_currency"].upper() == "EUR":
        try:
            eurusd = yahoo_bars("EURUSD=X", "1d", "5d")[-1]["c"]
        except Exception:
            eurusd = None
    for m in markets:
        try:
            bars = yahoo_bars(YAHOO_SYM[m], "60m", "730d")
        except Exception as e:
            print("  %s: Daten-Fehler %s" % (m, e))
            continue
        days = [d for d in daily_from_bars(bars) if datetime.fromtimestamp(d["t"], BERLIN).date() < today]
        if len(days) < 210:
            print("  %s: zu wenig Tage (%d)" % (m, len(days)))
            continue
        ind = _indicators(days)
        sig = _signals(ind, rule[1], rule[2], rule[3])
        pip, spread, fin = spec[m]
        is_fx = m in YAHOO_SYM and m not in ("US500", "NAS100", "GER40", "XAUUSD")
        fmt = (".3f" if "JPY" in m else ".5f") if is_fx else ".2f"
        keys = [str(datetime.fromtimestamp(d["t"], BERLIN).date()) for d in days]
        last = st["last_day"].get(m)
        if last is None or quiet_history:
            st["last_day"][m] = keys[-1]
            continue
        for k in range(len(days)):
            if keys[k] <= last:
                continue
            pos = st["open"].get(m)
            pos, ev = paper_day(pos, days, ind, sig, k, rule, pip, spread, fin)
            if ev and ev[0] == "exit":
                old = st["open"].pop(m)
                paper_journal_add(m, old, keys[k], ev[1], ev[2], ev[3])
                telegram(cfg, "PAPIER %s %s beendet (%s): %s bei %s -> %+.2f R\n%s" % (
                    m, "LONG" if old["dir"] == 1 else "SHORT", keys[k], ev[2],
                    format(ev[1], fmt), ev[3], paper_status_text()))
            elif ev and ev[0] == "entry":
                st["open"][m] = pos
                lines = ["PAPIER-SIGNAL %s %s (Tagesschluss %s)" % (m, "LONG" if pos["dir"] == 1 else "SHORT", keys[k]),
                         "Entry %s | SL %s | TP %s (CRV %g:1)" % (format(pos["entry"], fmt), format(pos["sl"], fmt),
                                                                 format(pos["tp"], fmt), rule[5]),
                         ("Stop-Abstand: %.1f Pips" % (pos["dist"] / pip)) if is_fx else
                         ("Stop-Abstand: %.2f Punkte" % pos["dist"]),
                         "Ausstieg spaetestens nach 10 Handelstagen zum Tagesschluss.",
                         "Regel: %s" % rule[0]]
                if m in ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD") and (
                        eurusd or cfg["account_currency"].upper() == "USD"):
                    lines.append(format_lots(lot_size(pos["dist"] / pip, cfg, pos["entry"], eurusd)))
                else:
                    lines.append("Risiko 1 %%: %.0f %s - Lotgroesse beim Broker mit diesem Stop-Abstand berechnen." % (
                        cfg["account_balance"] * cfg["risk_pct"] / 100.0, cfg["account_currency"].upper()))
                lines.append("Nur Papier - nicht echt handeln.")
                telegram(cfg, "\n".join(lines))
            else:
                if pos is not None:
                    st["open"][m] = pos
            st["last_day"][m] = keys[k]
        paper_save(st)
        time.sleep(1)


def cmd_papier(cfg, args):
    sub = args[0].lower() if args else "start"
    st = paper_load()
    year = datetime.now(BERLIN).year
    if sub == "stand":
        if st.get("rule"):
            print("Regel %d: %s (Auswahl %+.2f R aus %d Trades)" % (st["year"], st["rule"], st["sel_avg"], st["sel_n"]))
            print("Offen: %s" % (", ".join("%s %s" % (m, "L" if p["dir"] == 1 else "S") for m, p in st.get("open", {}).items()) or "-"))
        print(paper_status_text())
        return
    if sub == "wahl" or st.get("year") != year:
        print("Waehle Regel fuer %d aus %d-%d (dauert ein paar Minuten) ..." % (year, year - WF_WINDOW, year - 1))
        best, top, markets = paper_select(year)
        if best is None:
            print("Keine Regel mit genug Trades. Daten %d-%d vorhanden?" % (year - WF_WINDOW, year - 1))
            return
        print("Top 5 im Auswahlfenster:")
        for avg, n, name in top:
            print("  %+.2f R (%d Tr)  %s" % (avg, n, name))
        st = {"year": year, "rule": best[2], "sel_avg": best[0], "sel_n": best[1], "markets": markets,
              "open": st.get("open", {}) if st.get("year") == year else {}, "last_day": {},
              "start": int(time.time())}
        paper_save(st)
        print(">>> Eingefroren fuer %d: %s" % (year, best[2]))
        if sub == "wahl":
            return
    rule = next(r for r in scan_rules() if r[0] == st["rule"])
    first = not st["last_day"]
    if first:
        print("Erster Start: setze Startpunkt auf den letzten abgeschlossenen Tag (keine Vergangenheits-Signale).")
        paper_pass(cfg, st, rule, st["markets"], quiet_history=True)
        telegram(cfg, "Papier-Test gestartet (%d Maerkte).\nRegel %d: %s\nBewertung ab %d Trades, Stopp bei %.1f R Drawdown." % (
            len(st["markets"]), st["year"], st["rule"], PAPER_MIN_TRADES, PAPER_STOP_DD))
    if sub == "einmal":
        paper_pass(cfg, st, rule, st["markets"])
        print(paper_status_text())
        return
    print("Laeuft. Prueft alle 30 Min., ob ein neuer Tag abgeschlossen ist (Tagesschluss 23:00 Berlin).")
    while True:
        try:
            if not market_closed(datetime.now(BERLIN)) or datetime.now(BERLIN).weekday() == 5:
                paper_pass(cfg, st, rule, st["markets"])
                print(datetime.now(BERLIN).strftime("%d.%m. %H:%M"), "geprueft | offen:",
                      ", ".join(st["open"]) or "-")
        except Exception as e:
            print("Fehler:", e)
        time.sleep(1800)


# ----------------------------------------------------------------- Selbsttest
def _bars_from(rows, start_berlin):
    t0 = int(start_berlin.timestamp())
    return [{"t": t0 + 300 * k, "o": r[0], "h": r[1], "l": r[2], "c": r[3]} for k, r in enumerate(rows)]


def cmd_selftest():
    cfg = dict(DEFAULTS, max_stop_pips=40.0, use_bias=False)
    up = [(1.1000, 1.1003, 1.0998, 1.1001), (1.1001, 1.1004, 1.0999, 1.1002),
          (1.1002, 1.1005, 1.1000, 1.1004), (1.1004, 1.1010, 1.1003, 1.1006),
          (1.1006, 1.1008, 1.1002, 1.1003), (1.1003, 1.1006, 1.0999, 1.1000),
          (1.1000, 1.1003, 1.0996, 1.0997), (1.0997, 1.0999, 1.0990, 1.0993),
          (1.0993, 1.0998, 1.0992, 1.0996), (1.0996, 1.0999, 1.0994, 1.0997),
          (1.0997, 1.1000, 1.0995, 1.0998), (1.0998, 1.0999, 1.0985, 1.0994),
          (1.0994, 1.1004, 1.0993, 1.1003), (1.1003, 1.1014, 1.1002, 1.1012),
          (1.1012, 1.1040, 1.1010, 1.1038), (1.1038, 1.1070, 1.1035, 1.1065)]
    prev_day = (1.1000, 1.1100, 1.0988, 1.1000)      # Vortag: PDL 1.0988, PDH weit weg
    ok = True

    def check(name, cond):
        nonlocal ok
        print(("OK   " if cond else "FEHLER ") + name)
        ok = ok and bool(cond)

    def scen(rows, start, prev=prev_day, prev_start=None):
        p = _bars_from([prev], prev_start or (start - timedelta(hours=23)))
        return p + _bars_from(rows, start)

    # PDL-Sweep long: Kerze 11 sticht unter 1.0988, schliesst darueber; CHoCH Kerze 13
    b = scen(up, datetime(2026, 10, 21, 9, 0, tzinfo=BERLIN))
    sig, tr = run_engine(b, lambda d: None, cfg)
    check("PDL-Sweep -> Long-Signal an Kerze 13", len(sig) == 1 and sig[0]["t"] == b[14]["t"] and sig[0]["dir"] == 1)
    check("Stop 1.0984 / Ziel 1.1068", sig and abs(sig[0]["sl"] - 1.0984) < 1e-9 and abs(sig[0]["tp"] - 1.1068) < 1e-9)
    check("Ziel zuerst, R = 2 - 1/28", len(tr) == 1 and tr[0]["reason"] == "TP"
          and abs(tr[0]["r"] - (2 - 1 / 28)) < 1e-6)

    # Ohne Key-Level: derselbe Mini-Sweep (Swing-Low 1.0990) loest NICHTS aus
    b = scen(up, datetime(2026, 10, 21, 9, 0, tzinfo=BERLIN), prev=(1.1000, 1.1100, 1.0900, 1.1000))
    sig, tr = run_engine(b, lambda d: None, cfg)
    check("Kein Signal ohne Key-Level-Sweep", not sig and not tr)

    # PDH-Sweep short: gespiegelt
    mir = [(2.2 - o, 2.2 - l, 2.2 - h, 2.2 - c) for o, h, l, c in up]
    pm = (2.2 - 1.1000, 2.2 - 1.0988, 2.2 - 1.1100, 2.2 - 1.1000)
    b = scen(mir, datetime(2026, 10, 21, 9, 0, tzinfo=BERLIN), prev=pm)
    sig, tr = run_engine(b, lambda d: None, cfg)
    check("PDH-Sweep -> Short gespiegelt", len(sig) == 1 and sig[0]["dir"] == -1 and tr and tr[0]["reason"] == "TP")

    # Asia-Low-Sweep: Asia 01:00-07:55 mit Tief 1.0988, kein Vortag
    asia = [(1.1000, 1.1005, 1.0988, 1.1000)] * 84
    b = _bars_from(asia + up, datetime(2026, 10, 22, 1, 0, tzinfo=BERLIN))
    sig, tr = run_engine(b, lambda d: None, cfg)
    check("Asia-Low-Sweep -> Long", len(sig) == 1 and sig[0]["dir"] == 1 and tr and tr[0]["reason"] == "TP")
    b = _bars_from(asia + up, datetime(2026, 10, 22, 1, 0, tzinfo=BERLIN))
    sig, tr = run_engine(b, lambda d: None, dict(cfg, use_asia=False))
    check("Asia ausgeschaltet -> kein Signal", not sig)

    # Reclaim erst 2 Kerzen spaeter (innerhalb 3) zaehlt noch
    late = up[:11] + [(1.0998, 1.0999, 1.0985, 1.0986), (1.0986, 1.0987, 1.0984, 1.0985),
                      (1.0985, 1.0995, 1.0984, 1.0994)] + up[12:]
    b = scen(late, datetime(2026, 10, 21, 9, 0, tzinfo=BERLIN))
    sig, tr = run_engine(b, lambda d: None, cfg)
    check("Reclaim nach 2 Kerzen -> Long, Stop unter tiefstem Docht",
          len(sig) == 1 and sig[0]["dir"] == 1 and abs(sig[0]["sl"] - 1.0983) < 1e-9)

    # Session-Ende: Signal 16:55, danach seitwaerts bis 21:45
    rows = up[:14] + [(1.1012, 1.1015, 1.1009, 1.1012)] * 70
    b = scen(rows, datetime(2026, 10, 22, 15, 50, tzinfo=BERLIN))
    sig, tr = run_engine(b, lambda d: None, cfg)
    ex = datetime.fromtimestamp(tr[0]["exit_t"], BERLIN) if tr else None
    check("Session-Ende 21:45 schliesst", tr and tr[0]["reason"] == "EOD" and ex.strftime("%H:%M") == "21:45")

    # Ausserhalb Einstiegsfenster -> kein Trade
    b = scen(up, datetime(2026, 10, 23, 17, 0, tzinfo=BERLIN))
    sig, tr = run_engine(b, lambda d: None, cfg)
    check("Kein Trade nach 17:00", len(sig) == 1 and not sig[0]["taken"] and not tr)

    # Bias: Long unter der Daily-EMA wird abgelehnt
    b = scen(up, datetime(2026, 10, 21, 9, 0, tzinfo=BERLIN))
    sig, tr = run_engine(b, lambda d: 1.2000, dict(cfg, use_bias=True))
    check("Bias blockt Long unter EMA", not tr and sig and sig[0]["why"] == "gegen Daily-Bias")

    # Lotgroesse
    check("USD-Konto 1000, 10 Pips -> 0,10 Lot", lot_size(10, dict(DEFAULTS), 1.10)["lots"] == 0.10)
    check("EUR-Konto 1000, 10 Pips -> 0,11 Lot",
          lot_size(10, dict(DEFAULTS, account_currency="EUR"), 1.10)["lots"] == 0.11)
    gb = lot_size(25, dict(DEFAULTS, account_currency="EUR", account_balance=5000.0), 1.30, eurusd=1.10)
    check("EUR-Konto 5000, GBPUSD 25 Pips (EURUSD 1,10) -> 0,22 Lot, Margin umgerechnet",
          gb["lots"] == 0.22 and abs(gb["margin"] - 0.22 * 100000 * 1.30 / 1.10 / 500) < 1e-6)

    # 4h-Orderblock-Strategie
    selftest_ob(check)

    # Dukascopy-CSV einlesen + Tageskerzen
    import tempfile
    tmp = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
    tmp.write("timestamp,open,high,low,close,volume\n1612137600000,1.21225,1.21363,1.2056,1.20676,165569.8\n"
              "1612138500000,1.2,1.2,1.2,1.2,0\n")
    tmp.close()
    cb = load_csv_bars(tmp.name)
    os.unlink(tmp.name)
    check("Dukascopy-CSV: ms-Zeitstempel, Leerkerze entfernt", len(cb) == 1 and cb[0]["t"] == 1612137600 and cb[0]["c"] == 1.20676)
    db = daily_from_bars([{"t": int(datetime(2026, 10, 20, 23, 0, tzinfo=BERLIN).timestamp()), "o": 1, "h": 2, "l": 0.5, "c": 1.5},
                          {"t": int(datetime(2026, 10, 21, 10, 0, tzinfo=BERLIN).timestamp()), "o": 1.5, "h": 3, "l": 1, "c": 2}])
    check("Forex-Tag ab 23:00 = eine Tageskerze", len(db) == 1 and db[0]["h"] == 3 and db[0]["l"] == 0.5 and db[0]["c"] == 2)

    # HistData-ZIP (1 Min, EST ohne Sommerzeit) -> 15-Minuten-Kerzen
    import zipfile
    global DATA_DIR
    keep = DATA_DIR
    DATA_DIR = tempfile.mkdtemp()
    with zipfile.ZipFile(os.path.join(DATA_DIR, "HISTDATA_COM_ASCII_EURUSD_M12017.zip"), "w") as z:
        z.writestr("DAT_ASCII_EURUSD_M1_2017.csv",
                   "20170102 020000;1.05000;1.05100;1.04900;1.05050;0\n"
                   "20170102 020100;1.05050;1.05200;1.05000;1.05150;0\n"
                   "20170102 021500;1.05150;1.05160;1.05140;1.05155;0\n")
    hb, nf = load_pair_bars("EURUSD")
    DATA_DIR = keep
    t_utc = int(datetime(2017, 1, 2, 7, 0, tzinfo=timezone.utc).timestamp())
    check("HistData: EST 02:00 = 07:00 UTC, 1-Min -> 15-Min", nf == 1 and len(hb) == 2 and hb[0]["t"] == t_utc
          and hb[0]["o"] == 1.05 and hb[0]["h"] == 1.052 and hb[0]["l"] == 1.049 and hb[0]["c"] == 1.0515)

    # Trendfolge: 25 Tage seitwaerts, Ausbruch, 10 Tage Trend, Bruch des 10-Tage-Tiefs
    dd = [{"t": k, "o": 1.100, "h": 1.101, "l": 1.099, "c": 1.100} for k in range(25)]
    dd.append({"t": 25, "o": 1.100, "h": 1.106, "l": 1.100, "c": 1.105})
    for j in range(1, 11):
        c0 = 1.105 + 0.002 * j
        dd.append({"t": 25 + j, "o": c0 - 0.002, "h": c0 + 0.001, "l": c0 - 0.001, "c": c0})
    dd.append({"t": 36, "o": 1.125, "h": 1.125, "l": 1.1050, "c": 1.1055})
    tt = run_trend(dd, {}, 0.0001, 1.0)
    check("Trendfolge: Ausbruch long, Stop 2xATR, Ausstieg am 10-Tage-Kanal",
          len(tt) == 1 and tt[0]["dir"] == 1 and abs(tt[0]["entry"] - 1.105) < 1e-9
          and abs(tt[0]["dist"] - 0.0044) < 1e-9 and tt[0]["reason"] == "Kanal"
          and abs(tt[0]["r"] - (0.0005 / 0.0044 - 0.0001 / 0.0044)) < 1e-6)
    mm = [{"t": x["t"], "o": 2.2 - x["o"], "h": 2.2 - x["l"], "l": 2.2 - x["h"], "c": 2.2 - x["c"]} for x in dd]
    tt = run_trend(mm, {}, 0.0001, 1.0)
    check("Trendfolge gespiegelt -> Short", len(tt) == 1 and tt[0]["dir"] == -1 and tt[0]["reason"] == "Kanal")

    # H1: Europa-Fenster faellt (Short gewinnt), US-Fenster steigt (Long gewinnt)
    hb, p = [], 1.1000
    t = int(datetime(2026, 10, 20, 7, 0, tzinfo=BERLIN).timestamp())
    for i in range(15 * 4):
        dt = datetime.fromtimestamp(t, BERLIN)
        m = dt.hour * 60 + dt.minute
        step = -0.0001 if 480 <= m < 780 else (0.0001 if 1020 <= m < 1305 else 0.0)
        hb.append({"t": t, "o": p, "h": max(p, p + step), "l": min(p, p + step), "c": p + step})
        p, t = p + step, t + 900
    h1 = run_h1(hb, lambda d: (None, 0, 0.0100), H1_WINDOWS["EURUSD"], 0.0001, 1.0)
    check("H1: zwei Trades, Short Europa + Long USA, je +20 Pips bei 50 Pips Risiko",
          len(h1) == 2 and h1[0]["dir"] == -1 and h1[1]["dir"] == 1
          and abs(h1[0]["r"] - (20 / 50 - 1 / 50)) < 1e-6)
    # H2: ruhige Tage, dann Extremtag nach oben, naechster Tag faellt
    dd2 = [{"t": k, "o": 1.1, "h": 1.101, "l": 1.099, "c": 1.1} for k in range(16)]
    dd2.append({"t": 16, "o": 1.1, "h": 1.106, "l": 1.0995, "c": 1.105})
    dd2.append({"t": 17, "o": 1.105, "h": 1.1055, "l": 1.102, "c": 1.103})
    h2 = run_h2(dd2, 0.0001, 1.0)
    check("H2: Extremtag -> Short, naechster Schluss, R = 20/20 - 1/20",
          len(h2) == 1 and h2[0]["dir"] == -1 and h2[0]["reason"] == "Zeit" and abs(h2[0]["r"] - (1 - 1 / 20)) < 1e-6)

    # I3 ORB: US-Eroeffnung 09:30 NY, Range 100-102, Ausbruch nach oben, Ausstieg 15:45 NY
    ob, t = [], int(datetime(2026, 10, 20, 9, 30, tzinfo=NEW_YORK).timestamp())
    px = [(100, 102, 100, 101), (101, 101.5, 100.5, 101), (101, 102.5, 101, 102.4)] + [(102.4, 104, 102.3, 103.9)] * 22
    for o_, h_, l_, c_ in px:
        ob.append({"t": t, "o": o_, "h": h_, "l": l_, "c": c_})
        t += 900
    orb = run_orb(ob, NEW_YORK, "09:30", "15:45", 0.5)
    check("I3 ORB: Long bei 102.4, Stop 100 (Range-Tief), Ausstieg 15:30-Kerze 103.9",
          len(orb) == 1 and orb[0]["dir"] == 1 and orb[0]["entry"] == 102.4 and orb[0]["sl"] == 100
          and orb[0]["exit"] == 103.9 and abs(orb[0]["r"] - (1.5 / 2.4 - 0.5 / 2.4)) < 1e-6)
    # I1 Dip: 210 Tage Aufwaertstrend, dann 2 Minustage (RSI2 tief), dann Erholung ueber SMA5
    dd3, p0 = [], 100.0
    for k in range(210):
        p0 += 0.5
        dd3.append({"t": k * 86400, "o": p0 - 0.5, "h": p0 + 0.5, "l": p0 - 1.0, "c": p0})
    for k, cc in enumerate([p0 - 3, p0 - 6, p0 + 2], start=210):
        dd3.append({"t": k * 86400, "o": dd3[-1]["c"], "h": max(dd3[-1]["c"], cc) + 0.2, "l": min(dd3[-1]["c"], cc) - 0.2, "c": cc})
    dip = run_dip(dd3, 0.5)
    check("I1 Dip: Kauf nach Ruecksetzer, Ausstieg ueber SMA5", len(dip) == 1 and dip[0]["reason"] == "SMA5" and dip[0]["r"] > 0)

    # Datenfilter: 5 Tage mit falschem Niveau (4300 statt 15000) in 100 normalen Tagen
    cb2 = []
    for k in range(100):
        lvl = 4300.0 if 40 <= k < 45 else 15000.0 + k
        t0 = int(datetime(2023, 1, 2, 10, 0, tzinfo=BERLIN).timestamp()) + k * 86400
        cb2.append({"t": t0, "o": lvl, "h": lvl + 10, "l": lvl - 10, "c": lvl})
    kept, bad = clean_bars(cb2)
    check("Datenfilter: 5 falsche Tage entfernt, Rest bleibt", len(bad) == 5 and len(kept) == 95)
    cb3 = []
    for k in range(900):
        lvl = (4000.0 + k) if 300 <= k < 560 else (14000.0 + 3 * k)   # ein ganzes "Jahr" falscher Index
        t0 = int(datetime(2021, 1, 4, 10, 0, tzinfo=BERLIN).timestamp()) + k * 86400
        cb3.append({"t": t0, "o": lvl, "h": lvl + 10, "l": lvl - 10, "c": lvl})
    kept, bad = clean_bars(cb3)
    check("Datenfilter: ganzer Block mit falschem Index (260 Tage) entfernt", len(bad) == 260 and len(kept) == 640)

    # Grosstest: Simulation mit Stop/Ziel/Zeit auf Tageskerzen
    dd4 = [{"t": k * 86400, "o": 100.0, "h": 100.5, "l": 99.5, "c": 100.0} for k in range(220)]
    dd4.append({"t": 220 * 86400, "o": 100.0, "h": 103.5, "l": 99.8, "c": 103.0})
    ind4 = _indicators(dd4)
    sg = [0] * len(dd4)
    sg[215] = 1
    tr4 = _simulate(dd4, ind4, sg, 1.0, 2.0, 1.0, 0.0, 0.0)
    check("Grosstest-Simulation: Ziel 2:1 bei ATR 1 -> +2 R",
          len(tr4) == 1 and tr4[0]["reason"] == "TP" and abs(tr4[0]["r"] - 2.0) < 1e-9)
    check("Regel-Universum: 144 Regeln", len(scan_rules()) == 144)

    # Walk-Forward: Regel A gut 2017-2019, Regel B gut 2018-2020 -> 2020 waehlt A, 2021 waehlt B
    def _tr(y0, y1, r):
        return [{"t": _yts(y) + k * 86400, "r": r, "m": "X"} for y in range(y0, y1) for k in range(20)]
    resA = _tr(2017, 2020, 1.0) + _tr(2020, 2021, -1.0) + _tr(2021, 2026, 0.0)
    resB = _tr(2017, 2018, -1.0) + _tr(2018, 2021, 0.5) + _tr(2021, 2022, 2.0) + _tr(2022, 2026, 0.0)
    ch, pk = wf_chain([("A", resA), ("B", resB)], years=[2020, 2021])
    check("Walk-Forward: 2020 blind A (-1 R), 2021 blind B (+2 R), keine Vorausschau",
          [x[1] for x in pk] == ["A", "B"] and abs(pk[0][3] + 1.0) < 1e-9 and abs(pk[1][3] - 2.0) < 1e-9)

    # Papier-Signale = identische Ergebnisse wie die Backtest-Simulation
    rg = random.Random(3)
    pdays, pv = [], 100.0
    for k in range(400):
        o_ = pv
        pv += rg.gauss(0.02, 1.0)
        pdays.append({"t": int(datetime(2024, 1, 1, 12, 0, tzinfo=BERLIN).timestamp()) + k * 86400,
                      "o": o_, "h": max(o_, pv) + abs(rg.gauss(0, 0.4)), "l": min(o_, pv) - abs(rg.gauss(0, 0.4)), "c": pv})
    pind = _indicators(pdays)
    for prule in [("t", "ma", 5, 20, 1.0, 3.0, False), ("t", "rsi", 2, 10, 2.0, 1.0, True), ("t", "donchian", 10, None, 1.0, 2.0, False)]:
        psig = _signals(pind, prule[1], prule[2], prule[3])
        ref = [round(t["r"], 9) for t in _simulate(pdays, pind, psig, prule[4], prule[5], 1.0, 0.5, FIN_RATE, trend=prule[6])]
        got, pp = [], None
        for k in range(len(pdays)):
            pp, ev = paper_day(pp, pdays, pind, psig, k, prule, 1.0, 0.5, FIN_RATE)
            if ev and ev[0] == "exit":
                got.append(round(ev[3], 9))
        check("Papier = Backtest (%s, %d Trades)" % (prule[1], len(ref)), got == ref and len(ref) > 3)

    # Konfiguration aus Umgebungsvariablen (GitHub)
    os.environ["ACCOUNT_BALANCE"], os.environ["ACCOUNT_CURRENCY"] = "5000", "EUR"
    ce = load_config()
    del os.environ["ACCOUNT_BALANCE"], os.environ["ACCOUNT_CURRENCY"]
    check("Konfiguration aus Umgebungsvariablen", ce["account_balance"] == 5000.0 and ce["account_currency"] == "EUR")

    # Papier-Ausstieg im Forward-Test
    pos = dict(pair="EURUSD", t=0, dir=1, entry=1.1036, sl=1.1015, tp=1.1078, dist=0.0021,
               stop_pips=21.0, pip=0.0001, spread=1.0, checked=0)
    t0 = int(datetime(2026, 10, 26, 10, 0, tzinfo=BERLIN).timestamp())
    seqb = [{"t": t0, "o": 1.1036, "h": 1.1050, "l": 1.1030, "c": 1.1045},
            {"t": t0 + 900, "o": 1.1045, "h": 1.1080, "l": 1.1040, "c": 1.1075}]
    res = check_paper_exit(pos, seqb, DEFAULTS)
    check("Papier-Trade: Ziel erkannt, R = 2 - 1/21", res and res[2] == "TP" and abs(res[3] - (2 - 1 / 21)) < 1e-6)
    pos2 = dict(pos, checked=0)
    late = [{"t": int(datetime(2026, 10, 26, 21, 45, tzinfo=BERLIN).timestamp()), "o": 1.1040, "h": 1.1045,
             "l": 1.1035, "c": 1.1041}]
    res = check_paper_exit(pos2, late, DEFAULTS)
    check("Papier-Trade: 21:45 -> EOD", res and res[2] == "EOD" and abs(res[1] - 1.1041) < 1e-9)

    # Monte Carlo reproduzierbar
    rs = [2.0, -1.0, -1.0, 2.0, -1.0, 0.3]
    check("Monte Carlo reproduzierbar (Seed 19)", monte_carlo(rs, DEFAULTS) == monte_carlo(rs, DEFAULTS))
    print("\nALLES OK" if ok else "\nTEST FEHLGESCHLAGEN")
    return ok


if __name__ == "__main__":
    cfg = load_config()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if cmd == "backtest":
        cmd_backtest(cfg)
    elif cmd == "live":
        cmd_live(cfg)
    elif cmd == "size":
        cmd_size(cfg, sys.argv[2:])
    elif cmd == "getdata":
        cmd_getdata(sys.argv[2:])
    elif cmd == "papier":
        cmd_papier(cfg, sys.argv[2:])
    elif cmd == "walkforward":
        cmd_walkforward(cfg, sys.argv[2:])
    elif cmd == "scan":
        cmd_scan(cfg, sys.argv[2:])
    elif cmd == "runde2":
        cmd_runde2(cfg, sys.argv[2:])
    elif cmd == "ideen":
        cmd_ideen(cfg, sys.argv[2:])
    elif cmd == "check":
        cmd_check(cfg, sys.argv[2:])
    elif cmd == "diagnose":
        cmd_diagnose(cfg, sys.argv[2:])
    elif cmd == "trend":
        cmd_trend(cfg, sys.argv[2:])
    elif cmd == "hist":
        cmd_hist(cfg, sys.argv[2:])
    elif cmd == "oblive":
        cmd_oblive(cfg)
    elif cmd == "journal":
        cmd_journal(cfg)
    elif cmd == "telegramtest":
        cmd_telegramtest(cfg)
    elif cmd == "ob":
        cmd_ob(cfg)
    elif cmd == "obmulti":
        cmd_obmulti(cfg)
    elif cmd == "multi":
        cmd_multi(cfg)
    elif cmd == "selftest":
        sys.exit(0 if cmd_selftest() else 1)
    else:
        print(__doc__)
