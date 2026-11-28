# Claude-Log Gold-Forschung

## Zur Entscheidung (Noman)
- **IBS-Signal trifft das Zeitfenster nicht (Woche 23.–27.11.2026):** GitHub startet von den 9 geplanten Läufen pro Tag nur 2–3, und zwar 6–7 h zu spät (02:07–03:47 UTC = 21:07–22:47 New York). An KEINEM regulären Handelstag (Di 24., Mi 25., Fr 27. halber Tag) lag ein geplanter Lauf in 15:45–16:40 NY → alle mit „Ausserhalb des Zeitfensters“ = verpasst. Nur Mo 23. lief per Hand (16:19 NY). Laut Tageskerzen wäre Di/Mi kein Kauf gewesen (IBS NQ 0,27/0,75, S&P 0,73/0,98), es fehlt also noch kein Trade – aber so sammelt der Schattentest keine Daten. Mehr Startzeiten helfen offenbar nicht. Möglichkeiten (nichts geändert): (1) externer Wecker (z. B. cron-job.org) startet den Workflow per API pünktlich – Achtung: manueller Start schickt wegen IMMER=1 jedes Mal Status-Telegram, bräuchte eigene Kennung; (2) Skript auf dem VPS per Windows-Aufgabenplanung; (3) für den reinen Schattentest: Papier-Journal nachträglich aus Tagesschlusskursen führen (etwas optimistischer als 15:45-Kurs). Für Echtgeld später wäre (1) oder (2) nötig.
- **Teilverkauf kostet Rendite (25.11.2026):** BlackBull-Daten 2020–2026: v1.01 (kein Teilverkauf, keine Filter) 598 Trades, 37 % Treffer, Ø +0,122 R, +73 R (t 1,97) – v1.05 live 449 Trades, 51 % Treffer, Ø +0,059 R, +26,5 R (t 1,14). Dukascopy 2003–2026: v1.01 +206 R vs. v1.03 +166 R. EA nicht geändert.

## 25.11.2026
- Daten: Dukascopy gesperrt (403) → endet 20.11.2026. BlackBull-MT5-Export (daten/blackbull/, UTC) XAUUSD/XAGUSD ab 12/2019, EURUSD ab 01/2020, Stand 25.11.2026 16:00 UTC.
- BlackBull letzte 52 Wochen: 81 Trades, 53 %, Ø +0,10 R. Gesamt 2020–26: Ø +0,059 R (Dukascopy gleicher Zeitraum Ø +0,092 R; nur 268 gemeinsame Signalstunden).
- Getestet: Dollar (EURUSD) und Silber in der Signalstunde, Silber-Ausbruch → kein Filter (alle |t| < 1,3 außer Silber-Gegenkerze mit nur 14 Fällen, Vorzeichen wechselt).
- 12-Kerzen-Kandidat: t −1,76 / −1,65, weiter beobachten (nicht einbauen).

## 26.11.2026 – Filtertests Kerzen & Marktzustand (Gold-Bot v1.06, NICHT wiederholen)
Methode: Bot-Trades Dukascopy 2003–19 / 2020–26 und BlackBull 2020–22 / 2023–26; Kandidat nur bei gleicher Richtung in allen 4 Abschnitten und |t| > 2 in beiden Dukascopy-Abschnitten.
- Kerzenformationen als Filter (forschung/kerzen_filter.py, 42 Merkmale): Engulfing, Pin-Bar, Morning/Evening Star, 3 Soldaten/Krähen (mit/gegen Richtung), Doji, Inside-Bar – auf H1-Signalkerze, H1-Vorkerze, letzter H4- und D1-Kerze; Farbe der letzten H4/D1-Kerze. → Kein Kandidat. Nur „H4-Engulfing in Richtung“ (t 0,8/0,6/0,8/1,6) und „H4-Farbe in Richtung“ (0,5/0,5/0,6/1,2) durchgehend leicht positiv – viel zu schwach.
- Marktzustand als Filter (forschung/weitere_filter.py, oberes vs. unteres Drittel, Grenzen aus Auswahlzeit): Kompression ATR14/ATR100, Ausbruchsstärke, Spannenbreite, Abstand SMA200, ATR-Regime, Größe Signalkerze, Vortagsbewegung, D1-Trend (SMA20), Montag, Freitag, Spread. → Kein Kandidat. Beobachtung: ATR-Regime hoch besser (t 0,1/1,7/0,8/1,2), Abstand SMA200 groß besser (0,3/1,1/0,2/0,9) – schwach.

## 26.11.2026 – ICT-Logik als Filter (forschung/ict_filter.py, ict_filter_gc.py; NICHT wiederholen)
Merkmale: FVG durch Signalkerze (Displacement), FVG mit/gegen Richtung in 5 Kerzen davor, Sweep der Gegenseite in 10 Kerzen davor, Fehlausbruch gleiche Seite, Judas Swing (Asien-Gegenseite genommen), Ausbruch auch über Asien-Spanne, Premium/Discount (zu selten), Struktur höheres Tief/tieferes Hoch. Daten: Dukascopy 03–19/20–26, BlackBull 20–22/23–26, zusätzlich GC-Future (Databento) 10–19/20–26.
- Kein Merkmal besteht die Regel. FVG, Judas Swing, Asien-Spanne, Struktur: kein Vorteil (Struktur und Displacement-FVG eher schlechter).
- **Beobachtung (bester Befund bisher): „Sweep der Gegenseite in den 10 Kerzen vor dem Ausbruch“** (long: Docht unter 20-Kerzen-Tief, Schluss wieder drüber; short spiegelbildlich). Ø R mit Sweep vs. Rest: Duka A +0,32 (t 1,9), Duka B +0,30 (t 1,4), GC A +0,27 (t 2,0), GC B +0,22 (t 1,5), BB 20–22 +0,07 (t −0,2), BB 23–26 +0,42 (t 1,3). 5 von 6 positiv, aber nirgends klar t > 2 in beiden Zeiträumen; Duka/GC sind derselbe Markt (nicht unabhängig). Nur ~11 % der Trades → als harter Filter zu wenige Trades. Weiter beobachten (Live-Trades mit/ohne Sweep), nicht einbauen.

## 26.11.2026 – Filter Runde 5 (forschung/filter_runde5.py; Duka, BlackBull, GC-Future; NICHT wiederholen)
RSI14, ADX14, Effizienz-Ratio 20, RVOL Vorkerze, Volumen-Aufbau 3 Kerzen, Alter des durchbrochenen Extrems, Equal Highs/Lows, Tagesvolatilität ATR5/ATR60, D1-Trend SMA200/SMA50, W1-Trend 10-Wochen-SMA, Equity-Kurven-Filter (letzte 10 Trades). → Kein Kandidat.
- Beobachtung: **hoher ADX14 eher schlechter** in allen 6 Abschnitten (t −0,7/−0,6/0,0/−1,8/−3,1/−0,5; oberes Drittel Ø ~+0,05 R vs. unteres ~+0,17 R) – passt zu „Ausbruch aus ruhigem Markt besser“ (vgl. Kompression, Sweep). Dukascopy-t zu klein → nicht einbauen.
- W1-Trend in Richtung 5/6 leicht positiv (t ≤ 1,5) – zu schwach. Equity-Kurven-Filter schadet eher.

## 27.11.2026 – Ideen Imre Gams / Auction Market Theory (forschung/amt_tests.py; NICHT wiederholen)
Quelle: Chart Fanatics-Folge mit Imre Gams (Failed Auction, Micro-Range-Breakout nach Akzeptanz, Tages-Struktur HH/HL/HC). Daten Duka 03–19/20–26, BB 20–22/23–26, GC 10–19/20–26.
- Einstieg erst nach Akzeptanz (1/2/3 Std.-Schlüsse jenseits der Ausbruchslinie) bzw. erst beim gehaltenen Rücksetzer auf die Linie (6/12 h): auf Duka und GC in beiden Zeiträumen klar SCHLECHTER als Sofort-Einstieg (z. B. Duka A Σ +117 R → +46…+64 R; GC A +134 → +15…+43 R). Nur BB 23–26 bei 1–2 Std. besser (Zufall). → Sofort-Einstieg bleibt; für diesen Bot gilt „ersten Ausbruch kaufen“.
- Tages-Struktur (2 Tage in Folge HH/HL/HC in Trade-Richtung): in allen 6 Abschnitten SCHLECHTER (t −1,0/−0,7/−0,1/−0,3/−2,0/−1,0); Balance-Tage eher besser → passt zum Muster „Ausbruch aus ruhigem Markt besser“ (ADX, Kompression, Sweep). Zu schwach als Filter.
- Vortages-Value-Area (aus H1-Volumen grob nachgebaut): ~94 % der Signale schließen ohnehin außerhalb, Rest widersprüchlich → kein Filter.
- Orderflow (Absorption, aggressive Orders) mit Tick-Volumen nicht testbar.

## 27.11.2026 – Sniper-Einstieg & mehrere Positionen (forschung/sniper_multi.py)
Eigene Trade-Simulation (Basis leicht anders als bot_trades, Vergleich relativ). Kosten 0,20 $, konservative Füllung (Stop vor Ziel in derselben Kerze).
- **Sniper = Limit x·ATR besser als Eröffnung nach dem Signal, gültig w Std.; Stop/Ziel „fest“ an den Preisen des Sofort-Einstiegs (kleineres Risiko → mehr R) oder „mit“ (gleicher Abstand).** Bester Bereich „fest, 0,5 ATR, 6 Std.“: Σ R Duka A +178 vs +104 / B +79 vs +67, GC A +219 vs +112 / B +98 vs +52, BB 20–22 +19 vs +23 / 23–26 +71 vs +40; ~13 % Signale verpasst, Trefferquote 34–39 % statt 43 %, Rückgänge in R größer (Duka B −28 vs −15, GC B −55 vs −41). Benachbarte Varianten (0,5/3 h, 0,75/6 h fest) ähnlich → Plateau, aber 18 Varianten getestet. **Kandidat in Beobachtung**, braucht EA-Umbau (Pending-Order) + Noman-OK + Demo-Test.
- **Mehrere Positionen (jedes Signal, auch bei offener Position):** mehr Trades und Σ R, Rückgang wächst etwa mit (Duka A −20 → −36 R bei 2 Pos.). Rendite/Rückgang: Duka schlechter, BB besser, GC A schlechter / B besser → im Kern nur mehr Risiko. Nicht empfohlen bei 4.000 € / 2 %; wenn überhaupt, Risiko je Position halbieren.

## 27.11.2026 – Engerer Stop / besseres CRV (forschung/enger_stop.py; NICHT wiederholen)
- Stop 1,0 / 0,75 / 0,5 ATR (Ziel 4 ATR + Teil): Trefferquote 35/28/20 %, Serien bis 27–39 Verluste, t fällt überall (Duka A 2,98 → 1,65/1,22/0,19; GC B 1,41 → 0,81/0,76/0,64). 0,5 ATR ≈ wertlos. Gold-Rauschen in der Stunde ~1 ATR → enge Stops werden ausgestoppt.
- Stop hinter der Volumen-Signalkerze: im Schnitt 1,9 ATR (Ausbruchskerzen sind groß) → weiter, nicht enger; schlechter als v1.06.
- Limit 50 % der Signalkerze + Stop hinter Kerze (≈1,05 ATR): Ziel 4 ATR/3R/5R alle schlechter als v1.06 (GC A 3R sogar −58 R).
- Fazit: 1,5 ATR bleibt. Einziger CRV-Gewinn mit Bestand ist der Sniper-Limit 0,5 ATR / 6 h mit festem Stop (siehe oben) – Kandidat, Demo nötig.

## 28.11.2026 – Treffer UND CRV erhöhen (forschung/beides_erhoehen.py)
CRV hier = Ø Gewinn / Ø Verlust je Trade (v1.06: 1,5–1,7 bei 41–46 % Treffern).
- (A) Frühausstieg „nach k Std. nie +m ATR → raus“ (k 2/3/4/6, m 0,5/1,0): CRV ↑ auf 1,7–2,1, Treffer ↓, Σ R gleich oder kleiner; k=4/m=0,5 senkt Rückgänge etwas (Duka A −18 → −13, BB 20–22 −18 → −13). Kein Doppelgewinn → nicht einbauen.
- (B) Ruhe-Score (niedriger ADX-Drittel, Kompression-Drittel, Sweep Gegenseite, kein 2-Tage-Trend in Richtung; Grenzen aus Auswahlzeit). Score ≥ 1 (≈ 8 % heißeste Ausbrüche raus): t Duka 2,98→3,34 / 1,91→2,19, GC 2,74→3,13 / 1,41→1,59, BB 1,02→0,96 / 1,76→1,76; Treffer +1 Pkt., CRV ≈ gleich. Klein, 5/6 nicht schlechter, aber Bausteine wurden auf denselben Daten gefunden → nicht blind. Score ≥ 2/3 zu wenige Trades, uneinheitlich.
- (C) Sniper 0,5 ATR/6 h + Score ≥ 1: bestes Gesamtbild (t Duka 4,02/2,39, GC 3,39/2,31, BB 0,80/2,39; CRV 2,0–2,5), Treffer aber 35–40 %.
- Fazit: Mit Kurs + Tick-Volumen lässt sich Treffer und CRV nicht gleichzeitig deutlich heben. Nächster echter Hebel = neue Information (Orderflow/Delta aus Databento-Trades oder M1-Daten für Einstieg) – Kosten vorher prüfen, nur mit Nomans OK.

## 28.11.2026 – Sniper: mehr Trades? (forschung/sniper_mehr_trades.py)
Klarstellung: Sniper + Ruhe-Check hat schon ~48 (Duka) / ~51 (BlackBull) Trades pro Jahr (GC 116/J wegen GC-Volumen, nicht vergleichbar). Varianten (Trades/J Duka|BB, Ø R Duka|BB|GC, PF BB):
- Basis 0,5 ATR/6 h + Check: 48|51, +0,254|+0,236|+0,167, PF 1,37
- 0,5 ATR/12 h + Check: 50|52, +0,293|+0,281|+0,192, PF 1,45; t in allen 6 Abschnitten ≥ Basis; DD BB −18,7 (besser) → beste Variante
- ohne Ruhe-Check: 53|57, +0,225|+0,224|+0,155, PF 1,35, DD größer (Duka −28, BB −23)
- 0,25 ATR/6 h + Check: 52|55, +0,189|+0,187|+0,118, Treffer 40–43 %, PF 1,32
- Hybrid Markt bei Sweep, sonst 0,5/6 h: 50|53, +0,236|+0,256|+0,161, PF 1,42, Serie 8–9
- 0,4/8 h: 50|53, +0,248|+0,242|+0,153
Empfehlung Spezifikation: Gültigkeit 12 h statt 6 h. Optional: Ruhe-Check weglassen (+6 Trades/J, Ø R bleibt > +0,15, DD größer).

## 28.11.2026 – Sniper Papier-Vorwärtstest gestartet (Noman: „Ja“)
Sniper final (Spec backtests/gold-sniper-spec.md, EA ea/Gold_RVOL_Sniper_v1.00.mq5) läuft NICHT auf einem Konto (nur ein VPS, belegt durch Live-v1.06). Stattdessen: `python3 forschung/sniper_forward.py` auf jedem neuen BlackBull-Export → forschung/sniper_forward.md (Signale ab 28.11.2026, Sniper vs. v1.06 im selben Zeitraum). Freigabe-Regel: ≥ 30 abgeschlossene Sniper-Trades, Ø R > 0, nicht deutlich schlechter als v1.06 → dann „Zur Entscheidung“ (2. VPS mit Demo oder kleines Risiko live).
Forschungs-Skripte nutzen jetzt forschung/gold_ausstieg.py (vorher Pfad außerhalb des Repos).

## 28.11.2026 – Wochenlauf (Samstag)
- **Datenstand:** Dukascopy bis 20.11.2026 (403, bekannt). BlackBull-Export bis 25.11.2026 16:00 UTC (3 Tage alt, ok). Yahoo-Tageskerzen bis 25.11.2026 (Samstags-Lauf „Daten Yahoo“ 06:17 UTC bis 08:15 UTC noch nicht gestartet – GitHub-Verspätung). Kein Ordner daten/live/.
- **Workflows:** Gold-Forschung letzter Lauf 25.11. (manuell) ok, heutiger geplanter Lauf noch nicht gestartet → forschung/bericht.md Stand 25.11. Daten Yahoo 25.11. ok (3×). hl_btc: tägliche Läufe 21.–27.11. alle erfolgreich (meist 5–6 h verspätet), BTC SHORT seit 13.11., Stop 75.755 $, Buchgewinn +31 $, Konto 159,60 $. nas100_ibs: alle Läufe „success“, keine „Fehler bei …“, aber kein geplanter Lauf im Zeitfenster (siehe „Zur Entscheidung“).
- **Bericht 52 Wochen vs. Langzeit:** Dukascopy 73 Tr., 44 %, Ø +0,278 R (gesamt seit 2003 Ø +0,129 R); BlackBull 76 Tr., 45 %, Ø +0,298 R (seit 2020 Ø +0,133 R) → letztes Jahr gut doppelt so stark wie der Schnitt, keine Auffälligkeit nach unten. Letzte Signale 18.–25.11. alle SHORT (Gold unter SMA200), 24.11. +2,33 R.
- **IBS-Schattentest:** 0 abgeschlossene Trades (NAS 0, S&P 0; Journale noch leer – der 23.11.-Testeintrag wurde gelöscht), keine offene Position. Regel ≥ 20 Trades / PF > 1,2 nach Kosten: noch nicht prüfbar.
- **Sniper-Vorwärtstest:** 0/30 Trades (kein BlackBull-Export nach dem Start am 28.11. → Skript nicht neu gelaufen). v1.06 im selben Zeitraum: 0.
- **Trade-Analyse:** (a) Kein Kontoverlauf in daten/live/; Bot erst seit 25.11. live → Export-Bitte ab ~25.12.2026 fällig. Letztes BlackBull-Signal vor Live-Start (25.11. 14:00 SHORT) – Live-Trades danach ohne neuere Kursdaten nicht abgleichbar. (b) MAE/MFE erst am ersten Samstag im Dezember (05.12.).
- **Idee der Woche (c, Portfolio-Steuerung): Zins-Regime für IBS** (forschung/ibs_zinsregime.py). Logik: bei steigenden Zinsen (2022) sind Rücksetzer eher Trend als Übertreibung → IBS schwächer? Yahoo ^NDX/^GSPC/^TNX (TNX vom Vortag), Kosten 0,05 ATR, A 2001–14 / B 2015–26, **3 Varianten**:
  | Regime | NDX A (mit/ohne, t) | NDX B | S&P A | S&P B |
  |---|---|---|---|---|
  | TNX > SMA200 | +0,25/+0,16, t +1,1 | +0,18/+0,32, t −1,2 | +0,22/+0,14, t +0,8 | +0,19/+0,31, t −1,0 |
  | TNX 20 T oberes Drittel | +0,30/+0,15, t +1,6 | +0,19/+0,27, t −0,7 | +0,27/+0,13, t +1,4 | +0,15/+0,29, t −1,1 |
  | Zins-Schock +0,2 Pkt/5 T | t +1,0 (29 Tr.) | t +0,5 | t −0,4 | t +0,4 |
  Halbe Größe im Regime: Sharpe NDX A 1,26 → 1,09–1,21, B 1,29 → 1,27–1,30; S&P A 1,01 → 0,86–1,01, B 1,10 → 1,07–1,14.
  **Fazit: verworfen.** Vorzeichen kippt zwischen A und B (vor 2015 war IBS bei steigenden Zinsen sogar besser, danach schlechter), nirgends |t| > 2. Seit 2015 leicht schwächer bei steigenden Zinsen – Zufall nicht auszuschließen, nur Beobachtung. IBS ohne Zinssteuerung lassen.
