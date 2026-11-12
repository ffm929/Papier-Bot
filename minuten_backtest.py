"""Minuten-Backtest: Intraday-Strategien mit Knock-outs 10x-50x auf Nasdaq-100-Aktien.

Daten: Alpaca (kostenloses Konto), 1-Minuten-Kerzen 2021-2025, alle US-Boersen (SIP), nur regulaere
Handelszeit 9:30-16:00 New York (15:30-22:00 Berlin). Keine Position ueber Nacht.

Realismus:
 - 1 Minute Reaktionszeit: Signal am Ende von Minute k -> Einstieg zum Schluss von Minute k+1.
 - Ausstieg genauso: Stopp/Ziel beruehrt in Minute k -> Verkauf zum Schluss von Minute k+1.
 - Spaetestens Verkauf zum Schluss der Minute 15:55 (21:56 Berlin).
 - Knock-out: Schwelle 1/Hebel gegen die Position; beruehrt ein Minutentief (Long) bzw. -hoch (Short)
   zwischen Einstieg und Verkauf die Schwelle -> Totalverlust.
 - Kosten: Spread 0,05 % vom Basiswert je Trade (x Hebel vom Einsatz), Test auch mit doppeltem Spread;
   Gebuehr 2 EUR je Trade (Kauf+Verkauf). Max. 3 Trades pro Strategie und Tag.

Strategien (feste Regeln aus Praxis/Literatur, nicht optimiert):
 1) ORB 5 Min (Stocks in Play): Richtung der ersten 5-Min-Kerze, nur wenn deren Volumen >= 2x
    Durchschnitt der letzten 14 Tage; Stopp = andere Seite der Spanne; raus 15:55. Top 3 nach Volumen.
 2) ORB 15 Min Ausbruch: erster Schluss ueber/unter der Spanne 9:30-9:45 (bis 12:00); Stopp = Mitte.
 3) Momentum: Erste halbe Stunde (Vortagesschluss -> 10:00) >= 1 % -> gleiche Richtung 15:30-15:55.
 4) VWAP-Rueckkehr: ab 10:00 Kurs >= 1,5 % vom VWAP entfernt, dann Umkehrkerze (noch >= 1 % entfernt)
    -> Richtung VWAP; Ziel = VWAP, Stopp = Extrem seit Ausdehnung.

Pruefung gegen Zufall: gleiche Trades (Einstieg, Stopp-/Zielabstand, Haltezeitregel), aber zufaellige
Richtung. Zeitraeume 2021-2022 und 2023-2025 getrennt.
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

START, END = "2021-01-01T00:00:00Z", "2025-12-31T23:59:59Z"
P1_END = pd.Timestamp("2023-01-01")
LEVS = [10, 20, 30, 50]
SPREAD_U, FEE, STAKE = 0.0005, 2.0, 200.0
MAX_DAY = 3
N_RANDOM = 1000
PASS = 10.0

TICKERS = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
           "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
           "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
           "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
           "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()

STRATS = [("orb5", "ORB 5 Min (Stocks in Play)"), ("orb15", "ORB 15 Min Ausbruch"),
          ("mom", "Momentum 1. → letzte halbe Stunde"), ("vwap", "VWAP-Rückkehr")]


# ---------------------------------------------------------------- Alpaca-Daten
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
        q = dict(timeframe="1Min", start=START, end=END, limit=10000, adjustment="split", feed="sip")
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
                    raise RuntimeError(f"Alpaca-Schlüssel abgelehnt ({e.code}) – Secrets prüfen")
                time.sleep(5 * (attempt + 1))
            except Exception:
                time.sleep(5 * (attempt + 1))
        if js is None:
            break
        for b in js.get("bars") or []:
            rows.append((b["t"], b["o"], b["h"], b["l"], b["c"], b["v"], b.get("vw", b["c"])))
        tok = js.get("next_page_token")
        if not tok:
            break
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c", "v", "vw"])
    t = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    df["m"] = (t.dt.hour * 60 + t.dt.minute).astype(int)
    df["d"] = t.dt.tz_localize(None).dt.normalize()
    df = df[(df["m"] >= 570) & (df["m"] < 960)].drop(columns="t")
    return df.reset_index(drop=True)


# ---------------------------------------------------------------- Handels-Simulation
def outcome(o, h, l, c, ke, kl, d, sdist, tdist):
    """Einstieg zum Schluss von ke, Richtung d. Rueckgabe (Rendite, groesste Gegenbewegung) oder None."""
    a = ke + 1
    if a > kl:
        return None
    E = c[ke]
    H, Lo = h[a:kl + 1], l[a:kl + 1]
    if d == 1:
        stop = E * (1 - sdist) if sdist else -np.inf
        tgt = E * (1 + tdist) if tdist else np.inf
        trig = (Lo <= stop) | (H >= tgt)
    else:
        stop = E * (1 + sdist) if sdist else np.inf
        tgt = E * (1 - tdist) if tdist else -np.inf
        trig = (H >= stop) | (Lo <= tgt)
    kx = min(a + int(np.argmax(trig)) + 1, kl) if trig.any() else kl  # 1 Minute Reaktionszeit
    r = d * (c[kx] / E - 1)
    adv = (1 - l[a:kx + 1].min() / E) if d == 1 else (h[a:kx + 1].max() / E - 1)
    return r, adv


def first(cond):
    return int(np.argmax(cond)) if cond.any() else -1


def process(sym, df):
    """Alle Kandidaten-Trades einer Aktie: je Trade beide Richtungen (fuer den Zufallsvergleich)."""
    out = []
    m_all, o_all, h_all, l_all = df["m"].values, df["o"].values, df["h"].values, df["l"].values
    c_all, v_all, vw_all = df["c"].values, df["v"].values.astype(float), df["vw"].values
    dates = df["d"].values
    cut = np.r_[0, np.flatnonzero(dates[1:] != dates[:-1]) + 1, len(df)]
    vol_hist, prev_close = deque(maxlen=14), None
    for s, e in zip(cut[:-1], cut[1:]):
        m, o, h, l, c = m_all[s:e], o_all[s:e], h_all[s:e], l_all[s:e], c_all[s:e]
        v, vw = v_all[s:e], vw_all[s:e]
        day = pd.Timestamp(dates[s])
        if len(m) < 300 or m[0] != 570:
            prev_close = c[-1] if len(c) else prev_close
            continue
        kl = int(np.searchsorted(m, 956)) - 1          # letzte Minute <= 15:55
        if m[kl] < 950:                                 # verkuerzter Handelstag
            prev_close = c[-1]
            continue

        def add(key, ke, d, sdist, tdist, rank):
            if ke < 0 or ke >= kl:
                return
            L = outcome(o, h, l, c, ke, kl, d, sdist, tdist)
            S = outcome(o, h, l, c, ke, kl, -d, sdist, tdist)
            if L is None or S is None:
                return
            out.append((key, sym, day, rank, d, L[0], L[1], S[0], S[1]))

        # 1) ORB 5 Min, Stocks in Play
        k4 = int(np.searchsorted(m, 575)) - 1
        vol5 = v[:k4 + 1].sum()
        if len(vol_hist) == 14 and k4 >= 2 and m[k4 + 1] <= 577:
            rv = vol5 / max(np.mean(vol_hist), 1.0)
            d = int(np.sign(c[k4] - o[0]))
            if rv >= 2 and d != 0:
                ke = k4 + 1
                E = c[ke]
                lo, hi = l[:k4 + 1].min(), h[:k4 + 1].max()
                sd = (E - lo) / E if d == 1 else (hi - E) / E
                if sd > 0:
                    add("orb5", ke, d, sd, None, rv)
        vol_hist.append(vol5)

        # 2) ORB 15 Min Ausbruch (bis 12:00)
        k14 = int(np.searchsorted(m, 585)) - 1
        hi15, lo15 = h[:k14 + 1].max(), l[:k14 + 1].min()
        mid = (hi15 + lo15) / 2
        w = (m >= 585) & (m < 720)
        idx = np.flatnonzero(w)
        if len(idx):
            cw = c[idx]
            f = first((cw > hi15) | (cw < lo15))
            if f >= 0:
                k = idx[f]
                d = 1 if c[k] > hi15 else -1
                ke = k + 1
                sd = abs(c[min(ke, kl)] - mid) / c[min(ke, kl)]
                if sd > 0 and (c[min(ke, kl)] - mid) * d > 0:
                    add("orb15", ke, d, sd, None, -float(m[k]))

        # 3) Momentum: Vortagesschluss -> 10:00, dann 15:30-15:55
        if prev_close:
            k59 = int(np.searchsorted(m, 600)) - 1
            r1 = c[k59] / prev_close - 1
            ke = int(np.searchsorted(m, 930))
            if abs(r1) >= 0.01 and ke < kl and m[ke] <= 932:
                add("mom", ke, 1 if r1 > 0 else -1, None, None, abs(r1))

        # 4) VWAP-Rueckkehr (10:00-15:00)
        cv = np.cumsum(v)
        vwap = np.cumsum(vw * v) / np.where(cv > 0, cv, 1)
        dev = c / vwap - 1
        w = np.flatnonzero((m >= 600) & (m < 900))
        best = None
        if len(w):
            for d, arm, trig_ok, rev in ((1, dev[w] <= -0.015, dev[w] <= -0.01, c[w] > o[w]),
                                         (-1, dev[w] >= 0.015, dev[w] >= 0.01, c[w] < o[w])):
                fa = first(arm)
                if fa < 0:
                    continue
                cand = trig_ok & rev
                cand[:fa + 1] = False
                fs = first(cand)
                if fs < 0:
                    continue
                ka, ks = w[fa], w[fs]
                if best is None or ks < best[1]:
                    best = (d, ks, ka)
        if best:
            d, ks, ka = best
            ke = ks + 1
            if ke < kl:
                E = c[ke]
                td = abs(vwap[ke] / E - 1)
                ext = l[ka:ke + 1].min() if d == 1 else h[ka:ke + 1].max()
                sd = max(abs(E - ext) / E, 0.001)
                if td > 0.0005 and (vwap[ke] - E) * d > 0:
                    add("vwap", ke, d, sd, td, abs(dev[ks]))
        prev_close = c[-1]
    return out


# ---------------------------------------------------------------- Auswertung
def lev(r, adv, L, sx=1):
    return np.where(adv >= 1.0 / L, -1.0, np.maximum(-1.0, L * (r - SPREAD_U * sx)))


def pf(v):
    w, lo = v[v > 0].sum(), -v[v < 0].sum()
    return w / lo if lo > 0 else 99.0


def max_dd(v):
    cum = np.cumsum(v)
    return float((np.maximum.accumulate(np.r_[0, cum])[1:] - cum).max()) if len(v) else 0.0


def evaluate(trades, rng):
    cols = ["k", "t", "day", "rank", "d", "rl", "al", "rs", "as_"]
    df = pd.DataFrame(trades, columns=cols)
    out, best = [], []
    for key, name in STRATS:
        g = df[df["k"] == key]
        if g.empty:
            out.append(f"*{name}*: keine Signale")
            continue
        g = g.sort_values(["day", "rank"], ascending=[True, False]).groupby("day").head(MAX_DAY)
        g = g.sort_values("day")
        isl = (g["d"].values == 1)
        r = np.where(isl, g["rl"], g["rs"]).astype(float)
        adv = np.where(isl, g["al"], g["as_"]).astype(float)
        ro = np.where(isl, g["rs"], g["rl"]).astype(float)       # Gegenrichtung
        p1 = (g["day"] < P1_END).values
        yrs = max(0.5, (g["day"].max() - g["day"].min()).days / 365.25)
        tpy = len(g) / yrs
        net = r - SPREAD_U
        neto = ro - SPREAD_U
        ps = []
        for msk in (p1, ~p1):
            if msk.sum() < 20:
                ps.append(float("nan"))
                continue
            pick = rng.random((N_RANDOM, int(msk.sum()))) < 0.5
            tot = np.where(pick, net[msk], neto[msk]).sum(axis=1)
            ps.append(float((tot >= net[msk].sum()).mean() * 100))
        lines = [f"*{name}* – {len(g)} Trades (~{tpy:.0f}/Jahr)",
                 f"Ohne Hebel Ø {net.mean() * 100:+.3f} % · Long {net[isl].mean() * 100 if isl.any() else 0:+.3f} % · "
                 f"Short {net[~isl].mean() * 100 if (~isl).any() else 0:+.3f} % · "
                 f"Zufallsrichtung besser 21–22 {ps[0]:.0f} % · 23–25 {ps[1]:.0f} %"]
        for sx in (1, 2):
            parts = []
            for L in LEVS:
                v = lev(r, adv, L, sx)
                ko = (adv >= 1.0 / L).mean() * 100
                parts.append(f"{L}x Ø {v.mean() * 100:+.1f} % KO {ko:.0f} % DD {max_dd(v):.0f} "
                             f"({v[p1].mean() * 100 if p1.any() else 0:+.1f}|{v[~p1].mean() * 100 if (~p1).any() else 0:+.1f})")
            lines.append(f"Spread ×{sx}: " + " · ".join(parts))
        eur = []
        for L in LEVS:
            v2 = lev(r, adv, L, 2)
            e = STAKE * v2.sum() / yrs - FEE * tpy
            eur.append(f"{L}x {e:+,.0f} €".replace(",", "."))
            if (ps[0] < PASS and ps[1] < PASS and p1.any() and (~p1).any()
                    and v2[p1].mean() > 0 and v2[~p1].mean() > 0 and e > 0):
                best.append((e, name, L, v2.mean(), (adv >= 1.0 / L).mean(), max_dd(v2)))
        lines.append(f"Netto/Jahr bei {STAKE:.0f} € Einsatz, Spread ×2, nach Gebühren: " + " · ".join(eur))
        out.append("\n".join(lines))
    if best:
        best.sort(reverse=True)
        out.append("🏆 *Beste Kombinationen* (Zufallsrichtung in beiden Zeiträumen < 10 % besser, "
                   "mit doppeltem Spread in beiden Zeiträumen im Plus, nach Gebühren)\n" +
                   "\n".join(f"{k + 1}. {n} mit {L}x: {e:+,.0f} €/Jahr · Ø {m * 100:+.1f} % · KO {ko * 100:.0f} % · DD {dd:.0f} Einsätze"
                             .replace(",", ".") for k, (e, n, L, m, ko, dd) in enumerate(best[:5])))
    else:
        out.append("🏆 *Beste Kombination:* keine – keine Strategie besteht Zufallstest UND bleibt mit "
                   "doppeltem Spread nach Gebühren im Plus.")
    return out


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


def synthetic(seed, days=300):
    rng = np.random.default_rng(seed)
    rows, p = [], 100.0
    for d in pd.bdate_range("2022-06-01", periods=days):
        p *= np.exp(rng.normal(0, 0.012))
        for k in range(390):
            o = p
            p *= np.exp(rng.normal(0, 0.0012))
            v = float(rng.integers(500, 5000)) * (8 if k < 5 and rng.random() < 0.15 else 1)
            rows.append((o, max(o, p) * (1 + abs(rng.normal(0, 3e-4))), min(o, p) * (1 - abs(rng.normal(0, 3e-4))),
                         p, v, (o + p) / 2, 570 + k, d))
    return pd.DataFrame(rows, columns=["o", "h", "l", "c", "v", "vw", "m", "d"])


def main():
    global N_RANDOM
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    rng = np.random.default_rng(11)
    trades, ok, t0 = [], 0, time.time()
    if test:
        N_RANDOM = 200
        for k in range(8):
            trades += process(f"T{k}", synthetic(k))
            ok += 1
    else:
        if not os.environ.get("ALPACA_KEY") or not os.environ.get("ALPACA_SECRET"):
            telegram("❌ Minuten-Backtest: Secrets ALPACA_KEY / ALPACA_SECRET fehlen in GitHub.")
            sys.exit(1)
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {ex.submit(fetch, s): s for s in TICKERS}
            for f in as_completed(futs):
                s = futs[f]
                try:
                    df = f.result()
                except RuntimeError as e:
                    telegram(f"❌ Minuten-Backtest abgebrochen: {e}")
                    raise
                except Exception as e:
                    print(s, "Fehler", e, flush=True)
                    continue
                if df is None or len(df) < 50000:
                    print(s, "zu wenig Daten", flush=True)
                    continue
                trades += process(s, df)
                ok += 1
                print(f"{ok} Aktien fertig ({s}), {len(trades)} Kandidaten, {(time.time() - t0) / 60:.1f} Min", flush=True)
    out = [f"⏱ *Minuten-Backtest Intraday 10x–50x* – {ok} Nasdaq-100-Aktien, 1-Min-Kerzen 2021–2025\n"
           "Ein- und Ausstieg je 1 Min nach Signal, raus spätestens 21:56 Uhr, keine Nacht. Ø/KO = je Trade vom Einsatz; "
           "DD in Einsätzen; (21–22|23–25) = Ø je Zeitraum. Max. 3 Trades je Strategie und Tag."]
    out += evaluate(trades, rng)
    out.append("Hinweis: Spread der Knock-outs bei TR kann zur US-Eröffnung (15:30) breiter sein. "
               "Heutige Mitglieder = Überlebende (für Richtungs-Zufallstest kaum relevant).")
    text = "\n\n".join(out)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
