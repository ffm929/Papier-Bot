"""Einstiegs-Scanner v3 fuer kurze Knock-out-Trades (Schattenmodus, kein Echtgeld).

Universum: S&P 500 (Liste wird bei jedem Lauf geladen; Reserve: zuletzt gespeicherte Liste im Stand,
danach die alte Nasdaq-Liste). Offene Trades auf Aktien ausserhalb des S&P 500 laufen normal zu Ende.
Regel je Aktie (Ruecksetzer Long, IBS) – unveraendert:
    Signal zum Schluss: IBS < 0,2 und Schluss > SMA200.
    Ausstieg zum Schluss: Schluss > Hoch des Vortags, spaetestens nach 10 Handelstagen.
Rangliste: Pro Tag hoechstens 3 neue Trades, hoechstens 5 gleichzeitig offen; bei mehr Signalen gewinnen
    die Aktien mit dem staerksten Aufwaertstrend (Abstand Schluss zur SMA200). Jede Aktie laeuft ihre
    Regel auch dann "virtuell" weiter, wenn ihr Signal nicht genommen wurde – wie in der Backtest-Simulation.
Backtest S&P 500 (2016–2025, KO inkl. Vor-/Nachboerse): ohne Hebel Ø +0,40 % (2016–20) / +0,43 % (2021–25)
    je Trade, Zufallsauswahl besser in 0 %. Gemeldet werden KO-Schwellen fuer Hebel 5 und Hebel 10.

Aufruf: python einstieg_scanner.py            (normaler Lauf)
        python einstieg_scanner.py selbsttest (Vergleich mit der Ranglisten-Simulation)
"""
import csv
import io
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
NDX_FALLBACK = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
                "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
                "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
                "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
                "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()
SP500_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
SP500_WIKI = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
MAX_NEW, MAX_OPEN, MAX_DAYS = 3, 5, 10
COST, FIN_PA = 0.0005, 0.07
LEVS = {5: 0.01, 10: 0.02}          # Hebel -> Spread-Kosten in % vom Einsatz (je 0,2 % auf den Basiswert)
FREIGABE_TRADES, FREIGABE_PF = 20, 1.2
# Empfehlung je Signal: Hebel 10 nur bei ruhigen Aktien (ATR14 <= 2 % vom Kurs), sonst Hebel 5.
# Einsatz = maximaler Verlust (Knock-out = Totalverlust). Aenderbar ueber die Repo-Variable EINSATZ_EUR.
ATR_MAX_HEBEL10 = 0.02
# Datenpruefung (28.11.2026, Anlass TECH 25.11.: Schwankung 0,2 %/Tag, IBS 0,00 -> eingefrorene Yahoo-Kerzen):
# Aktie wird an diesem Tag uebersprungen, wenn die Signalkerze keine Spanne hat, die Schwankung (ATR14) unter
# 0,5 % vom Kurs liegt oder in den letzten 14 Tagen mehr als 1 Kerze ohne Spanne / mehr als 2 unveraenderte
# Schlusskurse vorkommen. Normale S&P-500-Aktien liegen bei ~1-4 %/Tag.
MIN_ATR_P, MAX_ZERO_RANGE, MAX_STALE = 0.005, 1, 2
try:
    EINSATZ_EUR = float(os.environ.get("EINSATZ_EUR") or 100)
except ValueError:
    EINSATZ_EUR = 100.0


# ---------------------------------------------------------------- Aktienliste
def _ok(lst):
    return 480 <= len(lst) <= 520


def sp500_list(old):
    """Liefert (Yahoo-Ticker, Quelle, frisch geladen?)."""
    hdr = {"User-Agent": "Mozilla/5.0 (einstieg-scanner)"}
    try:
        txt = urllib.request.urlopen(urllib.request.Request(SP500_CSV, headers=hdr), timeout=30).read().decode()
        rows = list(csv.DictReader(io.StringIO(txt)))
        tick = sorted({r["Symbol"].strip().replace(".", "-") for r in rows if r.get("Symbol")})
        if _ok(tick):
            return tick, "S&P-500-Liste", True
    except Exception as e:
        print("S&P-Liste (CSV) nicht geladen:", e, flush=True)
    try:
        html = urllib.request.urlopen(urllib.request.Request(SP500_WIKI, headers=hdr), timeout=30).read().decode("utf-8", "ignore")
        t = pd.read_html(io.StringIO(html))[0]
        col = [c for c in t.columns if str(c).lower() in ("symbol", "ticker")][0]
        tick = sorted({str(s).strip().replace(".", "-") for s in t[col]})
        if _ok(tick):
            return tick, "S&P-500-Liste (Wikipedia)", True
    except Exception as e:
        print("S&P-Liste (Wikipedia) nicht geladen:", e, flush=True)
    if old and old.get("universe_list") and _ok(old["universe_list"]):
        return list(old["universe_list"]), "gespeicherte S&P-500-Liste", False
    return list(NDX_FALLBACK), "Reserve: alte Nasdaq-Liste", False


# ---------------------------------------------------------------- Daten
def load_all(tickers, period="2y"):
    import yfinance as yf
    out = {}
    for k in range(0, len(tickers), 50):
        chunk = tickers[k:k + 50]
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
    prev = np.r_[c[0], c[:-1]]
    tr = np.maximum(rng, np.maximum(np.abs(h - prev), np.abs(l - prev)))
    atr = pd.Series(tr).rolling(14).mean().values
    return dict(h=h, l=l, c=c, sma200=sma, atr=atr, ibs=np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5),
                pos={dt: k for k, dt in enumerate(d.index.strftime("%Y-%m-%d"))}, idx=d.index)


def daten_ok(x, i):
    """False bei unplausiblen Kursdaten (eingefrorene/leere Kerzen) an Tag i."""
    if i < 15:
        return False
    c = x["c"][i]
    atr = x["atr"][i]
    if not (np.isfinite(atr) and c > 0) or atr / c < MIN_ATR_P or x["h"][i] <= x["l"][i]:
        return False
    zero = int((x["h"][i - 13:i + 1] - x["l"][i - 13:i + 1] <= 0).sum())
    stale = int((np.diff(x["c"][i - 14:i + 1]) == 0).sum())
    return zero <= MAX_ZERO_RANGE and stale <= MAX_STALE


# ---------------------------------------------------------------- Kern: ein Handelstag fuer alle Aktien
def ko_result(x, e, i, nights, lev, spread):
    knocked = bool((x["l"][e + 1:i + 1] <= x["c"][e] * (1 - 1 / lev)).any())
    ko = -1.0 if knocked else max(-1.0, lev * (x["c"][i] / x["c"][e] - 1 - FIN_PA / 365 * nights) - spread)
    return knocked, ko


# ---------------------------------------------------------------- Quartalszahlen-Sperre
# Kein neuer Einstieg, wenn die Firma zwischen Signaltag und Signaltag + QZ_TAGE Kalendertagen Zahlen meldet
# (10 Handelstage Haltedauer ~ 14 Kalendertage). Ein Kurssprung nach den Zahlen kann den Knock-out sofort
# ausloesen. Termin unbekannt -> Einstieg erlaubt (mit Hinweis). Gilt nur live, nicht im Selbsttest.
QZ_TAGE = 14


def zahlen_termine(t):
    """Liste kommender/aktueller Quartalszahlen-Termine (date) von Yahoo; None, wenn nicht ermittelbar."""
    import yfinance as yf
    tk = yf.Ticker(t)
    out = set()
    try:
        cal = tk.calendar
        ed = cal.get("Earnings Date") if isinstance(cal, dict) else None
        if ed is None and hasattr(cal, "loc"):
            ed = list(cal.loc["Earnings Date"]) if "Earnings Date" in cal.index else None
        for e in (ed if isinstance(ed, (list, tuple)) else [ed] if ed is not None else []):
            out.add(pd.Timestamp(e).date())
    except Exception as e:
        print(f"Quartalszahlen {t} (calendar) nicht geladen:", e, flush=True)
    if not out:
        try:
            df = tk.get_earnings_dates(limit=8)
            if df is not None and len(df):
                out |= {pd.Timestamp(d).date() for d in df.index}
        except Exception as e:
            print(f"Quartalszahlen {t} (earnings_dates) nicht geladen:", e, flush=True)
    return sorted(out) or None


def make_quartal_check(lookup=zahlen_termine):
    cache, unbekannt = {}, set()

    def check(t, day):
        if t not in cache:
            try:
                cache[t] = lookup(t)
            except Exception as e:
                print(f"Quartalszahlen {t}:", e, flush=True)
                cache[t] = None
        if cache[t] is None:
            unbekannt.add(t)
            return None
        d0 = pd.Timestamp(day).date()
        hit = [e for e in cache[t] if 0 <= (e - d0).days <= QZ_TAGE]
        return hit[0] if hit else None
    check.unbekannt = unbekannt
    return check


def process_day(st, data, day, events, live=True, allowed=None, quartal=None):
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
                    kn5, ko5 = ko_result(x, e, i, nights, 5, LEVS[5])
                    kn10, ko10 = ko_result(x, e, i, nights, 10, LEVS[10])
                    hb = tk.get("hebel")
                    eins = tk.get("einsatz")
                    ko_emp = {5: ko5, 10: ko10}.get(hb)
                    eur = round(ko_emp * eins, 2) if (ko_emp is not None and eins) else None
                    st["trades"].append(dict(aktie=t, einstieg_tag=tk["entry_day"], einstieg=tk["entry"], ausstieg_tag=day,
                                             ausstieg=round(float(x["c"][i]), 2), tage=held, prozent=round(r * 100, 2),
                                             ko5_prozent=round(ko5 * 100, 1), ausgeknockt=kn5,
                                             ko10_prozent=round(ko10 * 100, 1), ausgeknockt10=kn10, grund=why,
                                             hebel=hb, einsatz=eins, ergebnis_eur=eur))
                    if live:
                        t5 = "ausgeknockt ❌" if kn5 else f"{ko5 * 100:+.1f} %"
                        t10 = "ausgeknockt ❌" if kn10 else f"{ko10 * 100:+.1f} %"
                        line = (f"🔴 *VERKAUFEN – {t}* ({why})\n   {r * 100:+.2f} % ohne Hebel · "
                                f"Hebel 5: {t5} · Hebel 10: {t10} vom Einsatz")
                        if eur is not None:
                            line += f"\n   Mit Empfehlung (Hebel {hb}, {eins:,.0f} € Einsatz): {eur:+,.2f} €"
                        events["exit"].append(line)
    # 2) Neue Signale (nur Aktien aus dem Universum)
    for t, x in data.items():
        i = x["pos"].get(day)
        if i is None or i < 200 or st["virt"].get(t) or t in exited:
            continue
        if allowed is not None and t not in allowed:
            continue
        if x["ibs"][i] < 0.2 and x["c"][i] > x["sma200"][i]:
            if not daten_ok(x, i):
                if live:
                    events.setdefault("datenfehler", []).append(t)
                continue
            cands.append((float(x["c"][i] / x["sma200"][i] - 1), t, i))
    cands.sort(key=lambda z: -z[0])
    free = min(MAX_NEW, MAX_OPEN - len(st["taken"]))
    n_taken, n_qz = 0, 0
    for trend, t, i in cands:
        st["virt"][t] = day
        x = data[t]
        if n_taken < free and st["take"]:
            qz = quartal(t, day) if quartal else None
            if qz:
                n_qz += 1
                if live:
                    events.setdefault("quartal", []).append(f"{t} ({qz:%d.%m.})")
                continue
            n_taken += 1
            c = float(x["c"][i])
            atr_p = float(x["atr"][i] / c) if np.isfinite(x["atr"][i]) else 1.0
            hb = 10 if atr_p <= ATR_MAX_HEBEL10 else 5
            st["taken"][t] = dict(entry_day=day, entry=round(c, 2), hebel=hb, einsatz=EINSATZ_EUR)
            if live:
                other = 5 if hb == 10 else 10
                events["entry"].append(
                    f"🟢 *KAUFEN (Long) – {t}*\n"
                    f"   Kurs: {c:,.2f} $\n"
                    f"   Hebel: *{hb}x* (Knock-out um {c * (1 - 1 / hb):,.2f} $)\n"
                    f"   Einsatz: *{EINSATZ_EUR:,.0f} €* (= maximaler Verlust)\n"
                    f"   Ausstieg: Schluss über Vortageshoch, spätestens nach {MAX_DAYS} Tagen\n"
                    f"   Info: Schwankung {atr_p * 100:.1f} %/Tag · IBS {x['ibs'][i]:.2f} · Trend +{trend * 100:.0f} % über SMA200"
                    f" · Alternative Hebel {other}: KO um {c * (1 - 1 / other):,.2f} $"
                    + (" · ⚠️ Termin Quartalszahlen unbekannt – selbst prüfen" if quartal and t in getattr(quartal, "unbekannt", ()) else ""))
    if live:
        events["skipped"] += max(0, len(cands) - n_taken - n_qz)


def all_days(data):
    return sorted({d for x in data.values() for d in x["pos"]})


def migrate_universe(st, data):
    """Fuer Aktien ohne bisherige Historie die virtuellen Trades bis last_day nachspielen (ohne zu 'nehmen'),
    damit sie genau so behandelt werden, als waeren sie schon immer im Universum gewesen."""
    new = [t for t in data if t not in st["virt"]]
    if not new or not st.get("last_day"):
        return 0
    tmp = dict(virt={}, taken={}, trades=[], take=False)
    sub = {t: data[t] for t in new}
    for d in all_days(sub):
        if d > st["last_day"]:
            break
        process_day(tmp, sub, d, None, live=False)
    for t in new:
        st["virt"][t] = tmp["virt"].get(t)
    return len(new)


# ---------------------------------------------------------------- Nachricht
def pf(rs):
    rs = np.asarray(rs, dtype=float)
    if len(rs) == 0:
        return None
    w, lo = rs[rs > 0].sum(), -rs[rs < 0].sum()
    return float(w / lo) if lo > 0 else (99.0 if w > 0 else None)


def pf_txt(p):
    return "–" if p is None else ("kein Verlust bisher" if p >= 99 else f"{p:.2f}")


def zu_spaet(day, now_utc):
    """True, wenn die Meldung nach 23 Uhr (Berlin) am Signaltag kommt – dann ist kein Einstieg zum Schluss mehr moeglich."""
    frist = datetime.combine(pd.Timestamp(day).date(), datetime.min.time().replace(hour=23), ZoneInfo("Europe/Berlin"))
    return now_utc > frist


def message(st, data, events, day, src, n_universe, now_utc=None):
    L = [f"🎯 *Einstiegs-Scanner S&P 500* (Schattenmodus) – Start {st['start']}",
         f"Handelstag {pd.Timestamp(day):%d.%m.%Y} · {len(data)} Aktien geprüft ({src})", ""]
    if now_utc is not None and zu_spaet(day, now_utc):
        L[-1:] = [f"⚠️ *Verspätet* (Meldung {now_utc.astimezone(ZoneInfo('Europe/Berlin')):%d.%m. %H:%M} Uhr): "
                  "Einstieg zum Schlusskurs nicht mehr möglich – Kaufsignale nicht nachkaufen.", ""]
    if events["entry"] or events["exit"]:
        L.append("Signale (Knock-out bei Trade Republic bis 23 Uhr handelbar):")
        L += events["exit"] + events["entry"]
    else:
        L.append("Heute kein neues Signal.")
    if events["skipped"]:
        L.append(f"({events['skipped']} weitere Rücksetzer nicht genommen – Rangliste/Limit 5 offene)")
    if events.get("quartal"):
        L.append(f"📅 Wegen Quartalszahlen ausgelassen: {', '.join(events['quartal'])}")
    if events.get("datenfehler"):
        L.append(f"⚠️ Übersprungen (Kursdaten unplausibel oder Übernahmekandidat): {', '.join(events['datenfehler'])}")
    if len(data) < 0.9 * n_universe:
        L.append(f"⚠️ Nur {len(data)} von {n_universe} Aktien geladen.")
    L += ["", f"Offen ({len(st['taken'])}/{MAX_OPEN}):" + (" keine" if not st["taken"] else "")]
    for t, tk in st["taken"].items():
        if t in data:
            x = data[t]
            held = int((x["idx"] > pd.Timestamp(tk["entry_day"])).sum())
            hb = f", Hebel {tk['hebel']}x" if tk.get("hebel") else ""
            L.append(f"• {t} seit {pd.Timestamp(tk['entry_day']):%d.%m.} @ {tk['entry']:,.2f}{hb} "
                     f"(Tag {held}/{MAX_DAYS}, aktuell {(x['c'][-1] / tk['entry'] - 1) * 100:+.2f} %)")
    tr = st["trades"]
    rs = [t["prozent"] for t in tr]
    k5 = [t["ko5_prozent"] for t in tr if t.get("ko5_prozent") is not None]
    k10 = [t["ko10_prozent"] for t in tr if t.get("ko10_prozent") is not None]
    p = pf(rs)
    L += ["", f"Bilanz seit Start: {len(tr)} Trades · Treffer {np.mean([r > 0 for r in rs]) * 100 if rs else 0:.0f} % · "
              f"ohne Hebel Ø {np.mean(rs) if rs else 0:+.2f} %",
          f"Knock-out Ø vom Einsatz: Hebel 5 {np.mean(k5) if k5 else 0:+.1f} % · "
          f"Hebel 10 {np.mean(k10) if k10 else 0:+.1f} %" + (f" ({len(k10)} Trades)" if len(k10) < len(tr) else "")]
    emp = [t["ergebnis_eur"] for t in tr if t.get("ergebnis_eur") is not None]
    if emp:
        L.append(f"Mit Hebel-Empfehlung: {len(emp)} Trades · Summe {sum(emp):+,.2f} €")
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
            "ausgeknockt", "ko10_prozent", "ausgeknockt10", "grund", "hebel", "einsatz", "ergebnis_eur"]
    with open(JOURNAL, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for t in trades:
            w.writerow({k: t.get(k) for k in cols})


# ---------------------------------------------------------------- Ablauf
def new_state(start):
    return dict(version=3, universe="sp500", start=start, last_day=None, virt={}, taken={}, trades=[], take=True)


def warmup(st, data, until_day, allowed=None):
    """Virtuelle Trades bis einschliesslich until_day nachspielen, ohne etwas zu 'nehmen'."""
    keep, st["take"] = dict(st["taken"]), False
    st["taken"] = {}
    for d in all_days(data):
        if d > until_day:
            break
        process_day(st, data, d, None, live=False, allowed=allowed)
    st["taken"], st["take"] = keep, True
    for t, tk in keep.items():
        st["virt"][t] = tk["entry_day"]
    st["last_day"] = until_day


def run(now, loader=load_all, lister=sp500_list, quartal_lookup=zahlen_termine):
    old = json.load(open(STATE)) if os.path.exists(STATE) else None
    tick, src, fresh = lister(old)
    allowed = set(tick)
    open_extra = sorted(set((old or {}).get("taken", {}).keys()) - allowed)  # offene Trades ausserhalb des S&P
    universe = sorted(allowed | set(open_extra))
    raw = loader(universe)
    data = {}
    for t, d in raw.items():
        d = complete_only(d, now)
        if len(d) >= 220:
            data[t] = indicators(d)
    if len(data) < max(min(50, len(universe)), int(0.6 * len(universe))):
        telegram(f"⚠️ Einstiegs-Scanner: nur {len(data)} von {len(universe)} Aktien geladen – Lauf abgebrochen.")
        sys.exit(1)
    days = all_days(data)
    if not old or old.get("version") not in (2, 3):
        st = new_state(old["start"] if old and old.get("start") else str(now.date()))
        if old:  # Migration aus Version 1
            for t, p in (old.get("pos") or {}).items():
                if p and t in data:
                    st["taken"][t] = dict(entry_day=p["entry_day"], entry=p["entry"])
            st["trades"] = [dict(aktie=t.get("markt"), **{k: t[k] for k in t if k not in ("markt", "regel")})
                            for t in old.get("trades", [])]
            start_day = max(v for v in old.get("last_day", {}).values()) if old.get("last_day") else days[-2]
        else:
            start_day = days[-2]
        warmup(st, data, start_day, allowed)
    else:
        st = old
        if st.get("version") == 2 or st.get("universe") != "sp500":
            n = migrate_universe(st, data)
            print(f"Umstellung auf S&P 500: {n} neue Aktien nachgespielt", flush=True)
            st["version"], st["universe"] = 3, "sp500"
    if fresh:
        st["universe_list"] = tick
    new_days = [d for d in days if d > st["last_day"]]
    if not new_days:
        json.dump(st, open(STATE, "w"), indent=1)
        print("Kein neuer fertiger Handelstag.")
        return None
    events = dict(entry=[], exit=[], skipped=0)
    qcheck = make_quartal_check(quartal_lookup) if quartal_lookup else None
    for d in new_days:
        process_day(st, data, d, events, allowed=allowed, quartal=qcheck)
        st["last_day"] = d
    json.dump(st, open(STATE, "w"), indent=1)
    write_journal(st["trades"])
    text = message(st, data, events, new_days[-1], src, len(universe), now)
    print(text)
    telegram(text)
    return text


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "quartalszahlen":  # Test: python einstieg_scanner.py quartalszahlen AAPL MSFT
        for t in sys.argv[2:]:
            print(t, zahlen_termine(t))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "selbsttest":
        return selbsttest()
    run(datetime.now(timezone.utc))


# ---------------------------------------------------------------- Selbsttest gegen die Ranglisten-Simulation
def _synthetic(n, seed):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2012-01-02", periods=n)
    c = 50 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n))),
                         "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n))), "close": c}, index=idx)


def _ref_trades(D):
    h, l, c = D["high"].values, D["low"].values, D["close"].values
    N = len(c)
    sma = pd.Series(c).rolling(200).mean().values
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    out, i = [], 200
    while i < N - 1:
        if not (ibs[i] < 0.2 and c[i] > sma[i]):
            i += 1
            continue
        j = i + 1
        while j < N - 1:
            if c[j] > h[j - 1] or j - i >= MAX_DAYS:
                break
            j += 1
        out.append((i, j, float(c[i] / sma[i] - 1)))
        i = j + 1
    return out


def selbsttest():
    raw = {f"T{k}": _synthetic(1600, k + 100) for k in range(25)}
    rows = []
    for t, D in raw.items():
        for i, j, trend in _ref_trades(D):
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
    return ref_closed == bot_closed


if __name__ == "__main__":
    main()
