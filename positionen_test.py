"""Wie viele gleichzeitige Positionen lohnen sich? IBS-Scanner auf dem S&P 500, 2016-2025.

Daten: Alpaca Tageskerzen (1 Abruf je Aktie, alle ~500 Aktien in wenigen Minuten).
Regeln wie im Scanner (IBS < 0,2, Schluss > SMA200, raus bei Schluss > Vortageshoch, max. 10 Tage,
staerkster Trend zuerst). Veraendert wird NUR das Limit:
    max. neue Trades pro Tag / max. gleichzeitig offen:  3/5 (jetzt) · 3/8 · 5/10 · 10/20 · unbegrenzt
Knock-out ueber Tagestiefs (Vor-/Nachboerse aendert bei mehrtaegigen Trades kaum etwas: 10x 8,0 -> 8,5 %).
Kosten: Spread 0,05 % vom Basiswert x Hebel, 7 % p.a. Haltekosten x Hebel, 2 EUR Gebuehr je Trade.

Zwei Sichtweisen:
  A) Fester Einsatz je Trade (500 EUR): mehr Plaetze = mehr Trades, aber mehr Geld gleichzeitig im Markt.
  B) Festes Gesamtkapital (5.000 EUR): Einsatz = Kapital / Plaetze -> fairer Vergleich je eingesetztem Euro.
"""
import csv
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

START, END = "2015-01-01T00:00:00Z", "2025-12-31T23:59:59Z"
P1_END = pd.Timestamp("2021-01-01")
SPREAD_U, FIN_PA, FEE, MAXH = 0.0005, 0.07, 2.0, 10
LIMITS = [(3, 5), (3, 8), (5, 10), (10, 20), (999, 999)]
STAKE, CAPITAL = 500.0, 5000.0
SP500_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
SP500_WIKI = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def sp500():
    hdr = {"User-Agent": "Mozilla/5.0 (backtest)"}
    try:
        txt = urllib.request.urlopen(urllib.request.Request(SP500_CSV, headers=hdr), timeout=30).read().decode()
        tick = sorted({r["Symbol"].strip() for r in csv.DictReader(io.StringIO(txt)) if r.get("Symbol")})
        if 480 <= len(tick) <= 520:
            return tick
    except Exception as e:
        print("CSV-Liste fehlgeschlagen:", e, flush=True)
    html = urllib.request.urlopen(urllib.request.Request(SP500_WIKI, headers=hdr), timeout=30).read().decode("utf-8", "ignore")
    t = pd.read_html(io.StringIO(html))[0]
    col = [c for c in t.columns if str(c).lower() in ("symbol", "ticker")][0]
    return sorted({str(s).strip() for s in t[col]})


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
        q = dict(timeframe="1Day", start=START, end=END, limit=10000, adjustment="all", feed="sip")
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
        rows += [(b["t"][:10], b["h"], b["l"], b["c"]) for b in js.get("bars") or []]
        tok = js.get("next_page_token")
        if not tok:
            break
    if len(rows) < 260:
        return None
    D = pd.DataFrame(rows, columns=["d", "h", "l", "c"]).drop_duplicates("d").set_index("d")
    D.index = pd.to_datetime(D.index)
    return D


def trades(sym, D):
    h, l, c = D["h"].values, D["l"].values, D["c"].values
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
        out.append((sym, int(days[i]), int(days[j]), float(c[i] / sma[i] - 1), float(c[j] / c[i] - 1),
                    int(days[j] - days[i]), float(1 - l[i + 1:j + 1].min() / c[i])))
        i = j + 1
    return out


def pick(T, max_new, max_open):
    T = T.sort_values(["e", "trend"], ascending=[True, False])
    e, x = T["e"].values, T["x"].values
    starts = np.r_[0, np.flatnonzero(np.diff(e)) + 1, len(T)]
    open_x, taken, peak = [], [], 0
    for s, f in zip(starts[:-1], starts[1:]):
        d = e[s]
        open_x = [v for v in open_x if v > d]
        free = min(max_new, max_open - len(open_x))
        if free > 0:
            sel = np.arange(s, min(f, s + free))
            taken.extend(sel)
            open_x.extend(x[sel])
        peak = max(peak, len(open_x))
    return T.iloc[taken], peak


def lev(r, n, adv, L, sx=2):
    return np.where(adv >= 1.0 / L, -1.0, np.maximum(-1.0, L * (r - SPREAD_U * sx - FIN_PA / 365 * n)))


def daily_pnl_dd(C, v, stake):
    """Groesster Rueckgang in EUR auf Basis der Tages-Summen (Gewinne/Verluste am Ausstiegstag)."""
    pnl = pd.Series(v * stake - FEE, index=C["x"].values).groupby(level=0).sum().sort_index()
    cum = pnl.cumsum().values
    return float((np.maximum.accumulate(np.r_[0, cum])[1:] - cum).max()), float(pnl.min())


def report(T, n_stocks):
    p1d = int(np.datetime64(P1_END, "D").astype(np.int64))
    out = [f"🧮 *Positions-Test IBS-Scanner* – {n_stocks} S&P-500-Aktien, 2016–2025 (Tageskerzen)\n"
           f"Spread ×2, Gebühr {FEE:.0f} € je Trade. A) fester Einsatz {STAKE:.0f} € je Trade · "
           f"B) festes Kapital {CAPITAL:,.0f} € geteilt durch Plätze. ".replace(",", ".") +
           "DD = größter Rückgang, schlechtester Tag = größter Verlust an einem Tag."]
    rows = []
    for mn, mo in LIMITS:
        C, peak = pick(T, mn, mo)
        C = C.sort_values("x")
        yrs = max(0.5, (C["e"].max() - C["e"].min()) / 365.25)
        tpy = len(C) / yrs
        p1 = C["e"].values < p1d
        u = C["r"].values - SPREAD_U - FIN_PA / 365 * C["n"].values
        name = "unbegrenzt" if mn >= 999 else f"{mn} neu / {mo} offen"
        lines = [f"*{name}*{'  ← jetzt' if (mn, mo) == (3, 5) else ''} – {len(C)} Trades (~{tpy:.0f}/Jahr) · "
                 f"max. gleichzeitig {peak}",
                 f"Ohne Hebel Ø {u.mean() * 100:+.2f} % (16–20 {u[p1].mean() * 100:+.2f} | 21–25 {u[~p1].mean() * 100:+.2f}) · "
                 f"Treffer {(u > 0).mean() * 100:.0f} %"]
        for L in (5, 10):
            v = lev(C["r"].values, C["n"].values, C["adv"].values, L)
            ga = STAKE * v.sum() / yrs - FEE * tpy
            dda, worst_a = daily_pnl_dd(C, v, STAKE)
            stake_b = CAPITAL / min(mo, peak if mn >= 999 else mo)
            gb = stake_b * v.sum() / yrs - FEE * tpy
            ddb, _ = daily_pnl_dd(C, v, stake_b)
            v2 = v[~p1]
            yrs2 = max(0.5, (C["e"].max() - p1d) / 365.25)
            gb2 = stake_b * v2.sum() / yrs2 - FEE * (~p1).sum() / yrs2
            lines.append(f"{L}x: Ø {v.mean() * 100:+.1f} % · KO {(C['adv'].values >= 1 / L).mean() * 100:.1f} %\n"
                         f"   A {STAKE:.0f} €/Trade: {ga:+,.0f} €/Jahr · DD {dda:,.0f} € · schlechtester Tag {worst_a:,.0f} €\n"
                         f"   B {stake_b:,.0f} €/Trade: {gb:+,.0f} €/Jahr ({gb / CAPITAL * 100:+.0f} % aufs Kapital) · "
                         f"DD {ddb / CAPITAL * 100:.0f} % · nur 21–25: {gb2:+,.0f} €/Jahr".replace(",", "."))
            rows.append((name, L, gb, ddb, gb2))
        out.append("\n".join(lines))
    best = sorted([r for r in rows if r[2] > 0 and r[4] > 0], key=lambda r: -(r[2] / max(r[3], 1)))
    eur = lambda z: f"{z:+,.0f}".replace(",", ".")
    if best:
        out.append("🏆 *Bestes Verhältnis Ertrag/Rückgang bei festem Kapital* (B, gesamt und 2021–25 im Plus):\n" +
                   "\n".join(f"{k + 1}. {n} mit {L}x: {eur(g)} €/Jahr · DD {d / CAPITAL * 100:.0f} %"
                             for k, (n, L, g, d, _) in enumerate(best[:5])))
    else:
        out.append("🏆 Keine Variante bei festem Kapital gesamt und 2021–25 im Plus.")
    out.append("Hinweis: heutige S&P-Mitglieder = Überlebende. KO über Tagestiefs (nachts minimal mehr KOs). "
               "Bei B wird bei „unbegrenzt“ das Kapital durch die höchste je erreichte Zahl offener Trades geteilt.")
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


def synthetic(seed, n=2700):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-02", periods=n)
    c = 50 * np.exp(np.cumsum(rng.normal(0.0004, 0.018, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"h": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.007, n))),
                         "l": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.007, n))), "c": c}, index=idx)


def main():
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    rows, ok, t0 = [], 0, time.time()
    if test:
        for k in range(60):
            rows += trades(f"T{k}", synthetic(k))
            ok += 1
    else:
        if not os.environ.get("ALPACA_KEY") or not os.environ.get("ALPACA_SECRET"):
            telegram("❌ Positions-Test: Secrets ALPACA_KEY / ALPACA_SECRET fehlen.")
            sys.exit(1)
        tick = sp500()
        print(len(tick), "Aktien", flush=True)
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = {ex.submit(fetch, s): s for s in tick}
            for f in as_completed(futs):
                try:
                    D = f.result()
                except RuntimeError as e:
                    telegram(f"❌ Positions-Test abgebrochen: {e}")
                    raise
                except Exception as e:
                    print(futs[f], "Fehler", e, flush=True)
                    continue
                if D is None:
                    continue
                rows += trades(futs[f], D)
                ok += 1
                if ok % 50 == 0:
                    print(f"{ok} fertig, {(time.time() - t0) / 60:.1f} Min", flush=True)
    T = pd.DataFrame(rows, columns=["sym", "e", "x", "trend", "r", "n", "adv"])
    text = report(T, ok)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
