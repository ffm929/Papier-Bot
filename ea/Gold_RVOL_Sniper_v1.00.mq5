//+------------------------------------------------------------------+
//| Gold_RVOL_Sniper.mq5  v1.00                                       |
//| Sniper-Variante des Gold_RVOL_Breakout (v1.06), Spezifikation:    |
//| Projekt-Doc backtests/gold-sniper-spec.md (Stand 28.11.2026).     |
//|                                                                  |
//| 1) Signal wie v1.06: H1-Schluss über/unter 20-Kerzen-Hoch/Tief,   |
//|    Tick-Volumen > 1,5 x Median derselben Stunde (20 Tage),        |
//|    nur mit SMA200 (H1), nicht Sonntag (UTC), nicht Serverstunde   |
//|    0-1 (= 23-01 Berlin).                                          |
//| 2) Ruhe-Check: mind. EINES von ADX(14,Wilder) < 21,               |
//|    ATR14/ATR100 < 0,87, Sweep der Gegenseite in den 10 Kerzen     |
//|    davor, kein 2-Tage-Trend in Richtung.                          |
//| 3) Limit 0,5 ATR besser als e0 (= Kurs zur Eröffnung der Kerze    |
//|    nach dem Signal), 12 H1-Kerzen gültig; Löschen, wenn das Ziel   |
//|    vor der Füllung erreicht wird oder ein neues Signal kommt.     |
//| 4) Stop e0 -/+ 1,5 ATR, Ziel e0 +/- 4,0 ATR (am e0 verankert),     |
//|    Teilverkauf 33 % bei Füllkurs + 2,5 ATR, danach Stop auf        |
//|    Füllkurs, Zeitstopp 24 H1-Kerzen ab Füllung.                    |
//| 5) Max. 1 Position ODER 1 Pending-Order. Risiko 1,5 % (Input).    |
//|                                                                  |
//| Bewusst NICHT enthalten (in der Spec verboten): Market-Nachkauf,  |
//| Nachziehen des Stops, mehrere Positionen, Trend-/Session-/Kerzen- |
//| Filter, Einstieg nach Bestätigung/Retest.                         |
//|                                                                  |
//| Läuft standardmäßig NUR auf Demo-Konten (InpAllowLive = false).   |
//| ATR-Wert beim Einstieg wird aus SL/TP zurückgerechnet:            |
//| TP - SL = 5,5 ATR -> kein gespeicherter Zustand nötig (Neustart-  |
//| sicher).                                                          |
//+------------------------------------------------------------------+
#property copyright "Noman / Claude"
#property version   "1.00"
#include <Trade\Trade.mqh>

//--- Einstellbar (laut Spec nur Risiko + Benachrichtigungen)
input double InpRiskPct   = 1.5;    // Risiko pro Trade in % vom Kontostand
input bool   InpTelegram  = true;   // Telegram-Meldungen aktiv
input string InpTgToken   = "";     // Telegram-Bot-Token
input string InpTgChat    = "";     // Telegram-Chat-ID
input bool   InpPush      = false;  // zusätzlich MT5-Push aufs Handy
input long   InpMagic     = 777002; // Magic Number (anders als v1.06!)
input bool   InpAllowLive = false;  // Echtgeld erlauben (bewusst selbst umstellen!)

//--- Feste Parameter laut Spezifikation (nicht optimieren)
#define RANGE_BARS     20      // Ausbruch über/unter 20 H1-Kerzen
#define RVOL_MIN       1.5     // relatives Volumen
#define RVOL_DAYS      20      // Tage für den Volumen-Median
#define TREND_MA       200     // SMA200 H1
#define SL_ATR         1.5     // Stop: e0 -/+ 1,5 ATR
#define TP_ATR         4.0     // Ziel: e0 +/- 4,0 ATR
#define LIMIT_ATR      0.5     // Limit 0,5 ATR besser als e0
#define LIMIT_BARS     12      // Limit gültig 12 H1-Kerzen
#define PART_ATR       2.5     // Teilverkauf bei Füllkurs + 2,5 ATR
#define PART_PCT       33.0    // Anteil Teilverkauf
#define HOLD_BARS      24      // Zeitstopp in H1-Kerzen ab Füllung
#define ADX_LEN        14
#define ADX_MAX        21.0    // Ruhe-Check 1
#define KOMPR_MAX      0.87    // Ruhe-Check 2: ATR14/ATR100
#define SWEEP_BARS     10      // Ruhe-Check 3: Sweep in den 10 Kerzen davor
#define ADX_WARMUP     400     // Kerzen Vorlauf für die Wilder-Glättung

CTrade   trade;
datetime g_lastBar = 0;
int      g_ma      = INVALID_HANDLE;

//+------------------------------------------------------------------+
int OnInit()
{
   bool demo = (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO);
   if(!demo && !InpAllowLive)
   { Alert("Gold_RVOL_Sniper: Echtgeld-Konto, InpAllowLive = false -> EA stoppt."); return INIT_FAILED; }
   if(_Period != PERIOD_H1) Print("Hinweis: EA rechnet immer mit H1, egal welcher Chart-Zeitrahmen.");
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(100);
   g_ma = iMA(_Symbol, PERIOD_H1, TREND_MA, 0, MODE_SMA, PRICE_CLOSE);
   if(g_ma == INVALID_HANDLE) return INIT_FAILED;
   Notify(StringFormat("Gold_RVOL_Sniper v1.00 gestartet auf %s (%s), Risiko %.2f %%, Limit %.1f ATR / %d h, Stop e0-%.1f ATR, Ziel e0+%.1f ATR, Teil %.0f %% @ +%.1f ATR, Zeitstopp %d h",
          _Symbol, demo ? "DEMO" : "LIVE", InpRiskPct, LIMIT_ATR, LIMIT_BARS, SL_ATR, TP_ATR, PART_PCT, PART_ATR, HOLD_BARS));
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason) { if(g_ma != INVALID_HANDLE) IndicatorRelease(g_ma); }

//+------------------------------------------------------------------+
void OnTick()
{
   ManagePending();                       // jede Tick: Ziel vor Füllung? abgelaufen?
   ManagePartial();                       // jede Tick: Teilverkauf + Stop auf Einstieg
   datetime bar = iTime(_Symbol, PERIOD_H1, 0);
   if(bar == 0 || bar == g_lastBar) return;
   g_lastBar = bar;
   ManageTimeStop();                      // neue Kerze: Zeitstopp prüfen
   ManagePending();                       // neue Kerze: Ablauf prüfen
   if(HasPosition()) return;              // max. 1 Position
   // nur zu Beginn der Kerze prüfen (e0 = Kurs zur Eröffnung); nach Neustart mitten in der Kerze nichts nachholen
   if(TimeCurrent() - bar > 600) { Print("Signalprüfung übersprungen: Kerze schon > 10 min alt"); return; }
   CheckSignal();                         // ggf. alte Pending-Order ersetzen
}

//+------------------------------------------------------------------+
//| Hilfen: eigene Position / eigene Pending-Order                    |
//+------------------------------------------------------------------+
bool HasPosition()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      if(PositionGetTicket(i) == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic) return true;
   }
   return false;
}

ulong PendingTicket()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong tk = OrderGetTicket(i);
      if(tk == 0) continue;
      if(OrderGetString(ORDER_SYMBOL) != _Symbol || OrderGetInteger(ORDER_MAGIC) != InpMagic) continue;
      long t = OrderGetInteger(ORDER_TYPE);
      if(t == ORDER_TYPE_BUY_LIMIT || t == ORDER_TYPE_SELL_LIMIT) return tk;
   }
   return 0;
}

void DeletePending(string grund)
{
   ulong tk = PendingTicket();
   if(tk == 0) return;
   double px = OrderGetDouble(ORDER_PRICE_OPEN);
   if(trade.OrderDelete(tk)) Notify(StringFormat("Limit-Order @ %.2f gelöscht: %s", px, grund));
   else Print("Löschen fehlgeschlagen: ", trade.ResultRetcodeDescription());
}

//+------------------------------------------------------------------+
//| Pending-Order: löschen, wenn Ziel vor Füllung erreicht oder        |
//| 12 H1-Kerzen abgelaufen (Kerzen i+1 ... i+12).                     |
//+------------------------------------------------------------------+
void ManagePending()
{
   ulong tk = PendingTicket();
   if(tk == 0 || !OrderSelect(tk)) return;
   bool buy  = (OrderGetInteger(ORDER_TYPE) == ORDER_TYPE_BUY_LIMIT);
   double tp = OrderGetDouble(ORDER_TP);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   if(tp > 0 && ((buy && bid >= tp) || (!buy && bid <= tp)))
   { DeletePending("Ziel vor der Füllung erreicht"); return; }
   datetime setup = (datetime)OrderGetInteger(ORDER_TIME_SETUP);
   int bars = iBarShift(_Symbol, PERIOD_H1, setup, false);   // abgeschlossene H1-Kerzen seit Platzierung
   if(bars >= LIMIT_BARS) DeletePending(StringFormat("nicht gefüllt nach %d H1-Kerzen", LIMIT_BARS));
}

//+------------------------------------------------------------------+
//| Zeitstopp: 24 H1-Kerzen ab Füllung                                 |
//+------------------------------------------------------------------+
void ManageTimeStop()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong tk = PositionGetTicket(i);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      if(iBarShift(_Symbol, PERIOD_H1, opened, false) < HOLD_BARS) continue;
      double pr = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      bool buy = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
      double kurs = buy ? SymbolInfoDouble(_Symbol, SYMBOL_BID) : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if(trade.PositionClose(tk))
         Notify(StringFormat("Zeitstopp (%d h): geschlossen @ %.2f | Ergebnis %+.2f %s | Kontostand ca. %.2f %s",
                HOLD_BARS, trade.ResultPrice() > 0 ? trade.ResultPrice() : kurs, pr, AccountInfoString(ACCOUNT_CURRENCY),
                AccountInfoDouble(ACCOUNT_BALANCE) + pr, AccountInfoString(ACCOUNT_CURRENCY)));
      else Print("Zeitstopp fehlgeschlagen: ", trade.ResultRetcodeDescription());
   }
}

//+------------------------------------------------------------------+
//| Teilverkauf 33 % bei Füllkurs + 2,5 ATR, dann Stop auf Füllkurs.   |
//| ATR = (TP - SL) / 5,5, solange der SL noch der ursprüngliche ist.  |
//+------------------------------------------------------------------+
void ManagePartial()
{
   double minLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong tk = PositionGetTicket(i);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      double open = PositionGetDouble(POSITION_PRICE_OPEN), sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double vol  = PositionGetDouble(POSITION_VOLUME);
      if(sl <= 0 || tp <= 0 || MathAbs(sl - open) < 2 * pt) continue;          // schon auf Einstieg -> erledigt
      int dir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      if((sl - open) * dir > 0) continue;                                     // SL schon im Gewinn
      double atr  = MathAbs(tp - sl) / (SL_ATR + TP_ATR);
      double trig = open + dir * PART_ATR * atr;
      double px   = (dir == 1) ? SymbolInfoDouble(_Symbol, SYMBOL_BID) : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if((px - trig) * dir < 0) continue;
      double part = PartLot(vol, step, minLot);
      if(part <= 0)
      {  // zu klein zum Teilen: laut Spec trotzdem Stop auf Einstieg
         if(trade.PositionModify(tk, NormalizeDouble(open, dg), tp))
            Notify(StringFormat("+%.1f ATR erreicht (Lot zu klein für Teilverkauf): Stop auf Einstieg %.2f", PART_ATR, open));
         continue;
      }
      if(trade.PositionClosePartial(tk, part))
      {
         double got = 0, gewinn = 0; bool gefunden = false;
         for(int w = 0; w < 10 && !gefunden; w++)
         {
            if(HistorySelectByPosition(tk))
               for(int k = HistoryDealsTotal() - 1; k >= 0; k--)
               {
                  ulong d = HistoryDealGetTicket(k);
                  long en = HistoryDealGetInteger(d, DEAL_ENTRY);
                  if((en == DEAL_ENTRY_OUT || en == DEAL_ENTRY_OUT_BY) && MathAbs(HistoryDealGetDouble(d, DEAL_VOLUME) - part) < step / 2)
                  { got = HistoryDealGetDouble(d, DEAL_PRICE); gewinn = DealResult(d); gefunden = true; break; }
               }
            if(!gefunden) Sleep(300);
         }
         if(!gefunden) { got = px; gewinn = Profit(dir == 1 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, part, open, px); }
         string cur = AccountInfoString(ACCOUNT_CURRENCY);
         double rest = Profit(dir == 1 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, vol - part, open, tp);
         if(trade.PositionModify(tk, NormalizeDouble(open, dg), tp))
            Notify(StringFormat("Teilverkauf %.2f Lot @ %.2f: %+.2f %s gesichert\nRest %.2f Lot, Stop jetzt auf Einstieg %.2f\nBei Ziel %.2f kommen noch %+.2f %s dazu",
                   part, got, gewinn, cur, vol - part, open, tp, rest, cur));
         else
            Notify(StringFormat("Teilverkauf %.2f Lot @ %.2f, ABER Stop-Verschiebung fehlgeschlagen: %s", part, got, trade.ResultRetcodeDescription()));
      }
      else Print("Teilverkauf fehlgeschlagen: ", trade.ResultRetcodeDescription());
   }
}

//+------------------------------------------------------------------+
//| Indikatoren (alle auf abgeschlossenen H1-Kerzen, shift >= 1)       |
//+------------------------------------------------------------------+
double TrueRange(int s)
{
   double h = iHigh(_Symbol, PERIOD_H1, s), l = iLow(_Symbol, PERIOD_H1, s), pc = iClose(_Symbol, PERIOD_H1, s + 1);
   return MathMax(h - l, MathMax(MathAbs(h - pc), MathAbs(l - pc)));
}

// einfacher Mittelwert der True Range der Kerzen s ... s+n-1
double AtrSma(int s, int n)
{
   double sum = 0;
   for(int k = s; k < s + n; k++) sum += TrueRange(k);
   return sum / n;
}

// ADX nach Wilder (Glättung alpha = 1/14), berechnet bis Kerze s (inkl.)
double AdxWilder(int s)
{
   int start = s + ADX_WARMUP;
   if(iBars(_Symbol, PERIOD_H1) < start + 2) return -1;
   double sTr = 0, sP = 0, sM = 0, adx = 0; bool init = false, initAdx = false;
   for(int k = start; k >= s; k--)
   {
      double h = iHigh(_Symbol, PERIOD_H1, k), l = iLow(_Symbol, PERIOD_H1, k);
      double ph = iHigh(_Symbol, PERIOD_H1, k + 1), pl = iLow(_Symbol, PERIOD_H1, k + 1);
      double up = h - ph, dn = pl - l;
      double pdm = (up > dn && up > 0) ? up : 0;
      double ndm = (dn > up && dn > 0) ? dn : 0;
      double tr = TrueRange(k);
      if(!init) { sTr = tr; sP = pdm; sM = ndm; init = true; }
      else { sTr += (tr - sTr) / ADX_LEN; sP += (pdm - sP) / ADX_LEN; sM += (ndm - sM) / ADX_LEN; }
      if(sTr <= 0) continue;
      double pdi = 100 * sP / sTr, ndi = 100 * sM / sTr;
      double dx = (pdi + ndi > 0) ? 100 * MathAbs(pdi - ndi) / (pdi + ndi) : 0;
      if(!initAdx) { adx = dx; initAdx = true; } else adx += (dx - adx) / ADX_LEN;
   }
   return adx;
}

// Sweep der Gegenseite in den Kerzen s+1 ... s+SWEEP_BARS (vor der Signalkerze s)
bool SweepGegenseite(int s, int dir)
{
   for(int k = s + 1; k <= s + SWEEP_BARS; k++)
   {
      if(dir == 1)
      {
         int idx = iLowest(_Symbol, PERIOD_H1, MODE_LOW, RANGE_BARS, k + 1);
         if(idx < 0) continue;
         double ll = iLow(_Symbol, PERIOD_H1, idx);
         if(iLow(_Symbol, PERIOD_H1, k) < ll && iClose(_Symbol, PERIOD_H1, k) > ll) return true;
      }
      else
      {
         int idx = iHighest(_Symbol, PERIOD_H1, MODE_HIGH, RANGE_BARS, k + 1);
         if(idx < 0) continue;
         double hh = iHigh(_Symbol, PERIOD_H1, idx);
         if(iHigh(_Symbol, PERIOD_H1, k) > hh && iClose(_Symbol, PERIOD_H1, k) < hh) return true;
      }
   }
   return false;
}

// 2-Tage-Trend in Richtung: Vortag UND Vorvortag je höheres Hoch, Tief, Schluss (Short spiegelbildlich)
bool ZweiTageTrend(datetime sigBar, int dir)
{
   int d0 = iBarShift(_Symbol, PERIOD_D1, sigBar, false);    // Tag der Signalkerze
   if(d0 < 0) return false;
   int d1 = d0 + 1, d2 = d0 + 2, d3 = d0 + 3;
   if(iBars(_Symbol, PERIOD_D1) <= d3) return false;
   bool t1, t2;
   if(dir == 1)
   {
      t1 = iHigh(_Symbol, PERIOD_D1, d1) > iHigh(_Symbol, PERIOD_D1, d2) && iLow(_Symbol, PERIOD_D1, d1) > iLow(_Symbol, PERIOD_D1, d2) && iClose(_Symbol, PERIOD_D1, d1) > iClose(_Symbol, PERIOD_D1, d2);
      t2 = iHigh(_Symbol, PERIOD_D1, d2) > iHigh(_Symbol, PERIOD_D1, d3) && iLow(_Symbol, PERIOD_D1, d2) > iLow(_Symbol, PERIOD_D1, d3) && iClose(_Symbol, PERIOD_D1, d2) > iClose(_Symbol, PERIOD_D1, d3);
   }
   else
   {
      t1 = iHigh(_Symbol, PERIOD_D1, d1) < iHigh(_Symbol, PERIOD_D1, d2) && iLow(_Symbol, PERIOD_D1, d1) < iLow(_Symbol, PERIOD_D1, d2) && iClose(_Symbol, PERIOD_D1, d1) < iClose(_Symbol, PERIOD_D1, d2);
      t2 = iHigh(_Symbol, PERIOD_D1, d2) < iHigh(_Symbol, PERIOD_D1, d3) && iLow(_Symbol, PERIOD_D1, d2) < iLow(_Symbol, PERIOD_D1, d3) && iClose(_Symbol, PERIOD_D1, d2) < iClose(_Symbol, PERIOD_D1, d3);
   }
   return t1 && t2;
}

double MedianVolSameHour()
{
   MqlDateTime ref; TimeToStruct(iTime(_Symbol, PERIOD_H1, 1), ref);
   double v[]; int found = 0;
   ArrayResize(v, RVOL_DAYS);
   for(int s = 2; s < 24 * (RVOL_DAYS + 15) && found < RVOL_DAYS; s++)
   {
      datetime t = iTime(_Symbol, PERIOD_H1, s);
      if(t == 0) break;
      MqlDateTime dt; TimeToStruct(t, dt);
      if(dt.hour != ref.hour) continue;
      v[found++] = (double)iVolume(_Symbol, PERIOD_H1, s);
   }
   if(found < RVOL_DAYS) return -1;
   ArraySort(v);
   return (found % 2 == 1) ? v[found / 2] : (v[found / 2 - 1] + v[found / 2]) / 2.0;
}

//+------------------------------------------------------------------+
//| Signal + Ruhe-Check + Limit-Order                                  |
//+------------------------------------------------------------------+
void CheckSignal()
{
   // --- 1) Signal wie v1.06 (Signalkerze = shift 1)
   double c1 = iClose(_Symbol, PERIOD_H1, 1);
   int hiIdx = iHighest(_Symbol, PERIOD_H1, MODE_HIGH, RANGE_BARS, 2);
   int loIdx = iLowest(_Symbol, PERIOD_H1, MODE_LOW, RANGE_BARS, 2);
   if(hiIdx < 0 || loIdx < 0) return;
   double hi = iHigh(_Symbol, PERIOD_H1, hiIdx), lo = iLow(_Symbol, PERIOD_H1, loIdx);
   int dir = (c1 > hi) ? 1 : (c1 < lo ? -1 : 0);
   if(dir == 0) return;

   double med = MedianVolSameHour();
   if(med <= 0) return;
   double rvol = (double)iVolume(_Symbol, PERIOD_H1, 1) / med;
   if(rvol <= RVOL_MIN) return;

   datetime sigBar = iTime(_Symbol, PERIOD_H1, 1);
   MqlDateTime srv; TimeToStruct(sigBar, srv);
   if(srv.hour == 0 || srv.hour == 1) { Print("Signal gefiltert: Rollover-Zeit"); return; }
   MqlDateTime utc; TimeToStruct(sigBar - (TimeTradeServer() - TimeGMT()), utc);
   if(utc.day_of_week == 0) { Print("Signal gefiltert: Sonntag (UTC)"); return; }

   double ma[1];
   if(CopyBuffer(g_ma, 0, 1, 1, ma) != 1) return;
   if(dir * (c1 - ma[0]) <= 0) { Print(StringFormat("Signal gefiltert: gegen SMA%d (%.2f)", TREND_MA, ma[0])); return; }

   // --- 2) Ruhe-Check: mindestens eine Bedingung
   double atr14 = AtrSma(1, 14), atr100 = AtrSma(1, 100);
   if(atr14 <= 0 || atr100 <= 0) return;
   double adx   = AdxWilder(1);
   bool   rAdx  = (adx >= 0 && adx < ADX_MAX);
   bool   rKomp = (atr14 / atr100 < KOMPR_MAX);
   bool   rSwp  = SweepGegenseite(1, dir);
   bool   rTag  = !ZweiTageTrend(sigBar, dir);
   string check = StringFormat("ADX %.1f%s | ATR14/100 %.2f%s | Sweep %s | 2-Tage-Trend %s",
                  adx, rAdx ? " ok" : "", atr14 / atr100, rKomp ? " ok" : "", rSwp ? "ja ok" : "nein", rTag ? "nein ok" : "ja");
   if(!(rAdx || rKomp || rSwp || rTag))
   { Notify(StringFormat("%s-Signal verworfen (heißer Ausbruch): %s", dir == 1 ? "LONG" : "SHORT", check)); return; }

   // --- 3) neues gültiges Signal ersetzt eine alte Pending-Order
   if(PendingTicket() != 0) DeletePending("neues Signal");

   // --- 4) Preise: e0 = aktueller Kurs zur Eröffnung der Kerze nach dem Signal
   int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double e0  = (dir == 1) ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double lim = NormalizeDouble(e0 - dir * LIMIT_ATR * atr14, dg);
   double sl  = NormalizeDouble(e0 - dir * SL_ATR * atr14, dg);
   double tp  = NormalizeDouble(e0 + dir * TP_ATR * atr14, dg);

   // Mindestabstand des Brokers prüfen
   double pt = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   long stopsLvl = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL);
   if(stopsLvl > 0 && MathAbs(e0 - lim) < stopsLvl * pt) { Print("Limit zu nah am Kurs (Stops-Level)"); return; }

   // --- 5) Lot aus Risiko: Abstand Limit -> Stop (≈ 1,0 ATR)
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickVal  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   double riskMoney = AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0;
   double lossPerLot = MathAbs(lim - sl) / tickSize * tickVal;
   if(lossPerLot <= 0) return;
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double lots = MathRound(riskMoney / lossPerLot / step) * step;
   lots = MathMin(lots, SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX));
   if(lots < SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN) - 1e-9) { Print("Lot zu klein für das Risiko"); return; }
   lots = NormalizeDouble(lots, 2);

   // --- 6) Limit-Order (GTC; Ablauf nach 12 H1-Kerzen löscht ManagePending selbst)
   bool ok = (dir == 1) ? trade.BuyLimit(lots, lim, _Symbol, sl, tp, ORDER_TIME_GTC, 0, "Sniper")
                        : trade.SellLimit(lots, lim, _Symbol, sl, tp, ORDER_TIME_GTC, 0, "Sniper");
   string cur = AccountInfoString(ACCOUNT_CURRENCY);
   if(ok)
   {
      ENUM_ORDER_TYPE ot = (dir == 1) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      Notify(StringFormat("%s-LIMIT %.2f Lot @ %.2f (Kurs %.2f, %d h gültig) | RVOL %.1f\nStop %.2f: %+.2f %s | Ziel %.2f: %+.2f %s\nRuhe-Check: %s",
             dir == 1 ? "BUY" : "SELL", lots, lim, e0, LIMIT_BARS, rvol,
             sl, Profit(ot, lots, lim, sl), cur, tp, Profit(ot, lots, lim, tp), cur, check));
   }
   else Print("Limit-Order fehlgeschlagen: ", trade.ResultRetcodeDescription());
}

//+------------------------------------------------------------------+
// Teil-Lot auf Lot-Stufe runden, mindestens 1 Stufe; Rest muss >= Mindestlot bleiben
double PartLot(double vol, double step, double minLot)
{
   double part = MathRound(vol * PART_PCT / 100.0 / step) * step;
   if(part < minLot) part = minLot;
   if(vol - part < minLot - 1e-9) return 0;
   return NormalizeDouble(part, 2);
}

double Profit(ENUM_ORDER_TYPE ot, double lots, double from, double to)
{
   double p = 0;
   if(!OrderCalcProfit(ot, _Symbol, lots, from, to, p)) return 0;
   return p;
}

double DealResult(ulong deal)
{
   if(deal == 0 || !HistoryDealSelect(deal)) return 0;
   return HistoryDealGetDouble(deal, DEAL_PROFIT) + HistoryDealGetDouble(deal, DEAL_SWAP) + HistoryDealGetDouble(deal, DEAL_COMMISSION);
}

//+------------------------------------------------------------------+
//| Meldungen: Füllung der Limit-Order, Ziel/Stop beim Broker          |
//+------------------------------------------------------------------+
void OnTradeTransaction(const MqlTradeTransaction &tr, const MqlTradeRequest &rq, const MqlTradeResult &rs)
{
   if(tr.type != TRADE_TRANSACTION_DEAL_ADD || tr.deal == 0) return;
   if(!HistoryDealSelect(tr.deal)) return;
   if(HistoryDealGetString(tr.deal, DEAL_SYMBOL) != _Symbol) return;
   long entry = HistoryDealGetInteger(tr.deal, DEAL_ENTRY);
   string cur = AccountInfoString(ACCOUNT_CURRENCY);
   double px = HistoryDealGetDouble(tr.deal, DEAL_PRICE), vol = HistoryDealGetDouble(tr.deal, DEAL_VOLUME);

   if(entry == DEAL_ENTRY_IN && HistoryDealGetInteger(tr.deal, DEAL_MAGIC) == InpMagic)
   {
      Notify(StringFormat("Limit gefüllt: %s %.2f Lot @ %.2f – Zeitstopp in %d H1-Kerzen",
             HistoryDealGetInteger(tr.deal, DEAL_TYPE) == DEAL_TYPE_BUY ? "LONG" : "SHORT", vol, px, HOLD_BARS));
      return;
   }
   if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY) return;
   long reason = HistoryDealGetInteger(tr.deal, DEAL_REASON);
   if(reason != DEAL_REASON_TP && reason != DEAL_REASON_SL && reason != DEAL_REASON_SO) return;
   long pid = HistoryDealGetInteger(tr.deal, DEAL_POSITION_ID);
   double res = DealResult(tr.deal), gesamt = 0; bool unser = false;
   if(HistorySelectByPosition(pid))
      for(int i = 0; i < HistoryDealsTotal(); i++)
      {
         ulong d = HistoryDealGetTicket(i);
         if(HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN && HistoryDealGetInteger(d, DEAL_MAGIC) == InpMagic) unser = true;
         gesamt += HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) + HistoryDealGetDouble(d, DEAL_COMMISSION);
      }
   if(!unser) return;
   string was = (reason == DEAL_REASON_TP) ? "Ziel erreicht" : ((reason == DEAL_REASON_SL) ? (res >= -0.01 ? "Rest-Stop auf Einstieg" : "Stop ausgelöst") : "Stop-Out");
   Notify(StringFormat("%s: %.2f Lot @ %.2f -> %+.2f %s\nTrade gesamt: %+.2f %s | Kontostand %.2f %s",
          was, vol, px, res, cur, gesamt, cur, AccountInfoDouble(ACCOUNT_BALANCE), cur));
}

//+------------------------------------------------------------------+
string UrlEnc(string s)
{
   uchar b[]; string o = "";
   int n = StringToCharArray(s, b, 0, -1, CP_UTF8) - 1;
   for(int i = 0; i < n; i++)
   {
      uchar c = b[i];
      if((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '-' || c == '.' || c == '_')
         o += CharToString(c);
      else o += StringFormat("%%%02X", c);
   }
   return o;
}

void Notify(string msg)
{
   Print(msg);
   if(InpPush) SendNotification("Gold-Sniper: " + msg);
   if(InpTelegram && InpTgToken != "" && InpTgChat != "")
   {
      string url  = "https://api.telegram.org/bot" + InpTgToken + "/sendMessage";
      string body = "chat_id=" + InpTgChat + "&text=" + UrlEnc("Gold-Sniper (MT5): " + msg);
      char data[], res[]; string hdr;
      StringToCharArray(body, data, 0, StringLen(body), CP_UTF8);
      if(WebRequest("POST", url, "Content-Type: application/x-www-form-urlencoded\r\n", 5000, data, res, hdr) == -1)
         Print("Telegram fehlgeschlagen (WebRequest-URL in Optionen erlaubt?): ", GetLastError());
   }
}
//+------------------------------------------------------------------+
