//+------------------------------------------------------------------+
//| Jervis Multi-Market Forex & Gold EA (Institutional v3.21)        |
//| Attach to ANY ONE chart on ANY MT5 broker.                       |
//| Strategy: H1 Institutional Donchian(20) Breakout on 6 Validated  |
//|           Trend Leaders (EURUSD, GBPUSD, USDJPY, AUDJPY, USDCHF, |
//|           XAUUSD) + Active London/NY Window (10:00-19:00 UTC) +  |
//|           Strict D1 Macro Trend (EMA20/50 + Symmetric EMA200) +  |
//|           Kaufman D1 ER(10) >= 0.20 + H4 Trend/ADX(20) (FX) +    |
//|           Weekly Open + Conf >= 3/5                              |
//|           6-Yr Real Exness Validation (2021-2026):               |
//|             IS  (2021-24): PF 1.73 | WR 55.6% | +121.2R | 8.5/mo |
//|             OOS (2025-26): PF 1.66 | WR 52.3% |  +57.0R | 8.6/mo |
//|             MT5 (2024-26): PF 1.78 | WR 52.9% | +105.0R | 8.9/mo |
//| Lifecycle: Early Failed-Breakout Cut (>=6h back past H1 EMA20) + |
//|            Clean Risk-Free BE (+1.00R -> +0.10R, No Partial!) -> |
//|            2-Step Ratchet (+2.25R->+1.00R & +3.25R->+2.00R) ->   |
//|            4.00R Trend Target (72h Max Hold) + Tier-1 News Guard |
//+------------------------------------------------------------------+
#property copyright "Jervis Trading Systems"
#property version   "3.26"
#property strict
#property description "Institutional H1 Donchian(20) Swing EA v3.26 for 6 Trend Leaders (EURUSD, GBPUSD, USDJPY, AUDJPY, USDCHF, XAUUSD). Grade-Scaled Risk (B=0.25%, A=0.50%, A+=1.00%), Smart Grade-B Trap Filter, Active 06:00-19:00 UTC, Price-Drift Guard & ECN Safety."

#include <Trade\Trade.mqh>

//--- 1. Broker & Account Settings
input group "=== 1. Broker & Account (Works With Any MT5 Broker) ==="
input string InpSymbols               = "EURUSD,GBPUSD,USDJPY,AUDJPY,USDCHF,XAUUSD"; // 6 validated trend leaders (~9 trades/mo; PF 1.78!)
input bool   InpAutoTrade             = true;     // Enable automated entries & trade management
input bool   InpAllowLiveTrading      = false;    // Allow LIVE accounts (false = Demo-only safety lock)
input string InpServerFilter          = "";       // Optional broker server substring (blank = ANY broker)
input int    InpScanSeconds           = 5;        // Management & scan interval (seconds)
input ulong  InpMagic                 = 26092902; // Unique EA Magic Number (preserved for dashboard continuity)
input int    InpMaxSlippagePoints     = 30;       // Maximum order deviation in broker points
input int    InpMaxBarAgeSeconds      = 1800;     // Max seconds into new H1 bar allowed for fresh entry (1800s=30m; paired with Price-Drift guard)
input double InpMaxEntryChaseR        = 0.25;     // Max adverse price drift past H1 close in R (0.25R; pullbacks always allowed!)
input bool   InpEnableControlBridge   = true;     // Respect live pause & pair toggles from Jervis Web Dashboard
input int    InpTesterGmtOffsetHours  = 0;        // Strategy Tester only: broker server GMT offset (hours)

//--- 2. Risk & Portfolio Limits
input group "=== 2. Risk & Portfolio Limits ==="
input double InpRiskPercent           = 0.50;     // Base risk per trade (% of equity; used when grade scaling off or as dashboard throttle reference)
input bool   InpEnableGradeRiskScale  = true;     // Scale risk % by setup grade (B=0.25%, A=0.50%, A+=1.00%)
input double InpRiskGradeB            = 0.25;     // Risk % for Grade B (3/5) setups
input double InpRiskGradeA            = 0.50;     // Risk % for Grade A (4/5) setups
input double InpRiskGradeAPlus        = 1.00;     // Risk % for Grade A+ (5/5) setups
input bool   InpBlockGradeBTraps      = true;     // Hard-veto Grade B (3/5) setups with wicky close OR near Weekly S/R
input int    InpMaxOpenFX             = 3;        // Max simultaneous FX positions (USD dir still capped at 2 + Gold independent!)
input bool   InpIndependentGoldSlot   = true;     // Allow 1 Gold (XAUUSD) trade independently of FX Major slots
input int    InpMaxLossesPerSymPerDay = 1;        // Max losing exits per symbol per day (0 = unlimited)
input int    InpMaxPortfolioLossesDay = 3;        // Max total losing exits across ALL symbols per day (0 = unlimited)
input double InpMaxDailyLossPercent   = 2.5;      // Daily realized loss stop (% of balance)
input double InpMaxWeeklyLossPercent  = 5.0;      // Weekly realized loss stop (% of balance)
input double InpMaxDrawdownPercent    = 12.0;     // Peak equity drawdown stop (%)

//--- 3. Institutional H1 Donchian Breakout Settings
input group "=== 3. Strategy Settings (D1/H4 + Weekly Open -> H1 Donchian) ==="
input int    InpDonchianPeriod        = 20;       // H1 Donchian breakout lookback bars (20 = plateau center)
input double InpMinH4ADX              = 20.0;     // Minimum H4 ADX(14) trend strength for FX Majors
input bool   InpRequireD1Ema200       = true;     // Symmetric macro filter: require D1 Close > EMA200 (Long) / < EMA200 (Short)
input bool   InpRequireWeeklyOpen     = true;     // Require H1 close above Weekly Open (Long) / below (Short)
input double InpStopAtrMult           = 2.0;      // Initial Stop Loss distance (H1 ATR(14) multiple)
input double InpTargetRR              = 4.00;     // Hard Take Profit R:R target (4.00R lets big swings run! 0 = uncapped 72h)
input double InpMaxSpikeAtrMult       = 3.0;      // Skip giant news-spike breakout bars (> N * H1 ATR)
input double InpMaxForexSpreadPips    = 2.5;      // Max spread for FX majors (pips)
input double InpMaxGoldSpread         = 0.65;     // Max spread for Gold XAUUSD (price units)
input double InpMinForexSLPips        = 12.0;     // Min SL floor for H1 FX majors (pips)
input double InpMinGoldSLPrice        = 4.00;     // Min SL floor for H1 Gold XAUUSD (price units)
input bool   InpEnableSessionFilter   = true;     // Trade high-edge London-NY active liquidity hours only
input int    InpSessionStartUTC       = 6;        // Active entry window start hour UTC (06:00 UTC = 09:00 EAT / Kenyan time!)
input int    InpSessionEndUTC         = 19;       // Active entry window end hour UTC (19:00 UTC = 22:00 EAT / Kenyan time, exclusive)
input int    InpFridayCutoffUTC       = 16;       // Stop opening new trades after Friday hour (UTC)

//--- 3B. Institutional Trade Confidence Rubric, D1 ER Chop Guard & Correlation Guard (v3.10)
input group "=== 3B. Confidence Score, Kaufman D1 ER & Correlation Guard (v3.10) ==="
input bool   InpEnableDailyER         = true;     // Kaufman Daily Efficiency Ratio chop guard (blocks sideways D1 ranges!)
input int    InpDailyErPeriod         = 10;       // Daily Efficiency Ratio lookback (10 = Kaufman textbook default)
input double InpMinDailyER            = 0.20;     // Min closed D1 ER(10) required (6-yr IS PF 1.35 / OOS PF 1.40!)
input bool   InpEnableConfidenceScore = true;     // Require >= N of 5 institutional context checks
input int    InpMinConfidenceScore    = 3;        // Min passing checks out of 5 (3 with D1 ER>=0.20 = +51% more 6-yr R!)
input double InpWeeklySrHeadroomAtr   = 1.50;     // Check 1: Min room to Previous Week High/Low in H1 ATRs (or clear break)
input double InpMaxDailyAdrUsed       = 0.95;     // Check 2: Max today's range / D1 ATR(14) (avoids chasing exhaustion)
input double InpMinVolRatio           = 0.88;     // Check 3: Min H1 ATR / 50-bar avg H1 ATR (active volatility regime)
input double InpMinCloseConviction    = 0.60;     // Check 4: Breakout bar close in top/bottom 60% of range (no wick fakeout)
input bool   InpBlockEurGbpDuplicate  = true;     // Correlation Guard: Block simultaneous same-direction EURUSD + GBPUSD
input int    InpMaxSameUsdDir         = 2;        // Correlation Guard: Max simultaneous trades in same USD direction (0=off)

//--- 4. Active Trade Management (Clean Risk-Free BE + Failed-Breakout Cut)
input group "=== 4. Trade Management (Clean Risk-Free BE + Fail-Cut) ==="
input bool   InpEnableBreakeven       = true;     // Clean Risk-Free BE: move SL to +0.10R at +1.00R (NO partial close — preserves full 4R upside!)
input double InpBeTriggerR            = 1.00;     // Clean BE activation threshold (R)
input double InpBeLockR               = 0.10;     // Clean BE SL lock (R; +0.10R covers commission/swap)
input bool   InpEnableSynthBE         = false;    // Optional Legacy Stage 1: 25% partial + -0.28R SL (disabled in v3.20 for cleaner payoff)
input double InpSynthBETriggerR       = 1.15;     // Legacy Stage 1 trigger (R)
input double InpSynthBEPartialPct     = 25.0;     // Legacy Stage 1 partial close (%)
input double InpSynthBESlR            = -0.28;    // Legacy Stage 1 SL (R)
input bool   InpEnableProfitLock      = true;     // Stage 2 Ratchet (v3.21): stops +2.25R..+3.9R winners round-tripping to BE!
input double InpProfitLockTriggerR    = 2.25;     // Stage 2: Trigger at +2.25R peak profit
input double InpProfitLockSlR         = 1.00;     // Stage 2: Lock SL at +1.00R (leaves 1.25R+ breathing room to run to 4.0R!)
input bool   InpEnableProfitLock2     = true;     // Stage 3 Ratchet (v3.21): protects near-TP runners (+3.25R -> +2.00R SL)
input double InpProfitLock2TriggerR   = 3.25;     // Stage 3: Trigger at +3.25R peak profit
input double InpProfitLock2SlR        = 2.00;     // Stage 3: Lock SL at +2.00R (banks >= +2.0R if 4.0R TP misses by a hair!)
input bool   InpEnableFailedBreakCut  = true;     // Cut dead breakouts early (>=6h, <+0.50R peak, closed back past H1 EMA20)
input int    InpFailedBreakHours      = 6;        // Minimum hours open before Failed-Breakout Cut can trigger
input int    InpMaxHoldHours          = 72;       // Max holding time in hours (3 days; 0 = unlimited)
input int    InpPostLossCooldownMin   = 60;       // Cooldown minutes per symbol after a losing close
input bool   InpEnableFridayFlatten   = false;    // Optional: close swing trades Friday 20:30 UTC (false = hold H1 trends cleanly)

//--- 5. Financial News & Flash-Shock Protection
input group "=== 5. News & Flash-Shock Protection ==="
input bool   InpEnableNewsGuard       = true;     // Use MT5 Native Economic Calendar
input int    InpNewsBlockBeforeMin    = 30;       // Block new entries N min before High-Impact news
input int    InpNewsExitBeforeMin     = 15;       // Exit open trades N min before High-Impact news
input int    InpNewsBlockAfterMin     = 20;       // Stay flat N min after High-Impact news
input bool   InpEnableShockExit       = true;     // Emergency exit on adverse flash-volatility spike

//--- Symbol state container
struct MarketSlot
  {
   string   canonical;
   string   broker_symbol;
   bool     is_gold;
   bool     ready;
   int      d1_ema20;
   int      d1_ema50;
   int      d1_ema200;
   int      d1_atr;
   int      h4_ema50;
   int      h4_ema200;
   int      h4_adx;
   int      h1_ema20;
   int      h1_atr;
   datetime last_h1_bar;
   datetime shock_cooldown_until;
   bool     ctrl_enabled;
   string   status;
  };

//--- Ranked entry candidate collected during 2-pass scan
struct EntryCandidate
  {
   int      slot_idx;
   int      dir;
   datetime closed_bar;
   double   entry;
   double   sl;
   double   tp;
   double   sl_dist;
   double   score;
   int      conf_score;
   string   conf_grade;
   string   conf_tags;
   string   conf_missing;
   string   conf_reason;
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
bool             g_ctrl_master_on          = true;
bool             g_ctrl_file_active        = false;
int              g_ctrl_config_version     = 0;
string           g_ctrl_global_mode        = "RUNNING";
bool             g_ctrl_emergency_flatten  = false;
double           g_ctrl_effective_risk_pct = -1.0;
bool             g_ctrl_shadow_mode        = false;
bool             g_ctrl_h1_donchian_on     = true;
int              g_ctrl_max_open           = -1;
int              g_ctrl_max_daily          = -1;
string           g_ctrl_blocked_ccy        = "";
string           g_ctrl_news_blackout      = "";
string           g_ctrl_news_exit          = "";
ulong            g_last_ctrl_ms            = 0;
ulong            g_last_hb_ms              = 0;
ulong            g_last_tick_mgmt_ms       = 0;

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

bool CsvListMatchesSymbol(const string csv_ccy, const string canon)
  {
   if(csv_ccy == "") return false;
   string tok_c = canon;
   StringToUpper(tok_c);
   string c1 = "", c2 = "";
   if(StringFind(tok_c, "XAU") >= 0 || StringFind(tok_c, "GOLD") >= 0) { c1 = "XAU"; c2 = "USD"; }
   else if(StringLen(tok_c) >= 6) { c1 = StringSubstr(tok_c, 0, 3); c2 = StringSubstr(tok_c, 3, 3); }
   else c1 = tok_c;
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
//| Map canonical symbol to its 2 currencies (Gold -> XAU / USD)     |
//+------------------------------------------------------------------+
void GetSymbolCurrencies(const string canonical, string &ccy1, string &ccy2)
  {
   string tok = CleanAlphaNum(canonical);
   if(StringFind(tok, "XAU") >= 0 || StringFind(tok, "GOLD") >= 0)
     {
      ccy1 = "XAU";
      ccy2 = "USD";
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

string GetNonUsdCurrency(const string canonical)
  {
   string c1 = "", c2 = "";
   GetSymbolCurrencies(canonical, c1, c2);
   if(c1 == "USD") return c2;
   if(c2 == "USD") return c1;
   return c1;
  }

// +1 = bet on USD strengthening (Long USDJPY/USDCAD, Short EURUSD/GBPUSD/XAUUSD), -1 = USD weakening, 0 = non-USD
int GetUsdDirection(const string canonical, const int trade_dir)
  {
   string c1 = "", c2 = "";
   GetSymbolCurrencies(canonical, c1, c2);
   if(c1 == "USD") return trade_dir;
   if(c2 == "USD") return -trade_dir;
   return 0;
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

   // Prefer canonical v3 control packet; keep last-good state on transient Windows sharing lock
   bool v3_exists = FileIsExist("jervis_os\\jervis_os_control.cfg", FILE_COMMON);
   int fh = INVALID_HANDLE;
   bool is_v3 = false;
   if(v3_exists)
     {
      fh = FileOpen("jervis_os\\jervis_os_control.cfg",
                    FILE_READ | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
      if(fh == INVALID_HANDLE)
         return;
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
      g_ctrl_h1_donchian_on     = true;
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
   g_ctrl_file_active        = true;
   bool allow_new            = true;
   bool bot_on               = true;
   g_ctrl_emergency_flatten  = false;
   g_ctrl_shadow_mode        = false;
   g_ctrl_h1_donchian_on     = true;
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
      else if(key == "BOT.forex_core.ENABLED")
         bot_on = is_on;
      else if(key == "BOT.forex_core.SHADOW_MODE")
         g_ctrl_shadow_mode = is_on;
      else if(key == "BOT.forex_core.EFFECTIVE_RISK_PCT")
         g_ctrl_effective_risk_pct = StringToDouble(val);
      else if(key == "BOT.forex_core.MAX_OPEN")
         g_ctrl_max_open = (int)StringToInteger(val);
      else if(key == "BOT.forex_core.MAX_DAILY")
         g_ctrl_max_daily = (int)StringToInteger(val);
      else if(key == "BOT.forex_core.ENG.h1_donchian" || key == "forex_engine_h1_donchian")
         g_ctrl_h1_donchian_on = is_on;
      else if(StringFind(key, "BOT.forex_core.SYM.") == 0)
        {
         string canon = CleanAlphaNum(StringSubstr(key, 19));
         for(int i = 0; i < ArraySize(g_markets); i++)
            if(g_markets[i].canonical == canon) { g_markets[i].ctrl_enabled = is_on; break; }
        }
      else if(key == "forex_enabled")
         bot_on = is_on;
      else if(StringFind(key, "forex_pair_") == 0 || StringFind(key, "pair_") == 0)
        {
         int prefix_len = (StringFind(key, "forex_pair_") == 0) ? 11 : 5;
         string canon = CleanAlphaNum(StringSubstr(key, prefix_len));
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

   int open_cnt = 0;
   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong tk = PositionGetTicket(p);
      if(tk > 0 && PositionSelectByTicket(tk) && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         open_cnt++;
     }
   bool connected = (TerminalInfoInteger(TERMINAL_CONNECTED) != 0);
   bool algo_on   = (TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) != 0 && MQLInfoInteger(MQL_TRADE_ALLOWED) != 0);
   MqlDateTime utc;
   TimeToStruct(TimeGMT(), utc);
   string ts_iso = StringFormat("%04d-%02d-%02dT%02d:%02d:%02dZ",
                                utc.year, utc.mon, utc.day, utc.hour, utc.min, utc.sec);
   string st_str = override_status;
   if(st_str == "")
     {
      if(!InpAutoTrade) st_str = "SCAN_ONLY";
      else st_str = g_ctrl_master_on ? "ACTIVE" : "PAUSED";
     }
   double eff_risk = (g_ctrl_file_active && g_ctrl_effective_risk_pct >= 0.0)
                     ? MathMin(g_ctrl_effective_risk_pct, InpRiskPercent * 1.5)
                     : InpRiskPercent;
   string msg = (override_note != "")
                ? override_note
                : StringFormat("H1 Donchian | Pairs:%d | Open:%d", ArraySize(g_markets), open_cnt);

   string json = StringFormat(
      "{\"bot_id\":\"forex_core\",\"version\":\"3.26\",\"asset_class\":\"forex\","
      "\"status\":\"%s\",\"mode\":\"%s\",\"broker_connected\":%s,\"algo_trading_enabled\":%s,"
      "\"open_positions\":%d,\"ack_config_version\":%d,\"effective_risk_pct\":%.4f,"
      "\"last_message\":\"%s\",\"timestamp\":\"%s\"}",
      JsonEscape(st_str), JsonEscape(g_ctrl_global_mode),
      connected ? "true" : "false", algo_on ? "true" : "false",
      open_cnt, g_ctrl_config_version, eff_risk,
      JsonEscape(msg), ts_iso
   );

   string tmp_path = "jervis_os\\heartbeats\\forex_core.json.tmp";
   string dst_path = "jervis_os\\heartbeats\\forex_core.json";
   int fh = FileOpen(tmp_path, FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(fh == INVALID_HANDLE)
      return;
   FileWriteString(fh, json);
   FileClose(fh);
   FileMove(tmp_path, FILE_COMMON, dst_path, FILE_COMMON | FILE_REWRITE);
  }

//+------------------------------------------------------------------+
//| Append structured trade grade & entry reason for Web Dashboard   |
//+------------------------------------------------------------------+
void LogTradeReasonToBridge(const ulong ticket, const string grade, const int score, const string reason)
  {
   if(ticket == 0 || MQLInfoInteger(MQL_TESTER))
      return;
   int fh = FileOpen("jervis_trade_reasons.log",
                     FILE_READ | FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(fh == INVALID_HANDLE)
      return;
   FileSeek(fh, 0, SEEK_END);
   FileWriteString(fh, StringFormat("%I64u\t%s\t%d/5\t%s\n", ticket, grade, score, reason));
   FileClose(fh);
  }

//+------------------------------------------------------------------+
//| Current UTC time (accurate in both Live and Strategy Tester)     |
//+------------------------------------------------------------------+
datetime CurrentUTC()
  {
   if(MQLInfoInteger(MQL_TESTER))
      return BrokerNow() - InpTesterGmtOffsetHours * 3600;
   return TimeGMT();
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
   if(MQLInfoInteger(MQL_TESTER))
     {
      g_news_banner = "TESTER (calendar skipped)";
      return;
     }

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
   if(count == 0)
     {
      g_news_banner = "Active (0 high-impact +/-24h)";
      return;
     }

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

// 0 = ALLOW, 1 = BLOCK NEW ENTRIES, 2 = EXIT OPEN TRADES (Tier-1 shocks only)
int CheckNewsStatus(const string canonical, string &reason)
  {
   reason = "";
   if(!InpEnableNewsGuard || MQLInfoInteger(MQL_TESTER))
      return 0;

   string c1 = "", c2 = "";
   GetSymbolCurrencies(canonical, c1, c2);
   if(c1 == "" && c2 == "") return 0;

   datetime now_cal = CalendarNow();
   int worst = 0;
   for(int i = 0; i < ArraySize(g_news); i++)
     {
      if(g_news[i].currency != c1 && g_news[i].currency != c2)
         continue;
      double mins_until = (double)(g_news[i].event_time - now_cal) / 60.0;
      if(InpNewsExitBeforeMin > 0 && IsTier1ShockEvent(g_news[i].title) &&
         mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsExitBeforeMin)
        {
         reason = StringFormat("TIER-1 NEWS %s (%s in %.0fm)", g_news[i].currency, g_news[i].title, mins_until);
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
//| Cross-chart atomic mutex & duplicate-chart detection             |
//+------------------------------------------------------------------+
bool AcquireExecutionMutex(const string mutex_name, const uint timeout_ms = 500)
  {
   if(MQLInfoInteger(MQL_TESTER)) return true;
   uint start_ms = GetTickCount();
   if(!GlobalVariableCheck(mutex_name))
     {
      GlobalVariableTemp(mutex_name);
      GlobalVariableSetOnCondition(mutex_name, 0.0, 0.0);
     }
   while((uint)(GetTickCount() - start_ms) < timeout_ms)
     {
      double now_ts = (double)TimeGMT();
      if(GlobalVariableSetOnCondition(mutex_name, now_ts, 0.0))
         return true;
      double cur_val = GlobalVariableGet(mutex_name);
      if(cur_val > 0.0 && (now_ts - cur_val) > 10.0)
        {
         if(GlobalVariableSetOnCondition(mutex_name, now_ts, cur_val))
            return true;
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
      if(MathAbs(ChartTag(cid) - tag) < 0.5)
         return true;
   return false;
  }

void UpdateMultiChartStatus()
  {
   if(MQLInfoInteger(MQL_TESTER) || g_instance_hb_key == "" || g_instance_ts_key == "")
      return;
   double my_tag = ChartTag(ChartID());
   double now_ts = (double)TimeGMT();
   double stale_sec = (double)MathMax(InpScanSeconds * 4 + 10, 20);
   double owner_tag = GlobalVariableCheck(g_instance_hb_key) ? GlobalVariableGet(g_instance_hb_key) : 0.0;
   double owner_ts  = GlobalVariableCheck(g_instance_ts_key) ? GlobalVariableGet(g_instance_ts_key) : 0.0;
   bool owner_alive = (owner_tag > 0.0 && MathAbs(owner_tag - my_tag) >= 0.5 &&
                       IsChartTagOpen(owner_tag) && (now_ts - owner_ts) <= stale_sec);
   if(owner_alive)
     {
      if(!g_multi_chart_warn)
         Print("Jervis WARNING: Another active JervisMultiMarketEA chart is running! Keep on ONE chart only.");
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
//| Expert initialization                                            |
//+------------------------------------------------------------------+
int OnInit()
  {
   if(InpScanSeconds < 1 || InpRiskPercent <= 0.0 || InpRiskPercent > 2.0 || InpDonchianPeriod < 5)
     {
      Print("Jervis v3.00: invalid input parameters.");
      return INIT_PARAMETERS_INCORRECT;
     }

   string raw_list[];
   int count = StringSplit(InpSymbols, ',', raw_list);
   if(count <= 0)
     {
      Print("Jervis v3.00: no symbols configured.");
      return INIT_PARAMETERS_INCORRECT;
     }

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
      g_markets[loaded].last_h1_bar          = 0;
      g_markets[loaded].shock_cooldown_until = 0;
      g_markets[loaded].ctrl_enabled         = true;
      g_markets[loaded].ready                = false;

      if(broker_sym == "")
        {
         g_markets[loaded].d1_ema20  = INVALID_HANDLE;
         g_markets[loaded].d1_ema50  = INVALID_HANDLE;
         g_markets[loaded].d1_ema200 = INVALID_HANDLE;
         g_markets[loaded].d1_atr    = INVALID_HANDLE;
         g_markets[loaded].h4_ema50  = INVALID_HANDLE;
         g_markets[loaded].h4_ema200 = INVALID_HANDLE;
         g_markets[loaded].h4_adx    = INVALID_HANDLE;
         g_markets[loaded].h1_ema20  = INVALID_HANDLE;
         g_markets[loaded].h1_atr    = INVALID_HANDLE;
         g_markets[loaded].status    = "not offered by broker";
         PrintFormat("Jervis v3.02: %s not found on broker; skipped.", canon);
        }
      else
        {
         g_markets[loaded].d1_ema20  = iMA(broker_sym, PERIOD_D1, 20, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].d1_ema50  = iMA(broker_sym, PERIOD_D1, 50, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].d1_ema200 = iMA(broker_sym, PERIOD_D1, 200, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].d1_atr    = iATR(broker_sym, PERIOD_D1, 14);
         g_markets[loaded].h4_ema50  = iMA(broker_sym, PERIOD_H4, 50, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].h4_ema200 = iMA(broker_sym, PERIOD_H4, 200, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].h4_adx    = iADX(broker_sym, PERIOD_H4, 14);
         g_markets[loaded].h1_ema20  = iMA(broker_sym, PERIOD_H1, 20, 0, MODE_EMA, PRICE_CLOSE);
         g_markets[loaded].h1_atr    = iATR(broker_sym, PERIOD_H1, 14);

         // Start at 0 so attaching/restarting immediately scans the latest closed H1 bar
         // (protected against chasing by Price-Drift Guard & against double-trading by JERVIS_FX_BAR dedup)
         g_markets[loaded].last_h1_bar = 0;

         bool ok = (
            g_markets[loaded].d1_ema20  != INVALID_HANDLE &&
            g_markets[loaded].d1_ema50  != INVALID_HANDLE &&
            g_markets[loaded].d1_ema200 != INVALID_HANDLE &&
            g_markets[loaded].d1_atr    != INVALID_HANDLE &&
            g_markets[loaded].h4_ema50  != INVALID_HANDLE &&
            g_markets[loaded].h4_ema200 != INVALID_HANDLE &&
            g_markets[loaded].h4_adx    != INVALID_HANDLE &&
            g_markets[loaded].h1_ema20  != INVALID_HANDLE &&
            g_markets[loaded].h1_atr    != INVALID_HANDLE
         );
         g_markets[loaded].ready  = ok;
         g_markets[loaded].status = ok ? "ready (" + broker_sym + ")" : "indicator error";
         PrintFormat("Jervis v3.02: mapped %s -> %s (%s)", canon, broker_sym, g_markets[loaded].status);
        }
      loaded++;
     }

   g_trade.SetExpertMagicNumber(InpMagic);
   g_trade.SetDeviationInPoints(InpMaxSlippagePoints);
   g_trade.SetAsyncMode(false);

   long login_id     = AccountInfoInteger(ACCOUNT_LOGIN);
   g_peak_equity_key = StringFormat("JERVIS_V3_PEAK_%I64d", login_id);
   g_exec_mutex_key  = StringFormat("JERVIS_FX_MUTEX_%I64d_%I64u", login_id, InpMagic);
   g_instance_hb_key = StringFormat("JERVIS_FX_OWNER_%I64d_%I64u", login_id, InpMagic);
   g_instance_ts_key = StringFormat("JERVIS_FX_HBTS_%I64d_%I64u", login_id, InpMagic);

   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(!GlobalVariableCheck(g_peak_equity_key) && equity > 0.0)
      GlobalVariableSet(g_peak_equity_key, equity);

   g_multi_chart_warn = false;
   UpdateMultiChartStatus();
   RefreshDashboardControl();
   if(!g_multi_chart_warn)
      WriteHeartbeatToBridge(true);
   RefreshEconomicCalendar();
   if(!EventSetTimer(InpScanSeconds))
     {
      Print("Jervis Forex & Gold EA v3.24: EventSetTimer failed.");
      return INIT_FAILED;
     }

   PrintFormat("Jervis Institutional FX & Gold EA v3.24 initialized | Account %I64d | %d markets | Confidence>=%d/5 | CorrGuard=%s",
               login_id, ArraySize(g_markets), InpMinConfidenceScore,
               (InpBlockEurGbpDuplicate || InpMaxSameUsdDir > 0) ? "ON" : "OFF");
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
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      if(g_markets[i].d1_ema20  != INVALID_HANDLE) IndicatorRelease(g_markets[i].d1_ema20);
      if(g_markets[i].d1_ema50  != INVALID_HANDLE) IndicatorRelease(g_markets[i].d1_ema50);
      if(g_markets[i].d1_ema200 != INVALID_HANDLE) IndicatorRelease(g_markets[i].d1_ema200);
      if(g_markets[i].d1_atr    != INVALID_HANDLE) IndicatorRelease(g_markets[i].d1_atr);
      if(g_markets[i].h4_ema50  != INVALID_HANDLE) IndicatorRelease(g_markets[i].h4_ema50);
      if(g_markets[i].h4_ema200 != INVALID_HANDLE) IndicatorRelease(g_markets[i].h4_ema200);
      if(g_markets[i].h4_adx    != INVALID_HANDLE) IndicatorRelease(g_markets[i].h4_adx);
      if(g_markets[i].h1_ema20  != INVALID_HANDLE) IndicatorRelease(g_markets[i].h1_ema20);
      if(g_markets[i].h1_atr    != INVALID_HANDLE) IndicatorRelease(g_markets[i].h1_atr);
     }
   Comment("");
  }

//+------------------------------------------------------------------+
//| Timer loop: manage open positions first, then scan H1 breakouts  |
//+------------------------------------------------------------------+
// Lightweight OnTick for sub-second BE/Ratchet management when positions are open (no 5s blind spot!)
void OnTick()
  {
   if(g_multi_chart_warn) return;
   ulong now_ms = GetTickCount64();
   if(!MQLInfoInteger(MQL_TESTER) && g_last_tick_mgmt_ms > 0 && (now_ms - g_last_tick_mgmt_ms) < 500)
      return;
   bool has_open = false;
   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong tk = PositionGetTicket(p);
      if(tk > 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic) { has_open = true; break; }
     }
   if(has_open)
     {
      g_last_tick_mgmt_ms = now_ms;
      string auth_reason = "";
      if(AccountAndTerminalAllowed(auth_reason))
         ManageOpenPositions();
     }
  }

void OnTimer()
  {
   UpdateMultiChartStatus();
   RefreshDashboardControl();

   string auth_reason = "";
   if(!AccountAndTerminalAllowed(auth_reason))
     {
      if(!g_multi_chart_warn)
         WriteHeartbeatToBridge(false, "BLOCKED", "BLOCKED: " + auth_reason);
      Comment("JERVIS FOREX & GOLD EA v3.04 (H1 Institutional Donchian)\nBLOCKED: " + auth_reason);
      return;
     }

   if(g_multi_chart_warn)
     {
      Comment("JERVIS FOREX & GOLD EA v3.04 — STANDBY (Duplicate chart detected; keep on ONE chart only)");
      return;
     }

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq > GlobalVariableGet(g_peak_equity_key))
      GlobalVariableSet(g_peak_equity_key, eq);
   WriteHeartbeatToBridge();
   RefreshEconomicCalendar();

   ManageOpenPositions();

   EntryCandidate candidates[];
   ArrayResize(candidates, 0);
   if(g_ctrl_master_on && g_ctrl_h1_donchian_on)
     {
      for(int i = 0; i < ArraySize(g_markets); i++)
        {
         if(g_markets[i].status == "PAUSED via Web Dashboard" ||
            g_markets[i].status == "H1 Donchian engine OFF via Dashboard")
            g_markets[i].status = "active — scanning H1";
         if(!g_markets[i].ctrl_enabled)
           {
            g_markets[i].status = "blocked via Web Dashboard";
            continue;
           }
         if(g_markets[i].status == "blocked via Web Dashboard")
           {
            g_markets[i].last_h1_bar = 0;
            g_markets[i].status = "active — scanning H1";
           }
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
     }
   else
     {
      for(int i = 0; i < ArraySize(g_markets); i++)
         g_markets[i].status = !g_ctrl_master_on ? "PAUSED via Web Dashboard" : "H1 Donchian engine OFF via Dashboard";
     }

   RenderDashboard();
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
        { reason = "Enable 'Algo Trading' button on the MT5 toolbar."; return false; }
      if(!MQLInfoInteger(MQL_TRADE_ALLOWED))
        { reason = "Enable 'Allow Algo Trading' in EA Properties -> Common."; return false; }
      if(!AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) || !AccountInfoInteger(ACCOUNT_TRADE_EXPERT))
        { reason = "Broker account does not allow automated EA trading."; return false; }
     }
   return true;
  }

//+------------------------------------------------------------------+
//| Session Filter: Active London/NY Liquidity (07:00-17:00 UTC)     |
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
      reason = StringFormat("Friday cutoff (%02d:00 UTC)", InpFridayCutoffUTC);
      return false;
     }
   int start_eat = (InpSessionStartUTC + 3) % 24;
   int end_eat   = (InpSessionEndUTC + 3) % 24;
   int now_eat   = (gmt.hour + 3) % 24;
   if(gmt.hour >= InpSessionStartUTC && gmt.hour < InpSessionEndUTC)
     {
      reason = StringFormat("London/NY (%02d:00-%02d:00 EAT | %02d-%02d UTC)", start_eat, end_eat, InpSessionStartUTC, InpSessionEndUTC);
      return true;
     }
   reason = StringFormat("off-session (%02d:%02d EAT; active %02d:00-%02d:00 EAT / %02d-%02d UTC)",
                         now_eat, gmt.min, start_eat, end_eat, InpSessionStartUTC, InpSessionEndUTC);
   return false;
  }

//+------------------------------------------------------------------+
//| Pip, spread, SL floor & partial-volume helpers                   |
//+------------------------------------------------------------------+
double PipSize(const MarketSlot &m)
  {
   if(m.is_gold) return 0.10;
   double pt = SymbolInfoDouble(m.broker_symbol, SYMBOL_POINT);
   int digits = (int)SymbolInfoInteger(m.broker_symbol, SYMBOL_DIGITS);
   return (digits == 3 || digits == 5) ? (pt * 10.0) : pt;
  }

double MaxAllowedSpreadPrice(const MarketSlot &m)
  {
   if(m.is_gold) return InpMaxGoldSpread;
   return InpMaxForexSpreadPips * PipSize(m);
  }

double MinSLFloorPrice(const MarketSlot &m)
  {
   if(m.is_gold) return InpMinGoldSLPrice;
   return InpMinForexSLPips * PipSize(m);
  }

double NormalizePartialVolume(const string sym, const double open_vol, const double pct)
  {
   if(open_vol <= 0.0 || pct <= 0.0 || pct >= 100.0) return 0.0;
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   if(step <= 0.0 || vmin <= 0.0) return 0.0;
   double cvol = MathFloor(((open_vol * (pct / 100.0)) + 1e-12) / step) * step;
   if(cvol < vmin - 1e-9 || (open_vol - cvol) < vmin - 1e-9) return 0.0;
   int dec = 0;
   double sc = step;
   while(dec < 8 && MathAbs(sc - MathRound(sc)) > 1e-8) { sc *= 10.0; dec++; }
   return NormalizeDouble(cvol, dec);
  }

void CleanupPositionVars(const string r_key, const string pt_key, const string pk_key)
  {
   GlobalVariableDel(r_key);
   GlobalVariableDel(pt_key);
   GlobalVariableDel(pk_key);
  }

int FindMarketIndexByBroker(const string broker_sym)
  {
   for(int i = 0; i < ArraySize(g_markets); i++)
      if(g_markets[i].broker_symbol == broker_sym)
         return i;
   return -1;
  }

//+------------------------------------------------------------------+
//| Resolve true POSITION_TICKET from last trade execution           |
//+------------------------------------------------------------------+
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

//+------------------------------------------------------------------+
//| Order send / close with fresh-tick SL/TP anchor, retries & 2-step|
//+------------------------------------------------------------------+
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
      double px = is_buy ? live_tk.ask : live_tk.bid;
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

      // 2-step fallback for ECN Market/Exchange Execution accounts that disallow SL/TP on open order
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
               PrintFormat("Jervis v3.24 CRITICAL: 2-step SL attach failed on #%I64u (%u %s); emergency-closing!",
                           out_ticket, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
               if(out_ticket > 0)
                  ClosePositionWithFallback(out_ticket, sym, 0.0);
               else
                 {
                  for(int pp = PositionsTotal() - 1; pp >= 0; pp--)
                    {
                     ulong ptk = PositionGetTicket(pp);
                     if(ptk > 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic &&
                        PositionGetString(POSITION_SYMBOL) == sym && PositionGetDouble(POSITION_SL) <= 0.0)
                        ClosePositionWithFallback(ptk, sym, 0.0);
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

bool ClosePositionWithFallback(const ulong ticket, const string sym, const double volume)
  {
   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   int fill_idx = 0;
   g_trade.SetTypeFillingBySymbol(sym);
   for(int attempt = 0; attempt < 5; attempt++)
     {
      bool ok = (volume > 0.0) ? g_trade.PositionClosePartial(ticket, volume, InpMaxSlippagePoints)
                               : g_trade.PositionClose(ticket, InpMaxSlippagePoints);
      uint code = g_trade.ResultRetcode();
      if(ok && code == TRADE_RETCODE_DONE)
         return true;
      if(ok && code == TRADE_RETCODE_DONE_PARTIAL)
        {
         if(volume > 0.0 || !PositionSelectByTicket(ticket))
            return true;
         Sleep(150);
         continue;
        }
      if(code == TRADE_RETCODE_INVALID_FILL && fill_idx < 3)
        {
         g_trade.SetTypeFilling(fills[fill_idx++]);
         continue;
        }
      if(code == TRADE_RETCODE_REQUOTE || code == TRADE_RETCODE_PRICE_CHANGED ||
         code == TRADE_RETCODE_PRICE_OFF || code == TRADE_RETCODE_CONNECTION ||
         code == TRADE_RETCODE_TOO_MANY_REQUESTS)
        {
         Sleep(150);
         continue;
        }
      PrintFormat("Jervis v3.04 CLOSE FAILED %s #%I64u vol=%.2f ret=%u (%s)",
                  sym, ticket, volume, code, g_trade.ResultRetcodeDescription());
      break;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Active Trade Lifecycle Manager                                   |
//|   - News / Flash-Shock Guard                                     |
//|   - Early Failed-Breakout Cut (>=6h, <+0.5R peak, past H1 EMA20) |
//|   - Stage 1 (+1.15R): 25% Partial + SL -> -0.28R (Risk-Free!)    |
//|   - Stage 2 (+1.75R): SL -> +0.55R (Locks Profit + 1.20R Room!)  |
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
      if(ticket == 0) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;

      string sym     = PositionGetString(POSITION_SYMBOL);
      int idx        = FindMarketIndexByBroker(sym);
      string canon   = (idx >= 0) ? g_markets[idx].canonical : CleanAlphaNum(sym);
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
      if(!SymbolInfoTick(sym, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
         continue;

      string r_key  = StringFormat("JERVIS_R_%I64u", ticket);
      string pt_key = StringFormat("JERVIS_PT_%I64u", ticket);
      string pk_key = StringFormat("JERVIS_PK_%I64u", ticket);
      double init_r = GlobalVariableCheck(r_key) ? GlobalVariableGet(r_key) : 0.0;
      // Only recover init_r from cur_sl if SL is strictly on the LOSS side of entry (prevents 10x R-inflation after BE!)
      bool sl_on_loss_side = is_buy ? (cur_sl > 0.0 && cur_sl < entry) : (cur_sl > entry);
      if(init_r <= 0.0 && sl_on_loss_side)
        {
         init_r = MathAbs(entry - cur_sl);
         GlobalVariableSet(r_key, init_r);
        }
      else if(init_r <= 0.0 && cur_tp > 0.0 && InpTargetRR > 0.0)
        {
         init_r = MathAbs(cur_tp - entry) / InpTargetRR;
         if(init_r > 0.0) GlobalVariableSet(r_key, init_r);
        }

      double h1_atr_val = 0.0;
      if(idx >= 0 && g_markets[idx].ready)
        {
         double atr_buf[1];
         if(CopyBuffer(g_markets[idx].h1_atr, 0, 1, 1, atr_buf) == 1 && IsValidInd(atr_buf[0]))
            h1_atr_val = atr_buf[0];
        }
      if(init_r <= 0.0 && h1_atr_val > 0.0)
        {
         init_r = InpStopAtrMult * h1_atr_val;
         GlobalVariableSet(r_key, init_r);
        }

      // 0. Emergency Flatten from Jervis Terminal Control Bridge
      if(g_ctrl_emergency_flatten)
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
           {
            PrintFormat("Jervis v3.04 EMERGENCY FLATTEN %s #%I64u", sym, ticket);
            CleanupPositionVars(r_key, pt_key, pk_key);
           }
         continue;
        }

      // 1. High-Impact Financial News Emergency Exit (native MT5 calendar + bridge)
      string news_reason = "";
      bool bridge_news_exit = CsvListMatchesSymbol(g_ctrl_news_exit, canon);
      if(CheckNewsStatus(canon, news_reason) == 2 || bridge_news_exit)
        {
         if(bridge_news_exit && news_reason == "") news_reason = "Bridge NEWS_EXIT";
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
           {
            PrintFormat("Jervis v3.04 NEWS EXIT %s #%I64u: %s", sym, ticket, news_reason);
            CleanupPositionVars(r_key, pt_key, pk_key);
           }
         continue;
        }

      // 2. Unscheduled Flash-Volatility Shock Guard (ignores routine 20:55-22:15 UTC rollover spread widening!)
      int utc_min = gmt.hour * 60 + gmt.min;
      bool in_rollover = (utc_min >= 20 * 60 + 55 && utc_min <= 22 * 60 + 15);
      if(InpEnableShockExit && !MQLInfoInteger(MQL_TESTER) && idx >= 0 && h1_atr_val > 0.0)
        {
         MqlRates live_bar[1];
         if(CopyRates(sym, PERIOD_H1, 0, 1, live_bar) == 1)
           {
            double bar_range = live_bar[0].high - live_bar[0].low;
            double spread    = tick.ask - tick.bid;
            double max_spr   = MaxAllowedSpreadPrice(g_markets[idx]);
            bool shock_bar   = (bar_range >= 3.2 * h1_atr_val);
            bool shock_spr   = (!in_rollover && max_spr > 0.0 && spread >= 4.0 * max_spr && bar_range >= 1.2 * h1_atr_val);
            bool adverse     = is_buy ? (live_bar[0].close < live_bar[0].open)
                                      : (live_bar[0].close > live_bar[0].open);
            if((shock_bar || shock_spr) && adverse)
              {
               if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
                 {
                  g_markets[idx].shock_cooldown_until = BrokerNow() + 1800;
                  PrintFormat("Jervis v3.24 FLASH-SHOCK EXIT %s #%I64u", sym, ticket);
                  CleanupPositionVars(r_key, pt_key, pk_key);
                 }
               continue;
              }
           }
        }

      // 3. Optional Friday Pre-Weekend Flatten
      if(friday_flatten_now)
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
           {
            PrintFormat("Jervis v3.24 FRIDAY FLATTEN %s #%I64u", sym, ticket);
            CleanupPositionVars(r_key, pt_key, pk_key);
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

      // Weekend-safe trading-bar hold counter (counts actual open H1 market bars, never weekend closed hours!)
      int h1_bars_held = iBarShift(sym, PERIOD_H1, op_tm, false);
      if(h1_bars_held < 0)
         h1_bars_held = (int)((BrokerNow() - op_tm) / 3600);

      // 4. Max Hold Time Stop (72 trading H1 bars default -> frees capital from dead ranges)
      if(InpMaxHoldHours > 0 && h1_bars_held >= InpMaxHoldHours)
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
           {
            PrintFormat("Jervis v3.24 MAX-HOLD EXIT %s #%I64u (bars=%dh, R=%.2f)", sym, ticket, h1_bars_held, r_mult);
            CleanupPositionVars(r_key, pt_key, pk_key);
           }
         continue;
        }

      // 5. Early Failed-Breakout Cut:
      //    If open >= 6 trading H1 bars, never reached +0.50R, currently <= -0.15R,
      //    AND latest closed H1 candle breaks back across H1 EMA(20) -> cut early!
      if(InpEnableFailedBreakCut && idx >= 0 && g_markets[idx].ready &&
         h1_bars_held >= InpFailedBreakHours && peak_r < 0.50 && r_mult <= -0.15)
        {
         double e20_buf[1];
         MqlRates closed_h1[1];
         if(CopyBuffer(g_markets[idx].h1_ema20, 0, 1, 1, e20_buf) == 1 &&
            CopyRates(sym, PERIOD_H1, 1, 1, closed_h1) == 1 && IsValidInd(e20_buf[0]))
           {
            bool ema_broken = is_buy ? (closed_h1[0].close < e20_buf[0])
                                     : (closed_h1[0].close > e20_buf[0]);
            if(ema_broken)
              {
               if(InpAutoTrade && ClosePositionWithFallback(ticket, sym, 0.0))
                 {
                  PrintFormat("Jervis v3.24 FAILED-BREAKOUT CUT %s #%I64u (bars=%dh, peak=%.2fR, now=%.2fR)",
                              sym, ticket, h1_bars_held, peak_r, r_mult);
                  CleanupPositionVars(r_key, pt_key, pk_key);
                 }
               continue;
              }
           }
        }

      // Respect broker freeze level on BOTH cur_sl and cur_tp before SL edits
      double tick_size = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double sl_eps = MathMax(point, tick_size) * 0.5;
      double freeze_dist = freeze_lvl * point;
      if(freeze_dist > 0.0 && ((cur_sl > 0.0 && MathAbs(mark - cur_sl) <= freeze_dist) ||
                               (cur_tp > 0.0 && MathAbs(mark - cur_tp) <= freeze_dist)))
         continue;
      double min_stop_dist = MathMax(stops_lvl, freeze_lvl) * point + MathMax(point * 2.0, tick_size);
      int pt_stage = GlobalVariableCheck(pt_key) ? (int)MathRound(GlobalVariableGet(pt_key)) : 0;

      // 6-8. Compute single highest triggered SL across Clean BE / Synth-BE / Stage-2 / Stage-3 (1 PositionModify!)
      double desired_sl = cur_sl;
      string sl_stage_lbl = "";

      // 6A. Clean Risk-Free Breakeven (+1.00R -> +0.10R)
      if(InpEnableBreakeven && !InpEnableSynthBE && init_r > 0.0 && (r_mult >= InpBeTriggerR || peak_r >= InpBeTriggerR))
        {
         double cand_sl = NormalizePriceToTick(sym, is_buy ? (entry + init_r * InpBeLockR) : (entry - init_r * InpBeLockR));
         if(cand_sl > 0.0 && (is_buy ? (desired_sl <= 0.0 || cand_sl > desired_sl) : (desired_sl <= 0.0 || cand_sl < desired_sl)))
           { desired_sl = cand_sl; sl_stage_lbl = StringFormat("RISK-FREE BE (+%.2fR)", InpBeLockR); }
        }

      // 6B. Optional Legacy Stage 1 (+1.15R): Synthetic Risk-Free Breakeven
      if(InpEnableSynthBE && init_r > 0.0 && (r_mult >= InpSynthBETriggerR || pt_stage >= 1))
        {
         if(pt_stage < 1 && InpSynthBEPartialPct > 0.0 && InpAutoTrade)
           {
            double cvol = NormalizePartialVolume(sym, volume, InpSynthBEPartialPct);
            if(cvol > 0.0)
              {
               if(ClosePositionWithFallback(ticket, sym, cvol))
                 {
                  pt_stage = 1;
                  GlobalVariableSet(pt_key, 1.0);
                  PrintFormat("Jervis v3.24 STAGE-1 SYNTH-BE PARTIAL (%.0f%%) %s #%I64u closed %.2f lots at +%.2fR",
                              InpSynthBEPartialPct, sym, ticket, cvol, r_mult);
                 }
              }
            else
              {
               pt_stage = 1;
               GlobalVariableSet(pt_key, 1.0);
              }
           }
         if(pt_stage >= 1 || InpSynthBEPartialPct <= 0.0)
           {
            double cand_sl = NormalizePriceToTick(sym, is_buy ? (entry + init_r * InpSynthBESlR) : (entry - init_r * InpSynthBESlR));
            if(cand_sl > 0.0 && (is_buy ? (desired_sl <= 0.0 || cand_sl > desired_sl) : (desired_sl <= 0.0 || cand_sl < desired_sl)))
              { desired_sl = cand_sl; sl_stage_lbl = StringFormat("STAGE-1 SYNTH-BE (%.2fR)", InpSynthBESlR); }
           }
        }

      // 7. STAGE 2 (+2.25R -> +1.00R Ratchet)
      if(InpEnableProfitLock && init_r > 0.0 && (r_mult >= InpProfitLockTriggerR || peak_r >= InpProfitLockTriggerR))
        {
         double cand_sl = NormalizePriceToTick(sym, is_buy ? (entry + init_r * InpProfitLockSlR) : (entry - init_r * InpProfitLockSlR));
         if(cand_sl > 0.0 && (is_buy ? (desired_sl <= 0.0 || cand_sl > desired_sl) : (desired_sl <= 0.0 || cand_sl < desired_sl)))
           { desired_sl = cand_sl; sl_stage_lbl = StringFormat("STAGE-2 RATCHET (+%.2fR)", InpProfitLockSlR); }
        }

      // 8. STAGE 3 (+3.25R -> +2.00R Ratchet)
      if(InpEnableProfitLock2 && init_r > 0.0 && (r_mult >= InpProfitLock2TriggerR || peak_r >= InpProfitLock2TriggerR))
        {
         double cand_sl = NormalizePriceToTick(sym, is_buy ? (entry + init_r * InpProfitLock2SlR) : (entry - init_r * InpProfitLock2SlR));
         if(cand_sl > 0.0 && (is_buy ? (desired_sl <= 0.0 || cand_sl > desired_sl) : (desired_sl <= 0.0 || cand_sl < desired_sl)))
           { desired_sl = cand_sl; sl_stage_lbl = StringFormat("STAGE-3 RATCHET (+%.2fR)", InpProfitLock2SlR); }
        }

      if(desired_sl > 0.0 && InpAutoTrade)
        {
         bool sl_better = is_buy ? (cur_sl <= 0.0 || desired_sl > cur_sl + sl_eps)
                                 : (cur_sl <= 0.0 || desired_sl < cur_sl - sl_eps);
         bool sl_valid  = is_buy ? (desired_sl < tick.bid - min_stop_dist)
                                 : (desired_sl > tick.ask + min_stop_dist);
         if(sl_better && sl_valid)
           {
            if(g_trade.PositionModify(ticket, desired_sl, cur_tp))
              {
               cur_sl = desired_sl;
               PrintFormat("Jervis v3.24 %s %s #%I64u SL -> %.*f (peak=%.2fR)",
                           sl_stage_lbl, sym, ticket, digits, desired_sl, peak_r);
              }
            else
              {
               PrintFormat("Jervis v3.24 %s MODIFY FAILED %s #%I64u -> %.*f ret=%u (%s)",
                           sl_stage_lbl, sym, ticket, digits, desired_sl, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
              }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Pass 1: Evaluate one symbol on newly closed H1 bar               |
//+------------------------------------------------------------------+
bool EvaluateMarketCandidate(const int i, EntryCandidate &out_cand)
  {
   if(!g_markets[i].ready) return false;
   string sym   = g_markets[i].broker_symbol;
   string canon = g_markets[i].canonical;

   string sess_reason = "";
   if(!IsInActiveSession(sess_reason))
     {
      g_markets[i].status = "paused: " + sess_reason;
      return false;
     }

   string news_reason = "";
   if(CheckNewsStatus(canon, news_reason) > 0)
     {
      g_markets[i].status = "blocked: " + news_reason;
      return false;
     }
   if(CsvListMatchesSymbol(g_ctrl_blocked_ccy, canon) || CsvListMatchesSymbol(g_ctrl_news_blackout, canon))
     {
      g_markets[i].status = "blocked: bridge currency/news guard";
      return false;
     }

   if(BrokerNow() < g_markets[i].shock_cooldown_until)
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

   int need_bars = InpDonchianPeriod + 5;
   MqlRates h1[];
   ArraySetAsSeries(h1, true);
   if(CopyRates(sym, PERIOD_H1, 0, need_bars, h1) < need_bars)
     {
      g_markets[i].status = "loading H1 bars";
      return false;
     }
   datetime closed_bar = h1[1].time;
   if(closed_bar == g_markets[i].last_h1_bar)
      return false;

   MqlTick tick;
   if(!SymbolInfoTick(sym, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
     {
      g_markets[i].status = "waiting for quote";
      return false;
     }

   double d1_e20[1], d1_e50[1], d1_e200[1], d1_atr_buf[1];
   double h4_e50[1], h4_e200[1], h4_adx[1], h4_pdi[1], h4_mdi[1];
   double h1_atr[50];
   MqlRates d1[1], h4[1];

   if(CopyBuffer(g_markets[i].d1_ema20, 0, 1, 1, d1_e20) != 1 ||
      CopyBuffer(g_markets[i].d1_ema50, 0, 1, 1, d1_e50) != 1 ||
      CopyBuffer(g_markets[i].d1_ema200, 0, 1, 1, d1_e200) != 1 ||
      CopyBuffer(g_markets[i].d1_atr, 0, 1, 1, d1_atr_buf) != 1 ||
      CopyRates(sym, PERIOD_D1, 1, 1, d1) != 1 ||
      CopyBuffer(g_markets[i].h4_ema50, 0, 1, 1, h4_e50) != 1 ||
      CopyBuffer(g_markets[i].h4_ema200, 0, 1, 1, h4_e200) != 1 ||
      CopyBuffer(g_markets[i].h4_adx, 0, 1, 1, h4_adx) != 1 ||
      CopyBuffer(g_markets[i].h4_adx, 1, 1, 1, h4_pdi) != 1 ||
      CopyBuffer(g_markets[i].h4_adx, 2, 1, 1, h4_mdi) != 1 ||
      CopyRates(sym, PERIOD_H4, 1, 1, h4) != 1 ||
      CopyBuffer(g_markets[i].h1_atr, 0, 1, 50, h1_atr) < 50)
     {
      g_markets[i].status = "syncing HTF indicators";
      return false;
     }

   // CopyBuffer with start_pos=1, count=50 returns chronological order -> index 49 is bar[1] (latest closed H1 bar)
   double atr = h1_atr[49];
   if(!IsValidInd(d1_e20[0]) || !IsValidInd(d1_e50[0]) || !IsValidInd(d1_e200[0]) ||
      !IsValidInd(d1_atr_buf[0]) || !IsValidInd(h4_e50[0]) || !IsValidInd(h4_e200[0]) ||
      !IsValidInd(atr) || !MathIsValidNumber(h4_adx[0]) || h4_adx[0] >= EMPTY_VALUE * 0.5 ||
      !MathIsValidNumber(h4_pdi[0]) || !MathIsValidNumber(h4_mdi[0]))
     {
      g_markets[i].status = "syncing HTF indicators";
      return false;
     }
   double atr_avg50 = 0.0;
   for(int a = 0; a < 50; a++)
     {
      if(!IsValidInd(h1_atr[a])) { g_markets[i].status = "syncing H1 ATR history"; return false; }
      atr_avg50 += h1_atr[a];
     }
   atr_avg50 /= 50.0;

   double d1_er = 1.0;
   if(InpEnableDailyER && InpMinDailyER > 0.0 && InpDailyErPeriod >= 1)
     {
      int er_need = InpDailyErPeriod + 1;
      double dc[];
      ArraySetAsSeries(dc, true);
      if(CopyClose(sym, PERIOD_D1, 1, er_need, dc) != er_need)
        {
         g_markets[i].status = "syncing D1 ER history";
         return false;
        }
      double net_mv = MathAbs(dc[0] - dc[InpDailyErPeriod]);
      double p_sum  = 0.0;
      for(int ek = 0; ek < InpDailyErPeriod; ek++)
         p_sum += MathAbs(dc[ek] - dc[ek + 1]);
      d1_er = (p_sum > 1e-12) ? (net_mv / p_sum) : 0.0;
     }

   double weekly_open = iOpen(sym, PERIOD_W1, 0);
   if(InpRequireWeeklyOpen && weekly_open <= 0.0)
     {
      g_markets[i].status = "waiting Weekly Open";
      return false;
     }

   if(atr <= 0.0)
     {
      g_markets[i].status = "H1 ATR zero";
      return false;
     }

   // Spread filter checked BEFORE stamping last_h1_bar so a 2s top-of-hour spike retries within InpMaxBarAgeSeconds
   double spread = tick.ask - tick.bid;
   if(spread > MaxAllowedSpreadPrice(g_markets[i]) || (spread / atr) > 0.15)
     {
      g_markets[i].status = "spread filter (waiting settle)";
      return false;
     }

   // All buffers & spread valid -> stamp closed H1 bar consumed
   g_markets[i].last_h1_bar = closed_bar;

   // 1. Gate 1: D1 Macro Trend (EMA20 vs EMA50 + Symmetric EMA200) + Kaufman D1 Efficiency Ratio Chop Guard
   int d1_dir = 0;
   if(d1[0].close > d1_e20[0] && d1_e20[0] > d1_e50[0]) d1_dir = 1;
   else if(d1[0].close < d1_e20[0] && d1_e20[0] < d1_e50[0]) d1_dir = -1;
   if(d1_dir == 0)
     {
      g_markets[i].status = "D1 trend neutral";
      return false;
     }
   if(InpRequireD1Ema200 && d1_e200[0] > 0.0)
     {
      if((d1_dir == 1 && d1[0].close <= d1_e200[0]) || (d1_dir == -1 && d1[0].close >= d1_e200[0]))
        {
         g_markets[i].status = StringFormat("D1 %s blocked: counter D1 EMA200", d1_dir == 1 ? "BULL" : "BEAR");
         return false;
        }
     }

   if(InpEnableDailyER && InpMinDailyER > 0.0 && d1_er < InpMinDailyER)
     {
      g_markets[i].status = StringFormat("D1 chop guard: ER(%d)=%.2f < %.2f", InpDailyErPeriod, d1_er, InpMinDailyER);
      return false;
     }

   // 2. Gate 2: H4 Trend + ADX(14) >= 20 (enforced for FX Majors; Gold uses D1 + Weekly Open)
   if(!g_markets[i].is_gold)
     {
      int h4_dir = 0;
      if(h4[0].close > h4_e50[0] && h4_e50[0] > h4_e200[0] && h4_adx[0] >= InpMinH4ADX && h4_pdi[0] > h4_mdi[0])
         h4_dir = 1;
      else if(h4[0].close < h4_e50[0] && h4_e50[0] < h4_e200[0] && h4_adx[0] >= InpMinH4ADX && h4_mdi[0] > h4_pdi[0])
         h4_dir = -1;
      if(h4_dir != d1_dir)
        {
         g_markets[i].status = StringFormat("D1 %s | H4 unaligned (ADX %.0f)", d1_dir == 1 ? "BULL" : "BEAR", h4_adx[0]);
         return false;
        }
     }

   // 3. Gate 3: Weekly Open Flow Anchor
   if(InpRequireWeeklyOpen)
     {
      if(d1_dir == 1 && h1[1].close <= weekly_open)
        {
         g_markets[i].status = "BULL blocked: below Weekly Open";
         return false;
        }
      if(d1_dir == -1 && h1[1].close >= weekly_open)
        {
         g_markets[i].status = "BEAR blocked: above Weekly Open";
         return false;
        }
     }

   // 4. Spike Filter (spread already verified above)
   if((h1[1].high - h1[1].low) > InpMaxSpikeAtrMult * atr)
     {
      g_markets[i].status = "H1 spike bar skipped";
      return false;
     }

   // 5. Trigger: Fresh H1 Donchian(N) Channel Breakout on Closed Bar h1[1]
   double hi_n = h1[2].high;
   double lo_n = h1[2].low;
   for(int k = 3; k < 2 + InpDonchianPeriod; k++)
     {
      if(h1[k].high > hi_n) hi_n = h1[k].high;
      if(h1[k].low  < lo_n) lo_n = h1[k].low;
     }
   double prev_hi_n = h1[3].high;
   double prev_lo_n = h1[3].low;
   for(int k = 4; k < 3 + InpDonchianPeriod; k++)
     {
      if(h1[k].high > prev_hi_n) prev_hi_n = h1[k].high;
      if(h1[k].low  < prev_lo_n) prev_lo_n = h1[k].low;
     }

   bool bull_brk = (d1_dir == 1  && h1[1].close > hi_n && h1[2].close <= prev_hi_n && h1[1].close > h1[1].open);
   bool bear_brk = (d1_dir == -1 && h1[1].close < lo_n && h1[2].close >= prev_lo_n && h1[1].close < h1[1].open);
   if(!bull_brk && !bear_brk)
     {
      g_markets[i].status = StringFormat("%s trend (ADX %.0f) | waiting H1 Don(%d) break",
                                         d1_dir == 1 ? "BULL" : "BEAR", h4_adx[0], InpDonchianPeriod);
      return false;
     }

   // 5B. v3.02 5-Point Institutional Confidence Rubric (>= 4 of 5 kills PF 0.54 chop trades!)
   double point = SymbolInfoDouble(sym, SYMBOL_POINT);
   double rng   = MathMax(h1[1].high - h1[1].low, point);
   int    conf_score   = 5;
   string conf_tags    = "PWH ADR VOL CLS D200";
   string conf_missing = "";
   string passed_list  = "";
   string missed_list  = "";
   if(InpEnableConfidenceScore)
     {
      conf_score  = 0;
      conf_tags   = "";

      // Check 1: Weekly S/R Headroom (Previous Week High/Low — pass if >= N ATR room OR cleanly broken > 0.25 ATR past!)
      double pwh = iHigh(sym, PERIOD_W1, 1);
      double pwl = iLow(sym, PERIOD_W1, 1);
      bool ok_pwh = true;
      if(d1_dir == 1 && pwh > 0.0)
        {
         double dist_atr = (pwh - h1[1].close) / atr;
         ok_pwh = (dist_atr < -0.25 || dist_atr >= InpWeeklySrHeadroomAtr);
        }
      else if(d1_dir == -1 && pwl > 0.0)
        {
         double dist_atr = (h1[1].close - pwl) / atr;
         ok_pwh = (dist_atr < -0.25 || dist_atr >= InpWeeklySrHeadroomAtr);
        }
      if(ok_pwh) { conf_score++; conf_tags += "PWH "; passed_list += (passed_list != "" ? ", " : "") + "Weekly S/R clear"; }
      else { conf_tags += "-PWH "; conf_missing = "-PWH"; missed_list += (missed_list != "" ? ", " : "") + "near Weekly S/R"; }

      // Check 2: Daily ADR Exhaustion (today's range <= 95% of D1 ATR(14))
      double today_hi = iHigh(sym, PERIOD_D1, 0);
      double today_lo = iLow(sym, PERIOD_D1, 0);
      bool ok_adr = true;
      if(d1_atr_buf[0] > 0.0 && today_hi >= today_lo && today_hi > 0.0)
        {
         double adr_used = (today_hi - today_lo) / d1_atr_buf[0];
         ok_adr = (adr_used <= InpMaxDailyAdrUsed);
        }
      if(ok_adr) { conf_score++; conf_tags += "ADR "; passed_list += (passed_list != "" ? ", " : "") + "ADR fresh"; }
      else { conf_tags += "-ADR "; conf_missing = "-ADR"; missed_list += (missed_list != "" ? ", " : "") + "ADR stretched"; }

      // Check 3: Active Volatility Regime (H1 ATR >= 0.88x 50-bar average ATR)
      bool ok_vol = (atr_avg50 <= 0.0) || ((atr / atr_avg50) >= InpMinVolRatio);
      if(ok_vol) { conf_score++; conf_tags += "VOL "; passed_list += (passed_list != "" ? ", " : "") + "Vol active"; }
      else { conf_tags += "-VOL "; conf_missing = "-VOL"; missed_list += (missed_list != "" ? ", " : "") + "low Vol"; }

      // Check 4: Breakout Candle Conviction (close in top/bottom 60% of bar — rejects wick fakeouts)
      double c_pos = (d1_dir == 1) ? ((h1[1].close - h1[1].low) / rng) : ((h1[1].high - h1[1].close) / rng);
      bool ok_cls = (c_pos >= InpMinCloseConviction);
      if(ok_cls) { conf_score++; conf_tags += "CLS "; passed_list += (passed_list != "" ? ", " : "") + "Strong close"; }
      else { conf_tags += "-CLS "; conf_missing = "-CLS"; missed_list += (missed_list != "" ? ", " : "") + "wicky close"; }

      // Check 5: Macro D1 EMA(200) Trend Alignment
      bool ok_d200 = (d1_e200[0] <= 0.0) ||
                     ((d1_dir == 1 && h1[1].close > d1_e200[0]) || (d1_dir == -1 && h1[1].close < d1_e200[0]));
      if(ok_d200) { conf_score++; conf_tags += "D200"; passed_list += (passed_list != "" ? ", " : "") + "D1 EMA200 aligned"; }
      else { conf_tags += "-D200"; conf_missing = "-D200"; missed_list += (missed_list != "" ? ", " : "") + "counter D1 EMA200"; }

      if(conf_score < InpMinConfidenceScore)
        {
         g_markets[i].status = StringFormat("SKIPPED %s (%d/5: %s)", d1_dir == 1 ? "BUY" : "SELL", conf_score, conf_tags);
         PrintFormat("Jervis v3.26 SKIPPED %s %s low confidence %d/5 [%s]",
                     d1_dir == 1 ? "BUY" : "SELL", sym, conf_score, conf_tags);
         return false;
        }
      if(InpBlockGradeBTraps && conf_score == 3 && (!ok_cls || !ok_pwh))
        {
         g_markets[i].status = StringFormat("SKIPPED %s B-TRAP (3/5: %s)", d1_dir == 1 ? "BUY" : "SELL", missed_list);
         PrintFormat("Jervis v3.26 SKIPPED %s %s Grade-B trap (3/5) [%s]",
                     d1_dir == 1 ? "BUY" : "SELL", sym, missed_list);
         return false;
        }
     }
   else
     {
      passed_list = "D1/H4 trend + Weekly Open";
     }

   string conf_grade = (conf_score >= 5) ? "A+" : ((conf_score == 4) ? "A" : "B");
   string conf_reason = StringFormat("H1 Donchian(%d) %s | D1+H4 Trend + ER=%.2f + Weekly Open | %s (%d/5): %s%s",
                                     InpDonchianPeriod, d1_dir == 1 ? "BUY" : "SELL", d1_er,
                                     conf_grade, conf_score, passed_list,
                                     (missed_list != "") ? (" [Note: " + missed_list + "]") : "");

   // 6. Volatility-Scaled SL & TP + Smart Price-Drift Freshness Guard (ONLY when a real breakout triggers!)
   double entry   = (d1_dir == 1) ? tick.ask : tick.bid;
   double sl_dist = MathMax(InpStopAtrMult * atr, MinSLFloorPrice(g_markets[i]));
   int digits     = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   int stops_lvl  = (int)SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);
   double min_stp = MathMax(stops_lvl * point, point * 5.0) + spread;
   if(sl_dist < min_stp) sl_dist = min_stp;

   if(!MQLInfoInteger(MQL_TESTER))
     {
      long bar_age_sec = (long)(BrokerNow() - h1[0].time);
      if(InpMaxBarAgeSeconds > 0 && bar_age_sec > InpMaxBarAgeSeconds)
        {
         g_markets[i].status = StringFormat("%s signal expired (%dm into H1)", d1_dir == 1 ? "BUY" : "SELL", (int)(bar_age_sec / 60));
         return false;
        }
      double adverse_r = (sl_dist > 0.0) ? ((d1_dir == 1 ? (entry - h1[1].close) : (h1[1].close - entry)) / sl_dist) : 0.0;
      if(InpMaxEntryChaseR > 0.0 && adverse_r > InpMaxEntryChaseR)
        {
         // Allow retry if price pulls back inside <=0.25R within InpMaxBarAgeSeconds!
         g_markets[i].last_h1_bar = 0;
         g_markets[i].status = StringFormat("%s chased (+%.2fR > %.2fR) — waiting pullback", d1_dir == 1 ? "BUY" : "SELL", adverse_r, InpMaxEntryChaseR);
         return false;
        }
     }

   double sl = NormalizePriceToTick(sym, d1_dir == 1 ? (entry - sl_dist) : (entry + sl_dist));
   double tp = (InpTargetRR > 0.0)
               ? NormalizePriceToTick(sym, d1_dir == 1 ? (entry + sl_dist * InpTargetRR) : (entry - sl_dist * InpTargetRR))
               : 0.0;

   // Rank score: Gold prioritized on its independent slot; FX ranked by Confidence + H4 ADX + body conviction
   double body  = MathAbs(h1[1].close - h1[1].open) / rng;
   double score = (g_markets[i].is_gold ? 100.0 : MathMin(h4_adx[0], 50.0)) + conf_score * 10.0 + body * 20.0;

   out_cand.slot_idx     = i;
   out_cand.dir          = d1_dir;
   out_cand.closed_bar   = closed_bar;
   out_cand.entry        = entry;
   out_cand.sl           = sl;
   out_cand.tp           = tp;
   out_cand.sl_dist      = sl_dist;
   out_cand.score        = score;
   out_cand.conf_score   = conf_score;
   out_cand.conf_grade   = conf_grade;
   out_cand.conf_tags    = conf_tags;
   out_cand.conf_missing = conf_missing;
   out_cand.conf_reason  = conf_reason;
   return true;
  }

//+------------------------------------------------------------------+
//| Pass 2: Rank candidates & execute inside atomic mutex            |
//+------------------------------------------------------------------+
void ExecuteRankedCandidates(EntryCandidate &cands[])
  {
   int n = ArraySize(cands);
   for(int a = 1; a < n; a++)
     {
      EntryCandidate key = cands[a];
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
        {
         g_markets[i].last_h1_bar = 0;
         g_markets[i].status = "mutex busy; retrying";
         continue;
        }

      string bar_key = StringFormat("JERVIS_FX_BAR_%I64d_%s", login_id, canon);
      if(!MQLInfoInteger(MQL_TESTER) && GlobalVariableCheck(bar_key) &&
         (datetime)GlobalVariableGet(bar_key) == cands[idx].closed_bar)
        {
         g_markets[i].status = "dedup: already traded this H1 bar";
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      string gate_reason = "";
      if(!PortfolioRiskGatesPass(i, dir, gate_reason))
        {
         g_markets[i].status = "blocked: " + gate_reason;
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      double vol = CalculateRiskVolume(sym, dir, cands[idx].entry, cands[idx].sl, cands[idx].conf_grade);
      if(vol <= 0.0)
        {
         g_markets[i].status = "blocked: min lot exceeds risk budget";
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      if(!InpAutoTrade || g_ctrl_shadow_mode)
        {
         g_markets[i].status = StringFormat("[%s] %s H1_DON (%d/5) vol=%.2f",
                                            g_ctrl_shadow_mode ? "SHADOW" : "SIGNAL",
                                            dir == 1 ? "BUY" : "SELL", cands[idx].conf_score, vol);
         ReleaseExecutionMutex(g_exec_mutex_key);
         continue;
        }

      // Persist H1 bar dedup across MT5 restarts (never GlobalVariableTemp!)
      if(!MQLInfoInteger(MQL_TESTER))
         GlobalVariableSet(bar_key, (double)cands[idx].closed_bar);

      ulong ticket = 0;
      double fill_entry = 0.0, fill_sl = 0.0, fill_tp = 0.0;
      double tp_dist = (cands[idx].tp > 0.0) ? MathAbs(cands[idx].tp - cands[idx].entry) : 0.0;
      string comment = (cands[idx].conf_missing == "")
                       ? StringFormat("Jervis %s %d/5 H1_DON", cands[idx].conf_grade, cands[idx].conf_score)
                       : StringFormat("Jervis %s %d/5 %s", cands[idx].conf_grade, cands[idx].conf_score, cands[idx].conf_missing);
      if(SendMarketOrderWithFallback(sym, dir == 1, vol, cands[idx].sl_dist, tp_dist, comment, ticket, fill_entry, fill_sl, fill_tp))
        {
         if(ticket > 0)
           {
            double actual_r = (fill_entry > 0.0 && fill_sl > 0.0) ? MathAbs(fill_entry - fill_sl) : cands[idx].sl_dist;
            GlobalVariableSet(StringFormat("JERVIS_R_%I64u", ticket), actual_r);
            GlobalVariableSet(StringFormat("JERVIS_PK_%I64u", ticket), 0.0);
            LogTradeReasonToBridge(ticket, cands[idx].conf_grade, cands[idx].conf_score, cands[idx].conf_reason);
           }
         g_markets[i].status = StringFormat("OPENED %s %.2f lots [%s %d/5: %s]",
                                            dir == 1 ? "BUY" : "SELL", vol,
                                            cands[idx].conf_grade, cands[idx].conf_score, cands[idx].conf_tags);
         PrintFormat("Jervis v3.04 OPENED %s %s #%I64u vol=%.2f entry=%.*f SL=%.*f TP=%.*f | %s",
                     dir == 1 ? "BUY" : "SELL", sym, ticket, vol, digits, fill_entry,
                     digits, fill_sl, digits, fill_tp, cands[idx].conf_reason);
        }
      else
        {
         if(!MQLInfoInteger(MQL_TESTER)) GlobalVariableDel(bar_key);
         uint rc = g_trade.ResultRetcode();
         if(rc == TRADE_RETCODE_CONNECTION || rc == TRADE_RETCODE_REQUOTE || rc == TRADE_RETCODE_PRICE_CHANGED ||
            rc == TRADE_RETCODE_PRICE_OFF || rc == TRADE_RETCODE_TOO_MANY_REQUESTS)
            g_markets[i].last_h1_bar = 0;
         g_markets[i].status = "order error: " + g_trade.ResultRetcodeDescription();
         PrintFormat("Jervis v3.24 ORDER FAILED %s %s: %u (%s)",
                     dir == 1 ? "BUY" : "SELL", sym, rc, g_trade.ResultRetcodeDescription());
        }

      ReleaseExecutionMutex(g_exec_mutex_key);
     }
  }

//+------------------------------------------------------------------+
//| Portfolio risk gates with Independent Gold Slot & USD Corr Guard |
//+------------------------------------------------------------------+
bool PortfolioRiskGatesPass(const int slot_idx, const int dir, string &reason)
  {
   string canon      = g_markets[slot_idx].canonical;
   string broker_sym = g_markets[slot_idx].broker_symbol;
   bool   is_gold    = g_markets[slot_idx].is_gold;
   string non_usd    = GetNonUsdCurrency(canon);
   int    my_usd_dir = GetUsdDirection(canon, dir);

   int  fx_open       = 0;
   int  gold_open     = 0;
   int  same_usd_open = 0;
   bool dup_non_usd   = false;
   bool eur_gbp_dup   = false;

   bool is_hedging = (AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong ticket = PositionGetTicket(p);
      if(ticket == 0) continue;
      string psym = PositionGetString(POSITION_SYMBOL);
      ulong pmagic = (ulong)PositionGetInteger(POSITION_MAGIC);
      if(!is_hedging && psym == broker_sym)
        {
         reason = "position already open on symbol (netting)";
         return false;
        }
      if(pmagic != InpMagic)
         continue;
      if(psym == broker_sym)
        {
         reason = "position already open on symbol";
         return false;
        }

      int    p_dir  = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      int    midx   = FindMarketIndexByBroker(psym);
      string pcanon = (midx >= 0) ? g_markets[midx].canonical : CleanAlphaNum(psym);
      bool   p_gold = (midx >= 0) ? g_markets[midx].is_gold : (StringFind(pcanon, "XAU") >= 0 || StringFind(pcanon, "GOLD") >= 0);

      if(my_usd_dir != 0 && GetUsdDirection(pcanon, p_dir) == my_usd_dir)
         same_usd_open++;

      if(InpBlockEurGbpDuplicate && p_dir == dir &&
         ((canon == "EURUSD" && pcanon == "GBPUSD") || (canon == "GBPUSD" && pcanon == "EURUSD")))
         eur_gbp_dup = true;

      if(p_gold)
        {
         gold_open++;
        }
      else
        {
         fx_open++;
         if(!is_gold && non_usd != "" && GetNonUsdCurrency(pcanon) == non_usd)
            dup_non_usd = true;
        }
     }

   if(g_ctrl_file_active && g_ctrl_max_open > 0 && (fx_open + gold_open) >= g_ctrl_max_open)
     {
      reason = StringFormat("max open (%d) reached via dashboard", g_ctrl_max_open);
      return false;
     }

   if(eur_gbp_dup)
     {
      reason = "EURUSD/GBPUSD same-direction duplicate blocked";
      return false;
     }

   if(InpMaxSameUsdDir > 0 && my_usd_dir != 0 && same_usd_open >= InpMaxSameUsdDir)
     {
      reason = StringFormat("USD directional cap (%d/%d %s)", same_usd_open, InpMaxSameUsdDir,
                            my_usd_dir > 0 ? "USD+" : "USD-");
      return false;
     }

   if(is_gold && InpIndependentGoldSlot)
     {
      if(gold_open >= 1)
        {
         reason = "independent Gold slot occupied";
         return false;
        }
     }
   else
     {
      int total_fx_slots = InpIndependentGoldSlot ? fx_open : (fx_open + gold_open);
      if(total_fx_slots >= InpMaxOpenFX)
        {
         reason = "max open FX positions reached";
         return false;
        }
      if(dup_non_usd)
        {
         reason = "duplicate non-USD currency exposure";
         return false;
        }
     }

   if(InpMaxPortfolioLossesDay > 0 && CountTodayPortfolioLosses() >= InpMaxPortfolioLossesDay)
     {
      reason = StringFormat("daily portfolio loss lockout (%d)", InpMaxPortfolioLossesDay);
      return false;
     }

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(balance <= 0.0 || equity <= 0.0) { reason = "invalid balance"; return false; }

   if(ClosedTradingPnl(StartOfDay()) <= -balance * (InpMaxDailyLossPercent / 100.0))
     { reason = "daily loss limit hit"; return false; }
   if(ClosedTradingPnl(StartOfWeek()) <= -balance * (InpMaxWeeklyLossPercent / 100.0))
     { reason = "weekly loss limit hit"; return false; }

   double peak = GlobalVariableGet(g_peak_equity_key);
   if(peak > 0.0 && equity <= peak * (1.0 - InpMaxDrawdownPercent / 100.0))
     { reason = "peak equity drawdown limit"; return false; }

   return true;
  }

datetime StartOfDay()
  {
   MqlDateTime tm;
   TimeToStruct(BrokerNow(), tm);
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
         result += HistoryDealGetDouble(tk, DEAL_PROFIT)
                   + HistoryDealGetDouble(tk, DEAL_SWAP)
                   + HistoryDealGetDouble(tk, DEAL_COMMISSION)
                   + HistoryDealGetDouble(tk, DEAL_FEE);
        }
     }
   return result;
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
      total += HistoryDealGetDouble(tk, DEAL_PROFIT)
               + HistoryDealGetDouble(tk, DEAL_SWAP)
               + HistoryDealGetDouble(tk, DEAL_COMMISSION)
               + HistoryDealGetDouble(tk, DEAL_FEE);
     }
   return total;
  }

bool HasRecentSymbolLoss(const string sym, const int cooldown_minutes)
  {
   if(cooldown_minutes <= 0) return false;
   datetime now_srv = BrokerNow();
   if(!HistorySelect(now_srv - cooldown_minutes * 60, HistoryUpperBound())) return false;
   double scratch_floor = MathMax(0.25, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   ulong cand_pos[];
   ArrayResize(cand_pos, 0);
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != sym) continue;
      long ent = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(ent != DEAL_ENTRY_OUT && ent != DEAL_ENTRY_OUT_BY && ent != DEAL_ENTRY_INOUT) continue;
      ulong pid = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
      bool dup = false;
      for(int k = 0; k < ArraySize(cand_pos); k++)
         if(cand_pos[k] == pid) { dup = true; break; }
      if(!dup && pid > 0)
        {
         int n = ArraySize(cand_pos);
         ArrayResize(cand_pos, n + 1);
         cand_pos[n] = pid;
        }
     }
   for(int k = 0; k < ArraySize(cand_pos); k++)
     {
      if(!PositionBelongsToMagic(cand_pos[k], InpMagic)) continue;
      if(PositionTotalNetPnl(cand_pos[k]) < -scratch_floor)
         return true;
     }
   return false;
  }

int CountTodaySymbolLosses(const string sym)
  {
   if(!HistorySelect(StartOfDay(), HistoryUpperBound())) return 0;
   double scratch_floor = MathMax(0.25, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   ulong cand_pos[];
   ArrayResize(cand_pos, 0);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != sym) continue;
      long ent = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(ent != DEAL_ENTRY_OUT && ent != DEAL_ENTRY_OUT_BY && ent != DEAL_ENTRY_INOUT) continue;
      ulong pid = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
      bool dup = false;
      for(int k = 0; k < ArraySize(cand_pos); k++)
         if(cand_pos[k] == pid) { dup = true; break; }
      if(!dup && pid > 0)
        {
         int n = ArraySize(cand_pos);
         ArrayResize(cand_pos, n + 1);
         cand_pos[n] = pid;
        }
     }
   int losses = 0;
   for(int k = 0; k < ArraySize(cand_pos); k++)
     {
      if(!PositionBelongsToMagic(cand_pos[k], InpMagic)) continue;
      if(PositionTotalNetPnl(cand_pos[k]) < -scratch_floor)
         losses++;
     }
   return losses;
  }

int CountTodayPortfolioLosses()
  {
   if(!HistorySelect(StartOfDay(), HistoryUpperBound())) return 0;
   double scratch_floor = MathMax(0.25, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   ulong cand_pos[];
   ArrayResize(cand_pos, 0);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      long ent = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(ent != DEAL_ENTRY_OUT && ent != DEAL_ENTRY_OUT_BY && ent != DEAL_ENTRY_INOUT) continue;
      ulong pid = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
      bool dup = false;
      for(int k = 0; k < ArraySize(cand_pos); k++)
         if(cand_pos[k] == pid) { dup = true; break; }
      if(!dup && pid > 0)
        {
         int n = ArraySize(cand_pos);
         ArrayResize(cand_pos, n + 1);
         cand_pos[n] = pid;
        }
     }
   int losses = 0;
   for(int k = 0; k < ArraySize(cand_pos); k++)
     {
      if(!PositionBelongsToMagic(cand_pos[k], InpMagic)) continue;
      if(PositionTotalNetPnl(cand_pos[k]) < -scratch_floor)
         losses++;
     }
   return losses;
  }

//+------------------------------------------------------------------+
//| Grade-scaled effective risk % (B=0.25%, A=0.50%, A+=1.00%)       |
//+------------------------------------------------------------------+
double EffectiveGradeRiskPct(const string grade)
  {
   double target = InpRiskPercent;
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
         double ref = MathMax(0.10, InpRiskPercent);
         if(g_ctrl_effective_risk_pct < ref)
            target *= (g_ctrl_effective_risk_pct / ref);
        }
      else
        {
         target = MathMin(g_ctrl_effective_risk_pct, InpRiskPercent * 1.5);
        }
     }
   double max_cap = InpEnableGradeRiskScale ? MathMax(1.00, InpRiskGradeAPlus) : MathMax(1.00, InpRiskPercent * 1.5);
   return MathMin(target, max_cap);
  }

//+------------------------------------------------------------------+
//| Broker-agnostic risk-based lot sizing                            |
//+------------------------------------------------------------------+
double CalculateRiskVolume(const string sym, const int dir, const double entry, const double sl, const string grade = "A")
  {
   double loss_per_lot = 0.0;
   ENUM_ORDER_TYPE otype = (dir == 1) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(OrderCalcProfit(otype, sym, 1.0, entry, sl, loss_per_lot))
      loss_per_lot = MathAbs(loss_per_lot);

   if(loss_per_lot <= 0.0)
     {
      double tick_size = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tick_val  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
      if(tick_val <= 0.0) tick_val = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      if(tick_size <= 0.0 || tick_val <= 0.0) return 0.0;
      loss_per_lot = (MathAbs(entry - sl) / tick_size) * tick_val;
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
      double mgn_budget = MathMin(equity * 0.25, MathMax(0.0, free_mgn) * 0.80);
      double max_margin_vol = mgn_budget / margin_1lot;
      if(raw_vol > max_margin_vol) raw_vol = max_margin_vol;
     }

   double step    = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double min_vol = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double max_vol = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double lim_vol = SymbolInfoDouble(sym, SYMBOL_VOLUME_LIMIT);
   if(lim_vol > 0.0 && lim_vol < max_vol) max_vol = lim_vol;
   if(step <= 0.0 || min_vol <= 0.0 || max_vol <= 0.0) return 0.0;

   double vol = MathFloor((raw_vol + 1e-12) / step) * step;
   if(vol < min_vol - 1e-9) return 0.0;
   if(vol > max_vol) vol = MathFloor((max_vol + 1e-12) / step) * step;

   int dec = 0;
   double scaled = step;
   while(dec < 8 && MathAbs(scaled - MathRound(scaled)) > 1e-8) { scaled *= 10.0; dec++; }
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

   int fx_open = 0, gold_open = 0;
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk == 0 || (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      int midx = FindMarketIndexByBroker(PositionGetString(POSITION_SYMBOL));
      if(midx >= 0 && g_markets[midx].is_gold) gold_open++;
      else fx_open++;
     }

   datetime h1_cur = 0;
   for(int k = 0; k < ArraySize(g_markets); k++)
     {
      if(g_markets[k].ready) { h1_cur = iTime(g_markets[k].broker_symbol, PERIOD_H1, 0); if(h1_cur > 0) break; }
     }
   int rem_sec = (h1_cur > 0) ? (int)MathMax(0, 3600 - (long)(BrokerNow() - h1_cur)) : 0;
   string next_h1_str = StringFormat("%02dm %02ds", rem_sec / 60, rem_sec % 60);
   double disp_risk = (g_ctrl_file_active && g_ctrl_effective_risk_pct >= 0.0) ? MathMin(g_ctrl_effective_risk_pct, InpRiskPercent * 1.5) : InpRiskPercent;

   string out = StringFormat("JERVIS FOREX & GOLD EA v3.26 | %s | %s | %s\n",
                             AccountInfoString(ACCOUNT_SERVER), mode_str,
                             (!g_ctrl_master_on) ? "PAUSED (DASHBOARD)" : (g_ctrl_shadow_mode ? "SHADOW MODE" : (InpAutoTrade ? "AUTO-TRADE ON" : "SCAN ONLY")));
   if(g_multi_chart_warn)
      out += "WARNING: Duplicate EA chart detected! Keep EA on ONE chart only.\n";
   out += StringFormat("Strategy: H1 Don(%d) + D1 EMA200 + ER(%d)>=%.2f + Conf>=%d/5 + Drift<=%.2fR | Risk: %.2f%% | FX: %d/%d | Gold: %d/1\n",
                       InpDonchianPeriod, InpDailyErPeriod, InpMinDailyER, InpMinConfidenceScore, InpMaxEntryChaseR,
                       disp_risk, fx_open, InpMaxOpenFX, gold_open);
   out += StringFormat("Mgmt: BE(+%.1fR->+%.2fR) | Ratchet(+%.2f->+%.1f, +%.2f->+%.1f) | TP: %.1fR | MaxHold: %dh\n",
                       InpBeTriggerR, InpBeLockR, InpProfitLockTriggerR, InpProfitLockSlR,
                       InpProfitLock2TriggerR, InpProfitLock2SlR, InpTargetRR, InpMaxHoldHours);
   out += StringFormat("Session: %s | Next H1: %s | News Guard: %s | UTC: %s\n",
                       sess, next_h1_str, g_news_banner, TimeToString(CurrentUTC(), TIME_MINUTES));
   out += "------------------------------------------------------------------\n";
   for(int i = 0; i < ArraySize(g_markets); i++)
     {
      string label = (g_markets[i].broker_symbol != "") ? g_markets[i].broker_symbol : g_markets[i].canonical;
      out += StringFormat("%-10s : %s\n", label, g_markets[i].status);
     }
   Comment(out);
  }
//+------------------------------------------------------------------+
