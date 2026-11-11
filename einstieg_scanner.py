"""Einstiegs-Scanner fuer kurze Knock-out-Trades (Schattenmodus, kein Echtgeld).

Aktien  (NVDA, MSFT, META, AMZN, AAPL) – Ruecksetzer Long (IBS):
    Signal zum Schluss: IBS < 0,2 und Schluss > SMA200.
    Ausstieg zum Schluss: Schluss > Hoch des Vortags, spaetestens nach 10 Handelstagen.
Krypto (BTC, ETH) – Ausbruch Long (am 12.11.2026 entfernt, ab 2022 kein Vorteil; nur noch Pruefcode):
    Signal zum Schluss: Schluss > hoechstes Hoch der 20 Tage davor und Schluss > SMA200.
    Ausstieg zum Schluss: Schluss < tiefstes Tief der 10 Tage davor, spaetestens nach 20 Tagen.

Logik identisch zu einstieg_backtest.py (Regeln IBS_L und BO_L). Jeder Tag wird genau
einmal verarbeitet (Zustand in einstieg_state.json), Journal in einstieg_journal.csv.
Ergebnis je Trade: % ohne Hebel nach Kosten und Knock-out Hebel 5 (Schwelle 20 % unter Einstieg).
Beim allerersten Lauf: einmaliger Krypto-Check "Ausbruch Long nur ab 2022".

Aufruf: python einstieg_scanner.py            (normaler Lauf)
        python einstieg_scanner.py selbsttest (Tag-fuer-Tag-Simulation gegen den Backtest)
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
MARKETS = {
    "NVDA": dict(yahoo="NVDA", rule="IBS_L", kind="stock"),
    "MSFT": dict(yahoo="MSFT", rule="IBS_L", kind="stock"),
    "META": dict(yahoo="META", rule="IBS_L", kind="stock"),
    "AMZN": dict(yahoo="AMZN", rule="IBS_L", kind="stock"),
    "AAPL": dict(yahoo="AAPL", rule="IBS_L", kind="stock"),
}
# Krypto (BTC, ETH, Ausbruch Long) am 12.11.2026 entfernt: ab 2022 kein Vorteil gegen Zufall (24 %).
CRYPTO_OFF = {"BTC": dict(yahoo="BTC-USD", rule="BO_L", kind="crypto"),
              "ETH": dict(yahoo="ETH-USD", rule="BO_L", kind="crypto")}
RULE_NAME = {"IBS_L": "Rücksetzer", "BO_L": "Ausbruch"}
COST = 0.0005          # Spread ohne Hebel
FIN_PA = 0.07          # Haltekosten p.a. je Kalendernacht
LEV = 5                # Knock-out-Hebel fuer die Schatten-Rechnung
KO_SPREAD = {"stock": 0.01, "crypto": 0.02}
FREIGABE_TRADES, FREIGABE_PF = 20, 1.2


# ---------------------------------------------------------------- Daten
def load_yahoo(t, period="2y"):
    import yfinance as yf
    err = None
    for k in range(3):
        try:
            d = yf.download(t, period=period, interval="1d", auto_adjust=True, progress=False, threads=False)
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            d = d.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
            if len(d) > 250:
                d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
                return d[~d.index.duplicated(keep="last")]
        except Exception as e:
            err = e
        time.sleep(3 + 5 * k)
    raise RuntimeError(f"Yahoo {t}: {err}")


def complete_only(d, kind, now_utc):
    """Nur abgeschlossene Tageskerzen behalten."""
    last = d.index[-1].date()
    if kind == "crypto":
        done = last < now_utc.date()
    else:
        ny = now_utc.astimezone(ZoneInfo("America/New_York"))
        done = last < ny.date() or (last == ny.date() and ny.hour * 60 + ny.minute >= 16 * 60 + 10)
    return d if done else d.iloc[:-1]


# ---------------------------------------------------------------- Regeln (wie einstieg_backtest.py)
def indicators(d):
    h, l, c = d["high"].values, d["low"].values, d["close"].values
    rng = h - l
    return dict(
        h=h, l=l, c=c,
        sma200=pd.Series(c).rolling(200).mean().values,
        ibs=np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5),
        hh20=pd.Series(h).rolling(20).max().shift(1).values,
        ll10=pd.Series(l).rolling(10).min().shift(1).values,
    )


def entry_signal(rule, x, i):
    if i < 200 or np.isnan(x["sma200"][i]) or not x["c"][i] > x["sma200"][i]:
        return False, ""
    if rule == "IBS_L":
        return bool(x["ibs"][i] < 0.2), f"IBS {x['ibs'][i]:.2f}"
    return bool(x["c"][i] > x["hh20"][i]), f"neues 20-Tage-Hoch über {x['hh20'][i]:,.2f}"


def exit_signal(rule, x, j, held):
    if rule == "IBS_L" and x["c"][j] > x["h"][j - 1]:
        return True, "Schluss über Vortageshoch"
    if rule == "BO_L" and x["c"][j] < x["ll10"][j]:
        return True, "Schluss unter 10-Tage-Tief"
    maxd = 10 if rule == "IBS_L" else 20
    if held >= maxd:
        return True, f"Zeitstopp {maxd} Tage"
    return False, ""


def trade_result(d, x, e_idx, x_idx, kind):
    c, l = x["c"], x["l"]
    nights = (d.index[x_idx] - d.index[e_idx]).days
    r = c[x_idx] / c[e_idx] - 1 - COST - FIN_PA / 365 * nights
    knocked = bool((l[e_idx + 1:x_idx + 1] <= c[e_idx] * (1 - 1 / LEV)).any())
    ko = -1.0 if knocked else max(-1.0, LEV * (c[x_idx] / c[e_idx] - 1 - FIN_PA / 365 * nights) - KO_SPREAD[kind])
    return r, ko, knocked


def process_day(st, name, m, d, x, i, events):
    day = str(d.index[i].date())
    pos = st["pos"].get(name)
    if pos:
        e_idx = int(np.searchsorted(d.index.values, np.datetime64(pos["entry_day"])))
        held = i - e_idx
        ex, why = exit_signal(m["rule"], x, i, held)
        if ex:
            r, ko, knocked = trade_result(d, x, e_idx, i, m["kind"])
            st["trades"].append(dict(markt=name, regel=RULE_NAME[m["rule"]], einstieg_tag=pos["entry_day"],
                                     einstieg=pos["entry"], ausstieg_tag=day, ausstieg=round(float(x["c"][i]), 4),
                                     tage=held, prozent=round(r * 100, 2), ko5_prozent=round(ko * 100, 1),
                                     ausgeknockt=knocked, grund=why))
            st["pos"][name] = None
            ko_txt = "ausgeknockt ❌" if knocked else f"{ko * 100:+.1f} % vom Einsatz"
            events.append(f"⬅️ *{name}* Long schließen ({why}) – {r * 100:+.2f} % ohne Hebel · KO Hebel 5: {ko_txt}")
        return
    sig, info = entry_signal(m["rule"], x, i)
    if sig:
        c = float(x["c"][i])
        st["pos"][name] = dict(entry_day=day, entry=round(c, 4))
        events.append(f"➡️ *{name}* Long – {RULE_NAME[m['rule']]} ({info}) · Kurs {c:,.2f} · "
                      f"KO-Schwelle für Hebel 5 um {c * (1 - 1 / LEV):,.2f}")


def run(data, st, markets=None):
    events = []
    for name, m in (markets or MARKETS).items():
        if name not in data:
            continue
        d, x = data[name]
        last = st["last_day"].get(name)
        for i in range(len(d)):
            day = str(d.index[i].date())
            if last is not None and day <= last:
                continue
            process_day(st, name, m, d, x, i, events)
            st["last_day"][name] = day
    return events


# ---------------------------------------------------------------- Einmaliger Krypto-Check ab 2022
def crypto_check_2022():
    lines = ["🔎 *Einmaliger Check: Krypto-Ausbruch nur ab 2022* (Yahoo-Daten)"]
    rng = np.random.default_rng(5)
    tot_r, tot_rand, n_all = 0.0, np.zeros(1000), 0
    for name in ("BTC", "ETH"):
        d = load_yahoo(CRYPTO_OFF[name]["yahoo"], period="max")
        d = d[d.index >= "2017-01-01"]
        x = indicators(d)
        st = dict(last_day={name: str(d.index[199].date())}, pos={name: None}, trades=[])
        run({name: (d, x)}, st, CRYPTO_OFF)
        T = [t for t in st["trades"] if t["einstieg_tag"] >= "2022-01-01"]
        r = np.array([t["prozent"] for t in T]) / 100
        held = np.array([t["tage"] for t in T])
        lo = int(np.searchsorted(d.index.values, np.datetime64("2022-01-01")))
        c, days = x["c"], d.index.values.astype("datetime64[D]").astype(np.int64)
        rand = np.zeros(1000)
        if len(held):
            for k in range(1000):
                s = rng.integers(lo, len(c) - held)
                e = s + held
                rand[k] = (c[e] / c[s] - 1 - COST - FIN_PA / 365 * (days[e] - days[s])).sum()
        better = (rand >= r.sum()).mean() * 100 if len(r) else float("nan")
        ko = [t["ko5_prozent"] for t in T]
        lines.append(f"{name}: {len(r)} Trades · Ø {r.mean() * 100 if len(r) else 0:+.2f} % je Trade · "
                     f"Zufall besser in {better:.0f} % · KO Hebel 5 Ø {np.mean(ko) if ko else 0:+.1f} %, "
                     f"ausgeknockt {sum(t['ausgeknockt'] for t in T)}×")
        tot_r += r.sum()
        tot_rand += rand
        n_all += len(r)
    lines.append(f"Zusammen: {n_all} Trades · Zufall besser in {(tot_rand >= tot_r).mean() * 100:.0f} % "
                 "(unter 5 % = Vorteil auch nach 2022)")
    return "\n".join(lines)


# ---------------------------------------------------------------- Nachricht
def pf_txt(p):
    return "–" if p is None else ("kein Verlust bisher" if p >= 99 else f"{p:.2f}")


def stats(rs):
    if len(rs) == 0:
        return None
    rs = np.asarray(rs)
    w, lo = rs[rs > 0].sum(), -rs[rs < 0].sum()
    return float(w / lo) if lo > 0 else (99.0 if w > 0 else None)


def message(st, data, events):
    lines = [f"🎯 *Einstiegs-Scanner* (Schattenmodus, kein Echtgeld) – Start {st['start']}", ""]
    if events:
        lines.append("Neue Signale (Knock-out bei Trade Republic bis 23 Uhr handelbar):")
        lines += events
    else:
        lines.append("Heute kein neues Signal.")
    open_lines = []
    for name, pos in st["pos"].items():
        if pos and name in data:
            d, x = data[name]
            c = x["c"][-1]
            held = int((d.index > pd.Timestamp(pos["entry_day"])).sum())
            open_lines.append(f"• {name} Long seit {pd.Timestamp(pos['entry_day']):%d.%m.} @ {pos['entry']:,.2f} "
                              f"(Tag {held}, aktuell {(c / pos['entry'] - 1) * 100:+.2f} %)")
    lines += ["", "Offen: " + ("keine Position" if not open_lines else "")] + open_lines
    tr = st["trades"]
    rs = [t["prozent"] for t in tr]
    kos = [t["ko5_prozent"] for t in tr]
    pf = stats(rs)
    lines += ["", f"Bilanz seit Start: {len(tr)} Trades · ohne Hebel {sum(rs):+.2f} % · "
                  f"KO Hebel 5 Ø {np.mean(kos) if kos else 0:+.1f} % vom Einsatz je Trade"]
    for name in MARKETS:
        g = [t["prozent"] for t in tr if t["markt"] == name]
        if g:
            lines.append(f"• {name}: {len(g)} Trades, {sum(g):+.2f} %, PF {pf_txt(stats(g))}")
    ok1, ok2, ok3 = len(tr) >= FREIGABE_TRADES, sum(rs) > 0, (pf is not None and pf > FREIGABE_PF)
    lines += ["", "🎯 Freigabe-Check (Echtgeld erst, wenn alle 3 erfüllt):",
              f"{'✅' if ok1 else '⬜'} Trades: {len(tr)}/{FREIGABE_TRADES}",
              f"{'✅' if ok2 else '⬜'} Ergebnis: {sum(rs):+.2f} % (Ziel: über 0)",
              f"{'✅' if ok3 else '⬜'} Profit Factor: {pf_txt(pf)} (Ziel: über {FREIGABE_PF})",
              "✅ Freigegeben" if (ok1 and ok2 and ok3) else "⏳ Noch nicht freigegeben – weiter im Schattenmodus"]
    return "\n".join(lines)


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
    cols = ["markt", "regel", "einstieg_tag", "einstieg", "ausstieg_tag", "ausstieg", "tage", "prozent",
            "ko5_prozent", "ausgeknockt", "grund"]
    with open(JOURNAL, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for t in trades:
            w.writerow(t)


# ---------------------------------------------------------------- Ablauf
def main():
    if len(sys.argv) > 1 and sys.argv[1] == "selbsttest":
        return selbsttest()
    now = datetime.now(timezone.utc)
    first = not os.path.exists(STATE)
    st = json.load(open(STATE)) if not first else dict(start=None, last_day={}, pos={n: None for n in MARKETS}, trades=[])
    data, errors = {}, []
    for name, m in MARKETS.items():
        try:
            d = complete_only(load_yahoo(m["yahoo"]), m["kind"], now)
            data[name] = (d, indicators(d))
            time.sleep(1)
        except Exception as e:
            errors.append(f"{name}: {e}")
            print("FEHLER", name, e, flush=True)
    if not data:
        telegram("⚠️ Einstiegs-Scanner: keine Daten. " + "; ".join(errors))
        sys.exit(1)
    if first:
        for name, (d, _) in data.items():
            st["last_day"][name] = str(d.index[-2].date())  # nur ab dem letzten fertigen Tag
        st["start"] = str(now.date())
        try:
            telegram(crypto_check_2022())
        except Exception as e:
            print("Krypto-Check fehlgeschlagen:", e)
    before = dict(st["last_day"])
    events = run(data, st)
    if st["last_day"] == before:
        print("Kein neuer fertiger Tag.")
        return
    json.dump(st, open(STATE, "w"), indent=1)
    write_journal(st["trades"])
    # Aktien-Lauf (abends) meldet immer den Stand; Krypto-Lauf (nachts) nur bei Signalen
    stock_run = now.hour >= 20 and now.hour < 23
    if events or stock_run or first:
        text = message(st, data, events)
        if errors:
            text += "\n\n⚠️ Datenfehler: " + "; ".join(errors)
        print(text)
        telegram(text)


# ---------------------------------------------------------------- Selbsttest gegen Backtest
def selbsttest():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import einstieg_backtest as bt
    rng = np.random.default_rng(9)
    for name in ("NVDA", "BTC"):
        m = MARKETS.get(name) or CRYPTO_OFF[name]
        n = 1500
        idx = pd.bdate_range("2019-01-01", periods=n) if m["kind"] == "stock" else pd.date_range("2019-01-01", periods=n)
        c = 100 * np.exp(np.cumsum(rng.normal(0.0006, 0.025, n)))
        o = np.r_[c[0], c[:-1]]
        d = pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n))),
                          "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n))), "close": c}, index=idx)
        T = bt.trades(d, m["rule"])
        bt_tr = [(str(d.index[i].date()), str(d.index[j].date())) for i, j in T]
        st = dict(start="t", last_day={name: str(d.index[199].date())}, pos={name: None}, trades=[])
        for k in range(200, len(d)):
            dk = d.iloc[:k + 1]
            run({name: (dk, indicators(dk))}, st, {name: m})
        bot_tr = [(t["einstieg_tag"], t["ausstieg_tag"]) for t in st["trades"]]
        same = bot_tr == bt_tr[:len(bot_tr)] and len(bt_tr) - len(bot_tr) <= 1
        # Renditen gleich?
        r_bt = [bt.ret_notional(d, i, j, m["kind"], 1) * 100 for i, j in T][:len(bot_tr)]
        r_bot = [t["prozent"] for t in st["trades"]]
        same_r = np.allclose(np.round(r_bt, 2), r_bot, atol=0.011)
        print(f"{name} ({RULE_NAME[m['rule']]}): Backtest {len(bt_tr)} Trades, Bot {len(bot_tr)}, "
              f"Ein-/Ausstiege identisch: {same}, Renditen identisch: {same_r}")
    st = dict(start="2026-11-12", last_day={}, pos={k: None for k in MARKETS}, trades=[])
    st["pos"]["META"] = dict(entry_day="2026-11-10", entry=612.4)
    st["trades"] = [dict(markt="NVDA", regel="Rücksetzer", einstieg_tag="a", einstieg=1, ausstieg_tag="b", ausstieg=1,
                         tage=2, prozent=1.84, ko5_prozent=8.2, ausgeknockt=False, grund="Schluss über Vortageshoch")]
    dd = pd.DataFrame({"high": [620.0, 625], "low": [600.0, 610], "close": [610.0, 621.5]},
                      index=pd.to_datetime(["2026-11-10", "2026-11-11"]))
    print("\n--- Beispielnachricht ---\n" + message(st, {"META": (dd, indicators(dd))},
          ["➡️ *NVDA* Long – Rücksetzer (IBS 0.12) · Kurs 182.40 · KO-Schwelle für Hebel 5 um 145.92"]))


if __name__ == "__main__":
    main()
