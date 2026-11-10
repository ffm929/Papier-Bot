"""
Schatten-Test (kein Echtgeld): Fundamental-Bias + Trend-Filter + News-Sperre
fuer EUR/AUD und AUD/JPY -> Journal schatten_fundamental.csv + Telegram

1) Zins-Bias (automatisch, taeglich aus den offiziellen BIS-Leitzinsdaten)
   - Richtung zur hoeher verzinsten Waehrung, wenn der Zinsabstand mindestens 1,0 Prozentpunkte betraegt
   - KEIN Bias, wenn die hoeher verzinste Zentralbank in den letzten 3 Monaten gesenkt hat
   - Optional manuell ueberschreibbar per GitHub-Variable mit Datum, z. B.
       BIAS_EURAUD = "2026-12-08:aus"   (erlaubt: long, short, aus, auto)
2) Trend-Filter: Short nur unter, Long nur ueber dem 50-Tage-Durchschnitt (Tagesschluss 17:00 New York)
3) News-Sperre: Steht am naechsten Handelstag eine High-Impact-Nachricht fuer eine der beiden
   Waehrungen an (ForexFactory-Kalender), wird ein NEUER Einstieg um einen Tag verschoben.
   Ausstiege werden nie gesperrt. Gesperrte Tage werden in news_sperren.csv gespeichert.

Ausfuehrung am naechsten Handelstag 07:00 UTC (8 Uhr Berlin im Winter), 0,1 Lot,
Spread + echte BlackBull-Swaps (Punkte pro Lot und Nacht, Mittwoch dreifach).
"""
import io
import os
import zipfile
from datetime import timedelta

import pandas as pd
from eurgbp_signal import daily_from_hourly, sende
from schatten_usdjpy import lade, kurs_ab, rollovers

START = pd.Timestamp(os.environ.get("FUND_START", "2026-11-10"))
LOTS, SMA_TAGE, KONTRAKT = 0.1, 50, 100000
MIN_DIFF, SENK_FENSTER_TAGE = 1.0, 91
JOURNAL, ZINS_CACHE, SPERREN = "schatten_fundamental.csv", "leitzinsen_cache.csv", "news_sperren.csv"
BIS_URLS = ["https://stats.bis.org/api/v1/data/WS_CBPOL/D.AU+XM+JP/all?startPeriod=2024-01-01&format=csv",
            "https://data.bis.org/static/bulk/WS_CBPOL_csv_flat.zip"]
# Startwerte (Leitzins-Aenderungen laut Recherche vom 10.11.2026), damit der Bot auch ohne BIS laeuft.
# Nach jedem Zinsentscheid kann hier eine Zeile ergaenzt werden: (Land, Datum, neuer Zins)
START_ZINSEN = [
    ("XM", "2025-06-11", 2.00), ("XM", "2026-06-11", 2.25), ("XM", "2026-09-16", 2.50),
    ("AU", "2025-08-12", 3.60), ("AU", "2026-02-03", 3.85), ("AU", "2026-03-31", 4.10),
    ("AU", "2026-05-05", 4.35), ("AU", "2026-09-29", 4.60), ("AU", "2026-11-03", 4.85),
    ("JP", "2025-12-19", 0.75), ("JP", "2026-06-16", 1.00), ("JP", "2026-09-18", 1.25),
]
FF_URLS = ["https://nfs.faireconomy.media/ff_calendar_thisweek.json",
           "https://nfs.faireconomy.media/ff_calendar_nextweek.json"]
BIS_LAND = {"EUR": "XM", "AUD": "AU", "JPY": "JP"}
# BlackBull-Werte vom 10.11.2026 (Swap in Punkten pro Lot und Nacht)
PAARE = {
    "EURAUD": {"yahoo": "EURAUD=X", "basis": "EUR", "quote": "AUD", "pip": 0.0001, "punkt": 0.00001,
               "spread": float(os.environ.get("SPREAD_EURAUD", "2.0")),
               "swap_long": -13.79, "swap_short": 6.11, "manuell": os.environ.get("BIAS_EURAUD", "")},
    "AUDJPY": {"yahoo": "AUDJPY=X", "basis": "AUD", "quote": "JPY", "pip": 0.01, "punkt": 0.001,
               "spread": float(os.environ.get("SPREAD_AUDJPY", "1.5")),
               "swap_long": 6.03, "swap_short": -13.81, "manuell": os.environ.get("BIAS_AUDJPY", "")},
}
RICHT = {1: "Long", -1: "Short", 0: "keine"}
WARNUNGEN = []


# ---------------------------------------------------------------- Leitzinsen (BIS)
def parse_bis(df):
    """BIS-Flat-CSV -> {Laendercode: Serie Datum->Zins}. Robust gegen 'FREQ:Frequency'/'freq' und 'D: Daily'/'D'."""
    def spalte(prefix):
        for c in df.columns:
            if str(c).split(":")[0].strip().upper() == prefix:
                return c
        raise KeyError(f"Spalte {prefix} fehlt in BIS-Datei")
    code = lambda s: s.astype(str).str.split(":").str[0].str.strip()
    x = pd.DataFrame({"freq": code(df[spalte("FREQ")]), "land": code(df[spalte("REF_AREA")]),
                      "datum": pd.to_datetime(df[spalte("TIME_PERIOD")], errors="coerce"),
                      "zins": pd.to_numeric(df[spalte("OBS_VALUE")], errors="coerce")})
    x = x[(x.freq == "D") & x.land.isin(BIS_LAND.values())].dropna()
    return x[["land", "datum", "zins"]].sort_values(["land", "datum"])


def hole_bis():
    """Versucht nacheinander die BIS-Quellen. Gibt (Daten, Fehlertext) zurueck."""
    import requests
    fehler = []
    for url in BIS_URLS:
        try:
            r = requests.get(url, timeout=180, headers={"User-Agent": "Mozilla/5.0 (Papier-Bot)"})
            r.raise_for_status()
            if url.endswith(".zip"):
                z = zipfile.ZipFile(io.BytesIO(r.content))
                name = [n for n in z.namelist() if n.lower().endswith(".csv")][0]
                roh = pd.read_csv(z.open(name), dtype=str, low_memory=False)
            else:
                roh = pd.read_csv(io.StringIO(r.text), dtype=str)
            neu = parse_bis(roh)
            neu = neu[neu.datum >= "2024-01-01"]
            if neu.empty:
                raise ValueError("keine passenden Zeilen")
            return neu, None
        except Exception as e:
            fehler.append(f"{url.split('/')[2]}: {type(e).__name__} {str(e)[:60]}")
    return None, " | ".join(fehler)


def lade_leitzinsen():
    """Startwerte + gespeicherter Cache + (wenn erreichbar) neue BIS-Daten zusammenfuehren."""
    start = pd.DataFrame(START_ZINSEN, columns=["land", "datum", "zins"])
    start["datum"] = pd.to_datetime(start["datum"])
    try:
        cache = pd.read_csv(ZINS_CACHE, parse_dates=["datum"])
    except FileNotFoundError:
        cache = pd.DataFrame(columns=["land", "datum", "zins"])
    neu, fehler = hole_bis()
    teile = [start, cache] + ([neu] if neu is not None else [])
    alle = pd.concat(teile)
    alle["datum"] = pd.to_datetime(alle["datum"])
    alle = alle.dropna().drop_duplicates(["land", "datum"], keep="last").sort_values(["land", "datum"])
    alle.to_csv(ZINS_CACHE, index=False)
    if neu is None:
        WARNUNGEN.append(f"⚠️ BIS-Leitzinsen nicht erreichbar – nutze gespeicherte Werte ({fehler})")
    return {land: g.set_index("datum")["zins"].astype(float).sort_index() for land, g in alle.groupby("land")}


def zins_am(serie, tag):
    s = serie[serie.index <= tag]
    return float(s.iloc[-1]) if len(s) else None


def auto_bias(zinsen, basis, quote, tag):
    """+1 = Long (Basis hoeher verzinst), -1 = Short (Quote hoeher verzinst), 0 = kein Bias. Plus Begruendung."""
    rb = zins_am(zinsen[BIS_LAND[basis]], tag)
    rq = zins_am(zinsen[BIS_LAND[quote]], tag)
    if rb is None or rq is None:
        return 0, "keine Zinsdaten"
    diff = rb - rq
    text = f"{basis} {rb:.2f} % vs {quote} {rq:.2f} % (Abstand {abs(diff):.2f})"
    if abs(diff) < MIN_DIFF:
        return 0, text + " – zu klein"
    hoch = basis if diff > 0 else quote
    vorher = zins_am(zinsen[BIS_LAND[hoch]], tag - pd.Timedelta(days=SENK_FENSTER_TAGE))
    jetzt = zins_am(zinsen[BIS_LAND[hoch]], tag)
    if vorher is not None and jetzt < vorher:
        return 0, text + f" – {hoch} hat zuletzt gesenkt"
    return (1 if diff > 0 else -1), text


def manuell_verlauf(text):
    eintraege = []
    for teil in (text or "").split(","):
        teil = teil.strip()
        if not teil:
            continue
        datum, b = teil.split(":")
        b = b.strip().lower()
        if b not in ("long", "short", "aus", "auto"):
            raise ValueError(f"Unbekannter Bias '{teil}' - erlaubt: long, short, aus, auto")
        eintraege.append((pd.Timestamp(datum.strip()), b))
    return sorted(eintraege)


def bias_am(cfg, zinsen, verlauf, tag):
    modus = "auto"
    for datum, b in verlauf:
        if datum <= tag:
            modus = b
    if modus == "auto":
        return auto_bias(zinsen, cfg["basis"], cfg["quote"], tag)
    return {"long": 1, "short": -1, "aus": 0}[modus], f"manuell: {modus}"


# ---------------------------------------------------------------- News-Sperre (ForexFactory)
def lade_sperren():
    try:
        s = pd.read_csv(SPERREN, dtype=str)
    except FileNotFoundError:
        s = pd.DataFrame(columns=["paar", "datum", "grund"])
    return s


def neue_sperren(naechster_tag, ausf):
    """High-Impact-Termine fuer den naechsten Handelstag (Fenster: Einstieg -1 h bis +24 h)."""
    import requests
    events = []
    for url in FF_URLS:
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 (Papier-Bot)"})
            if r.status_code == 200:
                events += r.json()
        except Exception:
            pass
    if not events:
        WARNUNGEN.append("⚠️ Wirtschaftskalender nicht erreichbar – News-Sperre heute ohne Wirkung")
        return []
    von, bis = ausf - pd.Timedelta(hours=1), ausf + pd.Timedelta(hours=24)
    rows = []
    for name, cfg in PAARE.items():
        for e in events:
            if str(e.get("impact", "")).lower() != "high":
                continue
            if e.get("country") not in (cfg["basis"], cfg["quote"]):
                continue
            t = pd.to_datetime(e.get("date"), errors="coerce", utc=True)
            if pd.notna(t) and von <= t <= bis:
                rows.append({"paar": name, "datum": str(naechster_tag.date()),
                             "grund": f"{e.get('country')} {e.get('title')} ({t.strftime('%d.%m. %H:%M')} UTC)"})
    return rows


# ---------------------------------------------------------------- Bewertung und Ablauf
def bewerte(name, cfg, richtung, te, pe, tx, px, umrechnung, status):
    pips = richtung * (px - pe) / cfg["pip"] - cfg["spread"]
    gewinn_quote = pips * cfg["pip"] * KONTRAKT * LOTS              # in AUD bzw. JPY
    naechte = rollovers(te, tx)
    punkte = cfg["swap_long"] if richtung > 0 else cfg["swap_short"]
    swap_quote = punkte * cfg["punkt"] * KONTRAKT * LOTS * naechte
    nd = 5 if cfg["pip"] < 0.001 else 3
    return {"paar": name, "richtung": RICHT[richtung],
            "einstieg_zeit": te.strftime("%Y-%m-%d %H:%M UTC"), "einstieg_kurs": round(pe, nd),
            "ausstieg_zeit": tx.strftime("%Y-%m-%d %H:%M UTC"), "ausstieg_kurs": round(px, nd),
            "pips": round(pips, 1), "swap_naechte": naechte,
            "ergebnis_eur": round((gewinn_quote + swap_quote) / umrechnung(px), 2), "status": status}


def auswerten(name, cfg, h, now, umrechnung, zinsen, gesperrt):
    """gesperrt: Menge von Datums-Strings (YYYY-MM-DD), an denen fuer dieses Paar kein NEUER Einstieg erfolgt."""
    d = daily_from_hourly(h, now)
    c = d["c"]
    sma = c.rolling(SMA_TAGE).mean()
    tage = pd.to_datetime(d.index)
    verlauf = manuell_verlauf(cfg["manuell"])
    rows, pos, offen, plan, plan_gesperrt = [], 0, None, None, False
    for k in range(SMA_TAGE, len(d)):
        tag = tage[k]
        if tag < START:
            continue
        b, _ = bias_am(cfg, zinsen, verlauf, tag)
        if b == -1 and c.iloc[k] < sma.iloc[k]:
            ziel = -1
        elif b == 1 and c.iloc[k] > sma.iloc[k]:
            ziel = 1
        else:
            ziel = 0
        if ziel == pos:
            continue
        morgen = tage[k + 1] if k + 1 < len(d) else None
        morgen_str = str(morgen.date()) if morgen is not None else None
        if ziel != 0 and morgen_str in gesperrt:        # neuer Einstieg gesperrt -> nur ggf. schliessen
            if pos == 0:
                if morgen is None:
                    plan_gesperrt = True
                continue
            ziel = 0
        if morgen is None:                               # heute entschieden, Ausfuehrung morgen frueh
            plan = ziel
            break
        ausf = pd.Timestamp(morgen).tz_localize("UTC") + pd.Timedelta(hours=7)
        te, pe = kurs_ab(h, ausf, toleranz_h=6)
        if pe is None:
            continue
        if offen:
            rows.append(bewerte(name, cfg, offen[0], offen[1], offen[2], te, pe, umrechnung, "geschlossen"))
        pos = ziel
        offen = (ziel, te, pe) if ziel != 0 else None
    if offen:
        rows.append(bewerte(name, cfg, offen[0], offen[1], offen[2], h.index[-1], float(h["c"].iloc[-1]),
                            umrechnung, "offen"))
    b, grund = bias_am(cfg, zinsen, verlauf, tage[-1])
    info = {"datum": d.index[-1], "kurs": float(c.iloc[-1]), "sma": float(sma.iloc[-1]), "bias": b,
            "grund": grund, "plan_gesperrt": plan_gesperrt}
    return rows, pos, plan, info


def naechster_handelstag(now):
    """Handelstag, an dem der naechste Einstieg um 07:00 UTC stattfaende.
    Nach 17:00 New York gehoert die Zeit schon zum neuen Handelstag (+7 h-Regel wie daily_from_hourly)."""
    t = now.tz_convert("America/New_York")
    tag = (t + pd.Timedelta(hours=7)).normalize().tz_localize(None)
    while tag.weekday() >= 5:
        tag += timedelta(days=1)
    return pd.Timestamp(tag)


def bilanz(j, name):
    x = j[j.paar == name]
    if x.empty:
        return f"{name}: noch keine Trades"
    g = x[x.status == "geschlossen"]
    quote = f", Trefferquote {(g.ergebnis_eur > 0).mean():.0%}" if len(g) else ""
    return (f"{name}: {len(g)} geschlossen{quote}, gesamt {x.pips.sum():+.0f} Pips / {x.ergebnis_eur.sum():+.2f} €"
            + (" (inkl. offener Position)" if (x.status == "offen").any() else ""))


def main():
    now = pd.Timestamp.now(tz="UTC")
    zinsen = lade_leitzinsen()
    morgen = naechster_handelstag(now)
    ausf = pd.Timestamp(morgen).tz_localize("UTC") + pd.Timedelta(hours=7)
    sperren = lade_sperren()
    neu = neue_sperren(morgen, ausf)
    if neu:
        sperren = pd.concat([sperren, pd.DataFrame(neu)]).drop_duplicates(["paar", "datum", "grund"])
    sperren.to_csv(SPERREN, index=False)

    eurjpy = float(lade("EURJPY=X", "5d")["c"].iloc[-1])
    alle, infos = [], []
    for name, cfg in PAARE.items():
        h = lade(cfg["yahoo"])
        umrechnung = (lambda px: px) if name == "EURAUD" else (lambda px, e=eurjpy: e)
        gesperrt = set(sperren.loc[sperren.paar == name, "datum"])
        rows, pos, plan, info = auswerten(name, cfg, h, now, umrechnung, zinsen, gesperrt)
        info["sperr_gruende"] = list(sperren.loc[(sperren.paar == name) & (sperren.datum == str(morgen.date())), "grund"])
        alle += rows
        infos.append((name, pos, plan, info))
    cols = ["paar", "richtung", "einstieg_zeit", "einstieg_kurs", "ausstieg_zeit", "ausstieg_kurs",
            "pips", "swap_naechte", "ergebnis_eur", "status"]
    j = pd.DataFrame(alle, columns=cols)
    j.to_csv(JOURNAL, index=False)

    tag_ny = now.tz_convert("America/New_York").weekday()
    immer = os.environ.get("SCHATTEN_IMMER", "0") == "1"
    wechsel = any(p is not None or i["plan_gesperrt"] for _, _, p, i in infos)
    if not (wechsel or tag_ny == 4 or immer or WARNUNGEN):
        print("Kein Versandtag. Journal aktualisiert:", len(j), "Zeilen")
        return
    teile = [f"🧭 Schatten-Test Fundamental (kein Echtgeld) – Start {START.date()}"]
    for name, pos, plan, i in infos:
        nd = 5 if name == "EURAUD" else 3
        lage = "unter" if i["kurs"] < i["sma"] else "über"
        teile.append(f"\n{name}: Schluss {i['kurs']:.{nd}f} ({lage} SMA50 {i['sma']:.{nd}f})")
        teile.append(f"Zins-Bias: {RICHT[i['bias']]} – {i['grund']}")
        teile.append(f"Position: {RICHT[pos]}")
        if plan is not None:
            teile.append("➡️ Morgen 8 Uhr: Position schließen" if plan == 0 else
                         f"➡️ Morgen 8 Uhr: {RICHT[plan]} eröffnen" + (" (alte Position schließen)" if pos else ""))
        if i["plan_gesperrt"]:
            teile.append("⏸️ Einstieg wegen wichtiger Nachrichten um einen Tag verschoben")
        for g in i["sperr_gruende"]:
            teile.append(f"📰 Morgen: {g}")
    teile += ["", "Bilanz seit Start:"] + [bilanz(j, n) for n in PAARE] + ([""] + WARNUNGEN if WARNUNGEN else [])
    sende("\n".join(teile))


if __name__ == "__main__":
    main()
