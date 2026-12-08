"""
Schatten-Test (kein Echtgeld): Carry + Positionierung der Kleinanleger + Stop-Zonen
-> Journal schatten_cs_signale.csv, Auswertung schatten_cs_auswertung.csv, Telegram

Idee (01.12.2026): Zinsen geben die Richtung, die Masse der Kleinanleger (Myfxbook) zeigt, wer falsch liegt,
die Stop-Zonen der Masse sind das Kursziel.
Taeglich nach Forex-Tagesschluss fuer 18 Paare:
  Carry:   Leitzins Basis - Quote (BIS, Cache leitzinsen_cache.csv). |Abstand| >= 2,5 % -> Richtung der Hochzinswaehrung.
  Masse:   Myfxbook Community Outlook (% long / % short).
  Kategorie je Carry-Paar:
     STARK        = Masse mind. 70 % GEGEN die Carry-Richtung (deren Stops liegen in Carry-Richtung)
     UEBERFUELLT  = Masse mind. 90 % IN Carry-Richtung
     NORMAL       = alles dazwischen
  Zinsentscheide (seit 08.12.2026, Wunsch Noman: Zinsaenderungen rechtzeitig einbeziehen):
           Forex-Factory-Kalender (diese + naechste Woche, wie news_update.py). BIS meldet neue Leitzinsen erst
           ~1 Woche spaeter, deshalb:
           - Entscheid schon vorbei, BIS noch alt: vorlaeufig Zins + (Prognose - vorher) (Markt liegt meist richtig)
           - Entscheid in den naechsten 7 Tagen mit Prognose: Carry muss auch NACH der erwarteten Aenderung >= 2,5 %
             sein und dieselbe Richtung haben; gerechnet wird mit dem kleineren Zinsvorteil
           - Entscheid in den naechsten 24 h ohne Prognose: Signal fuer das Paar zurueckhalten
           Telegram nennt anstehende Entscheide beim Paar, z. B. "KAUFEN USDCHF (SNB Do)".
  Ziel-Zone = naechster typischer Stop-Bereich in Carry-Richtung (Vortag, Vorwoche, 20-Tage-Extrem, runder Kurs),
              seit 08.12.2026 mindestens 1 x ATR entfernt (vorher oft nur wenige Pips -> "Ziel vor Stop" sagte nichts);
              liegt keiner so weit weg: Kurs +- 1 ATR. Spalte ziel1atr, alte Signale nachberechnet.
  Stop      = 3 x ATR(14) Tageschart
Bewertet wird spaeter je Kategorie: Ergebnis nach 5 / 10 / 20 Handelstagen in ATR-Einheiten und
ob die Ziel-Zone vor dem Stop erreicht wurde. Kernfrage: Ist STARK besser als NORMAL und UEBERFUELLT?
"""
import html as htmllib
import io
import os
import re
import zipfile

import numpy as np
import pandas as pd

PAARE = ["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDJPY", "USDCAD", "USDCHF", "EURGBP", "EURJPY",
         "GBPJPY", "AUDJPY", "NZDJPY", "CADJPY", "CHFJPY", "EURCHF", "EURAUD", "GBPCHF", "AUDNZD"]
MIN_DIFF, STARK_PCT, VOLL_PCT, STOP_ATR = 2.5, 70, 90, 3.0
JOURNAL, AUSW, ZINS_CACHE = "schatten_cs_signale.csv", "schatten_cs_auswertung.csv", "leitzinsen_cache.csv"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
BIS_LAND = {"EUR": "XM", "GBP": "GB", "CHF": "CH", "AUD": "AU", "NZD": "NZ", "CAD": "CA", "USD": "US", "JPY": "JP"}
BIS_URLS = ["https://stats.bis.org/api/v1/data/WS_CBPOL/D." + "+".join(BIS_LAND.values())
            + "/all?startPeriod=2024-01-01&format=csv",
            "https://data.bis.org/static/bulk/WS_CBPOL_csv_flat.zip"]
WARN = []


def pip(p):
    return 0.01 if p.endswith("JPY") else 0.0001


# ---------------------------------------------------------------- Leitzinsen (BIS + Cache)
def parse_bis(df):
    def spalte(prefix):
        for c in df.columns:
            if str(c).split(":")[0].strip().upper() == prefix:
                return c
        raise KeyError(prefix)
    code = lambda s: s.astype(str).str.split(":").str[0].str.strip()
    x = pd.DataFrame({"freq": code(df[spalte("FREQ")]), "land": code(df[spalte("REF_AREA")]),
                      "datum": pd.to_datetime(df[spalte("TIME_PERIOD")], errors="coerce"),
                      "zins": pd.to_numeric(df[spalte("OBS_VALUE")], errors="coerce")})
    x = x[(x.freq == "D") & x.land.isin(BIS_LAND.values())].dropna()
    return x[["land", "datum", "zins"]]


def leitzinsen():
    import requests
    neu = None
    for url in BIS_URLS:
        try:
            r = requests.get(url, timeout=180, headers=UA)
            r.raise_for_status()
            if url.endswith(".zip"):
                z = zipfile.ZipFile(io.BytesIO(r.content))
                roh = pd.read_csv(z.open([n for n in z.namelist() if n.lower().endswith(".csv")][0]), dtype=str, low_memory=False)
            else:
                roh = pd.read_csv(io.StringIO(r.text), dtype=str)
            neu = parse_bis(roh)
            neu = neu[neu.datum >= "2024-01-01"]
            if len(neu):
                break
        except Exception as e:
            WARN.append(f"BIS {url.split('/')[2]}: {type(e).__name__}")
    try:
        cache = pd.read_csv(ZINS_CACHE, parse_dates=["datum"])
    except FileNotFoundError:
        cache = pd.DataFrame(columns=["land", "datum", "zins"])
    alle = pd.concat([cache] + ([neu] if neu is not None and len(neu) else []))
    alle["datum"] = pd.to_datetime(alle["datum"])
    alle = alle.dropna().drop_duplicates(["land", "datum"], keep="last").sort_values(["land", "datum"])
    alle.to_csv(ZINS_CACHE, index=False)
    if neu is None or not len(neu):
        WARN.append("⚠️ BIS nicht erreichbar – nutze gespeicherte Leitzinsen")
    ZINS_STAND.update({land: g["datum"].iloc[-1] for land, g in alle.groupby("land")})
    return {land: float(g["zins"].iloc[-1]) for land, g in alle.groupby("land")}


# ---------------------------------------------------------------- Zinsentscheide (Forex Factory)
ZINS_STAND = {}                 # land -> Datum des letzten BIS-Werts
ZB_TITEL = {"USD": "federal funds rate", "EUR": "main refinancing rate", "GBP": "official bank rate",
            "CHF": "snb policy rate", "JPY": "boj policy rate", "AUD": "cash rate", "NZD": "official cash rate",
            "CAD": "overnight rate"}
ZB_NAME = {"USD": "Fed", "EUR": "EZB", "GBP": "BoE", "CHF": "SNB", "JPY": "BoJ", "AUD": "RBA", "NZD": "RBNZ", "CAD": "BoC"}
WTAG = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def prozent(x):
    try:
        return float(str(x).replace("%", "").strip())
    except ValueError:
        return None


def zins_termine():
    """Zinsentscheide der 8 Waehrungen aus dem Forex-Factory-Kalender: Liste dict(cur, t (UTC), prognose, vorher)."""
    import json
    import urllib.request
    out = []
    for url in ("https://nfs.faireconomy.media/ff_calendar_thisweek.json",
                "https://nfs.faireconomy.media/ff_calendar_nextweek.json"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Papier-Bot)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                ev = json.loads(r.read().decode("utf-8"))
        except Exception as e:
            print(f"Kalender nicht erreichbar: {url} ({e})")
            continue
        for e in ev:
            cur = e.get("country")
            titel = str(e.get("title", "")).strip().lower()
            if cur in ZB_TITEL and ("rate" in titel or "policy" in titel or "statement" in titel):
                print("Kalender:", cur, e.get("title"), e.get("date"), e.get("forecast"), e.get("previous"))
            if ZB_TITEL.get(cur) != titel:
                continue
            try:
                t = pd.Timestamp(e.get("date")).tz_convert("UTC")
            except Exception:
                continue
            out.append({"cur": cur, "t": t, "prognose": prozent(e.get("forecast")), "vorher": prozent(e.get("previous"))})
    return out


def zinsen_mit_terminen(zins, termine, jetzt):
    """-> (zins_jetzt, zins_erwartet, hinweis je Waehrung, unklar je Waehrung)"""
    z_jetzt, z_erw = dict(zins), dict(zins)
    hinweis, unklar = {}, set()
    for tm in sorted(termine, key=lambda x: x["t"]):
        land = BIS_LAND.get(tm["cur"])
        if land is None or land not in zins:
            continue
        aend = (tm["prognose"] - tm["vorher"]) if tm["prognose"] is not None and tm["vorher"] is not None else None
        if tm["t"] <= jetzt:
            stand = ZINS_STAND.get(land)
            if aend and (stand is None or pd.Timestamp(stand) < tm["t"].tz_localize(None).normalize()):
                z_jetzt[land] = z_erw[land] = zins[land] + aend          # vorlaeufig, bis BIS nachzieht
                print(f"Zins {tm['cur']} vorlaeufig {z_jetzt[land]:.3f} (Entscheid {tm['t']:%d.%m.}, Prognose)")
            continue
        if tm["t"] - jetzt <= pd.Timedelta(days=7):
            lt = tm["t"].tz_convert("Europe/Berlin")
            hinweis[tm["cur"]] = f"{ZB_NAME[tm['cur']]} {WTAG[lt.dayofweek]}"
            if aend is not None:
                z_erw[land] = z_jetzt[land] + aend
            elif tm["t"] - jetzt <= pd.Timedelta(hours=24):
                unklar.add(tm["cur"])
    return z_jetzt, z_erw, hinweis, unklar


# ---------------------------------------------------------------- Myfxbook-Positionierung
def sentiment_api():
    """Offizielle Myfxbook-API mit eigenem (kostenlosem) Konto: Secrets MYFXBOOK_EMAIL / MYFXBOOK_PASSWORD."""
    import requests
    from urllib.parse import unquote
    em, pw = os.environ.get("MYFXBOOK_EMAIL"), os.environ.get("MYFXBOOK_PASSWORD")
    if not em or not pw:
        print("Myfxbook-API übersprungen: " + ("MYFXBOOK_EMAIL" if not em else "MYFXBOOK_PASSWORD") + " fehlt oder ist leer")
        return None
    base = "https://www.myfxbook.com/api/"
    lg = requests.get(base + "login.json", params={"email": em, "password": pw}, headers=UA, timeout=60).json()
    if lg.get("error"):
        raise RuntimeError("Myfxbook-Login: " + str(lg.get("message"))[:60])
    sess = unquote(lg["session"])
    try:
        d = requests.get(base + "get-community-outlook.json", params={"session": sess}, headers=UA, timeout=60).json()
        if d.get("error"):
            raise RuntimeError("Myfxbook-API: " + str(d.get("message"))[:60])
        out = {}
        for s in d.get("symbols", []):
            n = str(s.get("name", "")).upper()
            if n in PAARE:
                out[n] = (int(round(float(s["longPercentage"]))), int(round(float(s["shortPercentage"]))))
        return out
    finally:
        try:
            requests.get(base + "logout.json", params={"session": sess}, headers=UA, timeout=30)
        except Exception:
            pass


def sentiment():
    api = sentiment_api()
    if api:
        return api
    import requests
    r = requests.get("https://www.myfxbook.com/community/outlook", headers=UA, timeout=60)
    r.raise_for_status()
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", r.text)
    t = htmllib.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"\s+", " ", t)
    out = {}
    for p in PAARE:
        for m in re.finditer(r"\b" + p + r"\b", t):
            win = t[m.end(): m.end() + 700]
            s = re.search(r"Short\s*:?\s*(\d{1,3})\s*%", win)
            l = re.search(r"Long\s*:?\s*(\d{1,3})\s*%", win)
            if s and l and 95 <= int(s.group(1)) + int(l.group(1)) <= 105:
                out[p] = (int(l.group(1)), int(s.group(1)))
                break
            pc = re.findall(r"(\d{1,3})\s*%", win)
            if len(pc) >= 2 and 95 <= int(pc[0]) + int(pc[1]) <= 105:
                out[p] = (int(pc[1]), int(pc[0]))          # Reihenfolge in der Tabelle: Short, Long
                break
    if len(out) < 10:
        print("Myfxbook-Ausschnitt zur Fehlersuche:", t[:1500])
        WARN.append(f"⚠️ Myfxbook: nur {len(out)} Paare gelesen")
    return out


# ---------------------------------------------------------------- Kurse (Yahoo, Tageskerzen)
def kurse(period="2y"):
    import yfinance as yf
    out = {}
    for p in PAARE:
        try:
            df = yf.download(f"{p}=X", period=period, interval="1d", progress=False, auto_adjust=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c"})[["o", "h", "l", "c"]].dropna()
            df.index = pd.to_datetime(df.index).tz_localize(None)
            out[p] = df[df.index.dayofweek < 5]
        except Exception as e:
            WARN.append(f"Kurse {p}: {type(e).__name__}")
    return out


def atr(df, n=14):
    pc = df.c.shift()
    tr = np.maximum(df.h - df.l, np.maximum((df.h - pc).abs(), (df.l - pc).abs()))
    return tr.rolling(n).mean()


def ziel_zone(df, richtung, min_atr=0.0):
    """Naechste Stop-Zone der Masse in Carry-Richtung, mindestens min_atr x ATR(14) vom Kurs entfernt."""
    c = df.c.iloc[-1]
    a = float(atr(df).iloc[-1]) if min_atr else 0.0
    w = df.resample("W-FRI").agg({"h": "max", "l": "min"})
    step = 1.0 if c > 50 else 0.01
    if richtung == 1:
        kand = [df.h.iloc[-2], w.h.iloc[-2], df.h.iloc[-21:-1].max(), (np.floor(c / step) + 1) * step,
                (np.floor((c + min_atr * a) / step) + 1) * step if min_atr else np.nan]
        kand = [x for x in kand if pd.notna(x) and x >= c + min_atr * a and x > c]
        return min(kand) if kand else (c + min_atr * a if min_atr else np.nan)
    kand = [df.l.iloc[-2], w.l.iloc[-2], df.l.iloc[-21:-1].min(), np.floor(c / step) * step,
            np.floor((c - min_atr * a) / step) * step if min_atr else np.nan]
    kand = [x for x in kand if pd.notna(x) and x <= c - min_atr * a and x < c]
    return max(kand) if kand else (c - min_atr * a if min_atr else np.nan)


# ---------------------------------------------------------------- Auswertung vergangener Signale
def auswerten(j, px):
    rows = []
    for _, s in j.iterrows():
        df = px.get(s.paar)
        if df is None:
            continue
        nach = df[df.index > pd.Timestamp(s.datum)]
        d, a, k = int(s.richtung), float(s.atr), float(s.kurs)
        res = {"datum": s.datum, "paar": s.paar, "kategorie": s.kategorie, "tage": len(nach)}
        for n in (5, 10, 20):
            res[f"R{n}"] = d * (nach.c.iloc[n - 1] - k) / a if len(nach) >= n else np.nan
        ergebnis = "offen"
        stop = k - d * STOP_ATR * a
        for _, b in nach.iloc[:20].iterrows():
            hit_stop = b.l <= stop if d == 1 else b.h >= stop
            z = s.get("ziel1atr", np.nan)
            hit_ziel = pd.notna(z) and (b.h >= z if d == 1 else b.l <= z)
            if hit_stop:
                ergebnis = "Stop"; break
            if hit_ziel:
                ergebnis = "Ziel"; break
        if ergebnis == "offen" and len(nach) >= 20:
            ergebnis = "weder"
        res["ergebnis"] = ergebnis
        rows.append(res)
    return pd.DataFrame(rows)


def zusammenfassung(a):
    if a.empty:
        return "noch keine Daten"
    z = []
    for kat in ["STARK", "NORMAL", "UEBERFUELLT"]:
        g = a[a.kategorie == kat]
        if g.empty:
            continue
        fertig = g[g.ergebnis.isin(["Ziel", "Stop", "weder"])]
        quote = f"{(fertig.ergebnis == 'Ziel').mean() * 100:.0f} %" if len(fertig) else "–"
        r = lambda col: f"{g[col].mean():+.2f}" if g[col].notna().any() else "–"
        z.append(f"{kat}: {len(g)} Signal-Tage | Ø R5 {r('R5')} R10 {r('R10')} R20 {r('R20')} | Ziel vor Stop {quote} ({len(fertig)} fertig)")
    return "\n".join(z)


def main():
    from eurgbp_signal import sende
    heute = pd.Timestamp.now(tz="UTC").tz_convert("America/New_York")
    tag = (heute - pd.Timedelta(hours=17)).normalize().tz_localize(None)   # Forex-Handelstag, der gerade geschlossen hat
    zins = leitzinsen()
    try:
        termine = zins_termine()
    except Exception as e:
        termine = []
        print("Zinstermine nicht verfuegbar:", e)
    z_jetzt, z_erw, hinweis, unklar = zinsen_mit_terminen(zins, termine, pd.Timestamp.now(tz="UTC"))
    try:
        sent = sentiment()
    except Exception as e:
        sent = {}
        WARN.append(f"⚠️ Myfxbook nicht erreichbar: {type(e).__name__} {str(e)[:60]}")
    px = kurse()

    try:
        j = pd.read_csv(JOURNAL)
    except FileNotFoundError:
        j = pd.DataFrame()
    neu = []
    for p in PAARE:
        df = px.get(p)
        if df is None or len(df) < 30:
            continue
        d_jetzt = z_jetzt[BIS_LAND[p[:3]]] - z_jetzt[BIS_LAND[p[3:]]]
        d_erw = z_erw[BIS_LAND[p[:3]]] - z_erw[BIS_LAND[p[3:]]]
        if min(abs(d_jetzt), abs(d_erw)) < MIN_DIFF or d_jetzt * d_erw <= 0:
            continue                                   # Carry muss auch nach dem erwarteten Zinsentscheid tragen
        if p[:3] in unklar or p[3:] in unklar:
            print(f"{p}: Zinsentscheid in < 24 h ohne Prognose - zurueckgehalten")
            continue
        diff = d_jetzt if abs(d_jetzt) <= abs(d_erw) else d_erw
        d = 1 if diff > 0 else -1
        lg, sh = sent.get(p, (np.nan, np.nan))
        if np.isnan(lg):
            kat = "OHNE_SENTIMENT"
        else:
            gegen = sh if d == 1 else lg
            mit = lg if d == 1 else sh
            kat = "STARK" if gegen >= STARK_PCT else "UEBERFUELLT" if mit >= VOLL_PCT else "NORMAL"
        neu.append({"datum": str(tag.date()), "paar": p, "richtung": d, "zinsvorteil": round(abs(diff), 2),
                    "long_pct": lg, "short_pct": sh, "kategorie": kat, "kurs": round(float(df.c.iloc[-1]), 5),
                    "zb_hinweis": ", ".join(hinweis[c] for c in (p[:3], p[3:]) if c in hinweis),
                    "atr": round(float(atr(df).iloc[-1]), 5), "ziel": round(float(ziel_zone(df, d)), 5),
                    "ziel1atr": round(float(ziel_zone(df, d, 1.0)), 5)})
    if neu:
        j = pd.concat([j, pd.DataFrame(neu)]).drop_duplicates(["datum", "paar"], keep="last")
    if len(j):                                   # alte Signale: Ziel >= 1 ATR nachberechnen (Stand Signaltag)
        if "ziel1atr" not in j.columns:
            j["ziel1atr"] = np.nan
        for i, r in j[j.ziel1atr.isna()].iterrows():
            df = px.get(r.paar)
            if df is None:
                continue
            bis = df[df.index <= pd.Timestamp(r.datum)]
            if len(bis) >= 30:
                j.at[i, "ziel1atr"] = round(float(ziel_zone(bis, int(r.richtung), 1.0)), 5)
    j.to_csv(JOURNAL, index=False)

    a = auswerten(j, px) if len(j) else pd.DataFrame()
    a.to_csv(AUSW, index=False)

    stark = [n for n in neu if n["kategorie"] == "STARK"]
    voll = [n for n in neu if n["kategorie"] == "UEBERFUELLT"]
    teile = [f"🧪 Schatten-Test Carry + Masse (kein Echtgeld) – {tag.date()}"]
    teile.append("STARK (Zins und Masse gegeneinander): " + (", ".join(
        f"{'LONG' if n['richtung'] == 1 else 'SHORT'} {n['paar']} ({n['zinsvorteil']} %, Masse {n['short_pct'] if n['richtung'] == 1 else n['long_pct']:.0f} % dagegen, Ziel {n['ziel1atr']})"
        for n in stark) or "keins"))
    teile.append("ÜBERFÜLLT: " + (", ".join(n["paar"] for n in voll) or "keins"))
    teile.append("Bisher:\n" + zusammenfassung(a))
    teile += WARN
    print("\n".join(teile))                    # ausfuehrlich nur im Log
    # Telegram seit 08.12.2026 (Wunsch Noman): nur die Paare zum Kaufen/Verkaufen, sonst nichts,
    # und nur an Tagen mit STARK-Signal (keine Freitags-Zusammenfassung mehr)
    if os.environ.get("CS_TELEGRAM", "1") == "1" and stark:
        sende("Carry (Schatten-Test):\n" + "\n".join(
            f"{'KAUFEN' if n['richtung'] == 1 else 'VERKAUFEN'} {n['paar']}" + (f" ({n['zb_hinweis']})" if n["zb_hinweis"] else "")
            for n in stark))


if __name__ == "__main__":
    main()
