"""
Hyperliquid-Ausfuehrung fuer den Markt-Bot (seit 07.12.2026, Wunsch Noman: Signale automatisch handeln).

Handelt NUR in einer eigenen, getrennten Wallet, damit der BTC-Momentum-Bot (hl_btc_bot.py, Secrets
HL_SECRET_KEY / HL_ACCOUNT_ADDRESS) ungestoert weiterlaeuft. Bei Hyperliquid gibt es pro Konto und Coin nur
eine Position - deshalb zwingend ein anderes Konto.

Ablauf:
  - Neues Signal vom Markt-Bot (KAUFEN/VERKAUFEN) und keine Position in der Wallet:
    Market-Order, danach als Trigger-Orders (reduce-only) direkt bei Hyperliquid:
    Stop (Papier-Trade-Stop, 1,5 x ATR), Teilgewinn: Haelfte bei 1R, Rest beim Papier-Ziel (2R).
  - Jeder Lauf: fehlende Orders nachsetzen; nach dem Teilgewinn Stop der Restposition auf den Einstieg
    (Wunsch Noman 07.12.); Position weg -> Rest-Orders loeschen.
  - Telegram (Wunsch Noman 07.12.): beim Eroeffnen Groesse/Einsatz/Stop/Ziele, beim Teilgewinn und beim
    Schliessen das Ergebnis in $ und der Kontostand.
  - Groesse: Verlust bis zum Stop = aktuelles Risiko, hoechstens 90 % von Hebel x Kontowert.
  - Risiko waechst mit dem Konto wie beim Gold-Bot (Wunsch Noman 07.12.: mehr Geld = groessere Position,
    weniger Geld = kleinere): Risiko pro Trade = HL2_RISIKO_PCT (5 %, seit 11.12.2026 auf Nomans Wunsch, vorher 10 %) vom aktuellen Kontowert.
    Optional HL2_STUFE_USD > 0: nach Gewinn + Stufe, nach Verlust - Stufe obendrauf (Standard 0 = aus).

Umgebungsvariablen (GitHub-Secrets/Variablen):
  HL2_SECRET_KEY       privater Schluessel einer API-Wallet der NEUEN Wallet (darf nur handeln, nicht abheben)
  HL2_ACCOUNT_ADDRESS  Adresse der NEUEN Wallet (0x...), nicht die der API-Wallet
  HL2_NETZ             mainnet (Standard) oder testnet
  HL2_RISIKO_PCT       % vom Kontowert, den ein Stop kosten darf, Standard 5
  HL2_STUFE_USD        optionaler Zuschlag nach Gewinn / Abschlag nach Verlust, Standard 0 (aus)
  HL2_HEBEL            Hebel (cross), Standard 10, zugleich Deckel fuer die Positionsgroesse
  HL2_TROCKEN          1 = nichts senden, nur anzeigen
Fehlen Schluessel/Adresse, ruht die Ausfuehrung (Markt-Bot laeuft normal weiter).
"""
import math
import os
import time

COIN = "BTC"
NETZ = os.environ.get("HL2_NETZ", "mainnet").strip().lower() or "mainnet"
RISIKO_PCT = float(os.environ.get("HL2_RISIKO_PCT", "5") or 5)
STUFE_USD = float(os.environ.get("HL2_STUFE_USD", "0") or 0)
HEBEL = int(os.environ.get("HL2_HEBEL", "10") or 10)
TROCKEN = os.environ.get("HL2_TROCKEN", "0") == "1"
SLIPPAGE = 0.01
TRIGGER_LIMIT = 0.10            # schlechtester Fuellkurs 10 % hinter dem Trigger (wirkt wie Market)


def zahl(x, nk=0, vz=False):
    """Deutsche Schreibweise: 49756 -> '49.756', 8.02 -> '8,02' (Wunsch Noman 10.12.: Tausenderpunkt in Telegram)."""
    s = format(x, ("+" if vz else "") + ",." + str(nk) + "f")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def usd(x, nk=0, vz=False):
    return zahl(x, nk, vz) + " $"


_EURUSD = []


def eurusd():
    """EUR/USD-Kurs (Yahoo, Ersatz Frankfurter/EZB), einmal pro Lauf. None, wenn beides nicht geht."""
    if _EURUSD:
        return _EURUSD[0]
    import json
    import urllib.request
    kurs = None
    for url in ("https://query1.finance.yahoo.com/v8/finance/chart/EURUSD=X?interval=1d&range=5d",
                "https://api.frankfurter.app/latest?from=EUR&to=USD"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as f:
                d = json.loads(f.read().decode("utf-8"))
            kurs = (d["chart"]["result"][0]["meta"]["regularMarketPrice"] if "chart" in d else d["rates"]["USD"])
            if kurs and 0.5 < float(kurs) < 2:
                kurs = float(kurs)
                break
            kurs = None
        except Exception:
            kurs = None
    _EURUSD.append(kurs)
    return kurs


def geld(x, nk=0, vz=False):
    """Geldbetrag in $ und ungefaehr in EUR (seit 14.12.2026, Wunsch Noman), z. B. '+14,38 $ (≈ +12,25 €)'."""
    k = eurusd()
    return usd(x, nk, vz) + ("" if not k else " / %s €" % zahl(x / k, nk, vz))   # ohne Klammer (15.12.: doppelte Klammern unschoen)


def aktiv():
    return bool(os.environ.get("HL2_SECRET_KEY", "").strip() and os.environ.get("HL2_ACCOUNT_ADDRESS", "").strip())


def px(x):
    return float(int(round(x)))                 # BTC: ganze Dollar


def sz(x):
    return math.floor(abs(x) * 1e5 + 1e-6) / 1e5


def pruefe(resp, was):
    if not isinstance(resp, dict) or resp.get("status") != "ok":
        raise RuntimeError(f"{was}: {resp}")
    data = (resp.get("response") or {}).get("data") or {}
    for st in data.get("statuses", []):
        if isinstance(st, dict) and "error" in st:
            raise RuntimeError(f"{was}: {st['error']}")
    return resp


class Wallet:
    def __init__(self):
        from eth_account import Account
        from hyperliquid.exchange import Exchange
        from hyperliquid.info import Info
        from hyperliquid.utils import constants
        k = os.environ["HL2_SECRET_KEY"].strip().lower().removeprefix("0x")
        if len(k) != 64:
            raise RuntimeError("HL2_SECRET_KEY hat %d statt 64 Zeichen%s" % (
                len(k), " (das ist eine Adresse, nicht der private Schluessel)" if len(k) == 40 else ""))
        self.addr = os.environ["HL2_ACCOUNT_ADDRESS"].strip()
        if self.addr.lower() == (os.environ.get("HL_ACCOUNT_ADDRESS") or "").strip().lower():
            raise RuntimeError("HL2_ACCOUNT_ADDRESS ist dieselbe Wallet wie beim Momentum-Bot - bitte eine eigene Wallet nehmen")
        if NETZ not in ("mainnet", "testnet"):
            raise RuntimeError("HL2_NETZ muss mainnet oder testnet sein")
        url = constants.MAINNET_API_URL if NETZ == "mainnet" else constants.TESTNET_API_URL
        self.info = Info(url, skip_ws=True)
        self.ex = Exchange(Account.from_key("0x" + k), url, account_address=self.addr)

    def position(self):
        st = self.info.user_state(self.addr)
        for ap in st.get("assetPositions", []):
            p = ap.get("position", {})
            if p.get("coin") == COIN:
                return float(p.get("szi", 0)), float(p.get("entryPx") or 0)
        return 0.0, 0.0

    def konto(self):
        st = self.info.user_state(self.addr)
        wert = float(st.get("marginSummary", {}).get("accountValue", 0))
        try:                                    # Unified Account: freie Spot-USDC zaehlen als Sicherheit
            for b in self.info.spot_user_state(self.addr).get("balances", []):
                if b.get("coin") == "USDC":
                    wert += max(0.0, float(b.get("total", 0)) - float(b.get("hold", 0)))
        except Exception:
            pass
        return wert

    def trigger_orders(self):
        """Stop-/Ziel-Orders der Position. Seit 20.12.2026 liegen Ziele als ruhende reduce-only Limit-Orders im Buch
        (keine Trigger mehr) - sie werden hier wie 'Take Profit' mit triggerPx = Limitpreis gefuehrt, damit der
        restliche Code unveraendert bleibt."""
        out = []
        for o in self.info.frontend_open_orders(self.addr):
            if o.get("coin") != COIN:
                continue
            if o.get("isTrigger"):
                out.append(o)
            elif o.get("reduceOnly"):
                o = dict(o, orderType="Take Profit Limit (ruhend)", triggerPx=o.get("limitPx"))
                out.append(o)
        return out

    def kurs(self):
        return float(self.info.all_mids()[COIN])

    def ergebnis_seit(self, t):
        """Realisierter Gewinn/Verlust (inkl. Gebuehren) aller BTC-Fills seit t (Sekunden)."""
        summe = 0.0
        for f in self.info.user_fills(self.addr):
            if f.get("coin") == COIN and int(f.get("time", 0)) >= t * 1000 - 60000:
                summe += float(f.get("closedPnl") or 0) - float(f.get("fee") or 0)
        return summe

    def details_seit(self, t):
        """Seit 15.12.2026 (Wunsch Noman: genaue Betraege statt Schaetzung): Kursergebnis, Gebuehren und
        Funding aller BTC-Bewegungen seit t (Sekunden), direkt von Hyperliquid."""
        ab = int(t * 1000) - 60000
        kurs_pnl = gebuehr = 0.0
        for f in self.info.user_fills(self.addr):
            if f.get("coin") == COIN and int(f.get("time", 0)) >= ab:
                kurs_pnl += float(f.get("closedPnl") or 0)
                gebuehr += float(f.get("fee") or 0)
        funding = 0.0
        try:
            for x in self.info.user_funding_history(self.addr, ab) or []:
                d = x.get("delta", {})
                if d.get("coin") == COIN:
                    funding += float(d.get("usdc") or 0)
        except Exception:
            pass
        return {"kurs": kurs_pnl, "gebuehr": gebuehr, "funding": funding,
                "netto": kurs_pnl - gebuehr + funding}

    def eroeffnen(self, richtung, menge):
        pruefe(self.ex.update_leverage(HEBEL, COIN, is_cross=True), "Hebel setzen")
        return pruefe(self.ex.market_open(COIN, richtung > 0, sz(menge), None, SLIPPAGE), "Position eroeffnen")

    def trigger(self, richtung, menge, preis, art):
        """Stop ('sl') oder Ziel ('tp') fuer eine Position in Richtung richtung (reduce-only).
        Seit 20.12.2026 (Noman: Teilziel 45.984 nicht ausgefuehrt, obwohl der Docht bis 45.936 lief - Trigger
        reagieren auf den Mark-Preis): Ziele als ruhende Limit-Order (GTC) im Orderbuch -> gefuellt, sobald
        zu diesem Preis gehandelt wird, als Maker guenstiger. Der Stop bleibt Trigger + Market (sichere Ausfuehrung)."""
        kaufen = richtung < 0
        if art == "tp":
            return pruefe(self.ex.order(COIN, kaufen, sz(menge), px(preis), {"limit": {"tif": "Gtc"}}, reduce_only=True),
                          "Ziel setzen (Limit)")
        limit = preis * (1 + TRIGGER_LIMIT if kaufen else 1 - TRIGGER_LIMIT)
        typ = {"trigger": {"triggerPx": px(preis), "isMarket": True, "tpsl": art}}
        return pruefe(self.ex.order(COIN, kaufen, sz(menge), px(limit), typ, reduce_only=True),
                      "Stop setzen" if art == "sl" else "Ziel setzen")

    def storno(self, oid):
        return pruefe(self.ex.cancel(COIN, oid), "Order loeschen")


def risiko_jetzt(st, konto):
    """Risiko in $: Prozent vom aktuellen Kontowert (+ optionaler Gewinn-/Verlust-Zuschlag)."""
    r = konto * RISIKO_PCT / 100 + (float(st.get("hl2_zuschlag") or 0) if STUFE_USD > 0 else 0)
    return max(0.0, min(r, konto * 0.25)), False       # nie mehr als 25 % des Kontos auf einen Trade


GEB_SATZ = 0.00045             # Taker-Gebuehr Hyperliquid je Seite (Einstieg und Stop sind Market-Orders)
PUFFER_PCT = 0.0005            # Puffer fuer einen schlechteren Einstiegskurs als beim Rechnen (0,05 %, ca. 20-25 $)


def groesse(konto, kurs, sl, risiko=0.0, gedeckelt=False):
    """Seit 18.12.2026 (Wunsch Noman: 'Naechster Trade riskiert 36,52 $', beim Stop standen aber -38,90 $):
    Gebuehren fuer Ein- und Ausstieg und ein Puffer fuer den Ausfuehrungskurs sind schon in der Groesse drin,
    damit der echte Verlust beim Stop hoechstens das angezeigte Risiko ist (Funding nicht eingerechnet)."""
    abstand = abs(kurs - sl)
    pro_btc = abstand + kurs * PUFFER_PCT + (kurs + sl) * GEB_SATZ     # Verlust je BTC im schlechten Fall
    menge = risiko / pro_btc if abstand > 0 else 0
    deckel = 0.9 * HEBEL * konto / kurs
    if menge > deckel:
        return sz(deckel), "gedeckelt auf %dx Hebel (Risiko nur %.0f $)" % (HEBEL, sz(deckel) * abstand)
    return sz(menge), "%.0f $ Risiko (%.0f %% vom Konto)" % (risiko, risiko / konto * 100 if konto else 0)


def ausfuehren(sig, sl, tp, st, telegram, ziel_fn=None):
    """Neues Signal handeln. tp = urspruengliches 2R-Ziel; ziel_fn (markt_bot.ziel_vor_wand) zieht Ziele bei
    Bedarf vor eine echte Wand. Gibt (Log-Text, Telegram-Zusatz oder None) zurueck."""
    if not aktiv():
        return "Hyperliquid-Ausfuehrung ruht (HL2-Schluessel fehlen)", None
    try:
        w = Wallet()
        pos, _ = w.position()
        if abs(pos) > 0:
            return "Hyperliquid: Position schon offen (%+.5f BTC) - kein neuer Trade" % pos, None
        konto, kurs = w.konto(), w.kurs()
        if (sig == 1 and not sl < kurs < tp) or (sig == -1 and not tp < kurs < sl):
            return "Hyperliquid: Kurs %.0f liegt nicht mehr zwischen Stop %.0f und Ziel %.0f - kein Trade" % (kurs, sl, tp), None
        risiko, gedeckelt = risiko_jetzt(st, konto)
        menge, grund = groesse(konto, kurs, sl, risiko, gedeckelt)
        if menge * kurs < 22:                   # zwei Haelften muessen je >= 10 $ sein
            telegram("⚠️ BTC: Hyperliquid-Wallet zu klein (Kontowert %s) – Trade nicht ausgeführt" % usd(konto))
            return "Hyperliquid: Menge zu klein", None
        plan = "%s %.5f BTC (~%.0f $) bei ~%.0f, Stop %.0f, Ziel %.0f, %s, Konto %.0f $" % (
            "KAUF" if sig == 1 else "VERKAUF", menge, menge * kurs, kurs, sl, tp, grund, konto)
        if TROCKEN:
            return "Hyperliquid TROCKEN (nichts gesendet): " + plan, None
        w.eroeffnen(sig, menge)
        pos, ein = w.position()
        menge_ist = abs(pos) or menge
        ein = ein or kurs
        R = abs(ein - sl)
        tp1_orig = tp1 = ein + sig * R          # 1R
        tp_orig = tp
        if ziel_fn:                             # seit 10.12.: Ziele knapp vor echte Waende
            tp1, _ = ziel_fn(sig, kurs, tp1_orig, R)
            tp, _ = ziel_fn(sig, kurs, tp_orig, R)
        halb = sz(menge_ist / 2)
        w.trigger(sig, menge_ist, sl, "sl")
        w.trigger(sig, halb, tp1, "tp")
        w.trigger(sig, menge_ist - halb, tp, "tp")
        st["hl2"] = {"dir": sig, "sl": sl, "tp1": tp1, "tp": tp, "tp1_orig": tp1_orig, "tp_orig": tp_orig,
                     "menge": menge_ist, "ein": ein, "R": R, "t": time.time(), "risiko": risiko, "be": False}
        # seit 15.12.2026: genaue Betraege inkl. Gebuehren (echte Einstiegsgebuehr von Hyperliquid,
        # Ausstieg mit demselben Gebuehrensatz, weil Stop und Ziele Market-Orders sind)
        try:
            geb_ein = w.details_seit(st["hl2"]["t"] - 60)["gebuehr"]
        except Exception:
            geb_ein = 0.0
        satz = geb_ein / (menge_ist * ein) if geb_ein > 0 else 0.00045
        st["hl2"]["geb_ein"] = geb_ein
        einsatz = menge_ist * ein / HEBEL
        verlust = menge_ist * abs(ein - sl) + geb_ein + menge_ist * sl * satz
        g1 = halb * abs(tp1 - ein) - halb * (ein + tp1) * satz
        rest = menge_ist - halb
        g2 = rest * abs(tp - ein) - rest * (ein + tp) * satz
        vorgezogen = abs(tp - tp_orig) >= 10 or abs(tp1 - tp1_orig) >= 10
        # seit 23.12.2026 (Wunsch Noman): beim Teilgewinn auch zeigen, was die offene Haelfte dann schon bringt
        offen1 = rest * abs(tp1 - ein) - rest * ein * satz   # Buchgewinn der offenen Haelfte bei 1R (Einstiegsgebuehr anteilig)
        txt = ("Einstieg: %s\nStop: %s  (Verlust %s)\n\nTeilgewinn bei %s:\n"
               "  verkaufte Hälfte: %s (fest aufs Konto)\n  offene Hälfte: %s (läuft weiter)\n"
               "  Stand gesamt: %s\nZiel Rest: %s  (offene Hälfte %s)\n"
               "Alles erreicht: %s%s\n\n"
               "Menge: %s BTC (Wert %s)\nEinsatz: %s bei %dx\nGebühr Einstieg: %s\nKonto: %s\n\n"
               "Beträge netto inkl. Gebühren, ohne Funding. Der Stop ist eine Market-Order – "
               "der Ausführungskurs kann um wenige $ abweichen. Ziele liegen als Limit-Orders im Orderbuch." % (
                   usd(ein, 1), usd(sl), geld(-verlust, 2), usd(tp1), geld(g1, 2, vz=True),
                   geld(offen1, 2, vz=True), geld(g1 + offen1, 2, vz=True),
                   usd(tp), geld(g2, 2, vz=True), geld(g1 + g2, 2, vz=True),
                   "\n🎯 Ziel vor echte Wand vorgezogen" if vorgezogen else "",
                   zahl(menge_ist, 5), geld(menge_ist * ein, 2), geld(einsatz, 2), HEBEL, geld(geb_ein, 2),
                   geld(konto, 2)))
        return "Hyperliquid ausgefuehrt: " + plan + " | Einstieg %.0f, Teilgewinn %.0f" % (ein, tp1), txt
    except Exception as e:
        telegram("⚠️ BTC: Hyperliquid-Fehler beim Eröffnen – bitte prüfen (%s)" % str(e)[:150])
        return "Hyperliquid-Fehler: %s" % e, None


def pruefen(st, telegram, auswertung_fn=None):
    """Jeder Lauf: Schutz-Orders sicherstellen, Teilgewinn -> Stop auf Einstieg, nach Schliessen aufraeumen + melden."""
    if not aktiv():
        return ""
    try:
        w = Wallet()
        pos, ein = w.position()
        orders = w.trigger_orders()
        h = st.get("hl2")
        if abs(pos) == 0:
            for o in orders:
                if o.get("reduceOnly"):
                    w.storno(o["oid"])
            if not h:
                return "Hyperliquid: keine Position, Wallet %s...%s, Konto %.2f $ (%s)" % (
                    w.addr[:6], w.addr[-4:], w.konto(), NETZ)
            st["hl2"] = None
            konto = w.konto()
            d = w.details_seit(h["t"]) if h.get("t") else {"kurs": 0.0, "gebuehr": 0.0, "funding": 0.0, "netto": 0.0}
            pnl = d["netto"]                    # seit 15.12.2026 inkl. Funding
            if STUFE_USD > 0:
                z = float(st.get("hl2_zuschlag") or 0)
                st["hl2_zuschlag"] = z + STUFE_USD if pnl > 0 else max(0.0, z - STUFE_USD)
            st.setdefault("hl2_bilanz", []).append([round(time.time()), round(pnl, 2), round(konto, 2)])
            st["hl2_bilanz"] = st["hl2_bilanz"][-100:]
            gesamt = sum(x[1] for x in st["hl2_bilanz"])
            extra = ""
            if auswertung_fn and h.get("t"):            # seit 18.12.2026: kurze Trade-Auswertung anhaengen
                try:
                    extra = auswertung_fn(st, h["t"])
                except Exception as e:
                    print("Trade-Auswertung: %s: %s" % (type(e).__name__, str(e)[:100]))
            telegram(("🏁 BTC: Position geschlossen\nErgebnis: %s %s\n  Kurs: %s\n  Gebühren: %s\n  Funding: %s\n"
                     "Konto: %s\nSeit Start: %s\nNächster Trade riskiert: %s" % (
                geld(pnl, 2, vz=True), "✅" if pnl > 0 else "❌", geld(d["kurs"], 2, vz=True), geld(-d["gebuehr"], 2),
                geld(d["funding"], 2, vz=True), geld(konto, 2), geld(gesamt, 2, vz=True), geld(risiko_jetzt(st, konto)[0], 2)))
                     + ("\n🎯 Ziele %d× an Orderbuch-Wände angepasst" % h["anpassungen"] if h.get("anpassungen") else "")
                     + ("\n\n" + extra if extra else ""))
            return "Hyperliquid: Position geschlossen, Ergebnis %+.2f $, Konto %.0f $" % (pnl, konto)
        richtung = 1 if pos > 0 else -1
        if not h or h.get("dir") != richtung:
            # Position ohne Plan (z. B. von Hand eroeffnet): Notfall-Stop 2 % hinter dem Einstieg, kein Ziel
            h = {"dir": richtung, "sl": ein * (1 - 0.02 * richtung), "tp1": None, "tp": None,
                 "menge": abs(pos), "ein": ein, "be": True}
            st["hl2"] = h
        info = []
        stops = [o for o in orders if str(o.get("orderType", "")).startswith("Stop")]
        tps = [o for o in orders if str(o.get("orderType", "")).startswith("Take Profit")]
        if any(o.get("isTrigger") for o in tps) and h.get("tp"):   # seit 20.12.2026: alte Trigger-Ziele umstellen
            ziele_setzen(w, h, pos)
            orders = w.trigger_orders()
            tps = [o for o in orders if str(o.get("orderType", "")).startswith("Take Profit")]
            info.append("Ziele als ruhende Limit-Orders neu gesetzt")
        # Teilgewinn ausgefuehrt? (Restposition deutlich kleiner als die Startmenge) -> Stop auf Einstieg
        if not h.get("be") and abs(pos) < 0.75 * h["menge"]:
            for o in stops:
                w.storno(o["oid"])
            stops = []
            h["sl"], h["be"] = h["ein"], True
            st["hl2"] = h
            d = w.details_seit(h["t"]) if h.get("t") else {"kurs": 0.0, "gebuehr": 0.0, "funding": 0.0, "netto": 0.0}
            offen = abs(pos) * abs(h.get("tp1", h["ein"]) - h["ein"])   # Buchgewinn der offenen Haelfte (seit 23.12.)
            telegram("✅ BTC: Teilgewinn mitgenommen %s (verkaufte Hälfte, fest aufs Konto)\n"
                     "  offene Hälfte: ca. %s (läuft weiter bis %s)\n  Stand gesamt: ca. %s\n"
                     "  Kurs: %s\n  Gebühren bisher: %s\n  Funding bisher: %s\n"
                     "Stop der Restposition auf Einstieg %s – ab hier höchstens die Ausstiegsgebühr als Verlust" % (
                geld(d["netto"], 2, vz=True), geld(offen, 2, vz=True), usd(h.get("tp", 0)),
                geld(d["netto"] + offen, 2, vz=True),
                geld(d["kurs"], 2, vz=True), geld(-d["gebuehr"], 2),
                geld(d["funding"], 2, vz=True), usd(h["ein"], 1)))
            info.append("Teilgewinn, Stop auf Einstieg")
        if not stops:
            w.trigger(richtung, abs(pos), h["sl"], "sl"); info.append("Stop gesetzt %.0f" % h["sl"])
        if h.get("tp") and not tps:
            if not h.get("be") and h.get("tp1"):
                halb = sz(abs(pos) / 2)
                w.trigger(richtung, halb, h["tp1"], "tp")
                w.trigger(richtung, abs(pos) - halb, h["tp"], "tp")
                info.append("Ziele nachgesetzt %.0f / %.0f" % (h["tp1"], h["tp"]))
            else:
                w.trigger(richtung, abs(pos), h["tp"], "tp"); info.append("Ziel nachgesetzt %.0f" % h["tp"])
        st["hl2_fehler_gemeldet"] = False
        st["hl2_fehler_n"] = 0
        return "Hyperliquid: %s %.5f BTC ab %.0f%s | Orders: %s" % ("LONG" if pos > 0 else "SHORT", abs(pos), ein,
                                                      (", " + ", ".join(info)) if info else "",
                                                      "; ".join("%s %s %s" % (o.get("orderType"), o.get("triggerPx"),
                                                                                "T" if o.get("isTrigger") else "L")
                                                                for o in w.trigger_orders()))
    except Exception as e:
        # seit 14.12.2026 (Wunsch Noman): einzelne Aussetzer (z. B. 429 = zu viele Anfragen, GitHub teilt IPs)
        # nicht melden - Stop und Ziele liegen ohnehin bei Hyperliquid. Erst ab 3 Fehlern in Folge (~15 Min).
        st["hl2_fehler_n"] = int(st.get("hl2_fehler_n") or 0) + 1
        if st["hl2_fehler_n"] >= 3 and not st.get("hl2_fehler_gemeldet"):
            grund = ("Hyperliquid lässt gerade zu viele Anfragen nicht zu (429)" if str(e).startswith("(429")
                     else str(e)[:150])
            telegram("⚠️ BTC: Hyperliquid seit ~15 Min nicht erreichbar. Stop und Ziele liegen bei Hyperliquid und "
                     "bleiben aktiv – trotzdem bitte kurz Position prüfen.\nGrund: %s" % grund)
            st["hl2_fehler_gemeldet"] = True
        return "Hyperliquid-Pruefung Fehler: %s" % e


def ziele_setzen(w, h, pos):
    """Alle Ziel-Orders loeschen und nach Plan neu setzen (vor Teilgewinn: zwei Haelften, danach eine)."""
    richtung = 1 if pos > 0 else -1
    for o in w.trigger_orders():
        if str(o.get("orderType", "")).startswith("Take Profit"):
            w.storno(o["oid"])
    if not h.get("be") and h.get("tp1"):
        halb = sz(abs(pos) / 2)
        w.trigger(richtung, halb, h["tp1"], "tp")
        w.trigger(richtung, abs(pos) - halb, h["tp"], "tp")
    elif h.get("tp"):
        w.trigger(richtung, abs(pos), h["tp"], "tp")


WAND_WEG_BESTAETIGT = 7200     # Ziel erst zurueck auf Original, wenn die Wand 2 h am Stueck weg ist (seit 21.12.2026, vorher 30 Min)


def ziele_pruefen(st, kurs, ziel_fn, telegram):
    """Jeder Lauf nach der Wand-Messung (seit 10.12.2026, Wunsch Noman): steht jetzt eine echte Wand
    (>= 30 Min, >= 5 Mio $) hoechstens 0,3 R vor einem Ziel, Ziel-Order knapp davor legen. Ist die Wand wieder
    weg, kommt das urspruengliche Ziel zurueck. Ziele ruecken nie weiter weg als 1R / 2R."""
    h = st.get("hl2")
    if not aktiv() or not h or not h.get("tp"):
        return ""
    h.setdefault("tp_orig", h["tp"])
    # R gespeichert; bei aelteren Trades aus dem urspruenglichen 1R-Ziel bzw. 2R-Ziel (Stop steht evtl. schon auf Einstieg)
    R = h.get("R") or abs((h.get("tp1_orig") or h.get("tp1") or h["ein"]) - h["ein"]) or abs(h["tp_orig"] - h["ein"]) / 2
    if R <= 0:
        return ""
    if h.get("tp1"):
        h.setdefault("tp1_orig", h["tp1"])
    d = h["dir"]
    neu = {}
    jetzt = time.time()
    for feld in (("tp1",) if not h.get("be") and h.get("tp1") else ()) + ("tp",):
        ziel, warum = ziel_fn(d, kurs, h[feld + "_orig"], R)
        verschoben = abs(h[feld] - h[feld + "_orig"]) >= 10
        # seit 20.12.2026 (Wunsch Noman: nur bestaetigte Aenderungen melden, kein Hin und Her):
        if warum:
            h.pop(feld + "_weg_seit", None)
            if verschoben and abs(ziel - h[feld]) < 150:      # dieselbe Wand, nur eine Preisstufe gewandert -> lassen
                continue
        elif verschoben:
            seit = h.setdefault(feld + "_weg_seit", jetzt)     # Wand weg: erst nach 30 Min ohne Wand zurueck
            if jetzt - seit < WAND_WEG_BESTAETIGT:
                continue
            h.pop(feld + "_weg_seit", None)
        if abs(ziel - h[feld]) >= 10:
            neu[feld] = (ziel, warum)
    st["hl2"] = h
    if not neu:
        return ""
    try:
        w = Wallet()
        pos, _ = w.position()
        if abs(pos) == 0:
            return ""
        # seit 15.12.2026: liegt schon eine Ziel-Order auf (fast) diesem Preis, nichts neu setzen und nicht melden
        # (verhindert doppelte "Ziel angepasst"-Meldungen, z. B. wenn sich nur die Wandgroesse aendert)
        da = [float(o.get("triggerPx") or 0) for o in w.trigger_orders()
              if str(o.get("orderType", "")).startswith("Take Profit")]
        for feld in list(neu):
            if any(abs(neu[feld][0] - p) < 10 for p in da):
                h[feld] = neu.pop(feld)[0]
        if not neu:
            st["hl2"] = h
            return ""
        for feld, (ziel, _) in neu.items():
            h[feld] = ziel
        h["R"] = R
        st["hl2"] = h
        ziele_setzen(w, h, pos)
        txt = "\n".join("%s: %s%s" % ("Teilgewinn" if f == "tp1" else "Ziel", usd(z), ("  (vor %s)" % g) if g else "  (Wand weg, wieder Original)")
                         for f, (z, g) in neu.items())
        # seit 21.12.2026 (Wunsch Noman: zu viele 'Ziel angepasst'-Meldungen): kein Telegram mehr, nur zaehlen;
        # die Zahl steht in der Meldung 'Position geschlossen'
        h["anpassungen"] = int(h.get("anpassungen") or 0) + 1
        st["hl2"] = h
        return "Hyperliquid: " + txt.replace("\n", " | ")
    except Exception as e:
        return "Hyperliquid Ziel-Anpassung Fehler: %s" % e
