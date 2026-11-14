"""
Schattenmodus (Forward-Test ohne Echtgeld) -> Journal-CSV + Telegram

A) USD/JPY Montag-Long:  jeden Montag 07:00 UTC (8 Uhr Berlin im Winter) kaufen, 22:00 UTC verkaufen.
B) USD/JPY Momentum:     jeden Freitag nach Tagesschluss: Kurs hoeher als vor 60 Handelstagen -> Long,
                         sonst Short. Wechsel am Montag 07:00 UTC. Position laeuft durchgehend (Swap zaehlt).
   A und B: 0,1 Lot (10.000 USD), 1,5 Pips Spread je Trade.
C) BTC Momentum:         jeden Freitag 22:00 UTC: Kurs hoeher als vor 12 Wochen (84 Tagen) -> Long, sonst Short.
                         Wechsel sofort zu diesem Kurs. 0,1 BTC, 40 $ Spread, CFD-Swap taeglich (7 Tage/Woche).

Das Journal wird bei jedem Lauf aus den Kursdaten seit SCHATTEN_START neu berechnet
(kein Speicher noetig) und als schatten_journal.csv ins Repo geschrieben.
Telegram: Montags (Ergebnis Montag-Trade) und freitags (Wochenbilanz + Momentum-Richtungen).
"""
import os
import numpy as np
import pandas as pd
from eurgbp_signal import daily_from_hourly, sende

START = pd.Timestamp(os.environ.get("SCHATTEN_START", "2026-11-09"), tz="UTC")
QTY, PIP, SPREAD_PIPS, LOOKBACK = 10000, 0.01, 1.5, 60
# Swap pro Jahr in % vom Nominalwert - BlackBull-Werte vom 06.11.2026
# USDJPY: Long +7,04 / Short -15,95 Punkte pro Lot und Nacht (= ca. +1,6 % / -3,7 % p.a.)
SWAP_LONG_PCT = float(os.environ.get("SWAP_LONG_PCT", "1.6"))
SWAP_SHORT_PCT = float(os.environ.get("SWAP_SHORT_PCT", "-3.7"))
BTC_QTY, BTC_SPREAD, BTC_LOOKBACK_TAGE = 0.1, 40.0, 84
# BTCUSD: Long -15,4 % / Short -6,6 % p.a. auf den aktuellen Preis, jeden Tag
BTC_SWAP_LONG_PCT = float(os.environ.get("BTC_SWAP_LONG_PCT", "-15.4"))
BTC_SWAP_SHORT_PCT = float(os.environ.get("BTC_SWAP_SHORT_PCT", "-6.6"))
JOURNAL = "schatten_journal.csv"


def lade(symbol, period="730d"):   # 1h-Daten bei Yahoo max. 730 Tage
    import yfinance as yf
    df = yf.download(symbol, period=period, interval="1h", progress=False, auto_adjust=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c"})[["o", "h", "l", "c"]].dropna()
    df.index = df.index.tz_convert("UTC") if df.index.tz else df.index.tz_localize("UTC")
    return df.sort_index()


def kurs_ab(h, ts, toleranz_h=2):
    """Eroeffnungskurs der ersten Stundenkerze ab ts."""
    i = h.index.searchsorted(ts)
    if i >= len(h) or h.index[i] - ts > pd.Timedelta(hours=toleranz_h):
        return None, None
    return h.index[i], float(h["o"].iloc[i])


def kurs_bis(h, ts):
    """Schlusskurs der letzten Stundenkerze, die vor ts beginnt (= Kurs um ts)."""
    i = h.index.searchsorted(ts) - 1
    if i < 0 or ts - h.index[i] > pd.Timedelta(hours=2):
        return None, None
    return ts, float(h["c"].iloc[i])


def rollovers(t0, t1):
    """Swap-Naechte zwischen t0 und t1 (Rollover 17:00 New York, Mittwoch dreifach)."""
    n, d = 0, t0.tz_convert("America/New_York").normalize()
    while d <= t1.tz_convert("America/New_York"):
        r = d + pd.Timedelta(hours=17)
        if t0 < r.tz_convert("UTC") < t1 and r.weekday() < 5:   # Ausstieg genau zum Rollover = vorher
            n += 3 if r.weekday() == 2 else 1
        d += pd.Timedelta(days=1)
    return n


def zeile(strat, richtung, te, pe, tx, px, bewegung, naechte, eur, status, nd=3):
    return {"strategie": strat, "richtung": "Long" if richtung > 0 else "Short",
            "einstieg_zeit": te.strftime("%Y-%m-%d %H:%M UTC"), "einstieg_kurs": round(pe, nd),
            "ausstieg_zeit": tx.strftime("%Y-%m-%d %H:%M UTC"), "ausstieg_kurs": round(px, nd),
            "pips": round(bewegung, 1), "swap_naechte": naechte, "ergebnis_eur": round(eur, 2), "status": status}


def bewerte(strat, richtung, te, pe, tx, px, eurjpy, status):
    pips = richtung * (px - pe) / PIP - SPREAD_PIPS
    jpy = pips * PIP * QTY
    naechte = rollovers(te, tx)
    rate = SWAP_LONG_PCT if richtung > 0 else SWAP_SHORT_PCT
    swap_jpy = QTY * rate / 100 * naechte / 365 * px          # USD-Nominal -> JPY
    return zeile(strat, richtung, te, pe, tx, px, pips, naechte, (jpy + swap_jpy) / eurjpy, status)


def bewerte_btc(richtung, te, pe, tx, px, eurusd, status):
    dollar = richtung * (px - pe) - BTC_SPREAD                 # Bewegung je 1 BTC nach Spread
    tage = int((tx - te) / pd.Timedelta(days=1))               # Krypto: Swap jeden Tag
    rate = BTC_SWAP_LONG_PCT if richtung > 0 else BTC_SWAP_SHORT_PCT
    usd = dollar * BTC_QTY + BTC_QTY * pe * rate / 100 * tage / 365
    return zeile("BTC-Momentum", richtung, te, pe, tx, px, dollar, tage, usd / eurusd, status, nd=0)


def montag_long(h, now, eurjpy):
    rows = []
    for tag in pd.date_range(START.normalize(), now, freq="W-MON"):
        ein, aus = tag + pd.Timedelta(hours=7), tag + pd.Timedelta(hours=22)
        if aus > now:
            continue
        te, pe = kurs_ab(h, ein)
        tx, px = kurs_bis(h, aus)
        if pe is None or px is None:      # Feiertag / fehlende Daten
            continue
        rows.append(bewerte("Montag-Long", 1, te, pe, tx, px, eurjpy, "geschlossen"))
    return rows


def momentum(h, d, now, eurjpy):
    c = d["c"].to_numpy(); tage = pd.to_datetime(d.index)
    rows, pos, offen, plan = [], 0, None, None
    for k in range(LOOKBACK, len(d)):
        if tage[k].weekday() != 4:        # nur Freitagsschluss
            continue
        ziel = 1 if c[k] > c[k - LOOKBACK] else -1
        ausf = pd.Timestamp(tage[k]).tz_localize("UTC") + pd.Timedelta(days=3, hours=7)   # Montag 07 UTC
        if ausf < START:
            continue
        if ausf > now:                    # Entscheidung steht, Ausfuehrung kommt noch
            plan = ziel
            continue
        if ziel == pos:
            continue
        te, pe = kurs_ab(h, ausf, toleranz_h=72)
        if pe is None:
            continue
        if offen:
            rows.append(bewerte("Momentum", offen[0], offen[1], offen[2], te, pe, eurjpy, "geschlossen"))
        pos, offen = ziel, (ziel, te, pe)
    if offen:                             # offene Position zum letzten Kurs bewerten
        tx, px = h.index[-1], float(h["c"].iloc[-1])
        rows.append(bewerte("Momentum", offen[0], offen[1], offen[2], tx, px, eurjpy, "offen"))
    return rows, pos, plan


def btc_momentum(hb, now, eurusd):
    rows, pos, offen, gewechselt_um = [], 0, None, None
    for fr in pd.date_range(START.normalize(), now, freq="W-FRI"):
        t = fr + pd.Timedelta(hours=22)
        if t > now:
            continue
        _, p = kurs_bis(hb, t)
        _, p0 = kurs_bis(hb, t - pd.Timedelta(days=BTC_LOOKBACK_TAGE))
        if p is None or p0 is None:
            continue
        ziel = 1 if p > p0 else -1
        if ziel == pos:
            continue
        if offen:
            rows.append(bewerte_btc(offen[0], offen[1], offen[2], t, p, eurusd, "geschlossen"))
        pos, offen, gewechselt_um = ziel, (ziel, t, p), t
    if offen:
        tx, px = hb.index[-1], float(hb["c"].iloc[-1])
        rows.append(bewerte_btc(offen[0], offen[1], offen[2], tx, px, eurusd, "offen"))
    return rows, pos, gewechselt_um


TAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
NAMEN = {"Montag-Long": "USD/JPY Montag-Long", "Momentum": "USD/JPY Momentum", "BTC-Momentum": "BTC Momentum"}


def de_zeit(ts):
    """UTC-Zeitpunkt -> 'Mo 16.11. 08:00' in Berliner Zeit."""
    b = pd.Timestamp(ts).tz_convert("Europe/Berlin")
    return f"{TAGE[b.weekday()]} {b:%d.%m. %H:%M}"


def de_eur(x):
    return f"{x:+,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def de_zahl(x, nd):
    s = f"{x:,.{nd}f}"                       # 1,234.5 -> 1.234,5
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def utc(s):
    return pd.Timestamp(s.replace(" UTC", ""), tz="UTC")


def naechster(now, wochentag, stunde_utc):
    """Naechster Zeitpunkt (UTC) am Wochentag (0=Mo) um stunde_utc, der nach now liegt."""
    t = now.normalize() + pd.Timedelta(hours=stunde_utc)
    t += pd.Timedelta(days=(wochentag - t.weekday()) % 7)
    return t if t > now else t + pd.Timedelta(days=7)


def offen_text(j, strat, ausblick):
    x = j[(j.strategie == strat) & (j.status == "offen")]
    if x.empty:
        return None
    r = x.iloc[-1]
    btc = strat.startswith("BTC")
    kurs = f"{de_zahl(r.einstieg_kurs, 0)} $" if btc else de_zahl(r.einstieg_kurs, 3)
    beweg = f"{de_zahl(r.pips, 0)} $ je BTC" if btc else f"{de_zahl(r.pips, 1)} Pips"
    if not beweg.startswith("-"):
        beweg = "+" + beweg
    art = "Buchgewinn" if r.ergebnis_eur >= 0 else "Buchverlust"
    return (f"• {NAMEN[strat]}: {r.richtung.upper()} seit {de_zeit(utc(r.einstieg_zeit))} zu {kurs}\n"
            f"   jetzt {beweg} / {de_eur(r.ergebnis_eur)} ({art}, noch nicht fest)\n"
            f"   ➡️ {ausblick}")


def fest_text(j, strat):
    g = j[(j.strategie == strat) & (j.status == "geschlossen")]
    if g.empty:
        return f"• {NAMEN[strat]}: noch kein Trade abgeschlossen"
    gew = int((g.ergebnis_eur > 0).sum())
    return f"• {NAMEN[strat]}: {len(g)} Trade{'' if len(g) == 1 else 's'}, {gew} Gewinner, {de_eur(g.ergebnis_eur.sum())}"


def main(now=None):
    now = now if now is not None else pd.Timestamp.now(tz="UTC")
    h = lade("JPY=X")                               # Yahoo-Symbol fuer USD/JPY
    hb = lade("BTC-USD")
    eurjpy = float(lade("EURJPY=X", "5d")["c"].iloc[-1])
    eurusd = float(lade("EURUSD=X", "5d")["c"].iloc[-1])
    d = daily_from_hourly(h, now)
    m_rows = montag_long(h, now, eurjpy)
    mo_rows, pos, plan = momentum(h, d, now, eurjpy)
    b_rows, bpos, bwechsel = btc_momentum(hb, now, eurusd)
    cols = ["strategie", "richtung", "einstieg_zeit", "einstieg_kurs", "ausstieg_zeit", "ausstieg_kurs",
            "pips", "swap_naechte", "ergebnis_eur", "status"]
    j = pd.DataFrame(m_rows + mo_rows + b_rows, columns=cols)
    j.to_csv(JOURNAL, index=False)

    tag_ny = now.tz_convert("America/New_York").weekday()   # robust gegen verspaetete Laeufe
    immer = os.environ.get("SCHATTEN_IMMER", "0") == "1"
    montag_heute = (tag_ny == 0 or immer) and m_rows and m_rows[-1]["ausstieg_zeit"][:10] == now.strftime("%Y-%m-%d")
    if not (montag_heute or tag_ny == 4 or immer):
        print("Kein Versandtag. Journal aktualisiert:", len(j), "Zeilen")
        return

    richt = {1: "Long", -1: "Short", 0: "keine Position"}
    naechste_pruefung = naechster(now, 4, 22)                 # Freitag 22 UTC = Forex-Wochenschluss
    montag_8 = naechster(now, 0, 7)

    # Ausblick USD/JPY Momentum
    if plan is not None and plan != pos:
        alt = f"{richt[pos]} schließen, " if pos else ""
        mo_aus = f"{de_zeit(montag_8)}: {alt}{richt[plan]} eröffnen (Wechsel)"
    elif plan is not None:
        mo_aus = f"bleibt {richt[pos]}. Nächste Prüfung {de_zeit(naechste_pruefung)}"
    else:
        mo_aus = f"Nächste Prüfung {de_zeit(naechste_pruefung)}"
    # Ausblick BTC
    neu = bwechsel is not None and now - bwechsel < pd.Timedelta(hours=24)
    btc_aus = ("Neu eröffnet. " if neu else "") + f"Nächste Prüfung {de_zeit(naechste_pruefung)}"

    t = [f"👻 Schatten-Test (kein Echtgeld) – Stand {de_zeit(now)}", ""]
    if montag_heute:
        r = m_rows[-1]
        t += ["✅ HEUTE GESCHLOSSEN",
              f"• USD/JPY Montag-Long: {de_zahl(r['einstieg_kurs'], 3)} → {de_zahl(r['ausstieg_kurs'], 3)}"
              f" = {r['pips']:+.1f} Pips / {de_eur(r['ergebnis_eur'])}".replace(".", ","), ""]

    offen = [x for x in (offen_text(j, "Momentum", mo_aus), offen_text(j, "BTC-Momentum", btc_aus)) if x]
    t.append("📌 OFFENE POSITIONEN")
    t += offen if offen else ["• keine"]
    t += ["", "📅 ALS NÄCHSTES",
          f"• USD/JPY Montag-Long: {de_zeit(montag_8)} kaufen, 23:00 verkaufen"]
    if pos == 0 and plan:                                     # noch nichts offen, aber Einstieg geplant
        t.append(f"• USD/JPY Momentum: {mo_aus}")
    t += ["", "📊 FESTE ERGEBNISSE (nur abgeschlossene Trades)",
          fest_text(j, "Montag-Long"), fest_text(j, "Momentum"), fest_text(j, "BTC-Momentum")]
    sende("\n".join(t))


if __name__ == "__main__":
    main()
