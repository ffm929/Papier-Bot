//+------------------------------------------------------------------+
//| EURUSD_Sniper_Melder_v1.00.mq5 (Version 1.01, Dateiname bleibt fuer das Update)                                 |
//| Sniper-Entries EURUSD -> Telegram, mit BlackBull-Kursen.          |
//| NUR MELDUNGEN: dieser EA sendet KEINE Orders (kein Trade-Code).   |
//| Darf deshalb auch auf dem Live-/Signal-Konto mitlaufen: es gibt   |
//| nichts, was Signal-Abonnenten kopieren koennten.                  |
//|                                                                  |
//| Regeln 1:1 wie sniper_eurusd.py (Papier-Bot, Regeln v1 + runde    |
//| Zahlen), nur Kurse von BlackBull statt Yahoo (Wunsch Noman        |
//| 11.12.2026: gleiche Zonen wie im eigenen Chart).                  |
//|  1. Trend: Tageskerzen (BlackBull-Tag = 17:00 New York), Short    |
//|     nur bei Schluss < EMA20 und EMA20 fallend (vs. vor 5 Tagen).  |
//|  2. Zone 15m: juengstes bestaetigtes Swinghoch (Pivot 3/3, 72 h), |
//|     Impuls >= max(25 Pips, 0,5 ADR14), Strukturbruch (Tief der 12 |
//|     Kerzen davor gebrochen), Zone seitdem unberuehrt.             |
//|  3. Order: h = max(6 Pips, ATR14 15m); Limit = Hoch - h,          |
//|     SL = Hoch + h, TP = Impuls-Tief + 2 Pips; runde Zahlen; CRV>=2|
//|  4. Neue Signale 08-19 Uhr Berlin (Fr bis 16), Limit verfaellt    |
//|     21:00, Trade schliessen 21:30. Keine Signale an Fed/EZB-Tagen,|
//|     NFP-Freitagen, 24.12.-1.1. und News-Tagen (news_sperren.csv   |
//|     aus dem GitHub-Repo).                                         |
//|  5. Hoechstens ein Signal gleichzeitig.                           |
//| v1.01 (14.12.2026): Sofort-Meldung "JETZT einsteigen", sobald der |
//|   Live-Kurs den Einstieg erreicht (Pruefung alle 30 s) - fuer     |
//|   Einstieg per Market-Order statt Limit.                          |
//| Ungetestete Regeln - Spasskonto.                                  |
//+------------------------------------------------------------------+
#property copyright "Noman / Claude"
#property version   "1.01"

input double InpRiskEUR   = 20.0;    // Risiko pro Trade in EUR (fuer die Lot-Angabe)
input string InpTgToken   = "";     // Telegram-Bot-Token
input string InpTgChat    = "";     // Telegram-Chat-ID
input bool   InpPush      = false;  // zusaetzlich MT5-Push aufs Handy
input bool   InpNewsLaden = true;   // News-Sperrtage aus GitHub laden
input string InpNewsURL   = "https://raw.githubusercontent.com/ffm929/Papier-Bot/main/news_sperren.csv";

// ---------------- Parameter wie im Python-Bot
#define EMA_N     20
#define PIV       3
#define LOOK_H    72
#define IMP_MIN   25.0
#define IMP_ADR   0.5
#define BOS_N     12
#define HALF_MIN  6.0
#define HALF_ATR  1.0
#define TP_BUF    2.0
#define MIN_CRV   2.0
#define MIN_DIST  3.0
#define RUND_ZONE 6.0
#define RUND_SL   10.0
#define RUND_TP   2.0
#define START_H   8
#define END_H     19
#define FRI_END_H 16
#define N15       400
#define NDAYS     64

const double PIP = 0.0001;

string FED[] = {"2026-12-09","2027-01-27","2027-03-17","2027-04-28","2027-06-09","2027-07-28","2027-09-15",
                "2027-10-27","2027-11-17","2027-12-15"};
string EZB[] = {"2026-12-17","2027-02-04","2027-03-18","2027-04-29","2027-06-10","2027-07-22","2027-09-09",
                "2027-10-28","2027-12-16"};

// ---------------- Zustand (ein Signal gleichzeitig)
int      g_status = 0;        // 0 nichts, 1 offen (Limit), 2 aktiv (ausgeloest)
bool     g_live = false;      // Sofort-Meldung fuer dieses Signal schon gesendet
int      g_dir = 0;
double   g_entry, g_sl, g_tp, g_lots, g_crv, g_stop;
datetime g_zone = 0;          // Zeit der Swing-Kerze (UTC)
datetime g_cancel = 0, g_close = 0, g_last = 0;   // UTC
datetime g_lastBar = 0;       // zuletzt verarbeitete 15m-Kerze (UTC)
datetime g_doneZone = 0; int g_doneDir = 0;       // abgeschlossene Zone nicht erneut melden
string   g_news[];            // EURUSD-Sperrtage "YYYY-MM-DD|Grund"
string   g_newsTag = "";

//+------------------------------------------------------------------+
//| Zeit                                                             |
//+------------------------------------------------------------------+
long ServerOffset()   // Serverzeit - UTC, auf volle Stunden
{
   long d = (long)(TimeTradeServer() - TimeGMT());
   return (long)MathRound(d / 3600.0) * 3600;
}

datetime LastSunday(int y, int m)   // letzter Sonntag im Monat, 01:00 UTC
{
   MqlDateTime s; s.year = y; s.mon = m + 1; s.day = 1; s.hour = 0; s.min = 0; s.sec = 0;
   if(m == 12) { s.year = y + 1; s.mon = 1; }
   datetime t = StructToTime(s) - 86400;          // letzter Tag des Monats
   MqlDateTime x; TimeToStruct(t, x);
   t -= x.day_of_week * 86400;
   return t + 3600;
}

datetime Berlin(datetime utc)
{
   MqlDateTime s; TimeToStruct(utc, s);
   bool sommer = utc >= LastSunday(s.year, 3) && utc < LastSunday(s.year, 10);
   return utc + (sommer ? 7200 : 3600);
}

datetime BerlinToUtc(datetime b)   // fuer feste Uhrzeiten (21:00/21:30, nie an Umstellungstagen kritisch)
{
   datetime u = b - 3600;
   if(Berlin(u) != b) u = b - 7200;
   return u;
}

string Tag(datetime berlin) { return TimeToString(berlin, TIME_DATE); }   // "YYYY.MM.DD"
string IsoTag(datetime berlin) { string t = Tag(berlin); StringReplace(t, ".", "-"); return t; }

datetime UmBerlin(datetime utc, int h, int m)   // gleicher Berlin-Tag, Uhrzeit h:m, als UTC
{
   datetime b = Berlin(utc);
   MqlDateTime s; TimeToStruct(b, s); s.hour = h; s.min = m; s.sec = 0;
   return BerlinToUtc(StructToTime(s));
}

bool InListe(string &a[], string k) { for(int i = 0; i < ArraySize(a); i++) if(a[i] == k) return true; return false; }

string Sperre(datetime utc)
{
   datetime b = Berlin(utc);
   MqlDateTime s; TimeToStruct(b, s);
   string k = IsoTag(b);
   if(InListe(FED, k)) return "Fed-Zinsentscheid";
   if(InListe(EZB, k)) return "EZB-Zinsentscheid";
   if((s.mon == 12 && s.day >= 24) || (s.mon == 1 && s.day == 1)) return "Feiertage";
   for(int i = 0; i < ArraySize(g_news); i++)
      if(StringSubstr(g_news[i], 0, 10) == k) return StringSubstr(g_news[i], 11);
   if(s.day_of_week == 5 && s.day <= 7) return "NFP-Freitag";
   return "";
}

bool SignalZeit(datetime utc)
{
   MqlDateTime s; TimeToStruct(Berlin(utc), s);
   if(s.day_of_week == 0 || s.day_of_week == 6) return false;
   int ende = s.day_of_week == 5 ? FRI_END_H : END_H;
   return s.hour >= START_H && s.hour < ende;
}

//+------------------------------------------------------------------+
//| Telegram / News                                                  |
//+------------------------------------------------------------------+
string UrlEnc(string s)
{
   uchar b[]; int n = StringToCharArray(s, b, 0, WHOLE_ARRAY, CP_UTF8) - 1;
   string o = "";
   for(int i = 0; i < n; i++)
   {
      uchar c = b[i];
      if((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~')
         o += CharToString(c);
      else o += StringFormat("%%%02X", c);
   }
   return o;
}

void Melden(string msg)
{
   Print(msg);
   if(InpPush) SendNotification(msg);
   if(InpTgToken == "" || InpTgChat == "") return;
   string url  = "https://api.telegram.org/bot" + InpTgToken + "/sendMessage";
   string body = "chat_id=" + InpTgChat + "&text=" + UrlEnc(msg);
   char data[], res[]; string hdr;
   StringToCharArray(body, data, 0, StringLen(body));
   if(WebRequest("POST", url, "Content-Type: application/x-www-form-urlencoded\r\n", 5000, data, res, hdr) == -1)
      Print("Telegram fehlgeschlagen (WebRequest-URL in Extras > Optionen erlaubt?): ", GetLastError());
}

void NewsLaden()
{
   string heute = IsoTag(Berlin(TimeGMT()));
   if(!InpNewsLaden || g_newsTag == heute) return;
   char data[], res[]; string hdr;
   int code = WebRequest("GET", InpNewsURL, "", 5000, data, res, hdr);
   if(code != 200) { Print("News-Sperrtage nicht geladen (", code, ", ", GetLastError(), ") - URL in Optionen erlauben"); return; }
   string txt = CharArrayToString(res, 0, WHOLE_ARRAY, CP_UTF8);
   string z[]; int n = StringSplit(txt, '\n', z);
   ArrayResize(g_news, 0);
   for(int i = 1; i < n; i++)
   {
      string f[]; if(StringSplit(z[i], ',', f) < 2) continue;
      if(f[0] != "EURUSD") continue;
      string grund = ArraySize(f) >= 3 ? f[2] : "News";
      StringTrimRight(grund);
      int k = ArraySize(g_news); ArrayResize(g_news, k + 1); g_news[k] = f[1] + "|" + grund;
   }
   g_newsTag = heute;
   Print("News-Sperrtage EURUSD geladen: ", ArraySize(g_news));
}

//+------------------------------------------------------------------+
//| Zustand sichern (ueberlebt Neustart / VPS-Migration)             |
//+------------------------------------------------------------------+
string GV(string k) { return "SnMeld_" + _Symbol + "_" + k; }
void Sichern()
{
   GlobalVariableSet(GV("st"), g_status); GlobalVariableSet(GV("live"), g_live ? 1 : 0); GlobalVariableSet(GV("dir"), g_dir);
   GlobalVariableSet(GV("en"), g_entry); GlobalVariableSet(GV("sl"), g_sl); GlobalVariableSet(GV("tp"), g_tp);
   GlobalVariableSet(GV("lots"), g_lots); GlobalVariableSet(GV("crv"), g_crv); GlobalVariableSet(GV("stop"), g_stop);
   GlobalVariableSet(GV("zone"), (double)g_zone); GlobalVariableSet(GV("cancel"), (double)g_cancel);
   GlobalVariableSet(GV("close"), (double)g_close); GlobalVariableSet(GV("last"), (double)g_last);
   GlobalVariableSet(GV("dzone"), (double)g_doneZone); GlobalVariableSet(GV("ddir"), g_doneDir);
}
double GL(string k) { return GlobalVariableCheck(GV(k)) ? GlobalVariableGet(GV(k)) : 0; }
void Laden()
{
   g_status = (int)GL("st"); g_dir = (int)GL("dir"); g_entry = GL("en"); g_sl = GL("sl"); g_tp = GL("tp");
   g_lots = GL("lots"); g_crv = GL("crv"); g_stop = GL("stop");
   g_zone = (datetime)GL("zone"); g_cancel = (datetime)GL("cancel"); g_close = (datetime)GL("close");
   g_last = (datetime)GL("last"); g_doneZone = (datetime)GL("dzone"); g_live = GL("live") > 0; g_doneDir = (int)GL("ddir");
}

//+------------------------------------------------------------------+
//| Regeln                                                           |
//+------------------------------------------------------------------+
int Trend(MqlRates &d[], int n, double &ema)
{
   ema = 0;
   if(n < EMA_N + 6) return 0;
   double a = 2.0 / (EMA_N + 1), e = d[0].close, e5 = 0;
   for(int i = 0; i < n; i++) { e = a * d[i].close + (1 - a) * e; if(i == n - 6) e5 = e; }
   ema = e;
   double c = d[n - 1].close;
   if(c < e && e < e5) return -1;
   if(c > e && e > e5) return 1;
   return 0;
}

double Adr(MqlRates &d[], int n)
{
   int k = MathMin(14, n); double s = 0;
   for(int i = n - k; i < n; i++) s += d[i].high - d[i].low;
   return k > 0 ? s / k : 0;
}

double Atr15(MqlRates &b[], int n)
{
   double s = 0; int k = 0;
   for(int i = MathMax(1, n - 14); i < n; i++)
   {
      s += MathMax(b[i].high, b[i - 1].close) - MathMin(b[i].low, b[i - 1].close); k++;
   }
   return k > 0 ? s / k : 0;
}

void Rund(int d, double &sl, double &tp)
{
   double g = 50 * PIP;
   double r = MathRound(sl / g) * g;
   if(MathAbs(sl - r) <= RUND_ZONE * PIP) sl = (d == -1) ? r + RUND_SL * PIP : r - RUND_SL * PIP;
   r = MathRound(tp / g) * g;
   if(d == -1 && tp < r && r - tp <= RUND_ZONE * PIP) tp = r + RUND_TP * PIP;
   else if(d == 1 && tp > r && tp - r <= RUND_ZONE * PIP) tp = r - RUND_TP * PIP;
}

// Tageskerzen: nur abgeschlossene Mo-Fr (BlackBull-Tag = 17:00 New York)
int Tage(MqlRates &out[])
{
   MqlRates r[];
   int n = CopyRates(_Symbol, PERIOD_D1, 1, NDAYS + 10, r);
   if(n <= 0) return 0;
   ArrayResize(out, 0);
   for(int i = 0; i < n; i++)
   {
      MqlDateTime s; TimeToStruct(r[i].time, s);
      if(s.day_of_week == 0 || s.day_of_week == 6) continue;
      int k = ArraySize(out); ArrayResize(out, k + 1); out[k] = r[i];
   }
   int m = ArraySize(out);
   if(m > NDAYS)
   {
      MqlRates t[]; ArrayCopy(t, out, 0, m - NDAYS, NDAYS);
      ArrayFree(out); ArrayCopy(out, t); m = NDAYS;
   }
   return m;
}

// sucht das Setup; b = abgeschlossene 15m-Kerzen (aelteste zuerst, Zeit in UTC)
bool Setup(MqlRates &b[], int n, MqlRates &d[], int nd, double &emaOut, double &adrOut)
{
   double ema; int dir = Trend(d, nd, ema);
   emaOut = ema; adrOut = Adr(d, nd);
   if(dir == 0 || n < 60) return false;
   double a = adrOut;
   double impMin = MathMax(IMP_MIN * PIP, IMP_ADR * a);
   double half = MathMax(HALF_MIN * PIP, HALF_ATR * Atr15(b, n));
   int last = n - 1;
   datetime nowT = b[last].time;
   double price = b[last].close;
   for(int p = last - PIV; p > MathMax(PIV + BOS_N, 0); p--)
   {
      if(nowT - b[p].time > LOOK_H * 3600) break;
      double entry, sl, tp;
      if(dir == -1)
      {
         double hp = b[p].high; bool ok = true; int gleich = 0;
         for(int j = p - PIV; j <= p + PIV; j++) { if(b[j].high > hp) ok = false; if(b[j].high == hp) gleich++; }
         if(!ok || gleich > 1) continue;
         double low = b[p + 1].low, high = b[p + 1].high;
         for(int j = p + 1; j <= last; j++) { low = MathMin(low, b[j].low); high = MathMax(high, b[j].high); }
         if(hp - low < impMin) continue;
         double vorTief = b[p - BOS_N].low;
         for(int j = p - BOS_N; j < p; j++) vorTief = MathMin(vorTief, b[j].low);
         if(low >= vorTief) continue;
         entry = hp - half; sl = hp + half;
         if(high >= entry) continue;
         tp = low + TP_BUF * PIP;
         if(entry - price < MIN_DIST * PIP) continue;
      }
      else
      {
         double lp = b[p].low; bool ok = true; int gleich = 0;
         for(int j = p - PIV; j <= p + PIV; j++) { if(b[j].low < lp) ok = false; if(b[j].low == lp) gleich++; }
         if(!ok || gleich > 1) continue;
         double low = b[p + 1].low, high = b[p + 1].high;
         for(int j = p + 1; j <= last; j++) { low = MathMin(low, b[j].low); high = MathMax(high, b[j].high); }
         if(high - lp < impMin) continue;
         double vorHoch = b[p - BOS_N].high;
         for(int j = p - BOS_N; j < p; j++) vorHoch = MathMax(vorHoch, b[j].high);
         if(high <= vorHoch) continue;
         entry = lp + half; sl = lp - half;
         if(low <= entry) continue;
         tp = high - TP_BUF * PIP;
         if(price - entry < MIN_DIST * PIP) continue;
      }
      Rund(dir, sl, tp);
      if((tp - entry) * dir <= 0) continue;
      double crv = MathAbs(tp - entry) / MathAbs(entry - sl);
      if(crv < MIN_CRV) continue;
      if(b[p].time == g_doneZone && dir == g_doneDir) return false;   // diese Zone war schon dran
      g_dir = dir; g_entry = NormalizeDouble(entry, 5); g_sl = NormalizeDouble(sl, 5); g_tp = NormalizeDouble(tp, 5);
      g_crv = crv; g_stop = MathAbs(entry - sl) / PIP; g_zone = b[p].time;
      return true;
   }
   return false;
}

double Lots(double stopPips)
{
   double tv = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE), ts = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double proPipLot = (ts > 0) ? tv * PIP / ts : 10.0;      // Kontowaehrung je Pip bei 1 Lot
   double l = MathFloor(InpRiskEUR / (stopPips * proPipLot) * 100.0) / 100.0;
   return MathMax(0.01, l);
}

string Px(double x) { return DoubleToString(x, 5); }
string Uhr(datetime utc) { return TimeToString(Berlin(utc), TIME_MINUTES); }
string Richtung() { return g_dir == -1 ? "SHORT" : "LONG"; }

void Journal(string grund, double exitPx, double R)
{
   int h = FileOpen("sniper_melder_journal.csv", FILE_READ | FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(h == INVALID_HANDLE) return;
   if(FileSize(h) == 0) FileWrite(h, "zone_utc", "richtung", "entry", "sl", "tp", "lots", "grund", "exit", "R");
   FileSeek(h, 0, SEEK_END);
   FileWrite(h, TimeToString(g_zone), Richtung(), Px(g_entry), Px(g_sl), Px(g_tp), DoubleToString(g_lots, 2),
             grund, exitPx > 0 ? Px(exitPx) : "", exitPx > 0 ? DoubleToString(R, 2) : "");
   FileClose(h);
}

void Abschluss(string grund, double exitPx)
{
   double R = (exitPx - g_entry) * g_dir / MathAbs(g_entry - g_sl);
   Melden(StringFormat("%s EURUSD Sniper %s zu: %s bei %s → %+.2f R", R > 0 ? "🟢" : "🔴", Richtung(), grund, Px(exitPx), R));
   Journal(grund, exitPx, R);
   g_doneZone = g_zone; g_doneDir = g_dir; g_status = 0;
}

//+------------------------------------------------------------------+
//| Ablauf: pro neuer abgeschlossener 15m-Kerze                       |
//+------------------------------------------------------------------+
void Durchlauf()
{
   MqlRates r[];
   int n = CopyRates(_Symbol, PERIOD_M15, 1, N15, r);        // ohne die laufende Kerze
   if(n < 100) return;
   long off = ServerOffset();
   for(int i = 0; i < n; i++) r[i].time = (datetime)(r[i].time - off);   // -> UTC
   if(r[n - 1].time <= g_lastBar) return;                    // nichts Neues
   g_lastBar = r[n - 1].time;
   NewsLaden();

   // 1) laufendes Signal Kerze fuer Kerze weiterverfolgen (wie step() im Python-Bot)
   if(g_status > 0)
   {
      for(int i = 0; i < n && g_status > 0; i++)
      {
         if(r[i].time <= g_last) continue;
         if(g_status == 1)
         {
            if(r[i].time >= g_cancel)
            {
               Melden(StringFormat("⌛ EURUSD Sniper %s %s nicht ausgelöst – Order jetzt löschen (21:00).", Richtung(), Px(g_entry)));
               Journal("verfallen", 0, 0);
               g_status = 0; break;            // wie Python: nur gehandelte Zonen werden gesperrt
            }
            bool hit = g_dir == -1 ? r[i].high >= g_entry : r[i].low <= g_entry;
            if(hit)
            {
               g_status = 2;
               if(!g_live)
                  Melden(StringFormat("✅ EURUSD Sniper %s ausgelöst bei %s (%s). SL %s, TP %s.", Richtung(), Px(g_entry), Uhr(r[i].time), Px(g_sl), Px(g_tp)));
            }
         }
         if(g_status == 2)
         {
            if(r[i].time >= g_close) { Abschluss("Tagesende 21:30", r[i].open); break; }
            bool slHit = g_dir == -1 ? r[i].high >= g_sl : r[i].low <= g_sl;
            bool tpHit = g_dir == -1 ? r[i].low <= g_tp : r[i].high >= g_tp;
            if(slHit) { Abschluss("SL", g_sl); break; }
            if(tpHit) { Abschluss("TP", g_tp); break; }
         }
         g_last = r[i].time;
      }
   }

   // 2) neues Signal suchen
   datetime nowT = r[n - 1].time + 900;
   if(g_status == 0 && SignalZeit(nowT) && Sperre(nowT) == "")
   {
      MqlRates d[]; int nd = Tage(d);
      double ema, adr;
      if(Setup(r, n, d, nd, ema, adr))
      {
         g_lots = Lots(g_stop);
         g_cancel = UmBerlin(r[n - 1].time, 21, 0);
         g_close = UmBerlin(r[n - 1].time, 21, 30);
         g_last = r[n - 1].time;
         g_status = 1; g_live = false;
         Melden(StringFormat("🎯 EURUSD Sniper %s (BlackBull-Kurse)\n%s %s\nSL %s (%.1f Pips)\nTP %s\nCRV %.1f\nLot %.2f (≈ %.0f € Risiko)\n"
                             "Gültig bis heute 21:00 – danach Order löschen. Trade spätestens 21:30 schließen.\n"
                             "Trend: Daily %s EMA20 (%s), ADR %d Pips. Ungetestete Regeln – Spaßkonto.",
                             Richtung(), g_dir == -1 ? "Sell Limit" : "Buy Limit", Px(g_entry), Px(g_sl), g_stop, Px(g_tp),
                             g_crv, g_lots, InpRiskEUR, g_dir == -1 ? "unter" : "über", Px(ema), (int)MathRound(adr / PIP)));
      }
   }
   Sichern();
}

//+------------------------------------------------------------------+
int OnInit()
{
   if(StringFind(_Symbol, "EURUSD") < 0)
      Print("Achtung: EA ist für EURUSD gebaut, Chart ist ", _Symbol);
   Laden();
   EventSetTimer(30);
   NewsLaden();
   string sp = Sperre(TimeGMT());
   Melden(StringFormat("🔔 EURUSD Sniper-Melder läuft (%s, BlackBull-Kurse). Nur Meldungen, keine Orders.%s",
                       _Symbol, sp != "" ? "\nHeute gesperrt: " + sp : ""));
   Durchlauf();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason) { EventKillTimer(); Sichern(); }
// v1.01: Live-Kurs gegen den Einstieg pruefen -> sofort melden (Market-Einstieg)
void LiveCheck()
{
   if(g_status != 1 || g_live) return;
   if(TimeGMT() >= g_cancel) return;
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID), ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   if(bid <= 0 || ask <= 0) return;
   bool erreicht = g_dir == -1 ? bid >= g_entry : ask <= g_entry;
   if(!erreicht) return;
   double px = g_dir == -1 ? bid : ask;
   double stop = MathAbs(px - g_sl) / PIP;
   double lots = stop > 0.5 ? Lots(stop) : g_lots;
   g_live = true;
   Melden(StringFormat("⚡ JETZT EURUSD %s zum Marktpreis!\nKurs %s hat den Einstieg %s erreicht.\nSL %s (%.1f Pips ab jetzt)\nTP %s\nLot %.2f (≈ %.0f € Risiko)\nTrade spätestens 21:30 schließen.",
                       g_dir == -1 ? "VERKAUFEN" : "KAUFEN", Px(px), Px(g_entry), Px(g_sl), stop, Px(g_tp), lots, InpRiskEUR));
   Sichern();
}

void OnTimer() { Durchlauf(); LiveCheck(); }
void OnTick() {}
//+------------------------------------------------------------------+
