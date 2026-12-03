//+------------------------------------------------------------------+
//| Jervis Dedicated NASDAQ-100 EA (Broker-Agnostic v2.20)           |
//| Works with ANY MT5 broker (auto-discovers NAS100/USTEC/US100/etc)|
//| Strategy: DST-Aware NY Session Triple-Engine (H1/M15 -> M5)      |
//|   Engine 0 (08:30-09:20 ET): NY Pre-Market Futures Trend Pullback|
//|   Engine A (09:40-12:00 ET): 10m ORB + Session VWAP + Retest     |
//|   Engine B (09:45-15:00 ET): H1/M15 Trend + VWAP/EMA20 Pullback  |
//|   + PDH/PDL Guard + Friday 12:30 ET Cutoff + Cross-Chart Mutex   |
//| Lifecycle: Failed-ORB 20m Cut + 4-Stage Profit Ladder (+0.8R BE/ |
//|   30%, +1.25R Lock, +1.5R 50% Rem/Lock, +1.75R Runner Trail) +   |
//|   USD High-Impact News Exit + 15:50 ET EOD Flatten               |
//+------------------------------------------------------------------+
#property copyright "Jervis Trading Systems"
#property version   "2.20"
#property strict
#property description "Dedicated broker-agnostic MT5 NASDAQ-100 EA v2.20 with NY Pre-Market + ORB + VWAP, Friday early cutoff, 4-stage profit-locking ladder, news exit & EOD flatten."

#include <Trade\Trade.mqh>

//--- 1. Broker & Account Settings
input group "=== 1. Broker & Account (Works With Any MT5 Broker) ==="
input string InpBrokerSymbolOverride  = "";       // Leave BLANK to auto-discover NAS100/USTEC/US100/NDX100
input bool   InpAutoTrade             = true;     // Enable automated entries & trade management
input bool   InpAllowLiveTrading      = false;    // Allow LIVE accounts (false = Demo-only safety lock)
input string InpServerFilter          = "";       // Optional broker server substring (blank = ANY broker)
input int    InpScanSeconds           = 2;        // Management & scan interval (seconds)
input ulong  InpMagic                 = 26092903; // Unique Magic Number (distinct from Forex/Gold EA)
input int    InpMaxSlippagePoints     = 50;       // Max order deviation in broker points
input int    InpMaxBarAgeSeconds      = 45;       // Max seconds into new M5 bar allowed for fresh entry (0 = off)
input int    InpTesterGmtOffsetHours  = 0;        // Strategy Tester only: broker server GMT offset (hours)

//--- 2. Risk & Session Guardrails
input group "=== 2. Risk & Daily Limits ==="
input double InpRiskPercent           = 0.50;     // Risk per trade (% of equity, e.g. 0.50 = 0.5%)
input int    InpMaxTradesPerDay       = 2;        // Max NASDAQ trades per NY session
input int    InpMaxLossesPerDay       = 2;        // Daily losing-trade lockout per NY session (0 = off)
input double InpMaxDailyLossPercent   = 1.5;      // Daily realized loss stop (% of balance)
input double InpMaxWeeklyLossPercent  = 3.5;      // Weekly realized loss stop (% of balance)
input double InpMaxDrawdownPercent    = 7.0;      // Peak equity drawdown stop (%)

//--- 3. NASDAQ Strategy Parameters (NY Pre-Market & Cash Session)
input group "=== 3. NASDAQ Triple-Engine Settings ==="
input bool   InpEnablePreMarketNY     = true;     // Enable Engine 0: 08:30-09:20 ET NY Futures Trend Pullback
input int    InpORMinutes             = 10;       // Opening Range duration from 09:30 ET (minutes; 10m = faster open catch)
input double InpMinORM15AtrRatio      = 0.30;     // Min OR height / M15 ATR(14)
input double InpMaxORM15AtrRatio      = 2.60;     // Max OR height / M15 ATR(14) (avoids wild whipsaw opens)
input double InpMinH1ADX              = 22.0;     // Min H1 ADX(14) for trend pullback engines
input double InpMaxSpreadIndexPts     = 4.0;      // Max spread in index points (e.g. 4.00 on NAS100)
input double InpMinSLIndexPts         = 25.0;     // Min SL floor in index points (avoids tight-stop noise & fee drag)
input double InpTargetRR              = 2.5;      // Hard Take Profit R:R target (runner target)
input bool   InpEnableKeyLevelGuard   = true;     // Require >= 1.0R room before Prior Day High/Low (PDH/PDL)
input bool   InpEnableSessionFilter   = true;     // Trade NY Session only (08:30-15:00 ET with 09:20-09:30 bell pause)
input bool   InpEnableFridayEarlyStop = true;     // Trim late-Friday pre-weekend chop (stop new entries early)
input int    InpFridayCutoffHourET    = 12;       // Friday entry cutoff hour (ET)
input int    InpFridayCutoffMinET     = 30;       // Friday entry cutoff minute (ET)

//--- 4. Active Trade Management (4-Stage Profit Ladder)
input group "=== 4. Active Trade Lifecycle Manager (4-Stage Ladder) ==="
input double InpBreakevenTriggerR     = 0.80;     // Stage 1: Move SL to BE+ & take Partial 1 at +R
input double InpBreakevenLockR        = 0.08;     // Stage 1: Lock +R above entry (covers spread/commission)
input bool   InpEnablePartialClose    = true;     // Enable 2-stage partial profit scaling
input double InpPartial1Pct           = 30.0;     // Stage 1: Partial close % at BE trigger (30%)
input double InpProfitLock1TriggerR   = 1.25;     // Stage 2: Move SL into positive profit at +R
input double InpProfitLock1SlR        = 0.40;     // Stage 2: Positive SL floor (+0.40R leaves 0.85R room)
input double InpPartial2TriggerR      = 1.50;     // Stage 3: Take Partial 2 & ratchet SL higher at +R
input double InpPartial2PctOfRem      = 50.0;     // Stage 3: Close % of REMAINING open volume (50% rem = 35% orig)
input double InpPartial2LockSlR       = 0.80;     // Stage 3: Lock SL at +0.80R (leaves 0.70R breathing room)
input double InpTrailStartR           = 1.75;     // Stage 4: Closed-bar Chandelier + EMA20 runner trail start (+R)
input double InpTrailAtrMult          = 2.20;     // Closed-bar Chandelier ATR multiplier
input bool   InpEnableEMA9RunnerTrail = true;     // Tighten runner behind M5 EMA(9) only deep in profit (+2.00R+)
input bool   InpEnableFailedOrbStop   = true;     // Exit failed breakouts after 20m back across VWAP/OR
input bool   InpExitOnM15Flip         = true;     // Exit early (< Stage 1 BE) if M15 trend reverses cleanly
input int    InpPostLossCooldownMin   = 30;       // Cooldown minutes after a losing NASDAQ close
input bool   InpEnableEODFlatten      = true;     // Mandatory flatten at 15:50 ET (no overnight gap risk)

//--- 5. USD High-Impact News & Flash-Shock Protection
input group "=== 5. USD News & Flash-Shock Protection ==="
input bool   InpEnableNewsGuard       = true;     // Use MT5 Native Economic Calendar (USD High-Impact)
input int    InpNewsBlockBeforeMin    = 30;       // Block new entries N min before USD High-Impact news
input int    InpNewsExitBeforeMin     = 15;       // Exit open NASDAQ trades N min before USD High-Impact news
input int    InpNewsBlockAfterMin     = 20;       // Stay flat N min after USD High-Impact news
input bool   InpEnableShockExit       = true;     // Emergency exit on adverse flash-volatility spike

//--- Cached USD news event
struct UsdNewsEvent
  {
   datetime event_time;
   string   title;
  };

CTrade       g_trade;
string       g_symbol              = "";
int          g_h1_ema50            = INVALID_HANDLE;
int          g_h1_ema200           = INVALID_HANDLE;
int          g_h1_adx              = INVALID_HANDLE;
int          g_h1_atr              = INVALID_HANDLE;
int          g_m15_ema20           = INVALID_HANDLE;
int          g_m15_ema50           = INVALID_HANDLE;
int          g_m15_atr             = INVALID_HANDLE;
int          g_m5_ema9             = INVALID_HANDLE;
int          g_m5_ema20            = INVALID_HANDLE;
int          g_m5_ema50            = INVALID_HANDLE;
int          g_m5_rsi              = INVALID_HANDLE;
int          g_m5_atr              = INVALID_HANDLE;

datetime     g_last_m5_bar         = 0;
datetime     g_shock_cooldown_end  = 0;
datetime     g_last_news_refresh   = 0;
UsdNewsEvent g_usd_news[];
string       g_news_banner         = "OK";
string       g_status              = "initializing";
string       g_peak_key            = "";
string       g_exec_mutex_key      = "";
string       g_instance_hb_key     = "";
string       g_instance_ts_key     = "";
bool         g_multi_chart_warn    = false;
int          g_session_day_key     = 0;
int          g_trades_today        = 0;

//+------------------------------------------------------------------+
//| Helper: Uppercase alphanumeric normalization                     |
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
//| Auto-discover NASDAQ-100 symbol on ANY MT5 broker                |
//+------------------------------------------------------------------+
string ResolveNasdaqSymbol()
  {
   if(InpBrokerSymbolOverride != "")
     {
      if(SymbolSelect(InpBrokerSymbolOverride, true))
         return InpBrokerSymbolOverride;
      PrintFormat("Jervis NASDAQ: configured override '%s' unavailable.", InpBrokerSymbolOverride);
      return "";
     }

   string aliases[13] =
     {
      "NAS100", "USTEC", "US100", "US100CASH", "NAS100CASH",
      "USTECH", "USTECH100", "NDX100", "NDX", "USA100",
      "NQ100", "TECH100", "NASDAQ"
     };

   // 1. Direct exact checks
   for(int a = 0; a < 13; a++)
     {
      if(SymbolSelect(aliases[a], true))
        {
         long mode = SymbolInfoInteger(aliases[a], SYMBOL_TRADE_MODE);
         if(mode != SYMBOL_TRADE_MODE_DISABLED && mode != SYMBOL_TRADE_MODE_CLOSEONLY)
            return aliases[a];
        }
     }

   // 2. Full broker catalog scan for suffixed names (.cash, z, m, .raw, .pro, +, etc.)
   int total = SymbolsTotal(false);
   string best_name = "";
   int best_score = 999999;

   for(int s = 0; s < total; s++)
     {
      string cand = SymbolName(s, false);
      if(cand == "") continue;
      long mode = SymbolInfoInteger(cand, SYMBOL_TRADE_MODE);
      if(mode == SYMBOL_TRADE_MODE_DISABLED || mode == SYMBOL_TRADE_MODE_CLOSEONLY)
         continue;
      string tok = CleanAlphaNum(cand);
      for(int a = 0; a < 13; a++)
        {
         string al = aliases[a];
         if(tok == al)
           {
            int score = a * 10;
            if(score < best_score) { best_score = score; best_name = cand; }
            break;
           }
         if(StringFind(tok, al) == 0)
           {
            int extra = StringLen(cand) - StringLen(al);
            if(extra >= 0 && extra <= 8)
              {
               int pen = (mode == SYMBOL_TRADE_MODE_FULL) ? 0 : 100;
               int score = 100 + pen + a * 20 + StringLen(cand);
               if(score < best_score) { best_score = score; best_name = cand; }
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
//| Exact US Eastern Time (America/New_York) with US DST rules       |
//+------------------------------------------------------------------+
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

bool IsUSEasternDST(const datetime gmt_ts)
  {
   MqlDateTime tm;
   TimeToStruct(gmt_ts, tm);
   MqlDateTime dst_start, dst_end;
   dst_start.year = tm.year; dst_start.mon = 3; dst_start.day = NthSundayOfMonth(tm.year, 3, 2);
   dst_start.hour = 7; dst_start.min = 0; dst_start.sec = 0;
   dst_end.year = tm.year; dst_end.mon = 11; dst_end.day = NthSundayOfMonth(tm.year, 11, 1);
   dst_end.hour = 6; dst_end.min = 0; dst_end.sec = 0;
   datetime s_ts = StructToTime(dst_start);
   datetime e_ts = StructToTime(dst_end);
   return (gmt_ts >= s_ts && gmt_ts < e_ts);
  }

datetime CurrentUTC()
  {
   if(MQLInfoInteger(MQL_TESTER))
      return TimeTradeServer() - InpTesterGmtOffsetHours * 3600;
   return TimeGMT();
  }

datetime GmtToNewYork(const datetime gmt_ts)
  {
   int offset_sec = IsUSEasternDST(gmt_ts) ? (-4 * 3600) : (-5 * 3600);
   return gmt_ts + offset_sec;
  }

int ServerToGmtOffsetSeconds()
  {
   if(MQLInfoInteger(MQL_TESTER))
      return InpTesterGmtOffsetHours * 3600;
   long diff = (long)(TimeTradeServer() - TimeGMT());
   // Round to nearest 15 minutes (900 seconds)
   long rounded = (long)MathRound((double)diff / 900.0) * 900;
   return (int)rounded;
  }

datetime ServerBarToNewYork(const datetime bar_server_time)
  {
   datetime gmt = bar_server_time - ServerToGmtOffsetSeconds();
   return GmtToNewYork(gmt);
  }

int NyDateKey(const datetime ny_ts)
  {
   MqlDateTime tm;
   TimeToStruct(ny_ts, tm);
   return tm.year * 10000 + tm.mon * 100 + tm.day;
  }

// Convert NY midnight (00:00 ET of current NY date) back to broker server time
datetime StartOfNyDayServerTime(const datetime ny_now)
  {
   MqlDateTime tm;
   TimeToStruct(ny_now, tm);
   tm.hour = 0; tm.min = 0; tm.sec = 0;
   datetime ny_midnight = StructToTime(tm);
   datetime now_utc = CurrentUTC();
   int ny_offset_sec = IsUSEasternDST(now_utc) ? (-4 * 3600) : (-5 * 3600);
   datetime gmt_at_ny_midnight = ny_midnight - ny_offset_sec;
   return gmt_at_ny_midnight + ServerToGmtOffsetSeconds();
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
         Print("Jervis NASDAQ WARNING: Another active JervisNasdaqEA chart is running! Keep on ONE chart only (mutex active).");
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
//| Refresh Native MT5 Economic Calendar (USD High-Impact Events)    |
//+------------------------------------------------------------------+
void RefreshUsdCalendar()
  {
   if(!InpEnableNewsGuard)
     {
      g_news_banner = "OFF";
      return;
     }
   if(MQLInfoInteger(MQL_TESTER))
     {
      g_news_banner = "TESTER (calendar skipped)";
      return;
     }

   datetime now_srv = TimeTradeServer();
   if(g_last_news_refresh > 0 && (now_srv - g_last_news_refresh) < 60)
      return;
   g_last_news_refresh = now_srv;

   ArrayResize(g_usd_news, 0);
   MqlCalendarValue values[];
   int count = CalendarValueHistory(values, now_srv - 86400, now_srv + 86400, NULL, "USD");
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
      ArrayResize(g_usd_news, stored + 1);
      g_usd_news[stored].event_time = values[i].time;
      g_usd_news[stored].title      = ev.name;
      stored++;
     }
   g_news_banner = StringFormat("Active (%d USD High-Impact +/-24h)", stored);
  }

// Returns: 0 = ALLOW, 1 = BLOCK NEW ENTRIES, 2 = EXIT OPEN TRADES
int CheckUsdNewsStatus(string &reason)
  {
   reason = "";
   if(!InpEnableNewsGuard || MQLInfoInteger(MQL_TESTER))
      return 0;
   datetime now_srv = TimeTradeServer();
   int worst = 0;
   for(int i = 0; i < ArraySize(g_usd_news); i++)
     {
      double mins_until = (double)(g_usd_news[i].event_time - now_srv) / 60.0;
      if(mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsExitBeforeMin)
        {
         reason = StringFormat("USD HIGH NEWS (%s in %.0fm)", g_usd_news[i].title, mins_until);
         return 2;
        }
      if(mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsBlockBeforeMin)
        {
         reason = StringFormat("USD News window (%s in %.0fm)", g_usd_news[i].title, mins_until);
         worst = 1;
        }
     }
   return worst;
  }

//+------------------------------------------------------------------+
//| Expert initialization                                            |
//+------------------------------------------------------------------+
int OnInit()
  {
   if(InpScanSeconds < 1 || InpRiskPercent <= 0.0 || InpRiskPercent > 2.0)
     {
      Print("Jervis NASDAQ: invalid timer or risk input.");
      return INIT_PARAMETERS_INCORRECT;
     }

   g_symbol = ResolveNasdaqSymbol();
   if(g_symbol == "")
     {
      Print("Jervis NASDAQ: could not discover a NASDAQ-100 symbol on this broker. Set InpBrokerSymbolOverride.");
      return INIT_FAILED;
     }

   g_h1_ema50  = iMA(g_symbol, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE);
   g_h1_ema200 = iMA(g_symbol, PERIOD_H1, 200, 0, MODE_EMA, PRICE_CLOSE);
   g_h1_adx    = iADX(g_symbol, PERIOD_H1, 14);
   g_h1_atr    = iATR(g_symbol, PERIOD_H1, 14);
   g_m15_ema20 = iMA(g_symbol, PERIOD_M15, 20, 0, MODE_EMA, PRICE_CLOSE);
   g_m15_ema50 = iMA(g_symbol, PERIOD_M15, 50, 0, MODE_EMA, PRICE_CLOSE);
   g_m15_atr   = iATR(g_symbol, PERIOD_M15, 14);
   g_m5_ema9   = iMA(g_symbol, PERIOD_M5, 9, 0, MODE_EMA, PRICE_CLOSE);
   g_m5_ema20  = iMA(g_symbol, PERIOD_M5, 20, 0, MODE_EMA, PRICE_CLOSE);
   g_m5_ema50  = iMA(g_symbol, PERIOD_M5, 50, 0, MODE_EMA, PRICE_CLOSE);
   g_m5_rsi    = iRSI(g_symbol, PERIOD_M5, 14, PRICE_CLOSE);
   g_m5_atr    = iATR(g_symbol, PERIOD_M5, 14);

   if(g_h1_ema50 == INVALID_HANDLE || g_h1_ema200 == INVALID_HANDLE ||
      g_h1_adx == INVALID_HANDLE || g_h1_atr == INVALID_HANDLE ||
      g_m15_ema20 == INVALID_HANDLE || g_m15_ema50 == INVALID_HANDLE || g_m15_atr == INVALID_HANDLE ||
      g_m5_ema9 == INVALID_HANDLE || g_m5_ema20 == INVALID_HANDLE || g_m5_ema50 == INVALID_HANDLE ||
      g_m5_rsi == INVALID_HANDLE || g_m5_atr == INVALID_HANDLE)
     {
      PrintFormat("Jervis NASDAQ: failed creating indicators for %s (err=%d).", g_symbol, GetLastError());
      return INIT_FAILED;
     }

   // Seed last_m5_bar on startup so attaching mid-bar never fires a stale entry
   g_last_m5_bar = iTime(g_symbol, PERIOD_M5, 1);

   g_trade.SetExpertMagicNumber(InpMagic);
   g_trade.SetDeviationInPoints(InpMaxSlippagePoints);
   g_trade.SetAsyncMode(false);

   long login_id     = AccountInfoInteger(ACCOUNT_LOGIN);
   g_peak_key        = StringFormat("JERVIS_NQ_PEAK_%I64d", login_id);
   g_exec_mutex_key  = StringFormat("JERVIS_NQ_MUTEX_%I64d_%I64u", login_id, InpMagic);
   g_instance_hb_key = StringFormat("JERVIS_NQ_OWNER_%I64d_%I64u", login_id, InpMagic);
   g_instance_ts_key = StringFormat("JERVIS_NQ_HBTS_%I64d_%I64u", login_id, InpMagic);

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(!GlobalVariableCheck(g_peak_key) && eq > 0.0)
      GlobalVariableSet(g_peak_key, eq);

   g_multi_chart_warn = false;
   UpdateMultiChartStatus();

   datetime ny_now = GmtToNewYork(CurrentUTC());
   g_session_day_key = NyDateKey(ny_now);
   g_trades_today = CountTodayNasdaqTrades(ny_now);
   RefreshUsdCalendar();
   EventSetTimer(InpScanSeconds);

   g_status = "ready (" + g_symbol + ")";
   PrintFormat("Jervis NASDAQ EA v2.20 initialized on %s | Symbol: %s | Magic: %I64u",
               AccountInfoString(ACCOUNT_SERVER), g_symbol, InpMagic);
   return INIT_SUCCEEDED;
  }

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
   if(g_h1_ema50  != INVALID_HANDLE) IndicatorRelease(g_h1_ema50);
   if(g_h1_ema200 != INVALID_HANDLE) IndicatorRelease(g_h1_ema200);
   if(g_h1_adx    != INVALID_HANDLE) IndicatorRelease(g_h1_adx);
   if(g_h1_atr    != INVALID_HANDLE) IndicatorRelease(g_h1_atr);
   if(g_m15_ema20 != INVALID_HANDLE) IndicatorRelease(g_m15_ema20);
   if(g_m15_ema50 != INVALID_HANDLE) IndicatorRelease(g_m15_ema50);
   if(g_m15_atr   != INVALID_HANDLE) IndicatorRelease(g_m15_atr);
   if(g_m5_ema9   != INVALID_HANDLE) IndicatorRelease(g_m5_ema9);
   if(g_m5_ema20  != INVALID_HANDLE) IndicatorRelease(g_m5_ema20);
   if(g_m5_ema50  != INVALID_HANDLE) IndicatorRelease(g_m5_ema50);
   if(g_m5_rsi    != INVALID_HANDLE) IndicatorRelease(g_m5_rsi);
   if(g_m5_atr    != INVALID_HANDLE) IndicatorRelease(g_m5_atr);
   Comment("");
  }

//+------------------------------------------------------------------+
//| Timer loop: manage open NASDAQ positions, then scan M5 bar       |
//+------------------------------------------------------------------+
void OnTimer()
  {
   string auth_reason = "";
   if(!AccountAndTerminalAllowed(auth_reason))
     {
      Comment("JERVIS NASDAQ-100 EA v2.20\nBLOCKED: " + auth_reason);
      return;
     }

   UpdateMultiChartStatus();
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq > GlobalVariableGet(g_peak_key))
      GlobalVariableSet(g_peak_key, eq);

   datetime ny_now = GmtToNewYork(CurrentUTC());
   int cur_day = NyDateKey(ny_now);
   if(cur_day != g_session_day_key)
     {
      g_session_day_key = cur_day;
      g_trades_today = 0;
     }

   RefreshUsdCalendar();
   ManageOpenNasdaqPositions(ny_now);
   ScanNasdaqEntry(ny_now);
   RenderDashboard(ny_now);
  }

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
      reason = "Server does not match InpServerFilter.";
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

//+------------------------------------------------------------------+
//| Compute Session-Anchored VWAP & 15m Opening Range from M5 bars   |
//+------------------------------------------------------------------+
bool ComputeNyVwapAndOR(const datetime ny_now, double &out_vwap, bool &has_or,
                        double &or_high, double &or_low)
  {
   out_vwap = 0.0;
   has_or   = false;
   or_high  = 0.0;
   or_low   = 0.0;

   MqlRates m5[];
   ArraySetAsSeries(m5, false); // Chronological order (oldest -> newest)
   int copied = CopyRates(g_symbol, PERIOD_M5, 1, 130, m5);
   if(copied < 10)
      return false;

   int target_day = NyDateKey(ny_now);
   int or_end_min = 9 * 60 + 30 + InpORMinutes;
   int req_or_bars = MathMax(1, InpORMinutes / 5);
   int or_count = 0;

   double cum_pv  = 0.0;
   double cum_vol = 0.0;

   for(int i = 0; i < copied; i++)
     {
      datetime bar_ny = ServerBarToNewYork(m5[i].time);
      if(NyDateKey(bar_ny) != target_day)
         continue;
      MqlDateTime btm;
      TimeToStruct(bar_ny, btm);
      int bmin = btm.hour * 60 + btm.min;
      if(bmin < 9 * 60 + 30)
         continue;

      double typical = (m5[i].high + m5[i].low + m5[i].close) / 3.0;
      double vol = (m5[i].tick_volume > 0) ? (double)m5[i].tick_volume : 1.0;
      cum_pv  += typical * vol;
      cum_vol += vol;

      if(bmin < or_end_min)
        {
         if(or_count == 0) { or_high = m5[i].high; or_low = m5[i].low; }
         else
           {
            or_high = MathMax(or_high, m5[i].high);
            or_low  = MathMin(or_low, m5[i].low);
           }
         or_count++;
        }
     }

   if(cum_vol <= 0.0)
      return false;
   out_vwap = cum_pv / cum_vol;
   has_or   = (or_count >= req_or_bars && or_high > or_low);
   return true;
  }

int GetM15Direction()
  {
   double e20[], e50[];
   MqlRates r[];
   ArraySetAsSeries(e20, true);
   ArraySetAsSeries(e50, true);
   ArraySetAsSeries(r, true);
   if(CopyBuffer(g_m15_ema20, 0, 1, 1, e20) != 1) return 0;
   if(CopyBuffer(g_m15_ema50, 0, 1, 1, e50) != 1) return 0;
   if(CopyRates(g_symbol, PERIOD_M15, 1, 1, r) != 1) return 0;
   if(e20[0] > e50[0] && r[0].close > e50[0]) return 1;
   if(e20[0] < e50[0] && r[0].close < e50[0]) return -1;
   return 0;
  }

//+------------------------------------------------------------------+
//| Broker-agnostic order send / close with filling mode fallback    |
//+------------------------------------------------------------------+
bool SendMarketOrderWithFallback(const bool is_buy, const double volume,
                                 const double sl, const double tp, const string comment,
                                 ulong &out_ticket)
  {
   out_ticket = 0;
   int digits = (int)SymbolInfoInteger(g_symbol, SYMBOL_DIGITS);
   double norm_sl = (sl > 0.0) ? NormalizeDouble(sl, digits) : 0.0;
   double norm_tp = (tp > 0.0) ? NormalizeDouble(tp, digits) : 0.0;

   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   g_trade.SetTypeFillingBySymbol(g_symbol);
   for(int attempt = 0; attempt < 4; attempt++)
     {
      if(attempt > 0)
         g_trade.SetTypeFilling(fills[attempt - 1]);
      bool ok = is_buy ? g_trade.Buy(volume, g_symbol, 0.0, norm_sl, norm_tp, comment)
                       : g_trade.Sell(volume, g_symbol, 0.0, norm_sl, norm_tp, comment);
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

bool ClosePositionWithFallback(const ulong ticket, const double volume)
  {
   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   g_trade.SetTypeFillingBySymbol(g_symbol);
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

double NormalizePartialVolume(const double open_vol, const double pct)
  {
   if(open_vol <= 0.0 || pct <= 0.0 || pct >= 100.0)
      return 0.0;
   double step = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MIN);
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

//+------------------------------------------------------------------+
//| Active Trade Lifecycle Manager for NASDAQ                        |
//+------------------------------------------------------------------+
void ManageOpenNasdaqPositions(const datetime ny_now)
  {
   MqlDateTime nytm;
   TimeToStruct(ny_now, nytm);
   bool eod_now = (InpEnableEODFlatten && (nytm.hour > 15 || (nytm.hour == 15 && nytm.min >= 50)));

   double vwap = 0.0, or_hi = 0.0, or_lo = 0.0;
   bool has_or = false;
   bool has_vwap = ComputeNyVwapAndOR(ny_now, vwap, has_or, or_hi, or_lo);

   double atr_buf[], ema9_buf[];
   ArraySetAsSeries(atr_buf, true);
   ArraySetAsSeries(ema9_buf, true);
   double m5_atr  = (CopyBuffer(g_m5_atr, 0, 1, 1, atr_buf) == 1) ? atr_buf[0] : 0.0;
   double m5_ema9 = (CopyBuffer(g_m5_ema9, 0, 1, 1, ema9_buf) == 1) ? ema9_buf[0] : 0.0;
   int m15_dir    = GetM15Direction();

   string news_reason = "";
   int news_state = CheckUsdNewsStatus(news_reason);

   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      if(PositionGetString(POSITION_SYMBOL) != g_symbol) continue;

      bool is_buy    = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
      double volume  = PositionGetDouble(POSITION_VOLUME);
      double entry   = PositionGetDouble(POSITION_PRICE_OPEN);
      double cur_sl  = PositionGetDouble(POSITION_SL);
      double cur_tp  = PositionGetDouble(POSITION_TP);
      datetime op_tm = (datetime)PositionGetInteger(POSITION_TIME);

      int digits     = (int)SymbolInfoInteger(g_symbol, SYMBOL_DIGITS);
      double point   = SymbolInfoDouble(g_symbol, SYMBOL_POINT);
      int stops_lvl  = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_STOPS_LEVEL);
      int freeze_lvl = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_FREEZE_LEVEL);

      MqlTick tick;
      if(!SymbolInfoTick(g_symbol, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
         continue;

      string r_key  = StringFormat("JERVIS_NQ_R_%I64u", ticket);
      string pt_key = StringFormat("JERVIS_NQ_PT_%I64u", ticket);
      string pk_key = StringFormat("JERVIS_NQ_PK_%I64u", ticket);

      double init_r = GlobalVariableCheck(r_key) ? GlobalVariableGet(r_key) : 0.0;
      if(init_r <= 0.0 && cur_sl > 0.0)
        {
         init_r = MathAbs(entry - cur_sl);
         GlobalVariableSet(r_key, init_r);
        }
      if(init_r <= 0.0 && m5_atr > 0.0)
        {
         init_r = 1.5 * m5_atr;
         GlobalVariableSet(r_key, init_r);
        }

      // 1. USD High-Impact Financial News Emergency Exit
      if(news_state == 2)
        {
         PrintFormat("Jervis NASDAQ NEWS EXIT #%I64u: %s", ticket, news_reason);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
           {
            GlobalVariableDel(r_key); GlobalVariableDel(pt_key); GlobalVariableDel(pk_key);
           }
         continue;
        }

      // 2. Unscheduled Flash-Volatility Shock Guard
      if(InpEnableShockExit && m5_atr > 0.0)
        {
         MqlRates live[];
         ArraySetAsSeries(live, true);
         if(CopyRates(g_symbol, PERIOD_M5, 0, 1, live) == 1)
           {
            double bar_rng = live[0].high - live[0].low;
            double spr     = tick.ask - tick.bid;
            bool adverse   = is_buy ? (live[0].close < live[0].open) : (live[0].close > live[0].open);
            if(adverse && (bar_rng >= 3.0 * m5_atr || spr >= 3.5 * InpMaxSpreadIndexPts))
              {
               g_shock_cooldown_end = TimeTradeServer() + 900;
               PrintFormat("Jervis NASDAQ FLASH-SHOCK EXIT #%I64u", ticket);
               if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
                 {
                  GlobalVariableDel(r_key); GlobalVariableDel(pt_key); GlobalVariableDel(pk_key);
                 }
               continue;
              }
           }
        }

      // 3. Mandatory 15:50 ET End-of-Day Flatten
      if(eod_now)
        {
         PrintFormat("Jervis NASDAQ EOD FLATTEN #%I64u (15:50 ET)", ticket);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
           {
            GlobalVariableDel(r_key); GlobalVariableDel(pt_key); GlobalVariableDel(pk_key);
           }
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

      // 4. Failed-Breakout Time Stop (open >= 20m, never reached +0.5R, back across VWAP/OR mid)
      double held_min = (double)(TimeTradeServer() - op_tm) / 60.0;
      if(InpEnableFailedOrbStop && held_min >= 20.0 && peak_r < 0.50 && r_mult < 0.0)
        {
         bool vwap_fail = has_vwap && (is_buy ? (mark < vwap) : (mark > vwap));
         double or_mid  = (or_hi + or_lo) / 2.0;
         bool or_fail   = has_or && (is_buy ? (mark < or_mid) : (mark > or_mid));
         if(vwap_fail || or_fail)
           {
            PrintFormat("Jervis NASDAQ FAILED-BREAKOUT EXIT #%I64u (%.0fm, %.2fR)", ticket, held_min, r_mult);
            if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
              {
               GlobalVariableDel(r_key); GlobalVariableDel(pt_key); GlobalVariableDel(pk_key);
              }
            continue;
           }
        }

      // 5. Confirmed M15 Trend Reversal Early Exit (only before Stage 1 BE; let runners trail!)
      if(InpExitOnM15Flip && r_mult < InpBreakevenTriggerR && peak_r < InpBreakevenTriggerR &&
         ((is_buy && m15_dir == -1) || (!is_buy && m15_dir == 1)))
        {
         PrintFormat("Jervis NASDAQ M15 REVERSAL EXIT #%I64u (%.2fR)", ticket, r_mult);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
           {
            GlobalVariableDel(r_key); GlobalVariableDel(pt_key); GlobalVariableDel(pk_key);
           }
         continue;
        }

      // Respect broker freeze level
      double freeze_dist = freeze_lvl * point;
      if(freeze_dist > 0.0 && cur_sl > 0.0 && MathAbs(mark - cur_sl) <= freeze_dist)
         continue;
      double min_stop_dist = MathMax(MathMax(stops_lvl, freeze_lvl), 2) * point;
      int pt_stage = GlobalVariableCheck(pt_key) ? (int)MathRound(GlobalVariableGet(pt_key)) : 0;
      bool partial_sent_this_cycle = false;

      // 6. STAGE 1 (+0.80R): Take 30% Partial 1 + Move SL to Breakeven+ (+0.08R)
      if(init_r > 0.0 && r_mult >= InpBreakevenTriggerR)
        {
         if(InpEnablePartialClose && pt_stage < 1 && InpAutoTrade)
           {
            double cvol1 = NormalizePartialVolume(volume, InpPartial1Pct);
            if(cvol1 > 0.0)
              {
               if(ClosePositionWithFallback(ticket, cvol1))
                 {
                  pt_stage = 1;
                  GlobalVariableSet(pt_key, 1.0);
                  partial_sent_this_cycle = true;
                  PrintFormat("Jervis NASDAQ STAGE-1 PARTIAL (%.0f%%) #%I64u closed %.2f lots at +%.2fR",
                              InpPartial1Pct, ticket, cvol1, r_mult);
                 }
              }
           }

         double be_sl = NormalizeDouble(
            is_buy ? (entry + init_r * InpBreakevenLockR) : (entry - init_r * InpBreakevenLockR), digits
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
               PrintFormat("Jervis NASDAQ STAGE-1 BE+ #%I64u SL -> %.*f (+%.2fR)", ticket, digits, be_sl, r_mult);
              }
           }
        }

      // 7. STAGE 2 (+1.25R): Ratchet SL into Positive Profit (+0.40R, preserving 0.85R room)
      if(init_r > 0.0 && r_mult >= InpProfitLock1TriggerR)
        {
         double lock1_sl = NormalizeDouble(
            is_buy ? (entry + init_r * InpProfitLock1SlR) : (entry - init_r * InpProfitLock1SlR), digits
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
               PrintFormat("Jervis NASDAQ STAGE-2 LOCK (+%.2fR SL) #%I64u SL -> %.*f (at +%.2fR)",
                           InpProfitLock1SlR, ticket, digits, lock1_sl, r_mult);
              }
           }
        }

      // 8. STAGE 3 (+1.50R): Take 50% of Remaining Volume + Ratchet SL to +0.80R
      if(init_r > 0.0 && r_mult >= InpPartial2TriggerR)
        {
         if(InpEnablePartialClose && pt_stage < 2 && !partial_sent_this_cycle && InpAutoTrade)
           {
            double cvol2 = NormalizePartialVolume(volume, InpPartial2PctOfRem);
            if(cvol2 > 0.0)
              {
               if(ClosePositionWithFallback(ticket, cvol2))
                 {
                  pt_stage = 2;
                  GlobalVariableSet(pt_key, 2.0);
                  PrintFormat("Jervis NASDAQ STAGE-3 PARTIAL (%.0f%% rem) #%I64u closed %.2f lots at +%.2fR",
                              InpPartial2PctOfRem, ticket, cvol2, r_mult);
                 }
              }
           }

         double lock2_sl = NormalizeDouble(
            is_buy ? (entry + init_r * InpPartial2LockSlR) : (entry - init_r * InpPartial2LockSlR), digits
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
               PrintFormat("Jervis NASDAQ STAGE-3 LOCK (+%.2fR SL) #%I64u SL -> %.*f (at +%.2fR)",
                           InpPartial2LockSlR, ticket, digits, lock2_sl, r_mult);
              }
           }
        }

      // 9. STAGE 4 (+1.75R+): Closed-Bar Chandelier + M5 EMA(20) Shield & EMA(9) Runner (+2.00R+)
      if(init_r > 0.0 && m5_atr > 0.0 && r_mult >= InpTrailStartR)
        {
         MqlRates recent8[];
         ArraySetAsSeries(recent8, true);
         if(CopyRates(g_symbol, PERIOD_M5, 1, 8, recent8) == 8)
           {
            // Anchor on CLOSED M5 bars only (never chases intrabar spike ticks!)
            double anchor = is_buy ? recent8[0].high : recent8[0].low;
            for(int k = 1; k < 8; k++)
              {
               if(is_buy) anchor = MathMax(anchor, recent8[k].high);
               else       anchor = MathMin(anchor, recent8[k].low);
              }
            double cand_sl = is_buy ? (anchor - m5_atr * InpTrailAtrMult)
                                    : (anchor + m5_atr * InpTrailAtrMult);

            // Shield runner behind M5 EMA(20) +/- 0.50 ATR so normal NY pullbacks don't wick SL out
            double e20_buf[1];
            if(CopyBuffer(g_m5_ema20, 0, 1, 1, e20_buf) == 1 && e20_buf[0] > 0.0)
              {
               double ema_shield = is_buy ? (e20_buf[0] - 0.50 * m5_atr)
                                          : (e20_buf[0] + 0.50 * m5_atr);
               if(is_buy) cand_sl = MathMin(cand_sl, ema_shield);
               else       cand_sl = MathMax(cand_sl, ema_shield);
              }

            // Only tighten onto fast EMA(9) deep in profit (+2.00R+)
            if(InpEnableEMA9RunnerTrail && r_mult >= 2.00 && m5_ema9 > 0.0)
              {
               double ema_sl = is_buy ? (m5_ema9 - 0.50 * m5_atr) : (m5_ema9 + 0.50 * m5_atr);
               if(is_buy && ema_sl > cand_sl) cand_sl = ema_sl;
               if(!is_buy && ema_sl < cand_sl) cand_sl = ema_sl;
              }

            double min_breath = MathMax(min_stop_dist, 1.50 * m5_atr);
            cand_sl = NormalizeDouble(cand_sl, digits);
            double min_step = MathMax(0.25 * m5_atr, point * 3.0);
            bool improves = is_buy ? (cur_sl <= 0.0 || cand_sl >= cur_sl + min_step)
                                   : (cur_sl <= 0.0 || cand_sl <= cur_sl - min_step);
            bool valid    = is_buy ? (cand_sl < tick.bid - min_breath)
                                   : (cand_sl > tick.ask + min_breath);
            if(improves && valid && InpAutoTrade)
              {
               if(g_trade.PositionModify(ticket, cand_sl, cur_tp))
                  PrintFormat("Jervis NASDAQ TRAIL #%I64u SL -> %.*f (+%.2fR)", ticket, digits, cand_sl, r_mult);
              }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Scan Completed M5 Bar:                                           |
//|   Engine 0 (08:30-09:20 ET): NY Pre-Market Futures Trend Pullback|
//|   Engine A (09:40-12:00 ET): 10m ORB + Session VWAP + Retest     |
//|   Engine B (09:45-15:00 ET): NY Cash VWAP + EMA(20) Pullback     |
//+------------------------------------------------------------------+
void ScanNasdaqEntry(const datetime ny_now)
  {
   MqlDateTime nytm;
   TimeToStruct(ny_now, nytm);
   int ny_mins = nytm.hour * 60 + nytm.min;
   bool in_premarket = false;

   if(InpEnableSessionFilter)
     {
      if(nytm.day_of_week == 0 || nytm.day_of_week == 6) { g_status = "weekend closed"; return; }
      int earliest_min = InpEnablePreMarketNY ? (8 * 60 + 30) : (9 * 60 + 30);
      if(ny_mins < earliest_min)
        {
         g_status = InpEnablePreMarketNY ? "waiting 08:30 ET NY futures open" : "waiting 09:30 ET NY cash open";
         return;
        }
      if(ny_mins >= 9 * 60 + 20 && ny_mins < 9 * 60 + 30)
        {
         g_status = "paused 09:20-09:30 ET (pre-bell whip guard)";
         return;
        }
      if(ny_mins >= 9 * 60 + 30 && ny_mins < 9 * 60 + 30 + InpORMinutes)
        {
         g_status = StringFormat("building %dm NY Opening Range", InpORMinutes);
         return;
        }
      if(InpEnableFridayEarlyStop && nytm.day_of_week == 5 &&
         ny_mins >= InpFridayCutoffHourET * 60 + InpFridayCutoffMinET)
        {
         g_status = StringFormat("Friday early cutoff (%02d:%02d ET)", InpFridayCutoffHourET, InpFridayCutoffMinET);
         return;
        }
      if(ny_mins >= 15 * 60) { g_status = "past 15:00 ET entry cutoff"; return; }
      in_premarket = (ny_mins < 9 * 60 + 20);
     }

   if(HasOwnOpenPosition())
     {
      g_status = "managing open NASDAQ position";
      return;
     }

   string news_reason = "";
   if(CheckUsdNewsStatus(news_reason) > 0)
     {
      g_status = "blocked: " + news_reason;
      return;
     }

   if(TimeTradeServer() < g_shock_cooldown_end)
     {
      g_status = "flash-shock cooldown";
      return;
     }
   if(HasRecentNasdaqLoss(InpPostLossCooldownMin))
     {
      g_status = "post-loss cooldown";
      return;
     }

   MqlRates m5[];
   ArraySetAsSeries(m5, true);
   if(CopyRates(g_symbol, PERIOD_M5, 0, 25, m5) < 20)
     {
      g_status = "loading M5 bars";
      return;
     }
   datetime closed_bar = m5[1].time;
   if(closed_bar == g_last_m5_bar)
      return;

   // Fresh-bar guard: never enter stale mid-bar signals after restart/reconnect
   if(InpMaxBarAgeSeconds > 0 && !MQLInfoInteger(MQL_TESTER))
     {
      long bar_age_sec = (long)(TimeTradeServer() - m5[0].time);
      if(bar_age_sec > InpMaxBarAgeSeconds)
        {
         g_last_m5_bar = closed_bar;
         g_status = StringFormat("stale M5 bar skipped (%ds old)", (int)bar_age_sec);
         return;
        }
     }

   MqlTick tick;
   if(!SymbolInfoTick(g_symbol, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
     {
      g_status = "waiting quote";
      return;
     }

   double h1_e50[], h1_e200[], h1_adx[], h1_pdi[], h1_mdi[], h1_atr[];
   double m15_atr[], m5_e20[], m5_e50[], m5_rsi[], m5_atr[];
   MqlRates h1[];
   ArraySetAsSeries(h1_e50, true); ArraySetAsSeries(h1_e200, true);
   ArraySetAsSeries(h1_adx, true); ArraySetAsSeries(h1_pdi, true); ArraySetAsSeries(h1_mdi, true);
   ArraySetAsSeries(h1_atr, true); ArraySetAsSeries(m15_atr, true);
   ArraySetAsSeries(m5_e20, true); ArraySetAsSeries(m5_e50, true);
   ArraySetAsSeries(m5_rsi, true); ArraySetAsSeries(m5_atr, true); ArraySetAsSeries(h1, true);

   if(CopyBuffer(g_h1_ema50, 0, 1, 5, h1_e50) < 5 ||
      CopyBuffer(g_h1_ema200, 0, 1, 2, h1_e200) < 2 ||
      CopyBuffer(g_h1_adx, 0, 1, 2, h1_adx) < 2 ||
      CopyBuffer(g_h1_adx, 1, 1, 2, h1_pdi) < 2 ||
      CopyBuffer(g_h1_adx, 2, 1, 2, h1_mdi) < 2 ||
      CopyBuffer(g_h1_atr, 0, 1, 2, h1_atr) < 2 ||
      CopyBuffer(g_m15_atr, 0, 1, 2, m15_atr) < 2 ||
      CopyBuffer(g_m5_ema20, 0, 1, 5, m5_e20) < 5 ||
      CopyBuffer(g_m5_ema50, 0, 1, 2, m5_e50) < 2 ||
      CopyBuffer(g_m5_rsi, 0, 1, 5, m5_rsi) < 5 ||
      CopyBuffer(g_m5_atr, 0, 1, 2, m5_atr) < 2 ||
      CopyRates(g_symbol, PERIOD_H1, 1, 2, h1) < 2)
     {
      g_status = "loading HTF history";
      return;
     }

   // All data & indicators for this closed M5 bar are ready — now mark bar consumed
   g_last_m5_bar = closed_bar;

   double atr = m5_atr[0];
   double m15_atr_val = m15_atr[0];
   if(atr <= 0.0 || m15_atr_val <= 0.0) { g_status = "ATR zero"; return; }

   double spread = tick.ask - tick.bid;
   if(spread > InpMaxSpreadIndexPts || (spread / atr) > 0.20)
     {
      g_status = StringFormat("spread filter (%.2f)", spread);
      return;
     }
   if((m5[1].high - m5[1].low) > 2.8 * atr)
     {
      g_status = "M5 spike bar skipped";
      return;
     }

   // Macro H1 bias with EMA(50) > EMA(200), slope, DI alignment, separation & overextension guard
   int h1_bias = 0;
   if(h1[0].close > h1_e50[0] && h1_e50[0] > h1_e200[0] && h1_e50[0] > h1_e50[3] && h1_pdi[0] > h1_mdi[0])
      h1_bias = 1;
   else if(h1[0].close < h1_e50[0] && h1_e50[0] < h1_e200[0] && h1_e50[0] < h1_e50[3] && h1_mdi[0] > h1_pdi[0])
      h1_bias = -1;

   bool h1_healthy = (h1_bias != 0);
   if(h1_healthy && h1_atr[0] > 0.0)
     {
      if(MathAbs(h1_e50[0] - h1_e200[0]) < 0.25 * h1_atr[0] ||
         MathAbs(h1[0].close - h1_e50[0]) > 4.0 * h1_atr[0])
         h1_healthy = false;
     }

   int m15_dir = GetM15Direction();
   bool m5_ema_aligned = (h1_bias == 1)
                         ? (m5_e20[0] > m5_e50[0] && m5_e20[0] > m5_e20[1])
                         : (h1_bias == -1 && m5_e20[0] < m5_e50[0] && m5_e20[0] < m5_e20[1]);

   int side = 0;
   string setup_name = "";
   double sl_dist = 0.0;
   double vwap = 0.0, or_hi = 0.0, or_lo = 0.0;
   bool has_or = false;

   // --- ENGINE 0: NY Pre-Market Futures Trend Pullback (08:30-09:20 ET)
   if(in_premarket)
     {
      if(h1_healthy && m15_dir == h1_bias && m5_ema_aligned && h1_adx[0] >= InpMinH1ADX)
        {
         double tol = 0.35 * atr;
         bool touched = false;
         double min_rsi = 100.0, max_rsi = 0.0;
         for(int b = 0; b < 4; b++)
           {
            if(h1_bias == 1 && m5[b + 1].low <= m5_e20[b] + tol) touched = true;
            if(h1_bias == -1 && m5[b + 1].high >= m5_e20[b] - tol) touched = true;
            if(m5_rsi[b] < min_rsi) min_rsi = m5_rsi[b];
            if(m5_rsi[b] > max_rsi) max_rsi = m5_rsi[b];
           }
         bool reclaimed = (h1_bias == 1)
                          ? (m5[1].close > m5_e20[0] && m5[1].close > m5_e50[0] && (m5[1].close - m5_e20[0]) <= 1.25 * atr)
                          : (m5[1].close < m5_e20[0] && m5[1].close < m5_e50[0] && (m5_e20[0] - m5[1].close) <= 1.25 * atr);
         bool rsi_ok = (h1_bias == 1)
                       ? (min_rsi <= 48.0 && m5_rsi[0] > m5_rsi[1] && m5_rsi[0] >= 42.0 && m5_rsi[0] <= 68.0)
                       : (max_rsi >= 52.0 && m5_rsi[0] < m5_rsi[1] && m5_rsi[0] >= 32.0 && m5_rsi[0] <= 58.0);
         string pat = DetectCandleConfirmation(m5[1], m5[2], h1_bias, atr);
         if(touched && reclaimed && rsi_ok && pat != "")
           {
            double entry_p = (h1_bias == 1) ? tick.ask : tick.bid;
            double swing = (h1_bias == 1) ? m5[1].low : m5[1].high;
            for(int b = 2; b <= 8; b++)
               swing = (h1_bias == 1) ? MathMin(swing, m5[b].low) : MathMax(swing, m5[b].high);
            double raw = MathAbs(entry_p - swing) + 0.35 * atr;
            double cand_sl = MathMax(MathMax(1.40 * atr, InpMinSLIndexPts), raw);
            if(raw <= 3.20 * atr && cand_sl <= 5.50 * atr)
              {
               side = h1_bias;
               setup_name = "PRE_" + pat;
               sl_dist = cand_sl;
              }
           }
        }
      if(side == 0)
        {
         g_status = StringFormat("NY pre-market scan (08:30-09:20 ET) | ADX=%.0f", h1_adx[0]);
         return;
        }
     }
   else
     {
      if(!ComputeNyVwapAndOR(ny_now, vwap, has_or, or_hi, or_lo))
        {
         g_status = "waiting NY session VWAP bars";
         return;
        }

      // --- ENGINE A: Cash Opening Range Breakout + VWAP Filter + Retest / Displacement (09:40-12:00 ET)
      bool in_orb_win = (!InpEnableSessionFilter || ny_mins <= 12 * 60);
      if(in_orb_win && has_or)
        {
         double or_h = or_hi - or_lo;
         double or_ratio = or_h / m15_atr_val;
         if(or_ratio >= InpMinORM15AtrRatio && or_ratio <= InpMaxORM15AtrRatio)
           {
            double buf = 0.05 * atr;
            double tol = 0.35 * atr;
            double or_mid = (or_hi + or_lo) / 2.0;

            for(int try_dir = 1; try_dir >= -1; try_dir -= 2)
              {
               // Never trade ORB directly against macro H1 trend unless M15 has already reversed with ORB
               if(h1_bias != 0 && h1_bias != try_dir && m15_dir != try_dir) continue;
               if(m15_dir != 0 && m15_dir != try_dir) continue;

               bool out_ok = (try_dir == 1)
                             ? (m5[1].close > or_hi + buf && m5[1].close > vwap && (m5[1].close - or_hi) <= 1.25 * atr)
                             : (m5[1].close < or_lo - buf && m5[1].close < vwap && (or_lo - m5[1].close) <= 1.25 * atr);
               if(!out_ok) continue;

               // Check post-breakout retest + quality candle confirmation
               string pat = DetectCandleConfirmation(m5[1], m5[2], try_dir, atr);
               if(pat != "")
                 {
                  bool prior_broke = false;
                  for(int b = 2; b <= 7; b++)
                    {
                     if(try_dir == 1 && m5[b].close > or_hi + buf) prior_broke = true;
                     if(try_dir == -1 && m5[b].close < or_lo - buf) prior_broke = true;
                    }
                  bool retested = (try_dir == 1)
                                  ? (m5[1].low <= or_hi + tol || m5[1].low <= vwap + tol || m5[2].low <= or_hi + tol)
                                  : (m5[1].high >= or_lo - tol || m5[1].high >= vwap - tol || m5[2].high >= or_lo - tol);
                  bool held_mid = (try_dir == 1) ? (m5[1].close > or_mid) : (m5[1].close < or_mid);
                  if(prior_broke && retested && held_mid)
                    {
                     side = try_dir;
                     setup_name = "ORB_" + pat;
                    }
                 }

               // Or fresh high-conviction displacement breakout bar (must meet ATR range floor)
               if(side == 0)
                 {
                  double rng  = m5[1].high - m5[1].low;
                  double body = MathAbs(m5[1].close - m5[1].open);
                  if(rng >= 0.50 * atr && (body / rng) >= 0.62)
                    {
                     double cloc = (m5[1].close - m5[1].low) / rng;
                     if(try_dir == 1 && m5[2].close <= or_hi + buf && m5[1].close > m5[1].open && cloc >= 0.78)
                       { side = 1; setup_name = "ORB_disp"; }
                     if(try_dir == -1 && m5[2].close >= or_lo - buf && m5[1].close < m5[1].open && cloc <= 0.22)
                       { side = -1; setup_name = "ORB_disp"; }
                    }
                 }

               if(side != 0)
                 {
                  double entry_p = (side == 1) ? tick.ask : tick.bid;
                  double struct_p = (side == 1) ? MathMin(or_mid, MathMin(m5[1].low, m5[2].low))
                                                : MathMax(or_mid, MathMax(m5[1].high, m5[2].high));
                  double raw = MathAbs(entry_p - struct_p) + 0.35 * atr;
                  double cand_sl = MathMax(MathMax(1.20 * atr, InpMinSLIndexPts), raw);
                  if(raw > 2.80 * atr || cand_sl > 5.50 * atr)
                    {
                     // Reject overextended stop instead of silently truncating inside OR/swing
                     side = 0;
                     setup_name = "";
                     continue;
                    }
                  sl_dist = cand_sl;
                  break;
                 }
              }
           }
        }

      // --- ENGINE B: NY Cash VWAP + EMA(20) Pullback Continuation (unlocked at 09:45-15:00 ET!)
      bool in_pb_win = (!InpEnableSessionFilter || ny_mins >= 9 * 60 + 45);
      if(side == 0 && in_pb_win && h1_healthy && m15_dir == h1_bias && m5_ema_aligned && h1_adx[0] >= InpMinH1ADX)
        {
         double tol = 0.40 * atr;
         bool touched = false;
         double min_rsi = 100.0, max_rsi = 0.0;
         for(int b = 0; b < 4; b++)
           {
            double zone = (h1_bias == 1) ? MathMax(vwap, m5_e20[b]) : MathMin(vwap, m5_e20[b]);
            if(h1_bias == 1 && m5[b + 1].low <= zone + tol) touched = true;
            if(h1_bias == -1 && m5[b + 1].high >= zone - tol) touched = true;
            if(m5_rsi[b] < min_rsi) min_rsi = m5_rsi[b];
            if(m5_rsi[b] > max_rsi) max_rsi = m5_rsi[b];
           }
         // Signal candle must close on trend side of BOTH VWAP and EMA(20)/EMA(50), and not chase > 1.25 ATR
         double value_anchor = (h1_bias == 1) ? MathMax(vwap, m5_e20[0]) : MathMin(vwap, m5_e20[0]);
         bool vwap_ok = (h1_bias == 1)
                        ? (m5[1].close > vwap && m5[1].close > m5_e20[0] && m5[1].close > m5_e50[0] && (m5[1].close - value_anchor) <= 1.25 * atr)
                        : (m5[1].close < vwap && m5[1].close < m5_e20[0] && m5[1].close < m5_e50[0] && (value_anchor - m5[1].close) <= 1.25 * atr);
         bool rsi_ok  = (h1_bias == 1)
                        ? (min_rsi <= 48.0 && m5_rsi[0] > m5_rsi[1] && m5_rsi[0] >= 42.0 && m5_rsi[0] <= 68.0)
                        : (max_rsi >= 52.0 && m5_rsi[0] < m5_rsi[1] && m5_rsi[0] >= 32.0 && m5_rsi[0] <= 58.0);
         string pat = DetectCandleConfirmation(m5[1], m5[2], h1_bias, atr);

         if(touched && vwap_ok && rsi_ok && pat != "")
           {
            double entry_p = (h1_bias == 1) ? tick.ask : tick.bid;
            double swing = (h1_bias == 1) ? m5[1].low : m5[1].high;
            for(int b = 2; b <= 8; b++)
               swing = (h1_bias == 1) ? MathMin(swing, m5[b].low) : MathMax(swing, m5[b].high);
            double raw = MathAbs(entry_p - swing) + 0.35 * atr;
            double cand_sl = MathMax(MathMax(1.40 * atr, InpMinSLIndexPts), raw);
            if(raw <= 3.20 * atr && cand_sl <= 5.50 * atr)
              {
               side = h1_bias;
               setup_name = "VWAP_" + pat;
               sl_dist = cand_sl;
              }
           }
        }

      if(side == 0)
        {
         g_status = StringFormat("scanning | VWAP=%.1f OR=%.1f-%.1f ADX=%.0f", vwap, or_lo, or_hi, h1_adx[0]);
         return;
        }
     }

   // Key-Level Room-to-Run Guard (PDH/PDL clearance >= 1.0R)
   double entry = (side == 1) ? tick.ask : tick.bid;
   if(InpEnableKeyLevelGuard)
     {
      MqlRates d1[];
      ArraySetAsSeries(d1, true);
      if(CopyRates(g_symbol, PERIOD_D1, 1, 1, d1) == 1)
        {
         double brk_buf = 0.15 * atr;
         if(side == 1 && entry < d1[0].high + brk_buf && (d1[0].high - entry) < sl_dist)
           {
            g_status = "blocked: too close to Prior Day High (PDH)";
            return;
           }
         if(side == -1 && entry > d1[0].low - brk_buf && (entry - d1[0].low) < sl_dist)
           {
            g_status = "blocked: too close to Prior Day Low (PDL)";
            return;
           }
        }
     }

   int digits       = (int)SymbolInfoInteger(g_symbol, SYMBOL_DIGITS);
   double point     = SymbolInfoDouble(g_symbol, SYMBOL_POINT);
   int stops_lvl    = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_STOPS_LEVEL);
   double min_stops = MathMax(stops_lvl * point, point * 5.0) + spread;
   if(sl_dist < min_stops) sl_dist = min_stops;

   double sl    = NormalizeDouble(side == 1 ? (entry - sl_dist) : (entry + sl_dist), digits);
   double tp    = NormalizeDouble(side == 1 ? (entry + sl_dist * InpTargetRR) : (entry - sl_dist * InpTargetRR), digits);

   // Atomic cross-chart execution mutex + per-bar dedup
   if(!AcquireExecutionMutex(g_exec_mutex_key, 500))
     {
      g_status = "mutex busy; skipped";
      return;
     }

   long login_id = AccountInfoInteger(ACCOUNT_LOGIN);
   string bar_key = StringFormat("JERVIS_NQ_BAR_%I64d", login_id);
   if(!MQLInfoInteger(MQL_TESTER) && GlobalVariableCheck(bar_key) &&
      (datetime)GlobalVariableGet(bar_key) == closed_bar)
     {
      g_status = "dedup: already traded this M5 bar";
      ReleaseExecutionMutex(g_exec_mutex_key);
      return;
     }

   if(HasOwnOpenPosition())
     {
      g_status = "managing open NASDAQ position";
      ReleaseExecutionMutex(g_exec_mutex_key);
      return;
     }

   // Risk gates (re-checked inside mutex with exact NY session counts)
   string risk_reason = "";
   if(!RiskGatesPass(ny_now, risk_reason))
     {
      g_status = "blocked: " + risk_reason;
      ReleaseExecutionMutex(g_exec_mutex_key);
      return;
     }

   double vol = CalculateRiskVolume(side, entry, sl);
   if(vol <= 0.0)
     {
      g_status = "blocked: broker min lot exceeds risk budget";
      ReleaseExecutionMutex(g_exec_mutex_key);
      return;
     }

   if(!InpAutoTrade)
     {
      g_status = StringFormat("[SIGNAL] %s %s vol=%.2f", side == 1 ? "BUY" : "SELL", setup_name, vol);
      PrintFormat("Jervis NASDAQ [DRY-RUN] %s %s vol=%.2f entry=%.*f SL=%.*f TP=%.*f",
                  side == 1 ? "BUY" : "SELL", setup_name, vol, digits, entry, digits, sl, digits, tp);
      ReleaseExecutionMutex(g_exec_mutex_key);
      return;
     }

   if(!MQLInfoInteger(MQL_TESTER))
     {
      GlobalVariableTemp(bar_key);
      GlobalVariableSet(bar_key, (double)closed_bar);
     }

   ulong ticket = 0;
   if(SendMarketOrderWithFallback(side == 1, vol, sl, tp, "Jervis NQ " + setup_name, ticket))
     {
      if(ticket > 0)
        {
         GlobalVariableSet(StringFormat("JERVIS_NQ_R_%I64u", ticket), MathAbs(entry - sl));
         GlobalVariableSet(StringFormat("JERVIS_NQ_PK_%I64u", ticket), 0.0);
        }
      g_trades_today++;
      g_status = StringFormat("OPENED %s %.2f lots (%s)", side == 1 ? "BUY" : "SELL", vol, setup_name);
      PrintFormat("Jervis NASDAQ OPENED %s %s #%I64u vol=%.2f entry=%.*f SL=%.*f TP=%.*f (%s)",
                  side == 1 ? "BUY" : "SELL", g_symbol, ticket, vol, digits, entry, digits, sl, digits, tp, setup_name);
     }
   else
     {
      if(!MQLInfoInteger(MQL_TESTER))
         GlobalVariableDel(bar_key);
      g_status = "order error: " + g_trade.ResultRetcodeDescription();
      PrintFormat("Jervis NASDAQ ORDER FAILED: %u (%s)", g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
     }
   ReleaseExecutionMutex(g_exec_mutex_key);
  }

string DetectCandleConfirmation(const MqlRates &cur, const MqlRates &prev, const int dir, const double atr)
  {
   double rng = cur.high - cur.low;
   if(rng <= 1e-12) return "";
   if(atr > 0.0 && rng < 0.50 * atr) return "";

   double body    = MathAbs(cur.close - cur.open);
   double cloc    = (cur.close - cur.low) / rng;
   double prev_lo = MathMin(prev.open, prev.close);
   double prev_hi = MathMax(prev.open, prev.close);
   double cur_lo  = MathMin(cur.open, cur.close);
   double cur_hi  = MathMax(cur.open, cur.close);

   if(dir == 1)
     {
      bool bull = (cur.close > cur.open);
      if(bull && prev.close <= prev.open && cur_lo <= prev_lo && cur_hi >= prev_hi &&
         cloc >= 0.60 && (atr <= 0.0 || body >= 0.30 * atr))
         return "engulf";
      double lower_wick = cur_lo - cur.low;
      if(lower_wick >= 1.4 * MathMax(body, rng * 0.05) && cloc >= 0.65 && (atr <= 0.0 || lower_wick >= 0.35 * atr))
         return "pin";
      if(bull && cur.close > prev.high && (body / rng) >= 0.50 && cloc >= 0.70 && (atr <= 0.0 || body >= 0.30 * atr))
         return "disp";
      return "";
     }
   bool bear = (cur.close < cur.open);
   if(bear && prev.close >= prev.open && cur_lo <= prev_lo && cur_hi >= prev_hi &&
      cloc <= 0.40 && (atr <= 0.0 || body >= 0.30 * atr))
      return "engulf";
   double upper_wick = cur.high - cur_hi;
   if(upper_wick >= 1.4 * MathMax(body, rng * 0.05) && cloc <= 0.35 && (atr <= 0.0 || upper_wick >= 0.35 * atr))
      return "pin";
   if(bear && cur.close < prev.low && (body / rng) >= 0.50 && cloc <= 0.30 && (atr <= 0.0 || body >= 0.30 * atr))
      return "disp";
   return "";
  }

bool HasOwnOpenPosition()
  {
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic && PositionGetString(POSITION_SYMBOL) == g_symbol)
         return true;
     }
   return false;
  }

int CountTodayNasdaqTrades(const datetime ny_now)
  {
   datetime since = StartOfNyDayServerTime(ny_now);
   if(!HistorySelect(since, TimeTradeServer() + 60)) return 0;
   int count = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) == InpMagic &&
         HistoryDealGetInteger(tk, DEAL_ENTRY) == DEAL_ENTRY_IN)
         count++;
     }
   return count;
  }

int CountTodayNasdaqLosses(const datetime ny_now)
  {
   datetime since = StartOfNyDayServerTime(ny_now);
   if(!HistorySelect(since, TimeTradeServer() + 60)) return 0;
   double scratch_floor = MathMax(5.0, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   int losses = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double net = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
      if(net < -scratch_floor)
         losses++;
     }
   return losses;
  }

bool RiskGatesPass(const datetime ny_now, string &reason)
  {
   g_trades_today = MathMax(g_trades_today, CountTodayNasdaqTrades(ny_now));
   if(g_trades_today >= InpMaxTradesPerDay)
     { reason = StringFormat("daily trade cap (%d/%d)", g_trades_today, InpMaxTradesPerDay); return false; }
   if(InpMaxLossesPerDay > 0 && CountTodayNasdaqLosses(ny_now) >= InpMaxLossesPerDay)
     { reason = StringFormat("daily loss count lockout (%d losses)", InpMaxLossesPerDay); return false; }
   double bal = AccountInfoDouble(ACCOUNT_BALANCE);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(bal <= 0.0 || eq <= 0.0) { reason = "invalid balance"; return false; }
   if(ClosedTradingPnl(StartOfNyDayServerTime(ny_now)) <= -bal * (InpMaxDailyLossPercent / 100.0))
     { reason = "daily loss limit"; return false; }
   if(ClosedTradingPnl(StartOfWeek()) <= -bal * (InpMaxWeeklyLossPercent / 100.0))
     { reason = "weekly loss limit"; return false; }
   double peak = GlobalVariableGet(g_peak_key);
   if(peak > 0.0 && eq <= peak * (1.0 - InpMaxDrawdownPercent / 100.0))
     { reason = "peak equity drawdown limit"; return false; }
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
   return today - ((tm.day_of_week + 6) % 7) * 86400;
  }

double ClosedTradingPnl(const datetime since)
  {
   if(!HistorySelect(since, TimeTradeServer() + 60)) return 0.0;
   double total = 0.0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      long type = HistoryDealGetInteger(tk, DEAL_TYPE);
      if(type == DEAL_TYPE_BUY || type == DEAL_TYPE_SELL)
         total += HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                  + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
     }
   return total;
  }

bool HasRecentNasdaqLoss(const int cooldown_minutes)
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
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != g_symbol) continue;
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

double CalculateRiskVolume(const int dir, const double entry, const double sl)
  {
   double loss_per_lot = 0.0;
   ENUM_ORDER_TYPE otype = (dir == 1) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(OrderCalcProfit(otype, g_symbol, 1.0, entry, sl, loss_per_lot))
      loss_per_lot = MathAbs(loss_per_lot);

   if(loss_per_lot <= 0.0)
     {
      double tsz = SymbolInfoDouble(g_symbol, SYMBOL_TRADE_TICK_SIZE);
      double tv  = SymbolInfoDouble(g_symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
      if(tv <= 0.0) tv = SymbolInfoDouble(g_symbol, SYMBOL_TRADE_TICK_VALUE);
      if(tsz <= 0.0 || tv <= 0.0) return 0.0;
      loss_per_lot = (MathAbs(entry - sl) / tsz) * tv;
     }
   if(loss_per_lot <= 0.0) return 0.0;

   double equity    = AccountInfoDouble(ACCOUNT_EQUITY);
   double risk_cash = equity * (InpRiskPercent / 100.0);
   double raw_vol   = risk_cash / loss_per_lot;

   // Margin safety cap: never consume > 25% of equity in margin on one trade
   double margin_1lot = 0.0;
   if(OrderCalcMargin(otype, g_symbol, 1.0, entry, margin_1lot) && margin_1lot > 0.0)
     {
      double max_margin_vol = (equity * 0.25) / margin_1lot;
      if(raw_vol > max_margin_vol)
         raw_vol = max_margin_vol;
     }

   double step      = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_STEP);
   double vmin      = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MIN);
   double vmax      = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MAX);
   if(step <= 0.0 || vmin <= 0.0 || vmax <= 0.0) return 0.0;

   double vol = MathFloor((raw_vol + 1e-12) / step) * step;
   if(vol < vmin) return 0.0;
   if(vol > vmax) vol = MathFloor(vmax / step) * step;

   int dec = 0;
   double sc = step;
   while(dec < 8 && MathAbs(sc - MathRound(sc)) > 1e-8) { sc *= 10.0; dec++; }
   return NormalizeDouble(vol, dec);
  }

void RenderDashboard(const datetime ny_now)
  {
   string mode_str = ((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO) ? "DEMO" : "LIVE";
   string out = StringFormat("JERVIS NASDAQ-100 EA v2.20 | %s | %s | %s\n",
                             AccountInfoString(ACCOUNT_SERVER), mode_str,
                             InpAutoTrade ? "AUTO-TRADE ON" : "SCAN ONLY");
   if(g_multi_chart_warn)
      out += "WARNING: Duplicate NASDAQ EA chart detected! Keep on ONE chart only (mutex active).\n";
   out += StringFormat("Symbol: %s | NY Time: %s ET | Trades Today: %d/%d | Risk: %.2f%%\n",
                       g_symbol, TimeToString(ny_now, TIME_MINUTES),
                       g_trades_today, InpMaxTradesPerDay, InpRiskPercent);
   out += StringFormat("Engines: PreMkt %s | %dm ORB (09:40-12:00) | VWAP PB (09:45-15:00)\n",
                       InpEnablePreMarketNY ? "ON (08:30-09:20)" : "OFF", InpORMinutes);
   out += StringFormat("USD News Guard: %s | EOD Flatten: 15:50 ET\n", g_news_banner);
   out += "------------------------------------------------------------------\n";
   out += "Status: " + g_status + "\n";
   Comment(out);
  }
//+------------------------------------------------------------------+
