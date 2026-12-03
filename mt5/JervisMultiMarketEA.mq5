//+------------------------------------------------------------------+
//| Jervis Multi-Market Forex & Gold EA (Broker-Agnostic v2.20)      |
//| Attach to ANY ONE chart on ANY MT5 broker.                       |
//| Strategy: H1 Macro Trend + ADX / M15 Alignment + ATR Regime ->   |
//|           M5 Value-Zone Pullback + RSI Resumption + Price Action |
//|           + DST London/NY Split Session (Skips London Lunch)     |
//|           + Ranked Multi-Pair Scan + Daily Portfolio Loss Cap    |
//| Lifecycle: Failed-Move Cut + 4-Stage Profit Ladder (+0.8R BE/30%,|
//|            +1.25R Lock, +1.5R 50% Rem/Lock, +1.75R Runner Trail) |
//|            + M15 Reversal Exit + Native MT5 News & Shock Guard   |
//+------------------------------------------------------------------+
#property copyright "Jervis Trading Systems"
#property version   "2.20"
#property strict
#property description "Broker-agnostic M5 Forex & Gold EA v2.20 with split London/NY session, failed-move cut, daily portfolio loss cap & 4-stage profit-locking ladder."

#include <Trade\Trade.mqh>

//--- 1. Broker & Account Settings
input group "=== 1. Broker & Account (Works With Any MT5 Broker) ==="
input string InpSymbols               = "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,EURGBP,EURJPY,GBPJPY,XAUUSD"; // Canonical FX & Gold symbols (auto-discovers suffixes)
input bool   InpAutoTrade             = true;    // Enable automated entries & trade management
input bool   InpAllowLiveTrading      = false;   // Allow LIVE accounts (false = Demo-only safety lock)
input string InpServerFilter          = "";      // Optional broker server substring (blank = ANY broker)
input int    InpScanSeconds           = 3;       // Management & scan interval (seconds)
input ulong  InpMagic                 = 26092902;// Unique EA Magic Number
input int    InpMaxSlippagePoints     = 25;      // Maximum order deviation in points
input int    InpMaxBarAgeSeconds      = 45;      // Max seconds into new M5 bar allowed for fresh entry (0 = off)
input int    InpTesterGmtOffsetHours  = 0;       // Strategy Tester only: broker server GMT offset (hours)

//--- 2. Risk & Portfolio Limits
input group "=== 2. Risk & Portfolio Limits ==="
input double InpRiskPercent           = 0.50;    // Risk per trade (% of equity, e.g. 0.50 = 0.5%)
input int    InpMaxOpenPositions      = 2;       // Maximum simultaneous open positions
input int    InpMaxPerCurrency        = 1;       // Max open positions sharing one currency (1 = true diversification)
input int    InpMaxLossesPerSymPerDay = 1;       // Max losing exits per symbol per day (0 = unlimited)
input int    InpMaxPortfolioLossesDay = 2;       // Max total losing exits across ALL pairs per day (0 = unlimited)
input double InpMaxDailyLossPercent   = 2.0;     // Daily realized loss stop (% of balance)
input double InpMaxWeeklyLossPercent  = 4.0;     // Weekly realized loss stop (% of balance)
input double InpMaxDrawdownPercent    = 8.0;     // Peak equity drawdown stop (%)

//--- 3. Strategy Parameters (H1/M15 -> M5 Pullback)
input group "=== 3. Strategy Settings (H1/M15 -> M5) ==="
input double InpMinADX                = 22.0;    // Minimum H1 ADX(14) trend strength
input double InpMinM15AtrRatio        = 0.55;    // Min M15 ATR / SMA(ATR,20) volatility health
input double InpMaxForexSpreadPips    = 2.5;     // Max spread for FX majors (pips)
input double InpMaxJpyCrossSpreadPips = 3.5;     // Max spread for volatile JPY crosses (pips)
input double InpMaxGoldSpread         = 0.65;    // Max spread for Gold XAUUSD (price units)
input double InpMinForexSLPips        = 6.0;     // Min SL floor for FX majors (pips - avoids tiny-stop fee drag)
input double InpMinJpyCrossSLPips     = 10.0;    // Min SL floor for JPY crosses (pips)
input double InpMinGoldSLPrice        = 2.00;    // Min SL floor for Gold XAUUSD (price units)
input double InpForexTargetRR         = 2.4;     // Hard Take Profit R:R for Forex (runner target)
input double InpGoldTargetRR          = 2.6;     // Hard Take Profit R:R for Gold (runner target)
input bool   InpEnableSessionFilter   = true;    // Trade London/NY high-liquidity hours only
input bool   InpUseAutoDSTSession     = true;    // Auto-DST: London Open (07:00 UK) -> 13:00 NY
input bool   InpSkipLondonLunch       = true;    // Skip dead 12:00-13:59 UK London lunch / pre-NY chop
input int    InpSessionStartUTC       = 6;       // Manual UTC start hour (used only if InpUseAutoDSTSession=false)
input int    InpSessionEndUTC         = 18;      // Manual UTC end hour (used only if InpUseAutoDSTSession=false)
input int    InpFridayCutoffUTC       = 18;      // Stop opening new trades after Friday hour (UTC)

//--- 4. Active Trade Management (4-Stage Profit Ladder + Failed-Move Cut)
input group "=== 4. Active Trade Management (4-Stage Ladder) ==="
input double InpBreakevenTriggerR     = 0.80;    // Stage 1: Move SL to BE+ & take Partial 1 at +R
input double InpBreakevenLockR        = 0.08;    // Stage 1: Lock +R above entry (covers spread/commission)
input bool   InpEnablePartialClose    = true;    // Enable 2-stage partial profit scaling
input double InpPartial1Pct           = 30.0;    // Stage 1: Partial close % at BE trigger (30%)
input double InpProfitLock1TriggerR   = 1.25;    // Stage 2: Move SL into positive profit at +R
input double InpProfitLock1SlR        = 0.40;    // Stage 2: Positive SL floor (+0.40R leaves 0.85R room)
input double InpPartial2TriggerR      = 1.50;    // Stage 3: Take Partial 2 & ratchet SL higher at +R
input double InpPartial2PctOfRem      = 50.0;    // Stage 3: Close % of REMAINING open volume (50% rem = 35% orig)
input double InpPartial2LockSlR       = 0.80;    // Stage 3: Lock SL at +0.80R (leaves 0.70R breathing room)
input double InpTrailStartR           = 1.75;    // Stage 4: Closed-bar Chandelier + EMA20 runner trail start (+R)
input double InpForexTrailAtrMult     = 2.20;    // Closed-bar Chandelier ATR multiplier (FX Majors)
input double InpVolatileTrailAtrMult  = 2.60;    // Closed-bar Chandelier ATR multiplier (Gold / JPY crosses)
input bool   InpEnableFailedMoveCut   = true;    // Cut stalled trades early (>=30m, <+0.45R peak, closed back past M5 EMA20)
input int    InpFailedMoveMinMinutes  = 30;      // Minimum hold minutes before failed-move early cut can trigger
input bool   InpExitOnM15Flip         = true;    // Close early (< Stage 1 BE) if M15 trend reverses cleanly
input bool   InpEnableKeyLevelGuard   = true;    // Require >= 1.0R room before Prior Day High/Low
input int    InpPostLossCooldownMin   = 30;      // Cooldown minutes per symbol after a losing close
input bool   InpEnableFridayFlatten   = true;    // Close open trades Friday 20:30 UTC
input int    InpMaxHoldMinutes        = 240;     // Close stagnant trades (<+0.50R, pre-BE) after N minutes (4h)

//--- 5. Financial News & Flash-Shock Protection
input group "=== 5. News & Flash-Shock Protection ==="
input bool   InpEnableNewsGuard       = true;    // Use MT5 Native Economic Calendar
input int    InpNewsBlockBeforeMin    = 30;      // Block new trades N min before High-Impact news
input int    InpNewsExitBeforeMin     = 15;      // Exit open trades N min before High-Impact news
input int    InpNewsBlockAfterMin     = 20;      // Stay flat N min after High-Impact news
input bool   InpEnableShockExit       = true;    // Emergency exit on adverse flash-volatility spike

//--- Symbol state container
struct MarketSlot
  {
   string   canonical;
   string   broker_symbol;
   bool     is_gold;
   bool     is_jpy_cross;
   bool     ready;
   int      h1_ema50;
   int      h1_ema200;
   int      h1_adx;
   int      h1_atr;
   int      m15_ema20;
   int      m15_ema50;
   int      m15_atr;
   int      m5_ema20;
   int      m5_ema50;
   int      m5_rsi;
   int      m5_atr;
   datetime last_m5_bar;
   datetime shock_cooldown_until;
   string   status;
  };

//--- Ranked entry candidate collected during 2-pass scan
struct EntryCandidate
  {
   int      slot_idx;
   int      dir;
   datetime closed_bar;
   string   pattern;
   double   entry;
   double   sl;
   double   tp;
   double   sl_dist;
   double   h1_adx;
   double   score;
  };

//--- Cached high-impact calendar event
struct CachedNewsEvent
  {
   datetime event_time;
   string   currency;
   string   title;
  };

CTrade           g_trade;
MarketSlot       g_markets[];
CachedNewsEvent  g_news[];
datetime         g_last_news_refresh = 0;
string           g_peak_equity_key   = "";
string           g_exec_mutex_key    = "";
string           g_instance_hb_key   = "";
string           g_instance_ts_key   = "";
bool             g_multi_chart_warn  = false;
string           g_news_banner       = "OK";

//+------------------------------------------------------------------+
//| Helper: Normalize string to uppercase alphanumeric tokens        |
//+------------------------------------------------------------------+
string CleanAlphaNum(const string src)
  {
   string upper = src;
   StringToUpper(upper);
   string out = "";
   int len = StringLen(upper);
   for(int i = 0; i < len; i++)
     {
      ushort ch = StringGetCharacter(upper, i);
      if((ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9'))
         out += ShortToString(ch);
     }
   return out;
  }

//+------------------------------------------------------------------+
//| Broker-agnostic symbol discovery (handles ANY broker suffix)     |
//+------------------------------------------------------------------+
string ResolveBrokerSymbol(const string canonical_in)
  {
   string canonical = CleanAlphaNum(canonical_in);
   if(canonical == "")
      return "";

   string aliases[];
   if(canonical == "XAUUSD" || canonical == "GOLD")
     {
      ArrayResize(aliases, 2);
      aliases[0] = "XAUUSD";
      aliases[1] = "GOLD";
     }
   else
     {
      ArrayResize(aliases, 1);
      aliases[0] = canonical;
     }

   // 1. Direct exact check first
   for(int a = 0; a < ArraySize(aliases); a++)
     {
      if(SymbolSelect(aliases[a], true))
        {
         long mode = SymbolInfoInteger(aliases[a], SYMBOL_TRADE_MODE);
         if(mode != SYMBOL_TRADE_MODE_DISABLED && mode != SYMBOL_TRADE_MODE_CLOSEONLY)
            return aliases[a];
        }
     }

   // 2. Scan broker's entire symbol catalog for suffixed variants (.raw, z, m, .pro, +, etc.)
   int total = SymbolsTotal(false);
   string best_name = "";
   int best_score = 999999;

   for(int s = 0; s < total; s++)
     {
      string candidate = SymbolName(s, false);
      if(candidate == "")
         continue;
      long mode = SymbolInfoInteger(candidate, SYMBOL_TRADE_MODE);
      if(mode == SYMBOL_TRADE_MODE_DISABLED || mode == SYMBOL_TRADE_MODE_CLOSEONLY)
         continue;
      string token = CleanAlphaNum(candidate);
      for(int a = 0; a < ArraySize(aliases); a++)
        {
         string al = aliases[a];
         if(token == al)
           {
            int score = a * 10;
            if(score < best_score)
              {
               best_score = score;
               best_name = candidate;
              }
            break;
           }
         if(StringFind(token, al) == 0)
           {
            int suffix_len = StringLen(candidate) - StringLen(al);
            if(suffix_len >= 0 && suffix_len <= 6)
              {
               int full_pen = (mode == SYMBOL_TRADE_MODE_FULL) ? 0 : 100;
               int score = 100 + full_pen + a * 20 + StringLen(candidate);
               if(score < best_score)
                 {
                  best_score = score;
                  best_name = candidate;
                 }
              }
            break;
           }
        }
     }

   if(best_name != "" && SymbolSelect(best_name, true))
      return best_name;
   return "";
  }

//+------------------------------------------------------------------+
//| Map canonical symbol to its 2 affected currencies (Gold -> USD)  |
//+------------------------------------------------------------------+
void GetSymbolCurrencies(const string canonical, string &ccy1, string &ccy2)
  {
   string tok = CleanAlphaNum(canonical);
   if(StringFind(tok, "XAU") >= 0 || StringFind(tok, "GOLD") >= 0)
     {
      ccy1 = "USD";
      ccy2 = "";
      return;
     }
   if(StringLen(tok) >= 6)
     {
      ccy1 = StringSubstr(tok, 0, 3);
      ccy2 = StringSubstr(tok, 3, 3);
      return;
     }
   ccy1 = "";
   ccy2 = "";
  }

//+------------------------------------------------------------------+
//| Refresh native MT5 Economic Calendar (High-Impact events +/-24h) |
//+------------------------------------------------------------------+
void RefreshEconomicCalendar()
  {
   if(!InpEnableNewsGuard)
     {
      g_news_banner = "OFF";
      return;
     }
   // MT5 Strategy Tester does not serve native calendar values
   if(MQLInfoInteger(MQL_TESTER))
     {
      g_news_banner = "TESTER (calendar skipped)";
      return;
     }

   datetime now_srv = TimeTradeServer();
   if(g_last_news_refresh > 0 && (now_srv - g_last_news_refresh) < 60)
      return;
   g_last_news_refresh = now_srv;

   ArrayResize(g_news, 0);
   MqlCalendarValue values[];
   datetime from_dt = now_srv - 86400;
   datetime to_dt   = now_srv + 86400;

   int count = CalendarValueHistory(values, from_dt, to_dt);
   if(count <= 0)
     {
      g_news_banner = "Calendar empty/unavailable";
      return;
     }

   int stored = 0;
   for(int i = 0; i < count; i++)
     {
      MqlCalendarEvent ev;
      if(!CalendarEventById(values[i].event_id, ev))
         continue;
      if(ev.importance != CALENDAR_IMPORTANCE_HIGH)
         continue;
      MqlCalendarCountry country;
      if(!CalendarCountryById(ev.country_id, country))
         continue;
      ArrayResize(g_news, stored + 1);
      g_news[stored].event_time = values[i].time;
      g_news[stored].currency   = country.currency;
      g_news[stored].title      = ev.name;
      stored++;
     }
   g_news_banner = StringFormat("Active (%d high-impact events +/-24h)", stored);
  }

//+------------------------------------------------------------------+
//| News check: 0 = ALLOW, 1 = BLOCK NEW ENTRIES, 2 = EXIT TRADES    |
//+------------------------------------------------------------------+
int CheckNewsStatus(const string canonical, string &reason)
  {
   reason = "";
   if(!InpEnableNewsGuard || MQLInfoInteger(MQL_TESTER))
      return 0;

   string ccy1 = "", ccy2 = "";
   GetSymbolCurrencies(canonical, ccy1, ccy2);
   if(ccy1 == "" && ccy2 == "")
      return 0;

   datetime now_srv = TimeTradeServer();
   int worst = 0;
   int total = ArraySize(g_news);
   for(int i = 0; i < total; i++)
     {
      if(g_news[i].currency != ccy1 && g_news[i].currency != ccy2)
         continue;
      double mins_until = (double)(g_news[i].event_time - now_srv) / 60.0;
      if(mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsExitBeforeMin)
        {
         reason = StringFormat("HIGH NEWS %s (%s in %.0fm)", g_news[i].currency, g_news[i].title, mins_until);
         return 2;
        }
      if(mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsBlockBeforeMin)
        {
         reason = StringFormat("News window %s (%s in %.0fm)", g_news[i].currency, g_news[i].title, mins_until);
         worst = 1;
        }
     }
   return worst;
  }

//+------------------------------------------------------------------+
//| Cross-chart atomic mutex (GlobalVariableTemp + SetOnCondition)   |
//+------------------------------------------------------------------+
bool AcquireExecutionMutex(const string mutex_name, const uint timeout_ms = 500)
  {
   if(MQLInfoInteger(MQL_TESTER))
      return true;
   uint start_ms = GetTickCount();
   if(!GlobalVariableCheck(mutex_name))
     {
      GlobalVariableTemp(mutex_name);
      GlobalVariableSet(mutex_name, 0.0);
     }
   while((uint)(GetTickCount() - start_ms) < timeout_ms)
     {
      if(GlobalVariableSetOnCondition(mutex_name, 1.0, 0.0))
         return true;
      Sleep(10);
     }
   return false;
  }

void ReleaseExecutionMutex(const string mutex_name)
  {
   if(MQLInfoInteger(MQL_TESTER))
      return;
   GlobalVariableSetOnCondition(mutex_name, 0.0, 1.0);
  }

// 12-digit lossless tag for IEEE-754 double storage (64-bit ChartID overflows double's 53-bit precision)
double ChartTag(const long cid)
  {
   long tag = cid % 1000000000000;
   if(tag < 0) tag = -tag;
   if(tag == 0) tag = 1;
   return (double)tag;
  }

bool IsChartTagOpen(const double tag)
  {
   if(tag <= 0.0) return false;
   for(long cid = ChartFirst(); cid >= 0; cid = ChartNext(cid))
     {
      if(MathAbs(ChartTag(cid) - tag) < 0.5)
         return true;
     }
   return false;
  }

void UpdateMultiChartStatus()
  {
   if(MQLInfoInteger(MQL_TESTER) || g_instance_hb_key == "" || g_instance_ts_key == "")
      return;
   double my_tag = ChartTag(ChartID());
   double now_ts = (double)TimeLocal();
   double stale_sec = (double)MathMax(InpScanSeconds * 4 + 10, 20);

   double owner_tag = GlobalVariableCheck(g_instance_hb_key) ? GlobalVariableGet(g_instance_hb_key) : 0.0;
   double owner_ts  = GlobalVariableCheck(g_instance_ts_key) ? GlobalVariableGet(g_instance_ts_key) : 0.0;
   bool owner_alive = (owner_tag > 0.0 && MathAbs(owner_tag - my_tag) >= 0.5 &&
                       IsChartTagOpen(owner_tag) && (now_ts - owner_ts) <= stale_sec);

   if(owner_alive)
     {
      if(!g_multi_chart_warn)
         Print("Jervis WARNING: Another active JervisMultiMarketEA chart is running! Keep on ONE chart only (mutex active).");
      g_multi_chart_warn = true;
     }
   else
     {
      g_multi_chart_warn = false;
      GlobalVariableTemp(g_instance_hb_key);
      GlobalVariableTemp(g_instance_ts_key);
      GlobalVariableSet(g_instance_hb_key, my_tag);
      GlobalVariableSet(g_instance_ts_key, now_ts);
     }
  }

//+------------------------------------------------------------------+
//| Exact UK (BST/GMT) & US Eastern (EDT/EST) DST helpers            |
//+------------------------------------------------------------------+
datetime CurrentUTC()
  {
   if(MQLInfoInteger(MQL_TESTER))
      return TimeTradeServer() - InpTesterGmtOffsetHours * 3600;
   return TimeGMT();
  }

int NthSundayOfMonth(const int year, const int month, const int nth)
  {
   MqlDateTime first;
   first.year = year; first.mon = month; first.day = 1;
   first.hour = 0; first.min = 0; first.sec = 0;
   datetime t = StructToTime(first);
   TimeToStruct(t, first);
   int days_to_sun = (7 - first.day_of_week) % 7;
   return 1 + days_to_sun + (nth - 1) * 7;
  }

int LastSundayOfMonth(const int year, const int month)
  {
   int next_y = (month == 12) ? (year + 1) : year;
   int next_m = (month == 12) ? 1 : (month + 1);
   MqlDateTime nxt;
   nxt.year = next_y; nxt.mon = next_m; nxt.day = 1;
   nxt.hour = 0; nxt.min = 0; nxt.sec = 0;
   datetime last_day = StructToTime(nxt) - 86400;
   MqlDateTime ld;
   TimeToStruct(last_day, ld);
   return ld.day - ld.day_of_week;
  }

// UK BST: last Sunday in March 01:00 UTC -> last Sunday in October 01:00 UTC
bool IsUKDST(const datetime gmt_ts)
  {
   MqlDateTime tm;
   TimeToStruct(gmt_ts, tm);
   MqlDateTime s_dt, e_dt;
   s_dt.year = tm.year; s_dt.mon = 3;  s_dt.day = LastSundayOfMonth(tm.year, 3);
   s_dt.hour = 1; s_dt.min = 0; s_dt.sec = 0;
   e_dt.year = tm.year; e_dt.mon = 10; e_dt.day = LastSundayOfMonth(tm.year, 10);
   e_dt.hour = 1; e_dt.min = 0; e_dt.sec = 0;
   return (gmt_ts >= StructToTime(s_dt) && gmt_ts < StructToTime(e_dt));
  }

// US EDT: 2nd Sunday in March 07:00 UTC -> 1st Sunday in November 06:00 UTC
bool IsUSEasternDST(const datetime gmt_ts)
  {
   MqlDateTime tm;
   TimeToStruct(gmt_ts, tm);
   MqlDateTime s_dt, e_dt;
   s_dt.year = tm.year; s_dt.mon = 3;  s_dt.day = NthSundayOfMonth(tm.year, 3, 2);
   s_dt.hour = 7; s_dt.min = 0; s_dt.sec = 0;
   e_dt.year = tm.year; e_dt.mon = 11; e_dt.day = NthSundayOfMonth(tm.year, 11, 1);
   e_dt.hour = 6; e_dt.min = 0; e_dt.sec = 0;
   return (gmt_ts >= StructToTime(s_dt) && gmt_ts < StructToTime(e_dt));
  }

//+------------------------------------------------------------------+
//| Expert initialization                                            |
//+------------------------------------------------------------------+
int OnInit()
  {
   if(InpScanSeconds < 1 || InpRiskPercent <= 0.0 || InpRiskPercent > 2.0)
     {
      Print("Jervis: invalid timer or risk input (RiskPercent must be 0 < r <= 2.0).");
      return INIT_PARAMETERS_INCORRECT;
     }

   string raw_list[];
   int count = StringSplit(InpSymbols, ',', raw_list);
   if(count <= 0)
     {
      Print("Jervis: no symbols configured.");
      return INIT_PARAMETERS_INCORRECT;
     }

   ArrayResize(g_markets, 0);
   int loaded = 0;
   for(int i = 0; i < count; i++)
     {
      string canon = CleanAlphaNum(raw_list[i]);
      if(canon == "")
         continue;
      string broker_sym = ResolveBrokerSymbol(canon);
      ArrayResize(g_markets, loaded + 1);
      g_markets[loaded].canonical            = canon;
      g_markets[loaded].broker_symbol        = broker_sym;
      g_markets[loaded].is_gold              = (StringFind(canon, "XAU") >= 0 || StringFind(canon, "GOLD") >= 0);
      g_markets[loaded].is_jpy_cross         = (canon == "GBPJPY" || canon == "EURJPY" || canon == "AUDJPY" || canon == "CADJPY" || canon == "NZDJPY");
      g_markets[loaded].last_m5_bar          = 0;
      g_markets[loaded].shock_cooldown_until = 0;
      g_markets[loaded].ready                = false;

      if(broker_sym == "")
        {
         g_markets[loaded].h1_ema50  = INVALID_HANDLE;
         g_markets[loaded].h1_ema200 = INVALID_HANDLE;
         g_markets[loaded].h1_adx    = INVALID_HANDLE;
         g_markets[loaded].h1_atr    = INVALID_HANDLE;
         g_markets[loaded].m15_ema20 = INVALID_HANDLE;
         g_markets[loaded].m15_ema50 = INVALID_HANDLE;
         g_markets[loaded].m15_atr   = INVALID_HANDLE;
         g_markets[loaded].m5_ema20  = INVALID_HANDLE;
         g_markets[loaded].m5_ema50  = INVALID_HANDLE;
         g_markets[loaded].m5_rsi    = INVALID_HANDLE;
         g_markets[loaded].m5_atr    = INVALID_HANDLE;
         g_markets[loaded].status    = "not offered by broker";
         PrintFormat("Jervis: %s not found on this broker; skipped.", canon);
        }
      else
        {
         g_markets[loaded].h1_ema50  = iMA(broker_sym, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].h1_ema200 = iMA(broker_sym, PERIOD_H1, 200, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].h1_adx    = iADX(broker_sym, PERIOD_H1, 14);
         g_markets[loaded].h1_atr    = iATR(broker_sym, PERIOD_H1, 14);
         g_markets[loaded].m15_ema20 = iMA(broker_sym, PERIOD_M15, 20, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m15_ema50 = iMA(broker_sym, PERIOD_M15, 50, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m15_atr   = iATR(broker_sym, PERIOD_M15, 14);
         g_markets[loaded].m5_ema20  = iMA(broker_sym, PERIOD_M5, 20, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m5_ema50  = iMA(broker_sym, PERIOD_M5, 50, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m5_rsi    = iRSI(broker_sym, PERIOD_M5, 14, PRICE_CLOSE);
         g_markets[loaded].m5_atr    = iATR(broker_sym, PERIOD_M5, 14);

         // Seed last_m5_bar on startup so attaching mid-bar never fires a stale entry
         g_markets[loaded].last_m5_bar = iTime(broker_sym, PERIOD_M5, 1);

         bool handles_ok = (
            g_markets[loaded].h1_ema50  != INVALID_HANDLE &&
            g_markets[loaded].h1_ema200 != INVALID_HANDLE &&
            g_markets[loaded].h1_adx    != INVALID_HANDLE &&
            g_markets[loaded].h1_atr    != INVALID_HANDLE &&
            g_markets[loaded].m15_ema20 != INVALID_HANDLE &&
            g_markets[loaded].m15_ema50 != INVALID_HANDLE &&
            g_markets[loaded].m15_atr   != INVALID_HANDLE &&
            g_markets[loaded].m5_ema20  != INVALID_HANDLE &&
            g_markets[loaded].m5_ema50  != INVALID_HANDLE &&
            g_markets[loaded].m5_rsi    != INVALID_HANDLE &&
            g_markets[loaded].m5_atr    != INVALID_HANDLE
         );
         g_markets[loaded].ready  = handles_ok;
         g_markets[loaded].status = handles_ok ? "ready (" + broker_sym + ")" : "indicator error";
         PrintFormat("Jervis: mapped %s -> %s (%s)", canon, broker_sym, g_markets[loaded].status);
        }
      loaded++;
     }

   g_trade.SetExpertMagicNumber(InpMagic);
   g_trade.SetDeviationInPoints(InpMaxSlippagePoints);
   g_trade.SetAsyncMode(false);

   long login_id     = AccountInfoInteger(ACCOUNT_LOGIN);
   g_peak_equity_key = StringFormat("JERVIS_V2_PEAK_%I64d", login_id);
   g_exec_mutex_key  = StringFormat("JERVIS_FX_MUTEX_%I64d_%I64u", login_id, InpMagic);
   g_instance_hb_key = StringFormat("JERVIS_FX_OWNER_%I64d_%I64u", login_id, InpMagic);
   g_instance_ts_key = StringFormat("JERVIS_FX_HBTS_%I64d_%I64u", login_id, InpMagic);

   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(!GlobalVariableCheck(g_peak_equity_key) && equity > 0.0)
      GlobalVariableSet(g_peak_equity_key, equity);

   // Detect if another live chart is running this EA (using lossless 12-digit chart tag + live heartbeat)
   g_multi_chart_warn = false;
   UpdateMultiChartStatus();

   RefreshEconomicCalendar();
   EventSetTimer(InpScanSeconds);
   PrintFormat("Jervis EA v2.20 initialized on %s | Account %I64d (%s) | %d markets configured.",
               AccountInfoString(ACCOUNT_SERVER),
               login_id,
               ((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO) ? "DEMO" : "LIVE",
               ArraySize(g_markets));
   return INIT_SUCCEEDED;
  }

//+------------------------------------------------------------------+
//| Expert deinitialization                                          |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   if(!MQLInfoInteger(MQL_TESTER) && g_instance_hb_key != "" && GlobalVariableCheck(g_instance_hb_key))
     {
      if(MathAbs(GlobalVariableGet(g_instance_hb_key) - ChartTag(ChartID())) < 0.5)
        {
         GlobalVariableDel(g_instance_hb_key);
         GlobalVariableDel(g_instance_ts_key);
        }
     }
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      if(g_markets[i].h1_ema50  != INVALID_HANDLE) IndicatorRelease(g_markets[i].h1_ema50);
      if(g_markets[i].h1_ema200 != INVALID_HANDLE) IndicatorRelease(g_markets[i].h1_ema200);
      if(g_markets[i].h1_adx    != INVALID_HANDLE) IndicatorRelease(g_markets[i].h1_adx);
      if(g_markets[i].h1_atr    != INVALID_HANDLE) IndicatorRelease(g_markets[i].h1_atr);
      if(g_markets[i].m15_ema20 != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_ema20);
      if(g_markets[i].m15_ema50 != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_ema50);
      if(g_markets[i].m15_atr   != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_atr);
      if(g_markets[i].m5_ema20  != INVALID_HANDLE) IndicatorRelease(g_markets[i].m5_ema20);
      if(g_markets[i].m5_ema50  != INVALID_HANDLE) IndicatorRelease(g_markets[i].m5_ema50);
      if(g_markets[i].m5_rsi    != INVALID_HANDLE) IndicatorRelease(g_markets[i].m5_rsi);
      if(g_markets[i].m5_atr    != INVALID_HANDLE) IndicatorRelease(g_markets[i].m5_atr);
     }
   Comment("");
  }

//+------------------------------------------------------------------+
//| Timer loop: manage open trades first, then 2-pass ranked scan    |
//+------------------------------------------------------------------+
void OnTimer()
  {
   string auth_reason = "";
   if(!AccountAndTerminalAllowed(auth_reason))
     {
      Comment("JERVIS FOREX & GOLD EA v2.20\nBLOCKED: " + auth_reason);
      return;
     }

   UpdateMultiChartStatus();
   UpdatePeakEquity();
   RefreshEconomicCalendar();

   // 1. Always manage open positions every cycle (news exit, BE, partial, ATR trail, reversal)
   ManageOpenPositions();

   // 2. Two-pass ranked scan: collect all valid candidates first, then execute strongest setups
   EntryCandidate candidates[];
   ArrayResize(candidates, 0);
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      EntryCandidate cand;
      if(EvaluateMarketCandidate(i, cand))
        {
         int n = ArraySize(candidates);
         ArrayResize(candidates, n + 1);
         candidates[n] = cand;
        }
     }
   if(ArraySize(candidates) > 0)
      ExecuteRankedCandidates(candidates);

   RenderDashboard();
  }

//+------------------------------------------------------------------+
//| Account & broker permission check (broker-agnostic)              |
//+------------------------------------------------------------------+
bool AccountAndTerminalAllowed(string &reason)
  {
   ENUM_ACCOUNT_TRADE_MODE mode = (ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(mode != ACCOUNT_TRADE_MODE_DEMO && !InpAllowLiveTrading)
     {
      reason = "Live account detected. Set InpAllowLiveTrading=true to trade live.";
      return false;
     }
   if(InpServerFilter != "" && StringFind(AccountInfoString(ACCOUNT_SERVER), InpServerFilter) < 0)
     {
      reason = "Server does not match InpServerFilter (" + InpServerFilter + ").";
      return false;
     }
   if(InpAutoTrade)
     {
      if(!TerminalInfoInteger(TERMINAL_TRADE_ALLOWED))
        {
         reason = "Enable 'Algo Trading' button on the MT5 toolbar.";
         return false;
        }
      if(!MQLInfoInteger(MQL_TRADE_ALLOWED))
        {
         reason = "Enable 'Allow Algo Trading' in EA Properties -> Common.";
         return false;
        }
      if(!AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) || !AccountInfoInteger(ACCOUNT_TRADE_EXPERT))
        {
         reason = "Broker account does not allow automated EA trading.";
         return false;
        }
     }
   return true;
  }

void UpdatePeakEquity()
  {
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   double peak = GlobalVariableGet(g_peak_equity_key);
   if(eq > peak)
      GlobalVariableSet(g_peak_equity_key, eq);
  }

//+------------------------------------------------------------------+
//| DST-Aware Session Filter: Frankfurt/London Open -> 13:00 NY      |
//| Summer (BST/EDT): 06:00-17:00 UTC | Winter (GMT/EST): 07:00-18:00|
//+------------------------------------------------------------------+
bool IsInActiveSession(string &reason)
  {
   if(!InpEnableSessionFilter)
     {
      reason = "24/5";
      return true;
     }
   datetime now_utc = CurrentUTC();
   MqlDateTime gmt;
   TimeToStruct(now_utc, gmt);
   if(gmt.day_of_week == 0 || gmt.day_of_week == 6)
     {
      reason = "weekend";
      return false;
     }
   if(gmt.day_of_week == 5 && gmt.hour >= InpFridayCutoffUTC)
     {
      reason = "Friday cutoff";
      return false;
     }

   int start_utc = InpSessionStartUTC;
   int end_utc   = InpSessionEndUTC;
   if(InpUseAutoDSTSession)
     {
      // Start at 07:00 London local (08:00 Frankfurt open -> ready right at London open!)
      start_utc = IsUKDST(now_utc) ? 6 : 7;
      // End at 13:00 New York local (17:00 UTC summer / 18:00 UTC winter - full overlap + NY momentum)
      end_utc   = IsUSEasternDST(now_utc) ? 17 : 18;
     }

   if(gmt.hour >= start_utc && gmt.hour < end_utc)
     {
      if(InpSkipLondonLunch)
        {
         // Dead London lunch / pre-NY fakeout window: 12:00-13:59 UK local (11:00-12:59 UTC summer / 12:00-13:59 winter)
         int lunch_start = IsUKDST(now_utc) ? 11 : 12;
         int lunch_end   = lunch_start + 2;
         if(gmt.hour >= lunch_start && gmt.hour < lunch_end)
           {
            reason = StringFormat("London lunch pause (%02d:00-%02d:00 UTC)", lunch_start, lunch_end);
            return false;
           }
        }
      reason = StringFormat("London/NY (%02d:00-%02d:00 UTC%s)", start_utc, end_utc,
                            InpSkipLondonLunch ? ", skip lunch" : "");
      return true;
     }
   reason = StringFormat("off-session (%02d:00 UTC; active %02d-%02d)", gmt.hour, start_utc, end_utc);
   return false;
  }

//+------------------------------------------------------------------+
//| Pip size, max spread, and minimum SL floor helpers               |
//+------------------------------------------------------------------+
double PipSize(const MarketSlot &m)
  {
   if(m.is_gold)
      return 0.10;
   double pt = SymbolInfoDouble(m.broker_symbol, SYMBOL_POINT);
   int digits = (int)SymbolInfoInteger(m.broker_symbol, SYMBOL_DIGITS);
   if(digits == 3 || digits == 5)
      return pt * 10.0;
   return pt;
  }

double MaxAllowedSpreadPrice(const MarketSlot &m)
  {
   if(m.is_gold)
      return InpMaxGoldSpread;
   double max_pips = m.is_jpy_cross ? InpMaxJpyCrossSpreadPips : InpMaxForexSpreadPips;
   return max_pips * PipSize(m);
  }

double MinSLFloorPrice(const MarketSlot &m)
  {
   if(m.is_gold)
      return InpMinGoldSLPrice;
   double min_pips = m.is_jpy_cross ? InpMinJpyCrossSLPips : InpMinForexSLPips;
   return min_pips * PipSize(m);
  }

//+------------------------------------------------------------------+
//| Broker-agnostic order send with filling mode fallback            |
//+------------------------------------------------------------------+
bool SendMarketOrderWithFallback(const string sym, const bool is_buy, const double volume,
                                 const double sl, const double tp, const string comment,
                                 ulong &out_ticket)
  {
   out_ticket = 0;
   int digits = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double norm_sl = (sl > 0.0) ? NormalizeDouble(sl, digits) : 0.0;
   double norm_tp = (tp > 0.0) ? NormalizeDouble(tp, digits) : 0.0;

   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   g_trade.SetTypeFillingBySymbol(sym);

   for(int attempt = 0; attempt < 4; attempt++)
     {
      if(attempt > 0)
         g_trade.SetTypeFilling(fills[attempt - 1]);
      bool ok = is_buy ? g_trade.Buy(volume, sym, 0.0, norm_sl, norm_tp, comment)
                       : g_trade.Sell(volume, sym, 0.0, norm_sl, norm_tp, comment);
      uint code = g_trade.ResultRetcode();
      if(ok && (code == TRADE_RETCODE_DONE || code == TRADE_RETCODE_DONE_PARTIAL || code == TRADE_RETCODE_PLACED))
        {
         out_ticket = g_trade.ResultOrder();
         return true;
        }
      if(code != TRADE_RETCODE_INVALID_FILL)
         break;
     }
   return false;
  }

bool ClosePositionWithFallback(const ulong ticket, const string sym, const double volume)
  {
   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   g_trade.SetTypeFillingBySymbol(sym);
   for(int attempt = 0; attempt < 4; attempt++)
     {
      if(attempt > 0)
         g_trade.SetTypeFilling(fills[attempt - 1]);
      bool ok = (volume > 0.0) ? g_trade.PositionClosePartial(ticket, volume, InpMaxSlippagePoints)
                               : g_trade.PositionClose(ticket, InpMaxSlippagePoints);
      uint code = g_trade.ResultRetcode();
      if(ok && (code == TRADE_RETCODE_DONE || code == TRADE_RETCODE_DONE_PARTIAL))
         return true;
      if(code != TRADE_RETCODE_INVALID_FILL)
         break;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Find market slot index by broker symbol                          |
//+------------------------------------------------------------------+
int FindMarketIndexByBroker(const string broker_sym)
  {
   for(int i = 0; i < ArraySize(g_markets); i++)
      if(g_markets[i].broker_symbol == broker_sym)
         return i;
   return -1;
  }

//+------------------------------------------------------------------+
//| Check M15 trend direction: +1 bull, -1 bear, 0 neutral           |
//+------------------------------------------------------------------+
int GetM15Direction(const MarketSlot &m)
  {
   double e20[1], e50[1];
   MqlRates r[1];
   if(CopyBuffer(m.m15_ema20, 0, 1, 1, e20) != 1) return 0;
   if(CopyBuffer(m.m15_ema50, 0, 1, 1, e50) != 1) return 0;
   if(CopyRates(m.broker_symbol, PERIOD_M15, 1, 1, r) != 1) return 0;
   if(e20[0] > e50[0] && r[0].close > e50[0]) return 1;
   if(e20[0] < e50[0] && r[0].close < e50[0]) return -1;
   return 0;
  }

//+------------------------------------------------------------------+
//| Helper: Normalize partial-close volume & enforce min remaining   |
//+------------------------------------------------------------------+
double NormalizePartialVolume(const string sym, const double open_vol, const double pct)
  {
   if(open_vol <= 0.0 || pct <= 0.0 || pct >= 100.0)
      return 0.0;
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   if(step <= 0.0 || vmin <= 0.0)
      return 0.0;
   double raw_close = open_vol * (pct / 100.0);
   double close_vol = MathFloor((raw_close + 1e-12) / step) * step;
   double rem_vol   = open_vol - close_vol;
   if(close_vol < vmin || rem_vol < vmin)
      return 0.0;
   int dec = 0;
   double sc = step;
   while(dec < 8 && MathAbs(sc - MathRound(sc)) > 1e-8) { sc *= 10.0; dec++; }
   return NormalizeDouble(close_vol, dec);
  }

void CleanupPositionVars(const string r_key, const string pt_key, const string pk_key)
  {
   GlobalVariableDel(r_key);
   GlobalVariableDel(pt_key);
   GlobalVariableDel(pk_key);
  }

//+------------------------------------------------------------------+
//| Active Trade Lifecycle Manager (runs every timer cycle)          |
//+------------------------------------------------------------------+
void ManageOpenPositions()
  {
   MqlDateTime gmt;
   TimeToStruct(CurrentUTC(), gmt);
   bool friday_flatten_now = (InpEnableFridayFlatten && gmt.day_of_week == 5 &&
                              (gmt.hour > 20 || (gmt.hour == 20 && gmt.min >= 30)));

   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0)
         continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;

      string sym     = PositionGetString(POSITION_SYMBOL);
      int idx        = FindMarketIndexByBroker(sym);
      string canon   = (idx >= 0) ? g_markets[idx].canonical : sym;
      long pos_type  = PositionGetInteger(POSITION_TYPE);
      bool is_buy    = (pos_type == POSITION_TYPE_BUY);
      double volume  = PositionGetDouble(POSITION_VOLUME);
      double entry   = PositionGetDouble(POSITION_PRICE_OPEN);
      double cur_sl  = PositionGetDouble(POSITION_SL);
      double cur_tp  = PositionGetDouble(POSITION_TP);
      datetime op_tm = (datetime)PositionGetInteger(POSITION_TIME);

      int digits     = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
      double point   = SymbolInfoDouble(sym, SYMBOL_POINT);
      int stops_lvl  = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);
      int freeze_lvl = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_FREEZE_LEVEL);

      MqlTick tick;
      if(!SymbolInfoTick(sym, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
         continue;

      // Retrieve or initialize 1R risk, partial stage (0/1/2), and peak R for this ticket
      string r_key  = StringFormat("JERVIS_R_%I64u", ticket);
      string pt_key = StringFormat("JERVIS_PT_%I64u", ticket);
      string pk_key = StringFormat("JERVIS_PK_%I64u", ticket);
      double init_r = GlobalVariableCheck(r_key) ? GlobalVariableGet(r_key) : 0.0;
      if(init_r <= 0.0 && cur_sl > 0.0)
        {
         init_r = MathAbs(entry - cur_sl);
         GlobalVariableSet(r_key, init_r);
        }

      double m5_atr_val = 0.0;
      if(idx >= 0 && g_markets[idx].ready)
        {
         double atr_buf[1];
         if(CopyBuffer(g_markets[idx].m5_atr, 0, 1, 1, atr_buf) == 1)
            m5_atr_val = atr_buf[0];
        }
      if(init_r <= 0.0 && m5_atr_val > 0.0)
        {
         init_r = 1.5 * m5_atr_val;
         GlobalVariableSet(r_key, init_r);
        }

      // 1. High-Impact Financial News Emergency Exit
      string news_reason = "";
      if(CheckNewsStatus(canon, news_reason) == 2)
        {
         PrintFormat("Jervis NEWS EXIT %s #%I64u: %s", sym, ticket, news_reason);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
            CleanupPositionVars(r_key, pt_key, pk_key);
         continue;
        }

      // 2. Unscheduled Flash-Volatility Shock Guard
      if(InpEnableShockExit && idx >= 0 && m5_atr_val > 0.0)
        {
         MqlRates live_bar[1];
         if(CopyRates(sym, PERIOD_M5, 0, 1, live_bar) == 1)
           {
            double bar_range = live_bar[0].high - live_bar[0].low;
            double spread    = tick.ask - tick.bid;
            double max_spr   = MaxAllowedSpreadPrice(g_markets[idx]);
            bool shock_bar   = (bar_range >= 3.0 * m5_atr_val);
            bool shock_spr   = (max_spr > 0.0 && spread >= 3.5 * max_spr);
            bool adverse     = is_buy ? (live_bar[0].close < live_bar[0].open)
                                      : (live_bar[0].close > live_bar[0].open);
            if((shock_bar || shock_spr) && adverse)
              {
               g_markets[idx].shock_cooldown_until = TimeTradeServer() + 900;
               PrintFormat("Jervis FLASH-SHOCK EXIT %s #%I64u (bar=%.1fx ATR, spread=%.5f)",
                           sym, ticket, bar_range / m5_atr_val, spread);
               if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
                  CleanupPositionVars(r_key, pt_key, pk_key);
               continue;
              }
           }
        }

      // 3. Friday Pre-Weekend Flatten
      if(friday_flatten_now)
        {
         PrintFormat("Jervis FRIDAY FLATTEN %s #%I64u", sym, ticket);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
            CleanupPositionVars(r_key, pt_key, pk_key);
         continue;
        }

      double mark   = is_buy ? tick.bid : tick.ask;
      double gain   = is_buy ? (mark - entry) : (entry - mark);
      double r_mult = (init_r > 0.0) ? (gain / init_r) : 0.0;
      double peak_r = GlobalVariableCheck(pk_key) ? GlobalVariableGet(pk_key) : 0.0;
      if(r_mult > peak_r)
        {
         peak_r = r_mult;
         GlobalVariableSet(pk_key, peak_r);
        }

      double held_min = (double)(TimeTradeServer() - op_tm) / 60.0;

      // 4. Early Failed-Move Cut (ported from NASDAQ winner: cuts dead trades before full -1.0R!)
      //    Triggers only if held >= 30m, never reached +0.45R, in drawdown <= -0.15R,
      //    AND latest closed M5 candle breaks back across M5 EMA(20) by >= 0.10 ATR.
      if(InpEnableFailedMoveCut && idx >= 0 && g_markets[idx].ready && m5_atr_val > 0.0 &&
         held_min >= InpFailedMoveMinMinutes && peak_r < 0.45 && r_mult <= -0.15)
        {
         double e20_buf[1];
         MqlRates closed_m5[1];
         if(CopyBuffer(g_markets[idx].m5_ema20, 0, 1, 1, e20_buf) == 1 &&
            CopyRates(sym, PERIOD_M5, 1, 1, closed_m5) == 1 && e20_buf[0] > 0.0)
           {
            bool ema_broken = is_buy ? (closed_m5[0].close < e20_buf[0] - 0.10 * m5_atr_val)
                                     : (closed_m5[0].close > e20_buf[0] + 0.10 * m5_atr_val);
            if(ema_broken)
              {
               PrintFormat("Jervis FAILED-MOVE CUT %s #%I64u (held=%.0fm, peak=%.2fR, now=%.2fR)",
                           sym, ticket, held_min, peak_r, r_mult);
               if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
                  CleanupPositionVars(r_key, pt_key, pk_key);
               continue;
              }
           }
        }

      // 5. Max Stagnant Hold Time Exit (4h default; never kills a protected Stage 1+ runner)
      if(InpMaxHoldMinutes > 0 && held_min >= InpMaxHoldMinutes &&
         r_mult < 0.50 && peak_r < InpBreakevenTriggerR)
        {
         PrintFormat("Jervis MAX-HOLD EXIT %s #%I64u (held=%.0fm, R=%.2f)", sym, ticket, held_min, r_mult);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
            CleanupPositionVars(r_key, pt_key, pk_key);
         continue;
        }

      // 6. Confirmed M15 Intermediate Trend Reversal Exit (only before Stage 1 BE; let runners trail!)
      if(InpExitOnM15Flip && r_mult < InpBreakevenTriggerR && peak_r < InpBreakevenTriggerR &&
         idx >= 0 && g_markets[idx].ready)
        {
         int m15_dir = GetM15Direction(g_markets[idx]);
         if((is_buy && m15_dir == -1) || (!is_buy && m15_dir == 1))
           {
            PrintFormat("Jervis M15 REVERSAL EXIT %s #%I64u (R=%.2f)", sym, ticket, r_mult);
            if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
               CleanupPositionVars(r_key, pt_key, pk_key);
            continue;
           }
        }

      // Respect broker freeze level before SL edits
      double freeze_dist = freeze_lvl * point;
      if(freeze_dist > 0.0 && cur_sl > 0.0 && MathAbs(mark - cur_sl) <= freeze_dist)
         continue;

      double min_stop_dist = MathMax(MathMax(stops_lvl, freeze_lvl), 2) * point;
      int pt_stage = GlobalVariableCheck(pt_key) ? (int)MathRound(GlobalVariableGet(pt_key)) : 0;
      bool partial_sent_this_cycle = false;

      // 7. STAGE 1 (+0.80R): Take 30% Partial 1 + Move SL to Breakeven+ (+0.08R)
      if(init_r > 0.0 && r_mult >= InpBreakevenTriggerR)
        {
         if(InpEnablePartialClose && pt_stage < 1 && InpAutoTrade)
           {
            double cvol1 = NormalizePartialVolume(sym, volume, InpPartial1Pct);
            if(cvol1 > 0.0)
              {
               if(ClosePositionWithFallback(ticket, sym, cvol1))
                 {
                  pt_stage = 1;
                  GlobalVariableSet(pt_key, 1.0);
                  partial_sent_this_cycle = true;
                  PrintFormat("Jervis STAGE-1 PARTIAL (%.0f%%) %s #%I64u closed %.2f lots at +%.2fR",
                              InpPartial1Pct, sym, ticket, cvol1, r_mult);
                 }
              }
           }

         double be_sl = NormalizeDouble(
            is_buy ? (entry + init_r * InpBreakevenLockR)
                   : (entry - init_r * InpBreakevenLockR),
            digits
         );
         bool be_better = is_buy ? (cur_sl <= 0.0 || be_sl > cur_sl + point)
                                 : (cur_sl <= 0.0 || be_sl < cur_sl - point);
         bool be_valid  = is_buy ? (be_sl < tick.bid - min_stop_dist)
                                 : (be_sl > tick.ask + min_stop_dist);
         if(be_better && be_valid && InpAutoTrade)
           {
            if(g_trade.PositionModify(ticket, be_sl, cur_tp))
              {
               cur_sl = be_sl;
               PrintFormat("Jervis STAGE-1 BE+ %s #%I64u SL -> %.*f (+%.2fR)",
                           sym, ticket, digits, be_sl, r_mult);
              }
           }
        }

      // 8. STAGE 2 (+1.25R): Ratchet SL into Positive Profit (+0.40R, preserving 0.85R room)
      if(init_r > 0.0 && r_mult >= InpProfitLock1TriggerR)
        {
         double lock1_sl = NormalizeDouble(
            is_buy ? (entry + init_r * InpProfitLock1SlR)
                   : (entry - init_r * InpProfitLock1SlR),
            digits
         );
         bool l1_better = is_buy ? (cur_sl <= 0.0 || lock1_sl > cur_sl + point)
                                 : (cur_sl <= 0.0 || lock1_sl < cur_sl - point);
         bool l1_valid  = is_buy ? (lock1_sl < tick.bid - min_stop_dist)
                                 : (lock1_sl > tick.ask + min_stop_dist);
         if(l1_better && l1_valid && InpAutoTrade)
           {
            if(g_trade.PositionModify(ticket, lock1_sl, cur_tp))
              {
               cur_sl = lock1_sl;
               PrintFormat("Jervis STAGE-2 LOCK (+%.2fR SL) %s #%I64u SL -> %.*f (at +%.2fR)",
                           InpProfitLock1SlR, sym, ticket, digits, lock1_sl, r_mult);
              }
           }
        }

      // 9. STAGE 3 (+1.50R): Take 50% of Remaining Volume + Ratchet SL to +0.80R
      if(init_r > 0.0 && r_mult >= InpPartial2TriggerR)
        {
         if(InpEnablePartialClose && pt_stage < 2 && !partial_sent_this_cycle && InpAutoTrade)
           {
            double cvol2 = NormalizePartialVolume(sym, volume, InpPartial2PctOfRem);
            if(cvol2 > 0.0)
              {
               if(ClosePositionWithFallback(ticket, sym, cvol2))
                 {
                  pt_stage = 2;
                  GlobalVariableSet(pt_key, 2.0);
                  PrintFormat("Jervis STAGE-3 PARTIAL (%.0f%% rem) %s #%I64u closed %.2f lots at +%.2fR",
                              InpPartial2PctOfRem, sym, ticket, cvol2, r_mult);
                 }
              }
           }

         double lock2_sl = NormalizeDouble(
            is_buy ? (entry + init_r * InpPartial2LockSlR)
                   : (entry - init_r * InpPartial2LockSlR),
            digits
         );
         bool l2_better = is_buy ? (cur_sl <= 0.0 || lock2_sl > cur_sl + point)
                                 : (cur_sl <= 0.0 || lock2_sl < cur_sl - point);
         bool l2_valid  = is_buy ? (lock2_sl < tick.bid - min_stop_dist)
                                 : (lock2_sl > tick.ask + min_stop_dist);
         if(l2_better && l2_valid && InpAutoTrade)
           {
            if(g_trade.PositionModify(ticket, lock2_sl, cur_tp))
              {
               cur_sl = lock2_sl;
               PrintFormat("Jervis STAGE-3 LOCK (+%.2fR SL) %s #%I64u SL -> %.*f (at +%.2fR)",
                           InpPartial2LockSlR, sym, ticket, digits, lock2_sl, r_mult);
              }
           }
        }

      // 10. STAGE 4 (+1.75R+): Closed-Bar Chandelier + M5 EMA(20) Shield for Final 35% Runner
      if(init_r > 0.0 && m5_atr_val > 0.0 && r_mult >= InpTrailStartR)
        {
         double trail_mult = (idx >= 0 && (g_markets[idx].is_gold || g_markets[idx].is_jpy_cross))
                             ? InpVolatileTrailAtrMult : InpForexTrailAtrMult;
         double trail_dist = m5_atr_val * trail_mult;
         MqlRates recent8[];
         ArraySetAsSeries(recent8, true);
         if(CopyRates(sym, PERIOD_M5, 1, 8, recent8) == 8)
           {
            // Anchor on CLOSED M5 bars only (never chases intrabar spike ticks!)
            double anchor = is_buy ? recent8[0].high : recent8[0].low;
            for(int k = 1; k < 8; k++)
              {
               if(is_buy) anchor = MathMax(anchor, recent8[k].high);
               else       anchor = MathMin(anchor, recent8[k].low);
              }
            double cand_sl = is_buy ? (anchor - trail_dist) : (anchor + trail_dist);

            // Shield runner behind M5 EMA(20) +/- 0.50 ATR so normal pullbacks don't wick SL out
            if(idx >= 0 && g_markets[idx].ready)
              {
               double e20_buf[1];
               if(CopyBuffer(g_markets[idx].m5_ema20, 0, 1, 1, e20_buf) == 1 && e20_buf[0] > 0.0)
                 {
                  double ema_shield = is_buy ? (e20_buf[0] - 0.50 * m5_atr_val)
                                             : (e20_buf[0] + 0.50 * m5_atr_val);
                  if(is_buy) cand_sl = MathMin(cand_sl, ema_shield);
                  else       cand_sl = MathMax(cand_sl, ema_shield);
                 }
              }

            double min_breath = MathMax(min_stop_dist, 1.50 * m5_atr_val);
            cand_sl = NormalizeDouble(cand_sl, digits);
            double min_step = MathMax(0.25 * m5_atr_val, point * 3.0);
            bool improves = is_buy ? (cur_sl <= 0.0 || cand_sl >= cur_sl + min_step)
                                   : (cur_sl <= 0.0 || cand_sl <= cur_sl - min_step);
            bool valid = is_buy ? (cand_sl < tick.bid - min_breath)
                                : (cand_sl > tick.ask + min_breath);
            if(improves && valid && InpAutoTrade)
              {
               if(g_trade.PositionModify(ticket, cand_sl, cur_tp))
                  PrintFormat("Jervis TRAIL %s #%I64u SL -> %.*f (+%.2fR)",
                              sym, ticket, digits, cand_sl, r_mult);
              }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Pass 1: Evaluate one symbol on newly closed M5 bar & score setup |
//+------------------------------------------------------------------+
bool EvaluateMarketCandidate(const int i, EntryCandidate &out_cand)
  {
   if(!g_markets[i].ready)
      return false;

   string sym   = g_markets[i].broker_symbol;
   string canon = g_markets[i].canonical;

   // Session gate (blocks NEW entries only; ManageOpenPositions() still manages open trades 24/7!)
   string sess_reason = "";
   if(!IsInActiveSession(sess_reason))
     {
      bool has_open = false;
      for(int p = 0; p < PositionsTotal(); p++)
        {
         ulong tk = PositionGetTicket(p);
         if(tk != 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic && PositionGetString(POSITION_SYMBOL) == sym)
           {
            has_open = true;
            break;
           }
        }
      g_markets[i].status = has_open ? "MANAGING OPEN TRADE (new entries off-session)" : ("paused: " + sess_reason);
      return false;
     }

   // News gate
   string news_reason = "";
   int news_state = CheckNewsStatus(canon, news_reason);
   if(news_state > 0)
     {
      g_markets[i].status = "blocked: " + news_reason;
      return false;
     }

   // Post-shock, post-loss cooldown, and per-symbol daily loss cap
   if(TimeTradeServer() < g_markets[i].shock_cooldown_until)
     {
      g_markets[i].status = "flash-shock cooldown";
      return false;
     }
   if(HasRecentSymbolLoss(sym, InpPostLossCooldownMin))
     {
      g_markets[i].status = "post-loss cooldown";
      return false;
     }
   if(InpMaxLossesPerSymPerDay > 0 && CountTodaySymbolLosses(sym) >= InpMaxLossesPerSymPerDay)
     {
      g_markets[i].status = "daily symbol loss cap hit";
      return false;
     }

   // Detect newly closed M5 bar
   MqlRates m5[];
   ArraySetAsSeries(m5, true);
   if(CopyRates(sym, PERIOD_M5, 0, 20, m5) < 15)
     {
      g_markets[i].status = "loading M5 bars";
      return false;
     }
   datetime closed_bar = m5[1].time;
   if(closed_bar == g_markets[i].last_m5_bar)
      return false;

   // Fresh-bar guard: never chase a stale M5 close after restart/reconnect/cooldown
   if(InpMaxBarAgeSeconds > 0 && !MQLInfoInteger(MQL_TESTER))
     {
      long bar_age_sec = (long)(TimeTradeServer() - m5[0].time);
      if(bar_age_sec > InpMaxBarAgeSeconds)
        {
         g_markets[i].last_m5_bar = closed_bar;
         g_markets[i].status = StringFormat("stale M5 bar skipped (%ds old)", (int)bar_age_sec);
         return false;
        }
     }

   // Quote & indicator load (do NOT stamp last_m5_bar until tick & all indicator buffers are ready!)
   MqlTick tick;
   if(!SymbolInfoTick(sym, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
     {
      g_markets[i].status = "waiting for quote";
      return false;
     }

   // 1. H1 Macro Trend, ADX(14), EMA Separation & H1 Overextension Filter
   double h1_e50[], h1_e200[], h1_adx[], h1_pdi[], h1_mdi[], h1_atr[];
   ArraySetAsSeries(h1_e50, true);
   ArraySetAsSeries(h1_e200, true);
   ArraySetAsSeries(h1_adx, true);
   ArraySetAsSeries(h1_pdi, true);
   ArraySetAsSeries(h1_mdi, true);
   ArraySetAsSeries(h1_atr, true);
   MqlRates h1[];
   ArraySetAsSeries(h1, true);

   double m15_atr[];
   ArraySetAsSeries(m15_atr, true);

   double m5_e20[], m5_e50[], m5_rsi[], m5_atr[];
   ArraySetAsSeries(m5_e20, true);
   ArraySetAsSeries(m5_e50, true);
   ArraySetAsSeries(m5_rsi, true);
   ArraySetAsSeries(m5_atr, true);

   if(CopyBuffer(g_markets[i].h1_ema50, 0, 1, 5, h1_e50) < 5 ||
      CopyBuffer(g_markets[i].h1_ema200, 0, 1, 2, h1_e200) < 2 ||
      CopyBuffer(g_markets[i].h1_adx, 0, 1, 2, h1_adx) < 2 ||
      CopyBuffer(g_markets[i].h1_adx, 1, 1, 2, h1_pdi) < 2 ||
      CopyBuffer(g_markets[i].h1_adx, 2, 1, 2, h1_mdi) < 2 ||
      CopyBuffer(g_markets[i].h1_atr, 0, 1, 2, h1_atr) < 2 ||
      CopyRates(sym, PERIOD_H1, 1, 2, h1) < 2 ||
      CopyBuffer(g_markets[i].m15_atr, 0, 1, 21, m15_atr) < 20 ||
      CopyBuffer(g_markets[i].m5_ema20, 0, 1, 5, m5_e20) < 5 ||
      CopyBuffer(g_markets[i].m5_ema50, 0, 1, 2, m5_e50) < 2 ||
      CopyBuffer(g_markets[i].m5_rsi, 0, 1, 5, m5_rsi) < 5 ||
      CopyBuffer(g_markets[i].m5_atr, 0, 1, 2, m5_atr) < 2)
     {
      g_markets[i].status = "syncing indicator buffers";
      return false;
     }

   // All data & indicators for this closed M5 bar are ready — now mark bar consumed
   g_markets[i].last_m5_bar = closed_bar;

   int dir = 0;
   if(h1[0].close > h1_e50[0] && h1_e50[0] > h1_e200[0] &&
      h1_e50[0] > h1_e50[3] && h1_adx[0] >= InpMinADX && h1_pdi[0] > h1_mdi[0])
      dir = 1;
   else if(h1[0].close < h1_e50[0] && h1_e50[0] < h1_e200[0] &&
           h1_e50[0] < h1_e50[3] && h1_adx[0] >= InpMinADX && h1_mdi[0] > h1_pdi[0])
      dir = -1;

   if(dir == 0)
     {
      g_markets[i].status = StringFormat("H1 neutral (ADX %.1f)", h1_adx[0]);
      return false;
     }

   if(h1_atr[0] > 0.0)
     {
      if(MathAbs(h1_e50[0] - h1_e200[0]) < 0.25 * h1_atr[0])
        {
         g_markets[i].status = "H1 EMAs too compressed";
         return false;
        }
      if(MathAbs(h1[0].close - h1_e50[0]) > 4.0 * h1_atr[0])
        {
         g_markets[i].status = "H1 overextended from EMA50";
         return false;
        }
     }

   // 2. M15 Intermediate Alignment & Volatility Regime
   int m15_dir = GetM15Direction(g_markets[i]);
   if(m15_dir != dir)
     {
      g_markets[i].status = StringFormat("H1 %s | M15 misaligned", dir == 1 ? "BULL" : "BEAR");
      return false;
     }

   double atr_sum = 0.0;
   for(int k = 0; k < 20; k++) atr_sum += m15_atr[k];
   double atr_avg = atr_sum / 20.0;
   if(atr_avg <= 0.0 || (m15_atr[0] / atr_avg) < InpMinM15AtrRatio)
     {
      g_markets[i].status = "M15 low volatility chop";
      return false;
     }

   // 3. M5 Execution Spread & Spike Filters
   double atr = m5_atr[0];
   if(atr <= 0.0)
     {
      g_markets[i].status = "M5 ATR zero";
      return false;
     }

   double spread = tick.ask - tick.bid;
   if(spread > MaxAllowedSpreadPrice(g_markets[i]) || (spread / atr) > 0.25)
     {
      g_markets[i].status = "spread filter";
      return false;
     }

   if((m5[1].high - m5[1].low) > 2.8 * atr)
     {
      g_markets[i].status = "M5 spike bar skipped";
      return false;
     }

   // 4. M5 EMA(20) Alignment/Slope + Value-Zone Pullback + EMA20 Reclaim/Anti-Chase + RSI
   bool m5_aligned = (dir == 1)
                     ? (m5_e20[0] > m5_e50[0] && m5_e20[0] > m5_e20[1])
                     : (m5_e20[0] < m5_e50[0] && m5_e20[0] < m5_e20[1]);
   if(!m5_aligned)
     {
      g_markets[i].status = StringFormat("%s trend | M5 EMA20 slope unaligned", dir == 1 ? "BULL" : "BEAR");
      return false;
     }

   bool touched_zone = false;
   double min_rsi = 100.0, max_rsi = 0.0;
   for(int b = 0; b < 4; b++)
     {
      if(dir == 1 && m5[b + 1].low <= m5_e20[b] + 0.35 * atr)
         touched_zone = true;
      if(dir == -1 && m5[b + 1].high >= m5_e20[b] - 0.35 * atr)
         touched_zone = true;
      if(m5_rsi[b] < min_rsi) min_rsi = m5_rsi[b];
      if(m5_rsi[b] > max_rsi) max_rsi = m5_rsi[b];
     }

   // Require signal candle to reclaim EMA(20) on trend side (and stay above/below EMA50) without chasing > 1.25 ATR
   bool reclaimed_and_near = (dir == 1)
                             ? (m5[1].close > m5_e20[0] && m5[1].close > m5_e50[0] && (m5[1].close - m5_e20[0]) <= 1.25 * atr)
                             : (m5[1].close < m5_e20[0] && m5[1].close < m5_e50[0] && (m5_e20[0] - m5[1].close) <= 1.25 * atr);
   if(!touched_zone || !reclaimed_and_near)
     {
      g_markets[i].status = StringFormat("%s trend (ADX %.0f) | waiting value-zone pullback", dir == 1 ? "BULL" : "BEAR", h1_adx[0]);
      return false;
     }

   bool rsi_ok = (dir == 1)
                 ? (min_rsi <= 48.0 && m5_rsi[0] > m5_rsi[1] && m5_rsi[0] >= 42.0 && m5_rsi[0] <= 68.0)
                 : (max_rsi >= 52.0 && m5_rsi[0] < m5_rsi[1] && m5_rsi[0] >= 32.0 && m5_rsi[0] <= 58.0);
   if(!rsi_ok)
     {
      g_markets[i].status = StringFormat("%s pullback | RSI %.1f waiting turn", dir == 1 ? "BULL" : "BEAR", m5_rsi[0]);
      return false;
     }

   // 5. M5 Price-Action Candle Confirmation (with minimum ATR range filter against micro-bar noise)
   string pattern = DetectCandleConfirmation(m5[1], m5[2], dir, atr);
   if(pattern == "")
     {
      g_markets[i].status = StringFormat("%s pullback | waiting quality candle", dir == 1 ? "BULL" : "BEAR");
      return false;
     }

   // 6. Volatility-Calibrated Structural SL (reject overextended stops instead of clamping inside swing!)
   double entry = (dir == 1) ? tick.ask : tick.bid;
   double swing = (dir == 1) ? m5[1].low : m5[1].high;
   for(int b = 2; b <= 8; b++)
     {
      if(dir == 1) swing = MathMin(swing, m5[b].low);
      else         swing = MathMax(swing, m5[b].high);
     }

   double min_sl_mult = g_markets[i].is_gold ? 1.8 : (g_markets[i].is_jpy_cross ? 1.6 : 1.3);
   double max_sl_mult = g_markets[i].is_gold ? 3.6 : (g_markets[i].is_jpy_cross ? 3.4 : 3.0);
   double buf_mult    = (g_markets[i].is_gold || g_markets[i].is_jpy_cross) ? 0.50 : 0.40;
   double target_rr   = g_markets[i].is_gold ? InpGoldTargetRR : InpForexTargetRR;

   double raw_dist = (dir == 1 ? (entry - swing) : (swing - entry)) + buf_mult * atr;
   if(raw_dist > max_sl_mult * atr)
     {
      g_markets[i].status = "blocked: structural SL overextended";
      return false;
     }
   double sl_floor = MinSLFloorPrice(g_markets[i]);
   double sl_dist  = MathMax(MathMax(min_sl_mult * atr, sl_floor), raw_dist);
   if(sl_dist > 5.5 * atr)
     {
      g_markets[i].status = "blocked: dead-market M5 ATR too low for SL floor";
      return false;
     }

   // Key-Level Room-to-Run Guard (avoid buying directly under PDH or selling into PDL)
   if(InpEnableKeyLevelGuard)
     {
      MqlRates d1[];
      ArraySetAsSeries(d1, true);
      if(CopyRates(sym, PERIOD_D1, 1, 1, d1) == 1)
        {
         double brk_buf = 0.15 * atr;
         if(dir == 1 && entry < d1[0].high + brk_buf && (d1[0].high - entry) < sl_dist)
           {
            g_markets[i].status = "blocked: too close to Prior Day High";
            return false;
           }
         if(dir == -1 && entry > d1[0].low - brk_buf && (entry - d1[0].low) < sl_dist)
           {
            g_markets[i].status = "blocked: too close to Prior Day Low";
            return false;
           }
        }
     }

   // Respect broker stops level
   double point     = SymbolInfoDouble(sym, SYMBOL_POINT);
   int digits       = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   int stops_lvl    = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);
   double min_stops = MathMax(stops_lvl * point, point * 5.0) + spread;
   if(sl_dist < min_stops)
      sl_dist = min_stops;

   double tp_dist = sl_dist * target_rr;
   double sl = NormalizeDouble(dir == 1 ? (entry - sl_dist) : (entry + sl_dist), digits);
   double tp = NormalizeDouble(dir == 1 ? (entry + tp_dist) : (entry - tp_dist), digits);

   // Composite Setup Quality Score (ranks competing pairs on the same M5 bar)
   double ema_prox  = 1.0 - MathMin(1.0, MathAbs(m5[1].close - m5_e20[0]) / (1.25 * atr));
   double spr_eff   = 1.0 - MathMin(1.0, (spread / atr) / 0.25);
   double pat_bonus = (pattern == "engulfing") ? 8.0 : ((pattern == "displacement") ? 6.0 : 4.0);
   double score     = MathMin(h1_adx[0], 50.0) + ema_prox * 20.0 + spr_eff * 15.0 + pat_bonus;

   out_cand.slot_idx   = i;
   out_cand.dir        = dir;
   out_cand.closed_bar = closed_bar;
   out_cand.pattern    = pattern;
   out_cand.entry      = entry;
   out_cand.sl         = sl;
   out_cand.tp         = tp;
   out_cand.sl_dist    = sl_dist;
   out_cand.h1_adx     = h1_adx[0];
   out_cand.score      = score;
   return true;
  }

//+------------------------------------------------------------------+
//| Pass 2: Rank candidates by quality & execute inside atomic mutex |
//+------------------------------------------------------------------+
void ExecuteRankedCandidates(EntryCandidate &cands[])
  {
   int n = ArraySize(cands);
   // Insertion sort descending by score
   for(int a = 1; a < n; a++)
     {
      EntryCandidate key = cands[a];
      int b = a - 1;
      while(b >= 0 && cands[b].score < key.score)
        {
         cands[b + 1] = cands[b];
         b--;
        }
      cands[b + 1] = key;
     }

   long login_id = AccountInfoInteger(ACCOUNT_LOGIN);
   for(int idx = 0; idx < n; idx++)
     {
      int i        = cands[idx].slot_idx;
      string sym   = g_markets[i].broker_symbol;
      string canon = g_markets[i].canonical;
      int dir      = cands[idx].dir;
      int digits   = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);

      if(!AcquireExecutionMutex(g_exec_mutex_key, 500))
        {
         g_markets[i].status = "mutex busy; skipped";
         continue;
        }

      // Per-symbol bar dedup inside mutex -> impossible to double-enter across charts!
      string bar_key = StringFormat("JERVIS_FX_BAR_%I64d_%s", login_id, canon);
      if(!MQLInfoInteger(MQL_TESTER) && GlobalVariableCheck(bar_key) &&
         (datetime)GlobalVariableGet(bar_key) == cands[idx].closed_bar)
        {
         g_markets[i].status = "dedup: already traded this M5 bar";
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      // Re-verify portfolio risk, open positions & currency cap inside mutex
      string gate_reason = "";
      if(!PortfolioRiskGatesPass(canon, sym, gate_reason))
        {
         g_markets[i].status = "blocked: " + gate_reason;
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      double vol = CalculateRiskVolume(sym, dir, cands[idx].entry, cands[idx].sl);
      if(vol <= 0.0)
        {
         g_markets[i].status = "blocked: min lot exceeds risk budget";
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      if(!InpAutoTrade)
        {
         g_markets[i].status = StringFormat("[SIGNAL Q=%.0f] %s %s vol=%.2f",
                                            cands[idx].score, dir == 1 ? "BUY" : "SELL", cands[idx].pattern, vol);
         PrintFormat("Jervis [DRY-RUN] %s %s vol=%.2f entry=%.*f SL=%.*f TP=%.*f (%s | score=%.1f ADX=%.1f)",
                     dir == 1 ? "BUY" : "SELL", sym, vol, digits, cands[idx].entry,
                     digits, cands[idx].sl, digits, cands[idx].tp, cands[idx].pattern, cands[idx].score, cands[idx].h1_adx);
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      // Stamp bar key before broker call so concurrent instances immediately see it
      if(!MQLInfoInteger(MQL_TESTER))
        {
         GlobalVariableTemp(bar_key);
         GlobalVariableSet(bar_key, (double)cands[idx].closed_bar);
        }

      ulong ticket = 0;
      string order_comment = "Jervis " + cands[idx].pattern;
      if(SendMarketOrderWithFallback(sym, dir == 1, vol, cands[idx].sl, cands[idx].tp, order_comment, ticket))
        {
         if(ticket > 0)
           {
            GlobalVariableSet(StringFormat("JERVIS_R_%I64u", ticket), MathAbs(cands[idx].entry - cands[idx].sl));
            GlobalVariableSet(StringFormat("JERVIS_PK_%I64u", ticket), 0.0);
           }
         g_markets[i].status = StringFormat("OPENED %s %.2f lots (%s Q=%.0f)",
                                            dir == 1 ? "BUY" : "SELL", vol, cands[idx].pattern, cands[idx].score);
         PrintFormat("Jervis OPENED %s %s #%I64u vol=%.2f entry=%.*f SL=%.*f TP=%.*f (%s | score=%.1f ADX=%.1f)",
                     dir == 1 ? "BUY" : "SELL", sym, ticket, vol, digits, cands[idx].entry,
                     digits, cands[idx].sl, digits, cands[idx].tp, cands[idx].pattern, cands[idx].score, cands[idx].h1_adx);
        }
      else
        {
         if(!MQLInfoInteger(MQL_TESTER))
            GlobalVariableDel(bar_key);
         g_markets[i].status = "order error: " + g_trade.ResultRetcodeDescription();
         PrintFormat("Jervis ORDER FAILED %s %s: %u (%s)",
                     dir == 1 ? "BUY" : "SELL", sym, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
        }

      ReleaseExecutionMutex(g_exec_mutex_key);
     }
  }

//+------------------------------------------------------------------+
//| Candle confirmation: Engulfing, Pin Bar, or Displacement Close   |
//| Enforces minimum ATR range & body/wick size against micro-noise  |
//+------------------------------------------------------------------+
string DetectCandleConfirmation(const MqlRates &cur, const MqlRates &prev, const int dir, const double atr)
  {
   double range = cur.high - cur.low;
   if(range <= 1e-12)
      return "";
   if(atr > 0.0 && range < 0.50 * atr)
      return "";

   double body      = MathAbs(cur.close - cur.open);
   double close_loc = (cur.close - cur.low) / range;
   double prev_lo   = MathMin(prev.open, prev.close);
   double prev_hi   = MathMax(prev.open, prev.close);
   double cur_lo    = MathMin(cur.open, cur.close);
   double cur_hi    = MathMax(cur.open, cur.close);

   if(dir == 1)
     {
      bool bull = (cur.close > cur.open);
      if(bull && prev.close <= prev.open && cur_lo <= prev_lo && cur_hi >= prev_hi &&
         close_loc >= 0.60 && (atr <= 0.0 || body >= 0.30 * atr))
         return "engulfing";
      double lower_wick = cur_lo - cur.low;
      double eff_body   = MathMax(body, range * 0.05);
      if(lower_wick >= 1.4 * eff_body && close_loc >= 0.65 && (atr <= 0.0 || lower_wick >= 0.35 * atr))
         return "pin_bar";
      if(bull && cur.close > prev.high && (body / range) >= 0.50 && close_loc >= 0.70 &&
         (atr <= 0.0 || body >= 0.30 * atr))
         return "displacement";
      return "";
     }

   bool bear = (cur.close < cur.open);
   if(bear && prev.close >= prev.open && cur_lo <= prev_lo && cur_hi >= prev_hi &&
      close_loc <= 0.40 && (atr <= 0.0 || body >= 0.30 * atr))
      return "engulfing";
   double upper_wick = cur.high - cur_hi;
   double eff_body   = MathMax(body, range * 0.05);
   if(upper_wick >= 1.4 * eff_body && close_loc <= 0.35 && (atr <= 0.0 || upper_wick >= 0.35 * atr))
      return "pin_bar";
   if(bear && cur.close < prev.low && (body / range) >= 0.50 && close_loc <= 0.30 &&
      (atr <= 0.0 || body >= 0.30 * atr))
      return "displacement";
   return "";
  }

//+------------------------------------------------------------------+
//| Portfolio risk, position cap, and currency exposure gates        |
//+------------------------------------------------------------------+
bool PortfolioRiskGatesPass(const string canonical, const string broker_sym, string &reason)
  {
   int open_total = 0;
   string ccy1 = "", ccy2 = "";
   GetSymbolCurrencies(canonical, ccy1, ccy2);
   int ccy1_count = 0, ccy2_count = 0;

   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      string psym = PositionGetString(POSITION_SYMBOL);
      if(psym == broker_sym)
        {
         reason = "position already open on symbol";
         return false;
        }
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;
      open_total++;
      int midx = FindMarketIndexByBroker(psym);
      string pcanon = (midx >= 0) ? g_markets[midx].canonical : psym;
      string pc1 = "", pc2 = "";
      GetSymbolCurrencies(pcanon, pc1, pc2);
      if(ccy1 != "" && (pc1 == ccy1 || pc2 == ccy1)) ccy1_count++;
      if(ccy2 != "" && (pc1 == ccy2 || pc2 == ccy2)) ccy2_count++;
     }

   if(open_total >= InpMaxOpenPositions)
     {
      reason = "max open positions reached";
      return false;
     }
   if(ccy1_count >= InpMaxPerCurrency || ccy2_count >= InpMaxPerCurrency)
     {
      reason = "per-currency exposure cap reached";
      return false;
     }
   if(InpMaxPortfolioLossesDay > 0 && CountTodayPortfolioLosses() >= InpMaxPortfolioLossesDay)
     {
      reason = StringFormat("daily portfolio loss lockout (%d losses)", InpMaxPortfolioLossesDay);
      return false;
     }

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(balance <= 0.0 || equity <= 0.0)
     {
      reason = "invalid account balance";
      return false;
     }
   if(ClosedTradingPnl(StartOfDay()) <= -balance * (InpMaxDailyLossPercent / 100.0))
     {
      reason = "daily loss limit hit";
      return false;
     }
   if(ClosedTradingPnl(StartOfWeek()) <= -balance * (InpMaxWeeklyLossPercent / 100.0))
     {
      reason = "weekly loss limit hit";
      return false;
     }
   double peak = GlobalVariableGet(g_peak_equity_key);
   if(peak > 0.0 && equity <= peak * (1.0 - InpMaxDrawdownPercent / 100.0))
     {
      reason = "peak equity drawdown limit";
      return false;
     }
   return true;
  }

datetime StartOfDay()
  {
   MqlDateTime tm;
   TimeToStruct(TimeTradeServer(), tm);
   tm.hour = 0; tm.min = 0; tm.sec = 0;
   return StructToTime(tm);
  }

datetime StartOfWeek()
  {
   datetime today = StartOfDay();
   MqlDateTime tm;
   TimeToStruct(today, tm);
   int since_mon = (tm.day_of_week + 6) % 7;
   return today - since_mon * 86400;
  }

double ClosedTradingPnl(const datetime since)
  {
   if(!HistorySelect(since, TimeTradeServer() + 60))
      return 0.0;
   double result = 0.0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong ticket = HistoryDealGetTicket(i);
      if(ticket == 0) continue;
      long type = HistoryDealGetInteger(ticket, DEAL_TYPE);
      if(type == DEAL_TYPE_BUY || type == DEAL_TYPE_SELL)
         result += HistoryDealGetDouble(ticket, DEAL_PROFIT)
                   + HistoryDealGetDouble(ticket, DEAL_SWAP)
                   + HistoryDealGetDouble(ticket, DEAL_COMMISSION)
                   + HistoryDealGetDouble(ticket, DEAL_FEE);
     }
   return result;
  }

bool HasRecentSymbolLoss(const string sym, const int cooldown_minutes)
  {
   if(cooldown_minutes <= 0)
      return false;
   datetime now_srv = TimeTradeServer();
   if(!HistorySelect(now_srv - cooldown_minutes * 60, now_srv + 60))
      return false;
   double scratch_floor = MathMax(5.0, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != sym) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double net = HistoryDealGetDouble(tk, DEAL_PROFIT)
                   + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION)
                   + HistoryDealGetDouble(tk, DEAL_FEE);
      if(net < -scratch_floor)
         return true;
     }
   return false;
  }

int CountTodaySymbolLosses(const string sym)
  {
   if(!HistorySelect(StartOfDay(), TimeTradeServer() + 60))
      return 0;
   double scratch_floor = MathMax(5.0, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   int losses = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != sym) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double net = HistoryDealGetDouble(tk, DEAL_PROFIT)
                   + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION)
                   + HistoryDealGetDouble(tk, DEAL_FEE);
      if(net < -scratch_floor)
         losses++;
     }
   return losses;
  }

int CountTodayPortfolioLosses()
  {
   if(!HistorySelect(StartOfDay(), TimeTradeServer() + 60))
      return 0;
   double scratch_floor = MathMax(5.0, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   ulong seen_pos[];
   ArrayResize(seen_pos, 0);
   int losses = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double net = HistoryDealGetDouble(tk, DEAL_PROFIT)
                   + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION)
                   + HistoryDealGetDouble(tk, DEAL_FEE);
      if(net < -scratch_floor)
        {
         ulong pos_id = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
         bool dup = false;
         for(int k = 0; k < ArraySize(seen_pos); k++)
            if(seen_pos[k] == pos_id) { dup = true; break; }
         if(!dup)
           {
            int n = ArraySize(seen_pos);
            ArrayResize(seen_pos, n + 1);
            seen_pos[n] = pos_id;
            losses++;
           }
        }
     }
   return losses;
  }

//+------------------------------------------------------------------+
//| Broker-agnostic risk-based lot sizing (works on ANY currency)    |
//+------------------------------------------------------------------+
double CalculateRiskVolume(const string sym, const int dir, const double entry, const double sl)
  {
   double loss_per_lot = 0.0;
   ENUM_ORDER_TYPE otype = (dir == 1) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(OrderCalcProfit(otype, sym, 1.0, entry, sl, loss_per_lot))
      loss_per_lot = MathAbs(loss_per_lot);

   if(loss_per_lot <= 0.0)
     {
      double tick_size = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tick_val  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
      if(tick_val <= 0.0)
         tick_val = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      if(tick_size <= 0.0 || tick_val <= 0.0)
         return 0.0;
      loss_per_lot = (MathAbs(entry - sl) / tick_size) * tick_val;
     }

   if(loss_per_lot <= 0.0)
      return 0.0;

   double equity    = AccountInfoDouble(ACCOUNT_EQUITY);
   double risk_cash = equity * (InpRiskPercent / 100.0);
   double raw_vol   = risk_cash / loss_per_lot;

   // Margin / leverage safety cap: never consume > 25% of equity in margin on one trade
   double margin_1lot = 0.0;
   if(OrderCalcMargin(otype, sym, 1.0, entry, margin_1lot) && margin_1lot > 0.0)
     {
      double max_margin_vol = (equity * 0.25) / margin_1lot;
      if(raw_vol > max_margin_vol)
         raw_vol = max_margin_vol;
     }
   double step      = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double min_vol   = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double max_vol   = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   if(step <= 0.0 || min_vol <= 0.0 || max_vol <= 0.0)
      return 0.0;

   double vol = MathFloor((raw_vol + 1e-12) / step) * step;
   if(vol < min_vol)
      return 0.0;
   if(vol > max_vol)
      vol = MathFloor(max_vol / step) * step;

   int dec = 0;
   double scaled = step;
   while(dec < 8 && MathAbs(scaled - MathRound(scaled)) > 1e-8)
     {
      scaled *= 10.0;
      dec++;
     }
   return NormalizeDouble(vol, dec);
  }

//+------------------------------------------------------------------+
//| On-chart live status dashboard                                   |
//+------------------------------------------------------------------+
void RenderDashboard()
  {
   string sess = "";
   IsInActiveSession(sess);
   string mode_str = ((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO) ? "DEMO" : "LIVE";

   string out = StringFormat("JERVIS FOREX & GOLD EA v2.20 | %s | %s | %s\n",
                             AccountInfoString(ACCOUNT_SERVER), mode_str,
                             InpAutoTrade ? "AUTO-TRADE ON" : "SCAN ONLY");
   if(g_multi_chart_warn)
      out += "WARNING: Duplicate EA chart detected! Keep EA on ONE chart only (mutex active).\n";
   int own_open = 0;
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk != 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         own_open++;
     }
   out += StringFormat("Strategy: H1/M15 -> M5 Ranked Pullback | Risk: %.2f%% | Open: %d/%d | Daily Losses: %d/%d\n",
                       InpRiskPercent, own_open, InpMaxOpenPositions,
                       CountTodayPortfolioLosses(), InpMaxPortfolioLossesDay);
   out += StringFormat("Session: %s | News Guard: %s | UTC: %s\n",
                       sess, g_news_banner, TimeToString(CurrentUTC(), TIME_MINUTES));
   out += "------------------------------------------------------------------\n";
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      string label = (g_markets[i].broker_symbol != "") ? g_markets[i].broker_symbol : g_markets[i].canonical;
      out += StringFormat("%-10s : %s\n", label, g_markets[i].status);
     }
   Comment(out);
  }
//+------------------------------------------------------------------+
