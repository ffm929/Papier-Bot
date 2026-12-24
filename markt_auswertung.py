#!/usr/bin/env python3
"""
Wochen-Auswertung Markt-Bot BTC -> Telegram (seit 10.12.2026, Wunsch Noman: der Bot soll seine Trades auswerten).

Laeuft sonntags ueber takt.py (markt_auswertung.yml), liest nur den Daten-Branch "markt-daten":
  markt_journal*.csv   Papier-Trades (Einstieg, Richtung, Ergebnis in R, ...); seit 10.12. mit Spalte "bausteine"
  markt_log*.csv       Messungen; fuer aeltere Trades ohne "bausteine" wird die Zeile zum Einstiegszeitpunkt genommen
  markt_state.json     hl2_bilanz = echte Ergebnisse der Hyperliquid-Wallet [zeit, $ Ergebnis, Kontostand]

Telegram: Trades der letzten 7 Tage und seit Start, Trefferquote, Summe R, echtes Ergebnis in $, Ziele knapp
verpasst, und je Baustein: bei wie vielen Gewinnern/Verlierern er in Signalrichtung stand.
Aendert KEINE Regeln - nur Info. Mit wenigen Trades sind die Zahlen Zufall (Hinweis in der Nachricht).
Befehle: python markt_auswertung.py | python markt_auswertung.py test (nichts senden)
Nur Standardbibliothek.
"""
import csv
import glob
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from markt_bot import telegram, zahl

BERLIN = ZoneInfo("Europe/Berlin")
DATEN = os.environ.get("MARKT_DIR", os.path.dirname(os.path.abspath(__file__)))
TAGE = 7
WENIG = 20          # unter so vielen Trades: Hinweis "noch Zufall"


def zeitpunkt(txt, jetzt):
    """'10.12. 02:06' (Berlin, ohne Jahr) -> datetime; liegt es in der Zukunft, ist es aus dem Vorjahr."""
    d = datetime.strptime("%d %s" % (jetzt.year, txt.strip()), "%Y %d.%m. %H:%M").replace(tzinfo=BERLIN)
    return d.replace(year=d.year - 1) if d > jetzt + timedelta(days=1) else d


def lies(muster):
    zeilen = []
    for p in sorted(glob.glob(os.path.join(DATEN, muster))):
        with open(p, encoding="utf-8") as f:
            zeilen += list(csv.DictReader(f))
    return zeilen


def bausteine_aus_log(log, ein):
    """Punkte je Baustein aus der Messung zum Einstiegszeitpunkt (hoechstens 6 Min daneben)."""
    beste, abst = None, 361
    for z in log:
        try:
            t = datetime.strptime(z["zeit_utc"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        except (KeyError, ValueError):
            continue
        a = abs((t - ein).total_seconds())
        if a < abst:
            beste, abst = z, a
    if not beste:
        return {}
    return {k: int(v) for k, v in beste.items() if k not in ("zeit_utc", "kurs", "score") and v not in ("", None)}


def trades(jetzt):
    log = lies("markt_log*.csv")
    out, gesehen = [], set()
    for z in lies("markt_journal*.csv"):
        try:
            ein, aus = zeitpunkt(z["einstieg"], jetzt), zeitpunkt(z["ausstieg"], jetzt)
            r = float(z["r"])
        except (KeyError, ValueError):
            continue
        if (z["einstieg"], z["richtung"]) in gesehen:
            continue
        gesehen.add((z["einstieg"], z["richtung"]))
        if z.get("bausteine"):
            b = {k: int(v) for k, v in (x.split("=") for x in z["bausteine"].split())}
        else:
            b = bausteine_aus_log(log, ein)
        f = dict(x.split("=", 1) for x in (z.get("filter") or "").split() if "=" in x)
        f.setdefault("wochenende", str(int(ein.weekday() >= 5)))      # aeltere Trades: aus der Einstiegszeit
        f.setdefault("uhrzeit", "nacht" if ein.hour < 8 else "tag")   # seit 19.12.2026: Einstieg 0-8 Uhr Berlin
        out.append({"ein": ein, "aus": aus, "dir": 1 if z["richtung"] == "KAUF" else -1, "r": r, "filter": f,
                    "verpasst": z.get("original_erreicht") == "nein" and z.get("grund") == "Stop"
                    and float(z.get("bester_r") or 0) >= 1.5,
                    "b": {k.replace("_", " "): v for k, v in b.items()}})
    return sorted(out, key=lambda t: t["aus"])


def kennzahlen(ts):
    n = len(ts)
    g = sum(1 for t in ts if t["r"] > 0)
    return n, g, (g / n * 100 if n else 0), sum(t["r"] for t in ts)


def baustein_tabelle(ts):
    """Je Baustein: Gewinner/Verlierer, bei denen er in Signalrichtung (dafuer) bzw. dagegen stand."""
    tab = {}
    for t in ts:
        gew = t["r"] > 0
        for k, p in t["b"].items():
            if p == 0:
                continue
            e = tab.setdefault(k, {"dafuer_g": 0, "dafuer_v": 0, "dagegen_g": 0, "dagegen_v": 0})
            e[("dafuer_" if p * t["dir"] > 0 else "dagegen_") + ("g" if gew else "v")] += 1
    return tab


def nachricht(jetzt, ts, bilanz):
    grenze = jetzt - timedelta(days=TAGE)
    woche = [t for t in ts if t["aus"] >= grenze]
    n, g, quote, summe = kennzahlen(woche)
    nA, gA, quoteA, summeA = kennzahlen(ts)
    z = ["📈 BTC Markt-Bot – Wochen-Auswertung %s" % jetzt.strftime("%d.%m.%Y"), ""]
    if n:
        z.append("Letzte 7 Tage: %d Trades, %d Gewinner (%s %%), Summe %s R" % (n, g, zahl(quote), zahl(summe, 1, vz=True)))
    else:
        z.append("Letzte 7 Tage: keine abgeschlossenen Trades")
    z.append("Seit Start: %d Trades, %d Gewinner (%s %%), Summe %s R" % (nA, gA, zahl(quoteA), zahl(summeA, 1, vz=True)))
    if nA:
        z.append("Ø pro Trade: %s R" % zahl(summeA / nA, 2, vz=True))
    # echtes Geld (Hyperliquid-Wallet)
    if bilanz:
        w = [b for b in bilanz if b[0] >= grenze.timestamp()]
        z += ["", "💰 Hyperliquid (echtes Geld)",
              "7 Tage: %s (%d Trades)" % (zahl(sum(b[1] for b in w), 2, vz=True) + " $", len(w)),
              "Seit Start: %s, Konto %s" % (zahl(sum(b[1] for b in bilanz), 2, vz=True) + " $", zahl(bilanz[-1][2], 2) + " $")]
    # Bausteine
    tab = baustein_tabelle(ts)
    if tab:
        z += ["", "🧩 Bausteine (seit Start) – dafür = stand in Signalrichtung",
              "Gewinner/Verlierer, wenn dafür | wenn dagegen"]
        reihe = sorted(tab.items(), key=lambda kv: (-(kv[1]["dafuer_g"] - kv[1]["dafuer_v"]), kv[0]))
        for k, e in reihe:
            z.append("%s: %d/%d | %d/%d" % (k, e["dafuer_g"], e["dafuer_v"], e["dagegen_g"], e["dagegen_v"]))
        gut = [k for k, e in reihe if e["dafuer_g"] + e["dafuer_v"] >= 3 and e["dafuer_g"] > e["dafuer_v"]]
        schlecht = [k for k, e in reihe if e["dafuer_g"] + e["dafuer_v"] >= 3 and e["dafuer_v"] > e["dafuer_g"]]
        if gut:
            z.append("Bisher oft bei Gewinnern: " + ", ".join(gut[:3]))
        if schlecht:
            z.append("Bisher oft bei Verlierern: " + ", ".join(schlecht[-3:]))
    # Beobachtungs-Filter (seit 15.12.2026): blockieren nichts, nur Vergleich mit vs. ohne Merkmal
    def zeile(name, mit, ohne):
        def k(x):
            if not x:
                return "–"
            return "%d Tr., %d Gew., %s R" % (len(x), sum(1 for t in x if t["r"] > 0), zahl(sum(t["r"] for t in x), 1, vz=True))
        return "%s: %s | sonst: %s" % (name, k(mit), k(ohne))
    fz = []
    mit = [t for t in ts if t["filter"].get("wochenende") == "1"]
    fz.append(zeile("Wochenende", mit, [t for t in ts if t["filter"].get("wochenende") == "0"]))
    mv = [t for t in ts if "vola" in t["filter"]]
    if mv:
        for v in ("ruhig", "wild"):
            fz.append(zeile("Vola %s" % v, [t for t in mv if t["filter"]["vola"] == v],
                            [t for t in mv if t["filter"]["vola"] == "normal"]))
    mf = [t for t in ts if "funding_gegen" in t["filter"]]
    if mf:
        fz.append(zeile("Funding gegen Trade", [t for t in mf if t["filter"]["funding_gegen"] == "1"],
                        [t for t in mf if t["filter"]["funding_gegen"] == "0"]))
    mw = [t for t in ts if "wale" in t["filter"]]
    if mw:
        fz.append(zeile("Wale gegen Trade", [t for t in mw if t["filter"]["wale"] == "gegen"],
                        [t for t in mw if t["filter"]["wale"] == "mit"]))
    ms = [t for t in ts if "stops" in t["filter"]]          # Stop-Karte (seit 16.12.2026)
    if ms:
        fz.append(zeile("Viele Stops in Trade-Richtung", [t for t in ms if t["filter"]["stops"] == "mit"],
                        [t for t in ms if t["filter"]["stops"] != "mit"]))
    mk = [t for t in ts if "kaskade" in t["filter"]]        # Kaskaden-Druck (seit 16.12.2026)
    if mk:
        fz.append(zeile("Kaskaden-Druck in Trade-Richtung", [t for t in mk if t["filter"]["kaskade"] == "mit"],
                        [t for t in mk if t["filter"]["kaskade"] != "mit"]))
    fz.append(zeile("Einstieg nachts (0–8 Uhr)", [t for t in ts if t["filter"].get("uhrzeit") == "nacht"],
                    [t for t in ts if t["filter"].get("uhrzeit") != "nacht"]))      # seit 19.12.2026
    mo = [t for t in ts if "bounce" in t["filter"]]         # Bounce-Gefahr L14 (seit 19.12.2026)
    if mo:
        fz.append(zeile("Einstieg trotz Bounce-Gefahr (L14)", [t for t in mo if t["filter"]["bounce"] == "ja"],
                        [t for t in mo if t["filter"]["bounce"] != "ja"]))
    mc = [t for t in ts if "cb" in t["filter"]]             # Coinbase-Praemie (seit 18.12.2026)
    if mc:
        fz.append(zeile("Coinbase-Prämie in Trade-Richtung", [t for t in mc if t["filter"]["cb"] == "mit"],
                        [t for t in mc if t["filter"]["cb"] == "gegen"]) .replace("| sonst:", "| dagegen:"))
    mb = [t for t in ts if "absorption" in t["filter"]]     # Absorption (seit 18.12.2026)
    if mb:
        fz.append(zeile("Absorption gegen den Trade", [t for t in mb if t["filter"]["absorption"] == "gegen"],
                        [t for t in mb if t["filter"]["absorption"] != "gegen"]))
    ml = [t for t in ts if "level" in t["filter"]]          # Einstiegs-Zone (seit 18.12.2026)
    if ml:
        fz.append(zeile("Einstieg vor altem Umkehrpunkt", [t for t in ml if t["filter"]["level"] == "ja"],
                        [t for t in ml if t["filter"]["level"] != "ja"]))
    ma = [t for t in ts if "abpraller" in t["filter"]]
    if ma:
        fz.append(zeile("Einstieg an Abprall-Zone (2+ Abpraller in 24 h)",
                        [t for t in ma if int(t["filter"]["abpraller"]) >= 2],
                        [t for t in ma if int(t["filter"]["abpraller"]) < 2]))
    if mv or mf:
        pass
    else:
        fz.append("Vola / Funding: werden ab dem nächsten Trade erfasst")
    z += ["", "🔍 Beobachtungs-Filter (blockieren nichts, seit Start)"] + fz
    # Trendfilter (seit 17.12.2026): blockierte Signale als Schatten-Trades -> hat der Filter Verlierer aussortiert?
    tf = []
    for x in lies("markt_trendfilter*.csv"):
        try:
            tf.append((float(x["r"]), x.get("blockiert_weil", "")))
        except (KeyError, ValueError):
            pass
    if tf:
        g = sum(1 for r, _ in tf if r > 0)
        z += ["", "🚧 Trendfilter (seit 17.12.): %d Signale blockiert – %d wären Gewinner, %d Verlierer, zusammen %s R"
              % (len(tf), g, len(tf) - g, zahl(sum(r for r, _ in tf), 1, vz=True)),
              "Plus = der Filter hat Gewinne verhindert, Minus = er hat Verluste erspart."]
    # Ziel-Schatten (seit 18.12.2026): Ziel knapp vor alten Umkehrpunkt / runde Zahl - besser als das echte Ziel?
    zs = []
    for x in lies("markt_ziel_schatten*.csv"):
        try:
            zs.append(x)
            float(x["r_echt"])
        except (KeyError, ValueError):
            zs.pop()
    if zs:
        echt = sum(float(x["r_echt"]) for x in zs)
        z += ["", "🎯 Ziel-Schatten (seit 18.12., ändert nichts): %d Trades, echt %s R" % (len(zs), zahl(echt, 1, vz=True))]
        for name, k in (("vor Umkehrpunkt", "umkehr"), ("vor runder Zahl", "rund"), ("beides", "beide")):
            s = sum(float(x["r_" + k]) for x in zs)
            n = sum(1 for x in zs if x["grund_" + k])
            z.append("%s: %s R (%s R ggü. echt, %d× Ziel vorgezogen)" % (name, zahl(s, 1, vz=True), zahl(s - echt, 1, vz=True), n))
    bs = []                                                  # Bounce-Schatten-Ausstieg L14 (seit 19.12.2026)
    for x in lies("markt_bounce_schatten*.csv"):
        try:
            bs.append((float(x["r_echt"]), float(x["r_bounce"]), x["bounce_ausstieg"] == "ja"))
        except (KeyError, ValueError):
            pass
    if bs:
        e_, b_ = sum(x[0] for x in bs), sum(x[1] for x in bs)
        z += ["", "🔄 Bounce-Ausstieg L14 (seit 19.12., ändert nichts): %d Trades, %d× ausgelöst" % (
                  len(bs), sum(1 for x in bs if x[2])),
              "Echt: %s R | mit L14-Ausstieg: %s R (%s R)" % (zahl(e_, 1, vz=True), zahl(b_, 1, vz=True), zahl(b_ - e_, 1, vz=True))]
    # Retest-Schatten (seit 18.12.2026): sofort einsteigen vs. auf Ruecksetzer warten (1/3 R) vs. nur an Zonen warten
    echt_r = {}
    for x in lies("markt_journal*.csv"):
        try:
            echt_r[x["einstieg"]] = float(x["r"])
        except (KeyError, ValueError):
            pass
    rt, rv = [], []
    for x in lies("markt_retest_schatten*.csv"):
        try:
            if x["einstieg"] in echt_r:
                rt.append((echt_r[x["einstieg"]], float(x["r_retest"]), x.get("gefuellt") == "ja",
                           x.get("level") == "ja" or (x.get("abpraller") or "0").isdigit() and int(x["abpraller"]) >= 2))
            if x.get("gefuellt") == "ja" and x.get("vol_ruecksetzer"):
                rv.append((float(x["vol_ruecksetzer"]), float(x["r_retest"])))
        except (KeyError, ValueError):
            pass
    if rt:
        sofort = sum(e for e, _, _, _ in rt)
        immer = sum(r for _, r, _, _ in rt)
        zone = sum(r if zn else e for e, r, _, zn in rt)
        z += ["", "🔁 Retest-Schatten (seit 18.12., ändert nichts): %d Signale, Retest kam %d×" % (
                  len(rt), sum(1 for _, _, g, _ in rt if g)),
              "Sofort einsteigen (echt): %s R" % zahl(sofort, 1, vz=True),
              "Immer auf Retest warten: %s R" % zahl(immer, 1, vz=True),
              "Nur an Abprall-Zone warten, sonst sofort: %s R (%d× Zone)" % (
                  zahl(zone, 1, vz=True), sum(1 for *_, zn in rt if zn))]
    if rv:                                           # Volumen im Ruecksetzer (nur gefuellte Retests)
        def vk(x):
            return "%d Tr., %d Gew., %s R" % (len(x), sum(1 for _, r in x if r > 0), zahl(sum(r for _, r in x), 1, vz=True)) if x else "–"
        z.append("Rücksetzer leise (< 0,8× Vol.): %s | laut (> 1,2×): %s" % (
            vk([v for v in rv if v[0] < 0.8]), vk([v for v in rv if v[0] > 1.2])))
    ss = lies("markt_stop_schatten*.csv")                    # Stop-Abstand-Schatten (seit 19.12.2026)
    if ss:
        z += ["", "📏 Stop-Abstand (Schatten seit 19.12., ändert nichts): %d Signale" % len(ss),
              "Stop ATR / Ziel R: Trefferquote, Summe"]
        for k in sorted(c[2:] for c in ss[0].keys() if c.startswith("r_")):
            try:
                rs = [float(x["r_" + k]) for x in ss]
            except (KeyError, ValueError):
                continue
            z.append("%s%s: %d %%, %s R" % (k.replace(".", ","), " (echt)" if k == "1.5/2.0" else "",
                                            round(100 * sum(1 for r in rs if r > 0) / len(rs)), zahl(sum(rs), 1, vz=True)))
    tz = lies("markt_teil_schatten*.csv")                    # Teilverkauf-Schatten (seit 21.12.2026)
    if tz:
        z += ["", "✂️ Teilverkäufe (Schatten seit 21.12., ändert nichts): %d Trades" % len(tz)]
        for k, n in (("halb", "½ bei 1R + ½ bei 2R (echt)"), ("drittel", "⅓ bei 0,7 / 1,4 / 2R"), ("ganz", "alles bei 2R")):
            try:
                rs = [float(x["r_" + k]) for x in tz]
            except (KeyError, ValueError):
                continue
            z.append("%s: %s R, %d %% im Plus" % (n, zahl(sum(rs), 1, vz=True), round(100 * sum(1 for r in rs if r > 0) / len(rs))))
    fz = lies("markt_frueh_schatten*.csv")                   # Frueh-Schatten (seit 24.12.2026)
    if fz:
        z += ["", "⏩ Früh-Einstieg ab Score 3 + Perps + Liquidations-Treibstoff (Schatten seit 24.12., ohne Trendfilter): %d" % len(fz),
              "Stop 1,5 ATR, Ergebnis in R nach Kosten"]
        for k, n in (("1.0", "Ziel 1 R"), ("1.5", "Ziel 1,5 R"), ("2.0", "Ziel 2 R")):
            rs = [float(x["r_" + k]) for x in fz if x.get("r_" + k) not in (None, "")]
            if rs:
                z.append("  %s: %s R, %d %% im Plus" % (n, zahl(sum(rs), 1, vz=True), round(100 * sum(1 for r in rs if r > 0) / len(rs))))
    f2 = lies("markt_frueh2_schatten*.csv")                  # Frueh-Schatten Variante 2 (seit 24.12.2026)
    if f2:
        z += ["", "⏩ Früh-Einstieg ab Score 3, nur wenn der Kurs in 6 h noch < 1 R gelaufen ist (Schatten seit 24.12.): %d" % len(f2),
              "Stop 1,5 ATR, Ergebnis in R nach Kosten"]
        for k, n in (("1.0", "Ziel 1 R"), ("1.5", "Ziel 1,5 R"), ("2.0", "Ziel 2 R")):
            rs = [float(x["r_" + k]) for x in f2 if x.get("r_" + k) not in (None, "")]
            if rs:
                z.append("  %s: %s R, %d %% im Plus" % (n, zahl(sum(rs), 1, vz=True), round(100 * sum(1 for r in rs if r > 0) / len(rs))))
    zz = lies("markt_zwischen_schatten*.csv")                # Zwischenzone-Schatten (seit 24.12.2026)
    if zz:
        z += ["", "〰️ Seitwärts-Zwischenzone (Chop 40–55, sonst voller Trend) mit halbem Risiko (Schatten seit 24.12.): %d" % len(zz),
              "Stop 1,5 ATR; Konto-Wirkung = halbes R nach Kosten"]
        for k, n in (("1.0", "Ziel 1 R"), ("1.5", "Ziel 1,5 R"), ("2.0", "Ziel 2 R")):
            rs = [float(x["r_" + k]) for x in zz if x.get("r_" + k) not in (None, "")]
            if rs:
                z.append("  %s: %s R voll / %s R bei halbem Risiko, %d %% im Plus" % (
                    n, zahl(sum(rs), 1, vz=True), zahl(sum(rs) / 2, 1, vz=True), round(100 * sum(1 for r in rs if r > 0) / len(rs))))
    wz = lies("markt_wende_schatten*.csv")                   # Wende-Schatten (seit 24.12.2026)
    if wz:
        z += ["", "🔄 Wende-Signal: Score ±5, 4H + Tagestrend dafür, 84-Tage-Trend noch dagegen (Schatten seit 24.12.): %d" % len(wz),
              "Stop 1,5 ATR, Ergebnis in R nach Kosten"]
        for k, n in (("1.0", "Ziel 1 R"), ("1.5", "Ziel 1,5 R"), ("2.0", "Ziel 2 R")):
            rs = [float(x["r_" + k]) for x in wz if x.get("r_" + k) not in (None, "")]
            if rs:
                z.append("  %s: %s R, %d %% im Plus" % (n, zahl(sum(rs), 1, vz=True), round(100 * sum(1 for r in rs if r > 0) / len(rs))))
    nz = lies("markt_nachlegen_schatten*.csv")               # Nachlegen-Schatten (seit 23.12.2026)
    if nz:
        z += ["", "➕ Nachlegen nach Teilgewinn (Schatten seit 23.12., ändert nichts): %d Nachkäufe" % len(nz),
              "Stop 0,5 R, Ergebnis in R des Nachkaufs nach Kosten"]
        for art, titel in (("signal", "neues Signal mit vollem Trend"), ("spot_perp", "Spot + Perps einig (auch gegen 4H)")):
            na = [x for x in nz if x.get("art", "signal") == art]
            if not na:
                continue
            z.append("%s: %d" % (titel, len(na)))
            for k, n in (("0.5/0.5", "Ziel 0,5 R (CRV 1:1)"), ("0.5/1", "Ziel 1 R (CRV 1:2)"), ("0.5/rest", "bis Restziel")):
                rs = [float(x["r_" + k]) for x in na if x.get("r_" + k) not in (None, "")]
                if rs:
                    z.append("  %s: %s R, %d %% im Plus" % (n, zahl(sum(rs), 1, vz=True),
                                                            round(100 * sum(1 for r in rs if r > 0) / len(rs))))
    hs, ws = [], []                                          # Haufen-/Wand-Stop-Schatten (seit 21.12.2026)
    for x in lies("markt_haufen_schatten*.csv"):
        try:
            hs.append((float(x["r_echt"]), float(x["r_haufen"]), x["verschoben"] == "ja"))
            if x.get("r_wand") not in (None, ""):
                ws.append((float(x["r_echt"]), float(x["r_wand"]), x.get("wand_verschoben") == "ja"))
        except (KeyError, ValueError):
            pass
    if hs:
        vs = [x for x in hs if x[2]]
        z += ["", "🧱 Stop hinter Stop-Haufen (Schatten seit 21.12., ändert nichts): %d Trades, %d× Stop verschoben" % (
            len(hs), len(vs))]
        if vs:
            z.append("Bei verschobenen: echter Stop %s R (%d Gew.) | hinter Haufen %s R (%d Gew.)" % (
                zahl(sum(x[0] for x in vs), 1, vz=True), sum(1 for x in vs if x[0] > 0),
                zahl(sum(x[1] for x in vs), 1, vz=True), sum(1 for x in vs if x[1] > 0)))
        vw = [x for x in ws if x[2]]
        if vw:
            z.append("Stop hinter Gegen-Wand (%d× verschoben): echter Stop %s R | hinter Wand %s R" % (
                len(vw), zahl(sum(x[0] for x in vw), 1, vz=True), zahl(sum(x[1] for x in vw), 1, vz=True)))
    verpasst = sum(1 for t in ts if t["verpasst"])
    if verpasst:
        z += ["", "🎯 %d Stop(s), obwohl der Kurs schon über 1,5 R im Plus war" % verpasst]
    if nA < WENIG:
        z += ["", "ℹ️ Erst %d Trades – das ist noch Zufall. Aussagekräftig ab ca. %d. Regeln bleiben unverändert." % (nA, WENIG)]
    else:
        z += ["", "ℹ️ Regeln bleiben unverändert – Änderungen nur nach deiner Entscheidung."]
    return "\n".join(z)


def main(test=False):
    jetzt = datetime.now(BERLIN)
    try:
        with open(os.path.join(DATEN, "markt_state.json"), encoding="utf-8") as f:
            bilanz = json.load(f).get("hl2_bilanz") or []
    except (FileNotFoundError, ValueError):
        bilanz = []
    msg = nachricht(jetzt, trades(jetzt), bilanz)
    if test:
        print(msg)
    else:
        telegram(msg)


if __name__ == "__main__":
    main(test=bool(sys.argv[1:] and sys.argv[1] == "test"))
