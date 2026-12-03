//+------------------------------------------------------------------+
//| Jarvis Scalper EA — Multi-Market Forex & Gold Scalper (v2.00)    |
//| Attach to ANY ONE chart on ANY MT5 broker (auto-discovers pairs).|
//| Strategy (Institutional Structure + Momentum Continuation):      |
//|   1. H1 Macro Bias (Close vs H1 EMA50) + M15 Fast Trend          |
//|      (Close/EMA20/EMA50 + slope + ADX >= 22 + DI dominance)      |
//|   2. M5 Live Momentum & Anti-V-Reversal Guard (EMA9/21 slope +   |
//|      Session VWAP + no counter-impulse M5 bar + ATR health)      |
//|   3. M1 Micro-Structure Guard (vetoes rising-lows on SELL /      |
//|      falling-highs on BUY so it NEVER sells into a V-bottom!)    |
//|   4. Dual High-Conviction M1 Engines (NO weak doji pins!):       |
//|      - Engine A: Liquidity Sweep + Full-Body Engulfing Reclaim   |
//|      - Engine B: Value-Zone Pullback + 3-Bar BOS Displacement    |
//|   5. Live Dashboard Switch Bridge (FILE_COMMON\jervis_control)   |
//| Lifecycle: +1.0R 50% Partial + BE(+0.10R) -> +1.45R Closed-Bar   |
//|   Structure/EMA21-Shielded Runner Trail + News & Shock Guards    |
//+------------------------------------------------------------------+
#property copyright "Jervis Trading Systems"
#property version   "2.00"
#property strict
#property description "Jarvis Scalper v2.00: H1/M15/M5 anti-reversal stack + M1 BOS Displacement & Sweep-Engulf engines with live dashboard controls and EMA-shielded runner trailing."

#include <Trade\Trade.mqh>

//--- 1. Broker & Account Settings
input group "=== 1. Broker & Account (Works With Any MT5 Broker) ==="
input string InpSymbols               = "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,EURGBP,EURJPY,GBPJPY,XAUUSD"; // Canonical FX & Gold symbols
input bool   InpAutoTrade             = true;    // Enable automated entries & trade management
input bool   InpAllowLiveTrading      = false;   // Allow LIVE accounts (false = Demo-only safety lock)
input string InpServerFilter          = "";      // Optional broker server substring (blank = ANY broker)
input int    InpScanSeconds           = 1;       // Fast M1 management & scan interval (seconds)
input ulong  InpMagic                 = 26092904;// Unique Magic Number for Jarvis Scalper
input int    InpMaxSlippagePoints     = 20;      // Maximum order deviation in points
input int    InpMaxBarAgeSeconds      = 15;      // Max seconds into new M1 bar allowed for fresh entry (0 = off)
input bool   InpEnableControlBridge   = true;    // Read live pair/engine ON/OFF switches from dashboard (FILE_COMMON)
input int    InpTesterGmtOffsetHours  = 0;       // Strategy Tester only: broker server GMT offset (hours)

//--- 2. Risk & Anti-Overtrading Guardrails
input group "=== 2. Risk & Anti-Overtrading Limits ==="
input double InpRiskPercent           = 0.35;    // Risk per scalp (% of equity, e.g. 0.35 = 0.35%)
input int    InpMaxOpenPositions      = 2;       // Maximum simultaneous open scalps
input int    InpMaxPerCurrency        = 1;       // Max open scalps sharing one currency (1 = true diversification)
input int    InpMaxScalpsPerDay       = 10;      // Max total scalps per day (prevents M1 overtrading)
input int    InpMaxLossesPerDay       = 3;       // Daily global losing-scalp circuit breaker (0 = off)
input int    InpMaxLossesPerSymPerDay = 1;       // Max losing scalps per symbol per day (0 = unlimited)
input double InpMaxDailyLossPercent   = 1.5;     // Daily realized loss stop (% of balance)
input double InpMaxWeeklyLossPercent  = 3.5;     // Weekly realized loss stop (% of balance)
input double InpMaxDrawdownPercent    = 7.0;     // Peak equity drawdown stop (%)

//--- 3. Scalping Strategy Parameters (H1/M15/M5 -> M1 BOS)
input group "=== 3. Scalping Strategy Settings (v2.00 BOS + Sweep) ==="
input bool   InpEnableSweepEngine     = true;    // Enable Engine A: M1 Liquidity Sweep + Full-Body Engulf
input bool   InpEnablePullbackEngine  = true;    // Enable Engine B: M1 Pullback + 3-Bar BOS Displacement
input double InpMinM15ADX             = 22.0;    // Minimum M15 ADX(14) trend strength
input double InpMinM5AtrRatio         = 0.60;    // Min M5 ATR / SMA(M5 ATR,20) volatility health
input double InpMaxForexSpreadPips    = 1.5;     // Max spread for FX majors (pips)
input double InpMaxJpyCrossSpreadPips = 2.5;     // Max spread for volatile JPY crosses (pips)
input double InpMaxGoldSpread         = 0.45;    // Max spread for Gold XAUUSD (price units)
input double InpMinForexSLPips        = 5.0;     // Min SL floor for FX majors (pips - avoids M1 noise & fee drag)
input double InpMinJpyCrossSLPips     = 7.5;     // Min SL floor for JPY crosses (pips)
input double InpMinGoldSLPrice        = 1.80;    // Min SL floor for Gold XAUUSD (price units)
input double InpForexTargetRR         = 1.8;     // Hard Take Profit R:R for Forex scalps
input double InpGoldTargetRR          = 2.0;     // Hard Take Profit R:R for Gold scalps
input bool   InpEnableKeyLevelGuard   = true;    // Require >= 1.0R room before Prior Day High/Low
input bool   InpEnableSessionFilter   = true;    // Trade London/NY high-liquidity hours only
input bool   InpUseAutoDSTSession     = true;    // Auto-DST: London Open (07:00 UK) -> 13:00 NY (17:00/18:00 UTC)
input int    InpSessionStartUTC       = 6;       // Manual UTC start hour (if InpUseAutoDSTSession=false)
input int    InpSessionEndUTC         = 18;      // Manual UTC end hour (if InpUseAutoDSTSession=false)
input int    InpFridayCutoffUTC       = 17;      // Stop opening new scalps after Friday hour (UTC)

//--- 4. Active Scalp Trade Management (Structure-Shielded Runner)
input group "=== 4. Trade Management (Partial + Wide Runner Trail) ==="
input double InpBreakevenTriggerR     = 1.00;    // Take 50% partial & move SL to Breakeven+ at +1.0R
input double InpBreakevenLockR        = 0.10;    // Lock +0.10R above entry on Breakeven (covers commission)
input bool   InpEnablePartialClose    = true;    // Take 50% partial profit at Breakeven trigger
input double InpTrailStartR           = 1.45;    // Start closed-bar runner trail only after +1.45R
input double InpForexTrailAtrMult     = 2.20;    // Closed-bar Chandelier ATR multiplier (FX Majors)
input double InpVolatileTrailAtrMult  = 2.60;    // Closed-bar Chandelier ATR multiplier (Gold / JPY crosses)
input bool   InpExitOnM5Flip          = true;    // Close early (< +0.75R) if M5 EMA(9/21) flips cleanly
input int    InpPostLossCooldownMin   = 20;      // Cooldown minutes per symbol after a losing scalp
input bool   InpEnableFridayFlatten   = true;    // Close open scalps Friday 20:30 UTC
input int    InpMaxHoldMinutes        = 45;      // Scalp time-stop: exit if < +0.40R after N minutes

//--- 5. Financial News & Flash-Shock Protection
input group "=== 5. News & Flash-Shock Protection ==="
input bool   InpEnableNewsGuard       = true;    // Use MT5 Native Economic Calendar
input int    InpNewsBlockBeforeMin    = 25;      // Block new scalps N min before High-Impact news
input int    InpNewsExitBeforeMin     = 15;      // Exit open scalps N min before High-Impact news
input int    InpNewsBlockAfterMin     = 15;      // Stay flat N min after High-Impact news
input bool   InpEnableShockExit       = true;    // Emergency exit on adverse flash-volatility spike

//--- Per-symbol market slot
struct ScalpSlot
  {
   string   canonical;
   string   broker_symbol;
   bool     is_gold;
   bool     is_jpy_cross;
   bool     ready;
   bool     ctrl_enabled;
   int      h1_ema50;
   int      m15_ema20;
   int      m15_ema50;
   int      m15_adx;
   int      m15_atr;
   int      m5_ema9;
   int      m5_ema21;
   int      m5_atr;
   int      m1_ema9;
   int      m1_ema21;
   int      m1_rsi;
   int      m1_atr;
   datetime last_m1_bar;
   datetime shock_cooldown_until;
   string   status;
  };

//--- Ranked M1 scalp candidate
struct ScalpCandidate
  {
   int      slot_idx;
   int      dir;
   datetime closed_bar;
   string   pattern;
   double   entry;
   double   sl;
   double   tp;
   double   sl_dist;
   double   m15_adx;
   double   score;
  };

//--- Cached high-impact economic calendar event
struct ScalpNewsEvent
  {
   datetime event_time;
   string   currency;
   string   title;
  };

CTrade          g_trade;
ScalpSlot       g_markets[];
ScalpNewsEvent  g_news[];
datetime        g_last_news_refresh = 0;
datetime        g_last_ctrl_refresh = 0;
bool            g_ctrl_master_on    = true;
bool            g_ctrl_sweep_on     = true;
bool            g_ctrl_pullback_on  = true;
bool            g_ctrl_file_active  = false;
string          g_peak_equity_key   = "";
string          g_exec_mutex_key    = "";
string          g_instance_hb_key   = "";
string          g_instance_ts_key   = "";
bool            g_multi_chart_warn  = false;
string          g_news_banner       = "OK";

//+------------------------------------------------------------------+
//| Normalize string to uppercase alphanumeric tokens                |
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

   for(int a = 0; a < ArraySize(aliases); a++)
     {
      if(SymbolSelect(aliases[a], true))
        {
         long mode = SymbolInfoInteger(aliases[a], SYMBOL_TRADE_MODE);
         if(mode != SYMBOL_TRADE_MODE_DISABLED && mode != SYMBOL_TRADE_MODE_CLOSEONLY)
            return aliases[a];
        }
     }

   int total = SymbolsTotal(false);
   string best_name = "";
   int best_score = 999999;

   for(int s = 0; s < total; s++)
     {
      string candidate = SymbolName(s, false);
      if(candidate == "") continue;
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
            if(score < best_score) { best_score = score; best_name = candidate; }
            break;
           }
         if(StringFind(token, al) == 0)
           {
            int suffix_len = StringLen(candidate) - StringLen(al);
            if(suffix_len >= 0 && suffix_len <= 6)
              {
               int full_pen = (mode == SYMBOL_TRADE_MODE_FULL) ? 0 : 100;
               int score = 100 + full_pen + a * 20 + StringLen(candidate);
               if(score < best_score) { best_score = score; best_name = candidate; }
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
//| Live Dashboard Control Bridge (FILE_COMMON\jervis_control.cfg)   |
//+------------------------------------------------------------------+
void RefreshDashboardControl()
  {
   if(!InpEnableControlBridge || MQLInfoInteger(MQL_TESTER))
      return;

   datetime now_loc = TimeLocal();
   if(g_last_ctrl_refresh > 0 && (now_loc - g_last_ctrl_refresh) < 2)
      return;
   g_last_ctrl_refresh = now_loc;

   int fh = FileOpen("jervis_control.cfg", FILE_READ | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(fh == INVALID_HANDLE)
     {
      g_ctrl_file_active = false;
      return;
     }

   g_ctrl_file_active = true;
   while(!FileIsEnding(fh))
     {
      string line = FileReadString(fh);
      StringTrimLeft(line);
      StringTrimRight(line);
      if(line == "" || StringGetCharacter(line, 0) == '#')
         continue;
      int eq = StringFind(line, "=");
      if(eq <= 0)
         continue;
      string key = StringSubstr(line, 0, eq);
      string val = StringSubstr(line, eq + 1);
      StringTrimRight(key);
      StringTrimLeft(val);
      bool is_on = (val == "1" || val == "true" || val == "TRUE");

      if(key == "scalper_enabled")
         g_ctrl_master_on = is_on;
      else if(key == "scalper_engine_sweep")
         g_ctrl_sweep_on = is_on;
      else if(key == "scalper_engine_pullback")
         g_ctrl_pullback_on = is_on;
      else if(StringFind(key, "scalper_pair_") == 0)
        {
         string canon = CleanAlphaNum(StringSubstr(key, 13));
         for(int i = 0; i < ArraySize(g_markets); i++)
           {
            if(g_markets[i].canonical == canon)
              {
               g_markets[i].ctrl_enabled = is_on;
               break;
              }
           }
        }
     }
   FileClose(fh);
  }

//+------------------------------------------------------------------+
//| Map canonical symbol to affected currencies (Gold -> USD)        |
//+------------------------------------------------------------------+
void GetSymbolCurrencies(const string canonical, string &ccy1, string &ccy2)
  {
   string tok = CleanAlphaNum(canonical);
   if(StringFind(tok, "XAU") >= 0 || StringFind(tok, "GOLD") >= 0)
     { ccy1 = "USD"; ccy2 = ""; return; }
   if(StringLen(tok) >= 6)
     { ccy1 = StringSubstr(tok, 0, 3); ccy2 = StringSubstr(tok, 3, 3); return; }
   ccy1 = ""; ccy2 = "";
  }

//+------------------------------------------------------------------+
//| Native MT5 Economic Calendar (High-Impact events +/-24h)         |
//+------------------------------------------------------------------+
void RefreshEconomicCalendar()
  {
   if(!InpEnableNewsGuard) { g_news_banner = "OFF"; return; }
   if(MQLInfoInteger(MQL_TESTER)) { g_news_banner = "TESTER (skipped)"; return; }

   datetime now_srv = TimeTradeServer();
   if(g_last_news_refresh > 0 && (now_srv - g_last_news_refresh) < 60)
      return;
   g_last_news_refresh = now_srv;

   ArrayResize(g_news, 0);
   MqlCalendarValue values[];
   int count = CalendarValueHistory(values, now_srv - 86400, now_srv + 86400);
   if(count <= 0)
     { g_news_banner = "Calendar empty/unavailable"; return; }

   int stored = 0;
   for(int i = 0; i < count; i++)
     {
      MqlCalendarEvent ev;
      if(!CalendarEventById(values[i].event_id, ev)) continue;
      if(ev.importance != CALENDAR_IMPORTANCE_HIGH) continue;
      MqlCalendarCountry country;
      if(!CalendarCountryById(ev.country_id, country)) continue;
      ArrayResize(g_news, stored + 1);
      g_news[stored].event_time = values[i].time;
      g_news[stored].currency   = country.currency;
      g_news[stored].title      = ev.name;
      stored++;
     }
   g_news_banner = StringFormat("Active (%d high-impact +/-24h)", stored);
  }

int CheckNewsStatus(const string canonical, string &reason)
  {
   reason = "";
   if(!InpEnableNewsGuard || MQLInfoInteger(MQL_TESTER)) return 0;
   string ccy1 = "", ccy2 = "";
   GetSymbolCurrencies(canonical, ccy1, ccy2);
   if(ccy1 == "" && ccy2 == "") return 0;

   datetime now_srv = TimeTradeServer();
   int worst = 0;
   for(int i = 0; i < ArraySize(g_news); i++)
     {
      if(g_news[i].currency != ccy1 && g_news[i].currency != ccy2) continue;
      double mins_until = (double)(g_news[i].event_time - now_srv) / 60.0;
      if(mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsExitBeforeMin)
        { reason = StringFormat("HIGH NEWS %s (%s in %.0fm)", g_news[i].currency, g_news[i].title, mins_until); return 2; }
      if(mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsBlockBeforeMin)
        { reason = StringFormat("News window %s (%s in %.0fm)", g_news[i].currency, g_news[i].title, mins_until); worst = 1; }
     }
   return worst;
  }

//+------------------------------------------------------------------+
//| Cross-chart atomic mutex & lossless 12-digit duplicate detector  |
//+------------------------------------------------------------------+
bool AcquireExecutionMutex(const string mutex_name, const uint timeout_ms = 500)
  {
   if(MQLInfoInteger(MQL_TESTER)) return true;
   uint start_ms = GetTickCount();
   if(!GlobalVariableCheck(mutex_name))
     { GlobalVariableTemp(mutex_name); GlobalVariableSet(mutex_name, 0.0); }
   while((uint)(GetTickCount() - start_ms) < timeout_ms)
     {
      if(GlobalVariableSetOnCondition(mutex_name, 1.0, 0.0)) return true;
      Sleep(10);
     }
   return false;
  }

void ReleaseExecutionMutex(const string mutex_name)
  {
   if(MQLInfoInteger(MQL_TESTER)) return;
   GlobalVariableSetOnCondition(mutex_name, 0.0, 1.0);
  }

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
      if(MathAbs(ChartTag(cid) - tag) < 0.5) return true;
   return false;
  }

void UpdateMultiChartStatus()
  {
   if(MQLInfoInteger(MQL_TESTER) || g_instance_hb_key == "" || g_instance_ts_key == "") return;
   double my_tag = ChartTag(ChartID());
   double now_ts = (double)TimeLocal();
   double stale_sec = (double)MathMax(InpScanSeconds * 6 + 10, 20);

   double owner_tag = GlobalVariableCheck(g_instance_hb_key) ? GlobalVariableGet(g_instance_hb_key) : 0.0;
   double owner_ts  = GlobalVariableCheck(g_instance_ts_key) ? GlobalVariableGet(g_instance_ts_key) : 0.0;
   bool owner_alive = (owner_tag > 0.0 && MathAbs(owner_tag - my_tag) >= 0.5 &&
                       IsChartTagOpen(owner_tag) && (now_ts - owner_ts) <= stale_sec);

   if(owner_alive)
     {
      if(!g_multi_chart_warn)
         Print("Jarvis Scalper WARNING: Another active JarvisScalperEA chart is running! Keep on ONE chart only.");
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

int ServerToGmtOffsetSeconds()
  {
   if(MQLInfoInteger(MQL_TESTER)) return InpTesterGmtOffsetHours * 3600;
   long diff = (long)(TimeTradeServer() - TimeGMT());
   return (int)((long)MathRound((double)diff / 900.0) * 900);
  }

int NthSundayOfMonth(const int year, const int month, const int nth)
  {
   MqlDateTime first;
   first.year = year; first.mon = month; first.day = 1;
   first.hour = 0; first.min = 0; first.sec = 0;
   datetime t = StructToTime(first);
   TimeToStruct(t, first);
   return 1 + ((7 - first.day_of_week) % 7) + (nth - 1) * 7;
  }

int LastSundayOfMonth(const int year, const int month)
  {
   int next_y = (month == 12) ? (year + 1) : year;
   int next_m = (month == 12) ? 1 : (month + 1);
   MqlDateTime nxt;
   nxt.year = next_y; nxt.mon = next_m; nxt.day = 1;
   nxt.hour = 0; nxt.min = 0; nxt.sec = 0;
   datetime last_day = StructToTime(nxt) - 86400;
   MqlDateTime ld; TimeToStruct(last_day, ld);
   return ld.day - ld.day_of_week;
  }

bool IsUKDST(const datetime gmt_ts)
  {
   MqlDateTime tm; TimeToStruct(gmt_ts, tm);
   MqlDateTime s_dt, e_dt;
   s_dt.year = tm.year; s_dt.mon = 3;  s_dt.day = LastSundayOfMonth(tm.year, 3);  s_dt.hour = 1; s_dt.min = 0; s_dt.sec = 0;
   e_dt.year = tm.year; e_dt.mon = 10; e_dt.day = LastSundayOfMonth(tm.year, 10); e_dt.hour = 1; e_dt.min = 0; e_dt.sec = 0;
   return (gmt_ts >= StructToTime(s_dt) && gmt_ts < StructToTime(e_dt));
  }

bool IsUSEasternDST(const datetime gmt_ts)
  {
   MqlDateTime tm; TimeToStruct(gmt_ts, tm);
   MqlDateTime s_dt, e_dt;
   s_dt.year = tm.year; s_dt.mon = 3;  s_dt.day = NthSundayOfMonth(tm.year, 3, 2);  s_dt.hour = 7; s_dt.min = 0; s_dt.sec = 0;
   e_dt.year = tm.year; e_dt.mon = 11; e_dt.day = NthSundayOfMonth(tm.year, 11, 1); e_dt.hour = 6; e_dt.min = 0; e_dt.sec = 0;
   return (gmt_ts >= StructToTime(s_dt) && gmt_ts < StructToTime(e_dt));
  }

int ActiveSessionStartUtcHour(const datetime now_utc)
  {
   if(InpUseAutoDSTSession) return IsUKDST(now_utc) ? 6 : 7;
   return InpSessionStartUTC;
  }

bool IsInActiveSession(string &reason)
  {
   if(!InpEnableSessionFilter) { reason = "24/5"; return true; }
   datetime now_utc = CurrentUTC();
   MqlDateTime gmt; TimeToStruct(now_utc, gmt);
   if(gmt.day_of_week == 0 || gmt.day_of_week == 6) { reason = "weekend"; return false; }
   if(gmt.day_of_week == 5 && gmt.hour >= InpFridayCutoffUTC) { reason = "Friday cutoff"; return false; }

   int start_utc = ActiveSessionStartUtcHour(now_utc);
   int end_utc   = InpUseAutoDSTSession ? (IsUSEasternDST(now_utc) ? 17 : 18) : InpSessionEndUTC;

   if(gmt.hour >= start_utc && gmt.hour < end_utc)
     { reason = StringFormat("London/NY (%02d:00-%02d:00 UTC)", start_utc, end_utc); return true; }
   reason = StringFormat("off-session (%02d:00 UTC; active %02d-%02d)", gmt.hour, start_utc, end_utc);
   return false;
  }

//+------------------------------------------------------------------+
//| Session-Anchored VWAP (anchored to London Open using M5 bars)    |
//+------------------------------------------------------------------+
bool ComputeSessionVWAP(const string sym, double &out_vwap)
  {
   out_vwap = 0.0;
   datetime now_utc = CurrentUTC();
   MqlDateTime gmt; TimeToStruct(now_utc, gmt);
   MqlDateTime anchor_gmt = gmt;
   anchor_gmt.hour = ActiveSessionStartUtcHour(now_utc); anchor_gmt.min = 0; anchor_gmt.sec = 0;
   datetime anchor_utc = StructToTime(anchor_gmt);
   if(now_utc < anchor_utc) anchor_utc -= 86400;
   datetime anchor_srv = anchor_utc + ServerToGmtOffsetSeconds();

   MqlRates r5[]; ArraySetAsSeries(r5, false);
   int copied = CopyRates(sym, PERIOD_M5, 0, 160, r5);
   if(copied < 3) return false;

   double cum_pv = 0.0, cum_vol = 0.0;
   for(int i = 0; i < copied; i++)
     {
      if(r5[i].time < anchor_srv) continue;
      double typical = (r5[i].high + r5[i].low + r5[i].close) / 3.0;
      double vol = (r5[i].tick_volume > 0) ? (double)r5[i].tick_volume : 1.0;
      cum_pv  += typical * vol;
      cum_vol += vol;
     }
   if(cum_vol <= 0.0)
     {
      int start_idx = MathMax(0, copied - 12);
      for(int i = start_idx; i < copied; i++)
        {
         double typical = (r5[i].high + r5[i].low + r5[i].close) / 3.0;
         double vol = (r5[i].tick_volume > 0) ? (double)r5[i].tick_volume : 1.0;
         cum_pv  += typical * vol;
         cum_vol += vol;
        }
     }
   if(cum_vol <= 0.0) return false;
   out_vwap = cum_pv / cum_vol;
   return true;
  }

//+------------------------------------------------------------------+
//| Expert initialization                                            |
//+------------------------------------------------------------------+
int OnInit()
  {
   if(InpScanSeconds < 1 || InpRiskPercent <= 0.0 || InpRiskPercent > 2.0)
     {
      Print("Jarvis Scalper: invalid timer or risk input (RiskPercent must be 0 < r <= 2.0).");
      return INIT_PARAMETERS_INCORRECT;
     }

   string raw_list[];
   int count = StringSplit(InpSymbols, ',', raw_list);
   if(count <= 0) return INIT_PARAMETERS_INCORRECT;

   ArrayResize(g_markets, 0);
   int loaded = 0;
   for(int i = 0; i < count; i++)
     {
      string canon = CleanAlphaNum(raw_list[i]);
      if(canon == "") continue;
      string broker_sym = ResolveBrokerSymbol(canon);
      ArrayResize(g_markets, loaded + 1);
      g_markets[loaded].canonical            = canon;
      g_markets[loaded].broker_symbol        = broker_sym;
      g_markets[loaded].is_gold              = (StringFind(canon, "XAU") >= 0 || StringFind(canon, "GOLD") >= 0);
      g_markets[loaded].is_jpy_cross         = (canon == "GBPJPY" || canon == "EURJPY" || canon == "AUDJPY" || canon == "CADJPY" || canon == "NZDJPY");
      g_markets[loaded].ctrl_enabled         = true;
      g_markets[loaded].last_m1_bar          = 0;
      g_markets[loaded].shock_cooldown_until = 0;
      g_markets[loaded].ready                = false;

      if(broker_sym == "")
        {
         g_markets[loaded].h1_ema50  = INVALID_HANDLE;
         g_markets[loaded].m15_ema20 = INVALID_HANDLE;
         g_markets[loaded].m15_ema50 = INVALID_HANDLE;
         g_markets[loaded].m15_adx   = INVALID_HANDLE;
         g_markets[loaded].m15_atr   = INVALID_HANDLE;
         g_markets[loaded].m5_ema9   = INVALID_HANDLE;
         g_markets[loaded].m5_ema21  = INVALID_HANDLE;
         g_markets[loaded].m5_atr    = INVALID_HANDLE;
         g_markets[loaded].m1_ema9   = INVALID_HANDLE;
         g_markets[loaded].m1_ema21  = INVALID_HANDLE;
         g_markets[loaded].m1_rsi    = INVALID_HANDLE;
         g_markets[loaded].m1_atr    = INVALID_HANDLE;
         g_markets[loaded].status    = "not offered by broker";
        }
      else
        {
         g_markets[loaded].h1_ema50  = iMA(broker_sym, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m15_ema20 = iMA(broker_sym, PERIOD_M15, 20, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m15_ema50 = iMA(broker_sym, PERIOD_M15, 50, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m15_adx   = iADX(broker_sym, PERIOD_M15, 14);
         g_markets[loaded].m15_atr   = iATR(broker_sym, PERIOD_M15, 14);
         g_markets[loaded].m5_ema9   = iMA(broker_sym, PERIOD_M5, 9, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m5_ema21  = iMA(broker_sym, PERIOD_M5, 21, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m5_atr    = iATR(broker_sym, PERIOD_M5, 14);
         g_markets[loaded].m1_ema9   = iMA(broker_sym, PERIOD_M1, 9, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m1_ema21  = iMA(broker_sym, PERIOD_M1, 21, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m1_rsi    = iRSI(broker_sym, PERIOD_M1, 14, PRICE_CLOSE);
         g_markets[loaded].m1_atr    = iATR(broker_sym, PERIOD_M1, 14);

         g_markets[loaded].last_m1_bar = iTime(broker_sym, PERIOD_M1, 1);

         bool handles_ok = (
            g_markets[loaded].h1_ema50  != INVALID_HANDLE &&
            g_markets[loaded].m15_ema20 != INVALID_HANDLE &&
            g_markets[loaded].m15_ema50 != INVALID_HANDLE &&
            g_markets[loaded].m15_adx   != INVALID_HANDLE &&
            g_markets[loaded].m15_atr   != INVALID_HANDLE &&
            g_markets[loaded].m5_ema9   != INVALID_HANDLE &&
            g_markets[loaded].m5_ema21  != INVALID_HANDLE &&
            g_markets[loaded].m5_atr    != INVALID_HANDLE &&
            g_markets[loaded].m1_ema9   != INVALID_HANDLE &&
            g_markets[loaded].m1_ema21  != INVALID_HANDLE &&
            g_markets[loaded].m1_rsi    != INVALID_HANDLE &&
            g_markets[loaded].m1_atr    != INVALID_HANDLE
         );
         g_markets[loaded].ready  = handles_ok;
         g_markets[loaded].status = handles_ok ? "ready (" + broker_sym + ")" : "indicator error";
         PrintFormat("Jarvis Scalper v2.00: mapped %s -> %s (%s)", canon, broker_sym, g_markets[loaded].status);
        }
      loaded++;
     }

   g_trade.SetExpertMagicNumber(InpMagic);
   g_trade.SetDeviationInPoints(InpMaxSlippagePoints);
   g_trade.SetAsyncMode(false);

   long login_id     = AccountInfoInteger(ACCOUNT_LOGIN);
   g_peak_equity_key = StringFormat("JERVIS_SCALP_PEAK_%I64d", login_id);
   g_exec_mutex_key  = StringFormat("JERVIS_SCALP_MUTEX_%I64d_%I64u", login_id, InpMagic);
   g_instance_hb_key = StringFormat("JERVIS_SCALP_OWNER_%I64d_%I64u", login_id, InpMagic);
   g_instance_ts_key = StringFormat("JERVIS_SCALP_HBTS_%I64d_%I64u", login_id, InpMagic);

   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(!GlobalVariableCheck(g_peak_equity_key) && equity > 0.0)
      GlobalVariableSet(g_peak_equity_key, equity);

   g_multi_chart_warn = false;
   UpdateMultiChartStatus();
   RefreshDashboardControl();
   RefreshEconomicCalendar();
   EventSetTimer(InpScanSeconds);

   PrintFormat("Jarvis Scalper v2.00 initialized on %s | Account %I64d | Magic: %I64u | %d pairs",
               AccountInfoString(ACCOUNT_SERVER), login_id, InpMagic, ArraySize(g_markets));
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   if(!MQLInfoInteger(MQL_TESTER) && g_instance_hb_key != "" && GlobalVariableCheck(g_instance_hb_key))
     {
      if(MathAbs(GlobalVariableGet(g_instance_hb_key) - ChartTag(ChartID())) < 0.5)
        { GlobalVariableDel(g_instance_hb_key); GlobalVariableDel(g_instance_ts_key); }
     }
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      if(g_markets[i].h1_ema50  != INVALID_HANDLE) IndicatorRelease(g_markets[i].h1_ema50);
      if(g_markets[i].m15_ema20 != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_ema20);
      if(g_markets[i].m15_ema50 != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_ema50);
      if(g_markets[i].m15_adx   != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_adx);
      if(g_markets[i].m15_atr   != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_atr);
      if(g_markets[i].m5_ema9   != INVALID_HANDLE) IndicatorRelease(g_markets[i].m5_ema9);
      if(g_markets[i].m5_ema21  != INVALID_HANDLE) IndicatorRelease(g_markets[i].m5_ema21);
      if(g_markets[i].m5_atr    != INVALID_HANDLE) IndicatorRelease(g_markets[i].m5_atr);
      if(g_markets[i].m1_ema9   != INVALID_HANDLE) IndicatorRelease(g_markets[i].m1_ema9);
      if(g_markets[i].m1_ema21  != INVALID_HANDLE) IndicatorRelease(g_markets[i].m1_ema21);
      if(g_markets[i].m1_rsi    != INVALID_HANDLE) IndicatorRelease(g_markets[i].m1_rsi);
      if(g_markets[i].m1_atr    != INVALID_HANDLE) IndicatorRelease(g_markets[i].m1_atr);
     }
   Comment("");
  }

void OnTimer()
  {
   string auth_reason = "";
   if(!AccountAndTerminalAllowed(auth_reason))
     { Comment("JARVIS SCALPER EA v2.00\nBLOCKED: " + auth_reason); return; }

   UpdateMultiChartStatus();
   RefreshDashboardControl();
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq > GlobalVariableGet(g_peak_equity_key))
      GlobalVariableSet(g_peak_equity_key, eq);
   RefreshEconomicCalendar();

   // 1. Always manage open scalps every cycle
   ManageOpenScalps();

   // 2. Respect live dashboard master pause switch
   if(!g_ctrl_master_on)
     {
      for(int i = 0; i < ArraySize(g_markets); i++)
         if(g_markets[i].ready)
            g_markets[i].status = "paused by dashboard master switch";
      RenderDashboard();
      return;
     }

   // 3. Ranked M1 scan
   ScalpCandidate candidates[];
   ArrayResize(candidates, 0);
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      ScalpCandidate cand;
      if(EvaluateScalpCandidate(i, cand))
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

bool AccountAndTerminalAllowed(string &reason)
  {
   ENUM_ACCOUNT_TRADE_MODE mode = (ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(mode != ACCOUNT_TRADE_MODE_DEMO && !InpAllowLiveTrading)
     { reason = "Live account detected. Set InpAllowLiveTrading=true to trade live."; return false; }
   if(InpServerFilter != "" && StringFind(AccountInfoString(ACCOUNT_SERVER), InpServerFilter) < 0)
     { reason = "Server does not match InpServerFilter."; return false; }
   if(InpAutoTrade)
     {
      if(!TerminalInfoInteger(TERMINAL_TRADE_ALLOWED))
        { reason = "Enable 'Algo Trading' button on the MT5 toolbar."; return false; }
      if(!MQLInfoInteger(MQL_TRADE_ALLOWED))
        { reason = "Enable 'Allow Algo Trading' in EA Properties -> Common."; return false; }
      if(!AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) || !AccountInfoInteger(ACCOUNT_TRADE_EXPERT))
        { reason = "Broker account does not allow automated EA trading."; return false; }
     }
   return true;
  }

double PipSize(const ScalpSlot &m)
  {
   if(m.is_gold) return 0.10;
   double pt = SymbolInfoDouble(m.broker_symbol, SYMBOL_POINT);
   int digits = (int)SymbolInfoInteger(m.broker_symbol, SYMBOL_DIGITS);
   return (digits == 3 || digits == 5) ? (pt * 10.0) : pt;
  }

double MaxAllowedSpreadPrice(const ScalpSlot &m)
  {
   if(m.is_gold) return InpMaxGoldSpread;
   return (m.is_jpy_cross ? InpMaxJpyCrossSpreadPips : InpMaxForexSpreadPips) * PipSize(m);
  }

double MinSLFloorPrice(const ScalpSlot &m)
  {
   if(m.is_gold) return InpMinGoldSLPrice;
   return (m.is_jpy_cross ? InpMinJpyCrossSLPips : InpMinForexSLPips) * PipSize(m);
  }

int FindMarketIndexByBroker(const string broker_sym)
  {
   for(int i = 0; i < ArraySize(g_markets); i++)
      if(g_markets[i].broker_symbol == broker_sym) return i;
   return -1;
  }

// Strict M5 direction: EMA9 vs EMA21 + EMA9 sloping + Close on trend side of EMA9
int GetM5Direction(const ScalpSlot &m, const bool strict_slope = false)
  {
   double e9[], e21[];
   MqlRates r[];
   ArraySetAsSeries(e9, true); ArraySetAsSeries(e21, true); ArraySetAsSeries(r, true);
   if(CopyBuffer(m.m5_ema9, 0, 1, 2, e9) < 2) return 0;
   if(CopyBuffer(m.m5_ema21, 0, 1, 1, e21) != 1) return 0;
   if(CopyRates(m.broker_symbol, PERIOD_M5, 1, 1, r) != 1) return 0;
   if(e9[0] > e21[0] && r[0].close > e21[0])
     {
      if(!strict_slope || (e9[0] > e9[1] && r[0].close > e9[0]))
         return 1;
     }
   if(e9[0] < e21[0] && r[0].close < e21[0])
     {
      if(!strict_slope || (e9[0] < e9[1] && r[0].close < e9[0]))
         return -1;
     }
   return 0;
  }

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
      if(attempt > 0) g_trade.SetTypeFilling(fills[attempt - 1]);
      bool ok = is_buy ? g_trade.Buy(volume, sym, 0.0, norm_sl, norm_tp, comment)
                       : g_trade.Sell(volume, sym, 0.0, norm_sl, norm_tp, comment);
      uint code = g_trade.ResultRetcode();
      if(ok && (code == TRADE_RETCODE_DONE || code == TRADE_RETCODE_DONE_PARTIAL || code == TRADE_RETCODE_PLACED))
        { out_ticket = g_trade.ResultOrder(); return true; }
      if(code != TRADE_RETCODE_INVALID_FILL) break;
     }
   return false;
  }

bool ClosePositionWithFallback(const ulong ticket, const string sym, const double volume)
  {
   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   g_trade.SetTypeFillingBySymbol(sym);
   for(int attempt = 0; attempt < 4; attempt++)
     {
      if(attempt > 0) g_trade.SetTypeFilling(fills[attempt - 1]);
      bool ok = (volume > 0.0) ? g_trade.PositionClosePartial(ticket, volume, InpMaxSlippagePoints)
                               : g_trade.PositionClose(ticket, InpMaxSlippagePoints);
      uint code = g_trade.ResultRetcode();
      if(ok && (code == TRADE_RETCODE_DONE || code == TRADE_RETCODE_DONE_PARTIAL)) return true;
      if(code != TRADE_RETCODE_INVALID_FILL) break;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Scalp Trade Lifecycle Manager (Structure-Shielded Runner Trail)  |
//+------------------------------------------------------------------+
void ManageOpenScalps()
  {
   MqlDateTime gmt; TimeToStruct(CurrentUTC(), gmt);
   bool friday_flatten_now = (InpEnableFridayFlatten && gmt.day_of_week == 5 &&
                              (gmt.hour > 20 || (gmt.hour == 20 && gmt.min >= 30)));

   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;

      string sym     = PositionGetString(POSITION_SYMBOL);
      int idx        = FindMarketIndexByBroker(sym);
      string canon   = (idx >= 0) ? g_markets[idx].canonical : sym;
      bool is_buy    = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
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
      if(!SymbolInfoTick(sym, tick) || tick.bid <= 0.0 || tick.ask <= 0.0) continue;

      string r_key  = StringFormat("JERVIS_SC_R_%I64u", ticket);
      string pt_key = StringFormat("JERVIS_SC_PT_%I64u", ticket);
      double init_r = GlobalVariableCheck(r_key) ? GlobalVariableGet(r_key) : 0.0;
      if(init_r <= 0.0 && cur_sl > 0.0)
        { init_r = MathAbs(entry - cur_sl); GlobalVariableSet(r_key, init_r); }

      double m1_atr_val = 0.0, m1_ema21_val = 0.0;
      if(idx >= 0 && g_markets[idx].ready)
        {
         double abuf[1], ebuf[1];
         if(CopyBuffer(g_markets[idx].m1_atr, 0, 1, 1, abuf) == 1)   m1_atr_val   = abuf[0];
         if(CopyBuffer(g_markets[idx].m1_ema21, 0, 1, 1, ebuf) == 1) m1_ema21_val = ebuf[0];
        }
      if(init_r <= 0.0 && m1_atr_val > 0.0)
        { init_r = 2.0 * m1_atr_val; GlobalVariableSet(r_key, init_r); }

      // 1. High-Impact News Emergency Exit
      string news_reason = "";
      if(CheckNewsStatus(canon, news_reason) == 2)
        {
         PrintFormat("Jarvis Scalper NEWS EXIT %s #%I64u: %s", sym, ticket, news_reason);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
           { GlobalVariableDel(r_key); GlobalVariableDel(pt_key); }
         continue;
        }

      // 2. Flash-Volatility Shock Guard
      if(InpEnableShockExit && idx >= 0 && m1_atr_val > 0.0)
        {
         MqlRates live_bar[1];
         if(CopyRates(sym, PERIOD_M1, 0, 1, live_bar) == 1)
           {
            double bar_rng = live_bar[0].high - live_bar[0].low;
            double spread  = tick.ask - tick.bid;
            double max_spr = MaxAllowedSpreadPrice(g_markets[idx]);
            bool adverse   = is_buy ? (live_bar[0].close < live_bar[0].open) : (live_bar[0].close > live_bar[0].open);
            if(adverse && (bar_rng >= 3.2 * m1_atr_val || (max_spr > 0.0 && spread >= 3.5 * max_spr)))
              {
               g_markets[idx].shock_cooldown_until = TimeTradeServer() + 600;
               PrintFormat("Jarvis Scalper FLASH-SHOCK EXIT %s #%I64u", sym, ticket);
               if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
                 { GlobalVariableDel(r_key); GlobalVariableDel(pt_key); }
               continue;
              }
           }
        }

      // 3. Friday Pre-Weekend Flatten
      if(friday_flatten_now)
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
           { GlobalVariableDel(r_key); GlobalVariableDel(pt_key); }
         continue;
        }

      double mark   = is_buy ? tick.bid : tick.ask;
      double gain   = is_buy ? (mark - entry) : (entry - mark);
      double r_mult = (init_r > 0.0) ? (gain / init_r) : 0.0;

      // 4. Stagnant Scalp Time-Stop
      double held_min = (double)(TimeTradeServer() - op_tm) / 60.0;
      if(InpMaxHoldMinutes > 0 && held_min >= InpMaxHoldMinutes && r_mult < 0.40)
        {
         PrintFormat("Jarvis Scalper TIME-STOP EXIT %s #%I64u (%.0fm, %.2fR)", sym, ticket, held_min, r_mult);
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
           { GlobalVariableDel(r_key); GlobalVariableDel(pt_key); }
         continue;
        }

      // 5. M5 Flip Early Cut (only below +0.75R; let winners trail!)
      if(InpExitOnM5Flip && r_mult < 0.75 && idx >= 0 && g_markets[idx].ready)
        {
         int m5_dir = GetM5Direction(g_markets[idx], false);
         if((is_buy && m5_dir == -1) || (!is_buy && m5_dir == 1))
           {
            PrintFormat("Jarvis Scalper M5 FLIP EXIT %s #%I64u (%.2fR)", sym, ticket, r_mult);
            if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
              { GlobalVariableDel(r_key); GlobalVariableDel(pt_key); }
            continue;
           }
        }

      double freeze_dist = freeze_lvl * point;
      if(freeze_dist > 0.0 && cur_sl > 0.0 && MathAbs(mark - cur_sl) <= freeze_dist) continue;
      double min_stop_dist = MathMax(MathMax(stops_lvl, freeze_lvl), 2) * point;

      // 6. Stage 1: +1.0R 50% Partial Profit + Breakeven (+0.10R covers fees)
      if(init_r > 0.0 && r_mult >= InpBreakevenTriggerR)
        {
         if(InpEnablePartialClose && !GlobalVariableCheck(pt_key) && InpAutoTrade)
           {
            double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
            double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
            if(step > 0.0 && vmin > 0.0)
              {
               double cvol = MathFloor((volume * 0.50) / step) * step;
               if(cvol >= vmin && (volume - cvol) >= vmin)
                 {
                  if(ClosePositionWithFallback(ticket, sym, NormalizeDouble(cvol, 2)))
                    {
                     GlobalVariableSet(pt_key, 1.0);
                     PrintFormat("Jarvis Scalper PARTIAL TP %s #%I64u closed %.2f lots at +%.2fR", sym, ticket, cvol, r_mult);
                    }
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
              { cur_sl = be_sl; PrintFormat("Jarvis Scalper BREAKEVEN %s #%I64u SL -> %.*f", sym, ticket, digits, be_sl); }
           }
        }

      // 7. Stage 2: Closed-Bar Chandelier + M1 EMA(21) Pullback-Shielded Runner Trail (+1.45R+)
      if(init_r > 0.0 && m1_atr_val > 0.0 && r_mult >= InpTrailStartR)
        {
         double tmult = (idx >= 0 && (g_markets[idx].is_gold || g_markets[idx].is_jpy_cross))
                        ? InpVolatileTrailAtrMult : InpForexTrailAtrMult;
         double tdist = m1_atr_val * tmult;
         MqlRates recent8[]; ArraySetAsSeries(recent8, true);
         if(CopyRates(sym, PERIOD_M1, 1, 8, recent8) == 8)
           {
            // Anchor on CLOSED bars only (never chases intrabar spike ticks!)
            double anchor = is_buy ? recent8[0].high : recent8[0].low;
            for(int k = 1; k < 8; k++)
               anchor = is_buy ? MathMax(anchor, recent8[k].high) : MathMin(anchor, recent8[k].low);

            double cand_sl = is_buy ? (anchor - tdist) : (anchor + tdist);
            // Shield runner behind M1 EMA(21) +/- 0.50 ATR so normal pullbacks don't wick SL out
            if(m1_ema21_val > 0.0)
              {
               double ema_shield = is_buy ? (m1_ema21_val - 0.50 * m1_atr_val)
                                          : (m1_ema21_val + 0.50 * m1_atr_val);
               if(is_buy)  cand_sl = MathMin(cand_sl, ema_shield);
               else        cand_sl = MathMax(cand_sl, ema_shield);
              }
            // Enforce breathing room of at least 1.5x M1 ATR from current live price
            double min_breath = MathMax(min_stop_dist, 1.50 * m1_atr_val);
            cand_sl = NormalizeDouble(cand_sl, digits);
            double min_step = MathMax(0.25 * m1_atr_val, point * 3.0);
            bool improves = is_buy ? (cur_sl <= 0.0 || cand_sl >= cur_sl + min_step)
                                   : (cur_sl <= 0.0 || cand_sl <= cur_sl - min_step);
            bool valid    = is_buy ? (cand_sl < tick.bid - min_breath)
                                   : (cand_sl > tick.ask + min_breath);
            if(improves && valid && InpAutoTrade)
              {
               if(g_trade.PositionModify(ticket, cand_sl, cur_tp))
                  PrintFormat("Jarvis Scalper TRAIL %s #%I64u SL -> %.*f (+%.2fR)", sym, ticket, digits, cand_sl, r_mult);
              }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Pass 1: Evaluate one pair (H1/M15/M5 Anti-Reversal -> M1 BOS)    |
//+------------------------------------------------------------------+
bool EvaluateScalpCandidate(const int i, ScalpCandidate &out_cand)
  {
   if(!g_markets[i].ready) return false;

   string sym   = g_markets[i].broker_symbol;
   string canon = g_markets[i].canonical;

   if(!g_markets[i].ctrl_enabled)
     { g_markets[i].status = "paused by dashboard switch"; return false; }

   string sess_reason = "";
   if(!IsInActiveSession(sess_reason))
     {
      bool has_open = false;
      for(int p = 0; p < PositionsTotal(); p++)
        {
         ulong tk = PositionGetTicket(p);
         if(tk != 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic && PositionGetString(POSITION_SYMBOL) == sym)
           { has_open = true; break; }
        }
      g_markets[i].status = has_open ? "MANAGING OPEN SCALP (off-session)" : ("paused: " + sess_reason);
      return false;
     }

   string news_reason = "";
   if(CheckNewsStatus(canon, news_reason) > 0)
     { g_markets[i].status = "blocked: " + news_reason; return false; }

   if(TimeTradeServer() < g_markets[i].shock_cooldown_until)
     { g_markets[i].status = "flash-shock cooldown"; return false; }
   if(HasRecentSymbolLoss(sym, InpPostLossCooldownMin))
     { g_markets[i].status = "post-loss cooldown"; return false; }
   if(InpMaxLossesPerSymPerDay > 0 && CountTodaySymbolLosses(sym) >= InpMaxLossesPerSymPerDay)
     { g_markets[i].status = "daily symbol loss cap"; return false; }

   MqlRates m1[]; ArraySetAsSeries(m1, true);
   if(CopyRates(sym, PERIOD_M1, 0, 30, m1) < 24)
     { g_markets[i].status = "loading M1 bars"; return false; }

   datetime closed_bar = m1[1].time;
   if(closed_bar == g_markets[i].last_m1_bar)
      return false;

   if(InpMaxBarAgeSeconds > 0 && !MQLInfoInteger(MQL_TESTER))
     {
      long bar_age_sec = (long)(TimeTradeServer() - m1[0].time);
      if(bar_age_sec > InpMaxBarAgeSeconds)
        {
         g_markets[i].last_m1_bar = closed_bar;
         g_markets[i].status = StringFormat("stale M1 bar skipped (%ds)", (int)bar_age_sec);
         return false;
        }
     }

   MqlTick tick;
   if(!SymbolInfoTick(sym, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
     { g_markets[i].status = "waiting for quote"; return false; }

   // Load ALL indicator buffers BEFORE stamping last_m1_bar
   double h1_e50[], m15_e20[], m15_e50[], m15_adx[], m15_pdi[], m15_mdi[], m15_atr[];
   double m5_atr[], m1_e9[], m1_e21[], m1_rsi[], m1_atr[];
   MqlRates h1[], m15[], m5[];
   ArraySetAsSeries(h1_e50, true);  ArraySetAsSeries(h1, true);
   ArraySetAsSeries(m15_e20, true); ArraySetAsSeries(m15_e50, true);
   ArraySetAsSeries(m15_adx, true); ArraySetAsSeries(m15_pdi, true); ArraySetAsSeries(m15_mdi, true);
   ArraySetAsSeries(m15_atr, true); ArraySetAsSeries(m15, true);
   ArraySetAsSeries(m5_atr, true);  ArraySetAsSeries(m5, true);
   ArraySetAsSeries(m1_e9, true);   ArraySetAsSeries(m1_e21, true);
   ArraySetAsSeries(m1_rsi, true);  ArraySetAsSeries(m1_atr, true);

   if(CopyBuffer(g_markets[i].h1_ema50, 0, 1, 2, h1_e50) < 2 ||
      CopyRates(sym, PERIOD_H1, 1, 2, h1) < 2 ||
      CopyBuffer(g_markets[i].m15_ema20, 0, 1, 4, m15_e20) < 4 ||
      CopyBuffer(g_markets[i].m15_ema50, 0, 1, 2, m15_e50) < 2 ||
      CopyBuffer(g_markets[i].m15_adx, 0, 1, 2, m15_adx) < 2 ||
      CopyBuffer(g_markets[i].m15_adx, 1, 1, 2, m15_pdi) < 2 ||
      CopyBuffer(g_markets[i].m15_adx, 2, 1, 2, m15_mdi) < 2 ||
      CopyBuffer(g_markets[i].m15_atr, 0, 1, 2, m15_atr) < 2 ||
      CopyRates(sym, PERIOD_M15, 1, 2, m15) < 2 ||
      CopyBuffer(g_markets[i].m5_atr, 0, 1, 21, m5_atr) < 20 ||
      CopyRates(sym, PERIOD_M5, 1, 3, m5) < 3 ||
      CopyBuffer(g_markets[i].m1_ema9, 0, 1, 6, m1_e9) < 6 ||
      CopyBuffer(g_markets[i].m1_ema21, 0, 1, 6, m1_e21) < 6 ||
      CopyBuffer(g_markets[i].m1_rsi, 0, 1, 6, m1_rsi) < 6 ||
      CopyBuffer(g_markets[i].m1_atr, 0, 1, 2, m1_atr) < 2)
     { g_markets[i].status = "syncing indicator buffers"; return false; }

   double vwap = 0.0;
   if(!ComputeSessionVWAP(sym, vwap) || vwap <= 0.0)
     { g_markets[i].status = "loading session VWAP"; return false; }

   // Mark closed M1 bar consumed now that all data loaded
   g_markets[i].last_m1_bar = closed_bar;

   // 1. H1 Macro Bias + Responsive M15 Trend (EMA20 vs EMA50 + Slope + ADX >= 22)
   int dir = 0;
   if(h1[0].close > h1_e50[0] &&
      m15[0].close > m15_e20[0] && m15_e20[0] > m15_e50[0] &&
      m15_e20[0] > m15_e20[2] && m15_adx[0] >= InpMinM15ADX && m15_pdi[0] > m15_mdi[0])
      dir = 1;
   else if(h1[0].close < h1_e50[0] &&
           m15[0].close < m15_e20[0] && m15_e20[0] < m15_e50[0] &&
           m15_e20[0] < m15_e20[2] && m15_adx[0] >= InpMinM15ADX && m15_mdi[0] > m15_pdi[0])
      dir = -1;

   if(dir == 0)
     { g_markets[i].status = StringFormat("H1/M15 neutral (ADX %.1f)", m15_adx[0]); return false; }

   if(m15_atr[0] > 0.0)
     {
      if(MathAbs(m15_e20[0] - m15_e50[0]) < 0.15 * m15_atr[0])
        { g_markets[i].status = "M15 EMAs compressed"; return false; }
      if(MathAbs(m15[0].close - m15_e20[0]) > 3.0 * m15_atr[0])
        { g_markets[i].status = "M15 overextended"; return false; }
     }

   // 2. Strict M5 Live Momentum & Anti-V-Reversal Guard
   if(GetM5Direction(g_markets[i], true) != dir)
     { g_markets[i].status = StringFormat("%s H1/M15 | M5 slope/close unaligned", dir == 1 ? "BULL" : "BEAR"); return false; }

   // Reject immediately if the latest closed M5 candle printed a strong counter-trend impulse!
   double m5_body_signed = m5[0].close - m5[0].open;
   if((dir == 1 && m5_body_signed < -0.45 * m5_atr[0]) ||
      (dir == -1 && m5_body_signed > 0.45 * m5_atr[0]))
     { g_markets[i].status = "blocked: counter-trend M5 reversal bar"; return false; }

   double m5_atr_sum = 0.0;
   for(int k = 0; k < 20; k++) m5_atr_sum += m5_atr[k];
   double m5_atr_avg = m5_atr_sum / 20.0;
   if(m5_atr_avg <= 0.0 || (m5_atr[0] / m5_atr_avg) < InpMinM5AtrRatio)
     { g_markets[i].status = "M5 low-vol chop"; return false; }

   // 3. M1 Execution Spread, Spike, Session VWAP & Anti-V-Bottom Structure Guard
   double atr = m1_atr[0];
   if(atr <= 0.0) { g_markets[i].status = "M1 ATR zero"; return false; }

   double spread = tick.ask - tick.bid;
   if(spread > MaxAllowedSpreadPrice(g_markets[i]) || (spread / atr) > 0.25)
     { g_markets[i].status = "spread filter"; return false; }
   if((m1[1].high - m1[1].low) > 2.8 * atr)
     { g_markets[i].status = "M1 spike skipped"; return false; }

   bool vwap_aligned = (dir == 1) ? (m1[1].close > vwap) : (m1[1].close < vwap);
   if(!vwap_aligned)
     { g_markets[i].status = StringFormat("%s trend | wrong side of VWAP", dir == 1 ? "BULL" : "BEAR"); return false; }

   // Anti-V-Reversal M1 Micro-Structure Guard (vetoes selling into rising M1 lows / buying into falling highs!)
   double older_low = m1[7].low, older_high = m1[7].high;
   double newer_low = m1[1].low, newer_high = m1[1].high;
   for(int b = 8; b <= 12; b++) { older_low = MathMin(older_low, m1[b].low); older_high = MathMax(older_high, m1[b].high); }
   for(int b = 2; b <= 6; b++)  { newer_low = MathMin(newer_low, m1[b].low); newer_high = MathMax(newer_high, m1[b].high); }
   if(dir == -1 && newer_low > older_low + 0.15 * atr && m1[1].close > m1_e21[0])
     { g_markets[i].status = "blocked: M1 higher-low bullish reversal"; return false; }
   if(dir == 1 && newer_high < older_high - 0.15 * atr && m1[1].close < m1_e21[0])
     { g_markets[i].status = "blocked: M1 lower-high bearish reversal"; return false; }

   // Tick-volume thrust baseline
   double vol_sum = 0.0;
   for(int k = 2; k <= 21; k++) vol_sum += (double)m1[k].tick_volume;
   double vol_avg = vol_sum / 20.0;
   double vol_ratio = (vol_avg > 0.0) ? ((double)m1[1].tick_volume / vol_avg) : 1.0;

   // Trigger bar MUST be a high-conviction directional body (ZERO doji / weak wick pins!)
   double rng  = m1[1].high - m1[1].low;
   double body = MathAbs(m1[1].close - m1[1].open);
   if(rng < 0.65 * atr || body < 0.42 * atr || (body / rng) < 0.55)
     { g_markets[i].status = StringFormat("%s trend (ADX %.0f) | waiting impulse close", dir == 1 ? "BULL" : "BEAR", m15_adx[0]); return false; }

   double cloc = (m1[1].close - m1[1].low) / rng;
   bool strong_dir_bar = (dir == 1) ? (m1[1].close > m1[1].open && cloc >= 0.72)
                                    : (m1[1].close < m1[1].open && cloc <= 0.28);
   if(!strong_dir_bar)
     { g_markets[i].status = StringFormat("%s trend (ADX %.0f) | waiting M1 BOS", dir == 1 ? "BULL" : "BEAR", m15_adx[0]); return false; }

   string pattern = "";
   double sweep_extreme = 0.0;

   // --- ENGINE A: Liquidity Sweep + Full-Body Engulfing Reclaim ---
   if(InpEnableSweepEngine && g_ctrl_sweep_on && vol_ratio >= 1.05)
     {
      double prior_low = m1[3].low, prior_high = m1[3].high;
      for(int b = 4; b <= 14; b++)
        { prior_low = MathMin(prior_low, m1[b].low); prior_high = MathMax(prior_high, m1[b].high); }
      bool swept = (dir == 1)
                   ? (m1[1].low < prior_low || m1[2].low < prior_low)
                   : (m1[1].high > prior_high || m1[2].high > prior_high);
      bool engulfs = (dir == 1)
                     ? (m1[2].close <= m1[2].open && m1[1].close > m1[2].high && m1[1].close > prior_low && m1[1].close > m1_e9[0] && (m1[1].close - m1_e9[0]) <= 1.20 * atr)
                     : (m1[2].close >= m1[2].open && m1[1].close < m1[2].low && m1[1].close < prior_high && m1[1].close < m1_e9[0] && (m1_e9[0] - m1[1].close) <= 1.20 * atr);
      if(swept && engulfs)
        {
         pattern = "sweep_engulf";
         sweep_extreme = (dir == 1) ? MathMin(m1[1].low, m1[2].low) : MathMax(m1[1].high, m1[2].high);
        }
     }

   // --- ENGINE B: Value-Zone Pullback + 3-Bar Structural BOS Displacement ---
   if(pattern == "" && InpEnablePullbackEngine && g_ctrl_pullback_on && vol_ratio >= 1.00)
     {
      bool m1_aligned = (dir == 1)
                        ? (m1_e9[0] > m1_e21[0] && m1_e9[0] > m1_e9[1])
                        : (m1_e9[0] < m1_e21[0] && m1_e9[0] < m1_e9[1]);
      if(m1_aligned)
        {
         // Must have pulled back into EMA(9/21)/VWAP in prior 1..4 bars
         bool touched = false;
         for(int b = 0; b < 4; b++)
           {
            double anchor = (dir == 1) ? MathMax(m1_e9[b], vwap) : MathMin(m1_e9[b], vwap);
            if(dir == 1 && (m1[b + 1].low <= anchor + 0.30 * atr || m1[b + 1].low <= m1_e21[b] + 0.30 * atr))
               touched = true;
            if(dir == -1 && (m1[b + 1].high >= anchor - 0.30 * atr || m1[b + 1].high >= m1_e21[b] - 0.30 * atr))
               touched = true;
           }
         // Must break cleanly past the prior 3 pullback bars (micro-BOS!) without chasing > 1.15 ATR
         double prev3_hi = MathMax(m1[2].high, MathMax(m1[3].high, m1[4].high));
         double prev3_lo = MathMin(m1[2].low, MathMin(m1[3].low, m1[4].low));
         bool bos_ok = (dir == 1)
                       ? (m1[1].close > prev3_hi && m1[1].close > m1_e9[0] && m1[1].close > m1_e21[0] && (m1[1].close - m1_e9[0]) <= 1.15 * atr)
                       : (m1[1].close < prev3_lo && m1[1].close < m1_e9[0] && m1[1].close < m1_e21[0] && (m1_e9[0] - m1[1].close) <= 1.15 * atr);
         // RSI(14) momentum confirmation on trend side of 50 (not exhausted)
         bool rsi_ok = (dir == 1)
                       ? (m1_rsi[0] > m1_rsi[1] && m1_rsi[0] >= 52.0 && m1_rsi[0] <= 72.0)
                       : (m1_rsi[0] < m1_rsi[1] && m1_rsi[0] >= 28.0 && m1_rsi[0] <= 48.0);
         if(touched && bos_ok && rsi_ok)
            pattern = "bos_disp";
        }
     }

   if(pattern == "")
     {
      g_markets[i].status = StringFormat("%s aligned (ADX %.0f) | waiting M1 BOS", dir == 1 ? "BULL" : "BEAR", m15_adx[0]);
      return false;
     }

   // 4. Volatility-Calibrated M1 Structural Stop Loss
   double entry = (dir == 1) ? tick.ask : tick.bid;
   double swing = (dir == 1) ? m1[1].low : m1[1].high;
   for(int b = 2; b <= 8; b++)
      swing = (dir == 1) ? MathMin(swing, m1[b].low) : MathMax(swing, m1[b].high);
   if(sweep_extreme > 0.0)
      swing = (dir == 1) ? MathMin(swing, sweep_extreme) : MathMax(swing, sweep_extreme);

   double min_sl_mult = g_markets[i].is_gold ? 1.8 : (g_markets[i].is_jpy_cross ? 1.7 : 1.5);
   double max_sl_mult = g_markets[i].is_gold ? 3.8 : (g_markets[i].is_jpy_cross ? 3.5 : 3.4);
   double buf_mult    = (g_markets[i].is_gold || g_markets[i].is_jpy_cross) ? 0.55 : 0.45;
   double target_rr   = g_markets[i].is_gold ? InpGoldTargetRR : InpForexTargetRR;

   double raw_dist = (dir == 1 ? (entry - swing) : (swing - entry)) + buf_mult * atr;
   if(raw_dist > max_sl_mult * atr)
     { g_markets[i].status = "blocked: M1 swing SL overextended"; return false; }

   double sl_floor = MinSLFloorPrice(g_markets[i]);
   double sl_dist  = MathMax(MathMax(min_sl_mult * atr, sl_floor), raw_dist);
   if(sl_dist > 5.8 * atr)
     { g_markets[i].status = "blocked: dead-market M1 ATR too low"; return false; }

   if(InpEnableKeyLevelGuard)
     {
      MqlRates d1[]; ArraySetAsSeries(d1, true);
      if(CopyRates(sym, PERIOD_D1, 1, 1, d1) == 1)
        {
         double brk_buf = 0.20 * atr;
         if(dir == 1 && entry < d1[0].high + brk_buf && (d1[0].high - entry) < sl_dist)
           { g_markets[i].status = "blocked: too close to PDH"; return false; }
         if(dir == -1 && entry > d1[0].low - brk_buf && (entry - d1[0].low) < sl_dist)
           { g_markets[i].status = "blocked: too close to PDL"; return false; }
        }
     }

   double point     = SymbolInfoDouble(sym, SYMBOL_POINT);
   int digits       = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   int stops_lvl    = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);
   double min_stops = MathMax(stops_lvl * point, point * 5.0) + spread;
   if(sl_dist < min_stops) sl_dist = min_stops;

   double sl = NormalizeDouble(dir == 1 ? (entry - sl_dist) : (entry + sl_dist), digits);
   double tp = NormalizeDouble(dir == 1 ? (entry + sl_dist * target_rr) : (entry - sl_dist * target_rr), digits);

   double ema_prox  = 1.0 - MathMin(1.0, MathAbs(m1[1].close - m1_e9[0]) / (1.20 * atr));
   double spr_eff   = 1.0 - MathMin(1.0, (spread / atr) / 0.25);
   double vol_bonus = MathMin(12.0, vol_ratio * 6.0);
   double pat_bonus = (pattern == "sweep_engulf") ? 10.0 : 8.0;
   double score     = MathMin(m15_adx[0], 50.0) + ema_prox * 18.0 + spr_eff * 15.0 + vol_bonus + pat_bonus;

   out_cand.slot_idx   = i;
   out_cand.dir        = dir;
   out_cand.closed_bar = closed_bar;
   out_cand.pattern    = pattern;
   out_cand.entry      = entry;
   out_cand.sl         = sl;
   out_cand.tp         = tp;
   out_cand.sl_dist    = sl_dist;
   out_cand.m15_adx    = m15_adx[0];
   out_cand.score      = score;
   return true;
  }

void ExecuteRankedCandidates(ScalpCandidate &cands[])
  {
   int n = ArraySize(cands);
   for(int a = 1; a < n; a++)
     {
      ScalpCandidate key = cands[a];
      int b = a - 1;
      while(b >= 0 && cands[b].score < key.score) { cands[b + 1] = cands[b]; b--; }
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
        { g_markets[i].status = "mutex busy; skipped"; continue; }

      string bar_key = StringFormat("JERVIS_SC_BAR_%I64d_%s", login_id, canon);
      if(!MQLInfoInteger(MQL_TESTER) && GlobalVariableCheck(bar_key) &&
         (datetime)GlobalVariableGet(bar_key) == cands[idx].closed_bar)
        { g_markets[i].status = "dedup: traded this M1 bar"; ReleaseExecutionMutex(g_exec_mutex_key); continue; }

      string gate_reason = "";
      if(!PortfolioRiskGatesPass(canon, sym, gate_reason))
        { g_markets[i].status = "blocked: " + gate_reason; ReleaseExecutionMutex(g_exec_mutex_key); continue; }

      double vol = CalculateRiskVolume(sym, dir, cands[idx].entry, cands[idx].sl);
      if(vol <= 0.0)
        { g_markets[i].status = "blocked: min lot exceeds risk budget"; ReleaseExecutionMutex(g_exec_mutex_key); continue; }

      if(!InpAutoTrade)
        { g_markets[i].status = StringFormat("[SIGNAL Q=%.0f] %s %s %.2f", cands[idx].score, dir == 1 ? "BUY" : "SELL", cands[idx].pattern, vol); ReleaseExecutionMutex(g_exec_mutex_key); continue; }

      if(!MQLInfoInteger(MQL_TESTER))
        { GlobalVariableTemp(bar_key); GlobalVariableSet(bar_key, (double)cands[idx].closed_bar); }

      ulong ticket = 0;
      string order_comment = "Jarvis Scalper " + cands[idx].pattern;
      if(SendMarketOrderWithFallback(sym, dir == 1, vol, cands[idx].sl, cands[idx].tp, order_comment, ticket))
        {
         if(ticket > 0)
            GlobalVariableSet(StringFormat("JERVIS_SC_R_%I64u", ticket), MathAbs(cands[idx].entry - cands[idx].sl));
         g_markets[i].status = StringFormat("SCALP %s %.2f (%s Q=%.0f)",
                                            dir == 1 ? "BUY" : "SELL", vol, cands[idx].pattern, cands[idx].score);
         PrintFormat("Jarvis Scalper v2 OPENED %s %s #%I64u vol=%.2f entry=%.*f SL=%.*f TP=%.*f (%s | Q=%.1f ADX=%.1f)",
                     dir == 1 ? "BUY" : "SELL", sym, ticket, vol, digits, cands[idx].entry,
                     digits, cands[idx].sl, digits, cands[idx].tp, cands[idx].pattern, cands[idx].score, cands[idx].m15_adx);
        }
      else
        {
         if(!MQLInfoInteger(MQL_TESTER)) GlobalVariableDel(bar_key);
         g_markets[i].status = "order error: " + g_trade.ResultRetcodeDescription();
         PrintFormat("Jarvis Scalper ORDER FAILED %s %s: %u (%s)",
                     dir == 1 ? "BUY" : "SELL", sym, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
        }
      ReleaseExecutionMutex(g_exec_mutex_key);
     }
  }

bool PortfolioRiskGatesPass(const string canonical, const string broker_sym, string &reason)
  {
   int own_open = 0;
   string ccy1 = "", ccy2 = "";
   GetSymbolCurrencies(canonical, ccy1, ccy2);
   int ccy1_count = 0, ccy2_count = 0;

   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      string psym = PositionGetString(POSITION_SYMBOL);
      if(psym == broker_sym) { reason = "position already open on symbol"; return false; }
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      own_open++;
      int midx = FindMarketIndexByBroker(psym);
      string pcanon = (midx >= 0) ? g_markets[midx].canonical : psym;
      string pc1 = "", pc2 = "";
      GetSymbolCurrencies(pcanon, pc1, pc2);
      if(ccy1 != "" && (pc1 == ccy1 || pc2 == ccy1)) ccy1_count++;
      if(ccy2 != "" && (pc1 == ccy2 || pc2 == ccy2)) ccy2_count++;
     }

   if(own_open >= InpMaxOpenPositions) { reason = "max open scalps reached"; return false; }
   if(ccy1_count >= InpMaxPerCurrency || ccy2_count >= InpMaxPerCurrency) { reason = "per-currency cap reached"; return false; }
   if(InpMaxScalpsPerDay > 0 && CountTodayScalps() >= InpMaxScalpsPerDay) { reason = StringFormat("daily scalp cap (%d) hit", InpMaxScalpsPerDay); return false; }
   if(InpMaxLossesPerDay > 0 && CountTodayTotalLosses() >= InpMaxLossesPerDay) { reason = StringFormat("daily loss lockout (%d losses)", InpMaxLossesPerDay); return false; }

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(balance <= 0.0 || equity <= 0.0) { reason = "invalid balance"; return false; }
   if(ClosedTradingPnl(StartOfDay()) <= -balance * (InpMaxDailyLossPercent / 100.0)) { reason = "daily loss limit hit"; return false; }
   if(ClosedTradingPnl(StartOfWeek()) <= -balance * (InpMaxWeeklyLossPercent / 100.0)) { reason = "weekly loss limit hit"; return false; }
   double peak = GlobalVariableGet(g_peak_equity_key);
   if(peak > 0.0 && equity <= peak * (1.0 - InpMaxDrawdownPercent / 100.0)) { reason = "peak equity drawdown limit"; return false; }
   return true;
  }

datetime StartOfDay()
  {
   MqlDateTime tm; TimeToStruct(TimeTradeServer(), tm);
   tm.hour = 0; tm.min = 0; tm.sec = 0;
   return StructToTime(tm);
  }

datetime StartOfWeek()
  {
   datetime today = StartOfDay();
   MqlDateTime tm; TimeToStruct(today, tm);
   return today - ((tm.day_of_week + 6) % 7) * 86400;
  }

double ClosedTradingPnl(const datetime since)
  {
   if(!HistorySelect(since, TimeTradeServer() + 60)) return 0.0;
   double result = 0.0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      long type = HistoryDealGetInteger(tk, DEAL_TYPE);
      if(type == DEAL_TYPE_BUY || type == DEAL_TYPE_SELL)
         result += HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
     }
   return result;
  }

int CountTodayScalps()
  {
   if(!HistorySelect(StartOfDay(), TimeTradeServer() + 60)) return 0;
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

int CountTodayTotalLosses()
  {
   if(!HistorySelect(StartOfDay(), TimeTradeServer() + 60)) return 0;
   double scratch = MathMax(5.0, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   int losses = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double net = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
      if(net < -scratch) losses++;
     }
   return losses;
  }

bool HasRecentSymbolLoss(const string sym, const int cooldown_minutes)
  {
   if(cooldown_minutes <= 0) return false;
   datetime now_srv = TimeTradeServer();
   if(!HistorySelect(now_srv - cooldown_minutes * 60, now_srv + 60)) return false;
   double scratch = MathMax(5.0, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != sym) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double net = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
      if(net < -scratch) return true;
     }
   return false;
  }

int CountTodaySymbolLosses(const string sym)
  {
   if(!HistorySelect(StartOfDay(), TimeTradeServer() + 60)) return 0;
   double scratch = MathMax(5.0, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   int losses = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != sym) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double net = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
      if(net < -scratch) losses++;
     }
   return losses;
  }

double CalculateRiskVolume(const string sym, const int dir, const double entry, const double sl)
  {
   double loss_per_lot = 0.0;
   ENUM_ORDER_TYPE otype = (dir == 1) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(OrderCalcProfit(otype, sym, 1.0, entry, sl, loss_per_lot))
      loss_per_lot = MathAbs(loss_per_lot);
   if(loss_per_lot <= 0.0)
     {
      double tsz = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tv  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
      if(tv <= 0.0) tv = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      if(tsz <= 0.0 || tv <= 0.0) return 0.0;
      loss_per_lot = (MathAbs(entry - sl) / tsz) * tv;
     }
   if(loss_per_lot <= 0.0) return 0.0;

   double equity    = AccountInfoDouble(ACCOUNT_EQUITY);
   double risk_cash = equity * (InpRiskPercent / 100.0);
   double raw_vol   = risk_cash / loss_per_lot;

   double margin_1lot = 0.0;
   if(OrderCalcMargin(otype, sym, 1.0, entry, margin_1lot) && margin_1lot > 0.0)
     {
      double max_margin_vol = (equity * 0.25) / margin_1lot;
      if(raw_vol > max_margin_vol) raw_vol = max_margin_vol;
     }

   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   if(step <= 0.0 || vmin <= 0.0 || vmax <= 0.0) return 0.0;

   double vol = MathFloor((raw_vol + 1e-12) / step) * step;
   if(vol < vmin) return 0.0;
   if(vol > vmax) vol = MathFloor(vmax / step) * step;

   int dec = 0;
   double sc = step;
   while(dec < 8 && MathAbs(sc - MathRound(sc)) > 1e-8) { sc *= 10.0; dec++; }
   return NormalizeDouble(vol, dec);
  }

void RenderDashboard()
  {
   string sess = "";
   IsInActiveSession(sess);
   string mode_str = ((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO) ? "DEMO" : "LIVE";
   int own_open = 0;
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk != 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic) own_open++;
     }

   string out = StringFormat("JARVIS SCALPER EA v2.00 | %s | %s | %s\n",
                             AccountInfoString(ACCOUNT_SERVER), mode_str,
                             !g_ctrl_master_on ? "PAUSED (DASHBOARD)" : (InpAutoTrade ? "AUTO-SCALP ON" : "SCAN ONLY"));
   if(g_multi_chart_warn)
      out += "WARNING: Duplicate JarvisScalperEA chart detected! Keep on ONE chart only.\n";
   out += StringFormat("Strategy: H1/M15/M5 Anti-Reversal -> M1 BOS + Sweep | Risk: %.2f%% | Open: %d/%d | Today: %d/%d\n",
                       InpRiskPercent, own_open, InpMaxOpenPositions, CountTodayScalps(), InpMaxScalpsPerDay);
   out += StringFormat("Session: %s | News: %s | Dashboard Bridge: %s\n",
                       sess, g_news_banner, g_ctrl_file_active ? "LIVE" : "default");
   out += "------------------------------------------------------------------\n";
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      string label = (g_markets[i].broker_symbol != "") ? g_markets[i].broker_symbol : g_markets[i].canonical;
      out += StringFormat("%-10s : %s\n", label, g_markets[i].status);
     }
   Comment(out);
  }
//+------------------------------------------------------------------+
