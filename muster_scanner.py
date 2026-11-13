"""Muster-Scanner rund um die US-Eroeffnung (Nasdaq-100, 1-Minuten-Daten 2021-2025 von Alpaca).

Frage: Gibt es Aktien/Situationen, die zur US-Eroeffnung regelmaessig fallen (geshortet werden)
oder steigen - und lohnt sich das nach Kosten, auch mit Hebel?

Ablauf:
 1) Je Aktie und Tag "Schnappschuesse": Kurs am Ende bestimmter Minuten (NY-Zeit) plus Tief/Hoch
    zwischen den Zeitpunkten (fuer Knock-outs). Fruehester Einstieg 9:31 (= 15:32 Berlin).
 2) Muster = Bedingung (zum Einstiegszeitpunkt bekannt) x Zeitfenster. Bedingungen:
    Gap-Stufe, erste Bewegung seit Eroeffnung, Gap+Gegenbewegung, QQQ-Gap, Wochentag, Vortag, je Aktie.
 3) SUCHEN nur in 2021-2023: Richtung = Vorzeichen des Durchschnitts; Muster kommt weiter bei
    >= 0,10 % Ø je Tag und t-Wert >= 3 (t ueber TAGES-Durchschnitte, damit viele Aktien am selben
    Tag nicht doppelt zaehlen).
 4) PRUEFEN in 2024-2025 (ungesehen): gleiche Richtung, Ø nach 0,05 % Spread > 0 und t >= 2.
 5) Ueberlebende: Ergebnis mit 10x-50x Knock-out (KO ueber Minutentiefs/-hochs), Spread, Gebuehren.
 6) Die Schnappschuss-Tabelle kommt als Datei per Telegram -> weitere Ideen ohne neuen Download pruefbar.
"""
import gzip
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

START, END = "2021-01-01T00:00:00Z", "2025-12-31T23:59:59Z"
SPLIT = pd.Timestamp("2024-01-01")
SPREAD_U, FEE, STAKE = 0.0005, 2.0, 200.0
LEVS = [10, 20, 30, 50]
MIN_TRAIN_MEAN, MIN_TRAIN_T, MIN_TEST_T = 0.0010, 3.0, 2.0

TICKERS = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
           "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
           "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
           "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
           "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()
MARKET = "QQQ"

# Schnappschuss-Minuten (NY): Kurs = Schluss der Minute, die um M beginnt (z. B. 571 = 9:31 -> ~9:32)
SNAP = {"0931": 571, "0935": 575, "0945": 585, "1000": 600, "1030": 630, "1100": 660, "1200": 720,
        "1300": 780, "1400": 840, "1500": 900, "1530": 930, "1555": 955}
NAMES = list(SNAP)
WINDOWS = [("0931", "0945"), ("0931", "1000"), ("0931", "1030"), ("0931", "1555"), ("0935", "1000"),
           ("0935", "1030"), ("0935", "1555"), ("1000", "1030"), ("1000", "1200"), ("1000", "1555"),
           ("1200", "1555"), ("1400", "1555"), ("1500", "1555"), ("1530", "1555")]


def berlin(hhmm):
    h, m = int(hhmm[:2]) + 6, int(hhmm[2:])
    return f"{h}:{m:02d}"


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
            rows.append((b["t"], b["o"], b["h"], b["l"], b["c"], b["v"]))
        tok = js.get("next_page_token")
        if not tok:
            break
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c", "v"])
    t = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    df["m"] = (t.dt.hour * 60 + t.dt.minute).astype(int)
    df["d"] = t.dt.tz_localize(None).dt.normalize()
    df = df[(df["m"] >= 570) & (df["m"] < 960)].drop(columns="t")
    return df.reset_index(drop=True)


# ---------------------------------------------------------------- Schnappschuesse
def snapshots(sym, df):
    m_all, o_all, h_all, l_all, c_all = (df[k].values for k in ("m", "o", "h", "l", "c"))
    v_all, dates = df["v"].values.astype(float), df["d"].values
    cut = np.r_[0, np.flatnonzero(dates[1:] != dates[:-1]) + 1, len(df)]
    mins = np.array(list(SNAP.values()))
    rows, prev_close, prev_prev, vol_hist = [], None, None, deque(maxlen=14)
    for s, e in zip(cut[:-1], cut[1:]):
        m, o, h, l, c, v = m_all[s:e], o_all[s:e], h_all[s:e], l_all[s:e], c_all[s:e], v_all[s:e]
        ok = len(m) >= 300 and m[0] == 570
        idx = np.searchsorted(m, mins, side="right") - 1
        ok = ok and (idx >= 0).all() and (m[np.maximum(idx, 0)] >= mins - 3).all() and m[-1] >= 958
        if ok and prev_close is not None:
            px = c[idx]
            lo = [l[idx[j] + 1:idx[j + 1] + 1].min() for j in range(len(idx) - 1)]
            hi = [h[idx[j] + 1:idx[j + 1] + 1].max() for j in range(len(idx) - 1)]
            vol5 = v[m < 575].sum()
            rv5 = vol5 / np.mean(vol_hist) if len(vol_hist) == 14 and np.mean(vol_hist) > 0 else np.nan
            rows.append([sym, pd.Timestamp(dates[s]), prev_close, prev_prev if prev_prev else np.nan, o[0], rv5]
                        + list(px) + lo + hi)
            vol_hist.append(vol5)
        if len(c):
            prev_prev, prev_close = prev_close, c[-1]
    cols = (["sym", "day", "pc", "ppc", "open", "rv5"] + [f"p{n}" for n in NAMES]
            + [f"lo{j}" for j in range(len(NAMES) - 1)] + [f"hi{j}" for j in range(len(NAMES) - 1)])
    return pd.DataFrame(rows, columns=cols)


# ---------------------------------------------------------------- Muster
def bucket(x, edges, labels):
    return pd.cut(x, [-np.inf] + edges + [np.inf], labels=labels)


def build_conditions(S, a):
    """Bedingungen, die zum Einstieg a bekannt sind. Rueckgabe: Liste (Name, Maske)."""
    gap = S["open"] / S["pc"] - 1
    first = S[f"p{a}"] / S["open"] - 1
    prev = S["pc"] / S["ppc"] - 1
    qgap = S["qgap"]
    conds = [("alle Aktien", pd.Series(True, index=S.index))]
    gl = ["Gap ≤ −2 %", "Gap −2…−1 %", "Gap −1…−0,3 %", "Gap ±0,3 %", "Gap +0,3…1 %", "Gap +1…2 %", "Gap ≥ +2 %"]
    gb = bucket(gap, [-0.02, -0.01, -0.003, 0.003, 0.01, 0.02], gl)
    conds += [(g, gb == g) for g in gl]
    fl = ["seit Eröffnung ≤ −1 %", "seit Eröffnung −1…−0,3 %", "seit Eröffnung ±0,3 %",
          "seit Eröffnung +0,3…1 %", "seit Eröffnung ≥ +1 %"]
    fb = bucket(first, [-0.01, -0.003, 0.003, 0.01], fl)
    conds += [(f, fb == f) for f in fl]
    conds += [("Gap ≥ +0,5 % & fällt seit Eröffnung", (gap >= 0.005) & (first < -0.002)),
              ("Gap ≥ +0,5 % & steigt weiter", (gap >= 0.005) & (first > 0.002)),
              ("Gap ≤ −0,5 % & steigt seit Eröffnung", (gap <= -0.005) & (first > 0.002)),
              ("Gap ≤ −0,5 % & fällt weiter", (gap <= -0.005) & (first < -0.002))]
    conds += [("QQQ-Gap ≤ −0,5 %", qgap <= -0.005), ("QQQ-Gap ±0,5 %", qgap.abs() < 0.005),
              ("QQQ-Gap ≥ +0,5 %", qgap >= 0.005),
              ("Aktie schwächer als QQQ (Gap ≥ 1 % darunter)", (gap - qgap) <= -0.01),
              ("Aktie stärker als QQQ (Gap ≥ 1 % darüber)", (gap - qgap) >= 0.01)]
    wd = S["day"].dt.dayofweek
    conds += [(n, wd == k) for k, n in enumerate(["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag"])]
    conds += [("Vortag ≤ −2 %", prev <= -0.02), ("Vortag ≥ +2 %", prev >= 0.02),
              ("Eröffnungsvolumen ≥ 2× normal", S["rv5"] >= 2)]
    for sym in sorted(S["sym"].unique()):
        conds.append((f"nur {sym}", S["sym"] == sym))
    return conds


def window_arrays(S, a, b):
    ia, ib = NAMES.index(a), NAMES.index(b)
    pa, pb = S[f"p{a}"].values, S[f"p{b}"].values
    lo = S[[f"lo{j}" for j in range(ia, ib)]].min(axis=1).values
    hi = S[[f"hi{j}" for j in range(ia, ib)]].max(axis=1).values
    return pb / pa - 1, 1 - lo / pa, hi / pa - 1      # Rendite, Gegenbewegung Long, Gegenbewegung Short


def day_stats(ret, days):
    g = pd.Series(ret).groupby(days).mean()
    n = len(g)
    if n < 2:
        return 0.0, 0.0, n
    sd = g.std(ddof=1)
    return float(g.mean()), float(g.mean() / sd * np.sqrt(n)) if sd > 0 else 0.0, n


def lev(r, adv, L, sx=1):
    return np.where(adv >= 1.0 / L, -1.0, np.maximum(-1.0, L * (r - SPREAD_U * sx)))


def scan(S):
    train = (S["day"] < SPLIT).values
    tested, cands, survivors = 0, [], []
    cache = {}
    for a, b in WINDOWS:
        r, adv_l, adv_s = window_arrays(S, a, b)
        cache[(a, b)] = (r, adv_l, adv_s)
        for name, mask in build_conditions(S, a):
            mk = mask.fillna(False).values & ~np.isnan(r)
            mtr, mte = mk & train, mk & ~train
            if mtr.sum() < 60 or mte.sum() < 30:
                continue
            tested += 1
            mean, t, nd = day_stats(r[mtr], S["day"].values[mtr])
            if nd < 60 or abs(mean) < MIN_TRAIN_MEAN or abs(t) < MIN_TRAIN_T:
                continue
            d = 1 if mean > 0 else -1
            cands.append((name, a, b, d, mean, t))
            net = d * r[mte] - SPREAD_U
            m2, t2, n2 = day_stats(net, S["day"].values[mte])
            if n2 >= 30 and m2 > 0 and t2 >= MIN_TEST_T:
                survivors.append(dict(name=name, a=a, b=b, d=d, tr_mean=mean, tr_t=t, te_mean=m2, te_t=t2,
                                      te_days=n2, te_n=int(mte.sum()), mask=mte))
    return tested, cands, survivors, cache


def open_short_report(S, cache):
    """Direkte Antwort auf 'werden Aktien zur Eroeffnung geshortet?'"""
    r = cache[("0931", "1000")][0]
    train = (S["day"] < SPLIT).values
    out = []
    for lab, msk in (("2021–23", train), ("2024–25", ~train)):
        mean, t, n = day_stats(r[msk], S["day"].values[msk])
        out.append(f"{lab}: Ø {mean * 100:+.3f} % (t {t:+.1f}, {n} Tage)")
    per = S.assign(r=r).groupby("sym")["r"].mean().sort_values()
    neg = per[per < -0.001].index.tolist()
    return ("*Fallen Aktien nach der Eröffnung?* (15:32 → 16:00 Uhr Berlin, alle Aktien)\n" + " · ".join(out) +
            f"\nAktien mit Ø ≤ −0,10 % (ganzer Zeitraum, ohne Prüfung): {len(neg)} – " + (", ".join(neg[:15]) or "keine"))


def report(S):
    tested, cands, surv, cache = scan(S)
    yrs_test = max(0.5, (S["day"].max() - SPLIT).days / 365.25)
    out = [open_short_report(S, cache),
           f"*Muster-Suche:* {tested} Muster getestet · {len(cands)} stark im Suchzeitraum 2021–23 · "
           f"*{len(surv)} bestätigt* in 2024–25 (nach Spread, t ≥ 2).\n"
           f"Zum Vergleich: Durch reinen Zufall wären etwa {max(0.1, tested * 0.0027 * 0.023):.1f} Bestätigungen zu erwarten."]
    if cands:
        top_c = sorted(cands, key=lambda x: -abs(x[5]))[:8]
        out.append("*Stärkste Muster im Suchzeitraum* (vor Prüfung)\n" + "\n".join(
            f"{'Long' if d == 1 else 'Short'} {n}, {berlin(a)}→{berlin(b)}: Ø {abs(m) * 100:.2f} % · t {abs(t):.1f}"
            for n, a, b, d, m, t in top_c))
    if surv:
        surv.sort(key=lambda x: -x["te_t"])
        lines = ["*✅ Bestätigte Muster* (Prüfzeitraum 2024–25, Ø je Tag nach Spread)"]
        for s in surv[:8]:
            r, adv_l, adv_s = cache[(s["a"], s["b"])]
            msk = s["mask"]
            rr = s["d"] * r[msk]
            adv = (adv_l if s["d"] == 1 else adv_s)[msk]
            tpy = s["te_n"] / yrs_test
            lv = []
            for L in LEVS:
                v = lev(rr, adv, L, 2)
                eur = STAKE * v.sum() / yrs_test - FEE * tpy
                lv.append(f"{L}x Ø {v.mean() * 100:+.1f} % KO {(adv >= 1 / L).mean() * 100:.0f} % → {eur:+,.0f} €/J".replace(",", "."))
            lines.append(f"{'Long' if s['d'] == 1 else 'Short'} *{s['name']}*, {berlin(s['a'])}→{berlin(s['b'])} Uhr\n"
                         f"Suche Ø {abs(s['tr_mean']) * 100:.2f} % (t {abs(s['tr_t']):.1f}) · Prüfung Ø {s['te_mean'] * 100:+.2f} % "
                         f"(t {s['te_t']:.1f}, {s['te_n']} Trades, ~{tpy:.0f}/Jahr)\n"
                         f"Spread ×2, {STAKE:.0f} € Einsatz, alle Trades: " + " · ".join(lv))
        out.append("\n\n".join(lines))
    else:
        out.append("*✅ Bestätigte Muster:* keine – nichts, was im Suchzeitraum stark war, hat sich 2024–25 nach Spread wiederholt.")
    return out


# ---------------------------------------------------------------- Telegram
def tg_request(method, body=None, files=None):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        return
    url = f"https://api.telegram.org/bot{tok}/{method}"
    if files:
        bnd = uuid.uuid4().hex
        parts = []
        for k, v in dict(body or {}, chat_id=chat).items():
            parts.append(f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
        for k, (fname, data) in files.items():
            parts.append(f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fname}\"\r\n"
                         f"Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n")
        parts.append(f"--{bnd}--\r\n".encode())
        req = urllib.request.Request(url, data=b"".join(parts),
                                     headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    else:
        req = urllib.request.Request(url, data=json.dumps(dict(body, chat_id=chat)).encode(),
                                     headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=120).read()


def telegram(text):
    chunks, cur = [], ""
    for block in text.split("\n\n"):
        if len(cur) + len(block) > 3500:
            chunks.append(cur)
            cur = ""
        cur += block + "\n\n"
    chunks.append(cur)
    for ch in chunks:
        for md in (True, False):
            try:
                body = {"text": ch if md else ch.replace("*", "")}
                if md:
                    body["parse_mode"] = "Markdown"
                tg_request("sendMessage", body)
                break
            except Exception as e:
                print("Telegram-Fehler:", e)


def send_file(S):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        gz.write(S.to_csv(index=False, float_format="%.6g").encode())
    data = buf.getvalue()
    print("Datei", len(data) // 1024, "KB", flush=True)
    try:
        tg_request("sendDocument", {"caption": "Schnappschüsse 2021–2025 (für weitere Muster-Tests)"},
                   {"document": ("schnappschuesse.csv.gz", data)})
    except Exception as e:
        print("Datei-Versand fehlgeschlagen:", e)
        telegram(f"(Datei konnte nicht gesendet werden: {e})")


# ---------------------------------------------------------------- Test & Start
def synthetic(seed, days=1250, drift_open=0.0):
    rng = np.random.default_rng(seed)
    rows, p = [], 100.0
    for d in pd.bdate_range("2021-01-04", periods=days):
        p *= np.exp(rng.normal(0, 0.012))
        for k in range(390):
            o = p
            mu = drift_open if k < 30 else 0.0
            p *= np.exp(rng.normal(mu, 0.0012))
            rows.append((o, max(o, p) * 1.0003, min(o, p) * 0.9997, p, float(rng.integers(500, 5000)), 570 + k, d))
    return pd.DataFrame(rows, columns=["o", "h", "l", "c", "v", "m", "d"])


def finish(parts):
    S = pd.concat(parts, ignore_index=True)
    q = S[S["sym"] == MARKET][["day", "open", "pc"]]
    qg = (q["open"] / q["pc"] - 1).values
    S = S[S["sym"] != MARKET].merge(pd.DataFrame({"day": q["day"].values, "qgap": qg}), on="day", how="left")
    S["qgap"] = S["qgap"].fillna(0.0)
    return S


def main():
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    parts, t0 = [], time.time()
    if test:
        # T0 bekommt ein eingebautes Muster (faellt 30 Min. nach Eroeffnung) -> muss gefunden werden
        for k, sym in enumerate(["T0", "T1", "T2", "T3", MARKET]):
            parts.append(snapshots(sym, synthetic(k, days=1250, drift_open=-0.0002 if sym == "T0" else 0.0)))
    else:
        if not os.environ.get("ALPACA_KEY") or not os.environ.get("ALPACA_SECRET"):
            telegram("❌ Muster-Scanner: Secrets ALPACA_KEY / ALPACA_SECRET fehlen in GitHub.")
            sys.exit(1)
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {ex.submit(fetch, s): s for s in TICKERS + [MARKET]}
            for f in as_completed(futs):
                s = futs[f]
                try:
                    df = f.result()
                except RuntimeError as e:
                    telegram(f"❌ Muster-Scanner abgebrochen: {e}")
                    raise
                except Exception as e:
                    print(s, "Fehler", e, flush=True)
                    continue
                if df is None or len(df) < 50000:
                    continue
                parts.append(snapshots(s, df))
                print(f"{len(parts)} fertig ({s}), {(time.time() - t0) / 60:.1f} Min", flush=True)
    S = finish(parts)
    head = (f"🔎 *Muster-Scanner US-Eröffnung* – {S['sym'].nunique()} Aktien, {S['day'].nunique()} Handelstage 2021–2025\n"
            "Zeiten = Berlin. Frühester Einstieg 15:32. Suchen 2021–23 → Prüfen 2024–25 (ungesehen).")
    text = "\n\n".join([head] + report(S) +
                       ["Hinweis: Ø je Tag = Durchschnitt aller Trades eines Tages, dann über die Tage gemittelt "
                        "(verhindert Scheingenauigkeit, wenn viele Aktien am selben Tag gleich laufen)."])
    print(text)
    if not test:
        telegram(text)
        send_file(S)


if __name__ == "__main__":
    main()
