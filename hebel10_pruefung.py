"""10x-Pruefung fuer den IBS-Scanner: mehrtaegige Trades, Knock-out auch vor-/nachboerslich.

Daten: Alpaca 15-Minuten-Kerzen 2016-2025 INKLUSIVE Vor-/Nachboerse (4:00-20:00 New York), eine Quelle.
Tageskerzen = regulaere Sitzung 9:30-16:00 NY. Regeln exakt wie im Scanner:
  Kauf zum Schluss, wenn IBS < 0,2 und Schluss > SMA200; Verkauf zum Schluss, wenn Schluss > Vortageshoch,
  spaetestens nach 10 Handelstagen; max. 3 neue Trades/Tag, max. 5 offen, staerkster Trend zuerst.
Knock-out (Schwelle 1/Hebel unter Einstieg) in drei Varianten:
  - nur Boerse   : nur Tiefs der regulaeren Sitzung (wie fruehere Tests)
  - TR-Zeiten    : zusaetzlich Nachboerse bis 17:00 NY (23:00 Berlin) und Vorboerse ab 4:00 NY (10:00 Berlin)
  - ganze Vor/Nach: zusaetzlich Nachboerse bis 20:00 NY (2:00 Berlin)
Kosten: Spread 0,05 % vom Basiswert (x Hebel), Haltekosten 7 % p.a. je Nacht (x Hebel), Gebuehr 2 EUR je Trade.
"""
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
LEVS = [3, 5, 7, 10, 15]
SPREAD_U, FIN_PA, FEE = 0.0005, 0.07, 2.0
STAKES = [200, 300, 500]
MAX_NEW, MAX_OPEN, MAXH = 3, 5, 10

TICKERS = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
           "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
           "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
           "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
           "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()
VARIANTS = [("rth", "nur Börse"), ("tr", "TR-Zeiten"), ("all", "ganze Vor/Nach")]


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
        q = dict(timeframe="15Min", start=START, end=END, limit=10000, adjustment="split", feed="sip")
        if tok:
            q["page_token"] = tok
        url = f"https://data.alpaca.markets/v2/stocks/{sym}/bars?" + urllib.parse.urlencode(q)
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


# ---------------------------------------------------------------- Tageswerte
def daily(df):
    m = df["m"]
    rth = (m >= 570) & (m < 960)
    R = df[rth].groupby("d")
    D = pd.DataFrame({"o": R["o"].first(), "h": R["h"].max(), "l": R["l"].min(), "c": R["c"].last(),
                      "n": R["c"].size(), "last": R["m"].max()})
    D = D[(D["n"] >= 20) & (D["last"] >= 945)]

    def lows(mask):
        return df[mask].groupby("d")["l"].min().reindex(D.index)

    D["pre"] = lows(m < 570)
    D["post_tr"] = lows((m >= 960) & (m < 1020))
    D["post_all"] = lows(m >= 960)
    return D.drop(columns=["n", "last"])


def trades(sym, D):
    h, l, c = D["h"].values, D["l"].values, D["c"].values
    pre = np.nan_to_num(D["pre"].values, nan=np.inf)
    ptr = np.nan_to_num(D["post_tr"].values, nan=np.inf)
    pall = np.nan_to_num(D["post_all"].values, nan=np.inf)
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
        if not (c[j] > h[j - 1] or j - i >= MAXH):     # Datenende
            break
        E = c[i]
        lo_rth = l[i + 1:j + 1].min()
        lo_tr = min(lo_rth, ptr[i:j].min(), pre[i + 1:j + 1].min())
        lo_all = min(lo_rth, pall[i:j].min(), pre[i + 1:j + 1].min())
        out.append((sym, D.index[i], D.index[j], c[i] / sma[i] - 1, c[j] / E - 1, int(days[j] - days[i]), j - i,
                    1 - lo_rth / E, 1 - lo_tr / E, 1 - lo_all / E))
        i = j + 1
    return out


# ---------------------------------------------------------------- Auswertung
def capped(df):
    df = df.sort_values(["e", "trend"], ascending=[True, False])
    open_x, keep = [], []
    for d, g in df.groupby("e", sort=True):
        open_x = [x for x in open_x if x > d]
        free = min(MAX_NEW, MAX_OPEN - len(open_x))
        if free <= 0:
            continue
        g = g.iloc[:free]
        keep.append(g)
        open_x += list(g["x"])
    return pd.concat(keep)


def lev(r, nights, adv, L, sx=1):
    v = np.maximum(-1.0, L * (r - SPREAD_U * sx - FIN_PA / 365 * nights))
    return np.where(adv >= 1.0 / L, -1.0, v)


def pf(v):
    w, lo = v[v > 0].sum(), -v[v < 0].sum()
    return w / lo if lo > 0 else 99.0


def max_dd(v):
    cum = np.cumsum(v)
    return float((np.maximum.accumulate(np.r_[0, cum])[1:] - cum).max())


def max_streak(v):
    s = best = 0
    for x in v:
        s = s + 1 if x < 0 else 0
        best = max(best, s)
    return best


def report(rows, n_stocks):
    T = pd.DataFrame(rows, columns=["sym", "e", "x", "trend", "r", "n", "hd", "a_rth", "a_tr", "a_all"])
    C = capped(T).sort_values("x")
    yrs = max(0.5, (C["e"].max() - C["e"].min()).days / 365.25)
    tpy = len(C) / yrs
    p1 = (C["e"] < P1_END).values
    u = C["r"].values - SPREAD_U - FIN_PA / 365 * C["n"].values
    hd = C["hd"].values
    out = [f"🔟 *10x-Prüfung IBS-Scanner* – {n_stocks} Aktien, 2016–2025, Knock-out inkl. Vor-/Nachbörse\n"
           f"Mit Rangliste: {len(C)} Trades (~{tpy:.0f}/Jahr) · ohne Hebel Ø {u.mean() * 100:+.2f} % "
           f"(2016–20 {u[p1].mean() * 100:+.2f} % | 2021–25 {u[~p1].mean() * 100:+.2f} %) · Treffer {(u > 0).mean() * 100:.0f} %\n"
           f"Haltedauer: Ø {hd.mean():.1f} Handelstage · Median {np.median(hd):.0f} · "
           f"1 Tag {np.mean(hd == 1) * 100:.0f} % · ≤ 3 Tage {np.mean(hd <= 3) * 100:.0f} % · 10 Tage (Zeitende) {np.mean(hd >= MAXH) * 100:.0f} %"]
    for key, name in VARIANTS:
        adv = C[f"a_{key}"].values
        lines = [f"*KO gemessen: {name}*\nHebel: Ø vom Einsatz · KO · Treffer · PF · /Jahr · DD · Verlustserie · 16–20|21–25"]
        for L in LEVS:
            v = lev(C["r"].values, C["n"].values, adv, L)
            lines.append(f"{L}x: {v.mean() * 100:+.1f} % · KO {(adv >= 1 / L).mean() * 100:.1f} % · {(v > 0).mean() * 100:.0f} % · "
                         f"{pf(v):.2f} · {v.sum() / yrs:+.1f} · {max_dd(v):.1f} · {max_streak(v)} · "
                         f"{v[p1].mean() * 100:+.1f}|{v[~p1].mean() * 100:+.1f} %")
        out.append("\n".join(lines))
    adv = C["a_tr"].values
    lines = [f"*Netto €/Jahr* (KO zu TR-Zeiten, nach {FEE:.0f} € Gebühr je Trade ≈ {tpy * FEE:.0f} €/Jahr) · "
             f"in Klammern: größter Rückgang in €"]
    for sx in (1, 2):
        lines.append(f"_Spread ×{sx}_")
        for L in LEVS:
            v = lev(C["r"].values, C["n"].values, adv, L, sx)
            g, dd = v.sum() / yrs, max_dd(v)
            lines.append(f"{L}x: " + " · ".join(f"{s} € → {s * g - tpy * FEE:+,.0f} ({s * dd:,.0f})".replace(",", ".")
                                                for s in STAKES))
    out.append("\n".join(lines))
    # Empfehlung: bester Hebel nach Ertrag/Rueckgang, TR-Zeiten, Spread x2, beide Zeitraeume positiv
    best = []
    for L in LEVS:
        v = lev(C["r"].values, C["n"].values, adv, L, 2)
        if v[p1].mean() > 0 and v[~p1].mean() > 0:
            best.append((v.sum() / yrs / max(max_dd(v), 1e-9), L, v.sum() / yrs, max_dd(v)))
    if best:
        best.sort(reverse=True)
        q, L, g, dd = best[0]
        out.append(f"🏆 *Bestes Verhältnis Ertrag/Rückgang* (TR-Zeiten, Spread ×2, beide Zeiträume im Plus): "
                   f"*{L}x* – {g:+.1f} Einsätze/Jahr bei max. {dd:.1f} Einsätzen Rückgang\n"
                   + " · ".join(f"{L2}x {g2:+.1f}/{d2:.1f}" for _, L2, g2, d2 in sorted(best, key=lambda x: x[1])))
    else:
        out.append("🏆 Kein Hebel bleibt mit KO zu TR-Zeiten und doppeltem Spread in beiden Zeiträumen im Plus.")
    out.append("Hinweis: Einstieg zum 22:00-Schlusskurs gerechnet (real 22:20–23:00 Uhr). Heutige Mitglieder = Überlebende.")
    return "\n\n".join(out)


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
            body = {"chat_id": chat, "text": ch if md else ch.replace("*", "").replace("_", "")}
            if md:
                body["parse_mode"] = "Markdown"
            req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
                                         data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            try:
                urllib.request.urlopen(req, timeout=30).read()
                break
            except Exception as e:
                print("Telegram-Fehler:", e)


def synthetic(seed, days=1500):
    """15-Min-Kerzen 4:00-20:00 NY mit leichtem Aufwaertstrend."""
    rng = np.random.default_rng(seed)
    rows, p = [], 100.0
    slots = list(range(240, 1200, 15))
    for d in pd.bdate_range("2016-01-04", periods=days):
        for m in slots:
            s = 0.004 if 570 <= m < 960 else 0.0015
            o = p
            p *= np.exp(rng.normal(0.00004, s))
            rows.append((o, max(o, p) * (1 + abs(rng.normal(0, 0.001))), min(o, p) * (1 - abs(rng.normal(0, 0.001))), p, m, d))
    return pd.DataFrame(rows, columns=["o", "h", "l", "c", "m", "d"])


def main():
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    rows, ok, t0 = [], 0, time.time()
    if test:
        for k in range(6):
            rows += trades(f"T{k}", daily(synthetic(k)))
            ok += 1
    else:
        if not os.environ.get("ALPACA_KEY") or not os.environ.get("ALPACA_SECRET"):
            telegram("❌ 10x-Prüfung: Secrets ALPACA_KEY / ALPACA_SECRET fehlen.")
            sys.exit(1)
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {ex.submit(fetch, s): s for s in TICKERS}
            for f in as_completed(futs):
                s = futs[f]
                try:
                    df = f.result()
                except RuntimeError as e:
                    telegram(f"❌ 10x-Prüfung abgebrochen: {e}")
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
                print(f"{ok} fertig ({s}), {len(rows)} Trades, {(time.time() - t0) / 60:.1f} Min", flush=True)
    text = report(rows, ok)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
