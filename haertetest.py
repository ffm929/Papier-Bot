"""Haertepruefung: IBS 1 Tag vs. IBS ueber Nacht mit Knock-outs (Hebel 10-50).

Teil A (Tagesdaten 2012-2025, Rangliste max. 3 neu/Tag, 5 offen, staerkster Trend zuerst):
  - Spread x1 / x2 / x4 (Basis 0,05 % vom Basiswert je Trade, wirkt mit Hebel)
  - Gebuehren: 2 EUR je Trade (Kauf + Verkauf) -> Netto-EUR pro Jahr je Einsatz 50/100/200/500 EUR
    (bei Spread x2 als realistische Annahme)
Teil B (Stundendaten MIT Vor-/Nachboerse, letzte ~730 Tage, alle Signale):
  - KO-Quote "nur Eroeffnung/Tagestief" gegen "inkl. Nachboerse 16-20 Uhr NY + Vorboerse 4-9:30 NY"
  - Einstieg erst ~23:00 Berlin (Schluss der Nachboersen-Stunde 16-17 Uhr NY) statt 22:00-Schluss
Signal: IBS < 0,2 und Schluss > SMA200. Ueber Nacht: raus naechste Eroeffnung. 1 Tag: raus naechster Schluss.
"""
import json
import os
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

START, END = "2012-01-01", "2025-12-31"
P1_END = pd.Timestamp("2020-01-01")
LEVS = [10, 15, 20, 30, 50]
SPREAD_U, FIN_PA, FEE = 0.0005, 0.07, 2.0
SPREAD_X = [1, 2, 4]
STAKES = [50, 100, 200, 500]
MAX_NEW, MAX_OPEN = 3, 5

TICKERS = ("AAPL MSFT NVDA AMZN META GOOGL AVGO TSLA COST NFLX TMUS ASML CSCO AMD PEP ADBE LIN INTU TXN QCOM "
           "ISRG AMGN BKNG CMCSA AMAT HON ARM PANW ADP VRTX GILD MU SBUX ADI LRCX MELI INTC KLAC MDLZ CTAS "
           "PYPL CRWD SNPS CDNS REGN MAR ABNB ORLY CEG FTNT MRVL DASH WDAY CSX PDD ADSK ROP NXPI CHTR AEP "
           "PCAR MNST TTD CPRT PAYX FANG ROST KDP ODFL AZN FAST BKR EA VRSK XEL CTSH KHC EXC GEHC DDOG "
           "CCEP LULU IDXX TEAM ZS CSGP ON TTWO DXCM CDW BIIB WBD GFS MDB MCHP PLTR APP AXON SHOP").split()

STRATS = [("ibs_1t", "IBS 1 Tag"), ("ibs_nacht", "IBS über Nacht")]


# ---------------------------------------------------------------- Daten
def _download(tickers, **kw):
    import yfinance as yf
    out = {}
    for k in range(0, len(tickers), 25):
        chunk = tickers[k:k + 25]
        for attempt in range(3):
            try:
                d = yf.download(chunk, progress=False, group_by="ticker", threads=True, **kw)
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
                x = x[(x > 0).all(axis=1)]
                if len(x):
                    out[t] = x
            except Exception:
                pass
        time.sleep(2)
    return out


def load_daily(tickers):
    out = _download(tickers, start=START, end=END, auto_adjust=True)
    for t in list(out):
        out[t].index = pd.to_datetime(out[t].index).tz_localize(None)
        if len(out[t]) < 450:
            del out[t]
    return out


def load_hourly(tickers):
    out = _download(tickers, period="730d", interval="60m", prepost=True, auto_adjust=True)
    for t in list(out):
        ix = pd.to_datetime(out[t].index)
        ix = ix.tz_localize("UTC") if ix.tz is None else ix
        out[t].index = ix.tz_convert("America/New_York")
    return out


def load_daily_recent(tickers):
    """Tagesdaten passend zu den Stundendaten (gleiche Kursbasis), mit Vorlauf fuer SMA200."""
    out = _download(tickers, period="4y", auto_adjust=True)
    for t in list(out):
        out[t].index = pd.to_datetime(out[t].index).tz_localize(None)
    return out


# ---------------------------------------------------------------- Signale
def prep(D):
    o, h, l, c = (D[k].values.astype(float) for k in ("open", "high", "low", "close"))
    sma = pd.Series(c).rolling(200).mean().values
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    sig = (c > sma) & (ibs < 0.2)
    sig[:200] = False
    sig[-2:] = False
    i = np.flatnonzero(sig)
    days = D.index.values.astype("datetime64[D]").astype(np.int64)
    return dict(o=o, h=h, l=l, c=c, i=i, trend=(c / sma - 1)[i], days=days)


def trades(P, key):
    o, l, c, i, days = P["o"], P["l"], P["c"], P["i"], P["days"]
    n = days[i + 1] - days[i]
    if key == "ibs_nacht":
        r = o[i + 1] / c[i] - 1
        return r, np.minimum(r, 0), n
    r = c[i + 1] / c[i] - 1
    return r, np.minimum(o[i + 1], l[i + 1]) / c[i] - 1, n


def lev(r, mae, n, L, sx=1):
    res = np.maximum(-1.0, L * (r - SPREAD_U * sx - FIN_PA / 365 * n))
    return np.where(mae <= -1.0 / L, -1.0, res)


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
    return pd.concat(keep) if keep else df.iloc[:0]


def max_dd(v):
    cum = np.cumsum(v)
    return float((np.maximum.accumulate(np.r_[0, cum])[1:] - cum).max()) if len(v) else 0.0


# ---------------------------------------------------------------- Teil A
def part_a(daily):
    pools = {k: [] for k, _ in STRATS}
    for t, D in daily.items():
        P = prep(D)
        if len(P["i"]) == 0:
            continue
        for key, _ in STRATS:
            r, mae, n = trades(P, key)
            pools[key].append(pd.DataFrame(dict(e=D.index[P["i"]], x=D.index[P["i"] + 1], trend=P["trend"],
                                                r=r, mae=mae, n=n)))
    out = ["*Teil A – Spread & Gebühren* (2012–2025, Rangliste max. 3/Tag)\n"
           "Format: Hebel /Jahr in Einsätzen (DD) · 19|25 = Ø je Trade 2012–19 | 2020–25"]
    for key, name in STRATS:
        cap = capped(pd.concat(pools[key], ignore_index=True))
        yrs = max(0.5, (cap["e"].max() - cap["e"].min()).days / 365.25)
        tpy = len(cap) / yrs
        c1 = (cap["e"] < P1_END).values
        lines = [f"*{name}* – {len(cap)} Trades (~{tpy:.0f}/Jahr)"]
        for sx in SPREAD_X:
            parts = []
            for L in LEVS:
                v = lev(cap["r"].values, cap["mae"].values, cap["n"].values, L, sx)
                parts.append(f"{L}x {v.sum() / yrs:+.0f} ({max_dd(v):.0f}) {v[c1].mean() * 100:+.1f}|{v[~c1].mean() * 100:+.1f}")
            lines.append(f"Spread ×{sx}: " + " · ".join(parts))
        lines.append(f"Netto €/Jahr bei Spread ×2 nach {FEE:.0f} € Gebühr je Trade (~{tpy * FEE:.0f} €/Jahr):")
        for L in LEVS:
            v = lev(cap["r"].values, cap["mae"].values, cap["n"].values, L, 2)
            g = v.sum() / yrs
            lines.append(f"{L}x: " + " · ".join(f"{s} € → {s * g - tpy * FEE:+,.0f}".replace(",", ".") for s in STAKES))
        out.append("\n".join(lines))
    return out


# ---------------------------------------------------------------- Teil B
def hourly_parts(H):
    """Alles aus EINER Quelle (Stundendaten): Tageskerzen aus der regulaeren Sitzung 9:30-16:00 NY,
    Tiefs der Nachboerse und Vorboerse, Kurs um 17:00 NY (= 23:00 Berlin)."""
    t = H.index
    mins = np.asarray(t.hour * 60 + t.minute)
    date = pd.DatetimeIndex(t.tz_localize(None).normalize())
    reg = (mins >= 9 * 60 + 30) & (mins < 16 * 60)
    R = H[reg]
    rd = date[reg]
    D = pd.DataFrame({"open": R["open"].groupby(rd).first(), "high": R["high"].groupby(rd).max(),
                      "low": R["low"].groupby(rd).min(), "close": R["close"].groupby(rd).last()}).dropna()

    def gmin(mask):
        return H["low"][mask].groupby(date[mask]).min()

    post_all = gmin(mins >= 16 * 60)                      # 16-20 Uhr NY (22-02 Uhr Berlin)
    post_tr = gmin((mins >= 16 * 60) & (mins < 17 * 60))  # 16-17 Uhr NY (bis 23 Uhr Berlin, TR-Handelszeit)
    pre = gmin(mins < 9 * 60 + 30)                        # 4-9:30 Uhr NY (10-15:30 Uhr Berlin)
    m16 = (mins >= 16 * 60) & (mins < 17 * 60)
    px17 = H["close"][m16].groupby(date[m16]).last()
    return D, post_all, post_tr, pre, px17


def part_b(hourly):
    rows = {k: [] for k, _ in STRATS}
    late, cover = [], [0, 0]
    for t, H in hourly.items():
        D, post_all, post_tr, pre, px17 = hourly_parts(H)
        if len(D) < 260:
            continue
        P = prep(D)
        i = P["i"]
        if len(i) == 0:
            continue
        d0, d1 = D.index[i], D.index[i + 1]
        c0 = P["c"][i]
        pa, pt = (s.reindex(d0).values for s in (post_all, post_tr))
        pr = pre.reindex(d1).values
        cover[0] += int((~np.isnan(pa) & ~np.isnan(pr)).sum())
        cover[1] += len(i)
        ext_all = np.fmin(pa, pr) / c0 - 1          # ganze Vor-/Nachboerse
        ext_tr = np.fmin(pt, pr) / c0 - 1           # nur solange TR handelt (bis 23 Uhr + Vorboerse)
        p17 = px17.reindex(d0).values
        base = np.where(np.isnan(p17), c0, p17)     # Einstieg ~23:00 Berlin
        late += list((p17 / c0 - 1)[~np.isnan(p17)])
        Q = dict(P, i=i)
        for key, _ in STRATS:
            r, mae, n = trades(Q, key)
            exit_px = P["o"][i + 1] if key == "ibs_nacht" else P["c"][i + 1]
            path_low = c0 * (1 + mae)                                  # Eroeffnung bzw. Tagestief Folgetag
            low_late = np.fmin(path_low, pr)   # nach Einstieg 23 Uhr: TR handelt erst wieder ab Vorboerse
            rows[key].append(pd.DataFrame(dict(
                r=r, n=n, mae=mae,
                mae_tr=np.fmin(mae, ext_tr), mae_all=np.fmin(mae, ext_all),
                r_late=exit_px / base - 1, mae_late=np.minimum(low_late / base - 1, 0))))
    late = np.array(late)
    out = [f"*Teil B – Vor-/Nachbörse* (nur Stundendaten, Signale ~letzte 14 Monate, alle Signale)\n"
           f"Abdeckung: {cover[0]}/{cover[1]} Signale"
           + (f" · Kurs 23:00 vs. 22:00-Schluss: Ø {late.mean() * 100:+.3f} % · Median {np.median(late) * 100:+.3f} %"
              if len(late) else "")
           + "\nKO: nur Börse → TR-Zeiten (bis 23 Uhr + Vorbörse) → ganze Vor/Nach\n"
             "Ø: nur Börse → TR-Zeiten → ganze Vor/Nach → Einstieg 23 Uhr (TR-Zeiten)"]
    for key, name in STRATS:
        if not rows[key]:
            out.append(f"*{name}*: keine Signale")
            continue
        df = pd.concat(rows[key], ignore_index=True)
        r, n = df["r"].values, df["n"].values
        lines = [f"*{name}* – {len(df)} Signale"]
        for L in LEVS:
            ko = [(df[m].values <= -1 / L).mean() * 100 for m in ("mae", "mae_tr", "mae_all")]
            av = [lev(r, df[m].values, n, L).mean() * 100 for m in ("mae", "mae_tr", "mae_all")]
            av.append(lev(df["r_late"].values, df["mae_late"].values, n, L).mean() * 100)
            lines.append(f"{L}x: KO {ko[0]:.1f}→{ko[1]:.1f}→{ko[2]:.1f} % · "
                         f"Ø {av[0]:+.1f}→{av[1]:+.1f}→{av[2]:+.1f}→{av[3]:+.1f} %")
        out.append("\n".join(lines))
    return out


# ---------------------------------------------------------------- Telegram / Test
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


def synthetic(n, seed, start="2012-01-02"):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n)
    c = 50 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, 0.006, n))
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n))),
                         "low": np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n))), "close": c}, index=idx)


def synthetic_hourly(D, seed):
    """Stundenkerzen: Vorboerse 4-9 Uhr, regulaer 9:30-15:30, Nachboerse 16-19 Uhr (NY)."""
    rng = np.random.default_rng(seed)
    rows = []
    for d in D.index[-500:]:
        o, c = D["open"].loc[d], D["close"].loc[d]
        slots = [pd.Timedelta(hours=h) for h in range(4, 10)]
        slots += [pd.Timedelta(hours=9, minutes=30) + pd.Timedelta(hours=k) for k in range(7)]
        slots += [pd.Timedelta(hours=h) for h in range(16, 20)]
        for s in slots:
            mins = s.total_seconds() / 60
            if mins < 570:
                p = o * np.exp(rng.normal(0, 0.003))
            elif mins < 960:
                p = o + (c - o) * (mins - 570) / 360
            else:
                p = c * np.exp(rng.normal(0, 0.003))
            rows.append((pd.Timestamp(d) + s, p, p * 1.002, p * (1 - abs(rng.normal(0, 0.005))), p))
    H = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close"]).set_index("ts")
    H.index = H.index.tz_localize("America/New_York")
    return H


def main():
    test = len(sys.argv) > 1 and sys.argv[1] == "selbsttest"
    with_a = os.environ.get("TEIL_A") == "1"   # Teil A ist schon gelaufen -> standardmaessig nur Teil B
    if test:
        daily = {f"T{k}": synthetic(3500, k) for k in range(25)}
        hourly = {t: synthetic_hourly(D, k) for k, (t, D) in enumerate(daily.items())}
        with_a = True
    else:
        daily = load_daily(TICKERS) if with_a else {}
        hourly = load_hourly(TICKERS)
        print(len(hourly), "Aktien Stundendaten", flush=True)
    out = [f"🧪 *Härteprüfung v2 IBS 1 Tag vs. IBS über Nacht* – {len(hourly)} Aktien"]
    if with_a:
        out += part_a(daily)
    try:
        out += part_b(hourly)
    except Exception as e:
        out.append(f"Teil B fehlgeschlagen: {e}")
    out.append("Hinweis: Vor-/Nachbörse = wenig Umsatz, einzelne Ausreißer-Kurse möglich. Ob dein Emittent dort "
               "ausknockt, steht in den Produktbedingungen (Beobachtungszeitraum der Barriere).")
    text = "\n\n".join(out)
    print(text)
    if not test:
        telegram(text)


if __name__ == "__main__":
    main()
