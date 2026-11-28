"""
Schatten-Test (kein Echtgeld): Mean Reversion + Zinsfilter auf 11 Paaren
-> Journal schatten_fundamental.csv + Telegram

Regel (Backtest 2018-2025 auf 9 Paaren: 2018-22 +668 EUR, 2023-25 +727 EUR bei 0,1 Lot)
  Chart:  Tageschart, Bollinger 50 / 1,5 (Z-Score wie beim EUR/GBP-Bot)
          Long-Signal:  Schluss faellt frisch unter -1,5   |  Short-Signal: Schluss steigt frisch ueber +1,5
          Ausstieg: Z zurueck auf 0 (Mittellinie) | Z jenseits 3,5 | nach 20 Handelstagen
  Zins:   Einstieg NUR in Richtung der hoeher verzinsten Waehrung, wenn
          - der Leitzinsabstand mindestens 1,0 Prozentpunkte betraegt und
          - die hoeher verzinste Zentralbank in den letzten 91 Tagen nicht gesenkt hat
          (Leitzinsen taeglich von der BIS, Startwerte im Code als Reserve)
  News:   Steht am Einstiegstag eine High-Impact-Nachricht fuer eine der beiden Waehrungen an,
          wird der Einstieg um einen Tag verschoben (nur wenn das Signal dann noch gilt).
          Ausstiege werden nie gesperrt. (Die News-Sperre ist NICHT Teil des Backtests.)
  Ausfuehrung am naechsten Handelstag 07:00 UTC (8 Uhr Berlin im Winter), 0,1 Lot.
  Swap: echte BlackBull-Punkte, wo bekannt (EURAUD, AUDJPY, USDJPY), sonst Schaetzung aus
        Zinsdifferenz minus 1 % Broker-Aufschlag.
"""
import io
import os
import zipfile

import numpy as np
import pandas as pd
from eurgbp_signal import daily_from_hourly, sende
from schatten_usdjpy import lade, kurs_ab, rollovers

START = pd.Timestamp(os.environ.get("FUND_START", "2026-11-10"))
LOTS, KONTRAKT = 0.1, 100000
L, Z_IN, Z_STOP, MAX_TAGE = 50, 1.5, 3.5, 20
MIN_DIFF, SENK_FENSTER_TAGE, AUFSCHLAG = 1.0, 91, 1.0
JOURNAL, ZINS_CACHE, SPERREN = "schatten_fundamental.csv", "leitzinsen_cache.csv", "news_sperren.csv"
BIS_LAND = {"EUR": "XM", "GBP": "GB", "CHF": "CH", "SEK": "SE", "NOK": "NO", "AUD": "AU",
            "NZD": "NZ", "CAD": "CA", "USD": "US", "JPY": "JP"}
BIS_URLS = ["https://stats.bis.org/api/v1/data/WS_CBPOL/D." + "+".join(BIS_LAND.values())
            + "/all?startPeriod=2024-01-01&format=csv",
            "https://data.bis.org/static/bulk/WS_CBPOL_csv_flat.zip"]
FF_URLS = ["https://nfs.faireconomy.media/ff_calendar_thisweek.json",
           "https://nfs.faireconomy.media/ff_calendar_nextweek.json"]
# Reserve-Startwerte (Leitzins-Aenderungen laut BIS + Recherche, Stand 10.11.2026)
START_ZINSEN = [
    ("XM", "2025-06-11", 2.00), ("XM", "2026-06-17", 2.25), ("XM", "2026-09-16", 2.50),
    ("GB", "2025-08-07", 4.00), ("GB", "2025-12-18", 3.75), ("GB", "2026-11-05", 4.00),
    ("CH", "2025-06-20", 0.00), ("SE", "2025-10-01", 1.75),
    ("NO", "2025-09-19", 4.00), ("NO", "2026-05-08", 4.25), ("NO", "2026-09-25", 4.50),
    ("AU", "2025-08-13", 3.60), ("AU", "2026-02-04", 3.85), ("AU", "2026-03-18", 4.10),
    ("AU", "2026-05-06", 4.35), ("AU", "2026-09-30", 4.60), ("AU", "2026-11-04", 4.85),
    ("NZ", "2025-11-27", 2.25), ("NZ", "2026-07-09", 2.50), ("NZ", "2026-09-03", 2.75),
    ("CA", "2025-10-30", 2.25), ("CA", "2026-10-29", 2.50),
    ("US", "2025-09-18", 4.125), ("US", "2025-10-30", 3.875), ("US", "2025-12-11", 3.625), ("US", "2026-09-17", 3.875),
    ("JP", "2025-01-27", 0.50), ("JP", "2025-12-22", 0.75), ("JP", "2026-06-17", 1.00), ("JP", "2026-09-24", 1.25),
]
# Paare: Yahoo-Symbol, Spread in Pips, Swap in Punkten pro Lot und Nacht (falls bekannt)
PAARE = {
    "EURGBP": {"yahoo": "EURGBP=X", "spread": 1.5},
    "EURCHF": {"yahoo": "EURCHF=X", "spread": 2.0},
    "EURSEK": {"yahoo": "EURSEK=X", "spread": 30.0},
    "EURNOK": {"yahoo": "EURNOK=X", "spread": 30.0},
    "EURUSD": {"yahoo": "EURUSD=X", "spread": 1.0},
    "EURAUD": {"yahoo": "EURAUD=X", "spread": 2.0, "swap": (-13.79, 6.11)},
    "GBPUSD": {"yahoo": "GBPUSD=X", "spread": 1.5},
    "AUDNZD": {"yahoo": "AUDNZD=X", "spread": 3.0},
    "AUDCAD": {"yahoo": "AUDCAD=X", "spread": 2.5},
    "USDJPY": {"yahoo": "JPY=X", "spread": 1.5, "swap": (7.04, -15.95)},
    "AUDJPY": {"yahoo": "AUDJPY=X", "spread": 1.5, "swap": (6.03, -13.81)},
}
RICHT = {1: "Long", -1: "Short", 0: "keine"}
WARNUNGEN = []


def pip(paar):
    return 0.01 if paar.endswith("JPY") else 0.0001


def punkt(paar):
    return 0.001 if paar.endswith("JPY") else 0.00001


# ---------------------------------------------------------------- Leitzinsen
def parse_bis(df):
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
    start = pd.DataFrame(START_ZINSEN, columns=["land", "datum", "zins"])
    start["datum"] = pd.to_datetime(start["datum"])
    try:
        cache = pd.read_csv(ZINS_CACHE, parse_dates=["datum"])
    except FileNotFoundError:
        cache = pd.DataFrame(columns=["land", "datum", "zins"])
    neu, fehler = hole_bis()
    alle = pd.concat([start, cache] + ([neu] if neu is not None else []))
    alle["datum"] = pd.to_datetime(alle["datum"])
    alle = alle.dropna().drop_duplicates(["land", "datum"], keep="last").sort_values(["land", "datum"])
    alle.to_csv(ZINS_CACHE, index=False)
    if neu is None:
        WARNUNGEN.append(f"⚠️ BIS-Leitzinsen nicht erreichbar – nutze gespeicherte Werte ({fehler})")
    return {land: g.set_index("datum")["zins"].astype(float).sort_index() for land, g in alle.groupby("land")}


def zins_am(serie, tag):
    s = serie[serie.index <= tag]
    return float(s.iloc[-1]) if len(s) else None


def zins_richtung(zinsen, paar, tag):
    """+1 = nur Long erlaubt, -1 = nur Short, 0 = kein Einstieg. Plus Begruendung."""
    basis, quote = paar[:3], paar[3:]
    rb, rq = zins_am(zinsen[BIS_LAND[basis]], tag), zins_am(zinsen[BIS_LAND[quote]], tag)
    if rb is None or rq is None:
        return 0, "keine Zinsdaten"
    diff = rb - rq
    text = f"{basis} {rb:.2f} % / {quote} {rq:.2f} %"
    if abs(diff) < MIN_DIFF:
        return 0, text + " (Abstand zu klein)"
    hoch = basis if diff > 0 else quote
    vorher = zins_am(zinsen[BIS_LAND[hoch]], tag - pd.Timedelta(days=SENK_FENSTER_TAGE))
    if vorher is not None and zins_am(zinsen[BIS_LAND[hoch]], tag) < vorher:
        return 0, text + f" ({hoch} hat gesenkt)"
    return (1 if diff > 0 else -1), text


# ---------------------------------------------------------------- News-Sperre
def lade_sperren():
    try:
        return pd.read_csv(SPERREN, dtype=str)
    except FileNotFoundError:
        return pd.DataFrame(columns=["paar", "datum", "grund"])


def neue_sperren(naechster_tag, ausf):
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
    for paar in PAARE:
        for e in events:
            if str(e.get("impact", "")).lower() != "high" or e.get("country") not in (paar[:3], paar[3:]):
                continue
            t = pd.to_datetime(e.get("date"), errors="coerce", utc=True)
            if pd.notna(t) and von <= t <= bis:
                rows.append({"paar": paar, "datum": str(naechster_tag.date()),
                             "grund": f"{e.get('country')} {e.get('title')} ({t.strftime('%d.%m. %H:%M')} UTC)"})
    return rows


def naechster_handelstag(now):
    t = now.tz_convert("America/New_York")
    tag = (t + pd.Timedelta(hours=7)).normalize().tz_localize(None)
    while tag.weekday() >= 5:
        tag += pd.Timedelta(days=1)
    return pd.Timestamp(tag)


# ---------------------------------------------------------------- Bewertung und Ablauf
def bewerte(paar, cfg, richtung, te, pe, tx, px, zinsen, eur_kurs, status):
    pp = pip(paar)
    pips = richtung * (px - pe) / pp - cfg["spread"]
    gewinn_quote = pips * pp * KONTRAKT * LOTS
    naechte = rollovers(te, tx)
    if "swap" in cfg:
        pkt = cfg["swap"][0] if richtung > 0 else cfg["swap"][1]
        swap_quote = pkt * punkt(paar) * KONTRAKT * LOTS * naechte
    else:   # Schaetzung: (Zinsdifferenz -/+ Aufschlag) auf den Positionswert in Quote-Waehrung
        tag = te.tz_convert(None).normalize()
        rb = zins_am(zinsen[BIS_LAND[paar[:3]]], tag) or 0.0
        rq = zins_am(zinsen[BIS_LAND[paar[3:]]], tag) or 0.0
        satz = (rb - rq - AUFSCHLAG) if richtung > 0 else (rq - rb - AUFSCHLAG)
        swap_quote = KONTRAKT * LOTS * pe * satz / 100 * naechte / 365
    eur = (gewinn_quote + swap_quote) / eur_kurs(paar[3:], px)
    nd = 3 if paar.endswith("JPY") else 5
    return {"paar": paar, "richtung": RICHT[richtung],
            "einstieg_zeit": te.strftime("%Y-%m-%d %H:%M UTC"), "einstieg_kurs": round(pe, nd),
            "ausstieg_zeit": tx.strftime("%Y-%m-%d %H:%M UTC"), "ausstieg_kurs": round(px, nd),
            "pips": round(pips, 1), "swap_naechte": naechte, "ergebnis_eur": round(eur, 2), "status": status}


def auswerten(paar, cfg, h, now, zinsen, gesperrt, eur_kurs):
    d = daily_from_hourly(h, now)
    c = d["c"].to_numpy()
    s = pd.Series(c)
    mean, sd = s.rolling(L).mean().to_numpy(), s.rolling(L).std(ddof=0).to_numpy()
    z = np.where(sd > 0, (c - mean) / np.where(sd > 0, sd, 1), 0.0)
    tage = pd.to_datetime(d.index)
    rows, pos, offen, ei, plan, wartet = [], 0, None, None, None, 0
    n = len(d)
    for k in range(L, n):
        morgen = tage[k + 1] if k + 1 < n else None
        if pos == 0:
            if tage[k] < START:
                continue
            sig = 0
            if z[k] < -Z_IN and z[k - 1] >= -Z_IN:
                sig = 1
            elif z[k] > Z_IN and z[k - 1] <= Z_IN:
                sig = -1
            elif wartet and z[k] * wartet < -Z_IN:          # gestern wegen News verschoben, Signal gilt noch
                sig = wartet
            war_verschoben, wartet = (sig != 0 and sig == wartet), 0
            if sig == 0 or zins_richtung(zinsen, paar, tage[k])[0] != sig:
                continue
            if morgen is not None and str(morgen.date()) in gesperrt or (morgen is None and str(naechster_handelstag(now).date()) in gesperrt):
                if not war_verschoben:
                    wartet = sig                            # einmal um einen Tag verschieben
                if morgen is None:
                    plan = ("gesperrt", sig)
                continue
            if morgen is None:
                plan = ("auf", sig)
                break
            te, pe = kurs_ab(h, pd.Timestamp(morgen).tz_localize("UTC") + pd.Timedelta(hours=7), toleranz_h=6)
            if pe is None:
                continue
            pos, offen, ei = sig, (sig, te, pe), k + 1
        else:
            if k < ei:
                continue
            zz = z[k] * pos
            if zz >= 0 or zz <= -Z_STOP or k - ei >= MAX_TAGE:
                grund = "Mittellinie" if zz >= 0 else ("Notbremse" if zz <= -Z_STOP else "20 Tage")
                if morgen is None:
                    plan = ("zu", grund)
                    break
                tx, px = kurs_ab(h, pd.Timestamp(morgen).tz_localize("UTC") + pd.Timedelta(hours=7), toleranz_h=6)
                if px is None:
                    continue
                rows.append(bewerte(paar, cfg, offen[0], offen[1], offen[2], tx, px, zinsen, eur_kurs, "geschlossen"))
                pos, offen = 0, None
    if offen:
        rows.append(bewerte(paar, cfg, offen[0], offen[1], offen[2], h.index[-1], float(h["c"].iloc[-1]),
                            zinsen, eur_kurs, "offen"))
    r, grund = zins_richtung(zinsen, paar, tage[-1])
    return rows, pos, plan, {"z": float(z[-1]), "zinsrichtung": r, "grund": grund}


FREIGABE_TRADES, FREIGABE_PF = 20, 1.2   # am 10.11.2026 vorab festgelegt

# Waehrungs-Limit (ab 28.11.2026): hoechstens 1 offene Position je Waehrung und Richtung
# (z. B. nur ein AUD-Long: AUDJPY Long, AUDNZD Long und EURAUD Short sind alle AUD-Long).
# Backtest BlackBull-Kurse 06/2020–11/2026, 9 Paare (ohne SEK/NOK), 0,1 Lot:
#   alle Signale 77 Tr., -394 EUR, PF 0,93, max. Rueckgang -2.183 EUR (2020–23 -489 / 2024–26 +96)
#   max. 1 je Waehrung 59 Tr., +1.099 EUR, PF 1,33, max. Rueckgang -1.030 EUR (2020–23 +340 / 2024–26 +759)
# Gilt fuer Einstiege ab FILTER_START; aeltere Schatten-Trades bleiben unveraendert.
FILTER_START = pd.Timestamp("2026-11-28", tz="UTC")
MAX_JE_WAEHRUNG = 1


def exposure(paar, richtung):
    s = 1 if richtung in (1, "Long") else -1
    return {paar[:3]: s, paar[3:]: -s}


def konflikt(paar, richtung, offene):
    """Waehrung, die schon MAX_JE_WAEHRUNG-mal in dieselbe Richtung belegt ist (sonst None)."""
    for cur, sg in exposure(paar, richtung).items():
        if sum(1 for p, r in offene if exposure(p, r).get(cur) == sg) >= MAX_JE_WAEHRUNG:
            return cur
    return None


def waehrungs_filter(rows):
    """Entfernt Trades ab FILTER_START, deren Waehrung beim Einstieg schon belegt war. -> (behalten, entfernt)"""
    zeit = lambda x: pd.Timestamp(x.replace(" UTC", ""), tz="UTC")
    behalten, entfernt = [], []
    for r in sorted(rows, key=lambda r: zeit(r["einstieg_zeit"])):
        te = zeit(r["einstieg_zeit"])
        offene = [(o["paar"], o["richtung"]) for o in behalten
                  if o["status"] == "offen" or zeit(o["ausstieg_zeit"]) > te]
        if te >= FILTER_START and konflikt(r["paar"], r["richtung"], offene):
            entfernt.append(r)
        else:
            behalten.append(r)
    return behalten, entfernt


def freigabe_check(g):
    """Fortschritt Richtung Echtgeld-Freigabe (nur geschlossene Schatten-Trades)."""
    n, netto = len(g), float(g.ergebnis_eur.sum()) if len(g) else 0.0
    gew, verl = g.ergebnis_eur[g.ergebnis_eur > 0].sum(), -g.ergebnis_eur[g.ergebnis_eur < 0].sum()
    pf = (gew / verl) if verl > 0 else (float("inf") if gew > 0 else 0.0)
    ok_n, ok_netto, ok_pf = n >= FREIGABE_TRADES, netto > 0, pf > FREIGABE_PF
    pf_txt = "–" if n == 0 else ("∞" if pf == float("inf") else f"{pf:.2f}")
    zeilen = ["\n🎯 Freigabe-Check (Echtgeld erst, wenn alle 3 erfüllt):",
              f"{'✅' if ok_n else '⬜'} Trades: {n}/{FREIGABE_TRADES}",
              f"{'✅' if ok_netto else '⬜'} Ergebnis: {netto:+.2f} € (Ziel: über 0)",
              f"{'✅' if ok_pf else '⬜'} Profit Factor: {pf_txt} (Ziel: über {FREIGABE_PF})"]
    if ok_n and ok_netto and ok_pf:
        je_paar = g.groupby("paar").ergebnis_eur.sum()
        erlaubt = [p for p, v in je_paar.items() if v >= 0]
        zeilen.append("🟢 FREIGABE ERREICHT – Echtgeld mit 0,01–0,02 Lot auf: " + ", ".join(erlaubt))
    else:
        zeilen.append("⏳ Noch nicht freigegeben – weiter im Schattenmodus")
    if n:
        je_paar = g.groupby("paar").ergebnis_eur.agg(["count", "sum"])
        zeilen.append("Je Paar: " + ", ".join(f"{p} {int(r['count'])}× {r['sum']:+.0f} €" for p, r in je_paar.iterrows()))
    return zeilen


def main():
    now = pd.Timestamp.now(tz="UTC")
    zinsen = lade_leitzinsen()
    morgen = naechster_handelstag(now)
    sperren = lade_sperren()
    neu = neue_sperren(morgen, pd.Timestamp(morgen).tz_localize("UTC") + pd.Timedelta(hours=7))
    if neu:
        sperren = pd.concat([sperren, pd.DataFrame(neu)]).drop_duplicates(["paar", "datum", "grund"])
    sperren.to_csv(SPERREN, index=False)

    # Umrechnung Quote-Waehrung -> EUR (aktuelle Kurse)
    kurse = {}
    for q, sym in {"USD": "EURUSD=X", "JPY": "EURJPY=X", "NZD": "EURNZD=X", "CAD": "EURCAD=X"}.items():
        try:
            kurse[q] = float(lade(sym, "5d")["c"].iloc[-1])
        except Exception:
            kurse[q] = {"USD": 1.12, "JPY": 177.0, "NZD": 1.95, "CAD": 1.57}[q]
            WARNUNGEN.append(f"⚠️ Kurs {sym} fehlt – Schätzwert genutzt")

    alle, infos = [], []
    for paar, cfg in PAARE.items():
        try:
            h = lade(cfg["yahoo"])
            gesperrt = set(sperren.loc[sperren.paar == paar, "datum"])
            # Quote -> EUR: bei EUR-Basis-Paaren durch den Paarkurs teilen, sonst durch EUR/Quote-Kurs
            rows, pos, plan, info = auswerten(paar, cfg, h, now, zinsen, gesperrt,
                                              lambda q, px, k=kurse: k[q] if q in k else px)
        except Exception as e:
            WARNUNGEN.append(f"⚠️ {paar}: {type(e).__name__} {str(e)[:60]}")
            continue
        alle += rows
        infos.append((paar, pos, plan, info))
    # Waehrungs-Limit anwenden (Journal, offene Positionen, Plan fuer morgen)
    alle, entfernt = waehrungs_filter(alle)
    weg = {(r["paar"], r["einstieg_zeit"]) for r in entfernt if r["status"] == "offen"}
    offen_paare = {r["paar"] for r in alle if r["status"] == "offen"}
    neu_infos = []
    for p, pos, plan, i in infos:
        if pos != 0 and p not in offen_paare:          # virtuelle Position (wegen Limit nicht genommen)
            if plan is not None and plan[0] == "zu":
                plan = None
            pos = 0 if any(w[0] == p for w in weg) else pos
        neu_infos.append((p, pos, plan, i))
    infos = neu_infos
    belegt = [(r["paar"], r["richtung"]) for r in alle if r["status"] == "offen"]
    for k, (p, pos, plan, i) in enumerate(infos):
        if plan is not None and plan[0] == "zu":
            belegt = [b for b in belegt if b[0] != p]   # wird morgen geschlossen -> Waehrung wieder frei
    for k, (p, pos, plan, i) in enumerate(infos):
        if plan is not None and plan[0] == "auf":
            cur = konflikt(p, plan[1], belegt)
            if cur:
                infos[k] = (p, pos, ("limit", plan[1], cur), i)
            else:
                belegt.append((p, plan[1]))
    cols = ["paar", "richtung", "einstieg_zeit", "einstieg_kurs", "ausstieg_zeit", "ausstieg_kurs",
            "pips", "swap_naechte", "ergebnis_eur", "status"]
    j = pd.DataFrame(alle, columns=cols)
    j.to_csv(JOURNAL, index=False)

    tag_ny = now.tz_convert("America/New_York").weekday()
    immer = os.environ.get("SCHATTEN_IMMER", "0") == "1"
    aktionen = [(p, pos, plan, i) for p, pos, plan, i in infos if plan is not None]
    if not (aktionen or tag_ny == 4 or immer or WARNUNGEN):
        print("Kein Versandtag. Journal aktualisiert:", len(j), "Zeilen")
        return
    teile = [f"🧭 Schatten-Test MR + Zinsfilter (kein Echtgeld) – Start {START.date()}"]
    if aktionen:
        teile.append("\nMorgen 8 Uhr:")
        for p, pos, pl, i in aktionen:
            art, x = pl[0], pl[1]
            if art == "limit":
                teile.append(f"⛔ {p}: {RICHT[x]}-Signal übersprungen ({pl[2]} schon in dieser Richtung belegt)")
            elif art == "auf":
                teile.append(f"➡️ {p}: {RICHT[x]} eröffnen (Z {i['z']:+.2f}, {i['grund']})")
            elif art == "zu":
                teile.append(f"⚪ {p}: {RICHT[pos]} schließen ({x})")
            else:
                teile.append(f"⏸️ {p}: {RICHT[x]}-Signal wegen Nachrichten um einen Tag verschoben")
    offen = [f"{p} {RICHT[pos]}" for p, pos, _, _ in infos if pos != 0]
    teile.append("\nOffen: " + (", ".join(offen) if offen else "keine Position"))
    if tag_ny == 4 or immer:
        teile.append("\nZinsrichtung je Paar:")
        for p, _, _, i in infos:
            teile.append(f"{p}: {RICHT[i['zinsrichtung']]} – {i['grund']} | Z {i['z']:+.2f}")
    g = j[j.status == "geschlossen"]
    quote = f", Trefferquote {(g.ergebnis_eur > 0).mean():.0%}" if len(g) else ""
    teile.append(f"\nBilanz seit Start: {len(g)} Trades geschlossen{quote}, gesamt {j.ergebnis_eur.sum():+.2f} €"
                 + (" (inkl. offener)" if (j.status == "offen").any() else ""))
    teile += freigabe_check(g)
    if WARNUNGEN:
        teile += [""] + WARNUNGEN
    sende("\n".join(teile))


if __name__ == "__main__":
    main()
