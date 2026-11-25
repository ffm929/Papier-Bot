"""
Gold-Forschung (woechentlich, GitHub Actions)

1. Rechnet die Regeln des Gold-Bots (Gold_RVOL_Breakout v1.05 = Logik v1.03) auf allen
   Dukascopy-H1-Daten nach (daten/duka/xauusd_h1_*.csv, ab 2003).
2. Listet die Signale der letzten 7 Tage (zum Abgleich mit den echten Trades auf Telegram/MQL5).
3. Vergleicht die letzten 52 Wochen mit dem Langzeit-Schnitt.
4. Testet Filter-Ideen blind: Auswahl 2003-2019, Pruefung 2020-heute
   (12-Stunden-Abstand, Dollar-Bestaetigung ueber EURUSD, Silber-Bestaetigung ueber XAGUSD).
5. Schreibt forschung/bericht.md und schickt eine Kurzfassung per Telegram.

Umgebung: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID (optional, sonst nur Ausgabe).
Handelt nichts und veraendert den EA nicht.
"""
import glob, os, json, urllib.request
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd

DATEN = "daten/duka"
KOSTEN = 0.20  # $ je Trade


def lade(sym):
    fs = sorted(glob.glob(f"{DATEN}/{sym}_h1_*.csv"))
    if not fs:
        return None
    d = pd.concat(pd.read_csv(f) for f in fs).drop_duplicates("timestamp").sort_values("timestamp")
    d = d[d.volume > 0].reset_index(drop=True)
    d["t"] = pd.to_datetime(d.timestamp, unit="ms", utc=True)
    return d


def bot_trades(d):
    h, l, c, o, v = (d[k].values for k in ("high", "low", "close", "open", "volume"))
    pc = np.r_[c[0], c[:-1]]
    atr = pd.Series(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))).rolling(14).mean().values
    sma = pd.Series(c).rolling(200).mean().values
    hh = pd.Series(h).rolling(20).max().shift(1).values
    ll = pd.Series(l).rolling(20).min().shift(1).values
    med = d.groupby(d.t.dt.hour).volume.transform(lambda s: s.rolling(20).median().shift(1)).values
    bh = d.t.dt.tz_convert("Europe/Berlin").dt.hour.values
    wd = d.t.dt.dayofweek.values
    t = d.t.values
    n = len(d)
    out, i = [], 220
    while i < n - 1:
        sig = 0
        if v[i] > 1.5 * med[i] and atr[i] > 0 and wd[i] != 6 and bh[i] not in (23, 0):
            if c[i] > hh[i] and c[i] > sma[i]:
                sig = 1
            elif c[i] < ll[i] and c[i] < sma[i]:
                sig = -1
        if not sig:
            i += 1
            continue
        e, a = o[i + 1], atr[i]
        r1 = 1.5 * a
        sl, tp, pt = e - sig * r1, e + sig * 4 * a, e + sig * 1.5 * a
        t0, part, res, art = t[i + 1], False, None, ""
        for j in range(i + 1, n):
            if (t[j] - t0) / np.timedelta64(1, "h") >= 24:
                rest = (o[j] - e) * sig / r1
                res, art = ((0.5 + 0.5 * rest) if part else rest), "Zeitstopp"
                break
            stop = e if part else sl
            if (sig == 1 and l[j] <= stop) or (sig == -1 and h[j] >= stop):
                res, art = (0.5, "Teil + Einstieg") if part else (-1.0, "Stop")
                break
            if not part and ((sig == 1 and h[j] >= pt) or (sig == -1 and l[j] <= pt)):
                part = True
            if (sig == 1 and h[j] >= tp) or (sig == -1 and l[j] <= tp):
                res, art = (0.5 + 0.5 * 4 / 1.5, "Teil + Ziel") if part else (4 / 1.5, "Ziel")
                break
        offen = res is None
        if offen:
            j, art, res = n - 1, "offen", 0.0
        out.append(dict(i=i, t=d.t.iloc[i], dir=sig, R=res - (0 if offen else KOSTEN / r1),
                        art=art, einstieg=e, atr=a, offen=offen))
        if offen:
            break
        i = j + 1
    T = pd.DataFrame(out)
    T["jahr"] = T.t.dt.year
    T["abstand"] = np.r_[9999, np.diff(T.i.values)]
    return T


def stunden_bestaetigung(gold, T, other, gleichlaufend):
    """Bewegt sich der andere Markt in der Signalstunde passend? (EURUSD steigt = Dollar faellt)"""
    if other is None:
        return None
    o = other.set_index("t")
    ret = (o.close - o.open)
    m = []
    for _, r in T.iterrows():
        x = ret.get(r.t, np.nan)
        if np.isnan(x):
            m.append(np.nan)
        else:
            m.append(float(np.sign(x) == r.dir) if gleichlaufend else float(np.sign(x) == r.dir))
    return np.array(m)


def silber_ausbruch(T, s):
    if s is None:
        return None
    hh = s.high.rolling(20).max().shift(1)
    ll = s.low.rolling(20).min().shift(1)
    up = (s.close > hh).values
    dn = (s.close < ll).values
    idx = {t: k for k, t in enumerate(s.t)}
    m = []
    for _, r in T.iterrows():
        k = idx.get(r.t)
        m.append(np.nan if k is None else float(up[k] if r.dir == 1 else dn[k]))
    return np.array(m)


def vergleich(T, maske, name):
    rows = []
    ok = ~np.isnan(maske)
    for lab, sel in (("2003-19", T.jahr <= 2019), ("2020-heute", T.jahr >= 2020)):
        s = sel.values & ok & ~T.offen.values
        R = T.R.values
        mit, ohne = R[s & (maske == 1)], R[s & (maske == 0)]
        if len(mit) < 10 or len(ohne) < 10:
            rows.append(f"{lab}: zu wenig Daten")
            continue
        tt = (mit.mean() - ohne.mean()) / np.sqrt(mit.var() / len(mit) + ohne.var() / len(ohne))
        rows.append(f"{lab}: mit {len(mit)} Tr. Ø {mit.mean():+.3f} R | ohne {len(ohne)} Tr. Ø {ohne.mean():+.3f} R | t {tt:+.2f}")
    return f"**{name}**\n- " + "\n- ".join(rows)


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("(kein Telegram)")
        return
    body = {"chat_id": chat, "text": text[:4000]}
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30)


def main():
    g = lade("xauusd")
    T = bot_trades(g)
    fertig = T[~T.offen]
    jetzt = datetime.now(timezone.utc)
    woche = T[T.t >= jetzt - timedelta(days=7)]
    jahr = fertig[fertig.t >= jetzt - timedelta(days=364)]

    def kurz(s):
        return f"{len(s)} Trades, Treffer {(s.R > 0).mean() * 100:.0f} %, Ø {s.R.mean():+.3f} R, Summe {s.R.sum():+.1f} R"

    zeilen = [f"# Gold-Forschung {jetzt:%d.%m.%Y}", "",
              f"Daten bis {g.t.iloc[-1]:%d.%m.%Y %H:%M} UTC.", "",
              "## Bot-Regeln nachgerechnet (Backtest, Kosten 0,20 $)",
              f"- Gesamt seit {fertig.jahr.min()}: {kurz(fertig)}",
              f"- Letzte 52 Wochen: {kurz(jahr)}" if len(jahr) else "- Letzte 52 Wochen: keine Trades", "",
              "## Signale der letzten 7 Tage (Abgleich mit echten Trades)"]
    if len(woche):
        for _, r in woche.iterrows():
            zeilen.append(f"- {r.t.tz_convert('Europe/Berlin'):%a %d.%m. %H:%M} {'LONG' if r.dir == 1 else 'SHORT'} "
                          f"@ {r.einstieg:.2f} → {r.art} {'' if r.offen else f'{r.R:+.2f} R'}"
                          f"{'  (⚠ < 12 h nach letztem Signal)' if r.abstand < 12 else ''}")
    else:
        zeilen.append("- keine")
    zeilen += ["", "## Filter-Ideen (Auswahl 2003-19, Prüfung 2020-heute)"]
    zeilen.append(vergleich(T, (T.abstand.values < 12).astype(float), "Signal < 12 h nach dem letzten"))
    eur = lade("eurusd")
    m = stunden_bestaetigung(g, T, eur, True)
    zeilen.append(vergleich(T, m, "Dollar fällt in der Signalstunde (EURUSD in Trade-Richtung)") if m is not None
                  else "**Dollar-Bestätigung:** EURUSD-Daten fehlen noch")
    xag = lade("xagusd")
    m = stunden_bestaetigung(g, T, xag, True)
    zeilen.append(vergleich(T, m, "Silber läuft in der Signalstunde mit") if m is not None
                  else "**Silber-Bestätigung:** XAGUSD-Daten fehlen noch")
    m = silber_ausbruch(T, xag)
    if m is not None:
        zeilen.append(vergleich(T, m, "Silber bricht in derselben Stunde aus (20-Kerzen-Spanne)"))
    zeilen += ["", "Hinweis: t über ~2 in BEIDEN Zeiträumen und gleiche Richtung = Kandidat; sonst Zufall."]
    bericht = "\n".join(zeilen)
    os.makedirs("forschung", exist_ok=True)
    open("forschung/bericht.md", "w").write(bericht + "\n")
    T.to_csv("forschung/bot_trades_backtest.csv", index=False)
    print(bericht)
    telegram(bericht.replace("**", "").replace("## ", "▶ ").replace("# ", "📊 "))


if __name__ == "__main__":
    main()
