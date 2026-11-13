"""S&P-500-Test fuer den IBS-Scanner: bringt eine 5x groessere Auswahl mehr Vorteil (v. a. seit 2021)?

Daten: Alpaca 30-Minuten-Kerzen 2016-2025 inkl. Vor-/Nachboerse. Regeln wie im Scanner
(IBS < 0,2, Schluss > SMA200, raus bei Schluss > Vortageshoch, max. 10 Tage; max. 3 neu/Tag, 5 offen,
staerkster Trend zuerst). KO-Pruefung zu TR-Zeiten (Nachboerse bis 23 Uhr Berlin, Vorboerse ab 10 Uhr).

Vorher festgelegte Varianten (keine weitere Optimierung):
  V1  S&P 500, Regeln wie Scanner
  V2  S&P 500, nur IBS < 0,1 (staerkerer Ruecksetzer, mehr Auswahl erlaubt strengeren Filter)
  V3  nur Nasdaq-100-Aktien (Vergleich, gleiche Daten)
Jeweils: Rangliste gegen Zufallsauswahl aus denselben Tagessignalen (300 Laeufe), getrennt 2016-20 / 2021-25.
"""
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

START, END = "2016-01-01T00:00:00Z", "2025-12-31T23:59:59Z"
P1_END = pd.Timestamp("2021-01-01")
SPREAD_U, FIN_PA, FEE = 0.0005, 0.07, 2.0
MAX_NEW, MAX_OPEN, MAXH = 3, 5, 10
N_RANDOM = 300
DEADLINE_MIN = 120  # danach keine neuen Downloads mehr, sondern Auswertung mit dem, was da ist
STAKES = [300, 500]

NDX = set(("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
           "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
           "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
           "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
           "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split())


def sp500():
    try:
        req = urllib.request.Request("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
                                     headers={"User-Agent": "Mozilla/5.0 (backtest script)"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        t = pd.read_html(io.StringIO(html))[0]
        col = [c for c in t.columns if str(c).lower() in ("symbol", "ticker")][0]
        tick = sorted(set(t[col].astype(str).str.strip()))
        if 480 <= len(tick) <= 520:
            return tick, "Wikipedia"
    except Exception as e:
        print("S&P-Liste nicht geladen:", e, flush=True)
    return sorted(NDX), "nur Nasdaq-100 (S&P-Liste fehlgeschlagen)"


# ---------------------------------------------------------------- Alpaca
class RateLimit:
    def __init__(self, per_min=180):
        self.per_min, self.lock, self.ts = per_min, threading.Lock(), deque()

    def wait(self):
        while True:
            with self.lock:
                now = time.time()
                while self.ts and now - self.ts[0] > 60:
                    self.ts.popleft()
                if len(self.ts) < self.per_min:
                    self.ts.append(now)
                    return
                pause = 60 - (now - self.ts[0]) + 0.05
            time.sleep(max(0.05, pause))


RL = RateLimit()


def fetch(sym):
    key, sec = os.environ["ALPACA_KEY"], os.environ["ALPACA_SECRET"]
    rows, tok = [], None
    while True:
        q = dict(timeframe="30Min", start=START, end=END, limit=10000, adjustment="split", feed="sip")
        if tok:
            q["page_token"] = tok
        url = f"https://data.alpaca.markets/v2/stocks/{urllib.parse.quote(sym)}/bars?" + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec})
        js = None
        for attempt in range(6):
            RL.wait()
            try:
                js = json.loads(urllib.request.urlopen(req, timeout=60).read())
                break
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise RuntimeError(f"Alpaca-Schlüssel abgelehnt ({e.code})")
                if e.code in (400, 404, 422):
                    return None
                time.sleep(5 * (attempt + 1))
            except Exception:
                time.sleep(5 * (attempt + 1))
        if js is None:
            break
        for b in js.get("bars") or []:
            rows.append((b["t"], b["o"], b["h"], b["l"], b["c"]))
        tok = js.get("next_page_token")
        if not tok:
            break
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c"])
    t = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    df["m"] = (t.dt.hour * 60 + t.dt.minute).astype(int)
    df["d"] = t.dt.tz_localize(None).dt.normalize()
    return df[(df["m"] >= 240) & (df["m"] < 1200)].drop(columns="t").reset_index(drop=True)


# ---------------------------------------------------------------- Tageswerte & Trades
def daily(df):
    m = df["m"]
    R = df[(m >= 570) & (m < 960)].groupby("d")
    D = pd.DataFrame({"h": R["h"].max(), "l": R["l"].min(), "c": R["c"].last(),
                      "n": R["c"].size(), "last": R["m"].max()})
    D = D[(D["n"] >= 10) & (D["last"] >= 930)]   # 30-Min-Kerzen: 13 je Tag, letzte 15:30
    D["pre"] = df[m < 570].groupby("d")["l"].min().reindex(D.index)
    D["post"] = df[(m >= 960) & (m < 1020)].groupby("d")["l"].min().reindex(D.index)
    return D.drop(columns=["n", "last"])


def trades(sym, D):
    h, l, c = D["h"].values, D["l"].values, D["c"].values
    pre = np.nan_to_num(D["pre"].values, nan=np.inf)
    post = np.nan_to_num(D["post"].values, nan=np.inf)
    days = D.index.values.astype("datetime64[D]").astype(np.int64)
    sma = pd.Series(c).rolling(200).mean().values
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    out, i, N = [], 200, len(c)
    while i < N - 1:
        if not (ibs[i] < 0.2 and c[i] > sma[i]):
            i += 1
            continue
        j = i + 1
        while j < N - 1 and not (c[j] > h[j - 1] or j - i >= MAXH):
            j += 1
        if not (c[j] > h[j - 1] or j - i >= MAXH):
            break
        lo = min(l[i + 1:j + 1].min(), post[i:j].min(), pre[i + 1:j + 1].min())
        out.append((sym, int(days[i]), int(days[j]), float(c[i] / sma[i] - 1), float(ibs[i]),
                    float(c[j] / c[i] - 1), int(days[j] - days[i]), float(1 - lo / c[i])))
        i = j + 1
    return out


# ---------------------------------------------------------------- Rangliste schnell
def make_days(T):
    T = T.sort_values(["e", "trend"], ascending=[True, False]).reset_index(drop=True)
    starts = np.r_[0, np.flatnonzero(np.diff(T["e"].values)) + 1, len(T)]
    groups = [(int(T["e"].values[s]), np.arange(s, e)) for s, e in zip(starts[:-1], starts[1:])]
    return T, groups


def pick(T, groups, rng=None):
    x = T["x"].values
    open_x, taken = [], []
    for d, idx in groups:
        open_x = [v for v in open_x if v > d]
        free = min(MAX_NEW, MAX_OPEN - len(open_x))
        if free <= 0:
            continue
        sel = idx[:free] if rng is None else rng.permutation(idx)[:free]
        taken.extend(sel)
        open_x.extend(x[sel])
    return np.array(taken, dtype=int)


def lev(r, n, adv, L, sx=2):
    return np.where(adv >= 1.0 / L, -1.0, np.maximum(-1.0, L * (r - SPREAD_U * sx - FIN_PA / 365 * n)))


def pf(v):
    w, lo = v[v > 0].sum(), -v[v < 0].sum()
    return w / lo if lo > 0 else 99.0


def max_dd(v):
    cum = np.cumsum(v)
    return float((np.maximum.accumulate(np.r_[0, cum])[1:] - cum).max()) if len(v) else 0.0


def evaluate(name, T, rng):
    if T.empty:
        return f"*{name}*: keine Signale"
    T, groups = make_days(T)
    p1_day = int(np.datetime64(P1_END, "D").astype(np.int64))
    sel = pick(T, groups)
    C = T.iloc[sel].sort_values("x")
    u_all = T["r"].values - SPREAD_U - FIN_PA / 365 * T["n"].values
    u = C["r"].values - SPREAD_U - FIN_PA / 365 * C["n"].values
    p1 = (C["e"].values < p1_day)
    yrs = max(0.5, (C["e"].max() - C["e"].min()) / 365.25)
    tpy = len(C) / yrs
    # Zufallsauswahl aus denselben Tagessignalen
    rnd1, rnd2 = [], []
    for _ in range(N_RANDOM):
        s = pick(T, groups, rng)
        ur = u_all[s]
        m1 = T["e"].values[s] < p1_day
        rnd1.append(ur[m1].mean() if m1.any() else 0)
        rnd2.append(ur[~m1].mean() if (~m1).any() else 0)
    b1 = (np.array(rnd1) >= u[p1].mean()).mean() * 100 if p1.any() else float("nan")
    b2 = (np.array(rnd2) >= u[~p1].mean()).mean() * 100 if (~p1).any() else float("nan")
    lines = [f"*{name}* – {len(T)} Signale gesamt · mit Rangliste {len(C)} Trades (~{tpy:.0f}/Jahr)",
             f"Ohne Hebel Ø {u.mean() * 100:+.2f} % (16–20 {u[p1].mean() * 100:+.2f} | 21–25 {u[~p1].mean() * 100:+.2f}) · "
             f"Treffer {(u > 0).mean() * 100:.0f} % · Zufallsauswahl besser 16–20 {b1:.0f} % | 21–25 {b2:.0f} %"]
    res = {}
    for L in (5, 10):
        v = lev(C["r"].values, C["n"].values, C["adv"].values, L)
        g, dd = v.sum() / yrs, max_dd(v)
        res[L] = (g, dd, v[~p1].mean() if (~p1).any() else 0)
        eur = " · ".join(f"{s} € → {s * g - FEE * tpy:+,.0f} ({s * dd:,.0f})".replace(",", ".") for s in STAKES)
        lines.append(f"{L}x: Ø {v.mean() * 100:+.1f} % · KO {(C['adv'].values >= 1 / L).mean() * 100:.1f} % · PF {pf(v):.2f} · "
                     f"/Jahr {g:+.1f} · DD {dd:.1f} · 16–20|21–25 {v[p1].mean() * 100:+.1f}|{v[~p1].mean() * 100:+.1f} %\n"
                     f"   Netto/Jahr (Rückgang): {eur}")
        # nur 2021-25 hochgerechnet
        if (~p1).any():
            yrs2 = max(0.5, (C["e"].max() - p1_day) / 365.25)
            g2, tpy2 = v[~p1].sum() / yrs2, (~p1).sum() / yrs2
            lines.append("   nur 2021–25: " + " · ".join(f"{s} € → {s * g2 - FEE * tpy2:+,.0f} €/Jahr".replace(",", ".")
                                                         for s in STAKES))
    return "\n".join(lines)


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


def synthetic(seed, days=1500, drift=0.00004):
    rng = np.random.default_rng(seed)
    rows, p = [], 100.0
    for d in pd.bdate_range("2016-01-04", periods=days):
        for m in range(240, 1200, 15):
            s = 0.004 if 570 <= m < 960 else 0.0015
            o = p
            p *= np.exp(rng.normal(drift, s))
            rows.append((o, max(o, p) * (1 + abs(rng.normal(0, 0.001))), min(o, p) * (1 - abs(rng.normal(0, 0.001))), p, m, d))
    return pd.DataFrame(rows, columns=["o", "h", "l", "c", "m", "d"])


def main():
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    rng = np.random.default_rng(5)
    rows, ok, t0 = [], 0, time.time()
    if test:
        global N_RANDOM
        N_RANDOM = 50
        names = ["AAPL", "MSFT", "T2", "T3", "T4", "T5", "T6", "T7"]
        for k, s in enumerate(names):
            rows += trades(s, daily(synthetic(k, drift=0.00004 if k % 2 else 0.0)))
            ok += 1
        src = "Test"
    else:
        if not os.environ.get("ALPACA_KEY") or not os.environ.get("ALPACA_SECRET"):
            telegram("❌ S&P-500-Test: Secrets ALPACA_KEY / ALPACA_SECRET fehlen.")
            sys.exit(1)
        tick, src = sp500()
        print(len(tick), "Aktien aus", src, flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(fetch, s): s for s in tick}
            for f in as_completed(futs):
                if (time.time() - t0) / 60 > DEADLINE_MIN:
                    print("Zeitlimit erreicht – werte vorhandene Aktien aus", flush=True)
                    for g in futs:
                        g.cancel()
                    break
                s = futs[f]
                try:
                    df = f.result()
                except RuntimeError as e:
                    telegram(f"❌ S&P-500-Test abgebrochen: {e}")
                    raise
                except Exception as e:
                    print(s, "Fehler", e, flush=True)
                    continue
                if df is None:
                    continue
                D = daily(df)
                if len(D) < 260:
                    continue
                rows += trades(s, D)
                ok += 1
                if ok % 25 == 0:
                    print(f"{ok} fertig, {len(rows)} Trades, {(time.time() - t0) / 60:.1f} Min", flush=True)
    T = pd.DataFrame(rows, columns=["sym", "e", "x", "trend", "ibs", "r", "n", "adv"])
    out = [f"📊 *S&P-500-Test IBS-Scanner* – {ok} Aktien ({src}), 2016–2025\n"
           "KO zu TR-Zeiten (inkl. Vor-/Nachbörse), Spread ×2, Rangliste 3/Tag, 5 offen. "
           "Netto nach 2 € je Trade; in Klammern größter Rückgang in €."]
    out.append(evaluate("V1 S&P 500 – Regeln wie Scanner", T, rng))
    out.append(evaluate("V2 S&P 500 – nur IBS < 0,1", T[T["ibs"] < 0.1], rng))
    out.append(evaluate("V3 nur Nasdaq-100-Aktien (Vergleich)", T[T["sym"].isin(NDX)], rng))
    out.append("Hinweis: heutige S&P-Mitglieder = Überlebende (Aktien, die rausgeflogen sind, fehlen). "
               "Zufallsauswahl-Vergleich zeigt, ob die Rangliste „stärkster Trend“ etwas bringt.")
    text = "\n\n".join(out)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
