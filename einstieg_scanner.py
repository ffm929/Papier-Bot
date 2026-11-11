"""Einstiegs-Scanner v2 fuer kurze Knock-out-Trades (Schattenmodus, kein Echtgeld).

Universum: 100 grosse Nasdaq-Aktien (feste Liste, identisch zum Nasdaq-100-Backtest).
Regel je Aktie (Ruecksetzer Long, IBS):
    Signal zum Schluss: IBS < 0,2 und Schluss > SMA200.
    Ausstieg zum Schluss: Schluss > Hoch des Vortags, spaetestens nach 10 Handelstagen.
Rangliste (wie im Backtest getestet): Pro Tag hoechstens 3 neue Trades, hoechstens 5 gleichzeitig
    offen. Bei mehr Signalen gewinnen die Aktien mit dem staerksten Aufwaertstrend
    (Abstand Schluss zur SMA200). Jede Aktie laeuft ihre Regel auch dann "virtuell" weiter,
    wenn ihr Signal nicht genommen wurde – genau wie in der Backtest-Simulation.
Backtest 2012–2025: Ø +0,53 % je Trade ohne Hebel, PF 1,43, Zufallsauswahl besser in 0 %.

Aufruf: python einstieg_scanner.py            (normaler Lauf)
        python einstieg_scanner.py selbsttest (Vergleich mit der Ranglisten-Simulation)
"""
import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

STATE = "einstieg_state.json"
JOURNAL = "einstieg_journal.csv"
UNIVERSE = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
            "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
            "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
            "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
            "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()
MAX_NEW, MAX_OPEN, MAX_DAYS = 3, 5, 10
COST, FIN_PA, LEV, KO_SPREAD = 0.0005, 0.07, 5, 0.01
FREIGABE_TRADES, FREIGABE_PF = 20, 1.2


# ---------------------------------------------------------------- Daten
def load_all(tickers, period="2y"):
    import yfinance as yf
    out = {}
    for k in range(0, len(tickers), 25):
        chunk = tickers[k:k + 25]
        d = None
        for attempt in range(3):
            try:
                d = yf.download(chunk, period=period, interval="1d", auto_adjust=True, progress=False,
                                group_by="ticker", threads=True)
                break
            except Exception as e:
                print("Yahoo-Fehler", e, flush=True)
                time.sleep(5 + 10 * attempt)
        if d is None:
            continue
        for t in chunk:
            try:
                x = d[t] if isinstance(d.columns, pd.MultiIndex) else d
                x = x.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
                x.index = pd.to_datetime(x.index).tz_localize(None).normalize()
                x = x[~x.index.duplicated(keep="last")]
                if len(x) >= 220:
                    out[t] = x
            except Exception:
                pass
        time.sleep(2)
    return out


def complete_only(d, now_utc):
    ny = now_utc.astimezone(ZoneInfo("America/New_York"))
    last = d.index[-1].date()
    done = last < ny.date() or (last == ny.date() and ny.hour * 60 + ny.minute >= 16 * 60 + 10)
    return d if done else d.iloc[:-1]


def indicators(d):
    h, l, c = d["high"].values, d["low"].values, d["close"].values
    rng = h - l
    sma = pd.Series(c).rolling(200).mean().values
    return dict(h=h, l=l, c=c, sma200=sma, ibs=np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5),
                pos={dt: k for k, dt in enumerate(d.index.strftime("%Y-%m-%d"))}, idx=d.index)


# ---------------------------------------------------------------- Kern: ein Handelstag fuer alle Aktien
def process_day(st, data, day, events, live=True):
    exited, cands = set(), []
    # 1) Ausstiege (virtuell und genommen)
    for t, x in data.items():
        i = x["pos"].get(day)
        if i is None:
            continue
        v = st["virt"].get(t)
        if v:
            e = x["pos"].get(v)
            if e is None:  # Einstiegstag nicht mehr in den Daten -> sicherheitshalber beenden
                st["virt"][t] = None
                continue
            held = i - e
            why = "Schluss über Vortageshoch" if x["c"][i] > x["h"][i - 1] else (
                f"Zeitstopp {MAX_DAYS} Tage" if held >= MAX_DAYS else "")
            if why:
                st["virt"][t] = None
                exited.add(t)
                tk = st["taken"].pop(t, None)
                if tk:
                    nights = (x["idx"][i] - x["idx"][e]).days
                    r = x["c"][i] / x["c"][e] - 1 - COST - FIN_PA / 365 * nights
                    knocked = bool((x["l"][e + 1:i + 1] <= x["c"][e] * (1 - 1 / LEV)).any())
                    ko = -1.0 if knocked else max(-1.0, LEV * (x["c"][i] / x["c"][e] - 1 - FIN_PA / 365 * nights) - KO_SPREAD)
                    st["trades"].append(dict(aktie=t, einstieg_tag=tk["entry_day"], einstieg=tk["entry"], ausstieg_tag=day,
                                             ausstieg=round(float(x["c"][i]), 2), tage=held, prozent=round(r * 100, 2),
                                             ko5_prozent=round(ko * 100, 1), ausgeknockt=knocked, grund=why))
                    if live:
                        ko_txt = "ausgeknockt ❌" if knocked else f"{ko * 100:+.1f} % vom Einsatz"
                        events["exit"].append(f"⬅️ *{t}* schließen ({why}) – {r * 100:+.2f} % ohne Hebel · KO Hebel 5: {ko_txt}")
    # 2) Neue Signale
    for t, x in data.items():
        i = x["pos"].get(day)
        if i is None or i < 200 or st["virt"].get(t) or t in exited:
            continue
        if x["ibs"][i] < 0.2 and x["c"][i] > x["sma200"][i]:
            cands.append((float(x["c"][i] / x["sma200"][i] - 1), t, i))
    cands.sort(key=lambda z: -z[0])
    free = min(MAX_NEW, MAX_OPEN - len(st["taken"]))
    for k, (trend, t, i) in enumerate(cands):
        st["virt"][t] = day
        x = data[t]
        if k < free and st["take"]:
            c = float(x["c"][i])
            st["taken"][t] = dict(entry_day=day, entry=round(c, 2))
            if live:
                events["entry"].append(f"➡️ *{t}* Long – Rücksetzer (IBS {x['ibs'][i]:.2f}, Trend +{trend * 100:.0f} % über SMA200) · "
                                       f"Kurs {c:,.2f} · KO-Schwelle Hebel 5 um {c * (1 - 1 / LEV):,.2f}")
    if live:
        events["skipped"] += max(0, len(cands) - max(free, 0))


def all_days(data):
    return sorted({d for x in data.values() for d in x["pos"]})


# ---------------------------------------------------------------- Nachricht
def pf(rs):
    rs = np.asarray(rs, dtype=float)
    if len(rs) == 0:
        return None
    w, lo = rs[rs > 0].sum(), -rs[rs < 0].sum()
    return float(w / lo) if lo > 0 else (99.0 if w > 0 else None)


def pf_txt(p):
    return "–" if p is None else ("kein Verlust bisher" if p >= 99 else f"{p:.2f}")


def message(st, data, events, day):
    L = [f"🎯 *Einstiegs-Scanner Nasdaq-100* (Schattenmodus) – Start {st['start']}",
         f"Handelstag {pd.Timestamp(day):%d.%m.%Y} · {len(data)} Aktien geprüft", ""]
    if events["entry"] or events["exit"]:
        L.append("Signale (Knock-out bei Trade Republic bis 23 Uhr handelbar):")
        L += events["exit"] + events["entry"]
    else:
        L.append("Heute kein neues Signal.")
    if events["skipped"]:
        L.append(f"({events['skipped']} weitere Rücksetzer nicht genommen – Rangliste/Limit 5 offene)")
    L += ["", f"Offen ({len(st['taken'])}/{MAX_OPEN}):" + (" keine" if not st["taken"] else "")]
    for t, tk in st["taken"].items():
        if t in data:
            x = data[t]
            held = int((x["idx"] > pd.Timestamp(tk["entry_day"])).sum())
            L.append(f"• {t} seit {pd.Timestamp(tk['entry_day']):%d.%m.} @ {tk['entry']:,.2f} "
                     f"(Tag {held}/{MAX_DAYS}, aktuell {(x['c'][-1] / tk['entry'] - 1) * 100:+.2f} %)")
    tr = st["trades"]
    rs = [t["prozent"] for t in tr]
    kos = [t["ko5_prozent"] for t in tr]
    p = pf(rs)
    L += ["", f"Bilanz seit Start: {len(tr)} Trades · Treffer {np.mean([r > 0 for r in rs]) * 100 if rs else 0:.0f} % · "
              f"ohne Hebel Ø {np.mean(rs) if rs else 0:+.2f} % · KO Hebel 5 Ø {np.mean(kos) if kos else 0:+.1f} % vom Einsatz"]
    ok1, ok2, ok3 = len(tr) >= FREIGABE_TRADES, sum(rs) > 0, (p is not None and p > FREIGABE_PF)
    L += ["", "🎯 Freigabe-Check (Echtgeld erst, wenn alle 3 erfüllt):",
          f"{'✅' if ok1 else '⬜'} Trades: {len(tr)}/{FREIGABE_TRADES}",
          f"{'✅' if ok2 else '⬜'} Ergebnis: {sum(rs):+.2f} % (Ziel: über 0)",
          f"{'✅' if ok3 else '⬜'} Profit Factor: {pf_txt(p)} (Ziel: über {FREIGABE_PF})",
          "✅ Freigegeben" if (ok1 and ok2 and ok3) else "⏳ Noch nicht freigegeben – weiter im Schattenmodus"]
    return "\n".join(L)


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("(kein Telegram)\n" + text)
        return
    for md in (True, False):
        body = {"chat_id": chat, "text": text if md else text.replace("*", "")}
        if md:
            body["parse_mode"] = "Markdown"
        req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=30).read()
            return
        except Exception as e:
            print("Telegram-Fehler:", e)


def write_journal(trades):
    cols = ["aktie", "einstieg_tag", "einstieg", "ausstieg_tag", "ausstieg", "tage", "prozent", "ko5_prozent",
            "ausgeknockt", "grund"]
    with open(JOURNAL, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for t in trades:
            w.writerow({k: t.get(k) for k in cols})


# ---------------------------------------------------------------- Ablauf
def new_state(start):
    return dict(version=2, start=start, last_day=None, virt={}, taken={}, trades=[], take=True)


def warmup(st, data, until_day):
    """Virtuelle Trades bis einschliesslich until_day nachspielen, ohne etwas zu 'nehmen'."""
    keep, st["take"] = dict(st["taken"]), False
    st["taken"] = {}
    for d in all_days(data):
        if d > until_day:
            break
        process_day(st, data, d, None, live=False)
    st["taken"], st["take"] = keep, True
    # migrierte offene Trades auch virtuell offen halten
    for t, tk in keep.items():
        st["virt"][t] = tk["entry_day"]
    st["last_day"] = until_day


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "selbsttest":
        return selbsttest()
    now = datetime.now(timezone.utc)
    raw = load_all(UNIVERSE)
    data = {}
    for t, d in raw.items():
        d = complete_only(d, now)
        if len(d) >= 220:
            data[t] = indicators(d)
    if len(data) < 50:
        telegram(f"⚠️ Einstiegs-Scanner: nur {len(data)} Aktien geladen – Lauf abgebrochen.")
        sys.exit(1)
    days = all_days(data)
    old = json.load(open(STATE)) if os.path.exists(STATE) else None
    if not old or old.get("version") != 2:
        st = new_state(old["start"] if old and old.get("start") else str(now.date()))
        if old:  # Migration aus Version 1: offene Positionen (z. B. MSFT, AMZN) uebernehmen
            for t, p in (old.get("pos") or {}).items():
                if p and t in data:
                    st["taken"][t] = dict(entry_day=p["entry_day"], entry=p["entry"])
            st["trades"] = [dict(aktie=t.get("markt"), **{k: t[k] for k in t if k not in ("markt", "regel")})
                            for t in old.get("trades", [])]
            start_day = max(v for v in old.get("last_day", {}).values()) if old.get("last_day") else days[-2]
        else:
            start_day = days[-2]
        warmup(st, data, start_day)
    else:
        st = old
    new_days = [d for d in days if d > st["last_day"]]
    if not new_days:
        print("Kein neuer fertiger Handelstag.")
        return
    events = dict(entry=[], exit=[], skipped=0)
    for d in new_days:
        process_day(st, data, d, events)
        st["last_day"] = d
    json.dump(st, open(STATE, "w"), indent=1)
    write_journal(st["trades"])
    text = message(st, data, events, new_days[-1])
    print(text)
    telegram(text)


# ---------------------------------------------------------------- Selbsttest gegen die Ranglisten-Simulation
def selbsttest():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import nasdaq100_backtest as bt
    rng = np.random.default_rng(4)
    raw = {f"T{k}": bt.synthetic(1600, k + 100) for k in range(25)}
    # Referenz: Backtest-Trades je Aktie + Ranglisten-Auswahl (stärkster Trend, max 3 neu / 5 offen)
    rows = []
    for t, D in raw.items():
        for i, j, ibs, trend in bt.trades(D):
            rows.append(dict(t=t, e=D.index[i], x=D.index[j], trend=trend))
    df = pd.DataFrame(rows)
    open_x, ref = [], set()
    for d, g in sorted(df.groupby("e"), key=lambda z: z[0]):
        open_x = [x for x in open_x if x > d]
        free = min(MAX_NEW, MAX_OPEN - len(open_x))
        if free <= 0:
            continue
        g = g.sort_values("trend", ascending=False).iloc[:free]
        ref |= {(r.t, str(r.e.date()), str(r.x.date())) for r in g.itertuples()}
        open_x += list(g["x"])
    # Bot Tag fuer Tag
    data = {t: indicators(D) for t, D in raw.items()}
    st = new_state("test")
    st["last_day"] = "0000"
    events = dict(entry=[], exit=[], skipped=0)
    for d in all_days(data):
        process_day(st, data, d, events, live=False)
    bot = {(t["aktie"], t["einstieg_tag"], t["ausstieg_tag"]) for t in st["trades"]}
    last = max(all_days(data))
    ref_closed = {r for r in ref if r[2] < last}
    bot_closed = {r for r in bot if r[2] < last}
    print(f"Referenz {len(ref_closed)} Trades, Bot {len(bot_closed)} Trades, identisch: {ref_closed == bot_closed}")
    if ref_closed != bot_closed:
        print("nur Referenz:", sorted(ref_closed - bot_closed)[:5])
        print("nur Bot:", sorted(bot_closed - ref_closed)[:5])


if __name__ == "__main__":
    main()
