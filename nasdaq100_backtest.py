"""Nasdaq-100-Backtest der Ruecksetzer-Long-Regel (IBS) fuer den Einstiegs-Scanner.

Regel (unveraendert, wie im Scanner): Kauf zum Schluss, wenn IBS < 0,2 und Schluss > SMA200;
Ausstieg zum Schluss, wenn Schluss > Hoch des Vortags, spaetestens nach 10 Handelstagen.
Kosten: 0,05 % Spread + 7 % p.a. Haltekosten je Kalendernacht. KO-Modell Hebel 5 (Schwelle 20 %).

Auswertung:
 1) Alle Aktien zusammen gegen Zufall (gleiche Haltedauern), gesamt und in zwei getrennten
    Zeitraeumen 2012-2019 und 2020-2025.
 2) Je Aktie: "bestanden" nur, wenn Zufall in BEIDEN Zeitraeumen in unter 10 % besser war
    (strenge Huerde gegen Glueckstreffer bei ~100 Einzeltests).
 3) Rangliste wie im Scanner: pro Tag hoechstens 3 neue Trades, hoechstens 5 gleichzeitig offen.
    Sortiert nach (a) tiefstem IBS oder (b) staerkstem Trend (Abstand zur SMA200).
    Vergleich: zufaellige Auswahl aus denselben Tagessignalen.
Mitglieder: aktuelle Nasdaq-100-Liste von Wikipedia (Fallback: feste Liste). Achtung:
heutige Mitglieder = Ueberlebende; der Zufallsvergleich auf denselben Aktien gleicht das fuer
die Timing-Frage weitgehend aus.
"""
import io
import json
import os
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

START, END = "2012-01-01", "2025-12-31"
P1_END = pd.Timestamp("2020-01-01")
N_RANDOM = 1000
COST, FIN_PA, LEV, KO_SPREAD = 0.0005, 0.07, 5, 0.01
MAX_NEW, MAX_OPEN = 3, 5
PASS = 10.0  # % Zufall besser, in beiden Zeitraeumen

FALLBACK = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
            "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
            "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
            "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
            "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()


def members():
    try:
        req = urllib.request.Request("https://en.wikipedia.org/wiki/Nasdaq-100",
                                     headers={"User-Agent": "Mozilla/5.0 (backtest script)"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        for t in pd.read_html(io.StringIO(html)):
            cols = [str(c).lower() for c in t.columns]
            for key in ("ticker", "symbol"):
                if key in cols:
                    tick = t[t.columns[cols.index(key)]].astype(str).str.strip().str.replace(".", "-", regex=False)
                    tick = [x for x in tick if x.isascii() and 1 <= len(x) <= 6]
                    if 90 <= len(tick) <= 110:
                        return sorted(set(tick)), "Wikipedia"
    except Exception as e:
        print("Wikipedia-Liste nicht geladen:", e, flush=True)
    return sorted(set(FALLBACK)), "feste Liste"


def load_all(tickers):
    import yfinance as yf
    out = {}
    for k in range(0, len(tickers), 25):
        chunk = tickers[k:k + 25]
        for attempt in range(3):
            try:
                d = yf.download(chunk, start=START, end=END, auto_adjust=True, progress=False,
                                group_by="ticker", threads=True)
                break
            except Exception as e:
                print("Yahoo-Fehler", e, flush=True)
                time.sleep(5 + 10 * attempt)
        else:
            continue
        for t in chunk:
            try:
                x = d[t] if isinstance(d.columns, pd.MultiIndex) else d
                x = x.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
                x.index = pd.to_datetime(x.index).tz_localize(None)
                if len(x) >= 450:
                    out[t] = x
            except Exception:
                pass
        time.sleep(2)
    return out


# ---------------------------------------------------------------- Regel (identisch zum Scanner)
def trades(D):
    h, l, c = D["high"].values, D["low"].values, D["close"].values
    N = len(c)
    sma200 = pd.Series(c).rolling(200).mean().values
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    out, i = [], 200
    while i < N - 1:
        if not (ibs[i] < 0.2 and c[i] > sma200[i]):
            i += 1
            continue
        j = i + 1
        while j < N - 1:
            if c[j] > h[j - 1] or j - i >= 10:
                break
            j += 1
        out.append((i, j, float(ibs[i]), float(c[i] / sma200[i] - 1)))
        i = j + 1
    return out


def returns(D, T):
    c, l = D["close"].values, D["low"].values
    days = D.index.values.astype("datetime64[D]").astype(np.int64)
    r, ko, kn = [], [], []
    for i, j, _, _ in T:
        nights = days[j] - days[i]
        r.append(c[j] / c[i] - 1 - COST - FIN_PA / 365 * nights)
        hit = bool((l[i + 1:j + 1] <= c[i] * (1 - 1 / LEV)).any())
        kn.append(hit)
        ko.append(-1.0 if hit else max(-1.0, LEV * (c[j] / c[i] - 1 - FIN_PA / 365 * nights) - KO_SPREAD))
    return np.array(r), np.array(ko), np.array(kn)


def random_tot(D, held, lo, hi, rng):
    c = D["close"].values
    days = D.index.values.astype("datetime64[D]").astype(np.int64)
    out = np.zeros(N_RANDOM)
    if len(held) == 0:
        return out
    hi = min(hi, len(c))
    for k in range(N_RANDOM):
        s = rng.integers(lo, np.maximum(lo + 1, hi - held))
        e = np.minimum(s + held, len(c) - 1)
        out[k] = (c[e] / c[s] - 1 - COST - FIN_PA / 365 * (days[e] - days[s])).sum()
    return out


def pf(r):
    w, lo = r[r > 0].sum(), -r[r < 0].sum()
    return w / lo if lo > 0 else 99.0


def analyse(t, D, rng):
    T = trades(D)
    if len(T) < 5:
        return None
    r, ko, kn = returns(D, T)
    ent = D.index[[x[0] for x in T]]
    held = np.array([x[1] - x[0] for x in T])
    split = int(np.searchsorted(D.index.values, np.datetime64(P1_END)))
    m1, m2 = ent < P1_END, ent >= P1_END
    res = dict(t=t, r=r, ko=ko, kn=kn, ent=ent, T=T,
               rand_all=random_tot(D, held, 200, len(D), rng),
               rand_p1=random_tot(D, held[m1], 200, split, rng) if m1.any() and split > 260 else np.zeros(N_RANDOM),
               rand_p2=random_tot(D, held[m2], max(200, split), len(D), rng) if m2.any() else np.zeros(N_RANDOM),
               r1=r[m1], r2=r[m2])
    res["p_all"] = float((res["rand_all"] >= r.sum()).mean() * 100)
    res["p1"] = float((res["rand_p1"] >= res["r1"].sum()).mean() * 100) if m1.sum() >= 5 else float("nan")
    res["p2"] = float((res["rand_p2"] >= res["r2"].sum()).mean() * 100) if m2.sum() >= 5 else float("nan")
    return res


# ---------------------------------------------------------------- Rangliste (max 3 neu / 5 offen)
def ranking(results, key, rng, n_sims=300):
    trs = []
    for x in results:
        D_idx = x["exit_dates"]
        for (i, j, ibs, trend), r, e, xd in zip(x["T"], x["r"], x["ent"], D_idx):
            trs.append(dict(e=e, x=xd, ibs=ibs, trend=trend, r=r))
    df = pd.DataFrame(trs).sort_values("e")
    by_day = {d: g for d, g in df.groupby("e")}

    def simulate(chooser):
        open_exits, taken = [], []
        for d in sorted(by_day):
            open_exits = [x for x in open_exits if x > d]
            free = min(MAX_NEW, MAX_OPEN - len(open_exits))
            if free <= 0:
                continue
            g = chooser(by_day[d])
            g = g.iloc[:free]
            taken += list(g["r"])
            open_exits += list(g["x"])
        return np.array(taken)

    if key == "ibs":
        real = simulate(lambda g: g.sort_values("ibs"))
    else:
        real = simulate(lambda g: g.sort_values("trend", ascending=False))
    rand = np.array([simulate(lambda g: g.sample(frac=1, random_state=int(rng.integers(1e9)))).mean()
                     for _ in range(n_sims)])
    return real, float((rand >= real.mean()).mean() * 100), float(rand.mean())


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("(kein Telegram)")
        return
    chunks, cur = [], ""
    for block in text.split("\n\n"):
        if len(cur) + len(block) > 3500:
            chunks.append(cur)
            cur = ""
        cur += block + "\n\n"
    chunks.append(cur)
    for ch in chunks:
        for md in (True, False):
            body = {"chat_id": chat, "text": ch if md else ch.replace("*", "")}
            if md:
                body["parse_mode"] = "Markdown"
            req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
                                         data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            try:
                urllib.request.urlopen(req, timeout=30).read()
                break
            except Exception as e:
                print("Telegram-Fehler:", e)


def synthetic(n, seed):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2012-01-02", periods=n)
    c = 50 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n))),
                         "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n))), "close": c}, index=idx)


def main():
    global N_RANDOM
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    rng = np.random.default_rng(21)
    if test:
        N_RANDOM = 200
        tick, src = [f"T{k}" for k in range(30)], "Test"
        data = {t: synthetic(3500, k) for k, t in enumerate(tick)}
    else:
        tick, src = members()
        print(len(tick), "Mitglieder aus", src, flush=True)
        data = load_all(tick)
    print(len(data), "Aktien mit Daten", flush=True)
    results = []
    for t, D in data.items():
        a = analyse(t, D, rng)
        if a:
            a["exit_dates"] = D.index[[x[1] for x in a["T"]]]
            results.append(a)
    r = np.concatenate([x["r"] for x in results])
    ko = np.concatenate([x["ko"] for x in results])
    kn = np.concatenate([x["kn"] for x in results])
    ra = sum(x["rand_all"] for x in results)
    r1 = np.concatenate([x["r1"] for x in results])
    r2 = np.concatenate([x["r2"] for x in results])
    rp1 = sum(x["rand_p1"] for x in results)
    rp2 = sum(x["rand_p2"] for x in results)
    out = [f"📈 *Nasdaq-100-Test: Rücksetzer Long (IBS)* – {len(results)} Aktien ({src}), 2012–2025",
           "\n".join([
               f"*Alle zusammen:* {len(r)} Trades · Treffer {(r > 0).mean() * 100:.0f} % · PF {pf(r):.2f} · Ø {r.mean() * 100:+.2f} % je Trade",
               f"Zufall besser: gesamt {(ra >= r.sum()).mean() * 100:.0f} % · 2012–19 {(rp1 >= r1.sum()).mean() * 100:.0f} % · "
               f"2020–25 {(rp2 >= r2.sum()).mean() * 100:.0f} %",
               f"Ø je Trade 2012–19 {r1.mean() * 100:+.2f} % · 2020–25 {r2.mean() * 100:+.2f} %",
               f"Knock-out Hebel 5: Ø {ko.mean() * 100:+.1f} % vom Einsatz · ausgeknockt {kn.sum()}× ({kn.mean() * 100:.1f} %)"])]
    passed = sorted([x for x in results if x["p1"] < PASS and x["p2"] < PASS], key=lambda x: -x["r"].mean())
    weak = sorted([x for x in results if x["p_all"] >= 50], key=lambda x: -x["p_all"])
    out.append(f"*✅ Bestanden in beiden Zeiträumen (Zufall < {PASS:.0f} %): {len(passed)} von {len(results)}*\n" +
               ("\n".join(f"{x['t']}: {len(x['r'])} Tr · Ø {x['r'].mean() * 100:+.2f} % · PF {pf(x['r']):.2f} · "
                          f"Zufall {x['p1']:.0f} % / {x['p2']:.0f} %" for x in passed) or "keine"))
    out.append(f"*❌ Regel schadet eher (Zufall gesamt ≥ 50 %): {len(weak)} Aktien*\n" +
               ", ".join(x["t"] for x in weak))
    lines = ["*Rangliste wie im Scanner* (max. 3 neue Trades pro Tag, max. 5 offen)"]
    for key, name in (("ibs", "tiefster IBS zuerst"), ("trend", "stärkster Trend zuerst")):
        real, better, rmean = ranking(results, key, rng, 100 if test else 300)
        yrs = (pd.Timestamp(END) - pd.Timestamp(START)).days / 365.25 - 0.8
        lines.append(f"{name}: {len(real)} Trades (~{len(real) / yrs:.0f}/Jahr) · Ø {real.mean() * 100:+.2f} % je Trade · "
                     f"PF {pf(real):.2f} · Zufallsauswahl Ø {rmean * 100:+.2f} % · Zufallsauswahl besser in {better:.0f} %")
    out.append("\n".join(lines))
    out.append(f"Hinweis: ~{len(results)} Einzeltests – deshalb zählt eine Aktie nur, wenn sie in BEIDEN Zeiträumen besteht "
               "(Glückstreffer wären so etwa 1 von 100). Ø je Trade ohne Hebel nach Kosten.")
    text = "\n\n".join(out)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
