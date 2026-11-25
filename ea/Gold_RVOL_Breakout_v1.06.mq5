//+------------------------------------------------------------------+
//| Gold_RVOL_Breakout.mq5                                           |
//| H1-Schluss über/unter dem 20-Kerzen-Hoch/Tief UND Tick-Volumen    |
//| > 1,5 x Median derselben Stunde der letzten 20 Tage -> Einstieg   |
//| zur nächsten Kerze. SL 1,5 ATR, TP 4 ATR, Zeitstopp 24 H1-Kerzen. |
//| v1.02: Teilverkauf 50 %, Rest Stop auf Einstieg.                   |
//| v1.03: Teilverkauf bei +1,5 ATR, Trendfilter (SMA200 H1),          |
//|        keine Signale Sonntag (UTC) und 23-01 Uhr Berlin.           |
//| v1.04: Teilverkauf auch fuer schon offene Positionen des Bots.     |
//| v1.05: Telegram zeigt beim Teilverkauf den echten Betrag.          |
//| v1.06: Mittelweg: Teilverkauf 1/3 bei +2,5 ATR (statt 1/2 bei 1,5); |
//|        Teil-Lot wird gerundet statt abgerundet (mind. 1 Stufe),    |
//|        damit es auch bei 0,02-0,03 Lot einen Teilverkauf gibt.     |
//| Läuft standardmäßig NUR auf Demo-Konten (AllowLive = false).      |
//+------------------------------------------------------------------+
#property copyright "Noman / Claude"
#property version   "1.06"
#include <Trade\Trade.mqh>

input int    InpRange     = 20;     // Range-Länge (H1-Kerzen)
input double InpRvol      = 1.5;    // relatives Volumen mindestens
input int    InpRvolDays  = 20;     // Tage für den Volumen-Median
input double InpSlAtr     = 1.5;    // Stop in ATR
input double InpTpAtr     = 4.0;    // Ziel in ATR
input int    InpHoldBars  = 24;     // Zeitstopp in H1-Kerzen
input double InpRiskPct   = 0.5;    // Risiko pro Trade in % vom Kontostand
input bool   InpRoundLots = true;   // Lot zur nächsten Stufe runden (false = immer abrunden)
input double InpTeilAtr   = 2.5;    // Teilverkauf bei +X ATR (0 = aus)
input int    InpTrendMa   = 200;    // nur mit dem Trend: SMA-Länge H1 (0 = aus)
input bool   InpNoSunday  = true;   // keine Signale am Sonntag (UTC)
input bool   InpNoRollover= true;   // keine Signale 23-01 Uhr Berlin (Server 0-1 Uhr)
input double InpPartPct   = 33.0;   // Anteil Teilverkauf in % (gerundet auf Lot-Stufe, mind. 1 Stufe)
input long   InpMagic     = 777001; // Magic Number
input bool   InpAllowLive = false;  // Echtgeld erlauben (bewusst selbst umstellen!)
input bool   InpPush      = true;   // MT5-Push aufs Handy
input string InpTgToken   = "";     // optional: Telegram-Bot-Token
input string InpTgChat    = "";     // optional: Telegram-Chat-ID

CTrade trade;
datetime g_lastBar = 0;
datetime g_start   = 0;
int      g_ma      = INVALID_HANDLE;   // Teilverkauf nur fuer Positionen ab Start dieser Version

int OnInit()
{
   bool demo = (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO);
   if(!demo && !InpAllowLive)
   { Alert("Gold_RVOL_Breakout: Echtgeld-Konto, AllowLive = false -> EA stoppt."); return INIT_FAILED; }
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(100);
   g_start = TimeCurrent();
   Notify(StringFormat("Gold_RVOL_Breakout v1.06 gestartet auf %s (%s), Risiko %.2f %%, Teilverkauf %.0f %% bei %.1f ATR, Trend-SMA %d, ohne Sonntag %s, ohne Rollover %s",
          _Symbol, demo ? "DEMO" : "LIVE", InpRiskPct, InpPartPct, InpTeilAtr, InpTrendMa, InpNoSunday ? "ja" : "nein", InpNoRollover ? "ja" : "nein"));
   if(InpTrendMa > 0) { g_ma = iMA(_Symbol, PERIOD_H1, InpTrendMa, 0, MODE_SMA, PRICE_CLOSE); if(g_ma == INVALID_HANDLE) return INIT_FAILED; }
   return INIT_SUCCEEDED;
}

void OnTick()
{
   ManagePartial();
   datetime bar = iTime(_Symbol, PERIOD_H1, 0);
   if(bar == 0 || bar == g_lastBar) return;
   g_lastBar = bar;
   ManageTimeStop();
   if(HasPosition()) return;
   CheckSignal();
}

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

void ManageTimeStop()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong tk = PositionGetTicket(i);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      int bars = iBarShift(_Symbol, PERIOD_H1, opened, false);   // volle H1-Kerzen seit Einstieg
      if(bars >= InpHoldBars)
      {
         double pr = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
         bool buy = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
         double kurs = buy ? SymbolInfoDouble(_Symbol, SYMBOL_BID) : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
         if(trade.PositionClose(tk))
            Notify(StringFormat("Zeitstopp: Rest geschlossen @ %.2f | Ergebnis Rest %+.2f %s | Kontostand %.2f %s",
                   trade.ResultPrice() > 0 ? trade.ResultPrice() : kurs, pr, AccountInfoString(ACCOUNT_CURRENCY),
                   AccountInfoDouble(ACCOUNT_BALANCE) + pr, AccountInfoString(ACCOUNT_CURRENCY)));
      }
   }
}

// Teilverkauf: bei +InpTeilAtr ATR InpPartPct % schliessen, Rest-Stop auf Einstieg.
// ATR beim Einstieg = Abstand Einstieg-SL / InpSlAtr. Steht der SL schon auf dem Einstieg, ist der Teilverkauf erledigt.
void ManagePartial()
{
   if(InpTeilAtr <= 0 || InpPartPct <= 0) return;
   double minLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong tk = PositionGetTicket(i);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      double open = PositionGetDouble(POSITION_PRICE_OPEN), sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double vol = PositionGetDouble(POSITION_VOLUME);
      if(sl <= 0 || MathAbs(sl - open) < 2 * pt) continue;                          // kein SL oder schon auf Einstieg
      int dir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      if((sl - open) * dir > 0) continue;                                           // SL bereits im Gewinn
      double atr = MathAbs(open - sl) / InpSlAtr;
      double trig = open + dir * InpTeilAtr * atr;
      double px = (dir == 1) ? SymbolInfoDouble(_Symbol, SYMBOL_BID) : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if((px - trig) * dir < 0) continue;
      double part = PartLot(vol, step, minLot);
      if(part < minLot - 1e-9 || vol - part < minLot - 1e-9) continue;                          // zu klein zum Teilen -> normal weiter
      if(trade.PositionClosePartial(tk, part))
      {
         // Broker liefert ResultDeal/ResultPrice teils als 0 -> Deal aus der Historie holen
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
         if(!gefunden)   // Notloesung: Schaetzung zum aktuellen Kurs
         { got = px; gewinn = Profit(dir == 1 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, part, open, px); }
         string cur = AccountInfoString(ACCOUNT_CURRENCY);
         double rest = Profit(dir == 1 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, vol - part, open, tp);
         if(trade.PositionModify(tk, NormalizeDouble(open, dg), tp))
            Notify(StringFormat("Teilverkauf %.2f Lot @ %.2f: %+.2f %s gesichert\nRest %.2f Lot, Stop jetzt auf Einstieg %.2f (kein Verlust mehr)\nBei Ziel %.2f kommen noch %+.2f %s dazu",
                   part, got, gewinn, cur, vol - part, open, tp, rest, cur));
         else
            Notify(StringFormat("Teilverkauf %.2f Lot @ %.2f, ABER Stop-Verschiebung fehlgeschlagen: %s",
                   part, got, trade.ResultRetcodeDescription()));
      }
      else Print("Teilverkauf fehlgeschlagen: ", trade.ResultRetcodeDescription());
   }
}

double MedianVolSameHour()
{
   MqlDateTime ref; TimeToStruct(iTime(_Symbol, PERIOD_H1, 1), ref);
   double v[]; int found = 0;
   ArrayResize(v, InpRvolDays);
   for(int s = 2; s < 24 * (InpRvolDays + 15) && found < InpRvolDays; s++)
   {
      datetime t = iTime(_Symbol, PERIOD_H1, s);
      if(t == 0) break;
      MqlDateTime dt; TimeToStruct(t, dt);
      if(dt.hour != ref.hour) continue;
      v[found++] = (double)iVolume(_Symbol, PERIOD_H1, s);
   }
   if(found < InpRvolDays) return -1;
   ArraySort(v);
   return (found % 2 == 1) ? v[found / 2] : (v[found / 2 - 1] + v[found / 2]) / 2.0;
}

double Atr14()
{
   double sum = 0;
   for(int s = 1; s <= 14; s++)
   {
      double h = iHigh(_Symbol, PERIOD_H1, s), l = iLow(_Symbol, PERIOD_H1, s), pc = iClose(_Symbol, PERIOD_H1, s + 1);
      sum += MathMax(h - l, MathMax(MathAbs(h - pc), MathAbs(l - pc)));
   }
   return sum / 14.0;
}

void CheckSignal()
{
   double c1 = iClose(_Symbol, PERIOD_H1, 1);
   int hiIdx = iHighest(_Symbol, PERIOD_H1, MODE_HIGH, InpRange, 2);
   int loIdx = iLowest(_Symbol, PERIOD_H1, MODE_LOW, InpRange, 2);
   if(hiIdx < 0 || loIdx < 0) return;
   double hi = iHigh(_Symbol, PERIOD_H1, hiIdx), lo = iLow(_Symbol, PERIOD_H1, loIdx);
   int dir = (c1 > hi) ? 1 : (c1 < lo ? -1 : 0);
   if(dir == 0) return;

   double med = MedianVolSameHour();
   if(med <= 0) return;
   double rvol = (double)iVolume(_Symbol, PERIOD_H1, 1) / med;
   if(rvol <= InpRvol) return;

   // v1.03-Filter
   datetime sigBar = iTime(_Symbol, PERIOD_H1, 1);
   MqlDateTime srv; TimeToStruct(sigBar, srv);
   if(InpNoRollover && (srv.hour == 0 || srv.hour == 1))
   { Print("Signal gefiltert: Rollover-Zeit"); return; }
   if(InpNoSunday)
   {
      MqlDateTime utc; TimeToStruct(sigBar - (TimeTradeServer() - TimeGMT()), utc);
      if(utc.day_of_week == 0) { Print("Signal gefiltert: Sonntag"); return; }
   }
   if(InpTrendMa > 0)
   {
      double ma[1];
      if(CopyBuffer(g_ma, 0, 1, 1, ma) != 1) return;
      if(dir * (c1 - ma[0]) <= 0) { Print(StringFormat("Signal gefiltert: gegen den Trend (SMA %.2f)", ma[0])); return; }
   }

   double atr = Atr14();
   if(atr <= 0) return;
   double price = (dir == 1) ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double sl = NormalizeDouble(price - dir * InpSlAtr * atr, dg);
   double tp = NormalizeDouble(price + dir * InpTpAtr * atr, dg);

   // Lotgröße aus Risiko: Verlust pro Lot = Abstand / TickSize * TickValue
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickVal  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   double riskMoney = AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0;
   double lossPerLot = (InpSlAtr * atr) / tickSize * tickVal;
   if(lossPerLot <= 0) return;
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double raw  = riskMoney / lossPerLot / step;                        // Lot in Stufen (z. B. 0,01)
   double lots = (InpRoundLots ? MathRound(raw) : MathFloor(raw)) * step;
   lots = MathMin(lots, SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX));
   if(lots < SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN)) { Print("Lot zu klein für das Risiko"); return; }

   bool ok = (dir == 1) ? trade.Buy(lots, _Symbol, 0, sl, tp) : trade.Sell(lots, _Symbol, 0, sl, tp);
   if(ok)
   {
      ENUM_ORDER_TYPE ot = (dir == 1) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      double ein = trade.ResultPrice() > 0 ? trade.ResultPrice() : price;
      string cur = AccountInfoString(ACCOUNT_CURRENCY);
      double pSl = Profit(ot, lots, ein, sl);
      string plan;
      double minLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
      double part = PartLot(lots, step, minLot);
      if(InpTeilAtr > 0 && part >= minLot - 1e-9 && lots - part >= minLot - 1e-9)
      {
         double trig = NormalizeDouble(ein + dir * InpTeilAtr * atr, dg);
         double pPart = Profit(ot, part, ein, trig), pRest = Profit(ot, lots - part, ein, tp);
         plan = StringFormat("Teilverkauf %.2f Lot bei %.2f: %+.2f %s\nZiel %.2f (Rest %.2f Lot): %+.2f %s\nGesamt bei Ziel: %+.2f %s\nStop %.2f: %+.2f %s (nach Teilverkauf Rest-Stop auf Einstieg)",
                             part, trig, pPart, cur, tp, lots - part, pRest, cur, pPart + pRest, cur, sl, pSl, cur);
      }
      else
         plan = StringFormat("Ziel %.2f: %+.2f %s\nStop %.2f: %+.2f %s (kein Teilverkauf, Lot zu klein)",
                             tp, Profit(ot, lots, ein, tp), cur, sl, pSl, cur);
      Notify(StringFormat("%s %.2f Lot @ %.2f | RVOL %.1f\n%s", dir == 1 ? "LONG" : "SHORT", lots, ein, rvol, plan));
   }
   else
      Print("Order fehlgeschlagen: ", trade.ResultRetcodeDescription());
}

//+------------------------------------------------------------------+
// v1.06: Teil-Lot auf die naechste Lot-Stufe runden, mindestens 1 Stufe (bzw. Mindestlot).
// Beispiele bei 33 %: 0,02 -> 0,01 | 0,03 -> 0,01 | 0,05 -> 0,02 | 0,10 -> 0,03
double PartLot(double vol, double step, double minLot)
{
   double part = MathRound(vol * InpPartPct / 100.0 / step) * step;
   if(part < minLot) part = minLot;
   if(vol - part < minLot - 1e-9) return 0;     // Rest waere zu klein -> kein Teilverkauf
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

// Meldung, wenn Ziel oder Stop beim Broker ausloest (Teilverkauf/Zeitstopp melden sich selbst)
void OnTradeTransaction(const MqlTradeTransaction &tr, const MqlTradeRequest &rq, const MqlTradeResult &rs)
{
   if(tr.type != TRADE_TRANSACTION_DEAL_ADD || tr.deal == 0) return;
   if(!HistoryDealSelect(tr.deal)) return;
   if(HistoryDealGetString(tr.deal, DEAL_SYMBOL) != _Symbol) return;
   long entry = HistoryDealGetInteger(tr.deal, DEAL_ENTRY);
   if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY) return;
   long reason = HistoryDealGetInteger(tr.deal, DEAL_REASON);
   if(reason != DEAL_REASON_TP && reason != DEAL_REASON_SL && reason != DEAL_REASON_SO) return;
   double res = DealResult(tr.deal), px = HistoryDealGetDouble(tr.deal, DEAL_PRICE), vol = HistoryDealGetDouble(tr.deal, DEAL_VOLUME);
   long pid = HistoryDealGetInteger(tr.deal, DEAL_POSITION_ID);
   // gehoert die Position zu diesem Bot? (Einstiegs-Deal mit unserer Magic) + Gesamtergebnis des Trades
   double gesamt = 0; bool unser = false;
   if(HistorySelectByPosition(pid))
      for(int i = 0; i < HistoryDealsTotal(); i++)
      {
         ulong d = HistoryDealGetTicket(i);
         if(HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN && HistoryDealGetInteger(d, DEAL_MAGIC) == InpMagic) unser = true;
         gesamt += HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) + HistoryDealGetDouble(d, DEAL_COMMISSION);
      }
   if(!unser) return;
   string cur = AccountInfoString(ACCOUNT_CURRENCY);
   string was = (reason == DEAL_REASON_TP) ? "Ziel erreicht" : ((reason == DEAL_REASON_SL) ? (res >= -0.01 ? "Rest-Stop auf Einstieg" : "Stop ausgeloest") : "Stop-Out");
   Notify(StringFormat("%s: %.2f Lot @ %.2f -> %+.2f %s\nTrade gesamt: %+.2f %s | Kontostand %.2f %s",
          was, vol, px, res, cur, gesamt, cur, AccountInfoDouble(ACCOUNT_BALANCE), cur));
}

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
   if(InpPush) SendNotification("Gold-RVOL: " + msg);
   if(InpTgToken != "" && InpTgChat != "")
   {
      string url = "https://api.telegram.org/bot" + InpTgToken + "/sendMessage";
      string body = "chat_id=" + InpTgChat + "&text=" + UrlEnc("Gold-RVOL (MT5): " + msg);
      char data[], res[]; string hdr;
      StringToCharArray(body, data, 0, StringLen(body), CP_UTF8);
      WebRequest("POST", url, "Content-Type: application/x-www-form-urlencoded\r\n", 5000, data, res, hdr);
   }
}
