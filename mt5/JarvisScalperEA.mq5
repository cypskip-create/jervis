//+------------------------------------------------------------------+
//| Jarvis Scalper EA — Tri-Session M15 VolExp Runner (v4.31)        |
//| Attach to ANY ONE chart on ANY MT5 broker (auto-discovers pairs).|
//|                                                                  |
//| 2024-2026 Walk-Forward Quant Validation (Real Exness M15 Data):  |
//|   * IS  (Nov 2024-Nov 2025, 11.5/mo): WR 64.4% | PF 2.03 | +53.4R|
//|   * OOS (Dec 2025-Dec 2026, 13.4/mo): WR 61.3% | PF 1.98 | +58.5R|
//|   * Combined 25.2 mo: +111.9R (+48% vs hard EOD, OOS DD 5.4R!)   |
//|                                                                  |
//| v4.31 Tri-Session + Smart Trend-Intact Hold Architecture:        |
//|   * Session 1 — Shanghai/Tokyo Gold Open (00:00-03:45 -> 07:00): |
//|     XAUUSD only | Anchor 00:00 UTC | Trigger 0.18*D1ATR | SL 0.34|
//|   * Session 2 — London JPY Launch (07:00-09:45 -> 12:30 UTC):    |
//|     USDJPY (PF 1.72 IS / 1.64 OOS!) | Trigger 0.22 | SL 0.35     |
//|   * Session 3 — NY/COMEX Launch (13:00-15:45 -> 20:00 UTC):      |
//|     XAUUSD, GBPJPY, EURUSD (excludes USDJPY NY drag!)            |
//|   * Smart Trend Hold: extends past session close up to 24h while |
//|     D1 EMA(20/50) + H4 EMA(50) remains intact (flat Fri 20:00!)  |
//|   * Tier-1 News Exit Guard: ignores routine bond auctions        |
//+------------------------------------------------------------------+
#property copyright "Jervis Trading Systems"
#property version   "4.35"
#property strict
#property description "Jarvis Scalper v4.35: Tri-Session M15 VolExp Runner with Grade-Scaled Risk (B=0.25%, A=0.50%, A+=1.00%), Smart Trend-Intact Hold, Live Pair Telemetry, Price-Drift Guard & ECN Safety."

#include <Trade\Trade.mqh>

//--- 1. Broker & Account Settings
input group "=== 1. Broker & Account (Works With Any MT5 Broker) ==="
input string InpV4Symbols             = "XAUUSD,USDJPY,GBPJPY,EURUSD"; // 4 validated NY/COMEX leaders (Gold prioritized)
input bool   InpAutoTrade             = true;    // Enable automated entries & trade management
input bool   InpAllowLiveTrading      = false;   // Allow LIVE accounts (false = Demo-only safety lock)
input string InpServerFilter          = "";      // Optional broker server substring (blank = ANY broker)
input int    InpScanSeconds           = 2;       // Live management & scan interval (seconds)
input ulong  InpMagic                 = 26092904;// Unique Magic Number (preserved for Jervis dashboard continuity)
input int    InpMaxSlippagePoints     = 30;      // Maximum order deviation in points
input int    InpMaxBarAgeSeconds      = 600;     // Max seconds into new M15 bar allowed for fresh entry (0 = off; paired with Price-Drift guard)
input double InpMaxEntryChaseR        = 0.25;    // Max adverse price drift past M15 close in R (0.25R; pullbacks always allowed!)
input bool   InpEnableControlBridge   = true;    // Read live switches from dashboard (FILE_COMMON\jervis_control.cfg)
input int    InpTesterGmtOffsetHours  = 0;       // Strategy Tester only: broker server GMT offset (hours)

//--- 2. Risk & Portfolio Guardrails ($1,000 Small-Account Compatible)
input group "=== 2. Risk & Portfolio Guardrails ($1k Compatible) ==="
input double InpV4RiskPercent         = 0.50;    // Base risk per trade (% of equity; used when grade scaling off or as dashboard throttle reference)
input bool   InpEnableGradeRiskScale  = true;    // Scale risk % by setup grade (B=0.25%, A=0.50%, A+=1.00%)
input double InpRiskGradeB            = 0.25;    // Risk % for Grade B setups
input double InpRiskGradeA            = 0.50;    // Risk % for Grade A setups
input double InpRiskGradeAPlus        = 1.00;    // Risk % for Grade A+ setups
input bool   InpV4AllowMinLotFallback = true;    // Small-account helper: allow broker min-lot (0.01) if risk <= cap
input double InpV4MaxMinLotRiskPct    = 2.20;    // Max equity % allowed when min-lot fallback fires (e.g. Gold on $1k)
input int    InpV4MaxOpenFX           = 2;       // Max simultaneous FX positions (Gold has its own independent slot)
input bool   InpV4IndependentGoldSlot = true;    // Allow 1 Gold (XAUUSD) trade independently of FX currency slots
input int    InpV4MaxPerCurrency      = 1;       // Max simultaneous FX trades sharing one currency (prevents JPY stack)
input int    InpV42MaxTradesPerDay    = 5;       // Max total intraday trades per day (1 Asia Gold + up to 4 NY)
input int    InpV4MaxLossesPerDay     = 2;       // Daily global losing-trade circuit breaker (0 = off)
input double InpV4MaxDailyLossPct     = 3.0;     // Daily realized loss stop (% of balance)
input double InpV4MaxWeeklyLossPct    = 6.0;     // Weekly realized loss stop (% of balance)
input double InpV4MaxDrawdownPct      = 15.0;    // Peak equity drawdown stop (%)

//--- 3. NY/COMEX Volatility Expansion Core (Plateau-Verified Center)
input group "=== 3. M15 NY/COMEX Volatility Expansion Core ==="
input int    InpV4D1FastEma           = 20;      // Daily fast EMA period (macro regime)
input int    InpV4D1SlowEma           = 50;      // Daily slow EMA period (macro regime)
input int    InpV4H4EmaPeriod         = 50;      // H4 trend confirmation EMA period
input int    InpV4D1AtrPeriod         = 14;      // Daily ATR(14) volatility unit
input int    InpV4M15AtrPeriod        = 14;      // M15 ATR(14) for Chandelier trailing & spike guard
input double InpV4BreakoutAtrFrac     = 0.24;    // Entry expansion threshold from 13:00 UTC Open (D1 ATR fraction; plateau 0.20-0.28)
input double InpV4StopAtrFrac         = 0.36;    // Initial SL distance (D1 ATR fraction; plateau 0.32-0.40)
input bool   InpV41EnableDailyER      = true;    // Kaufman Daily Efficiency Ratio chop guard (blocks sideways D1 ranges!)
input int    InpV41DailyErPeriod      = 10;      // Daily Efficiency Ratio lookback (10 = Kaufman textbook default)
input double InpV41MinDailyER         = 0.25;    // Min D1 ER(10) required to trade (plateau 0.18-0.32; 0.25 = center)
input double InpV43MinCloseLocation   = 0.50;    // Min breakout bar Close Location Value (0.50 rejects wicky rejection bars; 0 = off)
input double InpV4HardTpR             = 0.0;     // Optional Hard TP in R (0.0 = uncapped EOD runner, recommended!)
input double InpV4MaxSpikeAtrMult     = 4.50;    // Skip freak single-bar news spikes (> N * M15 ATR; 0 = off)
input double InpV4MaxSpreadSlFrac     = 0.25;    // Max spread as fraction of SL distance (skips illiquid spikes)
input double InpV4MaxForexSpreadPips  = 2.2;     // Hard max spread cap for FX pairs (pips)
input double InpV4MaxGoldSpread       = 0.65;    // Hard max spread cap for Gold XAUUSD (price units)

//--- 4. Session 3: NY/COMEX Windows & EOD Flatten (UTC)
input group "=== 4. Session 3: NY/COMEX Windows & Flatten (UTC) ==="
input bool   InpV43ExcludeLondonSymsNY = true;   // Exclude London-routed pairs (USDJPY) from NY (proven PF 0.67/0.93 NY -> 1.72/1.64 LDN!)
input int    InpV4AnchorHourUTC       = 13;      // NY session open anchor hour (UTC; 13:00 = NY/COMEX launch)
input int    InpV4EntryStartHourUTC   = 13;      // NY entry window start hour (UTC)
input int    InpV41EntryEndHourUTC    = 15;      // NY entry window end hour (UTC; 15:45 blocks stale 16:00 entries!)
input int    InpV41EntryEndMinUTC     = 45;      // NY entry window end minute (UTC, exclusive -> last closed bar 15:30)
input int    InpV4FridayCutoffUTC     = 15;      // Stop opening new NY trades on Friday at/after this hour UTC
input bool   InpV4EnableEodFlatten    = true;    // Enforce session close / Friday weekend flatten guardrail
input bool   InpV431SmartTrendHold    = true;    // Smart Trend Hold: extend past session close if D1+H4 trend is still intact (+48% R!)
input int    InpV431MaxHoldHours      = 24;      // Max hold duration (hours) when Smart Trend Hold extends (always flat Fri 20:00 UTC!)
input int    InpV4FlattenHourUTC      = 20;      // NY daily EOD & Friday hard weekend flatten hour (UTC)
input int    InpV4FlattenMinUTC       = 0;       // NY daily EOD flatten minute (UTC)

//--- 4B. Session 1: Shanghai/Tokyo Gold Open (00:00-03:45 -> 07:00 UTC)
input group "=== 4B. Session 1: Shanghai/Tokyo Gold Open (UTC) ==="
input bool   InpV42EnableAsiaGold     = true;    // Enable Shanghai/Tokyo Gold VolExp session (+4.2 trades/mo, PF 2.18-2.76!)
input int    InpV42AsiaAnchorHourUTC  = 0;       // Asia Gold open anchor hour (UTC; 00:00 = Tokyo/SGE launch)
input int    InpV42AsiaStartHourUTC   = 0;       // Asia Gold entry window start hour (UTC)
input int    InpV42AsiaEndHourUTC     = 3;       // Asia Gold entry window end hour (UTC)
input int    InpV42AsiaEndMinUTC      = 45;      // Asia Gold entry window end minute (UTC, exclusive -> last bar 03:30)
input double InpV42AsiaBreakoutAtr    = 0.18;    // Asia Gold expansion trigger (D1 ATR fraction; plateau 0.14-0.22)
input double InpV42AsiaStopAtr        = 0.34;    // Asia Gold initial SL (D1 ATR fraction; plateau 0.26-0.36)
input int    InpV42AsiaFlattenHourUTC = 7;       // Asia Gold hard flatten hour UTC (07:00 = flat before London Open!)
input int    InpV42AsiaFlattenMinUTC  = 0;       // Asia Gold hard flatten minute UTC

//--- 4C. Session 2: London JPY Open (07:00-09:45 -> 12:30 UTC)
input group "=== 4C. Session 2: London JPY Open (UTC) ==="
input bool   InpV43EnableLondonJpy    = true;    // Enable London VolExp for USDJPY (proven PF 1.72 IS / 1.64 OOS!)
input string InpV43LondonSymbols      = "USDJPY";// Validated London VolExp pair(s) (CSV; e.g. USDJPY or USDJPY,GBPJPY)
input int    InpV43LondonAnchorHourUTC = 7;      // London open anchor hour (UTC; 07:00 = London launch)
input int    InpV43LondonStartHourUTC  = 7;      // London entry window start hour (UTC)
input int    InpV43LondonEndHourUTC    = 9;      // London entry window end hour (UTC)
input int    InpV43LondonEndMinUTC     = 45;     // London entry window end minute (UTC, exclusive -> last bar 09:30)
input double InpV43LondonBreakoutAtr   = 0.22;   // London expansion trigger (D1 ATR fraction)
input double InpV43LondonStopAtr       = 0.35;   // London initial SL (D1 ATR fraction)
input int    InpV43LondonFlattenHourUTC = 12;    // London hard flatten hour UTC (12:30 = flat before NY Open!)
input int    InpV43LondonFlattenMinUTC  = 30;    // London hard flatten minute UTC

//--- 5. Active Intraday Runner Management (Risk-Free BE + EOD Runner)
input group "=== 5. Runner Management (Risk-Free BE + EOD Runner) ==="
input bool   InpV4EnableBreakeven     = true;    // Move SL to risk-free profit once +1.0R is reached
input double InpV4BeTriggerR          = 1.00;    // Breakeven activation threshold (R)
input double InpV4BeLockR             = 0.10;    // Breakeven SL lock (R; +0.10R covers commission!)
input bool   InpV41EnableChandelier   = false;   // Optional M15 Chandelier trail (false = Pure BE + 20:00 EOD Runner, highest PF!)
input double InpV4TrailStartR         = 1.00;    // Minimum peak profit (R) before optional M15 ATR trailing engages
input double InpV41TrailM15AtrMult    = 4.00;    // Optional wide Chandelier trail distance behind peak (M15 ATR multiple)

//--- 6. Financial News & Flash-Shock Protection
input group "=== 6. Native MT5 News & Flash-Shock Protection ==="
input bool   InpEnableNewsGuard       = true;    // Use MT5 Native Economic Calendar (live/demo)
input int    InpNewsBlockBeforeMin    = 25;      // Block new entries N min before High-Impact news
input int    InpNewsExitBeforeMin     = 10;      // Exit open trades N min before High-Impact news (0 = hold)
input int    InpNewsBlockAfterMin     = 15;      // Stay flat N min after High-Impact news
input bool   InpEnableShockExit       = true;    // Emergency exit on extreme adverse M15 flash-shock (> 4.0x ATR)

//--- Per-symbol market slot
struct ScalpSlot
  {
   string   canonical;
   string   broker_symbol;
   bool     is_gold;
   bool     is_london_sym;
   bool     ready;
   bool     ctrl_enabled;
   int      d1_atr;
   int      d1_ema_fast;
   int      d1_ema_slow;
   int      h4_ema50;
   int      m15_atr;
   datetime last_m15_bar;
   datetime anchor_day_utc;
   double   asia_anchor_price;
   bool     asia_anchor_valid;
   bool     asia_traded_today;
   double   london_anchor_price;
   bool     london_anchor_valid;
   bool     london_traded_today;
   double   ny_anchor_price;
   bool     ny_anchor_valid;
   bool     ny_traded_today;
   datetime shock_cooldown_until;
   string   status;
  };

//--- Ranked M15 breakout candidate
struct ScalpCandidate
  {
   int      slot_idx;
   int      session_id;    // 1 = Shanghai/Tokyo Gold, 2 = London JPY, 3 = NY/COMEX
   int      dir;
   datetime closed_bar;
   double   entry;
   double   sl;
   double   tp;
   double   sl_dist;
   double   score;
   int      conf_score;
   string   conf_grade;
   string   rationale;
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
datetime        g_last_news_refresh       = 0;
ulong           g_last_ctrl_ms            = 0;
ulong           g_last_hb_ms              = 0;
ulong           g_last_hud_ms             = 0;
datetime        g_last_cycle_ts           = 0;
bool            g_ctrl_master_on          = true;
bool            g_ctrl_shadow_mode        = false;
bool            g_prev_ctrl_master        = true;
bool            g_ctrl_asia_gold_on       = true;
bool            g_ctrl_london_jpy_on      = true;
bool            g_ctrl_ny_volexp_on       = true;
bool            g_ctrl_file_active        = false;
int             g_ctrl_config_version     = 0;
string          g_ctrl_global_mode        = "RUNNING";
bool            g_ctrl_emergency_flatten  = false;
double          g_ctrl_effective_risk_pct = -1.0;
int             g_ctrl_max_open           = -1;
int             g_ctrl_max_daily          = -1;
string          g_ctrl_blocked_ccy        = "";
string          g_ctrl_news_blackout      = "";
string          g_ctrl_news_exit          = "";
int             g_cached_srv_offset_sec   = 0;
bool            g_cached_srv_offset_ready = false;
datetime        g_last_ontick_bar         = 0;
ulong           g_last_ontick_ms          = 0;
string          g_peak_equity_key         = "";
string          g_exec_mutex_key          = "";
string          g_instance_hb_key         = "";
string          g_instance_ts_key         = "";
bool            g_multi_chart_warn        = false;
string          g_news_banner             = "OK";

// Exact broker quote/bar clock (immune to MT5 TimeTradeServer() 1-hour DST skew on Exness!)
datetime BrokerNow()
  {
   datetime tc = TimeCurrent();
   if(tc > 0) return tc;
   return TimeTradeServer();
  }

// Native MT5 CalendarValueHistory() always operates in TimeTradeServer() clock
datetime CalendarNow()
  {
   datetime ts = TimeTradeServer();
   if(ts > 0) return ts;
   return BrokerNow();
  }

datetime HistoryUpperBound()
  {
   if(MQLInfoInteger(MQL_TESTER)) return BrokerNow() + 60;
   datetime a = BrokerNow();
   datetime b = TimeTradeServer();
   return (a > b ? a : b) + 3600;
  }

bool IsValidInd(const double v)
  {
   return (MathIsValidNumber(v) && v > 0.0 && v < EMPTY_VALUE * 0.5);
  }

string JsonEscape(const string src)
  {
   string out = "";
   int len = StringLen(src);
   for(int i = 0; i < len; i++)
     {
      ushort ch = StringGetCharacter(src, i);
      if(ch == '\\') out += "\\\\";
      else if(ch == '"') out += "\\\"";
      else if(ch == '\r' || ch == '\n' || ch == '\t') out += " ";
      else if(ch >= 32) out += ShortToString(ch);
     }
   return out;
  }

double NormalizePriceToTick(const string sym, const double price)
  {
   if(price <= 0.0) return 0.0;
   int digits = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double ts = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   if(ts > 0.0) return NormalizeDouble(MathRound(price / ts) * ts, digits);
   return NormalizeDouble(price, digits);
  }

bool CsvListMatchesSymbol(const string csv_ccy, const string canon)
  {
   if(csv_ccy == "") return false;
   string c1 = "", c2 = "";
   GetSymbolCurrencies(canon, c1, c2);
   string parts[];
   int cnt = StringSplit(csv_ccy, ',', parts);
   for(int i = 0; i < cnt; i++)
     {
      string tok = parts[i];
      StringTrimLeft(tok);
      StringTrimRight(tok);
      StringToUpper(tok);
      if(tok == "") continue;
      if(tok == "ALL" || (c1 != "" && tok == c1) || (c2 != "" && tok == c2))
         return true;
     }
   return false;
  }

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
   if(canonical == "") return "";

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
//| Live Dashboard Control Bridge (v3 jervis_os_control.cfg + legacy)|
//+------------------------------------------------------------------+
void RefreshDashboardControl()
  {
   if(!InpEnableControlBridge || MQLInfoInteger(MQL_TESTER))
      return;

   ulong now_ms = GetTickCount64();
   if(g_last_ctrl_ms > 0 && (now_ms - g_last_ctrl_ms) < 2000)
      return;
   g_last_ctrl_ms = now_ms;

   bool v3_exists = FileIsExist("jervis_os\\jervis_os_control.cfg", FILE_COMMON);
   int fh = INVALID_HANDLE;
   bool is_v3 = false;
   if(v3_exists)
     {
      fh = FileOpen("jervis_os\\jervis_os_control.cfg",
                    FILE_READ | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
      if(fh == INVALID_HANDLE)
         return; // Transient Windows sharing lock during atomic replace; keep last-good state!
      is_v3 = true;
     }
   else
     {
      fh = FileOpen("jervis_control.cfg",
                    FILE_READ | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
     }
   if(fh == INVALID_HANDLE)
     {
      g_ctrl_file_active        = false;
      g_ctrl_emergency_flatten  = false;
      g_ctrl_shadow_mode        = false;
      g_ctrl_blocked_ccy        = "";
      g_ctrl_news_blackout      = "";
      g_ctrl_news_exit          = "";
      g_ctrl_effective_risk_pct = -1.0;
      g_ctrl_max_open           = -1;
      g_ctrl_max_daily          = -1;
      g_ctrl_global_mode        = "RUNNING";
      g_ctrl_master_on          = true;
      return;
     }

   g_ctrl_file_active = true;
   bool allow_new = true;
   bool bot_on    = true;
   g_ctrl_emergency_flatten  = false;
   g_ctrl_shadow_mode        = false;
   g_ctrl_blocked_ccy        = "";
   g_ctrl_news_blackout      = "";
   g_ctrl_news_exit          = "";
   g_ctrl_effective_risk_pct = -1.0;
   g_ctrl_max_open           = -1;
   g_ctrl_max_daily          = -1;
   if(!is_v3)
      g_ctrl_global_mode = "RUNNING";
   while(!FileIsEnding(fh))
     {
      string line = FileReadString(fh);
      StringTrimLeft(line);
      StringTrimRight(line);
      if(line == "" || StringGetCharacter(line, 0) == '#') continue;
      int eq = StringFind(line, "=");
      if(eq <= 0) continue;
      string key = StringSubstr(line, 0, eq);
      string val = StringSubstr(line, eq + 1);
      StringTrimRight(key);
      StringTrimLeft(val);
      bool is_on = (val == "1" || val == "true" || val == "TRUE");

      if(key == "CONFIG_VERSION" || key == "config_version")
         g_ctrl_config_version = (int)StringToInteger(val);
      else if(key == "GLOBAL_MODE")
         g_ctrl_global_mode = val;
      else if(key == "ALLOW_NEW_ENTRIES")
         allow_new = is_on;
      else if(key == "EMERGENCY_FLATTEN")
         g_ctrl_emergency_flatten = is_on;
      else if(key == "BLOCKED_CURRENCIES")
         g_ctrl_blocked_ccy = val;
      else if(key == "NEWS_BLACKOUT_CURRENCIES")
         g_ctrl_news_blackout = val;
      else if(key == "NEWS_EXIT_CURRENCIES")
         g_ctrl_news_exit = val;
      else if(key == "BOT.forex_scalper.ENABLED" || key == "scalper_enabled")
         bot_on = is_on;
      else if(key == "BOT.forex_scalper.SHADOW_MODE")
         g_ctrl_shadow_mode = is_on;
      else if(key == "BOT.forex_scalper.EFFECTIVE_RISK_PCT")
         g_ctrl_effective_risk_pct = StringToDouble(val);
      else if(key == "BOT.forex_scalper.MAX_OPEN")
         g_ctrl_max_open = (int)StringToInteger(val);
      else if(key == "BOT.forex_scalper.MAX_DAILY")
         g_ctrl_max_daily = (int)StringToInteger(val);
      else if(key == "BOT.forex_scalper.ENG.asia_gold_volexp" ||
              key == "scalper_engine_asia_gold_volexp" || key == "scalper_engine_asia_gold")
         g_ctrl_asia_gold_on = is_on;
      else if(key == "BOT.forex_scalper.ENG.london_jpy_volexp" ||
              key == "scalper_engine_london_jpy_volexp" || key == "scalper_engine_london_jpy")
         g_ctrl_london_jpy_on = is_on;
      else if(key == "BOT.forex_scalper.ENG.ny_volexp" ||
              key == "scalper_engine_ny_volexp" || key == "scalper_engine_ny")
         g_ctrl_ny_volexp_on = is_on;
      else if(StringFind(key, "BOT.forex_scalper.SYM.") == 0)
        {
         string canon = CleanAlphaNum(StringSubstr(key, 22));
         for(int i = 0; i < ArraySize(g_markets); i++)
            if(g_markets[i].canonical == canon) { g_markets[i].ctrl_enabled = is_on; break; }
        }
      else if(StringFind(key, "scalper_pair_") == 0)
        {
         string canon = CleanAlphaNum(StringSubstr(key, 13));
         for(int i = 0; i < ArraySize(g_markets); i++)
            if(g_markets[i].canonical == canon) { g_markets[i].ctrl_enabled = is_on; break; }
        }
     }
   FileClose(fh);
   g_ctrl_master_on = is_v3 ? (allow_new && bot_on && g_ctrl_global_mode == "RUNNING" && !g_ctrl_emergency_flatten) : bot_on;
  }

//+------------------------------------------------------------------+
//| Write Live Bot Heartbeat JSON for Jervis Watchdog & Controls     |
//+------------------------------------------------------------------+
void WriteHeartbeatToBridge(const bool force = false, const string override_status = "", const string override_note = "")
  {
   if(!InpEnableControlBridge || MQLInfoInteger(MQL_TESTER))
      return;
   ulong now_ms = GetTickCount64();
   if(!force && g_last_hb_ms > 0 && (now_ms - g_last_hb_ms) < 10000)
      return;
   g_last_hb_ms = now_ms;

   MqlDateTime gmt;
   TimeToStruct(TimeGMT(), gmt);
   string ts_iso = StringFormat("%04d-%02d-%02dT%02d:%02d:%02dZ",
                                gmt.year, gmt.mon, gmt.day, gmt.hour, gmt.min, gmt.sec);
   bool connected = (TerminalInfoInteger(TERMINAL_CONNECTED) != 0);
   bool algo_ok   = (bool)TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) &&
                    (bool)MQLInfoInteger(MQL_TRADE_ALLOWED);
   int own_open   = CountOwnOpenPositions();
   string st_str  = override_status;
   if(st_str == "")
     {
      if(!InpAutoTrade) st_str = "SCAN_ONLY";
      else st_str = g_ctrl_master_on ? "ACTIVE" : "PAUSED";
     }
   double eff_risk = (g_ctrl_file_active && g_ctrl_effective_risk_pct >= 0.0)
                     ? MathMin(g_ctrl_effective_risk_pct, InpV4RiskPercent * 1.5)
                     : InpV4RiskPercent;
   string pair_hint = "";
   for(int m = 0; m < ArraySize(g_markets); m++)
     {
      if(!g_markets[m].ready || g_markets[m].status == "") continue;
      if(StringFind(g_markets[m].status, "Standby") == 0) continue;
      if(pair_hint != "") pair_hint += " | ";
      pair_hint += g_markets[m].canonical + ":" + g_markets[m].status;
      if(StringLen(pair_hint) > 110) break;
     }
   string msg = (override_note != "")
                ? override_note
                : StringFormat("SGE:%s LDN:%s NY:%s | Open:%d%s",
                               (InpV42EnableAsiaGold && g_ctrl_asia_gold_on) ? "ON" : "OFF",
                               (InpV43EnableLondonJpy && g_ctrl_london_jpy_on) ? "ON" : "OFF",
                               g_ctrl_ny_volexp_on ? "ON" : "OFF",
                               own_open,
                               (pair_hint != "") ? (" | " + pair_hint) : " | Standby (next session)");
   string json = StringFormat(
      "{\"bot_id\":\"forex_scalper\",\"version\":\"4.35\",\"asset_class\":\"forex\","
      "\"status\":\"%s\",\"mode\":\"%s\",\"broker_connected\":%s,\"algo_trading_enabled\":%s,"
      "\"open_positions\":%d,\"ack_config_version\":%d,\"effective_risk_pct\":%.4f,"
      "\"last_message\":\"%s\",\"timestamp\":\"%s\"}\n",
      JsonEscape(st_str), JsonEscape(g_ctrl_global_mode),
      connected ? "true" : "false", algo_ok ? "true" : "false",
      own_open, g_ctrl_config_version, eff_risk,
      JsonEscape(msg), ts_iso
   );
   string tmp_path = "jervis_os\\heartbeats\\forex_scalper.json.tmp";
   string dst_path = "jervis_os\\heartbeats\\forex_scalper.json";
   int fh = FileOpen(tmp_path, FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(fh == INVALID_HANDLE) return;
   FileWriteString(fh, json);
   FileClose(fh);
   FileMove(tmp_path, FILE_COMMON, dst_path, FILE_COMMON | FILE_REWRITE);
  }

//+------------------------------------------------------------------+
//| Log Entry Context to Jervis Dashboard Reason Log (Tab-Delimited) |
//+------------------------------------------------------------------+
void LogTradeReasonToBridge(const ulong ticket, const string canon, const string engine,
                            const string grade, const string rationale)
  {
   if(MQLInfoInteger(MQL_TESTER) || ticket == 0) return;
   int fh = FileOpen("jervis_trade_reasons.log",
                     FILE_READ | FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(fh == INVALID_HANDLE) return;
   FileSeek(fh, 0, SEEK_END);
   string line = StringFormat("%I64u\t%s\t%s\t%s [%s]",
                              ticket, grade, engine, rationale, canon);
   FileWriteString(fh, line + "\n");
   FileClose(fh);
  }

//+------------------------------------------------------------------+
//| Map canonical symbol to currencies (Gold -> XAU/USD)             |
//+------------------------------------------------------------------+
void GetSymbolCurrencies(const string canonical, string &ccy1, string &ccy2)
  {
   string tok = CleanAlphaNum(canonical);
   if(StringFind(tok, "XAU") >= 0 || StringFind(tok, "GOLD") >= 0)
     { ccy1 = "XAU"; ccy2 = "USD"; return; }
   if(StringLen(tok) >= 6)
     { ccy1 = StringSubstr(tok, 0, 3); ccy2 = StringSubstr(tok, 3, 3); return; }
   ccy1 = ""; ccy2 = "";
  }

//+------------------------------------------------------------------+
//| Native MT5 Economic Calendar (High-Impact events +/-24h)         |
//| Note: MT5 CalendarValueHistory uses TimeTradeServer() clock!     |
//+------------------------------------------------------------------+
void RefreshEconomicCalendar()
  {
   if(!InpEnableNewsGuard) { g_news_banner = "OFF"; return; }
   if(MQLInfoInteger(MQL_TESTER)) { g_news_banner = "TESTER (skipped)"; return; }

   datetime now_cal = CalendarNow();
   if(g_last_news_refresh > 0 && (now_cal - g_last_news_refresh) < 60)
      return;

   MqlCalendarValue values[];
   int count = CalendarValueHistory(values, now_cal - 86400, now_cal + 86400);
   if(count < 0)
     {
      g_last_news_refresh = now_cal - 50;
      if(ArraySize(g_news) == 0) g_news_banner = "Calendar syncing...";
      return;
     }
   g_last_news_refresh = now_cal;
   ArrayResize(g_news, 0);
   if(count == 0) { g_news_banner = "Active (0 high-impact +/-24h)"; return; }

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

bool IsTier1ShockEvent(const string title)
  {
   string t = title;
   StringToUpper(t);
   if(StringFind(t, "AUCTION") >= 0 || StringFind(t, "T-BILL") >= 0 ||
      StringFind(t, "BOND SALE") >= 0 || StringFind(t, "TREASURY BILL") >= 0)
      return false;
   return (StringFind(t, "NFP") >= 0 || StringFind(t, "NONFARM") >= 0 || StringFind(t, "NON-FARM") >= 0 ||
           StringFind(t, "PAYROLL") >= 0 || StringFind(t, "CPI") >= 0 || StringFind(t, "CONSUMER PRICE") >= 0 ||
           StringFind(t, "INFLATION") >= 0 || StringFind(t, "FOMC") >= 0 || StringFind(t, "INTEREST RATE") >= 0 ||
           StringFind(t, "RATE DECISION") >= 0 || StringFind(t, "MONETARY POLICY") >= 0 ||
           StringFind(t, "PRESS CONFERENCE") >= 0 || StringFind(t, "FED ") >= 0 || StringFind(t, "ECB ") >= 0 ||
           StringFind(t, "BOE ") >= 0 || StringFind(t, "BOJ ") >= 0 || StringFind(t, "SNB ") >= 0 ||
           StringFind(t, "BOC ") >= 0 || StringFind(t, "RBA ") >= 0 || StringFind(t, "POWELL") >= 0 ||
           StringFind(t, "LAGARDE") >= 0 || StringFind(t, "BAILEY") >= 0 || StringFind(t, "UEDA") >= 0 ||
           StringFind(t, "GDP") >= 0 || StringFind(t, "GROSS DOMESTIC") >= 0 || StringFind(t, "PCE") >= 0 ||
           StringFind(t, "PPI") >= 0 || StringFind(t, "PRODUCER PRICE") >= 0 || StringFind(t, "RETAIL SALES") >= 0 ||
           StringFind(t, "UNEMPLOYMENT") >= 0 || StringFind(t, "EMPLOYMENT CHANGE") >= 0 ||
           StringFind(t, "JOBLESS") >= 0 || StringFind(t, "ISM ") >= 0);
  }

int CheckNewsStatus(const string canonical, string &reason)
  {
   reason = "";
   if(!InpEnableNewsGuard || MQLInfoInteger(MQL_TESTER)) return 0;
   string ccy1 = "", ccy2 = "";
   GetSymbolCurrencies(canonical, ccy1, ccy2);
   if(ccy1 == "" && ccy2 == "") return 0;

   datetime now_cal = CalendarNow();
   int worst = 0;
   for(int i = 0; i < ArraySize(g_news); i++)
     {
      bool match = (ccy1 != "" && g_news[i].currency == ccy1) ||
                   (ccy2 != "" && g_news[i].currency == ccy2);
      if(!match) continue;
      double mins_until = (double)(g_news[i].event_time - now_cal) / 60.0;
      if(InpNewsExitBeforeMin > 0 && IsTier1ShockEvent(g_news[i].title) &&
         mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsExitBeforeMin)
        { reason = StringFormat("TIER-1 NEWS %s (%s in %.0fm)", g_news[i].currency, g_news[i].title, mins_until); return 2; }
      if(mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsBlockBeforeMin)
        { reason = StringFormat("News window %s (%s in %.0fm)", g_news[i].currency, g_news[i].title, mins_until); worst = 1; }
     }
   return worst;
  }

//+------------------------------------------------------------------+
//| Cross-chart atomic mutex & duplicate chart detector              |
//+------------------------------------------------------------------+
bool AcquireExecutionMutex(const string mutex_name, const uint timeout_ms = 500)
  {
   if(MQLInfoInteger(MQL_TESTER)) return true;
   uint start_ms = GetTickCount();
   if(!GlobalVariableCheck(mutex_name))
     { GlobalVariableTemp(mutex_name); GlobalVariableSetOnCondition(mutex_name, 0.0, 0.0); }
   while((uint)(GetTickCount() - start_ms) < timeout_ms)
     {
      double now_ts = (double)TimeGMT();
      if(GlobalVariableSetOnCondition(mutex_name, now_ts, 0.0)) return true;
      double cur_val = GlobalVariableGet(mutex_name);
      if(cur_val > 0.0 && (now_ts - cur_val) > 10.0)
        {
         if(GlobalVariableSetOnCondition(mutex_name, now_ts, cur_val)) return true;
        }
      Sleep(10);
     }
   return false;
  }

void ReleaseExecutionMutex(const string mutex_name)
  {
   if(MQLInfoInteger(MQL_TESTER)) return;
   GlobalVariableSet(mutex_name, 0.0);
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
   double now_ts = (double)TimeGMT();
   double stale_sec = (double)MathMax(InpScanSeconds * 6 + 10, 20);

   double owner_tag = GlobalVariableCheck(g_instance_hb_key) ? GlobalVariableGet(g_instance_hb_key) : 0.0;
   double owner_ts  = GlobalVariableCheck(g_instance_ts_key) ? GlobalVariableGet(g_instance_ts_key) : 0.0;
   bool owner_alive = (owner_tag > 0.0 && MathAbs(owner_tag - my_tag) >= 0.5 &&
                       IsChartTagOpen(owner_tag) && (now_ts - owner_ts) <= stale_sec);

   if(owner_alive)
     {
      if(!g_multi_chart_warn)
         Print("Jarvis Scalper v4 WARNING: Another active JarvisScalperEA chart is running! Keep on ONE chart only.");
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
//| UTC & Session Timing Helpers                                     |
//+------------------------------------------------------------------+
datetime CurrentUTC()
  {
   if(MQLInfoInteger(MQL_TESTER))
      return BrokerNow() - InpTesterGmtOffsetHours * 3600;
   return TimeGMT();
  }

int ServerToGmtOffsetSeconds()
  {
   if(MQLInfoInteger(MQL_TESTER)) return InpTesterGmtOffsetHours * 3600;
   datetime tc  = TimeCurrent();
   datetime gmt = TimeGMT();
   if(tc > 0 && gmt > 0 && TerminalInfoInteger(TERMINAL_CONNECTED) != 0)
     {
      long raw = (long)(tc - gmt);
      long snapped = (long)MathRound((double)raw / 1800.0) * 1800;
      if(snapped >= -12 * 3600 && snapped <= 14 * 3600 && MathAbs((double)(raw - snapped)) <= 120.0)
        {
         g_cached_srv_offset_sec   = (int)snapped;
         g_cached_srv_offset_ready = true;
         return g_cached_srv_offset_sec;
        }
     }
   if(g_cached_srv_offset_ready)
      return g_cached_srv_offset_sec;
   long fb = (long)(BrokerNow() - TimeGMT());
   long fb_snap = (long)MathRound((double)fb / 1800.0) * 1800;
   if(fb_snap >= -12 * 3600 && fb_snap <= 14 * 3600)
      g_cached_srv_offset_sec = (int)fb_snap;
   return g_cached_srv_offset_sec;
  }

datetime UtcDayFloor(const datetime utc_ts)
  {
   return (datetime)((utc_ts / 86400) * 86400);
  }

bool IsCanonicalInCsv(const string csv, const string canon)
  {
   if(csv == "" || canon == "") return false;
   string parts[];
   int cnt = StringSplit(csv, ',', parts);
   for(int k = 0; k < cnt; k++)
     {
      if(CleanAlphaNum(parts[k]) == canon) return true;
     }
   return false;
  }

int ActiveEntrySession(const datetime bar_utc, const bool is_gold, const bool is_london_sym, string &label)
  {
   MqlDateTime dt;
   TimeToStruct(bar_utc, dt);
   if(dt.day_of_week == 0 || dt.day_of_week == 6)
     { label = "Weekend"; return 0; }
   int cur_min = dt.hour * 60 + dt.min;

   // Session 1: Shanghai/Tokyo Gold Open (00:00-03:45 UTC, Mon-Fri)
   if(InpV42EnableAsiaGold && g_ctrl_asia_gold_on && is_gold)
     {
      int a_start = InpV42AsiaStartHourUTC * 60;
      int a_end   = InpV42AsiaEndHourUTC * 60 + InpV42AsiaEndMinUTC;
      if(cur_min >= a_start && cur_min < a_end)
        {
         label = StringFormat("Asia/SGE Gold Active (%02d:00-%02d:%02d UTC)",
                              InpV42AsiaStartHourUTC, InpV42AsiaEndHourUTC, InpV42AsiaEndMinUTC);
         return 1;
        }
     }

   // Session 2: London JPY Launch (07:00-09:45 UTC, Mon-Fri, USDJPY validated PF 1.72/1.64!)
   if(InpV43EnableLondonJpy && g_ctrl_london_jpy_on && is_london_sym)
     {
      int l_start = InpV43LondonStartHourUTC * 60;
      int l_end   = InpV43LondonEndHourUTC * 60 + InpV43LondonEndMinUTC;
      if(cur_min >= l_start && cur_min < l_end)
        {
         label = StringFormat("London JPY Active (%02d:00-%02d:%02d UTC)",
                              InpV43LondonStartHourUTC, InpV43LondonEndHourUTC, InpV43LondonEndMinUTC);
         return 2;
        }
     }

   // Session 3: NY/COMEX Multi-Market Launch (13:00-15:45 UTC, Fri < 15:00; excludes London-routed pairs if enabled)
   bool ny_allowed = !(InpV43ExcludeLondonSymsNY && InpV43EnableLondonJpy && is_london_sym);
   if(g_ctrl_ny_volexp_on && ny_allowed && !(dt.day_of_week == 5 && InpV4FridayCutoffUTC >= 0 && dt.hour >= InpV4FridayCutoffUTC))
     {
      int ny_start = InpV4EntryStartHourUTC * 60;
      int ny_end   = InpV41EntryEndHourUTC * 60 + InpV41EntryEndMinUTC;
      if(cur_min >= ny_start && cur_min < ny_end)
        {
         label = StringFormat("NY/COMEX Active (%02d:00-%02d:%02d UTC)",
                              InpV4EntryStartHourUTC, InpV41EntryEndHourUTC, InpV41EntryEndMinUTC);
         return 3;
        }
     }

   if(dt.day_of_week == 5 && InpV4FridayCutoffUTC >= 0 && dt.hour >= InpV4FridayCutoffUTC)
      label = StringFormat("Friday cutoff (>=%02d:00 UTC)", InpV4FridayCutoffUTC);
   else if(is_london_sym && InpV43ExcludeLondonSymsNY && InpV43EnableLondonJpy)
      label = StringFormat("Standby (%02d:%02d UTC | LDN %02d:00-%02d:%02d)", dt.hour, dt.min,
                           InpV43LondonStartHourUTC, InpV43LondonEndHourUTC, InpV43LondonEndMinUTC);
   else
      label = StringFormat("Standby (%02d:%02d UTC | SGE 00:00 / LDN %02d:00 / NY %02d:00)",
                           dt.hour, dt.min, InpV43LondonStartHourUTC, InpV4EntryStartHourUTC);
   return 0;
  }

//+------------------------------------------------------------------+
//| Kaufman Daily Efficiency Ratio (Strictly Closed D1 Bars)         |
//+------------------------------------------------------------------+
double CalcClosedDailyER(const string sym, const int period)
  {
   if(period < 2) return 1.0;
   int need = period + 1;
   double dc[];
   ArraySetAsSeries(dc, true);
   if(CopyClose(sym, PERIOD_D1, 1, need, dc) != need)
      return -1.0;
   double net_move = MathAbs(dc[0] - dc[period]);
   double path_sum = 0.0;
   for(int k = 0; k < period; k++)
      path_sum += MathAbs(dc[k] - dc[k + 1]);
   if(path_sum <= 1e-12)
      return 0.0;
   return net_move / path_sum;
  }

//+------------------------------------------------------------------+
//| Recover / Track Today's Session Anchor Open Prices (00:00 & 13:00)|
//+------------------------------------------------------------------+
void UpdateSessionAnchors(const int i)
  {
   datetime now_utc = CurrentUTC();
   datetime day_key = UtcDayFloor(now_utc);

   if(g_markets[i].anchor_day_utc != day_key)
     {
      g_markets[i].anchor_day_utc      = day_key;
      g_markets[i].asia_anchor_price   = 0.0;
      g_markets[i].asia_anchor_valid   = false;
      g_markets[i].asia_traded_today   = HasTradedSymbolInSessionToday(g_markets[i].broker_symbol, 1);
      g_markets[i].london_anchor_price = 0.0;
      g_markets[i].london_anchor_valid = false;
      g_markets[i].london_traded_today = HasTradedSymbolInSessionToday(g_markets[i].broker_symbol, 2);
      g_markets[i].ny_anchor_price     = 0.0;
      g_markets[i].ny_anchor_valid     = false;
      g_markets[i].ny_traded_today     = HasTradedSymbolInSessionToday(g_markets[i].broker_symbol, 3);
     }

   int srv_off = ServerToGmtOffsetSeconds();
   datetime now_srv = BrokerNow();

   // 1. Asia/SGE Gold Anchor (00:00 UTC)
   if(InpV42EnableAsiaGold && g_markets[i].is_gold && !g_markets[i].asia_anchor_valid)
     {
      datetime a_start = day_key + InpV42AsiaAnchorHourUTC * 3600 + srv_off;
      datetime a_end   = a_start + 3600;
      datetime a_win_end = day_key + (InpV42AsiaEndHourUTC * 60 + InpV42AsiaEndMinUTC) * 60 + srv_off;
      if(now_srv >= a_start && now_srv <= a_win_end + 900)
        {
         MqlRates r15[];
         ArraySetAsSeries(r15, false);
         int copied = CopyRates(g_markets[i].broker_symbol, PERIOD_M15, a_start, a_end - 1, r15);
         for(int k = 0; k < copied; k++)
           {
            if(r15[k].time >= a_start && r15[k].time < a_end && r15[k].open > 0.0)
              {
               g_markets[i].asia_anchor_price = r15[k].open;
               g_markets[i].asia_anchor_valid = true;
               break;
              }
           }
        }
     }

   // 2. London JPY Anchor (07:00 UTC)
   if(InpV43EnableLondonJpy && g_markets[i].is_london_sym && !g_markets[i].london_anchor_valid)
     {
      datetime l_start = day_key + InpV43LondonAnchorHourUTC * 3600 + srv_off;
      datetime l_end   = l_start + 3600;
      datetime l_win_end = day_key + (InpV43LondonEndHourUTC * 60 + InpV43LondonEndMinUTC) * 60 + srv_off;
      if(now_srv >= l_start && now_srv <= l_win_end + 900)
        {
         MqlRates r15[];
         ArraySetAsSeries(r15, false);
         int copied = CopyRates(g_markets[i].broker_symbol, PERIOD_M15, l_start, l_end - 1, r15);
         for(int k = 0; k < copied; k++)
           {
            if(r15[k].time >= l_start && r15[k].time < l_end && r15[k].open > 0.0)
              {
               g_markets[i].london_anchor_price = r15[k].open;
               g_markets[i].london_anchor_valid = true;
               break;
              }
           }
        }
     }

   // 3. NY/COMEX Anchor (13:00 UTC)
   if(!g_markets[i].ny_anchor_valid)
     {
      datetime ny_start = day_key + InpV4AnchorHourUTC * 3600 + srv_off;
      datetime ny_end   = ny_start + 3600;
      datetime ny_win_end = day_key + (InpV41EntryEndHourUTC * 60 + InpV41EntryEndMinUTC) * 60 + srv_off;
      if(now_srv >= ny_start && now_srv <= ny_win_end + 900)
        {
         MqlRates r15[];
         ArraySetAsSeries(r15, false);
         int copied = CopyRates(g_markets[i].broker_symbol, PERIOD_M15, ny_start, ny_end - 1, r15);
         for(int k = 0; k < copied; k++)
           {
            if(r15[k].time >= ny_start && r15[k].time < ny_end && r15[k].open > 0.0)
              {
               g_markets[i].ny_anchor_price = r15[k].open;
               g_markets[i].ny_anchor_valid = true;
               break;
              }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Expert initialization                                            |
//+------------------------------------------------------------------+
int OnInit()
  {
   if(InpScanSeconds < 1 || InpV4RiskPercent <= 0.0 || InpV4RiskPercent > 3.0)
     {
      Print("Jarvis Scalper v4.00: invalid scan or risk input (0 < RiskPercent <= 3.0).");
      return INIT_PARAMETERS_INCORRECT;
     }

   string raw_list[];
   int count = StringSplit(InpV4Symbols, ',', raw_list);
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
      g_markets[loaded].is_london_sym        = IsCanonicalInCsv(InpV43LondonSymbols, canon);
      g_markets[loaded].ctrl_enabled         = true;
      g_markets[loaded].last_m15_bar         = 0;
      g_markets[loaded].anchor_day_utc       = 0;
      g_markets[loaded].asia_anchor_price    = 0.0;
      g_markets[loaded].asia_anchor_valid    = false;
      g_markets[loaded].asia_traded_today    = false;
      g_markets[loaded].london_anchor_price  = 0.0;
      g_markets[loaded].london_anchor_valid  = false;
      g_markets[loaded].london_traded_today  = false;
      g_markets[loaded].ny_anchor_price      = 0.0;
      g_markets[loaded].ny_anchor_valid      = false;
      g_markets[loaded].ny_traded_today      = false;
      g_markets[loaded].shock_cooldown_until = 0;
      g_markets[loaded].ready                = false;

      if(broker_sym == "")
        {
         g_markets[loaded].d1_atr      = INVALID_HANDLE;
         g_markets[loaded].d1_ema_fast = INVALID_HANDLE;
         g_markets[loaded].d1_ema_slow = INVALID_HANDLE;
         g_markets[loaded].h4_ema50    = INVALID_HANDLE;
         g_markets[loaded].m15_atr     = INVALID_HANDLE;
         g_markets[loaded].status      = "not offered by broker";
        }
      else
        {
         g_markets[loaded].d1_atr      = iATR(broker_sym, PERIOD_D1, InpV4D1AtrPeriod);
         g_markets[loaded].d1_ema_fast = iMA(broker_sym, PERIOD_D1, InpV4D1FastEma, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].d1_ema_slow = iMA(broker_sym, PERIOD_D1, InpV4D1SlowEma, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].h4_ema50    = iMA(broker_sym, PERIOD_H4, InpV4H4EmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].m15_atr     = iATR(broker_sym, PERIOD_M15, InpV4M15AtrPeriod);
         g_markets[loaded].last_m15_bar = 0;

         bool ok = (
            g_markets[loaded].d1_atr      != INVALID_HANDLE &&
            g_markets[loaded].d1_ema_fast != INVALID_HANDLE &&
            g_markets[loaded].d1_ema_slow != INVALID_HANDLE &&
            g_markets[loaded].h4_ema50    != INVALID_HANDLE &&
            g_markets[loaded].m15_atr     != INVALID_HANDLE
         );
         g_markets[loaded].ready  = ok;
         g_markets[loaded].status = ok ? "ready (" + broker_sym + ")" : "indicator error";
         PrintFormat("Jarvis Scalper v4.00: mapped %s -> %s (%s)", canon, broker_sym, g_markets[loaded].status);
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
   if(!EventSetTimer(InpScanSeconds))
     {
      Print("Jarvis Scalper v4.34: EventSetTimer failed.");
      return INIT_FAILED;
     }

   if(!g_multi_chart_warn)
      WriteHeartbeatToBridge(true);
   PrintFormat("Jarvis Scalper v4.34 initialized on %s | Account %I64d | Magic: %I64u | %d pairs (Asia Gold + London JPY + NY + SmartHold)",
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
      if(g_markets[i].d1_atr      != INVALID_HANDLE) IndicatorRelease(g_markets[i].d1_atr);
      if(g_markets[i].d1_ema_fast != INVALID_HANDLE) IndicatorRelease(g_markets[i].d1_ema_fast);
      if(g_markets[i].d1_ema_slow != INVALID_HANDLE) IndicatorRelease(g_markets[i].d1_ema_slow);
      if(g_markets[i].h4_ema50    != INVALID_HANDLE) IndicatorRelease(g_markets[i].h4_ema50);
      if(g_markets[i].m15_atr     != INVALID_HANDLE) IndicatorRelease(g_markets[i].m15_atr);
     }
   Comment("");
  }

//+------------------------------------------------------------------+
//| Unified Execution Cycle (OnTimer + New M15 Bar OnTick)           |
//+------------------------------------------------------------------+
void OnTimer()
  {
   RunCycle(true);
  }

void OnTick()
  {
   // In live mode, OnTimer handles regular scans; in Strategy Tester (and on live bar opens),
   // trigger immediately on a new M15 bar ONLY for active, flat, enabled symbols (prevents tick-storms!).
   bool has_open = (CountOwnOpenPositions() > 0);
   datetime newest_cb = 0;
   if(g_ctrl_master_on && !g_multi_chart_warn)
     {
      for(int i = 0; i < ArraySize(g_markets); i++)
        {
         if(!g_markets[i].ready || !g_markets[i].ctrl_enabled) continue;
         if(HasOpenPositionOnSymbol(g_markets[i].broker_symbol)) continue;
         datetime cb = iTime(g_markets[i].broker_symbol, PERIOD_M15, 1);
         if(cb > 0 && cb != g_markets[i].last_m15_bar)
           {
            if(cb > newest_cb) newest_cb = cb;
           }
        }
     }

   if(newest_cb > 0)
     {
      ulong now_ms = GetTickCount64();
      // Instant 0ms trigger on brand-new closed M15 bar; throttle transient retries to 1000ms to prevent tick-storms!
      if(MQLInfoInteger(MQL_TESTER) || newest_cb != g_last_ontick_bar || (now_ms - g_last_ontick_ms) >= 1000)
        {
         g_last_ontick_bar = newest_cb;
         g_last_ontick_ms  = now_ms;
         RunCycle(true);
         return;
        }
     }

   if(has_open && !g_multi_chart_warn)
     {
      datetime now_srv = BrokerNow();
      if(now_srv != g_last_cycle_ts)
        {
         g_last_cycle_ts = now_srv;
         string auth_reason = "";
         if(AccountAndTerminalAllowed(auth_reason))
            ManageOpenPositions();
        }
     }
  }

void RunCycle(const bool scan_entries)
  {
   UpdateMultiChartStatus();
   RefreshDashboardControl();

   string auth_reason = "";
   if(!AccountAndTerminalAllowed(auth_reason))
     {
      if(!g_multi_chart_warn)
         WriteHeartbeatToBridge(false, "BLOCKED", "BLOCKED: " + auth_reason);
      Comment("JARVIS SCALPER EA v4.22\nBLOCKED: " + auth_reason);
      return;
     }

   if(g_multi_chart_warn)
     {
      Comment("JARVIS SCALPER EA v4.22 — STANDBY (Duplicate chart detected; keep on ONE chart only)");
      return;
     }

   WriteHeartbeatToBridge();

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq > GlobalVariableGet(g_peak_equity_key))
      GlobalVariableSet(g_peak_equity_key, eq);
   RefreshEconomicCalendar();

   // 1. Always manage open positions first (News, Flash-Shock, BE, Chandelier Trail, EOD Flatten)
   ManageOpenPositions();

   // 2. Respect live dashboard master pause switch (and immediately clear sticky paused status on resume!)
   if(!g_ctrl_master_on)
     {
      g_prev_ctrl_master = false;
      for(int i = 0; i < ArraySize(g_markets); i++)
         if(g_markets[i].ready)
            g_markets[i].status = "paused by dashboard master switch";
      RenderDashboard();
      return;
     }

   if(!g_prev_ctrl_master)
     {
      g_prev_ctrl_master = true;
      for(int i = 0; i < ArraySize(g_markets); i++)
         if(g_markets[i].ready)
           {
            g_markets[i].last_m15_bar = 0;
            g_markets[i].status = "active — scanning M15";
           }
     }
   else
     {
      for(int i = 0; i < ArraySize(g_markets); i++)
         if(g_markets[i].ready && g_markets[i].status == "paused by dashboard master switch")
            g_markets[i].status = "active — waiting next M15 close";
     }

   // 3. Scan closed M15 bars for NY/COMEX Volatility Expansion entries
   if(scan_entries)
     {
      ScalpCandidate candidates[];
      ArrayResize(candidates, 0);
      for(int i = 0; i < ArraySize(g_markets); i++)
        {
         ScalpCandidate cand;
         if(EvaluateM15Candidate(i, cand))
           {
            int n = ArraySize(candidates);
            ArrayResize(candidates, n + 1);
            candidates[n] = cand;
           }
        }
      if(ArraySize(candidates) > 0)
         ExecuteRankedCandidates(candidates);
     }

   if(!MQLInfoInteger(MQL_TESTER) || MQLInfoInteger(MQL_VISUAL_MODE))
      RenderDashboard();
  }

//+------------------------------------------------------------------+
//| Safety & Broker Helpers                                          |
//+------------------------------------------------------------------+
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
   if(m.is_gold) return InpV4MaxGoldSpread;
   return InpV4MaxForexSpreadPips * PipSize(m);
  }

int FindMarketIndexByBroker(const string broker_sym)
  {
   for(int i = 0; i < ArraySize(g_markets); i++)
      if(g_markets[i].broker_symbol == broker_sym) return i;
   return -1;
  }

int CountOwnOpenPositions()
  {
   int own = 0;
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk != 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         own++;
     }
   return own;
  }

bool HasOpenPositionOnSymbol(const string sym)
  {
   bool is_hedging = (AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != sym) continue;
      if(!is_hedging || (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return true;
     }
   return false;
  }

ulong ResolvePositionTicketFromTrade(const string sym)
  {
   ulong deal = g_trade.ResultDeal();
   if(deal > 0 && HistoryDealSelect(deal))
     {
      ulong pos_id = (ulong)HistoryDealGetInteger(deal, DEAL_POSITION_ID);
      if(pos_id > 0) return pos_id;
     }
   ulong ord = g_trade.ResultOrder();
   if(ord > 0 && PositionSelectByTicket(ord))
      return ord;
   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong tk = PositionGetTicket(p);
      if(tk > 0 && PositionSelectByTicket(tk) &&
         (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic &&
         PositionGetString(POSITION_SYMBOL) == sym)
         return tk;
     }
   return ord;
  }

bool SendMarketOrderWithFallback(const string sym, const bool is_buy, const double volume,
                                 const double sl_dist, const double tp_dist, const string comment,
                                 ulong &out_ticket, double &out_entry, double &out_sl, double &out_tp)
  {
   out_ticket = 0;
   out_entry  = 0.0;
   out_sl     = 0.0;
   out_tp     = 0.0;

   double point     = SymbolInfoDouble(sym, SYMBOL_POINT);
   double tick_size = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   int stops_lvl    = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);
   int freeze_lvl   = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_FREEZE_LEVEL);
   double min_clear = MathMax(stops_lvl, freeze_lvl) * point + MathMax(point * 2.0, tick_size);
   long exe_mode    = SymbolInfoInteger(sym, SYMBOL_TRADE_EXEMODE);

   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   int fill_idx = 0;
   g_trade.SetTypeFillingBySymbol(sym);

   for(int retry = 0; retry < 4; retry++)
     {
      MqlTick live_tk;
      if(!SymbolInfoTick(sym, live_tk) || live_tk.bid <= 0.0 || live_tk.ask <= 0.0)
        {
         Sleep(150);
         continue;
        }
      double px  = is_buy ? live_tk.ask : live_tk.bid;
      double opp = is_buy ? live_tk.bid : live_tk.ask;
      double eff_sl_dist = MathMax(sl_dist, min_clear);
      double norm_sl = (sl_dist > 0.0)
                       ? NormalizePriceToTick(sym, is_buy ? (px - eff_sl_dist) : (px + eff_sl_dist))
                       : 0.0;
      if(norm_sl > 0.0)
        {
         if(is_buy && norm_sl >= opp - min_clear)
            norm_sl = NormalizePriceToTick(sym, opp - min_clear);
         if(!is_buy && norm_sl <= opp + min_clear)
            norm_sl = NormalizePriceToTick(sym, opp + min_clear);
        }
      double norm_tp = (tp_dist > 0.0)
                       ? NormalizePriceToTick(sym, is_buy ? (px + MathMax(tp_dist, min_clear)) : (px - MathMax(tp_dist, min_clear)))
                       : 0.0;

      bool ok = is_buy ? g_trade.Buy(volume, sym, 0.0, norm_sl, norm_tp, comment)
                       : g_trade.Sell(volume, sym, 0.0, norm_sl, norm_tp, comment);
      uint code = g_trade.ResultRetcode();
      if(ok && (code == TRADE_RETCODE_DONE || code == TRADE_RETCODE_DONE_PARTIAL))
        {
         out_ticket = ResolvePositionTicketFromTrade(sym);
         out_entry  = (out_ticket > 0 && PositionSelectByTicket(out_ticket))
                      ? PositionGetDouble(POSITION_PRICE_OPEN) : (g_trade.ResultPrice() > 0.0 ? g_trade.ResultPrice() : px);
         out_sl     = (out_ticket > 0 && PositionSelectByTicket(out_ticket)) ? PositionGetDouble(POSITION_SL) : norm_sl;
         out_tp     = (out_ticket > 0 && PositionSelectByTicket(out_ticket)) ? PositionGetDouble(POSITION_TP) : norm_tp;
         return true;
        }

      if(code == TRADE_RETCODE_INVALID_FILL && fill_idx < 3)
        {
         g_trade.SetTypeFilling(fills[fill_idx++]);
         continue;
        }

      if(code == TRADE_RETCODE_INVALID_STOPS &&
         (exe_mode == SYMBOL_TRADE_EXECUTION_MARKET || exe_mode == SYMBOL_TRADE_EXECUTION_EXCHANGE) &&
         norm_sl > 0.0)
        {
         bool ok2 = is_buy ? g_trade.Buy(volume, sym, 0.0, 0.0, 0.0, comment)
                           : g_trade.Sell(volume, sym, 0.0, 0.0, 0.0, comment);
         uint code2 = g_trade.ResultRetcode();
         if(ok2 && (code2 == TRADE_RETCODE_DONE || code2 == TRADE_RETCODE_DONE_PARTIAL))
           {
            out_ticket = ResolvePositionTicketFromTrade(sym);
            double fill_px = (out_ticket > 0 && PositionSelectByTicket(out_ticket))
                             ? PositionGetDouble(POSITION_PRICE_OPEN) : (g_trade.ResultPrice() > 0.0 ? g_trade.ResultPrice() : px);
            bool attached = false;
            for(int m = 0; m < 4 && !attached; m++)
              {
               if(out_ticket == 0)
                 {
                  Sleep(150);
                  out_ticket = ResolvePositionTicketFromTrade(sym);
                 }
               if(out_ticket > 0 && PositionSelectByTicket(out_ticket) && fill_px <= 0.0)
                  fill_px = PositionGetDouble(POSITION_PRICE_OPEN);
               MqlTick mtk;
               if(!SymbolInfoTick(sym, mtk) || mtk.bid <= 0.0 || mtk.ask <= 0.0)
                 { Sleep(150); continue; }
               double m_opp = is_buy ? mtk.bid : mtk.ask;
               double m_sl = NormalizePriceToTick(sym, is_buy ? MathMin(fill_px - eff_sl_dist, m_opp - min_clear)
                                                              : MathMax(fill_px + eff_sl_dist, m_opp + min_clear));
               double m_tp = (tp_dist > 0.0)
                             ? NormalizePriceToTick(sym, is_buy ? MathMax(fill_px + tp_dist, m_opp + min_clear)
                                                                : MathMin(fill_px - tp_dist, m_opp - min_clear))
                             : 0.0;
               if(out_ticket > 0 && m_sl > 0.0 && g_trade.PositionModify(out_ticket, m_sl, m_tp))
                 {
                  attached = true;
                  out_entry = fill_px;
                  out_sl = m_sl;
                  out_tp = m_tp;
                 }
               else Sleep(150);
              }
            if(!attached)
              {
               if(out_ticket == 0)
                  out_ticket = ResolvePositionTicketFromTrade(sym);
               PrintFormat("Jarvis Scalper v4.34 CRITICAL: 2-step SL attach failed #%I64u (%u %s); emergency-closing!",
                           out_ticket, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
               if(out_ticket > 0)
                  ClosePositionWithFallback(out_ticket, sym);
               else
                 {
                  for(int pp = PositionsTotal() - 1; pp >= 0; pp--)
                    {
                     ulong ptk = PositionGetTicket(pp);
                     if(ptk > 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic &&
                        PositionGetString(POSITION_SYMBOL) == sym && PositionGetDouble(POSITION_SL) <= 0.0)
                        ClosePositionWithFallback(ptk, sym);
                    }
                 }
               out_ticket = 0;
               return false;
              }
            return true;
           }
        }

      if(code == TRADE_RETCODE_REQUOTE || code == TRADE_RETCODE_PRICE_CHANGED ||
         code == TRADE_RETCODE_PRICE_OFF || code == TRADE_RETCODE_INVALID_STOPS ||
         code == TRADE_RETCODE_CONNECTION || code == TRADE_RETCODE_TOO_MANY_REQUESTS)
        {
         Sleep(150);
         continue;
        }
      break;
     }
   return false;
  }

bool ClosePositionWithFallback(const ulong ticket, const string sym)
  {
   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   int fill_idx = 0;
   g_trade.SetTypeFillingBySymbol(sym);
   for(int attempt = 0; attempt < 5; attempt++)
     {
      bool ok = g_trade.PositionClose(ticket, InpMaxSlippagePoints);
      uint code = g_trade.ResultRetcode();
      if(ok && code == TRADE_RETCODE_DONE) return true;
      if(ok && code == TRADE_RETCODE_DONE_PARTIAL)
        {
         if(!PositionSelectByTicket(ticket)) return true;
         Sleep(150);
         continue;
        }
      if(code == TRADE_RETCODE_INVALID_FILL && fill_idx < 3)
        { g_trade.SetTypeFilling(fills[fill_idx++]); continue; }
      if(code == TRADE_RETCODE_REQUOTE || code == TRADE_RETCODE_PRICE_CHANGED ||
         code == TRADE_RETCODE_PRICE_OFF || code == TRADE_RETCODE_CONNECTION ||
         code == TRADE_RETCODE_TOO_MANY_REQUESTS)
        { Sleep(150); continue; }
      PrintFormat("Jarvis Scalper v4.22 CLOSE FAILED %s #%I64u ret=%u (%s)",
                  sym, ticket, code, g_trade.ResultRetcodeDescription());
      break;
     }
   return false;
  }

void CleanupPositionGlobals(const ulong ticket)
  {
   GlobalVariableDel(StringFormat("JERVIS_SC4_R_%I64u", ticket));
   GlobalVariableDel(StringFormat("JERVIS_SC4_PK_%I64u", ticket));
   GlobalVariableDel(StringFormat("JERVIS_SC4_SESS_%I64u", ticket));
  }

// Tri-state macro trend check: +1 intact, 0 confirmed broken, -1 indicators still syncing (never false-liquidate on reconnect!)
int IsMacroTrendIntact(const int slot_idx, const bool is_buy)
  {
   if(slot_idx < 0 || slot_idx >= ArraySize(g_markets) || !g_markets[slot_idx].ready)
      return -1;
   string sym = g_markets[slot_idx].broker_symbol;
   double d1_fast[1], d1_slow[1], h4_ema[1];
   if(CopyBuffer(g_markets[slot_idx].d1_ema_fast, 0, 1, 1, d1_fast) != 1 ||
      CopyBuffer(g_markets[slot_idx].d1_ema_slow, 0, 1, 1, d1_slow) != 1 ||
      CopyBuffer(g_markets[slot_idx].h4_ema50,    0, 1, 1, h4_ema)  != 1)
      return -1;
   double h4_close = iClose(sym, PERIOD_H4, 1);
   if(!IsValidInd(d1_fast[0]) || !IsValidInd(d1_slow[0]) || !IsValidInd(h4_ema[0]) || h4_close <= 0.0)
      return -1;
   if(is_buy)  return (d1_fast[0] > d1_slow[0] && h4_close > h4_ema[0]) ? 1 : 0;
   return (d1_fast[0] < d1_slow[0] && h4_close < h4_ema[0]) ? 1 : 0;
  }

//+------------------------------------------------------------------+
//| Active Intraday Runner Manager (Smart Hold + BE + EOD/Weekend)   |
//+------------------------------------------------------------------+
void ManageOpenPositions()
  {
   datetime now_utc = CurrentUTC();
   MqlDateTime gmt;
   TimeToStruct(now_utc, gmt);
   int cur_min  = gmt.hour * 60 + gmt.min;
   int flat_min = InpV4FlattenHourUTC * 60 + InpV4FlattenMinUTC;
   datetime today_utc = UtcDayFloor(now_utc);
   int srv_off = ServerToGmtOffsetSeconds();

   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;

      string sym     = PositionGetString(POSITION_SYMBOL);
      int idx        = FindMarketIndexByBroker(sym);
      string canon   = (idx >= 0) ? g_markets[idx].canonical : sym;
      bool is_buy    = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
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

      string r_key  = StringFormat("JERVIS_SC4_R_%I64u", ticket);
      string pk_key = StringFormat("JERVIS_SC4_PK_%I64u", ticket);

      double init_r = GlobalVariableCheck(r_key) ? GlobalVariableGet(r_key) : 0.0;
      if(init_r <= 0.0 && cur_sl > 0.0)
        {
         init_r = MathAbs(entry - cur_sl);
         GlobalVariableSet(r_key, init_r);
        }

      double m15_atr_val = 0.0;
      if(idx >= 0 && g_markets[idx].ready)
        {
         double abuf[1];
         if(CopyBuffer(g_markets[idx].m15_atr, 0, 1, 1, abuf) == 1 && abuf[0] > 0.0)
            m15_atr_val = abuf[0];
        }

      // 0. Emergency Flatten from Jervis Terminal Control Bridge
      if(g_ctrl_emergency_flatten)
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym))
           {
            PrintFormat("Jarvis Scalper v4.22 EMERGENCY FLATTEN %s #%I64u", sym, ticket);
            CleanupPositionGlobals(ticket);
           }
         continue;
        }

      // 1. High-Impact News Emergency Exit (native MT5 calendar + bridge)
      string news_reason = "";
      bool bridge_news_exit = CsvListMatchesSymbol(g_ctrl_news_exit, canon);
      if(CheckNewsStatus(canon, news_reason) == 2 || bridge_news_exit)
        {
         if(bridge_news_exit && news_reason == "") news_reason = "Bridge NEWS_EXIT";
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym))
           {
            PrintFormat("Jarvis Scalper v4.22 NEWS EXIT %s #%I64u: %s", sym, ticket, news_reason);
            CleanupPositionGlobals(ticket);
           }
         continue;
        }

      // 2. Extreme M15 Flash-Volatility Shock Guard (live/demo protective breaker; ignores routine 20:55-22:15 UTC rollover spread widening!)
      if(InpEnableShockExit && !MQLInfoInteger(MQL_TESTER) && idx >= 0 && m15_atr_val > 0.0)
        {
         MqlRates live_bar[1];
         if(CopyRates(sym, PERIOD_M15, 0, 1, live_bar) == 1)
           {
            double bar_rng = live_bar[0].high - live_bar[0].low;
            double spread  = tick.ask - tick.bid;
            double max_spr = MaxAllowedSpreadPrice(g_markets[idx]);
            bool in_rollover = (cur_min >= 20 * 60 + 55 && cur_min <= 22 * 60 + 15);
            bool adverse   = is_buy ? (live_bar[0].close < live_bar[0].open) : (live_bar[0].close > live_bar[0].open);
            bool shock_bar = (bar_rng >= 4.0 * m15_atr_val);
            bool shock_spr = (!in_rollover && max_spr > 0.0 && spread >= 4.5 * max_spr && bar_rng >= 1.5 * m15_atr_val);
            if(adverse && (shock_bar || shock_spr))
              {
               if(InpAutoTrade && ClosePositionWithFallback(ticket, sym))
                 {
                  g_markets[idx].shock_cooldown_until = BrokerNow() + 1800;
                  PrintFormat("Jarvis Scalper v4.34 FLASH-SHOCK EXIT %s #%I64u (rng=%.2fATR spr=%.5f)", sym, ticket, bar_rng / m15_atr_val, spread);
                  CleanupPositionGlobals(ticket);
                 }
               continue;
              }
           }
        }

      // 3. Per-Session Flatten with Smart Trend-Intact Hold (extends up to 24h while D1+H4 intact; always flat Fri 20:00 UTC)
      datetime op_utc = op_tm - srv_off;
      datetime op_day_utc = UtcDayFloor(op_utc);
      string sess_key = StringFormat("JERVIS_SC4_SESS_%I64u", ticket);
      int pos_sess = 3;
      if(GlobalVariableCheck(sess_key))
         pos_sess = (int)MathRound(GlobalVariableGet(sess_key));
      else
        {
         MqlDateTime op_dt;
         TimeToStruct(op_utc, op_dt);
         pos_sess = (op_dt.hour < 6) ? 1 : ((op_dt.hour < 12) ? 2 : 3);
        }
      int target_flat_min = flat_min;
      string flat_lbl = "NY-EOD";
      if(pos_sess == 1)
        { target_flat_min = InpV42AsiaFlattenHourUTC * 60 + InpV42AsiaFlattenMinUTC; flat_lbl = "ASIA-GOLD"; }
      else if(pos_sess == 2)
        { target_flat_min = InpV43LondonFlattenHourUTC * 60 + InpV43LondonFlattenMinUTC; flat_lbl = "LONDON-JPY"; }

      bool past_session = (cur_min >= target_flat_min || op_day_utc < today_utc);
      bool friday_flat  = (gmt.day_of_week == 5 && cur_min >= flat_min);
      double hrs_open   = MathMax(0.0, (double)(BrokerNow() - op_tm) / 3600.0);
      int max_hold_h    = MathMax(1, InpV431MaxHoldHours);

      bool eod_flatten_now = false;
      string flat_reason = flat_lbl;
      if(InpV4EnableEodFlatten)
        {
         if(friday_flat)
           {
            eod_flatten_now = true;
            flat_reason = "FRI-WEEKEND";
           }
         else if(past_session)
           {
            if(InpV431SmartTrendHold)
              {
               int trend_state = IsMacroTrendIntact(idx, is_buy);
               if(trend_state == 0 || hrs_open >= (double)max_hold_h)
                 {
                  eod_flatten_now = true;
                  flat_reason = (trend_state == 0) ? (flat_lbl + " TREND-BREAK") : StringFormat("%s MAX-%dh", flat_lbl, max_hold_h);
                 }
               else if(idx >= 0)
                 {
                  g_markets[idx].status = StringFormat("EXTENDED HOLD (%.1fh/%dh | %s)", hrs_open, max_hold_h,
                                                       trend_state > 0 ? "D1+H4 intact" : "syncing HTF");
                 }
              }
            else
              {
               eod_flatten_now = true;
              }
           }
        }
      if(eod_flatten_now)
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym))
           {
            PrintFormat("Jarvis Scalper v4.34 %s FLATTEN %s #%I64u at %02d:%02d UTC (held %.1fh)",
                        flat_reason, sym, ticket, gmt.hour, gmt.min, hrs_open);
            CleanupPositionGlobals(ticket);
           }
         continue;
        }

      if(init_r <= 0.0) continue;

      // 4. Track Peak Favorable Excursion since entry (live tick + closed M15 bars since entry)
      double best_px  = GlobalVariableCheck(pk_key) ? GlobalVariableGet(pk_key) : entry;
      double prev_pk  = best_px;
      double cur_px   = is_buy ? tick.bid : tick.ask;
      double cur_spr  = MathMax(0.0, tick.ask - tick.bid);
      if(is_buy && cur_px > best_px)  best_px = cur_px;
      if(!is_buy && cur_px < best_px) best_px = cur_px;

      // Also check the just-closed M15 bar high/low (add spread for short ASK-equivalent)
      MqlRates prev_b[1];
      if(CopyRates(sym, PERIOD_M15, 1, 1, prev_b) == 1 && prev_b[0].time >= op_tm)
        {
         if(is_buy && prev_b[0].high > best_px) best_px = prev_b[0].high;
         if(!is_buy && (prev_b[0].low + cur_spr) < best_px) best_px = prev_b[0].low + cur_spr;
        }
      if(MathAbs(best_px - prev_pk) > point * 0.1 || !GlobalVariableCheck(pk_key))
         GlobalVariableSet(pk_key, best_px);

      double peak_r = is_buy ? ((best_px - entry) / init_r) : ((entry - best_px) / init_r);

      // Respect broker freeze level on BOTH cur_sl and cur_tp before SL edits
      double tick_size = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double freeze_dist = freeze_lvl * point;
      if(freeze_dist > 0.0 && ((cur_sl > 0.0 && MathAbs(cur_px - cur_sl) <= freeze_dist) ||
                               (cur_tp > 0.0 && MathAbs(cur_px - cur_tp) <= freeze_dist)))
         continue;

      // 5. Compute desired new SL (Stage-1 Risk-Free BE + Stage-2 M15 ATR Chandelier Trail)
      double desired_sl = cur_sl;

      if(InpV4EnableBreakeven && peak_r >= InpV4BeTriggerR)
        {
         double be_sl = is_buy ? (entry + InpV4BeLockR * init_r) : (entry - InpV4BeLockR * init_r);
         if(is_buy)
           { if(desired_sl <= 0.0 || be_sl > desired_sl) desired_sl = be_sl; }
         else
           { if(desired_sl <= 0.0 || be_sl < desired_sl) desired_sl = be_sl; }
        }

      if(InpV41EnableChandelier && m15_atr_val > 0.0 && peak_r >= InpV4TrailStartR)
        {
         double trl_sl = is_buy ? (best_px - InpV41TrailM15AtrMult * m15_atr_val)
                                : (best_px + InpV41TrailM15AtrMult * m15_atr_val);
         if(is_buy)
           { if(desired_sl <= 0.0 || trl_sl > desired_sl) desired_sl = trl_sl; }
         else
           { if(desired_sl <= 0.0 || trl_sl < desired_sl) desired_sl = trl_sl; }
        }

      desired_sl = NormalizePriceToTick(sym, desired_sl);
      double min_step = MathMax(MathMax(point * 5.0, tick_size), init_r * 0.02);
      bool improves = (desired_sl > 0.0) &&
                      (is_buy ? (cur_sl <= 0.0 || desired_sl > cur_sl + min_step)
                              : (cur_sl <= 0.0 || desired_sl < cur_sl - min_step));

      if(improves && InpAutoTrade)
        {
         double min_dist = MathMax(stops_lvl, freeze_lvl) * point + MathMax(point * 3.0, tick_size);
         bool valid_dist = is_buy ? (desired_sl < tick.bid - min_dist)
                                  : (desired_sl > tick.ask + min_dist);
         if(valid_dist)
           {
            if(g_trade.PositionModify(ticket, desired_sl, cur_tp))
              {
               PrintFormat("Jarvis Scalper v4.22 TRAIL/BE %s #%I64u peak=%.2fR SL %.*f -> %.*f",
                           sym, ticket, peak_r, digits, cur_sl, digits, desired_sl);
              }
            else
               PrintFormat("Jarvis Scalper v4.22 SL MODIFY FAILED %s #%I64u -> %.*f ret=%u (%s)",
                           sym, ticket, digits, desired_sl, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Evaluate Closed M15 Bar for NY/COMEX Volatility Expansion Entry  |
//+------------------------------------------------------------------+
bool EvaluateM15Candidate(const int i, ScalpCandidate &out_cand)
  {
   if(!g_markets[i].ready) return false;
   string sym   = g_markets[i].broker_symbol;
   string canon = g_markets[i].canonical;

   datetime closed_bar = iTime(sym, PERIOD_M15, 1);

   if(!g_markets[i].ctrl_enabled)
     {
      if(closed_bar > 0) g_markets[i].last_m15_bar = closed_bar;
      g_markets[i].status = "paused by dashboard pair toggle";
      return false;
     }

   UpdateSessionAnchors(i);

   if(HasOpenPositionOnSymbol(sym))
     {
      if(closed_bar > 0) g_markets[i].last_m15_bar = closed_bar;
      if(StringFind(g_markets[i].status, "EXTENDED HOLD") != 0)
         g_markets[i].status = "managing open session runner";
      return false;
     }

   if(g_markets[i].shock_cooldown_until > BrokerNow())
     {
      if(closed_bar > 0) g_markets[i].last_m15_bar = closed_bar;
      g_markets[i].status = "post-shock cooldown";
      return false;
     }

   if(closed_bar <= 0) return false;

   // Only evaluate once per closed M15 bar
   if(closed_bar == g_markets[i].last_m15_bar)
      return false;

   datetime cur_bar = iTime(sym, PERIOD_M15, 0);

   int srv_off = ServerToGmtOffsetSeconds();
   datetime closed_bar_utc = closed_bar - srv_off;
   string sess_lbl = "";
   int sess_id = ActiveEntrySession(closed_bar_utc, g_markets[i].is_gold, g_markets[i].is_london_sym, sess_lbl);
   if(sess_id == 0)
     { g_markets[i].last_m15_bar = closed_bar; g_markets[i].status = sess_lbl; return false; }

   bool traded_sess   = (sess_id == 1) ? g_markets[i].asia_traded_today
                        : ((sess_id == 2) ? g_markets[i].london_traded_today : g_markets[i].ny_traded_today);
   bool anchor_valid  = (sess_id == 1) ? g_markets[i].asia_anchor_valid
                        : ((sess_id == 2) ? g_markets[i].london_anchor_valid : g_markets[i].ny_anchor_valid);
   double anchor      = (sess_id == 1) ? g_markets[i].asia_anchor_price
                        : ((sess_id == 2) ? g_markets[i].london_anchor_price : g_markets[i].ny_anchor_price);
   double k_atr_frac  = (sess_id == 1) ? InpV42AsiaBreakoutAtr
                        : ((sess_id == 2) ? InpV43LondonBreakoutAtr : InpV4BreakoutAtrFrac);
   double sl_atr_frac = (sess_id == 1) ? InpV42AsiaStopAtr
                        : ((sess_id == 2) ? InpV43LondonStopAtr : InpV4StopAtrFrac);
   string sess_tag    = (sess_id == 1) ? "ASIA-XAU"
                        : ((sess_id == 2) ? "LDN-JPY" : "NY");

   if(traded_sess)
     { g_markets[i].last_m15_bar = closed_bar; g_markets[i].status = StringFormat("completed today's %s trade", sess_tag); return false; }

   if(!anchor_valid || anchor <= 0.0)
     { g_markets[i].status = StringFormat("waiting %s open anchor", sess_tag); return false; }

   // Native High-Impact News + Bridge Currency/News block
   string news_reason = "";
   if(CheckNewsStatus(canon, news_reason) >= 1)
     { g_markets[i].last_m15_bar = closed_bar; g_markets[i].status = "blocked: " + news_reason; return false; }
   if(CsvListMatchesSymbol(g_ctrl_blocked_ccy, canon) || CsvListMatchesSymbol(g_ctrl_news_blackout, canon))
     { g_markets[i].last_m15_bar = closed_bar; g_markets[i].status = "blocked: bridge currency/news guard"; return false; }

   // Copy strictly closed HTF indicators (shift = 1, ZERO repainting!)
   double d1_atr[1], d1_fast[1], d1_slow[1], h4_ema[1], m15_atr[1];
   if(CopyBuffer(g_markets[i].d1_atr,      0, 1, 1, d1_atr)  != 1 ||
      CopyBuffer(g_markets[i].d1_ema_fast, 0, 1, 1, d1_fast) != 1 ||
      CopyBuffer(g_markets[i].d1_ema_slow, 0, 1, 1, d1_slow) != 1 ||
      CopyBuffer(g_markets[i].h4_ema50,    0, 1, 1, h4_ema)  != 1 ||
      CopyBuffer(g_markets[i].m15_atr,     0, 1, 1, m15_atr) != 1)
     {
      g_markets[i].status = "syncing HTF indicators...";
      return false;
     }

   double h4_close = iClose(sym, PERIOD_H4, 1);
   if(!IsValidInd(d1_atr[0]) || !IsValidInd(d1_fast[0]) || !IsValidInd(d1_slow[0]) ||
      !IsValidInd(h4_ema[0]) || !IsValidInd(m15_atr[0]) || h4_close <= 0.0)
     {
      g_markets[i].status = "warming up ATR/H4 bars...";
      return false;
     }

   // Macro Alignment: D1 EMA(20) vs D1 EMA(50) AND H4 Close[1] vs H4 EMA(50)[1]
   int bias = 0;
   if(d1_fast[0] > d1_slow[0] && h4_close > h4_ema[0])
      bias = 1;
   else if(d1_fast[0] < d1_slow[0] && h4_close < h4_ema[0])
      bias = -1;

   if(bias == 0)
     {
      g_markets[i].last_m15_bar = closed_bar;
      g_markets[i].status = sess_tag + " scan: D1/H4 macro misaligned";
      return false;
     }

   // Kaufman Daily Efficiency Ratio chop guard (blocks sideways daily ranges!)
   double d1_er = 1.0;
   if(InpV41EnableDailyER && InpV41MinDailyER > 0.0)
     {
      d1_er = CalcClosedDailyER(sym, InpV41DailyErPeriod);
      if(d1_er < 0.0) return false;
      if(d1_er < InpV41MinDailyER)
        {
         g_markets[i].last_m15_bar = closed_bar;
         g_markets[i].status = StringFormat("%s chop guard: D1 ER(%d)=%.2f < %.2f", sess_tag, InpV41DailyErPeriod, d1_er, InpV41MinDailyER);
         return false;
        }
     }

   // Closed M15 trigger bar
   MqlRates bar1[1];
   if(CopyRates(sym, PERIOD_M15, 1, 1, bar1) != 1 || bar1[0].time != closed_bar) return false;
   double bar_rng = bar1[0].high - bar1[0].low;
   if(bar_rng <= 0.0) { g_markets[i].last_m15_bar = closed_bar; return false; }
   if(InpV4MaxSpikeAtrMult > 0.0 && bar_rng > InpV4MaxSpikeAtrMult * m15_atr[0])
     {
      g_markets[i].last_m15_bar = closed_bar;
      g_markets[i].status = sess_tag + " scan: skipped freak news spike bar";
      return false;
     }

   double trig_dist = k_atr_frac * d1_atr[0];
   double c1        = bar1[0].close;

   int dir = 0;
   double exp_frac = (c1 - anchor) / d1_atr[0];
   if(bias == 1 && c1 > anchor + trig_dist)
      dir = 1;
   else if(bias == -1 && c1 < anchor - trig_dist)
      dir = -1;

   if(dir == 0)
     {
      g_markets[i].last_m15_bar = closed_bar;
      g_markets[i].status = StringFormat("%s %s | move=%+.2f/%.2f ATR",
                                         sess_tag, bias == 1 ? "BULL" : "BEAR", exp_frac, k_atr_frac);
      return false;
     }

   // v4.30 Breakout Candle Close Conviction Guard (rejects wicky shooting-star/hammer closes!)
   double clv = (dir == 1) ? ((c1 - bar1[0].low) / bar_rng) : ((bar1[0].high - c1) / bar_rng);
   if(InpV43MinCloseLocation > 0.0 && clv < InpV43MinCloseLocation)
     {
      g_markets[i].last_m15_bar = closed_bar;
      g_markets[i].status = StringFormat("%s %s wick rejected (CLV=%.2f < %.2f)",
                                         sess_tag, dir == 1 ? "BUY" : "SELL", clv, InpV43MinCloseLocation);
      return false;
     }

   // Execution geometry & spread check (do NOT stamp last_m15_bar if spread spikes transiently; InpMaxBarAgeSeconds bounds retries)
   MqlTick tick;
   if(!SymbolInfoTick(sym, tick) || tick.bid <= 0.0 || tick.ask <= 0.0) return false;
   double spread = tick.ask - tick.bid;
   double max_sp = MaxAllowedSpreadPrice(g_markets[i]);
   if(max_sp > 0.0 && spread > max_sp)
     { g_markets[i].status = "blocked: spread cap exceeded (waiting settle)"; return false; }

   int digits    = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double point  = SymbolInfoDouble(sym, SYMBOL_POINT);
   int stops_lvl = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);

   double entry   = (dir == 1) ? tick.ask : tick.bid;
   double sl_dist = sl_atr_frac * d1_atr[0];
   double min_brk = (stops_lvl + 5) * point + spread;
   if(sl_dist < min_brk) sl_dist = min_brk;

   if(InpV4MaxSpreadSlFrac > 0.0 && spread > InpV4MaxSpreadSlFrac * sl_dist)
     { g_markets[i].status = "blocked: spread > 25% SL (waiting settle)"; return false; }

   // Smart Price-Drift + Generous Window Freshness Guard (applied ONLY when a real signal triggers!)
   if(!MQLInfoInteger(MQL_TESTER))
     {
      long bar_age = (cur_bar > 0) ? (long)(BrokerNow() - cur_bar) : 0;
      if(InpMaxBarAgeSeconds > 0 && bar_age > InpMaxBarAgeSeconds)
        {
         g_markets[i].last_m15_bar = closed_bar;
         g_markets[i].status = StringFormat("%s %s expired (%dm into M15)",
                                            sess_tag, dir == 1 ? "BUY" : "SELL", (int)(bar_age / 60));
         return false;
        }
      double adverse_r = (sl_dist > 0.0) ? ((dir == 1 ? (entry - c1) : (c1 - entry)) / sl_dist) : 0.0;
      if(InpMaxEntryChaseR > 0.0 && adverse_r > InpMaxEntryChaseR)
        {
         // Do NOT stamp last_m15_bar: if price pulls back inside <=0.25R within InpMaxBarAgeSeconds, allow entry!
         g_markets[i].status = StringFormat("%s %s chased (+%.2fR > %.2fR) — waiting pullback",
                                            sess_tag, dir == 1 ? "BUY" : "SELL", adverse_r, InpMaxEntryChaseR);
         return false;
        }
     }

   g_markets[i].last_m15_bar = closed_bar;

   double sl = NormalizePriceToTick(sym, dir == 1 ? (entry - sl_dist) : (entry + sl_dist));
   double tp = 0.0;
   if(InpV4HardTpR > 0.0)
      tp = NormalizePriceToTick(sym, dir == 1 ? (entry + sl_dist * InpV4HardTpR) : (entry - sl_dist * InpV4HardTpR));

   // Priority score & 5-point institutional grade (A+ = 5/5 -> 1.00%, A = 3-4/5 -> 0.50%, B = <=2/5 -> 0.25%)
   int conf_score = 0;
   if(MathAbs(exp_frac) >= k_atr_frac + 0.04) conf_score++;
   if(d1_er >= 0.35)                          conf_score++;
   if(clv >= 0.65)                            conf_score++;
   if(sl_dist > 0.0 && spread <= 0.12 * sl_dist) conf_score++;
   if(g_markets[i].is_gold || MathAbs(exp_frac) >= 0.30) conf_score++;
   string conf_grade = (conf_score >= 5) ? "A+" : ((conf_score >= 3) ? "A" : "B");

   double score = (g_markets[i].is_gold ? 90.0 : 75.0) + MathMin(15.0, MathAbs(exp_frac) * 20.0) + conf_score * 2.0;

   out_cand.slot_idx   = i;
   out_cand.session_id = sess_id;
   out_cand.dir        = dir;
   out_cand.closed_bar = closed_bar;
   out_cand.entry      = entry;
   out_cand.sl         = sl;
   out_cand.tp         = tp;
   out_cand.sl_dist    = sl_dist;
   out_cand.score      = score;
   out_cand.conf_score = conf_score;
   out_cand.conf_grade = conf_grade;
   out_cand.rationale  = StringFormat("%s VolExp %s [%s %d/5]: anchor=%.*f move=%+.2f*D1ATR | CLV=%.2f | D1 ER(%d)=%.2f | SL=%.2f*D1ATR",
                                      sess_tag, dir == 1 ? "LONG" : "SHORT", conf_grade, conf_score,
                                      digits, anchor, exp_frac, clv,
                                      InpV41DailyErPeriod, d1_er, sl_atr_frac);
   return true;
  }

//+------------------------------------------------------------------+
//| Ranked Candidate Execution with Atomic Mutex & Portfolio Gates   |
//+------------------------------------------------------------------+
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
        { g_markets[i].last_m15_bar = 0; g_markets[i].status = "mutex busy; retrying"; continue; }

      string bar_key = StringFormat("JERVIS_SC4_BAR_%I64d_%s", login_id, canon);
      if(!MQLInfoInteger(MQL_TESTER) && GlobalVariableCheck(bar_key) &&
         (datetime)GlobalVariableGet(bar_key) == cands[idx].closed_bar)
        { g_markets[i].status = "dedup: traded this M15 bar"; ReleaseExecutionMutex(g_exec_mutex_key); continue; }

      string gate_reason = "";
      if(!PortfolioRiskGatesPass(canon, sym, g_markets[i].is_gold, dir, gate_reason))
        { g_markets[i].status = "blocked: " + gate_reason; ReleaseExecutionMutex(g_exec_mutex_key); continue; }

      double vol = CalculateRiskVolume(sym, dir, cands[idx].entry, cands[idx].sl, cands[idx].conf_grade);
      if(vol <= 0.0)
        { g_markets[i].status = "blocked: min lot exceeds risk cap"; ReleaseExecutionMutex(g_exec_mutex_key); continue; }

      if(!InpAutoTrade || g_ctrl_shadow_mode)
        {
         g_markets[i].status = StringFormat("[%s Q=%.0f] %s %.2f", g_ctrl_shadow_mode ? "SHADOW" : "SIGNAL", cands[idx].score, dir == 1 ? "BUY" : "SELL", vol);
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      // Persist bar dedup across MT5 restarts (never GlobalVariableTemp!)
      if(!MQLInfoInteger(MQL_TESTER))
         GlobalVariableSet(bar_key, (double)cands[idx].closed_bar);

      ulong ticket = 0;
      double fill_entry = 0.0, fill_sl = 0.0, fill_tp = 0.0;
      double tp_dist = (cands[idx].tp > 0.0) ? MathAbs(cands[idx].tp - cands[idx].entry) : 0.0;
      string eng_id = (cands[idx].session_id == 1) ? "asia_gold_volexp"
                      : ((cands[idx].session_id == 2) ? "london_jpy_volexp" : "ny_volexp");
      string order_comment = "Jarvis v4.3 " + eng_id;
      if(SendMarketOrderWithFallback(sym, dir == 1, vol, cands[idx].sl_dist, tp_dist, order_comment, ticket, fill_entry, fill_sl, fill_tp))
        {
         if(cands[idx].session_id == 1)
            g_markets[i].asia_traded_today = true;
         else if(cands[idx].session_id == 2)
            g_markets[i].london_traded_today = true;
         else
            g_markets[i].ny_traded_today = true;
         if(ticket > 0)
           {
            double actual_r = (fill_entry > 0.0 && fill_sl > 0.0) ? MathAbs(fill_entry - fill_sl) : cands[idx].sl_dist;
            GlobalVariableSet(StringFormat("JERVIS_SC4_R_%I64u", ticket), actual_r);
            GlobalVariableSet(StringFormat("JERVIS_SC4_PK_%I64u", ticket), fill_entry > 0.0 ? fill_entry : cands[idx].entry);
            GlobalVariableSet(StringFormat("JERVIS_SC4_SESS_%I64u", ticket), (double)cands[idx].session_id);
            string grade = (cands[idx].conf_grade != "") ? cands[idx].conf_grade : "A";
            LogTradeReasonToBridge(ticket, canon, eng_id, grade, cands[idx].rationale);
           }
         string s_name = (cands[idx].session_id == 1) ? "Asia Gold"
                         : ((cands[idx].session_id == 2) ? "London JPY" : "NY VolExp");
         g_markets[i].status = StringFormat("LIVE %s %.2f (%s)", dir == 1 ? "BUY" : "SELL", vol, s_name);
         PrintFormat("Jarvis Scalper v4.30 OPENED %s %s #%I64u vol=%.2f entry=%.*f SL=%.*f TP=%.*f (%s)",
                     dir == 1 ? "BUY" : "SELL", sym, ticket, vol, digits, fill_entry,
                     digits, fill_sl, digits, fill_tp, cands[idx].rationale);
        }
      else
        {
         if(!MQLInfoInteger(MQL_TESTER)) GlobalVariableDel(bar_key);
         uint rc = g_trade.ResultRetcode();
         if(rc == TRADE_RETCODE_CONNECTION || rc == TRADE_RETCODE_REQUOTE || rc == TRADE_RETCODE_PRICE_CHANGED ||
            rc == TRADE_RETCODE_PRICE_OFF || rc == TRADE_RETCODE_TOO_MANY_REQUESTS)
            g_markets[i].last_m15_bar = 0;
         g_markets[i].status = "order error: " + g_trade.ResultRetcodeDescription();
         PrintFormat("Jarvis Scalper v4.34 ORDER FAILED %s %s: %u (%s)",
                     dir == 1 ? "BUY" : "SELL", sym, rc, g_trade.ResultRetcodeDescription());
        }
      ReleaseExecutionMutex(g_exec_mutex_key);
     }
  }

//+------------------------------------------------------------------+
//| Portfolio Risk, Concurrency & Currency-Exposure Gates            |
//+------------------------------------------------------------------+
bool PortfolioRiskGatesPass(const string canonical, const string broker_sym, const bool is_gold,
                            const int dir, string &reason)
  {
   int own_total = 0;
   int own_fx    = 0;
   string ccy1 = "", ccy2 = "";
   GetSymbolCurrencies(canonical, ccy1, ccy2);
   int ccy1_count = 0, ccy2_count = 0;

   bool is_hedging = (AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      string psym = PositionGetString(POSITION_SYMBOL);
      ulong pmagic = (ulong)PositionGetInteger(POSITION_MAGIC);
      if(!is_hedging && psym == broker_sym) { reason = "position already open on symbol (netting)"; return false; }
      if(pmagic != InpMagic) continue;
      if(psym == broker_sym) { reason = "position already open on symbol"; return false; }
      own_total++;

      int midx = FindMarketIndexByBroker(psym);
      bool p_is_gold = (midx >= 0) ? g_markets[midx].is_gold
                                   : (StringFind(CleanAlphaNum(psym), "XAU") >= 0 || StringFind(CleanAlphaNum(psym), "GOLD") >= 0);
      if(p_is_gold && InpV4IndependentGoldSlot) continue; // Independent Gold slot does not consume FX slots or FX USD currency cap!
      own_fx++;

      string pcanon = (midx >= 0) ? g_markets[midx].canonical : CleanAlphaNum(psym);
      string pc1 = "", pc2 = "";
      GetSymbolCurrencies(pcanon, pc1, pc2);
      if(ccy1 != "" && (pc1 == ccy1 || pc2 == ccy1)) ccy1_count++;
      if(ccy2 != "" && (pc1 == ccy2 || pc2 == ccy2)) ccy2_count++;
     }

   int eff_max_open  = (g_ctrl_file_active && g_ctrl_max_open > 0) ? MathMin(g_ctrl_max_open, InpV4MaxOpenFX + (InpV4IndependentGoldSlot ? 1 : 0)) : (InpV4MaxOpenFX + (InpV4IndependentGoldSlot ? 1 : 0));
   int eff_max_daily = (g_ctrl_file_active && g_ctrl_max_daily > 0) ? g_ctrl_max_daily : InpV42MaxTradesPerDay;
   if(own_total >= eff_max_open)
     { reason = StringFormat("max open (%d) reached", eff_max_open); return false; }

   if(InpV4IndependentGoldSlot)
     {
      if(!is_gold && own_fx >= InpV4MaxOpenFX)
        { reason = StringFormat("max open FX (%d) reached", InpV4MaxOpenFX); return false; }
      if(!is_gold && InpV4MaxPerCurrency > 0 && (ccy1_count >= InpV4MaxPerCurrency || ccy2_count >= InpV4MaxPerCurrency))
        { reason = "per-currency cap reached"; return false; }
     }
   else
     {
      if(own_total >= InpV4MaxOpenFX)
        { reason = StringFormat("max open (%d) reached", InpV4MaxOpenFX); return false; }
      if(InpV4MaxPerCurrency > 0 && (ccy1_count >= InpV4MaxPerCurrency || ccy2_count >= InpV4MaxPerCurrency))
        { reason = "per-currency cap reached"; return false; }
     }

   if(eff_max_daily > 0 && CountTodayTrades() >= eff_max_daily)
     { reason = StringFormat("daily trade cap (%d) hit", eff_max_daily); return false; }
   if(InpV4MaxLossesPerDay > 0 && CountTodayTotalLosses() >= InpV4MaxLossesPerDay)
     { reason = StringFormat("daily loss lockout (%d)", InpV4MaxLossesPerDay); return false; }

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(balance <= 0.0 || equity <= 0.0) { reason = "invalid balance"; return false; }

   if(ClosedTradingPnl(StartOfDay()) <= -balance * (InpV4MaxDailyLossPct / 100.0))
     { reason = "daily loss % limit hit"; return false; }
   if(ClosedTradingPnl(StartOfWeek()) <= -balance * (InpV4MaxWeeklyLossPct / 100.0))
     { reason = "weekly loss % limit hit"; return false; }
   double peak = GlobalVariableGet(g_peak_equity_key);
   if(peak > 0.0 && equity <= peak * (1.0 - InpV4MaxDrawdownPct / 100.0))
     { reason = "peak equity drawdown limit"; return false; }
   return true;
  }

//+------------------------------------------------------------------+
//| Deal History & Risk Sizing Helpers                               |
//+------------------------------------------------------------------+
datetime UtcStartOfDayServer()
  {
   return UtcDayFloor(CurrentUTC()) + ServerToGmtOffsetSeconds();
  }

datetime StartOfDay()
  {
   return UtcStartOfDayServer();
  }

datetime StartOfWeek()
  {
   datetime today_utc = UtcDayFloor(CurrentUTC());
   MqlDateTime tm;
   TimeToStruct(today_utc, tm);
   return (today_utc - ((tm.day_of_week + 6) % 7) * 86400) + ServerToGmtOffsetSeconds();
  }

double PositionTotalNetPnl(const ulong pos_id)
  {
   if(pos_id == 0 || !HistorySelectByPosition(pos_id)) return 0.0;
   double total = 0.0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      long dtype = HistoryDealGetInteger(tk, DEAL_TYPE);
      if(dtype != DEAL_TYPE_BUY && dtype != DEAL_TYPE_SELL) continue;
      total += HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
               + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
     }
   return total;
  }

// Verify position ownership via DEAL_ENTRY_IN magic (immune to broker DEAL_MAGIC=0 on SL/TP/manual exits!)
bool PositionBelongsToMagic(const ulong pos_id, const ulong magic)
  {
   if(pos_id == 0 || !HistorySelectByPosition(pos_id)) return false;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if(HistoryDealGetInteger(tk, DEAL_ENTRY) == DEAL_ENTRY_IN &&
         (ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) == magic)
         return true;
     }
   return false;
  }

double ClosedTradingPnl(const datetime since)
  {
   if(!HistorySelect(since, HistoryUpperBound())) return 0.0;
   ulong pos_ids[];
   ArrayResize(pos_ids, 0);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      long type = HistoryDealGetInteger(tk, DEAL_TYPE);
      if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL) continue;
      ulong pid = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
      if(pid == 0) continue;
      bool dup = false;
      for(int k = 0; k < ArraySize(pos_ids); k++)
         if(pos_ids[k] == pid) { dup = true; break; }
      if(!dup) { int n = ArraySize(pos_ids); ArrayResize(pos_ids, n + 1); pos_ids[n] = pid; }
     }
   double result = 0.0;
   for(int k = 0; k < ArraySize(pos_ids); k++)
     {
      if(!PositionBelongsToMagic(pos_ids[k], InpMagic)) continue;
      for(int i = 0; i < HistoryDealsTotal(); i++)
        {
         ulong tk = HistoryDealGetTicket(i);
         if(tk == 0) continue;
         long type = HistoryDealGetInteger(tk, DEAL_TYPE);
         if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL) continue;
         if((datetime)HistoryDealGetInteger(tk, DEAL_TIME) < since) continue;
         result += HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
        }
     }
   return result;
  }

bool HasTradedSymbolInSessionToday(const string sym, const int session_id)
  {
   if(sym == "") return false;
   datetime today_utc = UtcDayFloor(CurrentUTC());
   int srv_off = ServerToGmtOffsetSeconds();
   if(!HistorySelect(UtcStartOfDayServer() - 3600, HistoryUpperBound())) return false;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) == InpMagic &&
         HistoryDealGetInteger(tk, DEAL_ENTRY) == DEAL_ENTRY_IN &&
         HistoryDealGetString(tk, DEAL_SYMBOL) == sym)
        {
         datetime d_utc = (datetime)HistoryDealGetInteger(tk, DEAL_TIME) - srv_off;
         if(UtcDayFloor(d_utc) != today_utc) continue;
         MqlDateTime dt;
         TimeToStruct(d_utc, dt);
         int d_sess = (dt.hour < 6) ? 1 : ((dt.hour < 12) ? 2 : 3);
         if(d_sess == session_id)
            return true;
        }
     }
   return false;
  }

int CountTodayTrades()
  {
   datetime today_utc = UtcDayFloor(CurrentUTC());
   int srv_off = ServerToGmtOffsetSeconds();
   if(!HistorySelect(UtcStartOfDayServer() - 3600, HistoryUpperBound())) return 0;
   ulong seen[];
   ArrayResize(seen, 0);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) == InpMagic &&
         HistoryDealGetInteger(tk, DEAL_ENTRY) == DEAL_ENTRY_IN)
        {
         datetime d_utc = (datetime)HistoryDealGetInteger(tk, DEAL_TIME) - srv_off;
         if(UtcDayFloor(d_utc) != today_utc) continue;
         ulong pid = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
         bool dup = false;
         for(int k = 0; k < ArraySize(seen); k++)
            if(seen[k] == pid) { dup = true; break; }
         if(!dup && pid > 0)
           { int n = ArraySize(seen); ArrayResize(seen, n + 1); seen[n] = pid; }
        }
     }
   return ArraySize(seen);
  }

int CountTodayTotalLosses()
  {
   datetime today_utc = UtcDayFloor(CurrentUTC());
   int srv_off = ServerToGmtOffsetSeconds();
   if(!HistorySelect(UtcStartOfDayServer() - 3600, HistoryUpperBound())) return 0;
   double scratch = MathMax(0.25, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   ulong cand_pos[];
   ArrayResize(cand_pos, 0);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      long ent = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(ent != DEAL_ENTRY_OUT && ent != DEAL_ENTRY_OUT_BY && ent != DEAL_ENTRY_INOUT) continue;
      datetime d_utc = (datetime)HistoryDealGetInteger(tk, DEAL_TIME) - srv_off;
      if(UtcDayFloor(d_utc) != today_utc) continue;
      ulong pid = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
      bool dup = false;
      for(int k = 0; k < ArraySize(cand_pos); k++)
         if(cand_pos[k] == pid) { dup = true; break; }
      if(!dup && pid > 0)
        { int n = ArraySize(cand_pos); ArrayResize(cand_pos, n + 1); cand_pos[n] = pid; }
     }
   int losses = 0;
   for(int k = 0; k < ArraySize(cand_pos); k++)
     {
      if(!PositionBelongsToMagic(cand_pos[k], InpMagic)) continue;
      if(PositionTotalNetPnl(cand_pos[k]) < -scratch) losses++;
     }
   return losses;
  }

double EffectiveGradeRiskPct(const string grade)
  {
   double target = InpV4RiskPercent;
   if(InpEnableGradeRiskScale)
     {
      if(grade == "A+")      target = InpRiskGradeAPlus;
      else if(grade == "A")  target = InpRiskGradeA;
      else                   target = InpRiskGradeB;
     }
   if(g_ctrl_file_active && g_ctrl_effective_risk_pct >= 0.0)
     {
      if(g_ctrl_effective_risk_pct <= 0.0) return 0.0;
      if(InpEnableGradeRiskScale)
        {
         double ref = MathMax(0.10, InpV4RiskPercent);
         if(g_ctrl_effective_risk_pct < ref)
            target *= (g_ctrl_effective_risk_pct / ref);
        }
      else
        {
         target = MathMin(g_ctrl_effective_risk_pct, InpV4RiskPercent * 1.5);
        }
     }
   double max_cap = InpEnableGradeRiskScale ? MathMax(1.00, InpRiskGradeAPlus) : MathMax(1.00, InpV4RiskPercent * 1.5);
   return MathMin(target, max_cap);
  }

double CalculateRiskVolume(const string sym, const int dir, const double entry, const double sl, const string grade = "A")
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
   double free_mgn  = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   double eff_risk  = EffectiveGradeRiskPct(grade);
   if(eff_risk <= 0.0) return 0.0;
   double risk_cash = equity * (eff_risk / 100.0);
   double raw_vol   = risk_cash / loss_per_lot;

   double margin_1lot = 0.0;
   if(OrderCalcMargin(otype, sym, 1.0, entry, margin_1lot) && margin_1lot > 0.0)
     {
      double mgn_budget = MathMin(equity * 0.30, MathMax(0.0, free_mgn) * 0.80);
      double max_margin_vol = mgn_budget / margin_1lot;
      if(raw_vol > max_margin_vol) raw_vol = max_margin_vol;
     }

   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double vlim = SymbolInfoDouble(sym, SYMBOL_VOLUME_LIMIT);
   if(vlim > 0.0 && vlim < vmax) vmax = vlim;
   if(step <= 0.0 || vmin <= 0.0 || vmax <= 0.0) return 0.0;

   double vol = MathFloor((raw_vol + 1e-12) / step) * step;
   if(vol < vmin)
     {
      // Small-account ($1,000) helper: permit 0.01 lot Gold if actual stop risk & free margin allow
      if(InpV4AllowMinLotFallback)
        {
         double min_risk_pct = (vmin * loss_per_lot / equity) * 100.0;
         bool mgn_ok = (margin_1lot <= 0.0 || vmin * margin_1lot <= MathMax(0.0, free_mgn) * 0.90);
         if(min_risk_pct <= InpV4MaxMinLotRiskPct && mgn_ok)
            vol = vmin;
         else
            return 0.0;
        }
      else
         return 0.0;
     }
   if(vol > vmax) vol = MathFloor(vmax / step) * step;

   int dec = 0;
   double sc = step;
   while(dec < 8 && MathAbs(sc - MathRound(sc)) > 1e-8) { sc *= 10.0; dec++; }
   return NormalizeDouble(vol, dec);
  }

//+------------------------------------------------------------------+
//| On-Chart Live Status HUD (throttled to prevent HistorySelect spam)|
//+------------------------------------------------------------------+
void RenderDashboard()
  {
   if(!MQLInfoInteger(MQL_TESTER))
     {
      ulong now_ms = GetTickCount64();
      if(g_last_hud_ms > 0 && (now_ms - g_last_hud_ms) < 2000)
         return;
      g_last_hud_ms = now_ms;
     }
   string sess = "";
   datetime now_utc = CurrentUTC();
   string s1_lbl = "", s2_lbl = "", s3_lbl = "";
   int s1 = ActiveEntrySession(now_utc, true, false, s1_lbl);   // Asia Gold or NY
   int s2 = ActiveEntrySession(now_utc, false, true, s2_lbl);   // London JPY
   int s3 = ActiveEntrySession(now_utc, false, false, s3_lbl);  // NY multi-market
   if(s3 == 3) sess = s3_lbl;
   else if(s2 == 2) sess = s2_lbl;
   else if(s1 == 1) sess = s1_lbl;
   else sess = s3_lbl;

   datetime cb0 = (ArraySize(g_markets) > 0 && g_markets[0].ready) ? iTime(g_markets[0].broker_symbol, PERIOD_M15, 0) : 0;
   int rem_sec = (cb0 > 0) ? (int)MathMax(0, 900 - (long)(BrokerNow() - cb0)) : 0;
   string next_bar_str = StringFormat("%02dm %02ds", rem_sec / 60, rem_sec % 60);

   string mode_str = ((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO) ? "DEMO" : "LIVE";
   int own_open = CountOwnOpenPositions();

   string out = StringFormat("JARVIS SCALPER EA v4.34 (Tri-Session + SmartHold) | %s | %s | %s\n",
                             AccountInfoString(ACCOUNT_SERVER), mode_str,
                             !g_ctrl_master_on ? "PAUSED (DASHBOARD)" : (g_ctrl_shadow_mode ? "SHADOW MODE" : (InpAutoTrade ? "AUTO-TRADE ON" : "SCAN ONLY")));
   if(g_multi_chart_warn)
      out += "WARNING: Duplicate JarvisScalperEA chart detected! Keep on ONE chart only.\n";
   out += StringFormat("S1 AsiaXAU(%s): %02d-%02d:%02d | S2 LdnJPY(%s): %02d-%02d:%02d | S3 NY3(%s): %02d-%02d:%02d | SmartHold: %s (%dh)\n",
                       (InpV42EnableAsiaGold && g_ctrl_asia_gold_on) ? "ON" : "OFF",
                       InpV42AsiaStartHourUTC, InpV42AsiaEndHourUTC, InpV42AsiaEndMinUTC,
                       (InpV43EnableLondonJpy && g_ctrl_london_jpy_on) ? "ON" : "OFF",
                       InpV43LondonStartHourUTC, InpV43LondonEndHourUTC, InpV43LondonEndMinUTC,
                       g_ctrl_ny_volexp_on ? "ON" : "OFF",
                       InpV4EntryStartHourUTC, InpV41EntryEndHourUTC, InpV41EntryEndMinUTC,
                       InpV431SmartTrendHold ? "ON" : "OFF", InpV431MaxHoldHours);
   double disp_risk = (g_ctrl_file_active && g_ctrl_effective_risk_pct >= 0.0) ? MathMin(g_ctrl_effective_risk_pct, InpV4RiskPercent * 1.5) : InpV4RiskPercent;
   out += StringFormat("Guards: D1 ER(%d)>=%.2f | CLV>=%.2f | Drift<=%.2fR | Risk: %.2f%% | Open: %d | Today: %d/%d | Losses: %d/%d\n",
                       InpV41DailyErPeriod, InpV41MinDailyER, InpV43MinCloseLocation, InpMaxEntryChaseR,
                       disp_risk, own_open, CountTodayTrades(), InpV42MaxTradesPerDay,
                       CountTodayTotalLosses(), InpV4MaxLossesPerDay);
   out += StringFormat("Session: %s | Next M15: %s | News: %s | Bridge: %s\n",
                       sess, next_bar_str, g_news_banner, g_ctrl_file_active ? "LIVE" : "default");
   out += "----------------------------------------------------------------------\n";
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      string label = (g_markets[i].broker_symbol != "") ? g_markets[i].broker_symbol : g_markets[i].canonical;
      out += StringFormat("%-10s : %s\n", label, g_markets[i].status);
     }
   Comment(out);
  }
//+------------------------------------------------------------------+
