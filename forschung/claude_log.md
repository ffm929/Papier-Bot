# Claude-Log Gold-Forschung

## Zur Entscheidung (Noman)
- **Bitte neuen MT5-Export (Strg+U → Balken → H1 → Exportieren) für XAUUSD, EURUSD, XAGUSD** (Stand 02.01.2027: BlackBull-Daten enden weiter am 25.11.2026 16:00 UTC, 38 Tage alt). Ohne Export lassen sich die Live-Trades nicht auf BlackBull-Daten abgleichen; der Sniper-Vorwärtstest läuft ersatzweise automatisch auf Dukascopy (forschung/sniper_forward_duka.md, weiter 2/30 Trades).
- **Bitte MT5-Kontoverlauf exportieren (Verlauf → Rechtsklick → Bericht) und in den Chat schicken** (Bot seit 25.11. live, 38 Tage, kein Ordner daten/live/). Zum Abgleich erwartet laut Dukascopy: 03.12. 10:00 UTC LONG und 09.12. 20:00 UTC LONG (beide Stop), seitdem kein Dukascopy-Signal bis 31.12. (Yahoo-GC zusätzlich 10.12., 18.12., 22.12. SHORT – anderes Volumen, nur Hinweis).
- **IBS- und BTC-Momentum-Workflows seit 10.12.2026 abgeschaltet (laut takt.py auf deinen Wunsch) – zwei offene Enden (12.12., am 19.12., 26.12. und 02.01. unverändert offen):**
  1. *IBS-Schattentest eingefroren:* 2 abgeschlossene Papier-Trades (NAS −194 Pkt, S&P +44 Pkt) und 2 offene Papier-Käufe vom 10.12. (NAS 26.118, S&P 7.073), die nie mehr geschlossen werden. Nachgerechnet aus Yahoo-Tageskerzen: NAS hätte am 11.12. verkauft (IBS 0,78, Schluss 26.322 ≈ +204 Pkt), S&P weiter offen. Frage: Schattentest offiziell beenden (dann werte ich nicht mehr aus) oder den Workflow nur fürs Papier-Journal (ohne Telegram) weiterlaufen lassen? Bei 2/20 Trades ist noch nichts entschieden.
  2. *BTC-Restposition auf Hyperliquid (ECHTGELD):* letzter Lauf 09.12. zeigte noch SHORT 0,00058 BTC @ 63.662 $ mit Notfall-Stop 75.755 $ (Buchgewinn +7,83 $, Konto 451,44 $). Seit dem Abschalten überwacht kein Lauf mehr diese Position – bitte selbst schließen oder bewusst laufen lassen. Ich habe nichts angefasst.
- **IBS-Journal-Ungereimtheit (nur Info, Skript nicht geändert):** S&P-Journal hat KAUF 04.12. und KAUF 07.12. ohne Verkauf dazwischen; NAS-VERKAUF 08.12. meldet −194,2 Pkt, aus Journalpreisen wären es −164,0. Ursache: nas100_ibs.py rechnet die Position bei jedem Lauf aus den Tageskerzen neu (Einstieg = Tagesschluss), das Journal speichert dagegen den Kurs zur Meldezeit (~15:50 NY); kippt der IBS bis Kassaschluss über 0,15, „vergisst“ die Neuberechnung den Kauf. Für den Schattentest zählen die gemeldeten Punkte; bei Echtgeld wäre ein gespeicherter Positionsstand sauberer.
- **Dukascopy-/GC-Daten fehlen im Samstags-Lauf (05.12.2026):** daten/duka/ und daten/databento/ sind (richtig, Lizenz) in .gitignore → in der Cloud-Sitzung nicht vorhanden; der Gold-Forschungs-Workflow lädt Dukascopy nur im Runner (bericht.md hat Daten bis 04.12.). Folge: Langzeit-Blindtests (2003–19 / GC 2010–19) gehen samstags nicht, nur BlackBull 2020–26 + Yahoo-GC ab 07/2024. Möglichkeiten (nichts geändert): (1) so lassen, Ideen nur auf BlackBull vorprüfen und die Skripte bei dir/in einer Sitzung mit Daten nachlaufen lassen (forschung/mae_mfe.py und wiedereinstieg.py nehmen Duka/GC automatisch mit, wenn vorhanden); (2) Forschungs-Workflow speichert Duka-Daten als kurzlebiges Actions-Artefakt (Achtung: öffentliches Repo → für eingeloggte Nutzer abrufbar); (3) privates Zweit-Repo nur für Daten.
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

## 05.12.2026 – Wochenlauf (Samstag, erster im Dezember → MAE/MFE)
- **Datenstand:** Dukascopy laut bericht.md bis 04.12.2026 21:00 UTC (nur im Runner, nicht im Repo – siehe „Zur Entscheidung“). BlackBull-Export bis 25.11.2026 16:00 UTC (10 Tage alt; ab 09.12. > 14 Tage → nächste Woche Export-Bitte fällig, der Sniper-Vorwärtstest hat bis dahin keine Daten). Yahoo bis 04.12.2026. Kein Ordner daten/live/.
- **Workflows:** Gold-Forschung 05.12. 06:41 UTC (manuell) ok. Daten Yahoo 05.12. 06:17 ok. hl_btc: an jedem Tag 26.11.–04.12. ein erfolgreicher Lauf (seit 02.12. pünktlich 22:20 UTC per Dispatch); zwei „failure“-Einträge 02.12. 06:46 = push-Ereignisse ohne Job (Commit „pycache entfernen“), harmlos. BTC SHORT 0,00463 BTC @ 63.662 $ (vorher 0,00838), Kurs 48.234 $, Buchgewinn +71 $, Konto 470,74 $, Stop 75.755 $ gesetzt. nas100_ibs: siehe „Zur Entscheidung“ (Mi–Fr im Fenster, Mo/Di verpasst ohne verpassten Kauf).
- **Bericht 52 Wochen vs. Langzeit:** Dukascopy 74 Tr., 43 %, Ø +0,286 R (seit 2003 Ø +0,129 R); BlackBull 75 Tr., 45 %, Ø +0,316 R (seit 2020 Ø +0,133 R) → weiter gut doppelt so stark wie der Schnitt. Neues Dukascopy-Signal seit Live-Start: **03.12. 10:00 UTC LONG @ 3.735,3, Stop −1,0 R** (erstes Long nach den Shorts vom 18.–24.11., 150 h nach dem letzten Signal). Filter-Beobachtungen im Bericht unverändert ohne Kandidat (Silber-Gegenkerze 2023– t +3,5 aber nur 12 Fälle, 2020–22 t 0,5).
- **IBS-Schattentest** (neues Skript forschung/ibs_schatten_auswertung.py): 0 abgeschlossene Trades (NAS 0, S&P 0). Offen seit 04.12.: NAS KAUF 26.900,5 (IBS 0,09), S&P KAUF 7.298,0 (IBS 0,14); Verkauf bei Schluss > 27.737 bzw. 7.420 oder IBS > 0,70, spätestens nach 10 Tagen. Regel ≥ 20 Trades / PF > 1,2 nach Kosten: 0/20.
- **Sniper-Vorwärtstest:** 0/30 Trades, Ø R –; v1.06 im selben Zeitraum: 0 (kein BlackBull-Export nach dem 28.11. → Skript nicht neu gelaufen).
- **Trade-Analyse (a) Live-Abgleich:** kein Kontoverlauf (Bot seit 10 Tagen live, Export-Bitte ab ~25.12.). Zum späteren Abgleich erwarteter Live-Trade laut Dukascopy-Backtest: 03.12. 10:00 LONG, Stop (BlackBull-Daten fehlen noch).
- **Trade-Analyse (b) MAE/MFE aller v1.06-Trades** (forschung/mae_mfe.py, Ergebnis-CSV forschung/mae_mfe_*.csv; 1 R = 1,5 ATR; nur BlackBull 2020–26 und Yahoo-GC 2024–26, Duka/Databento nicht verfügbar):
  | | BlackBull (438 Tr.) | Yahoo-GC (314 Tr.) |
  |---|---|---|
  | MFE Median alle / Gewinner / Verlierer | 0,94 / 2,59 / 0,33 R | 1,03 / 2,41 / 0,39 R |
  | MAE Median Gewinner | 0,45 R | 0,43 R |
  | Gewinner mit MAE < 0,5 R / < 0,67 R | 56 % / 68 % | 58 % / 75 % |
  | Trades mit ≥ +1 R / ≥ +1,67 R (Teilziel) im Trade | 48 % / 35 % | 52 % / 33 % |
  | Stop-Trades, die vorher ≥ +0,5 R / ≥ +1 R zeigten | 33 % / 14 % | 39 % / 17 % |
  | Stop-Trades, die in den 24 h danach doch Teilziel / Ziel erreichten | 19 % / 12 % | 18 % / 12 % |
  | Zeitstopp-Trades: Anzahl, Ø R, MFE Median | 89, +0,69 R, 1,25 R | 78, +0,74 R, 1,35 R |
  | Stunde des 24-h-MFE (Median alle / Gewinner) | 7 h / 11 h | 9 h / 16 h |
  Lesart: Ein Drittel der Gewinner geht vorher > 0,67 R ins Minus → engere Stops kosten (passt zu den früheren Stop-Tests). Nur 14–17 % der Stop-Trades waren vorher ≥ +1 R im Plus → früherer Break-even würde wenig retten (und wurde mit Teilverkauf 1,5 ATR + BE schon als schlechter getestet). Auffällig: rund jeder fünfte gestoppte Trade läuft danach doch ins Teilziel (Ausschüttel-Bewegung).
- **Idee der Woche = Hypothese aus MAE/MFE (a, Gold-Bot): ein Wiedereinstieg nach Stop** (forschung/wiedereinstieg.py, **1 Variante**, vorab festgelegt): nach vollem Stop innerhalb der ursprünglichen 24 h ein Wiedereinstieg, sobald eine H1-Kerze wieder jenseits des alten Einstiegs schließt; Stop 1,5 ATR, Teil/Ziel/Zeitstopp wie v1.06, Kosten 0,20 $.
  | Abschnitt | v1.06 allein | nur Wiedereinstiege | v1.06 + Wiedereinstieg |
  |---|---|---|---|
  | BlackBull 2020–22 | 178 Tr., Ø +0,107, t 1,02, DD −17,7 | 42 Tr., Ø +0,051, t 0,24 | 206 Tr., Ø +0,143, t 1,46, DD −12,8 |
  | BlackBull 2023–26 | 260 Tr., Ø +0,150, t 1,76, DD −11,9 | 60 Tr., Ø +0,288, t 1,53 | 298 Tr., Ø +0,180, t 2,21, DD −12,7 |
  | Yahoo-GC 2024–26 | 314 Tr., Ø +0,138, t 1,77, DD −13,9 | 68 Tr., Ø +0,066, t 0,36 | 350 Tr., Ø +0,104, t 1,43, DD −16,6 |
  **Fazit: kein Kandidat.** Wiedereinstiege allein in allen drei Abschnitten leicht positiv, aber nirgends t > 2 (0,24 / 1,53 / 0,36); auf GC verschlechtert die Kombination das Gesamtbild. Die bessere Summe auf BlackBull 2020–22 kommt teils nur daher, dass offene Wiedereinstiege zufällig spätere Verlust-Signale blockierten. Zeiträume < 5 Jahre und Yahoo-GC überlappt BlackBull (gleicher Markt, gleiche Jahre) → nicht unabhängig. Langzeit-Blindprüfung auf Dukascopy 2003–19 / GC 2010–19 steht aus (Skript nimmt die Daten automatisch mit). Nicht wiederholen, außer als genau diese Nachprüfung. Keine Regel geändert.

## 12.12.2026 – Wochenlauf (Samstag)
- **Datenstand:** Dukascopy laut bericht.md bis 11.12.2026 21:00 UTC (nur im Runner). BlackBull-Export weiter bis 25.11.2026 16:00 UTC (17 Tage → Export-Bitte oben). Yahoo bis 11.12.2026. Kein Ordner daten/live/ (Bot 17 Tage live → Kontoverlauf-Bitte ab ~25.12.).
- **Workflows:** Gold-Forschung 12.12. 06:41 UTC ok, Daten Yahoo 12.12. 06:17 ok (beide per Takt-Dispatch). Takt läuft (Kette ok; die „cancelled“-Cron-Läufe sind die gewollte Reserve, concurrency). **nas100_ibs und hl_btc seit 10.12. abgeschaltet** (takt.py-Kommentar „auf Nomans Wunsch“, Workflows disabled_manually) → siehe „Zur Entscheidung“.
- **IBS-Signal, Woche 07.–11.12.:** Mo 07.–Mi 09. je 9 Läufe, davon 4 im Zeitfenster (20:52–21:33 UTC); Do 10. nur 7 Läufe (letzter 21:07, danach abgeschaltet), 2 im Fenster; Fr 11. kein Lauf (abgeschaltet, nicht verpasst im Sinne eines Fehlers). In keinem Lauf „Fehler bei …“, Doppelmeldungs-Sperre greift.
- **IBS-Schattentest** (forschung/ibs_schatten_auswertung.py): NAS 1 Trade (−194,2 Pkt, 2 Tage), S&P 1 Trade (+44,0 Pkt, 1 Tag); zusammen 2 Trades, 50 % Treffer, PF 1,00 vor / 0,93 nach Kosten, Ø 1,5 Tage. Offen: NAS KAUF 10.12. @ 26.118,2, S&P KAUF 10.12. @ 7.073,0 (eingefroren). Regel ≥ 20 Trades & PF > 1,2: 2/20, nicht prüfbar. Backtest-Vergleich (NAS ~70 %, PF ~1,8) bei n = 2 sinnlos.
- **BTC-Momentum:** täglich erfolgreich 05.–09.12. (22:20 UTC), danach abgeschaltet. Stand 09.12.: SHORT 0,00058 BTC @ 63.662 $, Kurs 50.168 $, Stop 75.755 $, Konto 451,44 $.
- **Bericht 52 Wochen vs. Langzeit:** Dukascopy 74 Tr., 42 %, Ø +0,265 R (seit 2003 Ø +0,129 R); BlackBull 74 Tr., 46 %, Ø +0,334 R (seit 2020 Ø +0,133 R) → weiter rund doppelt so stark wie der Schnitt. Neue Dukascopy-Signale seit Live-Start: 03.12. 10:00 LONG @ 3.735,3 Stop (−1,0 R), **09.12. 20:00 LONG @ 3.850,0 Stop (−1,0 R)**. Erwartete Live-Bilanz seit 25.11. laut Dukascopy: 2 Trades, −2,0 R (normal: Verlustserien bis ~10 sind im Backtest drin). Filter-Beobachtungen unverändert ohne Kandidat.
- **Sniper-Vorwärtstest:** 0/30 Trades, Ø R –; v1.06 im selben Zeitraum: auf BlackBull 0 (Daten enden vor dem Start), laut Dukascopy 2 Signale (beide −1 R). Skript nicht neu gelaufen (kein neuer Export).
- **Trade-Analyse:** (a) kein Kontoverlauf → Abgleich offen; zum Abgleich erwartet: 03.12. 10:00 UTC LONG und 09.12. 20:00 UTC LONG, beide Stop. (b) MAE/MFE erst wieder am 02.01.2027.
- **Idee der Woche (b, neue unabhängige Strategie): Pre-FOMC-Drift US-Indizes** (forschung/fomc_drift_index.py). Logik (Lucca & Moench 2015): Aktien steigen vor dem Fed-Entscheid, weil Unsicherheit abgebaut wird – wäre eine kalenderbasierte, seltene (8×/J) Ergänzung. Termine nur 2011–2026 vorhanden (termine_fomc.csv, 132 Treffer) → Hälften A 2011–18 / B 2019–26 statt Auswahl 2001–14; feste Regeln, nichts gewählt, **3 Varianten × 2 Märkte**, Kosten 0,02 %, verglichen mit allen übrigen Tagen:
  | Variante | NDX A (bp, t) | NDX B | S&P A | S&P B |
  |---|---|---|---|---|
  | V1 Schluss Vortag → Schluss FOMC-Tag | +12,6 vs +5,5, t 0,50 | +27,8 vs +7,6, t 1,00 | +10,1 vs +3,6, t 0,47 | +0,4 vs +6,1, t −0,35 |
  | V2 Eröffnung → Schluss FOMC-Tag | −6,8 vs +2,3, t −0,76 | −5,4 vs +4,2, t −0,57 | +7,4 vs +2,2, t 0,39 | −17,2 vs +3,0, t −1,46 |
  | V3 Drift davor (Schluss −2 → Schluss −1) | +7,4 vs +5,6, t 0,11 | +11,6 vs +8,1, t 0,19 | +0,5 vs +3,9, t −0,23 | +10,6 vs +5,7, t 0,33 |
  **Fazit: verworfen.** Nirgends |t| > 1,5, Vorzeichen wechseln zwischen Märkten und Hälften; der in der Literatur (1994–2011) starke Effekt ist seit 2011 nicht mehr messbar (passt zu Gold: dort nur Beobachtung). Nicht wiederholen.


## 19.12.2026 – Wochenlauf (Samstag)
- **Datenstand:** Dukascopy laut bericht.md bis 18.12.2026 21:00 UTC (nur im Runner). BlackBull-Export weiter bis 25.11.2026 16:00 UTC (24 Tage → Export-Bitte oben). Yahoo Tageskerzen bis 18.12., Yahoo-GC H1 bis 18.12. 21:00 UTC. Kein Ordner daten/live/.
- **Workflows:** Gold-Forschung 19.12. 06:41 UTC ok (Dukascopy-Download im Runner lief), Daten Yahoo 19.12. 06:17 ok, Takt läuft. nas100_ibs und hl_btc weiter disabled_manually (letzte Läufe 10.12. bzw. 09.12.) → keine Lauf-/Fehlerprüfung möglich, siehe „Zur Entscheidung“. Neu diese Woche (nur Info): Papier-Signale main.yml am 16.12. abgeschaltet (Wunsch Noman), VPS-Status-Bot hinzugefügt, kurzlebiger BTC-1h-Workflow wieder entfernt – keine Forschungs-Skripte betroffen, nichts zu reparieren.
- **IBS-Signal, Woche 14.–18.12.:** kein Lauf (Workflow abgeschaltet) – kein Fehler im Skript, aber jeder Handelstag „verpasst“ im Sinne des Schattentests.
- **IBS-Schattentest:** unverändert eingefroren: 2 abgeschlossene Trades (NAS −194,2, S&P +44,0 Pkt), PF 1,00 vor / 0,93 nach Kosten; offen NAS KAUF 10.12. @ 26.118,2 und S&P KAUF 10.12. @ 7.073,0. Regel ≥ 20 Trades & PF > 1,2: 2/20.
- **BTC-Momentum:** keine Läufe seit 09.12. (abgeschaltet). Letzter bekannter Stand siehe 12.12.; Restposition auf Hyperliquid unbeobachtet (siehe „Zur Entscheidung“).
- **Bericht 52 Wochen vs. Langzeit:** identisch zur Vorwoche – Dukascopy 74 Tr., 42 %, Ø +0,265 R (seit 2003 Ø +0,129 R); BlackBull 74 Tr., 46 %, Ø +0,334 R (seit 2020 Ø +0,133 R). **Kein neues Dukascopy-Signal 10.–18.12.** (bot_trades_backtest.csv unverändert; letzte: 03.12. und 09.12. LONG, beide Stop). Erwartete Live-Bilanz seit 25.11. laut Dukascopy weiter 2 Trades, −2,0 R. Gegenprobe Yahoo-GC (anderes Volumen, nur Hinweis): dort zusätzlich 10.12. 19:00 SHORT (Stop) und 18.12. 09:00 UTC SHORT (noch offen) – ob der Live-Bot diese Stunden auf BlackBull-Tickvolumen ebenfalls hatte, zeigt erst der Export. Filter-Beobachtungen unverändert ohne Kandidat.
- **Sniper-Vorwärtstest:** 0/30 Trades, Ø R –; v1.06 im selben Zeitraum: BlackBull 0 (keine Daten nach Start), laut Dukascopy 2 Signale (beide −1 R). Skript nicht neu gelaufen (kein neuer Export).
- **Trade-Analyse:** (a) kein Kontoverlauf → Abgleich offen; zum Abgleich erwartet (Dukascopy): 03.12. 10:00 UTC LONG, 09.12. 20:00 UTC LONG, beide Stop; ggf. 10.12./18.12. SHORT (nur auf GC). (b) MAE/MFE erst wieder am 02.01.2027.
- **Idee der Woche (c, Portfolio-Steuerung): Baustein-Momentum** (forschung/baustein_momentum.py). Logik: Wenn Strategien Phasen haben, sollte ein Baustein mit negativer eigener Vorgeschichte (letzte 6/12 Monate) im Folgemonat schwächer sein → dann halbes Risiko. Bausteine: Gold v1.06 (Dukascopy-Backtest-Trades, R), IBS NAS/S&P (Yahoo, ATR-Einheiten, Kosten 0,05 ATR), BTC 84-T-Momentum long/short (Yahoo, vola-skaliert). **2 Rückblicke × 4 Bausteine = 8 Tests + 2 Portfolio-Varianten**, Regeln vorher festgelegt. Ø Folgemonat nach negativer vs. positiver Vorgeschichte (t):
  | Baustein | 6 M: A | 6 M: B | 12 M: A | 12 M: B |
  |---|---|---|---|---|
  | Gold (A 03–19 / B 20–26) | +0,43 vs +0,70, t −0,6 | +1,32 vs +0,56, t +0,9 | t −0,3 | t +0,4 |
  | NAS-IBS (A 01–14 / B 15–26) | +0,31 vs +0,64, t −1,0 | +0,36 vs +0,61, t −0,7 | +0,13 vs +0,63, t −1,2 | +0,10 vs +0,66, t −1,8 |
  | S&P-IBS | t +0,2 | t +0,6 | t −0,3 | t +0,1 |
  | BTC (A 15–20 / B 21–26) | t −1,5 | t +1,5 | t +0,8 | +4,47 vs +0,35, t **+2,7** (nur 11 Monate) |
  Portfolio 2015–26 (gleiches Risiko): ohne Steuerung Sharpe 1,89, Rendite/Rückgang 23,5; halb nach 6 M negativ 1,83 / 23,4; halb nach 12 M negativ 1,83 / 23,2 (Rückgang etwas kleiner, Rendite entsprechend kleiner).
  **Fazit: verworfen.** Keine einheitliche Richtung: Gold und S&P ohne Effekt, BTC eher umgekehrt (nach schlechten Phasen besser – passt zu Trendfolge, die nach Seitwärtsphasen große Trends erwischt; t +2,7 auf nur 11 Monaten). Einzig NAS-IBS ist in allen vier Fällen nach schlechten 6/12 Monaten schwächer (t −0,7 … −1,8) – nirgends |t| > 2, nur Beobachtung. Gleiche Gewichtung ohne Steuerung bleibt. Nicht wiederholen.

## 26.12.2026 – Wochenlauf (Samstag)
- **Datenstand:** Dukascopy laut bericht.md bis 24.12.2026 18:00 UTC (nur im Runner). BlackBull-Export weiter bis 25.11.2026 16:00 UTC (31 Tage → Export-Bitte oben). Yahoo Tageskerzen bis 24.12., Yahoo-GC H1 bis 24.12. 17:30 UTC. Kein Ordner daten/live/ → Kontoverlauf-Bitte jetzt oben (Bot 31 Tage live).
- **Workflows:** Gold-Forschung 26.12. 06:41 UTC ok (inkl. neuem Schritt „Sniper-Vorwärtstest auf Dukascopy“ seit 22.12.), Daten Yahoo 26.12. 06:17 ok, Takt läuft. nas100_ibs und hl_btc weiter disabled_manually (letzte Läufe 10.12. bzw. 09.12.) → keine Lauf-/Fehlerprüfung möglich. Keine Fehler in Forschungs-Skripten, nichts repariert. (Diese Woche viele neue Markt-Bot-/Schatten-Commits von Noman – nicht Teil dieses Laufs, nichts angefasst.)
- **IBS-Signal, Woche 21.–24.12.:** kein Lauf (abgeschaltet) – jeder Handelstag „verpasst“ im Sinne des Schattentests, kein Skriptfehler.
- **IBS-Schattentest:** unverändert eingefroren: 2 abgeschlossene Trades (NAS −194,2, S&P +44,0 Pkt), Treffer 50 %, PF 1,00 vor / 0,93 nach Kosten, Ø 1,5 Tage; offen NAS KAUF 10.12. @ 26.118,2, S&P KAUF 10.12. @ 7.073,0. Regel ≥ 20 Trades & PF > 1,2: 2/20.
- **BTC-Momentum:** keine Läufe seit 09.12. (abgeschaltet); Restposition weiter unbeobachtet (siehe oben).
- **Bericht 52 Wochen vs. Langzeit:** Dukascopy 72 Tr., 42 %, Ø +0,254 R, +18,3 R (seit 2003 Ø +0,129 R); BlackBull 74 Tr., 46 %, Ø +0,334 R (seit 2020 Ø +0,133 R; Daten nur bis 25.11.) → weiter rund doppelt so stark wie der Schnitt; 2 Trades weniger als letzte Woche nur durch das rollende Fenster. **Kein neues Dukascopy-Signal 10.–24.12.** Erwartete Live-Bilanz seit 25.11. laut Dukascopy: 2 Trades, −2,0 R. Filter-Beobachtungen unverändert ohne Kandidat.
- **Sniper-Vorwärtstest:** BlackBull-Version 0/30 (kein neuer Export, Skript nicht neu gelaufen). Dukascopy-Version (automatisch, forschung/sniper_forward_duka.md): **Sniper 2/30 Trades, 0 % Treffer, Ø −1,01 R; v1.06 im selben Zeitraum 2 Trades, Ø −1,01 R** (03.12. und 09.12. LONG, beide Limits gefüllt und gestoppt). Gleichauf, viel zu früh.
- **Trade-Analyse:** (a) kein Kontoverlauf → Abgleich offen, Bitte oben. (b) MAE/MFE am 02.01.2027 (erster Samstag im Januar).
- **Idee der Woche (a, Gold-Bot): Wochenend-Risiko** (forschung/wochenende.py). Logik: Der EA zählt den Zeitstopp in 24 H1-*Kerzen*, Freitags-Signale halten also übers Wochenende; die Montags-Lücke ist reines Sprungrisiko (Stop kann übersprungen werden). **2 Varianten, vorab festgelegt:** V1 offene Position zum Schluss der letzten Kerze vor der Wochenendlücke schließen; V2 kein Einstieg, wenn die Einstiegskerze Freitag ≥ 12 UTC ist. Basis = v1.06 mit Zeitstopp 24 Kerzen (wie EA), Lücke über Stop → Füllung zur Eröffnung, Kosten 0,20 $.
  | Daten | Basis (Tr., Ø R, Σ, t, DD) | V1 Freitagsschluss | V2 kein Fr-Einstieg ab 12 UTC | übers WE gehaltene Trades: Basis → V1 (gepaart, t) |
  |---|---|---|---|---|
  | BlackBull 2020–22 | 185, +0,133, +24,7, t 1,26, −11,6 | +0,124, +23,0, t 1,21, −14,6 | 163, +0,106, +17,3, t 0,94, −15,7 | 16 Tr.: +0,45 → +0,34 R (t −0,4) |
  | BlackBull 2023–26 | 271, +0,132, +35,9, t 1,51, −13,8 | +0,142, +38,7, t 1,72, −12,4 | 239, +0,086, +20,6, t 0,95, −12,9 | 33 Tr.: +0,52 → +0,52 R (t 0,0) |
  | Yahoo-GC 2024–26 | 335, +0,131, +43,8, t 1,71, −11,2 | +0,101, +34,4, t 1,39, −12,7 | 307, +0,113, +34,8, t 1,42, −11,0 | 37 Tr.: +0,59 → +0,43 R (t −0,9) |
  Lesart: Trades, die übers Wochenende offen sind, sind mit Ø +0,45…+0,59 R sogar **besser** als der Schnitt (es sind Trades, die bis Freitagabend weder Stop noch Ziel erreicht haben, also meist im Plus laufen). Früh schließen bringt nichts (2 von 3 schlechter, |t| < 1); späte Freitags-Signale auslassen kostet in allen drei Abschnitten 7–15 R. Duka/Databento nicht im Repo → Langzeitprüfung offen (Skript nimmt die Daten automatisch mit), am Fazit würde nur ein klar gegenteiliges Ergebnis etwas ändern.
  **Fazit: verworfen.** v1.06 so lassen (Halten übers Wochenende und Freitags-Signale sind in Ordnung). Nicht wiederholen. Keine Regel geändert.

## 02.01.2027 – Wochenlauf (Samstag, erster im Januar → MAE/MFE)
- **Datenstand:** Dukascopy laut bericht.md bis 31.12.2026 21:00 UTC (nur im Runner). BlackBull-Export weiter bis 25.11.2026 16:00 UTC (38 Tage → Export-Bitte oben). Yahoo Tageskerzen bis 31.12.2026, Yahoo-GC H1 bis 31.12. 21:00 UTC. Kein Ordner daten/live/ → Kontoverlauf-Bitte oben.
- **Workflows:** Gold-Forschung 02.01. 06:41 UTC ok, Daten Yahoo 02.01. 06:17 ok (beide per Takt-Dispatch). nas100_ibs und hl_btc weiter disabled_manually (letzte Läufe 10.12. bzw. 09.12.) → keine Lauf-/Fehlerprüfung möglich. Keine Fehler in Forschungs-Skripten, nichts repariert. Diese Woche keine Commits außer den Bot-Journalen.
- **IBS-Signal, Woche 28.–31.12.:** kein Lauf (abgeschaltet) – jeder Handelstag „verpasst“ im Sinne des Schattentests, kein Skriptfehler.
- **IBS-Schattentest:** unverändert eingefroren: 2 abgeschlossene Trades (NAS −194,2, S&P +44,0 Pkt), Treffer 50 %, PF 1,00 vor / 0,93 nach Kosten, Ø 1,5 Tage; offen NAS KAUF 10.12. @ 26.118,2, S&P KAUF 10.12. @ 7.073,0. Regel ≥ 20 Trades & PF > 1,2: 2/20.
- **BTC-Momentum:** keine Läufe seit 09.12. (abgeschaltet); Restposition weiter unbeobachtet (siehe oben).
- **Bericht 52 Wochen vs. Langzeit:** Dukascopy 71 Tr., 42 %, Ø +0,271 R, +19,3 R (seit 2003: 1.392 Tr., Ø +0,129 R); BlackBull 74 Tr., 46 %, Ø +0,334 R (seit 2020 Ø +0,133 R; Daten nur bis 25.11.) → weiter rund doppelt so stark wie der Schnitt. **Kein neues Dukascopy-Signal 10.–31.12.** (drei Wochen ohne Signal – Feiertage, dünnes Volumen; im Backtest nicht ungewöhnlich). Erwartete Live-Bilanz seit 25.11. laut Dukascopy: 2 Trades, −2,0 R. Filter-Beobachtungen im Bericht unverändert ohne Kandidat.
- **Sniper-Vorwärtstest:** BlackBull-Version 0/30 (kein neuer Export, Skript nicht neu gelaufen). Dukascopy-Version (Stand 31.12.): Sniper 2/30 Trades, 0 % Treffer, Ø −1,01 R; v1.06 im selben Zeitraum 2 Trades, Ø −1,01 R. Gleichauf, viel zu früh.
- **Trade-Analyse (a) Live-Abgleich:** kein Kontoverlauf → Abgleich offen, Bitte oben.
- **Trade-Analyse (b) MAE/MFE** (forschung/mae_mfe.py neu gelaufen): BlackBull unverändert (Daten bis 25.11., 438 Trades, Werte wie 05.12.). Yahoo-GC jetzt 319 Trades bis 12/2026 (Ø +0,120 R, 41 %): MFE Median alle / Gewinner / Verlierer 1,03 / 2,39 / 0,40 R; Gewinner mit MAE < 0,67 R 75 %; Stop-Trades vorher ≥ +1 R 17 %, danach doch Teilziel 18 % – praktisch identisch zum Dezember. Neue GC-Trades seit Live-Start: 03.12. 06:00 L Stop, 03.12. 09:00 L Teil+Einstieg (+0,55), 04.12. 19:00 L Zeitstopp (+0,29), 09.12. 20:00 L Stop, 10.12. 19:00 S Stop, 18.12. 09:00 S Zeitstopp (−0,62), 22.12. 04:00 S Stop → 7 Tr., Σ −4,8 R. **Keine neue Hypothese:** Die Verteilung hat sich nicht verändert, und die einzige daraus ableitbare Idee (Wiedereinstieg nach Ausschüttel-Stop) wurde am 05.12. schon geprüft. Deshalb diese Woche eine neue Strategie statt einer MAE/MFE-Hypothese.
- **Idee der Woche (b, neue unabhängige Strategie): Eröffnungslücken-Umkehr Aktienindizes** (forschung/gap_umkehr.py, Ergebnis forschung/gap_umkehr_ergebnis.csv). Logik: Große Über-Nacht-Lücken werden in der Kassa-Sitzung teilweise abgebaut („Nacht gegen Tag“, Lou/Polk/Skouras 2019); ohne Über-Nacht-Risiko wäre das unabhängig vom IBS. Regeln vorab festgelegt: Lücke in ATR14 (Tagesspannen bis Vortag); LONG zur Eröffnung nach Lücke ≤ −k ATR bzw. SHORT nach Lücke ≥ +k ATR, raus zum Schluss; k = 0,5 / 1,0; Kosten 0,02 %; verglichen mit der normalen Eröffnung→Schluss-Drift. **4 Varianten × 3 Märkte = 12 Tests.** Yahoo-Eröffnungskurse erst ab 2000/01 (NDX, DAX) bzw. 2016 (S&P) brauchbar, vorher = Vortagesschluss → S&P nur 2016–20 / 21–26 (nur Hinweis).
  | Regel | NDX A 01–14 (Ø bp, t) | NDX B 15–26 | DAX A 00–14 | DAX B 15–26 | S&P 16–20 | S&P 21–26 |
  |---|---|---|---|---|---|---|
  | LONG nach Lücke ≤ −0,5 ATR | −2,8, t −0,1 (18/J) | +8,4, t +1,0 | −15,9, t −1,2 | +0,9, t +0,5 | −46,9, t −2,9 | −12,9, t −1,3 |
  | SHORT nach Lücke ≥ +0,5 ATR | −14,9, t −1,5 | −5,8, t −0,2 | −14,1, t −1,0 | −12,7, t −2,2 | −47,8, t −4,9 | −12,2, t −1,0 |
  | LONG nach Lücke ≤ −1,0 ATR | +37,5, t +1,7 (3/J) | +16,5, t +0,7 | −32,4, t −0,9 | +0,8, t +0,2 | −99,7, t −2,1 | −51,5, t −1,6 |
  | SHORT nach Lücke ≥ +1,0 ATR | −29,6, t −0,9 | +4,4, t +0,5 | −48,2, t −1,5 | +7,1, t +0,6 | t −0,2 | t −0,1 |
  Lesart: Lücken werden an der Kassa eher **fortgesetzt als geschlossen** (Shorts nach Aufwärtslücken fast überall negativ; NDX schließt nur 27–34 % der Abwärtslücken am selben Tag). Die stark negativen S&P-Werte 2016–20 (t −4,9) sind vermutlich teils Datenfehler (Yahoo-Eröffnung des Index = erster Druck mit noch nicht gehandelten Werten → liegt zu nah am Vortagesschluss, die „Rest-Lücke“ landet im Tagesverlauf); das verzerrt gegen die Umkehr, ändert aber nichts am Bild in NDX/DAX. Einziges durchgehend positives Feld: NDX LONG nach ≥ 1 ATR Abwärtslücke (t 1,7 / 0,7, nur 3–6 Trades/J) – auf DAX und S&P nicht bestätigt, bei 12 Tests Zufall.
  **Fazit: verworfen.** Kein Kandidat, nirgends t > 2 in beiden Zeiträumen. Die Gegenrichtung (Lücke fortsetzen) wäre nachträglich gewählt und auf Index-Eröffnungskursen von Yahoo nicht sauber prüfbar → nicht weiter verfolgen. Nicht wiederholen. Keine Regel geändert.

