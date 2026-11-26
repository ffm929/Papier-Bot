# Claude-Log Gold-Forschung

## Zur Entscheidung (Noman)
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
