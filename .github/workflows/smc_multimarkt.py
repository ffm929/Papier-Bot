"""SMC-Assistent Backtest auf mehreren Maerkten (EURUSD, Gold, NAS100, BTC).

Bildet die Logik des Pine-Indikators "SMC EURUSD Assistent" 1:1 nach:
Daily-Bias (EMA 20 + Swing 3) -> ADR-Filter (< 70 %) -> 4H-Orderblock aus
Strukturbruch -> 15m-CHoCH im OB -> SL hinter Extrem, TP Gegen-OB / PDH-PDL / 2R,
Mindest-CRV 1,5.

Unterschiede zum Indikator (bewusst, fuer den Backtest):
- Nur eine Position gleichzeitig (neue Signale waehrend eines Trades werden ignoriert).
- Treffen SL und TP in derselben 15m-Kerze, zaehlt der SL (vorsichtig).
- Stop-Puffer und Mindest-Stop: EURUSD wie im Indikator (1 bzw. 10 Pips),
  andere Maerkte relativ zur ADR (gleiches Verhaeltnis wie bei EURUSD, ~70 Pips ADR).
- Kosten: Spread je Markt, bei BTC zusaetzlich Swap pro Nacht.

Aufruf:  python smc_multimarkt.py          (laedt Daten, testet, schickt Telegram)
         python smc_multimarkt.py selbsttest (synthetische Daten, kein Download)
"""
import glob
import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile

import numpy as np
import pandas as pd

START = "2020-01-01"
END = "2025-12-31"
RISK_EUR = 50.0
N_RANDOM = 500

# Einstellungen wie im Indikator
EMA_LEN = 20
SW_D = 3
ADR_LEN = 14
ADR_MAX = 70.0
SW_4H = 3
SW_15 = 3
EXP_BARS = 16  # 4 Stunden auf 15m
MIN_CRV = 1.5

MARKETS = {
    # name: (quelle, symbol, spread (Preis), spread_rel, pip, swap_long_pa, swap_short_pa, tagesgrenze)
    "EURUSD": dict(src="duka", sym="eurusd", spread=0.00010, spread_rel=0.0, pip=0.0001, swl=0.0, sws=0.0, day="ny"),
    "Gold": dict(src="duka", sym="xauusd", spread=0.30, spread_rel=0.0, pip=None, swl=0.0, sws=0.0, day="ny"),
    "NAS100": dict(src="duka", sym="usatechidxusd", spread=2.0, spread_rel=0.0, pip=None, swl=0.0, sws=0.0, day="ny"),
    "BTC": dict(src="binance", sym="BTCUSDT", spread=0.0, spread_rel=0.0003, pip=None, swl=0.154, sws=0.066, day="utc"),
}


# ---------------------------------------------------------------- Daten
def load_dukascopy(sym):
    out = os.path.join("data", sym)
    os.makedirs(out, exist_ok=True)
    if not glob.glob(os.path.join(out, "*.csv")):
        cmd = ["npx", "-y", "dukascopy-node", "-i", sym, "-from", START, "-to", END,
               "-t", "m15", "-f", "csv", "-dir", out, "-r", "5"]
        print(" ".join(cmd), flush=True)
        subprocess.run(cmd, check=True, timeout=3000)
    files = glob.glob(os.path.join(out, "*.csv"))
    if not files:
        raise RuntimeError("keine Datei von Dukascopy")
    df = pd.read_csv(files[0])
    df.columns = [c.strip().lower() for c in df.columns]
    ts = pd.to_numeric(df["timestamp"], errors="coerce")
    df = df.assign(ts=pd.to_datetime(ts, unit="ms", utc=True))
    return clean(df)


def load_binance(sym):
    parts = []
    for p in pd.period_range(START[:7], END[:7], freq="M"):
        url = f"https://data.binance.vision/data/spot/monthly/klines/{sym}/15m/{sym}-15m-{p.year}-{p.month:02d}.zip"
        for _ in range(3):
            try:
                raw = urllib.request.urlopen(url, timeout=60).read()
                break
            except Exception as e:  # noqa
                err = e
        else:
            print("fehlt:", url, err, flush=True)
            continue
        z = zipfile.ZipFile(io.BytesIO(raw))
        parts.append(parse_binance_csv(z.read(z.namelist()[0])))
    if not parts:
        raise RuntimeError("keine Binance-Daten")
    return clean(pd.concat(parts))


def parse_binance_csv(raw):
    d = pd.read_csv(io.BytesIO(raw), header=None)
    d = d.iloc[:, :5].apply(pd.to_numeric, errors="coerce").dropna()
    d.columns = ["ts", "open", "high", "low", "close"]
    t = d["ts"].astype("int64")
    t = np.where(t > 1e14, t // 1000, t)  # ab 2025 Mikrosekunden
    d["ts"] = pd.to_datetime(t, unit="ms", utc=True)
    return d


def clean(df):
    df = df[["ts", "open", "high", "low", "close"]].dropna()
    df = df[(df["high"] > df["low"]) | (df["open"] != df["close"]) | (df["high"] != df["open"])]  # flache Kerzen raus
    df = df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    return df


# ---------------------------------------------------------------- Hilfen
def pivots(h, l, n):
    """Wie ta.pivothigh/low(n, n): Wert erscheint an der Bestaetigungskerze i (Pivot bei i-n)."""
    N = len(h)
    ph = np.full(N, np.nan)
    pl = np.full(N, np.nan)
    for i in range(2 * n, N):
        c = i - n
        wh = h[c - n:i + 1]
        if h[c] == wh.max() and (h[c - n:c] < h[c]).all():
            ph[i] = h[c]
        wl = l[c - n:i + 1]
        if l[c] == wl.min() and (l[c - n:c] > l[c]).all():
            pl[i] = l[c]
    return ph, pl


def valuewhen(cond, val, k):
    """ta.valuewhen(cond, val, k) fuer k = 0 oder 1."""
    out = np.full(len(cond), np.nan)
    last = [np.nan, np.nan]
    for i in range(len(cond)):
        if cond[i]:
            last = [val[i], last[0]]
        out[i] = last[k]
    return out


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values


def shift1(a):
    b = np.empty_like(a, dtype=float)
    b[0] = np.nan
    b[1:] = a[:-1]
    return b


# ---------------------------------------------------------------- Kernlogik
def prepare(df, day_mode):
    ts = df["ts"]
    if day_mode == "ny":
        st = ts.dt.tz_convert("America/New_York").dt.tz_localize(None) + pd.Timedelta(hours=7)
    else:
        st = ts.dt.tz_localize(None)
    day = st.dt.floor("D")
    h4 = st.dt.floor("4h")
    o = df["open"].values.astype(float)
    h = df["high"].values.astype(float)
    l = df["low"].values.astype(float)
    c = df["close"].values.astype(float)

    # ---- Daily
    dk, dpos = np.unique(day.values, return_inverse=True)
    D = pd.DataFrame({"g": dpos, "o": o, "h": h, "l": l, "c": c}).groupby("g").agg(
        o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"))
    dh, dl, dc = D["h"].values, D["l"].values, D["c"].values
    dph, dpl = pivots(dh, dl, SW_D)
    f = {
        "dC": dc, "dE": ema(dc, EMA_LEN),
        "dH0": valuewhen(~np.isnan(dph), dph, 0), "dH1": valuewhen(~np.isnan(dph), dph, 1),
        "dL0": valuewhen(~np.isnan(dpl), dpl, 0), "dL1": valuewhen(~np.isnan(dpl), dpl, 1),
        "dADR": pd.Series(dh - dl).rolling(ADR_LEN).mean().values, "dPDH": dh, "dPDL": dl,
    }
    daily = {k: shift1(v)[dpos] for k, v in f.items()}  # Werte des letzten abgeschlossenen Tages

    # ---- 4H
    hk, hpos = np.unique(h4.values, return_inverse=True)
    H = pd.DataFrame({"g": hpos, "o": o, "h": h, "l": l, "c": c}).groupby("g").agg(
        o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"))
    ho, hh, hl, hc = H["o"].values, H["h"].values, H["l"].values, H["c"].values
    ph4, pl4 = pivots(hh, hl, SW_4H)
    sh4 = valuewhen(~np.isnan(ph4), ph4, 0)
    sl4 = valuewhen(~np.isnan(pl4), pl4, 0)
    c1, sh1, sl1 = shift1(hc), shift1(sh4), shift1(sl4)
    with np.errstate(invalid="ignore"):
        up4 = (hc > sh4) & (c1 <= sh1)
        dn4 = (hc < sl4) & (c1 >= sl1)
    dnHi = valuewhen(hc < ho, hh, 0)
    dnLo = valuewhen(hc < ho, hl, 0)
    upHi = valuewhen(hc > ho, hh, 0)
    upLo = valuewhen(hc > ho, hl, 0)
    idx = np.arange(len(hc), dtype=float)
    g = {
        "oLT": valuewhen(up4, shift1(dnHi), 0), "oLB": valuewhen(up4, shift1(dnLo), 0), "oLTm": valuewhen(up4, idx, 0),
        "oST": valuewhen(dn4, shift1(upHi), 0), "oSB": valuewhen(dn4, shift1(upLo), 0), "oSTm": valuewhen(dn4, idx, 0),
    }
    four = {k: shift1(v)[hpos] for k, v in g.items()}  # letzte abgeschlossene 4H-Kerze

    # ---- ADR heute (laufendes Hoch/Tief des Tages)
    s = pd.DataFrame({"g": dpos, "h": h, "l": l})
    tHi = s.groupby("g")["h"].cummax().values
    tLo = s.groupby("g")["l"].cummin().values
    return dict(o=o, h=h, l=l, c=c, ts=ts.values, dpos=dpos, tHi=tHi, tLo=tLo, **daily, **four)


def run(P, m, day_end_exit=False):
    o, h, l, c = P["o"], P["h"], P["l"], P["c"]
    N = len(c)
    ph15, pl15 = pivots(h, l, SW_15)
    dC, dE = P["dC"], P["dE"]
    trades = []
    lastSH = lastSL = np.nan
    zLT = zLB = zST = zSB = np.nan
    zLok = zSok = armL = armS = False
    armBarL = armBarS = 0
    extL = extS = chL = chS = np.nan
    prevLTm = prevSTm = np.nan
    pos = None  # aktiver Trade
    dpos = P["dpos"]
    for i in range(N):
        # Bias
        if np.isnan(dC[i]) or np.isnan(dE[i]):
            emaB = 0
        else:
            emaB = 1 if dC[i] > dE[i] else -1 if dC[i] < dE[i] else 0
        H0, H1, L0, L1 = P["dH0"][i], P["dH1"][i], P["dL0"][i], P["dL1"][i]
        swB = 1 if (H0 > H1 and L0 > L1) else -1 if (H0 < H1 and L0 < L1) else 0
        bias = emaB if (emaB != 0 and emaB == swB) else 0
        adr = P["dADR"][i]
        adrPct = (P["tHi"][i] - P["tLo"][i]) / adr * 100 if adr > 0 else np.nan
        adrOk = (not np.isnan(adrPct)) and adrPct < ADR_MAX
        if m["pip"]:
            buf, minStop = 1.0 * m["pip"], 10.0 * m["pip"]
        else:
            buf, minStop = adr / 70.0, adr / 7.0

        # 15m-Swings
        if not np.isnan(ph15[i]):
            lastSH = ph15[i]
        if not np.isnan(pl15[i]):
            lastSL = pl15[i]

        # ---- Long-Zone
        oLTm = P["oLTm"][i]
        newL = (not np.isnan(oLTm)) and np.nan_to_num(oLTm) != np.nan_to_num(prevLTm)
        prevLTm = oLTm
        if newL:
            zLT, zLB, zLok, armL = P["oLT"][i], P["oLB"][i], True, False
        tapL = zLok and not armL and bias == 1 and l[i] <= zLT and c[i] >= zLB
        if tapL:
            armBarL = i
        extL = l[i] if tapL else (min(extL, l[i]) if armL else extL)
        if tapL:
            chL = lastSH if lastSH > c[i] else h[i]
        elif armL and not np.isnan(ph15[i]):
            chL = ph15[i]
        deadL = armL and (c[i] < zLB or i - armBarL > EXP_BARS)
        rawL = armL and not deadL and c[i] > chL
        invL = zLok and not armL and c[i] < zLB
        if deadL or rawL or invL:
            zLok = False
        armL = True if tapL else (False if (deadL or rawL) else armL)

        # ---- Short-Zone
        oSTm = P["oSTm"][i]
        newS = (not np.isnan(oSTm)) and np.nan_to_num(oSTm) != np.nan_to_num(prevSTm)
        prevSTm = oSTm
        if newS:
            zST, zSB, zSok, armS = P["oST"][i], P["oSB"][i], True, False
        tapS = zSok and not armS and bias == -1 and h[i] >= zSB and c[i] <= zST
        if tapS:
            armBarS = i
        extS = h[i] if tapS else (max(extS, h[i]) if armS else extS)
        if tapS:
            chS = lastSL if lastSL < c[i] else l[i]
        elif armS and not np.isnan(pl15[i]):
            chS = pl15[i]
        deadS = armS and (c[i] > zST or i - armBarS > EXP_BARS)
        rawS = armS and not deadS and c[i] < chS
        invS = zSok and not armS and c[i] > zST
        if deadS or rawS or invS:
            zSok = False
        armS = True if tapS else (False if (deadS or rawS) else armS)

        # ---- laufenden Trade pruefen (Kerze i nach dem Einstieg)
        if pos is not None:
            d = pos["dir"]
            hitSL = l[i] <= pos["sl"] if d == 1 else h[i] >= pos["sl"]
            hitTP = h[i] >= pos["tp"] if d == 1 else l[i] <= pos["tp"]
            if dpos[i] != pos["day"]:
                pos["nights"] += dpos[i] - pos["day"]
                pos["day"] = dpos[i]
            ex = None
            if hitSL:
                ex = pos["sl"]
            elif hitTP:
                ex = pos["tp"]
            elif day_end_exit and (i + 1 == N or dpos[i + 1] != dpos[i]):
                ex = c[i]
            if ex is not None:
                trades.append(close_trade(pos, ex, m))
                pos = None
            continue  # neue Signale waehrend eines Trades ignorieren

        # ---- Signale
        if rawL and bias == 1 and adrOk:
            sl0 = extL - buf
            sl = c[i] - minStop if c[i] - sl0 < minStop else sl0
            rk = c[i] - sl
            tp = zSB if (zSok and zSB > c[i]) else P["dPDH"][i] if P["dPDH"][i] > c[i] else c[i] + 2 * rk
            if rk > 0 and (MIN_CRV == 0 or (tp - c[i]) / rk >= MIN_CRV):
                pos = dict(dir=1, e=c[i], sl=sl, tp=tp, i=i, ts=P["ts"][i], day=dpos[i], nights=0)
        elif rawS and bias == -1 and adrOk:
            sl0 = extS + buf
            sl = c[i] + minStop if sl0 - c[i] < minStop else sl0
            rk = sl - c[i]
            tp = zLT if (zLok and zLT < c[i]) else P["dPDL"][i] if P["dPDL"][i] < c[i] else c[i] - 2 * rk
            if rk > 0 and (MIN_CRV == 0 or (c[i] - tp) / rk >= MIN_CRV):
                pos = dict(dir=-1, e=c[i], sl=sl, tp=tp, i=i, ts=P["ts"][i], day=dpos[i], nights=0)
    if pos is not None:
        trades.append(close_trade(pos, c[-1], m))
    return pd.DataFrame(trades)


def close_trade(pos, ex, m):
    d, e = pos["dir"], pos["e"]
    risk = abs(e - pos["sl"])
    cost = m["spread"] + m["spread_rel"] * e
    swap = (m["swl"] if d == 1 else m["sws"]) / 365.0 * e * pos["nights"]
    r = (d * (ex - e) - cost - swap) / risk
    return dict(ts=pos["ts"], dir=d, R=r, risk_rel=risk / e, tp_rel=abs(pos["tp"] - e) / e, nights=pos["nights"])


# ---------------------------------------------------------------- Zufallsvergleich
def random_baseline(P, m, T, rng, n=N_RANDOM):
    """Gleiche Richtungen, Stop- und Zielabstaende, aber zufaellige Einstiegskerzen."""
    h, l, c, dpos = P["h"], P["l"], P["c"], P["dpos"]
    N = len(c)
    totals = np.zeros(n)
    dirs, rr, tt = T["dir"].values, T["risk_rel"].values, T["tp_rel"].values
    cap = 96 * 30
    for k in range(n):
        tot = 0.0
        for d, r, t in zip(dirs, rr, tt):
            j = int(rng.integers(500, N - 2))
            e = c[j]
            sl = e * (1 - d * r)
            tp = e * (1 + d * t)
            end = min(N, j + 1 + cap)
            hs, ls = h[j + 1:end], l[j + 1:end]
            if d == 1:
                a = np.argmax(ls <= sl) if (ls <= sl).any() else 10 ** 9
                b = np.argmax(hs >= tp) if (hs >= tp).any() else 10 ** 9
            else:
                a = np.argmax(hs >= sl) if (hs >= sl).any() else 10 ** 9
                b = np.argmax(ls <= tp) if (ls <= tp).any() else 10 ** 9
            if a == 10 ** 9 and b == 10 ** 9:
                ex, x = c[end - 1], end - 1
            elif a <= b:
                ex, x = sl, j + 1 + a
            else:
                ex, x = tp, j + 1 + b
            nights = dpos[x] - dpos[j]
            cost = m["spread"] + m["spread_rel"] * e
            swap = (m["swl"] if d == 1 else m["sws"]) / 365.0 * e * nights
            tot += (d * (ex - e) - cost - swap) / (e * r)
        totals[k] = tot
    return totals


# ---------------------------------------------------------------- Auswertung
def stats(T):
    if T.empty:
        return dict(n=0, win=0, R=0.0, pf=0.0)
    w = T["R"][T["R"] > 0].sum()
    lo = -T["R"][T["R"] < 0].sum()
    return dict(n=len(T), win=(T["R"] > 0).mean() * 100, R=T["R"].sum(), pf=(w / lo if lo > 0 else float("inf")))


def evaluate(name, df, m, rng, n_random=N_RANDOM):
    P = prepare(df, m["day"])
    T = run(P, m)
    T2 = run(P, m, day_end_exit=True)
    s, s2 = stats(T), stats(T2)
    res = dict(markt=name, von=str(df["ts"].iloc[0])[:10], bis=str(df["ts"].iloc[-1])[:10], **s,
               R_flat=s2["R"], n_flat=s2["n"], pf_flat=s2["pf"])
    if not T.empty:
        T["jahr"] = pd.to_datetime(T["ts"]).dt.year
        res["jahre"] = {int(k): round(float(v), 1) for k, v in T.groupby("jahr")["R"].sum().items()}
        res["long_R"] = round(float(T.loc[T.dir == 1, "R"].sum()), 1)
        res["short_R"] = round(float(T.loc[T.dir == -1, "R"].sum()), 1)
        res["naechte"] = round(float(T["nights"].mean()), 1)
        rb = random_baseline(P, m, T, rng, n_random)
        res["zufall_mittel"] = round(float(rb.mean()), 1)
        res["zufall_besser_pct"] = round(float((rb >= s["R"]).mean() * 100), 0)
    return res


def fmt(r):
    if r["n"] == 0:
        return f"*{r['markt']}*: keine Trades"
    eur = r["R"] * RISK_EUR
    jahre = " · ".join(f"{k}: {v:+.0f}R" for k, v in r["jahre"].items())
    return (f"*{r['markt']}* ({r['von'][:4]}–{r['bis'][:4]})\n"
            f"Trades {r['n']} · Treffer {r['win']:.0f} % · PF {r['pf']:.2f}\n"
            f"Ergebnis {r['R']:+.1f} R = {eur:+,.0f} € (bei {RISK_EUR:.0f} € Risiko)\n"
            f"Long {r['long_R']:+.1f} R · Short {r['short_R']:+.1f} R · Ø {r['naechte']} Nächte\n"
            f"Jahre: {jahre}\n"
            f"Ohne Übernacht (flat am Tagesende): {r['R_flat']:+.1f} R, PF {r['pf_flat']:.2f}\n"
            f"Zufall: Ø {r['zufall_mittel']:+.1f} R · Zufall besser in {r['zufall_besser_pct']:.0f} %")


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("(kein Telegram)")
        return
    data = json.dumps({"chat_id": chat, "text": text, "parse_mode": "Markdown"}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:  # Markdown-Fehler -> ohne Formatierung
        print("Telegram Markdown-Fehler:", e)
        data = json.dumps({"chat_id": chat, "text": text.replace("*", "")}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()


def synthetic(n_days=400, seed=1, start=1.10, vol=0.0007):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2022-01-03", periods=n_days * 96, freq="15min", tz="UTC")
    ts = ts[ts.dayofweek < 5]
    r = rng.normal(0, vol, len(ts)) + 0.00002 * np.sin(np.arange(len(ts)) / 3000)
    c = start * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]]
    hi = np.maximum(o, c) * (1 + np.abs(rng.normal(0, vol / 2, len(ts))))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, vol / 2, len(ts))))
    return pd.DataFrame({"ts": ts, "open": o, "high": hi, "low": lo, "close": c})


def main():
    rng = np.random.default_rng(42)
    if len(sys.argv) > 1 and sys.argv[1] == "selbsttest":
        for name in ["EURUSD", "Gold", "BTC"]:
            df = clean(synthetic(seed=hash(name) % 100, start={"EURUSD": 1.1, "Gold": 2000, "BTC": 40000}[name]))
            r = evaluate(name, df, MARKETS[name], rng, n_random=50)
            print(fmt(r).replace("*", ""), "\n")
        return
    results, errors = [], []
    for name, m in MARKETS.items():
        try:
            print("==>", name, flush=True)
            df = load_dukascopy(m["sym"]) if m["src"] == "duka" else load_binance(m["sym"])
            print(name, len(df), "Kerzen", df["ts"].iloc[0], df["ts"].iloc[-1], flush=True)
            results.append(evaluate(name, df, m, rng))
        except Exception as e:  # ein Markt darf die anderen nicht stoppen
            errors.append(f"{name}: {e}")
            print("FEHLER", name, e, flush=True)
    text = "🔬 *SMC-Assistent Backtest (15m, 2020–2025)*\n\n" + "\n\n".join(fmt(r) for r in results)
    if errors:
        text += "\n\n⚠️ Fehler: " + "; ".join(errors)
    text += "\n\nZufall besser in X % = so oft waren zufällige Einstiege mit gleichem Stop/Ziel mindestens genauso gut. Unter 5 % wäre ein echter Hinweis."
    print(text)
    with open("smc_multimarkt_ergebnis.json", "w") as f:
        json.dump(results, f, indent=1, default=str)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(text.replace("*", "**") + "\n")
    telegram(text)


if __name__ == "__main__":
    main()
